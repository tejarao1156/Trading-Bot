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

Nothing here touches the network. The venue is a scripted fake whose row shape
is copied from the live ``list_order_history`` response recorded above.
"""
import datetime as dt
import logging

import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import (
    CLEAR_ABSENT_UNSETTLED_ENV,
    UNSETTLED_ABSENT_CONFIRMATIONS,
    UNSETTLED_REPEAT_EVERY,
    WebullBroker,
    client_order_id,
)
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side

TRADING_TS = dt.datetime(2026, 9, 22, 11, 4, tzinfo=ET)
KEY = "entry|2026-09-22|TSLA260925P00360000:sell:1|1|0.99#0"
COID = client_order_id(KEY)
CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


# --------------------------------------------------------------- the fixtures
def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260925P00360000", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="P", strike=360.0,
        bid=0.97, ask=1.01, bid_size=40, ask_size=40, last=0.99, volume=900,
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
                id_field: str = "client_order_id") -> dict:
    """One row in the shape the live venue actually answers with.

    Copied from the ``list_order_history`` response for
    ``ccb1f0c88676e11d445d341b92fdddd7`` read on 2026-09-22: the client order id
    at the top **and** on the nested record, the status two levels down under
    ``orders[0].status``, and the legs three levels down. Flattening any of that
    is how ``reconcile`` came to report "0 order(s)" over a book with 71 in it
    (commit 62a0501), and the register must be read through the same descent
    rather than through a second, flatter reader.
    """
    return {
        id_field: coid,
        "combo_type": "NORMAL",
        "combo_order_id": "10G034004RB5EAM970D834C088",
        "orders": [{
            "symbol": "TSLA",
            "side": "BUY",
            "status": status,
            id_field: coid,
            "order_type": "LIMIT",
            "instrument_type": "OPTION",
            "order_id": "10G034004RB5EAM970D834C088",
            "total_quantity": "1",
            "filled_quantity": filled,
            "avg_filled_price": "0.99" if filled != "0" else "",
            "filled_time": "1790094090",
            "limit_price": "1.01",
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


def lost_order(venue: FakeVenue) -> WebullBroker:
    """An adapter holding exactly one id it could not settle.

    Built the way the live one was: the place reached the venue, every poll
    raised and the cancel raised, so ``submit`` raised and registered the id.
    """
    venue._details = RuntimeError("502 Bad Gateway")
    venue._cancel = RuntimeError("502 Bad Gateway")
    b = broker(venue)
    with pytest.raises(BrokerError):
        b.submit(intent(), KEY)
    assert b._unsettled == {COID}, "the fixture did not reach the register"
    venue._details = None
    venue._cancel = None
    return b


def errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR and "webull" in r.getMessage()]


def warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and "webull" in r.getMessage()]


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
    """
    venue = FakeVenue()
    b = lost_order(venue)
    caplog.clear()

    with caplog.at_level(logging.INFO):
        for _ in range(3 * UNSETTLED_REPEAT_EVERY):
            b.reconcile()

    assert not errors(caplog), \
        "the flat repeating ERROR is back; severity that cries wolf is a defect"
    outstanding = [m for m in warnings(caplog) if "still unsettled" in m]
    assert len(outstanding) == 3, outstanding
    assert b._unsettled == {COID}, "silence is not evidence; the id must stay"


# --------------------------------------------- what settling must not give away
def test_a_settled_ghost_left_the_register_and_took_the_duplicate_guard_with_it(
        caplog):
    """Clearing the id without recording the order is a second live order.

    ``_unsettled`` is not what stops a duplicate -- ``_by_key`` is. A settlement
    that merely discarded the id would let the next submit of the same decision
    place a *second* order under the same client order id, which is precisely
    the duplicate the whole idempotency scheme exists to refuse and strictly
    worse than the stale alarm being cured.

    So the settled order goes through ``_record``, and the proof is that the
    next submit of that decision reaches the venue's ``place_order`` not at all.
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


# ------------------------------------------ what the settled order carries back
def test_a_stranded_partial_fill_was_rediscovered_without_the_spread_it_crossed(
        caplog):
    """The second cost of a one-way register, and it is a money one.

    An order that partially filled and then could not be cancelled strands its
    id. The fill is real. Until now the only way it reached the book was
    ``_describe_foreign``, whose intent is a placeholder with a one-cent limit
    and NaN quotes -- so ``leg.quote.spread`` is ``None``, ``spread_at_fill`` is
    ``None``, and ``Portfolio.apply_fill`` accumulates no friction for it. R7's
    daily friction budget degenerates into a per-trade cap and the lesson
    records a cost of zero.

    Settling it as **ours** rebuilds it off the engine's own intent, so the fill
    carries the spread of the book the decision was actually priced against.
    """
    venue = FakeVenue(history=Resp(
        {"data": [history_row("FILLED", filled="1")]}))
    b = lost_order(venue)

    found = b.reconcile()

    mine = [o for o in found if o.order_id == COID]
    assert len(mine) == 1, found
    order = mine[0]
    assert not order.discovered, "recovered as a stranger's order"
    assert order.idempotency_key == KEY
    assert order.fills and order.fills[0].spread_at_fill == pytest.approx(0.04), \
        "the recovered fill crossed a spread and reported none"
    assert order.fills[0].venue == "webull"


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
