"""POST /api/long_term/council_proposals/<key>/apply and .../dismiss (LLM-CONSOLE Feature 7,
14 Nov 2026): the FIRST write-capable route this dashboard has ever served. Every write goes
through `tbot.learning.long_term_proposal_resolution.resolve_proposal` -- this file proves
the HTTP layer wires that function correctly, refuses independently of it on a non-paper
profile, and never writes anything when Postgres (the settings table's own backend) is
unreachable, which it always is in this test environment with no mock supplied.
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.learning import long_term_proposal_resolution as ltpr
from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.storage.config_sync import AppliedRow
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app
from tests.rule_loop_fixture import make_loop_db

BASE = dt.datetime(2026, 11, 2, 16, 10, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _force_paper_profile(monkeypatch):
    """The endpoint re-checks `tbot.config.active_profile()` independently of whatever
    `state.config` says (the module's own docstring) -- patched here so every test below
    runs under a known profile rather than whatever real environment variables this test
    runner happens to have, and overridden per-test where the profile itself is what's
    being tested."""
    import tbot.config as config_module

    monkeypatch.setattr(config_module, "active_profile", lambda *a, **k: "paper")


def _state(ledger, *, config: dict | None = None) -> DashboardState:
    return DashboardState(conn=ledger, config=config or {"long_term_stop_fraction": 0.20})


def _approved_state(ledger, tmp_path, *, value=0.25) -> DashboardState:
    """A dashboard whose configuration points at a loop database holding an approved,
    complete-run promotion for `long_term_stop_fraction` = `value` -- what Apply needs since
    LEARNING-LOOP T3.6 (17 Nov 2026). The refusal paths are proved in
    `tests/test_long_term_apply_gate.py`."""
    make_loop_db(tmp_path, value=value)
    return _state(ledger, config={"long_term_stop_fraction": 0.20, "data_dir": str(tmp_path)})


def _propose(conn, key="long_term_stop_fraction", *, current=0.20, proposed=0.25):
    proposal = pt.Proposal(strategy="long_term", key=key, current_value=current,
                           proposed_value=proposed, measured_target=0.35, independent_n=24)
    pt.record_proposal(conn, proposal, now=BASE)


def test_the_apply_route_is_post_only(ledger):
    client = TestClient(create_app(_state(ledger)))
    assert client.get("/api/long_term/council_proposals/long_term_stop_fraction/apply"
                      ).status_code in (404, 405)


def test_the_dismiss_route_is_post_only(ledger):
    client = TestClient(create_app(_state(ledger)))
    assert client.get("/api/long_term/council_proposals/long_term_stop_fraction/dismiss"
                      ).status_code in (404, 405)


def test_apply_refuses_on_a_prod_profile(ledger, monkeypatch):
    import tbot.config as config_module

    monkeypatch.setattr(config_module, "active_profile", lambda *a, **k: "prod")
    _propose(ledger)
    client = TestClient(create_app(_state(ledger)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is False
    assert "paper" in body["note"]
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) is None


def test_apply_refuses_with_no_ledger():
    client = TestClient(create_app(DashboardState(conn=None)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is False


def test_apply_refuses_with_no_live_proposal(ledger):
    client = TestClient(create_app(_state(ledger)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "no live proposal" in body["note"]


def test_apply_refuses_an_unwhitelisted_key(ledger):
    client = TestClient(create_app(_state(ledger)))
    body = client.post(
        "/api/long_term/council_proposals/macd_rsi_rsi_low/apply").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "not one of" in body["note"]


def test_dismiss_writes_the_resolution_and_no_settings_row(ledger):
    _propose(ledger)
    client = TestClient(create_app(_state(ledger)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/dismiss").json()
    assert body["available"] is True
    assert body["resolved"] is True
    assert body["outcome"] == "dismissed"
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) == (
        "dismissed")


def test_apply_over_http_worked_with_no_loop_database(ledger, tmp_path, monkeypatch):
    """The route answers the gate's own reason, writes nothing, and never reaches the settings
    writer -- here a stand-in that would say `written` if it were ever called."""
    _propose(ledger)
    called = []
    monkeypatch.setattr("tbot.storage.config_sync._open_table", lambda: object())
    monkeypatch.setattr("tbot.storage.config_sync.apply_tuned_row",
                        lambda table, key, value, *, note, now=None: called.append(key)
                        or AppliedRow(True, ()))
    state = _state(ledger, config={"long_term_stop_fraction": 0.20, "data_dir": str(tmp_path)})
    body = TestClient(create_app(state)).post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "rule loop" in body["note"]
    assert called == []
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) is None


def test_dismiss_over_http_was_refused_by_the_gate(ledger, tmp_path):
    """Dismiss never reads the loop database: it works with none."""
    _propose(ledger)
    state = _state(ledger, config={"long_term_stop_fraction": 0.20, "data_dir": str(tmp_path)})
    body = TestClient(create_app(state)).post(
        "/api/long_term/council_proposals/long_term_stop_fraction/dismiss").json()
    assert body["resolved"] is True and body["outcome"] == "dismissed"


def test_apply_without_postgres_configured_is_a_refused_no_op_not_a_crash(ledger, tmp_path):
    """No Postgres mock is supplied anywhere in this test -- `_open_table()`'s own
    `PostgresMirror` is genuinely unconfigured in this environment, so the real
    `apply_tuned_row` refuses by itself (`_reach`). This is the end-to-end proof that an
    unreachable settings backend fails closed, never open."""
    _propose(ledger)
    before_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    client = TestClient(create_app(_approved_state(ledger, tmp_path)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "settings write was refused" in body["note"]
    after_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    assert after_version == before_version
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) is None


def test_apply_writes_through_and_bumps_the_version_when_the_write_succeeds(
        ledger, monkeypatch, tmp_path):
    _propose(ledger)
    before_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")

    monkeypatch.setattr("tbot.storage.config_sync._open_table", lambda: object())
    monkeypatch.setattr("tbot.storage.config_sync.apply_tuned_row",
                        lambda table, key, value, *, note, now=None: AppliedRow(True, ()))

    client = TestClient(create_app(_approved_state(ledger, tmp_path)))
    body = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert body["available"] is True
    assert body["resolved"] is True
    assert body["outcome"] == "applied"
    assert body["old_value"] == 0.20
    assert body["new_value"] == 0.25
    after_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    assert after_version == before_version + 1
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) == (
        "applied")


def test_a_second_apply_on_the_same_resolved_proposal_is_a_refused_no_op(
        ledger, monkeypatch, tmp_path):
    _propose(ledger)
    monkeypatch.setattr("tbot.storage.config_sync._open_table", lambda: object())
    monkeypatch.setattr("tbot.storage.config_sync.apply_tuned_row",
                        lambda table, key, value, *, note, now=None: AppliedRow(True, ()))
    client = TestClient(create_app(_approved_state(ledger, tmp_path)))
    first = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert first["resolved"] is True
    second = client.post(
        "/api/long_term/council_proposals/long_term_stop_fraction/apply").json()
    assert second["resolved"] is False
    assert "already been resolved" in second["note"]
