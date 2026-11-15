"""``Shadow._trade_resolve_panel``: the trade-advisory panel's own model
selection, reusing exactly the council's own machinery
(``tbot.llm.catalog.ModelCatalog``/``tbot.llm.router.FreeFirstRouter``) and
mirroring ``tests/test_param_council_model_fallback.py``'s own test pattern
for ``Shadow._council_resolve_panel`` -- never a stub of either, and never a
second, independently-invented selection mechanism.
"""
from __future__ import annotations

from _llm_gate_support import et

from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_QUOTAS, FreeFirstRouter, ModelSpec
from tbot.llm.shadow import TRADE_PANEL_SIZE, Shadow

ALPHA = ModelSpec("free/alpha:free", "openrouter")
BETA = ModelSpec("free/beta:free", "openrouter")
GAMMA = ModelSpec("free/gamma:free", "openrouter")
DELTA = ModelSpec("free/delta:free", "openrouter")
EPSILON = ModelSpec("free/epsilon:free", "openrouter")


def _router(tmp_path, models):
    ledger = QuotaLedger(tmp_path / "quota.sqlite3", quotas=dict(DEFAULT_QUOTAS))
    return FreeFirstRouter(ledger=ledger, models=list(models))


def test_trade_panel_size_is_four_not_five_or_six():
    """The operator's own revision, 9 Nov 2026: "3 or 4 models, not 5 or 6.\""""
    assert TRADE_PANEL_SIZE == 4


def test_resolve_panel_is_the_top_four_usable_models_unchanged_from_the_councils_own_slice(
        tmp_path):
    """Mirrors test_param_council_model_fallback.py's own
    test_resolve_panel_with_no_configured_ids_is_todays_unchanged_default:
    called as an unbound method (it does not touch ``self``), proving the
    selection line is router.candidates(now)[:N] and nothing more exotic."""
    router = _router(tmp_path, [ALPHA, BETA, GAMMA, DELTA, EPSILON])
    now = et(8, 0)
    panel = Shadow._trade_resolve_panel(None, router, now)
    assert panel == router.candidates(now)[:TRADE_PANEL_SIZE]
    assert len(panel) == 4


def test_resolve_panel_with_three_usable_models_returns_all_three(tmp_path):
    """"3 or 4 models" -- fewer than the TRADE_PANEL_SIZE ceiling is a normal,
    expected outcome when fewer are healthy tonight, never an error."""
    router = _router(tmp_path, [ALPHA, BETA, GAMMA])
    now = et(8, 0)
    panel = Shadow._trade_resolve_panel(None, router, now)
    assert len(panel) == 3
    assert {m.model_id for m in panel} == {"free/alpha:free", "free/beta:free",
                                           "free/gamma:free"}


def test_resolve_panel_is_empty_when_the_catalogue_has_no_usable_model(tmp_path):
    router = _router(tmp_path, [])
    now = et(8, 0)
    assert Shadow._trade_resolve_panel(None, router, now) == []


def test_resolve_panel_never_exceeds_trade_panel_size_even_with_a_larger_catalogue(tmp_path):
    """A sixth model in the catalogue must never grow the panel past 4 --
    the operator's own ceiling, "not 5 or 6.\""""
    sixth = ModelSpec("free/zeta:free", "openrouter")
    router = _router(tmp_path, [ALPHA, BETA, GAMMA, DELTA, EPSILON, sixth])
    now = et(8, 0)
    panel = Shadow._trade_resolve_panel(None, router, now)
    assert len(panel) == 4


def test_resolve_panel_follows_the_routers_own_measured_order_not_catalogue_order(tmp_path):
    """The router's own health-based ranking decides, exactly as it does for
    the council's panel -- never the raw catalogue order, and never a second
    ordering rule invented for this feature."""
    router = _router(tmp_path, [ALPHA, BETA, GAMMA, DELTA])
    now = et(8, 0)
    ranked = router.candidates(now)
    panel = Shadow._trade_resolve_panel(None, router, now)
    assert [m.model_id for m in panel] == [m.model_id for m in ranked][:TRADE_PANEL_SIZE]
