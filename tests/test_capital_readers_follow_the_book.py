"""Every existing reader of the float follows the book with no edit (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` section 5: because the effective float
lives on the published ``Book`` and ``Portfolio.float_amount`` reads through to it,
``/api/account.float``, ``/api/drawdown`` (through ``float_state``) and the
losing-streak payload become correct with no edit to ``web/api.py``. That is a
claim about code this group does not own, so it is pinned here: if a reader ever
goes back to the configured ``capital``, the dashboard would show a float that is
not the one every cap is sized from.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tbot.web.api import DashboardState, create_app
from tests._capital_cli_support import seed_fixture_fills
from tests._capital_support import SUNDAY_NOON, stored_event


def _client(root, name, events):
    sub = root / name
    sub.mkdir()
    conn = connect(sub / "tbot.sqlite3")
    migrate(conn)
    seed_fixture_fills(conn)
    pf = rebuild_portfolio(conn, 1000.0, capital_events=events)
    config = {"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
              "max_chain_staleness_s": 1200, "drawdown_halt_fraction": 0.8,
              "consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10,
              "daily_friction_budget_fraction": 0.05}
    return TestClient(create_app(DashboardState(config=config, portfolio=pf, conn=conn)))


MIGRATION = [stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON),
             stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)]


def test_the_account_page_still_read_the_configured_capital_as_the_float(tmp_path):
    before = _client(tmp_path, "plain", []).get("/api/account").json()
    assert before["float"] == 1000.0 and round(before["reserve"], 2) == 175.11

    body = _client(tmp_path, "moved", MIGRATION).get("/api/account").json()
    assert body["float"] == pytest.approx(1310.93), "the page shows the configured $1,000"
    assert round(body["cash"], 2) == 1000.01 and round(body["reserve"], 2) == 0.0
    assert round(body["float_equity"], 2) == 1000.01
    assert round(body["float_cash"], 2) == 1000.01
    assert body["realised_pnl"] == before["realised_pnl"], "money added moved the P&L figure"
    assert body["fees_paid"] == before["fees_paid"]


def test_the_drawdown_page_still_charged_the_halt_to_the_configured_capital(tmp_path):
    body = _client(tmp_path, "moved", MIGRATION).get("/api/drawdown").json()
    state = body.get("state") or body
    assert state["float"] == pytest.approx(1310.93)
    assert state["halt_level"] == pytest.approx(262.19, abs=0.005)
    assert state["drawdown_fraction"] == pytest.approx(0.2372, abs=1e-4)
    assert round(state["reserve"], 2) == 0.0
