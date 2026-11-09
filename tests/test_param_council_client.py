"""``tbot.llm.council_client.post_council``: one call, through the one socket.

Builds a REAL ``Egress`` over a REAL ``LiveGate`` (the same gate rig the gate's
own tests use), so this proves the council's calls actually go through
``tbot.llm.egress`` and are admitted by ``LiveGate.admit_council_call`` -- not a
stub of either. ``respx`` stands in for OpenRouter, the same tool the sidecar's
own tests use for the pinned-model routes.
"""
from __future__ import annotations

import httpx
import respx
from _llm_gate_support import build_rig

from tbot.llm.council_client import build_egress, post_council
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec

CHAT_URL = ENDPOINTS[Route.CHAT]
MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)


def _reply(content: str) -> dict:
    return {"model": "free/alpha:free",
            "choices": [{"message": {"role": "assistant", "content": content},
                        "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def test_a_clean_200_returns_its_content(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json=_reply('{"verdict":"NO_OBJECTION"}')))
        egress = build_egress(rig.gate, "shadow-key", timeout_s=5.0)
        try:
            status, content = post_council(egress, MODEL, "hello", call_key="k1",
                                           max_out_tokens=300)
        finally:
            egress.close()
    assert status == 200
    assert content == '{"verdict":"NO_OBJECTION"}'


def test_the_request_carries_the_bearer_key_the_model_id_and_the_data_policy(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=_reply("{}")))
        egress = build_egress(rig.gate, "shadow-key-999", timeout_s=5.0)
        try:
            post_council(egress, MODEL, "the prompt", call_key="k2", max_out_tokens=300)
        finally:
            egress.close()
    request = route.calls[0].request
    assert request.headers.get("authorization") == "Bearer shadow-key-999"
    body = request.content
    assert b"free/alpha:free" in body
    assert b"the prompt" in body
    assert b'"data_collection":"deny"' in body or b'"data_collection": "deny"' in body


def test_a_non_200_is_reported_with_its_own_status_and_empty_content(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(429, text="rate limited"))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            status, content = post_council(egress, MODEL, "x", call_key="k3",
                                           max_out_tokens=300)
        finally:
            egress.close()
    assert status == 429
    assert content == ""


def test_a_transport_failure_is_status_zero_never_raises(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(side_effect=httpx.ConnectTimeout("timed out"))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            status, content = post_council(egress, MODEL, "x", call_key="k4",
                                           max_out_tokens=300)
        finally:
            egress.close()
    assert status == 0
    assert content == ""


def test_a_model_without_json_support_omits_response_format(tmp_path, monkeypatch):
    plain = ModelSpec("free/beta:free", "openrouter", supports_json=False)
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=_reply("{}")))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            post_council(egress, plain, "x", call_key="k5", max_out_tokens=300)
        finally:
            egress.close()
    assert b"response_format" not in route.calls[0].request.content


def test_a_refused_admission_sends_nothing_and_reports_status_zero(tmp_path, monkeypatch):
    """A kill file (one of ``admit_council_call``'s own checks) must stop this
    before anything reaches the wire -- the gate, not a retry, decides."""
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    rig.kill_file.write_text("off")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=_reply("{}")))
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            status, content = post_council(egress, MODEL, "x", call_key="k6",
                                           max_out_tokens=300)
        finally:
            egress.close()
    assert status == 0
    assert content == ""
    assert route.call_count == 0
