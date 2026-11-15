"""The five-question council build (8 Nov 2026): one call per model, five
closed-form checks, only the first ever feeds the aggregate verdict.

Covers what ``tests/test_param_council_aggregate.py`` (question 1's own decision
rule), ``tests/test_param_council_cannot_originate_a_value.py`` (the structural
"no numeric field" scan) and ``tests/test_param_council_board_is_plain_values.py``
(the board's own plain-JSON contract) do not: schema validation for each of the
four NEW questions, proof that none of them can ever move
:class:`~tbot.llm.param_council.AggregateVerdict`, that the whole five-question
reply still travels in ONE call per model, and that all five answers persist
through the board file and survive a simulated restart.
"""
from __future__ import annotations

import datetime as dt
import json

from tbot.llm.param_council import (
    AggregateVerdict,
    Category,
    Confidence,
    ConflictAnswer,
    ConflictCheck,
    EvidenceAnswer,
    EvidenceStrength,
    MagnitudeAnswer,
    MagnitudeCheck,
    OverfitAnswer,
    OverfitRisk,
    ParamCouncilAnswer,
    Severity,
    Verdict,
    aggregate,
    build_prompt,
    parse_reply,
    related_settings_for,
)
from tbot.llm.param_council_board import council_entry, read_board, write_board

NOW = dt.datetime(2026, 11, 9, 20, 0, tzinfo=dt.UTC)

CLEAN_REPLY = {
    "verdict": "NO_OBJECTION", "category": "NONE", "severity": "NONE", "reason": "",
    "evidence_strength": "BORDERLINE", "evidence_confidence": "MEDIUM",
    "evidence_reason": "cleared the floor by a handful of trades",
    "overfit_risk": "POSSIBLE_OVERFIT", "overfit_confidence": "LOW",
    "overfit_reason": "most of the gain is inside one short stretch",
    "conflict_check": "NO_CONFLICT_SEEN", "conflict_confidence": "HIGH",
    "conflict_reason": "no interaction with the other dials listed",
    "magnitude_check": "PROPORTIONATE", "magnitude_confidence": "MEDIUM",
    "magnitude_reason": "the nudge is small relative to the range",
}


# --------------------------------------------------------- schema validation
def test_a_clean_reply_parses_all_four_new_questions():
    answer = parse_reply(CLEAN_REPLY)
    assert answer.evidence == EvidenceAnswer(EvidenceStrength.BORDERLINE, Confidence.MEDIUM,
                                             "cleared the floor by a handful of trades")
    assert answer.overfit == OverfitAnswer(OverfitRisk.POSSIBLE_OVERFIT, Confidence.LOW,
                                           "most of the gain is inside one short stretch")
    assert answer.conflict == ConflictAnswer(ConflictCheck.NO_CONFLICT_SEEN, Confidence.HIGH,
                                             "no interaction with the other dials listed")
    assert answer.magnitude == MagnitudeAnswer(MagnitudeCheck.PROPORTIONATE, Confidence.MEDIUM,
                                               "the nudge is small relative to the range")


def test_a_missing_evidence_choice_falls_back_to_unclear_but_keeps_a_real_reason():
    """A missing/unreadable ``choice`` still falls back to UNCLEAR, but a
    ``reason`` the model DID supply is kept, not overwritten with the generic
    "missing or unrecognised field" message -- that generic message is only
    for when there is no real reason to keep either (see the next test)."""
    payload = dict(CLEAN_REPLY)
    del payload["evidence_strength"]
    answer = parse_reply(payload)
    assert answer.evidence.choice is EvidenceStrength.UNCLEAR
    assert answer.evidence.confidence is Confidence.LOW
    assert answer.evidence.reason == "cleared the floor by a handful of trades"
    # The other three questions, and question 1, are unaffected by this one
    # question's own missing field -- each is parsed independently.
    assert answer.verdict is Verdict.NO_OBJECTION
    assert answer.overfit.choice is OverfitRisk.POSSIBLE_OVERFIT


def test_a_missing_evidence_choice_and_reason_together_gets_the_generic_fallback_text():
    payload = dict(CLEAN_REPLY)
    del payload["evidence_strength"]
    del payload["evidence_reason"]
    answer = parse_reply(payload)
    assert answer.evidence.choice is EvidenceStrength.UNCLEAR
    assert "missing or unrecognised" in answer.evidence.reason


def test_an_unrecognised_overfit_enum_value_falls_back_to_unclear():
    payload = dict(CLEAN_REPLY, overfit_risk="MAYBE")
    answer = parse_reply(payload)
    assert answer.overfit.choice is OverfitRisk.UNCLEAR
    assert answer.overfit.confidence is Confidence.LOW


def test_a_missing_conflict_confidence_falls_back_to_unclear_low():
    payload = dict(CLEAN_REPLY)
    del payload["conflict_confidence"]
    answer = parse_reply(payload)
    assert answer.conflict.choice is ConflictCheck.UNCLEAR
    assert answer.conflict.confidence is Confidence.LOW


def test_a_non_string_magnitude_reason_is_dropped_not_raised():
    payload = dict(CLEAN_REPLY, magnitude_reason=12345)
    answer = parse_reply(payload)
    assert answer.magnitude.choice is MagnitudeCheck.PROPORTIONATE   # the choice still parsed
    assert answer.magnitude.reason == ""                            # the bad reason is dropped


def test_a_non_dict_reply_defaults_every_one_of_the_five_questions_to_unclear_or_review():
    answer = parse_reply("not a json object")
    assert answer.verdict is Verdict.REVIEW
    assert answer.evidence.choice is EvidenceStrength.UNCLEAR
    assert answer.overfit.choice is OverfitRisk.UNCLEAR
    assert answer.conflict.choice is ConflictCheck.UNCLEAR
    assert answer.magnitude.choice is MagnitudeCheck.UNCLEAR


def test_each_new_reason_is_capped_at_160_characters():
    payload = dict(CLEAN_REPLY, evidence_reason="x" * 1000, overfit_reason="y" * 1000,
                   conflict_reason="z" * 1000, magnitude_reason="w" * 1000)
    answer = parse_reply(payload)
    assert len(answer.evidence.reason) == 160
    assert len(answer.overfit.reason) == 160
    assert len(answer.conflict.reason) == 160
    assert len(answer.magnitude.reason) == 160


# -------------------------------------------- the four new questions never vote
def _answers_with(evidence, overfit, conflict, magnitude, *,
                  verdict=Verdict.NO_OBJECTION, category=Category.NONE) -> ParamCouncilAnswer:
    return ParamCouncilAnswer(verdict, category, Severity.NONE if verdict is Verdict.NO_OBJECTION
                              else Severity.HIGH, "", evidence=evidence, overfit=overfit,
                              conflict=conflict, magnitude=magnitude)


def test_aggregate_is_identical_however_the_four_informational_answers_differ():
    """Two panels that agree perfectly on question 1 (every model
    NO_OBJECTION) but disagree on every one of questions 2-5 -- including a
    model that found POSSIBLE_OVERFIT/POSSIBLE_CONFLICT/TOO_AGGRESSIVE on every
    one of the other three -- must still produce the identical
    AggregateVerdict: NO_OBJECTION on both, never swayed into OBJECTS by a
    question that is not question 1. (This is the behavioural half of the
    "never votes" guarantee; :func:`test_aggregate_source_never_names_the_four_
    informational_fields` below is the structural half, and the mutation test
    recorded in this task's own report broke THIS function by folding
    ``overfit`` into the objection count and watched this behavioural test
    catch it, alongside the structural one.)
    """
    worried = _answers_with(
        EvidenceAnswer(EvidenceStrength.WEAK, Confidence.HIGH, "thin"),
        OverfitAnswer(OverfitRisk.POSSIBLE_OVERFIT, Confidence.HIGH, "one stretch"),
        ConflictAnswer(ConflictCheck.POSSIBLE_CONFLICT, Confidence.HIGH, "conflicts"),
        MagnitudeAnswer(MagnitudeCheck.TOO_AGGRESSIVE, Confidence.HIGH, "too big"))
    relaxed = _answers_with(
        EvidenceAnswer(EvidenceStrength.STRONG, Confidence.LOW, "fine"),
        OverfitAnswer(OverfitRisk.LOOKS_DURABLE, Confidence.LOW, "fine"),
        ConflictAnswer(ConflictCheck.NO_CONFLICT_SEEN, Confidence.LOW, "fine"),
        MagnitudeAnswer(MagnitudeCheck.PROPORTIONATE, Confidence.LOW, "fine"))
    no_obj = ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE, Severity.NONE)
    panel_a = [("m1", worried), ("m2", no_obj), ("m3", no_obj)]
    panel_b = [("m1", relaxed), ("m2", no_obj), ("m3", no_obj)]
    # "long_term" has an objection threshold of 1 (HIGHER_STAKES_STRATEGIES), so a
    # single model's informational answer is enough to flip the result if it
    # were ever (wrongly) folded into the objection count -- the strictest
    # strategy this repository has for catching exactly that mistake.
    assert aggregate("long_term", panel_a) == AggregateVerdict.NO_OBJECTION
    assert aggregate("long_term", panel_a) == aggregate("long_term", panel_b)
    assert aggregate("macd_rsi", panel_a) == aggregate("macd_rsi", panel_b)


def test_aggregate_source_never_names_the_four_informational_fields():
    """A read of :func:`aggregate`'s own EXECUTABLE body (its AST, never its
    docstring prose -- which freely talks ABOUT these four fields to explain
    what the function does NOT do): the structural half of the "never votes"
    claim. An ``ast.Attribute`` access is the only way compiled code could ever
    read ``answer.evidence``/``.overfit``/``.conflict``/``.magnitude``."""
    import ast
    import inspect

    from tbot.llm import param_council

    tree = ast.parse(inspect.getsource(param_council.aggregate))
    banned = {"evidence", "overfit", "conflict", "magnitude"}
    offenders = {node.attr for node in ast.walk(tree)
                if isinstance(node, ast.Attribute) and node.attr in banned}
    assert not offenders, f"aggregate() reads {offenders}"


# ------------------------------------------------------------- the one prompt
def test_build_prompt_asks_all_five_questions_in_sixteen_keys():
    prompt = build_prompt("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0,
                          trading_days_spanned=12, independent_n=24,
                          related_settings=related_settings_for("macd_rsi", "macd_rsi_rsi_low"))
    assert prompt is not None
    for key in ("verdict", "category", "severity", "reason", "evidence_strength",
               "evidence_confidence", "evidence_reason", "overfit_risk",
               "overfit_confidence", "overfit_reason", "conflict_check",
               "conflict_confidence", "conflict_reason", "magnitude_check",
               "magnitude_confidence", "magnitude_reason"):
        assert f'"{key}"' in prompt, key
    assert "12 distinct trading day(s)" in prompt
    assert "24 independent trade(s)" in prompt
    assert "macd_rsi_max_fires_per_day" in prompt      # related_settings_for's own output


def test_build_prompt_reads_unavailable_context_honestly_not_as_zero():
    """CLAUDE.md section 2: unknown is not zero. ``None`` must read as "not
    available", never as a silent 0."""
    prompt = build_prompt("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0)
    assert prompt is not None
    assert "not available for this review" in prompt
    assert "not available" in prompt
    assert "none listed for this strategy" in prompt
    assert "0 distinct" not in prompt


def test_related_settings_for_never_includes_the_key_under_review():
    names = related_settings_for("long_term", "long_term_max_cost_per_contract")
    assert "long_term_max_cost_per_contract" not in names


# --------------------------------------------------------------- one call only
def test_the_five_question_prompt_is_still_one_prompt_one_call_per_model():
    """There is exactly one ``build_prompt``/``_post_council`` call per model per
    proposal in :mod:`tbot.llm.shadow` -- this test proves the STATIC half (the
    call site), since :mod:`tests.test_param_council_model_fallback` already
    proves the dynamic half (the panel's own call counts match its own size,
    never doubled)."""
    import inspect

    from tbot.llm import shadow

    source = inspect.getsource(shadow.Shadow._council_ask_panel)
    assert source.count("build_prompt(") == 1
    assert source.count("self._post_council(") == 1


# --------------------------------------------- round-trip through the board file
def test_all_five_answers_persist_through_the_board_file_and_survive_a_restart(tmp_path):
    answer = parse_reply(CLEAN_REPLY)
    entry = council_entry(
        review_id="macd_rsi/macd_rsi_rsi_low/2026-11-09", strategy="macd_rsi",
        key="macd_rsi_rsi_low", current_value=30.0, proposed_value=25.0,
        proposed_at=NOW, verdict=AggregateVerdict.NO_OBJECTION, panel_asked=3,
        all_answers=[("free/alpha:free", answer)], reviewed_at=NOW)
    board_path = tmp_path / "llm_council_board.json"
    write_board(board_path, [entry], now=NOW)

    # A "restart": nothing held in memory, a fresh read straight off disk.
    reloaded = read_board(board_path)
    assert reloaded is not None
    row = reloaded[0]["all_answers"][0]
    assert row["evidence_strength"] == "BORDERLINE"
    assert row["evidence_confidence"] == "MEDIUM"
    assert row["evidence_reason"] == "cleared the floor by a handful of trades"
    assert row["overfit_risk"] == "POSSIBLE_OVERFIT"
    assert row["overfit_confidence"] == "LOW"
    assert row["conflict_check"] == "NO_CONFLICT_SEEN"
    assert row["conflict_confidence"] == "HIGH"
    assert row["magnitude_check"] == "PROPORTIONATE"
    assert row["magnitude_confidence"] == "MEDIUM"
    # And a second restart (re-reading the same file again) is identical --
    # nothing here is written lazily or regenerated on read.
    assert read_board(board_path) == reloaded


def test_the_llm_council_api_endpoint_passes_all_five_answers_through_unchanged(tmp_path):
    """``GET /api/llm_council`` (``src/tbot/web/api.py``) reads
    ``llm_council_board.json`` and sanitises each entry through
    ``_llm_council_entry``/``_llm_council_people``; neither allowlists field
    names on a per-model answer, so the four new questions reach the response
    with no code change needed there -- this test is the proof, not an
    assumption. Calls the payload builder directly (never a full HTTP round
    trip) to keep this file inside the council's own scope."""
    from tbot.web.api import DashboardState, _llm_council_payload

    answer = parse_reply(CLEAN_REPLY)
    entry = council_entry(
        review_id="macd_rsi/macd_rsi_rsi_low/2026-11-09", strategy="macd_rsi",
        key="macd_rsi_rsi_low", current_value=30.0, proposed_value=25.0,
        proposed_at=NOW, verdict=AggregateVerdict.NO_OBJECTION, panel_asked=1,
        all_answers=[("free/alpha:free", answer)], reviewed_at=NOW)
    board_path = tmp_path / "llm_council_board.json"
    write_board(board_path, [entry], now=NOW)

    state = DashboardState(config={"data_dir": str(tmp_path)})
    payload = _llm_council_payload(state, NOW)
    assert payload["available"] is True
    row = payload["entries"][0]["all_answers"][0]
    assert row["evidence_strength"] == "BORDERLINE"
    assert row["overfit_risk"] == "POSSIBLE_OVERFIT"
    assert row["conflict_check"] == "NO_CONFLICT_SEEN"
    assert row["magnitude_check"] == "PROPORTIONATE"
    assert row["magnitude_reason"] == "the nudge is small relative to the range"


def test_the_board_entry_round_trips_through_raw_json_too():
    answer = parse_reply(CLEAN_REPLY)
    entry = council_entry(
        review_id="long_term/long_term_stop_fraction/2026-11-09", strategy="long_term",
        key="long_term_stop_fraction", current_value=0.20, proposed_value=0.25,
        proposed_at=NOW, verdict=AggregateVerdict.NO_OBJECTION, panel_asked=2,
        all_answers=[("a:free", answer), ("b:free", answer)], reviewed_at=NOW)
    round_tripped = json.loads(json.dumps(entry))
    assert round_tripped == entry
    assert round_tripped["all_answers"][0]["evidence_strength"] == "BORDERLINE"
    assert round_tripped["all_answers"][1]["magnitude_reason"] == (
        "the nudge is small relative to the range")
