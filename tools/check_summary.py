"""Shorten a test run's output for the branch review without hiding what the reviewer needs.

    python3 tools/check_summary.py --rc <exit code> [--issue NR] [--tail N] [--baseline FILE] < full_output

The queue used to pass only the last 15 lines of tests/mechvane/check.py to the reviewer, so every claim
about a failing or a new test looked "unsupported" (Neon reviews of #230, #246, #259 on 2026-12-04).
The summary keeps: the exit code, the number of ok and FAIL lines, every FAIL line, the lines naming the
issue (`#NR`), new ok lines compared to a `main` baseline (when given, up to MAX_NEW), and the tail.
Passing lines that match none of these are only counted.
"""
import argparse
import collections
import re
import sys

MAX_FAIL = 40
MAX_ISSUE = 40
MAX_NEW = 40


# tests/mechvane/check.py prints "ok   <label>" / "FAIL <label>: <detail>"; tests/reference/check.py puts the part
# name first ("bracket      FAIL ...") and reports a failed build as "<part>: BUILD FAILED".
STATUS = re.compile(r"^(?:\S+\s+)?(ok|FAIL)\b|BUILD FAILED")
MAX_CONT = 10  # continuation lines kept per FAIL (a multi-line detail such as stderr)


def ok_lines(text: str) -> list[str]:
    """All passing status lines from a check.py or tests/reference/check.py run."""
    return [l for l in text.splitlines() if (m := STATUS.search(l)) and m.group(1) == "ok"]


def new_ok_lines(oks: list[str], base_oks: list[str]) -> list[str]:
    """Passing lines that appear more often in `oks` than in `base_oks`, keeping order."""
    rem = collections.Counter(base_oks)
    out = []
    for l in oks:
        if rem[l] > 0:
            rem[l] -= 1
        else:
            out.append(l)
    return out


def summarize(text: str, rc: int, issue: str = "", tail: int = 8, baseline: str | None = None) -> str:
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
    parts = ["every FAIL line"]
    if issue:
        parts.append(f"the lines naming #{issue}")
    if baseline is not None:
        parts.append("new ok lines vs main")
    parts.append(f"the last {tail} lines")
    out = [f"exit code {rc}; {len(oks)} ok, {len(fails)} FAIL "
           f"(excerpt: {', '.join(parts)}; other ok lines only counted)"]
    if fails:
        out.append("-- FAIL lines --")
        out += fails[:MAX_FAIL]
        if len(fails) > MAX_FAIL:
            out.append(f"... {len(fails) - MAX_FAIL} more FAIL lines")
    issue_hits = set()
    if issue:
        pat = re.compile(rf"#{re.escape(issue)}\b")
        failing = {x.split("\n", 1)[0] for x in fails}
        hits = [l for l in lines if pat.search(l) and l[:400] not in failing]
        issue_hits = set(hits[:MAX_ISSUE])
        out.append(f"-- lines naming #{issue}: {len(hits)} --")
        out += [l[:300] for l in hits[:MAX_ISSUE]]
        if len(hits) > MAX_ISSUE:
            out.append(f"... {len(hits) - MAX_ISSUE} more")
    if baseline is not None:
        new_oks = new_ok_lines(oks, ok_lines(baseline))
        extra = [l for l in new_oks if l not in issue_hits]
        already = len(new_oks) - len(extra)
        note = f" ({already} also under #{issue})" if already else ""
        out.append(f"-- new ok lines vs main: {len(new_oks)}{note} --")
        out += [l[:300] for l in extra[:MAX_NEW]]
        if len(extra) > MAX_NEW:
            out.append(f"... {len(extra) - MAX_NEW} more")
    out.append(f"-- last {tail} lines --")
    out += [l[:300] for l in (lines[-tail:] if tail > 0 else [])]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rc", type=int, required=True)
    ap.add_argument("--issue", default="")
    ap.add_argument("--tail", type=int, default=8)
    ap.add_argument("--baseline", default="", help="file with main's check output; new ok lines vs it are shown")
    a = ap.parse_args()
    baseline = None
    if a.baseline:
        with open(a.baseline, encoding="utf-8", errors="replace") as f:
            baseline = f.read()
    print(summarize(sys.stdin.read(), a.rc, a.issue, a.tail, baseline=baseline))


if __name__ == "__main__":
    main()
