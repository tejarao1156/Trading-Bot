"""Intake: reading a rule file, checking it, submitting it (LEARNING-LOOP T1.2).

A file is not a rule until it has been read with the duplicate-key refusal, validated,
frozen and registered. Every refusal is kept in the log with its reason, and none is a trial.
"""
from __future__ import annotations

import json

import pytest

from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    real_dead_families,
    with_path,
    write_trials,
)


@pytest.fixture
def env(tmp_path):
    class Env:
        root = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        frozen = frozen_for_tests(tmp_path)
        dead = vocab.DeadFamilies(notes=("test list",), loaded=True)
    return Env


def put(env, tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def check(env, path, **kw):
    return intake.check_file(path, root=env.root, frozen=env.frozen, dead_families=env.dead,
                             trials_json=env.trials, **kw)


def submit(env, path, **kw):
    return intake.submit_file(path, root=env.root, frozen=env.frozen, dead_families=env.dead,
                              trials_json=env.trials, now=NOW, **kw)


# ----------------------------------------------------------------- reading
def test_a_file_that_is_too_big_was_read(tmp_path):
    path = put(None, tmp_path, "big.json", " " * (intake.MAX_RULE_FILE_BYTES + 1))
    out = intake.read_rule_file(path)
    assert isinstance(out, sc.Refusal) and "larger" in out.reason


@pytest.mark.parametrize("name, content, word", [
    ("dup.json", '{"rule_id": "a", "rule_id": "b"}', "duplicate"),
    ("nan.json", '{"x": NaN}', "NaN"),
    ("array.json", "[1]", "object"),
    ("broken.json", "{oops", "JSON"),
    ("empty.json", "", "JSON"),
])
def test_a_malformed_rule_file_was_read(tmp_path, name, content, word):
    out = intake.read_rule_file(put(None, tmp_path, name, content))
    assert isinstance(out, sc.Refusal) and word in out.reason


def test_a_file_that_is_not_utf8_or_not_there_was_read(tmp_path):
    bad = tmp_path / "latin.json"
    bad.write_bytes(b'{"rule_id": "caf\xe9"}')
    assert "UTF-8" in intake.read_rule_file(bad).reason
    assert "not found" in intake.read_rule_file(tmp_path / "absent.json").reason


def test_a_good_file_is_read_as_the_json_it_holds(tmp_path):
    raw = good_rule()
    assert intake.read_rule_file(put(None, tmp_path, "ok.json", raw)) == raw


# ---------------------------------------------------------------- checking
def test_checking_a_file_wrote_something(env, tmp_path):
    path = put(env, tmp_path, "r.json", good_rule(paper_setting=None))
    out = check(env, path)
    assert out.refusal is None and out.would_register is True
    assert isinstance(out.rule, sc.Rule) and len(out.rule.rule_hash) == 64
    assert not env.root.exists()


def test_checking_a_duplicate_said_it_would_register(env, tmp_path):
    first = put(env, tmp_path, "a.json", good_rule(paper_setting=None))
    submit(env, first)
    twin = put(env, tmp_path, "b.json", good_rule(paper_setting=None, rule_id="renamed"))
    out = check(env, twin)
    assert out.would_register is False and "duplicate" in out.refusal.reason
    assert isinstance(out.rule, sc.Rule), "the file itself is valid; the store would refuse it"


def test_checking_a_bad_file_said_it_would_register(env, tmp_path):
    out = check(env, put(env, tmp_path, "bad.json", with_path(good_rule(), "exit.stop_fraction", 0.9)))
    assert out.would_register is False and out.rule is None
    assert "stop_fraction" in out.refusal.reason


def test_a_file_with_a_hand_written_freeze_was_checked_as_valid(env, tmp_path):
    raw = good_rule(paper_setting=None)
    raw["frozen_config"] = env.frozen.record()
    out = check(env, put(env, tmp_path, "f.json", raw))
    assert out.would_register is False and "frozen_config" in out.refusal.reason


# --------------------------------------------------------------- submitting
def test_a_submitted_file_was_not_registered_or_kept(env, tmp_path):
    path = put(env, tmp_path, "r.json", good_rule(paper_setting=None))
    done = submit(env, path)
    assert isinstance(done, store.Registration) and done.path.is_file()
    assert path.exists(), "the source file is left where it was"
    assert store.trial_count(env.root, env.trials).loop_trials == 1


@pytest.mark.parametrize("content", [
    '{"rule_id": "a", "rule_id": "b"}', "[]", "{oops",
])
def test_a_refused_file_left_no_trace_in_the_log(env, tmp_path, content):
    path = put(env, tmp_path, "bad.json", content)
    out = submit(env, path)
    assert isinstance(out, sc.Refusal)
    (event,) = store.read_log(env.root)
    assert event["event"] == "refused" and event["reason"] == out.reason
    assert "bad.json" in event["source"]
    assert store.trial_count(env.root, env.trials).loop_trials == 0


def test_an_invalid_rule_was_kept_without_its_reason(env, tmp_path):
    raw = with_path(good_rule(paper_setting=None), "risk.entries_per_day", 99)
    out = submit(env, put(env, tmp_path, "r.json", raw))
    (event,) = store.read_log(env.root)
    assert event["rule_id"] == "long_term@one_a_day" and "entries_per_day" in event["reason"]
    assert event["reason"] == out.reason


def test_a_model_rule_registered_as_a_candidate(env, tmp_path):
    raw = good_rule(origin="model", status_wanted="candidate", paper_setting=None,
                    instrument=None, risk=None)
    out = submit(env, put(env, tmp_path, "m.json", raw))
    assert isinstance(out, sc.Refusal) and "observed" in out.reason
    raw["status_wanted"] = "observed"
    done = submit(env, put(env, tmp_path, "m2.json", raw))
    assert isinstance(done, store.Registration)
    (back,) = store.registered_rules(env.root)
    assert back.rule.status_wanted == "observed" and back.rule.data["instrument"] is None


def test_a_dead_family_rule_registered_without_a_reason(env, tmp_path):
    raw = with_path(good_rule(paper_setting=None, stated_reason=None), "entry.conditions",
                    [{"feature": "rsi5", "op": "<=", "value": 30.0}])
    path = put(env, tmp_path, "d.json", raw)
    out = intake.submit_file(path, root=env.root, frozen=env.frozen,
                             dead_families=real_dead_families(), trials_json=env.trials,
                             now=NOW)
    assert isinstance(out, sc.Refusal) and "stated_reason" in out.reason
    assert "macd_rsi_threshold_forms" in out.reason


def test_a_rule_was_registered_without_the_dead_family_list_being_loaded(env, tmp_path):
    """``validate`` may run with no list (it says so); ``register`` may not."""
    path = put(env, tmp_path, "r.json", good_rule(paper_setting=None))
    not_loaded = vocab.load_dead_families(tmp_path / "absent.json")
    out = intake.submit_file(path, root=env.root, frozen=env.frozen, dead_families=not_loaded,
                             trials_json=env.trials, now=NOW)
    assert isinstance(out, sc.Refusal) and "dead-family list is not loaded" in out.reason
    assert "not found" in out.reason
    (event,) = store.read_log(env.root)
    assert event["event"] == "refused" and event["rule_id"] == "long_term@one_a_day"
    assert store.registered_rules(env.root) == []
    checked = intake.check_file(path, root=env.root, frozen=env.frozen,
                                dead_families=not_loaded, trials_json=env.trials)
    assert checked.would_register is True and any("not found" in n for n in checked.rule.notes)


def test_the_ledger_ideas_were_counted_by_a_submission(env, tmp_path):
    path = put(env, tmp_path, "r.json", good_rule(paper_setting=None))
    submit(env, path, ledger_ideas=["an idea from the ledger"])
    assert store.trial_count(env.root, env.trials).ledger_ideas == 1


# ----------------------------------------------------------------- the inbox
def test_the_inbox_lists_json_files_in_name_order(env):
    assert intake.inbox_files(env.root) == []
    inbox = store.layout(env.root).inbox
    inbox.mkdir(parents=True)
    for name in ("b.json", "a.json", "notes.txt", ".hidden.json"):
        (inbox / name).write_text("{}")
    (inbox / "sub").mkdir()
    assert [p.name for p in intake.inbox_files(env.root)] == ["a.json", "b.json"]


def test_a_new_file_overwrote_an_existing_one(env):
    first = store.save_inbox(env.root, "idea", "{}\n")
    assert first.read_text() == "{}\n" and first.parent == store.layout(env.root).inbox
    with pytest.raises(FileExistsError):
        store.save_inbox(env.root, "idea", "other")
    assert first.read_text() == "{}\n"
    with pytest.raises(ValueError):
        store.save_inbox(env.root, "../escape", "x")
