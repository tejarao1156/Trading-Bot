"""The council's send: through the one socket, admitted by the lighter gate.

``tests/test_llm_gate_hours.py``'s ``test_a_decision_call_reached_the_wire_
without_the_gate`` holds the WHOLE of ``src`` to one rule: only
:mod:`tbot.llm.egress` may call ``.post``/``.stream``/``.request`` on a model
host. That is a repository-wide test, not one scoped to Jev's own files, so this
module does not open a second socket -- it builds an
:class:`~tbot.llm.gate.EgressRequest` and hands it to
:meth:`~tbot.llm.egress.Egress.execute`, exactly as
:class:`~tbot.llm.decision.DecisionClient` and the chat client already do.

What differs from both of those, and why: neither can be reused as-is, because
``Egress.execute`` calls ``gate.admit(req)``, which requires
:func:`tbot.llm.pinned.lookup` to find an exact, dated, hand-reviewed pin for
``req.model_id`` -- the opposite of a rotating free-model panel re-ranked every
six hours. ``EgressRequest.council`` (and the matching ``Ticket.council``) is
the seam: ``Egress.execute`` dispatches a council request to
``gate.admit_council_call()`` instead, and :class:`~tbot.llm.gate.LiveGate`
rechecks it the same lighter way immediately before the socket. Everything
else about the trip -- the worker pool, the wall-clock budget, the byte-capped
stream read, the breaker, the header and body allow-lists, the key scrubbed out
of anything read back off the wire -- is the SAME code Jev's own calls run
through; nothing here reimplements it.

WRITER / CYCLE: called by :mod:`tbot.llm.shadow`'s ``_ask_council`` step, once
per panel model per pending proposal, at most once a trading day.
READER / VISIBLE: nothing reads this module's own state; it holds none between
calls.
RESTART: stateless.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

from tbot.llm.egress import CHAT_REPLY_CAP, Egress, Kind, Parsed, RawReply
from tbot.llm.gate import Disposition, EgressRequest, SettleInfo
from tbot.llm.hours import Use
from tbot.llm.pinned import Route
from tbot.llm.prompt_shape import estimate_tokens
from tbot.llm.router import ModelSpec

__all__ = ["build_egress", "post_council", "post_council_metered"]


def build_egress(gate, api_key: str, *, client=None, timeout_s: float = 10.0) -> Egress:
    """A dedicated :class:`~tbot.llm.egress.Egress` for the council's own calls,
    sharing the gate Jev's own ``DecisionClient`` was built with but not its
    worker pool or timeout -- the council's cadence (once a trading day) and
    pinned decision calls (every pass in session) must not compete for the same
    four-worker pool."""
    return Egress(gate, api_key, client=client, timeout_s=timeout_s)


def _body_for(model: ModelSpec, prompt: str, max_out_tokens: int) -> dict:
    body: dict = {
        "model": model.model_id,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_out_tokens),
        "stream": False,
        "temperature": 0.0,
        # Required by tbot.llm.pinned.body_problem for a non-legacy chat body,
        # and the right thing regardless: a free tier generally trains on
        # prompts, and this says not to.
        "provider": {"data_collection": "deny"},
    }
    if model.supports_json:
        body["response_format"] = {"type": "json_object"}
    return body


def _reported_micro_usd(usage: Mapping) -> int | None:
    """The provider's own reported cost, converted from dollars to whole,
    rounded micro-dollars -- preferred over a computed estimate wherever it is
    present (confirmed present as ``usage.cost`` on a real OpenRouter reply,
    9 Nov 2026), per CLAUDE.md section 2: the provider's own figure is a
    measurement, never second-guessed by a figure this process computed."""
    cost = usage.get("cost")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0:
        return None
    return round(cost * 1_000_000)


def _parse(raw: RawReply) -> Parsed:
    """A 200 body as plain text, or ``""`` for anything unreadable. Never
    raises; called only once the transport already knows the status was 200 and
    the body was not truncated."""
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
    info = SettleInfo(
        Disposition.SETTLED, http_status=200, outcome="OK" if text else "EMPTY",
        served_model=served if isinstance(served, str) else None,
        prompt_tokens=usage.get("prompt_tokens") if isinstance(usage.get("prompt_tokens"), int)
        else None,
        completion_tokens=usage.get("completion_tokens")
        if isinstance(usage.get("completion_tokens"), int) else None,
        reported_micro_usd=_reported_micro_usd(usage))
    return Parsed(info, text)


def _post(egress: Egress, model: ModelSpec, prompt: str, *, call_key: str,
         max_out_tokens: int):
    """One call through the one socket, admitted by the council's own lighter
    gate method. No retry, no fail-over: a failure here is simply "did not
    answer", never worked around. Shared by :func:`post_council` and
    :func:`post_council_metered`, which differ only in how much of the result
    they hand back -- never in what was sent or how it was admitted."""
    body = _body_for(model, prompt, max_out_tokens)
    text = json.dumps(body, separators=(",", ":"))
    request = EgressRequest(
        route=Route.CHAT, model_id=model.model_id, use=Use.CANARY, call_key=call_key,
        body=body, est_prompt_tokens=estimate_tokens(prompt), max_out_tokens=int(max_out_tokens),
        prompt_sha256=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
        prompt_chars=len(text), free=model.free, council=True, reasoning="off", temperature=0.0)
    return egress.execute(request, _parse, reply_cap=CHAT_REPLY_CAP)


def post_council(egress: Egress, model: ModelSpec, prompt: str, *, call_key: str,
                 max_out_tokens: int) -> tuple[int, str]:
    """One call through the one socket, admitted by the council's own lighter
    gate method. No retry, no fail-over: a failure here is simply "did not
    answer", never worked around. Returns ``(status, content)``; ``status`` is
    0 for anything that did not come back as a usable 200 (refused, a transport
    failure, a timeout, a truncated or unparseable body) -- never raises.
    """
    result = _post(egress, model, prompt, call_key=call_key, max_out_tokens=max_out_tokens)
    if result.kind is Kind.OK:
        return 200, result.value if isinstance(result.value, str) else ""
    if result.kind is Kind.HTTP_ERROR and result.raw is not None and result.raw.status is not None:
        return result.raw.status, ""
    return 0, ""


def post_council_metered(egress: Egress, model: ModelSpec, prompt: str, *, call_key: str,
                         max_out_tokens: int) -> tuple[int, str, SettleInfo | None]:
    """Like :func:`post_council`, but also returns the :class:`~tbot.llm.gate.
    SettleInfo` the transport actually read off the wire -- the real
    ``prompt_tokens``/``completion_tokens`` and, when the provider reported one,
    its own real cost. For a non-free model, whose caller must book what a call
    actually cost rather than at zero (:mod:`tbot.llm.council_paid_spend`);
    ``post_council`` itself stays a 2-tuple because it is already monkeypatched
    directly in existing tests (``tests/test_param_council_model_fallback.py``)
    that must keep working unchanged.
    """
    result = _post(egress, model, prompt, call_key=call_key, max_out_tokens=max_out_tokens)
    if result.kind is Kind.OK:
        return 200, result.value if isinstance(result.value, str) else "", result.info
    if result.kind is Kind.HTTP_ERROR and result.raw is not None and result.raw.status is not None:
        return result.raw.status, "", result.info
    return 0, "", None
