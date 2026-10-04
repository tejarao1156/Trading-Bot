"""Model router: free models only, chosen by measured quality, never blocking.

The design follows the operator's instruction: use free models and rotate when
one stops serving. The paid tier is switched **off**, not merely last -- see
``allow_paid`` below.

Six safeguards, each from a specific failure, the last four measured live
against OpenRouter on 2026-09-08 over all sixteen free models:

* **No paid tier.** ``allow_paid`` defaults to ``False`` and the default roster
  contains no paid model. The spend machinery is kept because a ceiling that
  exists and is never approached is the correct shape for this control, but
  nothing reaches it by default.
* **Failure classified by message, not status.** A daily-cap 429 means stop
  calling the account until reset; an upstream 429 means stop calling *that
  model*. The same status code, opposite responses.
* **A 200 is not an answer.** Two free models returned HTTP 200 with
  ``content: null`` and ``finish_reason: "length"``, having spent the entire
  completion budget on hidden reasoning. Booking that as a success burns a
  request, returns nothing, and stops the rotation dead on the first model.
  An empty body is a failed attempt and demotes the model.
* **A 403 takes the model out, not the account.** Both
  ``thinkingmachines/inkling*:free`` answer 403 "only available on agentic
  harnesses". That is a permanent property of the model, not a budget problem.
* **Order by measurement, not by position in a list.** Latency across the
  models that answered ran 1.9s to 167s -- an 88x spread inside one roster, and
  the slowest is unusable inside a 60-second cycle. A model that has answered
  quickly is tried before one that has never answered at all.
* **Degrade, never block.** ``complete`` takes a wall-clock deadline and gives
  up inside it. When nothing serves, the caller falls back to deterministic
  scoring. The trading loop never waits on a model.
"""

from __future__ import annotations

import datetime as dt
import inspect
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from tbot.llm.parse import mentions_data_policy, observed_reset
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.market_calendar import ET

__all__ = [
    "DEFAULT_MODELS",
    "DEFAULT_QUOTAS",
    "NOT_SENT",
    "NO_VERDICT",
    "FreeFirstRouter",
    "ModelHealth",
    "ModelSpec",
    "RouteResult",
    "RouterError",
    "classify_error",
    "observed_reset",
]

log = logging.getLogger(__name__)

NOT_SENT = -1
"""Status for a request that never left this process.

A request cancelled while queued behind abandoned slow ones used to come back
as status 0 like a real timeout. The router booked
it against the 50-a-day allowance and blamed the model for it: measured by the
audit probe, 4 requests reached the transport and 12 were booked. Nothing sent
is nothing spent, and nobody is blamed.
"""

NO_VERDICT = -2
"""Status for a 200 whose body holds no JSON object when one was asked for.

A fast "I'm sorry, I can't help." was booked as a success, so the model that
refused was the proven, fastest model and led every rotation. The request was
sent and is booked; the model is recorded as failing and moves aside.
"""


class RouterError(RuntimeError):
    """No provider could serve the request."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """One callable model. ``free`` models are tried before any paid one."""

    model_id: str
    provider: str
    free: bool = True
    supports_json: bool = False
    context: int = 128_000
    cost_per_million_input: float = 0.0
    cost_per_million_output: float = 0.0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (
            prompt_tokens * self.cost_per_million_input / 1e6
            + completion_tokens * self.cost_per_million_output / 1e6
        )


@dataclass
class ModelHealth:
    """What this process has observed one model actually do.

    Kept in memory rather than on disk on purpose. It describes the provider's
    condition over the last few minutes -- which endpoint is overloaded right
    now -- and yesterday's reading of that is not evidence about today.
    """

    successes: int = 0
    failures: int = 0
    latency_s: float | None = None
    consecutive_failures: int = 0
    """Failures since the last success. The ordering reads this, not the
    lifetime counts: a model that answered once in 2s and then timed out ten
    times in a row stayed first in every rotation, because the sort asked only
    whether it had *ever* succeeded."""

    def record(self, ok: bool, took_s: float) -> None:
        if ok:
            self.successes += 1
            self.consecutive_failures = 0
            # Exponential, weighted toward the recent call: an endpoint that has
            # just started answering in 2s should not be held to a 60s average
            # it earned while overloaded.
            self.latency_s = (took_s if self.latency_s is None
                              else 0.6 * took_s + 0.4 * self.latency_s)
        else:
            self.failures += 1
            self.consecutive_failures += 1

    @property
    def tried(self) -> bool:
        return bool(self.successes or self.failures)


# The seed roster, and only the seed: :class:`tbot.llm.catalog.ModelCatalog`
# replaces it from the provider's live list at startup and every six hours.
#
# Measured against the real triage prompt on 2026-09-08 15:32 UTC, over all
# sixteen ``:free`` models OpenRouter then listed. These four are the ones that
# returned a parseable directional verdict, ordered by measured latency:
#
#     inclusionai/ling-3.0-flash-fin:free                 1.9s   down/medium
#     nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free  3.5s   down/medium
#     cohere/north-mini-code:free                         5.6s   down/medium
#     poolside/laguna-s-2.1:free                          6.7s   down/medium
#
# Of the twelve that did not: four answered 429 upstream, two answered 403
# "only available on agentic harnesses", one returned an error object inside a
# 200, two returned an empty body after spending the whole completion budget on
# reasoning, one refused as a safety classifier, and two answered correctly at
# 60s and 167s -- far outside a 60-second cycle.
#
# None of the five models this list previously held produced a usable answer,
# and two of them no longer exist. Treat these four the same way: a measurement
# with a date on it, superseded by the live catalogue.
DEFAULT_MODELS: list[ModelSpec] = [
    ModelSpec("inclusionai/ling-3.0-flash-fin:free", "openrouter", context=262_144),
    ModelSpec("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "openrouter",
              context=256_000),
    ModelSpec("cohere/north-mini-code:free", "openrouter", context=256_000),
    ModelSpec("poolside/laguna-s-2.1:free", "openrouter", context=262_144),
]

DEFAULT_QUOTAS: dict[str, ProviderQuota] = {
    "openrouter": ProviderQuota(
        name="openrouter",
        requests_per_minute=20,
        # 50 without purchased credits, 1,000 after a one-time $10. The
        # conservative default is 50; raise it in config once credits exist.
        requests_per_day=50,
    ),
}


@dataclass(frozen=True, slots=True)
class RouteResult:
    model: ModelSpec
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    attempts: int = 1
    degraded: bool = False
    latency_s: float = 0.0


_ROUTE_MISSING = re.compile(
    r"cannot (?:post|get)|no route|route not found|path not found|unknown (?:route|path)"
    r"|endpoint not found", re.I)


def classify_error(status: int, message: str) -> str:
    """What a failure means. The same status can mean opposite things.

    Returns one of ``auth``, ``daily``, ``minute``, ``model_rate``,
    ``forbidden``, ``payment``, ``policy``, ``endpoint``, ``invalid``, ``model``,
    ``transient``.

    ``auth`` is a 401: the key itself was rejected ("User not found.", "No auth
    credentials found"). It used to fall through to ``transient``, so a revoked
    key booked four failed requests a rotation until the daily cap and then
    looked on the dashboard like an ordinary busy day.

    ``policy`` is a 404 or 400 whose body is about the data-collection preference
    ("no endpoints found that match your data policy"). It was read as "the model
    was removed" by the generic ``no endpoints`` branch, the model was benched for
    twenty minutes, and the preference that caused it was never looked at. It is
    checked BEFORE that branch and is never relaxed automatically.

    ``endpoint`` is a 404 on the route path itself, not on a model, and
    ``invalid`` is a 422: the request was malformed for this route, which no other
    model will fix.

    The ``model_rate`` case is the one measured live. OpenRouter answers 429 for
    two unrelated conditions: the account's own free-tier allowance, whose body
    names ``free-models-per-min`` or ``free-models-per-day``, and an upstream
    provider's shared pool, whose body says the model "is temporarily
    rate-limited upstream" and carries ``limit_source:
    upstream_provider_shared_pool``. Four of sixteen free models answered the
    second kind on 2026-09-08. Reading it as the first stopped every other free
    model for a minute because Google's pool was busy.
    """
    text = (message or "").lower()
    if status == 401:
        return "auth"
    if status == 402 or "payment required" in text:
        return "payment"
    if status == 403:
        # Measured: "only available on agentic harnesses". A property of the
        # model and the key, not of the budget, so the account keeps its quota
        # and this model leaves the rotation for a long time.
        return "forbidden"
    if status == 429:
        if "upstream" in text or "shared_pool" in text:
            return "model_rate"
        if "per-day" in text or "per day" in text or "daily" in text:
            return "daily"
        return "minute"
    if status == 422:
        return "invalid"
    if status in (404, 400):
        if mentions_data_policy(message):
            return "policy"
        if status == 404 and "model" not in text and _ROUTE_MISSING.search(text):
            return "endpoint"
        if "model" in text or "not found" in text or "no endpoints" in text:
            return "model"
    return "transient"


def _minutes_left_in_market_day(now: dt.datetime) -> int:
    """Whole minutes from ``now`` to the next Eastern midnight, for a pause that
    lasts the market date (it must not lift at 20:00 Eastern, UTC midnight)."""
    local = now.astimezone(ET)
    midnight = (local + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                      microsecond=0)
    return max(1, int((midnight - local).total_seconds() // 60) + 1)


@dataclass
class FreeFirstRouter:
    """Chooses a model by measured quality, records the spend, and degrades."""

    ledger: QuotaLedger
    models: list[ModelSpec] = field(default_factory=lambda: list(DEFAULT_MODELS))
    spend_ceiling_usd: float = 5.0
    allow_paid: bool = False
    """Off. The operator's instruction is free models only.

    The paid path is kept rather than deleted because it is the only thing that
    makes the spend ceiling meaningful, and because a switch that has to be
    turned on deliberately is a better control than code that has to be written
    again under pressure. Nothing in the default roster is paid, so with this
    flag off the router cannot spend money even if a paid model were added.
    """

    demoted: dict[str, dt.datetime] = field(default_factory=dict)
    observed: dict[str, ModelHealth] = field(default_factory=dict)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)
    """Guards ``demoted`` and ``observed``. The panel's status is read from the
    dashboard's thread while the trading loop rotates, and ``status`` iterated a
    dict the loop was changing."""
    key_rejected_at: dt.datetime | None = None
    """When the provider last answered 401. In memory: the key is read once at
    startup, so a restart with a new key is exactly when this should clear.
    The one-hour pause it came with is the ledger's ``reset_at`` and *does*
    survive a restart, so a new key waits out the rest of that hour; a
    rejected key costs one request an hour, not four a rotation."""

    def health(self, model_id: str) -> ModelHealth:
        with self._lock:
            return self.observed.setdefault(model_id, ModelHealth())

    def _usable(self, model: ModelSpec, now: dt.datetime) -> bool:
        """Whether ``model`` may be called at ``now``.

        Asked before *every* attempt, not once per rotation. The rotation used
        to work from one ``candidates(now)`` snapshot, so after OpenRouter
        answered that the account was out for the day it sent three more
        requests to the same account and booked each of them: 53 of a 50-a-day
        cap in the audit probe.
        """
        with self._lock:
            until = self.demoted.get(model.model_id)
        if until is not None and now < until:
            return False
        ok, _ = self.ledger.available(model.provider, now)
        if not ok:
            return False
        if not model.free:
            if not self.allow_paid:
                return False
            spent = self.ledger.spend_today(now)
            # Unknown spend is not zero: a ledger that cannot be read cannot say
            # the ceiling has not been reached.
            if spent is None or spent >= self.spend_ceiling_usd:
                return False
        return True

    # ---------------------------------------------------------------- choice
    def candidates(self, now: dt.datetime) -> list[ModelSpec]:
        """Usable models, best measured first.

        Structured-output support deliberately plays **no part** in this
        ordering, and that is a measurement rather than an oversight. Of the 16
        free models listed on 2026-09-08, only 2 advertised ``response_format``
        and neither answered; three that did not advertise it returned clean
        JSON because the prompt asks for it. Ranking on the flag put the two
        that fail at the head of the rotation ahead of four with measured
        sub-seven-second answers, and the stage degraded every time. The client
        still sends ``response_format`` to a model that supports it -- that is
        free -- but the flag is not evidence about whether a model responds.
        """
        out = [model for model in self.models if self._usable(model, now)]

        order = {m.model_id: i for i, m in enumerate(self.models)}

        def key(model: ModelSpec) -> tuple:
            """Free, then proven, then untried, then failing.

            "Proven" means it has answered and has failed at most once since.
            Within that bucket a model with a failure since its last answer
            sorts after every model without one -- it leaves the front on its
            first failure, as ``catalog.py`` promises -- and then by measured
            latency. Two failures in a row and it drops behind the untried
            models: an answer from an hour ago is not evidence about now, and a
            model that always times out was holding first place, and up to 10s
            of a 15s stage, until restart. One blip does *not* hand the
            rotation to models that have never answered.

            Within the untried bucket it is the roster's own order, which the
            catalogue has already arranged so that the models last measured
            working come first.
            """
            with self._lock:
                health = self.observed.get(model.model_id)
            index = float(order[model.model_id])
            if (health is not None and health.successes
                    and health.consecutive_failures < 2):
                return (not model.free, 0, health.consecutive_failures,
                        health.latency_s or 0.0, index)
            if health is None or not health.tried:
                return (not model.free, 1, 0, index, 0.0)
            return (not model.free, 2, 0, index, 0.0)

        out.sort(key=key)
        return out

    def demote(self, model_id: str, now: dt.datetime, minutes: int = 20) -> None:
        """Take one model out of rotation without touching its provider's quota.

        Used when a model disappears, refuses the key, is rate-limited upstream,
        or answers with nothing. Free models have exactly one provider endpoint
        each, so there is nothing to fail over to within the model, only across
        models.
        """
        with self._lock:
            self.demoted[model_id] = now + dt.timedelta(minutes=minutes)

    # ------------------------------------------------------------------ call
    def complete(
        self,
        prompt: str,
        *,
        now: dt.datetime,
        call: Callable[[ModelSpec, str], tuple[int, str, int, int]],
        max_attempts: int = 4,
        deadline_s: float | None = None,
    ) -> RouteResult:
        """Try models in order until one answers, inside a wall-clock budget.

        ``call`` returns ``(status, content, prompt_tokens, completion_tokens)``
        and must not raise for an HTTP error; a transport failure is reported as
        status 0 so it is treated as transient. Two statuses are this module's
        own: :data:`NOT_SENT` (nothing left the process, so nothing is booked
        and the rotation stops) and :data:`NO_VERDICT` (a 200 with no JSON in
        it, booked and counted as a failure). If ``call`` raises anyway it is
        booked as a transient failure, because whether the request went out is
        unknown and unknown is not zero.

        When every attempt ended in :data:`NO_VERDICT`, the first such answer
        comes back ``degraded`` rather than raising, so the caller's parser
        still sees prose and still returns REVIEW -- exactly what it did before
        prose began moving the rotation on.

        ``deadline_s`` bounds the whole rotation, not one request. Measured
        2026-09-08, one free model took 167 seconds to answer inside a loop with
        a 60-second budget and a 30-second cycle deadline, so a per-request
        timeout alone is not a bound on the stage.

        Raises :class:`RouterError` when nothing is available, which the caller
        is expected to handle by falling back to deterministic logic rather than
        by waiting.
        """
        started = time.monotonic()
        last = "no candidates"
        # A deadline that only decides whether to *start* an attempt is not a
        # bound: measured live, a stage with a 15s budget ran 22.8s because the
        # last attempt began at 14.9s and had its own 10s timeout. So the
        # remaining budget is handed to the call as its timeout when the
        # callable can take one. Test doubles take two arguments and are left
        # alone rather than made to grow a parameter they do not use.
        timed = "timeout_s" in inspect.signature(call).parameters
        attempts = 0
        prose: RouteResult | None = None
        for model in self.candidates(now):
            if attempts >= max_attempts:
                break
            if not self._usable(model, now):
                # Exhausted, demoted or over the ceiling by an earlier answer
                # in this same rotation. Another provider may still serve.
                continue
            remaining = (None if deadline_s is None
                         else deadline_s - (time.monotonic() - started))
            if remaining is not None and remaining <= 0:
                last = f"deadline {deadline_s:.0f}s reached after {attempts} attempts"
                break
            at = time.monotonic()
            try:
                if timed and remaining is not None:
                    status, content, pt, ct = call(model, prompt, timeout_s=remaining)
                else:
                    status, content, pt, ct = call(model, prompt)
            except Exception as exc:
                # The client promises never to raise and broke that promise on
                # bodies it did not expect; the exception left before the
                # booking and the health record, so the same model led every
                # later rotation. Whether a request went out is unknown, so it
                # is booked -- the conservative side of a quota.
                log.warning("model call raised %s for %s; booked as transient",
                            type(exc).__name__, model.model_id)
                status, content, pt, ct = 0, f"call raised {type(exc).__name__}", 0, 0
            took = time.monotonic() - at

            if status == NOT_SENT:
                # Nothing left the process: not booked, nobody blamed. The next
                # model would meet the same full pool or the same refusal.
                last = f"{model.model_id}: not sent ({content})"
                break
            attempts += 1
            if not isinstance(content, str):
                content = ""
            cost = 0.0 if model.free else model.cost(pt, ct)

            # Booked whether or not it succeeded: a rejected request still
            # consumes budget on some providers.
            self.ledger.record(model.provider, now, tokens=pt + ct, spend_usd=cost)

            if status == 200 and content.strip():
                self.health(model.model_id).record(True, took)
                return RouteResult(model=model, content=content, prompt_tokens=pt,
                                   completion_tokens=ct, cost_usd=cost,
                                   attempts=attempts, latency_s=took)

            self.health(model.model_id).record(False, took)
            if status == NO_VERDICT:
                # Answered, but not with a verdict: a refusal or prose. Kept so
                # that a rotation in which nobody gives JSON still ends in
                # REVIEW, as it did before, instead of an unavailable stage.
                last = f"{model.model_id}: no verdict"
                self.demote(model.model_id, now)
                if prose is None:
                    prose = RouteResult(model=model, content=content,
                                        prompt_tokens=pt, completion_tokens=ct,
                                        cost_usd=cost, attempts=attempts,
                                        degraded=True, latency_s=took)
                continue
            if status == 200:
                # A 200 with nothing in it. Measured: two free models spent the
                # whole completion budget on hidden reasoning and returned
                # ``content: null`` with ``finish_reason: "length"``. Treating
                # that as served would end the rotation on a model that answered
                # nothing.
                last = f"{model.model_id}: empty"
                self.demote(model.model_id, now)
                continue

            kind = classify_error(status, content)
            last = f"{model.model_id}: {kind}"
            reset = observed_reset(content, now)
            if kind == "auth":
                # The key, not the model and not the budget. Paused for an
                # hour rather than until midnight, so a restored key is picked
                # up with at most one wasted request an hour.
                log.error("OpenRouter rejected the API key (401): %s", content[:200])
                self.key_rejected_at = now
                self.ledger.mark_exhausted(model.provider, now,
                                           until=now + dt.timedelta(hours=1))
            elif kind == "daily":
                self.ledger.mark_exhausted(model.provider, now, until=reset)
            elif kind == "minute":
                self.ledger.mark_exhausted(
                    model.provider, now,
                    until=reset or (now.replace(second=0, microsecond=0)
                                    + dt.timedelta(minutes=1)),
                )
            elif kind == "model_rate":
                # One endpoint's shared pool, not the account's allowance.
                self.demote(model.model_id, now, minutes=5)
            elif kind == "forbidden":
                # Not a budget problem and not transient: this key may not call
                # this model at all. Out for the rest of the session's afternoon.
                self.demote(model.model_id, now, minutes=360)
            elif kind == "payment":
                # Balance went negative; every call on this provider will fail,
                # including free ones. Stop and surface it.
                self.ledger.mark_exhausted(model.provider, now)
                self.allow_paid = False
            elif kind in ("policy", "endpoint"):
                # The data-collection preference leaves no endpoint, or the route
                # itself is gone: for the market date, not twenty minutes. The
                # preference is never relaxed to make a call succeed.
                self.demote(model.model_id, now, minutes=_minutes_left_in_market_day(now))
            elif kind in ("model", "invalid"):
                self.demote(model.model_id, now)
        if prose is not None:
            return prose
        raise RouterError(f"no model served the request ({last})")

    # ----------------------------------------------------------------- status
    def status(self, now: dt.datetime) -> dict:
        usable = self.candidates(now)
        with self._lock:
            demoted = sorted(self.demoted)
            measured = {
                mid: {"ok": h.successes, "fail": h.failures,
                      "latency_s": round(h.latency_s, 2) if h.latency_s else None}
                for mid, h in sorted(dict(self.observed).items())
            }
        return {
            "usable_models": [m.model_id for m in usable],
            "free_available": any(m.free for m in usable),
            "paid_available": any(not m.free for m in usable),
            "paid_enabled": self.allow_paid,
            # Named for its reader: renderRouter reads `r.spend_usd`, and this
            # key was `spend_today`, so the spend row rendered a dash forever.
            # None when the ledger cannot be read: unknown is not zero.
            "spend_usd": self.ledger.spend_today(now),
            "key_rejected_at": (self.key_rejected_at.isoformat()
                                if self.key_rejected_at else None),
            "spend_ceiling": self.spend_ceiling_usd,
            "demoted": demoted,
            "measured": measured,
        }
