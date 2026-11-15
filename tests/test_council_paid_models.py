"""The council's paid panel (``tbot.llm.council_paid_models``): a fixed,
hand-maintained three, real pricing in the right unit, and a structural guard
against a ``:batch`` id -- the exact mistake tonight's real validation found
(``z-ai/glm-5.3-flash:batch`` answers HTTP 404 on chat/completions).
"""
from __future__ import annotations

import pytest

from tbot.llm.council_paid_models import (
    PAID_COUNCIL_MODELS,
    BatchVariantRejected,
    rate_micro_per_mtok,
    reject_batch,
    resolve_paid_panel,
)
from tbot.llm.router import ModelSpec


def test_the_panel_is_exactly_the_three_named_models():
    assert [m.model_id for m in PAID_COUNCIL_MODELS] == [
        "deepseek/deepseek-v4.1-flash-1017",
        "z-ai/glm-5.3-flash",
        "minimax/minimax-m3.1-flash",
    ]


def test_every_panel_model_is_marked_non_free_with_a_real_positive_price():
    for model in PAID_COUNCIL_MODELS:
        assert model.free is False
        assert model.cost_per_million_input > 0
        assert model.cost_per_million_output > 0


def test_the_real_prices_convert_to_the_confirmed_micro_dollar_rates():
    """Confirmed independently against the live OpenRouter /api/v1/models
    listing on 9 Nov 2026: these are the exact per-token prices listed for
    each id, converted into tbot.llm.pinned's own micro-dollars-per-million-
    tokens unit by the SAME formula tbot.llm.client already uses for a pinned
    model (round(cost_per_million_input * 1_000_000))."""
    by_id = {m.model_id: m for m in PAID_COUNCIL_MODELS}
    assert rate_micro_per_mtok(by_id["deepseek/deepseek-v4.1-flash-1017"]) == (6_000, 500_000)
    assert rate_micro_per_mtok(by_id["z-ai/glm-5.3-flash"]) == (33_500, 83_000)
    assert rate_micro_per_mtok(by_id["minimax/minimax-m3.1-flash"]) == (150_000, 600_000)


# ------------------------------------------------------------- the :batch guard


def test_reject_batch_raises_on_a_batch_suffixed_id():
    with pytest.raises(BatchVariantRejected):
        reject_batch("z-ai/glm-5.3-flash:batch")


def test_reject_batch_is_silent_on_the_real_non_batch_id():
    reject_batch("z-ai/glm-5.3-flash")           # must not raise


def test_a_batch_variant_can_never_be_constructed_into_the_hand_list():
    """The exact defect tonight's real validation found: :batch requires an
    async batch-submission API this system does not support and answers 404
    on chat/completions. Building a paid ModelSpec from such an id must raise
    before it is ever added to any list this module exposes."""
    from tbot.llm.council_paid_models import _paid
    with pytest.raises(BatchVariantRejected):
        _paid("z-ai/glm-5.3-flash:batch", 0.00005, 0.00018)


def test_no_batch_variant_is_ever_selectable_through_resolve_paid_panel():
    """Even if PAID_COUNCIL_MODELS were edited to include a :batch id, the
    panel this mechanism actually hands to the council must never carry one --
    a second, independent layer, not reliance on one review of the list
    above."""
    tampered = (
        *PAID_COUNCIL_MODELS,
        ModelSpec("z-ai/glm-5.3-flash:batch", "openrouter", free=False,
                  cost_per_million_input=0.00005, cost_per_million_output=0.00018),
    )
    import tbot.llm.council_paid_models as mod
    original = mod.PAID_COUNCIL_MODELS
    try:
        mod.PAID_COUNCIL_MODELS = tampered
        panel = resolve_paid_panel()
    finally:
        mod.PAID_COUNCIL_MODELS = original
    assert all(":batch" not in m.model_id for m in panel)
    assert len(panel) == len(PAID_COUNCIL_MODELS)       # the batch entry was dropped, nothing else


def test_resolve_paid_panel_today_is_the_full_three():
    assert [m.model_id for m in resolve_paid_panel()] == [m.model_id for m in PAID_COUNCIL_MODELS]
