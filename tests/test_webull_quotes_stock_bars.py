"""`WebullQuotes.stock_bars` -- DESIGN-exits-v2 §7 group G-E.

The trend exit (design §3) reads TSLA's own closed 1-minute bars through this
method. Each mistake below is guarded by one named test, matching
`docs/audit/fix-EX-E-round3-required.md`'s (round 3) and
`docs/audit/fix-EX-E-round4-required.md`'s (round 4) own lists for G-E. Every
one is mutation-proven: undoing the corresponding line makes its named test
fail; restoring the fix makes it pass again.

The round-3 tests (B1, the empty-series companion, NB1, NB2, NB3) load
`tests/fixtures/webull_stock_bars_1m_recorded_2026-09-24.json`, a byte-for-byte
copy of `docs/audit/webull-stock-bars-1m-recorded-2026-09-24.json` -- a real
Webull response, read-only, from the production data key at 2026-09-24 19:22
ET. It is a measurement, not a guess, and it is what a "guessed fixture" (the
round-2 verifier's own words) is replaced with.
"""

import datetime as dt
import json
import math
from pathlib import Path

from tbot.data.bars import BarSeries
from tbot.data.webull_quotes import (
    BREAKER_COOLDOWN_S,
    WebullQuotes,
    _bar_from_row,
    _bar_ts_from_value,
)

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures"
     / "webull_stock_bars_1m_recorded_2026-09-24.json").read_text())
_RECORDED_BODY = _FIXTURE["body"]
"""The recorded batch-bars response body, verbatim: `{result: [{symbol,
result: [{time, open, high, low, close, volume, trading_session}, ...]}]}`.
Newest bar first (19:59:00Z), oldest last (19:55:00Z) -- Webull's own order."""

# The recorded session's last bar is stamped 2026-09-24T19:59:00.000+0000,
# i.e. 15:59:00 ET -- the last minute of the regular session. Under the OPEN
# convention (`bars.py`: "the timestamp is the bar's OPEN"), that bar covers
# [15:59:00, 16:00:00) ET and closes at 16:00:00 ET = 20:00:00 UTC.
_SESSION_CLOSE_UTC = dt.datetime(2026, 9, 24, 20, 0, 0, tzinfo=dt.UTC)


class _FakeMarket:
    """Stands in for `_market_client()`'s SDK object.

    `get_batch_history_bar` is the multi-symbol path this method must use
    (F12). `get_history_bar` is the single-symbol path that 404s in sandbox;
    it raises if ever called, so a test that reaches it fails loudly rather
    than silently passing on the wrong endpoint.
    """

    def __init__(self, body):
        self._body = body

    def get_batch_history_bar(self, symbols, category, timespan, count='200',
                               real_time_required=None, trading_sessions=None,
                               start_time=None, end_time=None):
        assert symbols == ["TSLA"], f"batch call was not a batch of one: {symbols}"
        return self._body

    def get_history_bar(self, *args, **kwargs):
        raise AssertionError(
            "the single-symbol bar path (`get_history_bar`) was asked; it "
            "404s in sandbox (F12) and that 404 must never be read as this "
            "symbol having no bars -- the fix is to never ask it")


def _row(ts: dt.datetime, close: float) -> dict:
    # Tagged RTH explicitly: these fixtures exist to test timestamp/closed_only
    # handling, not the regular-session filter (round 3, NB3), and `_NOW` is
    # deliberately offset from the real wall clock so its Eastern time of day
    # is not guaranteed to fall inside 09:30-16:00 ET.
    return {
        "timestamp": int(ts.timestamp() * 1000),
        "open": close, "high": close, "low": close, "close": close,
        "volume": 100.0, "trading_session": "RTH",
    }


def _reader(body) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _FakeMarket(body)
    return q


# Anchored well *ahead* of the real wall clock, not a hard-coded date: if
# `_bar_from_row` ever invents a timestamp of "now" for an unreadable row (the
# mutation `test_the_bar_feed_went_quiet_and_the_trend_kept_voting` guards
# against), that invented stamp must land safely inside the closed side of
# `_NOW` too -- a hard-coded `_NOW` that happens to sit in the past relative
# to a later real run would let `closed_only` mask the very defect this test
# exists to catch, exactly as it did the first time this test was written.
_NOW = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(hours=6)


def test_a_forming_minute_bar_was_served_as_closed():
    """A bar stamped 30s ago has not closed yet (the interval is 60s); a bar
    stamped 90s ago has. Only the closed one may come back."""
    closed = _row(_NOW - dt.timedelta(seconds=90), 300.0)
    forming = _row(_NOW - dt.timedelta(seconds=30), 301.0)
    q = _reader([closed, forming])

    series = q.stock_bars("TSLA", now=_NOW)

    assert series is not None
    assert [b.close for b in series.bars] == [300.0], (
        f"the still-forming bar was served as closed: {[b.close for b in series.bars]}")


def test_the_bar_feed_went_quiet_and_the_trend_kept_voting():
    """A row with no readable timestamp must be dropped, never stamped with
    the reader's own wall clock. Inventing 'now' would make a vendor that has
    stopped advancing look perpetually fresh, and the trend exit (design §3)
    would keep voting on a bar that never actually closed at that time.

    **Tagged RTH explicitly (round 4, B1).** Round 3's regular-session filter
    (NB3) reads an untagged row's session from `is_regular_session`, which
    checks the clock time the invented "now" stamp happens to carry. Left
    untagged, this test only caught the defect when the suite happened to run
    inside 09:30-16:00 ET: outside that window the session filter dropped the
    invented bar for an unrelated reason, and the test passed whether or not
    the timestamp bug was present -- "a test that passes both ways is
    decoration." This test is about the timestamp, not the session filter
    (NB3 has its own test), so the row is tagged RTH the same way `_row()`
    already tags every other fixture here, and the defect is caught
    regardless of the wall clock at run time.
    """
    good = _row(_NOW - dt.timedelta(seconds=180), 299.0)
    no_timestamp = {"open": 300.0, "high": 300.0, "low": 300.0,
                     "close": 300.0, "volume": 50.0,
                     "trading_session": "RTH"}  # no timestamp field
    q = _reader([good, no_timestamp])

    series = q.stock_bars("TSLA", now=_NOW)

    assert series is not None
    closes = [b.close for b in series.bars]
    assert closes == [299.0], (
        f"a bar with no readable timestamp reached the series as {closes} "
        "-- it must be dropped, not stamped with the current time")
    assert all(b.ts != _NOW for b in series.bars), (
        "a bar was stamped with the reader's own wall clock rather than a "
        "vendor timestamp")


def test_a_missing_bar_volume_was_read_as_zero_shares_traded():
    """A bar row with no ``volume`` key must not become a confident "zero
    shares traded" statement. ``_f`` returns ``None`` when the vendor field is
    absent, and ``None or 0.0`` silently evaluates to ``0.0`` -- an invented
    measurement, not the missing one CLAUDE.md §2 requires ("Unknown is not
    zero... Absent data gets `None`... never an optimistic one that is
    silent"). The sibling parser `bars.parse_sa_candles` gets this right for
    the identical situation and reads ``nan``, which poisons downstream
    arithmetic instead of quietly reading as "no shares traded"; `_bar_from_row`
    must do the same."""
    row = {
        "timestamp": int(_NOW.timestamp() * 1000),
        "open": 300.0, "high": 301.0, "low": 299.0, "close": 300.5,
        # no "volume" key at all
    }

    bar = _bar_from_row(row)

    assert bar is not None
    assert math.isnan(bar.volume), (
        f"a bar row with no volume field was read as volume={bar.volume!r} "
        "instead of the unknown-data sentinel nan")


def test_the_single_symbol_bar_path_404_was_read_as_no_bars():
    """`stock_bars` must go through the multi-symbol path exclusively, so the
    single-symbol path's sandbox 404 (F12) is never asked -- and therefore
    never available to be misread as 'this symbol has no bars'."""
    bar = _row(_NOW - dt.timedelta(seconds=120), 302.5)
    q = _reader([bar])

    series = q.stock_bars("TSLA", now=_NOW)

    assert series is not None
    assert [b.close for b in series.bars] == [302.5]


# --------------------------------------------------------------- round 3 (B1)

def test_the_published_batch_bar_shape_was_read_as_no_bars():
    """The recorded body -- `{result:[{symbol,result:[{time ISO,...}]}]}` --
    must yield the recorded 5 bars, oldest first, not an empty series.

    Three independent mismatches each caused an empty series before this fix:
    the outer group key (`_BATCH_BAR_GROUP_KEYS` had no ``result``), the inner
    bar-list key (`_BAR_LIST_KEYS` had no ``result``), and the timestamp
    (`time` is an ISO string here, and the old parser only understood
    epoch-ms). Each is mutation-proven separately against this same test.
    """
    q = _reader(_RECORDED_BODY)

    series = q.stock_bars("TSLA", now=_SESSION_CLOSE_UTC)

    assert series is not None
    assert len(series.bars) == 5, (
        f"the recorded response has 5 bars for TSLA; got {len(series.bars)}")
    # Oldest first: the recorded body is newest first (19:59 .. 19:55), so a
    # series handed on in the same order the vendor sent it would be backwards.
    assert [b.ts for b in series.bars] == sorted(b.ts for b in series.bars), (
        "the series was not sorted oldest first")
    assert [round(b.close, 4) for b in series.bars] == [
        378.66, 378.39, 378.52, 378.235, 377.94], (
        "bar closes did not match the recorded body, in recorded order")
    assert series.bars[0].ts < series.bars[-1].ts
    assert series.bars[-1].ts == dt.datetime(2026, 9, 24, 19, 59, tzinfo=dt.UTC)


def test_an_empty_bar_response_read_as_fresh():
    """An empty or unparseable bars response must never read as fresh.

    `BarSeries.missed_bars` returns 0 when there is no newest bar -- an empty
    series with a 0 threshold reads as perfectly fresh. `stock_bars` must
    therefore hand back `None`, not an empty `BarSeries`, so a future caller
    checking `missed_bars(now) <= 1` cannot be fooled into a trend verdict on
    a feed that answered with nothing. CLAUDE.md §7: stale data must always be
    visibly stale.
    """
    empty = BarSeries("TSLA", "1m", [])
    assert empty.missed_bars(_NOW) == 0, (
        "sanity check: an empty series' own missed_bars must read as fresh "
        "for this test to prove stock_bars compensates for it")

    q = _reader([])
    assert q.stock_bars("TSLA", now=_NOW) is None, (
        "an empty vendor response was handed on as an empty BarSeries, which "
        "reads as fresh via missed_bars() == 0")

    # Rows that exist but none of which parse (no readable close) are the same
    # degraded mode as an empty body -- also None, never an empty series.
    q2 = _reader([{"timestamp": int(_NOW.timestamp() * 1000)}])  # no close
    assert q2.stock_bars("TSLA", now=_NOW) is None


# --------------------------------------------------------------------- (NB1)

def test_a_missing_high_was_invented_from_the_close():
    """A missing open/high/low must read as `nan`, never as the close.

    `_f(row, "open") or close` silently turned an absent field into the
    close price -- invented data (CLAUDE.md §2) -- and would also have misread
    a genuine `0.0` as missing, since `0.0 or close` is `close`.
    """
    row = {"timestamp": int(_NOW.timestamp() * 1000), "close": 300.5}
    # no "open", "high" or "low" keys at all

    bar = _bar_from_row(row)

    assert bar is not None
    assert math.isnan(bar.open), f"missing open was read as {bar.open!r}"
    assert math.isnan(bar.high), f"missing high was read as {bar.high!r}"
    assert math.isnan(bar.low), f"missing low was read as {bar.low!r}"
    assert bar.close == 300.5


def test_a_real_zero_open_was_not_read_as_missing():
    """A real `0.0` is a measurement, not an absence -- `or close` used to
    silently discard it."""
    row = {"timestamp": int(_NOW.timestamp() * 1000),
           "open": 0.0, "high": 0.0, "low": 0.0, "close": 5.0}

    bar = _bar_from_row(row)

    assert bar is not None
    assert bar.open == 0.0, f"a real 0.0 open was read as {bar.open!r}"
    assert bar.high == 0.0, f"a real 0.0 high was read as {bar.high!r}"
    assert bar.low == 0.0, f"a real 0.0 low was read as {bar.low!r}"


# --------------------------------------------------------------------- (NB2)

def test_the_last_bar_of_the_session_was_stamped_at_its_close():
    """Webull stamps a bar at its OPEN, minute-aligned -- settled by the
    recorded fixture, not a guess.

    The recorded session's last bar is stamped 19:59:00Z (15:59 ET), the last
    minute of the regular session. Under the OPEN convention that bar covers
    [15:59:00, 16:00:00) ET and is still forming until 16:00:00 ET (20:00:00
    UTC). If the convention were flipped (stamped at the bar's CLOSE), that
    last bar would already read as closed a full minute earlier, and this test
    would fail.
    """
    q = _reader(_RECORDED_BODY)

    just_before_close = _SESSION_CLOSE_UTC - dt.timedelta(seconds=1)
    still_forming = q.stock_bars("TSLA", now=just_before_close)
    assert still_forming is not None
    assert len(still_forming.bars) == 4, (
        "the last recorded bar (stamped 19:59:00Z) was served as closed one "
        "full minute before the session's 16:00 ET close")
    assert all(b.ts < dt.datetime(2026, 9, 24, 19, 59, tzinfo=dt.UTC)
               for b in still_forming.bars)

    at_close = q.stock_bars("TSLA", now=_SESSION_CLOSE_UTC)
    assert at_close is not None
    assert len(at_close.bars) == 5, (
        "the last recorded bar had still not closed exactly at the session's "
        "16:00 ET close")
    assert at_close.bars[-1].close == 377.94


# --------------------------------------------------------------------- (NB3)

# --------------------------------------------------------------- round 4 (N1)

def test_another_symbols_bars_were_read_as_this_symbols():
    """A lone batch-bars group naming a DIFFERENT symbol must never be read
    as this symbol's bars, even when it is the only group in the body.

    `top[0]` used to be taken whenever exactly one group came back, whatever
    that group's own `symbol` field said -- so `{"result":[{"symbol":"AAPL",
    "result":[...]}]}` was read as TSLA's bars on a `stock_bars("TSLA")`
    call. CLAUDE.md §2: "never mix sources inside one snapshot." A batch of
    one asks the venue for one symbol, but nothing about that guarantees the
    one group it answers with actually names it.
    """
    body = {"result": [{
        "symbol": "AAPL",
        "result": [{
            "time": "2026-09-24T19:55:00.000+0000",
            "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
            "volume": 1.0, "trading_session": "RTH",
        }],
    }]}
    q = _reader(body)

    series = q.stock_bars("TSLA", now=_SESSION_CLOSE_UTC)

    assert series is None, (
        f"a lone group naming AAPL was read as TSLA's bars: {series}")


# -------------------------------------------------------------- round 4 (N2a)

def test_an_overflowing_timestamp_escaped_the_bar_reader():
    """An ISO stamp at the datetime bounds overflows `astimezone` (subtracting
    a positive UTC offset from `datetime.min` cannot be represented as a
    `datetime`) and must read as unreadable, never raise out of the parser --
    CLAUDE.md §6: "a cycle never raises." The epoch-millis fallback already
    caught `OverflowError`; the ISO path, tried first, did not.
    """
    assert _bar_ts_from_value("0001-01-01T00:00:00.000+1400") is None, (
        "an overflowing ISO timestamp was not read as unreadable")

    row = {"time": "0001-01-01T00:00:00.000+1400",
           "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    assert _bar_from_row(row) is None, (
        "a bar row with an overflowing timestamp was not dropped")

    # And it must never escape the batch reader either -- no exception, and
    # no bar in the series.
    q = _reader({"result": [{"symbol": "TSLA", "result": [row]}]})
    assert q.stock_bars("TSLA", now=_SESSION_CLOSE_UTC) is None, (
        "an overflowing timestamp escaped stock_bars instead of being dropped")


# --------------------------------------------------------------- round 4 (N3)

def test_a_nan_close_became_a_fresh_bar():
    """A vendor close of `"NaN"` or `"Infinity"` parses cleanly through
    `_f`'s `float()` into a non-finite value that still passes the `close is
    None` check -- and a `nan` close would read as a perfectly fresh bar to
    `BarSeries.missed_bars`, never as the bad measurement it actually is.
    CLAUDE.md §2: missing OR bad data must never become invented data; a
    non-finite price is dropped, not silently believed.
    """
    nan_close = {"timestamp": int(_NOW.timestamp() * 1000),
                 "open": 300.0, "high": 300.0, "low": 300.0, "close": "NaN",
                 "volume": 1.0}
    assert _bar_from_row(nan_close) is None, (
        "a NaN close was read as a bar instead of being dropped")

    inf_close = {**nan_close, "close": "Infinity"}
    assert _bar_from_row(inf_close) is None, (
        "an Infinity close was read as a bar instead of being dropped")

    # A non-finite open/high/low, with an otherwise-good close, is the same
    # defect -- it must drop the whole bar, not just the bad field.
    nan_open = {"timestamp": int(_NOW.timestamp() * 1000),
                "open": "NaN", "high": 300.0, "low": 300.0, "close": 300.0,
                "volume": 1.0}
    assert _bar_from_row(nan_open) is None, (
        "a NaN open was read as a bar instead of being dropped")

    # And it must never reach `stock_bars` as a fresh bar either.
    q = _reader([nan_close])
    assert q.stock_bars("TSLA", now=_NOW) is None, (
        "a NaN close reached stock_bars as a fresh bar")


# --------------------------------------------------------------- round 4 (N4)

def test_an_untagged_bar_on_a_holiday_was_kept_as_regular_session():
    """An untagged bar's regular-session fallback must consult the exchange
    calendar (`market_calendar.session_for`), not the Eastern clock alone.

    2026-07-03 is a full NYSE closure (CLAUDE.md §1: "July 3 2026 is a full
    closure, not the half day a casual reading assumes"). A bar timestamped
    10:00 ET that day reads as "inside 09:30-16:00" under the clock check
    alone, but the venue never opened and could not have printed it -- it
    must not vote in the trend (design §3.2).
    """
    holiday_bar = {
        # 2026-07-03T14:00:00Z = 10:00 ET, a full NYSE closure
        "time": "2026-07-03T14:00:00.000+0000",
        "open": "500.0", "high": "500.0", "low": "500.0", "close": "500.0",
        "volume": "10",
        # deliberately no "trading_session" -- exercises the untagged
        # fallback path only
    }
    trading_day_bar = {
        # 2026-07-02T14:00:00Z = 10:00 ET, an ordinary trading day
        "time": "2026-07-02T14:00:00.000+0000",
        "open": "501.0", "high": "501.0", "low": "501.0", "close": "501.0",
        "volume": "10",
    }
    q = _reader([holiday_bar, trading_day_bar])

    now = dt.datetime(2026, 7, 3, 20, 0, 0, tzinfo=dt.UTC)
    series = q.stock_bars("TSLA", now=now)

    assert series is not None
    closes = [b.close for b in series.bars]
    assert closes == [501.0], (
        f"an untagged bar timestamped inside 09:30-16:00 ET on a full NYSE "
        f"closure was kept as regular session: closes were {closes}")


# --------------------------------------------------------------- round 4 (N5)

def test_a_bar_rate_limit_silenced_the_option_chain():
    """A single HTTP 429 on the bars endpoint must not open the breaker that
    `snapshot`/`overlays` (the option-chain quotes) and `list_contracts`
    share on this same reader.

    Before round 4, `stock_bars` used the exact same `_breaker_open` /
    `_record_failure` pair as every other read on this class, so one 429 on
    the bars endpoint silenced Webull option prices for the full
    `BREAKER_COOLDOWN_S` (900s) -- for a failure on an endpoint the chain
    overlay never asked.
    """
    class _RateLimited(Exception):
        http_status = 429

    class _BarsRateLimited:
        def __init__(self):
            self.calls = 0

        def get_batch_history_bar(self, *a, **kw):
            self.calls += 1
            raise _RateLimited("too many requests")

        def get_history_bar(self, *a, **kw):  # pragma: no cover - guard
            raise AssertionError(
                "the single-symbol bar path must never be asked (F12)")

    class _WorkingSnapshot:
        def __init__(self):
            self.calls = 0

        def get_option_snapshot(self, symbols, category):
            self.calls += 1
            return [{"symbol": "TSLA260101C00300000", "bid": "1.00",
                      "ask": "1.10"}]

    q = WebullQuotes(app_key="k", app_secret="s")
    fake_bars = _BarsRateLimited()
    fake_snapshot = _WorkingSnapshot()
    q._market_api = fake_bars
    q._api = fake_snapshot

    series = q.stock_bars("TSLA", now=_NOW)

    assert series is None
    assert fake_bars.calls == 1
    assert q._bar_breaker_open() is True, (
        "one HTTP 429 on the bars endpoint did not open the bars breaker "
        f"at once (BREAKER_COOLDOWN_S={BREAKER_COOLDOWN_S})")

    # The critical assertion: the option-chain breaker must be untouched.
    assert q._breaker_open() is False, (
        "a 429 on the bars endpoint opened the breaker the option-chain "
        "snapshot and listing calls share -- one bad bars request must not "
        "silence Webull prices for BREAKER_COOLDOWN_S")

    out = q.snapshot(["TSLA260101C00300000"])
    assert fake_snapshot.calls == 1, (
        "the option-chain snapshot call was skipped -- the bars 429 opened "
        "the breaker it shares with snapshot/list_contracts")
    assert "TSLA260101C00300000" in out, (
        "the option-chain snapshot returned nothing after a bars-only 429")


def test_a_pre_market_bar_voted_in_the_trend():
    """Only the regular session votes. A pre-market bar (`trading_session`
    other than ``RTH``) must be dropped, and so must a bar with no session
    field that falls outside 09:30-16:00 ET.
    """
    pre_tagged = {  # 2026-09-24T12:00:00Z = 08:00 ET, tagged PRE
        "time": "2026-09-24T12:00:00.000+0000",
        "open": "200.0", "high": "200.0", "low": "200.0", "close": "200.0",
        "volume": "10", "trading_session": "PRE",
    }
    pre_untagged = {  # same pre-market time, no trading_session field at all
        "time": "2026-09-24T12:05:00.000+0000",
        "open": "201.0", "high": "201.0", "low": "201.0", "close": "201.0",
        "volume": "10",
    }
    regular = {  # 2026-09-24T14:35:00Z = 10:35 ET, tagged RTH
        "time": "2026-09-24T14:35:00.000+0000",
        "open": "202.0", "high": "202.0", "low": "202.0", "close": "202.0",
        "volume": "10", "trading_session": "RTH",
    }
    q = _reader([pre_tagged, pre_untagged, regular])

    series = q.stock_bars("TSLA", now=_SESSION_CLOSE_UTC)

    assert series is not None
    closes = [b.close for b in series.bars]
    assert closes == [202.0], (
        f"a pre-market bar voted in the trend: closes were {closes}")
