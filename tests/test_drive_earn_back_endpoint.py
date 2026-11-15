"""GET /api/drive_earn_back (DRIVE-EARN-BACK, 11 Nov 2026): a read-only view of
`opening_drive`'s real readiness to earn its way back into real trading, computed fresh on
every request from `tier_promotion.compute_eligibility`. Nothing here computes or writes a
promotion, and `override_active` only ever reflects the live config -- never this endpoint.
"""
import pytest
from fastapi.testclient import TestClient

from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/drive_earn_back").status_code == 200
    assert client.post("/api/drive_earn_back").status_code in (404, 405)


def test_no_ledger_is_available_false():
    body = TestClient(create_app(DashboardState())).get("/api/drive_earn_back").json()
    assert body["available"] is False


def test_a_fresh_ledger_reads_not_eligible_with_no_override(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger, config={})))
    body = client.get("/api/drive_earn_back").json()
    assert body["available"] is True
    assert body["strategy"] == "opening_drive"
    assert body["eligible"] is False
    assert body["trades"] == 0
    assert body["override_active"] is False


def test_the_override_state_in_config_is_reflected(ledger):
    client = TestClient(create_app(
        DashboardState(conn=ledger, config={"opening_drive_earn_back_override": True})))
    body = client.get("/api/drive_earn_back").json()
    assert body["override_active"] is True
