"""Regressions for the OpenRouter client (audit group W3-24, client side).

Each test is named after the mistake it catches. No provider is ever called:
``respx`` and ``httpx.MockTransport`` stand in for OpenRouter.
"""
import datetime as dt
import threading
from pathlib import Path

import httpx
import pytest
import respx
from _permissive_gate import PermissiveTestGate

from tbot.agents.panel import AgentPanel
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.llm.client import OpenRouterClient, extract_json, leaks_account_state
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import (
    NO_VERDICT,
    NOT_SENT,
    FreeFirstRouter,
    ModelSpec,
    RouterError,
)

ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
FREE = ModelSpec("m0:free", "openrouter")
T0 = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)
FOUR = [ModelSpec(f"m{i}:free", "openrouter") for i in range(4)]


@pytest.fixture()
def client():
    c = OpenRouterClient(api_key="test-key", gate=PermissiveTestGate())
    yield c
    c.close()


@pytest.fixture()
def ledger(tmp_path):
    led = QuotaLedger(tmp_path / "q.sqlite3",
                      quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    yield led
    led.close()


def answer(content):
    return {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


# ------------------------------------- 62: "never raises" raised
@pytest.mark.parametrize("body", [
    {"error": "Provider returned error"},
    [1, 2],
    {"choices": [{}]},
    {"choices": "none"},
    {"choices": [{"message": {"content": '{"direction":"up"}'}}],
     "usage": {"prompt_tokens": "n/a", "completion_tokens": None}},
    {"error": {"code": "not-a-number", "message": "odd"}},
])
@respx.mock
def test_a_200_body_the_parser_did_not_expect_raised_out_of_call(client, body):
    """``call`` is documented "Never raises" and raised AttributeError,
    KeyError or ValueError on each of these. The exception left the router
    before the booking, so the request went unrecorded and the model kept
    first place for every later cycle."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=body))
    status, content, pt, ct = client.call(FREE, "hello", need_json=False)
    assert isinstance(status, int)
    assert isinstance(content, str)
    assert isinstance(pt, int) and isinstance(ct, int)


@respx.mock
def test_a_list_of_content_parts_came_back_as_a_list(client):
    """``content`` may be a list of parts; the router then called ``.strip()``
    on a list. The text parts are the answer."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=answer(
        [{"type": "text", "text": '{"direction":'},
         {"type": "text", "text": '"down"}'}])))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 200
    assert content == '{"direction":"down"}'


@respx.mock
def test_unreadable_usage_keeps_the_answer(client):
    """Requirement zero: a garbled token count must not throw away a verdict."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": '{"direction":"up"}'}}],
        "usage": {"prompt_tokens": "n/a"}}))
    status, content, _, _ = client.call(FREE, "hello")
    assert (status, content) == (200, '{"direction":"up"}')


# ----------------------------------------------- 64: brace counting
def test_a_malformed_outer_object_returned_the_nested_one():
    """The outer object failed to parse on a trailing comma, the scan restarted
    at the next brace and handed back an inner ``direction`` the model never
    gave as its answer -- a parse failure turned into a verdict."""
    reply = '```json\n{"direction": "down", "why": {"direction": "up"},}\n```'
    assert extract_json(reply) is None


def test_a_brace_inside_a_string_made_a_good_verdict_unparseable():
    """The counter ignored string context, so a rationale containing ``}``
    turned a well-formed verdict into REVIEW and wasted a scarce call."""
    reply = ('```json\n{"direction": "down", "conviction": "medium", '
             '"rationale": "guidance cut } margin {"}\n```')
    assert extract_json(reply) == {"direction": "down", "conviction": "medium",
                                   "rationale": "guidance cut } margin {"}


@pytest.mark.parametrize("reply, expected", [
    ('{"direction":"up"}', {"direction": "up"}),
    ('```json\n{"direction":"up"}\n```', {"direction": "up"}),
    ('Sure. Here it is: {"direction":"down"} hope that helps', {"direction": "down"}),
    ('Answer {as requested}: {"direction":"down"}', {"direction": "down"}),
    ('{"a": {"b": 1}}', {"a": {"b": 1}}),
    ("no json at all", None),
    ('{"direction": "up"', None),
    ("[1, 2]", None),
])
def test_well_formed_replies_still_parse(reply, expected):
    """Requirement zero: every shape the free models were measured returning
    still comes back, and prose before a real object does not hide it."""
    assert extract_json(reply) == expected


# ------------------------------------- 66: booked but never sent
def test_a_request_cancelled_in_a_full_pool_was_reported_as_a_timeout(ledger):
    """All four workers held by abandoned slow requests; the next one queued,
    timed out in the queue and was cancelled before it was sent, yet came back
    as status 0 like a real timeout. The audit probe: 4 sent, 12 booked."""
    release = threading.Event()
    sent: list[str] = []

    def stall(request):
        sent.append(request.url.path)
        release.wait(10)
        return httpx.Response(200, json=answer('{"direction":"up"}'))

    c = OpenRouterClient(api_key="k", gate=PermissiveTestGate(), timeout_s=0.2,
                         _client=httpx.Client(transport=httpx.MockTransport(stall)))
    try:
        r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
        for _ in range(3):
            with pytest.raises(RouterError):
                r.complete("hi", now=T0, call=c.as_callable(), deadline_s=2.0)
        assert ledger.usage("openrouter", T0)[0] == len(sent) == 4
        status, content, _, _ = c.call(FREE, "hello", timeout_s=0.2)
        assert status == NOT_SENT and "not sent" in content
    finally:
        release.set()
        c.close()


# ---------------------------------------- 67: prose booked as proven
@respx.mock
def test_a_prose_refusal_was_returned_as_an_answer(client):
    """A 200 "I'm sorry, I can't help." was a success to the router, so the
    model that refused was the proven, fastest one and led every rotation."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(
        200, json=answer("I'm sorry, I can't help.")))
    status, content, _, _ = client.call(FREE, "hello", need_json=True)
    assert status == NO_VERDICT
    assert content == "I'm sorry, I can't help."


@respx.mock
def test_prose_is_still_an_answer_when_no_json_was_asked_for(client):
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=answer("plain")))
    assert client.call(FREE, "hello", need_json=False)[:2] == (200, "plain")


def _strong_cluster() -> NewsCluster:
    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"sec_edgar:{i}", source="sec_edgar",
                        title="Tesla recalls 12,000 vehicles", published_ts=T0,
                        origin_domain=f"origin{i}.com") for i in range(3)],
        event_class=EventClass.RECALL,
    )


@respx.mock
def test_when_every_model_answers_prose_the_panel_still_says_review(ledger):
    """Requirement zero, end to end: prose used to end as REVIEW, which neither
    trades nor vetoes. Moving the rotation on must not turn it into an
    unavailable stage."""
    respx.post(ENDPOINT).mock(return_value=httpx.Response(
        200, json=answer("I'm sorry, I can't help.")))
    c = OpenRouterClient(api_key="k", gate=PermissiveTestGate())
    try:
        panel = AgentPanel(router=FreeFirstRouter(ledger=ledger, models=list(FOUR)),
                           call=c.as_callable(need_json=True), budget_s=10.0)
        result = panel.evaluate(_strong_cluster(), T0)
    finally:
        c.close()
    assert result.model_calls == 1
    assert result.view.needs_review


@respx.mock
def test_a_prose_model_hands_the_rotation_to_one_that_answers(ledger):
    def reply(request):
        body = request.content.decode()
        if '"m0:free"' in body:
            return httpx.Response(200, json=answer("I'm sorry, I can't help."))
        return httpx.Response(200, json=answer('{"direction":"up"}'))

    respx.post(ENDPOINT).mock(side_effect=reply)
    c = OpenRouterClient(api_key="k", gate=PermissiveTestGate())
    try:
        r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
        result = r.complete("hi", now=T0, call=c.as_callable(need_json=True))
    finally:
        c.close()
    assert result.model.model_id == "m1:free"
    assert "m0:free" in r.demoted


# ------------------------------------- 68: headlines read as leaks
@pytest.mark.parametrize("headline", [
    "Inflation erodes consumer buying power, denting EV demand",
    "ARK's portfolio value slides as Tesla falls 6%",
    "Cash: Tesla's hoard grows to $37bn",
    "Hedge funds' positions: Tesla shorts rise",
    "Net liquidation of Tesla stake by fund",
    "Tesla's account balance with suppliers questioned",
])
def test_ordinary_headlines_were_refused_as_account_state(headline):
    """None of the bare-phrase patterns required a number, so these were
    refused, logged at ERROR as a caller defect, and counted as a leak on the
    dashboard."""
    assert leaks_account_state(headline) == ""


@pytest.mark.parametrize("text", [
    "buying power 1200",
    "buying_power=5539.73",
    '{"buying_power": 5539.73}',
    "cost $1,200 exceeds buying power $5,539",
    "buying_power=np.float64(5539.73)",
    "net liquidation 5000",
    "net_liquidation: 5000",
    "portfolio value $5,000",
    "account value $4,812.50",
    "account_balance=4812.5",
    "cash: 4812.50",
    '{"cash": 5539.73}',
    "cash=-12.5",
    "open positions: 3",
    '{"open_positions": 2}',
    "positions=[Position(symbol='TSLA')]",
    '{"positions": [{"symbol": "TSLA"}]}',
])
def test_every_shape_this_codebase_writes_account_state_in_is_still_refused(text):
    """Requirement zero: narrowing the patterns must not open a real leak.
    These are the repr, JSON and risk-message shapes found in ``src``."""
    assert leaks_account_state(text)


# ------------------------------------ 72: the reset header nobody read
@respx.mock
def test_the_rate_limit_reset_header_was_dropped_by_the_client(client, ledger):
    """``_post`` returned only the body, so the provider's reset time never
    reached the ledger and every daily 429 blocked until UTC midnight."""
    reset = T0 + dt.timedelta(hours=5)
    respx.post(ENDPOINT).mock(return_value=httpx.Response(
        429, text='{"error":{"message":"Rate limit exceeded: free-models-per-day"}}',
        headers={"X-RateLimit-Reset": str(int(reset.timestamp() * 1000))}))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=client.as_callable())
    assert ledger.reset_at("openrouter", T0) == reset


@respx.mock
def test_a_reset_inside_an_error_body_reaches_the_router(client):
    reset_ms = str(int((T0 + dt.timedelta(hours=2)).timestamp() * 1000))
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json={"error": {
        "code": 429, "message": "Rate limit exceeded: free-models-per-day",
        "metadata": {"headers": {"X-RateLimit-Reset": reset_ms}}}}))
    status, content, _, _ = client.call(FREE, "hello")
    assert status == 429
    assert reset_ms in content and "per-day" in content


# ------------------------------------- 73: a reader that did not exist
def test_client_refusals_claimed_a_dashboard_reader_that_did_not_exist():
    """``OpenRouterClient.refusals`` said "Read by the dashboard" and nothing in
    ``src`` reads it; the dashboard counts ``AgentPanel.refusals``. A claimed
    reader either exists or is not claimed."""
    src = Path(__file__).resolve().parents[1] / "src"
    doc = (src / "tbot/llm/client.py").read_text()
    field_doc = doc[doc.index("    refusals: list[str]"):]
    field_doc = field_doc[: field_doc.index('"""', field_doc.index('"""') + 3)]
    readers = [p for p in src.rglob("*.py")
               if p.name != "client.py" and "client.refusals" in p.read_text()]
    if not readers:
        assert "dashboard" not in field_doc.lower(), field_doc
