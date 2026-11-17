"""``store.retire``: the one writer of a ``retired`` log line (LEARNING-LOOP T3.2, S5).

The nightly retires a rule when S5 says so. The log is append-only, so a retire is one more line;
it frees the rule's slot, never revives the rule and is never written twice.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tests._rule_loop_support import good_rule, with_path
from tests.test_rule_store import env, numbered, register  # noqa: F401  (the fixture)

LATER = dt.datetime(2026, 11, 18, 22, 0, tzinfo=dt.UTC)


def test_a_retire_did_not_free_the_slot_the_rule_held(env):  # noqa: F811
    for i in range(7):
        register(env, numbered(env, i, status_wanted="candidate"))
    assert store.standing(env.root).candidates == 7
    assert store.retire(env.root, "rule_3", version=1, reason="S5 futility", now=LATER) is True
    assert store.standing(env.root).candidates == 6
    assert isinstance(register(env, numbered(env, 7, status_wanted="candidate")),
                      store.Registration)


def test_a_rule_was_retired_twice(env):  # noqa: F811
    register(env, numbered(env, 0, status_wanted="candidate"))
    assert store.retire(env.root, "rule_0", version=1, reason="first", now=LATER) is True
    assert store.retire(env.root, "rule_0", version=1, reason="second", now=LATER) is False
    retired = [e for e in store.read_log(env.root) if e["event"] == "retired"]
    assert len(retired) == 1 and retired[0]["reason"] == "first"


def test_a_rule_that_was_never_registered_was_retired(env):  # noqa: F811
    with pytest.raises(ValueError, match="never registered"):
        store.retire(env.root, "ghost", version=1, reason="x", now=LATER)
    assert store.read_log(env.root) == []


def test_a_retire_was_stamped_with_a_naive_clock(env):  # noqa: F811
    register(env, numbered(env, 0, status_wanted="candidate"))
    with pytest.raises(ValueError, match="timezone"):
        store.retire(env.root, "rule_0", version=1, reason="x",
                     now=dt.datetime(2026, 11, 18, 22, 0))


def test_a_retired_rule_came_back_under_its_own_id(env):  # noqa: F811
    register(env, numbered(env, 0, status_wanted="candidate"))
    store.retire(env.root, "rule_0", version=1, reason="S5", now=LATER)
    again = sc.validate_rule(
        with_path(good_rule(paper_setting=None, rule_id="rule_0", version=2, parent="a" * 64,
                            status_wanted="candidate"), "risk.max_open_lots", 2),
        frozen=env.frozen)
    out = register(env, again)
    assert isinstance(out, sc.Refusal) and "retired" in out.reason
