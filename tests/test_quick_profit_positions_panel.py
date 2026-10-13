"""QUICK-PROFIT on the positions panel: the exit that fires first has to be the one on screen.

``/api/positions`` served the +50% target as "the exit rule that fires". With the quick-profit
tier on, a lot is sold at a bid $12 above the price paid long before it could reach +50%, so a
panel that shows only the +50% line has the operator waiting for a trigger the position will
never meet. The writer is ``api.positions``; the reader is ``renderPositions``.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, ExitRules, should_exit
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, _quick_profit_cent, create_app
from tests.page_harness import js, run_page

HELD = "TSLA260925C00380000"
OPENED = dt.datetime(2026, 9, 14, 10, 30, tzinfo=ET)
NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 25)


def _client(rules: ExitRules | None, entry: float, snapshot) -> TestClient:
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": False,
                "daily_friction_budget_fraction": 0.025, "target_friction_multiple": 4.0},
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot, exit_rules=rules)
    st.portfolio.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=entry, fees=0.04,
                                 filled_at=OPENED, spread_at_fill=0.04), fill_key="held")
    st.marks = {HELD: entry}
    return TestClient(create_app(st))


def _fires(bid: float, entry: float) -> bool:
    return should_exit(
        now=NOW, entry_price=entry, mark=bid, sellable=bid, opened_at=OPENED, expiry=EXPIRY,
        theta=-0.05, rules=ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0),
        quote_age_s=5.0, printed_bid=bid,
    ).reason is ExitReason.QUICK_PROFIT


@pytest.mark.parametrize("entry", [1.20, 0.95, 1.11, 2.52, 0.57, 3.07, 1.015])
def test_the_displayed_quick_profit_price_was_not_one_the_ladder_fires_on(entry):
    """Rounded in the direction that fires, never to the nearest tick: the price printed is a bid
    at which ``should_exit`` returns QUICK_PROFIT, and the cent below it is a bid at which it
    does not. (Stepped with the engine's own comparison, the way ``_trigger_cent`` is.)"""
    shown = _quick_profit_cent(entry, 12.0)
    assert shown is not None and _fires(shown, entry), (entry, shown)
    assert not _fires(round(shown - 0.01, 2), entry), (entry, shown)


def test_the_positions_endpoint_served_no_quick_profit_price(snapshot):
    row = _client(ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0),
                  1.20, snapshot).get("/api/positions").json()[0]
    assert row["quick_profit_price"] == pytest.approx(1.32)
    assert row["quick_profit_dollars"] == 12.0
    assert "BID" in row["quick_profit_basis"] and "$12" in row["quick_profit_basis"]
    # the +50% line is still served beside it: the old target stays as the ceiling
    assert row["target_price"] == pytest.approx(1.80)
    assert row["max_hold_hours"] == 2.0          # whatever the published rules say


def test_the_switch_off_still_served_a_quick_profit_price(snapshot):
    """Off means off: nothing is promised on the page that the engine will not do."""
    row = _client(ExitRules(), 1.20, snapshot).get("/api/positions").json()[0]
    assert row["quick_profit_price"] is None and row["quick_profit_basis"] is None
    assert row["quick_profit_dollars"] is None


def test_the_positions_panel_drew_only_the_fifty_percent_target(tmp_path):
    """The real renderer in node: the quick-profit line is drawn when it is served, with the
    bid price, and nothing about it is drawn when it is not (an older API, or the switch off)."""
    base = {"symbol": HELD, "quantity": 1, "dte": 11, "cost_basis": 120.0, "bought_at": 1.20,
            "mark": 1.25, "unrealised": 5.0, "venue": "webull", "hours_held": 0.5,
            "max_hold_hours": 1.0, "target_price": 1.80, "target_fraction": 0.5,
            "stop_price": 0.60, "stop_fraction": 0.5, "progress": 0.1,
            "target_basis": "+50% from the $1.20 entry -- the exit rule that fires"}
    with_quick = {**base, "quick_profit_price": 1.32, "quick_profit_dollars": 12.0,
                  "quick_profit_basis": "sold when the BID is $12 a contract above the $1.20 paid"}
    out = run_page(f"""
      renderPositions([{js(with_quick)}], {{available:true}}, null, null, null);
      const a={{p:__els["positions"].innerHTML, w:__els["targetwhy"].innerHTML}};
      renderPositions([{js(base)}], {{available:true}}, null, null, null);
      const b={{p:__els["positions"].innerHTML, w:__els["targetwhy"].innerHTML}};
      __out={{a, b}};
    """, tmp_path=tmp_path)
    assert "quick profit" in out["a"]["p"] and "$1.32" in out["a"]["p"]
    assert "sold when the BID is $12" in out["a"]["w"]
    assert "quick profit" not in out["b"]["p"] and "BID" not in out["b"]["w"]
