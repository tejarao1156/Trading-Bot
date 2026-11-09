"""``tbot.llm.daily_review_client.post_review``: one call, through the one socket,
with the token counts the provider reported surfaced to the caller.

Mirrors ``tests/test_param_council_client.py``'s own rig and respx pattern exactly
(a REAL ``Egress`` over a REAL ``LiveGate``), because this module is the same kind of
call through the same socket -- the one thing it adds is the usage block.
"""
from __future__ import annotations

import httpx
import respx
from _llm_gate_support import build_rig

from tbot.llm.council_client import build_egress
from tbot.llm.daily_review_client import post_review
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec

CHAT_URL = ENDPOINTS[Route.CHAT]
MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)


def _reply(content: str, *, prompt_tokens: int = 123, completion_tokens: int = 45) -> dict:
    return {"model": "free/alpha:free",
            "choices": [{"message": {"role": "assistant", "content": content},
                        "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}}


def test_a_clean_200_returns_its_content_and_its_token_counts(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json=_reply('{"verdict":"yes"}', prompt_tokens=321, completion_tokens=12)))
        egress = build_egress(rig.gate, "shadow-key", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "hello", call_key="k1", max_out_tokens=300)
        finally:
            egress.close()
    assert reply.status == 200
    assert reply.content == '{"verdict":"yes"}'
    assert reply.input_tokens == 321
    assert reply.output_tokens == 12


def test_a_reply_with_no_usage_block_reports_tokens_as_none_not_zero(tmp_path, monkeypatch):
    """Unknown is not zero (CLAUDE.md section 2): a provider that sent no readable
    usage block must never look, downstream, like a call that cost nothing."""
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    body = {"model": "free/alpha:free",
            "choices": [{"message": {"role": "assistant", "content": "{}"},
                        "finish_reason": "stop"}]}
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=body))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "x", call_key="k2", max_out_tokens=300)
        finally:
            egress.close()
    assert reply.status == 200
    assert reply.input_tokens is None
    assert reply.output_tokens is None


def test_a_non_200_is_reported_with_its_own_status_empty_content_and_no_tokens(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(429, text="rate limited"))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "x", call_key="k3", max_out_tokens=300)
        finally:
            egress.close()
    assert reply.status == 429
    assert reply.content == ""
    assert reply.input_tokens is None
    assert reply.output_tokens is None


def test_a_transport_failure_is_status_zero_never_raises(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(side_effect=httpx.ConnectTimeout("timed out"))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "x", call_key="k4", max_out_tokens=300)
        finally:
            egress.close()
    assert reply.status == 0
    assert reply.content == ""


def test_the_request_carries_the_bearer_key_the_model_id_and_the_data_policy(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=_reply("{}")))
        egress = build_egress(rig.gate, "shadow-key-999", timeout_s=5.0)
        try:
            post_review(egress, MODEL, "the prompt", call_key="k5", max_out_tokens=300)
        finally:
            egress.close()
    request = route.calls[0].request
    assert request.headers.get("authorization") == "Bearer shadow-key-999"
    body = request.content
    assert b"free/alpha:free" in body
    assert b"the prompt" in body
    assert b'"data_collection":"deny"' in body or b'"data_collection": "deny"' in body


def test_a_refused_admission_sends_nothing_and_reports_status_zero(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    rig.kill_file.write_text("off")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=_reply("{}")))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "x", call_key="k6", max_out_tokens=300)
        finally:
            egress.close()
    assert reply.status == 0
    assert reply.content == ""
    assert route.call_count == 0
