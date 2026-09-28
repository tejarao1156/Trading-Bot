"""EXV-3: close the bar reader's last "never raises" holes.

Source: the EX-E round-4 verifier, ``docs/audit/fix-EX-E-verify.md`` section 6,
findings V1 and V2. That verifier fuzzed 21 malformed bar bodies against
``stock_bars`` (``tbot.data.webull_quotes``) and found three that escaped as
uncaught exceptions instead of the documented "never raises" degraded mode.

One of the three raising cases is this file's own code -- ``BarSeries.
closed_only`` overflowed on a bar stamped near the ``datetime`` bound. The
other two (the per-row session check and its own timestamp conversion) live in
``tbot.data.webull_quotes`` and are owned by a different build group; they are
not retested here. V2 (a non-finite volume kept as ``inf`` instead of read as
``nan``) is a distinct hole in the vendor parsers this file already owns
(``parse_chart``, ``parse_sa_candles``), closed the same way.

Every test here is named after the mistake it guards and is mutation-proven:
reinstating the defect it describes makes the named test fail.
"""
from __future__ import annotations

import datetime as dt
import math

from tbot.data.bars import Bar, BarSeries, parse_chart, parse_sa_candles


# --------------------------------------------------------- V1: implausible stamps
def test_an_implausible_bar_stamp_escaped_the_reader():
    """`BarSeries.closed_only` used to raise `OverflowError` on a bar dated
    near the `datetime` bound, rather than treating it as unreadable.

    Measured live against `stock_bars` (`docs/audit/fix-EX-E-verify.md` V1): a
    bar tagged `RTH` with stamp `9999-12-31T23:59:00+0000` raised
    `OverflowError` out of `closed_only`'s own `ts + timedelta(interval) > now`
    -- a reader documented "never raises" instead raised, on the very first
    cycle after `stock_bars` is wired in (EXV-3, before that wiring lands).

    An implausible bar cannot be judged open or closed. It is dropped, the
    same answer every other unparseable row in this file gets -- never kept
    and never stamped with `now` as though it had just printed.
    """
    extreme = dt.datetime(9999, 12, 31, 23, 59, tzinfo=dt.UTC)
    series = BarSeries("TSLA", "1m", [
        Bar(ts=extreme, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0),
    ])
    now = dt.datetime(9999, 12, 31, 23, 59, 30, tzinfo=dt.UTC)

    closed = series.closed_only(now)               # must not raise

    assert len(closed) == 0, "an unreadable stamp must be dropped, not kept"


def test_an_implausible_bar_stamp_does_not_poison_earlier_bars():
    """Only the unreadable row is dropped; a normal bar before it survives.

    `closed_only` walks the series from the newest bar backward, popping every
    bar that is still forming. The overflow guard must drop the one bar it
    cannot judge and then carry on checking the rest, not treat the whole
    series as unreadable.
    """
    normal = dt.datetime(2026, 9, 4, 15, 55, tzinfo=dt.UTC)
    extreme = dt.datetime(9999, 12, 31, 23, 59, tzinfo=dt.UTC)
    series = BarSeries("TSLA", "1m", [
        Bar(ts=normal, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0),
        Bar(ts=extreme, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0),
    ])
    now = dt.datetime(9999, 12, 31, 23, 59, 30, tzinfo=dt.UTC)

    closed = series.closed_only(now)                # must not raise

    assert [b.ts for b in closed.bars] == [normal]


def test_closed_only_still_trims_the_forming_bar_and_nothing_else():
    """Requirement zero: the overflow guard must not change ordinary behaviour.

    Reproduces the existing `test_closed_only_drops_the_forming_bar_and_
    nothing_else` shape with hand-built bars, so this file's own suite proves
    the refactor of the trimming loop left the normal path untouched.
    """
    bars = [Bar(ts=dt.datetime(2026, 9, 4, 9, 30 + 5 * i, tzinfo=dt.UTC),
                open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)
            for i in range(3)]                      # 09:30, 09:35, 09:40
    series = BarSeries("TSLA", "5m", bars)

    mid_last_bar = dt.datetime(2026, 9, 4, 9, 42, tzinfo=dt.UTC)
    assert len(series.closed_only(mid_last_bar)) == 2

    at_close = dt.datetime(2026, 9, 4, 9, 45, tzinfo=dt.UTC)
    assert len(series.closed_only(at_close)) == 3

    well_after = dt.datetime(2026, 9, 5, 9, 0, tzinfo=dt.UTC)
    assert len(series.closed_only(well_after)) == 3


def test_an_overflowing_epoch_escaped_the_chart_parser():
    """`datetime.fromtimestamp` raises `OverflowError` (or `OSError`, measured
    on this platform for a very large but not astronomically large epoch)
    on a value far outside the representable range -- neither was in
    `parse_chart`'s except clause (`IndexError, TypeError, ValueError`), so a
    single corrupted vendor stamp used to escape this "drop the row, never
    raise" parser as an unhandled exception rather than costing only that row.
    """
    payload = {"chart": {"result": [{
        "timestamp": [10 ** 20, 2000],
        "indicators": {"quote": [{
            "open": [1.0, 2.0], "high": [1.0, 2.0], "low": [1.0, 2.0],
            "close": [1.0, 2.0], "volume": [10.0, 20.0],
        }]},
    }]}}

    series = parse_chart(payload, "TSLA", "5m")     # must not raise

    assert len(series) == 1
    assert series.bars[0].close == 2.0


# ------------------------------------------------------------ V2: non-finite volume
def test_an_infinite_volume_was_kept_as_a_number():
    """A vendor `"inf"`/`"Infinity"` volume parses cleanly through `float()`
    into a non-finite number rather than raising, so it used to survive as an
    infinite share count -- a value CLAUDE.md #2 treats the same as an invented
    one -- instead of the `nan` sentinel a *missing* volume already gets.
    Covers both parsers this file owns.
    """
    sa_payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": "Infinity"},
    ]}
    sa_series = parse_sa_candles(sa_payload, "TSLA", "5m")
    assert math.isnan(sa_series.bars[0].volume)

    yahoo_payload = {"chart": {"result": [{
        "timestamp": [1788514200],
        "indicators": {"quote": [{
            "open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0],
            "volume": [float("inf")],
        }]},
    }]}}
    yahoo_series = parse_chart(yahoo_payload, "TSLA", "5m")
    assert math.isnan(yahoo_series.bars[0].volume)


def test_a_negative_infinite_volume_was_kept_as_a_number():
    """The same guard, the other sign -- `math.isfinite` rejects both."""
    payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": "-Infinity"},
    ]}
    series = parse_sa_candles(payload, "TSLA", "5m")
    assert math.isnan(series.bars[0].volume)


def test_a_missing_volume_still_reads_nan_not_affected_by_the_finite_guard():
    """Requirement zero for V2: the existing "missing volume" behaviour, which
    already reads `nan`, must be unchanged by the new finiteness check.
    """
    payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0},
    ]}
    series = parse_sa_candles(payload, "TSLA", "5m")
    assert math.isnan(series.bars[0].volume)

    yahoo_payload = {"chart": {"result": [{
        "timestamp": [1788514200],
        "indicators": {"quote": [{
            "open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0],
            "volume": [None],
        }]},
    }]}}
    yahoo_series = parse_chart(yahoo_payload, "TSLA", "5m")
    assert yahoo_series.bars[0].volume == 0.0, (
        "Yahoo's own existing convention -- volume=None reads 0.0, unlike the "
        "stockanalysis.com parser's nan -- must be unchanged"
    )


def test_a_finite_volume_is_carried_through_unchanged():
    """The finite path must not be perturbed by the new guard."""
    payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 4418189},
    ]}
    series = parse_sa_candles(payload, "TSLA", "5m")
    assert series.bars[0].volume == 4418189.0
