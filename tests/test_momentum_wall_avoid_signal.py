"""`momentum_wall_avoid`: D_momentum's own reading, refused near the gamma flip.

GAMMA-WALL-AVOID (8 Nov 2026, docs/AUDIT-2026-11-07-full-system-review.md,
professional-practice comparison). `negative_gamma` already tests using the
gamma flip to call a DIRECTION (measured weak, T05, 3% credence). Nothing in
this repo had tried the other use of the same data: refusing to trade near
the wall at all, as a pure risk control. These tests prove the rule reads
exactly what it claims to -- momentum's own direction, refused only when spot
sits within the flip's own measured uncertainty band (or the stated 0.5%
floor), and passed through unchanged everywhere else.
"""
from __future__ import annotations

import dataclasses

from test_conviction import _regime
from test_signal_desk import NOW, chain  # noqa: F401  (fixture)

from tbot.compute.gex import GammaRegime, RegimeRead
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.shadow_learning.research.lab_signals import (
    LAB_ONLY_SIGNALS,
    SIGNALS,
    momentum,
    momentum_wall_avoid,
    reading_for,
)


def _gamma(*, spot=350.0, flip, flip_band=0.0):
    """A gamma read at an exact, stated distance from ``flip``, band width controlled."""
    return RegimeRead(regime=GammaRegime.POSITIVE, spot=spot, flip=flip,
                      flip_low=flip - flip_band / 2.0, flip_high=flip + flip_band / 2.0,
                      net_gex=1.0, coverage=0.80)


def _view(chain, *, gamma):  # noqa: F811
    chart = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=80.0, hist=0.5, crossed="up")
    view = build_view(chain, [], now=NOW, chart=chart)
    return dataclasses.replace(view, gamma=gamma)


def test_far_from_the_flip_reads_exactly_like_plain_momentum(chain):  # noqa: F811
    # Spot $350 vs flip $300: 16.7% away, far outside any band this book uses.
    view = _view(chain, gamma=_gamma(spot=350.0, flip=300.0, flip_band=0.0))
    fired = momentum_wall_avoid(view)
    assert fired is not None
    assert fired == momentum(view), "clear of the wall, this must be exactly momentum's reading"


def test_inside_the_fixed_floor_refuses_even_with_a_zero_width_band(chain):  # noqa: F811
    # Spot $350 vs flip $349.80: 0.057% away, inside the 0.5% floor though the
    # measured band itself is zero-width.
    view = _view(chain, gamma=_gamma(spot=350.0, flip=349.80, flip_band=0.0))
    assert momentum_wall_avoid(view) is None


def test_inside_a_wide_measured_band_refuses_even_outside_the_fixed_floor(chain):  # noqa: F811
    # Spot $350 vs flip $348.25: 0.5% away -- right at the fixed floor -- but
    # the flip's own measured band is 2% of spot, wider than the floor, and
    # the distance sits inside IT.
    view = _view(chain, gamma=_gamma(spot=350.0, flip=348.25, flip_band=7.0))
    assert momentum_wall_avoid(view) is None


def test_just_outside_the_wider_of_the_two_bands_still_fires(chain):  # noqa: F811
    view = _view(chain, gamma=_gamma(spot=350.0, flip=340.0, flip_band=7.0))
    fired = momentum_wall_avoid(view)
    assert fired is not None
    assert fired == momentum(view)


def test_no_flip_level_at_all_refuses_rather_than_assuming_clear(chain):  # noqa: F811
    unlocated = RegimeRead(regime=GammaRegime.UNKNOWN, spot=350.0, flip=None,
                           flip_low=None, flip_high=None, net_gex=0.0, coverage=0.1)
    view = _view(chain, gamma=unlocated)
    assert momentum_wall_avoid(view) is None


def test_an_unreadable_chart_does_not_fire():
    from types import SimpleNamespace
    bare = SimpleNamespace(chart=None, accuracy=None,
                           gamma=RegimeRead(regime=GammaRegime.POSITIVE, spot=350.0,
                                           flip=300.0, flip_low=299.0, flip_high=301.0,
                                           net_gex=1.0, coverage=0.8))
    assert momentum_wall_avoid(bare) is None


def test_the_lab_only_registry_reaches_the_rule(chain):  # noqa: F811
    assert LAB_ONLY_SIGNALS["momentum_wall_avoid"] is momentum_wall_avoid
    view = _view(chain, gamma=_gamma(spot=350.0, flip=300.0, flip_band=0.0))
    assert reading_for(view, "momentum_wall_avoid") == momentum_wall_avoid(view)


def test_the_rule_never_becomes_a_live_desk_sub_signal(chain):  # noqa: F811
    """`signal_desk.LIVE_SIGNALS` derives from `lab_signals.SIGNALS`'s own keys
    -- this rule must stay out of that dict, or it silently becomes a real
    sub-signal the live/shadow desk proposes on."""
    assert "momentum_wall_avoid" not in SIGNALS
    assert "momentum_wall_avoid" not in LIVE_SIGNALS
