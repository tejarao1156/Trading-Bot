"""LONG-TERM-ENTRY-READ, fix round 2 of 22 Nov 2026, finding B1 of the verification of row 16 (CRITM-1 and the fresh limit).

**The mistake.** The CRITM-1 backup road: a ``long_term`` entry whose ``submit`` raised "was sent and its outcome is
unknown" sits in the adapter's register under its key. The next cycle proposes the same decision, the same key,
``rereads_rather_than_places(key)`` is True, ``_lost_order_on`` lets it through, and the adapter re-reads the lost order
by id: it books the fill, or cancels the order if it is still working. Holding that retry once "left a filled lost order
out of the book (0 against 1) and a working one uncancelled" (CRITM-1 review).

With the entry read on, the lost order carries the key of the FRESH limit. The next cycle's candidate is the chain row
again, with the chain row's key: ``rereads_rather_than_places`` says False, the contract-level hold fired at the top of the
loop, and the lost decision's own key was never offered. A lost fresh entry that FILLED and that the reconcile's history
read did not list (first page only, skipped on a short budget, failed) stayed out of the book: no stop, no target, no 15:40
same-day sale, and R21 did not count it.

**Part 1** is the verifier's three-cycle scenario. **Part 2** runs the existing CRITM-1 cases (``tests/test_lost_entry_not_placed_again.py``)
again over the REAL adapter with the entry read on and the order priced off a fresh read.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.risk.exits import ExitRules
from tbot.risk.order import Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tests._entry_read_support import (
    OCC,
    OPEN,
    Clock,
    Reads,
    ScriptedVenue,
    build,
    entry_read_meta,
    read_of,
    result_of,
)
from tests.test_lost_entry_not_placed_again import OCC as PUT
from tests.test_lost_entry_not_placed_again import (
    OTHER,
    _CancellableVenue,
    entry,
    ladder_at_full,
    limits,
    losing_venue,
    refusals,
)
from tests.test_unsettled_ghost_clears import TRADING_TS, Resp, broker, history_row, quote


# ======================================================================== Part 1: the verifier's scenario
class LostVenue(ScriptedVenue):
    """A venue with the adapter's register semantics: the first submit raises "outcome unknown" and the key is
    registered; ``rereads_rather_than_places`` is True for that key only, and a submit under it re-reads the order
    (here: FILLED) and places nothing."""

    def __init__(self, script):
        super().__init__(script)
        self.lost_key = None
        self.rereads_seen = []
        self.known = {}                       # key -> order: the adapter returns a known key's order, places nothing
        self.reread_intents = []

    def unsettled_legs(self):
        return frozenset({(OCC, Side.BUY)}) if self.lost_key else frozenset()

    def rereads_rather_than_places(self, key):
        return self.lost_key is not None and key == self.lost_key

    def submit(self, intent, key):
        if self.lost_key is not None and key == self.lost_key:
            self.rereads_seen.append(key)
            self.reread_intents.append(intent)
            self.lost_key = None
            fill = Fill(occ_symbol=OCC, quantity=1, price=intent.limit_price, fees=0.05, filled_at=OPEN,
                        spread_at_fill=0.1, venue=self.venue)
            order = PlacedOrder(order_id="lost1", idempotency_key=key, status=OrderStatus.FILLED, intent=intent,
                                submitted_at=OPEN, fills=[fill], reject_reason=None, venue=self.venue)
            self.known[key] = order
            return order
        if key in self.known:
            return self.known[key]
        try:
            order = super().submit(intent, key)
        except BrokerError:
            self.lost_key = key
            raise
        self.known[key] = order
        return order


def test_a_lost_fresh_entry_was_never_re_read_by_its_own_key():
    """The verifier's scenario: one lost entry priced off a fresh read (5.20), then cycles whose candidate is the
    chain row (5.00). The lost decision's own key must reach the adapter (a re-read that places nothing), and the lot
    must be in the book."""
    venue = LostVenue(["unknown", "fill", "fill", "fill"])
    reads = Reads([result_of(read_of(5.10, 5.20))])
    eng, venue, pf = build(reads=reads, venue=venue, mode="read_resend")
    eng.tick(OPEN)
    lost = venue.lost_key
    assert lost is not None and lost.endswith("|5.20#0"), lost
    eng.tick(OPEN)
    assert venue.rereads_seen == [lost], "the lost order's own retry never reached the venue"
    (reread,) = venue.reread_intents
    record = entry_read_meta(reread)
    assert reread.limit_price == 5.20 and record["used"] is True and record["why"] == "ok", (
        "the retry was not the lost decision as it was sent (same price, same record)", reread.limit_price, record)
    assert pf.positions.get(OCC) is not None and pf.positions[OCC].quantity == 1, "the lost fill stayed out of the book"
    for _ in range(2):                    # the held lot's exit stage may act now; nothing BUYS beside the lost entry
        eng.tick(OPEN)
    buys = [k for i, k in venue.submitted if i.legs[0].side is Side.BUY and k != lost]
    assert venue.rereads_seen == [lost] and buys == [], (venue.rereads_seen, buys)


def test_a_lost_fresh_entry_was_re_read_once_per_cycle_and_only_by_its_own_key():
    """Two candidates on the lost contract in the cycle after the loss: the lost key is offered ONCE (the same-tick
    guard), the other candidate stays held. Nothing else is placed."""
    from tests._entry_read_support import candidate

    venue = LostVenue(["unknown", "fill", "fill", "fill"])
    eng, venue, pf = build(reads=Reads([result_of(read_of(5.10, 5.20))]), venue=venue, mode="read_resend")
    eng.tick(OPEN)
    lost = venue.lost_key
    eng.propose = lambda _snap, _clusters, _result: [candidate(), candidate(ask=5.01, bid=4.90)]
    eng.tick(OPEN)
    assert venue.rereads_seen == [lost], venue.rereads_seen
    assert [k for _i, k in venue.submitted if k != lost] == [], "an order was placed beside the lost one"
    assert pf.positions[OCC].quantity == 1


def test_a_chain_priced_lost_entry_still_took_the_old_road():
    """Parity: with the entry read OFF the lost entry is priced off the chain row, its key is the chain row's, and the
    next cycle's candidate (the same key) is re-read as at 58e98316."""
    venue = LostVenue(["unknown", "fill", "fill", "fill"])
    eng, venue, pf = build(reads=Reads([result_of(read_of(5.10, 5.20))]), venue=venue, mode="off")
    eng.tick(OPEN)
    lost = venue.lost_key
    assert lost.endswith("|5.00#0"), lost
    eng.tick(OPEN)
    assert venue.rereads_seen == [lost] and pf.positions[OCC].quantity == 1


# ======================================================================== Part 2: the CRITM-1 cases, fresh priced
def _lt(limit: float, *, occ: str = PUT, strike: float = 360.0):
    """The CRITM-1 candidate, tagged ``long_term`` so the entry read applies to it."""
    base = entry(limit, occ=occ, strike=strike)
    meta = {"strategy": LONG_TERM, "carried_by": LONG_TERM, "event_class": LONG_TERM, "direction": "down",
            "headline": f"long-term put: {occ}",
            "long_term": {"direction": "down", "dte": 22, "target_dte": 28, "delta": -0.4,
                          "cost": limit * 100.0, "spread_fraction": 0.02, "fires_today": 0, "fires_cap": 10,
                          "why": "test", "quote_age_s": 60.0, "quote_stamp": TRADING_TS.isoformat(),
                          "carried": False, "book_tier": "warm"},
            "factors": {LONG_TERM: 1.0}}
    return replace(base, meta=meta)


def _wall(at: dt.datetime = TRADING_TS) -> dt.datetime:
    """The host's clock 20 s into the cycle that starts at ``at``."""
    return at.astimezone(dt.UTC) + dt.timedelta(seconds=20)


def _fresh_answer(bid: float = 1.01, ask: float = 1.02, *, at: dt.datetime = TRADING_TS):
    """The read for the CRITM-1 put: the venue's answer is a cent above the chain row's ask."""
    return result_of(read_of(bid, ask, stamp_age_s=2.0, received=_wall(at), occ=PUT))


def fresh_engine_over(venue, proposals, *, answers=None, mode: str = "read_resend", adapter=None,
                      at: dt.datetime = TRADING_TS) -> Engine:
    """The real engine over the REAL adapter, one list of intents per tick, the entry read on."""
    queue = list(proposals)
    snapshot = ChainSnapshot(
        source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=360.0,
        quotes=[quote(), quote(occ_symbol=OTHER, strike=355.0)])
    config = {**load_config(env={}), "long_term_entry_read_mode": mode, "profile": "paper"}
    return Engine(
        ladder=ladder_at_full(at), portfolio=Portfolio(starting_cash=5000.0), broker=adapter or broker(venue),
        config=config, fetch_news=lambda now: [], fetch_chain=lambda now: snapshot,
        propose=lambda *_: list(queue.pop(0)) if queue else [], marks=lambda: {}, dry_run=False,
        exit_rules=ExitRules(), entry_reads=Reads(answers or [_fresh_answer(at=at)]),
        entry_read_book_source="webull_chain", host_clock=Clock(_wall(at)))


def _lost_fresh_key(eng, venue) -> str:
    assert len(venue.placed) == 1, "the fixture did not place the first order"
    assert limits(venue) == ["1.02"], f"the first order was not priced off the fresh read: {limits(venue)}"
    (lost,) = eng.broker._unsettled
    return lost


def test_a_lost_fresh_entry_that_filled_stayed_out_of_the_book():
    """``test_the_hold_refused_the_same_key_retry_so_a_lost_fill_stayed_out_of_the_book``, fresh priced: the lost order
    filled, the venue answers a read by id, and neither the open book nor the history lists it."""
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01)], [_lt(1.01)]])
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)
    (lost_key,) = eng._lost_fresh_entries          # the engine remembers the lost decision under its idempotency key
    assert lost_key.endswith("|1.02#0"), lost_key

    venue._details = Resp({"data": [history_row("FILLED", filled="1", coid=lost)]})
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    held = eng.portfolio.positions.get(PUT)
    assert held is not None and float(held.quantity) == 1.0, (
        f"the venue filled 1 contract and the book holds none: the lost decision's own key never reached the "
        f"adapter's read by id: {second.errors}")
    assert eng.broker._unsettled == set(), "the filled lost order stayed lost"
    assert lost_key not in eng._lost_fresh_entries, "a lost key the venue answered for was still remembered"
    assert not refusals(second), second.errors
    assert len(venue.placed) == 1, f"the retry placed a second order: limits {limits(venue)}"

    assert len(venue.placed) == 1


def test_a_lost_fresh_entry_still_working_was_never_cancelled():
    """``test_the_hold_refused_the_same_key_retry_so_a_working_lost_entry_was_never_cancelled``, fresh priced."""
    venue = _CancellableVenue()
    venue._details = RuntimeError("502 Bad Gateway")
    venue._cancel = RuntimeError("502 Bad Gateway")
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01)], [_lt(1.01)]], mode="read")   # no re-send: one order a cycle
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)
    cancels_before = venue.cancelled.count(lost)

    venue.open_orders = Resp({"data": [history_row("SUBMITTED", coid=lost)]})
    venue._details = Resp({"data": [history_row("SUBMITTED", coid=lost)]})
    venue._cancel = None
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    assert venue.cancelled.count(lost) > cancels_before, (
        f"a lost fresh entry still working at the venue was never cancelled: {second.errors}")
    assert lost not in eng.broker._unsettled, second.errors
    assert eng.portfolio.positions.get(PUT) is None
    assert len(venue.placed) == 1

    third = eng.tick(TRADING_TS + dt.timedelta(minutes=2))
    assert len(venue.placed) == 2, f"the contract stayed held after the cancel: {third.errors}"
    assert not refusals(third), third.errors


def test_a_lost_fresh_entry_still_held_a_different_limit_beside_it():
    """``test_the_same_key_exemption_still_holds_a_different_limit_beside_it``, fresh priced: the lost key is offered
    once and places nothing, and the second candidate in the same cycle is still held."""
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01), _lt(1.015)]])
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)

    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    assert len(venue.placed) == 1, f"a second BUY went out beside a lost one: limits {limits(venue)}"
    assert eng.broker._unsettled == {lost}
    assert any("may still be live" in e for e in second.errors), second.errors
    assert refusals(second), second.errors


def test_a_lost_fresh_entry_was_not_placed_again_a_cent_higher():
    """``test_a_lost_entry_is_not_placed_again_a_cent_higher``, fresh priced: whatever the chain row says next, nothing
    is placed beside the lost order and the book holds nothing while the venue says nothing."""
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.03)]])       # not 1.02: that is the lost order's own key
    eng.tick(TRADING_TS)
    _lost_fresh_key(eng, venue)
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))
    assert len(venue.placed) == 1, f"a second BUY went out beside a lost one: limits {limits(venue)}"
    assert eng.portfolio.positions.get(PUT) is None
    assert refusals(second) or any("may still be live" in e or "outcome is unknown" in e for e in second.errors), \
        second.errors


def test_a_lost_fresh_entry_was_not_placed_again_by_the_next_candidate_in_one_cycle():
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01), _lt(1.03)]])         # not 1.02: that is the first order's own key
    result = eng.tick(TRADING_TS)
    assert len(venue.placed) == 1, f"two BUYs on one contract in one cycle: limits {limits(venue)}"
    assert refusals(result), result.errors


def test_a_lost_fresh_entry_did_not_hold_back_a_different_contract():
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.02, occ=OTHER, strike=355.0)]])
    eng.tick(TRADING_TS)
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))
    assert len(venue.placed) == 2, second.errors
    assert not refusals(second), second.errors


def test_a_lost_fresh_entry_the_venue_then_cancelled_freed_its_contract():
    """Settled is settled: the reconcile reads CANCELLED, the lost key is forgotten and the next candidate goes out
    through the entry read as any other."""
    venue = losing_venue()
    # the first read answers 1.02, the later ones 1.03 (a settled lost decision's key is reused by an identical one)
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01)], [_lt(1.01)]],
                            answers=[_fresh_answer(1.01, 1.02), _fresh_answer(1.02, 1.03)])
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)
    (lost_key,) = eng._lost_fresh_entries

    held = eng.tick(TRADING_TS + dt.timedelta(minutes=1))
    assert len(venue.placed) == 1, held.errors

    venue.history = Resp({"data": [history_row("CANCELLED", coid=lost)]})
    third = eng.tick(TRADING_TS + dt.timedelta(minutes=2))
    assert lost not in eng.broker._unsettled, "the venue's CANCELLED went unread"
    assert len(venue.placed) == 2, f"the contract stayed held after the venue settled the lost order: {third.errors}"
    assert limits(venue) == ["1.02", "1.03"], limits(venue)
    assert not refusals(third), third.errors
    assert lost_key not in eng._lost_fresh_entries, "a settled lost key was remembered"


def test_a_lost_fresh_entry_in_shadow_mode_took_the_old_road():
    """Shadow prices the order off the chain row, so its lost key is the chain row's and the same-key retry is the
    old road: nothing new is remembered."""
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01)]], mode="shadow")
    eng.tick(TRADING_TS)
    assert limits(venue) == ["1.01"] and eng._lost_fresh_entries == {}


# ======================================================================== V11: the key follows the fresh limit
def test_the_order_went_out_under_the_key_of_the_fresh_limit():
    """The key carries the limit to two decimals. A fresh limit is a NEW decision: the order must go out under the key
    of what is really sent (5.20), never under the chain row's (5.00), or a lost order could not be told from another
    decision, and a settled attempt of the chain row's decision would collide with it."""
    eng, venue, _pf = build(reads=Reads([result_of(read_of(5.10, 5.20))]), mode="read")
    eng.tick(OPEN)
    ((sent, key),) = venue.submitted
    assert sent.limit_price == 5.20 and key.endswith("|5.20#0"), key
    assert key == eng._idempotency_key(sent, OPEN)


def test_an_untagged_candidate_beside_a_lost_fresh_entry_stayed_held():
    """Only a ``long_term`` candidate triggers the re-read of a lost ``long_term`` entry. Any other candidate on the
    contract (here untagged: the news path) is held, as before, and nothing is re-read or placed."""
    venue = losing_venue()
    eng = fresh_engine_over(venue, [[_lt(1.01)], [entry(1.01)]])
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))
    assert len(venue.placed) == 1 and eng.broker._unsettled == {lost}
    assert refusals(second), second.errors
    assert not any(e.startswith("submit:") for e in second.errors), "an untagged candidate triggered a re-read"


# ----------------------------- the other CRITM-1 cases, with the entry read on (the old road is unchanged for them)
def test_a_lost_sell_did_not_hold_back_a_fresh_priced_buy_on_the_same_contract():
    """``test_a_lost_sell_does_not_hold_back_a_buy_on_the_same_contract``: held by contract AND side."""
    venue = losing_venue()
    adapter = broker(venue)
    with pytest.raises(BrokerError):
        adapter.submit(entry(0.97, side=Side.SELL), "exit|lost|sell")
    eng = fresh_engine_over(venue, [[_lt(1.01)]], adapter=adapter)
    result = eng.tick(TRADING_TS)
    assert len(venue.placed) == 2, result.errors
    assert limits(venue)[-1] == "1.02", limits(venue)
    assert not refusals(result), result.errors


def test_a_ghost_lost_yesterday_did_not_hold_a_fresh_priced_entry_today():
    """``test_a_ghost_lost_yesterday_does_not_hold_its_contract_today``: the hold is bounded by the session."""
    venue = losing_venue()
    clock = {"now": TRADING_TS}
    adapter = broker(venue, clock=lambda: clock["now"])
    with pytest.raises(BrokerError):
        adapter.submit(entry(1.01), "entry|lost|yesterday")
    tomorrow = TRADING_TS + dt.timedelta(days=1)
    clock["now"] = tomorrow
    eng = fresh_engine_over(venue, [[replace(_lt(1.01), submitted_at=tomorrow)]], adapter=adapter, at=tomorrow,
                            answers=[_fresh_answer(at=tomorrow)])
    result = eng.tick(tomorrow)
    assert len(venue.placed) == 2, f"yesterday's lost DAY order held today's entry: {result.errors}"
    assert not refusals(result), result.errors


def test_an_unreadable_register_held_a_fresh_priced_entry_not_the_cycle():
    """``test_an_unreadable_register_of_lost_orders_holds_the_entry_not_the_cycle``: no lost fresh entry is remembered, so
    nothing offers a re-read; the entry is held and the tick returns."""
    venue = losing_venue()
    adapter = broker(venue)

    def unreadable():
        raise RuntimeError("register corrupted")

    adapter.unsettled_legs = unreadable
    eng = fresh_engine_over(venue, [[_lt(1.01)]], adapter=adapter)
    result = eng.tick(TRADING_TS)
    assert venue.placed == [], result.errors
    assert any("could not be read" in e for e in refusals(result)), result.errors


# ======================================================================== R2-N1 (re-verification of fix round 2)
@pytest.mark.parametrize("mode", ["read", "read_resend"])
def test_a_second_candidate_on_the_contract_bought_another_lot_after_the_re_read(mode):
    """After the retry re-reads the lost order and the venue says FILLED, the register is empty, so a second ``long_term``
    candidate on the same contract in the SAME cycle is no longer held. The retry pass ran with the entry read off, so the
    contract guard (one entry read per contract per cycle) never saw the contract and the second candidate read a fresh
    price, got a new key and bought another lot (2 orders in ``read``, 3 in ``read_resend`` with a cancel). At 58e98316
    and with the mode ``off`` the identical candidate is stopped as a duplicate. One decision, one lot."""
    venue = losing_venue()
    # cycle 1 reads 1.02; the second candidate of cycle 2 would read 1.03 (a different key than the lost one's)
    eng = fresh_engine_over(venue, [[_lt(1.01)], [_lt(1.01), _lt(1.01)]], mode=mode,
                            answers=[_fresh_answer(1.01, 1.02), _fresh_answer(1.02, 1.03)])
    eng.tick(TRADING_TS)
    lost = _lost_fresh_key(eng, venue)
    venue._details = Resp({"data": [history_row("FILLED", filled="1", coid=lost)]})

    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    held = eng.portfolio.positions.get(PUT)
    assert held is not None and float(held.quantity) == 1.0, second.errors
    assert len(venue.placed) == 1, f"a second lot was bought on the same contract in one cycle: limits {limits(venue)}"
    assert any("already asked for the same contract" in e for e in second.errors), second.errors
