"""The rule store: registered files, the log, the trial count, the caps (LEARNING-LOOP T1.2).

Every path is under ``tmp_path``. A registered file is immutable and carries its own hash in
its name; the log is append-only; every rule and hash is checked again on every read; the
trial count only ever grows.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import threading

import pytest

from tbot import config as tconfig
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    seed_rule,
    with_path,
    write_trials,
)


@pytest.fixture
def env(tmp_path):
    class Env:
        root = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        frozen = frozen_for_tests(tmp_path)
    return Env


def make(env, **overrides):
    """A validated, frozen rule. ``rule_id`` and a distinct ``risk.entries_per_day`` keep two
    rules from hashing the same."""
    raw = good_rule(paper_setting=None, **overrides)
    rule = sc.validate_rule(raw, frozen=env.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def numbered(env, i, **overrides):
    fields = {"rule_id": f"rule_{i}", "status_wanted": "observed", **overrides}
    raw = with_path(good_rule(paper_setting=None, **fields), "risk.max_open_lots", 1 + (i % 20))
    raw = with_path(raw, "instrument.cost_cap", 100.0 + i)
    rule = sc.validate_rule(raw, frozen=env.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def register(env, rule, **kw):
    return store.register(env.root, rule, trials_json=env.trials, now=NOW, **kw)


# ============================================================== registering
def test_a_registered_rule_left_no_file_and_no_log_line(env):
    rule = make(env)
    done = register(env, rule)
    assert isinstance(done, store.Registration)
    path = env.root / "registered" / f"long_term@one_a_day.v1.{rule.rule_hash}.json"
    assert done.path == path and path.is_file()
    assert sc.parse_rule_text(path.read_text())["rule_id"] == "long_term@one_a_day"
    events = [json.loads(line) for line in (env.root / "registry_log.jsonl").read_text().splitlines()]
    assert [e["seq"] for e in events] == [1]
    assert events[0]["event"] == "registered" and events[0]["hash"] == rule.rule_hash
    assert events[0]["at"].endswith("+00:00") or "+" in events[0]["at"]


def test_a_registered_file_could_be_overwritten(env):
    rule = make(env)
    done = register(env, rule)
    assert not os.stat(done.path).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    if os.geteuid() != 0:                     # root ignores the mode bits
        with pytest.raises(PermissionError):
            done.path.write_text("changed")


def test_a_write_left_a_temporary_file_behind(env):
    register(env, make(env))
    register(env, numbered(env, 1))
    assert list((env.root / "tmp").iterdir()) == []
    assert sorted(p.name for p in env.root.iterdir()) == [
        ".lock", "registered", "registry_log.jsonl", "tmp", "trial_count.json"]
    assert not [p for p in (env.root / "registered").iterdir() if p.suffix != ".json"]


def test_a_rule_without_a_frozen_config_was_registered(env):
    bare = sc.validate_rule(good_rule(paper_setting=None))
    with pytest.raises(ValueError, match="frozen"):
        register(env, bare)
    assert not (env.root / "registered").exists() or not list((env.root / "registered").iterdir())


def test_a_naive_time_was_stamped_into_the_log(env):
    with pytest.raises(ValueError, match="timezone"):
        store.register(env.root, make(env), trials_json=env.trials,
                       now=dt.datetime(2026, 11, 17, 12, 0))


def test_a_read_only_look_created_the_rules_root(env):
    assert store.registered_rules(env.root) == []
    assert store.standing(env.root).candidates == 0
    status = store.status(env.root, trials_json=env.trials)
    assert status.rules == () and status.problems == ()
    assert not env.root.exists()


def test_a_dry_run_wrote_something(env):
    assert store.registrable(env.root, make(env), trials_json=env.trials) is None
    assert not env.root.exists()


# ================================================================ duplicates
def test_a_renamed_copy_of_a_registered_rule_was_registered_again(env):
    register(env, make(env))
    twin = make(env, rule_id="a_copy_with_a_new_name", hypothesis="the same rule, renamed")
    out = register(env, twin)
    assert isinstance(out, sc.Refusal)
    assert "duplicate" in out.reason and "long_term@one_a_day" in out.reason


def test_the_same_rule_id_was_registered_twice_as_a_first_version(env):
    register(env, make(env))
    other = sc.validate_rule(with_path(good_rule(paper_setting=None), "risk.entries_per_day", 2),
                             frozen=env.frozen)
    out = register(env, other)
    assert isinstance(out, sc.Refusal)
    assert "already registered" in out.reason and "version 2" in out.reason


def test_a_later_version_needs_the_hash_of_the_one_before(env):
    first = make(env)
    register(env, first)

    def v2(parent, version=2, **kw):
        raw = with_path(good_rule(paper_setting=None, version=version, parent=parent, **kw),
                        "risk.entries_per_day", 2)
        return sc.validate_rule(raw, frozen=env.frozen)

    wrong = register(env, v2("f" * 64))
    assert isinstance(wrong, sc.Refusal) and "parent" in wrong.reason
    skipped = register(env, v2(first.rule_hash, version=3))
    assert isinstance(skipped, sc.Refusal) and "version" in skipped.reason
    good = register(env, v2(first.rule_hash))
    assert isinstance(good, store.Registration) and good.version == 2
    assert (env.root / "registered" / f"long_term@one_a_day.v2.{good.rule_hash}.json").is_file()


def test_a_first_version_pretended_to_have_a_parent_in_the_store(env):
    out = register(env, sc.validate_rule(
        good_rule(paper_setting=None, version=2, parent="a" * 64), frozen=env.frozen))
    assert isinstance(out, sc.Refusal) and "version" in out.reason


# ===================================================================== caps
def test_an_eighth_candidate_was_registered(env):
    for i in range(7):
        assert isinstance(register(env, numbered(env, i, status_wanted="candidate")),
                          store.Registration)
    out = register(env, numbered(env, 7, status_wanted="candidate"))
    assert isinstance(out, sc.Refusal)
    assert "7 candidate" in out.reason and "cap" in out.reason


def test_a_twenty_first_observed_rule_was_registered(env):
    for i in range(20):
        assert isinstance(register(env, numbered(env, i)), store.Registration), i
    out = register(env, numbered(env, 20))
    assert isinstance(out, sc.Refusal) and "20 observed" in out.reason


def test_a_full_candidate_list_stopped_an_observed_rule(env):
    for i in range(7):
        register(env, numbered(env, i, status_wanted="candidate"))
    assert isinstance(register(env, numbered(env, 7)), store.Registration)


def test_a_control_used_up_a_candidate_slot_or_a_trial(env):
    control = sc.validate_rule(seed_rule("long_term@base"), frozen=env.frozen)
    before = store.trial_count(env.root, env.trials)
    done = register(env, control)
    assert isinstance(done, store.Registration) and done.counted is False
    assert store.trial_count(env.root, env.trials).total == before.total
    assert store.standing(env.root).controls == 1 and store.standing(env.root).candidates == 0


def test_a_new_version_took_a_second_slot(env):
    first = numbered(env, 0, status_wanted="candidate")
    register(env, first)
    raw = with_path(with_path(good_rule(paper_setting=None, rule_id="rule_0", version=2,
                                        parent=first.rule_hash, status_wanted="candidate"),
                              "risk.max_open_lots", 4), "instrument.cost_cap", 555.0)
    assert isinstance(register(env, sc.validate_rule(raw, frozen=env.frozen)),
                      store.Registration)
    assert store.standing(env.root).candidates == 1


def test_a_retired_rule_kept_its_slot_or_came_back(env):
    for i in range(7):
        register(env, numbered(env, i, status_wanted="candidate"))
    store._append_event(store.layout(env.root), {"event": "retired", "rule_id": "rule_3",
                                                 "reason": "futility"}, now=NOW)
    assert store.standing(env.root).candidates == 6
    assert isinstance(register(env, numbered(env, 7, status_wanted="candidate")),
                      store.Registration)
    again = sc.validate_rule(with_path(good_rule(paper_setting=None, rule_id="rule_3", version=2,
                                                 parent="a" * 64, status_wanted="candidate"),
                                       "risk.max_open_lots", 2), frozen=env.frozen)
    out = register(env, again)
    assert isinstance(out, sc.Refusal) and "retired" in out.reason


# ============================================================ the trial count
def test_the_trial_count_is_the_three_parts_added(env):
    assert store.trial_count(env.root, env.trials).total == 3
    register(env, make(env))
    count = store.trial_count(env.root, env.trials, ledger_ideas=["idea one", "idea two"])
    assert (count.trials_json_rows, count.loop_trials, count.ledger_ideas, count.total) == \
        (3, 1, 2, 6)


def test_a_registration_reports_the_count_after_it(env):
    done = register(env, make(env))
    assert done.trial_count == 4 and done.counted is True
    log = json.loads((env.root / "registry_log.jsonl").read_text().splitlines()[0])
    assert log["trial_count_after"] == 4


def test_the_count_fell_when_the_bots_trial_file_lost_rows(env):
    register(env, make(env))
    assert store.trial_count(env.root, env.trials).total == 4
    env.trials.write_text(json.dumps({"only": {"config": {}}}))
    with pytest.raises(store.TrialCountFell, match="fell"):
        store.trial_count(env.root, env.trials)
    with pytest.raises(store.TrialCountFell):
        register(env, numbered(env, 1))


def test_the_count_fell_when_a_shorter_idea_list_was_given(env):
    store.trial_count(env.root, env.trials, ledger_ideas=["a", "b", "c"])
    register(env, make(env), ledger_ideas=["a", "b", "c"])
    assert store.trial_count(env.root, env.trials, ledger_ideas=["a"]).ledger_ideas == 3


def test_an_idea_counted_twice_under_two_spellings(env):
    register(env, make(env), ledger_ideas=["Idea  one", "idea one", " idea one "])
    assert store.trial_count(env.root, env.trials).ledger_ideas == 1


def test_a_missing_or_malformed_trial_file_was_counted_as_zero(env):
    with pytest.raises(store.TrialCountError, match="not found"):
        store.trial_count(env.root, env.root.parent / "absent.json")
    env.trials.write_text("[1, 2, 3]")
    with pytest.raises(store.TrialCountError, match="object"):
        store.trial_count(env.root, env.trials)
    env.trials.write_text("{torn")
    with pytest.raises(store.TrialCountError, match="unreadable"):
        store.trial_count(env.root, env.trials)


def test_a_registered_hash_counted_twice_after_a_crash(env):
    """The count is a set of hashes: registering the same rule again cannot raise it twice."""
    rule = make(env)
    layout = store.layout(env.root)
    store._add_trial(layout, rule.rule_hash, ledger_ideas=(), now=NOW)
    store._add_trial(layout, rule.rule_hash, ledger_ideas=(), now=NOW)
    assert store.trial_count(env.root, env.trials).loop_trials == 1


def test_a_refused_registration_was_counted(env):
    register(env, make(env))
    after = store.trial_count(env.root, env.trials).total
    register(env, make(env, rule_id="renamed"))          # a duplicate: refused
    assert store.trial_count(env.root, env.trials).total == after


# ================================================================ crash recovery
def test_a_crash_after_the_file_before_the_log_lost_the_registration(env, monkeypatch):
    rule = make(env)
    real = store._append_event
    calls = {"n": 0}

    def crash(*a, **kw):
        calls["n"] += 1
        raise OSError("disk went away")

    monkeypatch.setattr(store, "_append_event", crash)
    with pytest.raises(OSError):
        register(env, rule)
    monkeypatch.setattr(store, "_append_event", real)
    assert list((env.root / "registered").glob("*.json")), "the file was written first"
    # the file has no log line: it is not a registered rule yet, and is said so.
    assert store.status(env.root, trials_json=env.trials).orphans
    done = register(env, rule)
    assert isinstance(done, store.Registration)
    assert store.trial_count(env.root, env.trials).loop_trials == 1
    assert len(store.registered_rules(env.root)) == 1
    assert store.status(env.root, trials_json=env.trials).orphans == ()


def test_a_file_squatting_on_the_name_of_a_new_rule_was_adopted(env):
    rule = make(env)
    (env.root / "registered").mkdir(parents=True)
    path = env.root / "registered" / f"long_term@one_a_day.v1.{rule.rule_hash}.json"
    path.write_text("{}")
    out = register(env, rule)
    assert isinstance(out, sc.Refusal) and "damaged" in out.reason
    # a valid file with the same name but another header (an orphan that is not this rule's):
    path.unlink()
    other = sc.validate_rule({**rule.data, "hypothesis": "a different hypothesis"},
                             registered=True)
    path.write_text(sc.render_file(other.data))
    out = register(env, rule)
    assert isinstance(out, sc.Refusal) and "different content" in out.reason


# ======================================================== re-validation on read
def registered_path(env, rule):
    return env.root / "registered" / f"{rule.rule_id}.v{rule.version}.{rule.rule_hash}.json"


def edit(path, change):
    path.chmod(0o644)
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data, indent=2))


def test_a_registered_rule_was_read_back_unchecked(env, monkeypatch):
    """Read back, a rule is validated again. The planted half: a setting the rule's freeze holds
    is removed from today's defaults, so the file no longer validates; it must not come back as
    a usable rule (a read that skips ``validate_rule`` returns it)."""
    rule = make(env)
    register(env, rule)
    (back,) = store.registered_rules(env.root)
    assert back.rule.rule_hash == rule.rule_hash and back.rule.data == rule.data
    monkeypatch.delitem(tconfig.DEFAULTS, "long_term_event_flatten_lead_days")
    assert store.registered_rules(env.root) == []
    assert "no longer allowed" in store.status(env.root, trials_json=env.trials).stale[0]


@pytest.mark.parametrize("change, word", [
    (lambda d: d["frozen_config"]["values"].update(stop_fraction=0.31), "hash"),
    (lambda d: d["entry"].update(direction="down"), "hash"),
    (lambda d: d["exit"].update(stop_fraction=0.9), "hash"),
    (lambda d: d.update(hypothesis="rewritten after the fact"), "digest"),
    (lambda d: d.update(paper_setting={"key": "long_term_max_fires_per_day", "value": 1}),
     "digest"),
    (lambda d: d.update(status_wanted="observed"), "digest"),
    (lambda d: d.update(price=1.0), "digest"),
])
def test_an_edited_registered_rule_was_trusted(env, change, word):
    rule = make(env)
    register(env, rule)
    edit(registered_path(env, rule), change)
    with pytest.raises(store.RegistryDamaged, match=word):
        store.registered_rules(env.root)
    out = register(env, numbered(env, 1))
    assert isinstance(out, sc.Refusal) and "damaged" in out.reason


def test_a_registered_file_renamed_to_another_hash_was_trusted(env):
    rule = make(env)
    register(env, rule)
    path = registered_path(env, rule)
    path.rename(path.with_name(f"long_term@one_a_day.v1.{'0' * 64}.json"))
    with pytest.raises(store.RegistryDamaged):
        store.registered_rules(env.root)


def test_a_stray_file_in_the_registered_folder_was_ignored(env):
    register(env, make(env))
    (env.root / "registered" / "notes.txt").write_text("hello")
    with pytest.raises(store.RegistryDamaged, match=r"notes\.txt"):
        store.registered_rules(env.root)


def test_a_hidden_file_in_the_registered_folder_was_damage(env):
    """Finder drops a ``.DS_Store`` into any folder it opens; that must not damage the registry."""
    register(env, make(env))
    (env.root / "registered" / ".DS_Store").write_bytes(b"\x00\x00")
    assert len(store.registered_rules(env.root)) == 1
    assert isinstance(register(env, numbered(env, 1)), store.Registration)


def test_a_log_line_was_deleted_or_torn_or_repeated_a_key(env):
    register(env, make(env))
    register(env, numbered(env, 1))
    log = env.root / "registry_log.jsonl"
    lines = log.read_text().splitlines()

    log.write_text(lines[1] + "\n")                                  # line 1 deleted: seq starts at 2
    with pytest.raises(store.RegistryDamaged, match="seq"):
        store.read_log(env.root)
    log.write_text("\n".join(lines) + "\n" + '{"seq": 3, "event": "regis')   # torn tail
    with pytest.raises(store.RegistryDamaged, match="torn"):
        store.read_log(env.root)
    log.write_text(lines[0].replace('"seq":1', '"seq":1,"seq":1') + "\n")
    with pytest.raises(store.RegistryDamaged, match="duplicate"):
        store.read_log(env.root)
    log.write_text("\n".join(lines) + "\n" + '{"seq": 3, "event": "bogus"}\n')
    with pytest.raises(store.RegistryDamaged, match="bogus"):
        store.read_log(env.root)


def test_a_registered_file_with_no_log_line_was_counted_as_registered(env):
    rule = make(env)
    register(env, rule)
    (env.root / "registry_log.jsonl").write_text("")
    status = store.status(env.root, trials_json=env.trials)
    assert status.rules == () and len(status.orphans) == 1


def test_a_log_line_with_no_file_was_ignored(env):
    rule = make(env)
    register(env, rule)
    registered_path(env, rule).chmod(0o644)
    registered_path(env, rule).unlink()
    with pytest.raises(store.RegistryDamaged, match="missing"):
        store.registered_rules(env.root)


# ===================================================================== log
def test_a_refusal_was_not_kept_with_its_reason(env):
    store.log_refusal(env.root, source="inbox/x.json", rule_id="x", reason="no hypothesis",
                      now=NOW)
    (event,) = store.read_log(env.root)
    assert event["event"] == "refused" and event["reason"] == "no hypothesis"
    assert event["seq"] == 1 and event["source"] == "inbox/x.json"
    assert store.trial_count(env.root, env.trials).total == 3


def test_a_refusal_left_no_line_in_the_log(env):
    for i in range(20):
        register(env, numbered(env, i))
    out = register(env, numbered(env, 20))
    events = store.read_log(env.root)
    assert events[-1]["event"] == "refused" and events[-1]["reason"] == out.reason
    assert [e["seq"] for e in events] == list(range(1, 22))


# ============================================================ concurrency
def test_two_registrations_at_once_wrote_the_same_log_line_number(env):
    rules = [numbered(env, i) for i in range(8)]
    results = []

    def go(rule):
        results.append(register(env, rule))

    threads = [threading.Thread(target=go, args=(r,)) for r in rules]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(isinstance(r, store.Registration) for r in results)
    assert [e["seq"] for e in store.read_log(env.root)] == list(range(1, 9))
    assert store.trial_count(env.root, env.trials).loop_trials == 8
    assert len(store.registered_rules(env.root)) == 8


# =============================================================== the status
def test_the_status_counts_what_is_registered(env):
    register(env, numbered(env, 1, status_wanted="candidate"))
    register(env, numbered(env, 2))
    status = store.status(env.root, trials_json=env.trials)
    assert (status.candidates, status.observed, status.controls) == (1, 1, 0)
    assert (status.max_candidates, status.max_observed) == (7, 20)
    assert {r.rule.rule_id for r in status.rules} == {"rule_1", "rule_2"}
    assert status.trial_count.total == 5


def test_the_default_root_is_under_the_operators_data_directory():
    assert store.default_rules_root().parts[-2:] == (".trading-bot", "rules")
