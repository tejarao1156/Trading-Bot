"""The unsettled register could be written to and never read back.

``WebullBroker._unsettled`` holds the client order id of every order this
process sent and then lost track of -- the place, the poll *and* the cancel all
failed -- and while an id is in it, a second placement of that decision is
refused. That refusal is right. What was wrong is that **nothing could ever take
an id out again**, while ``reconcile`` read the open book and the order history
on every single cycle and walked every row without once checking them against
the register. It then logged, at ERROR, once a minute, for ever:

    ``N order(s) from this session were never settled and are not in the book``

**Measured on the live account on 2026-09-22**, read-only, with the adapter's
own readers. Three ids have ever been in that register and all three outcomes
are represented:

===================================  =====================================
``234bf9906119c4781a8504d7023477af``  FILLED, 1 contract. Real position.
``d38037d28dd4b82975069b43c17a2037``  HTTP 417 ``Order not present``. Ghost.
``ccb1f0c88676e11d445d341b92fdddd7``  CANCELLED, 0 of 1 filled.
===================================  =====================================

The last of those was the live alarm: 72 identical ERROR lines between 11:04 and
12:16, about an order ``list_order_history`` returned on every one of those
cycles and ``get_order_detail`` answered HTTP 200 CANCELLED for throughout. It
was not, as the brief that commissioned this said, an order the venue had no
knowledge of: ``_read_open_rows`` reads ``list_order_open`` alone, and a
cancelled order is *supposed* to be absent from the open book. Absence from the
open book is what a finished order looks like, which is why declaring one dead
on that evidence is the mistake ``UNSETTLED_ABSENT_CONFIRMATIONS`` guards.

**And the way a fix for it goes wrong.** The first draft settled an order into
``_orders`` under the *engine's* key with ``discovered=False``, which changed
the identity ``reconcile`` had already emitted it under. One order, two cycles,
two key families: ``Engine._fill_key_base`` short-circuits on ``not
order.discovered`` before the ledger join runs, ``_unbooked_deltas`` finds
nothing to collide with, and the venue's 2 contracts became 3 in the book --
after which ``_arm_protection`` rests a standing sell for a quantity the account
does not hold. That is the second half of this file, and the rule it leaves
behind is one line: **the key an order's fills are booked under never changes
over that order's life.**

Nothing here touches the network. The venue is a scripted fake whose row shape
is copied from the live ``list_order_history`` response recorded above, and the
book is a real ``Portfolio`` moved by the real ``Engine._book_discovered``.
"""
import datetime as dt
import logging

import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import (
    CLEAR_ABSENT_UNSETTLED_ENV,
    RECONCILED_KEY_PREFIX,
    UNSETTLED_ABSENT_CONFIRMATIONS,
    UNSETTLED_REPEAT_EVERY,
    WebullBroker,
    client_order_id,
)
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult, Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio

TRADING_TS = dt.datetime(2026, 9, 22, 11, 4, tzinfo=ET)
KEY = "entry|2026-09-22|TSLA260925P00360000:sell:1|1|0.99#0"
COID = client_order_id(KEY)
OCC = "TSLA260925P00360000"
CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


# --------------------------------------------------------------- the fixtures
def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260925P00360000", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="P", strike=360.0,
        bid=0.99, ask=1.01, bid_size=40, ask_size=40, last=1.00, volume=900,
        open_interest=2500, iv=0.5, delta=-0.4, gamma=0.02, theta=-0.5,
        vega=0.25,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(**kw) -> OrderIntent:
    base = dict(
        legs=[Leg(quote=quote(), side=Side.BUY)],
        quantity=1, limit_price=1.01, submitted_at=TRADING_TS,
        profit_target=100.0,
    )
    base.update(kw)
    return OrderIntent(**base)


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


def history_row(status: str, *, filled: str = "0", coid: str = COID,
                id_field: str = "client_order_id", total: str = "1",
                filled_time: str | None = "1790094090") -> dict:
    """One row in the shape the live venue actually answers with.

    Copied from the ``list_order_history`` response for
    ``ccb1f0c88676e11d445d341b92fdddd7`` read on 2026-09-22: the client order id
    at the top **and** on the nested record, the status two levels down under
    ``orders[0].status``, and the legs three levels down. Flattening any of that
    is how ``reconcile`` came to report "0 order(s)" over a book with 71 in it
    (commit 62a0501), and the register must be read through the same descent
    rather than through a second, flatter reader.
    """
    record = {
        "symbol": "TSLA",
        "side": "BUY",
        "status": status,
        id_field: coid,
        "order_type": "LIMIT",
        "instrument_type": "OPTION",
        "order_id": "10G034004RB5EAM970D834C088",
        "total_quantity": total,
        "filled_quantity": filled,
        "avg_filled_price": "0.99" if filled != "0" else "",
        "filled_time": filled_time,
        "limit_price": "1.01",
    }
    if filled_time is None:
        # A venue that reports a fill and does not say when. Observed nowhere
        # yet, which is exactly why the adapter must not date it off the clock.
        record.pop("filled_time")
    return {
        id_field: coid,
        "combo_type": "NORMAL",
        "combo_order_id": "10G034004RB5EAM970D834C088",
        "orders": [{
            **record,
            "legs": [{
                "id": "10G034004RB5EAM970D834C088",
                "quantity": "1",
                "side": "BUY",
                "symbol": "TSLA",
                "option_type": "PUT",
                "option_expire_date": "2026-09-25",
                "strike_price": "360.00",
            }],
        }],
    }


class FakeVenue:
    """A scripted ``OrderOperationV3``. Records everything it was asked."""

    def __init__(self, *, place=None, details=None, cancel=None,
                 open_orders=None, history=None):
        self._place = place if place is not None else Resp(
            {"orders": [{"order_status": "SUBMITTED", "order_id": "WB-1"}]})
        self._details = details
        self._cancel = cancel
        self.open_orders = (open_orders if open_orders is not None
                            else Resp({"data": []}))
        self.history = history if history is not None else Resp({"data": []})
        self.placed: list[dict] = []
        self.cancelled: list[str] = []
        self.history_calls = 0

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        self.placed.append(new_orders[0])
        return self._answer(self._place)

    def get_order_detail(self, account_id, client_order_id):
        return self._answer(self._details)

    def cancel_order(self, account_id, client_order_id):
        self.cancelled.append(client_order_id)
        return self._answer(self._cancel)

    def list_order_open(self, account_id, pagination_key=None):
        return self._answer(self.open_orders)

    def list_order_history(self, account_id, **kw):
        self.history_calls += 1
        return self._answer(self.history)


def broker(venue: FakeVenue, **kw) -> WebullBroker:
    ticks = iter(range(100_000))
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)),
                sleep=lambda _s: None)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def lost_order(venue: FakeVenue, *, decision: OrderIntent | None = None,
               key: str = KEY) -> WebullBroker:
    """An adapter holding exactly one id it could not settle.

    Built the way the live one was: the place reached the venue, every poll
    raised and the cancel raised, so ``submit`` raised and registered the id.
    """
    venue._details = RuntimeError("502 Bad Gateway")
    venue._cancel = RuntimeError("502 Bad Gateway")
    b = broker(venue)
    with pytest.raises(BrokerError):
        b.submit(decision if decision is not None else intent(), key)
    assert b._unsettled == {client_order_id(key)}, \
        "the fixture did not reach the register"
    venue._details = None
    venue._cancel = None
    return b


def errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR and "webull" in r.getMessage()]


def warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and "webull" in r.getMessage()]


# ------------------------------------------- the book, not just the adapter
def _ladder_at_full() -> CapabilityLadder:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(TRADING_TS.astimezone(dt.UTC),
                                          content_ts=TRADING_TS.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(TRADING_TS, market_open=True)
    ladder.evaluate(TRADING_TS, market_open=True)
    return ladder


class Book:
    """The real ``Engine._book_discovered`` over a real ``Portfolio``.

    The adapter's own assertions cannot see the defect this file's blocking
    finding is about: reconcile returned a perfectly well-formed order on both
    cycles and the damage was done one layer up, where
    ``Engine._fill_key_base`` turns the order's identity into the key its fills
    are booked under. So the money question -- *how many contracts does the book
    hold* -- is asked of the engine that answers it live, with nothing stubbed
    between the adapter and ``Portfolio.apply_fill``.

    ``propose`` returns nothing and there are no exit rules, so discovery is the
    only thing that can move this book.
    """

    def __init__(self, broker_: WebullBroker, *, cash: float = 5000.0):
        self.portfolio = Portfolio(starting_cash=cash)
        self.snapshot = ChainSnapshot(
            source="cboe_delayed", snapshot_ts=TRADING_TS, ingest_ts=TRADING_TS,
            spot=360.0, quotes=[quote()])
        self.engine = Engine(
            ladder=_ladder_at_full(), portfolio=self.portfolio, broker=broker_,
            config=load_config(env={}), fetch_news=lambda now: [],
            fetch_chain=lambda now: self.snapshot,
            propose=lambda snap, clusters, result: [], marks=lambda: {},
            dry_run=False, exit_rules=None)
        self.broker = broker_

    def reconcile(self) -> float:
        """One cycle's reconcile, booked. Returns the contracts now held."""
        result = CycleResult(at=TRADING_TS, level=Level.L4_FULL,
                             market_open=True)
        self.engine._book_discovered(list(self.broker.reconcile() or []),
                                     result, TRADING_TS, self.snapshot)
        held = self.portfolio.positions.get(OCC)
        return float(held.quantity) if held is not None else 0.0


# --------------------------------------------------- the alarm that never ended
def test_an_order_the_venue_had_already_cancelled_alarmed_for_ever(caplog):
    """The row that answered the question was in reconcile's own hand.

    ``reconcile`` reads ``list_order_open`` and ``list_order_history`` every
    cycle, and the history carried this order, CANCELLED, on every one of them.
    It walked the row, described it, and then logged the register's ERROR
    anyway, because the two had never been introduced.

    Live: 72 of that ERROR line between 11:04 and 12:16 on 2026-09-22 for
    ``ccb1f0c88676e11d445d341b92fdddd7``.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    venue.history = Resp({"data": [history_row("CANCELLED")]})
    caplog.clear()      # submit's own first-sighting ERROR is not under test

    with caplog.at_level(logging.INFO):
        b.reconcile()

    assert b._unsettled == set(), \
        "the venue said CANCELLED and the register did not listen"
    assert not errors(caplog), \
        "a settled order is information, not an emergency"
    settled = [m for m in warnings(caplog) if "is settled" in m]
    assert len(settled) == 1 and "CANCELLED" in settled[0], settled

    caplog.clear()
    with caplog.at_level(logging.INFO):
        for _ in range(5):
            b.reconcile()
    assert not errors(caplog), "the alarm came back on a later cycle"


def test_the_alarm_repeated_every_sixty_seconds_until_nobody_read_it(caplog):
    """An ERROR once a cycle for ever is how 56,669 warnings went unread.

    The unresolvable case -- the venue answers, says nothing about this order,
    and the switch that would declare it dead is off -- must still be reported.
    What it must not do is shout on every one of the 390 cycles in a session.

    ``submit`` keeps the first sighting at ERROR, because that is the moment it
    matters. What follows is one WARNING every
    :data:`UNSETTLED_REPEAT_EVERY` reconciles.

    **Written free of the constant it guards, and that is not fussiness.** The
    first draft looped ``range(3 * UNSETTLED_REPEAT_EVERY)`` and asserted
    exactly three lines, so dropping the constant to 1 -- which is the very
    defect this test is named after, a line on every single cycle -- moved the
    loop and the expectation together and the test stayed green. A reviewer
    mutated it and got 16 passed, 0 failed. A guard that travels with the thing
    it guards is decoration, and this is the sixth one found in this repository.

    Twelve reconciles is a fixed number: at any sane cadence that is one
    reminder, or two if the window happens to straddle. At a cadence of one it
    is twelve, which is the defect, in one session's worth of 390 cycles.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    caplog.clear()

    with caplog.at_level(logging.INFO):
        for _ in range(12):
            b.reconcile()

    assert not errors(caplog), \
        "the flat repeating ERROR is back; severity that cries wolf is a defect"
    outstanding = [m for m in warnings(caplog) if "still unsettled" in m]
    assert 1 <= len(outstanding) <= 2, \
        f"12 reconciles produced {len(outstanding)} reminders: {outstanding}"
    assert UNSETTLED_REPEAT_EVERY >= 5, \
        "the cadence is what makes this a reminder rather than an alarm"
    assert b._unsettled == {COID}, "silence is not evidence; the id must stay"


# --------------------------------------------- what settling must not give away
def test_a_settled_ghost_left_the_register_and_took_the_duplicate_guard_with_it(
        caplog):
    """Clearing the id without recording the order is a second live order.

    ``_unsettled`` is not what stops a duplicate -- the record of the decision
    is. A settlement that merely discarded the id would let the next submit of
    the same decision place a *second* order under the same client order id,
    which is precisely the duplicate the whole idempotency scheme exists to
    refuse and strictly worse than the stale alarm being cured.

    So the settled order goes through ``_recover``, which files the decision in
    ``_recovered``, and the proof is that the next submit of that decision
    reaches the venue's ``place_order`` not at all. Nothing executed here, so
    the order itself is what comes back, under the engine's own key: there are
    no fills to book, ``_attempt_settled`` retires the key, and the next
    proposal of that decision goes through under ``#n+1``. When something *has*
    executed the answer is different and
    ``test_a_filled_order_recovered_from_the_register_was_handed_back_to_submit``
    is why.
    """
    venue = FakeVenue(history=Resp({"data": [history_row("CANCELLED")]}))
    b = lost_order(venue)
    placed_before = len(venue.placed)

    b.reconcile()
    again = b.submit(intent(), KEY)

    assert len(venue.placed) == placed_before, \
        "the same decision was placed a second time"
    assert again.is_terminal and again.status is OrderStatus.CANCELLED
    assert again.idempotency_key == KEY, \
        "the engine's own key, so _attempt_settled can retire it"
    assert not again.discovered, \
        "our own order, not a stranger's; the fill key must be the submit key"


def test_an_order_still_working_at_the_venue_was_quietly_downgraded(caplog):
    """Do not fix a noisy ERROR by making every case a WARNING.

    A live order at the venue with nothing in this process watching it is the
    one case the register is actually for. It keeps its ERROR, on every cycle,
    and it is never cleared -- neither by the absence counter, which it resets,
    nor by anything else.
    """
    venue = FakeVenue(open_orders=Resp({"data": [history_row("SUBMITTED")]}))
    b = lost_order(venue)
    caplog.clear()

    with caplog.at_level(logging.INFO):
        for _ in range(UNSETTLED_ABSENT_CONFIRMATIONS + 2):
            b.reconcile()

    assert b._unsettled == {COID}, "a working order was cleared"
    shouted = [m for m in errors(caplog) if "STILL WORKING" in m]
    assert len(shouted) == UNSETTLED_ABSENT_CONFIRMATIONS + 2, shouted


def test_an_order_open_and_in_history_read_as_finished(caplog):
    """Working beats finished when the venue says both.

    ``reconcile`` concatenates the open book and then the history, and a venue
    that carries one order in both is a venue still working it. The lookup takes
    the *first* row, which is the open one, so the reading stays conservative
    instead of depending on which endpoint was asked last.
    """
    venue = FakeVenue(open_orders=Resp({"data": [history_row("SUBMITTED")]}),
                      history=Resp({"data": [history_row("CANCELLED")]}))
    b = lost_order(venue)

    b.reconcile()

    assert b._unsettled == {COID}, \
        "a terminal history row overrode a live open-book row"


# ------------------------------------------------- the inference from silence
def test_an_order_the_venue_never_heard_of_alarmed_for_ever(caplog, monkeypatch):
    """The true ghost: ``d38037d2...``, HTTP 417 ``Order not present``.

    It was never at the venue, it cost two refused re-proposals on 2026-09-21
    (``refusing to place a second order for this decision``, 14:17:53 and
    14:18:49), and nothing could ever retire it.

    It is retired only on the venue's sustained silence across **both**
    endpoints, and only with the switch armed.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)
    caplog.clear()

    with caplog.at_level(logging.INFO):
        for _ in range(UNSETTLED_ABSENT_CONFIRMATIONS - 1):
            b.reconcile()
        assert b._unsettled == {COID}, "cleared before the evidence was in"
        b.reconcile()

    assert b._unsettled == set()
    gone = [m for m in warnings(caplog) if "is gone" in m]
    assert len(gone) == 1, gone
    assert "Nothing was booked" in gone[0], \
        "clearing a ghost must say that it invented no fill"


def test_a_single_clean_read_declared_an_order_dead(monkeypatch):
    """"A bounded number of confirmations" has to be more than one.

    This test is deliberately **not** written in terms of
    ``UNSETTLED_ABSENT_CONFIRMATIONS``. Its neighbour above loops
    ``range(UNSETTLED_ABSENT_CONFIRMATIONS - 1)`` and therefore passes happily
    if the constant is dropped to 1 -- which was found by mutating the constant
    and watching that test pass with the bound gone. A guard that moves with the
    thing it guards is decoration.

    One cycle in which the venue answered and did not mention an order is a
    single observation of an asynchronous venue. It is not evidence that an
    order the desk placed does not exist, and acting on it makes the desk place
    a duplicate.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)

    b.reconcile()

    assert b._unsettled == {COID}, \
        "one answered cycle was taken as proof the venue has no such order"
    assert UNSETTLED_ABSENT_CONFIRMATIONS >= 2, \
        "the bound is what makes this an inference rather than a guess"


def test_a_new_capability_arrived_armed(monkeypatch):
    """The PRD's requirement zero, against the half of this that is a guess.

    Declaring an order dead on silence is an inference. If it is wrong the
    adapter forgets a real working order and the desk places a duplicate. So it
    ships **off**, and the switch arms it rather than disarming it.

    The other half -- believing the venue's own terminal record -- is a safety
    default and is deliberately not switched; ``test_an_order_the_venue_had_
    already_cancelled_alarmed_for_ever`` runs with no environment set at all.
    """
    monkeypatch.delenv(CLEAR_ABSENT_UNSETTLED_ENV, raising=False)
    venue = FakeVenue()
    b = lost_order(venue)

    for _ in range(4 * UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()

    assert b._unsettled == {COID}, "a new capability arrived armed"


def test_the_switch_was_read_somewhere_that_does_not_act(monkeypatch):
    """One switch, and it reaches the code that acts. Both directions, one id.

    ``protective_orders_enabled`` reached nothing for four days while
    ``/api/protection`` reported ``armed: true``. The cure is not a comment: it
    is a test that flips the value and watches the behaviour follow, on the same
    adapter, with nothing else changed.
    """
    venue = FakeVenue()
    b = lost_order(venue)

    monkeypatch.delenv(CLEAR_ABSENT_UNSETTLED_ENV, raising=False)
    for _ in range(UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()
    assert b._unsettled == {COID}, "off did not reach the actor"

    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "yes")
    b.reconcile()
    assert b._unsettled == set(), "on did not reach the actor"


# ------------------------------------------------- unknown is not absent
def test_a_venue_that_could_not_be_read_counted_as_a_venue_with_no_record(
        monkeypatch):
    """The failure that would be strictly worse than the bug being fixed.

    If an unreadable history advanced the absence count, a venue that hiccuped
    for three cycles would make the adapter forget a real working order and the
    desk would place a duplicate. Absence is counted only on a cycle where
    ``list_order_open`` *and* ``list_order_history`` both answered.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue(history=RuntimeError("502 Bad Gateway"))
    b = lost_order(venue)

    for _ in range(5 * UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()

    assert b._unsettled == {COID}, \
        "an unreachable venue was read as a venue with no record"


def test_a_skipped_history_read_counted_as_a_venue_with_no_record(monkeypatch):
    """The same hole, reached the other way: the budget, not an exception.

    ``reconcile`` drops the history read when under
    ``RECONCILE_HISTORY_BUDGET_S`` of cycle budget is left. That is a cycle that
    did not ask, and a cycle that did not ask has learned nothing.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)
    b.set_cycle_budget(0.5)

    for _ in range(5 * UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()

    assert venue.history_calls == 0, "the fixture did not skip the history"
    assert b._unsettled == {COID}, \
        "a read that was never made was counted as a venue with no record"


def test_a_row_naming_our_order_under_an_unread_field_read_as_no_record(
        monkeypatch):
    """Matching on ``client_order_id`` is matching on a spelling.

    A row carrying our id under a field name outside ``_CLIENT_ID_FIELDS`` reads
    as no match at all, and three of those in a row would declare a live order
    dead. So the absence test also asks the cruder question no spelling can
    dodge: does this id appear anywhere in the answer, under any name.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue(open_orders=Resp(
        {"data": [history_row("SUBMITTED", id_field="clientOrderIdV4")]}))
    b = lost_order(venue)

    for _ in range(5 * UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()

    assert b._unsettled == {COID}, \
        "the venue was talking about this order and it was declared gone"


def test_an_id_that_is_a_prefix_of_another_manufactured_a_mention(monkeypatch):
    """``_mentions`` compares whole values, and nothing checked that it does.

    The crude question -- "does this id appear anywhere in the answer, under any
    field name" -- is asked against whole string values rather than as a
    substring search of the serialised body, and the docstring says so. A
    reviewer turned that comparison into ``in`` and killed none of the sixteen
    tests, because no fixture had ever put a *longer* string carrying the id
    into a row.

    The direction is conservative -- a manufactured mention keeps an id rather
    than clearing one -- so this is not the money case its neighbours are. It is
    here because a property stated in a docstring and guarded by nothing is the
    thing this repository keeps finding out about the hard way. The venue here
    is talking about somebody else's order that happens to start with our id.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)
    venue.open_orders = Resp({"data": [history_row("SUBMITTED",
                                                   coid=COID + "ff")]})

    for _ in range(UNSETTLED_ABSENT_CONFIRMATIONS):
        b.reconcile()

    assert b._unsettled == set(), \
        "a longer id that merely starts with ours was read as the venue " \
        "naming our order, so it can never be retired"


def _silently(b: WebullBroker, times: int) -> None:
    """``times`` conclusive reads in which the venue answers and says nothing."""
    for _ in range(times):
        b.reconcile()


@pytest.mark.parametrize("inconclusive", ["history unreadable",
                                          "history skipped for budget",
                                          "named under an unread field",
                                          "still working at the venue"])
def test_three_non_consecutive_silences_declared_a_live_order_dead(
        monkeypatch, inconclusive):
    """Consecutive means consecutive. The count resets; it does not merely pause.

    The three tests above this one assert that an inconclusive cycle does not
    *advance* the count. A reviewer mutated each ``context.absences = 0`` to
    ``pass`` and all sixteen tests in this file still passed, because every one
    of those fixtures is **permanently** inconclusive -- the counter never holds
    a non-zero value for a reset to clear. The reset was real in the code and
    guarded by nothing.

    So this interleaves. Silent conclusive reads up to one short of the bound,
    then one cycle that is not conclusive, then that many silent reads again.
    The order must survive every one of them, because they were never
    :data:`UNSETTLED_ABSENT_CONFIRMATIONS` in a row.

    What it costs to get wrong, with the switch armed: a real working order is
    forgotten during an intermittent window, the refusal in ``submit`` lifts,
    and the engine places a **second** order for a decision the venue is already
    holding. A duplicate is strictly worse than the alarm this whole change
    cures, which is why the asymmetry points this way.

    Reached four different ways, because the reset lives in four branches and a
    test that only ever exercises one of them is three quarters decoration.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)
    quiet = Resp({"data": []})

    _silently(b, UNSETTLED_ABSENT_CONFIRMATIONS - 1)
    assert b._unsettled == {COID}, "cleared before the interleaving began"

    if inconclusive == "history unreadable":
        venue.history = RuntimeError("502 Bad Gateway")
        b.reconcile()
        venue.history = quiet
    elif inconclusive == "history skipped for budget":
        b.set_cycle_budget(0.5)
        b.reconcile()
        b.set_cycle_budget(30.0)
    elif inconclusive == "named under an unread field":
        venue.open_orders = Resp(
            {"data": [history_row("SUBMITTED", id_field="clientOrderIdV4")]})
        b.reconcile()
        venue.open_orders = quiet
    else:
        venue.open_orders = Resp({"data": [history_row("SUBMITTED")]})
        b.reconcile()
        venue.open_orders = quiet

    _silently(b, UNSETTLED_ABSENT_CONFIRMATIONS - 1)

    assert b._unsettled == {COID}, (
        f"a cycle that was {inconclusive} left the absence count standing, so "
        f"{UNSETTLED_ABSENT_CONFIRMATIONS} non-consecutive silences declared a "
        f"live order dead")


def test_an_id_with_no_decision_beside_it_took_the_cycle_down(caplog,
                                                              monkeypatch):
    """The defensive branch, exercised rather than asserted about.

    ``_remember_unsettled`` is the only writer of ``_unsettled``, and it always
    writes the decision beside the id -- so an id without one should not exist.
    "Should not exist" is not a reason to leave a branch unrun: if it is ever
    reached, ``_settle_one`` would otherwise hand ``None`` to
    ``_placed_from_row`` as an intent, the register's whole resolution would
    raise into ``_settle_unsettled``'s catch, and every id in it would stay held
    for the rest of the session with one exception line to say why.

    It also carries the count reset its three siblings carry, and that half is
    interleaved for the same reason
    ``test_three_non_consecutive_silences_declared_a_live_order_dead`` is: a
    fixture where the venue *always* answers can never hold a non-zero count for
    the reset to clear, so it proves nothing about the reset. Silences up to one
    short of the bound, one cycle in which the venue names the order, then that
    many silences again -- and the id has to survive all of them.
    """
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = broker(venue)
    b._unsettled.add(COID)          # no `_unsettled_context` entry, by design

    _silently(b, UNSETTLED_ABSENT_CONFIRMATIONS - 1)
    assert b._unsettled_context[COID].absences == \
        UNSETTLED_ABSENT_CONFIRMATIONS - 1, "the fixture never counted"

    venue.history = Resp({"data": [history_row("CANCELLED")]})
    with caplog.at_level(logging.INFO):
        for _ in range(UNSETTLED_REPEAT_EVERY):
            b.reconcile()
    venue.history = Resp({"data": []})

    _silently(b, UNSETTLED_ABSENT_CONFIRMATIONS - 1)

    messages = [r.getMessage() for r in caplog.records]
    assert b._unsettled == {COID}, \
        "an id with no decision beside it cannot be recorded, so it is kept"
    assert not any("could not be resolved" in m for m in messages), \
        "the register raised on a row it could not rebuild an order from"
    assert any("no longer holds the decision it was placed under" in m
               for m in messages), messages


# ================================= the key a fill is booked under never moves
KEY_2X = "entry|2026-09-22|TSLA260925P00360000:sell:2|2|0.99#0"
COID_2X = client_order_id(KEY_2X)


def test_a_partial_fill_booked_as_a_stranger_was_booked_again_as_ours():
    """One order, two cycles, two key families -- and three contracts booked.

    The first draft of this register settled an order into ``_orders`` under the
    **engine's** key with ``discovered=False``, so the identity reconcile
    emitted it under changed the moment the venue said FILLED. That is the one
    thing about a discovered order that may never change.

    The sequence, and it needs no partial-fill exotica -- ``PENDING_CANCEL``
    maps to ACCEPTED in this very adapter, so a cancel that lands after a fill
    reaches it on a quantity-1 order too:

    * cycle 1, the venue reports the order PARTIAL_FILLED 1 of 2. Not terminal,
      so not settled; ``_describe_foreign`` emits it and ``_book_discovered``
      books 1 contract under ``venue-fill|webull|<coid>:0:1``.
    * cycle 2, the venue reports it FILLED 2 of 2. It settles. Emitted as
      *ours*, ``Engine._fill_key_base`` short-circuits on ``not
      order.discovered`` before the ledger join ever runs, ``_unbooked_deltas``
      finds nothing already booked under the new base, and the full cumulative
      2 goes in again.

    Measured, real ``Engine._book_discovered``, real ``Portfolio``: the venue
    executed 2 and the book held **3**. ``_arm_protection`` and ``_run_exits``
    both size the sell off the book, so a standing sell for 3 rests against 2
    held -- a naked short of 1 with unbounded loss, which is the R12 position
    that comment block exists to prevent.
    """
    venue = FakeVenue()
    b = lost_order(venue, decision=intent(quantity=2), key=KEY_2X)
    book = Book(b)

    venue.open_orders = Resp({"data": [
        history_row("PARTIAL_FILLED", filled="1", total="2", coid=COID_2X)]})
    assert book.reconcile() == 1.0, "the stranded partial fill was not booked"

    venue.open_orders = Resp({"data": []})
    venue.history = Resp({"data": [
        history_row("FILLED", filled="2", total="2", coid=COID_2X)]})
    held = book.reconcile()

    assert held == 2.0, (
        f"the venue executed 2 contracts and the book holds {held}; the "
        f"settlement changed the key its fills are booked under")
    assert sorted(book.portfolio._seen_fills) == [
        f"venue-fill|webull|{COID_2X}:0:1",
        f"venue-fill|webull|{COID_2X}:0:2",
    ], "two key families for one venue order"


def test_a_settled_order_changed_the_identity_reconcile_reported_it_under():
    """The adapter-level statement of the same rule, with no engine in it.

    ``Engine._fill_key_base`` reads exactly two things off a discovered order --
    ``discovered`` and, through the ledger, ``order_id`` -- and derives the book
    key from them. So the adapter's contract is that those never move over an
    order's life, whatever the venue says on a later cycle. Asserted here
    directly, because the booking test above can only fail once the damage is
    already a number.
    """
    venue = FakeVenue(open_orders=Resp(
        {"data": [history_row("PARTIAL_FILLED", filled="1", total="2",
                              coid=COID_2X)]}))
    b = lost_order(venue, decision=intent(quantity=2), key=KEY_2X)

    first = next(o for o in b.reconcile() if o.order_id == COID_2X)
    assert first.discovered and first.idempotency_key.startswith(
        RECONCILED_KEY_PREFIX), first.idempotency_key

    venue.open_orders = Resp({"data": []})
    venue.history = Resp({"data": [
        history_row("FILLED", filled="2", total="2", coid=COID_2X)]})
    second = next(o for o in b.reconcile() if o.order_id == COID_2X)

    assert (second.discovered, second.idempotency_key) == \
        (first.discovered, first.idempotency_key), \
        "the settlement renamed an order the book had already taken fills from"
    assert second.status is OrderStatus.FILLED, \
        "the identity is pinned, not the contents: the row is re-read each cycle"


def test_a_filled_order_recovered_from_the_register_was_handed_back_to_submit():
    """``_by_key`` is a promise about who books the fills, not a place to park.

    An order recovered from the register has had its fills booked through
    ``Engine._book_discovered``, under the venue's key. ``submit`` returns from
    ``_by_key``, and what ``submit`` returns the engine runs
    ``Portfolio.apply_order`` over -- under the **engine's** key. Putting a
    recovered order that filled into ``_by_key`` therefore books every contract
    on it twice, one route each, with nothing raising.

    So the decision is refused instead, and the refusal says what actually
    happened rather than the old "may still be live at the venue and its state
    cannot be read", which stopped being true the moment the venue answered.
    What must never happen either way is a second placement.
    """
    venue = FakeVenue(history=Resp(
        {"data": [history_row("FILLED", filled="1")]}))
    b = lost_order(venue)
    placed_before = len(venue.placed)

    b.reconcile()
    with pytest.raises(BrokerError) as raised:
        b.submit(intent(), KEY)

    assert len(venue.placed) == placed_before, \
        "the same decision was placed a second time"
    assert "book them a second time" in str(raised.value), str(raised.value)
    assert KEY not in b._by_key, \
        "a recovered fill is booked by discovery; _by_key would book it again"


# ------------------------------------------ what the settled order carries back
def test_a_stranded_partial_fill_was_rediscovered_without_the_spread_it_crossed(
        caplog):
    """The second cost of a one-way register, and it is a money one.

    An order that filled and then could not be cancelled strands its id. The
    fill is real. Until now the only way it reached the book was
    ``_describe_foreign``, whose intent is a placeholder with a one-cent limit
    and NaN quotes, so ``leg.quote.spread`` is ``None`` and ``spread_at_fill``
    comes back ``None``.

    **What that cost is not what the first draft of this docstring said.** It
    claimed ``Portfolio.apply_fill`` accumulated no friction and the lesson
    recorded a cost of zero; the engine refutes that. ``Engine._with_a_spread``
    substitutes the current chain's spread and stamps
    ``Fill.spread_estimated=True``, and only when no quote can be found at all
    does it leave the number unset and raise a finding. The cost is therefore a
    friction figure *estimated off a later book* rather than a missing one --
    a modelled number where a measured one existed, which this repository's own
    rule on provenance forbids, but not a leak to zero. Saying otherwise is the
    reporting-bug-called-a-money-bug error, made about my own work.

    Settling it off the engine's own intent rebuilds the fill against the book
    the decision was actually priced against, so the spread is measured:
    ``spread_estimated`` is False and the number is the decision's own $0.02 (the fixture's
    spread, narrowed from $0.04 on 2026-10-05 so it clears the shipped cost gate).
    """
    venue = FakeVenue(history=Resp(
        {"data": [history_row("FILLED", filled="1")]}))
    b = lost_order(venue)

    found = b.reconcile()

    mine = [o for o in found if o.order_id == COID]
    assert len(mine) == 1, found
    order = mine[0]
    fill = order.fills[0]
    assert fill.spread_at_fill == pytest.approx(0.02), \
        "the recovered fill crossed a spread and reported none"
    assert not fill.spread_estimated, \
        "a spread the decision measured was re-labelled as an estimate"
    assert fill.venue == "webull"
    # The identity is the venue's, because the engine never received this order
    # from `submit` and so never booked it. See the three tests above.
    assert order.discovered and order.idempotency_key.startswith(
        RECONCILED_KEY_PREFIX), order.idempotency_key


def test_a_recovered_fill_was_dated_by_the_cycle_that_found_it():
    """A fill's day comes from the fill, never from the clock that read it.

    ``Engine._charge_discovered_entry`` buckets the entry budget with
    ``market_date(fill.filled_at)``. An order lost at 15:58 Eastern and settled
    on the next morning's first reconcile would, if it were dated by the cycle,
    spend a budget that belongs to a session already over -- CLAUDE.md section
    1, and the reason ``_Unsettled.submitted_at`` is carried at all.

    Two readings, because the venue's own stamp must win when it has one and the
    decision's must be the fallback when it does not. Neither is ``self.now()``.
    """
    lost_at = dt.datetime(2026, 9, 21, 15, 58, tzinfo=ET)
    venue = FakeVenue()
    b = lost_order(venue, decision=intent(submitted_at=lost_at))

    venue.history = Resp({"data": [history_row("FILLED", filled="1")]})
    stamped = next(o for o in b.reconcile() if o.order_id == COID)
    assert stamped.fills[0].filled_at == dt.datetime.fromtimestamp(
        1790094090, dt.UTC), "the venue said when and was not believed"

    venue = FakeVenue()
    b = lost_order(venue, decision=intent(submitted_at=lost_at))
    venue.history = Resp({"data": [
        history_row("FILLED", filled="1", filled_time=None)]})
    undated = next(o for o in b.reconcile() if o.order_id == COID)

    assert undated.fills[0].filled_at == lost_at, \
        "a fill with no venue stamp was dated by the cycle that found it"
    assert market_date(undated.fills[0].filled_at) == dt.date(2026, 9, 21), \
        "the previous session's entry was charged against today's budget"


def test_the_unsettled_register_was_visible_only_in_a_log(caplog):
    """A log line is not a read path.

    While the register held an id the bot silently refused to place a decision,
    and the dashboard showed a green venue chip and nothing else.
    ``VenueHealth.detail`` is served by ``/api/webull`` and rendered beside that
    chip, so the count goes where the question is asked.
    """
    venue = FakeVenue()
    b = lost_order(venue)

    reading = b.health()
    assert reading.connected
    assert "1 order(s) unsettled" in reading.detail, reading.detail

    venue.history = Resp({"data": [history_row("CANCELLED")]})
    b.reconcile()
    assert "unsettled" not in b.health().detail, \
        "the panel still reports an order the venue has finished with"
    assert b._unsettled_context == {}, \
        "the id left the register and its decision stayed behind"


def test_the_register_reported_one_order_however_many_it_held():
    """Every fixture in this file held exactly one id, so nothing read the count.

    A reviewer replaced ``len(self._unsettled)`` with the literal ``1`` and
    killed none of the sixteen tests. Two stuck orders and a panel that says one
    is a dashboard lying quietly, which is the failure mode CLAUDE.md section 7
    is about: a reader that looks fine while the thing behind it is not.
    """
    other_key = "entry|2026-09-22|TSLA260925P00360000:sell:1|1|1.03#0"
    venue = FakeVenue()
    b = lost_order(venue)
    venue._details = RuntimeError("502 Bad Gateway")
    venue._cancel = RuntimeError("502 Bad Gateway")
    with pytest.raises(BrokerError):
        b.submit(intent(limit_price=1.03), other_key)
    venue._details = None
    venue._cancel = None

    assert len(b._unsettled) == 2, b._unsettled
    assert "2 order(s) unsettled" in b.health().detail, b.health().detail


def test_the_switch_was_armed_and_the_panel_looked_exactly_the_same(monkeypatch):
    """A read path before a write path, and the switch had only half of one.

    The register count reached ``/api/webull``; whether
    ``TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED`` was armed did not. Arming it means
    editing the launchd plist and reloading it, and **a plist edited without a
    reload is the exact failure that dropped ``TBOT_ALLOW_WEBULL`` on
    2026-09-21** and was not noticed until the next session ran a simulator over
    six real positions. Without this line an operator who armed the switch and
    forgot the reload sees an identical panel, and has to grep ``tbot.err.log``
    and wait up to ten reconciles to find out.
    """
    venue = FakeVenue()
    b = lost_order(venue)

    monkeypatch.delenv(CLEAR_ABSENT_UNSETTLED_ENV, raising=False)
    off = b.health().detail
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    on = b.health().detail

    assert off != on, "the panel reads the same armed and disarmed"
    assert "clearing off" in off, off
    assert "clearing armed" in on, on
    assert len(on) <= 180, "the read path pushed the line off the panel"


def test_a_long_failure_string_pushed_the_register_off_the_panel():
    """The count must survive the clip, not be clipped away by it.

    The live failure detail is an SDK exception wrapping a urllib3 message
    wrapping a socket error, and it is longer than the panel line. Appending the
    register after a clip that had already used the whole budget would put it
    past the 200 characters ``app._venue_status`` keeps.
    """
    venue = FakeVenue()
    b = lost_order(venue)

    reading = b._note_health(False, "x" * 500)

    assert "1 order(s) unsettled" in reading.detail
    assert len(reading.detail) <= 180, len(reading.detail)


def test_the_register_took_a_cycle_down_with_it(caplog):
    """A cycle never raises, and neither does a register.

    ``reconcile`` is the gate: its failure returns the cycle without trading. A
    bookkeeping error while resolving the register must not be able to do that,
    so the resolution is wrapped and a failure leaves every id held -- which is
    the conservative direction.
    """
    venue = FakeVenue(history=Resp({"data": [history_row("CANCELLED")]}))
    b = lost_order(venue)

    def boom(*_a, **_kw):
        raise RuntimeError("the register broke")

    b._settle_unsettled_inner = boom      # type: ignore[method-assign]

    with caplog.at_level(logging.INFO):
        b.reconcile()

    assert b._unsettled == {COID}, "a broken register cleared an id anyway"
    assert any("could not be resolved" in r.getMessage()
               for r in caplog.records)
