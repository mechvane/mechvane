"""Private catalog entries that set thresholds of the design check (#236).

An entry of the private folder (MECHVANE_KATALOG_EXTRA, #201) may carry `regeln`, a list of
{"regel": "<rule>", "wert": <number>, "profil": ["cnc_alu", ...], "werkstoff": ["alu", ...]}
`profil` and `werkstoff` are optional and limit where the value applies. The value has the unit of the rule's threshold in the
profile (mm, or times the diameter for the *_factor ones).

Which value counts, in this order:
1. a threshold the caller passes for this one check (a profile given as an object; for the thread depth only without a known
   material, else the material table replaces it),
2. a private entry with the relation {"typ": "ersetzt", "ziel": "<public entry of the rule>"}: also when it is looser,
3. otherwise the stricter one of the public and the private values.
Several private entries for one rule: the stricter one, those of step 2 before the others.

No geometry and no SolidCraft here (#202): entries in, thresholds out."""

import warnings
from typing import Any, Dict, List, Optional

# rule -> (key of the threshold in the profile, +1: higher is stricter, -1: lower is stricter)
THRESHOLDS = {
    "min_wall_thickness": ("min_wall_thickness", 1),
    "hole_edge_distance": ("hole_edge_distance_factor", 1),
    "thread_depth": ("thread_depth_factor", 1),
    "horizontal_hole": ("max_horizontal_hole_diameter", -1),
    "pocket_corner_radius": ("min_pocket_corner_radius", 1),
    "hole_depth_ratio": ("max_hole_depth_factor", -1),
}


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float("inf")


def validate(rows: Any, materials=(), profiles=()) -> None:
    """Raise ValueError when `regeln` of an entry is malformed. A name nobody knows would silently never apply."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("'regeln' must be a non-empty list")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError(f"regeln[{i}] must be an object")
        extra = set(r) - {"regel", "wert", "profil", "werkstoff"}
        if extra:
            raise ValueError(f"regeln[{i}]: unknown keys {sorted(extra)}")
        if r.get("regel") not in THRESHOLDS:
            raise ValueError(f"regeln[{i}]: 'regel' {r.get('regel')!r} has no threshold to set, use one of {', '.join(THRESHOLDS)}")
        if not _number(r.get("wert")):
            raise ValueError(f"regeln[{i}]: 'wert' must be a number above 0")
        for key, known in (("profil", profiles), ("werkstoff", materials)):
            if key not in r:
                continue
            names = r[key]
            if not isinstance(names, list) or not names or not all(isinstance(x, str) for x in names):
                raise ValueError(f"regeln[{i}]: '{key}' must be a non-empty list of names")
            unknown = [x for x in names if known and x not in known]
            if unknown:
                raise ValueError(f"regeln[{i}]: unknown {key} {unknown}, use {', '.join(known)}")


def _relation(entry: Dict[str, Any], target: Optional[str]) -> Optional[str]:
    types = {b.get("typ") for b in entry.get("beziehungen") or [] if target and b.get("ziel") == target}
    return "ersetzt" if "ersetzt" in types else "widerspricht" if "widerspricht" in types else None


def resolve(entries: List[Dict[str, Any]], public: Dict[str, float], targets: Dict[str, str], profile: Optional[str] = None,
            material: Optional[str] = None, fixed=(), materials=(), profiles=(), off: Optional[Dict[str, str]] = None,
            problems: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    """Decide the threshold of every rule a private entry speaks about.

    entries: catalog entries (only those marked `_privat` count); public: rule -> threshold in force without them;
    targets: rule -> id of its public entry; profile, material: what is checked (canonical names, None = unknown);
    fixed: rules whose threshold the caller passed. Returns {rule: {"wert", "privat": entry or None, "grund", "oeffentlich",
    "uebergangen": [...]}}; `privat` is the entry whose value applies, None when the public value stays (`oeffentlich` is None
    when the rule has none here). Every private value that does not apply is in `uebergangen` with the reason: profile, material,
    or the reason `off` gives for a rule that is not in `public`. Malformed entries go to `problems` and set nothing."""
    found: Dict[str, list] = {}
    skipped: Dict[str, list] = {}
    for e in entries:
        if not e.get("_privat") or "regeln" not in e:
            continue
        try:
            validate(e["regeln"], materials, profiles)
        except ValueError as exc:
            text = f"Private catalog entry {e.get('id')!r} sets no thresholds: {exc}"
            warnings.warn(text, stacklevel=2)
            if problems is not None:
                problems.append(text)
            continue
        for r in e["regeln"]:
            rule = r["regel"]
            if rule not in public:
                why = (off or {}).get(rule, "the rule is off in this profile")
            elif "profil" in r and profile not in r["profil"]:
                why = "only for profile " + ", ".join(r["profil"])
            elif "werkstoff" in r and material not in r["werkstoff"]:
                why = "only for material " + ", ".join(r["werkstoff"])
            else:
                found.setdefault(rule, []).append((e, float(r["wert"]), _relation(e, targets.get(rule))))
                continue
            skipped.setdefault(rule, []).append({"entry": e["id"], "wert": float(r["wert"]), "warum": why})
    out = {}
    for rule, cands in found.items():
        sign = THRESHOLDS[rule][1]
        have = float(public[rule])
        cands.sort(key=lambda c: (c[2] != "ersetzt", -sign * c[1], c[0]["id"]))
        entry, value, rel = cands[0]
        if rule in fixed:
            use, why = None, "caller"
        elif rel == "ersetzt":
            use, why = entry, "replaces"
        elif sign * (value - have) > 1e-12:
            use, why = entry, "stricter"
        else:
            use, why = None, "public value is as strict or stricter"
        others = cands[1:] if use else cands  # by candidate: one entry may hold two values for a rule
        rest = [{"entry": e["id"], "wert": v, **({"beziehung": t} if t else {})} for e, v, t in others]
        out[rule] = {"wert": value if use else have, "privat": use, "grund": why, "oeffentlich": have, "uebergangen": rest + skipped.pop(rule, [])}
    for rule, rows in skipped.items():
        out[rule] = {"wert": public.get(rule), "privat": None, "grund": "no private value applies here", "oeffentlich": public.get(rule),
                     "uebergangen": rows}
    return out
