"""Two things a drawing has to say besides its sizes (#547): which tolerance holds where none is written, and how smooth a fitted surface is.

Missing datums, two datums of one letter and frames the standard refuses come from SolidCraft's own `drawing.check`. SolidCraft has no surface texture
symbol on the sheet yet: what is read here are texts (title block, notes, dimensions). What may say it in another way is named as not checked."""
from __future__ import annotations

import re

from . import geometry as g

GENERAL_SOURCE = "katalog: allgemeintoleranz_angabe_schriftfeld"
SURFACE_SOURCE = "katalog: oberflaechenrauheit_rz_ra_zuordnung_it_grad"
DATUMS = ("missing_datum", "duplicate_datum", "invalid_frame")

_NUMBER = r"\d++(?:[.,]\d++)?+"
_ROUGHNESS = re.compile(rf"(?<![A-Za-z])R(?:a|z)\s*(?:max\.?|[≤<]=?|=|:)?\s*{_NUMBER}(?:\s*[µμ]m)?", re.I)
_ROUGH_HINT = re.compile(r"(?<![A-Za-z])R(?:a|z|t|max)(?![A-Za-z])|rauheit|rautiefe|roughness|surface (?:finish|texture)|(?<![\w.,])(?<!\d )N(?:1[0-2]|[1-9])(?!\w)", re.I)
_ROUGH_FILLER = re.compile(r"allgemein\w*|general|alle\w*|all|übrige\w*|sonst\w*|ringsum|flächen?|oberflächen?\w*|rauheit|surfaces?|roughness|finish|other|"
                           r"wenn nicht anders angegeben|unless (?:otherwise )?(?:stated|specified|noted)|[\W_]+", re.I)
_LETTERS = r"(?:CD|EF|FG|JS|ZA|ZB|ZC|cd|ef|fg|js|za|zb|zc|[A-HJKM-PR-VX-Z]|[a-hjkm-pr-vx-z])"  # ISO 286 has no I, L, O, Q and W
_GRADE = r"(?:1[0-8]|0?[1-9])(?!\d|[.,]\d|[A-Za-z])"
_FIT_ROUND = re.compile(rf"[⌀Ø∅ø]\s*{_NUMBER}\s*\(?\s*({_LETTERS}{_GRADE})\)?")
# without a diameter sign "2 R5" is two radii, "2 C2" two chamfers, "4 M8" threads, "4 X10" a count and "Blatt 2 A3" paper: those letters need the sign
_FIT_PLAIN = re.compile(rf"(?<![\w.,-]){_NUMBER}\s+\(?((?![ACMRVXx]\d){_LETTERS}{_GRADE})\)?")
_FIT_TYPED = re.compile(rf"^\W*({_NUMBER})\s*\(?({_LETTERS}{_GRADE})\)?")  # a dimension's own text, when it starts with the size it measures
_THREAD = re.compile(r"\bM[FJ]?\s*\d[\w.,×-]*(?:\s*-?\s*\d[A-Za-z]{1,2}\b)*")
_ISO_2768 = re.compile(r"(?:ISO|DIN)[\s-]*2768\b", re.I)
_CLASS = re.compile(r"(?:ISO|DIN)[\s-]*2768\b(?:\s*[-–:]\s*(?:1|2|T\.?\s*1|19\d\d(?:-\d\d)?)(?![A-Za-z\d]))*(?:\s*(?:T\.?|Teil|part)\s*1\b)?\s*[-–,:]?\s*"
                    r"(?:(?:Toleranzklasse|tolerance class|class|Klasse)\s*)?\(?(?:[fmcv](?:[HKL])?\b|fein\b|mittel\b|grob\b|sehr grob\b|fine\b|medium\b|coarse\b|very coarse\b)", re.I)
_OTHER_STANDARD = re.compile(r"\b(?:22081|2769|13920|8062|20457|16742)\b")
_PLUS_MINUS = re.compile(rf"(?:±|\+\s*/\s*[-−–])\s*{_NUMBER}(?!\s*°)")  # an angle's does not help a length
_LIMITS = re.compile(rf"\+\s*{_NUMBER}|[-−–]\s*{_NUMBER}\s*$")
_ALL_SIZES = re.compile(r"allgemein\w*\s*toleranz|freimaß|general toleranc|unless (?:otherwise )?(?:stated|specified|noted|toleranced)|untolerierte|nicht tolerierte|ohne toleranz|"
                        r"alle\w* maße|all (?:other )?dimensions", re.I)
_TOLERANCE_HINT = re.compile(r"toleran|freimaß|±|\+\s*/\s*[-−–]", re.I)
_NOT = re.compile(r"\b(?:nicht nach|kein\w*|not (?:to|per|according)|no)\b", re.I)


def read(session, drawing: dict, known: dict[str, dict], findings: list[dict], sheets: set[str]) -> dict:
    """What holds for the whole part, from every sheet: a second sheet need not say it again. `known`: notes read already, by id; `sheets`: the ones checked."""
    cells, notes, elsewhere, pictures = [], [], [], False

    def note(n) -> dict:
        i = n if isinstance(n, str) else n["id"]
        return known.get(i) or session.cmd("drawing.note.inspect", {"note": i})
    for s in drawing["sheets"]:
        cells += [{"name": c["name"], "text": c.get("text") or ""} for c in s.get("title_block_cells") or []]
        notes += [note(n).get("text") or "" for n in s.get("notes", [])]
        if s["id"] not in sheets:
            elsewhere += [note(n) for v in s["views"] for n in v.get("notes", [])]
        pictures = pictures or bool(s.get("images"))
    return {"cells": cells, "notes": notes, "elsewhere": elsewhere, "other": pictures or bool(drawing.get("placed_symbols")),
            "datums": [f["why"] for f in findings if f.get("kind") in DATUMS and f.get("sheet") in sheets]}


def fit_of(text: str, size: float | None = None, anchored: bool = True) -> str | None:
    """The ISO fit a text gives a size: "⌀20,00 H7", "8 P9". `size`: what a dimension measures, for its text. Not `anchored`: a loose note, where only a diameter sign tells a fit
    from a material ("EN AW-6082 T6") or an item number ("Pos. 3 H7")."""
    text = _ROUGHNESS.sub(" ", text)
    typed = _FIT_TYPED.search(text) if isinstance(size, (int, float)) else None
    if typed and abs(float(typed.group(1).replace(",", ".")) - size) < 0.0051:
        return typed.group(2)
    found = _FIT_ROUND.search(text) or anchored and _FIT_PLAIN.search(_THREAD.sub(" ", text))
    return found.group(1) if found else None


def _given(dim: dict) -> tuple[dict, str | None]:
    """A dimension's tolerance and role, its own or the ones it follows from a sketch (SolidCraft 0.79)."""
    record, followed = dim.get("record") or {}, dim.get("followed") or {}
    tolerance = record.get("tolerance") or followed.get("tolerance") or {}
    return tolerance if isinstance(tolerance, dict) else {"text": tolerance}, record.get("role") or followed.get("role")


def _untoleranced(data: dict) -> bool:
    """Whether a size on the sheet needs a general tolerance. Reference and theoretically exact sizes do not."""
    for d in data["dims"]:
        tolerance, role = _given(d)
        text = d.get("text") or ""
        if not (tolerance or role or re.search(r"±|\+\s*/\s*[-−–]", text) or _LIMITS.search(text) or fit_of(text, d.get("value"))):
            return True
    for n in data["notes"]:
        if "sheet" in ((n.get("record") or {}).get("anchor") or {}):
            continue
        text = re.sub(rf"[⌀Ø∅ø↧]?\s*{_NUMBER}\s*(?:±|\+\s*/\s*[-−–])\s*{_NUMBER}", " ", _FIT_ROUND.sub(" ", n.get("text") or ""))
        if re.search(r"[⌀Ø∅ø↧]\s*\d", text):
            return True
    return False


def general(data: dict) -> tuple[str | None, str | None]:
    """(what is missing, what could not be read) about the tolerance of sizes without one."""
    if "marks" not in data or not _untoleranced(data):
        return None, None
    marks = data["marks"]
    cell = "\n".join(c["text"] for c in marks["cells"] if c["name"] == "general_tolerances").strip()
    others = [c["text"] for c in marks["cells"] if c["name"] != "general_tolerances"] + marks["notes"]
    clear = [line for t in others for line in t.splitlines() if not _NOT.search(line)]
    field = [line for line in cell.splitlines() if not _NOT.search(line)]
    if any(_PLUS_MINUS.search(t) for t in field) or any(_CLASS.search(t) or _PLUS_MINUS.search(t) and _ALL_SIZES.search(t) for t in clear + field):
        return None, None
    if any(_ISO_2768.search(t) for t in clear + field):
        return None, "the general tolerance names ISO 2768 without a class (f, m, c or v) that could be read: check it"
    if any(_OTHER_STANDARD.search(t) for t in clear + field):
        return None, "the general tolerance names a standard whose class or values are not checked here: check that it gives them"
    if cell or any(_TOLERANCE_HINT.search(t) or _ALL_SIZES.search(t) or _ISO_2768.search(t) for t in others):
        return None, "a text on tolerances gives no standard and no ± value for all lengths that could be read: check it"
    if marks["other"]:
        return None, "no general tolerance in the title block or a note; pictures and symbols on the sheet are not read"
    return ("no general tolerance: sizes without a tolerance of their own have none. Write one in or beside the title block, for example “ISO 2768-m”"), None


def _at(part, names: set[str]) -> list[dict]:
    """The faces of these names and the ones beside the edges of these names."""
    return list({f["name"]: f for n in names for f in ([part.faces[n]] if n in part.faces else part.beside(n) if n in part.edges else [])}.values())


def _fitted(part, dim: dict, names_of) -> list[dict]:
    """The surfaces whose size a dimension gives: the round of this diameter, or the two parallel faces this far apart. Empty when that is not clear."""
    (kind, k), = dim["record"]["kind"].items()
    value = dim.get("value")
    ends = [_at(part, names_of(k[e])) for e in "ab"] if isinstance(k, dict) and "a" in k and "b" in k else [_at(part, names_of(k))] * 2
    if not isinstance(value, (int, float)):
        return []
    rounds = [f for f in ends[0] + ends[1] if f.get("cylinder") and min(abs(2 * f["cylinder"]["radius"] - value), abs(f["cylinder"]["radius"] - value)) < 0.0051]
    flat = [f for a in ends[0] for b in ends[1] if a is not b and a.get("plane_normal") and b.get("plane_normal")
            and abs(abs(g.dot(g.unit(a["plane_normal"]), g.unit(b["plane_normal"]))) - 1) < 1e-6
            and abs(abs(g.dot(g.unit(a["plane_normal"]), g.sub(a["point"], b["point"]))) - value) < 0.0051 for f in (a, b)]
    if kind == "length" or rounds and flat and "a" in k:  # along a round as long as it is thick: its size or its length?
        return [] if rounds else flat
    return rounds or flat


def _pointed(part, names: set[str]) -> tuple[list[dict], list[dict]]:
    """The surfaces a note points at: (surely, perhaps). At the rim of a bore the bore is meant, at any other edge it may be either side."""
    sure, perhaps = [], []
    for n in names:
        if n in part.faces:
            sure.append(part.faces[n])
        elif n in part.edges:
            beside, e = part.beside(n), part.edges[n]
            rounds = [f for f in beside if f.get("cylinder")]
            rim = g.norm(g.sub(e["start"], e["end"])) < 1e-6 and len(rounds) == 1
            meant = rounds if rim else beside if len(beside) == 1 else []
            sure += meant
            perhaps += [f for f in beside if f not in meant]
    return sure, perhaps


def _kin(faces: list[dict]) -> set[tuple]:
    """Rounds as (feature, radius): the holes of a pattern are alike."""
    return {(f["name"].partition(":")[0], round(f["cylinder"]["radius"], 3)) for f in faces if f.get("cylinder")}


def _anchors(note: dict) -> list:
    record = note.get("record") or {}
    return [record.get("anchor") or {}, *(record.get("branches") or [])]


def _for_all(text: str) -> bool:
    """Whether a text without a leader gives one roughness for the whole part: a line of it says nothing else."""
    return any(_ROUGHNESS.search(line) and not _ROUGH_FILLER.sub("", _ROUGHNESS.sub("", line)) for line in re.split(r"[\n;]|\.\s", text))


def only_roughness(text: str) -> bool:
    return bool(_ROUGHNESS.search(text)) and not re.sub(r"[\W_]+", "", _ROUGHNESS.sub("", text))


def surfaces(data: dict, part, names_of) -> tuple[list[str], list[str]]:
    """Fits on surfaces whose roughness the drawing does not give: (missing, not readable)."""
    if "marks" not in data:
        return [], []
    marks = data["marks"]
    free = [c["text"] for c in marks["cells"] if c["name"] in ("finish", "general_tolerances")] + marks["notes"]
    loose = marks["other"] or any(_ROUGH_HINT.search(t) for t in free)
    fits, sure, perhaps = [], [], []
    for d in data["dims"]:
        text, (tolerance, role) = d.get("text") or "", _given(d)
        fit, where = tolerance.get("fit") or fit_of(text, d.get("value")), _fitted(part, d, names_of)
        if _ROUGHNESS.search(text):
            sure += where
            loose = loose or not where
        elif fit and role != "auxiliary":
            loose = loose or bool(_ROUGH_HINT.search(fit_less(text)))
            fits.append((text or str(fit), where))
    for n in data["notes"] + marks.get("elsewhere", []):
        text, here = n.get("text") or "", not any(n is x for x in marks.get("elsewhere", []))
        on_sheet = "sheet" in _anchors(n)[0]
        for anchor in _anchors(n):
            at, near = _pointed(part, names_of(anchor))
            if _ROUGHNESS.search(text) and not on_sheet:
                sure, perhaps = sure + at, perhaps + near
                loose = loose or not at and not near
            elif fit_of(text, anchored=not on_sheet) and here:
                fits.append((text.splitlines()[0], [f for f in at if f.get("cylinder")] or at))
            if _ROUGH_HINT.search(fit_less(text)) and not _ROUGHNESS.search(text):
                loose = True
    if not fits or any(_for_all(t) for t in free):
        return [], []
    known, maybe = {f["name"] for f in sure}, {f["name"] for f in perhaps}
    pieces = {n.partition("#")[0] for n in known if "#" in n}  # a round that a groove cut in two: one seat does not speak for the other
    missing, unsure = [], []
    for text, where in fits:
        names = {f["name"] for f in where}
        if names & known or _kin(where) & _kin(sure) and re.match(r"\s*(?:[2-9]|\d\d+)\s*[×x]", text):
            continue
        if loose or names & maybe or any("#" in n and n.partition("#")[0] in pieces for n in names) or not where and (known or maybe):
            unsure.append(f"“{text}” is a fit: whether a roughness on the sheet belongs to its surface could not be told")
        else:
            missing.append(f"“{text}” is a fit, but no roughness (Ra or Rz) is given for its surface: a rough surface can neither hold nor show a tolerance this fine")
    return list(dict.fromkeys(missing)), list(dict.fromkeys(unsure))


def fit_less(text: str) -> str:
    """A text without its fits: N7 after a size is a fit, alone it is a roughness grade."""
    return _FIT_PLAIN.sub(" ", _FIT_ROUND.sub(" ", _FIT_TYPED.sub(" ", text)))
