"""The board echoes a reviewed proposal's values verbatim, and a later, different
proposal correctly reads an old verdict as stale (not yet reviewed).

``matches_reviewed_proposal`` is the one comparison helper; CLAUDE.md's own
instruction (repeated in ``tbot.llm.param_council_board``'s module docstring) is
that the sandbox-testing module -- a different, parallel group's build -- needs
an equivalent check before it ever treats a stored council verdict as still
current. This file is also where that documentation is proven true: the helper
is exercised the way a caller outside this package would have to use it (by its
public, JSON-plain inputs), not by reaching into any private state.
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.param_council import AggregateVerdict, Category, ParamCouncilAnswer, Severity, Verdict
from tbot.llm.param_council_board import council_entry, matches_reviewed_proposal

NOW = dt.datetime(2026, 11, 9, 20, 0, tzinfo=dt.UTC)
ANSWERS = [("a:free", ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE, Severity.NONE)),
          ("b:free", ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE, Severity.NONE))]


def _entry(current_value: float, proposed_value: float) -> dict:
    return council_entry(
        review_id="opening_drive/opening_drive_move_threshold/2026-11-09",
        strategy="opening_drive", key="opening_drive_move_threshold",
        current_value=current_value, proposed_value=proposed_value, proposed_at=NOW,
        verdict=AggregateVerdict.NO_OBJECTION, panel_asked=4, all_answers=ANSWERS,
        reviewed_at=NOW)


def test_current_value_and_proposed_value_are_echoed_verbatim():
    entry = _entry(0.0005, 0.0007)
    assert entry["current_value"] == 0.0005
    assert entry["proposed_value"] == 0.0007


def test_an_unchanged_proposal_matches_its_own_prior_review():
    entry = _entry(0.0005, 0.0007)
    assert matches_reviewed_proposal(entry, current_value=0.0005, proposed_value=0.0007)


def test_a_later_different_proposed_value_is_stale_not_yet_reviewed():
    entry = _entry(0.0005, 0.0007)
    # The tuner proposed something else on a later night: the old verdict must
    # never be read as covering it.
    assert not matches_reviewed_proposal(entry, current_value=0.0005, proposed_value=0.0009)


def test_a_later_different_current_value_is_also_stale():
    """The setting itself moved (an operator or another process changed it)
    between reviews; the baseline the panel reasoned about is gone."""
    entry = _entry(0.0005, 0.0007)
    assert not matches_reviewed_proposal(entry, current_value=0.0006, proposed_value=0.0007)


def test_a_malformed_entry_is_read_as_stale_never_as_reviewed():
    for bad in ({}, {"current_value": "not a number", "proposed_value": 0.0007},
               {"proposed_value": 0.0007}, None, "not a dict"):
        assert not matches_reviewed_proposal(bad, current_value=0.0005, proposed_value=0.0007)
