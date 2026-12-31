"""The tolerance chain between two flat faces of an assembly, read from its joints (#463).

`tolerance_stack` calculates a chain somebody typed in. Here the chain is found: from the part of one face over the joints to the part
of the other, one dimension per part, from the face where the chain enters it to the face where it leaves. The nominal sizes are read
from the part files, and their sum must be the distance measured on the assembly's own bodies.

Only one direction counts, the normal of both faces. A joint is a step of the chain when it holds its parts in that direction; one that
lets them slide along it (a bolt circle's axis next to a mate) is no step. What the model does not say is not assumed: a chain that
is not unique is refused, and a tolerance nobody gave is named as missing.
"""

import math
import re
from pathlib import Path

from . import bolted, geometry as g, interference, joint_fit, links, query, tolerance_stack
from .documents import same_file
from .links import TOL

CLOSES = 1e-3  # mm between the sum of the chain and the distance in the assembly
PARALLEL = 1e-5  # rad

# ISO 2768-1, linear dimensions: (up to and including mm, ±mm). Classes c and v are left out: the sources in the catalog disagree on c.
GENERAL = {"f": ((3, 0.05), (6, 0.05), (30, 0.1), (120, 0.15), (400, 0.2), (1000, 0.3), (2000, 0.5)),
           "m": ((3, 0.1), (6, 0.1), (30, 0.2), (120, 0.3), (400, 0.5), (1000, 0.8), (2000, 1.2), (4000, 2.0))}
GENERAL_FROM = 0.5  # mm: smaller sizes have no general tolerance
GENERAL_SOURCE = "iso2768_1_allgemeintoleranzen_0_5_bis_3_mm"  # its quotes hold the whole rows

TOLERANCE_KEYS = frozenset({"tol", "upper", "lower", "fit", "distribution", "cp"})
FREE, HOLDS, TURNS = "free", "holds", "turns"
GROUND, WHOLE = "ground", "whole"  # no joints: a part fixed in place, a part of a subassembly that is joined as a whole


def _holds(joint: dict, z, d) -> str:
    """What a joint does to a distance along `d`: `holds` it, leaves it `free`, or fixes a point only while the part `turns` about it or
    moves at an angle to it."""
    kind = joint.get("type")
    if kind == "rigid":
        return HOLDS
    if kind in ("parallel", "perpendicular", "angle"):
        return FREE
    if kind not in ("revolute", "planar", "slider", "cylindrical", "pin_slot") or z is None:
        return TURNS
    along, across = g.parallel(z, d, PARALLEL), abs(g.dot(g.unit(z), d)) < PARALLEL
    if kind == "slider":  # moves along z
        return HOLDS if across else FREE if along else TURNS
    if kind == "cylindrical":
        return FREE if along else TURNS
    if kind == "planar" and across:
        return FREE
    return HOLDS if along else TURNS


def _places(comps: list) -> dict:
    """{occurrence id: {"name", "path", "component", "transform", "parents", "places"}}"""
    out: dict = {}
    for occ, chain, m in links._placed(comps):
        if occ["id"] in out:
            out[occ["id"]]["places"].append(m)
            continue
        out[occ["id"]] = {"name": occ["name"], "path": "/".join(o["name"] for o in chain), "component": occ["component"], "transform": m,
                          "parents": [o["id"] for o in chain[:-1]], "places": [m]}
    return out


def _way(edges: list[tuple], what: dict, a, b, without=None) -> list[tuple] | None:
    """[(joint, from, to)] from `a` to `b`, the shortest one; None when they do not hang together. A subassembly joined as a whole
    reaches every part in it, but does not join its parts to each other: who comes from a part of it must leave over a joint."""
    first = (a, False)
    came, todo = {first: None}, [first]
    while todo:
        at = todo.pop(0)
        node, from_inside = at
        if node == b:
            out = []
            while came[at]:
                name, before = came[at]
                out.append((name, before[0], at[0]))
                at = before
            return out[::-1]
        for name, u, v in edges:
            inside = what[name] == WHOLE
            if name == without or node not in (u, v) or (inside and from_inside) or (came[at] and came[at][0] == name):
                continue
            to = (v if node == u else u, inside)
            if to not in came:
                came[to] = (name, at)
                todo.append(to)
    return None


def _unique_way(edges: list[tuple], what: dict, a, b, called: dict) -> list[tuple]:
    """The one way from `a` to `b` over joints that hold them along the direction, or an error that says why there is none."""
    names = " and ".join(repr(called[x]) for x in (a, b))
    holding = [e for e in edges if what[e[0]] != FREE]
    way = _way([e for e in holding if what[e[0]] not in (GROUND, WHOLE)], what, a, b)
    if way is None:
        way = _way([e for e in holding if what[e[0]] != GROUND], what, a, b)
        if way:
            whole = next(n for n, *_ in way if what[n] == WHOLE)
            raise ValueError(f"the way from one to the other of {names} goes over a joint on {whole.split(' > ')[0]} as a whole: put the joint on a part in it")
        loose = _way([e for e in edges if what[e[0]] != GROUND], what, a, b)
        if loose:
            free = ", ".join(repr(n) for n, *_ in loose if what[n] == FREE)
            raise ValueError(f"nothing holds {names} at a distance: joint {free} lets the parts move along the measuring direction")
        fixed = " (they only stand fixed in place: grounded)" if _way(holding, what, a, b) else ""
        raise ValueError(f"no joints lead from one to the other of {names}{fixed}: join the parts with add_joint")

    def said(steps):
        return ", ".join(n if what[n] in (GROUND, WHOLE) else repr(n) for n, *_ in steps)

    for name, *_ in way:
        other = _way(holding, what, a, b, without=name)
        if other:
            hint = "ground only one of the parts" if any(what[n] == GROUND for n, *_ in other) else "calculate the one that does with tolerance_stack"
            raise ValueError(f"more than one way from one to the other of {names}: over {said(way)} and over {said(other)}. "
                             f"Which of them sets the distance is not in the model; {hint}")
    turns = [n for n, *_ in way if what[n] == TURNS]
    if turns:
        raise ValueError(f"joint {', '.join(map(repr, turns))} does not hold its parts along the measuring direction: they can turn or slide so "
                         "that the distance changes. Only joints that are rigid or fixed in this direction can be in the chain")
    return way


def _segments(edges: list[dict], n, u, v) -> list[tuple]:
    """A face's edges as straight pieces in the plane (u, v), lowest end first; arcs as chords that stay within 2 µm."""
    out = []
    for e in edges:
        r = max(g.norm(g.sub(e["mid"], e["start"])), g.norm(g.sub(e["mid"], e["end"])), 0.01) if e.get("mid") else 0.01  # not below half the radius
        pts = [(g.dot(p, u), g.dot(p, v)) for p in bolted._edge_polyline(e, n, segments=min(720, max(16, math.ceil(math.pi * math.sqrt(r / 0.002)))))]
        out += [(p, q) if p[1] < q[1] else (q, p) for p, q in zip(pts, pts[1:]) if p[1] != q[1]]
    return sorted(out, key=lambda s: s[0][1])


def _common_area(one: list[tuple], two: list[tuple]) -> float:
    """The area two outlines share, holes left out: cut into strips between neighbouring corners, in which every side is straight."""
    if not one or not two:
        return 0.0
    lo, hi = (f(f2(p[1] for s in face for p in s) for face in (one, two)) for f, f2 in ((max, min), (min, max)))
    ys = sorted({min(max(p[1], lo), hi) for s in one + two for p in s})
    area, active, rest = 0.0, ([], []), [list(reversed(one)), list(reversed(two))]
    for y0, y1 in zip(ys, ys[1:]):
        if y1 - y0 < 1e-9:
            continue
        mid, spans = (y0 + y1) / 2, []
        for k in (0, 1):
            while rest[k] and rest[k][-1][0][1] < mid:
                active[k].append(rest[k].pop())
            active[k][:] = [s for s in active[k] if s[1][1] > mid]
            at = []
            for (x0, a), (x1, b) in active[k]:
                slope = (x1 - x0) / (b - a)
                at.append((x0 + slope * (mid - a), x0 + slope * (y0 - a), x0 + slope * (y1 - a)))
            at.sort()
            spans.append(list(zip(at[::2], at[1::2])))
        for a0, a1 in spans[0]:
            for b0, b1 in spans[1]:
                def width(t):
                    left, right = (max(p[1] + t * (p[2] - p[1]) for p in (a0, b0)), min(p[1] + t * (p[2] - p[1]) for p in (a1, b1)))
                    return right - left
                ts = {0.0, 1.0}
                for p, q in ((a0, b0), (a1, b1)):  # where one side crosses the other
                    d0, d1 = p[1] - q[1], p[2] - q[2]
                    if d0 * d1 < 0:
                        ts.add(d0 / (d0 - d1))
                ts = sorted(ts)
                for t0, t1 in zip(ts, ts[1:]):
                    w0, w1 = width(t0), width(t1)
                    if w0 > 0 or w1 > 0:
                        part = (w0 + w1) / 2 if min(w0, w1) >= 0 else max(w0, w1) ** 2 / (2 * abs(w0 - w1))
                        area += part * (t1 - t0) * (y1 - y0)
    return area


class _Part:
    """The faces of one placed part, from its file as saved, in part coordinates."""

    def __init__(self, ws, place: dict, file: str, cache: dict):
        self.place, self.file = place, file
        if file not in cache:
            if not Path(file).is_file():
                raise ValueError(f"the file of {place['path']!r} is missing: {file}")
            reader = ws.reader(file)
            try:
                faces = links._part_faces(reader)
                cache[file] = faces, {b: reader.cmd("model.edges", {"body": b}).get("edges", []) for b in dict.fromkeys(f["body"] for f in faces)}
            finally:
                reader.close()
        self.faces, self._edges = cache[file]

    def world(self, face: dict) -> dict:
        return query._transform_face(face, self.place["transform"])

    def edges(self, face: dict) -> list[dict]:
        return [e for e in self._edges[face["body"]] if g.edge_touches(e.get("name", ""), face["name"])]

    def touches(self, face: dict, other: "_Part", its: dict) -> bool:
        """Do the two flat faces lie on each other, seen along their normal? A common edge is no contact."""
        n = g.unit(self.world(face)["plane_normal"])
        u = g.unit(g.cross(n, min(([1, 0, 0], [0, 1, 0], [0, 0, 1]), key=lambda x: abs(g.dot(x, n)))))
        v = g.cross(n, u)
        shapes = [_segments([query._transform_edge(e, p.place["transform"]) for e in p.edges(f)], n, u, v) for p, f in ((self, face), (other, its))]
        return _common_area(*shapes) > max(0.01, 1e-3 * min(_common_area(x, x) for x in shapes))

    def flats_at(self, origin, d) -> list[dict]:
        """The flat faces across `d` at the height of a joint's origin: the one the origin is in first, then the nearest."""
        o, n = links._to_part(self.place, origin, d)

        def far(f):
            edges = self.edges(f)
            centre = g.norm(g.sub(o, f["centroid"]))
            if bolted._point_in_face(o, f, edges):
                return 0.0, centre, f["name"]
            return min((g.norm(g.sub(o, e[k])) for e in edges for k in ("start", "mid", "end") if e.get(k)), default=centre), centre, f["name"]

        return sorted((f for f in self.faces if links._on_plane(f, o, n)), key=far)

    def round_at(self, origin, z) -> dict | None:
        """The round face around a joint's axis next to its origin."""
        o, n = links._to_part(self.place, origin, z)
        return min((f for f in self.faces if links._on_cylinder(f, o, n)), key=lambda f: (round(g.norm(g.sub(o, f["centroid"])), 4), f["name"]),
                   default=None)


def _face(s, places: dict, bodies: list, ref, what: str) -> tuple:
    """(occurrence id, the assembly's faces of that name, all faces of the occurrence, the name), in world coordinates"""
    if not isinstance(ref, dict) or set(ref) != {"occurrence", "face"} or not all(isinstance(v, str) and v for v in ref.values()):
        raise ValueError(f'{what} must be {{"occurrence": "Plate:1", "face": "<name from find>"}}, got {ref!r}')
    hits = [i for i, p in places.items() if ref["occurrence"] == p["path"]] or [i for i, p in places.items() if ref["occurrence"] == p["name"]]
    if len(hits) != 1:
        raise ValueError(f"{what}: " + (f"{len(hits)} occurrences are called {ref['occurrence']!r}, name it with its path: "
                                       f"{', '.join(repr(places[i]['path']) for i in hits)}" if hits else
                                       f"no occurrence {ref['occurrence']!r}, there is: {', '.join(p['path'] for p in places.values())}"))
    place = places[hits[0]]
    if len(place["places"]) > 1:
        raise ValueError(f"{what}: {place['name']!r} stands in {len(place['places'])} places (its subassembly is copied): the joints do not say which "
                         "one they mean")
    faces = [f for b in bodies if b["occurrence"] == place["path"] for f in query._fetch_faces_and_edges(s, b)[0]]
    return hits[0], [f for f in faces if f["name"] == ref["face"]], faces, ref["face"]


def _flat(face: dict) -> bool:
    """A narrow piece of a round has a plane_normal too, but no plane (#492)."""
    return bool(face.get("plane_normal")) and not face.get("cylinder") and not face.get("cone")


def _same_face(face: dict, among: list[dict]) -> dict | None:
    """The face at the same place: SolidCraft gives a linked part's faces other names than its file has."""
    n, c = face["plane_normal"], face["centroid"]
    found = [f for f in among if _flat(f) and g.norm(g.sub(g.unit(f["plane_normal"]), g.unit(n))) < 1e-4 and g.norm(g.sub(f["centroid"], c)) < 1e-2]
    return min(found, key=lambda f: g.norm(g.sub(f["centroid"], c)), default=None)


def _both(part: _Part, named: list, faces: list, name: str, what: str) -> tuple[dict, dict]:
    """The same face in the part's file (part coordinates) and in the assembly (world), whichever of the two names was given."""
    path = part.place["path"]
    own = [f for f in part.faces if f["name"] == name]
    if len(named) + len(own) != 1:
        raise ValueError(f"{what}: " + (f"{path!r} has more than one face {name!r}" if named or own else f"no face {name!r} on {path!r}, find names them"))
    if not _flat((named or own)[0]):
        raise ValueError(f"{what}: face {name!r} of {path!r} is not flat")
    if own:
        world = _same_face(part.world(own[0]), faces)
        mine = own[0]
    else:
        world = named[0]
        mine = next((f for f in part.faces if _flat(f) and _same_face(part.world(f), [world])), None)
    if world is None or mine is None:
        raise ValueError(f"{what}: face {name!r} of {path!r} is not at the same place in the assembly and in the part's file: the part was changed, "
                         "call update_links")
    return mine, world


def _general(name: str | None) -> str | None:
    if name is None:
        return None
    m = re.fullmatch(r"(?:DIN )?(?:EN )?ISO 2768(?:-1)?[ -]*([a-z])", name.strip()) if isinstance(name, str) else None
    if not m or m[1] not in GENERAL:
        raise ValueError(f"general must be {' or '.join(f'ISO 2768-{c}' for c in GENERAL)}, got {name!r}; give other tolerances per part")
    return m[1]


def _general_tol(cls: str, nominal: float) -> float | None:
    size = round(nominal, 6)
    return None if size < GENERAL_FROM else next((t for top, t in GENERAL[cls] if size <= top), None)


def _given(value, key: str) -> dict:
    """A tolerance as `tolerance_stack` takes it: a number is ±mm, a text an ISO 286 class."""
    if isinstance(value, str):
        return {"fit": value}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"tol": value}
    if not isinstance(value, dict):
        raise ValueError(f"tolerances[{key!r}] must be ±mm, an ISO 286 class or a dict with {', '.join(sorted(TOLERANCE_KEYS))}, got {value!r}")
    g.known_fields(value, TOLERANCE_KEYS, f"tolerances[{key!r}]")
    value = {k: v for k, v in value.items() if v is not None}
    if not set(value) & {"tol", "upper", "lower", "fit"}:
        raise ValueError(f"tolerances[{key!r}]: specify one of 'tol', 'upper'/'lower', or 'fit'")
    return value


def _play(ws, doc, joint: str, value: dict) -> dict:
    """The tolerance of a pin in a hole: a fit "H7/g6" lets it move by half the largest clearance to either side."""
    if "fit" not in value:
        return value
    if set(value) & {"tol", "upper", "lower"}:
        raise ValueError(f"tolerances[{joint!r}]: specify only one of 'tol', 'upper'/'lower', or 'fit'")
    found = next((f for f in joint_fit.check(ws, doc, {joint: value["fit"]}) if f["joint"] == joint), {})
    if "max_clearance_um" not in found:
        raise ValueError(f"tolerances[{joint!r}]: {found.get('message', 'the fit could not be judged')}; give the play as ±mm (half the clearance)")
    return {**{k: v for k, v in value.items() if k != "fit"}, "tol": max(found["max_clearance_um"], 0.0) / 2000.0}


def _step(name: str, a: _Part, b: _Part, frame_a: tuple, frame_b: tuple, d) -> dict:
    """Where joint `name` sits on the part the chain leaves (`a`) and on the one it enters (`b`): the two faces, how far the second is
    behind the first along `d`, and whether the parts touch there."""
    (oa, za), (ob, zb) = frame_a, frame_b
    shift = g.dot(g.sub(ob, oa), d)
    shift = 0.0 if abs(shift) < TOL else shift
    faces = None
    if abs(g.dot(g.unit(za), d)) < PARALLEL:
        faces = a.round_at(oa, za), b.round_at(ob, zb)
    if faces and all(faces):
        return {"joint": name, "faces": faces, "nominal": abs(shift), "direction": -1 if shift < 0 else 1, "kind": "play",
                "why": "held by a round hole or shaft: give the fit (\"H7/g6\"), or how far it can move to either side in ±mm (0 when it is pressed in)"}
    flats = a.flats_at(oa, d), b.flats_at(ob, d)
    for part, found in zip((a, b), flats):
        if not found:
            raise ValueError(f"joint {name!r} is on no flat face of {part.place['path']!r} across the measuring direction, and not on a hole and a shaft "
                             "either: the model does not say what holds the part there. Put the joint on the faces that touch, or call update_links "
                             "if the part was changed")

    def looks(part, face):
        return 1 if g.dot(part.world(face)["plane_normal"], d) > 0 else -1

    # one level can have several faces: those that meet count, wherever on it the joint was put
    meet = next(((f, h) for f in flats[0] for h in flats[1] if looks(a, f) != looks(b, h) and a.touches(f, b, h)), None)
    if meet is None:
        return {"joint": name, "faces": (flats[0][0], flats[1][0]), "nominal": abs(shift), "direction": -1 if shift < 0 else 1, "kind": "position",
                "why": "the parts do not touch at the faces of this joint: say how exactly they are positioned"}
    out = looks(a, meet[0])
    if shift * out < 0:
        raise ValueError(f"joint {name!r}: its two parts overlap by {abs(shift):.4g} mm")
    return {"joint": name, "faces": meet, "nominal": abs(shift), "direction": out,
            **({"kind": "gap", "why": "the joint keeps this gap: say how exactly"} if shift else {"kind": "contact"})}


def _same_seat(one: dict, two: dict) -> bool:
    """Are both one face, also when a slot or a groove cuts it in pieces: no dimension lies between them."""
    if one["name"] == two["name"]:
        return True
    if one.get("cylinder") and two.get("cylinder"):
        c = two["cylinder"]
        return bool(links._on_cylinder(one, c["origin"], c["axis"])) and abs(one["cylinder"]["radius"] - c["radius"]) < TOL
    return bool(_flat(one) and _flat(two) and links._base(one["name"]) == links._base(two["name"])
                and links._on_plane(two, one["point"], one["plane_normal"]))


def analyze(ws, doc, start: dict, end: dict, tolerances: dict | None = None, general: str | None = None, spec: dict | None = None,
            samples: int = 100000, seed: int = 1) -> dict:
    """The chain from face `start` to face `end` and what its tolerances do to the distance between them."""
    if tolerances is not None and not isinstance(tolerances, dict):
        raise ValueError(f'tolerances must be a dict {{"Plate:1": 0.1, "Pin": "H7/g6"}}, got {tolerances!r}')
    cls = _general(general)
    given = {k: _given(v, k) for k, v in (tolerances or {}).items() if v is not None}
    tolerance_stack._parse_spec(spec)

    s = doc.session
    places = _places(s.cmd("component.list")["components"])
    bodies = query._placed_bodies(s)
    ends = [_face(s, places, bodies, ref, what) for ref, what in ((start, "start"), (end, "end"))]
    a, b = ends[0][0], ends[1][0]
    files, cache = links._links(s), {}

    def part(occ_id) -> _Part:
        place = places.get(occ_id)
        if place is None:
            raise ValueError("a joint of the chain ends at the assembly itself, not at a part")
        if len(place["places"]) > 1:
            raise ValueError(f"{place['name']!r} stands in {len(place['places'])} places (its subassembly is copied): the joints do not say which one they mean")
        link = files.get(place["component"])
        if not link:
            raise ValueError(f"{place['path']!r} is no part with its own file: its faces cannot be read (put a joint of a subassembly on a part in it)")
        return _Part(ws, place, link["file"], cache)

    pa, pb = part(a), part(b)
    (mine_a, world_a), (mine_b, world_b) = _both(pa, *ends[0][1:], "start"), _both(pb, *ends[1][1:], "end")
    d = g.unit(world_a["plane_normal"])
    if not g.parallel(d, world_b["plane_normal"], PARALLEL):
        raise ValueError("the two faces are not parallel: a chain has one direction, the normal of both faces")
    look = 1 if g.dot(d, world_b["plane_normal"]) > 0 else -1
    distance = g.dot(g.sub(world_b["point"], world_a["point"]), d)
    distance = 0.0 if abs(distance) < TOL else distance
    kind = "step" if look > 0 else "outside" if distance < 0 else "gap"
    if distance < 0:
        d, distance = g.scale(d, -1.0), -distance

    listed = s.cmd("joint.list")
    joints = {j["name"]: j for j in listed.get("joints", []) if not j.get("suppressed")}
    frames = links._frames(s)
    what = {n: _holds(j, frames[n]["a"][2], d) for n, j in joints.items()}
    edges = [(n, j["a"], j["b"]) for n, j in joints.items()]
    # a joint on a subassembly as a whole reaches every part in it
    whole = {i for _, u, v in edges for i in (u, v)} & {p for place in places.values() for p in place["parents"]}
    inside = [(f"subassembly {places[p]['path']!r} > {i}", p, i) for i, place in places.items() for p in place["parents"] if p in whole]
    what.update({n: WHOLE for n, *_ in inside})
    called = {i: p["path"] for i, p in places.items()}
    # what is fixed in place holds the parts at a distance too, past the joints (occurrence 0 is the assembly itself)
    ground = [(f"the grounded {places[i]['path']!r}", i, 0) for i in listed.get("fixed") or [] if i in places]
    what.update({n: GROUND for n, *_ in ground})
    way = _unique_way(edges + inside + ground, what, a, b, called)
    for n, *_ in way:
        broken = [p for k in ("conflicts", "errors") for p in listed.get(k) or [] if n in (p.get("name"), p.get("joint")) or joints[n]["id"] == p.get("joint")]
        if broken:
            raise ValueError(f"joint {n!r} is not solved: {broken[0].get('why') or broken[0]}")

    # one dimension per part, one step per joint
    chain, touching, at, enters = [], [], pa, mine_a

    def dimension(p: _Part, one: dict, two: dict):
        if _same_seat(one, two):
            return  # in and out at the same face
        q = [f["cylinder"]["origin"] if f.get("cylinder") else f["point"] for f in (one, two)]
        size = g.dot(g.sub(*(g.apply_point(p.place["transform"], x) for x in reversed(q))), d)
        size = 0.0 if abs(size) < TOL else size
        chain.append({"key": p.place["path"], "short": p.place["name"], "kind": "part", "from": one["name"], "to": two["name"], "nominal": abs(size),
                      "direction": -1 if size < 0 else 1, "file": p.file})

    for n, u, v in way:
        to = pb if v == b else part(v)
        sides = ("a", "b") if joints[n]["a"] == u else ("b", "a")
        if any(frames[n][k][1] is None for k in sides):
            raise ValueError(f"joint {n!r} has lost its place on a part: repair_joint")
        step = _step(n, at, to, *(frames[n][k][1:] for k in sides), d)
        dimension(at, enters, step["faces"][0])
        chain.append({"key": n, "short": n, "kind": step["kind"], "from": step["faces"][0]["name"], "to": step["faces"][1]["name"],
                      "nominal": step["nominal"], "direction": step["direction"], "why": step.get("why")})
        at, enters = to, step["faces"][1]
    dimension(at, enters, mine_b)

    total = sum(c["direction"] * c["nominal"] for c in chain)
    if abs(total - distance) > CLOSES:
        raise ValueError(f"the chain does not close: its dimensions add up to {total:.4f} mm, the faces are {distance:.4f} mm apart in the assembly. "
                         "A part was changed since: call update_links")

    # who gives which tolerance
    keys: dict = {}
    for c in chain:
        for k in {c["key"], c["short"]}:
            keys.setdefault(k, []).append(c)
    unknown = [k for k in given if k not in keys]
    if unknown:
        raise ValueError(f"tolerances: {', '.join(map(repr, unknown))} is not in the chain, there is: {', '.join(repr(c['key']) for c in chain)}")
    twice = [k for k in given if len(keys[k]) > 1] + [c["key"] for c in chain if c["key"] != c["short"] and c["key"] in given and c["short"] in given]
    if twice:
        raise ValueError(f"tolerances: {twice[0]!r} means more than one link of the chain or is given twice; name a part by its path")
    stack, missing, out = [], [], []
    for c in chain:
        value, source = given.get(c["key"], given.get(c["short"])), "given"
        part_link = c["kind"] == "part"
        if value is not None and not part_link:
            if c["kind"] == "play":
                value = _play(ws, doc, c["key"], value)
            elif "fit" in value:
                raise ValueError(f"tolerances[{c['key']!r}]: a fit belongs to a hole and a shaft, this joint is on flat faces")
        why = c.get("why") or "no tolerance given"
        if value is None and part_link and cls:
            if interference._file_metadata(ws, Path(c["file"])).get("standard"):
                why = f"a standard part has the tolerances of its own standard, not ISO 2768-{cls}"
            elif (tol := _general_tol(cls, c["nominal"])) is None:
                why = f"ISO 2768-{cls} has no value for {c['nominal']:g} mm"
            else:
                value, source = {"tol": tol}, f"ISO 2768-{cls}"
        shown = {"name": c["key"] if part_link else f"joint {c['key']}", "kind": c["kind"], "from": c["from"], "to": c["to"],
                 "nominal": round(c["nominal"], 6) + 0.0, "direction": c["direction"]}
        if value is not None:
            stack.append({"name": shown["name"], "nominal": round(c["nominal"], 9), "direction": c["direction"], **value})
            shown.update(tolerance=value, tolerance_from=source)
        elif c["kind"] == "contact":
            touching.append(c["key"])
            continue
        else:
            missing.append({"key": c["key"], "nominal": shown["nominal"], "why": why})
        out.append(shown)

    if not out:
        raise ValueError("no dimension lies between the two faces: they touch" + (f" in joint {touching[0]!r}" if touching else " or are the same face"))
    notes = []
    if touching:
        notes.append(f"taken as touching without a gap: joint {', '.join(map(repr, touching))}; give a play in tolerances (e.g. "
                     '{"lower": 0, "upper": 0.1}, a gap between the two faces) if there is one')
    used = {Path(p).resolve() for p in cache}
    unsaved = sorted(x.path.name for x in ws.docs.values() if x.path and any(same_file(x.path, p) for p in used) and not x.dead() and x.dirty())
    if unsaved:
        notes.append(f"read as saved: {', '.join(unsaved)} with unsaved changes")
    result = {"status": "incomplete" if missing else "calculated", "distance": round(distance, 6), "distance_is": kind,
              "direction": [round(x, 6) + 0.0 for x in d], "chain": out, **({"missing": missing} if missing else {}), "notes": notes}
    if cls and any(c.get("tolerance_from", "given") != "given" for c in out):
        result["general"] = {"name": f"ISO 2768-{cls}", "source": GENERAL_SOURCE,
                             "scope": "machined metal parts; the chain is right only if the drawings name this class"}
    if not missing:
        result["stack"] = tolerance_stack.analyze(stack, spec=spec, samples=samples, seed=seed, zero=True)
    return result
