"""``scripts/measure_webull_bars.py``: the design 7.8 gate, from recorded bars.

The script reads the recorded bar files and, optionally, the ledger. It calls
nobody. These tests record a session with the real book against a fake reader
(no network) and then read it back through the script.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import pathlib
import re
import sqlite3
from dataclasses import dataclass

import pytest

from tbot.data.bars import Bar, BarSeries
from tbot.data.webull_bars import WebullBarBook
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook

_SCRIPT = (pathlib.Path(__file__).resolve().parents[1] / "scripts"
           / "measure_webull_bars.py")
DAY = dt.date(2026, 9, 28)
OPEN = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET)


@pytest.fixture(scope="module")
def mwb():
    spec = importlib.util.spec_from_file_location("measure_webull_bars", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    def __init__(self, minutes=390, missing=(), problem=None):
        self.bars = [_bar(i) for i in range(minutes) if i not in set(missing)]
        self.problem = problem
        self.transform = None

    def bar_breaker_reason(self):
        return self.problem

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        if self.problem:
            return None
        got = [b for b in self.bars if b.ts + dt.timedelta(minutes=1) <= now][-count:]
        if self.transform:
            got = [self.transform(now, b) for b in got]
        return _Fetch(BarSeries(symbol, "1m", got), 0.0, "api.example",
                      now + dt.timedelta(seconds=0.2), count)


def _record(tmp_path, first_s, last_s, reader=None, step=60):
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader or _Reader(), recorder=rec)
    s = first_s
    while s <= last_s:
        book.refresh(OPEN + dt.timedelta(seconds=s))
        s += step
    return rec, book


def _report(mwb, tmp_path, at_s, **kw):
    return mwb.build_report(tmp_path, as_of=OPEN + dt.timedelta(seconds=at_s),
                            sessions=1, symbol="TSLA", **kw)


def test_a_median_of_twelve_cycles_was_reported_as_a_finding(mwb, tmp_path):
    _record(tmp_path, 330, 330 + 11 * 60)
    rep = _report(mwb, tmp_path, 330 + 12 * 60)
    b1 = rep["M-B1"]
    assert b1["n"] == 12
    assert b1["status"].startswith("insufficient")
    assert "median" not in b1 and "p90" not in b1
    assert b1["verdict"] == "not assessed"


def test_the_drive_bar_age_was_measured_from_the_bar_close_not_its_open(mwb, tmp_path):
    # a cycle 30 s past the minute sees the minute before last as its newest
    # final bar, opened 90 s ago: 1.5 minutes from the OPEN (0.5 from the close)
    _record(tmp_path, 30, 30 + 39 * 60)
    rep = _report(mwb, tmp_path, 30 + 40 * 60)
    b1 = rep["M-B1"]
    assert b1["n"] >= 30 and b1["status"] == "ok"
    assert b1["median"] == pytest.approx(1.5)
    assert b1["verdict"] == "PASS"
    assert rep["M-B2"]["status"] in ("ok",) or rep["M-B2"]["n"] < 30


def test_cycles_outside_the_drive_window_counted_as_drive_readings(mwb, tmp_path):
    _record(tmp_path, 30, 30 + 39 * 60)
    rep = _report(mwb, tmp_path, 30 + 40 * 60, window_min=10)
    assert rep["M-B1"]["n"] <= 10


def test_a_slow_feed_passed_the_bar_age_gate(mwb, tmp_path):
    # the tape stops early, so the newest final bar grows older every cycle
    reader = _Reader(minutes=8)                    # the tape stops at 09:38
    _record(tmp_path, 30, 30 + 39 * 60, reader=reader)
    rep = _report(mwb, tmp_path, 30 + 40 * 60)
    assert rep["M-B1"]["status"] == "ok"
    assert rep["M-B1"]["p90"] > mwb.M_B1_P90_MAX_MIN
    assert rep["M-B1"]["verdict"] == "FAIL"


def test_a_served_minute_revised_after_the_fact_was_reported_as_a_clean_tape(mwb, tmp_path):
    reader = _Reader()
    last = 30
    revised = Bar(reader.bars[last].ts, 1.0, 2.0, 0.5, 9.99, 5555.0)
    reader.transform = lambda now, b: (revised if b.ts == reader.bars[last].ts
                                       and now >= OPEN + dt.timedelta(minutes=34) else b)
    _record(tmp_path, 30, 30 + 55 * 60, reader=reader)
    rep = _report(mwb, tmp_path, 30 + 56 * 60)
    b3 = rep["M-B3"]
    assert b3["served_then_revised"] == 1
    assert b3["verdict"] == "FAIL"
    assert b3["roll_latency_seconds"]["n"] == 1


def test_a_clean_tape_failed_the_zero_revision_bar(mwb, tmp_path):
    _record(tmp_path, 330, 330 + 20 * 60)
    b3 = _report(mwb, tmp_path, 330 + 21 * 60)["M-B3"]
    assert b3["served_then_revised"] == 0 and b3["verdict"] == "PASS"


def test_a_missing_minute_was_not_listed_as_a_hole(mwb, tmp_path):
    _record(tmp_path, 30, 30 + 60 * 60, reader=_Reader(minutes=80, missing=(20,)))
    rep = _report(mwb, tmp_path, 30 + 61 * 60)
    day = rep["M-B4"]["per_session"][DAY.isoformat()]
    assert "09:50" in day["holes"]
    assert day["share"] < 1.0
    assert rep["M-B4"]["verdict"] == "FAIL"
    withheld = rep["M-B4"]["withheld_buckets_at_last_cycle_of_each_day"][DAY.isoformat()]
    assert withheld["5m"] >= 1


def test_a_complete_session_was_reported_incomplete(mwb, tmp_path):
    _record(tmp_path, 30, 30 + 60 * 60)
    rep = _report(mwb, tmp_path, 30 + 62 * 60)
    assert rep["M-B4"]["verdict"] == "PASS"
    stamps = rep["M-B9"]["per_session"][DAY.isoformat()]
    assert stamps["first_bar_is_the_open"] is True
    assert stamps["first_bar_utc"] == "13:30Z"


def test_a_session_missing_its_opening_minute_was_reported_as_starting_at_the_open(
        mwb, tmp_path):
    _record(tmp_path, 30, 30 + 60 * 60, reader=_Reader(minutes=80, missing=(0,)))
    stamps = _report(mwb, tmp_path, 30 + 62 * 60)["M-B9"]["per_session"][DAY.isoformat()]
    assert stamps["first_bar_is_the_open"] is False
    assert stamps["first_bar_utc"] == "13:31Z"


def test_a_breaker_cycle_was_counted_as_a_request(mwb, tmp_path):
    rec = BarBook(tmp_path)
    reader = _Reader()
    book = WebullBarBook(reader, recorder=rec)
    book.refresh(OPEN + dt.timedelta(seconds=330))
    book.refresh(OPEN + dt.timedelta(seconds=390))
    reader.problem = "rate limited (HTTP 429); not asking again until 14:32:05 ET"
    for s in (450, 510, 570):
        book.refresh(OPEN + dt.timedelta(seconds=s))
    rep = _report(mwb, tmp_path, 700)
    b7 = rep["M-B7"]
    assert b7["requests_recorded"] == 2
    assert b7["max_requests_in_any_60s"] == 1
    assert b7["cycles_reporting_429"] == 3
    assert b7["breaker_openings"] == 1
    assert b7["verdict"] == "FAIL"                 # a 429 is a failure of the bar
    assert "not measured" in b7["call_p99_ms"]


def test_a_burst_of_requests_passed_the_rate_bar(mwb, tmp_path):
    rec = BarBook(tmp_path)
    for i in range(5):
        rec.record_serve(source="webull",
                         cycle_at=OPEN + dt.timedelta(seconds=400 + i * 5),
                         intervals={}, request={"asked": True,
                                                "requested_at": OPEN + dt.timedelta(
                                                    seconds=400 + i * 5),
                                                "problem": None})
    b7 = _report(mwb, tmp_path, 900)["M-B7"]
    assert b7["max_requests_in_any_60s"] == 5 and b7["verdict"] == "FAIL"


def test_the_vendor_comparison_was_blended_into_the_webull_series(mwb, tmp_path):
    rec = BarBook(tmp_path)
    five = []
    for k in range(40):
        ts = OPEN + dt.timedelta(minutes=5 * k)
        five.append(Bar(ts, 100, 101, 99, 100.0 + k, 1000.0))
    rec.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                          endpoint="api.example", delay_minutes=0.0, bars=five,
                          served_at=OPEN + dt.timedelta(hours=5))
    vendor = [Bar(b.ts, 100, 101, 99, b.close * (1 + 2e-4), 500.0) for b in five]
    rec.record_closed_bars(symbol="TSLA", interval="5m", source="stockanalysis",
                           bars=vendor, at=OPEN + dt.timedelta(hours=5))
    rep = mwb.build_report(tmp_path, as_of=OPEN + dt.timedelta(hours=6), sessions=1,
                           symbol="TSLA")
    diff = rep["M-B5"]["abs_close_difference_bp"]
    assert diff["status"] == "ok" and diff["median"] == pytest.approx(2.0, abs=0.01)
    assert rep["M-B5"]["volume_ratio_webull_over_vendor"]["median"] == pytest.approx(2.0)
    assert rep["M-B6"]["status"].startswith("insufficient")


def test_an_endpoint_and_delay_the_rows_carried_were_not_reported(mwb, tmp_path):
    _record(tmp_path, 330, 330 + 5 * 60)
    rows = _report(mwb, tmp_path, 330 + 6 * 60)["M-B10"]["rows_by_source_endpoint_delay"]
    assert {(r["source"], r["endpoint"], r["delay_minutes"]) for r in rows} \
        == {("webull", "api.example", 0.0)}


def test_the_ledger_was_opened_for_writing(mwb, tmp_path, monkeypatch):
    db = tmp_path / "ledger.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE decision (rationale TEXT)")
    con.execute("CREATE TABLE rejection (detail TEXT)")
    for i in range(20):
        con.execute("INSERT INTO decision VALUES (?)",
                    (f"drive up on a bar {3.0 + i / 10:.1f} minutes old",))
    for i in range(15):
        con.execute("INSERT INTO rejection VALUES (?)",
                    (f"the newest bar is {8 + i / 10:.1f} minutes old, past the limit",))
    con.execute("INSERT INTO rejection VALUES ('something else')")
    con.commit()
    con.close()
    before = (db.stat().st_size, db.stat().st_mtime_ns, db.read_bytes())
    opened: list[str] = []
    real_connect = sqlite3.connect

    def spy(target, *a, **k):
        opened.append(str(target))
        return real_connect(target, *a, **k)

    monkeypatch.setattr(mwb.sqlite3, "connect", spy)
    out = mwb.ledger_bar_ages(str(db))["before_stockanalysis_drive_bar_age"]
    assert opened and all("mode=ro" in u for u in opened), opened
    assert out["n"] == 35 and out["status"] == "ok"
    assert (db.stat().st_size, db.stat().st_mtime_ns, db.read_bytes()) == before
    text = _SCRIPT.read_text()
    assert "mode=ro" in text and "query_only" in text
    # and a ledger that is not there is an error, never a new empty file
    with pytest.raises(sqlite3.Error):
        mwb.ledger_bar_ages(str(tmp_path / "missing.sqlite3"))
    assert not (tmp_path / "missing.sqlite3").exists()


def test_the_measure_script_reached_a_network_or_a_trade_client(
        mwb, tmp_path, monkeypatch, capsys):
    """Behaviour, not spelling: run the whole report path with every way of
    opening a connection replaced by a recorder, and see that none is used.
    (Which modules the script may import is pinned in
    test_the_bar_modules_reached_past_their_contract.)"""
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
    _record(tmp_path, 330, 330 + 5 * 60)
    rc = mwb.main(["--data-dir", str(tmp_path), "--as-of",
                   (OPEN + dt.timedelta(seconds=800)).isoformat()])
    assert rc == 0 and json.loads(capsys.readouterr().out)["serve_lines"] > 0
    assert reached == []
    text = _SCRIPT.read_text()
    assert not re.search(r"execute\(\s*[\"'](?:INSERT|UPDATE|DELETE|DROP|CREATE|ALTER)",
                         text, re.I)


def test_an_empty_store_was_reported_as_a_result(mwb, tmp_path, capsys):
    rc = mwb.main(["--data-dir", str(tmp_path), "--as-of",
                   "2026-09-28T12:00:00-04:00"])
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["serve_lines"] == 0 and "nothing to conclude" in rep["conclusion"]
    assert rep["M-B1"]["status"].startswith("insufficient")
    assert not (tmp_path / "bars").exists()          # reading created nothing


def test_the_report_dropped_the_measurements_it_could_not_make(mwb, tmp_path):
    rep = _report(mwb, tmp_path, 3600)
    assert "not measured" in rep["M-B8"]["status"]
    assert "not measured" in rep["M-B11"]["status"]


def test_the_output_file_replaced_the_report_on_stdout(mwb, tmp_path, capsys):
    out = tmp_path / "report.json"
    rc = mwb.main(["--data-dir", str(tmp_path), "--as-of",
                   "2026-09-28T12:00:00-04:00", "--output", str(out)])
    assert rc == 0
    assert json.loads(out.read_text()) == json.loads(capsys.readouterr().out)
    assert mwb.main(["--data-dir", str(tmp_path), "--as-of", "2026-09-28T12:00:00"]) == 2
