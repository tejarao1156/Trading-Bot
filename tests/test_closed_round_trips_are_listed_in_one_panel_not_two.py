"""Two panels listed the same closed round trips (UI-7, DASH-3).

"Closed trades" and "Every trade" both listed the 37 round trips from
``read_round_trips``, in the same order (verified live at 16:35 ET). "Closed
trades" was not even a pure subset: its Realised (gross) and Fees were VISIBLE
columns, the header said 36 closed while the list said 37, and "Every trade"
printed per-share prices beside a per-trade net with no quantity.

"Every trade" is now the one list, with the columns the removed panel showed.
"""
import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_closed_trades_panel import OCC, OTHER, _client, _pair
from tests.test_dashboard_render import INDEX, script_code
from tests.ui7_support import status


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _row(**kw) -> dict:
    base = {"occ_symbol": "TSLA260918C00380000", "quantity": 1, "venue": "webull",
            "entry_price": 1.0, "exit_price": 1.5, "gross": 50.0, "fees": 0.1,
            "net": 49.9, "held_minutes": 20, "artifact": None,
            "opened_at": "2026-09-17T15:25:12-04:00",
            "closed_at": "2026-09-17T15:45:12-04:00",
            "why_bought": {}, "why_sold": {"reason": "TARGET"}}
    base.update(kw)
    return base


def test_closed_round_trips_are_listed_in_one_panel_not_two(tmp_path):
    src = INDEX.read_text(encoding="utf-8")
    assert 'id="closed"' not in src, "the duplicate panel is back"
    assert not re.search(r'get\(\s*["\'`]/api/closed', script_code()), (
        "the page still fetches the retired route")
    app = create_app(DashboardState())
    assert "/api/closed" not in {getattr(r, "path", "") for r in app.routes}, (
        "the retired route is still served")
    out = run_page(f"""
__responses={{'/api/status':{js(status())}, '/api/trades':{{available:true, count:1,
  trades:[{js(_row())}]}}}};
await refresh();
__out=__els['trades'].innerHTML;""", tmp_path=tmp_path)
    assert "09-17 15:45 ET" in out


def test_every_trade_hid_the_fees_and_quantity_the_closed_panel_showed(tmp_path):
    row = _row(quantity=2, gross=6.00, fees=0.24, net=5.76)
    out = run_page(f"""
renderTrades({{available:true, count:1, trades:[{js(row)}]}}, null);
__out=__els['trades'].innerHTML;""", tmp_path=tmp_path)
    tr = out.split("<tr", 2)[1]                    # the trade row, not its detail
    assert "<td>2</td>" in tr, "the quantity is not a column"
    assert "+$6.00" in tr, "the before-fees column is missing"
    assert "$0.24" in tr, "the fees column is missing"
    assert "+$5.76" in tr, "the after-fees column is missing"
    assert "09-17 15:45 ET" in tr and "$1.00" in tr and "$1.50" in tr


def test_the_trade_list_said_37_while_the_header_said_36_and_neither_explained(
        tmp_path):
    tiers = [{"tier": "recorded", "venues": ["webull"], "trades": 36, "net": -35.85},
             {"tier": "simulated", "venues": ["simulator"], "trades": 1,
              "net": -65.08}]
    pnl = {"available": True, "all_time": {"trades": 36, "net": -35.85,
                                            "tier": "recorded", "tiers": tiers,
                                            "held_apart": ["simulated"],
                                            "book_total": {"net": -35.85, "tiers": 1,
                                                           "not_counted": {
                                                               "trades": 1,
                                                               "net": -65.08}}}}
    rows = [_row() for _ in range(3)]
    out = run_page(f"""
renderTrades({{available:true, count:37, trades:{js(rows)}}}, {js(pnl)});
const split=__els['t-trades'].textContent;
renderTrades({{available:true, count:37, trades:{js(rows)}}}, {js({
        "available": True, "all_time": {**pnl["all_time"], "tiers": tiers[:1]}})});
__out={{split:split, unreconciled:__els['t-trades'].textContent}};""",
                   tmp_path=tmp_path)
    assert "36 at webull" in out["split"] and "1 simulated" in out["split"]
    assert "not counted in totals" in out["split"]
    # Tiers that do not sum to the count: the split is left OFF, never guessed.
    assert "at webull" not in out["unreconciled"]
    # And a list shorter than the count says so.
    assert "newest 3 of 37" in out["unreconciled"]


def test_a_split_that_does_not_sum_to_the_count_was_still_drawn(tmp_path):
    """The guard that leaves the split OFF is the sum check, and a single tier
    cannot exercise it (one tier has nothing to name beside it). Two tiers that
    each look sensible but add to 38, beside a count of 37, must leave the split
    off; the same two adding to exactly 37 must draw it."""
    def tag(recorded, simulated):
        tiers = [{"tier": "recorded", "venues": ["webull"], "trades": recorded, "net": -35.85},
                 {"tier": "simulated", "venues": ["simulator"], "trades": simulated,
                  "net": -65.08}]
        pnl = {"available": True, "all_time": {
            "trades": recorded, "net": -35.85, "tier": "recorded", "tiers": tiers,
            "held_apart": ["simulated"],
            "book_total": {"net": -35.85, "tiers": 1,
                           "not_counted": {"trades": simulated, "net": -65.08}}}}
        return run_page(
            f"renderTrades({{available:true, count:37, trades:{js([_row()] * 37)}}}, "
            f"{js(pnl)}); __out=__els['t-trades'].textContent;", tmp_path=tmp_path)

    assert "36 at webull, 1 simulated" in tag(36, 1)
    off = tag(36, 2)                                       # 38 tier trips, 37 in the list
    assert "at webull" not in off and "simulated" not in off, off
    assert "37 closed round trips" in off
    off = tag(35, 1)                                       # 36, one short
    assert "at webull" not in off and "simulated" not in off, off


def test_the_unreadable_ledger_says_so_and_never_lists_the_books_rows(tmp_path):
    """The degraded mode, decided rather than dropped: no list of closed trips is
    shown when none can be read correctly. The realised totals stay in the
    Account panel and the P&L chips, which read the portfolio."""
    out = run_page("""
renderTrades({available:false, trades:[], note:"the trade ledger could not be read"}, null);
__out=__els['trades'].innerHTML;""", tmp_path=tmp_path)
    assert "the trade ledger could not be read" in out
    assert 'not "no trades"' in out
    assert "<tr class=\"trade" not in out


def test_two_trips_across_a_dst_change_came_out_in_text_order(ledger):
    """The ledger orders fills by ``filled_at`` AS TEXT and ``reversed()`` of that
    is "newest first" only while every stamp shares one offset. Two stored with
    different offsets (summer -04:00, winter -05:00) compare by their hour
    field before their offset, so the trip that closed LATER listed first.

    The rows are written the way a migrated row would be -- with their own
    offset -- by editing the stamp after the order is recorded."""
    early = dt.datetime(2026, 11, 1, 0, 0, tzinfo=ET)
    _pair(ledger, OCC, "a", buy_at=early, sell_at=early + dt.timedelta(hours=1))
    _pair(ledger, OTHER, "b", buy_at=early, sell_at=early + dt.timedelta(hours=1))
    for order, stamp in (("webull-a-out", "2026-11-01T01:30:00-04:00"),   # 05:30Z
                         ("webull-b-out", "2026-11-01T01:10:00-05:00")):  # 06:10Z
        ledger.execute("UPDATE fill SET filled_at = ? WHERE order_id = ?",
                       (stamp, order))
    ledger.commit()
    rows = _client(ledger).get("/api/trades").json()["trades"]
    closed = [dt.datetime.fromisoformat(r["closed_at"]) for r in rows]
    assert [r["occ_symbol"] for r in rows] == [OTHER, OCC], (
        "the trip that closed at 06:10Z should be newest, not the one at 05:30Z")
    assert closed[0] > closed[1]
    # The limit applies AFTER the sort: a limit of one keeps the newest instant.
    (only,) = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0}, conn=ledger))
    ).get("/api/trades?limit=1").json()["trades"]
    assert only["occ_symbol"] == OTHER
