"""End-to-end: the daily review's own paid fallback (DAILY-REVIEW-GAPS, 9 Nov 2026).

The operator's own words, asked directly whether the daily review should fall back
to paid models when the free ones fail: "Yes, fall back to paid models when free
ones fail." Tonight's real run found the free panel answered 0 of 32 real calls.
This proves, against a real ``Shadow`` sidecar, a real gate/egress and a real
(``respx``-mocked) HTTP reply: the fallback fires and books real cost when the free
panel answers nothing usable for a question, and it does NOT fire -- no extra call,
no ledger file at all -- when the free panel already answered.
"""
from __future__ import annotations

import json

import httpx
import respx
from _jev_support import MON, build_rig

from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.daily_review_paid_spend import paid_ledger_path
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec
from tbot.llm.spend import read_day_totals

CHAT_URL = ENDPOINTS[Route.CHAT]

FREE_MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)
PAID_IDS = {m.model_id for m in PAID_COUNCIL_MODELS}


def _free_reply(content: str) -> dict:
    return {"model": FREE_MODEL.model_id,
            "choices": [{"message": {"role": "assistant", "content": content},
                        "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 0 if not content else 10}}


def _paid_reply(model_id: str) -> dict:
    return {"model": model_id,
            "choices": [{"message": {"role": "assistant", "content": "a usable paid reply"},
                        "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 50, "cost": 0.0002}}


def _router(*, free_content: str):
    def _side_effect(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model_id = body.get("model")
        if model_id == FREE_MODEL.model_id:
            return httpx.Response(200, json=_free_reply(free_content))
        assert model_id in PAID_IDS, model_id
        return httpx.Response(200, json=_paid_reply(model_id))
    return _side_effect


def test_the_paid_fallback_fires_when_the_free_panel_answers_nothing(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=None)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_router(free_content=""))
        answers, (total_in, total_out, calls) = rig.shadow._ask_review_panel(
            [FREE_MODEL], "macd_rsi", "trades_reasonable", "a short redacted prompt",
            MON, rig.clock.now)

    # The free model (empty content -> not usable) plus all three paid models.
    assert route.call_count == 1 + len(PAID_COUNCIL_MODELS)
    assert calls == 1 + len(PAID_COUNCIL_MODELS)
    assert total_in > 0 and total_out > 0
    answered_ids = {model_id for model_id, _ in answers}
    assert answered_ids == PAID_IDS            # every paid model answered usefully

    ledger_path = paid_ledger_path(rig.data_dir)
    assert ledger_path.exists()
    rows = read_day_totals(ledger_path, MON)
    assert rows is not None
    for model in PAID_COUNCIL_MODELS:
        row = rows.by_model[model.model_id]
        assert row.settled == 1
        assert row.calls == 1
        assert row.usd_micro == 200                 # the provider's own reported $0.0002


def test_the_paid_fallback_does_not_fire_when_the_free_panel_already_answered(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=None)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_router(free_content="a usable reply"))
        answers, (_total_in, _total_out, calls) = rig.shadow._ask_review_panel(
            [FREE_MODEL], "macd_rsi", "trades_reasonable", "a short redacted prompt",
            MON, rig.clock.now)

    assert route.call_count == 1                 # only the free model; no paid fallback at all
    assert calls == 1
    assert [m for m, _ in answers] == [FREE_MODEL.model_id]
    assert not paid_ledger_path(rig.data_dir).exists()


def test_the_paid_fallback_still_books_a_call_even_when_it_too_answers_nothing(
        tmp_path, monkeypatch):
    """Unknown is not zero: a paid fallback call that generates but returns empty
    content must still be counted (``calls``), never silently dropped from the
    accounting the way an answer that never happened would be."""
    rig = build_rig(tmp_path, monkeypatch, now=None)
    with respx.mock(assert_all_called=True) as mock:
        def _side_effect(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            model_id = body.get("model")
            if model_id == FREE_MODEL.model_id:
                return httpx.Response(200, json=_free_reply(""))
            return httpx.Response(200, json={
                "model": model_id,
                "choices": [{"message": {"role": "assistant", "content": None},
                            "finish_reason": "length"}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 300, "cost": 0.00016}})
        route = mock.post(CHAT_URL).mock(side_effect=_side_effect)
        answers, (_total_in, _total_out, calls) = rig.shadow._ask_review_panel(
            [FREE_MODEL], "macd_rsi", "discussion", "a short redacted prompt",
            MON, rig.clock.now)

    assert route.call_count == 1 + len(PAID_COUNCIL_MODELS)
    assert calls == 1 + len(PAID_COUNCIL_MODELS)
    assert answers == []                          # nobody answered usefully, free or paid
    ledger_path = paid_ledger_path(rig.data_dir)
    rows = read_day_totals(ledger_path, MON)
    for model in PAID_COUNCIL_MODELS:
        row = rows.by_model[model.model_id]
        assert row.settled == 1                   # still booked -- it generated, just empty
        # max(computed, reported) -- the provider's own reported $0.00016 (160 micro)
        # is the floor; a model whose own static price computes higher from the real
        # 50/300 token counts (minimax) books that larger figure instead, never less.
        assert row.usd_micro >= 160
