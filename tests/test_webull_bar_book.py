"""The Webull bar book (design sections 4 and 5), against a fake reader.

The book is built against the section 2.4 contract through its own Protocol, so
these tests use a fake that returns a test-local dataclass with the five fields
the contract names. No network, no SDK, no import of the real reader's types.
Every test is named after the mistake it guards.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tbot.data.bars import Bar, BarSeries
from tbot.data.webull_bars import BAR_INTERVALS, WebullBarBook
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook

DAY = dt.date(2026, 9, 28)
OPEN = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET)
CLOSE = dt.datetime(2026, 9, 28, 16, 0, tzinfo=ET)
SRC = Path(__file__).resolve().parent.parent / "src" / "tbot" / "data" / "webull_bars.py"


def _bar(idx: int, day: dt.date = DAY, **over) -> Bar:
    ts = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) \
        + dt.timedelta(minutes=idx)
    fields = dict(ts=ts, open=100.0 + idx * 0.01, high=100.5 + idx * 0.01,
                  low=99.5 + idx * 0.01, close=100.25 + idx * 0.01,
                  volume=1000.0 + idx)
    fields.update(over)
    return Bar(**fields)


def _s(seconds: float) -> dt.datetime:
    """A cycle clock ``seconds`` after the 09:30 ET open."""
    return OPEN + dt.timedelta(seconds=seconds)


@dataclass
class FakeFetch:
    """The five fields of design 2.4, and nothing else."""
    series: BarSeries | None
    delay_minutes: float | None
    endpoint: str
    requested_at: dt.datetime
    count: int


class FakeReader:
    def __init__(self, minutes=390, *, endpoint="api.example", delay=0.0,
                 lag_s=0.2, day: dt.date = DAY) -> None:
        self.truth = {b.ts: b for b in (_bar(i, day) for i in range(minutes))}
        self.endpoint = endpoint
        self.delay: float | None = delay
        self.lag_s = lag_s
        self.calls: list[tuple[dt.datetime, int]] = []
        self.breaker: str | None = None
        self.fail = False
        self.raises = False
        self.transform = None            # callable(now, bar) -> bar
        self.extra: list[Bar] = []       # rows the vendor returns that it should not

    def bar_breaker_reason(self) -> str | None:
        return self.breaker

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        self.calls.append((now, count))
        if self.raises:
            raise RuntimeError("the reader blew up")
        if self.breaker or self.fail:
            return None
        one = dt.timedelta(minutes=1)
        bars = [b for b in self.truth.values() if b.ts + one <= now]
        bars.sort(key=lambda b: b.ts)
        bars = bars[-count:]
        if self.transform is not None:
            bars = [self.transform(now, b) for b in bars]
        bars = bars + list(self.extra)
        return FakeFetch(BarSeries(symbol, "1m", bars) if bars else None,
                         self.delay, self.endpoint,
                         now + dt.timedelta(seconds=self.lag_s), count)


def _run(book: WebullBarBook, first_s: float, last_s: float, step_s: float = 60.0):
    s = first_s
    while s <= last_s:
        book.refresh(_s(s))
        s += step_s


def _lines(bb: BarBook, source="webull", day=DAY) -> list[dict[str, Any]]:
    path = bb.path_for(source, day)
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def _ts_set(series) -> list[dt.datetime]:
    return [b.ts for b in series.bars]


# ---------------------------------------------------------------- finality
def test_a_minute_fetched_half_a_second_after_its_close_was_served_as_final(tmp_path):
    reader = FakeReader(lag_s=0.0)
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    first = _s(60.5)                       # minute 0 ended 0.5 s ago; E = +65 s
    book.refresh(first)
    assert book.trading_series("1m", first) is None
    assert book.trading_series("5m", first) is None
    second = _s(120.5)
    book.refresh(second)
    got = book.trading_series("1m", second)
    assert got is not None and _ts_set(got) == [OPEN]      # minute 1 is not final yet


def test_an_unchanged_refetch_did_not_confirm_the_held_minute(tmp_path):
    reader = FakeReader(lag_s=0.0)
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader, recorder=rec)
    book.refresh(_s(60.5))                         # held: requested before E = 65 s
    # counter-case: the next fetch fails, so the copy stays held past E
    reader.fail = True
    book.refresh(_s(200))
    assert book.trading_series("1m", _s(200)) is None
    # identical content, requested at or after E, makes it final
    reader.fail = False
    outcome = book.refresh(_s(260.5))
    assert outcome.newly_final >= 1
    got = book.trading_series("1m", _s(260.5))
    assert got is not None and _ts_set(got)[0] == OPEN
    # the re-confirmation wrote no second version of minute 0
    v0 = [r for r in _lines(rec) if r["kind"] == "version" and r["bar_ts"] == OPEN.isoformat()]
    assert len(v0) == 1


def test_a_series_was_judged_at_the_time_of_the_last_refresh_not_the_time_asked(tmp_path):
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    _run(book, 330, 630)
    now = _s(630)
    at_now = book.trading_series("1m", now)
    earlier = book.trading_series("1m", now - dt.timedelta(seconds=90))
    assert at_now is not None and earlier is not None
    assert len(earlier) < len(at_now)
    # and a later clock does not invent bars the tape never held
    later = book.trading_series("1m", now + dt.timedelta(minutes=30))
    assert _ts_set(later) == _ts_set(at_now)


def test_a_naive_clock_was_read_as_utc_by_the_bar_book(tmp_path):
    book = WebullBarBook(FakeReader(), recorder=BarBook(tmp_path))
    naive = dt.datetime(2026, 9, 28, 10, 0)
    with pytest.raises(ValueError):
        book.refresh(naive)
    with pytest.raises(ValueError):
        book.series("1m", naive)
    with pytest.raises(ValueError):
        book.trading_series("5m", naive)


def test_the_book_served_a_bar_that_the_replay_of_its_own_disk_would_not(tmp_path):
    reader = FakeReader()
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader, recorder=rec)
    seen: dict[dt.datetime, dict[str, list]] = {}
    for i, s in enumerate(range(300, 1800, 60)):
        # alternate phases: half the cycles land 0.5 s after a minute ends, so
        # the newest minute is fetched but not yet confirmed
        at = _s(s + (30.0 if i % 2 == 0 else 0.5))
        reader.fail = i % 4 == 2        # and every so often the confirming fetch fails
        book.refresh(at)
        seen[at] = {iv: [(b.ts, b.open, b.high, b.low, b.close, b.volume)
                         for b in book.series(iv, at).bars.bars]
                    for iv in ("1m", "3m", "5m", "10m")}
    assert list(seen.values())[-1]["5m"], "the run served no five-minute bars"
    for at, snapshot in seen.items():
        for interval, want in snapshot.items():
            got = rec.load_bars("TSLA", interval, "webull", as_of=at, sessions=1)
            assert [(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in got] == want, \
                (at, interval)


def test_a_final_line_was_stamped_with_a_clock_other_than_the_serving_cycle(tmp_path):
    reader = FakeReader()
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader, recorder=rec)
    _run(book, 330, 450)
    finals = [r for r in _lines(rec) if r["kind"] == "final"]
    assert finals
    cycles = {_s(s).isoformat() for s in range(330, 451, 60)}
    assert {r["final_at"] for r in finals} <= cycles
    for r in finals:
        assert r["confirmed_by"] >= r["final_at"]      # confirmed by this cycle's request


# ----------------------------------------------------------- cadence, rate
def test_one_cycle_asked_the_bars_endpoint_twice(tmp_path):
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    at = _s(600)
    book.refresh(at)
    assert len(reader.calls) == 1
    for interval in BAR_INTERVALS:                  # drive, regime, forecast, exits
        book.series(interval, at)
        book.trading_series(interval, at)
    book.refresh(at)                                # the same cycle, asked again
    assert len(reader.calls) == 1


def test_the_bar_request_slept_to_honour_a_rate_limit(tmp_path, monkeypatch):
    def no_sleep(*_a, **_k):
        raise AssertionError("the bar book slept")
    monkeypatch.setattr(time, "sleep", no_sleep)
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    reader.breaker = "rate limited (HTTP 429); not asking again until 14:32:05 ET"
    _run(book, 330, 450)
    reader.breaker = None
    reader.fail = True
    _run(book, 510, 630)
    tree = ast.parse(SRC.read_text())
    slept = [n for n in ast.walk(tree)
             if (isinstance(n, ast.Attribute) and n.attr == "sleep")
             or (isinstance(n, ast.Name) and n.id == "sleep")]
    imports_time = [n for n in ast.walk(tree)
                    if isinstance(n, ast.Import) and any(a.name == "time" for a in n.names)]
    assert not slept and not imports_time


def test_a_holiday_cycle_asked_the_bars_endpoint(tmp_path):
    for label, at in (
        ("a full closure", dt.datetime(2026, 7, 3, 12, 0, tzinfo=ET)),
        ("a Sunday", dt.datetime(2026, 9, 27, 12, 0, tzinfo=ET)),
        ("before the open", dt.datetime(2026, 9, 28, 9, 29, 59, tzinfo=ET)),
    ):
        reader = FakeReader()
        book = WebullBarBook(reader, recorder=BarBook(tmp_path))
        outcome = book.refresh(at)
        assert reader.calls == [], label
        assert outcome.asked is False, label


def test_the_closing_minute_was_never_refetched_after_the_bell(tmp_path):
    reader = FakeReader()
    last = _bar(389)
    revised = Bar(last.ts, last.open, last.high, last.low, last.close + 0.5, 1_883_882.0)

    def transform(now, b):
        # the closing auction lands inside the 15:59 bar after the bell
        return revised if b.ts == last.ts and now >= CLOSE + dt.timedelta(seconds=120) else b
    reader.transform = transform
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader, recorder=rec)
    start = (CLOSE - OPEN).total_seconds() - 210            # 15:56:30
    _run(book, start, start + 9 * 60)                        # through 16:05:30
    asked = [(at.astimezone(ET).strftime("%H:%M:%S"), n) for at, n in reader.calls]
    times = [t for t, _ in asked]
    assert "16:02:30" in times, asked                        # the finalisation ask
    assert not any(t > "16:02:30" for t in times), asked     # and nothing after it
    assert dict(asked)["16:02:30"] == 10
    # the revised minute is what the next session's chart reads
    final_read = book.trading_series("1m", CLOSE + dt.timedelta(minutes=5, seconds=30))
    assert final_read.latest.ts == last.ts and final_read.latest.close == revised.close
    five = book.trading_series("5m", CLOSE + dt.timedelta(minutes=5, seconds=30))
    assert five.latest.close == revised.close
    # the pre-auction copy was served earlier, and both are on disk
    closes = {r["c"] for r in _lines(rec) if r["kind"] == "version"
              and r["bar_ts"] == last.ts.isoformat()}
    assert closes == {last.close, revised.close}


def test_the_request_count_did_not_follow_the_gap_since_the_last_answer(tmp_path):
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    book.refresh(_s(330))
    book.refresh(_s(390))
    book.refresh(_s(390 + 25 * 60))
    counts = [n for _, n in reader.calls]
    assert counts == [1200, 10, 28]


def test_a_failed_cycle_advanced_the_request_window(tmp_path):
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    book.refresh(_s(330))
    reader.fail = True
    book.refresh(_s(390))                                    # no answer
    reader.fail = False
    book.refresh(_s(390 + 20 * 60))
    assert reader.calls[-1][1] == 24            # 21 minutes + 3 from the last ANSWER, not 23 from the failed try


# ---------------------------------------------------- provenance, no blending
def test_a_sandbox_delayed_series_reached_a_trading_consumer(tmp_path):
    for declared in (15.0, None):
        reader = FakeReader(delay=declared)
        rec = BarBook(tmp_path / str(declared))
        book = WebullBarBook(reader, recorder=rec)
        _run(book, 330, 1800)
        now = _s(1800)
        for interval in BAR_INTERVALS:
            assert book.trading_series(interval, now) is None, (declared, interval)
            ls = book.series(interval, now)
            assert ls.usable is False and ls.delay_minutes == declared
            assert ls.reason and ("delayed 15" in ls.reason or "no delay" in ls.reason)
        # recorded, under its own label; the real-time tier stays empty
        assert rec.path_for("webull-delayed", DAY).exists()
        assert not rec.path_for("webull", DAY).exists()
        assert rec.load_bars("TSLA", "1m", "webull", as_of=now, sessions=1) == []
    control = WebullBarBook(FakeReader(delay=0.0), recorder=BarBook(tmp_path / "ctl"))
    _run(control, 330, 1800)
    assert control.trading_series("5m", _s(1800)) is not None


def test_a_delay_that_was_not_a_number_read_as_real_time(tmp_path):
    for junk in (math.nan, -1.0, True, "0"):
        reader = FakeReader(delay=junk)
        book = WebullBarBook(reader)
        book.refresh(_s(600))
        assert book.trading_series("1m", _s(600)) is None, junk


def test_two_sources_were_blended_into_one_bar_series(tmp_path):
    rec = BarBook(tmp_path)
    sandbox_min = [_bar(i, close=50.0) for i in range(10)]
    rec.record_versions(symbol="TSLA", source="webull", endpoint="sandbox.example",
                        delay_minutes=0.0, bars=sandbox_min, first_seen=_s(700),
                        at=_s(700))
    for b in sandbox_min:
        rec.record_final(symbol="TSLA", source="webull", endpoint="sandbox.example",
                         delay_minutes=0.0, bar=b, final_at=_s(700),
                         confirmed_by=_s(700))
    reader = FakeReader(endpoint="prod.example")
    reader.truth = {ts: b for ts, b in reader.truth.items()
                    if ts >= OPEN + dt.timedelta(minutes=5)}
    book = WebullBarBook(reader, recorder=rec)
    at = _s(1500)
    book.refresh(at)
    ls = book.series("1m", at)
    assert ls.endpoint == "prod.example"
    got = ls.bars.bars
    assert got[0].ts == OPEN + dt.timedelta(minutes=5)          # 0-4 were sandbox only
    assert all(b.close != 50.0 for b in got)                    # 5-9 are prod's, not sandbox's
    assert book.excluded_copies == 5
    assert book.trading_series("5m", at) is not None


def test_the_labelled_series_did_not_carry_its_provenance(tmp_path):
    reader = FakeReader(endpoint="api.example", delay=0.0)
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    _run(book, 330, 1500)
    at = _s(1500)
    ls = book.series("5m", at)
    assert ls.source == "webull" and ls.endpoint == "api.example"
    assert ls.delay_minutes == 0.0 and ls.interval == "5m" and ls.usable
    assert ls.newest_final_ts == ls.bars.latest.ts
    assert ls.requested_at is not None and ls.requested_at.tzinfo is not None
    assert ls.bars.interval == "5m" and ls.bars.interval_s() == 300.0
    trading = book.trading_series("5m", at)
    assert trading is not None and trading.closed_only(at).bars == trading.bars
    assert trading.missed_bars(at) <= 1


# -------------------------------------------------------- failure, breaker
def test_a_bars_breaker_reason_was_reported_as_no_bars(tmp_path):
    reader = FakeReader()
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    reason = "rate limited (HTTP 429); not asking again until 14:32:05 ET"
    reader.breaker = reason
    out = book.refresh(_s(600))
    assert reader.calls == []                        # an open breaker is not asked
    assert out.asked and not out.answered and out.problem == reason
    assert book.last_problem == reason
    ls = book.series("5m", _s(600))
    assert ls.usable is False and ls.reason == reason
    # what it already holds is served with its true age; the reason is kept apart
    reader.breaker = None
    _run(book, 660, 1200)
    reader.breaker = reason
    book.refresh(_s(1260))
    assert book.trading_series("1m", _s(1260)) is not None
    assert book.last_problem == reason


def test_an_answer_with_no_bars_was_reported_as_an_unreachable_venue(tmp_path):
    reader = FakeReader(minutes=0)
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    out = book.refresh(_s(600))
    assert out.answered is True and out.problem and "no bars" in out.problem
    assert reader.calls != []


def test_a_reader_that_raised_stopped_the_cycle(tmp_path):
    reader = FakeReader()
    reader.raises = True
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    out = book.refresh(_s(600))                      # must not raise
    assert out.answered is False and out.problem
    assert book.trading_series("1m", _s(600)) is None


def test_a_bar_book_write_failure_stopped_the_bars_stage(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rec = BarBook(blocker)                            # every write will fail
    book = WebullBarBook(FakeReader(), recorder=rec)
    _run(book, 330, 900)
    assert rec.write_failures > 0
    assert book.trading_series("5m", _s(900)) is not None


def test_rows_the_calendar_or_the_clock_forbade_entered_the_tape(tmp_path):
    reader = FakeReader()
    naive = Bar(dt.datetime(2026, 9, 28, 13, 40), 1, 2, 1, 1, 1)
    premarket = Bar(dt.datetime(2026, 9, 28, 8, 0, tzinfo=ET), 1, 2, 1, 1, 1)
    holiday = Bar(dt.datetime(2026, 7, 3, 10, 0, tzinfo=ET), 1, 2, 1, 1, 1)
    no_close = Bar(_bar(3).ts, 1, 2, 1, math.nan, 1)
    forming = Bar(_s(600 - 30 + 30) - dt.timedelta(seconds=30), 1, 2, 1, 1, 1)
    reader.extra = [naive, premarket, holiday, no_close, forming]
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    at = _s(600)
    book.refresh(at)
    bars = book.series("1m", at).bars.bars
    assert all(OPEN <= b.ts < CLOSE for b in bars)
    assert len({b.ts for b in bars}) == len(bars)
    assert book.dropped_rows >= 4


# --------------------------------------------------------------- restart
def test_a_restart_lost_the_session_bars_and_the_chart_went_silent(tmp_path):
    reader = FakeReader()
    rec = BarBook(tmp_path)
    book = WebullBarBook(reader, recorder=rec)
    _run(book, 330, 2400)
    now = _s(2400)
    before = {i: [(b.ts, b.close) for b in book.series(i, now).bars.bars]
              for i in BAR_INTERVALS}
    assert before["5m"]
    # a restart: a new process, a new book, the same disk -- and a reader that
    # cannot answer yet
    dead = FakeReader()
    dead.fail = True
    reborn = WebullBarBook(dead, recorder=BarBook(tmp_path))
    reborn.refresh(now)
    for interval in BAR_INTERVALS:
        got = reborn.series(interval, now)
        assert got.usable, interval
        assert [(b.ts, b.close) for b in got.bars.bars] == before[interval], interval


def test_a_minute_held_at_the_restart_was_served_without_a_confirming_fetch(tmp_path):
    reader = FakeReader(lag_s=0.0)
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    book.refresh(_s(60.5))                                  # minute 0 fetched, held
    dead = FakeReader()
    dead.fail = True
    reborn = WebullBarBook(dead, recorder=BarBook(tmp_path))
    reborn.refresh(_s(900))
    assert reborn.trading_series("1m", _s(900)) is None     # held stays held
    dead.fail = False
    dead.lag_s = 0.0
    reborn.refresh(_s(960))
    assert reborn.trading_series("1m", _s(960)) is not None


def test_a_restart_rewrote_the_bars_it_already_had(tmp_path):
    rec = BarBook(tmp_path)
    book = WebullBarBook(FakeReader(), recorder=rec)
    _run(book, 330, 1200)
    counts = {k: sum(1 for r in _lines(rec) if r["kind"] == k)
              for k in ("version", "final", "aggregate")}
    reborn = WebullBarBook(FakeReader(), recorder=BarBook(tmp_path))
    reborn.refresh(_s(1170))                                # the last cycle clock again
    after = {k: sum(1 for r in _lines(rec) if r["kind"] == k)
             for k in ("version", "final", "aggregate")}
    assert after == counts


def test_the_tape_grew_past_five_sessions(tmp_path):
    reader = FakeReader(minutes=0)
    days = [dt.date(2026, 9, 17), dt.date(2026, 9, 18), dt.date(2026, 9, 21),
            dt.date(2026, 9, 22), dt.date(2026, 9, 23), dt.date(2026, 9, 24),
            dt.date(2026, 9, 25)]
    for d in days:
        b = _bar(5, d)
        reader.truth[b.ts] = b
    book = WebullBarBook(reader, recorder=BarBook(tmp_path))
    book.refresh(_s(600))
    got = book.series("1m", _s(600)).bars.bars
    assert sorted({b.ts.date() for b in got}) == days[-5:]


# ---------------------------------------------------- inert, no trade path
def test_the_bar_book_reached_past_its_own_contract():
    tree = ast.parse(SRC.read_text())
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    text = SRC.read_text()
    assert not any("webull_quotes" in m or m.startswith("webull") for m in imported), imported
    assert "TradeClient" not in text and "webull.trade" not in text
    assert "BarFetch" not in [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]


def test_a_measurement_reader_was_wired_to_a_trading_consumer():
    # load_versions returns held versions; load_bars is the replay read. The
    # live book reads its own seed through load_seed and nothing else.
    text = SRC.read_text()
    assert "load_versions(" not in text and "load_bars(" not in text
