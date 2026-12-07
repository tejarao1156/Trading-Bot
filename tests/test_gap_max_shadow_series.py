"""The histogram series and the peak instants of the gap-max practice copy: point in time, side-signed, and equal to the gate's own readings (7 Dec 2026).

Tests first (the commit before the code). Names are the mistake. The recorded fixture is the bot's own Webull 1-minute bars of 28 Sep to 4 Dec 2026 with each bar's
``final_at`` (``tests/fixtures/multi_tf``); the synthetic series are explicit points. Nothing reads the live folder.
"""
from __future__ import annotations

import datetime as dt

from tbot.data.bars import Bar
from tbot.paper_trading.compute import multi_tf_rule as rule
from tests import _multi_tf_support as H
from tests._gap_max_support import at, gm, series

FILL = at("10:03")


def _peaks(xs, *, k=5, side=1, fill=FILL, **kw):
    return gm().peaks(series(k, xs, **kw), side, fill)


# ------------------------------------------------------------------------------------------------ the definition of P1
def test_the_first_peak_is_the_first_lower_bar_after_a_local_maximum():
    """P1: x_t < x_(t-1) and x_(t-1) >= x_(t-2). Fill 10:03: bars j = 0..5 ended by 10:00, the first decision bar is j = 6 (10:05)."""
    xs = [0, 0, 0, 0, 1.0, 2.0, 1.5, 1.0]       # j5 = 2.0 is the maximum, j6 = 1.5 confirms it
    found = _peaks(xs)
    assert [p.j for p in found] == [6]
    assert found[0].bar_end == at("10:05")


def test_a_flat_top_fires_on_the_first_lower_bar():
    """x_(t-1) >= x_(t-2) is non-strict: two equal bars and then a lower one is a peak."""
    assert [p.j for p in _peaks([0, 0, 0, 0, 2.0, 2.0, 1.0])] == [6]


def test_an_equal_next_bar_is_not_a_peak():
    """x_t < x_(t-1) is strict: a bar equal to the maximum does not confirm it."""
    assert _peaks([0, 0, 0, 0, 1.0, 2.0, 2.0]) == []


def test_a_peak_that_was_confirmed_before_the_fill_fired():
    """The mistake: a peak at bar 4 confirmed by bar 5 (ended 10:00, before the 10:03 fill) is history. The first decision bar (j = 6) falls from 1.5 and
    1.5 is not a local maximum, so nothing fires."""
    assert _peaks([0, 0, 0, 1.0, 2.0, 1.5, 1.4, 1.3]) == []


def test_the_reference_bar_is_the_newest_bar_that_had_ended_at_the_fill():
    """A bar ending exactly AT the fill had ended (its end is not after the fill): it is the reference bar and not a decision bar."""
    xs = [0, 0, 0, 0, 1.0, 2.0, 1.0]            # j5 = 2.0 ends 10:00; j6 = 1.0 ends 10:05
    assert [p.j for p in _peaks(xs, fill=at("10:03"))] == [6]      # j6 is a decision bar and confirms the peak at j5
    assert _peaks(xs, fill=at("10:05")) == []                        # j6 is the reference bar: its confirmation is history


def test_an_unknown_histogram_never_fires_and_is_never_read_as_zero():
    """A bar still in warm-up has no histogram. A peak needs all three of x_t, x_(t-1) and x_(t-2): an unknown one means no rung on that bar."""
    assert _peaks([0, 0, 0, 0, 1.0, None, 1.0, 0.5]) == []
    assert _peaks([0, 0, 0, 0, 1.0, 2.0, None]) == []
    assert _peaks([None, None, None, None, None, None, None]) == []
    # an unknown x_(t-2) is not zero: with zero it would be a peak (1.0 >= 0 and 0.5 < 1.0)
    assert _peaks([0, 0, 0, 0, None, 1.0, 0.5]) == []


def test_a_put_lot_read_the_call_side_of_the_histogram():
    """x = side x histogram. A falling histogram (more negative) is the PUT's rising x. The same series is a peak for one side and not for the other."""
    hist = [0, 0, 0, 0, -1.0, -2.0, -1.5]
    assert gm().peaks(series(5, hist), -1, FILL)[0].j == 6
    assert gm().peaks(series(5, hist), 1, FILL) == []
    up = [0, 0, 0, 0, 1.0, 2.0, 1.5]
    assert gm().peaks(series(5, up), 1, FILL)[0].j == 6
    assert gm().peaks(series(5, up), -1, FILL) == []


def test_a_peak_needs_three_bars_of_the_same_session():
    """The first bars of the day have no x_(t-2) of today: they never fire (the previous session's last bar is not read across the open)."""
    assert [p.j for p in gm().peaks(series(15, [1.0, 2.0, 1.0]), 1, at("09:31"))] == [2]     # three bars of today: j2 may fire
    assert gm().peaks(series(15, [2.0, 1.0]), 1, at("09:31")) == []                          # j1 would need yesterday's bar: it does not fire


def test_all_peaks_are_listed_when_asked_and_only_the_first_otherwise():
    xs = [0, 0, 0, 0, 1.0, 2.0, 1.5, 1.8, 1.6]   # peaks confirmed at j6 and j8
    s = series(5, xs)
    assert [p.j for p in gm().peaks(s, 1, FILL)] == [6]
    assert [p.j for p in gm().peaks(s, 1, FILL, first_only=False)] == [6, 8]


def test_the_instant_of_a_peak_waits_for_every_bar_it_reads():
    """The instant is the later of the three bars' ``known_at``: bar 5 became known at 10:09, after bar 6 (10:05:40), so the peak is only readable at 10:09."""
    xs = [0, 0, 0, 0, 1.0, 2.0, 1.5]
    found = _peaks(xs, late={5: 9 * 60})
    assert found[0].instant == at("10:00") + dt.timedelta(seconds=9 * 60)
    plain = _peaks(xs)
    assert plain[0].instant == at("10:05") + dt.timedelta(seconds=40)


def test_the_gap_peak_was_read_from_a_bar_that_was_not_final_yet():
    """The mistake: the rung's instant was the bar's END. A bar whose last minute became final 90 s late is known 90 s after its end, never at its end."""
    xs = [0, 0, 0, 0, 1.0, 2.0, 1.5]
    found = _peaks(xs, late={6: 90})
    assert found[0].instant == at("10:05") + dt.timedelta(seconds=90)
    assert found[0].instant > found[0].bar_end


def test_a_late_final_bar_was_read_at_its_end_time():
    """The same mistake from the other side: the instant of a peak never precedes the bar's own ``known_at``."""
    for late in (0, 1, 40, 125, 400):
        xs = [0, 0, 0, 0, 1.0, 2.0, 1.5]
        found = _peaks(xs, late={6: late})
        assert found[0].instant >= at("10:05") + dt.timedelta(seconds=late)


# ------------------------------------------------------------------------------------------------ the rungs of the family
def _by_k(**xs):
    return {int(name[1:]): series(int(name[1:]), v) for name, v in xs.items()}


def test_the_all_timeframes_rung_waited_for_the_wrong_instant():
    """GM_ALL: the instant is the LATEST of the first peaks on 1, 5 and 15; a missing peak on one of them is no rung."""
    m = gm()
    spec = m.rung("GM_ALL")
    s1 = series(1, [0.0] * 40 + [1.0, 2.0, 1.0])          # decision bars after the fill (10:03 = j 33): peak confirmed at j42, ends 10:12, known 10:12:40
    s5 = series(5, [0, 0, 0, 0, 1.0, 2.0, 1.5])           # j6 ends 10:05, known 10:05:40
    s15 = series(15, [0, 0, 1.0, 2.0, 1.0])               # j4 ends 10:45, known 10:45:40
    ins = m.rung_instants(spec, {1: s1, 5: s5, 15: s15}, 1, FILL)
    assert ins == (at("10:45") + dt.timedelta(seconds=40),)
    # one timeframe never peaks: no rung at all (never the others' instants alone)
    flat15 = series(15, [0, 0, 1.0, 2.0, 3.0])
    assert m.rung_instants(spec, {1: s1, 5: s5, 15: flat15}, 1, FILL) == ()


def test_the_one_timeframe_rung_lists_every_peak_only_when_it_needs_them():
    m = gm()
    s5 = series(5, [0, 0, 0, 0, 1.0, 2.0, 1.5, 1.8, 1.6])
    assert len(m.rung_instants(m.rung("GM_5"), {5: s5}, 1, FILL)) == 1
    assert len(m.rung_instants(m.rung("GM_5P"), {5: s5}, 1, FILL)) == 2          # the in-profit form may need a later peak
    assert m.rung_instants(m.rung("GM_5"), {5: series(5, [0.1 * i for i in range(9)])}, -1, FILL) == ()    # a rising gap is a falling x for a put: no peak


def test_a_rung_with_a_missing_timeframe_series_has_no_instant():
    """A timeframe whose series could not be built is unknown: no rung, never an instant from the others."""
    m = gm()
    assert m.rung_instants(m.rung("GM_ALL"), {5: series(5, [0, 0, 0, 0, 1.0, 2.0, 1.5])}, 1, FILL) == ()


# ------------------------------------------------------------------------------------------------ the rung as a callable
def _rung(instants, **kw):
    return gm().GapPeakRung(instants, name=kw.pop("name", "GM_5"), **kw)


def _call(r, hhmmss, bid=8.4, age=3.0, paid=8.0):
    return r(now=at(hhmmss), entry_price=paid, printed_bid=bid, quote_age_s=age)


def test_the_rung_fires_at_the_first_fresh_point_at_or_after_its_instant():
    r = _rung((at("10:30"),))
    assert _call(r, "10:29:50") is None
    d = _call(r, "10:30:10")
    assert d is not None and d.reason == "gm_gap_peak_gm_5"
    assert not gm().REASON_PREFIX.startswith("long_term")


def test_the_practice_sale_used_a_stale_or_one_sided_bid():
    """The mistake: a rung that fired on an old quote. A stale, unaged, one-sided or non-finite bid is not a point, and it does not use up the instant."""
    r = _rung((at("10:30"),))
    for kw in ({"age": 31.0}, {"age": None}, {"age": -1.0}, {"bid": None}, {"bid": 0.0}, {"bid": float("nan")}, {"age": float("nan")}):
        assert _call(r, "10:31", **kw) is None, kw
    assert _call(r, "10:31") is not None              # the instant is still there for the first fresh point


def test_the_in_profit_form_fires_only_above_the_price_paid():
    r = _rung((at("10:30"), at("10:40")), name="GM_5P", require_profit=True)
    assert _call(r, "10:31", bid=7.9) is None             # the first instant passed in a loss: used up
    assert _call(r, "10:35", bid=8.5) is None             # no new instant since
    assert _call(r, "10:41", bid=8.5) is not None         # a later instant, in profit
    assert _call(_rung((at("10:30"),), name="GM_5P", require_profit=True), "10:31", bid=8.0) is None   # exactly the price paid is not profit


def test_a_rung_with_no_instant_never_fires():
    assert _call(_rung(()), "15:00") is None


# ------------------------------------------------------------------------------------------------ the recorded bars
def _real_day():
    day = H.days()[30]
    return day, H.fixture()[1][day]


def _finals(day):
    m = gm()
    return tuple(m.FinalBar(b, f) for b, f in H.fixture()[0][day])


def _prior(day):
    return tuple(H.priors_at(day, H.fixture()[1][day][0]))


def test_the_hist_series_differed_from_the_gates_readings():
    """The practice copy's histogram and RSI are the gate's own: at the instant a bar became known, the series equals ``timeframe_readings`` of every bar final by then."""
    day, (o, c) = _real_day()
    finals, prior = _finals(day), _prior(day)
    for k in (1, 5, 15):
        s = gm().HistSeries.build(finals, prior, o, c, k)
        checked = 0
        for j in (20, 40, 60):
            p = s.point(j)
            assert p is not None and p.hist is not None
            bars = H.final_bars(day, p.known_at)
            direct = rule.timeframe_readings(bars, prior, o, c, p.known_at, 1, ks=(k,))[0]
            assert direct.bar_end == p.bar_end
            assert abs(direct.macd_hist - p.hist) <= 1e-9 and abs(direct.rsi - p.rsi) <= 1e-7
            checked += 1
        assert checked == 3


def test_the_series_point_of_a_bar_never_read_the_next_bars():
    """The value of bar j must not move when later bars exist: it is computed from bars final by its own ``known_at`` and ended by its own end."""
    day, (o, c) = _real_day()
    finals, prior = _finals(day), _prior(day)
    full = gm().HistSeries.build(finals, prior, o, c, 5)
    cut = gm().HistSeries.build(tuple(f for f in finals if f.bar.ts < o + dt.timedelta(minutes=5 * 31)), prior, o, c, 5)
    assert abs(full.point(30).hist - cut.point(30).hist) < 1e-12
    assert cut.point(40) is None or cut.point(40).hist is None


def test_the_known_at_of_a_bar_is_the_later_of_its_end_and_its_newest_final_minute():
    day, (o, c) = _real_day()
    finals = _finals(day)
    s = gm().HistSeries.build(finals, _prior(day), o, c, 5)
    for j in (10, 25, 50):
        p = s.point(j)
        newest = max(f.final_at for f in finals if o + dt.timedelta(minutes=5 * j) <= f.bar.ts < o + dt.timedelta(minutes=5 * (j + 1)))
        assert p.known_at == max(p.bar_end, newest)
        assert p.known_at >= p.bar_end


def test_a_late_final_minute_moves_the_known_at_and_the_value_of_its_bar():
    """The mistake: reading a bar at its end when its last minute was final 120 s late. Delay one constituent: known_at follows it, and the value is the one with the minute."""
    day, (o, c) = _real_day()
    m = gm()
    base = _finals(day)
    j = 30
    last_min = o + dt.timedelta(minutes=5 * (j + 1) - 1)
    delayed = tuple(m.FinalBar(f.bar, (o + dt.timedelta(minutes=5 * (j + 1)) + dt.timedelta(seconds=120)) if f.bar.ts == last_min else f.final_at)
                    for f in base)
    p = m.HistSeries.build(delayed, _prior(day), o, c, 5).point(j)
    assert p.known_at >= o + dt.timedelta(minutes=5 * (j + 1)) + dt.timedelta(seconds=120)
    assert p.hist is not None


def test_a_bar_with_a_hole_at_its_last_minute_is_unknown_not_flat_zero():
    """A k-bar whose last minute never arrived cannot be closed by the bot at that bar's own instant: its histogram is unknown (never a made-up flat bar, never zero)."""
    day, (o, c) = _real_day()
    m = gm()
    j = 30
    hole = o + dt.timedelta(minutes=5 * (j + 1) - 1)
    finals = tuple(f for f in _finals(day) if f.bar.ts != hole)
    s = m.HistSeries.build(finals, _prior(day), o, c, 5)
    p = s.point(j)
    assert p is None or p.hist is None


def test_the_newest_version_final_by_the_instant_is_the_bar_the_bot_had():
    """A revised minute: before the revision was final the bot had the first version; ``bars_known_at`` keeps the newest version whose ``final_at`` is not after the instant."""
    m = gm()
    ts = at("10:00")
    v1 = Bar(ts=ts, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    v2 = Bar(ts=ts, open=1.0, high=2.5, low=0.5, close=1.8, volume=12.0)
    finals = (m.FinalBar(v1, at("10:01:10"), at("10:01:05")), m.FinalBar(v2, at("10:04:00"), at("10:03:50")))
    assert [b.close for b in m.bars_known_at(finals, at("10:02"))] == [1.5]
    assert [b.close for b in m.bars_known_at(finals, at("10:05"))] == [1.8]
    assert m.bars_known_at(finals, at("10:01")) == []
    assert [b.close for b in m.bars_known_at(finals, at("10:05"), before=ts)] == []


# ------------------------------------------------------------------------------------------------ the side of a lot
def test_the_side_of_a_lot_is_read_from_the_contract():
    m = gm()
    assert m.side_of("TSLA261218C00420000") == 1
    assert m.side_of("TSLA261218P00420000") == -1
    assert m.side_of("TSLA") is None and m.side_of("garbage") is None


# ------------------------------------------------------------------------------------------------ parity with the order
def _rule(series_by_k, ks=(1, 5, 15), *, j=5, hist_shift=0.0, rsi=61.0):
    out = []
    for k in ks:
        p = series_by_k[k].point(j)
        out.append({"k": k, "bar_end": p.bar_end.isoformat(), "macd_hist": p.hist + hist_shift, "rsi": p.rsi if p.rsi is not None else rsi})
    return {"readings": out}


def _sbk(rsi=61.0):
    return {k: series(k, [0.1 * i for i in range(12)], rsis=[rsi] * 12, atrs=[0.5] * 12) for k in (1, 5, 15)}


def test_the_gap_at_the_buy_differed_from_the_gates_recorded_reading():
    """The recomputation is held to the number the bot wrote on the order: equal passes; a different histogram makes the lot 'not judged', with the reason."""
    m = gm()
    sbk = _sbk()
    ok = m.check_parity(sbk, _rule(sbk))
    assert ok.ok is True and ok.checked == 3 and ok.why is None
    bad = m.check_parity(sbk, _rule(sbk, hist_shift=0.001))
    assert bad.ok is False
    assert "k=1" in bad.why and "macd_hist" in bad.why


def test_the_recomputed_rsi_is_held_to_the_order_too():
    m = gm()
    sbk = _sbk()
    rule_ = _rule(sbk)
    rule_["readings"][1]["rsi"] = 30.0
    bad = m.check_parity(sbk, rule_)
    assert bad.ok is False and "rsi" in bad.why


def test_a_missing_record_is_unknown_not_a_pass():
    """No ``rule`` on the order (the gate was off) or no readings: parity is unknown, and the lot is not judged on it."""
    m = gm()
    sbk = _sbk()
    for rec in (None, {}, {"readings": []}, {"readings": None}):
        p = m.check_parity(sbk, rec)
        assert p.ok is None and p.why


def test_a_reading_with_no_matching_bar_is_not_a_pass():
    m = gm()
    sbk = _sbk()
    rec = _rule(sbk)
    rec["readings"][0]["bar_end"] = at("03:00").isoformat()
    assert m.check_parity(sbk, rec).ok is False
    rec2 = {"readings": [{"k": 1, "bar_end": "not a time", "macd_hist": 0.1, "rsi": 50.0}]}
    assert m.check_parity(sbk, rec2).ok is False


def test_a_reading_with_an_unknown_value_on_the_order_is_skipped_not_matched_to_zero():
    """The gate recorded ``macd_hist`` None (warm-up): nothing to compare, not a zero to match."""
    m = gm()
    sbk = _sbk()
    rec = _rule(sbk)
    rec["readings"][0]["macd_hist"] = None
    out = m.check_parity(sbk, rec)
    assert out.ok is True and out.checked == 2
