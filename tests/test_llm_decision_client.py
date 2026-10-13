"""A decision model answers a typed question, and anything else is REVIEW.

Build group L1 LLM-GATE, the decision client. A parse failure is never a trade
(CLAUDE.md section 3), a model has no field in which to express a number that
becomes one, and a route that fails is paused rather than worked around.

The reply shapes below are the ones observed in the single live probe of 4 Oct
2026 (the NOT VERIFIED block in ``tbot/llm/decision.py`` lists what is documented
only). Every test is named after the mistake it prevents and was mutation-proven.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import pathlib
import re

import httpx
import pytest
import respx
from _llm_gate_support import (
    DECISION_URL,
    JEV,
    MIMO,
    MON,
    build_rig,
    decision_reply_body,
    et,
)
from _permissive_gate import PermissiveTestGate

from tbot.llm.decision import (
    VOCABULARY,
    Choice,
    DecisionAnswer,
    DecisionClient,
    DecisionRequest,
    DecisionStatus,
    Noul,
    ReviewReason,
    Score,
)
from tbot.llm.gate import Refusal
from tbot.llm.hours import Use
from tbot.llm.pinned import ENDPOINTS, PINNED, Route

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
ALPHA_URL = "https://openrouter.ai/api/alpha/decisions"
DIRECTION = Choice("Which way will TSLA move over the next two hours?",
                   {"up": "rises", "down": "falls", "unclear": "no clear effect"})
ON_TOPIC = Noul("Is the story about Tesla itself?")


def _request(key: str = "d1", use: Use = Use.NEWS, state: str = "TSLA deliveries beat",
             **questions) -> DecisionRequest:
    return DecisionRequest(PINNED[JEV], use, key, state, questions or {"direction": DIRECTION})


def _both(key: str = "d1") -> DecisionRequest:
    """The probe's own request: a choice and a yes/no, asked together."""
    return _request(key, direction=DIRECTION, on_topic=ON_TOPIC)


def _answers(**over) -> dict:
    base = {
        "direction": {"type": "choice", "choice": "up",
                      "probabilities": {"up": 0.96, "down": 0.0, "unclear": 0.04},
                      "confidence": 0.94},
        "on_topic": {"type": "noul", "noul": 0.97},
    }
    base.update(over)
    return base


def _respond(body, status: int = 200, headers: dict | None = None):
    content = body if isinstance(body, (bytes, str)) else json.dumps(body)
    return httpx.Response(status, content=content,
                          headers={"content-type": "application/json", **(headers or {})})


def _ask(response, request: DecisionRequest | None = None, gate=None, timeout_s: float = 5.0):
    route = respx.post(DECISION_URL).mock(return_value=response)
    client = DecisionClient("k", gate or PermissiveTestGate(), timeout_s=timeout_s)
    try:
        return client.send(request or _request()), route
    finally:
        client.close()


# ------------------------------------------------------------ the happy path
@respx.mock
def test_a_probe_shaped_reply_is_read_as_typed_answers():
    reply, route = _ask(_respond(decision_reply_body(answers=_answers())), _both())
    assert reply.status is DecisionStatus.ANSWERED and reply.is_answer
    direction, on_topic = reply.answers["direction"], reply.answers["on_topic"]
    assert direction.choice == "up" and direction.claimed_confidence == 0.94
    assert dict(direction.claimed_probabilities) == {"up": 0.96, "down": 0.0, "unclear": 0.04}
    assert on_topic.claimed_noul == 0.97 and on_topic.choice is None
    assert reply.model_id == JEV and reply.served_model == JEV
    assert (reply.input_tokens, reply.output_tokens, reply.reported_micro_usd) == (360, 58, 16)
    request = route.calls[0].request
    body = json.loads(request.content)
    assert set(body) == {"model", "state", "questions"}, "exactly the decision body keys"
    assert body["model"] == "typesafe/jev-1.13" and body["state"] == "TSLA deliveries beat"
    assert body["questions"]["direction"] == {
        "type": "choice", "instructions": DIRECTION.instructions,
        "criteria": {"up": "rises", "down": "falls", "unclear": "no clear effect"}}
    assert body["questions"]["on_topic"] == {
        "type": "noul", "instructions": ON_TOPIC.instructions}
    assert str(request.url) == DECISION_URL and request.method == "POST"
    sent = {k.lower() for k in request.headers}
    assert {"authorization", "content-type", "accept"} <= sent
    assert not sent & {"x-title", "http-referer"}


# ---------------------------------------------------------- answers outside the question
@pytest.mark.parametrize("choice", ["sideways", "UP", "", None, 3, ["up"], "up "])
@respx.mock
def test_a_choice_outside_the_declared_options_became_a_view(choice):
    body = decision_reply_body(answers=_answers(direction={
        "type": "choice", "choice": choice,
        "probabilities": {"up": 0.5, "down": 0.5}, "confidence": 0.5}))
    reply, _ = _ask(_respond(body))
    assert reply.status is DecisionStatus.REVIEW
    assert reply.review is ReviewReason.CHOICE_OUTSIDE_OPTIONS
    assert dict(reply.answers) == {}, "no part of an invalid reply is kept as an answer"


@respx.mock
def test_a_missing_answer_key_became_a_neutral_view():
    only_direction = {"direction": _answers()["direction"]}
    reply, _ = _ask(_respond(decision_reply_body(answers=only_direction)), _both())
    assert (reply.status, reply.review) == (DecisionStatus.REVIEW, ReviewReason.MISSING_ANSWER)
    assert reply.detail == "on_topic", "the missing key is named"
    reply, _ = _ask(_respond({"model": JEV, "usage": {}}))
    assert reply.review is ReviewReason.MISSING_ANSWER
    reply, _ = _ask(_respond(decision_reply_body(answers=[1, 2])))
    assert reply.review is ReviewReason.MISSING_ANSWER
    reply, _ = _ask(_respond(decision_reply_body(
        answers=_answers(direction="up"))))
    assert reply.review is ReviewReason.MISSING_ANSWER


@pytest.mark.parametrize("status, reason", [
    (401, ReviewReason.HTTP_401), (402, ReviewReason.HTTP_402), (404, ReviewReason.HTTP_404),
    (422, ReviewReason.HTTP_422), (429, ReviewReason.HTTP_429), (529, ReviewReason.HTTP_529),
    (500, ReviewReason.HTTP_5XX), (503, ReviewReason.HTTP_5XX), (400, ReviewReason.HTTP_4XX),
    (403, ReviewReason.HTTP_4XX),
])
@respx.mock
def test_a_422_a_429_or_a_529_became_a_neutral_decision(status, reason):
    reply, route = _ask(_respond({"error": {"message": "nope"}}, status=status))
    assert reply.status is DecisionStatus.REVIEW and reply.review is reason
    assert dict(reply.answers) == {} and reply.http_status == status
    assert route.call_count == 1, "an error is not retried with the same or another body"


@respx.mock
def test_a_429_opened_the_breaker_to_the_providers_reset_and_a_529_counted(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(DECISION_URL).mock(
        return_value=_respond({"error": {}}, status=429, headers={"Retry-After": "120"}))
    client = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        first = client.send(_request("r1"))
        until = rig.breaker.until(("openrouter.ai", "decision"))
        second = client.send(_request("r2"))
    finally:
        client.close()
    assert first.review is ReviewReason.HTTP_429
    assert until is not None and abs((until - (rig.clock.now + dt.timedelta(seconds=120))
                                      ).total_seconds()) < 2
    assert (second.status, second.refusal) == (DecisionStatus.REFUSED, Refusal.BREAKER_OPEN)
    assert route.call_count == 1, "the second call never left the machine"

    # 529 is a failure for the breaker: three open it.
    rig2 = build_rig(tmp_path / "overload", monkeypatch)
    respx.post(DECISION_URL).mock(return_value=_respond({"error": {}}, status=529))
    client2 = DecisionClient("k", rig2.gate, timeout_s=5.0)
    try:
        for i in range(3):
            assert client2.send(_request(f"o{i}")).review is ReviewReason.HTTP_529
        assert client2.send(_request("o3")).refusal is Refusal.BREAKER_OPEN
    finally:
        client2.close()


@pytest.mark.parametrize("probabilities", [
    {"up": float("nan"), "down": 0.5, "unclear": 0.5},
    {"up": float("inf"), "down": 0.0, "unclear": 0.0},
    {"up": -0.1, "down": 0.6, "unclear": 0.5},
    {"up": 1.2, "down": 0.0, "unclear": 0.0},
    {"up": 0.5, "down": 0.2, "unclear": 0.1},          # sums to 0.8
    {"up": 0.7, "down": 0.7, "unclear": 0.2},          # sums to 1.6
    {"up": 0.96, "down": 0.0, "moon": 0.04},           # a key outside the options
    {"up": "0.96", "down": 0.0, "unclear": 0.04},      # a string is not a number
    {"up": True, "down": 0.0, "unclear": 0.0},         # True is not 1
    [0.96, 0.0, 0.04],                                 # a list: its shape is unverified
    {}, None, "up",
])
@respx.mock
def test_a_nan_or_out_of_range_probability_was_recorded(probabilities):
    body = decision_reply_body(answers=_answers(direction={
        "type": "choice", "choice": "up", "probabilities": probabilities,
        "confidence": 0.9}))
    reply, _ = _ask(_respond(json.dumps(body)))        # json.dumps writes NaN as a literal
    assert reply.status is DecisionStatus.REVIEW
    assert reply.review is ReviewReason.BAD_PROBABILITY, probabilities


@pytest.mark.parametrize("confidence", [float("nan"), float("inf"), -0.01, 1.01, "0.9", None, True])
@respx.mock
def test_a_confidence_outside_zero_and_one_was_recorded(confidence):
    body = decision_reply_body(confidence=confidence)
    reply, _ = _ask(_respond(json.dumps(body)))
    assert (reply.status, reply.review) == (DecisionStatus.REVIEW, ReviewReason.BAD_CONFIDENCE)


@respx.mock
def test_a_probability_sum_inside_the_tolerance_is_accepted():
    for sums in ({"up": 0.93, "down": 0.0, "unclear": 0.04},      # 0.97
                 {"up": 0.99, "down": 0.0, "unclear": 0.04}):     # 1.03
        reply, _ = _ask(_respond(decision_reply_body(probabilities=sums)))
        assert reply.status is DecisionStatus.ANSWERED, sums
    reply, _ = _ask(_respond(decision_reply_body(probabilities={"up": 0.93, "down": 0.0,
                                                                "unclear": 0.01})))
    assert reply.review is ReviewReason.BAD_PROBABILITY


@respx.mock
def test_a_noul_probability_outside_the_unit_interval_was_recorded():
    for value in (1.5, -0.2, float("nan"), "yes", None, True):
        body = decision_reply_body(answers=_answers(on_topic={"type": "noul", "noul": value}))
        reply, _ = _ask(_respond(json.dumps(body)), _both())
        assert reply.review is ReviewReason.BAD_PROBABILITY, value


@respx.mock
def test_a_reply_that_is_not_json_is_review():
    for content in (b"<html>gateway error</html>", b"", b"[]", b'"up"', b"null"):
        reply, _ = _ask(_respond(content))
        assert (reply.status, reply.review) == (DecisionStatus.REVIEW, ReviewReason.NOT_JSON)


@respx.mock
def test_a_reply_over_the_byte_cap_is_review_and_booked_at_its_reservation(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    reply, _ = _ask(_respond(b"x" * (200 * 1024)), gate=rig.gate)
    assert (reply.status, reply.review) == (DecisionStatus.REVIEW, ReviewReason.TOO_LARGE)
    row = rig.rows()[0]
    assert row["state"] == "SETTLED" and row["usage_missing"] == 1
    assert row["settled_micro_usd"] == row["reserved_micro_usd"] == 42


@respx.mock
def test_a_transport_failure_and_a_timeout_are_review_with_a_reason():
    respx.post(DECISION_URL).mock(side_effect=httpx.ConnectError("no route"))
    client = DecisionClient("k", PermissiveTestGate(), timeout_s=5.0)
    try:
        assert client.send(_request()).review is ReviewReason.TRANSPORT
    finally:
        client.close()
    import threading

    gate = threading.Event()

    def slow(request):
        gate.wait(3.0)
        return _respond(decision_reply_body(answers=_answers()))

    respx.post(DECISION_URL).mock(side_effect=slow)
    client = DecisionClient("k", PermissiveTestGate(), timeout_s=0.3)
    try:
        assert client.send(_request("slow")).review is ReviewReason.TIMEOUT
    finally:
        gate.set()
        client.close()


@respx.mock
def test_a_served_model_that_was_not_the_pin_became_the_answer(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    reply, _ = _ask(_respond(decision_reply_body(served="typesafe/jev-1.13-20990101")),
                    gate=rig.gate)
    assert (reply.status, reply.review) == (DecisionStatus.REVIEW,
                                            ReviewReason.SERVED_MODEL_MISMATCH)
    assert reply.served_model == "typesafe/jev-1.13-20990101" and reply.model_id == JEV
    assert rig.states()[f"model/{JEV}/SERVED_MISMATCH"]
    assert rig.gate.admit(_gate_request("after")).refusal is Refusal.MODEL_PAUSED
    # An undated alias or bare id in the reply is not the pin either.
    for served in ("typesafe/jev-1.13", "typesafe/jev-latest", "jev-latest", "jev-1.13-20260917"):
        assert _ask(_respond(decision_reply_body(served=served)))[0].review is \
            ReviewReason.SERVED_MODEL_MISMATCH
    # Only the dated id typesafe/jev-1.13-20260917 is accepted.
    assert _ask(_respond(decision_reply_body(served="typesafe/jev-1.13-20260917")))[0].is_answer


def test_the_decision_endpoint_literal_url_matches_the_probe():
    from tbot.llm.pinned import ENDPOINTS, Route
    assert ENDPOINTS[Route.DECISION] == "https://openrouter.ai/api/v1/systemone"


def _gate_request(key: str):
    from _llm_gate_support import egress_request

    return egress_request(model_id=JEV, call_key=key)


# ------------------------------------------------- numbers never become anything
def test_a_model_probability_became_an_input():
    """The model's numbers are recorded by the shadow and read by nothing that
    trades. The field names exist in one module, and no module outside the model
    layer and the agents can even import the class that holds them."""
    allowed_users = {SRC / "llm" / "decision.py"}
    hits = []
    claimed = re.compile(r"\bclaimed_(?:probabilities|confidence|noul)\b")
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text()
        if not claimed.search(text):
            continue
        if path not in allowed_users and not (
                path.name.startswith("shadow") and "llm" in path.parts):
            hits.append(str(path.relative_to(SRC)))
    assert not hits, f"claimed_* appears outside decision.py: {hits}"

    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        parts = path.relative_to(SRC).parts
        if parts[0] in ("llm", "agents") or path.name == "llm_service.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *[f"{node.module}.{a.name}" for a in node.names]]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n.endswith("DecisionAnswer") or n == "tbot.llm.decision" for n in names):
                offenders.append(f"{'/'.join(parts)}:{node.lineno}")
    assert not offenders, offenders

    fields = {f.name for f in dataclasses.fields(DecisionAnswer)}
    assert {"claimed_probabilities", "claimed_confidence", "claimed_noul"} <= fields
    # Inside decision.py the claimed_* values are written once, by the two checkers
    # that validate them, and read by nothing in the module.
    tree = ast.parse((SRC / "llm" / "decision.py").read_text())
    readers = []
    for func in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        for node in ast.walk(func):
            if (isinstance(node, ast.Attribute) and node.attr.startswith("claimed_")
                    and isinstance(node.ctx, ast.Load)):
                readers.append(f"{func.name}:{node.lineno}")
    assert not readers, f"decision.py reads a claimed value: {readers}"


# ----------------------------------------------------------- routes and fallbacks
@respx.mock
def test_a_missing_decision_route_fell_back_to_the_other_path_silently(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    primary = respx.post(DECISION_URL).mock(return_value=_respond({"error": "no"}, status=404))
    fallback = respx.post(ALPHA_URL).mock(
        return_value=_respond(decision_reply_body(answers=_answers())))
    client = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        first = client.send(_request("n1"))
        second = client.send(_request("n2"))
    finally:
        client.close()
    assert first.review is ReviewReason.HTTP_404
    assert primary.call_count == 1 and fallback.call_count == 0, \
        "the alpha path was tried after the route was reported missing"
    assert rig.states()["route/decision/ROUTE_NOT_FOUND"]
    assert (second.status, second.refusal) == (DecisionStatus.REFUSED, Refusal.ROUTE_PAUSED)


@respx.mock
def test_the_alpha_path_is_selectable_only_by_the_host_key(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    primary = respx.post(DECISION_URL).mock(return_value=_respond({}, status=500))
    alpha = respx.post(ALPHA_URL).mock(
        return_value=_respond(decision_reply_body(answers=_answers())))
    client = DecisionClient("k", rig.gate, timeout_s=5.0, path="alpha_decisions")
    try:
        assert client.send(_request("alpha")).is_answer
    finally:
        client.close()
    assert alpha.call_count == 1 and primary.call_count == 0
    assert ENDPOINTS[Route.DECISION] == DECISION_URL


@pytest.mark.parametrize("status", [400, 422, 403])
@respx.mock
def test_the_first_decision_call_rejected_as_malformed_was_retried_with_another_shape(
        tmp_path, monkeypatch, status):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(DECISION_URL).mock(return_value=_respond({"error": "bad"}, status=status))
    client = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        client.send(_request("m1"))
        second = client.send(_request("m2"))
    finally:
        client.close()
    assert route.call_count == 1, "a rejected body was sent again, in another shape"
    assert second.refusal is Refusal.ROUTE_PAUSED
    assert rig.states()["route/decision/ROUTE_REJECTED"]
    assert rig.rows("call_key='m1'")[0]["state"] == "RELEASED"


def test_no_list_of_alternative_request_bodies_exists_in_the_model_layer():
    offenders = []
    for path in sorted((SRC / "llm").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            targets = []
            if isinstance(node, ast.Assign):
                targets = [t for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target]
            for target in targets:
                lowered = target.id.lower()
                if any(word in lowered for word in ("variant", "fallback", "alternat", "shapes")):
                    offenders.append(f"{path.name}:{node.lineno}: {target.id}")
    assert not offenders, offenders


# ------------------------------------------------------------ what leaves the machine
def test_a_choice_option_outside_the_vocabulary_cannot_even_be_built():
    # "yes" and "no" joined with the Jev view (LLM-JEV): the same closed-word rule,
    # two more words, and still no number and no free text.
    assert {"up", "down", "unclear", "low", "medium", "high", "tesla",
            "third_party", "yes", "no"} == VOCABULARY
    for smuggled in ("TSLA260918C00360000", "buy 400C", "362.5", "up ", "review", "none"):
        with pytest.raises(ValueError, match="vocabulary"):
            Choice("which?", {"up": "yes", smuggled: "no"})
    with pytest.raises(ValueError):
        Choice("which?", {"up": "only one option"})
    with pytest.raises(ValueError):
        Choice("x" * 1000, {"up": "a", "down": "b"})
    with pytest.raises(ValueError):
        _request(state="s" * 5000)
    with pytest.raises(TypeError):
        DecisionRequest("not a pin", Use.NEWS, "k", "s", {"q": DIRECTION})   # type: ignore[arg-type]
    with pytest.raises(ValueError):
        DecisionRequest(PINNED[MIMO], Use.NEWS, "k", "s", {"q": DIRECTION})


@pytest.mark.parametrize("where", ["state", "instructions", "description"])
@respx.mock
def test_account_state_in_a_decision_was_scrubbed_not_refused(where):
    leak = "buying power 1200"
    request = {
        "state": _request(state=f"recall news; {leak}"),
        "instructions": _request(direction=Choice(f"which way? {leak}", {"up": "a", "down": "b"})),
        "description": _request(direction=Choice("which way?", {"up": f"rises, {leak}",
                                                                 "down": "falls"})),
    }[where]
    gate = PermissiveTestGate()
    route = respx.post(DECISION_URL).mock(return_value=_respond(decision_reply_body()))
    client = DecisionClient("k", gate, timeout_s=5.0)
    try:
        reply = client.send(request)
    finally:
        client.close()
    assert reply.status is DecisionStatus.REFUSED and reply.refusal is None
    assert reply.detail.startswith("buying_power:")
    assert route.call_count == 0 and gate.admitted == [], "nothing was admitted or sent"
    assert client.refusals and "1200" not in client.refusals[0]


@respx.mock
def test_a_credential_in_a_decision_string_is_redacted_before_the_socket():
    route = respx.post(DECISION_URL).mock(return_value=_respond(decision_reply_body(
        answers=_answers())))
    client = DecisionClient("k", PermissiveTestGate(), timeout_s=5.0,
                            secrets=("abcdefgh12345",))
    try:
        client.send(_request(state="mail someone@example.com about abcdefgh12345"))
    finally:
        client.close()
    sent = route.calls[0].request.content.decode()
    assert "someone@example.com" not in sent and "abcdefgh12345" not in sent
    assert sent.count("[REDACTED]") == 2


@respx.mock
def test_a_score_question_is_review_and_nothing_is_sent():
    gate = PermissiveTestGate()
    route = respx.post(DECISION_URL).mock(return_value=_respond(decision_reply_body()))
    client = DecisionClient("k", gate, timeout_s=5.0)
    try:
        reply = client.send(_request(rating=Score("how bad?", ("low", "high"))))
    finally:
        client.close()
    assert (reply.status, reply.review) == (DecisionStatus.REVIEW,
                                            ReviewReason.UNSUPPORTED_QUESTION)
    assert route.call_count == 0 and gate.admitted == []


@respx.mock
def test_the_decision_reservation_is_the_pinned_input_price_at_the_use_cap(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    seen: list = []

    def reply(request):
        seen.extend(rig.rows())
        return _respond(decision_reply_body(answers=_answers()))

    respx.post(DECISION_URL).mock(side_effect=reply)
    client = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        assert client.send(_request("res-1")).is_answer
    finally:
        client.close()
    # News: 1,000 input tokens at 42,000 micro per million is 42 micro-dollars, and the
    # 256-token output cap costs nothing because Jev's output is free.
    assert [(r["reserved_micro_usd"], r["reserved_tokens"], r["route"], r["model_id"])
            for r in seen] == [(42, 1256, "decision", JEV)]
    row = rig.rows()[0]
    assert (row["state"], row["prompt_tokens"], row["completion_tokens"]) == ("SETTLED", 360, 58)
    assert row["settled_micro_usd"] == 16 and row["reported_micro_usd"] == 16
    assert row["max_tokens"] == 256 and row["reasoning"] == "none"


@respx.mock
def test_an_over_large_decision_state_is_refused_by_the_gate(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(DECISION_URL).mock(return_value=_respond(decision_reply_body()))
    client = DecisionClient("k", rig.gate, timeout_s=5.0)
    try:
        # 3,900 characters is about 1,300 tokens by the conservative estimate, over the
        # 1,000-token news cap.
        reply = client.send(_request("big", state="headline " * 433))
    finally:
        client.close()
    assert (reply.status, reply.refusal) == (DecisionStatus.REFUSED, Refusal.PROMPT_OVER_BUDGET)
    assert route.call_count == 0
    assert rig.rows("call_key='big'")[0]["state"] == "REFUSED"
    assert rig.gate.admit(_gate_request("ok-1")).ok
    assert dt.date(2026, 10, 5) == MON and et(10, 0).hour == 10
