"""One give-back record and one trend record for EACH open ``long_term`` lot (feature F7, D1;
24 Nov 2026, the brief ``docs/audit/research/long-term-shadow-one-record-per-lot-2026-11-24.md``).

The mistake these tests are named after. ``Engine._run_exits`` loops over every open position and
computes a real give-back reading and a real trend verdict for each ``long_term`` lot, but kept them
in ONE slot each, so the second lot of the loop overwrote the first in the same cycle and the
application wrote one row a cycle. On the ledger copy of 23 Nov 2026 the first of two lots open
together (``TSLA261211C00420000``, paid 7.25) had a give-back row that said ``peak_bid`` 7.00 and
``armed`` 0, while its own recorded bids had reached 8.00 (+$75, far past the $5 gate): it should have
read ARMED. Five of 26 lots had a row that stopped 32 to 2,552 minutes before the lot's last snapshot;
three of them were recorded as "never armed, never fired" when the replay of the rung armed and fired.

Record only. Nothing here may reach an order: ``test_the_shadow_record_changed_an_exit_decision``
runs the engine with the two shadows on and off over the same two lots and requires the same orders,
the same exit snapshots and the same exit look, and the AST test requires that nothing in
``engine.py`` READS the two slots except their two accessors.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import types
from pathlib import Path

import pytest

import tbot.app as app_module
from tbot.app import Application
from tbot.paper_trading.learning.long_term_giveback_shadow import giveback_shadow_rows
from tbot.paper_trading.learning.long_term_trend_shadow import trend_shadow_rows
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules, GivebackReading, TrendVerdict
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tests.test_engine_long_term_exit_snapshot import (
    OPEN,
    _falling_chart,
    bought,
    engine_for,
    snapshot_of,
)
from tests.test_risk_rules import quote

OCC_A = "TSLA261211C00420000"          # the 23 Nov lot 2 (paid 7.25)
OCC_B = "TSLA261211C00415000"          # the 23 Nov lot 3 (paid 8.60), opened after A
EXPIRY = dt.date(2026, 12, 11)
GIVEBACK = ExitRules(giveback_enabled=True, giveback_gate_dollars=5.0, giveback_fraction=0.25)
SHADOWS_ON = ExitRules(giveback_enabled=True, giveback_gate_dollars=5.0, giveback_fraction=0.25,
                       trend_mode="shadow")
SHADOWS_OFF = ExitRules(giveback_enabled=False, trend_mode="off")


@pytest.fixture(autouse=True)
def _fresh_fault_table(monkeypatch):
    """The fault table is process state: every test starts and ends with it empty, and the hour that the
    re-log rule waits is a clock a test moves by hand."""
    app_module._LONG_TERM_SHADOW_FAULTS.clear()
    clock = {"now": 1000.0}
    monkeypatch.setattr(app_module, "_shadow_fault_now", lambda: clock["now"])
    yield clock
    app_module._LONG_TERM_SHADOW_FAULTS.clear()


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _q(occ: str, strike: float, bid: float):
    return quote(occ_symbol=occ, expiry=EXPIRY, strike=strike, bid=bid, ask=round(bid + 0.10, 2),
                 last=bid + 0.05, delta=0.35, open_interest=500)


def _two_lots(*, bid_a: float = 10.00, bid_b: float = 10.00, rules: ExitRules = SHADOWS_ON,
              at: dt.datetime = OPEN, paid_a: float = 9.00, paid_b: float = 8.50,
              book_b_first: bool = False, **kw):
    """Two ``long_term`` lots held at once, and an engine over them. A is the older lot; the loop visits
    A first unless ``book_b_first`` puts B's fill into the book first."""
    pf = Portfolio(starting_cash=5000.0)
    opened_a = at - dt.timedelta(days=5)
    opened_b = at - dt.timedelta(days=4)
    for occ, paid, opened in ([(OCC_B, paid_b, opened_b), (OCC_A, paid_a, opened_a)] if book_b_first
                              else [(OCC_A, paid_a, opened_a), (OCC_B, paid_b, opened_b)]):
        bought(pf, occ, paid, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened_a.date(), occ=OCC_A, filled_at=opened_a, side="call", qty=1)
    ltlog.note_entry(opened_b.date(), occ=OCC_B, filled_at=opened_b, side="call", qty=1)
    snap = snapshot_of(_q(OCC_A, 420.0, bid_a), _q(OCC_B, 415.0, bid_b), at=at)
    eng = engine_for(
        pf, snap, now=at, marks=lambda: {OCC_A: bid_a + 0.05, OCC_B: bid_b + 0.05},
        long_term_lot=lambda pos: ltlog.lot_side(pos) is not None, exit_rules=rules,
        fetch_bars=lambda _now: _falling_chart(), process_started_at=opened_a, **kw)
    return eng, pf, opened_a, opened_b


def _fake_app(conn, engine):
    return types.SimpleNamespace(conn=conn, engine=engine)


# ------------------------------------------------------------------ the engine keeps every lot
def test_a_second_long_term_lot_overwrote_the_first_ones_giveback_record():
    eng, _pf, opened_a, opened_b = _two_lots()
    eng.tick(OPEN)
    shadows = eng.long_term_giveback_shadows()
    assert [s["occ_symbol"] for s in shadows] == [OCC_A, OCC_B], (
        "one give-back record per open long_term lot, oldest lot first")
    assert [s["opened_at"] for s in shadows] == [opened_a, opened_b]
    assert [s["price_paid"] for s in shadows] == [9.00, 8.50]
    for shadow in shadows:
        assert isinstance(shadow["reading"], GivebackReading)
        assert shadow["reading"].eligible, "a lot opened after the process start is eligible"


def test_a_second_long_term_lot_overwrote_the_first_ones_trend_record():
    eng, _pf, opened_a, opened_b = _two_lots()
    eng.tick(OPEN)
    shadows = eng.long_term_trend_shadows()
    assert [s["occ_symbol"] for s in shadows] == [OCC_A, OCC_B]
    assert [s["opened_at"] for s in shadows] == [opened_a, opened_b]
    for shadow in shadows:
        assert isinstance(shadow["verdict"], TrendVerdict)
        assert shadow["verdict"].fired is True, "the falling chart is an adverse edge for a call"


def test_the_accessors_returned_the_lots_in_loop_order_not_oldest_first():
    eng, _pf, opened_a, opened_b = _two_lots(book_b_first=True)
    eng.tick(OPEN)
    assert [s["opened_at"] for s in eng.long_term_giveback_shadows()] == [opened_a, opened_b]
    assert [s["opened_at"] for s in eng.long_term_trend_shadows()] == [opened_a, opened_b]
    assert [k[1] for k in eng._long_term_giveback_shadow] == [OCC_B, OCC_A], "the loop really visited B first"


def test_the_accessors_return_copies_so_a_reader_cannot_change_what_the_engine_kept():
    eng, *_ = _two_lots()
    eng.tick(OPEN)
    for accessor in (eng.long_term_giveback_shadows, eng.long_term_trend_shadows):
        first = accessor()
        first[0]["occ_symbol"] = "CHANGED"
        first.clear()
        assert [s["occ_symbol"] for s in accessor()] == [OCC_A, OCC_B]


def test_one_slot_per_lot_is_keyed_by_venue_contract_and_fill_time():
    """The key is the one the rung's own memory uses (``_giveback_states``): venue, contract, opened_at.
    A contract bought again after a full close is a NEW lot with a new ``opened_at`` and a new key."""
    eng, _pf, opened_a, opened_b = _two_lots()
    eng.tick(OPEN)
    venues = {s["venue"] for s in eng.long_term_giveback_shadows()}
    assert len(venues) == 1
    (venue,) = venues
    assert set(eng._long_term_giveback_shadow) == {(venue, OCC_A, opened_a), (venue, OCC_B, opened_b)}
    assert set(eng._long_term_trend_shadow) == {(venue, OCC_A, opened_a), (venue, OCC_B, opened_b)}


def test_the_slots_are_empty_on_a_cycle_with_no_long_term_lot():
    pf = Portfolio(starting_cash=5000.0)
    eng = engine_for(pf, snapshot_of(_q(OCC_A, 420.0, 10.0)), marks=lambda: {})
    eng.tick(OPEN)
    assert eng.long_term_giveback_shadows() == []
    assert eng.long_term_trend_shadows() == []


def test_a_cycle_where_run_exits_is_skipped_kept_no_stale_lot_records():
    eng, *_ = _two_lots()
    eng.tick(OPEN)
    assert len(eng.long_term_giveback_shadows()) == 2 and len(eng.long_term_trend_shadows()) == 2
    eng.tick(OPEN.replace(hour=21, minute=0))               # after the close: `_run_exits` does not run
    assert eng.long_term_giveback_shadows() == []
    assert eng.long_term_trend_shadows() == []


# --------------------------------------------------------------- the application writes every lot
def test_the_first_lots_peak_was_lost_when_the_second_lot_opened(ledger):
    """The 23 Nov numbers. Cycle 1: lot A alone, bid 7.00 (paid 7.25): not armed, peak 7.00. Cycle 2: lot B
    is bought; A's bid reaches 8.00, +$75 over what was paid, past the $5 gate: A is ARMED with peak 8.00.
    With one slot, B (the last of the loop) overwrote A's reading and A's row stayed at 'not armed, peak 7.00'."""
    t1 = OPEN
    t2 = OPEN + dt.timedelta(minutes=1)
    opened_a = t1 - dt.timedelta(minutes=10)
    pf = Portfolio(starting_cash=5000.0)
    bought(pf, OCC_A, 7.25, opened_a)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened_a.date(), occ=OCC_A, filled_at=opened_a, side="call", qty=1)
    book = {"snap": snapshot_of(_q(OCC_A, 420.0, 7.00), at=t1), "marks": {OCC_A: 7.05}}
    eng = engine_for(pf, book["snap"], now=t1, marks=lambda: book["marks"],
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=GIVEBACK, process_started_at=opened_a)
    eng.fetch_chain = lambda _now: book["snap"]
    app = _fake_app(ledger, eng)

    eng.tick(t1)
    Application._record_long_term_giveback_shadow(app, t1)
    [row] = giveback_shadow_rows(ledger)
    assert row["occ_symbol"] == OCC_A and row["armed"] == 0 and row["peak_bid"] == 7.00

    opened_b = t2 - dt.timedelta(seconds=30)
    bought(pf, OCC_B, 8.60, opened_b)
    ltlog.note_entry(opened_b.date(), occ=OCC_B, filled_at=opened_b, side="call", qty=1)
    book["snap"] = snapshot_of(_q(OCC_A, 420.0, 8.00), _q(OCC_B, 415.0, 8.60), at=t2)
    book["marks"] = {OCC_A: 8.05, OCC_B: 8.65}
    eng.tick(t2)
    Application._record_long_term_giveback_shadow(app, t2)

    rows = {r["occ_symbol"]: r for r in giveback_shadow_rows(ledger)}
    assert set(rows) == {OCC_A, OCC_B}, "both open lots have a row"
    assert rows[OCC_A]["peak_bid"] == 8.00, "A's peak follows its own bids, not the last lot's"
    assert rows[OCC_A]["armed"] == 1, "+$75 over the price paid is past the $5 gate"
    assert rows[OCC_A]["last_seen_at"] == t2.isoformat()
    assert rows[OCC_B]["peak_bid"] == 8.60 and rows[OCC_B]["armed"] == 0


def test_every_open_lot_gets_its_own_row_in_both_tables(ledger):
    eng, *_ = _two_lots()
    eng.tick(OPEN)
    app = _fake_app(ledger, eng)
    Application._record_long_term_giveback_shadow(app, OPEN)
    Application._record_long_term_trend_shadow(app, OPEN)
    assert sorted(r["occ_symbol"] for r in giveback_shadow_rows(ledger)) == sorted([OCC_A, OCC_B])
    assert sorted(r["occ_symbol"] for r in trend_shadow_rows(ledger)) == sorted([OCC_A, OCC_B])
    for row in trend_shadow_rows(ledger):
        assert row["last_seen_at"] == OPEN.isoformat()
        assert row["last_fired"] == 1


def test_the_two_lots_of_one_contract_after_a_re_buy_kept_two_rows(ledger):
    """Same contract, two ``opened_at`` (never open at once; a re-buy after a full close is a new lot).
    The table's key is ``(occ_symbol, opened_at)``: two lots, two rows, and the first one is not
    overwritten by the second."""
    first_open = dt.datetime(2026, 11, 23, 15, 4, tzinfo=dt.UTC)
    second_open = dt.datetime(2026, 11, 23, 17, 30, tzinfo=dt.UTC)
    reading = GivebackReading(fired=False, bid=8.00, previous_bid=7.90, peak_bid=8.00,
                              armed=True, eligible=True, why="", sell_at=None)
    snapshots = [
        {"occ_symbol": OCC_A, "opened_at": first_open, "venue": "webull", "price_paid": 7.25,
         "quantity": 1, "reading": reading},
        {"occ_symbol": OCC_A, "opened_at": second_open, "venue": "webull", "price_paid": 7.90,
         "quantity": 1, "reading": reading},
    ]
    eng = types.SimpleNamespace(long_term_giveback_shadows=lambda: snapshots)
    Application._record_long_term_giveback_shadow(_fake_app(ledger, eng), second_open)
    rows = giveback_shadow_rows(ledger)
    assert len(rows) == 2
    assert {r["opened_at"] for r in rows} == {first_open.isoformat(), second_open.isoformat()}
    assert {r["price_paid"] for r in rows} == {7.25, 7.90}


def _bad_then_good_snapshots(*, kind: str):
    opened = dt.datetime(2026, 11, 23, 15, 4, tzinfo=dt.UTC)
    reading = GivebackReading(fired=False, bid=8.00, previous_bid=7.90, peak_bid=8.00,
                              armed=True, eligible=True, why="", sell_at=None)
    verdict = TrendVerdict(False, reason="no adverse edge yet")
    good = {"occ_symbol": OCC_B, "opened_at": opened + dt.timedelta(minutes=7), "venue": "webull",
            "price_paid": 8.60, "quantity": 1, "reading": reading, "verdict": verdict,
            "sellable": 8.00, "fresh_bid": 8.00, "quote_age_s": 4.0}
    naive = dict(good, occ_symbol=OCC_A, opened_at=opened.replace(tzinfo=None))     # the recorder refuses it
    missing = {k: v for k, v in good.items() if k != "price_paid"} | {"occ_symbol": OCC_A}
    return [naive if kind == "naive" else missing, good], good


@pytest.mark.parametrize("kind", ["naive", "missing"])
def test_one_lots_failed_record_skipped_the_other_lots_record(ledger, kind):
    snapshots, _good = _bad_then_good_snapshots(kind=kind)
    eng = types.SimpleNamespace(long_term_giveback_shadows=lambda: snapshots,
                                long_term_trend_shadows=lambda: snapshots)
    app = _fake_app(ledger, eng)
    Application._record_long_term_giveback_shadow(app, OPEN)       # must not raise
    Application._record_long_term_trend_shadow(app, OPEN)          # must not raise
    assert [r["occ_symbol"] for r in giveback_shadow_rows(ledger)] == [OCC_B]
    assert [r["occ_symbol"] for r in trend_shadow_rows(ledger)] == [OCC_B]


def test_a_persistent_per_lot_fault_was_logged_every_cycle(ledger, caplog):
    """One traceback per cause per process, not one per lot per cycle (the idiom of ``learning.shadow``)."""
    app_module._LONG_TERM_SHADOW_FAULTS.clear()
    snapshots, _good = _bad_then_good_snapshots(kind="naive")
    eng = types.SimpleNamespace(long_term_giveback_shadows=lambda: snapshots)
    app = _fake_app(ledger, eng)
    with caplog.at_level(logging.DEBUG, logger=app_module.log.name):
        for minute in range(3):
            Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=minute))
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING
                and "long_term" in r.getMessage() and "shadow" in r.getMessage()]
    assert len(warnings) == 1, "the same cause is warned about once, then logged at DEBUG"
    assert warnings[0].exc_info is not None


def _failing_recorder(monkeypatch, messages):
    """The give-back recorder, made to raise ``sqlite3.OperationalError`` with each message in turn (the last
    one forever)."""
    import sqlite3
    queue = list(messages)

    def boom(*_args, **_kwargs):
        raise sqlite3.OperationalError(queue.pop(0) if len(queue) > 1 else queue[0])

    monkeypatch.setattr(app_module, "record_giveback_shadow_reading", boom)


def _one_lot_engine():
    _snapshots, good = _bad_then_good_snapshots(kind="naive")
    return types.SimpleNamespace(long_term_giveback_shadows=lambda: [good])


def test_a_dead_table_was_hidden_behind_a_transient_fault_of_the_same_class(ledger, caplog, monkeypatch):
    """First "database is locked" (a passing fault), then "no such table" (the evidence table is gone): the same
    exception class, two different causes. The second must warn: it is not the first one again."""
    _failing_recorder(monkeypatch, ["database is locked", "no such table: long_term_giveback_shadow"])
    app = _fake_app(ledger, _one_lot_engine())
    with caplog.at_level(logging.DEBUG, logger=app_module.log.name):
        for minute in range(3):
            Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=minute))
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 2, warned
    assert "database is locked" in warned[0] and "no such table" in warned[1]


def test_a_repeated_fault_was_never_logged_again_after_the_first_line(ledger, caplog, monkeypatch, _fresh_fault_table):
    """A fault that stays: one WARNING with the traceback, DEBUG for the rest of the hour, then ONE more WARNING that
    says how many lot records and cycles failed since the last line. Never silent for ever (it was, at DEBUG)."""
    clock = _fresh_fault_table
    _failing_recorder(monkeypatch, ["no such table: long_term_giveback_shadow"])
    good = _one_lot_engine().long_term_giveback_shadows()[0]
    two_lots = [good, dict(good, occ_symbol=OCC_A)]            # cycle 0: the first line; its twin is already a repeat
    app = _fake_app(ledger, types.SimpleNamespace(long_term_giveback_shadows=lambda: two_lots))
    with caplog.at_level(logging.DEBUG, logger=app_module.log.name):
        for minute in range(3):                                   # 3 cycles, 2 lots each, inside the hour
            clock["now"] = 1000.0 + 60.0 * minute
            Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=minute))
        inside = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(inside) == 1 and inside[0].exc_info is not None
        clock["now"] = 1000.0 + 3600.0                            # an hour after the first line
        Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=3))
    warned = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 2, "the hour is over: the fault is said again"
    again = warned[1].getMessage()
    assert "still failing" in again
    # since the first line: 1 more lot in cycle 1, 2 in cycle 2, 2 in cycle 3, and the one that triggered this line
    assert "6 lot record(s)" in again and "3 cycle(s)" in again, again
    # and the count starts over: the next minute is quiet again ...
    clock["now"] = 1000.0 + 3600.0 + 60.0
    with caplog.at_level(logging.DEBUG, logger=app_module.log.name):
        Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=4))
        assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2
        # ... and an hour after the second line the third one counts only what failed since the second:
        # 1 lot of cycle 3 (the twin of the one that triggered line 2), 2 in cycle 4, 1 that triggers line 3
        clock["now"] = 1000.0 + 7200.0
        Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=5))
    third = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING][2]
    assert "4 lot record(s) over 2 cycle(s)" in third, third


def test_a_message_that_changed_every_cycle_grew_the_fault_table_without_bound(ledger, monkeypatch):
    """A cause key that includes the message must still be bounded: 300 different messages leave a small table."""
    import sqlite3
    counter = {"n": 0}

    def boom(*_args, **_kwargs):
        counter["n"] += 1
        raise sqlite3.OperationalError(f"row {counter['n']} refused")

    monkeypatch.setattr(app_module, "record_giveback_shadow_reading", boom)
    app = _fake_app(ledger, _one_lot_engine())
    for minute in range(300):
        Application._record_long_term_giveback_shadow(app, OPEN + dt.timedelta(minutes=minute))
    assert len(app_module._LONG_TERM_SHADOW_FAULTS) <= app_module._SHADOW_FAULT_KEYS_MAX + 2


def test_no_connection_yet_is_still_a_no_op_for_both_recorders():
    def _must_not_read():
        pytest.fail("must not be read with no connection")
    eng = types.SimpleNamespace(long_term_giveback_shadows=_must_not_read,
                                long_term_trend_shadows=_must_not_read)
    app = types.SimpleNamespace(conn=None, engine=eng)
    Application._record_long_term_giveback_shadow(app, OPEN)
    Application._record_long_term_trend_shadow(app, OPEN)


# ------------------------------------------------------------- nothing reads the record back
def test_the_shadow_record_changed_an_exit_decision():
    """A target sale fires on lot A (bid +15.6% over cost) and the same-day sale on lot B. The orders, the exit look, the exit snapshots
    and the cycle's findings are the same with the two shadows on as with both off: the record is a side
    product of a decision already made."""
    def run(rules: ExitRules):
        eng, _pf, *_ = _two_lots(bid_a=10.40, bid_b=8.60, rules=rules)
        result = eng.tick(OPEN)
        sent = sorted((leg.quote.occ_symbol, leg.side.value, o.intent.limit_price)
                      for o in eng.broker.reconcile() for leg in o.intent.legs)
        return (sent, sorted(result.exits), dict(eng.last_exit_look),
                eng.long_term_exit_snapshots(), sorted(result.errors))

    on, off = run(SHADOWS_ON), run(SHADOWS_OFF)
    assert len(on[0]) == 2 and len(on[1]) == 2, "the scenario must really sell: the target on lot A, the same-day sale on B"
    assert on == off


# ----------------------------------------------------------------------------- structural guard
_ENGINE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "engine.py"
_SLOTS = {"_long_term_giveback_shadow", "_long_term_trend_shadow"}
_READERS = {"long_term_giveback_shadows", "long_term_trend_shadows"}


def test_nothing_in_the_engine_reads_the_shadow_slots_but_their_two_accessors():
    tree = ast.parse(_ENGINE.read_text())
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def enclosing_function(node: ast.AST) -> str | None:
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None

    reads = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _SLOTS and isinstance(node.value, ast.Name) \
                and node.value.id == "self":
            parent = parents[node]
            stored = isinstance(node.ctx, ast.Store)          # `self._x = {...}`
            subscript_store = (isinstance(parent, ast.Subscript) and parent.value is node
                               and isinstance(parent.ctx, ast.Store))        # `self._x[key] = {...}`
            if not (stored or subscript_store) and enclosing_function(node) not in _READERS:
                reads.append((node.attr, node.lineno, enclosing_function(node)))
    assert reads == [], f"the shadow slots are read outside their accessors: {reads}"
    # and the accessors exist, are the only readers, and are not the old singular names
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert names >= _READERS
    assert not ({"long_term_giveback_shadow", "long_term_trend_shadow"} & names), (
        "the singular accessors were deleted: a changed return type under an old name hides the change")
