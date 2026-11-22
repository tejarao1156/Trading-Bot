"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): the pure walk and the constants.

The mistakes they guard: a time stop read as "nothing passed", a walk with no cap, a blocker count that
missed a rule, and constants (module-level, not settings) changed without a test.
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from tbot.paper_trading.risk import long_term_gate_first as gf
from tbot.paper_trading.risk.long_term_gate_first import (
    WALK_END_VALUES,
    GateFirstLook,
    walk_alternatives,
)


def _decide(table):
    def decide(alt):
        allowed, codes = table[alt]
        return SimpleNamespace(allowed=allowed, reason_codes=codes)
    return decide


def _always():
    return True


def test_the_gate_first_constants_were_changed_without_a_test():
    assert gf.GATE_FIRST_MAX_EXAMINED == 40
    assert gf.GATE_FIRST_DEADLINE_MARGIN_S == 1.0
    assert WALK_END_VALUES == ("skipped", "found", "exhausted", "cap", "deadline")


def test_the_walk_stopped_at_the_first_allowed_alternative_and_counted_every_refusal():
    table = {"a": (False, ["R6"]), "b": (False, ["R6", "R9"]), "c": (True, []), "d": (False, ["R14"])}
    out = walk_alternatives(["a", "b", "c", "d"], _decide(table), may_continue=_always)
    assert (out.first, out.n_examined, out.walk_end) == (2, 3, "found")
    assert out.blockers == {"R6": 2, "R9": 1}, "a contract refused by two rules counts for both"


def test_a_walk_that_ran_out_of_contracts_said_found_or_nothing():
    table = {"a": (False, ["R15"]), "b": (False, ["R15", "R14"])}
    out = walk_alternatives(["a", "b"], _decide(table), may_continue=_always)
    assert (out.first, out.n_examined, out.walk_end) == (None, 2, "exhausted")
    assert out.blockers == {"R15": 2, "R14": 1}
    empty = walk_alternatives([], _decide({}), may_continue=_always)
    assert (empty.first, empty.n_examined, empty.walk_end) == (None, 0, "exhausted")


def test_the_walk_had_no_cap():
    alts = [f"x{i}" for i in range(100)]
    table = {a: (False, ["R6"]) for a in alts}
    out = walk_alternatives(alts, _decide(table), may_continue=_always, cap=40)
    assert (out.first, out.n_examined, out.walk_end) == (None, 40, "cap")
    exactly = walk_alternatives(alts[:40], _decide(table), may_continue=_always, cap=40)
    assert exactly.walk_end == "exhausted", "exactly the cap, and nothing after it, is the end of the list"
    one_more = walk_alternatives(alts[:41], _decide(table), may_continue=_always, cap=40)
    assert (one_more.n_examined, one_more.walk_end) == (40, "cap")


def test_a_time_stop_was_recorded_as_nothing_passed():
    """The clock stops the walk: `deadline`, with what was examined so far, never `exhausted`."""
    table = {f"x{i}": (False, ["R6"]) for i in range(10)}
    calls = []

    def may():
        calls.append(1)
        return len(calls) <= 3

    out = walk_alternatives(list(table), _decide(table), may_continue=may)
    assert (out.first, out.n_examined, out.walk_end) == (None, 3, "deadline")
    none_at_all = walk_alternatives(list(table), _decide(table), may_continue=lambda: False)
    assert (none_at_all.n_examined, none_at_all.walk_end) == (0, "deadline")


def test_a_fault_in_a_rule_was_swallowed_by_the_walk():
    """The walk owns no `try`: the one place that catches is the engine's. A raise propagates."""
    def boom(_alt):
        raise RuntimeError("rule fault")

    with pytest.raises(RuntimeError):
        walk_alternatives(["a"], boom, may_continue=_always)


def test_the_look_is_a_frozen_value_with_unknowns_as_none():
    look = GateFirstLook(
        cycle_at=None, market_date=None, direction="down", live_occ="TSLA261218P00300000",
        live_allowed=False, live_refusing="R6", n_ranked=12, n_examined=3, first_allowed_occ=None,
        first_allowed_rank=None, first_allowed_ask=None, first_allowed_quote_age_s=None, walk_end="exhausted")
    assert look.first_allowed_book_tier is None and look.first_allowed_carried is None
    assert look.examined_blockers == {}
    with pytest.raises(dataclasses.FrozenInstanceError):
        look.live_occ = "x"  # type: ignore[misc]
