"""Bar building for the strategy space: each test is named after the mistake it catches.

Rules under test (docs/strategy-space.md section 2, rule 2): bars come from CLOSED
1-minute bars, anchored at 09:30 Eastern, regular session only; a bucket missing any
minute is dropped and never filled; early closes come from the exchange calendar; daily
bars exist only for completed sessions and weekly bars only for completed Monday-Friday
weeks. Also: a bar whose prices are not prices (zero, negative, NaN, a vendor's sentinel,
low above high) does not exist; a daily bar carries its own session's open and close or it
is dropped; a `BarSeries` handed to the adapter must be one-minute. Some tests read RECORDED
bars from tests/fixtures, so the rules are also checked on data nobody typed in.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path

import pytest

from tbot.data.bars import Bar as BotBar
from tbot.data.bars import BarSeries
from tbot.data.webull_quotes import _bar_from_row
from tbot.shadow_learning.strategy_space import bars as B
from tbot.shadow_learning.strategy_space.types import Bar
from tests.strategy_space_support import ET, daily_bar, daily_bars, minute_bars, session_days

SUMMER = dt.date(2026, 10, 27)      # Tuesday, EDT
WINTER = dt.date(2026, 12, 1)       # Tuesday, EST
EARLY = dt.date(2026, 11, 27)       # Friday after Thanksgiving: closes 13:00
AFTER = dt.timedelta(minutes=1)


def _at(day: dt.date, hh: int, mm: int = 0, ss: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def _eod(day: dt.date) -> dt.datetime:
    return _at(day, 20)



def test_the_bot_bar_open_stamp_was_read_as_its_close():
    bot = BotBar(ts=_at(SUMMER, 9, 30), open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    (b,) = B.from_bot_bars([bot])
    assert b.start == _at(SUMMER, 9, 30)
    assert b.end == _at(SUMMER, 9, 31), "a bar stamped 09:30 closes at 09:31, not 09:30"
    assert (b.open, b.high, b.low, b.close, b.volume) == (1.0, 2.0, 0.5, 1.5, 10.0)


def test_a_utc_stamped_bar_changed_the_spelling_of_its_end_time():
    utc = dt.datetime(2026, 10, 27, 13, 30, tzinfo=dt.UTC)           # 09:30 EDT
    bot = BotBar(ts=utc, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)
    (b,) = B.from_bot_bars([bot])
    assert b.end.isoformat() == "2026-10-27T09:31:00-04:00", b.end.isoformat()


def test_the_adapter_refused_what_the_bar_stage_returns():
    # BarStage.trading_series returns a BarSeries, or None when the feed is not usable.
    bot = [BotBar(ts=_at(SUMMER, 9, 30) + AFTER * i, open=1.0, high=2.0, low=0.5, close=1.5,
                  volume=10.0) for i in range(3)]
    series = BarSeries(symbol="TSLA", interval="1m", bars=bot)
    got = B.from_bot_bars(series)
    assert [b.start for b in got] == [x.ts for x in bot]
    assert got == B.from_bot_bars(bot) and B.from_bot_bars(None) == []


def test_a_naive_bot_bar_stamp_was_accepted():
    bot = BotBar(ts=dt.datetime(2026, 10, 27, 9, 30), open=1.0, high=1.0, low=1.0,
                 close=1.0, volume=1.0)
    with pytest.raises(ValueError, match="timezone-aware"):
        B.from_bot_bars([bot])


@pytest.mark.parametrize("call", ["aggregate", "daily", "weekly", "barset"])
def test_a_naive_clock_was_accepted(call):
    naive = dt.datetime(2026, 10, 27, 17, 0)
    mins = minute_bars(SUMMER)
    with pytest.raises(ValueError, match="timezone-aware"):
        if call == "aggregate":
            B.aggregate(mins, 5, now=naive)
        elif call == "daily":
            B.daily_from_minutes(mins, now=naive)
        elif call == "weekly":
            B.weekly_from_daily([daily_bar(SUMMER, 100.0)], now=naive)
        else:
            B.build_barset(mins, [], now=naive)


def test_a_naive_minute_bar_was_accepted():
    s = dt.datetime(2026, 10, 27, 9, 30)
    bad = Bar(start=s, end=s + AFTER, open=1, high=1, low=1, close=1, volume=1)
    with pytest.raises(ValueError, match="timezone-aware"):
        B.aggregate([bad], 5, now=_eod(SUMMER))


@pytest.mark.parametrize("day", [SUMMER, WINTER], ids=["edt", "est"])
@pytest.mark.parametrize("n", [5, 15, 30, 60])
def test_a_bucket_was_anchored_off_09_30(day, n):
    got = B.aggregate(minute_bars(day), n, now=_eod(day))
    starts = [(b.start.hour, b.start.minute) for b in got]
    expect = []
    t = _at(day, 9, 30)
    close = _at(day, 16, 0)
    while t < close:
        expect.append((t.hour, t.minute))
        t += dt.timedelta(minutes=n)
    assert starts == expect
    assert got[0].start == _at(day, 9, 30)
    assert got[-1].end == _at(day, 16, 0), "the last bucket ends at the close"
    for b in got[:-1]:
        assert b.end - b.start == dt.timedelta(minutes=n)
    if n == 60:
        # 09:30, 10:30, ... 15:30: seven bars, the last one only 30 minutes long.
        assert len(got) == 7 and got[-1].end - got[-1].start == dt.timedelta(minutes=30)
        assert (10, 0) not in starts and (11, 0) not in starts


def test_the_five_minute_bars_disagreed_with_the_bots_own_aggregator():
    # tbot.data.bar_aggregate builds 3/5/10-minute bars for the live book. Where the two
    # overlap (5 minutes) they must make the same bars, holes included.
    from tbot.data.bar_aggregate import aggregate_bars

    mins = minute_bars(SUMMER, skip=[7, 200])
    bot = [BotBar(ts=m.start, open=m.open, high=m.high, low=m.low, close=m.close,
                  volume=m.volume) for m in mins]
    theirs = aggregate_bars(bot, 5, now=_eod(SUMMER), is_final=lambda ts: True).bars
    mine = B.aggregate(mins, 5, now=_eod(SUMMER))
    assert len(mine) == 76 and [b.ts for b in theirs] == [b.start for b in mine]
    for a, b in zip(theirs, mine, strict=True):
        assert (a.open, a.high, a.low, a.close, a.volume) == (b.open, b.high, b.low, b.close,
                                                              b.volume)


@pytest.mark.parametrize("n,missing", [(5, 7), (15, 20), (30, 45), (60, 100)])
def test_a_bucket_that_was_missing_a_minute_was_filled(n, missing):
    day = SUMMER
    full = B.aggregate(minute_bars(day), n, now=_eod(day))
    holed = B.aggregate(minute_bars(day, skip=[missing]), n, now=_eod(day))
    lost = _at(day, 9, 30) + missing * AFTER
    assert len(holed) == len(full) - 1, "exactly the bucket holding the hole is dropped"
    assert all(not (b.start <= lost < b.end) for b in holed), "a bucket spanning the hole survived"
    kept = {b.start for b in holed}
    assert kept == {b.start for b in full if not (b.start <= lost < b.end)}


def test_an_early_close_session_kept_a_bar_past_13_00():
    s = _at(EARLY, 9, 30)
    mins = minute_bars(EARLY)
    assert len(mins) == 210, "13:00 close: 210 one-minute bars"
    # Stray minutes after the early close must not become bars.
    stray = [Bar(start=_at(EARLY, 13, 0) + i * AFTER, end=_at(EARLY, 13, 1) + i * AFTER,
                 open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0) for i in range(180)]
    for n, count in ((5, 42), (15, 14), (30, 7), (60, 4)):
        got = B.aggregate([*mins, *stray], n, now=_eod(EARLY))
        assert len(got) == count, (n, len(got))
        assert max(b.end for b in got) == _at(EARLY, 13, 0), n
        assert got[0].start == s
    last60 = B.aggregate(mins, 60, now=_eod(EARLY))[-1]
    assert (last60.start, last60.end) == (_at(EARLY, 12, 30), _at(EARLY, 13, 0))


def test_a_bar_that_had_not_closed_was_returned():
    mins = minute_bars(SUMMER)
    now = _at(SUMMER, 10, 14, 30)            # the 10:14 minute ends at 10:15: still forming
    got = B.aggregate(mins, 15, now=now)
    assert max(b.end for b in got) == _at(SUMMER, 10, 0), "the 10:00-10:15 bucket was still forming"
    now = _at(SUMMER, 10, 15, 0)
    assert max(b.end for b in B.aggregate(mins, 15, now=now)) == _at(SUMMER, 10, 15)


def test_extended_hours_minutes_leaked_into_a_session_bar():
    mins = minute_bars(SUMMER)
    pre = Bar(start=_at(SUMMER, 9, 29), end=_at(SUMMER, 9, 30), open=500, high=500, low=500,
              close=500, volume=1.0)
    post = Bar(start=_at(SUMMER, 16, 0), end=_at(SUMMER, 16, 1), open=500, high=500, low=500,
               close=500, volume=1.0)
    got = B.aggregate([pre, *mins, post], 5, now=_eod(SUMMER))
    assert len(got) == 78
    assert max(b.high for b in got) < 200, "a pre- or post-market print reached a session bar"
    assert got[0].start == _at(SUMMER, 9, 30) and got[-1].end == _at(SUMMER, 16, 0)


def test_a_bucket_was_not_the_first_open_the_last_close_the_extremes_and_the_volume():
    mins = minute_bars(SUMMER)
    first5 = B.aggregate(mins, 5, now=_eod(SUMMER))[0]
    chunk = mins[:5]
    assert first5.open == chunk[0].open
    assert first5.close == chunk[-1].close
    assert first5.high == max(c.high for c in chunk)
    assert first5.low == min(c.low for c in chunk)
    assert first5.volume == sum(c.volume for c in chunk)


def test_a_non_trading_day_or_a_holiday_became_bars():
    labor_day = dt.date(2026, 9, 7)
    saturday = dt.date(2026, 10, 31)
    for d in (labor_day, saturday):
        s = _at(d, 9, 30)
        fake = [Bar(start=s + i * AFTER, end=s + (i + 1) * AFTER, open=1, high=1, low=1,
                    close=1, volume=1) for i in range(390)]
        assert B.aggregate(fake, 5, now=_eod(d)) == []
        assert B.daily_from_minutes(fake, now=_eod(d)) == []


def test_a_malformed_minute_was_patched_instead_of_dropping_its_bucket():
    mins = minute_bars(SUMMER)
    nan = Bar(start=mins[3].start, end=mins[3].end, open=float("nan"), high=1.0, low=1.0,
              close=1.0, volume=1.0)
    long_bar = Bar(start=mins[12].start, end=mins[12].start + 2 * AFTER, open=1, high=1, low=1,
                   close=1, volume=1)
    mins[3] = nan
    mins[12] = long_bar
    got = B.aggregate(mins, 5, now=_eod(SUMMER))
    starts = {b.start for b in got}
    assert _at(SUMMER, 9, 30) not in starts, "a bucket holding a NaN minute was built"
    assert _at(SUMMER, 9, 40) not in starts, "a bucket holding a two-minute bar was built"
    assert len(got) == 76


def test_today_was_called_a_completed_session():
    mins = minute_bars(SUMMER)
    assert B.daily_from_minutes(mins, now=_at(SUMMER, 15, 59)) == []
    (d,) = B.daily_from_minutes(mins, now=_at(SUMMER, 16, 0))
    assert (d.start, d.end) == (_at(SUMMER, 9, 30), _at(SUMMER, 16, 0))
    assert d.open == mins[0].open and d.close == mins[-1].close
    assert d.high == max(m.high for m in mins) and d.low == min(m.low for m in mins)


def test_a_session_with_a_missing_minute_became_a_daily_bar():
    holed = minute_bars(SUMMER, skip=[200])
    assert B.daily_from_minutes(holed, now=_eod(SUMMER)) == []
    ok = minute_bars(SUMMER)
    assert len(B.daily_from_minutes(ok, now=_eod(SUMMER))) == 1


def test_an_early_close_session_needed_390_minutes_for_its_daily_bar():
    (d,) = B.daily_from_minutes(minute_bars(EARLY), now=_at(EARLY, 13, 0))
    assert d.end == _at(EARLY, 13, 0)


def _week(monday: dt.date) -> list[dt.date]:
    return [d for d in (monday + dt.timedelta(days=i) for i in range(5))
            if d in set(session_days(400, dt.date(2026, 12, 31)))]


def test_a_forming_week_was_returned_as_a_weekly_bar():
    days = _week(dt.date(2026, 10, 26))                       # Mon 26 - Fri 30 Oct
    assert len(days) == 5
    daily = daily_bars(days, [100.0 + i for i in range(5)])
    wed_close = _at(days[2], 16, 0)
    assert B.weekly_from_daily(daily[:3], now=wed_close) == []
    fri_open = _at(days[4], 10, 0)
    assert B.weekly_from_daily(daily, now=fri_open) == [], "Friday has not closed"
    (w,) = B.weekly_from_daily(daily, now=_at(days[4], 16, 0))
    assert (w.start, w.end) == (daily[0].start, daily[-1].end)
    assert w.open == daily[0].open and w.close == daily[-1].close
    assert w.high == max(d.high for d in daily) and w.low == min(d.low for d in daily)


def test_a_holiday_short_week_was_not_a_week():
    labor_week = _week(dt.date(2026, 9, 7))                   # Labor Day Monday: four sessions
    assert len(labor_week) == 4 and labor_week[0] == dt.date(2026, 9, 8)
    daily = daily_bars(labor_week, [100.0, 101.0, 102.0, 103.0])
    (w,) = B.weekly_from_daily(daily, now=_eod(labor_week[-1]))
    assert w.start == daily[0].start and w.end == daily[-1].end
    # Good Friday 2026-04-03: the week ends on Thursday 2 April.
    gf = _week(dt.date(2026, 3, 30))
    assert gf[-1] == dt.date(2026, 4, 2) and len(gf) == 4
    (w2,) = B.weekly_from_daily(daily_bars(gf, [1.0, 2.0, 3.0, 4.0]), now=_eod(gf[-1]))
    assert w2.end == _at(dt.date(2026, 4, 2), 16, 0)


def test_a_week_with_a_missing_session_was_built_from_the_rest():
    days = _week(dt.date(2026, 10, 26))
    daily = daily_bars(days, [100.0, 101.0, 102.0, 103.0, 104.0])
    del daily[2]
    assert B.weekly_from_daily(daily, now=_eod(days[-1])) == [], "a hole must not be filled"


def test_a_forming_daily_bar_reached_the_bar_set():
    days = list(session_days(60, SUMMER))
    daily = daily_bars(days, [100.0 + i for i in range(60)])
    mins = minute_bars(SUMMER)
    mid = _at(SUMMER, 11, 0)
    bs = B.build_barset(mins[:90], daily, now=mid)
    assert bs.bars["1d"][-1].start.astimezone(ET).date() == days[-2], \
        "today's daily bar is not closed until the session ends"
    assert len(bs.bars["1d"]) == 59
    after = B.build_barset(mins, daily, now=_eod(SUMMER))
    assert len(after.bars["1d"]) == 60


def test_a_daily_bar_with_an_early_end_stamp_was_called_a_completed_session():
    # A source that stamps a daily bar's end at the open (or at midnight) must not make a
    # session that is still trading look finished: the calendar decides, not the stamp.
    days = list(session_days(60, SUMMER))
    daily = daily_bars(days, [100.0 + i for i in range(60)])
    daily[-1] = dataclasses.replace(daily[-1], end=_at(SUMMER, 9, 30))
    bs = B.build_barset(minute_bars(SUMMER)[:90], daily, now=_at(SUMMER, 11, 0))
    assert len(bs.bars["1d"]) == 59, "today's bar is not closed until the session ends"
    week = _week(dt.date(2026, 10, 26))
    bars = daily_bars(week, [100.0, 101.0, 102.0, 103.0, 104.0])
    assert len(B.weekly_from_daily(bars, now=_at(week[-1], 16, 0))) == 1, "fixture: a real week"
    bars[-1] = dataclasses.replace(bars[-1], end=_at(week[-1], 9, 30))
    assert B.weekly_from_daily(bars, now=_at(week[-1], 11, 0)) == [], \
        "Friday is still trading: the week is not complete"
    # And not after the bell either: a daily bar must carry its session's own close, so a bar
    # stamped otherwise is dropped and the week has a hole in it, not a Friday.
    assert B.weekly_from_daily(bars, now=_at(week[-1], 16, 0)) == []


def test_extended_hours_minutes_reached_the_one_minute_series():
    pre = Bar(start=_at(SUMMER, 9, 29), end=_at(SUMMER, 9, 30), open=500, high=500, low=500,
              close=500, volume=1.0)
    post = Bar(start=_at(SUMMER, 16, 0), end=_at(SUMMER, 16, 1), open=500, high=500, low=500,
               close=500, volume=1.0)
    bs = B.build_barset([pre, *minute_bars(SUMMER), post], [], now=_eod(SUMMER))
    assert len(bs.bars["1m"]) == 390 and max(b.high for b in bs.bars["1m"]) < 200
    assert bs.bars["1m"][0].start == _at(SUMMER, 9, 30)


def test_the_bar_set_carried_a_bar_that_had_not_closed():
    mins = minute_bars(SUMMER)
    now = _at(SUMMER, 10, 14, 30)
    bs = B.build_barset(mins, [], now=now)
    assert bs.as_of == now and bs.market_date == SUMMER
    assert set(bs.bars) == {"1m", "5m", "15m", "30m", "60m", "1d", "1w"}
    for tf, series in bs.bars.items():
        assert all(b.end <= now for b in series), tf
    assert bs.bars["1m"][-1].end == _at(SUMMER, 10, 14)
    assert bs.bars["15m"][-1].end == _at(SUMMER, 10, 0)
    assert bs.bars["30m"][-1].end == _at(SUMMER, 10, 0)
    assert bs.bars["60m"] == [], "the 09:30-10:30 bar closes at 10:30"


def test_the_market_date_of_the_bar_set_was_the_utc_date():
    mins = minute_bars(SUMMER)
    late = dt.datetime(2026, 10, 27, 21, 34, tzinfo=ET)       # 01:34 UTC the next day
    for now in (late, late.astimezone(dt.UTC)):
        bs = B.build_barset(mins, [], now=now)
        assert bs.market_date == SUMMER, "the market's date is Eastern, never UTC"


def test_the_stale_reason_was_dropped_by_the_bar_set():
    bs = B.build_barset(minute_bars(SUMMER), [], now=_eod(SUMMER), stale="feed 9 minutes old")
    assert bs.stale == "feed 9 minutes old"
    assert B.build_barset(minute_bars(SUMMER), [], now=_eod(SUMMER)).stale is None


def test_a_bar_size_the_grid_does_not_support_was_accepted():
    with pytest.raises(ValueError, match="minutes_per_bar"):
        B.aggregate(minute_bars(SUMMER), 10, now=_eod(SUMMER))


# ------------------------------------------------------------ prices that are not prices
BAD_PRICES = {"zero": 0.0, "negative": -5.0, "sentinel": 9.223372036854776e9,
              "nan": float("nan"), "infinite": float("inf")}


@pytest.mark.parametrize("o,h,lo,c,ok", [
    (100.0, 101.0, 99.0, 100.5, True),
    (0.01, 0.02, 0.01, 0.015, True),
    (B.SENTINEL_CEILING_DOLLARS, B.SENTINEL_CEILING_DOLLARS, B.SENTINEL_CEILING_DOLLARS,
     B.SENTINEL_CEILING_DOLLARS, True),                           # the ceiling itself is a price
    (100.0, 101.0, 100.0, 101.0, True),                           # low equal to open is fine
    (100.0, 101.0, 99.0, 0.0, False),                             # a zero close
    (0.0, 101.0, 99.0, 100.0, False),
    (100.0, 101.0, 0.0, 100.0, False),                            # a zero low: the division
    (100.0, 101.0, -1.0, 100.0, False),
    (100.0, 9.223372036854776e9, 99.0, 100.0, False),             # a vendor's undefined price
    (100.0, B.SENTINEL_CEILING_DOLLARS * 1.0001, 99.0, 100.0, False),
    (100.0, 101.0, 99.0, float("nan"), False),
    (100.0, float("inf"), 99.0, 100.0, False),
    (100.0, 99.0, 101.0, 100.0, False),                           # low above high
])
def test_a_price_that_was_not_a_price_was_accepted(o, h, lo, c, ok):
    assert B.price_ok(o, h, lo, c) is ok


def test_the_sentinel_ceiling_drifted_from_the_backtests():
    # backtest.SENTINEL_CEILING_DOLLARS (group G2) reads the recorded tape with the same line.
    # The backtest and the live path must agree on what a price is: change both together.
    assert B.SENTINEL_CEILING_DOLLARS == 1e6


@pytest.mark.parametrize("what", sorted(BAD_PRICES))
@pytest.mark.parametrize("field", ["open", "high", "low", "close"])
def test_a_zero_or_sentinel_print_became_a_minute_bar(what, field):
    mins = minute_bars(SUMMER)
    mins[7] = dataclasses.replace(mins[7], **{field: BAD_PRICES[what]})
    got = B.aggregate(mins, 5, now=_eod(SUMMER))
    assert len(got) == 77, "exactly the 09:35 bucket, which holds minute 7, is dropped"
    assert _at(SUMMER, 9, 35) not in {b.start for b in got}
    assert B.daily_from_minutes(mins, now=_eod(SUMMER)) == [], "a session with a bad minute"
    one = B.build_barset(mins, [], now=_eod(SUMMER)).bars["1m"]
    assert len(one) == 389 and all(b.high <= B.SENTINEL_CEILING_DOLLARS for b in one)
    assert all(b.low > 0 for b in one)


@pytest.mark.parametrize("what", sorted(BAD_PRICES))
def test_a_zero_or_sentinel_print_became_a_daily_bar(what):
    days = list(session_days(60, SUMMER))
    daily = daily_bars(days, [100.0 + i for i in range(60)])
    daily[30] = dataclasses.replace(daily[30], close=BAD_PRICES[what])
    got = B.build_barset([], daily, now=_eod(SUMMER)).bars["1d"]
    assert len(got) == 59 and days[30] not in {b.start.astimezone(ET).date() for b in got}
    week = _week(dt.date(2026, 10, 26))
    bars = daily_bars(week, [100.0, 101.0, 102.0, 103.0, 104.0])
    bars[2] = dataclasses.replace(bars[2], low=BAD_PRICES[what])
    assert B.weekly_from_daily(bars, now=_eod(week[-1])) == [], "a week with a hole is no week"


# --------------------------------------------------------- what the adapters are handed
def _bot_series(interval: str, step: dt.timedelta) -> BarSeries:
    bot = [BotBar(ts=_at(SUMMER, 9, 30) + step * i, open=1.0, high=1.0, low=1.0, close=1.0,
                  volume=1.0) for i in range(4)]
    return BarSeries(symbol="TSLA", interval=interval, bars=bot)


def test_a_bar_series_of_another_interval_was_read_as_one_minute_bars():
    # A 5-minute bar stamped 09:30 was called closed at 09:31: four minutes of look-ahead.
    five = dt.timedelta(minutes=5)
    for interval, step in (("5m", five), ("15m", 3 * five), ("1h", 12 * five),
                           ("1d", dt.timedelta(days=1))):
        with pytest.raises(ValueError, match="1-minute"):
            B.from_bot_bars(_bot_series(interval, step))
    assert len(B.from_bot_bars(_bot_series("1m", AFTER))) == 4
    assert len(B.from_bot_bars(_bot_series(" 1M ", AFTER))) == 4, "the series' own reading"
    # The label is what the caller asked the vendor for: a wrong label is refused too, and an
    # unreadable one falls back on the spacing of the bars (BarSeries.interval_s).
    with pytest.raises(ValueError, match="1-minute"):
        B.from_bot_bars(_bot_series("5m", AFTER))
    with pytest.raises(ValueError, match="1-minute"):
        B.from_bot_bars(_bot_series("bars", five))
    assert len(B.from_bot_bars(_bot_series("bars", AFTER))) == 4
    with pytest.raises(ValueError, match="1-minute"):                  # an empty one as well
        B.from_bot_bars(BarSeries(symbol="TSLA", interval="5m", bars=[]))


def test_a_daily_bar_stamped_at_utc_midnight_was_dated_a_session_early():
    days = list(session_days(6, dt.date(2026, 10, 30)))               # Fri 23 .. Fri 30 Oct
    good = daily_bars(days, [100.0 + i for i in range(6)])
    midnight = [dt.datetime(d.year, d.month, d.day, tzinfo=dt.UTC) for d in days]
    utc = [dataclasses.replace(b, start=m, end=m + dt.timedelta(days=1))
           for b, m in zip(good, midnight, strict=True)]
    now = _eod(dt.date(2026, 10, 30))
    kept = B.build_barset([], good, now=now).bars["1d"]
    assert [b.start.astimezone(ET).date() for b in kept] == days
    assert B.build_barset([], utc, now=now).bars["1d"] == [], \
        "a row that is not stamped with its session's open and close is dropped, never re-dated"
    assert B.weekly_from_daily(utc, now=now) == []
    # Either half of the stamp wrong is enough to drop the row.
    late_start = [dataclasses.replace(b, start=b.start + AFTER) for b in good]
    early_end = [dataclasses.replace(b, end=b.end - AFTER) for b in good]
    assert B.build_barset([], late_start, now=now).bars["1d"] == []
    assert B.build_barset([], early_end, now=now).bars["1d"] == []
    # Stamped right in another zone is the same instant, and is kept (stamped Eastern).
    zoned = [dataclasses.replace(b, start=b.start.astimezone(dt.UTC), end=b.end.astimezone(dt.UTC))
             for b in good]
    got = B.build_barset([], zoned, now=now).bars["1d"]
    assert [b.start for b in got] == [b.start for b in good]
    assert all(b.start.utcoffset() == dt.timedelta(hours=-4) for b in got)


# -------------------------------------------------------------------------- real bars
def test_the_last_five_real_minutes_made_one_five_minute_bar():
    # Five RECORDED Webull minutes (19:55Z-19:59Z, 24 Sep 2026, the last five of the session),
    # read by the repository's own row reader, not typed in. They make exactly one complete
    # 5-minute bar, 15:55-16:00 Eastern, and none of them is dropped as "not a price".
    raw = json.loads((Path(__file__).parent / "fixtures"
                      / "webull_stock_bars_1m_recorded_2026-09-24.json").read_text())
    rows = raw["body"]["result"][0]["result"]
    bot = sorted((b for b in map(_bar_from_row, rows) if b is not None), key=lambda b: b.ts)
    assert len(bot) == 5
    day = dt.date(2026, 9, 24)
    minutes = B.from_bot_bars(BarSeries(symbol="TSLA", interval="1m", bars=bot))
    assert minutes[0].start == _at(day, 15, 55) and minutes[-1].end == _at(day, 16, 0)
    assert all(B.price_ok(m.open, m.high, m.low, m.close) for m in minutes)
    (bar,) = B.aggregate(minutes, 5, now=_at(day, 17))
    assert (bar.start, bar.end) == (_at(day, 15, 55), _at(day, 16, 0))
    assert (bar.open, bar.high, bar.low, bar.close) == (379.68, 379.75, 377.66, 377.94)
    assert bar.volume == 162616 + 110757 + 87585 + 159318 + 1883882
    assert B.aggregate(minutes[:4], 5, now=_at(day, 17)) == [], "four minutes are not a bar"
    assert len(B.build_barset(minutes, [], now=_at(day, 17)).bars["1m"]) == 5
