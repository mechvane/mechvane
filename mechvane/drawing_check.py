"""Which sizes and positions a part drawing in SolidCraft lacks (#544), and which it gives twice or unreadably (#545).

SolidCraft's own `drawing.check` counts a feature as covered as soon as any dimension or note touches it; a bore with a diameter and no position
passes. Here every size and, direction by direction, every position is asked for.

`read` collects the faces of the part and what the dimensions and notes on the sheet refer to; `judge` works on that alone, without CAD.
Positions are a net: in each direction the flat faces and the middles of bores are places, a dimension joins two of them. What is not joined to the
outer faces has no position. Things at the same place in a direction count as one: a drawing shows them in line.
What cannot be recognized is listed as not checked, never passed."""
from __future__ import annotations

import math
import re

from . import drawing_marks, geometry as g

TOL = 2e-3  # mm: two places are one; also how far a dimension may be from what its references give
NAMES = "xyz"


def _feature(name: str) -> int | None:
    """The feature that made a face or, for an edge, the latest one beside it."""
    made = [int(n) for n in re.findall(r"(?:^|\|)F(\d+):", re.sub(r"\([^()]*\)", "", name))]
    return max(made) if made else None


def _times(text: str) -> int:
    m = re.match(r"\s*(\d+)\s*[×xX]", text or "")
    return int(m.group(1)) if m else 1


def _axis_name(u: list[float]) -> str:
    for k in range(3):
        if abs(abs(u[k]) - 1.0) < 1e-6:
            return NAMES[k]
    return "(" + ", ".join(f"{v:.2f}" for v in u) + ")"


def _same_way(a: list[float], b: list[float]) -> bool:
    return abs(abs(g.dot(a, b)) - 1.0) < 1e-6


# --- reading -----------------------------------------------------------------------------------------------------------------------------------------

def _hole_callouts(session, features: list[dict], points: dict[int, list[str]], threads: list[dict]) -> dict[int, list[dict]]:
    """What SolidCraft knows of each hole feature: one entry per kind of hole in it, as some of its points may drill through and others not."""
    out = {}
    pitch = {t["feature"]: t.get("pitch") for t in threads}
    for f in features:
        at = points.get(f["feature"], [])
        found: list[dict] = []
        for params in [{"point": p} for p in at] if len(at) > 1 else [{}] + [{"point": p} for p in at]:
            try:
                c = session.cmd("drawing.hole_callout", {"feature": f["feature"], **params})["callout"]
            except Exception:  # not a hole feature, one that drills at a point, or one SolidCraft cannot name any more: its faces and threads tell
                if len(at) > 1:
                    found = []
                    break
                continue
            c = {k: v for k, v in c.items() if k in ("count", "diameter", "extent", "form", "thread", "thread_depth")} | {"pitch": pitch.get(f["feature"])}
            c["points"] = [params["point"]] if "point" in params else []
            if len(at) > 1:
                c["count"] = 1
            same = next((o for o in found if {**o, "count": 0, "points": 0} == {**c, "count": 0, "points": 0}), None)
            if same:
                same["count"] += 1
                same["points"] += c["points"]
            else:
                found.append(c)
            if len(at) < 2:
                break
        if found:
            out[f["feature"]] = found
    return out


def _sides(session, body: str, faces: list[dict]) -> None:
    """Whether the material is outside a round face (a bore) or inside it (a boss, an outer round)."""
    asked = [f for f in faces if f.get("cylinder")]
    points = []
    for f in asked:
        c = f["cylinder"]
        axis, r = g.unit(c["axis"]), c["radius"]
        foot = g.add(c["origin"], g.scale(axis, g.dot(g.sub(f["point"], c["origin"]), axis)))
        out = g.unit(g.sub(f["point"], foot))
        points += [g.add(foot, g.scale(out, r + way * min(0.02, 0.01 * r))) for way in (1.0, -1.0)]
    classes = g._classes(session, body, points) if points else []
    for k, f in enumerate(asked):
        f["bore"] = {("inside", "outside"): True, ("outside", "inside"): False}.get(tuple(classes[2 * k:2 * k + 2]))


def read(session, sheet: str | None = None) -> dict:
    """What the open drawing says and what the part is: the input of `judge`."""
    drawing = session.cmd("drawing.inspect", {})
    sheets = [s for s in drawing["sheets"] if sheet is None or sheet in (s["id"], s["name"])]
    if not sheets:
        raise ValueError(f"no sheet {sheet!r} in this drawing: " + ", ".join(s["name"] for s in drawing["sheets"]))
    views, bodies, dims, notes, lines, circles = {}, [], [], [], [], []
    for s in sheets:
        first = len(dims), len(notes)
        for v in s["views"]:
            info = session.cmd("drawing.view.inspect", {"view": v["id"]})
            views[v["id"]] = {"x": info["direction"]["x"], "y": info["direction"]["y"]}
            for b in info.get("bodies", []):
                if b.get("drawn") and (b["body"], b.get("path")) not in bodies:
                    bodies.append((b["body"], b.get("path")))
            dims += [session.cmd("drawing.dimension.inspect", {"dimension": d}) for d in info.get("dimensions", [])]
            lines += [session.cmd("drawing.center_line.inspect", {"line": i}) for i in info.get("centre_lines", [])]
            circles += [session.cmd("drawing.center_circle.inspect", {"circle": i}) for i in info.get("centre_circles", [])]
            notes += [session.cmd("drawing.note.inspect", {"note": n}) for n in v.get("notes", [])]
        notes += [session.cmd("drawing.note.inspect", {"note": n if isinstance(n, str) else n["id"]}) for n in s.get("notes", [])]
        for x in dims[first[0]:] + notes[first[1]:]:
            x["sheet"] = s["name"]
    checked = session.cmd("drawing.check", {})
    features = checked["coverage"]
    marks = drawing_marks.read(session, drawing, {(n.get("record") or {}).get("id"): n for n in notes}, checked.get("findings", []), {s["id"] for s in sheets})
    data = {"views": views, "bodies": bodies, "dims": dims, "notes": notes, "lines": lines, "circles": circles, "marks": marks,
            "features": {f["feature"]: f["name"] for f in features}, "faces": [], "edges": [], "callouts": {}, "threads": []}
    if len(bodies) == 1 and not bodies[0][1]:
        body = bodies[0][0]
        data["faces"] = session.cmd("model.faces", {"body": body})["faces"]
        data["edges"] = session.cmd("model.edges", {"body": body})["edges"]
        _sides(session, body, data["faces"])
        points = {}
        for f in data["faces"]:
            m = re.match(r"F(\d+):point:([^:]+):", f.get("name") or "")
            if m and m.group(2) not in points.setdefault(int(m.group(1)), []):
                points[int(m.group(1))].append(m.group(2))
        data["threads"] = [t for t in session.cmd("model.threads", {})["threads"] if t["body"] == body]
        data["callouts"] = _hole_callouts(session, features, points, data["threads"])
    return data


# --- judging -----------------------------------------------------------------------------------------------------------------------------------------

class _Part:
    """The faces and edges of the part, and where a dimension's references are."""

    def __init__(self, data: dict):
        self.faces = {f["name"]: f for f in data["faces"] if f.get("name")}
        self.edges = {e["name"]: e for e in data["edges"] if e.get("name")}

    def beside(self, edge: str) -> list[dict]:
        return [f for n, f in self.faces.items() if g.edge_touches(edge, n)]

    def round_at(self, edge: str) -> dict | None:
        for f in self.beside(edge):
            if f.get("cylinder") or f.get("cone"):
                return f
        return None

    def of_face(self, ref: dict, u: list[float]) -> list[tuple[float, float]]:
        """Where a face is along `u`: (place a dimension can start at, place in the net). A cylinder is met at its two sides and stands for its axis."""
        f = self.faces.get(ref.get("name"))
        if not f:
            return []
        if f.get("plane_normal"):
            return [(g.dot(f["point"], u),) * 2] if _same_way(f["plane_normal"], u) else []
        if f.get("cylinder") and abs(g.dot(g.unit(f["cylinder"]["axis"]), u)) < 1e-6:
            mid = g.dot(f["cylinder"]["origin"], u)
            return [(mid - f["cylinder"]["radius"], mid), (mid + f["cylinder"]["radius"], mid)]
        return []

    def of_point(self, ref: dict, u: list[float]) -> list[tuple[float, float]]:
        names = ref.get("edges") or []
        if not names:
            return []
        if ref.get("centre"):
            f = self.round_at(names[0])
            if not f:
                return []
            c = f.get("cylinder") or {"axis": f["cone"]["axis"], "origin": f["cone"]["apex"]}
            if abs(g.dot(g.unit(c["axis"]), u)) < 1e-6:
                return [(g.dot(c["origin"], u),) * 2]
            e = self.edges.get(names[0])
            return [(g.dot(e["mid"], u),) * 2] if e and _same_way(c["axis"], u) else []
        if ref.get("extreme"):
            f, e = self.round_at(names[0]), self.edges.get(names[0])
            if f and f.get("cylinder") and abs(g.dot(g.unit(f["cylinder"]["axis"]), u)) < 1e-6:
                mid = g.dot(f["cylinder"]["origin"], u)
                return [(mid - f["cylinder"]["radius"], mid), (mid + f["cylinder"]["radius"], mid)]
            return [(g.dot(e[k], u),) * 2 for k in ("start", "end")] if e and not f else []
        ends = [[self.edges[n]["start"], self.edges[n]["end"]] for n in names if n in self.edges]
        if len(ends) < 2 or len(ends) != len(names):
            return []
        for p in ends[0]:
            if all(any(g.norm(g.sub(p, q)) < TOL for q in e) for e in ends[1:]):
                return [(g.dot(p, u),) * 2]
        return []

    def stands(self, names: set[str], u: list[float], x: float) -> set[tuple]:
        """What of these faces and edges stands at `x` along `u`: flat faces, axes, the sides of rounds. Two features level with each other are not one."""
        def flat(f: dict) -> bool:
            return bool(f.get("plane_normal")) and _same_way(f["plane_normal"], u) and abs(g.dot(f["point"], u) - x) < TOL

        def whole(name: str) -> str:
            """A face that a later feature cut in pieces is still one; two pockets of one feature are not."""
            base, _, piece = name.partition("#")
            return base if set(re.findall(r"\bF(\d+):", piece)) - {base[1:].partition(":")[0]} else name
        out = {("edge", n) for n in names if n in self.edges and all(abs(g.dot(self.edges[n][k], u) - x) < TOL for k in ("start", "mid", "end"))}
        for n, f in self.faces.items():
            if n not in names and not any(e in self.edges and g.edge_touches(e, n) for e in names):
                continue
            c = f.get("cylinder") or (f.get("cone") and {"axis": f["cone"]["axis"], "origin": f["cone"]["apex"], "radius": 0.0})
            if flat(f):
                out.add(("flat", whole(n)))
            elif c and abs(g.dot(g.unit(c["axis"]), u)) < 1e-6:
                off, axis = x - g.dot(c["origin"], u), g.unit(c["axis"])
                foot = g.sub(c["origin"], [g.dot(c["origin"], axis) * v for v in axis])
                line = tuple(round(v + 0.00123, 2) for v in foot) + tuple(round(abs(v), 3) for v in axis)
                if min(abs(off), abs(abs(off) - c["radius"])) < TOL:
                    out.add(("axis" if abs(off) < TOL else "side", *line, round(off, 2) + 0.0))
        if not out:  # an edge along `u`: the faces it ends at
            tips = [self.edges[n][k] for n in names if n in self.edges for k in ("start", "end")]
            tips = [p for p in tips if abs(g.dot(p, u) - x) < TOL]
            for n, f in self.faces.items():
                if flat(f) and any(g.norm(g.sub(p, self.edges[e][k])) < TOL for e in self.edges if g.edge_touches(e, n) for k in ("start", "end") for p in tips):
                    out.add(("flat", whole(n)))
        return out

    def middle(self, ref: dict) -> list[float] | None:
        """A point reference as a point, where it is one without a direction."""
        at = [self.of_point(ref, [float(k == i) for k in range(3)]) for i in range(3)]
        return [a[0][1] for a in at] if all(len(a) == 1 for a in at) else None


def _ways(kind: dict, view: dict, part: _Part, ways: list[list[float]]) -> list[list[float]]:
    direction = kind.get("direction")
    if direction in ("horizontal", "vertical"):
        way = view["x" if direction == "horizontal" else "y"]
        return [u for u in ways if _same_way(u, way)]
    return ways  # aligned: the value tells


def _centre_ref(ref: dict) -> dict:
    """The middle of a round edge as a point reference."""
    of = next((ref[k] for k in ("point", "edge") if isinstance(ref.get(k), dict)), ref)
    return of if of.get("edges") else {"edges": [of["name"]] if of.get("name") else [], "centre": True}


def _names(k) -> set[str]:
    """The faces and edges a dimension refers to."""
    if isinstance(k, dict):
        return {k["name"]} if isinstance(k.get("name"), str) else {n for v in k.values() for n in _names(v)} | {n for n in k.get("edges") or [] if isinstance(n, str)}
    return {n for v in k for n in _names(v)} if isinstance(k, list) else set()


def _links(dim: dict, views: dict, part: _Part, ways: list) -> list[tuple[int, float, float, float, float]] | None:
    """The places a dimension joins: (direction, place, place) in the net, and where its two ends really stand. None: its references are not understood."""
    (kind, k), = dim["record"]["kind"].items()
    view = views.get(dim["record"].get("view") or dim.get("view"))
    if not view:
        return None
    of = part.of_face if kind == "faces" else part.of_point
    if kind in ("faces", "linear"):
        pairs = [(k["a"], k["b"], dim.get("value"))]
    elif kind == "centres":
        pairs = [(_centre_ref(k["a"]), _centre_ref(k["b"]), dim.get("value"))]
    elif kind == "length":
        e = part.edges.get(k["edge"].get("name"))
        if not e:
            return None
        pairs, of = [(e["start"], e["end"], dim.get("value"))], lambda p, u: [(g.dot(p, u),) * 2]
    elif kind == "chain":
        pairs = [(a, b, None) for a, b in zip(k["points"], k["points"][1:])]
    elif kind in ("baseline", "ordinate"):
        pairs = [(k["origin"], t, None) for t in k["targets"]]
    else:
        return None
    out = []
    for a, b, value in pairs:
        found = []
        for i, u in enumerate(ways):
            if not any(u is w for w in _ways(k, view, part, ways)):
                continue
            if kind != "faces" and k.get("direction") == "aligned" and not _along(part, of, a, b, u):
                continue
            for ra, na in of(a, u):
                for rb, nb in of(b, u):
                    if value is None and abs(ra - rb) > TOL or value is not None and abs(abs(ra - rb) - value) < TOL and value > TOL:
                        found.append((i, na, nb, *((na, nb) if value is None else (ra, rb))))
        if not found or len({(i, round(a_, 3), round(b_, 3)) for i, a_, b_, *_ in found}) != 1:
            return None
        out.append(found[0])
    return out


def _along(part: _Part, of, a, b, u: list[float]) -> bool:
    """Whether the straight way between two points runs along `u`."""
    pa, pb = (p if isinstance(p, list) else part.middle(p) for p in (a, b))
    return bool(pa and pb and g.norm(g.sub(pa, pb)) > TOL and _same_way(g.unit(g.sub(pa, pb)), u))


class _Net:
    def __init__(self):
        self.places: list[float] = []
        self.up: list[int] = []

    def at(self, x: float) -> int:
        for k, p in enumerate(self.places):
            if abs(p - x) < TOL:
                return self.root(k)
        self.places.append(x)
        self.up.append(len(self.up))
        return len(self.up) - 1

    def root(self, k: int) -> int:
        while self.up[k] != k:
            k = self.up[k]
        return k

    def join(self, a: float, b: float) -> None:
        a_, b_ = self.at(a), self.at(b)
        self.up[a_] = b_


NUM = r"(\d+(?:[.,]\d+)?)(?![\d.,]*\d)"


def _callout_said(callout: dict, text: str, count: int | None = None) -> bool:
    """Whether a note gives all sizes of a hole as the model has them, each with its sign, and none that it does not have."""
    form, extent = callout.get("form") or {}, callout.get("extent") or {}
    if extent.get("type") not in ("through", "blind") or any(k not in ("type", "diameter", "depth", "angle", "tip_angle") for k, v in form.items() if v is not None):
        return False
    rest, named = _without_thread(text, callout.get("thread"), callout.get("pitch"))
    if bool(callout.get("thread")) != named or re.search(r"\bM\s*\d", rest):
        return False
    said = _signed(rest)
    want = [(k, math.degrees(v) if k == "angle" else v) for k, v in form.items() if k not in ("type", "tip_angle") and v is not None]
    if extent["type"] == "blind":
        want.append(("depth", extent["depth"]))
    if callout.get("thread_depth"):
        want.append(("depth", callout["thread_depth"]))
    may = [("angle", math.degrees(form["tip_angle"]))] if form.get("tip_angle") else []
    (may if named else want).append(("diameter", callout["diameter"]))
    for needed, sizes in ((True, want), (False, may)):
        for k, w in sizes:
            at = next((n for n in said[k] if abs(n - w) < 0.0051), None)
            if at is not None:
                said[k].remove(at)
            elif needed:
                return False
    return not any(said.values()) and _times(text) == (count or callout.get("count", 1))


def _signed(text: str) -> dict[str, list[float]]:
    """The numbers of a note by their sign: diameters, depths, angles."""
    said = {"diameter": re.findall(r"[⌀Øø]\s*" + NUM, text), "angle": re.findall(NUM + r"\s*°", text),
            "depth": re.findall(r"(?:[↧↓]|\b(?:tiefe|depth))\s*" + NUM, text, re.I) + re.findall(NUM + r"\s*(?:mm\s*)?(?:tief|deep)\b", text, re.I)
            + re.findall(r"(?:[⌀Øø]\s*[\d.,]+|THREAD)(?:\s*-?\s*\d?[A-Za-z]+\d*)?\s*[×xX]\s*" + NUM + r"(?!\s*°)", text)}
    return {k: [float(n.replace(",", ".")) for n in v] for k, v in said.items()}


def _without_thread(text: str, thread: str | None, pitch: float | None) -> tuple[str, bool]:
    """The note with its thread taken out, and whether that was this one. “M8 × 12” is 12 deep, “M8×1” another thread than M8."""
    if not thread:
        return text, False
    size, _, fine = thread.replace("×", "x").replace(",", ".").replace(" ", "").partition("x")
    m = re.search(re.escape(size).replace(r"\.", "[.,]") + r"(?![\d.,]*\d)(?:\s*[×xX]\s*" + NUM + ")?", text)
    if not m:
        return text, False
    said = float(m.group(1).replace(",", ".")) if m.group(1) else None
    if said is not None and abs(said - float(fine or pitch or -1)) < 0.0051:
        return text[:m.start()] + "THREAD" + text[m.end():], True
    if fine and float(fine) != _coarse(size):
        return text, False
    end = m.start() + len(size)  # a comma is as long as a point
    return text[:m.start()] + "THREAD" + text[end:], said is None or said not in FINE


FINE = (0.2, 0.25, 0.35, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)  # mm: “M8×1” names a pitch; a depth this small is read as one, too


def _coarse(size: str) -> float | None:
    return {"M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75, "M14": 2.0, "M16": 2.0, "M20": 2.5, "M24": 3.0, "M30": 3.5}.get(size)


def _chamfer_said(legs: list[float], text: str) -> int:
    """For how many chamfers with these two legs a note stands: “2×45°” is one of 2 mm, “2× 1×45°” two of 1 mm; 0 when it says something else."""
    m = re.fullmatch(r"\s*(?:(\d+)\s*[×xX]\s*)?(?:(C)\s*" + NUM + "|" + NUM + r"\s*[×xX]\s*" + NUM + r"\s*(°)?)\s*", text)
    if not m or len(legs) != 2:
        return 0
    count, equal, size, second, degrees = int(m.group(1) or 1), m.group(2), *(float((v or "0").replace(",", ".")) for v in (m.group(3) or m.group(4), m.group(5))), m.group(6)
    for one, other in (legs, legs[::-1]):
        if equal:
            second = one
        want, near = (math.degrees(math.atan2(other, one)), 0.051) if degrees else (other, 0.0051)
        if abs(size - one) < 0.0051 and abs(second - want) < near:
            return count
    return 0


WARNINGS = {"general_tolerance", "surface"}  # the sizes are all there, but the drawing leaves something for the workshop to ask


def _status(findings: list[dict], unsure) -> str:
    if any(f["kind"] not in WARNINGS for f in findings):
        return "fail"
    return "warn" if findings else "not_checked" if unsure else "ok"


def judge(data: dict) -> dict:
    """Findings (what is missing) and what could not be checked."""
    missing, unsure = [], []
    names, callouts = ({int(n): v for n, v in data[k].items()} for k in ("features", "callouts"))  # also when it was kept as JSON

    def called(n) -> str:
        return f"{names.get(n, 'feature')} (F{n})" if n is not None else "a face without a feature"

    def lacks(feature, what: str, message: str, way: str | None = None) -> None:
        missing.append({"feature": feature, "name": names.get(feature), "kind": what, "direction": way, "message": message})
    for message in _overlaps(data):
        lacks(None, "overlap", message)
    for why in data.get("marks", {}).get("datums", []):
        lacks(None, "datum", why)
        missing[-1]["source"] = "SolidCraft: drawing.check"
    said, unread = drawing_marks.general(data)
    if said:
        lacks(None, "general_tolerance", said)
        missing[-1]["source"] = drawing_marks.GENERAL_SOURCE
    if len(data["bodies"]) != 1 or data["bodies"][0][1]:
        return {"status": _status(missing, True), "findings": missing, "not_checked": ([unread] if unread else []) + ["only drawings of one part are checked: this one shows "
                                                                         + ("none" if not data["bodies"] else f"{len(data['bodies'])} bodies" if len(data["bodies"]) > 1
                                                                            else "a body inside a component")]}
    if unread:
        unsure.append(unread)
    part = _Part(data)
    rough, unknown = drawing_marks.surfaces(data, part, _names)
    for message in rough:
        lacks(None, "surface", message)
        missing[-1]["source"] = drawing_marks.SURFACE_SOURCE
    unsure += unknown
    if len(part.faces) != len(data["faces"]):
        unsure.append("faces without a name of their own: their sizes and positions were not checked")
    faces = list(part.faces.values())
    for n in dict.fromkeys(_feature(f["name"]) for f in faces if re.search(r"(?:^|\|)F\d+:face:\d+", f["name"])):
        unsure.append(f"{called(n)}: an imported body, it does not say what is a thread, a countersink or a chamfer: check those on the drawing yourself")
    for f in faces:
        f["feature"] = _feature(f["name"])
        f["blend"] = ":blend(" in f["name"]

    # sizes that notes give
    noted, note_of, notes_at = set(), {}, []
    used: set[str] = set()  # notes on a thread or a chamfer, which say nothing about the hole beside it
    for n in data["notes"]:
        anchor = (n.get("record") or {}).get("anchor") or {}
        ref = next((v for a in anchor.values() if isinstance(a, dict) for v in a.values() if isinstance(v, dict) and v.get("name")), None)
        if ref and n.get("status") == "ok":
            for feature in dict.fromkeys([_feature(ref["name"]), *(f["feature"] for f in part.beside(ref["name"]) if f.get("cylinder") or f.get("cone"))]):
                note_of.setdefault(feature, []).append(n.get("text") or "")
            notes_at.append(({ref["name"]} | {f["name"] for f in part.beside(ref["name"])}, n.get("text") or ""))

    def tip(f: dict):
        return _tip(f, part)

    def drilled(feature: int, c: dict) -> int | None:
        """How many holes of this kind the part really has, copies by a pattern or mirror included; None when some of them end otherwise."""
        there = {}
        for f in faces:
            if f["feature"] == feature and not _far(f):
                there.setdefault(_instance(f["name"]), []).append(f)
        holes = [fs for (point, _), fs in there.items() if (not c.get("points") or point in c["points"])
                 and any(f.get("cylinder") and abs(f["cylinder"]["radius"] - c["diameter"] / 2.0) < 0.0051 for f in fs)]
        blind = c["extent"].get("type") == "blind"
        if any(blind != any(":bore:base" in f["name"] or tip(f) for f in fs) for fs in holes):
            return None
        return len(_lines([next(f for f in fs if f.get("cylinder") and abs(f["cylinder"]["radius"] - c["diameter"] / 2.0) < 0.0051) for fs in holes], part)) or c.get("count", 1)

    def alike(c: dict) -> dict:
        return {k: v for k, v in c.items() if k not in ("count", "points")}
    for feature, kinds in callouts.items():
        for c in kinds:
            c["count"] = drilled(feature, c)
    for feature, kinds in callouts.items():
        def given(c: dict) -> bool:  # by a note on this feature, or one on another feature with the same hole that counts them all
            others = [(n, o) for n, os in callouts.items() for o in os if alike(o) == alike(c) and o["count"]]
            total = sum(o["count"] for _, o in others)
            return bool(c["count"]) and (any(_callout_said(c, t) for t in note_of.get(feature, []))
                                         or any(_callout_said(c, t, total) for n, _ in others for t in note_of.get(n, [])))
        if all(given(c) for c in kinds):
            noted.add(feature)

    def ends(f: dict) -> tuple[float, float]:
        """How far a round goes along its axis, from its own origin."""
        c = f["cylinder"]
        at = [g.dot(g.sub(e[k], c["origin"]), g.unit(c["axis"])) for m, e in part.edges.items() if g.edge_touches(m, f["name"]) for k in ("start", "end")]
        return (min(at), max(at)) if at else (0.0, 0.0)

    def said_of(f: dict, text: str, thread: dict | None = None, long: float = 0.0) -> bool:
        """Whether a note on a round without a hole feature gives its diameter or thread, and nothing it does not have. A depth has to be its own."""
        rest, named = _without_thread(text, thread["designation"], thread.get("pitch")) if thread else (text, False)
        said, low_high = _signed(rest), ends(f)
        lengths = [low_high[1] - low_high[0]] + ([long] if thread else [])
        sizes = [d for d in said["diameter"] if abs(d / 2.0 - f["cylinder"]["radius"]) < 0.0051]
        return bool(named if thread else sizes) and not re.search(r"\bM\s*\d", rest) and len(sizes) == len(said["diameter"]) and not said["angle"] \
            and all(any(abs(d - w) < 0.0051 for w in lengths) for d in said["depth"]) and (not said["depth"] or not f["bore"] or f["name"] in floored or bool(thread) and abs(
                said["depth"][0] - long) < 0.0051)

    # rounds with a floor or a drill tip at one end: only these have a depth
    floored = {f["name"] for f in faces if f.get("cylinder") and f["bore"] and any(o is not f and (tip(o) or o.get("plane_normal") and _enclosed(o, part))
               for m in part.edges if g.edge_touches(m, f["name"]) for o in part.beside(m))}

    # threads: the ones of a hole are in its callout, the others stand on a round of their own
    threaded: set[str] = set()
    bare: dict[str, list] = {}
    for t in data.get("threads", []):
        axis = g.unit(t["axis"])
        on = [f for f in faces if f.get("cylinder") and _same_way(f["cylinder"]["axis"], axis) and _off_axis(f["cylinder"]["origin"], t["axis_point"], axis) < TOL
              and abs(f["cylinder"]["radius"] - t["radius"]) < 0.05 and not _far(f)]
        base = g.dot(t["axis_point"], axis)
        on = [f for f in on if min(_along_axis(f, axis, part)[1] - base, t["end"]) - max(_along_axis(f, axis, part)[0] - base, t["start"]) > TOL]
        if not any(c.get("thread") and c["count"] for n in {t["feature"], *(f["feature"] for f in on)} for c in callouts.get(n, [])):
            bare.setdefault(t["designation"], []).append((t, on))
    for designation, all_ in bare.items():
        counts, partial = [], []
        for t, on in all_:
            axis = g.unit(t["axis"])
            length = [g.dot(g.sub(e[k], t["axis_point"]), axis) for f in on for n, e in part.edges.items() if g.edge_touches(n, f["name"]) for k in ("start", "end")]
            long = min(max(length), t["end"]) - max(min(length), t["start"]) if length else 0.0
            own = [x for at, x in notes_at if any(f["name"] in at and said_of(f, x, t, long) for f in on)]
            used |= set(own)
            counts.append(max((_times(x) for x in own), default=0))
            if not length or min(length) < t["start"] - 0.05 or max(length) > t["end"] + 0.05:
                partial += [] if any(_signed(_without_thread(x, designation, t.get("pitch"))[0])["depth"] for x in own) else [t["feature"]]
        if sum(counts) == len(all_):
            threaded |= {f["name"] for _, on in all_ for f in on}
        else:
            open_ = dict.fromkeys(t["feature"] for (t, _), n in zip(all_, counts) if not n) or {all_[0][0]["feature"]: None}
            for feature in open_:
                lacks(feature, "size" if not sum(counts) else "count", f"{called(feature)}: the thread {designation} is not given"
                      + (f" for each: {len(all_)} of them, the notes count {sum(counts)}" if sum(counts) else ""))
        for feature in dict.fromkeys(partial):
            unsure.append(f"{called(feature)}: the length of the thread {designation} was not checked")

    # the directions of the part: the normals of its flat faces, and the ways of the views across a bore
    ways: list[list[float]] = []

    def way(u: list[float]) -> None:
        if not any(_same_way(u, w) for w in ways):
            ways.append(u if max(u, key=abs) > 0 else g.scale(u, -1.0))
    normals = [g.unit(f["plane_normal"]) for f in faces if f.get("plane_normal") and not f["blend"]]
    for u in sorted(normals, key=lambda u: max(abs(v) for v in u) < 1.0 - 1e-9):  # the directions of the model first, faces across them are sloped
        if all(abs(g.dot(u, w)) < 1e-6 for w in ways):
            way(u)
    rounds = [f for f in faces if f.get("cylinder")]
    for f in rounds:
        axis = g.unit(f["cylinder"]["axis"])
        for v in data["views"].values():
            for u in (v["x"], v["y"]):
                if len([w for w in ways if abs(g.dot(w, axis)) < 1e-6]) < 2 and abs(g.dot(u, axis)) < 1e-6:
                    way(u)
        across_it = [w for w in ways if abs(g.dot(w, axis)) < 1e-6]
        if len(across_it) == 1 and all(abs(g.dot(w, axis)) < 1e-6 or _same_way(w, axis) for w in ways):  # a turned part needs one view only
            way(g.cross(axis, across_it[0]))

    # what the dimensions say
    nets, sized, spans, angled, pitched, across = [_Net() for _ in ways], [], [], [], [], []
    joined: list[tuple[dict, int, tuple, tuple]] = []  # what each dimension joins, for the ones that say it again
    circled: list[tuple[dict, set[str]]] = []  # the faces each diameter, radius or cone angle stands on
    seen: list[set[str]] = [set() for _ in ways]  # the faces and edges that dimensions in each direction refer to
    for d in data["dims"]:
        (kind, k), = d["record"]["kind"].items()
        text = d.get("text") or ""
        if d.get("status") != "ok":
            unsure.append(f"dimension {text or d.get('dimension')}: " + ("its text was written by hand, it counts for nothing here" if d.get("status") == "overridden"
                                                                         else f"it no longer stands with the model ({d.get('status')})"))
            continue
        if d["record"].get("role") == "auxiliary":  # in brackets: for information, it does not define anything
            continue
        if kind in ("radial", "cylinder", "torus", "cone", "sphere"):
            ref = k.get("edge") or k.get("face")
            beside = part.beside(ref["name"]) if "edge" in k else [f for f in (part.faces.get(ref["name"]),) if f]
            circled.append((d, {f["name"] for f in beside}))
            sized.append((kind, beside, _radius(d), _times(text), ref["name"]))
        elif kind == "pitch":
            pitched.append(k["circle"])
        elif kind == "angle":
            angled += [arm["name"] for arm in (k["a"], k["b"]) if isinstance(arm, dict) and arm.get("name")]
        else:
            links = _links(d, data["views"], part, ways)
            if links is None:
                unsure.append(f"dimension {text}: what it measures was not understood, it counts for nothing here")
                continue
            for i, a, b, *stand in links:
                nets[i].join(a, b)
                across.append((i, a, b))
                joined.append((d, i, *((x, part.stands(_names(k), ways[i], x)) for x in stand)))
                seen[i] |= _names(k)
            if kind == "linear" and len(links) == 1:
                spans.append((links[0][:3], *(set(k[e].get("edges") or []) for e in "ab")))

    # a dimension across an axis that a centre line shows: its two ends are the same way from it
    for c in data["lines"]:
        if c.get("status", "ok") != "ok":
            unsure.append(f"a centre line that no longer stands with the model ({c['status']}): symmetry about it does not count")
            continue
        tips = [part.middle(c["record"][k]) if isinstance(c.get("record", {}).get(k), dict) else None for k in ("a", "b")]
        tips = [p or c.get(k) for p, k in zip(tips, ("a", "b"))]
        if not all(isinstance(p, list) and len(p) == 3 for p in tips):
            unsure.append("a centre line whose ends were not understood: symmetry about it does not count")
            continue
        view = data["views"].get(c["record"].get("view") or c.get("view"))
        for i, u in enumerate(ways):
            mid = g.dot(tips[0], u)
            if view and abs(g.dot(u, g.cross(view["x"], view["y"]))) < 1e-6 and abs(mid - g.dot(tips[1], u)) < TOL:
                for j, a, b in across:
                    if i == j and abs((a + b) / 2.0 - mid) < TOL and abs(a - b) > TOL:
                        nets[i].join(a, mid)

    def stands_for(some: list[dict], r: float) -> int:
        """For how many of these the diameters stand. Two on the same one count once."""
        out = 0
        for line in _lines(some, part):
            on = {o["name"] for o in some if _same_line(o, line, part)}
            out += max([n for _, beside, r_, n, _ in sized if abs(r_ - r) < TOL and any(b["name"] in on for b in beside)]
                       + [_times(t) for at, t in notes_at if at & on and line["feature"] not in callouts and said_of(line, t)], default=0)
        return out

    def like(f: dict, everywhere: bool) -> list[dict]:
        return [o for o in faces if o.get("cylinder") and not o["blend"] and o["bore"] == f["bore"] and abs(o["cylinder"]["radius"] - f["cylinder"]["radius"]) < TOL
                and (o["name"] in closed if everywhere else o["feature"] == f["feature"] and (o["name"] in closed) == (f["name"] in closed))]

    def diameter_given(f: dict) -> int:
        return 10**6 if f["name"] in threaded else stands_for(like(f, False), f["cylinder"]["radius"])

    def pool(f: dict) -> tuple[int, int]:
        """How many bores of this size the part has, and how many the diameters on them count, whichever feature made them."""
        same = like(f, True)
        return len(_lines(same, part)), stands_for(same, f["cylinder"]["radius"])

    # a depth in the note of a bore without a hole feature places its floor
    for f in faces:
        if f["name"] in floored and f["feature"] not in callouts and any(f["name"] in at and said_of(f, x) and _signed(x)["depth"] for at, x in notes_at):
            i = next((i for i, w in enumerate(ways) if _same_way(w, f["cylinder"]["axis"])), None)
            if i is not None:
                from_ = g.dot(f["cylinder"]["origin"], ways[i])
                along = g.dot(g.unit(f["cylinder"]["axis"]), ways[i])
                nets[i].join(*(from_ + x * along for x in ends(f)))
                seen[i] |= {f["name"]} | {o["name"] for m in part.edges if g.edge_touches(m, f["name"]) for o in part.beside(m)}

    # what has to have a place: (direction, place, feature)
    asked: list[tuple[int, float, int | None]] = []
    closed = {n for n in part.faces for e in part.edges.values() if g.norm(g.sub(e["start"], e["end"])) < 1e-6 and g.edge_touches(e["name"], n)}
    groups: dict[tuple, list[dict]] = {}
    for f in faces:
        feature = f["feature"]
        if f.get("plane_normal"):
            if f["blend"]:
                groups.setdefault(("chamfer", feature), []).append(f)
            elif feature not in noted or _far(f):
                i = next((i for i, w in enumerate(ways) if _same_way(w, f["plane_normal"])), None)
                if i is None:
                    unsure.append(f"{called(feature)}: a sloped face, its angle and position were not checked")
                else:
                    asked.append((i, g.dot(f["point"], ways[i]), feature))
        elif f.get("cylinder"):
            if f["bore"] is None:
                unsure.append(f"{called(feature)}: a round face of which bore or boss was not certain")
            elif f["blend"]:
                groups.setdefault(("round", feature, round(f["cylinder"]["radius"], 3)), []).append(f)
            elif f["name"] in closed:
                groups.setdefault(("bore" if f["bore"] else "boss", feature, round(f["cylinder"]["radius"], 3), _far(f)), []).append(f)
            else:
                groups.setdefault(("arc", feature, round(f["cylinder"]["radius"], 3)), []).append(f)
        elif f.get("torus") and f["blend"]:
            groups.setdefault(("round", feature, round(f["torus"]["minor"], 3)), []).append(f)
        elif f.get("cone"):
            groups.setdefault(("chamfer" if f["blend"] else "cone", feature), []).append(f)
        else:
            unsure.append(f"{called(feature)}: a {f.get('surface_type') or 'curved'} face, its size and position were not checked")

    def middles(f: dict, but: list[list[float]] = ()) -> None:
        c = f["cylinder"]
        axis = g.unit(c["axis"])
        if not all(abs(g.dot(w, axis)) < 1e-6 or _same_way(w, axis) for w in ways):
            unsure.append(f"{called(f['feature'])}: it runs at an angle, which was not checked")
        free = []
        for i, w in enumerate(ways):
            if abs(g.dot(w, axis)) < 1e-6 and all(abs(g.dot(w, ways[k])) < 1e-6 for k in free):
                free.append(i)
        if len(free) < 2:
            unsure.append(f"{called(f['feature'])}: no two directions to place it in, its position was not checked")
        for i in free:
            if not any(_same_way(ways[i], n) for n in but):
                asked.append((i, g.dot(c["origin"], ways[i]), f["feature"]))

    # floors of blind holes and pockets: level with something else is no depth
    floors: dict[tuple, list] = {}
    for f in faces:
        if f.get("plane_normal") and not f["blend"]:
            i = next((i for i, w in enumerate(ways) if _same_way(w, f["plane_normal"])), None)
            on = {m for m in part.edges if g.edge_touches(m, f["name"])}
            if i is not None and _enclosed(f, part):
                floors.setdefault((i, round(g.dot(f["point"], ways[i]), 3)), []).append((f["feature"] if f["feature"] not in noted or _far(f) else None, on | {f["name"]}))
    chamfers: dict[tuple, list] = {}  # by size: the feature of each and how many the note on it counts
    for key, group in groups.items():
        what, feature, n = key[0], key[1], len(_chains(group, part)) if key[0] in ("round", "chamfer") else len(group)
        if what in ("bore", "boss"):
            for f in group:
                middles(f)
            lines = len(_lines(group, part))
            given = lines if feature in noted and not _far(group[0]) else max(diameter_given(f) for f in group)
            if given < lines:
                there, counted = pool(group[0])
                given = lines if counted >= there else given
            if not given:
                lacks(feature, "size", f"{called(feature)}: diameter {2 * key[2]:g} mm is not given")
            elif given < lines:
                lacks(feature, "count", f"{called(feature)}: {lines} of them, the diameter {2 * key[2]:g} mm is given for {given}: add “{lines}×”")
        elif what == "arc":
            for f in group:
                c = f["cylinder"]
                flats = [p for p in faces if p.get("plane_normal") and any(g.edge_touches(e, p["name"]) and g.edge_touches(e, f["name"]) for e in part.edges)
                         and abs(abs(g.dot(g.sub(p["point"], c["origin"]), p["plane_normal"])) - c["radius"]) < TOL]
                middles(f, [p["plane_normal"] for p in flats])
                width = any(_same_way(ways[i], p["plane_normal"]) and abs(abs(a - b) - 2 * c["radius"]) < TOL
                            and abs((a + b) / 2.0 - g.dot(c["origin"], ways[i])) < TOL for i, a, b in across for p in flats)
                if not width and not diameter_given(f):
                    lacks(feature, "size", f"{called(feature)}: radius {key[2]:g} mm is not given")
                else:  # the flats that run into it are as far from its middle as it is round
                    for p in flats:
                        i = next((i for i, w in enumerate(ways) if _same_way(w, p["plane_normal"])), None)
                        if i is not None:
                            nets[i].join(g.dot(p["point"], ways[i]), g.dot(c["origin"], ways[i]))
        elif what == "round":
            given = sum(max((t for _, beside, r, t, _ in sized if abs(r - key[2]) < TOL and any(b in chain for b in beside)), default=0) for chain in _chains(group, part))
            if given < n:
                lacks(feature, "size" if not given else "count", f"{called(feature)}: {n} rounds of {key[2]:g} mm, "
                      + (f"given for {given}" if given else "the radius is not given"))
        elif what == "chamfer":
            for chain in _chains(group, part):
                f = max(chain, key=lambda f: bool(f.get("plane_normal")))
                on = {m: e for m, e in part.edges.items() if g.edge_touches(m, f["name"])}
                beside_chain = {m for m in part.edges for o in chain if g.edge_touches(m, o["name"])}
                legs = tuple(sorted(round(v, 3) for v in _legs(f, list(on.values()), ways)))
                if len(legs) != 2:
                    unsure.append(f"{called(feature)}: a chamfer whose size was not recognized")
                    continue
                given = {i for (i, a, b), at, to in spans if at & beside_chain and to & beside_chain and any(abs(abs(a - b) - v) < TOL for v in legs)}
                if len(given) > 1 or given and any(n in beside_chain or n == f["name"] for n in angled):
                    continue  # by dimensions of its own: both legs, or one and an angle
                own = {o["name"] for o in chain}
                used |= {t for at, t in notes_at if at & own and _chamfer_said(list(legs), t)}
                chamfers.setdefault(legs, []).append((feature, max((_chamfer_said(list(legs), t) for at, t in notes_at if at & own), default=0)))
        elif feature not in noted or any(_far(f) for f in group):  # a cone that is no chamfer: a countersink, a drill tip, a taper
            for f in group:
                i = next((i for i, w in enumerate(ways) if _same_way(w, f["cone"]["axis"])), None)
                if tip(f) and i is not None and feature not in noted:  # it ends in its point: the hole is as deep as its rim
                    x = g.dot(tip(f)[0]["start"], ways[i])
                    asked.append((i, x, feature))
                    floors.setdefault((i, round(x, 3)), []).append((feature, set(tip(f)[1])))
            sinks = [f for f in group if not tip(f) and (feature not in noted or _far(f))]
            if not sinks:
                continue
            wide = max((e["length"] / (2 * math.pi) for f in sinks for m, e in part.edges.items() if g.edge_touches(m, f["name"]) and len(part.beside(m)) > 1), default=0.0)
            on = [(kind, r, t) for kind, beside, r, t, _ in sized if any(b in sinks for b in beside)]
            if feature in callouts:
                if not any(kind == "cone" for kind, *_ in on) or sum(t for kind, r, t in on if kind == "radial" and abs(r - wide) < 0.0051) < len(sinks):
                    lacks(feature, "size", f"{called(feature)}: its countersink or drill tip is given neither by a note with the hole's sizes nor by diameter and angle")
            else:
                unsure.append(f"{called(feature)}: a cone, its size was not checked")
    for kind, beside, r, times, _ in sized:
        if kind == "cone" or any(b.get("cone") for b in beside):  # an angle, or the rim of a countersink
            continue
        there = [f for f in faces if any(abs(v - r) < TOL for v in ((f.get("cylinder") or {}).get("radius", -1.0), (f.get("torus") or {}).get("minor", -1.0)))]
        if times > max(len(there), 1):
            lacks(beside[0]["feature"] if beside else None, "count", f"{called(beside[0]['feature'] if beside else None)}: a dimension counts {times}× a radius of {r:g} mm, the part has {len(there)}")
    for legs, those in chamfers.items():
        size, counts = " × ".join(f"{v:g}" for v in dict.fromkeys(legs)), sum(n for _, n in those)
        if counts > len(those):
            lacks(those[0][0], "count", f"{called(those[0][0])}: the notes count {counts} chamfers of {size} mm, the part has {len(those)}")
        elif counts < len(those):
            for feature in dict.fromkeys(f for f, n in those if not n) or [those[0][0]]:
                lacks(feature, "count" if counts else "size", f"{called(feature)}: the chamfer ({size} mm) is not given"
                      + (f" for each: {len(those)} of them, the notes count {counts}" if counts else ""))
    for feature, kinds in callouts.items():
        if feature in noted:
            continue
        for t in [t for t in note_of.get(feature, []) if t not in used and not drawing_marks.only_roughness(t)]:
            unsure.append(f"{called(feature)}: the note “{' / '.join(t.splitlines())}” does not give the sizes of the hole as the model has them")
        for callout in kinds:
            if callout.get("thread"):
                lacks(feature, "size", f"{called(feature)}: the thread {callout['thread']} is not given")
            elif (callout.get("extent") or {}).get("type") == "blind" and not any(
                    f["feature"] == feature and (f.get("plane_normal") or f.get("cone")) for f in faces):
                lacks(feature, "size", f"{called(feature)}: the depth {callout['extent']['depth']:g} mm is not given")

    # a pitch circle with its diameter places its holes about its middle
    for c in data["circles"]:
        record = c.get("record") or {}
        if c.get("status", "ok") != "ok" or record.get("id") not in pitched:
            continue
        found = [part.round_at(h.get("name", "")) for h in record.get("holes", [])]
        if not found or any(f is None or not f.get("cylinder") and not f.get("cone") for f in found):
            unsure.append("a pitch circle whose holes were not understood: it places nothing here")
            continue
        at = [(f.get("cylinder") or {"origin": f["cone"]["apex"], "axis": f["cone"]["axis"]}) for f in found]
        axis = g.unit(at[0]["axis"])
        flat = [g.sub(p["origin"], g.scale(axis, g.dot(p["origin"], axis))) for p in at]
        mid = [sum(p[k] for p in flat) / len(flat) for k in range(3)]
        free = [i for i, w in enumerate(ways) if abs(g.dot(w, axis)) < 1e-6]
        e1 = g.unit(g.sub(flat[0], mid))
        e2 = g.cross(axis, e1)
        turns = sorted(math.atan2(g.dot(g.sub(p, mid), e2), g.dot(g.sub(p, mid), e1)) % (2 * math.pi) for p in flat)
        even = all(abs((b - a) - 2 * math.pi / len(flat)) < 1e-4 for a, b in zip(turns, turns[1:]))
        straight = any(abs(g.dot(g.sub(p, mid), ways[i])) < TOL for p in flat for i in free)
        if len({round(g.norm(g.sub(p, mid)), 3) for p in flat}) != 1 or not even or not straight:
            unsure.append("a pitch circle whose holes are not evenly spaced from an axis: the angles were not checked")
        for i in free:
            for p in flat:
                nets[i].join(g.dot(p, ways[i]), g.dot(mid, ways[i]))

    for (i, x), there in floors.items():
        for feature in dict.fromkeys(f for f, _ in there if f is not None):
            if any(refs & seen[i] for f, refs in there if f == feature):
                continue
            if any(refs & seen[i] for f, refs in there if f is not None):
                unsure.append(f"{called(feature)}: its floor is level with that of another feature that has a dimension: whether that stands for both was not checked")
            elif any(i == j and min(abs(a - x), abs(b - x)) < TOL for j, a, b in across):  # else the net says below that it has no place
                lacks(feature, "size", f"{called(feature)}: its depth is not given, no dimension goes to its floor (at {x:g} along {_axis_name(ways[i])})", _axis_name(ways[i]))

    for feature, what, message in _twice(part, ways, joined, circled) + _chains_closed(ways, joined):
        lacks(feature, what, message)
    for feature in sorted(noted):
        valid = [t for t in note_of.get(feature, []) if any(_callout_said(c, t) for c in callouts[feature])]
        if len(valid) > len(callouts[feature]):
            lacks(feature, "double", f"{called(feature)}: {len(valid)} notes give the same sizes of the hole: " + ", ".join(f"“{' / '.join(t.splitlines())}”" for t in valid))
        told = [v for c, x in ((c, x) for c in callouts[feature][:1] for x in valid) for v in _signed(_without_thread(x, c.get("thread"), c.get("pitch"))[0])["diameter"]]
        for d, on in circled:
            if any(part.faces[n]["feature"] == feature and not _far(part.faces[n]) for n in on) and any(abs(2 * _radius(d) - v) < TOL for v in told) \
                    and "cone" not in d["record"]["kind"]:
                lacks(feature, "double", f"{called(feature)}: the diameter “{d.get('text')}” is also in the note of the hole")

    # the net: what is not joined to the outer faces has no position
    for i, u in enumerate(ways):
        net, here = nets[i], [(x, f) for j, x, f in asked if j == i]
        if not here:
            continue
        flats = [g.dot(f["point"], u) for f in faces if f.get("plane_normal") and not f["blend"] and _same_way(f["plane_normal"], u)]
        roots = {net.at(x) for x, _ in here}
        size = {r: sum(net.at(x) == r for x, _ in here) for r in roots}
        if flats:
            low, high = net.at(min(flats)), net.at(max(flats))
        else:  # nothing flat across a turned part: its thickest round
            thick = max((f for f in rounds if not f["blend"] and not f["bore"] and abs(g.dot(g.unit(f["cylinder"]["axis"]), u)) < 1e-6),
                        key=lambda f: f["cylinder"]["radius"], default=None)
            low = high = net.at(g.dot(thick["cylinder"]["origin"], u)) if thick else max(size, key=size.get)
        turned = max((f for f in rounds if f["name"] in closed and not f["bore"] and abs(g.dot(g.unit(f["cylinder"]["axis"]), u)) < 1e-6),
                     key=lambda f: f["cylinder"]["radius"], default=None)
        if turned and all(abs(x - g.dot(turned["cylinder"]["origin"], u)) < turned["cylinder"]["radius"] + TOL for x in flats):
            low = high = net.at(g.dot(turned["cylinder"]["origin"], u))
        base = low if size.get(low, 0) >= size.get(high, 0) else high
        if low != high:
            lacks(None, "overall", f"the overall size along {_axis_name(u)} is not given: its two outer faces are not joined by dimensions", _axis_name(u))
        for feature in dict.fromkeys(f for x, f in here if net.at(x) not in (low, high)):
            at = sorted({round(x, 3) for x, f in here if f == feature and net.at(x) not in (low, high)})
            lacks(feature, "position", f"{called(feature)}: no position along {_axis_name(u)} (at {', '.join(f'{x:g}' for x in at)})", _axis_name(u))
    unsure = list(dict.fromkeys(unsure))
    return {"status": _status(missing, unsure), "findings": missing, "not_checked": unsure}


def _one_place(a: tuple, b: tuple) -> bool:
    return abs(a[0] - b[0]) < TOL and bool(a[1] & b[1])


def _said_by(d: dict, a: tuple, b: tuple) -> str:
    return d.get("text") or f"{abs(a[0] - b[0]):g}"  # a row of dimensions made as one has no text of its own


def _twice(part: _Part, ways: list, joined: list, circled: list) -> list[tuple]:
    """Dimensions that give the same size of the same faces again. Two bores in line, each dimensioned from the same edge, are not that."""
    out = []

    for n, (d, i, a, b) in enumerate(joined):
        for e, j, a_, b_ in joined[:n]:
            if e is not d and i == j and (_one_place(a, a_) and _one_place(b, b_) or _one_place(a, b_) and _one_place(b, a_)):
                out.append((None, "double", f"“{_said_by(e, a_, b_)}” and “{_said_by(d, a, b)}” along {_axis_name(ways[i])} give the same size twice "
                                            f"({min(a[0], b[0]):g} to {max(a[0], b[0]):g})"))
                break
    for n, (d, on) in enumerate(circled):
        for e, on_ in circled[:n]:
            (angle, v), (angle_, v_) = (("cone" in x["record"]["kind"], _radius(x)) for x in (d, e))
            ball = all("sphere" in x["record"]["kind"] for x in (d, e))
            same = {f for f in on & on_ if angle or ball or any(abs(v - (part.faces[f].get(s) or {}).get(r, -1.0)) < TOL
                                                                 for s, r in (("cylinder", "radius"), ("torus", "minor"))) or part.faces[f].get("cone")}
            if angle == angle_ and abs(v - v_) < TOL and same:
                out.append((part.faces[min(same)]["feature"], "double", f"“{e.get('text')}” and “{d.get('text')}” give the same round twice"))
                break
    return out


def _radius(d: dict) -> float:
    """What a dimension on a round says as a radius (a cone angle stays as it is)."""
    (kind, k), = d["record"]["kind"].items()
    return d["value"] / (2.0 if kind == "cylinder" or k.get("diameter") else 1.0)


def _chains_closed(ways: list, joined: list) -> list[tuple]:
    """Dimensions that follow from others: with all of them on the sheet their tolerances contradict each other."""
    out = []
    for i, u in enumerate(ways):
        places, ties = [], []  # ties: place, place, text
        for d, j, a, b in joined:
            if i != j or not a[1] or not b[1]:  # an end that is not known closes nothing
                continue
            at = []
            for end in (a, b):
                k = next((k for k, p in enumerate(places) if _one_place(p, end)), len(places))
                places[k:k + 1] = [(end[0], end[1] | (places[k][1] if k < len(places) else set()))]
                at.append(k)
            if at[0] == at[1] or any({p, q} == set(at) for p, q, _ in ties):
                continue  # the same distance again: not a chain
            way, reached = [(at[0], [])], {at[0]}
            while way and way[0][0] != at[1]:
                x, texts = way.pop(0)
                for p, q, t in ties:
                    y = q if p == x else p if q == x else None
                    if y is not None and y not in reached:
                        reached.add(y)
                        way.append((y, texts + [t]))
            if way:
                out.append((None, "chain", f"closed chain along {_axis_name(u)}: “{_said_by(d, a, b)}” follows from " + ", ".join(f"“{t}”" for t in way[0][1])
                            + ": leave one out or put it in brackets"))
            ties.append((*at, _said_by(d, a, b)))
    return out


def _overlaps(data: dict) -> list[str]:
    """Texts of dimensions and notes that lie on each other or are crossed by the lines of another, and dimension lines on each other."""
    items = []
    for x in data["dims"] + data["notes"]:
        paper = x.get("layout") or {}
        items.append((x.get("sheet"), " / ".join((x.get("text") or "").splitlines()), [b for b in [*(paper.get("text_boxes") or []), paper.get("text_box")] if b],
                      [s for k in ("dimension_lines", "extension_lines", "leaders") for line in paper.get(k) or [] for s in zip(line, line[1:])],
                      [_between(s, [a["tip"] for a in paper.get("arrows") or [] if a.get("tip")]) for line in paper.get("dimension_lines") or [] for s in zip(line, line[1:])]))
    out = []
    for n, (sheet, text, boxes, lines, own) in enumerate(items):
        for sheet_, text_, boxes_, lines_, own_ in items[:n]:
            if sheet != sheet_:
                continue
            what = "their texts lie on each other" if any(_boxes_meet(a, b) for a in boxes for b in boxes_) \
                else f"a line of “{text_}” runs through the text “{text}”" if any(_line_in_box(s, b) for b in boxes for s in lines_) \
                else f"a line of “{text}” runs through the text “{text_}”" if any(_line_in_box(s, b) for b in boxes_ for s in lines) \
                else "their dimension lines lie on each other" if any(_lines_meet(s, q) for s in own for q in own_) else None
            if what:
                x, y = (boxes or boxes_ or [[[0.0, 0.0]]])[0][0]
                out.append(f"“{text_}” and “{text}” on {sheet} cannot be told apart: {what} (near {x:.0f}, {y:.0f} mm)")
    return out


def _between(line: tuple, tips: list) -> tuple:
    """The part of a dimension line between its arrows: arrows set outside a narrow one reach over the next in the row, as they should."""
    (x, y), (x_, y_) = line
    size = math.hypot(x_ - x, y_ - y)
    if size < 1e-9:
        return line
    ux, uy = (x_ - x) / size, (y_ - y) / size
    at = [(p[0] - x) * ux + (p[1] - y) * uy for p in tips if abs((p[0] - x) * uy - (p[1] - y) * ux) < PAPER]
    if len(at) < 2:
        return line
    low, high = (min(max(v, 0.0), size) for v in (min(at), max(at)))
    return (x + low * ux, y + low * uy), (x + high * ux, y + high * uy)


PAPER = 0.2  # mm on paper that may touch


def _boxes_meet(a: list, b: list) -> bool:
    """Whether two turned rectangles share more than their rim."""
    for box in (a, b):
        for p, q in zip(box, box[1:] + box[:1]):
            size = math.hypot(q[0] - p[0], q[1] - p[1])
            if size < 1e-9:
                continue
            nx, ny = (q[1] - p[1]) / size, (p[0] - q[0]) / size
            one, two = ([x * nx + y * ny for x, y in c] for c in (a, b))
            if min(max(one), max(two)) - max(min(one), min(two)) < PAPER:
                return False
    return True


def _line_in_box(line: tuple, box: list) -> bool:
    """Whether a line runs through a turned rectangle, not only along its rim."""
    (x, y), (x_, y_) = line
    cx, cy = (sum(p[k] for p in box) / len(box) for k in (0, 1))
    start, end = 0.0, 1.0
    for p, q in zip(box, box[1:] + box[:1]):
        size = math.hypot(q[0] - p[0], q[1] - p[1])
        if size < 1e-9:
            return False
        nx, ny = (q[1] - p[1]) / size, (p[0] - q[0]) / size
        if (cx - p[0]) * nx + (cy - p[1]) * ny < 0:
            nx, ny = -nx, -ny
        a, b = ((v - p[0]) * nx + (w - p[1]) * ny - PAPER for v, w in ((x, y), (x_, y_)))
        if a < 0 and b < 0:
            return False
        if a < 0 or b < 0:
            t = a / (a - b)
            start, end = (max(start, t), end) if a < 0 else (start, min(end, t))
    return (end - start) * math.hypot(x_ - x, y_ - y) > PAPER


def _lines_meet(a: tuple, b: tuple) -> bool:
    """Whether two lines run on each other for a stretch."""
    (x, y), (x_, y_) = a
    size = math.hypot(x_ - x, y_ - y)
    if size < 1e-9:
        return False
    ux, uy = (x_ - x) / size, (y_ - y) / size
    if any(abs((p[0] - x) * uy - (p[1] - y) * ux) > PAPER for p in b):
        return False
    s = sorted((p[0] - x) * ux + (p[1] - y) * uy for p in b)
    return min(size, s[1]) - max(0.0, s[0]) > 5 * PAPER


def _instance(name: str) -> tuple[str | None, str]:
    """Which hole of its feature a face belongs to: the point it was drilled at, and the copy a pattern or mirror made of it."""
    point = re.search(r":point:([^:|@]+):", name)
    return point.group(1) if point else None, name.partition("@")[2]


def _enclosed(f: dict, part: _Part) -> bool:
    """Whether a flat face is a floor with walls all around. Bores that go on through it do not count."""
    normal, walls = g.unit(f["plane_normal"]), 0
    for m in part.edges:
        if g.edge_touches(m, f["name"]):
            for o in part.beside(m):
                if o is f:
                    continue
                if g.dot(g.sub(o["point"], f["point"]), normal) > TOL:
                    walls += 1
                elif not o.get("bore") and not (o.get("cone") and any(q.get("bore") for n in part.edges if g.edge_touches(n, o["name"]) for q in part.beside(n))):
                    return False
    return walls > 0


def _tip(f: dict, part: _Part):
    """The rim of a drill tip, as (edge, {name: edge}): a cone with one edge to another face, its own seam aside."""
    rim = {m: e for m, e in part.edges.items() if g.edge_touches(m, f["name"]) and len(part.beside(m)) > 1}
    return (next(iter(rim.values())), rim) if len(rim) == 1 and f.get("cone") else None


def _along_axis(f: dict, axis: list[float], part: _Part) -> tuple[float, float]:
    at = [g.dot(e[k], axis) for m, e in part.edges.items() if g.edge_touches(m, f["name"]) for k in ("start", "end")]
    return (min(at), max(at)) if at else (0.0, 0.0)


def _same_line(a: dict, b: dict, part: _Part) -> bool:
    """Whether two rounds of one size are the same one, only interrupted: by a groove in a shaft or the gap of a fork, not by a collar or by material."""
    if a is b:
        return True
    c, d = a["cylinder"], b["cylinder"]
    axis = g.unit(c["axis"])
    if not (_same_way(c["axis"], d["axis"]) and _off_axis(c["origin"], d["origin"], axis) < TOL):
        return False
    first, second = sorted((a, b), key=lambda f: _along_axis(f, axis, part))
    low, high = _along_axis(first, axis, part)[1], _along_axis(second, axis, part)[0]
    if high - low < TOL:
        return True
    for o in part.faces.values():
        e = o.get("cylinder")
        if e and o.get("bore") == a.get("bore") and _same_way(e["axis"], axis) and _off_axis(e["origin"], c["origin"], axis) < TOL \
                and (e["radius"] < c["radius"] - TOL if a.get("bore") else e["radius"] > c["radius"] + TOL):
            start, end = _along_axis(o, axis, part)
            if min(end, high) - max(start, low) > TOL:
                return False
    if a.get("bore"):
        for f, end in ((first, low), (second, high)):
            for m, e in part.edges.items():
                if g.edge_touches(m, f["name"]) and abs(g.dot(e["start"], axis) - end) < TOL and any(
                        o is not f and (_tip(o, part) or o.get("plane_normal") and _enclosed(o, part)) for o in part.beside(m)):
                    return False
    return True


def _far(f: dict) -> bool:
    """A counterbore or countersink at the other end of a hole: SolidCraft's hole note leaves it out."""
    return ":far_" in f["name"]


def _off_axis(a: list[float], b: list[float], axis: list[float]) -> float:
    d = g.sub(a, b)
    return g.norm(g.sub(d, g.scale(axis, g.dot(d, axis))))


def _lines(group: list[dict], part: _Part) -> list[dict]:
    """Rounds on different axes: a shaft with a groove in it has one diameter, not two."""
    out: list[dict] = []
    for f in group:
        if not any(_same_line(f, o, part) for o in out):
            out.append(f)
    return out


def _chains(group: list[dict], part: _Part) -> list[list[dict]]:
    """Rounds or chamfers that run on into each other around a corner count as one."""
    out: list[list[dict]] = []
    for f in group:
        curved = bool(f.get("torus") or f.get("cone"))
        near = [c for c in out if any((curved or o.get("torus") or o.get("cone")) and any(
            g.edge_touches(m, f["name"]) and g.edge_touches(m, o["name"]) for m in part.edges) for o in c)]
        out = [c for c in out if c not in near] + [[f] + [o for c in near for o in c]]
    return out


def _legs(f: dict, edges: list[dict], ways: list[list[float]]) -> list[float]:
    """How far a chamfer takes from the faces beside it."""
    if f.get("cone"):
        axis, apex = g.unit(f["cone"]["axis"]), f["cone"]["apex"]
        along = [g.dot(g.sub(e["start"], apex), axis) for e in edges]
        if len(along) < 2:
            return []
        deep = max(along) - min(along)
        return [deep, deep * math.tan(math.radians(f["cone"]["half_angle_deg"]))]
    long = max(edges, key=lambda e: e["length"], default=None)
    if not long:
        return []
    run = g.unit(g.sub(long["end"], long["start"]))
    points = [p for e in edges for p in (e["start"], e["end"])]
    out = []
    for w in ways:
        if abs(g.dot(w, run)) < 1e-6:
            at = [g.dot(p, w) for p in points]
            if max(at) - min(at) > TOL:
                out.append(max(at) - min(at))
    return out


def check(session, sheet: str | None = None) -> dict:
    """Which sizes and positions the open drawing of a part lacks."""
    return judge(read(session, sheet))
