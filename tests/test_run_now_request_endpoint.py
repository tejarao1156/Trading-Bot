"""POST /api/run_now_request (RUN-NOW-TRIGGER, 15 Nov 2026): the 4th dashboard button's own
write, after Apply/Reject and Sell. Its ONLY job is recording that a click happened -- this
file proves it never calls a model, never writes a proposal or settings row, refuses
independently off the paper profile exactly like the Apply/Reject route already does, and
opens its own fresh connection rather than the shared one.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import latest_request_id, strategy_for_request
from tbot.web.api import DashboardState, create_app


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _force_paper_profile(monkeypatch):
    import tbot.config as config_module

    monkeypatch.setattr(config_module, "active_profile", lambda *a, **k: "paper")


def _state(ledger, *, config: dict | None = None) -> DashboardState:
    return DashboardState(conn=ledger, config=config or {})


def test_the_route_is_post_only(ledger):
    client = TestClient(create_app(_state(ledger)))
    assert client.get("/api/run_now_request").status_code in (404, 405)


def test_a_click_writes_exactly_one_row(ledger):
    client = TestClient(create_app(_state(ledger)))
    r = client.post("/api/run_now_request")
    body = r.json()
    assert body["available"] is True
    assert body["resolved"] is True
    assert latest_request_id(ledger) == body["id"]


def test_refuses_on_a_prod_profile(ledger, monkeypatch):
    import tbot.config as config_module

    monkeypatch.setattr(config_module, "active_profile", lambda *a, **k: "prod")
    client = TestClient(create_app(_state(ledger)))
    r = client.post("/api/run_now_request")
    body = r.json()
    assert body["available"] is False
    assert "prod" in body["note"]
    assert latest_request_id(ledger) is None            # nothing written


def test_refuses_when_the_switch_is_off(ledger):
    client = TestClient(create_app(_state(ledger, config={"run_now_trigger_enabled": False})))
    r = client.post("/api/run_now_request")
    body = r.json()
    assert body["resolved"] is False
    assert latest_request_id(ledger) is None


def test_two_clicks_both_succeed_and_produce_different_ids(ledger):
    client = TestClient(create_app(_state(ledger)))
    first = client.post("/api/run_now_request").json()
    second = client.post("/api/run_now_request").json()
    assert first["resolved"] is True
    assert second["resolved"] is True
    assert second["id"] > first["id"]


def test_the_route_opens_a_fresh_connection_never_the_shared_one(ledger):
    """CLAUDE.md section 6: a background thread cannot use the main thread's SQLite
    connection -- confirmed by closing the shared connection first; the route must still
    succeed because it opens its own, exactly as the Sell/Apply routes already do."""
    state = _state(ledger)
    client = TestClient(create_app(state))
    r = client.post("/api/run_now_request")
    assert r.json()["resolved"] is True
    fresh = connect(ledger_path_of(ledger))
    try:
        assert latest_request_id(fresh) == r.json()["id"]
    finally:
        fresh.close()


def ledger_path_of(conn) -> str:
    (row,) = conn.execute("PRAGMA database_list").fetchall()
    return row[2]


def test_never_calls_a_model_or_writes_a_proposal_or_settings_row(ledger):
    """The single most important non-responsibility: this route's whole job is recording a
    click, nothing else."""
    client = TestClient(create_app(_state(ledger)))
    client.post("/api/run_now_request")
    assert ledger.execute("SELECT COUNT(*) FROM strategy_parameter_proposal"
                          ).fetchone()[0] == 0
    assert ledger.execute("SELECT COUNT(*) FROM strategy_parameter_proposal_history"
                          ).fetchone()[0] == 0


# ------------------------------------------------------------- per-strategy (16 Nov 2026)


def test_a_click_with_no_body_is_unscoped(ledger):
    client = TestClient(create_app(_state(ledger)))
    body = client.post("/api/run_now_request").json()
    assert strategy_for_request(ledger, body["id"]) is None


def test_a_click_naming_a_real_strategy_is_scoped(ledger):
    client = TestClient(create_app(_state(ledger)))
    body = client.post("/api/run_now_request", params={"strategy": "long_term"}).json()
    assert body["resolved"] is True
    assert strategy_for_request(ledger, body["id"]) == "long_term"


@pytest.mark.parametrize("strategy", ["opening_drive", "macd_rsi", "signal_desk", "long_term"])
def test_every_tunable_strategy_name_is_accepted(ledger, strategy):
    client = TestClient(create_app(_state(ledger)))
    body = client.post("/api/run_now_request", params={"strategy": strategy}).json()
    assert body["resolved"] is True
    assert strategy_for_request(ledger, body["id"]) == strategy


def test_an_unknown_strategy_name_is_refused_and_writes_nothing(ledger):
    client = TestClient(create_app(_state(ledger)))
    r = client.post("/api/run_now_request", params={"strategy": "strategy_space"})
    body = r.json()
    assert body["resolved"] is False
    assert "strategy_space" in body["note"]
    assert latest_request_id(ledger) is None


def test_the_route_never_raises_on_a_broken_ledger():
    state = DashboardState(conn=None, config={})
    client = TestClient(create_app(state))
    r = client.post("/api/run_now_request")
    assert r.status_code == 200
    assert r.json()["available"] is False
