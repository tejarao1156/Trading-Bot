"""LOT-CLOCK plan A4: each trade row says which lot it was and whether its position's clock sold it.

A position keeps the FIRST purchase's clock, so a second lot of a contract already held can
be sold by the 2-hour TIME rule on the first lot's age, minutes or an hour before its own
two hours. The trade table printed the lot's own hold beside a "closed by: time" that
describes a different clock. ``RoundTrip.as_row`` now serves four more fields -- ``lot_no``,
``position_opened_at``, ``own_age_trading_minutes`` and ``clock_note`` (a server-built
sentence, ``None`` unless the lot was sold by the TIME rule before its own limit) -- and the
page's trade detail draws them. Nothing here changes what the bot buys, sells or sizes: it
reads the ledger the bot already wrote.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.risk import lot_clock as lc
from tbot.risk.exits import ExitRules
from tbot.storage import roundtrips as rt
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip, read_round_trips
from tbot.storage.trades import rebuild_portfolio, record_order
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "lot_clock_webull_paths.json"
OCC = "TSLA261002P00335000"
OCC2 = "TSLA261002P00340000"
NEW_FIELDS = ("lot_no", "position_opened_at", "own_age_trading_minutes", "clock_note")


def et(day: int, hour: int, minute: int, second: int = 0, *, month: int = 9) -> dt.datetime:
    return dt.datetime(2026, month, day, hour, minute, second, tzinfo=ET)


def exit_meta(reason: str) -> dict:
    return {"exit": True, "reason": reason, "detail": f"the {reason} rule"}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def buy(conn, key, when, *, occ=OCC, price=1.00, qty=1, venue="webull"):
    record_order(conn, order(key, qty=qty, price=price, limit=1.0, at=when, occ=occ, venue=venue))


def sell(conn, key, when, reason="time", *, occ=OCC, price=0.90, qty=1, venue="webull"):
    record_order(conn, order(key, qty=-abs(qty), price=price, limit=0.5, at=when, occ=occ,
                             venue=venue, meta=exit_meta(reason)))


def two_lots_sold_by_time(conn):
    """The 28 Sep shape: lot 2 bought 34 minutes after lot 1; both sold by TIME a minute apart."""
    buy(conn, "b1", et(28, 9, 47))
    buy(conn, "b2", et(28, 10, 21), price=0.83)
    sell(conn, "s1", et(28, 11, 47, 38), "time")
    sell(conn, "s2", et(28, 11, 48, 38), "time")


def rows_of(conn, hours=2.0):
    trips, _orphans = read_round_trips(conn)
    return [t.as_row(max_hold_hours=hours) for t in trips]


def served(conn, **state_kw):
    pf = rebuild_portfolio(conn, 1000.0)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                                   "max_chain_staleness_s": 1200},
                           portfolio=pf, conn=conn, **state_kw)
    return TestClient(create_app(state)).get("/api/trades").json()


# ------------------------------------------------------------ the four fields
def test_a_trade_row_hid_that_its_position_clock_sold_it_early(ledger):
    """Lot 2 was bought at 10:21 and sold by the TIME rule at 11:48:38: 87.6 minutes of its
    OWN life, sold on the position's 120. The row must say which lot it was, when its
    position opened, how old the lot really was, and in a sentence that its position's
    clock sold it early. The first lot, sold at 120.6 of its own, has no such note."""
    two_lots_sold_by_time(ledger)
    first, second = rows_of(ledger)

    assert first["lot_no"] == 1 and second["lot_no"] == 2
    assert first["position_opened_at"] == second["position_opened_at"] \
        == et(28, 9, 47).isoformat()
    assert first["own_age_trading_minutes"] == pytest.approx(120.6, abs=0.1)
    assert second["own_age_trading_minutes"] == pytest.approx(87.6, abs=0.1)
    assert first["clock_note"] is None
    assert second["clock_note"] == \
        "sold by its position's 2.0 h clock after 88 min of its own 120"


def test_the_trades_endpoint_dropped_the_lot_clock_fields(ledger):
    """The same four fields reach the served row, and the limit is the ENGINE's published
    ``exit_rules``, not a number typed here: a 3-hour rule gives a 3-hour sentence."""
    two_lots_sold_by_time(ledger)
    body = served(ledger)
    by_lot = {t["lot_no"]: t for t in body["trades"]}
    assert set(by_lot) == {1, 2}
    assert by_lot[2]["clock_note"] == \
        "sold by its position's 2.0 h clock after 88 min of its own 120"
    assert by_lot[1]["clock_note"] is None
    for t in body["trades"]:
        assert all(f in t for f in NEW_FIELDS)

    body3 = served(ledger, exit_rules=ExitRules(max_hold_hours=3.0))
    note = next(t for t in body3["trades"] if t["lot_no"] == 2)["clock_note"]
    assert note == "sold by its position's 3.0 h clock after 88 min of its own 180", note
    # Lot 1 is the position's own opening lot: its clock and the position's are one clock,
    # so there is nothing to say about it whatever the limit.
    assert next(t for t in body3["trades"] if t["lot_no"] == 1)["clock_note"] is None


def test_the_clock_note_fired_on_a_sale_that_was_not_the_time_rule(ledger):
    """The note is about the TIME rule only. A second lot sold by its target, its stop, the
    trail or the session end at 87 minutes of its own was not cut short by any clock."""
    for i, reason in enumerate(("target", "stop", "trail", "session_end", "theta")):
        occ = f"TSLA2610{i + 1:02d}P00335000"
        buy(ledger, f"b1{i}", et(28, 9, 47), occ=occ)
        buy(ledger, f"b2{i}", et(28, 10, 21), occ=occ)
        sell(ledger, f"s1{i}", et(28, 10, 30), reason, occ=occ)
        sell(ledger, f"s2{i}", et(28, 11, 48, 38), reason, occ=occ)
    rows = rows_of(ledger)
    assert len(rows) == 10
    assert all(r["clock_note"] is None for r in rows), [r["clock_note"] for r in rows]
    assert {r["lot_no"] for r in rows} == {1, 2}


def test_a_clock_note_called_a_lot_that_served_its_time_cut_short(ledger):
    """The 25 Sep 11:58 shape: a second lot bought two minutes after the first is sold on
    the position's 120 at 118 of its OWN... and one bought at 119.5 minutes of own age is
    not 'cut short' either. A lot is cut short only when it is at least a minute under."""
    buy(ledger, "b1", et(25, 9, 58))
    buy(ledger, "b2", et(25, 10, 0), price=0.83)          # two minutes later
    sell(ledger, "s1", et(25, 11, 58, 10), "time")
    sell(ledger, "s2", et(25, 12, 1, 10), "time")         # 121.2 minutes of its own
    rows = rows_of(ledger)
    assert rows[1]["lot_no"] == 2
    assert rows[1]["own_age_trading_minutes"] == pytest.approx(121.2, abs=0.1)
    assert rows[1]["clock_note"] is None, "a lot that served its two hours was called cut short"

    # Just under the one-minute floor: 119.5 minutes of its own is not short enough to say.
    buy(ledger, "c1", et(25, 9, 0), occ=OCC2)
    buy(ledger, "c2", et(25, 9, 30), occ=OCC2)
    sell(ledger, "d1", et(25, 11, 0), "time", occ=OCC2)
    sell(ledger, "d2", et(25, 11, 29, 30), "time", occ=OCC2)     # 119.5 minutes of its own
    row = next(r for r in rows_of(ledger) if r["lot_no"] == 2
               and r["own_age_trading_minutes"] < 120 and r["own_age_trading_minutes"] > 119)
    assert row["clock_note"] is None
    # And at 118 minutes (2 under) it IS said.
    buy(ledger, "e1", et(25, 9, 0), occ="TSLA261009P00335000")
    buy(ledger, "e2", et(25, 9, 30), occ="TSLA261009P00335000")
    sell(ledger, "f1", et(25, 11, 0), "time", occ="TSLA261009P00335000")
    sell(ledger, "f2", et(25, 11, 28), "time", occ="TSLA261009P00335000")
    said = next(r for r in rows_of(ledger)
                if r["occ_symbol"] == "TSLA261009P00335000" and r["lot_no"] == 2)
    assert said["clock_note"] == "sold by its position's 2.0 h clock after 118 min of its own 120"


def test_the_clock_note_guessed_a_limit_it_was_not_given(ledger):
    """No limit in hand is not a limit of two hours: ``as_row()`` alone says nothing about a
    clock. (The endpoint passes the engine's own.)"""
    two_lots_sold_by_time(ledger)
    trips, _ = read_round_trips(ledger)
    assert all(t.as_row()["clock_note"] is None for t in trips)
    assert all(t.as_row(max_hold_hours=None)["clock_note"] is None for t in trips)
    assert all(t.as_row(max_hold_hours=0.0)["clock_note"] is None for t in trips)
    assert trips[1].as_row()["lot_no"] == 2, "the other three fields do not need a limit"


def test_a_trade_row_aged_a_lot_in_wall_minutes(ledger):
    """Bought Fri 15:30, sold Mon 10:00: 30 minutes to Friday's close plus 30 from Monday's open
    is 60 trading minutes, not the 3,990 the wall clock says. The night is not charged."""
    buy(ledger, "b1", et(25, 15, 30))
    sell(ledger, "s1", et(28, 10, 0), "time")
    (row,) = rows_of(ledger)
    assert row["own_age_trading_minutes"] == pytest.approx(60.0, abs=0.1)
    assert row["held_minutes"] > 3000, "control: the legacy field stays wall time"


def test_a_naive_stamp_took_the_trade_list_down():
    """A round trip whose stored stamps are naive must still serve a row: the own age is then
    unknown (None), never a guess and never an exception."""
    naive = dt.datetime(2026, 9, 28, 10, 0)
    trip = RoundTrip(occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=0.9, entry_fees=0.05,
                     exit_fees=0.07, opened_at=naive, closed_at=naive + dt.timedelta(minutes=90),
                     why_sold={"reason": "time", "detail": ""}, lot_no=2)
    row = trip.as_row(max_hold_hours=2.0)
    assert row["own_age_trading_minutes"] is None and row["clock_note"] is None


# ------------------------------------------------------------ the lot and its position
def test_the_lot_number_ran_on_after_the_position_went_flat(ledger):
    """Lot numbers belong to a position: the quantity of one contract between two flat moments.
    After a flat gap the next buy is lot 1 of a NEW position with its own open time; two
    contracts held at once number separately; a buy of two contracts is ONE purchase."""
    buy(ledger, "b1", et(28, 9, 40))
    sell(ledger, "s1", et(28, 9, 50), "target")
    buy(ledger, "b2", et(28, 10, 0))                     # a new position on the same contract
    buy(ledger, "b3", et(28, 10, 5), occ=OCC2)           # another contract, interleaved
    buy(ledger, "b4", et(28, 10, 10), qty=2)             # lot 2 of the position: TWO contracts
    sell(ledger, "s2", et(28, 11, 0), "target")
    sell(ledger, "s3", et(28, 11, 1), "target")
    sell(ledger, "s4", et(28, 11, 2), "target")
    sell(ledger, "s5", et(28, 11, 3), "target", occ=OCC2)
    trips, _ = read_round_trips(ledger)
    by = [(t.occ_symbol, t.opened_at, t.lot_no, t.position_opened_at) for t in trips]
    assert (OCC, et(28, 9, 40), 1, et(28, 9, 40)) in by
    assert (OCC, et(28, 10, 0), 1, et(28, 10, 0)) in by, "a flat gap did not start a new position"
    assert (OCC2, et(28, 10, 5), 1, et(28, 10, 5)) in by
    twos = [b for b in by if b[1] == et(28, 10, 10)]
    assert len(twos) == 2 and all(b[2] == 2 and b[3] == et(28, 10, 0) for b in twos), \
        "two contracts bought together were split into lots or lost their position's clock"


def test_the_lot_without_a_fill_time_was_given_its_positions_clock(ledger):
    """A buy whose stored fill time cannot be read is not given one. The position it opened has
    an unknown open time, so the lot after it reports lot 2 of a position opened at UNKNOWN
    (None) -- never the second buy's own time, and never 'now'."""
    buy(ledger, "b1", et(28, 9, 47))
    buy(ledger, "b2", et(28, 10, 21))
    ledger.execute("UPDATE fill SET filled_at = '' WHERE order_id = 'webull-b1'")
    ledger.commit()
    sell(ledger, "s2", et(28, 11, 48, 38), "time")
    trips, _orphans = read_round_trips(ledger)
    assert trips, "the lot with a readable time was lost"
    only = trips[0]
    assert only.opened_at == et(28, 10, 21)
    assert only.lot_no == 2
    assert only.position_opened_at is None
    row = only.as_row(max_hold_hours=2.0)
    assert row["position_opened_at"] is None
    assert row["own_age_trading_minutes"] == pytest.approx(87.6, abs=0.1)


def test_the_trade_rows_disagreed_with_the_lot_census_on_the_real_ledger(ledger):
    """The golden: the 93 real fills of 14 Sep to 1 Oct (frozen) written into a ledger, read back
    through ``read_round_trips``. Every Webull trip's lot number and position open time
    equal the lot census's for the same lot, and exactly the census's four clock-cut lots
    carry a note, each within a minute of the census's own age figure."""
    doc = json.loads(FIXTURE.read_text())
    fills = lc.fills_from_rows(doc["fills"])
    decisions = lc.decisions_from_rows(doc["decisions"])
    census = lc.build_lot_census(fills, decisions, max_hold_hours=2.0)
    by_lot = {(r.occ_symbol, r.bought_at): r for r in census.counted}

    for f in fills:
        meta = None
        if f.quantity < 0:
            d = decisions.get(f.order_id)
            meta = exit_meta(d.reason) if d and d.reason else None
        record_order(ledger, order(f.order_id, qty=f.quantity, price=f.price, limit=1.0,
                                   at=f.filled_at, occ=f.occ_symbol, venue=f.venue,
                                   fees=f.fees, meta=meta))
    trips, _orphans = read_round_trips(ledger)
    webull = [t for t in trips if t.entry_venue == "webull" and t.exit_venue == "webull"]
    assert len(webull) == 44

    noted = []
    for t in webull:
        mine = by_lot[(t.occ_symbol, t.opened_at)]
        assert t.lot_no == mine.lot_no, (t.occ_symbol, t.opened_at)
        assert t.position_opened_at == mine.position_opened_at
        note = t.as_row(max_hold_hours=2.0)["clock_note"]
        if mine.clock_was_cut_short:
            noted.append((mine, note))
            assert note is not None, "a lot the census calls cut short has no note"
            assert t.own_age_trading_minutes == pytest.approx(mine.own_age_trading_min, abs=1.0)
        else:
            assert note is None, f"a lot the census does not call cut short has a note: {note}"
    assert len(noted) == 4
    assert sorted(round(m.clock_cut_short_minutes, 1) for m, _ in noted) == [32.9, 52.9, 61.0, 67.0]


# ------------------------------------------------------------ Requirement Zero
LEGACY = {
    "occ_symbol": OCC, "quantity": 1,
    "opened_at": "2026-09-28T09:47:00-04:00", "closed_at": "2026-09-28T11:47:38-04:00",
    "opened_on": "2026-09-28", "closed_on": "2026-09-28",
    "entry_price": 1.0004, "exit_price": 0.8657, "gross": -13.47, "fees": 0.1158, "net": -13.59,
    "won": False, "held_minutes": 120.6,
    "why_bought": {"headline": "x"}, "why_sold": {"reason": "time", "detail": "d"},
    "venue": "webull", "entry_venue": "webull", "exit_venue": "webull",
    "entry_order_id": "webull-b1", "exit_order_id": "webull-s1",
    "artifact": None, "why_held_apart": None,
}


def test_a_trade_row_changed_a_legacy_field():
    """The fixture carries digits past each field's rounding (a 4th decimal on the prices and
    fees, a 3rd on the net) so that a changed rounding shows, not just a changed field.

    Requirement Zero: every field the row carried before is there, in the same order, with
    the same value, and the four new ones come after. A trip built the old way (no lot
    fields) serves the four as unknown (None) and the rest byte-identical."""
    trip = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.0004, exit_price=0.8657, entry_fees=0.04123,
        exit_fees=0.07456, opened_at=et(28, 9, 47), closed_at=et(28, 11, 47, 38),
        why_bought={"headline": "x"}, why_sold={"reason": "time", "detail": "d"},
        entry_venue="webull", exit_venue="webull", entry_order_id="webull-b1",
        exit_order_id="webull-s1")
    row = trip.as_row()
    keys = list(row)
    assert keys[:len(LEGACY)] == list(LEGACY), "a legacy field moved, vanished or was renamed"
    assert keys[len(LEGACY):] == list(NEW_FIELDS)
    assert json.dumps({k: row[k] for k in LEGACY}) == json.dumps(LEGACY)
    assert row["lot_no"] is None and row["position_opened_at"] is None
    assert row["clock_note"] is None
    # And a trip that DOES know its lot serves the same legacy fields.
    known = RoundTrip(**{**{f: getattr(trip, f) for f in trip.__dataclass_fields__},
                         "lot_no": 2, "position_opened_at": et(28, 9, 47)})
    assert json.dumps({k: known.as_row()[k] for k in LEGACY}) == json.dumps(LEGACY)


def test_the_trades_endpoint_changed_a_legacy_field(ledger):
    """The served row, key for key, equals the row ``as_row`` builds for the same trip, apart
    from the fields the endpoint always added (the post-mortem, the capital ledger's running
    balance and whether the trip counted toward it, and the post-exit price trace)."""
    two_lots_sold_by_time(ledger)
    body = served(ledger)
    trips, _ = read_round_trips(ledger)
    by_close = {t.closed_at: t for t in trips}
    for served_row in body["trades"]:
        trip = by_close[dt.datetime.fromisoformat(served_row["closed_at"])]
        mine = trip.as_row(max_hold_hours=2.0)
        for k, v in mine.items():
            assert served_row[k] == v, k
        # CAPITAL-UI appended the running balance to every row, after these fields.
        # OPERATOR-MANUAL-CLOSE part B appended post_exit_trace after that.
        assert set(served_row) - set(mine) == {
            "postmortem", "balance_after", "counted", "post_exit_trace"}


# ------------------------------------------------------------ the page
def test_the_trade_detail_did_not_show_the_lot_clock(tmp_path):
    """The served fields reach the expanded trade: which lot, when its position opened, its own
    age in trading minutes, and the sentence. A first lot draws no sentence."""
    first = {**LEGACY, "lot_no": 1, "position_opened_at": LEGACY["opened_at"],
             "own_age_trading_minutes": 120.6, "clock_note": None}
    second = {**LEGACY, "opened_at": "2026-09-28T10:21:00-04:00",
              "closed_at": "2026-09-28T11:48:38-04:00", "lot_no": 2,
              "position_opened_at": LEGACY["opened_at"], "own_age_trading_minutes": 87.6,
              "clock_note": "sold by its position's 2.0 h clock after 88 min of its own 120"}
    older = {**LEGACY}                                   # an API that predates the fields
    out = run_page(f"""
      renderTrades({{available:true, count:3, trades:{js([second, first, older])}}}, null);
      __out=__els['trades'].innerHTML;
    """, tmp_path=tmp_path)
    detail = out.split('<tr class="why"')
    assert len(detail) == 4
    assert "sold by its position&#39;s 2.0 h clock after 88 min of its own 120" in detail[1] \
        or "sold by its position's 2.0 h clock after 88 min of its own 120" in detail[1]
    assert "lot 2" in detail[1] and "87.6" in detail[1]
    assert "09-28 09:47 ET" in detail[1], "the position's open time is not shown"
    assert "lot 1" in detail[2] and "clock after" not in detail[2]
    assert "<dt>lot</dt>" not in detail[3], "an old API's row grew a lot line from nothing"


def test_the_lot_clock_constant_was_retyped():
    """The one-minute floor is the census's, imported by value: the two readers cannot drift."""
    assert rt.CLOCK_NOTE_MIN_SHORT_MINUTES == lc.CUT_SHORT_MIN_MINUTES
