"""HELD-WATCH-A, the per-tick record: idempotent, aware, local, and read by nobody who trades.

Written so that the later group that lets the engine act on a tick can be replayed at THIS cadence
before it sells anything. A record that duplicates on a restart, drifts an hour on a naive stamp,
or fills with zeros where the venue said nothing would poison exactly that replay.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.storage.held_watch import HeldWatchRecorder, tick_row

TS = dt.datetime(2026, 10, 13, 14, 0, 5, tzinfo=dt.UTC)
OCC = "TSLA261016C00360000"


def _kw(ts=TS, **over):
    base = dict(
        ts=ts, mode="publish", symbols=[OCC],
        contracts={OCC: {"bid": 1.0, "ask": 1.1, "bid_size": 3.0, "ask_size": 4.0,
                         "quote_time": ts - dt.timedelta(seconds=3), "mark": 1.05}},
        spot={"price": 351.25, "bid": 351.2, "ask": 351.3, "quote_time": ts},
        option_requests=1, stock_requests=1, window_used=31, window_cap=48, k_last=21,
        share=12, watch_in_window=4, skipped=None, latency_ms=187.5, interval_s=5.0)
    base.update(over)
    return base


def test_a_restart_wrote_the_same_tick_twice(tmp_path: Path):
    """Idempotent on the natural key, remembered across a restart by reading the file back."""
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw()) is True
    assert rec.record_tick(**_kw()) is False                    # a retry
    again = HeldWatchRecorder(tmp_path)                         # the process after a restart
    assert again.record_tick(**_kw()) is False
    assert again.record_tick(**_kw(ts=TS + dt.timedelta(seconds=5))) is True
    lines = (tmp_path / "held_watch" / "2026-10-13.jsonl").read_text().splitlines()
    assert len(lines) == 2


def test_the_file_was_dated_by_the_utc_day_not_the_market_s(tmp_path: Path):
    """21:34 ET is tomorrow in UTC. The file is named for the EASTERN market date."""
    late = dt.datetime(2026, 10, 14, 1, 34, tzinfo=dt.UTC)       # 21:34 ET on the 13th
    assert late.astimezone(ET).date() == dt.date(2026, 10, 13)
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw(ts=late)) is True
    assert (tmp_path / "held_watch" / "2026-10-13.jsonl").exists()
    assert not (tmp_path / "held_watch" / "2026-10-14.jsonl").exists()


def test_a_naive_stamp_was_written_as_utc(tmp_path: Path):
    """A naive datetime is an error, not a default-to-UTC: refused, counted, never written."""
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw(ts=dt.datetime(2026, 10, 13, 14, 0, 5))) is False
    assert rec.write_failures == 1 and "timezone-aware" in (rec.last_error or "")
    assert not (tmp_path / "held_watch").exists()
    with pytest.raises(ValueError):
        tick_row(**_kw(ts=dt.datetime(2026, 10, 13, 14, 0, 5)))
    # a naive venue stamp inside the row is the same error, and is not written either
    assert rec.record_tick(**_kw(contracts={OCC: {
        "bid": 1.0, "ask": 1.1, "quote_time": dt.datetime(2026, 10, 13, 14, 0, 2)}})) is False


def test_an_absent_field_was_written_as_zero(tmp_path: Path):
    """Unknown is not zero: a size the venue did not publish, a NaN bid and a symbol that was
    asked and never answered are ``null``, and a real zero bid stays a zero."""
    row = tick_row(**_kw(
        symbols=[OCC, "ASKED_NO_ANSWER", "ZERO_BID"],
        contracts={OCC: {"bid": math.nan, "ask": 1.1, "bid_size": None, "ask_size": 4.0,
                         "quote_time": None, "mark": None},
                   "ZERO_BID": {"bid": 0.0, "ask": 0.5, "mark": None}},
        spot=None, latency_ms=None, window_used=None, k_last=None, share=None))
    by = {c["occ"]: c for c in row["contracts"]}
    assert by[OCC]["bid"] is None and by[OCC]["bid_size"] is None
    assert by[OCC]["quote_time"] is None and by[OCC]["mark"] is None
    assert by["ASKED_NO_ANSWER"] == {"occ": "ASKED_NO_ANSWER", "bid": None, "ask": None,
                                     "bid_size": None, "ask_size": None, "quote_time": None,
                                     "stamp": None, "quote_age_s": None, "mark": None,
                                     "mark_gap": None}
    assert by["ZERO_BID"]["bid"] == 0.0 and by["ZERO_BID"]["mark"] is None
    assert row["spot"] is None and row["latency_ms"] is None
    assert row["window"] == {"used": None, "cap": 48, "k_last": None, "share": None,
                             "watch_in_window": 4}
    json.dumps(row, allow_nan=False)                               # no NaN reaches the file


def test_the_row_carried_what_a_cadence_audit_needs(tmp_path: Path):
    rec = HeldWatchRecorder(tmp_path)
    rec.record_tick(**_kw())
    (row,) = rec.ticks(dt.date(2026, 10, 13))
    assert row["requests"] == {"option": 1, "stock": 1}
    assert row["window"] == {"used": 31, "cap": 48, "k_last": 21, "share": 12,
                             "watch_in_window": 4}
    assert row["interval_s"] == 5.0 and row["latency_ms"] == 187.5
    assert row["ts"].startswith("2026-10-13T10:00:05") and row["ts"].endswith("-04:00")
    assert row["contracts"][0]["quote_time"].startswith("2026-10-13T10:00:02")
    assert row["spot"]["price"] == 351.25


def test_a_killed_process_left_a_torn_line_that_stopped_the_next_one(tmp_path: Path):
    path = tmp_path / "held_watch" / "2026-10-13.jsonl"
    path.parent.mkdir(parents=True)
    good = json.dumps(tick_row(**_kw()), separators=(",", ":"))
    path.write_text(good + "\n" + '{"kind":"tick","ts_ms":17')     # torn, no newline
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw(ts=TS + dt.timedelta(seconds=5))) is True
    assert rec.record_tick(**_kw()) is False                       # the good one is remembered
    ticks = rec.ticks(dt.date(2026, 10, 13))
    assert len(ticks) == 2 and rec.torn_lines == 1
    assert path.read_text().count("\n") == 3                       # the torn line was isolated


def test_a_full_disk_raised_into_the_loop(tmp_path: Path):
    """Never raises: a path that cannot be written is counted, not raised."""
    blocker = tmp_path / "held_watch"
    blocker.write_text("not a directory")
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw()) is False
    assert rec.write_failures >= 1 and rec.last_error


def test_nothing_in_the_trading_path_reads_the_held_watch_record():
    """The record is a record. The engine, the risk rules, the proposer, the broker and every
    compute module must not import it or name its file; only the loop (``app``) writes it."""
    import tbot

    root = Path(tbot.__file__).parent
    allowed = {root / "app.py", root / "storage" / "held_watch.py"}
    offenders = []
    for path in sorted(root.rglob("*.py")):
        if path in allowed:
            continue
        text = path.read_text()
        if re.search(r"storage\.held_watch|storage import held_watch|HeldWatchRecorder", text):
            offenders.append(str(path.relative_to(root)))
    assert not offenders, f"read or wrote the watch's record outside the loop: {offenders}"


def test_a_gap_was_recorded_without_its_reason(tmp_path: Path):
    """The row says WHY a contract has no mark and how old its own stamp was: the later group that
    replays at this cadence must be able to tell a one-sided blink from a quote that was simply
    too old, and the skipped stock print is as visible as the skipped option request."""
    rec = HeldWatchRecorder(tmp_path)
    assert rec.record_tick(**_kw(
        contracts={OCC: {"bid": 1.0, "ask": 1.1, "quote_time": TS - dt.timedelta(hours=3),
                         "stamp": "stamped", "quote_age_s": 10800.0, "mark": None,
                         "mark_gap": "the quote's own stamp is 10800s old"}},
        stock_skipped="the option request returned nothing, so the stock print is not asked"))
    (row,) = rec.ticks(dt.date(2026, 10, 13))
    c = row["contracts"][0]
    assert c["mark"] is None and c["quote_age_s"] == 10800.0 and c["stamp"] == "stamped"
    assert "10800s old" in c["mark_gap"]
    assert "stock print is not asked" in row["stock_skipped"]
