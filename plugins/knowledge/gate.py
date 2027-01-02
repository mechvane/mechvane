"""Gate for the knowledge plugin (#591): its entries must answer like the Python side: `lookup` like `mechvane/katalog_lookup.py`,
`search` and `entry` like `mechvane/katalog_suche.py`.

Asks both the same questions and compares the whole answers. The lookups are built from the catalog itself: every table under
each of its names, every row, sizes beside and between the rows, every key alias, wrong units, conflicting and missing keys, every
material under each spelling with every property, and a list of awkward texts. The searches are the question sets of
`tests/knowledge/`, sentences and ids of the catalog, the glossary's keys, and filters. Both sides see the same public entries.

Then the built plugin (build.sh) answers a few of them inside SolidCraft, which also shows its fuel, memory and time.

`packages` checks that the two packages differ only in the own sources. `own` asks the same questions with a made-up folder of own
sources (#594), `own-solidcraft` walks the installed package `mechvane-knowledge-own` through allowing the folder,
`connect`, a missing, damaged and foreign store, a taken back permission and the largest store.

    plugins/knowledge/build.sh && python3 plugins/knowledge/gate.py [packages words lookup search entry own own-solidcraft solidcraft]

About a minute, SOLIDCRAFT_CLI as for the other gates.
"""
import contextlib
import json
import math
import multiprocessing
import os
import random
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from mechvane import katalog_lookup as kl  # noqa: E402
from mechvane import katalog_suche as ks  # noqa: E402
from mechvane import install, sources  # noqa: E402
from mechvane.solidcraft import Session  # noqa: E402

# what the catalog must give, so that two empty answers cannot pass
MUST = {"ok": 1500, "no_value": 5, "not_found": 500, "missing_keys": 50, "unknown_key": 50, "unknown_table": 30, "ambiguous_table": 10,
        "unknown_column": 10, "invalid_key": 50, "conflicting_keys": 10, "generic_material": 20, "property_not_found": 200,
        "ambiguous_material": 1, "overview": 1, "error": 1}
MUST_SEARCH = {"hits": 1500, "nothing": 50, "weak": 50, "missing": 500, "unknown filter": 20, "unknown area": 1}
# sentences that name a tool of the MCP server, and what the plugin says instead
PHRASES = [("use knowledge_lookup)", "use the command `lookup`)"), ("more (knowledge_entry)", "more (command `entry`)"),
           ("read knowledge_entry before", "read the whole `entry` before"),
           ("otherwise call knowledge_gap before", "otherwise say that the catalog has no source for it before"),
           ("call knowledge_gap, never", "say so, never"),
           ("knowledge_entry gives the whole entry", "The command `entry` gives the whole entry, `lookup` one row of a table")]
PLAIN, OWN = "mechvane-knowledge", "mechvane-knowledge-own"  # the two packages of build.sh
OWN_NOTE = " Own sources too."  # tells the assistant the packages apart when both are installed
PUBLIC = []  # the entries both sides see
# the built-in assistant cuts a tool's answer here (crates/ui-egui/src/agent_chat/api_client.rs)
MAX_BYTES = 20_000


def public_entries():
    """The entries the plugin embeds: a free source with an address, no book, nothing private."""
    out = []
    for path in sorted((ROOT / "katalog" / "eintraege").glob("*/*.json")):
        e = json.loads(path.read_text(encoding="utf-8"))
        src = [{k: q.get(k) for k in ("url", "stelle")} for q in e.get("quellen") or []
               if str(q.get("url", "")).startswith(("http://", "https://")) and not q.get("werk")]
        if src and not e.get("_privat"):
            out.append({**e, "quellen": src, "_area": path.parent.name})
    return out


def table_questions(entries, rnd):
    tables = [e for e in entries if e.get("tabelle")]
    for e in tables:
        tab = e["tabelle"]
        keys, cols = tab["schluessel"], [c["spalte"] for c in tab["spalten"]]
        names = [e["id"], tab["norm"], tab.get("kurzname") or tab["norm"], *(tab.get("alias") or [])]
        names += [n.lower() for n in names] + [n.replace(" ", "") for n in names] + [n + " Teil 1" for n in names[:3]]
        names += [f"{n} {w}" for n in names[:3] for w in ("Tabelle", "Abmessungen", "Nut", "Welle", "Kopfschraube", "2011")]
        for n in names:
            yield {"table": n}
            yield {"table": n, "columns": [cols[-1]]}
            yield {"table": n, "keys": {k["spalte"]: _probe(tab["zeilen"][0][k["spalte"]]) for k in keys}}
        for r in tab["zeilen"]:
            full = {k["spalte"]: _probe(r[k["spalte"]]) for k in keys}
            yield {"table": e["id"], "keys": full}
            yield {"table": e["id"], "keys": {k["name"]: full[k["spalte"]] for k in keys}}
            yield {"table": e["id"], "keys": {k: str(v).replace(".", ",") for k, v in full.items()}, "columns": rnd.sample(cols, min(2, len(cols)))}
            for c in cols:
                yield {"table": e["id"], "keys": full, "columns": [c]}
            for k in keys:
                one = full[k["spalte"]]
                yield {"table": e["id"], "keys": {k["spalte"]: one}}
                yield {"table": e["id"], "keys": {x: v for x, v in full.items() if x != k["spalte"]}}
                if isinstance(one, (int, float)):
                    edges = [v for v in (r[k["spalte"]].values() if isinstance(r[k["spalte"]], dict) else [one]) if isinstance(v, (int, float))]
                    for x in {y + d for y in edges for d in (0, 0.5, -0.5, 1, -1, 0.01, 1e-13)}:
                        yield {"table": e["id"], "keys": {**full, k["spalte"]: x}}
                    for raw in (f"{one} mm", f"{one}mm", f"{one} cm", f"Ø {one}", f"{one} N", "", "  ", None, True, [one], "x", -one, 1e9, 0, "1" * 400, f"{one}\u00a0mm", f"{one}\u2009mm"):
                        yield {"table": e["id"], "keys": {**full, k["spalte"]: raw}}
                else:
                    for raw in (one.lower(), one + " ", one.replace(" ", ""), "M7", "m 8", "M8x1", "M 10,0", 8, 8.8, "8,8", "12.9", "99", None, True, ["a'b"]):
                        yield {"table": e["id"], "keys": {**full, k["spalte"]: raw}}
        first = {k["spalte"]: _probe(tab["zeilen"][0][k["spalte"]]) for k in keys}
        aliases = [a for c, al in kl._KEY_ALIASES.items() for a in (c, *al)]
        aliases += ["Wellendurchmesser", "shaft diameter", "bore diameter", "Bohrungsdurchmesser", "Nutdurchmesser", "groove diameter",
                    "Innendurchmesser", "minor diameter", "Durchmesser", "diameter", "nominal diameter", "D", "d", "D1", "d1", "Norm", "foo", "ü"]
        for a in aliases:
            yield {"table": e["id"], "keys": {a: _probe(tab["zeilen"][0][keys[-1]["spalte"]])}}
            yield {"table": e["id"], "keys": {**first, a: 12}}
            yield {"table": e["id"], "keys": {**first, a: "it's \"x\""}}
        for c in [x for s in tab["spalten"] for x in (s["spalte"].upper(), s["name"], s["name"][:5], s["name"].split()[0])] + ["xyz", "µ", "", None]:
            yield {"table": e["id"], "keys": first, "columns": [c]}
            yield {"table": tab["norm"], "keys": first, "columns": c or ""}
    for t in ("DIN 912", "ISO 4762", "DIN", "471", "din471", "DIN 47", "DIN 4711", "Sicherungsring", "Sicherungsringe", "Passfeder", "retaining ring",
              "Bolzen", "bolt", "Wellendichtring", "DIN EN ISO 8752", "ISO 8752", "DIN 1481", "DIN 7346", "ISO 8750", "DIN 471 DIN 472", "DIN 6885-1",
              "DIN 6885 Blatt 1", "DIN 6885-2", "VDI 2230", "VDI 2230-1 M8", "Anziehdrehmoment", "Keilwelle", "DIN ISO 14", "it's", 'a"b\'c', "µ", "Ø 24",
              "  ", "471 Welle", "Sicherungsring Welle", "Sicherungsring Bohrung", "Spannstift", "Zylinderstift", "Splint", "\\", "Maße\nneu"):
        for extra in ({}, {"keys": {"d": 24}}, {"keys": {"d1": 24, "D1": 25}}, {"columns": ["n_abl"]}, {"keys": {"norm": "DIN 471", "nenngroesse": 30}}):
            yield {"table": t, **extra}


def _probe(v):
    """A key value of this row: the value itself, or a size inside its range."""
    if not isinstance(v, dict):
        return v
    lo, hi = v.get("ab", v.get("ueber")), v.get("bis", v.get("unter"))
    return hi if "bis" in v else lo if "ab" in v else (lo + hi) / 2 if None not in (lo, hi) else (hi - 1 if lo is None else lo + 1)


def material_questions(entries):
    props = [a for spec in kl._PROPERTY_SPECS for a in spec[1]]
    props += ["Randhärte", "Härte HRC", "hardness HV", "surface hardness", "Shore D", "min", "xyz", "Zugfestigkeit Rm", "fließgrenze", "  ", "R_p0,2 (min)"]
    mats = [e for e in entries if e["_area"] == "werkstoffe"]
    for e in mats:
        gb = e.get("geltungsbereich") or {}
        names = [str(w) for w in gb.get("werkstoff") or []]
        conds = [str(c) for c in gb.get("festigkeitsklasse") or []]
        own = [x for w in e.get("werte") or [] for x in (w["name"], w["name"].split("(")[0])]
        for p in props + own:
            yield {"material": names[-1], "property": p}
        for n in names:
            variants = {n, n.lower(), n.replace(" ", ""), n.replace("-", " "), f"Werkstoff {n}", f"{n} (blank)", n + "+", "AA" + n, n + " T6", n + "T6",
                        n + " H111", n + "+N", n + " Grade 5", n + "-O", n[:-1]}
            for v in variants | {f"{n} {c}" for c in conds} | {f"{n}{c}" for c in conds}:
                yield {"material": v}
                yield {"material": v, "property": "yield strength"}
                yield {"material": v, "property": "hardness"}
    for m in sorted(kl._GENERIC_MATERIALS) + ["Holz", "unobtainium", "7", "6", "AA6061", "6061 T6", "EN AW-6082 T651", "304", "AISI 304L", "1.4301 stainless",
                                              "Edelstahl 1.4301", "S355J2+N", "PLA+", "PA 6", "Ti-6Al-4V Grade 23 ELI", "+", "µ", "it's", "C45/1.0503", "EN-GJL-250"]:
        for p in (None, "Dichte", "yield strength"):
            yield {"material": m, "property": p}


def normal(x):
    """JSON as both sides mean it: 24 and 24.0 are the same number."""
    if isinstance(x, dict):
        return {k: normal(v) for k, v in x.items()}
    if isinstance(x, list):
        return [normal(v) for v in x]
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else x


def search_questions(entries, rnd):
    asked = [json.loads(line)["frage"] for f in sorted((ROOT / "tests" / "knowledge").glob("fragen*.jsonl"))
             for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    glossary = json.loads(ks.GLOSSAR.read_text(encoding="utf-8"))
    keys = [k for part in glossary.values() if isinstance(part, dict) for k in part]
    words = sorted({w for q in asked for w in q.split()})
    texts = [*asked, *keys, *words, *(e["id"].replace("_", " ") for e in entries), *(e["aussage"][:120] for e in entries)]
    texts += [" ".join(rnd.sample(words, n)) for n in (2, 3, 5, 8) for _ in range(150)]
    texts += [f"{rnd.choice(keys)} {rnd.choice((6, 8, 24, 48, 110, 0.5))} {rnd.choice(('mm', 'N', '°', '%', '', 'inch'))}" for _ in range(300)]
    texts += ["17-4PH yield strength", "17-4 PH 30 mm", "AISI 304 stainless 1000 mm", "6061 T6", "1500 U/min", "die casting wall", "die width", "M8", "Ø 24 mm",
              "24mm Welle", "ø24 µm", "1,5 mm", "back out", "o ring gland", "o-ring", "35-mm-welle", "ß", "²", "  ", "?", "mm", "42", "ip rating", "tr thread", "x" * 3000,
              "Kernlochdurchmesser M8", "Vorlochdurchmesser"]
    for t in texts:
        if t.strip():
            yield {"question": t}
    materials = ["Aluminium", "steel", "Stainless Steel", "S355", "6082", "PLA", "Holz", "it's", "PA 6", "metal", "1.4301", "stainless-steel", "µ"]
    processes = ["CNC-Fräsen", "cnc milling", "3D printing", "FDM", "casting", "welding", "Schmieden", "machining"]
    for n, t in enumerate(asked):
        yield {"question": t, "material": materials[n % len(materials)], "limit": 1 + n % 12}
        yield {"question": t, "process": processes[n % len(processes)], "material": materials[n % 5]}
        yield {"question": t, "area": rnd.choice(sorted({e["_area"] for e in entries})), "limit": 10}
    yield {"question": "M8", "area": "Schrauben"}
    yield {"question": "M8", "area": "nichts"}


def python_answer(entry, q, entries):
    """What the Python side says, with the plugin's words for the tools."""
    if entry == "lookup":
        return kl.lookup(**q, entries=entries, areas_map={})
    if entry == "search":
        out = ks.search_tool(q["question"], entries, [], q.get("area"), q.get("material"), q.get("process"), q.get("limit", 5))
    else:
        out = ks.full_entry(q["id"], entries, next(e["_area"] for e in entries if e["id"] == q["id"]))
    text = json.dumps(out, ensure_ascii=False)
    for old, new in PHRASES:
        text = text.replace(old, new)
    return json.loads(text)


def _see(entries):
    """What both sides see: the public entries and their areas."""
    PUBLIC[:] = entries
    ks.areas = lambda folder=None: {e["id"]: e["_area"] for e in PUBLIC}


def _python_answer(job):
    return json.loads(json.dumps(python_answer(*job, PUBLIC), ensure_ascii=False))


def kinds(entry, want):
    """What sort of answer this is, for the counts that must be reached."""
    if entry == "entry":
        return []
    if entry == "lookup":
        return [want["status"]]
    if "error" in want:
        return ["unknown area"]
    hits = want.get("hits", [])
    return [k for k, yes in (("hits", hits), ("nothing", not hits), ("weak", want.get("weak")), ("missing", any(h.get("missing") for h in hits)),
                             ("unknown filter", "no entry is scoped" in want.get("note", ""))) if yes]


def compare(entry, questions, entries, must, store=None):
    questions = list({json.dumps(q, sort_keys=True, ensure_ascii=False): q for q in questions}.values())
    run = subprocess.run(["cargo", "run", "-q", "--release", "--example", "answer_lines", *(["--", str(store)] if store else [])], cwd=HERE, text=True, encoding="utf-8",
                         input="".join(json.dumps([entry, q], ensure_ascii=False) + "\n" for q in questions), stdout=subprocess.PIPE)
    answers = run.stdout.splitlines()
    if run.returncode or len(answers) != len(questions):
        print(f"FAIL {entry}: the plugin side stopped after {len(answers)} of {len(questions)} answers")
        return 1
    with multiprocessing.Pool(4, _see, (entries,)) as pool:  # Python is the slow side
        wanted = pool.map(_python_answer, [(entry, q) for q in questions], chunksize=50)
    bad, seen, largest = 0, Counter(), (0, None)
    for q, line, want in zip(questions, answers, wanted):
        got = json.loads(line)
        seen.update(kinds(entry, want))
        # as a tool the answer comes back indented
        largest = max(largest, (len(json.dumps(got, ensure_ascii=False, indent=2).encode()), json.dumps(q, ensure_ascii=False)))
        if normal(want) != normal(got) or list(want) != list(got):
            bad += 1
            if bad <= 12:
                diff = [k for k in {**want, **got} if normal(want.get(k)) != normal(got.get(k))]
                print(f"FAIL {entry} {json.dumps(q, ensure_ascii=False)[:300]}")
                for k in diff or ["(order of keys)"]:
                    print(f"   {k}: python {json.dumps(want.get(k), ensure_ascii=False)[:600]}\n   {' ' * len(k)}  plugin {json.dumps(got.get(k), ensure_ascii=False)[:600]}")
    few = {k: (seen[k], n) for k, n in must.items() if seen[k] < n}
    print(f"{entry}: {len(questions)} questions over {len(entries)} entries, {bad} different; {dict(seen)}")
    print(f"   largest answer {largest[0]} bytes: {largest[1][:200]}")
    if few:
        print(f"FAIL {entry}: too few answers of a kind (got, wanted): {few}")
    if largest[0] > MAX_BYTES:
        print(f"FAIL {entry}: an answer is longer than {MAX_BYTES} bytes")
    return bad + len(few) + (largest[0] > MAX_BYTES)


def compare_words():
    """The word lists the plugin copies."""
    src = (HERE / "src" / "words.rs").read_text(encoding="utf-8")
    lists = {m[1]: re.findall(r'"([^"]+)"', m[2]) for m in re.finditer(r"pub const (\w+): &\[&str\] = &\[(.*?)\];", src, re.S)}
    filters = {m[1]: re.findall(r'"([^"]+)"', m[2]) for m in re.finditer(r'^    \("([^"]+)", &\[(.*?)\]\),$', src, re.M)}
    wrong = [n for n in ("STOP", "UNITS", "NON_DIM_PRE", "FILLER") if lists.get(n) != sorted(getattr(ks, "_" + n))]
    wrong += ["FILTER_WORDS"] * (filters != ks._FILTER_WORDS or [len(k) for k in filters] != sorted(map(len, filters), reverse=True))
    if wrong:
        print(f"FAIL src/words.rs differs from katalog_suche.py: {wrong}")
    return len(wrong)


def compare_packages():
    """Two packages until a folder can be optional at install: the same entries, and everything about own sources in one of them only.
    The plain one asks for no folder (the install window insists on every folder a manifest names) and cannot open a file at all."""
    plain, own = (json.loads((HERE / p / "plugin.json").read_text(encoding="utf-8")) for p in (PLAIN, OWN))
    wrong = []
    if [plain["id"], own["id"]] != [PLAIN, OWN] or plain["name"] == own["name"] or plain["description"] == own["description"]:
        wrong.append("ids, names or descriptions do not tell the packages apart")
    if "permissions" in plain["runtime"] or plain["capabilities"] != ["commands@0.2"] or plain["runtime"]["commands"]:
        wrong.append("the plain package asks for a permission")
    if own["runtime"]["permissions"] != {"files": [{"name": "store", "read": True}]}:
        wrong.append("the own package asks for more than reading one folder")
    shared = [e for e in json.loads(json.dumps(own["runtime"]["entries"])) if e["name"] != "connect"]
    for e in shared:
        if not e["description"].endswith(OWN_NOTE) or e["input_schema"]["properties"].pop("sources", None) is None:
            wrong.append(f"`{e['name']}` of the own package does not offer the own sources")
        e["description"] = e["description"].removesuffix(OWN_NOTE)
    if shared != plain["runtime"]["entries"]:
        wrong.append("the entries differ in more than `connect`, `sources` and the note")
    if any(plain[k] != own[k] for k in ("version", "min_host_version")) or plain["runtime"]["limits"] != own["runtime"]["limits"]:
        wrong.append("version, oldest SolidCraft or limits differ")
    code = {p: (HERE / p / f"{p}.wasm").read_bytes() for p in (PLAIN, OWN)}
    for d in (plain, own):
        # what the window shows: every button with a name and an icon of its own; `lookup` takes an object, no dialog can fill it
        shown = [e["name"] for e in d["runtime"]["entries"] if e.get("host_ui") is not False]
        named = all(e["input_schema"].get("title") and (HERE / d["id"] / e["input_schema"].get("x-solidcraft-icon", "-")).is_file()
                    for e in d["runtime"]["entries"] if e["name"] in shown)
        # SolidCraft cuts a group's label at 38 px ("Catal…"): about six letters
        if any(len(g["label"]) > 6 for g in d["runtime"]["ribbon_groups"]):
            wrong.append(f"{d['id']}: a ribbon label that SolidCraft cuts off")
        if "lookup" in shown or not named or [g["entries"] for g in d["runtime"]["ribbon_groups"]] != [shown]:
            wrong.append(f"{d['id']}: a button without a name or an icon, or one that no dialog can run")
    if plain["runtime"]["ribbon_groups"][0]["label"] == own["runtime"]["ribbon_groups"][0]["label"]:
        wrong.append("the ribbon does not tell the packages apart")
    for interface in (b"craft:plugin/files", b"craft:plugin/user-storage"):
        if interface in code[PLAIN] or interface not in code[OWN]:
            wrong.append(f"{interface.decode()} must be in the own package and not in the plain one")
    for p in (PLAIN, OWN):
        with zipfile.ZipFile(HERE / f"{p}.zip") as z:
            icons = {f"icons/{f.name}": f.read_bytes() for f in (HERE / p / "icons").glob("*.svg")}
            if {n: z.read(n) for n in z.namelist()} != {"plugin.json": (HERE / p / "plugin.json").read_bytes(), f"{p}.wasm": code[p], **icons}:
                wrong.append(f"{p}.zip is not the folder {p}, run build.sh")
    for w in wrong:
        print(f"FAIL packages: {w}")
    print(f"packages: {len(plain['runtime']['entries'])} shared entries, {len(wrong)} problems")
    return len(wrong)


def compare_in_solidcraft(entries):
    """The built component in a headless session: same answers, within the limits its manifest asks for."""
    folder = str(HERE / PLAIN)
    questions = [("lookup", q) for q in (
        {"table": "DIN 471", "keys": {"d1": 24}}, {"table": "DIN 6885-1", "keys": {"d": 25}}, {"material": "6082 T6", "property": "yield strength"},
        {"table": "VDI 2230-1", "keys": {"groesse": "M8", "festigkeitsklasse": "8.8"}}, {"material": "Holz"}, {})]
    questions += [("search", q) for q in (
        {"question": "M8 8.8 tightening torque"}, {"question": "Einschraubtiefe Aluminium M8 Sackloch", "material": "Aluminium"},
        {"question": "static o-ring groove 2 mm cross section, which depth and width do I need for a cover with water inside at 10 bar?"},
        {"question": "Neutronenfluss"})]
    questions.append(("entry", {"id": "oring_nutmasse_2mm_statisch"}))
    bad = 0
    with Session(allow_paths=[str(HERE)]) as s:
        check = s.cmd("plugin.check", {"path": folder})
        approval = s.cmd("plugin.inspect", {"path": folder})["approval"]
        for entry, q in questions:
            out = s.cmd("plugin.run", {"path": folder, "approval": approval, "entry": entry, "params": q})
            got = json.loads(out["result"]) if isinstance(out["result"], str) else out["result"]
            same = normal(got) == normal(json.loads(json.dumps(python_answer(entry, q, entries))))
            bad += not same
            u = out["usage"]
            print(f"{'ok  ' if same else 'FAIL'} in SolidCraft {entry} {json.dumps(q, ensure_ascii=False)[:90]}: fuel {u['fuel_consumed'] / 1e6:.0f} M, "
                  f"{u['memory_peak_bytes'] / 2**20:.0f} MiB, {u['running_ms']} ms")
    if not check.get("ok"):
        print(f"FAIL plugin.check: {check}")
    return bad + (not check.get("ok")) + compare_as_tools(questions, entries)


@contextlib.contextmanager
def throwaway(*allow):
    """(session, profile folder) with a profile of its own, so that nothing is installed for the user."""
    cli, old = str(install.find_cli()), dict(os.environ)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        home = str(Path(home).resolve())  # Windows CI has a short (8.3) TEMP, and SolidCraft refuses such names for an agent
        os.environ.update({k: home for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME")})
        try:
            with Session(allow_paths=[str(HERE), home, *map(str, allow)], executable=cli) as s:
                yield s, home
        finally:
            os.environ.clear()
            os.environ.update(old)


def install_package(s, plugin, store=None, replace=False):
    package = str(HERE / f"{plugin}.zip")
    dry = s.cmd("plugin.install", {"path": package, "dry_run": True})
    allow = {"folders": [{"name": "store", "path": str(store), "read": True, "write": False}]} if store else {}
    s.cmd("plugin.install", {"path": package, "approval": dry["approval"], "archive": dry["archive"], "approve": allow, **({"replace": True} if replace else {})})


def ask(s, plugin, entry, q):
    """The answer of the installed plugin as the assistant gets it, or the refusal as text."""
    try:
        got = s.tool(f"{plugin}.{entry}", q)
    except Exception as e:  # noqa: BLE001  a refusal is a finding, the next question still counts
        return str(e)
    return got.get("result", got) if isinstance(got, dict) else got


def compare_as_tools(questions, entries):
    """The package installed in a throwaway profile and called as the assistant does. `plugin.run` on a folder does not check the
    input schema, a tool call does: without `additionalProperties` on `keys` every lookup of a size was refused (review of #593)."""
    bad = 0
    with throwaway() as (s, home):
        install_package(s, PLAIN)
        for entry, q in questions:
            got = ask(s, PLAIN, entry, q)
            if normal(got) != normal(json.loads(json.dumps(python_answer(entry, q, entries)))):
                bad += 1
                print(f"FAIL as a tool {entry} {json.dumps(q, ensure_ascii=False)[:90]}: {str(got)[:300]}")
        if not any(Path(home).rglob(f"{PLAIN}*")):
            bad += 1
            print("FAIL the plugin was not installed in the throwaway profile")
    print(f"as installed tools: {len(questions)} calls, {bad} different")
    return bad


# made-up tables: one whose name meets a public standard, decimal commas, two keys, half-open ranges, pairs and notes
OWN_TABLES = {
    "retaining.csv": "#title;Sicherungsring Hausnorm (erfunden)\n#place;Blatt 3\n#alias;DIN 471;WN 47\n#key;d1\n"
                     "d1: Wellendurchmesser [mm];m: Nutbreite [mm];d2 [mm]\n24;1,7;22,2\n31;1,9;28,1\n",
    "screws.csv": "#title,House screws (invented)\n#place,p. 7\n#key,size,class\nsize: thread [-],class: property class [-],MA: torque [N m],F [kN],note\n"
                  "M8,8.8,19.5,11..13,dry\nM8,10.9,27.5,16..18,\nM10,8.8,38.5,18..21,\n",
    "ranges.csv": "#title\tKeepers by size (invented)\n#place\tsheet 2\n#range\td\nd: axle diameter [mm]\ta [mm]\tscrew [-]\n"
                  ">16..25\t21\tM8\n>25..40\t26\tM10\n>40\t33\tM12\n",
    "mixed.csv": "#title;Invented classes\n#place;p. 1\n#key;class\nclass [-];f [MPa];material [-]\n8.8;641;1.4310\n10.9;941;1.7220\nA2-70;451;\n1/4;12;0815\n",
    "long.csv": "#title;Invented long list\n#place;p. 1\n#key;part;d\npart [-];d [mm];b [mm];note\n"
                + "".join(f"P-{i};{i % 7 + 1};{i * 3};invented remark\n" for i in range(4000)),
}
OWN_ENTRY = {**sources.TEMPLATE_ENTRY, "id": "own_ribs_alu", "aussage": "Erfunden: Rippen aus Aluminium sind mindestens 2,3 mm dick.",
             "werte": [{"name": "Mindestdicke Rippe", "wert": 2.3, "einheit": "mm"}], "begruendung": "erfunden", "ausnahmen": "keine",
             "geltungsbereich": {"werkstoff": ["Aluminium"], "verfahren": ["CNC-Fräsen"], "feature": ["Rippe"], "groesse": [], "festigkeitsklasse": []},
             "beziehungen": [{"typ": "widerspricht", "ziel": "own_example_rule", "text": "erfunden"}]}


def own_folder(folder, rows=0, tables=tuple(OWN_TABLES)):
    """A folder of own sources as a user makes it, checked. `rows` adds a table that fills the store."""
    sources.init(folder)
    listed = ["entries/example.json", "tables/example.csv", "entries/ribs.json"]
    (folder / "entries" / "ribs.json").write_text(json.dumps(OWN_ENTRY), encoding="utf-8")
    tables = {k: OWN_TABLES[k] for k in tables}
    for n in range(rows // 4000):
        head = f"#title,Filler {n} of invented values\n#place,p. {n}\n#key,x\nx: size [mm],y: first [mm],z: second [mm],note\n"
        tables[f"filler{n}.csv"] = head + "".join(f"{i},{i * 3 + n},{i * 7},invented remark on this size of the series\n" for i in range(4000))
    for name, text in tables.items():
        (folder / "tables" / name).write_text(text, encoding="utf-8")
        listed.append(f"tables/{name}")
    item = {"title": "Invented works standard", "edition": "2026", "model_may_read": True}
    (folder / sources.LIST).write_text(json.dumps({"sources": [{"file": f, **item} for f in listed]}), encoding="utf-8")
    results = sources.check(folder)
    left = [r for r in results if r.file in listed and r.status != "accepted"]
    assert not left and sum(r.status == "accepted" for r in results) == len(listed), left
    entries, problem = sources.load(folder)
    assert not problem, problem
    return folder / sources.STORE, entries


def compare_own(public, rnd):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp).resolve()
        store, own = own_folder(tmp / "mine")
        both = public + own
        _see(both)
        try:
            lookups = [*table_questions([e for e in own if e["id"] != "own_long"], rnd), {"table": "own_long"}, {"table": "own_long", "keys": {"d": 3}},
                       {"table": "own_long", "keys": {"part": "P-77"}}, {"table": "own_long", "keys": {"part": "Q"}}, {"table": "own_long", "keys": {"part": "P-77", "d": 1}},
                       {"table": "own_long", "keys": {"part": "P-77", "d": 2}}, {"table": "own_mixed", "keys": {"class": 8.8}},
                       *rnd.sample([*table_questions(public, rnd)], 1500), {"table": "DIN 471"}, {"table": "WN 47"}, {}]
            searches = [*search_questions(both, rnd)]
            own_words = [{"question": t} for e in own for t in (e["id"], e["aussage"], e["quellen"][0]["werk"])]
            own_words += [{"question": t, **f} for t in ("Rippe Aluminium", "rib thickness", "house screws M8", "Sicherungsring Welle 24 mm", "keepers axle", "invented")
                          for f in ({}, {"area": "own"}, {"material": "Aluminium"}, {"material": "PA6", "area": "own"}, {"process": "CNC-Fräsen"}, {"limit": 10})]
            bad = compare("lookup", lookups, both, {"ok": 300, "ambiguous_table": 1, "not_found": 100, "missing_keys": 10}, store)
            bad += compare("search", own_words + rnd.sample(searches, 1500), both, {"hits": 500, "missing": 200}, store)
            return bad + compare("entry", [{"id": e["id"]} for e in both], both, {}, store)
        finally:
            _see(public)


def own_in_solidcraft(public):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp).resolve()
        try:
            return _own_in_solidcraft(public, *reversed(own_folder(tmp / "mine")), tmp)
        finally:
            _see(public)


def _own_in_solidcraft(public, own, store, tmp):
    questions = [("lookup", {"table": "WN 47", "keys": {"d1": 24}}), ("lookup", {"table": "own_ranges", "keys": {"d": 25}}), ("lookup", {"table": "own_ranges", "keys": {"d": 16}}),
                 ("lookup", {"table": "DIN 471", "keys": {"d1": 24}}), ("search", {"question": "Mindestdicke Rippe Aluminium"}), ("entry", {"id": "own_ribs_alu"}),
                 ("entry", {"id": "oring_nutmasse_2mm_statisch"}), ("search", {"question": "M8 8.8 tightening torque"})]
    bad = 0

    def verdict(label, ok, seen=""):
        nonlocal bad
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} own sources in SolidCraft: {label}{'' if ok else ': ' + str(seen)[:600]}")

    def want(entry, q, entries):
        _see(entries)
        return normal(json.loads(json.dumps(python_answer(entry, q, entries))))

    def answers(s, label, entries, note=None, **extra):
        """Every question is answered from these entries, with this note."""
        for entry, q in questions:
            if entry == "entry" and q["id"] not in {e["id"] for e in entries}:
                continue
            got = ask(s, OWN, entry, {**q, **extra})
            said = got.pop("own_sources", None) if isinstance(got, dict) else None
            if said != (sources.NOT_USED + note if note else None) or normal(got) != want(entry, q, entries):
                return verdict(label, False, f"{entry} {q}: {said} {got}")
        verdict(label, True)

    def told(answer, connected):
        return isinstance(answer, dict) and answer.get("connected") is connected

    both, top = public + own, store / sources.OVERVIEW
    other, others = own_folder(tmp / "other", tables=("ranges.csv",))
    big, filler = own_folder(tmp / "large", rows=44_000)
    with throwaway(tmp) as (s, _):
        install_package(s, OWN)
        answers(s, "installed without a folder: the public catalog", public)
        got = ask(s, OWN, "connect", {})
        verdict("connect without a folder is refused", isinstance(got, str) and "store" in got, got)
        answers(s, "and changes nothing", public)
        install_package(s, OWN, store, replace=True)
        answers(s, "folder allowed, before connect: the public catalog", public)
        got = ask(s, OWN, "connect", {})
        verdict("connect", told(got, True) and got["entries"] == len(own), got)
        answers(s, "connected: both", both)
        private = ask(s, OWN, "lookup", {"table": "WN 47", "keys": {"d1": 24}})
        verdict("a private answer says so and names the work", isinstance(private, dict) and private.get("privat") is True and "Invented works standard" in json.dumps(private), private)
        answers(s, "`sources: public`: the public catalog", public, sources="public")
        whole = top.read_bytes()
        for label, data, note in (("no store", None, sources.NO_STORE), ("a damaged store", whole[:-20], sources.BROKEN),
                                  ("a store of another version", whole.replace(b'"format":1', b'"format":2'), sources.OTHER_FORMAT)):
            top.unlink() if data is None else top.write_bytes(data)
            answers(s, f"{label}: the public catalog, and the answer says why", public, note)
            got = ask(s, OWN, "connect", {})
            verdict("connect says why too, and that the sources stay connected", told(got, True) and note in got["note"], got)
        top.write_bytes(whole)
        answers(s, "the store is back: both", both)
        verdict("connect off", told(ask(s, OWN, "connect", {"off": True}), False))
        answers(s, "disconnected: the public catalog", public)
        verdict("connect again", told(ask(s, OWN, "connect", {}), True))
        install_package(s, OWN, other, replace=True)
        answers(s, "another folder while connected: its entries", public + others)
        install_package(s, OWN, replace=True)
        got = ask(s, OWN, "search", {"question": "M8"})
        verdict("permission taken back: the call fails and names the folder", isinstance(got, str) and "store" in got, got)
        answers(s, "but `sources: public` answers", public, sources="public")
        verdict("and connect off works", told(ask(s, OWN, "connect", {"off": True}), False))
        answers(s, "then everything answers again", public)
        install_package(s, OWN, big, replace=True)
        verdict("the largest store", told(ask(s, OWN, "connect", {}), True))
        size = sum(p.stat().st_size for p in big.iterdir())
        _see(public + filler)
        for entry, q in (("search", {"question": "Filler 3 first"}), ("lookup", {"table": "own_filler3", "keys": {"x": 3999}}), ("search", {"question": "M8 8.8 tightening torque"})):
            tool = next(t for t in s.cmd("plugin.tools", {"name": f"{OWN}.{entry}"})["tools"])
            out = s.cmd(f"{OWN}.{entry}", {"approval": tool["approval"], "params": q})
            got = json.loads(out["result"]) if isinstance(out["result"], str) else out["result"]
            u = out["usage"]
            fine = normal(got) == want(entry, q, public + filler) and u["fuel_consumed"] < 4e9 and u["memory_peak_bytes"] < 72 * 2**20 and u["running_ms"] < 2500
            verdict(f"{size / 1e6:.1f} MB, {entry}: fuel {u['fuel_consumed'] / 1e6:.0f} M, {u['memory_peak_bytes'] / 2**20:.0f} MiB, {u['running_ms']} ms (limits 5000 M, 96 MiB, 5000 ms)", fine, got)
    return bad


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parts = sys.argv[1:] or ["packages", "words", "lookup", "search", "entry", "own", "own-solidcraft", "solidcraft"]
    public = public_entries()
    _see(public)
    chance = random.Random(591)
    lookups = [*table_questions(public, chance), *material_questions(public), {}, {"table": "DIN 471", "material": "6082"}]
    run = {"packages": compare_packages, "words": compare_words, "lookup": lambda: compare("lookup", lookups, public, MUST),
           "search": lambda: compare("search", search_questions(public, chance), public, MUST_SEARCH),
           "entry": lambda: compare("entry", [{"id": e["id"]} for e in public], public, {}), "own": lambda: compare_own(public, random.Random(594)), "own-solidcraft": lambda: own_in_solidcraft(public),
           "solidcraft": lambda: compare_in_solidcraft(public)}
    failures = sum(run[p]() for p in parts)
    print("FAILED" if failures else "ok")
    sys.exit(1 if failures else 0)
