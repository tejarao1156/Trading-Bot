"""`WebullQuotes.stock_bars` -- DESIGN-exits-v2 §7 group G-E.

The trend exit (design §3) reads TSLA's own closed 1-minute bars through this
method. Three mistakes are guarded here, one per named test, matching the
design's own list for G-E. Each is mutation-proven: undoing the corresponding
line in `stock_bars` (dropping the `closed_only` call, defaulting an unreadable
timestamp to `dt.datetime.now(dt.UTC)`, or routing through `get_history_bar`)
makes its named test fail; restoring the fix makes it pass again.
"""

import datetime as dt
import math

from tbot.data.webull_quotes import WebullQuotes, _bar_from_row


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
    return {
        "timestamp": int(ts.timestamp() * 1000),
        "open": close, "high": close, "low": close, "close": close,
        "volume": 100.0,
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
    would keep voting on a bar that never actually closed at that time."""
    good = _row(_NOW - dt.timedelta(seconds=180), 299.0)
    no_timestamp = {"open": 300.0, "high": 300.0, "low": 300.0,
                     "close": 300.0, "volume": 50.0}  # no timestamp field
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
