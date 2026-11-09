"""The council's decision rule: panel size, objection thresholds, and a parse
failure that must never read as agreement.
"""
from __future__ import annotations

from tbot.llm.param_council import (
    HIGHER_STAKES_STRATEGIES,
    MIN_PANEL_ANSWERED,
    AggregateVerdict,
    Category,
    ParamCouncilAnswer,
    Severity,
    Verdict,
    aggregate,
    objection_threshold_for,
    parse_reply,
)

NO_OBJ = ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE, Severity.NONE)
OBJ = ParamCouncilAnswer(Verdict.OBJECTS, Category.SAMPLE_TOO_THIN, Severity.MEDIUM, "thin")
UNCLEAR = ParamCouncilAnswer(Verdict.UNCLEAR, Category.NONE, Severity.NONE)
REVIEW = ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE, "malformed")


def _panel(*answers: ParamCouncilAnswer) -> list[tuple[str, ParamCouncilAnswer]]:
    return [(f"model-{i}", a) for i, a in enumerate(answers)]


# ------------------------------------------------------------- panel floor
def test_fewer_than_two_answering_models_is_insufficient_panel_never_no_objection():
    assert MIN_PANEL_ANSWERED == 2
    for panel in ([], _panel(NO_OBJ)):
        result = aggregate("macd_rsi", panel)
        assert result is AggregateVerdict.INSUFFICIENT_PANEL
        assert result is not AggregateVerdict.NO_OBJECTION


def test_two_answering_models_is_enough_to_leave_insufficient_panel():
    result = aggregate("macd_rsi", _panel(NO_OBJ, NO_OBJ))
    assert result is AggregateVerdict.NO_OBJECTION


# -------------------------------------------------------- objection threshold
def test_one_objection_for_an_ordinary_strategy_is_no_objection_it_needs_two():
    assert "macd_rsi" not in HIGHER_STAKES_STRATEGIES
    assert objection_threshold_for("macd_rsi") == 2
    panel = _panel(OBJ, NO_OBJ, NO_OBJ)       # one objector, three answered
    assert aggregate("macd_rsi", panel) is AggregateVerdict.NO_OBJECTION


def test_one_objection_for_long_term_is_objects_it_needs_only_one():
    assert "long_term" in HIGHER_STAKES_STRATEGIES
    assert objection_threshold_for("long_term") == 1
    panel = _panel(OBJ, NO_OBJ, NO_OBJ)
    assert aggregate("long_term", panel) is AggregateVerdict.OBJECTS


def test_two_objections_for_an_ordinary_strategy_is_objects():
    panel = _panel(OBJ, OBJ, NO_OBJ)
    assert aggregate("macd_rsi", panel) is AggregateVerdict.OBJECTS


def test_an_objection_whose_category_is_none_never_counts():
    """A model that claims OBJECTS but NONE for category is unreadable as a
    concrete objection; it must not silently move the panel toward OBJECTS."""
    hollow = ParamCouncilAnswer(Verdict.OBJECTS, Category.NONE, Severity.NONE, "")
    panel = _panel(hollow, hollow, NO_OBJ)
    assert aggregate("long_term", panel) is AggregateVerdict.NO_OBJECTION


def test_unclear_and_review_never_count_as_an_objection_or_as_agreement():
    panel = _panel(UNCLEAR, REVIEW, NO_OBJ)
    # Three answered (the floor is met), none is a concrete OBJECTS -> no objection.
    assert aggregate("long_term", panel) is AggregateVerdict.NO_OBJECTION


# --------------------------------------------------------------- parse_reply
def test_a_clean_reply_parses_to_its_own_verdict():
    answer = parse_reply({"verdict": "OBJECTS", "category": "DIRECTION_QUESTIONABLE",
                          "severity": "HIGH", "reason": "trend reversed last week"})
    assert answer.verdict is Verdict.OBJECTS
    assert answer.category is Category.DIRECTION_QUESTIONABLE
    assert answer.severity is Severity.HIGH


def test_a_missing_field_parses_to_review_never_no_objection():
    answer = parse_reply({"verdict": "NO_OBJECTION", "category": "NONE"})  # no severity
    assert answer.verdict is Verdict.REVIEW
    assert answer.verdict is not Verdict.NO_OBJECTION


def test_an_unrecognised_enum_value_parses_to_review():
    answer = parse_reply({"verdict": "MAYBE", "category": "NONE", "severity": "NONE"})
    assert answer.verdict is Verdict.REVIEW


def test_a_non_dict_reply_parses_to_review():
    for bad in (None, "no", 3, ["verdict"], "NO_OBJECTION"):
        answer = parse_reply(bad)
        assert answer.verdict is Verdict.REVIEW


def test_a_model_claiming_review_as_its_own_verdict_is_still_review():
    """REVIEW is this module's own marker for "could not be read", not a verdict
    a panellist may claim; a model that writes it is read exactly like a model
    that wrote something unrecognised."""
    answer = parse_reply({"verdict": "REVIEW", "category": "NONE", "severity": "NONE"})
    assert answer.verdict is Verdict.REVIEW


def test_reason_is_capped_and_never_raises_on_a_long_string():
    answer = parse_reply({"verdict": "NO_OBJECTION", "category": "NONE", "severity": "NONE",
                          "reason": "x" * 1000})
    assert len(answer.reason) == 160
