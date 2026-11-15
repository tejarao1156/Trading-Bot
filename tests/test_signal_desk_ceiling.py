"""The capability ladder's ceiling binds every signal the desk reads, not one.

``decision._capped`` holds a contract's conviction under the ladder's
confidence ceiling -- 0.75 at L3_REDUCED, "this system is not fit to be
confident" -- but it reads the ceiling off the *reading*. On the signal desk
only ``conviction`` inherited one, because it copies ``view.reading``, which
``build_view`` stamps with the level's ceiling. ``momentum`` and
``negative_gamma`` build theirs with ``chart_only_reading`` and no ceiling,
``mean_reversion`` and ``macd_cross`` with ``explain``'s default of 1.0, and
``propose_signal_desk`` never read ``level.confidence_ceiling`` itself.

Measured on this fixture (RSI 88, reading 0.884): at L3_REDUCED conviction
scored 0.6911 while momentum and mean_reversion -- and their mirrors -- kept
0.8146, identical to L4_FULL. With the acting bar between those two numbers a
degraded cycle opened four paper positions the ladder had already refused to
conviction on the same chart. That is the defect ``_capped``'s own docstring
says was closed, reopened through the desk.

Both directions are tested, because requirement zero is that a guard does not
refuse a legitimate trade: L4_FULL is untouched, and a reading already under
the ceiling scores exactly what it scored before.
"""
from __future__ import annotations

import pytest
from test_conviction import _regime
from test_signal_desk import NOW, _propose, _rows, chain  # noqa: F401  (fixture)

from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.config import load_config
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import propose_signal_desk

# Between the capped score (0.6911) and the uncapped one (0.8146) at RSI 88 --
# the band in which the ceiling is the only thing deciding whether to act.
BAR_BETWEEN_CAPPED_AND_UNCAPPED = 0.75

CHARTED_SIGNALS = ("conviction", "momentum", "mean_reversion")


def _view(chain, level, rsi):  # noqa: F811
    chart = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=rsi)
    # As app.py's `propose` does: `build_view` is given the level's own
    # ceiling, which is how `conviction` came to be the one signal it bound.
    return build_view(chain, [], now=NOW, chart=chart,
                      confidence_ceiling=level.confidence_ceiling)


def _factors(intents):
    return {i.meta["strategy"]: i.meta["factors"]["signal_desk"] for i in intents}


def test_a_degraded_cycle_acted_on_desk_signals_the_ceiling_held_below_the_bar(
        chain):  # noqa: F811
    """At L3_REDUCED no desk signal may act on a score the ceiling forbids.

    The bar sits between what the 0.75 ceiling allows and what the uncapped
    reading scores. Before the fix momentum and mean_reversion (and both
    mirrors) still produced intents here while conviction, reading the same
    chart, produced none.
    """
    cfg = load_config({}) | {"learning_act_threshold":
                             BAR_BETWEEN_CAPPED_AND_UNCAPPED}
    view = _view(chain, Level.L3_REDUCED, rsi=88)
    intents, note = _propose(view, cfg, level=Level.L3_REDUCED)
    assert intents == [], (
        f"a degraded cycle acted above its ceiling: {_factors(intents)}")
    # The desk still read every signal -- it was the acting that was held.
    for name in CHARTED_SIGNALS:
        assert f"{name}: " in note


def test_every_desk_signal_scores_under_the_same_ceiling_at_l3(chain):  # noqa: F811
    """Not only the bar-crossing case: every signal's contract score is held.

    Before the fix, conviction scored 0.6911 and every other charted signal
    0.8146 from the same 0.884 reading -- the ceiling bound one of five.
    """
    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    view = _view(chain, Level.L3_REDUCED, rsi=88)
    intents, _ = _propose(view, cfg, level=Level.L3_REDUCED)
    factors = _factors(intents)
    for name in CHARTED_SIGNALS:
        for tag in (name, f"{name}_inverted"):
            assert tag in factors, f"{tag} produced no intent at all"
            assert factors[tag] == pytest.approx(factors["conviction"]), (
                f"{tag} scored {factors[tag]:.4f}, conviction "
                f"{factors['conviction']:.4f}, from one chart at one level")


def test_the_ceiling_does_not_refuse_a_full_capability_trade(chain):  # noqa: F811
    """Requirement zero, the other direction: at L4_FULL the ceiling is 1.0
    and every signal that acted before still acts, at its uncapped score."""
    cfg = load_config({}) | {"learning_act_threshold":
                             BAR_BETWEEN_CAPPED_AND_UNCAPPED}
    view = _view(chain, Level.L4_FULL, rsi=88)
    intents, _ = _propose(view, cfg, level=Level.L4_FULL)
    factors = _factors(intents)
    for name in CHARTED_SIGNALS:
        for tag in (name, f"{name}_inverted"):
            assert factors.get(tag) == pytest.approx(0.8146, abs=1e-4), factors


def test_a_reading_already_under_the_ceiling_is_untouched_at_l3(chain):  # noqa: F811
    """RSI 80 reads 0.74, under the 0.75 ceiling: L3 must score exactly what
    L4 scores, so the guard costs a sub-ceiling reading nothing."""
    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    l4, _ = _propose(_view(chain, Level.L4_FULL, rsi=80), cfg,
                     level=Level.L4_FULL)
    l3, _ = _propose(_view(chain, Level.L3_REDUCED, rsi=80), cfg,
                     level=Level.L3_REDUCED)
    assert _factors(l3) == pytest.approx(_factors(l4))
    assert len(_factors(l3)) == 6


def _graded(chain, level, bar):  # noqa: F811
    cfg = load_config({}) | {"learning_act_threshold": bar}
    view = _view(chain, level, rsi=88)
    out: list = []
    propose_signal_desk(
        view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg,
        cap=250.0, act_threshold=bar, chart_cap=1.0, level=level,
        venue_is_remote=None, readings_out=out)
    return [r for r in out if r[0].removesuffix("_inverted") in CHARTED_SIGNALS]


def test_a_reading_the_ceiling_held_below_the_bar_was_graded_as_acted_on(
        chain):  # noqa: F811
    """`readings_out`'s `cleared` becomes `signal_reading.acted_on`
    (app.py, `record_reading(..., acted_on=bool(cleared))`).

    It compared the raw reading to the bar, so at L3_REDUCED a 0.884 reading
    against a 0.80 bar was recorded as acted on although the ceiling held
    every candidate it could produce at 0.75 -- graded as a decision the
    system took when the ladder had forbidden it. The same reading at L4_FULL
    still records as acted on: the guard is the ceiling, not the signal, and
    the recorded confidence stays the signal's own 0.884 claim.
    """
    l3 = _graded(chain, Level.L3_REDUCED, 0.80)
    assert len(l3) == 6
    assert all(r[2] == pytest.approx(0.884) for r in l3), l3
    assert not any(r[3] for r in l3), l3

    l4 = _graded(chain, Level.L4_FULL, 0.80)
    assert len(l4) == 6
    assert all(r[3] for r in l4), l4
