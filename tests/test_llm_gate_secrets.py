"""No key in a repr or a log line, no figure in a refusal, no identity on the wire.

Build group L1 LLM-GATE, the secrets half (CLAUDE.md: every prompt is public;
outbound requests carry no identity). Every test is named after the mistake it
prevents and was mutation-proven.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import subprocess
import sys

import httpx
import pytest
import respx
from _llm_gate_support import (
    CHAT_URL,
    DECISION_URL,
    JEV,
    build_rig,
    chat_reply_body,
    chat_request,
)
from _permissive_gate import PermissiveTestGate

from tbot import app
from tbot.agents.panel import AgentPanel
from tbot.llm.catalog import ModelCatalog
from tbot.llm.client import (
    ACCOUNT_PATTERN_NAMES,
    MIN_SECRET_LEN,
    OpenRouterClient,
    leak_report,
    redact,
)
from tbot.llm.decision import Choice, DecisionClient, DecisionRequest
from tbot.llm.gate import resolve_shadow_key
from tbot.llm.hours import Use
from tbot.llm.pinned import PINNED
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import FreeFirstRouter, ModelSpec

# Ambient model keys before collection that src does NOT read, to prove the belt blanks them (D1)
os.environ["OPENROUTER_STUDY_KEY"] = "dummy-study-key"
os.environ["TYPESAFE_DUMMY"] = "dummy-typesafe-key"

KEY = "sk-or-v1-0123456789abcdef-TOPSECRET-VALUE"


# ------------------------------------------------------------------ one minimum
def test_a_seven_character_credential_was_left_in_a_prompt():
    assert app._MIN_SCRUBBED_LEN == MIN_SECRET_LEN == 6, \
        "the bot's scrub list and the client's scrub must be the same length"
    for secret in ("abc123", "abcd123", "abcde123", "x" * 40):
        prompt = f"the key is {secret} please"
        assert secret not in redact(prompt, [secret]), len(secret)
    assert redact("short abcde here", ["abcde"]) == "short abcde here", \
        "five characters is not a credential: scrubbing it would mangle ordinary words"
    secrets = app._prompt_secrets({"WEBULL_APP_KEY": "abc1234", "WEBULL_REGION": "us"}, "")
    assert "abc1234" in secrets and "us" not in secrets


# --------------------------------------------------------------- reprs and logs
def test_the_openrouter_key_was_in_a_repr_or_a_log_line(tmp_path):
    gate = PermissiveTestGate()
    client = OpenRouterClient(KEY, gate, secrets=(KEY,))
    decision = DecisionClient(KEY, gate, secrets=(KEY,))
    catalog = ModelCatalog(api_key=KEY)
    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    panel = AgentPanel(router=FreeFirstRouter(ledger=ledger), call=client.as_callable(),
                       catalog=catalog)
    try:
        for thing in (client, decision, catalog, panel, client._egress, decision._egress):
            assert KEY not in repr(thing) and KEY not in str(thing), type(thing).__name__
            assert "TOPSECRET" not in repr(thing)
    finally:
        client.close()
        decision.close()
        ledger.close()


@pytest.mark.parametrize("case", [
    "ok", "401", "402", "429", "500", "timeout", "connect", "malformed", "account-state",
])
@respx.mock
def test_no_log_line_names_the_key_after_any_failure_class(tmp_path, monkeypatch, caplog, case):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL)
    if case == "ok":
        route.mock(return_value=httpx.Response(200, json=chat_reply_body()))
    elif case in ("401", "402", "429", "500"):
        route.mock(return_value=httpx.Response(
            int(case), text=f"error from the provider; your key {KEY} is rejected"))
    elif case == "timeout":
        route.mock(side_effect=httpx.ReadTimeout(f"timed out calling with {KEY}"))
    elif case == "connect":
        route.mock(side_effect=httpx.ConnectError(f"no route; Authorization: Bearer {KEY}"))
    elif case == "malformed":
        route.mock(return_value=httpx.Response(200, text=f"not json {KEY}"))
    request = chat_request(call_key=f"log-{case}",
                           user="- buying power 1200 and a recall"
                           if case == "account-state" else "- a plain headline")
    client = OpenRouterClient(KEY, rig.gate, timeout_s=5.0, secrets=(KEY,))
    with caplog.at_level(logging.DEBUG):
        try:
            client.send(request)
            client.call(ModelSpec("m/x:free", "openrouter"), "hello")
        finally:
            client.close()
    for record in caplog.records:
        text = record.getMessage() + (record.exc_text or "") + str(record.args)
        assert KEY not in text and "TOPSECRET" not in text, record.name


def test_httpx_and_httpcore_loggers_were_left_at_debug():
    code = (
        "import logging\n"
        "for name in ('httpx', 'httpcore'):\n"
        "    logging.getLogger(name).setLevel(logging.DEBUG)\n"
        "import tbot.llm.client\n"
        "print([logging.getLogger(n).level for n in ('httpx', 'httpcore')])\n"
        "logging.getLogger('httpx').setLevel(logging.ERROR)\n"
        "import importlib; importlib.reload(tbot.llm.client)\n"
        "print([logging.getLogger(n).level for n in ('httpx', 'httpcore')])\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          timeout=180, check=False)
    first, second = done.stdout.strip().splitlines()
    assert first == "[20, 20]", (done.stdout, done.stderr)
    assert second == "[40, 20]", "a stricter level is left alone"


def test_the_model_gate_silenced_the_bots_request_log():
    code = (
        "import logging, sys\n"
        "import httpx\n"
        "import tbot.app\n"
        "from tbot.app import configure_logging\n"
        "configure_logging()\n"
        "transport = httpx.MockTransport(lambda req: httpx.Response(200, text='ok'))\n"
        "with httpx.Client(transport=transport) as client:\n"
        "    client.get('http://test/api')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          timeout=180, check=False)
    assert "HTTP Request:" in done.stderr or "HTTP Request:" in done.stdout, (done.stdout, done.stderr)


# --------------------------------------------------------------- the refusal log
def test_a_refusal_log_line_named_the_figure(caplog, tmp_path):
    leaky = "headline: buying power 1200 and a recall"
    gate = PermissiveTestGate()
    client = OpenRouterClient("k", gate)
    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    panel = AgentPanel(router=FreeFirstRouter(ledger=ledger), call=lambda m, p: (200, "{}", 1, 1))
    try:
        with caplog.at_level(logging.DEBUG):
            status, content, _, _ = client.call(ModelSpec("m/x:free", "openrouter"), leaky)
            panel._ask(leaky, dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC), 5.0)
    finally:
        client.close()
        ledger.close()
    assert status == 0 and content.startswith("refused: prompt contains account state (buying_power:")
    assert gate.admitted == [], "nothing was sent"
    assert re.fullmatch(r"buying_power:[0-9a-f]{8}", client.refusals[-1])
    refusal_lines = [r for r in caplog.records if "account state" in r.getMessage()]
    assert len(refusal_lines) == 2, "one from the client and one from the panel"
    for record in refusal_lines:
        assert "1200" not in record.getMessage() and "buying power" not in record.getMessage()
        assert "buying_power" in record.getMessage()
    assert "1200" not in content and "1200" not in " ".join(client.refusals)
    assert leak_report("equity: 5539") == leak_report("equity: 5539")
    assert leak_report("equity: 5539") != leak_report("equity: 7539"), \
        "the hash follows the matched text, so repeated refusals can be correlated"
    assert "5539" not in leak_report("equity: 5539")
    assert leak_report("an ordinary headline") == ""
    assert len(ACCOUNT_PATTERN_NAMES) == len(set(ACCOUNT_PATTERN_NAMES))


def test_an_account_state_decision_refusal_names_a_pattern_and_never_the_figure(caplog):
    client = DecisionClient("k", PermissiveTestGate())
    request = DecisionRequest(PINNED[JEV], Use.NEWS, "k1", "cash: 5539.73 at the open",
                              {"d": Choice("which way?", {"up": "a", "down": "b"})})
    with caplog.at_level(logging.DEBUG):
        reply = client.send(request)
    client.close()
    assert reply.detail.startswith("cash_value:")
    assert all("5539" not in r.getMessage() for r in caplog.records)
    assert all("5539" not in entry for entry in client.refusals)


# --------------------------------------------------------- the environment
def test_no_test_could_see_an_openrouter_key(tmp_path):
    import importlib

    try:
        conftest = importlib.import_module("tests.conftest")
    except ImportError:
        conftest = importlib.import_module("conftest")
    names = conftest.model_key_names({
        "OPENROUTER_STUDY_KEY": "sekrit", "TYPESAFE_TOKEN": "x", "PATH": "/bin",
        "OPENROUTERX_NOT_ONE": "y", "MY_OPENROUTER_API_KEY": "z"})
    assert {"OPENROUTER_STUDY_KEY", "TYPESAFE_TOKEN", "OPENROUTER_API_KEY",
            "OPENROUTER_SHADOW_KEY", "TYPESAFE_API_KEY"} <= set(names)
    assert "PATH" not in names

    # And in the running test the belt really is on: every such name is present and empty.
    assert os.environ.get("OPENROUTER_STUDY_KEY") == "", "belt must blank unread OPENROUTER_* keys"
    assert os.environ.get("TYPESAFE_DUMMY") == "", "belt must blank unread TYPESAFE_* keys"
    for name in conftest.model_key_names(os.environ):
        assert os.environ.get(name, "") == "", name
    from dotenv import load_dotenv

    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENROUTER_SHADOW_KEY=from-the-dotenv\nTYPESAFE_API_KEY=also\n")
    load_dotenv(dotenv)
    assert os.environ["OPENROUTER_SHADOW_KEY"] == "", "load_dotenv fills only absent names"
    assert resolve_shadow_key(os.environ) == ""


def test_the_shadow_key_was_the_bots_key():
    assert resolve_shadow_key({}) == ""
    assert resolve_shadow_key({"OPENROUTER_API_KEY": "the-bots-key"}) == "", \
        "no fallback to the bot's own key"
    assert resolve_shadow_key({"OPENROUTER_SHADOW_KEY": "the-bots-key",
                               "OPENROUTER_API_KEY": "the-bots-key"}) == ""
    assert resolve_shadow_key({"OPENROUTER_SHADOW_KEY": "  ", "OPENROUTER_API_KEY": "k"}) == ""
    assert resolve_shadow_key({"OPENROUTER_SHADOW_KEY": "sidecar-key",
                               "OPENROUTER_API_KEY": "the-bots-key"}) == "sidecar-key"
    assert resolve_shadow_key({"OPENROUTER_SHADOW_KEY": " sidecar-key \n"}) == "sidecar-key"
    assert resolve_shadow_key({"OPENROUTER_SHADOW_KEY": "sidecar-key"}) == "sidecar-key"


@respx.mock
def test_the_wire_shows_only_allow_listed_headers_on_both_routes(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    chat = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    decision_route = respx.post(DECISION_URL).mock(return_value=httpx.Response(200, json={}))
    c = OpenRouterClient(KEY, rig.gate, timeout_s=5.0)
    d = DecisionClient(KEY, rig.gate, timeout_s=5.0)
    try:
        c.send(chat_request(call_key="w1"))
        d.send(DecisionRequest(PINNED[JEV], Use.NEWS, "w2", "state",
                               {"d": Choice("which?", {"up": "a", "down": "b"})}))
    finally:
        c.close()
        d.close()
    housekeeping = {"host", "content-length", "accept-encoding", "connection", "user-agent"}
    for call in (chat.calls[0], decision_route.calls[0]):
        names = {k.lower() for k in call.request.headers} - housekeeping
        assert names == {"authorization", "content-type", "accept"}, names
        assert call.request.headers["authorization"] == f"Bearer {KEY}"
        assert "user" not in json.loads(call.request.content), "no user field on either route"
