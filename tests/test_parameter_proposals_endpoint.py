"""GET /api/parameter_proposals (TRADE-LEARNING-LOOP, 7 Nov 2026): a read-only view of
every stored parameter-tuning proposal plus a live demotion verdict per live shadow
strategy. Nothing here computes or writes a proposal -- see the route's own docstring.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.learning import parameter_tuner as pt
from tbot.learning.tier_promotion import STRATEGY_TAGS
from tbot.market_calendar import ET
from tbot.research.strategy import Verdict
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction
from tbot.web.api import DashboardState, create_app

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/parameter_proposals").status_code == 200
    assert client.post("/api/parameter_proposals").status_code in (404, 405)


def test_no_ledger_is_available_false(ledger):
    body = TestClient(create_app(DashboardState())).get("/api/parameter_proposals").json()
    assert body["available"] is False


def test_proposals_is_empty_until_something_writes_one(ledger):
    """No scheduled caller exists yet for propose_nudge/record_proposal -- an empty list
    is the honest, correct state, not a bug."""
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/parameter_proposals").json()
    assert body["available"] is True
    assert body["proposals"] == []


def test_a_recorded_proposal_is_served_back(ledger):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=BASE)
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/parameter_proposals").json()
    (row,) = body["proposals"]
    assert row["strategy"] == "long_term"
    assert row["proposed_value"] == 0.25


def test_demotions_covers_every_live_strategy_with_a_fresh_verdict(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/parameter_proposals").json()
    assert set(body["demotions"].keys()) == set(STRATEGY_TAGS)
    for strategy in STRATEGY_TAGS:
        d = body["demotions"][strategy]
        assert d["verdict"] == Verdict.REVIEW.value          # no data recorded yet
        assert d["independent_n"] == 0
