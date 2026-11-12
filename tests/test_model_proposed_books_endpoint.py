"""GET /api/model_proposed_books (audit 2026-11-07 section 3.7): a read-only view of
every stored model-proposed Strategy Lab book, active and rejected alike. Nothing here
computes or writes a proposal -- see the route's own docstring.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.shadow_learning.learning.model_proposed_books import BookProposal, record_proposal
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app

NOW = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _proposal(**over) -> BookProposal:
    base = dict(book_id="model_A", name="model-proposed A", dte_min=5, dte_max=10,
               max_cost_per_contract=500.0, max_hold_hours=3.0, target_fraction=0.30,
               signal="momentum", gates="live", hypothesis="a test hypothesis")
    base.update(over)
    return BookProposal(**base)


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/model_proposed_books").status_code == 200
    assert client.post("/api/model_proposed_books").status_code in (404, 405)


def test_no_ledger_is_available_false(ledger):
    body = TestClient(create_app(DashboardState())).get("/api/model_proposed_books").json()
    assert body["available"] is False


def test_proposals_is_empty_until_something_writes_one(ledger):
    """No sidecar credential has ever proposed one -- an empty list is the honest,
    correct state, not a bug."""
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/model_proposed_books").json()
    assert body["available"] is True
    assert body["proposals"] == []


def test_a_rejected_proposals_reason_is_served_back(ledger):
    """The exact gap audit 3.7 names: a rejected row's reason was never read by
    anything -- it must be, now that this endpoint exists."""
    record_proposal(ledger, _proposal(signal="not-a-real-signal"), proposed_at=NOW)
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/model_proposed_books").json()
    (row,) = body["proposals"]
    assert row["status"] == "rejected"
    assert "not-a-real-signal" in row["rejection_reason"]


def test_an_active_proposal_is_served_back_too(ledger):
    record_proposal(ledger, _proposal(), proposed_at=NOW)
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/model_proposed_books").json()
    (row,) = body["proposals"]
    assert row["status"] == "active"
    assert row["book_id"] == "model_A"
