"""Part E, his custom sell price: the target T set at the buy from the size of the MACD gap (7 Dec 2026). Tests first.

ATR14 is R-D's formula, held here by an independent restatement. An unknown reading sets 15% and is counted, never a guess. The fill line (E3) says what the spread cost.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import ET
from tests._gap_max_support import gm, lot, path_from


def _bars(n: int = 30, k: int = 5):
    out = []
    t0 = dt.datetime(2026, 12, 4, 9, 30, tzinfo=ET)
    price = 100.0
    for i in range(n):
        o = price
        c = price + (1.3 if i % 3 else -0.9)
        h = max(o, c) + 0.4 + (i % 4) * 0.1
        lo = min(o, c) - 0.3 - (i % 5) * 0.1
        out.append(Bar(ts=t0 + dt.timedelta(minutes=k * i), open=o, high=h, low=lo, close=c, volume=1000.0))
        price = c
    return out


def _atr_by_the_formula(bars, n=14):
    """R-D's ``rd_lib.atr14`` restated: ``pc`` of the first bar is NaN, so its true range is ``high - low`` (``nanmax`` ignores the NaN); the value at index i >= 13 is the mean of 14 true ranges."""
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b.high - b.low)
        else:
            p = bars[i - 1]
            trs.append(max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close)))
    return sum(trs[-n:]) / n


def test_atr14_equals_the_research_formula_on_a_fixture():
    """R-D's ``rd_lib.atr14``: the mean true range of the last 14 bars of one continuous series. Fewer than 14 bars is unknown, never a short mean."""
    bars = _bars(30)
    assert math.isclose(gm().atr14(bars), _atr_by_the_formula(bars), rel_tol=1e-12)
    assert gm().atr14(bars[:13]) is None
    assert math.isclose(gm().atr14(bars[:14]), _atr_by_the_formula(bars[:14]), rel_tol=1e-12)
    assert math.isclose(gm().atr14(bars[:21]), _atr_by_the_formula(bars[:21]), rel_tol=1e-12)


def test_atr_with_a_zero_or_bad_bar_is_unknown_and_never_zero():
    bars = _bars(20)
    bad = list(bars)
    bad[10] = Bar(ts=bad[10].ts, open=1.0, high=float("nan"), low=1.0, close=1.0, volume=1.0)
    assert gm().atr14(bad) is None
    assert gm().atr14([]) is None


@pytest.mark.parametrize("value, tier", [(0.1453445252994383, 0), (0.14534452529944, 1), (0.31449565586893, 1), (0.3144956558690, 2), (-5.0, 0), (None, None), (float("nan"), None)])
def test_a_tercile_uses_the_pinned_cuts_with_less_or_equal(value, tier):
    """``<=`` the first cut is LOW, ``<=`` the second MID, above it HIGH: exactly the research's rule."""
    assert gm().tercile("HG5", value) == tier


def test_the_target_follows_the_map_and_an_unknown_reading_sets_15_and_is_counted():
    m = gm()
    spec = m.target_spec("TG_HG5")
    assert m.target_for(spec, {"HG5": 0.10}) == (0.10, True)
    assert m.target_for(spec, {"HG5": 0.20}) == (0.15, True)
    assert m.target_for(spec, {"HG5": 0.50}) == (0.20, True)
    assert m.target_for(spec, {"HG5": None}) == (0.15, False)
    assert m.target_for(spec, {}) == (0.15, False)
    assert m.target_for(m.target_spec("TG_HG5_DOWN"), {"HG5": 0.50}) == (0.10, True)
    assert m.target_for(m.target_spec("TG_HG5_UPW"), {"HG5": 0.50}) == (0.30, True)
    assert m.target_for(m.target_spec("TG_T30"), {}) == (0.30, True)


def test_both_is_20_when_both_are_high_10_when_both_are_low_else_15():
    m = gm()
    spec = m.target_spec("TG_BOTH5")
    assert m.target_for(spec, {"HG5": 0.50, "RG5": 30.0}) == (0.20, True)
    assert m.target_for(spec, {"HG5": 0.01, "RG5": 1.0}) == (0.10, True)
    assert m.target_for(spec, {"HG5": 0.50, "RG5": 1.0}) == (0.15, True)
    assert m.target_for(spec, {"HG5": 0.01, "RG5": 30.0}) == (0.15, True)
    assert m.target_for(spec, {"HG5": 0.50, "RG5": None}) == (0.15, False)
    assert m.target_for(spec, {"HG5": None, "RG5": 30.0}) == (0.15, False)


def test_every_target_is_inside_the_settings_range_and_the_live_reader_reads_it_back():
    """``profile_from_config`` silently reads a take-profit outside 0.05 to 0.30 as 0.15. Every target of every form must read back as itself."""
    from tbot.paper_trading.compute.long_term import profile_from_config
    from tbot.risk.long_term_take_profit import TAKE_PROFIT_KEY

    m = gm()
    base = dict(_dials())
    for spec in m.TP_TARGETS:
        for ts in ((0.0, 0.0), (1.0, 1.0), (0.0, 1.0)):
            readings = {"HG5": {0.0: 0.01, 1.0: 9.9}[ts[0]], "RG5": {0.0: 0.0, 1.0: 99.0}[ts[1]]}
            readings.update({k: readings["HG5"] for k in ("HG1", "HG10", "HG15", "HG30", "HP1", "HP5", "HP15")})
            readings.update({k: readings["RG5"] for k in ("RG1", "RG10", "RG15", "RG30")})
            t, _ = m.target_for(spec, readings)
            assert m.TP_T_MIN <= t <= m.TP_T_MAX
            assert profile_from_config({**base, TAKE_PROFIT_KEY: t}).take_profit_fraction == t


def _dials():
    from tests import _evening_arms_support as S

    return S.lot().dials.values


def test_a_target_outside_the_range_is_refused_before_the_replay():
    m = gm()
    with pytest.raises(ValueError):
        m.check_target(0.31)
    with pytest.raises(ValueError):
        m.check_target(0.04)
    assert m.check_target(0.20) == 0.20


def test_the_target_replay_changes_only_the_target():
    """A lot at +18% with T = 0.20 holds past the live +15% sale; T = 0.10 sells earlier. The control T = 0.15 is the live replay exactly (d = 0)."""
    import tbot.research.evening_arms as ea

    m = gm()
    x = lot(held=path_from(("10:21", "10:30", 8.0), ("10:31", "10:50", 9.4), ("10:51", "15:45", 8.9)))        # +17.5% for 20 minutes then +11%
    live = ea.replay(x)
    assert live.exit.reason == "long_term_target"
    out15 = m.evaluate_target(x, m.target_spec("TG_HG5"), {"HG5": 0.20})
    assert out15.t == 0.15 and out15.d_next == 0.0 and out15.d_same == 0.0
    out10 = m.evaluate_target(x, m.target_spec("TG_HG5"), {"HG5": 0.01})
    assert out10.t == 0.10 and out10.replay.exit.reason == "long_term_target"
    out20 = m.evaluate_target(x, m.target_spec("TG_HG5"), {"HG5": 0.90})
    assert out20.t == 0.20 and out20.replay.exit.reason != "long_term_target"        # holds past 15%, the live stop / floor / same-day rule decides
    assert out20.d_next != 0.0


def test_the_target_arm_never_reads_a_peak_rung_and_the_families_are_never_pooled():
    m = gm()
    assert m.TP_FAMILY == ("TG_HG5", "TG_BOTH5")
    assert not set(m.TP_FAMILY) & set(m.FAMILY)
    assert m.tp_version() != m.gm_version() and m.TP_TAG != m.RULE_TAG


def test_an_unknown_reading_lot_is_counted_and_a_lot_with_no_record_is_not_judged():
    m = gm()
    x = lot(held=path_from(("10:21", "15:45", 8.0)))
    out = m.evaluate_target(x, m.target_spec("TG_HG5"), {})
    assert out.known is False and out.t == 0.15 and out.d_next == 0.0


# ---------------------------------------------------------------------------- E3: what the spread cost on the real fills
def test_the_fill_line_reads_the_touch_and_the_spread_and_never_calls_unknown_zero():
    m = gm()
    buy = m.fill_given_up({"side": "BUY", "price": 8.10, "qty": 1, "spread_at_fill": 0.20, "touch_price": 8.10, "touch_gap_s": 1.0, "limit_price": 8.15})
    assert buy["given_up_usd"] == pytest.approx((8.10 - (8.10 - 0.10)) * 100)       # 10.0: the half spread
    assert buy["concession_usd"] == pytest.approx(0.0)
    sell = m.fill_given_up({"side": "SELL", "price": 8.00, "qty": 2, "spread_at_fill": 0.20, "touch_price": 8.00, "touch_gap_s": 1.0, "limit_price": 7.90})
    assert sell["given_up_usd"] == pytest.approx(((8.00 + 0.10) - 8.00) * 100 * 2)
    assert sell["concession_usd"] == pytest.approx(0.0)
    paid_under = m.fill_given_up({"side": "SELL", "price": 7.90, "qty": 1, "spread_at_fill": 0.20, "touch_price": 8.00, "touch_gap_s": 1.0, "limit_price": 7.90})
    assert paid_under["concession_usd"] == pytest.approx(10.0)        # a sell below the touch gave up $0.10 a share
    assert paid_under["given_up_usd"] == pytest.approx(20.0)
    paid_over = m.fill_given_up({"side": "BUY", "price": 8.20, "qty": 1, "spread_at_fill": 0.20, "touch_price": 8.10, "touch_gap_s": 1.0, "limit_price": 8.20})
    assert paid_over["concession_usd"] == pytest.approx(10.0)
    for missing in ({"touch_price": None}, {"spread_at_fill": None}, {"price": None}):
        rec = {"side": "BUY", "price": 8.1, "qty": 1, "spread_at_fill": 0.2, "touch_price": 8.1, "touch_gap_s": 1.0, "limit_price": 8.15, **missing}
        out = m.fill_given_up(rec)
        assert out["given_up_usd"] is None and out["why"]


def test_the_fill_line_says_what_it_does_not_claim():
    m = gm()
    lines = m.fill_lines([{"side": "BUY", "price": 8.1, "qty": 1, "spread_at_fill": 0.2, "touch_price": 8.1, "touch_gap_s": 1.0, "limit_price": 8.15}])
    text = "\n".join(lines)
    assert "fills at the touch" in text and "not measured" in text
    assert "saving" not in text.lower().replace("not a saving", "")


def test_the_target_replay_asks_for_the_take_profit_override_and_nothing_else(monkeypatch):
    """The stop, the floor and the same-day sale stay the live ones: the only override ever handed to the replay is the take-profit key."""
    import tbot.research.evening_arms as ea

    m = gm()
    seen = []
    real = ea.replay

    def spy(lot_, **kw):
        seen.append(kw.get("overrides"))
        return real(lot_, **kw)

    monkeypatch.setattr(ea, "replay", spy)
    x = lot(held=path_from(("10:21", "10:30", 8.0), ("10:31", "10:50", 9.4), ("10:51", "15:45", 8.9)))
    m.evaluate_target(x, m.target_spec("TG_HG5"), {"HG5": 0.90})
    overrides = [o for o in seen if o]
    assert overrides == [{m.TAKE_PROFIT_KEY: 0.20}]


def test_the_target_judging_holds_exactly_its_own_two_members_apart_from_the_peak_rungs():
    import datetime as dt

    import tbot.research.evening_arms as ea

    m = gm()
    x = lot(held=path_from(("10:21", "15:45", 8.0)))
    tl = m.TargetLot(x, {n: m.evaluate_target(x, m.target_spec(n), {"HG5": 0.9, "RG5": 0.9}) for n in m.TP_FAMILY}, True, None)
    rep = m.build_report({dt.date(2026, 12, 7): []}, clean_days={dt.date(2026, 12, 7)}, targets={dt.date(2026, 12, 7): [tl]})
    assert set(rep.json["tp_judging"]) == set(m.TP_FAMILY)
    assert not set(rep.json["tp_judging"]) & set(rep.json["judging"])
    assert set(rep.json["judging"]) == set(m.FAMILY)
    assert ea is not None
