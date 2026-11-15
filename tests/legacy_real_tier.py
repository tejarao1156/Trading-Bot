"""The three strategies' modes as they stood before TIER-PROMOTION's demotion (5 Nov 2026).

On 5 Nov 2026 the operator, in his own words: "right now one thing is working good
[long_term], so you'll be having that in the ... paper money, apart from it, everything will be
in a strategy [shadow]." ``opening_drive``, ``macd_rsi`` and ``signal_desk`` moved from placing
real paper orders to shadow-only (``opening_drive_mode``/``macd_rsi_mode``/``signal_desk_mode``,
default ``"shadow"``; CLAUDE.md, ``docs/audit/research/dashboard-and-shadow-learning-redesign-
2026-11-05.md`` section 6). ``tbot.engine.Engine._tier_blocks_submission`` now refuses to hand a
shadow-tier strategy's candidate to the broker, even though it is still priced, risk-evaluated
and recorded exactly as before.

Every test whose subject is one of these three strategies' OWN mechanics -- a fire cap, a
re-entry cool-off, R16's one-trade-a-day counter, a model word stopping an entry -- and that
asserts a REAL order reached the broker, had either to be re-derived for a shadow-tier world or
to say, in the open, that it is judging something else: whether its OWN mechanism still gates a
REAL order correctly, a question that needs the strategy in the "act" tier to even ask.

This is the second, and ONLY for a test whose subject is not the tier/promotion feature itself.
Grep for ``LEGACY_REAL_TIER`` to list every such test. Do not reach for this in a new test: a new
test either states the tier it means, or tests the demotion itself (see
``tests/test_tier_promotion_mode_gate.py``). ``long_term`` and ``strategy_space`` are not here --
neither's default tier changed tonight.
"""
from __future__ import annotations

LEGACY_REAL_TIER: dict = {
    "opening_drive_mode": "act",
    "macd_rsi_mode": "act",
    "signal_desk_mode": "act",
}
"""Config keys that put the three demoted strategies back in the real-order ("paper") tier."""
