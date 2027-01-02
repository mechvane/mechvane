"""Exact structured lookup over catalog tables (`tabelle`) and material properties (#523).

Read-only, pure Python, no SolidCraft access.

Two lookup modes:
1. Table lookup (`table`, `keys`, optional `columns`):
   - Matches a catalog entry carrying `tabelle` by entry id, exact standard number/part, alias or word match.
   - Ambiguous or unknown norm -> returns matching (or all) tables with their keys, never guesses.
   - Missing or conflicting keys -> prompts with options, never guesses or silently overwrites.
   - Key names are case-sensitive (`D` != `d`) and physical aliases are separated (shaft != bore != groove).
   - Missing size -> returns no value and marks nearest neighbours; NEVER interpolates or rounds.
2. Material property lookup (`material`, optional `property`):
   - Matches strictly by specific designation or material number in `geltungsbereich.werkstoff`
     (generic words like Aluminium/Edelstahl/Stahl/AISI never match; unknown alloys never fall back).
   - Verifies requested condition/temper (even when the entry lists none) and filters by named Grade/condition.
   - Always includes `zustand` and `massgrenzen` (plus `dickenbereiche` for strength properties).
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import katalog, katalog_suche

_is_number = katalog._is_number
MAX_LISTED = 100  # key values an answer lists

_NORM_EQUIVALENTS: Dict[str, str] = {
    "din1481": "ISO 8752", "iso8752": "ISO 8752", "dineniso8752": "ISO 8752",
    "din7346": "ISO 13337", "iso13337": "ISO 13337",
    "din7343": "ISO 8750", "iso8750": "ISO 8750",
    "din471": "DIN 471", "din6799": "DIN 6799",
}

_KEY_ALIASES: Dict[str, Tuple[str, ...]] = {
    "groesse": ("size", "gewinde", "gewindegroesse", "thread", "threadsize", "nenngroesse", "nennmass"),
    "festigkeitsklasse": ("klasse", "class", "propertyclass", "grade", "strengthclass", "fk"),
    "norm": ("standard",),
    "nenngroesse": ("nennmass", "size", "groesse"),
}

_GENERIC_MATERIALS = {
    "aluminium", "aluminum", "alu", "aluguss", "flugzeugaluminium", "knetlegierung", "gusslegierung",
    "edelstahl", "edelstahlrostfrei", "rostfrei", "stainless", "stainlesssteel", "nirosta", "austenit", "austenitisch",
    "stahl", "steel", "baustahl", "verguetungsstahl", "automatenstahl", "einsatzstahl", "federstahl", "werkzeugstahl",
    "carbonsteel", "mildsteel", "structuralsteel", "alloy", "legierung",
    "kupfer", "copper", "messing", "brass", "bronze", "gussbronze", "zinnbronze",
    "titan", "titanium", "gusseisen", "grauguss", "castiron", "guss",
    "kunststoff", "kunststoffe", "plastic", "plastics", "polymer", "thermoplast", "polyamid", "polyamide", "nylon",
    "aisi", "din", "en", "enaw", "enac", "engjl", "sae", "astm", "uns", "iso", "metall", "metal", "aw", "ac", "cw", "cc", "gjl",
}

_EN_GENERIC_TO_DE = {
    "aluminum": "aluminium", "stainless": "edelstahl", "stainlesssteel": "edelstahl",
    "steel": "stahl", "mildsteel": "baustahl", "structuralsteel": "baustahl",
    "copper": "kupfer", "brass": "messing", "titanium": "titan", "castiron": "gusseisen",
}

# Core material property categories: (id, aliases, title_patterns, exclude_patterns, is_strength)
_PROPERTY_SPECS: Tuple[Tuple[str, Tuple[str, ...], Tuple[str, ...], Tuple[str, ...], bool], ...] = (
    ("yield_strength",
     ("yield strength", "yield", "yield stress", "proof stress", "0.2% proof stress", "0,2% dehngrenze",
      "0.2 dehngrenze", "rp0.2", "rp0,2", "rp02", "r_p0,2", "r_p02", "reh", "r_eh",
      "streckgrenze", "dehngrenze", "streckspannung", "mindeststreckgrenze", "mindestdehngrenze", "kernstreckgrenze"),
     (r"dehngrenze\b", r"streckgrenze\b", r"streckspannung\b", r"r_?p0[.,]2", r"\breh\b"),
     (r"rp0[.,]1", r"0[.,]1%"), True),
    ("tensile_strength",
     ("tensile strength", "ultimate tensile strength", "uts", "tensile", "rm", "r_m",
      "zugfestigkeit", "mindestzugfestigkeit", "kernzugfestigkeit"),
     (r"zugfestigkeit\b",), (r"scherfestigkeit\b",), True),
    ("elastic_modulus",
     ("youngs modulus", "young's modulus", "young modulus", "elastic modulus", "modulus of elasticity",
      "e-modulus", "e modulus", "e-modul", "e modul", "emodul", "elastizitaetsmodul", "elastizitätsmodul"),
     (r"elastizitaetsmodul",), (), False),
    ("shear_modulus",
     ("shear modulus", "schubmodul", "g-modul", "g modul", "g-modulus", "g modulus", "gleitmodul"),
     (r"schubmodul", r"gleitmodul"), (), False),
    ("poisson_ratio",
     ("poisson's ratio", "poissons ratio", "poisson ratio", "poisson", "querkontraktionszahl", "querkontraktion", "poissonzahl", "nu"),
     (r"querkontraktionszahl",), (), False),
    ("density", ("density", "dichte", "rho"), (r"\bdichte\b",), (), False),
    ("elongation",
     ("elongation", "elongation at break", "fracture elongation", "bruchdehnung", "dehnung", "a5", "a50"),
     (r"bruchdehnung",), (), False),
    ("hardness",
     ("hardness", "haerte", "härte", "brinell", "brinellhaerte", "brinellhärte", "vickers", "vickershaerte",
      "vickershärte", "shore", "hbw", "hb", "hv", "hrc", "rockwell", "rockwellhaerte", "randhaerte", "oberflaechenhaerte",
      "surface hardness"),
     (r"haerte\b",), (r"haertetemperatur", r"haertungstiefe"), False),
    ("shear_strength", ("shear strength", "scherfestigkeit", "tau_b", "taub"), (r"scherfestigkeit",), (), True),
    ("thermal_conductivity",
     ("thermal conductivity", "waermeleitfaehigkeit", "wärmeleitfähigkeit", "lambda"),
     (r"waermeleitfaehigkeit",), (), False),
    ("thermal_expansion",
     ("thermal expansion", "cte", "coefficient of thermal expansion", "waermeausdehnung", "wärmeausdehnung",
      "waermeausdehnungskoeffizient", "wärmeausdehnungskoeffizient"),
     (r"waermeausdehnung",), (), False),
)

# A hardness question that names a scale only accepts values whose unit is on that scale
_HARDNESS_SCALES: Dict[str, Tuple[str, ...]] = {
    "hrc": ("hrc", "rockwell"), "hv": ("hv", "vickers"), "hb": ("hb", "brinell"), "shore": ("shore",),
}

_STD_BODY = r"(?:din|en|iso|vdi|bs|astm|sae)"
_STD_REF_RE = re.compile(
    rf"\b((?:{_STD_BODY}(?:[\s\-]+|(?=\d)))+)(\d+)(?:\s*(?:-|teil\s+|blatt\s+|part\s+)\s*(\d+))?\b",
    re.I,
)
_TEMPER_PLUS_RE = re.compile(r"^(.*?)[\s\-]*(\+[a-z]{1,3})$", re.I)
_TEMPER_SEP_RE = re.compile(r"^(.*?)[\s\-]+((?:grade\s+\d+(?:\s+eli)?|t\d{1,3}|h\d{2,3}|f\d{2}|r\d{3}|o))$", re.I)
_TEMPER_GLUED_RE = re.compile(r"^(.*?\d)((?:t\d{1,3}|h\d{2,3}))$", re.I)


def _norm_text(text: str) -> str:
    t = text.strip().lower().replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return re.sub(r"\s+", " ", t)


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _norm_text(text))


def _compact_keep_dot(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "", _norm_text(text))


def _fmt_range(rng: Dict[str, Any], unit: str = "") -> str:
    parts = []
    if "ueber" in rng:
        parts.append(f"über {float(rng['ueber']):g}")
    elif "ab" in rng:
        parts.append(f"ab {float(rng['ab']):g}")
    if "bis" in rng:
        parts.append(f"bis {float(rng['bis']):g}")
    elif "unter" in rng:
        parts.append(f"unter {float(rng['unter']):g}")
    text = " ".join(parts)
    return f"{text} {unit}".strip() if unit else text


def _range_bounds(rng: Dict[str, Any]) -> Tuple[float, bool, float, bool]:
    lo = float(rng["ab"]) if "ab" in rng else (float(rng["ueber"]) if "ueber" in rng else -math.inf)
    hi = float(rng["bis"]) if "bis" in rng else (float(rng["unter"]) if "unter" in rng else math.inf)
    return lo, ("ab" in rng), hi, ("bis" in rng)


def _in_range(x: float, rng: Dict[str, Any]) -> bool:
    lo, lo_inc, hi, hi_inc = _range_bounds(rng)
    return (x >= lo if lo_inc else x > lo) and (x <= hi if hi_inc else x < hi)


def _parse_numeric_input(raw: Any, expected_unit: str) -> Tuple[Optional[float], Optional[str]]:
    """Parse a numeric key value, allowing an optional matching unit (never converting mismatched units)."""
    if _is_number(raw):
        val = float(raw)
        return (val, None) if math.isfinite(val) else (None, f"invalid number {raw!r}")
    if not isinstance(raw, str):
        return None, f"expected a number, got {type(raw).__name__}"
    m = re.fullmatch(r"([+-]?\d+(?:[.,]\d+)?)\s*([a-zA-Z°%µμ/]*)", raw.strip())
    if not m:
        return None, f"cannot parse numeric key value {raw!r}"
    unit, exp = m.group(2).strip().lower(), expected_unit.strip().lower()
    if unit and exp and unit != exp:
        return None, f"unit mismatch: got {unit!r}, table expects {expected_unit!r}"
    if unit and not exp:
        return None, f"unexpected unit {unit!r} for unitless key"
    val = float(m.group(1).replace(",", "."))
    return (val, None) if math.isfinite(val) else (None, "invalid number: too large")


def _norm_exact_str(val: Any, col: str) -> str:
    if _is_number(val):
        return f"{float(val):g}"
    s = re.sub(r"\s+", " ", str(val).strip())
    if col == "norm":
        c = _compact(s)
        if c in _NORM_EQUIVALENTS:
            return _NORM_EQUIVALENTS[c]
    m = re.fullmatch(r"[mM]\s*(\d+(?:[.,]\d+)?)", s)
    if m:
        return "M" + m.group(1).replace(",", ".")
    if re.fullmatch(r"\d+,\d+", s):
        return s.replace(",", ".")
    return s


def _sort_key_for_exact(val: Any) -> Tuple[int, float, str]:
    if _is_number(val):
        return (0, float(val), "")
    s = str(val).strip()
    m_thread = re.fullmatch(r"[mM]\s*(\d+(?:[.,]\d+)?)", s)
    if m_thread:
        return (1, float(m_thread.group(1).replace(",", ".")), s.upper())
    m_num = re.fullmatch(r"(\d+(?:[.,]\d+)?)", s)
    if m_num:
        return (0, float(m_num.group(1).replace(",", ".")), s)
    return (2, 0.0, s.lower())


def _head(entry: Dict[str, Any]) -> Dict[str, Any]:
    tab = entry["tabelle"]
    return {"entry_id": entry["id"], "norm": tab["norm"], **({"kurzname": tab["kurzname"]} if tab.get("kurzname") else {}),
            **({"privat": True} if entry.get("_privat") else {})}


def _first(values: List[Any]) -> List[Any]:
    """A table of the user may have thousands of rows: an answer lists the first MAX_LISTED of them and says how many there are."""
    return values if len(values) <= MAX_LISTED else [*values[:MAX_LISTED], f"… ({len(values)})"]


def _table_summary(entry: Dict[str, Any], brief: bool = False) -> Dict[str, Any]:
    tab = entry["tabelle"]
    out: Dict[str, Any] = _head(entry)
    if brief:
        out["schluessel"] = [s["spalte"] for s in tab["schluessel"]]
    else:
        out["schluessel"] = [{k: s[k] for k in ("spalte", "name", "einheit", "art")} for s in tab["schluessel"]]
        out["spalten"] = [c["spalte"] for c in tab["spalten"]]
    return out


def _resolve_columns(tab: Dict[str, Any], requested: Sequence[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    spalten = tab["spalten"]
    matched: List[Dict[str, Any]] = []
    seen: set = set()
    unknown: List[str] = []
    for raw in requested:
        q = str(raw).strip()
        if not q:
            continue
        q_low, q_comp = q.lower(), _compact(q)
        hit = next((c for c in spalten if c["spalte"] == q), None)
        if hit is None:
            hit = next((c for c in spalten if c["spalte"].lower() == q_low), None)
        if hit is None:
            hit = next((c for c in spalten if _compact(c["spalte"]) == q_comp or _compact(c["name"]) == q_comp), None)
        if hit is None and len(q_comp) >= 3:
            cands = [c for c in spalten if q_comp in _compact(c["name"])]
            if len(cands) == 1:
                hit = cands[0]
        if hit is None:
            unknown.append(q)
        elif hit["spalte"] not in seen:
            seen.add(hit["spalte"])
            matched.append(hit)
    return matched, unknown


def _table_has_all_columns(entry: Dict[str, Any], requested: Optional[Sequence[str]]) -> bool:
    if not requested:
        return True
    matched, unknown = _resolve_columns(entry["tabelle"], requested)
    return bool(matched) and not unknown


def _extract_std_refs(text: str) -> Tuple[List[Tuple[Tuple[str, ...], str, Optional[str]]], str]:
    """Extract standard references `(bodies, number, part)` and return `(refs, remaining_text)`."""
    norm = _norm_text(text)
    refs: List[Tuple[Tuple[str, ...], str, Optional[str]]] = []
    rest = norm
    for m in _STD_REF_RE.finditer(norm):
        bodies = tuple(re.findall(r"[a-z]+", m.group(1).lower()))
        refs.append((bodies, m.group(2), m.group(3)))
    rest = _STD_REF_RE.sub(" ", norm)
    return refs, rest


def _std_ref_matches(q_ref: Tuple[Tuple[str, ...], str, Optional[str]],
                     t_ref: Tuple[Tuple[str, ...], str, Optional[str]]) -> bool:
    q_bodies, q_num, q_part = q_ref
    t_bodies, t_num, t_part = t_ref
    if q_num != t_num or not (set(q_bodies) <= set(t_bodies) or set(t_bodies) <= set(q_bodies)):
        return False
    if q_part is not None:
        return t_part == q_part
    return True


def _word_tokens(text: str) -> List[str]:
    """Words and numbers; a decimal ("0,12") and a number glued to letters ("m12") each stay one token."""
    return [x.replace(",", ".") for x in re.findall(r"[a-z]*\d+(?:[.,]\d+)?|[a-z]+", _norm_text(text))]


def _tokens_present(q_tokens: List[str], hay_tokens: List[str]) -> bool:
    """Every query word is in the table's words: equal, the start of one, or one with a German ending.

    A longer query word is another thing ("Kopfschraube" is no "Kopf", "Wellendichtring" no "Wellen").
    """
    hay_set = set(hay_tokens)
    for qt in q_tokens:
        if qt in hay_set:
            continue
        if not qt.isalpha() or len(qt) < 4:
            return False
        if not any(ht.startswith(qt) or any(qt == ht + end for end in ("e", "n", "en", "s", "es"))
                   for ht in hay_set if ht.isalpha() and len(ht) >= 4):
            return False
    return True


def _entry_std_refs(entry: Dict[str, Any]) -> List[Tuple[Tuple[str, ...], str, Optional[str]]]:
    tab = entry["tabelle"]
    sources = [tab["norm"]] + list(tab.get("alias") or [])
    if any(s["spalte"] == "norm" for s in tab["schluessel"]):
        sources.extend(sorted({str(r.get("norm", "")) for r in tab["zeilen"] if r.get("norm")}))
    refs: List[Tuple[Tuple[str, ...], str, Optional[str]]] = []
    for s in sources:
        refs.extend(_extract_std_refs(s)[0])
    return refs


def _match_tables(query: str, table_entries: List[Dict[str, Any]],
                  columns: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """Find catalog entries with `tabelle` matching `query` by exact id, strict standard number/part, or whole-word match."""
    q_raw = query.strip()
    if not q_raw:
        return []
    q_low, q_comp = q_raw.lower(), _compact(q_raw)

    # 1. Exact entry id
    exact_id = [e for e in table_entries if e["id"].lower() == q_low]
    if exact_id:
        return exact_id

    q_refs, q_rest = _extract_std_refs(q_raw)
    rest_tokens = _word_tokens(q_rest)

    # 2. Exact single-norm match (only when query has no extra qualifiers and matches norm exactly)
    exact_norm = [e for e in table_entries if _compact(e["tabelle"]["norm"]) == q_comp]

    # 3. Strict standard-reference + remaining-word match, or pure whole-token match (no number substrings!)
    matched: List[Dict[str, Any]] = []
    for e in table_entries:
        tab = e["tabelle"]
        hay_str = " ".join([e["id"].replace("_", " "), tab["norm"], tab.get("kurzname", ""), " ".join(tab.get("alias") or [])])
        hay_tokens = _word_tokens(hay_str)
        if q_refs:
            t_refs = _entry_std_refs(e)
            if not all(any(_std_ref_matches(qr, tr) for tr in t_refs) for qr in q_refs):
                continue
            if rest_tokens and not _tokens_present(rest_tokens, hay_tokens):
                continue
            matched.append(e)
        else:
            q_tokens = _word_tokens(q_raw)
            if q_tokens and _tokens_present(q_tokens, hay_tokens):
                matched.append(e)

    # Prefer exact single-norm match unless requested columns point to another matched table (e.g. DIN 471 + n_abl)
    if exact_norm:
        if columns:
            if not any(_table_has_all_columns(e, columns) for e in exact_norm):
                col_hits = [e for e in matched if _table_has_all_columns(e, columns)]
                if len(col_hits) == 1:
                    return col_hits
            else:
                narrowed = [e for e in exact_norm if _table_has_all_columns(e, columns)]
                if len(narrowed) == 1:
                    return narrowed
        return exact_norm

    if len(matched) > 1 and columns:
        narrowed = [e for e in matched if _table_has_all_columns(e, columns)]
        if len(narrowed) == 1:
            return narrowed
    return matched


def _resolve_key_name(raw_key: str, key_defs: List[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str]]:
    """Map caller key name to `schluessel[].spalte` (case-sensitive for symbols; strictly separates shaft/bore/groove)."""
    raw_s = raw_key.strip()
    k_comp = _compact(raw_s)
    for s in key_defs:
        if raw_s == s["spalte"]:
            return s["spalte"], None
    for s in key_defs:
        if raw_s == s["name"].strip():
            return s["spalte"], None
    for s in key_defs:
        if raw_s.lower() == s["spalte"].lower():
            if re.fullmatch(r"[a-z_]{4,}", s["spalte"]):  # a word ("norm"), not a symbol: D and d are two sizes, Norm and norm are not
                return s["spalte"], None
            return None, (
                f"{raw_s!r} unterscheidet sich nur in der Groß-/Kleinschreibung von Schlüssel "
                f"{s['spalte']!r} ({s['name']}) und wird nicht still gleichgesetzt"
            )
    for s in key_defs:
        if _compact(s["name"]) == k_comp:
            return s["spalte"], None
    for canonical, aliases in _KEY_ALIASES.items():
        if k_comp in aliases or k_comp == canonical:
            for s in key_defs:
                if s["spalte"] == canonical:
                    return s["spalte"], None
    if k_comp in ("wellendurchmesser", "shaftdiameter"):
        cands = [s["spalte"] for s in key_defs if "wellendurchmesser" in _norm_text(s["name"])]
    elif k_comp in ("bohrungsdurchmesser", "borediameter"):
        cands = [s["spalte"] for s in key_defs if "bohrungsdurchmesser" in _norm_text(s["name"])]
    elif k_comp in ("nutdurchmesser", "groovediameter"):
        cands = [s["spalte"] for s in key_defs if "nutdurchmesser" in _norm_text(s["name"])]
    elif k_comp in ("innendurchmesser", "minordiameter"):
        cands = [s["spalte"] for s in key_defs if "innendurchmesser" in _norm_text(s["name"])]
    elif k_comp in ("durchmesser", "diameter", "nenndurchmesser", "nominaldiameter"):
        cands = [
            s["spalte"] for s in key_defs
            if s["spalte"] in ("d", "d1")
            and "durchmesser" in _norm_text(s["name"])
            and "nutdurchmesser" not in _norm_text(s["name"])
            and "innendurchmesser" not in _norm_text(s["name"])  # a splined shaft has two diameters
        ]
    else:
        cands = []
    return (cands[0], None) if len(cands) == 1 else (None, None)


def _auto_bind_norm_key(table_query: str, tab: Dict[str, Any], bound: Dict[str, Any]) -> None:
    if "norm" in bound or not any(s["spalte"] == "norm" for s in tab["schluessel"]):
        return
    row_norms = sorted({str(r["norm"]) for r in tab["zeilen"] if "norm" in r})
    q_refs, _ = _extract_std_refs(table_query)
    if len(q_refs) == 1:
        eq = _NORM_EQUIVALENTS.get(_compact("".join(q_refs[0][0]) + q_refs[0][1]))
        if eq and eq in row_norms:
            bound["norm"] = eq
            return
        matches = [
            rn for rn in row_norms
            if any(_std_ref_matches(q_refs[0], tr) for tr in _extract_std_refs(rn)[0])
        ]
        if len(matches) == 1:
            bound["norm"] = matches[0]


def _key_matches_row(kdef: Dict[str, Any], parsed_val: Any, row_val: Any) -> bool:
    if kdef["art"] == "bereich":
        return _in_range(float(parsed_val), row_val)
    if _is_number(row_val):
        return _is_number(parsed_val) and abs(float(parsed_val) - float(row_val)) <= 1e-12
    return _norm_exact_str(parsed_val, kdef["spalte"]).lower() == _norm_exact_str(row_val, kdef["spalte"]).lower()


def _format_row(tab: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    key_units = {s["spalte"]: s.get("einheit", "") for s in tab["schluessel"]}
    out: Dict[str, Any] = {}
    for k, v in row.items():
        if k == "hinweis":
            continue
        out[k] = {**v, "text": _fmt_range(v, key_units.get(k, ""))} if isinstance(v, dict) else v
    return out


def _neighbours_for_key(kdef: Dict[str, Any], parsed_val: Any, candidate_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    col, unit = kdef["spalte"], kdef.get("einheit", "")
    if kdef["art"] == "bereich":
        x = float(parsed_val)
        below = [r[col] for r in candidate_rows if _range_bounds(r[col])[2] < x or (_range_bounds(r[col])[2] == x and not _range_bounds(r[col])[3])]
        above = [r[col] for r in candidate_rows if _range_bounds(r[col])[0] > x or (_range_bounds(r[col])[0] == x and not _range_bounds(r[col])[1])]
        out: Dict[str, Any] = {}
        if below:
            best_lo = max(below, key=lambda rng: _range_bounds(rng)[2])
            out["kleiner"] = {col: best_lo, "text": _fmt_range(best_lo, unit)}
        if above:
            best_hi = min(above, key=lambda rng: _range_bounds(rng)[0])
            out["groesser"] = {col: best_hi, "text": _fmt_range(best_hi, unit)}
        return out

    distinct, seen = [], set()
    for r in candidate_rows:
        rv = r[col]
        sig = ("n", float(rv)) if _is_number(rv) else ("s", str(rv).lower())
        if sig not in seen:
            seen.add(sig)
            distinct.append(rv)
    target_sk = _sort_key_for_exact(parsed_val)
    comparable = [v for v in distinct if _sort_key_for_exact(v)[0] == target_sk[0] and target_sk[0] in (0, 1)]
    out = {}
    if comparable:
        below_vals = [v for v in comparable if _sort_key_for_exact(v)[1] < target_sk[1]]
        above_vals = [v for v in comparable if _sort_key_for_exact(v)[1] > target_sk[1]]
        if below_vals:
            v = max(below_vals, key=lambda x: _sort_key_for_exact(x)[1])
            out["kleiner"] = {col: v, **({"einheit": unit} if unit else {})}
        if above_vals:
            v = min(above_vals, key=lambda x: _sort_key_for_exact(x)[1])
            out["groesser"] = {col: v, **({"einheit": unit} if unit else {})}
    else:
        out["vorhandene_werte"] = _first(sorted(distinct, key=_sort_key_for_exact))
    return out


def _lookup_table(
    table: str,
    keys: Optional[Dict[str, Any]],
    columns: Optional[Sequence[str]],
    entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    table_entries = [e for e in entries if isinstance(e.get("tabelle"), dict)]
    raw_cols = [columns] if isinstance(columns, str) else list(columns or [])
    col_list = [str(c).strip() for c in raw_cols if c is not None and str(c).strip()]

    matched_tables = _match_tables(table, table_entries, columns=col_list or None)
    if not matched_tables:
        return {
            "status": "unknown_table", "gesucht": table,
            "hinweis": f"Keine Tabelle zu {table!r} gefunden. Verfügbare Tabellen mit ihren Schlüsseln:",
            "tabellen": [_table_summary(e, brief=True) for e in table_entries],
        }
    if len(matched_tables) > 1:
        return {
            "status": "ambiguous_table", "gesucht": table,
            "hinweis": f"{table!r} passt auf {len(matched_tables)} Tabellen. Bitte eindeutige Norm, Kurzname oder entry_id angeben:",
            "tabellen": [_table_summary(e) for e in matched_tables],
        }

    entry = matched_tables[0]
    tab = entry["tabelle"]
    key_defs = tab["schluessel"]
    key_by_col = {s["spalte"]: s for s in key_defs}
    head = _head(entry)

    if col_list:
        selected_cols, unknown_cols = _resolve_columns(tab, col_list)
        if unknown_cols:
            return {
                "status": "unknown_column", **head, "unbekannte_spalten": unknown_cols,
                "hinweis": f"Unbekannte Spalte(n): {', '.join(unknown_cols)}. Verfügbare Wertspalten dieser Tabelle:",
                "vorhandene_spalten": [{k: c[k] for k in ("spalte", "name", "einheit")} for c in tab["spalten"]],
            }
    else:
        selected_cols = list(tab["spalten"])

    raw_keys = keys if isinstance(keys, dict) else {}
    bound_sources: Dict[str, List[Tuple[str, Any]]] = {}
    unknown_keys, key_reasons = [], []
    for k, v in raw_keys.items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        col, reason = _resolve_key_name(str(k), key_defs)
        if col is None:
            unknown_keys.append(str(k))
            if reason:
                key_reasons.append(reason)
        else:
            bound_sources.setdefault(col, []).append((str(k), v))

    if unknown_keys:
        detail = (" " + "; ".join(key_reasons) + ".") if key_reasons else ""
        return {
            "status": "unknown_key", **head, "unbekannte_schluessel": unknown_keys,
            "hinweis": f"Unbekannte(r) Schlüssel: {', '.join(unknown_keys)}.{detail} Erwartete Schlüsselspalten dieser Tabelle:",
            "erwartete_schluessel": [{k: s[k] for k in ("spalte", "name", "einheit", "art")} for s in key_defs],
        }

    # Parse all provided values and reject conflicting aliases targeting the same key column
    parsed: Dict[str, Any] = {}
    conflicts: Dict[str, Dict[str, Any]] = {}
    for col, items in bound_sources.items():
        kdef = key_by_col[col]
        sample_vals = [r[col] for r in tab["zeilen"] if col in r]
        expects_num = kdef["art"] == "bereich" or (sample_vals and all(_is_number(x) for x in sample_vals))
        parsed_items: List[Tuple[str, Any, Any]] = []
        for orig_k, raw_val in items:
            if expects_num:
                num_val, err = _parse_numeric_input(raw_val, kdef.get("einheit", ""))
                if err is not None:
                    return {"status": "invalid_key", **head, "schluessel": col, "hinweis": f"Ungültiger Schlüsselwert für {col!r}: {err}."}
                parsed_items.append((orig_k, raw_val, num_val))
            else:
                parsed_items.append((orig_k, raw_val, _norm_exact_str(raw_val, col)))
        first_val = parsed_items[0][2]
        if any((abs(float(pv) - float(first_val)) > 1e-12) if expects_num else (str(pv).lower() != str(first_val).lower())
               for _, _, pv in parsed_items[1:]):
            conflicts[col] = {ok_name: rv for ok_name, rv, _ in parsed_items}
        else:
            parsed[col] = first_val

    if conflicts:
        desc = "; ".join(f"{c}: {vals}" for c, vals in conflicts.items())
        return {
            "status": "conflicting_keys", **head, "konflikte": conflicts,
            "hinweis": f"Widersprüchliche Angaben für denselben Schlüssel ({desc}). Bitte eindeutig angeben.",
        }

    _auto_bind_norm_key(table, tab, parsed)

    missing_key_defs = [s for s in key_defs if s["spalte"] not in parsed]
    if missing_key_defs:
        filtered_rows = [r for r in tab["zeilen"] if all(_key_matches_row(key_by_col[c], v, r[c]) for c, v in parsed.items())]
        if parsed and not filtered_rows:
            unmatched_col = next(
                (c for c, v in parsed.items() if not any(_key_matches_row(key_by_col[c], v, r[c]) for r in tab["zeilen"])),
                next(iter(parsed)),
            )
            return {
                "status": "not_found", **head, "gesuchte_schluessel": parsed,
                "hinweis": (
                    f"Keine Tabellenzeile für {unmatched_col} = {parsed[unmatched_col]!r} vorhanden "
                    f"(zusätzlich fehlt: {', '.join(s['spalte'] for s in missing_key_defs)}). "
                    "Nachbargrößen dienen nur zur Orientierung — nie interpolieren oder runden."
                ),
                "nachbarn": _neighbours_for_key(key_by_col[unmatched_col], parsed[unmatched_col], tab["zeilen"]),
                "geltungsbereich": katalog_suche._scope(entry),
            }
        pool = filtered_rows or tab["zeilen"]
        fehlende = []
        for s in missing_key_defs:
            col = s["spalte"]
            vals = (list(dict.fromkeys(_fmt_range(r[col], s.get("einheit", "")) for r in pool))
                    if s["art"] == "bereich" else sorted(list({r[col] for r in pool}), key=_sort_key_for_exact))
            fehlende.append({**{k: s[k] for k in ("spalte", "name", "einheit", "art")}, "moegliche_werte": _first(vals)})
        missing_names = ", ".join(f"{x['spalte']} ({x['name']})" for x in fehlende)
        return {
            "status": "missing_keys", **head, "angegebene_schluessel": parsed,
            "hinweis": f"Fehlende(r) Schlüssel: {missing_names}. Bitte angeben (es wird kein Wert automatisch ausgewählt).",
            "fehlende_schluessel": fehlende,
        }

    hits = [r for r in tab["zeilen"] if all(_key_matches_row(key_by_col[c], parsed[c], r[c]) for c in key_by_col)]
    if not hits:
        nachbarn: Dict[str, Any] = {}
        for s in key_defs:
            col = s["spalte"]
            pool = [r for r in tab["zeilen"]
                    if all(_key_matches_row(key_by_col[oc], parsed[oc], r[oc]) for oc in key_by_col if oc != col)] or tab["zeilen"]
            if not any(_key_matches_row(s, parsed[col], r[col]) for r in pool):
                nachbarn[col] = _neighbours_for_key(s, parsed[col], pool)
        key_desc = ", ".join(f"{c} = {parsed[c]}{(' ' + key_by_col[c]['einheit']) if key_by_col[c].get('einheit') else ''}" for c in key_by_col)
        src = katalog_suche._source(entry)
        return {
            "status": "not_found", **head, "gesuchte_schluessel": parsed,
            "hinweis": (f"Größe nicht in der Tabelle ({key_desc}). Kein Wert zurückgegeben. "
                        "Die aufgeführten Nachbargrößen sind ausdrücklich Nachbarn, nicht die gefragte Größe — nie interpolieren oder runden."),
            "nachbarn": next(iter(nachbarn.values())) if len(nachbarn) == 1 else nachbarn,
            "geltungsbereich": katalog_suche._scope(entry),
            **({"quelle": src} if src else {}),
        }

    row = hits[0]
    werte_out, missing_in_row = {}, []
    for cdef in selected_cols:
        col = cdef["spalte"]
        if col not in row:
            if col_list:
                missing_in_row.append(col)
            continue
        v = row[col]
        werte_out[col] = {"name": cdef["name"], "einheit": cdef["einheit"], ("bereich" if isinstance(v, list) else "wert"): v}

    out: Dict[str, Any] = {
        "status": "ok" if werte_out else "no_value", **head, "werte": werte_out, "zeile": _format_row(tab, row),
        "geltungsbereich": katalog_suche._scope(entry), "pruefstatus": entry.get("pruefstatus"),
    }
    if entry.get("ausnahmen"):
        out["ausnahmen"] = entry["ausnahmen"]
    notes = ([row["hinweis"]] if row.get("hinweis") else [])
    if missing_in_row:
        out["fehlende_spalten_in_zeile"] = missing_in_row
        notes.append(f"Für diese Zeile sind im Katalog keine Werte für {', '.join(missing_in_row)} hinterlegt.")
    if notes:
        out["hinweis"] = " ".join(notes)
    src = katalog_suche._source(entry)
    if src:
        out["quelle"] = src
    return out


# ---------------------------------------------------------------- material lookup

def _material_entries(entries: List[Dict[str, Any]], areas_map: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    if areas_map is None:
        areas_map = katalog_suche.areas()
    by_area = [e for e in entries if e.get("_area") == "werkstoffe" or areas_map.get(e.get("id", "")) == "werkstoffe"]
    return by_area or [e for e in entries if (e.get("geltungsbereich") or {}).get("werkstoff") and not e.get("tabelle")]


def _specific_designations(entry: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in (entry.get("geltungsbereich") or {}).get("werkstoff") or []:
        c = _compact(raw)
        if not c or c in _GENERIC_MATERIALS:
            continue
        out[c] = raw
        c_dot = _compact_keep_dot(raw)
        if c_dot and c_dot != c:
            out[c_dot] = raw
        m_en = re.fullmatch(r"en\s*(aw|ac)[\s\-]*(\d{4,5})", _norm_text(raw))
        if m_en:
            prefix, code = m_en.group(1), m_en.group(2)
            out[code] = out[prefix + code] = out["al" + code] = raw
        m_aisi = re.fullmatch(r"aisi\s*(\d{3}[a-z]{0,2})", _norm_text(raw))
        if m_aisi:
            out[m_aisi.group(1)] = raw
        m_gjl = re.fullmatch(r"en[\s\-]*(gj[ls][\s\-]*\d+)", _norm_text(raw))
        if m_gjl:
            out[_compact(m_gjl.group(1))] = raw
    return out


def _named_designations(query: str, entries: List[Dict[str, Any]]) -> List[str]:
    """Known designations standing as a word of their own in `query` ("Edelstahl 1.4301"), as the catalog writes them."""
    if query.endswith("+"):
        return []
    words = {re.sub(r"^aa(?=\d{4})", "", _compact(w)) for w in re.split(r"[\s()/,;]+", query)}
    out: List[str] = []
    for e in entries:
        for key, raw in _specific_designations(e).items():
            if len(key) >= 4 and key in words and raw not in out:
                out.append(raw)
    return out


def _material_summary(entry: Dict[str, Any], brief: bool = False) -> Dict[str, Any]:
    gb = entry.get("geltungsbereich") or {}
    ws = list(gb.get("werkstoff") or [])
    fk = list(gb.get("festigkeitsklasse") or [])
    if brief:
        specific = [w for w in ws if _compact(w) not in _GENERIC_MATERIALS]
        return {"entry_id": entry["id"], "werkstoff": (specific or ws)[:2]}
    return {"entry_id": entry["id"], "werkstoff": ws, "zustand": fk, "massgrenzen": list(gb.get("groesse") or [])}


def _split_material_temper(query: str) -> Tuple[str, Optional[str]]:
    """Separate a trailing temper/condition/grade token (supports '6082 T6', '6082T6', 'S355J2+N', 'Ti-6Al-4V Grade 5')."""
    q = query.strip()
    for pat in (_TEMPER_PLUS_RE, _TEMPER_SEP_RE, _TEMPER_GLUED_RE):
        m = pat.match(q)
        if not m:
            continue
        base, temper = m.group(1).strip(), m.group(2).strip()
        if base and _compact(base) not in ("en", "enaw", "enac", "aisi", "din", "sae", "pa", "tpu", "cu", "al"):
            return base, temper
    return q, None


def _matched_condition(entry: Dict[str, Any], temper: str) -> Optional[str]:
    t_comp = _compact(temper)
    for fk in (entry.get("geltungsbereich") or {}).get("festigkeitsklasse") or []:
        if _compact(fk) == t_comp:
            return fk
    return None


def _detect_named_condition(query: str, entry: Dict[str, Any]) -> Optional[str]:
    """Detect when a query explicitly names one of the entry's conditions/grades (e.g. 'Titan Grade 23 ELI')."""
    q_norm = _norm_text(query)
    fks = (entry.get("geltungsbereich") or {}).get("festigkeitsklasse") or []
    hits = [fk for fk in fks if re.search(rf"(?<![a-z0-9]){re.escape(_norm_text(fk))}(?![a-z0-9])", q_norm)]
    return max(hits, key=len) if hits else None


def _names_condition(w: Dict[str, Any], condition: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(_norm_text(condition))}(?![a-z0-9])", _norm_text(str(w.get("name", "")))))


def _filter_werte_by_condition(werte: List[Dict[str, Any]], entry: Dict[str, Any], chosen_cond: Optional[str]) -> List[Dict[str, Any]]:
    """When the caller named a specific grade/condition (e.g. Grade 23 ELI or +C), drop rows tagged for other conditions."""
    if not chosen_cond:
        return werte
    fks = (entry.get("geltungsbereich") or {}).get("festigkeitsklasse") or []
    if len(fks) < 2:
        return werte
    chosen_norm = _norm_text(chosen_cond)
    other_norms = [_norm_text(fk) for fk in fks if _norm_text(fk) != chosen_norm]
    filtered = []
    for w in werte:
        wn = _norm_text(str(w.get("name", "")))
        mentions_chosen = bool(re.search(rf"(?<![a-z0-9]){re.escape(chosen_norm)}(?![a-z0-9])", wn))
        mentions_other = any(re.search(rf"(?<![a-z0-9]){re.escape(o)}(?![a-z0-9])", wn) for o in other_norms)
        if mentions_chosen or not mentions_other:
            filtered.append(w)
    return filtered


def _match_material_property(prop_query: str, werte: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    q_norm, q_comp = _norm_text(prop_query), _compact(prop_query)
    q_clean = re.sub(r"[^a-z0-9.,%+/\-\s]", "", q_norm).strip()

    for cat_id, aliases, patterns, excludes, is_strength in _PROPERTY_SPECS:
        if not any(q_clean == _norm_text(a) or q_comp == _compact(a) for a in aliases):
            continue
        hits = []
        for w in werte:
            raw_name = str(w.get("name", ""))
            title = _norm_text(raw_name.split("(", 1)[0])
            full = _norm_text(raw_name)
            if any(re.search(ex, title) or re.search(ex, full) for ex in excludes):
                continue
            if any(re.search(pat, title) for pat in patterns):
                if cat_id == "hardness":
                    unit_n = _norm_text(str(w.get("einheit", "")))
                    scale = next((s for s, words in _HARDNESS_SCALES.items() if any(x in q_norm for x in words)), None)
                    if scale and not unit_n.startswith(scale):
                        continue
                    if any(x in q_norm for x in ("rand", "oberflaeche", "surface")) and not any(x in title for x in ("rand", "oberflaeche")):
                        continue
                hits.append(w)
        return hits, is_strength

    # Exact match only against a property's own full name or title (never loose word/substring matches like "min")
    hits = [
        w for w in werte
        if q_comp and (_compact(str(w.get("name", ""))) == q_comp or _compact(str(w.get("name", "")).split("(", 1)[0]) == q_comp)
    ]
    return hits, any(k in q_norm for k in ("festigkeit", "grenze", "strength", "yield", "tensile"))


def _format_material_wert(w: Dict[str, Any]) -> Dict[str, Any]:
    item: Dict[str, Any] = {"name": w["name"], "einheit": w.get("einheit", "")}
    if "wert" in w:
        item["wert"] = w["wert"]
    if "bereich" in w:
        item["bereich"] = w["bereich"]
    return item


def _lookup_material(
    material: str,
    prop: Optional[str],
    entries: List[Dict[str, Any]],
    areas_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    mat_entries = _material_entries(entries, areas_map)
    q_raw, q_comp = material.strip(), _compact(material)

    if not q_comp or q_comp in _GENERIC_MATERIALS:
        family = [
            _material_summary(e, brief=True) for e in mat_entries
            if any(q_comp in _compact(w) or _norm_text(q_raw) in _norm_text(w)
                   for w in (e.get("geltungsbereich") or {}).get("werkstoff") or [])
        ] if q_comp else []
        if not family and q_comp in _EN_GENERIC_TO_DE:
            de_word = _EN_GENERIC_TO_DE[q_comp]
            family = [
                _material_summary(e, brief=True) for e in mat_entries
                if any(de_word in _compact(w) for w in (e.get("geltungsbereich") or {}).get("werkstoff") or [])
            ]
        return {
            "status": "generic_material",
            "gesucht": q_raw,
            "hinweis": (
                f"{q_raw!r} ist eine allgemeine Werkstoffbezeichnung und kein exakter Werkstofftreffer. "
                "Bitte konkrete Bezeichnung oder Werkstoffnummer angeben (z. B. EN AW-6082, 1.4301, AISI 304)."
            ),
            "werkstoffe": family or [_material_summary(e, brief=True) for e in mat_entries],
        }

    base_q, req_temper = _split_material_temper(q_raw)
    keys_full = {_compact(q_raw), _compact_keep_dot(q_raw)}
    keys_base = {_compact(base_q), _compact_keep_dot(base_q)} if req_temper else set()

    matched = [e for e in mat_entries if keys_full & set(_specific_designations(e))]
    if q_raw.endswith("+"):  # "PLA+" is a modified material, not PLA
        matched = []
    used_temper: Optional[str] = None
    if not matched and req_temper and _compact(base_q) not in _GENERIC_MATERIALS:
        base_hits = [e for e in mat_entries if keys_base & set(_specific_designations(e))]
        if base_hits:
            used_temper, matched = req_temper, base_hits

    if not matched:
        named = _named_designations(q_raw, mat_entries)
        return {
            "status": "not_found",
            "gesucht": q_raw,
            "hinweis": (
                f"Werkstoff {q_raw!r} ist unter dieser Schreibweise nicht im Katalog. Kein Wert zurückgegeben. "
                f"Der Text enthält {', '.join(named)}: Ist das gemeint, nur mit dieser Bezeichnung (und dem Zustand) fragen."
                if named else
                f"Werkstoff {q_raw!r} ist im Katalog nicht vorhanden. Kein Wert zurückgegeben — "
                "nie Kennwerte eines verwandten Werkstoffs übernehmen."
            ),
            **({"enthaltene_bezeichnungen": named} if named else {}),
            "werkstoffe": [_material_summary(e, brief=True) for e in mat_entries],
        }

    if len(matched) > 1:
        if used_temper:
            by_t = [e for e in matched if _matched_condition(e, used_temper) is not None]
            if len(by_t) == 1:
                matched = by_t
        if len(matched) > 1:
            return {
                "status": "ambiguous_material",
                "gesucht": q_raw,
                "hinweis": f"Bezeichnung {q_raw!r} passt auf mehrere Werkstoffe. Bitte eindeutige Bezeichnung oder Werkstoffnummer angeben:",
                "werkstoffe": [_material_summary(e) for e in matched],
            }

    entry = matched[0]
    gb = entry.get("geltungsbereich") or {}
    zustand = list(gb.get("festigkeitsklasse") or [])
    massgrenzen = list(gb.get("groesse") or [])

    chosen_cond: Optional[str] = None
    if used_temper:
        chosen_cond = _matched_condition(entry, used_temper)
        if chosen_cond is None:
            msg = (
                f"Werkstoff {base_q!r} ist im Katalog nur im Zustand {', '.join(zustand)} hinterlegt, "
                f"nicht im gefragten Zustand {used_temper!r}. Kein Wert zurückgegeben."
                if zustand else
                f"Für Werkstoff {base_q!r} ist im Katalog kein Zustand {used_temper!r} hinterlegt. Kein Wert zurückgegeben."
            )
            return {
                "status": "not_found",
                "entry_id": entry["id"],
                "gesucht": q_raw,
                "werkstoff": list(gb.get("werkstoff") or []),
                "zustand": zustand,
                "massgrenzen": massgrenzen,
                "hinweis": msg,
            }
    else:
        chosen_cond = _detect_named_condition(q_raw, entry)

    werte = _filter_werte_by_condition(list(entry.get("werte") or []), entry, chosen_cond)
    prop_str = (prop or "").strip()
    if prop_str:
        matched_werte, is_strength = _match_material_property(prop_str, werte)
        if not matched_werte:
            return {
                "status": "property_not_found",
                "entry_id": entry["id"],
                "werkstoff": list(gb.get("werkstoff") or []),
                "zustand": zustand,
                "massgrenzen": massgrenzen,
                "gesuchte_eigenschaft": prop_str,
                "hinweis": (
                    f"Eigenschaft {prop_str!r} ist für {entry['id']} im Katalog nicht vorhanden. "
                    "Nie den Wert eines verwandten Werkstoffs übernehmen."
                ),
                "vorhandene_eigenschaften": [w["name"] for w in werte],
            }
    else:
        matched_werte, is_strength = werte, True

    out: Dict[str, Any] = {
        "status": "ok",
        "entry_id": entry["id"],
        "werkstoff": list(gb.get("werkstoff") or []),
        "zustand": zustand,
        "massgrenzen": massgrenzen,
        "werte": [_format_material_wert(w) for w in matched_werte],
        "geltungsbereich": katalog_suche._scope(entry),
        "pruefstatus": entry.get("pruefstatus"),
    }
    if entry.get("dickenbereiche") and is_strength:
        out["dickenbereiche"] = [katalog_suche._dicke(d) for d in entry["dickenbereiche"]]
        if len(zustand) > 1:
            out["dickenbereiche_hinweis"] = (
                f"Die Dickenbereiche nennen keinen Zustand ({', '.join(zustand)}). Vor Gebrauch in der genannten Norm prüfen, "
                "für welchen Zustand sie gelten.")
    if chosen_cond and len(zustand) > 1:
        open_names = [w["name"] for w in matched_werte if is_strength and not _names_condition(w, chosen_cond)]
        if open_names:
            out["hinweis"] = f"Nicht nach Zustand {chosen_cond} aufgeschlüsselt: {'; '.join(open_names)}."
    if entry.get("ausnahmen"):
        out["ausnahmen"] = entry["ausnahmen"]
    src = katalog_suche._source(entry)
    if src:
        out["quelle"] = src
    if entry.get("_privat"):
        out["privat"] = True
    return out


# ---------------------------------------------------------------- entry point

def lookup(
    table: Optional[str] = None,
    keys: Optional[Dict[str, Any]] = None,
    columns: Optional[Sequence[str]] = None,
    material: Optional[str] = None,
    property: Optional[str] = None,
    entries: Optional[List[Dict[str, Any]]] = None,
    areas_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Structured lookup in catalog tables (`table` + `keys` + optional `columns`) or material entries (`material` + optional `property`)."""
    if entries is None:
        entries = katalog.load(include_private=True, validate_entries=False)

    has_table = bool(table and str(table).strip())
    has_mat = bool(material and str(material).strip())
    if has_table and has_mat:
        return {"status": "error", "hinweis": "Bitte entweder `table` (Normtabelle) oder `material` (Werkstoffkennwert) angeben, nicht beides zusammen."}
    if has_mat:
        return _lookup_material(str(material), property, entries, areas_map=areas_map)
    if has_table:
        return _lookup_table(str(table), keys, columns, entries)

    return {
        "status": "overview",
        "hinweis": "Bitte `table` (mit `keys`) für Normtabellen oder `material` (mit optional `property`) für Werkstoffkennwerte angeben.",
        "tabellen": [_table_summary(e, brief=True) for e in entries if isinstance(e.get("tabelle"), dict)],
        "werkstoffe": [_material_summary(e, brief=True) for e in _material_entries(entries, areas_map)],
    }
