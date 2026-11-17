"""A machine-made version taints its rule id (register R3b-B2; review B5).

A rule that a model, the council or a learner wrote may be graded, but it may never be the
ancestor of a paper setting: nothing a machine proposed reaches paper without a person writing
the rule afresh under a new id. So when ANY earlier registered version of a rule id has origin
model, council or learner, the store refuses a later version that carries a ``paper_setting``
and refuses one that moves the rule from observed to candidate. The log records the flag.
"""
from __future__ import annotations

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tests._rule_loop_support import NOW, frozen_for_tests, good_rule, with_path, write_trials

FIRES = "long_term_max_fires_per_day"


@pytest.fixture
def env(tmp_path):
    class Env:
        root = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        frozen = frozen_for_tests(tmp_path)
    return Env


def machine_v1(env, origin="council", **kw):
    raw = good_rule(rule_id="lt_x", origin=origin, status_wanted="observed", instrument=None,
                    risk=None, stated_reason="an idea the council had", **kw)
    rule = sc.validate_rule(raw, frozen=env.frozen)
    assert isinstance(rule, sc.Rule), rule
    return rule


def learner_v1(env):
    raw = good_rule(rule_id="lt_x", origin="learner", status_wanted="observed",
                    stated_reason="moved a third toward the evidence")
    rule = sc.validate_rule(with_path(raw, "risk.cooloff_minutes", 7), frozen=env.frozen)
    assert isinstance(rule, sc.Rule), rule
    return rule


def later(env, parent, version, *, origin="claude", status="observed", setting=False,
          cooloff=5, **kw):
    """A person's version of lt_x. ``setting`` makes it a rule equal to the one-a-day strategy."""
    raw = good_rule(rule_id="lt_x", version=version, parent=parent.rule_hash, origin=origin,
                    status_wanted=status, **kw)
    raw = with_path(raw, "risk.cooloff_minutes", cooloff)
    if setting:
        raw = with_path(raw, "risk.entries_per_day", 10)
        raw = with_path(raw, "risk.cooloff_minutes", 0)
        raw = with_path(raw, "risk.entries_per_day", 1)
        raw["paper_setting"] = {"key": FIRES, "value": 1}
    rule = sc.validate_rule(raw, frozen=env.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def register(env, rule):
    return store.register(env.root, rule, trials_json=env.trials, now=NOW)


def log_events(env):
    return [e for e in store.read_log(env.root) if e["event"] == "registered"]


def test_a_claude_version_of_a_council_rule_carried_a_paper_setting(env):
    """v1 by the council (no setting), v2 by Claude with one: the setting's lineage is a machine's."""
    v1 = machine_v1(env)
    assert isinstance(register(env, v1), store.Registration)
    v2 = later(env, v1, 2, status="candidate", setting=True, cooloff=0)
    out = register(env, v2)
    assert isinstance(out, sc.Refusal)
    assert "council" in out.reason and "paper_setting" in out.reason and "lt_x" in out.reason


def test_a_version_after_a_learner_carried_a_paper_setting(env):
    v1 = learner_v1(env)
    register(env, v1)
    v2 = later(env, v1, 2, setting=True, cooloff=0)
    assert "learner" in register(env, v2).reason


def test_a_machine_rule_was_promoted_from_observed_to_candidate(env):
    v1 = machine_v1(env)
    register(env, v1)
    v2 = later(env, v1, 2, status="candidate")
    out = register(env, v2)
    assert isinstance(out, sc.Refusal)
    assert "observed to candidate" in out.reason and "council" in out.reason


def test_an_operator_version_three_in_a_machine_lineage_was_promoted(env):
    """The review's case: council v1, Claude v2 (observed, fine), then an operator v3 asks for
    a candidate slot or a setting. Origin of the LATEST version does not clear the lineage."""
    v1 = machine_v1(env)
    register(env, v1)
    v2 = later(env, v1, 2)
    assert isinstance(register(env, v2), store.Registration)
    v3 = later(env, v2, 3, origin="operator", status="candidate", operator_words="his words",
               cooloff=6)
    out = register(env, v3)
    assert isinstance(out, sc.Refusal) and "observed to candidate" in out.reason
    v3_setting = later(env, v2, 3, origin="operator", status="observed",
                       operator_words="his words", setting=True, cooloff=0)
    out = register(env, v3_setting)
    assert isinstance(out, sc.Refusal) and "paper_setting" in out.reason


def test_a_machine_ancestor_that_was_not_the_latest_version_was_forgotten(env):
    """claude v1, learner v2, claude v3: ANY earlier version counts, not only the parent."""
    v1 = sc.validate_rule(good_rule(rule_id="lt_x", status_wanted="observed"), frozen=env.frozen)
    register(env, v1)
    raw = good_rule(rule_id="lt_x", version=2, parent=v1.rule_hash, origin="learner",
                    status_wanted="observed", stated_reason="moved toward the evidence")
    v2 = sc.validate_rule(with_path(raw, "risk.cooloff_minutes", 3), frozen=env.frozen)
    assert isinstance(register(env, v2), store.Registration)
    v3 = later(env, v2, 3, status="observed", cooloff=4)
    assert isinstance(register(env, v3), store.Registration)
    v4 = later(env, v3, 4, status="candidate", cooloff=5)
    assert "learner" in register(env, v4).reason


def test_the_log_records_whether_a_version_had_a_machine_ancestor(env):
    v1 = machine_v1(env)
    register(env, v1)
    v2 = later(env, v1, 2)
    register(env, v2)
    flags = {e["version"]: e["machine_ancestor"] for e in log_events(env)}
    assert flags == {1: False, 2: True}


def test_a_person_only_lineage_was_refused_a_promotion(env):
    v1 = sc.validate_rule(good_rule(rule_id="lt_x", status_wanted="observed"),
                          frozen=env.frozen)
    register(env, v1)
    v2 = later(env, v1, 2, status="candidate")
    assert isinstance(register(env, v2), store.Registration)
    assert [e["machine_ancestor"] for e in log_events(env)] == [False, False]


def test_another_rule_id_was_tainted_by_a_machine_rule(env):
    register(env, machine_v1(env))
    other = sc.validate_rule(good_rule(rule_id="lt_y", status_wanted="candidate"),
                             frozen=env.frozen)
    assert isinstance(register(env, other), store.Registration)
    assert log_events(env)[-1]["machine_ancestor"] is False


def test_a_refused_machine_lineage_version_was_kept_in_the_log_with_its_reason(env):
    v1 = machine_v1(env)
    register(env, v1)
    v2 = later(env, v1, 2, status="candidate")
    out = register(env, v2)
    event = store.read_log(env.root)[-1]
    assert event["event"] == "refused" and event["reason"] == out.reason
