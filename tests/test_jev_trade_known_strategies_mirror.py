"""``jev_trade_inputs.KNOWN_STRATEGIES`` is a local mirror (the model layer may
not import ``tbot.learning`` -- ``tests/test_model_layer_import_boundary.py``)
of the four real proposers. This holds it equal to the real registry so a
drift there is caught rather than silently read, the same pattern
``tests/test_param_council_bounds_mirror.py`` already uses for
``TUNABLE_BOUNDS_MIRROR``.
"""
from __future__ import annotations

from tbot.learning.tier_promotion import STRATEGY_TAGS
from tbot.llm.jev_trade_inputs import KNOWN_STRATEGIES


def test_known_strategies_mirrors_the_real_strategy_tags_minus_signal_desk():
    real = set(STRATEGY_TAGS) - {"signal_desk"}
    assert real == KNOWN_STRATEGIES, (
        f"jev_trade_inputs.KNOWN_STRATEGIES ({sorted(KNOWN_STRATEGIES)}) has drifted from "
        f"tier_promotion.STRATEGY_TAGS ({sorted(real)})")
