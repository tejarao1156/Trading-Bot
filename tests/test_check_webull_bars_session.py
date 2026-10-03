"""``scripts/check_webull_bars_session.py``: the WB-D live-session gate (G1 to G10).

The script judges one finished session from the bot's log, the recorded bar
files, the ledger and the option-book parquet, and prints PASS / FAIL /
NOT MEASURED per item. It reads; it asks nobody and writes nothing it was not
told to. Every test here is named after the mistake it guards, and each was
shown to fail with that mistake put back (the mutation list is in the commit
message).

The fixtures are synthetic: log lines built by ``_log``, a ledger built by
``_ledger``, a parquet book built by ``_book`` and bars recorded by the real
``WebullBarBook`` against a fake reader. No network, no real data directory.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.data.bars import Bar, BarSeries
from tbot.data.webull_bars import WebullBarBook
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook
from tbot.storage.option_book import DIR_NAME, SCHEMA

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "scripts" / "check_webull_bars_session.py"
_MEASURE = ROOT / "scripts" / "measure_webull_bars.py"
DAY = dt.date(2026, 9, 28)                       # a Monday, a normal 390-minute session
OPEN = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET)
CLOSE = dt.datetime(2026, 9, 28, 16, 0, tzinfo=ET)
AFTER = dt.datetime(2026, 9, 28, 17, 0, tzinfo=ET)
CYCLE_S = 11


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module                  # dataclass annotations resolve through it
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def gate():
    return _load("check_webull_bars_session_under_test", _SCRIPT)


@pytest.fixture(scope="module")
def mwb():
    return _load("measure_webull_bars_for_the_gate_tests", _MEASURE)


# ------------------------------------------------------------ recorded bars
def _bar(idx: int) -> Bar:
    return Bar(ts=OPEN + dt.timedelta(minutes=idx), open=100.0 + idx * 0.01,
               high=100.5, low=99.5, close=100.25 + idx * 0.01, volume=1000.0 + idx)


@dataclass
class _Fetch:
    series: BarSeries | None
    delay_minutes: float | None
    endpoint: str
    requested_at: dt.datetime
    count: int


class _Reader:
    def __init__(self, minutes=390, missing=(), endpoint="api.webull.com", delay=0.0):
        self.bars = [_bar(i) for i in range(minutes) if i not in set(missing)]
        self.endpoint, self.delay, self.transform = endpoint, delay, None

    def bar_breaker_reason(self):
        return None

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        got = [b for b in self.bars if b.ts + dt.timedelta(minutes=1) <= now][-count:]
        if self.transform:
            got = [self.transform(now, b) for b in got]
        return _Fetch(BarSeries(symbol, "1m", got), self.delay, self.endpoint,
                      now + dt.timedelta(seconds=0.2), count)


def _record(root: Path, cycles: int, reader=None, *, close_out: bool = False) -> Path:
    book = WebullBarBook(reader or _Reader(), recorder=BarBook(root))
    for k in range(cycles):
        book.refresh(OPEN + dt.timedelta(seconds=CYCLE_S + 60 * k))
    if close_out:
        book.refresh(OPEN + dt.timedelta(minutes=392))
    return root


@pytest.fixture(scope="module")
def good_bars(tmp_path_factory):
    """One whole clean session, recorded once (about 7 s) and copied per test."""
    return _record(tmp_path_factory.mktemp("good-bars"), 390, close_out=True)


HOLE_AT = 20                                       # the 09:50 minute


@pytest.fixture(scope="module")
def holey_bars(tmp_path_factory):
    """A whole session in which the feed never delivered one minute (09:50).

    390 cycles, every one answered, so the tape is complete except for the one
    hole: 389 of 390 minutes (99.74%), inside the 99% bar. What fails it, if
    anything, is the book's own withheld 5-minute bucket, not the share.
    """
    return _record(tmp_path_factory.mktemp("holey-bars"), 390,
                   _Reader(missing=(HOLE_AT,)), close_out=True)


# --------------------------------------------------------------- synthetic log
def _stamp(t: dt.datetime) -> str:
    return f"{t:%Y-%m-%d %H:%M:%S} ET"


def _cycle_t(k: int, sec: float = 0) -> dt.datetime:
    return OPEN + dt.timedelta(minutes=k, seconds=CYCLE_S + sec)


def _log(path: Path, *, cycles=range(390), mode="on", skip_stage=(), unanswered=(),
         old_source=(), yahoo=(), agree=None, chain_n=29, level=3, extra=(),
         yesterday_noise=True) -> Path:
    """One session's log lines in the bot's real format.

    ``extra`` is ``(minute, second, level, message)``. Yesterday's lines hold an
    old-source request and a 429 at session hours: they must not count today.
    """
    out: list[str] = []
    if yesterday_noise:
        y = (OPEN - dt.timedelta(days=1)).replace(hour=10)
        out += [f'{_stamp(y)} INFO    HTTP Request: GET '
                f'https://stockanalysis.com/api/charts/s/tsla/5D/c "HTTP/1.1 200 OK"',
                f'{_stamp(y)} WARNING webull quotes: rate limited (HTTP 429) against '
                f'api.webull.com; not asking again for 900s.']
    out.append("09:28:02 ET INFO    an older-format line with no date at all")
    for k in cycles:
        t = _cycle_t(k)
        out.append(f'{_stamp(t)} INFO    HTTP Request: GET '
                   f'https://stockanalysis.com/api/quotes/s/TSLA "HTTP/1.1 200 OK"')
        if k in old_source:
            out.append(f'{_stamp(t)} INFO    HTTP Request: GET '
                       f'https://stockanalysis.com/api/charts/s/tsla/5D/c "HTTP/1.1 200 OK"')
        if k in yahoo:
            out.append(f'{_stamp(t)} INFO    HTTP Request: GET https://query1.finance.yahoo'
                       f'.com/v8/finance/chart/TSLA?interval=5m "HTTP/1.1 200 OK"')
        if k not in skip_stage:
            ok = k not in unanswered
            body = (f"webull_bars: mode={mode} asked=1 count=3 answered={int(ok)} "
                    f"problem={'-' if ok else 'rate limited (HTTP 429)'} new=1 final=1 "
                    f"delay=0.0 endpoint=api.webull.com newest_1m=09:30 age_1m_s=69 "
                    f"n_5m=336 newest_5m=09:25 withheld_5m=0 ms=112")
            out.append(f"{_stamp(_cycle_t(k, 1))} {'INFO   ' if ok else 'WARNING'} {body}")
        if k >= 16:
            delta = agree(k) if agree else (3.0 if k % 2 else -4.0)
            shown = "unknown" if delta is None else f"{delta:.1f}"
            printed = "unknown" if delta is None else "100.25"
            out.append(f"{_stamp(_cycle_t(k, 2))} INFO    webull_bars_agree: bar_close="
                       f"100.25 bar_ts=09:45 chain_print={printed} delta_bp={shown} "
                       f"bar_age_s=69")
        out.append(f"{_stamp(_cycle_t(k, 5))} INFO    webull_chain: hot 424/424 warm "
                   f"120/120 tradeable 423/424, {chain_n} requests in 4.60s, age 4s "
                   f"(measured_stamps: measured 4s, declared 0s), stock 0s, spot 356.43")
        out.append(f"{_stamp(_cycle_t(k, 8))} INFO    {_cycle_t(k):%H:%M:%S} L{level}  "
                   f"news 516/326  chain 1107  cand 0  errors 1")
    for minute, sec, lvl, msg in extra:
        out.append(f"{_stamp(_cycle_t(minute, sec))} {lvl:<7} {msg}")
    path.write_text("\n".join(out) + "\n")
    return path


# ------------------------------------------------------------------- ledger
DRIVE_OK = ("opening drive +0.40% from the open: +0.40% from the 100.00 open clears "
            "+/-0.30% on a webull 1m bar 1.3 minutes old")
DRIVE_OLD = ("opening drive +0.69% from the open: +0.69% from the 356.81 open clears "
             "+/-0.30% on a bar 5.2 minutes old")
DRIVE_REFUSED = ("opening drive: the newest webull 1m bar is 5.0 minutes old, past "
                 "the 3-minute limit")


def _utc(k: int) -> str:
    return _cycle_t(k).astimezone(dt.UTC).isoformat()


def _ledger(path: Path, *, drive=None, health=None) -> Path:
    """``drive`` is ``[(minute, text)]``; ``health`` is ``[(minute, status)]``."""
    drive = [(16 + i, DRIVE_OK) for i in range(40)] if drive is None else drive
    health = [(-60, "healthy")] if health is None else health
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE decision (as_of TEXT, rationale TEXT)")
    con.execute("CREATE TABLE rejection (as_of TEXT, detail TEXT)")
    con.execute("CREATE TABLE source_health_event (source TEXT, at TEXT, status TEXT, "
                "previous TEXT)")
    for i, (minute, text) in enumerate(drive):
        table = "decision" if i % 2 else "rejection"
        con.execute(f"INSERT INTO {table} VALUES (?, ?)", (_utc(minute), text))
    for minute, status in health:
        con.execute("INSERT INTO source_health_event VALUES ('webull_bars', ?, ?, NULL)",
                    (_utc(minute), status))
    con.commit()
    con.close()
    return path


# ------------------------------------------------------------ option-book parquet
def _book(root: Path, n: int = 390) -> Path:
    rows = []
    for k in range(n):
        t = _cycle_t(k).astimezone(dt.UTC)
        r = dict.fromkeys(SCHEMA.names)
        r.update(snapshot_key=f"webull_chain@{t.isoformat()}", occ_symbol="TSLA261016C00380000",
                 snapshot_ts=t, ingest_ts=t, recorded_at=t, market_date=DAY,
                 source="webull_chain", underlying_last=100.25)
        rows.append(r)
    directory = root / DIR_NAME / f"date={DAY.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), directory / "book-0001-t.parquet")
    return root


# --------------------------------------------------------------------- the day
@dataclasses.dataclass
class Day:
    root: Path
    data_dir: Path
    log: Path
    ledger: Path
    parquet: Path

    def result(self, gate, *, now=AFTER, **kw):
        return gate.evaluate(DAY, data_dir=self.data_dir, log_path=self.log,
                             ledger_path=self.ledger, parquet_dir=self.parquet,
                             now=now, **kw)

    def items(self, gate, **kw):
        return {i["id"]: i for i in self.result(gate, **kw)["items"]}


@pytest.fixture
def day(tmp_path, good_bars):
    data = tmp_path / "data"
    shutil.copytree(good_bars / "bars", data / "bars")
    return Day(tmp_path, data, _log(tmp_path / "tbot.err.log"),
               _ledger(tmp_path / "tbot.sqlite3"), _book(tmp_path / "parquet"))


def _short_bars(tmp_path: Path, cycles: int, reader=None) -> Path:
    """A partial recording in a data dir of its own, for the bar-derived failures."""
    data = tmp_path / "short"
    _record(data, cycles, reader)
    return data


# ============================================================ the control day
def test_a_clean_on_session_passed_every_item(gate, day):
    """The control: if a clean day does not pass, no failing test below means anything."""
    result = day.result(gate)
    got = {i["id"]: i["status"] for i in result["items"]}
    assert got == {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS", "G5": "PASS",
                   "G6": "PASS", "G7": "PASS", "G8": "REPORTED", "G9": "PASS",
                   "G10": "PASS"}, got
    assert result["mode"]["status"] == "PASS"
    assert result["overall"]["passes"] is True
    text = gate.render(result)
    assert "two consecutive" in text and "not a statistical result" in text


def test_the_exit_code_followed_the_verdict(gate, day, capsys):
    argv = ["2026-09-28", "--data-dir", str(day.data_dir), "--log", str(day.log),
            "--ledger", str(day.ledger), "--parquet-dir", str(day.parquet),
            "--now", AFTER.isoformat()]
    assert gate.main(argv) == 0
    assert "THIS SESSION PASSES" in capsys.readouterr().out
    _log(day.log, old_source=(100,))
    assert gate.main(argv) == 1
    assert "DOES NOT PASS" in capsys.readouterr().out


# ================================================================== G1
@pytest.mark.parametrize("kind", ["stockanalysis", "yahoo"])
def test_a_session_that_asked_stockanalysis_passed_the_gate(gate, day, kind):
    """One in-session request to the old intraday source is a FAIL, whatever else is clean."""
    _log(day.log, **{"old_source" if kind == "stockanalysis" else "yahoo": (120,)})
    items = day.items(gate)
    assert items["G1"]["status"] == "FAIL", items["G1"]
    assert items["G1"]["figures"]["old_source_requests"] == 1
    assert day.result(gate)["overall"]["passes"] is False
    assert "G1" in day.result(gate)["overall"]["blockers"]


def test_a_request_outside_the_session_or_to_another_endpoint_failed_the_old_source_check(
        gate, day):
    """Only the intraday chart host counts, and only inside the session."""
    _log(day.log, extra=[
        *[(m, 0, "INFO", 'HTTP Request: GET https://stockanalysis.com/api/charts/s/tsla/5D/c'
                         ' "HTTP/1.1 200 OK"') for m in (-90, 395)],
        (50, 0, "INFO", 'HTTP Request: GET https://stockanalysis.com/api/symbol/s/tsla/'
                        'history?range=10Y "HTTP/1.1 200 OK"')])
    assert day.items(gate)["G1"]["status"] == "PASS"


# ================================================================== G2
def test_a_stage_that_missed_cycles_passed_the_coverage_gate(gate, day):
    _log(day.log, skip_stage=range(100, 110))              # 10 of 390 cycles: 97.4%
    g2 = day.items(gate)["G2"]
    assert g2["status"] == "FAIL" and g2["figures"]["stage_lines"] == 380
    _log(day.log, skip_stage=(100, 101, 102))               # 3 of 390: 99.2%, inside the bar
    assert day.items(gate)["G2"]["status"] == "PASS"


def test_unanswered_cycles_were_counted_as_answered(gate, day):
    _log(day.log, unanswered=range(200, 215))
    g2 = day.items(gate)["G2"]
    assert g2["status"] == "FAIL"
    assert g2["figures"]["answered"] == 375 and g2["figures"]["stage_lines"] == 390


# ================================================================== G3
def test_a_slow_feed_passed_the_drive_bar_age_gate(gate, tmp_path, day):
    """The tape stops at 09:38, so the newest final bar grows older every cycle."""
    data = _short_bars(tmp_path, 40, _Reader(minutes=8))
    g3 = dataclasses.replace(day, data_dir=data).items(gate)["G3"]
    assert g3["status"] == "FAIL" and g3["figures"]["p90"] > 2.5


def test_a_drive_age_over_a_dozen_cycles_was_called_a_pass(gate, tmp_path, day):
    data = _short_bars(tmp_path, 12)
    g3 = dataclasses.replace(day, data_dir=data).items(gate)["G3"]
    assert g3["status"] == "INSUFFICIENT" and "p90" not in g3["figures"]


def test_a_clean_session_failed_the_drive_bar_age_gate(gate, day):
    g3 = day.items(gate)["G3"]
    assert g3["status"] == "PASS" and g3["figures"]["p90"] == pytest.approx(1.1833, abs=0.01)


# ================================================================== G4
def test_a_session_with_a_hole_passed_the_completeness_gate(gate, holey_bars, day):
    """One minute the feed never delivered, in a session otherwise whole.

    Its share is 389 of 390 (99.74%), inside the 99% bar, so the share cannot be
    what fails it: the book withheld the 5-minute bucket around the hole while
    the feed was answering, inside the drive window, and that is the FAIL. The
    hole is listed either way.
    """
    shutil.rmtree(day.data_dir / "bars")
    shutil.copytree(holey_bars / "bars", day.data_dir / "bars")
    g4 = day.items(gate)["G4"]
    assert g4["figures"]["holes"] == ["09:50"], g4
    assert g4["figures"]["share"] * 100 >= gate.MIN_SHARE_PCT        # not the share
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] > 0
    assert g4["status"] == "FAIL" and "withheld" in g4["detail"], g4


def test_a_withheld_bucket_inside_the_drive_window_passed_the_completeness_gate(
        gate, day):
    """A complete tape that still withheld a 5m bucket while the feed answered."""
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    hit = 0
    for r in rows:
        if r.get("kind") == "serve" and r["cycle_at"].startswith("2026-09-28T11:2"):
            r["intervals"]["5m"]["withheld"] = 1
            hit += 1
    assert hit
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n")
    g4 = day.items(gate)["G4"]
    assert g4["status"] == "FAIL", g4
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] == hit


def test_a_withheld_bucket_across_a_logged_outage_was_a_failure(gate, day):
    """The same withheld buckets are excused when the feed was unanswered at the time."""
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for r in rows:
        if r.get("kind") == "serve" and r["cycle_at"][:16] in (
                "2026-09-28T11:20", "2026-09-28T11:21"):
            r["request"]["answered"] = False
            r["intervals"]["5m"]["withheld"] = 1
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n")
    g4 = day.items(gate)["G4"]
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] == 0
    assert g4["figures"]["withheld_5m_cycles_excused_by_a_logged_outage"] == 2
    assert g4["status"] == "PASS"


def test_an_outage_hours_earlier_excused_a_withheld_bucket(gate, day):
    """An unanswered cycle excuses only the buckets within one bucket length of it."""
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for r in rows:
        if r.get("kind") != "serve":
            continue
        if r["cycle_at"][:16] == "2026-09-28T10:30":
            r["request"]["answered"] = False                 # the outage
        if r["cycle_at"][:16] == "2026-09-28T14:20":
            r["intervals"]["5m"]["withheld"] = 1             # hours later, feed answering
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n")
    g4 = day.items(gate)["G4"]
    assert g4["status"] == "FAIL", g4
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] == 1


def test_a_hole_the_book_never_flagged_passed_the_completeness_gate(gate, day):
    """Minutes missing from the tape while every serve line says nothing was withheld.

    The bar is 99% of minutes final (design section 10), so one hole in 390 is
    inside it and must be LISTED, not hidden; four holes (98.97%) are outside.
    """
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]

    def without(minutes):
        stamps = tuple(f"2026-09-28T{m}" for m in minutes)
        return [r for r in rows
                if not (r.get("kind") in ("version", "final")
                        and str(r.get("bar_ts", "")).startswith(stamps))]

    kept = without(["10:00:00"])
    assert len(kept) < len(rows)
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in kept) + "\n")
    g4 = day.items(gate)["G4"]
    assert g4["status"] == "PASS" and g4["figures"]["holes"] == ["10:00"], g4
    assert "10:00" in g4["detail"]                      # inside the bar, and still listed
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] == 0
    kept = without(["10:00:00", "10:01:00", "10:02:00", "10:03:00"])
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in kept) + "\n")
    g4 = day.items(gate)["G4"]
    assert g4["status"] == "FAIL", g4
    assert g4["figures"]["holes"] == ["10:00", "10:01", "10:02", "10:03"]
    assert g4["figures"]["withheld_5m_cycles_in_drive_window"] == 0


def _serve_row(at: dt.datetime, *, answered: bool = True, withheld: int = 1) -> dict:
    return {"cycle_at": at.isoformat(), "request": {"answered": answered},
            "intervals": {"5m": {"withheld": withheld}}}


def test_a_withheld_bucket_before_the_drive_window_or_at_the_close_was_counted(gate):
    """The drive window is [09:31:00, 16:00:00): its first second in, the closing bell out.

    09:31 is the drive's configured start (``opening_drive_first_entry_min``, 1.0
    from 3 Oct 2026); this used to read 09:46 and the test was rewritten with the
    script, not loosened.
    """
    session = gate.session_for(DAY)
    start = OPEN + dt.timedelta(minutes=1)
    rows = [_serve_row(start - dt.timedelta(seconds=1)), _serve_row(start),
            _serve_row(CLOSE - dt.timedelta(seconds=1)), _serve_row(CLOSE)]
    unexcused, excused = gate.withheld_in_window(rows, session)
    assert unexcused == ["09:31:00", "15:59:59"] and excused == []
    assert gate.drive_start(session) == start


def test_a_bucket_withheld_between_nine_thirty_one_and_nine_forty_five_went_unseen(gate):
    """The gate hard-coded ``DRIVE_START_MIN = 16`` (09:46) while the drive began at
    09:31, so a 5-minute bucket the book withheld while the feed answered, in the
    drive's first fifteen minutes, was in nobody's count: the gate could PASS a
    session whose first entries rode on a hole (Opus review of DRIVE-EARLY, C4)."""
    session = gate.session_for(DAY)
    rows = [_serve_row(OPEN + dt.timedelta(minutes=m)) for m in (0, 1, 15, 16)]
    unexcused, excused = gate.withheld_in_window(rows, session)
    assert unexcused == ["09:31:00", "09:45:00", "09:46:00"], unexcused
    assert excused == []


def test_the_gate_retyped_the_drive_start_instead_of_reading_the_config(gate, monkeypatch):
    """The start is ``opening_drive_first_entry_min``, imported. Change the key and
    the gate follows it, in both directions, so it cannot drift from the drive a
    second time: 16.0 is the rollback and gives 09:46 again, 5.0 gives 09:35."""
    from tbot.config import DEFAULTS
    key = "opening_drive_first_entry_min"
    session = gate.session_for(DAY)
    assert gate.drive_start(session) == OPEN + dt.timedelta(minutes=DEFAULTS[key])
    for minutes in (16.0, 5.0, 1.0):
        monkeypatch.setitem(DEFAULTS, key, minutes)
        assert gate.drive_start(session) == OPEN + dt.timedelta(minutes=minutes), minutes
    monkeypatch.setitem(DEFAULTS, key, 16.0)
    rows = [_serve_row(OPEN + dt.timedelta(minutes=m)) for m in (1, 15, 16)]
    unexcused, _ = gate.withheld_in_window(rows, session)
    assert unexcused == ["09:46:00"], unexcused


def test_an_outage_excused_a_bucket_before_it_or_beyond_one_bucket_length(gate):
    """Excused: from the unanswered cycle itself to exactly 300 s after it; no later, never before."""
    session = gate.session_for(DAY)
    t = OPEN + dt.timedelta(hours=2)
    outage = _serve_row(t, answered=False, withheld=1)         # its own bucket: excused
    rows = [_serve_row(t - dt.timedelta(seconds=1)), outage,
            _serve_row(t + dt.timedelta(seconds=300)), _serve_row(t + dt.timedelta(seconds=301))]
    unexcused, excused = gate.withheld_in_window(rows, session)
    assert excused == ["11:30:00", "11:35:00"], excused
    assert unexcused == ["11:29:59", "11:35:01"], unexcused


def test_a_request_at_the_bell_or_a_second_before_the_open_was_counted_in_the_session(
        gate, day):
    """In session is [09:30:00, 16:00:00): the open's first second counts, the close's does not."""
    session = gate.session_for(DAY)
    assert gate._in_session(session, OPEN)
    assert not gate._in_session(session, OPEN - dt.timedelta(seconds=1))
    assert gate._in_session(session, CLOSE - dt.timedelta(seconds=1))
    assert not gate._in_session(session, CLOSE)
    chart = ('HTTP Request: GET https://stockanalysis.com/api/charts/s/tsla/5D/c '
             '"HTTP/1.1 200 OK"')
    _log(day.log, extra=[(0, -CYCLE_S, "INFO", chart)])        # 09:30:00 exactly
    assert day.items(gate)["G1"]["status"] == "FAIL"
    _log(day.log, extra=[(0, -CYCLE_S - 1, "INFO", chart)])    # 09:29:59
    assert day.items(gate)["G1"]["status"] == "PASS"
    assert _cycle_t(389, 59 - CYCLE_S) == CLOSE - dt.timedelta(seconds=1)
    _log(day.log, extra=[(389, 59 - CYCLE_S, "INFO", chart)])  # 15:59:59
    assert day.items(gate)["G1"]["status"] == "FAIL"
    assert _cycle_t(389, 60 - CYCLE_S) == CLOSE
    _log(day.log, extra=[(389, 60 - CYCLE_S, "INFO", chart)])  # 16:00:00 exactly
    assert day.items(gate)["G1"]["status"] == "PASS"


# ================================================================== G5
def test_a_served_minute_revised_after_the_fact_passed_the_revision_gate(gate, tmp_path, day):
    reader = _Reader()
    revised = Bar(reader.bars[30].ts, 1.0, 2.0, 0.5, 9.99, 5555.0)
    reader.transform = lambda now, b: (revised if b.ts == reader.bars[30].ts
                                       and now >= OPEN + dt.timedelta(minutes=34) else b)
    data = _short_bars(tmp_path, 60, reader)
    g5 = dataclasses.replace(day, data_dir=data).items(gate)["G5"]
    assert g5["status"] == "FAIL" and g5["figures"]["revised_excluding_closing"] == 1


def test_the_closing_minute_revision_failed_the_gate_or_went_unreported(gate):
    """D7: the auction revises the last minute. Excluded from the bar, never hidden."""
    def report(revised, closing, served=390):
        return {"M-B3": {"minutes_with_a_served_version": served,
                         "served_then_revised": revised,
                         "of_which_the_closing_minute": closing,
                         "held_copies_changed_before_confirmation": 0}}
    session = gate.session_for(DAY)
    live = _live_rows(390)                           # a live session, so only D7 is in play
    only_closing = gate.gate_g5(report(1, 1), "", live, session)
    assert only_closing["status"] == "PASS"
    assert only_closing["figures"]["closing_minute_revised"] == 1
    assert "last minute was revised" in only_closing["detail"]
    one_more = gate.gate_g5(report(2, 1), "", live, session)
    assert one_more["status"] == "FAIL" and one_more["figures"]["revised_excluding_closing"] == 1
    assert gate.gate_g5(report(0, 0, served=0), "", live, session)["status"] == "NOT MEASURED"
    assert gate.gate_g5(report(0, 0, served=12), "", live, session)["status"] == "INSUFFICIENT"


# ================================================================== G6
def test_a_chain_429_in_the_session_passed_the_gate(gate, day):
    """The option-snapshot breaker line, once, inside the session: a FAIL."""
    _log(day.log, extra=[(150, 3, "WARNING",
                          "webull quotes: rate limited (HTTP 429) against api.webull.com; "
                          "not asking again for 900s. The chain is unaffected -- the "
                          "contracts under consideration simply carry no measured quote "
                          "meanwhile.")])
    items = day.items(gate)
    assert items["G6"]["status"] == "FAIL", items["G6"]
    assert items["G6"]["figures"]["option_snapshot_429"] == 1
    assert day.result(gate)["overall"]["passes"] is False


def test_a_429_from_another_host_or_outside_the_session_failed_the_budget_gate(gate, day):
    _log(day.log, extra=[
        (50, 0, "INFO", 'HTTP Request: GET https://api.stocktwits.com/api/2/streams/symbol/'
                        'TSLA.json "HTTP/1.1 429 Too Many Requests"'),
        (50, 1, "INFO", 'HTTP Request: GET https://stockanalysis.com/api/quotes/s/TSLA '
                        '"HTTP/1.1 429 Too Many Requests"'),
        (-60, 0, "WARNING", "webull quotes: rate limited (HTTP 429) against api.webull.com;"
                            " not asking again for 900s."),
        (400, 0, "WARNING", "webull quotes: rate limited (HTTP 429) against api.webull.com;"
                            " not asking again for 900s.")])
    assert day.items(gate)["G6"]["status"] == "PASS"


def test_a_bars_429_was_counted_as_an_option_snapshot_429(gate, day):
    _log(day.log, extra=[(150, 3, "WARNING", "webull quotes: bars rate limited (HTTP 429) "
                                             "against api.webull.com; not asking again")])
    g6 = day.items(gate)["G6"]
    assert g6["status"] == "FAIL"
    assert g6["figures"]["bars_429_in_log"] == 1 and g6["figures"]["option_snapshot_429"] == 0


def test_a_burst_of_bars_requests_passed_the_budget_gate(gate, day):
    rec = BarBook(day.data_dir)
    for i in range(5):
        at = OPEN + dt.timedelta(minutes=200, seconds=i * 5)
        rec.record_serve(source="webull", cycle_at=at, intervals={},
                         request={"asked": True, "answered": True, "requested_at": at,
                                  "problem": None})
    g6 = day.items(gate)["G6"]
    assert g6["status"] == "FAIL" and g6["figures"]["max_bars_requests_in_60s"] > 3


def test_a_changed_chain_request_count_passed_as_unchanged(gate, day):
    _log(day.log, chain_n=45)
    g6 = day.items(gate)["G6"]
    assert g6["status"] == "FAIL" and "not unchanged" in g6["detail"]
    _log(day.log, chain_n=28)
    assert day.items(gate)["G6"]["status"] == "PASS"


# ================================================================== G7
def test_a_session_on_another_host_passed_the_provenance_gate(gate, day):
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    path.write_text(path.read_text().replace('"endpoint":"api.webull.com"',
                                             '"endpoint":"api.example"'))
    g7 = day.items(gate)["G7"]
    assert g7["status"] == "FAIL" and "api.example" in g7["detail"]


@pytest.mark.parametrize("declared", ['"delay_minutes":1.0', '"delay_minutes":null'])
def test_a_row_with_a_declared_or_missing_delay_in_the_realtime_file_passed_the_gate(
        gate, day, declared):
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    text = path.read_text()
    assert '"delay_minutes":0.0' in text
    path.write_text(text.replace('"delay_minutes":0.0', declared))
    g7 = day.items(gate)["G7"]
    assert g7["status"] == "FAIL", g7
    assert "not (webull" in g7["detail"]


def test_a_delayed_file_beside_the_webull_file_passed_the_provenance_gate(gate, day):
    (day.data_dir / "bars" / "webull-delayed-2026-09-28.jsonl").write_text("")
    g7 = day.items(gate)["G7"]
    assert g7["status"] == "FAIL" and "webull-delayed" in g7["detail"]


def test_a_session_that_started_after_the_open_passed_the_provenance_gate(
        gate, tmp_path, day):
    data = _short_bars(tmp_path, 60, _Reader(minutes=80, missing=(0,)))
    g7 = dataclasses.replace(day, data_dir=data).items(gate)["G7"]
    assert g7["status"] == "FAIL" and "not the open" in g7["detail"]


def test_a_session_short_of_its_390_minutes_passed_the_provenance_gate(
        gate, holey_bars, day):
    """The first bar IS the open and every row is Webull's; only the minute count is wrong."""
    shutil.rmtree(day.data_dir / "bars")
    shutil.copytree(holey_bars / "bars", day.data_dir / "bars")
    g7 = day.items(gate)["G7"]
    assert g7["status"] == "FAIL", g7
    assert "389 minutes of 390" in g7["detail"]
    assert "not the open" not in g7["detail"] and "not (webull" not in g7["detail"]


def test_a_delayed_feed_recorded_as_realtime_passed_the_provenance_gate(
        gate, tmp_path, day):
    """A feed that declares 15 minutes writes its rows under the delayed source."""
    data = _short_bars(tmp_path, 60, _Reader(endpoint="api.webull.com", delay=15.0))
    g7 = dataclasses.replace(day, data_dir=data).items(gate)["G7"]
    assert g7["status"] == "FAIL", g7


# ================================================================== G8
def test_the_agreement_gate_invented_a_pass_bar(gate, day):
    """G8 reports a distribution. It is never PASS and never FAIL, even for a wild one."""
    assert day.items(gate)["G8"]["status"] == "REPORTED"
    _log(day.log, agree=lambda k: 250.0)
    g8 = day.items(gate)["G8"]
    assert g8["status"] == "REPORTED"
    assert g8["figures"]["abs_delta_bp"]["median"] == pytest.approx(250.0)
    assert day.result(gate)["overall"]["passes"] is True        # and it gates nothing


def test_an_unknown_chain_print_was_read_as_zero_basis_points(gate, day):
    _log(day.log, agree=lambda k: None if k % 2 else 10.0)
    g8 = day.items(gate)["G8"]
    assert g8["figures"]["unknown_chain_print"] == 187
    assert g8["figures"]["abs_delta_bp"]["median"] == pytest.approx(10.0)
    assert g8["figures"]["abs_delta_bp"]["n"] == 187
    _log(day.log, agree=lambda k: None)
    assert day.items(gate)["G8"]["status"] == "INSUFFICIENT"


def test_a_disagreement_in_the_first_two_minutes_was_listed_and_a_later_one_was_not(gate, day):
    """Over 30 bp is listed outside the first two minutes of the agreement lines."""
    _log(day.log, agree=lambda k: 90.0 if k in (16, 17, 18, 200) else 5.0)
    far = day.items(gate)["G8"]["figures"]["over_30bp_outside_first_2_min"]
    assert [x["delta_bp"] for x in far] == [90.0, 90.0]         # minute 18 and minute 200
    assert far[0]["at"] == f"{_cycle_t(18, 2):%H:%M:%S}"


def test_a_day_with_no_agreement_lines_was_called_a_distribution(gate, day):
    _log(day.log, cycles=range(0, 16))
    assert day.items(gate)["G8"]["status"] == "NOT MEASURED"


# ================================================================== G9
def test_a_drive_priced_on_the_old_bar_passed_the_gate(gate, day):
    _ledger(day.ledger, drive=[*[(16 + i, DRIVE_OK) for i in range(40)], (60, DRIVE_OLD)])
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "FAIL" and "not Webull's" in g9["detail"]


def test_a_drive_that_fired_on_a_stale_webull_bar_passed_the_gate(gate, day):
    stale = DRIVE_OK.replace("1.3 minutes", "4.1 minutes")
    _ledger(day.ledger, drive=[*[(16 + i, DRIVE_OK) for i in range(40)], (60, stale)])
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "FAIL" and "4.1" in g9["detail"]


def test_a_counted_age_refusal_on_the_webull_bar_failed_the_drive_gate(gate, day):
    """A refusal for age is the system working: it is evidence, and it is not a failure."""
    _ledger(day.ledger, drive=[*[(16 + i, DRIVE_OK) for i in range(35)],
                               *[(60 + i, DRIVE_REFUSED) for i in range(5)]])
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "PASS"
    assert g9["figures"]["by_kind"]["webull-refusal"] == 5


def test_a_quiet_drive_day_was_called_a_pass(gate, day):
    _ledger(day.ledger, drive=[])
    assert day.items(gate)["G9"]["status"] == "NOT MEASURED"
    _ledger(day.ledger, drive=[(16 + i, DRIVE_OK) for i in range(10)])
    assert day.items(gate)["G9"]["status"] == "INSUFFICIENT"


def test_a_session_with_one_insufficient_item_was_called_a_pass(gate, day):
    """Every other item PASS and G9 below the floor: the session must not pass.

    A thin item is not a clean one (CLAUDE.md section 5). Treating INSUFFICIENT as
    something other than a blocker would let a quiet drive day, 10 readings, stand
    in for the 30 the floor demands.
    """
    _ledger(day.ledger, drive=[(16 + i, DRIVE_OK) for i in range(10)])
    result = day.result(gate)
    got = {i["id"]: i["status"] for i in result["items"]}
    assert got["G9"] == "INSUFFICIENT"
    assert all(v == "PASS" for k, v in got.items() if k not in ("G8", "G9")), got
    assert result["overall"]["passes"] is False
    assert result["overall"]["blockers"] == ["G9"]
    assert "THIS SESSION DOES NOT PASS: G9 INSUFFICIENT" in result["overall"]["verdict"]


QUIET = "opening drive +0.06% from the open: +0.06% is inside the +/-0.30% threshold"
COOLDOWN = ("opening drive +0.41% from the open: fired 30m ago and a re-entry needs 120m, "
            "so the previous position has not had its time")


def _real_day_ledger(path, *, fires=3, quiet=200):
    """A day shaped like the real ledger: a few fires, hundreds of rows naming no bar."""
    rows = [(16 + i, DRIVE_OK) for i in range(fires)]
    rows += [(20 + i, QUIET if i % 3 else COOLDOWN) for i in range(quiet)]
    return _ledger(path, drive=rows)


def test_the_drive_gate_could_never_leave_insufficient_on_a_real_day(gate, day):
    """Measured 28 Sep to 1 Oct: 6, 5, 52 and 6 rows named a bar, 109 to 286 did not.

    Counting only the rows that name their bar made G9 INSUFFICIENT every day, so
    the verdict 'THIS SESSION PASSES' was unreachable. The rows that name none
    count once the session shows its source (mode=on, no old-source request),
    and a day with a few Webull fires and hundreds of quiet readings passes.
    """
    _real_day_ledger(day.ledger)
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "PASS", g9
    assert g9["figures"]["named_webull_bar"] == 3 and g9["figures"]["name_no_bar"] == 200
    assert g9["figures"]["readings"] == 203
    assert "rest on the session alone" in g9["detail"]
    assert day.result(gate)["overall"]["passes"] is True


def test_drive_rows_naming_no_bar_were_credited_to_a_session_that_asked_the_old_source(
        gate, day):
    """The same ledger on a session that asked stockanalysis: the quiet rows prove nothing."""
    _real_day_ledger(day.ledger)
    _log(day.log, old_source=(100,))
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "INSUFFICIENT", g9
    assert g9["figures"]["name_no_bar_attributed_to_the_session"] is False
    assert g9["figures"]["readings"] == 3 and "not counted" in g9["detail"]
    assert "old source was asked" in g9["figures"]["attribution"]


def test_drive_rows_naming_no_bar_were_credited_to_a_session_that_was_not_all_on(gate, day):
    _real_day_ledger(day.ledger)
    _log(day.log, extra=[(200, 0, "INFO", "webull_bars: mode=shadow asked=1 count=3 "
                                           "answered=1 problem=- new=1 final=1 delay=0.0 "
                                           "endpoint=api.webull.com")])
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "INSUFFICIENT", g9
    assert "mode=on" in g9["figures"]["attribution"]
    day.log.write_text("")
    session = gate.session_for(DAY)
    for facts in (None, gate.parse_log(day.root / "no-such.log", DAY)):
        got = gate.gate_g9(day.ledger, session, facts)
        assert got["status"] == "INSUFFICIENT", got
        assert got["figures"]["name_no_bar_attributed_to_the_session"] is False


def test_a_day_of_drive_rows_that_never_named_a_bar_was_called_a_pass(gate, day):
    """No fire and no refusal: no reading shows its own source, so the day proves nothing."""
    _real_day_ledger(day.ledger, fires=0, quiet=200)
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "NOT MEASURED", g9
    assert g9["figures"]["name_no_bar"] == 200


def test_a_drive_row_from_another_day_or_a_naive_stamp_was_read_into_the_session(gate, day):
    con = sqlite3.connect(day.ledger)
    yesterday = (OPEN - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat()
    con.execute("INSERT INTO decision VALUES (?, ?)", (yesterday, DRIVE_OLD))
    con.execute("INSERT INTO decision VALUES (?, ?)", ("2026-09-28T10:00:00", DRIVE_OLD))
    con.commit()
    con.close()
    g9 = day.items(gate)["G9"]
    assert g9["status"] == "PASS"
    assert g9["figures"]["naive_rows_skipped"] == 1


def test_the_ledger_was_opened_for_writing(gate, day, monkeypatch):
    opened: list[str] = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        opened.append(str(target))
        return real(target, *a, **k)

    monkeypatch.setattr(gate.sqlite3, "connect", spy)
    before = day.ledger.read_bytes()
    day.result(gate)
    assert opened and all("mode=ro" in u for u in opened), opened
    assert day.ledger.read_bytes() == before
    con = gate._ro_connect(day.ledger)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("INSERT INTO decision VALUES ('x', 'y')")
    # the second lock, on the connection itself rather than the URI
    assert con.execute("PRAGMA query_only").fetchone()[0] == 1
    con.close()
    # and a ledger that is not there is an error, never a new empty file
    with pytest.raises(sqlite3.Error):
        gate._ro_connect(day.root / "missing.sqlite3")
    assert not (day.root / "missing.sqlite3").exists()


# ================================================================== G10
def test_a_degraded_bars_feed_passed_the_ladder_gate(gate, day):
    _ledger(day.ledger, health=[(-60, "healthy"), (100, "degraded"), (160, "healthy")])
    g10 = day.items(gate)["G10"]
    assert g10["status"] == "FAIL", g10
    assert g10["figures"]["not_healthy_cycles"] == 60


def test_an_unattributable_degraded_stretch_passed_the_ladder_gate(gate, day):
    """Two unhealthy cycles are inside 99%, but the ladder's reason is not logged."""
    _ledger(day.ledger, health=[(-60, "healthy"), (100, "degraded"), (102, "healthy")])
    g10 = day.items(gate)["G10"]
    assert g10["status"] == "NOT MEASURED" and "cannot be shown" in g10["detail"]


def test_a_feed_with_no_recorded_state_was_called_healthy(gate, day):
    _ledger(day.ledger, health=[])
    assert day.items(gate)["G10"]["status"] == "NOT MEASURED"


def test_a_state_recorded_from_the_log_alone_failed_the_ladder_gate(gate, day):
    """With the ledger gone, the log's own transition lines carry the state."""
    _ledger(day.ledger, health=[])
    _log(day.log, extra=[(0, 0, "INFO", "source health: webull_bars first observation "
                                        "-> healthy (judged age 5s of 5s)"),
                         (100, 0, "INFO", "source health: webull_bars healthy -> dead "
                                          "(no usable series)")])
    g10 = day.items(gate)["G10"]
    assert g10["status"] == "FAIL" and g10["figures"]["events_from_log"] == 2


def _add_health_events(ledger: Path, events: list[tuple[dt.datetime, str]]) -> None:
    """Append ``webull_bars`` transitions stamped to the microsecond, as the bot writes them."""
    con = sqlite3.connect(ledger)
    for at, status in events:
        con.execute("INSERT INTO source_health_event VALUES ('webull_bars', ?, ?, NULL)",
                    (at.astimezone(dt.UTC).isoformat(), status))
    con.commit()
    con.close()


def test_a_health_event_stamped_inside_its_cycles_second_left_that_cycle_unobserved(gate, day):
    """The cycle prints its start to the second; the ledger stamps the event to the microsecond.

    A perfect session whose first healthy observation is recorded in the first
    in-session cycle (stamped 09:30:11.545, the summary printing 09:30:11) was
    judged on 09:30:11.000 and that cycle counted 'unobserved', so the session
    could never print 'THIS SESSION PASSES' (WB-D-2-FOLLOW verifier).
    """
    _ledger(day.ledger, health=[])
    _add_health_events(day.ledger, [(_cycle_t(0) + dt.timedelta(microseconds=545496),
                                     "healthy")])
    g10 = day.items(gate)["G10"]
    assert g10["figures"]["state_unknown_cycles"] == 0, g10
    assert g10["status"] == "PASS", g10


def test_a_transition_stamped_inside_its_cycles_second_left_that_cycle_healthy(gate, day):
    """The other direction: a healthy-to-dead event within the second of cycle k is cycle k's."""
    _ledger(day.ledger, health=[(-60, "healthy")])
    _add_health_events(day.ledger, [(_cycle_t(100) + dt.timedelta(microseconds=545496),
                                     "dead"),
                                    (_cycle_t(160) + dt.timedelta(microseconds=1), "healthy")])
    g10 = day.items(gate)["G10"]
    assert g10["status"] == "FAIL" and g10["figures"]["not_healthy_cycles"] == 60, g10
    # the count alone is the same one cycle late; which cycle it starts at is the test
    assert g10["figures"]["first_not_healthy"][0] == f"{_cycle_t(100):%H:%M:%S}", g10


# =========================================================== unmeasured, floor
def test_an_unmeasured_gate_item_was_reported_as_a_pass(gate, day, tmp_path):
    """Nothing measured, nothing passes -- at three depths, so no one layer hides another.

    1. Nothing at all: the session mode is unknown and every item is NOT MEASURED.
    2. A good 'on' log and nothing else: the items that need the bars, the ledger or
       the book are NOT MEASURED one by one (the mode override must not carry them).
    3. The gate functions themselves, handed an unreadable log.
    """
    result = gate.evaluate(DAY, data_dir=tmp_path / "none", log_path=tmp_path / "none.log",
                           ledger_path=tmp_path / "none.sqlite3",
                           parquet_dir=tmp_path / "none-book", now=AFTER)
    got = {i["id"]: i["status"] for i in result["items"]}
    assert "PASS" not in got.values(), got
    for ident in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10"):
        assert got[ident] in ("NOT MEASURED", "INSUFFICIENT"), (ident, got[ident])
    assert result["overall"]["passes"] is False
    printed = [x for x in gate.render(result).splitlines() if re.match(r"G\d+ ", x)]
    assert len(printed) == 10
    assert all(not re.match(r"G\d+\s+PASS\b", x) for x in printed), printed
    assert not (tmp_path / "none").exists()                # reading created nothing

    only_log = gate.evaluate(DAY, data_dir=tmp_path / "none", log_path=day.log,
                             ledger_path=tmp_path / "none.sqlite3",
                             parquet_dir=tmp_path / "none-book", now=AFTER)
    assert only_log["mode"]["state"] == "on"
    got = {i["id"]: i["status"] for i in only_log["items"]}
    for ident in ("G3", "G4", "G5", "G7", "G9", "G10"):
        assert got[ident] == "NOT MEASURED", (ident, got[ident])
    assert got["G6"] != "PASS"                              # bars half unknown
    assert only_log["overall"]["passes"] is False

    unreadable = gate.parse_log(tmp_path / "none.log", DAY)
    assert unreadable.readable is False
    session = gate.session_for(DAY)
    for fn in (gate.gate_g1, gate.gate_g2, gate.gate_g8):
        assert fn(unreadable, session)["status"] == "NOT MEASURED", fn.__name__
    assert gate.gate_g6(None, "no bars", unreadable, session)["status"] == "NOT MEASURED"
    assert gate.gate_g10(unreadable, None, session)["status"] == "NOT MEASURED"


def test_a_recording_with_no_serve_line_was_measured_as_zero_percent_complete(gate, day):
    """Bars rows with no serve line: an absent record, not a 0% completeness FAIL."""
    path = day.data_dir / "bars" / "webull-2026-09-28.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    kept = [r for r in rows if r.get("kind") != "serve"]
    assert 0 < len(kept) < len(rows)
    path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in kept) + "\n")
    items = day.items(gate)
    for ident in ("G3", "G4"):
        assert items[ident]["status"] == "NOT MEASURED", items[ident]
        assert "no serve line" in items[ident]["detail"]


def test_an_unreadable_bar_store_was_reported_as_measured(gate, day, monkeypatch):
    """A recorder that raises, or that answers for another day, measures nothing."""
    def boom(*a, **k):
        raise RuntimeError("the store is corrupt")

    monkeypatch.setattr(gate, "build_report", boom)
    items = day.items(gate)
    for ident in ("G3", "G4", "G5", "G7"):
        assert items[ident]["status"] == "NOT MEASURED", items[ident]
        assert "corrupt" in items[ident]["detail"]
    assert items["G6"]["status"] != "PASS"
    assert day.result(gate)["overall"]["passes"] is False
    monkeypatch.undo()
    # a clock before the bell makes the recorder answer for the previous session
    before = day.items(gate, now=OPEN - dt.timedelta(hours=1))
    assert before["G3"]["status"] == "NOT MEASURED"
    assert "reported" in before["G3"]["detail"]


def test_an_undated_log_was_read_as_a_clean_session(gate, day):
    """Lines with a time of day and no date are not attributed to any day."""
    day.log.write_text("\n".join(
        f"{_cycle_t(k):%H:%M:%S} INFO    {_cycle_t(k):%H:%M:%S} L3  news 1/1  chain 1"
        for k in range(390)) + "\n")
    facts = gate.parse_log(day.log, DAY)
    assert facts.readable and facts.day_lines == 0 and facts.cycles == []
    session = gate.session_for(DAY)
    assert gate.gate_g1(facts, session)["status"] == "NOT MEASURED"
    assert gate.gate_g2(facts, session)["status"] == "NOT MEASURED"
    items = day.items(gate)
    assert items["G1"]["status"] == "NOT MEASURED"
    assert items["G2"]["status"] == "NOT MEASURED"
    assert day.result(gate)["overall"]["passes"] is False


def test_a_short_clean_session_was_called_a_pass(gate, day):
    """Twelve clean cycles say nothing: below the floor is INSUFFICIENT, not PASS."""
    _log(day.log, cycles=range(12))
    items = day.items(gate)
    assert items["G1"]["status"] == "INSUFFICIENT"
    assert items["G2"]["status"] == "FAIL"                 # 12 of 390 cycles ran
    assert items["G10"]["status"] == "INSUFFICIENT"
    assert day.result(gate)["overall"]["passes"] is False


def test_a_session_the_bot_only_partly_ran_passed_as_a_full_session(gate, day):
    """The bot ran 120 of 390 minutes; every share of what the log shows was 100%.

    Cycles 200-259 and 330-389 only, over a whole recorded tape (the book's
    backfill fills what the bot did not watch). Before the coverage floor this
    returned 'THIS SESSION PASSES' with G1, G2, G6 and G10 all PASS.
    """
    _log(day.log, cycles=[*range(200, 260), *range(330, 390)])
    result = day.result(gate)
    got = {i["id"]: i["status"] for i in result["items"]}
    assert got["G2"] == "FAIL", got
    for ident in ("G1", "G6", "G10"):
        assert got[ident] != "PASS", (ident, got)
    assert result["overall"]["passes"] is False
    assert result["overall"]["verdict"].startswith("THIS SESSION DOES NOT PASS")
    assert "G2 FAIL" in result["overall"]["verdict"]
    assert result["session"]["cycles_logged"] == 120 and result["session"]["cycles_covered"] is False
    assert "120 of 390 cycles logged" in gate.render(result)


def test_the_cycle_coverage_bar_moved(gate, day):
    """97% of 390 minutes is 378.3: 379 cycles carry the session and 378 do not."""
    _log(day.log, cycles=range(379))
    result = day.result(gate)
    assert result["session"]["cycles_covered"] is True
    assert result["overall"]["passes"] is True, result["overall"]
    _log(day.log, cycles=range(378))
    result = day.result(gate)
    assert result["session"]["cycles_covered"] is False
    assert {i["id"]: i["status"] for i in result["items"]}["G2"] == "FAIL"
    assert result["overall"]["passes"] is False


def test_the_sample_floor_was_not_the_measure_scripts(gate, mwb):
    assert gate.SAMPLE_FLOOR == mwb.SAMPLE_FLOOR == 30


# ============================================================ the session itself
BOOT_ON = ("webull bars: mode=on reader=api.webull.com book=yes seed=from disk at the "
           "first cycle's clock; stockanalysis intraday NOT consulted")
BOOT_OFF = "webull bars: mode=off (stockanalysis decides, as before)"
BOOT_SHADOW = "webull bars: mode=shadow reader=api.webull.com book=yes"


def _all_not_measured(result):
    got = {i["id"]: i["status"] for i in result["items"]}
    assert set(got.values()) == {"NOT MEASURED"}, got
    assert len(got) == 10 and result["overall"]["passes"] is False


def test_a_shadow_session_passed_the_gate_as_an_on_session(gate, day):
    """Shadow decides nothing and asks the old source too: it is not an 'on' session.

    Every item is NOT MEASURED (a clean shadow log must not read as a pass, and
    its G1 figures would be the old source's), and the verdict says why.
    """
    _log(day.log, mode="shadow", extra=[(-30, 0, "INFO", BOOT_SHADOW)])
    result = day.result(gate)
    assert result["mode"]["state"] == "shadow" and result["mode"]["status"] == "NOT MEASURED"
    _all_not_measured(result)
    assert "mode=shadow" in result["mode"]["detail"]
    assert result["overall"]["verdict"].startswith("NOT AN 'ON' SESSION")


def test_an_off_session_passed_the_gate_with_no_stage_lines_to_contradict_it(gate, day):
    """Off logs no stage line at all; the boot line is the only thing that says off.

    The old reading called the silence a FAIL of G2 and the wrong item list.
    Off must say so, once, and mark every item NOT MEASURED.
    """
    _log(day.log, skip_stage=range(390), extra=[(-30, 0, "INFO", BOOT_OFF)])
    result = day.result(gate)
    assert result["mode"]["state"] == "off"
    _all_not_measured(result)
    assert "mode=off" in result["mode"]["detail"]
    assert result["overall"]["verdict"].startswith("NOT AN 'ON' SESSION")
    text = gate.render(result)
    assert "mode=off" in text and "NOT MEASURED" in text


def test_a_session_whose_log_never_said_its_mode_was_judged(gate, day):
    """No stage line and no boot line: the mode is unknown, not 'on', not 'off'."""
    _log(day.log, skip_stage=range(390))
    result = day.result(gate)
    assert result["mode"]["state"] == "unknown" and result["mode"]["status"] == "NOT MEASURED"
    _all_not_measured(result)


def test_an_on_boot_line_with_no_stage_line_after_it_passed_as_silence(gate, day):
    """The stage is wired and never spoke: that is a failure, not an absent record."""
    _log(day.log, skip_stage=range(390), extra=[(-30, 0, "INFO", BOOT_ON)])
    result = day.result(gate)
    assert result["mode"]["state"] == "silent" and result["mode"]["status"] == "FAIL"
    assert {i["id"]: i["status"] for i in result["items"]}["G2"] == "FAIL"
    assert result["overall"]["passes"] is False


def test_an_earlier_boot_in_another_mode_condemned_an_on_session(gate, day):
    """The 07:00 boot said off; the 09:00 boot said on. The session is judged on 'on'."""
    _log(day.log, extra=[(-150, 0, "INFO", BOOT_OFF), (-30, 0, "INFO", BOOT_ON)])
    result = day.result(gate)
    assert result["mode"]["state"] == "on" and result["overall"]["passes"] is True


def test_a_session_that_restarted_into_another_mode_passed_the_gate(gate, day):
    """On for the morning, then a restart into off: the afternoon is not 'on'."""
    _log(day.log, extra=[(120, 0, "INFO", BOOT_OFF)])
    result = day.result(gate)
    assert result["mode"]["state"] == "mixed" and result["mode"]["status"] == "FAIL"
    assert result["overall"]["passes"] is False
    # and stage lines of two modes in one session are mixed too
    _log(day.log, extra=[(200, 0, "INFO", "webull_bars: mode=shadow asked=1 count=3 "
                                           "answered=1 problem=- new=1 final=1 delay=0.0 "
                                           "endpoint=api.webull.com")])
    assert day.result(gate)["mode"]["state"] == "mixed"
    # a restart into on again is not a change of mode
    _log(day.log, extra=[(120, 0, "INFO", BOOT_ON)])
    assert day.result(gate)["mode"]["state"] == "on"


def test_a_session_still_in_progress_was_called_a_gate_result(gate, day):
    result = day.result(gate, now=dt.datetime(2026, 9, 28, 14, 0, tzinfo=ET))
    assert result["session"]["complete"] is False
    assert result["overall"]["passes"] is False
    assert result["overall"]["verdict"].startswith("INCOMPLETE")


def test_a_session_still_in_progress_with_every_item_green_was_a_gate_result(
        gate, day, monkeypatch):
    """Even when every item reads green, a session that has not ended is not a result."""
    for n in range(1, 11):
        monkeypatch.setattr(
            gate, f"gate_g{n}",
            lambda *a, _n=n, **k: gate._item(f"G{_n}", "t", "REPORTED" if _n == 8 else "PASS",
                                             "green"))
    monkeypatch.setattr(gate, "session_mode",
                        lambda *a: {"status": "PASS", "state": "on", "detail": "on"})
    done = day.result(gate)
    assert done["overall"]["passes"] is True and done["overall"]["blockers"] == []
    live = day.result(gate, now=dt.datetime(2026, 9, 28, 15, 59, tzinfo=ET))
    assert live["session"]["complete"] is False
    assert live["overall"]["passes"] is False
    assert live["overall"]["verdict"].startswith("INCOMPLETE")


def test_a_day_with_no_session_or_a_bad_date_was_judged(gate, day, capsys):
    base = ["--data-dir", str(day.data_dir), "--log", str(day.log),
            "--now", AFTER.isoformat()]
    assert gate.main(["2026-09-27", *base]) == 2             # a Sunday
    assert gate.main(["not-a-date", *base]) == 2
    assert gate.main(["2026-09-28", "--now", "2026-09-28T17:00:00"]) == 2   # naive
    with pytest.raises(ValueError):
        gate.evaluate(DAY, data_dir=day.data_dir, log_path=day.log,
                      now=dt.datetime(2026, 9, 28, 17, 0))
    capsys.readouterr()


def test_a_session_at_exactly_the_coverage_bar_was_turned_away(gate):
    """97 cycles of a 100-minute session is exactly 97%: at the bar, not under it.

    390 minutes never lands on the bar, so the whole-session test cannot tell
    'at least' from 'more than'; a short session on the calendar can.
    """
    session = types.SimpleNamespace(open=OPEN, close=CLOSE, minutes=100)

    def facts(n):
        return gate.LogFacts(path="x", readable=True, cycles=[
            (OPEN + dt.timedelta(minutes=i), 3) for i in range(n)])

    assert gate.cycle_coverage(facts(97), session) == (97, 100, True)
    assert gate.cycle_coverage(facts(96), session) == (96, 100, False)


def test_the_option_book_cross_check_did_not_see_a_log_that_missed_the_session(gate, day):
    """The chain's snapshots are a second witness to the log's cycle count.

    The book holds 390 snapshots; a log that shows 120 cycles disagrees with it,
    and the report says so. The verdict does not wait for the book (it may be
    absent): the log's own coverage already fails the session, and a missing
    book changes nothing about a session whose log covers it.
    """
    cross = day.result(gate)["inputs"]["option_book"]
    assert cross["status"] == "read" and cross["snapshots_in_session"] == 390
    assert cross["log_cycles"] == 390 and cross["agrees_with_log"] is True
    _log(day.log, cycles=[*range(200, 260), *range(330, 390)])
    short = day.result(gate)
    assert short["inputs"]["option_book"]["agrees_with_log"] is False
    assert short["inputs"]["option_book"]["log_cycles"] == 120
    assert short["overall"]["passes"] is False
    shutil.rmtree(day.parquet)                                # no witness at all
    assert day.result(gate)["overall"]["passes"] is False     # still not a full session
    _log(day.log)
    whole = day.result(gate)
    assert whole["inputs"]["option_book"]["status"].startswith("not read")
    assert whole["overall"]["passes"] is True                 # a witness, not a gate


# ============================================ writes nothing, reaches nothing
def _tree(root: Path) -> dict[str, tuple[str, int]]:
    """Every file's content hash and mtime: a size-and-time check alone misses a rewrite."""
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(),
                                       p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def test_the_gate_wrote_a_file_it_was_not_asked_to(gate, day, tmp_path, monkeypatch, capsys):
    """Three nets: every Python-level way of opening for write, the bytes, and sqlite.

    ``Path.open`` goes through ``io.open`` and not ``builtins.open``, so both are
    spied (the spy once saw neither ``Path.open`` nor an append-open that wrote
    nothing); ``os.open`` is spied by its flags; the file tree is compared by
    content hash and mtime; and the ledger is shown to be opened ``mode=ro`` by
    ``test_the_ledger_was_opened_for_writing``, since sqlite opens its file in C.
    """
    before = _tree(day.root)
    writes: list[str] = []
    real_open, real_io_open, real_os_open = open, io.open, os.open

    def spy(real):
        def _spy(file, mode="r", *a, **k):
            if any(c in str(mode) for c in "wax+"):
                writes.append(f"open {file} {mode}")
            return real(file, mode, *a, **k)
        return _spy

    def spy_os_open(path, flags, *a, **k):
        if flags & _WRITE_FLAGS:
            writes.append(f"os.open {path} {flags}")
        return real_os_open(path, flags, *a, **k)

    monkeypatch.setattr("builtins.open", spy(real_open))
    monkeypatch.setattr(io, "open", spy(real_io_open))
    monkeypatch.setattr(os, "open", spy_os_open)
    monkeypatch.setattr(Path, "touch", lambda self, *a, **k: writes.append(f"touch {self}"))
    monkeypatch.setattr(Path, "write_text",
                        lambda self, *a, **k: writes.append(f"write_text {self}"))
    monkeypatch.setattr(Path, "write_bytes",
                        lambda self, *a, **k: writes.append(f"write_bytes {self}"))
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **k: writes.append(f"mkdir {self}"))
    argv = ["2026-09-28", "--data-dir", str(day.data_dir), "--log", str(day.log),
            "--ledger", str(day.ledger), "--parquet-dir", str(day.parquet),
            "--now", AFTER.isoformat()]
    assert gate.main(argv) == 0
    monkeypatch.undo()
    capsys.readouterr()
    assert writes == [], writes
    assert _tree(day.root) == before                        # not one byte moved or made
    # and an explicit --out is the one file it writes, and it holds the verdict
    out = tmp_path / "gate.json"
    assert gate.main([*argv, "--out", str(out)]) == 0
    saved = json.loads(out.read_text())
    assert saved["overall"]["passes"] is True and len(saved["items"]) == 10
    after = _tree(day.root)
    assert set(after) - set(before) == {"gate.json"}
    assert {k: v for k, v in after.items() if k != "gate.json"} == before


def test_the_gate_reached_a_network_or_a_trade_client(gate, day, monkeypatch, capsys):
    """Behaviour, then imports: every way of opening a socket is replaced by a recorder."""
    import socket
    reached: list[str] = []

    def record(name):
        def _spy(*a, **k):
            reached.append(name)
            raise OSError("no network in this test")
        return _spy

    for attr in ("create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, attr, record(attr))
    monkeypatch.setattr(socket.socket, "connect", record("connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", record("connect_ex"))
    rc = gate.main(["2026-09-28", "--data-dir", str(day.data_dir), "--log", str(day.log),
                    "--ledger", str(day.ledger), "--parquet-dir", str(day.parquet),
                    "--now", AFTER.isoformat()])
    assert rc == 0 and "G10" in capsys.readouterr().out
    assert reached == []
    text = _SCRIPT.read_text()
    assert not re.search(r"execute\(\s*[\"'](?:INSERT|UPDATE|DELETE|DROP|CREATE|ALTER)",
                         text, re.I)
    tree = ast.parse(text)
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    net_libs = {"httpx", "requests", "urllib", "urllib3", "socket", "http", "aiohttp",
                "ssl", "websockets", "webull"}
    fragments = ("webull_quotes", "webull_chain", "webull.trade", "TradeClient",
                 "tbot.broker", "tbot.app")
    bad = sorted(m for m in modules
                 if m.split(".")[0] in net_libs or any(f in m for f in fragments))
    assert not bad, f"the gate imports a path that can reach a venue: {bad}"
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"TradeClient", "place_order", "cancel_order", "replace_order",
                        "preview_order", "submit_order", "OrderApi", "TradeApi"}


_PROBE = """
import importlib.util, json, sys
sys.path.insert(0, sys.argv[2])
sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in type(f).__module__
                    and "editable" not in getattr(f, "__name__", "")]
spec = importlib.util.spec_from_file_location("probe_gate", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules["probe_gate"] = mod
spec.loader.exec_module(mod)
bad = sorted(m for m in sys.modules
             if m.split(".")[0] in ("webull", "requests", "aiohttp")
             or m.startswith(("tbot.broker", "tbot.app", "tbot.data.webull_quotes",
                              "tbot.data.webull_chain")))
print(json.dumps(bad))
"""


def test_importing_the_gate_loaded_a_network_or_order_path():
    """The import closure of a fresh interpreter, which no statement in the file shows.

    ``httpx`` is not on the list: ``tbot.data.bars`` imports it for the bot's own
    clients and the already-accepted measure script loads it the same way. What
    matters is that this script imports and calls no client; the socket test above
    shows it opens no connection.
    """
    done = subprocess.run([sys.executable, "-c", _PROBE, str(_SCRIPT), str(ROOT / "src")],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-800:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == []


# ================================================== built, tested, and called
def test_a_gate_function_was_defined_and_nothing_on_the_path_from_main_reached_it():
    """Inside the script: every gate is reached from ``main``, and the report is imported.

    This proves the INTERNAL call path only (a gate that ``evaluate`` forgot to
    call, a copied ``build_report``). It says nothing about whether anyone runs the
    script; ``test_the_gate_script_claimed_a_caller_it_does_not_have`` is the
    honest half of that question.

    The call path is traced from ``main`` rather than assumed, and the measure
    script's report is imported rather than copied: a local ``build_report`` is
    the second copy of a measurement this repository exists to forbid. The module
    also has to say who runs it, because there is no scheduler.
    """
    src = _SCRIPT.read_text()
    tree = ast.parse(src)
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("build_report", "serve_lines", "summarise", "percentile", "measure_ages",
                 "measure_revisions", "measure_completeness", "measure_requests",
                 "measure_stamps", "measure_provenance"):
        assert name not in defined, f"{name} is copied into the gate, not imported"
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom)
                for a in n.names}
    assert {"build_report", "SAMPLE_FLOOR", "serve_lines", "summarise"} <= imported

    calls: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names = set()
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
        calls[fn.name] = names
    reachable: set[str] = set()
    frontier = ["main"]
    while frontier:
        cur = frontier.pop()
        if cur in reachable:
            continue
        reachable.add(cur)
        frontier.extend(calls.get(cur, ()))
    for name in ("evaluate", "render", "parse_log", "build_report", "serve_lines",
                 "summarise", "gate_g1", "gate_g2", "gate_g3", "gate_g4", "gate_g5",
                 "gate_g6", "gate_g7", "gate_g8", "gate_g9", "gate_g10", "session_mode",
                 "read_drive_texts", "read_health_events", "classify_drive_text",
                 "chain_snapshots", "withheld_in_window", "_ro_connect"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"

    doc = " ".join((ast.get_docstring(tree) or "").split()).lower()
    assert "who runs it" in doc and "there is no scheduler today" in doc
    assert "two consecutive" in doc and "not a statistical result" in doc
    # and nothing under src/ may depend on a script
    for path in (ROOT / "src").rglob("*.py"):
        assert "check_webull_bars_session" not in path.read_text(), path


_CODE_SUFFIXES = (".py", ".sh", ".plist", ".toml", ".yml", ".yaml", ".cfg", ".json")
_SKIP_DIRS = {".git", ".venv", ".claude", ".ruff_cache", ".pytest_cache", "node_modules",
              "tests", "docs", "logs", "__pycache__", "htmlcov"}


def _files_that_run_the_gate() -> list[str]:
    """Code or config outside the script, its tests and the docs that names the script."""
    hits = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.endswith(".egg-info")]
        for name in names:
            path = Path(base) / name
            if path == _SCRIPT or not name.endswith(_CODE_SUFFIXES):
                continue
            try:
                if "check_webull_bars_session" in path.read_text(errors="replace"):
                    hits.append(str(path.relative_to(ROOT)))
            except OSError:
                continue
    return sorted(hits)


# The one runner allowed to name the gate. A second name here is a decision, made
# in this list and in the script's docstring together, never by accident.
_KNOWN_CALLERS = ("scripts/nightly_learning.py",)


def _gate_claim_problems(doc: str, callers: list[str]) -> list[str]:
    """What is untrue in the docstring's 'Who runs it' claim, given who runs the gate.

    ``doc`` is the docstring with whitespace collapsed and lower-cased. Empty means
    the claim matches the tree. Kept pure so each way of being wrong is testable.
    """
    problems = []
    unlisted = [c for c in callers if c not in _KNOWN_CALLERS]
    if unlisted:
        problems.append(f"{unlisted} run the gate and are not a known caller: name them "
                        "in the docstring and in _KNOWN_CALLERS")
    named = [c for c in callers if c in _KNOWN_CALLERS]
    if named:
        for runner in named:
            if runner not in doc:
                problems.append(f"{runner} runs the gate but the docstring does not name it")
        if "nothing calls it" in doc:
            problems.append("the docstring says nothing calls the gate; a runner does")
        if "fourth tool" not in doc or "nothing schedules" not in doc:
            problems.append("the docstring must say the runner calls it as its fourth tool "
                            "and that nothing schedules the runner")
    elif not unlisted:
        if "nothing calls it" not in doc:
            problems.append("no code or config runs the gate and the docstring does not say so")
    if "there is no scheduler today" not in doc:
        problems.append("the docstring must say there is no scheduler today (open item)")
    if "until someone runs it, the gate has no reader" not in doc:
        problems.append("the docstring must say the gate has no reader until someone runs it")
    return problems


def _doc_of_the_script() -> str:
    doc = ast.get_docstring(ast.parse(_SCRIPT.read_text())) or ""
    return " ".join(doc.replace("\\_", "_").split()).lower()    # the escape is explained there


def test_the_gate_script_claimed_a_caller_it_does_not_have():
    """The honest half of 'built, tested and never called': say so, and say it truthfully.

    NIGHT-1's ``scripts/nightly_learning.py`` runs this script as its fourth tool, so
    'nothing calls it' is false, while 'there is no scheduler today' stays true:
    nothing schedules that runner (its plist is text for the operator to install).
    The in-file call-path test cannot see any of this. This one walks the repository
    for every file outside the script, its tests and the docs that names the script,
    and fails if the docstring does not describe exactly those callers: a new,
    unlisted caller, a docstring that stops naming the runner, or a docstring that
    goes back to saying nothing calls it.
    """
    callers = _files_that_run_the_gate()
    assert callers == list(_KNOWN_CALLERS), (
        f"the gate's callers are {callers}; expected {list(_KNOWN_CALLERS)} "
        "(a new caller is a decision: list it and say so in the docstring)")
    assert _gate_claim_problems(_doc_of_the_script(), callers) == []


def test_a_new_unlisted_caller_of_the_gate_went_unnoticed():
    """A second file that runs the gate must turn the claim red until it is named."""
    doc = _doc_of_the_script()
    problems = _gate_claim_problems(doc, ["scripts/nightly_learning.py", "scripts/cron_all.sh"])
    assert any("scripts/cron_all.sh" in p for p in problems)
    assert _gate_claim_problems(doc, ["scripts/cron_all.sh"]), "an unlisted sole caller passed"


def test_the_gate_docstring_stopped_naming_its_runner():
    """A docstring that no longer names scripts/nightly_learning.py is a claim nobody can check."""
    doc = _doc_of_the_script()
    assert _gate_claim_problems(doc, ["scripts/nightly_learning.py"]) == []
    assert _gate_claim_problems(doc.replace("scripts/nightly_learning.py", "the runner"),
                                ["scripts/nightly_learning.py"])
    assert _gate_claim_problems(doc.replace("fourth tool", "tool"),
                                ["scripts/nightly_learning.py"])
    assert _gate_claim_problems(doc.replace("nothing schedules", "something schedules"),
                                ["scripts/nightly_learning.py"])


def test_the_gate_docstring_said_nothing_calls_it_after_a_runner_existed():
    """The pre-NIGHT-1 wording is false once the runner exists: it must fail the claim."""
    doc = _doc_of_the_script() + " nothing calls it automatically."
    assert _gate_claim_problems(doc, ["scripts/nightly_learning.py"])
    assert _gate_claim_problems(_doc_of_the_script().replace("there is no scheduler today",
                                                              "a scheduler runs it"),
                                ["scripts/nightly_learning.py"])


def test_the_gate_script_tripped_the_nightly_runners_own_caller_check():
    """The runner's tripwire greps scripts/ for its name; this script must not match it.

    ``test_nightly_learning`` proves 'nothing calls the runner' by searching every
    file under ``src`` and ``scripts`` for the regex ``nightly_learning``. This script
    is the runner's CALLEE and must name it (the docstring has to say who runs the
    gate), so it spells the name with an escaped underscore. Written plain, the first
    full-suite run of the merged tree went red in the other group's test.
    """
    assert re.search(r"nightly_learning", _SCRIPT.read_text()) is None
    assert "nightly\\\\_learning" in _SCRIPT.read_text(), "the escaped name is gone"


# ====================================================== WB-D-2-FOLLOW (O-1, O-2)
# The first real run of the gate, on Fri 2 Oct, printed PASS on G4, G5 and G7 for a
# session in which the feed was never exercised live. All three read ONE post-close
# backfill (the restart at 23:24:30 served the whole day in a single answered call),
# so "every minute final" and "none revised" held vacuously.
NIGHT = dt.datetime(2026, 9, 28, 23, 24, 30, tzinfo=ET)
LATER = NIGHT + dt.timedelta(minutes=20)     # the gate was run after the restart's backfill


class _DeadReader(_Reader):
    """A feed that gives no answer at all (the network was down)."""

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        return None


def _backfill_only(tmp_path: Path, *, in_session_unanswered: int = 0) -> Path:
    """The Friday shape: nothing answered in the session, one answered call after the close.

    ``in_session_unanswered`` adds that many cycles in which the feed gave no answer,
    each a serve line inside the session that observed nothing.
    """
    data = tmp_path / "backfill-only"
    dead = WebullBarBook(_DeadReader(), recorder=BarBook(data))
    for k in range(in_session_unanswered):
        dead.refresh(OPEN + dt.timedelta(seconds=CYCLE_S + 60 * k))
    WebullBarBook(_Reader(), recorder=BarBook(data)).refresh(NIGHT)
    return data


def _live_rows(n: int) -> list[dict]:
    """``n`` answered serve lines inside the session (one a minute from 09:31)."""
    return [{"cycle_at": (OPEN + dt.timedelta(minutes=1 + k)).isoformat(),
             "request": {"answered": True,
                         "requested_at": (OPEN + dt.timedelta(minutes=1 + k,
                                                              seconds=1)).isoformat()},
             "intervals": {"5m": {"withheld": 0}}} for k in range(n)]


def test_a_post_close_backfill_passed_the_minute_gates(gate, day, tmp_path):
    """O-1: G4, G5 and G7 read one answered call served at 23:24 and printed PASS.

    A backfill after the close is not a live observation: no minute was served in
    the session, so none could have been revised and none could have been missing.
    """
    data = _backfill_only(tmp_path)
    friday = dataclasses.replace(day, data_dir=data)
    items = friday.items(gate, now=LATER)
    for ident in ("G4", "G5", "G7"):
        assert items[ident]["status"] == "INSUFFICIENT", (ident, items[ident])
        figs = items[ident]["figures"]
        assert figs["serve_lines_answered_in_session"] == 0, (ident, figs)
        assert figs["serve_lines_read"] == 1, (ident, figs)
        assert "0 of 1 serve line" in items[ident]["detail"], items[ident]["detail"]
    result = friday.result(gate, now=LATER)
    assert result["overall"]["passes"] is False
    for ident in ("G4", "G5", "G7"):
        assert ident in result["overall"]["blockers"]
        assert f"{ident} INSUFFICIENT" in result["overall"]["verdict"]


def test_unanswered_in_session_serve_lines_passed_the_minute_gates(gate, day, tmp_path):
    """Friday had eight in-session serve lines, none answered: they observe nothing."""
    data = _backfill_only(tmp_path, in_session_unanswered=8)
    items = dataclasses.replace(day, data_dir=data).items(gate, now=LATER)
    for ident in ("G4", "G5", "G7"):
        assert items[ident]["status"] == "INSUFFICIENT", (ident, items[ident])
        figs = items[ident]["figures"]
        assert figs["serve_lines_read"] == 9 and figs["serve_lines_answered_in_session"] == 0


def test_a_live_session_still_passed_the_minute_gates_and_said_how_many_it_read(gate, day):
    """The control for O-1: a whole live session passes, and the counts are shown."""
    items = day.items(gate)
    for ident in ("G4", "G5", "G7"):
        assert items[ident]["status"] == "PASS", (ident, items[ident])
        figs = items[ident]["figures"]
        # 390 in-session cycles plus the recording's one after-the-close call
        assert figs["serve_lines_read"] == 391
        assert figs["serve_lines_answered_in_session"] == 390
        assert "390 of 391 serve lines" in items[ident]["detail"], items[ident]["detail"]


def _gate_call(gate, ident, session, lines, report, data_dir):
    if ident == "G4":
        return gate.gate_g4(report, "", lines, session)
    if ident == "G5":
        return gate.gate_g5(report, "", lines, session)
    return gate.gate_g7(report, "", session, data_dir, lines)


@pytest.fixture(scope="module")
def good_report(mwb, good_bars):
    return mwb.build_report(good_bars, as_of=AFTER, sessions=1, symbol="TSLA")


def _backfill_row() -> dict:
    row = _live_rows(1)[0]
    row["cycle_at"] = row["request"]["requested_at"] = NIGHT.isoformat()
    return row


@pytest.mark.parametrize("ident", ["G4", "G5", "G7"])
def test_fewer_live_serve_lines_than_the_floor_passed_the_minute_gates(
        gate, good_report, good_bars, ident):
    """The floor is the one the script already imports (30): 29 live lines, INSUFFICIENT."""
    session = gate.session_for(DAY)
    assert gate.SAMPLE_FLOOR == 30
    few = _gate_call(gate, ident, session, [*_live_rows(29), _backfill_row()],
                     good_report, good_bars)
    assert few["status"] == "INSUFFICIENT", few
    assert few["figures"]["serve_lines_answered_in_session"] == 29
    enough = _gate_call(gate, ident, session, [*_live_rows(30), _backfill_row()],
                        good_report, good_bars)
    assert enough["status"] == "PASS", enough
    assert enough["figures"]["serve_lines_answered_in_session"] == 30


@pytest.mark.parametrize("ident", ["G4", "G5", "G7"])
def test_the_live_check_hid_a_failure_instead_of_only_withholding_a_pass(
        gate, good_report, good_bars, ident):
    """A bad reading is evidence at any n: INSUFFICIENT may replace PASS, never FAIL."""
    session = gate.session_for(DAY)
    report = json.loads(json.dumps(good_report))
    if ident == "G4":
        report["M-B4"]["worst_session_share"] = 0.5
    elif ident == "G5":
        report["M-B3"]["served_then_revised"] = 4
    else:
        report["M-B9"]["per_session"][DAY.isoformat()]["first_bar_is_the_open"] = False
    got = _gate_call(gate, ident, session, [], report, good_bars)
    assert got["status"] == "FAIL", got


def test_a_serve_line_outside_the_session_or_unanswered_counted_as_live(gate):
    """The edges: [09:30:00, 16:00:00) by the cycle, and the answer must come before the close."""
    session = gate.session_for(DAY)
    s = dt.timedelta(seconds=1)

    def row(cycle_at, answered=True, requested_at="same"):
        req = {"answered": answered}
        if requested_at == "same":
            requested_at = cycle_at
        if requested_at is not None:
            req["requested_at"] = requested_at
        return {"cycle_at": cycle_at, "request": req}

    counted = [row(OPEN.isoformat()), row((CLOSE - s).isoformat()),
               row((OPEN + 5 * s).isoformat(), requested_at=None)]
    ignored = [row((OPEN - s).isoformat()), row(CLOSE.isoformat()), row(NIGHT.isoformat()),
               row((OPEN + 60 * s).isoformat(), answered=False),
               row((CLOSE - s).isoformat(), requested_at=(CLOSE + s).isoformat()),
               row("2026-09-28T10:00:00"),                      # naive: not guessed into a zone
               row("not a time"), {"request": {"answered": True}},
               {"cycle_at": (OPEN + 9 * s).isoformat(), "request": None}]
    assert gate.live_serve_lines(counted + ignored, session) == len(counted) == 3


def test_a_cycle_logged_after_the_close_was_dropped_from_the_session(gate, tmp_path):
    """O-2: the 15:30:49 cycle was written at 16:31:10 (the machine slept mid-cycle).

    The cycle is attributed by the start time it prints, not by when the log line
    was written, so a slept cycle is still a cycle of the session it ran in.
    """
    log = tmp_path / "slept.err.log"
    log.write_text(
        "2026-09-28 16:31:10 ET INFO    15:30:49 L3  news 516/326  chain 1107  cand 0  errors 1\n"
        "2026-09-28 10:00:12 ET INFO    10:00:11 L3  news 516/326  chain 1107  cand 0  errors 1\n")
    facts = gate.parse_log(log, DAY)
    stamps = sorted(f"{t:%H:%M:%S}" for t, _ in facts.cycles)
    assert stamps == ["10:00:11", "15:30:49"], stamps
    assert gate.cycle_coverage(facts, gate.session_for(DAY))[0] == 2


def test_a_cycle_that_began_before_midnight_was_dated_by_its_log_line(gate, tmp_path):
    """The start time carries no date: a line written just after midnight rolls back a day."""
    log = tmp_path / "midnight.err.log"
    log.write_text(
        "2026-09-29 00:00:05 ET INFO    23:59:55 L3  news 516/326  chain 1107  cand 0  errors 1\n"
        # a start later than the line that reports it is a clock disagreement, not
        # a night's difference: fall back on the logged time, never lose the cycle
        "2026-09-29 12:00:00 ET INFO    12:00:02 L3  news 516/326  chain 1107  cand 0  errors 1\n")
    facts = gate.parse_log(log, dt.date(2026, 9, 29))
    got = sorted((t.isoformat(), lv) for t, lv in facts.cycles)
    assert got == [("2026-09-28T23:59:55-04:00", 3), ("2026-09-29T12:00:00-04:00", 3)], got


def test_the_friday_shape_printed_pass_on_three_items_through_the_command_line(
        gate, day, tmp_path):
    """End to end through the real command: the three items read INSUFFICIENT, exit 1."""
    data = _backfill_only(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT), "2026-09-28", "--data-dir", str(data),
         "--log", str(day.log), "--ledger", str(day.ledger), "--parquet-dir",
         str(day.parquet), "--now", LATER.isoformat()],
        capture_output=True, text=True, timeout=300, check=False)
    lines = {ln[:2]: ln for ln in proc.stdout.splitlines() if ln[:3] in ("G4 ", "G5 ", "G7 ")}
    assert proc.returncode == 1, proc.stdout + proc.stderr
    for ident in ("G4", "G5", "G7"):
        assert "INSUFFICIENT" in lines[ident] and "PASS" not in lines[ident], lines[ident]
    assert "THIS SESSION DOES NOT PASS" in proc.stdout
