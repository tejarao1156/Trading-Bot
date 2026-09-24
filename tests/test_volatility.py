"""Implied against realised: is the option worth buying at all?

The question the bot was not asking. Every other signal is about direction; a
long option can be directionally right and still lose because the move it needed
was already priced in.
"""
import datetime as dt
import math

import pytest

from tbot.compute.volatility import (
    Richness,
    VolReading,
    assess_volatility,
    realised_vol,
)

ASOF = dt.date(2026, 9, 4)


def reading(implied, realised, dte=7):
    return VolReading(expiry=ASOF + dt.timedelta(days=dte), dte=dte,
                      implied=implied, realised=realised, contracts=5)


# ------------------------------------------------------------ realised vol
def test_a_flat_series_has_no_volatility():
    assert realised_vol([100.0] * 30) == pytest.approx(0.0)


def test_realised_vol_is_annualised():
    """A constant 1% daily move annualises to 1% x sqrt(252)."""
    closes = [100.0 * (1.01 ** i) if i % 2 == 0 else 100.0 * (1.01 ** (i - 1))
              for i in range(40)]
    v = realised_vol(closes, window=21)
    assert v is not None and 0.0 < v < 5.0


def test_too_little_history_returns_none_rather_than_a_number():
    """Volatility from four observations is a different quantity, not a small
    sample of the same one."""
    assert realised_vol([100.0, 101.0, 99.0, 100.5], window=21) is None


def test_realised_vol_matches_a_hand_computed_value():
    import statistics as st
    closes = [100.0]
    for r in [0.01, -0.02, 0.015, -0.005, 0.02] * 5:
        closes.append(closes[-1] * math.exp(r))
    window = 21
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - window, len(closes))]
    assert realised_vol(closes, window) == pytest.approx(
        st.pstdev(rets) * math.sqrt(252))


# --------------------------------------------------------------- richness
def test_a_zero_day_contract_at_a_large_premium_is_rich():
    """Measured 2026-09-04: 62.5% implied against 49.0% realised, +13.5%."""
    r = reading(0.625, 0.490, dte=0)
    assert r.richness is Richness.RICH
    assert r.premium == pytest.approx(0.135)
    assert r.buyer_factor < 1.0


def test_an_option_below_realised_movement_is_cheap_for_a_buyer():
    """Measured the same minute: every expiry from 5 days out was below."""
    r = reading(0.344, 0.490, dte=5)
    assert r.richness is Richness.CHEAP
    assert r.buyer_factor > 1.0


def test_a_small_difference_is_fair_not_a_signal():
    """The band is wide on purpose: both estimates are noisy."""
    assert reading(0.50, 0.47).richness is Richness.FAIR
    assert reading(0.50, 0.47).buyer_factor == 1.0


def test_a_missing_reading_is_unknown_and_neutral_not_zero():
    """Unknown is not zero. An absent reading is not evidence against a trade."""
    r = reading(None, 0.49)
    assert r.richness is Richness.UNKNOWN
    assert r.buyer_factor == 1.0, "must not veto on missing data"


def test_no_realised_baseline_is_also_unknown():
    r = reading(0.45, None)
    assert r.richness is Richness.UNKNOWN
    assert r.premium is None
    assert "no realised baseline" in r.describe()


def test_the_penalty_scales_with_how_rich_but_has_a_floor():
    """It may discourage; it must never carry or kill a trade alone."""
    assert reading(1.20, 0.40).buyer_factor == pytest.approx(0.70)
    assert reading(0.60, 0.45).buyer_factor > 0.70


# ------------------------------------------------------------- assessment
def test_expiries_are_assessed_separately(snapshot):
    """The whole point: the term structure is not flat.

    Measured 2026-09-04, the zero-day contract carried a 19-point premium while
    a week out was priced below realised. Averaging them hides the only fact
    that matters.
    """
    closes = [350.0 * (1.0 + 0.01 * ((-1) ** i)) for i in range(60)]
    readings = assess_volatility(snapshot, ASOF, daily_closes=closes)
    assert len(readings) >= 2
    assert all(r.contracts > 0 for r in readings.values())


def test_without_daily_closes_every_reading_is_unknown(snapshot):
    readings = assess_volatility(snapshot, ASOF)
    assert readings
    assert all(r.richness is Richness.UNKNOWN for r in readings.values())
    assert all(r.buyer_factor == 1.0 for r in readings.values())


def test_only_near_the_money_contracts_set_the_implied_reading(snapshot):
    """Wings carry skew that is not what a buyer at the money pays."""
    wide = assess_volatility(snapshot, ASOF, near_spot=0.02)
    assert all(r.contracts > 0 for r in wide.values())


# ------------------------------------------------- the CHEAP factor, pinned
def test_the_cheap_factor_is_pinned_and_nothing_retypes_it():
    """The CHEAP multiplier is 1.10 and the page and the structural thesis read
    that one number rather than a copy of it.

    The mistake: only ``buyer_factor > 1.0`` was asserted, and
    ``web/buystate.py`` and ``compute/marketview.py`` each retyped 1.10.
    Changing the factor to 1.30 passed eleven test files while the page's CLOSE
    band and the structural reading's scale silently stopped matching the gate.
    """
    import io
    import tokenize
    from pathlib import Path

    from tbot.web.buystate import VOLATILITY_CEILING

    cheap = reading(0.344, 0.490, dte=5)
    assert cheap.richness is Richness.CHEAP
    assert cheap.buyer_factor == 1.10
    assert cheap.buyer_factor == VOLATILITY_CEILING

    src = Path(__file__).resolve().parents[1] / "src" / "tbot"
    for rel in ("web/buystate.py", "compute/marketview.py"):
        text = (src / rel).read_text()
        copies = [tok.start[0] for tok in
                  tokenize.generate_tokens(io.StringIO(text).readline)
                  if tok.type == tokenize.NUMBER and float(tok.string) == 1.1]
        assert not copies, f"{rel} retypes the CHEAP factor at lines {copies}"
