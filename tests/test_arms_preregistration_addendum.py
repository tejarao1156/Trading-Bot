"""``docs/research/arms-preregistration-2026-11-21.md`` against the code it describes (L3-2).

The addendum pre-registers three more shadow arms of the nightly learning loop (T21 to T23). The 18 Nov
note and its test stay as they are (21 arms, m = 20); this file reads the addendum the same way
``tests/test_arms_preregistration_note.py`` reads the note: every machine-exact object is run through
``schema.validate_rule``. An arm called "expressible" must validate; an arm called a "code task" must be
refused, so a claim goes stale loudly the day the vocabulary changes.

Mistakes these tests are named after: a family size that no longer matched the list; a sentence that
the code denies ("a result never moves an arm up": ``gates.slot_order`` ranks by p); a dead-family
conflict left unsaid; the replay that cannot test an arm's own stated benefit called a test of it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tbot.shadow_learning.rules import schema
from tbot.shadow_learning.rules.research import gates
from tbot.shadow_learning.rules.store import MAX_CANDIDATES, MAX_OBSERVED

ROOT = Path(__file__).resolve().parent.parent
NOTE_18 = ROOT / "docs" / "research" / "arms-preregistration-2026-11-18.md"
ADDENDUM = ROOT / "docs" / "research" / "arms-preregistration-2026-11-21.md"
SEED = ROOT / "rules" / "seed"
FENCE = re.compile(r"```json\n(.*?)\n```", re.S)
FAMILY_18_NOV = 20
"""T1 to T20: the 18 Nov note's family (``test_arms_preregistration_note.py`` pins it)."""


def _text() -> str:
    return ADDENDUM.read_text(encoding="utf-8")


def _arms() -> list[dict]:
    out: list[dict] = []
    for match in FENCE.finditer(_text()):
        out.extend(json.loads(match.group(1)))
    return out


def _draft(arm: dict) -> dict:
    raw = json.loads((SEED / f"{arm['base_file']}.json").read_text(encoding="utf-8"))
    raw["rule_id"] = arm["rule_id"]
    raw["status_wanted"] = arm["status"]
    raw["hypothesis"] = "a pre-registered shadow arm"
    raw["stated_reason"] = "pre-registered shadow arm (arms-preregistration-2026-11-21)"
    for path, value in arm["set"].items():
        *parents, leaf = path.split(".")
        node = raw
        for key in parents:
            node = node[key]
        node[leaf] = value
    return raw


def test_the_addendum_held_no_machine_exact_fields():
    arms = _arms()
    assert [a["trial"] for a in arms] == ["T21", "T22", "T23"]
    assert [a["rule_id"] for a in arms] == ["long_term@stop25", "long_term@dte21",
                                            "long_term@floor_ride"]
    assert all(a["status"] == "observed" for a in arms), "an arm waits for a slot (S3)"


@pytest.mark.parametrize("arm", [a for a in _arms() if a["validates"]], ids=lambda a: a["rule_id"])
def test_an_arm_the_addendum_calls_expressible_was_refused_by_the_validator(arm):
    out = schema.validate_rule(_draft(arm))
    assert not isinstance(out, schema.Refusal), getattr(out, "reasons", None)


@pytest.mark.parametrize("arm", [a for a in _arms() if not a["validates"]], ids=lambda a: a["rule_id"])
def test_an_arm_the_addendum_calls_a_code_task_was_accepted_by_the_validator(arm):
    out = schema.validate_rule(_draft(arm))
    assert isinstance(out, schema.Refusal), (
        f"{arm['rule_id']} now validates: the addendum's 'validates' field and its code-task cell are stale")


def test_the_family_the_addendum_counted_was_not_the_family_it_listed():
    arms = _arms()
    m = FAMILY_18_NOV + len(arms)
    text = _text()
    assert m == 23
    assert "**m = 23**" in text
    # M4b of the 22 Nov review: one "**m = 23**" in the section-1 table satisfied the line above while the
    # section-4 sentence said another size. EVERY bold family size in the file must be the family's.
    stated = [int(n) for n in re.findall(r"\*\*m = (\d+)\*\*", text)]
    assert len(stated) >= 2 and set(stated) == {m}, stated
    assert f"0.05 / {m} = **{0.05 / m:.5f}**" in text
    assert "m can only grow" in text
    assert "does not set, replace or bind the loop's S6 level" in text
    assert round(gates.stats.S6_ALPHA_ONE_SIDED, 5) == 0.00357 and "0.05/14 = 0.00357" in text


def test_the_addendum_amended_a_note_whose_family_size_it_did_not_name():
    """The 18 Nov note keeps ``**m = 20**``; the addendum says it supersedes that size for every
    arm of both notes."""
    assert "**m = 20**" in NOTE_18.read_text(encoding="utf-8")
    assert "supersedes the family size of the 18 Nov note" in _text()


def test_a_pre_registration_repeated_the_slot_claim_the_code_denies():
    """``gates.slot_order`` puts an observed rule with 30 exposure sessions ahead by its S6 p, so a
    result DOES move an arm up. The 18 Nov note says the opposite; the addendum must not."""
    text = _text()
    assert "never moves an arm up" not in text
    assert "gates.slot_order" in text and "a result does move an arm up" in text
    assert gates.SAFETY_FROM == 30


def test_the_dead_family_conflict_was_not_said():
    text = _text()
    assert "exit_tuning_on_current_entries" in text
    assert "at most two exit arms" in text and "Half B" in text
    assert "has not passed" in text


def test_the_replay_was_called_a_test_of_the_dte21_benefit():
    text = _text()
    assert "cannot credit" in text and "immediate fills" in text
    assert "not testable by the loop" in text
    assert "not 'target 21'" in text


def test_the_slot_arithmetic_was_not_the_codes():
    text = _text()
    assert MAX_OBSERVED == 20 and MAX_CANDIDATES == 7 and gates.JUDGEMENT_CAP == 14
    assert "8 + 7 + 3 = 18 of 20" in text
    assert "registers nothing" in text


def test_the_pre_registration_registered_an_arm():
    text = _text()
    assert "registers nothing" in text and "the operator registers" in text
    assert "no `paper_setting`" in text


def test_the_trial_count_the_addendum_gave_was_not_three_more_than_the_registry():
    text = _text()
    assert "94 to 97" in text and "not a second trial" in text
