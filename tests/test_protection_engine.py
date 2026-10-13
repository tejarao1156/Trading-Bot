"""The standing sell, seen from the engine: one sell on a lot, never two.

Steps 1 and 3 built the identity, the five-word state and the transport. None
of it was called by anything. This is the wiring, and every test here is named
after a mistake the wiring can make -- because the mistakes are not symmetric.

Failing to place a protective order leaves a position exactly as unprotected as
it is today: managed by rules this process evaluates in memory once a cycle, and
by nothing at all if the process stops. Placing a *second* one is worse than
having none, because after the first fills the account is short an option it
does not own. So every ambiguity here resolves towards doing nothing, and these
tests are mostly proofs that nothing happened.
"""
import datetime as dt

import pytest

from tbot.broker.base import (
    Fill,
    Protection,
    ProtectionState,
    protection_from_rows,
    protection_state_for_word,
    protective_client_order_id,
    resting_sell_on,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import ChainSnapshot
from tbot.engine import PROTECTIVE_ORDERS_KEY, Engine
from tbot.market_calendar import ET
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_engine import make_engine
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)
OPENED = NOW - dt.timedelta(minutes=20)


@pytest.fixture()
def ladder():
    """A full-capability ladder, fed at the moment these tests run.

    ``tests.test_engine``'s fixture records its sources at 2026-09-03, which
    against a 2026-09-08 cycle is a dead critical source and pins the ladder at
    L2_DEFENSIVE -- exits run there, entries do not, and the arming test needs
    an entry.
    """
    from tbot.ops.health import CapabilityLadder, SourceRegistry

    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    stamp = NOW.astimezone(dt.UTC)
    for name in reg.sources:
        reg.get(name).record_success(stamp, content_ts=stamp)
    lad = CapabilityLadder(reg)
    lad.evaluate(NOW, market_open=True)
    lad.evaluate(NOW, market_open=True)
    return lad


class PlainVenue(SimulatedBroker):
    """The same venue, with none of the four protective methods.

    The baseline for "changes nothing": same name, same fills, same recorded
    call order, and no way to hold a standing sell -- which is exactly what
    ``SimulatedBroker`` is in production.
    """

    venue = "fake-venue"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.log: list[tuple] = []

    def submit(self, intent, idempotency_key):
        self.log.append(("submit", intent.legs[0].quote.occ_symbol,
                         "exit" if intent.meta.get("exit") else "entry"))
        return super().submit(intent, idempotency_key)

    def kinds(self) -> list[str]:
        return [row[0] for row in self.log]


_UNSUPPLIED: object = object()

_STATUS_WORD = {
    ProtectionState.WORKING: "SUBMITTED",
    ProtectionState.FILLED: "FILLED",
    ProtectionState.TERMINAL: "CANCELLED",
    ProtectionState.UNKNOWN: "A WORD THIS CODE HAS NEVER SEEN",
}


def venue_row(occ_symbol: str, p: Protection, *,
              contract_field: str = "occ_symbol") -> dict:
    """One open-order row, in the venue's spellings rather than ours.

    The fake stores *rows*, because that is what ``list_order_open`` returns and
    what both ``protection_from_rows`` and ``resting_sell_on`` are written
    against. Storing :class:`Protection` objects keyed by contract is how the
    first version of this file ended up kinder than the venue.

    ``contract_field`` is which field names the option. It is a parameter and
    not a constant because **no order of any type has ever been placed through
    this repository's venue adapter**, so the row a resting STOP_LOSS_LIMIT
    produces has never been seen -- and ``resting_sell_on`` says out loud that a
    row carrying the contract under a field name it does not read is its one
    false negative. ``_contract`` is the fake's own bookkeeping, read by nothing
    in ``src``.

    An absent price or quantity is an absent **field**, never a zero: unknown is
    not zero, and a row that spells "no value" as 0 must not be able to hand a
    ratchet a number to compare against.
    """
    row = {"client_order_id": p.client_order_id,
           "order_status": _STATUS_WORD[p.state],
           "_contract": occ_symbol,
           contract_field: occ_symbol,
           "side": "SELL"}
    if p.stop_price is not None:
        row["stop_price"] = p.stop_price
    if p.limit_price is not None:
        row["limit_price"] = p.limit_price
    if p.quantity is not None:
        row["quantity"] = p.quantity
    return row


class StandingSellVenue(SimulatedBroker):
    """A venue that keys its resting orders **the way the real one keys them**.

    The first version of this fake stored resting orders in a dict keyed by OCC
    symbol, so a second placement against one contract was refused by the
    dictionary itself. The real adapter keys by **client order id**, and only
    then asks :func:`tbot.broker.base.resting_sell_on` the cruder question. So
    every engine test here passed while the live path would have placed two
    sells on one lot the first time one position produced two ids -- and two
    sells on a one-lot is a naked short ``Portfolio.apply_fill`` refuses to
    book, so the venue and this book diverge permanently and in silence. A fake
    kinder than the venue turns a green suite into evidence of nothing, which
    is CLAUDE.md section 4 -- "the simulator is pessimistic by construction" --
    pointed the wrong way.

    So this holds venue **rows**, in one flat list, exactly as
    ``list_order_open`` returns them, and answers out of that list through the
    same pure readers the adapter uses:

    * :meth:`protection_state` is ``protection_from_rows``: it matches on the
      client order id and on nothing else, so a sell resting under a second id
      reads ``NONE`` here exactly as it does at the venue;
    * :meth:`protect` reproduces the adapter's order of checks -- the id check
      first, then ``resting_sell_on`` across the whole book, refusing on
      ``True`` and on ``None`` alike;
    * :meth:`release_protection` cancels **by client order id**, so a sell
      resting under a different id survives the cancel, as it would at a venue;
    * :meth:`reprice_protection` amends only the row that id addresses, and
      refuses to walk a stop down or to replace an order whose resting size the
      venue does not publish.

    It is a ``SimulatedBroker`` so that ``submit``, ``cancel`` and ``reconcile``
    behave exactly as the rest of the suite expects, plus the four protective
    methods the engine duck-types for. Every protective call and every
    submission is appended to :attr:`log` **in order**, because the ordering is
    what three of these tests are about.

    It is deliberately a subclass written here rather than a change to
    ``SimulatedBroker``. A protective order inside the simulator would not
    survive this process dying and must not pretend to, so the real simulator
    has none of these methods and every backtest and the Strategy Lab stay
    exactly as they were.
    """

    venue = "fake-venue"

    contract_field = "occ_symbol"
    """Which field of an open-order row names the option. See :func:`venue_row`
    and :class:`OpaqueRowVenue`."""

    def _row(self, occ_symbol: str, p: Protection) -> dict:
        return venue_row(occ_symbol, p, contract_field=self.contract_field)

    def __init__(self, *, resting: dict | None = None,
                 release_confirms: bool = True,
                 place_gives: ProtectionState = ProtectionState.WORKING,
                 read_raises: bool = False, **kw):
        super().__init__(**kw)
        self.log: list[tuple] = []
        self.rows: list[dict] = [self._row(occ, p)
                                 for occ, p in (resting or {}).items()]
        self.release_confirms = release_confirms
        self.place_gives = place_gives
        self.read_raises = read_raises
        self._filled: set[str] = set()

    # -- what the venue is actually holding, for the assertions -----------
    def resting_sell_on_contract(self, occ_symbol: str) -> bool | None:
        """The adapter's contract-level backstop, answered from the same rows.

        Mirrors `WebullBroker.resting_sell_on_contract`: one read of the open
        book, through the same pure `resting_sell_on`. A fake that answered
        this from a friendlier structure than `list_order_open` returns would
        hide exactly the defect it exists to expose.
        """
        if self.read_raises:
            return None
        return resting_sell_on(occ_symbol, self.rows, ok=True)

    def sells_on(self, occ_symbol: str) -> list[dict]:
        """Every row that could still sell this contract, whatever its id.

        The **count** is the assertion that matters, and it is the one a dict
        keyed by contract could never fail: two rows is a naked short the
        moment the first of them fills.
        """
        live = (ProtectionState.WORKING, ProtectionState.UNKNOWN)
        return [row for row in self.rows
                if row.get("_contract") == occ_symbol
                and (protection_state_for_word(row.get("order_status"))
                     or ProtectionState.UNKNOWN) in live]

    @property
    def resting(self) -> dict[str, Protection]:
        """A read-only view of the working rows, by contract.

        A *view*, rebuilt on every read and never the storage: keying the
        storage by contract is the mistake this class is named after. When the
        question is how many sells are on a lot, ask :meth:`sells_on`.
        """
        out: dict[str, Protection] = {}
        for row in self.rows:
            reading = protection_from_rows(
                row["client_order_id"], [row], self.now(), True,
                venue=self.venue)
            if reading.is_protected:
                out[row["_contract"]] = reading
        return out

    # -- the four methods that are not on the Broker ABC ------------------
    def _coid(self, occ: str, opened_at: dt.datetime) -> str:
        return protective_client_order_id(self.venue, occ, opened_at)

    def _reading(self, coid: str, state: ProtectionState) -> Protection:
        return Protection(client_order_id=coid, state=state, venue=self.venue,
                          read_at=self.now())

    def protection_state(self, occ_symbol, opened_at, open_rows=_UNSUPPLIED):
        self.log.append(("read", occ_symbol))
        if self.read_raises:
            raise RuntimeError("the venue's open orders could not be read")
        coid = self._coid(occ_symbol, opened_at)
        if open_rows is _UNSUPPLIED:
            rows, ok = list(self.rows), True
        else:
            rows, ok = open_rows, open_rows is not None
        reading = protection_from_rows(coid, rows, self.now(), ok,
                                       venue=self.venue)
        if reading.state is ProtectionState.FILLED:
            self._filled.add(coid)      # the adapter's latch, same one way
        return reading

    def protect(self, occ_symbol, quantity, opened_at, stop_price, limit_price):
        self.log.append(("protect", occ_symbol, quantity, stop_price, limit_price))
        coid = self._coid(occ_symbol, opened_at)
        if int(quantity) <= 0:
            return self._reading(coid, ProtectionState.UNKNOWN)
        if not stop_price or not limit_price or limit_price > stop_price:
            return self._reading(coid, ProtectionState.UNKNOWN)
        if coid in self._filled:
            return self._reading(coid, ProtectionState.FILLED)

        standing = self.protection_state(occ_symbol, opened_at)
        if not standing.may_place:
            return standing
        # THE BACKSTOP, in the adapter's own order: the id check above is a
        # check on a *spelling*, and this is the cruder question no spelling
        # can dodge. Refused on ``None`` as well as on ``True`` -- an unread
        # book is not an empty one.
        resting = resting_sell_on(occ_symbol, list(self.rows), ok=True)
        if resting is None or resting:
            return self._reading(coid, ProtectionState.UNKNOWN)

        placed = Protection(client_order_id=coid, state=self.place_gives,
                            stop_price=stop_price, limit_price=limit_price,
                            quantity=int(quantity), venue=self.venue,
                            read_at=self.now())
        if self.place_gives is not ProtectionState.NONE:
            # UNKNOWN included, and that is the pessimistic reading: "the venue
            # did not answer" is not "nothing was sent". An order that may be
            # resting is resting, here.
            self.rows.append(self._row(occ_symbol, placed))
        if self.place_gives is ProtectionState.UNKNOWN:
            return self._reading(coid, ProtectionState.UNKNOWN)
        return placed

    def reprice_protection(self, occ_symbol, opened_at, stop_price, limit_price):
        self.log.append(("reprice", occ_symbol, stop_price, limit_price))
        coid = self._coid(occ_symbol, opened_at)
        standing = self.protection_state(occ_symbol, opened_at)
        if not standing.is_protected or standing.quantity is None:
            return standing
        if standing.stop_price is not None and stop_price < standing.stop_price:
            return standing
        for row in self.rows:
            if row["client_order_id"] == coid:
                row["stop_price"] = stop_price
                row["limit_price"] = limit_price
        return self.protection_state(occ_symbol, opened_at)

    def release_protection(self, occ_symbol, opened_at):
        self.log.append(("release", occ_symbol))
        coid = self._coid(occ_symbol, opened_at)
        standing = self.protection_state(occ_symbol, opened_at)
        if not standing.is_protected:
            return standing
        if self.release_confirms:
            # By client order id, exactly as ``cancel_order`` cancels. A sell
            # resting on this contract under a *different* id is untouched --
            # which is the whole reason a second id is a naked short.
            self.rows = [row for row in self.rows
                         if row["client_order_id"] != coid]
        return self.protection_state(occ_symbol, opened_at)

    # -- everything the engine already used, with the order recorded ------
    def submit(self, intent, idempotency_key):
        self.log.append(("submit", intent.legs[0].quote.occ_symbol,
                         "exit" if intent.meta.get("exit") else "entry"))
        return super().submit(intent, idempotency_key)

    def kinds(self) -> list[str]:
        return [row[0] for row in self.log]


class OpaqueRowVenue(StandingSellVenue):
    """The same venue, spelling the contract where nothing downstream reads it.

    ``resting_sell_on`` is the backstop under the client-order-id check, and its
    own docstring admits the one thing that defeats it: "a venue row carrying
    our own id under a field name outside ``_PROTECTION_ID_FIELDS`` reads as no
    match at all", and the same is true of the contract. It is deliberately
    asymmetric -- "a false positive costs one skipped protective order and is
    reported; a false negative is a naked short" -- so this venue is the false
    negative, made concrete.

    It is not a contrived shape. **No order of any type has ever been placed
    through this repository's venue adapter**, so the row a resting
    STOP_LOSS_LIMIT produces has never been seen; ``_PROTECTION_QTY_FIELDS``
    says so in as many words, and the installed SDK validates nothing on the v3
    path this repo uses. The field name is a guess that has never been checked
    against a live order.

    The engine is not allowed to depend on that guess being right. Everything it
    can know for itself -- which contract *it* has a sell resting on, and under
    which identity -- it must check before it asks for another one.
    """

    contract_field = "option_symbol"


def armed(**kw) -> dict:
    """The live configuration with the standing sell switched on."""
    from tbot.config import load_config

    return {**load_config(env={}), PROTECTIVE_ORDERS_KEY: True,
            "max_cost_per_contract": 800.0, **kw}


def book(q, *, entry: float = 1.20, quantity: int = 1) -> Portfolio:
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=quantity, price=entry, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="fake-venue"),
        fill_key="opened-before-these-tests")
    return pf


def snap_of(q, now=NOW) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                         spot=353.0, quotes=[q])


def engine_with(ladder, broker, q, pf, *, config=None, marks=None,
                **kw) -> Engine:
    return make_engine(
        ladder, snap_of(q), dry_run=False, portfolio=pf, broker=broker,
        config=config if config is not None else armed(),
        exit_rules=ExitRules(), propose=lambda *_: [],
        marks=(lambda: dict(marks)) if marks is not None else dict, **kw)


def resting_at(q, stop: float, *, quantity: int = 1,
               state: ProtectionState = ProtectionState.WORKING) -> dict:
    coid = protective_client_order_id("fake-venue", q.occ_symbol, OPENED)
    return {q.occ_symbol: Protection(
        client_order_id=coid, state=state, stop_price=stop,
        limit_price=round(stop - 0.06, 2), quantity=quantity,
        venue="fake-venue", read_at=NOW)}


# ---------------------------------------------------------- the interlock
def test_an_exit_never_rests_beside_a_protective_order(ladder):
    """Two sells against one long contract is a naked short after the first.

    This is the case that killed four designs of this feature. The in-process
    stop fires, the engine submits a SELL_TO_CLOSE -- and a STOP_LOSS_LIMIT for
    the same lot is already resting at the venue from the moment the position
    was opened. Both are live; one fills; the other is now a naked short of an
    option the account does not own, at a venue, with nothing watching.

    So the protection is **released first**, and the exit is submitted only
    once the venue has positively said nothing is resting. Both halves are
    asserted here:

    * the release is asked for strictly before the submit, and
    * when the venue will not confirm the cancel, no exit is submitted at all.
      A position held one more cycle is recoverable; a naked short is not.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)      # -51% on the bid: STOP fires
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60))
    eng = engine_with(ladder, broker, q, book(q), marks={q.occ_symbol: 0.61})

    result = eng.tick(NOW)

    kinds = broker.kinds()
    assert "submit" in kinds, f"the exit never reached the venue: {broker.log}"
    assert "release" in kinds, (
        "the exit was submitted with a protective order still resting: "
        f"{broker.log}")
    assert kinds.index("release") < kinds.index("submit"), (
        "the standing sell was released *after* the exit was submitted; for "
        f"the length of that window there were two sells on one lot: {broker.log}")
    assert q.occ_symbol not in broker.resting, broker.resting
    assert any("stop" in line for line in result.exits), result.exits

    # And the half that matters more: a cancel the venue will not confirm.
    stubborn = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60),
                                 release_confirms=False)
    held = engine_with(ladder, stubborn, q, book(q), marks={q.occ_symbol: 0.61})
    waited = held.tick(NOW)

    assert "release" in stubborn.kinds(), stubborn.log
    assert "submit" not in stubborn.kinds(), (
        "an exit was submitted while the venue still reported the standing "
        f"sell working: {stubborn.log}")
    assert any("still resting" in line for line in waited.exits), waited.exits
    assert held.portfolio.open_positions, "the position must still be held"

    # And UNKNOWN, which is the reading a gate written as `not is_protected`
    # gets wrong. `Protection.is_protected` and `Protection.may_place` are
    # deliberately not each other's negation: UNKNOWN answers False to both,
    # because the action that follows "I could not tell" is to ask again, never
    # to sell beside an order that may be resting. An interlock that released
    # only what it could see WORKING would submit an exit on this cycle having
    # asked the venue nothing at all.
    class Unreachable(StandingSellVenue):
        def reconcile(self):
            raise RuntimeError("the venue's open orders could not be read")

    blind = Unreachable(clock=NOW, resting=resting_at(q, 0.60),
                        release_confirms=False)
    unsure = engine_with(ladder, blind, q, book(q), marks={q.occ_symbol: 0.61})
    unsure.reconciled = True
    unsure.tick(NOW)
    assert blind.kinds()[:1] == ["release"], (
        "the failed reconcile should have left the map UNKNOWN without asking "
        "the venue anything; the first protective call on this cycle must be "
        f"the interlock's own release: {blind.log}")
    assert "release" in blind.kinds(), (
        "the exit went ahead on a cycle that never established whether a "
        f"standing sell was resting: {blind.log}")
    assert "submit" not in blind.kinds(), blind.log
    assert blind.resting, "the venue's order was cancelled on no evidence"


# ------------------------------------------------------------- the ordering
def test_the_maintain_stage_runs_after_the_exits_not_before(ladder):
    """A reprice must never race an exit that has just closed the position.

    Run before the exits, the maintain stage would ratchet -- or re-place -- a
    standing sell on a lot the same cycle is about to sell, and the order it
    left behind would be a naked short seconds later. Run after, it sees an
    empty book and has nothing to do.

    Asserted three ways, because no one of them survives every refactor.

    **The recorded call order**, on a cycle that does both: one position stops
    out and one ratchets, so a correct cycle submits the exit and only then
    reprices the other. Running the stages the other way round puts the reprice
    first, and no assertion about a single position can see that.

    **The outcome** for the position the cycle closes: nothing resting at the
    venue, and no protective placement of any kind after the exit.

    **The damage**, which is the point of the ordering rather than a property
    of it: a position with no protection whose exit fires this cycle, against a
    venue that will not confirm a cancel. Run after the exits, nothing is
    placed and the position closes. Run before them, the maintain stage arms a
    standing sell on a lot the same cycle wants sold, the exit interlock then
    cannot withdraw it, and the cycle ends with the position still open and a
    brand new sell resting on it -- the exact opposite of what either stage was
    for.
    """
    from tbot.data.chain import ChainSnapshot

    stopping = quote(bid=0.59, ask=0.63, last=0.61)   # -51% on the bid
    calm = quote(occ_symbol="TSLA260918C00390000", strike=390.0,
                 bid=1.18, ask=1.22, last=1.20)
    both = ChainSnapshot(source="cboe", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=353.0, quotes=[stopping, calm])
    pf = book(stopping)
    pf.apply_fill(
        Fill(occ_symbol=calm.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="fake-venue"),
        fill_key="the-position-that-is-doing-fine")
    broker = StandingSellVenue(
        clock=NOW, resting={**resting_at(stopping, 0.60),
                            **resting_at(calm, 0.60)})
    eng = make_engine(ladder, both, dry_run=False, portfolio=pf, broker=broker,
                      config=armed(), exit_rules=ExitRules(),
                      propose=lambda *_: [],
                      marks=lambda: {stopping.occ_symbol: 0.61,
                                     calm.occ_symbol: 1.60})
    eng.tick(NOW)

    kinds = broker.kinds()
    assert "submit" in kinds, broker.log
    assert "reprice" in kinds, (
        "the maintain stage never ran; a standing sell that cannot ratchet is "
        f"a stop frozen at the price the position was opened at: {broker.log}")
    assert kinds.index("submit") < kinds.index("reprice"), (
        "the maintain stage ran before the exits: a reprice is being sent on a "
        f"cycle whose exits have not happened yet: {broker.log}")
    touched = {(row[0], row[1]) for row in broker.log
               if row[0] in ("protect", "reprice")}
    assert ("protect", stopping.occ_symbol) not in touched, (
        f"a standing sell was placed on the position the cycle closed: "
        f"{broker.log}")
    assert ("reprice", stopping.occ_symbol) not in touched, (
        f"the stop was ratcheted on a position the cycle closed: {broker.log}")
    assert stopping.occ_symbol not in broker.resting, (
        f"a standing sell is resting on a lot nobody holds: {broker.resting}")
    assert [p.occ_symbol for p in eng.portfolio.open_positions] == [
        calm.occ_symbol]
    # 1.60 is the mark, so the ratchet is 1.60 * (1 - 0.50) = 0.80, up from
    # the 0.60 that was resting. Up only: see the test below.
    assert broker.resting[calm.occ_symbol].stop_price == pytest.approx(0.80)

    # And the damage, on a venue that will not let go of a cancel.
    lone = quote(bid=0.59, ask=0.63, last=0.61)
    stubborn = StandingSellVenue(clock=NOW, release_confirms=False)
    eng2 = engine_with(ladder, stubborn, lone, book(lone),
                       marks={lone.occ_symbol: 0.61})
    eng2.tick(NOW)
    assert "protect" not in stubborn.kinds(), (
        "a standing sell was armed on a position the same cycle was about to "
        f"sell: {stubborn.log}")
    assert not stubborn.resting, stubborn.resting
    assert not eng2.portfolio.open_positions, (
        "the position was left open because a protective order this cycle "
        "placed could not be withdrawn again")


def test_a_ratchet_never_walks_a_resting_stop_down(ladder):
    """Widening a stop is a decision to risk more, and nothing here makes it.

    The adapter refuses a downward replace on its own. The engine must not ask
    for one either, and it must refuse the case the adapter *cannot* catch: a
    venue that publishes no resting stop price. There the adapter's own guard
    is ``standing.stop_price is not None and stop < standing.stop_price``,
    which is False on an unreadable number -- so an engine that repriced anyway
    would walk the stop down through the one gate written to stop it.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    # Resting at 0.80 after an earlier ratchet; the mark has since fallen back
    # to the entry, which wants 0.60.
    fallen = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.80))
    eng = engine_with(ladder, fallen, q, book(q), marks={q.occ_symbol: 1.20})
    eng.tick(NOW)
    assert "reprice" not in fallen.kinds(), (
        "the engine asked the venue to move a resting stop down: "
        f"{fallen.log}")
    assert fallen.resting[q.occ_symbol].stop_price == pytest.approx(0.80)

    # And the unreadable resting stop, which no gate below the engine catches.
    blind = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.80))
    for row in blind.rows:             # a venue that publishes no resting stop
        row.pop("stop_price", None)
        row.pop("limit_price", None)
    up = engine_with(ladder, blind, q, book(q), marks={q.occ_symbol: 1.60})
    result = up.tick(NOW)
    assert "reprice" not in blind.kinds(), (
        "the engine repriced against a stop the venue never published; the "
        f"replace it sent could be anywhere relative to what is resting: "
        f"{blind.log}")
    assert any("no resting stop" in e for e in result.errors), result.errors


# -------------------------------------------------- the inert broker and flag
def test_a_broker_that_holds_no_protective_orders_changes_nothing(ladder):
    """Three ways off, and every one of them is the behaviour that stood before.

    ``SimulatedBroker`` has none of the four methods, on purpose: a protective
    order inside this process would not survive the process dying and must not
    pretend to, so the Strategy Lab and every backtest must be untouched. The
    config switch is off in ``DEFAULTS``. And ``dry_run`` means no order of any
    kind, which a standing sell very much is.

    The proof is an identical cycle, compared field by field against the same
    cycle run with the feature out of the picture entirely.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    marks = {q.occ_symbol: 0.61}

    def run(broker, config):
        eng = engine_with(ladder, broker, q, book(q), config=config, marks=marks)
        r = eng.tick(NOW)
        return (list(r.exits), sorted(r.errors),
                sorted(p.occ_symbol for p in eng.portfolio.open_positions),
                eng.protection)

    baseline = run(PlainVenue(clock=NOW), armed())
    assert baseline[3] == {}, (
        "a broker with no `protect` attribute was asked about protection")

    # The switch off, against a broker that *could* hold one.
    off_venue = StandingSellVenue(clock=NOW)
    off = run(off_venue, {**armed(), PROTECTIVE_ORDERS_KEY: False})
    assert "read" not in off_venue.kinds(), off_venue.log
    assert "protect" not in off_venue.kinds(), off_venue.log
    assert off[0] == baseline[0] and off[1] == baseline[1], (off, baseline)
    assert off[2] == baseline[2] and off[3] == {}

    # A config that has never heard of the key at all.
    naive_venue = StandingSellVenue(clock=NOW)
    naive = run(naive_venue, {k: v for k, v in armed().items()
                              if k != PROTECTIVE_ORDERS_KEY})
    assert "protect" not in naive_venue.kinds(), naive_venue.log
    assert naive[:3] == baseline[:3]

    # Dry run: armed, capable, and still forbidden to place anything.
    dry_venue = StandingSellVenue(clock=NOW)
    dry = make_engine(ladder, snap_of(q), dry_run=True, portfolio=book(q),
                      broker=dry_venue, config=armed(), exit_rules=ExitRules(),
                      propose=lambda *_: [], marks=lambda: dict(marks))
    dry.tick(NOW)
    assert not dry_venue.log, (
        "the bot placed or read a venue-resident order while in dry run: "
        f"{dry_venue.log}")


def test_a_failed_reconcile_reads_unknown_and_never_places_a_second_order(ladder):
    """An unreadable venue is not an unprotected position.

    ``reconcile`` was already made to raise rather than return an empty list,
    because "returning an empty list on a network error would declare the venue
    empty". The protective version of that mistake is worse: read as NONE, an
    unreadable cycle says the position is naked, and the cure for naked is to
    place a sell -- on top of the one already resting.

    Three routes to the same answer, all of them UNKNOWN and none of them a
    placement: a reconcile that raised, a reconcile the cycle budget skipped,
    and a protective read that raised on its own.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    marks = {q.occ_symbol: 1.20}

    class Unreachable(StandingSellVenue):
        def reconcile(self):
            raise RuntimeError("the venue's open orders could not be read")

    broker = Unreachable(clock=NOW, resting=resting_at(q, 0.60))
    eng = engine_with(ladder, broker, q, book(q), marks=marks)
    eng.reconciled = True          # not the first cycle: the gate has passed
    result = eng.tick(NOW)

    assert "protect" not in broker.kinds(), (
        "a second standing sell was placed on a cycle that could not read the "
        f"venue: {broker.log}")
    assert "read" not in broker.kinds(), (
        "the engine asked about protection on a cycle whose reconcile failed; "
        f"the answer must be UNKNOWN without asking: {broker.log}")
    assert eng.protection[q.occ_symbol].state is ProtectionState.UNKNOWN, (
        eng.protection)
    assert any("reconcile" in e for e in result.errors), result.errors

    # The skipped reconcile: the discovery floor, not a failure.
    skipped = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60))
    lazy = engine_with(ladder, skipped, q, book(q), marks=marks,
                       deadline_s=0.0, discovery_floor_s=5.0)
    lazy.reconciled = True
    lazy.tick(NOW)
    assert "protect" not in skipped.kinds() and "read" not in skipped.kinds(), (
        f"a read that was never made was treated as an empty venue: {skipped.log}")
    assert lazy.protection[q.occ_symbol].state is ProtectionState.UNKNOWN

    # And a protective read that answers with an exception of its own.
    blind = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60),
                              read_raises=True)
    eng3 = engine_with(ladder, blind, q, book(q), marks=marks)
    r3 = eng3.tick(NOW)
    assert "protect" not in blind.kinds(), blind.log
    assert eng3.protection[q.occ_symbol].state is ProtectionState.UNKNOWN
    assert any("UNKNOWN" in e for e in r3.errors), r3.errors


# ------------------------------------------------------------------- arming
def test_a_position_is_protected_on_the_cycle_that_buys_it(ladder):
    """An unprotected hour is the hour the feature exists to remove.

    Arming on the *next* cycle sounds harmless and is not: the gap is a whole
    cadence -- sixty seconds live -- and the cycle that opened a position is
    exactly the one that can end in a crash, a deploy or a laptop lid.
    """
    from tbot.risk.order import Leg, OrderIntent, Side

    q = quote(bid=1.39, ask=1.41, last=1.40)
    broker = StandingSellVenue(clock=NOW)
    pf = Portfolio(starting_cash=5000.0)

    def propose(snap, clusters, result):
        return [OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                            limit_price=1.42, submitted_at=NOW,
                            profit_target=q.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = make_engine(ladder, snap_of(q), dry_run=False, portfolio=pf,
                      broker=broker, config=armed(), exit_rules=ExitRules(),
                      propose=propose, marks=lambda: {q.occ_symbol: 1.40})
    result = eng.tick(NOW)
    assert result.orders, result.errors

    placed = [row for row in broker.log if row[0] == "protect"]
    assert len(placed) == 1, f"one standing sell per position: {broker.log}"
    _, occ, quantity, stop, limit = placed[0]
    assert occ == q.occ_symbol
    pos = eng.portfolio.positions[q.occ_symbol]
    assert quantity == abs(pos.quantity), "the whole held quantity, never part"
    # The stop is the rules' own: -50% of what was paid.
    assert stop == pytest.approx(pos.avg_cost * 0.5)
    assert limit < stop, "a limit above its stop is an order that cannot fill"
    assert eng.protection[q.occ_symbol].state is ProtectionState.WORKING


def test_a_standing_sell_covers_what_arrived_not_what_was_asked_for(ladder):
    """A protective order sized on the intent sells contracts nobody owns.

    ``OrderIntent.quantity`` is what was requested; a partial fill makes that a
    different number from what the account holds, and the difference is a naked
    short of exactly that many contracts the moment the stop fires. The size is
    therefore read off the position the fill created -- which is also why the
    arming call sits *after* ``portfolio.apply_order`` rather than beside the
    submit.

    Two contracts asked for, one filled, and the simulator's remainder
    cancelled by ``_cancel_remainder`` as it is on every order.
    """
    from tbot.risk.order import Leg, OrderIntent, Side

    q = quote(bid=1.39, ask=1.41, last=1.40)
    broker = StandingSellVenue(clock=NOW, partial_fill_ratio=0.5)
    pf = Portfolio(starting_cash=5000.0)

    def propose(snap, clusters, result):
        return [OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=2,
                            limit_price=1.42, submitted_at=NOW,
                            profit_target=q.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = make_engine(ladder, snap_of(q), dry_run=False, portfolio=pf,
                      broker=broker,
                      config=armed(capital=5000.0, daily_trading_budget=2000.0),
                      exit_rules=ExitRules(), propose=propose,
                      marks=lambda: {q.occ_symbol: 1.40})
    result = eng.tick(NOW)
    assert result.orders, result.errors
    order = result.orders[0]
    assert order.intent.quantity == 2 and order.filled_quantity == 1, (
        "the fixture did not produce a partial fill; the test proves nothing")

    placed = [row for row in broker.log if row[0] == "protect"]
    assert len(placed) == 1, broker.log
    assert placed[0][2] == 1, (
        "the standing sell covers the size that was asked for rather than the "
        f"size that arrived: {broker.log}")


def test_a_multi_contract_position_is_protected_in_full(ladder):
    """The whole held quantity, never a contract of it.

    A standing sell that covers one of three contracts reports itself WORKING
    over a position two thirds of which is naked -- the same shape as a limit
    above its stop, and worse, because a partly protected position looks
    protected to anything that only asks "is an order resting?".
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW)
    eng = engine_with(ladder, broker, q, book(q, quantity=3),
                      marks={q.occ_symbol: 1.20})
    eng.tick(NOW)

    placed = [row for row in broker.log if row[0] == "protect"]
    assert len(placed) == 1, broker.log
    assert placed[0][2] == 3, (
        f"the standing sell covers part of the position: {broker.log}")


def test_a_filled_standing_sell_is_never_replaced_or_repriced(ladder):
    """FILLED means the shares are gone. TERMINAL means the protection is.

    They are separate states for this reason and no other. A protection the
    venue reports FILLED has closed -- or is closing -- the position, and this
    book will not learn of it until ``reconcile``'s history read, which is
    skipped whenever the cycle budget is short. Anything placed under that id
    in the meantime is a sell of an option the account no longer owns, and
    anything repriced under it is a replace of an order that is finished.

    The engine's own state has to follow: the position stops being one this
    process believes it is holding protection for.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(
        clock=NOW,
        resting=resting_at(q, 0.60, state=ProtectionState.FILLED))
    # A mark well above the entry, so a ratchet is wanted and only the FILLED
    # state stands in its way.
    eng = engine_with(ladder, broker, q, book(q), marks={q.occ_symbol: 1.60})
    eng._protected_since[q.occ_symbol] = OPENED
    result = eng.tick(NOW)

    assert "protect" not in broker.kinds(), (
        f"a second sell was placed under an id that has already filled: "
        f"{broker.log}")
    assert "reprice" not in broker.kinds(), (
        f"a finished order was repriced: {broker.log}")
    assert any("FILLED" in e for e in result.errors), result.errors
    assert q.occ_symbol not in eng._protected_since


def test_no_halt_gate_or_budget_ever_cancels_a_protective_order(ladder):
    """Every gate in this engine gates OPENING. A SELL_TO_CLOSE is the remedy.

    The kill switch, the drawdown latch and the losing-streak latch all return
    the cycle before the entry loop, and each of them is a moment a resting
    protective order matters more than usual -- not less. This repository has
    already paid for getting that backwards once: the daily-loss switch used to
    return ``L0_HALTED``, whose ``may_close`` is False, so "the protection
    stranded the positions it fired to protect"
    (``test_the_kill_switch_does_not_strand_open_positions``).

    Driven on the kill switch because it is the one of the three that arms off
    the book alone: a $20.00 contract closed at $0.01 is a 66.6% daily loss
    against a 50.0% limit on this configuration. The cycle must still leave a
    standing sell on the position it is holding, and must never cancel one.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW)          # nothing resting yet
    pf = book(q)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00390000", quantity=1, price=20.0,
                       fees=0.04, filled_at=OPENED, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="a-big-loser")
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00390000", quantity=-1, price=0.01,
                       fees=0.04, filled_at=OPENED, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="a-big-loser-closed")

    eng = engine_with(ladder, broker, q, pf, marks={q.occ_symbol: 1.20})
    result = eng.tick(NOW)

    assert any("kill switch" in e for e in result.errors), (
        f"the switch did not engage; the test proves nothing: {result.errors}")
    assert not result.orders, "a halted desk opened a position"
    assert "protect" in broker.kinds(), (
        "a halted desk was left with an unprotected position: the halt gates "
        f"opening, and a standing sell is how risk is reduced: {broker.log}")
    assert "release" not in broker.kinds(), (
        f"a halt withdrew a protective order: {broker.log}")
    assert broker.resting.get(q.occ_symbol) is not None


def test_a_closed_position_does_not_leave_a_sell_resting_at_the_venue(ladder):
    """A standing sell on a lot nobody holds is a naked short waiting to fill.

    The position can leave the book by a route the interlock never sees: a fill
    discovered at the venue, a stop this process did not place, a manual close.
    The maintain stage therefore releases every protection whose position is
    gone, and keeps saying so until the venue confirms.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60))
    pf = book(q)
    eng = engine_with(ladder, broker, q, pf, marks={q.occ_symbol: 1.20})
    eng.tick(NOW)
    assert eng._protected_since.get(q.occ_symbol) == OPENED, eng._protected_since

    # The position leaves the book between cycles, by a route nothing here saw.
    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-1, price=1.18,
                       fees=0.04, filled_at=NOW, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="closed-somewhere-else")
    assert not pf.open_positions
    broker.log.clear()
    eng.tick(NOW + dt.timedelta(minutes=1))

    assert "release" in broker.kinds(), (
        f"the standing sell outlived the position it protected: {broker.log}")
    assert not broker.resting, broker.resting
    assert q.occ_symbol not in eng._protected_since
    assert q.occ_symbol not in eng.protection, (
        "the protection map is accumulating rather than being rebuilt: a "
        "reading kept from a cycle in which it was not re-established says an "
        "order is resting on evidence that has expired")

    # And the cancel the venue will not confirm. Forgetting it here is how a
    # sell is left on a lot nobody holds with nothing ever asking again: the
    # position is gone from the book, so no later cycle would rediscover it.
    stubborn = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60),
                                 release_confirms=False)
    pf2 = book(q)
    eng2 = engine_with(ladder, stubborn, q, pf2, marks={q.occ_symbol: 1.20})
    eng2.tick(NOW)
    pf2.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-1, price=1.18,
                        fees=0.04, filled_at=NOW, spread_at_fill=0.04,
                        venue="fake-venue"), fill_key="closed-somewhere-else")
    result = eng2.tick(NOW + dt.timedelta(minutes=1))
    assert any("RESTING ON A LOT NOBODY HOLDS" in e for e in result.errors), (
        result.errors)
    assert eng2._protected_since.get(q.occ_symbol) == OPENED, (
        "an unconfirmed cancel was recorded as done; nothing will ask again "
        f"and the sell is still at the venue: {eng2._protected_since}")
    stubborn.log.clear()
    eng2.tick(NOW + dt.timedelta(minutes=2))
    assert "release" in stubborn.kinds(), stubborn.log


def test_an_exit_releases_every_identity_this_process_has_a_sell_under(ladder):
    """The interlock asked about one id, and a stamp was enough to walk past it.

    ``_release_before_exit`` read the protection map, which is keyed by the id
    computed from the position's *current* ``opened_at`` -- and
    ``Portfolio.apply_fill`` resets that stamp when a flat contract is bought
    again. So a contract that was closed, left with a standing sell the venue
    would not cancel, and then bought back reads NONE under its new id, which is
    the answer that lets the exit straight through. The exit is submitted, the
    old order is still resting, and there are two sells on one long contract --
    the exact case this interlock exists for, defeated by a timestamp rather
    than by anything going wrong at the venue.

    So the interlock withdraws every identity ``_protected_since`` records for
    the contract, under the stamp each was placed with, before its own sell goes
    on. Both halves are asserted: a venue that confirms lets the exit through
    with one sell on the lot at every instant, and a venue that will not confirm
    stops the exit entirely.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)      # -51% on the bid: STOP fires
    reopened = NOW + dt.timedelta(minutes=2)

    def staged(*, release_confirms: bool):
        """A contract re-bought while the sell from the position before it rests.

        Reached in three cycles live -- place, close out of band, fail to
        cancel -- and set up here directly so the assertion is about the exit
        and not about the three cycles.
        """
        venue = OpaqueRowVenue(clock=NOW, resting=resting_at(q, 0.60),
                               release_confirms=release_confirms)
        pf = Portfolio(starting_cash=5000.0)
        pf.apply_fill(
            Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
                 filled_at=reopened, spread_at_fill=0.04, venue="fake-venue"),
            fill_key="bought-back-after-the-first-round-trip")
        eng = engine_with(ladder, venue, q, pf, marks={q.occ_symbol: 0.61})
        eng._protected_since[q.occ_symbol] = OPENED
        return venue, eng

    letting_go, eng = staged(release_confirms=True)
    eng.tick(reopened)
    kinds = letting_go.kinds()
    assert "submit" in kinds, (
        f"the exit never reached the venue: {letting_go.log}")
    assert kinds.index("release") < kinds.index("submit"), (
        f"the exit was submitted before anything was withdrawn: "
        f"{letting_go.log}")
    assert len(letting_go.sells_on(q.occ_symbol)) <= 1, (
        f"two sells on one long contract: {letting_go.rows}")
    assert not eng.portfolio.open_positions, "the exit should have closed it"

    holding_on, waited = staged(release_confirms=False)
    result = waited.tick(reopened)
    assert "release" in holding_on.kinds(), holding_on.log
    assert "submit" not in holding_on.kinds(), (
        "an exit was submitted while a sell placed under this contract's "
        f"previous identity was still resting at the venue: {holding_on.log}")
    assert len(holding_on.sells_on(q.occ_symbol)) == 1, holding_on.rows
    assert waited.portfolio.open_positions, "the position must still be held"
    assert any("still resting" in line for line in result.exits), result.exits


def test_a_cancel_the_venue_did_not_answer_is_never_recorded_as_done(ladder):
    """UNKNOWN is not "gone", and ``is_protected`` is not ``may_place``'s negation.

    The release-on-close pass retired its record on anything that was not
    ``WORKING``. ``Protection.is_protected`` is True for ``WORKING`` alone, so a
    cancel the venue never answered -- a timeout, a body that named no order --
    came back ``UNKNOWN``, read as "not protected", and the contract was struck
    off ``_protected_since``. The position is already gone from the book, so no
    later cycle would rediscover it: the sell rests at the venue until the close
    with nothing in this process ever asking about it again, and if it fills the
    account is short an option it does not own.

    The two properties are deliberately not each other's negation, and this is
    one of the places that matters. Only ``may_place`` -- the venue positively
    saying it holds nothing -- retires the record.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)

    class SilentCancel(StandingSellVenue):
        """The cancel is sent and the venue says nothing readable about it."""

        def release_protection(self, occ_symbol, opened_at):
            self.log.append(("release", occ_symbol))
            return self._reading(self._coid(occ_symbol, opened_at),
                                 ProtectionState.UNKNOWN)

    broker = SilentCancel(clock=NOW, resting=resting_at(q, 0.60))
    pf = book(q)
    eng = engine_with(ladder, broker, q, pf, marks={q.occ_symbol: 1.20})
    eng.tick(NOW)
    assert eng._protected_since.get(q.occ_symbol) == OPENED, eng._protected_since

    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-1, price=1.18,
                       fees=0.04, filled_at=NOW, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="closed-somewhere-else")
    result = eng.tick(NOW + dt.timedelta(minutes=1))

    assert any("NOBODY HOLDS" in e for e in result.errors), result.errors
    assert eng._protected_since.get(q.occ_symbol) == OPENED, (
        "an unanswered cancel was recorded as done; the position is gone from "
        "the book so nothing will ever rediscover this order, and it is still "
        f"at the venue: {eng._protected_since}")
    assert eng.protection[q.occ_symbol].state is ProtectionState.UNKNOWN, (
        "the panel is shown nothing about a sell that may be resting on a lot "
        f"nobody holds: {eng.protection}")
    broker.log.clear()
    eng.tick(NOW + dt.timedelta(minutes=2))
    assert "release" in broker.kinds(), broker.log


def test_the_engine_never_asks_for_a_second_sell_under_a_second_id(ladder):
    """One contract, one identity -- checked here, not only at the venue.

    This is the mistake the engine branch was sent back for. Neither
    ``_arm_protection`` nor ``_place_protection`` consulted anything before
    placing; both relied on the adapter, and the adapter matched the venue's
    open orders on the client order id alone -- which is a *spelling*.
    ``resting_sell_on`` now asks the cruder question underneath it, and that is
    the right place for the last line of defence. It is not the right place for
    the only one.

    ``protective_client_order_id`` digests ``opened_at``, and
    ``Portfolio.apply_fill`` **resets** ``opened_at`` when a flat contract is
    bought again: "a contract closed at one venue and bought again at another is
    a new position". So one contract produces a second identity by the ordinary
    route, and the engine's read under the new id answers NONE -- the state that
    licenses placing -- while the old order is still resting at the venue.

    The venue here is :class:`OpaqueRowVenue`, which spells the contract in a
    field ``resting_sell_on`` does not read. That is its one admitted false
    negative and it is not hypothetical: no order of any type has ever been
    placed through this adapter, so the row a resting STOP_LOSS_LIMIT produces
    has never been seen. With the backstop blind, what is left is what the
    engine knows for itself -- ``_protected_since`` names the contract *and* the
    identity it has a sell resting under -- and it must use it, twice over: it
    must not ask for a second sell under a second id, and it must release the
    old identity first so the position can be protected again at all.

    Two sells on one long contract is the single worst outcome this feature can
    produce. ``Portfolio.apply_fill`` refuses the second sale outright, so the
    venue and this book diverge permanently and in silence.
    """
    from tbot.engine import CycleResult
    from tbot.risk.order import Leg, OrderIntent, Side

    q = quote(bid=1.18, ask=1.22, last=1.20)
    marks = {q.occ_symbol: 1.20}
    broker = OpaqueRowVenue(clock=NOW, release_confirms=False)
    pf = book(q)
    eng = engine_with(ladder, broker, q, pf, marks=marks)

    eng.tick(NOW)
    assert len(broker.sells_on(q.occ_symbol)) == 1, broker.rows
    assert eng._protected_since[q.occ_symbol] == OPENED, eng._protected_since

    # The position leaves the book by a route this process never saw, and the
    # venue will not confirm the cancel -- so the sell stays exactly where it is
    # and the engine goes on saying so.
    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-1, price=1.80,
                       fees=0.04, filled_at=NOW, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="closed-somewhere-else")
    second = eng.tick(NOW + dt.timedelta(minutes=1))
    assert any("RESTING ON A LOT NOBODY HOLDS" in e for e in second.errors), (
        second.errors)
    assert len(broker.sells_on(q.occ_symbol)) == 1, broker.rows

    # The contract is bought again, so `opened_at` is a different stamp and the
    # id is a different 32 characters. The maintain stage reads NONE under it.
    reopened = NOW + dt.timedelta(minutes=2)
    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20,
                       fees=0.04, filled_at=reopened, spread_at_fill=0.04,
                       venue="fake-venue"), fill_key="bought-again")
    third = eng.tick(reopened)

    assert len(broker.sells_on(q.occ_symbol)) == 1, (
        "two sells are resting on one long contract: the maintain stage placed "
        "a second one under the position's new identity while the first was "
        f"still at the venue. After either fills the account is short an "
        f"option it does not own: {broker.rows}")
    assert broker.sells_on(q.occ_symbol)[0]["client_order_id"] == (
        protective_client_order_id("fake-venue", q.occ_symbol, OPENED)), (
        "the order resting is not the one that was already there")
    assert any("identity" in e for e in third.errors), (
        "the engine placed nothing and said nothing; an unprotected position "
        f"nothing can explain is the shape this repository keeps paying for: "
        f"{third.errors}")
    assert "release" in broker.kinds(), (
        "the old identity was never asked to cancel, so nothing will ever "
        f"clear it and this contract can never be protected again: {broker.log}")

    # And the arming path, which is the engine's other caller into `protect`
    # and was equally unguarded. Driven exactly as the entry loop drives it --
    # a real order from the venue, the book updated, then `_arm_protection` --
    # because what is under test is the consultation, not the risk gates above
    # it.
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.22, submitted_at=reopened,
                         profit_target=q.round_trip_friction() * 10,
                         quote_age_s=60.0, underlying_age_s=5.0)
    order = broker.submit(intent, "a-key-for-the-arming-half")
    pf.apply_order(order)
    eng._arm_protection(
        order, reopened,
        CycleResult(at=reopened, level=ladder.level, market_open=True))
    assert len(broker.sells_on(q.occ_symbol)) == 1, (
        "the cycle that bought armed a second standing sell on a contract this "
        f"process already has one resting against: {broker.rows}")

    # And the refusal must not be a life sentence. Refusing for ever would
    # leave a re-bought contract permanently unprotectable -- trading the
    # failure this feature exists to remove for a quieter one -- so the old
    # identity is released under the stamp it was placed with, and the contract
    # is armed again on the first cycle the venue lets go of it.
    broker.release_confirms = True
    healed = eng.tick(NOW + dt.timedelta(minutes=3))
    live = broker.sells_on(q.occ_symbol)
    assert len(live) == 1, (
        f"one sell on the lot, at every instant and through the repair: "
        f"{broker.rows}")
    assert live[0]["client_order_id"] == protective_client_order_id(
        "fake-venue", q.occ_symbol, pf.positions[q.occ_symbol].opened_at), (
        "the position is still covered by the identity of the position before "
        f"it, which is the one nothing can address: {broker.rows}")
    assert not any("identity" in e for e in healed.errors), healed.errors


def test_an_exit_the_interlock_keeps_holding_back_becomes_a_finding(ladder):
    """A clean exit is a failure: supervise for silence, not only for errors.

    An exit the interlock defers leaves **no order at all**, so
    ``_count_the_non_fill`` -- which reads the order that came back -- can never
    see it, and the sentence the deferral writes goes into ``CycleResult.exits``,
    which ``summary()`` reads for a length and nothing else reads at all. That
    is the exact shape of the defect ``EXIT NOT FILLING`` was written for, by a
    quieter route: the rules want out of a position, cycle after cycle, and
    nothing an operator reads says so.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)       # -51% on the bid
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60),
                               release_confirms=False)
    eng = engine_with(ladder, broker, q, book(q), marks={q.occ_symbol: 0.61})

    for n in range(1, 4):
        result = eng.tick(NOW + dt.timedelta(minutes=n))
        found = [e for e in result.errors if "EXIT NOT SENT" in e]
        assert bool(found) is (n >= 3), (n, result.errors)
    assert "3 consecutive cycles" in found[0], found
    assert eng.portfolio.open_positions, "the position is still held"
    assert broker.resting, "and still covered by the order that is in the way"


def test_the_protective_config_key_never_drifts_from_the_adapter():
    """One spelling, in two modules that may not import each other.

    ``config.ENV_OVERRIDES`` auto-generates ``TBOT_PROTECTIVE_ORDERS_ENABLED``
    from the ``DEFAULTS`` key, and a name outside that pattern is silently
    nothing: the operator sets it, the value is coerced and stored, and no part
    of the system ever looks at it. The engine may not import an adapter, so
    the string is written twice -- and this fails the build the day they
    disagree rather than asking anyone to remember.
    """
    from tbot.broker import webull
    from tbot.config import DEFAULTS

    assert PROTECTIVE_ORDERS_KEY == webull.PROTECTIVE_ORDERS_KEY
    assert PROTECTIVE_ORDERS_KEY in DEFAULTS
    assert DEFAULTS[PROTECTIVE_ORDERS_KEY] is False, (
        "the standing sell ships off: nothing it would place has ever been "
        "placed through this adapter")


def test_the_interlock_never_lets_an_exit_past_a_sell_this_process_did_not_place(ladder):
    """The identity check is not the safety check, and the exit had only that.

    ``_release_before_exit`` returned ``None`` -- go ahead -- the moment the
    standing reading said ``may_place``. That reading matches the venue's open
    orders on the client order id digested from **this position's**
    ``opened_at``, so a sell resting under any other id reads as nothing at all.

    Two ordinary routes produce a second identity on one contract:
    ``Portfolio.apply_fill`` resets ``opened_at`` when a flat contract is bought
    back, and a restart loses ``_protected_since`` entirely. Then the exit is
    waved through, our ``SELL_TO_CLOSE`` goes on beside the resting one, both
    live on a one-lot, the first fills, ``Portfolio.apply_fill`` refuses the
    second, and the venue and the book diverge permanently and in silence.

    The sibling test above covers the identities this process REMEMBERS. This
    one covers the sell it has no record of, which is the state after every
    restart -- and there ``_protected_since`` is empty, so only the cruder
    question stands: is the venue holding ANY sell against this contract?
    ``protect()`` has always asked it. The exit asks it now, with the same
    asymmetry -- a false positive delays one exit by a cycle and says why; a
    false negative is a naked short.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    stranger = {q.occ_symbol: Protection(
        client_order_id="a" * 32, state=ProtectionState.WORKING,
        stop_price=0.60, limit_price=0.54, quantity=1,
        venue="fake-venue", read_at=NOW)}
    venue = StandingSellVenue(clock=NOW, resting=stranger)
    assert venue.resting_sell_on_contract(q.occ_symbol) is True, (
        "the fake must see it, or this proves nothing about the engine")

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="fake-venue"),
        fill_key="opened-before-the-restart")
    eng = engine_with(ladder, venue, q, pf, marks={q.occ_symbol: 0.61})
    # Nothing remembered: this is the state after a restart.
    assert not eng._protected_since

    pos = pf.positions[q.occ_symbol]
    reason = eng._release_before_exit(pos, NOW)

    assert reason is not None, (
        "the exit was waved through while a sell it cannot address rests on "
        "the lot; the next submit puts a second sell on a one-lot")
    assert "second sell" in reason and q.occ_symbol in reason


def test_an_unreadable_book_stops_the_exit_rather_than_risking_a_second_sell(ladder):
    """Unknown is not "nothing is resting", on the path where being wrong is a
    naked short.

    The same rule ``protect``, ``reconcile`` and ``protection_from_rows``
    already hold: answering "the venue holds nothing" on a failed read declares
    the venue empty. Here that would put a second sell on the lot, so the exit
    waits a cycle and says so.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    venue = StandingSellVenue(clock=NOW, resting={}, read_raises=True)
    assert venue.resting_sell_on_contract(q.occ_symbol) is None

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="fake-venue"),
        fill_key="opened")
    eng = engine_with(ladder, venue, q, pf, marks={q.occ_symbol: 0.61})
    reason = eng._release_before_exit(pf.positions[q.occ_symbol], NOW)
    assert reason is not None and "could not be read" in reason


def test_a_broker_with_no_protective_methods_still_exits_freely(ladder):
    """The control, and it matters more than it looks.

    A broker without the protective surface **is this process** -- a simulated
    order cannot outlive it, so there is nothing to collide with. Blocking
    exits there would strand every backtest and the whole Strategy Lab behind
    an interlock guarding an order that cannot exist.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    plain = SimulatedBroker(clock=NOW)
    assert not hasattr(plain, "resting_sell_on_contract")

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="simulator"),
        fill_key="opened")
    eng = engine_with(ladder, plain, q, pf, marks={q.occ_symbol: 0.61})
    assert eng._release_before_exit(pf.positions[q.occ_symbol], NOW) is None
