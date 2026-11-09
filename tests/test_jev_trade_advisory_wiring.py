"""``Shadow._ask_trade_advisory``, through the real sidecar (TRADE-ADVISORY, 8 Nov
2026).

Uses the same real ``Shadow``-over-real-``LiveGate`` rig (``tests/_jev_support.py``)
the sidecar's own tests already build, so the admission path exercised here is the
real one, not a stub. Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import httpx
import pytest
import respx
from _jev_support import KEY, build_rig
from _llm_gate_support import DECISION_URL, MON, et

from tbot.llm.jev_trade_board import BOARD_FILENAME, read_board
from tbot.llm.shadow import PassReport, Shadow
from tbot.storage import shadow as shadow_db


@pytest.fixture(autouse=True)
def _no_council(monkeypatch):
    """The nightly parameter council (a separate, unrelated feature -- see
    CLAUDE.md section 5's TRADE-LEARNING-LOOP) also runs every pass and makes
    its own unmocked network call for its free-model catalogue; these tests
    are about the trade-advisory step alone, so the council step is a no-op
    here, the same way tests/test_param_council_nightly_gate.py stubs
    ``_run_council`` for its own, unrelated reasons."""
    monkeypatch.setattr(Shadow, "_run_council", lambda self, report, now, day: None)


def write_candidate(ledger_path, *, cycle_at: dt.datetime, occ_symbol: str, signal: str,
                    right: str = "C", rank: int = 1) -> None:
    conn = sqlite3.connect(ledger_path)
    try:
        shadow_db.record_shadow_candidate(
            conn, cycle_at=cycle_at, market_date=cycle_at.date(), rank=rank,
            occ_symbol=occ_symbol, root="TSLA", right=right, strike=410.0,
            expiry=cycle_at.date() + dt.timedelta(days=12), dte=12, entry_price=1.5,
            bid=1.4, ask=1.6, mid=1.5, delta=0.3, gamma=0.01, theta=-0.05, vega=0.1,
            iv=0.5, spot=400.0, spot_source="webull_chain", signal=signal, confidence=0.6,
            hold_hours=2.0, risk_allowed=True, refusing_rule=None, quantity=1,
            resolve_after=cycle_at + dt.timedelta(hours=2))
        conn.commit()
    finally:
        conn.close()


def trade_body(verdict: str = "yes", conviction: str = "medium") -> dict:
    answers = {
        "verdict": {"type": "choice", "choice": verdict,
                   "probabilities": {"yes": 0.7, "no": 0.2, "unclear": 0.1},
                   "confidence": 0.8},
        "conviction": {"type": "choice", "choice": conviction,
                      "probabilities": {"low": 0.2, "medium": 0.6, "high": 0.2},
                      "confidence": 0.5},
    }
    return {"id": "gen-1", "provider": "TypeSafe", "model": "typesafe/jev-1.13-20260917",
            "answers": answers, "usage": {"input_tokens": 120, "output_tokens": 20,
                                          "cost": 0.000006}}


def respond_by_question(trade_verdict: str = "yes", news_word: str = "yes"):
    """A single respx responder that answers a trade-advisory request or a Jev
    news/drive request correctly, by reading which questions the body asked --
    proof the two features can share one mocked endpoint without either
    noticing the other."""
    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "verdict" in body.get("questions", {}):
            return httpx.Response(200, json=trade_body(trade_verdict))
        answers = {"higher": {"type": "choice", "choice": news_word,
                              "probabilities": {"yes": 0.7, "no": 0.2, "unclear": 0.1},
                              "confidence": 0.8}}
        return httpx.Response(200, json={
            "id": "gen-2", "model": "typesafe/jev-1.13-20260917", "answers": answers,
            "usage": {"input_tokens": 100, "output_tokens": 10, "cost": 0.000004}})
    return reply


def board(rig) -> list[dict]:
    return read_board(rig.data_dir / BOARD_FILENAME) or []


# ----------------------------------------------------------------- no credential
def test_no_credential_asks_nothing_and_writes_no_board(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0), key=None)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(side_effect=respond_by_question())
        now = et(8, 0)
        rig.shadow._ask_trade_advisory(PassReport(at=now), now)
    assert route.call_count == 0
    assert board(rig) == []
    assert not (rig.data_dir / BOARD_FILENAME).exists()


# --------------------------------------------------------------------- happy path
def test_an_answered_candidate_reaches_the_board_with_both_closed_words(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(
            side_effect=respond_by_question(trade_verdict="yes"))
        rig.shadow.run_pass()
    assert route.call_count == 1
    (entry,) = board(rig)
    assert entry["strategy"] == "opening_drive"
    assert entry["occ_symbol"] == "TSLA261120C00410000"
    assert entry["right"] == "call"
    assert entry["dte"] == 12
    assert entry["status"] == "ANSWERED"
    assert entry["verdict"] == {"choice": "yes", "confidence": 0.8}
    assert entry["conviction"] == {"choice": "medium", "confidence": 0.5}
    for forbidden in ("strike", "spot", "price", "quantity", "size", "limit"):
        assert forbidden not in entry


def test_a_review_reply_is_logged_and_never_raises_or_blocks_the_pass(tmp_path, monkeypatch):
    """A malformed reply (missing the conviction answer) is REVIEW, never a
    silent default, and the pass completes normally regardless."""
    write = write_candidate
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    write(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
         signal="macd_rsi")

    def reply(request: httpx.Request) -> httpx.Response:
        bad = trade_body()
        del bad["answers"]["conviction"]
        return httpx.Response(200, json=bad)

    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(side_effect=reply)
        report = rig.shadow.run_pass()          # must not raise
    assert report is not None
    (entry,) = board(rig)
    assert entry["status"] == "REVIEW"
    assert entry["review"] == "MISSING_ANSWER"
    assert entry["verdict"] == {"choice": None, "confidence": None}


# ------------------------------------------------------------------------ dedup
def test_the_same_candidate_is_never_asked_a_second_time_across_passes(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="long_term")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(side_effect=respond_by_question())
        rig.shadow.run_pass()
        rig.shadow.run_pass()
        rig.shadow.run_pass()
    assert route.call_count == 1
    assert len(board(rig)) == 1


def test_a_restarted_sidecar_reads_the_same_board_and_does_not_re_ask(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="strategy_space")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(side_effect=respond_by_question())
        rig.shadow.run_pass()
        rig.shadow.close()

        from tbot.llm.budget import LlmSettings
        from tbot.llm.shadow import Shadow, load_key

        key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": KEY})
        shadow2 = Shadow(data_dir=rig.data_dir, ledger_path=rig.ledger_path,
                         settings_fn=lambda: LlmSettings.from_config(rig.cfg), key=key,
                         key_problem=problem)
        assert shadow2.start() == ""
        try:
            rig.clock.set(et(8, 1))
            shadow2.run_pass()
        finally:
            shadow2.close()
    assert route.call_count == 1, "the restarted process read the board and did not re-ask"


# -------------------------------------------------------------------- per-pass cap
def test_at_most_trade_asks_per_pass_candidates_are_asked_in_one_pass(tmp_path, monkeypatch):
    from tbot.llm.shadow import TRADE_ASKS_PER_PASS

    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    strategies = ["opening_drive", "macd_rsi", "long_term", "strategy_space"]
    for i, strat in enumerate(strategies):
        write_candidate(rig.ledger_path, cycle_at=et(7, 40 + i), occ_symbol=f"TSLA2611200{i}",
                        signal=strat)
    # A fifth, later candidate for a strategy already represented above.
    write_candidate(rig.ledger_path, cycle_at=et(7, 55), occ_symbol="TSLA26112099",
                    signal="opening_drive")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(side_effect=respond_by_question())
        rig.shadow.run_pass()
        assert route.call_count == TRADE_ASKS_PER_PASS == 4
        rig.shadow.run_pass()
    assert route.call_count == 5, "the fifth candidate was asked on the next pass"


# --------------------------------------------------------- never blocks the real asks
def test_the_trade_advisory_step_never_blocks_the_real_news_view(tmp_path, monkeypatch):
    """Both features share one mocked endpoint in one pass; neither starves the
    other (CLAUDE.md section 3: the trading loop never waits on a model, and
    this is 'logged only' -- it must not even slow the real feature down to a
    refusal)."""
    from _jev_support import add_cluster

    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    sunday = MON - dt.timedelta(days=1)
    add_cluster(rig.ledger_path, "c0", confidence=0.9, recorded_at=et(20, 0, day=sunday),
               members=[("sec_edgar", "Tesla files a form", "sec.gov", et(20, 0, day=sunday))])
    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(side_effect=respond_by_question())
        report = rig.shadow.run_pass()
    assert report.answered >= 1, "the real news view was still answered this pass"
    assert len(board(rig)) == 1, "the trade-advisory board was written in the same pass"
