"""Read-only search over the knowledge catalog for agents (#285).

Ranks entries with BM25 over weighted fields (statement, scope, value names, id words, reasoning; never the quotes, they
are in other languages and would pull unrelated entries). Query words also match German compounds and inflections
(``schraube`` finds ``zylinderschraube`` and ``schrauben``), hyphenated words count joined and in parts, sizes and
norms are kept as tokens (``m8``, ``8.8``, ``h7``, ``din912``), and an English and shop-talk glossary
An English and shop-talk glossary (``data/katalog_glossar.json``, written from the catalog side without the evaluation
set) maps question words onto catalog words. English keys stay active regardless of catalog document frequency and
weight their German targets above raw English words; German/code keys turn off once the catalog uses them in content
fields (excluding ``stelle``). Each question word together with its translations counts once (a concept).

Questions whose best partial match is too weak (score below ``MIN_SCORE``, only one matched catalog word for a
multi-concept question, or no direct non-compound alphanumeric match on a multi-concept question) return no hits so the
calling agent can rephrase or call ``knowledge_gap`` (#324, #332). Every hit in the returned list is checked against the
same floor and marked ``weak: True`` when it is weak or misses the question's core concept (#539). A missing size or
material of a known topic uses the same words as an answer, and no threshold on shared words tells them apart
(docs/research/2026-12-22-katalogsuche-luecken.md, #383). So each hit names the words of the question it does not
contain (``missing``), a likely gap or off-core hit is marked (``weak``) rather than hidden, and the calling agent
judges.

Dimension numbers (e.g. ``48 mm``) are downweighted and matched against ``mm`` scope ranges (``d = 6..110 mm``,
``>44..50 mm``) only so text search finds the right table entry instead of unrelated entries mentioning that integer;
looking up exact table rows by structured key (norm, size, material) belongs to ``knowledge_lookup`` (#523) and
``knowledge_entry``, not full-text search (#539).
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

GLOSSAR = Path(__file__).with_name("data") / "katalog_glossar.json"

# share of the question's known concepts (weighted by idf) that must be found in an entry; 0 = do not filter by coverage
MIN_COVERAGE = 0.0
# empty-result threshold for partial matches (#324, #332): when not every question concept matched the best hit, return
# nothing if its score stays below MIN_SCORE, if a question with at least MIN_CONCEPTS_MULTI concepts matched fewer than
# MIN_MATCHES_MULTI distinct catalog words, or if a multi-concept question has no direct (non-compound) alphanumeric
# match; pass min_score=0 to disable
MIN_SCORE = 2.0
MIN_CONCEPTS_MULTI = 3
MIN_MATCHES_MULTI = 2
MIN_CONCEPTS_MANY = 5
MIN_SCORE_MANY = 4.0
DIRECT_MATCH_MIN = 0.75
# the answer is marked `weak` when its best hit holds less than this share of the question's concepts and scores below
# WEAK_SCORE (#383, set on tests/knowledge/fragen_entwicklung.jsonl). Not hidden: that turned 14 of 255 answered questions into
# "nothing in the catalog"
WEAK_SHARE = 0.4
WEAK_SCORE = 8.5

FIELDS = {  # field -> weight
    "id": 2.0,
    "aussage": 1.5,
    "geltungsbereich": 1.2,
    "werte": 1.0,
    "begruendung": 0.6,
    "ausnahmen": 0.4,
    "stelle": 0.4,
}
# words of a question that carry no subject: never listed as missing (they still take part in the ranking)
_FILLER = set("""
have has had often usually big small goes go sit sits put take want please between against through other same should allowed
welche welcher welches welchem welchen ziehe tun passiert liegt sitzt lang gross klein darf soll muss brauche nehme zwischen gegen
""".split())
K1, B = 1.6, 0.6
COVERAGE_POWER = 0.5        # the score is multiplied by coverage ** this: a full power buried long, specific questions (#383)
UNPROVEN_FACTOR = 0.8       # an entry without a source stands behind one with a source (#423)
STEM_FACTOR = 0.9           # shared prefix: schraube ~ schrauben
COMPOUND_FACTOR = 0.6       # schraube in zylinderschraube, trapezgewinde in trapezgewindespindel
GLOSSAR_FACTOR = 0.85       # German/code synonym word
GLOSSAR_EN_RAW_FACTOR = 0.5 # raw English word when glossary translations exist
GLOSSAR_EN_FACTOR = 1.1     # German glossary target for an English key (#324: prefer glossary values)
GLOSSAR_DE_DF_MIN = 1       # German/catalog-native key (synonyms, norms, alloy codes): left out once all its words appear in content fields (excluding `stelle`)
PLAIN_NUMERIC_WEIGHT = 0.5  # bare dimension numbers ("48", "30", "40") must not outweigh the topic; exact row lookup belongs to knowledge_lookup (#523, #539)
WERTE_MAX_TF = 3            # cap repeated words across table rows in `werte` so large dimension tables are not penalized (#539)

# Everyday German dimension adjectives mapped to their catalog noun equivalents (bypassing short-word <5 limit) (#539)
_DE_ADJ_NOUNS = {
    "tief": ("tiefe", "einschraubtiefe", "gewindetiefe", "nuttiefe", "bohrungstiefe"),
    "hart": ("haerte", "mindesthaerte"),
    "heiss": ("temperatur", "fuegetemperatur"),
    "duenn": ("mindestwandstaerke", "wandstaerke"),
}

# Pure measurement units: never stemmed and never selected as the question's core concept (#539)
_UNITS = set("""
mm cm dm m km um nm inch inches ft mil
kg g mg t lb lbs oz
n kn mn lbf nmm
pa kpa mpa gpa bar mbar psi ksi
a ma ka v mv kv w kw mw hz khz mhz ghz ohm
deg degree degrees grad rad celsius kelvin fahrenheit
h hr hrs min sec ms us rpm umin
percent prozent
""".split())

# Prefixes marking a following number as a class, grade or designation rather than a mm dimension
_NON_DIM_PRE = set("festigkeitsklasse klasse property grade typ type form din iso en vdi astm sae aisi aw gjl gjs".split())

_STOP = set("""
a an and are as at be by can do does for from how i if in into is it its me my of on or should so than that the this
to use what when where which why will with without you your get need much many must best good make made per like
also any about there their them then they we our keep back backing out under know final matter exist styles next
check long more between before after around onto even still already too very just really actually work works take put
give leave stay change changes choose pick add adding avoid estimate five two three four regular
aber als am an auf aus bei bin bis da das dass dem den der des die doch du ein eine einem einen einer eines er es
fuer gibt habe hat ich ihr im in ist ja kann mit nach nicht noch nur ob oder sich sie sind so soll sollte ueber um
und unter vom von vor was welche welchen welcher welches wenn wie wir wird zu zum zur muss darf brauche nehme
mache wieviel wieviele wo wann warum werden wurde gilt gibt's man mein meine moeglich sein
ohne damit worauf achte reicht nimmt sonst waehle waehlt braucht lege rechne aendert beachten viel viele
""".split())

_TOKEN = re.compile(r"[a-z]+\d+(?:x\d+(?:\.\d+)?)?|\d+(?:[.,]\d+)*|[a-z][a-z0-9]*")
_PASSES_TOK = re.compile(r"[a-z]+|\d+(?:\.\d+)?")
_MM_RANGE_RE = re.compile(r"(?<![.\d])(\d+(?:[.,]\d+)?)\s*(?:\.\.|bis|-)\s*(\d+(?:[.,]\d+)?)\s*mm\b", re.I)
_PLAIN_RANGE_RE = re.compile(r"(?<![.\d])(\d+(?:[.,]\d+)?)\s*(?:\.\.|bis)\s*(\d+(?:[.,]\d+)?)(?![.\d])")
_DE_STEM_SUFFIXES = (
    "ungen", "ische", "ischen", "ischer", "iertes", "ierten",
    "ung", "heit", "keit", "isch", "ten", "tem", "ter", "tes",
)


def normalize(text: str) -> str:
    t = text.lower().replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    t = re.sub(r"\b(din|iso|en|vdi|astm|sae)\s+(\d)", r"\1\2", t)  # din 912 -> din912
    t = re.sub(r"\b(\d{2})-(\d)\s?ph\b", r"ph\1x\2", t)  # 17-4PH is one name, not the sizes 17 and 4 (#539)
    t = re.sub(r"\bdie (width|opening|casting|cast)\b", r"die\1", t)  # the tool, not the German article (a stop word) (#423)
    return t


_HYPHENED = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b")


_NORM = re.compile(r"(?:din|iso|en|vdi|astm|sae)\d")
# a material's own name or number in a question: 6061, 1.4301, 304 stainless, s355, 17-4ph (not M8, not a norm, not a bearing 62xx/63xx)
_DESIGNATION = re.compile(r"\b(?:(?!6[23])\d{4}|\d\.\d{4}|(?:aisi )?\d{3} stainless(?: steel)?|aisi \d{3,4}|s\d{3}|\d+-\dph)\b")


def _join_hyphens(text: str) -> str:
    """o-ring -> "oring o ring", 35-mm-welle -> "35 mm welle": skip joined form starting with a digit (would split into bogus tail)."""
    def _rep(m: re.Match) -> str:
        s = m.group(0)
        joined = s.replace("-", "")
        spaced = s.replace("-", " ")
        return spaced if joined[0].isdigit() else (joined + " " + spaced)
    return _HYPHENED.sub(_rep, text)


def _raw_tokens(text: str) -> List[str]:
    """Normalized non-stopword tokens including 1- and 2-char tokens (for multi-word glossary keys)."""
    out = []
    for tok in _TOKEN.findall(_join_hyphens(normalize(text))):
        tok = tok.replace(",", ".")
        if tok in _STOP:
            continue
        out.append(tok)
    return out


def tokens(text: str) -> List[str]:
    return [tok for tok in _raw_tokens(text) if not (tok.isalpha() and len(tok) < 3)]


def _table_text(tabelle: Any) -> List[str]:
    """Flatten an optional `tabelle` into searchable strings (headers, aliases, keys and mm ranges).

    Each row contributes its key and present column labels so BM25 term frequencies (capped at WERTE_MAX_TF)
    and field lengths stay comparable to entries whose rows still sit in `werte`."""
    if not isinstance(tabelle, dict):
        return []
    parts: List[str] = [str(tabelle.get("norm", "")), str(tabelle.get("kurzname", ""))]
    parts.extend(str(a) for a in tabelle.get("alias") or [])
    key_defs = [s for s in (tabelle.get("schluessel") or []) if isinstance(s, dict) and "spalte" in s]
    val_defs = [c for c in (tabelle.get("spalten") or []) if isinstance(c, dict) and "spalte" in c]
    for col in key_defs + val_defs:
        parts.extend((str(col.get("spalte", "")), str(col.get("name", "")), str(col.get("einheit", ""))))
    for row in tabelle.get("zeilen") or []:
        if not isinstance(row, dict):
            continue
        for s in key_defs:
            v = row.get(s["spalte"])
            unit = s.get("einheit", "")
            if isinstance(v, dict):
                lo = v.get("ueber") if "ueber" in v else v.get("ab")
                hi = v.get("bis") if "bis" in v else v.get("unter")
                if lo is not None and hi is not None:
                    parts.append(f"{s['name']} >{lo}..{hi} {unit}".strip())
                elif lo is not None:
                    parts.append(f"{s['name']} {'ueber' if 'ueber' in v else 'ab'} {lo} {unit}".strip())
                elif hi is not None:
                    parts.append(f"{s['name']} {'bis' if 'bis' in v else 'unter'} {hi} {unit}".strip())
            elif v is not None:
                parts.append(f"{s['spalte']} {v} {unit}".strip())
        for c in val_defs:
            if c["spalte"] in row:
                parts.append(f"{c['name']} {c['spalte']} {c.get('einheit', '')}".strip())
    return parts


def _field_texts(entry: Dict[str, Any]) -> Dict[str, str]:
    gb = entry.get("geltungsbereich") or {}
    gb_parts = []
    for v in gb.values():
        if isinstance(v, list):
            gb_parts.extend(str(x) for x in v)
        elif isinstance(v, str):
            gb_parts.append(v)
    werte = []
    for w in entry.get("werte") or []:
        werte.append(str(w.get("name", "")))
        werte.append(str(w.get("einheit", "")))
    werte.extend(_table_text(entry.get("tabelle")))
    return {
        "id": entry.get("id", "").replace("_", " "),
        "aussage": entry.get("aussage", ""),
        "geltungsbereich": " ".join(gb_parts),
        "werte": " ".join(werte),
        "begruendung": entry.get("begruendung", "") or "",
        "ausnahmen": entry.get("ausnahmen", "") or "",
        "stelle": " ".join(str(q.get("stelle", "")) for q in entry.get("quellen") or []),
    }


class Index:
    """BM25F index over a list of catalog entries."""

    def __init__(self, entries: List[Dict[str, Any]]):
        self.entries = entries
        self.tf: List[Dict[str, float]] = []
        lengths = []
        df: Dict[str, int] = {}
        content_df: Dict[str, int] = {}
        self.ranges: List[List[Tuple[float, float]]] = []
        for e in entries:
            tf: Dict[str, float] = {}
            length = 0.0
            content_toks = set()
            rlist: List[Tuple[float, float]] = []
            gb_groesse = " ".join(str(x) for x in ((e.get("geltungsbereich") or {}).get("groesse") or []))
            for m in _PLAIN_RANGE_RE.finditer(gb_groesse):
                try:
                    lo, hi = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
                    if lo < hi and hi <= 500:
                        rlist.append((lo, hi))
                except ValueError:
                    pass
            for field, text in _field_texts(e).items():
                w = FIELDS[field]
                if field in ("aussage", "geltungsbereich", "werte"):
                    for m in _MM_RANGE_RE.finditer(text):
                        try:
                            lo, hi = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
                            if lo < hi and hi <= 500:
                                rlist.append((lo, hi))
                        except ValueError:
                            pass
                seen_werte: Dict[str, int] = {}
                for tok in tokens(text):
                    if field == "werte":
                        c = seen_werte.get(tok, 0)
                        if c >= WERTE_MAX_TF:
                            continue
                        seen_werte[tok] = c + 1
                    tf[tok] = tf.get(tok, 0.0) + w
                    if not (field == "werte" and re.fullmatch(r"\d+(?:\.\d+)?", tok)):
                        length += w
                    if field != "stelle":
                        content_toks.add(tok)
            self.ranges.append(rlist)
            self.tf.append(tf)
            lengths.append(length)
            for tok in tf:
                df[tok] = df.get(tok, 0) + 1
            for tok in content_toks:
                content_df[tok] = content_df.get(tok, 0) + 1
        self.df = df
        self.content_df = content_df
        self.n = len(entries)
        self.avg_len = (sum(lengths) / len(lengths)) if lengths else 1.0
        self.lengths = lengths
        self.vocab = sorted(df)
        self._expand_cache: Dict[Tuple[str, bool], List[Tuple[str, float]]] = {}

    def idf_of(self, docs: int) -> float:
        return math.log(1 + (self.n - docs + 0.5) / (docs + 0.5))

    def expand(self, term: str, allow_backward: bool = True) -> List[Tuple[str, float]]:
        """Vocabulary tokens a query term matches, with a factor (1 exact, less for stems and compounds)."""
        key = (term, allow_backward)
        if key in self._expand_cache:
            return self._expand_cache[key]
        out: Dict[str, float] = {}
        if term in self.df:
            out[term] = 1.0
        if term in _UNITS:
            res = sorted(out.items(), key=lambda x: -x[1])
            self._expand_cache[key] = res
            return res
        if term in _DE_ADJ_NOUNS:
            for i, tgt in enumerate(_DE_ADJ_NOUNS[term]):
                fac = STEM_FACTOR if i == 0 else COMPOUND_FACTOR
                if tgt in self.df:
                    out[tgt] = max(out.get(tgt, 0), fac)
                if i == 0:
                    for t in self.vocab:
                        if t != tgt and t.isalpha() and (t.startswith(tgt) or t.endswith(tgt)):
                            out[t] = max(out.get(t, 0), COMPOUND_FACTOR)
        if term.isalpha() and len(term) >= 5:
            stem = None
            for suf in _DE_STEM_SUFFIXES:
                if len(term) - len(suf) >= 5 and term.endswith(suf):
                    stem = term[:-len(suf)]
                    break
            if stem is None:
                stem = term[:max(5, len(term) - 2)] if len(term) >= 6 else term
            alt_stem = None
            if stem.startswith("ge") and len(stem) >= 6:
                alt_stem = stem[2:]
                if alt_stem.endswith("t") and len(alt_stem) >= 6:
                    alt_stem = alt_stem[:-1]
            for t in self.vocab:
                if t == term or not t.isalpha():
                    continue
                if len(stem) >= 5 and t.startswith(stem) and len(t) - len(term) <= 3:
                    out[t] = max(out.get(t, 0), STEM_FACTOR)
                elif alt_stem and t.startswith(alt_stem) and len(alt_stem) >= 5 and len(t) - len(alt_stem) <= 3:
                    out[t] = max(out.get(t, 0), STEM_FACTOR)
                elif len(t) > len(term) and (t.startswith(term) or t.endswith(term) or (len(term) >= 6 and term in t)):
                    out[t] = max(out.get(t, 0), COMPOUND_FACTOR)
                elif allow_backward and len(t) >= 5 and len(term) > len(t) and (
                    (len(t) >= 8 and term.startswith(t))
                    or (term not in self.df and term.endswith(t))
                    or (not term.startswith(t) and len(t) >= 6 and t in term)
                ):
                    out[t] = max(out.get(t, 0), COMPOUND_FACTOR)
        res = sorted(out.items(), key=lambda x: -x[1])
        self._expand_cache[key] = res
        return res

@lru_cache(maxsize=1)
def _glossar() -> Tuple[Dict[str, Tuple[Tuple[str, ...], ...]], Dict[str, Tuple[Tuple[str, ...], ...]]]:
    """Normalized glossary split into (en, de): key token string -> tuple of target token tuples.

    ``de`` holds German synonyms, shop-talk and catalog-native codes/norms/materials; ``en`` holds English terms.
    """
    if not GLOSSAR.is_file():
        return {}, {}
    raw = json.loads(GLOSSAR.read_text(encoding="utf-8"))
    if isinstance(raw.get("en"), dict) and isinstance(raw.get("de"), dict):
        en_raw, de_raw = raw["en"], raw["de"]
    else:
        en_raw, de_raw = raw, {}

    def _tgt_parts(v: str) -> Tuple[str, ...]:
        """Tokenize a target value without duplicating hyphen-joined and split forms in the same conjunction."""
        out_parts: List[str] = []
        for word in normalize(v).split():
            if "-" in word:
                joined = word.replace("-", "")
                parts = tokens(word.replace("-", " "))
                if len(parts) <= 1:
                    out_parts.extend(tokens(joined) or _raw_tokens(joined))
                else:
                    out_parts.extend(parts)
            else:
                out_parts.extend(tokens(word) or _raw_tokens(word))
        return tuple(out_parts)

    def _norm(section: Dict[str, List[str]], forbidden: Optional[Set[Tuple[str, ...]]] = None) -> Dict[str, Tuple[Tuple[str, ...], ...]]:
        blocked = forbidden or set()
        out: Dict[Tuple[str, ...], List[Tuple[str, ...]]] = {}
        for key, values in section.items():
            # Keep 1- and 2-char tokens in keys so "ip rating" or "tr thread" does not collapse into "rating"/"thread".
            k = tuple(_raw_tokens(key)) or tuple(normalize(key).split())
            if not k:
                continue
            clean_vs = [p for p in (_tgt_parts(v) for v in values) if p]
            out.setdefault(k, []).extend(clean_vs)
            # Also register the split form of hyphenated keys (when no part is a stopword) so queries match both when
            # the joined token is absent from index.df (e.g. k-factor, e-clip) and when typed with spaces (o ring gland).
            if "-" in key:
                spaced = key.replace("-", " ")
                k_parts = tuple(_raw_tokens(spaced))
                if (len(k_parts) >= 2 and k_parts != k and k_parts not in blocked
                        and not any(t in _STOP for t in _TOKEN.findall(normalize(spaced)))):
                    out.setdefault(k_parts, []).extend(clean_vs)
        return {" ".join(k): tuple(dict.fromkeys(v)) for k, v in out.items()}

    en = _norm(en_raw)
    de = _norm(de_raw, {tuple(k.split()) for k in en})
    return en, de


def _add_glossary_targets(members: List[Tuple[str, float]], targets: Tuple[Tuple[str, ...], ...], tgt_w: float) -> None:
    """Keep multi-word targets together as space-joined conjunctions so distinguishing numbers (e.g. 'aisi 304') stay required."""
    for target in targets:
        members.append((" ".join(target), tgt_w))


def _concepts(question: str, index: Optional["Index"] = None) -> List[List[Tuple[str, float]]]:
    """Group the question into concepts: each is a list of (term, weight) whose best match counts once."""
    raw = _raw_tokens(question)
    toks = []
    for n, t in enumerate(raw):
        # a hyphenated word comes joined and then in parts: keep the joined one only when the catalog knows it
        if index is not None and t not in index.df and any(t == "".join(raw[n + 1:n + 1 + k]) for k in range(2, 5)):
            continue
        toks.append(t)
    en_gl, de_gl = _glossar()
    if index is not None:
        # English keys stay active regardless of catalog df; German/code keys switch off once the catalog uses them in
        # content fields (excluding source headings in `stelle`) (#285, #324, #332)
        de_active = {
            k: v for k, v in de_gl.items()
            if not all(
                index.content_df.get(w, 0) >= GLOSSAR_DE_DF_MIN
                for w in ([t for t in k.split() if not (t.isalpha() and len(t) < 3)] or k.split())
            )
        }
    else:
        de_active = de_gl
    gl = {**en_gl, **de_active}
    concepts: List[List[Tuple[str, float]]] = []
    # glossary keys made only of stop words ("back out", "backing out") never survive the stop filter above: find them in
    # the unfiltered word sequence, while the words stay stop words elsewhere ("work out the stress" must not turn into
    # a rare, heavily weighted "out") (#354)
    words = [t.replace(",", ".") for t in _TOKEN.findall(_join_hyphens(normalize(question)))]
    for n in (3, 2):
        for j in range(len(words) - n + 1):
            ph = " ".join(words[j:j + n])
            if ph in gl and all(t in _STOP for t in words[j:j + n]):
                members = [(t, GLOSSAR_EN_RAW_FACTOR if ph in en_gl else 1.0) for t in words[j:j + n]]
                tgt_w = GLOSSAR_EN_FACTOR if ph in en_gl else GLOSSAR_FACTOR
                _add_glossary_targets(members, gl[ph], tgt_w)
                concepts.append(members)
    i = 0
    while i < len(toks):
        # longest glossary phrase starting here (up to four words)
        hit = None
        for n in (4, 3, 2, 1):
            if i + n <= len(toks) and " ".join(toks[i:i + n]) in gl:
                hit = n
                break
        if hit:
            ph = " ".join(toks[i:i + hit])
            phrase = [t for t in toks[i:i + hit] if not (t.isalpha() and len(t) < 3)]
            is_en = ph in en_gl
            raw_w = GLOSSAR_EN_RAW_FACTOR if is_en else 1.0
            tgt_w = GLOSSAR_EN_FACTOR if is_en else GLOSSAR_FACTOR
            if is_en and len(phrase) >= 2:
                members = [(" ".join(phrase), raw_w)]
            else:
                members = [(t, raw_w) for t in phrase]
            _add_glossary_targets(members, gl[ph], tgt_w)
            if members:
                concepts.append(members)
            i += hit
        else:
            if not (toks[i].isalpha() and len(toks[i]) < 3):
                concepts.append([(toks[i], 1.0)])
            i += 1
    # the same concept twice (repeated word) counts once
    seen, uniq = set(), []
    for c in concepts:
        key = tuple(sorted(set(t for t, _ in c)))
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


# compounds that say no more than their first part: not missing where an entry has that (#423)
_SAME = {"kernlochdurchmesser": "kernloch", "vorlochdurchmesser": "vorloch"}
_PLAIN_NUM = re.compile(r"\d+(?:\.\d+)?")


def _is_plain_number(concept: List[Tuple[str, float]]) -> bool:
    return len(concept) == 1 and bool(_PLAIN_NUM.fullmatch(concept[0][0]))


def _is_dimension_number(concept: List[Tuple[str, float]], en_gl: Dict[str, Any], de_gl: Dict[str, Any]) -> bool:
    """True for bare dimension numbers, excluding 4+ digit alloy/norm numbers and glossary material codes (e.g. '6061', '304')."""
    if not _is_plain_number(concept):
        return False
    tok = concept[0][0]
    if tok in de_gl or tok in en_gl:
        return False
    if tok.isdigit() and len(tok) >= 4:
        return False
    return True


def _mm_range_nums(question: str) -> Set[str]:
    """Numbers in the question eligible for mm-scope range matching (followed by mm or unitless without a class/norm prefix)."""
    nq = normalize(question).replace("-", " ")
    toks = [(m.group(0).replace(",", "."), m.start(), m.end()) for m in _TOKEN.finditer(nq)]
    allowed: Set[str] = set()
    for i, (tok, _st, en) in enumerate(toks):
        if not _PLAIN_NUM.fullmatch(tok):
            continue
        if nq[en:en + 3].lstrip().startswith(("°", "%")):
            continue
        nxt = toks[i + 1][0] if i + 1 < len(toks) else ""
        prv = toks[i - 1][0] if i > 0 else ""
        if nxt == "mm":
            allowed.add(tok)
            continue
        if nxt in _UNITS:
            continue
        if prv in _NON_DIM_PRE or re.fullmatch(r"m\d+", prv):
            continue
        allowed.add(tok)
    return allowed


def _concept_postings(index: Index, concept: List[Tuple[str, float]],
                      range_nums: Optional[Set[str]] = None) -> Tuple[Dict[int, Tuple[float, str]], float, Set[int], Set[int]]:
    """Per entry the weighted term frequency of the concept's best matching term with the catalog word that matched,
    the concept's idf, the set of entries with a direct (non-compound) alphanumeric match, and the set of entries that hold
    the whole word (``blech`` does not hold ``kupferblech``, ``zylinderschraube`` holds ``schraube``)."""
    docs: Dict[int, Tuple[float, str]] = {}
    direct: Set[int] = set()
    whole: Set[int] = set()
    en_gl, de_gl = _glossar()
    plain_num = _is_dimension_number(concept, en_gl, de_gl)
    for term, w in concept:
        allow_bw = (w == 1.0 or w == GLOSSAR_EN_RAW_FACTOR)
        parts = term.split()
        if len(parts) == 1:
            for tok, f in index.expand(term, allow_backward=allow_bw):
                fac = w * f
                # the 6 and 4 of "ti-6al-4v" stand in every other entry: digits only prove a concept that is a number
                is_whole = (f > COMPOUND_FACTOR or len(tok) > len(term)) and (not tok.isdigit() or concept[0][0].isdigit())
                is_direct = fac >= DIRECT_MATCH_MIN and (any(ch.isalpha() for ch in tok) or ("." in tok and len(tok) >= 4))
                for d, tf in enumerate(index.tf):
                    x = tf.get(tok)
                    if x:
                        if is_whole or _SAME.get(term) == tok:
                            whole.add(d)
                        if is_direct:
                            direct.add(d)
                        if x * fac > docs.get(d, (0.0, ""))[0]:
                            docs[d] = (x * fac, tok)
        else:
            part_matches: List[Dict[int, Tuple[float, str, bool, bool]]] = []
            for p in parts:
                pm: Dict[int, Tuple[float, str, bool, bool]] = {}
                for tok, f in index.expand(p, allow_backward=False):
                    fac = w * f
                    is_whole = f > COMPOUND_FACTOR or len(tok) > len(p)
                    is_direct = fac >= DIRECT_MATCH_MIN and (any(ch.isalpha() for ch in tok) or ("." in tok and len(tok) >= 4))
                    for d, tf in enumerate(index.tf):
                        x = tf.get(tok)
                        if x:
                            cur = pm.get(d)
                            val = x * fac
                            if cur is None or val > cur[0]:
                                pm[d] = (val, tok, is_whole, is_direct)
                            else:
                                pm[d] = (cur[0], cur[1], cur[2] or is_whole, cur[3] or is_direct)
                part_matches.append(pm)
            if part_matches:
                common = set.intersection(*(set(pm) for pm in part_matches))
                for d in common:
                    rarest_pm = min(part_matches, key=len)
                    val = min(pm[d][0] for pm in part_matches)
                    tok = rarest_pm[d][1]
                    if all(pm[d][2] for pm in part_matches):
                        whole.add(d)
                    if any(pm[d][3] for pm in part_matches):
                        direct.add(d)
                    if val > docs.get(d, (0.0, ""))[0]:
                        docs[d] = (val, tok)
    if plain_num and range_nums is not None and concept[0][0] in range_nums:
        val = float(concept[0][0])
        for d, rlist in enumerate(getattr(index, "ranges", ())):
            if any(lo <= val <= hi for lo, hi in rlist):
                whole.add(d)
                if d not in docs:
                    docs[d] = (1.5, concept[0][0])
    num_w = PLAIN_NUMERIC_WEIGHT if plain_num else 1.0
    idf = (index.idf_of(len(docs)) if docs else index.idf_of(0)) * num_w
    return docs, idf, direct, whole


def _tokens_match(needle: List[str], haystack: List[str]) -> bool:
    """True when every token in needle matches a token in haystack (exact, or alpha prefix >= 3 chars)."""
    return bool(needle) and all(
        any(ht == nt or (nt.isalpha() and len(nt) >= 3 and ht.startswith(nt)) for ht in haystack)
        for nt in needle
    )


# filter values an agent writes -> words of `geltungsbereich` (#423); narrower than the glossary, whose "druck" would let in
# "Druckbehälterbau"
_FILTER_WORDS = {
    "aluminum": ["aluminium"], "stainless steel": ["edelstahl"], "stainless": ["edelstahl"], "steel": ["stahl"],
    "mild steel": ["baustahl"], "structural steel": ["baustahl"], "spring steel": ["federstahl"], "cast iron": ["gusseisen", "grauguss"],
    "brass": ["messing"], "copper": ["kupfer"], "titanium": ["titan"], "rubber": ["elastomer", "kautschuk"],
    "plastic": ["kunststoff", "kunststoffe", "thermoplaste"], "plastics": ["kunststoff", "kunststoffe", "thermoplaste"],
    "metal": ["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"], "metals": ["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"],
    "metall": ["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"], "nylon": ["pa", "pa6"], "polyamid": ["pa", "pa6"], "polyamide": ["pa", "pa6"],
    "cast aluminum": ["aluguss", "aluminium"], "cast aluminium": ["aluguss", "aluminium"],
    "milling": ["fraesen"], "cnc milling": ["fraesen"], "turning": ["drehen"], "cnc turning": ["drehen"], "machining": ["zerspanung", "cnc-fraesen", "cnc-drehen", "fraesen", "drehen"],
    "cnc": ["cnc-fraesen", "cnc-drehen", "zerspanung"], "zerspanung": ["cnc-fraesen", "cnc-drehen", "fraesen", "drehen"], "drilling": ["bohren"], "reaming": ["reiben"], "grinding": ["schleifen"],
    "3d printing": ["3d-druck", "fdm-druck", "fff"], "3d print": ["3d-druck", "fdm-druck", "fff"], "fdm": ["fdm-druck", "3d-druck", "fff"],
    "injection molding": ["spritzguss"], "injection moulding": ["spritzguss"], "spritzgiessen": ["spritzguss"],
    "bending": ["biegen"], "sheet metal": ["blechbearbeitung"], "punching": ["stanzen"], "laser cutting": ["laserschneiden"],
    "welding": ["schweissen"], "casting": ["sandguss", "kokillenguss", "druckguss", "feinguss", "giessen", "guss"], "bonding": ["kleben"], "gluing": ["kleben"],
    "press fitting": ["einpressen"], "thread cutting": ["gewindeschneiden"], "tapping": ["gewindeschneiden"], "assembly": ["montage"],
}


@lru_cache(maxsize=64)
def _filter_words(want: str) -> Tuple[str, ...]:
    """The value itself and the catalog's words for each part of it, longest first ("stainless steel" is not also "steel")."""
    w = normalize(want).strip()
    out, rest = [w], f" {' '.join(w.replace('-', ' ').split())} "
    for key in sorted(_FILTER_WORDS, key=len, reverse=True):
        if f" {key} " in rest:
            out += _FILTER_WORDS[key]
            rest = rest.replace(f" {key} ", " | ")
    return tuple(dict.fromkeys(out))


def _in_scope(vals: List[Any], want: str) -> bool:
    for cand in _filter_words(want):
        wtoks = _PASSES_TOK.findall(cand)
        for v in vals:
            nv = normalize(str(v))
            if cand == nv:
                return True
            vtoks = _PASSES_TOK.findall(nv)
            if _tokens_match(wtoks, vtoks) or _tokens_match(vtoks, wtoks):
                return True
    return False


def _passes(entry: Dict[str, Any], key: str, want: Optional[str]) -> bool:
    if not want:
        return True
    vals = (entry.get("geltungsbereich") or {}).get(key) or []
    return not vals or _in_scope(vals, want)  # a general entry applies to every material and process


_INDEX: Dict[int, Index] = {}


def _freeze(val: Any) -> Any:
    """Convert nested JSON-like values in `geltungsbereich` into hashable tuples for cache keys."""
    if isinstance(val, list):
        return tuple(_freeze(x) for x in val)
    if isinstance(val, dict):
        return tuple((str(k), _freeze(v)) for k, v in sorted(val.items(), key=lambda kv: str(kv[0])))
    if isinstance(val, (set, frozenset)):
        return frozenset(_freeze(x) for x in val)
    return val


def _entries_sig(entries: List[Dict[str, Any]]) -> int:
    """Content signature over indexed fields so repeated katalog.load() calls reuse the cached Index."""
    parts = []
    for e in entries:
        gb = e.get("geltungsbereich") or {}
        parts.append((
            e.get("id", ""),
            e.get("aussage", ""),
            e.get("begruendung", "") or "",
            e.get("ausnahmen", "") or "",
            _freeze(gb),
            tuple((str(w.get("name", "")), str(w.get("einheit", ""))) for w in (e.get("werte") or [])),
            _freeze(e.get("tabelle")),
            tuple(str(q.get("stelle", "")) for q in (e.get("quellen") or [])),
        ))
    return hash(tuple(parts))


def index_for(entries: List[Dict[str, Any]]) -> Index:
    key = _entries_sig(entries)
    idx = _INDEX.get(key)
    if idx is None:
        if len(_INDEX) >= 4:
            _INDEX.clear()
        idx = _INDEX[key] = Index(entries)
    return idx


def _passes_floor(r: Dict[str, Any], non_num_concepts: int, direct_hits: Set[int],
                  min_score: float, has_question_norm: bool = False) -> bool:
    if min_score <= 0 or len(r["nn_matched"]) >= non_num_concepts:
        return True
    if r["nn_score"] < min_score:
        return False
    # a norm number in the question is no chance hit: "general tolerance ISO 2768" finds iso2768 and nothing else (#423)
    has_norm = has_question_norm and any(_NORM.match(t) for t in r["matched"])
    if non_num_concepts >= MIN_CONCEPTS_MULTI and len(r["nn_matched"]) < MIN_MATCHES_MULTI and not has_norm:
        return False
    if (non_num_concepts >= MIN_CONCEPTS_MANY and len(set(r["nn_matched"])) <= MIN_MATCHES_MULTI
            and r["nn_score"] < MIN_SCORE_MANY and not has_norm):
        return False
    if non_num_concepts >= 2 and r["_d"] not in direct_hits:
        return False
    return True


def suche(question: str, entries: List[Dict[str, Any]], limit: int = 5, material: Optional[str] = None,
          process: Optional[str] = None, ids: Optional[Iterable[str]] = None,
          min_coverage: float = MIN_COVERAGE, min_score: float = MIN_SCORE) -> List[Dict[str, Any]]:
    """Rank catalog entries for a question. Returns dicts with id, score and coverage, best first.

    `ids` restricts the result to these entry ids (area filter of the caller). Returns ``[]`` when ``min_score > 0`` and
    the best hit is a weak partial match (score below ``min_score``, only one distinct matched catalog word on a
    question with at least ``MIN_CONCEPTS_MULTI`` concepts, or no direct non-compound alphanumeric match on a
    multi-concept question). The same floor drops weaker partial hits on later ranks, and every remaining hit below
    the weak threshold or without the material designation asked for (6061, 1.4301) is marked ``weak: True`` (#539)."""
    index = index_for(entries)
    concepts = _concepts(question, index)
    if not concepts:
        return []
    allowed = set(ids) if ids is not None else None
    range_nums = _mm_range_nums(question)
    has_question_norm = bool(_NORM.search(normalize(question)))
    en_gl, de_gl = _glossar()
    scores: Dict[int, float] = {}
    non_num_scores: Dict[int, float] = {}
    covered: Dict[int, float] = {}
    matched: Dict[int, List[str]] = {}
    non_num_matched: Dict[int, List[str]] = {}
    direct_hits: Set[int] = set()
    total_idf = 0.0
    # the words of the question behind each concept (the glossary's targets carry another weight than the question's own words)
    labels = [" ".join(dict.fromkeys(t for t, w in c if w == c[0][1])) for c in concepts]
    labels = [re.sub(r"\bph(\d+)x(\d)\b", r"\1-\2ph", x) for x in labels]  # as the question wrote it
    # "1000 mm", "5000 N", "1500 U/min" are quantities, not material numbers
    quantities = {n for n, u in re.findall(r"\b(\d{4})\s*([a-z]+|°|1/min)", normalize(question)) if u in _UNITS or u in ("u", "°", "1/min")}
    holders: List[Set[int]] = []
    concept_meta: List[Tuple[float, bool, bool]] = []
    for i, c in enumerate(concepts):
        is_num = _is_dimension_number(c, en_gl, de_gl)
        is_unit = all(w in _UNITS for w in labels[i].split())
        docs, idf, direct, whole = _concept_postings(index, c, range_nums)
        holders.append(whole)
        concept_meta.append((idf, is_num, is_unit))
        if not docs:
            continue  # a word the catalog never uses (verbs, filler, foreign words) says nothing either way
        total_idf += idf
        direct_hits.update(direct)
        for d, (tf, tok) in docs.items():
            norm = K1 * (1 - B + B * index.lengths[d] / index.avg_len)
            sc = idf * tf * (K1 + 1) / (tf + norm)
            scores[d] = scores.get(d, 0.0) + sc
            if not is_num and not is_unit:
                non_num_scores[d] = non_num_scores.get(d, 0.0) + sc
                non_num_matched.setdefault(d, []).append(tok)
            covered[d] = covered.get(d, 0.0) + idf
            matched.setdefault(d, []).append(tok)  # the catalog word that matched, not the question word
    non_num_concepts = sum(1 for _, is_num, is_unit in concept_meta if not is_num and not is_unit)
    out = []
    for d, s in scores.items():
        e = entries[d]
        cov = covered[d] / total_idf if total_idf else 0.0
        if cov < min_coverage:
            continue
        if allowed is not None and e["id"] not in allowed:
            continue
        if not (_passes(e, "werkstoff", material) and _passes(e, "verfahren", process)):
            continue
        nn_s = non_num_scores.get(d, 0.0)
        if e.get("pruefstatus") == "nicht_belegt":
            s *= UNPROVEN_FACTOR
            nn_s *= UNPROVEN_FACTOR
        out.append({"id": e["id"], "score": round(s * cov ** COVERAGE_POWER, 3),
                    "nn_score": round(nn_s * cov ** COVERAGE_POWER, 3), "coverage": round(cov, 2),
                    "matched": matched[d], "nn_matched": non_num_matched.get(d, []),
                    "missing": [labels[i] for i in range(len(concepts)) if d not in holders[i] and labels[i] not in _FILLER], "_d": d})
    out.sort(key=lambda r: (-r["score"], r["id"]))
    if not out or not _passes_floor(out[0], non_num_concepts, direct_hits, min_score, has_question_norm):
        return []
    filtered = [r for r in out if _passes_floor(r, non_num_concepts, direct_hits, min_score, has_question_norm)]
    if min_score > 0:
        for r in filtered:
            is_weak = len(r["matched"]) < len(concepts) and r["score"] < WEAK_SCORE and len(r["matched"]) < WEAK_SHARE * len(concepts)
            # another alloy's value is the dangerous neighbour; any other absent word is only listed in `missing`: the rarest
            # word of a question is often a verb or a synonym, and marking its absence flagged most of the right answers (#539)
            if is_weak or any(_DESIGNATION.search(m) for m in r["missing"] if m not in quantities):
                r["weak"] = True
    return [{k: v for k, v in r.items() if k not in ("_d", "nn_score", "nn_matched")} for r in filtered[:limit]]


# ---------------------------------------------------------------- answer format for agents

ZITAT_MAX = 200
MAX_CELLS = 400  # values of a table that full_entry shows; larger ones come from the user's own sources (#594)
AUSSAGE_SEARCH_MAX = 170
WERTE_SEARCH_MAX = 4
FULL_HITS = 3  # hits with values, scope and source; the rest only id and statement
NOTE_RELATION = {"widerspricht": "conflicting statement: compare scope and source before using either"}


def _short(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _wert(w: Dict[str, Any]) -> str:
    if "wert" in w:
        v = str(w["wert"])
    elif "bereich" in w:
        v = "–".join(str(x) for x in w["bereich"])
    else:
        v = "?"
    unit = w.get("einheit", "")
    return f"{w.get('name', '')}: {v}{(' ' + unit) if unit and unit != '-' else ''}"


def _dicke(d: Dict[str, Any]) -> str:
    """One row of `dickenbereiche`: "blech up to 50 mm: R_p02_min 460, R_m_min 530 (DIN EN 485-2)"."""
    vals = ", ".join(f"{k} {v}" for k, v in d.items() if k not in ("form", "bis_mm", "ueber_mm", "norm", "quelle") and v is not None)
    over = f"over {d['ueber_mm']:g} " if d.get("ueber_mm") is not None else ""
    upto = f"up to {d['bis_mm']:g} mm" if d.get("bis_mm") is not None else ("mm" if over else "any thickness")
    return f"{d.get('form', '')} {over}{upto}: {vals} ({d.get('norm', '')})".strip()


def _scope(entry: Dict[str, Any]) -> Dict[str, List[str]]:
    gb = entry.get("geltungsbereich") or {}
    return {k: v for k, v in gb.items() if isinstance(v, list) and v}


def _source(entry: Dict[str, Any]) -> Optional[Dict[str, str]]:
    for q in entry.get("quellen") or []:
        src = {k: str(q[k]) for k in ("url", "werk", "auflage", "stelle") if q.get(k)}
        if src:
            return src
    return None


def hit(entry: Dict[str, Any], score: Dict[str, Any], dossiers: Optional[Dict[str, List[str]]] = None,
        area: Optional[str] = None, question: str = "") -> Dict[str, Any]:
    """Compact search hit: statement, values, scope, status, one source; never a quote.

    Values whose name shares a word with the question (``M8``, ``Aluminium``) come first."""
    werte = list(entry.get("werte") or [])
    qt = set(tokens(question))
    if qt:
        werte.sort(key=lambda w: -len(qt & set(tokens(str(w.get("name", ""))))))
    out: Dict[str, Any] = {"id": entry["id"]}
    if area:
        out["area"] = area
    out["aussage"] = _short(entry.get("aussage", ""), AUSSAGE_SEARCH_MAX)
    tab = entry.get("tabelle")
    if werte:
        out["werte"] = [_wert(w) for w in werte[:WERTE_SEARCH_MAX]]
        if len(werte) > WERTE_SEARCH_MAX:
            out["werte"].append(f"… {len(werte) - WERTE_SEARCH_MAX} more (knowledge_entry)")
    elif not tab:
        out["nur_regel"] = True  # a rule without documented values
    if isinstance(tab, dict):
        ks_names = ", ".join(s["spalte"] for s in tab.get("schluessel") or [])
        cs_names = ", ".join(c["spalte"] for c in tab.get("spalten") or [])
        out["tabelle"] = f"{tab.get('norm', '')} ({len(tab.get('zeilen') or [])} rows; keys: {ks_names}; cols: {cs_names}; use knowledge_lookup)"
    if entry.get("dickenbereiche"):
        out["dickenbereiche"] = "strength depends on thickness and product form: read knowledge_entry before using a value"
    scope = {k: v[:4] + (["…"] if len(v) > 4 else []) for k, v in _scope(entry).items() if k != "verfahren"}
    if scope:
        out["geltungsbereich"] = scope
    out["pruefstatus"] = entry.get("pruefstatus")
    src = _source(entry)
    if src:
        if "stelle" in src:
            src["stelle"] = _short(src["stelle"], 70)
        out["quelle"] = src
    if entry.get("_privat"):
        out["privat"] = True
    if dossiers and dossiers.get(entry["id"]):
        out["dossier"] = dossiers[entry["id"]]
    out["score"] = score["score"]
    if score.get("weak"):
        out["weak"] = True
    if score.get("missing"):
        out["missing"] = score["missing"]
    return out


def neighbours(entry_id: str, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Direct neighbours over `beziehungen`, outgoing and incoming."""
    by_id = {e["id"]: e for e in entries}
    out = []
    for b in by_id[entry_id].get("beziehungen") or []:
        t = by_id.get(b["ziel"])
        n = {"typ": b["typ"], "richtung": "aus", "id": b["ziel"], "aussage": _short(t["aussage"], 160) if t else None}
        if t and t.get("_privat"):
            n["privat"] = True
        if b["typ"] == "ersetzt":
            n["hinweis"] = f"this entry replaces {b['ziel']}: use this one"
        elif b["typ"] in NOTE_RELATION:
            n["hinweis"] = NOTE_RELATION[b["typ"]]
        out.append(n)
    for e in entries:
        for b in e.get("beziehungen") or []:
            if b["ziel"] == entry_id and e["id"] != entry_id:
                n = {"typ": b["typ"], "richtung": "ein", "id": e["id"], "aussage": _short(e["aussage"], 160)}
                if e.get("_privat"):
                    n["privat"] = True
                if b["typ"] == "ersetzt":
                    n["hinweis"] = f"this entry is superseded by {e['id']}: use that one"
                elif b["typ"] in NOTE_RELATION:
                    n["hinweis"] = NOTE_RELATION[b["typ"]]
                out.append(n)
    return out


def _shown_table(tab: Dict[str, Any]) -> Dict[str, Any]:
    """The table, or the start of one with more than MAX_CELLS values."""
    rows, width = tab["zeilen"], len(tab["schluessel"]) + len(tab["spalten"])
    keep = max(3, MAX_CELLS // width)
    return tab if len(rows) <= keep else {**tab, "zeilen": rows[:keep], "gekuerzt": f"the first {keep} of {len(rows)} rows, look up the others by their keys"}


def full_entry(entry_id: str, entries: List[Dict[str, Any]], area: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The whole entry for an agent: quotes shortened, private quotes and file names never."""
    e = next((x for x in entries if x["id"] == entry_id), None)
    if e is None:
        return None
    privat = bool(e.get("_privat"))
    out: Dict[str, Any] = {"id": e["id"]}
    if area:
        out["area"] = area
    for k in ("aussage", "begruendung", "ausnahmen", "haerte", "pruefstatus", "herkunft"):
        if e.get(k):
            out[k] = e[k]
    out["werte"] = [_wert(w) for w in e.get("werte") or []]
    if e.get("tabelle"):
        out["tabelle"] = _shown_table(e["tabelle"])
    if e.get("dickenbereiche"):
        out["dickenbereiche"] = [_dicke(d) for d in e["dickenbereiche"]]
    out["geltungsbereich"] = _scope(e)
    quellen = []
    for q in e.get("quellen") or []:
        src = {k: q[k] for k in ("url", "werk", "auflage", "stelle", "abgerufen") if q.get(k)}
        if q.get("zitat") and not privat:
            src["zitat"] = _short(q["zitat"], ZITAT_MAX)
        quellen.append(src)
    out["quellen"] = quellen
    if privat:
        out["privat"] = True
    out["nachbarn"] = neighbours(entry_id, entries)
    return out


def areas(folder: Optional[Path] = None) -> Dict[str, str]:
    """Entry id -> area (the first folder under katalog/eintraege, or under the private folder of
    MECHVANE_KATALOG_EXTRA; a private file directly in that folder has the area "privat"; the user's own sources have "own")."""
    from . import katalog, sources
    roots = [Path(folder)] if folder else [katalog.DEFAULT_CATALOG_DIR]
    extra = None if folder else katalog.extra_dir()
    if extra is not None:
        roots.append(extra)
    out: Dict[str, str] = {}
    for root in roots:
        private = root == extra
        for p in sorted(root.rglob("*.json")):
            if p.name == "schema.json" or p.name.endswith((".pages.json", ".offset.json")) or (p.parent == root and not private):
                continue
            try:
                eid = json.loads(p.read_text(encoding="utf-8"))["id"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if eid not in out:  # a public id wins, as in katalog.load
                out[eid] = "privat" if p.parent == root else p.relative_to(root).parts[0]
    own = None if folder else sources.folder_from_env()
    if own is not None:
        for e in sources.load(own)[0]:
            out.setdefault(e["id"], sources.AREA)
    return out


def dossier_map(dossiers: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Entry id -> ids of the dossiers whose guiding questions cite it."""
    out: Dict[str, List[str]] = {}
    for d in dossiers:
        for q in d.get("leitfragen") or []:
            for x in q.get("eintraege") or []:
                if d["id"] not in out.setdefault(x, []):
                    out[x].append(d["id"])
    return out


def search_tool(question: str, entries: List[Dict[str, Any]], dossiers: List[Dict[str, Any]], area: Optional[str] = None,
                material: Optional[str] = None, process: Optional[str] = None, limit: int = 5) -> Dict[str, Any]:
    """Result of the MCP tool knowledge_search."""
    limit = max(1, min(int(limit), 10))
    amap = areas()
    ids = None
    if area:
        a = normalize(area)
        ids = [i for i, x in amap.items() if normalize(x) == a]
        if not ids:
            return {"error": f"no area {area!r}", "areas": sorted(set(amap.values()))}
    by_id = {e["id"]: e for e in entries}
    ranked = suche(question, entries, limit, material=material, process=process, ids=ids)
    dm = dossier_map(dossiers)
    hits = []
    for n, r in enumerate(ranked):
        if n < FULL_HITS:
            hits.append(hit(by_id[r["id"]], r, dm, amap.get(r["id"]), question))
        else:  # further hits stay short to keep the answer small
            short = {"id": r["id"], "aussage": _short(by_id[r["id"]]["aussage"], 140), "score": r["score"]}
            if r.get("weak"):
                short["weak"] = True
            if r["missing"]:
                short["missing"] = r["missing"]
            if by_id[r["id"]].get("_privat"):
                short["privat"] = True
            hits.append(short)
    out: Dict[str, Any] = {"hits": hits}
    if not ranked:
        out["note"] = ("nothing in the catalog covers this question: rephrase once with other technical terms, "
                       "otherwise call knowledge_gap before answering from general knowledge")
    else:
        if ranked[0].get("weak"):
            out["weak"] = True
        out["note"] = (("probably a gap, the best hit shares few words with the question. " if ranked[0].get("weak") else "")
                       + "candidates ranked by words, not meaning. `missing`: question words absent; if size, material or part is listed "
                       "or values do not cover it, call knowledge_gap, never carry over a neighbour. `weak: true` on a hit flags a "
                       "missing material designation or weak match. No `missing` is no proof: check size and material. knowledge_entry gives the whole entry")
    unknown = [f"{name} {want!r}" for name, key, want in (("material", "werkstoff", material), ("process", "verfahren", process))
               if want and not any(_in_scope((e.get("geltungsbereich") or {}).get(key) or [], want) for e in entries)]
    if unknown:
        out["note"] = (f"no entry is scoped to {' or '.join(unknown)}: only entries without such a scope were searched; ask again without "
                       "the filter or with another name (Aluminium, Stahl, CNC-Fräsen, 3D-Druck). " + out["note"])
    return out
