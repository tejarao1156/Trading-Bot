"""OpenRouter client: redaction, JSON extraction, and never raising."""
import httpx
import pytest
import respx

from tbot.llm.client import OpenRouterClient, extract_json, redact
from tbot.llm.router import ModelSpec

ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
FREE = ModelSpec("z-ai/glm-5.2:free", "openrouter", supports_json=True)
PAID = ModelSpec("deepseek/deepseek-v4-flash", "openrouter", free=False,
                 supports_json=True, cost_per_million_input=0.087)


@pytest.fixture()
def client():
    c = OpenRouterClient(api_key="test-key")
    yield c
    c.close()


def ok_body(content='{"sentiment":"positive"}'):
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 18},
    }


# --------------------------------------------------------------- redaction
def test_api_keys_never_reach_a_provider():
    """Free endpoints train on prompts, so this is a boundary, not a caution."""
    assert "sk-" not in redact("my key is sk-abcdef0123456789abcdef")
    assert "REDACTED" in redact("my key is sk-abcdef0123456789abcdef")


def test_connection_strings_are_redacted():
    out = redact("postgresql://user:pw@host:5432/db")
    assert "user:pw" not in out


def test_email_addresses_are_redacted():
    assert "aiteam@wybe.ai" not in redact("contact aiteam@wybe.ai")


def test_ordinary_text_is_untouched():
    text = "TSLA fell 3% after the delivery report"
    assert redact(text) == text


@respx.mock
def test_the_prompt_is_redacted_before_sending(client):
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    client.call(FREE, "key sk-abcdef0123456789abcdef and news")
    sent = route.calls[0].request.content.decode()
    assert "sk-abcdef" not in sent
    assert "REDACTED" in sent


# ---------------------------------------------------------------- requests
@respx.mock
def test_a_free_model_is_price_capped(client):
    """A fallback must not silently upgrade to a paid model."""
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    client.call(FREE, "hello")
    import json as _json

    body = _json.loads(route.calls[0].request.content)
    assert body["max_price"] == {"prompt": 0, "completion": 0}


@respx.mock
def test_a_paid_model_has_no_price_cap(client):
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    client.call(PAID, "hello")
    import json as _json

    assert "max_price" not in _json.loads(route.calls[0].request.content)


@respx.mock
def test_streaming_is_never_requested(client):
    """A mid-stream failure arrives as HTTP 200 with an error inside the body."""
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    client.call(FREE, "hello")
    import json as _json

    assert _json.loads(route.calls[0].request.content)["stream"] is False


@respx.mock
def test_a_successful_call_returns_content_and_usage(client):
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    status, content, pt, ct = client.call(FREE, "hello")
    assert status == 200 and pt == 120 and ct == 18
    assert "sentiment" in content


@respx.mock
def test_an_http_error_is_returned_not_raised(client):
    respx.post(ENDPOINT).mock(return_value=httpx.Response(429, text="free-models-per-day"))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 429
    assert "per-day" in content


@respx.mock
def test_a_transport_failure_is_reported_as_transient(client):
    """Status 0 means 'we could not tell', not 'the provider refused'."""
    respx.post(ENDPOINT).mock(side_effect=httpx.ConnectError("no route"))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 0
    assert "ConnectError" in content


@respx.mock
def test_an_error_object_inside_a_200_is_detected(client):
    respx.post(ENDPOINT).mock(return_value=httpx.Response(
        200, json={"error": {"code": 402, "message": "Payment Required"}}))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 402
    assert "Payment" in content


@respx.mock
def test_an_unparseable_body_does_not_raise(client):
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, text="not json"))
    status, _, _, _ = client.call(FREE, "hello")
    assert status == 0


# ----------------------------------------------------------- json handling
def test_clean_json_is_parsed():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_json_embedded_in_prose_is_recovered():
    """Free models frequently ignore a structured-output request."""
    content = 'Sure! Here is the result:\n\n{"sentiment": "positive"}\n\nHope that helps.'
    assert extract_json(content) == {"sentiment": "positive"}


def test_nested_json_is_recovered():
    assert extract_json('noise {"a": {"b": 2}} more') == {"a": {"b": 2}}


def test_prose_without_json_returns_none():
    assert extract_json("I think the sentiment is positive.") is None


def test_a_bare_list_is_not_accepted_as_an_object():
    assert extract_json("[1, 2, 3]") is None


def test_malformed_json_returns_none_rather_than_raising():
    assert extract_json('{"a": ') is None
