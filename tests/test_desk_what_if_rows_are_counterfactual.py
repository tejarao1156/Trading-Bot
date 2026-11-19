"""DESK-SHADOW-BAR (item 19, 18 Nov 2026): a desk what-if row is never the desk's own record.

The ten ``<tag>_below_bar`` signals are in ``COUNTERFACTUAL_SIGNALS`` and in no strategy's tag
list, so ``tier_promotion``, the parameter tuner, shadow auto-promotion's grading and the
shadow page's freshness reading never count them as ``signal_desk``'s own trades. A what-if
graded at 0.08 must not be able to promote a desk that trades only at 0.33.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.compute.timeto import market_date
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.web import api as api_module
from tbot.web.api import DashboardState, create_app

REAL_AT = dt.datetime(2026, 11, 18, 9, 50, tzinfo=ET)
WHAT_IF_AT = dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET)


def _row(conn, *, signal, at, occ, allowed):
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right="C", strike=395.0, expiry=dt.date(2026, 11, 27), dte=9, entry_price=1.20,
        bid=1.10, ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5,
        spot=400.0, spot_source="t", signal=signal, confidence=0.5, hold_hours=1.0,
        risk_allowed=allowed, refusing_rule=None, quantity=1,
        resolve_after=at + dt.timedelta(hours=1))


def _resolve_all(conn):
    for row in shadow_db.load_shadow_predictions(conn):
        shadow_db.resolve_prediction(
            conn, row.id, exit_at=row.cycle_at + dt.timedelta(hours=1), exit_price=2.0,
            exit_source="t", pnl_dollars=80.0, pnl_pct=0.66, resolution="WIN")


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def test_the_ten_signal_names_drifted_from_the_desk():
    """The names are literals in storage (the desk imports tier_promotion -> engine, so storage
    cannot import the desk). This pins them to the desk's own roster, parents and mirrors."""
    expected = {f"{tag}_below_bar" for name in LIVE_SIGNALS for tag in (name, f"{name}_inverted")}
    assert set(shadow_db.DESK_BELOW_BAR_SIGNALS) == expected
    assert len(shadow_db.DESK_BELOW_BAR_SIGNALS) == 10
    assert set(shadow_db.DESK_BELOW_BAR_SIGNALS) <= set(shadow_db.COUNTERFACTUAL_SIGNALS)
    for tag in (t for name in LIVE_SIGNALS for t in (name, f"{name}_inverted")):
        assert shadow_db.desk_below_bar_signal(tag) == f"{tag}_below_bar"
    assert shadow_db.desk_below_bar_signal("opening_drive") is None
    assert shadow_db.desk_below_bar_signal("macd_cross_below_bar") is None


def test_a_desk_what_if_row_counted_as_the_desks_own_record(tmp_path):
    """A resolved, risk-allowed WIN under a what-if name is NOT a graded signal_desk trade
    (it is made risk-allowed and resolved on purpose: the exclusion must be by name, not only
    because the recorder writes `risk_allowed` False)."""
    conn = _ledger(tmp_path)
    _row(conn, signal="macd_cross_below_bar", at=WHAT_IF_AT, occ="TSLA261127C00395000",
         allowed=True)
    _resolve_all(conn)
    snap = tier_promotion.compute_eligibility(
        conn, "signal_desk", now=WHAT_IF_AT + dt.timedelta(hours=3))
    assert snap.trades == 0 and snap.wins == 0
    for strategy in tier_promotion.STRATEGIES:
        assert tier_promotion.compute_eligibility(
            conn, strategy, now=WHAT_IF_AT + dt.timedelta(hours=3)).trades == 0
    for name in shadow_db.DESK_BELOW_BAR_SIGNALS:
        assert name not in tier_promotion._TAG_TO_STRATEGY
        for tags in tier_promotion.STRATEGY_TAGS.values():
            assert name not in tags


def test_the_desks_own_tag_is_still_counted():
    """The control: the desk's real tag IS in its list, so the test above is not vacuous."""
    assert "macd_cross" in tier_promotion.STRATEGY_TAGS["signal_desk"]


def test_a_desk_what_if_row_made_the_shadow_page_look_fresh(tmp_path):
    """The what-if rows are the newest in the table. The freshness reading, the refused count
    and the per-signal list must still be the real loop's own."""
    conn = _ledger(tmp_path)
    _row(conn, signal="opening_drive", at=REAL_AT, occ="TSLA261127C00390000", allowed=True)
    for i in range(10):
        _row(conn, signal=shadow_db.DESK_BELOW_BAR_SIGNALS[i],
             at=WHAT_IF_AT + dt.timedelta(minutes=i), occ=f"TSLA261127C0040{i}000",
             allowed=False)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    ok, facts = api_module._ro_read(state, api_module._read_shadow_facts)
    assert ok
    assert facts["newest"] == REAL_AT
    assert facts["refused"] == 0
    body = TestClient(create_app(state)).get("/api/shadow").json()
    assert [s["signal"] for s in body["by_signal"]] == ["opening_drive"]
    assert dt.datetime.fromisoformat(body["last_recorded_at"]) == REAL_AT
