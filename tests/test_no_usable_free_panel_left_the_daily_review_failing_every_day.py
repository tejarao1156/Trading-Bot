"""DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026), named after the mistake.

The once-a-day LLM review failed every day from 9 Nov 2026 with
``NoUsableDailyReviewPanel`` ("no usable free model tonight"). The paid fallback the
operator approved on 9 Nov (DAILY-REVIEW-GAPS: ``tbot.llm.daily_review_paid_spend``,
``Shadow._post_daily_review_paid``) already existed and was tested -- but it lived INSIDE
``Shadow._ask_review_panel``, which only runs once the free panel is non-empty and has
answered nothing. ``Shadow._run_daily_review`` raised before any question was asked
whenever the free router offered no model at all, so the fallback was never reached on
exactly the night it was built for.

Confirmed in the sidecar log and the free-tier quota ledger on this host (read-only): the
free-tier allowance is spent before the review runs. ``llm_council_quota.sqlite3`` holds 64
requests on each of 11, 12, 13, 16 and 17 Nov against the 50-a-day allowance. They come from
the per-trade advisory panel (``Shadow._ask_trade_advisory``), not from the parameter
council: ``TRADE_ASKS_PER_PASS`` is 4 candidates and ``TRADE_PANEL_SIZE`` is 4 free models, so
16 asks make 64 requests, booked at 04:00-04:04 ET (the sidecar log shows the bursts). The
council's primary panel is paid and books nothing on that ledger. So by the 16:15 review
``QuotaLedger.available`` says "daily cap reached", the router lists no candidate, and the
sidecar logged ``NoUsableDailyReviewPanel`` at 16:15, 16:16 and 16:17 on 16 and 17 Nov with no
chat call made. ``daily_review_nightly.json`` read ``failed``, 3 attempts,
``NoUsableDailyReviewPanel``.

These tests make no network call: every HTTP reply is a ``respx`` mock.
"""
from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest
import respx
from _jev_support import build_rig, drive_log

from tbot.llm import daily_review_paid_spend
from tbot.llm import shadow as llm_shadow
from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.daily_review_board import BOARD_FILENAME, read_board
from tbot.llm.daily_review_discussion_board import BOARD_FILENAME as DISCUSSION_BOARD
from tbot.llm.daily_review_paid_spend import paid_ledger_path
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.shadow import NoUsableDailyReviewPanel, PassReport
from tbot.llm.spend import SpendLedger, read_day_totals

AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
MON = dt.date(2026, 10, 5)
CHAT_URL = ENDPOINTS[Route.CHAT]
PAID_IDS = {m.model_id for m in PAID_COUNCIL_MODELS}


class _EmptyRouter:
    """The free router on a night the free-tier daily cap is already used up."""

    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return []


def _empty_free_pool(rig, monkeypatch) -> None:
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _EmptyRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)


def _usable_paid_reply(request: httpx.Request) -> httpx.Response:
    """A usable reply in the shape each question asks for, from whichever model was asked."""
    body = json.loads(request.content)
    model_id = body["model"]
    prompt = body["messages"][0]["content"]
    if '"verdict": one of yes, no, unclear' in prompt:
        content = json.dumps({"verdict": "no", "reason": "the funnel looked fine"})
    elif "NO_OBJECTION" in prompt:
        content = json.dumps({"verdict": "NO_OBJECTION", "category": "NONE",
                              "severity": "NONE", "reason": "nothing concrete"})
    else:
        content = "The strategy waited because its own gate was not met."
    return httpx.Response(200, json={
        "model": model_id,
        "choices": [{"message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 300, "completion_tokens": 40, "cost": 0.00004}})


def _seed_paid_spend(data_dir, *, day: dt.date, micro_usd: int) -> None:
    """Book ``micro_usd`` of already-settled spend on the review's own paid ledger."""
    ledger = SpendLedger(paid_ledger_path(data_dir))
    try:
        model = PAID_COUNCIL_MODELS[0]
        key = f"seed|{day.isoformat()}"
        reserved = daily_review_paid_spend.reserve_call(
            ledger, model=model, call_key=key, market_date=day.isoformat(),
            requested_at=dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=dt.UTC),
            prompt_sha256="c" * 64, prompt_chars=100, est_prompt_tokens=10,
            max_out_tokens=10)
        assert reserved.ok, reserved.detail
        daily_review_paid_spend.settle_call(
            ledger, key, disposition="SETTLED", http_status=200, outcome="OK",
            prompt_tokens=10, completion_tokens=10, reported_micro_usd=micro_usd,
            served_model=model.model_id, latency_ms=1)
    finally:
        ledger.close()


# ---------------------------------------------------------------- the mistake itself
def test_no_usable_free_panel_left_the_daily_review_failing_every_day(tmp_path, monkeypatch):
    """The free pool is empty (its daily allowance spent). The review must still run, ask
    the paid panel, book the cost on its own ledger and write both boards -- not raise."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _empty_free_pool(rig, monkeypatch)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)   # must not raise

    sent = {json.loads(call.request.content)["model"] for call in route.calls}
    assert route.call_count > 0, "no model was asked at all"
    assert sent <= PAID_IDS, f"a model outside the paid panel was asked: {sent - PAID_IDS}"
    assert not any(":batch" in model_id for model_id in sent)

    days = read_board(rig.data_dir / BOARD_FILENAME)
    assert days is not None
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    assert {row["strategy"] for row in today["strategies"]} == {
        "opening_drive", "macd_rsi", "long_term", "signal_desk"}
    drive = next(row for row in today["strategies"] if row["strategy"] == "opening_drive")
    assert drive["trades_question"]["asked"] is True
    assert drive["trades_question"]["panel_answered"] == len(PAID_COUNCIL_MODELS)
    assert today["tokens"]["calls"] == route.call_count
    assert today["tokens"]["input_tokens"] > 0 and today["tokens"]["output_tokens"] > 0

    discussion = read_board(rig.data_dir / DISCUSSION_BOARD)
    assert discussion is not None, "the open discussion board was not written"

    rows = read_day_totals(paid_ledger_path(rig.data_dir), MON)
    assert rows is not None, "the paid spend was not booked on the review's own ledger"
    assert sum(r.settled for r in rows.by_model.values()) == route.call_count
    assert all(model_id in PAID_IDS for model_id in rows.by_model)
    assert not (rig.data_dir / "llm_council_paid.sqlite3").exists(), (
        "the review booked its spend on the council's own paid ledger")


def test_the_board_does_not_say_three_answered_of_none_asked(tmp_path, monkeypatch):
    """With the free pool empty, the question's ``panel_asked`` counts the paid models that
    were actually asked, so the board never reads 'answered 3 of 0 asked'."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _empty_free_pool(rig, monkeypatch)

    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._run_daily_review(PassReport(at=AFTER_CLOSE), AFTER_CLOSE, MON)

    days = read_board(rig.data_dir / BOARD_FILENAME)
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    for row in today["strategies"]:
        for key in ("trades_question", "funnel_question"):
            question = row[key]
            if question["asked"]:
                assert question["panel_asked"] >= question["panel_answered"], (row, key)


# ----------------------------------------------- failing visibly when nothing answers
def test_an_empty_free_pool_and_a_silent_paid_panel_still_fails_the_day(tmp_path, monkeypatch):
    """The quiet-night guarantee (QUIET-NIGHT-FIX) survives: when the free pool is empty AND
    no paid model answers, the day is a failure to retry, never a written 'ok' of nothing."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    _empty_free_pool(rig, monkeypatch)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(
            return_value=httpx.Response(500, json={"error": "down"}))
        with pytest.raises(NoUsableDailyReviewPanel):
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count > 0, "the paid fallback was never tried before the day failed"
    assert any("no usable free model" in e for e in report.errors), report.errors
    assert not (rig.data_dir / BOARD_FILENAME).exists(), "a failed night wrote a board"


# ------------------------------------------------------------------- the ceilings
def test_the_day_ceiling_refuses_the_paid_fallback_and_says_why(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    _empty_free_pool(rig, monkeypatch)
    _seed_paid_spend(rig.data_dir, day=MON,
                     micro_usd=daily_review_paid_spend.DAY_CEILING_USD_MICRO)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        with pytest.raises(NoUsableDailyReviewPanel) as raised:
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count == 0, "a call was sent past the day ceiling"
    assert "DAY_USD" in str(raised.value), str(raised.value)
    assert any("DAY_USD" in e and "paid fallback" in e for e in report.errors), report.errors


def test_the_month_ceiling_refuses_the_paid_fallback_and_says_why(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    _empty_free_pool(rig, monkeypatch)
    _seed_paid_spend(rig.data_dir, day=dt.date(2026, 10, 2),
                     micro_usd=daily_review_paid_spend.MONTH_CEILING_USD_MICRO)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        with pytest.raises(NoUsableDailyReviewPanel) as raised:
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count == 0, "a call was sent past the month ceiling"
    assert "MONTH_USD" in str(raised.value), str(raised.value)
    assert any("MONTH_USD" in e and "paid fallback" in e for e in report.errors), report.errors


def test_the_ceilings_are_the_ones_the_operator_approved():
    """$0.10 a day (the row he approved on 17 Nov 2026 read 'at most $0.10 a day') and $2.50 a
    month (the existing module constant of 9 Nov 2026, unchanged)."""
    assert daily_review_paid_spend.DAY_CEILING_USD == 0.10
    assert daily_review_paid_spend.MONTH_CEILING_USD == 2.50
    limits = daily_review_paid_spend.limits_for(MON)
    assert limits.day_usd_micro == 100_000
    assert limits.month_usd_micro == 2_500_000


# --------------------------------------------------------- the prompt-leak backstop
def test_a_review_prompt_that_leaks_account_state_is_refused_before_any_send(
        tmp_path, monkeypatch):
    """Every prompt is public (CLAUDE.md section 3). A closed-question prompt carrying an
    OCC contract symbol must reach neither a free nor a paid model."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)

    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        answers, (total_in, total_out, calls) = rig.shadow._ask_review_panel(
            [], "macd_rsi", "trades_reasonable",
            "Strategy macd_rsi bought TSLA261016C00440000 today", MON, AFTER_CLOSE)

    assert route.call_count == 0
    assert answers == [] and (total_in, total_out, calls) == (0, 0, 0)


def test_the_paid_fallback_is_not_asked_when_the_free_panel_answered(tmp_path, monkeypatch):
    """The fallback exists for a silent panel only: one usable free answer means no paid
    call and no paid ledger at all."""
    from tbot.llm.router import ModelSpec
    free = ModelSpec("free/alpha:free", "openrouter", supports_json=True)
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)

    def _free_only(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == free.model_id, body["model"]
        return httpx.Response(200, json={
            "model": free.model_id,
            "choices": [{"message": {"role": "assistant", "content": "a usable reply"},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10}})

    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_free_only)
        answers, (_in, _out, calls) = rig.shadow._ask_review_panel(
            [free], "macd_rsi", "trades_reasonable", "a short redacted prompt", MON,
            AFTER_CLOSE)

    assert route.call_count == 1 and calls == 1
    assert [m for m, _ in answers] == [free.model_id]
    assert not paid_ledger_path(rig.data_dir).exists()
