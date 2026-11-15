"""The trade-advisory panel view: closed questions only, redacted/rounded state
only, no field anywhere for a price, a size or a contract, and an honest
aggregation rule across more than one model's answer.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

import pytest

from tbot.agents.schemas import Conviction, YesNo
from tbot.learning.reading_prior import tradeable_field_names
from tbot.llm.decision import VOCABULARY, Choice
from tbot.llm.jev_trade_view import (
    CONVICTION_KEY,
    VERDICT_KEY,
    PanelAnswer,
    PanelVerdict,
    TradeCandidateIn,
    aggregate_panel,
    build_panel_prompt,
    build_state,
    confidence_pct_for,
    conviction_question,
    moneyness_bp_for,
    panel_call_key_for,
    parse_panel_reply,
    subject_for,
    verdict_question,
)
from tbot.llm.param_council import MIN_PANEL_ANSWERED

ET = dt.timezone(dt.timedelta(hours=-5))


# --------------------------------------------------------------- the model boundary
def test_the_candidate_type_carries_no_price_size_limit_or_contract():
    """Introspects the dataclass fields, the same way
    tests/test_param_council_cannot_originate_a_value.py checks ParamCouncilAnswer
    and tests/test_jev_view.py checks JevAnswer -- never by trusting a docstring."""
    assert tradeable_field_names(TradeCandidateIn) == ()
    names = {f.name for f in dataclasses.fields(TradeCandidateIn)}
    assert names == {"strategy", "right", "dte", "confidence_pct", "moneyness_bp"}
    assert "occ_symbol" not in names
    assert "quantity" not in names


def test_the_panel_answer_type_carries_no_price_size_limit_or_contract():
    assert tradeable_field_names(PanelAnswer) == ()
    names = {f.name for f in dataclasses.fields(PanelAnswer)}
    assert names == {"verdict", "conviction"}


def test_both_questions_use_only_the_closed_vocabulary():
    verdict = verdict_question()
    conviction = conviction_question()
    assert isinstance(verdict, Choice) and isinstance(conviction, Choice)
    assert set(verdict.options) == {YesNo.YES.value, YesNo.NO.value, YesNo.UNCLEAR.value}
    assert set(conviction.options) == {Conviction.LOW.value, Conviction.MEDIUM.value,
                                       Conviction.HIGH.value}
    assert set(verdict.options) <= VOCABULARY
    assert set(conviction.options) <= VOCABULARY


def test_an_option_outside_the_closed_vocabulary_is_rejected():
    """Schema validation: a closed choice is accepted; a free-form word is not --
    the same structural guarantee DecisionClient already enforces, proven again
    at this module's own boundary rather than assumed."""
    with pytest.raises(ValueError):
        Choice("does this look profitable", {"profitable": "x", "unprofitable": "y"})


# -------------------------------------------------------------------- redaction
def test_build_state_carries_only_the_four_known_fields_and_nothing_numeric_unbounded():
    candidate = TradeCandidateIn(strategy="opening_drive", right="C", dte=12,
                                 confidence_pct=73, moneyness_bp=250)
    state = build_state(candidate)
    doc = json.loads(state)
    assert set(doc) <= {"strategy", "right", "dte", "confidence_pct", "moneyness_bp"}
    assert doc["strategy"] == "opening_drive"
    assert doc["right"] == "call"
    assert doc["dte"] == 12
    assert doc["confidence_pct"] == 73
    assert doc["moneyness_bp"] == 250
    for forbidden in ("strike", "spot", "price", "occ_symbol", "quantity", "size", "limit"):
        assert forbidden not in doc


def test_build_state_omits_unknown_fields_rather_than_inventing_zero():
    candidate = TradeCandidateIn(strategy="long_term", right="P", dte=None,
                                 confidence_pct=None, moneyness_bp=None)
    doc = json.loads(build_state(candidate))
    assert doc == {"strategy": "long_term", "right": "put"}


def test_confidence_pct_for_rounds_clamps_and_preserves_unknown():
    assert confidence_pct_for(0.734) == 73
    assert confidence_pct_for(0.0) == 0
    assert confidence_pct_for(1.0) == 100
    assert confidence_pct_for(1.5) == 100          # clamped, never over 100
    assert confidence_pct_for(-0.3) == 0            # clamped, never negative
    assert confidence_pct_for(None) is None
    assert confidence_pct_for(float("nan")) is None
    assert confidence_pct_for(True) is None         # bool is not a confidence


def test_moneyness_bp_for_signs_otm_positive_and_itm_negative():
    # A call struck above spot is OTM: positive.
    assert moneyness_bp_for("C", 410.0, 400.0) == 250
    # A call struck below spot is ITM: negative.
    assert moneyness_bp_for("C", 390.0, 400.0) == -250
    # A put struck above spot is ITM: negative.
    assert moneyness_bp_for("P", 410.0, 400.0) == -250
    # A put struck below spot is OTM: positive.
    assert moneyness_bp_for("P", 390.0, 400.0) == 250


def test_moneyness_bp_for_is_none_when_either_input_is_missing_or_not_positive():
    assert moneyness_bp_for("C", None, 400.0) is None
    assert moneyness_bp_for("C", 410.0, None) is None
    assert moneyness_bp_for("C", 0.0, 400.0) is None
    assert moneyness_bp_for("C", 410.0, -1.0) is None
    assert moneyness_bp_for("C", float("nan"), 400.0) is None


# -------------------------------------------------------------------- the panel prompt
def test_build_panel_prompt_is_deterministic_and_carries_only_known_fields():
    candidate = TradeCandidateIn(strategy="opening_drive", right="C", dte=12,
                                 confidence_pct=73, moneyness_bp=250)
    prompt_a = build_panel_prompt(candidate)
    prompt_b = build_panel_prompt(candidate)
    assert prompt_a == prompt_b                     # same candidate, same prompt
    assert '"strategy":"opening_drive"' in prompt_a
    # The prompt's own instruction text legitimately NAMES "strike"/"spot" once,
    # to tell the model none is present (mirroring verdict_question()'s own
    # "there is no price, size, contract or account figure" sentence) -- what
    # must never appear is an actual VALUE for one, which build_state's own
    # tests already cover. occ_symbol/quantity are never mentioned at all.
    for forbidden in ("occ_symbol", "quantity"):
        assert forbidden not in prompt_a


def test_build_panel_prompt_names_the_two_closed_questions_and_their_words():
    candidate = TradeCandidateIn(strategy="macd_rsi", right="P", dte=5,
                                 confidence_pct=60, moneyness_bp=-100)
    prompt = build_panel_prompt(candidate)
    assert f'"{VERDICT_KEY}"' in prompt
    assert f'"{CONVICTION_KEY}"' in prompt
    for word in (YesNo.YES.value, YesNo.NO.value, YesNo.UNCLEAR.value):
        assert word in prompt
    for word in (Conviction.LOW.value, Conviction.MEDIUM.value, Conviction.HIGH.value):
        assert word in prompt


def test_different_candidates_produce_different_prompts():
    a = build_panel_prompt(TradeCandidateIn("opening_drive", "C", 12, 73, 250))
    b = build_panel_prompt(TradeCandidateIn("long_term", "P", 20, 40, -50))
    assert a != b


# ------------------------------------------------------------------ parsing a reply
def test_parse_panel_reply_reads_both_closed_words():
    answer = parse_panel_reply({"verdict": "yes", "conviction": "high"})
    assert answer.verdict is YesNo.YES
    assert answer.conviction is Conviction.HIGH


def test_parse_panel_reply_is_none_per_field_never_a_guess():
    assert parse_panel_reply({}) == PanelAnswer(None, None)
    assert parse_panel_reply({"verdict": "yes"}) == PanelAnswer(YesNo.YES, None)
    assert parse_panel_reply({"conviction": "low"}) == PanelAnswer(None, Conviction.LOW)
    assert parse_panel_reply({"verdict": "maybe", "conviction": "low"}) == (
        PanelAnswer(None, Conviction.LOW))
    assert parse_panel_reply("not a mapping") == PanelAnswer(None, None)
    assert parse_panel_reply(None) == PanelAnswer(None, None)
    assert parse_panel_reply([1, 2, 3]) == PanelAnswer(None, None)


def test_parse_panel_reply_never_accepts_review_as_a_models_own_word():
    """YesNo/Conviction have no REVIEW member; a model cannot claim one."""
    assert parse_panel_reply({"verdict": "review"}).verdict is None
    assert parse_panel_reply({"conviction": "none"}).conviction is None


# -------------------------------------------------------------------- aggregation
def test_aggregate_panel_is_insufficient_below_the_min_panel_answered():
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH))]
    assert len(answers) < MIN_PANEL_ANSWERED
    assert aggregate_panel(answers) is PanelVerdict.INSUFFICIENT_PANEL
    assert aggregate_panel([]) is PanelVerdict.INSUFFICIENT_PANEL


def test_aggregate_panel_unanimous_yes_is_favorable():
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.YES, Conviction.MEDIUM)),
              ("m3", PanelAnswer(YesNo.YES, Conviction.LOW))]
    assert aggregate_panel(answers) is PanelVerdict.FAVORABLE


def test_aggregate_panel_unanimous_no_is_unfavorable():
    answers = [("m1", PanelAnswer(YesNo.NO, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.NO, Conviction.MEDIUM))]
    assert aggregate_panel(answers) is PanelVerdict.UNFAVORABLE


def test_aggregate_panel_strict_majority_of_four_is_favorable():
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.YES, Conviction.MEDIUM)),
              ("m3", PanelAnswer(YesNo.YES, Conviction.LOW)),
              ("m4", PanelAnswer(YesNo.NO, Conviction.LOW))]
    assert aggregate_panel(answers) is PanelVerdict.FAVORABLE


def test_aggregate_panel_two_two_split_of_four_is_no_majority():
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.YES, Conviction.MEDIUM)),
              ("m3", PanelAnswer(YesNo.NO, Conviction.LOW)),
              ("m4", PanelAnswer(YesNo.NO, Conviction.LOW))]
    assert aggregate_panel(answers) is PanelVerdict.NO_MAJORITY


def test_aggregate_panel_plurality_short_of_majority_is_no_majority():
    """Two YES, one NO, one UNCLEAR of four answered: YES has a plurality but
    not a strict majority (2 of 4 is not more than half)."""
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.YES, Conviction.MEDIUM)),
              ("m3", PanelAnswer(YesNo.NO, Conviction.LOW)),
              ("m4", PanelAnswer(YesNo.UNCLEAR, Conviction.LOW))]
    assert aggregate_panel(answers) is PanelVerdict.NO_MAJORITY


def test_aggregate_panel_all_unclear_or_unparseable_is_no_majority_not_insufficient():
    answers = [("m1", PanelAnswer(YesNo.UNCLEAR, Conviction.LOW)),
              ("m2", PanelAnswer(None, None))]
    assert len(answers) >= MIN_PANEL_ANSWERED
    assert aggregate_panel(answers) is PanelVerdict.NO_MAJORITY


def test_aggregate_panel_an_unparseable_verdict_dilutes_but_never_wins_a_side():
    """Two of three say YES, one is unparseable: still a strict majority (2 of
    3), so FAVORABLE -- the unparseable answer neither helps nor hurts."""
    answers = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
              ("m2", PanelAnswer(YesNo.YES, Conviction.MEDIUM)),
              ("m3", PanelAnswer(None, Conviction.LOW))]
    assert aggregate_panel(answers) is PanelVerdict.FAVORABLE


def test_conviction_is_never_an_input_to_aggregate_panel():
    """The aggregation rule reads only verdict; a model's own conviction word
    is shown per-model on the board, never folded into one number here."""
    low_conviction = [("m1", PanelAnswer(YesNo.YES, Conviction.LOW)),
                      ("m2", PanelAnswer(YesNo.YES, Conviction.LOW))]
    high_conviction = [("m1", PanelAnswer(YesNo.YES, Conviction.HIGH)),
                       ("m2", PanelAnswer(YesNo.YES, Conviction.HIGH))]
    assert aggregate_panel(low_conviction) == aggregate_panel(high_conviction)


# ------------------------------------------------------------------ call keys
def test_panel_call_key_for_differs_by_subject_and_by_model():
    a = subject_for("opening_drive", "TSLA261120C00410000",
                    dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    b = subject_for("macd_rsi", "TSLA261120C00410000",
                    dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    assert a != b
    assert panel_call_key_for(a, "free/alpha:free") != panel_call_key_for(b, "free/alpha:free")
    # Same candidate, different models: different keys too, so a restart that
    # re-derives the panel never collides one model's key with another's.
    assert (panel_call_key_for(a, "free/alpha:free")
           != panel_call_key_for(a, "free/beta:free"))


def test_panel_call_key_for_is_deterministic():
    subject = "trade|opening_drive|TSLA261120C00410000|2026-11-08T10:00:00-05:00"
    assert panel_call_key_for(subject, "free/alpha:free") == panel_call_key_for(
        subject, "free/alpha:free")
