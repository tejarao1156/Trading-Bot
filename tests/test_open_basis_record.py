"""OPEN-BASIS-RECORD: the vendor's open, recorded beside the bar open and acted on by nobody.

The opening drive measures its +/-0.30% move from the open of the Webull 09:30
one-minute bar. That is the FIRST PRINT of the minute, not the vendor's daily
open: on the four sessions where a second open exists the two differ by $0.11 to
$0.69 against a trigger of about $1.10, and on 1 Oct the first fire changed
minute and side (``docs/audit/research/open-basis-2026-10-13.md``). This group
only RECORDS the vendor's open (``stock_snapshot`` already fetched it every
cycle and threw it away). It changes no decision: the drive still measures from
the bar open, and ``test_recording_the_vendor_open_moved_the_drive`` pins that.

Every test is named after the mistake it guards and was mutation-proven.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import math
import pathlib
import re
from types import SimpleNamespace

import pytest

from tbot.app import _BarStage, _opening_drive_intents
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.webull_quotes import (
    OPEN_READING_MAX_AGE_S,
    OpenBasis,
    StockPrint,
    VendorOpen,
    WebullQuotes,
    open_basis,
    vendor_open_reading,
)
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level, SourceRegistry
from tbot.shadow_learning.compute.opening_drive import (
    OpeningDriveLog,
    official_open_price,
    read_drive,
)
from tests.legacy_chart_gate import (
    legacy_no_chart_gate,  # noqa: F401  (the drive reads no chart in this fixture)
)

DAY = dt.date(2026, 10, 1)          # a Thursday: the session whose first fire changed side
MONDAY = dt.date(2026, 10, 5)       # the session the premarket probe was taken on


def et(h: int, m: int, s: float = 0.0, day: dt.date = DAY) -> dt.datetime:
    sec = int(s)
    return dt.datetime(day.year, day.month, day.day, h, m, sec,
                       round((s - sec) * 1_000_000), tzinfo=ET)


def ms(moment: dt.datetime) -> int:
    return round(moment.timestamp() * 1000)


def same_instant(a: dt.datetime | None, b: dt.datetime) -> bool:
    """Equal to the millisecond: the venue stamps in epoch milliseconds."""
    return a is not None and abs((a - b).total_seconds()) < 0.001


class _Resp:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


class _Market:
    """The SDK's market-data client: one equity snapshot row, and the bars."""

    def __init__(self, row=None, bars=None, snapshot_exc=None):
        self.row, self.bars, self.snapshot_exc = row, bars, snapshot_exc
        self.snapshots: list[tuple] = []

    def get_snapshot(self, symbols, category, **kw):
        self.snapshots.append((tuple(symbols), category))
        if self.snapshot_exc is not None:
            raise self.snapshot_exc
        return _Resp([self.row])

    def get_batch_history_bar(self, *args, **kwargs):
        return self.bars


def snapshot_row(*, open_="356.8100", last_trade=None, quote=None,
                 price="357.9900", symbol="TSLA") -> dict:
    """A stock snapshot row shaped like the recorded 5 Oct 04:06 probe."""
    row = {"symbol": symbol, "price": price, "open": open_, "high": "374.6000",
           "low": "359.4110", "close": "370.5900", "pre_close": "354.110000",
           "bid": "357.9800", "ask": "358.0000", "bid_size": "3", "ask_size": "4",
           "trade_status": "TRD"}
    if last_trade is not None:
        row["last_trade_time"] = ms(last_trade)
    if quote is not None:
        row["quote_time"] = ms(quote)
    return row


def reader_with(row, *, wall: dt.datetime, bars=None) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _Market(row, bars)
    q._wall_clock = lambda: wall.astimezone(dt.UTC)
    return q


def bars_body(day: dt.date, *, first_open: float, flat: float) -> dict:
    """390 one-minute regular-session bars. The 09:30 bar opens at ``first_open``
    (its first print), every other minute is flat at ``flat``."""
    rows = []
    for i in range(390):
        ts = (dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
              + dt.timedelta(minutes=i)).astimezone(dt.UTC)
        o = first_open if i == 0 else flat
        rows.append({"time": ts.strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
                     "open": f"{o}", "high": f"{max(o, flat)}",
                     "low": f"{min(o, flat)}", "close": f"{flat}",
                     "volume": "100", "trading_session": "RTH"})
    rows.reverse()
    return {"result": [{"symbol": "TSLA", "delay_minutes": 0, "result": rows}]}


@pytest.fixture()
def logs():
    """Records on the ``tbot`` logger (``build`` strips the root handlers, and
    with them pytest's caplog)."""
    records: list[logging.LogRecord] = []

    class H(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger("tbot")
    handler, old = H(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(old)


def lines(records, needle: str) -> list[str]:
    return [r.getMessage() for r in records if needle in r.getMessage()]


def stage_over(tmp_path, reader, mode="on") -> _BarStage:
    stage = _BarStage(mode, symbol="TSLA", data_dir=tmp_path,
                      registry=SourceRegistry())
    stage.attach(reader)
    return stage


def run_drive(stage, tmp_path, *, at, series=None, correction_spot=None):
    cfg = load_config({}) | {"opening_drive_end_min": 28.0, "dry_run": True}
    state = SimpleNamespace(venue_status=None, intraday=series,
                            opening_drive=None, calibration=None)
    result = CycleResult(at=at.astimezone(ET), level=Level.L4_FULL, market_open=True)
    _opening_drive_intents(
        SimpleNamespace(correction_spot=correction_spot), result, config=cfg,
        state=state, drive_log=OpeningDriveLog(path=tmp_path / "drive.json"),
        surface=None, asof=DAY, view=None, bar_stage=stage)
    return state.opening_drive


def readable_print(*, open_=356.81, last_trade=None):
    return StockPrint(price=357.99, bid=357.98, ask=358.0,
                      quote_time=None, open=open_,
                      regular_trade_at=(last_trade or et(9, 31, 7)).astimezone(dt.UTC))


# ----------------------------------------------------------- the stale open
def test_the_snapshot_open_was_yesterdays_before_the_first_print():
    """5 Oct 04:06 ET, the recorded probe row: ``open 360.0800`` is 2 Oct's open
    (``last_trade_time`` is 2 Oct 16:00:00.699). The reader must carry it AND
    refuse to call it today's, at 04:06, at 09:20 and at 09:31 while the venue has
    still printed nothing regular today. Taking the field at face value measured
    the drive $8.58 away from the day's open."""
    at = et(4, 6, 20, MONDAY)
    row = snapshot_row(open_="360.0800", price="371.4437",
                       last_trade=et(16, 0, 0.699, dt.date(2026, 10, 2)),
                       quote=et(4, 5, 55.823, MONDAY))
    q = reader_with(row, wall=at)
    got = q.stock_snapshot("TSLA")
    assert got is not None
    assert got.open == pytest.approx(360.08), "the open the venue sent was dropped"
    assert same_instant(got.regular_trade_at,
                        et(16, 0, 0.699, dt.date(2026, 10, 2)))
    assert got.regular_trade_at.tzinfo is not None

    reading = q.vendor_open("TSLA", at=at)
    assert reading.price is None and not reading.readable
    assert "2026-10-02" in reading.reason and "2026-10-05" in reading.reason, reading.reason

    # The same snapshot, judged later in the morning, is still yesterday's.
    for hh, mm in ((9, 20), (9, 31)):
        later = et(hh, mm, 0, MONDAY)
        q._wall_clock = lambda later=later: later.astimezone(dt.UTC)
        got = q.stock_snapshot("TSLA")
        verdict = q.vendor_open("TSLA", at=later)
        assert verdict.price is None, (hh, mm, verdict)
        assert got is not None and got.open == pytest.approx(360.08)


def test_the_snapshot_open_after_the_first_print_is_todays():
    """The other half: once a regular trade of THIS session is stamped at or
    after 09:30:00 ET the same field is today's open, and carries its basis."""
    at = et(9, 31, 20, MONDAY)
    row = snapshot_row(open_="368.6600", last_trade=et(9, 31, 12.4, MONDAY),
                       quote=et(9, 31, 12.9, MONDAY))
    q = reader_with(row, wall=at)
    assert q.stock_snapshot("TSLA") is not None
    reading = q.vendor_open("TSLA", at=at)
    assert reading.readable and reading.reason is None
    assert reading.price == pytest.approx(368.66)
    assert reading.basis and "09:31:12" in reading.basis
    assert same_instant(reading.regular_trade_at, et(9, 31, 12.4, MONDAY))
    assert reading.observed_at == at.astimezone(dt.UTC)
    assert reading.source == "webull stock snapshot"


def test_the_open_was_called_todays_before_the_session_opened():
    """A regular-session trade dated today but stamped before 09:30:00 cannot be
    the print the open field reports. At or after 09:30:00.000 it can."""
    at = et(9, 31, 0)
    before = vendor_open_reading(readable_print(last_trade=et(9, 29, 59, DAY)
                                                .replace(microsecond=999_000)),
                                 at=at, observed_at=at)
    assert before.price is None and "09:30" in before.reason, before
    on_the_bell = vendor_open_reading(readable_print(last_trade=et(9, 30, 0)),
                                      at=at, observed_at=at)
    assert on_the_bell.price == pytest.approx(356.81), on_the_bell


def test_a_future_dated_regular_trade_was_read_as_todays():
    """A last-trade stamp dated AFTER the decision's market date (a vendor or
    machine clock fault) is not today's either: 'at or after 09:30 today' is a
    window with a date on both sides, not a bare time comparison."""
    at = et(9, 40, 0)
    tomorrow = vendor_open_reading(
        readable_print(last_trade=et(9, 41, 0, dt.date(2026, 10, 2))),
        at=at, observed_at=at)
    assert tomorrow.price is None and "2026-10-02" in tomorrow.reason, tomorrow


def test_the_vendor_open_was_judged_on_the_utc_day():
    """CLAUDE.md section 1. At 21:34 ET the UTC date is already tomorrow: the
    last regular trade (16:00:00 ET today) must still be 'today', judged on the
    market's date, never the UTC one."""
    at = et(21, 34, 0, MONDAY)
    assert at.astimezone(dt.UTC).date() != MONDAY      # the trap is armed
    reading = vendor_open_reading(
        readable_print(last_trade=et(16, 0, 0.2, MONDAY)), at=at, observed_at=at)
    assert reading.price == pytest.approx(356.81), reading


def test_a_closed_market_day_read_an_open():
    """No session on Saturday or on 3 Jul 2026 (a full closure): there is no
    'today's open', whatever the field and the trade stamp say."""
    for day in (dt.date(2026, 10, 3), dt.date(2026, 7, 3)):
        assert session_for(day) is None
        at = et(10, 0, 0, day)
        reading = vendor_open_reading(
            readable_print(last_trade=et(9, 45, 0, day)), at=at, observed_at=at)
        assert reading.price is None and "closed" in reading.reason, (day, reading)


def test_an_absent_or_unreadable_open_was_read_as_a_zero_open():
    """Unknown is not zero (CLAUDE.md section 2). An open the vendor did not send,
    sent empty, sent as 0, negative, NaN or text must be 'unreadable', never a
    0.0 price that makes every move infinite."""
    at = et(9, 40, 0)
    trade = et(9, 39, 41)
    for value in (None, "", "0", "0.0000", "-3.5", "nan", "inf", "abc"):
        row = snapshot_row(open_=value, last_trade=trade, quote=trade)
        if value is None:
            del row["open"]
        q = reader_with(row, wall=at)
        assert q.stock_snapshot("TSLA") is not None
        reading = q.vendor_open("TSLA", at=at)
        assert reading.price is None, (value, reading)
        assert reading.reason, (value, "an unreadable open carried no reason")
        assert reading.price != 0.0


def test_an_absent_regular_trade_time_was_assumed_to_be_today():
    """With no stamp for the last regular trade the open cannot be shown to be
    today's. Absent, empty and zero-epoch are all 'unreadable' (never 1970)."""
    at = et(9, 40, 0)
    for value in (None, "", 0):
        row = snapshot_row(last_trade=None, quote=et(9, 39, 50))
        if value is not None:
            row["last_trade_time"] = value
        q = reader_with(row, wall=at)
        got = q.stock_snapshot("TSLA")
        assert got is not None and got.regular_trade_at is None, value
        reading = q.vendor_open("TSLA", at=at)
        assert reading.price is None and "regular" in reading.reason, (value, reading)


def test_a_stale_snapshot_was_read_as_this_cycles():
    """The reader keeps the last print it read. If the stock endpoint has failed
    for longer than the chain builder's own five minutes (breaker open), that
    print must read as 'unreadable, N s old' rather than pass as this cycle's."""
    seen = et(9, 40, 0)
    q = reader_with(snapshot_row(last_trade=et(9, 39, 41)), wall=seen)
    assert q.stock_snapshot("TSLA") is not None
    fresh = q.vendor_open("TSLA", at=seen + dt.timedelta(seconds=30))
    assert fresh.readable
    old = q.vendor_open("TSLA", at=seen + dt.timedelta(seconds=OPEN_READING_MAX_AGE_S + 1))
    assert old.price is None and "old" in old.reason, old
    assert old.observed_at == seen.astimezone(dt.UTC), "the age of the read was lost"


def test_a_vendor_open_for_another_symbol_was_read_as_this_ones():
    at = et(9, 40, 0)
    q = reader_with(snapshot_row(symbol="NVDA", last_trade=et(9, 39, 41)), wall=at)
    assert q.stock_snapshot("NVDA") is not None
    assert q.vendor_open("NVDA", at=at).readable
    other = q.vendor_open("TSLA", at=at)
    assert other.price is None and "no stock snapshot" in other.reason, other
    assert q.vendor_open("", at=at).price is None


def test_a_failing_snapshot_erased_the_last_good_open_or_raised(tmp_path):
    """A failed read leaves the earlier print (with its age) and never raises."""
    at = et(9, 40, 0)
    q = reader_with(snapshot_row(last_trade=et(9, 39, 41)), wall=at)
    assert q.stock_snapshot("TSLA") is not None
    q._market_api = _Market(snapshot_exc=RuntimeError("vendor down"))
    assert q.stock_snapshot("TSLA") is None
    kept = q.vendor_open("TSLA", at=at + dt.timedelta(seconds=20))
    assert kept.readable and kept.price == pytest.approx(356.81)


def test_a_naive_decision_clock_raised_out_of_the_cycle():
    naive = dt.datetime(2026, 10, 1, 9, 40)
    reading = vendor_open_reading(readable_print(), at=naive)
    assert reading.price is None and "timezone" in reading.reason
    assert vendor_open_reading(None, at=et(9, 40)).price is None
    q = WebullQuotes(app_key="k", app_secret="s")
    assert q.vendor_open("TSLA", at=naive).price is None      # never raises
    junk = StockPrint(price=1.0, bid=None, ask=None, quote_time=None,
                      open="x", regular_trade_at="y")          # type: ignore[arg-type]
    assert vendor_open_reading(junk, at=et(9, 40)).price is None


# --------------------------------------------------------------- the record
def test_the_first_print_of_the_minute_was_taken_for_the_official_open():
    """1 Oct 2026: the 09:30 bar opened at 356.12, the vendor's daily open is
    356.81. The record must keep BOTH, say which one the drive measures from, and
    never label the bar open as the vendor's open or as an auction print. The
    gap is -$0.69, 65% of the 0.30% trigger."""
    vendor = readable_print(open_=356.81)
    at = et(9, 48, 40)
    reading = vendor_open_reading(vendor, at=at, observed_at=at)
    rec = open_basis(at=at, bar_open=356.12, bar_source="webull 1m bar",
                     vendor=reading, threshold=0.003)
    assert isinstance(rec, OpenBasis)
    assert rec.difference == pytest.approx(-0.69)
    assert rec.trigger == pytest.approx(0.003 * 356.12)
    assert rec.share_of_trigger == pytest.approx(-0.69 / (0.003 * 356.12))
    assert abs(rec.share_of_trigger) == pytest.approx(0.646, abs=0.001)

    text = rec.line()
    data = rec.as_dict()
    labels = " ".join([text, json.dumps(data)]).lower()
    assert "auction" not in labels and "official" not in labels, labels
    assert "first print" in labels, "the bar open was not named for what it is"
    assert "vendor_open=356.8100" in text and "bar_open=356.1200" in text
    assert "drive_reference=bar_open" in text, (
        "the record must say which open the drive measures from")
    assert data["bar_open"] == pytest.approx(356.12)
    assert data["vendor_open"] == pytest.approx(356.81)
    assert data["bar_open_at"] == "2026-10-01T09:30:00-04:00"
    assert data["bar_source"].startswith("webull 1m bar")
    assert data["vendor_source"] == "webull stock snapshot"
    assert data["vendor_regular_trade_at"] and data["vendor_observed_at"]
    json.dumps(data)                                    # serialisable as logged


def test_the_drive_docstring_called_the_bar_open_the_opening_print():
    """``official_open_price`` carried the sentence that the 09:30 bar's open IS
    the opening print. The recorded data refutes it (4 sessions of 4); a docstring
    that says so tells the next reader to trust a basis the repository has
    measured as wrong by up to 65% of the trigger."""
    from tbot.shadow_learning.compute import opening_drive

    doc = (official_open_price.__doc__ or "").lower()
    assert "auction" not in doc, "the docstring still calls the bar open the auction print"
    assert "first print" in doc, "the docstring does not say what the bar open is"
    source = pathlib.Path(opening_drive.__file__).read_text().lower()
    assert not re.search(r"bar's open is the (opening )?auction", source)


def test_an_unreadable_vendor_open_erased_the_bar_open_from_the_record():
    """When the vendor open cannot be read the record still carries the bar open
    and the trigger, says why the other half is missing, and leaves the
    difference unknown (never zero)."""
    at = et(9, 40, 0)
    vendor = vendor_open_reading(None, at=at)
    rec = open_basis(at=at, bar_open=356.12, bar_source="webull 1m bar",
                     vendor=vendor, threshold=0.003)
    assert rec.difference is None and rec.share_of_trigger is None
    assert rec.trigger == pytest.approx(1.06836)
    text = rec.line()
    assert "bar_open=356.1200" in text
    assert "vendor_open=unreadable" in text and "vendor_why=" in text
    assert "diff=unknown" in text and "share=unknown" in text
    assert "diff=0" not in text and "share=0" not in text
    # And an absent bar open (no 09:30 bar) is unknown, not zero, both ways.
    none = open_basis(at=at, bar_open=None, bar_source="webull 1m bar",
                      vendor=vendor, threshold=0.003)
    assert none.trigger is None and "bar_open=unknown" in none.line()
    assert "bar_ts=unknown" in none.line() and "share=unknown" in none.line()
    assert "bar_ts=09:30" in rec.line()
    for bad in (0.0, -1.0, math.nan):
        assert open_basis(at=at, bar_open=bad, bar_source="x", vendor=vendor,
                          threshold=0.003).bar_open is None


def test_the_trigger_was_typed_into_the_record():
    """The share is of the trigger the drive actually uses: the configured
    ``opening_drive_move_threshold`` times the bar open, never a typed 0.30%."""
    at = et(9, 48, 40)
    vendor = vendor_open_reading(readable_print(open_=356.81), at=at, observed_at=at)
    rec = open_basis(at=at, bar_open=356.12, bar_source="webull 1m bar",
                     vendor=vendor, threshold=0.0045)
    assert rec.trigger == pytest.approx(0.0045 * 356.12)
    assert rec.share_of_trigger == pytest.approx(-0.69 / (0.0045 * 356.12))


# ----------------------------------------------- writer -> cycle -> reader
def _cycle_fixture(tmp_path, *, first_open=356.12, vendor_open="356.8100",
                   last_trade=None, at=None):
    at = at or et(9, 49, 9)
    q = reader_with(
        snapshot_row(open_=vendor_open,
                     last_trade=last_trade or et(9, 48, 57.3),
                     quote=et(9, 48, 58)),
        wall=at + dt.timedelta(seconds=0.2),
        bars=bars_body(DAY, first_open=first_open, flat=357.60))
    stage = stage_over(tmp_path, q)
    stage.begin_cycle(at)
    stage.refresh(at)
    return q, stage, at


def test_the_official_open_the_snapshot_carries_reaches_the_drive_log(tmp_path, logs):
    """Writer, cycle, reader. The chain build's ``stock_snapshot`` reads the
    open; the stage reads it back at the drive's own clock; the drive-window log
    line carries both opens, the gap and its share of the trigger."""
    q, stage, at = _cycle_fixture(tmp_path)
    assert q.stock_snapshot("TSLA") is not None        # what the chain build does
    reading = run_drive(stage, tmp_path, at=at, correction_spot=357.99)
    assert reading is not None and reading.session_open == pytest.approx(356.12)

    out = lines(logs, "open_basis:")
    assert len(out) == 1, out
    line = out[0]
    assert "bar_open=356.1200" in line, line
    assert "vendor_open=356.8100" in line, line
    assert "diff=-0.6900" in line, line
    # the trigger the drive ACTUALLY uses (the shipped key times the bar open), never a typed
    # 0.30%: 0.0030 x 356.12 = 1.0684 (share -64.6%) until DRIVE-TRIGGER moved the key.
    trigger = load_config({})["opening_drive_move_threshold"] * 356.12
    assert f"trigger={trigger:.4f}" in line, line
    assert f"share={-0.69 / trigger:.1%}" in line, line
    assert 'bar_src="webull 1m bar' in line, line
    assert "vendor_last_regular_trade=09:48:57" in line, line
    assert "drive_reference=bar_open" in line, line
    # The existing agreement line is still written, beside it.
    assert lines(logs, "webull_bars_agree:")


def test_the_log_line_called_yesterdays_open_todays(tmp_path, logs):
    """The end-to-end half of the stale-open trap: the venue has printed nothing
    regular today, so the open field is 2 Oct's. The drive-window line must say
    'unreadable' and name why, while still recording the bar open."""
    at = et(9, 31, 9, MONDAY)
    q = reader_with(
        snapshot_row(open_="360.0800", price="371.4437",
                     last_trade=et(16, 0, 0.699, dt.date(2026, 10, 2)),
                     quote=et(9, 31, 5, MONDAY)),
        wall=at + dt.timedelta(seconds=0.2),
        bars=bars_body(MONDAY, first_open=368.66, flat=368.9))
    stage = stage_over(tmp_path, q)
    stage.begin_cycle(at)
    stage.refresh(at)
    assert q.stock_snapshot("TSLA") is not None
    run_drive(stage, tmp_path, at=at)
    line = lines(logs, "open_basis:")[-1]
    assert "vendor_open=unreadable" in line, line
    assert "360.08" not in line.split("vendor_why=")[0], line
    assert "2026-10-02" in line and "bar_open=368.6600" in line, line
    assert "diff=unknown" in line, line


def test_the_stage_read_a_reader_that_cannot_report_an_open(tmp_path, logs):
    """A reader without ``vendor_open`` (a fake, an older reader) must produce
    'unreadable' on the line, never raise and never drop the agreement line."""
    from tests.test_webull_bars_wiring import FakeBarReader

    stage = stage_over(tmp_path, FakeBarReader(price=lambda day, i: 357.60), "shadow")
    at = et(9, 50, 9)
    stage.begin_cycle(at)
    stage.refresh(at)
    run_drive(stage, tmp_path, at=at, correction_spot=357.61)
    assert lines(logs, "webull_bars_agree:")
    line = lines(logs, "open_basis:")
    assert line and "vendor_open=unreadable" in line[-1], line


def test_a_failing_open_reader_stopped_the_agreement_line(tmp_path, logs):
    """The record is log-only and must never take the cycle, or the line beside
    it, down with it."""
    q, stage, at = _cycle_fixture(tmp_path)

    def boom(symbol, *, at):
        raise RuntimeError("the open reader blew up")

    q.vendor_open = boom
    reading = run_drive(stage, tmp_path, at=at, correction_spot=357.99)
    assert reading is not None
    assert lines(logs, "webull_bars_agree:")
    line = lines(logs, "open_basis:")
    assert line and "vendor_open=unreadable" in line[-1], line


def test_the_open_record_was_written_with_the_bars_off(tmp_path, logs):
    """``off`` is requirement zero: nothing new is asked, written or logged."""
    q, _, at = _cycle_fixture(tmp_path)
    stage = _BarStage("off", symbol="TSLA", data_dir=tmp_path)
    stage.attach(q)
    series = BarSeries("TSLA", "5m", [Bar(et(9, 30), 356.12, 357.0, 356.0, 356.5, 1e5)])
    run_drive(stage, tmp_path, at=at, series=series)
    assert lines(logs, "open_basis:") == []


def test_recording_the_vendor_open_moved_the_drive(tmp_path):
    """RECORD ONLY. With a vendor open that disagrees by $0.69 the drive reads
    exactly what it read without one: same open, same move, same fire."""
    q, stage, at = _cycle_fixture(tmp_path, vendor_open="356.8100")
    _, bare_stage, _ = _cycle_fixture(tmp_path / "bare", vendor_open="356.1200")
    assert q.stock_snapshot("TSLA") is not None
    with_open = run_drive(stage, tmp_path, at=at)
    quiet = run_drive(bare_stage, tmp_path / "bare", at=at)       # never snapshotted
    assert dataclasses.asdict(with_open) == dataclasses.asdict(quiet)
    assert with_open.session_open == pytest.approx(356.12)
    assert with_open.move == pytest.approx((357.60 - 356.12) / 356.12)
    assert with_open.fires and with_open.direction == "up"

    series = stage.trading_series("1m", at)
    cfg = load_config({}) | {"opening_drive_end_min": 28.0, "dry_run": True}
    session = session_for(DAY)
    assert official_open_price(series, session) == pytest.approx(356.12)
    base = read_drive(now=at, series=series, config=cfg, final_only=True, source="webull")
    assert base.session_open == pytest.approx(356.12)


# ------------------------------------------------------------ the wiring
def test_the_chain_build_wrote_the_open_on_a_reader_nobody_asked(tmp_path):
    """The writer is the chain builder's ``stock_snapshot`` call, on the SAME
    reader instance the bars stage reads back. Built through ``build`` with the
    chain armed, calling the registered fetcher populates what the stage reads."""
    from tbot.app import build

    at = et(9, 49, 9)
    q = reader_with(snapshot_row(last_trade=et(9, 48, 57)),
                    wall=at + dt.timedelta(seconds=0.3),
                    bars=bars_body(DAY, first_open=356.12, flat=357.60))
    q._instrument_api = SimpleNamespace(
        list_option_contracts=lambda **kw: _Resp({"instruments": []}))
    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
           "TBOT_WEBULL_CHAIN": "1", "TBOT_WEBULL_BARS": "on"}
    app = build(env, quotes_source=q)
    try:
        assert app.bar_stage._reader is q
        fetcher = dict(app.dashboard.chain_router.fetchers)["webull_chain"]
        assert q.vendor_open("TSLA", at=at).price is None          # nothing yet
        fetcher(at)                                                # a chain build
        assert q._market_api.snapshots, "the chain build never asked for the stock"
        reading = q.vendor_open("TSLA", at=at)
        assert reading.readable and reading.price == pytest.approx(356.81), reading
    finally:
        app.close()


def test_the_two_stock_print_shapes_drifted():
    """``webull_chain.StockPrint`` is the shape the builder is promised and
    ``webull_quotes.StockPrint`` is what the real reader returns. A field one has
    and the other lacks is a value that reaches the hand-off and is dropped."""
    from tbot.data import webull_chain

    quotes_fields = {f.name for f in dataclasses.fields(StockPrint)}
    assert quotes_fields == set(webull_chain.StockPrint.__slots__)
    chain_print = webull_chain.StockPrint(
        price=1.0, bid=None, ask=None, quote_time=None, open=2.0,
        regular_trade_at=et(9, 31).astimezone(dt.UTC))
    assert chain_print.open == 2.0
    with pytest.raises(ValueError):
        webull_chain.StockPrint(price=1.0, bid=None, ask=None, quote_time=None,
                                open=2.0, regular_trade_at=dt.datetime(2026, 10, 1, 9, 31))


def test_the_chain_book_changed_when_the_print_carried_an_open(tmp_path):
    """The builder takes the print's price and stamp and nothing else: a print
    carrying an open and a regular-trade time yields the same book as one
    without them (the hand-off is a record, never an input)."""
    from tbot.data.webull_chain import StockPrint as ChainPrint
    from tests.test_webull_chain_builder import (
        EXPIRY,
        NOW,
        FakeReader,
        VendorAnswer,
        _builder,
        _q,
        _raw,
    )

    # Five strikes, so the reference spot decides which are asked about: the
    # hot band is selected on it ("for selection only"), and an open used as
    # that reference moves the asked set long before it moves a book.
    strikes = (70.0, 85.0, 100.0, 115.0, 130.0)
    syms = [f"TSLA261020C{int(k * 1000):08d}" for k in strikes]

    def book(sub: str, **extra):
        stock = ChainPrint(price=100.0, bid=99.9, ask=100.1,
                           quote_time=NOW - dt.timedelta(seconds=1), **extra)
        answers = {s: VendorAnswer(
            _q(s, "TSLA", EXPIRY, "C", k, delta=0.50, iv=0.76),
            NOW - dt.timedelta(seconds=2)) for s, k in zip(syms, strikes, strict=True)}
        reader = FakeReader(listing_pages=[[_raw(s) for s in syms]],
                            answers=answers, stock=stock)
        built = _builder(reader, tmp_path / sub).fetch(NOW)
        return built, reader.snapshot_calls

    plain, plain_asked = book("plain")
    extra, extra_asked = book("extra", open=70.0,
                              regular_trade_at=NOW - dt.timedelta(seconds=30))
    assert plain is not None and extra is not None
    assert plain_asked, "the fixture asked the venue about nothing"
    assert plain_asked == extra_asked, (
        "the snapshot's open moved which contracts the builder asked about")
    assert dataclasses.asdict(plain) == dataclasses.asdict(extra)


def test_the_open_basis_has_a_name_in_its_module():
    """Guards the exported names the stage and the tests import."""
    from tbot.data import webull_quotes

    for name in ("VendorOpen", "OpenBasis", "vendor_open_reading", "open_basis",
                 "open_basis_from_reader", "OPEN_READING_MAX_AGE_S"):
        assert name in webull_quotes.__all__, name
    assert dataclasses.is_dataclass(VendorOpen) and dataclasses.is_dataclass(OpenBasis)
