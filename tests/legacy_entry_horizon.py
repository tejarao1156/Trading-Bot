"""The entry decay horizon as it stood before the operator's 2026-10-13 instruction.

The opening drive's and the signal desk's decay ceiling is ``theta_budget x 6.5 / horizon`` of a
contract's premium a day. The horizon was a module constant of two hours until 13 Oct 2026, when
the operator said "Even short trades with profits are good" and ``entry_decay_horizon_hours``
became a key of its own at one hour on paper money (CLAUDE.md section 4 records it; a prod
profile keeps two). Every test whose figures are a 65% a day ceiling -- a contract "decaying at
97% against a 65% ceiling", a replay of real entries that were decided under it, a measurement
written down in its docstring -- had either to be re-derived at 130% or to say, in the open,
that it is judging something else at the old horizon.

This is the second, and ONLY for a test whose fixture is data it cannot change (a recorded entry,
a measurement quoted in a docstring) or whose subject is not the decay ceiling at all. Grep for
``LEGACY_ENTRY_HORIZON`` to list every such test. Do not reach for this in a new test: a new test
states the horizon it means, or reads the shipped default. ``tests/test_entry_decay_horizon.py``
covers what ships (one hour, 130%) and what prod keeps (two hours, 65%).
"""
from __future__ import annotations

LEGACY_ENTRY_HORIZON: dict = {"entry_decay_horizon_hours": 2.0}
"""Config keys that put the entry decay ceiling back at 65% of premium a day."""
