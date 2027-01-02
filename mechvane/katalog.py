"""Knowledge catalog for engineering rules, standards, and manufacturing parameters.

Loads, validates, and queries domain knowledge entries stored as individual JSON files.
See docs/adr/0002-wissenskatalog-format.md.
"""

import json
import os
from pathlib import Path
import re
import warnings
from typing import Any, Dict, List, Optional, Union

REPO_ROOT = Path(__file__).resolve().parents[1]
# In a checkout the catalog sits at katalog/ next to the package; in an installed package the wheel carries the entries as
# mechvane/katalog_data/eintraege (pyproject.toml, package-dir "mechvane.katalog_data" = "katalog").
_CHECKOUT_DIR = REPO_ROOT / "katalog" / "eintraege"
DEFAULT_CATALOG_DIR = _CHECKOUT_DIR if _CHECKOUT_DIR.is_dir() else Path(__file__).resolve().parent / "katalog_data" / "eintraege"

VALID_HERKUNFT = {
    "norm_sekundaer",
    "hersteller",
    "lehrbuch",
    "handbuch",
    "versuch",
    "erfahrung",
    "hypothese",
}

VALID_HAERTE = {"fehler", "hinweis"}

# Check of an entry against an own book (kept locally): only the fact and the verdict are stored, never text from the book.
VALID_BUCH_ERGEBNIS = {"bestaetigt", "abweichend", "nicht_gefunden"}  # a local checker may also report "unbestimmt", never stored

# Folder with private entries (own books, works standards, own tests). Outside katalog/, never exported, never in the wheel.
EXTRA_ENV = "MECHVANE_KATALOG_EXTRA"

VALID_PRUEFSTATUS = {"automatisch", "von_hand", "offen", "nicht_belegt"}

VALID_BEZIEHUNG_TYP = {"widerspricht", "leitet_ab", "ersetzt", "gilt_fuer"}

VALID_TABELLE_SCHLUESSEL_ART = {"exakt", "bereich"}
VALID_BEREICH_KEYS = {"ab", "ueber", "bis", "unter"}


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _validate_range_key(val: Any, ctx: str) -> tuple:
    """Validate a range key object {'ab'|'ueber', 'bis'|'unter'} and return a comparable interval tuple.

    Returns ((lo, lo_inc), (hi, hi_inc)) where None means unbounded.
    """
    if not isinstance(val, dict) or not val:
        raise ValueError(f"{ctx}: range key must be a non-empty object with ab/ueber/bis/unter")
    unknown = set(val.keys()) - VALID_BEREICH_KEYS
    if unknown:
        raise ValueError(f"{ctx}: unknown range bound keys {sorted(unknown)}")
    if "ab" in val and "ueber" in val:
        raise ValueError(f"{ctx}: range key cannot have both 'ab' and 'ueber'")
    if "bis" in val and "unter" in val:
        raise ValueError(f"{ctx}: range key cannot have both 'bis' and 'unter'")
    for k, v in val.items():
        if not _is_number(v):
            raise ValueError(f"{ctx}: range bound '{k}' must be a number")
    lo = float(val["ab"]) if "ab" in val else (float(val["ueber"]) if "ueber" in val else None)
    lo_inc = "ab" in val
    hi = float(val["bis"]) if "bis" in val else (float(val["unter"]) if "unter" in val else None)
    hi_inc = "bis" in val
    if lo is None and hi is None:
        raise ValueError(f"{ctx}: range key needs at least one bound")
    if lo is not None and hi is not None:
        if lo > hi or (lo == hi and not (lo_inc and hi_inc)):
            raise ValueError(f"{ctx}: empty or inverted range {val!r}")
    return ((lo, lo_inc), (hi, hi_inc))


def _intervals_overlap(a: tuple, b: tuple) -> bool:
    """True when two validated intervals ((lo, lo_inc), (hi, hi_inc)) share at least one point."""
    (a_lo, a_lo_inc), (a_hi, a_hi_inc) = a
    (b_lo, b_lo_inc), (b_hi, b_hi_inc) = b
    if a_hi is not None and b_lo is not None:
        if a_hi < b_lo or (a_hi == b_lo and not (a_hi_inc and b_lo_inc)):
            return False
    if b_hi is not None and a_lo is not None:
        if b_hi < a_lo or (b_hi == a_lo and not (b_hi_inc and a_lo_inc)):
            return False
    return True


def _validate_tabelle(tabelle: Any, entry_id: str) -> None:
    """Validate the optional 'tabelle' section of a catalog entry."""
    if not isinstance(tabelle, dict):
        raise ValueError(f"Entry '{entry_id}': 'tabelle' must be an object")
    allowed_top = {"norm", "kurzname", "alias", "schluessel", "spalten", "zeilen"}
    unknown_top = set(tabelle.keys()) - allowed_top
    if unknown_top:
        raise ValueError(f"Entry '{entry_id}': 'tabelle' has unknown keys {sorted(unknown_top)}")
    norm = tabelle.get("norm")
    if not isinstance(norm, str) or not norm.strip():
        raise ValueError(f"Entry '{entry_id}': tabelle.norm must be a non-empty string")
    if "kurzname" in tabelle and not isinstance(tabelle["kurzname"], str):
        raise ValueError(f"Entry '{entry_id}': tabelle.kurzname must be a string")
    if "alias" in tabelle:
        alias = tabelle["alias"]
        if not isinstance(alias, list) or not all(isinstance(a, str) and a.strip() for a in alias):
            raise ValueError(f"Entry '{entry_id}': tabelle.alias must be a list of non-empty strings")

    schluessel = tabelle.get("schluessel")
    if not isinstance(schluessel, list) or not schluessel:
        raise ValueError(f"Entry '{entry_id}': tabelle.schluessel must be a non-empty list")
    key_defs: Dict[str, Dict[str, Any]] = {}
    for i, s in enumerate(schluessel):
        if not isinstance(s, dict):
            raise ValueError(f"Entry '{entry_id}': tabelle.schluessel[{i}] must be an object")
        unk = set(s.keys()) - {"spalte", "name", "einheit", "art"}
        if unk:
            raise ValueError(f"Entry '{entry_id}': tabelle.schluessel[{i}] unknown keys {sorted(unk)}")
        col = s.get("spalte")
        if not isinstance(col, str) or not col.strip():
            raise ValueError(f"Entry '{entry_id}': tabelle.schluessel[{i}] missing non-empty 'spalte'")
        if col == "hinweis":
            raise ValueError(f"Entry '{entry_id}': tabelle key column cannot use reserved name 'hinweis'")
        if col in key_defs:
            raise ValueError(f"Entry '{entry_id}': duplicate table key column {col!r}")
        if not isinstance(s.get("name"), str) or not s["name"].strip():
            raise ValueError(f"Entry '{entry_id}': tabelle.schluessel[{i}] missing non-empty 'name'")
        if not isinstance(s.get("einheit"), str):
            raise ValueError(f"Entry '{entry_id}': tabelle.schluessel[{i}] 'einheit' must be a string")
        if s.get("art") not in VALID_TABELLE_SCHLUESSEL_ART:
            raise ValueError(
                f"Entry '{entry_id}': tabelle.schluessel[{i}] invalid 'art' {s.get('art')!r}, "
                f"expected one of {sorted(VALID_TABELLE_SCHLUESSEL_ART)}"
            )
        key_defs[col] = s

    spalten = tabelle.get("spalten")
    if not isinstance(spalten, list) or not spalten:
        raise ValueError(f"Entry '{entry_id}': tabelle.spalten must be a non-empty list")
    val_defs: Dict[str, Dict[str, Any]] = {}
    for i, c in enumerate(spalten):
        if not isinstance(c, dict):
            raise ValueError(f"Entry '{entry_id}': tabelle.spalten[{i}] must be an object")
        unk = set(c.keys()) - {"spalte", "name", "einheit"}
        if unk:
            raise ValueError(f"Entry '{entry_id}': tabelle.spalten[{i}] unknown keys {sorted(unk)}")
        col = c.get("spalte")
        if not isinstance(col, str) or not col.strip():
            raise ValueError(f"Entry '{entry_id}': tabelle.spalten[{i}] missing non-empty 'spalte'")
        if col == "hinweis":
            raise ValueError(f"Entry '{entry_id}': tabelle value column cannot use reserved name 'hinweis'")
        if col in key_defs or col in val_defs:
            raise ValueError(f"Entry '{entry_id}': duplicate table column {col!r}")
        if not isinstance(c.get("name"), str) or not c["name"].strip():
            raise ValueError(f"Entry '{entry_id}': tabelle.spalten[{i}] missing non-empty 'name'")
        if not isinstance(c.get("einheit"), str):
            raise ValueError(f"Entry '{entry_id}': tabelle.spalten[{i}] 'einheit' must be a string")
        val_defs[col] = c

    zeilen = tabelle.get("zeilen")
    if not isinstance(zeilen, list) or not zeilen:
        raise ValueError(f"Entry '{entry_id}': tabelle.zeilen must be a non-empty list")
    all_cols = set(key_defs) | set(val_defs)
    exact_cols = [s["spalte"] for s in schluessel if s["art"] == "exakt"]
    range_cols = [s["spalte"] for s in schluessel if s["art"] == "bereich"]
    seen_exact: set = set()
    ranges_by_exact: Dict[tuple, List[tuple]] = {}

    for i, row in enumerate(zeilen):
        ctx = f"Entry '{entry_id}': tabelle.zeilen[{i}]"
        if not isinstance(row, dict):
            raise ValueError(f"{ctx} must be an object")
        extra_cols = set(row.keys()) - all_cols - {"hinweis"}
        if extra_cols:
            raise ValueError(f"{ctx} has undeclared columns {sorted(extra_cols)}")
        if "hinweis" in row and (not isinstance(row["hinweis"], str) or not row["hinweis"].strip()):
            raise ValueError(f"{ctx}['hinweis'] must be a non-empty string")
        for col, kdef in key_defs.items():
            if col not in row:
                raise ValueError(f"{ctx} missing required key column {col!r}")
            v = row[col]
            if kdef["art"] == "exakt":
                if not (_is_number(v) or (isinstance(v, str) and v.strip())):
                    raise ValueError(f"{ctx}[{col!r}] exact key must be number or non-empty string")
            else:
                _validate_range_key(v, f"{ctx}[{col!r}]")
        present_vals = [col for col in val_defs if col in row]
        if not present_vals:
            raise ValueError(f"{ctx} must contain at least one value column")
        for col in present_vals:
            v = row[col]
            if _is_number(v) or (isinstance(v, str) and v.strip()):
                continue
            if isinstance(v, list) and len(v) == 2 and all(_is_number(x) for x in v) and v[0] <= v[1]:
                continue
            raise ValueError(
                f"{ctx}[{col!r}] value must be number, non-empty string, or [min, max] number range"
            )

        exact_sig = tuple(
            ("num", float(row[c])) if _is_number(row[c]) else ("str", str(row[c]).strip().lower())
            for c in exact_cols
        )
        if not range_cols:
            if exact_sig in seen_exact:
                raise ValueError(f"{ctx} duplicates key {exact_sig!r}")
            seen_exact.add(exact_sig)
        else:
            r_intervals = tuple(_validate_range_key(row[c], f"{ctx}[{c!r}]") for c in range_cols)
            prev_list = ranges_by_exact.setdefault(exact_sig, [])
            for prev in prev_list:
                if all(_intervals_overlap(a, b) for a, b in zip(prev, r_intervals)):
                    raise ValueError(f"{ctx} overlaps an earlier row's range key")
            prev_list.append(r_intervals)

REQUIRED_GELTUNGSBEREICH_KEYS = {
    "werkstoff",
    "verfahren",
    "feature",
    "groesse",
    "festigkeitsklasse",
}

REQUIRED_TOP_LEVEL_KEYS = {
    "id",
    "aussage",
    "werte",
    "geltungsbereich",
    "herkunft",
    "quellen",
    "begruendung",
    "ausnahmen",
    "haerte",
    "pruefstatus",
    "beziehungen",
}


def validate(eintrag: Dict[str, Any], privat: bool = False) -> bool:
    """Validate a catalog entry dictionary against the catalog schema.

    `privat`: the entry comes from the private folder (MECHVANE_KATALOG_EXTRA); only there a work source may carry a
    literal quote (`zitat`) or a local file (`datei`). In the public catalog a book is a bibliographic reference only (#201).

    Raises:
        ValueError: If any field is missing, invalid, or malformed.

    Returns:
        True if the entry is valid.
    """
    if not isinstance(eintrag, dict):
        raise ValueError(f"Entry must be a dictionary, got {type(eintrag).__name__}")

    missing_keys = REQUIRED_TOP_LEVEL_KEYS - set(eintrag.keys())
    if missing_keys:
        raise ValueError(f"Missing required top-level keys: {sorted(missing_keys)}")

    entry_id = eintrag.get("id")
    if not isinstance(entry_id, str) or not re.match(r"^[a-z0-9_-]+$", entry_id):
        raise ValueError(
            f"Invalid 'id': must be non-empty lowercase alphanumeric string with '-' or '_', got {entry_id!r}"
        )

    aussage = eintrag.get("aussage")
    if not isinstance(aussage, str) or not aussage.strip():
        raise ValueError(f"Entry '{entry_id}': 'aussage' must be a non-empty string")

    werte = eintrag.get("werte")
    if not isinstance(werte, list):
        raise ValueError(f"Entry '{entry_id}': 'werte' must be a list")
    for i, w in enumerate(werte):
        if not isinstance(w, dict):
            raise ValueError(f"Entry '{entry_id}': werte[{i}] must be an object")
        if not isinstance(w.get("name"), str) or not w["name"].strip():
            raise ValueError(f"Entry '{entry_id}': werte[{i}] missing non-empty 'name'")
        if not isinstance(w.get("einheit"), str):
            raise ValueError(f"Entry '{entry_id}': werte[{i}] 'einheit' must be a string")
        has_wert = "wert" in w
        has_bereich = "bereich" in w
        if not (has_wert or has_bereich):
            raise ValueError(f"Entry '{entry_id}': werte[{i}] must have 'wert' or 'bereich'")
        if has_wert and not isinstance(w["wert"], (int, float, str)):
            raise ValueError(f"Entry '{entry_id}': werte[{i}] 'wert' must be number or string")
        if has_bereich:
            if not isinstance(w["bereich"], list) or len(w["bereich"]) == 0:
                raise ValueError(f"Entry '{entry_id}': werte[{i}] 'bereich' must be a non-empty list")
            if not all(isinstance(x, (int, float, str)) for x in w["bereich"]):
                raise ValueError(f"Entry '{entry_id}': werte[{i}] 'bereich' items must be number or string")

    geltungsbereich = eintrag.get("geltungsbereich")
    if not isinstance(geltungsbereich, dict):
        raise ValueError(f"Entry '{entry_id}': 'geltungsbereich' must be an object")
    missing_gb = REQUIRED_GELTUNGSBEREICH_KEYS - set(geltungsbereich.keys())
    if missing_gb:
        raise ValueError(f"Entry '{entry_id}': 'geltungsbereich' missing keys {sorted(missing_gb)}")
    for k in REQUIRED_GELTUNGSBEREICH_KEYS:
        val = geltungsbereich[k]
        if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
            raise ValueError(f"Entry '{entry_id}': geltungsbereich['{k}'] must be a list of strings")

    herkunft = eintrag.get("herkunft")
    if herkunft not in VALID_HERKUNFT:
        raise ValueError(
            f"Entry '{entry_id}': invalid 'herkunft' {herkunft!r}, expected one of {sorted(VALID_HERKUNFT)}"
        )

    quellen = eintrag.get("quellen")
    if not isinstance(quellen, list):
        raise ValueError(f"Entry '{entry_id}': 'quellen' must be a list")
    for i, q in enumerate(quellen):
        if not isinstance(q, dict):
            raise ValueError(f"Entry '{entry_id}': quellen[{i}] must be an object")
        if "werk" in q:
            # Work source (book, works standard): bibliographic reference; quote and file only in the private folder
            for q_key in ("werk", "stelle"):
                if not isinstance(q.get(q_key), str) or not q[q_key].strip():
                    raise ValueError(f"Entry '{entry_id}': quellen[{i}] work source needs a non-empty '{q_key}'")
            for q_key in ("auflage", "isbn", "zitat", "datei", "abgerufen"):
                if q_key in q and not isinstance(q[q_key], str):
                    raise ValueError(f"Entry '{entry_id}': quellen[{i}] '{q_key}' must be a string")
            if not privat and ("zitat" in q or "datei" in q):
                raise ValueError(
                    f"Entry '{entry_id}': quellen[{i}] a work source in the public catalog is a reference only "
                    "(no 'zitat', no 'datei'); quotes from books belong in the private folder"
                )
            continue
        for q_key in ("url", "stelle", "zitat", "abgerufen"):
            if not isinstance(q.get(q_key), str):
                raise ValueError(f"Entry '{entry_id}': quellen[{i}] '{q_key}' must be a string")

    begruendung = eintrag.get("begruendung")
    if not isinstance(begruendung, str):
        raise ValueError(f"Entry '{entry_id}': 'begruendung' must be a string")

    ausnahmen = eintrag.get("ausnahmen")
    if not isinstance(ausnahmen, str):
        raise ValueError(f"Entry '{entry_id}': 'ausnahmen' must be a string")

    if "regeln" in eintrag:
        if not privat:
            raise ValueError(f"Entry '{entry_id}': 'regeln' (thresholds for the design check) belongs in the private folder only")
        from . import private_rules  # here, not above: the gate loads this file on its own, for public entries
        try:
            private_rules.validate(eintrag["regeln"])
        except ValueError as exc:
            raise ValueError(f"Entry '{entry_id}': {exc}") from None

    haerte = eintrag.get("haerte")
    if haerte not in VALID_HAERTE:
        raise ValueError(
            f"Entry '{entry_id}': invalid 'haerte' {haerte!r}, expected one of {sorted(VALID_HAERTE)}"
        )

    pruefstatus = eintrag.get("pruefstatus")
    if pruefstatus not in VALID_PRUEFSTATUS:
        raise ValueError(
            f"Entry '{entry_id}': invalid 'pruefstatus' {pruefstatus!r}, expected one of {sorted(VALID_PRUEFSTATUS)}"
        )

    beziehungen = eintrag.get("beziehungen")
    if not isinstance(beziehungen, list):
        raise ValueError(f"Entry '{entry_id}': 'beziehungen' must be a list")
    for i, b in enumerate(beziehungen):
        if not isinstance(b, dict):
            raise ValueError(f"Entry '{entry_id}': beziehungen[{i}] must be an object")
        b_typ = b.get("typ")
        if b_typ not in VALID_BEZIEHUNG_TYP:
            raise ValueError(
                f"Entry '{entry_id}': beziehungen[{i}] invalid 'typ' {b_typ!r}, expected one of {sorted(VALID_BEZIEHUNG_TYP)}"
            )
        b_ziel = b.get("ziel")
        if not isinstance(b_ziel, str) or not b_ziel.strip():
            raise ValueError(f"Entry '{entry_id}': beziehungen[{i}] missing non-empty 'ziel'")

    buchpruefung = eintrag.get("buchpruefung")
    if buchpruefung is not None:
        if not isinstance(buchpruefung, list):
            raise ValueError(f"Entry '{entry_id}': 'buchpruefung' must be a list")
        for i, b in enumerate(buchpruefung):
            if not isinstance(b, dict):
                raise ValueError(f"Entry '{entry_id}': buchpruefung[{i}] must be an object")
            if not isinstance(b.get("werk"), str) or not b["werk"].strip():
                raise ValueError(f"Entry '{entry_id}': buchpruefung[{i}] missing non-empty 'werk'")
            if b.get("ergebnis") not in VALID_BUCH_ERGEBNIS:
                raise ValueError(
                    f"Entry '{entry_id}': buchpruefung[{i}] invalid 'ergebnis' {b.get('ergebnis')!r}, "
                    f"expected one of {sorted(VALID_BUCH_ERGEBNIS)}"
                )
            for k in ("auflage", "stelle", "datum"):
                if k in b and not isinstance(b[k], str):
                    raise ValueError(f"Entry '{entry_id}': buchpruefung[{i}] '{k}' must be a string")

    dickenbereiche = eintrag.get("dickenbereiche")
    if dickenbereiche is not None:
        if not isinstance(dickenbereiche, list):
            raise ValueError(f"Entry '{entry_id}': 'dickenbereiche' must be a list")
        for i, db in enumerate(dickenbereiche):
            if not isinstance(db, dict):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] must be an object")
            if "bis_mm" not in db:
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] missing required 'bis_mm'")
            bis = db["bis_mm"]
            if bis is not None and not isinstance(bis, (int, float)):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'bis_mm' must be number or null")
            if not isinstance(db.get("norm"), str) or not db["norm"].strip():
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] missing non-empty 'norm'")
            if not isinstance(db.get("quelle"), str) or not db["quelle"].strip():
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] missing non-empty 'quelle'")
            if "form" in db and not isinstance(db["form"], str):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'form' must be a string")
            if "R_eH_min" in db and not isinstance(db["R_eH_min"], (int, float)):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'R_eH_min' must be a number")
            if "R_p02_min" in db and not isinstance(db["R_p02_min"], (int, float)):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'R_p02_min' must be a number")
            if "R_m_min" in db and not isinstance(db["R_m_min"], (int, float)):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'R_m_min' must be a number")
            if "R_m_max" in db and not isinstance(db["R_m_max"], (int, float)):
                raise ValueError(f"Entry '{entry_id}': dickenbereiche[{i}] 'R_m_max' must be a number")

    tabelle = eintrag.get("tabelle")
    if tabelle is not None:
        _validate_tabelle(tabelle, entry_id)

    return True


def extra_dir() -> Optional[Path]:
    """The private catalog folder from MECHVANE_KATALOG_EXTRA, or None when unset or not a folder."""
    raw = os.environ.get(EXTRA_ENV, "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.is_dir() else None


def quelle_text(q: Dict[str, Any], default: str = "") -> str:
    """Short text for a source in a finding: the URL, or for a work source "Werk, Auflage, Stelle"."""
    if q.get("url"):
        return q["url"]
    if q.get("werk"):
        parts = [q["werk"], q.get("auflage", ""), q.get("stelle", "")]
        return ", ".join(x for x in parts if x)
    return default


def load(path: Optional[Union[str, Path]] = None, validate_entries: bool = True,
         include_private: bool = True, problems: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Load catalog entries from a file or directory.

    Args:
        path: File or directory path. Defaults to katalog/eintraege (plus the private folder, see below).
        validate_entries: Whether to validate loaded entries against the schema.
        include_private: With the default path, also load the folder named by MECHVANE_KATALOG_EXTRA (#201). Its entries
            carry the key `_privat: True` (in memory only), may hold work-source quotes, and must not reuse a public id; a faulty file there is skipped with a warning.

        problems: Gets the text of every private file that was skipped (besides the warning).

    Returns:
        List of entry dictionaries.
    """
    if path is None:
        target = DEFAULT_CATALOG_DIR
    else:
        target = Path(path)

    if not target.exists():
        raise FileNotFoundError(f"Catalog path not found: {target}")

    files: List[Path] = []
    if target.is_file():
        files = [target]
    else:
        for p in sorted(target.rglob("*.json")):
            if p.name == "schema.json":
                continue
            files.append(p)

    entries: List[Dict[str, Any]] = []
    for f in files:
        with open(f, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        if validate_entries:
            validate(data)
        entries.append(data)

    extra = extra_dir() if (path is None and include_private) else None
    if extra is not None:
        public_ids = {e.get("id") for e in entries}
        private_ids = set()
        for f in sorted(extra.rglob("*.json")):
            if f.name == "schema.json" or f.name.endswith((".pages.json", ".offset.json")):
                continue
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                if validate_entries:
                    validate(data, privat=True)
                if data.get("id") in private_ids:
                    raise ValueError(f"id {data.get('id')!r} is used twice in the private folder")
                if data.get("id") in public_ids:
                    raise ValueError(f"id {data.get('id')!r} already exists in the public catalog")
            except (OSError, ValueError) as exc:
                # a faulty private file must not break the public catalog: report it and go on
                warnings.warn(f"Private catalog file {f.name} skipped: {exc}", stacklevel=2)
                if problems is not None:
                    problems.append(f"Private catalog file {f.name} skipped: {exc}")
                continue
            private_ids.add(data.get("id"))
            data["_privat"] = True
            entries.append(data)

    if path is None and include_private and os.environ.get("MECHVANE_SOURCES", "").strip():
        from . import sources  # here, not above: some tools load this file on its own, without the package
        folder = sources.folder_from_env()
        if folder is not None:
            own, problem = sources.load(folder)
            used = {e.get("id") for e in entries}
            twice = sorted(e["id"] for e in own if e["id"] in used)
            if twice:
                problem = f"{', '.join(twice)} (this id is in the catalog already, rename it); the others were used"
            entries.extend(e for e in own if e["id"] not in used)
            if problem:
                warnings.warn(sources.NOT_USED + problem, stacklevel=2)
                if problems is not None:
                    problems.append(sources.NOT_USED + problem)

    return entries


def _normalize_size(size_str: str) -> str:
    """Normalize fastener or hole size strings for exact comparison."""
    return re.sub(r"\s+", "", size_str).upper()


def _build_searchable_text(entry: Dict[str, Any]) -> str:
    """Build a comprehensive plaintext representation of an entry for text search."""
    pieces = [
        entry.get("id", ""),
        entry.get("id", "").replace("_", " "),
        entry.get("aussage", ""),
        entry.get("begruendung", ""),
        entry.get("ausnahmen", ""),
    ]

    gb = entry.get("geltungsbereich", {})
    for key in ("werkstoff", "verfahren", "feature", "groesse", "festigkeitsklasse"):
        pieces.extend(gb.get(key, []))

    for w in entry.get("werte", []):
        pieces.append(w.get("name", ""))
        if "wert" in w:
            pieces.append(str(w["wert"]))
        if "bereich" in w:
            pieces.extend(str(x) for x in w["bereich"])
        pieces.append(w.get("einheit", ""))

    tabelle = entry.get("tabelle")
    if isinstance(tabelle, dict):
        pieces.append(str(tabelle.get("norm", "")))
        pieces.append(str(tabelle.get("kurzname", "")))
        pieces.extend(str(a) for a in tabelle.get("alias", []))
        for col in (tabelle.get("schluessel") or []) + (tabelle.get("spalten") or []):
            pieces.append(str(col.get("spalte", "")))
            pieces.append(str(col.get("name", "")))
            pieces.append(str(col.get("einheit", "")))
        for row in tabelle.get("zeilen") or []:
            for v in row.values():
                if isinstance(v, dict):
                    pieces.extend(f"{k} {x}" for k, x in v.items())
                elif isinstance(v, list):
                    pieces.extend(str(x) for x in v)
                else:
                    pieces.append(str(v))

    for q in entry.get("quellen", []):
        pieces.append(q.get("stelle", ""))
        pieces.append(q.get("zitat", ""))

    raw = " ".join(pieces).lower()
    return raw + " " + raw.replace("ß", "ss")


def query(
    werkstoff: Optional[str] = None,
    verfahren: Optional[str] = None,
    feature: Optional[str] = None,
    groesse: Optional[str] = None,
    festigkeitsklasse: Optional[str] = None,
    text: Optional[str] = None,
    eintraege: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Filter catalog entries by material, manufacturing method, feature, size, and text.

    Filtering rules:
    - werkstoff: Case-insensitive substring match against geltungsbereich['werkstoff'].
    - verfahren: Case-insensitive substring match against geltungsbereich['verfahren'].
    - feature: Case-insensitive substring match against geltungsbereich['feature'].
    - groesse: Exact match (case-insensitive, normalized whitespace) against geltungsbereich['groesse'].
    - festigkeitsklasse: Case-insensitive match against geltungsbereich['festigkeitsklasse'].
    - text: Case-insensitive substring or all-terms match across searchable text fields.

    Args:
        werkstoff: Material filter (e.g. 'Alu', 'Aluminium', 'Stahl').
        verfahren: Process filter (e.g. 'Fräsen', 'CNC-Fräsen', 'Kleben').
        feature: Feature filter (e.g. 'Tasche', 'Sackloch', 'Gleitlager').
        groesse: Exact size filter (e.g. 'M8', 'M3').
        festigkeitsklasse: Strength class filter (e.g. '8.8', 'A2-70').
        text: Free-text search terms (e.g. 'Anziehdrehmoment', 'Einpressmaß iglidur').
        eintraege: Optional pre-loaded entries list. Defaults to load().

    Returns:
        List of matching entry dictionaries.
    """
    if eintraege is None:
        eintraege = load()

    results: List[Dict[str, Any]] = []

    for entry in eintraege:
        gb = entry.get("geltungsbereich", {})

        if werkstoff is not None:
            w_sub = werkstoff.strip().lower()
            entry_werkstoffe = [m.lower() for m in gb.get("werkstoff", [])]
            if not any(w_sub in m for m in entry_werkstoffe):
                continue

        if verfahren is not None:
            v_sub = verfahren.strip().lower()
            entry_verfahren = [v.lower() for v in gb.get("verfahren", [])]
            if not any(v_sub in v for v in entry_verfahren):
                continue

        if feature is not None:
            f_sub = feature.strip().lower()
            entry_features = [f.lower() for f in gb.get("feature", [])]
            if not any(f_sub in f for f in entry_features):
                continue

        if groesse is not None:
            g_norm = _normalize_size(groesse)
            entry_groessen = [_normalize_size(g) for g in gb.get("groesse", [])]
            if g_norm not in entry_groessen:
                continue

        if festigkeitsklasse is not None:
            fk_norm = festigkeitsklasse.strip().lower()
            entry_fks = [fk.strip().lower() for fk in gb.get("festigkeitsklasse", [])]
            if not any(fk_norm == fk or fk_norm in fk for fk in entry_fks):
                continue

        if text is not None:
            query_str = text.strip().lower()
            if query_str:
                haystack = _build_searchable_text(entry)
                tokens = query_str.split()
                tokens_ss = [t.replace("ß", "ss") for t in tokens]
                matches_phrase = (query_str in haystack) or (query_str.replace("ß", "ss") in haystack)
                matches_all_tokens = all((t in haystack or t_ss in haystack) for t, t_ss in zip(tokens, tokens_ss))
                if not (matches_phrase or matches_all_tokens):
                    continue

        results.append(entry)

    return results


def get_entry(entry_id: str, eintraege: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """Retrieve a single catalog entry by its unique ID."""
    if eintraege is None:
        eintraege = load()
    for entry in eintraege:
        if entry.get("id") == entry_id:
            return entry
    return None


def mindestwerte(
    werkstoff_id: str,
    dicke_mm: Union[int, float],
    form: Optional[str] = None,
    eintraege: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Return the minimum strength property entry for a material at a given thickness.

    Args:
        werkstoff_id: Material catalog entry ID (e.g. '42crmo4_verguetet', 's235jr').
        dicke_mm: Product thickness or diameter in mm.
        form: Optional product form, matched exactly (e.g. 'blech', 'rund', 'rund_gezogen', 'profil').
            Without it, or if no range has that form, the first listed range that covers the
            thickness wins, whatever its form.
        eintraege: Optional pre-loaded catalog entries list.

    Returns:
        The matching dickenbereich dictionary, or None if outside the valid range
        or if no dickenbereiche are defined.
    """
    if dicke_mm <= 0:
        return None
    entry = get_entry(werkstoff_id, eintraege)
    if entry is None:
        return None
    bereiche = entry.get("dickenbereiche")
    if not bereiche or not isinstance(bereiche, list):
        return None

    if form is not None:
        form_norm = form.strip().lower()
        candidates = [b for b in bereiche if (b.get("form") or "").lower() == form_norm]
        if candidates:
            bereiche = candidates

    for b in bereiche:
        bis = b.get("bis_mm")
        if bis is None or dicke_mm <= bis:
            return b

    return None
