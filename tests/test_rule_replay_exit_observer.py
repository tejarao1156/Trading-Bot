"""The observer hook of the session replay (LEARNING-LOOP T3.1, the exit value record).

The recorder is told what the replay sees and changes nothing it decides. Each test is named after
the mistake it guards: an observer that altered a result, saw a random arm's lot, or was told too
late would make the exit value record a different book from the one that was judged.
"""
from __future__ import annotations

import json

from tbot.shadow_learning.rules.research import replay
from tests._rule_replay_support import rising_open
from tests.test_rule_replay_session import D1, D2, EVERY, World, _plan, _ramp


class Spy:
    def __init__(self) -> None:
        self.points: list[tuple] = []
        self.observations: list = []

    def lot_point(self, *, rule_key, lot, row, features, now, sold):
        self.points.append((rule_key, lot.lot_no, lot.arm, now, row.bid, sold,
                            sorted(features)))

    def after_observation(self, now, quotes):
        self.observations.append((now, len(quotes)))


def _run(tmp_path, observer):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1] + 0.001 * i for i in range(390)])
    world.book(D1, EVERY)
    world.book(D2, EVERY, scale=_ramp(30, 40, 1.20))
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    one = replay.replay_session(world.freeze(D1), [plan], state, observer=observer)
    two = replay.replay_session(world.freeze(D2), [plan], state, observer=observer)
    return plan, one, two


def test_an_observer_changed_what_the_replay_decided(tmp_path):
    plan, one, two = _run(tmp_path / "a", None)
    _plan2, one_s, two_s = _run(tmp_path / "b", Spy())
    key = replay.rule_key(plan)
    for plain, spied in ((one, one_s), (two, two_s)):
        a, b = plain.rules[key].to_json(), spied.rules[key].to_json()
        assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_the_observer_saw_a_random_arms_lot(tmp_path):
    spy = Spy()
    _run(tmp_path, spy)
    assert spy.points and all(arm is None for _k, _n, arm, *_rest in spy.points)
    assert {key for key, *_r in spy.points} == {replay.rule_key(_plan("long_term@one_a_day"))}


def test_the_observer_was_told_of_a_sale_after_the_fact_or_not_at_all(tmp_path):
    spy = Spy()
    _unused, _one, two = _run(tmp_path, spy)
    sold = [p for p in spy.points if p[5]]
    assert len(sold) == 1                                         # one lot, sold once
    lot = two.rules[next(iter(two.rules))].lots_closed[0]
    assert sold[0][3].isoformat() == lot["closed_at"]            # at the instant the lot closed
    assert abs(sold[0][4] - lot["exit_bid"]) < 1e-9


def test_the_observer_missed_an_observation_of_the_session(tmp_path):
    spy = Spy()
    _run(tmp_path, spy)
    assert len(spy.observations) == 2 * len(EVERY)               # every observation of both days
    times = [t for t, _n in spy.observations]
    assert times == sorted(times)


def test_the_observer_was_given_a_feature_the_exit_could_not_read(tmp_path):
    spy = Spy()
    _run(tmp_path, spy)
    names = set(spy.points[0][6])
    assert {"rsi5", "macd_hist5", "macd_hist_slope5", "adx5"} <= names
