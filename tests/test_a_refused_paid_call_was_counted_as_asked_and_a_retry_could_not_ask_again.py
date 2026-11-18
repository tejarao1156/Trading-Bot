"""DAILY-REVIEW-PAID-FALLBACK fix round (17 Nov 2026), named after the mistakes the
adversarial review found in the first commit (69fd761b).

* F2 -- a paid call the review's own spend ledger REFUSED was never sent, yet it was
  counted as asked (``calls += 1``), so ``panel_asked`` and ``tokens.calls`` on the board
  overcounted once a ceiling was reached mid-pass.
* F3 -- the paid call key was the same on every retry pass of a day. A 5xx settles the
  ledger row UNKNOWN, and ``SpendLedger.reserve`` answers ALREADY_ASKED for an UNKNOWN row,
  so a short provider outage failed the day for good: the retry budget (3 passes) could not
  re-ask a single paid call.
* F4 -- a pass in which nothing answered at all wrote a board of empty verdicts and was
  recorded as a successful day whenever the free pool was NON-empty (only the empty-pool
  case raised).
* F5 -- a prompt refused by the leak gate, or a strategy's own exception, was not named in
  the failure the pass raised, so the failure said nothing of its real cause.

Every HTTP reply is a ``respx`` mock; no model is called.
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
from tbot.llm.daily_review_board import (
    BOARD_FILENAME,
    STATE_FILENAME,
    read_board,
    read_review_outcome,
)
from tbot.llm.daily_review_paid_spend import paid_ledger_path
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec
from tbot.llm.shadow import NoUsableDailyReviewPanel, PassReport
from tbot.llm.spend import SpendLedger, read_day_totals

AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
MON = dt.date(2026, 10, 5)
CHAT_URL = ENDPOINTS[Route.CHAT]
PAID_IDS = {m.model_id for m in PAID_COUNCIL_MODELS}
FREE_MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)


class _EmptyRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return []


class _OneModelRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [FREE_MODEL]


def _use(router_cls, rig, monkeypatch) -> None:
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", router_cls)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)


def _usable_paid_reply(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    prompt = body["messages"][0]["content"]
    if '"verdict": one of yes, no, unclear' in prompt:
        content = json.dumps({"verdict": "no", "reason": "the funnel looked fine"})
    elif "NO_OBJECTION" in prompt:
        content = json.dumps({"verdict": "NO_OBJECTION", "category": "NONE",
                              "severity": "NONE", "reason": "nothing concrete"})
    else:
        content = "The strategy waited because its own gate was not met."
    return httpx.Response(200, json={
        "model": body["model"],
        "choices": [{"message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 300, "completion_tokens": 40, "cost": 0.00004}})


def _seed_paid_spend(data_dir, *, micro_usd: int, day: dt.date = MON) -> None:
    ledger = SpendLedger(paid_ledger_path(data_dir))
    try:
        model = PAID_COUNCIL_MODELS[0]
        key = f"seed|{day.isoformat()}"
        reserved = daily_review_paid_spend.reserve_call(
            ledger, model=model, call_key=key, market_date=day.isoformat(),
            requested_at=dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=dt.UTC),
            prompt_sha256="c" * 64, prompt_chars=100, est_prompt_tokens=10, max_out_tokens=10)
        assert reserved.ok, reserved.detail
        daily_review_paid_spend.settle_call(
            ledger, key, disposition="SETTLED", http_status=200, outcome="OK",
            prompt_tokens=10, completion_tokens=10, reported_micro_usd=micro_usd,
            served_model=model.model_id, latency_ms=1)
    finally:
        ledger.close()


def _day_spend_micro(data_dir) -> int:
    rows = read_day_totals(paid_ledger_path(data_dir), MON)
    return 0 if rows is None else sum(r.usd_micro for r in rows.by_model.values())


# ------------------------------------------------------------------------------ F2
def test_a_call_the_paid_ledger_refused_was_counted_as_asked(tmp_path, monkeypatch):
    """The day ceiling is reached MID-pass: the first calls go out, the rest are refused by
    the ledger. What the board counts as asked must be what was sent, and the day's booked
    spend must stay inside the ceiling."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _use(_EmptyRouter, rig, monkeypatch)
    _seed_paid_spend(rig.data_dir,
                     micro_usd=daily_review_paid_spend.DAY_CEILING_USD_MICRO - 500)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count > 0, "the ceiling was already reached before the first call"
    assert any("DAY_USD" in e for e in report.errors), (
        "the ceiling was never reached mid-pass, so this test proves nothing", report.errors)

    days = read_board(rig.data_dir / BOARD_FILENAME)
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    assert today["tokens"]["calls"] == route.call_count, (
        "the board counts calls the ledger refused as if they had been sent")
    for row in today["strategies"]:
        for key in ("trades_question", "funnel_question"):
            question = row[key]
            if question["asked"]:
                assert question["panel_asked"] >= question["panel_answered"], (row, key)
                assert question["panel_asked"] <= route.call_count
    assert _day_spend_micro(rig.data_dir) <= daily_review_paid_spend.DAY_CEILING_USD_MICRO, (
        "more than the day ceiling was booked")


# ------------------------------------------------------------------------------ F3
# A 408 is UNKNOWN in the spend ledger (the request may have been processed) but NEUTRAL to
# the gate's circuit breaker (``breaker_effect``), so a provider that answers every call with
# 408 reproduces the failure deterministically: every paid call of pass 1 reaches the
# provider and leaves its row UNKNOWN. (Three consecutive 5xx replies would instead open the
# breaker for 300 s after the first three calls and gate-refuse the rest.)
def test_a_paid_call_that_reached_the_provider_could_not_be_asked_again_the_same_day(
        tmp_path, monkeypatch):
    """Pass 1: the provider answers 408 to every paid call. Pass 2 (the retry the budget
    allows): the provider is healthy. The day must end answered, not failed for good."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _use(_EmptyRouter, rig, monkeypatch)

    with respx.mock(assert_all_called=False) as mock:
        down = mock.post(CHAT_URL).mock(return_value=httpx.Response(408, json={"error": "x"}))
        rig.shadow._ask_daily_review(PassReport(at=AFTER_CLOSE), AFTER_CLOSE)
    assert down.call_count > 0
    state = read_review_outcome(rig.data_dir / STATE_FILENAME)
    assert state is not None and state.status == "failed" and state.attempts == 1

    with respx.mock(assert_all_called=False) as mock:
        up = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._ask_daily_review(PassReport(at=AFTER_CLOSE), AFTER_CLOSE)

    assert up.call_count > 0, "the retry pass could not ask a single paid call again"
    state = read_review_outcome(rig.data_dir / STATE_FILENAME)
    assert state is not None and state.status == "ok" and state.attempts == 2, state
    days = read_board(rig.data_dir / BOARD_FILENAME)
    assert days is not None
    assert any(d["market_date"] == MON.isoformat() for d in days)
    assert _day_spend_micro(rig.data_dir) <= daily_review_paid_spend.DAY_CEILING_USD_MICRO


def test_a_paid_call_that_got_a_503_was_refused_as_already_asked_on_the_retry(
        tmp_path, monkeypatch):
    """The same defect through a real 5xx, one question. In pass 1 two paid models answer 503
    (their rows are left UNKNOWN) and the third answers; two failures in a row stay under the
    gate's breaker threshold of three, so the breaker is not what is being tested. In the retry
    pass every paid model must be askable again."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    failing = {"deepseek/deepseek-v4.1-flash-1017", "z-ai/glm-5.3-flash"}

    def _two_fail_one_answers(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] in failing:
            return httpx.Response(503, json={"error": "x"})
        return _usable_paid_reply(request)

    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(side_effect=_two_fail_one_answers)
        rig.shadow._daily_review_attempt = 1
        first, _ = rig.shadow._ask_review_panel(
            [], "macd_rsi", "trades_reasonable", "a short redacted prompt", MON, AFTER_CLOSE)
    assert {m for m, _ in first} == PAID_IDS - failing

    with respx.mock(assert_all_called=False) as mock:
        up = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._daily_review_attempt = 2
        second, (_in, _out, calls) = rig.shadow._ask_review_panel(
            [], "macd_rsi", "trades_reasonable", "a short redacted prompt", MON, AFTER_CLOSE)

    assert {m for m, _ in second} == PAID_IDS, "the retry could not re-ask a call it had lost"
    assert up.call_count == calls == len(PAID_COUNCIL_MODELS)


def test_the_ceilings_still_bind_across_a_retry_pass(tmp_path, monkeypatch):
    """A fresh call key per pass must not be a fresh budget. Pass 1 (408s) leaves its rows
    UNKNOWN, which count at their reserved worst case; with little room left under the day
    ceiling, pass 2's fresh keys are bound by the SAME ceiling."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _use(_EmptyRouter, rig, monkeypatch)
    _seed_paid_spend(rig.data_dir,
                     micro_usd=daily_review_paid_spend.DAY_CEILING_USD_MICRO - 1_500)

    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(408, json={"error": "x"}))
        rig.shadow._ask_daily_review(PassReport(at=AFTER_CLOSE), AFTER_CLOSE)
    after_first = _day_spend_micro(rig.data_dir)
    assert after_first <= daily_review_paid_spend.DAY_CEILING_USD_MICRO

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        rig.shadow._ask_daily_review(report, AFTER_CLOSE)

    assert _day_spend_micro(rig.data_dir) <= daily_review_paid_spend.DAY_CEILING_USD_MICRO, (
        "the retry pass booked past the day ceiling")
    assert any("DAY_USD" in e for e in report.errors), report.errors


# ------------------------------------------------------------------------------ F4
def test_a_pass_where_nothing_answered_wrote_a_board_of_empty_verdicts(
        tmp_path, monkeypatch):
    """The free pool is NOT empty (one model), but it answers nothing and neither does the
    paid fallback. That is a failed day to retry, never a board of empty verdicts."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _use(_OneModelRouter, rig, monkeypatch)

    def _nobody_answers(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["model"] == FREE_MODEL.model_id:
            return httpx.Response(200, json={
                "model": FREE_MODEL.model_id,
                "choices": [{"message": {"role": "assistant", "content": ""},
                             "finish_reason": "length"}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 0}})
        return httpx.Response(500, json={"error": "down"})

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_nobody_answers)
        with pytest.raises(NoUsableDailyReviewPanel):
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count > 0
    assert not (rig.data_dir / BOARD_FILENAME).exists(), "a board of empty verdicts was written"


# ------------------------------------------------------------------------------ F5
def test_a_leak_refusal_was_not_named_in_the_failure_the_pass_raised(
        tmp_path, monkeypatch):
    """Every prompt trips the leak gate, so nothing is sent and nothing answers. The failure
    must say so, with the strategy and question, on the report and in its own message."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)
    _use(_EmptyRouter, rig, monkeypatch)
    leaking = "the strategy bought TSLA261016C00440000 today"
    monkeypatch.setattr(llm_shadow, "build_trades_prompt", lambda *a, **k: leaking)
    monkeypatch.setattr(llm_shadow, "build_funnel_prompt", lambda *a, **k: leaking)
    monkeypatch.setattr(llm_shadow, "build_discussion_prompt", lambda *a, **k: leaking)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        with pytest.raises(NoUsableDailyReviewPanel) as raised:
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert route.call_count == 0 or all(
        "TSLA261016C00440000" not in json.dumps(json.loads(c.request.content))
        for c in route.calls), "a prompt carrying an OCC symbol was sent"
    assert "leak gate" in str(raised.value), str(raised.value)
    assert any("leak gate" in e and "opening_drive/trades_reasonable" in e
               for e in report.errors), report.errors


def test_a_strategys_exception_was_not_named_in_the_failure_the_pass_raised(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    _use(_EmptyRouter, rig, monkeypatch)

    def _unreadable(strategy, data_dir, day, *, ledger_path=None):
        raise KeyError(strategy)

    monkeypatch.setattr(llm_shadow, "trades_today_for", _unreadable)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(side_effect=_usable_paid_reply)
        with pytest.raises(NoUsableDailyReviewPanel) as raised:
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    assert "opening_drive: KeyError" in str(raised.value), str(raised.value)
    assert any("opening_drive failed: KeyError" in e for e in report.errors), report.errors
