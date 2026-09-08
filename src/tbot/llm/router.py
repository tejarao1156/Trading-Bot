"""Model router: free models first, rotate on limits, paid only as last resort.

The design follows the operator's instruction exactly: use free models, rotate
when one hits a rate limit, and fall back to a cheap paid model only when every
free option is exhausted.

Three safeguards, each from a specific failure the research identified:

* **A hard spend ceiling.** A free-tier outage must not quietly run up a bill.
  The ceiling is checked before every paid call and the router refuses rather
  than exceeding it.
* **Failure classified by message, not status.** A daily-cap 429 means stop
  calling that provider until reset; a per-minute 429 means wait a moment. The
  same status code, opposite responses.
* **Degrade, never block.** When every provider is out, the router says so and
  the caller falls back to deterministic scoring. The trading loop never waits
  on a model.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field

from tbot.llm.quota import ProviderQuota, QuotaLedger

__all__ = [
    "DEFAULT_MODELS",
    "DEFAULT_QUOTAS",
    "FreeFirstRouter",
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


# Observed on OpenRouter's public model list. Refreshed at runtime, because the
# free roster changed by several models a month through 2026 and hard-coding it
# guarantees calling a model that no longer exists.
DEFAULT_MODELS: list[ModelSpec] = [
    ModelSpec("z-ai/glm-5.2:free", "openrouter", supports_json=True, context=256_000),
    ModelSpec("nvidia/nemotron-3-super-120b-a12b:free", "openrouter",
              supports_json=True, context=262_144),
    ModelSpec("google/gemma-4-31b-it:free", "openrouter",
              supports_json=True, context=262_144),
    ModelSpec("minimax/minimax-m3:free", "openrouter",
              supports_json=True, context=1_048_576),
    ModelSpec("liquid/lfm-2.5-2.6b:free", "openrouter",
              supports_json=True, context=65_536),
    # Last resort. Paid, but cheap: about $0.00013 for a 1,000-token evaluation.
    ModelSpec("deepseek/deepseek-v4-flash", "openrouter", free=False,
              supports_json=True, context=1_048_576,
              cost_per_million_input=0.087, cost_per_million_output=0.174),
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


def classify_error(status: int, message: str) -> str:
    """What a failure means. The same status can mean opposite things.

    Returns one of ``daily``, ``minute``, ``payment``, ``model``, ``transient``.
    """
    text = (message or "").lower()
    if status == 402 or "payment required" in text:
        return "payment"
    if status == 429:
        if "per-day" in text or "per day" in text or "daily" in text:
            return "daily"
        return "minute"
    if status in (404, 400) and ("model" in text or "not found" in text
                                 or "no endpoints" in text):
        return "model"
    return "transient"


@dataclass
class FreeFirstRouter:
    """Chooses a model, records the spend, and degrades rather than blocking."""

    ledger: QuotaLedger
    models: list[ModelSpec] = field(default_factory=lambda: list(DEFAULT_MODELS))
    spend_ceiling_usd: float = 5.0
    allow_paid: bool = True
    demoted: dict[str, dt.datetime] = field(default_factory=dict)

    # ---------------------------------------------------------------- choice
    def candidates(self, now: dt.datetime, *, need_json: bool = False) -> list[ModelSpec]:
        """Usable models, free ones first, in preference order."""
        out: list[ModelSpec] = []
        for model in self.models:
            if need_json and not model.supports_json:
                continue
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
        out.sort(key=lambda m: (not m.free,))     # free first, order preserved
        return out

    def demote(self, model_id: str, now: dt.datetime, minutes: int = 20) -> None:
        """Take one model out of rotation without touching its provider's quota.

        Used when a model disappears or its single endpoint is down. Free models
        have exactly one provider endpoint each, so there is nothing to fail over
        to within the model, only across models.
        """
        self.demoted[model_id] = now + dt.timedelta(minutes=minutes)

    # ------------------------------------------------------------------ call
    def complete(
        self,
        prompt: str,
        *,
        now: dt.datetime,
        call: Callable[[ModelSpec, str], tuple[int, str, int, int]],
        need_json: bool = False,
        max_attempts: int = 4,
    ) -> RouteResult:
        """Try models in order until one answers.

        ``call`` returns ``(status, content, prompt_tokens, completion_tokens)``
        and must not raise for an HTTP error; a transport failure is reported as
        status 0 so it is treated as transient.

        Raises :class:`RouterError` when nothing is available, which the caller
        is expected to handle by falling back to deterministic logic rather than
        by waiting.
        """
        last = "no candidates"
        for index, model in enumerate(self.candidates(now, need_json=need_json)):
            if index >= max_attempts:
                break
            attempts = index + 1
            status, content, pt, ct = call(model, prompt)
            cost = 0.0 if model.free else model.cost(pt, ct)

            # Booked whether or not it succeeded: a rejected request still
            # consumes budget on some providers.
            self.ledger.record(model.provider, now, tokens=pt + ct, spend_usd=cost)

            if status == 200:
                return RouteResult(model=model, content=content, prompt_tokens=pt,
                                   completion_tokens=ct, cost_usd=cost, attempts=attempts)

            kind = classify_error(status, content)
            last = f"{model.model_id}: {kind}"
            if kind == "daily":
                self.ledger.mark_exhausted(model.provider, now)
            elif kind == "minute":
                self.ledger.mark_exhausted(
                    model.provider, now,
                    until=now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1),
                )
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
            "spend_today": self.ledger.spend_today(now),
            "spend_ceiling": self.spend_ceiling_usd,
            "demoted": sorted(self.demoted),
        }
