"""Semantic queries for parts and assemblies: find faces, edges, and holes matching filters.
Avoids expensive body_topology calls by leveraging model.faces and model.edges directly."""

import json
import math
from pathlib import Path
import re

from . import geometry as g, sketch_rule
from .documents import PART
from .links import _links, _placed
from .solidcraft import Session


class QueryList(list):
    """A list of query results supporting dict-like access for compatibility."""

    def __init__(self, items, what, limit=None):
        super().__init__(items if limit is None else items[:limit])
        self.what = what
        self.total = len(items)  # matches before `limit` cut them
        self.hints = []  # filter values nothing in the document has

    def get(self, key, default=None):
        if key in ("items", self.what):
            return list(self)
        if key == "count":
            return len(self)
        return default

    def __getitem__(self, key):
        if isinstance(key, str):
            if key in ("items", self.what):
                return list(self)
            if key == "count":
                return len(self)
            raise KeyError(key)
        return super().__getitem__(key)


_eval_length = g.eval_length


def _match_num(val, rule):
    if val is None:
        return False
    if isinstance(rule, (int, float)):
        return abs(val - rule) < 1e-3
    if isinstance(rule, (list, tuple)):
        if len(rule) == 2 and isinstance(rule[0], str):
            op, target = rule[0], float(rule[1])
            if op == ">":
                return val > target - 1e-4
            if op == ">=":
                return val >= target - 1e-4
            if op == "<":
                return val < target + 1e-4
            if op == "<=":
                return val <= target + 1e-4
            if op in ("==", "="):
                return abs(val - target) < 1e-3
        elif len(rule) == 2 and isinstance(rule[0], (int, float)) and isinstance(rule[1], (int, float)):
            lo, hi = sorted([float(rule[0]), float(rule[1])])
            return (lo - 1e-4) <= val <= (hi + 1e-4)
    return False


def _parse_normal(n):
    if isinstance(n, str):
        s = n.strip().upper()
        dirs = {
            "+Z": [0.0, 0.0, 1.0], "Z": [0.0, 0.0, 1.0], "-Z": [0.0, 0.0, -1.0],
            "+Y": [0.0, 1.0, 0.0], "Y": [0.0, 1.0, 0.0], "-Y": [0.0, -1.0, 0.0],
            "+X": [1.0, 0.0, 0.0], "X": [1.0, 0.0, 0.0], "-X": [-1.0, 0.0, 0.0],
        }
        if s in dirs:
            return dirs[s]
    if isinstance(n, (list, tuple)) and len(n) == 3:
        return g.unit([float(x) for x in n])
    return None


def _match_normal(n1, n2, tol=1e-3):
    if not n1 or not n2:
        return False
    return g.dot(g.unit(n1), g.unit(n2)) > 1.0 - tol


def _match_near(pt, near_pt, within=1.0):
    if not pt or not near_pt:
        return False
    return g.norm(g.sub(pt, near_pt)) <= (within + 1e-4)


def _name_features(name) -> set[int]:
    """Ids of the features a face or edge name belongs to: `F2:side`, both faces of an edge `F1:+z|F2:side`, and the pattern
    F3 of a copy `F2:side@F3.1`. The faces a blend was made from, `F4:blend(F1:+x|F2:side)`, are not its features."""
    while name != (name := re.sub(r"\([^()]*\)", "", name)):
        pass
    return {int(i) for i in re.findall(r"(?:^|\||@)F(\d+)[:.]", name)}


def _feature_id(query, tl_by_name) -> int | None:
    """The feature id a filter names (2, "2", "F2" or a feature's name), None when it is neither. A name comes before a
    string that looks like an id; the id need not exist."""
    if isinstance(query, int):
        return query
    s = query.strip()
    if s.lower() in tl_by_name:
        return tl_by_name[s.lower()]
    m = re.fullmatch(r"[Ff]?(\d+)", s)
    return int(m.group(1)) if m else None


def _match_feature(name, feat_query, tl_by_name, feature=None):
    """Whether the face or edge `name` belongs to the feature asked for. Only a text that is no feature is looked for in the
    names (`side`, and `feature`, the name of a hole's feature): an id 2 is not F12, a name Hole1 not Hole10 (#431)."""
    if feat_query is None:
        return True
    fid = _feature_id(feat_query, tl_by_name)
    if fid is not None:
        return fid in _name_features(name)
    s = feat_query.strip().lower()
    return s in name.lower() or s in (feature or "").lower()


def _circumcenter_3pts(p1, p2, p3):
    """Compute circumcenter and radius of circle passing through 3 non-collinear points."""
    v1 = g.sub(p2, p1)
    v2 = g.sub(p3, p1)
    cross_v = g.cross(v1, v2)
    norm_c = g.norm(cross_v)
    if norm_c < 1e-6:
        return None, None
    a = g.norm(g.sub(p3, p2))
    b = g.norm(g.sub(p1, p3))
    c = g.norm(g.sub(p2, p1))
    radius = (a * b * c) / (2.0 * norm_c)
    # Center calculation
    alpha = (a * a * (b * b + c * c - a * a))
    beta = (b * b * (c * c + a * a - b * b))
    gamma = (c * c * (a * a + b * b - c * c))
    total = alpha + beta + gamma
    if abs(total) < 1e-9:
        return None, None
    center = [
        (alpha * p1[i] + beta * p2[i] + gamma * p3[i]) / total
        for i in range(3)
    ]
    return center, radius


def _arc_center(e):
    """Center and radius of the circle through start, middle and end of an edge; a closed edge starts where it ends, its
    middle lies opposite. (None, None) when the three lie on a line."""
    if g.norm(g.sub(e["end"], e["start"])) < 1e-6:
        return g.scale(g.add(e["start"], e["mid"]), 0.5), g.norm(g.sub(e["mid"], e["start"])) / 2.0
    return _circumcenter_3pts(e["start"], e["mid"], e["end"])


def _is_arc(e, faces) -> bool:
    """Whether the edge between `faces` is an arc or a full circle: as long as the arc through its start, middle and end. Where a small
    bore crosses a big cylinder the length alone comes close too, so the axes and normals beside the edge must be parallel (#431)."""
    center, r = _arc_center(e)
    if not r:
        return False
    cos = g.dot(g.unit(g.sub(e["start"], center)), g.unit(g.sub(e["mid"], center)))
    if abs(2.0 * r * math.acos(max(-1.0, min(1.0, cos))) - e["length"]) > 1e-4 * e["length"]:
        return False
    axes = [a for a in ((f.get("cylinder") or f.get("cone") or {}).get("axis") or f.get("plane_normal") for f in faces) if a]
    return all(g.parallel(axes[0], a, 1e-4) for a in axes[1:])


def _placed_bodies(s) -> list[dict]:
    """The bodies of every component at every place it stands, under the names SolidCraft gives them in the design: its own at the
    first place, "Body (Sub:2/Part:1)" at a further one (#430)."""
    comps = s.cmd("component.list").get("components", [])
    by_id = {c["id"]: c for c in comps}
    first = {c["id"]: c["occurrences"][0]["id"] for c in comps if c.get("occurrences")}
    names = None
    out = []
    for occ, chain, m in _placed(comps):
        comp = by_id.get(occ["component"])
        if not comp or not comp.get("bodies"):
            continue
        path = "/".join(o["name"] for o in chain)
        is_first = all(first.get(o["component"]) == o["id"] for o in chain)
        if not is_first and names is None:
            names = {b["name"] for b in s.cmd("document.inspect", {"measure": False}).get("bodies", [])}
        for b in comp["bodies"]:
            world = b if is_first else f"{b} ({path})"
            if not is_first and world not in names:  # two places with the same path of names: SolidCraft writes the ids
                by_ids = f"{json.dumps(b, ensure_ascii=False)}@occ[{'/'.join(str(o['id']) for o in chain)}]"
                world = by_ids if by_ids in names else world
            out.append({"world_name": world, "base_name": b, "occurrence": path, "occurrence_name": occ["name"],
                        "transform": m, "component": occ["component"]})
    return out


def _collect_bodies(doc, where):
    s = doc.session
    body_filter = where.get("body") if where else None
    occ_filter = where.get("occurrence") if where else None

    if doc.kind == "assembly":
        return [t for t in _placed_bodies(s) if (not occ_filter or occ_filter in (t["occurrence_name"], t["occurrence"]))
                and (not body_filter or t["base_name"] == body_filter)]

    # Part document
    insp = s.cmd("document.inspect", {"measure": False})
    targets = []
    for b in insp.get("bodies", []):
        name = b["name"]
        if body_filter and name != body_filter:
            continue
        targets.append({
            "world_name": name,
            "base_name": name,
            "occurrence": None,
            "transform": None,
        })
    return targets


def _get_timeline_info(session):
    doc_info = session.cmd("document.inspect", {"measure": False})
    tl = doc_info.get("timeline", [])
    tl_map = {f["id"]: f for f in tl if isinstance(f, dict) and "id" in f}
    tl_by_name = {f["name"].lower(): f["id"] for f in tl if isinstance(f, dict) and "name" in f}
    return tl, tl_map, tl_by_name


def _fetch_faces_and_edges(session, bt):
    try:
        faces = session.cmd("model.faces", {"body": bt["world_name"]}).get("faces", [])
        face_body, tf_faces = bt["world_name"], False
    except Exception:
        faces = session.cmd("model.faces", {"body": bt["base_name"]}).get("faces", [])
        face_body, tf_faces = bt["base_name"], bool(bt.get("transform"))

    try:
        edges = session.cmd("model.edges", {"body": bt["world_name"]}).get("edges", [])
        tf_edges = False
    except Exception:
        edges = session.cmd("model.edges", {"body": bt["base_name"]}).get("edges", [])
        tf_edges = bool(bt.get("transform"))

    if tf_faces == tf_edges:
        g.fill_plane_normals(session, face_body, faces, edges)
    if tf_faces:
        faces = [_transform_face(f, bt["transform"]) for f in faces]
    if tf_edges:
        edges = [_transform_edge(e, bt["transform"]) for e in edges]

    return faces, edges


def _transform_face(f, m):
    f = dict(f)
    if f.get("point"):
        f["point"] = g.apply_point(m, f["point"])
    if f.get("centroid"):
        f["centroid"] = g.apply_point(m, f["centroid"])
    if f.get("plane_normal"):
        f["plane_normal"] = g.unit(g.apply_dir(m, f["plane_normal"]))
    if f.get("cylinder"):
        c = dict(f["cylinder"])
        c["origin"] = g.apply_point(m, c["origin"])
        c["axis"] = g.unit(g.apply_dir(m, c["axis"]))
        f["cylinder"] = c
    return f


def _transform_edge(e, m):
    e = dict(e)
    if e.get("mid"):
        e["mid"] = g.apply_point(m, e["mid"])
    if e.get("start"):
        e["start"] = g.apply_point(m, e["start"])
    if e.get("end"):
        e["end"] = g.apply_point(m, e["end"])
    return e


def _query_faces(doc, targets, where, tl_map, tl_by_name):
    items = []
    want_type = where.get("type") if where else None
    want_normal = _parse_normal(where.get("normal")) if (where and "normal" in where) else None
    want_diam = where.get("diameter") if where else None
    want_area = where.get("area") if where else None
    want_near = where.get("near") if where else None
    within = where.get("within", 1.0) if where else 1.0
    want_feature = where.get("feature") if where else None

    for bt in targets:
        faces, _ = _fetch_faces_and_edges(doc.session, bt)
        for f in faces:
            # a narrow piece of a round has a plane_normal too (#492)
            ftype = "cylinder" if f.get("cylinder") else "plane" if f.get("plane_normal") and not f.get("cone") else "other"
            if want_type:
                w_t = want_type.lower()
                if w_t in ("plane", "planar") and ftype != "plane":
                    continue
                if w_t in ("cylinder", "cylindrical") and ftype != "cylinder":
                    continue
                if w_t not in ("plane", "planar", "cylinder", "cylindrical") and ftype != w_t:
                    continue

            if want_normal and (ftype != "plane" or not _match_normal(f.get("plane_normal"), want_normal)):
                continue

            cyl = f.get("cylinder")
            diam = (2.0 * cyl["radius"]) if cyl else None
            if want_diam is not None and (diam is None or not _match_num(diam, want_diam)):
                continue

            if want_area is not None and not _match_num(f.get("area"), want_area):
                continue

            pick = f.get("point") or f.get("centroid")
            if want_near and not _match_near(pick, want_near, within):
                continue

            if not _match_feature(f["name"], want_feature, tl_by_name):
                continue

            item = {
                "name": f["name"],
                "type": ftype,
                "area": round(f["area"], 4) if f.get("area") is not None else None,
                "pick": [round(x, 4) for x in pick] if pick else None,
                "centroid": [round(x, 4) for x in f["centroid"]] if f.get("centroid") else None,
                "body": bt["base_name"],
            }
            if bt["occurrence"]:
                item["occurrence"] = bt["occurrence"]
            if ftype == "plane":
                item["normal"] = [round(x, 4) for x in f["plane_normal"]]
            elif ftype == "cylinder":
                item["radius"] = round(cyl["radius"], 4)
                item["diameter"] = round(diam, 4)
                item["axis"] = [round(x, 4) for x in cyl["axis"]]
                item["origin"] = [round(x, 4) for x in cyl["origin"]]

            items.append(item)
    return items


def _query_edges(doc, targets, where, tl_map, tl_by_name):
    items = []
    want_edge = where.get("edge") or where.get("type") if where else None
    want_len = where.get("length") if where else None
    want_diam = where.get("diameter") if where else None
    want_near = where.get("near") if where else None
    within = where.get("within", 1.0) if where else 1.0
    want_feature = where.get("feature") if where else None

    for bt in targets:
        faces, edges = _fetch_faces_and_edges(doc.session, bt)
        for e in edges:
            radius, diameter, center = None, None, None
            if abs(e["length"] - g.norm(g.sub(e["end"], e["start"]))) < 1e-3:
                etype = "line"
            elif _is_arc(e, beside := [f for f in faces if g.edge_touches(e["name"], f["name"])]):
                etype = "circle"
                cyl = next((f["cylinder"] for f in beside if f.get("cylinder")), None)
                if cyl:  # a circle on a cylinder goes round its axis: exact also for a short arc
                    axis = g.unit(cyl["axis"])
                    radius = cyl["radius"]
                    center = g.add(cyl["origin"], g.scale(axis, g.dot(g.sub(e["mid"], cyl["origin"]), axis)))
                else:
                    center, radius = _arc_center(e)
                diameter = 2.0 * radius
            else:
                etype = "other"

            if want_edge:
                w_e = want_edge.lower()
                if w_e in ("circle", "arc") and etype != "circle":
                    continue
                if w_e == "line" and etype != "line":
                    continue
                if w_e == "other" and etype != "other":
                    continue

            if want_len is not None and not _match_num(e["length"], want_len):
                continue

            if want_diam is not None and not _match_num(diameter, want_diam):
                continue

            pick = e["mid"]
            if want_near and not _match_near(pick, want_near, within):
                continue

            if not _match_feature(e["name"], want_feature, tl_by_name):
                continue

            item = {
                "name": e["name"],
                "type": etype,
                "length": round(e["length"], 4),
                "pick": [round(x, 4) for x in pick],
                "body": bt["base_name"],
            }
            if bt["occurrence"]:
                item["occurrence"] = bt["occurrence"]
            if etype == "line":
                item["start"] = [round(x, 4) for x in e["start"]]
                item["end"] = [round(x, 4) for x in e["end"]]
            elif etype == "circle":
                item["radius"] = round(radius, 4)
                item["diameter"] = round(diameter, 4)
                item["center"] = [round(x, 4) for x in center]

            items.append(item)
    return items


def _query_holes(doc, targets, where, tl_map, tl_by_name):
    items = []
    want_diam = where.get("diameter") if where else None
    want_through = where.get("through") if where else None
    want_depth = where.get("depth") if where else None
    want_near = where.get("near") if where else None
    within = where.get("within", 1.0) if where else 1.0
    want_feature = where.get("feature") if where else None

    # Load feature inspection definitions once
    for f in tl_map.values():
        if f.get("type") in ("HoleFeature", "CylinderFeature", "ExtrudeFeature") and "definition" not in f:
            try:
                insp = doc.session.cmd("timeline.inspect", {"feature": f["id"]})
                if isinstance(insp, dict):
                    f["definition"] = insp.get("definition", {})
            except Exception:
                pass

    for bt in targets:
        faces, edges = _fetch_faces_and_edges(doc.session, bt)
        cyl_faces = [f for f in faces if f.get("cylinder")]
        body = bt.get("world_name") or bt.get("base_name")
        ends = g.edge_ends(edges)
        groups = g.split_at_material(doc.session, body, g.group_cylindrical_faces(cyl_faces), faces, edges)

        all_pts = [f["point"] for f in faces if f.get("point")]
        bbox = None
        if all_pts:
            bbox = {
                "min": [min(p[0] for p in all_pts), min(p[1] for p in all_pts), min(p[2] for p in all_pts)],
                "max": [max(p[0] for p in all_pts), max(p[1] for p in all_pts), max(p[2] for p in all_pts)],
            }

        is_hole_list = g.classify_hole_groups(doc.session, body, groups, tl_map, bbox=bbox,
                                              probe=doc.kind != "assembly")

        for grp, is_hole in zip(groups, is_hole_list):
            if not is_hole:
                continue

            r = grp[0]["cylinder"]["radius"]
            d = 2.0 * r
            axis = g.unit(grp[0]["cylinder"]["axis"])
            p0 = grp[0]["cylinder"]["origin"]
            total_area = sum(f["area"] for f in grp)

            # Look up associated feature id from F{id}:...
            feat_id = None
            for f in grp:
                parts = f["name"].split(":")
                if parts[0].startswith("F") and parts[0][1:].isdigit():
                    feat_id = int(parts[0][1:])
                    break
            feat_info = tl_map.get(feat_id, {})
            feat_name = feat_info.get("name") or (f"Feature{feat_id}" if feat_id else grp[0]["name"])

            # Check matching seam edge length for exact depth
            grp_face_names = {f["name"] for f in grp}
            seams = []  # (place around the axis, from, to along it)
            for e in edges:
                fnames = {fn.split("~")[0] for fn in e["name"].split("|")}
                if fnames and fnames <= grp_face_names:
                    d_end = g.norm(g.sub(e["end"], e["start"]))
                    if abs(e["length"] - d_end) < 1e-3:
                        rel = g.sub(e["start"], p0)
                        t0, t1 = g.dot(rel, axis), g.dot(g.sub(e["end"], p0), axis)
                        seams.append((g.sub(rel, g.scale(axis, t0)), min(t0, t1), max(t0, t1)))

            meas_len = g.cylinder_group_length(grp)
            pieces = g.axial_pieces(grp, ends) or []
            broken = len(pieces) > 1  # a slot, a cross hole or a wider pocket interrupts the bore
            # from the first to the last end on one line of the wall, gaps included (#496)
            lines = [[s for s in seams if g.norm(g.sub(s[0], one[0])) < 1e-3] for one in seams]
            broken = broken or any(len(line) > 1 for line in lines)
            if broken:
                lines = [line for line in lines if min(s[1] for s in line) <= pieces[0][1] and max(s[2] for s in line) >= pieces[-1][0]] if pieces else lines
            # a cross hole at the end of a bore can cut into that line (#496): where a flat straight across the bore ends it, that flat counts
            def flat_end(at: float) -> bool:
                return any(f.get("plane_normal") and f.get("point") and g.parallel(f["plane_normal"], axis) and abs(g.dot(g.sub(f["point"], p0), axis) - at) < 1e-3
                           and any(g.edge_touches(e["name"], f["name"]) and any(g.edge_touches(e["name"], n) for n in grp_face_names) for e in edges) for f in faces)
            if lines:
                first, last = ((at if flat_end(at) else None) for at in (pieces[0][0], pieces[-1][1])) if broken and pieces else (None, None)
                depth = max((max(s[2] for s in line) if last is None else last) - (min(s[1] for s in line) if first is None else first) for line in lines)
            elif broken:
                depth = pieces[-1][1] - pieces[0][0]
            elif feat_info.get("definition", {}).get("depth"):
                d_val = _eval_length(doc.session, feat_info["definition"]["depth"], default=meas_len)
                depth = min(d_val, meas_len) if d_val else meas_len
            elif feat_info.get("definition", {}).get("height"):
                h_val = _eval_length(doc.session, feat_info["definition"]["height"], default=meas_len)
                depth = min(h_val, meas_len) if h_val else meas_len
            else:
                depth = meas_len

            # Center along axis; that of the whole bore, not of the wall left of it
            weighted_t = sum(f["area"] * g.dot(g.sub(f["centroid"], p0), axis) for f in grp) / total_area
            if broken and pieces:
                weighted_t, meas_len = (pieces[0][0] + pieces[-1][1]) / 2.0, depth
            center = g.add(p0, g.scale(axis, weighted_t))

            # Determine whether through hole or blind hole
            # the geometry decides, whatever the feature says (`to` ends in the material or on the far face, #431); the
            # steps of a counterbore or countersink are openings, no floor
            floors = [f for f in faces if ":cbore:" not in f["name"] and ":csink:" not in f["name"]]
            is_through = feat_id is None or not g.has_floor(floors, feat_id, center, axis, r, meas_len)

            # Pick point: opening at the top / entry side along axis
            half_d = depth / 2.0
            end1 = g.add(center, g.scale(axis, half_d))
            end2 = g.add(center, g.scale(axis, -half_d))
            pick = end1 if end1[2] >= end2[2] else end2

            if want_diam is not None and not _match_num(d, want_diam):
                continue

            if want_through is not None and bool(want_through) != is_through:
                continue

            if want_depth is not None and not _match_num(depth, want_depth):
                continue

            if want_near and not (_match_near(pick, want_near, within) or _match_near(center, want_near, within)):
                continue

            if not _match_feature(grp[0]["name"], want_feature, tl_by_name, feature=feat_name):
                continue

            item = {
                "name": feat_name,
                "type": "hole",
                "diameter": round(d, 4),
                "radius": round(r, 4),
                "axis": [round(x, 4) for x in axis],
                "depth": round(depth, 4),
                "through": is_through,
                "is_through": is_through,
                "pick": [round(x, 4) for x in pick],
                "center": [round(x, 4) for x in center],
                "faces": [f["name"] for f in grp],
                "body": bt["base_name"],
            }
            if bt["occurrence"]:
                item["occurrence"] = bt["occurrence"]

            items.append(item)
    return items


_WHERE_FIELDS = {
    "faces": ("type", "normal", "diameter", "area"),
    "edges": ("type", "edge", "length", "diameter"),
    "holes": ("diameter", "depth", "through"),
}
_WHERE_TYPES = {
    "faces": ("plane", "planar", "cylinder", "cylindrical", "other"),
    "edges": ("line", "circle", "arc", "other"),
}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_vec(v) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_is_num(x) for x in v)


def _check_where(what: str, where: dict, kind: str) -> None:
    """Refuse a filter that would be ignored: the picks found go straight into fillets and holes (#396)."""
    common = ("body", "feature", "near", "within") + (("occurrence",) if kind == "assembly" else ())
    g.known_fields(where, _WHERE_FIELDS[what] + common, f"`where` for {what}")
    if where.get("type") is not None and where.get("edge") is not None:
        raise ValueError("give `type` or `edge` (the same filter), not both")
    for k in ("type", "edge"):
        if where.get(k) is not None and str(where[k]).lower() not in _WHERE_TYPES[what]:
            raise ValueError(f"unknown {k} {where[k]!r} for {what}; valid: {', '.join(_WHERE_TYPES[what])}")
    for k in ("body", "occurrence", "feature"):
        v = where.get(k)
        if v is not None and not (isinstance(v, str) and v.strip() or k == "feature" and isinstance(v, int) and not isinstance(v, bool)):
            raise ValueError(f"{k} takes a name{' or an id' if k == 'feature' else ''}, got {v!r}")
    n = where.get("normal")
    if n is not None and (_parse_normal(n) is None if isinstance(n, str) else not _is_vec(n) or g.norm(n) < 1e-9):
        raise ValueError(f"normal must be '+X' to '-Z' or a vector [x, y, z], got {n!r}")
    if where.get("near") is not None and not _is_vec(where["near"]):
        raise ValueError(f"near takes a point [x, y, z], got {where['near']!r}")
    if where.get("within") is not None:
        if where.get("near") is None:
            raise ValueError("`within` needs `near` [x, y, z]")
        if not _is_num(where["within"]) or where["within"] < 0:
            raise ValueError(f"within takes a distance in mm, got {where['within']!r}")
    if where.get("through") is not None and not isinstance(where["through"], bool):
        raise ValueError(f"through takes true or false, got {where['through']!r}")
    for k in ("diameter", "area", "length", "depth"):
        v = where.get(k)
        ok = v is None or _is_num(v) or (isinstance(v, (list, tuple)) and len(v) == 2 and _is_num(v[1])
                                         and (_is_num(v[0]) or v[0] in (">", ">=", "<", "<=", "==", "=")))
        if not ok:
            raise ValueError(f"{k} takes a number, a range [min, max] or an operator like ['>', 5], got {v!r}")


def _names(names) -> str:
    names = [n for n in dict.fromkeys(names) if n is not None]  # a loose body in an assembly has no occurrence
    return ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "") if names else "none"


def _place_hint(doc, where) -> str:
    """Why no body is left to search: the occurrence or body the filter names is not there."""
    occ, body = where.get("occurrence"), where.get("body")
    if occ is not None and not _collect_bodies(doc, {"occurrence": occ}):
        return f"no occurrence {occ!r} with bodies; there are: {_names(t.get('occurrence') for t in _collect_bodies(doc, None))}"
    there = _collect_bodies(doc, {"occurrence": occ})
    if body is None:
        return "the document has no bodies"
    return f"no body {body!r}{f' in {occ!r}' if occ is not None else ''}; there are: {_names(t['base_name'] for t in there)}"


def find(document_or_doc, what: str, where: dict | None = None, limit: int = 50, ws=None):
    """Find faces, edges or holes in a part or assembly matching filters in `where`."""
    doc = getattr(document_or_doc, "session", None)
    if doc is not None:
        target_doc = document_or_doc
    elif ws is not None:
        target_doc = ws.get(document_or_doc)
    else:
        raise ValueError("provide a Document instance or Workspace")

    what = what.lower().strip()
    if what not in ("faces", "edges", "holes"):
        raise ValueError(f"unknown query type {what!r}, must be 'faces', 'edges', or 'holes'")

    where = where or {}
    _check_where(what, where, target_doc.kind)
    where = {k: v for k, v in where.items() if v is not None}  # null is no filter
    if limit < 1:
        raise ValueError("limit must be at least 1")
    targets = _collect_bodies(target_doc, where)
    _, tl_map, tl_by_name = _get_timeline_info(target_doc.session)
    timelines = [(tl_map, tl_by_name)]  # where the features asked for can stand
    hints = []

    if what == "faces":
        res = _query_faces(target_doc, targets, where, tl_map, tl_by_name)
    elif what == "edges":
        res = _query_edges(target_doc, targets, where, tl_map, tl_by_name)
    elif target_doc.kind == "assembly":
        timelines = []
        res = _assembly_holes(target_doc, targets, where, timelines, hints)
    else:
        res = _query_holes(target_doc, targets, where, tl_map, tl_by_name)

    out = QueryList(res, what, limit)
    out.hints += hints
    if not targets:
        out.hints.append(_place_hint(target_doc, where))
    elif not res and "feature" in where and not any(_feature_id(where["feature"], names) in ids for ids, names in timelines):
        text = " by that name, and as text in the names nothing passed the filter" if _feature_id(where["feature"], tl_by_name) is None else ""
        out.hints.append(f"no feature {where['feature']!r}{text}; there are: {_names(f['name'] for ids, _ in timelines for f in ids.values() if 'name' in f)}")
    return out


class _PartView:
    """Minimal part document over a read-only session, for hole queries."""
    kind = "part"

    def __init__(self, session):
        self.session = session


def _part_bodies(session, view, part_targets, placed) -> dict[str, str]:
    """{body of the part file: the assembly's name for it}. The assembly names the bodies after the file, so they are matched
    by area and centroid; one that looks otherwise in the file (the part changed since the last update_links) is left out."""
    if len(part_targets) == len(placed) == 1:
        return {part_targets[0]["base_name"]: placed[0]["base_name"]}

    def shape(s, bt, back=None):
        faces = [f for f in _fetch_faces_and_edges(s, bt)[0] if f.get("area") and f.get("centroid")]
        area = sum(f["area"] for f in faces)
        c = [sum(f["area"] * f["centroid"][i] for f in faces) / (area or 1.0) for i in range(3)]
        return area, g.apply_point(back, c) if back else c

    left = [(bt["base_name"], *shape(session, bt, g.invert_rigid(bt["transform"]))) for bt in placed]
    out = {}
    for pt in part_targets:
        area, c = shape(view.session, pt)
        hit = next((x for x in left if abs(x[1] - area) <= 1e-4 * area and g.norm(g.sub(x[2], c)) < 1e-2), None)
        if hit:
            left.remove(hit)
            out[pt["base_name"]] = hit[0]
    return out


def _assembly_holes(doc, targets, where, timelines, hints):
    """Holes of an assembly: queried in each linked part file, where the hole features live
    (the assembly timeline only knows the insert features), then moved into world coordinates.
    The timelines searched are added to `timelines`, bodies that could not be told apart to `hints`."""
    part_where = {k: v for k, v in where.items() if k not in ("near", "within", "occurrence", "body")}
    links_by_comp = _links(doc.session)
    readers, bodies = {}, {}
    everywhere = _collect_bodies(doc, None) if where.get("body") is not None else targets
    items, by_text = [], []  # by_text: holes of a part without a feature of that name, found by the text in their names
    # Bodies without a direct link (parts inside subassemblies) keep the in-assembly query.
    unlinked = [bt for bt in targets if bt.get("component") not in links_by_comp]
    if unlinked:
        _, tl_map, tl_by_name = _get_timeline_info(doc.session)
        timelines.append((tl_map, tl_by_name))
        items.extend(_query_holes(doc, unlinked, where, tl_map, tl_by_name))
    seen = set()
    try:
        for bt in targets:
            link = links_by_comp.get(bt.get("component"))
            if not link or bt["occurrence"] in seen:
                continue
            seen.add(bt["occurrence"])
            path = Path(link["file"])
            if path not in readers:
                r = Session(allow_paths=[path.parent])
                readers[path] = r
                r.tool("open", {"path": str(path)})
            view = _PartView(readers[path])
            part_targets = _collect_bodies(view, {})
            _, tl_map, tl_by_name = _get_timeline_info(view.session)
            timelines.append((tl_map, tl_by_name))
            if bt["component"] not in bodies:
                bodies[bt["component"]] = _part_bodies(doc.session, view, part_targets, [t for t in everywhere if t["occurrence"] == bt["occurrence"]])
            in_asm = bodies[bt["component"]]
            if where.get("body") is not None:
                part_targets = [t for t in part_targets if in_asm.get(t["base_name"]) == bt["base_name"]]
                if not part_targets:
                    hints.append(f"body {bt['base_name']!r} of {bt['occurrence']} is not in {path.name} as the assembly shows it, so its holes "
                                 "are not known: call update_links")
            m = bt["transform"]
            into = by_text if "feature" in where and _feature_id(where["feature"], tl_by_name) is None else items
            for h in _query_holes(view, part_targets, part_where, tl_map, tl_by_name):
                h = dict(h)
                h["pick"] = [round(x, 4) for x in g.apply_point(m, h["pick"])]
                h["center"] = [round(x, 4) for x in g.apply_point(m, h["center"])]
                h["axis"] = [round(x, 4) for x in g.unit(g.apply_dir(m, h["axis"]))]
                h["body"] = in_asm.get(h["body"], h["body"])
                h["occurrence"] = bt["occurrence"]
                near = where.get("near")
                within = where.get("within", 1.0)
                if near and not (_match_near(h["pick"], near, within) or _match_near(h["center"], near, within)):
                    continue
                into.append(h)
    finally:
        for r in readers.values():
            r.close()
    # a feature of that name in one part: Hole10 of another part is not meant (#431)
    named = "feature" in where and any(_feature_id(where["feature"], names) is not None for _, names in timelines)
    return items if named else items + by_text


PARAM_KEYS = (
    "name", "expression", "unit", "value", "source", "feature", "sketch",
    "input", "comment", "favorite", "error", "uses", "used_by"
)


def _sketch_param_owners(session) -> dict[str, str]:
    """Map sketch dimension parameter names to the sketch feature that owns each."""
    owners = {}
    try:
        insp = session.cmd("document.inspect", {"measure": False})
        for sk in insp.get("sketches", []):
            name = sk.get("name")
            if not name:
                continue
            try:
                sk_insp = session.cmd("sketch.inspect", {"sketch": name})
                for c in sk_insp.get("constraints", []):
                    p = c.get("param")
                    if p:
                        owners[p] = name
            except Exception:
                pass
    except Exception:
        pass
    return owners


def _is_named_dimension(p: dict) -> bool:
    """Whether a sketch parameter is a named dimension rather than an auto-generated 'd1'."""
    name = p.get("name") or ""
    # In SolidCraft auto-generated dimension parameters are 'd' followed by digits
    if not re.match(r"^d\d+$", name):
        return True
    if p.get("uses") or (p.get("expression") and re.match(r"^[A-Za-z_]\w*$", str(p.get("expression")))):
        return True
    return False


def collect_params(doc) -> dict:
    """The document's parameters: user parameters first, then sketch and feature dimensions."""
    listed = doc.session.cmd("parameters.list", {})
    owners = _sketch_param_owners(doc.session)
    params = []
    for raw in listed.get("parameters", []):
        p = {k: raw.get(k) for k in PARAM_KEYS if k in raw}
        if p.get("source") == "sketch":
            p["sketch"] = owners.get(p.get("name")) or "Sketch"
        params.append(p)

    def sort_key(p):
        src = p.get("source")
        fav = not p.get("favorite")
        if src == "user":
            return (0, fav, p.get("name", ""))
        if src == "sketch":
            sketch_name = p.get("sketch", "")
            named = not _is_named_dimension(p)
            return (1, sketch_name, named, p.get("name", ""))
        feature_name = p.get("feature", "")
        return (2, feature_name, fav, p.get("name", ""))

    params.sort(key=sort_key)
    return {"parameters": params}


CURVE_KEYS = ("id", "type", "start_at", "end_at", "center_at", "radius", "construction")


def sketch_shapes(session, name: str) -> dict:
    """What the workspace draws of a sketch outside the sketch environment (unused sketches, the profiles to
    click in Extrude and Revolve): its plane, curves in sketch coordinates and the closed regions, each with the
    curve ids of its outline and of its holes (index as solid.extrude's profiles)."""
    try:
        insp = session.cmd("sketch.inspect", {"sketch": name})
    except Exception:
        return {"profiles": [], "plane": None, "curves": []}
    profiles = [{"index": p["index"], "area": round(p["area_mm2"], 1), "curves": p["curves"],
                 "holes": len(p.get("holes") or []), "hole_loops": p.get("holes") or []}
                for p in insp.get("profiles", [])]
    curves = [{k: c[k] for k in CURVE_KEYS if k in c} for c in insp.get("curves", [])]
    return {"profiles": profiles, "plane": insp.get("plane"), "curves": curves}


def sketches(doc) -> dict:
    """The part's sketches for Extrude and Revolve (oldest first), with what already uses each."""
    if doc.kind != PART:
        return {"sketches": []}
    used = sketch_rule.consumers(doc.session)
    try:
        insp = doc.session.cmd("document.inspect", {"measure": False, "sketches": True})
        vis_map = {sk["name"]: sk.get("visible", True) for sk in insp.get("sketches", [])}
        tl = insp.get("timeline", [])
    except (RuntimeError, KeyError, AttributeError):
        vis_map = {}
        tl = doc.session.cmd("document.inspect", {"measure": False}).get("timeline", [])
    out = []
    for f in tl:
        if f["type"] != "Sketch":
            continue
        name = f["name"]
        vis = vis_map.get(name, not bool(used.get(name)))
        out.append({"name": name, "visible": vis, "used_by": sorted(used.get(name) or []), **sketch_shapes(doc.session, name)})
    return {"sketches": out}
