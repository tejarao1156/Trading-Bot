"""F3 (28 Oct 2026): ``/api/positions`` was blind to a long-term lot.

``docs/audit/fix-INTEGRATION-FINAL-verify.md``'s F3: the endpoint served the shared ladder's
+50% target, the quick-profit tier, the -25% stop and the 1-hour hold for a long-term lot --
numbers its own exit (``tbot.paper_trading.risk.long_term_exits.decide``) never reads at all. Only ``look``
(the exit reason) was right, because that already came from the engine's own dispatch. This
file proves the fixed endpoint serves the lot's OWN numbers (its +15% target, its -20% stop,
its 45-day hold, its 3-day event-flatten lead) instead, via a real HTTP GET through
``fastapi.testclient.TestClient`` -- the validator's own section 8 names this check as "by
reading only, not run."
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app

HELD = "TSLA260925C00400000"
ORDINARY = "TSLA260925C00410000"
OPENED = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)                 # one hour after OPENED

# Deliberately far from the long-term strategy's own defaults (0.15 / 0.20 / 45 days / 3
# days), so a test failure cannot pass by the two rule sets accidentally agreeing.
LADDER_RULES = ExitRules(target_fraction=0.50, stop_fraction=0.50, max_hold_hours=2.0,
                         quick_profit_enabled=True, quick_profit_dollars=12.0,
                         quick_profit_fraction=0.04)


def _client(*, held: tuple[str, ...], long_term_occs: tuple[str, ...], entry: float = 5.00,
           snapshot=None, config_extra: dict | None = None) -> TestClient:
    pf = Portfolio(starting_cash=10_000.0)
    for occ in held:
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=entry, fees=0.04,
                           filled_at=OPENED, spread_at_fill=0.04), fill_key=f"held-{occ}")
    ltlog = LongTermLog(path=None)
    for occ in long_term_occs:
        ltlog.note_entry(dt.date(2026, 9, 3), occ=occ, filled_at=OPENED, side="call", qty=1)
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 10_000.0, "dry_run": False,
               "daily_friction_budget_fraction": 0.025, "target_friction_multiple": 4.0,
               **(config_extra or {})},
        portfolio=pf, snapshot=snapshot, exit_rules=LADDER_RULES)
    st.long_term_log = ltlog
    st.marks = {occ: entry for occ in held}
    return TestClient(create_app(st))


def _row(client: TestClient) -> dict:
    # `/api/positions` reads the real wall clock (`dt.datetime.now(dt.UTC)`) for `dte`,
    # `hours_held`/`days_held` and the quote-age checks -- frozen so OPENED/NOW stay a fixed
    # one-hour gap instead of however long this suite happens to take to reach this line.
    with freeze_time(NOW):
        return client.get("/api/positions").json()[0]


def test_a_long_term_lots_target_was_its_own_fifteen_percent_not_the_ladders_fifty(snapshot):
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert row["target_fraction"] == pytest.approx(0.15), (
        f"served the ladder's 50% target fraction for a long-term lot: {row['target_fraction']}")
    assert row["target_price"] == pytest.approx(5.75), row["target_price"]
    assert "OWN target" in row["target_basis"] and "long_term_take_profit_fraction" in row[
        "target_basis"]


def test_a_long_term_lots_stop_was_its_own_twenty_percent_not_the_ladders_fifty(snapshot):
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert row["stop_fraction"] == pytest.approx(0.20), (
        f"served the ladder's 50% stop fraction for a long-term lot: {row['stop_fraction']}")
    assert row["stop_price"] == pytest.approx(4.00), row["stop_price"]


def test_a_long_term_lot_was_not_served_the_quick_profit_tier(snapshot):
    """QUICK-PROFIT never reads a long-term lot (cost_gate.py bypasses it, and
    long_term_exits.decide has no notion of it) -- the page must not show a price for it."""
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert row["quick_profit_price"] is None
    assert row["quick_profit_dollars"] is None
    assert row["quick_profit_basis"] is None


def test_a_long_term_lot_showed_its_calendar_day_hold_not_the_ladders_hour_clock(snapshot):
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert row["max_hold_hours"] is None, (
        "served the shared ladder's 2-hour ceiling for a strategy whose own exit has no "
        "hour clock at all")
    assert row["max_hold_days"] == 45
    assert row["days_held"] == pytest.approx(1 / 24, abs=0.01)   # OPENED to NOW is one hour
    assert row["event_flatten_lead_days"] == 3
    assert row["strategy"] == "long_term"


def test_the_cost_floor_for_a_long_term_lot_used_its_own_target_not_the_tier(snapshot):
    """R6's own reading (`cost_gate(..., long_term=True)`) for this lot: its stated 15% target
    stands alone, never gated against the ladder's +50% or the $12 tier."""
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert row["cost_floor_target_basis"] == "the long-term strategy's own take-profit fraction"
    assert "long-term strategy's own stated target" in row["cost_floor_basis"]


def test_control_an_ordinary_lot_still_got_the_shared_ladders_own_numbers(snapshot):
    """The control: a lot NOT in the long-term log reads the shared ladder exactly as before --
    proving the branch above is strategy-specific, not a blanket change to every row."""
    row = _row(_client(held=(ORDINARY,), long_term_occs=(), entry=1.20, snapshot=snapshot))
    assert row["target_fraction"] == pytest.approx(0.50)
    assert row["stop_fraction"] == pytest.approx(0.50)
    assert row["max_hold_hours"] == pytest.approx(2.0)
    assert row["max_hold_days"] is None
    assert row["days_held"] is None
    assert row["event_flatten_lead_days"] is None
    assert row["strategy"] is None
    assert row["quick_profit_price"] is not None, "the control lost the quick-profit price too"


def test_mutation_with_no_long_term_log_wired_the_lot_was_shown_the_ladders_numbers(snapshot):
    """Mutation reproduced directly: the exact state of the tree before this fix -- no
    `long_term_log` wired on the dashboard state at all (today's default for every hand-built
    state and every other test) -- so the endpoint cannot tell this lot is the strategy's own
    and serves the shared ladder's numbers for it, exactly the F3 defect."""
    pf = Portfolio(starting_cash=10_000.0)
    pf.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=5.00, fees=0.04, filled_at=OPENED,
                       spread_at_fill=0.04), fill_key="held")
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 10_000.0, "dry_run": False,
               "daily_friction_budget_fraction": 0.025, "target_friction_multiple": 4.0},
        portfolio=pf, snapshot=snapshot, exit_rules=LADDER_RULES)
    st.marks = {HELD: 5.00}
    row = _row(TestClient(create_app(st)))
    assert row["target_fraction"] == pytest.approx(0.50), (
        "the mutation's premise is wrong: the lot was shown its own fraction with no hook wired")
    assert row["strategy"] is None


# ===================================== LONG-TERM-SAME-DAY (18 Nov 2026): the hold is not multi-week
def test_a_long_term_lot_was_shown_as_a_multi_week_hold_while_it_is_sold_the_same_day(snapshot):
    """Review note 4: the panel served the 45-day ``max_hold_days`` and nothing else about the hold,
    so a lot the bot sells the day it is bought read as a multi-week one. With the rule on it also
    serves ``same_day_only`` and the words for the hold column; with the rollback row set it does
    not claim a same-day sale; a lot that is not long_term's has neither."""
    on = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot))
    assert on["same_day_only"] is True
    assert "sold the same day" in on["hold_note"] and "last 20 minutes" in on["hold_note"]
    assert "30 before a release" in on["hold_note"] and "45-day hold is only a backstop" in on[
        "hold_note"]
    assert on["max_hold_days"] == 45, "the backstop is still served"

    off = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot,
                       config_extra={"long_term_same_day_only": False}))
    assert off["same_day_only"] is False and off["hold_note"] is None

    plain = _row(_client(held=(ORDINARY,), long_term_occs=(), snapshot=snapshot))
    assert plain["same_day_only"] is None and plain["hold_note"] is None


def test_the_positions_panel_drew_a_question_mark_hours_clock_for_a_same_day_lot(tmp_path):
    """The real renderer in node: a long_term lot (no hour clock, ``max_hold_hours`` null) drew
    "/ ? h"; with ``same_day_only`` it draws the server's ``hold_note`` instead, and a lot without
    the fields (an older API, or the rollback row) draws what it always did."""
    from tests.page_harness import js, run_page

    base = {"symbol": HELD, "quantity": 1, "dte": 20, "cost_basis": 500.0, "bought_at": 5.0,
            "mark": 5.1, "unrealised": 10.0, "venue": "webull", "hours_held": 1.5,
            "max_hold_hours": None, "target_price": 5.75, "target_fraction": 0.15,
            "stop_price": 4.0, "stop_fraction": 0.2, "progress": 0.1,
            "target_basis": "+15% from the $5.00 entry", "strategy": "long_term"}
    note = "sold the same day, inside the last 20 minutes before the close"
    tmp_path.mkdir(parents=True, exist_ok=True)
    out = run_page(f"""
      renderPositions([{js({**base, "same_day_only": True, "hold_note": note})}],
                      {{available:true}}, null, null, null);
      const a=__els["positions"].innerHTML;
      renderPositions([{js({**base, "same_day_only": False, "hold_note": None})}],
                      {{available:true}}, null, null, null);
      const b=__els["positions"].innerHTML;
      renderPositions([{js(base)}], {{available:true}}, null, null, null);
      __out={{a, b, c:__els["positions"].innerHTML}};
    """, tmp_path=tmp_path)
    assert note in out["a"] and "/ ? h" not in out["a"], out["a"][-400:]
    assert "/ ? h" in out["b"] and note not in out["b"]
    assert "/ ? h" in out["c"] and note not in out["c"]
