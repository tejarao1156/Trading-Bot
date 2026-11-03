"""The 18 strategy-space signals: each test is named after the mistake it catches.

Rules under test (docs/strategy-space.md section 2): closed bars only; warm-up refuses with
a reason; the fire rule is edge-triggered (a fire repeated while the condition stayed true,
a re-cross that did not fire again); the put side is the mirror of the call side; the
indicators are the gallery's own (hand-computed oracles, and pandas re-typed from the
gallery source); `evaluate` and `history_fires` are one rule with two call paths.

Fixtures (tests/strategy_space_support.py) are seeded and use the exchange calendar.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
from collections.abc import Mapping, Sequence

import pandas as pd
import pytest

import tbot
from tbot.market_calendar import session_for
from tbot.strategy_space import signals as S
from tbot.strategy_space.catalog import SPECS, spec
from tbot.strategy_space.types import SIDES, Bar, BarSet, Fire
from tests.strategy_space_support import (
    ET,
    barset_as_of,
    daily_bar,
    daily_bars,
    daily_fixture,
    intraday_fixture,
    minute_bars,
    session_days,
)

SPEC_IDS = [s.strategy_id for s in SPECS]
SHORT_FIXTURE = {"S-PULLBACK", "S-BRK20D", "S-BRK12M30", "S-EMA921M1"}
LABEL = {"1m": "1-minute", "5m": "5-minute", "15m": "15-minute", "30m": "30-minute",
         "60m": "60-minute", "1d": "daily", "1w": "weekly"}
MONDAY = dt.date(2026, 10, 26)


def _fixture(s):
    if s.timeframe in ("1d", "1w"):
        return daily_fixture()
    return intraday_fixture(5, 14 if s.strategy_id in SHORT_FIXTURE else 40)


def _set(bars: Mapping[str, Sequence[Bar]], t: dt.datetime) -> BarSet:
    return BarSet(as_of=t, market_date=t.astimezone(ET).date(), bars=barset_as_of(bars, t))


def _at(day: dt.date, hh: int, mm: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)


def _five_minute(closes: Sequence[float], day: dt.date = MONDAY) -> list[Bar]:
    """5-minute bars from 09:30 Eastern on one session (at most 78)."""
    assert len(closes) <= 78
    out = []
    for i, c in enumerate(closes):
        start = _at(day, 9, 30) + dt.timedelta(minutes=5 * i)
        out.append(Bar(start=start, end=start + dt.timedelta(minutes=5), open=c, high=c, low=c,
                       close=c, volume=1.0))
    return out


def test_the_import_came_from_this_worktree():
    print(tbot.__file__)
    assert "strategy_space" in S.__file__


# ------------------------------------------------------------- one rule, two call paths
@pytest.mark.parametrize("strategy_id", SPEC_IDS)
def test_the_two_paths_disagreed(strategy_id):
    """`evaluate` on the bars known at `t` fires iff `history_fires` holds a fire at `t`."""
    s = spec(strategy_id)
    fx = _fixture(s)
    fires = S.history_fires(s, fx)
    keys = {(f.side, f.bar_end) for f in fires}
    for side in SIDES:
        assert sum(1 for f in fires if f.side == side) >= 2, f"{side} fixture too weak"
    ends = [b.end for b in fx[s.timeframe]]
    pick: set[dt.datetime] = set(ends[:: max(1, len(ends) // 30)])
    for side in SIDES:
        ts = [f.bar_end for f in fires if f.side == side]
        for t in ts[:4] + ts[-4:]:
            pick.add(t)
            i = ends.index(t)
            if i:
                pick.add(ends[i - 1])
    checked_fire = checked_quiet = 0
    for t in sorted(pick):
        call, put = S.evaluate(s, _set(fx, t))
        for r in (call, put):
            assert (r.strategy_id, r.side, r.timeframe) == (s.strategy_id, r.side, s.timeframe)
            if r.refused:
                assert (r.side, t) not in keys, (t, r.side, r.refused)
                continue
            assert r.bar_end == t, (t, r.bar_end)
            assert r.fired == ((r.side, t) in keys), (strategy_id, t, r.side, r.fired)
            checked_fire += r.fired
            checked_quiet += not r.fired
    assert checked_fire >= 4 and checked_quiet >= 10


def test_history_fires_listed_the_newest_first_or_unsorted():
    fx = daily_fixture()
    fires = S.history_fires(spec("S-SMA2050D"), fx)
    assert fires == sorted(fires, key=lambda f: (f.bar_end, f.side))
    assert all(isinstance(f, Fire) and f.bar_end.tzinfo is not None for f in fires)
    assert all(f.strength is not None and f.strength > 0 for f in fires)


# ------------------------------------------------------------------------ the fire rule
def _rsi_fires(closes: Sequence[float]):
    s = spec("S-RSI30M5")
    bars = _five_minute(closes)
    fires = S.history_fires(s, {"5m": bars})
    return s, bars, [(f.side, bars.index(next(b for b in bars if b.end == f.bar_end)))
                     for f in fires]


def _down_run(extra: int = 25) -> list[float]:
    return [100.0 + i for i in range(30)] + [129.0 - 2 * i for i in range(1, extra + 1)]


def test_a_fire_repeated_while_the_condition_stayed_true():
    closes = _down_run()
    rsi = S._rsi_wilder(closes, 14)
    k = next(i for i, v in enumerate(rsi) if v is not None and v < 30)
    assert all(v < 30 for v in rsi[k:k + 6]), "fixture: RSI must stay under 30 for 6 bars"
    s, bars, fires = _rsi_fires(closes)
    assert fires == [("call", k)], "RSI under 30 for many bars fires once, on the first"
    for j in range(k + 1, k + 6):
        call, _put = S.evaluate(s, _set({"5m": bars}, bars[j].end))
        assert call.refused is None and not call.fired and call.values["rsi"] < 30
        assert "already held" in call.note


def _bounce() -> tuple[list[float], int]:
    base = _down_run()
    rsi = S._rsi_wilder(base, 14)
    k = next(i for i, v in enumerate(rsi) if v is not None and v < 30)
    head = base[:k + 1]
    for up in (0.5, 1, 2, 3, 4, 6, 8, 12, 16, 20, 30):
        for down in (1, 2, 3, 4, 6, 8, 12, 16, 20, 30, 40):
            closes = [*head, head[-1] + up, head[-1] + up - down]
            r = S._rsi_wilder(closes, 14)
            if r[k + 1] > 30 > r[k + 2]:
                return closes, k
    raise AssertionError("no 29, 31, 29 pattern found")


def test_a_re_cross_did_not_fire_again():
    closes, k = _bounce()
    rsi = S._rsi_wilder(closes, 14)
    assert rsi[k] < 30 < rsi[k + 1] and rsi[k + 2] < 30       # 29, 31, 29
    _s, _bars, fires = _rsi_fires(closes)
    assert fires == [("call", k), ("call", k + 2)], "a bar above 30 re-arms the signal"


def test_the_first_readable_bar_fired_without_an_earlier_reading():
    # A series that only falls: RSI is under 30 on its FIRST readable bar and stays there.
    closes = [200.0 - i for i in range(40)]
    s, bars, fires = _rsi_fires(closes)
    assert fires == [], "no bar ever had a known-false predecessor, so no cross exists"
    first = S.evaluate(s, _set({"5m": bars}, bars[14].end))[0]      # the 15th bar: first RSI
    assert first.refused is None and first.values["rsi"] < 30
    assert not first.fired and "first readable bar" in first.note
    daily = daily_bars(session_days(15), [200.0 - i for i in range(15)])
    d15 = S.evaluate(spec("S-RSI35D"), BarSet(daily[-1].end, daily[-1].end.date(),
                                              {"1d": daily}))[0]
    assert d15.refused is None and not d15.fired and "first readable bar" in d15.note


def test_the_unknown_bar_before_a_reading_was_treated_as_false():
    # SMA20 above SMA50 from the first bar both exist: no cross, even though "false" would
    # fire. 51 rising closes; the 51st bar has a readable predecessor (SMA50 exists at 50).
    closes = [100.0 + i for i in range(51)]
    daily = daily_bars(session_days(51), closes)
    s = spec("S-SMA2050D")
    assert S.history_fires(s, {"1d": daily}) == []
    call, put = S.evaluate(s, BarSet(daily[-1].end, daily[-1].end.date(), {"1d": daily}))
    assert call.refused is None and not call.fired and call.values["sma20"] > call.values["sma50"]
    assert not put.fired
    # And a genuine cross on the 51st bar IS allowed: the table's 51 is the first cross bar.
    flat_then_up = [100.0] * 50 + [160.0]
    daily = daily_bars(session_days(51), flat_then_up)
    fires = S.history_fires(s, {"1d": daily})
    assert [(f.side, f.bar_end) for f in fires] == [("call", daily[-1].end)]


def test_a_cross_through_equal_values_fired_both_ways():
    # SMA20 == SMA50 on a flat tape: neither side holds (the source compares strictly).
    daily = daily_bars(session_days(80), [100.0] * 80)
    assert S.history_fires(spec("S-SMA2050D"), {"1d": daily}) == []


# ------------------------------------------------------------------------------ warm-up
WARM_TF = {"S-PULLBACK": "1d", "S-BRK20D": "1d", "S-BRK12M30": "30m", "S-RSI35W": "1d"}


@pytest.mark.parametrize("strategy_id", SPEC_IDS)
def test_a_signal_fired_during_warm_up(strategy_id):
    s = spec(strategy_id)
    fx = dict(_fixture(s))
    tf = WARM_TF.get(strategy_id, s.timeframe)
    short = s.warmup_bars - 1
    fx[tf] = fx[tf][:short]
    t = fx["1m"][-1].end if s.timeframe == "1m" else fx[tf][-1].end
    call, put = S.evaluate(s, BarSet(as_of=t, market_date=t.date(), bars=fx))
    for r in (call, put):
        assert r.fired is False
        assert r.refused == f"warm-up: need {s.warmup_bars} {LABEL[tf]} bars, have {short}", \
            r.refused
    assert S.history_fires(s, fx) == []


def test_the_warm_up_reason_read_like_the_design_example():
    s = spec("S-SMA2050D")
    daily = daily_bars(session_days(40), [100.0 + i for i in range(40)])
    call, _ = S.evaluate(s, BarSet(daily[-1].end, daily[-1].end.date(), {"1d": daily}))
    assert call.refused == "warm-up: need 51 daily bars, have 40"
    assert call.bar_end == daily[-1].end


@pytest.mark.parametrize("strategy_id", [i for i in SPEC_IDS if i not in
                                         {"S-PULLBACK", "S-BRK20D", "S-BRK12M30", "S-RSI35W"}])
def test_a_reading_was_refused_after_warm_up_ended(strategy_id):
    s = spec(strategy_id)
    fx = dict(_fixture(s))
    fx[s.timeframe] = fx[s.timeframe][:s.warmup_bars]
    t = fx[s.timeframe][-1].end
    for r in S.evaluate(s, BarSet(as_of=t, market_date=t.date(), bars=fx)):
        assert r.refused is None, (strategy_id, r.refused)
        assert r.bar_end == t


# -------------------------------------------------------------- closed bars, clocks, stale
@pytest.mark.parametrize("strategy_id", ["S-SMA2050D", "S-RSI30M5", "S-EMA921M1", "S-BB20D"])
def test_a_signal_used_a_bar_that_had_not_closed(strategy_id):
    s = spec(strategy_id)
    fx = _fixture(s)
    fires = [f for f in S.history_fires(s, fx) if f.side == "call"]
    f = fires[len(fires) // 2]
    ends = [b.end for b in fx[s.timeframe]]
    i = ends.index(f.bar_end)
    before = ends[i - 1]
    # The caller wrongly includes the forming bar (the fire bar) in a set stamped one bar earlier.
    upto = {tf: [b for b in series if b.end <= f.bar_end] for tf, series in fx.items()}
    leaked = BarSet(as_of=before, market_date=before.astimezone(ET).date(), bars=upto)
    call, _ = S.evaluate(s, leaked)
    assert call.bar_end == before and not call.fired, "the forming bar was read"
    clean = S.evaluate(s, _set(fx, before))
    assert S.evaluate(s, leaked) == clean, "a forming bar changed the answer"
    assert S.evaluate(s, _set(fx, f.bar_end))[0].fired


def test_a_naive_clock_was_accepted():
    s = spec("S-SMA2050D")
    daily = daily_bars(session_days(60), [100.0 + i for i in range(60)])
    naive = BarSet(as_of=dt.datetime(2026, 10, 30, 20, 0), market_date=dt.date(2026, 10, 30),
                   bars={"1d": daily})
    with pytest.raises(ValueError, match="timezone-aware"):
        S.evaluate(s, naive)
    fire = Fire("S-SMA2050D", "call", dt.datetime(2026, 10, 30, 16, 0))
    with pytest.raises(ValueError, match="timezone-aware"):
        S.actionable_at(s, fire, next_session_open=lambda d: None)


@pytest.mark.parametrize("strategy_id", SPEC_IDS)
def test_a_stale_bar_set_still_produced_a_reading(strategy_id):
    s = spec(strategy_id)
    fx = _fixture(s)
    t = fx[s.timeframe][-1].end
    bs = dataclasses.replace(_set(fx, t), stale="quote feed 9 minutes old")
    call, put = S.evaluate(s, bs)
    for r in (call, put):
        assert r.refused is not None and "quote feed 9 minutes old" in r.refused
        assert r.fired is False and r.values == {} and r.strength is None


def test_a_missing_timeframe_raised_into_the_cycle():
    s = spec("S-SMA2050D")
    t = dt.datetime(2026, 10, 30, 20, 0, tzinfo=ET)
    call, put = S.evaluate(s, BarSet(t, t.date(), {"5m": []}))
    assert call.refused == "no daily bars in the bar set" == put.refused
    with pytest.raises(ValueError, match="1d"):
        S.history_fires(s, {"5m": []})


def test_an_unknown_strategy_was_computed_as_something_else():
    bogus = dataclasses.replace(spec("S-SMA2050D"), strategy_id="S-NOPE")
    with pytest.raises(ValueError, match="unknown strategy"):
        S.history_fires(bogus, {"1d": []})


# -------------------------------------------------------------------------- the mirror
def _mirror(series: Sequence[Bar], k: float, *, reciprocal: bool = False) -> list[Bar]:
    out = []
    for b in series:
        if reciprocal:
            o, h, lo, c = k / b.open, k / b.low, k / b.high, k / b.close
        else:
            o, h, lo, c = k - b.open, k - b.low, k - b.high, k - b.close
        out.append(dataclasses.replace(b, open=o, high=h, low=lo, close=c))
    return out


LINEAR = ["S-SMA2050D", "S-SMA50200D", "S-MA63252D", "S-RSI35D", "S-RSI38D", "S-RSI40D",
          "S-RSI35W", "S-BB20D", "S-MACDD", "S-DON55D", "S-RSI30M5", "S-RSI35M15",
          "S-EMA921M1", "S-SMA1030H1"]


@pytest.mark.parametrize("strategy_id", LINEAR)
def test_the_put_side_was_not_the_mirror_of_the_call_side(strategy_id):
    s = spec(strategy_id)
    fx = _fixture(s)
    inv = dict(fx)
    primary = "1d" if s.timeframe == "1w" else s.timeframe
    inv[primary] = _mirror(fx[primary], 5000.0)
    orig, mirrored = S.history_fires(s, fx), S.history_fires(s, inv)
    for a, b in (("call", "put"), ("put", "call")):
        mine = [f.bar_end for f in orig if f.side == a]
        theirs = [f.bar_end for f in mirrored if f.side == b]
        assert len(mine) >= 2 and mine == theirs, (strategy_id, a, b, len(mine), len(theirs))


def test_the_momentum_put_side_was_not_the_mirror_of_the_call_side():
    s = spec("S-MOM126D")
    fx = daily_fixture()
    inv = {"1d": _mirror(fx["1d"], 10_000.0, reciprocal=True)}
    orig, mirrored = S.history_fires(s, fx), S.history_fires(s, inv)
    for a, b in (("call", "put"), ("put", "call")):
        assert ([f.bar_end for f in orig if f.side == a]
                == [f.bar_end for f in mirrored if f.side == b])
        assert sum(1 for f in orig if f.side == a) >= 2


# ----------------------------------------------------- levels read on 1-minute closes
def _next_session(last: Bar) -> dt.date:
    d = last.end.astimezone(ET).date() + dt.timedelta(days=1)
    while session_for(d) is None:
        d += dt.timedelta(days=1)
    return d


def _trend_daily(start: float, stop: float, n: int = 60, spread: float = 0.004) -> list[Bar]:
    days = session_days(n, dt.date(2026, 10, 23))
    closes = [start + (stop - start) * i / (n - 1) for i in range(n)]
    return daily_bars(days, closes, spread=spread)


def _day_path(prior: float, moves: dict[int, float], n: int = 390) -> list[float]:
    """Closes for one session: `prior` until a move index, then that factor of `prior`."""
    out, level = [], prior
    for i in range(n):
        if i in moves:
            level = moves[i] * prior
        out.append(level)
    return out


def _fire_minutes(s, daily, day, closes, side="call"):
    bars = {"1d": daily, "1m": minute_bars(day, closes)}
    return [bars["1m"].index(next(b for b in bars["1m"] if b.end == f.bar_end))
            for f in S.history_fires(s, bars) if f.side == side], bars


def test_the_pullback_put_side_used_the_calls_factor():
    s = spec("S-PULLBACK")
    up = _trend_daily(100.0, 160.0)
    day = _next_session(up[-1])
    prior = up[-1].close
    # Uptrend (prior close above SMA50): a 1% dip fires the CALL, a 1% rise does not fire a put.
    dip = _day_path(prior, {30: 0.9899})
    assert _fire_minutes(s, up, day, dip)[0] == [30]
    assert _fire_minutes(s, up, day, dip, "put")[0] == []
    ok = _day_path(prior, {30: 0.9901})
    assert _fire_minutes(s, up, day, ok)[0] == [], "0.9901 x the prior close is not a pullback"
    rise = _day_path(prior, {30: 1.0101})
    assert _fire_minutes(s, up, day, rise, "put")[0] == [], "a put needs a downtrend"
    # Downtrend: a 1% rise fires the PUT, a 1% dip does not fire a call.
    down = _trend_daily(160.0, 100.0)
    prior = down[-1].close
    day = _next_session(down[-1])
    assert _fire_minutes(s, down, day, _day_path(prior, {45: 1.0101}), "put")[0] == [45]
    assert _fire_minutes(s, down, day, _day_path(prior, {45: 1.0099}), "put")[0] == []
    assert _fire_minutes(s, down, day, _day_path(prior, {45: 0.9899}), "call")[0] == []


def test_the_pullback_reference_was_not_the_prior_close_and_its_sma50():
    s = spec("S-PULLBACK")
    up = _trend_daily(100.0, 160.0)
    day, prior = _next_session(up[-1]), up[-1].close
    closes = _day_path(prior, {30: 0.985})
    bars = {"1d": up, "1m": minute_bars(day, closes)[:31]}
    t = bars["1m"][-1].end
    call, put = S.evaluate(s, BarSet(t, day, bars))
    assert call.fired and not put.fired
    assert call.values["prior_close"] == pytest.approx(160.0)
    assert call.values["sma50"] == pytest.approx(sum(b.close for b in up[-50:]) / 50)
    assert call.values["threshold"] == pytest.approx(0.99 * 160.0)
    assert call.strength == pytest.approx((0.99 * 160.0 - closes[30]) / 160.0)
    assert call.strength > 0 > put.strength
    assert put.values["threshold"] == pytest.approx(1.01 * 160.0)


def test_the_pullback_fired_twice_in_one_session():
    s = spec("S-PULLBACK")
    up = _trend_daily(100.0, 160.0)
    day, prior = _next_session(up[-1]), up[-1].close
    closes = _day_path(prior, {30: 0.985, 60: 1.0, 90: 0.985, 120: 1.0, 150: 0.98})
    fired, bars = _fire_minutes(s, up, day, closes)
    assert fired == [30], "first time this session: later dips in the session do not fire"
    later = bars["1m"][90].end                                 # the second dip, still in force
    call, _ = S.evaluate(s, BarSet(later, day, barset_as_of(bars, later)))
    assert call.values["close"] <= call.values["threshold"] and not call.fired
    assert call.note == "holds; already fired earlier this session"
    both = [*up, daily_bar(day, closes[-1])]
    day2 = _next_session(both[-1])
    bars = {"1d": both, "1m": minute_bars(day, closes) + minute_bars(day2, _day_path(
        closes[-1], {10: 0.985}))}
    fires = S.history_fires(s, bars)
    assert [f.bar_end.astimezone(ET).date() for f in fires if f.side == "call"] == [day, day2]


def test_a_session_without_its_opening_minutes_fired_first_time():
    s = spec("S-PULLBACK")
    up = _trend_daily(100.0, 160.0)
    day, prior = _next_session(up[-1]), up[-1].close
    closes = _day_path(prior, {30: 0.985})
    late = minute_bars(day, closes)[15:]                       # the first 15 minutes are missing
    bars = {"1d": up, "1m": late}
    assert S.history_fires(s, bars) == []
    t = late[-1].end
    call, put = S.evaluate(s, BarSet(t, day, bars))
    assert call.refused == "the session's 1-minute bars do not start at the open" == put.refused


def test_a_daily_reference_from_the_wrong_session_was_used():
    s = spec("S-BRK20D")
    daily = _trend_daily(100.0, 160.0)
    stale = daily[:-1]                                          # the prior session's bar is missing
    day = _next_session(daily[-1])
    closes = _day_path(daily[-1].close, {30: 1.05})
    bars = {"1d": stale, "1m": minute_bars(day, closes)}
    assert S.history_fires(s, bars) == []
    t = bars["1m"][-1].end
    call, _ = S.evaluate(s, BarSet(t, day, bars))
    assert call.refused is not None and call.refused.startswith("no daily bar for the prior session")


def test_the_daily_breakout_used_the_highest_high_instead_of_the_highest_close():
    # Source O05 line 80: the level is the max CLOSE of the prior 20 sessions. Daily highs sit
    # 3% above the closes here, so a level built from highs would be 3% higher.
    s = spec("S-BRK20D")
    daily = _trend_daily(100.0, 160.0, spread=0.03)
    day, level = _next_session(daily[-1]), daily[-1].close      # max close of the last 20
    assert max(b.high for b in daily[-20:]) > 1.02 * level
    assert _fire_minutes(s, daily, day, _day_path(level, {20: 1.0021}))[0] == [20]
    assert _fire_minutes(s, daily, day, _day_path(level, {20: 1.0019}))[0] == []
    call, _ = S.evaluate(s, BarSet(
        minute_bars(day, _day_path(level, {20: 1.0021}))[20].end, day,
        {"1d": daily, "1m": minute_bars(day, _day_path(level, {20: 1.0021}))[:21]}))
    assert call.fired and call.values["level"] == pytest.approx(level)
    assert call.values["threshold"] == pytest.approx(1.002 * level)


def test_the_daily_breakout_put_side_used_the_calls_factor():
    s = spec("S-BRK20D")
    daily = _trend_daily(160.0, 100.0)
    day, low = _next_session(daily[-1]), daily[-1].close        # min close of the last 20
    assert _fire_minutes(s, daily, day, _day_path(low, {20: 0.9979}), "put")[0] == [20]
    assert _fire_minutes(s, daily, day, _day_path(low, {20: 0.9981}), "put")[0] == []
    assert _fire_minutes(s, daily, day, _day_path(low, {20: 0.9979}), "call")[0] == []


def _half_hours(day: dt.date, highs: Sequence[float], lows: Sequence[float]) -> list[Bar]:
    out = []
    for k, (h, lo) in enumerate(zip(highs, lows, strict=True)):
        start = _at(day, 9, 30) + dt.timedelta(minutes=30 * k)
        out.append(Bar(start=start, end=start + dt.timedelta(minutes=30), open=(h + lo) / 2,
                       high=h, low=lo, close=(h + lo) / 2, volume=1.0))
    return out


def test_a_30_minute_level_included_the_bucket_the_minute_belongs_to():
    s = spec("S-BRK12M30")
    prev = dt.date(2026, 10, 27)
    day = dt.date(2026, 10, 28)
    prior_bars = _half_hours(prev, [100.0] * 13, [99.0] * 13)         # highest high 100
    closes = [99.5] * 390
    closes[29] = 100.2                       # last minute of the 09:30 bucket: above 1.001 x 100
    minutes = minute_bars(day, closes)
    first_bucket = _half_hours(day, [100.21], [99.0])[0]              # contains that minute's high
    bars = {"1m": minutes, "30m": [*prior_bars, first_bucket]}
    fires = [f for f in S.history_fires(s, bars) if f.side == "call"]
    assert [f.bar_end for f in fires] == [minutes[29].end], \
        "the 09:30 bucket is still forming at its last minute: it is not a PRIOR bar"
    t = minutes[29].end
    call, _ = S.evaluate(s, BarSet(t, day, barset_as_of(bars, t)))
    assert call.fired and call.values["level"] == pytest.approx(100.0)
    assert call.values["threshold"] == pytest.approx(100.1)


def test_a_30_minute_level_used_a_close_or_the_wrong_factor():
    s = spec("S-BRK12M30")
    prev, day = dt.date(2026, 10, 27), dt.date(2026, 10, 28)
    prior_bars = _half_hours(prev, [100.0] * 12 + [101.0], [99.0] * 12 + [98.0])
    # prior 12 closed bars for the first bucket are bars 2..13 of the previous day: high 101, low 98
    for close, side, expect in ((101.102, "call", True), (101.099, "call", False),
                                (97.903, "put", False), (97.901, "put", True)):
        closes = [99.5] * 390
        closes[3] = close
        bars = {"1m": minute_bars(day, closes), "30m": prior_bars}
        got = [f for f in S.history_fires(s, bars) if f.side == side]
        assert bool(got) == expect, (close, side)
        if expect:
            assert [f.bar_end for f in got] == [bars["1m"][3].end]
    # Fewer than 12 prior bars: unreadable, with the reason.
    bars = {"1m": minute_bars(day, [99.5] * 390), "30m": prior_bars[:11]}
    t = bars["1m"][10].end
    call, _ = S.evaluate(s, BarSet(t, day, barset_as_of(bars, t)))
    assert call.refused == "warm-up: need 12 30-minute bars, have 11"


# --------------------------------------------------------------------- indicators
def test_sma_was_not_the_mean_of_the_last_n_closes():
    assert S._sma([1.0, 2.0, 3.0, 4.0, 5.0], 3) == [None, None, 2.0, 3.0, 4.0]


def test_rsi_was_not_wilder_smoothed_from_a_mean_seed():
    # Hand-computed, period 3. Changes +1, -.5, +1, -.5, +1.
    # idx3: avg_gain 2/3, avg_loss 1/6 -> RS 4 -> 80.
    # idx4: avg_gain 4/9, avg_loss 5/18 -> RS 1.6 -> 61.5385.
    # idx5: avg_gain 17/27, avg_loss 5/27 -> RS 3.4 -> 77.2727.
    got = S._rsi_wilder([10.0, 11.0, 10.5, 11.5, 11.0, 12.0], 3)
    assert got[:3] == [None, None, None]
    assert got[3] == pytest.approx(80.0)
    assert got[4] == pytest.approx(100 - 100 / 2.6)
    assert got[5] == pytest.approx(100 - 100 / 4.4)


def test_a_flat_window_read_100_instead_of_50_in_rsi():
    # Library kernel: no gain and no loss reads 50.0; no loss with a gain reads 100.0.
    assert S._rsi_wilder([5.0] * 20, 14)[14:] == [50.0] * 6
    assert S._rsi_wilder([float(i) for i in range(20)], 14)[14] == 100.0
    from tbot.compute.indicators import rsi as repo_rsi

    assert repo_rsi([5.0] * 20, 14, warmup=14)[14] == 100.0, "why the repository's is not reused"


def test_ewma_was_seeded_with_a_mean_in_the_pandas_construction():
    assert S._ewm_first_value([1.0, 2.0, 3.0], 3) == [1.0, 1.5, 2.25]
    x = [100 + math.sin(i / 3.0) * 7 + i * 0.1 for i in range(200)]
    for span in (3, 9, 12, 26):
        want = pd.Series(x).ewm(span=span, adjust=False).mean().tolist()
        assert S._ewm_first_value(x, span) == pytest.approx(want, rel=1e-12)


def test_macd_was_built_like_the_repository_not_like_the_gallery():
    # The gallery (W22 lines 49-52) re-typed with pandas; S-MACDD must agree to the last digit.
    s = spec("S-MACDD")
    fx = daily_fixture()
    close = pd.Series([b.close for b in fx["1d"]])
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    t = fx["1d"][-1].end
    call, _ = S.evaluate(s, _set(fx, t))
    assert call.values["macd"] == pytest.approx(macd.iloc[-1], rel=1e-9)
    assert call.values["signal"] == pytest.approx(sig.iloc[-1], rel=1e-9)
    # And every cross the pandas construction sees is a cross S-MACDD saw.
    up = (macd > sig).tolist()
    want = [fx["1d"][i].end for i in range(35, len(up)) if up[i] and not up[i - 1]]
    got = [f.bar_end for f in S.history_fires(s, fx) if f.side == "call"]
    assert got == want


def test_bollinger_used_the_population_deviation():
    # Closes alternate 10, 12 (20 bars): mean 11. Sample sd (ddof=1) = sqrt(20/19) = 1.02598;
    # population sd would be exactly 1.0 and put the lower band at 9.0, not 8.94803.
    s = spec("S-BB20D")
    closes = [10.0, 12.0] * 10
    daily = daily_bars(session_days(20), closes)
    call, put = S.evaluate(s, BarSet(daily[-1].end, daily[-1].end.date(), {"1d": daily}))
    assert call.values["sma20"] == pytest.approx(11.0)
    assert call.values["sd20"] == pytest.approx(math.sqrt(20 / 19))
    assert call.values["lower"] == pytest.approx(11.0 - 2 * math.sqrt(20 / 19))
    assert call.values["upper"] == pytest.approx(11.0 + 2 * math.sqrt(20 / 19))
    assert put.values == call.values
    # The rolling std of pandas (the gallery's, line 51) agrees on a long noisy series.
    fx = daily_fixture()
    c = pd.Series([b.close for b in fx["1d"]])
    want = c.rolling(20).std()
    mid = c.rolling(20).mean()
    t = fx["1d"][-1].end
    r = S.evaluate(s, _set(fx, t))[0]
    assert r.values["sd20"] == pytest.approx(want.iloc[-1], rel=1e-9)
    assert r.values["lower"] == pytest.approx(mid.iloc[-1] - 2 * want.iloc[-1], rel=1e-9)


def test_the_bollinger_close_was_compared_to_the_wrong_band():
    s = spec("S-BB20D")
    base = [10.0, 12.0] * 9 + [10.0]            # 19 bars; a 10.0 makes the 20th the first readable
    first = daily_bars(session_days(20), [*base, 8.0])
    call, put = S.evaluate(s, BarSet(first[-1].end, first[-1].end.date(), {"1d": first}))
    assert call.values["close"] < call.values["lower"], "fixture: the 20th close is under the band"
    assert not call.fired and not put.fired and "first readable bar" in call.note
    low = daily_bars(session_days(21), [*base, 10.0, 6.0])
    t = low[-1].end
    call, put = S.evaluate(s, BarSet(t, t.date(), {"1d": low}))
    assert call.fired and call.values["close"] < call.values["lower"] and not put.fired
    assert call.strength is not None and call.strength > 0 > put.strength
    high = daily_bars(session_days(21), [*base, 10.0, 16.0])
    call, put = S.evaluate(s, BarSet(t, t.date(), {"1d": high}))
    assert put.fired and not call.fired and put.values["close"] > put.values["upper"]
    mid = daily_bars(session_days(21), [*base, 10.0, 11.0])
    assert not any(r.fired for r in S.evaluate(s, BarSet(t, t.date(), {"1d": mid})))


def test_the_weekly_rsi_was_read_off_weekly_closes():
    # Source W03: RSI(14) of DAILY closes, read at each week's last close.
    s = spec("S-RSI35W")
    fx = daily_fixture()
    daily, weekly = fx["1d"], fx["1w"]
    rsi = S._rsi_wilder([b.close for b in daily], 14)
    at = {b.end: i for i, b in enumerate(daily)}
    sampled = [rsi[at[w.end]] for w in weekly]
    want = []
    for j in range(1, len(weekly)):
        if sampled[j] is not None and sampled[j - 1] is not None:
            if sampled[j] < 35 and not sampled[j - 1] < 35:
                want.append(("call", weekly[j].end))
            if sampled[j] > 65 and not sampled[j - 1] > 65:
                want.append(("put", weekly[j].end))
    got = sorted((f.side, f.bar_end) for f in S.history_fires(s, fx))
    assert got == sorted(want) and len(want) >= 20
    on_weekly = S._rsi_wilder([w.close for w in weekly], 14)
    differing = sum(1 for j, w in enumerate(weekly) if on_weekly[j] is not None
                    and sampled[j] is not None and abs(on_weekly[j] - sampled[j]) > 5)
    assert differing > 20, "weekly-close RSI and daily RSI at week ends must be different things"


def _ema_kernel(prices: Sequence[float], window: int) -> list[float | None]:
    """quantjourney_ti `_calculate_ema_numba` re-typed: a mean seed, then (p - prev) * k + prev."""
    out: list[float | None] = [None] * len(prices)
    k = 2.0 / (window + 1)
    prev = sum(prices[:window]) / window
    out[window - 1] = prev
    for i in range(window, len(prices)):
        prev = (prices[i] - prev) * k + prev
        out[i] = prev
    return out


def test_the_ema_cross_was_seeded_with_the_first_price():
    # Library kernel (W08 calls ti.EMA): the seed is the MEAN of the first n closes.
    assert S._ema_sma_seeded([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], 3) == [None, None, 2.0, 3.0, 4.0, 5.0]
    s = spec("S-EMA921M1")
    closes = [100.0 + i + (3.0 if i % 7 == 0 else 0.0) for i in range(60)]
    day = dt.date(2026, 10, 27)
    bars = minute_bars(day, [*closes, *([closes[-1]] * 330)])[:60]
    call, _ = S.evaluate(s, BarSet(bars[-1].end, day, {"1m": bars}))
    assert call.values["ema9"] == pytest.approx(_ema_kernel(closes, 9)[-1], rel=1e-12)
    assert call.values["ema21"] == pytest.approx(_ema_kernel(closes, 21)[-1], rel=1e-12)
    first_value = pd.Series(closes).ewm(span=21, adjust=False).mean().iloc[-1]
    assert abs(call.values["ema21"] - first_value) > 1e-3, "the seed must matter in this fixture"


def test_a_short_history_moved_an_ema_signal_more_than_documented():
    # signals.py documents: 300 bars is enough for the first-value-seeded MACD and the EMAs.
    fx = daily_fixture()
    s = spec("S-MACDD")
    t = fx["1d"][-1].end
    full = S.evaluate(s, _set(fx, t))[0]
    short = S.evaluate(s, _set({"1d": fx["1d"][-300:]}, t))[0]
    assert short.values["macd"] == pytest.approx(full.values["macd"], abs=1e-6)
    assert short.values["signal"] == pytest.approx(full.values["signal"], abs=1e-6)
    short220 = S.evaluate(s, _set({"1d": fx["1d"][-60:]}, t))[0]
    assert abs(short220.values["macd"] - full.values["macd"]) > 1e-6, \
        "the seed influence is real: 60 bars is not enough"
    im = intraday_fixture(5, 14)
    e = spec("S-EMA921M1")
    t = im["1m"][-1].end
    full = S.evaluate(e, _set(im, t))[0]
    short = S.evaluate(e, _set({"1m": im["1m"][-300:]}, t))[0]
    assert short.values["ema9"] == pytest.approx(full.values["ema9"], abs=1e-6)
    assert short.values["ema21"] == pytest.approx(full.values["ema21"], abs=1e-6)


def test_the_momentum_return_used_the_wrong_lookback():
    s = spec("S-MOM126D")
    closes = [90.0] + [100.0] * 125 + [101.0, 99.0, 102.0]       # 129 bars, indexes 0..128
    daily = daily_bars(session_days(len(closes)), closes)
    # idx126 is the first readable bar (126 sessions after the 90.0): +12.2%, no earlier reading.
    first = S.evaluate(s, BarSet(daily[126].end, daily[126].end.date(),
                                 {"1d": daily[:127]}))[0]
    assert first.refused is None and not first.fired
    assert first.values["close_back"] == 90.0 and first.values["return"] == pytest.approx(
        101.0 / 90.0 - 1.0)
    fires = S.history_fires(s, {"1d": daily})
    assert [(f.side, f.bar_end) for f in fires] == [("put", daily[127].end),
                                                    ("call", daily[128].end)]
    call, put = S.evaluate(s, BarSet(daily[128].end, daily[128].end.date(), {"1d": daily}))
    assert call.values["return"] == pytest.approx(0.02) and call.values["close_back"] == 100.0
    assert call.strength == pytest.approx(0.02) and put.strength == pytest.approx(-0.02)


def test_the_donchian_breakout_used_the_current_bar_in_its_own_level():
    s = spec("S-DON55D")
    n = 60
    closes = [100.0] * n
    daily = daily_bars(session_days(n + 1), [*closes, 100.5], spread=0.004)
    # highs are 100.4 (= 100 x 1.004): 100.5 is above the prior 55 highs.
    fires = S.history_fires(s, {"1d": daily})
    assert [(f.side, f.bar_end) for f in fires] == [("call", daily[-1].end)]
    call, _ = S.evaluate(s, BarSet(daily[-1].end, daily[-1].end.date(), {"1d": daily}))
    assert call.values["level"] == pytest.approx(100.4)
    below = daily_bars(session_days(n + 1), [*closes, 100.39], spread=0.004)
    assert S.history_fires(s, {"1d": below}) == []
    deep = daily_bars(session_days(n + 1), [*closes, 99.5], spread=0.004)
    assert [(f.side) for f in S.history_fires(s, {"1d": deep})] == ["put"]


def test_a_nan_price_poisoned_every_average_that_touched_it():
    s = spec("S-SMA2050D")
    closes = [100.0 + i for i in range(60)]
    daily = daily_bars(session_days(60), closes)
    daily[30] = dataclasses.replace(daily[30], close=float("nan"))
    t = daily[-1].end
    call, _ = S.evaluate(s, BarSet(t, t.date(), {"1d": daily}))
    usable = [c for i, c in enumerate(closes) if i != 30]
    assert call.refused is None, "a bar with no price is dropped, never carried or filled"
    assert call.values["sma50"] == pytest.approx(sum(usable[-50:]) / 50)
    assert call.values["sma20"] == pytest.approx(sum(usable[-20:]) / 20)


def test_a_utc_stamped_bar_changed_the_spelling_of_the_signal_key():
    s = spec("S-SMA2050D")
    eastern = daily_fixture()["1d"][:400]
    utc = [dataclasses.replace(b, start=b.start.astimezone(dt.UTC), end=b.end.astimezone(dt.UTC))
           for b in eastern]
    want = S.history_fires(s, {"1d": eastern})
    got = S.history_fires(s, {"1d": utc})
    assert want and [f.bar_end.isoformat() for f in got] == [f.bar_end.isoformat() for f in want]
    assert all(f.bar_end.isoformat()[-6:] in ("-04:00", "-05:00") for f in got)
    call, _ = S.evaluate(s, BarSet(utc[-1].end, utc[-1].end.date(), {"1d": utc}))
    assert call.bar_end.isoformat() == eastern[-1].end.isoformat()


@pytest.mark.parametrize("strategy_id", ["S-SMA2050D", "S-RSI35W", "S-MACDD"])
def test_a_lagging_daily_source_still_produced_a_reading(strategy_id):
    s = spec(strategy_id)
    fx = daily_fixture()
    daily, weekly = fx["1d"], fx["1w"]
    upto = daily[:-3]                                    # the last three sessions are unpublished
    bars = {"1d": upto, "1w": [w for w in weekly if w.end <= upto[-1].end]}
    last = daily[-1]                                     # Friday 2026-10-30
    after_close = last.end + dt.timedelta(minutes=10)
    call, put = S.evaluate(s, BarSet(after_close, after_close.date(), bars))
    want = (f"daily bars end at {upto[-1].start.date()}; the last completed session is "
            f"{last.start.date()}")
    assert call.refused == want == put.refused and not call.fired and call.bar_end is not None
    # The set is current at the close of its own newest bar, and over a weekend, and before
    # the next session has closed; it lags only once a later session has closed.
    cur = upto[-1].end
    assert S.evaluate(s, BarSet(cur, cur.date(), bars))[0].refused is None
    weekend = {"1d": daily, "1w": weekly}
    sat = dt.datetime(2026, 10, 31, 12, 0, tzinfo=ET)
    assert S.evaluate(s, BarSet(sat, sat.date(), weekend))[0].refused is None
    mon_open = dt.datetime(2026, 11, 2, 15, 59, tzinfo=ET)
    assert S.evaluate(s, BarSet(mon_open, mon_open.date(), weekend))[0].refused is None
    mon_close = dt.datetime(2026, 11, 2, 16, 0, tzinfo=ET)
    lag = S.evaluate(s, BarSet(mon_close, mon_close.date(), weekend))[0]
    assert lag.refused == ("daily bars end at 2026-10-30; the last completed session is "
                           "2026-11-02")


# ------------------------------------------------------------------- strengths, values
def test_the_reading_dropped_the_indicator_values_it_used():
    s = spec("S-RSI30M5")
    closes = _down_run()
    bars = _five_minute(closes)
    rsi = S._rsi_wilder(closes, 14)
    k = next(i for i, v in enumerate(rsi) if v is not None and v < 30)
    call, put = S.evaluate(s, _set({"5m": bars}, bars[k].end))
    assert call.fired and not put.fired
    assert call.values["rsi"] == pytest.approx(rsi[k]) and call.values["entry"] == 30.0
    assert put.values["entry"] == 70.0
    assert call.strength == pytest.approx((30.0 - rsi[k]) / 100.0) and call.strength > 0
    assert put.strength == pytest.approx((rsi[k] - 70.0) / 100.0) and put.strength < 0
    assert call.note == s.call_rule
    fire = S.history_fires(s, {"5m": bars})[0]
    assert fire.strength == pytest.approx(call.strength) and fire.note == s.call_rule


# ----------------------------------------------------------------------- actionable_at
def _next_open(day: dt.date) -> dt.datetime | None:
    d = day + dt.timedelta(days=1)
    for _ in range(10):
        s = session_for(d)
        if s is not None:
            return s.open
        d += dt.timedelta(days=1)
    return None


def test_an_intraday_fire_waited_for_the_next_session():
    s = spec("S-RSI30M5")
    f = Fire("S-RSI30M5", "call", _at(MONDAY, 10, 5))
    assert S.actionable_at(s, f, next_session_open=_next_open) == f.bar_end
    for sid in ("S-EMA921M1", "S-PULLBACK", "S-SMA1030H1", "S-BRK12M30"):
        g = Fire(sid, "put", _at(MONDAY, 11, 0))
        assert S.actionable_at(spec(sid), g, next_session_open=_next_open) == g.bar_end


def test_a_daily_fire_was_actionable_at_the_open_or_on_the_same_day():
    s = spec("S-SMA2050D")
    friday = dt.date(2026, 10, 30)
    f = Fire("S-SMA2050D", "call", _at(friday, 16, 0))
    got = S.actionable_at(s, f, next_session_open=_next_open)
    assert got == dt.datetime(2026, 11, 2, 9, 45, tzinfo=ET), "Monday 09:45, EST after the DST end"
    assert got.utcoffset() == dt.timedelta(hours=-5)
    weekly = Fire("S-RSI35W", "put", _at(friday, 16, 0))
    assert S.actionable_at(spec("S-RSI35W"), weekly, next_session_open=_next_open) == got
    assert S.actionable_at(s, f, next_session_open=lambda d: None) is None


def test_the_fire_market_date_was_the_utc_date():
    seen = []
    f = Fire("S-SMA2050D", "call", dt.datetime(2026, 10, 31, 2, 0, tzinfo=dt.UTC))   # 22:00 ET Fri
    S.actionable_at(spec("S-SMA2050D"), f,
                    next_session_open=lambda d: seen.append(d) or _next_open(d))
    assert seen == [dt.date(2026, 10, 30)], "the market's date is Eastern, never UTC"


def test_the_next_session_open_in_utc_changed_the_action_date():
    s = spec("S-SMA2050D")
    f = Fire("S-SMA2050D", "call", _at(dt.date(2026, 10, 30), 16, 0))
    utc_open = dt.datetime(2026, 11, 2, 14, 30, tzinfo=dt.UTC)            # 09:30 ET
    got = S.actionable_at(s, f, next_session_open=lambda d: utc_open)
    assert got == dt.datetime(2026, 11, 2, 9, 45, tzinfo=ET)
    with pytest.raises(ValueError, match="timezone-aware"):
        S.actionable_at(s, f, next_session_open=lambda d: dt.datetime(2026, 11, 2, 9, 30))
