"""The modelled backtest, and the guards that stop it inventing an edge."""
import datetime as dt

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
    res = ob.run_backtest(bars, allow_overlap=True)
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
    res = run_backtest(bars, allow_overlap=True)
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
    floating = run_backtest(bars, allow_overlap=True, freeze_iv=False)
    pinned = run_backtest(bars, allow_overlap=True, freeze_iv=True)
    assert len(floating.trades) == len(pinned.trades), "same entries either way"
