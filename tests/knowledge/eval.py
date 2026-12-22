"""Evaluation set for the knowledge catalog search (#285).

    python3 tests/knowledge/eval.py [--search suche|themen|<module:function>] [--fragen FILE] [--k 5] [--misses] [--json]

Each line of tests/knowledge/fragen.jsonl is a question an agent might ask while designing, in German or English, with the
catalog entries that answer it (`erwartet`, any one of them counts) or none (`art` "keine" or an empty `erwartet`: the
catalog has no answer and the search should return nothing, so the agent reports a gap instead of quoting something
unrelated).

Metrics:
- hit@k: share of answerable questions with an expected entry among the first k results
- MRR: mean reciprocal rank of the first expected entry (0 when not in the results)
- empty_ok: share of "keine" questions that get no result at all

A search function takes (question, entries, limit) and returns a ranked list of dicts with an "id".
"""

import argparse
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mechvane import katalog  # noqa: E402

QUESTIONS = Path(__file__).with_name("fragen.jsonl")


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            q = json.loads(line)
            for key in ("id", "frage", "sprache", "art", "erwartet"):
                if key not in q:
                    raise ValueError(f"{path.name}:{n}: missing {key!r}")
            out.append(q)
    return out


def themen_search(question: str, entries: list[dict], limit: int) -> list[dict]:
    """The word matcher that knowledge_gap uses today (baseline)."""
    from mechvane import themen
    return themen.katalog_treffer(question, entries, limit=limit)


def resolve(spec: str):
    if spec == "themen":
        return themen_search
    if spec == "suche":
        from mechvane import katalog_suche
        return katalog_suche.suche
    mod, _, fn = spec.partition(":")
    return getattr(importlib.import_module(mod), fn)


def _no_answer(q: dict) -> bool:
    """A question without an answer in the catalog: art "keine", or an empty `erwartet` (the independent sets of #378
    keep their art and mark no-answer questions only by an empty list)."""
    return q["art"] == "keine" or not q["erwartet"]


def evaluate(search, questions: list[dict], entries: list[dict], k: int = 5) -> dict:
    ids = {e["id"] for e in entries}
    rows = []
    for q in questions:
        unknown = [x for x in q["erwartet"] if x not in ids]
        if unknown:
            raise ValueError(f"{q['id']}: expected entries not in the catalog: {unknown}")
        got = [r["id"] for r in search(q["frage"], entries, k)][:k]
        rank = next((i + 1 for i, x in enumerate(got) if x in q["erwartet"]), None)
        rows.append({"id": q["id"], "sprache": q["sprache"], "art": q["art"], "frage": q["frage"],
                     "erwartet": q["erwartet"], "got": got, "rank": rank})

    def summary(sel):
        ans = [r for r in sel if not _no_answer(r)]
        none = [r for r in sel if _no_answer(r)]
        return {
            "n": len(ans),
            "hit": round(sum(r["rank"] is not None for r in ans) / len(ans), 3) if ans else None,
            "mrr": round(sum(1 / r["rank"] for r in ans if r["rank"]) / len(ans), 3) if ans else None,
            "n_keine": len(none),
            "empty_ok": round(sum(not r["got"] for r in none) / len(none), 3) if none else None,
        }

    return {"k": k, "all": summary(rows), "de": summary([r for r in rows if r["sprache"] == "de"]),
            "en": summary([r for r in rows if r["sprache"] == "en"]), "rows": rows}


# Regression limits of the catalog search (hit@5), the one place for check.py and for the gate of the agent branches (#382):
# (label, question file, first question number, {language or "all": minimum}).
# - evaluation and holdout sets: #324; h45-h68 were written after the glossary was frozen (small sample).
# - independent sets (#378): written by Neon and Sonnet without seeing the search code, frozen 2026-12-20. They are the
#   yardstick, never tune on them. Measured 2026-12-21: 0.90 (Neon), 0.85 (Sonnet).
LIMITS = [
    ("evaluation", "fragen.jsonl", 0, {"de": 0.90, "en": 0.85}),
    ("holdout", "fragen_holdout.jsonl", 0, {"de": 0.875, "en": 0.85}),
    ("fresh holdout h45-h68", "fragen_holdout.jsonl", 45, {"de": 0.90, "en": 0.85}),
    ("independent neon", "fragen_unabhaengig_neon.jsonl", 0, {"all": 0.80}),
    ("independent sonnet", "fragen_unabhaengig_sonnet.jsonl", 0, {"all": 0.80}),
]


def regression(search, entries: list[dict]) -> list[dict]:
    """One row per set of LIMITS: label, hits per limited part, `low` (what is below its limit, empty when fine), empty_ok."""
    rows = []
    for label, name, first, limits in LIMITS:
        questions = [q for q in load_questions(QUESTIONS.with_name(name)) if int(q["id"][1:]) >= first]
        res = evaluate(search, questions, entries, 5)
        hits = {part: res[part]["hit"] for part in limits}
        low = [f"{part} {hits[part]} < {m}" for part, m in limits.items() if (hits[part] or 0.0) < m]
        rows.append({"label": label, "hits": hits, "low": low, "empty_ok": res["all"]["empty_ok"]})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", default="themen", help="themen (baseline) or module:function")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--misses", action="store_true", help="list questions that missed")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fragen", type=Path, default=QUESTIONS, help="question file (default fragen.jsonl)")
    a = ap.parse_args(argv)
    res = evaluate(resolve(a.search), load_questions(a.fragen), katalog.load(validate_entries=False), a.k)
    if a.json:
        print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False))
        return 0
    for part in ("all", "de", "en"):
        s = res[part]
        print(f"{part:3}  hit@{a.k} {s['hit']}  MRR {s['mrr']}  (n={s['n']})  empty_ok {s['empty_ok']} (n={s['n_keine']})")
    if a.misses:
        for r in res["rows"]:
            bad = (_no_answer(r) and r["got"]) or (not _no_answer(r) and r["rank"] is None)
            if bad:
                print(f"miss {r['id']} {r['sprache']} {r['frage'][:70]!r} -> {r['got'][:3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
