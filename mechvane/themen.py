"""Topic dossiers and knowledge gaps of the learning catalog (ADR 0005).

A gap report records that an agent found nothing in the catalog (private, local folder). A topic dossier
(katalog/themen/<id>.json, public) lists the guiding questions of a topic and the entries that answer them. Its
maturity is derived from those entries, never stored. Standard library only, no CAD access.

    python3 -m mechvane.themen status            maturity of every dossier
    python3 -m mechvane.themen naechste [--n 3]  open guiding questions for the next research run
    python3 -m mechvane.themen backlog [--n 3]   open topics of katalog/backlog.md for the next research run
    python3 -m mechvane.themen deckel            new dossiers in the current quota week
    python3 -m mechvane.themen pruefen FILE...   check dossiers and new entries before a commit
"""

import argparse
import datetime as dt
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
import warnings
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from . import katalog

REPO_ROOT = katalog.REPO_ROOT
# next to the entries: katalog/themen in a checkout, mechvane/katalog_data/themen in an installed package
DEFAULT_THEMEN_DIR = katalog.DEFAULT_CATALOG_DIR.parent / "themen"

LUECKEN_ENV = "MECHVANE_LUECKEN_DIR"
LUECKEN_FILE = "luecken.jsonl"

STUFEN = ["angelegt", "ueberblick", "kennwerte", "zweitquelle", "verdrahtet"]
VALID_ART = {"wert", "regel", "berechnung"}
VALID_STATUS = {"offen", "beantwortet", "keine_quelle"}
VALID_HERKUNFT = {"luecke", "backlog", "nutzer", "vorschlag", "gliederung"}
VALID_LUECKE_STATUS = {"neu", "dossier", "wartet", "verworfen"}
REQUIRED = {"id", "titel", "bereich", "angelegt", "herkunft", "leitfragen", "verdrahtet_in", "siehe_auch"}
LEITFRAGE_KEYS = {"id", "frage", "art", "status", "eintraege", "notiz"}
_LUECKE_ID = re.compile(r"\bl-\d{8}-[0-9a-f]{6}\b")  # a dossier never points at a private gap report (ADR 0005, 3)
ID_RE = re.compile(r"^[a-z0-9_]+$")
DECKEL = 3  # new dossiers per quota week (ADR 0005, user 2026-12-04)
NACHFRAGE_TAGE = 30
VERGEBEN_TAGE = 7  # so long a question given to a nightly run is not given to another one
# Project details must not reach a public dossier: file paths and CAD document names are the usual carriers.
_PRIVATE_HINT = re.compile(r"(?:[A-Za-z]:\\|/(?:root|home|Users|tmp)/|\.(?:sc|solidcraft|step|stp|ipt|iam|f3d)\b)", re.I)
_STOP = set("""aber alle als also auch auf aus bei beim bis das dass dem den der des die dies diese dieser durch ein eine einem
einen einer eines fuer für gibt hat ist kann man mit nach nicht oder sich sie sind soll über ueber um und von vom welche welcher
welches wenn werden wie wird wo zu zum zur zwischen bzw etwa""".split())


# ---------------------------------------------------------------- dossiers

def validate(d: Dict[str, Any], katalog_ids: Optional[Iterable[str]] = None) -> None:
    """Raise ValueError when a dossier breaks the format of ADR 0005. With katalog_ids, every linked entry must exist."""
    if not isinstance(d, dict):
        raise ValueError("dossier is not an object")
    missing = REQUIRED - set(d)
    if missing:
        raise ValueError(f"missing keys {sorted(missing)}")
    extra = set(d) - REQUIRED - {"_privat"}
    if extra:
        raise ValueError(f"unknown keys {sorted(extra)} (a dossier carries no context or gap links)")
    did = d["id"]
    if not isinstance(did, str) or not ID_RE.match(did):
        raise ValueError(f"id {did!r}: only a-z, 0-9 and _")
    for k in ("titel", "bereich"):
        if not isinstance(d[k], str) or not d[k].strip():
            raise ValueError(f"{did}: {k} must be a non-empty string")
    try:
        dt.date.fromisoformat(d["angelegt"])
    except (TypeError, ValueError):
        raise ValueError(f"{did}: angelegt must be a date YYYY-MM-DD")
    if d["herkunft"] not in VALID_HERKUNFT:
        raise ValueError(f"{did}: herkunft {d['herkunft']!r} not in {sorted(VALID_HERKUNFT)}")
    for k in ("verdrahtet_in", "siehe_auch"):
        if not isinstance(d[k], list) or not all(isinstance(x, str) and x for x in d[k]):
            raise ValueError(f"{did}: {k} must be a list of strings")
    if "reifegrad" in d:
        raise ValueError(f"{did}: reifegrad is derived, not stored")
    lf = d["leitfragen"]
    if not isinstance(lf, list) or not lf:
        raise ValueError(f"{did}: leitfragen must be a non-empty list")
    known = set(katalog_ids) if katalog_ids is not None else None
    seen = set()
    for i, q in enumerate(lf):
        where = f"{did}: leitfragen[{i}]"
        if not isinstance(q, dict):
            raise ValueError(f"{where} is not an object")
        for k in ("id", "frage", "art", "status", "eintraege"):
            if k not in q:
                raise ValueError(f"{where} missing {k!r}")
        if set(q) - LEITFRAGE_KEYS:
            raise ValueError(f"{where}: unknown keys {sorted(set(q) - LEITFRAGE_KEYS)}")
        if not isinstance(q["id"], str) or not q["id"] or q["id"] in seen:
            raise ValueError(f"{where}: id missing or used twice")
        seen.add(q["id"])
        if not isinstance(q["frage"], str) or len(q["frage"].strip()) < 10:
            raise ValueError(f"{where}: frage too short")
        if q["art"] not in VALID_ART:
            raise ValueError(f"{where}: art {q['art']!r} not in {sorted(VALID_ART)}")
        if q["status"] not in VALID_STATUS:
            raise ValueError(f"{where}: status {q['status']!r} not in {sorted(VALID_STATUS)}")
        if not isinstance(q["eintraege"], list) or not all(isinstance(x, str) and x for x in q["eintraege"]):
            raise ValueError(f"{where}: eintraege must be a list of entry ids")
        if q["status"] == "beantwortet" and not q["eintraege"]:
            raise ValueError(f"{where}: beantwortet needs at least one entry")
        if q["status"] == "keine_quelle" and not (isinstance(q.get("notiz"), str) and q["notiz"].strip()):
            raise ValueError(f"{where}: keine_quelle needs a notiz")
        if known is not None:
            unknown = [x for x in q["eintraege"] if x not in known]
            if unknown:
                raise ValueError(f"{where}: unknown entries {unknown}")
    for text in _texts(d):
        if _LUECKE_ID.search(text):
            raise ValueError(f"{did}: names a gap report ({text[:60]!r}); the link lives only in the private report")
        if _PRIVATE_HINT.search(text):
            raise ValueError(f"{did}: looks like a file path or document name ({text[:60]!r}); dossiers stay general")


def _texts(d: Dict[str, Any]) -> List[str]:
    out = [d.get("titel", "")]
    for q in d.get("leitfragen", []):
        if isinstance(q, dict):
            out += [str(q.get("frage", "")), str(q.get("notiz", ""))]
    return out


def themen_extra_dir() -> Optional[Path]:
    extra = katalog.extra_dir()
    return extra / "themen" if extra is not None and (extra / "themen").is_dir() else None


def load(path: Optional[Path] = None, include_private: bool = True, strict: bool = True) -> List[Dict[str, Any]]:
    """Load dossiers (without validating links). Private ones (MECHVANE_KATALOG_EXTRA/themen) carry `_privat: True`.
    `strict=False` skips an unreadable or misnamed file with a warning instead of raising (MCP tools)."""
    dirs = [Path(path)] if path is not None else [DEFAULT_THEMEN_DIR]
    if path is None and include_private and themen_extra_dir() is not None:
        dirs.append(themen_extra_dir())
    out = []
    for i, folder in enumerate(dirs):
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if not isinstance(d, dict) or d.get("id") != f.stem:
                    raise ValueError(f"{f.name}: not an object or id differs from the file name")
                if not isinstance(d.get("leitfragen"), list):
                    raise ValueError(f"{f.name}: leitfragen missing")
                if not strict:
                    validate(d)  # the tools read every field; a half-written dossier is skipped, not a crash
            except (OSError, ValueError) as e:
                if strict:
                    raise ValueError(str(e)) from None
                warnings.warn(f"dossier {f.name} skipped: {e}", stacklevel=2)
                continue
            if i > 0:
                d["_privat"] = True
            out.append(d)
    return out


def _site(host: str) -> str:
    """The registrable part of a host name: de.wikipedia.org and en.wikipedia.org are one site, so is shop.bossard.com
    and www.bossard.com; a two-letter country domain with a generic second level keeps three labels (tu-dresden.ac.uk)."""
    labels = host.lower().split(":")[0].strip(".").split(".")
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "ac", "org", "gov", "edu", "net"} else 2
    return ".".join(labels[-keep:])


def _domains(entry: Dict[str, Any]) -> set:
    out = set()
    for q in entry.get("quellen", []):
        host = urlparse(q.get("url") or "").netloc
        if host:
            out.add(_site(host))
    return out


def _gestuetzt(eid: str, by_id: Dict[str, Dict[str, Any]]) -> bool:
    """An entry is backed by a second source: two source domains, or another entry pointing at it from another domain."""
    e = by_id.get(eid) or {}
    own = _domains(e)
    if len(own) >= 2:
        return True
    for other in by_id.values():
        if other.get("id") == eid:
            continue
        if any(b.get("ziel") == eid and b.get("typ") in ("leitet_ab", "gilt_fuer") for b in other.get("beziehungen", [])):
            if _domains(other) - own:
                return True
    return False


def reifegrad(d: Dict[str, Any], eintraege: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Maturity of a dossier from its linked entries: {'stufe': 0..4, 'name': ..., 'fehlt': what the next level needs}."""
    if eintraege is None:
        eintraege = katalog.load(validate_entries=False)
    by_id = {e["id"]: e for e in eintraege}
    linked = [x for q in d["leitfragen"] for x in q["eintraege"] if x in by_id]
    stufe, fehlt = 0, "kein Eintrag verknüpft"
    if linked:
        stufe, fehlt = 1, ""
        ohne_wert = [q["id"] for q in d["leitfragen"] if q["art"] == "wert" and q["status"] != "keine_quelle"
                     and not any(by_id.get(x, {}).get("werte") or by_id.get(x, {}).get("tabelle") for x in q["eintraege"])]
        if ohne_wert:
            fehlt = "Leitfragen ohne Kennwert: " + ", ".join(ohne_wert)
        else:
            stufe = 2
            # the entries with values need a second source; a dossier without any value needs it for its rules
            pruefling = sorted({x for x in linked if by_id[x].get("werte") or by_id[x].get("tabelle")}) or sorted(set(linked))
            ungestuetzt = [x for x in pruefling if not _gestuetzt(x, by_id)]
            if ungestuetzt:
                fehlt = "ohne Zweitquelle: " + ", ".join(ungestuetzt)
            else:
                stufe = 3
                if d.get("verdrahtet_in"):
                    stufe, fehlt = 4, ""
                else:
                    fehlt = "keine Prüfung nutzt die Werte (verdrahtet_in leer)"
    return {"stufe": stufe, "name": STUFEN[stufe], "fehlt": fehlt}


# ---------------------------------------------------------------- matching

def _woerter(text: str) -> set:
    return {w for w in re.findall(r"[a-zäöüß0-9][a-zäöüß0-9.\-]{2,}", text.lower()) if w not in _STOP}


def _score(frage_w: set, text: str) -> int:
    tw = _woerter(text)
    # a word also counts when it starts another one (Schraube ~ Schraubenverbindung), at least five letters
    return sum(1 for w in frage_w if w in tw or (len(w) >= 5 and any(t.startswith(w[:max(5, len(w) - 2)]) for t in tw)))


def kandidaten(frage: str, dossiers: List[Dict[str, Any]], limit: int = 3) -> List[Dict[str, Any]]:
    """Dossiers whose title or guiding questions share words with the question, best first (at least two shared words)."""
    fw = _woerter(frage)
    scored = []
    for d in dossiers:
        s = _score(fw, " ".join(_texts(d)))
        if s >= 2:
            scored.append((s, d["id"], d["titel"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"id": i, "titel": t, "treffer": s} for s, i, t in scored[:limit]]


def katalog_treffer(frage: str, eintraege: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    fw = _woerter(frage)
    scored = []
    for e in eintraege:
        s = _score(fw, katalog._build_searchable_text(e))
        if s >= 2:
            scored.append((s, e["id"], e["aussage"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"id": i, "aussage": a[:200], "treffer": s} for s, i, a in scored[:limit]]


# ---------------------------------------------------------------- gaps (private)

def luecken_dir() -> Path:
    raw = os.environ.get(LUECKEN_ENV, "").strip()
    if raw:
        return Path(raw).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "mechvane" / "luecken"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "mechvane" / "luecken"


def luecken(folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    f = (folder or luecken_dir()) / LUECKEN_FILE
    if not f.is_file():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rec = json.loads(line)
            except ValueError:
                continue  # a broken line must not hide the others
            if isinstance(rec, dict):
                out.append(rec)
    return out


def melden(frage: str, gesuchte_werte: Optional[List[Dict[str, str]]] = None, geltungsbereich: Optional[Dict[str, List[str]]] = None,
           kontext: str = "", thema: Optional[str] = None, status: Optional[str] = None,
           folder: Optional[Path] = None, now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Append a gap report and return it."""
    if not isinstance(frage, str) or len(frage.strip()) < 10:
        raise ValueError("frage too short")
    if thema is not None and not ID_RE.match(thema):
        raise ValueError(f"thema {thema!r}: only a-z, 0-9 and _")
    now = now or dt.datetime.now(dt.timezone.utc)
    status = status or ("dossier" if thema else "neu")
    if status not in VALID_LUECKE_STATUS:
        raise ValueError(f"status {status!r} not in {sorted(VALID_LUECKE_STATUS)}")
    rec = {"id": f"l-{now:%Y%m%d}-{secrets.token_hex(3)}", "zeit": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "frage": frage.strip(), "gesuchte_werte": gesuchte_werte or [], "geltungsbereich": geltungsbereich or {},
           "kontext": kontext, "thema": thema, "status": status}
    folder = folder or luecken_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / LUECKEN_FILE, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def nachfrage(thema: str, meldungen: List[Dict[str, Any]], now: Optional[dt.datetime] = None, tage: int = NACHFRAGE_TAGE) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    grenze = now - dt.timedelta(days=tage)
    n = 0
    for m in meldungen:
        if m.get("thema") != thema or m.get("status") == "verworfen":
            continue
        try:
            t = dt.datetime.strptime(m["zeit"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        n += t >= grenze
    return n


# ---------------------------------------------------------------- weekly cap and next work

def woche_start(now: Optional[dt.datetime] = None) -> dt.datetime:
    """Start of the quota week: the last Friday 12:00 UTC at or before now."""
    now = now or dt.datetime.now(dt.timezone.utc)
    start = (now - dt.timedelta(days=(now.weekday() - 4) % 7)).replace(hour=12, minute=0, second=0, microsecond=0)
    return start if start <= now else start - dt.timedelta(days=7)


def neue_dossiers(repo: Path = REPO_ROOT, since: Optional[dt.datetime] = None, ref: Optional[str] = None) -> Optional[List[str]]:
    """Dossier files added since the start of the quota week, or None outside a git checkout. Without ref: the checked-out
    history plus files not yet committed (a session's own work); with ref (the gate: "origin/main"): only that ref's
    history, independent of the branch checked out and of local changes."""
    since = since or woche_start()
    rel = "katalog/themen"
    log_cmd = ["git", "-C", str(repo), "log"] + ([ref] if ref else []) + [f"--since={since.isoformat()}", "--diff-filter=A",
                                                                          "--name-only", "--format=", "--", rel]
    cmds = [log_cmd]
    if not ref:
        cmds += [["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard", "--", rel],
                 ["git", "-C", str(repo), "diff", "--cached", "--diff-filter=A", "--name-only", "--", rel]]
    try:
        runs = [subprocess.run(c, capture_output=True, text=True, timeout=30) for c in cmds]
    except (OSError, subprocess.SubprocessError):
        return None
    if any(r.returncode != 0 for r in runs):
        return None
    files = {l.strip() for l in "\n".join(r.stdout for r in runs).splitlines() if l.strip().endswith(".json")}
    return sorted(Path(f).stem for f in files if not _aus_gliederung(repo, f, ref, since))


def _aus_gliederung(repo: Path, rel_path: str, ref: Optional[str], since: Optional[dt.datetime] = None) -> bool:
    """A dossier drawn from a textbook outline (herkunft "gliederung", #269) is imported in waves the user approves; it does
    not use up the weekly cap for new topics (user 2026-12-04). Reads herkunft from the adding commit(s) so a later edit
    cannot free a slot in the cap (#278); untracked/staged files are read from the working tree. Unreadable files count."""
    try:
        log_cmd = ["git", "-C", str(repo), "log"] + ([ref] if ref else [])
        if since is not None:
            log_cmd.append(f"--since={since.isoformat()}")
        log_cmd += ["--diff-filter=A", "--format=%H", "--", rel_path]
        log = subprocess.run(log_cmd, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if log.returncode != 0:
            return False
        commits = [h.strip() for h in log.stdout.splitlines() if h.strip()]
        if commits:
            for commit in commits:
                r = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{rel_path}"], capture_output=True, text=True,
                                   encoding="utf-8", timeout=30)
                if r.returncode != 0:
                    return False
                data = json.loads(r.stdout)
                if not (isinstance(data, dict) and data.get("herkunft") == "gliederung"):
                    return False
            return True
        if ref:
            return False
        data = json.loads((Path(repo) / rel_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return isinstance(data, dict) and data.get("herkunft") == "gliederung"


def deckel(repo: Path = REPO_ROOT, now: Optional[dt.datetime] = None, ref: Optional[str] = None) -> Dict[str, Any]:
    neu = neue_dossiers(repo, woche_start(now), ref)
    if neu is None:
        return {"neu": [], "frei": None, "deckel": DECKEL, "hinweis": "kein Git-Checkout: kein Deckel"}
    return {"neu": neu, "frei": max(0, DECKEL - len(neu)), "deckel": DECKEL}


def naechste(n: int = 3, dossiers: Optional[List[Dict[str, Any]]] = None, eintraege: Optional[List[Dict[str, Any]]] = None,
             meldungen: Optional[List[Dict[str, Any]]] = None, now: Optional[dt.datetime] = None,
             vergeben: Iterable[Tuple[str, str]] = ()) -> List[Dict[str, Any]]:
    """The next open guiding questions: demand high, maturity low, older dossier first; at most one question per dossier
    per pick round, so one topic does not take the whole night. vergeben: (dossier, question) pairs another run works on."""
    vergeben = set(vergeben)
    dossiers = load(include_private=False) if dossiers is None else dossiers
    eintraege = katalog.load(validate_entries=False, include_private=False) if eintraege is None else eintraege
    meldungen = luecken() if meldungen is None else meldungen
    ranked = []
    for d in dossiers:
        offen = [q for q in d["leitfragen"] if q["status"] == "offen" and (d["id"], q["id"]) not in vergeben]
        if not offen:
            continue
        r = reifegrad(d, eintraege)
        ranked.append(((-nachfrage(d["id"], meldungen, now), r["stufe"], d["angelegt"], d["id"]), d, offen, r))
    ranked.sort(key=lambda x: x[0])
    out, runde = [], 0
    while len(out) < n and any(len(o) > runde for _, _, o, _ in ranked):
        for _, d, offen, r in ranked:
            if runde < len(offen) and len(out) < n:
                q = offen[runde]
                out.append({"dossier": d["id"], "leitfrage": q["id"], "frage": q["frage"], "art": q["art"],
                            "bereich": d["bereich"], "reifegrad": r["name"]})
        runde += 1
    return out


def _zuteilungen(ordner: Path, art: str, nr: str, heute: dt.date, zweige: Optional[Iterable[str]], tage: int, lesen: Any) -> set:
    """What the queue gave to runs in the last `tage` days, from its files <art>-<nr>-<yyyymmdd>.json. The results may wait for
    review on a branch, so main still shows the work open (#435); after that time it comes back. The own file of today does not
    count: a second attempt keeps its work. zweige: the branches that exist; a run that left none (`<prefix>/<nr>-<yyyymmdd>`)
    blocks nothing. lesen turns the content of a file into a set. An unreadable file is skipped."""
    da = None if zweige is None else {z.rsplit("/", 1)[-1] for z in zweige}
    out = set()
    for f in sorted(ordner.glob(f"{art}-*-*.json")):
        m = re.fullmatch(art + r"-(\d+)-(\d{8})\.json", f.name)
        try:
            tag = dt.datetime.strptime(m.group(2), "%Y%m%d").date() if m else None
            if tag is None or not 0 <= (heute - tag).days < tage or (m.group(1) == nr and tag == heute):
                continue
            if da is not None and f"{m.group(1)}-{m.group(2)}" not in da:
                continue
            out |= lesen(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, KeyError) as e:
            print(f"{f.name} skipped: {e}", file=sys.stderr)
    return out


def vergebene(ordner: Path, nr: str, heute: dt.date, zweige: Optional[Iterable[str]] = None, tage: int = VERGEBEN_TAGE) -> set:
    """(dossier, question) pairs given to runs lately (assign-<nr>-<yyyymmdd>.json), see _zuteilungen."""
    return _zuteilungen(ordner, "assign", nr, heute, zweige, tage, lambda data: {(p["dossier"], p["leitfrage"]) for p in data})


def vergebene_backlog(ordner: Path, nr: str, heute: dt.date, zweige: Optional[Iterable[str]] = None, tage: int = VERGEBEN_TAGE) -> set:
    """Topics of backlog.md given to runs lately (backlog-<nr>-<yyyymmdd>.json, a list of texts), see _zuteilungen (#442)."""
    def lesen(data: Any) -> set:
        if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
            raise ValueError("not a list of topics")
        return {" ".join(x.split()) for x in data}
    return _zuteilungen(ordner, "backlog", nr, heute, zweige, tage, lesen)


def backlog_themen(text: str, n: int, vergeben: Iterable[str] = ()) -> List[str]:
    """The next n open topics (`- [ ]`) of katalog/backlog.md from the top, without those another run works on. A topic is its
    text; the same text twice counts once."""
    weg = {" ".join(v.split()) for v in vergeben}
    out: List[str] = []
    for zeile in text.splitlines():
        m = re.match(r"\s*- \[ \]\s+(.*\S)", zeile)
        thema = " ".join(m.group(1).split()) if m else ""
        if thema and thema not in weg and len(out) < n:
            out.append(thema)
            weg.add(thema)
    return out


# ---------------------------------------------------------------- checks before a commit

def _gate():
    """tools/gate.py of this checkout (private pipeline), or None in an installed package or a public checkout."""
    path = REPO_ROOT / "tools" / "gate.py"
    if not path.is_file():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("mechvane_gate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pruefen(files: List[Path], run_sources: bool = True, deckel_ausnahme: bool = False) -> List[str]:
    """Problems with dossier files and new catalog entries before a commit to main (empty list = fine), ADR 0005.
    Entries go through the gate's own checks when tools/gate.py is there (schema, id unique in the tree, pruefstatus
    "offen", url and quote per source, and with `run_sources` the strict source check of a standing order: quote verbatim,
    numbers found, no start page, no short quote); without the gate only the schema checks run. Public dossiers may only
    link public entries; new dossiers count against the weekly cap unless the user approved an exception."""
    problems = []
    public_ids = {e["id"] for e in katalog.load(validate_entries=False, include_private=False)}
    all_ids = {e["id"] for e in katalog.load(validate_entries=False)}
    public_dir = DEFAULT_THEMEN_DIR.resolve()
    entries, new_dossiers = [], []
    for f in files:
        f = Path(f).resolve()  # a relative name given inside katalog/themen still counts as a dossier
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            problems.append(f"{f}: not readable ({e})")
            continue
        if not isinstance(data, dict):
            problems.append(f"{f.name}: not a JSON object")
            continue
        if f.parent.name == "themen":
            try:
                if data.get("id") != f.stem:
                    raise ValueError(f"id {data.get('id')!r} differs from the file name")
                if "_privat" in data:
                    raise ValueError("_privat is set when loading, it does not belong in the file")
                # a public dossier ships in the wheel: it must not link entries from the private folder
                validate(data, public_ids if f.parent == public_dir else all_ids)
            except ValueError as e:
                problems.append(f"{f.name}: {e}")
            if f.parent == public_dir and not _tracked(f):
                new_dossiers.append(f.stem)
            continue
        entries.append(f)
    if new_dossiers and not deckel_ausnahme:
        cap = deckel()
        if cap["frei"] is not None and len(cap["neu"]) > DECKEL:
            problems.append(f"weekly cap: {len(cap['neu'])} new dossiers this quota week ({', '.join(cap['neu'])}), "
                            f"at most {DECKEL} without the user's OK")
    if not entries:
        return problems
    gate = _gate()
    rel = []
    for f in entries:
        try:
            rel.append(str(f.relative_to(REPO_ROOT)))
        except ValueError:
            problems.append(f"{f.name}: outside the repository")
    if gate is not None and rel:
        ok, note = gate.catalog_checks(str(REPO_ROOT), rel, require_offen=True)
        if not ok:
            problems += [l for l in note.splitlines() if l.strip()] or [note]
        elif run_sources:
            ok, note, _ = gate.entries_sources_ok(str(REPO_ROOT), rel, strict=True)
            if not ok:
                problems.append(note)
        return problems
    for f in entries:  # without the gate: the schema part only
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            katalog.validate(data)
            if data.get("id") != f.stem:
                raise ValueError(f"id {data.get('id')!r} differs from the file name")
            if data.get("pruefstatus") != "offen":
                raise ValueError("a new entry has pruefstatus 'offen'")
        except (OSError, ValueError) as e:
            problems.append(f"{f.name}: {e}")
    return problems


def _tracked(f: Path) -> bool:
    try:
        p = subprocess.run(["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"HEAD:{f.relative_to(REPO_ROOT).as_posix()}"],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return p.returncode == 0


def _snapshot(repo: Path, ref: str, dest: Path) -> bool:
    """Extract katalog/ of a git ref into dest (git archive). The queue picks questions from origin/main: the agent's clone
    starts there, and the checkout of REPO is not pulled during the night, so a second standing order would otherwise get
    the questions the first one already answered."""
    if not ref or ref.startswith("-"):
        return False  # an empty ref or one git would read as an option
    try:
        arc = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref, "katalog"], capture_output=True, timeout=60)
        if arc.returncode != 0:
            return False
        with tarfile.open(fileobj=io.BytesIO(arc.stdout)) as tf:
            members = [m for m in tf.getmembers() if (m.isfile() or m.isdir()) and not m.name.startswith(("/", ".."))
                       and ".." not in Path(m.name).parts]
            if hasattr(tarfile, "data_filter"):
                tf.extractall(dest, members=members, filter="data")
            else:  # Python before 3.11.4: the member list above already drops absolute and parent paths
                tf.extractall(dest, members=members)
    except (OSError, subprocess.SubprocessError, tarfile.TarError):
        return False
    (dest / "katalog" / "themen").mkdir(parents=True, exist_ok=True)
    return (dest / "katalog" / "eintraege").is_dir()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m mechvane.themen", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    for name, was in (("naechste", "questions"), ("backlog", "topics of backlog.md")):
        p_n = sub.add_parser(name)
        p_n.add_argument("--n", type=int, default=3)
        p_n.add_argument("--json", action="store_true")
        p_n.add_argument("--ref", help="read katalog/ from this git ref (the queue: origin/main), not the working tree")
        p_n.add_argument("--vergeben", type=Path, metavar="DIR", help=f"leave out {was} given to other runs lately (the queue: build/queue)")
        p_n.add_argument("--auftrag", default="", help="with --vergeben: number of the own standing order")
        p_n.add_argument("--zweige", help="with --vergeben: existing branches, separated by white space; only runs that left one count")
        p_n.add_argument("--heute", help="with --vergeben: date of the night, yyyymmdd (default: today)")
    sub.add_parser("deckel")
    p_p = sub.add_parser("pruefen")
    p_p.add_argument("files", nargs="+", type=Path)
    p_p.add_argument("--ohne-quellen", action="store_true", help="skip the source check (offline)")
    p_p.add_argument("--deckel-ausnahme", action="store_true", help="the user approved more new dossiers this week (e.g. #269)")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        eintraege = katalog.load(validate_entries=False)
        for d in load():
            r = reifegrad(d, eintraege)
            offen = sum(q["status"] == "offen" for q in d["leitfragen"])
            print(f"{d['id']:40} {r['stufe']} {r['name']:12} offen {offen:3}  {r['fehlt']}")
    elif a.cmd == "naechste":
        heute = dt.datetime.strptime(a.heute, "%Y%m%d").date() if a.heute else dt.date.today()
        weg = vergebene(a.vergeben, a.auftrag, heute, a.zweige.split() if a.zweige else None) if a.vergeben else set()
        if a.ref is not None:
            with tempfile.TemporaryDirectory() as td:
                if not _snapshot(REPO_ROOT, a.ref, Path(td)):
                    print(f"katalog/ not readable from git ref {a.ref!r}", file=sys.stderr)
                    return 2
                picks = naechste(a.n, load(Path(td) / "katalog" / "themen", include_private=False),
                                 katalog.load(Path(td) / "katalog" / "eintraege", validate_entries=False, include_private=False),
                                 vergeben=weg)
        else:
            picks = naechste(a.n, vergeben=weg)
        if a.json:
            print(json.dumps(picks, ensure_ascii=False, indent=1))
        else:
            for p in picks:
                print(f"- [{p['dossier']} / {p['leitfrage']}] ({p['art']}, Bereich {p['bereich']}) {p['frage']}")
    elif a.cmd == "backlog":
        heute = dt.datetime.strptime(a.heute, "%Y%m%d").date() if a.heute else dt.date.today()
        belegt = vergebene_backlog(a.vergeben, a.auftrag, heute, a.zweige.split() if a.zweige else None) if a.vergeben else set()
        with tempfile.TemporaryDirectory() as td:
            if a.ref is not None and not _snapshot(REPO_ROOT, a.ref, Path(td)):
                print(f"katalog/ not readable from git ref {a.ref!r}", file=sys.stderr)
                return 2
            try:
                text = ((REPO_ROOT if a.ref is None else Path(td)) / "katalog" / "backlog.md").read_text(encoding="utf-8")
            except (OSError, ValueError) as e:
                print(f"backlog.md not readable: {e}", file=sys.stderr)
                return 2
        themen_liste = backlog_themen(text, a.n, belegt)
        print(json.dumps(themen_liste, ensure_ascii=False, indent=1) if a.json else "\n".join(f"- {x}" for x in themen_liste))
    elif a.cmd == "deckel":
        print(json.dumps(deckel(), ensure_ascii=False))
    elif a.cmd == "pruefen":
        problems = pruefen(a.files, run_sources=not a.ohne_quellen, deckel_ausnahme=a.deckel_ausnahme)
        for pr in problems:
            print("FEHLER", pr)
        print("ok" if not problems else f"{len(problems)} Fehler")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
