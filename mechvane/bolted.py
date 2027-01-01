"""Bolted connection generator for Mechvane (through-hole bolted connections across files).

Automates multi-part hole drilling, standard part generation (ISO 4762 screw, ISO 7089 washers,
ISO 4032 nut), assembly insertion and joint creation with CAD constraints.
"""

import contextlib
import contextvars
import math
from pathlib import Path
import filecmp
import shutil
import tempfile
import warnings

from . import geometry as g
from . import hole_tables
from . import links
from . import sketch_rule
from . import standard_parts
from . import interference
from .documents import ASSEMBLY, PART, check_windows_writable, doc_of, reload_windows, same_file
from .solidcraft import SolidCraftError


_ACTIVE_SCOPES: contextvars.ContextVar[tuple["_RollbackScope", ...]] = contextvars.ContextVar(
    "_bolted_rollback_scopes", default=()
)


def _ensure_standard_part(ws, norm: str, size: str, length: float | None = None,
                          folder: str | Path | None = None, notes: list[str] | None = None) -> Path:
    """Ensure a standard part exists in `folder` (default: `ws.root`), creating it via standard_parts if needed.

    A file whose parameters were changed is no longer that part: it stays as it is (someone wanted it so, other assemblies may use
    it) and the part gets a file of its own, `<designation>_2` (#424). The same for a long screw that an earlier version threaded up
    to the head, and for a file that is another standard part or none (#430). `notes` takes a text for each file not reused or replaced."""
    sp = standard_parts.spec(norm, size, length)
    desig = sp["standard"]["designation"].replace(" ", "_")
    expected_std = sp["standard"]

    base, n = desig, 1
    skipped = []

    def tell(path: Path) -> Path:
        if notes is not None:
            notes.extend(f"{x} and was not used; the connection uses {path.name}" for x in skipped)
        return path

    while True:
        target = Path(folder) / f"{desig}.solidcraft" if folder is not None else None
        p = ws._path(desig, target)
        open_doc = _open_part_doc(ws, p)
        if not open_doc and not p.is_file():
            break
        doc = open_doc or _part_doc(ws, p)
        meta = doc.metadata().get("standard")
        why = None if meta else f"{p.name} is not a standard part"
        if meta and any(meta.get(k) != expected_std.get(k) for k in ("norm", "size", "length")):
            why = f"{p.name} is {meta.get('designation') or 'another standard part'}, not {expected_std['designation']},"
        elif meta:
            changed = standard_parts.changed_dimensions(doc.session, meta)
            if changed:
                why = f"{p.name} no longer has the dimensions of its name ({', '.join(changed)})"
            elif meta.get("dimensions") == expected_std.get("dimensions"):
                return tell(doc.path)
        if why:
            skipped.append(why)
            n += 1
            desig = f"{base}_{n}"
            continue
        for sc in _ACTIVE_SCOPES.get():
            sc.ensure_backed_up(p)
        doc_name = doc.name
        ws.close(doc_name)
        # the same norm, size and length, unchanged, with dimensions of an earlier version: rebuild it in place
        res = standard_parts.create(ws, norm, size, length=length, name=doc_name, path=str(p), overwrite=True)
        if notes is not None:
            was, now = meta.get("dimensions") or {}, expected_std["dimensions"]
            diff = ", ".join(f"{k} {format(was[k], 'g') + ' mm' if k in was else 'unknown'} -> {v:g} mm" for k, v in now.items() if was.get(k) != v)
            notes.append(f"{p.name} was made anew, its dimensions were not those of {expected_std['designation']} ({diff}); "
                         "other assemblies that use the file get them too")
        return tell(Path(res["path"]))

    for sc in _ACTIVE_SCOPES.get():
        sc.track_new_file(p)
    doc_name, k = desig, 2
    while doc_name in ws.docs:
        doc_name, k = f"{desig}_{k}", k + 1
    res = standard_parts.create(ws, norm, size, length=length, name=doc_name, path=str(p))
    return tell(Path(res["path"]))


def _find_live_doc(ws, doc, fpath: Path):
    """Find the live Document instance corresponding to `fpath`."""
    return doc_of((doc, *ws.file_docs()), fpath)


def _backup_files(paths) -> tuple[Path, dict]:
    """Copy existing files into a fresh temp dir; return (dir, {original: copy})."""
    backup_dir = Path(tempfile.mkdtemp(prefix="anker-bolted-")).resolve()  # no 8.3 short names
    copies = {}
    for i, fpath in enumerate(dict.fromkeys(Path(x).resolve() for x in paths)):
        if fpath.exists():
            dst = backup_dir / f"{i}_{fpath.name}"
            shutil.copy2(fpath, dst)
            copies[fpath] = dst
    return backup_dir, copies


def _restore_backup(ws, doc, copies: dict, unsaved=()) -> None:
    """Restore backed-up files and reopen them in their live sessions; a document in `unsaved` (document, checkpoint)
    goes back to its checkpoint instead, with the work its file does not hold."""
    checkpoints = {id(d): cp for d, cp in unsaved}
    put_back = set()
    # 1. Restore all files on disk first so sessions reload restored contents
    for fpath, src in copies.items():
        if fpath.exists() and filecmp.cmp(src, fpath, shallow=False):
            continue  # never written by the failed attempt: nothing to restore, no window to reload (#190)
        shutil.copy2(src, fpath)
        put_back.add(fpath)
        reload_windows(fpath)  # a window showing the file must not keep the failed attempt (#191)
    # 2. Reopen live sessions (parts first, assembly last)
    doc_resolved = doc.path.resolve()
    part_paths = [p for p in copies if p.resolve() != doc_resolved]
    reopen_order = part_paths + ([p for p in copies if p.resolve() == doc_resolved])
    done = set()
    for fpath in reopen_order:
        live = _find_live_doc(ws, doc, fpath)
        if live is not None:
            if id(live) in done:
                continue  # its file under another name: the checkpoint is used up, a reload would lose the unsaved work
            done.add(id(live))
            try:
                back = False
                if id(live) in checkpoints:
                    try:
                        live.session.cmd("edit.restore_checkpoint", {"checkpoint": checkpoints[id(live)]})
                        back = True
                    except Exception:
                        pass
                if back and not any(same_file(fpath, p) for p in put_back):
                    continue  # its file was never written here: a change by someone else is still caught by the next save
                if back:
                    live.file_put_back = True
                else:
                    live.session.tool("open", {"path": str(live.path)})
                live.mtime = live.disk_mtime()  # copy2 put the old mtime back: this copy is the file again
            except Exception:
                pass
    # 3. Synchronize link geometry in the assembly session
    try:
        _, blocked = links._update_component_links(doc.session)
        for b in blocked:
            name = b.get("name") or b.get("component")
            warnings.warn(
                f"rollback could not update {name} (kept old bodies): {b.get('error')}",
                UserWarning,
                stacklevel=2,
            )
    except Exception:
        pass


def _open_part_doc(ws, fpath):
    """The open file document of `fpath` (found by its file, not its name), fresh from disk; None if not open."""
    d = doc_of(ws.file_docs(), fpath)
    return None if d is None else ws._fresh(d)


def _part_doc(ws, fpath):
    """The document of part file `fpath`: the open one, else opened under a name no other document has (a window
    document may carry the file's stem, #190 review)."""
    d = _open_part_doc(ws, fpath)
    if d is not None:
        return d
    stem, name, k = Path(fpath).stem, Path(fpath).stem, 2
    while name in ws.docs:
        name, k = f"{stem}_{k}", k + 1
    return ws.open(fpath, name=name)


def moved_parts_warnings(poses_before: dict, occs_after: dict, what: str, session=None) -> list[str]:
    """Warnings for occurrences that existed before `what` and moved or turned during it (#178)."""
    from .modeling import _occurrence_midpoints, _transform_delta  # modeling imports this module's neighbours: import late
    moved_occs = [
        o for o in occs_after.values()
        if o["name"] in poses_before and not g.same_mat(poses_before[o["name"]], o["transform"], tol=1e-9)
    ]
    mids = _occurrence_midpoints(session, moved_occs) if session is not None and moved_occs else {}
    out = []
    for o in moved_occs:
        before = poses_before[o["name"]]
        dist, angle = _transform_delta(before, o["transform"], ref_point=mids.get(o.get("id")))
        if dist > 1e-3 or angle > 1e-2:
            out.append(f"{o['name']} moved by {dist:.3f} mm and turned by {angle:.2f}° during {what} (the assembly was "
                       "solved again and a joint put it back to its stored pose): check its position, and join "
                       "parts that are already placed with add_joint(as_built=True)")
    return out


def _unique_feature_name(s, base: str, extra_used: set | None = None) -> str:
    """Return a unique feature name in a part session's timeline."""
    tl = sketch_rule.timeline(s).get("timeline", [])
    used = {f.get("name") for f in tl if isinstance(f, dict)}
    if extra_used:
        used |= set(extra_used)
    if base not in used:
        return base
    k = 2
    while f"{base}_{k}" in used:
        k += 1
    return f"{base}_{k}"


def _rotate_vector_around_axis(v: list[float], u: list[float], ang: float) -> list[float]:
    """Rotate 3D vector v around unit axis vector u by angle ang (radians) via Rodrigues formula."""
    c = math.cos(ang)
    s = math.sin(ang)
    u_dot_v = g.dot(u, v)
    u_cross_v = g.cross(u, v)
    return [
        v[i] * c + u_cross_v[i] * s + u[i] * u_dot_v * (1.0 - c)
        for i in range(3)
    ]


# The fields each kind of input knows. An unknown one is refused: ignored, `count_x: 2` built one screw instead of two (#390).
_PLACEMENT_FIELDS = {
    "point": ("type", "position", "direction"),
    "concentric": ("type", "occurrence", "face", "direction"),
}
_PATTERN_FIELDS = {
    "circular": ("type", "count", "axis_point", "axis", "angle"),
    "rectangular": ("type", "count", "spacing", "directions"),
}
_FASTENER_FIELDS = ("washer_head", "washer_nut", "length_override")
_PLACEMENT_HELP = ("a point in assembly coordinates {'position': [x, y, z], 'direction': [0, 0, -1]} or an existing hole "
                   "{'occurrence': 'Lid:1', 'face'?: 'F2:side', 'direction'?: [0, 0, -1]}")
_PATTERN_HELP = ("{'type': 'rectangular', 'count': [2, 2], 'spacing': [44, 24], 'directions'?: [[1, 0, 0], [0, 1, 0]]} or "
                 "{'type': 'circular', 'count': 4, 'axis_point': [0, 0, 0], 'axis': [0, 0, 1], 'angle'?: 360}")


def _placement_kind(placement: dict) -> str:
    kind = placement.get("type")
    if kind is None:
        return "point" if "position" in placement else "concentric"
    return {"linear": "point", "hole": "concentric"}.get(kind, kind)


def _pattern_kind(pattern: dict) -> str:
    kind = (pattern.get("type") or "").strip().lower()
    return {"circle": "circular", "grid": "rectangular"}.get(kind, kind)


def _known_fields(value: dict | None, fields: tuple | None) -> dict | None:
    """`value` without fields that never had an effect: an older file may have stored them, editing it must still work."""
    if not value or fields is None:
        return value
    return {k: v for k, v in value.items() if k in fields or k.endswith("_local")}


def _occurrence_name(name: str, names: list[str]) -> str:
    """The occurrence called `name`; a part name without its instance number counts when only one instance has it."""
    if name in names:
        return name
    same = [n for n in names if n.rsplit(":", 1)[0] == str(name)]
    if len(same) == 1:
        return same[0]
    raise ValueError(f"occurrence {name!r} not found in assembly" + (" by that name alone" if same else "")
                     + f" (available: {', '.join(same or names) or 'none'})")


def _checked_input(doc, placement: dict, pattern: dict | None, fasteners: dict | None) -> dict:
    """Refuse unknown fields in placement, pattern and fasteners; returns the placement with the full occurrence name."""
    def refuse(what, value, fields, help_text):
        unknown = [k for k in value if k not in fields and not k.endswith("_local")]
        if unknown:
            raise ValueError(f"unknown field(s) in {what}: {', '.join(map(repr, unknown))}; use {help_text}")

    kind = _placement_kind(placement)
    if kind in _PLACEMENT_FIELDS:
        refuse("placement", placement, _PLACEMENT_FIELDS[kind], _PLACEMENT_HELP)
    if kind == "concentric" and not placement.get("occurrence"):
        raise ValueError(f"concentric/hole placement requires 'occurrence', a point placement 'position'; use {_PLACEMENT_HELP}")
    if pattern and _pattern_kind(pattern) in _PATTERN_FIELDS:
        refuse("pattern", pattern, _PATTERN_FIELDS[_pattern_kind(pattern)], _PATTERN_HELP)
    refuse("fasteners", fasteners or {}, _FASTENER_FIELDS,
           "{'washer_head'?: bool, 'washer_nut'?: bool, 'length_override'?: length in mm}")
    if kind == "concentric":
        names = [o["name"] for o in links._occurrences(doc.session).values()]
        placement = dict(placement, occurrence=_occurrence_name(placement["occurrence"], names))
    return placement


def _generate_pattern_rays(p0: list[float], dir_w: list[float], pattern: dict | None) -> list[tuple[list[float], list[float]]]:
    """Generate (position, direction) rays for each instance in a pattern starting from (p0, dir_w)."""
    if not pattern:
        return [(list(p0), list(dir_w))]

    p_type = (pattern.get("type") or "").strip().lower()
    if p_type in ("circular", "circle"):
        count = int(pattern.get("count", 1))
        if count < 1:
            raise ValueError(f"pattern count must be >= 1, got {count}")
        axis_pt = [float(x) for x in pattern.get("axis_point", [0.0, 0.0, 0.0])]
        axis = [float(x) for x in pattern.get("axis", [0.0, 0.0, 1.0])]
        if g.norm(axis) < 1e-6:
            raise ValueError("pattern axis cannot be zero vector")
        u = g.unit(axis)
        total_angle_deg = float(pattern.get("angle", 360.0))

        rays = []
        for k in range(count):
            if count == 1:
                ang = 0.0
            elif abs(total_angle_deg - 360.0) < 1e-4:
                ang = k * (2.0 * math.pi / count)
            else:
                ang = math.radians(k * (total_angle_deg / (count - 1)))
            v = [p0[i] - axis_pt[i] for i in range(3)]
            v_rot = _rotate_vector_around_axis(v, u, ang)
            pk = [axis_pt[i] + v_rot[i] for i in range(3)]
            dk = g.unit(_rotate_vector_around_axis(dir_w, u, ang))
            rays.append((pk, dk))
        return rays

    if p_type in ("rectangular", "grid"):
        count = pattern.get("count", [1, 1])
        if isinstance(count, int):
            count = [count, 1]
        nx, ny = int(count[0]), int(count[1])
        if nx < 1 or ny < 1:
            raise ValueError(f"rectangular pattern count must be >= 1 in both directions, got {count}")
        spacing = pattern.get("spacing", [0.0, 0.0])
        if isinstance(spacing, (int, float)):
            spacing = [float(spacing), float(spacing)]
        dx, dy = float(spacing[0]), float(spacing[1])
        if (nx > 1 and abs(dx) < 1e-3) or (ny > 1 and abs(dy) < 1e-3):
            raise ValueError(f"rectangular pattern with count {[nx, ny]} needs a spacing in mm for each direction with more than one "
                             f"screw, got {spacing}: all screws would sit on the same point")
        dirs = pattern.get("directions", [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
        dir1, dir2 = dirs[0], dirs[1]
        if g.norm(dir1) < 1e-6 or g.norm(dir2) < 1e-6:
            raise ValueError("rectangular pattern directions cannot be zero vector")
        u1, u2 = g.unit(dir1), g.unit(dir2)

        rays = []
        for ix in range(nx):
            for iy in range(ny):
                offset = g.add(g.scale(u1, ix * dx), g.scale(u2, iy * dy))
                pk = g.add(p0, offset)
                rays.append((pk, list(dir_w)))
        return rays

    raise ValueError(f"unsupported pattern type: {pattern.get('type')!r} (must be 'circular' or 'rectangular'); use {_PATTERN_HELP}")


def _rotation_to_dir(target_dir: list[float]) -> dict | None:
    """Compute rotation dict for links.insert to align default axis [0, 0, -1] with target_dir."""
    u = [0.0, 0.0, -1.0]
    v = g.unit(target_dir)
    dot = g.dot(u, v)
    if dot > 0.999999:
        return None
    if dot < -0.999999:
        return {"axis": [1.0, 0.0, 0.0], "angle": 180.0}
    axis = g.unit(g.cross(u, v))
    angle = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
    return {"axis": axis, "angle": angle}


def _parse_placement(ws_or_doc, doc_or_placement, placement: dict | None = None) -> tuple[list[float], list[float]]:
    """Extract world ray origin (position) and unit direction from `placement`."""
    if placement is None:
        doc = ws_or_doc
        placement = doc_or_placement
        from .documents import Workspace
        ws = Workspace(doc.path.parent)
    else:
        ws = ws_or_doc
        doc = doc_or_placement

    p_type = placement.get("type")
    if p_type is None:
        p_type = "point" if "position" in placement else "concentric"

    if p_type in ("point", "linear"):
        pos = placement.get("position")
        if not pos or len(pos) != 3:
            raise ValueError("placement 'position' must be a 3D coordinate [x, y, z]")
        pos = [float(x) for x in pos]
        d = placement.get("direction")
        if d:
            if len(d) != 3 or g.norm(d) < 1e-6:
                raise ValueError("placement 'direction' must be a non-zero 3D vector")
            dir_w = g.unit([float(x) for x in d])
        else:
            dir_w = [0.0, 0.0, -1.0]
        return pos, dir_w

    if p_type in ("concentric", "hole"):
        occ_name = placement.get("occurrence")
        if not occ_name:
            raise ValueError("concentric/hole placement requires 'occurrence'")
        s = doc.session
        occs = {o["name"]: o for o in links._occurrences(s).values()}
        if occ_name not in occs:
            raise ValueError(f"occurrence {occ_name!r} not found in assembly")
        occ = occs[occ_name]
        lmap = links._links(s)
        link = lmap.get(occ["component"])
        if not link:
            raise ValueError(f"occurrence {occ_name!r} has no linked part file")
        reader = ws.reader(link["file"])
        try:
            faces = links._part_faces(reader)
            binfo = reader.cmd("document.inspect", {"measure": True}).get("bodies", [])
            edges_by_body = {}
            bbox_by_body = {b["name"]: b.get("bbox") for b in binfo}
            for b in binfo:
                edges_by_body[b["name"]] = reader.cmd("model.edges", {"body": b["name"]}).get("edges", [])
        finally:
            reader.close()

        cyls = [f for f in faces if f.get("cylinder")]
        if not cyls:
            raise ValueError(f"no cylindrical hole found in {occ_name!r}: without a hole give a point placement, "
                             "{'position': [x, y, z], 'direction': [0, 0, -1]} in assembly coordinates")

        want_face = placement.get("face")
        selected_cyl = None
        if want_face:
            for f in cyls:
                if f["name"] == want_face:
                    selected_cyl = f
                    break
            if not selected_cyl:
                raise ValueError(f"cylindrical face {want_face!r} not found in {occ_name!r}")
        else:
            # Filter internal hole cylinders
            hole_cyls = [
                f for f in cyls
                if any(k in f.get("name", "").lower() for k in (":bore:", ":cut:", "hole"))
            ]
            if hole_cyls:
                selected_cyl = hole_cyls[0]
            elif len(cyls) > 1:
                # If multiple cylinders and no name tag, pick the one with smaller radius (inner hole vs outer pin/boss)
                selected_cyl = min(cyls, key=lambda f: f["cylinder"]["radius"])
            else:
                selected_cyl = cyls[0]

        c = selected_cyl["cylinder"]
        axis_w = g.unit(g.apply_dir(occ["transform"], c["axis"]))
        orig_w = g.apply_point(occ["transform"], c["origin"])

        req_d = placement.get("direction")
        if req_d:
            if len(req_d) != 3 or g.norm(req_d) < 1e-6:
                raise ValueError("placement 'direction' must be a non-zero 3D vector")
            dir_req = g.unit([float(x) for x in req_d])
            if g.dot(axis_w, dir_req) < 0:
                axis_w = g.scale(axis_w, -1.0)
        else:
            if axis_w[2] > 1e-4:
                axis_w = g.scale(axis_w, -1.0)

        # Ensure orig_w is at the entrance of selected_cyl along axis_w
        b_name = selected_cyl.get("body")
        cyl_edges = [e for e in edges_by_body.get(b_name, []) if g.edge_touches(e["name"], selected_cyl["name"])]
        if cyl_edges:
            cyl_pts = [e["start"] for e in cyl_edges] + [e["end"] for e in cyl_edges]
            cyl_pts_w = [g.apply_point(occ["transform"], pt) for pt in cyl_pts]
            projs = [g.dot(g.sub(pw, orig_w), axis_w) for pw in cyl_pts_w]
            orig_w = g.add(orig_w, g.scale(axis_w, min(projs)))

        return orig_w, axis_w

    raise ValueError(f"unsupported placement type: {p_type!r}")


def _edge_polyline(e: dict, normal: list[float], segments: int = 16) -> list[list[float]]:
    """Points along an edge: [start, end] for a line, sampled points for an arc or full circle."""
    a, m, b = e["start"], e.get("mid"), e["end"]
    if m is None:
        return [a, b]
    if g.norm(g.sub(a, b)) < 1e-9:
        # Full circle: start == end, mid is the opposite point
        center = g.scale(g.add(a, m), 0.5)
        sweep = 2 * math.pi
        w = g.unit(normal)
    else:
        ab, am = g.sub(b, a), g.sub(m, a)
        n = g.cross(ab, am)
        nn = g.dot(n, n)
        if nn < 1e-12 * max(g.dot(ab, ab), 1e-12) ** 2:
            return [a, b]  # straight
        center = g.add(a, g.scale(g.add(g.scale(g.cross(n, ab), g.dot(am, am)),
                                        g.scale(g.cross(am, n), g.dot(ab, ab))), 1 / (2 * nn)))
        w = g.unit(n)
        sweep = None
    u = g.unit(g.sub(a, center))
    v = g.cross(w, u)
    r = g.norm(g.sub(a, center))
    if sweep is None:
        def ang(p):
            d = g.sub(p, center)
            t = math.atan2(g.dot(d, v), g.dot(d, u))
            return t if t > 1e-12 else t + 2 * math.pi
        # Sweep from start to end the way round that passes mid
        sweep = ang(b)
        if ang(m) > sweep:
            sweep -= 2 * math.pi
    pts = []
    for i in range(segments + 1):
        t = sweep * i / segments
        pts.append(g.add(center, g.add(g.scale(u, r * math.cos(t)), g.scale(v, r * math.sin(t)))))
    return pts


def _edge_loops(f_edges: list[dict], tol: float = 1e-4) -> list[list[dict]]:
    """Group a face's edges into closed loops by chaining shared end points."""
    left = list(f_edges)
    loops = []
    while left:
        loop = [left.pop(0)]
        start, cur = loop[0]["start"], loop[0]["end"]
        while g.norm(g.sub(cur, start)) > tol:
            nxt = next((e for e in left if g.norm(g.sub(e["start"], cur)) <= tol
                        or g.norm(g.sub(e["end"], cur)) <= tol), None)
            if nxt is None:
                break
            left.remove(nxt)
            loop.append(nxt)
            cur = nxt["end"] if g.norm(g.sub(nxt["start"], cur)) <= tol else nxt["start"]
        loops.append(loop)
    return loops


def _point_in_face(x_loc: list[float], f: dict, f_edges: list[dict], cyl_faces: dict | None = None) -> bool:
    """Check if point x_loc lies within the outer boundary of planar face f (arcs as polylines).
    Inner loops are ignored on purpose: a bolt through an existing hole still penetrates the part."""
    if not f_edges:
        return True
    n = f.get("plane_normal")
    if not n:
        return True
    abs_n = [abs(x) for x in n]
    drop = abs_n.index(max(abs_n))
    i1, i2 = [i for i in (0, 1, 2) if i != drop]

    def area(polylines):
        pts = [p for pl in polylines for p in pl]
        return ((max(p[i1] for p in pts) - min(p[i1] for p in pts))
                * (max(p[i2] for p in pts) - min(p[i2] for p in pts)))

    loops = [[_edge_polyline(e, n) for e in loop] for loop in _edge_loops(f_edges)]
    outer = max(loops, key=area)
    pts = [p for pl in outer for p in pl]
    margin = 1e-3
    for i in range(3):
        if not (min(p[i] for p in pts) - margin <= x_loc[i] <= max(p[i] for p in pts) + margin):
            return False

    # Even-odd ray crossing over the outer loop
    px, py = x_loc[i1], x_loc[i2]
    crossings = 0
    for pl in outer:
        for p, q in zip(pl, pl[1:]):
            x1, y1 = p[i1], p[i2]
            x2, y2 = q[i1], q[i2]
            if (y1 <= py < y2) or (y2 <= py < y1):
                x_int = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                if x_int >= px - 1e-6:
                    crossings += 1
    return (crossings % 2) == 1


def _ray_faces(ws, file, session=None) -> dict:
    """What a ray through a part file needs: its faces, per body the edges and the bounding box, and the ids of its features.
    `session`: where the part is open, when its unsaved state counts."""
    reader = session or ws.reader(file)
    try:
        info = reader.cmd("document.inspect", {"measure": True})
        bodies = info.get("bodies", [])
        return {"faces": links._part_faces(reader), "boxes": {b["name"]: b.get("bbox") for b in bodies},
                "edges": {b["name"]: reader.cmd("model.edges", {"body": b["name"]}).get("edges", []) for b in bodies},
                "features": {f["name"]: f["id"] for f in info.get("timeline", [])}}
    finally:
        if session is None:
            reader.close()


def _drilled_as(ws, file, names, session=None) -> dict:
    """{name: how it is drilled} of the hole features `names` in a part file: "shape" (simple, counterbore or countersink), "thread", "position",
    and in mm "diameter", "depth" (None: through everything), "cb_diameter", "cb_depth" and "cs_diameter"; None for a feature that is no hole or
    is suppressed. `session` as in _ray_faces."""
    out, reader = {}, session or ws.reader(file)
    try:
        for name in names:
            f = reader.cmd("timeline.inspect", {"feature": name})
            d = f.get("definition") or {}
            how = d.get("hole") or {}

            def mm(x):
                return None if x is None else round(g.eval_length(reader, x, default=-1.0), 4)

            out[name] = None if f.get("type") != "hole" or f.get("suppressed") or f.get("error") else {
                "shape": how.get("type") if how.get("type") in ("counterbore", "countersink") else "simple", "thread": d.get("thread"),
                "position": d.get("position"), "diameter": mm(d.get("diameter")), "depth": mm(d.get("depth")),
                **{k: mm(how.get(k)) for k in ("cb_diameter", "cb_depth", "cs_diameter")}}
        return out
    finally:
        if session is None:
            reader.close()


def _wrong_hole(conn: dict, first: bool, last: bool, hole: dict | None, reach: float) -> tuple[str | None, str | None]:
    """(why `hole` (_drilled_as) is not the one `conn` needs in this plate, else None; what is to be drilled anew in it, else None). `first`
    and `last`: the plate's place in the stack. `reach`: how deep a hole must go to leave the plate."""
    if hole is None:
        return "is no drilled hole, or suppressed", None
    size, kind = conn["size"], conn.get("type", "through") if last else "through"
    sunk = conn.get("countersink") or conn.get("head") == "countersunk"
    bored = not sunk and (conn.get("parameters") or {}).get("counterbore", conn.get("counterbore"))
    shape = "countersink" if first and sunk else "counterbore" if first and bored else "simple"
    if hole["shape"] != shape:
        return f"is a {hole['shape']} hole, not a {shape} one", None
    try:
        thread = hole["thread"] and hole_tables.normalize_size(hole["thread"])
    except ValueError:
        thread = hole["thread"]
    if thread != (size if kind == "blind" else None):
        return f"has {'a ' + str(thread) if thread else 'no'} thread", None
    if kind == "through":
        lo, hi = (hole_tables.clearance_hole(size, f) for f in ("close", "loose"))
    else:
        lo = hi = hole_tables.tap_drill(size) if kind == "blind" else conn.get("mounting_hole_diameter") or hole["diameter"]
    if not lo - 0.05 <= hole["diameter"] <= hi + 0.05:
        return f"has a diameter of {hole['diameter']:g} mm, not {f'{lo:g}' if lo == hi else f'{lo:g} to {hi:g}'} mm", None
    if kind == "through":
        if hole["depth"] is not None and hole["depth"] < reach - 1e-2:
            return f"is {hole['depth']:g} mm deep and does not go through", None
    elif (need := conn.get("drill_depth" if kind == "blind" else "mounting_hole_depth")) and hole["depth"] is not None and hole["depth"] < need - 1e-2:
        return None, f"is {hole['depth']:g} mm deep, it was {need:g} mm for this screw"
    want = {}
    if shape == "counterbore":
        cb = hole_tables.counterbore(size, with_washer=bool(conn.get("washer_head")))
        want = {"cb_diameter": cb["diameter"], "cb_depth": cb["depth"]}
    elif shape == "countersink" and conn.get("cs_diameter"):
        want = {"cs_diameter": conn["cs_diameter"]}
    off = [f"{hole[k] or 0:g} instead of {v:g} mm" for k, v in want.items() if abs((hole[k] or 0) - v) > 0.05]
    return None, f"has another {shape} ({', '.join(off)})" if off else None


def _own_faces(part: dict, p_info: dict) -> set[int]:
    """The ids of the features a connection drilled into a part: `p_info` is its entry in `parts`, `part` what `_ray_faces` returned."""
    return {part["features"][n] for n in p_info.get("hole_features") or [p_info.get("hole_feature")] if n in part["features"]}


def _ray_hits(part: dict, t_occ, p0: list[float], dir_w: list[float], without=()) -> list[tuple]:
    """Where the line p0 + s * dir_w meets the planar faces of a part (`_ray_faces`), sorted: (s, direction * face normal, face name,
    world point, part point). Holes in a face are ignored; faces of the features `without` (ids), such as the floor of a counterbore,
    are left out, so a drilled part gives the same as before."""
    t_inv = g.invert_rigid(t_occ)
    cyl_faces = {f["name"]: f for f in part["faces"] if f.get("cylinder")}
    hits = []
    for f in part["faces"]:
        norm_loc = f.get("plane_normal")
        pt_loc = f.get("point")
        if not norm_loc or not pt_loc or g._feature_id_from_name(f["name"]) in without:
            continue
        norm_w = g.unit(g.apply_dir(t_occ, norm_loc))
        pt_w = g.apply_point(t_occ, pt_loc)
        denom = g.dot(dir_w, norm_w)
        if abs(denom) < 1e-6:
            continue
        s_val = g.dot(g.sub(pt_w, p0), norm_w) / denom
        x_w = g.add(p0, g.scale(dir_w, s_val))
        x_loc = g.apply_point(t_inv, x_w)

        b_name = f.get("body")
        # A hit on the extended plane of a face whose edges were not found (e.g. a chamfer) would pass
        # _point_in_face; outside its body's box it cannot be on the face
        box = part["boxes"].get(b_name)
        if box and any(not (box["min"][i] - 1e-3 <= x_loc[i] <= box["max"][i] + 1e-3) for i in range(3)):
            continue
        f_edges = [e for e in part["edges"].get(b_name, []) if g.edge_touches(e["name"], f["name"])]
        if not _point_in_face(x_loc, f, f_edges, cyl_faces):
            continue
        hits.append((s_val, denom, f["name"], x_w, x_loc))
    hits.sort(key=lambda h: h[0])
    return hits


def _find_penetrations(ws, doc, p0: list[float], dir_w: list[float]) -> list[dict]:
    """Find all linked part occurrences penetrated by ray p0 + s * dir_w, sorted along the ray."""
    s = doc.session
    occs = links._occurrences(s)
    lmap = links._links(s)

    penetrated = []
    for oid, occ in occs.items():
        if occ["component"] not in lmap:
            continue
        link = lmap[occ["component"]]
        hits = [h for h in _ray_hits(_ray_faces(ws, link["file"]), occ["transform"], p0, dir_w) if h[0] >= -1e-4]
        if len(hits) >= 2:
            entry = hits[0]
            exit_pt = hits[-1]
            thickness = exit_pt[0] - entry[0]
            if thickness > 1e-3:
                penetrated.append({
                    "occurrence": occ,
                    "file": link["file"],
                    "s_entry": entry[0],
                    "s_exit": exit_pt[0],
                    "thickness": thickness,
                    "entry_world": entry[3],
                    "exit_world": exit_pt[3],
                    "entry_loc": entry[4],
                    "exit_loc": exit_pt[4],
                    "entry_face": entry[2],
                    "exit_face": exit_pt[2],
                })

    penetrated.sort(key=lambda p: p["s_entry"])
    return penetrated


def _matches_part_name(occ_name: str, part_query: str) -> bool:
    """Check if occurrence name matches part_query (allowing with or without instance suffix ':n')."""
    if occ_name == part_query:
        return True
    c_base, _, c_idx = occ_name.partition(":")
    q_base, _, q_idx = part_query.partition(":")
    if q_idx:
        return (c_base == q_base and c_idx == q_idx) or (c_base == part_query or occ_name == part_query)
    return c_base == q_base


def _filter_penetrations_by_parts(penetrations: list[dict], parts: list[str]) -> list[dict]:
    """Filter penetrations to only the specified occurrence names in ray order, ending after the last named part."""
    if not parts:
        return penetrations
    filtered = []
    pen_idx = 0
    for part_name in parts:
        matched = None
        while pen_idx < len(penetrations):
            cand = penetrations[pen_idx]
            pen_idx += 1
            if _matches_part_name(cand["occurrence"]["name"], part_name):
                matched = cand
                break
        if matched is None:
            all_names = [p["occurrence"]["name"] for p in penetrations]
            raise ValueError(
                f"specified part {part_name!r} not penetrated by placement ray in expected order (penetrated: {all_names})"
            )
        filtered.append(matched)
    return filtered


def linked_files(s) -> dict[str, str]:
    """{occurrence: the part file it is linked to now} of the assembly in session `s`."""
    files = {c: ln["file"] for c, ln in links._links(s).items() if ln.get("file")}
    return {o["name"]: files[o["component"]] for o in links._occurrences(s).values() if o["component"] in files}


def _as_linked(conn: dict, files: dict) -> dict:
    """`conn` with its plates and anchors on the files their parts are linked to now (`files`: linked_files), which can have been
    exchanged (component.relink) since it was made (#499); an exchanged plate keeps the recorded one as `made_in`. `conn` itself when
    nothing was exchanged."""
    def now(entry):
        file = files.get((entry or {}).get("occurrence"))
        if not file or not entry.get("file") or Path(file).resolve() == Path(entry["file"]).resolve():
            return entry
        return {**entry, "file": str(file), "made_in": entry["file"]}

    parts = [now(p) for p in conn.get("parts") or []]
    if not any("made_in" in p for p in parts):
        return conn
    out = {**conn, "parts": parts}
    if conn.get("anchor"):
        out["anchor"] = now(conn["anchor"])
    if conn.get("anchors"):
        out["anchors"] = [now(a) for a in conn["anchors"]]
    if conn.get("instances"):
        out["instances"] = [{**i, "anchor": now(i.get("anchor"))} for i in conn["instances"]]
    return out


def _with_holes(ws, doc, id: str, conn: dict, faces: dict, live: dict | None = None) -> dict:
    """Connection `id` as `conn` (from _as_linked), its exchanged plates with `no_hole`, the holes that the file linked now does not have for it,
    and `why`: no hole of that name at the place, another connection's, or one the screw does not fit. `misfit`: what is to be drilled anew in
    holes that are there. `faces`: {file: _ray_faces}, filled here; `live`: {file: session} of parts whose unsaved state counts."""
    parts = conn.get("parts") or []
    if not any("made_in" in p for p in parts):
        return conn
    occs = {o["name"]: o["transform"] for o in links._occurrences(doc.session).values()}
    records, live = _hole_records(ws, doc), live or {}
    me = (doc.path.resolve(), id)

    def drilled(p):
        return [n for n in p.get("hole_features") or [p.get("hole_feature")] if n]

    def along(p):
        """The way the screw goes in the coordinates of plate `p`: from the anchor, else from the screw; None when both are gone."""
        a = conn.get("anchor") or {}
        screw, d = conn.get("screw") or next(iter(conn.get("screws") or ()), None), a.get("recorded_dir_local") or a.get("local_dir")
        t, d = (occs[a["occurrence"]], d) if d and a.get("occurrence") in occs else (occs.get(screw), [0, 0, 1])
        way = g.unit(g.apply_dir(g.invert_rigid(occs[p["occurrence"]]), g.apply_dir(t, d))) if t else None
        return way if way is None or t is not occs.get(screw) else g.scale(way, -1.0)  # a screw points at its head

    def places(p):
        if p.get("local_pos"):
            return p.get("pattern_pos") or [p["local_pos"]]
        # a record from before #399 has no places: where the screws are
        screws = conn.get("screws") or [conn.get("screw")]
        if p["occurrence"] not in occs or any(x not in occs for x in screws):
            return []
        inv = g.invert_rigid(occs[p["occurrence"]])
        return [g.apply_point(inv, g.apply_point(occs[x], [0, 0, 0])) for x in screws]

    def owner(file, name, at, way):
        """The other connection whose hole this is: one drilled in this very file, else the first of those exchanged for it too."""
        for (path, cid), q in sorted(records, key=lambda x: ("made_in" in x[1], str(x[0][0]), x[0][1])):
            if (path, cid) == me or name not in drilled(q) or Path(q["file"]).resolve() != file:
                continue
            if "made_in" in q:
                if (str(path), cid) > (str(me[0]), me[1]):
                    continue
                there = dict(zip(drilled(q), q.get("pattern_pos") or [q.get("local_pos")])).get(name)
                if there and g.dist_to_line(there, at, way) > 1e-2:
                    continue  # its own hole is missing there
            return f"{cid!r}" + ("" if path == me[0] else f" of {path.name}")
        return None

    def look(p, i):
        """({hole: why it is not there}, [what is to be drilled anew]) of plate `p`, the `i`th."""
        file, way = Path(p["file"]).resolve(), along(p)
        if file not in faces:
            faces[file] = _ray_faces(ws, str(file), live.get(file))
        part, why, misfit = faces[file], {}, []
        round_ids = {g._feature_id_from_name(f["name"]) for f in part["faces"] if f.get("cylinder")}
        at_of = dict(zip(drilled(p), places(p)))
        for name in drilled(p):
            at, fid = at_of.get(name), part["features"].get(name)
            on_axis = {g._feature_id_from_name(f["name"]) for f in part["faces"]
                       if way and at and (c := f.get("cylinder")) and g.parallel(way, c["axis"], 1e-3) and g.dist_to_line(at, c["origin"], g.unit(c["axis"])) < 1e-2}
            # drilled where a hole of the same or a larger size was already, it left no face of its own
            if fid is None or not on_axis or fid not in on_axis and fid in round_ids:
                why[name] = "that part does not have the hole{s} {n} on the screw axis"
                continue
            if other := owner(file, name, at, way):
                why[name] = f"its hole{{s}} {{n}} there belong{{v}} to {other}"
                continue
            hole = _drilled_as(ws, str(file), [name], live.get(file))[name]
            start = 0.0
            if hole and p.get("local_pos") and all(isinstance(x, (int, float)) for x in hole["position"] or ["?"]):
                start = g.dot(g.sub(hole["position"], at), way)
            hits = _ray_hits(part, g.IDENTITY, at, way)
            wrong, anew = _wrong_hole(conn, i == 0, i == len(parts) - 1, hole, (hits[-1][0] if hits else 0.0) - start)
            if (wrong or anew) and hole:
                try:  # as it was in the plate it was made in: changed there by hand, or by a version with other values
                    was = _drilled_as(ws, p["made_in"], [name])[name]
                    if was and {**was, "position": None} == {**hole, "position": None}:
                        wrong = anew = None
                except (OSError, ValueError, SolidCraftError):
                    pass
            if wrong:
                why[name] = f"its hole{{s}} {{n}} there {wrong}"
            elif anew or abs(start) > 1e-2:
                misfit.append(f"the hole {name!r} in {file.name} {anew or 'does not start on the face the screw enters'}")
        return why, misfit

    out, misfit = [], []
    for i, p in enumerate(parts):
        if "made_in" in p:
            try:
                why, anew = look(p, i)
                misfit += anew
                texts: dict = {}
                for name, text in why.items():
                    texts.setdefault(text, []).append(name)
                p = {**p, "no_hole": list(why), "why": "; ".join(
                    x.format(n=", ".join(map(repr, n)), s="s" if len(n) > 1 else "", v="" if len(n) > 1 else "s") for x, n in texts.items())}
            except (OSError, ValueError, SolidCraftError):
                p = {**p, "no_hole": drilled(p), "unreadable": True, "why": "that file cannot be read"}
        out.append(p)
    return {**conn, "parts": out, "misfit": "; ".join(misfit)}


def _exchanged_text(conn: dict) -> str | None:
    """Which exchanged plates of `conn` (from _with_holes) lack its holes, and what to do; None when they have them."""
    said = [f"{p['occurrence']} is linked to {Path(p['file']).name} now, no longer to {Path(p['made_in']).name}, and {p['why']}"
            for p in conn.get("parts") or [] if p.get("no_hole")]
    return "; ".join(said) + ": link the former file or a copy of it again, or delete the connection and make a new one, which drills the " \
        "plates as they are" if said else None


def holes_named(ws, doc, part_doc, feature: str) -> list[tuple[str, int]]:
    """(connection, index of the plate) in assembly `doc` whose hole the feature `feature` of the open part is. In a plate that was exchanged
    only one at the connection's place counts: another of that name has nothing to do with it (#499)."""
    out, file = [], part_doc.path.resolve()
    conns = doc.metadata().get("bolted_connections", {})
    files = linked_files(doc.session) if conns else {}
    faces: dict = {}
    for cid, c in conns.items():
        c = _as_linked(c, files)
        mine = [i for i, p in enumerate(c.get("parts") or []) if p.get("file") and Path(p["file"]).resolve() == file
                and feature in (p.get("hole_features") or [p.get("hole_feature")])]
        if any("made_in" in c["parts"][i] for i in mine):
            c = _with_holes(ws, doc, cid, c, faces, {file: part_doc.session})
        out += [(cid, i) for i in mine if feature not in c["parts"][i].get("no_hole", ())]
    return out


def _hole_records(ws, doc) -> list[tuple]:
    """((assembly file, connection id), entry of its `parts`) of every bolted connection that can have drilled a part of `doc`: its own,
    those of the subassemblies in it and of the other open assemblies."""
    out = []
    open_docs = [doc] + [d for d in ws.file_docs() if d is not doc and d.kind == ASSEMBLY and not d.dead()]
    seen = {d.path.resolve() for d in open_docs}

    def add(path, meta, files):
        for cid, c in (meta.get("bolted_connections") or {}).items():
            out.extend(((path, cid), p) for p in _as_linked(c, files).get("parts") or [])
        for info in (meta.get("subassemblies") or {}).values():
            file = Path(info.get("file") or "").resolve()
            if file in seen:
                continue
            seen.add(file)
            try:
                inner = interference._file_metadata(ws, file)
            except (OSError, ValueError, SolidCraftError):
                continue  # a missing subassembly is reported by update_links
            add(file, inner, {n: p["file"] for n, p in (info.get("parts") or {}).items() if p.get("file")})

    for d in open_docs:
        meta = d.metadata()
        add(d.path.resolve(), meta, linked_files(d.session) if meta.get("bolted_connections") else {})
    return out


def _drilled_ids(features: dict, file, parts) -> set[int]:
    """The ids of the features in a part file (`features`: {name: id}) that bolted connections (`parts`: their entries) drilled."""
    return set().union(*(_own_faces({"features": features}, p) for p in parts if Path(p["file"]).resolve() == Path(file).resolve()))


def _is_hole_face(name: str) -> bool:
    return any(k in name.lower() for k in (":bore:", ":cut:", "hole"))


def _anchor_state(ws, doc, conn_id: str, conn: dict, anchor: dict, records: list, faces: dict) -> tuple[str | None, str | None]:
    """(state, id of the other connection in `doc` or None) of an anchor that is, or was before #491, the hole of another connection.
    That hole comes and goes with the other connection, so the place where this one was drilled counts instead (`_axis_anchor`):
    'other'. 'left' when the other connection has gone to another axis since. 'lost' when the anchor's face is gone but the connection's
    own hole is still there; whose face it was is not guessed from a hole beside it. None: the anchor is to be resolved as it is.
    `records`: _hole_records; `faces`: {file: _ray_faces}, filled here."""
    if anchor.get("kind") not in ("cylinder", "axis") or not (anchor.get("recorded_pos_local") and anchor.get("recorded_dir_local")):
        return None, None
    mate = anchor.get("with")
    if anchor["kind"] == "axis" and not mate:
        return None, None
    file, here = Path(anchor.get("file", "")).resolve(), doc.path.resolve()
    if file not in faces:
        if not file.is_file():
            return None, None
        try:
            faces[file] = _ray_faces(ws, str(file))
        except (OSError, SolidCraftError):
            return None, None
    part, name = faces[file], anchor.get("face") or ""
    at, along = anchor["recorded_pos_local"], anchor["recorded_dir_local"]
    there = {g._feature_id_from_name(f["name"]) for f in part["faces"] if (c := f.get("cylinder"))
             and g.parallel(c["axis"], along, 1e-4) and g.dist_to_line(at, c["origin"], g.unit(c["axis"])) < 1e-2}
    drilled = {}
    for owner, p in records:
        if owner != (here, conn_id):
            drilled.setdefault(owner, set()).update(_drilled_ids(part["features"], file, [p]))
    if anchor["kind"] == "axis":
        ids = drilled.get((here, mate))
        return ("left", mate) if ids and not there & ids else (None, None)
    for owner, ids in drilled.items():
        if g._feature_id_from_name(name) in ids:
            return "other" if there & ids else "left", owner[1] if owner[0] == here else None
    if any(links._base(f["name"]) == links._base(name) for f in part["faces"]):
        return None, None
    return "lost" if there & _drilled_ids(part["features"], file, conn.get("parts", [])) else None, None


def _axis_anchor(anchor: dict, mate: str | None = None) -> dict:
    """`anchor` without its face: the place in the part where the connection was drilled. `mate`: the connection in whose hole it sat,
    kept as `with` so that it is noticed when that one goes elsewhere."""
    return {**({"with": mate} if mate else {}), **{k: v for k, v in anchor.items() if k not in ("face", "body", "axial", "radius", "dir_sign")}, "type": "drilled", "kind": "axis"}


def _free_other_anchors(ws, doc, id: str) -> None:
    """Before connection `id` goes: anchors of the others in `doc` that sit in a hole of a connection keep their place without it (#491)."""
    meta, faces, changed = doc.metadata(), {}, False
    records, files = None, linked_files(doc.session)
    for cid, c in meta.get("bolted_connections", {}).items():
        if cid == id:
            continue
        places = [(c, "anchor"), *((c["anchors"], k) for k in range(len(c.get("anchors") or ()))), *((i, "anchor") for i in c.get("instances") or ())]
        for holder, key in places:
            anchor = holder.get(key) if isinstance(holder, dict) else holder[key]
            if not anchor or anchor.get("kind") != "cylinder":
                continue
            records = _hole_records(ws, doc) if records is None else records
            anchor = {**anchor, "file": files.get(anchor.get("occurrence")) or anchor.get("file", "")}
            state, mate = _anchor_state(ws, doc, cid, _as_linked(c, files), anchor, records, faces)
            if state in ("other", "left"):
                holder[key], changed = _axis_anchor(anchor, mate), True
    if changed:
        doc.set_metadata(meta)


def _determine_anchor(ws, doc, ray_pos: list[float], ray_dir: list[float], penetrations: list[dict], drilled: list[dict]) -> dict:
    """Determine geometric anchor for a bolted connection instance.
    Priority 1: Coaxial cylindrical face (boss/dome or pre-existing hole) in carrier/penetrated part.
    Priority 2: Entry face of topmost part with edge distances / local offset in part coordinates.
    `drilled`: `parts` entries of bolted connections, others and this one once its holes are there: their holes are no anchor (#491)."""
    # Priority 1: Check penetrated parts for a coaxial cylinder (carrier part penetrations[-1] first)
    check_order = [penetrations[-1]] + penetrations[:-1] if penetrations else []
    for pen in check_order:
        occ = pen["occurrence"]
        t_occ = occ["transform"]
        t_inv = g.invert_rigid(t_occ)
        p_loc = g.apply_point(t_inv, ray_pos)
        d_loc = g.unit(g.apply_dir(t_inv, ray_dir))

        reader = ws.reader(pen["file"])
        try:
            faces = links._part_faces(reader)
            holes = _drilled_ids({f["name"]: f["id"] for f in reader.cmd("document.inspect", {"measure": False}).get("timeline", [])},
                                 pen["file"], drilled)
        finally:
            reader.close()

        cyl_matches = []
        for f in faces:
            c = f.get("cylinder")
            if not c:
                continue
            if g._feature_id_from_name(f["name"]) in holes:
                continue
            c_axis = g.unit(c["axis"])
            if not g.parallel(d_loc, c_axis, 1e-4):
                continue
            dist = g.dist_to_line(p_loc, c["origin"], c_axis)
            if dist < 1e-3:
                cyl_matches.append(f)

        if cyl_matches:
            hole_cyls = [f for f in cyl_matches if _is_hole_face(f["name"])]
            if hole_cyls:
                selected_cyl = hole_cyls[0]
            elif len(cyl_matches) > 1:
                selected_cyl = min(cyl_matches, key=lambda f: f["cylinder"]["radius"])
            else:
                selected_cyl = cyl_matches[0]

            c = selected_cyl["cylinder"]
            c_axis = g.unit(c["axis"])
            axial = g.dot(g.sub(p_loc, c["origin"]), c_axis)
            dir_sign = 1 if g.dot(d_loc, c_axis) > 0 else -1

            return {
                "type": "concentric",
                "kind": "cylinder",
                "occurrence": occ["name"],
                "file": str(pen["file"]),
                "face": selected_cyl["name"],
                "body": selected_cyl.get("body"),
                "axial": round(axial, 6),
                "radius": round(c["radius"], 6),
                "dir_sign": dir_sign,
                "recorded_pos": [round(x, 6) for x in ray_pos],
                "recorded_dir": [round(x, 6) for x in ray_dir],
                "recorded_pos_local": [round(x, 6) for x in p_loc],
                "recorded_dir_local": [round(x, 6) for x in d_loc],
            }

    # Priority 2: Entry face of topmost part + distance to two edges / local offset
    top_pen = penetrations[0]
    occ = top_pen["occurrence"]
    t_occ = occ["transform"]
    t_inv = g.invert_rigid(t_occ)
    p_loc = top_pen.get("entry_loc") or g.apply_point(t_inv, ray_pos)
    d_loc = g.unit(g.apply_dir(t_inv, ray_dir))

    reader = ws.reader(top_pen["file"])
    try:
        faces = links._part_faces(reader)
        binfo = reader.cmd("document.inspect", {"measure": True}).get("bodies", [])
        edges_by_body = {}
        for b in binfo:
            edges_by_body[b["name"]] = reader.cmd("model.edges", {"body": b["name"]}).get("edges", [])
    finally:
        reader.close()

    entry_face_name = top_pen.get("entry_face")
    named = [fc for fc in faces if fc["name"] == entry_face_name] or \
            [fc for fc in faces if links._base(fc["name"]) == links._base(entry_face_name)]
    f = named[0] if named else None
    if not f and faces:
        for fc in faces:
            n = fc.get("plane_normal")
            if n and abs(g.dot(g.unit(n), g.sub(p_loc, fc["point"]))) < 1e-3 and g.parallel(d_loc, n, 1e-4):
                f = fc
                entry_face_name = fc["name"]
                break

    b_name = f.get("body") if f else None
    body_edges = edges_by_body.get(b_name, [])
    f_edges = _outline(body_edges, entry_face_name) if entry_face_name else []
    n = g.unit(f.get("plane_normal", [0, 0, 1])) if f else [0, 0, 1]
    abs_n = [abs(x) for x in n]
    w_axis = abs_n.index(max(abs_n))
    u_axis, v_axis = [i for i in (0, 1, 2) if i != w_axis]

    anchor_data = {
        "type": "offset",
        "kind": "plane",
        "occurrence": occ["name"],
        "file": str(top_pen["file"]),
        "face": entry_face_name or (f["name"] if f else None),
        "body": b_name,
        "plane_normal": [round(x, 6) for x in n],
        "local_pos": [round(x, 6) for x in p_loc],
        "local_dir": [round(x, 6) for x in d_loc],
        "offset": [round(x, 6) for x in g.sub(p_loc, f.get("centroid", p_loc))] if f else [0, 0, 0],
        # the point on the face, as _resolve_anchor returns it: a start point above the plate is no movement (#399)
        "recorded_pos": [round(x, 6) for x in g.apply_point(t_occ, p_loc)],
        "recorded_dir": [round(x, 6) for x in ray_dir],
    }

    if f_edges:
        pts = [e["start"] for e in f_edges] + [e["end"] for e in f_edges]
        u_min = min(pt[u_axis] for pt in pts)
        u_max = max(pt[u_axis] for pt in pts)
        v_min = min(pt[v_axis] for pt in pts)
        v_max = max(pt[v_axis] for pt in pts)

        if abs(p_loc[u_axis] - u_min) <= abs(p_loc[u_axis] - u_max):
            ref_u = "min"
            offset_u = p_loc[u_axis] - u_min
        else:
            ref_u = "max"
            offset_u = p_loc[u_axis] - u_max

        if abs(p_loc[v_axis] - v_min) <= abs(p_loc[v_axis] - v_max):
            ref_v = "min"
            offset_v = p_loc[v_axis] - v_min
        else:
            ref_v = "max"
            offset_v = p_loc[v_axis] - v_max

        anchor_data.update({
            "axes": [u_axis, v_axis, w_axis],
            "numbered_edges": True,
            "ref_u": ref_u,
            "offset_u": round(offset_u, 6),
            "ref_v": ref_v,
            "offset_v": round(offset_v, 6),
        })

    return anchor_data


def _outline(edges: list[dict], face: str, numbered: bool = True) -> list[dict]:
    """The edges of a face or of another piece of it. `numbered` False: as an anchor recorded before #486 was measured, without the numbered
    edges ("~1") the face comes second in; from other edges its offset would mean another place."""
    touches = g.edge_touches if numbered else g.names_face
    return [e for e in edges if touches(e["name"], face)
            or links._base(face) in [links._base(x) for x in (g.edge_base(e["name"]) if numbered else e["name"]).split("|")]]


def _resolve_anchor(ws, doc, anchor: dict) -> tuple[str, list[float] | None, list[float] | None]:
    """Resolve an anchor's current world position and direction in `doc`.
    Returns (status, world_pos, world_dir) where status is 'ok' or 'anchor_lost'."""
    occs = {o["name"]: o for o in links._occurrences(doc.session).values()}
    occ_name = anchor.get("occurrence")
    if not occ_name or occ_name not in occs:
        return "anchor_lost", None, None
    occ = occs[occ_name]

    fpath = Path(anchor.get("file", ""))
    if not fpath.is_file():
        return "anchor_lost", None, None

    if anchor.get("kind") == "axis":
        t_occ = occ["transform"]
        return "ok", g.apply_point(t_occ, anchor["recorded_pos_local"]), g.unit(g.apply_dir(t_occ, anchor["recorded_dir_local"]))

    try:
        reader = ws.reader(str(fpath))
        try:
            faces = links._part_faces(reader)
            binfo = reader.cmd("document.inspect", {"measure": True}).get("bodies", [])
            edges_by_body = {b["name"]: reader.cmd("model.edges", {"body": b["name"]}).get("edges", []) for b in binfo}
        finally:
            reader.close()
    except Exception:
        return "anchor_lost", None, None

    face_name = anchor.get("face")
    named = [fc for fc in faces if fc["name"] == face_name] or \
            [fc for fc in faces if links._base(fc["name"]) == links._base(face_name)]
    if not named:
        return "anchor_lost", None, None
    f = named[0]
    if len(named) > 1 and anchor.get("local_pos"):
        # the face was split (solid.split_face): the piece the fastener sits on
        f = min(named, key=lambda fc: g.norm(g.sub(fc.get("centroid") or fc.get("point") or [0, 0, 0], anchor["local_pos"])))

    kind = anchor.get("kind")
    if kind == "cylinder":
        c = f.get("cylinder")
        if not c:
            return "anchor_lost", None, None
        t_occ = occ["transform"]
        c_axis = g.unit(c["axis"])
        # Work in part coordinates so the anchor follows its occurrence when that moves or turns.
        # Anchors recorded before 2026-10-27 only have world values; read them in the current frame.
        t_inv = g.invert_rigid(t_occ)
        rec_pos = anchor.get("recorded_pos_local") or g.apply_point(t_inv, anchor.get("recorded_pos"))
        rec_dir = anchor.get("recorded_dir_local") or g.apply_dir(t_inv, anchor.get("recorded_dir", [0, 0, -1]))

        # Project the recorded point onto the (possibly moved) cylinder axis, keeping its height
        proj_dist = g.dot(g.sub(rec_pos, c["origin"]), c_axis)
        new_p_world = g.apply_point(t_occ, g.add(c["origin"], g.scale(c_axis, proj_dist)))
        new_d_loc = c_axis if g.dot(c_axis, rec_dir) >= 0 else g.scale(c_axis, -1.0)
        new_d_world = g.unit(g.apply_dir(t_occ, new_d_loc))

        return "ok", new_p_world, new_d_world

    if kind == "plane":
        if "axes" in anchor and "ref_u" in anchor and "ref_v" in anchor:
            u_axis, v_axis, w_axis = anchor["axes"]
            b_edges = edges_by_body.get(f.get("body"), [])
            f_edges = _outline(b_edges, f["name"], bool(anchor.get("numbered_edges")))
            if f_edges:
                pts = [e["start"] for e in f_edges] + [e["end"] for e in f_edges]
                u_min = min(pt[u_axis] for pt in pts)
                u_max = max(pt[u_axis] for pt in pts)
                v_min = min(pt[v_axis] for pt in pts)
                v_max = max(pt[v_axis] for pt in pts)
                new_u = u_min + anchor["offset_u"] if anchor["ref_u"] == "min" else u_max + anchor["offset_u"]
                new_v = v_min + anchor["offset_v"] if anchor["ref_v"] == "min" else v_max + anchor["offset_v"]
                n = g.unit(f.get("plane_normal", [0, 0, 1]))
                pt0 = f.get("point", [0, 0, 0])
                if abs(n[w_axis]) > 1e-4:
                    new_w = pt0[w_axis] - (n[u_axis] * (new_u - pt0[u_axis]) + n[v_axis] * (new_v - pt0[v_axis])) / n[w_axis]
                else:
                    new_w = pt0[w_axis]
                p_loc = [0.0, 0.0, 0.0]
                p_loc[u_axis] = new_u
                p_loc[v_axis] = new_v
                p_loc[w_axis] = new_w
                p_world = g.apply_point(occ["transform"], p_loc)
                loc_dir = anchor.get("local_dir", [0, 0, -1])
                d_world = g.unit(g.apply_dir(occ["transform"], loc_dir))
                return "ok", p_world, d_world
        p_loc = anchor.get("local_pos")
        if p_loc:
            p_world = g.apply_point(occ["transform"], p_loc)
            loc_dir = anchor.get("local_dir", [0, 0, -1])
            d_world = g.unit(g.apply_dir(occ["transform"], loc_dir))
            return "ok", p_world, d_world
        return "anchor_lost", None, None

    return "anchor_lost", None, None


def _check_anchor_movement(anchor: dict, new_pos: list[float], new_dir: list[float]) -> tuple[bool, list[float]]:
    """Check if anchor has moved by more than 1e-3 mm in position or axis."""
    rec_pos = anchor.get("recorded_pos")
    rec_dir = anchor.get("recorded_dir")
    if not rec_pos or not rec_dir:
        return False, [0.0, 0.0, 0.0]
    shift = g.sub(new_pos, rec_pos)
    shift_len = g.norm(shift)
    dir_diff = g.norm(g.sub(new_dir, rec_dir))
    if shift_len > 1e-3 or dir_diff > 1e-3:
        return True, [round(x, 6) for x in shift]
    return False, [0.0, 0.0, 0.0]


def _check_part_collisions(doc, penetrated: list[dict]) -> None:
    """Check for solid body interferences between parts in the bolted stack before drilling.
    Clamping faces touching each other are valid and report count: 0 in inspect.interference.
    Raises ValueError with details (colliding parts, center point, bbox, volume, advice) if bodies penetrate."""
    s = doc.session
    comps = s.cmd("component.list").get("components", [])

    body_to_occ = {}
    bolted_occ_names = {p["occurrence"]["name"] for p in penetrated}
    bolted_bodies = set()

    for c in comps:
        occ_names = [o["name"] for o in c.get("occurrences", [])]
        occ_label = occ_names[0] if occ_names else c["name"]
        for b in c.get("bodies", []):
            body_to_occ[b] = (occ_label, c["name"])
            if any(o in bolted_occ_names for o in occ_names):
                bolted_bodies.add(b)

    if len(bolted_bodies) < 2:
        return

    try:
        interf_res = s.cmd("inspect.interference", {"bodies": list(bolted_bodies)})
    except Exception as e:
        err_msg = str(e)
        if any(term in err_msg for term in ("shell boundaries", "cavity ownership", "lumps", "intersect")):
            part_names = sorted(list(bolted_occ_names))
            raise ValueError(
                f"collision detected between bolted parts {part_names}: "
                f"overlapping bodies cause intersecting boundaries ({err_msg}); "
                f"adjust component positions or dimensions so bodies touch at clamping faces without penetrating each other"
            ) from None
        raise

    interferences = interf_res.get("interferences", [])
    for item in interferences:
        vol = item.get("volume_mm3", 0.0)
        bbox = item.get("bbox", {})
        bmin = bbox.get("min")
        bmax = bbox.get("max")
        if vol <= 1e-4 and not (bmin and bmax and any(bmax[i] - bmin[i] > 1e-3 for i in range(3))):
            continue

        b_a = item.get("a")
        b_b = item.get("b")
        occ_a = body_to_occ.get(b_a, (b_a, b_a))[0]
        occ_b = body_to_occ.get(b_b, (b_b, b_b))[0]
        center = item.get("center")

        loc_str = ""
        if center is not None:
            c_coords = [0.0 if abs(round(x, 2)) == 0.0 else round(x, 2) for x in center]
            loc_str += f"at center point {c_coords}"
        if bmin is not None and bmax is not None:
            min_coords = [0.0 if abs(round(x, 2)) == 0.0 else round(x, 2) for x in bmin]
            max_coords = [0.0 if abs(round(x, 2)) == 0.0 else round(x, 2) for x in bmax]
            loc_str += f" (bounding box min {min_coords}, max {max_coords}, volume {vol:.2f} mm³)"

        occ_desc = f"bolted parts {occ_a!r} and {occ_b!r}" if occ_a != occ_b else f"bolted part {occ_a!r} (bodies {b_a!r} and {b_b!r})"
        raise ValueError(
            f"collision detected between {occ_desc}: overlapping bodies {loc_str}; "
            f"adjust component positions or dimensions so bodies touch at clamping faces without penetrating each other"
        )


STACK_GAP = 0.05  # mm between two plates still taken as touching


def _stack_height(plates: list[dict], into_last: bool) -> float:
    """What the screw spans, from the first plate to the far side of the last, or with a thread or insert in the last one to its near
    side: the plates and any air between them. `plates` have `thickness`, `s_entry` and `s_exit`."""
    gaps = sum(max(0.0, b["s_entry"] - a["s_exit"]) for a, b in zip(plates, plates[1:]))
    return sum(p["thickness"] for p in (plates[:-1] if into_last else plates)) + (gaps if gaps > STACK_GAP else 0.0)


def _gap_notes(penetrated: list[dict]) -> list[str]:
    return [f"air gap of {b['s_entry'] - a['s_exit']:.2f} mm between {a['occurrence']['name']} and {b['occurrence']['name']}: it counts to the "
            "screw length, and tightening bends the plates; move them together or add a spacer part"
            for a, b in zip(penetrated, penetrated[1:]) if b["s_entry"] - a["s_exit"] > STACK_GAP]


def _check_stack(ws, doc, p0, dir_w, penetrated, parts, head_room=0.0) -> list[str]:
    """Warnings about a stack the screw may not clamp (#399): an air gap between two plates (it counts to the grip length),
    or a plate in front of the start point that covers the screw head (`head_room`: its height above the first plate)."""
    notes = _gap_notes(penetrated)
    if parts:
        return notes  # the caller chose the plates
    names = {p["occurrence"]["name"] for p in penetrated}
    back = 10_000.0
    for p in _find_penetrations(ws, doc, g.sub(p0, g.scale(dir_w, back)), dir_w):
        if p["occurrence"]["name"] not in names and p["s_entry"] - back < penetrated[0]["s_entry"] - STACK_GAP \
                and p["s_exit"] - back > penetrated[0]["s_entry"] - STACK_GAP - head_room:
            notes.append(f"{p['occurrence']['name']} lies in front of the start point, on or close to {penetrated[0]['occurrence']['name']}: it is "
                         "not drilled and covers the screw head; to bolt it too, start the placement on or above it")
    return notes


def _screw_length(size: str, required: float, norm: str, notes: list[str], limit: float) -> float:
    """The preferred length; when there is none, an air gap that made the grip long is part of the reason.

    Where the plain shank of that length would end deeper than `limit` below the head (plastic needs almost all of the thread), a
    length in steps of 5 mm: Keller & Kalmbach lists M8, M10 and M12 of ISO 4762 so up to 95 mm (checked 2026-12-23) (#430)."""
    try:
        length = hole_tables.preferred_screw_length(size, required, norm=norm)
    except ValueError as e:
        gaps = [n for n in notes if n.startswith("air gap")]
        raise ValueError("; ".join([f"{e}: use a larger size, or name a length of {required:.1f} mm or more that can be bought "
                                    "(fasteners={'length_override': mm})", *gaps])) from None
    step = math.ceil((required - 1e-4) / 5.0) * 5.0
    if step < length and _shank(norm, size, length) > limit + 1e-4 >= _shank(norm, size, step):
        notes.append(f"{step:g} mm is not a preferred length of {norm} {size}, check that it can be bought: the next preferred one, "
                     f"{length:g} mm, has its thread too far down")
        return step
    return length


def _shorter_screw(required: float, longest: float) -> str:
    """The way out when the screw that was picked is too long: the lengths that fit, if there are any."""
    if longest < required - 1e-4:
        return ""
    return f"; a screw of {required:.1f} to {longest:.1f} mm fits (fasteners={{'length_override': mm}}), check that it can be bought"


def _shank(norm: str, size: str, length: float) -> float:
    return standard_parts.unthreaded_length(standard_parts.spec(norm, size, length)["standard"])


def _check_thread_reach(norm: str, size: str, length: float, required: float, limit: float, what: str) -> None:
    """A long screw has a plain shank under its head: raise when the shank ends deeper than `limit` below the head (mm)."""
    std = standard_parts.spec(norm, size, length)["standard"]
    shank = standard_parts.unthreaded_length(std)
    if shank <= limit + 1e-4:
        return
    thread = std["dimensions"]["b"]
    longest = limit + thread
    hint = f"; a screw of {required:.1f} to {longest:.1f} mm fits (length_override)" if longest >= required - 1e-4 else "; no screw length fits here"
    raise ValueError(f"{std['designation']} has only {thread:g} mm of thread, its plain shank reaches {shank:.1f} mm below the head, but "
                     f"{what} {limit:.1f} mm below it{hint}")


def preview_bolted_connection(
    ws,
    assembly: str,
    placement: dict,
    size: str,
    fasteners: dict | None = None,
    fit: str = "normal",
    counterbore: bool = True,
    connection_type: str = "through",
    blind_material: str | None = None,
    use_insert: bool = False,
    pattern: dict | None = None,
    parts: list[str] | None = None,
    head: str = "cap",
) -> dict:
    """Analyze geometry, grip length, fastener stack and hole dimensions without modifying files."""
    doc = ws.get(assembly, ASSEMBLY)
    placement = _checked_input(doc, placement, pattern, fasteners)
    canon_size = hole_tables.normalize_size(size)
    sc_fit, _ = hole_tables.normalize_fit(fit)
    fasteners = fasteners or {}
    conn_type = (connection_type or "through").strip().lower()
    if conn_type not in ("through", "blind", "insert"):
        raise ValueError(f"unsupported connection_type {connection_type!r} (must be 'through', 'blind' or 'insert')")

    head_norm = (head or "cap").strip().lower()
    if head_norm not in ("cap", "countersunk"):
        raise ValueError(f"unsupported head {head!r} (must be 'cap' or 'countersunk')")
    is_countersunk = (head_norm == "countersunk")

    is_insert = use_insert or (conn_type == "insert")
    is_blind = (conn_type == "blind") and not is_insert

    washer_head = bool(fasteners.get("washer_head", False)) if not is_countersunk else False
    washer_nut = bool(fasteners.get("washer_nut", True)) if (not is_blind and not is_insert) else False
    length_override = fasteners.get("length_override")

    p0, dir_w = _parse_placement(ws, doc, placement)
    rays = _generate_pattern_rays(p0, dir_w, pattern)

    penetrated = _find_penetrations(ws, doc, rays[0][0], rays[0][1])
    if parts:
        penetrated = _filter_penetrations_by_parts(penetrated, parts)
    if not penetrated:
        raise ValueError("placement ray does not intersect any parts in assembly")
    if len(penetrated) < 2:
        raise ValueError("bolted connection requires at least 2 stacked plates")

    # Reject duplicate part file in the stack (Finding 8)
    seen_files = set()
    for p in penetrated:
        fpath = Path(p["file"]).resolve()
        if any(same_file(fpath, seen) for seen in seen_files):
            raise ValueError(
                f"cannot create bolted connection through duplicate part file {fpath.name!r}; "
                f"each connected plate must be a distinct part file"
            )
        seen_files.add(fpath)

    # Collision check: reject penetrating bodies in the bolted stack before proceeding
    _check_part_collisions(doc, penetrated)

    stack_notes = _check_stack(ws, doc, rays[0][0], rays[0][1], penetrated, parts,
                               head_room=0.0 if counterbore or is_countersunk else float(canon_size[1:]))

    into_last = is_blind or is_insert
    heights = [_stack_height(penetrated, into_last)]
    # Validate all pattern positions for uniform penetration
    for k in range(1, len(rays)):
        pk, dk = rays[k]
        pen_k = _find_penetrations(ws, doc, pk, dk)
        if parts:
            pen_k = _filter_penetrations_by_parts(pen_k, parts)
        if len(pen_k) != len(penetrated):
            raise ValueError(
                f"pattern position {k} at {pk} intersects {len(pen_k)} part(s), "
                f"expected {len(penetrated)} as at start position"
            )
        for idx in range(len(penetrated)):
            p0_part = penetrated[idx]
            pk_part = pen_k[idx]
            if pk_part["occurrence"]["name"] != p0_part["occurrence"]["name"] or pk_part["file"] != p0_part["file"]:
                raise ValueError(
                    f"pattern position {k} intersects different parts ({pk_part['occurrence']['name']}) "
                    f"than start position ({p0_part['occurrence']['name']})"
                )
            if abs(pk_part["thickness"] - p0_part["thickness"]) > 1e-3:
                raise ValueError(
                    f"pattern position {k} has plate thickness {pk_part['thickness']:.2f} mm in "
                    f"{pk_part['occurrence']['name']}, expected {p0_part['thickness']:.2f} mm"
                )
        stack_notes += [n for n in _gap_notes(pen_k) if n not in stack_notes]
        heights.append(_stack_height(pen_k, into_last))
        if into_last and abs(heights[-1] - heights[0]) > STACK_GAP:
            raise ValueError(f"pattern position {k}: the plates the screw clamps are {heights[-1]:.2f} mm high there with the air between them, "
                             f"{heights[0]:.2f} mm at the start position, so one screw length would go to different depths; make "
                             "separate connections")

    total_thickness = sum(p["thickness"] for p in penetrated)
    clamped_thickness = sum(p["thickness"] for p in penetrated[:-1]) if (is_blind or is_insert) else total_thickness

    screw_norm = "ISO 10642" if is_countersunk else "ISO 4762"
    cb_depth = 0.0
    cb_diam = 0.0
    cs_diam = 0.0
    cs_depth = 0.0
    cs_angle = 90.0

    if is_countersunk:
        if canon_size not in standard_parts.ISO_10642:
            avail = ", ".join(standard_parts.ISO_10642)
            raise ValueError(f"unsupported size {canon_size!r} for ISO 10642 (available: {avail})")
        k_max = standard_parts.ISO_10642[canon_size]["k"]
        top_thickness = penetrated[0]["thickness"]
        if top_thickness < k_max - 1e-4:
            raise ValueError(
                f"top plate thickness ({top_thickness:.1f} mm) is smaller than head height "
                f"k = {k_max:.2f} mm for ISO 10642 {canon_size}"
            )
        counterbore = False
        cb_depth = 0.0
        cb_diam = 0.0
        cs_info = hole_tables.countersink(canon_size)
        cs_diam = cs_info["diameter"]
        cs_depth = cs_info["depth"]
        cs_angle = cs_info["angle"]
    elif counterbore:
        cb_dims = hole_tables.counterbore(canon_size, with_washer=washer_head)
        cb_diam = cb_dims["diameter"]
        cb_depth = cb_dims["depth"]
        top_thickness = penetrated[0]["thickness"]
        if cb_depth >= top_thickness - 1e-4:
            raise ValueError(
                f"counterbore depth ({cb_depth:.1f} mm) exceeds or equals top plate thickness ({top_thickness:.1f} mm); "
                f"use counterbore=False to place screw head on top of the plate without counterbore"
            )

    h_head_w = standard_parts.ISO_7089[canon_size]["h"] if washer_head else 0.0
    grip_length = max(heights) - cb_depth + h_head_w  # the longest way decides on the length, the shortest on the plain shank
    grip_least = min(heights) - cb_depth + h_head_w

    blind_info = None
    insert_info = None

    if is_blind:
        mat = hole_tables.normalize_material(blind_material)
        min_eng = hole_tables.thread_engagement_depth(canon_size, mat)
        req_length = grip_length + min_eng
        if length_override is not None:
            screw_length = float(length_override)
            if screw_length < req_length - 1e-4:
                raise ValueError(
                    f"length_override ({screw_length:.1f} mm) is less than required screw length ({req_length:.1f} mm) "
                    f"for minimum thread engagement ({min_eng:.1f} mm)"
                )
        else:
            try:
                screw_length = _screw_length(canon_size, req_length, screw_norm, stack_notes, grip_length)
            except ValueError as e:
                if parts is None:
                    pen_names = [p["occurrence"]["name"] for p in penetrated]
                    raise ValueError(
                        f"{e}; penetrated parts: {pen_names}; use 'parts' to restrict bolted connection to specific occurrences"
                    ) from None
                raise

        actual_eng = screw_length - grip_length
        _check_thread_reach(screw_norm, canon_size, screw_length, req_length, grip_length, "the tapped hole starts")
        blind_info = hole_tables.blind_hole_depths(canon_size, material=mat, screw_engagement=actual_eng)

        last_thickness = penetrated[-1]["thickness"]
        if blind_info["total_depth"] > last_thickness + 1e-4:
            raise ValueError(
                f"drill total depth including tip ({blind_info['total_depth']:.1f} mm) exceeds bottom plate thickness ({last_thickness:.1f} mm): "
                f"{blind_info['thread_depth']:.1f} mm thread for the {screw_length:g} mm screw + {blind_info['runout']:.1f} mm overhang "
                f"(DIN 76-1 e1) + {blind_info['point_depth']:.1f} mm drill point; use a thicker plate, a smaller size or a through connection"
                + _shorter_screw(req_length, screw_length - (blind_info["total_depth"] - last_thickness))
            )
    elif is_insert:
        r_spec = standard_parts.spec("Ruthex", canon_size)["standard"]
        m_hole = r_spec["mounting_hole"]
        L_insert = r_spec["dimensions"]["L"]
        req_length = grip_length + L_insert - 1.0
        if length_override is not None:
            screw_length = float(length_override)
            if screw_length < req_length - 1e-4:
                raise ValueError(
                    f"length_override ({screw_length:.1f} mm) is less than required screw length ({req_length:.1f} mm)"
                )
        else:
            try:
                screw_length = _screw_length(canon_size, req_length, screw_norm, stack_notes, grip_length)
            except ValueError as e:
                if parts is None:
                    pen_names = [p["occurrence"]["name"] for p in penetrated]
                    raise ValueError(
                        f"{e}; penetrated parts: {pen_names}; use 'parts' to restrict bolted connection to specific occurrences"
                    ) from None
                raise

        _check_thread_reach(screw_norm, canon_size, screw_length, req_length, grip_length, "the insert starts")
        penetration_in_hole = screw_length - grip_length
        if penetration_in_hole > m_hole["min_depth"] + 1e-4:
            raise ValueError(
                f"screw length {screw_length:.1f} mm penetrates {penetration_in_hole:.2f} mm into insert hole, "
                f"exceeding mounting hole depth ({m_hole['min_depth']:.1f} mm)" + _shorter_screw(req_length, grip_length + m_hole["min_depth"])
            )

        insert_info = {
            "norm": "Ruthex",
            "designation": r_spec["designation"],
            "mounting_hole_diameter": m_hole["diameter"],
            "mounting_hole_depth": m_hole["min_depth"],
            "insert_length": L_insert,
        }
        last_thickness = penetrated[-1]["thickness"]
        if m_hole["min_depth"] > last_thickness + 1e-4:
            raise ValueError(
                f"Ruthex mounting hole depth ({m_hole['min_depth']:.1f} mm) exceeds bottom plate thickness ({last_thickness:.1f} mm)"
            )
    else:
        h_nut_w = standard_parts.ISO_7089[canon_size]["h"] if washer_nut else 0.0
        m_nut = standard_parts.ISO_4032[canon_size]["m"]
        P = standard_parts.ISO_10642[canon_size]["P"] if is_countersunk else standard_parts.ISO_4762[canon_size]["P"]
        protrusion = 1.5 * P
        req_length = grip_length + h_nut_w + m_nut + protrusion
        if length_override is not None:
            screw_length = float(length_override)
            if screw_length < req_length - 1e-4:
                raise ValueError(
                    f"length_override ({screw_length:.1f} mm) is less than required screw length ({req_length:.1f} mm)"
                )
        else:
            try:
                screw_length = _screw_length(canon_size, req_length, screw_norm, stack_notes, grip_least + h_nut_w)
            except ValueError as e:
                if parts is None:
                    pen_names = [p["occurrence"]["name"] for p in penetrated]
                    raise ValueError(
                        f"{e}; penetrated parts: {pen_names}; use 'parts' to restrict bolted connection to specific occurrences"
                    ) from None
                raise

        _check_thread_reach(screw_norm, canon_size, screw_length, req_length, grip_least + h_nut_w, "the nut sits")

    clearance_d = hole_tables.clearance_hole(canon_size, sc_fit)

    parts_preview = []
    num_parts = len(penetrated)
    for idx, p in enumerate(penetrated):
        is_top = (idx == 0)
        is_last = (idx == num_parts - 1)
        if is_last and is_blind:
            parts_preview.append({
                "occurrence": p["occurrence"]["name"],
                "thickness": round(p["thickness"], 4),
                "hole_type": "blind",
                "thread": canon_size,
                "tap_drill": blind_info["tap_drill"],
                "min_engagement": blind_info["min_engagement"],
                "thread_depth": blind_info["thread_depth"],
                "runout": blind_info["runout"],
                "drill_depth": blind_info["drill_depth"],
                "tip_angle": blind_info["tip_angle"],
                "material": blind_info["material"],
            })
        elif is_last and is_insert:
            parts_preview.append({
                "occurrence": p["occurrence"]["name"],
                "thickness": round(p["thickness"], 4),
                "hole_type": "insert",
                "insert_norm": "Ruthex",
                "insert_designation": insert_info["designation"],
                "mounting_hole_diameter": insert_info["mounting_hole_diameter"],
                "mounting_hole_depth": insert_info["mounting_hole_depth"],
            })
        else:
            hole_info = {
                "occurrence": p["occurrence"]["name"],
                "thickness": round(p["thickness"], 4),
                "clearance_diameter": clearance_d,
                "has_counterbore": is_top and counterbore,
                "has_countersink": is_top and is_countersunk,
            }
            if is_top and counterbore:
                hole_info["cb_diameter"] = cb_diam
                hole_info["cb_depth"] = cb_depth
            if is_top and is_countersunk:
                hole_info["cs_diameter"] = cs_diam
                hole_info["cs_depth"] = cs_depth
                hole_info["cs_angle"] = cs_angle
            parts_preview.append(hole_info)

    out = {
        "head": head_norm,
        "size": canon_size,
        "fit": sc_fit,
        "clearance_diameter": clearance_d,
        "warnings": stack_notes,
        "stack_thickness": round(clamped_thickness, 4),
        "total_thickness": round(total_thickness, 4),
        "grip_length": round(grip_length, 4),
        "required_length": round(req_length, 4),
        "selected_screw_length": screw_length,
        "screw_norm": screw_norm,
        "washer_head": washer_head,
        "washer_nut": washer_nut,
        "nut_norm": "ISO 4032" if (not is_blind and not is_insert) else None,
        "counterbore": counterbore,
        "cb_diameter": cb_diam if counterbore else None,
        "cb_depth": cb_depth if counterbore else None,
        "countersink": is_countersunk,
        "cs_diameter": cs_diam if is_countersunk else None,
        "cs_depth": cs_depth if is_countersunk else None,
        "cs_angle": cs_angle if is_countersunk else None,
        "connection_type": "insert" if is_insert else ("blind" if is_blind else "through"),
        "use_insert": is_insert,
        "parts": parts_preview,
        "pattern": pattern,
        "count": len(rays),
        "instances_count": len(rays),
        "positions": [r[0] for r in rays],
    }
    if is_blind:
        out["blind_material"] = blind_info["material"]
        out["thread_depth"] = blind_info["thread_depth"]
        out["drill_depth"] = blind_info["drill_depth"]
        out["tap_drill"] = blind_info["tap_drill"]
    elif is_insert:
        out["insert_norm"] = insert_info["norm"]
        out["insert_designation"] = insert_info["designation"]
        out["mounting_hole_diameter"] = insert_info["mounting_hole_diameter"]
        out["mounting_hole_depth"] = insert_info["mounting_hole_depth"]

    return out


def _discard_created_files(ws, created_files) -> None:
    """Close and delete the standard-part files created inside this rollback scope (#199, #205).
    Best effort: every step is guarded on its own, so a failure here never keeps the caller from restoring
    its backup."""
    for extra_path in created_files:
        try:
            extra_resolved = Path(extra_path).resolve()
        except Exception:  # OSError, or RuntimeError for a symlink loop
            continue
        try:
            live_docs = list(ws.file_docs())
        except Exception:
            live_docs = []
        for live in live_docs:
            try:
                if same_file(live.path, extra_resolved):
                    ws.close(live.name)
            except Exception:
                pass  # one unrelated document must not stop the others from being closed
        for candidate in (extra_resolved, extra_resolved.with_name(extra_resolved.name + ".bak")):
            try:
                if candidate.is_file():
                    candidate.unlink()
            except OSError:
                pass


def _assembly_backup_paths(doc, extra_paths=()) -> list:
    """Collect the assembly path, all linked component files, all recorded bolted part files, and `extra_paths`."""
    paths = [doc.path, *extra_paths]
    for c in doc.metadata().get("bolted_connections", {}).values():
        for p_info in c.get("parts", []):
            if p_info.get("file"):
                paths.append(p_info["file"])
    for lk in doc.session.cmd("component.links").get("links", []):
        if lk.get("file"):
            paths.append(lk["file"])
    return paths


class _RollbackScope:
    """Tracks backed-up files and newly created standard parts for one bolted operation (including nested repairs)."""

    def __init__(self, ws, doc, initial_paths):
        self.backup_dir, self.copies = _backup_files(initial_paths)
        # open documents with unsaved work: their file does not hold it, so a rollback takes them back in the session (#399)
        self.unsaved = []
        for live in {id(d): d for d in (doc, *ws.file_docs())}.values():
            if live is doc or (any(same_file(live.path, p) for p in self.copies) and live.dirty()):
                try:
                    self.unsaved.append((live, live.session.cmd("edit.checkpoint")["checkpoint"]))
                except Exception:
                    pass  # no checkpoint: the file is reopened, as for a saved document
        self.created_files: list[Path] = []
        self._created_set: set[Path] = set()

    def ensure_backed_up(self, path: Path) -> None:
        """Back up an existing file before overwriting it, unless it was created inside this scope."""
        resolved = Path(path).resolve()
        if not resolved.exists() or any(same_file(resolved, p) for p in (*self._created_set, *self.copies)):
            return
        dst = self.backup_dir / f"{len(self.copies)}_{resolved.name}"
        shutil.copy2(resolved, dst)
        self.copies[resolved] = dst

    def track_new_file(self, path: Path) -> None:
        """Record a standard-part file about to be created by this scope so rollback deletes only it."""
        resolved = Path(path).resolve()
        if resolved in self.copies or resolved in self._created_set:
            return
        self._created_set.add(resolved)
        self.created_files.append(resolved)

    def rollback(self, ws, doc) -> None:
        _discard_created_files(ws, self.created_files)
        _restore_backup(ws, doc, self.copies, self.unsaved)

    def cleanup(self) -> None:
        for live, cp in self.unsaved:
            try:
                live.session.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
            except Exception:
                pass  # closed, or already gone with a reopened file
        shutil.rmtree(self.backup_dir, ignore_errors=True)


@contextlib.contextmanager
def _rollback_guard(ws, doc, initial_paths):
    """Back up `initial_paths` plus any dynamically touched standard parts; roll back on error."""
    scope = _RollbackScope(ws, doc, initial_paths)
    token = _ACTIVE_SCOPES.set(_ACTIVE_SCOPES.get() + (scope,))
    try:
        yield scope
    except Exception:
        scope.rollback(ws, doc)
        raise
    finally:
        _ACTIVE_SCOPES.reset(token)
        scope.cleanup()


def _pattern_in_part(doc, pattern: dict | None, anchors: list[dict]) -> dict | None:
    """`pattern` with its axis and directions also in the coordinates of the part that holds the first anchor, which gets a copy."""
    stored_pattern = None
    if pattern:
        stored_pattern = dict(pattern)
        t_occ = None
        if anchors and anchors[0].get("occurrence"):
            occs = {o["name"]: o for o in links._occurrences(doc.session).values()}
            occ_a = occs.get(anchors[0]["occurrence"])
            if occ_a:
                t_occ = occ_a.get("transform")
        if t_occ:
            t_inv = g.invert_rigid(t_occ)
            pat_type = (stored_pattern.get("type") or "").strip().lower()
            if pat_type in ("circular", "circle"):
                axis_w = stored_pattern.get("axis", [0.0, 0.0, 1.0])
                axis_loc = g.unit(g.apply_dir(t_inv, axis_w))
                stored_pattern["axis_local"] = [round(x, 6) for x in axis_loc]

                axis_pt_w = stored_pattern.get("axis_point", [0.0, 0.0, 0.0])
                axis_pt_loc = g.apply_point(t_inv, axis_pt_w)
                stored_pattern["axis_point_local"] = [round(x, 6) for x in axis_pt_loc]
            elif pat_type in ("rectangular", "grid"):
                dirs_w = stored_pattern.get("directions", [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
                dirs_loc = [g.unit(g.apply_dir(t_inv, d)) for d in dirs_w]
                stored_pattern["directions_local"] = [[round(x, 6) for x in d] for d in dirs_loc]
                if "direction" in stored_pattern:
                    dir_loc = g.unit(g.apply_dir(t_inv, stored_pattern["direction"]))
                    stored_pattern["direction_local"] = [round(x, 6) for x in dir_loc]
            elif pat_type in ("linear", "line"):
                if "direction" in stored_pattern:
                    dir_loc = g.unit(g.apply_dir(t_inv, stored_pattern.get("direction", [1.0, 0.0, 0.0])))
                    stored_pattern["direction_local"] = [round(x, 6) for x in dir_loc]
                if "directions" in stored_pattern:
                    dirs_loc = [g.unit(g.apply_dir(t_inv, d)) for d in stored_pattern["directions"]]
                    stored_pattern["directions_local"] = [[round(x, 6) for x in d] for d in dirs_loc]

        if anchors:
            anchors[0]["pattern"] = dict(stored_pattern)
    return stored_pattern


def _seat(ws, doc, jp: dict) -> None:
    """Create and record the rigid joint `jp` of a fastener (side b) that was inserted where it belongs, and keep it that way up. Which
    way a circle reference points depends on the kernel and on which edge it takes (a plate's face, a counterbore floor), so `flip`
    is set from where the fastener lies afterwards, never assumed (#475)."""
    s = doc.session

    def lies():
        """The fastener's axis and origin in the coordinates of the part it sits on, which may move too."""
        now = {o["name"]: o["transform"] for o in links._occurrences(s).values()}
        inv, t = g.invert_rigid(now[jp["a"]["occurrence"]]), now[jp["b"]["occurrence"]]
        return g.apply_dir(inv, g.apply_dir(t, [0.0, 0.0, 1.0])), g.apply_point(inv, g.apply_point(t, [0.0, 0.0, 0.0]))

    axis, at = lies()
    s.cmd("joint.create", jp)
    if g.dot(lies()[0], axis) < 0:
        jp["flip"] = not jp.get("flip", False)
        s.cmd("joint.edit", {"joint": jp["name"], "flip": jp["flip"]})
    axis_now, at_now = lies()
    if g.dot(axis_now, axis) < 0.999 or g.norm(g.sub(at_now, at)) > 1e-2:
        raise SolidCraftError(f"{jp['b']['occurrence']} did not stay in its place on {jp['a']['occurrence']}: joint {jp['name']} moved it by "
                              f"{g.norm(g.sub(at_now, at)):.3f} mm")
    links.record(ws, doc, jp["name"], jp)


def bolted_connection(
    ws,
    assembly: str,
    placement: dict,
    size: str,
    fasteners: dict | None = None,
    fit: str = "normal",
    counterbore: bool = True,
    connection_type: str = "through",
    blind_material: str | None = None,
    use_insert: bool = False,
    name: str | None = None,
    pattern: dict | None = None,
    parts: list[str] | None = None,
    head: str = "cap",
) -> dict:
    """Execute a complete bolted connection across files: drill holes, create standard parts,
    insert into assembly, and connect with joints. Supports optional circular and rectangular patterns.
    Rolls back automatically on failure."""
    placement = _checked_input(ws.get(assembly, ASSEMBLY), placement, pattern, fasteners)
    prev = preview_bolted_connection(
        ws, assembly, placement, size, fasteners=fasteners, fit=fit,
        counterbore=counterbore, connection_type=connection_type,
        blind_material=blind_material, use_insert=use_insert,
        pattern=pattern, parts=parts, head=head,
    )

    doc = ws.get(assembly, ASSEMBLY)
    s = doc.session
    canon_size = prev["size"]
    sc_fit = prev["fit"]
    head_norm = prev.get("head", "cap")
    screw_norm = prev.get("screw_norm", "ISO 4762")
    screw_length = prev["selected_screw_length"]
    washer_head = prev["washer_head"]
    washer_nut = prev["washer_nut"]
    effective_type = prev["connection_type"]

    p0, dir_w = _parse_placement(ws, doc, placement)
    rays = _generate_pattern_rays(p0, dir_w, pattern)
    N = len(rays)

    all_penetrations = [_find_penetrations(ws, doc, r[0], r[1]) for r in rays]
    if parts:
        all_penetrations = [_filter_penetrations_by_parts(pen, parts) for pen in all_penetrations]
    if len(all_penetrations[0]) < 2:
        raise ValueError("bolted connection requires at least 2 stacked plates")

    # Determine anchor for each instance before drilling holes into component files
    anchors = []
    drilled = [p for _, p in _hole_records(ws, doc)]
    for k in range(N):
        pen_k = all_penetrations[k]
        anchor_k = _determine_anchor(ws, doc, rays[k][0], rays[k][1], pen_k, drilled)
        anchors.append(anchor_k)

    # Back up the assembly, every linked/bolted part file, and any overwritten standard parts for rollback
    asm_dir = doc.path.parent
    with _rollback_guard(ws, doc, _assembly_backup_paths(doc, [p["file"] for p in all_penetrations[0]])):
        in_place = links.in_place(ws, doc)

        # Step 1: Write holes into each component file
        parts_meta = []
        num_plates = len(all_penetrations[0])
        for idx in range(num_plates):
            occ = all_penetrations[0][idx]["occurrence"]
            file_path = all_penetrations[0][idx]["file"]
            part_doc = _part_doc(ws, file_path)

            t_occ = occ["transform"]
            t_inv = g.invert_rigid(t_occ)

            created_hole_feats = []
            is_top = (idx == 0)
            is_last = (idx == num_plates - 1)

            for k in range(N):
                p_k = all_penetrations[k][idx]
                ray_dir_w = rays[k][1]
                loc_pos = g.apply_point(t_inv, p_k["entry_world"])
                loc_dir = g.unit(g.apply_dir(t_inv, ray_dir_w))

                if is_last and effective_type == "blind":
                    p_prev = prev["parts"][idx]
                    base_feat = f"Hole_{canon_size}_Blind_{k+1}" if N > 1 else f"Hole_{canon_size}_Blind"
                    feat_name = _unique_feature_name(part_doc.session, base_feat, extra_used=set(created_hole_feats))
                    hole_params = {
                        "position": loc_pos,
                        "direction": loc_dir,
                        "diameter": p_prev["tap_drill"],
                        "thread": canon_size,
                        "type": "drilled",
                        "tip_angle": "118 deg",
                        "depth": p_prev["drill_depth"],
                        "name": feat_name,
                    }
                elif is_last and effective_type == "insert":
                    p_prev = prev["parts"][idx]
                    base_feat = f"Hole_Ruthex_{canon_size}_{k+1}" if N > 1 else f"Hole_Ruthex_{canon_size}"
                    feat_name = _unique_feature_name(part_doc.session, base_feat, extra_used=set(created_hole_feats))
                    hole_params = {
                        "position": loc_pos,
                        "direction": loc_dir,
                        "diameter": p_prev["mounting_hole_diameter"],
                        "depth": p_prev["mounting_hole_depth"],
                        "name": feat_name,
                    }
                else:
                    suffix = f"_{k+1}" if N > 1 else ""
                    if is_top and prev.get("countersink"):
                        base_feat = f"Hole_{canon_size}_CS{suffix}"
                    elif is_top and counterbore:
                        base_feat = f"Hole_{canon_size}_CB{suffix}"
                    else:
                        base_feat = f"Hole_{canon_size}{suffix}"
                    feat_name = _unique_feature_name(part_doc.session, base_feat, extra_used=set(created_hole_feats))
                    hole_params = {
                        "position": loc_pos,
                        "direction": loc_dir,
                        "clearance": canon_size,
                        "fit": sc_fit,
                        "name": feat_name,
                    }
                    if is_top and prev.get("countersink"):
                        hole_params["type"] = "countersink"
                        hole_params["cs_diameter"] = prev["cs_diameter"]
                        hole_params["cs_angle"] = prev["cs_angle"]
                    elif is_top and counterbore:
                        hole_params["type"] = "counterbore"
                        hole_params["cb_diameter"] = prev["cb_diameter"]
                        hole_params["cb_depth"] = prev["cb_depth"]

                part_doc.session.cmd("solid.hole", hole_params)
                created_hole_feats.append(feat_name)

            sketch_rule.enforce(part_doc.session)
            part_doc.save()
            parts_meta.append({
                "occurrence": occ["name"],
                "local_pos": [round(x, 6) for x in all_penetrations[0][idx]["entry_loc"]],
                "depth": round(all_penetrations[0][idx]["s_entry"] - all_penetrations[0][0]["s_entry"], 6),
                **({"pattern_pos": [[round(x, 6) for x in pen[idx]["entry_loc"]] for pen in all_penetrations]} if N > 1 else {}),
                "hole_feature": created_hole_feats[0],
                "hole_features": created_hole_feats,
                "file": str(file_path),
            })

        # Reload modified component geometry in the assembly; abort if a bolted part itself stayed on old bodies
        _, blocked = links._update_component_links(s)
        bolted_occs = {p["occurrence"] for p in parts_meta}
        bolted_comps = {p["occurrence"]["component"] for p in all_penetrations[0]}
        bolted_blocked = [
            b for b in blocked
            if (set(b.get("occurrences", ())) & bolted_occs) or b.get("component") in bolted_comps
        ]
        if bolted_blocked:
            msgs = "; ".join(f"{b.get('name') or b.get('component')}: {b.get('error')}" for b in bolted_blocked)
            raise SolidCraftError(f"component.update_links failed for bolted part(s): {msgs}")

        # what the connection looks like now that its holes are there: later checks compare with this, like with like (#475)
        occs_now, faces = {o["name"]: o for o in links._occurrences(s).values()}, {}
        stack = []
        try:
            for k in range(N):
                stack.append(_stack_now(ws, doc, {"parts": parts_meta, "type": effective_type}, occs_now, rays[k][0], rays[k][1], faces, k))
        except ValueError:
            stack = []  # the hole took all of a plate that a ray could meet: checked as a connection of an earlier version
        for k, now in enumerate(stack):
            # the hole can take the face its anchor sits on (a smaller hole that was there, a spot face below a counterbore): another one
            part = faces[Path(anchors[k]["file"]).resolve()]
            if any(links._base(f["name"]) == links._base(anchors[k]["face"]) for f in part["faces"]):
                continue
            pens = [dict(all_penetrations[k][0], entry_loc=now["loc"], entry_face=now["faces"][0]), *all_penetrations[k][1:]]
            anchors[k] = _determine_anchor(ws, doc, rays[k][0], rays[k][1], pens, drilled + parts_meta)
        stored_pattern = _pattern_in_part(doc, pattern, anchors)

        # Step 2: Ensure standard parts next to the assembly so project subfolders stay self-contained (#196)
        part_notes: list[str] = []
        screw_path = _ensure_standard_part(ws, screw_norm, canon_size, length=screw_length, folder=asm_dir, notes=part_notes)
        washer_path = _ensure_standard_part(ws, "ISO 7089", canon_size, folder=asm_dir, notes=part_notes) if washer_head else None
        nut_washer_path = _ensure_standard_part(ws, "ISO 7089", canon_size, folder=asm_dir, notes=part_notes) if washer_nut else None
        nut_path = _ensure_standard_part(ws, "ISO 4032", canon_size, folder=asm_dir, notes=part_notes) if effective_type == "through" else None
        insert_path = _ensure_standard_part(ws, "Ruthex", canon_size, folder=asm_dir, notes=part_notes) if effective_type == "insert" else None
        part_notes = list(dict.fromkeys(part_notes))  # both washers are one file

        # Step 3: Insert fasteners into assembly
        meta = doc.metadata()
        conns = meta.setdefault("bolted_connections", {})
        existing_joints = {j["name"] for j in s.cmd("joint.list").get("joints", [])}
        meta_joints = set(meta.get("joints", {}).keys())
        used_joints = existing_joints | meta_joints

        if name:
            # only the joint names this run makes: "Lid" beside a connection "Lid_1" is no conflict, a pattern "Lid" is
            made = [f"{p}_{kind}Joint" for p in ([name] if N == 1 else [f"{name}_{k + 1}" for k in range(N)])
                    for kind in ("Screw", "HeadWasher", "Washer", "Nut", "Insert")]
            if name in conns or used_joints.intersection(made):
                raise ValueError(f"a bolted connection named {name!r} already exists in {doc.name!r}: choose another name, or change it "
                                 "with edit_bolted_connection")
            conn_id = name
            prefix = name
        else:
            k_idx = 1
            while (f"bolted_conn_{k_idx}" in conns
                   or f"Bolted_{k_idx}_ScrewJoint" in used_joints
                   or f"Bolted_{k_idx}_1_ScrewJoint" in used_joints
                   or (k_idx == 1 and "Bolted_ScrewJoint" in used_joints)):
                k_idx += 1
            conn_id = f"bolted_conn_{k_idx}"
            prefix = f"Bolted_{k_idx}" if (k_idx > 1 or "Bolted_ScrewJoint" in used_joints) else "Bolted"

        cb_offset = (prev.get("cb_depth") or 0.0) if prev.get("counterbore") else 0.0

        # parts already in the assembly: creating the fastener joints re-solves it, and a part joined earlier can
        # jump back to its joint's stored pose (#178, seen twice in acceptance test 1): reported below
        poses_before = {o["name"]: o["transform"] for o in links._occurrences(s).values()}
        all_created_joints = []
        all_created_components = []
        all_screw_occs = []
        all_washers = []
        all_nut_occs = []
        all_insert_occs = []
        instances_meta = []

        for k in range(N):
            top_p_k = all_penetrations[k][0]
            last_p_k = all_penetrations[k][-1]
            dir_k = rays[k][1]
            inst_prefix = f"{prefix}_{k+1}" if N > 1 else prefix

            p_screw_bearing = g.add(top_p_k["entry_world"], g.scale(dir_k, cb_offset))
            fastener_rot = _rotation_to_dir(dir_k)

            inst_joints = []
            inst_washers = []
            inst_screw = None
            inst_nut = None
            inst_insert = None

            # Insert (if 3D-print variant)
            if effective_type == "insert" and insert_path:
                ins_cname = links._unique_comp_name(s, f"{inst_prefix}_Insert")
                p_ins_bearing = last_p_k["entry_world"]
                ins_ruthex = links.insert(ws, doc, str(insert_path), name=ins_cname, translate=p_ins_bearing,
                                         rotate=_rotation_to_dir(g.scale(dir_k, -1.0)))  # its body goes up from its origin, into the hole
                all_created_components.append(ins_ruthex["component"])
                r_occs = links._occurrences(s)
                inst_insert = r_occs[ins_ruthex["occurrence"]]["name"]
                all_insert_occs.append(inst_insert)

                ins_jname = f"{inst_prefix}_InsertJoint"
                ins_jp = {
                    "type": "rigid",
                    "name": ins_jname,
                    "flip": True,
                    "a": {"occurrence": last_p_k["occurrence"]["name"], "circle": p_ins_bearing},
                    "b": {"occurrence": inst_insert, "circle": p_ins_bearing},
                }
                _seat(ws, doc, ins_jp)
                inst_joints.append(ins_jname)
                all_created_joints.append(ins_jname)

            # Head Washer (if any)
            head_washer_occ = None
            if washer_head and washer_path:
                w_cname = links._unique_comp_name(s, f"{inst_prefix}_HeadWasher")
                ins_hw = links.insert(ws, doc, str(washer_path), name=w_cname, translate=p_screw_bearing, rotate=fastener_rot)
                all_created_components.append(ins_hw["component"])
                hw_occs = links._occurrences(s)
                head_washer_occ = hw_occs[ins_hw["occurrence"]]["name"]
                inst_washers.append(head_washer_occ)
                all_washers.append(head_washer_occ)

                hw_jname = f"{inst_prefix}_HeadWasherJoint"
                hw_jp = {
                    "type": "rigid",
                    "name": hw_jname,
                    "flip": True,
                    "a": {"occurrence": top_p_k["occurrence"]["name"], "circle": p_screw_bearing},
                    "b": {"occurrence": head_washer_occ, "circle": p_screw_bearing},
                }
                _seat(ws, doc, hw_jp)
                inst_joints.append(hw_jname)
                all_created_joints.append(hw_jname)
                p_screw_bearing = g.add(p_screw_bearing, g.scale(dir_k, -standard_parts.ISO_7089[canon_size]["h"]))

            # Screw
            screw_cname = links._unique_comp_name(s, f"{inst_prefix}_Screw")
            ins_screw = links.insert(ws, doc, str(screw_path), name=screw_cname, translate=p_screw_bearing, rotate=fastener_rot)
            all_created_components.append(ins_screw["component"])
            screw_occs = links._occurrences(s)
            inst_screw = screw_occs[ins_screw["occurrence"]]["name"]
            all_screw_occs.append(inst_screw)

            screw_jname = f"{inst_prefix}_ScrewJoint"
            if prev.get("countersink"):
                screw_target_occ = top_p_k["occurrence"]["name"]
                screw_jp = {
                    "type": "rigid",
                    "name": screw_jname,
                    "a": {"occurrence": screw_target_occ, "point": p_screw_bearing, "z": g.scale(dir_k, -1.0)},
                    "b": {"occurrence": inst_screw, "point": p_screw_bearing, "z": g.scale(dir_k, -1.0)},
                }
            else:
                screw_target_occ = head_washer_occ if head_washer_occ else top_p_k["occurrence"]["name"]
                screw_jp = {
                    "type": "rigid",
                    "name": screw_jname,
                    "flip": True,
                    "a": {"occurrence": screw_target_occ, "circle": p_screw_bearing},
                    "b": {"occurrence": inst_screw, "circle": p_screw_bearing},
                }
            _seat(ws, doc, screw_jp)
            inst_joints.append(screw_jname)
            all_created_joints.append(screw_jname)

            # Exit face of last plate (only for through connection)
            if effective_type == "through":
                p_exit = last_p_k["exit_world"]

                nut_washer_occ = None
                p_nut_bearing = p_exit
                if washer_nut and nut_washer_path:
                    nw_cname = links._unique_comp_name(s, f"{inst_prefix}_Washer")
                    h_w = standard_parts.ISO_7089[canon_size]["h"]
                    p_washer_init = g.add(p_exit, g.scale(dir_k, h_w))
                    ins_nw = links.insert(ws, doc, str(nut_washer_path), name=nw_cname, translate=p_washer_init, rotate=fastener_rot)
                    all_created_components.append(ins_nw["component"])
                    nw_occs = links._occurrences(s)
                    nut_washer_occ = nw_occs[ins_nw["occurrence"]]["name"]
                    inst_washers.append(nut_washer_occ)
                    all_washers.append(nut_washer_occ)

                    nw_jname = f"{inst_prefix}_WasherJoint"
                    nw_jp = {
                        "type": "rigid",
                        "name": nw_jname,
                        "flip": False,
                        "a": {"occurrence": last_p_k["occurrence"]["name"], "circle": p_exit},
                        "b": {"occurrence": nut_washer_occ, "circle": p_exit},
                    }
                    _seat(ws, doc, nw_jp)
                    inst_joints.append(nw_jname)
                    all_created_joints.append(nw_jname)
                    p_nut_bearing = p_washer_init

                # Nut
                nut_cname = links._unique_comp_name(s, f"{inst_prefix}_Nut")
                m_nut = standard_parts.ISO_4032[canon_size]["m"]
                p_nut_init = g.add(p_nut_bearing, g.scale(dir_k, m_nut))
                ins_nut = links.insert(ws, doc, str(nut_path), name=nut_cname, translate=p_nut_init, rotate=fastener_rot)
                all_created_components.append(ins_nut["component"])
                n_occs = links._occurrences(s)
                inst_nut = n_occs[ins_nut["occurrence"]]["name"]
                all_nut_occs.append(inst_nut)

                nut_jname = f"{inst_prefix}_NutJoint"
                nut_target_occ = nut_washer_occ if nut_washer_occ else last_p_k["occurrence"]["name"]
                nut_jp = {
                    "type": "rigid",
                    "name": nut_jname,
                    "flip": False,
                    "a": {"occurrence": nut_target_occ, "circle": p_nut_bearing},
                    "b": {"occurrence": inst_nut, "circle": p_nut_bearing},
                }
                _seat(ws, doc, nut_jp)
                inst_joints.append(nut_jname)
                all_created_joints.append(nut_jname)

            instances_meta.append({
                "index": k,
                "position": rays[k][0],
                "direction": rays[k][1],
                "anchor": anchors[k] if k < len(anchors) else None,
                "screw": inst_screw,
                "washers": inst_washers,
                "nut": inst_nut,
                "insert": inst_insert,
                "joints": inst_joints,
            })

        # Step 4: Update links & check joints
        links_res = links.update_links(ws, doc, repair_moved=True, drilled=in_place)

        # Step 5: Store metadata in assembly document
        conn_record = {
            "id": conn_id,
            "anchor": anchors[0] if anchors else None,
            "anchors": anchors,
            "parameters": {
                "placement": placement,
                "pattern": stored_pattern,
                "size": canon_size,
                "fasteners": fasteners,
                "fit": fit,
                "counterbore": counterbore,
                "connection_type": connection_type,
                "blind_material": blind_material,
                "use_insert": use_insert,
                "name": name,
                "parts": parts,
                "head": head_norm,
            },
            "size": canon_size,
            "head": head_norm,
            "type": effective_type,
            "screw": all_screw_occs[0] if all_screw_occs else None,
            "screws": all_screw_occs,
            "screw_norm": screw_norm,
            "screw_length": screw_length,
            "grip_length": prev["grip_length"],
            "stack": [{key: now[key] for key in ("height", "mouth", "last", "faces")} for now in stack],
            "washers": all_washers,
            "washer_head": washer_head,
            "washer_nut": washer_nut,
            "nut": all_nut_occs[0] if all_nut_occs else None,
            "nuts": all_nut_occs,
            "insert": all_insert_occs[0] if all_insert_occs else None,
            "inserts": all_insert_occs,
            "parts": parts_meta,
            "joints": all_created_joints,
            "components": all_created_components,
            "pattern": stored_pattern,
            "count": N,
            "instances": instances_meta,
            "countersink": prev.get("countersink", False),
            "cs_diameter": prev.get("cs_diameter"),
            "cs_depth": prev.get("cs_depth"),
            "cs_angle": prev.get("cs_angle"),
        }
        if effective_type == "blind":
            conn_record["blind_material"] = prev.get("blind_material")
            conn_record["thread_depth"] = prev.get("thread_depth")
            conn_record["drill_depth"] = prev.get("drill_depth")
        elif effective_type == "insert":
            conn_record["insert_norm"] = prev.get("insert_norm")
            conn_record["mounting_hole_diameter"] = prev.get("mounting_hole_diameter")
            conn_record["mounting_hole_depth"] = prev.get("mounting_hole_depth")

        curr_meta = doc.metadata()
        curr_meta.setdefault("bolted_connections", {})[conn_id] = conn_record
        doc.set_metadata(curr_meta)
        doc.save()

        warnings = prev["warnings"] + part_notes + list(links_res.get("warnings", [])) + _others_rebuilt(links_res)
        warnings += moved_parts_warnings(poses_before, links._occurrences(s), "the bolted connection", session=s)
        return dict(conn_record, warnings=warnings)


def list_bolted_connections(ws, assembly: str) -> dict:
    """List all bolted connections recorded in `assembly`."""
    doc = ws.get(assembly, ASSEMBLY)
    conns = doc.metadata().get("bolted_connections", {})
    files = linked_files(doc.session) if conns else {}
    return {
        "connections": {cid: _as_linked(c, files) for cid, c in conns.items()},
        "count": len(conns),
    }


def delete_bolted_connection(ws, assembly: str, id: str) -> dict:
    """Delete a bolted connection from an assembly: removes fastener parts, joints and hole features
    from penetrated components, then saves the assembly and components. Everything is as before when it fails."""
    doc = ws.get(assembly, ASSEMBLY)
    conn = doc.metadata().get("bolted_connections", {}).get(id)
    if conn is None:
        raise KeyError(f"no bolted connection {id!r} in assembly {assembly!r}")
    conn = _with_holes(ws, doc, id, _as_linked(conn, linked_files(doc.session)), {})

    def written(p):  # not a plate without a hole of this connection, nor one exchanged for a part that does not have it (#499)
        return bool(set(p.get("hole_features") or [p.get("hole_feature")]) - {None, *p.get("no_hole", ())})

    # every file this writes, checked before the first change: no half-deleted connection when one is refused (#190).
    # Only parts that get a hole removed are written; an open copy of one that was saved elsewhere since it was
    # loaded is reloaded here (or refused, with unsaved changes) rather than in the middle of the deletion
    for p_info in conn.get("parts", []):
        if not written(p_info):
            continue
        check_windows_writable(p_info["file"])
        _open_part_doc(ws, p_info["file"])  # an open copy is read again here, or refused with unsaved changes
    check_windows_writable(doc.path)
    for p_info in conn.get("parts", []):
        # a part without a hole of this connection is not written: its file may be gone
        if written(p_info) and p_info.get("file") and not Path(p_info["file"]).is_file():
            raise FileNotFoundError(f"part file {p_info['file']!r} of {id!r} not found: put it back before deleting, nothing was changed")
    with _rollback_guard(ws, doc, _assembly_backup_paths(doc)):
        return _delete_bolted_connection(ws, assembly, id)


def _delete_bolted_connection(ws, assembly: str, id: str) -> dict:
    doc = ws.get(assembly, ASSEMBLY)
    s = doc.session
    meta = doc.metadata()
    conns = meta.get("bolted_connections", {})
    if id not in conns:
        raise KeyError(f"no bolted connection {id!r} in assembly {assembly!r}")
    files = linked_files(doc.session)
    conn = _with_holes(ws, doc, id, _as_linked(conns[id], files), {})

    removed_joints = []
    removed_components = []
    removed_holes = {}
    missing_holes = {}

    in_place = links.in_place(ws, doc)
    _free_other_anchors(ws, doc, id)

    # 1. Delete joints
    for j in conn.get("joints", []):
        try:
            s.cmd("joint.delete", {"joint": j})
            removed_joints.append(j)
        except Exception:
            pass
        links.forget(doc, j)

    # 2. Delete fastener components
    comps_to_delete = set(conn.get("components", []))
    fastener_occs = set()
    for key in ("screw", "nut", "insert"):
        if conn.get(key):
            fastener_occs.add(conn[key])
    for key in ("screws", "nuts", "inserts", "washers"):
        for item in conn.get(key, []):
            if item:
                fastener_occs.add(item)
    for inst in conn.get("instances", []):
        for key in ("screw", "nut", "insert"):
            if inst.get(key):
                fastener_occs.add(inst[key])
        for w in inst.get("washers", []):
            if w:
                fastener_occs.add(w)

    current_comps = s.cmd("component.list")["components"]
    for c in current_comps:
        if c["id"] == 0:
            continue
        c_occs = {o["name"] for o in c.get("occurrences", [])}
        if c["id"] in comps_to_delete or c["name"] in comps_to_delete or bool(c_occs & fastener_occs):
            try:
                s.cmd("component.break_link", {"component": c["id"]})
            except Exception:
                pass
            try:
                s.cmd("component.delete", {"component": c["id"]})
                removed_components.append(c["name"])
            except Exception:
                pass

    # 3. Delete hole features in component files
    exchanged, gone = [], set()
    in_use = {Path(p["file"]).resolve() for p in conn.get("parts", [])}
    linked = {Path(f).resolve() for f in files.values()}

    def feats_of(p):
        return list(p.get("hole_features") or [p["hole_feature"]] if p.get("hole_feature") or p.get("hole_features") else [])

    for p_info in conn.get("parts", []):
        fpath = Path(p_info["file"])
        if p_info.get("made_in") and Path(p_info["made_in"]).resolve() not in in_use and Path(p_info["made_in"]).is_file():
            exchanged.append(f"{Path(p_info['made_in']).name}, which {p_info['occurrence']} was linked to when {id!r} was made, was not "
                             "changed: its hole is still in it")
        if p_info.get("no_hole"):
            exchanged.append(f"{fpath.name}, which {p_info['occurrence']} is linked to now, "
                             + (f"could not be read: a hole of {id!r} in it stays" if p_info.get("unreadable") else
                                f"keeps its holes, none there is one of {id!r}: {p_info['why']}" if len(p_info["no_hole"]) == len(feats_of(p_info)) else
                                f"keeps some of its holes: {p_info['why']}"))
        if p_info["occurrence"] not in files and fpath.resolve() not in linked:
            exchanged.append(f"no part of the assembly is called {p_info['occurrence']} or linked to {fpath.name} any more: the hole of {id!r} was "
                             "taken out of that file; if the part was renamed and linked to another file, the hole is still in the other one")
        part_name = fpath.stem
        feats = feats_of(p_info)
        # a hole of that name elsewhere in an exchanged plate is not ours; two plates can have become one file with one hole
        feats = [f for f in feats if f not in p_info.get("no_hole", ()) and (fpath.resolve(), f) not in gone]
        if not feats:
            continue
        gone.update((fpath.resolve(), f) for f in feats)
        deleted_for_part, missing = [], []
        part_doc = _part_doc(ws, fpath)
        for feat in reversed(feats):
            try:
                sketch_rule.delete_with_owned(part_doc.session, feat)
                deleted_for_part.append(feat)
            except Exception:
                try:
                    part_doc.session.cmd("timeline.delete", {"features": [feat]})
                    deleted_for_part.append(feat)
                except Exception:
                    missing.append(feat)
        if missing:
            missing_holes[part_name] = missing
        if deleted_for_part:
            sketch_rule.enforce(part_doc.session)
            part_doc.save()
            if p_info.get("made_in"):  # a connection in an assembly that is not open is not seen by _hole_records
                exchanged.append(f"{', '.join(reversed(deleted_for_part))} was taken out of {fpath.name}, which {p_info['occurrence']} is linked "
                                 f"to now; if a bolted connection of an assembly that is not open uses it too, run update_links there")
            removed_holes[part_name] = deleted_for_part

    # 4. Clean up metadata before updating links so check/repair ignores the deleted connection
    curr_meta = doc.metadata()
    curr_meta.get("bolted_connections", {}).pop(id, None)
    doc.set_metadata(curr_meta)

    # 5. Update links in assembly and repair any remaining joints shifted by hole removal
    links_res = links.update_links(ws, doc, repair_moved=True, drilled=in_place)
    doc.save()

    return {
        "id": id,
        "deleted": id,
        "removed_joints": removed_joints,
        "removed_components": removed_components,
        "removed_holes": removed_holes,
        "missing_holes": missing_holes,
        "warnings": list(links_res.get("warnings", [])) + _others_rebuilt(links_res) + ([_missing_text(missing_holes)] if missing_holes else []) + exchanged,
    }


def _others_rebuilt(links_res: dict) -> list[str]:
    """update_links also repairs the other connections of the assembly: say so, a screw can have been exchanged."""
    return [f"bolted connection {b['id']!r} was made again too: {b.get('changed') or 'it follows its parts, which had moved'}"
            for b in links_res.get("bolted_connections", []) if b["status"] == "moved_repaired"]


def _missing_text(missing: dict) -> str:
    feats = ", ".join(f"{f!r} in {part}" for part, names in missing.items() for f in names)
    return f"hole feature {feats} was not found (renamed or deleted by hand?): if the hole is still there, delete it in the part"


def edit_bolted_connection(ws, assembly: str, id: str, **changes) -> dict:
    """Edit an existing bolted connection by applying changes (e.g. size, length, fit, counterbore).
    Implemented as delete + recreate with the same positions; old state is fully restored on error."""
    return _edit_bolted_connection(ws, assembly, id, changes)


def _edit_bolted_connection(ws, assembly: str, id: str, changes: dict, keep_parts: bool = False) -> dict:
    """`keep_parts`: the caller chose the position, not the user, so a plate of the old connection that the new one
    would miss is an error, not a choice (#399)."""
    doc = ws.get(assembly, ASSEMBLY)
    meta = doc.metadata()
    conns = meta.get("bolted_connections", {})
    if id not in conns:
        raise KeyError(f"no bolted connection {id!r} in assembly {assembly!r}")
    old_conn = _with_holes(ws, doc, id, _as_linked(conns[id], linked_files(doc.session)), {})
    if why := _exchanged_text(old_conn):
        raise ValueError(f"cannot edit {id!r}: {why}")

    old_params = dict(old_conn.get("parameters", {}))
    if not old_params:
        old_params = {
            "placement": old_conn.get("placement"),
            "pattern": old_conn.get("pattern"),
            "size": old_conn.get("size"),
            "fasteners": {
                "washer_head": old_conn.get("washer_head"),
                "washer_nut": old_conn.get("washer_nut"),
            },
            "fit": old_conn.get("fit", "normal"),
            "counterbore": bool(old_conn.get("counterbore")),
            "connection_type": old_conn.get("type", "through"),
            "blind_material": old_conn.get("blind_material"),
            "use_insert": (old_conn.get("type") == "insert"),
            "name": id,
            "parts": old_conn.get("parameters", {}).get("parts"),
            "head": old_conn.get("head", "cap"),
        }
    if "head" not in old_params:
        old_params["head"] = old_conn.get("head", "cap")
    if old_params.get("placement"):
        old_params["placement"] = _known_fields(old_params["placement"], _PLACEMENT_FIELDS.get(_placement_kind(old_params["placement"])))
    if old_params.get("pattern"):
        old_params["pattern"] = _known_fields(old_params["pattern"], _PATTERN_FIELDS.get(_pattern_kind(old_params["pattern"])))
    old_params["fasteners"] = _known_fields(old_params.get("fasteners"), _FASTENER_FIELDS)

    new_params = dict(old_params)
    for k, v in changes.items():
        if k == "fasteners" and isinstance(v, dict):
            m_fasteners = dict(old_params.get("fasteners") or {})
            m_fasteners.update(v)
            new_params["fasteners"] = m_fasteners
        else:
            new_params[k] = v
    new_params["name"] = id

    if not changes.get("placement") and old_conn.get("anchor"):
        # the stored placement is a world position: after a move it would drill beside the old hole (#399)
        places = {}
        state = next((r for r in check_and_update_bolted_connections(ws, doc, places=places) if r["id"] == id), {})
        lost = state.get("status") == "anchor_lost"
        if state.get("displaced"):
            raise ValueError(f"the parts of {id!r} have moved against each other since it was made: "
                             + ("" if lost else "call update_links with repair=True first, or ") + "pass a new placement")
        if lost and "parts" not in changes:
            keep_parts = True  # the place is the old one: it must still go through every plate
        if id in places:  # all plates together, or the face the screw starts on: follow it
            new_params["placement"], pattern = places[id]
            if "pattern" not in changes:
                new_params["pattern"] = pattern
            keep_parts = keep_parts or "parts" not in changes

    # Pre-validate size / fit / material / head if provided
    if "size" in new_params and new_params["size"]:
        hole_tables.normalize_size(new_params["size"])
    if "fit" in new_params and new_params["fit"]:
        hole_tables.normalize_fit(new_params["fit"])
    if "head" in new_params and new_params["head"]:
        h_val = (new_params["head"] or "cap").strip().lower()
        if h_val not in ("cap", "countersunk"):
            raise ValueError(f"unsupported head {new_params['head']!r} (must be 'cap' or 'countersunk')")
    if new_params.get("connection_type") == "blind" and new_params.get("blind_material"):
        hole_tables.normalize_material(new_params["blind_material"])

    # Back up the assembly, all linked/bolted part files (including other connections that update_links may repair),
    # and any standard parts created or overwritten during delete/recreate (#205)
    with _rollback_guard(
        ws,
        doc,
        _assembly_backup_paths(doc, [p_info["file"] for p_info in old_conn.get("parts", []) if p_info.get("file")]),
    ):
        # 1. Delete old connection
        gone = delete_bolted_connection(ws, assembly, id)
        if gone["missing_holes"]:
            raise ValueError(f"cannot edit {id!r}: {_missing_text(gone['missing_holes'])}; rename the feature back, or delete the "
                             "connection and make a new one")

        # 2. Recreate with new_params
        new_conn = bolted_connection(ws, assembly, **new_params)
        new_conn["warnings"] += [w for w in gone["warnings"] if isinstance(w, str)]  # another connection made again on the way
        if keep_parts:
            # by file, as a component can have been renamed; every plate of a stack has its own
            now = {Path(p["file"]).resolve() for p in new_conn["parts"]}
            lost = [p["occurrence"] for p in old_conn.get("parts", []) if Path(p["file"]).resolve() not in now]
            if lost:
                raise ValueError(f"{', '.join(lost)} no longer lies on the screw axis of {id!r}, the connection would lose it: move it "
                                 "back, or pass a new placement to edit_bolted_connection")
        return new_conn


def _stack_now(ws, doc, conn: dict, occs: dict, pos: list[float], dir_w: list[float], faces: dict, k: int = 0) -> dict:
    """The recorded plates of `conn` as they are now on the line pos + s * dir_w of its screw `k`, without the holes of the connection:
    `height` (_stack_height), `was` (s where the screw entered the first plate when it was made), `mouth` (from there to the first
    plate's face), `last` (thickness of the last plate), `plates` (thickness of each), `faces` (where each begins), `loc` (the point on
    the first). ValueError when a plate is not there. `faces` as argument: {file: _ray_faces}, filled here."""
    linked, lmap = {}, links._links(doc.session)
    for o in occs.values():
        if ln := lmap.get(o["component"]):
            linked.setdefault(Path(ln["file"]).resolve(), []).append(o)
    known = (conn.get("stack") or [{}] * (k + 1))[k].get("faces")
    anchor = conn.get("anchor") or {}
    out, first = [], None
    for i, p in enumerate(conn.get("parts", [])):
        file = Path(p["file"]).resolve()
        same = linked.get(file, [])
        occ = occs.get(p["occurrence"]) or (same[0] if len(same) == 1 else None)  # its component may have been renamed
        if occ is None:
            raise ValueError(f"{p['occurrence']} is not in the assembly any more")
        if file not in faces:
            faces[file] = _ray_faces(ws, str(file))
        hits = _ray_hits(faces[file], occ["transform"], pos, dir_w, _own_faces(faces[file], p))
        local = p["pattern_pos"][k] if p.get("pattern_pos") else p.get("local_pos")
        # records from before #399 do not say where the screw entered: the first plate at the anchor, the others behind the one before
        was = g.dot(g.sub(g.apply_point(occ["transform"], local), pos), dir_w) if local else out[-1]["s_exit"] if out else 0.0
        # the face it entered through, also when that moved (the floor of a pocket); else the nearest
        face = known[i] if known else anchor.get("face") if i == 0 and anchor.get("kind") == "plane" else None
        into = [h for h in hits if h[1] < 0]
        named = [h for h in into if face and links._base(h[2]) == links._base(face)]
        hit = min(named or into, key=lambda h: abs(h[0] - was), default=None)
        if hit is None or hits[-1][0] - hit[0] <= 1e-3:
            raise ValueError(f"{p['occurrence']} no longer lies on the screw axis")
        out.append({"thickness": hits[-1][0] - hit[0], "s_entry": hit[0], "s_exit": hits[-1][0], "face": hit[2]})
        first = first or {"was": was, "mouth": round(hit[0] - was, 6), "loc": hit[4]}
    return {**first, "height": round(_stack_height(out, conn.get("type", "through") != "through"), 6), "last": round(out[-1]["thickness"], 6),
            "plates": [p["thickness"] for p in out], "faces": [p["face"] for p in out]}


def _stack_change(conn: dict, now: dict, k: int, first: dict) -> str | None:
    """Why screw `k` of `conn` no longer suits its plates `now` (`_stack_now`, `first` for screw 0): their height is not the one its length
    was chosen for, or the plate with the thread or insert has become too thin for the hole. None when it does (#475)."""
    kind, size = conn.get("type", "through"), conn["size"]
    into_last = kind != "through"
    here, thinner = now["height"], True
    if base := conn.get("stack"):
        was, thinner = base[k]["height"], now["last"] < base[k]["last"] - 1e-2
        same = abs(here - was) <= 1e-2
        # from where the screw entered, not from the face a ray meets now that the hole is there
        here, was = here + base[k]["mouth"], was + base[k]["mouth"]
    elif conn.get("grip_length") is None:
        same = True
    elif k:  # an earlier version measured the first screw only, and saw to it that the plates are as thick at the others
        was = here - sum(now["plates"]) + sum(first["plates"])
        same = all(abs(a - b) <= 1e-2 for a, b in zip(now["plates"], first["plates"]))
    else:  # it recorded only the grip, first without the air between the plates
        washer = bool(conn.get("washer_head"))
        sunk = (conn.get("parameters") or {}).get("counterbore", conn.get("counterbore")) and conn.get("head", "cap") == "cap"
        was = conn["grip_length"] + (hole_tables.counterbore(size, with_washer=washer)["depth"] if sunk else 0.0) \
            - (standard_parts.ISO_7089[size]["h"] if washer else 0.0)
        same = min(abs(here - was), abs(sum(now["plates"][:-1] if into_last else now["plates"]) - was)) <= 1e-2
        if not same and abs(now["mouth"]) > 1e-2 and abs(here + now["mouth"] - was) <= 1e-2:
            raise ValueError(f"the face the screw starts on in {conn['parts'][0]['occurrence']} is gone, and this connection of an earlier version "
                             "does not say whether its own hole took it or the part changed; if the screw is right, call "
                             "edit_bolted_connection without changing anything, else pass a new placement")
    if not same:
        return f"the plates the screw clamps are {here:g} mm high, the {size}x{conn.get('screw_length', 0):g} screw was chosen for {was:g} mm"
    deep = (conn.get("drill_depth") or 0.0) + hole_tables.drill_point_depth(size, 118.0) if kind == "blind" else \
        conn.get("mounting_hole_depth") or 0.0 if kind == "insert" else 0.0
    if thinner and deep > now["last"] + 1e-2:
        return f"{conn['parts'][-1]['occurrence']} is now {now['last']:g} mm thick, the hole for the {'thread' if kind == 'blind' else 'insert'} is {deep:.1f} mm deep"
    return None


# set while check_and_update_bolted_connections rebuilds one connection: the update_links in there only reports the others, the loop comes to
# them itself. Otherwise n connections that cannot be rebuilt were tried in every order.
_REBUILDING: contextvars.ContextVar[bool] = contextvars.ContextVar("_bolted_rebuilding", default=False)


def check_and_update_bolted_connections(ws, doc, repair: bool = False, places: dict | None = None) -> list[dict]:
    """Check every recorded bolted connection in `doc` against its anchor.
    If an anchor has moved (> 1e-3 mm), rebuilds it via edit_bolted_connection when repair=True.
    When repair=False, reports 'moved' without modifying files.
    A connection whose plates became thicker or thinner is reported as 'stack_changed' (`error` says how) and rebuilt with a screw
    that fits when repair=True (#475); 'stack_unknown' when a plate is gone from the screw axis or the assembly.
    Plates are read from the file they are linked to now; 'hole_missing' when one was exchanged for a part
    without the hole, with another connection's or with one the screw does not fit (#499).
    Lost anchors are reported as 'anchor_lost' without guessing; `error` says what to do. An anchor in the hole of another connection,
    as recorded before #491, is no anchor: the place where the connection was drilled counts.
    `places` takes {id: (placement, pattern)} at the present position of each moved or changed connection.
    Returns: [{'id': id, 'status': 'ok'|'moved'|'stack_changed'|'stack_unknown'|'hole_missing'|'moved_repaired'|'anchor_lost'|'failed',
               'shifted_by': [dx, dy, dz], 'error'?: str, 'changed'?: str}]"""
    meta = doc.metadata()
    conns = meta.get("bolted_connections", {})
    results = []
    repair = repair and not _REBUILDING.get()
    faces: dict = {}
    records = None

    for conn_id in sorted(list(conns.keys())):
        curr_meta = doc.metadata().get("bolted_connections", {})
        if conn_id not in curr_meta:
            continue
        conn_meta = _with_holes(ws, doc, conn_id, _as_linked(curr_meta[conn_id], linked_files(doc.session)), faces)
        exchanged = any("made_in" in p for p in conn_meta.get("parts") or [])
        if why := _exchanged_text(conn_meta):
            results.append({"id": conn_id, "status": "hole_missing", "shifted_by": [0.0, 0.0, 0.0], "error": why})
            continue

        anchor = conn_meta.get("anchor")
        if not anchor and conn_meta.get("instances"):
            anchor = conn_meta["instances"][0].get("anchor")

        if not anchor:
            results.append({
                "id": conn_id,
                "status": "stack_unknown" if exchanged else "ok",
                "shifted_by": [0.0, 0.0, 0.0],
                **({"error": "a plate was exchanged, and this connection of an earlier version does not say where it was placed: if the screw no "
                             "longer fits, pass a new placement to edit_bolted_connection"} if exchanged else {}),
            })
            continue

        lost = None
        if anchor.get("kind") in ("cylinder", "axis"):
            records = _hole_records(ws, doc) if records is None else records
            state, mate = _anchor_state(ws, doc, conn_id, conn_meta, anchor, records, faces)
            if state:
                anchor = _axis_anchor(anchor, mate)
            if state in ("left", "lost"):
                why = f"the face of {anchor['occurrence']} that {conn_id!r} was placed on is gone" if state == "lost" else \
                    f"{conn_id!r} was placed on the axis of {mate or 'another connection'!r}, which is elsewhere now"
                lost = {"id": conn_id, "status": "anchor_lost", "shifted_by": [0.0, 0.0, 0.0],
                        "error": f"{why}; its own hole is still where it was: edit_bolted_connection without changes makes it again there, "
                                 "for the plates as they are; or pass a new placement"}
        st, new_pos, new_dir = _resolve_anchor(ws, doc, anchor)
        if st != "ok":
            results.append({
                "id": conn_id,
                "status": "anchor_lost",
                "shifted_by": [0.0, 0.0, 0.0],
                "error": f"the face of {anchor.get('occurrence')} that {conn_id!r} was placed on is gone: pass a new placement to "
                         "edit_bolted_connection, or delete the connection",
            })
            continue

        has_moved, shifted_by = _check_anchor_movement(anchor, new_pos, new_dir)

        occs = {o["name"]: o for o in links._occurrences(doc.session).values()}
        anchor_occ = occs.get(anchor.get("occurrence"))
        t_occ = anchor_occ.get("transform") if anchor_occ else None

        old_params = dict(conn_meta.get("parameters", {}))
        pattern_params = None
        if old_params.get("pattern"):
            pattern_params = dict(old_params["pattern"])
        elif conn_meta.get("pattern"):
            pattern_params = dict(conn_meta["pattern"])
        elif anchor.get("pattern"):
            pattern_params = dict(anchor["pattern"])

        # Check if pattern has local recorded values from anchor if missing in pattern_params
        if pattern_params and anchor.get("pattern"):
            for lk in ("axis_local", "axis_point_local", "directions_local", "direction_local"):
                if lk in anchor["pattern"] and lk not in pattern_params:
                    pattern_params[lk] = anchor["pattern"][lk]

        pattern_changed = False
        if pattern_params and t_occ:
            p_type = (pattern_params.get("type") or "").strip().lower()
            if p_type in ("circular", "circle"):
                if "axis_local" in pattern_params:
                    cur_axis = g.unit(g.apply_dir(t_occ, pattern_params["axis_local"]))
                    if g.norm(g.sub(cur_axis, pattern_params.get("axis", [0, 0, 1]))) > 1e-3:
                        pattern_changed = True
                if "axis_point_local" in pattern_params:
                    cur_ap = g.apply_point(t_occ, pattern_params["axis_point_local"])
                    if g.norm(g.sub(cur_ap, pattern_params.get("axis_point", [0, 0, 0]))) > 1e-3:
                        pattern_changed = True
            elif p_type in ("rectangular", "grid", "linear", "line"):
                if "directions_local" in pattern_params:
                    cur_dirs = [g.unit(g.apply_dir(t_occ, d)) for d in pattern_params["directions_local"]]
                    old_dirs = pattern_params.get("directions", [])
                    if any(g.norm(g.sub(cd, od)) > 1e-3 for cd, od in zip(cur_dirs, old_dirs)):
                        pattern_changed = True
                if "direction_local" in pattern_params:
                    cur_d = g.unit(g.apply_dir(t_occ, pattern_params["direction_local"]))
                    if g.norm(g.sub(cur_d, pattern_params.get("direction", [1, 0, 0]))) > 1e-3:
                        pattern_changed = True

        # the plates: their holes must still lie on the screw axis, at the same distance from the plate that holds the
        # anchor, and in a pattern each hole over its counterpart there (#399)
        plates = [(p, occs[p["occurrence"]]["transform"]) for p in conn_meta.get("parts", [])
                  if p.get("local_pos") and p.get("occurrence") in occs]
        ref, ref_t = next((x for x in plates if x[0]["occurrence"] == anchor.get("occurrence")), plates[0] if plates else (None, None))
        displaced, start = [], 0.0
        for p_info, t in plates:
            at = g.apply_point(t, p_info["local_pos"])
            start = min(start, g.dot(g.sub(at, new_pos), new_dir))
            step = g.dot(g.sub(at, g.apply_point(ref_t, ref["local_pos"])), new_dir)
            off = g.dist_to_line(at, new_pos, new_dir) > 1e-2 or abs(step - p_info.get("depth", 0.0) + ref.get("depth", 0.0)) > 1e-2
            for mine, there in zip(p_info.get("pattern_pos") or (), ref.get("pattern_pos") or ()):
                off = off or g.dist_to_line(g.apply_point(t, mine), g.apply_point(ref_t, there), new_dir) > 1e-2
            if off:
                displaced.append(p_info["occurrence"])

        in_place = not has_moved and not pattern_changed and not displaced
        # a thicker plate in the place of another moves the face the screw starts on: say what it clamps now, not only that (#499)
        compare = in_place or exchanged and not pattern_changed
        change = None
        try:
            if conn_meta.get("parts"):
                first = _stack_now(ws, doc, conn_meta, occs, new_pos, new_dir, faces)
                # where to start the ray of a rebuild: as far from the first plate's face as when the connection was made
                if conn_meta.get("stack"):
                    here = first["was"] + first["mouth"] - conn_meta["stack"][0]["mouth"]
                else:
                    here = min(0.0, first["was"], first["was"] + first["mouth"])
                start = min([here, *(g.dot(g.sub(g.apply_point(t, p["local_pos"]), new_pos), new_dir) for p, t in plates
                                     if p is not conn_meta["parts"][0])])
                change = _stack_change(conn_meta, first, 0, first) if compare else None
                for k in range(1, len(ref.get("pattern_pos") or ()) if compare and ref and not change else 0):
                    at = g.apply_point(ref_t, ref["pattern_pos"][k])
                    change = change or _stack_change(conn_meta, _stack_now(ws, doc, conn_meta, occs, at, new_dir, faces, k), k, first)
        except (ValueError, OSError, SolidCraftError) as e:
            if in_place:
                results.append(lost or {"id": conn_id, "status": "stack_unknown", "shifted_by": [0.0, 0.0, 0.0],
                                "error": f"cannot tell whether the screw still fits: {e}"})
                continue

        if compare and conn_meta.get("misfit"):
            change = change or conn_meta["misfit"]
        if in_place and not change:
            results.append(lost or {
                "id": conn_id,
                "status": "ok",
                "shifted_by": [0.0, 0.0, 0.0],
            })
            continue

        # a point placement whatever the old one was: `occurrence` and `face` of a hole placement do not belong to it
        # `start` lies on the first plate, or before a plate that was lifted off the others
        new_placement = {"type": "point", "position": [round(x, 6) for x in g.add(new_pos, g.scale(new_dir, start))],
                         "direction": [round(x, 6) for x in new_dir]}

        if pattern_params:
            p_type = (pattern_params.get("type") or "").strip().lower()
            if p_type in ("circular", "circle"):
                if t_occ and ("axis_local" in pattern_params or "axis_point_local" in pattern_params):
                    if "axis_local" in pattern_params:
                        new_axis = g.unit(g.apply_dir(t_occ, pattern_params["axis_local"]))
                        pattern_params["axis"] = [round(x, 6) for x in new_axis]
                    if "axis_point_local" in pattern_params:
                        new_ap = g.apply_point(t_occ, pattern_params["axis_point_local"])
                        pattern_params["axis_point"] = [round(x, 6) for x in new_ap]
                    elif "axis_point" in pattern_params:
                        old_ap = pattern_params["axis_point"]
                        pattern_params["axis_point"] = [
                            round(old_ap[i] + shifted_by[i], 6) for i in range(3)
                        ]
                else:
                    # Legacy behavior: axis remains unchanged, axis_point is shifted by shifted_by
                    if "axis_point" in pattern_params:
                        old_ap = pattern_params["axis_point"]
                        pattern_params["axis_point"] = [
                            round(old_ap[i] + shifted_by[i], 6) for i in range(3)
                        ]
            elif p_type in ("rectangular", "grid"):
                if t_occ and ("directions_local" in pattern_params or "direction_local" in pattern_params):
                    if "directions_local" in pattern_params:
                        new_dirs = [g.unit(g.apply_dir(t_occ, d)) for d in pattern_params["directions_local"]]
                        pattern_params["directions"] = [[round(x, 6) for x in d] for d in new_dirs]
                    if "direction_local" in pattern_params:
                        new_d = g.unit(g.apply_dir(t_occ, pattern_params["direction_local"]))
                        pattern_params["direction"] = [round(x, 6) for x in new_d]
                # Legacy behavior: directions unchanged
            elif p_type in ("linear", "line"):
                if t_occ and ("direction_local" in pattern_params or "directions_local" in pattern_params):
                    if "direction_local" in pattern_params:
                        new_d = g.unit(g.apply_dir(t_occ, pattern_params["direction_local"]))
                        pattern_params["direction"] = [round(x, 6) for x in new_d]
                    if "directions_local" in pattern_params:
                        new_dirs = [g.unit(g.apply_dir(t_occ, d)) for d in pattern_params["directions_local"]]
                        pattern_params["directions"] = [[round(x, 6) for x in d] for d in new_dirs]
                # Legacy behavior: directions unchanged
        new_pattern = _known_fields(pattern_params, _PATTERN_FIELDS.get(_pattern_kind(pattern_params))) if pattern_params else pattern_params
        if places is not None:
            places[conn_id] = (new_placement, new_pattern)

        if lost:
            results.append({**lost, "shifted_by": shifted_by, **({"displaced": displaced} if displaced else {})})
            continue

        if not repair:
            results.append({
                "id": conn_id,
                "status": "stack_changed" if change else "moved",
                "shifted_by": shifted_by,
                **({"displaced": displaced} if displaced else {}),
                **({"error": f"{change}; update_links with repair=True makes the connection again for the plates as they are"} if change else {}),
            })
            continue

        token = _REBUILDING.set(True)
        faces.clear()  # the rebuild drills the plates
        records = None
        try:
            new_conn = _edit_bolted_connection(ws, doc.name, conn_id, {"placement": new_placement, "pattern": new_pattern}, keep_parts=True)
            notes = [w for w in new_conn["warnings"] if isinstance(w, str)]
            results.append({
                "id": conn_id,
                "status": "moved_repaired",
                "shifted_by": shifted_by,
                **({"changed": f"{change}; now {new_conn['size']}x{new_conn['screw_length']:g}"} if change else {}),
                **({"warnings": notes} if notes else {}),
            })
        except Exception as e:
            results.append({
                "id": conn_id,
                "status": "failed",
                "shifted_by": shifted_by,
                "error": f"{change}: {e}" if change else str(e),
            })
        finally:
            _REBUILDING.reset(token)

    return results


__all__ = [
    "preview_bolted_connection",
    "bolted_connection",
    "list_bolted_connections",
    "delete_bolted_connection",
    "edit_bolted_connection",
    "check_and_update_bolted_connections",
]
