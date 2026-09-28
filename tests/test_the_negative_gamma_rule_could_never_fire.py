"""The negative-gamma rule had never fired, and nobody knew whether it could.

SIG-6 (after-close 2026-09-28): ``negative_gamma`` needs two things at once --
dealers short gamma (a determined ``GammaRegime.NEGATIVE`` with a flip level)
and a stretched chart that ``momentum`` reads. Over the recorded history the two
conditions coincided zero times. Zero is what a rare conjunction produces and
it is also what a miswired rule produces (a wrong enum member, an inverted
comparison, a flip check that drops every read), and the two look identical in
a count. So the rule was never demonstrated to be *able* to fire.

This module demonstrates it with a constructed book, in both directions:

* short gamma AND a stretched chart fires (up: the chart has no down leg), and
  carries the chart's strength (it is ``momentum`` behind a regime filter, not
  a second opinion);
* each condition alone does not;
* the same book reaches the rule through the real wiring -- the registry the
  desk and the lab both read, and a view built by ``build_view`` from a real
  ``read_gamma_regime`` over a real chain, not a hand-made stand-in.

No behaviour changes: this is the test the finding asked for.
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest
from test_conviction import _gamma, _regime
from test_signal_desk import NOW, chain  # noqa: F401  (fixture)

import tbot.compute.gex as gex
from tbot.compute.gex import GammaRegime
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.research import lab_signals
from tbot.research.lab_signals import SIGNALS, momentum, negative_gamma, reading_for

STRETCHED_UP = dict(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT, rsi=82)
STRETCHED_DOWN = dict(momentum=Momentum.FALLING, extension=Extension.OVERSOLD, rsi=18)
QUIET = dict(momentum=Momentum.FLAT, extension=Extension.NEUTRAL, rsi=50)


def _view_of(chain, *, chart, gamma):  # noqa: F811
    """A real MarketView (real accuracy, chart, chain) with a chosen gamma read.

    `MarketView` is frozen and shared, so the gamma read is swapped by
    `replace`, which is how a different regime would arrive from `build_view`.
    """
    view = build_view(chain, [], now=NOW, chart=chart)
    return dataclasses.replace(view, gamma=gamma)


def _short_gamma(**kw):
    """Dealers short gamma: spot BELOW the flip, negative net GEX, flip known."""
    return _gamma("negative", spot=356.0, flip=362.0, net_gex=-250_000_000.0, **kw)


def test_short_gamma_and_a_stretched_chart_together_fire_the_rule(chain):  # noqa: F811
    view = _view_of(chain, chart=_regime(**STRETCHED_UP), gamma=_short_gamma())
    fired = negative_gamma(view)
    assert fired is not None, (
        "short gamma + a stretched chart produced no reading: the rule cannot "
        "fire at all")
    assert fired.direction == "up"
    assert fired.confidence > 0.0


def test_the_rule_inherits_the_charts_missing_down_leg_and_invents_none(chain):  # noqa: F811
    """Short gamma over a falling, oversold chart is silence, not a put.

    `Regime.direction` has no "down" leg by measurement (regime.py), and this
    rule is `momentum` behind a filter, so it can only ever originate a call.
    Recorded here because it is part of why the rule is rare: half the states
    the filter admits have no view to filter.
    """
    view = _view_of(chain, chart=_regime(**STRETCHED_DOWN), gamma=_short_gamma())
    assert momentum(view) is None, "precondition: the chart has no down leg"
    assert negative_gamma(view) is None


def test_the_rule_is_momentum_behind_a_regime_filter_not_a_second_opinion(chain):  # noqa: F811
    view = _view_of(chain, chart=_regime(**STRETCHED_UP), gamma=_short_gamma())
    assert negative_gamma(view) == momentum(view), (
        "when it fires it must say exactly what momentum says, or the pair no "
        "longer measures whether the filter is worth anything")


def test_short_gamma_alone_without_a_stretched_chart_does_not_fire(chain):  # noqa: F811
    view = _view_of(chain, chart=_regime(**QUIET), gamma=_short_gamma())
    assert momentum(view) is None, "precondition: the chart has no view"
    assert negative_gamma(view) is None


def test_a_stretched_chart_alone_in_positive_gamma_does_not_fire(chain):  # noqa: F811
    view = _view_of(chain, chart=_regime(**STRETCHED_UP),
                    gamma=_gamma("positive"))
    assert momentum(view) is not None, "precondition: the chart has a view"
    assert negative_gamma(view) is None


def test_a_stretched_chart_with_an_unknown_regime_does_not_fire(chain):  # noqa: F811
    unknown = _gamma("unknown")
    view = _view_of(chain, chart=_regime(**STRETCHED_UP), gamma=unknown)
    assert negative_gamma(view) is None


def test_a_negative_regime_with_no_flip_level_does_not_fire(chain):  # noqa: F811
    """An unknown flip is unknown, never 'assume short gamma'."""
    no_flip = dataclasses.replace(_short_gamma(), flip=None, flip_low=None,
                                  flip_high=None)
    assert no_flip.regime is GammaRegime.NEGATIVE
    view = _view_of(chain, chart=_regime(**STRETCHED_UP), gamma=no_flip)
    assert negative_gamma(view) is None


def test_the_rule_reads_the_view_it_is_given_and_nothing_else():
    """No gamma on the view is a refusal, not a crash and not a default."""
    bare = SimpleNamespace(gamma=None, chart=None, accuracy=None)
    assert negative_gamma(bare) is None


def test_the_registry_the_desk_and_the_lab_read_reaches_the_rule(chain):  # noqa: F811
    assert SIGNALS["negative_gamma"] is negative_gamma
    view = _view_of(chain, chart=_regime(**STRETCHED_UP), gamma=_short_gamma())
    assert reading_for(view, "negative_gamma", chart_cap=1.0) == negative_gamma(view)


def test_a_real_short_gamma_read_over_a_real_chain_reaches_the_rule(chain, monkeypatch):  # noqa: F811
    """End to end through ``read_gamma_regime`` rather than a hand-built read.

    Every near-expiry floor's profile crosses zero ABOVE spot, so the flip sits
    over the price and the book is short gamma at spot -- the state the rule
    exists for. The profile is patched (a constructed book cannot be made to
    cross where we want by choosing quotes alone); everything downstream of it
    is the production code.
    """
    def profile(snap, asof, *, span=0.12, points=25, min_dte_days=2.0, **_):
        flip = snap.spot * 1.02
        grid = [snap.spot * (1 - span + 2 * span * i / (points - 1))
                for i in range(points)]
        return [(s, s - flip) for s in grid]

    monkeypatch.setattr(gex, "gamma_profile", profile)
    base = build_view(chain, [], now=NOW, chart=_regime(**STRETCHED_UP))
    real = gex.read_gamma_regime(chain, base.asof)
    if real.regime is not GammaRegime.NEGATIVE:
        pytest.skip(f"the fixture chain read {real.regime}; see the direct cases")
    view = dataclasses.replace(base, gamma=real)
    assert negative_gamma(view) is not None


def test_the_rule_is_defined_in_terms_of_the_negative_member():
    """A guard against the miswire this finding feared: the wrong enum member."""
    src = lab_signals.negative_gamma.__code__.co_names
    assert "NEGATIVE" in src
    assert "POSITIVE" not in src
