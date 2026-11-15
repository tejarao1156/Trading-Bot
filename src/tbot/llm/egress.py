"""The only socket: the one place in ``src`` that posts a prompt to a model host.

(``catalog.py``'s keyless ``GET`` of the public model list is the only other
request to a model host, and it carries no prompt.) Both clients, the chat one and
the decision one, send through :class:`Egress`, so every rule below is enforced
once, for both:

* **The gate runs twice.** ``gate.admit`` when the request is submitted, and
  ``gate.recheck`` on the worker thread immediately before the socket. A request
  queued at 15:29:58 behind four slow ones can start after the window.
* **Settle and release happen on the worker thread.** The reader may have timed out
  and gone; the reservation must still be closed by whoever learns the outcome.
* **A wall-clock timeout, not an HTTP one.** ``httpx``'s read timeout restarts on
  every byte, and OpenRouter sends keep-alive padding while a model thinks, so a
  10-second timeout ran 92 seconds. The reader waits on the future for the budget
  and abandons the request when it is up; the pool is bounded at four, so a run of
  slow answers queues and times out rather than growing threads.
* **Allow-lists, not deny-lists.** Headers: ``Authorization``, ``Content-Type`` and
  ``Accept``. Bodies: the keys named in :mod:`tbot.llm.pinned`. Hosts and paths
  come only from there. No ``X-Title``, no ``HTTP-Referer``, no ``user`` field: a
  request carries no identity.
* **The reply is read through ``.stream()`` and cut at a byte cap**: 256 KiB for
  chat, 64 KiB for a decision. A provider that ignores ``max_tokens`` can send a
  hundred thousand tokens; reading them whole is paying for them twice.
* **A 429 never sleeps.** With a ``Retry-After`` or ``x-ratelimit-reset`` the
  breaker opens until that instant (capped at 30 minutes) and the call returns.
  Honouring a crawl delay with ``time.sleep`` once stopped a trading loop for ten
  minutes.

What each outcome means for the reservation:

========================================  =========================================
ConnectError, ConnectTimeout, PoolTimeout  no byte left: released, not booked
ReadTimeout, WriteError, protocol error,   the request left and the outcome is not
a stage deadline after submit, any 5xx     known: stays RESERVED, counted at the
                                           reservation; a late reply still settles it
401, 402, 403, 404, 422 and other 4xx      rejected before generation: released
429                                        released; the breaker opens until the reset
200                                        settled from the usage block
========================================  =========================================
"""

from __future__ import annotations

import contextlib
import datetime as dt
import email.utils
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass
from enum import StrEnum

import httpx

from tbot.llm import hours
from tbot.llm.gate import (
    Disposition,
    Effect,
    EgressGate,
    EgressRequest,
    Refusal,
    ReleaseWhy,
    SettleInfo,
    Ticket,
)
from tbot.llm.parse import MIN_SECRET_LEN, mentions_data_policy, observed_reset
from tbot.llm.pinned import ALLOWED_HEADERS, Route, body_problem, endpoint_for

__all__ = [
    "CHAT_REPLY_CAP",
    "DECISION_REPLY_CAP",
    "Egress",
    "EgressResult",
    "Kind",
    "Parsed",
    "RawReply",
    "classify_http",
]

log = logging.getLogger(__name__)

CHAT_REPLY_CAP = 256 * 1024
DECISION_REPLY_CAP = 64 * 1024

_KEPT_HEADERS = ("date", "retry-after", "x-ratelimit-reset", "content-type")


class Kind(StrEnum):
    """What the reader should make of an attempt."""

    OK = "OK"
    HTTP_ERROR = "HTTP_ERROR"
    TRANSPORT = "TRANSPORT"
    NOT_SENT = "NOT_SENT"
    CANCELLED = "CANCELLED"
    DEADLINE = "DEADLINE"
    REFUSED = "REFUSED"
    TOO_LARGE = "TOO_LARGE"


@dataclass(frozen=True, slots=True)
class RawReply:
    """What came back on the wire, before anyone interpreted it."""

    status: int | None
    body: bytes
    truncated: bool
    headers: dict[str, str]
    error_kind: str | None
    error: str
    latency_ms: int

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


@dataclass(frozen=True, slots=True, eq=False)
class Parsed:
    """A parser's reading of a 200 body: what the gate books, and what the caller gets."""

    info: SettleInfo
    value: object


Parser = Callable[[RawReply], Parsed]


@dataclass(frozen=True, slots=True, eq=False)
class EgressResult:
    kind: Kind
    refusal: Refusal | None = None
    detail: str = ""
    raw: RawReply | None = None
    info: SettleInfo | None = None
    value: object = None
    ticket: Ticket | None = None


@dataclass(frozen=True, slots=True)
class HttpVerdict:
    disposition: Disposition
    effect: Effect = Effect.NONE
    retry_until: dt.datetime | None = None


def _retry_until(headers: dict[str, str], text: str, now: dt.datetime) -> dt.datetime | None:
    """The provider's own reset instant from a 429, or ``None``."""
    found: list[dt.datetime] = []
    after = headers.get("retry-after")
    if after:
        try:
            found.append(now + dt.timedelta(seconds=float(after)))
        except ValueError:
            try:
                when = email.utils.parsedate_to_datetime(after)
                found.append(when if when.tzinfo else when.replace(tzinfo=dt.UTC))
            except (TypeError, ValueError, IndexError):
                pass
    reset = headers.get("x-ratelimit-reset")
    blob = f"X-RateLimit-Reset: {reset}" if reset else ""
    at = observed_reset(f"{text} {blob}", now)
    if at is not None:
        found.append(at)
    found = [t for t in found if t > now]
    return max(found) if found else None


def classify_http(route: Route, status: int, text: str, headers: dict[str, str],
                  now: dt.datetime) -> HttpVerdict:
    """What an HTTP error means: whether the call was booked, and what it changes.

    Local to the gate's path, not the old router's ``classify_error``: this module
    must not import the free-tier quota the router carries.
    """
    if status == 401:
        return HttpVerdict(Disposition.RELEASED, Effect.AUTH_REJECTED)
    if status == 402:
        return HttpVerdict(Disposition.RELEASED, Effect.CREDIT_EXHAUSTED)
    if status == 429:
        return HttpVerdict(Disposition.RELEASED, retry_until=_retry_until(headers, text, now))
    if status == 408 or status >= 500:
        return HttpVerdict(Disposition.UNKNOWN)
    if status == 404 and route is Route.DECISION:
        return HttpVerdict(Disposition.RELEASED, Effect.ROUTE_NOT_FOUND)
    if status in (400, 404) and mentions_data_policy(text):
        return HttpVerdict(Disposition.RELEASED, Effect.MODEL_POLICY)
    if status == 404:
        lowered = text.lower()
        if "model" in lowered or "no endpoints" in lowered:
            return HttpVerdict(Disposition.RELEASED, Effect.MODEL_GONE)
        return HttpVerdict(Disposition.RELEASED, Effect.ROUTE_NOT_FOUND)
    if 400 <= status < 500:
        return HttpVerdict(Disposition.RELEASED, Effect.ROUTE_REJECTED)
    return HttpVerdict(Disposition.RELEASED)


def _error_kind(exc: BaseException) -> str:
    """Whether any byte left. Connect-class failures sent nothing."""
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout,
                        httpx.UnsupportedProtocol, httpx.ProxyError,
                        httpx.LocalProtocolError)):
        return "connect"
    if isinstance(exc, httpx.ReadTimeout):
        return "read_timeout"
    if isinstance(exc, (httpx.WriteError, httpx.WriteTimeout)):
        return "write"
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError, httpx.CloseError)):
        return "protocol"
    return "other"


class Egress:
    """Sends admitted requests, on a bounded pool, and settles them."""

    def __init__(self, gate: EgressGate, api_key: str, *,
                 client: httpx.Client | None = None, timeout_s: float = 10.0,
                 workers: int = 4) -> None:
        self.gate = gate
        self.timeout_s = timeout_s
        self._api_key = api_key
        self._owns_client = client is None
        self._client = client if client is not None else httpx.Client(timeout=timeout_s)
        # Four, because a request abandoned at the stage deadline keeps running:
        # measured, one held a connection for 167 seconds. Four covers a rotation's
        # attempts without letting a bad afternoon accumulate threads.
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="llm")
        self._lock = threading.Lock()
        self._closed = False

    def __repr__(self) -> str:
        return f"Egress(gate={type(self.gate).__name__}, timeout_s={self.timeout_s})"

    def close(self) -> None:
        """Abandoned requests are not waited for; queued ones are cancelled and their
        reservations released by the future's done-callback."""
        with self._lock:
            self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)
        if self._owns_client:
            self._client.close()

    # -------------------------------------------------------------- the reader
    def execute(self, req: EgressRequest, parse: Parser, *, reply_cap: int,
                budget_s: float | None = None) -> EgressResult:
        """Admit ``req``, send it on the pool, and return what happened. Never raises.

        ``req.council`` dispatches to :meth:`~tbot.llm.gate.EgressGate.
        admit_council_call` instead of the pinned :meth:`~tbot.llm.gate.
        EgressGate.admit`: a rotating free-model panel cannot be pinned, so it is
        not forced through the abstraction built for 1-2 hand-reviewed, dated,
        pinned models -- it still sends through this one socket, admitted by a
        lighter gate method rather than by a second, ungated path.
        """
        problem = body_problem(req.route, req.body, legacy=req.legacy)
        if problem:
            return EgressResult(Kind.REFUSED, Refusal.BODY_KEY_NOT_ALLOWED, problem)
        try:
            admission = self.gate.admit_council_call() if req.council else self.gate.admit(req)
        except Exception as exc:
            log.error("the gate raised in admit (%s); refusing", type(exc).__name__)
            return EgressResult(Kind.REFUSED, Refusal.DENY_ALL, f"gate error {type(exc).__name__}")
        if not admission.ok or admission.ticket is None:
            return EgressResult(Kind.REFUSED, admission.refusal or Refusal.NO_TICKET,
                                admission.detail)
        ticket = admission.ticket
        budget = self.timeout_s if budget_s is None else min(self.timeout_s, budget_s)
        if budget <= 0:
            self.gate.release(ticket, ReleaseWhy.CANCELLED_QUEUED)
            return EgressResult(Kind.CANCELLED, detail="no time left in the stage budget",
                                ticket=ticket)
        try:
            future = self._pool.submit(self._work, ticket, req, parse, budget, reply_cap)
        except RuntimeError:
            self.gate.release(ticket, ReleaseWhy.CANCELLED_QUEUED)
            return EgressResult(Kind.CANCELLED, detail="the client is closed", ticket=ticket)
        future.add_done_callback(lambda f, t=ticket: self._on_done(f, t))
        try:
            return future.result(timeout=budget)
        except FuturesTimeout:
            if future.cancel():
                # Still queued behind abandoned slow requests: it never left the
                # process. The done-callback has released its reservation.
                return EgressResult(Kind.CANCELLED, detail="not sent: llm pool saturated",
                                    ticket=ticket)
            return EgressResult(Kind.DEADLINE, ticket=ticket,
                                detail=f"stage deadline: no answer within {budget:.1f}s")
        except Exception as exc:  # pragma: no cover - _work never raises
            return EgressResult(Kind.TRANSPORT, detail=f"{type(exc).__name__}: {exc}",
                                ticket=ticket)

    def _on_done(self, future: Future, ticket: Ticket) -> None:
        if future.cancelled():
            self.gate.release(ticket, ReleaseWhy.CANCELLED_QUEUED)

    # ------------------------------------------------------------- the worker
    def _work(self, ticket: Ticket, req: EgressRequest, parse: Parser, budget: float,
              reply_cap: int) -> EgressResult:
        """The blocking half. Never raises; the future's reader may be gone."""
        try:
            return self._send_and_settle(ticket, req, parse, budget, reply_cap)
        except BaseException as exc:
            log.error("model worker failed (%s)", type(exc).__name__, exc_info=True)
            with contextlib.suppress(Exception):
                self.gate.settle(ticket, SettleInfo(
                    Disposition.UNKNOWN, transport_error="other", outcome="WORKER_ERROR"))
            return EgressResult(Kind.TRANSPORT, detail=f"{type(exc).__name__}: {exc}",
                                ticket=ticket)

    def _send_and_settle(self, ticket: Ticket, req: EgressRequest, parse: Parser,
                         budget: float, reply_cap: int) -> EgressResult:
        again = self.gate.recheck(ticket)
        if not again.ok:
            self.gate.release(ticket, ReleaseWhy.RECHECK_REFUSED)
            return EgressResult(Kind.REFUSED, again.refusal or Refusal.NO_TICKET,
                                again.detail, ticket=ticket)

        raw = self._fetch(req, budget, reply_cap)
        arrived = hours.wall_now()
        late = not hours.rth_open(arrived)
        if raw.status is not None:
            self.gate.observe_server_date(raw.headers.get("date"), arrived)

        if raw.error_kind is not None:
            if raw.error_kind == "connect":
                self.gate.release(ticket, ReleaseWhy.NOT_SENT)
                return EgressResult(Kind.NOT_SENT, detail=raw.error, raw=raw, ticket=ticket)
            info = SettleInfo(Disposition.UNKNOWN, transport_error=raw.error_kind,
                              outcome=raw.error_kind.upper(), latency_ms=raw.latency_ms,
                              late=late)
            self.gate.settle(ticket, info)
            return EgressResult(Kind.TRANSPORT, detail=raw.error, raw=raw, info=info,
                                ticket=ticket)

        assert raw.status is not None
        if raw.status != 200:
            verdict = classify_http(req.route, raw.status, raw.text[:2000], raw.headers, arrived)
            info = SettleInfo(
                verdict.disposition, http_status=raw.status,
                outcome=f"HTTP_{raw.status}", effect=verdict.effect,
                latency_ms=raw.latency_ms, late=late, retry_until=verdict.retry_until)
            self.gate.settle(ticket, info)
            return EgressResult(Kind.HTTP_ERROR, raw=raw, info=info, ticket=ticket)

        if raw.truncated:
            # Booked at the reservation: the usage block was not read, so the cost
            # is not known, and unknown is not zero.
            info = SettleInfo(Disposition.SETTLED, http_status=200, outcome="TOO_LARGE",
                              latency_ms=raw.latency_ms, late=late)
            self.gate.settle(ticket, info)
            return EgressResult(Kind.TOO_LARGE, raw=raw, info=info, ticket=ticket)

        try:
            parsed = parse(raw)
        except Exception as exc:
            log.error("model reply parser raised %s; booked at the reservation",
                      type(exc).__name__)
            parsed = Parsed(SettleInfo(Disposition.SETTLED, http_status=200,
                                       outcome="PARSER_ERROR"), None)
        base = parsed.info
        info = SettleInfo(
            base.disposition, http_status=base.http_status or 200,
            transport_error=base.transport_error, outcome=base.outcome, effect=base.effect,
            finish_reason=base.finish_reason, prompt_tokens=base.prompt_tokens,
            completion_tokens=base.completion_tokens,
            reasoning_tokens=base.reasoning_tokens, cached_tokens=base.cached_tokens,
            reported_micro_usd=base.reported_micro_usd, served_model=base.served_model,
            served_provider=base.served_provider, latency_ms=raw.latency_ms,
            reply_sha256=base.reply_sha256, reply_chars=base.reply_chars, late=late,
            retry_until=base.retry_until)
        self.gate.settle(ticket, info)
        kind = Kind.OK if info.disposition is Disposition.SETTLED else Kind.HTTP_ERROR
        return EgressResult(kind, raw=raw, info=info, value=parsed.value, ticket=ticket)

    def _fetch(self, req: EgressRequest, budget: float, reply_cap: int) -> RawReply:
        """One POST, read through ``.stream()`` and cut at ``reply_cap`` bytes."""
        started = time.monotonic()
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        assert {k.lower() for k in headers} <= ALLOWED_HEADERS
        url = endpoint_for(req.route, req.decision_path)
        payload = json.dumps(req.body, separators=(",", ":"), allow_nan=False).encode()
        try:
            with self._client.stream("POST", url, headers=headers, content=payload,
                                     timeout=budget) as resp:
                kept = {k: v for k, v in
                        ((name.lower(), value) for name, value in resp.headers.items())
                        if k in _KEPT_HEADERS}
                buffer = bytearray()
                truncated = False
                for chunk in resp.iter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > reply_cap:
                        del buffer[reply_cap:]
                        truncated = True
                        break
                return RawReply(resp.status_code, self._scrub_bytes(bytes(buffer)), truncated,
                                kept, None, "", int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return RawReply(None, b"", False, {}, _error_kind(exc),
                            self._scrub(f"{type(exc).__name__}: {exc}"),
                            int((time.monotonic() - started) * 1000))

    def _scrub(self, text: str) -> str:
        """The key is removed from anything read back from the wire or from an
        exception, so that no detail string, hash or log line downstream can carry
        it: a provider that echoes the bearer token in an error body is not a rare
        thing."""
        if len(self._api_key) < MIN_SECRET_LEN:
            return text
        return text.replace(self._api_key, "[REDACTED]")

    def _scrub_bytes(self, data: bytes) -> bytes:
        if len(self._api_key) < MIN_SECRET_LEN:
            return data
        return data.replace(self._api_key.encode("utf-8", "replace"), b"[REDACTED]")
