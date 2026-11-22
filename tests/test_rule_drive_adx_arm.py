"""The seed arm ``opening_drive@adx20`` (22 Nov 2026): the drive, entering only while its own ADX(14) is 20 or more.

The operator's words, 22 Nov 2026, 13:29:44 ET, to the question whether ONE ADX test at 20 may be run although ADX is on his
dead-family list: "that shoukld work". The arm is one field away from the unchanged drive (``opening_drive@base``): one added
entry condition. Threshold 20, never tuned (15 and 25 are not tested). Every test is named after a mistake the arm could make.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pytest

from tbot.research import od_arms
from tbot.shadow_learning.rules import adapters, intake, interpret, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.research import gates
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)
from tests._rule_replay_support import (
    SESSIONS,
    book_snapshot,
    chain,
    history_bars,
    history_end,
    make_frozen,
    make_rule,
    path_bars,
    rising_open,
)

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
ARM, CONTROL = "opening_drive@adx20", "opening_drive@base"
DEAD = real_dead_families()
SAME_DAY = {"long_term_same_day_only": True}


def _raw(name: str) -> dict:
    return json.loads((SEED_DIR / f"{name}.json").read_text())


# ------------------------------------------------------------------------------ the file
def test_the_adx_arm_differed_from_the_control_in_more_than_one_field():
    arm, control = _raw(ARM), _raw(CONTROL)
    assert od_arms.field_differences(arm, control) == ["entry.conditions"]
    assert od_arms.one_field_problem(arm, control) is None
    for header in ("rule_id", "hypothesis", "stated_reason", "status_wanted", "vocabulary"):
        assert arm[header] != control[header], header
    for block in ("instrument", "exit", "risk"):
        assert arm[block] == control[block], block
    assert arm["entry"]["base"] == control["entry"]["base"] == "opening_drive"
    assert arm["entry"]["direction"] == "base" and arm["entry"]["window"] is None


def test_the_adx_threshold_was_searched_instead_of_fixed():
    arm = _raw(ARM)
    assert arm["entry"]["conditions"] == [{"feature": "drive_adx5", "op": ">=", "value": 20.0}]


def test_the_adx_arm_was_not_an_observed_claude_rule_with_no_paper_setting():
    arm = _raw(ARM)
    assert arm["status_wanted"] == "observed" and arm["origin"] == "claude"
    assert arm["paper_setting"] is None and arm["operator_words"] is None
    assert arm["vocabulary"] == 3 and arm["version"] == 1 and arm["parent"] is None
    assert _raw(CONTROL)["status_wanted"] == "control" and _raw(CONTROL)["vocabulary"] == 1


def test_the_adx_arm_said_the_wrong_thing_about_the_dead_family_and_the_operator():
    reason = _raw(ARM)["stated_reason"]
    assert "price_bar_regime_classifiers" in reason and "one threshold, 20" in reason
    assert "15 and 25 are not tested" in reason
    assert "22 Nov 2026, 13:29:44 ET" in reason and '"that shoukld work"' in reason
    assert "opening_drive@base" in reason and "30 paired sessions" in reason
    assert "A hypothesis, not a finding" in reason
    assert len(reason) <= sc.MAX_TEXT["stated_reason"] and len(_raw(ARM)["hypothesis"]) <= sc.MAX_TEXT["hypothesis"]
    kill = reason[reason.index("Kill rule (S5, gates.py)"):]
    assert f"at {gates.FUTILITY_AT} exposure sessions" in kill and f"from the {gates.SAFETY_FROM}th" in kill


@pytest.mark.parametrize("rows", ["defaults", "live"])
def test_the_adx_arm_was_refused_by_the_validator(rows, tmp_path):
    freeze = frozen_for_tests(tmp_path, SAME_DAY if rows == "defaults" else live_seed_rows())
    out = sc.validate_rule(intake.read_rule_file(SEED_DIR / f"{ARM}.json"), frozen=freeze, dead_families=DEAD)
    assert isinstance(out, sc.Rule), getattr(out, "reason", "")
    assert out.status_wanted == "observed" and out.data["vocabulary"] == 3
    assert DEAD.matching(out.data) == ["price_bar_regime_classifiers"]
    assert "price_bar_regime_classifiers" in " ".join(out.notes)


def test_the_adx_arm_escaped_the_dead_family_reason(tmp_path):
    """Without its stated reason the arm is refused for the dead family: the exception is the reason, in words."""
    raw = _raw(ARM)
    raw["stated_reason"] = None
    out = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()), dead_families=DEAD)
    assert isinstance(out, sc.Refusal) and "price_bar_regime_classifiers" in out.reason


def test_the_adx_arm_registered_beside_its_control_under_one_freeze(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    for name in (CONTROL, ARM):
        done = intake.submit_file(SEED_DIR / f"{name}.json", root=root, frozen=frozen, dead_families=DEAD,
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    status = store.status(root, trials_json=trials)
    assert (status.observed, status.controls) == (1, 1) and status.problems == () and status.stale == ()
    assert od_arms.freeze_difference(root, ARM, CONTROL) is None


def test_a_puts_only_arm_was_seeded():
    """The operator has not decided it (the brief's advice: no): there is no ``opening_drive@puts`` file, and the notes' left-out
    row says why a puts-only drive stays out."""
    assert not (SEED_DIR / "opening_drive@puts.json").exists()
    note = (SEED_DIR / "NOTES.md").read_text(encoding="utf-8")
    row = next(line for line in note.splitlines() if "Puts-only `opening_drive`" in line)
    assert "n = 12" in row and "operator" in row.lower()


# --------------------------------------------------------------------------- the replay reads it
FRAME = SESSIONS[-1]


def _view(frozen, closes, minute: float, *, history: bool = True):
    from tbot.market_calendar import session_for
    open_ = session_for(FRAME).open
    bars = (history_bars() if history else []) + path_bars(FRAME, closes, history_end())
    now = open_ + dt.timedelta(minutes=minute, seconds=5)
    at = now - dt.timedelta(seconds=3)
    snap = adapters.chain_snapshot_from_book(book_snapshot(at, chain(at)))
    return interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=frozen)


def test_the_replay_read_the_loops_adx_where_the_arm_says_the_drives(tmp_path):
    """The plan carries the condition on ``drive_adx5``, and the entry decision follows that number and no other."""
    frozen = make_frozen(opening_drive_end_min=28.0)
    plan = interpret.plan_for(make_rule(ARM, frozen), float_dollars=5000.0)
    assert list(plan.conditions) == [{"feature": "drive_adx5", "op": ">=", "value": 20.0}]
    view = _view(frozen, rising_open(), 25)
    adx = view.features.values["drive_adx5"]
    assert adx is not None and view.features.values["adx5"] != adx
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.enters is (adx >= 20.0), (adx, decision.stage, decision.reason)
    if not decision.enters:
        assert decision.stage == "conditions" and "drive_adx5" in decision.reason
    for op, bound in ((">=", 10.0), ("<", 10.0), (">=", 40.0), ("<", 40.0)):
        other = interpret.plan_for(make_rule(
            ARM, frozen, entry={"conditions": [{"feature": "drive_adx5", "op": op, "value": bound}]}),
            float_dollars=5000.0)
        got = interpret.decide_entry(other, view, interpret.RuleBook())
        assert got.enters is ((adx >= bound) if op == ">=" else (adx < bound)), (op, bound, adx, got.stage)
    control = interpret.plan_for(make_rule(CONTROL, frozen), float_dollars=5000.0)
    assert interpret.decide_entry(control, view, interpret.RuleBook()).enters, "the control has no ADX condition"


def test_an_unreadable_drive_adx_let_the_arm_enter(tmp_path):
    """No earlier session in the tape: the five-minute chart is too short, the drive's ADX is unknown, and an unknown feature
    does not hold (unknown is not zero, and not 20)."""
    frozen = make_frozen(opening_drive_end_min=28.0)
    plan = interpret.plan_for(make_rule(ARM, frozen), float_dollars=5000.0)
    view = _view(frozen, rising_open(), 25, history=False)
    assert view.features.values["drive_adx5"] is None
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.stage == "conditions" and "drive_adx5 is unknown" in decision.reason
    control = interpret.plan_for(make_rule(CONTROL, frozen), float_dollars=5000.0)
    assert interpret.decide_entry(control, view, interpret.RuleBook()).enters


def test_the_arm_and_the_control_shared_a_drive_reading_they_should_not_have(tmp_path):
    """Both read the drive once (the reading is shared by base and freeze), and the arm adds its condition after it: the side
    and the move the arm bets on are the control's, so the paired difference is the condition and nothing else."""
    frozen = make_frozen(opening_drive_end_min=28.0)
    view = _view(frozen, rising_open(), 25)
    arm = interpret.plan_for(make_rule(ARM, frozen, entry={"conditions": [
        {"feature": "drive_adx5", "op": ">=", "value": 10.0}]}), float_dollars=5000.0)
    control = interpret.plan_for(make_rule(CONTROL, frozen), float_dollars=5000.0)
    a = interpret.decide_entry(arm, view, interpret.RuleBook())
    c = interpret.decide_entry(control, view, interpret.RuleBook())
    assert a.enters == c.enters is True
    assert (a.bet, a.right, a.fire_move) == (c.bet, c.right, c.fire_move)
    assert a.quote.occ_symbol == c.quote.occ_symbol
