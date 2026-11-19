"""``docs/research/arms-preregistration-2026-11-18.md`` against the code it describes.

The note says which arms today's rule format can state ("Code: yes") and which it cannot ("Code:
no"). A claim like that goes stale the day the vocabulary changes, so it is read back here: every
object of its section 5.4 is run through ``schema.validate_rule``. The first group must be accepted,
the second must be refused. The dead-family list is not passed: its file is git-ignored, so a clean
export does not hold it.

Mistakes these tests are named after: a rule id with a capital (the validator refuses it, and the
first draft of the note used ``long_term@ratchet_R``); a floor or a cap in the note that the code
does not hold; an arm called "not expressible" that the vocabulary had since learned to say.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tbot.research.metrics import MIN_SAMPLE
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.shadow_learning.rules import schema, stats
from tbot.shadow_learning.rules.research import gates
from tbot.shadow_learning.rules.store import MAX_CANDIDATES, MAX_OBSERVED

ROOT = Path(__file__).resolve().parent.parent
NOTE = ROOT / "docs" / "research" / "arms-preregistration-2026-11-18.md"
SEED = ROOT / "rules" / "seed"
FENCE = re.compile(r"```json\n(.*?)\n```", re.S)
RULE_ID = re.compile(r"^[a-z0-9][a-z0-9_@-]{0,63}$")


def _text() -> str:
    return NOTE.read_text(encoding="utf-8")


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
    raw["stated_reason"] = "pre-registered shadow arm (arms-preregistration-2026-11-18)"
    for path, value in arm["set"].items():
        *parents, leaf = path.split(".")
        node = raw
        for key in parents:
            node = node[key]
        node[leaf] = value
    return raw


def test_the_note_held_no_machine_exact_fields():
    arms = _arms()
    assert len(arms) == 21                      # A0 and the 20 trials
    assert sum(1 for a in arms if a["validates"]) == 12
    assert sum(1 for a in arms if not a["validates"]) == 9


@pytest.mark.parametrize("arm", [a for a in _arms() if a["validates"]],
                         ids=lambda a: a["rule_id"])
def test_an_arm_the_note_calls_expressible_was_refused_by_the_validator(arm):
    out = schema.validate_rule(_draft(arm))
    assert not isinstance(out, schema.Refusal), getattr(out, "reasons", None)


@pytest.mark.parametrize("arm", [a for a in _arms() if not a["validates"]],
                         ids=lambda a: a["rule_id"])
def test_an_arm_the_note_calls_a_code_task_was_accepted_by_the_validator(arm):
    out = schema.validate_rule(_draft(arm))
    assert isinstance(out, schema.Refusal), (
        f"{arm['rule_id']} now validates: the note's section 5.4b and its 'Code: no' cell are stale")


def test_a_rule_id_with_a_capital_was_written_into_the_note():
    ids = [a["rule_id"] for a in _arms()]
    assert len(ids) == len(set(ids))
    assert all(RULE_ID.match(i) for i in ids), [i for i in ids if not RULE_ID.match(i)]
    assert "long_term@ratchet_r" in ids and "long_term@ratchet_R" not in ids


def test_the_family_the_note_counted_was_not_the_family_it_listed():
    trials = [a["trial"] for a in _arms() if a["trial"]]
    assert sorted(trials, key=lambda t: int(t[1:])) == [f"T{i}" for i in range(1, 21)]
    text = _text()
    assert "**m = 20**" in text and "0.05 / 20 = **0.0025**" in text
    assert next(a for a in _arms() if not a["trial"])["status"] == "observed"     # A0 is no trial


def test_a_floor_or_a_cap_in_the_note_was_not_the_codes():
    text = _text()
    assert MIN_SAMPLE == 30 and MIN_TRADING_DAYS == 15
    assert "**30 independent trips AND 15 judged sessions with exposure**" in text
    assert MAX_CANDIDATES == 7 and MAX_OBSERVED == 20 and gates.JUDGEMENT_CAP == 14
    assert "7 candidates at a time and 20 observed" in text
    assert "At most 14 judgements by any route to 31 Dec 2027" in text
    assert stats.CS_MIN_OBSERVATIONS == 30 and stats.CS_ALPHA_TOTAL == 0.025
    assert gates.LOOK_AT == {1: 100, 2: 200}
    assert "100 and 200 exposure sessions" in text


def test_the_holm_family_was_read_as_the_s6_level():
    """The note's first threshold (0.0025) is not the loop's S6 level (0.05/14), and says so."""
    assert round(stats.S6_ALPHA_ONE_SIDED, 5) == 0.00357
    text = _text()
    assert "0.05/14 = 0.00357" in text
    assert "does not set, replace or bind the loop's S6 level" in text


def test_the_plus_five_unit_was_called_stricter_than_the_briefs():
    text = _text()
    assert "looser" in text and "stricter reading" not in text
    assert "so the session reading is stricter" not in text
    assert "$1.67 a trip" in text


def test_a_proposal_was_called_a_decision():
    text = _text()
    assert "is plan decision L-D7" in text and "It is proposed. It is not agreed" in text


def test_the_entry_arms_were_said_to_keep_the_controls_entries():
    text = _text()
    assert "same entries as the control" not in text.lower()
    assert "An entry arm **changes entries**" in text


def test_the_replay_was_promised_for_the_evening_the_session_was_not_final():
    """A session is replayed only from 06:15 ET of the next trading day (``nightly.py``): the
    19 Nov session is replayed on the evening of Fri 20 Nov at the earliest, never on the 19th."""
    text = _text()
    assert "evening of Fri 20 Nov" in text and "not final until 06:15 on the 20th" in text
    assert "evening of Mon 23 Nov" in text


def test_the_note_cited_briefs_a_reader_of_the_commit_cannot_open():
    text = _text()
    assert "The briefs this note cites are not in this commit" in text
    assert len(re.findall(r"`[0-9a-f]{64}`", text)) == 5
