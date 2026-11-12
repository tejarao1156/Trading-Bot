"""GET /api/shadow_auto_promotions (SHADOW-AUTO-PROMOTE, 9 Nov 2026): a read-only view of
every automatic settings switch-over `tbot.shadow_learning.learning.shadow_auto_promotion` has ever made.
Nothing here computes or writes a promotion -- see that module's own docstring.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app

BASE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/shadow_auto_promotions").status_code == 200
    assert client.post("/api/shadow_auto_promotions").status_code in (404, 405)


def test_no_ledger_is_available_false():
    body = TestClient(create_app(DashboardState())).get("/api/shadow_auto_promotions").json()
    assert body["available"] is False


def test_promotions_is_empty_until_something_actually_applies(ledger):
    """Empty is the correct, honest state until a candidate first clears the floor with a
    genuinely positive verdict -- never a bug to chase."""
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/shadow_auto_promotions").json()
    assert body["available"] is True
    assert body["promotions"] == []


def test_a_recorded_auto_promotion_is_served_back(ledger):
    applied = sap.Applied(strategy="macd_rsi", key="macd_rsi_adx_flat", old_value=18.0,
                          new_value=16.5, independent_n=5, reasons=(), applied_at=BASE)
    sap._record_auto_promotion(ledger, applied, note="shadow-auto-promote: fixture", now=BASE)
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/shadow_auto_promotions").json()
    (row,) = body["promotions"]
    assert row["strategy"] == "macd_rsi"
    assert row["key"] == "macd_rsi_adx_flat"
    assert row["old_value"] == 18.0
    assert row["new_value"] == 16.5
    assert row["independent_n"] == 5
