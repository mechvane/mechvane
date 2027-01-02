"""Gate U4 (#222): the bolted connection plugin on real stacks in a headless session.

Every case states its numbers beforehand (screw length, holes, parts, positions). A refusal must leave the design byte-equal in
bodies, volume, joints and undo depth; a success must be exactly one undo step that takes everything back.
    SOLIDCRAFT_CLI=<solidcraft-cli> python3 plugins/bolted/gate.py [case ...]
"""
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mechvane import hole_tables  # noqa: E402
from mechvane.solidcraft import Session, SolidCraftError  # noqa: E402

PACKAGE = str(HERE / "mechvane-bolted")
failures = 0


def ok(label, cond, detail=""):
    global failures
    failures += not cond
    print(("ok   " if cond else "FAIL ") + label + (f": {detail}" if not cond else ""))


def box(s, name, z, h, size=(60, 40), corner=(0, 0), component=True):
    p = {"length": size[0], "width": size[1], "height": h, "corner": [*corner, z], "name": name}
    p.update({"operation": "new_component", "component_name": name} if component else {"operation": "new"})
    return s.cmd("solid.box", p)["created_bodies"][0]


def disc(s, name, z, h, d, bore=0):
    b = s.cmd("solid.cylinder", {"diameter": d, "height": h, "base": [0, 0, z], "operation": "new_component",
                                 "component_name": name, "name": name})["created_bodies"][0]
    if bore:
        s.cmd("solid.hole", {"position": [0, 0, z + h], "direction": [0, 0, -1], "diameter": bore, "targets": [b], "name": f"{name} bore"})
    return b


def state(s):
    """What an undo or a refusal must bring back."""
    m = s.cmd("inspect.measure", {})
    return {"bodies": m["body_count"], "volume": round(sum(b["volume_mm3"] for b in m["bodies"]), 3),
            "joints": len(s.cmd("joint.list", {})["joints"]), "timeline": len(s.cmd("document.inspect", {})["timeline"])}


def seated(s):
    """Occurrences held by a joint (b side: the fasteners)."""
    return {j["b"] for j in s.cmd("joint.list", {})["joints"]}


def undo_depth(s):
    return s.cmd("document.inspect", {})["undo"]


def run(s, **params):
    insp = s.cmd("plugin.inspect", {"path": PACKAGE})
    out = s.cmd("plugin.run", {"path": PACKAGE, "approval": insp["approval"], "entry": "bolted-connection", "params": params})
    res = out.get("result", out)
    return json.loads(res) if isinstance(res, str) else res


def face(body, *p):
    return {"type": "face", "body": body, "point": list(p)}


def bores(s, body):
    """(x, y, radius, axial faces) of the round faces of a body."""
    fs = s.cmd("model.faces", {"body": body})["faces"]
    return sorted({(round(f["cylinder"]["origin"][0], 2), round(f["cylinder"]["origin"][1], 2), round(f["cylinder"]["radius"], 3))
                   for f in fs if f.get("cylinder")})


def holes_of(s, body):
    """Holes as SolidCraft measures them on the finished body: (x, y, diameter, depth, through, counterbore Ø, thread)."""
    return [(round(h["center"][0], 2), round(h["center"][1], 2), round(h["diameter"], 2), round(h["depth"], 2), h["through"],
             round((h.get("counterbore") or {}).get("diameter", 0), 2), (h.get("thread") or {}).get("designation"))
            for h in s.cmd("inspect.holes", {"body": body})["holes"]]


def new_parts(s, old):
    """z range of every body the call added."""
    return sorted((round(b["bbox"]["min"][2], 2), round(b["bbox"]["max"][2], 2)) for b in s.cmd("inspect.measure", {})["bodies"] if b["name"] not in old)


def thread_only(s, d, tap, engaged):
    """SolidCraft calls a screw in its tapped hole intended as a whole; a head inside a wall hides there. Only the thread may overlap."""
    want = math.pi / 4 * (d * d - tap * tap) * engaged
    got = sum(c["volume_mm3"] for c in s.cmd("inspect.interference", {})["interferences"] if c["intent"].startswith("intended"))
    return got <= want * 1.05 + 0.5, (got, want)


def succeeds(s, label, expect, **params):
    before, u0 = state(s), undo_depth(s)
    try:
        t0 = time.perf_counter()
        r = run(s, **params)
        r["_s"] = time.perf_counter() - t0
    except SolidCraftError as e:
        ok(label, False, str(e)[:400])
        return None
    after = state(s)
    got = {k: r.get(k) for k in expect if k in r}
    got.update({"new_bodies": after["bodies"] - before["bodies"], "new_joints": after["joints"] - before["joints"]})
    ok(f"{label}: {r['screw']}, {r['bolts']} bolt(s)", all(got.get(k) == v for k, v in expect.items()), (expect, got, r))
    ok(f"{label}: one undo step", undo_depth(s) - u0 == 1, undo_depth(s) - u0)
    clash = [c for c in s.cmd("inspect.interference", {})["interferences"] if not c["intent"].startswith("intended") and c["volume_mm3"] > 0.01]
    ok(f"{label}: nothing overlaps", not clash, clash)
    ok(f"{label}: every fastener is fixed", not s.cmd("joint.list", {})["errors"]
       and all(d["dof"] == 0 for d in s.cmd("joint.list", {})["dof"] if d["occurrence"] in seated(s)), s.cmd("joint.list", {})["dof"])
    r["_before"] = before
    return r


def undone(s, label, r):
    if r:
        s.cmd("edit.undo", {})
        ok(f"{label}: undo takes everything back", state(s) == r["_before"], (r["_before"], state(s)))


def refused(s, label, needle, **params):
    before, u0 = state(s), undo_depth(s)
    try:
        r = run(s, **params)
        ok(label, False, f"not refused: {r}")
        return
    except SolidCraftError as e:
        msg = str(e)
    ok(f"{label}: refused with the reason", needle in msg, msg[:400])
    ok(f"{label}: nothing left behind", state(s) == before and undo_depth(s) == u0, (before, state(s), u0, undo_depth(s)))


def through(s):
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    # grip 20 - 6.5 (head recess) = 13.5, washer 1.6, nut 5.2 (ISO 4032), two pitches 2.0 -> 22.3 -> 25
    r = succeeds(s, "through M6 sunk", {"screw_length_mm": 25.0, "grip_mm": 13.5, "bolts": 1, "new_bodies": 3, "new_joints": 3},
                 at=[face(a, 20, 20, 20)], size="M6")
    ok("through M6 sunk: bore 6.6 and head recess 11 (ISO 273, DIN 974-1) in the lid, bore only in the plate",
       bores(s, a) == [(20.0, 20.0, 3.3), (20.0, 20.0, 5.5)] and bores(s, b) == [(20.0, 20.0, 3.3)], (bores(s, a), bores(s, b)))
    # washer 1.6 under the plate, nut 5.2 under it, the screw's head sunk 0.5 mm deep and its tip 25 mm below the seat at 13.5
    ok("through M6 sunk: washer, nut and screw sit where they belong", new_parts(s, (a, b)) == [(-11.5, 19.5), (-6.8, -1.6), (-1.6, 0.0)], new_parts(s, (a, b)))
    undone(s, "through M6 sunk", r)
    # grip 20, washers 1.6 + 1.6, nut 5.2, two pitches -> 30.4 -> 35
    r = succeeds(s, "through M6 on top, two washers", {"screw_length_mm": 35.0, "grip_mm": 20.0, "new_bodies": 4, "new_joints": 4},
                 at=[face(a, 20, 20, 20)], size="M6", recess=False, washer_head=True)
    undone(s, "two washers", r)
    # from below: the same stack turned over
    r = succeeds(s, "through M6 from below", {"screw_length_mm": 25.0, "new_bodies": 3}, at=[face(b, 20, 20, 0)], size="M6")
    undone(s, "from below", r)
    # two picks in one call: one component each for screw, washer, nut, placed twice
    r = succeeds(s, "two picks", {"bolts": 2, "new_joints": 6}, at=[face(a, 15, 20, 20), face(a, 45, 20, 20)], size="M5")
    undone(s, "two picks", r)


def countersunk(s):
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    # measured from the face: 20 + 1.0 + 4.7 + 1.6 = 27.3 -> 30
    r = succeeds(s, "countersunk M5", {"screw_length_mm": 30.0, "new_bodies": 3, "new_joints": 3}, at=[face(a, 30, 20, 20)], size="M5", head="countersunk")
    top = max(m["bbox"]["max"][2] for m in s.cmd("inspect.measure", {})["bodies"] if m["name"] not in (a, b))
    ok("countersunk M5: head flush or below the face, less than 0.5 mm deep", r and 19.5 < top <= 20.0 + 1e-3, top)
    undone(s, "countersunk M5", r)


def blind(s):
    a, b = box(s, "Deckel", 30, 10), box(s, "Block", 0, 30)
    for mat, factor in (("steel", 1.0), ("alu_wrought", 1.4), ("alu", 2.0)):
        # grip 3.5 under the sunk head, plus the engagement
        need = 3.5 + factor * 6
        want = next(x for x in (8, 10, 12, 16, 20) if x >= need)
        r = succeeds(s, f"blind M6 in {mat}", {"screw_length_mm": float(want), "new_bodies": 1, "new_joints": 1},
                     at=[face(a, 20, 20, 40)], size="M6", connection="blind", material=mat)
        if r:
            e = r["engagement"]
            ref = hole_tables.MATERIAL_ENGAGEMENT_DEPTHS[mat]
            ok(f"blind M6 in {mat}: engagement {e['mm']} of {e['required_mm']} mm, source as mechvane check",
               abs(e["mm"] - (want - 3.5)) < 0.01 and abs(e["required_mm"] - factor * 6) < 0.01 and e["source"] == ref["source"], e)
            # thread two pitches below the tip, drill the overhang e1 more (as hole_tables.blind_hole_depths for this engagement)
            depths = hole_tables.blind_hole_depths("M6", mat, want - 3.5 + 2.0)
            h = r["blind_hole"]
            drilled = holes_of(s, b)
            ok(f"blind M6 in {mat}: drilled as deep as reported, tapped, not through",
               len(drilled) == 1 and abs(drilled[0][3] - depths["drill_depth"]) < 0.01 and not drilled[0][4] and drilled[0][6] == "M6", (drilled, depths))
            ok(f"blind M6 in {mat}: hole depths as in Python", abs(h["thread_depth_mm"] - depths["thread_depth"]) < 0.01
               and abs(h["drill_depth_mm"] - depths["drill_depth"]) < 0.01, (h, depths))
            ok(f"blind M6 in {mat}: only the thread overlaps", *thread_only(s, 6, 5, e["mm"]))
        undone(s, f"blind M6 in {mat}", r)
    refused(s, "blind without a known material", "name the material", at=[face(a, 20, 20, 40)], size="M6", connection="blind")
    refused(s, "blind in PLA", "heat-set insert", at=[face(a, 20, 20, 40)], size="M6", connection="blind", material="PLA")


def circle(s):
    f, g = disc(s, "Flansch", 12, 12, 100, bore=30), disc(s, "Gegenflansch", 0, 12, 100, bore=30)
    rim = next(e for e in s.cmd("model.edges", {"body": f})["edges"] if abs(e["length"] - math.pi * 100) < 0.01 and abs(e["mid"][2] - 24) < 1e-6)
    pick = {"type": "edge", "body": f, "index": rim["index"], "point": rim["mid"]}
    r = succeeds(s, "bolt circle 6 x M8 on Ø 75 around the bore", {"bolts": 6, "new_joints": 18}, at=[pick], size="M8", count=6, circle_diameter=75)
    got = {(x, y) for x, y, rad in bores(s, g) if rad < 10}
    want = {(round(37.5 * math.cos(math.radians(60 * i)), 2), round(37.5 * math.sin(math.radians(60 * i)), 2)) for i in range(6)}
    ok("bolt circle: six holes on the circle in both flanges", len(got) == 6 and all(min(math.dist(p, q) for q in want) < 0.02 for p in got), (got, want))
    undone(s, "bolt circle", r)
    refused(s, "bolt circle off the part", "meets none", at=[pick], size="M8", count=6, circle_diameter=140)
    refused(s, "bolt circle without a diameter", "needed for more than one bolt", at=[pick], size="M8", count=6)


def sketch_point(s):
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    k = s.cmd("sketch.create", {"plane": "XY", "offset": 20})["sketch"]
    s.cmd("sketch.point", {"sketch": k, "point": [12, 28]})
    s.cmd("sketch.finish", {})
    pt = next(p for p in s.cmd("sketch.inspect", {"sketch": k})["points"] if p["id"] != "origin")
    r = succeeds(s, "sketch point", {"bolts": 1, "new_bodies": 3}, at=[{"type": "external_sketch_point", "sketch": k, "id": pt["id"]}], size="M4")
    grid = [s.cmd("sketch.point", {"sketch": k2, "point": [10 + 7 * (i % 10), 110 + 7 * (i // 10)]}) for k2 in [s.cmd("sketch.create", {"plane": "XY", "offset": 20})["sketch"]] for i in range(50)]
    s.cmd("sketch.finish", {})
    big, _ = box(s, "GrossO", 10, 10, size=(90, 60), corner=(0, 100)), box(s, "GrossU", 0, 10, size=(90, 60), corner=(0, 100))
    at = [{"type": "external_sketch_point", "sketch": k2, "id": q["id"]} for k2 in [max(x["id"] for x in s.cmd("document.inspect", {})["sketches"])]
          for q in s.cmd("sketch.inspect", {"sketch": k2})["points"] if q["id"] != "origin"]
    r50 = succeeds(s, "50 sketch points", {"bolts": 50}, at=at, size="M3", recess=False)
    undone(s, "50 sketch points", r50)
    ok("sketch point: the hole sits on it", {p[:2] for p in bores(s, b)} == {(12.0, 28.0)}, bores(s, b))


def tilted(s):
    """A stack turned in space: nothing may assume +z."""
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    for o in s.cmd("component.list", {})["components"][0]["children"]:
        c, d = math.cos(math.radians(30)), math.sin(math.radians(30))
        s.cmd("occurrence.ground", {"occurrence": o["id"], "grounded": False})
        s.cmd("occurrence.move", {"occurrence": o["id"], "to_matrix": [[1, 0, 0, 5], [0, c, -d, 7], [0, d, c, 9]]})
    c, d = math.cos(math.radians(30)), math.sin(math.radians(30))
    p = [20 + 5, 20 * c - 20 * d + 7, 20 * d + 20 * c + 9]
    r = succeeds(s, "tilted stack", {"screw_length_mm": 25.0, "new_bodies": 3, "new_joints": 3}, at=[face(a, *p)], size="M6")
    undone(s, "tilted stack", r)


def three(s):
    a, _, _ = box(s, "A", 16, 8), box(s, "B", 10, 6), box(s, "C", 0, 10)
    # grip 24 - 6.5 = 17.5, washer 1.6, nut 5.2, two pitches 2 -> 26.3 -> 30
    r = succeeds(s, "three parts", {"screw_length_mm": 30.0, "grip_mm": 17.5, "new_bodies": 3}, at=[face(a, 30, 20, 24)], size="M6")
    ok("three parts: three holes", r and len(r["holes"]) == 3 and len(r["stack"]) == 3, r)


def refusals(s):
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    box(s, "Weit", -30, 10)
    single = box(s, "Allein", 0, 10, corner=(100, 0))
    wall = box(s, "Wand", 20, 30, size=(4, 40), corner=(26, 0))
    refused(s, "one part only", "needs two parts", at=[face(single, 120, 20, 10)], size="M6")
    refused(s, "head recess deeper than the lid", "turn `recess` off", at=[face(a, 12, 20, 20)], size="M10")
    refused(s, "head hits a wall", "the screw's head", at=[face(a, 22, 20, 20)], size="M6", recess=False)
    refused(s, "blind thread in a thin plate", "is 10.0 mm thick", at=[face(a, 10, 10, 20)], size="M6", connection="blind", material="alu")
    refused(s, "washer on a counterbore", "turn `recess` off", at=[face(a, 10, 10, 20)], size="M6", washer_head=True)
    refused(s, "covered face", "covers the picked place", at=[face(b, 20, 20, 10)], size="M6")
    refused(s, "point off the body", "not on the surface", at=[face(a, 20, 20, 25)], size="M6")
    refused(s, "unknown size", "M7", at=[face(a, 10, 10, 20)], size="M7")
    refused(s, "no pick", "pick where the bolt goes", at=[], size="M6")
    # a gap below: the far part is not bolted along, the nut fits in between
    r = succeeds(s, "a part beyond a gap stays out", {"new_bodies": 3}, at=[face(a, 10, 20, 20)], size="M5")
    ok("a part beyond a gap stays out: two holes", r and len(r["holes"]) == 2, r)


def channel(s):
    """A channel lies under the lid: only its upper leg is bolted, the lower one stays whole."""
    a, b = box(s, "Deckel", 30, 8), box(s, "U-Profil", 0, 30)
    s.cmd("solid.box", {"length": 80, "width": 30, "height": 18, "corner": [-10, -10, 4], "operation": "cut", "targets": [b], "name": "Innen"})
    # grip 8 + 8 on top, washer 1.0, nut 4.7, two pitches 1.6 -> 23.3 -> 25; it ends 9 mm below the leg, inside the 18 mm channel
    r = succeeds(s, "channel, upper leg", {"screw_length_mm": 25.0, "grip_mm": 16.0, "new_bodies": 3}, at=[face(a, 30, 10, 38)], size="M5", recess=False)
    holes = [f for f in s.cmd("model.faces", {"body": b})["faces"] if f.get("cylinder")]
    ok("channel: the hole goes through the upper leg only", len(holes) == 1 and holes[0]["centroid"][2] > 20, holes)
    undone(s, "channel", r)
    low = box(s, "Flachprofil", 100, 16)
    lid = box(s, "Deckel2", 116, 8)
    s.cmd("solid.box", {"length": 80, "width": 30, "height": 8, "corner": [-10, -10, 104], "operation": "cut", "targets": [low], "name": "Innen2"})
    # legs 100..104 and 112..116; grip 8 + 4, washer, nut and two pitches -> 19.3 -> 20: the tip would end at 104, on the lower leg; M6 needs 25
    refused(s, "channel too low for the screw", "behind the stack", at=[face(lid, 30, 10, 124)], size="M6", recess=False)


def housing(s):
    """The pick lies inside a housing, its lid is part of the same body."""
    g, u = box(s, "Gehaeuse", 0, 60), box(s, "Grundplatte", -10, 10)
    s.cmd("solid.box", {"length": 50, "width": 30, "height": 50, "corner": [5, 5, 5], "operation": "cut", "targets": [g], "name": "Hohlraum"})
    r = succeeds(s, "housing floor", {"screw_length_mm": 25.0, "grip_mm": 15.0, "new_bodies": 3}, at=[face(g, 30, 20, 5)], size="M5", recess=False)
    holes = [f for f in s.cmd("model.faces", {"body": g})["faces"] if f.get("cylinder")]
    ok("housing: the hole is in the floor, not in the lid", len(holes) == 1 and holes[0]["centroid"][2] < 5, holes)
    undone(s, "housing", r)


def angle(s):
    """Two picks on faces square to each other: each fastener seats on its own axis. Grip 10 + engagement 6 is 16 to the point."""
    i = box(s, "Innen", 0, 50, size=(50, 40), corner=(0, 0))
    w = box(s, "Winkel", 0, 60, size=(60, 40), corner=(0, 0))
    s.cmd("solid.box", {"length": 50, "width": 40, "height": 50, "corner": [0, 0, 0], "operation": "cut", "targets": [w], "name": "Innenraum"})
    r = succeeds(s, "angle, two directions", {"bolts": 2, "screw_length_mm": 16.0, "new_joints": 2},
                 at=[face(w, 25, 20, 60), face(w, 60, 20, 25)], size="M6", recess=False, connection="blind", material="steel")
    undone(s, "angle", r)


def rim_across(s):
    """A slot through the centre: its walls hold the rim's centre line too, the bolt circle must still lie in the top face."""
    f, g = disc(s, "Flansch", 12, 12, 100, bore=30), disc(s, "Gegenflansch", 0, 12, 100, bore=30)
    s.cmd("solid.box", {"length": 20, "width": 10, "height": 12, "corner": [-10, 0, 12], "operation": "cut", "targets": [f], "name": "Nut"})
    rim = next(e for e in s.cmd("model.edges", {"body": f})["edges"] if abs(e["length"] - math.pi * 100) < 0.01 and abs(e["mid"][2] - 24) < 1e-6)
    for pt in (rim["mid"], None):
        pick = {"type": "edge", "body": f, "index": rim["index"], **({"point": pt} if pt else {})}
        r = succeeds(s, f"rim with a slot{'' if pt else ', no pick point'}", {"bolts": 4}, at=[pick], size="M6", count=4, circle_diameter=75, start_angle=45)
        undone(s, "rim with a slot", r)


def units(s):
    """SolidCraft reads bare numbers in the unit of the design: a blind hole must not become a through hole in an inch design."""
    for unit in ("in", "cm"):
        s.cmd("document.units", {"units": unit})
        z = 100 if unit == "cm" else 0
        a = s.cmd("solid.box", {"length": "60 mm", "width": "40 mm", "height": "10 mm", "corner": [0, z, 20], "operation": "new_component", "name": f"D{unit}"})["created_bodies"][0]
        b = s.cmd("solid.box", {"length": "60 mm", "width": "40 mm", "height": "20 mm", "corner": [0, z, 0], "operation": "new_component", "name": f"P{unit}"})["created_bodies"][0]
        # grip 3.5 + engagement 6 -> 10, thread 6.5 + 2, drill + 5.1 (DIN 76-1 e1)
        r = succeeds(s, f"blind M6 in a design in {unit}", {"screw_length_mm": 10.0, "new_bodies": 1}, at=[face(a, 20, z + 20, 30)], size="M6", connection="blind", material="steel")
        ok(f"design in {unit}: 13.6 mm deep, recess 11 mm", [h[3:5] for h in holes_of(s, b)] == [(13.6, False)] and holes_of(s, a)[0][5] == 11.0, (holes_of(s, a), holes_of(s, b)))
        undone(s, f"design in {unit}", r)


def sizes(s):
    """Every size: head recess as DIN 974-1 row 1 (hole_tables), length on the standard's row."""
    a, b = box(s, "Deckel", 15, 15, size=(80, 80)), box(s, "Platte", 0, 15, size=(80, 80))
    for size in ("M3", "M4", "M5", "M6", "M8", "M10", "M12"):
        r = succeeds(s, f"through {size}", {"new_bodies": 3}, at=[face(a, 40, 40, 30)], size=size) if size != "M3" else None
        if size == "M3":  # 30 - 3.5 + 0.5 + 2.4 + 1.0 = 30.4 mm, ISO 4762 M3 ends at 30
            refused(s, "through M3 in 30 mm", "ends at 30 mm", at=[face(a, 40, 40, 30)], size=size)
            continue
        want = hole_tables.DIN_974_1[size]["without_washer"]["diameter"]
        ok(f"through {size}: recess Ø {want}", holes_of(s, a)[0][5] == want, holes_of(s, a))
        undone(s, f"through {size}", r)


def many(s):
    """The host's budget: 36 bolts, and a flange with many holes of its own."""
    f, g = disc(s, "Flansch", 12, 12, 400, bore=30), disc(s, "Gegenflansch", 0, 12, 400, bore=30)
    rim = next(e for e in s.cmd("model.edges", {"body": f})["edges"] if abs(e["length"] - math.pi * 400) < 0.01 and abs(e["mid"][2] - 24) < 1e-6)
    pick = {"type": "edge", "body": f, "index": rim["index"], "point": rim["mid"]}
    r = succeeds(s, "36 x M6", {"bolts": 36, "new_joints": 108}, at=[pick], size="M6", count=36, circle_diameter=350)
    # SolidCraft 0.79 and later take two to three and a half times as long to seat many fasteners in one parts.fastener call: this case went
    # from 16 to 33 s here and from 14-25 to 30-51 s on GitHub's Windows runners
    ok(f"36 x M6: the call takes {r['_s'] if r else 0:.1f} s", r and r["_s"] < 100, r and r["_s"])
    undone(s, "36 bolts", r)
    refused(s, "100 picks", "too many", at=[face(f, -100 + 2 * i, 60, 24) for i in range(100)], size="M3")
    s.batch([{"command": "solid.hole", "params": {"position": [150 * math.cos(i / 60 * math.tau), 150 * math.sin(i / 60 * math.tau), 24],
                                                  "direction": [0, 0, -1], "diameter": 4, "targets": [f], "name": f"L{i}"}} for i in range(60)])
    r = succeeds(s, "6 x M6 in a flange with 60 holes", {"bolts": 6}, at=[pick], size="M6", count=6, circle_diameter=350)
    undone(s, "flange with 60 holes", r)


def edges(s):
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    refused(s, "1 mm from the edge", "would leave less than", at=[face(a, 1, 20, 20)], size="M6")
    refused(s, "1 mm from the far edge", "would leave less than", at=[face(a, 59, 20, 20)], size="M6")
    r = succeeds(s, "8 mm from the edge", {"bolts": 1}, at=[face(a, 8, 20, 20)], size="M6")
    ok("8 mm from the edge: warns below 1.5 x hole diameter", r and any("edge distance 8.0 mm" in w for w in r.get("warnings", [])), r and r.get("warnings"))
    undone(s, "8 mm from the edge", r)
    r = succeeds(s, "in the middle", {"bolts": 1}, at=[face(a, 30, 20, 20)], size="M6")
    ok("in the middle: no warning", r and not r.get("warnings"), r and r.get("warnings"))
    undone(s, "in the middle", r)
    s.cmd("solid.hole", {"position": [33.3, 20, 20], "direction": [0, 0, -1], "diameter": 6.6, "targets": [a]})
    refused(s, "3.5 mm beside a hole", "would leave less than", at=[face(a, 36.8, 20, 20)], size="M6")
    refused(s, "two bolts on one spot", "run into each other", at=[face(a, 12, 20, 20), face(a, 12, 20, 20)], size="M6")
    thin = box(s, "Duenn", 10, 7, corner=(100, 0))
    box(s, "Darunter", 0, 10, corner=(100, 0))
    refused(s, "head recess 6.5 mm deep in 7 mm", "only 0.5 mm", at=[face(thin, 130, 20, 17)], size="M6")
    for bad, needle in (({"count": 2.5}, "whole number"), ({"count": "2"}, "must be a number"), ({"circle_diameter": "20 mm"}, "must be a number"),
                        ({"connection": "blind", "material": "steel", "grade": "12.9"}, "up to 8.8")):
        refused(s, f"input {bad}", needle, at=[face(a, 12, 20, 20)], size="M4", **bad)


def round_faces(s):
    a = box(s, "Klotz", 0, 10, size=(60, 40), corner=(-30, -20))
    c = s.cmd("solid.cylinder", {"diameter": 40, "height": 60, "base": [-30, 0, 20], "axis": "X", "operation": "new_component", "name": "Rohr"})["created_bodies"][0]
    s.cmd("solid.box", {"length": 80, "width": 80, "height": 10, "corner": [-40, -40, 0], "operation": "cut", "targets": [c], "name": "Abflachung"})
    refused(s, "head on a round face", "not flat", at=[face(c, 0, 0, 40)], size="M6", recess=False)
    refused(s, "washer on a round face", "not flat", at=[face(a, 0, 0, 0)], size="M6")


def copies(s):
    """A part placed twice shares its body: the hole shows in both, and the result says so."""
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10, size=(200, 40))
    kid = next(o for o in s.cmd("component.list", {})["components"][0]["children"] if o["name"].startswith("Deckel"))
    new = s.cmd("occurrence.copy", {"occurrence": kid["id"]})
    oid = new.get("occurrence", new.get("id"))
    s.cmd("occurrence.move", {"occurrence": oid, "to_matrix": [[1, 0, 0, 100], [0, 1, 0, 0], [0, 0, 1, 0]]})
    names = [m["name"] for m in s.cmd("inspect.measure", {})["bodies"]]
    second = next(n for n in names if n not in (a, b))
    r = succeeds(s, "second copy of the lid", {"bolts": 1}, at=[face(second, 120, 20, 20)], size="M6")
    ok("second copy: the result names the other copy", r and any("placed 2 times" in w for w in r.get("warnings", [])), r and r.get("warnings"))
    undone(s, "second copy", r)


def beside_a_wall(s):
    """The lid lies in a housing, the bolt 4 mm from its wall: the head (Ø 10) would stand in the wall of the lower part."""
    low = box(s, "Gehaeuse", 0, 60, size=(100, 60))
    s.cmd("solid.box", {"length": 80, "width": 40, "height": 40, "corner": [10, 10, 20], "operation": "cut", "targets": [low], "name": "Tasche"})
    lid = box(s, "Einlage", 20, 10, size=(80, 40), corner=(10, 10))
    for label, extra in (("through", {"recess": False}), ("sunk", {}), ("countersunk", {"head": "countersunk"}),
                         ("blind", {"recess": False, "connection": "blind", "material": "steel"}), ("blind sunk", {"connection": "blind", "material": "steel"})):
        refused(s, f"head in the wall of the lower part, {label}", "the screw's head", at=[face(lid, 14, 30, 30)], size="M6", **extra)
    # a roof 4 mm above the lid (the head is 6 mm high), then rims 0.5 and 0.9 mm above it, 4 mm from the axis
    for n, h in enumerate((0.5, 0.9), 1):
        y = 100 * n
        base = box(s, f"Unten{n}", 0, 20, size=(60, 40), corner=(0, y))
        s.cmd("solid.box", {"length": 10, "width": 40, "height": 10 + h, "corner": [0, y, 20], "operation": "join", "targets": [base], "name": f"Rand{n}"})
        part = box(s, f"Einlage{n}", 20, 10, size=(50, 40), corner=(10, y))
        for kind, extra in (("through", {}), ("blind", {"connection": "blind", "material": "steel"})):
            refused(s, f"rim {h} mm beside the head, {kind}", "the screw's head", at=[face(part, 14, y + 20, 30)], size="M6", recess=False, **extra)
    base = box(s, "C-Teil", 0, 40, size=(60, 40), corner=(0, 500))
    s.cmd("solid.box", {"length": 50, "width": 60, "height": 14, "corner": [10, 490, 20], "operation": "cut", "targets": [base], "name": "Schlitz C"})
    slab = box(s, "Einlage C", 20, 10, size=(50, 40), corner=(10, 500))
    for kind, extra in (("through", {}), ("blind", {"connection": "blind", "material": "steel"})):
        refused(s, f"roof 4 mm above the lid, {kind}", "the screw's head", at=[face(slab, 40, 520, 30)], size="M6", recess=False, **extra)
    r = succeeds(s, "8 mm from the wall", {"bolts": 1}, at=[face(lid, 18, 30, 30)], size="M6", recess=False)
    undone(s, "8 mm from the wall", r)


def crossing(s):
    # 24.6 mm for the blind hole in aluminium: the block is 26
    block = box(s, "Block", 0, 26, size=(26, 40))
    angle_ = box(s, "Winkel", 0, 36, size=(36, 40))
    s.cmd("solid.box", {"length": 26, "width": 40, "height": 26, "corner": [0, 0, 0], "operation": "cut", "targets": [angle_], "name": "Innenraum"})
    refused(s, "two bolts that cross in the block", "cross inside", at=[face(angle_, 13, 20, 36), face(angle_, 36, 20, 13)], size="M6",
            recess=False, connection="blind", material="alu")
    r = succeeds(s, "the same bolts 14 mm apart", {"bolts": 2}, at=[face(angle_, 13, 13, 36), face(angle_, 36, 27, 13)], size="M6",
                 recess=False, connection="blind", material="steel")
    undone(s, "the same bolts 14 mm apart", r)


def names(s):
    """A bracket in a body's name is no copy."""
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    for old, new in ((a, "Teil (1)"), (b, "Teil (2)")):
        s.cmd("body.rename", {"body": old, "name": new})
    r = succeeds(s, "bodies named Teil (1) and Teil (2)", {"bolts": 1, "new_bodies": 3}, at=[face("Teil (1)", 20, 20, 20)], size="M6")
    ok("bracket names: no word of copies", r and not r.get("warnings"), r and r.get("warnings"))
    undone(s, "bracket names", r)


def rounded(s):
    """A rounded edge under the washer hangs over (warning), a round face does not hold it at all (round_faces)."""
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10)
    s.cmd("solid.fillet", {"edges": [[0, 20, 20]], "radius": 3})
    s.cmd("solid.fillet", {"edges": [[0, 20, 0]], "radius": 3})
    r = succeeds(s, "washer over a rounding", {"bolts": 1}, at=[face(a, 8, 20, 20)], size="M6", recess=False, washer_head=True)
    ok("washer over a rounding: warns", r and any("not supported all around" in w for w in r.get("warnings", [])), r and r.get("warnings"))
    undone(s, "washer over a rounding", r)


def cross_hole(s):
    """A hole across counts only where the bolt's hole passes it."""
    for z, y0, label in ((34, 0, "beside the thread"), (10, 100, "far below the blind hole")):
        blk = box(s, f"Block{y0}", 0, 40, corner=(0, y0))
        lid = box(s, f"Deckel{y0}", 40, 10, corner=(0, y0))
        s.cmd("solid.hole", {"position": [0, y0 + 25.6, z], "direction": [1, 0, 0], "diameter": 6, "targets": [blk]})
        args = dict(at=[face(lid, 30, y0 + 20, 50)], size="M6", recess=False, connection="blind", material="steel")
        if y0 == 0:  # 5.6 mm between the axes, 3 mm radius across: 2.6 mm from the axis to the wall, the bore needs 3.3
            refused(s, f"cross hole {label}", "would leave less than", **args)
        else:
            undone(s, f"cross hole {label}", succeeds(s, f"cross hole {label}", {"bolts": 1}, **args))


def twice(s):
    """The lid belongs to a subassembly that is placed twice: SolidCraft puts the screw in there, so it shows in the other copy too."""
    a, b = box(s, "Deckel", 10, 10), box(s, "Platte", 0, 10, size=(200, 40))
    kid = next(o for o in s.cmd("component.list", {})["components"][0]["children"] if o["name"].startswith("Deckel"))
    sub = s.cmd("component.create", {"name": "Bgr"})
    s.cmd("component.activate", {"component": 0})
    s.cmd("occurrence.reparent", {"occurrence": kid["id"], "parent": sub["component"]})
    group = next(o for o in s.cmd("component.list", {})["components"][0]["children"] if o["name"].startswith("Bgr"))
    s.cmd("occurrence.copy", {"occurrence": group["id"], "translate": [100, 0, 0]})
    lids = [m["name"] for m in s.cmd("inspect.measure", {})["bodies"] if m["bbox"]["min"][2] == 10]
    first = next(m["name"] for m in s.cmd("inspect.measure", {})["bodies"] if m["name"] in lids and m["bbox"]["min"][0] == 0)
    before = state(s)
    try:
        run(s, at=[face(first, 20, 20, 20)], size="M6")
        clash = [c for c in s.cmd("inspect.interference", {})["interferences"] if not c["intent"].startswith("intended") and c["volume_mm3"] > 0.01]
        ok("subassembly placed twice: built without a clash in either copy", not clash, clash)
    except SolidCraftError as e:
        ok("subassembly placed twice: refused, nothing left behind", "overlap" in str(e) and state(s) == before, str(e)[:300])


CASES = {f.__name__: f for f in (through, countersunk, blind, circle, sketch_point, tilted, three, refusals, channel, housing, angle, rim_across, units, sizes, many, edges, round_faces, copies, beside_a_wall, crossing, names, rounded,
                                   cross_hole, twice)}


def main(argv):
    for name in argv or CASES:
        s = Session(allow_paths=[PACKAGE])
        try:
            CASES[name](s)
        except Exception as e:  # a broken case must not hide the others
            ok(f"{name}: ran to its end", False, repr(e)[:600])
        finally:
            s.close()
    print(f"\n{failures} failure(s)")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
