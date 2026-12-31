"""Do the hole and the shaft on a joint's axis fit each other (#48)?

For each joint that turns or slides on an axis (`revolute`, `cylindrical`) the round faces of both parts around that axis are
compared where they lie at the same height: a hole of one part, a shaft of the other. The parts are read from their own files as saved.
Diameters are nominal sizes; whether a fit such as H7/g6 leaves play is calculated from ISO 286 when the caller names it."""

from pathlib import Path

from . import geometry as g, iso286, links
from .documents import same_file

MOVING = ("revolute", "cylindrical")
SAME = 1e-3  # mm: diameters this close are one nominal size
OVERLAP = 1e-2  # mm along the axis


def _definitions(reader) -> dict:
    """{feature id: feature with its definition}, for the features that can make a hole."""
    out = {}
    for f in reader.cmd("document.inspect", {"measure": False}).get("timeline", []):
        kind = f.get("type") or ""
        if kind in ("HoleFeature", "CylinderFeature", "ExtrudeFeature", "MirrorFeature") or kind.endswith("PatternFeature"):
            f = dict(f, definition=reader.cmd("timeline.inspect", {"feature": f["id"]}).get("definition", {}))
        out[f["id"]] = f
    return out


class _Parts:
    """The parts' faces, read once per file."""

    def __init__(self, ws):
        self.ws, self.open = ws, {}

    def get(self, file: str) -> tuple:
        if file not in self.open:
            reader = self.ws.reader(file)
            try:
                faces = links._part_faces(reader)
                edges = {b: reader.cmd("model.edges", {"body": b}).get("edges", []) for b in dict.fromkeys(f["body"] for f in faces)}
                self.open[file] = (reader, faces, _definitions(reader), edges, reader.cmd("model.threads").get("threads", []))
            except Exception:  # not kept: the next joint with this part gets the error too
                reader.close()
                raise
        return self.open[file]

    def close(self):
        for reader, *_ in self.open.values():
            reader.close()


def _sections(faces: list[dict], edges: list[dict], o, d) -> list[tuple[list[dict], tuple[float, float]]]:
    """The faces of one diameter as separate seats with their range along the axis: two walls of a housing are two seats, the two
    halves of one bore are one."""
    ranges = []
    for f in faces:
        half = g.cylinder_group_length([f]) / 2.0
        mid = g.dot(g.sub(f["centroid"], o), d)
        at = [g.dot(g.sub(p, o), d) for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e.get("start"), e.get("end")) if p]
        # an edge that closes on itself has one point only: a bore through a slanted face goes further than its edges say
        if not at or not g.cylinder_group_is_open([f]):
            at += [mid - half, mid + half]
        ranges.append((min(at), max(at), f))
    out = []
    for lo, hi, f in sorted(ranges, key=lambda r: r[:2]):
        if out and lo < out[-1][2] - OVERLAP:
            out[-1][0].append(f)
            out[-1][2] = max(out[-1][2], hi)
        else:
            out.append([[f], lo, hi])
    return [(grp, (lo, hi)) for grp, lo, hi in out]


def _rounds(parts: _Parts, occ: dict, file: str, origin, z) -> list[dict]:
    """The closed cylinders of one part around the joint axis: diameter, hole or shaft, range along the axis (world), its thread."""
    reader, faces, definitions, edges, threads = parts.get(file)
    o, d = links._to_part(occ, origin, z)
    out = []
    for body in dict.fromkeys(f["body"] for f in faces):
        groups = g.group_cylindrical_faces([f for f in faces if f["body"] == body and f.get("cylinder")])
        seats = [s for grp in groups if links._on_cylinder(grp[0], o, d) for s in _sections(grp, edges[body], o, d)
                 if not g.cylinder_group_is_open(s[0])]
        if not seats:
            continue
        others = [grp for grp in groups if not links._on_cylinder(grp[0], o, d)]
        problems: list[str] = []
        holes = g.classify_hole_groups(reader, body, [grp for grp, _ in seats] + others, definitions, problems=problems)
        if problems:
            raise ValueError(problems[0])
        for (grp, span), hole in zip(seats, holes):
            r = grp[0]["cylinder"]["radius"]
            seat = {"face": grp[0]["name"], "diameter": round(2.0 * r, 4), "hole": hole, "range": span}
            for th in threads:
                if th.get("body") != body or g.dist_to_line(th["axis_point"], o, d) > 0.05 or abs(th["radius"] - r) > 0.05:
                    continue
                ends = [g.dot(g.sub(g.add(th["axis_point"], g.scale(th["axis"], th[k])), o), d) for k in ("start", "end")]
                if _overlap(seat, {"range": (min(ends), max(ends))}):
                    seat["thread"] = th.get("designation") or "thread"
            out.append(seat)
    return out


def _judge(pair: dict, moving: bool, fit: str | None) -> dict:
    hole, shaft, play = pair["hole"]["diameter"], pair["shaft"]["diameter"], pair["clearance_mm"]
    if fit and play >= -SAME:
        if play > SAME:
            return {"status": "warn", "message": f"{fit} not checked: hole Ø {hole:g} and shaft Ø {shaft:g} mm have no common nominal size"}
        limits = iso286.fit(hole, fit)
        lo, hi, kind = limits["min_clearance_um"], limits["max_clearance_um"], limits["kind"]
        out = {"fit": limits["fit"], "kind": kind, "min_clearance_um": lo, "max_clearance_um": hi}
        said = f"{limits['fit']} at Ø {hole:g} mm: clearance {lo:g} to {hi:g} µm"
        if moving and kind == "interference":
            return {**out, "status": "fail", "message": f"{said}, always tight: the joint cannot move"}
        if moving and kind == "transition":
            return {**out, "status": "warn", "message": f"{said}: may be tight, the joint may not move"}
        if not moving and kind == "clearance":
            return {**out, "status": "warn", "message": f"{said}, always loose: the fit alone does not hold the rigid joint"}
        return {**out, "status": "ok", "message": said}
    if play < -SAME:
        return {"status": "fail" if moving else "warn", "message": f"shaft Ø {shaft:g} mm is larger than hole Ø {hole:g} mm by {-play:g} mm"
                                                                   + (": the joint cannot move" if moving else "")}
    if play > SAME:
        return {"status": "ok", "message": f"clearance {play:g} mm (hole Ø {hole:g}, shaft Ø {shaft:g} mm)"}
    return {"status": "ok", "message": f"hole and shaft Ø {hole:g} mm: whether they move depends on the fit, name it in `fits`"}


def _overlap(one: dict, other: dict) -> bool:
    return min(one["range"][1], other["range"][1]) - max(one["range"][0], other["range"][0]) > OVERLAP


def _touching(holes_of: list[dict], shafts_of: list[dict]) -> list[tuple[dict, dict]]:
    """(hole of one part, shaft of the other) at the same height, where the material of one could meet that of the other. A bearing
    20/47 in a round housing 47/70 is no shaft 70 in a hole 20: the housing begins where the bearing ends."""
    out = []
    for shaft in (r for r in shafts_of if not r["hole"]):
        for hole in (r for r in holes_of if r["hole"] and _overlap(r, shaft)):
            both = {"range": (max(hole["range"][0], shaft["range"][0]), min(hole["range"][1], shaft["range"][1]))}
            begins = max((r["diameter"] for r in shafts_of if r["hole"] and r["diameter"] < shaft["diameter"] and _overlap(r, both)), default=0.0)
            # without a round outside (a hexagon with a bore) only the bore says where the part is
            ends = min((r["diameter"] for r in holes_of if not r["hole"] and r["diameter"] > hole["diameter"] and _overlap(r, both)),
                       default=hole["diameter"])
            if begins < max(ends, hole["diameter"]) - SAME:
                out.append((hole, shaft))
    return out


def _tightest(pairs: list[dict]) -> dict:
    """The pair that decides: where shafts are too large the one that is so by the least (a tube in a bush: not its bore against the
    outside of the bush), else the one with the least play."""
    tight = [p for p in pairs if p["clearance_mm"] < -SAME]
    return max(tight, key=lambda p: p["clearance_mm"]) if tight else min(pairs, key=lambda p: p["clearance_mm"])


def _known_fit(spec: str) -> None:
    """Refuses a misspelled fit before anything is read; some classes are not tabled for every size."""
    for size in (3, 20, 100):
        try:
            iso286.fit(size, spec)
            return
        except ValueError as e:
            error = e
    raise error


def check(ws, doc, fits: dict[str, str] | None = None) -> list[dict]:
    """One entry per moving joint and per joint named in `fits` ({joint: "H7/g6"}): the tightest hole and shaft on its axis."""
    fits = dict(fits or {})
    s = doc.session
    joints = {j["name"]: j for j in s.cmd("joint.list").get("joints", [])}
    unknown = sorted(set(fits) - set(joints))
    if unknown:
        raise ValueError(f"fits: no joint {', '.join(map(repr, unknown))}; joints here: {', '.join(joints) or 'none'}")
    for spec in fits.values():
        _known_fit(spec)
    wanted = [n for n, j in joints.items() if n in fits or (j.get("type") in MOVING and not j.get("suppressed"))]
    if not wanted:
        return []
    occs, linked, frames = links._occurrences(s), links._links(s), links._frames(s)
    parts, out = _Parts(ws), []
    try:
        for name in wanted:
            item = {"joint": name, "type": joints[name].get("type")}
            try:
                sides = {}
                for side, (occ_id, origin, z) in frames[name].items():
                    occ = occs.get(occ_id)
                    link = linked.get(occ["component"]) if occ else None
                    if not link or origin is None or not Path(link["file"]).is_file():
                        raise ValueError(f"side {side} is no part with its own file")
                    # one axis for both sides: that of side a, so the ranges can be compared
                    sides[side] = (occ, link["file"], *frames[name]["a"][1:])
                rounds = {side: _rounds(parts, *v) for side, v in sides.items()}
            except Exception as e:  # noqa: BLE001 - said in the result, the other joints are still checked
                out.append({**item, "status": "not_checked", "message": f"not checked: {e}"})
                continue
            files = {Path(v[1]).resolve() for v in sides.values()}
            unsaved = sorted(d.path.name for d in ws.docs.values() if d.path and any(same_file(d.path, f) for f in files) and not d.dead() and d.dirty())
            saved = f" (as saved: {', '.join(unsaved)} with unsaved changes)" if unsaved else ""
            pairs, threads = [], []
            for h_side, s_side in (("a", "b"), ("b", "a")):
                for hole, shaft in _touching(rounds[h_side], rounds[s_side]):
                    if hole.get("thread"):  # drilled to the core: the screw is always larger, and turns all the same
                        threads.append(f"{hole['thread']} in {sides[h_side][0]['name']} ({hole['face']})")
                        continue
                    pairs.append({"clearance_mm": round(hole["diameter"] - shaft["diameter"], 4),
                                  **{k: {"occurrence": sides[sd][0]["name"], "face": r["face"], "diameter": r["diameter"]}
                                     for k, sd, r in (("hole", h_side, hole), ("shaft", s_side, shaft))}})
            if not pairs and threads:
                out.append({**item, "status": "not_checked", "message": f"a thread, not a fit: {threads[0]}{saved}"})
                continue
            if not pairs:
                out.append({**item, "status": "not_checked",
                            "message": f"no hole of one part around a shaft of the other on the joint's axis{saved}"})
                continue
            pair = _tightest(pairs)
            try:
                verdict = _judge(pair, item["type"] in MOVING, fits.get(name))
            except ValueError as e:  # the size or the class is not in the tables
                verdict = {"status": "not_checked", "message": f"{fits[name]} not checked: {e}"}
            out.append({**item, **verdict, "message": verdict["message"] + saved, **pair})
    finally:
        parts.close()
    return out
