"""The models the bot may pay for, the URLs it may send to, and what may be sent.

One table, immutable, read by the gate and by nothing that can change it.

* **A model is pinned by its exact id and its price.** Lookup is by the exact
  string: no ``strip``, no ``lower``, no prefix, no alias. ``jev-latest`` and
  ``typesafe/jev-1.13`` (undated) move behind the name, and a sibling one word
  away from MiMo Pro costs ten times as much, so an id that is not in this table
  is refused even when the provider's listing has it.
* **A price is an integer.** Rates are micro-dollars per million tokens, so a
  call costing 282 micro-dollars is summed as 282 and never as a float that
  drifts a cent over ten thousand calls.
* **The catalogue never touches this table.** The free-model refresh replaces
  the old layer's roster and has no way to write here, and no ``:free`` id can be
  in here: a free model is trained on, and the pinned models are paid.
* **Hosts and paths come only from here.** ``ENDPOINTS`` is the whole list.

Facts below marked ``price_verified=False`` were not independently checked. The
MiMo prices are the operator's; the public OpenRouter list showed the same
$0.435 and $0.87 on 4 Oct 2026. Jev's $0.042 in and $0.00 out were read from the
undated page and a live reply's ``usage.cost``; the dated id was not priced on
its own page.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "ALLOWED_HEADERS",
    "CHAT_BODY_KEYS",
    "DECISION_BODY_KEYS",
    "DECISION_PATHS",
    "ENDPOINTS",
    "HOST",
    "LEGACY_EXTRA_BODY_KEYS",
    "LISTING_URL",
    "LIVE_MODEL_IDS",
    "PINNED",
    "ListedPrice",
    "ListingStatus",
    "ListingVerdict",
    "PinnedModel",
    "Route",
    "body_problem",
    "compare_listing",
    "endpoint_for",
    "lookup",
]

HOST = "openrouter.ai"

DRIFT_PERCENT = 5
"""A listed price more than this far from the pin pauses the model."""


class Route(StrEnum):
    CHAT = "chat"
    DECISION = "decision"


ENDPOINTS: Mapping[Route, str] = MappingProxyType({
    Route.CHAT: f"https://{HOST}/api/v1/chat/completions",
    Route.DECISION: f"https://{HOST}/api/v1/systemone",
})
"""Where each route sends. Nothing else is ever dialled with a prompt."""

DECISION_PATHS: Mapping[str, str] = MappingProxyType({
    "v1_systemone": ENDPOINTS[Route.DECISION],
    # NOT VERIFIED: never called. Selectable only by the host-only key
    # `llm_decision_path`, off by default, and never a fallback.
    "alpha_decisions": f"https://{HOST}/api/alpha/decisions",
})

LISTING_URL = f"https://{HOST}/api/v1/models"
"""The public model list. A keyless GET; it carries no prompt."""

ALLOWED_HEADERS = frozenset({"authorization", "content-type", "accept"})
"""The only request headers. No X-Title, no HTTP-Referer, no User-Agent of ours:
a request carries no identity, and a header not on this list is a bug."""

CHAT_BODY_KEYS = frozenset({
    "model", "messages", "max_tokens", "stream", "temperature",
    "response_format", "reasoning", "provider",
})
LEGACY_EXTRA_BODY_KEYS = frozenset({"max_price"})
"""Only the old free-model layer may price-cap a request, and only because its
field is the one that layer already sent. The pinned paid models send none: the
field's semantics are not verified, so the reservation and the settle check are
the cap."""
DECISION_BODY_KEYS = frozenset({"model", "state", "questions"})

_MESSAGE_KEYS = frozenset({"role", "content"})
_DATA_POLICY = {"data_collection": "deny"}


def endpoint_for(route: Route, decision_path: str = "v1_systemone") -> str:
    """The URL for ``route``. A decision path that is not listed raises."""
    if route is Route.DECISION:
        return DECISION_PATHS[decision_path]
    return ENDPOINTS[route]


def body_problem(route: Route, body: object, *, legacy: bool = False) -> str | None:
    """Why ``body`` may not be sent, or ``None``.

    An allow-list, not a deny-list: ``tools``, ``plugins``, a web-search flag, an
    ``:online`` model suffix, a ``user`` field and anything added next year are
    refused because they are not named here. ``provider`` must say exactly
    ``{"data_collection": "deny"}`` and nothing looser.
    """
    if not isinstance(body, Mapping):
        return "body is not a mapping"
    allowed = (DECISION_BODY_KEYS if route is Route.DECISION
               else CHAT_BODY_KEYS | (LEGACY_EXTRA_BODY_KEYS if legacy else frozenset()))
    extra = sorted(str(k) for k in body if k not in allowed)
    if extra:
        return f"keys not on the allow-list: {extra}"
    model = body.get("model")
    if not isinstance(model, str) or not model:
        return "no model id"
    if ":online" in model.lower():
        return "an :online model suffix (web search) is not allowed"
    if route is Route.CHAT:
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            return "no messages"
        for message in messages:
            if not isinstance(message, Mapping) or set(message) - _MESSAGE_KEYS:
                return "a message carries keys beyond role and content"
        if not legacy and dict(body.get("provider") or {}) != _DATA_POLICY:
            return 'provider must be exactly {"data_collection": "deny"}'
        if legacy and "provider" in body and dict(body["provider"] or {}) != _DATA_POLICY:
            return 'provider must be exactly {"data_collection": "deny"}'
    try:
        json.dumps(body, allow_nan=False)
    except (TypeError, ValueError):
        return "body is not plain JSON"
    return None


@dataclass(frozen=True, slots=True)
class PinnedModel:
    """One model the bot may pay for, at one price, on one route."""

    model_id: str
    route: Route
    rate_in_micro_per_mtok: int
    rate_out_micro_per_mtok: int
    context: int
    max_out: int
    live: bool
    served_ids: frozenset[str]
    reasoning: str
    listing_required: bool
    price_verified: bool
    request_model: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.model_id, str) or not self.model_id:
            raise ValueError("a pinned model needs an id")
        if self.model_id.endswith(":free"):
            raise ValueError(f"{self.model_id}: a free model is trained on; "
                             "pinned models are paid")
        for name in ("rate_in_micro_per_mtok", "rate_out_micro_per_mtok",
                     "context", "max_out"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{self.model_id}.{name} must be a non-negative "
                                 f"integer, got {value!r}")
        if self.rate_in_micro_per_mtok <= 0:
            raise ValueError(f"{self.model_id}: a paid model with a zero input rate "
                             "would be booked as free")
        if not self.served_ids or not all(isinstance(s, str) and s for s in self.served_ids):
            raise ValueError(f"{self.model_id}: served_ids must name at least one id")
        if not isinstance(self.route, Route):
            raise ValueError(f"{self.model_id}: route must be a Route")

    @property
    def request_model_id(self) -> str:
        return self.request_model or self.model_id

    def cost_micro(self, prompt_tokens: int, completion_tokens: int) -> int:
        """Whole micro-dollars, rounded UP: a call is never booked cheaper than it was."""
        numerator = (prompt_tokens * self.rate_in_micro_per_mtok
                     + completion_tokens * self.rate_out_micro_per_mtok)
        return -(-numerator // 1_000_000)


_MIMO_PRO = PinnedModel(
    model_id="xiaomi/mimo-v2.6-pro", route=Route.CHAT,
    rate_in_micro_per_mtok=435_000, rate_out_micro_per_mtok=870_000,
    context=1_050_000, max_out=131_072, live=True,
    served_ids=frozenset({"xiaomi/mimo-v2.6-pro"}),
    reasoning="off", listing_required=True, price_verified=False,
)
_MIMO_FLASH = PinnedModel(
    # The value study's model. A different model is a different experiment, so
    # it is in the table to be REFUSED by name with a reason, never to be called.
    model_id="xiaomi/mimo-v2.6-flash", route=Route.CHAT,
    rate_in_micro_per_mtok=140_000, rate_out_micro_per_mtok=280_000,
    context=1_050_000, max_out=131_072, live=False,
    served_ids=frozenset({"xiaomi/mimo-v2.6-flash"}),
    reasoning="off", listing_required=True, price_verified=False,
)
_JEV = PinnedModel(
    # Output is free, so the dollar lever for this model is the INPUT: keep the
    # state compact and the question instructions short. The request sends the
    # undated id typesafe/jev-1.13; the reply's model field is verified to be
    # the dated id typesafe/jev-1.13-20260917 (J1).
    model_id="typesafe/jev-1.13-20260917", route=Route.DECISION,
    rate_in_micro_per_mtok=42_000, rate_out_micro_per_mtok=0,
    context=32_000, max_out=256, live=True,
    served_ids=frozenset({"typesafe/jev-1.13-20260917"}),
    reasoning="none", listing_required=False, price_verified=False,
    request_model="typesafe/jev-1.13",
)

PINNED: Mapping[str, PinnedModel] = MappingProxyType({
    m.model_id: m for m in (_MIMO_PRO, _MIMO_FLASH, _JEV)
})
"""Read-only. There is no function in the package that adds to it."""

LIVE_MODEL_IDS: frozenset[str] = frozenset(m.model_id for m in PINNED.values() if m.live)


def lookup(model_id: object) -> PinnedModel | None:
    """The pin for ``model_id``, by the exact string. Anything else is ``None``."""
    if not isinstance(model_id, str):
        return None
    return PINNED.get(model_id)


class ListingStatus(StrEnum):
    OK = "OK"
    DRIFT = "DRIFT"
    MISSING = "MISSING"
    UNVERIFIABLE = "UNVERIFIABLE"


@dataclass(frozen=True, slots=True)
class ListedPrice:
    """A provider-listed price, in the same integer unit as the pin."""

    rate_in_micro_per_mtok: int
    rate_out_micro_per_mtok: int


@dataclass(frozen=True, slots=True)
class ListingVerdict:
    status: ListingStatus
    detail: str = ""


def _drifted(pinned_rate: int, listed_rate: int) -> bool:
    if pinned_rate == 0:
        return listed_rate != 0
    return abs(listed_rate - pinned_rate) * 100 > pinned_rate * DRIFT_PERCENT


def compare_listing(pinned: PinnedModel,
                    listed: Mapping[str, ListedPrice | None] | None) -> ListingVerdict:
    """How the provider's current listing compares with the pin.

    ``listed`` is ``None`` when the listing could not be read: that is
    UNVERIFIABLE, not MISSING, because an unreachable list says nothing about
    whether the model is on it. An id that is listed with an unreadable price is
    UNVERIFIABLE too. MISSING means a successful listing did not carry the id. Whether MISSING pauses the model is the caller's reading of
    ``pinned.listing_required``.
    """
    if listed is None:
        return ListingVerdict(ListingStatus.UNVERIFIABLE, "the listing was not read")
    if pinned.model_id not in listed:
        return ListingVerdict(ListingStatus.MISSING,
                              f"{pinned.model_id} is not in the provider's listing")
    price = listed[pinned.model_id]
    if price is None:
        return ListingVerdict(ListingStatus.UNVERIFIABLE,
                              f"{pinned.model_id} is listed with a price that cannot be read")
    if (_drifted(pinned.rate_in_micro_per_mtok, price.rate_in_micro_per_mtok)
            or _drifted(pinned.rate_out_micro_per_mtok, price.rate_out_micro_per_mtok)):
        return ListingVerdict(
            ListingStatus.DRIFT,
            f"listed {price.rate_in_micro_per_mtok}/{price.rate_out_micro_per_mtok} "
            f"against pinned {pinned.rate_in_micro_per_mtok}/"
            f"{pinned.rate_out_micro_per_mtok} micro-dollars per million tokens")
    return ListingVerdict(ListingStatus.OK)
