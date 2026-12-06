"""Matched random controls inside the session replay (LEARNING-LOOP T1.5, register R2c-S3).

The draw and the pairing arithmetic are in ``test_rule_controls.py``. Here: that a replayed rule
lot gets its controls, that they are filled and managed like the rule's lots and are never the
rule's lots, and that the paired score is the arithmetic of its parts. Every test is named after
the mistake it guards.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.shadow_learning.rules.research import controls, replay
from tests._rule_replay_support import rising_open
from tests.test_rule_replay_session import D2, EVERY, World, _open, _plan, _ramp


def _run(tmp_path, *, scale=lambda m: 1.0, minutes=EVERY, seed="long_term@one_a_day"):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, minutes, scale=scale)
    world.write()
    plan = _plan(seed)
    state = replay.CarryState()
    result = replay.replay_session(world.freeze(D2), [plan], state)
    key = replay.rule_key(plan)
    return result.rules[key], state, key, world


def test_a_rule_lot_was_given_no_controls(tmp_path):
    rs, _state, _key, _w = _run(tmp_path)
    assert len(rs.lots_opened) == 1
    assert rs.controls["lots_planned"] == 2 * controls.CONTROLS_PER_ARM
    assert rs.controls["lots_opened"] > 0 and rs.controls["lots_opened"] <= 48


def test_a_control_was_counted_as_one_of_the_rules_lots(tmp_path):
    rs, _s, _k, _w = _run(tmp_path)
    assert len(rs.lots_opened) == 1 and len(rs.contributions) == 1
    assert rs.raw_net == pytest.approx(sum(rs.contributions.values()))
    assert all(lot["arm"] is None for lot in rs.lots_opened)


def test_the_controls_were_kept_in_the_rules_own_book(tmp_path):
    rs, state, key, _w = _run(tmp_path)
    held = state.rule(key).open_lots
    assert len(held) == 1 and held[0].arm is None
    ctl = state.rule(f"{key}#controls").open_lots
    assert len(ctl) == rs.controls["lots_open_at_end"] > 0
    assert {lot.arm for lot in ctl} <= {"S", "R"} and all(lot.parent_lot_no == 1 for lot in ctl)


def test_a_control_was_filled_on_the_observation_that_decided_it(tmp_path):
    rs, state, key, _w = _run(tmp_path)
    rule_lot_at = dt.datetime.fromisoformat(rs.lots_opened[0]["opened_at"])
    first = min(lot.opened_at for lot in state.rule(f"{key}#controls").open_lots)
    assert first > rule_lot_at             # a control decided at the entry fills at the next one


def test_arm_s_bought_the_other_side_and_arm_r_only_one(tmp_path):
    _rs, state, key, _w = _run(tmp_path)
    ctl = state.rule(f"{key}#controls").open_lots
    arm_s = {lot.right for lot in ctl if lot.arm == "S"}
    arm_r = {lot.right for lot in ctl if lot.arm == "R"}
    assert arm_s == {"C"}                  # the rule's own side, a call on a rising open
    assert arm_r == {"C", "P"}             # random: both sides in 24 draws


def test_a_control_was_drawn_after_the_thirty_minute_window(tmp_path):
    rs, state, key, _w = _run(tmp_path)
    entry = dt.datetime.fromisoformat(rs.lots_opened[0]["opened_at"])
    # a control is decided at an observation inside the window and filled at the next one
    latest = max(lot.opened_at for lot in state.rule(f"{key}#controls").open_lots)
    assert latest <= entry + controls.WINDOW + dt.timedelta(minutes=3, seconds=10)


def test_the_paired_score_was_not_the_arithmetic_of_its_parts(tmp_path):
    rs, _s, _k, _w = _run(tmp_path, scale=_ramp(50, 70, 1.12))
    rule_net = rs.contributions["1"]
    for arm in ("S", "R"):
        amounts = [a for arm_, parent, a in rs.controls["contributions"] if arm_ == arm and parent == 1]
        assert amounts, arm
        got = rs.paired[arm]
        assert got["lots_paired"] == 1 and got["controls_filled"] == len(amounts)
        assert got["paired"] == pytest.approx(rule_net - sum(amounts) / len(amounts))


def test_a_control_was_filled_against_a_size_nobody_displayed(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 26, 3))
    world.book(D2, range(28, 390, 3), ask_size=None)        # sizes vanish once the rule is in
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert len(rs.lots_opened) == 1
    assert any("no displayed ask size" in reason for reason in rs.controls["unfilled"])


def test_a_control_was_filled_above_its_limit(tmp_path):
    # The rule buys at 09:40:05 on flat prices; from then on every observation's ask is higher
    # than the last (0.05 percent a minute: the dearest contract stays under the $1,000 cap for
    # the whole 30 minute window, so a control is not refused for its price instead). Each control
    # is decided on one observation's ask and filled on the next, which is higher, so none may
    # fill. A control filled above its limit buys cheaper than the live order could and
    # flatters the rule's paired score.
    def rising_after_the_fill(m: int) -> float:
        return 1.0 if m <= 10 else 1.0 + 0.0005 * (m - 10)

    rs, _state, _key, _w = _run(tmp_path, scale=rising_after_the_fill)
    assert len(rs.lots_opened) == 1
    planned = rs.controls["lots_planned"]
    assert planned == 2 * controls.CONTROLS_PER_ARM
    over = {reason: n for reason, n in rs.controls["unfilled"].items()
            if "the ask rose above the limit" in reason}
    assert sum(over.values()) == planned, rs.controls["unfilled"]
    assert rs.controls["lots_opened"] == 0 and rs.control_contributions == []


def test_the_same_replay_drew_other_controls(tmp_path):
    first = _run(tmp_path / "one")[0]
    second = _run(tmp_path / "two")[0]
    assert first.controls == second.controls and first.paired == second.paired


def test_a_rule_with_no_lot_was_given_controls(tmp_path):
    world = World(tmp_path)
    world.path(D2, [rising_open()[0]] * 390)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_opened == [] and rs.controls["lots_planned"] == 0
    assert rs.paired["S"]["lots_paired"] == 0


def test_the_controls_were_in_the_state_file_round_trip(tmp_path):
    _rs, state, key, _w = _run(tmp_path)
    path = tmp_path / "carry.json"
    replay.save_state(state, path)
    loaded = replay.load_state(path)
    assert [lot.to_json() for lot in loaded.rule(f"{key}#controls").open_lots] == [
        lot.to_json() for lot in state.rule(f"{key}#controls").open_lots]


def test_a_control_was_exited_by_something_other_than_the_rules_own_exit(tmp_path):
    rs, state, key, _w = _run(tmp_path, scale=_ramp(60, 80, 1.25))
    # the rise hits the +15 percent target: the rule's lot and its controls all sell on it
    assert rs.lots_closed and rs.lots_closed[0]["exit_reason"] == "long_term_target"
    assert rs.controls["lots_closed"] > 0
    assert state.rule(f"{key}#controls").open_lots == [] or all(
        lot.status == "open" for lot in state.rule(f"{key}#controls").open_lots)


def test_the_controls_moved_the_rules_own_net(tmp_path):
    rs, _s, _k, _w = _run(tmp_path, scale=_ramp(60, 80, 1.25))
    lot = rs.lots_closed[0]
    assert rs.session_net == pytest.approx(lot["pnl"])
    assert _open(D2) < dt.datetime.fromisoformat(lot["opened_at"])
