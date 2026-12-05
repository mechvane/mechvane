"""Shorten a test run's output for the branch review without hiding what the reviewer needs.

    python3 tools/check_summary.py --rc <exit code> [--issue NR] [--tail N] < full_output

The queue used to pass only the last 15 lines of tests/mechvane/check.py to the reviewer, so every claim
about a failing or a new test looked "unsupported" (Neon reviews of #230, #246, #259 on 2026-12-04).
The summary keeps: the exit code, the number of ok and FAIL lines, every FAIL line, the lines naming the
issue (`#NR`), and the tail. Passing lines that match none of these are only counted.
"""
import argparse
import re
import sys

MAX_FAIL = 40
MAX_ISSUE = 40


# tests/mechvane/check.py prints "ok   <label>" / "FAIL <label>: <detail>"; tests/reference/check.py puts the part
# name first ("bracket      FAIL ...") and reports a failed build as "<part>: BUILD FAILED".
STATUS = re.compile(r"^(?:\S+\s+)?(ok|FAIL)\b|BUILD FAILED")
MAX_CONT = 10  # continuation lines kept per FAIL (a multi-line detail such as stderr)


def summarize(text: str, rc: int, issue: str = "", tail: int = 8) -> str:
    lines = text.splitlines()
    oks, fails = [], []
    cur = None  # the FAIL entry the following non-status lines belong to
    for l in lines:
        m = STATUS.search(l)
        if m and m.group(1) == "ok":
            oks.append(l); cur = None
        elif m:
            cur = [l]; fails.append(cur)
        elif cur is not None and re.match(r"^\d+ failure\(s\)", l) is None and len(cur) <= MAX_CONT:
            cur.append("    " + l)
    fails = ["\n".join([x[0][:400]] + [c[:300] for c in x[1:]]) for x in fails]
    naming = f"the lines naming #{issue}, " if issue else ""
    out = [f"exit code {rc}; {len(oks)} ok, {len(fails)} FAIL "
           f"(excerpt: every FAIL line, {naming}the last {tail} lines; other ok lines only counted)"]
    if fails:
        out.append("-- FAIL lines --")
        out += fails[:MAX_FAIL]
        if len(fails) > MAX_FAIL:
            out.append(f"... {len(fails) - MAX_FAIL} more FAIL lines")
    if issue:
        pat = re.compile(rf"#{re.escape(issue)}\b")
        failing = {x.split("\n", 1)[0] for x in fails}
        hits = [l for l in lines if pat.search(l) and l[:400] not in failing]
        out.append(f"-- lines naming #{issue}: {len(hits)} --")
        out += [l[:300] for l in hits[:MAX_ISSUE]]
        if len(hits) > MAX_ISSUE:
            out.append(f"... {len(hits) - MAX_ISSUE} more")
    out.append(f"-- last {tail} lines --")
    out += [l[:300] for l in (lines[-tail:] if tail > 0 else [])]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rc", type=int, required=True)
    ap.add_argument("--issue", default="")
    ap.add_argument("--tail", type=int, default=8)
    a = ap.parse_args()
    print(summarize(sys.stdin.read(), a.rc, a.issue, a.tail))


if __name__ == "__main__":
    main()
