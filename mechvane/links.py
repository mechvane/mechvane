"""Joints and subassemblies across file boundaries.

SolidCraft keeps a linked part's bodies as STEP, so the part's history-based face names do not
reach the assembly, and Update Links can move a joint to another face without a word
(tangency-labs/solidcraft#3330). Until that is fixed upstream, Mechvane records which face of the
part design each joint side sits on, by the part's own stable face name, and checks the joints
against those names after every update.

Because SolidCraft's component.insert_design flattens an assembly file into one rigid multi-body
component and drops its links and joints, Mechvane expands a subassembly into a parent component
in the outer assembly, links each part file under it, recreates the subassembly's joints, and
tracks the subassembly file in the assembly's metadata so update_links can sync structural edits."""

import hashlib
import json
import math
import os
from pathlib import Path
import re
from types import SimpleNamespace
import warnings
import zipfile

from . import METADATA_KEY, files_on_disk, read_metadata
from . import geometry as g
from .documents import same_file
from .solidcraft import SolidCraftError

TOL = 1e-4  # mm, and radians for directions


def _base(name):
    """A face name without its variant suffix: "#2" for a face cut in pieces, and since SolidCraft 0.25
    "#[edges]" for a face split by solid.split_face."""
    return re.sub(r"#(\d+|\[[^\]]*\])$", "", name or "")


def _occurrences(s, comps=None):
    """{occurrence id: {id, name, component, parent, grounded, transform (world), local_transform}}"""
    if comps is None:
        comps = s.cmd("component.list")["components"]
    raw, first_of = {}, {}
    for c in comps:
        for o in c.get("occurrences", []):
            raw[o["id"]] = o
            first_of.setdefault(c["id"], o)

    def world_transform(o):
        m = o["transform"]
        cur = o
        while cur.get("parent", 0) != 0 and cur["parent"] in first_of:
            cur = first_of[cur["parent"]]
            m = g.mat_mul(cur["transform"], m)
        return m

    def full_path(o):
        parts = [o["name"]]
        cur = o
        while cur.get("parent", 0) != 0 and cur["parent"] in first_of:
            cur = first_of[cur["parent"]]
            parts.append(cur["name"])
        return "/".join(reversed(parts))

    return {oid: {"id": oid, "name": o["name"], "path": full_path(o), "component": o["component"], "parent": o.get("parent", 0),
                  "grounded": bool(o.get("grounded")), "transform": world_transform(o),
                  "local_transform": o["transform"]}
            for oid, o in raw.items()}


def _placed(comps):
    """Every place an occurrence stands in the design: (its record in `children`, [records from the root down to it], world
    transform). More than one where a component above it is placed several times: a copied subassembly shares its parts'
    occurrences with the original (#426)."""
    by_id = {c["id"]: c for c in comps}

    def walk(comp, chain, m):
        for ch in comp.get("children", []):
            down, t = chain + [ch], g.mat_mul(m, ch["transform"])
            yield ch, down, t
            if ch["component"] in by_id:
                yield from walk(by_id[ch["component"]], down, t)

    for c in comps:
        if c.get("parent") is None:
            yield from walk(c, [], g.IDENTITY)


def _links(s):
    return {link["component"]: link for link in s.cmd("component.links").get("links", [])}


def _edge_sides(name):
    """The faces an edge lies between, from its name "face|face": a "|" in brackets belongs to a face's own name, as in blend(F1:+x|F1:+z)."""
    out, depth = [""], 0
    for ch in name or "":
        depth += (ch in "([") - (ch in ")]")
        if ch == "|" and depth == 0:
            out.append("")
        else:
            out[-1] += ch
    return [n for n in out if n]


def _part_faces(reader):
    faces = []
    for body in reader.tool("inspect_design", {"measure": False, "sketches": False}).get("bodies", []):
        rims, beside = {}, {}
        edges = reader.cmd("model.edges", {"body": body["name"]}).get("edges", [])
        for e in edges:
            sides, points = _edge_sides(e.get("name")), [e[k] for k in ("start", "mid", "end") if e.get(k)]
            for name in sides:
                rims.setdefault(name, []).extend(points)
                for other in sides:
                    if other != name:
                        beside.setdefault(name, {}).setdefault(other, []).extend(points)
        body_faces = reader.cmd("model.faces", {"body": body["name"]}).get("faces", [])
        g.fill_plane_normals(reader, body["name"], body_faces, edges)
        for f in body_faces:
            faces.append(dict(f, body=body["name"], rim=rims.get(f["name"], []), beside=beside.get(f["name"], {})))
    return faces


def _named(faces, name):
    """The faces called `name`, else the pieces it was cut into."""
    return [f for f in faces if f["name"] == name] or [f for f in faces if _base(f["name"]) == _base(name)]


def _whole(pieces):
    """The pieces of one face as one, with the edges of all of them."""
    beside = {}
    for f in pieces:
        for name, points in f.get("beside", {}).items():
            beside.setdefault(name, []).extend(points)
    return dict(pieces[0], rim=[q for f in pieces for q in f.get("rim", [])], beside=beside)


def _directions(f):
    """The directions a face is measured in: a round one along its axis, a plane one along x, y and z of its part."""
    return [g.unit(f["cylinder"]["axis"])] if f.get("cylinder") else [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def _border(f, other, along, sign):
    """Where the face `other` ends the face `f` in the direction `along` (-1: its low end, 1: its high end), whether or not a chamfer or a
    counterbore has since cut f shorter. None when the shape of `other` does not say."""
    n, c = other.get("plane_normal"), other.get("cylinder")
    if n:
        n = g.unit(n)
        if f.get("cylinder"):  # where the axis goes through it
            o, slope = f["cylinder"]["origin"], g.dot(n, along)
            return g.dot(o, along) + g.dot(g.sub(other["point"], o), n) / slope if abs(slope) > 1e-3 else None
        return g.dot(other["point"], along) if g.parallel(n, along, TOL) else None
    if c and f.get("plane_normal") and g.parallel(c["axis"], f["plane_normal"], TOL) and abs(g.dot(g.unit(c["axis"]), along)) < TOL:
        return g.dot(c["origin"], along) + sign * c["radius"]
    return None


def _cut_by(f, other):
    """Whether the plane `other` ends the round face `f`: an ellipse, the edge of a slanted hole, has no name to tell."""
    n = other.get("plane_normal")
    return bool(f.get("cylinder") and n and any(abs(g.dot(g.unit(n), g.sub(q, other["point"]))) < TOL for q in f["rim"]))


def _reach(f, faces):
    """How far a face reaches in each of its directions: [[low, high], ...], and for each end the name of the face it ends at, None when
    there is none. Both None when its edges are not known."""
    if not f.get("rim"):
        return None, None
    reach, borders = [], []
    for along in _directions(f):
        ends, names = [], []
        for sign in (-1, 1):
            far = max(sign * g.dot(q, along) for q in f["rim"])
            found = []
            for name, points in f.get("beside", {}).items():
                other = next(iter(_named(faces, name)), None)
                at = _border(f, other, along, sign) if other else None
                touches = max(sign * g.dot(q, along) for q in points) > far - TOL
                if touches and at is not None and (f.get("cylinder") or abs(sign * at - far) < TOL):
                    found.append((0, name, at))
                elif at is not None and other.get("cylinder") and sign * at > far - TOL and g.norm(g.sub(points[0], points[2])) < TOL:
                    found.append((1, name, at))  # a full circle, of which an edge gives only two points
                elif touches:
                    found.append((2, name, sign * far))
            if not found and f.get("cylinder"):
                end = [q for q in f["rim"] if sign * g.dot(q, along) > far - TOL]
                for other in faces:
                    at = _border(f, other, along, sign) if other["body"] == f["body"] and _cut_by(dict(f, rim=end), other) else None
                    if at is not None:
                        found.append((0, other["name"], at))
            _, name, at = min(found, default=(3, None, sign * far))
            ends.append(round(at, 6))
            names.append(name)
        reach.append(ends)
        borders.append(names)
    return reach, borders


def _follow(p, was, now):
    """Where a place `p` on a stretch `was` = (low, high) is once the stretch is `now`: it goes with a stretch that moved, stays at the end
    or in the middle it was at, and otherwise stays put as far as the stretch did."""
    low, high = now[0] - was[0], now[1] - was[1]
    if abs(low - high) < TOL or abs(p - was[0]) < TOL:
        return p + low
    if abs(p - was[1]) < TOL:
        return p + high
    if abs(2 * p - was[0] - was[1]) < TOL:
        return p + (low + high) / 2
    return p + (0.0 if low * high <= 0 else min(low, high, key=abs))


def _wanted(anchor, pieces, faces):
    """The place (part coordinates) in the recorded face, `pieces` of the part as it is now, that belongs to a joint side, and whether that
    is certain. Holes and pockets move a face's centroid and a thicker plate moves a hole's origin, so neither says where the joint was
    (#474); a chamfer, a counterbore or a slot shortens the face, so its edges do not either: its ends are where the faces beside it were
    and are. An end whose neighbour is gone from a face now shorter counts as unmoved, which is not certain. (None, True) for a side
    recorded without its place, before 0.2."""
    f = _whole(pieces)
    was, borders = anchor.get("reach"), anchor.get("borders")
    if anchor.get("at") is None or not was or not f["rim"]:
        return None, True
    directions = _directions(f)
    if anchor["kind"] == "cylinder" and g.dot(directions[0], anchor["along"]) < 0:
        directions = [g.scale(directions[0], -1)]
    p, sure = [], True
    for along, stretch, names in zip(directions, was, borders):
        now, guess = [], []
        for sign, end, name in zip((-1, 1), stretch, names):
            far = sign * max(sign * g.dot(q, along) for q in f["rim"])
            other = next(iter(_named(faces, name)), None) if name else None
            touches = other is not None and (any(_base(k) == _base(name) for k in f["beside"]) or _cut_by(f, other))
            at = _border(f, other, along, sign) if other else None
            if at is not None and not touches and sign * (far - at) > TOL:
                at = None  # the face goes on beyond it: it no longer ends there
            if at is None and (touches or sign * (far - end) > TOL):
                at = far  # a cut only ever shortens a face: a longer one grew
            now.append(end if at is None else at)
            guess.append(far if at is None else at)
        here = g.dot(anchor["at"], along)
        p.append(_follow(here, stretch, now))
        sure = sure and abs(p[-1] - _follow(here, stretch, guess)) < TOL
    if anchor["kind"] == "cylinder":
        c = f["cylinder"]
        return g.add(c["origin"], g.scale(directions[0], p[0] - g.dot(c["origin"], directions[0]))), sure
    n = g.unit(f["plane_normal"])
    return g.sub(p, g.scale(n, g.dot(g.sub(p, f["point"]), n))), sure


def _on_cylinder(f, o, z):
    c = f.get("cylinder")
    return c and g.dist_to_line(o, c["origin"], c["axis"]) < TOL and g.parallel(z, c["axis"], TOL)


def _on_plane(f, o, z):
    n = f.get("plane_normal")
    return n and abs(g.dot(g.unit(n), g.sub(o, f["point"]))) < TOL and g.parallel(z, n, TOL)


def _place(o, f, faces):
    """What an anchor keeps of where its joint is in its face (see `_wanted`)."""
    reach, borders = _reach(_whole(_named(faces, f["name"])), faces)
    return {"at": [round(x, 6) for x in o], "reach": reach, "borders": borders}


def _match(faces, o, z, ref=None):
    """The part face a joint frame (part coordinates) sits on, as an anchor, or None."""
    cyl = [f for f in faces if _on_cylinder(f, o, z)]
    if ref and ref.get("kind") == "plane" and any(_on_plane(f, o, z) and _base(f["name"]) == _base(ref.get("face")) for f in faces):
        cyl = []  # still in its own face, also when a hole was drilled right through the joint's origin (#459)
    if cyl:
        if ref and ref.get("kind") == "cylinder":
            ref_radius = ref.get("radius")
            ref_axial = ref.get("axial")
            ref_face = ref.get("face")

            def cyl_key(f):
                c = f["cylinder"]
                r_diff = abs(c["radius"] - ref_radius) if ref_radius is not None else 0.0
                cur_axial = g.dot(g.sub(o, c["origin"]), g.unit(c["axis"]))
                ax_diff = abs(cur_axial - ref_axial) if ref_axial is not None else 0.0
                name_match = 0 if (f["name"] == ref_face or _base(f["name"]) == _base(ref_face)) else 1
                return (round(r_diff, 4), round(ax_diff, 4), name_match, f["name"])

            f = min(cyl, key=cyl_key)
        else:
            def cyl_key(f):
                c = f["cylinder"]
                ax_dist = abs(g.dot(g.sub(o, f["centroid"]), g.unit(c["axis"])))
                return (round(ax_dist, 4), f["name"])

            f = min(cyl, key=cyl_key)
        c = f["cylinder"]
        return {"kind": "cylinder", "face": f["name"], "body": f["body"],
                "axial": g.dot(g.sub(o, c["origin"]), g.unit(c["axis"])),
                "radius": round(c["radius"], 6), "along": g.unit(c["axis"]), **_place(o, f, faces),
                **({"reversed": True} if g.dot(c["axis"], z) < 0 else {})}
    planes = [f for f in faces if _on_plane(f, o, z)]
    if planes:
        if ref and ref.get("kind") == "plane":
            ref_face = ref.get("face")
            ref_offset = ref.get("offset")

            def plane_key(f):
                cur_offset = g.sub(o, f["centroid"])
                off_diff = g.norm(g.sub(cur_offset, ref_offset)) if ref_offset is not None else 0.0
                name_match = 0 if (f["name"] == ref_face or _base(f["name"]) == _base(ref_face)) else 1
                dist = g.norm(g.sub(o, f["centroid"]))
                return (name_match, round(off_diff, 4), round(dist, 4), f["name"])

            f = min(planes, key=plane_key)
        else:
            f = min(planes, key=lambda f: g.norm(g.sub(o, f["centroid"])))
        return {"kind": "plane", "face": f["name"], "body": f["body"],
                "offset": [round(x, 6) for x in g.sub(o, f["centroid"])], **_place(o, f, faces),
                # an as-built joint has one z for both parts: on one of two faces that meet it points into the part (#459)
                **({"inward": True} if g.dot(g.unit(f["plane_normal"]), z) < 0 else {})}
    return None


def _frames(s):
    """{joint name: {"a": (occurrence, origin, z), "b": ...}} in world coordinates."""
    out = {}
    for j in s.cmd("joint.list").get("joints", []):
        out[j["name"]] = {side: (j[side], j[f"frame_{side}"]["origin"], j[f"frame_{side}"]["z"])
                          if j.get(f"frame_{side}") else (j[side], None, None) for side in ("a", "b")}
    return out


def _to_part(occ, origin, z):
    inv = g.invert_rigid(occ["transform"])
    return g.apply_point(inv, origin), g.apply_dir(inv, z)


def record(ws, doc, joint, create_params=None):
    """Remember, for each side of `joint` on a linked part, the part face it sits on."""
    s = doc.session
    occs, links, frames = _occurrences(s), _links(s), _frames(s)
    if joint not in frames:
        raise KeyError(f"no joint {joint!r}")
    meta = doc.metadata()
    old = meta.setdefault("joints", {}).get(joint, {})
    entry = {"sides": {}}
    if create_params is not None:
        entry["create"] = create_params
    for side, (occ_id, origin, z) in frames[joint].items():
        occ = occs.get(occ_id)
        link = links.get(occ["component"]) if occ else None
        if not link or origin is None:
            continue
        reader = ws.reader(link["file"])
        try:
            o, d = _to_part(occ, origin, z)
            ref = old.get("sides", {}).get(side) or {}
            anchor = _match(_part_faces(reader), o, d, ref=ref if ref.get("occurrence") == occ["name"] and ref.get("kind") == "plane" else None)
        finally:
            reader.close()
        entry["sides"][side] = dict(anchor or {"kind": "unknown"}, occurrence=occ["name"], file=link["file"])
    if create_params is None and "create" in old:
        entry["create"] = old["create"]
    meta["joints"][joint] = entry
    doc.set_metadata(meta)
    return entry


def _file_of(anchor, occs_by_name, links):
    """The part file of a recorded joint side: the one its part is linked to now, which can have been exchanged (component.relink)
    since the side was recorded (#490)."""
    occ = occs_by_name.get(anchor.get("occurrence"))
    return ((links.get(occ["component"]) if occ else None) or {}).get("file") or anchor["file"]


def forget(doc, joint):
    """Drop what was recorded about `joint`."""
    meta = doc.metadata()
    if meta.get("joints", {}).pop(joint, None) is not None:
        doc.set_metadata(meta)


def check(ws, doc):
    """Compare every recorded joint side with its part face as the part design is now."""
    s = doc.session
    occs, frames = _occurrences(s), _frames(s)
    by_occ_name = {o["name"]: o for o in occs.values()}
    meta, linked = doc.metadata(), _links(s)
    readers, faces = {}, {}
    report = []
    try:
        for joint, entry in meta.get("joints", {}).items():
            for side, anchor in entry.get("sides", {}).items():
                item = {"joint": joint, "side": side, "occurrence": anchor["occurrence"], "face": anchor.get("face")}
                if joint not in frames:
                    report.append(dict(item, status="joint_missing"))
                    continue
                if anchor["kind"] == "unknown":
                    report.append(dict(item, status="unverifiable"))
                    continue
                file = _file_of(anchor, by_occ_name, linked)
                if not Path(file).is_file():
                    report.append(dict(item, status="file_missing"))
                    continue
                if file not in faces:
                    try:
                        readers[file] = ws.reader(file)
                        faces[file] = _part_faces(readers[file])
                    except Exception:
                        faces[file] = None
                        report.append(dict(item, status="file_missing"))
                        continue
                if faces[file] is None:
                    report.append(dict(item, status="file_missing"))
                    continue
                named = _named(faces[file], anchor["face"])
                if not named:
                    report.append(dict(item, status="face_missing"))
                    continue
                occ = by_occ_name.get(anchor["occurrence"])
                _, origin, z = frames[joint][side]
                if origin is None or occ is None:
                    report.append(dict(item, status="origin_lost"))
                    continue
                o, d = _to_part(occ, origin, z)
                test = _on_cylinder if anchor["kind"] == "cylinder" else _on_plane
                found = _match(faces[file], o, d, ref=anchor)
                want, sure = _wanted(anchor, named, faces[file])
                if anchor["kind"] == "cylinder":
                    def _cyl_axial_ok(f):
                        if want is not None:
                            return sure and g.norm(g.sub(o, want)) < TOL
                        if anchor.get("axial") is None:
                            return True
                        c = f["cylinder"]
                        cur_axial = g.dot(g.sub(o, c["origin"]), g.unit(c["axis"]))
                        return abs(cur_axial - anchor["axial"]) < TOL
                    ok = any(test(f, o, d) and _cyl_axial_ok(f) for f in named)
                else:
                    def _plane_offset_ok(f):
                        if want is not None:
                            return sure and g.norm(g.sub(o, want)) < TOL
                        if anchor.get("offset") is None:
                            return True
                        cur_offset = g.sub(o, f["centroid"])
                        return g.norm(g.sub(cur_offset, anchor["offset"])) < TOL
                    face_matches = found is not None and (
                        found["face"] in {f["name"] for f in named} or _base(found["face"]) == _base(anchor["face"])
                    )
                    ok = any(test(f, o, d) and _plane_offset_ok(f) for f in named) and face_matches
                report.append(dict(item, status="ok" if ok else "moved",
                                   now_on=found["face"] if found else None))
    finally:
        for r in readers.values():
            r.close()
    return report


def resolve_occurrences(s, params):
    """Allow `"Sub:1/Plate:1"` occurrence references in joint params by resolving to the child occurrence name."""
    out = dict(params)
    comps = None

    def resolve_ref(occ_ref):
        nonlocal comps
        parts = [p.strip() for p in occ_ref.split("/") if p.strip()]
        parent_ref, leaf = parts[-2], parts[-1]
        if comps is None:
            comps = {c["id"]: c for c in s.cmd("component.list")["components"]}
        p_comp = next((c for c in comps.values()
                       if c["name"] == parent_ref or any(o["name"] == parent_ref for o in c.get("occurrences", []))), None)
        if not p_comp:
            raise ValueError(f"unknown subassembly {parent_ref!r} in occurrence path {occ_ref!r}")
        children = [o["name"] for o in p_comp.get("children", [])]
        p_name = p_comp["name"]
        prefixed = f"{p_name}_{leaf}"
        if leaf in children:
            return leaf
        if prefixed in children:
            return prefixed
        candidates = [c for c in children if c in (leaf, prefixed) or
                      c.split(":")[0] in (leaf, prefixed)]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise ValueError(f"ambiguous occurrence {leaf!r} in subassembly {parent_ref!r}: {candidates}")
        raise ValueError(f"occurrence {leaf!r} not found in subassembly {parent_ref!r}")

    for side in ("a", "b", "at"):
        val = out.get(side)
        if isinstance(val, dict):
            occ_ref = val.get("occurrence")
            if isinstance(occ_ref, str) and "/" in occ_ref:
                out[side] = dict(val, occurrence=resolve_ref(occ_ref))
        elif side in ("a", "b") and isinstance(val, str) and "/" in val:
            out[side] = resolve_ref(val)
    return out


def _is_assembly(ws, p):
    try:
        with zipfile.ZipFile(p) as zf:
            d = json.loads(zf.read("document.json"))
        kind = read_metadata(d.get("metadata")).get("kind")
        return kind == "assembly" if kind else bool(d.get("links"))
    except Exception:  # noqa: BLE001
        r = ws.reader(p)
        try:
            kind = read_metadata(r.cmd("document.metadata").get("metadata")).get("kind")
            return kind == "assembly" if kind else bool(r.cmd("component.links").get("links"))
        finally:
            r.close()


def _unique_comp_name(s, want, prefix=None):
    used = {c["name"] for c in s.cmd("component.list")["components"]}
    if want not in used:
        return want
    if prefix and f"{prefix}_{want}" not in used:
        return f"{prefix}_{want}"
    k = 2
    while f"{want}_{k}" in used:
        k += 1
    return f"{want}_{k}"


def _joint_state(j, u_occs):
    return {
        "type": j["type"],
        "a": u_occs.get(j["a"], {}).get("name", j["a"]),
        "b": u_occs.get(j["b"], {}).get("name", j["b"]),
        "flip": bool(j.get("flip", False)),
        "offset": round(j.get("offset", 0.0), 6),
        "suppressed": bool(j.get("suppressed", False)),
        "values": [round(v["value"], 6) for v in j.get("values", [])],
    }


def _local_frames(j, occs):
    """{side: [origin, direction]} of a joint, each on its own part."""
    out = {}
    for side in ("a", "b"):
        frame, occ = j.get(f"frame_{side}"), occs.get(j[side])
        if frame and occ:
            out[side] = [[round(x, 6) for x in v] for v in _to_part(occ, frame["origin"], frame["z"])]
    return out


def _joint_faces(j, meta):
    """{side: name of the part face} as recorded for joint `j`."""
    return {side: a["face"] for side, a in (meta.get("joints") or {}).get(j["name"], {}).get("sides", {}).items() if a.get("face")}


def _digest(value) -> str:
    """A short mark of `value`: a document's metadata holds 64 KiB, too little for the places of every joint (#485)."""
    return hashlib.blake2b(json.dumps(value, sort_keys=True).encode(), digest_size=5).hexdigest()


def _marks(j, u_occs, u_meta):
    """What a joint is in a subassembly's file: `state` (_joint_state), `at` (its place on both parts and their faces), `limits`."""
    frames = {side: [[round(x, 4) + 0.0 for x in v] for v in f] for side, f in _local_frames(j, u_occs).items()}
    limits = [v.get("limits") for v in j.get("values", [])]
    return {"state": _digest(_joint_state(j, u_occs)), "at": _digest([frames, _joint_faces(j, u_meta)]),
            **({"limits": _digest(limits)} if any(limits) else {})}


def _joint_record(name, j, u_occs, u_meta, top_joint, kept=None):
    """What an assembly remembers of a joint it took from a subassembly's file: its _marks and, where it can be driven, `made` as the
    joint read here right afterwards, so that driving it here can be told from a change in the file (#485). `kept`: the joint as it was
    made here, when that is not as in the file: what it was driven before still counts as driven here."""
    out = {"name": name, **_marks(j, u_occs, u_meta)}
    if top_joint:
        kept = kept or j
        driven = [a["value"] - b["value"] for a, b in zip(kept.get("values", []), j.get("values", []))]
        values = [v["value"] for v in top_joint.get("values", [])]
        made = {"values": [round(v - d, 6) for v, d in zip(values, driven)] if len(values) == len(driven) else values,
                "offset": round(top_joint.get("offset", 0.0) - (kept.get("offset", 0.0) - j.get("offset", 0.0)), 6)}
        if made["values"] or made["offset"]:
            out["made"] = made
    return out


def _same_state(rec, j, occs):
    """Whether joint `j` of the file is the one of `rec` but for its place; earlier versions kept the state itself."""
    now = _joint_state(j, occs)
    return rec.get("state") == (now if isinstance(rec.get("state"), dict) else _digest(now))


def _drive(rec, now):
    """(change of each value, change of the offset) of a joint in this assembly since it was taken from the subassembly's file."""
    old = rec["state"] if isinstance(rec.get("state"), dict) else {}
    made = rec.get("made") or {"values": old.get("values", []), "offset": old.get("offset", 0.0)}
    values = [v["value"] for v in now.get("values", [])]
    if len(values) != len(made["values"]):
        return [0.0] * len(values), 0.0
    return [round(a - b, 6) for a, b in zip(values, made["values"])], round(now.get("offset", 0.0) - made["offset"], 6)


TURNING = ("rigid", "revolute", "cylindrical", "slider")  # joints whose only angle, if any, is their first value


def _turn(values: list) -> float:
    return next((v["value"] for v in values if v.get("unit") == "deg"), 0.0)


def _x_directions(z_a, turn: float) -> dict:
    """`x` for both sides of a joint, in world coordinates, with which `joint.create` leaves the parts turned about the joint's axis as
    they stand when the joint's angle reads `turn` (#462)."""
    z = g.unit(z_a)
    i = min((0, 1, 2), key=lambda k: abs(z[k]))
    x = g.unit(g.sub([float(k == i) for k in (0, 1, 2)], g.scale(z, z[i])))
    t = math.radians(-turn)
    return {"a": g.add(g.scale(x, math.cos(t)), g.scale(g.cross(z, x), math.sin(t))), "b": x}


def _change_joint(s, joint, params, **more):
    """Give a joint the sides `params` (as for joint.create) without making it again: joint.delete takes the motion links on it along,
    and studies, configurations and expressions lose it (#485)."""
    s.cmd("joint.edit", {"joint": joint, "a": params["a"], "b": params["b"], "angle": params.get("angle") or 0, **more})


def _motion(s):
    """What hangs on joints, by their names: ([motion link], {study: {joint names}})."""
    listed = s.cmd("joint.list")
    name = {j["id"]: j["name"] for j in listed.get("joints", [])}
    couplings = [dict(x, a=name.get(x["a"]), b=name.get(x["b"])) for x in listed.get("links") or []]
    studies = {st["name"]: {name[k["joint"]] for k in st.get("keys", []) if k.get("joint") in name}
               for st in s.cmd("motion.list").get("studies", [])}
    return couplings, studies


def _restore_motion(s, before):
    """Make the motion links again that went with a joint since `before` (_motion) while both joints are here; what cannot be made again
    is returned as problems, never lost without a word (#485)."""
    out, (links_now, studies_now) = [], _motion(s)
    if not before[0] and not before[1]:
        return out
    there = {j["name"] for j in s.cmd("joint.list").get("joints", [])}
    pairs = [(x["a"], x["b"], x.get("ia", 0), x.get("ib", 0)) for x in links_now]
    for x in before[0]:
        if (x["a"], x["b"], x.get("ia", 0), x.get("ib", 0)) in pairs:
            continue
        why = "one of its joints is gone"
        if {x["a"], x["b"]} <= there:
            why = "it is more than a ratio (a gear, rack, screw or cam)"
            if x.keys() <= {"a", "b", "ia", "ib", "offset", "ratio", "unit"}:
                try:
                    s.cmd("joint.motion_link", {k: x[k] for k in ("a", "b", "ia", "ib", "ratio", "offset") if k in x})
                    continue
                except SolidCraftError as e:
                    why = str(e)
        out.append({"joint": x["a"], "status": "motion_link_lost", "error": f"the motion link {x['a']} to {x['b']} is gone, make it again: {why}"})
    for study, joints in before[1].items():
        if gone := joints - studies_now.get(study, set()):
            out.append({"joint": min(gone), "status": "motion_study_changed",
                        "error": f"motion study {study!r} no longer drives {', '.join(sorted(gone))}: set its keys again"})
    return out


def _recreate_sub_joint(ws, doc, j, u_meta, occ_map, occs, u_occs, sub_name, preferred_name=None, turn=None, exact=False, limits=None):
    """Make joint `j` of a subassembly's file here. `turn`: the angle it reads in the file, when `j` carries another one to be set here.
    `exact`: from its frames alone, whatever faces it was picked on. A joint `preferred_name` that is still here is changed, not made
    again: motion links, studies and expressions hang on it. `limits`: set those of `j` on it, None leaves its own."""
    s = doc.session
    top_a_id, top_b_id = occ_map.get(j["a"]), occ_map.get(j["b"])
    if top_a_id not in occs or top_b_id not in occs:
        return None, None
    top_a, top_b = occs[top_a_id]["name"], occs[top_b_id]["name"]
    existing = {x["name"] for x in s.cmd("joint.list").get("joints", [])}
    here = preferred_name if preferred_name in existing else None
    base = preferred_name or j["name"]
    jname = base if base not in existing else f"{sub_name}_{j['name']}"
    k = 2
    while jname in existing:
        jname = f"{sub_name}_{j['name']}_{k}"
        k += 1
    jname = here or jname
    u_entry = (u_meta.get("joints") or {}).get(j["name"], {})
    u_create = u_entry.get("create") or {}
    params = {"type": j["type"], "name": jname, "flip": bool(j.get("flip", False)), "offset": j.get("offset", 0.0)}
    if "angle" in u_create and not exact:
        params["angle"] = u_create["angle"]
    if j.get("values"):
        params["values"] = [v["value"] for v in j["values"]]
    if any(v.get("limits") is not None for v in j.get("values", [])):
        params["limits"] = [v.get("limits") for v in j["values"]]
    links_map = _links(s)
    # A joint made as built, or at points, is made again from its frames alone: picking the faces it lies on would take their own
    # directions and turn a part over (#462).
    exact = j["type"] in TURNING and not params.get("angle") and all(j.get(f"frame_{side}") for side in ("a", "b")) \
        and (exact or any(not isinstance(u_create.get(side), dict) or "point" in u_create[side] for side in ("a", "b")))
    along = _x_directions(j["frame_a"]["z"], _turn(j.get("values") or []) if turn is None else turn) if exact else {}
    for side, occ_id, occ_name in (("a", top_a_id, top_a), ("b", top_b_id, top_b)):
        frame = j.get(f"frame_{side}")
        if not frame:
            return None, None
        # Where this side is on its part, and the part where it stands here: it may have been driven away from its place in the file.
        t_part = g.mat_mul(occs[occ_id]["transform"], g.invert_rigid(u_occs[j[side]]["transform"]))
        world_origin = g.apply_point(t_part, frame["origin"])
        world_z = g.apply_dir(t_part, frame["z"])
        if exact:
            params[side] = {"occurrence": occ_name, "point": world_origin, "z": world_z, "x": g.apply_dir(t_part, along[side])}
            continue
        u_side_c = u_create.get(side) if isinstance(u_create.get(side), dict) else {}
        key = next((k for k in ("circle", "face", "edge", "point") if k in u_side_c), None)
        if key is None:
            kind = (u_entry.get("sides") or {}).get(side, {}).get("kind")
            key = {"cylinder": "circle", "plane": "face", "unknown": "point"}.get(kind)
        if key is None:
            link = links_map.get(occs[occ_id]["component"])
            if link:
                reader = ws.reader(link["file"])
                try:
                    o, d = _to_part(occs[occ_id], world_origin, world_z)
                    m = _match(_part_faces(reader), o, d)
                finally:
                    reader.close()
                key = "circle" if m and m["kind"] == "cylinder" else "face" if m and m["kind"] == "plane" else "point"
            else:
                key = "point"
        side_params = {"occurrence": occ_name, key: world_origin}
        if key == "point":
            side_params["z"] = world_z
        params[side] = side_params
    try:
        if here:
            _change_joint(s, jname, params, flip=params["flip"], offset=params["offset"], suppressed=False)
            for i, v in enumerate(j.get("values", []) if limits else []):
                lo, hi = v.get("limits") or (None, None)
                s.cmd("joint.limits", {"joint": jname, "index": i, **({"min": lo} if lo is not None else {}), **({"max": hi} if hi is not None else {})})
        else:
            s.cmd("joint.create", params)
    except SolidCraftError:
        if here:
            s.cmd("joint.delete", {"joint": jname})
        s.cmd("joint.as_built", {"type": j["type"], "name": jname, "a": top_a, "b": top_b})
    if j.get("suppressed"):
        s.cmd("joint.edit", {"joint": jname, "suppressed": True})
    entry = record(ws, doc, jname, params)
    if u_entry.get("sides"):
        meta = doc.metadata()
        for side, occ_name in (("a", top_a), ("b", top_b)):
            if side in u_entry["sides"] and u_entry["sides"][side].get("face"):
                file = entry["sides"].get(side, {}).get("file") or u_entry["sides"][side]["file"]
                entry["sides"][side] = dict(u_entry["sides"][side], occurrence=occ_name, file=file)
        meta["joints"][jname] = entry
        doc.set_metadata(meta)
    return jname, entry


def _move_params(occ, translate=None, rotate=None):
    """occurrence.move parameters for placing an occurrence with optional translation and rotation."""
    def matrix(rows):
        if len(rows) == 16:
            rows = [rows[i * 4:(i + 1) * 4] for i in range(4)]
        mat = [[float(x) for x in r] for r in rows]
        if [len(r) for r in mat] != [4] * 4:
            raise ValueError("a rotate matrix has 4 rows of 4 numbers")
        if any(abs(mat[i][3]) > 1e-9 for i in range(3)) or abs(mat[3][3] - 1.0) > 1e-9:
            raise ValueError("a rotate matrix takes the translation in its last row, [x, y, z, 1], and its last column is 0, 0, 0, 1: "
                             "transpose it")
        if any(abs(g.dot(mat[i][:3], mat[j][:3]) - (i == j)) > 2e-3 for i in range(3) for j in range(3)) \
                or g.dot(g.cross(mat[0][:3], mat[1][:3]), mat[2][:3]) < 0:
            raise ValueError("a rotate matrix must be a pure rotation (no scale, no mirror)")
        return mat

    if translate is not None and (not isinstance(translate, (list, tuple)) or len(translate) != 3):
        raise ValueError(f"translate must be [x, y, z] in mm, got {translate!r}")
    params = {"occurrence": occ, "space": "local"}
    if not rotate:
        if translate:
            params["translate"] = list(translate)
        return params

    if isinstance(rotate, (list, tuple)) and len(rotate) in (4, 16):
        mat = matrix(rotate)
        if translate:
            mat[3][:3] = list(translate[:3])
        mp = g.move_params(mat)
        mp["occurrence"] = occ
        return mp

    if isinstance(rotate, dict):
        g.known_fields(rotate, ("matrix",) if "matrix" in rotate else ("axis", "angle", "origin"), "rotate")
        if "matrix" in rotate:
            mat = matrix(rotate["matrix"])
            if translate:
                mat[3][:3] = list(translate[:3])
            mp = g.move_params(mat)
            mp["occurrence"] = occ
            return mp
        axis = rotate.get("axis", [0, 0, 1])
        if "angle" not in rotate:
            raise ValueError("rotate needs an angle in degrees: {axis: [x, y, z], angle: deg, origin?: [x, y, z]}")
        angle = rotate["angle"]
        origin = rotate.get("origin")
    elif isinstance(rotate, (list, tuple)):
        axis = rotate[0]
        angle = rotate[1]
        origin = rotate[2] if len(rotate) > 2 else None
    else:
        raise ValueError(f"unsupported rotate specification: {rotate!r}")

    if translate:
        params["translate"] = list(translate)
    params["axis"] = list(axis)
    if isinstance(angle, (int, float)):
        params["angle"] = f"{angle} deg"
    else:
        params["angle"] = str(angle)
    if origin is not None:
        params["origin"] = list(origin)
    return params


def insert_all_or_nothing(ws, doc, part_path, **kw):
    """`insert`, with the assembly as before when a step after the insertion fails (#396)."""
    s = doc.session
    cp = s.cmd("edit.checkpoint").get("checkpoint")
    try:
        return insert(ws, doc, part_path, **kw)
    except Exception as e:
        if cp is not None:
            try:
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
            except Exception as undo:  # the session is gone: say both, the first is the cause
                raise SolidCraftError(f"{e} (the assembly could not be put back: {undo})") from e
        raise
    finally:
        if cp is not None:
            try:
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
            except Exception:
                pass  # tidying up must not hide why the insertion failed


def insert(ws, doc, part_path, name=None, translate=None, rotate=None, grounded=None, parent=None):
    """Place a part or subassembly file in an assembly. A subassembly becomes a parent component
    whose parts are linked underneath it and whose joints are recreated in the outer assembly.
    If grounded is None, the part or subassembly is grounded if the assembly has no components yet,
    otherwise left free."""
    s = doc.session
    p = ws._path(None, part_path)
    if not p.is_file():
        raise SolidCraftError(f"{p}: file not found")
    if same_file(p, doc.path):
        raise SolidCraftError(f"{p}: a design can't be linked into itself")
    _move_params(0, translate=translate, rotate=rotate)  # a wrong placement is refused before anything is inserted (#396)
    if grounded is None:
        comps = s.cmd("component.list").get("components", [])
        grounded = not any(c.get("parent") is not None for c in comps)
    if not _is_assembly(ws, p):
        params = {"path": str(p)}
        if name:
            params["name"] = name
        if translate and not rotate:
            params["translate"] = translate
        if parent:
            params["parent"] = parent
        r = _insert_design(s, params)
        occ = r.get("occurrence")
        if occ is not None and rotate:
            s.cmd("occurrence.move", _move_params(occ, translate=translate, rotate=rotate))
        if grounded and occ is not None:
            s.cmd("occurrence.ground", {"occurrence": occ, "grounded": True})
        return r
    return _insert_subassembly(ws, doc, p, name=name, translate=translate, rotate=rotate, grounded=grounded, parent=parent)


def _insert_design(s, params):
    """component.insert_design with the new occurrence left free. Since 0.25 SolidCraft grounds a
    design's first part when it is inserted; Mechvane grounds only on request (insert_part grounded)."""
    r = s.cmd("component.insert_design", params)
    if r.get("occurrence") is not None:
        s.cmd("occurrence.ground", {"occurrence": r["occurrence"], "grounded": False})
    return r


def _insert_subassembly(ws, doc, p, name=None, translate=None, rotate=None, grounded=None, parent=None):
    s = doc.session
    if grounded is None:
        comps = s.cmd("component.list").get("components", [])
        grounded = not any(c.get("parent") is not None for c in comps)
    reader = ws.reader(p)
    try:
        u_comps = {c["id"]: c for c in reader.cmd("component.list")["components"]}
        u_root = next(c for c in u_comps.values() if c["parent"] is None)
        u_links = {l["component"]: l for l in reader.cmd("component.links").get("links", [])}
        u_joints = reader.cmd("joint.list").get("joints", [])
        u_meta = files_on_disk(read_metadata(reader.cmd("document.metadata").get("metadata")), p.parent)
        u_occs = _occurrences(reader)
    finally:
        reader.close()

    sub_name = _unique_comp_name(s, name or u_root["name"] or p.stem)
    made = s.cmd("component.create", {"name": sub_name, "parent": parent or "root", "activate": False})
    sub_comp, sub_occ_id = made["component"], made["occurrence"]
    s.cmd("occurrence.ground", {"occurrence": sub_occ_id, "grounded": False})  # grounded on creation since 0.25
    if translate or rotate:
        s.cmd("occurrence.move", _move_params(sub_occ_id, translate=translate, rotate=rotate))
    if grounded:
        s.cmd("occurrence.ground", {"occurrence": sub_occ_id, "grounded": True})

    comp_map, occ_map = {}, {}

    def walk(u_parent, target_parent):
        for uo in u_parent.get("children", []):
            uc = u_comps[uo["component"]]
            if uo["component"] in u_links:
                link = u_links[uo["component"]]
                if uo["component"] in comp_map:
                    ins = s.cmd("occurrence.copy", {"component": comp_map[uo["component"]], "parent": target_parent})
                else:
                    cname = _unique_comp_name(s, uc["name"], prefix=sub_name)
                    ins = _insert_design(s, {"path": link["file"], "name": cname, "parent": target_parent})
                    comp_map[uo["component"]] = ins["component"]
                child_occ = ins["occurrence"]
                if not g.same_mat(uo["transform"], g.IDENTITY):
                    s.cmd("occurrence.move", dict(g.move_params(uo["transform"]), occurrence=child_occ))
                occ_map[uo["id"]] = child_occ
            elif uc.get("children"):
                cname = _unique_comp_name(s, uc["name"], prefix=sub_name)
                nested = s.cmd("component.create", {"name": cname, "parent": target_parent, "activate": False})
                s.cmd("occurrence.ground", {"occurrence": nested["occurrence"], "grounded": False})
                if not g.same_mat(uo["transform"], g.IDENTITY):
                    s.cmd("occurrence.move", dict(g.move_params(uo["transform"]), occurrence=nested["occurrence"]))
                occ_map[uo["id"]] = nested["occurrence"]
                walk(uc, nested["component"])

    walk(u_root, sub_comp)
    occs = _occurrences(s)
    t_sub = occs[sub_occ_id]["transform"]
    leaf_u_ids = [uid for uid, uo in u_occs.items() if uo["component"] in u_links and uid in occ_map]

    keep_grounded = set()
    if grounded and leaf_u_ids:
        keep_grounded = {uid for uid in leaf_u_ids if u_occs[uid]["grounded"]} or {leaf_u_ids[0]}
    for uid in keep_grounded:
        s.cmd("occurrence.ground", {"occurrence": occ_map[uid], "grounded": True})
    here = {u_occs[uid]["name"]: occs[occ_map[uid]] for uid in leaf_u_ids}
    joints_info, warned = {}, []
    if u_joints:
        u = SimpleNamespace(occs=u_occs, joints=u_joints, meta=u_meta, parts={n: uo for uo in u_occs.values() if (n := uo["name"]) in here})
        names, bad = _place_and_join(ws, doc, u, sub_name, here, {n: o["transform"] for n, o in here.items()}, [(j, j, None) for j in u_joints], {})
        made = {x["name"]: x for x in s.cmd("joint.list").get("joints", [])}
        joints_info = {j["name"]: _joint_record(names[j["name"]], j, u_occs, u_meta, made.get(names[j["name"]]))
                       for j in u_joints if j["name"] in names}
        for j, _, name in bad:
            if j["name"] in joints_info:
                joints_info[j["name"]]["retry"] = True
            warned.append({"joint": name or j["name"], "connection": None, "subassembly": sub_name, "status": "not_in_place",
                           "error": f"its parts do not lie to each other as in {p.name}"})

    occs = _occurrences(s)
    parts_info = {}
    for uid in leaf_u_ids:
        uo = u_occs[uid]
        top_o = occs[occ_map[uid]]
        parts_info[uo["name"]] = {
            "occurrence": top_o["name"],
            "component": top_o["component"],
            "file": u_links[uo["component"]]["file"],
            "transform": uo["transform"],
        }

    rel_path = os.path.relpath(p, doc.path.parent).replace("\\", "/")
    meta = doc.metadata()
    meta.setdefault("subassemblies", {})[sub_name] = {
        "component": sub_comp,
        "occurrence": occs[sub_occ_id]["name"],
        "file": str(p),
        "path": rel_path,
        "parts": parts_info,
        "joints": joints_info,
    }
    doc.set_metadata(meta)
    return {
        "component": sub_comp,
        "occurrence": sub_occ_id,
        "occurrence_name": occs[sub_occ_id]["name"],
        "name": sub_name,
        "kind": "subassembly",
        "path": rel_path,
        "parts": [v["occurrence"] for v in parts_info.values()],
        "joints": [v["name"] for v in joints_info.values()],
        **({"warnings": warned} if warned else {}),
    }


def _read_subassembly(ws, file, cache):
    """A subassembly's file as it is saved: components, links, joints, metadata, occurrences, and `outdated` (_outdated). Read once for
    all its copies (`cache`, for one update)."""
    file = file.resolve()
    if file in cache:
        return cache[file]
    reader = ws.reader(file)
    try:
        comps = {c["id"]: c for c in reader.cmd("component.list")["components"]}
        links = {l["component"]: l for l in reader.cmd("component.links").get("links", [])}
        meta = files_on_disk(read_metadata(reader.cmd("document.metadata").get("metadata")), file.parent)
        occs = _occurrences(reader)
        u = cache[file] = SimpleNamespace(comps=comps, links=links, meta=meta, occs=occs, joints=reader.cmd("joint.list").get("joints", []),
                                          parts={o["name"]: o for o in occs.values() if o["component"] in links}, outdated=[])
        u.outdated = _outdated(ws, file, reader, u, cache)
        return u
    finally:
        reader.close()


def _outdated(ws, file, reader, u, cache):
    """Why a subassembly's file does not show the present state itself: open with unsaved changes, bolted connections that no longer fit
    their plates, a subassembly in it that was changed since. An assembly above it can only take over what the file says (#485)."""
    from . import bolted
    out = []

    def say(why, do):
        out.append({"status": "subassembly_outdated", "file": str(file), "error": f"{file.name}: {why}; {do}, then update_links here"})

    live = next((d for d in ws.file_docs() if same_file(d.path, file) and not d.dead()), None)
    if live is not None and live.dirty():
        say(f"{live.name!r} is open with unsaved changes, which are not read", "save it")
    try:
        found = bolted.check_and_update_bolted_connections(ws, SimpleNamespace(session=reader, path=file, metadata=lambda: u.meta))
    except (OSError, ValueError, KeyError, SolidCraftError) as e:
        found = [{"id": "?", "status": "unknown", "error": f"could not be checked: {e}"}]
    for b in found:
        if b["status"] != "ok":
            say(f"bolted connection {b['id']!r} is {b['status']}" + (f" ({b['error']})" if b.get("error") else ""),
                "put that right in it and save it" if b["status"] == "hole_missing" else "run update_links with repair=true in it and save it")
    for name, info in (u.meta.get("subassemblies") or {}).items():
        if not Path(info.get("file") or "").is_file():
            continue  # named when that assembly is updated
        inner = _read_subassembly(ws, Path(info["file"]), cache)
        if _changed_since(info, inner):
            say(f"its subassembly {name!r} was changed since ({Path(info['file']).name})", "run update_links in it and save it")
        out += [x for x in inner.outdated if x not in out]
    return out


def _changed_since(info, u):
    """Whether a subassembly's file `u` has other parts, places or joints than an assembly recorded in `info`."""
    had = {n: (Path(p["file"]).resolve(), p["transform"]) for n, p in (info.get("parts") or {}).items()}
    now = {n: (Path(u.links[o["component"]]["file"]).resolve(), o["transform"]) for n, o in u.parts.items()}
    if now.keys() != had.keys() or any(now[n][0] != had[n][0] or not g.same_mat(now[n][1], had[n][1], tol=1e-4) for n in now):
        return True
    recs = info.get("joints") or {}
    # a joint without a record could not be made there: told by that assembly's own update
    return bool(recs.keys() - {j["name"] for j in u.joints}) or any(
        rec.get("retry") or not _same_state(rec, j, u.occs) or "at" in rec and not _same_marks(rec, _marks(j, u.occs, u.meta))
        for j in u.joints if (rec := recs.get(j["name"])))


def _same_marks(rec, marks):
    return rec["at"] == marks["at"] and rec.get("limits") == marks.get("limits")


def _find_parts(occs, old_parts):
    """{part: its occurrence here} for the recorded parts of a subassembly: by name, or by component when that was renamed here. Parts
    that are gone are left out."""
    by_name = {o["name"]: o for o in occs.values()}
    out = {n: by_name[p["occurrence"]] for n, p in old_parts.items() if p["occurrence"] in by_name}
    for n, p in old_parts.items():
        if n not in out:
            taken = {o["id"] for o in out.values()}
            of_comp = [o for o in occs.values() if o["component"] == p["component"]]
            if len(of_comp) == 1 and of_comp[0]["id"] not in taken:
                out[n] = of_comp[0]
    return {n: out[n] for n in old_parts if n in out}


def _file_place(occs, u, old_parts):
    """Where the subassembly's file stands in this assembly (outer joints may have moved it), read off a part that is still where the
    file has it, best a fixed one: a jointed one may have been driven here. None without a part of it."""
    here = [((n in u.parts and g.same_mat(u.parts[n]["transform"], p["transform"]), n in u.parts and u.parts[n]["grounded"]), p, o)
            for n, o in _find_parts(occs, old_parts).items() for p in (old_parts[n],)]
    if not here:
        return None
    _, p, o = max(here, key=lambda h: h[0])
    return g.mat_mul(o["transform"], g.invert_rigid(p["transform"]))


def _relative(occs, a, b):
    return g.mat_mul(g.invert_rigid(occs[a]["transform"]), occs[b]["transform"])


def _joint_changes(rec, j, u, meta, now, occ_ids, occs):
    """Whether joint `j` of the subassembly's file is another one than when this assembly took it over (`rec`)."""
    if rec.get("retry") or not _same_state(rec, j, u.occs):
        return True
    if "at" in rec:
        return not _same_marks(rec, _marks(j, u.occs, u.meta))
    # taken over by an earlier version, which did not notice a joint that sits elsewhere on its part: compare with what is here
    sides = (meta.get("joints") or {}).get(rec["name"], {}).get("sides", {})
    if any(sides.get(side, {}).get("face", face) != face for side, face in _joint_faces(j, u.meta).items()):
        return True
    a, b = occ_ids.get(j["a"]), occ_ids.get(j["b"])
    if now is None or now.get("suppressed") or _drive(rec, now)[1] or None in (a, b):
        return False
    if j["type"] == "rigid":
        return not g.same_mat(_relative(occs, a, b), _relative(u.occs, j["a"], j["b"]), tol=1e-3)
    here, there = _local_frames(now, occs), _local_frames(j, u.occs)
    return here.keys() != there.keys() or any(g.norm(g.sub(x, y)) > 1e-3 for side in here for x, y in zip(here[side], there[side]))


def _own_limits(rec, j):
    """Whether the file has the limits it had, so that those here stay."""
    limits = [v.get("limits") for v in j.get("values", [])]
    return "at" not in rec or rec.get("limits") == (_digest(limits) if any(limits) else None)


def _kept_here(j, rec, now):
    """`j`, which in the file only follows its parts, with what was driven or changed here since: values, offset, limits, suppressed."""
    values, offset = _drive(rec, now)
    out = dict(j, offset=j.get("offset", 0.0) + offset, suppressed=bool(now.get("suppressed")))
    if len(values) == len(j.get("values", [])):
        own_limits = _own_limits(rec, j)
        out["values"] = [dict(v, value=v["value"] + d, limits=n.get("limits") if own_limits else v.get("limits"))
                         for v, d, n in zip(j["values"], values, now["values"])]
    return out


def _rigid_groups(names, joints):
    """[{part names}] held together by rigid `joints` ([(name, name)])."""
    group = {n: {n} for n in names}
    for a, b in joints:
        if group[a] is not group[b]:
            group[a] |= group[b]
            for n in group[b]:
                group[n] = group[a]
    return list({id(x): x for x in group.values()}.values())


def _sync_subassemblies(ws, doc):
    """Bring the parts and joints of every subassembly to what its file says and read all linked parts again: ([report per subassembly],
    result of _update_component_links, motion links and studies that lost a joint). What was moved or driven in this assembly stays, unless
    its place or its joint is another one in the file. The assembly is as before when a step fails."""
    s = doc.session
    if not doc.metadata().get("subassemblies"):
        return [], _update_component_links(s), []
    cp = s.cmd("edit.checkpoint").get("checkpoint")
    try:
        return _sync_steps(ws, doc)
    except Exception as e:
        if cp is not None:
            try:
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
            except Exception as undo:  # the session is gone: say both, the first is the cause
                raise SolidCraftError(f"{e} (the assembly could not be put back: {undo})") from e
        raise
    finally:
        if cp is not None:
            try:
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
            except Exception:
                pass  # tidying up must not hide why the update failed


def _sync_steps(ws, doc):
    s = doc.session
    meta = doc.metadata()
    subs = meta["subassemblies"]
    comps = {c["id"]: c for c in s.cmd("component.list")["components"]}
    comps_by_name = {c["name"]: c for c in comps.values()}
    out, work, cache = [], [], {}
    meta_changed = upgraded = False
    motion = _motion(s)

    # Take away first what is no longer so, in all subassemblies: an old joint would pull parts back when the parts are read again.
    for sub_name, info in list(subs.items()):
        comp = comps.get(info.get("component")) or comps_by_name.get(sub_name)
        if comp is None:
            del subs[sub_name]
            meta_changed = True
            continue
        file = Path(info["file"])
        rep = {"subassembly": sub_name, "occurrence": info.get("occurrence"), "file": str(file), "status": "unchanged",
               "added": [], "removed": [], "moved": [], "replaced": []}
        out.append(rep)
        if not file.is_file():
            rep["status"] = "file_missing"
            rep["not_updated"] = [{"status": "file_missing", "file": str(file),
                                   "error": f"{file.name} of subassembly {sub_name!r} is not there: its parts stay as they were last read"}]
            continue
        w = SimpleNamespace(name=sub_name, info=info, comp=comp, rep=rep, u=_read_subassembly(ws, file, cache), problems=[], unmoved=[], touched=False)
        if w.u.outdated:
            rep["outdated"] = w.u.outdated
        _take_away(doc, w, meta)
        work.append(w)

    links_read = _update_component_links(s)
    for w in work:
        _bring_in(ws, doc, w)
        rep = w.rep
        if w.unmoved:
            rep["not_removed"] = w.unmoved
        if w.problems:
            rep["not_updated"] = w.problems
        meta_changed, upgraded = meta_changed or w.touched or bool(w.problems), upgraded or w.upgraded
        if w.problems or w.unmoved:
            rep["status"] = "incomplete"
        elif any(rep[k] for k in ("added", "removed", "moved", "replaced")) or w.joints_changed:
            rep["status"] = "updated"
    if meta_changed:
        fresh = doc.metadata()
        fresh["subassemblies"] = subs
        doc.set_metadata(fresh)
    elif upgraded:  # nothing changed, only what an earlier version recorded is kept in fewer words: no reason to fail
        fresh = doc.metadata()
        fresh["subassemblies"] = subs
        try:
            doc.set_metadata(fresh)
        except SolidCraftError:
            pass
    return out, links_read, _restore_motion(s, motion)


def _take_away(doc, w, meta):
    """Delete the joints and parts of a subassembly that its file no longer has like this; `w.todo` keeps the joints to make again:
    [(as in the file, as it is to be made here, name here)]."""
    s, u = doc.session, w.u
    old_parts, old_joints = w.info.setdefault("parts", {}), w.info.setdefault("joints", {})
    occs = _occurrences(s)
    top_joints = {x["name"]: x for x in s.cmd("joint.list").get("joints", [])}
    sub_occ = next((o for o in occs.values() if o["name"] == w.info.get("occurrence")), None) \
        or next((o for o in occs.values() if o["component"] == w.comp["id"]), None)
    w.t_file = _file_place(occs, u, old_parts) or (sub_occ["transform"] if sub_occ else g.IDENTITY)
    found = {n: None for n in old_parts} | _find_parts(occs, old_parts)
    for n, o in found.items():
        if o and o["name"] != old_parts[n]["occurrence"]:
            old_parts[n]["occurrence"], w.touched = o["name"], True  # renamed here
    w.replace = {n for n, p in old_parts.items() if found[n] and n in u.parts
                 and Path(u.links[u.parts[n]["component"]]["file"]).resolve() != Path(p["file"]).resolve()}
    occ_ids = {u.parts[n]["id"]: o["id"] for n, o in found.items() if o and n in u.parts}
    replaced_ids = {u.parts[n]["id"] for n in w.replace}
    in_file = {j["name"]: j for j in u.joints}
    w.todo, w.loose, w.new_values, w.file_limits, w.joints_changed, w.upgraded = [], set(), set(), set(), False, False

    for u_name in list(old_joints):
        rec, j = old_joints[u_name], in_file.get(u_name)
        now = top_joints.get(rec["name"])
        if j is not None:
            if not (_joint_changes(rec, j, u, meta, now, occ_ids, occs) or {j["a"], j["b"]} & replaced_ids):
                if "at" not in rec:
                    made = rec.get("made") or {"values": rec["state"].get("values", []), "offset": rec["state"].get("offset", 0.0)}
                    old_joints[u_name] = {"name": rec["name"], **_marks(j, u.occs, u.meta),
                                          **({"made": made} if made["values"] or made["offset"] else {})}
                    w.upgraded = True
                if now is None or now.get("suppressed") or _drive(rec, now)[1]:
                    w.loose.add(u_name)  # taken apart here by hand: it holds nothing
                continue
            if now is None and not rec.get("retry") and _same_state(rec, j, u.occs):
                w.loose.add(u_name)  # deleted here by hand, and in the file it only follows its parts
                continue
            # a joint that is another one in the file is taken from there as a whole, value and all (#462)
            follows = now is not None and _same_state(rec, j, u.occs)
            made = _kept_here(j, rec, now) if follows else j
            if made.get("suppressed") or (now and made.get("offset", 0.0) != j.get("offset", 0.0)):
                w.loose.add(u_name)
            if not follows:
                w.new_values.add(u_name)
            w.todo.append((j, made, rec["name"]))
            if not (follows and _own_limits(rec, j)):
                w.file_limits.add(u_name)
        if now is not None:
            # out of the way while the parts are read; one that keeps its type and values is changed afterwards, not made again
            stays = j is not None and now["type"] == j["type"] and not now.get("constraint") and len(now["values"]) == len(made.get("values", [])) \
                and all(abs(x["value"] - y["value"]) < 1e-6 for x, y in zip(now["values"], made["values"]))
            s.cmd("joint.edit" if stays else "joint.delete", {"joint": rec["name"], **({"suppressed": True} if stays else {})})
        forget(doc, rec["name"])
        if j is None:
            del old_joints[u_name]
        w.joints_changed = w.touched = True
    w.todo += [(j, j, None) for j in u.joints if j["name"] not in old_joints]

    for name in [n for n in old_parts if n not in u.parts]:
        p_old = old_parts.pop(name)
        try:
            if not found[name]:
                pass  # already deleted here by hand
            elif any(other["component"] == p_old["component"] for other in old_parts.values()):
                # another copy of the component stays: only this occurrence goes (#399)
                s.cmd("selection.delete", {"occurrences": [found[name]["id"]]})
            else:
                s.cmd("component.delete", {"component": p_old["component"]})
        except SolidCraftError as e:
            old_parts[name] = p_old  # still there: tried again by the next update
            w.unmoved.append({"part": p_old["occurrence"], "status": "not_removed", "error": str(e)})
            continue
        w.rep["removed"].append(p_old["occurrence"])
        w.touched = True


def _exchange_files(doc, w):
    """Link the parts that have another file in the subassembly now (a longer screw under the same name) to it. The part keeps its
    occurrence, its place and the joints of this assembly on it (#485)."""
    s, u, old_parts = doc.session, w.u, w.info["parts"]
    by_comp = {}
    for n in sorted(w.replace):
        by_comp.setdefault(old_parts[n]["component"], []).append(n)
    for comp, names in by_comp.items():
        files = {n: u.links[u.parts[n]["component"]]["file"] for n in old_parts if n in u.parts and old_parts[n]["component"] == comp}
        try:
            if len({Path(f).resolve() for f in files.values()}) == 1:
                r = s.cmd("component.relink", {"component": comp, "path": files[names[0]]})
                w.problems += [{"joint": x if isinstance(x, str) else (x.get("name") if isinstance(x, dict) else str(x)), "status": "joint_removed",
                                "error": f"SolidCraft dropped it when {old_parts[names[0]]['occurrence']} was linked to {Path(files[names[0]]).name}"}
                               for x in r.get("removed_joints") or []]
                for n in names:
                    old_parts[n]["file"] = files[n]
                    w.rep["replaced"].append(old_parts[n]["occurrence"])
            else:  # copies of one component that are different parts now: these get a component of their own
                occs = _occurrences(s)
                for n in names:
                    s.cmd("selection.delete", {"occurrences": [_find_parts(occs, old_parts)[n]["id"]]})
                    old_parts.pop(n)  # _bring_in inserts it again
        except SolidCraftError as e:
            w.problems += [{"part": old_parts[n]["occurrence"], "status": "not_replaced",
                            "error": f"still {Path(old_parts[n]['file']).name} instead of {Path(files[n]).name}: {e}"} for n in names if n in old_parts]
            continue
        w.touched = True


def _place_and_join(ws, doc, u, sub_name, here, target, todo, kept, still=(), file_limits=()):
    """Put the parts `target` {part: world transform} of a subassembly in their places and make the joints `todo` [(as in the file, as it is
    to be made here, name to take)], then look whether the parts lie to each other as in the file; what does not is made once more.
    `here`: {part: occurrence}, `kept`: {joint in the file: name here} of those that stay, `still`: which of them hold their parts as in
    the file. Returns ({joint in the file: name here}, the joints of `todo` and `still` whose parts are not in place)."""
    s = doc.session
    name_of = {uo["id"]: n for n, uo in u.parts.items()}
    between = {j["name"]: (name_of.get(j["a"]), name_of.get(j["b"])) for j in u.joints}

    now = _occurrences(s)
    stood = {n: now[o["id"]]["transform"] for n, o in here.items()}

    def place(goal):
        now = _occurrences(s)
        off = [n for n in goal if not g.same_mat(now[here[n]["id"]]["transform"], goal[n], tol=1e-7)]
        # the subassembly's other joints on these parts let go for the moment: they would pull the parts back one by one
        holds = {x["name"] for x in s.cmd("joint.list").get("joints", []) if not x.get("suppressed")}
        held = [kept[n] for n, ab in between.items() if n in kept and set(ab) & set(off) and kept[n] in holds]
        for name in held:
            s.cmd("joint.edit", {"joint": name, "suppressed": True})
        for n in off:
            o = _occurrences(s)[here[n]["id"]]
            t_parent = g.mat_mul(o["transform"], g.invert_rigid(o["local_transform"]))
            if o["grounded"]:
                s.cmd("occurrence.ground", {"occurrence": o["id"], "grounded": False})
            s.cmd("occurrence.move", dict(g.move_params(g.mat_mul(g.invert_rigid(t_parent), goal[n])), occurrence=o["id"]))
            if o["grounded"]:
                s.cmd("occurrence.ground", {"occurrence": o["id"], "grounded": True})
        return held

    def make(joints, held, exact=False):
        now = _occurrences(s)
        occ_map = {u.parts[n]["id"]: o["id"] for n, o in here.items()}
        free = [i for i in occ_map.values() if not now[i]["grounded"]]
        for i in free:
            s.cmd("occurrence.ground", {"occurrence": i, "grounded": True})
        now = _occurrences(s)
        for j, made, pref in joints:
            jname, _ = _recreate_sub_joint(ws, doc, made, u.meta, occ_map, now, u.occs, sub_name, preferred_name=pref,
                                           turn=_turn(j.get("values") or []), exact=exact, limits=j["name"] in file_limits)
            if jname:
                names[j["name"]] = jname
            elif pref in {x["name"] for x in s.cmd("joint.list").get("joints", [])}:
                s.cmd("joint.delete", {"joint": pref})  # it cannot be read from the file: no suppressed one stays behind
        for name in held:
            s.cmd("joint.edit", {"joint": name, "suppressed": False})
        for i in free:
            s.cmd("occurrence.ground", {"occurrence": i, "grounded": False})
        if joints or held or target:
            s.cmd("joint.solve")

    def wrong(joints):
        """The joints whose parts do not lie to each other as in the file, although nothing was driven here."""
        now, reads = _occurrences(s), {x["name"]: x for x in s.cmd("joint.list").get("joints", [])}
        bad = []
        for j, made, pref in joints:
            top = reads.get(names.get(j["name"]))
            a, b = (here[n]["id"] if n in here else None for n in between[j["name"]])
            if j.get("suppressed") or made.get("suppressed") or made.get("offset", 0.0) != j.get("offset", 0.0) or None in (a, b) \
                    or [v["value"] for v in made.get("values", [])] != [v["value"] for v in j.get("values", [])]:
                continue
            if top is None or not g.same_mat(_relative(now, a, b), _relative(u.occs, j["a"], j["b"]), tol=1e-3):
                bad.append((j, made, names.get(j["name"]) or pref))
        return bad

    names = dict(kept)
    make(todo, place(target))
    bad, goal = wrong(todo), {**stood, **target}
    now = _occurrences(s)
    # A face or circle here was not the one the file means: again from the frames alone. With nothing grounded the solver can turn a part
    # that was to stay instead: then the joint's own parts lie right to each other, but not to the rest.
    astray = todo and any(not g.same_mat(now[here[n]["id"]]["transform"], goal[n], tol=1e-3) for n in goal)
    if bad or astray:
        again = [(j, made, names.get(j["name"]) or pref) for j, made, pref in (todo if astray else bad)]  # over the first try, not beside it
        live = {x["name"] for x in s.cmd("joint.list").get("joints", [])}
        for j, _, _ in again:  # out of the way: solved wrong, they would pull the parts back
            if names.get(j["name"]) in live:
                s.cmd("joint.edit", {"joint": names[j["name"]], "suppressed": True})
        make(again, place(goal), exact=True)
        bad = wrong(todo)
    # joints kept as they are: their parts were placed too
    held_here = {n for n, ab in between.items() if n in kept and set(ab) & set(target)}
    return names, bad + wrong([(j, j, None) for j in u.joints if j["name"] in held_here and j["name"] in still])


def _bring_in(ws, doc, w):
    """Give a subassembly the parts, places and joints its file has now."""
    s, u = doc.session, w.u
    old_parts, old_joints = w.info["parts"], w.info["joints"]
    _exchange_files(doc, w)
    occs = _occurrences(s)
    w.t_file = _file_place(occs, u, old_parts) or w.t_file

    added = set()
    for name, uo in u.parts.items():
        if name in old_parts:
            continue
        link = u.links[uo["component"]]
        # beside the parts it stands with in the file: that can be a subassembly inside this one
        beside = next((o for n, o in _find_parts(occs, old_parts).items() if n in u.parts and u.parts[n]["parent"] == uo["parent"]), None)
        ins = _insert_design(s, {"path": link["file"], "name": _unique_comp_name(s, u.comps[uo["component"]]["name"], prefix=w.name),
                                 "parent": beside["parent"] if beside else w.comp["id"]})
        occs = _occurrences(s)
        o = occs[ins["occurrence"]]
        old_parts[name] = {"occurrence": o["name"], "component": o["component"], "file": link["file"], "transform": uo["transform"]}
        added.add(name)
        w.rep["replaced" if name in w.replace else "added"].append(o["name"])
    if added:
        w.touched = True

    here = {n: o for n, o in _find_parts(occs, old_parts).items() if n in u.parts}  # one that could not be removed belongs nowhere
    name_of = {uo["id"]: n for n, uo in u.parts.items()}
    moved = {n for n in here if n not in added and not g.same_mat(u.parts[n]["transform"], old_parts[n]["transform"])}
    w.rep["moved"] = [here[n]["name"] for n in here if n in moved]
    between = {j["name"]: (name_of.get(j["a"]), name_of.get(j["b"])) for j in u.joints}
    todo = {j["name"] for j, _, _ in w.todo}
    rigid = {n: ab for n, ab in between.items() if ab[0] in here and ab[1] in here and n not in w.loose
             and any(j["name"] == n and j["type"] == "rigid" and not j.get("suppressed") for j in u.joints)}

    # Where each part belongs: parts held together go with the one that did not change in the file, wherever it stands here.
    target = {}
    follows = {ab[1] for n, ab in rigid.items() if n in todo}
    for group in _rigid_groups(here, rigid.values()):
        stay = [n for n in group if n not in added | moved]
        ordered = sorted(stay or group - added, key=lambda n: (not u.parts[n]["grounded"], n in follows, list(here).index(n)))
        driven_new = any(set(between[n]) & group for n in w.new_values if n not in rigid)
        t = w.t_file
        if stay:
            t = g.mat_mul(here[ordered[0]]["transform"], g.invert_rigid(u.parts[ordered[0]]["transform"]))
        elif ordered and not driven_new:
            t = g.mat_mul(here[ordered[0]]["transform"], g.invert_rigid(old_parts[ordered[0]]["transform"]))
        remade = {n for name, ab in rigid.items() if name in todo for n in ab}
        for n in group & (added | moved | remade):
            target[n] = g.mat_mul(t, u.parts[n]["transform"])
    for n in moved:
        old_parts[n]["transform"], w.touched = u.parts[n]["transform"], True

    names, bad = _place_and_join(ws, doc, u, w.name, here, target, w.todo, {n: rec["name"] for n, rec in old_joints.items() if n not in todo},
                                 rigid.keys() - todo, w.file_limits)
    reads = {x["name"]: x for x in s.cmd("joint.list").get("joints", [])}
    for j, made, _ in w.todo:
        if j["name"] in names:
            old_joints[j["name"]] = _joint_record(names[j["name"]], j, u.occs, u.meta, reads.get(names[j["name"]]), made)
            w.joints_changed = w.touched = True
        else:
            old_joints.pop(j["name"], None)  # one of its parts is not here: tried again by the next update
    for j, _, name in bad:
        a, b = (here[n]["name"] for n in between[j["name"]])
        w.problems.append({"joint": names.get(j["name"]) or name or j["name"], "status": "not_in_place",
                           "error": f"{b} does not lie on {a} as in {Path(w.info['file']).name}: another joint of this assembly may hold it"})
        if j["name"] in old_joints:
            old_joints[j["name"]]["retry"] = True


def _create_params(s, joint, entry):
    """joint.create parameters for an adopted joint, read back from the joint as it is: each side
    picked where its frame sits (round ends as a circle pick, plane anchors as a face pick or point)."""
    live = next(j for j in s.cmd("joint.list").get("joints", []) if j["name"] == joint)
    occs = _occurrences(s)
    params = {"type": live["type"], "name": joint}
    for side in ("a", "b"):
        s_anchor = entry["sides"].get(side, {})
        if not live.get(f"frame_{side}"):  # its face is gone or cut in pieces: `repair` puts in the recorded place
            if s_anchor.get("kind") not in ("cylinder", "plane"):
                raise ValueError(f"{joint}: side {side} has lost its place and none is recorded (delete the joint and add it again)")
            params[side] = {"occurrence": s_anchor["occurrence"], "point": [0, 0, 0]}
            continue
        if s_anchor.get("kind") == "plane":
            off = s_anchor.get("offset")
            if off is not None and g.norm(off) > TOL:
                params[side] = {"occurrence": occs[live[side]]["name"], "point": live[f"frame_{side}"]["origin"],
                                "z": live[f"frame_{side}"]["z"]}
                continue
            key = "face"
        else:
            key = "circle"
        params[side] = {"occurrence": occs[live[side]]["name"], key: live[f"frame_{side}"]["origin"]}
    return params


def _missed(s, joint, places):
    """Whether a side of `joint` lies elsewhere on its part than `places` (side -> occurrence, point and z in part coordinates) has it."""
    now, frames = {o["name"]: o for o in _occurrences(s).values()}, _frames(s)[joint]
    for side, (occ, point, z) in places.items():
        _, origin, z_now = frames[side]
        if origin is None:
            return True
        o, d = _to_part(now[occ], origin, z_now)
        if g.norm(g.sub(o, point)) > TOL or g.dot(g.unit(d), z) < 1 - TOL:
            return True
    return False


def _along_other(frames, side, z):
    """Whether the other side of a joint points along `z`: then the parts still stand to each other as the joint had them."""
    other = frames["b" if side == "a" else "a"][2]
    return other is not None and g.dot(g.unit(other), g.unit(z)) > 1 - TOL


def repair(ws, doc, joint):
    """Put a moved joint back on its recorded part face (cylinders and planes): recreate the joint
    with that side picked on the named face, then record and check it again."""
    s = doc.session
    meta = doc.metadata()
    entry = meta.get("joints", {}).get(joint)
    if not entry:
        raise ValueError(f"{joint!r} is not recorded (add_joint or adopt_joint it first)")
    params = dict(entry["create"]) if "create" in entry else _create_params(s, joint, entry)
    occs, linked = {o["name"]: o for o in _occurrences(s).values()}, _links(s)
    frames = _frames(s)[joint]
    # Picks given in world coordinates went stale when the solver moved the parts: pick every
    # side again where its frame is now (for a round end that is its centre, which joint.create
    # takes as a circle pick).
    for side in ("a", "b"):
        if isinstance(params.get(side), dict):
            for key in ("face", "circle", "point"):
                if isinstance(params[side].get(key), list) and frames[side][1] is not None:
                    params[side] = dict(params[side], **{key: frames[side][1]})
    repair_warnings = []
    live = next(j for j in s.cmd("joint.list").get("joints", []) if j["name"] == joint)
    spare = {}  # side -> its place by point and direction, for when a circle or face cannot be picked or lands elsewhere
    turned = {}  # side -> its z, where the joint still points along it: the parts are turned about it as they should be
    for side, anchor in entry["sides"].items():
        if anchor["kind"] not in ("cylinder", "plane"):
            _, origin, z = frames[side]
            given = params.get(side)
            if origin is not None and not live.get("constraint") and (given in occs if isinstance(given, str) else
                                                                      isinstance(given, dict) and "point" in given):
                params[side] = {"occurrence": anchor["occurrence"], "point": origin, "z": z}  # in the air: where its part has it now
                turned[side] = z
            continue
        file = _file_of(anchor, occs, linked)
        if not Path(file).is_file():
            raise FileNotFoundError(f"{joint}: file {file} not found")
        reader = ws.reader(file)
        try:
            faces = _part_faces(reader)
        finally:
            reader.close()
        named = _named(faces, anchor["face"])
        if not named:
            raise ValueError(f"{joint}: face {anchor['face']} is gone from {file}")
        if anchor["kind"] == "cylinder":
            c = named[0]["cylinder"]
            # The recorded end of the named round face: its centre on the axis.
            local = _wanted(anchor, named, faces)[0] or g.add(c["origin"], g.scale(g.unit(c["axis"]), anchor["axial"]))
            world = g.apply_point(occs[anchor["occurrence"]]["transform"], local)
            side_params = {k: v for k, v in params[side].items() if k not in ("face", "circle", "point", "z", "x")} \
                if isinstance(params[side], dict) else {}
            picked = isinstance(params[side], dict) and "point" not in params[side]
            if live.get("constraint"):
                side_params.update({"occurrence": anchor["occurrence"], "circle": world})
            else:
                world_z = g.unit(g.apply_dir(occs[anchor["occurrence"]]["transform"], c["axis"]))
                _, origin, z = frames[side]
                on_axis = origin is not None and _on_cylinder(named[0], *_to_part(occs[anchor["occurrence"]], origin, z))
                if g.dot(z, world_z) < 0 if on_axis else anchor.get("reversed"):
                    world_z = g.scale(world_z, -1)
                if origin is not None and g.dot(world_z, z) > 1 - TOL or origin is None and _along_other(frames, side, world_z):
                    turned[side] = world_z if origin is None else z
                exact = {"occurrence": anchor["occurrence"], "point": world, "z": world_z}
                if picked:  # an as-built joint may lie beyond the end of this part's hole, where there is no circle to pick (#462)
                    spare[side] = {**side_params, **exact}
                    exact = {"occurrence": anchor["occurrence"], "circle": world}
                side_params.update(exact)
            params[side] = side_params
        elif anchor["kind"] == "plane":
            f = named[0]
            n = g.unit(f["plane_normal"])
            c = f["centroid"]
            has_offset = anchor.get("offset") is not None
            want, _ = _wanted(anchor, named, faces)
            if want is not None:
                local = want
            elif has_offset:
                off = anchor["offset"]
                off_proj = g.sub(off, g.scale(n, g.dot(off, n)))
                local = g.add(c, off_proj)
            else:
                local = c
                msg = f"{joint}: legacy plane anchor has no offset, repairing at centroid"
                repair_warnings.append({"joint": joint, "side": side, "warning": msg, "status": "repaired_at_centroid"})
                warnings.warn(msg, UserWarning, stacklevel=2)
            world = g.apply_point(occs[anchor["occurrence"]]["transform"], local)
            world_z = g.apply_dir(occs[anchor["occurrence"]]["transform"], n)
            # The joint keeps its flip, offset and values, so its z has to keep its sense too: as the frame has it while it still lies in
            # the named face, else as recorded.
            _, origin, z = frames[side]
            on_face = origin is not None and _on_plane(f, *_to_part(occs[anchor["occurrence"]], origin, z))
            inward = not live.get("constraint") and (g.dot(z, world_z) < 0 if on_face else bool(anchor.get("inward")))
            if inward:
                world_z = g.scale(world_z, -1)
            if origin is not None and g.dot(g.unit(world_z), z) > 1 - TOL or origin is None and _along_other(frames, side, world_z):
                turned[side] = world_z if origin is None else z
            side_params = {k: v for k, v in params[side].items() if k not in ("face", "circle", "point", "z", "x")} \
                if isinstance(params[side], dict) else {}
            if inward or has_offset and g.norm(anchor["offset"]) > TOL:
                side_params.update({"occurrence": anchor["occurrence"], "point": world, "z": world_z})
            elif isinstance(params.get(side), dict) and "point" in params[side]:
                side_params.update({"occurrence": anchor["occurrence"], "point": world, "z": world_z})
            else:
                if not live.get("constraint"):
                    spare[side] = {**side_params, "occurrence": anchor["occurrence"], "point": world, "z": world_z}
                side_params.update({"occurrence": anchor["occurrence"], "face": world})
            params[side] = side_params
    def with_directions(params):
        """Parts turned against each other about the joint's axis stay so."""
        if live["type"] not in TURNING or live.get("constraint") or len(turned) < 2 or params.get("angle") not in (None, 0):
            return params
        along = _x_directions(turned["a"], _turn(live.get("values") or []))
        return {**params, **{side: {**params[side], "x": along[side]} for side in ("a", "b")}}

    # Settings changed with joint.edit after add_joint live only in the joint: carry them over.
    params.update({k: live[k] for k in ("flip", "offset", "angle") if k in live})
    if any(v.get("limits") is not None for v in live.get("values", [])):
        params["limits"] = [v.get("limits") for v in live["values"]]
    if live.get("values"):
        params["values"] = [v["value"] for v in live["values"]]
    if live.get("constraint"):
        # An assembly constraint (#88): recreate it by its rule. The joint's flip is set afterwards with
        # joint.edit, since assembly.constraint.create's flip counts from the rule's default facing (for flush
        # the opposite of the joint's).
        cparams = {"type": live["constraint"], "a": params["a"], "b": params["b"], "name": joint}
        # The rule's gap and angle: the expression the constraint keeps, else what Mechvane recorded (an angle
        # is not in joint.list). The joint's own offset is the rule's gap only for the plane rules; for tangent
        # it includes the radius.
        expr = live.get("expressions") or {}
        stored = entry.get("create") or {}
        for k in ("offset", "angle"):
            if expr.get(k) is not None:
                cparams[k] = expr[k]
            elif stored.get(k) is not None:
                cparams[k] = stored[k]
            elif k == "offset" and live["constraint"] in ("mate", "flush", "distance") and live.get(k) is not None:
                cparams[k] = live[k]
        # delete and create as one: a refused create must not lose the constraint
        motion = _motion(s)
        cp = s.cmd("edit.checkpoint").get("checkpoint")
        try:
            s.cmd("joint.delete", {"joint": joint})
            s.cmd("assembly.constraint.create", cparams)
            now = next(j for j in s.cmd("joint.list").get("joints", []) if j["name"] == joint)
            if bool(now.get("flip")) != bool(live.get("flip")):  # from the start, a joint.edit would turn the part over (#462)
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "keep": True})  # the part where it was, not where the first try put it
                s.cmd("joint.delete", {"joint": joint})
                s.cmd("assembly.constraint.create", dict(cparams, flip=True))
                now = next(j for j in s.cmd("joint.list").get("joints", []) if j["name"] == joint)
                if bool(now.get("flip")) != bool(live.get("flip")):
                    s.cmd("joint.edit", {"joint": joint, "flip": bool(live.get("flip"))})
            if live.get("suppressed"):
                s.cmd("joint.edit", {"joint": joint, "suppressed": True})
            repair_warnings += _restore_motion(s, motion)
        except Exception:
            if cp is not None:
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
            raise
        if cp is not None:
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
        record(ws, doc, joint, dict(cparams, constraint=True))
        res = [r for r in check(ws, doc) if r["joint"] == joint]
        if repair_warnings:
            for r in res:
                r["warnings"] = repair_warnings
        return res
    # Where each picked side has to lie on its part: compared after the joint was made, which moves the parts (#474).
    places = {side: (sp["occurrence"], *_to_part(occs[sp["occurrence"]], sp["point"], g.unit(sp["z"]))) for side, sp in spare.items()}
    # both changes as one: a refused one must leave the joint as it was (#395)
    cp = s.cmd("edit.checkpoint").get("checkpoint")
    try:
        try:
            made = with_directions(params)
            _change_joint(s, joint, made, suppressed=False)  # its values, limits and motion links stay
            missed = _missed(s, joint, places)
        except SolidCraftError:
            if not spare:
                raise
            missed = True
        if missed and any(link.get("changed") for c, link in _links(s).items() if c in {occs[sp["occurrence"]]["component"] for sp in spare.values()}):
            raise SolidCraftError("a part file is newer than the part shown here")  # a place read from the file would be in the air
        if missed:  # the pick took another rim, the face's centroid or the other direction: say the place outright (#474)
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "keep": True})
            made = with_directions({**params, **spare})
            _change_joint(s, joint, made, suppressed=False)
        params = made
        if live.get("suppressed"):
            s.cmd("joint.edit", {"joint": joint, "suppressed": True})
    except Exception as e:
        if cp is not None:
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
        raise ValueError(f"joint {joint!r} could not be repaired and is unchanged: {e} (when a part file changed, call update_links "
                         "first: the assembly may still show the old part)") from e
    if cp is not None:
        s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
    record(ws, doc, joint, params)
    res = [r for r in check(ws, doc) if r["joint"] == joint]
    if repair_warnings:
        for r in res:
            r["warnings"] = repair_warnings
    return res


def _update_component_links(s):
    """Run component.update_links; returns (result, blocked).

    From SolidCraft 0.40 to 0.47 the call refuses the whole assembly when one linked design cannot be read (for example it
    has a feature that fails). Then every linked component is updated on its own: the readable ones are updated, the
    others keep their old bodies and come back in `blocked` ({component, name, error, feature, occurrences}). From 0.50 the
    call answers with `failed` instead; the same list is built from it.
    """
    try:
        r = s.cmd("component.update_links")
    except SolidCraftError as first:
        if "component.update_links" not in str(first):
            raise
        comps = [c for c in s.cmd("component.list")["components"] if c.get("id") not in (0, None)]
        updated, blocked = [], []
        for c in comps:
            try:
                r = s.cmd("component.update_links", {"components": [c["id"]]})
                updated += r.get("updated") or []
            except SolidCraftError as e:
                text = str(e)
                if "is not linked" in text or "not a linked" in text:
                    continue  # a component built inside the assembly: nothing to read again
                feature = re.search(r"feature that fails \(([^:)]+)", text)
                blocked.append({"component": c["id"], "name": c.get("name"), "error": text,
                                "feature": feature.group(1) if feature else None,
                                "occurrences": [o["name"] for o in c.get("occurrences", []) if o.get("name")]})
        if not blocked:
            raise first  # the per-component calls all worked: the refusal came from something else
        return {"updated": updated, "blocked": [{k: b[k] for k in ("component", "name", "error")} for b in blocked]}, blocked
    # From SolidCraft 0.50 (measured on 0.50 and 0.52) the call is no longer refused: it updates what it can and lists the
    # rest under `failed` (a design that fails, cannot be read, or a missing importer): all of them stay on their old bodies
    failed = r.get("failed") if isinstance(r, dict) else None
    if not failed:
        return r, []
    comps = {c["id"]: c for c in s.cmd("component.list")["components"]}
    blocked = []
    for f in failed:
        text = f.get("error") or ""
        if "is not linked" in text or "not a linked" in text:
            continue
        c = comps.get(f.get("component")) or {}
        feature = re.search(r"feature that fails \(([^:)]+)", text)
        blocked.append({"component": f.get("component"), "name": f.get("name") or c.get("name"), "error": text,
                        "feature": feature.group(1) if feature else None,
                        "occurrences": [o["name"] for o in c.get("occurrences", []) if o.get("name")]})
    return r, blocked


def update_links_message(checked_joints: list[str], moved_joints: list[str], repaired: list[dict],
                         updated_comps: list[str], warnings: list[dict]) -> str:
    """One line on what update_links did: joints checked, moved, repaired, needing attention, parts not updated."""
    n_checked = len(checked_joints)
    parts = [f"{n_checked} joint{'s' if n_checked != 1 else ''} checked"]
    if moved_joints:
        parts.append(f"moved: {', '.join(moved_joints)}")
    if repaired:
        ok_rep = [r["joint"] for r in repaired if r.get("status") != "failed"]
        bad_rep = [r["joint"] for r in repaired if r.get("status") == "failed"]
        if ok_rep:
            parts.append(f"repaired: {', '.join(ok_rep)}")
        if bad_rep:
            parts.append(f"repair failed: {', '.join(bad_rep)}")
    other_warn = sorted({w["joint"] for w in warnings if w.get("joint") and w.get("status") not in ("moved", "origin_lost")})
    if other_warn:
        parts.append(f"attention: {', '.join(other_warn)}")
    blocked = [w for w in warnings if w.get("status") == "link_blocked"]
    if blocked:
        # SolidCraft refused to read these parts again (a feature fails): their old bodies stay in the assembly
        names = ", ".join(f"{w['component']}" + (f" ({w['feature']} fails)" if w.get("feature") else "") for w in blocked)
        parts.append(f"not updated: {names}")
    if updated_comps:
        parts.append(f"updated {', '.join(updated_comps)}")
    return "; ".join(parts)


def in_place(ws, doc) -> set[str]:
    """The recorded joints of which every side lies where it was recorded."""
    report = check(ws, doc)
    return {r["joint"] for r in report} - {r["joint"] for r in report if r["status"] != "ok"}


def update_links(ws, doc, repair_moved=False, drilled=()):
    """Sync subassemblies and update linked parts, then check every recorded joint (and repair moved ones if asked).
    `drilled` names joints that were `in_place` before parts got or lost holes: that moves the centroid of a face a joint is recorded
    against, but neither the face nor the parts, so if it still lies in its own face the joint stays and is recorded again (#459).
    After joints, checks bolted connections against their anchors and repairs moved ones if asked."""
    subs, (result, blocked), lost = _sync_subassemblies(ws, doc)
    blocked_occs = {o for b in blocked for o in b["occurrences"]}
    report = check(ws, doc)
    repaired = []
    repair_warnings = []
    if repair_moved:
        doc_sides, rerecorded = {n: e.get("sides", {}) for n, e in doc.metadata().get("joints", {}).items()}, False
        for joint in sorted({r["joint"] for r in report if r["status"] in ("moved", "origin_lost")}):
            if any(r["joint"] == joint and r.get("occurrence") in blocked_occs for r in report):
                # the part was not read again: its bodies are stale, so repairing against its file would guess
                repaired.append({"joint": joint, "status": "failed", "error": "part not updated (link_blocked)"})
                continue
            sides = doc_sides.get(joint, {})
            off = [r for r in report if r["joint"] == joint and r["status"] != "ok"]
            if joint in drilled and all(r["status"] == "moved" and sides[r["side"]]["kind"] == "plane" and r["now_on"]
                               and _base(r["now_on"]) == _base(r["face"]) for r in off):
                record(ws, doc, joint)
                rerecorded = True
                continue
            try:
                after = repair(ws, doc, joint)
                w = [item["warnings"] for item in after if "warnings" in item]
                flat_w = [x for sub in w for x in sub]
                st = after[0]["status"] if after else "ok"
                repaired_item = {"joint": joint, "status": st, "after": after}
                if flat_w:
                    repaired_item["warnings"] = flat_w
                    repair_warnings.extend(flat_w)
                repaired.append(repaired_item)
            except Exception as e:
                repaired.append({"joint": joint, "status": "failed", "error": str(e)})
        if repaired or rerecorded:
            report = check(ws, doc)

    # Bolted connections check (and repair if repair_moved)
    from . import bolted
    bolted_report = bolted.check_and_update_bolted_connections(ws, doc, repair=repair_moved and not blocked)
    if any(b.get("status") == "moved_repaired" for b in bolted_report):
        report = check(ws, doc)

    bolted_warnings = [
        {"joint": None, "connection": b["id"], "status": b["status"], "shifted_by": b.get("shifted_by"),
         **{k: b[k] for k in ("displaced", "error") if b.get(k)}}
        for b in bolted_report if b.get("status") not in ("ok", "moved_repaired")
    ]

    blocked_warnings = [
        {"joint": None, "connection": None, "status": "link_blocked", "component": b["name"], "feature": b["feature"],
         "error": b["error"]}
        for b in blocked
    ]
    left = [{"joint": None, "connection": None, "subassembly": sub["subassembly"], **n} for sub in subs
            for key in ("not_removed", "not_updated", "outdated") for n in sub.get(key, ())]
    left += [{"connection": None, **x} for x in lost]
    all_warnings = ([r for r in report if r["status"] not in ("ok", "unverifiable")] + repair_warnings + bolted_warnings
                    + blocked_warnings + left)
    return {"update": result, "subassemblies": subs, "joints": report, "repaired": repaired,
            "bolted_connections": bolted_report, "warnings": all_warnings}


__all__ = ["insert", "record", "forget", "check", "repair", "update_links", "resolve_occurrences", "METADATA_KEY"]
