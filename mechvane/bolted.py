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
from .documents import ASSEMBLY, PART, check_windows_writable, reload_windows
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
    target = fpath.resolve()
    if target == doc.path.resolve():
        return doc
    for d in ws.file_docs():
        if d.path.resolve() == target:
            return d
    return None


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
    for fpath in reopen_order:
        live = _find_live_doc(ws, doc, fpath)
        if live is not None:
            try:
                back = False
                if id(live) in checkpoints:
                    try:
                        live.session.cmd("edit.restore_checkpoint", {"checkpoint": checkpoints[id(live)]})
                        back = True
                    except Exception:
                        pass
                if back and fpath not in put_back:
                    continue  # its file was never written here: a change by someone else is still caught by the next save
                if back:
                    live.file_put_back = True
                else:
                    live.session.tool("open", {"path": str(fpath)})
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
    target = Path(fpath).resolve()
    for d in ws.file_docs():
        if d.path.resolve() == target:
            return ws._fresh(d)
    return None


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
        reader = ws.reader(link["file"])
        try:
            faces = links._part_faces(reader)
            cyl_faces = {f["name"]: f for f in faces if f.get("cylinder")}
            binfo = reader.cmd("document.inspect", {"measure": True}).get("bodies", [])
            edges_by_body = {}
            bbox_by_body = {b["name"]: b.get("bbox") for b in binfo}
            for b in binfo:
                edges_by_body[b["name"]] = reader.cmd("model.edges", {"body": b["name"]}).get("edges", [])
        finally:
            reader.close()

        t_occ = occ["transform"]
        t_inv = g.invert_rigid(t_occ)

        hits = []
        for f in faces:
            norm_loc = f.get("plane_normal")
            pt_loc = f.get("point")
            if not norm_loc or not pt_loc:
                continue
            norm_w = g.unit(g.apply_dir(t_occ, norm_loc))
            pt_w = g.apply_point(t_occ, pt_loc)
            denom = g.dot(dir_w, norm_w)
            if abs(denom) < 1e-6:
                continue
            s_val = g.dot(g.sub(pt_w, p0), norm_w) / denom
            if s_val < -1e-4:
                continue
            x_w = g.add(p0, g.scale(dir_w, s_val))
            x_loc = g.apply_point(t_inv, x_w)

            b_name = f.get("body")
            # A hit on the extended plane of a face whose edges were not found (e.g. a chamfer) would pass
            # _point_in_face; outside its body's box it cannot be on the face
            box = bbox_by_body.get(b_name)
            if box and any(not (box["min"][i] - 1e-3 <= x_loc[i] <= box["max"][i] + 1e-3) for i in range(3)):
                continue
            body_edges = edges_by_body.get(b_name, [])
            f_edges = [e for e in body_edges if g.edge_touches(e["name"], f["name"])]
            if not _point_in_face(x_loc, f, f_edges, cyl_faces):
                continue
            hits.append((s_val, denom, f["name"], x_w, x_loc))

        hits.sort(key=lambda h: h[0])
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


def _determine_anchor(ws, doc, ray_pos: list[float], ray_dir: list[float], penetrations: list[dict]) -> dict:
    """Determine geometric anchor for a bolted connection instance.
    Priority 1: Coaxial cylindrical face (boss/dome or pre-existing hole) in carrier/penetrated part.
    Priority 2: Entry face of topmost part with edge distances / local offset in part coordinates."""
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
        finally:
            reader.close()

        cyl_matches = []
        for f in faces:
            c = f.get("cylinder")
            if not c:
                continue
            c_axis = g.unit(c["axis"])
            if not g.parallel(d_loc, c_axis, 1e-4):
                continue
            dist = g.dist_to_line(p_loc, c["origin"], c_axis)
            if dist < 1e-3:
                cyl_matches.append(f)

        if cyl_matches:
            hole_cyls = [
                f for f in cyl_matches
                if any(k in f.get("name", "").lower() for k in (":bore:", ":cut:", "hole"))
            ]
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
    f_edges = [e for e in body_edges if entry_face_name and (g.edge_touches(e["name"], entry_face_name) or links._base(entry_face_name) in [links._base(x) for x in e["name"].split("|")])]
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
            "ref_u": ref_u,
            "offset_u": round(offset_u, 6),
            "ref_v": ref_v,
            "offset_v": round(offset_v, 6),
        })

    return anchor_data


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
            f_edges = [e for e in b_edges if g.edge_touches(e["name"], f["name"]) or links._base(f["name"]) in [links._base(x) for x in e["name"].split("|")]]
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


def _check_stack(ws, doc, p0, dir_w, penetrated, parts, head_room=0.0) -> list[str]:
    """Warnings about a stack the screw may not clamp (#399): an air gap between two plates (it counts to the grip length),
    or a plate in front of the start point that covers the screw head (`head_room`: its height above the first plate)."""
    notes = []
    for a, b in zip(penetrated, penetrated[1:]):
        gap = b["s_entry"] - a["s_exit"]
        if gap > STACK_GAP:
            notes.append(f"air gap of {gap:.2f} mm between {a['occurrence']['name']} and {b['occurrence']['name']}: it counts to the "
                         "screw length, and tightening bends the plates; move them together or add a spacer part")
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
        raise ValueError("; ".join([str(e), *gaps])) from None
    step = math.ceil((required - 1e-4) / 5.0) * 5.0
    if step < length and _shank(norm, size, length) > limit + 1e-4 >= _shank(norm, size, step):
        notes.append(f"{step:g} mm is not a preferred length of {norm} {size}, check that it can be bought: the next preferred one, "
                     f"{length:g} mm, has its thread too far down")
        return step
    return length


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
        if fpath in seen_files:
            raise ValueError(
                f"cannot create bolted connection through duplicate part file {fpath.name!r}; "
                f"each connected plate must be a distinct part file"
            )
        seen_files.add(fpath)

    # Collision check: reject penetrating bodies in the bolted stack before proceeding
    _check_part_collisions(doc, penetrated)

    stack_notes = _check_stack(ws, doc, rays[0][0], rays[0][1], penetrated, parts,
                               head_room=0.0 if counterbore or is_countersunk else float(canon_size[1:]))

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
    gaps = sum(max(0.0, b["s_entry"] - a["s_exit"]) for a, b in zip(penetrated, penetrated[1:]))
    grip_length = clamped_thickness + (gaps if gaps > STACK_GAP else 0.0) - cb_depth + h_head_w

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
                f"exceeding mounting hole depth ({m_hole['min_depth']:.1f} mm)"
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
                screw_length = _screw_length(canon_size, req_length, screw_norm, stack_notes, grip_length + h_nut_w)
            except ValueError as e:
                if parts is None:
                    pen_names = [p["occurrence"]["name"] for p in penetrated]
                    raise ValueError(
                        f"{e}; penetrated parts: {pen_names}; use 'parts' to restrict bolted connection to specific occurrences"
                    ) from None
                raise

        _check_thread_reach(screw_norm, canon_size, screw_length, req_length, grip_length + h_nut_w, "the nut sits")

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
                if live.path.resolve() == extra_resolved:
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
            if live is doc or (live.path.resolve() in self.copies and live.dirty()):
                try:
                    self.unsaved.append((live, live.session.cmd("edit.checkpoint")["checkpoint"]))
                except Exception:
                    pass  # no checkpoint: the file is reopened, as for a saved document
        self.created_files: list[Path] = []
        self._created_set: set[Path] = set()

    def ensure_backed_up(self, path: Path) -> None:
        """Back up an existing file before overwriting it, unless it was created inside this scope."""
        resolved = Path(path).resolve()
        if resolved in self._created_set or resolved in self.copies or not resolved.exists():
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
    for k in range(N):
        pen_k = all_penetrations[k]
        anchor_k = _determine_anchor(ws, doc, rays[k][0], rays[k][1], pen_k)
        anchors.append(anchor_k)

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

    # Back up the assembly, every linked/bolted part file, and any overwritten standard parts for rollback
    asm_dir = doc.path.parent
    with _rollback_guard(ws, doc, _assembly_backup_paths(doc, [p["file"] for p in all_penetrations[0]])):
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
                ins_ruthex = links.insert(ws, doc, str(insert_path), name=ins_cname, translate=p_ins_bearing, rotate=fastener_rot)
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
                s.cmd("joint.create", ins_jp)
                links.record(ws, doc, ins_jname, ins_jp)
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
                s.cmd("joint.create", hw_jp)
                links.record(ws, doc, hw_jname, hw_jp)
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
                s.cmd("joint.create", screw_jp)

                # Verify screw shank orientation in world coordinates: shank extends along dir_k
                occs_now = {o["name"]: o for o in links._occurrences(s).values()}
                if inst_screw in occs_now:
                    shank_w = g.unit(g.apply_dir(occs_now[inst_screw]["transform"], [0.0, 0.0, -1.0]))
                    if g.dot(shank_w, dir_k) < 0.5:
                        needed_flip = not screw_jp.get("flip", False)
                        s.cmd("joint.edit", {"joint": screw_jname, "flip": needed_flip})
                        screw_jp["flip"] = needed_flip

                links.record(ws, doc, screw_jname, screw_jp)
                inst_joints.append(screw_jname)
                all_created_joints.append(screw_jname)
            else:
                screw_target_occ = head_washer_occ if head_washer_occ else top_p_k["occurrence"]["name"]
                screw_jp = {
                    "type": "rigid",
                    "name": screw_jname,
                    "flip": True,
                    "a": {"occurrence": screw_target_occ, "circle": p_screw_bearing},
                    "b": {"occurrence": inst_screw, "circle": p_screw_bearing},
                }
                s.cmd("joint.create", screw_jp)

                # Determine alignment from the actual axis of the chosen joint reference against ray direction
                joints_list = s.cmd("joint.list").get("joints", [])
                created_j = next((j for j in joints_list if j.get("name") == screw_jname), None)
                if created_j and "frame_a" in created_j and "z" in created_j["frame_a"]:
                    fa_z = created_j["frame_a"]["z"]
                    needed_flip = (g.dot(fa_z, dir_k) < 0)
                    if screw_jp["flip"] != needed_flip:
                        s.cmd("joint.edit", {"joint": screw_jname, "flip": needed_flip})
                        screw_jp["flip"] = needed_flip

                # Verify screw shank orientation in world coordinates: shank extends along dir_k. The flip from
                # frame_a alone is not enough: which way a circle reference points depends on the kernel (truck
                # and solidcore orient the screw's and the plate's circles differently)
                occs_now = {o["name"]: o for o in links._occurrences(s).values()}
                if inst_screw in occs_now:
                    shank_w = g.unit(g.apply_dir(occs_now[inst_screw]["transform"], [0.0, 0.0, -1.0]))
                    if g.dot(shank_w, dir_k) < 0.5:
                        needed_flip = not screw_jp["flip"]
                        s.cmd("joint.edit", {"joint": screw_jname, "flip": needed_flip})
                        screw_jp["flip"] = needed_flip

                links.record(ws, doc, screw_jname, screw_jp)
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
                    s.cmd("joint.create", nw_jp)
                    links.record(ws, doc, nw_jname, nw_jp)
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
                s.cmd("joint.create", nut_jp)
                links.record(ws, doc, nut_jname, nut_jp)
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
        links_res = links.update_links(ws, doc, repair_moved=True)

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

        warnings = prev["warnings"] + part_notes + list(links_res.get("warnings", []))
        warnings += moved_parts_warnings(poses_before, links._occurrences(s), "the bolted connection", session=s)
        return dict(conn_record, warnings=warnings)


def list_bolted_connections(ws, assembly: str) -> dict:
    """List all bolted connections recorded in `assembly`."""
    doc = ws.get(assembly, ASSEMBLY)
    conns = doc.metadata().get("bolted_connections", {})
    return {
        "connections": dict(conns),
        "count": len(conns),
    }


def delete_bolted_connection(ws, assembly: str, id: str) -> dict:
    """Delete a bolted connection from an assembly: removes fastener parts, joints and hole features
    from penetrated components, then saves the assembly and components. Everything is as before when it fails."""
    doc = ws.get(assembly, ASSEMBLY)
    conn = doc.metadata().get("bolted_connections", {}).get(id)
    if conn is None:
        raise KeyError(f"no bolted connection {id!r} in assembly {assembly!r}")
    # every file this writes, checked before the first change: no half-deleted connection when one is refused (#190).
    # Only parts that get a hole removed are written; an open copy of one that was saved elsewhere since it was
    # loaded is reloaded here (or refused, with unsaved changes) rather than in the middle of the deletion
    for p_info in conn.get("parts", []):
        if not (p_info.get("hole_features") or p_info.get("hole_feature")):
            continue
        check_windows_writable(p_info["file"])
        _open_part_doc(ws, p_info["file"])  # an open copy is read again here, or refused with unsaved changes
    check_windows_writable(doc.path)
    for p_info in conn.get("parts", []):
        # a part without a hole of this connection is not written: its file may be gone
        has_hole = p_info.get("hole_features") or p_info.get("hole_feature")
        if has_hole and p_info.get("file") and not Path(p_info["file"]).is_file():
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
    conn = conns[id]

    removed_joints = []
    removed_components = []
    removed_holes = {}
    missing_holes = {}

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
    for p_info in conn.get("parts", []):
        fpath = Path(p_info["file"])
        part_name = fpath.stem
        part_doc = _part_doc(ws, fpath)
        feats = list(p_info.get("hole_features", []))
        if not feats and "hole_feature" in p_info:
            feats = [p_info["hole_feature"]]
        deleted_for_part, missing = [], []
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
            removed_holes[part_name] = deleted_for_part

    # 4. Clean up metadata before updating links so check/repair ignores the deleted connection
    curr_meta = doc.metadata()
    curr_meta.get("bolted_connections", {}).pop(id, None)
    doc.set_metadata(curr_meta)

    # 5. Update links in assembly and repair any remaining joints shifted by hole removal
    links_res = links.update_links(ws, doc, repair_moved=True)
    doc.save()

    return {
        "id": id,
        "deleted": id,
        "removed_joints": removed_joints,
        "removed_components": removed_components,
        "removed_holes": removed_holes,
        "missing_holes": missing_holes,
        "warnings": list(links_res.get("warnings", [])) + ([_missing_text(missing_holes)] if missing_holes else []),
    }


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
    old_conn = conns[id]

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
        if state.get("displaced"):
            raise ValueError(f"the parts of {id!r} have moved against each other since it was made: call update_links with repair=True "
                             "first, or pass a new placement")
        if state.get("status") == "moved":  # all plates together, or the face the screw starts on: follow it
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
        if keep_parts:
            # by file, as a component can have been renamed; every plate of a stack has its own
            now = {Path(p["file"]).resolve() for p in new_conn["parts"]}
            lost = [p["occurrence"] for p in old_conn.get("parts", []) if Path(p["file"]).resolve() not in now]
            if lost:
                raise ValueError(f"{', '.join(lost)} no longer lies on the screw axis of {id!r}, the connection would lose it: move it "
                                 "back, or pass a new placement to edit_bolted_connection")
        return new_conn


def check_and_update_bolted_connections(ws, doc, repair: bool = False, places: dict | None = None) -> list[dict]:
    """Check every recorded bolted connection in `doc` against its anchor.
    If an anchor has moved (> 1e-3 mm), rebuilds it via edit_bolted_connection when repair=True.
    When repair=False, reports 'moved' without modifying files.
    Lost anchors are reported as 'anchor_lost' without guessing.
    `places` takes {id: (placement, pattern)} at the present position of each moved connection.
    Returns: [{'id': id, 'status': 'ok'|'moved'|'moved_repaired'|'anchor_lost'|'failed',
               'shifted_by': [dx, dy, dz], 'error'?: str}]"""
    meta = doc.metadata()
    conns = meta.get("bolted_connections", {})
    results = []

    for conn_id in sorted(list(conns.keys())):
        curr_meta = doc.metadata().get("bolted_connections", {})
        if conn_id not in curr_meta:
            continue
        conn_meta = curr_meta[conn_id]

        anchor = conn_meta.get("anchor")
        if not anchor and conn_meta.get("instances"):
            anchor = conn_meta["instances"][0].get("anchor")

        if not anchor:
            results.append({
                "id": conn_id,
                "status": "ok",
                "shifted_by": [0.0, 0.0, 0.0],
            })
            continue

        st, new_pos, new_dir = _resolve_anchor(ws, doc, anchor)
        if st != "ok":
            results.append({
                "id": conn_id,
                "status": "anchor_lost",
                "shifted_by": [0.0, 0.0, 0.0],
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

        if not has_moved and not pattern_changed and not displaced:
            results.append({
                "id": conn_id,
                "status": "ok",
                "shifted_by": [0.0, 0.0, 0.0],
            })
            continue

        # a point placement whatever the old one was: `occurrence` and `face` of a hole placement do not belong to it
        # `start` (0 or less) lies before a plate that was lifted off the others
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

        if not repair:
            results.append({
                "id": conn_id,
                "status": "moved",
                "shifted_by": shifted_by,
                **({"displaced": displaced} if displaced else {}),
            })
            continue

        try:
            new_conn = _edit_bolted_connection(ws, doc.name, conn_id, {"placement": new_placement, "pattern": new_pattern}, keep_parts=True)
            notes = [w for w in new_conn["warnings"] if isinstance(w, str)]
            results.append({
                "id": conn_id,
                "status": "moved_repaired",
                "shifted_by": shifted_by,
                **({"warnings": notes} if notes else {}),
            })
        except Exception as e:
            results.append({
                "id": conn_id,
                "status": "failed",
                "shifted_by": shifted_by,
                "error": str(e),
            })

    return results


__all__ = [
    "preview_bolted_connection",
    "bolted_connection",
    "list_bolted_connections",
    "delete_bolted_connection",
    "edit_bolted_connection",
    "check_and_update_bolted_connections",
]
