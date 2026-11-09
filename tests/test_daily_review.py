"""``tbot.llm.daily_review``: the question shape, the prompts and the aggregation --
pure logic, no network, no database.
"""
from __future__ import annotations

import dataclasses

import pytest

from tbot.agents.schemas import YesNo
from tbot.llm.daily_review import (
    FEW_TRADES_THRESHOLD,
    MIN_PANEL_ANSWERED,
    FunnelCheck,
    ReviewQuestion,
    TooStrictAnswer,
    aggregate_too_strict,
    aggregate_trades,
    build_funnel_prompt,
    build_trades_prompt,
    parse_too_strict_reply,
    questions_for,
    too_strict_threshold_for,
)
from tbot.llm.param_council import AggregateVerdict, Category, ParamCouncilAnswer, Severity, Verdict


# --------------------------------------------------------------- questions_for
def test_zero_trades_asks_only_the_funnel_question():
    assert questions_for(0) == {ReviewQuestion.FUNNEL_TOO_STRICT}


def test_one_trade_asks_both_questions():
    assert questions_for(1) == {ReviewQuestion.TRADES_REASONABLE, ReviewQuestion.FUNNEL_TOO_STRICT}


def test_two_trades_asks_both_questions():
    """The operator's own example ("why did it do just one or two trades") -- two
    trades is still "few" enough to also ask about the funnel, not just one."""
    assert questions_for(2) == {ReviewQuestion.TRADES_REASONABLE, ReviewQuestion.FUNNEL_TOO_STRICT}


def test_three_or_more_trades_asks_only_the_trades_question():
    assert questions_for(3) == {ReviewQuestion.TRADES_REASONABLE}
    assert questions_for(5) == {ReviewQuestion.TRADES_REASONABLE}


def test_a_negative_trade_count_is_refused():
    with pytest.raises(ValueError):
        questions_for(-1)


def test_the_few_trades_threshold_is_two():
    """Pinned so a silent change to the threshold is caught by name, not just by the
    branch tests above."""
    assert FEW_TRADES_THRESHOLD == 2


# -------------------------------------------------------- parse_too_strict_reply
def test_a_clean_yes_parses():
    answer = parse_too_strict_reply({"verdict": "yes", "reason": "few candidates passed"})
    assert answer == TooStrictAnswer(YesNo.YES, "few candidates passed")


def test_a_clean_no_parses():
    answer = parse_too_strict_reply({"verdict": "no", "reason": "plenty passed"})
    assert answer.verdict is YesNo.NO


def test_a_clean_unclear_parses():
    answer = parse_too_strict_reply({"verdict": "unclear", "reason": ""})
    assert answer.verdict is YesNo.UNCLEAR


@pytest.mark.parametrize("payload", [
    None, "not a dict", [], {},
    {"verdict": "maybe"}, {"verdict": 1}, {"verdict": "YES"},   # wrong case: not a YesNo value
])
def test_a_malformed_reply_does_not_count_as_answered(payload):
    """Never folded into a fourth YesNo value (that enum's own docstring forbids
    reading a parser bug as a considered 'unclear') -- it is simply None."""
    assert parse_too_strict_reply(payload) is None


def test_a_reason_over_the_cap_is_truncated_not_refused():
    answer = parse_too_strict_reply({"verdict": "yes", "reason": "x" * 500})
    assert answer is not None
    assert len(answer.reason) == 160


# ------------------------------------------------------------- aggregate_too_strict
def test_fewer_than_the_panel_floor_is_insufficient():
    answers = [("m1", TooStrictAnswer(YesNo.YES, ""))]
    assert aggregate_too_strict("macd_rsi", answers) is FunnelCheck.INSUFFICIENT_PANEL
    assert len(answers) < MIN_PANEL_ANSWERED


def test_a_majority_of_yes_is_too_strict():
    answers = [("m1", TooStrictAnswer(YesNo.YES, "")), ("m2", TooStrictAnswer(YesNo.YES, ""))]
    assert aggregate_too_strict("macd_rsi", answers) is FunnelCheck.TOO_STRICT


def test_a_majority_of_no_is_not_too_strict():
    answers = [("m1", TooStrictAnswer(YesNo.NO, "")), ("m2", TooStrictAnswer(YesNo.NO, ""))]
    assert aggregate_too_strict("macd_rsi", answers) is FunnelCheck.NOT_TOO_STRICT


def test_long_term_needs_only_one_yes_the_higher_stakes_threshold():
    assert too_strict_threshold_for("long_term") == 1
    assert too_strict_threshold_for("macd_rsi") == 2
    answers = [("m1", TooStrictAnswer(YesNo.YES, "")), ("m2", TooStrictAnswer(YesNo.NO, ""))]
    assert aggregate_too_strict("long_term", answers) is FunnelCheck.TOO_STRICT
    assert aggregate_too_strict("macd_rsi", answers) is FunnelCheck.NOT_TOO_STRICT


# ----------------------------------------------------------- reused council types
def test_aggregate_trades_is_the_councils_own_function_unmodified():
    """Question 1 reuses tbot.llm.param_council.aggregate directly -- not a copy."""
    answers = [("m1", ParamCouncilAnswer(Verdict.OBJECTS, Category.DIRECTION_QUESTIONABLE,
                                        Severity.MEDIUM)),
              ("m2", ParamCouncilAnswer(Verdict.OBJECTS, Category.DIRECTION_QUESTIONABLE,
                                        Severity.MEDIUM))]
    assert aggregate_trades("opening_drive", answers) is AggregateVerdict.OBJECTS


def test_too_strict_answer_has_no_numeric_field():
    """Mirrors tests/test_param_council_cannot_originate_a_value.py's own check."""
    sample = TooStrictAnswer(YesNo.YES, "example")
    fields = dataclasses.fields(sample)
    assert fields
    for f in fields:
        value = getattr(sample, f.name)
        assert not isinstance(value, bool), f.name
        assert not isinstance(value, (int, float, complex)), f.name


# --------------------------------------------------------------------- prompts
def test_build_trades_prompt_carries_no_dollar_sign():
    prompt = build_trades_prompt("opening_drive", 3, "moderate", "net_negative")
    assert prompt is not None
    assert "$" not in prompt


def test_build_funnel_prompt_carries_no_dollar_sign():
    prompt = build_funnel_prompt("macd_rsi", 0, 42, 5, "R6")
    assert prompt is not None
    assert "$" not in prompt


def test_build_trades_prompt_refuses_zero_trades():
    assert build_trades_prompt("opening_drive", 0, "flat", "unknown") is None


def test_build_funnel_prompt_refuses_more_passed_than_seen():
    assert build_funnel_prompt("macd_rsi", 0, 5, 42, None) is None


def test_build_trades_prompt_refuses_a_bad_strategy_name():
    assert build_trades_prompt("Opening Drive!", 3, "flat", "unknown") is None
