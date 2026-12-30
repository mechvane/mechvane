"""Do the parts of an assembly run into each other where they stand (#51)?

SolidCraft measures the shared volume of every pair (`inspect.interference`). It also knows a screw in a tapped hole of its size as
intended, but then says nothing when the screw is too long and stands on the bottom of the hole, and it takes a threaded insert
pressed into its hole for a collision. Both are decided here from the numbers: a thread or a press fit shares the ring between
the two diameters with its hole, over the length they have in common. What is more than that ring is a collision.
"""

import json
import math
import re
import zipfile
from pathlib import Path

from . import files_on_disk, geometry as g, query, read_metadata
from .solidcraft import SolidCraftError

SAME_AXIS = 0.05  # mm between two axes, still one seat
MIN_VOLUME = 0.01  # mm³: up to this it is contact (SolidCraft's own default for `inspect.clearance`)
SEAT = 0.65  # smallest hole a thread or an insert is made for, as part of its own diameter (Tr10x3: 7 / 10, M1: 0.75)
SLACK = 0.02  # part of the ring's volume left to rounding
CONTACT = 1e-4  # mm: closer than this is touching, not a gap


def _file_metadata(ws, path: Path) -> dict:
    """What Mechvane recorded in an assembly file."""
    try:
        with zipfile.ZipFile(path) as zf:
            meta = json.loads(zf.read("document.json")).get("metadata")
    except (zipfile.BadZipFile, KeyError, ValueError):  # another file format: SolidCraft reads it
        reader = ws.reader(path)
        try:
            meta = reader.cmd("document.metadata").get("metadata")
        finally:
            reader.close()
    return files_on_disk(read_metadata(meta), path.parent)


def _connections(ws, meta: dict, name_of=None, prefix: str = "", problems: list | None = None, trail: tuple = ()) -> dict:
    """The bolted connections of an assembly and of the subassemblies in it, whose own files describe them:
    {id: {"screws", "inserts", "fasteners", "seat" (the part the thread or insert is in), "thread_depth"}}, with the names the
    occurrences have in the outermost assembly. A subassembly's id comes first ("Sub/Bolt1")."""
    name_of = name_of or (lambda name: name)
    out = {}
    for cid, c in (meta.get("bolted_connections") or {}).items():
        # one fastener can also be named alone (`screw`)
        kinds = {k: {name_of(o) for o in (c.get(k) or []) + [c.get(k[:-1])] if isinstance(o, str)} - {None}
                 for k in ("screws", "nuts", "inserts", "washers")}
        out[prefix + cid] = {"screws": kinds["screws"], "inserts": kinds["inserts"], "fasteners": set().union(*kinds.values()),
                             "seat": name_of((c.get("parts") or [{}])[-1].get("occurrence")), "thread_depth": c.get("thread_depth")}
    for sub, info in (meta.get("subassemblies") or {}).items():
        file = Path(info.get("file") or "")
        if file in trail:
            continue
        try:
            inner = _file_metadata(ws, file)
        except (OSError, ValueError, SolidCraftError) as e:
            problems.append({"parts": [info.get("occurrence") or sub], "reason": f"its file could not be read for bolted connections: {e}"})
            continue
        names = {n: name_of(v.get("occurrence")) for n, v in (info.get("parts") or {}).items()}
        out.update(_connections(ws, inner, names.get, f"{prefix}{sub}/", problems, (*trail, file)))
    return out


def _cylinders(session, body: dict, axis=None) -> list[tuple]:
    """(radius, point on the axis, axis, range along `axis` or its own) of the body's round faces, in assembly coordinates."""
    faces, edges = query._fetch_faces_and_edges(session, body)
    out = []
    for f in faces:
        if not (c := f.get("cylinder")):
            continue
        d = axis or g.unit(c["axis"])
        at = [g.dot(p, d) for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e["start"], e["end"])]
        if at:
            out.append((c["radius"], c["origin"], g.unit(c["axis"]), (min(at), max(at))))
    return out


def _major(designation: str) -> float | None:
    """Nominal diameter of a metric or trapezoidal thread (`M5x0.8`: 5, `Tr 10x3`: 10); None for others."""
    m = re.match(r"(?:M|Tr) ?(\d+(?:\.\d+)?)", designation or "")
    return float(m.group(1)) if m else None


def _ring(session, inner: dict, outer: dict, length: float | None = None, major: float | None = None) -> float | None:
    """Volume of the ring a thread or press fit of `inner` shares with its hole in `outer`; None without such a seat.
    `length`: the engagement SolidCraft names; it knows only the longest of several, so what the round faces have in common along the
    axis counts where that is more. `major`: the thread's
    nominal diameter, so that a screw's head is not taken for its thread."""
    spans = {}  # per pair of diameters the stretches they have in common: a fork or a groove leaves gaps between them
    for big_r, o, d, (lo, hi) in _cylinders(session, inner):
        if major is not None and abs(2 * big_r - major) > 0.05 * major:
            continue
        for r, p, axis, (h_lo, h_hi) in _cylinders(session, outer, d):
            start, end = max(lo, h_lo), min(hi, h_hi)
            if SEAT * big_r < r < big_r and g.parallel(d, axis, tol=1e-3) and g.dist_to_line(p, o, d) < SAME_AXIS and end - start > 1e-3:
                spans.setdefault((round(big_r, 3), round(r, 3)), []).append((start, end))
    if not spans:
        return None

    def reach(parts):
        total, at = 0.0, -math.inf
        for start, end in sorted(parts):
            total += max(0.0, end - max(start, at))
            at = max(at, end)
        return total
    # the seat is the hole with the longest stretch: a narrower one behind it is no seat, what goes into it collides
    (big_r, r), parts = max(spans.items(), key=lambda kv: reach(kv[1]))
    return math.pi * (big_r ** 2 - r ** 2) * max(reach(parts), length or 0.0)


def _r(x, n=3):
    return [round(v, n) + 0.0 for v in x] if isinstance(x, (list, tuple)) else round(x, n)


def judge(s, conns: dict, tolerance: float = MIN_VOLUME) -> dict:
    """The pairs that share volume in the pose the session `s` shows: `collisions`, `intended` and `not_checked`, with the placed
    `bodies` and how many were `checked`. `conns` are the bolted connections (`_connections`)."""
    bodies = {b["world_name"]: b for b in query._placed_bodies(s)}
    not_checked = []
    of_conn = {o: cid for cid, c in conns.items() for o in c["fasteners"]}

    def part(body):
        return bodies[body]["occurrence"] if body in bodies else body

    def name(body):  # the connections know a part by its own name, not by its place in a subassembly
        return bodies[body]["occurrence_name"] if body in bodies else body

    def conn(body):
        return of_conn.get(name(body))

    raw = s.cmd("inspect.interference", {"skip_within": "occurrence"})
    threads = {(t["a"], t["b"]): t for t in raw.get("thread_engagements") or []}
    other_hand = {frozenset((t["a"], t["b"])) for t in raw.get("thread_hand_mismatches") or []}
    collisions, intended = [], []

    for it in raw.get("interferences", []):
        a, b, volume = it["a"], it["b"], it["volume_mm3"]
        if volume <= tolerance:
            continue
        out = {"parts": [part(a), part(b)], "bodies": [a, b], "volume_mm3": _r(volume), "center": _r(it["center"]),
               "bbox": {k: _r(v) for k, v in it["bbox"].items()}}
        if (it.get("intent") or "").startswith("intended: declared"):  # assembly.intended_contact or exclude_pairs
            intended.append({"parts": out["parts"], "reason": it["intent"].removeprefix("intended: ")})
            continue
        cid = conn(a) or conn(b)
        if cid:
            out["connection"] = cid
        thread = threads.get((a, b)) or threads.get((b, a))
        c = conns.get(cid) or {"screws": set(), "inserts": set(), "seat": None, "thread_depth": None}
        # an insert belongs into the connection's last part; what it shares with the others is a collision
        insert = next((x for x, y in ((a, b), (b, a)) if name(x) in c["inserts"] and name(y) == c["seat"]), None)
        if thread or insert:
            inner = thread["a"] if thread else insert
            outer = b if inner == a else a
            engaged = thread["engagement_length_mm"] if thread else None
            ring = _ring(s, bodies[inner], bodies[outer], engaged, _major(thread["designation"]) if thread else None) if inner in bodies and outer in bodies else None
            what = f"{thread['designation']} thread, {engaged:g} mm engaged" if thread else "threaded insert pressed into its hole"
            if ring is None:
                collisions.append({"kind": "not_a_seat", **out, "message": f"{part(inner)} and {part(outer)} share {volume:.2f} mm³ and no round "
                                   "hole for the thread or insert was found there"})
                continue
            if volume - ring > max(0.1, SLACK * ring):
                kind, text = ("screw_on_bottom", "the screw is too long for its hole") if thread else ("collision", "the insert does not sit in its hole")
                collisions.append({"kind": kind, **out, "message": f"{part(inner)} runs {volume - ring:.2f} mm³ into solid material of {part(outer)} "
                                   f"beyond the {what}: {text}"})
                continue
            depth = c["thread_depth"] if thread and name(inner) in c["screws"] else None
            if depth and engaged > depth + 0.05:
                collisions.append({"kind": "screw_past_thread", **out, "message": f"{part(inner)} reaches {engaged:g} mm into {part(outer)}, the thread of "
                                   f"{cid} is {depth:g} mm deep: the screw is too long and jams before it clamps"})
                continue
            intended.append({"parts": out["parts"], "reason": what})
            continue
        message = f"{part(a)} and {part(b)} share {volume:.2f} mm³"
        if frozenset((a, b)) in other_hand:
            message += ": left-hand thread in a right-hand one"
        elif {name(a), name(b)} & (c["screws"] | c["inserts"]):
            message += f" in {cid}: is the screw too long, or its hole in the wrong place?"
        collisions.append({"kind": "collision", **out, "message": message})

    not_checked += [{"parts": [part(u["a"])] + ([part(u["b"])] if u.get("b") else []), "reason": u.get("reason", "")} for u in raw.get("unchecked") or []]
    if raw.get("truncated"):
        not_checked.append({"parts": [], "reason": "too many pairs: SolidCraft left some out"})
    if raw.get("budget_exceeded"):
        not_checked.append({"parts": [], "reason": "SolidCraft ran out of time and left some pairs out"})
    return {"collisions": collisions, "intended": intended, "not_checked": not_checked, "bodies": bodies, "checked": raw.get("checked", len(bodies))}


def check(ws, doc, clearance: float = 0.0, tolerance: float = MIN_VOLUME) -> dict:
    """Pairs of parts that share volume, screws that stand on the bottom of their hole or run past its thread and, with
    `clearance`, pairs with a smaller gap than that. Up to `tolerance` mm³ of shared volume is contact."""
    for name, x, unit in (("clearance", clearance, "mm"), ("tolerance", tolerance, "mm³")):
        if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x) or x < 0:
            raise ValueError(f"{name} must be a number of {unit} from 0 on, got {x!r}")
    s = doc.session
    not_checked = []
    conns = _connections(ws, doc.metadata(), problems=not_checked)
    pose = judge(s, conns, tolerance)
    collisions, bodies = pose["collisions"], pose["bodies"]
    not_checked += pose["not_checked"]
    fasteners = {o for c in conns.values() for o in c["fasteners"]}

    def part(body):
        return bodies[body]["occurrence"] if body in bodies else body

    def conn(body):
        return bodies[body]["occurrence_name"] in fasteners if body in bodies else body in fasteners

    too_close = []
    if clearance > 0:
        near = s.cmd("inspect.clearance", {"clearance": clearance, "skip_within": "occurrence", "ignore_thread_engagement": True})
        for n in near.get("near") or []:
            a, b, gap = n["a"], n["b"], n["distance_mm"]
            if gap <= CONTACT or gap >= clearance or conn(a) or conn(b):  # touching is meant; a screw's play in its hole too
                continue
            too_close.append({"parts": [part(a), part(b)], "bodies": [a, b], "gap_mm": _r(gap), "from": _r(n["from"]), "to": _r(n["to"]),
                              "message": f"{part(a)} and {part(b)} are {gap:.2f} mm apart, less than {clearance:g} mm"})
        if near.get("truncated"):
            not_checked.append({"parts": [], "reason": "too many pairs: SolidCraft left some gaps out"})
        seen = {tuple(n["parts"]) for n in not_checked}
        not_checked += [x for x in ({"parts": [part(u["a"])] + ([part(u["b"])] if u.get("b") else []), "reason": u.get("reason", "")}
                                    for u in near.get("unchecked") or []) if tuple(x["parts"]) not in seen]

    return {
        "status": "fail" if collisions or too_close else "incomplete" if not_checked else "ok",
        "collisions": collisions,
        **({"too_close": too_close} if clearance > 0 else {}),
        "intended": pose["intended"],
        "not_checked": not_checked,
        "bodies": pose["checked"],
    }
