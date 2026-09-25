"""Venue fill discovery: what `reconcile` was for, and what it never did.

`Engine.tick` called `self.broker.reconcile()` as a bare expression statement --
the list thrown away -- once per process, behind a flag only a restart cleared.
So a fill the bot did not itself submit could never enter the book, and the rule
this system is built on, *"reconcile with the venue before any new decision"*,
had nothing behind it. This file is the record of the four ways that hurt and
the one way it can hurt worse if the fix is wrong.

The worst of those is **double-counting**. A fill this process submitted is
booked under the key that names the *decision* it came from; the same fill
discovered at the venue knows only the venue's client order id, which is a
one-way digest of that key. Both directions are asserted here, explicitly: the
same fill must collide, and two different fills must not.

Nothing in this file touches a venue. Every broker is a scripted fake.
"""
import datetime as dt
import sqlite3
from dataclasses import replace

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.broker.webull import WebullBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote, occ_symbol, parse_occ_symbol
from tbot.data.nasdaq_chain import _occ as nasdaq_occ
from tbot.engine import VENUE_FILL_KEY_PREFIX, Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    load_fills,
    order_key_for,
    rebuild_portfolio,
    record_order,
)

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)
OCC = "TSLA260918C00380000"


# ------------------------------------------------------------- the fixtures
def quote(occ: str = OCC, *, bid: float = 1.38, ask: float = 1.42) -> OptionQuote:
    root, expiry, right, strike = parse_occ_symbol(occ)
    return OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
        volume=1000, open_interest=3000, iv=0.45, delta=0.12, gamma=0.01,
        theta=-0.6, vega=0.3)


def snapshot_of(*quotes: OptionQuote) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=OPEN, ingest_ts=OPEN,
                         spot=380.0, quotes=list(quotes))


def foreign_order(*, order_id: str = "c0ffee" * 5 + "ab", qty: int = 1,
                  price: float = 1.22, occ: str = OCC,
                  at: dt.datetime | None = None,
                  venue: str = "webull") -> PlacedOrder:
    """An order the venue reports and this process has no record of.

    The shape `WebullBroker._describe_foreign` produces: a real contract, a real
    filled quantity, a real average price and a real fill time, wrapped in a
    placeholder intent whose every price field is NaN.
    """
    q = OptionQuote(
        occ_symbol=occ, root=parse_occ_symbol(occ)[0], expiry=EXPIRY,
        right=occ[-9], strike=parse_occ_symbol(occ)[3],
        bid=float("nan"), ask=float("nan"), bid_size=None, ask_size=None,
        last=float("nan"), volume=float("nan"), open_interest=float("nan"),
        iv=float("nan"), delta=float("nan"), gamma=float("nan"),
        theta=float("nan"), vega=float("nan"),
        volume_known=False, open_interest_known=False)
    side = Side.BUY if qty > 0 else Side.SELL
    intent = OrderIntent(legs=[Leg(quote=q, side=side)], quantity=abs(qty),
                         limit_price=0.01, submitted_at=at or OPEN,
                         meta={"reconciled": True, "client_order_id": order_id})
    return PlacedOrder(
        order_id=order_id, idempotency_key=f"webull-reconciled:{order_id}",
        status=OrderStatus.FILLED, intent=intent, submitted_at=at or OPEN,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.05,
                    filled_at=at or OPEN, venue=venue)],
        venue=venue, venue_order_id="WB-1", discovered=True)


class ScriptedVenue(SimulatedBroker):
    """A simulator that also reports orders it never placed."""

    def __init__(self, *, extra: list[PlacedOrder] | None = None, **kw):
        super().__init__(**kw)
        self.extra = list(extra or [])
        self.reconciles = 0

    def reconcile(self) -> list[PlacedOrder]:
        self.reconciles += 1
        return super().reconcile() + self.extra


def ladder_at_full() -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for name in r.sources:
        r.get(name).record_success(OPEN.astimezone(dt.UTC),
                                   content_ts=OPEN.astimezone(dt.UTC))
    lad = CapabilityLadder(r)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


def engine_for(broker, *, portfolio=None, snapshot=None, **kw) -> Engine:
    """An engine that proposes nothing, so only discovery moves the book."""
    base = dict(
        ladder=ladder_at_full(),
        portfolio=portfolio or Portfolio(starting_cash=2000.0),
        broker=broker,
        config=load_config(env={}),
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot,
        propose=lambda snap, clusters, result: [],
        marks=lambda: {},
        dry_run=False,
        # Nothing to exit against, so the exit stage cannot act on what
        # discovery books and these tests measure discovery alone.
        exit_rules=None,
    )
    base.update(kw)
    return Engine(**base)


# =================================================== 1. the two spellings
def test_the_two_occ_spellings_were_two_different_contracts():
    """EC: the chain wrote `TSLA260918C00380000`; the adapter wrote it padded.

    `data/nasdaq_chain._occ` built the unpadded form. `broker/webull.py` built
    `f"{symbol:<6}..."` -- twenty-one characters with the root padded to six --
    in two places, and the only comparison between them went through
    `.replace(" ", "")`, so nothing had failed yet.

    It would have failed the moment `reconcile` booked a fill.
    `Portfolio.positions` is keyed on the raw `Fill.occ_symbol` and
    `option_contract.occ_symbol` is the ledger's key for a contract, so the two
    spellings name two different contracts everywhere above the adapter: a
    discovered sell of a position the book holds would have been refused as "a
    sell with no position open", and the ledger would have grown a second
    contract row whose root parses as `"TSLA  "` -- spaces included, because
    `storage.trades._parse_occ` takes the root as everything left of the last
    fifteen characters.

    One canonical builder now, and both producers go through it.
    """
    cases = [
        ("TSLA", dt.date(2026, 9, 18), "C", 380.0),
        ("TSLA", dt.date(2026, 9, 16), "P", 385.0),
        ("F", dt.date(2026, 12, 18), "C", 12.5),
        ("GOOGL", dt.date(2027, 1, 15), "P", 2500.0),
    ]
    for root, expiry, right, strike in cases:
        canonical = occ_symbol(root, expiry, right, strike)
        assert nasdaq_occ(root, expiry, right, strike) == canonical, \
            "the chain layer and the canonical builder disagree"
        assert " " not in canonical, "the canonical spelling carries no padding"
        assert parse_occ_symbol(canonical) == (root, expiry, right, strike), \
            "a symbol that cannot be read back must never be produced"


def test_the_adapter_and_the_chain_name_a_contract_the_same_way():
    """The second producer, read out of the adapter rather than reimplemented.

    `WebullBroker._legs_from_row` turns the venue's own leg into an OCC symbol.
    That is the string a discovered fill is booked under, so it is the one that
    has to equal what the chain produced when the position was opened.
    """
    b = WebullBroker(app_key="k", app_secret="s", account_id="A", orders=object(),
                     clock=lambda: OPEN)
    legs = b._legs_from_row({"legs": [{
        "side": "BUY", "quantity": "1", "symbol": "TSLA",
        "strike_price": "380", "option_expire_date": "2026-09-18",
        "option_type": "CALL", "instrument_type": "OPTION"}]})

    assert [leg.quote.occ_symbol for leg in legs] == [
        occ_symbol("TSLA", EXPIRY, "C", 380.0)]
    assert legs[0].quote.occ_symbol == OCC


def test_a_contract_the_builder_cannot_reproduce_is_refused_not_guessed():
    for bad in [("TSLA", dt.date(1999, 9, 18), "C", 380.0),
                ("TSLA", EXPIRY, "X", 380.0),
                ("TSLA", EXPIRY, "C", 0.0),
                ("TSLA-A", EXPIRY, "C", 380.0),
                ("TOOLONGG", EXPIRY, "C", 380.0)]:
        with pytest.raises(ValueError):
            occ_symbol(*bad)


# ============================================ 2. reconcile is no longer discarded
def test_reconciles_result_was_thrown_away():
    """EC: `engine.py:384` was `self.broker.reconcile()` and nothing else.

    A bare expression statement, once per process. The venue could report an
    execution on every cycle for a whole session and the book would never hear
    about it -- which made "reconcile with the venue before any new decision"
    unenforceable from the day it was written.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[foreign_order()])
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    result = eng.tick(OPEN)

    assert venue.reconciles == 1
    pos = eng.portfolio.positions.get(OCC)
    assert pos is not None and pos.quantity == 1, \
        "the venue said it filled and the book never heard about it"
    assert pos.avg_cost == pytest.approx(1.22)
    assert result.discovered, "a fill arrived from the venue and nothing said so"
    assert any("VENUE FILL" in e for e in result.errors), \
        "a discovery that reaches no durable record is a discovery nobody sees"


def test_a_discovered_fill_books_once_and_not_twice():
    """Ten cycles, one venue report, one position.

    The key is derived from the venue's own identifier, so the same fill
    reported on every cycle for the rest of the session is one fill.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[foreign_order()])
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    for n in range(10):
        eng.tick(OPEN + dt.timedelta(minutes=n))

    assert venue.reconciles == 10, "the venue is asked every cycle"
    assert eng.portfolio.positions[OCC].quantity == 1, \
        "the same fill was booked more than once"
    assert eng.portfolio.cash == pytest.approx(2000.0 - 122.0 - 0.05)


def test_the_same_fill_submitted_and_then_discovered_did_not_double_count():
    """The collision that has to happen, in the direction that costs money.

    The engine submits, applies the fill, and on the next cycle the venue
    reports the very same order back. `reconcile` hands it over carrying *our*
    idempotency key, because the adapter has held the order since it placed it,
    so `"{key}:{leg}"` is character-for-character the key the submit path used
    and `Portfolio.apply_fill` refuses it.
    """
    from tests.test_risk_rules import quote as risky_quote

    q = risky_quote(bid=1.38, ask=1.42, last=1.40)
    intents = [OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                           limit_price=1.42, submitted_at=OPEN,
                           profit_target=q.round_trip_friction() * 10,
                           quote_age_s=60.0, underlying_age_s=5.0)]
    venue = ScriptedVenue(clock=OPEN)
    eng = engine_for(venue, snapshot=snapshot_of(q),
                     propose=lambda *_: list(intents))

    first = eng.tick(OPEN)
    assert first.orders, str([str(d) for d in first.decisions])
    held = eng.portfolio.positions[q.occ_symbol].quantity
    cash = eng.portfolio.cash

    eng.propose = lambda *_: []          # propose nothing; only discovery runs
    second = eng.tick(OPEN + dt.timedelta(minutes=1))

    assert eng.portfolio.positions[q.occ_symbol].quantity == held, \
        "the venue reported our own order back and the book bought it twice"
    assert eng.portfolio.cash == pytest.approx(cash)
    assert second.discovered == [], \
        "an order already in the book is not a discovery and must stay silent"


def test_two_different_venue_orders_never_share_a_key():
    """The collision that must *not* happen.

    Two orders, two client order ids, two positions. A key that keyed on the
    contract, or on the day, or on anything but the venue's own identifier,
    would silently swallow the second.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="a" * 32, price=1.22),
        foreign_order(order_id="b" * 32, price=1.30),
    ])
    eng = engine_for(venue, snapshot=snapshot_of(quote()))
    eng.tick(OPEN)

    assert eng.portfolio.positions[OCC].quantity == 2, \
        "two distinct venue orders collapsed into one fill"
    assert len(eng.portfolio.open_positions) == 1
    assert eng.portfolio.positions[OCC].avg_cost == pytest.approx(1.26)


# =================================================== 3. the day's counters move
def test_a_discovered_close_moves_realised_and_friction_by_day():
    """The kill switch reads `realised_by_day` and R7 reads `friction_by_day`.

    Both are written in exactly one place -- inside `Portfolio.apply_fill` --
    so a discovery stage that booked fills any other way would move the book and
    leave the two controls that read it at zero.
    """
    pf = Portfolio(starting_cash=2000.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.22, fees=0.04,
                       filled_at=OPEN, spread_at_fill=0.04, venue="webull"),
                  fill_key="opened-by-a-process-that-is-gone")
    day = OPEN.date()
    assert pf.realised_on(day) == 0.0

    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="d" * 32, qty=-1, price=0.57,
                      at=OPEN + dt.timedelta(minutes=5))])
    eng = engine_for(venue, portfolio=pf,
                     snapshot=snapshot_of(quote(bid=0.55, ask=0.59)))

    eng.tick(OPEN + dt.timedelta(minutes=6))

    assert pf.positions[OCC].quantity == 0, "a discovered close must close"
    assert pf.realised_on(day) == pytest.approx((0.57 - 1.22) * 100.0)
    assert pf.friction_spent(day) > 0.0, \
        "the day's friction budget was silently zeroed by a discovered fill"


def test_a_discovered_fill_with_no_spread_is_estimated_and_labelled():
    """`spread_at_fill` is load-bearing and it is not recoverable.

    `Portfolio.apply_fill` accumulates friction only `if fill.spread_at_fill`,
    and a fill this process did not submit has none: the quote it was priced
    against belonged to a decision made somewhere else. `None` silently zeroes
    R7's daily budget and the kill switch's friction term; a `0.0` would be the
    "unknown is not zero" mistake written down.

    So the live chain's current quote is used -- and it is **labelled**, because
    it is not the spread that was crossed. A modelled number may never be quoted
    as a recorded one.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[foreign_order()])
    eng = engine_for(venue, snapshot=snapshot_of(quote(bid=1.30, ask=1.44)))

    result = eng.tick(OPEN)

    assert eng.portfolio.friction_spent(OPEN.date()) == pytest.approx(
        0.14 * 100.0 * 1 / 2.0)
    assert any("ESTIMATED" in line for line in result.discovered), \
        "an estimate that does not say so is indistinguishable from a reading"


def test_a_discovered_fill_with_no_quote_anywhere_leaves_the_spread_unset():
    """Refusing to conclude is a valid outcome, and it is reported.

    There is no quote for the contract in this cycle's snapshot and no fallback,
    so there is nothing honest to put in `spread_at_fill`. It stays `None` and
    the shortfall in the day's friction is stated rather than papered over with
    a zero.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[foreign_order()])
    eng = engine_for(venue, snapshot=snapshot_of())     # an empty chain

    result = eng.tick(OPEN)

    assert eng.portfolio.positions[OCC].quantity == 1, \
        "an unknown spread must not stop the position being booked"
    assert eng.portfolio.friction_spent(OPEN.date()) == 0.0
    assert any("understated" in line for line in result.discovered), \
        "a friction budget quietly missing a trade is the whole failure"


def test_the_second_orders_contract_was_priced_off_the_first_orders_book():
    """One quote book for the whole batch, not the first order's.

    The book is built lazily -- the ordinary cycle discovers nothing and must
    not pay the held-quote fallback for it -- and the lazy version asked the
    fallback only for the contracts of whichever order needed it first, then
    reused the result. A second discovered order on a contract the snapshot does
    not carry was therefore priced off a dict the fallback had never been asked
    about, and its spread reported as unavailable while the fallback could have
    answered. That contract is by definition the one that has dropped out of the
    chain, which is the one an operator most needs priced.
    """
    other = "TSLA260918P00360000"
    asked: list[list[str]] = []

    def fallback(missing):
        asked.append(sorted(missing))
        return {other: quote(other, bid=0.74, ask=0.86)}

    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="1" * 32, occ=OCC, price=1.22),
        foreign_order(order_id="2" * 32, occ=other, price=0.80),
    ])
    eng = engine_for(venue, snapshot=snapshot_of(quote(OCC, bid=1.30, ask=1.44)),
                     held_quotes=fallback)

    result = eng.tick(OPEN)

    assert asked == [[other]], \
        "the fallback was asked about one order's contracts and not the batch's"
    assert len(result.discovered) == 2
    assert all("ESTIMATED" in line for line in result.discovered), \
        "one of the two contracts was priced off the other's book"
    assert eng.portfolio.friction_spent(OPEN.date()) == pytest.approx(
        0.14 * 100.0 / 2.0 + 0.12 * 100.0 / 2.0)


def test_a_cycle_that_discovers_nothing_does_not_pay_for_a_quote_book():
    """The ordinary cycle. The fallback can reach the network; it is not free."""
    calls = []
    venue = ScriptedVenue(clock=OPEN, extra=[])
    eng = engine_for(venue, snapshot=snapshot_of(quote()),
                     held_quotes=lambda missing: calls.append(missing) or {})

    eng.tick(OPEN)

    assert calls == [], "a cycle with nothing to book asked for quotes anyway"


# ============================================ 4. a fill we cannot account for
def test_a_sell_of_something_we_do_not_hold_is_reported_not_invented():
    """`apply_fill` refuses it. That refusal has to reach a person.

    Booking it would take the opening branch, credit the proceeds to cash and
    record an uncovered short -- the position R12 forbids and the only one in
    this system with unbounded loss. Dropping the row would hide a real
    execution. Neither: the book is untouched and the finding is written down.
    """
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="e" * 32, qty=-1, price=0.57)])
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    result = eng.tick(OPEN)

    assert eng.portfolio.positions.get(OCC) is None, \
        "a phantom short was invented from a fill nobody could explain"
    assert eng.portfolio.cash == pytest.approx(2000.0), "the proceeds were credited"
    finding = next(line for line in result.discovered if "SELL" in line)
    assert "NOT booked" in finding and "NOT dropped" in finding
    assert OCC in finding and "0.57" in finding, \
        "a finding an operator cannot act on is not a finding"
    assert finding in result.errors, \
        "the rejection table is the only durable record a quiet session leaves"


def test_a_sell_bigger_than_the_position_is_refused_whole():
    """The excess would close the position and open a short with the remainder."""
    pf = Portfolio(starting_cash=2000.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.22, fees=0.04,
                       filled_at=OPEN, spread_at_fill=0.04), fill_key="held")
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="f" * 32, qty=-3, price=0.57)])
    eng = engine_for(venue, portfolio=pf, snapshot=snapshot_of(quote()))

    result = eng.tick(OPEN)

    assert pf.positions[OCC].quantity == 1, "the position was partly sold away"
    assert any("open a short with the remainder" in line
               for line in result.discovered)


def test_a_fill_with_a_naive_timestamp_belongs_to_no_session():
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="9" * 32,
                      at=dt.datetime(2026, 9, 3, 11, 0))])     # no zone
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    result = eng.tick(OPEN)

    assert eng.portfolio.positions.get(OCC) is None
    assert any("naive timestamp" in line for line in result.discovered)


# =========================================== 5. the restart, and the ledger
@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_a_restart_rediscovered_its_own_fill_and_bought_it_twice(ledger):
    """The failure this feature could have introduced, and the join that stops it.

    Process A submits, fills, books and records. Process B replays the ledger --
    so the position is already in its book -- and then reconciles, and the venue
    reports that same order. B's adapter has no memory of it, so it arrives
    `discovered`, carrying a synthetic key: the venue knows only a client order
    id, which is a one-way SHA-256 digest of the engine key and cannot be
    inverted.

    What survives the restart is the ledger. `record_order` writes the venue's
    own identifier into `order_events.order_id` beside the key the fills were
    filed under, and `order_key_for` reads it back -- so the rediscovered fill
    lands on the key B's book already holds it under.
    """
    coid = "a1b2" * 8
    submitted = PlacedOrder(
        order_id=coid,
        idempotency_key="entry|2026-09-03|TSLA260918C00380000:buy:1|1|1.22#0",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                           limit_price=1.22, submitted_at=OPEN),
        submitted_at=OPEN,
        fills=[Fill(occ_symbol=OCC, quantity=1, price=1.22, fees=0.05,
                    filled_at=OPEN, spread_at_fill=0.04, venue="webull")],
        venue="webull", venue_order_id="WB-1")
    assert record_order(ledger, submitted)
    assert order_key_for(ledger, coid) == submitted.idempotency_key

    # --- process B
    pf = rebuild_portfolio(ledger, 2000.0)
    assert pf.positions[OCC].quantity == 1
    cash_at_boot = pf.cash

    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id=coid, price=1.22)])
    eng = engine_for(venue, portfolio=pf, snapshot=snapshot_of(quote()),
                     known_order_key=lambda oid: order_key_for(ledger, oid))
    result = eng.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 1, \
        "the restart bought its own position a second time"
    assert pf.cash == pytest.approx(cash_at_boot)
    assert result.discovered == []


def test_a_discovered_fill_replays_identically_after_a_restart(ledger):
    """Replay is pure, and it has to reproduce the same book from the ledger.

    Discovery writes through `record_order` -- the same call the submit path
    uses -- so the fill, its venue, its price and its estimated-spread flag are
    all on disk under the key it was booked with, and `rebuild_portfolio` gets
    to the same place with no venue in sight.
    """
    coid = "beef" * 8
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id=coid, price=1.22)])
    written: list[PlacedOrder] = []

    def _on_order(order):
        written.append(order)
        record_order(ledger, order)

    eng = engine_for(venue, snapshot=snapshot_of(quote(bid=1.30, ask=1.44)),
                     on_order=_on_order,
                     known_order_key=lambda oid: order_key_for(ledger, oid))
    eng.tick(OPEN)

    base = f"{VENUE_FILL_KEY_PREFIX}|webull|{coid}"
    assert [o.idempotency_key for o in written] == [base], \
        "a fill nobody here submitted is keyed on the venue's own identifier"

    rows = load_fills(ledger)
    assert [(k, f.occ_symbol, f.quantity, f.price, f.venue, f.spread_estimated)
            for _oid, k, f in rows] == [
        # Under the key the book used -- qualified by the cumulative -- so a
        # replay holds what the live book holds. See
        # test_a_discovered_remainder_reached_the_ledger_under_another_key.py.
        (f"{base}:0:1", OCC, 1, 1.22, "webull", True)], \
        "the estimate was laundered into a measurement on the way to disk"

    replayed = rebuild_portfolio(ledger, 2000.0)
    assert replayed.positions[OCC].quantity == eng.portfolio.positions[OCC].quantity
    assert replayed.cash == pytest.approx(eng.portfolio.cash)
    assert replayed.friction_spent(OPEN.date()) == pytest.approx(
        eng.portfolio.friction_spent(OPEN.date()))
    assert replayed.has_fill(f"{base}:0:1")

    # And the ledger now answers for the venue's id, so the *next* process finds
    # the same key rather than minting another one.
    assert order_key_for(ledger, coid) == base


def test_an_unreadable_ledger_books_nothing_rather_than_minting_a_fresh_key():
    """A clean miss and a failed read are opposite facts.

    `order_key_for` raises when the ledger cannot be read and returns `None`
    only when it genuinely has no record. Answering "not known" to both would
    mint a venue-anchored key for a fill the book already holds under an engine
    key -- one decision, two positions, and nothing raised.
    """
    def _broken(_order_id):
        raise sqlite3.OperationalError("database is locked")

    venue = ScriptedVenue(clock=OPEN, extra=[foreign_order()])
    eng = engine_for(venue, snapshot=snapshot_of(quote()),
                     known_order_key=_broken)

    result = eng.tick(OPEN)

    assert eng.portfolio.positions.get(OCC) is None, \
        "a fill was booked against a ledger nobody could read"
    assert any("double-count" in line for line in result.discovered)


def test_the_ledger_refuses_a_second_key_for_one_venue_order(ledger):
    """The independent guard under the key resolution, measured rather than hoped.

    `order_events` carries `UNIQUE (order_id, seq)` as well as a unique
    idempotency key, so one venue order cannot be filed under two keys even if
    the resolution above it went wrong: the insert fails, `record_order` catches
    it and returns False, and **no fill row is written under the second key**.

    The asymmetry is stated rather than assumed away. The in-memory book would
    already have applied that fill, so book and ledger would disagree until the
    next restart replayed the single recorded fill. That is why the resolution
    is the guard and this is the backstop.
    """
    coid = "dead" * 8
    q = quote()
    def order(key):
        return PlacedOrder(
            order_id=coid, idempotency_key=key, status=OrderStatus.FILLED,
            intent=OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                               limit_price=1.22, submitted_at=OPEN),
            submitted_at=OPEN,
            fills=[Fill(occ_symbol=OCC, quantity=1, price=1.22, fees=0.05,
                        filled_at=OPEN, spread_at_fill=0.04, venue="webull")],
            venue="webull")

    assert record_order(ledger, order("entry|2026-09-03|x#0")) is True
    assert record_order(ledger, order("entry|2026-09-03|x#0")) is True, \
        "the same key twice is a no-op, not a failure"
    assert record_order(ledger, order(f"{VENUE_FILL_KEY_PREFIX}|webull|{coid}")) \
        is False, "one venue order was filed under two keys"

    assert [k for _oid, k, _f in load_fills(ledger)] == ["entry|2026-09-03|x#0:0:1"]


def test_order_key_for_answers_none_for_an_order_it_has_never_seen(ledger):
    assert order_key_for(ledger, "an-id-nobody-recorded") is None


# ================================================== 6. it never takes the cycle
def test_a_venue_that_will_not_answer_leaves_the_book_as_it_was():
    """After the gate has been passed, a reconcile failure is not fatal.

    The *first* reconcile of a process is the gate and a failure there returns
    the cycle without trading -- that is unchanged, and `reconciled` stays False
    so the next cycle tries again. A failure on cycle two hundred is discovery,
    and it must not be able to stop the exit stage from closing a position: the
    book is left exactly as it was and the reason is recorded.
    """
    class Flaky(ScriptedVenue):
        fail = False

        def reconcile(self):
            self.reconciles += 1
            if self.fail:
                raise RuntimeError("connection reset")
            return super(ScriptedVenue, self).reconcile()

    venue = Flaky(clock=OPEN)
    eng = engine_for(venue, snapshot=snapshot_of(quote()))
    assert eng.tick(OPEN).errors == []
    assert eng.reconciled is True

    venue.fail = True
    result = eng.tick(OPEN + dt.timedelta(minutes=1))

    assert any("reconcile" in e for e in result.errors)
    assert eng.reconciled is True, "the desk was re-gated by a transient failure"
    assert eng.portfolio.positions == {}


def test_a_discovery_stage_that_raises_does_not_raise_the_cycle():
    """A cycle never raises, and the stage that finds unknown positions least of all."""
    class Nonsense(ScriptedVenue):
        def reconcile(self):
            self.reconciles += 1
            return ["not a PlacedOrder at all"]

    venue = Nonsense(clock=OPEN)
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    result = eng.tick(OPEN)

    assert any(e.startswith("discovery:") for e in result.errors)
    assert result.elapsed_s >= 0.0


def test_a_discovered_entry_is_charged_against_the_day_it_filled():
    """R16's budget restrains new risk, and an inherited position is new risk.

    Against the fill's own Eastern date, not the clock: the venue's order
    history can report an order from a previous session, and charging that
    against today's budget would spend a day that is already over.
    """
    yesterday = dt.datetime(2026, 9, 2, 11, 0, tzinfo=ET)
    venue = ScriptedVenue(clock=OPEN, extra=[
        foreign_order(order_id="7" * 32, at=yesterday)])
    eng = engine_for(venue, snapshot=snapshot_of(quote()))

    eng.tick(OPEN)

    assert eng._spend_by_day.get(yesterday.date()) == pytest.approx(122.0)
    assert eng._spend_by_day.get(OPEN.date(), 0.0) == 0.0, \
        "a previous session's premium was charged against today's budget"


# ===================================== 10. the remainder that filled later
def test_a_remainder_that_filled_after_the_cycle_was_never_booked():
    """The venue reports a CUMULATIVE quantity and the key ignored it.

    `WebullBroker._fills_from_row` emits one `Fill` per leg carrying the
    venue's ``filled_quantity``, which is cumulative. `_book_discovered` keyed
    on ``{base}:{leg}`` and asked "have I seen this leg", so a later, larger
    cumulative on the same leg collided with the key the first execution was
    booked under -- and was dropped down the branch documented as *"the
    ordinary case, and the one that must stay silent"*.

    The live path: buy 2, one fills inside the cycle, the cancel times out
    (logged at WARNING, cycle continues), and the remainder fills a minute
    later. Every subsequent reconcile reports the order FILLED 2 of 2. The book
    holds 1. `_run_exits` sells ``abs(pos.quantity)`` = 1, and one contract
    stays at the venue for the rest of its life -- measured median decay on
    this universe is 27% a day at 1-7 DTE -- with no log line, no
    `CycleResult.discovered` entry, no rejection row and no alarm.
    """
    pf = Portfolio(starting_cash=2000.0)

    # Cycle 1: the venue says 1 of 2 filled.
    partial = foreign_order(qty=1, price=1.42)
    eng = engine_for(ScriptedVenue(extra=[partial], clock=OPEN), portfolio=pf)
    eng.tick(OPEN)
    assert pf.positions[OCC].quantity == 1

    # Cycle 2: the same order, now 2 of 2. One contract is new.
    whole = replace(
        partial,
        fills=[replace(partial.fills[0], quantity=2)],
    )
    eng2 = engine_for(ScriptedVenue(extra=[whole], clock=OPEN), portfolio=pf)
    eng2.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 2, (
        "the remainder was dropped: the book holds 1 while the venue holds 2, "
        "and nothing anywhere says so")


def test_the_same_cumulative_reported_twice_is_still_booked_once():
    """The delta fix must not cost the idempotency the old key provided.

    Every cycle re-reads the venue's order history, so the *ordinary* case is
    the same cumulative arriving again and again. It must collide, silently,
    exactly as before -- an idempotency that only holds for the first report is
    not idempotency.
    """
    pf = Portfolio(starting_cash=2000.0)
    order = foreign_order(qty=2, price=1.42)

    for i in range(4):
        eng = engine_for(ScriptedVenue(extra=[order], clock=OPEN), portfolio=pf)
        eng.tick(OPEN + dt.timedelta(minutes=i))

    assert pf.positions[OCC].quantity == 2, (
        "four reports of one 2-lot order booked more than 2 contracts")


def test_a_remainder_smaller_than_what_is_booked_is_not_booked_negative():
    """A venue that reports *less* than the book holds is not a sell.

    Guarded because the delta arithmetic is a subtraction and a negative one
    must be dropped rather than applied. A shrinking cumulative is a venue
    disagreeing with itself; booking it would take the position down on the
    strength of a report that means nothing.
    """
    pf = Portfolio(starting_cash=2000.0)
    two = foreign_order(qty=2, price=1.42)
    eng = engine_for(ScriptedVenue(extra=[two], clock=OPEN), portfolio=pf)
    eng.tick(OPEN)
    assert pf.positions[OCC].quantity == 2

    shrunk = replace(two, fills=[replace(two.fills[0], quantity=1)])
    eng2 = engine_for(ScriptedVenue(extra=[shrunk], clock=OPEN), portfolio=pf)
    eng2.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 2, (
        "a shrinking cumulative reduced the book")
