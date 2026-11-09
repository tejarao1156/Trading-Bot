"""The council's paid panel: three hand-picked, real OpenRouter models.

Tonight (8-9 Nov 2026), a real (non-mocked) validation of the council's existing
free-catalogue path, against 8 different real free models, found zero usable
answers -- a mix of 404s, 429 rate-limits and 200-OK-but-empty-content. The code
degraded correctly (``AggregateVerdict.INSUFFICIENT_PANEL``, no crash, no
fabricated answer), but the free tier is genuinely unreliable for this task right
now.

The operator supplied three specific low-cost PAID models instead, each tested
directly against the real OpenRouter API with the real resolved key, and each
independently re-checked against the live, keyless ``/api/v1/models`` listing
(9 Nov 2026) before this module was written -- the real listed per-token prices
below match exactly:

* ``deepseek/deepseek-v4.1-flash-1017`` -- works, clean JSON.
* ``z-ai/glm-5.3-flash`` -- works, clean JSON, cheapest of the three.
  **Never** ``z-ai/glm-5.3-flash:batch``: tested tonight, it answers HTTP 404 on
  ``chat/completions`` ("cannot be used with the chat/completions endpoint
  (adapter SailResearchBatchAdapter)") -- a real, separately listed id (it has its
  own, different price on the live listing) whose ``:batch`` suffix requires an
  async batch-submission API this system has no support for. :func:`reject_batch`
  and :func:`resolve_paid_panel` both refuse any ``:batch``-suffixed id
  structurally, not merely by the hand list below never naming one.
* ``minimax/minimax-m3.1-flash`` -- works, clean JSON, no quirks. Its live
  listing carries a time-of-day price override (roughly half price 15:00-01:00
  UTC); the rate mirrored here is the OTHER window's (01:00-15:00 UTC, the
  listing's own top-level ``pricing`` block), the more expensive of the two, so a
  reservation computed from it is never an under-estimate.

``qwen/qwen3.8-omni-flash`` was in an earlier draft of this panel and is
deliberately NOT here: it burns heavy hidden reasoning tokens by default (about
7.6x the realised cost of the other three on the same prompt) and needed its own
reasoning-disable handling. The operator reviewed and chose to ship the three
models above, with no special-casing needed for any of them, and drop qwen
entirely (9 Nov 2026).

A small, explicit, hand-maintained list is the right shape here: these are the
operator's own three named choices, not an auto-discovered roster, and
:mod:`tbot.llm.catalog`'s ``fetch_free_models`` (free-tier only, by contract)
cannot list a paid model at all. ``free=False`` on each :class:`~tbot.llm.
router.ModelSpec` and real, non-zero ``cost_per_million_input``/
``cost_per_million_output`` (confirmed to be **plain dollars per million
tokens**, not micro-dollars, by reading ``tbot.llm.client``'s own conversion --
``rate_in_micro=round(model.cost_per_million_input * 1_000_000)`` -- the
established, tested seam that turns a :class:`ModelSpec`'s price into the
micro-dollars-per-million-tokens unit :class:`tbot.llm.pinned.PinnedModel` and
:mod:`tbot.llm.spend` use) are what let :mod:`tbot.llm.council_paid_spend`
record a real reservation and a real settlement for a call to one of these,
mirroring the exact mechanism already proven for Jev's own pinned paid calls,
never a parallel one.

These three are never added to :data:`tbot.llm.pinned.PINNED`: that table is for
the 1-2 hand-reviewed, dated models that go through ``LiveGate.admit``'s full
trading-hours-and-plan gating, which the council deliberately bypasses (it uses
``admit_council_call``, modelled on ``admit_listing``, precisely because a
council review is not a trading-hours question -- see
``tests/test_param_council_admission.py::test_admit_council_call_does_not_require_a_trading_hours_window``).
Putting these three there would force them through gating they do not fit.
"""

from __future__ import annotations

from tbot.llm.router import ModelSpec

__all__ = [
    "PAID_COUNCIL_MODELS",
    "BatchVariantRejected",
    "rate_micro_per_mtok",
    "reject_batch",
    "resolve_paid_panel",
]


class BatchVariantRejected(ValueError):
    """A ``:batch``-suffixed model id was offered to this module. Refused."""


def reject_batch(model_id: str) -> None:
    """Raise :class:`BatchVariantRejected` if ``model_id`` is a ``:batch``
    variant. Called both when this module's own hand list is built (so a
    ``:batch`` id can never even be constructed into it) and again by
    :func:`resolve_paid_panel` (so a selectable panel can never carry one even
    if the list above were ever edited to include one) -- two independent
    layers, not one hopeful review.
    """
    if not isinstance(model_id, str) or ":batch" not in model_id:
        return
    raise BatchVariantRejected(
        f"{model_id}: a :batch id needs a different, async batch-submission API "
        "this system does not support, never the chat/completions route this "
        "panel sends to -- measured 8 Nov 2026 as a real HTTP 404 "
        "('cannot be used with the chat/completions endpoint "
        "(adapter SailResearchBatchAdapter)') on z-ai/glm-5.3-flash:batch")


def _paid(model_id: str, cost_per_million_input: float, cost_per_million_output: float
          ) -> ModelSpec:
    reject_batch(model_id)
    return ModelSpec(
        model_id=model_id, provider="openrouter", free=False,
        # Confirmed, not assumed: the same real validation run tonight that
        # proved these three answer the council's prompt also sent
        # response_format: {"type": "json_object"} in the request body to all
        # three (and separately confirmed "response_format"/"structured_outputs"
        # in minimax's own live supported_parameters listing) and got a clean
        # 200 with valid JSON back from every one -- real evidence, not a
        # speculative body-shape change.
        supports_json=True,
        cost_per_million_input=cost_per_million_input,
        cost_per_million_output=cost_per_million_output,
    )


PAID_COUNCIL_MODELS: tuple[ModelSpec, ...] = (
    _paid("deepseek/deepseek-v4.1-flash-1017", 0.006, 0.5),
    _paid("z-ai/glm-5.3-flash", 0.0335, 0.083),
    _paid("minimax/minimax-m3.1-flash", 0.15, 0.6),
)
"""The council's paid panel, fixed and hand-maintained. All three are always
asked (no rotation, no health-based reordering): three fixed, cheap, confirmed-
working models do not need the free catalogue's rotation machinery, which exists
to pick survivors out of a much larger, much less reliable roster."""


def rate_micro_per_mtok(model: ModelSpec) -> tuple[int, int]:
    """``(rate_in, rate_out)`` in micro-dollars per million tokens -- the exact
    conversion :mod:`tbot.llm.client` already applies for a pinned model's
    ``ModelSpec`` (``round(model.cost_per_million_input * 1_000_000)``), so this
    module and that one can never compute the unit differently."""
    return (round(model.cost_per_million_input * 1_000_000),
            round(model.cost_per_million_output * 1_000_000))


def resolve_paid_panel() -> tuple[ModelSpec, ...]:
    """The panel to actually ask: :data:`PAID_COUNCIL_MODELS`, filtered once more
    through :func:`reject_batch` so a ``:batch`` id is never selectable by this
    mechanism even if the hand list above were edited to include one -- belt and
    suspenders, not reliance on a single review."""
    out = []
    for model in PAID_COUNCIL_MODELS:
        try:
            reject_batch(model.model_id)
        except BatchVariantRejected:
            continue
        out.append(model)
    return tuple(out)
