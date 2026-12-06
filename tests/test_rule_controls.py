"""Matched random controls: the draw and the pairing arithmetic (LEARNING-LOOP T1.5, R2c-S3).

The controls run inside the session replay (``test_rule_replay_controls.py``); this file holds
the pure parts. Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.shadow_learning.rules.research import controls

D = dt.date(2026, 11, 16)
OPEN = dt.datetime(2026, 11, 16, 14, 30, tzinfo=dt.UTC)
CLOSE = dt.datetime(2026, 11, 16, 21, 0, tzinfo=dt.UTC)


def _times(n=60, step=1):
    return [OPEN + dt.timedelta(minutes=m) for m in range(0, n, step)]


def test_the_seed_depended_on_the_process_the_draw_ran_in():
    seed = controls.seed_for("long_term@base.v1.abc", D, 3)
    assert isinstance(seed, int) and seed > 0
    assert controls.seed_for("long_term@base.v1.abc", D, 3) == seed


@pytest.mark.parametrize("other", [("long_term@base.v1.abd", D, 3),
                                   ("long_term@base.v1.abc", dt.date(2026, 11, 17), 3),
                                   ("long_term@base.v1.abc", D, 4)])
def test_the_seed_ignored_one_of_its_three_inputs(other):
    assert controls.seed_for(*other) != controls.seed_for("long_term@base.v1.abc", D, 3)


def test_the_seed_was_not_sha256_of_the_three_inputs():
    import hashlib
    digest = hashlib.sha256(b"rk|2026-11-16|7").digest()
    assert controls.seed_for("rk", D, 7) == int.from_bytes(digest[:8], "big")


def test_the_draw_gave_a_different_number_of_controls_per_arm():
    entries = controls.draw("rk", D, 1, _times(31))
    assert len(entries) == 48
    assert sum(1 for e in entries if e.arm == controls.ARM_S) == controls.CONTROLS_PER_ARM == 24
    assert sum(1 for e in entries if e.arm == controls.ARM_R) == 24


def test_the_same_inputs_drew_other_controls():
    one = controls.draw("rk", D, 1, _times(31))
    assert controls.draw("rk", D, 1, _times(31)) == one
    assert controls.draw("rk", D, 2, _times(31)) != one


def test_arm_s_was_given_a_side_of_its_own():
    entries = controls.draw("rk", D, 1, _times(31))
    assert all(e.bet is None for e in entries if e.arm == controls.ARM_S)
    sides = {e.bet for e in entries if e.arm == controls.ARM_R}
    assert sides == {"up", "down"}                 # random, and both appear in 24 draws


def test_a_control_was_drawn_where_the_book_has_no_observation():
    times = _times(31, step=5)
    assert {e.at for e in controls.draw("rk", D, 1, times)} <= set(times)


def test_a_control_was_drawn_outside_the_thirty_minute_window():
    entry = OPEN + dt.timedelta(minutes=10)
    window = controls.candidate_times(_times(120), entry, CLOSE)
    assert min(window) == entry and max(window) == entry + dt.timedelta(minutes=30)
    late = CLOSE - dt.timedelta(minutes=10)
    near_close = controls.candidate_times(
        [late + dt.timedelta(minutes=m) for m in range(0, 20)], late, CLOSE)
    assert max(near_close) == CLOSE                 # never past the bell


def test_no_observation_in_the_window_drew_a_control_at_an_invented_instant():
    assert controls.draw("rk", D, 1, []) == []
    assert controls.candidate_times([OPEN], OPEN + dt.timedelta(hours=1), CLOSE) == []


def test_the_draw_was_sorted_by_the_order_things_run_in():
    entries = [e for e in controls.draw("rk", D, 1, _times(31)) if e.arm == controls.ARM_S]
    assert [e.at for e in entries] == sorted(e.at for e in entries)
    assert [e.index for e in entries] == list(range(24))


# ---------------------------------------------------------------------------- pairing
def test_a_lot_with_no_filled_control_was_paired_as_zero():
    rule = {1: 100.0, 2: 50.0}
    nets = [("S", 1, 40.0), ("S", 1, 60.0)]
    got = controls.pair_session(rule, nets)
    assert got["S"] == {"lots_paired": 1, "lots_unpaired": 1, "controls_filled": 2,
                        "rule_net": 100.0, "control_net": 50.0, "paired": 50.0}
    assert got["R"]["lots_paired"] == 0 and got["R"]["lots_unpaired"] == 2
    assert got["R"]["paired"] == 0.0


def test_the_controls_of_one_lot_were_pooled_with_the_controls_of_another():
    rule = {1: 10.0, 2: 10.0}
    nets = [("S", 1, 0.0), ("S", 1, 0.0), ("S", 1, 0.0), ("S", 2, 30.0)]
    got = controls.pair_session(rule, nets)["S"]
    # the mean per lot (0 and 30), not the mean of the four controls (7.5)
    assert got["control_net"] == pytest.approx(30.0)
    assert got["paired"] == pytest.approx(20.0 - 30.0)


def test_the_two_arms_were_paired_with_each_others_controls():
    rule = {1: 10.0}
    nets = [("S", 1, 4.0), ("R", 1, -6.0)]
    got = controls.pair_session(rule, nets)
    assert got["S"]["paired"] == pytest.approx(6.0)
    assert got["R"]["paired"] == pytest.approx(16.0)


def test_a_control_of_a_lot_the_rule_did_not_have_was_paired():
    got = controls.pair_session({1: 10.0}, [("S", 9, 99.0)])
    assert got["S"]["lots_paired"] == 0 and got["S"]["lots_unpaired"] == 1
