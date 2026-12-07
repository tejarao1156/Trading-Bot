"""G1 of the removal of 5 Dec 2026: the API of the strategies that are gone.

The operator removed every strategy except `long_term`. G1 removes the page and API side:
14 routes, the readiness gate (B0), three view modules, and trims seven routes. Each test is
named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import importlib

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.ops.health import SourceRegistry
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app
from tbot.web.api_namespace import API_NAMESPACE, namespaced_path

REMOVED_ROUTES = (
    "/api/opening_drive", "/api/macd_rsi", "/api/watch_macd_rsi", "/api/lab",
    "/api/drive_earn_back", "/api/shadow_auto_promotions", "/api/shadow_pnl", "/api/shadow",
    "/api/signals", "/api/rule_loop", "/api/exit_arms", "/api/parameter_proposals",
    "/api/premarket", "/api/cost_alternatives",
)
REMOVED_MODULES = (
    "tbot.learning.promotion", "tbot.storage.promotion", "tbot.web.rule_loop_view",
    "tbot.web.macd_rsi_watch_view", "tbot.web.prior_close",
)


@pytest.fixture()
def client(snapshot, tmp_path):
    reg = SourceRegistry()
    reg.register("yahoo_chain", critical=True, expected_gap_s=900)
    reg.get("yahoo_chain").record_success(dt.datetime.now(dt.UTC), content_ts=dt.datetime.now(dt.UTC))
    app = create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=reg, snapshot=snapshot))
    return TestClient(app), app


def test_a_removed_strategy_route_was_still_served(client):
    _, app = client
    served = {r.path for r in app.routes if isinstance(r, APIRoute)}
    for path in REMOVED_ROUTES:
        assert path not in served, path
        assert path not in API_NAMESPACE, path
        for bucket in ("shadow_learning", "paper_trading", "data"):
            assert f"/api/{bucket}{path[len('/api'):]}" not in served, (bucket, path)


def test_a_removed_strategy_route_answered_at_its_namespaced_path(client):
    c, _ = client
    for path in REMOVED_ROUTES:
        for bucket in ("shadow_learning", "paper_trading", "data"):
            r = c.get(f"/api/{bucket}{path[len('/api'):]}")
            assert r.status_code == 404, (bucket, path, r.status_code)
        assert c.get(path).status_code == 404, path


@pytest.mark.parametrize("name", REMOVED_MODULES)
def test_a_removed_module_was_still_on_the_tree(name):
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(name)


def test_the_readiness_gate_view_was_still_in_the_api():
    import tbot.web.api as api

    assert not hasattr(api, "_readiness_view")
    assert not hasattr(api, "_readiness_base_note")


def test_the_status_route_did_not_serve_the_cycle_seconds(client):
    c, _ = client
    body = c.get("/api/status").json()
    assert body.get("cycle_seconds") == 60.0 or body.get("cycle_seconds") > 0, body.keys()


def test_the_learning_route_still_served_the_readiness_verdict(client):
    c, _ = client
    body = c.get("/api/learning").json()
    assert "readiness" not in body, sorted(body)


def test_the_strategy_boxes_route_still_served_shadow_boxes(snapshot, tmp_path):
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    app = create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=SourceRegistry(), snapshot=snapshot, conn=conn))
    body = TestClient(app).get("/api/strategy_boxes").json()
    assert body["available"] is True, body
    assert "shadow" not in body and "lab_books" not in body, sorted(body)
    assert set(body["paper"]) == {"long_term"}
    box = body["paper"]["long_term"]
    assert "features" not in box and "features_note" not in box, sorted(box)
    assert box["tier"] == "paper" and box["potential_note"]


def test_all_trades_stopped_answering(snapshot, tmp_path):
    """With a ledger attached the route still answers `available: true`, and it keeps no Lab or shadow-totals note."""
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    app = create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=SourceRegistry(), snapshot=snapshot, conn=conn))
    body = TestClient(app).get("/api/all_trades?days=5").json()
    assert body.get("available") is True, body
    assert "lab_note" not in body and "shadow_totals_note" not in body


def test_all_trades_dropped_the_paper_note_with_the_lab_notes(snapshot, tmp_path):
    """The two Lab notes went; the paper note (what a paper row is, and that it is after fees) stays. Review mutant M18 (``paper_note`` dropped) survived the first tests."""
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    app = create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=SourceRegistry(), snapshot=snapshot, conn=conn))
    body = TestClient(app).get("/api/all_trades?days=5").json()
    note = body.get("paper_note")
    assert isinstance(note, str) and "after fees" in note and "never excluded as degraded" in note, body.get("paper_note")


def test_the_feature_list_still_named_a_removed_feature(client):
    c, _ = client
    body = c.get("/api/features").json()
    rows = body["features"] if isinstance(body, dict) else body
    names = [f["name"] for f in rows]
    for gone in ("strategy lab", "opening drive", "readiness gate"):
        assert gone not in names, names


def test_the_shell_checks_still_asked_for_the_opening_drive():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "scripts"
    for script in ("why_no_order.sh", "ten_seconds.sh"):
        assert "/api/opening_drive" not in (root / script).read_text(), script


def test_the_namespace_helper_still_knows_a_removed_route():
    for path in REMOVED_ROUTES:
        with pytest.raises(KeyError):
            namespaced_path(path)


def test_the_status_route_served_a_typed_cycle_length_and_not_the_configured_one(snapshot, tmp_path):
    """7 Dec 2026 (G1 fix round, F6): mutant M15 served a typed ``60.0`` and passed, because every test ran with the default cadence. The page times its
    staleness bounds by this number: with ``cycle_seconds`` 90 the route must say 90."""
    for configured in (90, 45.5, 120):
        app = create_app(DashboardState(
            config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True, "cycle_seconds": configured},
            portfolio=Portfolio(starting_cash=5000.0), registry=SourceRegistry(), snapshot=snapshot))
        body = TestClient(app).get("/api/status").json()
        assert body["cycle_seconds"] == float(configured), (configured, body.get("cycle_seconds"))
