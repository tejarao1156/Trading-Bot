"""The daily review's send: through the one socket, admitted by the council's lighter gate.

A near-duplicate of :mod:`tbot.llm.council_client`'s own ``post_council``, on purpose and
in the established style of this package: :mod:`tbot.llm.client`, :mod:`tbot.llm.decision`
and :mod:`tbot.llm.council_client` each already carry their own small body-builder and
parser pair rather than sharing one, because each call site's reply shape and bookkeeping
differ slightly. This one differs from ``council_client.post_council`` in exactly one way,
and it is the reason it exists rather than reusing that function: it surfaces the token
counts the provider reported, which ``post_council`` reads into a
:class:`~tbot.llm.egress.Parsed`'s own :class:`~tbot.llm.gate.SettleInfo` and then discards
on its way out (its return type is ``(status, content)``). The operator asked explicitly
that this daily pass "keep a track of the tokens... use that less number" -- there is
nowhere else in this package today a token count for a council-style call survives past
the call that made it (confirmed by reading ``_council_ask_panel``'s own call site: it books
``tokens=0`` into the quota ledger, unconditionally).

Sends through the SAME :class:`~tbot.llm.egress.Egress`/gate the council's own calls use
(never a second socket -- ``tests/test_llm_gate_hours.py``'s
``test_a_decision_call_reached_the_wire_without_the_gate``), via
:class:`~tbot.llm.gate.EgressRequest`'s ``council=True`` seam, exactly as
``council_client.post_council`` already does.

WRITER / CYCLE: called by :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` step, once per
panel model per question per strategy, at most once a trading day, after the session's
close.
READER / VISIBLE: nothing reads this module's own state; it holds none between calls.
RESTART: stateless.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from tbot.llm.egress import CHAT_REPLY_CAP, Egress, Kind, Parsed, RawReply
from tbot.llm.gate import Disposition, EgressRequest, SettleInfo
from tbot.llm.hours import Use
from tbot.llm.pinned import Route
from tbot.llm.prompt_shape import estimate_tokens
from tbot.llm.router import ModelSpec

__all__ = ["ReviewReply", "post_review"]


@dataclass(frozen=True, slots=True)
class ReviewReply:
    """One call's outcome, with the usage the provider reported.

    ``input_tokens``/``output_tokens`` are ``None`` when the provider's body carried no
    readable usage block (CLAUDE.md section 2: unknown is not zero) -- never defaulted to
    0, which would silently understate a running total.
    """

    status: int
    content: str
    input_tokens: int | None = None
    output_tokens: int | None = None


def _body_for(model: ModelSpec, prompt: str, max_out_tokens: int) -> dict:
    body: dict = {
        "model": model.model_id,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_out_tokens),
        "stream": False,
        "temperature": 0.0,
        "provider": {"data_collection": "deny"},
    }
    if model.supports_json:
        body["response_format"] = {"type": "json_object"}
    return body


def _parse(raw: RawReply) -> Parsed:
    """A 200 body as plain text plus usage, or ``""``/``None`` for anything unreadable.
    Never raises; mirrors ``council_client._parse`` exactly, plus the two usage fields
    that function already reads into ``SettleInfo`` but never returns to its caller."""
    try:
        payload = json.loads(raw.body)
    except ValueError:
        return Parsed(SettleInfo(Disposition.SETTLED, http_status=200, outcome="NOT_JSON"), "")
    if not isinstance(payload, dict):
        return Parsed(SettleInfo(Disposition.SETTLED, http_status=200, outcome="NOT_JSON"), "")
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    choices = payload.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    message = choice.get("message") if isinstance(choice, dict) else None
    content = message.get("content")
    text = content if isinstance(content, str) else ""
    served = payload.get("model")

    def _count(value: object) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    info = SettleInfo(
        Disposition.SETTLED, http_status=200, outcome="OK" if text else "EMPTY",
        served_model=served if isinstance(served, str) else None,
        prompt_tokens=_count(usage.get("prompt_tokens")),
        completion_tokens=_count(usage.get("completion_tokens")))
    return Parsed(info, text)


def post_review(egress: Egress, model: ModelSpec, prompt: str, *, call_key: str,
                max_out_tokens: int) -> ReviewReply:
    """One call through the one socket, admitted by the council's own lighter gate
    method (the caller passes an :class:`~tbot.llm.egress.Egress` already built over that
    gate -- this function builds no gate of its own). No retry, no fail-over: a failure
    here is simply "did not answer", never worked around.
    """
    body = _body_for(model, prompt, max_out_tokens)
    text = json.dumps(body, separators=(",", ":"))
    request = EgressRequest(
        route=Route.CHAT, model_id=model.model_id, use=Use.CANARY, call_key=call_key,
        body=body, est_prompt_tokens=estimate_tokens(prompt), max_out_tokens=int(max_out_tokens),
        prompt_sha256=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
        prompt_chars=len(text), free=True, council=True, reasoning="off", temperature=0.0)
    result = egress.execute(request, _parse, reply_cap=CHAT_REPLY_CAP)
    input_tokens = result.info.prompt_tokens if result.info is not None else None
    output_tokens = result.info.completion_tokens if result.info is not None else None
    if result.kind is Kind.OK:
        return ReviewReply(200, result.value if isinstance(result.value, str) else "",
                           input_tokens, output_tokens)
    if result.kind is Kind.HTTP_ERROR and result.raw is not None and result.raw.status is not None:
        return ReviewReply(result.raw.status, "", input_tokens, output_tokens)
    return ReviewReply(0, "", input_tokens, output_tokens)
