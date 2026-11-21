"""The one reading of ``long_term_take_profit_fraction`` (G2 fix round 2, 21 Nov 2026): a LEAF module.

R6 judges a ``long_term`` entry against a target of ``take_profit_fraction * premium``, and the number comes
from ``profile_from_config(config).take_profit_fraction`` (``app._long_term_intents``): the setting when it is a
finite number from 0.05 to 0.30, else the SHIPPED 0.15, for zero, negatives, None, strings, booleans and NaN.
The boot line and the Switches reading of the effective R6 spread line (``tbot.risk.cost_gate.long_term_spread_line``,
L-C7) must say the line R6 applies, so they need the same value. M4 of the G2 review first read the raw setting;
the fix put an import of ``tbot.paper_trading.compute.long_term`` inside ``cost_gate``, and ``cost_gate`` is in
the import closure of ``tbot.engine``, so the guards that say shadow auto-promotion and the model-proposed nudges
can never reach ``long_term``'s order path went red. The clamp now lives here instead, and BOTH callers use it:
``profile_from_config`` (which prices the entry) and ``long_term_spread_line`` (which only says the line).

**This module imports nothing from ``tbot.paper_trading``** (and ``tests/test_the_effective_r6_line_was_not_on_the_boot_line.py``
fails the build if it, or ``cost_gate``, ever does). It reads ``DEFAULTS`` for the shipped value and keeps the range
as a literal that a test holds equal to the settings-row bound (``config_table.BOUNDS``), the environment's
(``config.LONG_TERM_RANGES``) and the profile reader's own lock (``long_term._RANGES``).
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from tbot.config import DEFAULTS

__all__ = ["TAKE_PROFIT_KEY", "TAKE_PROFIT_RANGE", "take_profit_fraction"]

TAKE_PROFIT_KEY = "long_term_take_profit_fraction"
TAKE_PROFIT_RANGE: tuple[float, float] = (0.05, 0.30)


def take_profit_fraction(config: Mapping[str, Any],
                         on_rejected: Callable[[object, float], None] | None = None) -> float:
    """The take-profit fraction a ``long_term`` entry is priced with. Never raises.

    The configured value when it is a finite number (not a boolean) from :data:`TAKE_PROFIT_RANGE`, else the
    shipped default, never whatever the bad value would have meant. ``on_rejected(raw, default)`` is called when a
    value was not used (the profile reader passes its once-per-value error; the display passes nothing and says so
    in its own sentence)."""
    default = float(DEFAULTS[TAKE_PROFIT_KEY])
    low, high = TAKE_PROFIT_RANGE
    raw = config.get(TAKE_PROFIT_KEY, default)
    if (isinstance(raw, bool) or not isinstance(raw, (int, float))
            or not math.isfinite(raw) or not low <= raw <= high):
        if on_rejected is not None:
            on_rejected(raw, default)
        return default
    return float(raw)
