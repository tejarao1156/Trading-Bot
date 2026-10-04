"""Replay equals live: the capital ledger across a restart (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` sections 4.1 and 4.3 and the red
team's blocking finding. The running bot applies a recorded event on its next
cycle; a restart rebuilds the book by replaying the table beside the fills. The
two must give one book, a row must be applied exactly once whichever path saw it
first, and a bad row must never stop the bot booting.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import logging
import sqlite3
import sys

import pytest

import tbot.app as app_mod
from tbot.broker.base import Fill
from tbot.risk.portfolio import (
    CapitalEventRefused,
    Portfolio,
    VenueMismatch,
    is_positively_simulated,
)
from tbot.storage.capital import (
    capital_basis_mismatch,
    load_capital_events,
    record_capital_events,
)
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tests._capital_support import (
    MONDAY_MIDDAY,
    SUNDAY_NOON,
    CapitalTableLock,
    applied,
    fixture_fill_rows,
    open_lockable_ledger,
    raw_insert,
    stored_event,
    tbot_logs,
)

PICKUP_AT = dt.datetime(2026, 10, 4, 17, 0, tzinfo=dt.UTC)       # a Sunday: the market is shut


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _quiet_app(tmp_path, **env):
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **env})
    app.engine.fetch_chain = lambda now: None
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {}
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    return app


def _mandate_lines(caplog):
    return [r for r in caplog.records if r.getMessage().startswith("mandate:")]


# ----------------------------------------------------- exactly once, either path
def test_a_deposit_was_applied_twice_across_a_restart(tmp_path):
    """The restart replays the row; the live pickup then sees its key and does nothing."""
    pf = Portfolio(starting_cash=1000.0)
    ev = applied("deposit", 13582, recorded_at=SUNDAY_NOON)
    assert pf.apply_capital_event(ev) is True
    assert pf.apply_capital_event(ev) is False, "the applied-key check is gone"
    assert pf.cash == pytest.approx(1135.82)
    assert pf.float_amount == pytest.approx(1135.82)

    app = _quiet_app(tmp_path)
    try:
        record_capital_events(app.conn, [stored_event(kind="deposit", cents=13582,
                                                      recorded_at=SUNDAY_NOON)])
        app._apply_capital_events(PICKUP_AT)                      # the bot sees it live
        assert app.engine.portfolio.cash == pytest.approx(1135.82)
        # ... a restart replays the very same table onto a fresh book ...
        restarted = rebuild_portfolio(app.conn, 1000.0)
        assert restarted.cash == pytest.approx(1135.82)
        # ... and the NEW process's first pickup finds the row already in its book.
        app.engine.portfolio = restarted
        app._apply_capital_events(PICKUP_AT)
        app._apply_capital_events(PICKUP_AT)
        assert restarted.cash == pytest.approx(1135.82), "the deposit was added a second time"
        assert restarted.float_amount == pytest.approx(1135.82)
        assert len(restarted.book.capital) == 1
    finally:
        app.close()


def _counted(rows):
    return [r for r in rows if not is_positively_simulated(r[2].venue)]


def _final_book(rows, placed):
    """Replay the counted fills, applying each ``(position, event)`` before that fill."""
    pf = Portfolio(starting_cash=1000.0, real_desk=True)
    todo = sorted(placed, key=lambda pe: pe[0])
    i = 0
    for pos, (_o, key, fill) in enumerate(rows):
        while i < len(todo) and todo[i][0] <= pos:
            pf.apply_capital_event(todo[i][1])
            i += 1
        with contextlib.suppress(VenueMismatch):
            pf.apply_fill(fill, fill_key=key)
    while i < len(todo):
        pf.apply_capital_event(todo[i][1])
        i += 1
    return pf


def _signature(pf):
    return (round(pf.cash, 9), round(pf.reserve, 9), round(pf.float_amount, 9),
            round(pf.realised_pnl, 9))


def test_a_capital_event_moved_the_book_differently_in_replay_than_live():
    """Every insertion position of the 88 counted fills gives ONE final book.

    The live bot applies an event at pickup and a restart applies it at
    ``recorded_at``; a fill discovered late can even sit on the other side of an
    event. That is only harmless because all three kinds commute with fills under
    the sweep (a deposit shifts equity and float by the same amount, and a
    release lowers ``reserve`` and ``equity - float`` together). Measured on the
    recorded ledger: 89 positions, one distinct final.
    """
    rows = _counted(fixture_fill_rows())
    assert len(rows) == 88
    dep = applied("deposit", 13582, recorded_at=SUNDAY_NOON)
    wd = applied("withdrawal", 5000, recorded_at=SUNDAY_NOON)
    rel = applied("reserve_release", 17511, recorded_at=SUNDAY_NOON)

    finals = {}
    for at in range(len(rows) + 1):
        finals[("dep", at)] = _signature(_final_book(rows, [(at, dep)]))
        finals[("wd+dep", at)] = _signature(_final_book(rows, [(at, wd), (at, dep)]))
        finals[("dep+release-at-end", at)] = _signature(
            _final_book(rows, [(at, dep), (len(rows), rel)]))
    for family in ("dep", "wd+dep", "dep+release-at-end"):
        distinct = {sig for (name, _at), sig in finals.items() if name == family}
        assert len(distinct) == 1, (family, sorted(distinct)[:3])

    # A release at j and a deposit at i, over every legal pair on a 4-step grid.
    pf = Portfolio(starting_cash=1000.0, real_desk=True)
    first_legal = None
    for pos, (_o, key, fill) in enumerate(rows):
        with contextlib.suppress(VenueMismatch):
            pf.apply_fill(fill, fill_key=key)
        if first_legal is None and pf.reserve >= 175.11:
            first_legal = pos + 1
    assert first_legal is not None
    pairs = {_signature(_final_book(rows, [(i, dep), (j, rel)]))
             for j in range(first_legal, len(rows) + 1, 4)
             for i in range(0, len(rows) + 1, 4)}
    assert len(pairs) == 1, sorted(pairs)[:3]


def test_replaying_capital_events_submitted_an_order_or_called_a_model(
        ledger, monkeypatch):
    """Replay is pure: no order, no model, no network, no process."""
    import socket
    import subprocess

    from tbot.broker.simulator import SimulatedBroker

    def boom(*_a, **_k):
        raise AssertionError("replaying capital events reached a venue, a model or the network")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(SimulatedBroker, "submit", boom)
    record_capital_events(ledger, [
        stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON),
        stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)])
    rows = fixture_fill_rows()
    events = load_capital_events(ledger, strict=True)
    first = rebuild_portfolio(ledger, 1000.0, fills=rows, capital_events=events)
    second = rebuild_portfolio(ledger, 1000.0, fills=rows, capital_events=events)
    assert first.book == second.book, "a replay is a pure function of the rows"
    assert len(events) == 2, "the replay must not consume or rewrite its input"


# ----------------------------------------------------------- the Rule M readout
def test_a_deposit_was_reported_as_a_rule_m_shift(ledger, caplog):
    """The measuring replay must get the same events, or the shift reads as the deposit.

    Without them ``shift_cash`` and ``shift_float_equity`` equal the new money and
    the boot ``mandate:`` line WARNs about a Rule M shift that is really a deposit.
    """
    event = stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)
    with caplog.at_level(logging.INFO):
        pf = rebuild_portfolio(ledger, 1000.0, fills=fixture_fill_rows(),
                               capital_events=[event])
    ex = pf.mandate_exclusion
    assert (ex.shift_cash, ex.shift_reserve, ex.shift_float_equity) == (65.08, 65.08, 0.0)
    lines = _mandate_lines(caplog)
    assert len(lines) == 1 and lines[0].levelno == logging.INFO, (
        "the mandate line warned about a shift that is a deposit")
    assert pf.cash == pytest.approx(864.189519 + 135.82, abs=1e-6)


def test_a_release_on_a_ledger_with_a_simulated_loss_before_the_peak_shifted_the_mandate_line(
        ledger, caplog):
    """Red team BLOCKING: tonight's own migration made the measuring replay refuse.

    The 14 Sep simulator loss sits before the 18 Sep peak, so the WHOLE-book
    replay's reserve is 110.03, not 175.11. ``release-reserve 175.11`` is then
    larger than the measuring book's reserve. Refused there it read as a $175.11
    shift in float equity on every boot; a refusal that escaped would have
    crashed ``build()``, which no ``try`` surrounds. The exact migration -- the
    release, then ``add 135.82`` -- must leave the shifts at the event-free
    65.08 / 65.08 / 0.00, with no ERROR or WARNING, and booting must continue.
    """
    rows = fixture_fill_rows()
    with caplog.at_level(logging.INFO):
        event_free = rebuild_portfolio(ledger, 1000.0, fills=rows, capital_events=[])
    # The recorded ledger already prints one permanent ERROR (the 22 Sep cross-venue
    # sells). The migration must add nothing to what an event-free boot says.
    baseline = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    events = [stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON),
              stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)]
    caplog.clear()
    with caplog.at_level(logging.INFO):
        pf = rebuild_portfolio(ledger, 1000.0, fills=rows, capital_events=events)

    ex, base = pf.mandate_exclusion, event_free.mandate_exclusion
    assert (ex.shift_cash, ex.shift_reserve, ex.shift_float_equity) == (
        base.shift_cash, base.shift_reserve, base.shift_float_equity) == (65.08, 65.08, 0.0)
    bad = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert bad == baseline, f"the migration said something new: {set(bad) - set(baseline)}"
    assert pf.capital_refusals == {}, "the counted book refused one of its own events"
    # The counted book is what the operator was promised.
    assert round(pf.cash, 2) == 1000.01
    assert round(pf.reserve, 2) == 0.0
    assert pf.float_amount == pytest.approx(1310.93)
    assert pf.float_equity(None) == pytest.approx(1000.009158, abs=1e-6)


# ------------------------------------------------------------- bad rows survive
def test_a_hand_edited_capital_row_stopped_the_bot_from_booting(tmp_path):
    """A naive stamp, a mid-session stamp, a release over the reserve: skipped and named.

    ``build()`` is not inside any ``try``: one bad row that raised would be a
    process launchd relaunches forever, with whatever it was holding unmanaged.
    """
    app = _quiet_app(tmp_path)
    good = stored_event(kind="deposit", cents=10000, recorded_at=SUNDAY_NOON)
    record_capital_events(app.conn, [good])
    raw_insert(app.conn, event_key="x:naive:0", batch_key="x:naive",
               kind="deposit", amount_cents=5000, effective_date="2026-10-05",
               recorded_at="2026-10-04T12:00:00")                    # no timezone
    raw_insert(app.conn, event_key="x:mid:0", batch_key="x:mid",
               kind="deposit", amount_cents=6000, effective_date="2026-10-05",
               recorded_at=MONDAY_MIDDAY.astimezone(dt.UTC).isoformat())
    raw_insert(app.conn, event_key="x:over:0", batch_key="x:over",
               kind="reserve_release", amount_cents=999999, effective_date="2026-10-05",
               recorded_at=SUNDAY_NOON.astimezone(dt.UTC).isoformat())
    raw_insert(app.conn, event_key="x:junk:0", batch_key="x:junk",
               kind="deposit", amount_cents=7000, effective_date="2026-10-05",
               recorded_at="not a timestamp")
    app.close()

    with tbot_logs() as records:
        again = _quiet_app(tmp_path)               # the boot: replays the table
    try:
        pf = again.engine.portfolio
        assert pf.cash == pytest.approx(1100.0), "only the good row is applied"
        assert set(pf.capital_refusals) == {"x:naive:0", "x:mid:0", "x:over:0", "x:junk:0"}
        errors = [r.getMessage() for r in records
                  if r.levelno >= logging.ERROR and "capital event" in r.getMessage()]
        assert len(errors) == 1, errors            # ONE line per boot, not one per row
        for key in ("x:naive:0", "x:mid:0", "x:over:0", "x:junk:0"):
            assert key in errors[0]
    finally:
        again.close()


def test_a_release_larger_than_the_reserve_made_the_reserve_negative(ledger):
    pf = Portfolio(starting_cash=1000.0)
    assert pf.reserve == 0.0
    with pytest.raises(CapitalEventRefused):
        pf.apply_capital_event(applied("reserve_release", 100, recorded_at=SUNDAY_NOON))
    assert pf.reserve == 0.0 and pf.float_amount == 1000.0 and not pf.book.capital

    # Through the replay: skipped, named, never raised, never negative.
    raw_insert(ledger, event_key="r:0", batch_key="r", kind="reserve_release",
               amount_cents=17512, effective_date="2026-10-05",
               recorded_at=SUNDAY_NOON.astimezone(dt.UTC).isoformat())
    replayed = rebuild_portfolio(ledger, 1000.0, fills=fixture_fill_rows())
    assert replayed.reserve == pytest.approx(175.110361, abs=1e-6)
    assert "r:0" in replayed.capital_refusals
    assert replayed.float_amount == 1000.0


def test_the_whole_book_replay_refused_a_release_and_raised_out_of_build(ledger):
    """Red team correction 1: the measuring replay applies unconditionally and never raises."""
    from tbot.storage.capital import judge
    from tbot.storage.trades import _whole_book_replay

    rows = fixture_fill_rows()
    release = stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON)
    usable = list(judge([release]).usable)
    whole, _measured = _whole_book_replay(rows, 1000.0, usable)
    assert whole.reserve < 0.0, ("the measuring book's reserve is allowed to go "
                                 "negative (110.03 - 175.11)")
    assert whole.float_amount == pytest.approx(1175.11)


# ---------------------------------------------------- the live pickup, end to end
def test_a_recorded_deposit_waited_for_a_restart(tmp_path):
    """``run_once`` must pick a recorded row up BEFORE the tick, with no restart."""
    app = _quiet_app(tmp_path)
    try:
        seen = []
        real_tick = app.engine.tick

        def watching_tick(at):
            seen.append((app.engine.portfolio.float_amount, app.engine.portfolio.cash))
            return real_tick(at)

        app.engine.tick = watching_tick
        assert app.engine.portfolio.float_amount == 1000.0
        record_capital_events(app.conn, [stored_event(
            kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)])

        app.run_once(PICKUP_AT)

        assert seen == [(pytest.approx(1135.82), pytest.approx(1135.82))], (
            "the tick ran on the old base: the deposit waited for a restart")
        assert app.dashboard.portfolio is app.engine.portfolio, (
            "the dashboard reads another book than the one the bot trades")
    finally:
        app.close()


def test_a_dashboard_read_paired_new_cash_with_the_old_float():
    """One read of the book gives cash, reserve and float from ONE instant.

    The float is a field of the published ``Book``, rebound together with the cash
    in a single statement. Traced line by line through ``apply_capital_event``, no
    state is ever readable that pairs new cash with the old float (or the reverse),
    and an old book object a reader already holds keeps describing the old instant.
    """
    pf = Portfolio(starting_cash=1000.0)
    old = pf.book
    seen: list[tuple[float, float]] = []

    def tracer(frame, _event, _arg):
        if frame.f_code.co_name == "apply_capital_event":
            book = pf.__dict__["_book"]
            seen.append((book.cash, book.float_amount))
            return tracer
        return None

    sys.settrace(tracer)
    try:
        pf.apply_capital_event(applied("deposit", 13582, recorded_at=SUNDAY_NOON))
    finally:
        sys.settrace(None)
    seen.append((pf.book.cash, pf.book.float_amount))

    assert len(seen) > 3, "the trace saw nothing: the test is not tracing the method"
    for cash, float_amount in seen:
        assert (cash, float_amount) == (1000.0, 1000.0) or (
            cash == pytest.approx(1135.82) and float_amount == pytest.approx(1135.82)), (
            f"a reader could pair cash {cash} with float {float_amount}")
    assert (old.cash, old.float_amount) == (1000.0, 1000.0)
    assert pf.float_amount == pf.book.float_amount, (
        "the holder answers from something other than the published book")


# ------------------------------------------------------------ unknown is not zero
@pytest.fixture()
def locked_table(monkeypatch):
    """Every ledger connection ``build`` opens can have its capital rows made unreadable.

    The failure is raised BELOW ``load_capital_events`` (a real
    ``sqlite3.OperationalError`` from the connection), so the loader's ``strict``
    argument decides what the caller sees. These tests used to replace the loader
    itself with a function that raised, and then ``strict=False`` -- which swallows
    the error and answers ``[]`` -- passed every one of them.
    """
    lock = CapitalTableLock()
    monkeypatch.setattr(app_mod, "connect", open_lockable_ledger)
    yield lock
    lock.off()


def test_a_locked_capital_table_read_as_no_events(tmp_path, locked_table):
    """The two reads differ in exactly the way that matters, one level below the app.

    ``[]`` from the lenient read means "I could not read it" to a reporter and must
    never mean "no events" to a caller that sizes money; the boot read reports the
    reason instead of an empty list that looks like a fresh ledger.
    """
    conn = open_lockable_ledger(tmp_path / "tbot.sqlite3")
    migrate(conn)
    record_capital_events(conn, [stored_event(kind="withdrawal", cents=20000,
                                              recorded_at=SUNDAY_NOON)])
    assert len(load_capital_events(conn, strict=True)) == 1

    locked_table.on()
    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        load_capital_events(conn, strict=True)
    assert load_capital_events(conn) == [], "the lenient read is for reporters only"

    events, why = app_mod._read_capital_at_boot(conn, {})
    assert events == [] and why is not None and "database is locked" in why, (
        "an unreadable capital table was handed to boot as 'no events'")

    locked_table.off()
    events, why = app_mod._read_capital_at_boot(conn, {})
    assert why is None and [e.kind for e in events] == ["withdrawal"]
    conn.close()


def test_the_armed_desk_took_an_unreadable_capital_table_for_zero_events(
        tmp_path, locked_table):
    """Red team correction 4: the PRODUCTION desk must not size on 'no events'.

    ``ledger_unreadable`` reaches only the unarmed desk's broker (the third link
    of ``build``'s ``or`` chain), so an armed desk with a capital table that fails
    to read used to size every cap on a base that may be missing a withdrawal.
    Now R2 refuses new entries (and says why) until a read succeeds; exits are
    never gated. The first successful pickup applies the rows and lifts it -- and
    a pickup whose read FAILS lifts nothing.
    """
    from tbot.broker.simulator import SimulatedBroker
    from tbot.risk.order import AccountState
    from tbot.risk.rules import RuleContext, r2_max_position
    from tests.test_risk_rules import ASOF, TRADING_TS, quote, single_leg

    seed = _quiet_app(tmp_path)
    record_capital_events(seed.conn, [stored_event(
        kind="withdrawal", cents=20000, recorded_at=SUNDAY_NOON)])
    seed.close()

    def r2(app):
        account = AccountState(equity=1000.0, cash=1000.0, buying_power=1000.0,
                               held_cost_by_occ={})
        ctx = RuleContext(account=account, config=app.engine.config, now=TRADING_TS,
                          asof=ASOF)
        return r2_max_position(single_leg(quote=quote(), limit_price=1.42, quantity=1), ctx)

    locked_table.on()
    with tbot_logs() as records:
        armed = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"},
                              broker=SimulatedBroker())        # an injected broker: 'armed'
    try:
        assert any("CAPITAL RECORD UNREADABLE AT BOOT" in r.getMessage() for r in records), (
            "a locked capital table was booted as an empty one")
        assert "database is locked" in str(armed.config.get("capital_record_unknown"))
        assert armed.engine.config is armed.config, (
            "the engine holds a COPY of the configuration: the hold would never reach "
            "the rules")
        verdict = r2(armed)
        assert not verdict.passed and "capital record could not be read" in verdict.detail

        # A cycle whose read FAILS too applies nothing and lifts nothing.
        armed._apply_capital_events(PICKUP_AT)
        assert armed.config.get("capital_record_unknown"), (
            "a pickup that could not read the table lifted the hold")
        assert armed.engine.portfolio.cash == pytest.approx(1000.0)
        assert not r2(armed).passed

        # The record becomes readable: the pickup applies the withdrawal and lifts the hold.
        locked_table.off()
        armed._apply_capital_events(PICKUP_AT)
        assert "capital_record_unknown" not in armed.config
        assert armed.engine.portfolio.cash == pytest.approx(800.0)
        assert r2(armed).passed
    finally:
        armed.close()


def test_a_pickup_that_could_not_read_the_table_lifted_the_hold(tmp_path, locked_table):
    """The live pickup alone: a failed read is a WARNING once, the hold stands, and a
    later successful read applies the rows and lifts it.

    Independent of the boot path: the hold is set by hand, as a failed boot read
    would have set it, so only the pickup's own read decides what happens next.
    """
    seed = _quiet_app(tmp_path)
    record_capital_events(seed.conn, [stored_event(
        kind="withdrawal", cents=20000, recorded_at=SUNDAY_NOON)])
    seed.close()

    app = _quiet_app(tmp_path)
    try:
        app.config["capital_record_unknown"] = "OperationalError: database is locked"
        app.engine.portfolio = Portfolio(starting_cash=1000.0)    # a book without the row
        locked_table.on()
        with tbot_logs(logging.WARNING) as records:
            for _ in range(3):
                app._apply_capital_events(PICKUP_AT)
        assert app.config.get("capital_record_unknown"), (
            "the hold was lifted while the table was still unreadable")
        assert app.engine.portfolio.cash == pytest.approx(1000.0)
        said = [r.getMessage() for r in records if "could not be read this cycle" in r.getMessage()]
        assert len(said) == 1 and "database is locked" in said[0], said

        locked_table.off()
        app._apply_capital_events(PICKUP_AT)
        assert "capital_record_unknown" not in app.config
        assert app.engine.portfolio.cash == pytest.approx(800.0)
    finally:
        app.close()


def test_an_unreadable_capital_table_discarded_the_recorded_fills(tmp_path, locked_table):
    """A failing capital read must not take the fills down with it -- and must be KNOWN."""
    seed = _quiet_app(tmp_path)
    from tests._capital_support import fill

    seed.engine.portfolio.apply_fill(fill("TSLA260925C00400000", 1, 1.0,
                                          dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC)),
                                     fill_key="k")
    seed.close()
    from tbot.broker.base import OrderStatus, PlacedOrder
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.storage.trades import record_order
    from tests.test_risk_rules import quote

    conn = connect(tmp_path / "tbot.sqlite3")
    record_order(conn, PlacedOrder(
        order_id="o1", idempotency_key="k1", status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                           limit_price=1.0, submitted_at=MONDAY_MIDDAY),
        submitted_at=MONDAY_MIDDAY,
        fills=[Fill(occ_symbol="TSLA260925C00400000", quantity=1, price=1.0, fees=0.0,
                    filled_at=dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC),
                    venue="webull")], venue="webull"))
    conn.close()

    locked_table.on()
    again = _quiet_app(tmp_path)
    try:
        assert [p.occ_symbol for p in again.engine.portfolio.open_positions] == [
            "TSLA260925C00400000"], "the fills were discarded with the capital read"
        assert "database is locked" in str(again.config.get("capital_record_unknown")), (
            "the fills survived but the unreadable capital table was not remembered as unknown")
    finally:
        again.close()


# ------------------------------------------------------------------ the switch
def test_switching_the_ledger_off_with_a_withdrawal_on_record_was_silent(tmp_path):
    """Red team correction 5: off is not a free undo once money has been taken out."""
    seed = _quiet_app(tmp_path)
    record_capital_events(seed.conn, [stored_event(
        kind="withdrawal", cents=20000, recorded_at=SUNDAY_NOON)])
    seed.close()
    with tbot_logs(logging.WARNING) as records:
        off = _quiet_app(tmp_path, TBOT_CAPITAL_EVENTS_ENABLED="false")
    try:
        assert off.engine.portfolio.cash == pytest.approx(1000.0)      # the money is back
        text = [r.getMessage() for r in records if r.levelno >= logging.WARNING]
        assert any("capital_events_enabled is OFF" in t and "$200.00" in t
                   and "HIGHER" in t for t in text), text
    finally:
        off.close()

    deposits_only = tmp_path / "second"
    deposits_only.mkdir()
    seed2 = _quiet_app(deposits_only)
    record_capital_events(seed2.conn, [stored_event(
        kind="deposit", cents=20000, recorded_at=SUNDAY_NOON)])
    seed2.close()
    with tbot_logs(logging.WARNING) as records:
        quiet = _quiet_app(deposits_only, TBOT_CAPITAL_EVENTS_ENABLED="false")
    try:
        assert not [r for r in records if "capital_events_enabled is OFF" in r.getMessage()], (
            "only a withdrawal loosens when ignored; a deposit does not need the warning")
    finally:
        quiet.close()


def test_changing_the_capital_setting_under_recorded_events_was_silent(tmp_path):
    """Replay is `opening capital + fills + events`; re-basing it must say so."""
    seed = _quiet_app(tmp_path)
    record_capital_events(seed.conn, [stored_event(
        kind="deposit", cents=10000, recorded_at=SUNDAY_NOON, capital_cents=100000)])
    seed.close()
    assert capital_basis_mismatch(load_capital_events(connect(tmp_path / "tbot.sqlite3")), 1000.0) == []
    assert capital_basis_mismatch(load_capital_events(connect(tmp_path / "tbot.sqlite3")), 1300.0) == [100000]
    with tbot_logs(logging.WARNING) as records:
        rebased = _quiet_app(tmp_path, TBOT_CAPITAL="1300")
    try:
        assert any("re-based by the difference" in r.getMessage() for r in records)
    finally:
        rebased.close()


def test_a_row_that_stayed_refused_was_logged_every_cycle(tmp_path):
    """The 56,669-warnings pattern: a bad row is said once per process, not per cycle."""
    app = _quiet_app(tmp_path)
    try:
        raw_insert(app.conn, event_key="x:mid:0", batch_key="x:mid", kind="deposit",
                   amount_cents=6000, effective_date="2026-10-05",
                   recorded_at=MONDAY_MIDDAY.astimezone(dt.UTC).isoformat())
        with tbot_logs() as records:
            for _ in range(6):
                app._apply_capital_events(PICKUP_AT)
        lines = [r for r in records if "x:mid:0" in r.getMessage()]
        assert len(lines) == 1, [r.getMessage() for r in lines]
        assert app.engine.portfolio.cash == 1000.0
    finally:
        app.close()


def test_a_float_assigned_after_construction_was_lost_by_the_next_event():
    """``Portfolio.float_amount = X`` still declares the float in force."""
    pf = Portfolio(starting_cash=500.0, float_amount=500.0)
    pf.float_amount = 800.0
    assert pf.float_amount == 800.0 and pf.book.float_amount == 800.0
    pf.apply_capital_event(applied("deposit", 10000, recorded_at=SUNDAY_NOON))
    assert pf.float_amount == pytest.approx(900.0)
    clone = dataclasses.replace(pf.book, cash=pf.book.cash)
    assert clone.float_amount == pytest.approx(900.0)


def test_an_unarmed_desk_was_handed_a_simulator_over_an_unreadable_capital_table(
        tmp_path, locked_table):
    """The unarmed desk takes the existing unreadable-ledger path: it is halted."""
    _quiet_app(tmp_path).close()

    locked_table.on()
    unarmed = _quiet_app(tmp_path)
    try:
        assert type(unarmed.engine.broker).__name__ == "StrandedBookBroker", (
            "a locked capital table left an unarmed desk with a live simulator")
    finally:
        unarmed.close()


def test_an_absurd_timestamp_stopped_the_bot_from_booting(ledger, tmp_path):
    """A stamp the calendar or the zone conversion cannot place is an invalid row.

    Year 1 overflows ``astimezone``; year 9999 has no session after it; a fractional amount (12.5) passes SQLite's ``CHECK`` on an INTEGER
    column. Each runs inside ``build()``, which no ``try`` surrounds, so none of
    them may raise out of the replay, the pickup, ``list`` or the timeline.
    """
    from tbot.storage.capital import capital_timeline, judge, load_capital_events
    from tests._capital_cli_support import run_cli

    good = SUNDAY_NOON.astimezone(dt.UTC).isoformat()
    rows = [
        ("abs:year1", "deposit", 1000, "0001-01-01T00:00:00+00:00"),
        ("abs:year9999", "deposit", 1000, "9999-12-31T23:59:59+00:00"),
        ("abs:garbage", "deposit", 1000, "2026-13-45T99:00:00+00:00"),
        ("abs:float-amount", "deposit", 12.5, good),
    ]
    for key, kind, amount, stamp in rows:
        raw_insert(ledger, event_key=key, batch_key=key, kind=kind, amount_cents=amount,
                   effective_date="2026-10-05", recorded_at=stamp)
    events = load_capital_events(ledger, strict=True)
    assert len(events) == len(rows)
    judged = judge(events)
    assert not judged.usable, [e.event_key for e in judged.usable]
    pf = rebuild_portfolio(ledger, 1000.0, fills=fixture_fill_rows(), capital_events=events)
    assert pf.cash == pytest.approx(864.189519, abs=1e-6)
    assert set(pf.capital_refusals) == {r[0] for r in rows}
    timeline = capital_timeline([], events, set(), 1000.0, complete=True,
                                refusals=pf.capital_refusals)
    assert all(e["tone"] == "refused" for e in timeline["timeline"] if e["kind"] != "start")
    # And the command's own `list` reads the same table without raising.
    from tests._capital_cli_support import make_ledger

    path = make_ledger(tmp_path / "cli" if (tmp_path / "cli").mkdir() is None else tmp_path)
    conn = connect(path)
    for key, kind, amount, stamp in rows:
        raw_insert(conn, event_key=key, batch_key=key, kind=kind, amount_cents=amount,
                   effective_date="2026-10-05", recorded_at=stamp)
    conn.close()
    code, text = run_cli(path.parent, "list", now=PICKUP_AT)
    assert code == 0 and text.count("NOT applied") == len(rows), text


def test_a_dashboard_iterating_the_refusals_met_a_dict_the_loop_was_mutating(tmp_path):
    """The loop publishes `capital_refusals` copy-on-write.

    The dashboard thread reads it; a dict mutated under a reader's iteration raises
    in the reader. The pickup builds a new mapping and rebinds, so a mapping a
    reader already holds is never touched.
    """
    app = _quiet_app(tmp_path)
    try:
        held_by_a_reader = app.engine.portfolio.capital_refusals
        raw_insert(app.conn, event_key="x:mid:0", batch_key="x:mid", kind="deposit",
                   amount_cents=6000, effective_date="2026-10-05",
                   recorded_at=MONDAY_MIDDAY.astimezone(dt.UTC).isoformat())
        app._apply_capital_events(PICKUP_AT)
        assert held_by_a_reader == {}, "the pickup mutated a mapping a reader holds"
        assert "x:mid:0" in app.engine.portfolio.capital_refusals
        assert app.engine.portfolio.capital_refusals is not held_by_a_reader
    finally:
        app.close()
