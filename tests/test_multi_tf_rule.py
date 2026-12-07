"""The multi-timeframe rule core (F2) on synthetic days (G-A, 6 Dec 2026).

`tbot.paper_trading.compute.multi_tf_rule` is pure: bars in, a verdict out. These tests build quiet prior sessions and a climbing (or
falling) today on the real exchange calendar and check each part of the rule against the mistake it guards. The recorded-data tests
(parity with R-D's reference, the window, the pinned fires) are in `tests/test_multi_tf_rule_recorded.py`; the import guards are in
`tests/test_multi_tf_rule_cannot_reach_the_live_desk.py`.

Time: Mon 7 Dec 2026 is a full session. Fri 27 Nov 2026 closes at 13:00 ET.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.compute import indicators as ind
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import multi_tf_rule as R
from tests import _multi_tf_support as H

DAY = dt.date(2026, 12, 7)
HALF = dt.date(2026, 11, 27)
MIN = dt.timedelta(minutes=1)


def at(d: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=ET)


@pytest.fixture(scope="module")
def priors():
    return H.synth_priors(DAY)


def run(slot, priors, price=H.bull_price, d2="middle", day=DAY, **kw):
    o, c, bars, now = H.today_up_to(day, slot, price, **kw)
    return R.evaluate(bars, priors, o, c, now, d2)


# ------------------------------------------------------------------------------------------ the rule passes on a clean day
def test_a_clean_climb_is_a_call_candidate_and_a_clean_fall_is_a_put_candidate(priors):
    up, down = run(60, priors), run(60, priors, H.bear_price)
    assert (up.passed, up.reason, up.side, up.side_name) == (True, "candidate", 1, "call")
    assert (down.passed, down.reason, down.side, down.side_name) == (True, "candidate", -1, "put")
    assert up.t == at(DAY, 10, 31) and [r.k for r in up.readings] == [1, 5, 15]
    assert all(r.passed for r in up.readings) and all(r.passed for r in down.readings)
    assert up.rule_version == "F2-v1" and up.d5a_variant == "F2-d" and len(up.prior_dates) == 20


def test_every_reason_is_in_the_closed_set(priors):
    reasons = set()
    for slot in (5, 19, 25, 40, 60, 358, 359, 380):
        for price in (H.bull_price, H.bear_price):
            for d2 in ("middle", "low", None):
                reasons.add(run(slot, priors, price, d2).reason)
    grammar = set(R.REASONS_FIXED)
    for r in reasons:
        assert r in grammar or r.startswith(("tf1_fail:", "tf5_fail:", "tf15_fail:")), r
    assert {"candidate", "before_0950", "after_cut", "d2_low", "d2_unknown"} <= reasons


# ------------------------------------------------------------------------------------------ bars that are not final
def test_the_rule_read_a_bar_that_was_not_final(priors):
    o, c, bars, _ = H.today_up_to(DAY, 60)
    forming = Bar(ts=o + 61 * MIN, open=100.17, high=500.0, low=100.0, close=400.0, volume=1.0)     # ends 10:32
    now = at(DAY, 10, 31, 20)
    sig = R.a_signal([*bars, forming], o, now)
    assert sig.t == at(DAY, 10, 31)
    assert sig.move == pytest.approx(bars[-1].close / bars[0].open - 1.0, abs=0)
    v = R.evaluate([*bars, forming], priors, o, c, now, "middle")
    assert (v.t, v.passed) == (at(DAY, 10, 31), True)
    assert len(R.tf_bars([*bars, forming], o, c, 1, now)) == 61


def test_a_timeframe_bar_that_was_still_forming_was_judged(priors):
    o, c, bars, _ = H.today_up_to(DAY, 62)                       # the newest bar ends 10:33
    now = at(DAY, 10, 33, 20)
    r1, r5, r15 = R.timeframe_readings(bars, priors, o, c, now, 1)
    assert (r1.bar_end, r5.bar_end, r15.bar_end) == (at(DAY, 10, 33), at(DAY, 10, 30), at(DAY, 10, 30))
    assert R.tf_bars(bars, o, c, 5, now)[-1].ts == at(DAY, 10, 25)          # the 10:30 bucket is still open
    o2, c2, bars2, _ = H.today_up_to(DAY, 64)                    # 10:35: the 5-minute bar closes
    r5b = R.timeframe_readings(bars2, priors, o2, c2, at(DAY, 10, 35, 20), 1)[1]
    assert r5b.bar_end == at(DAY, 10, 35)


# ------------------------------------------------------------------------------------------ buckets
def test_the_15_minute_bars_were_not_aligned_to_0930():
    """Buckets start at the session's OPEN, not at a clock grid. A session that opens at 09:35 gets bars at 09:35, 09:50, 10:05."""
    o = at(DAY, 9, 35)
    c = o + 390 * MIN
    bars = H.synth_bars(o, 390, lambda i: 100.0 + i * 0.01)
    out = R.tf_bars(bars, o, c, 15, None)
    assert [b.ts for b in out[:3]] == [at(DAY, 9, 35), at(DAY, 9, 50), at(DAY, 10, 5)]
    for j, b in enumerate(out):
        chunk = bars[j * 15:(j + 1) * 15]
        assert (b.high, b.low, b.open, b.close) == (max(x.high for x in chunk), min(x.low for x in chunk), chunk[0].open, chunk[-1].close)
    real = session_for(DAY)
    for k in (1, 5, 10, 15, 30):
        out = R.tf_bars(H.synth_bars(real.open, 390, lambda i: 100.0 + i * 0.01), real.open, real.close, k, None)
        assert out[0].ts == real.open and all((b.ts - real.open) % (k * MIN) == dt.timedelta(0) for b in out)
        assert len(out) == 390 // k


def test_a_trailing_partial_bucket_was_served_as_a_bar():
    s = session_for(DAY)
    now = s.open + 38 * MIN + dt.timedelta(seconds=10)                   # 38 minutes final: 09:30 to 10:07
    bars = H.synth_bars(s.open, 38, lambda i: 100.0 + i * 0.01)
    assert [len(R.tf_bars(bars, s.open, s.close, k, now)) for k in (1, 5, 10, 15, 30)] == [38, 7, 3, 2, 1]
    # a short session: 100 minutes, a 30-minute bucket leaves 10 minutes over, and they are dropped
    short_close = s.open + 100 * MIN
    full = H.synth_bars(s.open, 100, lambda i: 100.0 + i * 0.01)
    assert len(R.tf_bars(full, s.open, short_close, 30, None)) == 3
    half = session_for(HALF)
    hb = H.synth_bars(half.open, 210, lambda i: 100.0 + i * 0.01)
    assert [len(R.tf_bars(hb, half.open, half.close, k, None)) for k in (5, 10, 15, 30)] == [42, 21, 14, 7]


def test_a_missing_minute_was_left_as_a_hole_and_not_flat_filled():
    """The mistake is a hole in the series (a bucket skipped, a short list). A missing minute is flat-filled: O=H=L=C = the previous
    close and volume 0, so the bucket count never changes and the indicators see a flat bar, not a gap."""
    s = session_for(DAY)
    price = lambda i: 100.0 + i * 0.01  # noqa: E731
    skip = set(range(10, 15))                                           # the whole third 5-minute bucket
    bars = H.synth_bars(s.open, 390, price, skip=skip)
    out = R.tf_bars(bars, s.open, s.close, 5, None)
    assert len(out) == 78
    b = out[2]
    assert (b.open, b.high, b.low, b.close, b.volume) == (price(9), price(9), price(9), price(9), 0.0)
    one = H.synth_bars(s.open, 390, price, skip={12})
    o1 = R.tf_bars(one, s.open, s.close, 5, None)[2]
    assert o1.volume == 4 * 1000.0 and o1.close == price(14) and o1.high == max(x.high for x in one if 10 <= (x.ts - s.open) // MIN <= 14)
    # today, so far: a hole inside the bars is filled; minutes after the newest bar are not invented
    today = H.synth_bars(s.open, 31, price, skip={12})
    got = R.tf_bars(today, s.open, s.close, 5, s.open + 31 * MIN + dt.timedelta(seconds=5))
    assert len(got) == 6                                              # 31 minutes final: six full 5-minute buckets


def test_session_complete_counts_missing_minutes_and_needs_the_open_bar():
    s = session_for(DAY)
    price = lambda i: 100.0 + i * 0.01  # noqa: E731
    ok = H.synth_bars(s.open, 390, price, skip=set(range(100, 110)))                 # 10 missing
    bad = H.synth_bars(s.open, 390, price, skip=set(range(100, 111)))                # 11 missing
    no_open = H.synth_bars(s.open, 390, price, skip={0})
    assert R.session_complete(ok, s.open, s.close) is True
    assert R.session_complete(bad, s.open, s.close) is False
    assert R.session_complete(no_open, s.open, s.close) is False
    assert R.session_complete([], s.open, s.close) is False
    # a trailing hole counts for a past session (the whole day) but is not "missing" yet for today
    tail = H.synth_bars(s.open, 370, price)                                          # 20 minutes at the end never arrived
    assert R.session_complete(tail, s.open, s.close) is False
    assert R.session_complete(tail, s.open, s.close, now=s.open + 371 * MIN) is True
    assert R.session_complete(tail, s.open, s.close, now=s.close + 5 * MIN) is False


def test_an_unusable_session_entered_the_timeframe_series(priors):
    """A prior session with 12 missing minutes (and wild prices) must change nothing in the indicator series: the readings and the
    indicator set are the same with it and without it. (It does enter D5a's set, which asks only for 09:30-09:49: see the F2-d test.)"""
    o, c, bars, now = H.today_up_to(DAY, 60)
    extra_day = H.trading_days_before(DAY, 1)[0]
    s = session_for(extra_day)
    wild = H.synth_bars(s.open, 390, lambda i: 100.0 + 25.0 * math.sin(i / 3.0), skip=set(range(100, 112)), spread=3.0)
    unusable = R.SessionBars(s.open, s.close, tuple(wild))
    older = [p for p in priors if p.date != extra_day]
    assert R.session_complete(wild, s.open, s.close) is False
    with_it = R.timeframe_readings(bars, [*older, unusable], o, c, now, 1)
    without = R.timeframe_readings(bars, older, o, c, now, 1)
    assert with_it == without
    a = R.evaluate(bars, [*older, unusable], o, c, now, "middle")
    b = R.evaluate(bars, older, o, c, now, "middle")
    assert extra_day not in a.indicator_dates and a.indicator_dates == b.indicator_dates and a.readings == b.readings


def test_vwap_did_not_start_at_0930(priors):
    """VWAP = sum(typical price x volume) / sum(volume) from 09:30 TODAY. The prior sessions (price 100, volume 9e9) never enter it."""
    big = [R.SessionBars(p.session_open, p.session_close, tuple(Bar(b.ts, b.open, b.high, b.low, b.close, 9e9) for b in p.bars))
           for p in priors]
    o, c, bars, now = H.today_up_to(DAY, 60, vol=lambda i: 1000.0 + 37.0 * i)
    r1, r5, r15 = R.timeframe_readings(bars, big, o, c, now, 1)
    for r, last in ((r1, 60), (r5, 59), (r15, 59)):
        chunk = bars[:last + 1]
        cum = sum(((b.high + b.low + b.close) / 3.0) * b.volume for b in chunk) / sum(b.volume for b in chunk)
        assert r.vwap == pytest.approx(cum, rel=1e-12, abs=0)
    # the same today with no volume at all: VWAP is unknown, not zero, and the check fails
    o, c, quiet, now = H.today_up_to(DAY, 60, vol=0.0)
    v = R.evaluate(quiet, priors, o, c, now, "middle")
    assert v.readings[0].vwap is None and (v.passed, v.reason) == (False, "tf1_fail:above_vwap")


# ------------------------------------------------------------------------------------------ the checks
def test_rsi_at_exactly_50_passed_a_side(priors, monkeypatch):
    for price in (H.bull_price, H.bear_price):
        monkeypatch.setattr(ind, "rsi", lambda values, *a, **k: [50.0] * len(values))
        v = run(60, priors, price)
        assert (v.passed, v.reason) == (False, "tf1_fail:rsi")
        assert v.readings[0].rsi == 50.0 and v.readings[0].rsi_ok is False


def test_a_histogram_of_exactly_zero_passed_a_side(priors, monkeypatch):
    real = ind.macd

    def zero(values, *a, **k):
        r = real(values, *a, **k)
        return ind.MacdResult(r.macd, r.signal, [None if x is None else 0.0 for x in r.histogram])

    monkeypatch.setattr(ind, "macd", zero)
    for price in (H.bull_price, H.bear_price):
        v = run(60, priors, price)
        assert (v.passed, v.reason) == (False, "tf1_fail:macd")


def test_the_four_checks_are_judged_in_order_and_each_timeframe_alone(priors):
    """Each of the four checks, failed on its own, names itself; the first failing timeframe (1, then 5, then 15) names the reason."""
    # above the open fails: a day that climbs and then falls back under the open by 10:31 (the A signal needs the move at t)
    o, c, bars, now = H.today_up_to(DAY, 60)
    # make the 5- and 15-minute bars fail by falling back at the end: the newest 1-minute bar still shows the move
    r = R.timeframe_readings(bars, priors, o, c, now, 1)
    assert all(x.first_failure() is None for x in r)
    empty = R.TfReading(5, None, None, None, None, None, None, None, None, None)
    assert empty.first_failure() == "no_bar" and empty.passed is False
    for field, name in (("above_open", "above_open"), ("above_vwap", "above_vwap"), ("macd", "macd"), ("rsi_ok", "rsi")):
        base = dict(k=1, bar_end=o, close=1.0, vwap=1.0, macd_hist=1.0, rsi=60.0, above_open=True, above_vwap=True, macd=True, rsi_ok=True)
        base[field] = False
        assert R.TfReading(**base).first_failure() == name
        base[field] = None
        assert R.TfReading(**base).first_failure() == name


def test_a_timeframe_with_no_closed_bar_fails(priors):
    """At 09:50 the 30-minute bar of 09:30 has not closed (it closes at 10:00): that timeframe has no bar and fails."""
    o, c, bars, now = H.today_up_to(DAY, 19)
    r = R.timeframe_readings(bars, priors, o, c, now, 1, ks=(1, 5, 15, 30))
    assert [x.bar_end for x in r] == [at(DAY, 9, 50), at(DAY, 9, 50), at(DAY, 9, 45), None]
    assert r[3].first_failure() == "no_bar" and r[3].passed is False
    # before the first 15-minute bar closes (09:44) the 15-minute timeframe has no bar either
    o, c, bars, now = H.today_up_to(DAY, 13)
    assert R.timeframe_readings(bars, priors, o, c, now, 1)[2].bar_end is None


def test_the_display_timeframes_are_computed_but_the_rule_uses_three(priors):
    o, c, bars, now = H.today_up_to(DAY, 60)
    r = R.timeframe_readings(bars, priors, o, c, now, 1, ks=R.DISPLAY_TIMEFRAMES)
    assert [x.k for x in r] == [1, 5, 10, 15, 30] and R.RULE_TIMEFRAMES == (1, 5, 15)
    with pytest.raises(ValueError):
        R.timeframe_readings(bars, priors, o, c, now, 1, ks=(7,))
    v = R.evaluate(bars, priors, o, c, now, "middle")
    assert [x.k for x in v.readings] == [1, 5, 15]


# ------------------------------------------------------------------------------------------ the side
def test_a_move_of_exactly_0_15_percent_gave_no_side():
    """In floating point 382.573 / 382.0 - 1 is 0.0014999999999998348, a hair under 0.0015. The tolerance (1e-12) gives it a side."""
    s = session_for(DAY)
    o_px, c_px = 382.0, 382.573
    assert c_px / o_px - 1.0 < R.MOVE_THRESHOLD                   # the trap: the raw comparison says "no"
    now = s.open + 2 * MIN
    bars = [Bar(s.open, o_px, o_px + 1, o_px - 1, o_px, 10.0), Bar(s.open + MIN, o_px, c_px + 1, o_px - 1, c_px, 10.0)]
    assert R.a_signal(bars, s.open, now).side == 1
    p_px = 382.0 - 0.573
    assert p_px / o_px - 1.0 > -R.MOVE_THRESHOLD
    put = [bars[0], Bar(s.open + MIN, o_px, o_px + 1, p_px - 1, p_px, 10.0)]
    assert R.a_signal(put, s.open, now).side == -1
    flat = [bars[0], Bar(s.open + MIN, o_px, o_px + 1, o_px - 1, 382.0 + 0.5, 10.0)]            # +0.131%
    assert R.a_signal(flat, s.open, now).side == 0
    assert R.a_signal([], s.open, now) == R.ASignal(0, None, None, None)


# ------------------------------------------------------------------------------------------ the window
def test_a_signal_before_0950_or_after_the_cut_was_taken(priors):
    v = run(18, priors)                                          # the newest bar ends 09:49
    assert (v.passed, v.reason, v.t) == (False, "before_0950", at(DAY, 9, 49))
    assert run(19, priors).reason != "before_0950"               # 09:50 is inside the window
    v = run(359, priors)                                         # the newest bar ends 15:30
    assert (v.passed, v.reason, v.t) == (False, "after_cut", at(DAY, 15, 30))
    assert run(358, priors).reason != "after_cut"                # 15:29 is inside
    assert run(389, priors).reason == "after_cut"


def test_the_cut_was_a_typed_1530_on_a_1300_close():
    """On Fri 27 Nov 2026 the session closes at 13:00, so the last t is 12:29 and 12:30 is after the cut."""
    s = session_for(HALF)
    assert s.close.astimezone(ET).hour == 13
    pri = H.synth_priors(HALF)
    assert run(179, pri, day=HALF).reason == "after_cut" and run(179, pri, day=HALF).t == at(HALF, 12, 30)
    assert run(178, pri, day=HALF).reason != "after_cut"
    assert run(209, pri, day=HALF).reason == "after_cut"


def test_a_stale_newest_bar_was_acted_on(priors):
    o, c, bars, _ = H.today_up_to(DAY, 60)
    t = at(DAY, 10, 31)
    assert R.evaluate(bars, priors, o, c, t + dt.timedelta(seconds=120), "middle").reason == "candidate"
    stale = R.evaluate(bars, priors, o, c, t + dt.timedelta(seconds=121), "middle")
    assert (stale.passed, stale.reason, stale.side) == (False, "stale_bar", 1)
    assert R.evaluate(bars, priors, o, c, t, "middle").reason == "candidate"


def test_the_session_was_read_on_the_utc_date(priors):
    """At 20:30 ET the UTC date is already tomorrow. Today's own session in the prior list must not count as a prior, and a
    session read 'so far' at the evening clock is judged against the close instant, not a calendar date."""
    o, c, bars, _ = H.today_up_to(DAY, 60)
    evening = at(DAY, 20, 30)
    assert evening.astimezone(dt.UTC).date() == DAY + dt.timedelta(days=1)
    own = R.SessionBars(o, c, tuple(bars))                       # today's own bars, wrongly handed in as a "prior"
    a = R.timeframe_readings(bars, [*priors, own], o, c, evening, 1)
    b = R.timeframe_readings(bars, priors, o, c, evening, 1)
    assert a == b
    assert R.evaluate(bars, [*priors, own], o, c, evening, "middle").reason == "stale_bar"
    assert R.session_complete(bars, o, c, now=at(DAY, 10, 31, 5)) is True
    assert R.session_complete(bars, o, c, now=evening) is False             # a past session with 61 of 390 bars
    v = R.evaluate(bars, [*priors, own], o, c, at(DAY, 10, 31, 5), "middle")
    assert v.passed and DAY not in v.prior_dates and DAY not in v.indicator_dates


# ------------------------------------------------------------------------------------------ not calm
@pytest.mark.parametrize("label", [None, "unknown", "", "Middle", " middle", 0, 1.5, True, "banana", ("middle",), b"middle"])
def test_an_unknown_calm_label_was_read_as_not_calm(priors, label):
    v = run(60, priors, d2=label)
    assert (v.passed, v.reason) == (False, "d2_unknown") and v.d2_label == "unknown"


def test_d2_low_fails_and_middle_and_high_pass(priors):
    assert run(60, priors, d2="low").reason == "d2_low"
    assert run(60, priors, d2="middle").passed and run(60, priors, d2="high").passed


def test_d5a_label_edges():
    base = [0.001] * 20
    assert R.d5a_label(0.0007, base) == "normal"            # exactly 0.7 x the median is not narrow
    assert R.d5a_label(0.00069999, base) == "narrow"
    assert R.d5a_label(0.0013, base) == "normal"
    assert R.d5a_label(0.00130001, base) == "wide"
    assert R.d5a_label(0.001, base[:19]) == "unknown"           # fewer than 20 priors
    assert R.d5a_label(None, base) == "unknown" and R.d5a_label(float("nan"), base) == "unknown"
    assert R.d5a_label(0.001, [0.001] * 19 + [float("nan")]) == "unknown"
    assert R.d5a_label(0.001, [0.0] * 20) == "unknown"          # a median of zero
    assert R.d5a_label(0.0005, [9.0] * 5 + base) == "narrow"      # more than 20: the LAST 20 count
    even = [0.001] * 10 + [0.003] * 10                          # the median of an even list is the mean of the middle two
    assert R.d5a_label(0.00139, even) == "narrow" and R.d5a_label(0.0015, even) == "normal"


def test_first20_range_needs_all_twenty_minutes_for_today():
    s = session_for(DAY)
    price = lambda i: 100.0 + 0.01 * i  # noqa: E731
    full = H.synth_bars(s.open, 40, price, spread=0.5)
    r = R.first20_range(full, s.open)
    assert r == pytest.approx((max(b.high for b in full[:20]) - min(b.low for b in full[:20])) / full[0].open, abs=0)
    hole = H.synth_bars(s.open, 40, price, spread=0.5, skip={7})
    assert R.first20_range(hole, s.open) is None
    assert R.first20_range(hole, s.open, allow_holes=True) == r
    assert R.first20_range(H.synth_bars(s.open, 40, price, skip={0}), s.open, allow_holes=True) is None
    assert R.first20_range([], s.open) is None


def _expected_median(sessions, allow_holes=False):
    vals = sorted(R.first20_range(p.bars, p.session_open, allow_holes=allow_holes) for p in sessions)
    return (vals[9] + vals[10]) / 2


def test_d5a_used_the_usable_rule_and_not_the_first_20_minutes_rule():
    """F2-d, the operator's "Skip days with holes": D5a's median is over the 20 most recent prior sessions whose 09:30-09:49 minutes
    are ALL present, whatever the rest of the day holds. The indicator series uses the other rule (R-D's: the 09:30 bar and at most
    10 missing minutes in the day). Two sessions tell them apart: A has 12 minutes missing at 11:10 (unusable, first 20 whole) and B
    has the 09:35 minute missing (usable, first 20 not whole)."""
    days22 = H.trading_days_before(DAY, 22)
    a_day, b_day = days22[15], days22[18]
    pri = H.synth_priors(DAY, 22, hole_dates={a_day}, early_hole_dates={b_day},
                         r20_scale=lambda d: 40.0 if d == a_day else 0.01 if d == b_day else 1.0)
    o, c, bars, now = H.today_up_to(DAY, 60)
    v = R.evaluate(bars, pri, o, c, now, "middle")
    d5a_set = [p for p in pri if p.date != b_day][-20:]
    ind_set = [p for p in pri if p.date != a_day][-20:]
    assert v.prior_dates == tuple(p.date for p in d5a_set) and a_day in v.prior_dates and b_day not in v.prior_dates
    assert v.indicator_dates == tuple(p.date for p in ind_set) and b_day in v.indicator_dates and a_day not in v.indicator_dates
    assert v.r20_median == pytest.approx(_expected_median(d5a_set), abs=0)
    # the mistake would have used the usable set for D5a: its median is different
    assert _expected_median(ind_set, allow_holes=True) != v.r20_median
    # only 19 sessions with a whole first twenty minutes: D5a is unknown, whatever the indicators have
    pri2 = H.synth_priors(DAY, 20, early_hole_dates={H.trading_days_before(DAY, 20)[7]})
    v2 = R.evaluate(bars, pri2, o, c, now, "middle")
    assert (v2.passed, v2.reason, v2.d5a_label) == (False, "d5a_unknown", "unknown") and len(v2.indicator_dates) == 20
    # 20 whole first twenty minutes but one day unusable: D5a is known and the rule goes on to the checks
    pri3 = H.synth_priors(DAY, 20, hole_dates={H.trading_days_before(DAY, 20)[7]})
    v3 = R.evaluate(bars, pri3, o, c, now, "middle")
    assert v3.d5a_label != "unknown" and len(v3.indicator_dates) == 19 and len(v3.prior_dates) == 20
    # a narrow first twenty minutes against that median is narrow
    o, c, tight, now = H.today_up_to(DAY, 60, spread=0.0005)
    assert R.evaluate(tight, pri, o, c, now, "middle").reason == "d5a_narrow"


def test_prior_sessions_are_chosen_by_date_not_by_the_order_given(priors):
    o, c, bars, now = H.today_up_to(DAY, 60)
    a = R.evaluate(bars, priors, o, c, now, "middle")
    b = R.evaluate(bars, list(reversed(priors)), o, c, now, "middle")
    assert a == b
    dup = [*priors, priors[3]]                                    # a repeat of a date
    assert R.evaluate(bars, dup, o, c, now, "middle") == a
    future = R.SessionBars(o + dt.timedelta(days=1), c + dt.timedelta(days=1), tuple(bars))
    assert R.evaluate(bars, [*priors, future], o, c, now, "middle") == a       # a later date is never a prior


# ------------------------------------------------------------------------------------------ gates before the rule
def test_no_0930_bar_and_an_unusable_today_say_so(priors):
    s = session_for(DAY)
    price = H.bull_price
    bars = H.synth_bars(s.open, 61, price, spread=0.04, skip={0})
    now = s.open + 61 * MIN + dt.timedelta(seconds=20)
    assert R.evaluate(bars, priors, s.open, s.close, now, "middle").reason == "no_0930_bar"
    assert R.evaluate([], priors, s.open, s.close, now, "middle").reason == "no_0930_bar"
    ten = H.synth_bars(s.open, 61, price, spread=0.04, skip=set(range(25, 35)))
    eleven = H.synth_bars(s.open, 61, price, spread=0.04, skip=set(range(25, 36)))
    assert R.evaluate(ten, priors, s.open, s.close, now, "middle").reason != "today_unusable"
    v = R.evaluate(eleven, priors, s.open, s.close, now, "middle")
    assert (v.passed, v.reason) == (False, "today_unusable")


def test_a_day_with_no_side_says_no_a_signal(priors):
    o, c, bars, now = H.today_up_to(DAY, 45)                     # the climb is only +0.07% at 10:16
    v = R.evaluate(bars, priors, o, c, now, "middle")
    assert (v.passed, v.reason, v.side) == (False, "no_a_signal", 0)
    assert abs(v.a_move) < R.MOVE_THRESHOLD and v.readings == ()


def test_bars_that_are_unreadable_are_holes_not_numbers(priors):
    o, c, bars, now = H.today_up_to(DAY, 60)
    broken = list(bars)
    broken[30] = Bar(broken[30].ts, float("nan"), 1.0, 1.0, 1.0, 1.0)
    broken[31] = Bar(broken[31].ts, 100.0, 100.0, 100.0, 0.0, 1.0)
    v = R.evaluate(broken, priors, o, c, now, "middle")
    assert v.passed                                                 # two holes are flat-filled, still under the limit of ten
    assert len(R.tf_bars(broken, o, c, 1, now)) == 61
    assert R.session_complete(broken, o, c, now=now) is True


# ------------------------------------------------------------------------------------------ never raises
def test_a_fault_in_the_rule_raised_out_of_evaluate(priors, monkeypatch):
    o, c, bars, now = H.today_up_to(DAY, 60)
    naive_now = dt.datetime(2026, 12, 7, 10, 31, 20)
    assert R.evaluate(bars, priors, o, c, naive_now, "middle").reason == "fault:ValueError"
    assert R.evaluate(None, priors, o, c, now, "middle").reason.startswith("fault:")
    naive_bar = [Bar(dt.datetime(2026, 12, 7, 9, 30), 1.0, 1.0, 1.0, 1.0, 1.0)]
    v = R.evaluate(naive_bar, priors, o, c, now, "middle")
    assert (v.passed, v.reason) == (False, "fault:ValueError")
    monkeypatch.setattr(R, "_prior_data", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    v = R.evaluate(bars, priors, o, c, now, "middle")
    assert (v.passed, v.reason, v.side) == (False, "fault:RuntimeError", 0)
    monkeypatch.undo()
    monkeypatch.setattr(ind, "macd", lambda *a, **k: (_ for _ in ()).throw(ZeroDivisionError()))
    assert R.evaluate(bars, priors, o, c, now, "middle").reason == "fault:ZeroDivisionError"


def test_the_memo_of_the_prior_sessions_changes_speed_not_results(priors):
    o, c, bars, now = H.today_up_to(DAY, 60)
    R._PRIOR_CACHE.clear()
    cold = R.evaluate(bars, priors, o, c, now, "middle")
    warm = R.evaluate(bars, priors, o, c, now, "middle")
    other = R.evaluate(bars, list(priors), o, c, now, "middle")            # another list object: a miss, the same answer
    assert cold == warm == other and len(R._PRIOR_CACHE) <= R._PRIOR_CACHE_MAX
    for i in range(10):
        R.evaluate(bars, list(priors[: 20 - i % 3]), o, c, now, "middle")
    assert len(R._PRIOR_CACHE) <= R._PRIOR_CACHE_MAX


def test_the_rules_numbers_are_pinned():
    """A number here is a new rule version (F2-v2), never a tweak."""
    assert (R.MOVE_THRESHOLD, R.MOVE_TOLERANCE, R.ENTRY_AFTER_OPEN_MIN, R.CUT_BEFORE_CLOSE_MIN, R.STALE_S) == (0.0015, 1e-12, 20, 30, 120.0)
    assert (R.PRIOR_SESSIONS, R.MAX_MISSING_MINUTES, R.D5A_NARROW, R.D5A_WIDE, R.D5A_FIRST_MINUTES) == (20, 10, 0.7, 1.3, 20)
    assert R.RULE_TIMEFRAMES == (1, 5, 15) and R.CHECKS == ("above_open", "above_vwap", "macd", "rsi")
    assert ind.MACD_WARMUP == ind.RSI_WARMUP == 180               # R-D's warm-up: a change in the indicators changes the rule


# ------------------------------------------------------------------------------------------ edges the mutation run found open
def test_a_close_exactly_at_the_open_or_at_the_vwap_passed_the_check():
    """Strict inequalities: a bar that closes exactly at the 09:30 open, or exactly at VWAP, is NOT above it (a call) and NOT below it (a put)."""
    s = session_for(DAY)
    flat = [Bar(s.open + i * MIN, 100.0, 100.0, 100.0, 100.0, 10.0) for i in range(3)]   # O=H=L=C=100: VWAP is exactly 100
    now = s.open + 3 * MIN + dt.timedelta(seconds=5)
    for side in (1, -1):
        (r,) = R.timeframe_readings(flat, [], s.open, s.close, now, side, ks=(1,))
        assert r.close == 100.0 and r.vwap == 100.0
        assert r.above_open is False, side
        assert r.above_vwap is False, side


def test_the_side_is_read_from_the_close_of_the_newest_bar_and_not_from_its_open():
    """A bar that opens at +0.10% (no side) and closes at +0.20% (a call): the side is the close's."""
    s = session_for(DAY)

    def price(i):
        return 100.0 if i < 40 else 100.10 if i == 40 else 100.20

    o, c, bars, now = H.today_up_to(DAY, 41, price)
    assert bars[-1].open == 100.10 and bars[-1].close == 100.20
    sig = R.a_signal(bars, o, now)
    assert sig.side == 1 and sig.move == pytest.approx(100.20 / 100.0 - 1.0, abs=1e-12)
    v = R.evaluate(bars, [], o, c, now, "middle")
    assert v.side == 1 and v.a_move == pytest.approx(100.20 / 100.0 - 1.0, abs=1e-12)
    assert s.open == o


def test_d5a_label_with_more_than_twenty_values_took_the_oldest_twenty():
    """More than 20 prior values: the LAST 20 (newest) are the set. Fifteen old small values then twenty new ones of 0.01."""
    vals = [0.001] * 15 + [0.01] * 20
    assert R.d5a_label(0.008, vals) == "normal"                  # against the newest twenty: ratio 0.8
    assert R.d5a_label(0.008, vals[:20]) == "wide"               # against the oldest twenty (median 0.001): ratio 8


def test_an_indicator_still_in_warm_up_failed_its_check_and_was_not_read_as_true():
    """No prior sessions: MACD and RSI are still in warm-up (180 bars). Unknown is neither True nor a pass: the first failing check is the MACD."""
    o, c, bars, now = H.today_up_to(DAY, 40, H.bull_price)
    (r,) = R.timeframe_readings(bars, [], o, c, now, 1, ks=(1,))
    assert r.above_open is True and r.above_vwap is True
    assert r.macd_hist is None and r.macd is None and r.rsi is None and r.rsi_ok is None
    assert r.passed is False and r.first_failure() == "macd"
