"""Small vector helpers. SolidCraft transforms are 4x4, row-vector convention:
world = [x, y, z, 1] · M, translation in the last row."""

import re
import math
import warnings

IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def add(a, b):
    return [a[i] + b[i] for i in range(3)]


def scale(a, s):
    return [x * s for x in a]


def dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def norm(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = norm(a)
    return [x / n for x in a] if n else a


def apply_point(m, p):
    return [sum(p[j] * m[j][i] for j in range(3)) + m[3][i] for i in range(3)]


def apply_dir(m, d):
    return [sum(d[j] * m[j][i] for j in range(3)) for i in range(3)]


def blend_parts(name: str) -> list[str] | None:
    """The faces a blend face (fillet or chamfer) joins, from its name, or None when it is no blend face.
    SolidCraft up to 0.30 wrote "F4:blend:F1:+x|F1:+z", since 0.40 it is "F4:blend(F1:+x|F1:+z)"
    (optionally wrapped as "F4:inner(F3:blend(...))" or suffixed with copy markers like "@F5.1")."""
    s = name or ""
    idx = s.find(":blend(")
    if idx != -1:
        start = idx + len(":blend(")
        depth = 1
        parts = []
        cur_start = start
        for i in range(start, len(s)):
            ch = s[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    parts.append(s[cur_start:i])
                    return parts
            elif ch == "|" and depth == 1:
                parts.append(s[cur_start:i])
                cur_start = i + 1
    m = re.search(r":blend:([^@]*)", s)
    return m.group(1).split("|") if m else None


def _feature_id_from_name(name: str) -> int | None:
    """Extract the numeric feature ID from a SolidCraft face name like 'F4:face:18' or None."""
    parts = (name or "").split(":")
    if parts[0].startswith("F") and parts[0][1:].isdigit():
        return int(parts[0][1:])
    return None


def _is_pattern_or_mirror(feat_info: dict) -> bool:
    """Whether a timeline entry is a pattern or mirror feature that can replicate earlier features."""
    ftype = feat_info.get("type") or ""
    return ftype == "MirrorFeature" or ftype.endswith("PatternFeature")


def _pattern_blend_sources(feat_id: int, timeline_map: dict, session=None) -> list[tuple[int, dict]]:
    """Transitive FilletFeature / ChamferFeature sources replicated by a pattern or mirror feature.
    Lazily inspects pattern/mirror feature definitions when not yet populated in timeline_map."""
    by_name = None
    blend_sources = []
    visited = set()
    stack = [feat_id]
    while stack:
        cid = stack.pop()
        if cid in visited:
            continue
        visited.add(cid)
        info = timeline_map.get(cid)
        if not isinstance(info, dict) or not _is_pattern_or_mirror(info):
            continue
        defn = info.get("definition")
        if not defn and session is not None:
            try:
                insp = session.cmd("timeline.inspect", {"feature": cid})
                if isinstance(insp, dict) and insp.get("definition"):
                    defn = insp["definition"]
                    info["definition"] = defn
            except Exception:
                pass
        for ref in (defn or {}).get("features") or []:
            src_id = None
            if isinstance(ref, int) and ref in timeline_map:
                src_id = ref
            elif isinstance(ref, str):
                if ref.isdigit() and int(ref) in timeline_map:
                    src_id = int(ref)
                else:
                    if by_name is None:
                        by_name = {f.get("name"): fid for fid, f in timeline_map.items()
                                   if isinstance(f, dict) and f.get("name")}
                    src_id = by_name.get(ref)
            if src_id is None:
                continue
            sinfo = timeline_map.get(src_id)
            if not isinstance(sinfo, dict):
                continue
            if _is_pattern_or_mirror(sinfo):
                stack.append(src_id)
            elif sinfo.get("type") == "FilletFeature":  # chamfers make planar faces, never a cylinder
                blend_sources.append((src_id, sinfo))
    return blend_sources


def _is_copied_blend_group(grp: list[dict], feat_id: int | None, groups: list[list[dict]],
                           timeline_map: dict, session=None) -> bool:
    """True when a cylindrical face group is a patterned or mirrored copy of a FilletFeature / ChamferFeature
    whose persistent ':blend(...)' name was lost by SolidCraft (falling back to 'F<pattern_id>:face:<n>').
    Requires an open cylindrical arc (edge fillets never close to 360°) and a matching radius of a replicated
    FilletFeature, known from its original faces or its definition (#229)."""
    if feat_id is None:
        return False
    feat_info = timeline_map.get(feat_id, {})
    if not _is_pattern_or_mirror(feat_info):
        return False
    if any(":bore:" in f.get("name", "") or ":cut:" in f.get("name", "")
           or "hole" in f.get("name", "").lower() for f in grp):
        return False
    if not cylinder_group_is_open(grp):
        return False
    blend_sources = _pattern_blend_sources(feat_id, timeline_map, session=session)
    if not blend_sources:
        return False

    blend_ids = {sid for sid, _ in blend_sources}
    fillet_radii = []
    seen_sids = set()
    for og in groups:
        for f in og:
            og_fid = _feature_id_from_name(f.get("name", ""))
            if og_fid in blend_ids:
                seen_sids.add(og_fid)
                fillet_radii.append(og[0]["cylinder"]["radius"])
                break
    for sid, sinfo in blend_sources:
        if sid in seen_sids:
            continue
        defn = sinfo.get("definition")
        if not defn and session is not None:
            try:
                insp = session.cmd("timeline.inspect", {"feature": sid})
                if isinstance(insp, dict) and insp.get("definition"):
                    defn = insp["definition"]
                    sinfo["definition"] = defn
            except Exception:
                pass
        rad_expr = (defn or {}).get("radius")
        if rad_expr is not None:
            rv = eval_length(session, rad_expr, default=0.0)
            if rv > 0.0:
                fillet_radii.append(rv)

    r = grp[0]["cylinder"]["radius"]
    # no known fillet radius: do not guess, the group stays what the other rules make of it
    return any(abs(r - fr) < 0.05 for fr in fillet_radii)


def mat_mul(parent, child):
    """Combined transform (local -> child -> parent) in SolidCraft's 4x4 layout."""
    return [[sum(parent[k][r] * child[c][k] for k in range(4)) for r in range(4)] for c in range(4)]


def invert_rigid(m):
    """Inverse of a rotation + translation (row-vector convention)."""
    r = [[m[j][i] for j in range(3)] for i in range(3)]  # transpose of the rotation
    t = m[3][:3]
    ti = [-sum(t[j] * r[j][i] for j in range(3)) for i in range(3)]
    return [r[0] + [0.0], r[1] + [0.0], r[2] + [0.0], ti + [1.0]]


def same_mat(a, b, tol=1e-6):
    return all(abs(a[c][r] - b[c][r]) < tol for c in range(4) for r in range(4))


def known_fields(value: dict, fields, what: str) -> None:
    """Refuse a dict with a field nobody reads: a misspelt one would be ignored without a word (#390, #396)."""
    unknown = [k for k in value if k not in fields]
    if unknown:
        raise ValueError(f"unknown field {', '.join(map(repr, unknown))} in {what}; valid: {', '.join(fields)}")


def move_params(m):
    """occurrence.move parameters that set an occurrence's local transform to `m`."""
    t = m[3][:3]
    cos_a = max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1.0) / 2.0))
    angle = math.acos(cos_a)
    out = {"translate": t, "space": "local", "base_transform": IDENTITY}
    if abs(angle) < 1e-12:
        return out
    if abs(math.pi - angle) < 1e-6:
        k = [math.sqrt(max(0.0, (m[i][i] + 1.0) / 2.0)) for i in range(3)]
        i = max(range(3), key=lambda i: k[i])
        for j in range(3):
            if j != i and m[i][j] + m[j][i] < 0:
                k[j] = -k[j]
        axis = k
    else:
        axis = [m[1][2] - m[2][1], m[2][0] - m[0][2], m[0][1] - m[1][0]]
    return dict(out, axis=axis, angle=angle)


def dist_to_line(p, origin, axis):
    a = unit(axis)
    d = sub(p, origin)
    return norm(sub(d, scale(a, dot(d, a))))


def parallel(a, b, tol=1e-6):
    return norm(cross(unit(a), unit(b))) < tol


def eval_length(session, val, default=0.0):
    """Evaluate an expression or parameter into a float length in mm."""
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        val_str = val.strip()
        if session:
            try:
                res = session.cmd("expr.evaluate", {"expression": val_str})
                if isinstance(res, dict) and res.get("ok") and "value" in res:
                    return float(res["value"])
            except Exception:
                pass
        try:
            return float(val_str[:-2].strip() if val_str.endswith("mm") else val_str)
        except ValueError:
            pass
    return default


_eval_length = eval_length


def group_cylindrical_faces(cyl_faces: list[dict]) -> list[list[dict]]:
    """Group cylindrical faces sharing an axis line and radius into logical cylinder groups."""
    groups = []
    used = set()
    for i, f1 in enumerate(cyl_faces):
        if i in used:
            continue
        c1 = f1["cylinder"]
        grp = [f1]
        used.add(i)
        for j, f2 in enumerate(cyl_faces):
            if j in used:
                continue
            c2 = f2["cylinder"]
            if (parallel(c1["axis"], c2["axis"], tol=1e-3)
                    and dist_to_line(c1["origin"], c2["origin"], c2["axis"]) < 0.05
                    and abs(c1["radius"] - c2["radius"]) < 0.05):
                grp.append(f2)
                used.add(j)
        groups.append(grp)
    return groups


def cylinder_group_length(grp: list[dict]) -> float:
    """Axial length of a group of coaxial cylinder faces from their area. truck splits a cylinder into two
    half faces, solidcore keeps it whole: a lone face counts as a half only if its centroid lies off the axis
    (2r/pi for a half cylinder, on the axis for a full one)."""
    c = grp[0]["cylinder"]
    r = c["radius"]
    area = sum(f["area"] for f in grp)
    lone_half = len(grp) == 1 and dist_to_line(grp[0]["centroid"], c["origin"], unit(c["axis"])) > 0.3 * r
    return area / (math.pi * r) if lone_half else area / (2.0 * math.pi * r)


def cylinder_group_closed_side(grp: list[dict]) -> list[float] | None:
    """Unit vector from the axis towards the area-weighted centroid of an open round (the side its wall is on,
    the material side of a slot end), or None for a closed cylinder or without centroids."""
    if not cylinder_group_is_open(grp):
        return None
    c = grp[0]["cylinder"]
    axis = unit(c["axis"])
    area = sum(f["area"] for f in grp)
    cen = [sum(f["area"] * f["centroid"][i] for f in grp) / area for i in range(3)]
    v = sub(cen, c["origin"])
    radial = sub(v, scale(axis, dot(v, axis)))
    return unit(radial)


def cylinder_group_arcs(grp: list[dict]) -> list[tuple[list[float], float]] | None:
    """Per face of an open round: its middle direction (from the axis) and half its opening angle in radians; None when the faces
    close the circle. Face by face, as a round can be left in separate pieces: their common centroid says nothing (#397).
    The centroid of an arc of half angle a lies r * sin(a) / a off the axis."""
    arcs = []
    for f in grp:
        side = cylinder_group_closed_side([f])
        if side is None:
            return None
        c = f["cylinder"]
        ratio = dist_to_line(f["centroid"], c["origin"], unit(c["axis"])) / c["radius"]
        lo, hi = 1e-6, math.pi
        for _ in range(50):
            mid = (lo + hi) / 2.0
            if math.sin(mid) / mid > ratio:
                lo = mid
            else:
                hi = mid
        arcs.append((side, (lo + hi) / 2.0))
    # closed only where the arcs together go round: pieces above each other (a fork, a groove) cover the same angles
    axis, u = unit(grp[0]["cylinder"]["axis"]), arcs[0][0]
    w = cross(axis, u)
    spans = []
    for side, half in arcs:
        mid = math.atan2(dot(side, w), dot(side, u))
        spans += [(mid + 2 * math.pi * k - half, mid + 2 * math.pi * k + half) for k in (-1, 0, 1, 2)]
    reach = 0.0
    for start, end in sorted(spans):
        if start <= reach + 2e-2:
            reach = max(reach, end)
    return None if reach >= 2 * math.pi - 2e-2 else arcs


def arcs_face(arcs: list[tuple[list[float], float]] | None, point: list[float], origin: list[float], axis: list[float]) -> bool:
    """Whether the point of the circle nearest to `point` lies on one of the arcs. Where it does not (a hole behind a rounded
    outer corner), the arc's ends are nearest, and those belong to the neighbouring faces, measured on their own (#397)."""
    if arcs is None:
        return True
    rel = sub(point, origin)
    radial = sub(rel, scale(axis, dot(rel, axis)))
    if norm(radial) < 1e-9:
        return True
    u = unit(radial)
    return any(math.acos(max(-1.0, min(1.0, dot(u, side)))) <= half + 1e-2 for side, half in arcs)


def is_bend_face(name: str) -> bool:
    """A cylinder of a sheet metal bend (`F3:bend.inner:...`, `F3:bend.outer:...`): neither hole nor slot end (#391)."""
    return ":bend." in name


def has_floor(faces: list[dict], feat_id: int | None, center: list[float], axis: list[float], radius: float,
              length: float) -> bool:
    """Whether a face lies inside the hole, its floor. A hole drawn in the profile of a plate shares the feature with the
    plate's top and bottom, which lie around it: those are no floor, the hole goes through (#391). The floor may belong
    to another feature (a screw boss set on a plate), then it must lie at the hole's end; the hole's own feature may
    leave it further away (a drill cone, a bore shortened by a cross hole)."""
    for f in faces:
        pt = f.get("point")  # on the face; the centroid of a plate around a central hole lies in the hole
        if f.get("cylinder") or not pt or dist_to_line(pt, center, axis) >= radius - 1e-3:
            continue
        own = feat_id is not None and f["name"].startswith(f"F{feat_id}:")
        if own or abs(dot(sub(pt, center), axis)) <= length / 2.0 + 0.05:
            return True
    return False


def cylinder_group_is_open(grp: list[dict], tol: float = 0.3) -> bool:
    """True if a group of coaxial cylinder faces does not go all the way round (the rounded end of a slot, a
    notch in an edge, a corner radius of a cut-out). A closed cylinder, however its faces are split, has its
    area-weighted centroid on the axis; a half round lies 2r/pi (0.64 r) off it, a quarter 0.9 r. Anything that
    lies more than tol * r off (open by more than about 60 degrees) counts as open. Without centroids: False."""
    c = grp[0]["cylinder"]
    r = c["radius"]
    area = sum(f.get("area", 0.0) for f in grp)
    if area <= 0 or r <= 0 or any(not f.get("centroid") for f in grp):
        return False
    cen = [sum(f["area"] * f["centroid"][i] for f in grp) / area for i in range(3)]
    return dist_to_line(cen, c["origin"], unit(c["axis"])) > tol * r


_CLASSIFY_POINTS_BATCH = 256


def _needs_probe_fallback(err: Exception) -> bool:
    """Whether an inspect.classify_points error should fall back to probe cuts:
    SolidCraft < 0.47 does not know the command, and mesh bodies are refused with
    'point classification requires an exact body; mesh bodies are not supported'."""
    msg = str(err).lower()
    return (
        "unknown command" in msg
        or "mesh bodies are not supported" in msg
        or "point classification requires an exact body" in msg
    )


def _extract_classify_results(res, expected: int) -> list | None:
    """Validate the results list of inspect.classify_points; warn if missing or truncated."""
    results = res.get("results") if isinstance(res, dict) else None
    if not isinstance(results, list):
        warnings.warn(
            "classify_hole_groups: classify_points returned no results list; falling back to geometric heuristics",
            UserWarning, stacklevel=4,
        )
        return None
    if len(results) < expected:
        warnings.warn(
            f"classify_hole_groups: classify_points returned {len(results)} result(s) for {expected} point(s); "
            "falling back to geometric heuristics for remaining group(s)",
            UserWarning, stacklevel=4,
        )
    return results


def _normal_decides_hole(sv, rad_u, grp_names: set[str] | None = None) -> bool | None:
    """Decide hole (True) vs external boss (False) from a classify_points surface result, or None."""
    if not isinstance(sv, dict) or sv.get("class") != "on" or not sv.get("normal"):
        return None
    if grp_names and sv.get("face") and sv["face"] not in grp_names:
        return None
    d = dot(sv["normal"], rad_u)
    if d < -1e-4:
        return True
    if d > 1e-4:
        return False
    return None


def _classify_groups_points(session, body_name: str, candidates: list[tuple],
                            is_hole: list[bool], handled: set[int], problems: list[str]) -> bool:
    """Classify ambiguous cylinder groups via batched read-only inspect.classify_points calls.
    Queries each group's surface point (outward normal towards axis = hole), retrying with the
    face name or an outside offset point only when a surface point is inconclusive.
    `problems` gets the reason when the command fails and the geometry has to decide.
    Returns True if the caller should fall back to probe cuts (unknown command or mesh body)."""
    retry_offset = []
    for start in range(0, len(candidates), _CLASSIFY_POINTS_BATCH):
        batch = candidates[start:start + _CLASSIFY_POINTS_BATCH]
        try:
            res = session.cmd("inspect.classify_points", {
                "body": body_name,
                "points": [pt_surf for _, _, _, pt_surf, _ in batch],
            })
        except Exception as e:
            if _needs_probe_fallback(e):
                return True
            # Surface points land "on" the boundary, where SolidCraft resolves the face's
            # persistent name and fails with "the boundary face has no persistent name" if
            # that face has none. Offset points lie inside/outside the material instead, so
            # they do not resolve a boundary face name.
            if "boundary face has no persistent name" in str(e).lower():
                retry_offset.extend(batch)
                continue
            warnings.warn(f"classify_hole_groups: classify_points failed ({e}); falling back to geometric heuristics",
                          UserWarning, stacklevel=3)
            problems.append(str(e).strip().split("\n")[0][:200])
            return False

        results = _extract_classify_results(res, len(batch))
        if results is None:
            continue

        for item, sv in zip(batch, results):
            idx, grp, r, pt_surf, rad_u = item
            grp_names = {f["name"] for f in grp if f.get("name")}
            decided = _normal_decides_hole(sv, rad_u, grp_names)
            if decided is not None:
                is_hole[idx] = decided
                handled.add(idx)
                continue
            # On a shared edge/vertex, ask explicitly for this cylinder face's normal
            fname = grp[0].get("name")
            if isinstance(sv, dict) and sv.get("class") == "on" and fname:
                try:
                    r_face = session.cmd("inspect.classify_points", {
                        "body": body_name,
                        "points": [pt_surf],
                        "face": fname,
                    })
                except Exception as e:
                    if _needs_probe_fallback(e):
                        return True
                else:
                    f_list = r_face.get("results") if isinstance(r_face, dict) else None
                    f_sv = f_list[0] if isinstance(f_list, list) and f_list else None
                    decided = _normal_decides_hole(f_sv, rad_u, grp_names)
                    if decided is not None:
                        is_hole[idx] = decided
                        handled.add(idx)
                        continue
            retry_offset.append(item)

    for start in range(0, len(retry_offset), _CLASSIFY_POINTS_BATCH):
        batch = retry_offset[start:start + _CLASSIFY_POINTS_BATCH]
        pts_out = [add(pt_surf, scale(rad_u, min(0.1, 0.05 * r))) for _, _, r, pt_surf, rad_u in batch]
        try:
            res = session.cmd("inspect.classify_points", {"body": body_name, "points": pts_out})
        except Exception as e:
            if _needs_probe_fallback(e):
                return True
            warnings.warn(f"classify_hole_groups: classify_points failed ({e}); falling back to geometric heuristics",
                          UserWarning, stacklevel=3)
            problems.append(str(e).strip().split("\n")[0][:200])
            return False
        results = _extract_classify_results(res, len(batch))
        if results is None:
            continue
        for (idx, _, _, _, _), rv in zip(batch, results):
            if isinstance(rv, dict):
                cls = rv.get("class")
                if cls == "inside":
                    is_hole[idx] = True
                    handled.add(idx)
                elif cls == "outside":
                    is_hole[idx] = False
                    handled.add(idx)
    return False


def _classify_groups_probe_cuts(session, body_name: str, candidates: list[tuple],
                                is_hole: list[bool], handled: set[int]) -> None:
    """Fallback for SolidCraft < 0.47 and mesh bodies: cut tiny probe spheres just outside each
    cylinder radius under a checkpoint, count faces, and restore."""
    cp = None
    try:
        probe_cmds = []
        probe_indices = []
        for idx, _, r, pt_surf, rad_u in candidates:
            if idx in handled:
                continue
            # Probe point just outside the cylinder radius (material side check).
            # If there is material outside the cylinder (cut changes body), it is an internal hole.
            # If there is no material outside (air, cut changes nothing), it is an external boss/pin.
            delta = min(0.1, 0.05 * r)
            probe_pt = add(pt_surf, scale(rad_u, delta))
            probe_r = min(0.04, 0.4 * delta)
            bname = f"_probe_cut_{idx}"
            probe_cmds.append({
                "command": "solid.sphere",
                "params": {"center": probe_pt, "radius": probe_r, "operation": "cut",
                           "name": bname}
            })
            probe_indices.append(idx)

        if probe_cmds:
            cp = session.cmd("edit.checkpoint", {})
            try:
                # One probe at a time: a cut that misses the body fails, which means air
                # outside the cylinder (boss), and must not hide the other probes' results.
                # A cut into material leaves a spherical dent, so the body gets a face; a cut into air
                # leaves the faces as they were. `changed_bodies` is no guide: SolidCraft 0.40 (solidcore)
                # names the body there even when the cut hits only air.
                def face_count():
                    return len(session.cmd("model.faces", {"body": body_name}).get("faces") or [])
                n_faces = face_count()
                for idx, cmd in zip(probe_indices, probe_cmds):
                    try:
                        session.cmd(cmd["command"], cmd["params"])
                    except Exception as e:
                        if "no body to cut" not in str(e):
                            raise
                        is_hole[idx] = False
                        handled.add(idx)
                    else:
                        n_after = face_count()
                        is_hole[idx] = n_after > n_faces
                        n_faces = n_after
                        handled.add(idx)
            finally:
                if cp and isinstance(cp, dict) and "checkpoint" in cp:
                    session.cmd("edit.restore_checkpoint", {"checkpoint": cp["checkpoint"]})
    except Exception as e:
        warnings.warn(f"classify_hole_groups: probe failed ({e}); falling back to geometric heuristics",
                      UserWarning, stacklevel=3)


def classify_hole_groups(session, body_name: str, groups: list[list[dict]],
                         timeline_map: dict, threads: list[dict] = None,
                         bbox: dict = None, probe: bool = True, keep_open: bool = False,
                         problems: list[str] | None = None) -> list[bool]:
    """Determine for each cylindrical face group whether it is an internal hole (material outside,
    surface normal pointing to axis) versus an external boss / pin / standoff wall (material inside,
    surface normal pointing away from axis). An open round (slot end, edge notch) is no hole unless keep_open:
    then it is classified like any other group, so the design check can still measure its wall (#130).
    `problems` collects why SolidCraft could not say on which side the material is; the result is then a guess (#417)."""
    is_hole = [False] * len(groups)
    ambiguous = []

    for idx, grp in enumerate(groups):
        feat_id = None
        for f in grp:
            feat_id = _feature_id_from_name(f.get("name", ""))
            if feat_id is not None:
                break
        feat_info = timeline_map.get(feat_id, {})

        # Ignore edge fillets, chamfers, blend faces, sheet metal bends, and pattern/mirror copies of blends
        # whose ':blend(...)' name was dropped by SolidCraft (#229)
        if (feat_info.get("type") in ("FilletFeature", "ChamferFeature")
                or any(blend_parts(f["name"]) is not None or is_bend_face(f["name"]) for f in grp)
                or _is_copied_blend_group(grp, feat_id, groups, timeline_map, session=session)):
            is_hole[idx] = False
            continue

        # Features with explicit hole semantics
        op = feat_info.get("definition", {}).get("operation") or feat_info.get("operation")
        if feat_info.get("type") == "HoleFeature":
            is_hole[idx] = True
            continue
        # A round that does not close (slot end, edge notch) is a wall of a cut-out, not a hole (#130); a hole
        # feature that breaks out over an edge stays a hole above, the edge-distance rule should catch it
        if not keep_open and cylinder_group_is_open(grp):
            is_hole[idx] = False
            continue
        if any(":bore:" in f["name"] or ":cut:" in f["name"] for f in grp):
            is_hole[idx] = True
            continue
        if any("hole" in f.get("name", "").lower() for f in grp):
            is_hole[idx] = True
            continue

        p0 = grp[0]["cylinder"]["origin"]
        axis = unit(grp[0]["cylinder"]["axis"])
        if threads and any(th.get("internal") for th in threads if dist_to_line(th["axis_point"], p0, axis) < 0.05):
            is_hole[idx] = True
            continue

        # Check if face normal is directly provided by SolidCraft (normal pointing to axis = hole)
        face_normal = grp[0].get("normal") or grp[0].get("plane_normal")
        if face_normal:
            pt_surf = grp[0].get("point") or grp[0].get("centroid")
            if pt_surf:
                t = dot(sub(pt_surf, p0), axis)
                p_axis = add(p0, scale(axis, t))
                rad_vec = sub(pt_surf, p_axis)
                if dot(face_normal, rad_vec) < -1e-4:
                    is_hole[idx] = True
                    continue
                elif dot(face_normal, rad_vec) > 1e-4:
                    is_hole[idx] = False
                    continue

        # a cut leaves holes and pins alike (a ring cut around a pin): the side of the material decides (#397)
        ambiguous.append((idx, feat_info, op))

    handled = set()
    # Read-only inspect.classify_points (SolidCraft 0.47+) with fallback to probe cuts
    # for older SolidCraft versions ("unknown command") and mesh bodies.
    if probe and ambiguous and session and body_name:
        candidates = []
        for idx, feat_info, op in ambiguous:
            grp = groups[idx]
            c = grp[0]["cylinder"]
            r = c["radius"]
            axis = unit(c["axis"])
            p0 = c["origin"]
            pt_surf = grp[0].get("point")
            if not pt_surf:
                continue
            t = dot(sub(pt_surf, p0), axis)
            p_axis = add(p0, scale(axis, t))
            rad_vec = sub(pt_surf, p_axis)
            d_rad = norm(rad_vec)
            if d_rad < 1e-4:
                continue
            rad_u = scale(rad_vec, 1.0 / d_rad)
            candidates.append((idx, grp, r, pt_surf, rad_u))

        if candidates and _classify_groups_points(session, body_name, candidates, is_hole, handled,
                                                  problems if problems is not None else []):
            _classify_groups_probe_cuts(session, body_name, candidates, is_hole, handled)

    # Fallback for any group not handled by probe
    for idx, feat_info, op in ambiguous:
        if idx not in handled:
            grp = groups[idx]
            c = grp[0]["cylinder"]
            r = c["radius"]
            axis = unit(c["axis"])
            p0 = c["origin"]

            larger_coaxial = False
            smaller_coaxial = False
            for other_idx, other_grp in enumerate(groups):
                if other_idx == idx:
                    continue
                other_c = other_grp[0]["cylinder"]
                if (parallel(axis, other_c["axis"], tol=1e-3)
                        and dist_to_line(p0, other_c["origin"], other_c["axis"]) < 0.05):
                    if other_c["radius"] > r + 1e-3:
                        larger_coaxial = True
                    elif other_c["radius"] < r - 1e-3:
                        smaller_coaxial = True

            if op == "cut":
                is_hole[idx] = True
            elif larger_coaxial:
                # Inside another cylinder on the same axis (e.g. standoff bore inside standoff boss)
                is_hole[idx] = True
            elif smaller_coaxial:
                # Outside another cylinder on the same axis (e.g. standoff boss outside standoff bore)
                is_hole[idx] = False
            elif op in ("join", "new_body", "new"):
                # Attached pin / boss without inner bore
                is_hole[idx] = False
            elif bbox:
                min_b, max_b = bbox["min"], bbox["max"]
                if (min_b[0] + r < p0[0] < max_b[0] - r and min_b[1] + r < p0[1] < max_b[1] - r):
                    is_hole[idx] = True

    return is_hole


def edge_touches(edge_name: str, face_name: str) -> bool:
    """Whether an edge named "<face A>|<face B>" borders face_name. Face names can themselves contain "|"
    (a chamfer or fillet between two faces: "F2:blend:F1:+x|F1:+z"), so splitting the edge name at "|"
    is not enough."""
    return (edge_name == face_name or edge_name.startswith(face_name + "|") or edge_name.endswith("|" + face_name)
            or face_name in edge_name.split("|"))


def _classes(session, body_name: str, points: list[list[float]]) -> list[str]:
    out = []
    for i in range(0, len(points), 256):  # the most one call takes
        res = session.cmd("inspect.classify_points", {"body": body_name, "points": points[i:i + 256]})
        out += [r["class"] for r in res["results"]]
    if len(out) != len(points):
        raise ValueError("inspect.classify_points: answers are missing")
    return out


def _nearest_between_axes(a: dict, b: dict) -> tuple[float, list[float]] | None:
    """Where the axes of two holes that are not parallel come closest, within both lengths: (place along a's axis from its centre,
    direction from a to b). None when they are parallel, meet, or come closest beyond an end."""
    d = dot(a["axis"], b["axis"])
    den = 1 - d * d
    if den < 1e-6:
        return None
    ab = sub(b["center"], a["center"])
    s = (dot(ab, a["axis"]) - d * dot(ab, b["axis"])) / den
    t = (d * dot(ab, a["axis"]) - dot(ab, b["axis"])) / den
    way = sub(add(ab, scale(b["axis"], t)), scale(a["axis"], s))
    if abs(s) > a["length"] / 2 or abs(t) > b["length"] / 2 or norm(way) < 1e-6:
        return None
    return s, unit(way)


def thin_radial_walls(session, body_name: str, holes: list[dict], limits: list[float]) -> list[tuple[float, list[float]] | None]:
    """For each hole the thinnest wall under its limit around it, whatever is behind (slanted or curved face, slot end, crossing
    hole), as (thickness, point on the hole's surface), or None (#407). SolidCraft says for points straight outwards from the axis
    whether material is there: at a quarter, half and three quarters of the length, at most 1 mm apart around it (up to Ø 76; a
    multiple of four, so that walls along the axes are met exactly), and towards the holes at another angle where they come closest.
    A place where the thickness runs out steeply (more than 0.5 mm per mm) is the sharp rim of an opening, not a wall.
    Reads only. All holes share the calls: a plugin run has a budget of them."""
    skin = 0.01
    rays = []  # (hole, start on the axis, direction)
    for j, h in enumerate(holes):
        if limits[j] <= 2 * skin:
            continue
        axis, n = h["axis"], max(24, min(240, 4 * math.ceil(math.pi * h["radius"] / 2)))
        u = unit(cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]))
        v = cross(axis, u)
        for o in holes:
            near = _nearest_between_axes(h, o) if o is not h else None
            if near:
                rays.append((j, add(h["center"], scale(axis, near[0])), near[1]))
        for k in (-0.25, 0.0, 0.25):
            c = add(h["center"], scale(axis, k * h["length"]))
            for i in range(n):
                a = 2 * math.pi * i / n
                rays.append((j, c, add(scale(u, math.cos(a)), scale(v, math.sin(a)))))

    def at(ray, depth: float) -> list[float]:
        return add(ray[1], scale(ray[2], holes[ray[0]]["radius"] + depth))

    def ask(points):
        return _classes(session, body_name, points)
    # half way too: behind a thin wall may be a gap that ends before the limit
    full, half = (ask([at(ray, part * (limits[ray[0]] - 1e-3)) for ray in rays]) for part in (1.0, 0.5))
    reach = [(ray, 0.5 if b == "outside" else 1.0) for ray, a, b in zip(rays, full, half) if "outside" in (a, b)]
    reach = [x for x, c in zip(reach, ask([at(x[0], skin) for x in reach])) if c == "inside"]
    rays = [ray for ray, _ in reach]
    lo, hi = [skin] * len(rays), [part * limits[ray[0]] for ray, part in reach]

    def halve(which: list[int]) -> None:
        mid = {i: (lo[i] + hi[i]) / 2 for i in which}
        for i, c in zip(which, ask([at(rays[i], mid[i]) for i in which])):
            if c == "inside":
                lo[i] = mid[i]
            else:
                hi[i] = mid[i]
    for _ in range(7):
        halve(list(range(len(rays))))
    # half the thickness further along and around the hole, three quarters of it must still be there
    beside = []
    for i, ray in enumerate(rays):
        j, c, way = ray
        axis, r, step = holes[j]["axis"], holes[j]["radius"], hi[i] / 2
        a = min(step / r, math.pi / 4)
        across = cross(axis, way)
        for moved in ((j, add(c, scale(axis, step)), way), (j, add(c, scale(axis, -step)), way),
                      (j, c, add(scale(way, math.cos(a)), scale(across, math.sin(a)))),
                      (j, c, add(scale(way, math.cos(a)), scale(across, -math.sin(a))))):
            beside.append(at(moved, 0.75 * hi[i]))
    there = ask(beside)
    best = {}
    for i, ray in enumerate(rays):
        # the first of equals (to 0.01 mm), the same in the plugin
        if all(c != "outside" for c in there[4 * i:4 * i + 4]) and (ray[0] not in best or hi[i] < hi[best[ray[0]]] - 0.011):
            best[ray[0]] = i
    for _ in range(5):
        halve(list(best.values()))
    return [(hi[best[j]], at(rays[best[j]], 0.0)) if j in best else None for j in range(len(holes))]
