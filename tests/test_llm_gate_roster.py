"""Which models may be called, at what price, and what their answers mean.

Build group L1 LLM-GATE, the roster half. A model is pinned by its exact id and
price; a sibling one word away costs ten times as much; a free model trains on the
prompt; and a model that answers is not necessarily the model that was asked.
Every test is named after the mistake it prevents and was mutation-proven.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import pathlib
from types import MappingProxyType

import httpx
import pytest
import respx
from _llm_gate_support import (
    CHAT_URL,
    DECISION_URL,
    JEV,
    MIMO,
    build_rig,
    chat_body,
    chat_reply_body,
    chat_request,
    decision_reply_body,
    egress_request,
    et,
)

from tbot.llm.catalog import (
    ModelCatalog,
    fetch_pinned_listing,
    parse_free_models,
)
from tbot.llm.client import OpenRouterClient, ReplyStatus
from tbot.llm.decision import Choice, DecisionClient, DecisionRequest, DecisionStatus
from tbot.llm.gate import Refusal
from tbot.llm.hours import Use
from tbot.llm.pinned import (
    LIVE_MODEL_IDS,
    PINNED,
    ListedPrice,
    ListingStatus,
    PinnedModel,
    Route,
    compare_listing,
    lookup,
)
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import NOT_SENT, FreeFirstRouter, ModelSpec, RouterError, classify_error

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
LISTING_URL = "https://openrouter.ai/api/v1/models"
FLASH = "xiaomi/mimo-v2.6-flash"


def _pin(**over) -> dict:
    base = {"model_id": "x/y", "route": Route.CHAT, "rate_in_micro_per_mtok": 1,
            "rate_out_micro_per_mtok": 1, "context": 1000, "max_out": 100, "live": True,
            "served_ids": frozenset({"x/y"}), "reasoning": "off", "listing_required": True,
            "price_verified": False}
    return {**base, **over}


def _listing_body(*entries) -> dict:
    return {"data": [{"id": i, "pricing": {"prompt": p, "completion": c}}
                     for i, p, c in entries]}


# ------------------------------------------------------------------ the pin table
def test_a_paid_model_spec_defaulted_to_free_and_booked_no_spend(tmp_path, monkeypatch):
    PinnedModel(**_pin())                                 # the control: this one is valid
    for bad in (_pin(rate_in_micro_per_mtok=0), _pin(model_id="x/y:free"),
                _pin(rate_in_micro_per_mtok=1.5), _pin(rate_out_micro_per_mtok=-1),
                _pin(rate_in_micro_per_mtok=True), _pin(served_ids=frozenset()),
                _pin(route="chat"), _pin(model_id="")):
        with pytest.raises(ValueError):
            PinnedModel(**bad)
    assert PinnedModel(**_pin(rate_out_micro_per_mtok=0)).rate_out_micro_per_mtok == 0, \
        "a free OUTPUT is Jev's price; only a free input is refused"

    rig = build_rig(tmp_path, monkeypatch)
    assert rig.gate.admit(egress_request(free=True)).refusal is Refusal.MODEL_PIN_MISMATCH
    assert rig.gate.admit(egress_request(rate_in_micro=0, rate_out_micro=0)).refusal is \
        Refusal.MODEL_PIN_MISMATCH
    assert rig.gate.admit(egress_request(rate_in_micro=None)).refusal is \
        Refusal.MODEL_PIN_MISMATCH, "an unknown price is not the pinned price"
    assert rig.gate.admit(egress_request(route=Route.DECISION)).refusal is \
        Refusal.MODEL_PIN_MISMATCH
    assert rig.rows("state='RESERVED'") == []
    # The old layer's spec, free by default, carrying the pinned id, is the LEGACY use.
    client = OpenRouterClient("k", rig.gate, timeout_s=2.0)
    try:
        assert client.call(ModelSpec(MIMO, "openrouter", free=True), "headline") == \
            (NOT_SENT, "gate: LEGACY_USE", 0, 0)
    finally:
        client.close()


@respx.mock
def test_a_paid_call_was_refused_by_the_free_tier_daily_cap(tmp_path, monkeypatch):
    old = QuotaLedger(tmp_path / "q.sqlite3",
                      quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    day = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)
    for _ in range(60):
        old.record("openrouter", day)
    assert old.available("openrouter", day)[0] is False, "the free allowance is spent"
    old.close()

    rig = build_rig(tmp_path, monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        assert client.send(chat_request()).status is ReplyStatus.OK
    finally:
        client.close()

    for name in ("gate", "spend", "egress", "decision", "budget", "breaker", "pinned",
                 "hours", "parse", "prompt_shape"):
        tree = ast.parse((SRC / "llm" / f"{name}.py").read_text())
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module, *[f"{node.module}.{a.name}" for a in node.names]]
            elif isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            bad = [m for m in modules if m in ("tbot.llm.router", "tbot.llm.quota")
                   or m.startswith(("tbot.llm.router.", "tbot.llm.quota."))]
            assert not bad, f"{name}.py imports the free tier's machinery: {bad}"


def test_the_catalogue_refresh_removed_the_pinned_model(monkeypatch):
    snapshot = dict(PINNED)
    assert isinstance(PINNED, MappingProxyType)
    with pytest.raises(TypeError):
        PINNED["xiaomi/mimo-v2.6-pro"] = None          # type: ignore[index]
    with pytest.raises(TypeError):
        del PINNED[MIMO]                                # type: ignore[attr-defined]
    with pytest.raises(dataclasses.FrozenInstanceError):
        PINNED[MIMO].rate_in_micro_per_mtok = 1        # type: ignore[misc]
    assert not [i for i in PINNED if i.endswith(":free")]

    # A listing that carries the pinned ids at a price of zero is not a free model.
    zero = {"prompt": "0", "completion": "0"}
    payload = {"data": [{"id": MIMO, "pricing": zero}, {"id": JEV, "pricing": zero},
                        {"id": "vendor/free-one:free", "pricing": zero}]}
    assert {m.model_id for m in parse_free_models(payload)} == {"vendor/free-one:free"}

    # A refresh replaces the old layer's roster and cannot reach the pin.
    seed = [ModelSpec("vendor/old:free", "openrouter")]
    catalog = ModelCatalog(api_key="k", seed=seed)
    fresh = [ModelSpec("vendor/new:free", "openrouter")]
    monkeypatch.setattr("tbot.llm.catalog.fetch_free_models", lambda **kw: fresh)
    catalog.refresh(dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC), force=True)
    assert [m.model_id for m in catalog.models] == ["vendor/new:free"]
    assert dict(PINNED) == snapshot and MIMO not in {m.model_id for m in catalog.models}


def test_enabling_paid_for_one_model_enabled_every_paid_model(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, llm_jev_enabled=False)
    assert rig.gate.admit(egress_request(model_id=MIMO, call_key="m")).ok
    off = rig.gate.admit(egress_request(model_id=JEV, call_key="j"))
    assert (off.ok, off.refusal) == (False, Refusal.SHADOW_OFF) and "switched off" in off.detail
    other = build_rig(tmp_path / "other", monkeypatch, llm_mimo_enabled=False)
    assert other.gate.admit(egress_request(model_id=MIMO, call_key="m")).refusal is \
        Refusal.SHADOW_OFF
    assert other.gate.admit(egress_request(model_id=JEV, call_key="j")).ok
    # Enabling MiMo Pro does not enable the study's Flash, which is a different model.
    study = rig.gate.admit(egress_request(model_id=FLASH, call_key="f"))
    assert (study.ok, study.refusal) == (False, Refusal.MODEL_STUDY_ONLY)
    assert {MIMO, JEV} == LIVE_MODEL_IDS


def test_a_free_model_answered_a_question_meant_for_the_pinned_one(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    for free in (MIMO + ":free", "inclusionai/ling-3.0-flash-fin:free", "openrouter/free"):
        request = dataclasses.replace(egress_request(call_key="x"), model_id=free,
                                      body=chat_body(model_id=free))
        admission = rig.gate.admit(request)
        assert (admission.ok, admission.refusal) == (False, Refusal.MODEL_NOT_PINNED), free


@pytest.mark.parametrize("sibling", [
    " xiaomi/mimo-v2.6-pro", "xiaomi/mimo-v2.6-pro ", "XIAOMI/MIMO-V2.6-PRO",
    "xiaomi/mimo-v2.6-pro-ultraspeed", "xiaomi/mimo-v2.6", "xiaomi/mimo-v2.6-pro:free",
    "~xiaomi/mimo-v2.6-pro", "xiaomi/mimo-v2.6-proX", "mimo-v2.6-pro", "xiaomi/MiMo-v2.6-Pro",
])
def test_a_ten_times_dearer_sibling_was_accepted_as_the_model(tmp_path, monkeypatch, sibling):
    assert lookup(sibling) is None, "lookup is by the exact string"
    rig = build_rig(tmp_path, monkeypatch)
    request = dataclasses.replace(egress_request(), model_id=sibling,
                                  body=chat_body(model_id=sibling))
    assert rig.gate.admit(request).refusal is Refusal.MODEL_NOT_PINNED
    assert lookup(MIMO) is PINNED[MIMO]
    assert lookup(None) is None and lookup(5) is None and lookup(b"xiaomi") is None


@pytest.mark.parametrize("alias", [
    "typesafe/jev-latest", "~typesafe/jev-latest", "jev-latest", "typesafe/jev-1.13",
    "jev-1.13", "jev-1.13-20260917", "typesafe/jev-1.13-20260917 ", "TYPESAFE/JEV-1.13-20260917",
    "typesafe/jev-1.13-20260918",
])
def test_an_alias_model_id_reached_the_decision_endpoint(tmp_path, monkeypatch, alias):
    assert lookup(alias) is None
    rig = build_rig(tmp_path, monkeypatch)
    request = egress_request(model_id=JEV)
    request = dataclasses.replace(request, model_id=alias,
                                  body={**request.body, "model": alias})
    assert rig.gate.admit(request).refusal is Refusal.MODEL_NOT_PINNED
    assert lookup(JEV) is PINNED[JEV]


# --------------------------------------------------------------- who answered
@respx.mock
def test_the_model_that_answered_was_not_the_model_that_was_asked_for(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(served=FLASH, provider="Elsewhere")))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        reply = client.send(chat_request(call_key="served-1"))
    finally:
        client.close()
    assert reply.status is ReplyStatus.SERVED_MODEL_MISMATCH and reply.content == ""
    assert reply.model_id == MIMO and reply.served_model == FLASH
    row = rig.rows()[0]
    assert (row["model_id"], row["served_model"], row["served_provider"]) == (
        MIMO, FLASH, "Elsewhere"), "the served column holds what the reply said"
    assert rig.states()[f"model/{MIMO}/SERVED_MISMATCH"]
    assert rig.gate.admit(egress_request(call_key="served-2")).refusal is Refusal.MODEL_PAUSED
    assert rig.gate.admit(egress_request(model_id=JEV, call_key="j")).ok, \
        "one model's mismatch pauses that model only"

    # A reply that names no model is unknown: NULL, never the requested id.
    quiet = build_rig(tmp_path / "quiet", monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(served=None, provider=None)))
    client = OpenRouterClient("k", quiet.gate, timeout_s=5.0)
    try:
        assert client.send(chat_request(call_key="quiet-1")).status is ReplyStatus.OK
    finally:
        client.close()
    row = quiet.rows()[0]
    assert row["served_model"] is None and row["served_provider"] is None
    assert quiet.states() == {}


def test_a_data_policy_404_was_read_as_a_removed_model(tmp_path):
    policy = "No endpoints found that match your data policy"
    for status in (404, 400):
        assert classify_error(status, policy) == "policy", status
    for text in ("data_collection is set to deny", "privacy settings exclude every provider",
                 "No allowed providers are available"):
        assert classify_error(404, text) == "policy", text
    # The generic branches are unchanged.
    assert classify_error(404, "No endpoints found for xiaomi/mimo-v2.6-pro") == "model"
    assert classify_error(404, "model not found") == "model"
    assert classify_error(404, "Cannot POST /api/v1/systemone") == "endpoint"
    assert classify_error(422, "bad body") == "invalid"
    assert classify_error(401, "") == "auth" and classify_error(402, "") == "payment"

    # The old router benches such a model for the market date, not for twenty minutes.
    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    router = FreeFirstRouter(ledger=ledger, models=[ModelSpec("m0:free", "openrouter")])
    now = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)           # 10:00 Eastern
    with pytest.raises(RouterError):
        router.complete("hi", now=now, call=lambda model, prompt: (404, policy, 0, 0))
    assert router.demoted["m0:free"] > now + dt.timedelta(hours=13)
    ledger.close()


@respx.mock
def test_a_data_policy_404_on_the_pinned_route_pauses_the_model_for_the_date(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(
        404, json={"error": {"message": "No endpoints found that match your data policy"}}))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        assert client.send(chat_request(call_key="p-1")).status is ReplyStatus.HTTP_ERROR
        assert client.send(chat_request(call_key="p-2")).refusal is Refusal.MODEL_PAUSED
    finally:
        client.close()
    assert route.call_count == 1
    assert rig.states()[f"model/{MIMO}/POLICY"]
    body = json.loads(route.calls[0].request.content)
    assert body["provider"] == {"data_collection": "deny"}, "never relaxed to make it work"


@respx.mock
def test_one_empty_answer_took_the_only_model_out_for_twenty_minutes(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, llm_cap_news=30, llm_news_per_hour_cap=30)
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        for i, (content, finish) in enumerate(
                [("", "stop"), ("", "length"), ("sorry, I can't help", "stop"),
                 ('{"direction":"up"', "length"), ("", "stop")]):
            respx.post(CHAT_URL).mock(return_value=httpx.Response(
                200, json=chat_reply_body(content, finish=finish)))
            client.send(chat_request(call_key=f"e-{i}"))
        # Five bad answers: the model is neither paused nor benched, and the breaker
        # (which counts the HOST's health) has no failure on it.
        assert rig.states() == {}
        assert rig.breaker.snapshot() == {}
        respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
        assert client.send(chat_request(call_key="e-ok")).status is ReplyStatus.OK
    finally:
        client.close()


@respx.mock
def test_a_pinned_model_missing_from_the_catalogue_was_retried_forever(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(3, 0))        # not hour-gated: 03:00
    respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json=_listing_body(
        ("some/other-model", "0.000001", "0.000002"))))
    prices = fetch_pinned_listing(rig.gate, [PINNED[MIMO], PINNED[JEV]])
    assert prices == {}, "neither pinned id was listed"
    assert rig.states() == {f"model/{MIMO}/PINNED_MISSING": "PINNED_MISSING_FROM_LISTING"}, \
        "MiMo is paused; Jev only flags, because its pin does not require the listing"
    rig.clock.set(et(10, 0))
    assert rig.gate.admit(egress_request(call_key="m")).refusal is Refusal.MODEL_PAUSED
    assert rig.gate.admit(egress_request(model_id=JEV, call_key="j")).ok


@respx.mock
def test_a_listing_that_could_not_be_read_pauses_nothing(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    respx.get(LISTING_URL).mock(return_value=httpx.Response(500))
    assert fetch_pinned_listing(rig.gate, [PINNED[MIMO]]) is None
    respx.get(LISTING_URL).mock(side_effect=httpx.ConnectError("no route"))
    assert fetch_pinned_listing(rig.gate, [PINNED[MIMO]]) is None
    respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json=_listing_body(
        (MIMO, "not a price", "0.00000087"))))
    assert fetch_pinned_listing(rig.gate, [PINNED[MIMO]]) == {MIMO: None}
    assert rig.states() == {}, "unverifiable is not missing"


@respx.mock
def test_a_listed_price_drift_pauses_the_model_and_a_matching_one_does_not(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    ok = _listing_body((MIMO, "0.000000435", "0.00000087"), (JEV, "0.000000042", "0"))
    respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json=ok))
    prices = fetch_pinned_listing(rig.gate, [PINNED[MIMO], PINNED[JEV]])
    assert prices[MIMO] == ListedPrice(435_000, 870_000) and prices[JEV] == ListedPrice(42_000, 0)
    assert rig.states() == {}
    # Within five percent is not drift; more than five percent on either rate is.
    assert compare_listing(PINNED[MIMO], {MIMO: ListedPrice(456_000, 870_000)}).status is \
        ListingStatus.OK
    assert compare_listing(PINNED[MIMO], {MIMO: ListedPrice(457_000, 870_000)}).status is \
        ListingStatus.DRIFT
    assert compare_listing(PINNED[JEV], {JEV: ListedPrice(42_000, 1)}).status is \
        ListingStatus.DRIFT, "a free output that is no longer free"
    assert compare_listing(PINNED[MIMO], None).status is ListingStatus.UNVERIFIABLE
    assert compare_listing(PINNED[MIMO], {}).status is ListingStatus.MISSING

    drift = _listing_body((MIMO, "0.00000050", "0.00000087"))
    respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json=drift))
    fetch_pinned_listing(rig.gate, [PINNED[MIMO]])
    assert rig.states()[f"model/{MIMO}/PRICE_DRIFT"]
    assert rig.gate.admit(egress_request(call_key="drifted")).refusal is Refusal.MODEL_PAUSED


@respx.mock
def test_a_revoked_key_retried_every_cycle(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(
        401, json={"error": {"message": "User not found."}}))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        first = client.send(chat_request(call_key="a1"))
        assert first.status is ReplyStatus.HTTP_ERROR and first.http_status == 401
        assert rig.states()["account/account/AUTH_REJECTED"]
        # An hour's pause: not a request a cycle.
        assert client.send(chat_request(call_key="a2")).refusal is Refusal.ACCOUNT_PAUSED
        rig.clock.set(et(10, 59))
        assert client.send(chat_request(call_key="a3")).refusal is Refusal.ACCOUNT_PAUSED
        assert route.call_count == 1
        # After the hour, ONE probe goes out; if it is rejected again the hour restarts.
        rig.clock.set(et(11, 1))
        assert client.send(chat_request(call_key="a4")).http_status == 401
        assert route.call_count == 2
        rig.clock.set(et(11, 30))
        assert client.send(chat_request(call_key="a5")).refusal is Refusal.ACCOUNT_PAUSED
        rig.clock.set(et(12, 2))
        route.mock(return_value=httpx.Response(200, json=chat_reply_body()))
        assert client.send(chat_request(call_key="a6")).status is ReplyStatus.OK
    finally:
        client.close()
    assert rig.rows("call_key='a1'")[0]["state"] == "RELEASED", "a rejected key books nothing"


@respx.mock
def test_a_run_of_5xx_kept_booking_requests(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(502, text="bad gateway"))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        replies = [client.send(chat_request(call_key=f"g{i}")) for i in range(4)]
    finally:
        client.close()
    assert [r.status for r in replies[:3]] == [ReplyStatus.HTTP_ERROR] * 3
    assert replies[3].refusal is Refusal.BREAKER_OPEN
    assert route.call_count == 3, "the fourth request never left the machine"
    states = [r["state"] for r in rig.rows()]
    assert states.count("RESERVED") == 3 and states.count("REFUSED") == 1, \
        "a 5xx may have been billed, so it stays booked at its reservation"


@respx.mock
def test_a_fallback_model_answer_was_graded_as_the_primary_models(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(served="inclusionai/ling-3.0-flash-fin:free")))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        reply = client.send(chat_request(call_key="fb-1"))
    finally:
        client.close()
    assert reply.model_id == MIMO, "the reply always names the REQUESTED model"
    assert reply.status is ReplyStatus.SERVED_MODEL_MISMATCH and reply.content == ""
    # And there is no rotation to fall back through: no loop over a list of models.
    offenders = []
    for name in ("egress", "client", "decision", "gate"):
        for node in ast.walk(ast.parse((SRC / "llm" / f"{name}.py").read_text())):
            if isinstance(node, (ast.For, ast.comprehension)):
                text = f"{ast.unparse(node.target)} in {ast.unparse(node.iter)}".lower()
                if "model" in text or "candidates" in text or "roster" in text:
                    offenders.append(f"{name}.py:{getattr(node, 'lineno', '?')}: {text}")
    assert not offenders, offenders


@respx.mock
def test_a_decision_answer_was_booked_under_the_chat_models_id(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    respx.post(DECISION_URL).mock(return_value=httpx.Response(200, json=decision_reply_body()))
    chat = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    decision = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        # The call key carries the model id (market date, model, use, subject, prompt
        # version, attempt), so the same subject asked of both models is two rows.
        assert chat.send(chat_request(call_key=f"{MIMO}|subject-1|v1|1")).status is \
            ReplyStatus.OK
        out = decision.send(DecisionRequest(
            PINNED[JEV], Use.NEWS, f"{JEV}|subject-1|v1|1", "TSLA deliveries beat",
            {"direction": Choice("which way?", {"up": "rises", "down": "falls",
                                                "unclear": "no effect"})}))
        assert out.status is DecisionStatus.ANSWERED
    finally:
        chat.close()
        decision.close()
    # The same subject key, asked of both models: two rows, each under its own id, price
    # and route, because the call key's model is part of the key's meaning.
    rows = {r["model_id"]: r for r in rig.rows()}
    assert set(rows) == {MIMO, JEV}
    assert (rows[MIMO]["route"], rows[MIMO]["rate_out_micro"]) == ("chat", 870_000)
    assert (rows[JEV]["route"], rows[JEV]["rate_out_micro"]) == ("decision", 0)
    assert rows[JEV]["served_model"] == JEV and rows[MIMO]["served_model"] == MIMO


def test_the_refusal_vocabulary_is_closed():
    expected = {
        "NAIVE_TIMESTAMP", "CALENDAR_UNREADABLE", "NO_SESSION", "NOT_RTH",
        "OUTSIDE_USE_WINDOW", "KILL_FILE", "NOT_OWNER", "SHADOW_OFF", "LEGACY_USE",
        "DENY_ALL", "NO_PLAN", "PLAN_LATE", "PLAN_NOT_ARMED", "MODEL_NOT_PINNED",
        "MODEL_STUDY_ONLY", "MODEL_PIN_MISMATCH", "MODEL_PAUSED", "ACCOUNT_PAUSED",
        "ROUTE_PAUSED", "BREAKER_OPEN", "PROMPT_OVER_BUDGET", "NO_CALL_KEY", "ALREADY_ASKED",
        "ATTEMPTS_EXHAUSTED", "USE_CAP", "HOURLY_CAP", "DAY_CALLS", "DAY_TOKENS", "DAY_USD",
        "MONTH_USD", "LEDGER_UNAVAILABLE", "LEDGER_BUSY", "BODY_KEY_NOT_ALLOWED", "NO_TICKET",
        "REASONING_NOT_OFF", "CLOCK_SKEW"}
    assert {r.name for r in Refusal} == expected
    assert all(r.name == r.value for r in Refusal)
    from tbot.llm.spend import SPEND_REFUSALS

    assert expected >= SPEND_REFUSALS, "the ledger can only give a reason the gate has"
