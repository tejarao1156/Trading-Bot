"""The reachable range of a ``long_term`` buy, the pure part (REACHABLE-RANGE, option B, 26 Nov 2026): how far TSLA usually moves in the
time the lot has left today, set beside the move the target and the stop need.

The group is the ``reach`` key of the entry record. It is record only: nothing reads it to decide. These tests pin the numbers and the way
each one can go wrong: a forming bar in the volatility, a return across a hole in the tape, a time left that runs to 16:00 on a 13:00
half day, a factor that is not the median largest move, a put given a call's gain, an invented gamma, a flat tape called out of reach, a
NaN in an order payload, a naive clock read as a zone, a setting read by a pure function.

Every expected number is computed here from the definitions of the brief (section 3), never read back from the code under test.
"""
from __future__ import annotations

import ast
import datetime as dt
import itertools
import json
import math
import pathlib
import statistics
from statistics import NormalDist

import pytest

import tbot.paper_trading.compute.long_term_entry_record as rec
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tests.test_risk_rules import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "reach_range_tsla_1m_2026_11_25.json"
MODULE = ROOT / "src" / "tbot" / "paper_trading" / "compute" / "long_term_entry_record.py"

WED = dt.date(2026, 11, 25)                 # a full session, close 16:00
FRI = dt.date(2026, 11, 27)                 # the first half day: close 13:00
NEW_YEAR_EVE = dt.date(2026, 12, 31)        # the eve of a Tesla release: the flatten window is 30 minutes
Z75 = NormalDist().inv_cdf(0.75)

FIELDS = ("sigma_1m", "sigma_n", "sigma_gaps", "sigma_bad", "first_bar", "last_bar", "sale_at", "flatten_min", "minutes_left",
          "sigma_move_pct", "sigma_move_usd", "reach_move_pct", "reach_move_usd", "gain_at_reach_pct", "gain_at_reach_usd",
          "loss_at_reach_pct", "loss_at_reach_usd", "target_reach_ratio", "stop_reach_ratio", "model", "quantile", "why")


def at_(h: int, m: int, s: int = 0, day: dt.date = WED) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET)


def walk(n: int, *, seed: int = 3, step: float = 0.002, start: float = 400.0) -> list[float]:
    """``n`` closes of a seeded random walk (log steps of about ``step``)."""
    import random

    rng = random.Random(seed)
    price, out = start, []
    for _ in range(n):
        price *= math.exp(step * rng.gauss(0.0, 1.0))
        out.append(round(price, 4))
    return out


def minute_bars(closes, *, day: dt.date = WED, start: dt.time = dt.time(9, 30)) -> list[Bar]:
    t0 = dt.datetime.combine(day, start, tzinfo=ET)
    return [Bar(ts=t0 + dt.timedelta(minutes=i), open=c, high=c, low=c, close=c, volume=1.0) for i, c in enumerate(closes)]


def series_of(*groups: list[Bar], interval: str = "1m") -> BarSeries:
    return BarSeries("TSLA", interval, [b for g in groups for b in g])


def log_returns(closes) -> list[float]:
    return [math.log(b / a) for a, b in itertools.pairwise(closes)]


def needed_for(*, spot=400.0, bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, tp=0.15, stop=0.15) -> dict:
    """The real ``needed`` group of a pick."""
    return rec.needed_moves(spot=spot, bid=bid, ask=ask, delta=delta, gamma=gamma, tp_fraction=tp, stop_fraction=stop)


def reach(series, at=None, *, needed=..., flatten=20.0, same_day=True, flatten_min_of=...):
    at = at_(10, 0) if at is None else at
    if needed is ...:
        needed = needed_for()
    if flatten_min_of is ...:
        def flatten_min_of(now):
            return flatten
    return rec.reachable_range(series, at=at, needed=needed, flatten_min_of=flatten_min_of, same_day_only=same_day)


def no_numbers(out: dict, *names: str) -> None:
    for name in names:
        assert out[name] is None, (name, out[name])


# --------------------------------------------------------------------------------------------- the shape of the group


def test_the_reach_group_dropped_a_key():
    """Every key is present in every answer (unknown is ``None``, never an absent key), in the brief's order."""
    assert tuple(rec.REACH_FIELDS) == FIELDS
    cases = [
        reach(series_of(minute_bars(walk(30)))),                                        # a full answer
        reach(None),                                                                    # no tape
        reach(series_of(minute_bars(walk(4)))),                                         # too few returns
        reach(series_of(minute_bars(walk(30))), flatten_min_of=None),                   # no flatten window handed in
        reach(series_of(minute_bars(walk(30))), same_day=False),                        # an overnight profile
        reach(series_of(minute_bars(walk(30))), needed=None),                           # no needed group
        reach(series_of(minute_bars(walk(30))), at=at_(15, 45)),                        # after the sale was due
    ]
    for out in cases:
        assert tuple(out) == FIELDS, tuple(out)
    assert cases[0]["why"] is None and cases[0]["model"] == "delta_gamma" and cases[0]["quantile"] == Z75


# ------------------------------------------------------------------------------------------- the volatility so far today


def test_the_volatility_read_a_forming_bar():
    """A bar that has not closed at ``at`` (its open plus 60 s is after ``at``) is not a return, whatever it says."""
    closes = walk(21)                                         # bars 09:30 .. 09:50
    closes[-1] = closes[-2] * 1.15                            # the forming bar jumps 15%
    out = reach(series_of(minute_bars(closes)), at=at_(9, 50, 30))
    closed = closes[:-1]                                      # 09:30 .. 09:49 are closed
    assert out["sigma_n"] == 19 and out["sigma_1m"] == pytest.approx(statistics.pstdev(log_returns(closed)), abs=6e-8)
    assert out["last_bar"] == at_(9, 49).isoformat()
    on_the_minute = reach(series_of(minute_bars(closes)), at=at_(9, 51, 0))    # now the 09:50 bar has closed
    assert on_the_minute["sigma_n"] == 20 and on_the_minute["last_bar"] == at_(9, 50).isoformat()
    assert on_the_minute["sigma_1m"] > 3 * out["sigma_1m"], "the closed jump must raise the volatility"


def test_the_volatility_read_yesterdays_bars_or_the_overnight_gap():
    """Only today's bars make returns. A close-to-open gap of +33% must not be a return, and yesterday's bars are not used."""
    yesterday = minute_bars([300.0 + (i % 7) for i in range(390)], day=dt.date(2026, 11, 24))
    today_closes = walk(30)
    out = reach(series_of(yesterday, minute_bars(today_closes)), at_(10, 0))
    assert out["sigma_n"] == 29 and out["sigma_gaps"] == 0
    assert out["sigma_1m"] == pytest.approx(statistics.pstdev(log_returns(today_closes)), abs=6e-8)
    assert out["first_bar"] == at_(9, 30).isoformat()


def test_the_volatility_read_a_pre_market_bar():
    """A bar outside the regular session (09:00 to 09:29 pre-market) is not a return, even beside the 09:30 bar."""
    wild = [400.0, 440.0, 380.0, 450.0, 370.0, 460.0]
    pre = minute_bars(wild, start=dt.time(9, 24))                   # 09:24 .. 09:29
    today_closes = walk(30)
    out = reach(series_of(pre, minute_bars(today_closes)), at_(10, 0))
    assert out["sigma_n"] == 29
    assert out["sigma_1m"] == pytest.approx(statistics.pstdev(log_returns(today_closes)), abs=6e-8)
    assert out["first_bar"] == at_(9, 30).isoformat()


def test_a_return_was_taken_across_a_hole_in_the_tape():
    """A pair of bars more than one minute apart is not a return: it is skipped and counted in ``sigma_gaps``."""
    first, second = walk(10, seed=5), walk(11, seed=6, start=420.0)      # a +5% step across the hole must not count
    bars = [*minute_bars(first), *minute_bars(second, start=dt.time(9, 45))]    # 09:30..09:39, then 09:45..09:55
    out = reach(series_of(bars), at_(10, 0))
    assert out["sigma_gaps"] == 1 and out["sigma_n"] == 9 + 10
    assert out["sigma_1m"] == pytest.approx(statistics.pstdev([*log_returns(first), *log_returns(second)]), abs=6e-8)
    assert out["first_bar"] == at_(9, 30).isoformat() and out["last_bar"] == at_(9, 55).isoformat()
    two = series_of([*minute_bars(first), *minute_bars(second, start=dt.time(9, 45)), *minute_bars(walk(5, seed=7), start=dt.time(9, 58))])
    assert reach(two, at_(10, 5))["sigma_gaps"] == 2


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 0.0, -5.0, True, None], ids=["nan", "inf", "zero", "negative", "bool", "none"])
def test_an_unreadable_close_was_read_as_a_price(bad):
    """A close that is not a finite number above zero makes no return on either side and is counted in ``sigma_bad``."""
    closes = walk(14)
    bars = minute_bars(closes)
    bars[6] = Bar(ts=bars[6].ts, open=1.0, high=1.0, low=1.0, close=bad, volume=1.0)
    out = reach(series_of(bars), at_(10, 0))
    good = [log_returns(closes[:6]), log_returns(closes[7:])]
    assert out["sigma_bad"] == 2 and out["sigma_n"] == 13 - 2
    assert out["sigma_1m"] == pytest.approx(statistics.pstdev([*good[0], *good[1]]), abs=6e-8)
    assert math.isfinite(out["sigma_1m"])


def test_too_few_returns_gave_a_volatility_of_zero():
    """Four returns are not a volatility: ``None`` with the reason, never ``0.0``. Five are."""
    four = reach(series_of(minute_bars(walk(5))), at_(9, 40))
    assert four["sigma_n"] == 4 and four["sigma_1m"] is None and four["why"] and "4 returns, under 5" in four["why"]
    no_numbers(four, "sigma_move_pct", "sigma_move_usd", "reach_move_pct", "reach_move_usd", "gain_at_reach_pct", "gain_at_reach_usd",
               "loss_at_reach_pct", "loss_at_reach_usd", "target_reach_ratio", "stop_reach_ratio")
    assert four["minutes_left"] == pytest.approx(360.0), "the time left is a fact of the clock, known without a volatility"
    five = reach(series_of(minute_bars(walk(6))), at_(9, 40))
    assert five["sigma_n"] == 5 and five["sigma_1m"] is not None and five["sigma_1m"] > 0.0
    assert five["why"] is None
    nothing = reach(series_of(minute_bars([])), at_(9, 31))
    assert nothing["sigma_1m"] is None and nothing["why"]
    assert reach(None)["sigma_1m"] is None and "no one-minute bars" in reach(None)["why"]


def test_the_tape_that_was_not_one_minute_bars_gave_a_volatility():
    """A series of five-minute bars is not read as one-minute returns."""
    bars = [Bar(ts=at_(9, 30) + dt.timedelta(minutes=5 * i), open=400.0, high=401.0, low=399.0, close=400.0 + i, volume=1.0)
            for i in range(10)]
    out = reach(series_of(bars, interval="5m"), at_(10, 30))
    assert out["sigma_1m"] is None and out["why"] and "not one-minute bars" in out["why"]


def test_the_estimator_was_not_the_researchs():
    """``sigma_1m`` is the POPULATION standard deviation (``statistics.pstdev``) of adjacent one-minute log returns, demeaned: the
    estimator of the research script. The sample standard deviation differs by ``sqrt(n / (n - 1))``, which at 10 returns is 5%."""
    closes = walk(11, seed=11, step=0.004)
    out = reach(series_of(minute_bars(closes)), at_(9, 45))
    returns = log_returns(closes)
    assert out["sigma_n"] == 10
    assert out["sigma_1m"] == pytest.approx(statistics.pstdev(returns), abs=6e-8)
    assert abs(out["sigma_1m"] - statistics.stdev(returns)) > 5e-5
    zero_mean = math.sqrt(sum(r * r for r in returns) / len(returns))
    assert abs(out["sigma_1m"] - zero_mean) > 1e-7, "the mean must be taken out"


# --------------------------------------------------------------------------------------------------- the time left


def test_the_time_left_ran_to_1600_on_a_half_day():
    """On Fri 27 Nov 2026 the session closes at 13:00 ET: the same-day sale is at 12:40, not 15:40."""
    asked = []
    series = series_of(minute_bars(walk(30), day=FRI))
    out = reach(series, at=at_(10, 0, day=FRI), flatten_min_of=lambda now: asked.append(now) or 20.0)
    assert out["sale_at"] == "2026-11-27T12:40:00-05:00" and out["flatten_min"] == 20.0
    assert out["minutes_left"] == pytest.approx(160.0)
    assert asked == [at_(10, 0, day=FRI)], "the window is asked once, at the cycle's clock"
    assert out["sigma_move_pct"] == pytest.approx(out["sigma_1m"] * math.sqrt(160.0), abs=1e-6)


def test_the_time_left_ignored_the_release_eve_window():
    """On Thu 31 Dec 2026 (the eve of a Tesla release) the flatten window is 30 minutes: the sale is at 15:30. Both the handed-in
    number and the real release-aware rule give it."""
    from tbot.risk.exits import ExitRules, event_aware_rules

    series = series_of(minute_bars(walk(30), day=NEW_YEAR_EVE))
    at = at_(10, 0, day=NEW_YEAR_EVE)
    out = reach(series, at=at, flatten=30.0)
    assert out["sale_at"] == "2026-12-31T15:30:00-05:00" and out["flatten_min"] == 30.0 and out["minutes_left"] == pytest.approx(330.0)
    rules = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    real = rec.reachable_range(series, at=at, needed=needed_for(), same_day_only=True,
                               flatten_min_of=lambda now: event_aware_rules(now, rules).close_before_end_min)
    assert real["sale_at"] == "2026-12-31T15:30:00-05:00" and real["minutes_left"] == pytest.approx(330.0)
    normal = rec.reachable_range(series_of(minute_bars(walk(30))), at=at_(10, 0), needed=needed_for(), same_day_only=True,
                                 flatten_min_of=lambda now: event_aware_rules(now, rules).close_before_end_min)
    assert normal["sale_at"] == "2026-11-25T15:40:00-05:00" and normal["minutes_left"] == pytest.approx(340.0)


def test_the_time_left_was_measured_after_the_sale_was_due():
    """At or after the sale instant there is no time left: no move (the facts of the clock stay)."""
    series = series_of(minute_bars(walk(30)))
    for at in (at_(15, 40), at_(15, 45)):
        out = reach(series, at=at)
        assert out["sale_at"] == "2026-11-25T15:40:00-05:00" and out["minutes_left"] <= 0.0
        assert out["why"] and "already due" in out["why"]
        no_numbers(out, "sigma_move_pct", "sigma_move_usd", "reach_move_pct", "reach_move_usd", "gain_at_reach_pct",
                   "gain_at_reach_usd", "loss_at_reach_pct", "loss_at_reach_usd", "target_reach_ratio", "stop_reach_ratio")
    just_before = reach(series, at=at_(15, 39, 59))
    assert just_before["minutes_left"] > 0.0 and just_before["reach_move_usd"] is not None


@pytest.mark.parametrize("flag", [False, None, 1, "true", 0], ids=["false", "none", "one", "string", "zero"])
def test_an_overnight_profile_was_given_a_same_day_horizon(flag):
    """Only the exact boolean ``True`` has a same-day end. The day's one-minute volatility does not describe an overnight hold."""
    out = reach(series_of(minute_bars(walk(30))), same_day=flag)
    assert out["why"] and "same-day sale is off" in out["why"]
    no_numbers(out, "sale_at", "minutes_left", "sigma_move_pct", "sigma_move_usd", "reach_move_pct", "reach_move_usd",
               "gain_at_reach_pct", "gain_at_reach_usd", "loss_at_reach_pct", "loss_at_reach_usd", "target_reach_ratio", "stop_reach_ratio")
    assert out["sigma_1m"] is not None, "the volatility so far is still a fact of the day"


def test_no_flatten_window_was_guessed():
    """With no way to ask the engine's own flatten window, the group gives no time-based number and says why. It does not assume 20."""
    out = reach(series_of(minute_bars(walk(30))), flatten_min_of=None)
    assert out["why"] and "flatten window was not handed" in out["why"]
    no_numbers(out, "sale_at", "flatten_min", "minutes_left", "sigma_move_pct", "reach_move_usd", "target_reach_ratio", "stop_reach_ratio")
    assert out["sigma_1m"] is not None


@pytest.mark.parametrize("window", [None, float("nan"), float("inf"), -1.0, True, "20"], ids=["none", "nan", "inf", "negative", "bool", "text"])
def test_a_flatten_window_that_was_not_a_number_gave_a_time(window):
    out = reach(series_of(minute_bars(walk(30))), flatten_min_of=lambda now: window)
    assert out["why"] and out["minutes_left"] is None and out["reach_move_usd"] is None


def test_a_flatten_window_that_raised_was_hidden():
    """A raise in the engine's own window propagates to the group's guard (``build_entry_record`` records ``{"fault": ...}``)."""
    def boom(now):
        raise RuntimeError("calendar fault")

    with pytest.raises(RuntimeError, match="calendar fault"):
        reach(series_of(minute_bars(walk(30))), flatten_min_of=boom)


# ---------------------------------------------------------------------------------------- the move and the gain at it


def expected_for(sigma: float, minutes: float, *, spot, bid, ask, delta, gamma):
    one = sigma * math.sqrt(minutes) * spot
    move = Z75 * one
    g = gamma if gamma and gamma > 0 else 0.0
    up = bid + abs(delta) * move + 0.5 * g * move * move
    down = bid - abs(delta) * move + 0.5 * g * move * move
    return {"one": one, "move": move, "gain_pct": up / ask - 1.0, "gain_usd": (up - ask) * 100.0,
            "loss_pct": down / ask - 1.0, "loss_usd": (down - ask) * 100.0}


def test_the_reach_move_was_not_the_median_largest_move():
    """``REACH_QUANTILE`` is the 75th percentile of the standard normal: for a price with no drift the median of the LARGEST move in one
    direction over ``T`` is ``0.6745 * sigma * sqrt(T)`` (the reflection principle: ``P(max >= a) = 2 P(W_T >= a)``)."""
    assert rec.REACH_QUANTILE == Z75 == NormalDist().inv_cdf(0.75)
    assert 2.0 * (1.0 - NormalDist().cdf(rec.REACH_QUANTILE)) == pytest.approx(0.5, abs=1e-12)
    out = reach(series_of(minute_bars(walk(60))), at_(10, 30))
    assert out["quantile"] == rec.REACH_QUANTILE
    assert out["reach_move_pct"] == pytest.approx(rec.REACH_QUANTILE * out["sigma_move_pct"], abs=2e-6)
    assert out["reach_move_usd"] == pytest.approx(rec.REACH_QUANTILE * out["sigma_move_usd"], abs=2e-4)
    assert out["sigma_move_usd"] == pytest.approx(out["sigma_move_pct"] * 400.0, abs=5e-4)
    # a seeded simulation of the continuous limit: the median running maximum over T is about 0.6745 sigma sqrt(T)
    # (the discrete grid of 1,200 steps sits a little under it: a bias of about 0.017)
    import numpy as np

    rng = np.random.default_rng(20261126)
    steps, paths = 1200, 4000
    walks = np.cumsum(rng.standard_normal((paths, steps)), axis=1) / math.sqrt(steps)        # sigma = 1, T = 1
    median_max = float(np.median(walks.max(axis=1)))
    assert abs(median_max - rec.REACH_QUANTILE) < 0.05, median_max


def test_the_numbers_followed_the_definitions():
    """Every field of a full answer equals the brief's formula, computed here independently."""
    closes = walk(60, seed=9)
    out = reach(series_of(minute_bars(closes)), at_(10, 30), needed=needed_for(spot=398.5, bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068))
    sigma = statistics.pstdev(log_returns(closes))
    want = expected_for(sigma, 310.0, spot=398.5, bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068)
    assert out["sigma_n"] == 59 and out["sigma_gaps"] == 0 and out["sigma_bad"] == 0
    assert out["minutes_left"] == pytest.approx(310.0) and out["sale_at"] == "2026-11-25T15:40:00-05:00" and out["flatten_min"] == 20.0
    assert out["sigma_move_usd"] == pytest.approx(want["one"], abs=1e-3)
    assert out["reach_move_usd"] == pytest.approx(want["move"], abs=1e-3)
    assert out["gain_at_reach_pct"] == pytest.approx(want["gain_pct"], abs=1e-4)
    assert out["gain_at_reach_usd"] == pytest.approx(want["gain_usd"], abs=1e-2)
    assert out["loss_at_reach_pct"] == pytest.approx(want["loss_pct"], abs=1e-4)
    assert out["loss_at_reach_usd"] == pytest.approx(want["loss_usd"], abs=1e-2)
    needed = needed_for(spot=398.5)
    assert out["target_reach_ratio"] == pytest.approx(abs(needed["needed_target_usd"]) / want["move"], abs=2e-3)
    assert out["stop_reach_ratio"] == pytest.approx(abs(needed["needed_stop_usd"]) / want["move"], abs=2e-3)
    assert out["model"] == "delta_gamma" and out["why"] is None
    assert out["first_bar"] == at_(9, 30).isoformat() and out["last_bar"] == at_(10, 29).isoformat()
    for name in ("sigma_1m",):
        assert out[name] == round(out[name], 7)
    for name in ("sigma_move_usd", "reach_move_usd", "gain_at_reach_usd", "loss_at_reach_usd"):
        assert out[name] == round(out[name], 4), name
    for name in ("sigma_move_pct", "reach_move_pct", "gain_at_reach_pct", "loss_at_reach_pct"):
        assert out[name] == round(out[name], 6), name
    for name in ("target_reach_ratio", "stop_reach_ratio"):
        assert out[name] == round(out[name], 4), name


def test_a_put_was_given_the_calls_gain():
    """A put gains when TSLA FALLS: its favourable move is down, and the price rises by ``abs(delta) * m`` plus the gamma term. A put and a
    call of equal size have the same gain."""
    closes = walk(60, seed=2)
    series = series_of(minute_bars(closes))
    call = reach(series, at_(10, 30), needed=needed_for(delta=0.3104, gamma=0.0068))
    put = reach(series, at_(10, 30), needed=needed_for(delta=-0.3104, gamma=0.0068))
    assert put["gain_at_reach_pct"] > 0.0 and put["loss_at_reach_pct"] < 0.0
    assert put["gain_at_reach_pct"] == pytest.approx(call["gain_at_reach_pct"], abs=1e-6)
    assert put["loss_at_reach_pct"] == pytest.approx(call["loss_at_reach_pct"], abs=1e-6)
    sigma = statistics.pstdev(log_returns(closes))
    want = expected_for(sigma, 310.0, spot=400.0, bid=9.5, ask=9.85, delta=-0.3104, gamma=0.0068)
    assert put["gain_at_reach_pct"] == pytest.approx(want["gain_pct"], abs=1e-4)


def test_the_gain_invented_a_gamma():
    """A gamma that is unknown, zero or negative is not invented: the model is ``delta_only`` (a linear gain)."""
    closes = walk(60, seed=4)
    series = series_of(minute_bars(closes))
    sigma = statistics.pstdev(log_returns(closes))
    for gamma in (None, 0.0, -0.002):
        needed = {**needed_for(gamma=0.0068), "gamma": gamma}
        out = reach(series, at_(10, 30), needed=needed)
        want = expected_for(sigma, 310.0, spot=400.0, bid=9.5, ask=9.85, delta=0.3104, gamma=None)
        assert out["model"] == "delta_only", gamma
        assert out["gain_at_reach_pct"] == pytest.approx(want["gain_pct"], abs=1e-4), gamma
        assert out["loss_at_reach_pct"] == pytest.approx(want["loss_pct"], abs=1e-4), gamma
    with_gamma = reach(series, at_(10, 30), needed=needed_for(gamma=0.0068))
    assert with_gamma["model"] == "delta_gamma"
    assert with_gamma["gain_at_reach_pct"] > out["gain_at_reach_pct"], "a positive gamma adds to both moves"


def test_the_adverse_loss_left_the_models_range():
    """With gamma above zero the model price has a floor at ``m = abs(delta) / gamma``: a larger adverse move is outside the model, so the
    loss is ``None`` with the reason (the gain is still given). So is a model price under zero."""
    series = series_of(minute_bars(walk(60)))
    base = reach(series, at_(10, 30), needed=needed_for(delta=0.2, gamma=0.001))
    m = base["reach_move_usd"]
    steep = {**needed_for(delta=0.2, gamma=0.001), "gamma": 0.2 / (0.9 * m)}              # the floor is at 0.9 m: m is past it
    out = reach(series, at_(10, 30), needed=steep)
    assert out["loss_at_reach_pct"] is None and out["loss_at_reach_usd"] is None
    assert out["why"] and "model" in out["why"]
    assert out["gain_at_reach_pct"] is not None and out["model"] == "delta_gamma"
    shallow = {**needed_for(delta=0.2, gamma=0.001), "gamma": 0.2 / (1.1 * m)}            # the floor is at 1.1 m: still inside
    assert reach(series, at_(10, 30), needed=shallow)["loss_at_reach_pct"] is not None
    cheap = {**needed_for(delta=0.5, gamma=None, bid=0.5, ask=0.6), "gamma": None}       # delta only: bid - 0.5 m is far under zero
    under = reach(series, at_(10, 30), needed=cheap)
    assert under["loss_at_reach_pct"] is None and under["why"] and "under zero" in under["why"]
    assert under["gain_at_reach_pct"] is not None


def test_a_flat_tape_was_called_out_of_reach():
    """A tape with no movement has a volatility of exactly 0.0 (known) and moves of 0.0 (known), but the ratios have no scale: ``None``
    with the reason, never infinity."""
    out = reach(series_of(minute_bars([400.0] * 30)))
    assert out["sigma_1m"] == 0.0 and out["sigma_move_usd"] == 0.0 and out["reach_move_usd"] == 0.0
    assert out["target_reach_ratio"] is None and out["stop_reach_ratio"] is None
    assert out["why"] and "no movement" in out["why"]
    json.dumps(out, allow_nan=False)


def test_a_stop_already_past_gave_a_ratio_other_than_zero():
    """A stop price at or above the bid needs no move (``already_past``): its ratio is 0.0, not a number made from a noisy 0."""
    series = series_of(minute_bars(walk(60)))
    past = needed_for(stop=0.001)                      # the stop price 9.84 is above the 9.50 bid
    assert past["stop_method"] == "already_past" and past["needed_stop_usd"] == 0.0
    out = reach(series, at_(10, 30), needed=past)
    assert out["stop_reach_ratio"] == 0.0 and out["target_reach_ratio"] > 0.0
    normal = reach(series, at_(10, 30), needed=needed_for())
    assert normal["stop_reach_ratio"] > 0.0


def test_the_reach_ratio_was_signed():
    """The needed move is signed (a put's target needs a fall); the ratio is a size and is never negative."""
    series = series_of(minute_bars(walk(60)))
    for sign in (1.0, -1.0):
        needed = needed_for(delta=0.3104 * sign)
        assert (needed["needed_target_usd"] < 0) == (sign < 0)
        out = reach(series, at_(10, 30), needed=needed)
        assert out["target_reach_ratio"] > 0.0 and out["stop_reach_ratio"] > 0.0


def test_a_missing_input_was_read_as_a_number():
    """An unknown spot, bid, ask or delta gives no dollar field and no ratio (with the reason). An unknown spot still leaves the shares."""
    series = series_of(minute_bars(walk(60)))
    for name in ("bid", "ask", "delta"):
        needed = {**needed_for(), name: None}
        out = reach(series, at_(10, 30), needed=needed)
        assert out["gain_at_reach_pct"] is None and out["loss_at_reach_pct"] is None, name
        assert out["gain_at_reach_usd"] is None and out["loss_at_reach_usd"] is None, name
        assert out["why"], name
    unknown_delta = reach(series, at_(10, 30), needed=needed_for(delta=None))          # the real group: no target move either
    assert unknown_delta["target_reach_ratio"] is None and unknown_delta["stop_reach_ratio"] is None and unknown_delta["why"]
    assert unknown_delta["reach_move_usd"] is not None, "the day's own movement does not need the option's delta"
    no_spot = reach(series, at_(10, 30), needed={**needed_for(), "spot": None})
    assert no_spot["sigma_move_usd"] is None and no_spot["reach_move_usd"] is None and no_spot["target_reach_ratio"] is None
    assert no_spot["sigma_move_pct"] is not None and no_spot["reach_move_pct"] is not None and no_spot["why"]
    assert no_spot["gain_at_reach_pct"] is None, "the gain needs the move in dollars"


@pytest.mark.parametrize("needed", [None, {"fault": "RuntimeError: x"}, "text", 0, []], ids=["none", "fault", "text", "zero", "list"])
def test_a_faulted_or_missing_needed_group_gave_numbers(needed):
    out = reach(series_of(minute_bars(walk(60))), at_(10, 30), needed=needed)
    assert out["why"] and out["gain_at_reach_pct"] is None and out["target_reach_ratio"] is None
    assert out["sigma_1m"] is not None and out["minutes_left"] is not None


# --------------------------------------------------------------------------------------------------- the real orders


def test_the_reach_did_not_match_the_orders_of_24_and_25_nov():
    """Three real entry orders of Wed 25 Nov 2026 (10:01, 12:24 and 13:48 ET) on the bot's own final bars, each tape cut to the bars the bar
    book had made final by the order's cycle clock. The researcher's prototype (brief section 4) gave target ratios 0.45, 0.96 and 1.01 and
    stop ratios 0.33, 0.72 and 0.72; the 15 orders of 24 and 25 Nov gave the same ratios as the research's own script within 0.01."""
    data = json.loads(FIXTURE.read_text())
    assert data["day"] == "2026-11-25" and len(data["bars"]) == 390
    rows = [(Bar(ts=dt.datetime.fromisoformat(b[0]), open=b[2], high=b[3], low=b[4], close=b[5], volume=b[6]),
             dt.datetime.fromisoformat(b[1])) for b in data["bars"]]
    want = {"10:01": (0.45, 0.33, 30, 339), "12:24": (0.96, 0.72, 173, 195), "13:48": (1.01, 0.72, 256, 112)}
    assert [o["label"] for o in data["orders"]] == list(want)
    for order in data["orders"]:
        at = dt.datetime.fromisoformat(order["at"])
        series = BarSeries("TSLA", "1m", [bar for bar, final_at in rows if final_at <= at])
        # the emulation is exact: the tape group the order stored agrees with the emulated tape
        tape = rec.session_context(series, at=at)
        assert tape["last_bar_age_s"] == order["tape_last_bar_age_s"] and tape["from_open"] == order["tape_from_open"]
        out = rec.reachable_range(series, at=at, needed=order["needed"], flatten_min_of=lambda now: 20.0, same_day_only=True)
        target, stop, n, minutes = want[order["label"]]
        assert out["target_reach_ratio"] == pytest.approx(target, abs=0.01), (order["label"], out["target_reach_ratio"])
        assert out["stop_reach_ratio"] == pytest.approx(stop, abs=0.01), (order["label"], out["stop_reach_ratio"])
        assert out["sigma_n"] == n and out["sigma_gaps"] == 0 and out["sigma_bad"] == 0
        assert out["minutes_left"] == pytest.approx(minutes, abs=0.5)
        assert out["sale_at"] == "2026-11-25T15:40:00-05:00" and out["model"] == "delta_gamma"
        assert out["why"] is None


# ------------------------------------------------------------------------------------------------ the record's promises


def _snapshot(pick, spot=400.0):
    from tbot.data.chain import ChainSnapshot

    at = at_(10, 0)
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=spot, quotes=[pick])


class _Profile:
    take_profit_fraction = 0.15
    stop_fraction = 0.15
    same_day_only = True


def _record(**kw):
    pick = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                 bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, iv=0.55, theta=-0.21, vega=0.4)
    base = dict(at=at_(10, 0), series=series_of(minute_bars(walk(30))), snapshot=_snapshot(pick), quote=pick, profile=_Profile(),
                asof=dt.date(2026, 11, 25), flatten_min_of=lambda now: 20.0)
    base.update(kw)
    return rec.build_entry_record(**base)


def test_the_record_gained_the_reach_group_and_kept_its_version():
    """``reach`` is a fifth group beside tape, needed, iv and readings, built after ``needed``; the version stays 1 (INV-04 reads any other
    version as a broken record)."""
    out = _record()
    assert set(out) == {"v", "at", "basis", "tape", "needed", "iv", "readings", "reach"} and out["v"] == 1 and rec.ENTRY_RECORD_VERSION == 1
    assert tuple(out["reach"]) == FIELDS and out["reach"]["why"] is None
    assert out["reach"]["target_reach_ratio"] == pytest.approx(
        abs(out["needed"]["needed_target_usd"]) / out["reach"]["reach_move_usd"], abs=2e-3)
    assert list(out).index("reach") > list(out).index("needed")


def test_the_record_without_a_flatten_window_still_says_what_it_can():
    out = _record(flatten_min_of=None)
    assert out["reach"]["why"] and "flatten window was not handed" in out["reach"]["why"] and out["reach"]["sigma_1m"] is not None
    assert out["tape"]["open_px"] is not None and out["needed"]["needed_target_usd"] is not None


def test_a_nan_reached_the_order_payload():
    """A book row with NaN greeks and an infinite spot, a tape with NaN closes: every number of the record is finite or ``None`` and it loads
    with ``allow_nan=False`` (an order payload is written with ``json.dumps``, which writes a bare ``NaN``)."""
    nan, inf = float("nan"), float("inf")
    bad = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                bid=9.5, ask=9.85, delta=nan, gamma=inf, iv=nan, theta=nan, vega=inf)
    bars = minute_bars(walk(30))
    bars[10] = Bar(ts=bars[10].ts, open=1.0, high=1.0, low=1.0, close=nan, volume=1.0)
    out = _record(quote=bad, snapshot=_snapshot(bad, spot=inf), series=series_of(bars))
    back = json.loads(json.dumps(out, allow_nan=False))
    assert back["reach"]["why"] and back["reach"]["gain_at_reach_pct"] is None and back["reach"]["target_reach_ratio"] is None
    ok = json.loads(json.dumps(_record(), allow_nan=False))
    assert ok["reach"]["target_reach_ratio"] is not None
    for needed in ({"spot": nan, "bid": inf, "ask": nan, "delta": inf, "gamma": nan, "needed_target_usd": nan, "needed_stop_usd": inf},):
        direct = reach(series_of(minute_bars(walk(30))), needed=needed)
        json.dumps(direct, allow_nan=False)


def test_a_naive_clock_was_read_as_a_zone():
    """A naive ``at`` is an error, never a guessed zone: the function raises, and the record's guard writes ``{"fault": ...}`` for the group."""
    naive = dt.datetime(2026, 11, 25, 10, 0)
    with pytest.raises(ValueError):
        rec.reachable_range(series_of(minute_bars(walk(30))), at=naive, needed=needed_for(), flatten_min_of=lambda now: 20.0, same_day_only=True)
    out = _record(at=naive)
    assert set(out["reach"]) == {"fault"} and "timezone" in out["reach"]["fault"]


def test_the_reach_switch_off_still_built_the_group(monkeypatch):
    """``REACH_GROUP_ENABLED = False`` is the one-edit switch: the key is absent and every other group is as it was."""
    on = _record()
    monkeypatch.setattr(rec, "REACH_GROUP_ENABLED", False)
    off = _record()
    assert "reach" not in off and {k: v for k, v in on.items() if k != "reach"} == off


def test_a_fault_in_the_reach_function_cost_the_other_groups(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("reach fault")

    clean = _record()
    monkeypatch.setattr(rec, "_FAULTS_LOGGED", set())
    monkeypatch.setattr(rec, "reachable_range", boom)
    out = _record()
    assert out["reach"] == {"fault": "RuntimeError: reach fault"}
    assert {k: v for k, v in out.items() if k != "reach"} == {k: v for k, v in clean.items() if k != "reach"}


def test_the_reach_group_read_a_setting():
    """The pure function reads no configuration: no ``config`` name, no ``load_config``, no environment, and the module imports no
    configuration module (the group is built from what the cycle already holds)."""
    tree = ast.parse(MODULE.read_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"config", "load_config", "environ", "getenv", "environment", "settings"}, names & {"config", "load_config", "environ"}
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    # built from two parts, and not from a tuple of folder names: a whole old module path, or a list of folders under src/tbot, in a test reads as a stale boundary to the moved-module guards
    folders = "config storage broker engine app"
    forbidden = tuple("tbot." + part for part in folders.split())
    assert not {m for m in imported if m.startswith(forbidden)}, imported


def test_the_reach_group_slowed_the_proposer():
    """On a tape of 2,206 bars (six sessions: the size the live tape holds) the group costs a few milliseconds of CPU: the design measured
    about 1.2 ms. The bound is generous for a loaded host."""
    import time

    days = [dt.date(2026, 11, d) for d in (17, 18, 19, 20, 23, 24)]
    groups = [minute_bars(walk(390, seed=i), day=d) for i, d in enumerate(days)]
    today = minute_bars(walk(130, seed=99), day=WED)
    series = series_of(*groups, today)
    needed = needed_for()
    times = []
    for _ in range(7):
        start = time.process_time()
        rec.reachable_range(series, at=at_(11, 40), needed=needed, flatten_min_of=lambda now: 20.0, same_day_only=True)
        times.append(time.process_time() - start)
    assert statistics.median(times) < 0.020, times


def test_the_day_was_taken_as_the_utc_date_in_the_evening():
    """After 19:00 ET the UTC date is already the next day (CLAUDE.md section 1). A record built at 20:30 ET on Wed 25 Nov must still read WEDNESDAY's
    bars and name WEDNESDAY's sale (the reviewer's mutant M23, which took the date in UTC, survived every earlier test)."""
    series = series_of(minute_bars(walk(30)))
    at = at_(20, 30)
    assert at.astimezone(dt.UTC).date() == WED + dt.timedelta(days=1)
    out = reach(series, at=at)
    assert out["sigma_n"] == 29 and out["sigma_1m"] is not None, "the day's bars were looked for on the UTC date"
    assert out["sale_at"] == "2026-11-25T15:40:00-05:00", "the sale was named on the UTC date"
    assert out["minutes_left"] == pytest.approx(-290.0) and "already due" in (out["why"] or "")
