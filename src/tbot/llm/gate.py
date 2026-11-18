"""The one gate in front of every outbound model call.

Every request that carries a prompt to a model host passes through an
:class:`EgressGate` twice: when it is submitted (:meth:`~EgressGate.admit`) and
again, on the worker thread, immediately before the socket
(:meth:`~EgressGate.recheck`). The gate makes regular trading hours, the pre-open
plan, the pinned model and price, the per-host breaker, the dollar and token
reservation, the kill file, the owner check and the identity rule hold **by
construction** rather than by convention:

* :class:`~tbot.llm.client.OpenRouterClient` and
  :class:`~tbot.llm.decision.DecisionClient` take a gate as a REQUIRED argument
  with no default. Production constructs the first at exactly two places:
  ``app._build_agents`` with :class:`DenyAll`, so the old in-bot layer cannot send
  at all, and the sidecar with :class:`LiveGate`. A test that needs a client uses
  ``tests/_permissive_gate.PermissiveTestGate``, which cannot be imported from
  ``src``. A bypass flag would make the gate a default-open convention that the
  next caller, or the retained old layer, bypasses.
* The gate is **restrictive only**. It can make a model call impossible; it cannot
  place, size, price, delay or gate an order, and nothing here is imported by the
  trading path (``tests/test_model_layer_import_boundary.py``).
* Everything in :meth:`LiveGate.admit` runs inside one ``try`` that **fails
  closed**: an exception is a refusal, never a pass.
* It has no ``now`` parameter. It reads :func:`tbot.llm.hours.wall_now`, so the
  snapshot's ingest time, a replay's time or a caller's time can never open it.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import logging
import os
import threading
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from tbot.compute.timeto import market_date as market_date_of
from tbot.llm import hours
from tbot.llm.breaker import BreakerEffect, HostBreaker, breaker_effect
from tbot.llm.budget import USE_SPECS, LlmSettings, Plan, model_enabled
from tbot.llm.hours import HoursReason, Use
from tbot.llm.pinned import HOST, Route, body_problem, lookup
from tbot.llm.spend import Limits, Reservation, Settlement, SpendLedger

__all__ = [
    "COUNCIL_KEY",
    "SKEW_LIMIT_S",
    "Admission",
    "DenyAll",
    "Disposition",
    "Effect",
    "EgressGate",
    "EgressRequest",
    "LiveGate",
    "Refusal",
    "ReleaseWhy",
    "SettleInfo",
    "Ticket",
    "resolve_shadow_key",
]

log = logging.getLogger(__name__)

SKEW_LIMIT_S = 60.0
"""A reply whose ``Date`` header is further than this from the wall clock closes
the account for the market date."""

LISTING_KEY = (HOST, "listing")
COUNCIL_KEY = (HOST, "council")
"""The breaker key for a council pass (``admit_council_call``): isolated from the
listing GET's own breaker key, because the two are different kinds of failure --
one GET against a public endpoint, one or more POSTs with a prompt to a rotating
free-model roster -- and must not trip each other's breaker."""
COUNCIL_PROBE_ID = "council"
"""The probe id every council ticket passes to ``HostBreaker.allow``, at admission and
again at the recheck. After a cooldown the breaker lets ONE probe through and refuses
every caller that does not present that probe's id until its outcome is recorded. The
pinned path presents ``call_key`` at both steps; the council path passed nothing, so the
recheck of the very ticket just admitted was refused, the probe was never sent, and the key
stayed "probing" for good: three failures in a row shut the parameter council, the
per-trade advisory and the daily review (one key) until the sidecar restarted.

One shared id, not one per ticket, on purpose. Every ``_ask_*`` pass takes its own
pass-level ``admit_council_call()`` ticket and releases it with no outcome, and each call
then admits and rechecks again: a per-ticket id would let the pass-level ticket hold the
probe and refuse the calls it was taken for. With one id any council ticket is the probe
until an outcome is recorded: a success closes the key, a failure re-opens it with the
normal backoff (``HostBreaker.record_failure``), and a probe that never reports does not
wedge the key."""


class Refusal(StrEnum):
    """Why a call was not made. Closed: a new reason is a new member and a test."""

    NAIVE_TIMESTAMP = "NAIVE_TIMESTAMP"
    CALENDAR_UNREADABLE = "CALENDAR_UNREADABLE"
    NO_SESSION = "NO_SESSION"
    NOT_RTH = "NOT_RTH"
    OUTSIDE_USE_WINDOW = "OUTSIDE_USE_WINDOW"
    KILL_FILE = "KILL_FILE"
    NOT_OWNER = "NOT_OWNER"
    SHADOW_OFF = "SHADOW_OFF"
    LEGACY_USE = "LEGACY_USE"
    DENY_ALL = "DENY_ALL"
    NO_PLAN = "NO_PLAN"
    PLAN_LATE = "PLAN_LATE"
    PLAN_NOT_ARMED = "PLAN_NOT_ARMED"
    MODEL_NOT_PINNED = "MODEL_NOT_PINNED"
    MODEL_STUDY_ONLY = "MODEL_STUDY_ONLY"
    MODEL_PIN_MISMATCH = "MODEL_PIN_MISMATCH"
    MODEL_PAUSED = "MODEL_PAUSED"
    ACCOUNT_PAUSED = "ACCOUNT_PAUSED"
    ROUTE_PAUSED = "ROUTE_PAUSED"
    BREAKER_OPEN = "BREAKER_OPEN"
    PROMPT_OVER_BUDGET = "PROMPT_OVER_BUDGET"
    NO_CALL_KEY = "NO_CALL_KEY"
    ALREADY_ASKED = "ALREADY_ASKED"
    ATTEMPTS_EXHAUSTED = "ATTEMPTS_EXHAUSTED"
    USE_CAP = "USE_CAP"
    HOURLY_CAP = "HOURLY_CAP"
    DAY_CALLS = "DAY_CALLS"
    DAY_TOKENS = "DAY_TOKENS"
    DAY_USD = "DAY_USD"
    MONTH_USD = "MONTH_USD"
    LEDGER_UNAVAILABLE = "LEDGER_UNAVAILABLE"
    LEDGER_BUSY = "LEDGER_BUSY"
    BODY_KEY_NOT_ALLOWED = "BODY_KEY_NOT_ALLOWED"
    NO_TICKET = "NO_TICKET"
    REASONING_NOT_OFF = "REASONING_NOT_OFF"
    CLOCK_SKEW = "CLOCK_SKEW"


class Disposition(StrEnum):
    SETTLED = "SETTLED"
    RELEASED = "RELEASED"
    UNKNOWN = "UNKNOWN"


class ReleaseWhy(StrEnum):
    """Why a reservation is given back without a reply having been read."""

    RECHECK_REFUSED = "RECHECK_REFUSED"
    CANCELLED_QUEUED = "CANCELLED_QUEUED"
    NOT_SENT = "NOT_SENT"
    """A connect-class failure: no byte of the request left. Not booked, but a
    failure for the host's breaker."""


class Effect(StrEnum):
    """What a provider's answer means for the gate beyond this one call."""

    NONE = "NONE"
    AUTH_REJECTED = "AUTH_REJECTED"
    CREDIT_EXHAUSTED = "CREDIT_EXHAUSTED"
    MODEL_POLICY = "MODEL_POLICY"
    MODEL_GONE = "MODEL_GONE"
    ROUTE_REJECTED = "ROUTE_REJECTED"
    ROUTE_NOT_FOUND = "ROUTE_NOT_FOUND"


@dataclass(frozen=True, slots=True, eq=False)
class EgressRequest:
    """One outbound request, as the gate sees it. The body is exactly what would
    be sent; the gate checks it and the transport sends it unchanged."""

    route: Route
    model_id: str
    use: Use
    call_key: str
    body: Mapping[str, object]
    est_prompt_tokens: int
    max_out_tokens: int
    prompt_sha256: str
    prompt_chars: int
    prompt_version: str = ""
    attempt: int = 1
    free: bool = False
    rate_in_micro: int | None = None
    rate_out_micro: int | None = None
    reasoning: str = "off"
    temperature: float | None = 0.0
    decision_path: str = "v1_systemone"
    council: bool = False
    """A council-panel request (see :class:`Ticket`'s own flag of the same name):
    admitted and rechecked through ``admit_council_call``/its recheck
    counterpart instead of the pinned ``admit``/``recheck`` pair, by
    :meth:`~tbot.llm.egress.Egress.execute`'s own dispatch on this flag -- the
    one, audited socket still sends it, just not through the abstraction built
    for 1-2 hand-reviewed, dated, pinned models."""

    @property
    def legacy(self) -> bool:
        return self.use is Use.LEGACY


@dataclass(frozen=True, slots=True, eq=False)
class Ticket:
    """Proof that a request was admitted, and what was reserved for it."""

    call_key: str
    market_date: dt.date
    model_id: str
    route: Route | None
    use: Use | None
    sent_at_utc: dt.datetime
    reserved_micro_usd: int = 0
    reserved_tokens: int = 0
    listing: bool = False
    council: bool = False
    """A council-panel ticket (``admit_council_call``): no pin, no price, no
    reservation -- the rotating free-model roster cannot be forced through the
    abstraction built for 1-2 hand-reviewed, dated, pinned models. Mutually
    exclusive with ``listing`` in practice, each with its own breaker key."""

    @property
    def breaker_key(self) -> tuple[str, str]:
        if self.council:
            return COUNCIL_KEY
        return LISTING_KEY if self.listing or self.route is None else (HOST, self.route.value)


@dataclass(frozen=True, slots=True, eq=False)
class Admission:
    ok: bool
    refusal: Refusal | None = None
    detail: str = ""
    ticket: Ticket | None = None


@dataclass(frozen=True, slots=True)
class SettleInfo:
    """What happened to an admitted request, as the transport read it."""

    disposition: Disposition
    http_status: int | None = None
    transport_error: str | None = None
    outcome: str = ""
    effect: Effect = Effect.NONE
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None
    reported_micro_usd: int | None = None
    served_model: str | None = None
    served_provider: str | None = None
    latency_ms: int | None = None
    reply_sha256: str | None = None
    reply_chars: int | None = None
    late: bool = False
    retry_until: dt.datetime | None = None


class EgressGate(Protocol):
    """What the transport needs from a gate."""

    def admit(self, req: EgressRequest) -> Admission: ...

    def recheck(self, ticket: Ticket) -> Admission: ...

    def settle(self, ticket: Ticket, info: SettleInfo) -> None: ...

    def release(self, ticket: Ticket, why: ReleaseWhy) -> None: ...

    def admit_listing(self) -> Admission: ...

    def admit_council_call(self) -> Admission: ...

    def observe_server_date(self, header: str | None, local: dt.datetime) -> None: ...

    def status(self) -> dict: ...


class DenyAll:
    """Refuses everything with ``DENY_ALL``. What the in-bot layer is built with."""

    def admit(self, req: EgressRequest) -> Admission:
        return Admission(False, Refusal.DENY_ALL, "this client was built with DenyAll")

    def recheck(self, ticket: Ticket) -> Admission:
        return Admission(False, Refusal.DENY_ALL, "this client was built with DenyAll")

    def settle(self, ticket: Ticket, info: SettleInfo) -> None:
        return None

    def release(self, ticket: Ticket, why: ReleaseWhy) -> None:
        return None

    def admit_listing(self) -> Admission:
        return Admission(False, Refusal.DENY_ALL, "this client was built with DenyAll")

    def admit_council_call(self) -> Admission:
        return Admission(False, Refusal.DENY_ALL, "this client was built with DenyAll")

    def observe_server_date(self, header: str | None, local: dt.datetime) -> None:
        return None

    def status(self) -> dict:
        return {"gate": "DenyAll", "refusals": {}}


def resolve_shadow_key(env: Mapping[str, str]) -> str:
    """The shadow key, read from ``OPENROUTER_SHADOW_KEY`` and nowhere else.

    ``''`` when it is absent, blank, or the same string as ``OPENROUTER_API_KEY``:
    the bot's own key must never be the sidecar's, because a runaway there would be
    spending the bot's balance, and the fallback to "the key that is there" is the
    mistake this refuses to make.
    """
    key = str(env.get("OPENROUTER_SHADOW_KEY", "") or "").strip()
    bots = str(env.get("OPENROUTER_API_KEY", "") or "").strip()
    if not key or (bots and key == bots):
        return ""
    return key


_STICKY_REASONS = frozenset({Refusal.DAY_CALLS, Refusal.DAY_TOKENS, Refusal.DAY_USD,
                             Refusal.MONTH_USD})
_RECORDLESS = frozenset({Refusal.NAIVE_TIMESTAMP, Refusal.CALENDAR_UNREADABLE})
_HOURS_TO_REFUSAL = {
    HoursReason.NAIVE_TIMESTAMP: Refusal.NAIVE_TIMESTAMP,
    HoursReason.CALENDAR_UNREADABLE: Refusal.CALENDAR_UNREADABLE,
    HoursReason.NO_SESSION: Refusal.NO_SESSION,
    HoursReason.NOT_RTH: Refusal.NOT_RTH,
    HoursReason.OUTSIDE_USE_WINDOW: Refusal.OUTSIDE_USE_WINDOW,
}


class _Closed(Exception):
    """Raised inside the gate's checks to refuse; never leaves the gate."""

    def __init__(self, refusal: Refusal, detail: str = "",
                 market_date: dt.date | None = None) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal
        self.detail = detail
        self.market_date = market_date


class LiveGate:
    """The real gate, held only by the sidecar.

    ``settings`` is a :class:`~tbot.llm.budget.LlmSettings` or a callable returning
    one (read at every admit, so a tightened configuration applies at the next
    call); ``plan_reader`` maps a market date to that day's plan row;
    ``owner_proof`` is a callable the sidecar supplies from its ``llm.lock``
    (REQUIRED: a gate that cannot tell whether its process owns the lock would
    admit a second caller); ``kill_file`` is the path whose existence stops the
    next call without a restart. ``clock`` exists for tests only and no production
    code passes it.
    """

    def __init__(self, settings: LlmSettings | Callable[[], LlmSettings],
                 spend: SpendLedger, breaker: HostBreaker,
                 plan_reader: Callable[[dt.date], Plan | None],
                 owner_proof: Callable[[], bool], kill_file: str | Path,
                 clock: Callable[[], dt.datetime] | None = None) -> None:
        self._settings_src = settings
        self.spend = spend
        self.breaker = breaker
        self._plan_reader = plan_reader
        self._owner = owner_proof
        self._kill_file = Path(kill_file)
        self._clock = clock
        self._lock = threading.Lock()
        self._refusals: Counter[str] = Counter()
        self._warned: set[tuple[str, str, str]] = set()
        self._date_ignored = 0
        self._last_skew: str | None = None

    # ------------------------------------------------------------ helpers
    def _now(self) -> dt.datetime:
        return self._clock() if self._clock is not None else hours.wall_now()

    def settings(self) -> LlmSettings:
        src = self._settings_src
        return src() if callable(src) else src

    def _kill_present(self) -> bool:
        try:
            os.stat(self._kill_file)
            return True
        except FileNotFoundError:
            return False
        except Exception:
            return True   # an unreadable kill file is a present one

    def _owns(self) -> bool:
        try:
            return bool(self._owner())
        except Exception:
            return False

    def _warn_once(self, key: tuple[str, str, str], message: str) -> None:
        with self._lock:
            if key in self._warned:
                return
            self._warned.add(key)
        log.warning(message)

    # ---------------------------------------------------------- the checks
    def _preconditions(self, now: dt.datetime, settings: LlmSettings, use: Use,
                       model_id: str, route: Route | None) -> hours.HoursCheck:
        """The checks admit and recheck share, in the order they are made."""
        if not settings.shadow_enabled:
            raise _Closed(Refusal.SHADOW_OFF, "llm_shadow_enabled is off")
        if settings.problems:
            raise _Closed(Refusal.SHADOW_OFF, f"OFF: {settings.off_reason}")
        if use is Use.LEGACY:
            raise _Closed(Refusal.LEGACY_USE, "the old in-bot layer is never admitted here")
        if not self._owns():
            raise _Closed(Refusal.NOT_OWNER, "this process does not hold llm.lock")
        if self._kill_present():
            raise _Closed(Refusal.KILL_FILE, str(self._kill_file))
        check = hours.check(now, use, settings.window_end_margin_min,
                            settings.window_start_et, settings.preopen_enabled)
        if not check.ok:
            raise _Closed(_HOURS_TO_REFUSAL[check.reason], check.detail, check.market_date)
        return check

    def _pauses(self, now: dt.datetime, day: dt.date, model_id: str,
                route: Route | None) -> None:
        states = self.spend.active_states(day.isoformat(), now)
        if states is None:
            raise _Closed(Refusal.LEDGER_UNAVAILABLE,
                          self.spend.unavailable_reason or "pause table unreadable", day)
        for scope, key, state, reason in states:
            if scope == "account":
                refusal, default = None, Refusal.ACCOUNT_PAUSED
            elif scope == "model" and key == model_id:
                refusal, default = None, Refusal.MODEL_PAUSED
            elif scope == "route" and route is not None and key == route.value:
                refusal, default = None, Refusal.ROUTE_PAUSED
            else:
                continue
            if state == "EXHAUSTED":
                try:
                    refusal = Refusal(reason)
                except ValueError:
                    refusal = None
            raise _Closed(refusal or default, f"{state}: {reason}", day)

    def _check_breaker(self, now: dt.datetime, day: dt.date, route: Route,
                       probe_id: str | None = None) -> None:
        if not self.breaker.allow((HOST, route.value), now, probe_id=probe_id):
            until = self.breaker.until((HOST, route.value), now)
            raise _Closed(Refusal.BREAKER_OPEN,
                          f"open until {until.isoformat() if until else '?'}", day)

    def _plan_for(self, now: dt.datetime, check: hours.HoursCheck, use: Use) -> Plan:
        day = check.market_date
        try:
            plan = self._plan_reader(day)
        except Exception as exc:
            raise _Closed(Refusal.LEDGER_UNAVAILABLE,
                          f"plan unreadable: {type(exc).__name__}", day) from exc
        if plan is None:
            raise _Closed(Refusal.NO_PLAN, f"no plan row for {day.isoformat()}", day)
        opened = check.session.open.astimezone(dt.UTC)
        if plan.written_at_utc is None or plan.written_at_utc >= opened:
            raise _Closed(Refusal.PLAN_LATE,
                          f"plan written {plan.written_at_utc} is not before the open "
                          f"{opened.isoformat()}", day)
        if not plan.armed:
            raise _Closed(Refusal.PLAN_NOT_ARMED, f"{plan.state}: {plan.reason}", day)
        if (use in (Use.NEWS, Use.DRIVE) and plan.window_end_utc is not None
                and now >= plan.window_end_utc):
            raise _Closed(Refusal.OUTSIDE_USE_WINDOW,
                          f"the plan's window ended {plan.window_end_utc.isoformat()}", day)
        return plan

    # ---------------------------------------------------------------- admit
    def admit(self, req: EgressRequest) -> Admission:
        """Admit ``req`` and reserve its worst case, or refuse it with a reason.

        Fails CLOSED: an exception anywhere in here is a refusal.
        """
        day: dt.date | None = None
        try:
            return self._admit(req)
        except _Closed as closed:
            return self._refuse(req, closed.refusal, closed.detail, closed.market_date)
        except Exception as exc:
            log.error("model gate failed closed (%s)", type(exc).__name__, exc_info=True)
            return self._refuse(req, Refusal.DENY_ALL, f"gate error {type(exc).__name__}",
                                day, record=False)

    def _admit(self, req: EgressRequest) -> Admission:
        now = self._now()
        settings = self.settings()
        check = self._preconditions(now, settings, req.use, req.model_id, req.route)
        day = check.market_date
        plan = self._plan_for(now, check, req.use)

        pin = lookup(req.model_id)
        if pin is None:
            raise _Closed(Refusal.MODEL_NOT_PINNED, f"{req.model_id!r} is not pinned", day)
        if not pin.live:
            raise _Closed(Refusal.MODEL_STUDY_ONLY, f"{pin.model_id} is study-only", day)
        if (req.route is not pin.route or req.free
                or req.rate_in_micro != pin.rate_in_micro_per_mtok
                or req.rate_out_micro != pin.rate_out_micro_per_mtok
                or req.body.get("model") != pin.request_model_id):
            raise _Closed(Refusal.MODEL_PIN_MISMATCH,
                          f"route/price/free flag/body model differ from the pin of "
                          f"{pin.model_id}", day)
        if req.reasoning != pin.reasoning:
            raise _Closed(Refusal.REASONING_NOT_OFF,
                          f"reasoning {req.reasoning!r}, the pin says {pin.reasoning!r}", day)
        problem = body_problem(req.route, req.body, legacy=False)
        if problem:
            raise _Closed(Refusal.BODY_KEY_NOT_ALLOWED, problem, day)
        self._cross_check_body(req, day)
        if not model_enabled(settings, pin.model_id):
            raise _Closed(Refusal.SHADOW_OFF, f"{pin.model_id} is switched off", day)

        self._pauses(now, day, pin.model_id, req.route)
        self._check_breaker(now, day, req.route, probe_id=req.call_key)

        spec = USE_SPECS[req.use]
        in_cap = spec.in_cap(req.route)
        out_cap = settings.out_cap(req.route, req.use)
        if req.est_prompt_tokens > min(in_cap, pin.context):
            raise _Closed(Refusal.PROMPT_OVER_BUDGET,
                          f"estimated {req.est_prompt_tokens} tokens over {in_cap}", day)
        if not 0 < req.max_out_tokens <= out_cap:
            raise _Closed(Refusal.PROMPT_OVER_BUDGET,
                          f"output cap {req.max_out_tokens} is not within 1..{out_cap}", day)
        if not req.call_key:
            raise _Closed(Refusal.NO_CALL_KEY, "the caller supplied no call key", day)

        reserved_micro = pin.cost_micro(in_cap, req.max_out_tokens)
        reserved_tokens = in_cap + req.max_out_tokens
        limits = self._limits(settings, plan, check, req.use, spec.max_attempts)
        result = self.spend.reserve(
            Reservation(
                call_key=req.call_key, market_date=day.isoformat(), model_id=pin.model_id,
                route=req.route.value, use=req.use.value, prompt_version=req.prompt_version,
                attempt=req.attempt, requested_at=now, reserved_micro_usd=reserved_micro,
                reserved_tokens=reserved_tokens, est_prompt_tokens=req.est_prompt_tokens,
                rate_in_micro=pin.rate_in_micro_per_mtok,
                rate_out_micro=pin.rate_out_micro_per_mtok, reasoning=req.reasoning,
                temperature=req.temperature, max_tokens=req.max_out_tokens,
                prompt_sha256=req.prompt_sha256, prompt_chars=req.prompt_chars),
            limits)
        if not result.ok:
            refusal = Refusal(result.refusal)
            if refusal in _STICKY_REASONS:
                self._exhaust(refusal, pin.model_id, day, result.detail)
            raise _Closed(refusal, result.detail, day)
        return Admission(True, ticket=Ticket(
            call_key=req.call_key, market_date=day, model_id=pin.model_id, route=req.route,
            use=req.use, sent_at_utc=now, reserved_micro_usd=reserved_micro,
            reserved_tokens=reserved_tokens))

    def _limits(self, settings: LlmSettings, plan: Plan, check: hours.HoursCheck,
                use: Use, max_attempts: int) -> Limits:
        """``min(plan row, config now)`` for every cap: tightening applies at the
        next call, and loosening waits for the next market date's row."""
        num, den = plan.factor
        scale = (num, den) if den else (0, 1)
        if use is Use.CANARY:
            config_cap = settings.cap(use)
        else:
            config_cap = (max(settings.cap(use), 0) * scale[0]) // scale[1]
        use_cap = min(plan.cap_for(use), config_cap)
        ceilings = plan.ceilings
        hour_cap = first30 = None
        if use is Use.NEWS:
            hour_cap = min(plan.news_per_hour_cap, settings.news_per_hour_cap)
            first30 = use_cap // 4
        day_calls = min(ceilings["day_calls"], settings.day_calls)
        day_tokens = min(ceilings["day_tokens"], settings.day_tokens)
        day_usd_micro = min(ceilings["day_usd_micro"], settings.day_usd_micro)

        if check.phase is hours.Phase.PREOPEN:
            day_calls = int(day_calls * 0.4)
            day_tokens = int(day_tokens * 0.4)
            day_usd_micro = int(day_usd_micro * 0.4)

        return Limits(
            use_cap=use_cap, max_attempts=max_attempts,
            day_calls=day_calls,
            day_tokens=day_tokens,
            day_usd_micro=day_usd_micro,
            month_usd_micro=min(ceilings["month_usd_micro"], settings.month_usd_micro),
            month_dates=tuple(d.isoformat() for d in hours.last_sessions(check.market_date, 21)),
            hour_cap=hour_cap, first30_cap=first30,
            session_open=check.session.open.astimezone(dt.UTC))

    @staticmethod
    def _cross_check_body(req: EgressRequest, day: dt.date) -> None:
        """Cross-check request body against egress reservation fields (H1a)."""
        if req.route is Route.CHAT and not req.legacy:
            body_max = req.body.get("max_tokens")
            if not isinstance(body_max, int) or isinstance(body_max, bool) or body_max != req.max_out_tokens:
                raise _Closed(Refusal.MODEL_PIN_MISMATCH,
                              f"body max_tokens ({body_max!r}) does not equal reserved cap ({req.max_out_tokens})", day)
            if req.body.get("stream") is not False:
                raise _Closed(Refusal.BODY_KEY_NOT_ALLOWED, "body stream must be False", day)
            if req.body.get("temperature") != 0.0 and req.body.get("temperature") != 0:
                raise _Closed(Refusal.BODY_KEY_NOT_ALLOWED, "body temperature must be 0", day)
            if req.body.get("reasoning") != {"enabled": False}:
                raise _Closed(Refusal.REASONING_NOT_OFF, "body reasoning must be disabled", day)

        from tbot.llm.prompt_shape import estimate_tokens
        if req.route is Route.CHAT:
            messages = req.body.get("messages")
            if isinstance(messages, list):
                prompt_tokens = sum(
                    estimate_tokens(str(m.get("content", "")))
                    for m in messages if isinstance(m, Mapping)
                )
                if prompt_tokens > req.est_prompt_tokens + 16:
                    raise _Closed(Refusal.PROMPT_OVER_BUDGET,
                                  f"body prompt tokens ({prompt_tokens}) exceed reservation ({req.est_prompt_tokens})", day)
        elif req.route is Route.DECISION:
            import json
            state = req.body.get("state", "")
            questions = req.body.get("questions", {})
            try:
                state_str = json.dumps(state, ensure_ascii=True)
                q_str = json.dumps(questions, ensure_ascii=True)
                prompt_tokens = estimate_tokens(state_str) + estimate_tokens(q_str)
                if prompt_tokens > req.est_prompt_tokens + 16:
                    raise _Closed(Refusal.PROMPT_OVER_BUDGET,
                                  f"body prompt tokens ({prompt_tokens}) exceed reservation ({req.est_prompt_tokens})", day)
            except (TypeError, ValueError):
                pass

    def _exhaust(self, refusal: Refusal, model_id: str, day: dt.date, detail: str) -> None:
        """A ceiling reached is sticky for the market date: it does not re-arm at
        20:00 Eastern (midnight UTC), nor when a release lowers the sum."""
        scope, key = (("account", "account")
                      if refusal in (Refusal.DAY_USD, Refusal.MONTH_USD)
                      else ("model", model_id))
        self.spend.set_state(scope, key, day.isoformat(), "EXHAUSTED", refusal.value)
        self._warn_once((day.isoformat(), key, refusal.value),
                        f"model budget exhausted for {day.isoformat()} ({refusal.value}: "
                        f"{detail}); no more model calls until the next market date")

    def _refuse(self, req: EgressRequest, refusal: Refusal, detail: str,
                day: dt.date | None, *, record: bool = True) -> Admission:
        with self._lock:
            self._refusals[refusal.value] += 1
        if record and day is not None and refusal not in _RECORDLESS:
            self.spend.record_refusal(
                call_key=req.call_key, market_date=day.isoformat(),
                model_id=str(req.model_id)[:80], route=req.route.value, use=req.use.value,
                prompt_version=req.prompt_version, attempt=req.attempt,
                reason=refusal.value, at=self._now())
        return Admission(False, refusal, detail[:300])

    # -------------------------------------------------------------- recheck
    def recheck(self, ticket: Ticket) -> Admission:
        """Repeat the checks that can change in the seconds a request waited.

        A request queued at 15:29:58 can start after the window, so the transport
        calls this immediately before the socket. No second reservation is made.

        A council ticket (:attr:`Ticket.council`) is rechecked by
        :meth:`_recheck_council` instead: the same lighter set
        :meth:`admit_council_call` already admitted it with, not the pinned,
        hours-and-plan-gated checks below, which a council ticket's ``use`` and
        ``route`` (``None``) could not satisfy even if it tried.
        """
        if ticket.council:
            return self._recheck_council(ticket)
        try:
            now = self._now()
            settings = self.settings()
            if ticket.use is None or ticket.route is None:
                raise _Closed(Refusal.NO_TICKET, "not a model-call ticket")
            check = self._preconditions(now, settings, ticket.use, ticket.model_id,
                                        ticket.route)
            if check.market_date != ticket.market_date:
                raise _Closed(Refusal.OUTSIDE_USE_WINDOW,
                              f"reserved on {ticket.market_date}, sent on {check.market_date}",
                              check.market_date)
            plan = self._plan_reader(check.market_date)
            if (plan is not None and ticket.use in (Use.NEWS, Use.DRIVE)
                    and plan.window_end_utc is not None and now >= plan.window_end_utc):
                raise _Closed(Refusal.OUTSIDE_USE_WINDOW, "the plan's window has ended",
                              check.market_date)
            self._pauses(now, check.market_date, ticket.model_id, ticket.route)
            self._check_breaker(now, check.market_date, ticket.route, probe_id=ticket.call_key)
            return Admission(True, ticket=ticket)
        except _Closed as closed:
            with self._lock:
                self._refusals[closed.refusal.value] += 1
            return Admission(False, closed.refusal, closed.detail[:300])
        except Exception as exc:
            log.error("model gate recheck failed closed (%s)", type(exc).__name__)
            return Admission(False, Refusal.DENY_ALL, f"gate error {type(exc).__name__}")

    def _recheck_council(self, ticket: Ticket) -> Admission:
        """The council's own recheck, mirroring :meth:`admit_council_call`'s own
        checks exactly (shadow off, owner, kill file, breaker) rather than the
        pinned path's hours-and-plan checks above, which do not apply to it."""
        try:
            now = self._now()
            settings = self.settings()
            if not settings.shadow_enabled:
                raise _Closed(Refusal.SHADOW_OFF, "llm_shadow_enabled is off")
            if settings.problems:
                raise _Closed(Refusal.SHADOW_OFF, f"OFF: {settings.off_reason}")
            if not self._owns():
                raise _Closed(Refusal.NOT_OWNER, "this process does not hold llm.lock")
            if self._kill_present():
                raise _Closed(Refusal.KILL_FILE, str(self._kill_file))
            if not self.breaker.allow(COUNCIL_KEY, now, probe_id=COUNCIL_PROBE_ID):
                raise _Closed(Refusal.BREAKER_OPEN, "the council breaker is open")
            return Admission(True, ticket=ticket)
        except _Closed as closed:
            with self._lock:
                self._refusals[closed.refusal.value] += 1
            return Admission(False, closed.refusal, closed.detail[:300])
        except Exception as exc:
            log.error("model gate council recheck failed closed (%s)", type(exc).__name__)
            return Admission(False, Refusal.DENY_ALL, f"gate error {type(exc).__name__}")

    # --------------------------------------------------------------- listing
    def admit_listing(self) -> Admission:
        """Permission for the keyless model-list GET. It carries no prompt and is
        deliberately not hour-gated; the breaker, the kill file and the owner check
        still apply."""
        try:
            now = self._now()
            settings = self.settings()
            if not settings.shadow_enabled:
                return Admission(False, Refusal.SHADOW_OFF, "llm_shadow_enabled is off")
            if settings.problems:
                return Admission(False, Refusal.SHADOW_OFF, f"OFF: {settings.off_reason}")
            if not self._owns():
                return Admission(False, Refusal.NOT_OWNER, "this process does not hold llm.lock")
            if self._kill_present():
                return Admission(False, Refusal.KILL_FILE, str(self._kill_file))
            if not self.breaker.allow(LISTING_KEY, now):
                return Admission(False, Refusal.BREAKER_OPEN, "the listing breaker is open")
            return Admission(True, ticket=Ticket(
                call_key="", market_date=market_date_of(now), model_id="", route=None,
                use=None, sent_at_utc=now, listing=True))
        except Exception as exc:
            return Admission(False, Refusal.DENY_ALL, f"gate error {type(exc).__name__}")

    def admit_council_call(self) -> Admission:
        """Permission for one nightly parameter-council pass.

        Modeled on :meth:`admit_listing`, deliberately: the council's panel is
        OpenRouter's rotating free-model roster (:class:`tbot.llm.catalog.
        ModelCatalog`'s top few, re-ranked every refresh), never a hand-reviewed,
        dated, pinned model, so ``admit`` -- built entirely around
        :func:`tbot.llm.pinned.lookup` finding an exact pin -- cannot be used for
        it; forcing a rotating roster through that abstraction would mean pinning
        and dating four free models that can each disappear between refreshes.

        What this checks, and what it does not: shadow off, the owner proof, the
        kill file and a breaker of this call's own (:data:`COUNCIL_KEY`, isolated
        from the listing GET's) all apply, exactly as :meth:`admit_listing`'s do.
        The trading-hours window and the day's plan row do NOT apply: a council
        pass reviews a tuning proposal, not a trading-hours question, and there is
        no per-call price to reserve against a plan (free models cost nothing,
        and :attr:`Ticket.council` keeps :meth:`settle` and :meth:`release` from
        touching the spend ledger at all, the same way ``listing`` already does).
        """
        try:
            now = self._now()
            settings = self.settings()
            if not settings.shadow_enabled:
                return Admission(False, Refusal.SHADOW_OFF, "llm_shadow_enabled is off")
            if settings.problems:
                return Admission(False, Refusal.SHADOW_OFF, f"OFF: {settings.off_reason}")
            if not self._owns():
                return Admission(False, Refusal.NOT_OWNER, "this process does not hold llm.lock")
            if self._kill_present():
                return Admission(False, Refusal.KILL_FILE, str(self._kill_file))
            if not self.breaker.allow(COUNCIL_KEY, now, probe_id=COUNCIL_PROBE_ID):
                return Admission(False, Refusal.BREAKER_OPEN, "the council breaker is open")
            return Admission(True, ticket=Ticket(
                call_key="", market_date=market_date_of(now), model_id="", route=None,
                use=None, sent_at_utc=now, council=True))
        except Exception as exc:
            return Admission(False, Refusal.DENY_ALL, f"gate error {type(exc).__name__}")

    def note_listing(self, model_id: str, status: str, detail: str,
                     day: dt.date | None = None) -> None:
        """Apply a listing comparison: drift pauses the model; a missing model
        pauses it only when the pin says the listing must carry it."""
        pin = lookup(model_id)
        if pin is None:
            return
        when = (day or market_date_of(self._now())).isoformat()
        if status == "DRIFT":
            self.spend.set_state("model", model_id, when, "PRICE_DRIFT", detail)
        elif status == "MISSING":
            if pin.listing_required:
                self.spend.set_state("model", model_id, when, "PINNED_MISSING",
                                     "PINNED_MISSING_FROM_LISTING")
            else:
                log.warning("%s is not in the provider's listing; it is not required "
                            "to be, so it is flagged and not paused", model_id)

    # ---------------------------------------------------------------- settle
    def settle(self, ticket: Ticket, info: SettleInfo) -> None:
        """Record what happened. Never raises: the transport must reach its return."""
        try:
            self._settle(ticket, info)
        except Exception:
            log.error("model gate could not settle %s", ticket.call_key, exc_info=True)

    def _breaker(self, ticket: Ticket, info: SettleInfo) -> None:
        effect = breaker_effect(info.http_status, info.transport_error)
        if effect is BreakerEffect.SUCCESS:
            self.breaker.record_success(ticket.breaker_key)
        elif effect is BreakerEffect.FAILURE:
            self.breaker.record_failure(ticket.breaker_key, until=info.retry_until)

    def _settle(self, ticket: Ticket, info: SettleInfo) -> None:
        self._breaker(ticket, info)
        if ticket.listing or ticket.council:
            return
        day = ticket.market_date.isoformat()
        result = self.spend.settle(ticket.call_key, Settlement(
            disposition=info.disposition.value, http_status=info.http_status,
            outcome=info.outcome, finish_reason=info.finish_reason,
            prompt_tokens=info.prompt_tokens, completion_tokens=info.completion_tokens,
            reasoning_tokens=info.reasoning_tokens, cached_tokens=info.cached_tokens,
            reported_micro_usd=info.reported_micro_usd, served_model=info.served_model,
            served_provider=info.served_provider, latency_ms=info.latency_ms,
            reply_sha256=info.reply_sha256, reply_chars=info.reply_chars, late=info.late))
        model = ticket.model_id
        pause = self.spend.set_state
        if result.over_reservation:
            pause("model", model, day, "OVER_RESERVATION",
                  f"settled {result.settled_micro_usd} over {ticket.reserved_micro_usd}")
        if result.price_drift:
            pause("model", model, day, "PRICE_DRIFT",
                  "the provider reported more than 5% above the computed cost")
        pin = lookup(model)
        if (pin is not None and info.served_model is not None
                and info.served_model not in pin.served_ids):
            pause("model", model, day, "SERVED_MISMATCH",
                  f"asked for {model}, served {info.served_model[:80]}")
        if info.disposition is Disposition.SETTLED and info.latency_ms is not None:
            n, p50 = self.spend.latency_p50_ms(model)
            if p50 is not None and p50 >= self.settings().call_timeout_s * 1000:
                pause("model", model, day, "TIMEOUT_MEDIAN",
                      f"median {p50} ms over {n} calls is at or above the timeout")
        effect = info.effect
        if effect is Effect.AUTH_REJECTED:
            pause("account", "account", day, "AUTH_REJECTED", "HTTP 401",
                  until=self._now() + dt.timedelta(hours=1))
        elif effect is Effect.CREDIT_EXHAUSTED:
            pause("account", "account", day, "CREDIT_EXHAUSTED", "HTTP 402")
        elif effect is Effect.MODEL_POLICY:
            pause("model", model, day, "POLICY", "data-collection policy; never relaxed")
        elif effect is Effect.MODEL_GONE:
            pause("model", model, day, "PINNED_MISSING", "the provider no longer serves it")
        elif effect in (Effect.ROUTE_REJECTED, Effect.ROUTE_NOT_FOUND) and ticket.route:
            pause("route", ticket.route.value, day, effect.value,
                  f"HTTP {info.http_status}; never retried with another path or body")

    def release(self, ticket: Ticket, why: ReleaseWhy) -> None:
        """Give a reservation back at once. Never raises."""
        try:
            if why is ReleaseWhy.NOT_SENT:
                self.breaker.record_failure(ticket.breaker_key)
            if not ticket.listing and not ticket.council:
                self.spend.release(ticket.call_key, why.value)
        except Exception:
            log.error("model gate could not release %s", ticket.call_key, exc_info=True)

    # ------------------------------------------------------------ clock skew
    def observe_server_date(self, header: str | None, local: dt.datetime) -> None:
        """Compare a reply's ``Date`` header with the wall clock.

        More than a minute apart closes the account for the market date (sticky).
        It is reactive, so at most one call is already out when it fires. An
        absent or unparseable header is ignored and counted.
        """
        try:
            if not header or local.tzinfo is None:
                raise ValueError("no usable date")
            server = email.utils.parsedate_to_datetime(header)
            if server.tzinfo is None:
                server = server.replace(tzinfo=dt.UTC)
        except (TypeError, ValueError, IndexError):
            with self._lock:
                self._date_ignored += 1
            return
        skew = abs((server - local).total_seconds())
        if skew > SKEW_LIMIT_S:
            day = market_date_of(local).isoformat()
            self._last_skew = f"{skew:.0f}s on {day}"
            self.spend.set_state("account", "account", day, "CLOCK_SKEW",
                                 f"the provider's clock is {skew:.0f}s from this host's")
            self._warn_once((day, "account", "CLOCK_SKEW"),
                            f"host clock is {skew:.0f}s from the provider's; the model "
                            f"gate is closed for {day}")

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        with self._lock:
            refusals = dict(self._refusals)
            ignored = self._date_ignored
        return {
            "gate": "LiveGate",
            "kill_file": self._kill_present(),
            "owner": self._owns(),
            "ledger": self.spend.unavailable_reason or "ok",
            "breaker": self.breaker.snapshot(),
            "refusals_this_process": refusals,
            "date_header_ignored": ignored,
            "last_clock_skew": self._last_skew,
        }

