"""`rsi_macd_loose`: RSI extreme plus a fresh MACD agreement, at a loosened band.

FREQUENCY-SCALING (6 Nov 2026, docs/audit/research/
shadow-trade-frequency-scaling-2026-11-06.md): the live `macd_rsi` strategy
requires RSI<=30/>=70 plus a fresh MACD cross agreeing, plus an ADX-flatness
filter this module cannot see (`Regime` carries no ADX field), and has fired
exactly once, ever. This book tests the RSI+MACD-agreement rule alone, with
the RSI band loosened to 35/65, to see whether the near-silence is a band
problem rather than a market-condition one. These tests prove the rule reads
exactly what it claims to, including the loosening itself (an RSI that the
live rule's 30/70 band would refuse but this book's 35/65 band accepts).
"""
from __future__ import annotations

from test_conviction import _regime
from test_signal_desk import NOW, chain  # noqa: F401  (fixture)

from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.shadow_learning.research.lab_signals import (
    LAB_ONLY_SIGNALS,
    SIGNALS,
    reading_for,
    rsi_macd_loose,
)


def _view(chain, *, rsi, hist, crossed):  # noqa: F811
    chart = _regime(Momentum.FALLING if crossed == "up" else Momentum.RISING,
                    Extension.OVERSOLD if crossed == "up" else Extension.OVERBOUGHT,
                    rsi=rsi, hist=hist, crossed=crossed)
    return build_view(chain, [], now=NOW, chart=chart)


def test_rsi_at_the_loosened_oversold_band_with_a_fresh_up_cross_fires_up(chain):  # noqa: F811
    view = _view(chain, rsi=34.0, hist=-0.8, crossed="up")
    fired = rsi_macd_loose(view)
    assert fired is not None, "RSI 34 + fresh up-cross + negative histogram must fire"
    assert fired.direction == "up"
    assert fired.confidence > 0.0


def test_rsi_at_the_loosened_overbought_band_with_a_fresh_down_cross_fires_down(chain):  # noqa: F811
    view = _view(chain, rsi=66.0, hist=0.8, crossed="down")
    fired = rsi_macd_loose(view)
    assert fired is not None, "RSI 66 + fresh down-cross + positive histogram must fire"
    assert fired.direction == "down"


def test_the_loosening_is_real_an_rsi_the_live_rule_would_refuse_still_fires(chain):  # noqa: F811
    """RSI 34 is inside this book's 35 band but outside the live rule's 30 band --
    the exact gap this book exists to test. If this failed to fire, the book
    would silently be testing the live rule's own band, not a looser one."""
    view = _view(chain, rsi=34.0, hist=-0.5, crossed="up")
    assert rsi_macd_loose(view) is not None


def test_rsi_outside_even_the_loosened_band_does_not_fire(chain):  # noqa: F811
    view = _view(chain, rsi=45.0, hist=-0.5, crossed="up")
    assert rsi_macd_loose(view) is None


def test_rsi_in_band_but_no_fresh_cross_does_not_fire(chain):  # noqa: F811
    view = _view(chain, rsi=34.0, hist=-0.5, crossed=None)
    assert rsi_macd_loose(view) is None


def test_rsi_in_band_with_the_cross_but_the_wrong_histogram_sign_does_not_fire(chain):  # noqa: F811
    """RSI oversold + an up-cross, but the histogram has not actually turned
    negative first -- the live rule's own requirement, preserved here."""
    view = _view(chain, rsi=34.0, hist=0.5, crossed="up")
    assert rsi_macd_loose(view) is None


def test_rsi_in_band_with_the_opposite_cross_does_not_fire(chain):  # noqa: F811
    view = _view(chain, rsi=34.0, hist=-0.5, crossed="down")
    assert rsi_macd_loose(view) is None


def test_an_unreadable_chart_does_not_fire():
    from types import SimpleNamespace
    bare = SimpleNamespace(chart=None, accuracy=None)
    assert rsi_macd_loose(bare) is None


def test_the_lab_only_registry_reaches_the_rule(chain):  # noqa: F811
    assert LAB_ONLY_SIGNALS["rsi_macd_loose"] is rsi_macd_loose
    view = _view(chain, rsi=34.0, hist=-0.5, crossed="up")
    assert reading_for(view, "rsi_macd_loose") == rsi_macd_loose(view)


def test_the_rule_never_becomes_a_sixth_live_desk_sub_signal(chain):  # noqa: F811
    """`signal_desk.LIVE_SIGNALS` is derived from `lab_signals.SIGNALS`'s own
    keys -- this rule must stay out of that dict, or it silently becomes a
    real sixth sub-signal the live/shadow desk proposes on."""
    assert "rsi_macd_loose" not in SIGNALS
    assert "rsi_macd_loose" not in LIVE_SIGNALS
