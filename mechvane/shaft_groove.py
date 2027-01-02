"""Keyways and retaining ring grooves to the standard, on a cylinder that is there (#467).

The dimensions come from the knowledge catalog only (DIN 6885-1, DIN 471, DIN 472), with source and check status; a diameter
the tables do not list is refused, nothing is interpolated. The groove is measured from the cylinder's own surface and end, so
it follows the part. What it cannot follow is the table: `stale` tells when the diameter has left the row the groove was made for.
"""

import functools
import math
import re

from . import geometry as g, katalog, sketch_rule
from .solidcraft import SessionDead

KEY = "passfeder_nutbreite_nuttiefe_din6885"
RING = {"shaft": "din471_sicherungsringe_wellen_nutabmessungen", "bore": "din472_sicherungsringe_bohrungen_nutabmessungen"}
EDGE = "sicherungsring_welle_din471_randabstand"
PRESSURE = "passfeder_tragende_laenge_flaechenpressung_nachweis"
ALLOWED = "passfeder_nabennut_zulaessige_flaechenpressung"
MATERIALS = {"steel": "Stahl", "cast_iron": "Grauguss", "malleable_iron": "Temperguss", "bronze": "Bronze/Messing", "brass": "Bronze/Messing",
             "alu_alcumg": "AlCuMg-Legierung ausgehärtet", "alu_almg": "AlMg-/AlMn-Legierung ausgehärtet", "alu_alsi": "AlSi-/AlSiMg-Gusslegierung"}
META = "shaft_grooves"
SAME = 1e-3  # mm: a diameter this close to a table value is that value
SKIN = 0.02  # mm behind a face, where a probe point tells whether there is material


# --- the tables -------------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _entries() -> dict:
    return {e["id"]: e for e in katalog.load(katalog.DEFAULT_CATALOG_DIR / "wellen")}


def _entry(entry_id: str) -> dict:
    entry = _entries().get(entry_id)
    if entry is None:
        raise ValueError(f"the knowledge catalog has no entry {entry_id!r}: no dimensions, no groove")
    return entry


def _value(entry: dict, start: str):
    return next((w["wert"] for w in entry["werte"] if w["name"].startswith(start) and "wert" in w), None)


def source(entry_id: str) -> dict:
    entry = _entry(entry_id)
    return {"entry": entry_id, "check_status": entry["pruefstatus"], "sources": list(dict.fromkeys(katalog.quelle_text(q) for q in entry["quellen"]))}


def key_dimensions(d: float) -> dict:
    """DIN 6885-1 for a shaft or bore diameter: {over, to, b, t1, t2} and h where the catalog has it. A limit belongs to the smaller range."""
    entry = _entry(KEY)
    rows = {}
    tabelle = entry.get("tabelle")
    if isinstance(tabelle, dict):
        for r in tabelle.get("zeilen") or []:
            rng = r.get("d")
            if isinstance(rng, dict) and "ueber" in rng and "bis" in rng:
                rows[(float(rng["ueber"]), float(rng["bis"]))] = {
                    k: float(r[k]) for k in ("b", "h", "t1", "t2") if k in r
                }
    if not rows:
        raise ValueError(f"DIN 6885-1: the catalog entry has no structured table ({KEY})")
    for (over, to), row in sorted(rows.items()):
        if over + SAME < d <= to + SAME:
            if not {"b", "t1", "t2"} <= set(row):
                raise ValueError(f"the catalog row for diameters over {over:g} to {to:g} mm is incomplete ({KEY})")
            return {"over": over, "to": to, **row}
    raise ValueError(f"DIN 6885-1: the catalog has no keyway for diameter {d:g} mm, only for over {min(rows)[0]:g} to {max(rows)[1]:g} mm ({KEY})")


def ring_dimensions(d: float, where: str) -> dict:
    """DIN 471 (`where` shaft) or DIN 472 (bore), normal series: {d1, d2, m, t}. Only the sizes in the catalog."""
    entry = _entry(RING[where])
    rows = {}
    tabelle = entry.get("tabelle")
    if isinstance(tabelle, dict):
        for r in tabelle.get("zeilen") or []:
            if "d1" in r:
                rows[float(r["d1"])] = {k: float(r[k]) for k in ("d2", "m", "t") if k in r}
    full = {k: v for k, v in rows.items() if {"d2", "m", "t"} <= set(v)}
    size = next((k for k in full if abs(k - d) <= SAME), None)
    if size is None:
        raise ValueError(f"{_ring_norm(where)}: the catalog has no groove for diameter {d:g} mm; sizes: {', '.join(f'{k:g}' for k in sorted(full))} "
                         f"({RING[where]})")
    return {"d1": size, **full[size]}


def _ring_norm(where: str) -> str:
    return "DIN 471" if where == "shaft" else "DIN 472"


def edge_factor() -> float:
    """How many groove depths of material a ring needs between its groove and a free end."""
    f = _value(_entry(EDGE), "Randabstand n zu Nuttiefe t")
    if f is None:
        raise ValueError(f"the catalog has no edge distance for retaining rings ({EDGE})")
    return float(f)


def key_pressure(d: float, dims: dict, length: float, torque: float, hub_material: str) -> dict:
    """Mean pressure of one form A key on its hub keyway, against the catalog's value for that hub material."""
    if not (torque > 0 and math.isfinite(torque)):
        raise ValueError(f"torque must be above 0 Nm, got {torque}")
    if hub_material not in MATERIALS:
        raise ValueError(f"hub_material {hub_material!r}: the catalog has a pressure for {', '.join(MATERIALS)}")
    if "h" not in dims:
        raise ValueError(f"the catalog has no key height for diameters over {dims['over']:g} to {dims['to']:g} mm ({KEY}), so the pressure "
                         "cannot be worked out: leave out torque and hub_material")
    allowed = _entry(ALLOWED)
    p0 = _value(allowed, f"Grundpressungswert p_0 Nabennut {MATERIALS[hub_material]} (")
    rule = next((w["wert"] for w in allowed["werte"] if "nach Beanspruchung" in w["name"]), "")
    factor = re.search(r"([\d,]+)·p_0 \(einseitig ruhend\)", rule)
    if p0 is None or not factor:
        raise ValueError(f"the catalog has no allowed pressure for a hub of {hub_material} ({ALLOWED})")
    f = float(factor[1].replace(",", "."))
    bearing, ratio = length - dims["b"], _value(_entry(PRESSURE), "Obergrenze Verhältnis tragende Länge")
    p = 2000.0 * torque / (d * (dims["h"] - dims["t1"]) * bearing)
    out = {"status": "ok" if p <= f * p0 else "fail", "pressure_mpa": round(p, 2), "allowed_mpa": round(f * p0, 2), "torque_nm": torque,
           "bearing_length_mm": round(bearing, 4), "hub_material": hub_material,
           "assumptions": ["simplified: p = 2 T / (d (h - t1) (l - b)), one key of form A, evenly loaded, chamfers left out",
                           "the hub is at least as long as the key and its keyway is what gives way first",
                           f"steady torque in one direction: {f:g} x {p0:g} N/mm²; shocks or a changing direction allow less"],
           "from": [source(PRESSURE), source(ALLOWED)]}
    if ratio is not None and bearing > ratio * d + SAME:
        out["warning"] = (f"the key bears over {bearing:g} mm, more than {ratio:g} x d = {ratio * d:g} mm: the far end hardly carries, "
                          "the true pressure is higher")
    return out


# --- the cylinder ------------------------------------------------------------------------------------------------------------

def _classes(s, body: str, points: list) -> list[str]:
    return g._classes(s, body, points) if points else []


def _coaxial(a: dict, b: dict) -> bool:
    return g.parallel(a["axis"], b["axis"], tol=1e-3) and g.dist_to_line(b["origin"], a["origin"], a["axis"]) < 0.05


def _pick(s, at) -> "_Cylinder":
    """The full round at a point of a part."""
    near = []
    for b in s.cmd("document.inspect", {"measure": False}).get("bodies", []):
        for f in s.cmd("model.faces", {"body": b["name"]}).get("faces", []):
            if f.get("cylinder") and abs(g.dist_to_line(at, f["cylinder"]["origin"], f["cylinder"]["axis"]) - f["cylinder"]["radius"]) < 0.05:
                near.append((b["name"], f))
    if not near:
        raise ValueError(f"no cylindrical face at {list(at)}: give a point on the shaft's or bore's round face (find lists them)")
    for body, face in near:
        c = face["cylinder"]
        axis, v = g.unit(c["axis"]), g.sub(at, c["origin"])
        t = g.dot(v, axis)
        side = g.unit(g.sub(v, g.scale(axis, t)))
        on = g.add(g.add(c["origin"], g.scale(axis, t)), g.scale(side, c["radius"]))
        hit = s.cmd("inspect.classify_points", {"body": body, "points": [on]})["results"][0]
        if hit["class"] == "on" and hit.get("face") == face["name"]:
            break
    else:
        raise ValueError(f"the round face of radius {c['radius']:g} mm does not reach to {list(at)}")
    inner, outer = _classes(s, body, [g.add(on, g.scale(side, x)) for x in (-SKIN, SKIN)])
    if {inner, outer} != {"inside", "outside"}:
        raise ValueError(f"cannot tell at {list(at)} whether this is a shaft or a bore: pick another point on the face")
    cyl = _Cylinder(s, body, face, "shaft" if inner == "inside" else "bore", side, t)
    if g.cylinder_group_is_open(cyl.beside):
        raise ValueError(f"the face at {list(at)} is only part of a cylinder (a fillet, a slot end): a groove needs a full round")
    return cyl


class _Cylinder:
    """A shaft or bore: its body, radius, axis and ends. Ring grooves in it (`gaps`) are part of it, not its end."""

    def __init__(self, s, body: str, face: dict, where: str, side: list[float], t_at: float = 0.0, shape: tuple | None = None):
        c = face["cylinder"]
        self.s, self.body, self.where, self.side, self.t_at = s, body, where, side, t_at
        self.r, self.axis, self.origin = c["radius"], g.unit(c["axis"]), c["origin"]
        self.d = 2 * self.r
        self.out = 1 if where == "shaft" else -1  # radially away from the material
        self.pick = self.point(t_at, self.r)
        if shape is not None:
            self.faces, self.edges = shape
        else:
            self.faces = s.cmd("model.faces", {"body": body})["faces"]
            self.edges = s.cmd("model.edges", {"body": body})["edges"]
            g.fill_plane_normals(s, body, self.faces, self.edges)
        same_axis = [f for f in self.faces if f.get("cylinder") and _coaxial(c, f["cylinder"])]
        self.group = [(f, self.span(f)) for f in same_axis if abs(f["cylinder"]["radius"] - self.r) < 0.05]
        lo, hi = self.span(face)
        # one round, split into two halves or not, as long as its faces stand side by side
        self.beside = [f for f, sp in self.group if abs(sp[0] - lo) < SAME and abs(sp[1] - hi) < SAME]
        others = [(self.out * (self.r - f["cylinder"]["radius"]), self.span(f)) for f in same_axis if abs(f["cylinder"]["radius"] - self.r) >= 0.05]

        def groove(a, b):  # narrow, with a bottom a little into the material, and no collar in it
            within = [deep for deep, sp in others if sp[0] > a - SAME and sp[1] < b + SAME]
            return SAME < b - a <= self.r / 2 and any(deep > 0 for deep in within) and all(0 < deep <= self.r / 4 for deep in within)
        self.gaps, grown = [], True
        while grown:
            grown = False
            for _, (a, b) in self.group:
                if a > hi and groove(hi, a):
                    self.gaps.append((hi, a))
                    hi, grown = b, True
                elif b < lo and groove(b, lo):
                    self.gaps.append((b, lo))
                    lo, grown = a, True
        self.ends = lo, hi

    def point(self, t: float, radius: float, across: float = 0.0, angle: float = 0.0) -> list[float]:
        """At `t` along the axis, `radius` out towards the picked side (turned by `angle`), `across` to the side."""
        w = g.cross(self.axis, self.side)
        u = g.add(g.scale(self.side, math.cos(angle)), g.scale(w, math.sin(angle)))
        return g.add(g.add(self.origin, g.scale(self.axis, t)), g.add(g.scale(u, radius), g.scale(w, across)))

    def along(self, p) -> float:
        return g.dot(g.sub(p, self.origin), self.axis)

    def span(self, face) -> tuple[float, float]:
        ts = [self.along(e[k]) for e in self.edges if g.edge_touches(e["name"], face["name"]) for k in ("start", "mid", "end")]
        if not ts:
            raise ValueError("the round face has no end to measure from")
        return min(ts), max(ts)

    def end_edge(self, t: float, side: list[float] | None = None) -> list[float]:
        """A point on the circle that ends the round at `t`; where keyways cut it into arcs, on the longest one or the one at `side`."""
        arcs = []
        for e in self.edges:
            pts = [e[k] for k in ("start", "mid", "end")]
            if all(abs(self.along(p) - t) < SAME and abs(g.dist_to_line(p, self.origin, self.axis) - self.r) < SAME for p in pts):
                arcs.append(e)
        if sum(e["length"] for e in arcs) < math.pi * self.r - SAME:
            raise ValueError("the round does not end in a circle square to its axis there (an oblique or cut end): no place to measure from")
        if side is not None:
            def reach(e):  # how far the arc runs past `side`
                radial = g.unit(g.sub(e["mid"], self.point(t, 0)))
                return e["length"] / 2 / self.r - math.acos(max(-1.0, min(1.0, g.dot(radial, side))))
            return max(arcs, key=reach)["mid"]
        return max(arcs, key=lambda e: e["length"])["mid"]

    def has_rim(self, t: float, way: int, side: list[float]) -> bool:
        """Whether the round is whole at its end `t` in this direction: no keyway opens there."""
        a = math.atan2(g.dot(side, g.cross(self.axis, self.side)), g.dot(side, self.side))
        spots = [a - 0.05, a, a + 0.05]
        return (_classes(self.s, self.body, [self.point(t + way * SKIN, self.r - self.out * SKIN, angle=x) for x in spots]) == ["inside"] * 3
                and _classes(self.s, self.body, [self.point(t + way * SKIN, self.r + self.out * SKIN, angle=x) for x in spots]) == ["outside"] * 3)

    def free_end(self, t: float, out: int) -> bool:
        """Whether the round just stops at its end `t` (towards `out` along the axis); a shoulder holds the material instead."""
        got = _classes(self.s, self.body, [self.point(t + 0.5 * out, self.r + 0.005 * self.out, angle=math.radians(7 + 45 * i)) for i in range(8)])
        return got.count("inside") <= 4


# --- cutting -----------------------------------------------------------------------------------------------------------------

def _mm(x: float) -> str:
    return f"{x:.10g} mm"


class _Draft:
    """A sketch on a plane along the cylinder's axis, drawn in (t, v): along the axis and to `side`."""

    def __init__(self, s, cyl: _Cylinder, plane: str, axis: str, name: str):
        self.s, self.cyl, self.name = s, cyl, name
        s.cmd("sketch.create", {"plane": plane, "name": name})
        p = s.cmd("sketch.inspect", {"sketch": name})["world_plane"]
        self.x, self.y = p["x_dir"], p["y_dir"]
        self.o = p["origin"]
        self.normal = g.cross(self.x, self.y)
        self.side = g.unit(g.cross(self.normal, cyl.axis))
        self.axis_line = s.cmd("sketch.project", {"refs": [{"axis": axis}], "construction": True})["created"]["curves"][0]

    def at(self, t: float, v: float) -> list[float]:
        q = g.sub(g.add(self.cyl.point(t, 0), g.scale(self.side, v)), self.o)
        return [g.dot(q, self.x), g.dot(q, self.y)]

    def end_line(self, t: float, side=None) -> dict:
        """The circle at the round's end, seen from its side."""
        got = self.s.cmd("sketch.project", {"refs": [{"edge": self.cyl.end_edge(t, side), "body": self.cyl.body}], "construction": True})["created"]
        if len(got["curves"]) != 1:
            raise ValueError("the end of the round does not project to one line")
        return {"line": got["curves"][0], "points": got["points"]}

    def dim(self, a: str, b: str, value: str) -> None:
        self.s.cmd("sketch.dimension", {"entities": [a, b], "type": "distance", "value": value})

    def rectangle(self, t0, t1, v0, v1) -> list[str]:
        """Lines [v0, t1, v1, t0], held square to the axis."""
        corners = [self.at(t0, v0), self.at(t1, v0), self.at(t1, v1), self.at(t0, v1)]
        lines = self.s.cmd("sketch.line", {"points": corners, "closed": True, "connect": False})["created"]["curves"]
        for i, line in enumerate(lines):
            self.s.cmd("sketch.constraint.perpendicular" if i % 2 else "sketch.constraint.parallel", {"a": line, "b": self.axis_line})
        return lines

    def finish(self) -> None:
        self.s.cmd("sketch.finish")
        got = self.s.cmd("sketch.solve", {"sketch": self.name})
        if got.get("status") != "solved" or got.get("dof"):
            raise RuntimeError(f"the groove's sketch is not fully defined ({got.get('status')}, dof {got.get('dof')})")


def _volume(s, body: str) -> float:
    return next(b["volume_mm3"] for b in s.cmd("document.inspect", {"measure": True})["bodies"] if b["name"] == body)


def _strip(r: float, depth: float, b: float, length_at, out: int) -> float:
    """Volume of a groove of width b and `depth` from the crown of a round of radius r, `length_at(y)` long (Simpson)."""
    n = 400
    def f(y):
        sag = r - math.sqrt(r * r - y * y)
        return (depth - out * sag) * length_at(y)
    h = b / n
    return h / 3 * sum((1 if i in (0, n) else 4 if i % 2 else 2) * f(-b / 2 + i * h) for i in range(n + 1))


def _free_name(s, base: str, params: list[str]) -> str:
    taken = {f["name"] for f in sketch_rule.timeline(s)["timeline"]} | {p["name"] for p in s.cmd("parameters.list").get("parameters", [])}
    n = 1
    while any(x in taken for x in _made(f"{base}{n}", params)):
        n += 1
    return f"{base}{n}"


def _made(name: str, params: list[str]) -> list[str]:
    return [name, f"{name} axis", f"{name} plane", f"{name} sketch", *(f"{name}_{p}" for p in params)]


def _keyway_shaft(s, cyl, name, dims, start, out, far):
    """Slot on the plane that touches the shaft, cut in by t1: the depth counts from the crown, as the standard's d - t1 does."""
    b, l, a = f"{name}_b", f"{name}_l", f"{name}_a"
    sk = _Draft(s, cyl, f"{name} plane", f"{name} axis", f"{name} sketch")
    end = sk.end_line(start)
    slot = s.cmd("sketch.slot.overall", {"p0": sk.at(start + out * dims["a"], 0), "p1": sk.at(start + out * (dims["a"] + dims["l"]), 0), "width": b,
                                             "connect": False})  # not joined to the plane's origin, which may lie in the slot
    s.cmd("sketch.constraint.collinear", {"a": slot["centre_line"], "b": sk.axis_line})
    arcs = [c for c in slot["curves"] if c.startswith("a")]  # the first is at p1
    sk.dim(end["line"], f"{arcs[1]}.center", f"{a} + {b}/2")
    sk.dim(f"{arcs[1]}.center", f"{arcs[0]}.center", f"{l} - {b}")
    sk.finish()
    return {"distance": f"{'-' if g.dot(sk.normal, cyl.side) > 0 else ''}{name}_t1"}


def _keyway_bore(s, cyl, name, dims, start, out, far):
    """Rectangle on the plane that touches the bore, past both ends, cut outwards by t2 and back to the bore's wall."""
    b = f"{name}_b"
    sk = _Draft(s, cyl, f"{name} plane", f"{name} axis", f"{name} sketch")
    ends = [sk.end_line(t) for t in (start, far)]
    lines = sk.rectangle(start - out * dims["past"][0], far + out * dims["past"][1], -dims["b"] / 2, dims["b"] / 2)
    sk.dim(lines[0], lines[2], b)
    sk.dim(sk.axis_line, lines[2], f"{b}/2")
    sk.dim(ends[0]["line"], lines[3], _mm(dims["past"][0]))
    sk.dim(ends[1]["line"], lines[1], _mm(dims["past"][1]))
    sk.finish()
    outward, inward = f"{name}_t2", f"{b}/2"  # b/2 is always more than the height of the bore's arc over b
    up = g.dot(sk.normal, cyl.side) > 0
    return {"distance": outward if up else inward, "distance2": inward if up else outward}


def _ring_groove(s, cyl, name, dims, start, out, far):
    """Rectangle in a plane through the axis, turned round it: the bottom is d2, the open side stays beyond the surface."""
    for angle in range(0, 180, 15):  # a plane where no keyway opens the round's end: its rim is what the open side is measured from
        cp = s.cmd("edit.checkpoint").get("checkpoint")
        s.cmd("construct.plane.at_angle", {"axis": f"{name} axis", "angle": f"{angle} deg", "name": f"{name} plane"})
        sk = _Draft(s, cyl, f"{name} plane", f"{name} axis", f"{name} sketch")
        if not cyl.has_rim(start, out, sk.side) and cyl.has_rim(start, out, g.scale(sk.side, -1)):
            sk.side = g.scale(sk.side, -1)
        if cyl.has_rim(start, out, sk.side):
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": True})
            break
        s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
    else:
        raise ValueError("the circle at the round's end is cut open all round: measure from the other end")
    end = sk.end_line(start, sk.side)
    pts = {p["id"]: p["world"] for p in s.cmd("sketch.inspect", {"sketch": sk.name})["points"]}
    rim = next((p for p in end["points"] if abs(g.dot(g.sub(pts[p], cyl.point(start, 0)), sk.side) - cyl.r) < SAME), None)
    if rim is None:
        raise RuntimeError("the end of the round does not show where its surface is")
    floor, open_side = dims["d2"] / 2, cyl.r + cyl.out * dims["t"]
    lines = sk.rectangle(start + out * dims["a"], start + out * (dims["a"] + dims["m"]), floor, open_side)
    sk.dim(sk.axis_line, lines[0], f"{name}_d2/2")
    sk.dim(rim, lines[2], _mm(dims["t"]))
    sk.dim(end["line"], lines[3], f"{name}_a")
    sk.dim(lines[3], lines[1], f"{name}_m")
    sk.finish()


def _bore_ends(cyl, dims) -> tuple[tuple[float, float], list[float]]:
    """Where the keyway of a bore ends and how far past each end it is cut, so that chamfers open too. Refused unless both are open."""
    h, half, r = dims["t2"], dims["b"] / 2, cyl.r
    lo, hi = cyl.ends
    spans = sorted(sp for _, sp in cyl.group)
    for _ in spans:  # a ring groove cuts the bore's face in two: the keyway runs on
        for a, b in spans:
            for gap, new in (((hi, a), (lo, b)), ((b, lo), (a, hi))):
                if 0 < gap[1] - gap[0] and _classes(cyl.s, cyl.body, [cyl.point(sum(gap) / 2, r + h - SKIN)]) == ["inside"]:
                    if _classes(cyl.s, cyl.body, [cyl.point(sum(gap) / 2, r - 0.005)]) == ["outside"]:
                        lo, hi = min(lo, new[0]), max(hi, new[1])
    past = []
    step, reach = h / 10, max(r, 5.0)
    xs = [0.01 + step * i for i in range(int(reach / step) + 1)]
    for t, out in ((lo, -1), (hi, 1)):
        if "inside" in _classes(cyl.s, cyl.body, [cyl.point(t + out * x, r - 0.005, angle=0.1 + i * math.pi / 2) for x in (0.01, 0.5) for i in range(4)]):
            raise ValueError("the bore does not go through: it ends at a shoulder or a bottom, and this keyway is cut right through the hub")
        # the hub ends where the last of these lines leaves it; from there the cut runs on through the air, so that a chamfer may grow,
        # but at most to where something else begins
        opens, free = 0, len(xs)
        for y in (-0.98 * half, -0.5 * half, 0.0, 0.5 * half, 0.98 * half):
            for up in (0.05, h / 2, h - SKIN, -half / 2, -half + SKIN):
                got = _classes(cyl.s, cyl.body, [cyl.point(t + out * x, r + up, across=y) for x in xs])
                if "outside" not in got:
                    raise ValueError("the bore does not open at its end but runs on into another shape: a through keyway has no end there")
                first = got.index("outside")
                opens = max(opens, first)
                free = min(free, next((i for i in range(first, len(xs)) if got[i] != "outside"), free))
        if free < opens + 2:
            raise ValueError("right behind the end of the bore there is more material in line with the keyway: it cannot run out there")
        past.append(xs[free - 1])
    return (lo, hi), past


def _beside_grooves(cyl, start: float, way: int, distance: float, size: float, need: float) -> None:
    """Refuse a groove on or right beside a ring groove that is there."""
    lo, hi = sorted((start + way * distance, start + way * (distance + size)))
    for a, b in cyl.gaps:
        near, far = sorted((abs(a - start), abs(b - start)))
        if lo < b - SAME and hi > a + SAME:
            raise ValueError(f"there is already a groove in that place, from {near:.4g} to {far:.4g} mm from the end")
        if max(a - hi, lo - b) < need - 1e-6:
            raise ValueError(f"only {max(a - hi, lo - b):.4g} mm would stay to the groove from {near:.4g} to {far:.4g} mm from the end; the ring needs "
                             f"at least {edge_factor():g} x the groove depth = {need:.4g} mm ({EDGE})")


def _wall(cyl, dims: dict, kind: str, floor: list, start: float, way: int) -> float | None:
    """The thinnest wall behind the groove's bottom, when it is thinner than the groove is deep; else None."""
    s, inward = cyl.s, -cyl.out
    if kind == "keyway":
        depth = dims["t1"] if cyl.where == "shaft" else dims["t2"]
        half = dims["b"] / 2 - SAME
        rows = sorted({round(cyl.along(p), 6) for p in floor})
        spots = [cyl.point(t, cyl.r + inward * depth, across=y) for t in rows for y in (-half, 0.0, half)]
    else:
        depth = dims["t"]
        spots = [g.add(p, g.scale(g.unit(g.sub(p, cyl.point(cyl.along(p), 0))), cyl.out * SKIN)) for p in floor]
    ways = []
    for p in spots:
        radial = g.scale(g.unit(g.sub(p, cyl.point(cyl.along(p), 0))), inward)
        ways += [(p, radial)] + ([(p, g.scale(cyl.side, inward))] if kind == "keyway" else [])
    steps = [SAME, *(depth * i / 20 for i in range(1, 21))]
    got = _classes(s, cyl.body, [g.add(p, g.scale(u, x)) for p, u in ways for x in steps])
    best = None
    for k, (p, u) in enumerate(ways):
        line = got[k * len(steps):(k + 1) * len(steps)]
        i = next((i for i, c in enumerate(line) if c != "inside"), None)
        if not i:  # none, or a hole right there, which has been told
            continue
        lo, hi = steps[i - 1], steps[i]
        if best is not None and lo >= best:
            continue
        while hi - lo > 1e-4:
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if _classes(s, cyl.body, [g.add(p, g.scale(u, mid))]) == ["inside"] else (lo, mid)
        best = hi if best is None else min(best, hi)
    return best


def cut(doc, kind: str, at, distance: float | None = None, length: float | None = None, end=None, torque: float | None = None,
        hub_material: str | None = None) -> dict:
    """Cut a keyway or a retaining ring groove into the cylinder at `at`. All or nothing."""
    from . import modeling
    s = doc.session
    if kind not in ("keyway", "retaining_ring"):
        raise ValueError(f"kind must be 'keyway' or 'retaining_ring', got {kind!r}")
    for what, p in (("at", at), ("end", end)):
        if (p is not None or what == "at") and not (isinstance(p, (list, tuple)) and len(p) == 3
                                                    and all(isinstance(x, (int, float)) and math.isfinite(x) for x in p)):
            raise ValueError(f"{what} must be a point [x, y, z], got {p!r}")
    for what, v in (("distance", distance), ("length", length)):
        if v is not None and not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValueError(f"{what} must be above 0 mm, got {v!r}")
    if (torque is None) != (hub_material is None):
        raise ValueError("the pressure on the key needs both torque (Nm) and hub_material")
    back = modeling.rolled_back(doc)
    if back:
        raise ValueError(back["message"])

    cyl = _pick(s, at)
    for c in s.cmd("component.list").get("components", []):
        if c.get("id") not in (0, "root") and cyl.body in (c.get("bodies") or []):
            raise ValueError(f"{cyl.body!r} belongs to component {c.get('name')!r}, not to the part itself: cut the groove in that component's own part file")
    shaft, warnings, out = cyl.where == "shaft", [], {}
    lo, hi = cyl.ends
    t_end = cyl.t_at if end is None else cyl.along(end)
    start, far, way = (lo, hi, 1) if abs(t_end - lo) <= abs(t_end - hi) else (hi, lo, -1)
    size = hi - lo

    if kind == "keyway":
        dims, entry, norm = key_dimensions(cyl.d), KEY, "DIN 6885-1"
        given = {"b": dims["b"], "t1" if shaft else "t2": dims["t1" if shaft else "t2"]}
        row = f"diameter over {dims['over']:g} to {dims['to']:g} mm"
        if shaft:
            if distance is None or length is None:
                raise ValueError("a keyway in a shaft needs distance (from the shaft's end to the keyway) and length (of the key)")
            if length <= dims["b"]:
                raise ValueError(f"a form A key {dims['b']:g} mm wide must be longer than that, got {length:g} mm")
            if distance + length > size - SAME:
                raise ValueError(f"the keyway ends {distance + length:g} mm from the end, but this diameter is only {size:g} mm long")
            _beside_grooves(cyl, start, way, distance, length, 0.0)
            dims.update(a=distance, l=length)
            given.update(a=distance, l=length)
            if torque is not None:
                out["pressure"] = key_pressure(cyl.d, dims, length, torque, hub_material)
                warnings += [out["pressure"].pop("warning")] if "warning" in out["pressure"] else []
            floor = [cyl.point(start + way * (distance + length * i / 10), cyl.r - dims["t1"] - SKIN, across=y * dims["b"])
                     for i in range(11) for y in (-0.48, 0, 0.48)]
            expected = _strip(cyl.r, dims["t1"], dims["b"], lambda y: length - dims["b"] + 2 * math.sqrt(max(0.0, dims["b"] ** 2 / 4 - y * y)), 1)
        else:
            if distance is not None or length is not None or end is not None:
                raise ValueError("the keyway of a bore goes right through the hub: leave out distance, length and end")
            if torque is not None:
                raise ValueError("the pressure is worked out with the shaft's keyway, whose length is the key's: give torque there")
            (lo, hi), dims["past"] = _bore_ends(cyl, dims)
            start, far, way, size = lo, hi, 1, hi - lo
            floor = [cyl.point(lo + size * (i + 0.5) / 11, cyl.r + dims["t2"] + SKIN, across=y * dims["b"]) for i in range(11) for y in (-0.48, 0, 0.48)]
            expected = _strip(cyl.r, dims["t2"], dims["b"], lambda y: size, -1)
    else:
        if length is not None or torque is not None:
            raise ValueError("a retaining ring groove takes no length, torque or hub_material")
        if distance is None:
            raise ValueError("a retaining ring groove needs distance: from the end of the round to the near side of the groove")
        dims, entry, norm = ring_dimensions(cyl.d, cyl.where), RING[cyl.where], _ring_norm(cyl.where)
        row = f"diameter {dims['d1']:g} mm"
        given = {"d2": dims["d2"], "m": dims["m"], "a": distance}
        dims["a"] = distance
        rest = size - distance - dims["m"]
        if rest < SAME:
            raise ValueError(f"the groove ends {distance + dims['m']:g} mm from the end, but this diameter is only {size:g} mm long")
        need = edge_factor() * dims["t"]
        _beside_grooves(cyl, start, way, distance, dims["m"], need)
        free = [cyl.free_end(start, -way), cyl.free_end(far, way)]
        for is_free, have in zip(free, (distance, rest)):
            if is_free and have < need - 1e-6:
                raise ValueError(f"only {have:.4g} mm of material would stay between the groove and the open end; the ring needs at least "
                                 f"{edge_factor():g} x the groove depth = {need:.4g} mm ({EDGE})")
        out["edge_distance"] = {"to_near_end_mm": round(distance, 4), "to_far_end_mm": round(rest, 4), "near_end_is_free": free[0],
                                "far_end_is_free": free[1], "needed_at_a_free_end_mm": round(need, 4),
                                "from": source(EDGE), "note": "the factor is read off one row of the table (shaft 20 mm)"}
        floor = [cyl.point(start + way * (distance + dims["m"] * x), dims["d2"] / 2 - cyl.out * SKIN, angle=math.radians(1 + 15 * i))
                 for i in range(24) for x in (0.1, 0.9)]
        expected = math.pi / 4 * abs(cyl.d ** 2 - dims["d2"] ** 2) * dims["m"]

    missing = sum(c != "inside" for c in _classes(s, cyl.body, floor))
    if missing > (0 if kind == "keyway" and shaft else len(floor) / 2):
        raise ValueError("the groove would break through: behind its bottom there is no material (a hollow shaft, a thin wall, a hole or a groove "
                         "that is already there)")
    if missing:
        warnings.append(f"behind the groove's bottom there is no material in {missing} of {len(floor)} places: another hole or groove meets it")

    wall = _wall(cyl, dims, kind, floor, start, way)
    if wall is not None:
        out["wall_behind_groove_mm"] = round(wall, 3)
        warnings.append(f"only {wall:.2g} mm of material stays behind the groove's bottom, less than the groove is deep; whether that carries is not checked")

    name = _free_name(s, "Keyway" if kind == "keyway" else "RingGroove", list(given))
    record = {"kind": kind, "where": cyl.where, "d": round(cyl.d, 6), "values": given}
    window = getattr(doc, "window", False)
    cp = s.cmd("edit.checkpoint").get("checkpoint")
    try:
        failing = modeling._failing(s.cmd("document.inspect", {"measure": False}))
        before = _volume(s, cyl.body)
        for k, v in given.items():
            s.cmd("parameters.add", {"name": f"{name}_{k}", "expression": _mm(v),
                                     "comment": f"{norm}, {row}" if k not in ("a", "l") else "from the end of the round" if k == "a" else "length of the key"})
        ref = {"face": cyl.pick, "body": cyl.body}
        s.cmd("construct.axis.through_cylinder", {"face": ref, "name": f"{name} axis"})
        if kind == "keyway":
            s.cmd("construct.plane.tangent", {"face": ref, "at": cyl.pick, "name": f"{name} plane"})
            far_side = (_keyway_shaft if shaft else _keyway_bore)(s, cyl, name, dims, start, way, far)
            made = s.cmd("solid.extrude", {"sketch": f"{name} sketch", **far_side, "operation": "cut", "targets": [cyl.body], "name": name})
        else:
            _ring_groove(s, cyl, name, dims, start, way, far)
            made = s.cmd("solid.revolve", {"sketch": f"{name} sketch", "axis": f"{name} axis", "operation": "cut", "targets": [cyl.body], "name": name})
        if not window:
            sketch_rule.enforce(s)
        after = s.cmd("document.inspect", {"measure": False})
        broken = {k: v for k, v in modeling._failing(after).items() if k not in failing}
        if broken:
            raise RuntimeError(f"the groove does not build: {broken}")
        removed = before - _volume(s, cyl.body)
        if removed <= 0.01 * expected:
            raise ValueError("there is no material to cut at that place")
        if removed < 0.995 * expected and not missing:  # more is what a hub's keyway takes from the chamfers at its ends
            warnings.append(f"{removed:.4g} mm³ were removed, a groove in the plain round takes {expected:.4g}: another hole or groove meets it")
        if window:
            warnings.append("in the open window Mechvane keeps no record of the groove: check_design will not notice when the diameter changes")
        else:
            record["feature"] = made["feature"]
            meta = doc.metadata()
            doc.set_metadata({**meta, META: {**(meta.get(META) or {}), name: record}})
    except BaseException as e:
        if not isinstance(e, SessionDead):
            modeling._restore(s, cp, forget=False)
        raise
    modeling._restore(s, cp)
    return {"feature": name, "norm": norm, "row": row, "in": cyl.where, "body": cyl.body, "diameter_mm": round(cyl.d, 4),
            "dimensions_mm": {k: v for k, v in dims.items() if k in ("b", "h", "t1", "t2", "d2", "m", "t", "l")},
            "parameters": {f"{name}_{k}": v for k, v in given.items()}, "from": source(entry),
            "removed_mm3": round(removed, 3), "expected_mm3": round(expected, 3), **out, **({"warnings": warnings} if warnings else {})}


# --- later on ------------------------------------------------------------------------------------------------------------------

def stale(doc) -> list[dict]:
    """The recorded grooves that no longer fit the standard: the diameter left the table row, or a dimension was changed."""
    if getattr(doc, "window", False) or not hasattr(doc, "metadata"):
        return []
    records = doc.metadata().get(META) or {}
    if not records:
        return []
    s = doc.session
    insp = s.cmd("document.inspect", {"measure": False})
    live = {f["id"]: f for f in insp.get("timeline", []) if not (f.get("suppressed") or f.get("rolled_back"))}
    params = {p["name"]: p.get("value") for p in s.cmd("parameters.list").get("parameters", [])}
    shapes = {}
    for b in insp.get("bodies", []):
        faces = s.cmd("model.faces", {"body": b["name"]})["faces"]
        edges = s.cmd("model.edges", {"body": b["name"]})["edges"]
        g.fill_plane_normals(s, b["name"], faces, edges)
        shapes[b["name"]] = (faces, edges)
    out = []
    for name, rec in records.items():
        feature = live.get(rec["feature"])
        if feature is None or feature["type"] not in ("ExtrudeFeature", "RevolveFeature"):
            continue
        found = []
        for body, shape in shapes.items():
            own = [f for f in shape[0] if re.match(rf"F{rec['feature']}\D", f["name"])]
            if own:
                seat = _seat(s, body, shape, own, rec)
                found += [x for x in (_stale_here(own, seat, rec, params, name) if seat else [("it no longer cuts into its round", {})]) if x not in found]
        if feature.get("error"):
            found = [("it does not build any more", {})]
        elif not any(re.match(rf"F{rec['feature']}\D", f["name"]) for faces, _ in shapes.values() for f in faces):
            found = [("it no longer cuts into its round", {})]
        out += [{"feature": feature["name"], "status": "fail", "message": f"{feature['name']}: {text}", **more} for text, more in found]
    return out


def _seat(s, body: str, shape: tuple, own: list[dict], rec: dict) -> _Cylinder | None:
    """The round a groove opens in, from the groove's own faces, wherever the body has been moved to."""
    faces, edges = shape
    names = {f["name"] for f in own}
    floor = next((f["cylinder"] for f in own if f.get("cylinder")), None) if rec["kind"] == "retaining_ring" else None
    planes = [(f["plane_normal"], f["point"]) for f in own if f.get("plane_normal")]

    def around(c) -> bool:  # not a hole across the groove or beside it
        if rec["kind"] == "retaining_ring":
            return floor is not None and _coaxial(floor, c)
        off = [(n, g.dot(n, g.sub(p, c["origin"]))) for n, p in planes if abs(g.dot(n, g.unit(c["axis"]))) < 1e-3]
        return (any(g.dot(n, m) < -1 + 1e-6 and abs(a - b) < 0.01 for n, a in off for m, b in off)  # the side walls lie even about the axis
                and any(abs(g.dot(n, m)) < 1e-3 for n, _ in off for m, _ in off))  # and it runs along the bottom too
    bordering = [e["name"] for e in edges if any(g.edge_touches(e["name"], n) for n in names)]
    rounds = [f for f in faces if f.get("cylinder") and f["name"] not in names and around(f["cylinder"])
              and any(g.edge_touches(e, f["name"]) for e in bordering)]
    if not rounds:
        return None
    # other ring grooves beside it are smaller (shaft) or larger (bore)
    face = (max if rec["where"] == "shaft" else min)(rounds, key=lambda f: f["cylinder"]["radius"])
    axis = g.unit(face["cylinder"]["axis"])
    side = g.unit(g.cross(axis, [1, 0, 0] if abs(axis[0]) < 0.7 else [0, 1, 0]))
    return _Cylinder(s, body, face, rec["where"], side, shape=shape)


def _stale_here(own: list[dict], seat: _Cylinder, rec: dict, params: dict, name: str) -> list[tuple[str, dict]]:
    key, where = rec["kind"] == "keyway", rec["where"]
    norm, look = ("DIN 6885-1", key_dimensions) if key else (_ring_norm(where), lambda d: ring_dimensions(d, where))
    d, told = round(seat.d, 6), []
    now = {"diameter_mm": d}
    try:
        was = want = look(rec["d"])
    except ValueError as e:  # the catalog changed since
        return [(str(e), now)]
    fields = ("b", "t1" if where == "shaft" else "t2") if key else ("d2", "m")
    if abs(d - rec["d"]) > SAME:
        now["made_for_mm"] = rec["d"]
        made = f"made for diameter {rec['d']:g} mm, which is now {d:g} mm"
        try:
            want = look(d)
            if any(want[k] != was[k] for k in fields):
                told.append((f"{made}: {norm} asks for {', '.join(f'{k} {want[k]:g}' for k in fields)} mm there, "
                             f"the groove has {', '.join(f'{k} {was[k]:g}' for k in fields)} mm. Delete it and cut it again", now))
        except ValueError as e:
            told.append((f"{made}. {e}", now))
    if not told:
        for k in fields:
            v = params.get(f"{name}_{k}")
            if isinstance(v, (int, float)) and abs(v - want[k]) > 1e-6:
                told.append((f"{name}_{k} is {v:g} mm, {norm} has {want[k]:g} mm for diameter {d:g} mm", now))

    if key and where == "bore":
        if any(f.get("plane_normal") and abs(g.dot(f["plane_normal"], seat.axis)) > 0.999 for f in own):
            told.append(("it no longer opens at the end of the hub", now))
        return told
    lo, hi = seat.ends
    spans = [seat.span(f) for f in own]
    a, b = min(x[0] for x in spans), max(x[1] for x in spans)
    if a < lo + SAME or b > hi - SAME:
        told.append((f"it no longer lies within its round, which is {hi - lo:.4g} mm long now: it runs out of the end or into the shoulder", now))
    elif not key:
        need = edge_factor() * was["t"]
        for end, out, have in ((lo, -1, a - lo), (hi, 1, hi - b)):
            if have < need - 1e-6 and seat.free_end(end, out):
                told.append((f"only {have:.4g} mm to the open end, the ring needs {need:.4g} mm", now))
    return told
