"""A rule version that may only run its lots out (LEARNING-LOOP T3.1: "a retire never closes a lot
early"; "lots of an old rule version run out under that version").

The nightly names the retired rules, and the older versions of a rule, whose lots are still open
as ``run_out``: they manage those lots to their own exit and decide no new entry.
"""
from __future__ import annotations

import pytest

from tbot.shadow_learning.rules.research import replay
from tests._rule_replay_support import rising_open
from tests.test_rule_replay_session import D1, D2, EVERY, World, _plan, _ramp


def _world(tmp_path, d2_scale=lambda m: 1.0):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1] + 0.001 * i for i in range(390)])
    world.book(D1, EVERY)
    world.book(D2, EVERY, scale=d2_scale)
    world.write()
    return world


def test_a_rule_that_may_only_run_out_took_a_new_entry(tmp_path):
    world = World(tmp_path)
    world.path(D1, rising_open() + [rising_open()[-1]] * 330)
    world.book(D1, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    key = replay.rule_key(plan)
    normal = replay.replay_session(world.freeze(D1), [plan], replay.CarryState())
    assert len(normal.rules[key].lots_opened) == 1                 # the reference: it does enter
    only = replay.replay_session(world.freeze(D1), [plan], replay.CarryState(),
                                 run_out=frozenset({key}))
    rs = only.rules[key]
    assert rs.lots_opened == [] and rs.lots_open_at_end == []
    assert rs.stage_counts.get("run_out_only", 0) > 0
    assert "run_out_only" in rs.reason_for_no_trade


def test_a_retire_closed_a_lot_early_or_left_it_unmanaged(tmp_path):
    world = _world(tmp_path, _ramp(30, 40, 1.20))
    plan = _plan("long_term@one_a_day")
    key = replay.rule_key(plan)
    state = replay.CarryState()
    one = replay.replay_session(world.freeze(D1), [plan], state)
    assert len(one.rules[key].lots_open_at_end) == 1
    two = replay.replay_session(world.freeze(D2), [plan], state, run_out=frozenset({key}))
    rs = two.rules[key]
    assert [lot["exit_reason"] for lot in rs.lots_closed] == ["long_term_target"]
    assert rs.lots_opened == []
    assert state.rule(key).open_lots == []


def test_a_lot_of_a_retired_rule_was_carried_past_its_exit(tmp_path):
    # no target on day two: the lot stays open, managed, and is not sold because the rule retired
    world = _world(tmp_path)
    plan = _plan("long_term@one_a_day")
    key = replay.rule_key(plan)
    state = replay.CarryState()
    replay.replay_session(world.freeze(D1), [plan], state)
    two = replay.replay_session(world.freeze(D2), [plan], state, run_out=frozenset({key}))
    assert two.rules[key].lots_closed == [] and len(two.rules[key].lots_open_at_end) == 1
    assert len(state.rule(key).open_lots) == 1


def test_a_run_out_named_a_rule_that_was_not_in_the_replay(tmp_path):
    world = _world(tmp_path)
    plan = _plan("long_term@one_a_day")
    with pytest.raises(ValueError, match="run_out names rule keys"):
        replay.replay_session(world.freeze(D1), [plan], replay.CarryState(),
                              run_out=frozenset({"ghost.v1.000000000000"}))
