#!/usr/bin/env python3
"""Offline tests for the queue-night logic of tools/status_collect.py (#305), no network.

Usage: python3 tests/tools/status_collect_test.py
"""
import datetime as dt
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import status_collect as sc  # noqa: E402


def main():
    utc = dt.timezone.utc
    t = lambda x: {"next": x, "last": "Sun 2026-12-06 23:30:00 UTC", "active": False}
    assert sc._first_night(None) is None
    assert sc._first_night(t("Mon 2026-12-07 23:30:00 UTC")) == dt.datetime(2026, 12, 7, 23, 30, tzinfo=utc)
    # service running: no next elapse -> last trigger + 1 day
    assert sc._first_night({**t(""), "active": True}) == dt.datetime(2026, 12, 7, 23, 30, tzinfo=utc)
    assert sc._first_night(t("")) is None  # idle and no next: nothing to plan

    now = dt.datetime(2026, 12, 7, 0, 5, tzinfo=utc)
    with tempfile.TemporaryDirectory() as d:
        for name, age_h, size in [("gemini-173-20261206.log", 0.5, 5), ("gemini-206-20261206.log", 0.3, 5),
                                  ("gemini-287-20261206.log", 0.1, 5), ("gemini-288-20261206.log", 0.0, 0),
                                  ("gemini-171-20261121.log", 400, 5), ("rescue-129.log", 0.1, 5)]:
            f = Path(d, name)
            f.write_text("x" * size)
            ts = (now - dt.timedelta(hours=age_h)).timestamp()
            os.utime(f, (ts, ts))
        runs = sc.queue_runs(d, now)
        assert [r["nr"] for r in runs] == [173, 206, 287], runs  # old, empty and foreign logs left out
    ver, items = sc.v01_items()
    assert ver.startswith("v") and all({"done", "title"} <= set(i) for i in items), (ver, items)
    repo, sc.REPO = sc.REPO, None
    with tempfile.TemporaryDirectory() as d:  # topmost list = current milestone; no list between two milestones
        sc.REPO = Path(d)
        road = Path(d, "ROADMAP.md")
        road.write_text("Bis v0.3 fehlt noch:\n- [x] **A** (#1)\n- [ ] **B** (#2)\n\nBis v0.2 fehlt noch:\n- [x] **C**\n")
        assert sc.v01_items() == ("v0.3", [{"done": True, "title": "A"}, {"done": False, "title": "B"}])
        road.write_text("# Roadmap\n")
        assert sc.v01_items()[1] == []
    sc.REPO = repo

    with tempfile.TemporaryDirectory() as d:
        log = Path(d, "CHANGELOG.md")
        log.write_text("# Changelog\n\n## [Unreleased]\n")
        assert sc.last_release(Path(d)) is None
        log.write_text("## [Unreleased]\n\n## [0.3.1] - 2026-12-23\n\n## [0.3.0] - 2026-12-22\n")
        assert sc.last_release(Path(d)) == {"version": "0.3.1", "at": "2026-12-23T21:00:00+00:00"}  # no git: that evening
        env = {**os.environ, "GIT_COMMITTER_DATE": "2026-12-23T11:32:00+00:00"}
        git = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], env=env, check=True,
                                        capture_output=True)
        git("init", "-q"); git("add", "-A"); git("commit", "-qm", "release")
        log.write_text(log.read_text() + "\nlater edit\n")
        env["GIT_COMMITTER_DATE"] = "2026-12-24T08:00:00+00:00"
        git("commit", "-qam", "edit")
        r = sc.last_release(Path(d))
        assert r["version"] == "0.3.1" and dt.datetime.fromisoformat(r["at"].replace("Z", "+00:00")) == \
            dt.datetime(2026, 12, 23, 11, 32, tzinfo=utc), r
    print("status_collect_test: ok")


if __name__ == "__main__":
    main()
