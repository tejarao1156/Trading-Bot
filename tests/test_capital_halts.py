"""The two approval halts and the capital ledger (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` sections 3, 4.1 and 4.4. Both halts
wait for a person on purpose: the cumulative drawdown halt and the
consecutive-losing-days halt exist because a machine cannot tell variance from a
broken thesis. Money the operator adds or takes out must neither lift them nor
arm them, and must never change how many DOLLARS were lost.

* The float moves with an event; the dollars lost do not.
* A losing day is measured against the float that was in force on THAT day.
* A release ADDS to the float; it does not refill it.
* A latch stands until its own clear command.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.losing_streak import losing_streak
from tbot.risk.portfolio import Portfolio
from tbot.storage.capital import record_capital_events
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tests._capital_support import (
    OCC_A,
    OCC_B,
    SUNDAY_NOON,
    applied,
    et,
    fill,
    fixture_fill_rows,
    quiet_app,
    round_trip,
    stored_event,
    tbot_logs,
)

MON = dt.date(2026, 9, 28)
TUE = dt.date(2026, 9, 29)
CFG = {"consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10,
       "drawdown_halt_fraction": 0.8}
SAT_BEFORE = et(2026, 9, 26, 12, 0)                # a deposit that counts from Mon 28 Sep
SUN_AFTER = et(2026, 10, 4, 12, 0)                 # a deposit that counts from Mon 5 Oct


def _two_losing_days(pf: Portfolio) -> None:
    """Day 1 loses $120 (12%) and day 2 loses $110 (11%) of a $1,000 float."""
    round_trip(pf, OCC_A, paid=2.20, sold=1.00, day=MON)
    round_trip(pf, OCC_B, paid=2.10, sold=1.00, day=TUE)


def test_a_deposit_erased_a_losing_streak():
    """Two qualifying days, then a deposit: the streak still stands.

    Measured against TODAY'S float the same two days are 8.0% and 7.3% of $1,500
    and neither qualifies, so a deposit would have lifted a halt that waits for a
    person -- the one control that exists to stop a run of bad days from being
    argued away.
    """
    pf = Portfolio(starting_cash=1000.0)
    _two_losing_days(pf)
    assert losing_streak(pf, CFG).breached

    pf.apply_capital_event(applied("deposit", 50000, recorded_at=SUN_AFTER))
    streak = losing_streak(pf, CFG)

    assert pf.float_amount == pytest.approx(1500.0)
    assert streak.breached and len(streak.days) == 2, streak.describe()
    assert [d.float_amount for d in streak.days] == [1000.0, 1000.0], (
        "a past day was measured against the float of a later day")
    assert [round(d.fraction, 3) for d in streak.days] == [0.12, 0.11]
    assert streak.float_amount == pytest.approx(1500.0), "the streak's own float is the current one"


def test_a_deposit_before_the_losing_days_was_ignored_by_the_streak():
    """The mirror image: money in BEFORE the days is the float those days were measured against."""
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("deposit", 50000, recorded_at=SAT_BEFORE))
    _two_losing_days(pf)
    streak = losing_streak(pf, CFG)
    assert [d.float_amount for d in streak.days] == [], (
        "8.0% and 7.3% of $1,500 are not losing days at a 10% limit")
    assert not streak.breached


def test_a_withdrawal_started_a_streak_it_should_not_have():
    """A withdrawal shrinks the float from its effective date, never before it."""
    pf = Portfolio(starting_cash=1000.0)
    round_trip(pf, OCC_A, paid=1.60, sold=1.00, day=MON)                  # -$60: 6%
    round_trip(pf, OCC_B, paid=1.50, sold=1.00, day=TUE)                  # -$50: 5%
    pf.apply_capital_event(applied("withdrawal", 50000, recorded_at=SUN_AFTER))
    assert not losing_streak(pf, CFG).days, (
        "6% and 5% of the $1,000 in force on those days are below a 10% limit; "
        "against the $500 left they would have been 12% and 10%")


def test_a_deposit_hid_the_dollars_already_lost():
    """The recorded ledger, then the tonight migration: $310.92 lost before and after.

    The drawdown FRACTION falls (23.72% of a larger float, from 31.09%); the
    dollars lost do not move. A float that grew and an equity that grew by the
    same amount is not a recovery.
    """
    rows = fixture_fill_rows()
    before = rebuild_portfolio(None, 1000.0, fills=rows, capital_events=[])
    state = float_state(before, CFG)
    lost = state.float_amount - state.realised_float_equity
    assert lost == pytest.approx(310.92, abs=0.005)
    assert state.drawdown_fraction == pytest.approx(0.3109, abs=1e-4)

    events = [stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON),
              stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)]
    after = rebuild_portfolio(None, 1000.0, fills=rows, capital_events=events)
    moved = float_state(after, CFG)
    assert moved.float_amount - moved.realised_float_equity == pytest.approx(lost, abs=1e-6), (
        "the dollars lost changed when money was added")
    assert moved.drawdown_fraction == pytest.approx(0.2372, abs=1e-4)
    assert moved.halt_level == pytest.approx(262.19, abs=0.005)
    assert not moved.breached


def test_a_release_lifted_the_drawdown_halt():
    """A release ADDS to the float; it does not REFILL it.

    Under the refill reading, releasing the recorded $175.11 would cut the
    drawdown from 31.09% to 13.58% and move the book $175 away from its halt --
    the cumulative halt, built to be lifted only by its own command, would be
    lifted by the reserve moving. Under the add reading the loss is the same
    $310.92 on a float that is $175.11 larger.
    """
    before = rebuild_portfolio(None, 1000.0, fills=fixture_fill_rows(), capital_events=[])
    after = rebuild_portfolio(
        None, 1000.0, fills=fixture_fill_rows(),
        capital_events=[stored_event(kind="reserve_release", cents=17511,
                                     recorded_at=SUNDAY_NOON)])
    b, a = float_state(before, CFG), float_state(after, CFG)
    assert a.float_amount == pytest.approx(b.float_amount + 175.11)
    assert a.float_amount - a.realised_float_equity == pytest.approx(
        b.float_amount - b.realised_float_equity, abs=1e-6)
    assert a.drawdown_fraction == pytest.approx(0.2646, abs=1e-4)
    assert a.drawdown_fraction != pytest.approx(0.1358, abs=1e-3), "the release refilled the float"
    # And cash is untouched by a release: it moves money inside the account.
    assert after.cash == pytest.approx(before.cash)
    assert after.reserve == pytest.approx(before.reserve - 175.11)


def test_a_withdrawal_armed_the_drawdown_halt_by_accident():
    """On an undrawn book a withdrawal is not a loss: drawdown stays zero."""
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("withdrawal", 50000, recorded_at=SUNDAY_NOON))
    state = float_state(pf, CFG)
    assert state.float_amount == pytest.approx(500.0)
    assert state.realised_float_equity == pytest.approx(500.0)
    assert state.drawdown_fraction == 0.0 and not state.breached, (
        "taking $500 out of an untouched $1,000 float read as a 50% drawdown")


PICKUP_AT = dt.datetime(2026, 10, 4, 17, 0, tzinfo=dt.UTC)     # a Sunday: the market is shut


def _drawn_down_app(tmp_path):
    """A built bot whose book has lost $850 of a $1,000 float, with the halt armed.

    The real application, the real engine gate and the real latch file: the
    objects a deposit meets in production. The loss is booked straight onto the
    engine's portfolio and the gate arms the latch exactly as it does every cycle.
    """
    app = quiet_app(tmp_path)
    pf = app.engine.portfolio
    pf.apply_fill(fill(OCC_A, 1, 8.50, et(2026, 9, 30, 10, 0)), fill_key="in")
    pf.apply_fill(fill(OCC_A, -1, 0.00, et(2026, 9, 30, 11, 0)), fill_key="out")
    assert pf.realised_pnl == pytest.approx(-850.0)
    assert float_state(pf, app.engine.config).breached
    gate = app.engine._drawdown_gate({})
    assert gate and gate.startswith("DRAWDOWN HALT"), gate
    assert app.engine.drawdown_halt.record().halted
    return app


def test_a_deposit_lifted_a_standing_drawdown_halt(tmp_path):
    """The latch is a file and stands until its own command clears it.

    A deposit the RUNNING BOT picks up, large enough to carry float equity back
    above the new halt level, must neither clear the latch nor let the gate
    reopen the desk. The path under test is the one a deposit really takes: the
    command's row, ``Application._apply_capital_events`` and the engine's own
    ``_drawdown_gate`` on the next cycle, over the latch file on disk.
    """
    app = _drawn_down_app(tmp_path)
    try:
        halt = app.engine.drawdown_halt
        record_capital_events(app.conn, [stored_event(
            kind="deposit", cents=100000, recorded_at=SUNDAY_NOON)])
        app._apply_capital_events(PICKUP_AT)

        pf = app.engine.portfolio
        assert pf.float_amount == pytest.approx(2000.0)
        after = float_state(pf, app.engine.config)
        assert not after.breached, "the premise: the book is now above the new halt level"

        assert halt.record().halted, "the pickup of a deposit cleared a halt that waits for a person"
        assert DrawdownHalt(tmp_path / "drawdown_halt.json").record().halted, (
            "the latch file on disk was cleared by the deposit")
        gate = app.engine._drawdown_gate({})
        assert gate and gate.startswith("DRAWDOWN HALT"), (
            f"the next cycle's gate reopened the desk after a deposit: {gate!r}")
        assert halt.arm(after, dt.datetime(2026, 10, 5, 15, 0, tzinfo=dt.UTC)) is False
    finally:
        app.close()


def test_a_deposit_ended_an_acknowledged_episode_the_operator_had_not_seen_end(tmp_path):
    """The existing rule, with a deposit as the cause: only the GATE expires an acknowledgement.

    ``expire_acknowledgement`` drops a standing ``resume_below`` once the book is
    back above the halt level, and it is called by the engine's gate on a cycle. A
    deposit can bring the book back above the level; this pins that it ends the
    episode through that one documented rule -- said out loud at WARNING -- and
    that picking the deposit up is not itself a second path to ending it.
    """
    app = _drawn_down_app(tmp_path)
    try:
        halt = app.engine.drawdown_halt
        assert halt.clear(by="test", now=dt.datetime(2026, 10, 1, 13, 0, tzinfo=dt.UTC))
        assert halt.record().resume_below is not None
        assert app.engine._drawdown_gate({}) is None, "acknowledged: the desk trades on"
        assert halt.record().resume_below is not None, "no deposit yet: the episode stands"

        record_capital_events(app.conn, [stored_event(
            kind="deposit", cents=100000, recorded_at=SUNDAY_NOON)])
        app._apply_capital_events(PICKUP_AT)

        assert not float_state(app.engine.portfolio, app.engine.config).breached, (
            "the premise: the deposit brought the book back above the halt level")
        assert halt.record().resume_below is not None, (
            "picking a deposit up ended an acknowledged episode by itself, outside the gate's rule")

        with tbot_logs(logging.WARNING) as records:
            assert app.engine._drawdown_gate({}) is None
        assert halt.record().resume_below is None
        assert any("acknowledgement" in r.getMessage() and "has expired" in r.getMessage()
                   for r in records), [r.getMessage() for r in records]
    finally:
        app.close()


class _BookRacesTheReader:
    """A portfolio whose published book changes between ANY two reads of it.

    It is a deposit landing on the loop thread while the dashboard thread is part
    way through a read. Every access hands out the next book: the first is the book
    BEFORE the deposit, every later one the book AFTER it. A reader that takes
    ``.book`` once is given one instant; a reader that asks the portfolio three
    separate questions (float, reserve, equity) is given answers from both sides.
    """

    def __init__(self, before, after):
        self._books = [before, after]
        self.starting_cash = before.cash

    def _next(self):
        return self._books.pop(0) if len(self._books) > 1 else self._books[0]

    @property
    def book(self):
        return self._next()

    @property
    def float_amount(self):
        return self._next().float_amount

    @property
    def reserve(self):
        return self._next().reserve

    def equity(self, marks=None):
        return self._next().equity(marks)


def test_the_float_state_pairs_one_books_cash_with_one_books_float():
    """``float_state`` reads float, reserve and equity off ONE published book.

    On a flat, unswept book ``equity - reserve`` IS the float, before a deposit and
    after it. A state whose float is the old book's and whose equity is the new
    book's breaks that identity by exactly the deposit, which is the dashboard
    showing a drawdown (or a recovery) that never happened for one render.
    """
    pf = Portfolio(starting_cash=1000.0)
    before = pf.book
    pf.apply_capital_event(applied("deposit", 13582, recorded_at=SUNDAY_NOON))
    state = float_state(pf, CFG)
    book = pf.book
    assert (state.float_amount, state.reserve, state.equity) == (
        book.float_amount, book.reserve, book.equity(None))

    racing = _BookRacesTheReader(before, pf.book)
    raced = float_state(racing, CFG)
    assert raced.equity - raced.reserve == pytest.approx(raced.float_amount), (
        f"float_state paired float {raced.float_amount} with equity {raced.equity} "
        f"and reserve {raced.reserve}: they come from different books")
    assert raced.float_amount == pytest.approx(before.float_amount), (
        "one read of the portfolio should be one instant: the book it first handed out")
    assert raced.drawdown_fraction == 0.0 and not raced.breached


def test_a_stand_in_without_a_book_still_reads_the_float():
    """Test doubles and hand-built objects that predate the book keep working."""
    class Plain:
        starting_cash = 500.0
        float_amount = 500.0
        reserve = 0.0
        realised_by_day: dict = {}                    # noqa: RUF012  (a stand-in)

        def equity(self, marks=None):
            return 450.0

    assert float_state(Plain(), CFG).float_amount == 500.0
    assert losing_streak(Plain(), CFG).float_amount == 500.0


def test_a_clear_did_not_say_where_money_goes(tmp_path):
    """The clear text points at the capital command and no longer says "lower TBOT_CAPITAL"."""
    import io
    from contextlib import redirect_stdout

    from tbot.risk import drawdown

    pf = Portfolio(starting_cash=1000.0)
    pf.apply_fill(fill(OCC_A, 1, 8.50, et(2026, 9, 30, 10, 0)), fill_key="in")
    pf.apply_fill(fill(OCC_A, -1, 0.00, et(2026, 9, 30, 11, 0)), fill_key="out")
    halt = DrawdownHalt(tmp_path / "drawdown_halt.json")
    halt.arm(float_state(pf, CFG), dt.datetime(2026, 9, 30, 15, 0, tzinfo=dt.UTC))
    buf = io.StringIO()
    with redirect_stdout(buf):
        drawdown.main(["--clear", "--by", "test"], halt=halt)
    text = buf.getvalue()
    assert "python -m tbot.capital" in text
    assert "Do NOT lower TBOT_CAPITAL" in text
    assert "archive or roll the trade ledger" not in text


def test_a_ledger_with_events_replayed_to_a_different_streak(tmp_path):
    """The streak read off a REPLAYED ledger with events equals the live book's."""
    conn = connect(tmp_path / "x.sqlite3")
    migrate(conn)
    record_capital_events(conn, [stored_event(
        kind="deposit", cents=50000, recorded_at=SUN_AFTER)])
    live = Portfolio(starting_cash=1000.0)
    _two_losing_days(live)
    live.apply_capital_event(applied("deposit", 50000, recorded_at=SUN_AFTER, key="fixed"))
    # Rebuild the same fills + events from the ledger.
    replayed = Portfolio(starting_cash=1000.0)
    _two_losing_days(replayed)
    from tbot.storage.capital import applied_of, judge, load_capital_events

    for ev in judge(load_capital_events(conn, strict=True)).usable:
        replayed.apply_capital_event(applied_of(ev))
    assert [d.as_json() for d in losing_streak(replayed, CFG).days] == [
        d.as_json() for d in losing_streak(live, CFG).days]
    assert losing_streak(replayed, CFG).breached
