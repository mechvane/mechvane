"""Do the parts of an assembly run into each other while a joint moves (#458)?

`interference.judge` tells what collides in one pose. Here a joint is driven through its range and every pose is judged that way, so
threads, pressed-in inserts and declared contacts stay intended. The range is not cut into equal steps: gaps between two poses are
halved where the parts travel far, until no point of a moving part travels more than `travel` mm between two poses. Where a pair
starts or stops to collide, the place is then found by halving too.

It all happens on a copy in a session of its own: the open design keeps its pose, its undo history and its unsaved work, also when
SolidCraft does not answer in time and is stopped, and nobody who works in the window sees parts move.
"""

import itertools
import math
import shutil
import tempfile
import time
from pathlib import Path

from . import geometry as g, interference
from .solidcraft import Session, SolidCraftError

TRAVEL = 2.0  # mm a point of a moving part may travel between two poses
FIRST = 24  # parts the range is cut into at least before the travel is known
TURN = 15.0  # ° no part may turn between two of them: a whole turn would look like no travel at all
ACCURACY = 0.05  # ° or mm to which the start and end of a collision are found
SECONDS = 60.0  # for the whole call
SAME = 1e-6  # ° or mm


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _r(x):
    return round(x, 2) + 0.0


class _Drive:
    """One value of one joint, driven through poses that are each judged once."""

    def __init__(self, s, conns, joint, index, tolerance, boxes, parts):
        self.s, self.conns, self.joint, self.index, self.tolerance, self.boxes = s, conns, joint, index, tolerance, boxes
        self.parts, self.stride = parts, 0.0  # the first cut of the range, and how far that is
        self.at = joint["values"][index]["value"]
        self.poses = {}  # value reached -> {"hits": {pair: collision}, "places": {body: transform}}
        self.asked = {}  # value asked for -> value reached
        self.why = {}  # value reached instead of the one asked for -> reason
        self.not_checked = []

    def go(self, v: float) -> float:
        """Drive to `v` and judge the pose there; the value reached, which a limit or a closed loop may hold back."""
        v = round(v, 9)
        if v in self.asked:
            return self.asked[v]
        # over poses it can reach to one far away, so that a closed loop stays on its branch
        for p in sorted((p for p in self.poses if min(self.at, v) < p < max(self.at, v)), reverse=v < self.at):
            if abs(p - self.at) >= self.stride / 2:
                self._drive(p)
                self.at = p
        r = self._drive(v)
        at = r["values"][self.index]["value"]
        if abs(at - v) <= SAME:
            at = v
        else:
            at = round(at, 9)
            held = next((h.get("why") for h in r.get("held") or [] if h.get("name") == r["values"][self.index]["name"]), None)
            self.why[at] = held or r.get("reason") or "the joint does not go further"
        if r.get("reason") and not r.get("moved") and not r.get("held") and self.poses:
            self.why[at] = r["reason"]
        self.asked[v] = self.at = at
        if at not in self.poses:
            pose = interference.judge(self.s, self.conns, self.tolerance)
            self.not_checked += [n for n in pose["not_checked"] if n not in self.not_checked]
            self.poses[at] = {"hits": {frozenset(c["bodies"]): c for c in pose["collisions"]},
                              "places": {n: b["transform"] for n, b in pose["bodies"].items()}}
        return at

    def _drive(self, v: float) -> dict:
        return self.s.cmd("joint.drive", {"joint": self.joint["id"], "index": self.index, "value": v, "quiet": True})

    def travel(self, u: float, v: float) -> float:
        """The furthest a corner of a part's bounding box is from where it was, between two poses."""
        a, b = self.poses[u]["places"], self.poses[v]["places"]
        return max((math.dist(g.apply_point(a[n], c), g.apply_point(b[n], c)) for n in a if n in b and a[n] != b[n] for c in self.boxes.get(n, ())),
                   default=0.0)


def _corners(s, bodies: dict) -> dict:
    """The corners of every body's bounding box, in the coordinates of its part."""
    out = {}
    for b in s.cmd("document.inspect", {"measure": True}).get("bodies", []):
        box, place = b.get("bbox"), bodies.get(b["name"])
        if box and place:
            back = g.invert_rigid(place["transform"])
            out[b["name"]] = [g.apply_point(back, c) for c in itertools.product(*zip(box["min"], box["max"]))]
    return out


def _span(value: dict, given) -> tuple[float, float, str] | None:
    """The range to drive a joint value through and where it comes from; None when it has no end."""
    if given is not None:
        return float(given[0]), float(given[1]), "given"
    lo, hi = value.get("limits") or (None, None)
    if lo is not None and hi is not None:
        return lo, hi, "limits"
    return (value["value"] - 180, value["value"] + 180, "full turn") if value["unit"] == "deg" else None


def _parts(joints: list, links: list, joint: dict, index: int, width: float) -> int:
    """Into how many parts to cut a range first, so that neither the joint nor one that follows it through motion links (a spindle, a
    gear) turns more than `TURN` in one of them."""
    units = {(j["id"], i): v["unit"] for j in joints for i, v in enumerate(j["values"])}
    rate, todo = {(joint["id"], index): 1.0}, [(joint["id"], index)]
    while todo:
        a = todo.pop()
        for k in links:
            b = (k["b"], k.get("ib", 0))
            if (k["a"], k.get("ia", 0)) == a and b not in rate:
                rate[b] = rate[a] * abs(k.get("ratio", 1.0))
                todo.append(b)
    turn = max((w for v, w in rate.items() if units.get(v) == "deg"), default=0.0)
    return max(FIRST, math.ceil(width * turn / TURN - SAME))


def _sweep(d: _Drive, value: dict, span, travel: float, seconds: float) -> dict:
    """Drive the value through `span` for up to `seconds`. The joint never jumps: it goes from pose to neighbouring pose, first outwards
    from where it stands, then to and fro with the gaps halved each time, so a closed loop is followed on the branch it is on."""
    lo, hi, source = span
    now = value["value"]
    began = time.monotonic()
    until, refine_until = began + 0.75 * seconds, began + seconds
    late = []
    d.stride = (hi - lo) / d.parts
    start = d.go(min(max(now, lo), hi))
    at_start = {p: c["volume_mm3"] for p, c in d.poses[start]["hits"].items()}

    def new(v) -> set:
        """What collides at `v` and not at the start: a pair that did there already (a tight fit) counts once it shares clearly more."""
        return {p for p, c in d.poses[v]["hits"].items() if p not in at_start or c["volume_mm3"] > 1.2 * at_start[p] + 1}

    def differ(u, v) -> bool:
        return d.poses[u]["hits"].keys() != d.poses[v]["hits"].keys() or new(u) != new(v)

    home = d.s.cmd("edit.checkpoint")["checkpoint"]
    for end in (hi, lo):
        n = math.ceil(abs(end - start) / d.stride - SAME)
        for i in range(1, n + 1):
            if time.monotonic() > until:
                late.append(end)
                break
            v = start + (end - start) * i / n
            if abs(d.go(v) - v) > SAME:
                break  # held back: the rest of this side is out of reach
        if end == hi:
            d.s.cmd("edit.restore_checkpoint", {"checkpoint": home})
            d.at = start
    values = sorted(d.poses)
    if len(values) == 1 and not late:
        return {"reason": next(iter(d.why.values()), "driving it moves nothing")}

    down = False  # the joint stands at the low end now
    known = {}  # (u, v) -> travel

    def between(u, v):
        if (u, v) not in known:
            known[u, v] = d.travel(u, v)
        return known[u, v]

    def halve(wide, least, stop) -> bool:
        """Put a pose in the middle of every gap `wide` picks, walking from one end to the other, until none is left; False when `stop` came first."""
        nonlocal down
        closed = set()  # gaps with no pose of their own in the middle: a loop that does not close there
        while True:
            values = sorted(d.poses)
            gaps = [g for g in zip(values, values[1:]) if g[1] - g[0] > least and g not in closed and wide(*g)]
            if not gaps:
                return True
            for u, v in reversed(gaps) if down else gaps:
                if time.monotonic() > stop:
                    return False
                if not u < d.go((u + v) / 2) < v:
                    closed.add((u, v))
            down = not down

    fine = halve(lambda u, v: between(u, v) > travel, 100 * SAME, until)
    sharp = halve(differ, ACCURACY, refine_until)
    values = sorted(d.poses)
    gaps = list(zip(values, values[1:]))
    widest = max((between(u, v) for u, v in gaps), default=0.0)
    accuracy = max([ACCURACY] + [v - u for u, v in gaps if differ(u, v)])
    if late:
        late = f"out of time: driven from {_r(values[0]):g} to {_r(values[-1]):g} only"
    elif not fine:
        late = f"out of time: parts travel up to {widest:.2f} mm between two poses"
    elif widest > travel:
        late = f"the mechanism jumps: parts travel {widest:.2f} mm between two poses next to each other"
    elif not sharp:
        late = f"out of time: contacts are found to {accuracy:.2f} only"

    collisions = []
    for pair in dict.fromkeys(p for v in values for p in d.poses[v]["hits"]):
        hit = [v for v in values if pair in d.poses[v]["hits"]]
        runs = []
        for i, v in enumerate(values):
            if pair in d.poses[v]["hits"]:
                if i and pair in d.poses[values[i - 1]]["hits"]:
                    runs[-1][1] = v
                else:
                    runs.append([v, v])
        worst = max(hit, key=lambda v: d.poses[v]["hits"][pair]["volume_mm3"])
        first = min(hit, key=lambda v: abs(v - start))
        c = d.poses[worst]["hits"][pair]
        more = min((v for v in hit if pair in at_start and pair in new(v)), key=lambda v: abs(v - start), default=None)
        unit = "°" if value["unit"] == "deg" else " mm"
        where = "already where the motion starts" if pair in at_start else f"from {_r(first):g}{unit} on"
        if more is not None:
            where += f", deeper from {_r(more):g}{unit} on"
        collisions.append({**{k: c[k] for k in ("kind", "parts", "bodies", "connection") if k in c}, "first_contact": _r(first), "at_start": pair in at_start,
                           **({"deeper_from": _r(more)} if more is not None else {}),
                           "between": [[_r(a), _r(b)] for a, b in runs], "worst": {"at": _r(worst), **{k: c[k] for k in ("volume_mm3", "center")}},
                           "message": f"{c['parts'][0]} and {c['parts'][1]} collide {where} ({c['volume_mm3']:g} mm³ at {_r(worst):g}{unit})"})
    collisions.sort(key=lambda c: abs(c["first_contact"] - start))

    i = values.index(start)
    down = up = i
    while down and not new(values[down - 1]):
        down -= 1
    while up < len(values) - 1 and not new(values[up + 1]):
        up += 1
    stopped = [{"at": _r(v), "reason": d.why[v]} for v, end in ((values[0], lo), (values[-1], hi)) if v in d.why and abs(v - end) > SAME]
    return {"range": [_r(lo), _r(hi)], "range_from": source, "start": _r(start), "free": [_r(values[down]), _r(values[up])], "collisions": collisions,
            **({"stopped": stopped} if stopped else {}), "poses": len(values), "travel_per_pose_mm": _r(widest), "accuracy": _r(accuracy), "late": late or None}


def check(ws, doc, joint: str | None = None, range: list | None = None, value: str | None = None, travel: float = TRAVEL,
          tolerance: float = interference.MIN_VOLUME, seconds: float = SECONDS) -> dict:
    """Drive `joint` (or every joint that can move, one after the other) through its range and name the pairs that collide on the way."""
    for name, x, unit, low in (("travel", travel, "mm", 0.01), ("tolerance", tolerance, "mm³", 0), ("seconds", seconds, "s", 1)):
        if not _number(x) or x < low:
            raise ValueError(f"{name} must be a number of {unit} from {low:g} on, got {x!r}")
    if range is not None:
        if joint is None:
            raise ValueError("range belongs to one joint: name it with joint")
        if not isinstance(range, (list, tuple)) or len(range) != 2 or not all(map(_number, range)) or not range[0] < range[1]:
            raise ValueError(f"range must be [from, to] in degrees or mm with from below to, got {range!r}")
    listed = doc.session.cmd("joint.list")
    joints = [j for j in listed.get("joints", []) if j.get("values")]
    # a value a motion link sets moves with the joint it follows, not by itself
    led = {(k["b"], k.get("ib", 0)) for k in listed.get("links") or []} if joint is None else set()
    if joint is not None:
        joints = [j for j in joints if joint in (j["name"], j["id"])]
        if not joints:
            raise ValueError(f"no joint {joint!r} that can move in {doc.name!r}")
        if joints[0].get("suppressed"):
            raise ValueError(f"joint {joint!r} is suppressed")
    jobs = [(j, i, v) for j in joints if not j.get("suppressed") for i, v in enumerate(j["values"]) if (value is None or v["name"] == value) and (j["id"], i) not in led]
    if not jobs:
        names = sorted({v["name"] for j in joints for v in j["values"]})
        raise ValueError(f"no value {value!r}, there is: {', '.join(names)}" if value is not None and names else f"no joint in {doc.name!r} can move")
    if range is not None and len(jobs) > 1:
        raise ValueError(f"joint {joint!r} moves in more than one way: say with value which one the range is for ({', '.join(v['name'] for _, _, v in jobs)})")

    problems = []
    conns = interference._connections(ws, doc.metadata(), problems=problems)
    out, not_checked = [], list(problems)
    folder = Path(tempfile.mkdtemp(prefix=".mechvane-motion-", dir=ws.root))
    s = None
    try:
        copy = folder / "copy.solidcraft"
        doc.session.cmd("file.export", {"path": str(copy), "format": "json"})
        s = Session(allow_paths=[p for p in (ws.root, doc.base_dir) if p])
        s.tool("open", {"path": str(copy)})
        s.timeout = seconds + 30  # one command must not take much longer than the whole check may
        s.cmd("contact.disable_all")  # contact sets would stop the joint before the collision they are there for
        boxes = _corners(s, interference.judge(s, conns, tolerance)["bodies"])
        t0 = time.monotonic()
        for n, (j, i, v) in enumerate(jobs):
            what = {"joint": j["name"], "value": v["name"], "unit": v["unit"]}
            span = _span(v, range)
            if span is None:
                not_checked.append({**what, "reason": "the travel has no limits: pass range, or give the joint limits (joint.limits)"})
                continue
            left = seconds - (time.monotonic() - t0)
            d = _Drive(s, conns, j, i, tolerance, boxes, _parts(listed["joints"], listed.get("links") or [], j, i, span[1] - span[0]))
            cp = s.cmd("edit.checkpoint")["checkpoint"]
            try:
                r = _sweep(d, v, span, travel, max(left, 0) / (len(jobs) - n))
            except SolidCraftError as e:
                not_checked.append({**what, "reason": str(e)})
                if s.dead():
                    not_checked += [{"joint": k["name"], "value": w["name"], "unit": w["unit"], "reason": "not reached"} for k, _, w in jobs[n + 1:]]
                    break
                s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
                continue
            s.cmd("edit.restore_checkpoint", {"checkpoint": cp})
            not_checked += [x for x in d.not_checked if x not in not_checked]
            if "reason" in r:
                not_checked.append({**what, **r})
                continue
            late = r.pop("late")
            if late:
                not_checked.append({**what, "reason": late + ("; pass more seconds, a smaller range or a single joint" if late.startswith("out") else "")})
            out.append({**what, **r})
    finally:
        if s is not None:
            s.close()
        shutil.rmtree(folder, ignore_errors=True)
    return {"status": "fail" if any(m["collisions"] for m in out) else "incomplete" if not_checked else "ok", "motions": out, "not_checked": not_checked}
