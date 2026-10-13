"""The position cap as it stood before the operator's 2026-10-13 instruction.

R2's per-position share of the sizing base was 0.25 until 13 Oct 2026, when the operator said
"you can increase the buying cap" and ``max_position_fraction`` became 0.40 on paper money
(CLAUDE.md section 4 records it; a prod profile keeps 0.25). Every test whose figures are a
dollar cap measured at a quarter of a float -- the $191.11 cap on a $764.44 float, a capital
ledger golden, a replay of twelve REAL entries that were decided at 25% -- had either to be
re-derived at 40% or to say, in the open, that it is judging something else at the old share.

This is the second, and ONLY for a test whose subject is not the position cap and whose fixture
is data it cannot change (a golden produced before the change, a recorded entry, a measurement
written down in its docstring). Grep for ``LEGACY_CAPS`` to list every such test. Do not reach for
this in a new test: a new test states the share it means, or reads the shipped default.
``tests/test_the_operator_caps.py`` covers what ships.
"""
from __future__ import annotations

LEGACY_CAPS: dict = {"max_position_fraction": 0.25}
"""Config keys that put R2's per-position share back to a quarter of the sizing base."""
