"""WB-A: the Webull 1-minute stock-bars reader contract.

``docs/audit/DESIGN-webull-bars-2026-09-27.md`` section 2.4 pins what the bar
book (WB-B) is built against, and section 7.1 lists the tests. This file holds
them. The reader is INERT until WB-D wires it: nothing under ``src/`` calls
``stock_bars_fetch`` or ``bar_breaker_reason`` yet, and the new host switch
``TBOT_WEBULL_BARS`` is unset on every host. ``tests/test_webull_quotes_stock_
bars.py`` is not modified and stays green: that is the check that the
``stock_bars`` wrapper changed nothing.

It folds in EXV-3 (tracker #47), which merged its ``bars.py`` half at 820b8a9
(``BarSeries.closed_only`` no longer overflows; ``_finite_or_nan``). The half
that lives in ``webull_quotes.py`` is here: the implausible-stamp window, the
guarded session check and the non-finite volume. Nothing is built twice.

Every test is named after the mistake it guards and is mutation-proven:
reinstating the defect makes the named test fail.

No network. Every client is a fake.
"""

import copy
import datetime as dt
import json
import logging
import math
from pathlib import Path

import pytest

from tbot.data.bars import _finite_or_nan
from tbot.data.webull_quotes import (
    ARM_KEY,
    BREAKER_COOLDOWN_S,
    TBOT_WEBULL_CHAIN,
    BarFetch,
    WebullQuotes,
    _bar_from_row,
    _regular_session_bar,
    armed_for,
)
from tbot.market_calendar import ET, session_for

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures"
     / "webull_stock_bars_1m_recorded_2026-09-24.json").read_text())
_RECORDED = _FIXTURE["body"]
"""The recorded production response, verbatim content: five RTH bars,
19:55Z-19:59Z on 2026-09-24, group-level ``delay_minutes: 0``."""

_CLOSE = dt.datetime(2026, 9, 24, 20, 0, 0, tzinfo=dt.UTC)
"""The 16:00 ET close that day. Every recorded bar has closed by then."""

BARS_SWITCH = "TBOT_WEBULL_BARS"


def _iso(ts: dt.datetime) -> str:
    return ts.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def _row(ts: dt.datetime, close: float = 300.0, **extra) -> dict:
    return {"time": _iso(ts), "open": str(close), "high": str(close),
            "low": str(close), "close": str(close), "volume": "100",
            "trading_session": "RTH", **extra}


def _group(symbol: str, rows: list, **extra) -> dict:
    return {"symbol": symbol, "result": rows, **extra}


class _Market:
    """A fake SDK market client. Records exactly what was passed to it."""

    def __init__(self, body=None, *, exc: Exception | None = None,
                 on_call=None):
        self.body = body
        self.exc = exc
        self.on_call = on_call
        self.calls: list[tuple[tuple, dict]] = []

    def get_batch_history_bar(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.on_call is not None:
            self.on_call()
        if self.exc is not None:
            raise self.exc
        return self.body

    def get_history_bar(self, *a, **kw):  # pragma: no cover - guard
        raise AssertionError("the single-symbol bar path must never be asked")


def _reader(body=None, **kw) -> tuple[WebullQuotes, _Market]:
    q = WebullQuotes(app_key="k", app_secret="s")
    market = _Market(body, **kw)
    q._market_api = market
    return q, market


class _RateLimited(Exception):
    http_status = 429


# ----------------------------------------------------- EXV-3 V1: stamps
def test_an_implausible_bar_stamp_escaped_the_reader():
    """EXV-3 V1: three implausible vendor stamps used to escape ``stock_bars``
    as exceptions (``docs/audit/fix-EX-E-verify.md`` section 6): a stamp tagged
    ``RTH`` at 9999-12-31 (``OverflowError`` in ``closed_only``), an untagged
    stamp in 1500 (``ValueError`` from the calendar, a nonexistent DST time)
    and an untagged epoch of -62135596800000 (``OverflowError`` in
    ``astimezone``). Each must cost that one row, never the cycle, and a good
    row beside it must survive.
    """
    good = _row(_CLOSE - dt.timedelta(minutes=5), 301.0)
    year_9999 = _row(dt.datetime(9999, 12, 31, 23, 59, tzinfo=dt.UTC), 1.0)
    year_1500 = {"time": "1500-01-02T15:00:00.000+0000", "open": "1",
                 "high": "1", "low": "1", "close": "1", "volume": "1"}
    epoch_min = {"timestamp": -62135596800000, "open": "1", "high": "1",
                 "low": "1", "close": "1", "volume": "1"}
    q, _ = _reader([good, year_9999, year_1500, epoch_min])

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)          # must not raise

    assert fetch is not None and fetch.series is not None
    assert [b.close for b in fetch.series.bars] == [301.0], (
        "an implausible stamp survived, or took the good bar with it")
    # And the wrapper the rest of the code calls, on each one alone.
    for bad in (year_9999, year_1500, epoch_min):
        alone, _ = _reader([bad])
        assert alone.stock_bars("TSLA", now=_CLOSE) is None


def test_the_session_check_raised_on_a_stamp_the_calendar_cannot_place():
    """The per-row session check is guarded on its own, whatever the window
    upstream does: the year-1500 stamp raises ``ValueError`` and the minimum
    epoch raises ``OverflowError`` inside it (EXV-3 V1). Read as not regular
    session, never raised.
    """
    for row in (
        {"time": "1500-01-02T15:00:00.000+0000", "close": "1"},
        {"timestamp": -62135596800000, "close": "1"},
    ):
        bar = _bar_from_row({**row, "open": "1", "high": "1", "low": "1",
                             "volume": "1"})
        assert bar is not None, "the parser dropped it first; test proves nothing"
        assert _regular_session_bar(row, bar) is False


def test_a_bar_older_than_ten_sessions_voted():
    """EXV-3 V1: a stamp more than 10 SESSIONS back is dropped, counted on the
    exchange calendar, not in calendar days. From Thursday 2026-09-24, ten
    sessions back is Thursday 2026-09-10 (the 11th, 14th, 15th, 16th, 17th,
    18th, 21st, 22nd and 23rd sit between); its open is kept and the previous
    session's last minute is not. A calendar-day rule (10 days) would drop the
    kept one; ``no window at all`` would keep the dropped one.
    """
    ten_back = session_for(dt.date(2026, 9, 10))
    eleven_back = session_for(dt.date(2026, 9, 9))
    assert ten_back is not None and eleven_back is not None
    kept = _row(ten_back.open, 310.0)
    dropped = _row(eleven_back.close - dt.timedelta(minutes=1), 311.0)
    recent = _row(_CLOSE - dt.timedelta(minutes=3), 312.0)
    q, _ = _reader([kept, dropped, recent])

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

    assert fetch is not None and fetch.series is not None
    assert [b.close for b in fetch.series.bars] == [310.0, 312.0], (
        "the ten-session floor is wrong: "
        f"{[b.close for b in fetch.series.bars]}")


def test_a_weekend_shifted_the_ten_session_floor():
    """Sessions are counted from the latest session at or before ``now``, so a
    read on a Sunday floors at the same place as on the Friday. Counting from
    the calendar date alone would shift the floor by the two closed days and
    drop a bar that Friday's read keeps.
    """
    ten_back_from_friday = session_for(dt.date(2026, 9, 11))   # Fri 09-25 -10
    assert ten_back_from_friday is not None
    kept = _row(ten_back_from_friday.open, 320.0)
    sunday = dt.datetime(2026, 9, 27, 15, 0, tzinfo=dt.UTC)
    q, _ = _reader([kept])

    fetch = q.stock_bars_fetch("TSLA", now=sunday)

    assert fetch is not None and fetch.series is not None, (
        "a Sunday read shifted the floor by the weekend")
    assert fetch.series.bars[0].close == 320.0


def test_a_bar_stamped_in_the_future_was_served():
    """A bar stamped after ``now`` is not served (EXV-3 V1), and neither is the
    minute still forming.

    The reader has no ceiling check of its own, deliberately: its guarantee is
    that it hands the rows to ``BarSeries.closed_only(now)`` with the SAME
    ``now`` the caller gave. This test guards that wiring, so it fails when
    the call is dropped or fed a later clock, and it pins the boundary so a
    clock shifted by even a minute changes the answer. Stamps are bar OPENs:
    a bar has closed only once ``now`` reaches ``stamp + 60s``.
    """
    closed = _row(_CLOSE - dt.timedelta(minutes=2), 331.0)
    just_closed = _row(_CLOSE - dt.timedelta(minutes=1), 332.0)  # closes AT now
    forming = _row(_CLOSE - dt.timedelta(seconds=59), 333.0)
    at_now = _row(_CLOSE, 334.0)
    ahead = _row(_CLOSE + dt.timedelta(minutes=5), 330.0)
    far_ahead = _row(_CLOSE + dt.timedelta(days=1), 329.0)
    q, _ = _reader([ahead, far_ahead, at_now, forming, just_closed, closed])

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

    assert fetch is not None and fetch.series is not None
    assert [b.close for b in fetch.series.bars] == [331.0, 332.0], (
        "a forming or future-stamped bar was served, or a closed one lost")


def test_an_unexpected_row_error_escaped_the_bar_reader(monkeypatch, caplog):
    """A cycle never raises (CLAUDE.md section 6). Whatever else goes wrong
    while a body is being read, the reader answers "could not read" (``None``)
    and says so in the log; the exception does not reach the caller.
    """
    import tbot.data.webull_quotes as wq

    def boom(row):
        raise RuntimeError("a parser bug")

    monkeypatch.setattr(wq, "_bar_from_row", boom)
    q, _ = _reader(_RECORDED)

    with caplog.at_level(logging.WARNING):
        assert q.stock_bars_fetch("TSLA", now=_CLOSE) is None
        assert q.stock_bars("TSLA", now=_CLOSE) is None
    assert "RuntimeError" in caplog.text


# ------------------------------------------------------ EXV-3 V2: volume
def test_an_infinite_volume_was_kept_as_a_number():
    """EXV-3 V2: a vendor volume of ``"inf"`` parses through ``float()`` and
    used to survive as an infinite volume. It reads ``nan`` like a missing one
    (the shared ``_finite_or_nan`` from ``bars.py``), and the bar keeps its
    price: only the volume is unknown.
    """
    for raw in ("inf", "-inf", "Infinity", "NaN"):
        bar = _bar_from_row({"time": "2026-09-24T19:58:00.000+0000",
                             "open": "1", "high": "1", "low": "1",
                             "close": "1", "volume": raw})
        assert bar is not None, f"a {raw!r} volume dropped a good price"
        assert math.isnan(bar.volume), f"{raw!r} was kept as {bar.volume}"
    finite = _bar_from_row({"time": "2026-09-24T19:58:00.000+0000",
                            "open": "1", "high": "1", "low": "1",
                            "close": "1", "volume": "250"})
    assert finite is not None and finite.volume == 250.0
    assert math.isnan(_finite_or_nan(math.inf))     # the one shared rule


def test_the_infinite_volume_reached_the_series():
    """End to end: the reader's series never carries an infinite volume."""
    q, _ = _reader([{**_row(_CLOSE - dt.timedelta(minutes=2), 5.0),
                     "volume": "Infinity"}])

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

    assert fetch is not None and fetch.series is not None
    assert math.isnan(fetch.series.bars[0].volume)


# --------------------------------------------------------- the delay field
def _with_delay(value, symbol="TSLA", *, present=True):
    body = copy.deepcopy(_RECORDED)
    group = body["result"][0]
    group["symbol"] = symbol
    if present:
        group["delay_minutes"] = value
    else:
        group.pop("delay_minutes", None)
    return body


def test_a_fifteen_minute_delayed_bar_feed_was_labelled_real_time():
    """``delay_minutes: 15`` in the group is exposed on ``BarFetch``. The
    reader used to throw the field away, so a feed 15 minutes late (which is
    exactly ``MAX_MISSED_BARS`` five-minute bars, and would pass the regime's
    gate) looked identical to a real-time one. A declared 0 stays 0.
    """
    q, _ = _reader(_with_delay(15))
    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert fetch is not None
    assert fetch.delay_minutes == 15.0

    q0, _ = _reader(_with_delay(0))
    zero = q0.stock_bars_fetch("TSLA", now=_CLOSE)
    assert zero is not None and zero.delay_minutes == 0.0
    assert zero.delay_minutes is not None

    qs, _ = _reader(_with_delay("15"))          # Webull sends strings often
    text = qs.stock_bars_fetch("TSLA", now=_CLOSE)
    assert text is not None and text.delay_minutes == 15.0


def test_a_missing_delay_field_was_read_as_real_time():
    """Absent, non-numeric, non-finite or negative is ``None``, never ``0``
    (CLAUDE.md section 2, unknown is not zero). A default of 0 would let a
    feed that says nothing pass as real time.
    """
    absent = _with_delay(None, present=False)
    q, _ = _reader(absent)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert f is not None and f.delay_minutes is None
    assert f.series is not None, "the series is still served; only the label"

    for junk in (None, "", "fast", "nan", "inf", float("nan"), float("inf"),
                 -5, "-1", True, [], {}, [15]):
        q, _ = _reader(_with_delay(junk))
        f = q.stock_bars_fetch("TSLA", now=_CLOSE)
        assert f is not None
        assert f.delay_minutes is None, (
            f"{junk!r} was read as a delay of {f.delay_minutes!r}")

    flat = [_row(_CLOSE - dt.timedelta(minutes=2))]        # no group at all
    q, _ = _reader(flat)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert f is not None and f.delay_minutes is None

    # The flat shape has no group, so a stray field on a bar row is not a
    # group's declaration and is not read as one.
    flat_with_field = [_row(_CLOSE - dt.timedelta(minutes=2),
                            delay_minutes=0)]
    q, _ = _reader(flat_with_field)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert f is not None and f.series is not None
    assert f.delay_minutes is None


def test_the_delay_was_read_from_another_symbols_group():
    """A two-group body: the delay comes from the matched group only. Reading
    the first group's, or the last's, labels TSLA's bars with AAPL's feed.
    """
    rows = _RECORDED["result"][0]["result"]
    other_first = {"result": [
        _group("AAPL", rows, delay_minutes=15),
        _group("TSLA", rows, delay_minutes=0),
    ]}
    other_last = {"result": [
        _group("TSLA", rows, delay_minutes=0),
        _group("AAPL", rows, delay_minutes=15),
    ]}
    for body in (other_first, other_last):
        q, _ = _reader(body)
        f = q.stock_bars_fetch("TSLA", now=_CLOSE)
        assert f is not None and f.delay_minutes == 0.0, (
            f"delay came from the wrong group: {f and f.delay_minutes}")

    # The matched group says nothing; the other one does. Still unknown.
    silent = {"result": [_group("AAPL", rows, delay_minutes=15),
                         _group("TSLA", rows)]}
    q, _ = _reader(silent)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert f is not None and f.delay_minutes is None

    # No group names this symbol and there are several: no rows, no delay.
    nobody = {"result": [_group("AAPL", rows, delay_minutes=15),
                         _group("MSFT", rows, delay_minutes=0)]}
    q, _ = _reader(nobody)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert f is not None and f.series is None and f.delay_minutes is None


# ------------------------------------------------------------ requested_at
def test_the_bar_request_was_stamped_after_the_response_arrived():
    """``requested_at`` is read immediately BEFORE the request. The vendor's
    snapshot is taken after the request is sent, so stamping it after the
    response would err toward "already final" (design 4.1). A fake client
    advances the wall clock during the call to prove the order.
    """
    clock = {"now": dt.datetime(2026, 9, 24, 19, 59, 58, tzinfo=dt.UTC)}
    q, market = _reader(_RECORDED, on_call=lambda: clock.update(
        now=clock["now"] + dt.timedelta(seconds=2)))
    q._wall_clock = lambda: clock["now"]
    before = clock["now"]

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

    assert len(market.calls) == 1
    assert fetch is not None
    assert fetch.requested_at == before, (
        f"requested_at {fetch.requested_at} is not the pre-call {before}")
    assert fetch.requested_at.tzinfo is not None
    assert fetch.requested_at.utcoffset() == dt.timedelta(0)


def test_the_request_time_kept_the_clocks_own_zone():
    """``requested_at`` is aware UTC whatever zone the wall clock speaks. A
    clock reading 15:59:58 Eastern is the instant 19:59:58Z; leaving it in
    Eastern would still compare equal, so the zone itself is asserted: the
    bar book stores and orders these as UTC and must never see an offset.
    """
    et_clock = dt.datetime(2026, 9, 24, 15, 59, 58, tzinfo=ET)
    q, _ = _reader(_RECORDED)
    q._wall_clock = lambda: et_clock

    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

    assert fetch is not None
    assert fetch.requested_at == dt.datetime(2026, 9, 24, 19, 59, 58,
                                             tzinfo=dt.UTC)
    assert fetch.requested_at.tzinfo is dt.UTC, (
        f"requested_at kept the clock's zone {fetch.requested_at.tzinfo!r}")


def test_the_fetch_reported_a_host_that_was_not_the_one_asked():
    """``BarFetch.endpoint`` is the host THIS reader dialled, not a constant:
    the bar book records provenance from it, and a reader on a different
    endpoint would otherwise be logged as the default host.
    """
    for host in ("data.example.test", "other-data.example.test"):
        q = WebullQuotes(app_key="k", app_secret="s", endpoint=host)
        q._market_api = _Market(_RECORDED)

        fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)

        assert fetch is not None and fetch.endpoint == host
    default, _ = _reader(_RECORDED)
    d = default.stock_bars_fetch("TSLA", now=_CLOSE)
    assert d is not None and d.endpoint == default._endpoint
    assert d.endpoint != "data.example.test"


# ------------------------------------------------------ what "empty" means
def test_an_empty_bar_answer_was_reported_as_an_unreachable_venue():
    """"Asked and got nothing" is not "could not ask". A readable body with no
    surviving row is ``BarFetch(series=None)``; only a request that could not
    be made or read is ``None`` (design 2.4).
    """
    empty = {"result": [_group("TSLA", [], delay_minutes=0)]}
    q, _ = _reader(empty)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert isinstance(f, BarFetch)
    assert f.series is None
    assert f.delay_minutes == 0.0
    assert f.endpoint == q._endpoint
    assert f.count == 200

    only_premarket = {"result": [_group("TSLA", [
        {**_row(_CLOSE - dt.timedelta(hours=5)), "trading_session": "PRE"},
    ])]}
    q, _ = _reader(only_premarket)
    f = q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert isinstance(f, BarFetch) and f.series is None

    # The wrapper keeps its own contract: no series is None.
    assert q.stock_bars("TSLA", now=_CLOSE) is None


def test_a_failed_request_was_reported_as_an_empty_answer():
    """The four ways of not reading an answer are all ``None``: empty symbol,
    open breaker, exception, unreadable body. None of them touches the network
    more than once, and the breaker's counters move exactly as before.
    """
    q, market = _reader(_RECORDED)
    assert q.stock_bars_fetch("", now=_CLOSE) is None
    assert market.calls == []

    failing, fmarket = _reader(exc=RuntimeError("connection reset"))
    assert failing.stock_bars_fetch("TSLA", now=_CLOSE) is None
    assert len(fmarket.calls) == 1

    class _BadJson:
        def json(self):
            raise ValueError("not json")

    bad, _ = _reader(_BadJson())
    assert bad.stock_bars_fetch("TSLA", now=_CLOSE) is None

    limited, lmarket = _reader(exc=_RateLimited("slow down"))
    assert limited.stock_bars_fetch("TSLA", now=_CLOSE) is None
    assert limited.stock_bars_fetch("TSLA", now=_CLOSE) is None   # breaker
    assert len(lmarket.calls) == 1, "an open breaker still sent a request"


def test_a_naive_clock_was_read_as_utc():
    """A naive ``now`` or ``end_time`` is an error, not a default to UTC
    (CLAUDE.md section 1): the one place the reader may raise, a caller's
    programming error rather than a vendor answer.
    """
    q, market = _reader(_RECORDED)
    naive = dt.datetime(2026, 9, 24, 20, 0, 0)
    with pytest.raises(ValueError):
        q.stock_bars_fetch("TSLA", now=naive)
    with pytest.raises(ValueError):
        q.stock_bars_fetch("TSLA", now=_CLOSE, end_time=naive)
    with pytest.raises(ValueError):
        q.stock_bars("TSLA", now=naive)
    assert market.calls == [], "a naive clock reached the network"


# ------------------------------------------------------------ the breaker
def test_an_open_bars_breaker_gave_no_reason():
    """``bar_breaker_reason()`` names the cause and the reopen time while the
    bars breaker is open, and is ``None`` when it is closed. The reopen time
    comes from the monotonic deadline (so a wall-clock step cannot move the
    breaker), shown in Eastern time.
    """
    mono = {"t": 1000.0}
    wall = {"t": dt.datetime(2026, 9, 28, 18, 0, 0, tzinfo=dt.UTC)}   # 14:00 ET

    q, _ = _reader(exc=_RateLimited("too many"))
    q._clock = lambda: mono["t"]
    q._wall_clock = lambda: wall["t"]
    assert q.bar_breaker_reason() is None
    q.stock_bars_fetch("TSLA", now=_CLOSE)

    mono["t"] = 1000.0 + 100.0
    reason = q.bar_breaker_reason()
    assert reason is not None
    assert "429" in reason and "rate limited" in reason
    reopen = (wall["t"] + dt.timedelta(seconds=BREAKER_COOLDOWN_S - 100.0)
              ).astimezone(ET)
    assert reopen.strftime("%H:%M:%S") in reason, reason
    assert "ET" in reason

    # The cooldown passes: closed again, no reason.
    mono["t"] = 1000.0 + BREAKER_COOLDOWN_S + 1.0
    assert q.bar_breaker_reason() is None

    # Three plain failures name the count, not a 429.
    three, _ = _reader(exc=RuntimeError("boom"))
    three._clock = lambda: mono["t"]
    three._wall_clock = lambda: wall["t"]
    for _ in range(3):
        three.stock_bars_fetch("TSLA", now=_CLOSE)
    reason = three.bar_breaker_reason()
    assert reason is not None
    assert "3 consecutive failures" in reason and "429" not in reason

    # A success closes it and the stale cause does not linger.
    three._market_api = _Market(_RECORDED)
    mono["t"] += BREAKER_COOLDOWN_S + 1.0
    assert three.stock_bars_fetch("TSLA", now=_CLOSE) is not None
    assert three.bar_breaker_reason() is None


def test_reading_the_breaker_reason_changed_the_breaker():
    """The public read is read-only: it must not open, close or reset the
    existing private state, or move the option-chain breaker."""
    q, _ = _reader(exc=_RateLimited("too many"))
    q.stock_bars_fetch("TSLA", now=_CLOSE)
    state = (q._bar_failures, q._bar_open_until)
    for _ in range(3):
        q.bar_breaker_reason()
    assert (q._bar_failures, q._bar_open_until) == state
    assert q._breaker_open() is False


# ------------------------------------------------------------- end_time
def test_a_paged_bar_request_dropped_its_end_time():
    """``end_time`` reaches the SDK as epoch MILLISECONDS. With none given the
    request is exactly the one made before this contract existed: no
    ``end_time`` keyword at all.
    """
    end = dt.datetime(2026, 9, 24, 19, 58, 0, tzinfo=dt.UTC)
    q, market = _reader(_RECORDED)

    q.stock_bars_fetch("TSLA", 500, now=_CLOSE, end_time=end)

    (_args, kwargs), = market.calls
    assert kwargs.get("end_time") == int(end.timestamp() * 1000)
    assert kwargs["count"] == "500"

    other = dt.datetime(2026, 9, 24, 15, 58, 0,
                        tzinfo=dt.timezone(dt.timedelta(hours=-4)))
    q.stock_bars_fetch("TSLA", 500, now=_CLOSE, end_time=other)
    assert market.calls[1][1]["end_time"] == int(end.timestamp() * 1000)


# --------------------------------------- requirement zero: nothing changes
def test_the_bar_request_changed_with_no_paging_asked():
    """With no ``end_time`` and the default count, the request the SDK sees is
    byte-for-byte the one ``stock_bars`` has always made."""
    q, market = _reader(_RECORDED)

    q.stock_bars("TSLA", now=_CLOSE)

    assert market.calls == [((["TSLA"], "US_STOCK", "M1"), {"count": "200"})]


def test_the_stock_bars_wrapper_changed_the_answer():
    """``stock_bars`` is ``stock_bars_fetch(...).series``: same bars, same
    order, same closed-only rule (the design's regression check that the
    wrapper changed nothing)."""
    q, _ = _reader(_RECORDED)
    fetch = q.stock_bars_fetch("TSLA", now=_CLOSE)
    series = q.stock_bars("TSLA", now=_CLOSE)
    assert fetch is not None and fetch.series is not None and series is not None
    assert [(b.ts, b.close) for b in series.bars] == [
        (b.ts, b.close) for b in fetch.series.bars]
    assert len(series.bars) == 5 and series.bars[-1].close == 377.94
    assert all(b.ts.tzinfo is not None for b in series.bars)
    # Oldest first, and the still-forming minute is not there.
    forming = q.stock_bars("TSLA", now=_CLOSE - dt.timedelta(seconds=1))
    assert forming is not None and len(forming.bars) == 4


def test_the_stock_bars_default_clock_was_naive_or_not_the_wall_clock():
    """With no ``now`` the wrapper reads the reader's wall clock, and that
    clock is aware UTC by default. Every other wrapper test passes ``now``
    explicitly, so a naive default would have gone unseen until the first
    production caller left it out (``ValueError`` from ``closed_only``).
    """
    q, _ = _reader(_RECORDED)
    reading = q._wall_clock()
    assert reading.tzinfo is not None and reading.utcoffset() == dt.timedelta(0)

    # No now: it must not raise, whatever the real date has done to the bars.
    q.stock_bars("TSLA")

    # And the clock it reads is the wall clock, not some other instant.
    q._wall_clock = lambda: _CLOSE
    full = q.stock_bars("TSLA")
    assert full is not None and len(full.bars) == 5
    q._wall_clock = lambda: _CLOSE - dt.timedelta(seconds=1)
    forming = q.stock_bars("TSLA")
    assert forming is not None and len(forming.bars) == 4
    q._wall_clock = lambda: dt.datetime(2026, 9, 24, 20, 0, 0)     # naive
    with pytest.raises(ValueError):
        q.stock_bars("TSLA")


def test_the_count_sent_was_not_the_count_clamped():
    """The count actually sent is reported and clamped to 1..1200 (F4 keeps
    the lower documented maximum until a probe settles 1200 against 1650)."""
    for asked, sent in ((200, 200), (5000, 1200), (1200, 1200), (0, 1),
                        (-3, 1), (1, 1), (750.9, 750)):
        q, market = _reader(_RECORDED)
        f = q.stock_bars_fetch("TSLA", asked, now=_CLOSE)
        assert f is not None and f.count == sent
        assert market.calls[0][1]["count"] == str(sent)
    q, market = _reader(_RECORDED)
    f = q.stock_bars_fetch("TSLA", float("nan"), now=_CLOSE)   # junk: default
    assert f is not None and f.count == 200


def test_a_chain_breaker_silenced_the_bars_or_the_reverse():
    """Same breaker as before (design 2.4: "same breaker"): a bars 429 opens
    the bars breaker only, and a failure on the option side does not silence
    bars. Nothing new was added that couples them."""
    q, _ = _reader(exc=_RateLimited("too many"))
    q.stock_bars_fetch("TSLA", now=_CLOSE)
    assert q._bar_breaker_open() is True
    assert q._breaker_open() is False
    fresh, _ = _reader(_RECORDED)
    fresh._record_failure(_RateLimited("chain"), 1)
    assert fresh._breaker_open() is True
    assert fresh.stock_bars_fetch("TSLA", now=_CLOSE) is not None


# ------------------------------------------------------------- the switch
@pytest.mark.parametrize("spelling", ["0", "false", "off", "no", " OFF ",
                                      "False", "NO"])
def test_an_explicit_off_spelling_armed_the_bars_switch(spelling):
    """``TBOT_WEBULL_BARS=0`` must disarm, exactly as WB-4 N1 made the chain
    and quotes switches: the string ``"0"`` is non-empty and used to arm."""
    assert "bars" not in armed_for({BARS_SWITCH: spelling})
    assert armed_for({BARS_SWITCH: spelling}) == frozenset()


def test_the_bars_switch_alone_did_not_build_the_reader(monkeypatch):
    """``armed_for`` answers ``"bars"`` for ``1`` and ``shadow``, so
    ``from_env`` builds the one shared reader (one instance, one per-host
    breaker) even when neither the quotes nor the chain switch is set."""
    for value in ("1", "shadow", "on"):
        assert armed_for({BARS_SWITCH: value}) == frozenset({"bars"})
    env = {BARS_SWITCH: "shadow", "WEBULL_DATA_APP_KEY": "k",
           "WEBULL_DATA_APP_SECRET": "s"}
    reader = WebullQuotes.from_env(env)
    assert isinstance(reader, WebullQuotes)
    # And it stays out of the other two's way.
    both = armed_for({BARS_SWITCH: "1", ARM_KEY: "1", TBOT_WEBULL_CHAIN: "1"})
    assert both == frozenset({"bars", "quotes", "chain"})


def test_the_bars_switch_changed_the_shipped_default():
    """Requirement zero. With the new switch absent or off, the reader behaves
    as before this change: nothing armed, no reader built, and the existing
    two switches answer exactly what they answered."""
    assert armed_for({}) == frozenset()
    assert armed_for({BARS_SWITCH: ""}) == frozenset()
    assert armed_for({BARS_SWITCH: "   "}) == frozenset()
    assert armed_for({ARM_KEY: "1"}) == frozenset({"quotes"})
    assert armed_for({TBOT_WEBULL_CHAIN: "1"}) == frozenset({"chain"})
    keys = {"WEBULL_DATA_APP_KEY": "k", "WEBULL_DATA_APP_SECRET": "s"}
    assert WebullQuotes.from_env({**keys}) is None
    assert WebullQuotes.from_env({**keys, BARS_SWITCH: "0"}) is None
    assert WebullQuotes.from_env({BARS_SWITCH: "1"}) is None    # no keys

