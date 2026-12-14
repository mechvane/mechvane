"""Read-only search over the knowledge catalog for agents (#285).

Ranks entries with BM25 over weighted fields (statement, scope, value names, id words, reasoning; never the quotes, they
are in other languages and would pull unrelated entries). Query words also match German compounds and inflections
(``schraube`` finds ``zylinderschraube`` and ``schrauben``), hyphenated words count joined and in parts, sizes and
norms are kept as tokens (``m8``, ``8.8``, ``h7``, ``din912``), and an English and shop-talk glossary
(``data/katalog_glossar.json``, written from the catalog side without the evaluation set) maps question words the
catalog does not use onto its words. Each question word together with its translations counts once (a concept).

Questions whose best partial match is too weak (score below ``MIN_SCORE``, or only one matched catalog word for a
multi-concept question) return no hits so the calling agent can rephrase or call ``knowledge_gap`` (#332). Otherwise
each hit names the catalog words it matched and the calling agent judges whether it answers the question.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

GLOSSAR = Path(__file__).with_name("data") / "katalog_glossar.json"

# share of the question's known concepts (weighted by idf) that must be found in an entry; 0 = do not filter by coverage
MIN_COVERAGE = 0.0
# empty-result threshold for partial matches (#332): when not every question concept matched the best hit, return nothing
# if its score stays below MIN_SCORE or if a question with at least MIN_CONCEPTS_MULTI concepts matched fewer than
# MIN_MATCHES_MULTI distinct catalog words; pass min_score=0 to disable
MIN_SCORE = 2.0
MIN_CONCEPTS_MULTI = 3
MIN_MATCHES_MULTI = 2

FIELDS = {  # field -> weight
    "id": 2.0,
    "aussage": 1.5,
    "geltungsbereich": 2.0,
    "werte": 1.0,
    "begruendung": 0.6,
    "ausnahmen": 0.4,
    "stelle": 0.4,
}
K1, B = 1.2, 0.6
STEM_FACTOR = 0.9      # shared prefix: schraube ~ schrauben
COMPOUND_FACTOR = 0.6  # schraube in zylinderschraube, trapezgewinde in trapezgewindespindel
GLOSSAR_FACTOR = 0.85       # translated or synonym word
GLOSSAR_DE_DF_MIN = 1       # German/catalog-native key (synonyms, norms, alloy codes): left out once all its words appear in content fields (excluding `stelle`)
GLOSSAR_EN_DF_MIN = 2       # minimum document frequency before an English glossary key is left out (guard for tiny catalogs)
GLOSSAR_EN_DF_SHARE = 0.01  # English key: left out once all its words occur in at least this share of catalog entries (#332)

_STOP = set("""
a an and are as at be by can do does for from how i if in into is it its me my of on or should so than that the this
to use what when where which why will with without you your get need much many must best good make made per like
also any about there their them then they we our
aber als am an auf aus bei bin bis da das dass dem den der des die doch du ein eine einem einen einer eines er es
fuer gibt habe hat ich ihr im in ist ja kann mit nach nicht noch nur ob oder sich sie sind so soll sollte ueber um
und unter vom von vor was welche welchen welcher welches wenn wie wir wird zu zum zur muss darf brauche nehme
mache wieviel wieviele wo wann warum werden wurde gilt gibt's man mein meine moeglich sein
""".split())

_TOKEN = re.compile(r"[a-z]+\d+(?:x\d+(?:\.\d+)?)?|\d+(?:[.,]\d+)*|[a-z][a-z0-9]*")


def normalize(text: str) -> str:
    t = text.lower().replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    t = re.sub(r"\b(din|iso|en|vdi|astm|sae)\s+(\d)", r"\1\2", t)  # din 912 -> din912
    return t


_HYPHENED = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b")


def _join_hyphens(text: str) -> str:
    """o-ring -> "oring o ring", 80-mm-mass -> "80mmmass 80 mm mass": the joined word and its parts."""
    return _HYPHENED.sub(lambda m: m.group(0).replace("-", "") + " " + m.group(0).replace("-", " "), text)


def tokens(text: str) -> List[str]:
    out = []
    for tok in _TOKEN.findall(_join_hyphens(normalize(text))):
        tok = tok.replace(",", ".")
        if tok in _STOP:
            continue
        if tok.isalpha() and len(tok) < 3:
            continue
        out.append(tok)
    return out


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
        for e in entries:
            tf: Dict[str, float] = {}
            length = 0.0
            content_toks = set()
            for field, text in _field_texts(e).items():
                w = FIELDS[field]
                for tok in tokens(text):
                    tf[tok] = tf.get(tok, 0.0) + w
                    length += w
                    if field != "stelle":
                        content_toks.add(tok)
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
        self._expand_cache: Dict[str, List[Tuple[str, float]]] = {}

    def idf_of(self, docs: int) -> float:
        return math.log(1 + (self.n - docs + 0.5) / (docs + 0.5))

    def expand(self, term: str) -> List[Tuple[str, float]]:
        """Vocabulary tokens a query term matches, with a factor (1 exact, less for stems and compounds)."""
        if term in self._expand_cache:
            return self._expand_cache[term]
        out: Dict[str, float] = {}
        if term in self.df:
            out[term] = 1.0
        if term.isalpha() and len(term) >= 5:
            pre = term[:max(4, len(term) - 2)] if len(term) >= 6 else term
            for t in self.vocab:
                if t == term or not t.isalpha():
                    continue
                if t.startswith(pre) and abs(len(t) - len(term)) <= 3:
                    out[t] = max(out.get(t, 0), STEM_FACTOR)
                elif len(t) > len(term) and term in t:
                    out[t] = max(out.get(t, 0), COMPOUND_FACTOR)
                elif len(t) >= 6 and len(term) > len(t) and t in term:
                    out[t] = max(out.get(t, 0), COMPOUND_FACTOR)
        res = sorted(out.items(), key=lambda x: -x[1])
        self._expand_cache[term] = res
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

    def _norm(section: Dict[str, List[str]]) -> Dict[str, Tuple[Tuple[str, ...], ...]]:
        out: Dict[Tuple[str, ...], List[Tuple[str, ...]]] = {}
        for key, values in section.items():
            k = tuple(tokens(key)) or tuple(normalize(key).split())
            if not k:
                continue
            vs = [tuple(tokens(v)) for v in values]
            out.setdefault(k, []).extend(v for v in vs if v)
        return {" ".join(k): tuple(v) for k, v in out.items()}

    return _norm(en_raw), _norm(de_raw)


def _glossar_en_df_min(n: int) -> int:
    """Minimum document frequency at which an English glossary key is switched off for a catalog of size n."""
    return max(GLOSSAR_EN_DF_MIN, math.ceil(n * GLOSSAR_EN_DF_SHARE))


def _concepts(question: str, index: Optional["Index"] = None) -> List[List[Tuple[str, float]]]:
    """Group the question into concepts: each is a list of (term, weight) whose best match counts once."""
    raw = tokens(question)
    toks = []
    for n, t in enumerate(raw):
        # a hyphenated word comes joined and then in parts: keep the joined one only when the catalog knows it
        if index is not None and t not in index.df and any(t == "".join(raw[n + 1:n + 1 + k]) for k in range(2, 5)):
            continue
        toks.append(t)
    en_gl, de_gl = _glossar()
    if index is not None:
        # German/catalog-native keys switch off once the catalog uses them in content fields (excluding source headings in `stelle`);
        # English keys stay active until their words reach a relative share of the catalog (#285, #332)
        en_min = _glossar_en_df_min(index.n)
        gl = {k: v for k, v in en_gl.items() if not all(index.df.get(w, 0) >= en_min for w in k.split())}
        for k, v in de_gl.items():
            if not all(index.content_df.get(w, 0) >= GLOSSAR_DE_DF_MIN for w in k.split()):
                gl[k] = v
    else:
        gl = {**en_gl, **de_gl}
    concepts: List[List[Tuple[str, float]]] = []
    i = 0
    while i < len(toks):
        # longest glossary phrase starting here (up to four words)
        hit = None
        for n in (4, 3, 2, 1):
            if i + n <= len(toks) and " ".join(toks[i:i + n]) in gl:
                hit = n
                break
        if hit:
            phrase = toks[i:i + hit]
            members: List[Tuple[str, float]] = [(t, 1.0) for t in phrase] if hit == 1 else []
            for target in gl[" ".join(phrase)]:
                # a multi-word target ("iso 4762") counts through its rarest word below; take all its words
                members.extend((t, GLOSSAR_FACTOR) for t in target)
            if hit > 1:
                # the words of the phrase keep their own match as well
                members.extend((t, 1.0) for t in phrase)
            concepts.append(members)
            i += hit
        else:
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


def _concept_postings(index: Index, concept: List[Tuple[str, float]]) -> Tuple[Dict[int, Tuple[float, str]], float]:
    """Per entry the weighted term frequency of the concept's best matching term with the catalog word that matched,
    and the concept's idf."""
    docs: Dict[int, Tuple[float, str]] = {}
    for term, w in concept:
        for tok, f in index.expand(term):
            fac = w * f
            for d, tf in enumerate(index.tf):
                x = tf.get(tok)
                if x and x * fac > docs.get(d, (0.0, ""))[0]:
                    docs[d] = (x * fac, tok)
    idf = index.idf_of(len(docs)) if docs else index.idf_of(0)
    return docs, idf


def _passes(entry: Dict[str, Any], key: str, want: Optional[str]) -> bool:
    if not want:
        return True
    vals = (entry.get("geltungsbereich") or {}).get(key) or []
    if not vals:
        return True  # a general entry applies to every material and process
    w = normalize(want)
    return any(w in normalize(str(v)) or normalize(str(v)) in w for v in vals)


_INDEX: Dict[int, Index] = {}


def index_for(entries: List[Dict[str, Any]]) -> Index:
    key = id(entries)
    idx = _INDEX.get(key)
    if idx is None or idx.entries is not entries:
        _INDEX.clear()
        idx = _INDEX[key] = Index(entries)
    return idx


def suche(question: str, entries: List[Dict[str, Any]], limit: int = 5, material: Optional[str] = None,
          process: Optional[str] = None, ids: Optional[Iterable[str]] = None,
          min_coverage: float = MIN_COVERAGE, min_score: float = MIN_SCORE) -> List[Dict[str, Any]]:
    """Rank catalog entries for a question. Returns dicts with id, score and coverage, best first.

    `ids` restricts the result to these entry ids (area filter of the caller). Returns ``[]`` when ``min_score > 0`` and
    the best hit is a weak partial match (score below ``min_score``, or only one distinct matched catalog word on a
    question with at least ``MIN_CONCEPTS_MULTI`` concepts)."""
    index = index_for(entries)
    concepts = _concepts(question, index)
    if not concepts:
        return []
    allowed = set(ids) if ids is not None else None
    scores: Dict[int, float] = {}
    covered: Dict[int, float] = {}
    matched: Dict[int, List[str]] = {}
    total_idf = 0.0
    for c in concepts:
        docs, idf = _concept_postings(index, c)
        if not docs:
            continue  # a word the catalog never uses (verbs, filler, foreign words) says nothing either way
        total_idf += idf
        for d, (tf, tok) in docs.items():
            norm = K1 * (1 - B + B * index.lengths[d] / index.avg_len)
            scores[d] = scores.get(d, 0.0) + idf * tf * (K1 + 1) / (tf + norm)
            covered[d] = covered.get(d, 0.0) + idf
            matched.setdefault(d, []).append(tok)  # the catalog word that matched, not the question word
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
        out.append({"id": e["id"], "score": round(s * cov, 3), "coverage": round(cov, 2), "matched": matched[d]})
    out.sort(key=lambda r: (-r["score"], r["id"]))
    if not out:
        return []
    top = out[0]
    if min_score > 0 and len(top["matched"]) < len(concepts):
        if top["score"] < min_score:
            return []
        if len(concepts) >= MIN_CONCEPTS_MULTI and len(set(top["matched"])) < MIN_MATCHES_MULTI:
            return []
    return out[:limit]


# ---------------------------------------------------------------- answer format for agents

ZITAT_MAX = 200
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
    if werte:
        out["werte"] = [_wert(w) for w in werte[:WERTE_SEARCH_MAX]]
        if len(werte) > WERTE_SEARCH_MAX:
            out["werte"].append(f"… {len(werte) - WERTE_SEARCH_MAX} more (knowledge_entry)")
    else:
        out["nur_regel"] = True  # a rule without documented values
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
    if score.get("matched"):
        out["matched"] = score["matched"]
    return out


def neighbours(entry_id: str, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Direct neighbours over `beziehungen`, outgoing and incoming."""
    by_id = {e["id"]: e for e in entries}
    out = []
    for b in by_id[entry_id].get("beziehungen") or []:
        t = by_id.get(b["ziel"])
        n = {"typ": b["typ"], "richtung": "aus", "id": b["ziel"], "aussage": _short(t["aussage"], 160) if t else None}
        if b["typ"] == "ersetzt":
            n["hinweis"] = f"this entry replaces {b['ziel']}: use this one"
        elif b["typ"] in NOTE_RELATION:
            n["hinweis"] = NOTE_RELATION[b["typ"]]
        out.append(n)
    for e in entries:
        for b in e.get("beziehungen") or []:
            if b["ziel"] == entry_id and e["id"] != entry_id:
                n = {"typ": b["typ"], "richtung": "ein", "id": e["id"], "aussage": _short(e["aussage"], 160)}
                if b["typ"] == "ersetzt":
                    n["hinweis"] = f"this entry is superseded by {e['id']}: use that one"
                elif b["typ"] in NOTE_RELATION:
                    n["hinweis"] = NOTE_RELATION[b["typ"]]
                out.append(n)
    return out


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
    MECHVANE_KATALOG_EXTRA; a private file directly in that folder has the area "privat")."""
    from . import katalog
    roots = [Path(folder)] if folder else [katalog.DEFAULT_CATALOG_DIR]
    extra = None if folder else katalog.extra_dir()
    if extra is not None:
        roots.append(extra)
    out: Dict[str, str] = {}
    for root in roots:
        private = root == extra
        for p in sorted(root.rglob("*.json")):
            if p.name == "schema.json" or p.name.endswith(".pages.json") or (p.parent == root and not private):
                continue
            try:
                eid = json.loads(p.read_text(encoding="utf-8"))["id"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if eid not in out:  # a public id wins, as in katalog.load
                out[eid] = "privat" if p.parent == root else p.relative_to(root).parts[0]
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
            short = {"id": r["id"], "aussage": _short(by_id[r["id"]]["aussage"], 140), "score": r["score"],
                     "matched": r["matched"]}
            if by_id[r["id"]].get("_privat"):
                short["privat"] = True
            hits.append(short)
    out: Dict[str, Any] = {"hits": hits}
    if not ranked:
        out["note"] = ("nothing in the catalog covers this question: rephrase once with other technical terms, "
                       "otherwise call knowledge_gap before answering from general knowledge")
    else:
        out["note"] = ("hits are ranked by shared words (`matched`), not by meaning: check that a hit answers the question, "
                       "otherwise call knowledge_gap; read a whole entry with its neighbours with knowledge_entry")
    return out
