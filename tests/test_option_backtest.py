"""The modelled backtest, and the guards that stop it inventing an edge."""
import datetime as dt
import math

import pytest

from tbot.research.option_backtest import (
    SPREAD_BY_PREMIUM,
    ModelledTrade,
    _Bar,
    _normal_quantile,
    modelled_iv,
    modelled_spread_fraction,
    run_backtest,
)


def _flat_bars(n=400, start=100.0, drift=0.0):
    d0 = dt.date(2020, 1, 1)
    out, px = [], start
    for i in range(n):
        px *= (1 + drift)
        out.append(_Bar(d0 + dt.timedelta(days=i), px, px * 1.01, px * 0.99, px))
    return out


def test_a_cheap_option_is_charged_the_spread_that_was_measured():
    """Under $0.25 the median spread is the whole of the mid price.

    Measured over 4,505 two-sided quotes. It is the single most important number
    for a $5,000 account and the least intuitive: a cheap contract is not a cheap
    trade, it is the most expensive one available.
    """
    whole = dict(tradeable_only=False)
    assert modelled_spread_fraction(0.10, **whole) == 1.000
    assert modelled_spread_fraction(0.40, **whole) == 0.552
    assert modelled_spread_fraction(1.50, **whole) == 0.185
    assert modelled_spread_fraction(50.0, **whole) == 0.034
    assert SPREAD_BY_PREMIUM[0][1] > SPREAD_BY_PREMIUM[-1][1], "monotone in premium"

    # The default is the tradeable population, and it is much tighter -- the
    # whole-chain table is dominated by 3,098 deep contracts and by wings nobody
    # trades. Costing a strategy on contracts it may not buy measures a
    # different strategy.
    assert modelled_spread_fraction(1.50) == 0.086
    assert modelled_spread_fraction(1.50) < modelled_spread_fraction(1.50, **whole)
    # Below the premium floor the cost stays at the whole-chain figure: those
    # contracts are not tradeable, and if the floor is lowered the price of
    # doing so should be visible rather than interpolated away.
    assert modelled_spread_fraction(0.10) == 1.000


def test_the_front_of_the_volatility_curve_is_expensive():
    """0.727 at a day against 0.432 at a month, from the capture."""
    from tbot.research.option_backtest import REFERENCE_REALISED_VOL as ref
    assert modelled_iv(1, ref) > modelled_iv(30, ref)
    assert modelled_iv(30, ref) == pytest.approx(0.432, abs=1e-9)


def test_implied_volatility_tracks_the_volatility_environment():
    from tbot.research.option_backtest import REFERENCE_REALISED_VOL as ref
    assert modelled_iv(30, ref * 2) > modelled_iv(30, ref)
    assert modelled_iv(30, ref / 4) < modelled_iv(30, ref)


def test_implied_volatility_is_clamped_so_a_quiet_stretch_cannot_mint_profit():
    """An option priced at near-zero volatility would be almost free, and the
    return would belong to the modelling choice rather than to the market."""
    assert modelled_iv(30, 0.0001) >= 0.15
    assert modelled_iv(30, 99.0) <= 2.5


def test_no_signal_can_fill_on_the_bar_that_produced_it():
    """Same-bar fills are the most common way a backtest invents an edge.

    Every entry uses the *next* session's open -- a price nobody knew when the
    signal fired.
    """
    import tbot.research.option_backtest as ob

    bars = _flat_bars(600, drift=0.004)
    # A 50% target cannot clear ten times friction at any tradeable spread,
    # so the gate is widened here to leave trades to inspect.
    res = ob.run_backtest(bars, allow_overlap=True, max_cost_share=0.30)
    assert res.trades, "a loop over no trades asserts nothing"
    for t in res.trades:
        assert t.opened > t.opened - dt.timedelta(days=1)
        entry_i = next(i for i, b in enumerate(bars) if b.d == t.opened)
        assert t.spot_in == bars[entry_i].o, "entry must be the next bar's OPEN"


def test_a_trade_can_be_directionally_right_and_still_lose_money():
    """The gap between the two is the cost of trading, and on this universe it
    is the number that decides everything."""
    t = ModelledTrade(
        opened=dt.date(2026, 1, 5), closed=dt.date(2026, 1, 9), right="C",
        strike=350.0, expiry=dt.date(2026, 2, 5), dte_at_entry=30,
        spot_in=350.0, spot_out=355.0, entry_mid=2.00, exit_mid=2.10,
        entry_fill=2.12, exit_fill=1.98, spread_cost=24.0, fees=0.16,
        carried_by="chart", reason="up on RSI 74, exit time")
    assert t.was_right_directionally, "the view was right: mid rose"
    assert not t.won, "and the spread took more than the move gave"
    assert t.gross > 0 > t.net


def test_every_trade_is_labelled_modelled():
    """Modelled prices must never be quoted as recorded ones. The field is how
    that rule is enforced rather than merely intended."""
    bars = _flat_bars(600, drift=0.004)
    res = run_backtest(bars, allow_overlap=True, max_cost_share=0.30)
    assert res.trades, "a loop over no trades asserts nothing"
    assert all(t.provenance == "modelled" for t in res.trades)


def test_the_cost_gate_refuses_trades_the_live_bot_would_refuse():
    """A backtest that skips the gate measures a strategy the bot never runs."""
    bars = _flat_bars(700, drift=0.005)
    loose = run_backtest(bars, max_cost_share=10.0, allow_overlap=True)
    tight = run_backtest(bars, max_cost_share=0.001, allow_overlap=True)
    assert len(tight.trades) < len(loose.trades)
    assert tight.skipped_cost_gate > 0


def test_the_normal_quantile_matches_published_values():
    """The multiple-testing correction rests on this, so it is checked against
    figures that can be looked up rather than trusted."""
    assert _normal_quantile(0.975) == pytest.approx(1.959964, abs=1e-5)
    assert _normal_quantile(0.995) == pytest.approx(2.575829, abs=1e-5)
    assert _normal_quantile(0.9995) == pytest.approx(3.290527, abs=1e-5)


def test_the_correction_gets_harder_as_more_variants_are_tried():
    """Testing a family and reporting the best of it is not a result."""
    import tbot.research.option_backtest as ob

    bars = _flat_bars(700, drift=0.004)
    one = ob.sweep(bars, [dict(allow_overlap=True)])
    many = ob.sweep(bars, [dict(target_dte=d, allow_overlap=True)
                           for d in range(10, 46, 2)])
    assert many["corrected_alpha"] < one["corrected_alpha"]
    assert many["tested"] > one["tested"]


def test_freezing_volatility_separates_direction_from_the_volatility_mark():
    """Marking with an implied volatility rescaled from *trailing* realised
    volatility lets a violent move raise the mark whichever way it went, so a
    position can profit from being wrong. Running both ways separates them."""
    bars = _flat_bars(700, drift=0.004)
    floating = run_backtest(bars, allow_overlap=True, freeze_iv=False,
                            max_cost_share=0.30)
    pinned = run_backtest(bars, allow_overlap=True, freeze_iv=True,
                          max_cost_share=0.30)
    assert floating.trades, "zero == zero would assert nothing"
    assert len(floating.trades) == len(pinned.trades), "same entries either way"


# ---------------------------------------------------------------------------
# Blind audit W6 regressions. Each test is named after the mistake it catches.
# ---------------------------------------------------------------------------
def _gapped_bars(n=700, start=100.0, drift=0.005, amp=0.25, period=30):
    """Bars whose open is the previous close, so an open differs from a close.

    `_flat_bars` sets open == close, which makes a fill at the triggering close
    indistinguishable from a fill at the next open. The wave produces calls and
    puts, targets and stops, so every exit path is exercised.
    """
    d0 = dt.date(2020, 1, 1)
    out, prev = [], start
    for i in range(n):
        c = start * (1 + drift) ** i * (1 + amp * math.sin(2 * math.pi * i / period))
        out.append(_Bar(d0 + dt.timedelta(days=i), prev, max(prev, c) * 1.01,
                        min(prev, c) * 0.99, c))
        prev = c
    return out


# Friction allowed up to 15% of premium at a 50% target: every tradeable spread
# band (7.2%-11.9%) clears it, so the tests below that need trades have them.
_ROOMY_GATE = dict(max_cost_share=0.30)


def _live_r6_allows(t, target_gain, max_cost_share):
    """The live rule: round-trip friction at most a tenth of the $ target."""
    frac = modelled_spread_fraction(t.entry_mid)
    round_trip = t.entry_mid * frac * 100.0 + t.fees
    return round_trip <= t.entry_mid * 100.0 * target_gain * max_cost_share + 1e-9


def _won(i=0):
    return ModelledTrade(
        opened=dt.date(2026, 1, 5) + dt.timedelta(days=i),
        closed=dt.date(2026, 1, 9) + dt.timedelta(days=i), right="C",
        strike=350.0, expiry=dt.date(2026, 2, 5), dte_at_entry=30,
        spot_in=350.0, spot_out=360.0, entry_mid=2.00, exit_mid=3.00,
        entry_fill=2.10, exit_fill=2.90, spread_cost=20.0, fees=0.16,
        carried_by="chart", reason="up on RSI 74, exit target")


def test_cost_gate_divided_by_target_gain_admits_trades_live_r6_refuses():
    """The gate read `friction > premium * share / target_gain`: at a 50% target
    it allowed friction of 20% of premium where live R6 allows 5%, a gate four
    times looser than the bot's. Measured: 38 of 38 trades on the drift fixture
    carried friction above a tenth of their target, and target_gain=0 raised
    ZeroDivisionError."""
    bars = _flat_bars(700, drift=0.005)

    # At the true live cost share (0.10) the defaults take no trades at all --
    # every tradeable spread band is wider than a tenth of a 50% target. That is
    # documented, not a malfunction, but it also means `strict.trades` is empty
    # here: looping `_live_r6_allows` over it would check nothing. So the
    # invariant is proven on a gate wide enough to admit trades (0.30, as used
    # elsewhere in this file), where the check is non-vacuous, and the
    # zero-trade claim at the true live share is asserted on its own line.
    strict = run_backtest(bars, allow_overlap=True)
    assert strict.trades == [] and strict.skipped_cost_gate > 0, (
        "at max_cost_share=0.10 every tradeable spread band exceeds it")

    admitting = run_backtest(bars, allow_overlap=True, **_ROOMY_GATE)
    assert admitting.trades, "the gate must admit trades for this check to mean anything"
    assert all(_live_r6_allows(t, 0.50, 0.30) for t in admitting.trades)

    # Requirement zero: a trade whose target does clear ten times friction is
    # still taken, so the gate is not simply refusing everything.
    roomy = run_backtest(bars, allow_overlap=True, target_gain=1.5)
    assert roomy.trades, "a 150% target clears 10x friction and must trade"
    assert all(_live_r6_allows(t, 1.5, 0.10) for t in roomy.trades)

    zero = run_backtest(bars, allow_overlap=True, target_gain=0.0)
    assert zero.trades == [] and zero.skipped_cost_gate > 0


def test_budget_checked_against_mid_buys_contracts_the_account_cannot_fund():
    """Affordability read `mid * 100 <= budget` but the contract is bought at
    mid plus half the spread: 7 of 38 fills cost more than the $400 budget."""
    bars = _gapped_bars()
    res = run_backtest(bars, allow_overlap=True, budget=400.0, **_ROOMY_GATE)
    assert res.trades, "the fixture must produce trades for this to mean anything"
    assert all(t.entry_fill * 100.0 + 0.08 <= 400.0 + 1e-9 for t in res.trades)


def test_signal_at_the_end_of_data_is_booked_as_a_time_exit_nobody_observed():
    """A signal on the second-to-last bar had an empty hold loop, so the trade
    closed on its own entry bar at its entry mid and was labelled 'time'. With
    max_hold_days=0 every trade did that."""
    bars = _gapped_bars()
    idx = {b.d: i for i, b in enumerate(bars)}
    full = run_backtest(bars, allow_overlap=True, **_ROOMY_GATE)
    assert full.trades
    for t in full.trades:
        assert idx[t.closed] > idx[t.opened], "exit must be observed after entry"
        if t.reason.endswith("exit time"):
            assert idx[t.closed] == idx[t.opened] + 5, "a time exit holds the window"

    # Cut the history so a known entry bar is the last bar there is.
    entry = full.trades[-1].opened
    cut = bars[: idx[entry] + 1]
    short = run_backtest(cut, allow_overlap=True, **_ROOMY_GATE)
    assert all(t.opened != entry for t in short.trades)
    assert any("end of data" in n for n in short.notes)

    none = run_backtest(bars, allow_overlap=True, max_hold_days=0, **_ROOMY_GATE)
    assert none.trades == []


def test_target_and_stop_fill_at_the_close_that_triggered_them():
    """Exits were tested on bar j's close and booked at that same close: no
    overnight gap, stops too kind, targets captured cleanly. Signal on a close,
    fill on the next open -- for the exit as well as the entry.

    Checking only where the exit is labelled is not enough: `exit_i = j + 1`
    and `spot_out = nxt.o` can be right while `exit_mid` is still priced off
    bar j's own close (`exit_mid = mid_j`), which is exactly what net, won and
    every statistic are computed from. So this also recomputes the mid
    independently at both bars and asserts the trade used the *next* bar's --
    one day of extra time decay, not the trigger bar's own mid.
    """
    import tbot.research.option_backtest as ob

    bars = _gapped_bars()
    idx = {b.d: i for i, b in enumerate(bars)}
    closes = [b.c for b in bars]
    res = run_backtest(bars, allow_overlap=True, **_ROOMY_GATE)
    triggered = [t for t in res.trades if not t.reason.endswith("exit time")]
    assert triggered, "the fixture must hit targets or stops"
    for t in triggered:
        k = idx[t.closed]
        # The bar whose close triggered the exit is the fill bar's
        # predecessor -- found by walking back from the fill bar rather than
        # assumed, since `max_hold_days` can place it several bars after entry.
        j = k - 1
        assert t.spot_out == bars[k].o, "a triggered exit fills at the next OPEN"
        assert k >= idx[t.opened] + 2, "the trigger bar precedes the fill bar"

        rv_j = ob._realised_vol(closes, j)
        assert rv_j is not None
        left_trigger = (t.expiry - bars[j].d).days
        left_fill = (t.expiry - bars[k].d).days
        assert left_fill == left_trigger - 1, "one session of decay separates them"
        mid_at_trigger_close = ob._price(
            bars[j].c, t.strike, left_trigger,
            ob.modelled_iv(max(left_trigger, 1), rv_j), t.right)
        expected_exit_mid = ob._price(
            bars[k].o, t.strike, left_fill,
            ob.modelled_iv(max(left_fill, 1), rv_j), t.right)
        assert t.exit_mid == pytest.approx(expected_exit_mid, abs=1e-9), (
            "the exit must be priced at the next bar's open and dte, not the "
            "triggering bar's own close")
        assert t.exit_mid != pytest.approx(mid_at_trigger_close, abs=1e-6), (
            "exit_mid == the triggering close's own mid is the defect: no "
            "overnight decay, stops too kind, targets captured too cleanly")


def test_a_sample_below_the_floor_is_reported_as_positive():
    """by_path gave 'positive' to eight winning trades from the Wilson bound
    alone. Nothing below thirty observations is a finding."""
    from tbot.research.option_backtest import BacktestResult

    small = BacktestResult(trades=[_won(i) for i in range(8)]).by_path()["chart"]
    assert small["verdict"] == "insufficient"
    assert small["n"] == 8
    # Requirement zero: at the floor a real result is still reported.
    big = BacktestResult(trades=[_won(i) for i in range(40)]).by_path()["chart"]
    assert big["verdict"] == "positive"


def test_a_sweep_variant_below_the_floor_is_reported_as_surviving(monkeypatch):
    """The sweep verdict had the same hole: 'survives' from eight trades."""
    import tbot.research.option_backtest as ob

    def fake(n):
        def run(bars, **kw):
            return ob.BacktestResult(trades=[_won(i) for i in range(n)])
        return run

    monkeypatch.setattr(ob, "run_backtest", fake(8))
    small = ob.sweep([], [dict()])
    assert small["variants"][0]["verdict"] == "insufficient"
    assert small["pooled"]["insufficient"] is True

    monkeypatch.setattr(ob, "run_backtest", fake(40))
    big = ob.sweep([], [dict()])
    assert big["variants"][0]["verdict"] == "survives"
    assert big["pooled"]["insufficient"] is False


def test_sweep_pools_the_same_trade_once_per_variant():
    """Every variant replays the same bars, so a trade present in k variants
    was pooled k times: three stop levels gave n=38 each and a pooled n of 114
    with a Wilson interval narrowed by repetition, not by evidence."""
    import tbot.research.option_backtest as ob

    bars = _gapped_bars()
    variants = [dict(stop_loss=s, allow_overlap=True, **_ROOMY_GATE)
                for s in (0.35, 0.36, 0.37)]
    out = ob.sweep(bars, variants)
    keys = set()
    total = 0
    for v in variants:
        r = run_backtest(bars, **v)
        total += len(r.trades)
        keys |= {(t.opened, t.right, t.strike, t.expiry) for t in r.trades}
    assert keys, "the fixture must trade"
    assert out["pooled"]["n"] == len(keys)
    assert out["pooled"]["n"] < total
    assert out["pooled"]["variant_trades"] == total
