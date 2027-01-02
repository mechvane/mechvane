#!/usr/bin/env python3
"""Offline tests for the user's own sources (#594): what `mechvane sources check` takes and refuses, what the store holds and
what the catalog makes of it. All numbers and works here are invented.

Usage: python3 tests/tools/sources_test.py     (the Excel part needs openpyxl and is reported as skipped without it)
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from mechvane import cli, katalog, katalog_suche, sources  # noqa: E402

try:
    import openpyxl
except ImportError:
    openpyxl = None

ITEM = {"title": "Invented works standard", "edition": "2026", "model_may_read": True}
CSV = "#title;Invented grooves\n#place;p. 4\n#key;d\nd [mm];b: width [mm]\n20;3.1\n25;3.6\n"


@contextlib.contextmanager
def folder(files, items=None):
    """A folder with these files, all listed unless `items` says otherwise."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "mine"
        for name, data in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        items = [{"file": n, **ITEM} for n in files] if items is None else items
        root.mkdir(exist_ok=True)
        (root / sources.LIST).write_text(json.dumps({"sources": items}), encoding="utf-8")
        yield root


def verdict(name, data, **item):
    """(status, text) of one listed file."""
    with folder({name: data}, [{"file": name, **ITEM, **item}]) as root:
        [r] = sources.check(root)
        entries, problem = sources.load(root)
        assert problem is None and len(entries) == (r.status == "accepted"), (r, problem)
        return r.status, r.text


def refused(name, data, *words, **item):
    status, text = verdict(name, data, **item)
    assert status == "refused" and all(w in text for w in words), (name, status, text, words)


def rows_of(text, **item):
    with folder({"t.csv": text}, [{"file": "t.csv", **ITEM, **item}]) as root:
        [r] = sources.check(root)
        assert r.status == "accepted", r
        return sources.load(root)[0][0]["tabelle"]


def csv_tables():
    assert rows_of(CSV)["zeilen"] == [{"d": 20, "b": 3.1}, {"d": 25, "b": 3.6}]
    # the forms Excel writes: byte order mark, Windows line ends, tab and comma, decimal comma, trailing separators, quotes
    assert rows_of("\ufeff" + CSV.replace("\n", ";;\r\n").replace("3.", "3,"))["zeilen"] == [{"d": 20, "b": 3.1}, {"d": 25, "b": 3.6}]
    assert rows_of(CSV.replace(";", "\t"))["zeilen"][0] == {"d": 20, "b": 3.1}
    assert rows_of('"#title","Grooves, invented"\n#place,p. 4\n#key,d\nd [mm],b [mm]\n20,3.1\n')["norm"] == "Grooves, invented"
    # several keys, ranges, pairs, empty cells, notes, texts without a unit
    tab = rows_of("#title;T\n#place;p\n#alias;A 1;B 2\n#key;s\n#range;d\ns: size [-];d: axle [mm];F [kN];hint [-];note\n"
                  "M8;>16..25;11..13;dry;only steel\nM8;26..<30;;wet;\nM8;>40;-2e3;;\nM8;<=5;1;;\n")
    assert tab["alias"] == ["A 1", "B 2"] and [k["art"] for k in tab["schluessel"]] == ["exakt", "bereich"]
    assert tab["zeilen"] == [{"s": "M8", "d": {"ueber": 16, "bis": 25}, "F": [11, 13], "hint": "dry", "hinweis": "only steel"},
                             {"s": "M8", "d": {"ab": 26, "unter": 30}, "hint": "wet"}, {"s": "M8", "d": {"ueber": 40}, "F": -2000.0},
                             {"s": "M8", "d": {"bis": 5}, "F": 1}], tab["zeilen"]
    for old, new, *words in (
            ("b: width [mm]", "b", "column 2", "no unit"), ("b: width [mm]", "b []", "no unit"), ("b: width [mm]", "d [mm]", "twice"),
            ("25;3.6", "25;3,6", "decimal comma", "decimal point"), ("3.6", "1.234,5", "line 6", "clear number"), ("3.6", "1 234", "clear number"),
            ("3.6", "01.02.2026", "date"), ("3.6", "2026-02-01", "date"), ("3.6", "1/2/26", "date"), ("3.6", "about 3", "line 6, column 2", "not a number"),
            ("3.6", "4..3", "backwards"), ("3.6", "3.6;7", "3 fields"), ("25;", ";", "no value for the key"), ("25;", "20..25;", "#range"),
            ("#key;d", "#key;x", "'x'"), ("#key;d\n", "", "#key"), ("#key;d", "#range;d", "not a range"), ("#place;p. 4\n", "", "#place"),
            ("#place;p. 4", "#place;p. 4;and 5", "quotes"), ("#title;", "title;", "#title"), ("#key;d", "#kye;d", "unknown line"),
            ("20;3.1", "#place;x", "above the column names"), ("20;3.1\n25;3.6\n", "", "no rows"), ("#key;d", "#key;d\n#key;b", "twice")):
        assert old in CSV, old
        refused("t.csv", CSV.replace(old, new), *words)
    refused("t.csv", CSV.replace("width", "größe").encode("cp1252"), "UTF-8")
    refused("t.csv", CSV + "".join(f"{i};1\n" for i in range(100, 100 + sources.MAX_ROWS)), "rows")
    refused("t.csv", "", "#title")
    # 1.200 is 1200 or 1.2: refused until another number shows which sign is the decimal one
    refused("t.csv", CSV.replace("3.1", "1.200").replace("3.6", "950"), "line 5", "1200 or 1.2")
    refused("t.csv", '#title,T\n#place,p\n#key,d\nd [mm],F [N]\n10,"1,200"\n', "1200 or 1.2")
    assert rows_of(CSV.replace("3.1", "1.200"))["zeilen"][0]["b"] == 1.2
    assert rows_of(CSV.replace("3.1", "1.2000").replace("3.6", "950"))["zeilen"][0]["b"] == 1.2
    # the source names its decimal sign: nothing is unclear any more
    def one(text, decimal):
        return rows_of(CSV.replace("3.1", text).replace("3.6", "7"), decimal=decimal)["zeilen"][0]["b"]
    for text, comma, point in (("1.200", 1200, 1.2), ("1,200", 1.2, 1200), ("1.234.567,5", 1234567.5, None), ("1,234,567.5", None, 1234567.5), ("1'200", 1200, 1200),
                               ("12\u202f500", 12500, 12500), ("3,5", 3.5, None), ("3.5", None, 3.5), ("-1.200", -1200, -1.2), ("1.200..1.500", [1200, 1500], [1.2, 1.5]),
                               ("1.20.300", None, None), ("0.125", None, 0.125), ("950", 950, 950)):
        for decimal, want in ((",", comma), (".", point)):
            if want is None:
                refused("t.csv", CSV.replace("3.1", text).replace("3.6", "7"), "line 5", decimal=decimal)
            else:
                assert one(text, decimal) == want, (text, decimal, one(text, decimal))
    assert rows_of(CSV.replace("3.1", "1.431").replace("[mm]\n", "[-]\n"), decimal=",")["zeilen"][0]["b"] == "1.431"  # a name, not 1431
    refused("t.csv", CSV, '"decimal"', decimal="comma")
    # without a unit a name stays a name, and one text makes the whole column texts
    def column(*cells):
        return [z["x"] for z in rows_of("#title;T\n#place;p\n#key;d\nd [mm];x [-]\n" + "".join(f"{i};{c}\n" for i, c in enumerate(cells)))["zeilen"]]
    assert column("1.4310", "1.7220") == ["1.4310", "1.7220"] and column("0815", "00", "2E1") == ["0815", "00", "2E1"] and column("1.234") == ["1.234"]
    assert column("8.8", "10.9") == [8.8, 10.9] and column("0,10", "0,125", "8") == [0.1, 0.125, 8] and column("8.8", "A2-70") == ["8.8", "A2-70"]
    assert column("1", "2..3") == [1, [2, 3]] and column("1.5", "2,5") == ["1.5", "2,5"]
    # shifted by a decimal comma, swallowed by a quotation mark
    shifted = "#title,T\n#place,p\n#key,d\nd [mm],b [mm],note\n{}\n25,3,x\n"
    refused("t.csv", shifted.format("20,3,1,"), "line 5", "4 fields")
    refused("t.csv", shifted.format("20,3,1"), "line 5", "shifted")
    refused("t.csv", shifted.format('20,3,"a\n21,4,b"'), "line 5", "quotation")
    refused("t.csv", CSV + "20;4\n", "line 7")


def workbook(change=None, rows=None, title="One"):
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = title
    for row in rows or [["#title", "Invented keepers"], ["#place", "sheet 2"], ["#key", "d"], ["d [mm]", "b: width [mm]"], [20, 3.1], [25, 3.6]]:
        ws.append(row)
    if change:
        change(ws)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def excel():
    status, text = verdict("t.xlsx", workbook())
    assert status == "accepted" and "2 rows" in text and "own_t" in text, text

    def put(cell, value, fmt=None):
        def change(ws):
            ws[cell] = value
            if fmt:
                ws[cell].number_format = fmt
        return change

    for change, *words in ((put("B6", datetime.datetime(2026, 2, 1)), "B6", "date"), (put("B6", 0.12, "0.0%"), "B6", "percentage"),
                           (put("B6", "=A6/7"), "B6", "formula"), (put("B6", True), "B6", "not a number"), (put("B6", "#DIV/0!"), "B6", "error value"),
                           (lambda ws: ws.merge_cells("A5:A6"), "merged"), (lambda ws: setattr(ws.row_dimensions[6], "hidden", True), "row 6", "hidden"),
                           (lambda ws: setattr(ws.column_dimensions["B"], "hidden", True), "column B", "hidden"), (put("B4", "b"), "B4", "no unit"),
                           (put("A9000", "x"), "9000")):
        refused("t.xlsx", workbook(change), *words)

    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    raised = CellRichText("25", TextBlock(InlineFont(vertAlign="superscript"), "1"))
    refused("t.xlsx", workbook(put("B6", raised)), "B6", "raised")
    assert verdict("t.xlsx", workbook(put("A1", CellRichText(TextBlock(InlineFont(b=True), "#title")))))[0] == "accepted"
    for fmt, value, *words in (("#,##0,", 12500, "divided"), ("0.0,,", 5e6, "divided"), ('">"0', 5, "text"), ("0;0", -5, "minus"), ('0.0" cm"', 5, "text")):
        refused("t.xlsx", workbook(put("B6", value, fmt)), "B6", *words)
    for fmt, value in (("#,##0.00", 1234.5), ("0;-0", -5), ("0.000", 1.5), ("_-* #,##0.00_-;-* #,##0.00_-", -1.5), ("#,##0_);(#,##0)", -4), ("0.00E+00", 5), ("[Red]0.0", 5)):
        status, text = verdict("t.xlsx", workbook(put("B6", value, fmt)))
        assert status == "accepted", (fmt, text)

    def more(ws):
        ws.parent.create_sheet("Empty")
        two = ws.parent.create_sheet("Zwei ä")
        for row in sources.TEMPLATE_ROWS:
            two.append(row)
        ws.parent.create_sheet("Notes")["A1"] = "no table"
        hidden = ws.parent.create_sheet("Old")
        hidden["A1"], hidden.sheet_state = "x", "hidden"
    with folder({"t.xlsx": workbook(more)}) as root:
        got = {r.text.split(":")[0]: (r.status, r.text) for r in sources.check(root)}
        assert [got[k][0] for k in ("sheet 'One'", "sheet 'Zwei ä'", "sheet 'Notes'", "sheet 'Old'")] == ["accepted", "accepted", "refused", "refused"] and len(got) == 4, got
        assert [e["id"] for e in sources.load(root)[0]] == ["own_t_one", "own_t_zwei_ae"]
    refused("t.xlsx", b"PK no workbook", "not a readable")


def other_forms():
    for name, word in (("a.xls", ".xlsx"), ("a.xlsm", "macros"), ("a.gsheet", "download"), ("a.gdoc", "PDF"), ("a.docx", "PDF"), ("a.PNG", "picture"),
                       ("a.pdf", "not read yet"), ("a.md", "not read yet"), ("a.exe", "not a known form"), ("noending", "not a known form")):
        refused(name, b"x", word)
    entry = sources.TEMPLATE_ENTRY
    assert verdict("e.json", json.dumps(entry))[0] == "accepted"
    refused("e.json", "{", "Expecting")
    refused("e.json", json.dumps({**entry, "werte": [{"name": "x", "wert": 1}]}), "einheit")
    refused("e.json", json.dumps({**entry, "quellen": []}), "")
    for value in ("NaN", "1e999"):
        refused("e.json", json.dumps(entry).replace("1.7,", f"{value},"), "")
    refused("e.json", json.dumps(entry).replace("Example (invented)", "\\ud800"), "cannot be stored")
    refused("e.json", json.dumps({**entry, "quellen": [{"url": "file:///home/x/secret.pdf", "stelle": "p", "zitat": "x", "abgerufen": "2026-01-01"}]}), "http")
    for odd in ("[]", "3", '"x"', "null", "[" * 100000):
        refused("e.json", odd, "")
    public = katalog.load(include_private=False, validate_entries=False)[0]["id"]
    refused("e.json", json.dumps({**entry, "id": public}), "public catalog")


def what_may_be_read():
    refused("t.csv", CSV, "model_may_read", model_may_read=False)
    refused("t.csv", CSV, "model_may_read", model_may_read="yes")
    refused("t.csv", CSV, '"title"', title="")
    refused("t.csv", CSV, '"edition"', edition=None)
    with folder({"in.csv": CSV, "loose.csv": CSV, "notes/n.txt": "x", ".hidden": "x", "~$t.xlsx": "x"}, [
            {"file": "in.csv", **ITEM}, {"file": "./in.csv", **ITEM}, {"file": "../outside.csv", **ITEM}, {"file": "gone.csv", **ITEM}, {**ITEM}]) as root:
        (root.parent / "outside.csv").write_text(CSV)
        got = [(r.status, r.file) for r in sources.check(root)]
        assert got == [("accepted", "in.csv"), ("refused", "./in.csv"), ("refused", "../outside.csv"), ("refused", "gone.csv"), ("refused", "?"),
                       ("not listed", "loose.csv"), ("not listed", "notes/n.txt")], got
        # a link out of the folder is outside too, and the store itself is no source
        with contextlib.suppress(OSError, NotImplementedError):  # Windows without the right to make links
            (root / "link.csv").symlink_to(root.parent / "outside.csv")
            (root / sources.LIST).write_text(json.dumps({"sources": [{"file": "link.csv", **ITEM}]}))
            assert "inside the folder" in sources.check(root)[0].text
        (root / sources.LIST).write_text(json.dumps({"sources": [{"file": f"store/{sources.OVERVIEW}", **ITEM}]}))
        assert "written by this command" in sources.check(root)[0].text
    # two files that give the same id
    # what the list does not clear is never opened, whatever its name
    with folder({"t.csv": CSV}, [{"file": "t.csv", "title": "T", "edition": "1"}]) as root:
        assert sources.check(root)[0].status == "refused" and sources.load(root) == ([], None)
    with folder({"a/t.csv": CSV, "b/t.csv": CSV}) as root:
        assert [r.status for r in sources.check(root)] == ["accepted", "refused"]
    for data in ("{", "[]", '{"sources": {}}', '{"sources": ["a.csv"]}'):
        with folder({}) as root:
            (root / sources.LIST).write_text(data)
            try:
                sources.check(root)
                raise AssertionError(data)
            except sources.Refused as e:
                assert sources.LIST in str(e)


def store():
    secret = {"zitat": "GEHEIMER SATZ", "datei": "/home/someone/geheim.pdf"}
    entry = {**sources.TEMPLATE_ENTRY, "regeln": [{"regel": "min_wall_thickness", "wert": 9}]}
    entry["quellen"] = [{**entry["quellen"][0], **secret}]
    entry["werte"] = [{**entry["werte"][0], **secret}]
    files = {"e.json": json.dumps(entry)}
    big = "#title;Filler {0}\n#place;p\n#key;d\nd [mm];b [mm];note\n" + "".join(f"{i};{i}.5;{'x' * 90}\n" for i in range(4000))
    files.update({f"big{n}.csv": big.replace("{0}", str(n)) for n in range(4)})
    with folder(files) as root:
        assert all(r.status == "accepted" for r in sources.check(root))
        where = root / sources.STORE
        parts = sorted(where.iterdir())
        text = "".join(p.read_text(encoding="utf-8") for p in parts)
        assert len(parts) >= 3 and all(p.stat().st_size <= sources.PART_BYTES for p in parts), [p.stat().st_size for p in parts]
        assert not any(w in text for w in ("GEHEIM", "geheim", "zitat", "datei", "regeln", str(root))), "a quote, a path or a threshold is in the store"
        entries, problem = sources.load(root)
        assert problem is None and len(entries) == 5 and all(e["_privat"] is True and e["_area"] == "own" for e in entries)
        # the same sources give the same store; others replace it and leave no old part
        before = {p.name: p.read_bytes() for p in parts}
        sources.check(root)
        assert {p.name: p.read_bytes() for p in where.iterdir()} == before
        keep = where / "my-notes.txt"
        keep.write_text("mine")
        # a store that is not whole is never used in part
        top = where / sources.OVERVIEW
        whole = top.read_bytes()
        part = next(p for p in where.iterdir() if p.name.startswith("entries-"))
        for path, data, want in ((top, None, sources.NO_STORE), (top, whole[:-9], sources.BROKEN), (top, b"[]", sources.OTHER_FORMAT), (top, b"\xff", sources.BROKEN),
                                 (top, whole.replace(b'"format":1', b'"format":2'), sources.OTHER_FORMAT), (top, whole.replace(b"entries-", b"../trie-"), sources.BROKEN),
                                 (top, b'{"format":1,"stamp":"s","entries":0}', sources.BROKEN), (part, None, sources.BROKEN),
                                 (part, part.read_bytes().replace(b'{"stamp":"', b'{"stamp":"0'), sources.BROKEN), (part, b"[]", sources.BROKEN),
                                 (top, whole.replace(b'"format":1', b'"format":true'), sources.OTHER_FORMAT)):
            old = path.read_bytes()
            path.unlink() if data is None else path.write_bytes(data)
            assert sources.load(root) == ([], want), (path.name, data and data[:60], sources.load(root)[1])
            path.write_bytes(old)
        (root / sources.LIST).write_text(json.dumps({"sources": [{"file": "e.json", **ITEM}]}))
        sources.check(root)
        assert len(list(where.iterdir())) == 3 and keep.read_text() == "mine" and len(sources.load(root)[0]) == 1
        # all together at most TOTAL_BYTES
        limit, sources.TOTAL_BYTES = sources.TOTAL_BYTES, 1_000_000
        try:
            (root / sources.LIST).write_text(json.dumps({"sources": [{"file": f, **ITEM} for f in files]}))
            assert [r.status for r in sources.check(root)].count("refused") == 2
        finally:
            sources.TOTAL_BYTES = limit


def in_the_catalog():
    from mechvane import server
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "mine"
        old = os.environ.pop(sources.ENV, None)
        out = io.StringIO()
        try:
            count = len(katalog.load())
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                assert cli.main(["sources", "check"]) == 2  # no folder named
                assert cli.main(["sources", "check", str(root)]) == 2  # no list
                assert cli.main(["sources", "init", str(root)]) == 0
                (root / "README.md").write_text("mine")
                assert cli.main(["sources", "init", str(root)]) == 0 and (root / "README.md").read_text() == "mine"
                os.environ[sources.ENV] = str(root)
                with warnings.catch_warnings(record=True):
                    warnings.simplefilter("always")
                    got = server.knowledge_search("M8")
                assert got["own_sources"] == sources.NOT_USED + sources.NO_STORE and got["hits"]
                assert cli.main(["sources", "check"]) == 0
            n = 2 + (openpyxl is not None)
            assert f"{n} accepted" in out.getvalue(), out.getvalue()
            assert len(katalog.load()) == count + n and len(katalog.load(include_private=False)) == count
            assert len(katalog.load(path=REPO / "katalog" / "eintraege")) == count if (REPO / "katalog" / "eintraege").is_dir() else True
            assert katalog_suche.areas()["own_example"] == "own"
            got = server.knowledge_lookup(table="Example standard 12", keys={"d": 20})
            assert got["status"] == "ok" and got["privat"] is True and got["quelle"]["werk"] == "Example works standard 12", got
            for ask in ({"keys": {}}, {"keys": {"x": 1}}, {"columns": ["zz"]}, {"keys": {"d": "abc"}}):  # whatever the answer is, it says that the table is private
                got = server.knowledge_lookup(table="Example standard 12", **ask)
                assert got["status"] != "ok" and got["privat"] is True, got
            assert any(t.get("privat") for t in server.knowledge_lookup(table="nothing like it")["tabellen"])
            got = server.knowledge_lookup(table="Example standard 12", keys={"d": 22})
            assert got["status"] == "not_found" and got["privat"] is True and "own_sources" not in got
            got = server.knowledge_search("example invented rib thickness", area="own")["hits"][0]
            assert got["id"] == "own_example_rule" and got["privat"] is True
            assert server.knowledge_entry("own_example_rule")["privat"] is True
        finally:
            os.environ.pop(sources.ENV, None)
            if old is not None:
                os.environ[sources.ENV] = old


def main():
    for part in (csv_tables, other_forms, what_may_be_read, store, in_the_catalog):
        part()
    if openpyxl is None:
        print("skipped: Excel, openpyxl is not installed")
    else:
        excel()
    print("own sources tests passed")


if __name__ == "__main__":
    main()
