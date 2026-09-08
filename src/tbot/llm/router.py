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
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from tbot.llm.quota import ProviderQuota, QuotaLedger

__all__ = [
    "DEFAULT_MODELS",
    "DEFAULT_QUOTAS",
    "FreeFirstRouter",
    "ModelHealth",
    "ModelSpec",
    "RouteResult",
    "RouterError",
    "classify_error",
]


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

    def record(self, ok: bool, took_s: float) -> None:
        if ok:
            self.successes += 1
            # Exponential, weighted toward the recent call: an endpoint that has
            # just started answering in 2s should not be held to a 60s average
            # it earned while overloaded.
            self.latency_s = (took_s if self.latency_s is None
                              else 0.6 * took_s + 0.4 * self.latency_s)
        else:
            self.failures += 1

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


def classify_error(status: int, message: str) -> str:
    """What a failure means. The same status can mean opposite things.

    Returns one of ``daily``, ``minute``, ``model_rate``, ``forbidden``,
    ``payment``, ``model``, ``transient``.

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
    if status in (404, 400) and ("model" in text or "not found" in text
                                 or "no endpoints" in text):
        return "model"
    return "transient"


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

    def health(self, model_id: str) -> ModelHealth:
        return self.observed.setdefault(model_id, ModelHealth())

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
        out: list[ModelSpec] = []
        for model in self.models:
            until = self.demoted.get(model.model_id)
            if until is not None and now < until:
                continue
            ok, _ = self.ledger.available(model.provider, now)
            if not ok:
                continue
            if not model.free:
                if not self.allow_paid:
                    continue
                if self.ledger.spend_today(now) >= self.spend_ceiling_usd:
                    continue
            out.append(model)

        order = {m.model_id: i for i, m in enumerate(self.models)}

        def key(model: ModelSpec) -> tuple:
            """Free, then proven, then untried, then failing.

            Within the proven bucket the ordering is measured latency and
            nothing else. Within the untried bucket it is the roster's own
            order, which the catalogue has already arranged so that the models
            last measured working come first.
            """
            health = self.observed.get(model.model_id)
            index = float(order[model.model_id])
            if health is not None and health.successes:
                return (not model.free, 0, health.latency_s or 0.0, index)
            if health is None or not health.tried:
                return (not model.free, 1, index, 0.0)
            return (not model.free, 2, index, 0.0)

        out.sort(key=key)
        return out

    def demote(self, model_id: str, now: dt.datetime, minutes: int = 20) -> None:
        """Take one model out of rotation without touching its provider's quota.

        Used when a model disappears, refuses the key, is rate-limited upstream,
        or answers with nothing. Free models have exactly one provider endpoint
        each, so there is nothing to fail over to within the model, only across
        models.
        """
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
        status 0 so it is treated as transient.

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
        for index, model in enumerate(self.candidates(now)):
            if index >= max_attempts:
                break
            remaining = (None if deadline_s is None
                         else deadline_s - (time.monotonic() - started))
            if remaining is not None and remaining <= 0:
                last = f"deadline {deadline_s:.0f}s reached after {index} attempts"
                break
            attempts = index + 1
            at = time.monotonic()
            if timed and remaining is not None:
                status, content, pt, ct = call(model, prompt, timeout_s=remaining)
            else:
                status, content, pt, ct = call(model, prompt)
            took = time.monotonic() - at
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
            if kind == "daily":
                self.ledger.mark_exhausted(model.provider, now)
            elif kind == "minute":
                self.ledger.mark_exhausted(
                    model.provider, now,
                    until=now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1),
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
            elif kind == "model":
                self.demote(model.model_id, now)
        raise RouterError(f"no model served the request ({last})")

    # ----------------------------------------------------------------- status
    def status(self, now: dt.datetime) -> dict:
        usable = self.candidates(now)
        return {
            "usable_models": [m.model_id for m in usable],
            "free_available": any(m.free for m in usable),
            "paid_available": any(not m.free for m in usable),
            "paid_enabled": self.allow_paid,
            "spend_today": self.ledger.spend_today(now),
            "spend_ceiling": self.spend_ceiling_usd,
            "demoted": sorted(self.demoted),
            "measured": {
                mid: {"ok": h.successes, "fail": h.failures,
                      "latency_s": round(h.latency_s, 2) if h.latency_s else None}
                for mid, h in sorted(self.observed.items())
            },
        }
