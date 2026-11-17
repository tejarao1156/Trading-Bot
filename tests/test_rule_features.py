"""The features of the rule vocabulary, computed from closed bars read point-in-time.

LEARNING-LOOP T1.3 (17 Nov 2026). Every test is named after the mistake it guards, and each
was run against the reinstated mistake before it was committed.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import replace
from typing import NamedTuple

import pytest

from tbot.compute.regime import read_regime
from tbot.config import DEFAULTS
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute import macd_rsi
from tbot.shadow_learning.rules import features, vocabulary
from tbot.storage.bar_book import BarBook
from tests._rule_replay_support import (
    FINAL_LAG_S,
    SESSIONS,
    SOURCE,
    book_quote,
    minute_bars,
    write_bars,
)

DAY = SESSIONS[-1]                                   # 16 Nov 2026, a full session
OPEN = session_for(DAY).open


def _bar(minute: int, o: float, h: float, lo: float, c: float, v: float = 100.0,
         day: dt.date = DAY) -> Bar:
    ts = (session_for(day).open + dt.timedelta(minutes=minute)).astimezone(ET)
    return Bar(ts=ts, open=o, high=h, low=lo, close=c, volume=v)


def _after(bars: list[Bar], seconds: float = 90.0) -> dt.datetime:
    return bars[-1].ts + dt.timedelta(minutes=1, seconds=seconds)


# ------------------------------------------------------------------- the bar tape
class Recorded(NamedTuple):
    by_day: dict
    book: BarBook


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    data = tmp_path_factory.mktemp("bars")
    by_day = {d: minute_bars(d, seed=i + 1) for i, d in enumerate(SESSIONS)}
    # each bar first seen 20 s BEFORE it was final, so a reader gating on first sight differs
    return Recorded(by_day=by_day, book=write_bars(data, by_day, seen_early_s=20.0))


def _load(book: BarBook, as_of: dt.datetime) -> features.BarTape:
    return features.BarTape.load(book, "TSLA", SOURCE, as_of=as_of,
                                 sessions=features.SEED_SESSIONS)


def test_the_replay_looked_back_a_different_number_of_sessions_than_the_live_book():
    from tbot.data import webull_bars
    assert features.SEED_SESSIONS == webull_bars._SEED_SESSIONS


def test_the_bar_tape_showed_a_bar_before_it_was_final(recorded):
    by_day, book = recorded.by_day, recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    bar = by_day[DAY][30]
    final_at = bar.ts + dt.timedelta(minutes=1, seconds=FINAL_LAG_S)
    first_seen = final_at - dt.timedelta(seconds=20.0)
    # first seen 20 s earlier, and still not served until its final line
    assert bar.ts not in {b.ts for b in tape.one_minute_at(first_seen)}
    assert bar.ts not in {b.ts for b in tape.one_minute_at(final_at - dt.timedelta(seconds=1))}
    assert bar.ts in {b.ts for b in tape.one_minute_at(final_at)}


def test_the_bar_tape_disagreed_with_the_bar_book_it_replays(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    for minutes in (10, 95, 200, 331):
        at = OPEN + dt.timedelta(minutes=minutes, seconds=7)
        expected = book.load_bars("TSLA", "1m", SOURCE, as_of=at, sessions=features.SEED_SESSIONS)
        got = tape.one_minute_at(at)
        assert [b.ts for b in got] == [b.ts for b in expected]
        assert [b.close for b in got] == [b.close for b in expected]


def test_a_revised_minute_was_replaced_by_a_version_that_was_not_final_yet(tmp_path):
    day_bars = minute_bars(DAY, seed=3)
    book = write_bars(tmp_path, {DAY: day_bars})
    target = day_bars[20]
    revised = replace(target, close=target.close + 5.0)
    seen = target.ts + dt.timedelta(minutes=30)
    book.record_versions(symbol="TSLA", source=SOURCE, endpoint="api.webull.com",
                         delay_minutes=0.0, bars=[revised], first_seen=seen, at=seen)
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    # the revision was seen, never confirmed final: it is held, not served
    served = {b.ts: b for b in tape.one_minute_at(OPEN + dt.timedelta(hours=7))}
    assert served[target.ts].close == target.close
    book.record_final(symbol="TSLA", source=SOURCE, endpoint="api.webull.com",
                      delay_minutes=0.0, bar=revised, final_at=seen + dt.timedelta(seconds=60),
                      confirmed_by=seen)
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    before = tape.one_minute_at(seen + dt.timedelta(seconds=30))
    after = tape.one_minute_at(seen + dt.timedelta(seconds=61))
    assert {b.ts: b for b in before}[target.ts].close == target.close
    assert {b.ts: b for b in after}[target.ts].close == revised.close


def test_a_final_line_written_after_the_cutoff_was_known_to_the_frozen_input(tmp_path):
    day_bars = minute_bars(DAY, seed=5)
    book = write_bars(tmp_path, {DAY: day_bars[:30]})
    late = day_bars[30]
    seen = late.ts + dt.timedelta(minutes=1, seconds=5)
    book.record_versions(symbol="TSLA", source=SOURCE, endpoint="api.webull.com",
                         delay_minutes=0.0, bars=[late], first_seen=seen, at=seen)
    final_at = late.ts + dt.timedelta(minutes=12)
    book.record_final(symbol="TSLA", source=SOURCE, endpoint="api.webull.com",
                      delay_minutes=0.0, bar=late, final_at=final_at, confirmed_by=final_at)
    cutoff = late.ts + dt.timedelta(minutes=5)          # after first_seen, before final_at
    frozen = _load(book, cutoff)
    assert late.ts not in {b.ts for b in frozen.one_minute_at(final_at + dt.timedelta(hours=1))}
    assert frozen.held_versions == 1
    open_ended = _load(book, final_at + dt.timedelta(minutes=1))
    assert late.ts in {b.ts for b in open_ended.one_minute_at(final_at)}


def test_the_bar_tape_kept_bars_that_became_final_after_the_cutoff(recorded):
    book = recorded.book
    cutoff = OPEN + dt.timedelta(minutes=100)
    tape = _load(book, cutoff)
    late = tape.one_minute_at(OPEN + dt.timedelta(hours=7))
    assert max(b.ts for b in late) < cutoff


def test_a_naive_clock_was_read_as_utc_by_the_bar_tape(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    with pytest.raises(ValueError, match="aware"):
        tape.one_minute_at(dt.datetime(2026, 11, 16, 12, 0))


# ------------------------------------------------------- features from hand-made bars
def _tape_of(bars: list[Bar]) -> list[Bar]:
    return list(bars)


def _hand_bars() -> list[Bar]:
    # open 100; highs/lows/closes chosen so every figure below is easy to check by hand.
    return [
        _bar(0, 100.0, 101.0, 99.0, 100.5, 10.0),
        _bar(1, 100.5, 103.0, 100.0, 102.0, 20.0),
        _bar(2, 102.0, 104.0, 101.0, 103.0, 30.0),
        _bar(3, 103.0, 105.0, 100.0, 101.0, 40.0),
    ]


def test_the_move_from_the_open_was_measured_from_the_previous_close():
    bars = _hand_bars()
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    assert got.values["move_from_open_pct"] == pytest.approx((101.0 - 100.0) / 100.0 * 100.0)


def test_a_session_with_no_bar_at_the_open_gave_a_move_from_the_first_bar_it_had():
    bars = _hand_bars()[1:]
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    assert got.values["move_from_open_pct"] is None
    assert "official open" in got.reasons["move_from_open_pct"]


def test_the_range_position_counted_the_forming_bar():
    bars = _hand_bars()
    # now is only 30 seconds into the last bar: it has not closed
    now = bars[-1].ts + dt.timedelta(seconds=30)
    got = features.compute_bar_features(bars, now=now, config=DEFAULTS)
    # closed bars: 0-2. last close 103.0, low 99.0, high 104.0
    assert got.values["session_range_pos"] == pytest.approx((103.0 - 99.0) / (104.0 - 99.0))
    assert got.values["move_from_open_pct"] == pytest.approx(3.0)


def test_a_flat_session_range_was_given_a_position_of_one_half():
    bars = [_bar(i, 100.0, 100.0, 100.0, 100.0) for i in range(3)]
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    assert got.values["session_range_pos"] is None


def test_the_vwap_gap_was_weighted_by_the_wrong_volume():
    bars = _hand_bars()
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    typical = [(b.high + b.low + b.close) / 3.0 for b in bars]
    vwap = sum(t * b.volume for t, b in zip(typical, bars, strict=True)) / sum(
        b.volume for b in bars)
    assert got.values["vwap_gap_pct"] == pytest.approx((101.0 - vwap) / vwap * 100.0)


def test_an_unknown_volume_was_read_as_zero_in_the_vwap():
    bars = _hand_bars()
    bars[1] = replace(bars[1], volume=float("nan"))
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    assert got.values["vwap_gap_pct"] is None
    assert "volume" in got.reasons["vwap_gap_pct"]


def test_minute_of_day_was_counted_from_midnight_or_from_utc():
    bars = _hand_bars()
    now = OPEN + dt.timedelta(minutes=95, seconds=20)
    got = features.compute_bar_features(bars, now=now, config=DEFAULTS)
    assert got.values["minute_of_day"] == pytest.approx(95.0 + 20.0 / 60.0)


def test_minute_of_day_outside_a_session_was_a_number():
    saturday = dt.datetime(2026, 11, 14, 15, 0, tzinfo=dt.UTC)
    got = features.compute_bar_features([], now=saturday, config=DEFAULTS)
    assert got.values["minute_of_day"] is None
    assert got.values["move_from_open_pct"] is None


def test_a_naive_now_was_accepted_by_the_feature_computation():
    with pytest.raises(ValueError, match="aware"):
        features.compute_bar_features([], now=dt.datetime(2026, 11, 16, 15, 0), config=DEFAULTS)


def test_the_bars_of_an_earlier_session_were_counted_in_todays_vwap_and_range(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    now = OPEN + dt.timedelta(minutes=60, seconds=10)
    bars = tape.one_minute_at(now)
    got = features.compute_bar_features(bars, now=now, config=DEFAULTS)
    today = [b for b in bars if b.ts.astimezone(ET).date() == DAY]
    assert len(today) < len(bars)
    lo, hi = min(b.low for b in today), max(b.high for b in today)
    last = today[-1].close
    assert got.values["session_range_pos"] == pytest.approx((last - lo) / (hi - lo))


# -------------------------------------------------- the five-minute chart features
def test_the_five_minute_features_were_not_the_strategys_own_reading(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    now = OPEN + dt.timedelta(minutes=200, seconds=10)
    bars = tape.one_minute_at(now)
    got = features.compute_bar_features(bars, now=now, config=DEFAULTS)
    profile = macd_rsi.profile_from_config(DEFAULTS, "TSLA")
    reading = macd_rsi.read_five(macd_rsi.closed_five_minute_bars(bars, now), now, profile)
    assert reading.state == "ok"
    assert got.values["rsi5"] == pytest.approx(reading.rsi)
    assert got.values["macd_hist5"] == pytest.approx(reading.hist)
    assert got.values["macd_hist_slope5"] == pytest.approx(reading.hist - reading.hist_prev)
    assert got.values["adx5"] == pytest.approx(reading.adx)


def test_an_unconverged_indicator_was_read_as_a_number():
    bars = _hand_bars()
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    for name in ("rsi5", "macd_hist5", "macd_hist_slope5", "adx5"):
        assert got.values[name] is None, name
        assert got.reasons[name]


def test_the_momentum_regime_was_not_the_charts_own_reading(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    now = OPEN + dt.timedelta(minutes=250, seconds=10)
    bars = tape.one_minute_at(now)
    got = features.compute_bar_features(bars, now=now, config=DEFAULTS)
    five = macd_rsi.closed_five_minute_bars(bars, now)
    expected = read_regime(BarSeries("TSLA", "5m", list(five)), now=now, source="webull")
    assert expected.is_known
    assert got.values["momentum_regime"] == expected.momentum.value
    assert got.regime.momentum == expected.momentum


def test_a_chart_with_too_few_bars_read_as_flat():
    bars = _hand_bars()
    got = features.compute_bar_features(bars, now=_after(bars), config=DEFAULTS)
    assert got.values["momentum_regime"] is None
    assert got.reasons["momentum_regime"]


def test_every_bar_feature_of_the_vocabulary_is_computed_and_no_other(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    now = OPEN + dt.timedelta(minutes=200, seconds=10)
    got = features.compute_bar_features(tape.one_minute_at(now), now=now, config=DEFAULTS)
    declared = {name for name, f in vocabulary.FEATURES.items()
                if f.availability == "bars" and f.scope in ("entry", "both")}
    assert set(got.values) == declared
    assert set(got.values) | set(features.BOOK_FEATURES) | {"trend5_with_position"} == set(
        vocabulary.FEATURES)


def test_a_feature_value_was_off_the_vocabulary_grid_type(recorded):
    book = recorded.book
    tape = _load(book, OPEN + dt.timedelta(hours=7))
    now = OPEN + dt.timedelta(minutes=200, seconds=10)
    got = features.compute_bar_features(tape.one_minute_at(now), now=now, config=DEFAULTS)
    for name, value in got.values.items():
        kind = vocabulary.FEATURES[name].kind
        if value is None:
            continue
        if kind == "number":
            assert isinstance(value, float) and math.isfinite(value), name
        else:
            assert value in vocabulary.FEATURES[name].grid, name


# ------------------------------------------------------------------- the book features
EXPIRY = dt.date(2026, 12, 18)
AT = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC)


def test_an_unsolved_volatility_was_a_book_feature_of_zero():
    quote = book_quote(at=AT, expiry=EXPIRY, iv=0.0, iv_known=False)
    assert features.book_feature("iv", quote) is None
    quote = book_quote(at=AT, expiry=EXPIRY, iv=0.52, iv_known=None)
    assert features.book_feature("iv", quote) is None
    quote = book_quote(at=AT, expiry=EXPIRY, iv=0.52, iv_known=True)
    assert features.book_feature("iv", quote) == 0.52


def test_a_published_zero_volatility_was_refused_because_it_was_zero():
    quote = book_quote(at=AT, expiry=EXPIRY, iv=0.0, iv_known=True)
    assert features.book_feature("iv", quote) == 0.0


def test_an_unknown_delta_was_a_book_feature_of_zero():
    assert features.book_feature("delta", book_quote(at=AT, expiry=EXPIRY, delta=None)) is None
    nan = book_quote(at=AT, expiry=EXPIRY, delta=float("nan"))
    assert features.book_feature("delta", nan) is None


def test_a_placeholder_delta_beside_an_unsolved_volatility_was_a_measurement():
    quote = book_quote(at=AT, expiry=EXPIRY, delta=0.0, iv=None, iv_known=False)
    assert features.book_feature("delta", quote) is None


def test_the_delta_feature_kept_the_sign_of_a_put():
    put = book_quote(at=AT, expiry=EXPIRY, right="P", delta=-0.35)
    assert features.book_feature("delta", put) == pytest.approx(0.35)


def test_a_book_feature_was_asked_for_by_a_name_the_vocabulary_does_not_have():
    with pytest.raises(KeyError):
        features.book_feature("gamma", book_quote(at=AT, expiry=EXPIRY))


# ------------------------------------------------------------------------ conditions
def _cond(feature: str, op: str, value) -> dict:
    return {"feature": feature, "op": op, "value": value}


def test_a_condition_on_an_unknown_feature_held():
    holds, why = features.condition_holds(_cond("rsi5", "<", 30.0), {"rsi5": None})
    assert holds is False and "unknown" in why
    holds, why = features.condition_holds(_cond("rsi5", ">", 30.0), {"rsi5": None})
    assert holds is False
    holds, _ = features.condition_holds(_cond("momentum_regime", "!=", "rising"),
                                        {"momentum_regime": None})
    assert holds is False                    # "not rising" is not true of a chart nobody read


def test_a_condition_on_a_feature_that_was_not_computed_held():
    holds, why = features.condition_holds(_cond("rsi5", "<", 30.0), {})
    assert holds is False and "not computed" in why


def test_the_comparison_operators_were_applied_the_wrong_way_round():
    values = {"rsi5": 30.0, "momentum_regime": "rising", "trend5_with_position": True}
    for op, want in (("<", False), ("<=", True), (">", False), (">=", True)):
        assert features.condition_holds(_cond("rsi5", op, 30.0), values)[0] is want, op
    assert features.condition_holds(_cond("momentum_regime", "==", "rising"), values)[0]
    assert not features.condition_holds(_cond("momentum_regime", "!=", "rising"), values)[0]
    assert features.condition_holds(_cond("trend5_with_position", "==", True), values)[0]
    assert not features.condition_holds(_cond("trend5_with_position", "==", False), values)[0]


def test_all_conditions_were_required_only_when_the_first_held():
    values = {"rsi5": 25.0, "adx5": 10.0}
    holds, failed = features.conditions_hold(
        [_cond("rsi5", "<", 30.0), _cond("adx5", ">", 20.0)], values)
    assert holds is False and len(failed) == 1 and "adx5" in failed[0]
    holds, failed = features.conditions_hold([], values)
    assert holds is True and failed == []


# ------------------------------------------------------------------ the hold feature
def test_the_trend_reading_was_taken_for_the_lots_own_side():
    from tbot.compute.regime import Extension, Momentum, Regime
    rising = Regime(momentum=Momentum.RISING, extension=Extension.NEUTRAL, rsi=55.0,
                    macd_line=0.1, macd_signal=0.0, macd_histogram=0.1, bars_used=210)
    falling = replace(rising, momentum=Momentum.FALLING)
    flat = replace(rising, momentum=Momentum.FLAT)
    unknown = replace(rising, momentum=Momentum.UNKNOWN)
    assert features.trend5_with_position(rising, "C") is True
    assert features.trend5_with_position(rising, "P") is False
    assert features.trend5_with_position(falling, "P") is True
    assert features.trend5_with_position(falling, "C") is False
    assert features.trend5_with_position(flat, "C") is False      # flat does not agree
    assert features.trend5_with_position(unknown, "C") is None    # unread is not "disagrees"
    with pytest.raises(ValueError, match="side"):
        features.trend5_with_position(rising, "X")
