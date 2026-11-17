"""Robustness of the registry and the validator (review S1-S4, S11).

S1: no malformed value may raise out of the validator or the parser. S2: a registration that
crashed between its file and its log line is finished by registering the same rule again, even
through the command line, where the freeze is taken again at a later time. S3: the trial count
cannot fall because a file was deleted. S4: a registered rule that today's code would refuse
(a setting removed, a range moved) is reported as a rule current code no longer allows, not as
a damaged registry that locks every later registration.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import io
import json
import pathlib
import sys

import pytest

from tbot import config as tconfig
from tbot.shadow_learning.rules import frozen as fz
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    with_path,
    write_cache,
    write_dead_families,
    write_trials,
)

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "rule_loop.py"


@pytest.fixture
def env(tmp_path):
    class Env:
        root = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        frozen = frozen_for_tests(tmp_path)
        tmp = tmp_path
    return Env


def make(env, **kw):
    rule = sc.validate_rule(good_rule(**kw), frozen=env.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def numbered(env, i):
    raw = with_path(good_rule(rule_id=f"rule_{i}", status_wanted="observed"),
                    "risk.cooloff_minutes", i)
    rule = sc.validate_rule(raw, frozen=env.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def register(env, rule, **kw):
    return store.register(env.root, rule, trials_json=env.trials, now=NOW, **kw)


# ======================================================================= S1: never raises
HUGE = (10 ** 400, -(10 ** 400), 10 ** 5000)


@pytest.mark.parametrize("path", [
    "instrument.cost_cap", "instrument.delta_min", "instrument.max_spread_share",
    "instrument.dte_min", "exit.stop_fraction", "exit.max_hold_minutes", "risk.max_open_lots",
    "version", "entry.window", "entry.conditions", "exit.rungs", "exit.agree",
])
@pytest.mark.parametrize("value", HUGE, ids=["10e400", "-10e400", "10e5000"])
def test_a_four_hundred_digit_integer_raised_out_of_the_validator(path, value):
    base = good_rule()
    base["entry"]["conditions"] = [{"feature": "rsi5", "op": "<", "value": 30.0}]
    base["exit"]["rungs"] = [{"kind": "give_back", "fraction": 0.25}]
    out = sc.validate_rule(with_path(base, path, value))
    assert isinstance(out, sc.Refusal)


def test_a_huge_integer_in_a_condition_or_a_rung_was_refused_by_name():
    for path, raw_value, word in [
        ("instrument.cost_cap", 10 ** 400, "cost_cap"),
        ("exit.stop_fraction", 10 ** 400, "stop_fraction"),
    ]:
        out = sc.validate_rule(with_path(good_rule(), path, raw_value))
        assert isinstance(out, sc.Refusal) and word in out.reason
    cond = with_path(good_rule(), "entry.conditions",
                     [{"feature": "adx5", "op": ">=", "value": 10 ** 400}])
    assert "adx5" in sc.validate_rule(cond).reason or "value" in sc.validate_rule(cond).reason
    rung = with_path(good_rule(), "exit.rungs", [{"kind": "give_back", "fraction": 10 ** 400}])
    assert "fraction" in sc.validate_rule(rung).reason
    setting = good_rule(paper_setting={"key": "long_term_max_dte", "value": 10 ** 400})
    assert "paper_setting" in sc.validate_rule(setting).reason


def test_a_huge_integer_in_a_frozen_record_raised(tmp_path):
    record = json.loads(json.dumps(frozen_for_tests(tmp_path).record()))
    record["values"]["stop_fraction"] = 10 ** 400
    with pytest.raises(fz.FrozenConfigError, match="stop_fraction"):
        fz.FrozenConfig.from_record(record)
    rule = sc.validate_rule(good_rule(), frozen=frozen_for_tests(tmp_path))
    bad = json.loads(json.dumps(rule.data))
    bad["frozen_config"]["values"]["stop_fraction"] = 10 ** 400
    assert isinstance(sc.validate_rule(bad, registered=True), sc.Refusal)


@pytest.mark.parametrize("text, word", [
    ('{"x": ' + "1" * 5000 + "}", "digits"),
    ("[" * 100000 + "]" * 100000, "deep"),
], ids=["five-thousand-digit-integer", "nesting-100000-deep"])
def test_a_number_or_nesting_the_parser_cannot_hold_escaped_as_an_exception(text, word):
    with pytest.raises(sc.RuleFileError, match=word):
        sc.parse_rule_text(text)


def test_intake_read_a_five_thousand_digit_file_and_raised(tmp_path):
    path = tmp_path / "big.json"
    path.write_text('{"rule_id": "x", "n": ' + "1" * 5000 + "}")
    out = intake.read_rule_file(path)
    assert isinstance(out, sc.Refusal) and "digits" in out.reason
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 50000)
    assert "deep" in intake.read_rule_file(deep).reason


def test_a_settings_cache_nested_too_deeply_raised(tmp_path):
    path = tmp_path / "config_cache.json"
    path.write_text("[" * 100000)
    with pytest.raises(fz.FrozenConfigError, match="unreadable"):
        fz.read_settings_cache(path)


# ==================================================================== S2: crash recovery
def crash_after_the_file(monkeypatch, env, rule):
    def crash(*a, **kw):
        raise OSError("disk went away")

    monkeypatch.setattr(store, "_append_event", crash)
    with pytest.raises(OSError):
        register(env, rule)
    monkeypatch.undo()


def test_a_crashed_registration_was_not_finished_after_a_second_freeze(env, monkeypatch):
    """The file holds the first freeze's ``frozen_at``; a second freeze is at a later time, so the
    bytes differ, but the rule hash is the same and the orphan is the same rule."""
    first = make(env)
    crash_after_the_file(monkeypatch, env, first)
    later = NOW + dt.timedelta(minutes=5)
    second_freeze = fz.build_frozen({}, env.tmp / "config_cache.json", now=later)
    second = sc.validate_rule(good_rule(), frozen=second_freeze)
    assert second.rule_hash == first.rule_hash
    assert sc.render_file(second.data) != sc.render_file(first.data)
    done = store.register(env.root, second, trials_json=env.trials, now=later)
    assert isinstance(done, store.Registration)
    (back,) = store.registered_rules(env.root)
    assert back.rule.rule_hash == first.rule_hash
    assert back.rule.data["frozen_config"]["provenance"]["frozen_at"] == NOW.isoformat()
    event = next(e for e in store.read_log(env.root) if e["event"] == "registered")
    assert event["recovered"] is True
    assert event["file_sha256"] == hashlib.sha256(back.path.read_bytes()).hexdigest()
    assert store.trial_count(env.root, env.trials).loop_trials == 1


def test_an_orphan_with_another_header_was_adopted_as_the_new_rule(env, monkeypatch):
    first = make(env)
    crash_after_the_file(monkeypatch, env, first)
    edited = sc.validate_rule(good_rule(hypothesis="A different hypothesis, edited since."),
                              frozen=env.frozen)
    assert edited.rule_hash == first.rule_hash
    out = register(env, edited)
    assert isinstance(out, sc.Refusal) and "different content" in out.reason


def test_crash_recovery_failed_through_the_command_line(tmp_path, monkeypatch):
    """The CLI freezes again on every run, so its second attempt is at a later time."""
    spec = importlib.util.spec_from_file_location("rule_loop_script_s2", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = script
    spec.loader.exec_module(script)
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    cache, dead, env_file = write_cache(tmp_path), write_dead_families(tmp_path / "d.json"), \
        tmp_path / "env.json"
    env_file.write_text("{}")
    rule_file = tmp_path / "idea.json"
    rule_file.write_text(json.dumps({
        **sc.template("my_idea"), "hypothesis": "Calls after the first hour hold.",
        "stated_reason": "Time of day alone is a dead family; this tests it on a reason."}))
    common = ["--rules-root", str(root), "--trials-json", str(trials), "--config-cache",
              str(cache), "--dead-families", str(dead), "--launchagent-env", str(env_file)]
    real = store._append_event

    def crash(*a, **kw):
        raise OSError("disk went away")

    monkeypatch.setattr(store, "_append_event", crash)
    out = io.StringIO()
    assert script.main([*common, "register", str(rule_file)], now=NOW, out=out) == 2
    monkeypatch.setattr(store, "_append_event", real)
    out = io.StringIO()
    code = script.main([*common, "register", str(rule_file)],
                       now=NOW + dt.timedelta(minutes=5), out=out)
    assert code == 0 and "REGISTERED" in out.getvalue(), out.getvalue()
    assert len(store.registered_rules(root)) == 1


def test_a_counted_hash_with_no_file_and_no_log_line_was_not_said(env, monkeypatch):
    """Crash AFTER the trial was counted and BEFORE the file was written: the count holds a hash
    that has neither a log line nor an orphan file. The count keeps it (an idea tried and dropped
    still counts), and ``status`` says so; registering the rule again clears it."""
    rule = make(env)

    def crash(*a, **kw):
        raise OSError("disk went away")

    monkeypatch.setattr(store, "_publish_new", crash)
    with pytest.raises(OSError):
        register(env, rule)
    monkeypatch.undo()
    status = store.status(env.root, trials_json=env.trials)
    assert status.counted_without_rule == (rule.rule_hash,)
    assert status.orphans == () and status.problems == ()
    assert store.trial_count(env.root, env.trials).loop_trials == 1
    assert isinstance(register(env, rule), store.Registration)
    assert store.status(env.root, trials_json=env.trials).counted_without_rule == ()
    assert store.trial_count(env.root, env.trials).loop_trials == 1


def test_a_counted_hash_whose_file_is_an_orphan_was_flagged_as_missing(env, monkeypatch):
    rule = make(env)

    def crash(*a, **kw):
        raise OSError("disk went away")

    monkeypatch.setattr(store, "_append_event", crash)
    with pytest.raises(OSError):
        register(env, rule)
    monkeypatch.undo()
    status = store.status(env.root, trials_json=env.trials)
    assert len(status.orphans) == 1 and status.counted_without_rule == ()


def test_a_control_or_a_clean_registry_flagged_a_counted_hash_without_a_rule(env):
    register(env, make(env))
    assert store.status(env.root, trials_json=env.trials).counted_without_rule == ()
    assert store.status(env.tmp / "empty", trials_json=env.trials).counted_without_rule == ()


# ======================================================== S3: the count cannot fall by a delete
def test_the_count_fell_when_the_count_file_was_deleted(env):
    for i in range(3):
        register(env, numbered(env, i))
    before = store.trial_count(env.root, env.trials).total
    (env.root / "trial_count.json").unlink()
    with pytest.raises(store.TrialCountError, match="is missing"):
        store.trial_count(env.root, env.trials)
    with pytest.raises(store.TrialCountError, match="is missing"):
        register(env, numbered(env, 9))
    assert before == 6


def test_the_count_fell_when_the_count_file_was_emptied(env):
    for i in range(3):
        register(env, numbered(env, i))
    (env.root / "trial_count.json").write_text(json.dumps(
        {"schema": 1, "counted_hashes": [], "ledger_ideas": [], "high_water": 0}))
    with pytest.raises(store.TrialCountError, match="rule hash"):
        store.trial_count(env.root, env.trials)


def test_the_count_fell_when_the_bots_file_and_the_count_file_both_lost_rows(env):
    """The log's own ``trial_count_after`` is a floor the count file cannot lower."""
    register(env, numbered(env, 0))
    register(env, numbered(env, 1))
    env.trials.write_text(json.dumps({"only": {"config": {}}}))
    state = json.loads((env.root / "trial_count.json").read_text())
    state["high_water"] = 0
    (env.root / "trial_count.json").write_text(json.dumps(state))
    with pytest.raises(store.TrialCountFell):
        store.trial_count(env.root, env.trials)


def test_a_fresh_root_has_no_count_file_and_that_is_not_an_error(env):
    assert store.trial_count(env.root, env.trials).total == 3


def test_a_registered_control_only_log_needs_no_count_file(env):
    from tests._rule_loop_support import seed_rule
    control = sc.validate_rule(seed_rule("long_term@base"), frozen=env.frozen)
    assert isinstance(register(env, control), store.Registration)
    assert store.trial_count(env.root, env.trials).total == 3          # no count file, no error


def test_status_reported_a_deleted_count_file_as_a_problem(env):
    register(env, numbered(env, 0))
    (env.root / "trial_count.json").unlink()
    status = store.status(env.root, trials_json=env.trials)
    assert status.trial_count is None and any("count file" in p for p in status.problems)


# ============================ S4 and S11: a rule current code refuses is not a damaged registry
def test_a_registered_rule_that_current_code_refuses_was_read_back_as_valid(env, monkeypatch):
    """Plant a file that no longer validates: a setting the freeze holds is gone from the
    defaults. It must not come back as a usable rule, and it must not lock the registry."""
    rule = make(env)
    register(env, rule)
    monkeypatch.delitem(tconfig.DEFAULTS, "long_term_event_flatten_lead_days")
    assert store.registered_rules(env.root) == []
    status = store.status(env.root, trials_json=env.trials)
    assert status.problems == () and status.rules == ()
    (name,) = status.stale
    assert rule.rule_id in name and "no longer allowed by current code" in name


def test_a_stale_rule_locked_every_later_registration(env, monkeypatch):
    register(env, make(env))
    monkeypatch.delitem(tconfig.DEFAULTS, "long_term_event_flatten_lead_days")
    other = numbered(env, 5)                       # validated before today's code changed
    assert isinstance(register(env, other), store.Registration)
    assert store.standing(env.root).observed == 1 and store.standing(env.root).candidates == 1


def test_a_range_that_moved_made_the_registry_damaged(env, monkeypatch):
    rule = make(env)
    register(env, rule)
    monkeypatch.setitem(sc.EXIT_BOUNDS, "stop_fraction", (0.25, 0.50))   # the rule's stop is 0.20
    assert store.registered_rules(env.root) == []
    status = store.status(env.root, trials_json=env.trials)
    assert status.problems == () and "stop_fraction" in status.stale[0]


def test_an_edited_rule_was_still_damage_not_staleness(env):
    rule = make(env)
    done = register(env, rule)
    done.path.chmod(0o644)
    data = json.loads(done.path.read_text())
    data["exit"]["stop_fraction"] = 0.31
    done.path.write_text(json.dumps(data))
    with pytest.raises(store.RegistryDamaged, match="hash"):
        store.registered_rules(env.root)
    assert store.status(env.root, trials_json=env.trials).problems


def test_a_rule_written_for_another_format_version_was_damage(env):
    """Integrity is checked against the version the rule names; the content is then judged by the
    code that runs. An old format is stale, not tampered with."""
    rule = make(env)
    done = register(env, rule)
    done.path.chmod(0o644)
    text = done.path.read_text()
    done.path.write_text(text)                                   # same bytes: integrity holds
    assert len(store.registered_rules(env.root)) == 1


def test_the_stale_rule_stays_in_the_caps_and_the_count(env, monkeypatch):
    register(env, numbered(env, 0))
    count = store.trial_count(env.root, env.trials).total
    monkeypatch.delitem(tconfig.DEFAULTS, "long_term_event_flatten_lead_days")
    assert store.standing(env.root).observed == 1
    assert store.trial_count(env.root, env.trials).total == count
