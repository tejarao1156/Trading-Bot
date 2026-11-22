"""OpenRouter client: redaction, JSON extraction, and never raising."""
import re
import time

import httpx
import pytest
import respx
from _permissive_gate import PermissiveTestGate

from tbot.llm.client import (
    OpenRouterClient,
    extract_json,
    leaks_account_state,
    redact,
)
from tbot.llm.router import ModelSpec

ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
FREE = ModelSpec("inclusionai/ling-3.0-flash-fin:free", "openrouter",
                 supports_json=True)
PAID = ModelSpec("deepseek/deepseek-v4-flash", "openrouter", free=False,
                 supports_json=True, cost_per_million_input=0.087)


@pytest.fixture()
def client():
    c = OpenRouterClient(api_key="test-key", gate=PermissiveTestGate())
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
    assert "someone@example.com" not in redact("contact someone@example.com")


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


def test_a_configured_credential_is_scrubbed_whatever_its_shape():
    """An Alpaca secret and a Supabase key have no recognisable pattern, so the
    guarantee only holds for them if the configured value itself is scrubbed."""
    secret = "9xQv-notapattern-4471"
    out = redact(f"context {secret} more", secrets=(secret,))
    assert secret not in out and "REDACTED" in out


def test_a_short_string_is_not_treated_as_a_secret():
    """An empty or tiny configured value would otherwise redact the whole prompt."""
    assert redact("Tesla up 3%", secrets=("", "a", "up")) == "Tesla up 3%"


# ------------------------------------------------------- account-state leak
@pytest.mark.parametrize("text", [
    "account value $4,812.50",
    "buying power 1200",
    "net liquidation 5000",
    "portfolio value $5,000",
    "cash: 4812.50",
    "open positions: 3",
    "qty=2",
    "limit_price: 3.15",
    "day pnl -84.20",
    "TSLA260918C00360000",
])
def test_account_state_is_detected(text):
    """No position, size or account figure may leave. Every prompt is public."""
    assert leaks_account_state(text)


@pytest.mark.parametrize("headline", [
    "Tesla's gross margin fell to 16% in the third quarter",
    "Tesla cuts Model Y price by $2,000 in China",
    "Tesla's cash pile grew to $37 billion",
    "Tesla shares: 3% lower after the delivery report",
    "Tesla to expand its position in energy storage",
    "Tesla recalls 12,000 Model Y vehicles over a seat-belt defect",
])
def test_ordinary_headlines_are_not_mistaken_for_account_state(headline):
    """A broad money filter would veto the news this layer exists to read.

    Every one of these is material and every one puts a money word next to a
    number. A guard that refuses them disables the thing it protects.
    """
    assert not leaks_account_state(headline)


def test_the_real_prompts_do_not_trip_the_guard():
    """Otherwise the layer would refuse every call it ever made."""
    from tbot.agents.panel import PANEL_PROMPT, TRIAGE_PROMPT

    triage = TRIAGE_PROMPT.format(
        headlines="- Tesla recalls 12,000 Model Y vehicles over a seat-belt defect",
        event_class="recall", sources="sec_edgar, nhtsa", confidence=0.82)
    panel = PANEL_PROMPT.format(
        headlines="- Tesla recalls 12,000 Model Y vehicles",
        direction="down", conviction="high", rationale="a safety recall",
        gex="short gamma", spot=356.12, iv=0.54)
    assert not leaks_account_state(triage)
    assert not leaks_account_state(panel)


@respx.mock
def test_a_prompt_carrying_account_state_is_never_sent(client):
    """Refused, not redacted: a redacted balance still discloses there was one."""
    route = respx.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=ok_body()))
    status, content, pt, ct = client.call(FREE, "buying power 1200; is TSLA up?")
    assert route.call_count == 0, "nothing left the process"
    assert status == 0 and "refused" in content
    assert (pt, ct) == (0, 0)
    # The pattern's NAME and a hash of the match, never the matched text.
    assert len(client.refusals) == 1
    assert re.fullmatch(r"buying_power:[0-9a-f]{8}", client.refusals[0]), client.refusals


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


@respx.mock
def test_a_null_content_comes_back_as_empty_not_a_crash(client):
    """Measured 2026-09-08: a reasoning model spent the whole completion budget
    thinking and returned ``"content": null`` with ``finish_reason: "length"``.
    The old code indexed straight into it."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json={
        "choices": [{"finish_reason": "length",
                     "message": {"role": "assistant", "content": None,
                                 "reasoning": "thinking out loud..."}}],
        "usage": {"prompt_tokens": 241, "completion_tokens": 800}}))
    status, content, pt, ct = client.call(FREE, "hello")
    assert (status, content) == (200, "")
    assert (pt, ct) == (241, 800), "the wasted budget is still booked"


@respx.mock
def test_the_upstream_reason_survives_into_the_message(client):
    """The words that tell an account 429 from an upstream one live in
    ``metadata.raw``; ``message`` reads "Provider returned error" for both."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json={"error": {
        "code": 429, "message": "Provider returned error",
        "metadata": {"raw": "gemma is temporarily rate-limited upstream",
                     "limit_source": "upstream_provider_shared_pool"}}}))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 429
    assert "upstream" in content


def test_the_completion_budget_leaves_room_for_hidden_reasoning(client):
    """300 tokens bought zero content from two free models: the reasoning ate
    the whole budget and the API bills it as completion."""
    assert client.max_tokens >= 800


@respx.mock
def test_a_stage_budget_can_only_shorten_a_request(client):
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    client.call(FREE, "hello", timeout_s=2.0)
    client.call(FREE, "hello", timeout_s=600.0)
    assert route.calls[0].request.extensions["timeout"]["read"] == 2.0
    assert route.calls[1].request.extensions["timeout"]["read"] == client.timeout_s


@respx.mock
def test_no_budget_left_means_no_request(client):
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=ok_body()))
    status, content, _, _ = client.call(FREE, "hello", timeout_s=0.0)
    assert route.call_count == 0
    assert status == 0 and "no time left" in content


@respx.mock
def test_a_padded_wait_cannot_outlive_the_budget(client):
    """The failure the wall clock exists for.

    httpx's read timeout restarts on every byte, so a provider that pads the
    wait with keep-alives is never timed out by it. Measured on the wired path:
    a request with a 10-second read timeout ran 92 seconds and a stage with a
    15-second budget ran 103. This simulates the padding with a slow handler and
    asserts the caller gets its answer back on time regardless.
    """
    def never_finishes(request):
        time.sleep(5.0)
        return httpx.Response(200, json=ok_body())

    respx.post(ENDPOINT).mock(side_effect=never_finishes)
    started = time.monotonic()
    status, content, _, _ = client.call(FREE, "hello", timeout_s=0.4)
    elapsed = time.monotonic() - started
    assert elapsed < 2.0, f"waited {elapsed:.1f}s on a 0.4s budget"
    assert status == 0 and "stage deadline" in content


def test_the_router_can_see_the_budget_parameter(client):
    """The router inspects for it, so the name is part of the contract."""
    import inspect

    assert "timeout_s" in inspect.signature(client.as_callable()).parameters


def test_the_timeout_fits_inside_a_cycle(client):
    """The four models that answered usefully took 1.9-6.7s; the two that
    answered outside that took 60s and 167s, inside a 60-second loop."""
    assert client.timeout_s <= 12.0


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


# ------------------------------------------ the guard against leaking the book
def test_account_state_serialised_as_json_is_caught():
    """The guard matched `repr()` and missed JSON.

    `cash=5539.73` tripped it; `"cash": 5539.73` did not, because the closing
    quote sits between the key and the colon and `open_positions` carries an
    underscore where the pattern wanted a word boundary.

    JSON is how this codebase actually serialises account state -- the account
    endpoint, the Postgres mirror rows, the checkpoint -- and `_agent_read`
    passes its context to the panel as a **dict**. So the single most likely
    accidental leak, a caller handing account state to a prompt as an object,
    was the one shape the guard could not see.

    Every prompt is public: free tiers train on their inputs. A guard that only
    catches the debug representation is not a boundary.
    """
    import dataclasses
    import json

    from tbot.llm.client import leaks_account_state
    from tbot.risk.order import AccountState

    acct = AccountState(equity=5539.73, cash=5539.73, buying_power=5539.73,
                        account_type="margin", friction_spent_today=22.5,
                        open_positions=2, maintenance_excess=5539.73,
                        trades_today=3)
    # `default=sorted`: `AccountState.long_term_open_rights` (LONG-TERM-ONE-SIDE, wave 3) is a frozenset of option
    # rights, the one field that is not JSON-native. Nothing in `src` serialises an `AccountState` (grepped, 22 Nov
    # 2026); this test builds the JSON shape by hand to prove the guard catches it, and a set serialises as a list.
    for shape in (repr(acct),
                  json.dumps(dataclasses.asdict(acct), default=sorted),
                  json.dumps({"cash": 5539.73, "open_positions": 2}),
                  json.dumps({"equity": 5539.73}),
                  "cash = 5539.73, open positions = 2"):
        assert leaks_account_state(shape), f"not caught: {shape[:80]}"


@pytest.mark.parametrize("headline", [
    "Tesla's cash pile grew to $37bn as shares fell 3%",
    "Tesla shares: 3% lower after the delivery miss",
    "Tesla cuts Model Y price by $2,000",
    "Tesla's gross margin fell to 16% on equity markets weakness",
    "Analysts see Tesla equity rerating after robotaxi day",
])
def test_a_real_headline_does_not_trip_the_guard(headline):
    """A filter that refuses real news disables the layer it protects.

    These are all headlines, all material, and all carry a money word beside a
    number. The guard matches the shapes *this codebase* emits -- a labelled
    field followed by a number -- not the shapes a wire service emits.
    """
    from tbot.llm.client import leaks_account_state

    assert not leaks_account_state(headline), headline
