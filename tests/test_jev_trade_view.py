"""The trade-advisory view: closed questions only, redacted/rounded state only,
no field anywhere for a price, a size or a contract.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

import pytest

from tbot.agents.schemas import Conviction, YesNo
from tbot.learning.reading_prior import tradeable_field_names
from tbot.llm.decision import VOCABULARY, Choice
from tbot.llm.hours import Use
from tbot.llm.jev_trade_view import (
    CONVICTION_KEY,
    VERDICT_KEY,
    TradeCandidateIn,
    build_request,
    build_state,
    call_key_for,
    confidence_pct_for,
    conviction_question,
    moneyness_bp_for,
    subject_for,
    verdict_question,
)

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


# ------------------------------------------------------------------- the request
def test_build_request_is_well_formed_and_idempotent_on_the_same_subject():
    subject = "trade|opening_drive|TSLA261120C00410000|2026-11-08T10:00:00-05:00"
    state = build_state(TradeCandidateIn("opening_drive", "C", 12, 73, 250))
    request = build_request(subject, state)
    assert set(request.questions) == {VERDICT_KEY, CONVICTION_KEY}
    assert request.use is Use.DRIVE
    assert request.model.model_id == "typesafe/jev-1.13-20260917"
    # Deterministic: the same subject always yields the same call key, so a
    # restart that tries it again is refused ALREADY_ASKED rather than resent.
    assert call_key_for(subject) == build_request(subject, state).call_key


def test_different_subjects_never_collide_on_a_call_key():
    a = subject_for("opening_drive", "TSLA261120C00410000",
                    dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    b = subject_for("macd_rsi", "TSLA261120C00410000",
                    dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    assert a != b
    assert call_key_for(a) != call_key_for(b)
