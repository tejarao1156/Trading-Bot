"""The free-model roster, read from the provider rather than remembered.

A hard-coded roster is a measurement with no expiry date, and this one had
expired. Checked against OpenRouter's live catalogue on 2026-09-08, the five
free models the router shipped with scored as follows:

* ``z-ai/glm-5.2:free`` -- gone. Only the paid ``z-ai/glm-5.2`` remains.
* ``minimax/minimax-m3:free`` -- gone. Only the paid ``minimax/minimax-m3``.
* ``google/gemma-4-31b-it:free`` -- listed, 429 upstream on every attempt.
* ``nvidia/nemotron-3-super-120b-a12b:free`` -- listed, 502 "service
  temporarily overloaded" on every attempt.
* ``liquid/lfm-2.5-2.6b:free`` -- listed, 429 upstream on the second attempt and
  empty content on the first.

Zero of five produced a usable answer, and four of the models that did answer
correctly the same minute were not on the list at all. That is the whole
argument for fetching it.

Two rules this module exists to obey:

* **Free means every price is zero.** A model is admitted only when every
  numeric field in its pricing block is zero, not only ``prompt`` and
  ``completion``. A per-request charge on an otherwise free model would
  otherwise spend money the paid tier is switched off to prevent.
* **A failed refresh is unknown, not empty.** ``None`` is returned, the previous
  roster stands, and the age of that roster is reported. Returning an empty list
  would be the claim "there are no free models today", which is a different and
  false statement, and it would silently take the whole layer offline.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field

import httpx

from tbot.llm.router import ModelSpec

__all__ = [
    "MODELS_URL",
    "ModelCatalog",
    "fetch_free_models",
    "parse_free_models",
]

log = logging.getLogger(__name__)

MODELS_URL = "https://openrouter.ai/api/v1/models"


def _is_free(pricing: object) -> bool:
    """Every priced field must be zero, not only prompt and completion."""
    if not isinstance(pricing, dict) or not pricing:
        return False
    for value in pricing.values():
        try:
            if float(value) != 0.0:
                return False
        except (TypeError, ValueError):
            # An unparseable price is unknown, and unknown is not zero.
            return False
    return True


def parse_free_models(payload: object) -> list[ModelSpec]:
    """Every text-out model on the provider's list that costs nothing.

    Pure, so the filter can be tested against a recorded payload without a
    network call. Three exclusions, each with a reason measured on the live
    catalogue:

    * **Anything that emits more than text.** ``google/lyria-3-pro-preview`` is
      priced at zero and emits audio; asking it for a JSON verdict wastes a call.
    * **Ids without the ``:free`` suffix.** The only three zero-priced ids
      without it today are two audio models and ``openrouter/free``, a routing
      alias whose destination is not knowable before the call. A price cap is
      sent on every free request, but a model whose identity is decided
      server-side cannot be demoted by id when it misbehaves.
    * **Anything with a non-zero price anywhere.** See :func:`_is_free`.
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return []
    out: list[ModelSpec] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id.endswith(":free"):
            continue
        if not _is_free(entry.get("pricing")):
            continue
        arch = entry.get("architecture") or {}
        outputs = arch.get("output_modalities") if isinstance(arch, dict) else None
        # A non-list output field is an output kind we cannot confirm is text,
        # so the entry is skipped. ``list(7)`` used to raise here instead.
        if outputs is not None and (not isinstance(outputs, list)
                                    or outputs != ["text"]):
            continue
        # Only string parameter names count. A dict or a scalar used to raise
        # TypeError out of ``set()``, through refresh and ``build()``, and kill
        # every boot; unreadable support is unknown, so JSON is not claimed.
        raw_params = entry.get("supported_parameters")
        params = ({p for p in raw_params if isinstance(p, str)}
                  if isinstance(raw_params, list) else set())
        context = entry.get("context_length")
        out.append(ModelSpec(
            model_id=model_id,
            provider="openrouter",
            free=True,
            supports_json=bool(params & {"response_format", "structured_outputs"}),
            context=int(context) if isinstance(context, int) else 128_000,
        ))
    return out


def fetch_free_models(
    *, api_key: str = "", timeout_s: float = 10.0,
    client: httpx.Client | None = None,
) -> list[ModelSpec] | None:
    """The provider's current free roster, or ``None`` when it could not be read.

    Never raises and never returns an empty list for a failure: the caller must
    be able to tell "no free models today" from "the catalogue was unreachable",
    because the two demand opposite responses.
    """
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    owned = client is None
    http = client or httpx.Client(timeout=timeout_s)
    try:
        resp = http.get(MODELS_URL, headers=headers, timeout=timeout_s)
        if resp.status_code != 200:
            log.warning("model catalogue returned %d; the previous roster stands",
                        resp.status_code)
            return None
        models = parse_free_models(resp.json())
    # TypeError and AttributeError are the backstop for a payload shape the
    # parser does not foresee: this runs at boot, where a raise is a launchd
    # crash loop, and an unreadable catalogue is "unknown", not a crash.
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        log.warning("model catalogue unreachable (%s); the previous roster stands",
                    type(exc).__name__)
        return None
    finally:
        if owned:
            http.close()
    if not models:
        log.warning("model catalogue parsed to zero free models; "
                    "the previous roster stands")
        return None
    return models


CATALOG_RETRY_BACKOFF_S = 300.0
"""How long to wait before retrying a FAILED catalogue refresh.

Distinct from :data:`ModelCatalog.refresh_interval_s`, which paces a
SUCCESSFUL refresh. Before this, ``due()`` looked only at ``fetched_at``,
which a failure never sets -- so an unreachable catalogue at boot, or a
still-down one on any later refresh, was retried on every single
60-second cycle (``_refresh_agent_catalog`` runs inside the proposer, on
every ``Engine.tick``) with no backoff and no per-host breaker, each
attempt paying ``fetch_free_models``'s own ``timeout_s`` inside the cycle
budget. Same shape as :data:`tbot.data.bars.SA_BREAKER_COOLDOWN_S` /
``app.py``'s ``DAILY_CLOSES_RETRY_BACKOFF_S`` -- this project's established
answer to "a network call that repeats every cycle while it fails"
(llm-agents#3, review-REST3-1 B1)."""


@dataclass
class ModelCatalog:
    """Holds the roster and refreshes it on its own cadence.

    The refresh interval is six hours rather than every cycle. The free list
    changed by several models a month through 2026, so a six-hour roster is
    never meaningfully stale, and a per-cycle refresh would put an extra network
    call inside a 60-second loop for information that cannot have changed.

    ``fetched_at`` is ``None`` until a refresh has actually succeeded, which is
    how the dashboard tells a live roster from the seed one. ``last_failure_at``
    is ``None`` until a refresh has actually failed, and backs off retries
    the same way (see :data:`CATALOG_RETRY_BACKOFF_S`).
    """

    api_key: str = ""
    seed: list[ModelSpec] = field(default_factory=list)
    refresh_interval_s: float = 6 * 3600.0
    retry_backoff_s: float = CATALOG_RETRY_BACKOFF_S
    timeout_s: float = 10.0
    models: list[ModelSpec] = field(default_factory=list)
    fetched_at: dt.datetime | None = None
    last_failure_at: dt.datetime | None = None
    last_error: str = ""

    def __post_init__(self) -> None:
        if not self.models:
            self.models = list(self.seed)

    def due(self, now: dt.datetime) -> bool:
        stale = (self.fetched_at is None
                 or (now - self.fetched_at).total_seconds()
                 >= self.refresh_interval_s)
        if not stale:
            return False
        # A pending failure backs a stale/never-fetched roster off too --
        # otherwise "never fetched" and "just failed" are indistinguishable
        # to `due()`, and the latter retries every cycle forever.
        if (self.last_failure_at is not None
                and (now - self.last_failure_at).total_seconds()
                < self.retry_backoff_s):
            return False
        return True

    def refresh(self, now: dt.datetime, *, force: bool = False) -> bool:
        """Fetch the roster if it is due. Returns whether it changed.

        A failure leaves the previous roster in place and is recorded rather
        than raised: the layer degrades to a stale list, which is worse than a
        fresh one and far better than none. It also stamps ``last_failure_at``
        so the NEXT call backs off instead of retrying immediately.
        """
        if not force and not self.due(now):
            return False
        if not self.api_key:
            self.last_error = "no api key"
            return False
        fetched = fetch_free_models(api_key=self.api_key, timeout_s=self.timeout_s)
        if fetched is None:
            self.last_error = "catalogue unreachable"
            self.last_failure_at = now
            return False
        self.last_failure_at = None
        ordered = self._seed_first(fetched)
        changed = [m.model_id for m in ordered] != [m.model_id for m in self.models]
        self.models = ordered
        self.fetched_at = now
        self.last_error = ""
        return changed

    def _seed_first(self, fetched: list[ModelSpec]) -> list[ModelSpec]:
        """Keep the seed's order at the front of the live list.

        The two lists answer different questions and neither replaces the other.
        The provider's list is authoritative about which models **exist**; it
        says nothing about which ones answer, and its order is not a ranking.
        The seed is a dated measurement of which ones **worked**.

        Taking the provider's order literally was measured, not imagined: on the
        first live run the four models tried were the first four the API
        happened to list, all four failed -- two empty bodies and two upstream
        429s -- and the four that had answered in under seven seconds an hour
        earlier were never reached. A model that stops working leaves the front
        on its first failure, because the router's own health ordering takes
        over from there.
        """
        rank = {m.model_id: i for i, m in enumerate(self.seed)}
        return sorted(fetched, key=lambda m: rank.get(m.model_id, len(rank)))

    def age_s(self, now: dt.datetime) -> float | None:
        """Seconds since the last successful refresh, or ``None`` if never."""
        if self.fetched_at is None:
            return None
        return (now - self.fetched_at).total_seconds()

    def status(self, now: dt.datetime) -> dict:
        age = self.age_s(now)
        return {
            "models": [m.model_id for m in self.models],
            "count": len(self.models),
            # Explicitly None, not 0. A roster that has never been refreshed is
            # the seed, and reporting its age as zero would read as fresh.
            "age_s": age,
            "live": self.fetched_at is not None,
            "error": self.last_error,
        }
