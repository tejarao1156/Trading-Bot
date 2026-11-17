"""``GET /api/rule_loop``: the route, its namespaced twin, and the live tier on ``/api/status``.

LEARNING-LOOP T3.5, R3a-F2 (the five edits a route needs) and R3a-F4 (the live tier on the
page). Tests are named after the mistake each one prevents.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.risk.portfolio import Portfolio
from tbot.web import api as api_mod
from tbot.web import rule_loop_view as view
from tbot.web.api import DashboardState, create_app
from tbot.web.api_namespace import API_NAMESPACE, SHADOW_LEARNING, namespaced_path
from tests import rule_loop_support as S


@pytest.fixture(autouse=True)
def _fresh_cache():
    view._CACHE.clear()
    yield
    view._CACHE.clear()


def _client(tmp_path, **state_fields):
    state = DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), **state_fields)
    return TestClient(create_app(state), raise_server_exceptions=False), state


# ------------------------------------------------------------ the five edits (R3a-F2)
def test_the_new_route_had_no_namespace_entry():
    assert API_NAMESPACE["/api/rule_loop"] == SHADOW_LEARNING
    assert namespaced_path("/api/rule_loop") == "/api/shadow_learning/rule_loop"


def test_the_new_route_had_no_reader_in_the_page():
    """The page fetches the namespaced path, exactly once, as a plain GET."""
    from tests.test_dashboard_render import fetched_paths

    reads = [u for u in fetched_paths() if u.startswith("/api/shadow_learning/rule_loop")]
    assert reads == ["/api/shadow_learning/rule_loop"], reads


def test_the_route_test_pins_the_new_route_in_the_shadow_bucket():
    from tests.test_every_api_route_answers_at_its_old_path_and_its_namespaced_path import SHADOW

    assert "/api/rule_loop" in SHADOW


def test_the_old_path_and_the_namespaced_path_answer_the_same(tmp_path):
    client, _ = _client(tmp_path)
    old = client.get("/api/rule_loop")
    new = client.get("/api/shadow_learning/rule_loop")
    assert old.status_code == new.status_code == 200
    assert old.json() == new.json()


# ----------------------------------------------------------------- never a 500
def test_a_missing_report_gave_a_500(tmp_path):
    client, _ = _client(tmp_path)
    r = client.get("/api/rule_loop")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is False and "no loop report" in body["note"]
    assert body["auto_pause"]["state"] == "none"
    assert body["labels"] == ["virtual replay, not paper"]


@pytest.mark.parametrize("content", ["{broken", "[]", '{"schema": "nope"}',
                                     '{"schema": "rule_loop_report/1"}'])
def test_a_broken_report_gave_a_500(tmp_path, content):
    S.write_report(tmp_path, content)
    r = _client(tmp_path)[0].get("/api/rule_loop")
    assert r.status_code == 200
    assert r.json()["available"] is False and r.json()["report"] is None


def test_a_handler_that_raises_inside_still_answers_200(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("anything")

    monkeypatch.setattr(view, "payload", boom)
    r = _client(tmp_path)[0].get("/api/rule_loop")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and "RuntimeError" in body["note"]
    assert body["due_session"] is None and body["due_by"] is None


def test_a_good_report_is_served_with_nulls_kept(tmp_path):
    day = dt.datetime.now(dt.UTC).astimezone(view.ET).date().isoformat()
    S.write_report(tmp_path, S.report(day, rules=[S.rule(net_today=None, net_total=None)]))
    body = _client(tmp_path)[0].get("/api/rule_loop").json()
    assert body["available"] is True
    row = body["report"]["rules"][0]
    assert row["net_today"] is None and row["net_total"] is None
    assert "due_session" in body and "due_by" in body
    assert isinstance(body["stale"], bool) or body["stale"] is None


def test_a_recorded_pause_reaches_the_route(tmp_path):
    S.write_pause(tmp_path, S.pause_record())
    body = _client(tmp_path)[0].get("/api/rule_loop").json()
    assert body["auto_pause"]["state"] == "recorded"
    assert body["auto_pause"]["record"]["strategy"] == "long_term"


def test_the_route_reads_files_and_nothing_else():
    """No shared connection, no lock: the handler's own source."""
    src = inspect.getsource(api_mod.create_app)
    start = src.index('@app.get("/api/rule_loop")')
    handler = src[start:start + 1800]
    handler = handler[:handler.index("@app.get", 20)] if "@app.get" in handler[20:] else handler
    for word in ("state.conn", "write_lock", "_ro_read", "sqlite3"):
        assert word not in handler, word


def test_the_route_is_get_only_and_writes_nothing(tmp_path):
    client, _ = _client(tmp_path)
    for method in ("post", "put", "delete", "patch"):
        assert getattr(client, method)("/api/rule_loop").status_code == 405
    S.write_report(tmp_path, S.report())
    before = sorted(p.name for p in tmp_path.rglob("*"))
    client.get("/api/rule_loop")
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


# ------------------------------------------------------------ the live tier (R3a-F4)
def test_a_hand_pause_showed_only_after_a_restart(tmp_path):
    """/api/status carries the tier the CYCLE last read, not the boot copy in config."""
    at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
    client, state = _client(tmp_path)
    assert client.get("/api/status").json()["strategy_tiers"] is None, (
        "before any cycle has published, the tier is unknown, never 'paper'")
    state.live_tiers = {"opening_drive": "paper", "macd_rsi": "paper", "signal_desk": "paper",
                        "long_term": "paper"}
    state.live_tiers_at = at
    state.live_tiers_since = {"long_term": at}
    state.live_tiers_last_paper = {"long_term": at}
    st = client.get("/api/status").json()["strategy_tiers"]
    assert st["tiers"]["long_term"] == "paper" and st["as_of"] == at.isoformat()
    assert st["since"] == {"long_term": at.isoformat()}
    assert st["last_paper_at"] == {"long_term": at.isoformat()}
    assert "fallback" in st["source"] and "live settings" in st["source"], (
        "the label must say the value may be the engine's fallback, not always the live read")
    # The operator pauses by hand; the next cycle publishes the re-read value. The config the
    # dashboard holds is still the boot copy, and must not be what the page reads.
    state.config["long_term_mode"] = "act"
    state.live_tiers = {**state.live_tiers, "long_term": "shadow"}
    state.live_tiers_at = at + dt.timedelta(minutes=1)
    st = client.get("/api/status").json()["strategy_tiers"]
    assert st["tiers"]["long_term"] == "shadow"
    assert st["age_s"] is not None and st["age_s"] > 0
