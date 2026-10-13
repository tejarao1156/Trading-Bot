"""QUICK-PROFIT-2, F11: two small honesty fixes on the page.

(a) The Switches panel had no description for ``quick_profit_enabled`` ("no description has been
written for this switch yet") and described ``exit_arms_shadow_enabled`` as grading four rules
when the shadow runs five.

(b) The positions panel's "the target clears the cost floor" compared the +50% ladder against
friction x the multiple, while R6 holds the position to the SMALLEST of the stated target, the
+50% and the quick-profit tier. With the $12 tier on it said "clears" for a position R6 refuses.
And the page was served ``quick_profit_dollars`` and never read it.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot
from tbot.risk.exit_arms import ARMS
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
HELD = "TSLA261016C00380000"
OPENED = dt.datetime(2026, 10, 13, 13, 30, tzinfo=dt.UTC)
ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)


# ------------------------------------------------------------------------ (a)
def test_the_switches_panel_had_no_words_for_the_quick_profit_switch(tmp_path):
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    body = api_mod._switches_payload(DashboardState(config=cfg), NOW)
    row = next(r for r in body["rows"] if r["name"] == "quick_profit_enabled")
    assert "no description has been written" not in row["what"], row
    assert "BID" in row["what"] and "quick_profit_dollars" in row["what"]
    assert row["state"] == "ON"


def test_every_new_override_key_is_described_somewhere_on_the_switches_panel(tmp_path):
    """The three new numeric keys have no switch row (a switch is a boolean), so they are
    described beside the cost-gate reading instead; none may be served without words."""
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    gate = api_mod._switches_payload(DashboardState(config=cfg), NOW)["cost_gate"]
    for key in ("target_friction_multiple", "quick_profit_enabled", "quick_profit_dollars",
                "max_hold_hours"):
        assert gate["what"].get(key), f"{key} is served on the cost-gate reading with no words"
    assert "hold limit, not a hard cap" in gate["what"]["max_hold_hours"]


def test_the_exit_arms_switch_described_a_roster_the_engine_does_not_run():
    """It said four rules; the live shadow runs ``len(ARMS)``, and says which are studied
    offline instead."""
    text = api_mod._SWITCH_WHAT["exit_arms_shadow_enabled"]
    assert "four" not in text.lower() and "five" not in text.lower()
    # eight since 13 Oct 2026: CUT5, CUT10 and D7P5 joined the five (STACK-1 / DYN-LITE)
    assert "eight" in text.lower() and len(ARMS) == 8
    for name in ARMS:
        assert name in text, f"{name} runs in the live shadow and the description omits it"
    assert "OFFLINE" in text


# ------------------------------------------------------------------------ (b)
def _panel(*, bid: float, ask: float, entry: float = 1.20, rules=ON, **config):
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 10, 16), bid=bid, ask=ask,
              last=(bid + ask) / 2)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW, spot=380.0,
                         quotes=[q], publisher_stamped=True)
    st = DashboardState(
        config={**DEFAULTS, "symbol": "TSLA", "capital": 5000.0, "dry_run": False, **config},
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snap, exit_rules=rules)
    st.portfolio.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=entry, fees=0.04,
                                 filled_at=OPENED, spread_at_fill=0.04), fill_key="held")
    st.marks = {HELD: entry}
    return TestClient(create_app(st)).get("/api/positions").json()[0]


def test_the_positions_panel_said_the_target_clears_a_cost_floor_r6_refuses():
    """$5.00 of friction at the shipped multiple needs a $20 target. The +50% of a $1.20 premium
    is $60, so the panel said "clears"; R6 holds the position to the $12 tier and refuses."""
    row = _panel(bid=1.18, ask=1.23)                 # five cents: $5.00
    assert row["friction"] == 5.0 and row["cost_floor_gain"] == 20.0
    assert row["target_gain"] == 60.0, "premise: the +50% alone would clear it"
    assert row["cost_floor_clears"] is False, row
    assert row["cost_floor_target"] == 12.0
    assert "quick-profit tier" in row["cost_floor_target_basis"]


def test_the_positions_panel_called_a_clear_position_refused():
    """The counter-case: $2.00 of friction needs $8; the $12 tier clears it."""
    row = _panel(bid=1.19, ask=1.21)
    assert row["cost_floor_clears"] is True
    assert row["cost_floor_target"] == 12.0


def test_the_positions_panel_judged_a_switched_off_tier_by_the_tier():
    """With the tier off the target is the ladder's +50%, as it was: the same lot clears."""
    row = _panel(bid=1.18, ask=1.23, rules=ExitRules(quick_profit_enabled=False),
                 quick_profit_enabled=False, target_friction_multiple=10.0)
    assert row["cost_floor_clears"] is True, row          # $60 against $50
    assert "ladder" in row["cost_floor_target_basis"]


def test_the_positions_panel_gave_an_answer_with_no_quote_to_measure():
    """Unknown is not a pass: a held contract the book does not quote has no friction."""
    st = DashboardState(
        config={**DEFAULTS, "symbol": "TSLA", "capital": 5000.0, "dry_run": False},
        portfolio=Portfolio(starting_cash=5000.0),
        snapshot=ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                               spot=380.0, quotes=[], publisher_stamped=True),
        exit_rules=ON)
    st.portfolio.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=1.20, fees=0.04,
                                 filled_at=OPENED, spread_at_fill=0.04), fill_key="held")
    st.marks = {HELD: 1.20}
    row = TestClient(create_app(st)).get("/api/positions").json()[0]
    assert row["cost_floor_clears"] is None and row["cost_floor_target"] is None


def test_the_page_was_served_quick_profit_dollars_and_never_read_it(tmp_path):
    """The renderer draws the dollars the tier sells at beside the bid price, and says which
    target the cost floor was judged against."""
    pos = {"symbol": HELD, "quantity": 1, "dte": 3, "cost_basis": 120.0, "bought_at": 1.20,
           "mark": 1.25, "unrealised": 5.0, "venue": "webull", "hours_held": 0.5,
           "max_hold_hours": 1.0, "target_price": 1.80, "target_fraction": 0.5,
           "stop_price": 0.60, "stop_fraction": 0.5, "progress": 0.1,
           "target_basis": "+50% from the $1.20 entry -- the exit rule that fires",
           "quick_profit_price": 1.32, "quick_profit_dollars": 12.0,
           "quick_profit_basis": "sold when the BID is $12.00 a contract above the $1.20 paid",
           "cost_floor_price": 1.40, "cost_floor_gain": 20.0, "cost_floor_clears": False,
           "cost_floor_target": 12.0,
           "cost_floor_target_basis": "the quick-profit tier of $12",
           "cost_floor_basis": "4x measured round-trip friction -- the cost gate on opening"}
    out = run_page(f"""
      renderPositions([{js(pos)}], {{available:true}}, null, null, null);
      __out={{p:__els["positions"].innerHTML, w:__els["targetwhy"].innerHTML}};
    """, tmp_path=tmp_path)
    assert "+$12.00 a contract" in out["p"], out["p"]
    assert "$12.00 (the quick-profit tier of $12)" in out["w"], out["w"]
    assert "does NOT clear it" in out["w"], out["w"]
