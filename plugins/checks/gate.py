"""Gate U2/U3 (#220, #221): the plugin's findings for every ported rule against design_rules.check, for hole_edge_distance also
the reference baselines.
Builds each reference part (tests/reference/*.build.json) in a headless session, runs the plugin on it and
compares its findings
- with the baselines tests/reference/design_rules/<part>.<profile>.json: face, status, value, threshold, point
  and catalog entry, for both profiles (both use the factor 1.5);
- with design_rules.check in the same session: the whole finding (message, location, source with quote);
  the counter-tests in plugins/checks/tests/ have no baseline and are compared with it only.
Prints the plugin's run time per part.
Run with the SolidCraft target version (env SOLIDCRAFT_CLI):
    SOLIDCRAFT_CLI=<path to solidcraft-cli 0.50.0> python3 plugins/checks/gate.py [part ...]
"""
import json
import math
import time
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from mechvane import design_rules  # noqa: E402
from mechvane.solidcraft import Session  # noqa: E402

PARTS = ("flansch", "gehaeuse", "rippenplatte", "fehlerplatte")
# counter-tests without a baseline, only compared with design_rules.check (plugins/checks/tests/)
EXTRA = ("skizzenloch", "scheibe", "lochregeln", "lochregeln2", "flaechenregeln", "wandstaerke", "wandstaerke2", "gewinde", "blech", "dom",
         "ecken", "zapfen", "schale", "gabel", "kerbe", "rundungen", "unauffaellig", "flaechenkoerper", "wandschraeg", "eckenkerbe",
         "domrippen", "naht", "rundstab", "locherkennung", "schraegseite", "rundecke", "nichtgemessen", "wellenende", "randfaelle", "senkung",
         "gegenloch", "halbstab", "nabennut", "nutsteg", "nutrand", "seitenende", "nabenecke", "gewinderest", "senkbohrung", "eckenrest",
         "innenecke", "rundnut", "kleinloch", "keil", "senknut", "querstab", "dachkante", "kurzgrat")
PROFILES = ("fdm_0.4", "cnc_alu")
# extra runs with an explicit build_direction: (part, profile, build_direction)
DIRECTIONS = (("lochregeln", "fdm_0.4", "+X"), ("lochregeln", "cnc_alu", "+X"), ("flaechenregeln", "cnc_alu", "+X"))
# the rules the plugin has ported so far (all ten of design_rules.check); each is compared finding by finding with design_rules.check
RULES = ("min_wall_thickness", "hole_edge_distance", "horizontal_hole", "hole_depth_ratio", "countersink_clearance", "printability",
         "pocket_corner_radius", "undercut", "thread_depth", "heat_set_insert")
# findings a counter-test must give, so that an empty list on both sides cannot pass: (part, profile, rule) -> count
MUST = {# locherkennung (#476): the shafts' outsides are no holes, three bare countersinks are, a circle segment has no wall at its missing side; a
        # thread, a dowel hole and an insert above a narrower bore and slot ends beside a step of the outline are measured
        **{("locherkennung", p, r): n for p in PROFILES for r, n in (("hole_edge_distance", 30), ("min_wall_thickness", 34), ("thread_depth", 13),
                                                                     ("countersink_clearance", 3))},
        # wandschraeg (#407): both crossing bores, the bore and the slot end beside each other, the bore under the leaning wall
        # (one finding since #477: 0.3 mm at the hole's end; before, "ok" 1.28 mm across to the face and "fail" 0.80 mm at three quarters)
        ("wandschraeg", "fdm_0.4", "thread_depth"): 1, ("wandschraeg", "cnc_alu", "thread_depth"): 1,
        ("wandschraeg", "fdm_0.4", "min_wall_thickness"): 11, ("wandschraeg", "cnc_alu", "min_wall_thickness"): 11,
        # eckenkerbe (#407): the corner beside a hole in a rounded plate corner, and the one below the boss a hole goes through
        ("eckenkerbe", "fdm_0.4", "hole_edge_distance"): 2, ("eckenkerbe", "cnc_alu", "hole_edge_distance"): 2,
        # naht (#443): four holes in a boss or lug with a blended rib or arm (ok), two beside a rounded
        # notch and two in a lug whose foot plate ends in the fillet or chamfer (fail)
        ("naht", "fdm_0.4", "hole_edge_distance"): 8, ("naht", "cnc_alu", "hole_edge_distance"): 8,
        # rundstab (#452): a bar through a forked eye and as an eye's arm, a plate's full round, beside a bar's middle, a blind hole in a
        # bar and one between rounded edges, a tube bored through one wall and through both; the eye with the slimmer bar has none
        ("rundstab", "fdm_0.4", "hole_edge_distance"): 8, ("rundstab", "cnc_alu", "hole_edge_distance"): 8,
        # schraegseite (#477): leaning sides, turned plates; rundecke: four D bores with two sharp corners each, the other three bodies have none
        ("schraegseite", "fdm_0.4", "hole_edge_distance"): 12, ("schraegseite", "cnc_alu", "hole_edge_distance"): 12,
        ("randfaelle", "fdm_0.4", "hole_edge_distance"): 11, ("randfaelle", "cnc_alu", "hole_edge_distance"): 11,
        ("wellenende", "fdm_0.4", "hole_edge_distance"): 3, ("wellenende", "cnc_alu", "hole_edge_distance"): 3,
        # senkung (#488): holes of which only the countersink is left, one ring without an edge; a pair with a wall between them
        **{("senkung", p, r): n for p in PROFILES for r, n in (("hole_edge_distance", 17), ("countersink_clearance", 17))},
        # gegenloch (#496): blind holes from both sides and four spokes count one by one, each with its thread
        **{("gegenloch", p, r): n for p in PROFILES for r, n in (("hole_edge_distance", 14), ("min_wall_thickness", 16), ("thread_depth", 8))},
        # halbstab (#501): every hole in a flat cut from a bar has a side (fdm_0.4: and the 1 mm floor under the shallow one)
        **{("halbstab", p, "hole_edge_distance"): 18 for p in PROFILES}, ("halbstab", "fdm_0.4", "min_wall_thickness"): 19, ("halbstab", "cnc_alu", "min_wall_thickness"): 18,
        # nabennut (#525): straight and 1:100 tapered hub keyway walls to the hub OD (2 fail + 2 bore ok)
        **{("nabennut", p, "min_wall_thickness"): 4 for p in PROFILES},
        # nutsteg (#525): flat floors intersecting the outer cylinder (0.50 mm shaft web, 0.30 mm blind hub web + bore ok; chamfered flat silent)
        **{("nutsteg", p, "min_wall_thickness"): 3 for p in PROFILES},
        # nutrand (#525): two round floors, slanted end and tilted floor fail (5 bores ok), the chamfered pocket is silent; the floor that runs out, 1.10 mm in
        # the middle, is a note in cnc_alu (1.0 mm, compared in verdict_runs) and fails in fdm_0.4 (1.2 mm)
        ("nutrand", "fdm_0.4", "min_wall_thickness"): 10, ("nutrand", "cnc_alu", "min_wall_thickness"): 9,
        # seitenende (#526): inner corners nearer than r, narrow chamfered rib, sharp lug arm, stepped-plate breakthrough, cone through a step, cone at a corner
        **{("seitenende", p, r): 7 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        # nabenecke (#526): an undercut notch, a radial tooth face, a skewed window, a keyed hub, a corner on a buried round, an arm on a rounded foot
        **{("nabenecke", p, r): 6 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        # gewinderest (#509): fourteen threads, eleven of them cut after tapping, two so far that the bore is open at its side, and the wider bore over one of them, a guess by its size
        **{("gewinderest", p, "thread_depth"): 15 for p in PROFILES},
        # senkbohrung (#510, #514): one wall per hole (ten), two at the hole beside the axis of a shaft, and the one between the two countersinks
        **{("senkbohrung", p, "min_wall_thickness"): 12 for p in PROFILES},
        # eckenrest (#551, #549): two notches, three arms, two cuts through a chamfer and a narrow notch; the floor that runs out fails in fdm_0.4 and is a note in cnc_alu
        **{("eckenrest", p, "hole_edge_distance"): 8 for p in PROFILES}, ("eckenrest", "fdm_0.4", "min_wall_thickness"): 9,
        ("eckenrest", "cnc_alu", "min_wall_thickness"): 8,
        # innenecke (mechvane/mechvane#1): ribs lower than and as high as their wall and on a drum (two each), a notch (one); three outlines have none.
        # rundnut (#2): two round grooves in a side (two faces each) and three flat ceilings; a lying shaft, a rounded bottom edge, a trough and
        # a cross hole have none. kleinloch (#3): below 1.0 mm milled, below 2.0 mm printed
        ("innenecke", "cnc_alu", "pocket_corner_radius"): 7, ("innenecke", "fdm_0.4", "pocket_corner_radius"): 0,
        ("rundnut", "cnc_alu", "undercut"): 7, ("rundnut", "fdm_0.4", "undercut"): 0,
        ("kleinloch", "cnc_alu", "printability"): 1, ("kleinloch", "fdm_0.4", "printability"): 3,
        # keil (mechvane/mechvane#7): nine holes through the slope of a wedge fail at its sharp edge, one far from it and a blind one above it are ok
        **{("keil", p, r): 11 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        # dachkante (#563, #566): holes through both faces of an edge, leaning ones through a wedge, bores that leave the floor beside an edge, one that ends
        # behind a ridge and a step at one: eighteen fail at that edge, three far from it and the narrow part of the step are ok
        **{("dachkante", p, r): 22 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        # kurzgrat (mechvane/mechvane#11): less is left before the ridge than up to the end faces, though all of its edge is further away than those
        **{("kurzgrat", p, r): 1 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        # senknut (mechvane/mechvane#7): one wall per hole and slot end (24), five countersinks too near to a slot's end
        **{("senknut", p, "min_wall_thickness"): 29 for p in PROFILES},
        # querstab (mechvane/mechvane#7): one wall per bore across a cut bar, five of them thin at the flat
        **{("querstab", p, r): 7 for p in PROFILES for r in ("hole_edge_distance", "min_wall_thickness")},
        ("rundecke", "cnc_alu", "pocket_corner_radius"): 8, ("rundecke", "fdm_0.4", "pocket_corner_radius"): 0,
        # flaechenkoerper (#419): the open surface body is one warning, the flat one also fails with its thickness 0, the box none
        ("flaechenkoerper", "fdm_0.4", "min_wall_thickness"): 3, ("flaechenkoerper", "cnc_alu", "min_wall_thickness"): 3,
        # rundungen (#397): the lying cylinder and the bottom rounding (warnings) and the flat ceilings of two forks; four 1 mm pocket corners
        # drawn in the sketch; the three M6 holes of the forks hold in one lug at a time
        ("rundungen", "fdm_0.4", "printability"): 4, ("rundungen", "cnc_alu", "pocket_corner_radius"): 4, ("rundungen", "fdm_0.4", "thread_depth"): 3,
        ("lochregeln", "fdm_0.4", "horizontal_hole"): 1, ("lochregeln", "cnc_alu", "hole_depth_ratio"): 1,
        ("lochregeln", "fdm_0.4", "hole_depth_ratio"): 0, ("lochregeln", "cnc_alu", "horizontal_hole"): 0,
        # wandstaerke: five walls to the edge (two holes, the counterbored hole with bore and recess, the dome bore), the wall
        # between the two close holes, the shim's thickness and two thin floors between flat faces (cnc_alu has two findings less)
        ("wandstaerke", "fdm_0.4", "min_wall_thickness"): 9, ("wandstaerke", "cnc_alu", "min_wall_thickness"): 7,
        # schale (#397): four walls and the floor of the shell, the rib
        ("schale", "fdm_0.4", "min_wall_thickness"): 6, ("schale", "cnc_alu", "min_wall_thickness"): 6,
        # zapfen: the ring cut is one hole, not two; the three tubes (plain, flanged, tilted) have a wall and no edge distance
        ("zapfen", "fdm_0.4", "min_wall_thickness"): 5, ("zapfen", "cnc_alu", "hole_edge_distance"): 2,
        # gabel: the hole behind the grooved corner fails to the groove, the forked eye is as good as an unforked one (#443)
        ("gabel", "fdm_0.4", "hole_edge_distance"): 2, ("gabel", "cnc_alu", "hole_edge_distance"): 2,
        # printability: the flange underside, the countersink's downward face and the 1.5 mm hole; pocket_corner_radius: four
        # sharp pocket corners and four 0.8 mm corner blends; undercut: the flange underside and the countersink's face
        ("flaechenregeln", "fdm_0.4", "printability"): 3, ("flaechenregeln", "cnc_alu", "pocket_corner_radius"): 8,
        ("flaechenregeln", "cnc_alu", "undercut"): 2, ("flaechenregeln", "fdm_0.4", "undercut"): 0,
        ("flaechenregeln", "cnc_alu", "printability"): 0, ("flaechenregeln", "fdm_0.4", "pocket_corner_radius"): 0,
        # the countersink in the pocket floor sits next to a wall, but it no longer notches it (SolidCraft 0.40 on): the rule stays silent
        ("flaechenregeln", "fdm_0.4", "countersink_clearance"): 0, ("flaechenregeln", "cnc_alu", "countersink_clearance"): 0,
        # lochregeln2: the deep Ø3 × 35 mm counterbore is skipped by the :cbore: exception; the plain Ø3 × 35 mm hole and the Ø2.5 hole with depth "30 mm" warn in cnc_alu
        ("lochregeln2", "cnc_alu", "hole_depth_ratio"): 2, ("lochregeln2", "fdm_0.4", "hole_depth_ratio"): 0,
        # wandstaerke2: 4 ok edge-wall findings; the non-overlapping opposite blind holes are skipped, the overlapping opposite pair warns once
        ("wandstaerke2", "fdm_0.4", "min_wall_thickness"): 5, ("wandstaerke2", "cnc_alu", "min_wall_thickness"): 5,
        # gewinde: thread_depth has seven findings (TapShort fails, the smooth Ø5 hole by tap drill warns; two ok: TapDeep and the bore of the
        # counterbored hole; three warnings: BlindOdd and the insert holes F7 and F8 as blind holes); heat_set_insert (fdm only) fails three times: pilot
        # hole too small, two blind holes too shallow; cnc_alu has no insert check
        ("gewinde", "fdm_0.4", "thread_depth"): 7, ("gewinde", "cnc_alu", "thread_depth"): 7,
        ("gewinde", "fdm_0.4", "heat_set_insert"): 3, ("gewinde", "cnc_alu", "heat_set_insert"): 0,
        # blech: the bend gives nothing, the two profile holes go through (no blind-hole warning, no M5 tap drill)
        ("blech", "fdm_0.4", "thread_depth"): 0, ("blech", "cnc_alu", "thread_depth"): 0,
        # dom: the hole of a boss set on a plate is blind though its floor is the plate's: too short for M5 and for the insert
        ("dom", "fdm_0.4", "thread_depth"): 1, ("dom", "fdm_0.4", "heat_set_insert"): 1, ("dom", "cnc_alu", "heat_set_insert"): 0,
        # build_direction +X: on lochregeln the vertical Ø8 hole becomes horizontal and the side hole's base overhangs; on flaechenregeln pocket corners
        # (four of the pocket, two of the other, two under the flange) and undercuts (three flat, two rounds of a pocket's ceiling) change
        ("lochregeln", "fdm_0.4", "horizontal_hole", "+X"): 1, ("lochregeln", "fdm_0.4", "printability", "+X"): 1,
        ("lochregeln", "fdm_0.4", "hole_depth_ratio", "+X"): 0, ("lochregeln", "cnc_alu", "horizontal_hole", "+X"): 0,
        ("lochregeln", "cnc_alu", "hole_depth_ratio", "+X"): 1,
        ("flaechenregeln", "cnc_alu", "pocket_corner_radius", "+X"): 8, ("flaechenregeln", "cnc_alu", "undercut", "+X"): 5}
TOL = 0.01
# Bodies with a note of a rule under `not_checked` (mechvane/mechvane#2); words in the message and in the source's address of each finding (#3)
NOTES = {("rundnut", "cnc_alu", "undercut"): {"Raised", "NarrowMouth", "Cone", "Arch", "FreeForm"}, ("rundnut", "fdm_0.4", "undercut"): set()}
TEXTS = {("kleinloch", "cnc_alu", "printability"): ("Hubs CNC guide", "cnc-machining"), ("kleinloch", "fdm_0.4", "printability"): ("FDM minimum", "3d")}


def close(a, b):
    return len(a) == len(b) and all(abs(x - y) <= TOL for x, y in zip(a, b))


def key(f):
    return (f["face"], f["status"], f.get("message", ""))


def where(f):
    """A finding's face, its edge (pocket_corner_radius reports sharp edges) or its body (the smallest dimension)."""
    loc = f["location"]
    return loc.get("face") or loc.get("edge") or loc.get("body") or ""


def expected(part, profile, rule="hole_edge_distance"):
    if part in EXTRA:
        return None
    d = json.loads((ROOT / "tests/reference/design_rules" / f"{part}.{profile}.json").read_text(encoding="utf-8"))
    return sorted((f for f in d["findings"] if f["rule"] == rule), key=key)


def run_plugin(session, folder, profile, entry="all-rules", build_direction=None, material=None):
    """The plugin's result for one profile: {rule: {"status", "findings"}}, findings sorted, plus the run time in ms."""
    insp = session.cmd("plugin.inspect", {"path": folder})
    params = {"profile": profile}
    if build_direction is not None:
        params["build_direction"] = build_direction
    if material is not None:
        params["material"] = material
    t0 = time.perf_counter()
    out = session.cmd("plugin.run", {"path": folder, "approval": insp["approval"], "entry": entry,
                                     "params": params})
    ms = (time.perf_counter() - t0) * 1000
    res = out.get("result", out)
    if isinstance(res, str):
        res = json.loads(res)
    run_plugin.last_raw = res
    return {r: {"status": v["status"], "findings": sorted((dict(f, face=where(f)) for f in v["findings"]), key=key)}
            for r, v in res.items() if r in RULES}, ms  # keys beside the rules (debug, verdict, summary ...) are ignored


def same_as_baseline(exp, got):
    return len(exp) == len(got) and all(
        a["face"] == b["face"] and a["status"] == b["status"] and abs(a["value"] - b["value"]) <= TOL
        and abs(a["threshold"] - b["threshold"]) <= TOL
        # the pick point model.faces reports differs between platforms; the baselines are from Linux
        and (not sys.platform.startswith("linux") or close(a["point"], b["location"]["point"]))
        and a.get("source") == (b.get("source") or {}).get("entry")
        for a, b in zip(exp, got))


def same_as_check(ref, got):
    """Whole findings equal, numbers to TOL (Python and Rust may differ in the last float digits)."""
    if len(ref) != len(got):
        return False
    for a, b in zip(ref, got):
        b = {k: v for k, v in b.items() if k != "face"}
        # the same keys, and a face stays a face and an edge an edge (pocket_corner_radius reports edges)
        if set(a) != set(b) or set(a["location"]) != set(b["location"]) or where(a) != where(b):
            return False
        if not close(a["location"].get("point") or [], b["location"].get("point") or []):
            return False
        if any(a[k] != b[k] for k in ("rule", "status", "message", "source")):
            return False
        # undercut, overhang and countersink findings carry no value or threshold
        if any((a[k] is None) != (b[k] is None) or a[k] is not None and abs(a[k] - b[k]) > TOL for k in ("value", "threshold") if k in a):
            return False
    return True


def python_rules(session, profile, build_direction=None, material=None):
    """design_rules.check in the same session, as {rule: {"status", "findings"}} with the same shape as the plugin's."""
    res = design_rules.check(session, profile, build_direction=build_direction, material=material, verbose=True)["rules"]
    out = {}
    for rule in RULES:
        r = res[rule]
        src = r.get("source")
        items = []
        for c in r["findings"]:
            item = dict(c, rule=rule, face=where(c))
            if src is not None and "source" not in item:
                item["source"] = src
            items.append(item)
        out[rule] = {"status": r["status"], "findings": sorted(items, key=key)}
    return out


def verdict_runs(s, folder, profile, direction, raw):
    """The overall result beside the rules (#221): verdict, status, profile, summary and each rule's `ok_count` equal design_rules.check."""
    msgs = []
    ref = design_rules.check(s, profile, build_direction=direction, verbose=True)
    notes = [[(n["rule"], n["message"], where(n)) for n in x.get("not_checked", [])] for x in (raw, ref)]
    if notes[0] != notes[1]:
        msgs.append(f"not_checked: plugin {notes[0]} / check {notes[1]}")
    for k in ("verdict", "status", "profile", "summary"):
        if raw.get(k) != ref[k]:
            msgs.append(f"{k}: plugin {raw.get(k)!r} / check {ref[k]!r}")
    for rule in RULES:
        if raw[rule].get("ok_count") != ref["rules"][rule]["ok_count"]:
            msgs.append(f"{rule}: ok_count plugin {raw[rule].get('ok_count')} / check {ref['rules'][rule]['ok_count']}")
    return msgs


def saved_profile_runs(s, folder, label):
    """A profile saved in the part file (`save_rules`, key dev.mechvane) applies without the parameter, as in design_rules.check;
    the parameter wins over it. Run on a part whose findings differ between the profiles (flaechenregeln): the whole result of all-rules
    equals design_rules.check with that profile, and a single entry whose own default differs (undercut: cnc_alu) follows the saved one.
    The metadata is emptied afterwards."""
    msgs = []
    insp = s.cmd("plugin.inspect", {"path": str(folder)})

    def run(params, entry="all-rules"):
        out = s.cmd("plugin.run", {"path": str(folder), "approval": insp["approval"], "entry": entry, "params": params})
        res = out.get("result", out)
        return json.loads(res) if isinstance(res, str) else res

    def same(case, res, profile):
        # a bare session has no saved rules (design_rules.saved_rules), so the reference is the check with the profile given
        ref = python_rules(s, profile)
        for rule in RULES:
            got = {"status": res[rule]["status"], "findings": sorted((dict(f, face=where(f)) for f in res[rule]["findings"]), key=key)}
            live = [{k: v for k, v in c.items() if k != "face"} for c in ref[rule]["findings"]]
            if got["status"] != ref[rule]["status"] or not same_as_check(live, got["findings"]):
                msgs.append(f"{label} saved profile, {case}: {rule} differs from design_rules.check({profile})")
        return ref

    try:
        for saved, other in (("cnc_alu", "fdm_0.4"), ("fdm_0.4", "cnc_alu")):
            s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {"rules": {"profile": saved}}})
            res = run({})
            same(f"saved {saved}", res, saved)
            ref_summary = design_rules.check(s, saved, verbose=True)["summary"]
            if res["profile"] != saved or res["summary"] != ref_summary:
                msgs.append(f"{label} saved profile {saved}: plugin {res.get('profile')} {res.get('summary')!r} / check {ref_summary!r}")
            same(f"parameter {other} over saved {saved}", run({"profile": other}), other)
            # the single entry follows the saved profile, though its own default is cnc_alu
            one = run({}, "undercut")["undercut"]
            ref_u = python_rules(s, saved)["undercut"]
            live = [{k: v for k, v in c.items() if k != "face"} for c in ref_u["findings"]]
            got_f = sorted((dict(f, face=where(f)) for f in one["findings"]), key=key)
            if one["status"] != ref_u["status"] or not same_as_check(live, got_f):
                msgs.append(f"{label} saved profile {saved}: entry undercut differs from design_rules.check({saved})")
        # a saved profile the plugin does not know is refused, not replaced by the default
        s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {"rules": {"profile": "nope"}}})
        try:
            run({})
            msgs.append(f"{label} saved profile: an unknown saved profile was not refused")
        except Exception as e:  # noqa: BLE001
            if "unknown profile" not in str(e):
                msgs.append(f"{label} saved profile: unexpected refusal {e}")
    finally:
        s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {}})
    return msgs


def material_runs(s, folder, profile, label):
    """thread_depth under a material (#372): the argument, the material saved in the part file (`document.metadata` as
    save_rules writes it), the one assigned to the bodies; each against design_rules.check, and the factor must really change
    the result (the message names the material). The metadata (emptied) and the body material (Default) are put back afterwards. The saved
    material is compared on the plugin side only: Python gets it as an argument, a bare session has no saved rules."""
    msgs = []

    def compare(case, plugin_material, check_material, want_in):
        got, _ = run_plugin(s, str(folder), profile, "thread-depth", material=plugin_material)
        ref = python_rules(s, profile, material=check_material)
        live = [{k: v for k, v in c.items() if k != "face"} for c in ref["thread_depth"]["findings"]]
        if got["thread_depth"]["status"] != ref["thread_depth"]["status"] or not same_as_check(live, got["thread_depth"]["findings"]):
            msgs.append(f"{label} {case}: thread_depth differs from design_rules.check")
        if want_in and not any(want_in in f["message"] for f in got["thread_depth"]["findings"]):
            msgs.append(f"{label} {case}: no finding names `{want_in.strip()}`")
        return got

    base = compare("no material", None, None, "")
    for m in ("alu", "brass", "steel", "ALU wrought"):
        got = compare(f"argument {m}", m, m, " in " + m.lower().replace(" ", "_"))
    if got["thread_depth"] == base["thread_depth"]:
        msgs.append(f"{label}: the material changed nothing")
    # a material without a value leaves the threads unchecked and says so (#391)
    compare("argument pla", "pla", "pla", "not checked: no engagement value for material 'pla'; use a heat-set insert")
    compare("argument Copper", "Copper", "Copper", "not checked: no engagement value for material 'Copper'")
    # saved in the part file: the same key as `design_rules.save_rules` (dev.mechvane, rules.material)
    s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {"rules": {"material": "alu"}}})
    compare("saved alu", None, "alu", " in alu")
    # the argument wins over the saved material
    compare("argument over saved", "brass", "brass", " in brass")
    s.cmd("document.metadata.set", {"key": "io.github.nilsgollub.inventa", "value": {"rules": {"material": "brass"}}})
    s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {}})
    compare("saved under the legacy key", None, "brass", " in brass")
    s.cmd("document.metadata.set", {"key": "io.github.nilsgollub.inventa", "value": {}})
    s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {"rules": {"material": "Copper"}}})
    compare("saved Copper", None, "Copper", "not checked: no engagement value")
    s.cmd("document.metadata.set", {"key": "dev.mechvane", "value": {}})
    # assigned to the bodies: Python reads it from the session, the plugin from inspect.measure
    names = [b["name"] for b in s.cmd("inspect.measure", {}).get("bodies", [])]
    s.cmd("material.assign", {"bodies": names, "material": "Steel"})
    compare("body Steel", None, None, " in steel")
    s.cmd("material.assign", {"bodies": names, "material": "Default"})
    compare("body Default again", None, None, "")
    return msgs


def material_limit_runs(s, folder, label):
    """Edge distance and wall thickness under a material (#47), every rule against design_rules.check, and the single entries against
    all-rules: steel changes the edge distance of smooth through holes but not that
    of slot ends, blind and threaded holes, plastic the walls, brass has no value and changes neither."""
    msgs, seen = [], {}
    for m in (None, "brass", "steel", "plastic", "ABS", "Copper"):
        got, _ = run_plugin(s, str(folder), "cnc_alu", material=m)
        ref = python_rules(s, "cnc_alu", material=m)
        for rule in RULES:
            live = [{k: v for k, v in c.items() if k != "face"} for c in ref[rule]["findings"]]
            if got[rule]["status"] != ref[rule]["status"] or not same_as_check(live, got[rule]["findings"]):
                msgs.append(f"{label} material {m}: {rule} differs from design_rules.check")
        for rule in ("hole_edge_distance", "min_wall_thickness"):
            if run_plugin(s, str(folder), "cnc_alu", rule.replace("_", "-"), material=m)[0][rule] != got[rule]:
                msgs.append(f"{label} material {m}: entry {rule} differs from all-rules")
        seen[m] = got
    for m, rule, changed in (("brass", "hole_edge_distance", False), ("brass", "min_wall_thickness", False), ("steel", "hole_edge_distance", True),
                             ("steel", "min_wall_thickness", False), ("plastic", "hole_edge_distance", False), ("plastic", "min_wall_thickness", True)):
        if (seen[m][rule] != seen[None][rule]) != changed:
            msgs.append(f"{label} material {m}: {rule} {'did not change' if changed else 'changed'}")
    # saved in the part file and assigned to the bodies: the same as the argument
    names = [b["name"] for b in s.cmd("inspect.measure", {}).get("bodies", [])]
    for how, on, off in (("saved", ("document.metadata.set", {"key": "dev.mechvane", "value": {"rules": {"material": "steel"}}}),
                          ("document.metadata.set", {"key": "dev.mechvane", "value": {}})),
                         ("assigned", ("material.assign", {"bodies": names, "material": "Steel"}), ("material.assign", {"bodies": names, "material": "Default"}))):
        s.cmd(*on)
        for entry in ("all-rules", "hole-edge-distance"):
            if run_plugin(s, str(folder), "cnc_alu", entry)[0]["hole_edge_distance"] != seen["steel"]["hole_edge_distance"]:
                msgs.append(f"{label} steel {how}: {entry} differs from the argument")
        s.cmd(*off)
    factors = {(f["message"].split()[0], f["message"].split("(")[1].split(" for")[0]) for f in seen["steel"]["hole_edge_distance"]["findings"]}
    if factors != {("Hole", "1.2 × d in steel"), ("Hole", "1.5 × d"), ("Slot", "1.5 × d")}:
        msgs.append(f"{label} steel: factors {factors}")
    return msgs


def countersink_expression_runs(folder):
    """A bore diameter given as an expression (#476), of which only the countersink is left: a read entry may not ask `expr.evaluate`, so the
    plugin warns like design_rules.check but does not know the diameter; an edge distance too short for the cone's narrow end (5.96 mm)
    is "not checked", never a failure or a pass. Holes 20, 7 (enough for 4.5 mm only) and 5 mm from the edge."""
    msgs = []
    for expression in ("bore", "bore*1", "9 mm/2"):
        with Session(allow_paths=[str(Path(folder).parent)]) as s:
            s.batch([{"command": "parameters.add", "params": {"name": "bore", "expression": "4.5 mm"}},
                     {"command": "solid.box", "params": {"length": 90, "width": 40, "height": 2}}] + [
                {"command": "solid.hole", "params": {"position": [x, y, 2], "direction": [0, 0, -1], "diameter": expression, "type": "countersink",
                                                     "cs_diameter": "9.96 mm", "cs_angle": "90 deg"}} for x, y in ((20, 20), (45, 7), (70, 5))])
            got = run_plugin(s, str(folder), "cnc_alu")[0]
            ref = python_rules(s, "cnc_alu")
        for who, res, edge in (("plugin", got, [("ok", 20), ("warn", 5), ("warn", 7)]), ("check", ref, [("fail", 5), ("ok", 7), ("ok", 20)])):
            sunk = [(f["status"], round(f["value"], 2)) for f in res["countersink_clearance"]["findings"]]
            found = sorted((f["status"], round(f["value"], 2)) for f in res["hole_edge_distance"]["findings"])
            if sunk != [("warn", 5.96)] * 3 or found != edge:
                msgs.append(f"countersink with diameter {expression!r}, {who}: {sunk} {found}")
        if sum("not checked" in f["message"] for f in got["hole_edge_distance"]["findings"]) != 2:
            msgs.append(f"countersink with diameter {expression!r}: the plugin does not say that the edge distance is not checked")
    print("locherkennung countersinks with an expression", "DIFF" if msgs else "ok")
    return msgs


def many_holes_runs(folder):
    """625 holes in one pattern used up the run limit (mechvane/mechvane#11), with the limits of the manifest. Python takes too long for them, so the
    plate itself says what is right: every wall and edge distance passes. That is more than the 1 MiB a run may return, so the findings that passed
    are only counted. Two more holes 1 and 1.5 mm from the edge must still be listed, each with its value."""
    msgs = []
    with Session(allow_paths=[str(Path(folder).parent)]) as s:
        s.batch([{"command": "solid.box", "params": {"length": 312, "width": 312, "height": 5, "corner": [0, 0, 0]}},
                 {"command": "solid.hole", "params": {"position": [12, 12, 5], "diameter": 5}},
                 {"command": "solid.pattern.rectangular", "params": {"features": ["Hole1"], "dir1": [1, 0, 0], "count1": 25, "spacing1": 12,
                                                                     "dir2": [0, 1, 0], "count2": 25, "spacing2": 12}}])
        for near in ([], [1, 1.5]):
            if near:
                s.batch([{"command": "solid.hole", "params": {"position": [18 + 24 * i, 1 + wall, 5], "diameter": 2}} for i, wall in enumerate(near)])
            for profile in PROFILES:
                label = f"{625 + len(near)} holes, {profile}"
                try:
                    got, ms = run_plugin(s, str(folder), profile)
                except Exception as e:  # noqa: BLE001
                    msgs.append(f"{label}: the run was stopped: {str(e)[:200]}")
                    continue
                raw = run_plugin.last_raw
                edge = got["hole_edge_distance"]
                if "only counted" not in raw.get("left_out", "") or any(f["status"] == "ok" for r in RULES for f in got[r]["findings"]):
                    msgs.append(f"{label}: the findings that passed are not left out, or the result does not say so")
                if raw["hole_edge_distance"].get("ok_count", 0) + len(edge["findings"]) != 625 + len(near):
                    msgs.append(f"{label}: hole_edge_distance has {raw['hole_edge_distance'].get('ok_count')} ok and {len(edge['findings'])} other findings")
                found = sorted(round(f["value"], 3) for f in edge["findings"])
                if found != [1 + wall for wall in near] or (raw["status"] == "ok") != (not near):
                    msgs.append(f"{label}: status {raw['status']}, edge distances below the limit {found}")
                print(f"{label}: {ms:.0f} ms")
    return msgs


def leaning_holes_runs(folder):
    """225 holes at 20 degrees in a plate with a broken edge: the cost grew with the cube of such holes (mechvane/mechvane#11). Each has its finding."""
    msgs = []
    with Session(allow_paths=[str(Path(folder).parent)]) as s:
        s.batch([{"command": "solid.box", "params": {"length": 260, "width": 260, "height": 8, "corner": [0, 0, 0]}},
                 {"command": "solid.chamfer", "params": {"edges": [[130, 0, 8]], "distance": 1.5}},
                 {"command": "solid.cylinder", "params": {"base": [11.159596, 20, 26.793852], "axis": [0.342020143, 0, -0.939692621], "diameter": 4,
                                                          "height": 50, "operation": "cut", "name": "Lean"}},
                 {"command": "solid.pattern.rectangular", "params": {"features": ["Lean"], "dir1": [1, 0, 0], "count1": 15, "spacing1": 15,
                                                                     "dir2": [0, 1, 0], "count2": 15, "spacing2": 15}}])
        for profile in PROFILES:
            try:
                got, ms = run_plugin(s, str(folder), profile)
            except Exception as e:  # noqa: BLE001
                msgs.append(f"225 leaning holes, {profile}: the run was stopped: {str(e)[:200]}")
                continue
            found = len(got["hole_edge_distance"]["findings"])
            if found != 225:
                msgs.append(f"225 leaning holes, {profile}: {found} edge distances")
            print(f"225 leaning holes, {profile}: {ms:.0f} ms")
    return msgs


def load_runs(folder):
    """Many holes (#407): a run has 256 commands. 100 and 225 holes and 40 bodies are measured like in Python; with 90 bodies
    the plugin may leave out measurements with a warning, but it must finish (#422)."""
    msgs = []
    for count, pitch in ((100, 10), (100, 4.7), (225, 10), (40, 0), (90, 0)):
        side = math.isqrt(count)
        many = [{"command": c, "params": p} for i in range(count) for c, p in (
            ("solid.box", {"corner": [i * 30, 0, 0], "length": 20, "width": 20, "height": 20, "operation": "new_body"}),
            ("solid.hole", {"position": [i * 30 + 10, 10, 20], "diameter": 5, "depth": 12, "thread": "M6"}))]
        with Session(allow_paths=[str(Path(folder).parent)]) as s:
            s.batch(many if not pitch else [{"command": "solid.box", "params": {"length": side * pitch + 10, "width": side * pitch + 10, "height": 6}}] + [
                {"command": "solid.cylinder", "params": {"base": [10 + pitch * (i % side), 10 + pitch * (i // side), 0], "diameter": 4, "height": 6,
                                                         "operation": "cut"}} for i in range(count)])
            label = f"{count} holes, pitch {pitch}" if pitch else f"{count} bodies with a thread each"
            try:
                got, ms = run_plugin(s, str(folder), "fdm_0.4")
            except Exception as e:  # noqa: BLE001
                msgs.append(f"{label}: the run was stopped: {str(e)[:200]}")
                continue
            ref = python_rules(s, "fdm_0.4")
            for rule in RULES:
                live = [{k: v for k, v in c.items() if k != "face"} for c in ref[rule]["findings"]]
                gave_up = [f for f in got[rule]["findings"] if "for one plugin run" in f["message"]]
                if gave_up and count == 90:
                    print(f"{label}: {gave_up[0]['message']}")
                elif got[rule]["status"] != ref[rule]["status"] or not same_as_check(live, got[rule]["findings"]):
                    msgs.append(f"{label}: {rule} differs from design_rules.check {[f['message'] for f in gave_up]}")
            print(f"{label}: {ms:.0f} ms")
    # countersinks have a second round to measure each: 200 used up the run limit (#510). Python takes too long for them, 100 are compared
    for count in (100, 200):
        with Session(allow_paths=[str(Path(folder).parent)]) as s:
            s.cmd("solid.box", {"length": 420, "width": 420, "height": 8})
            for k in range(0, count, 20):
                s.batch([{"command": "solid.hole", "params": {"position": [20 + 27 * (i % 15), 20 + 27 * (i // 15), 8], "direction": [0, 0, -1], "diameter": 4.5,
                                                              "type": "countersink", "cs_diameter": 9, "cs_angle": "90 deg"}} for i in range(k, k + 20)])
            try:
                got, ms = run_plugin(s, str(folder), "cnc_alu")
            except Exception as e:  # noqa: BLE001
                msgs.append(f"{count} countersinks: the run was stopped: {str(e)[:200]}")
                continue
            if any(len(got[r]["findings"]) != count or got[r]["status"] != "ok" for r in ("min_wall_thickness", "hole_edge_distance")):
                msgs.append(f"{count} countersinks: not one ok each {[(r, got[r]['status'], len(got[r]['findings'])) for r in ('min_wall_thickness', 'hole_edge_distance')]}")
            print(f"{count} countersinks: {ms:.0f} ms")
            if count == 100:
                ref = python_rules(s, "cnc_alu")
                msgs += [f"{count} countersinks: {rule} differs from design_rules.check" for rule in RULES
                         if not same_as_check([{k: v for k, v in c.items() if k != "face"} for c in ref[rule]["findings"]], got[rule]["findings"])]
    # many edges that are no circle beside many bosses: each pair has to be ruled out cheaply (#549)
    with Session(allow_paths=[str(Path(folder).parent)]) as s:
        s.batch([{"command": "solid.box", "params": {"length": 300, "width": 300, "height": 10, "corner": [0, 0, 0]}}] + [
            {"command": "solid.cylinder", "params": {"base": [10 + 18 * (i % 16), 10 + 18 * (i // 16), 10], "diameter": 8, "height": 6, "operation": "join"}} for i in range(100)])
        s.batch([{"command": "sketch.create", "params": {"plane": {"origin": [0, 0, 10], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}, "name": "Engraving"}}] + [
            {"command": "sketch.ellipse", "params": {"center": [6 + 7 * (i % 41), 290 - 6 * (i // 41)], "major": [8 + 7 * (i % 41), 290 - 6 * (i // 41)], "minor_radius": 1}} for i in range(320)] + [
            {"command": "sketch.finish", "params": {}}, {"command": "solid.extrude", "params": {"sketch": "Engraving", "distance": -1, "operation": "cut"}}])
        try:
            got, ms = run_plugin(s, str(folder), "cnc_alu")
            print(f"100 bosses and 320 engraved ellipses: {ms:.0f} ms")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"100 bosses and 320 engraved ellipses: the run was stopped: {str(e)[:200]}")
    msgs += many_holes_runs(folder) + leaning_holes_runs(folder)
    # 85 threads crossed by a channel: refused probes must not make short pieces of them; 90 plain bodies stay under the 64 of one
    # command; 125 bodies are more than one run can read and say so
    for label, count, thread in (("85 threads across a channel", 85, True), ("90 plain bodies", 90, False), ("125 plain bodies", 125, False)):
        with Session(allow_paths=[str(Path(folder).parent)]) as s:
            s.batch([{"command": c, "params": p} for i in range(count) for c, p in (
                ("solid.box", {"corner": [i * 30, 0, 0], "length": 20, "width": 20, "height": 15, "operation": "new_body"}),
                *((("solid.hole", {"position": [i * 30 + 10, 10, 15], "diameter": 5, "thread": "M6"}),
                   ("solid.cylinder", {"base": [i * 30 + 10, 0, 7.5], "axis": [0, 1, 0], "diameter": 3, "height": 20, "operation": "cut"}))
                  if thread else ()))])
            try:
                got, _ = run_plugin(s, str(folder), "fdm_0.4")
            except Exception as e:  # noqa: BLE001
                if count < 125 or "one plugin run can read" not in str(e):
                    msgs.append(f"{label}: the run was stopped: {str(e)[:200]}")
                continue
            ref = python_rules(s, "fdm_0.4")
            for rule in RULES:
                if got[rule]["status"] == "fail" and ref[rule]["status"] != "fail":
                    msgs.append(f"{label}: {rule} fails only in the plugin: {got[rule]['findings'][0]['message']}")
            if not thread and got["min_wall_thickness"]["status"] != ref["min_wall_thickness"]["status"]:
                msgs.append(f"{label}: min_wall_thickness {got['min_wall_thickness']['status']}, design_rules.check {ref['min_wall_thickness']['status']}")
    return msgs


def main(parts):
    pkg_src = HERE / "mechvane-checks"
    bad = 0
    with tempfile.TemporaryDirectory() as tmp_short:
        # SolidCraft refuses Windows 8.3 short names (RUNNER~1 on the CI runner): use the long path
        tmp = str(Path(tmp_short).resolve())
        folder = Path(tmp) / "mechvane-checks"
        shutil.copytree(pkg_src, folder, ignore=shutil.ignore_patterns("*.zip", "tests"))
        # the package itself: SolidCraft's own check of manifest, icons and groups (#362); a refused icon is only a
        # "warning" for the host (the entry works with the generic icon), here it fails the gate
        with Session(allow_paths=[tmp]) as s:
            chk = s.cmd("plugin.check", {"path": str(folder)})
        pk_bad = [p for p in chk.get("problems", [])] + ([] if chk.get("ok") else [{"problem": "plugin.check not ok"}])
        for p in pk_bad:
            print("plugin.check:", p.get("field", ""), p.get("problem", ""))
        print("plugin.check: %s (%d problem(s))" % ("ok" if not pk_bad else "FAIL", len(pk_bad)))
        bad += len(pk_bad)
        if len(parts) > 1:
            msgs = load_runs(folder)
            for m in msgs:
                print("   ", m)
            bad += len(msgs)
        if "locherkennung" in parts:
            msgs = countersink_expression_runs(folder)
            for m in msgs:
                print("   ", m)
            bad += len(msgs)
        for part in parts:
            build = HERE / "tests" / f"{part}.build.json" if part in EXTRA else ROOT / f"tests/reference/{part}.build.json"
            commands = json.loads(build.read_text(encoding="utf-8"))["commands"]
            with Session(allow_paths=[tmp]) as s:
                s.batch(commands)
                runs = [(p, None) for p in PROFILES] + [(p, d) for pt, p, d in DIRECTIONS if pt == part]
                for profile, direction in runs:
                    got, ms = run_plugin(s, str(folder), profile, build_direction=direction)
                    raw = run_plugin.last_raw  # the whole result of all-rules, before the single-rule runs below
                    ref = python_rules(s, profile, build_direction=direction)
                    msgs = []
                    for rule in RULES:
                        g_, r_ = got[rule], ref[rule]
                        live = [{k: v for k, v in c.items() if k != "face"} for c in r_["findings"]]
                        if g_["status"] != r_["status"]:
                            msgs.append(f"{rule}: status {g_['status']} / check {r_['status']}")
                        if not same_as_check(live, g_["findings"]):
                            msgs.append(f"{rule}: findings differ from design_rules.check")
                        exp = expected(part, profile, rule) if direction is None and rule in ("hole_edge_distance", "min_wall_thickness") else None
                        if exp is not None and not same_as_baseline(exp, g_["findings"]):
                            msgs.append(f"{rule}: findings differ from the baseline")
                        want = MUST.get((part, profile, rule) if direction is None else (part, profile, rule, direction))
                        if want is not None and len(g_["findings"]) != want:
                            msgs.append(f"{rule}: expected {want} finding(s), got {len(g_['findings'])}")
                        # the single-rule entry gives the same result as the entry for all rules
                        single = rule.replace("_", "-")
                        one = run_plugin(s, str(folder), profile, single, build_direction=direction)[0][rule]
                        if one != g_:
                            msgs.append(f"entry {single} differs from all-rules")
                    msgs += verdict_runs(s, folder, profile, direction, raw)
                    for (pt, pr, rule), bodies in NOTES.items():
                        noted = {n["location"].get("body") for n in raw.get("not_checked", []) if n["rule"] == rule}
                        if (pt, pr) == (part, profile) and direction is None and noted != bodies:
                            msgs.append(f"{rule}: expected notes on {sorted(bodies)}, got {sorted(noted)}")
                    for (pt, pr, rule), (text, url) in TEXTS.items():
                        if (pt, pr) == (part, profile) and not all(text in f["message"] and url in f["source"]["url"] for f in got[rule]["findings"]):
                            msgs.append(f"{rule}: a finding without {text!r} or a source without {url!r}: {[(f['message'], f['source']['url']) for f in got[rule]['findings']]}")
                    if part == "flaechenregeln" and direction is None and profile == PROFILES[0]:
                        msgs += saved_profile_runs(s, folder, part)
                    if part == "wandschraeg" and profile == "cnc_alu":
                        msgs += material_limit_runs(s, folder, part)
                    if part in ("gewinde", "locherkennung") and direction is None:
                        msgs += material_runs(s, folder, profile, f"{part} {profile}")
                    n = "/".join(str(len(got[r]["findings"])) for r in RULES)
                    run_label = f"{profile} {direction}" if direction else profile
                    print(f"{part:12} {run_label:12} {'ok ' if not msgs else 'DIFF'} findings {n}  {ms:.0f} ms")
                    for m in msgs:
                        print("   ", m)
                    if msgs:
                        bad += 1
                        for r in RULES:
                            for a in got[r]["findings"]:
                                print("   plugin  ", a)
                            for a in ref[r]["findings"]:
                                print("   check   ", a)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or PARTS + EXTRA))
