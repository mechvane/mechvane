"""The user's own sources for the knowledge catalog (#594): one folder, one list of what may be read, one checked store.

    mechvane sources init  FOLDER    folder with templates
    mechvane sources check FOLDER    reads what sources.json lists, says yes or no per file, writes FOLDER/store

The store is what the knowledge plugin in SolidCraft and the MCP server (MECHVANE_SOURCES=FOLDER) read. It holds finished
catalog entries without quotes and paths. Nothing is guessed: a table with a missing unit, a date in place of a
number or mixed decimal signs is refused with the cell. Nothing here talks to the network.
"""

import csv
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from . import katalog

ENV = "MECHVANE_SOURCES"
LIST = "sources.json"
STORE = "store"
OVERVIEW = "mechvane-sources.json"
FORMAT = 1
AREA = "own"
# a SolidCraft plugin reads at most 1 MiB per file, and a larger one ends its run
PART_BYTES = 900_000
# what the plugin can index within its memory and time, see plugins/knowledge/README.md
TOTAL_BYTES = 4_000_000
FILE_BYTES = 20_000_000
MAX_ROWS = 5_000
MAX_COLUMNS = 60

# what the store keeps of an entry: as the plugin's build.rs, so no quote, no file name, no design check threshold
ENTRY_KEYS = ("id", "aussage", "begruendung", "ausnahmen", "haerte", "pruefstatus", "herkunft", "geltungsbereich", "werte",
              "dickenbereiche", "tabelle", "beziehungen")
SOURCE_KEYS = ("url", "werk", "auflage", "stelle", "abgerufen")

REFUSED = {
    ".xls": "old Excel format: save it as .xlsx", ".xlsm": "Excel file with macros: save it as .xlsx",
    ".xlsb": "binary Excel file: save it as .xlsx", ".ods": "save it as .xlsx or CSV",
    ".gsheet": "only a link to a Google sheet: download the sheet as .xlsx or CSV",
    ".gdoc": "only a link to a Google document: download it as PDF",
    ".doc": "save it as PDF", ".docx": "save it as PDF", ".odt": "save it as PDF",
    **{s: "a picture: no text to read" for s in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")},
}
DOCUMENTS = (".pdf", ".md", ".txt")


class Refused(ValueError):
    """Why a file is not taken, for the user."""


class Cell(NamedTuple):
    value: Any  # None, int, float or str
    place: str  # "line 7, column 3" or "C7"


class Result(NamedTuple):
    status: str  # accepted, refused, not listed
    file: str
    text: str


# ---------------------------------------------------------------- tables

_NUMBER = re.compile(r"[+-]?\d{1,15}(?:([.,])\d{1,15})?(?:[eE][+-]?\d{1,2})?")
# 1.200 may be 1200 or 1.2, and nothing in the cell says which
_THOUSANDS = re.compile(r"[+-]?[1-9]\d{0,2}[.,]\d{3}")
# without a unit: a number that reads the same when written again, so that 1.4310, 0815 or 2E1 stay the names they are
_PLAIN = re.compile(r"-?(?:0|[1-9]\d{0,14}|0[.,]\d{1,15}|[1-9]\d{0,14}[.,]\d{0,14}[1-9])")
_DATE = re.compile(r"\d{1,4}([./-])\d{1,2}\1\d{1,4}")
_HEAD = re.compile(r"(?P<column>[^:\[\]]+?)\s*(?::\s*(?P<name>[^\[\]]+?)\s*)?\[(?P<unit>[^\[\]]+)\]")
_RANGE = re.compile(r"(?:(?P<over>>)?\s*(?P<lo>[^<>=.\s][^<>=]*?))?\s*(?P<dots>\.\.)\s*(?P<below><)?\s*(?P<hi>[^<>=\s][^<>=]*)")
_ONE_SIDED = re.compile(r"(?P<sign>>=|<=|>|<)\s*(?P<x>[^<>=\s][^<>=]*)")


class _Numbers:
    """Reads the numbers of one table. `decimal` is the sign the source names in sources.json; the other one, a space or an
    apostrophe then separates thousands. Without it comma and point both work, but not side by side."""

    def __init__(self, decimal: Optional[str] = None) -> None:
        self.decimal = decimal
        self.sign: Dict[str, str] = {}
        self.proven = False  # a number such as 3.5 or 0.125 shows that the sign is the decimal one
        self.unclear: Optional[str] = None

    def read(self, text: str, place: str) -> Any:
        """The number in a text, or None when the text is none. An unclear number is refused."""
        text = text.strip()
        if self.decimal:
            group = "." if self.decimal == "," else ","
            if re.fullmatch(rf"[+-]?[1-9]\d{{0,2}}(?:([{group}'’ \u00a0\u202f])\d{{3}})(?:\1\d{{3}})*(?:{re.escape(self.decimal)}\d+)?", text):
                text = re.sub(rf"[{group}'’ \u00a0\u202f]", "", text)
            elif group in text and _NUMBER.fullmatch(text):
                raise Refused(f"{place}: {text!r} does not fit \"decimal\": \"{self.decimal}\" in {LIST}")
        m = _NUMBER.fullmatch(text)
        if not m:
            if re.fullmatch(r"[+-]?[\d.,'’\s\u00a0\u202f]*\d[\d.,'’\s\u00a0\u202f]*", text) and not _DATE.fullmatch(text):
                raise Refused(f"{place}: {text!r} is not a clear number; write it without thousands separators, or name the decimal sign of this source in {LIST}: \"decimal\": \",\" or \".\"")
            if _DATE.fullmatch(text):
                raise Refused(f"{place}: {text!r} is a date, not a number")
            return None
        if m.group(1):
            self.sign.setdefault(m.group(1), place)
            if len(self.sign) == 2:
                raise Refused(f"decimal comma ({self.sign[',']}) and decimal point ({self.sign['.']}) in one table: use one of them")
            if self.decimal or not _THOUSANDS.fullmatch(text):
                self.proven = True
            elif self.unclear is None:
                self.unclear = f"{place}: {text} can mean {re.sub('[.,]', '', text)} or {text.replace(',', '.').rstrip('0')}; name the decimal sign of this source in {LIST}: \"decimal\": \",\" or \".\""
        text = text.replace(",", ".")
        return int(text) if re.fullmatch(r"[+-]?\d+", text) else float(text)

    def finish(self) -> None:
        if self.unclear and not self.proven:
            raise Refused(self.unclear)


def _number(cell: Cell, text: str, numbers: _Numbers) -> Any:
    out = numbers.read(text, cell.place)
    if out is None:
        raise Refused(f"{cell.place}: {text.strip()!r} is not a number")
    return out


def _range_key(cell: Cell, numbers: _Numbers) -> Dict[str, Any]:
    """`>16..25` over 16 up to 25, `16..25` both included, `16..<25` below 25, `>160`, `>=160`, `<=16`, `<16`."""
    text = str(cell.value).strip()
    if ".." not in text and (m := _ONE_SIDED.fullmatch(text)):
        return {{">": "ueber", ">=": "ab", "<": "unter", "<=": "bis"}[m["sign"]]: _number(cell, m["x"], numbers)}
    m = _RANGE.fullmatch(text)
    if not m or m["lo"] is None:
        raise Refused(f"{cell.place}: {text!r} is not a range; write for example >16..25, 16..25 or >160")
    return {"ueber" if m["over"] else "ab": _number(cell, m["lo"], numbers), "unter" if m["below"] else "bis": _number(cell, m["hi"], numbers)}


def _value(cell: Cell, numbers: _Numbers) -> Any:
    if not isinstance(cell.value, str):
        return cell.value
    text = cell.value.strip()
    if ".." in text:
        lo, _, hi = text.partition("..")
        pair = [_number(cell, lo, numbers), _number(cell, hi, numbers)]
        if pair[0] > pair[1]:
            raise Refused(f"{cell.place}: {text!r} runs backwards")
        return pair
    return _number(cell, text, numbers)


def _unitless(cells: List[Cell]) -> List[Any]:
    """A column without a unit holds numbers only when every cell is a clear one; otherwise all stay the text they are, so that
    8.8 and A2-70 are found the same way and 1.4310 stays a material."""
    texts = ["" if not isinstance(c.value, str) else c.value.strip() for c in cells]
    for c, t in zip(cells, texts):
        if _DATE.fullmatch(t):
            raise Refused(f"{c.place}: {t!r} is a date, not a number")
    parts = [p.strip() for t in texts if t for p in t.split("..", 1)]
    clear = all(_PLAIN.fullmatch(p) and not _THOUSANDS.fullmatch(p) for p in parts) and not ("," in "".join(parts) and "." in "".join(parts))
    if clear:
        return [_value(c, _Numbers()) for c in cells]
    return [t or str(c.value) for c, t in zip(cells, texts)]


def _empty(cell: Cell) -> bool:
    return cell.value is None or (isinstance(cell.value, str) and not cell.value.strip())


def table(rows: Iterable[List[Cell]], decimal: Optional[str] = None) -> Dict[str, Any]:
    """{title, place, tabelle} from the rows of a sheet or CSV file: lines with #title, #place, #alias, #key or #range, then the
    header with a unit per column, then the values."""
    head: Dict[str, List[str]] = {}
    header: List[Cell] = []
    body: List[List[Cell]] = []
    fields = 0
    for row in rows:
        row = list(row)
        count = len(row)
        while row and _empty(row[-1]):
            row.pop()
        if not row:
            continue
        first = str(row[0].value).strip() if not _empty(row[0]) else ""
        if first.startswith("#"):
            name = first[1:].strip().lower()
            if header:
                raise Refused(f"{row[0].place}: {first} must stand above the column names")
            if name not in ("title", "place", "alias", "key", "range"):
                raise Refused(f"{row[0].place}: unknown line {first}; known are #title, #place, #alias, #key, #range")
            if name in head:
                raise Refused(f"{row[0].place}: {first} is there twice")
            head[name] = [str(c.value).strip() for c in row[1:] if not _empty(c)]
        elif not header:
            header, fields = row, count
        else:
            if count > fields:
                raise Refused(f"{row[0].place.split(',')[0]}: {count} fields, but {fields} column names: a decimal comma or a separator too many?")
            body.append(row)
            if len(body) > MAX_ROWS:
                raise Refused(f"more than {MAX_ROWS} rows")
    for name in ("title", "place"):
        if len(head.get(name) or []) != 1:
            raise Refused(f"the line #{name} is missing or not exactly one text (a comma in it? put the text in quotes)")
    keys, ranges = head.get("key") or [], head.get("range") or []
    if not keys and not ranges:
        raise Refused("the line #key names no column: which one is looked up?")
    if not header or not body:
        raise Refused("no column names or no rows")
    if len(header) > MAX_COLUMNS:
        raise Refused(f"more than {MAX_COLUMNS} columns")

    columns: List[Dict[str, str]] = []
    for cell in header:
        text = "" if _empty(cell) else str(cell.value).strip()
        if text.lower() == "note":
            columns.append({"spalte": "hinweis"})
            continue
        m = _HEAD.fullmatch(text)
        if not m:
            raise Refused(f"{cell.place}: column {text!r} has no unit; write for example 'b [mm]' or 'b: groove width [mm]', [-] for none")
        unit = m["unit"].strip()
        columns.append({"spalte": m["column"].strip(), "name": (m["name"] or m["column"]).strip(), "einheit": "" if unit == "-" else unit})
    names = [c["spalte"] for c in columns]
    for n in names:
        if names.count(n) > 1:
            raise Refused(f"column {n!r} is there twice")
    for k in keys + ranges:
        if k not in names or k == "hinweis" or (k in keys and k in ranges):
            raise Refused(f"#key or #range names {k!r}: it must be one of the columns, once: {', '.join(n for n in names if n != 'hinweis')}")

    for row in body:
        if len(row) > len(header):
            raise Refused(f"{row[len(header)].place}: a value without a column name")
    numbers = _Numbers(decimal)
    plain: Dict[str, Any] = {}  # place of a cell -> value, for the columns without a unit
    for i, col in enumerate(columns):
        if col["spalte"] != "hinweis" and not col["einheit"] and col["spalte"] not in ranges:
            cells = [row[i] for row in body if i < len(row) and not _empty(row[i])]
            plain.update(zip((c.place for c in cells), _unitless(cells)))
    lines: List[Dict[str, Any]] = []
    for row in body:
        line: Dict[str, Any] = {}
        for col, cell in zip(columns, row):
            if _empty(cell):
                continue
            if col["spalte"] == "hinweis":
                line["hinweis"] = str(cell.value).strip()
                if re.fullmatch(r"[\d.,+-]+", line["hinweis"]):
                    raise Refused(f"{cell.place}: the note is only a number: is this row shifted by a decimal comma?")
            elif col["spalte"] in ranges:
                line[col["spalte"]] = _range_key(cell, numbers)
            else:
                v = plain[cell.place] if cell.place in plain else _value(cell, numbers)
                if col["spalte"] in keys and isinstance(v, list):
                    raise Refused(f"{cell.place}: a range in a key column; name the column in #range")
                line[col["spalte"]] = v
        for k in keys + ranges:
            if k not in line:
                raise Refused(f"{row[0].place}: this row has no value for the key {k!r}")
        lines.append(line)
    numbers.finish()
    tab = {"norm": head["title"][0], "schluessel": [{**c, "art": "bereich" if c["spalte"] in ranges else "exakt"} for c in columns if c["spalte"] in keys + ranges],
           "spalten": [c for c in columns if c["spalte"] not in [*keys, *ranges, "hinweis"]], "zeilen": lines}
    if head.get("alias"):
        tab["alias"] = head["alias"]
    return {"title": head["title"][0], "place": head["place"][0], "tabelle": tab, "rows": [row[0].place.split(",")[0] for row in body]}


def read_csv(data: bytes) -> List[List[Cell]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Refused("not UTF-8: save it as 'CSV UTF-8'") from None
    m = re.match(r'"?#\w+"?([;,\t])', text.lstrip())
    if not m:
        raise Refused("the first line must be #title, then the separator (; , or tab) and the title")
    try:
        # line numbers as the user's editor shows them, also after a quoted line break
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=m.group(1), strict=True)
        out, start = [], 1
        for row in reader:
            if any("\n" in v or "\r" in v for v in row):
                raise Refused(f"line {start}: a line break inside quotes: a stray quotation mark?")
            out.append([Cell(v, f"line {start}, column {i}") for i, v in enumerate(row, 1)])
            start = reader.line_num + 1
        return out
    except csv.Error as e:
        raise Refused(f"broken CSV: {e}") from None


def read_xlsx(data: bytes) -> Dict[str, Any]:
    """Sheet name -> rows of cells, or the Refused that says why the sheet is not taken."""
    try:
        import openpyxl
    except ImportError:
        raise Refused("reading Excel files needs openpyxl: pip install mechvane[excel]; CSV works without it") from None
    try:
        values = openpyxl.load_workbook(io.BytesIO(data), data_only=True, keep_links=False, rich_text=True)
        formulas = openpyxl.load_workbook(io.BytesIO(data), data_only=False, keep_links=False)
    except Exception as e:  # noqa: BLE001  openpyxl raises many kinds for a file that is none
        raise Refused(f"not a readable .xlsx file ({type(e).__name__})") from None
    out: Dict[str, Any] = {}
    for ws in values.worksheets:
        try:
            out[ws.title] = _sheet(ws, formulas[ws.title])
        except Refused as e:
            out[ws.title] = e
    return out


def _sheet(ws: Any, formulas: Any) -> List[List[Cell]]:
    if ws.sheet_state != "visible":
        raise Refused("the sheet is hidden: show it or delete it")
    if ws.max_row > MAX_ROWS + 100 or ws.max_column > 1000:
        raise Refused(f"the sheet reaches to row {ws.max_row}, column {ws.max_column}: more than {MAX_ROWS} rows, or stray cells far outside the table")
    if ws.merged_cells.ranges:
        raise Refused(f"merged cells {min(map(str, ws.merged_cells.ranges))}: split them")
    rows = []
    for row, raw in zip(ws.iter_rows(), formulas.iter_rows()):
        cells = []
        for c, f in zip(row, raw):
            v = c.value
            if f.data_type == "f" and v is None:
                raise Refused(f"{c.coordinate}: a formula without a stored result: open the file in Excel, save it, try again")
            if c.data_type == "e":
                raise Refused(f"{c.coordinate}: error value {v}")
            if isinstance(v, (datetime.date, datetime.time, datetime.timedelta)):
                raise Refused(f"{c.coordinate}: a date in place of a number (Excel turns 1.2 into one): format the cell as text and type it again")
            if isinstance(v, bool):
                raise Refused(f"{c.coordinate}: {v} is not a number")
            if isinstance(v, (int, float)) and "%" in str(c.number_format):
                raise Refused(f"{c.coordinate}: a percentage, stored as {v}: write the plain number and the unit %")
            if isinstance(v, list):  # text with formatted parts
                if any(getattr(getattr(part, "font", None), "vertAlign", None) in ("superscript", "subscript") for part in v):
                    raise Refused(f"{c.coordinate}: raised or lowered characters, {str(v)!r} would read as one text: put a footnote into the column note, write ² as a character")
                v = str(v)
            if isinstance(v, (int, float)) and (why := _misleading(str(c.number_format), v)):
                raise Refused(f"{c.coordinate}: the number format {c.number_format!r} {why}, stored is {v}: format the cell as a plain number")
            if v is not None:
                if ws.row_dimensions[c.row].hidden:
                    raise Refused(f"row {c.row} is hidden: show it or delete it")
                if _hidden_column(ws, c.column):
                    raise Refused(f"column {c.column_letter} is hidden: show it or delete it")
            if isinstance(v, float):
                v = float(f"{v:.12g}")  # 0.30000000000000004 of a formula is the 0.3 Excel shows
                v = int(v) if v.is_integer() and abs(v) < 1e15 else v
            cells.append(Cell(v, c.coordinate))
        rows.append(cells)
    return rows


def _misleading(fmt: str, value: float) -> Optional[str]:
    """Why Excel shows something else than the stored number, if it does."""
    bare = re.sub(r"\[[^\]]*\]|_.|\*.", "", fmt)  # colours, conditions, widths and fill characters
    literal = "".join(re.findall(r'"([^"]*)"', bare)) + "".join(re.findall(r"\\(.)", bare))
    bare = re.sub(r'"[^"]*"|\\.', "", bare)
    if re.search(r"[0#?],+(?![0#?,])", bare):
        return "shows it divided by 1000"
    if re.search(r"[^\s()]", literal.replace("-", "")):
        return "shows text that is not in the value"
    sections = fmt.split(";")
    if value < 0 and len(sections) > 1 and not re.search(r"[-(]", sections[1]):
        return "hides the minus sign"
    return None


def _hidden_column(ws: Any, index: int) -> bool:
    # openpyxl keeps a group of equal columns under its first letter
    return any(d.hidden and (d.min or 0) <= index <= (d.max or 0) for d in ws.column_dimensions.values())


# ---------------------------------------------------------------- the folder

def _slug(text: str) -> str:
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.lower().replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _table_entry(t: Dict[str, Any], name: str, source: Dict[str, str]) -> Dict[str, Any]:
    tab = t["tabelle"]
    cols = lambda key: ", ".join(c["name"] for c in tab[key])  # noqa: E731
    return {
        "id": f"own_{_slug(name)}", "aussage": f"{t['title']}: {cols('spalten')} by {cols('schluessel')}.", "werte": [], "tabelle": tab,
        "geltungsbereich": {k: [] for k in ("werkstoff", "verfahren", "feature", "groesse", "festigkeitsklasse")},
        "herkunft": "handbuch", "quellen": [{"werk": source["title"], "auflage": source["edition"], "stelle": t["place"]}],
        "begruendung": "", "ausnahmen": "", "haerte": "hinweis", "pruefstatus": "von_hand", "beziehungen": [],
    }


# the fields of the schema; anything else a file brings (a quote, a path) is left out
_FIELDS = {"werte": ("name", "wert", "bereich", "einheit"), "beziehungen": ("typ", "ziel"),
           "dickenbereiche": ("bis_mm", "form", "R_eH_min", "R_p02_min", "R_m_min", "R_m_max", "norm", "quelle")}
_SCOPE = ("werkstoff", "verfahren", "feature", "groesse", "festigkeitsklasse")


def _stored(entry: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: entry[k] for k in ENTRY_KEYS if k in entry}
    for k, fields in _FIELDS.items():
        if k in out:
            out[k] = [{f: x[f] for f in fields if f in x} for x in out[k]]
    out["geltungsbereich"] = {k: v for k, v in out["geltungsbereich"].items() if k in _SCOPE}
    out["quellen"] = [{k: q[k] for k in SOURCE_KEYS if q.get(k)} for q in entry["quellen"]]
    for q in out["quellen"]:
        if "url" in q and not str(q["url"]).lower().startswith(("http://", "https://")):
            raise Refused("the address of a source must start with http:// or https://")
    return {**out, "_area": AREA}


def _registered(folder: Path) -> List[Dict[str, Any]]:
    path = folder / LIST
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise Refused(f"no {LIST} in {folder}: `mechvane sources init` makes one") from None
    except (OSError, ValueError) as e:
        raise Refused(f"{LIST}: {e}") from None
    items = data.get("sources") if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
        raise Refused(f'{LIST}: needs {{"sources": [ … ]}} with one object per file')
    return items


def _open(folder: Path, item: Dict[str, Any]) -> Tuple[Path, bytes]:
    for k in ("title", "edition"):
        if not isinstance(item.get(k), str) or not item[k].strip():
            raise Refused(f'"{k}" is missing in {LIST}')
    if item.get("model_may_read") is not True:
        raise Refused(f'"model_may_read" is not true in {LIST}: not read')
    if item.get("decimal") not in (None, ",", "."):
        raise Refused(f'"decimal" in {LIST} must be "," or "."')
    path = folder / item["file"]
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise Refused("no such file") from None
    if not real.is_relative_to(folder.resolve()) or not real.is_file():
        raise Refused("the file must lie inside the folder itself")
    if real.is_relative_to((folder / STORE).resolve()):
        raise Refused(f"{STORE}/ is written by this command")
    if real.stat().st_size > FILE_BYTES:
        raise Refused(f"larger than {FILE_BYTES // 1_000_000} MB")
    return real, real.read_bytes()


def _read(folder: Path, item: Dict[str, Any]) -> List[Tuple[str, Any, str]]:
    """(label, entry or Refused, text) for everything in one listed file."""
    path, data = _open(folder, item)
    suffix = path.suffix.lower()
    if suffix in REFUSED:
        raise Refused(REFUSED[suffix])
    if suffix in DOCUMENTS:
        raise Refused("documents are not read yet, only entries and tables")
    if suffix == ".json":
        try:
            entry = json.loads(data.decode("utf-8-sig"))
            katalog.validate(entry, privat=True)
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as e:  # broken JSON and wrong encoding too
            raise Refused(str(e)) from None
        if not entry["quellen"]:
            raise Refused("the entry names no source")
        return [("", entry, f"entry {entry['id']}")]
    if suffix == ".csv":
        sheets: Dict[str, Any] = {"": read_csv(data)}
    elif suffix == ".xlsx":
        sheets = read_xlsx(data)
    else:
        raise Refused(f"{suffix or 'a file without an ending'} is not a known form: entry .json, table .csv or .xlsx")
    out: List[Tuple[str, Any, str]] = []
    for sheet, rows in sheets.items():
        try:
            if isinstance(rows, Refused):
                raise rows
            if not any(not _empty(c) for row in rows for c in row):
                continue
            t = table(rows, item.get("decimal"))
            entry = _table_entry(t, f"{path.stem} {sheet}" if len(sheets) > 1 else path.stem, item)
            try:
                katalog.validate(entry, privat=True)
            except ValueError as e:
                text = re.sub(r"tabelle\.zeilen\[(\d+)\]", lambda m: f"row at {t['rows'][int(m[1])]}", str(e))
                raise Refused(text.split(": ", 1)[-1]) from None
            n = len(t["tabelle"]["zeilen"])
            out.append((sheet, entry, f"{n} row{'s' * (n != 1)}, {len(t['tabelle']['spalten'])} value column(s), id {entry['id']}"))
        except Refused as e:
            out.append((sheet, e, str(e)))
    if not out:
        raise Refused("nothing in it")
    return out


def _unlisted(folder: Path, listed: set) -> List[str]:
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and rel.parts[0] != STORE and not any(x.startswith((".", "~$")) for x in rel.parts) and rel.as_posix() not in listed | {LIST, "README.md"}:
            out.append(rel.as_posix())
    return out


def check(folder: Path) -> List[Result]:
    """Read what sources.json lists, write the store, and say for every file what became of it. Raises Refused when the list
    itself is unusable; the store then stays as it was."""
    folder = Path(folder)
    results: List[Result] = []
    entries: List[Dict[str, Any]] = []
    taken = {e["id"] for e in katalog.load(include_private=False, validate_entries=False)}
    public, total, listed = frozenset(taken), 0, set()
    for item in _registered(folder):
        name = item.get("file")
        if not isinstance(name, str) or not name.strip():
            results.append(Result("refused", "?", f'an item in {LIST} without "file"'))
            continue
        posix = Path(name.replace("\\", "/")).as_posix()
        if posix in listed:
            results.append(Result("refused", name, f"listed twice in {LIST}"))
            continue
        listed.add(posix)
        try:
            found = _read(folder, {**item, "file": posix})
        except Refused as e:
            results.append(Result("refused", name, str(e)))
            continue
        except OSError as e:
            results.append(Result("refused", name, f"cannot be read ({e.strerror})"))
            continue
        for sheet, entry, text in found:
            text = f"sheet {sheet!r}: {text}" if sheet else text
            if isinstance(entry, Refused):
                results.append(Result("refused", name, text))
                continue
            try:
                stored = _stored(entry)
                size = len(_dump(stored))
            except (ValueError, TypeError, AttributeError, RecursionError) as e:  # NaN, half a character, a text in place of a list
                results.append(Result("refused", name, str(e) if isinstance(e, Refused) else f"cannot be stored ({e})"))
                continue
            if entry["id"] in taken:
                where = "in the public catalog" if entry["id"] in public else "by another of your sources"
                results.append(Result("refused", name, f"id {entry['id']} is already used {where}"))
            elif size > PART_BYTES - 1000 or total + size > TOTAL_BYTES:
                results.append(Result("refused", name, f"too large: an entry may have {PART_BYTES // 1000} kB, all together {TOTAL_BYTES // 1_000_000} MB"))
            else:
                taken.add(entry["id"])
                total += size
                entries.append(stored)
                results.append(Result("accepted", name, text))
    results += [Result("not listed", f, f"not in {LIST}, not read") for f in _unlisted(folder, listed)]
    write_store(folder / STORE, entries)
    return results


# ---------------------------------------------------------------- the store

def _dump(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def write_store(store: Path, entries: List[Dict[str, Any]]) -> None:
    """Parts first, the overview last and in one step: a reader sees the old or the new store, never a mixture."""
    store.mkdir(parents=True, exist_ok=True)
    stamp = hashlib.sha256(_dump(entries)).hexdigest()[:16]
    parts: List[List[Dict[str, Any]]] = []
    size = PART_BYTES
    for e in entries:
        n = len(_dump(e)) + 1
        if size + n > PART_BYTES - 200:
            parts.append([])
            size = 0
        parts[-1].append(e)
        size += n
    names = [f"entries-{stamp}-{i}.json" for i in range(1, len(parts) + 1)]
    for name, part in zip(names, parts):
        _replace(store / name, _dump({"stamp": stamp, "entries": part}))
    _replace(store / OVERVIEW, _dump({"format": FORMAT, "stamp": stamp, "parts": names, "entries": len(entries)}))
    for old in store.glob("entries-*.json"):
        if re.fullmatch(r"entries-[0-9a-f]{16}-\d+\.json", old.name) and old.name not in names:
            try:
                old.unlink()
            except OSError:
                pass  # open in another program (Windows): the next check removes it


def _replace(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def folder_from_env() -> Optional[Path]:
    raw = os.environ.get(ENV, "").strip()
    return Path(raw).expanduser() if raw else None


# the same words as in plugins/knowledge/src/own.rs
NOT_USED = "the user's own sources were not used: "
NO_STORE = "no store in the folder, run `mechvane sources check`"
BROKEN = "the store is damaged or incomplete, run `mechvane sources check`"
OTHER_FORMAT = "the store was made by another version of Mechvane, run `mechvane sources check` with a version that fits"


def load(folder: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The entries of the store (marked `_privat`) and why there are none, if so."""
    out = _load(folder)
    return _load(folder) if out[1] == BROKEN else out  # a check may have put a new store in place between two files


def _load(folder: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    store = Path(folder) / STORE

    def read(name: str) -> Any:
        return json.loads((store / name).read_bytes().decode("utf-8"))

    try:
        top = read(OVERVIEW)
    except FileNotFoundError:
        return [], NO_STORE
    except (OSError, ValueError):
        return [], BROKEN
    if not isinstance(top, dict) or type(top.get("format")) is not int or top["format"] != FORMAT:
        return [], OTHER_FORMAT
    entries: List[Dict[str, Any]] = []
    if not isinstance(top.get("parts"), list) or not isinstance(top.get("stamp"), str) or type(top.get("entries")) is not int:
        return [], BROKEN
    try:
        for name in top["parts"]:
            if not re.fullmatch(r"entries-[0-9a-f]{16}-\d+\.json", name):
                return [], BROKEN
            part = read(name)
            if part["stamp"] != top["stamp"]:
                return [], BROKEN
            if not isinstance(part["entries"], list):
                return [], BROKEN
            entries += part["entries"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return [], BROKEN
    if len(entries) != top.get("entries") or not all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in entries):
        return [], BROKEN
    return [{**e, "_privat": True} for e in entries], None


# ---------------------------------------------------------------- templates

README = """# My own sources for Mechvane

1. Put your files here: checked values as `entries/*.json`, tables as `tables/*.csv` or `*.xlsx`.
2. List each file in `sources.json` with its title and edition. `"model_may_read": true` says that a language model may read it;
   check the licence of a book or standard first. `"decimal": ","` or `"."` names the decimal sign the source uses. A file that is not listed is never read.
3. Run `mechvane sources check` with this folder. It says for every file whether it was taken, and why not.

Then, for the SolidCraft plugin *Mechvane: Design knowledge + your own sources*: install it, allow the folder `store` (not this one), and let the
assistant run `connect` once. For the MCP server set `MECHVANE_SOURCES` to this folder. Repeat step 3 after every change.

The assistant sends what it finds to its model provider. The templates in this folder hold invented numbers.

## Tables

The same lines in CSV, Excel and a Google sheet (download it as .xlsx):

- `#title` the name people look it up by, `#place` the page or section it comes from, `#alias` other names (optional)
- `#key` the column or columns that pick a row. For size ranges use `#range`, with cells like `>16..25`, `16..25` or `>160`.
- Then the column names, each with its unit: `b [mm]` or `b: groove width [mm]`; `[-]` for none. A column `note` is free text.

With `"decimal": ","` the text 1.200 is 1200; without a named sign an unclear number is refused. A missing unit, a date, merged or hidden cells are refused, never guessed.
"""
TEMPLATE_CSV = ("#title;Example grooves (invented)\n#place;page 4\n#alias;Example standard 12\n#key;d\n"
                "d: shaft diameter [mm];b: groove width [mm];t [mm];note\n20;3.1;1.4;\n25;3.6;1.8;only for soft steel\n")
TEMPLATE_ROWS = [["#title", "Example keepers (invented)"], ["#place", "sheet 2"], ["#range", "d"],
                 ["d: axle diameter [mm]", "a: width [mm]", "screw [-]"], [">16..25", 21, "M8"], [">25..40", 26, "M10"]]
TEMPLATE_ENTRY = {
    "id": "own_example_rule", "aussage": "Example (invented): ribs of our housings are at least 1.7 mm thick.",
    "werte": [{"name": "minimum rib thickness", "wert": 1.7, "einheit": "mm"}],
    "geltungsbereich": {"werkstoff": ["PA6"], "verfahren": ["Spritzguss"], "feature": ["Rippe"], "groesse": [], "festigkeitsklasse": []},
    "herkunft": "erfahrung", "quellen": [{"werk": "Example works standard 12", "auflage": "2026-03", "stelle": "section 3"}],
    "begruendung": "", "ausnahmen": "", "haerte": "hinweis", "pruefstatus": "von_hand", "beziehungen": [],
}


def init(folder: Path) -> List[str]:
    """Make the folder with templates. Files that exist already stay as they are. Returns what was written."""
    folder = Path(folder)
    example = {"title": "Example works standard 12", "edition": "2026-03", "model_may_read": True}
    listed = ["entries/example.json", "tables/example.csv"]
    signs = {"tables/example.csv": {"decimal": "."}, "tables/example-ranges.xlsx": {"decimal": "."}}
    files: Dict[str, bytes] = {"README.md": README.encode(), "tables/example.csv": TEMPLATE_CSV.encode("utf-8-sig"),
                               "entries/example.json": (json.dumps(TEMPLATE_ENTRY, ensure_ascii=False, indent=2) + "\n").encode()}
    try:
        import openpyxl
        book = openpyxl.Workbook()
        book.active.title = "Example"
        for row in TEMPLATE_ROWS:
            book.active.append(row)
        buf = io.BytesIO()
        book.save(buf)
        files["tables/example-ranges.xlsx"] = buf.getvalue()
        listed.append("tables/example-ranges.xlsx")
    except ImportError:
        pass
    files[LIST] = (json.dumps({"sources": [{"file": f, **example, **signs.get(f, {})} for f in listed]}, indent=2) + "\n").encode()
    written = []
    for name, data in files.items():
        path = folder / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            written.append(name)
    return written
