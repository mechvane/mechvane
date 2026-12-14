#!/usr/bin/env python3
"""Offline tests for the queue-night logic of tools/status_collect.py (#305), no network.

Usage: python3 tests/tools/status_collect_test.py
"""
import datetime as dt
import os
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
    assert ver != "v0.1" and items and {"done", "title"} <= set(items[0]), (ver, items)  # topmost list = current milestone
    print("status_collect_test: ok")


if __name__ == "__main__":
    main()
