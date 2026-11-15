"""DAILY-REVIEW-CONFIDENCE-COUNT (10 Nov 2026), named after the mistake: the daily review
told its panel "opening_drive evaluated no candidates at all today" on a day the drive's own
confidence gate refused ~100 checks.

The confidence-refusal counterfactual rows (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026) carry their
own signal, ``opening_drive_confidence_refused``, with ``risk_allowed`` false. Keeping them out
of the funnel's graded counts (``FUNNEL_SIGNAL_TAGS``), ``tier_promotion`` and the parameter
tuner is CORRECT and stays. What was missing is a SEPARATE, labelled count for the panel's own
context. These tests hold both halves: the count is there and reaches both prompts, and the
funnel's own counts and tags did not move.

The refusal rows are written by the REAL writer (``record_confidence_refusal``).
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from _jev_support import build_rig

from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.learning import shadow as shadow_loop
from tbot.learning import tier_promotion
from tbot.llm import shadow as llm_shadow
from tbot.llm.daily_review import build_funnel_prompt
from tbot.llm.daily_review_discussion import build_discussion_prompt
from tbot.llm.daily_review_inputs import (
    CONFIDENCE_REFUSAL_SIGNAL_TAGS,
    FUNNEL_SIGNAL_TAGS,
    ReviewInputsDoor,
)
from tbot.llm.jev_inputs import Unreadable
from tbot.llm.router import ModelSpec
from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 11, 9)                       # a Monday, a full session
REFUSED_FROM = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)
REFUSALS = 37
AFTER_CLOSE = dt.datetime(2026, 11, 9, 16, 30, tzinfo=ET)


def _quote(strike: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA261113C00{int(strike * 1000):06d}", root="TSLA",
        expiry=dt.date(2026, 11, 13), right="C", strike=strike, bid=1.0, ask=1.1,
        bid_size=10.0, ask_size=10.0, last=1.05, volume=321.0, open_interest=4567.0,
        iv=0.5, delta=0.4, gamma=0.02, theta=-0.05, vega=0.1)


def _confidence_refusals(path, n: int) -> None:
    conn = connect(path)
    migrate(conn)
    config = load_config(env={})
    try:
        for i in range(n):
            batch = shadow_loop.stage_confidence_refusal(
                _quote(400.0 + i), price_of=lambda q: SimpleNamespace(price=1.05),
                cycle_at=REFUSED_FROM + dt.timedelta(minutes=i), confidence=0.40,
                act_threshold=0.55, earned_reason="unproven", drive_meta={}, spot=400.0,
                spot_source="t")
            assert shadow_loop.record_confidence_refusal(conn, batch, config=config) == 1
    finally:
        conn.close()


@pytest.fixture()
def refused_day(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    _confidence_refusals(path, REFUSALS)
    return path


# ------------------------------------------------------------------------------ the input
def test_the_inputs_carry_a_refused_by_confidence_count_apart_from_the_funnel(refused_day):
    door = ReviewInputsDoor(refused_day)

    assert door.confidence_refusals(DAY, "opening_drive") == REFUSALS
    funnel = door.funnel(DAY, "opening_drive")
    assert (funnel.candidates_seen, funnel.risk_passed, funnel.top_refusing_rule) == (
        0, 0, None), "a confidence refusal was added to the funnel's own graded counts"
    assert door.shadow_fires(DAY, "opening_drive") == []
    assert door.confidence_refusals(DAY + dt.timedelta(days=1), "opening_drive") == 0


def test_a_strategy_with_no_confidence_recorder_has_no_count_not_a_zero(refused_day):
    door = ReviewInputsDoor(refused_day)
    for strategy in ("macd_rsi", "long_term", "strategy_space"):
        assert door.confidence_refusals(DAY, strategy) is None, strategy


def test_an_unreadable_ledger_is_unreadable_not_zero(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    path.write_bytes(b"not a database" * 100)
    assert isinstance(ReviewInputsDoor(path).confidence_refusals(DAY, "opening_drive"),
                      Unreadable)


def test_the_grading_tags_did_not_move_and_the_new_tag_mirrors_the_writer():
    """Context, never a grading signal: the funnel's tags still equal what
    ``tier_promotion`` grades, and the confidence tag is the writer's own constant.

    CONSOLE-RELIABILITY (13 Nov 2026): ``FUNNEL_SIGNAL_TAGS`` now also carries a 4th
    key, ``signal_desk`` (a tuple of its own 10 tags, not a single string like these
    3) -- this test's own original scope was always these three; signal_desk's own
    correctness is held, deliberately separately, by
    ``tests/test_signal_desk_funnel_covers_all_ten_tags.py``'s own parity test.
    """
    original_three = {"opening_drive", "macd_rsi", "long_term"}
    assert {s: (tag,) for s, tag in FUNNEL_SIGNAL_TAGS.items() if s in original_three} == {
        s: tier_promotion.STRATEGY_TAGS[s] for s in original_three}
    assert shadow_db.CONFIDENCE_REFUSAL_SIGNAL not in FUNNEL_SIGNAL_TAGS.values()
    assert CONFIDENCE_REFUSAL_SIGNAL_TAGS == {
        "opening_drive": shadow_db.CONFIDENCE_REFUSAL_SIGNAL}


# ------------------------------------------------------------------------------ the prompts
def test_the_discussion_said_no_candidates_on_a_day_the_gate_refused_them():
    prompt = build_discussion_prompt("opening_drive", DAY.isoformat(), trades=(), fires=(),
                                     refused_by_confidence=REFUSALS)
    assert "evaluated no candidates at all today" not in prompt
    assert f"confidence gate refused at least {REFUSALS} check(s)" in prompt
    assert "not part of the candidates above" in prompt


def test_the_discussion_is_unchanged_for_a_strategy_with_no_such_count():
    before = build_discussion_prompt("macd_rsi", DAY.isoformat(), trades=(), fires=())
    assert build_discussion_prompt("macd_rsi", DAY.isoformat(), trades=(), fires=(),
                                   refused_by_confidence=None) == before
    assert "confidence gate" not in before
    for not_a_count in (True, -1, 2.5, "37"):
        assert build_discussion_prompt("macd_rsi", DAY.isoformat(), trades=(), fires=(),
                                       refused_by_confidence=not_a_count) == before


def test_the_funnel_question_carries_the_count_on_its_own_labelled_line():
    plain = build_funnel_prompt("opening_drive", 0, 0, 0, None)
    told = build_funnel_prompt("opening_drive", 0, 0, 0, None,
                               refused_by_confidence=REFUSALS)
    assert "confidence gate" not in plain
    assert "Candidates the strategy looked at today: 0" in told, "the graded count moved"
    [line] = [x for x in told.splitlines() if "confidence gate" in x]
    assert line.endswith(f": {REFUSALS}") and "not counted above" in line
    assert "$" not in told
    for bad in (True, -1, 2.5):
        assert build_funnel_prompt("opening_drive", 0, 0, 0, None,
                                   refused_by_confidence=bad) is None


# -------------------------------------------------------------------- end to end, the wiring
class _OneModelRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [ModelSpec("free/alpha:free", "openrouter", supports_json=True)]


def test_the_count_reaches_both_prompts_the_daily_review_sends(tmp_path, monkeypatch):
    """Writer (the real recorder) -> reader (the door) -> the two prompts the panel is sent,
    through the real ``Shadow._run_daily_review``; only the network is replaced."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    _confidence_refusals(rig.ledger_path, REFUSALS)
    sent: list[tuple[str, str, str]] = []

    def capture(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        sent.append((strategy, question, prompt))
        return [], (0, 0, 0)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", capture)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _OneModelRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    rig.shadow._run_daily_review(report, AFTER_CLOSE, DAY)

    by = {(s, q): p for s, q, p in sent}
    funnel = by[("opening_drive", "funnel_too_strict")]
    # MULTI-ROUND-DISCUSSION (9 Nov 2026): the discussion question is tagged per round
    # (f"discussion_r{round_number}"), never a bare "discussion" -- this fixture's
    # capture() returns no answers, so run_discussion_rounds stops at round 1.
    discussion = by[("opening_drive", "discussion_r1")]
    assert any(line.endswith(f": {REFUSALS}") for line in funnel.splitlines()
               if "confidence gate" in line), funnel
    assert f"refused at least {REFUSALS} check(s)" in discussion
    assert "evaluated no candidates at all today" not in discussion
    for question in ("funnel_too_strict", "discussion_r1"):
        assert "confidence gate" not in by[("macd_rsi", question)], question
