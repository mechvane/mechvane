"""Stepped machine shaft on two bearings: reactions, bending and torsion in two planes, stress, deflection, keys, bearing life (#469).

Pure calculation with the standard library; the catalog is read only when a material is named instead of a modulus.
Axes: x runs along the shaft from its left end, y and z are across it (right-handed). Forces and moments given are those
acting on the shaft. Inside: N, mm, MPa.

The shaft is statically determinate, so the moment is linear between two stations and the bending stiffness constant:
the curvature is integrated exactly, piece by piece, without a mesh.

Sources (all freely accessible, opened 2026-12-24):
- EI w'' = M, small deflections: https://en.wikipedia.org/wiki/Euler%E2%80%93Bernoulli_beam_theory
- closed solutions used in the tests: https://www.johannes-strommer.com/formeln/auflagerreaktionen-durchbiegung-winkel/
- section modulus pi (D^4 - d^4) / (32 D): https://en.wikipedia.org/wiki/Section_modulus
- torsional stress T r / J, J = pi/2 (R^4 - r^4): https://en.wikipedia.org/wiki/Torsion_(mechanics)
- equivalent stress, plane stress with one normal stress: https://en.wikipedia.org/wiki/Von_Mises_yield_criterion
- key force and pressures: https://www.baouch.fr/en/blog/calcul-clavette-cisaillement-matage/
- bearing length by key form, share of two keys, limits of method C of DIN 6892: eAssistant manual, chapter 16 (KEY_SOURCE)
- basic rating life of ISO 281: https://waelzlagerwissen.de/lagerauswahl-berechnungsgrundlagen/lebensdauerberechnung/
  and https://www.baouch.fr/en/blog/duree-de-vie-roulement-calcul-l10/ (P = Fr up to Fa/Fr = e)
- P = Fr + Y1 Fa up to e for double-row and spherical roller bearings: SKF rolling bearings catalogue (LIFE_SOURCES)
"""

import math

from . import katalog

KEY_SOURCE = "https://www.eassistant.eu/fileadmin/dokumente/eassistant/etc/HTMLHandbuch/de/eAssistantHandbch16.html"
SOURCES = {
    "bending": ["https://en.wikipedia.org/wiki/Euler%E2%80%93Bernoulli_beam_theory",
                "https://www.johannes-strommer.com/formeln/auflagerreaktionen-durchbiegung-winkel/"],
    "stress": ["https://en.wikipedia.org/wiki/Section_modulus", "https://en.wikipedia.org/wiki/Torsion_(mechanics)",
               "https://en.wikipedia.org/wiki/Von_Mises_yield_criterion"],
}
KEY_SOURCES = ["https://www.baouch.fr/en/blog/calcul-clavette-cisaillement-matage/", KEY_SOURCE]
LIFE_SOURCES = ["https://waelzlagerwissen.de/lagerauswahl-berechnungsgrundlagen/lebensdauerberechnung/",
                "https://www.baouch.fr/en/blog/duree-de-vie-roulement-calcul-l10/",
                "https://cdn.skfmediahub.skf.com/api/public/0901d196802809de/pdf_preview_medium/0901d196802809de_pdf_preview_medium.pdf"]
KNOWLEDGE = ["welle_querschnittsaenderung_verformung_kenngroessen", "welle_festigkeitsnachweis_vergleichsspannung_fliessen",
             "wellen_achsen_zulaessige_durchbiegung_richtwerte", "waelzlager_zulaessige_neigungswinkel_schiefstellung"]
KEY_KNOWLEDGE = ["passfeder_tragende_laenge_flaechenpressung_nachweis", "passfeder_nabennut_zulaessige_flaechenpressung",
                 "passfedernut_kerbwirkungszahl_biegung_torsion"]
LIFE_KNOWLEDGE = ["waelzlager_nominelle_lebensdauer_l10", "waelzlager_radialfaktor_x_axialfaktor_y"]

ASSUMPTIONS = [
    "Loads and bearing reactions act at points; bearings are rigid supports without tilting stiffness or clearance, in line.",
    "Linear elastic, small deflections, bending only (no shear deformation), full stiffness up to each shoulder.",
    "fx acts on the shaft axis: add the moment of an off-centre axial force (helical or bevel gear) as my/mz.",
    "The locating bearing takes the whole axial force.",
    "Equivalent stress = sqrt(sigma^2 + 3 tau^2) from the largest bending, axial and torsional stress at the surface, as if static.",
]
NOT_CHECKED = [
    "fatigue strength (DIN 743); notch effect except where you give factors",
    "transverse shear stress (governs only short stubs right beside a load; `course` gives the shear force)",
    "weakening of the section by keyways, ring grooves or cross holes",
    "critical speed, vibration, shock factors, own weight and unbalance",
    "angle of twist, column buckling, fits and press stresses",
]
KEY_NOT_CHECKED = ("keys: reversing torque, load peaks, shear of the key, chamfers of key and keyway, minimum hub thickness; "
                   "method C of DIN 6892 is, by its source, only fit for rough sizing")
LIFE_ASSUMPTION = "P = X Fr + Y Fa above e, but never less than Fr (Mechvane's own cautious choice, no source)"
SINGLE_ROW = ("P = Fr up to Fa/Fr = e, as for single-row bearings: {}. Double-row and spherical roller bearings and pairs take "
              "Fr + Y1 Fa there: give 'y1_factor' from the maker's tables")
LIFE_NOT_CHECKED = ("bearings: static capacity C0, minimum load, speed limit, permissible tilt, lubrication and contamination (aISO), whether the "
                    "load is too high for the life equation, internal axial forces of angular contact and tapered roller bearings")

SEGMENT_KEYS = frozenset({"name", "length", "d", "bore"})
BEARING_KEYS = frozenset({"name", "x", "locating", "type", "c", "e", "x_factor", "y_factor", "y1_factor"})
LOAD_KEYS = frozenset({"name", "x", "fx", "fy", "fz", "torque", "my", "mz"})
NOTCH_KEYS = frozenset({"name", "x", "k_bending", "k_torsion", "k_axial"})
KEY_KEYS = frozenset({"name", "load", "x", "b", "h", "t1", "length", "form", "count", "p_allow_shaft", "p_allow_hub"})
LIFE_EXPONENT = {"ball": 3.0, "roller": 10.0 / 3.0}
KEY_SHARE = {1: 1.0, 2: 0.75}  # share of the load carried, equivalent pressure (KEY_SOURCE 16.7)
KEY_MAX_LENGTH = 1.3  # bearing length / shaft diameter: beyond it, length adds nothing notable (KEY_SOURCE 16.14)
KEY_ENDS = {"A": 1.0, "B": 0.0, "AB": 0.5}  # part of b that does not bear: round, straight, one round end (KEY_SOURCE 16.3)
MAX_ITEMS = 200
_SNAP = 1e-6  # mm; stations closer than this are one
_NOISE = 1e-9  # relative to the largest load


def _num(value: object, label: str, low: float | None = None, high: float = 1e9, above: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"{label} must be a finite number, got {value!r}")
    if abs(value) > high:
        raise ValueError(f"{label} must be within ±{high:g}, got {value!r}")
    if low is not None and (value < low or (above and value == low)):
        raise ValueError(f"{label} must be {'>' if above else '>='} {low:g}, got {value!r}")
    return float(value)


def _items(rows: object, what: str, allowed: frozenset, needed: tuple, may_be_empty: bool = False) -> list[dict]:
    """Checked copies of the rows, without null fields, each with a unique name."""
    if rows is None and may_be_empty:
        return []
    if not isinstance(rows, (list, tuple)) or (not rows and not may_be_empty):
        raise ValueError(f"{what}s must be a {'' if may_be_empty else 'non-empty '}list")
    if len(rows) > MAX_ITEMS:
        raise ValueError(f"at most {MAX_ITEMS} {what}s, got {len(rows)}")
    out, seen = [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"{what} #{i}: must be a dict")
        item = {k: v for k, v in row.items() if v is not None}
        name = item.setdefault("name", f"{what} {i}")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{what} #{i}: 'name' must be a non-empty text")
        if name in seen:
            raise ValueError(f"{what} {name!r}: duplicate name")
        seen.add(name)
        unknown = sorted(map(str, set(row) - allowed))
        if unknown:
            raise ValueError(f"{what} {name!r}: unknown key(s): {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})")
        missing = [k for k in needed if k not in item]
        if missing:
            raise ValueError(f"{what} {name!r}: missing {', '.join(map(repr, missing))}")
        out.append(item)
    return out


def _sig(value: float) -> float:
    """Six significant digits."""
    return float(f"{value:.6g}") + 0.0


def modulus(material: str) -> dict:
    """Young's modulus in MPa of one catalog material, by id or exact name ('C45', '1.0503'); ambiguous or ranged values are refused."""
    if not isinstance(material, str) or not material.strip():
        raise ValueError("material must be a non-empty text")
    want = material.strip().lower()
    try:
        entries = katalog.load(include_private=False, validate_entries=False)
    except FileNotFoundError:
        raise ValueError("the material catalog is not installed: give e_modulus in MPa instead of material") from None
    factor = {"kN/mm²": 1000.0, "GPa": 1000.0, "MPa": 1.0, "N/mm²": 1.0}
    found = []
    for e in entries:
        values = [w for w in e.get("werte", []) if w.get("name", "").lower().startswith(("elastizitaetsmodul", "elastizitätsmodul"))]
        names = {e["id"].lower(), *(str(n).lower() for n in e.get("geltungsbereich", {}).get("werkstoff", []))}
        if values and want in names:
            found.append((e, values))
    if not found:
        raise ValueError(f"material {material!r} is not in the catalog with a Young's modulus: give e_modulus in MPa")
    if len(found) > 1:
        raise ValueError(f"material {material!r} matches several catalog entries ({', '.join(e['id'] for e, _ in found)}): "
                         "name one of them, or give e_modulus in MPa")
    entry, values = found[0]
    value, unit = values[0].get("wert"), values[0].get("einheit")
    if len(values) > 1 or not isinstance(value, (int, float)) or unit not in factor:
        raise ValueError(f"material {material!r}: the catalog gives a range or several values for Young's modulus, give e_modulus in MPa")
    return {"mpa": value * factor[unit], "entry": entry["id"]}


class _Section:
    """Geometry of one round cross-section."""

    def __init__(self, d: float, bore: float):
        self.d, self.bore = d, bore
        self.area = math.pi / 4 * (d - bore) * (d + bore)
        self.inertia = math.pi / 64 * (d - bore) * (d + bore) * (d * d + bore * bore)
        self.w_bending = 2 * self.inertia / d  # section modulus I / (d/2)
        self.w_torsion = 2 * self.w_bending  # polar modulus of a round section


def _plane(forces: list, moments: list, x1: float, x2: float) -> tuple[float, float]:
    """Reactions at x1 and x2 of one plane, from the moments about x2 and the sum of forces.
    forces/moments: (x, value); a moment counts positive when it raises EI w'' to its right."""
    r1 = -(math.fsum(f * (x2 - x) for x, f in forces) + math.fsum(m for _, m in moments)) / (x2 - x1)
    r2 = (math.fsum(f * (x1 - x) for x, f in forces) + math.fsum(m for _, m in moments)) / (x2 - x1)
    return r1, r2


def _bend(stations: list, sections: list, forces: dict, moments: dict, e_mod: float, i1: int, i2: int) -> dict:
    """Shear, moment, slope and deflection of one plane (forces with the reactions), forces and moments by station index."""
    n = len(stations)
    shear, mom = [], []  # per piece: V, (M at its start, M at its end)
    v = m = 0.0
    for i in range(n - 1):
        v += forces.get(i, 0.0)
        m += moments.get(i, 0.0)
        end = m + v * (stations[i + 1] - stations[i])
        shear.append(v)
        mom.append((m, end))
        m = end
    slope, defl = [0.0], [0.0]
    for i in range(n - 1):
        h, ei = stations[i + 1] - stations[i], e_mod * sections[i].inertia
        a, b = mom[i]
        defl.append(defl[-1] + slope[-1] * h + (2 * a + b) * h * h / (6 * ei))
        slope.append(slope[-1] + (a + b) * h / (2 * ei))
    # turn and shift the line so that it runs through both bearings
    tilt = (defl[i2] - defl[i1]) / (stations[i2] - stations[i1])
    base = defl[i1]
    defl = [w - base - tilt * (x - stations[i1]) for w, x in zip(defl, stations)]
    defl[i1] = defl[i2] = 0.0
    return {"shear": shear, "moment": mom, "slope": [s - tilt for s in slope], "deflection": defl}


def _at(plane: dict, i: int, s: float, h: float, ei: float) -> float:
    """Deflection at the distance s into piece i."""
    a, b = plane["moment"][i]
    return plane["deflection"][i] + plane["slope"][i] * s + (a / 2 + (b - a) * s / (6 * h)) * s * s / ei


def _max_deflection(stations: list, sections: list, planes: tuple, e_mod: float) -> tuple[float, float, float]:
    """x, y and z deflection where the resultant is largest: sampled, then narrowed down around the best sample."""
    best = (-1.0, 0.0, 0.0, 0.0)
    for i, section in enumerate(sections):
        h, ei = stations[i + 1] - stations[i], e_mod * section.inertia

        def look(s: float) -> tuple:
            y, z = (_at(p, i, s, h, ei) for p in planes)
            return math.hypot(y, z), stations[i] + s, y, z

        steps = 40
        top = max(range(steps + 1), key=lambda k: look(h * k / steps)[0])
        lo, hi = h * max(top - 1, 0) / steps, h * min(top + 1, steps) / steps
        for _ in range(60):
            a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
            if look(a)[0] < look(b)[0]:
                lo = a
            else:
                hi = b
        best = max(best, look(h * top / steps), look((lo + hi) / 2), key=lambda t: t[0])
    return best[1:]


def _stress(section: _Section, m: float, axial: float, torque: float, k: tuple = (1.0, 1.0, 1.0)) -> dict:
    """Bending, axial and torsional stress at the surface; k are the factors for bending, axial load and torsion."""
    sb, sa = k[0] * m / section.w_bending, k[1] * abs(axial) / section.area
    tau = k[2] * abs(torque) / section.w_torsion
    return {"bending": sb, "axial": sa, "torsion": tau, "equivalent": math.sqrt((sb + sa) ** 2 + 3 * tau * tau)}


def _runs(segments: list) -> list:
    """The segments with neighbours of the same cross-section taken together."""
    out: list = []
    for s in segments:
        if out and (out[-1]["d"], out[-1]["bore"]) == (s["d"], s["bore"]):
            out[-1] = {**out[-1], "to": s["to"]}
        else:
            out.append(s)
    return out


def _key_rows(keys: list, loads: dict, segments: list) -> tuple[list, list]:
    rows, warnings = [], []
    for k in keys:
        what = f"key {k['name']!r}"
        load = loads.get(k["load"]) if isinstance(k["load"], str) else None
        if load is None:
            raise ValueError(f"{what}: 'load' must name one of the loads ({', '.join(loads)}), got {k['load']!r}")
        torque = abs(load["torque"])
        if not torque:
            raise ValueError(f"{what}: load {load['name']!r} has no torque for a key to carry")
        b, h, t1 = (_num(k[f], f"{what}: {f!r}", 0.01, 1e4) for f in ("b", "h", "t1"))
        if t1 >= h:
            raise ValueError(f"{what}: 't1' ({t1:g}) must be less than 'h' ({h:g}): the key has to stand out of the shaft")
        form = k.get("form", "A")
        if not isinstance(form, str) or form not in KEY_ENDS:
            raise ValueError(f"{what}: 'form' must be A (round ends), B (straight ends) or AB (one round end), got {form!r}")
        count = k.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or count not in KEY_SHARE:
            raise ValueError(f"{what}: 'count' must be 1 or 2, got {count!r}")
        allow = {s: _num(k[f"p_allow_{s}"], f"{what}: 'p_allow_{s}'", 0, above=True) for s in ("shaft", "hub") if f"p_allow_{s}" in k}
        length = _num(k["length"], f"{what}: 'length'", 0, 1e5, above=True) if "length" in k else None
        if length is None and len(allow) < 2:
            raise ValueError(f"{what}: give 'length', or both 'p_allow_shaft' and 'p_allow_hub' to get the length it needs")
        x = _num(k["x"], f"{what}: 'x'") if "x" in k else load["x"]
        at = [s for s in segments if s["from"] + _SNAP < x < s["to"] - _SNAP]
        if not at:
            raise ValueError(f"{what}: x = {x:g} lies on a shoulder, an end or outside the shaft, so its shaft diameter is unclear: "
                             "give 'x', the middle of the key")
        seg, half = at[0], (length or 0.0) / 2
        if x - half < seg["from"] - _SNAP or x + half > seg["to"] + _SNAP:
            raise ValueError(f"{what}: {length:g} mm around x = {x:g} does not fit into segment {seg['name']!r} "
                             f"({seg['from']:g} to {seg['to']:g} mm)")
        d = seg["d"]
        if b >= d or t1 >= (d - seg["bore"]) / 2:
            raise ValueError(f"{what}: a keyway of {b:g} x {t1:g} mm does not fit into the shaft (diameter {d:g}, bore {seg['bore']:g})")
        ends = KEY_ENDS[form] * b
        if length is not None and length <= ends:
            raise ValueError(f"{what}: 'length' ({length:g}) leaves no bearing length beside the round ends ({ends:g} mm)")
        force, share, limit = 2 * torque / d, count * KEY_SHARE[count], KEY_MAX_LENGTH * d
        depth = {"shaft": t1, "hub": h - t1}
        row = {"name": k["name"], "load": load["name"], "x_mm": _sig(x), "d_mm": d, "torque_nm": _sig(torque / 1000), "force_n": _sig(force)}
        if count == 2:
            row["share"] = KEY_SHARE[count]
        if length is not None:
            full = length - ends
            bearing = min(full, limit)
            row["bearing_length_mm"] = _sig(bearing)
            if full > limit:
                warnings.append(f"{what}: of {full:g} mm bearing length only 1.3 x d = {limit:g} mm counts")
            for s, t in depth.items():
                p = force / (t * bearing * share)
                row[f"p_{s}_mpa"] = _sig(p)
                if s in allow:
                    row[f"{s}_ok"] = p <= allow[s] * (1 + _NOISE)
        if len(allow) == 2:
            need = max(force / (depth[s] * share * allow[s]) for s in depth)
            if need > limit * (1 + _NOISE):
                row["required_length_mm"] = None
                warnings.append(f"{what}: needs {need:.4g} mm bearing length, more than the 1.3 x d = {limit:g} mm that count: "
                                "no length is enough, take a larger shaft, a stronger hub or another connection")
            else:
                row["required_length_mm"] = _sig(need + ends)
                if length is None and (x - (need + ends) / 2 < seg["from"] - _SNAP or x + (need + ends) / 2 > seg["to"] + _SNAP):
                    warnings.append(f"{what}: the {need + ends:.4g} mm it needs do not fit around x = {x:g} into segment {seg['name']!r}")
        rows.append(row)
    return rows, warnings


def _life(b: dict, fr: float, fa: float, speed: float | None, scale: float) -> dict:
    """Basic rating life of ISO 281, 90 % reliability."""
    if "c" not in b:
        return {}
    factors = [k in b for k in ("e", "x_factor", "y_factor")]
    if fr <= _NOISE * scale and fa <= _NOISE * scale:
        return {"life_note": "carries no load, so no fatigue life follows (mind its minimum load)"}
    if fa <= _NOISE * scale:
        p = fr
    elif not all(factors):
        raise ValueError(f"bearing {b['name']!r} carries an axial force of {fa:.4g} N: its life needs 'e', 'x_factor' and 'y_factor' "
                         "from the maker's tables")
    elif fa <= b["e"] * fr:
        p = fr + b.get("y1_factor", 0.0) * fa
    else:
        p = max(fr, b["x_factor"] * fr + b["y_factor"] * fa)
    if p <= _NOISE * scale:
        raise ValueError(f"bearing {b['name']!r}: 'y_factor' ({b['y_factor']:g}) leaves no equivalent load from its {fa:.4g} N axial force")
    millions = (b["c"] / p) ** LIFE_EXPONENT[b["type"]]
    out = {"p_n": _sig(p), "l10_million_revolutions": _sig(millions)}
    if speed is not None:
        out["l10h_hours"] = _sig(millions * 1e6 / (60 * speed))
    return out


def analyze(segments: list[dict], bearings: list[dict], loads: list[dict], e_modulus: float | None = None, material: str | None = None,
            yield_strength: float | None = None, speed_rpm: float | None = None, notches: list[dict] | None = None,
            keys: list[dict] | None = None) -> dict:
    """Calculate a stepped shaft on two bearings; see the module docstring and server.shaft_calculation for the fields."""
    segs, x = [], 0.0
    for s in _items(segments, "segment", SEGMENT_KEYS, ("length", "d")):
        what = f"segment {s['name']!r}"
        length = _num(s["length"], f"{what}: 'length'", 0.001, 1e5)
        d = _num(s["d"], f"{what}: 'd'", 0, 1e4, above=True)
        if d < 0.01:
            raise ValueError(f"{what}: 'd' must be at least 0.01 mm, got {d:g}")
        bore = _num(s.get("bore", 0.0), f"{what}: 'bore'", 0)
        if bore > 0.999 * d:
            raise ValueError(f"{what}: 'bore' ({bore:g}) must be smaller than 'd' ({d:g})")
        segs.append({"name": s["name"], "from": x, "to": x + length, "d": d, "bore": bore})
        x += length
    total = x

    def place(value: object, what: str) -> float:
        pos = _num(value, f"{what}: 'x'")
        if not -_SNAP <= pos <= total + _SNAP:
            raise ValueError(f"{what}: x = {pos:g} mm is outside the shaft (0 to {total:g} mm)")
        return min(max(pos, 0.0), total)

    bears = _items(bearings, "bearing", BEARING_KEYS, ("x",))
    if len(bears) != 2:
        raise ValueError(f"exactly two bearings are needed, got {len(bears)}: one leaves the shaft loose, "
                         "with three or more the reactions depend on stiffness and alignment")
    for b in bears:
        what = f"bearing {b['name']!r}"
        b["x"] = place(b["x"], what)
        if not isinstance(b.get("locating", False), bool):
            raise ValueError(f"{what}: 'locating' must be true or false, got {b['locating']!r}")
        for field in ("c", "e", "x_factor", "y_factor", "y1_factor"):
            if field in b:
                b[field] = _num(b[field], f"{what}: {field!r}", 0, above=field in ("c", "y_factor"))
        if ("c" in b or "type" in b) and str(b.get("type")) not in LIFE_EXPONENT:
            raise ValueError(f"{what}: 'type' must be 'ball' or 'roller' for the life exponent, got {b.get('type')!r}")
        factors = [f for f in ("e", "x_factor", "y_factor") if f in b]
        if "y1_factor" in b and not factors:
            raise ValueError(f"{what}: 'y1_factor' needs 'e', 'x_factor' and 'y_factor' beside it")
        if factors and (len(factors) < 3 or "c" not in b):
            raise ValueError(f"{what}: 'e', 'x_factor' and 'y_factor' go together and with 'c', got only {', '.join(factors)}")
    bears.sort(key=lambda b: b["x"])
    if bears[1]["x"] - bears[0]["x"] < 0.001:
        raise ValueError("the two bearings must be apart")
    fixed = [b for b in bears if b.get("locating")]
    if len(fixed) > 1:
        raise ValueError("both bearings are 'locating': how they share the axial force depends on their play and preload, set exactly one")

    forces = []
    for f in _items(loads, "load", LOAD_KEYS, ("x",)):
        what = f"load {f['name']!r}"
        row = {"name": f["name"], "x": place(f["x"], what)}
        for field in ("fx", "fy", "fz"):
            row[field] = _num(f.get(field, 0.0), f"{what}: {field!r}")
        for field in ("torque", "my", "mz"):
            row[field] = 1000 * _num(f.get(field, 0.0), f"{what}: {field!r}")
        if not any(row[k] for k in ("fx", "fy", "fz", "torque", "my", "mz")):
            raise ValueError(f"{what}: give at least one force (fx, fy, fz) or moment (torque, my, mz) that is not 0")
        forces.append(row)
    torque_sum = math.fsum(f["torque"] for f in forces)
    if abs(torque_sum) > 1e-6 * max(abs(f["torque"]) for f in forces):
        raise ValueError(f"the torques do not balance: their sum is {torque_sum / 1000:.6g} N·m, it must be 0 "
                         "(a shaft at constant speed gives off what it takes in, mind the signs)")
    if any(f["fx"] for f in forces) and not fixed:
        raise ValueError("there are axial forces but no bearing is 'locating': set it for the one that takes them")

    if (e_modulus is None) == (material is None):
        raise ValueError("give exactly one of e_modulus (MPa) and material (a catalog material such as 'C45')")
    if material is not None:
        found = modulus(material)
        e_mod, e_entry = found["mpa"], found["entry"]
    else:
        e_mod, e_entry = _num(e_modulus, "e_modulus", 1.0, 1e7), None
    re = None if yield_strength is None else _num(yield_strength, "yield_strength", 0, above=True)
    speed = None if speed_rpm is None else _num(speed_rpm, "speed_rpm", 0, above=True)

    cuts = _items(notches, "notch", NOTCH_KEYS, ("x",), may_be_empty=True)
    for n in cuts:
        what = f"notch {n['name']!r}"
        n["x"] = place(n["x"], what)
        given = [k for k in ("k_bending", "k_axial", "k_torsion") if k in n]
        if not given:
            raise ValueError(f"{what}: give the factors k_bending, k_torsion, k_axial that apply")
        for k in given:
            n[k] = _num(n[k], f"{what}: {k!r}", 1.0, 100)

    # stations: shoulders first, then everything that acts or is asked for; close ones fall together
    stations = [0.0, *(s["to"] for s in segs)]
    for pos in (*(b["x"] for b in bears), *(f["x"] for f in forces), *(n["x"] for n in cuts)):
        if all(abs(pos - s) > _SNAP for s in stations):
            stations.append(pos)
    stations.sort()

    def station(pos: float) -> int:
        return min(range(len(stations)), key=lambda i: abs(stations[i] - pos))

    for item in (*bears, *forces, *cuts):
        item["x"] = stations[station(item["x"])]

    shape = [_Section(s["d"], s["bore"]) for s in segs]
    sections = []
    for a, b in zip(stations, stations[1:]):
        mid = (a + b) / 2
        sections.append(next((g for g, s in zip(shape, segs) if mid < s["to"]), shape[-1]))

    x1, x2 = bears[0]["x"], bears[1]["x"]
    i1, i2 = station(x1), station(x2)
    planes, reactions = [], []
    # x-y plane: EI y'' = sum fy (x - xi) - sum mz; x-z plane: EI z'' = sum fz (x - xi) + sum my (right-hand rule)
    for force, moment, sign in (("fy", "mz", -1.0), ("fz", "my", 1.0)):
        fs = [(f["x"], f[force]) for f in forces if f[force]]
        ms = [(f["x"], sign * f[moment]) for f in forces if f[moment]]
        r1, r2 = _plane(fs, ms, x1, x2)
        by_f: dict = {}
        by_m: dict = {}
        for pos, v in (*fs, (x1, r1), (x2, r2)):
            by_f[station(pos)] = by_f.get(station(pos), 0.0) + v
        for pos, v in ms:
            by_m[station(pos)] = by_m.get(station(pos), 0.0) + v
        reactions.append((r1, r2))
        planes.append(_bend(stations, sections, by_f, by_m, e_mod, i1, i2))

    # inner axial force (tension positive) and torque of each piece, from everything to its left
    axial_sum = math.fsum(f["fx"] for f in forces)
    pulls = [(station(f["x"]), f["fx"]) for f in forces] + [(station(b["x"]), -axial_sum) for b in fixed]
    twists = [(station(f["x"]), f["torque"]) for f in forces]
    axial = [0.0 - math.fsum(v for j, v in pulls if j <= i) for i in range(len(sections))]
    torque = [0.0 - math.fsum(v for j, v in twists if j <= i) for i in range(len(sections))]

    arm = max(total, 1.0)
    force_scale = max(abs(f[k]) for f in forces for k in ("fx", "fy", "fz"))
    moment_scale = max(force_scale * arm, *(abs(f[k]) for f in forces for k in ("torque", "my", "mz")))
    force_scale = max(force_scale, *(abs(f[k]) / (x2 - x1) for f in forces for k in ("my", "mz")))

    def clean(value: float, scale: float) -> float:
        return 0.0 if abs(value) <= _NOISE * scale else _sig(value)

    def newton(v: float) -> float:
        return clean(v, force_scale)

    def nm(v: float) -> float:
        return clean(v / 1000, moment_scale / 1000)

    axial = [0.0 if abs(v) <= _NOISE * force_scale else v for v in axial]
    torque = [0.0 if abs(v) <= _NOISE * moment_scale else v for v in torque]
    pxy, pxz = planes
    # rounding leaves traces of about 1e-16 of what the loads could do at most: bending of the whole shaft under the largest moment (1e-3 x _NOISE = 1e-12 of it counts as 0)
    tilt_scale = 1e-3 * moment_scale * math.fsum((b - a) / (e_mod * g.inertia) for a, b, g in zip(stations, stations[1:], sections))

    def mrad(v: float) -> float:
        return clean(1000 * v, 1000 * tilt_scale)

    def mm(v: float) -> float:
        return clean(v, tilt_scale * arm)

    course = []
    for i, g in enumerate(sections):
        row = {"from_mm": _sig(stations[i]), "to_mm": _sig(stations[i + 1]), "d_mm": g.d}
        if g.bore:
            row["bore_mm"] = g.bore
        row |= {"m_xy_nm": [nm(v) for v in pxy["moment"][i]], "m_xz_nm": [nm(v) for v in pxz["moment"][i]],
                "shear_n": newton(math.hypot(pxy["shear"][i], pxz["shear"][i])), "torque_nm": nm(torque[i]), "axial_n": newton(axial[i])}
        course.append(row)

    marks: dict = {}
    for group in (bears, forces, cuts):
        for item in group:
            marks.setdefault(station(item["x"]), []).append(item["name"])
    steps = {station(s["to"]): s for s, nxt in zip(segs, segs[1:]) if (s["d"], s["bore"]) != (nxt["d"], nxt["bore"])}
    for i in steps:
        marks.setdefault(i, []).append("shoulder")

    def sides(i: int) -> list:
        """(section, bending moment, axial force, torque) just left and right of a station."""
        out = []
        for piece, end in ((i - 1, 1), (i, 0)):
            if 0 <= piece < len(sections):
                m = math.hypot(pxy["moment"][piece][end], pxz["moment"][piece][end])
                out.append((sections[piece], 0.0 if m <= _NOISE * moment_scale else m, axial[piece], torque[piece]))
        return out

    rows, peak, notch_peak = [], None, None
    for i, pos in enumerate(stations):
        found = [(_stress(*side), side) for side in sides(i)]
        s, (g, m, n, t) = max(found, key=lambda pair: pair[0]["equivalent"])
        y, z = pxy["deflection"][i], pxz["deflection"][i]
        row = {"x_mm": _sig(pos), "at": marks.get(i, ["segment boundary" if 0 < i < len(stations) - 1 else "end"]), "d_mm": g.d, "m_nm": nm(m), "torque_nm": nm(t), "axial_n": newton(n),
               "sigma_bending_mpa": _sig(s["bending"]), "sigma_axial_mpa": _sig(s["axial"]), "tau_torsion_mpa": _sig(s["torsion"]),
               "sigma_equivalent_mpa": _sig(s["equivalent"]), "deflection_mm": mm(math.hypot(y, z)), "deflection_y_mm": mm(y),
               "deflection_z_mm": mm(z), "slope_mrad": mrad(math.hypot(pxy["slope"][i], pxz["slope"][i]))}
        if re is not None:
            row["safety_yield"] = _sig(re / s["equivalent"]) if s["equivalent"] else None
        if peak is None or s["equivalent"] > peak[0]:
            peak = (s["equivalent"], row)
        for c in cuts:
            if station(c["x"]) != i:
                continue
            worst = 0.0
            for g, m, n, t in sides(i):
                for field, value in (("k_bending", m), ("k_axial", n), ("k_torsion", t)):
                    if value and field not in c:
                        raise ValueError(f"notch {c['name']!r}: {field!r} is missing, but the shaft carries such a load at x = {pos:g} mm")
                k = tuple(c.get(f, 1.0) for f in ("k_bending", "k_axial", "k_torsion"))
                worst = max(worst, _stress(g, m, n, t, k)["equivalent"])
            entry = {"name": c["name"], "sigma_equivalent_mpa": _sig(worst)}
            if re is not None:
                entry["safety_yield"] = _sig(re / worst) if worst else None
            row.setdefault("notches", []).append(entry)
            if notch_peak is None or worst > notch_peak[0]:
                notch_peak = (worst, {"x_mm": _sig(pos), **entry})
        rows.append(row)

    warnings = []
    answers = []
    for k, (b, i) in enumerate(zip(bears, (i1, i2))):
        ry, rz = reactions[0][k], reactions[1][k]
        rx = -axial_sum if b.get("locating") else 0.0
        fr = math.hypot(ry, rz)
        answers.append({"name": b["name"], "x_mm": _sig(b["x"]), "locating": bool(b.get("locating")), "rx_n": newton(rx), "ry_n": newton(ry),
                        "rz_n": newton(rz), "radial_n": newton(fr), "slope_mrad": rows[i]["slope_mrad"],
                        **_life(b, fr, abs(rx), speed, force_scale)})
    dx, dy, dz = _max_deflection(stations, sections, (pxy, pxz), e_mod)
    if max(r["slope_mrad"] for r in rows) > 100:
        warnings.append("slopes above 0.1 rad: the theory of small deflections no longer holds, deflections are only indicative")
    if re is not None and peak[0] > re:
        warnings.append("the stress exceeds the yield strength: the elastic deflections no longer hold")

    out = {
        "units": "mm, N, N·m, MPa, mrad; reactions act on the shaft; m_xy bends towards +y, m_xz towards +z, linear within a piece of `course`",
        "length_mm": _sig(total),
        "e_modulus_mpa": _sig(e_mod),
        "bearings": answers,
        "max_stress": {k: peak[1][k] for k in ("x_mm", "at", "d_mm", "sigma_equivalent_mpa", "safety_yield") if k in peak[1]},
        "max_deflection": {"x_mm": _sig(dx) if mm(math.hypot(dy, dz)) else None, "mm": mm(math.hypot(dy, dz)), "y_mm": mm(dy), "z_mm": mm(dz)},
        "sections": rows,
        "course": course,
    }
    if notch_peak is not None:
        out["max_notch_stress"] = notch_peak[1]
    if e_entry:
        out["e_modulus_from"] = e_entry
    sources, knowledge, unchecked = dict(SOURCES), list(KNOWLEDGE), list(NOT_CHECKED)
    assumptions = list(ASSUMPTIONS)
    key_items = _items(keys, "key", KEY_KEYS, ("load", "b", "h", "t1"), may_be_empty=True)
    if key_items:
        out["keys"], more = _key_rows(key_items, {f["name"]: f for f in forces}, _runs(segs))
        warnings += more
        sources["keys"] = KEY_SOURCES
        knowledge += KEY_KNOWLEDGE
        unchecked.append(KEY_NOT_CHECKED)
        warnings.append("the stresses take the shaft without its keyways: add a notch with factors for the keyway where the moment is high")
    if any("c" in b for b in bears):
        sources["life"] = LIFE_SOURCES
        knowledge += LIFE_KNOWLEDGE
        unchecked.append(LIFE_NOT_CHECKED)
        assumptions.append(LIFE_ASSUMPTION)
        single = [b["name"] for b in bears if "e" in b and "y1_factor" not in b]
        if single:
            assumptions.append(SINGLE_ROW.format(", ".join(single)))
    out |= {"assumptions": assumptions, "not_checked": unchecked, "sources": sources, "knowledge": knowledge}
    if warnings:
        out["warnings"] = warnings
    return out
