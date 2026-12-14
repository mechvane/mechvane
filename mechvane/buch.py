"""Private book search (#280): a local full-text index over the page text of books the user owns.

Nothing of a book is part of Mechvane: the page cache (`<stem>.pages.json`, one string per PDF page, written by
`tools/book_check.py --index` with pdftotext) and the index built from it (`<stem>.fts.sqlite`) live in the folder named by
MECHVANE_BOOK_DIR, outside the repository, the export and the wheel. Without that folder the tools say so and do nothing.

Only works the user cleared for use by models are indexed: the folder holds `buecher.json`,
{"<stem>": {"werk": "...", "auflage": "..."}}, one key per `<stem>.pages.json`; works whose license forbids it (DENY) are
never indexed, even when listed. The index uses SQLite FTS5 with the trigram tokenizer,
so a word also matches inside German compounds (Einschraubtiefe in Mindesteinschraubtiefe) and with any case.

    python3 -m mechvane.buch index            # build or rebuild the index next to each cleared page cache
    python3 -m mechvane.buch search "Einschraubtiefe Aluminium" [--limit 5]
    python3 -m mechvane.buch page 345         # printed page (or --pdf N)
"""

import contextlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

BOOK_DIR_ENV = "MECHVANE_BOOK_DIR"

CLEARED = "buecher.json"
# Never indexed, whatever buecher.json says (publisher terms exclude use by models).
DENY = re.compile(r"tabellenbuch", re.IGNORECASE)

SNIPPET = 320          # characters per hit
PAGE_MAX = 8000        # characters of one page returned by page()
CANDIDATES = 80        # FTS hits re-ranked by term coverage
# pages that list every term (bibliography, index, table of contents) go behind the content pages
_LIST_HEADS = re.compile(r"^(Literatur|Sachwortverzeichnis|Inhaltsverzeichnis|Inhalt)\b", re.IGNORECASE)

_STOP = set("""der die das den dem des ein eine einer eines einem einen und oder für fuer mit von bei beim im in an am auf aus
zu zum zur ist sind wird werden wie was welche welcher welches wann wo ob nicht nur auch noch als bis so man ich mir mein
the an and or for with of at in on to is are be how what which when where does do can i my it its by from that this""".split())

_HEADER_NUM = re.compile(r"^\s*(\d{1,4})\s{3,}\S|\S\s{3,}(\d{1,4})\s*$")


def book_dir() -> Path | None:
    raw = os.environ.get(BOOK_DIR_ENV, "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.is_dir() else None


def _printed_page(text: str) -> tuple[int | None, str]:
    """Printed page number and running head from the first non-empty line ("66      3 Festigkeitsberechnung" or
    "3.4  Festigkeitsrelevante Faktoren   65")."""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    m = _HEADER_NUM.search(first)
    if not m:
        return None, ""
    num = int(m.group(1) or m.group(2))
    head = re.sub(r"\s{2,}", " ", first.strip())
    head = re.sub(rf"^{num}\s+|\s+{num}$", "", head).strip()
    return num, head


def _consistent_numbers(nums: list[int | None]) -> list[tuple[int | None, bool]]:
    """(printed page, estimated) per PDF page. A number read from the head line counts when its offset to the PDF page
    agrees (within 2: the offset shifts at chapter openers) with at least half of up to three numbered neighbours on each
    side, so a table value read as page number drops out. Every page after the first counted one without a number (chapter
    openers, landscape tables) gets an estimated number (see below) and is marked as such."""
    off = [None if n is None else i - n for i, n in enumerate(nums)]
    idx = [i for i, o in enumerate(off) if o is not None]
    keep: list[int | None] = [None] * len(nums)
    for k, i in enumerate(idx):
        near = [off[j] for j in idx[max(0, k - 3):k] + idx[k + 1:k + 4]]
        if not near or 2 * sum(abs(off[i] - o) <= 2 for o in near) >= len(near):
            keep[i] = nums[i]
    # a gap takes the offset of the next counted page (the offset shifts at the end of a gap: the chapter opener belongs
    # to the chapter that follows); after the last counted page the offset of the one before
    out: list[tuple[int | None, bool]] = [(None, False)] * len(nums)
    first = next((i for i, n in enumerate(keep) if n is not None), None)
    nxt = None
    for i in range(len(nums) - 1, -1, -1):
        if keep[i] is not None:
            nxt = i - keep[i]
            out[i] = (keep[i], False)
        elif first is not None and i > first:
            if nxt is None:
                prev = next(j for j in range(i - 1, -1, -1) if keep[j] is not None)
                nxt_or_prev = prev - keep[prev]
            else:
                nxt_or_prev = nxt
            out[i] = (i - nxt_or_prev, True)
    return out


def _clean(text: str) -> str:
    """Join words hyphenated at a line end and drop control characters pdftotext leaves for symbols."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n\s*([a-zäöüß])", r"\1\2", text)
    return re.sub(r"[\x00-\x08\x0b-\x1f]", " ", text)


def _terms(query: str) -> tuple[list[str], list[str]]:
    """(terms of three or more characters for the index, short tokens such as M8 or H7 for the re-ranking)."""
    words = re.findall(r"[0-9a-zäöüß][0-9a-zäöüß.,/×x\-]*", query.lower())
    words = [w.strip(".,-/") for w in words]
    long_, short = [], []
    for w in words:
        if not w or w in _STOP:
            continue
        (long_ if len(w) >= 3 else short).append(w)
    return list(dict.fromkeys(long_)), list(dict.fromkeys(short))


def _index_path(pages_json: Path) -> Path:
    return pages_json.with_name(pages_json.name.replace(".pages.json", ".fts.sqlite"))


def books(folder: Path | None = None) -> dict:
    """{stem: {werk, auflage}} of the works cleared in `folder`/buecher.json (empty without the file)."""
    folder = folder or book_dir()
    f = folder / CLEARED if folder else None
    if not f or not f.is_file():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        if not isinstance(v, dict):
            continue
        werk, auflage = str(v.get("werk") or k), str(v.get("auflage") or "")
        if not DENY.search(f"{k} {werk}"):
            out[k] = {"werk": werk, "auflage": auflage}
    return out


def _cleared(folder: Path) -> list[Path]:
    return [folder / f"{stem}.pages.json" for stem in books(folder) if (folder / f"{stem}.pages.json").is_file()]


def build_index(folder: Path | None = None, log=print) -> list[Path]:
    """Build the index next to every cleared page cache in `folder` (default MECHVANE_BOOK_DIR)."""
    folder = folder or book_dir()
    if folder is None:
        raise RuntimeError(f"{BOOK_DIR_ENV} is not set or not a folder")
    built = []
    for pj in _cleared(folder):
        pages = json.loads(pj.read_text(encoding="utf-8"))
        target = _index_path(pj)
        tmp = target.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        con = sqlite3.connect(tmp)
        con.execute("CREATE TABLE seiten(pdf INTEGER PRIMARY KEY, gedruckt INTEGER, geschaetzt INTEGER, kopf TEXT, text TEXT)")
        con.execute("CREATE VIRTUAL TABLE fts USING fts5(text, content='seiten', content_rowid='pdf', tokenize='trigram')")
        heads = [_printed_page(raw) for raw in pages]
        nums = _consistent_numbers([n for n, _ in heads])
        for i, raw in enumerate(pages):
            con.execute("INSERT INTO seiten VALUES (?,?,?,?,?)", (i + 1, nums[i][0], int(nums[i][1]), heads[i][1], _clean(raw)))
        con.execute("INSERT INTO fts(fts) VALUES ('rebuild')")
        con.commit()
        con.close()
        os.replace(tmp, target)
        built.append(target)
        log(f"{target.name}: {len(pages)} pages")
    return built


def _open(stem: str, folder: Path) -> sqlite3.Connection | None:
    p = folder / f"{stem}.fts.sqlite"
    return sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True) if p.is_file() else None


def _status() -> tuple[Path | None, list[str], str | None]:
    folder = book_dir()
    if folder is None:
        return None, [], f"no private book folder: set {BOOK_DIR_ENV} to the folder with the book's page cache"
    stems = [s for s in books(folder) if (folder / f"{s}.fts.sqlite").is_file()]
    if not stems:
        return folder, [], f"no book index in {folder}: list the work in {CLEARED} and run `python3 -m mechvane.buch index`"
    return folder, stems, None


def _pattern(term: str) -> str:
    """Terms of three or more letters match inside words (compounds); shorter ones (M8, H7, d) only as whole tokens."""
    t = re.escape(term)
    return t if len(term) >= 3 else rf"(?<![0-9a-zäöüß]){t}(?![0-9a-zäöüß])"


def _cluster(low: str, needles: list[str]) -> tuple[int, int]:
    """(most distinct terms within one passage, where that passage starts) in a lower-cased page."""
    occ = sorted((m.start(), n) for n in needles for m in re.finditer(_pattern(n), low))
    best, at = 0, 0
    for i, (pos, _) in enumerate(occ):
        seen = {n for p, n in occ[i:] if p < pos + SNIPPET * 2 // 3}
        if len(seen) > best:
            best, at = len(seen), pos
    return best, at


def _snippet(text: str, needles: list[str]) -> str:
    """The passage of SNIPPET characters that holds the most distinct query terms."""
    at = _cluster(text.lower(), needles)[1]
    start = max(0, at - SNIPPET // 3)
    s = re.sub(r"\s+", " ", text[start:start + SNIPPET]).strip()
    return ("… " if start else "") + s + " …"


def search(query: str, limit: int = 5) -> dict:
    """Pages of the cleared books that match `query`, best first, each with printed page, running head and a short passage."""
    folder, stems, err = _status()
    if err:
        return {"error": err, "hits": []}
    long_, short = _terms(query)
    if not long_:
        return {"error": "the query needs at least one word of three or more letters", "hits": []}
    match = " OR ".join('"' + w.replace('"', '""') + '"' for w in long_)
    limit = max(1, min(int(limit), 10))
    cleared = books(folder)
    hits = []
    for stem in stems:
        con = _open(stem, folder)
        if con is None:
            continue
        with contextlib.closing(con):
            rows = con.execute(
            "SELECT s.pdf, s.gedruckt, s.geschaetzt, s.kopf, s.text, bm25(fts) FROM fts JOIN seiten s ON s.pdf = fts.rowid "
            "WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT ?", (match, CANDIDATES)).fetchall()
        for pdf, printed, est, head, text, bm in rows:
            low = text.lower()
            covered = sum(w in low for w in long_)
            covered += 0.5 * sum(re.search(_pattern(w), low) is not None for w in short)
            # list pages and unnumbered front matter only when nothing else matches
            listing = bool(_LIST_HEADS.match(head or "")) or printed is None
            near = _cluster(low, long_ + short)[0]
            hits.append((listing, covered + near, -bm, stem, pdf, printed, head, text, covered, est))
    hits.sort(key=lambda h: (h[0], -h[1], -h[2]))
    needles = long_ + short
    out = []
    for _, _, _, stem, pdf, printed, head, text, covered, est in hits[:limit]:
        b = cleared[stem]
        out.append({"buch": stem, "werk": b["werk"], "auflage": b["auflage"], "seite": printed, "pdf_seite": pdf, "kopf": head,
                    **({"seite_geschaetzt": True} if est else {}), "begriffe": round(covered, 1), "ausschnitt": _snippet(text, needles)})
    return {"query": query, "terms": needles, "hits": out,
            "note": "private source: cite as literature (work, edition, page); public catalog values need a free source"}


def page(seite: int | None = None, pdf: int | None = None, book: str | None = None) -> dict:
    """Text of one page, by printed page number (`seite`) or PDF page (`pdf`)."""
    folder, stems, err = _status()
    if err:
        return {"error": err}
    stem = book or stems[0]
    if stem not in stems:
        return {"error": f"unknown book {stem!r}", "books": stems}
    con = _open(stem, folder)
    if con is None:
        return {"error": f"no index for {stem!r}: run `python3 -m mechvane.buch index`"}
    if pdf is None and seite is None:
        con.close()
        return {"error": "give seite (printed page) or pdf"}
    with contextlib.closing(con):
        if pdf is not None:
            row = con.execute("SELECT pdf, gedruckt, kopf, text, geschaetzt FROM seiten WHERE pdf = ?", (int(pdf),)).fetchone()
        else:
            row = con.execute("SELECT pdf, gedruckt, kopf, text, geschaetzt FROM seiten WHERE gedruckt = ? "
                              "ORDER BY geschaetzt, pdf LIMIT 1", (int(seite),)).fetchone()
    if row is None:
        return {"error": "no such page"}
    b = books(folder)[stem]
    text = row[3]
    return {"buch": stem, "werk": b["werk"], "auflage": b["auflage"], "seite": row[1], "pdf_seite": row[0], "kopf": row[2],
            "text": text[:PAGE_MAX], "gekuerzt": len(text) > PAGE_MAX,
            **({"seite_geschaetzt": True} if row[4] else {})}


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m mechvane.buch", description="Private book search (#280)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=5)
    p = sub.add_parser("page")
    p.add_argument("seite", type=int, nargs="?")
    p.add_argument("--pdf", type=int)
    p.add_argument("--buch", help="book id (stem) from a search hit; default the first indexed book")
    a = ap.parse_args(argv)
    if a.cmd == "index":
        build_index()
        return 0
    res = search(a.query, a.limit) if a.cmd == "search" else page(a.seite, a.pdf, a.buch)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if "error" not in res else 1


if __name__ == "__main__":
    sys.exit(main())
