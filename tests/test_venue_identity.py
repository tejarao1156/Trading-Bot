"""Which venue executed a trade, from the fill to the ledger to the page.

Until now there was exactly one `Broker` -- the simulator -- so every fill was
implicitly its. That implicitness is the defect: the moment a second venue
exists, a row with no venue on it is indistinguishable from a row the simulator
wrote, and the ledger answers the operator's first question ("where did this
happen?") with a guess that looks like a fact.

Every test here is named after the specific way that goes wrong.
"""
import datetime as dt
import json
import logging
import sqlite3

import pytest

from tbot.broker.base import VENUE_UNKNOWN, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.engine import CycleResult, Engine
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio, Position, VenueMismatch
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import load_round_trips
from tbot.storage.trades import load_fills, rebuild_portfolio, record_order
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)


def _ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _intent(**kw) -> OrderIntent:
    base = dict(
        legs=[Leg(quote=quote(), side=Side.BUY)],
        quantity=1, limit_price=1.50, submitted_at=TRADING_TS,
        profit_target=1000.0,
    )
    base.update(kw)
    return OrderIntent(**base)


def _order(venue: str, *, key: str = "k1", venue_order_id: str | None = None,
           occ: str = "TSLA260918C00380000") -> PlacedOrder:
    """One filled order that claims a venue, built without a broker."""
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED, intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=1, price=1.42, fees=0.05,
                    filled_at=TRADING_TS, spread_at_fill=0.04, venue=venue)],
        venue=venue, venue_order_id=venue_order_id,
    )


# ------------------------------------------------------------- the simulator
def test_a_fill_with_no_stamped_venue_is_not_the_same_as_one_the_simulator_claimed():
    """The default is compatibility; the stamp is a claim.

    `Fill.venue` defaults to "simulator" so every replayed historical fill and
    every one of the suite's existing constructions stays valid. That default
    must not be what the simulator relies on: a venue that forgets to stamp
    itself would then inherit the simulator's name, and a fill whose provenance
    was never set would be indistinguishable from one that genuinely came from
    the paper venue.
    """
    import inspect

    src = inspect.getsource(SimulatedBroker.submit)
    assert src.count("venue=self.venue") >= 5, (
        "every Fill and PlacedOrder the simulator builds must stamp its venue "
        "explicitly rather than inherit the dataclass default")


def test_the_simulator_names_itself_on_every_order_it_returns():
    broker = SimulatedBroker(clock=TRADING_TS)
    order = broker.submit(_intent(), "k1")
    assert order.venue == "simulator"
    assert order.fills and all(f.venue == "simulator" for f in order.fills)
    # Including the paths that never fill: a rejection is still the simulator's.
    resting = broker.submit(_intent(limit_price=0.01), "k2")
    assert resting.venue == "simulator"
    rejected = broker.submit(
        _intent(legs=[Leg(quote=quote(bid=0.0, ask=0.0), side=Side.BUY)]), "k3")
    assert rejected.venue == "simulator"


def test_a_broker_that_never_names_itself_is_unknown_rather_than_the_simulator():
    """A new adapter that forgets `venue` must not inherit the simulator's name."""
    from tbot.broker.base import Broker

    assert Broker.venue == VENUE_UNKNOWN


# ----------------------------------------------------------------- the ledger
def test_a_venue_fill_replays_as_the_simulator_after_a_restart(tmp_path):
    """`load_fills` wrote the venue and never read it back.

    Every column the writer stores but the reader drops is worse than a column
    that was never added: the `Fill` dataclass defaults to "simulator", so a
    Webull fill came back off disk positively claiming it had been executed on
    the paper venue. A restart is the only thing between a trade and that claim,
    and a restart happens on every deploy.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w1"))

    (_order_id, _key, fill), = load_fills(conn)
    assert fill.venue == "webull", (
        "the venue went to disk and came back as the simulator")

    pf = rebuild_portfolio(conn, 1000.0)
    (pos,) = pf.open_positions
    assert pos.venue == "webull"


def test_a_fill_recorded_before_the_column_existed_is_claimed_as_the_simulator(
        tmp_path):
    """A row with no venue is unknown provenance, and unknown is not a venue.

    The live ledger is fresh, but the archived ones beside it are real and hold
    thousands of fills written before this column existed. `_add_column` is
    deliberately defaultless for exactly this reason -- those rows do not know
    their own provenance -- so the *reader* must not answer for them either.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w1"))
    # Exactly what the migration leaves behind on a pre-venue ledger.
    conn.execute("UPDATE fill SET venue = NULL")
    conn.execute("UPDATE order_events SET venue = NULL")

    (_order_id, _key, fill), = load_fills(conn)
    assert fill.venue == VENUE_UNKNOWN
    assert fill.venue != "simulator"


def test_the_migration_answers_for_rows_it_never_saw(tmp_path):
    """Additive and defaultless, like `gex_levels.source` before it."""
    path = tmp_path / "archived.sqlite3"
    conn = connect(path)
    migrate(conn)
    assert record_order(conn, _order("simulator", key="old"))
    # Rewind to a ledger that predates the column.
    conn.execute("ALTER TABLE fill DROP COLUMN venue")
    conn.execute("ALTER TABLE order_events DROP COLUMN venue")
    assert conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0] == 1

    migrate(conn)
    row = conn.execute("SELECT venue FROM fill").fetchone()
    assert row["venue"] is None, "the migration invented a provenance"
    assert conn.execute(
        "SELECT venue FROM order_events").fetchone()["venue"] is None


def test_recording_the_same_order_twice_writes_two_venues(tmp_path):
    """Idempotency is unchanged by the new column."""
    conn = _ledger(tmp_path)
    order = _order("webull", key="w1")
    assert record_order(conn, order)
    assert record_order(conn, order)
    assert conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM order_events").fetchone()[0] == 1


def test_the_venues_own_order_id_dies_with_the_process(tmp_path):
    """Webull cancels and queries by *its* identifier, not ours.

    An in-process mapping from our order id to the venue's is gone the moment
    the process restarts, which is precisely when `reconcile` needs it. It is
    written onto the order event so a later session can read it back.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w1", venue_order_id="WB-889"))
    payload = json.loads(
        conn.execute("SELECT payload_json FROM order_events").fetchone()[0])
    assert payload["venue_order_id"] == "WB-889"
    assert payload["venue"] == "webull"


def test_a_round_trip_forgets_where_each_half_was_executed(tmp_path):
    conn = _ledger(tmp_path)
    occ = "TSLA260918C00380000"
    assert record_order(conn, _order("webull", key="in", occ=occ))
    sell = PlacedOrder(
        order_id="webull-out", idempotency_key="out",
        status=OrderStatus.FILLED, intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull",
    )
    assert record_order(conn, sell)

    (trip,), orphans = load_round_trips(conn)
    assert not orphans
    assert trip.entry_venue == "webull"
    assert trip.exit_venue == "webull"
    assert trip.venue == "webull"
    assert trip.as_row()["venue"] == "webull"


def test_a_round_trip_opened_and_closed_at_different_venues_reads_as_one(tmp_path):
    """Tiers are never blended, and neither are venues.

    It should not happen -- the bot opens and closes at whichever venue it is
    configured for -- but if it ever does, naming one of the two is a false
    statement about the other half of the trade.
    """
    conn = _ledger(tmp_path)
    occ = "TSLA260918C00380000"
    assert record_order(conn, _order("simulator", key="in", occ=occ))
    sell = PlacedOrder(
        order_id="webull-out", idempotency_key="out",
        status=OrderStatus.FILLED, intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull",
    )
    assert record_order(conn, sell)

    (trip,), _orphans = load_round_trips(conn)
    assert trip.venue == "simulator->webull"


def test_a_ledger_written_before_the_column_existed_reads_as_empty(tmp_path):
    """A missing column must not take every fill down with it.

    `load_fills` and `load_round_trips` catch `sqlite3.Error` and return `[]`,
    so selecting a column an archived ledger does not have would report a book
    of thousands of fills as a flat account -- silently, because a bookkeeping
    failure is logged and the cycle continues.
    """
    conn = _ledger(tmp_path)
    occ = "TSLA260918C00380000"
    assert record_order(conn, _order("webull", key="in", occ=occ))
    assert record_order(conn, PlacedOrder(
        order_id="webull-out", idempotency_key="out", status=OrderStatus.FILLED,
        intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull"))
    conn.execute("ALTER TABLE fill DROP COLUMN venue")

    fills = load_fills(conn)
    assert len(fills) == 2, "the whole ledger vanished with one missing column"
    assert all(f.venue == VENUE_UNKNOWN for _o, _k, f in fills)
    trips, orphans = load_round_trips(conn)
    assert len(trips) == 1 and not orphans
    assert trips[0].venue is None, "an absent column is unknown, not a venue"


# -------------------------------------------------------------- the portfolio
def test_a_position_does_not_say_which_venue_opened_it():
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.0,
                       fees=0.05, filled_at=NOW, venue="webull"), fill_key="a")
    (pos,) = pf.open_positions
    assert pos.venue == "webull"


def test_a_position_whose_fills_disagree_on_venue_picks_one_in_silence():
    """Two venues in one position is a real disagreement, not a tie to break.

    This used to record `"simulator+webull"` and log at ERROR, on the theory
    that naming both was more honest than choosing one. It was more honest and
    it was not enough: the label only ever described the contradiction, and it
    was only ever built on the branch that *adds* to a position -- so the
    branch that *closes* one compared nothing at all, and on 2026-09-22 the
    in-process simulator closed three positions held at Webull and the book
    recorded the closes under `venue="webull"`. The fill is now refused, and
    :class:`VenueMismatch` says so with both venues in it. See
    ``test_the_simulator_sold_three_positions_the_venue_was_holding``.
    """
    pf = Portfolio(starting_cash=5000.0)
    occ = "TSLA260918C00380000"
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.05,
                       filled_at=NOW, venue="simulator"), fill_key="a")
    with pytest.raises(VenueMismatch) as caught:
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.2, fees=0.05,
                           filled_at=NOW, venue="webull"), fill_key="b")

    assert caught.value.held_at == "simulator"
    assert caught.value.fill_venue == "webull"
    (pos,) = pf.open_positions
    assert pos.venue == "simulator", "the label named both instead of refusing"
    assert pos.quantity == 1 and pos.avg_cost == 1.0


def test_a_reopened_position_keeps_the_closed_positions_venue():
    """A position closed and opened again is a new position, wherever it opened."""
    pf = Portfolio(starting_cash=5000.0)
    occ = "TSLA260918C00380000"
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.05,
                       filled_at=NOW, venue="simulator"), fill_key="a")
    pf.apply_fill(Fill(occ_symbol=occ, quantity=-1, price=1.5, fees=0.05,
                       filled_at=NOW, venue="simulator"), fill_key="b")
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.6, fees=0.05,
                       filled_at=NOW, venue="webull"), fill_key="c")
    assert pf.positions[occ].venue == "webull"


# ------------------------------------------------------------------ the log
def test_the_cycle_summary_says_how_many_orders_but_not_where():
    """A trade appears in the log exactly once, as `ORDERS 2`.

    No symbol, no price, and -- once a second venue exists -- no way to tell
    from the log which one took the order.
    """
    r = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True,
                    orders=[_order("webull", key="a"), _order("webull", key="b")])
    assert "ORDERS 2 @webull" in r.summary()


def test_a_cycle_that_traded_at_two_venues_reports_only_one_of_them():
    r = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True,
                    orders=[_order("webull", key="a"),
                            _order("simulator", key="b")])
    assert "ORDERS 2 @simulator+webull" in r.summary()


def test_the_exit_line_never_reaches_the_log_and_never_names_the_venue(caplog):
    """`_log_exit` built a sentence that went into a list nothing read.

    `CycleResult.exits` is used for a count in the summary and for nothing
    else: the rule that fired, the numbers it fired on and the outcome were
    assembled every time an exit was considered and then discarded. The string
    is the only per-position record the engine writes, so it goes to the log,
    and it names the venue the position is held at.
    """
    closed: list[str] = []
    pos = Portfolio(starting_cash=1000.0)
    pos.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.0,
                        fees=0.05, filled_at=NOW, venue="webull"), fill_key="a")
    (position,) = pos.open_positions

    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        Engine._log_exit(closed, position, None, "dry run")

    assert closed and "@webull" in closed[0]
    assert any("@webull" in r.getMessage() for r in caplog.records), \
        "the exit line still reaches nobody"


def test_an_exit_on_a_position_of_unknown_venue_is_stamped_simulator():
    """A position replayed off a pre-venue ledger knows no venue.

    "simulator" would be a positive claim about a fill nobody recorded one for.
    """
    closed: list[str] = []
    Engine._log_exit(closed, Position(occ_symbol="TSLA260918C00380000",
                                      quantity=1), None, "dry run")
    assert f"@{VENUE_UNKNOWN}" in closed[0]


# ------------------------------------------------------------------- the page
@pytest.fixture()
def venue_client(tmp_path, snapshot):
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    conn = _ledger(tmp_path)
    occ = "TSLA260918C00380000"
    record_order(conn, _order("webull", key="in", occ=occ))
    record_order(conn, PlacedOrder(
        order_id="webull-out", idempotency_key="out", status=OrderStatus.FILLED,
        intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull"))

    pf = rebuild_portfolio(conn, 5000.0)
    # One still open, so `/api/positions` has a row.
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00385000", quantity=1, price=1.0,
                       fees=0.05, filled_at=NOW, venue="webull"), fill_key="z")
    state = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "max_chain_staleness_s": 1200},
        portfolio=pf, snapshot=snapshot, conn=conn)
    return TestClient(create_app(state))


def test_the_positions_endpoint_cannot_say_which_venue_holds_a_position(
        venue_client):
    rows = venue_client.get("/api/positions").json()
    assert rows and all("venue" in r for r in rows)
    assert rows[0]["venue"] == "webull"


def test_the_trades_endpoint_cannot_say_which_venue_executed_a_trade(
        venue_client):
    body = venue_client.get("/api/trades").json()
    assert body["trades"] and body["trades"][0]["venue"] == "webull"


def test_the_closed_endpoint_cannot_say_which_venue_executed_a_trade(
        venue_client):
    rows = venue_client.get("/api/closed").json()
    assert rows and rows[0]["venue"] == "webull"


def test_the_page_serves_a_venue_it_never_renders():
    """A served field with no reader is a fact nobody can see.

    The house rule is enumerated in `test_dashboard_render.py` for endpoints;
    it holds for the field the operator actually asked for.
    """
    import pathlib

    import tbot.web.api as api_mod

    html = (pathlib.Path(api_mod.__file__).parent / "static"
            / "index.html").read_text()
    assert "p.venue" in html, "the positions panel never reads the venue"
    assert "t.venue" in html, "the trades panel never reads the venue"
    # Every server-authored string is escaped before it reaches innerHTML.
    assert "esc(p.venue" in html and "esc(t.venue" in html


# ------------------------------------------------ one connection, two threads
def test_a_concurrent_reader_tore_a_pragma_row_and_returned_500(tmp_path):
    """`/api/trades` returned 500 at 10:44 on 2026-09-14, a second after it was fine.

    `IndexError: tuple index out of range` from `has_column`, raised through
    `load_round_trips` and out of the handler. `connect` opens with
    `check_same_thread=False` so the trading loop and a web request share one
    connection object, and `any(... for r in conn.execute(...))` held that
    cursor open across the reader's own work. A statement arriving from the
    other thread mid-iteration yielded a short row.

    WAL lets the readers overlap. One cursor may not straddle them, and the
    fix is `write_lock()` held across the whole `execute(...).fetchall()`.

    The first version of this test proved that by hammering a real
    connection with 4 threads for 400 iterations and hoping the race landed
    inside the window. It didn't reliably: it failed once in a full-suite
    gate run (WB-2 merge, 18:23 ET 2026-09-24) but passed 11/11 alone and
    6/6 as a file on the identical code (BLIND-RUN-REST3, SIDE-flaky-venue-
    identity). Confirmed again here: with the lock removed from `has_column`
    -- the exact defect this test exists to catch -- the old version passed
    8/8 local runs in a row. A test that mostly passes with its own defect
    reinstated is a coin flip, not a guard.

    This version does not wait for luck. A connection stand-in pauses
    `has_column` *between* the real `execute()` call and the `fetchall()`
    that drains it -- exactly the window the 2026-09-14 crash needed another
    thread's statement to land in -- and while it is paused, a second thread
    asks `write_lock()` for a non-blocking acquire. Fixed code is holding
    that lock for the entire pause, so the acquire fails every run, with no
    race to win. Delete the `with write_lock():` around the PRAGMA and the
    acquire succeeds every run instead: the mutation is caught deterministically,
    not occasionally.
    """
    import threading

    from tbot.storage.db import connect, has_column, migrate, write_lock

    conn = connect(tmp_path / "torn.sqlite3")
    migrate(conn)

    entered_pragma = threading.Event()
    release_pragma = threading.Event()

    class _PausesMidStatement:
        """Delegates to the real connection but blocks after `execute()`.

        Stands in for the other thread's statement landing while `has_column`'s
        cursor is still open -- the ordering `test_a_short_pragma_row_is_not_a_
        crash` shows is survivable once it happens, and this test shows must not
        happen at all while `write_lock()` is honoured.
        """

        def execute(self, sql):
            cursor = conn.execute(sql)
            if "table_info" in sql:
                entered_pragma.set()
                release_pragma.wait(timeout=5)
            return cursor

    result: dict[str, bool] = {}

    def reader():
        result["answer"] = has_column(_PausesMidStatement(), "fill", "venue")

    thread = threading.Thread(target=reader)
    thread.start()
    assert entered_pragma.wait(timeout=5), "has_column never reached the PRAGMA"

    # has_column is paused mid-statement right now. A non-blocking acquire
    # from this (different) thread answers, with no timing to get lucky on,
    # whether write_lock() is held for that whole window.
    lock_was_free = write_lock().acquire(blocking=False)
    if lock_was_free:
        write_lock().release()
    release_pragma.set()
    thread.join(timeout=5)

    assert not lock_was_free, (
        "has_column ran its PRAGMA execute()+fetchall() without holding "
        "write_lock() for the whole window -- a second thread's statement "
        "can land in the gap and tear the row, the exact 500 from 2026-09-14")
    assert result.get("answer") is True, "the column is there; the reader must say so"


def test_a_short_pragma_row_is_not_a_crash(tmp_path):
    """The row that actually arrived had fewer than two columns.

    Guarding the length rather than the exception keeps the answer honest: a
    row that cannot name a column has not named this one.
    """
    import sqlite3

    from tbot.storage.db import has_column

    class _Short:
        def execute(self, _sql):
            class _C:
                def fetchall(self):
                    return [(), ("x",), ("0", "venue")]
            return _C()

    assert has_column(_Short(), "fill", "venue") is True

    class _Broken:
        def execute(self, _sql):
            raise sqlite3.OperationalError("no such table")

    assert has_column(_Broken(), "fill", "venue") is False, \
        "an unreadable schema answers 'not safe to select', never a crash"
