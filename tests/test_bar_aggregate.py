"""Building 3-, 5- and 10-minute bars exactly from 1-minute bars (design 2.3).

Every test is named after the mistake it guards. The aggregation is a pure
function of the minutes it is handed, the exchange calendar and the clock; it
touches no network and no disk.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.data.bar_aggregate import FINAL_GRACE_S, aggregate_bars
from tbot.data.bars import Bar
from tbot.market_calendar import ET, Session

DAY = dt.date(2026, 9, 28)          # a Monday, a full 390-minute session
LATE = dt.datetime(2026, 9, 28, 20, 0, tzinfo=dt.UTC)   # 16:00 ET


def _open(day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)


def _minute(day: dt.date, idx: int, *, o=None, h=None, low=None, c=None, v=None) -> Bar:
    """The minute ``idx`` minutes after 09:30 ET, with distinguishable OHLCV."""
    ts = _open(day) + dt.timedelta(minutes=idx)
    base = 100.0 + idx
    return Bar(ts=ts,
               open=base if o is None else o,
               high=base + 0.5 if h is None else h,
               low=base - 0.5 if low is None else low,
               close=base + 0.25 if c is None else c,
               volume=1000.0 + idx if v is None else v)


def _minutes(start: int, stop: int, day: dt.date = DAY) -> list[Bar]:
    return [_minute(day, i) for i in range(start, stop)]


def _all_final(_ts) -> bool:
    return True


def test_buckets_started_at_the_oldest_fetched_minute_not_the_session_open():
    # A 1,200-count window begins mid-session. Anchoring on its first row
    # chunks 09:32-09:36 as a bucket, misaligning every one after it.
    mins = _minutes(2, 62)                       # 09:32 .. 10:31
    for m in (3, 5, 10):
        got = aggregate_bars(mins, m, now=LATE, is_final=_all_final)
        assert got.bars, m
        for b in got.bars:
            offset = (b.ts - _open()).total_seconds() / 60
            assert offset % m == 0, (m, b.ts)
    five = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    # 09:30-09:35 lost its first two minutes, so it is a hole, not a bucket.
    assert five.bars[0].ts == _open() + dt.timedelta(minutes=5)
    assert five.withheld >= 1
    assert five.bars[0].open == 105.0
    three = aggregate_bars(mins, 3, now=LATE, is_final=_all_final)
    assert three.bars[0].ts == _open() + dt.timedelta(minutes=3)


def test_a_missing_minute_was_interpolated_into_the_five_minute_bar():
    mins = [b for b in _minutes(0, 20) if b.ts != _open() + dt.timedelta(minutes=7)]
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    starts = [(b.ts - _open()).total_seconds() / 60 for b in got.bars]
    assert starts == [0.0, 10.0, 15.0]           # the 5-9 bucket is a hole
    assert got.withheld == 1


def test_a_bucket_with_a_forming_minute_was_served():
    mins = _minutes(0, 10)
    forming = _open() + dt.timedelta(minutes=9)
    got = aggregate_bars(mins, 5, now=LATE, is_final=lambda ts: ts != forming)
    assert [b.ts for b in got.bars] == [_open()]
    assert got.withheld == 1


def test_a_bucket_still_inside_the_final_grace_was_served():
    mins = _minutes(0, 5)
    end = _open() + dt.timedelta(minutes=5)
    inside = end + dt.timedelta(seconds=FINAL_GRACE_S - 0.5)
    exactly = end + dt.timedelta(seconds=FINAL_GRACE_S)
    assert aggregate_bars(mins, 5, now=inside, is_final=_all_final).bars == []
    assert len(aggregate_bars(mins, 5, now=exactly, is_final=_all_final).bars) == 1


def test_a_nan_minute_high_vanished_from_the_aggregate_high():
    # max() and min() with nan depend on argument order and return a partial
    # high without complaint. Unknown stays unknown.
    for pos in range(5):
        mins = _minutes(0, 5)
        mins[pos] = _minute(DAY, pos, h=math.nan)
        got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
        assert len(got.bars) == 1
        assert math.isnan(got.bars[0].high), pos
        assert not math.isnan(got.bars[0].low)
    mins = _minutes(0, 5)
    mins[2] = _minute(DAY, 2, low=math.nan)
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    assert math.isnan(got.bars[0].low) and not math.isnan(got.bars[0].high)


def test_a_nan_minute_open_was_taken_from_the_wrong_minute():
    mins = _minutes(0, 5)
    mins[0] = _minute(DAY, 0, o=math.nan)
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    assert math.isnan(got.bars[0].open)
    assert got.bars[0].close == 104.25


def test_a_nan_minute_volume_summed_to_a_confident_volume():
    mins = _minutes(0, 5)
    mins[3] = _minute(DAY, 3, v=math.nan)
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    assert len(got.bars) == 1 and math.isnan(got.bars[0].volume)
    # an infinite volume is no more a number than nan is
    mins = _minutes(0, 5)
    mins[1] = _minute(DAY, 1, v=math.inf)
    assert math.isnan(aggregate_bars(mins, 5, now=LATE, is_final=_all_final).bars[0].volume)


def test_a_minute_with_no_close_was_aggregated_as_though_it_had_one():
    mins = _minutes(0, 5)
    mins[4] = _minute(DAY, 4, c=math.nan)
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    assert got.bars == [] and got.withheld == 1


def test_the_aggregate_ohlcv_is_first_open_max_high_min_low_last_close_sum_volume():
    mins = _minutes(0, 10)
    got = aggregate_bars(mins, 10, now=LATE, is_final=_all_final)
    (b,) = got.bars
    assert (b.open, b.high, b.low, b.close) == (100.0, 109.5, 99.5, 109.25)
    assert b.volume == sum(1000.0 + i for i in range(10))
    assert b.ts == _open() and b.ts.tzinfo is not None
    assert b.ts.utcoffset() == dt.timedelta(hours=-4)


def test_a_bucket_that_crossed_the_early_close_was_served():
    # 2026-11-27 closes at 13:00 ET: 210 minutes, 42 five-minute buckets.
    day = dt.date(2026, 11, 27)
    mins = _minutes(0, 216, day)          # six minutes of rows past the bell
    late = dt.datetime(2026, 11, 27, 21, 0, tzinfo=dt.UTC)
    got = aggregate_bars(mins, 5, now=late, is_final=_all_final)
    assert len(got.bars) == 42
    assert got.withheld == 0            # buckets 42 and 43 do not exist, so are not holes
    assert got.bars[-1].ts == dt.datetime(2026, 11, 27, 12, 55, tzinfo=ET)
    assert all(b.ts < dt.datetime(2026, 11, 27, 13, 0, tzinfo=ET) for b in got.bars)

    # Rows past the early bell must not exist for the aggregator either: if they
    # did, 11-27 would be the first day seen and the Monday after it would have
    # its leading buckets, which the tape never reached back to, counted as holes.
    after_bell = [Bar(ts=dt.datetime(2026, 11, 27, 13, 5, tzinfo=ET) + dt.timedelta(minutes=i),
                      open=1, high=2, low=0.5, close=1.5, volume=10) for i in range(3)]
    monday = dt.date(2026, 11, 30)
    tape = after_bell + _minutes(20, 60, monday)
    got_mon = aggregate_bars(tape, 5, now=late + dt.timedelta(days=4), is_final=_all_final)
    assert got_mon.withheld == 0, got_mon.withheld_starts
    assert got_mon.bars[0].ts == _open(monday) + dt.timedelta(minutes=20)

    # A synthetic 385-minute session (close 15:55) does not divide by 10; the
    # trailing half bucket is never served even when rows past the close exist.
    def odd_session(d):
        return Session(date=d, open=_open(d),
                       close=_open(d) + dt.timedelta(minutes=385))

    mins = _minutes(0, 395)
    much_later = LATE + dt.timedelta(days=1)
    got = aggregate_bars(mins, 10, now=much_later, is_final=_all_final,
                         sessions=odd_session)
    assert len(got.bars) == 38
    assert got.withheld == 0            # the trailing half bucket is not a hole either
    assert got.bars[-1].ts == _open() + dt.timedelta(minutes=370)
    got5 = aggregate_bars(mins, 5, now=much_later, is_final=_all_final,
                          sessions=odd_session)
    assert len(got5.bars) == 77


def test_a_full_day_makes_130_78_and_39_buckets_and_a_short_day_70_42_and_21():
    later = LATE + dt.timedelta(hours=1)
    full = _minutes(0, 390)
    for m, n in ((3, 130), (5, 78), (10, 39)):
        assert len(aggregate_bars(full, m, now=later, is_final=_all_final).bars) == n
    day = dt.date(2026, 11, 27)
    late = dt.datetime(2026, 11, 27, 21, 0, tzinfo=dt.UTC)
    for m, n in ((3, 70), (5, 42), (10, 21)):
        assert len(aggregate_bars(_minutes(0, 210, day), m, now=late,
                                  is_final=_all_final).bars) == n


def test_a_holiday_minute_opened_a_bucket():
    # 2026-07-03 is a full closure. Rows stamped on it must never form a bar.
    holiday = dt.date(2026, 7, 3)
    late = dt.datetime(2026, 7, 3, 21, 0, tzinfo=dt.UTC)
    got = aggregate_bars(_minutes(0, 30, holiday), 5, now=late, is_final=_all_final)
    assert got.bars == []
    assert got.withheld == 0


def test_a_minute_outside_the_session_entered_a_bucket():
    pre = [Bar(ts=_open() - dt.timedelta(minutes=i), open=1, high=2, low=0.5,
               close=1.5, volume=10) for i in range(1, 6)]
    got = aggregate_bars(pre + _minutes(0, 5), 5, now=LATE, is_final=_all_final)
    assert [b.ts for b in got.bars] == [_open()]


def test_two_conflicting_copies_of_one_minute_were_resolved_by_picking_one():
    mins = [*_minutes(0, 5), _minute(DAY, 2, c=999.0)]
    got = aggregate_bars(mins, 5, now=LATE, is_final=_all_final)
    assert got.bars == [] and got.withheld == 1
    dup_same = [*_minutes(0, 5), _minute(DAY, 2)]
    assert len(aggregate_bars(dup_same, 5, now=LATE, is_final=_all_final).bars) == 1


def test_a_naive_clock_was_read_as_utc_by_the_aggregator():
    with pytest.raises(ValueError):
        aggregate_bars(_minutes(0, 5), 5, now=dt.datetime(2026, 9, 28, 20, 0),
                       is_final=_all_final)
    naive = [Bar(ts=dt.datetime(2026, 9, 28, 13, 30), open=1, high=2, low=1,
                 close=1, volume=1)]
    with pytest.raises(ValueError):
        aggregate_bars(naive, 5, now=LATE, is_final=_all_final)


def test_an_unsupported_interval_was_aggregated():
    with pytest.raises(ValueError):
        aggregate_bars(_minutes(0, 10), 7, now=LATE, is_final=_all_final)


def test_a_bucket_not_yet_due_was_counted_as_a_hole():
    mins = _minutes(0, 30)
    now = _open() + dt.timedelta(minutes=12, seconds=FINAL_GRACE_S)
    got = aggregate_bars(mins, 5, now=now, is_final=_all_final)
    assert [b.ts for b in got.bars] == [_open(), _open() + dt.timedelta(minutes=5)]
    assert got.withheld == 0


def test_a_whole_missing_session_between_two_present_ones_was_not_counted():
    d1, d2 = dt.date(2026, 9, 24), dt.date(2026, 9, 28)   # Thu and Mon; Fri absent
    mins = _minutes(0, 390, d1) + _minutes(0, 390, d2)
    got = aggregate_bars(mins, 10, now=LATE + dt.timedelta(hours=1), is_final=_all_final)
    assert len(got.bars) == 78
    assert got.withheld == 39                     # Friday's 39 buckets are holes


def test_a_row_past_the_bell_moved_the_start_of_hole_counting():
    """The close bound on the rows and the bucket count are separate guards.
    A row stamped after Friday's bell must not exist for the aggregator: if it
    did, Friday would be the first day seen and Monday's leading buckets, which
    the tape simply does not reach back to, would be counted as holes."""
    friday = dt.date(2026, 9, 25)
    after_bell = [Bar(ts=dt.datetime(2026, 9, 25, 16, 5, tzinfo=ET) + dt.timedelta(minutes=i),
                      open=1, high=2, low=0.5, close=1.5, volume=10) for i in range(3)]
    monday = _minutes(20, 60)                      # the tape begins at 09:50
    got = aggregate_bars(after_bell + monday, 5, now=LATE + dt.timedelta(days=1),
                         is_final=_all_final)
    assert friday < DAY
    assert got.withheld == 0, got.withheld_starts
    assert got.bars[0].ts == _open() + dt.timedelta(minutes=20)
