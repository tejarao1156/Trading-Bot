"""The cost gate as it stood before the operator's 2026-10-05 override.

Until then R6 required a target of ten times a contract's round-trip friction. On 2026-10-05,
on paper money, the operator lowered the multiple to four and added a $12 quick-profit tier
(CLAUDE.md section 4 records it): the shipped gate now refuses a contract with more than $3.00
of friction, and every test whose fixture is a contract with a wider spread had to either
narrow the fixture or say, in the open, that it is judging something else at the old gate.

This is the second, and ONLY for a test whose subject is not the cost gate and whose fixture is
data it cannot change (a golden produced by the pre-override code, a recorded chain). Grep for
``LEGACY_COST_GATE`` to list every such test; each one also says what the shipped gate does
with the same input, or why that is not its business. Do not reach for this in a new test: a
new test uses a contract that clears the gate that ships.
"""
from __future__ import annotations

LEGACY_COST_GATE: dict = {"target_friction_multiple": 10.0, "quick_profit_enabled": False}
"""Config keys that put R6 back to ten times friction with no quick-profit tier."""
