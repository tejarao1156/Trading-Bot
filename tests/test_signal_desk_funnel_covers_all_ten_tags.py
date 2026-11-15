"""CONSOLE-RELIABILITY (13 Nov 2026): ``FUNNEL_SIGNAL_TAGS``/``FUNNEL_SIGNAL_TABLES`` and
their two readers (``ReviewInputsDoor.funnel``/``.shadow_fires``) only ever knew 3
strategies, each with exactly ONE signal tag. signal_desk fires 10 independently-tracked
tag variants (5 signals, plain and inverted) -- a naive single-tag lookup would silently
undercount by missing the 5 inverted ones, and before this fix, adding "signal_desk" to
``daily_review``'s own strategy loop would have raised an unguarded ``KeyError`` (both
dicts had no entry for it at all).

The 10-tag set is DELIBERATELY duplicated here, never imported, because
``tests/test_model_layer_import_boundary.py::test_the_model_layer_imports_only_what_it_may``
forbids anything under ``src/tbot/llm/`` from importing ``tbot.shadow_learning.compute.
signal_desk`` (or any other non-model-layer ``tbot.*`` module) -- confirmed by reading that
test's own enforcement logic directly, not assumed. The parity test below is the same
established pattern ``FUNNEL_SIGNAL_TAGS``'s own docstring already uses for its 3-strategy
mirror of ``tier_promotion.STRATEGY_TAGS``, applied to this new 10-tag mirror of
``tbot.learning.promotion.DESK_TAGS``.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.learning.promotion import DESK_TAGS
from tbot.llm.daily_review_inputs import (
    SIGNAL_DESK_FUNNEL_TAGS,
    UNREADABLE_FIRES,
    ReviewInputsDoor,
    signal_desk_fires_on,
)
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 11, 9)


def _ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _insert_shadow_prediction(path, *, cycle_at: str, market_date: str, signal: str,
                              risk_allowed: int, refusing_rule: str | None, n: int = 1):
    conn = sqlite3.connect(path)
    try:
        for i in range(n):
            conn.execute(
                "INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol, "
                "right, strike, expiry, signal, risk_allowed, refusing_rule, quantity, "
                "resolve_after, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cycle_at, market_date, i, f"TSLA261120C0040{i}000", "C", 400.0 + i,
                 "2026-11-20", signal, risk_allowed, refusing_rule, 1, cycle_at, cycle_at))
        conn.commit()
    finally:
        conn.close()


def test_signal_desk_funnel_tags_mirrors_the_real_desk_tags_exactly():
    assert frozenset(SIGNAL_DESK_FUNNEL_TAGS) == DESK_TAGS


def test_funnel_counts_both_a_plain_and_an_inverted_signal_desk_tag(tmp_path):
    path = _ledger(tmp_path)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="momentum",
                              risk_allowed=1, refusing_rule=None, n=1)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:32:00+00:00",
                              market_date="2026-11-09", signal="momentum_inverted",
                              risk_allowed=0, refusing_rule="cost_gate", n=2)
    note = ReviewInputsDoor(path).funnel(DAY, "signal_desk")
    assert note.candidates_seen == 3, "both the plain AND the inverted tag must be counted"
    assert note.risk_passed == 1
    assert note.top_refusing_rule == "cost_gate"


def test_funnel_ignores_a_different_strategys_rows_entirely(tmp_path):
    path = _ledger(tmp_path)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="opening_drive",
                              risk_allowed=1, refusing_rule=None, n=5)
    note = ReviewInputsDoor(path).funnel(DAY, "signal_desk")
    assert note.candidates_seen == 0, "opening_drive's rows must not leak into signal_desk's"


def test_shadow_fires_reads_all_ten_signal_desk_tags_too(tmp_path):
    path = _ledger(tmp_path)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="negative_gamma",
                              risk_allowed=1, refusing_rule=None, n=1)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:32:00+00:00",
                              market_date="2026-11-09", signal="negative_gamma_inverted",
                              risk_allowed=0, refusing_rule="R6", n=1)
    fires = ReviewInputsDoor(path).shadow_fires(DAY, "signal_desk")
    assert len(fires) == 2


# ----------------------------------------------------------------- signal_desk_fires_on
def test_signal_desk_fires_on_counts_only_risk_allowed_rows_today(tmp_path):
    """"Trades today" means fires that cleared risk (matching the other 3 strategies'
    own ENTRIES-TAKEN convention), not every candidate evaluated -- a candidate the cost
    gate refused was never a real trade."""
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="momentum",
                              risk_allowed=1, refusing_rule=None, n=2)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:32:00+00:00",
                              market_date="2026-11-09", signal="momentum_inverted",
                              risk_allowed=0, refusing_rule="cost_gate", n=5)
    assert signal_desk_fires_on(tmp_path, DAY) == 2


def test_signal_desk_fires_on_ignores_a_different_days_rows(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    _insert_shadow_prediction(path, cycle_at="2026-11-08T14:31:00+00:00",
                              market_date="2026-11-08", signal="momentum",
                              risk_allowed=1, refusing_rule=None, n=3)
    assert signal_desk_fires_on(tmp_path, DAY) == 0


def test_signal_desk_fires_on_is_unreadable_not_zero_with_no_ledger(tmp_path):
    assert signal_desk_fires_on(tmp_path, DAY) == UNREADABLE_FIRES
