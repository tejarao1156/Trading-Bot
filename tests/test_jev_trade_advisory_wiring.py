"""``Shadow._ask_trade_advisory``, through the real sidecar
(TRADE-ADVISORY-PANEL, 9 Nov 2026, revising TRADE-ADVISORY, 8 Nov 2026).

Uses the same real ``Shadow``-over-real-``LiveGate`` rig (``tests/_jev_support.py``)
the sidecar's own tests already build, so the admission path exercised here
(``LiveGate.admit_council_call``) is the real one, not a stub. The panel's own
per-model HTTP leg is stubbed via ``Shadow._post_trade_panel`` -- the SAME level
``tests/test_param_council_model_fallback.py`` already stubs ``Shadow._post_council``
at, for the same reason: the wire format of one free-model chat call is covered
by ``tests/test_param_council_client.py`` (``tbot.llm.council_client.post_council``
is reused unchanged, not reimplemented, by the trade-advisory panel), so this file
is about the GATING, DEDUP and AGGREGATION wiring, not re-proving the HTTP leg.

The catalogue is seeded directly (``rig.shadow.catalog.models = [...]``) rather
than mocking OpenRouter's model-listing endpoint: ``Shadow._trade_resolve_panel``
itself (``tests/test_jev_trade_panel_resolution.py``) already proves the real
selection line (``router.candidates(now)[:TRADE_PANEL_SIZE]``) against a real
``FreeFirstRouter``; what matters here is that ``_ask_trade_advisory`` calls it
and acts on the panel it returns. Every test is named after the mistake it
prevents.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import httpx
import pytest
import respx
from _jev_support import add_cluster, build_rig, decision_answers
from _llm_gate_support import DECISION_URL, MON, decision_reply_body, et

from tbot.llm.jev_trade_board import BOARD_FILENAME, read_board
from tbot.llm.router import ModelSpec
from tbot.llm.shadow import TRADE_ASKS_PER_PASS, TRADE_PANEL_SIZE, PassReport, Shadow
from tbot.storage import shadow as shadow_db

ALPHA = ModelSpec("free/alpha:free", "openrouter")
BETA = ModelSpec("free/beta:free", "openrouter")
GAMMA = ModelSpec("free/gamma:free", "openrouter")
DELTA = ModelSpec("free/delta:free", "openrouter")
FOUR_MODELS = [ALPHA, BETA, GAMMA, DELTA]


@pytest.fixture(autouse=True)
def _no_council(monkeypatch):
    """The nightly parameter council (a separate, unrelated feature -- see
    CLAUDE.md section 5's TRADE-LEARNING-LOOP) also runs every pass; these
    tests are about the trade-advisory panel step alone, so the council step
    is a no-op here, the same way tests/test_param_council_nightly_gate.py
    stubs ``_run_council`` for its own, unrelated reasons."""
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


def fixed_panel_reply(verdict: str = "yes", conviction: str = "medium"):
    """A ``Shadow._post_trade_panel`` stand-in that answers every model the
    same way: ``(status, content)`` exactly as ``council_client.post_council``
    returns it."""
    def post(self, model, prompt, subject):
        return 200, f'{{"verdict":"{verdict}","conviction":"{conviction}"}}'
    return post


def board(rig) -> list[dict]:
    return read_board(rig.data_dir / BOARD_FILENAME) or []


def seed_catalog(rig, models=FOUR_MODELS) -> None:
    """Seeds the panel's model roster directly, and marks it freshly fetched
    (``fetched_at``) so ``ModelCatalog.refresh`` -- called every pass by
    ``_ask_trade_advisory``, exactly as ``_run_council`` already calls it --
    sees nothing due and makes no real network call. Mocking OpenRouter's
    model-listing endpoint instead was considered and rejected: this
    repository's own test harness fails a test outright the moment any real
    socket reaches outside the machine, mocked or not, so the listing call
    must never be attempted in the first place, not merely be answered by a
    stub."""
    rig.shadow.catalog.models = list(models)
    rig.shadow.catalog.fetched_at = rig.clock.now


# ----------------------------------------------------------------- no credential
def test_no_credential_asks_nothing_and_writes_no_board(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0), key=None)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    calls = {"n": 0}

    def post(self, model, prompt, subject):
        calls["n"] += 1
        return 200, '{"verdict":"yes","conviction":"medium"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    now = et(8, 0)
    rig.shadow._ask_trade_advisory(PassReport(at=now), now)
    assert calls["n"] == 0
    assert board(rig) == []
    assert not (rig.data_dir / BOARD_FILENAME).exists()


# --------------------------------------------------------------------- happy path
def test_an_answered_candidate_reaches_the_board_with_every_panel_members_own_words(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    monkeypatch.setattr(Shadow, "_post_trade_panel", fixed_panel_reply("yes", "medium"))
    rig.shadow.run_pass()
    (entry,) = board(rig)
    assert entry["strategy"] == "opening_drive"
    assert entry["occ_symbol"] == "TSLA261120C00410000"
    assert entry["right"] == "call"
    assert entry["dte"] == 12
    assert entry["panel_size"] == TRADE_PANEL_SIZE == 4
    assert entry["answered"] == 4
    assert entry["aggregate_verdict"] == "FAVORABLE"            # unanimous yes
    assert len(entry["panel"]) == 4
    for member in entry["panel"]:
        assert member["verdict"] == "yes"
        assert member["conviction"] == "medium"
        assert member["model"] in {m.model_id for m in FOUR_MODELS}
    for forbidden in ("strike", "spot", "price", "quantity", "size", "limit", "confidence"):
        assert forbidden not in entry


def test_a_split_panel_is_logged_honestly_and_never_raises_or_blocks_the_pass(
        tmp_path, monkeypatch):
    """Two models say yes, two say no: NO_MAJORITY, never silently read as
    agreement either way, and the pass completes normally regardless."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="macd_rsi")

    def post(self, model, prompt, subject):
        word = "yes" if model.model_id in {"free/alpha:free", "free/beta:free"} else "no"
        return 200, f'{{"verdict":"{word}","conviction":"low"}}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    report = rig.shadow.run_pass()                 # must not raise
    assert report is not None
    (entry,) = board(rig)
    assert entry["aggregate_verdict"] == "NO_MAJORITY"
    assert entry["answered"] == 4


def test_a_malformed_reply_from_one_model_is_review_for_that_model_only(tmp_path, monkeypatch):
    """A malformed reply from one model never raises and never spoils the
    others' own answers -- never a silent default of any kind."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="long_term")

    def post(self, model, prompt, subject):
        if model.model_id == "free/alpha:free":
            return 200, "not json at all"
        return 200, '{"verdict":"yes","conviction":"high"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    rig.shadow.run_pass()
    (entry,) = board(rig)
    assert entry["answered"] == 4                  # a bad reply still counts as answered
    by_model = {m["model"]: m for m in entry["panel"]}
    assert by_model["free/alpha:free"]["verdict"] is None
    assert by_model["free/alpha:free"]["conviction"] is None
    assert by_model["free/beta:free"]["verdict"] == "yes"
    assert entry["aggregate_verdict"] == "FAVORABLE"      # 3 of 4 clean yes: still a majority


def test_a_silent_model_does_not_count_as_answered(tmp_path, monkeypatch):
    """A model that never replies (status 0, the council_client convention
    for a transport failure or a refused admission) is not "answered" at all
    -- distinct from a reply that merely parsed badly."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig, [ALPHA, BETA])                # exactly MIN_PANEL_ANSWERED

    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="strategy_space")

    def post(self, model, prompt, subject):
        if model.model_id == "free/alpha:free":
            return 0, ""
        return 200, '{"verdict":"yes","conviction":"medium"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    rig.shadow.run_pass()
    (entry,) = board(rig)
    assert entry["answered"] == 1                   # only beta answered at all
    assert entry["aggregate_verdict"] == "INSUFFICIENT_PANEL"


def test_no_usable_free_model_logs_an_error_and_writes_no_board(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig, [])          # catalogue freshly fetched, but empty tonight
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    calls = {"n": 0}
    monkeypatch.setattr(Shadow, "_post_trade_panel",
                        lambda self, m, p, s: (calls.__setitem__("n", calls["n"] + 1)
                                               or (200, '{"verdict":"yes","conviction":"low"}')))
    report = rig.shadow.run_pass()
    assert calls["n"] == 0
    assert board(rig) == []
    assert any("no usable free model" in e for e in report.errors)


# ------------------------------------------------------------------------ dedup
def test_the_same_candidate_is_never_asked_a_second_time_across_passes(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="long_term")
    calls = {"n": 0}

    def post(self, model, prompt, subject):
        calls["n"] += 1
        return 200, '{"verdict":"yes","conviction":"medium"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    rig.shadow.run_pass()
    rig.shadow.run_pass()
    rig.shadow.run_pass()
    assert calls["n"] == TRADE_PANEL_SIZE           # asked once, to each of the 4 panel models
    assert len(board(rig)) == 1


def test_a_restarted_sidecar_reads_the_same_board_and_does_not_re_ask(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="strategy_space")
    calls = {"n": 0}

    def post(self, model, prompt, subject):
        calls["n"] += 1
        return 200, '{"verdict":"yes","conviction":"medium"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    rig.shadow.run_pass()
    rig.shadow.close()

    from tbot.llm.budget import LlmSettings
    from tbot.llm.shadow import Shadow as ShadowCls
    from tbot.llm.shadow import load_key

    key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": "or-test-shadow-key-"
                                     "1234567890abcdef"})
    shadow2 = ShadowCls(data_dir=rig.data_dir, ledger_path=rig.ledger_path,
                        settings_fn=lambda: LlmSettings.from_config(rig.cfg), key=key,
                        key_problem=problem)
    assert shadow2.start() == ""
    try:
        rig.clock.set(et(8, 1))
        shadow2.run_pass()
    finally:
        shadow2.close()
    assert calls["n"] == TRADE_PANEL_SIZE, "the restarted process read the board and did not re-ask"


# -------------------------------------------------------------------- per-pass cap
def test_at_most_trade_asks_per_pass_candidates_are_asked_in_one_pass(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    strategies = ["opening_drive", "macd_rsi", "long_term", "strategy_space"]
    for i, strat in enumerate(strategies):
        write_candidate(rig.ledger_path, cycle_at=et(7, 40 + i), occ_symbol=f"TSLA2611200{i}",
                        signal=strat)
    # A fifth, later candidate for a strategy already represented above.
    write_candidate(rig.ledger_path, cycle_at=et(7, 55), occ_symbol="TSLA26112099",
                    signal="opening_drive")
    calls = {"n": 0}

    def post(self, model, prompt, subject):
        calls["n"] += 1
        return 200, '{"verdict":"yes","conviction":"medium"}'

    monkeypatch.setattr(Shadow, "_post_trade_panel", post)
    rig.shadow.run_pass()
    assert calls["n"] == TRADE_ASKS_PER_PASS * TRADE_PANEL_SIZE == 16
    assert len(board(rig)) == TRADE_ASKS_PER_PASS == 4
    rig.shadow.run_pass()
    assert len(board(rig)) == 5, "the fifth candidate was asked on the next pass"


# --------------------------------------------------------- never blocks the real asks
def test_the_trade_advisory_panel_never_blocks_the_real_news_view(tmp_path, monkeypatch):
    """The real pinned-model news view goes through DecisionClient/DECISION_URL;
    the trade-advisory panel goes through a stubbed _post_trade_panel -- two
    genuinely separate wire paths that must not block each other in one pass
    (CLAUDE.md section 3: the trading loop never waits on a model, and this
    is 'logged only' -- it must not even slow the real feature down to a
    refusal)."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed_catalog(rig)
    write_candidate(rig.ledger_path, cycle_at=et(7, 50), occ_symbol="TSLA261120C00410000",
                    signal="opening_drive")
    sunday = MON - dt.timedelta(days=1)
    add_cluster(rig.ledger_path, "c0", confidence=0.9, recorded_at=et(20, 0, day=sunday),
               members=[("sec_edgar", "Tesla files a form", "sec.gov", et(20, 0, day=sunday))])
    monkeypatch.setattr(Shadow, "_post_trade_panel", fixed_panel_reply("yes", "medium"))
    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(return_value=httpx.Response(
            200, json=decision_reply_body(answers=decision_answers("yes"))))
        report = rig.shadow.run_pass()
    assert report.answered >= 1, "the real news view was still answered this pass"
    assert len(board(rig)) == 1, "the trade-advisory board was written in the same pass"
