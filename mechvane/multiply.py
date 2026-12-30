"""Put a placed part, with its joint, on every equal place of the part it is joined to (#464).

SolidCraft copies an occurrence (`occurrence.copy`) and patterns components, but neither finds the holes nor copies a joint. Here
the round holes and studs of the part are compared by what they look like from the template's side, the free ones get a copy with
a joint of its own that keeps every setting, and the joints are recorded so that update_links and check_joints follow them. All
places have the template's direction, so a copy is the template moved, never turned.
"""

import math

from . import geometry as g, interference, links, query
from .solidcraft import SolidCraftError

TOL = 5e-3  # mm: two lengths are the same
SAME_AXIS = 1e-3  # mm between the axes of the faces of one hole
SKIN = 0.01  # mm next to a face, to ask on which side the material is
DEPTH = 0.05  # mm under a part's surface: what is there in another part is no contact but a collision
POSE = 1e-5  # what a part may differ from its expected place (rounding of the joint solver)


def _rounds(faces: list[dict], edges: list[dict]) -> list[dict]:
    """The cylinders and cones of one body, faces of the same round together: {kind, axis, o, r, lo, hi, faces, ...}. `lo` and
    `hi` count along `axis` from `o`; one `axis` and `o` for everything on a line."""
    lines, out = [], []
    for f in faces:
        c = f.get("cylinder") or f.get("cone")
        o = c and (c.get("origin") or c.get("apex"))
        if not o or not f.get("centroid"):
            continue
        rim = [p for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e["start"], e["mid"], e["end"])]
        if not rim:
            continue
        line = next((x for x in lines if g.parallel(x[1], c["axis"], 1e-4) and g.dist_to_line(o, *x) < SAME_AXIS), None)
        if line is None:
            line = (o, g.unit(c["axis"]))
            lines.append(line)
        at = [g.dot(g.sub(p, line[0]), line[1]) for p in rim]
        lo, hi = min(at), max(at)
        # a cone has the radius of its rims, a cylinder one along its length
        ends = [c["radius"]] * 2 if f.get("cylinder") else [max(g.dist_to_line(p, *line) for p, t in zip(rim, at) if abs(t - e) < TOL) for e in (lo, hi)]
        out.append({"kind": "cylinder" if f.get("cylinder") else "cone", "o": line[0], "axis": line[1], "r": ends, "lo": lo, "hi": hi,
                    "area": f["area"], "centroid": f["centroid"], "point": f["point"], "faces": [f["name"]]})
    merged = []
    for s in sorted(out, key=lambda s: s["lo"]):
        same = next((m for m in merged if m["o"] is s["o"] and m["kind"] == s["kind"] and s["lo"] <= m["hi"] + SAME_AXIS
                     and (m["kind"] == "cylinder" and abs(m["r"][0] - s["r"][0]) < SAME_AXIS
                          or abs(m["lo"] - s["lo"]) < TOL and abs(m["hi"] - s["hi"]) < TOL)), None)
        if same:
            a = same["area"] + s["area"]
            same["centroid"] = [(x * same["area"] + y * s["area"]) / a for x, y in zip(same["centroid"], s["centroid"])]
            same.update(area=a, hi=max(same["hi"], s["hi"]), faces=same["faces"] + s["faces"])
        else:
            merged.append(s)
    return merged


def _on_axis(p: dict, t: float) -> list[float]:
    return g.add(p["o"], g.scale(p["axis"], t))


def places(faces: list[dict], edges: list[dict], inside, threads=()) -> list[dict]:
    """The round holes and studs of one body: {sense, o, axis, lo, hi, steps, closed, thread, faces}. A counterbore or countersink and
    its hole are one place, so are the steps of a stud. `inside(points)` says for each point whether it is in the material."""
    rounds = _rounds(faces, edges)
    probes = []
    for s in rounds:
        out = g.sub(s["point"], _on_axis(s, g.dot(g.sub(s["point"], s["o"]), s["axis"])))
        u, r = g.unit(out), g.norm(out)
        d = min(SKIN, r / 4)
        probes += [g.add(s["point"], g.scale(u, k)) for k in (d, -d)]
    sides = inside(probes) if probes else []
    out = []
    for i, s in enumerate(rounds):
        around, within = sides[2 * i], sides[2 * i + 1]
        # the rounded end of a slot or a notch does not go round
        if around == within or g.dist_to_line(s["centroid"], s["o"], s["axis"]) > 0.3 * max(s["r"]):
            continue
        sense = "hole" if around else "stud"
        p = next((p for p in out if p["sense"] == sense and p["o"] is s["o"] and s["lo"] <= p["hi"] + SAME_AXIS), None)
        if p is None:
            p = {"sense": sense, "o": s["o"], "axis": s["axis"], "lo": s["lo"], "hi": s["hi"], "steps": [], "faces": []}
            out.append(p)
        p["steps"].append(s)
        p["faces"] += s["faces"]
        p["hi"] = max(p["hi"], s["hi"])
    out = [p for p in out if any(s["kind"] == "cylinder" for s in p["steps"])]
    ends = inside([_on_axis(p, t) for p in out for t in (p["lo"] - SKIN, p["hi"] + SKIN)]) if out else []
    for i, p in enumerate(out):
        p["closed"] = (ends[2 * i], ends[2 * i + 1])
        p["thread"] = sorted({str(t.get("designation")) + (" left" if t.get("hand") == "left" else "") for t in threads
                              if g.parallel(t["axis"], p["axis"], 1e-3) and g.dist_to_line(t["axis_point"], p["o"], p["axis"]) < 0.05
                              and any(abs(t["radius"] - s["r"][0]) < 0.05 for s in p["steps"])
                              and _overlap(p, t)})
    return out


def _overlap(p: dict, t: dict) -> bool:
    a, b = (g.dot(g.sub(g.add(t["axis_point"], g.scale(g.unit(t["axis"]), t[k])), p["o"]), p["axis"]) for k in ("start", "end"))
    return min(max(a, b), p["hi"]) - max(min(a, b), p["lo"]) > SKIN


def _seen(p: dict, d: list[float]) -> dict:
    """The place `p` looked at along `d`: its near end `start`, and its steps and ends from there."""
    flip = g.dot(p["axis"], d) < 0
    start = _on_axis(p, p["hi"] if flip else p["lo"])

    def step(s):
        lo, hi, r = (p["hi"] - s["hi"], p["hi"] - s["lo"], s["r"][::-1]) if flip else (s["lo"] - p["lo"], s["hi"] - p["lo"], s["r"])
        # the centroid shows a keyway or a cross hole, and to which side it is
        off = g.sub(s["centroid"], start)
        return s["kind"], [lo, hi, *r, g.dot(off, d), *g.sub(off, g.scale(d, g.dot(off, d)))], s["area"]
    return {"start": start, "steps": sorted(map(step, p["steps"]), key=lambda s: (s[0], [round(x, 2) for x in s[1][:4]])),
            "closed": p["closed"][::-1] if flip else p["closed"]}


def difference(a: dict, b: dict, d: list[float]) -> str | None:
    """What keeps the place `b` from being the same as `a` along `d`; None when it is the same."""
    if not g.parallel(b["axis"], d, 1e-4):
        return "another direction"

    def equal(x, y, turned=False):
        if turned:  # how a part turned over lies around the axis is open: only how far off it the centroid is
            x, y = ({**z, "steps": [(k, [*p[:5], g.norm(p[5:])], s) for k, p, s in z["steps"]]} for z in (x, y))
        return (x["closed"] == y["closed"] and len(x["steps"]) == len(y["steps"])
                and all(k == m and all(abs(u - v) < TOL for u, v in zip(p, q)) and abs(s - t) <= 1e-3 * s
                        for (k, p, s), (m, q, t) in zip(x["steps"], y["steps"])))
    here, there = _seen(a, d), _seen(b, d)
    if a["thread"] != b["thread"]:
        return f"thread: {', '.join(b['thread']) or 'none'}"
    if equal(here, there):
        return None
    if equal(here, _seen(b, g.scale(d, -1)), turned=True):
        return "opposite direction"
    if here["closed"] != there["closed"] and a["sense"] == "hole":
        return "through hole" if not any(there["closed"]) else "blind hole" if not any(here["closed"]) else "opposite direction"
    if abs((a["hi"] - a["lo"]) - (b["hi"] - b["lo"])) >= TOL:
        return f"length {b['hi'] - b['lo']:.4g} mm"
    return "another shape (steps, chamfers or cuts)"


def _samples(p: dict) -> list[list[float]]:
    """Points where a part that sits in the hole or on the stud has material."""
    u = g.unit(g.cross(p["axis"], [1.0, 0, 0] if abs(p["axis"][0]) < 0.9 else [0, 1.0, 0]))
    v = g.cross(p["axis"], u)
    out = []
    for s in p["steps"]:
        if s["kind"] != "cylinder":
            continue
        length = s["hi"] - s["lo"]
        n = max(4, min(40, math.ceil(length)))  # about every mm: a short bush is met too
        for i in range(n + 1):
            c = _on_axis(p, s["lo"] + length * (0.02 + 0.96 * i / n))
            if p["sense"] == "hole":
                out.append(c)
            for k in (0.5, 0.8, 0.97) if p["sense"] == "hole" else (1.03, 1.1, 1.25):
                out += [g.add(c, g.scale(g.add(g.scale(u, math.cos(a)), g.scale(v, math.sin(a))), k * s["r"][0]))
                        for a in (i * math.pi / 4 for i in range(8))]
    return out


class _Bodies:
    """The bodies of the assembly where they stand: which of them has material at one of some points."""

    def __init__(self, s):
        self.s = s
        self.boxes = {b["name"]: b.get("bbox") for b in s.cmd("document.inspect", {"measure": True}).get("bodies", [])}
        self.all = [(b["world_name"], b["occurrence"]) for b in query._placed_bodies(s)]
        self.not_checked = set()

    def at(self, points: list, only: str | None = None) -> set[str]:
        out = set()
        for body, occ in self.all:
            if occ in out or only is not None and occ != only:
                continue
            box = self.boxes.get(body)
            near = [p for p in points if not box or all(lo <= x <= hi for lo, x, hi in zip(box["min"], p, box["max"]))]
            try:
                if near and "inside" in g._classes(self.s, body, near):
                    out.add(occ)
            except SolidCraftError:  # a mesh body
                self.not_checked.add(occ)
        return out


def _own_points(s, occ: dict) -> list[list[float]]:
    """Points in the material of a part, one under each face: where a copy would run into something."""
    out = []
    for b in query._placed_bodies(s):
        if b["occurrence"] != occ["path"]:
            continue
        points = []
        for f in query._fetch_faces_and_edges(s, b)[0]:
            c = f.get("cylinder") or f.get("cone")
            if f.get("plane_normal") and not c:  # a narrow piece of a round has one too
                n = g.unit(f["plane_normal"])
            elif c and f.get("point"):
                o, axis = c.get("origin") or c["apex"], g.unit(c["axis"])
                n = g.unit(g.sub(f["point"], g.add(o, g.scale(axis, g.dot(g.sub(f["point"], o), axis)))))
            else:
                continue
            points += [g.add(f["point"], g.scale(n, k)) for k in (-DEPTH, DEPTH)]
        try:
            out += [p for p, c in zip(points, g._classes(s, b["world_name"], points)) if c == "inside"]
        except SolidCraftError as e:
            raise ValueError(f"{occ['name']} can't be copied: SolidCraft does not tell where its material is ({e})") from e
    return out


class _Readers:
    """`links.record` and `links.check` open a part file for every joint side; the copies share the last two
    (a session takes some hundred MB, so no more stay open)."""

    def __init__(self, ws):
        self.ws, self.open = ws, {}

    def reader(self, path):
        if path in self.open:
            self.open[path] = self.open.pop(path)  # the last used at the end
        else:
            while len(self.open) > 1:
                self.open.pop(next(iter(self.open))).close()
            self.open[path] = self.ws.reader(path)
        return _Shared(self.open[path])

    def close(self):
        for r in self.open.values():
            r.close()


class _Shared:
    def __init__(self, reader):
        self.cmd, self.tool = reader.cmd, reader.tool

    def close(self):
        pass


def _occurrence(doc, occs: dict, comps: dict, name: str, what: str) -> dict:
    found = [o for o in occs.values() if name in (o["name"], o["path"])]
    if len(found) != 1:
        raise ValueError(f"{len(found) or 'no'} occurrence{'s' if found else ''} {name!r} in {doc.name!r}; there are: "
                         f"{query._names(o['path'] for o in occs.values())}")
    o = found[0]
    if o["parent"] != 0:
        raise ValueError(f"{what} {o['path']} is inside a subassembly: open that assembly and multiply the part there")
    if comps[o["component"]].get("children"):
        raise ValueError(f"{what} {o['name']} is a subassembly: only single parts are supported")
    return o


def _template_joint(doc, s, occ: dict) -> tuple[dict, str, str]:
    """The one joint that holds the template, the side it is on and the side of the part with the places."""
    raw = [j for j in s.cmd("joint.list").get("joints", []) if occ["id"] in (j["a"], j["b"])]
    if len(raw) != 1:
        raise ValueError(f"{occ['name']} needs exactly one joint to be copied with it, it has {len(raw)}"
                         + (f": {', '.join(j['name'] for j in raw)}" if raw else " (add_joint)"))
    if raw[0].get("constraint"):
        raise ValueError(f"{raw[0]['name']} is a constraint ({raw[0]['constraint']}): only a joint can be copied, use add_joint")
    j = next(x for x in s.cmd("joint.inspect", {"joint": raw[0]["id"]})["joints"])
    if j.get("suppressed") or j.get("errors") or not all(isinstance(j.get(k), dict) and j[k].get("frame") and j[k].get("snap") for k in "ab"):
        raise ValueError(f"joint {j['name']} is suppressed, broken or uses a named joint origin: it can't be copied")
    if raw[0]["type"] not in ("rigid", "revolute", "slider", "cylindrical", "pin_slot", "planar", "ball"):
        raise ValueError(f"joint {j['name']} is a relation ({raw[0]['type']}), which does not hold the part in a place")
    j["values"] = raw[0].get("values") or []
    mine = "a" if raw[0]["a"] == occ["id"] else "b"
    return j, mine, "b" if mine == "a" else "a"


def _own_side(side: dict, occurrence, place: list) -> dict:
    """joint.create parameters for the copy's side: the same face of the same part as the template's."""
    snap, frame = side["snap"], side["frame"]
    kind = snap["type"]
    if kind in ("circle_center", "face_center"):
        key = "circle" if kind == "circle_center" else "face"
        out = {"occurrence": occurrence, key: snap.get("face") or g.apply_point(place, snap["pick"]), "x": frame["x"]}
        return dict(out, end=snap["end"]) if snap.get("end") else out
    if kind in ("point", "frame"):
        return {"occurrence": occurrence, "point": frame["origin"], "z": frame["z"], "x": frame["x"]}
    raise ValueError(f"the joint sits on {side['occurrence_name']} by {kind.replace('_', ' ')}: only a round end, a face centre or a point can be copied")


def _target_side(side: dict, here: dict, there: dict, move: list, faces: list[dict]) -> dict:
    """joint.create parameters for the side with the places, on the place `there` as the template's joint is on `here`."""
    snap, frame = side["snap"], side["frame"]
    origin = g.add(frame["origin"], move)
    base = {"occurrence": side["occurrence"], "x": frame["x"]}
    if snap["type"] == "circle_center":
        # on the wall just before the end: where two steps meet, the centre alone would fit both
        step = next(s for s in here["steps"] if snap["face"] in s["faces"])
        t = g.dot(g.sub(frame["origin"], here["o"]), here["axis"])
        end, other = sorted((step["lo"], step["hi"]), key=lambda e: abs(e - t))
        r = step["r"][0 if end == step["lo"] else 1]
        c = g.add(_on_axis(here, end + 0.05 * (other - end)), move)
        point = g.sub(step["point"], _on_axis(here, g.dot(g.sub(step["point"], here["o"]), here["axis"])))
        return dict(base, circle=c if step["kind"] == "cone" else g.add(c, g.scale(g.unit(point), r)))
    if snap["type"] == "face_center":
        hit = [f for f in faces if f.get("plane_normal") and g.norm(g.sub(f["centroid"], origin)) < TOL
               and abs(g.dot(g.unit(f["plane_normal"]), frame["z"])) > 1 - 1e-6]
        if len(hit) != 1:
            raise ValueError(f"no single face of {side['occurrence_name']} has its centre at {_r(origin)}, as the template's joint needs it")
        return dict(base, face=hit[0]["name"])
    return dict(base, point=origin, z=frame["z"])


def _r(p, n=4):
    return [round(x, n) + 0.0 for x in p]


def _off(a, b) -> float:
    return max(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q))


def _find(s, target: dict, origin: list, snap: dict, threads: list, own) -> tuple[dict, list[dict], list[dict]]:
    """(the place the template's joint sits on, all places of the part, its faces)."""
    found, all_faces = [], []
    for b in query._placed_bodies(s):
        if b["occurrence"] != target["path"]:
            continue
        faces, edges = query._fetch_faces_and_edges(s, b)
        all_faces += faces
        found += places(faces, edges, lambda pts, n=b["world_name"]: [c == "inside" for c in g._classes(s, n, pts)],
                        [t for t in threads if t["body"] == b["world_name"]])
    here = [p for p in found if snap.get("face") in p["faces"]]
    if not here and snap["type"] != "circle_center":
        here = [p for p in found if g.dist_to_line(origin, p["o"], p["axis"]) < SAME_AXIS
                and p["lo"] - TOL <= g.dot(g.sub(origin, p["o"]), p["axis"]) <= p["hi"] + TOL]
        if len(here) > 1:  # a bored stud: the one the part is in or on
            here = [p for p in here if own(p)]
    if len(here) != 1:
        raise ValueError(f"the joint does not sit on one round hole or round stud of {target['name']} (found {len(here)}): "
                         "join the template to the hole's or stud's round end")
    return here[0], found, all_faces


def multiply(ws, doc, occurrence: str, at: list | None = None, preview: bool = False) -> dict:
    """See server.multiply_part."""
    s = doc.session
    comps = {c["id"]: c for c in s.cmd("component.list")["components"]}
    occs = links._occurrences(s, list(comps.values()))
    template = _occurrence(doc, occs, comps, occurrence, "the part")
    for cid, c in (doc.metadata().get("bolted_connections") or {}).items():
        if any(template["name"] in (c.get(k) or []) or template["name"] == c.get(k[:-1]) for k in ("screws", "nuts", "washers", "inserts")):
            raise ValueError(f"{template['name']} belongs to the bolted connection {cid}: give that a pattern (edit_bolted_connection)")
    j, mine, theirs = _template_joint(doc, s, template)
    target = _occurrence(doc, occs, comps, occs[j[theirs]["occurrence"]]["path"], "the part with the holes")
    for link in s.cmd("component.links").get("links", []):
        if link["component"] in (template["component"], target["component"]) and (link.get("changed") or link.get("found") is False):
            raise ValueError(f"{link['name']}: the part file {'is missing' if link.get('found') is False else 'changed'}, "
                             f"{'put it back' if link.get('found') is False else 'call update_links'} first")
    frame, snap = j[theirs]["frame"], j[theirs]["snap"]
    _own_side(j[mine], 0, template["transform"])  # refused before anything is looked for
    if snap["type"] not in ("circle_center", "face_center", "point", "frame"):
        raise ValueError(f"the joint sits on {target['name']} by {snap['type'].replace('_', ' ')}: join it to the hole's or stud's round end")
    bodies = _Bodies(s)
    here, found, faces = _find(s, target, frame["origin"], snap, s.cmd("model.threads").get("threads", []),
                               lambda p: bodies.at(_samples(p), template["path"]))
    d = here["axis"]
    main = next((x for x in here["steps"] if snap.get("face") in x["faces"] and x["kind"] == "cylinder"),
                min((x for x in here["steps"] if x["kind"] == "cylinder"), key=lambda x: x["r"][0]))["r"][0]
    start = _seen(here, d)["start"]
    # a cover on the plate or a part through all of it fills the template's place too: that alone does not take the others
    own = _own_points(s, template)
    in_seat = bodies.at(_samples(here)) - {template["path"]} | {target["path"]}
    in_template = bodies.at(own) - {template["path"]} | {target["path"]}
    joined = {}
    for x in s.cmd("joint.inspect").get("joints", []):
        for k, o in (("a", "b"), ("b", "a")):
            side = x.get(k)
            if x["id"] != j["id"] and isinstance(side, dict) and side.get("occurrence") == target["id"] and isinstance(x.get(o), dict):
                joined.setdefault((side.get("snap") or {}).get("face"), set()).add(x[o].get("path") or x[o].get("occurrence_name"))

    free, occupied, different = [], [], []
    for p in found:
        if p is here or p["sense"] != here["sense"] or not any(x["kind"] == "cylinder" and abs(x["r"][0] - main) < TOL for x in p["steps"]):
            continue
        why = difference(here, p, d)
        if why:
            different.append({"at": _r(_on_axis(p, (p["lo"] + p["hi"]) / 2)), "why": why})
            continue
        move = g.sub(_seen(p, d)["start"], start)
        free.append((p, move, {"at": _r(g.add(frame["origin"], move))}))
    # the places beside the template first: a pin through both legs of a fork takes the hole behind too
    free.sort(key=lambda x: (round(abs(g.dot(x[1], d)), 3), round(g.norm(x[1]), 3), x[2]["at"]))
    open_ = []
    for p, move, item in free:
        by = (bodies.at(_samples(p)) | set().union(*(joined.get(f, set()) for f in p["faces"]))) - in_seat
        by |= bodies.at([g.add(x, move) for x in own]) - in_template
        if by:
            occupied.append((p, dict(item, by=sorted(by))))
        else:
            open_.append((p, move, item))
    if at is not None:
        open_ = _chosen(at, open_, occupied, main)
    todo = []
    for p, move, item in open_:
        pts = _samples(p) + [g.add(x, move) for x in own]
        by = [f"the copy at {other['at']}" for _, m, other in todo if bodies.at([g.sub(x, m) for x in pts], template["path"])]
        if by and at is not None:
            raise ValueError(f"at: the copy at {item['at']} and {by[0]} would stand in each other")
        if by:
            occupied.append((p, dict(item, by=by)))
        else:
            todo.append((p, move, item))
    out = {"template": template["name"], "joint": j["name"], "on": target["name"],
           "place": {"type": here["sense"], "diameter": round(2 * main, 4), "at": _r(frame["origin"]), **({"thread": here["thread"]} if here["thread"] else {})},
           "occupied": [i for _, i in occupied], "different": different}
    skipped = [{"parts": [o], "reason": "a mesh body: not known whether it takes a place"} for o in sorted(bodies.not_checked)]
    if preview or not todo:
        if todo:
            skipped.append({"parts": [], "reason": "preview: whether a copy runs into the part with the places or a neighbour is only checked when it is placed"})
        return {"free": [i for _, _, i in todo], **out, **({"not_checked": skipped} if skipped else {}),
                **({} if todo else {"message": "no free place like the template's"})}
    placed, collisions, missed = _place(ws, doc, template, j, mine, theirs, here, faces, todo)
    skipped += missed
    return {"placed": placed, "collisions": collisions, **out, **({"not_checked": skipped} if skipped else {})}


def _new_collisions(found: dict, template: str, copies: set[str]) -> tuple[list[dict], list[dict]]:
    """From `interference.check`: what the copies run into and the template does not, or not as deep; and what was not measured of them."""
    def shared(c):
        return sum(x["volume_mm3"] for x in found["collisions"] if set(x["parts"]) == set(c["parts"]))

    def as_template(c):
        pair = {template if p in copies else p for p in c["parts"]}
        return sum(x["volume_mm3"] for x in found["collisions"] if len(pair) == 2 and set(x["parts"]) == pair)
    out = [{k: c[k] for k in ("parts", "volume_mm3", "center", "message")} for c in found["collisions"]
           if copies & set(c["parts"]) and shared(c) > 1.02 * as_template(c) + interference.MIN_VOLUME]
    return out, [n for n in found["not_checked"] if not n["parts"] or copies & set(n["parts"])]


def _chosen(at, todo: list, occupied: list, radius: float) -> list:
    """The free places the points `at` name."""
    if not isinstance(at, (list, tuple)) or not at or not all(query._is_vec(q) for q in at):
        raise ValueError(f"at takes a list of points [[x, y, z], ...], got {at!r}")

    def hit(q, p):
        return g.dist_to_line(q, p["o"], p["axis"]) < radius + TOL and p["lo"] - 1 <= g.dot(g.sub(q, p["o"]), p["axis"]) <= p["hi"] + 1
    out = []
    for q in at:
        near = sorted((x for x in todo if hit(q, x[0])), key=lambda x: g.norm(g.sub(x[2]["at"], q)))
        if not near:
            taken = next((i for p, i in occupied if hit(q, p)), None)
            raise ValueError(f"at {q}: " + (f"occupied by {', '.join(taken['by'])}" if taken else "no place like the template's (see preview)"))
        if near[0] not in out:
            out.append(near[0])
    return out


def _place(ws, doc, template: dict, j: dict, mine: str, theirs: str, here: dict, faces: list, todo: list) -> tuple[list, list, list]:
    """Copy the template and its joint to every place in `todo`, or leave the assembly as it was: (the copies, `_new_collisions`)."""
    s = doc.session
    before = {k: o["transform"] for k, o in links._occurrences(s).items()}
    state = s.cmd("joint.list")
    names = {x["name"] for x in state.get("joints", [])}
    wrong = [str(x) for k in ("conflicts", "errors") for x in state.get(k) or []]
    create = ((doc.metadata().get("joints") or {}).get(j["name"]) or {}).get("create")
    typed = j.get("expressions") or {}
    same = {"type": j["type"], "flip": j["flip"], "offset": typed.get("offset") or j["offset"], "angle": typed.get("angle") or j["angle"],
            "offset_x": typed.get("offset_x") or j["offset_xy"][0], "offset_y": typed.get("offset_y") or j["offset_xy"][1]}
    if j["values"]:
        same["values"] = [e or v["value"] for v, e in zip(j["values"], typed.get("values") or [None] * len(j["values"]))]
        if any(v.get("limits") for v in j["values"]):
            same["limits"] = [v.get("limits") for v in j["values"]]
    readers = _Readers(ws)
    cp = s.cmd("edit.checkpoint")["checkpoint"]
    try:
        out, n = [], 1
        for p, move, item in todo:
            while f"{j['name']}_{(n := n + 1)}" in names:
                pass
            name = f"{j['name']}_{n}"
            occ = s.cmd("occurrence.copy", {"occurrence": template["id"], "translate": move})["occurrence"]
            own = _own_side(j[mine], occ, template["transform"])
            for key in ("point", "circle", "face"):
                if isinstance(own.get(key), list):
                    own[key] = g.add(own[key], move)
            s.checked("joint.create", {**same, "name": name, mine: own, theirs: _target_side(j[theirs], here, p, move, faces)})
            for i, v in enumerate(j["values"]):
                saved = {k: x for k, x in (v.get("dynamics") or {}).items() if x is not None}
                if saved:
                    s.checked("joint.dynamics", {"joint": name, "index": i, **saved})
            out.append((occ, name, move, item))
        if template["grounded"]:
            for occ, *_ in out:
                s.cmd("occurrence.ground", {"occurrence": occ, "grounded": True})
        now = links._occurrences(s)
        expected = dict(before)
        for occ, _, move, _ in out:
            m = [list(r) for r in template["transform"]]
            m[3][:3] = g.add(m[3][:3], move)
            expected[occ] = m
        off = [now[k]["name"] for k, m in expected.items() if _off(now[k]["transform"], m) > POSE]
        state = s.cmd("joint.list")
        new = [str(x) for k in ("conflicts", "errors") for x in state.get(k) or [] if str(x) not in wrong]
        joints = {x["name"]: x for x in s.cmd("joint.inspect")["joints"]}
        kept = ("type", "face", "end")
        turned = [name for _, name, _, _ in out if any(joints[name][mine]["snap"].get(k) != j[mine]["snap"].get(k) for k in kept)
                  and j[mine]["snap"]["type"] not in ("point", "frame")]
        if off or new or turned:
            raise SolidCraftError(f"the copies do not stand as the template does ({', '.join(off + turned) or '; '.join(new)})")
        for occ, name, move, _ in out:
            record = None
            if create and all(isinstance(create.get(side), dict) for side in "ab"):
                record = {**create, "name": name}
                for side in "ab":
                    f = joints[name][side]["frame"]
                    # the picks as links.repair takes them; the template's own are where it stood before it was joined
                    pick = {"circle_center": "circle", "face_center": "face"}.get(joints[name][side]["snap"]["type"], "point")
                    record[side] = {"occurrence": now[occ if side == mine else j[side]["occurrence"]]["name"], pick: f["origin"],
                                    **({"z": f["z"]} if pick == "point" else {})}
            links.record(readers, doc, name, record)
        bad = [r for r in links.check(readers, doc) if r["joint"] in {name for _, name, _, _ in out} and r["status"] not in ("ok", "unverifiable")]
        if bad:
            raise SolidCraftError(f"the joint {bad[0]['joint']} does not sit on its face in the part file ({bad[0]['status']}): call update_links first")
        placed = [{"occurrence": now[occ]["name"], "joint": name, **item} for occ, name, _, item in out]
        return placed, *_new_collisions(interference.check(ws, doc), template["path"], {now[occ]["path"] for occ, *_ in out})
    except Exception as e:
        try:
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
        except Exception as undo:  # the session is gone: say both, the first is the cause
            raise SolidCraftError(f"{e} (the assembly could not be put back: {undo})") from e
        raise
    finally:
        readers.close()
        try:
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
        except Exception:
            pass  # tidying up must not hide why it failed
