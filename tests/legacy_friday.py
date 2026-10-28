"""The six settings as they stood before the operator's 2026-10-19 FRIDAY-MODE.

On 19 Oct 2026, on paper money, the operator asked for a per-contract limit of $1,500, one new
trade a day and expiries to 90 days, and chose a take-profit that scales with the price paid
("Take-profit scales with price"). CLAUDE.md section 4 and ``docs/friday-mode.md`` record it; a
prod profile keeps every one of the old values. Every test whose figures are a $250 cap and a $125
budget, a fifteen-trade day, a 45-day window or the flat $12 tier -- a golden produced before the
change, a recorded entry, a measurement quoted in a docstring, a scene that buys two contracts in
one session -- had either to be re-derived at the new values or to say, in the open, that it is
judging something else at the old ones.

This is the second, and ONLY for a test whose subject is not one of these and whose fixture
is data it cannot change. Grep for ``LEGACY_FRIDAY`` to list every such test. Do not reach for this
in a new test: a new test states the value it means, or reads the shipped default.
``tests/test_friday_mode_*.py`` cover what ships. The values are literals on purpose (a pin that
read ``tbot.config`` would move with the default it pins).

**``max_trades_per_day``, ``opening_drive_max_fires_per_day`` and ``macd_rsi_max_fires_per_day``
were here too (15, 15 and 10 -- a fifteen-trade day), until the operator's 27 Oct 2026 reversal of
FRIDAY-MODE's one-trade cap put the shipped DEFAULT back at exactly these three values**
(CLAUDE.md section 4). Merging them into a loaded config is now a no-op, so they were dropped
from this dict rather than kept as a redundant pin: a reader grepping ``LEGACY_FRIDAY`` should not
have to wonder whether a count here still means something a plain ``load_config`` would not give.
Nothing that merges this dict needed any other change: the six below are untouched by that revert.
"""
from __future__ import annotations

LEGACY_FRIDAY: dict = {
    "max_cost_per_contract": 250.0,
    "daily_trading_budget": 900.0,
    "max_dte": 45,
    "chain_warm_max_dte": 60,
    "option_book_max_dte": 60,
    "quick_profit_fraction": 0.0,
}
"""Config keys that put the six FRIDAY-MODE settings back to their values of 18 Oct 2026."""
