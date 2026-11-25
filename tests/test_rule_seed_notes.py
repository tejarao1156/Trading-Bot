"""The seed rules' stated reasons, kill rules and notes (LEARNING-LOOP T3.7, 17 Nov 2026).

Plan T3.7: every first rule has a stated reason, a status and a kill rule; candidates 1-3 enter S4
without S1-S3 and each says so; the left-out list is written down. Every test is named after the
mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re

import pytest

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.research import gates, loop_db, stage_engine
from tests._rule_loop_support import frozen_for_tests, real_dead_families, trial_rows

SAME_DAY = {"long_term_same_day_only": True, **trial_rows()}
"""The paper default and the stop trial of 24 Nov 2026 (``tbot.config.OPERATOR_SET_ROWS``). The loop's own tests freeze the rollback row
(``tests/_rule_loop_support``); the live seeds are held against this one."""

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
NOTES = SEED_DIR / "NOTES.md"
SEEDS = {p.stem: json.loads(p.read_text()) for p in sorted(SEED_DIR.glob("*.json"))}
JUDGED = {name: raw for name, raw in SEEDS.items() if raw["status_wanted"] != "control"}
CANDIDATES = ("long_term@one_a_day", "long_term@trendhold")
DESK_TRENDHOLD = ("signal_desk_momentum@trendhold", "signal_desk_mean_reversion@trendhold",
                  "signal_desk_macd_cross@trendhold")


# ------------------------------------------------------------------------------ kill rules
@pytest.mark.parametrize("name", sorted(JUDGED))
def test_a_judged_seed_shipped_without_a_kill_rule(name):
    reason = JUDGED[name]["stated_reason"]
    assert reason and "Kill rule (S5, gates.py)" in reason


@pytest.mark.parametrize("name", sorted(JUDGED))
def test_a_kill_rule_quoted_a_number_the_gates_no_longer_use(name):
    """The kill rule is S5. The numbers in each file must be the ones ``gates.py`` runs."""
    text = JUDGED[name]["stated_reason"]
    kill = text[text.index("Kill rule (S5, gates.py)"):]
    assert f"at {gates.FUTILITY_AT} exposure sessions" in kill
    assert f"from the {gates.SAFETY_FROM}th" in kill
    assert f"fewer than {gates.INACTIVE_EXPOSURE} of {gates.INACTIVE_JUDGED} judged sessions" in kill
    assert f"at look 1 if its t is under {gates.SECOND_LOOK_T}" in kill
    assert "at look 2 if not passed" in kill and "at once on a list C fail" in kill
    assert gates.LOOK_AT == {1: 100, 2: 200}


def test_a_control_carried_a_kill_rule_or_a_stated_reason():
    for name, raw in SEEDS.items():
        if raw["status_wanted"] == "control":
            assert raw["stated_reason"] is None, name


@pytest.mark.parametrize("name", sorted(JUDGED))
def test_a_stated_reason_was_over_the_validators_limit(name):
    assert len(JUDGED[name]["stated_reason"]) <= sc.MAX_TEXT["stated_reason"]


def test_the_s5_futility_check_the_kill_rule_names_is_the_one_that_retires(tmp_path):
    """The kill rule in the seeds is not a promise the stage gates do not keep: a mean session net
    at or below zero at the 50th exposure session retires a rule (``gates.s5_check``)."""
    points = [gates.Point(session=dt.date(2026, 1, 1) + dt.timedelta(days=i),
                          judged=True, exposure=True, net=-1.0 if i % 2 else 0.5)
              for i in range(gates.FUTILITY_AT)]
    verdict = gates.s5_check(points, floor_sd=250.0)
    assert verdict.retire is True


# ------------------------------------------------------------------------- S4 directly
@pytest.mark.parametrize("name", CANDIDATES)
def test_a_candidate_copy_of_a_live_rule_did_not_say_it_enters_s4_directly(name):
    raw = SEEDS[name]
    assert raw["status_wanted"] == "candidate" and raw["origin"] == "claude"
    reason = raw["stated_reason"]
    assert "enters S4 directly, without S1-S3" in reason
    assert "S1 needs T2.5" in reason and "S2 needs T2.4" in reason
    assert "correlated" in reason


def test_a_seed_other_than_candidates_2_and_3_claimed_to_skip_s1_to_s3():
    for name, raw in SEEDS.items():
        if name not in CANDIDATES and raw["status_wanted"] != "control":
            assert "enters S4 directly" not in raw["stated_reason"], name


@pytest.mark.parametrize("name", CANDIDATES)
def test_the_stage_row_a_candidate_seed_gets_said_something_else_than_the_seed_does(name, tmp_path):
    """The stage row the nightly's gates write for a registered candidate, read back from the loop
    database, says it entered S4 without S1-S3: the same thing the seed's own reason says."""
    frozen = frozen_for_tests(tmp_path, SAME_DAY)
    rule = sc.validate_rule(SEEDS[name], frozen=frozen, dead_families=real_dead_families())
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    registered_at = dt.datetime(2026, 11, 30, 22, 0, tzinfo=dt.UTC)
    day = dt.date(2026, 12, 1)
    facts = stage_engine.RuleFacts(
        rule_id=rule.rule_id, version=1, rule_hash=rule.rule_hash, origin="claude",
        status_wanted="candidate", base=rule.base, overnight=bool(rule.data["exit"]["overnight"]),
        max_hold_minutes=int(rule.data["exit"]["max_hold_minutes"]),
        max_open_lots=int(rule.data["risk"]["max_open_lots"]), paper_setting=None,
        registered_at=registered_at)
    ctx = stage_engine.StageContext(
        session=day, cutoff=session_for(day).close + dt.timedelta(minutes=5), run_id="run-1",
        rules=[facts], trading_days=[day], list_c=lambda *_: None, resamples=300)
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        with loop_db.transaction(conn):
            stage_engine.apply_stage_gates(conn, ctx, tier="webull_chain")
        rows = stage_engine.stage_rows(conn, rule.rule_id, 1)
    finally:
        conn.close()
    assert [r[1] for r in rows] == ["S4"]
    assert "enters S4 without S1-S3" in rows[0][2]
    assert "S1 and S2 need T2.5 and T2.4" in rows[0][2]
    assert "enters S4 directly, without S1-S3" in SEEDS[name]["stated_reason"]


def test_the_operators_own_rule_and_the_open_candidates_were_seeded():
    names = set(SEEDS)
    assert not any(name.startswith("operator") for name in names)
    assert len([n for n in names if SEEDS[n]["status_wanted"] == "candidate"]) == 2
    assert all(SEEDS[n]["origin"] == "claude" and SEEDS[n]["operator_words"] is None
               for n in names)


# ----------------------------------------------------------------- signal_desk@trendhold
@pytest.mark.parametrize("name", DESK_TRENDHOLD)
def test_a_desk_trendhold_seed_tested_something_other_than_the_exit(name):
    """Each desk trend-hold rule equals its ``@base`` control in every block except the exit's
    ``on_target`` and the status: the exit is the only thing it tests."""
    raw = SEEDS[name]
    control = SEEDS[name.replace("@trendhold", "@base")]
    assert raw["status_wanted"] == "observed" and control["status_wanted"] == "control"
    for block in ("entry", "instrument", "risk"):
        assert raw[block] == control[block], block
    assert {k: v for k, v in raw["exit"].items() if k != "on_target"} == \
        {k: v for k, v in control["exit"].items() if k != "on_target"}
    assert raw["exit"]["on_target"] == "hold_while(trend5_with_position == true)"
    assert control["exit"]["on_target"] == "sell"


@pytest.mark.parametrize("name", DESK_TRENDHOLD)
def test_a_desk_trendhold_seed_was_not_replayable(name, tmp_path):
    result = sc.validate_rule(SEEDS[name], frozen=frozen_for_tests(tmp_path, SAME_DAY),
                              dead_families=real_dead_families())
    assert isinstance(result, sc.Rule), getattr(result, "reason", "")
    assert isinstance(interpret.plan_for(result), interpret.Plan)
    assert "dead families" in " ".join(result.notes), "exit tuning is a dead family: reason given"


def test_the_signal_desk_trendhold_was_one_file_or_missing():
    assert set(DESK_TRENDHOLD) <= set(SEEDS)
    bases = {SEEDS[n]["entry"]["base"] for n in DESK_TRENDHOLD}
    assert bases == {"signal_desk:momentum", "signal_desk:mean_reversion",
                     "signal_desk:macd_cross"}


# -------------------------------------------------------------------------- the note
def _note() -> str:
    return NOTES.read_text(encoding="utf-8")


def test_the_left_out_list_was_not_written_down():
    note = _note()
    left_out = note[note.index("## Left out, with the reason"):]
    for idea, reason in (("More RSI or MACD thresholds", "Dead family"),
                         ("Move caps, and a wider stop, for `long_term`", "sign flips"),
                         ("Puts-only `opening_drive`", "n = 12")):
        row = next(line for line in left_out.splitlines() if idea in line)
        assert reason in row, row


def test_the_note_listed_a_seed_that_is_not_there_or_missed_one():
    note = _note()
    named = set(re.findall(r"`([a-z_]+@[a-z0-9_]+)`", note))
    assert named <= set(SEEDS) | {"signal_desk@trendhold"}, named - set(SEEDS)
    for name in (*CANDIDATES, "opening_drive@trendhold", "macd_rsi@trendhold", *DESK_TRENDHOLD):
        assert name in note, name
    assert f"({len(SEEDS)} files)" in note, "the note counts a different number of files than the folder"


def test_the_note_did_not_say_why_candidates_4_to_7_are_not_seeded():
    note = _note()
    assert "## Not seeded, on purpose" in note
    assert "Candidate 4, the operator's own rule" in note
    assert "Candidates 5-7" in note and "S3 fills them" in note
    assert "Candidates 2 and 3 are copies of a live rule. They enter S4" in note


def test_the_note_claimed_a_finding():
    assert "Nothing in this note is a finding" in _note()


def test_the_seed_notes_counted_a_different_number_of_files_than_the_folder():
    """The table of the note sums to the folder: the groups' counts add up to the number of files, and
    the observed group says how many observed seeds there are (9 on 21 Nov 2026: 7 + the two arms)."""
    note = _note()
    observed = sum(1 for raw in SEEDS.values() if raw["status_wanted"] == "observed")
    controls = sum(1 for raw in SEEDS.values() if raw["status_wanted"] == "control")
    assert f"| Observed ({observed}) |" in note, observed
    assert f"| Controls ({controls}) |" in note, controls


def test_the_left_out_row_for_a_wider_stop_contradicted_a_seeded_arm():
    """The left-out table said a wider stop for ``long_term`` was not seeded (the sign flips across
    replay sets). On 21 Nov 2026 ``@stop25`` was seeded on the operator's word, as a hypothesis. The row
    keeps its pinned words and now says so, so the note does not contradict the folder."""
    note = _note()
    left_out = note[note.index("## Left out, with the reason"):]
    row = next(line for line in left_out.splitlines() if "Move caps, and a wider stop" in line)
    assert "sign flips" in row and "long_term@stop25" in row, row
