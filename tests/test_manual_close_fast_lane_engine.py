"""N16 (the Sell button acts at once, 20 Nov 2026), the engine side: ``Engine.run_requested_exits``.

On 19 Nov 2026 three real sales waited 25, 34 and 47 s for the next cycle start, then 12 to 17 s
inside the cycle (the chain read, the news, the reconcile), and the 12:02 sale was struck from a
quote 119 s old. The exit-only pass sells a requested lot without a cycle: the reconcile, ONE forced
held-contract read, then the SAME ``_run_exits`` and the SAME ``broker.submit`` as every other exit.

Every test here is named after a way the pass could have waited for the chain, sold on a price
nobody could date, sold a lot nobody asked to sell, sent a second order for one lot, run on a prod
profile, or become a second way to send an order. Everything runs against fakes and a fake clock: no
network, no sleeping. NOT measured here, and said so: the live latency (the estimate is 5 to 7 s in
the idle gap; nothing has run against the vendor) and any edge.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import logging
import textwrap
import types

import pytest

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.data.held_read import HeldReadResult
from tbot.engine import Engine, ExitResult, ManualAttempt
from tbot.ops.health import Level
from tbot.risk.exits import ExitRules, exit_limit
from tbot.risk.portfolio import Portfolio
from tests.test_held_read_engine import (
    CFG,
    OCC,
    OCC2,
    OPEN,
    PAID,
    WALL,
    Clock,
    SpyBroker,
    _real_path,
    _venue_row,
    chain_quote,
    held_read,
    ladder_at,
    result_of,
    snapshot_of,
)

OCC3 = "TSLA261030C00420000"
RULES = ExitRules(first_concession_ticks=3)          # the paper default
HELD = dt.timedelta(minutes=30)      # inside every clock: only the requested sale can fire


class Trace(list):
    """One shared log of what happened, in order."""


class Reads:
    """A fake ``held_reads``: logs every call to a shared trace and answers with what it was given."""

    def __init__(self, result: HeldReadResult | None = None, *, trace: Trace | None = None,
                 clock: Clock | None = None, delay_s: float = 0.0,
                 raises: Exception | None = None) -> None:
        self.result, self.trace = result, trace if trace is not None else Trace()
        self.calls: list[list[str]] = []
        self.clock, self.delay_s, self.raises = clock, delay_s, raises

    def __call__(self, symbols):
        self.calls.append(list(symbols))
        self.trace.append("read")
        if self.clock is not None and self.delay_s:
            self.clock.advance(self.delay_s)
        if self.raises is not None:
            raise self.raises
        return self.result if self.result is not None else HeldReadResult(requests=1)


class SleepyClock(Clock):
    """A host clock that can sleep: the wall clock moves and the monotonic one does not."""

    def sleep(self, seconds: float) -> None:
        self.wall += dt.timedelta(seconds=seconds)


class LoggingBroker(SpyBroker):
    """The simulator: counts every order, logs reconcile and submit to the shared trace."""

    def __init__(self, trace: Trace, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.trace = trace

    def reconcile(self):
        self.trace.append("reconcile")
        return super().reconcile()

    def submit(self, intent, key):
        self.trace.append("submit")
        return super().submit(intent, key)


class DecliningBroker(LoggingBroker):
    """The venue declines the first ``declines`` offers (cancelled, nothing filled), then fills."""

    def __init__(self, trace, declines: int, *a, **kw) -> None:
        super().__init__(trace, *a, **kw)
        self.declines = declines

    def submit(self, intent, key):
        if self.declines > 0:
            self.declines -= 1
            self.trace.append("submit")
            self.submitted.append((intent, key))
            order = PlacedOrder(order_id="declined-" + key[:8], idempotency_key=key,
                                status=OrderStatus.CANCELLED, intent=intent,
                                submitted_at=intent.submitted_at, venue="simulator")
            self._record(order)
            return order
        return super().submit(intent, key)


class RaisingBroker(LoggingBroker):
    """Every submit raises (nothing is known about the order); once one has, a sell shows as
    resting at the venue."""

    raised = False

    def submit(self, intent, key):
        self.trace.append("submit")
        self.submitted.append((intent, key))
        self.raised = True
        raise BrokerError("the venue timed out; an earlier order may still be live")

    def resting_sell_on_contract(self, occ):
        return self.raised


class RestingAfterDecline(DecliningBroker):
    """Declines the first offers like :class:`DecliningBroker`; ``rest`` says whether a sell now shows
    as resting at the venue (which, with an unknown outcome on the lot, blocks every later send)."""

    rest = False

    def resting_sell_on_contract(self, occ):
        return self.rest


def _bought(pf: Portfolio, occ: str, *, qty: int = 1, venue: str = "simulator") -> None:
    opened = OPEN - HELD
    pf.apply_fill(Fill(occ_symbol=occ, quantity=qty, price=PAID, fees=0.0, filled_at=opened,
                       spread_at_fill=0.04, venue=venue), fill_key=f"buy-{occ}")


def boom(what: str):
    def _raise(*_a, **_k):
        raise AssertionError(f"{what} was called by the exit-only pass")
    return _raise


def make(*, reads: Reads | None, mode: str = "act", lane: bool | object = True,
         lots: tuple[str, ...] = (OCC,), qty: int = 1, venue: str = "simulator",
         requested: tuple[str, ...] | None = None, broker=None, history=None, clock=None,
         trace: Trace | None = None, exit_rules: ExitRules | None = None, reconciled: bool = True,
         dry_run: bool = False, chain=None, **cfg) -> tuple[Engine, Portfolio, LoggingBroker, Clock]:
    """An engine on a plain (shared-ladder) lot, with a Sell request pending for it."""
    if trace is None:
        trace = getattr(reads, "trace", None)
    if trace is None:
        trace = Trace()
    clock = clock or Clock()
    pf = Portfolio(starting_cash=5000.0)
    for occ in lots:
        _bought(pf, occ, qty=qty, venue=venue)
    broker = broker or LoggingBroker(trace, clock=OPEN)
    eng = Engine(
        ladder=ladder_at(OPEN), portfolio=pf, broker=broker,
        config={**CFG, "held_read_mode": mode, "manual_close_fast_lane": lane,
                "manual_close_enabled": True, **cfg},
        fetch_news=(chain[1] if chain else boom("fetch_news")),
        fetch_chain=(chain[0] if chain else boom("fetch_chain")),
        propose=boom("the proposer"),
        exit_rules=exit_rules or RULES, dry_run=dry_run,
        marks=lambda: {occ: 9.10 for occ in lots},
        held_quotes=history if history is not None else (lambda missing: {}),
        held_reads=reads, host_clock=clock)
    eng.reconciled = reconciled
    eng.manual_close_requested = frozenset(lots if requested is None else requested)
    return eng, pf, broker, clock


def sold(broker: SpyBroker) -> list[str]:
    return [i.legs[0].quote.occ_symbol for i, _k in broker.submitted]


def good_read(occ: str = OCC, bid: float = 9.00, ask: float = 9.20, **kw):
    return result_of(held_read(bid=bid, ask=ask, occ=occ, **kw))


# ================================================================ the mistake itself
def test_a_requested_sale_waited_for_the_chain_read():
    """The chain read (7 to 13 s) and the news (1 s) came before the sale on all three real sales of
    19 Nov. The pass sells without either: ``fetch_chain``, ``fetch_news`` and the proposer raise if
    called, and the order of events is reconcile, read, submit."""
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads)
    results = eng.run_requested_exits(OPEN, [OCC])
    assert reads.trace == ["reconcile", "read", "submit"], reads.trace
    assert [r.outcome for r in results] == ["closed"], results
    assert sold(broker) == [OCC] and pf.positions[OCC].is_open is False
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "operator_manual" and intent.meta["exit"] is True
    assert intent.meta["book"] == "webull held read 2s measured", intent.meta["book"]
    assert intent.meta["printed_bid"] == 9.00


def test_the_exit_pass_was_run_as_a_cycle():
    """The pass is not a cycle: no ``begin_cycle``, no cycle count, no cadence look, no new chain
    snapshot, no news world. A pass that did any of these would distort the cadence monitor and
    start work the next cycle owns."""
    reads = Reads(good_read())
    eng, _pf, _broker, _ = make(reads=reads)
    eng.last_snapshot = snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0))
    before = (eng.cycles, eng._last_look, eng._armed_watch, eng.last_snapshot, eng.last_clusters)
    eng.run_requested_exits(OPEN, [OCC])
    after = (eng.cycles, eng._last_look, eng._armed_watch, eng.last_snapshot, eng.last_clusters)
    assert after == before, f"the pass changed cycle state: {before} -> {after}"


def test_the_exit_result_carried_no_timing_for_the_sell_line():
    """G-loop prints one timing line per pass from these fields: click, reconcile, read, order,
    outcome. Every instant is an aware datetime read off the host's clock, in order."""
    clock = Clock()
    reads = Reads(good_read(), clock=clock, delay_s=0.7)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock)
    result = eng.run_requested_exits(OPEN, [OCC])[0]
    assert isinstance(result, ExitResult)
    assert result.occ_symbol == OCC and result.outcome == "closed"
    assert result.reconcile_ran is True and result.read_requests == 1
    assert result.read_note == "ok", result.read_note
    for stamp in (result.reconcile_at, result.read_at, result.order_at):
        assert stamp is not None and stamp.tzinfo is not None, result
    assert result.reconcile_at <= result.read_at <= result.order_at, result
    assert (result.read_at - result.reconcile_at).total_seconds() == pytest.approx(0.7)
    assert result.limit is not None and 0.85 * 9.00 <= result.limit < 9.00
    assert 0 < len(result.words) <= 200, result.words


def test_the_exit_result_words_ran_past_two_hundred_characters():
    """``words`` is shown on the page: at most 200 characters, whatever the venue said."""
    long_reason = "x" * 500
    reads = Reads(HeldReadResult(skipped=long_reason))
    eng, _pf, _broker, _ = make(reads=reads)
    result = eng.run_requested_exits(OPEN, [OCC])[0]
    assert result.outcome == "failed" and len(result.words) <= 200, len(result.words)
    assert len(eng.manual_close_attempts[OCC].words) <= 200


# ========================================================== the price: one fresh read, never a book
def test_a_manual_sale_was_priced_off_a_two_minute_old_quote():
    """19 Nov 12:02: the 360 put was sold at a limit struck from a book quote 119 s old, because the
    manual rung tests no age. The pass prices off ONE forced read: with the book quote at 9.50 (119 s
    old) and the read at 9.00, the limit is struck from 9.00 less the shipped 3 ticks."""
    old = dataclasses.replace(chain_quote(bid=9.50, ask=9.70, last=9.60),
                              quoted_at=OPEN - dt.timedelta(seconds=119))
    reads = Reads(good_read(bid=9.00, ask=9.20))
    eng, _pf, broker, _ = make(reads=reads, history=lambda missing: {OCC: old})
    result = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [[OCC]], "the lot's book quote was trusted: the read was not forced"
    intent, _key = broker.submitted[0]
    assert intent.meta["printed_bid"] == 9.00 and intent.legs[0].quote.bid == 9.00
    ticks = intent.meta["concession_ticks"]
    assert ticks == 3, ticks
    assert intent.limit_price == exit_limit(intent.legs[0].quote, "immediate", sellable=None,
                                            unfilled=0, concession_ticks=ticks) == result.limit
    assert intent.limit_price == pytest.approx(8.85), intent.limit_price   # 3 ticks of $0.05


def test_the_lane_trusted_a_book_quote_that_was_not_old_enough_to_read():
    """The read is FORCED in the pass: a book quote only 2 s old (inside the 30 s bound a cycle
    accepts without a read) is not trusted either, because the pass has no cycle's own book behind
    it and a quote that fresh may still be one print behind the venue. The sale is struck from the
    read's bid (9.00), not the book's (9.50)."""
    fresh = dataclasses.replace(chain_quote(OCC, bid=9.50, ask=9.70, last=9.60),
                                quoted_at=OPEN - dt.timedelta(seconds=2))
    reads = Reads(good_read(bid=9.00, ask=9.20))
    eng, _pf, broker, _ = make(reads=reads)
    eng.last_snapshot = snapshot_of(fresh)
    eng.run_requested_exits(OPEN, [OCC])
    assert reads.calls == [[OCC]], "a 2 s old book quote was trusted without the forced read"
    intent, _key = broker.submitted[0]
    assert intent.meta["printed_bid"] == 9.00 and intent.meta["book"].startswith("webull held read")


def test_a_manual_sale_in_a_cycle_named_the_age_of_the_quote_it_was_sold_off():
    """In a normal cycle the manual rung still sells off the book (the lane is off), but the finding
    names the age: "priced off a quote 119s old". Reporting only; the order goes."""
    old = dataclasses.replace(chain_quote(bid=9.50, ask=9.70, last=9.60),
                              quoted_at=OPEN - dt.timedelta(seconds=119))
    eng, pf, broker, _ = make(reads=None, lane=False, history=lambda missing: {OCC: old})
    eng._run_exits(OPEN, {OCC: 9.60}, snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0)),
                   None)
    findings = eng.exit_findings()
    assert sold(broker) == [OCC] and pf.positions[OCC].is_open is False
    assert any("MANUAL SALE" in f and "119s" in f for f in findings), findings


def test_the_lane_sold_off_a_stale_or_unstamped_read():
    """No sale off a price nobody can date: a stamp 45 s old, no stamp, a one-sided quote, a quote
    for another contract, a read that raised and a skipped read each send NOTHING from the pass, say
    "no fresh read", and leave the lot open for the next cycle."""
    one_sided = held_read(bid=0.0, ask=5.0, mark=2.5)
    cases = {
        "a stamp 45 s old": good_read(stamp_age_s=45.0),
        "no stamp": good_read(stamp=False, mark=9.10),
        "a stamp in the future": good_read(stamp_age_s=-20.0),
        "one side only": result_of(one_sided),
        "another contract": HeldReadResult(reads={OCC: held_read(bid=9.0, ask=9.2, occ=OCC2)},
                                           requests=1),
        "a skipped read": HeldReadResult(skipped="breaker open (25s)"),
        "an empty answer": HeldReadResult(requests=1),
    }
    for name, result in cases.items():
        eng, pf, broker, _ = make(reads=Reads(result))
        out = eng.run_requested_exits(OPEN, [OCC])[0]
        assert sold(broker) == [] and pf.positions[OCC].is_open, f"{name}: a sale went out"
        assert out.outcome == "failed" and "no fresh read" in out.words, (name, out)
        attempt = eng.manual_close_attempts[OCC]
        assert attempt.phase == "failed" and attempt.lane is True, (name, attempt)
    eng, pf, broker, _ = make(reads=Reads(raises=RuntimeError("boom")))
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and out.outcome == "failed" and "no fresh read" in out.words
    assert "RuntimeError" in out.read_note, out.read_note


def test_the_lane_sold_off_a_book_quote_when_the_forced_read_gave_nothing():
    """"No fresh read, no order", pinned on the NO-SALE side (review E1). The lot HAS a book quote:
    a 2 s old one from the last cycle's snapshot (inside the 30 s a cycle accepts without a read), or a
    119 s old one from the history layer. The forced read gives nothing usable (a breaker, an empty
    answer, a stamp 45 s old, a reader that raised). The pass must send NO SELL: a lot with a book
    quote and no read must not fall through to the book. (Without the skip at the head of the exit
    loop the 2 s old snapshot quote was sold off, and only a words assertion noticed.)"""
    fresh = dataclasses.replace(chain_quote(OCC, bid=9.50, ask=9.70, last=9.60),
                                quoted_at=OPEN - dt.timedelta(seconds=2))
    old = dataclasses.replace(chain_quote(OCC, bid=9.50, ask=9.70, last=9.60),
                              quoted_at=OPEN - dt.timedelta(seconds=119))
    gave_nothing = {
        "a breaker": Reads(HeldReadResult(skipped="breaker open (25s)")),
        "an empty answer": Reads(HeldReadResult(requests=1)),
        "a stamp 45 s old": Reads(good_read(stamp_age_s=45.0)),
        "a reader that raised": Reads(raises=RuntimeError("boom")),
    }
    for name, reads in gave_nothing.items():
        for book, kwargs in (("a 2 s old snapshot quote", {}),
                             ("a 119 s old history quote",
                              {"history": lambda missing, q=old: {OCC: q}})):
            eng, pf, broker, _ = make(reads=reads, **kwargs)
            if not kwargs:
                eng.last_snapshot = snapshot_of(fresh)
            out = eng.run_requested_exits(OPEN, [OCC])[0]
            assert sold(broker) == [], f"{name} with {book}: the pass sold off the book"
            assert pf.positions[OCC].is_open and out.outcome == "failed", (name, book, out)
            assert "no fresh read" in out.words, (name, book, out.words)


def test_a_skipped_read_was_not_said_on_the_attempt():
    """The page says WHY the lane did not sell: the reader's own reason travels to the attempt."""
    eng, _pf, _broker, _ = make(reads=Reads(HeldReadResult(skipped="breaker open (25s)")))
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert "breaker open (25s)" in out.words and out.read_requests == 0
    assert out.read_note == "skipped: breaker open (25s)", out.read_note
    assert "breaker open (25s)" in eng.manual_close_attempts[OCC].words


def test_a_read_that_aged_while_the_reconcile_ran_was_sold_on():
    """The age is measured when the decision is made, not when the read arrived: a quote 25 s old on
    arrival with 8 s of clock before the sale is 33 s old, past the exits' 30 s."""
    clock = Clock()
    reads = Reads(good_read(stamp_age_s=25.0), clock=clock, delay_s=8.0)
    eng, pf, broker, _ = make(reads=reads, clock=clock)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and pf.positions[OCC].is_open and out.outcome == "failed"


# ================================================= the whole path, with the real classes
def test_the_lane_sold_end_to_end_through_the_real_reader_and_window():
    """The call path from the pass to the SDK and back with nothing faked but the SDK's own client:
    ``run_requested_exits`` -> ``_run_exits`` -> ``_held_read_picks`` -> ``HeldReader`` -> the shared
    request window -> ``WebullQuotes.held_snapshot`` -> the exit. ONE request, counted on the shared
    window before it went, and a sale struck from the venue's bid."""
    api, _reader, limiter, held = _real_path({OCC: _venue_row("9.00", "9.20")})
    eng, pf, broker, _ = make(reads=held)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert api.calls == [[OCC]], "the venue was not asked for the held contract, once"
    assert limiter.remaining(WALL) == 59, "the request was not counted on the shared window"
    assert out.outcome == "closed" and out.read_requests == 1 and out.read_note == "ok", out
    intent, _key = broker.submitted[0]
    assert intent.meta["printed_bid"] == 9.00 and intent.meta["book"] == "webull held read 2s measured"
    assert pf.positions[OCC].is_open is False


def test_a_full_window_or_an_open_breaker_sold_from_the_lane_without_a_request():
    """With no request to spare, or the shared breaker open, the reader asks nothing and the pass
    sells nothing, and the attempt says which: the request stays pending and the cycle sells it."""
    api, _reader, _limiter, held = _real_path({OCC: _venue_row("9.00", "9.20")}, window_left=0)
    eng, pf, broker, _ = make(reads=held)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert api.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open
    assert out.outcome == "failed" and out.read_requests == 0, out
    assert "no request to spare" in out.words and "no request to spare" in out.read_note, out

    api, reader, limiter, held = _real_path({OCC: _venue_row("9.00", "9.20")})
    reader._open_until = 1000.0 + 300.0
    eng, pf, broker, _ = make(reads=held)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert api.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open
    assert limiter.remaining(WALL) == 60, "a request that was never sent was counted"
    assert "breaker open" in out.words, out


def test_a_quiet_contract_the_venue_stamped_a_minute_ago_was_sold_from_the_lane():
    """The venue answered at once with a quote whose OWN stamp is 61 s old (a quiet contract): not a
    price the exit rules accept, so the pass sends nothing and says how old it was."""
    api, _reader, _limiter, held = _real_path({OCC: _venue_row("9.00", "9.20", stamp_age_s=61.0)})
    eng, pf, broker, _ = make(reads=held)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert api.calls == [[OCC]] and sold(broker) == [] and pf.positions[OCC].is_open
    assert out.outcome == "failed" and "61s" in out.words and out.read_requests == 1, out


class SlowBroker(LoggingBroker):
    """The simulator; every order it is handed takes 8 s of the host's clock to come back."""

    def __init__(self, trace, hostclock, *a, **kw) -> None:
        super().__init__(trace, *a, **kw)
        self.hostclock = hostclock

    def submit(self, intent, key):
        result = super().submit(intent, key)
        self.hostclock.advance(8.0)
        return result


def test_a_second_lot_was_sold_in_the_lane_on_a_read_that_aged_while_the_first_order_was_out():
    """The age at the DECISION protects every lot, not only the first. Lot 1's read is 2 s old and
    lot 2's 25 s old on arrival; lot 1's order takes 8 s to come back, so lot 2's quote is 33 s old
    when its sale is decided, past the exits' 30 s: lot 2 is not sold from the pass."""
    clock = Clock()
    reads = Reads(HeldReadResult(
        reads={OCC: held_read(bid=9.0, ask=9.2, stamp_age_s=2.0, occ=OCC),
               OCC2: held_read(bid=9.0, ask=9.2, stamp_age_s=25.0, occ=OCC2)}, requests=1))
    eng, pf, _b, _ = make(reads=reads, lots=(OCC, OCC2), clock=clock)
    eng.broker = broker = SlowBroker(reads.trace, clock, clock=OPEN)
    results = {r.occ_symbol: r for r in eng.run_requested_exits(OPEN, [OCC, OCC2])}
    assert sold(broker) == [OCC], f"the second lot was sold off a quote that was 33 s old: {sold(broker)}"
    assert results[OCC].outcome == "closed" and results[OCC2].outcome == "failed", results
    assert "no fresh read" in results[OCC2].words and "33s" in results[OCC2].words
    assert pf.positions[OCC2].is_open


def test_a_pass_that_refused_a_lot_at_decision_time_reset_its_alarm_counters():
    """Review E4. A pass that sends nothing leaves the cycle's counters as they were. The refusal at
    DECISION time (lot 2's read aged past 30 s while lot 1's order was out) came after the counters
    were popped, so it silently deleted lot 2's "EXIT NOT SENT" and "held back" runs."""
    clock = Clock()
    reads = Reads(HeldReadResult(
        reads={OCC: held_read(bid=9.0, ask=9.2, stamp_age_s=2.0, occ=OCC),
               OCC2: held_read(bid=9.0, ask=9.2, stamp_age_s=25.0, occ=OCC2)}, requests=1))
    eng, _pf, _b, _ = make(reads=reads, lots=(OCC, OCC2), clock=clock)
    eng.broker = broker = SlowBroker(reads.trace, clock, clock=OPEN)
    eng._deferred_exit_cycles[OCC2] = 2
    eng._unsent_exit_cycles[OCC2] = (2, "a sell rests on it")
    results = {r.occ_symbol: r for r in eng.run_requested_exits(OPEN, [OCC, OCC2])}
    assert sold(broker) == [OCC] and "33s" in results[OCC2].words, "lot 2 was not refused at decision"
    assert eng._deferred_exit_cycles.get(OCC2) == 2, "the held-back run of lot 2 was reset"
    assert eng._unsent_exit_cycles.get(OCC2) == (2, "a sell rests on it"), (
        "the not-sent run of lot 2 was reset")


# ======================================================== the gates: when the pass must not run
def test_the_lane_ran_with_the_read_in_shadow_or_off_mode():
    """``shadow`` is "sent, logged, decides nothing": a price from a read that decides nothing is a
    contradiction, so the pass is off. ``off`` and no reader are off too. The attempt says so."""
    for mode, reads in (("shadow", Reads(good_read())), ("off", Reads(good_read())),
                        ("act", None), ("Act", Reads(good_read())), (None, Reads(good_read()))):
        eng, pf, broker, _ = make(reads=reads, mode=mode)
        out = eng.run_requested_exits(OPEN, [OCC])[0]
        assert sold(broker) == [] and pf.positions[OCC].is_open, mode
        assert reads is None or reads.calls == [], f"mode {mode!r} read the venue"
        assert out.outcome == "failed" and "held read" in out.words, (mode, out)
        assert "held read" in eng.manual_close_attempts[OCC].words


def test_the_prod_profile_ran_the_fast_lane_in_the_engine():
    """The second lock behind the config pin: a dict that says true on a prod profile, a switch that
    is not exactly ``True`` (``1``, ``"true"``), ``manual_close_enabled`` false, and a profile that is
    not provably paper each send nothing and read nothing."""
    cases = {
        "prod profile": dict(profile="prod"),
        "no profile key": dict(profile=None),
        "a mistyped profile": dict(profile="Paper"),
        "switch is 1": dict(manual_close_fast_lane=1),
        "switch is a string": dict(manual_close_fast_lane="true"),
        "switch off": dict(manual_close_fast_lane=False),
        "manual close off": dict(manual_close_enabled=False),
    }
    for name, override in cases.items():
        reads = Reads(good_read())
        eng, pf, broker, _ = make(reads=reads)
        eng.config = {**eng.config, **override}
        out = eng.run_requested_exits(OPEN, [OCC])[0]
        assert reads.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open, name
        assert out.outcome == "failed", (name, out)


def test_the_lane_after_the_bell_sent_an_order():
    """Gate 4: inside the regular session only. After the bell the cycle's ladder is L0 and the
    request waits for the next open; the pass reads nothing and sends nothing."""
    after = OPEN.replace(hour=16, minute=5)
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads)
    out = eng.run_requested_exits(after, [OCC])[0]
    assert reads.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open
    assert out.outcome == "failed" and "session" in out.words, out
    # the control: the same call inside the session does sell, so the line above proves the clock
    eng, pf, broker, _ = make(reads=Reads(good_read()))
    assert eng.run_requested_exits(OPEN, [OCC])[0].outcome == "closed"


def test_the_lane_ran_before_the_first_reconcile():
    """After a restart, or a host sleep, ``reconciled`` is false and the venue is the authority on
    what exists: the pass does not decide anything until a cycle has reconciled."""
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads, reconciled=False)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open
    assert out.outcome == "failed" and "reconcile" in out.words, out


def test_the_lane_sent_a_dry_run_order():
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads, dry_run=True)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [] and sold(broker) == [] and out.outcome == "failed"
    assert pf.positions[OCC].is_open


def test_the_lane_sold_on_a_halted_ladder_or_a_dead_venue():
    """The pass never calls ``ladder.evaluate`` (stateful): it reads the level the last cycle set
    and the venue's own last health reading, and refuses when nothing may be sent anywhere."""
    reads = Reads(good_read())
    eng, _pf, broker, _ = make(reads=reads)
    eng.ladder = types.SimpleNamespace(level=Level.L0_HALTED)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [] and sold(broker) == [] and out.outcome == "failed"
    eng, _pf, broker, _ = make(reads=Reads(good_read()))
    eng._venue_halt = lambda now: "the venue did not answer"
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and out.outcome == "failed" and "venue" in out.words
    # L1 (an unpriced lot elsewhere) still may close, as `Level.may_close` says:
    eng, _pf, broker, _ = make(reads=Reads(good_read()))
    eng.ladder = types.SimpleNamespace(level=Level.L1_FROZEN)
    assert eng.run_requested_exits(OPEN, [OCC])[0].outcome == "closed"


# ===================================================== which lots: only what was asked, and held
def test_a_lot_nobody_asked_to_sell_was_sold_by_the_pass():
    """Two lots held. Only the one named by BOTH the caller and the pending set is read and sold; the
    other keeps its counters and its place."""
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads, lots=(OCC, OCC2), requested=(OCC,))
    eng._unfilled_exit_cycles[OCC2] = 4
    eng._unsent_exit_cycles[OCC2] = (3, "no quote to sell against")
    results = eng.run_requested_exits(OPEN, [OCC, OCC2])
    assert reads.calls == [[OCC]], reads.calls
    assert sold(broker) == [OCC] and pf.positions[OCC2].is_open
    by = {r.occ_symbol: r for r in results}
    assert by[OCC].outcome == "closed" and by[OCC2].outcome == "failed", by
    assert "no pending" in by[OCC2].words, by[OCC2].words
    assert eng._unfilled_exit_cycles[OCC2] == 4 and eng._unsent_exit_cycles[OCC2][0] == 3


def test_the_pass_wrote_lines_for_lots_it_was_not_asked_about():
    """``only`` keeps every other lot out of the loop entirely: not read, not sold, and no exit
    line written for it (a "no fresh read" line for a lot nobody asked about would read as a
    failed Sell on the next page)."""
    reads = Reads(good_read())
    # OCC2 is a requested Sell too, but this pass was not asked about it (`only` is the caller's list)
    eng, _pf, _broker, _ = make(reads=reads, lots=(OCC, OCC2), requested=(OCC, OCC2))
    lines = eng._run_exits(OPEN, {}, None, 0.0, only=frozenset({OCC}), lane=True)
    assert lines and all(line.startswith(OCC) for line in lines), lines
    assert reads.calls == [[OCC]]


def test_a_read_aged_between_the_loop_head_and_the_decision_was_sold_on():
    """HELD-WATCH-ACT's rule, for the pass: the age is measured at the instant the decision is made.
    The check at the head of the exit loop (before the counters are popped, E4) is not that instant:
    the lot's position-price-snapshot write and the rest of its iteration come after it. Here the
    read is 25 s old at the loop head and that write takes 8 s of the host's clock, so at the
    decision it is 33 s old: nothing is sold, and the lot's counters still stand."""
    clock = Clock()
    reads = Reads(good_read(stamp_age_s=25.0))
    eng, pf, broker, _ = make(reads=reads, clock=clock)

    def slow_write(*_a, **_k):
        clock.advance(8.0)

    eng._record_position_price_snapshot = slow_write
    eng._deferred_exit_cycles[OCC] = 2
    eng._unsent_exit_cycles[OCC] = (2, "a sell rests on it")
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [[OCC]], "the loop head did not pass the 25 s read, so this proved nothing"
    assert sold(broker) == [] and pf.positions[OCC].is_open, "a 33 s old read was sold on"
    assert out.outcome == "failed" and "no fresh read" in out.words and "33s" in out.words, out
    assert out.limit is None and out.order_at is None
    assert eng._deferred_exit_cycles.get(OCC) == 2
    assert eng._unsent_exit_cycles.get(OCC) == (2, "a sell rests on it")


def test_a_lane_pass_decided_a_lot_nobody_asked_to_sell():
    """Review E9 (hardening). A lot reached under ``lane=True`` that is NOT in
    ``manual_close_requested`` must not be decided by the pass: it would run the FULL ladder
    (``should_exit``, trail, give-back) off a fresh read. ``run_requested_exits`` cannot let that
    happen today (it checks the set twice); the exit loop does not trust that. Here the read says
    4.00 on a 9.00 lot (-56%, a stop under the ordinary ladder): nothing is sold, no line is written,
    and the lot's counters stay."""
    reads = Reads(HeldReadResult(reads={OCC: held_read(bid=4.00, ask=4.20, occ=OCC)}, requests=1))
    eng, pf, broker, _ = make(reads=reads, requested=())
    eng._unsent_exit_cycles[OCC] = (2, "no quote to sell against")
    lines = eng._run_exits(OPEN, {}, None, 0.0, only=frozenset({OCC}), lane=True)
    assert sold(broker) == [] and pf.positions[OCC].is_open, f"the ladder sold it: {lines}"
    assert lines == [], lines
    assert eng._unsent_exit_cycles[OCC] == (2, "no quote to sell against")
    # the control: the same read with the lot REQUESTED is a requested sale, not a ladder decision
    eng, pf, broker, _ = make(reads=Reads(HeldReadResult(
        reads={OCC: held_read(bid=4.00, ask=4.20, occ=OCC)}, requests=1)))
    eng._run_exits(OPEN, {}, None, 0.0, only=frozenset({OCC}), lane=True)
    assert [i.meta["reason"] for i, _k in broker.submitted] == ["operator_manual"]


NO_SNAPSHOT_WARNING = "quoted by no recent snapshot"


def test_a_sell_click_logged_a_fault_for_lots_it_never_decided(caplog):
    """The cycle's held-quote map logs "<occ> is held and quoted by no recent snapshot: it cannot be
    exited this cycle" for every held lot the book does not quote. In an exit-only pass that read as a
    fault on EVERY Sell click: for the lots the pass does not decide at all, and for the requested lot
    before its forced read lands. The pass is silent about the first and words the second in lane
    terms ("no fresh read ...; it is not sold from the pass now; the next cycle decides it"). The
    cycle's own warning, wording and behaviour are unchanged (the control at the end)."""
    reads = Reads(good_read())
    eng, _pf, broker, _ = make(reads=reads, lots=(OCC, OCC2), requested=(OCC,))
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
    assert sold(broker) == [OCC]
    noisy = [r.getMessage() for r in caplog.records if NO_SNAPSHOT_WARNING in r.getMessage()]
    assert noisy == [], f"the pass logged a fault for a lot it never decided: {noisy}"

    # the requested lot's forced read gave nothing: said in lane terms, at INFO, not as a fault
    caplog.clear()
    eng, _pf, broker, _ = make(reads=Reads(HeldReadResult(skipped="breaker open (25s)")),
                               lots=(OCC, OCC2), requested=(OCC,))
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
    assert sold(broker) == []
    messages = [r.getMessage() for r in caplog.records]
    assert not [m for m in messages if NO_SNAPSHOT_WARNING in m], messages
    lane_words = [r for r in caplog.records if "manual close lane: no fresh read for" in r.getMessage()]
    assert lane_words and lane_words[0].levelno == logging.INFO, messages
    assert OCC in lane_words[0].getMessage() and OCC2 not in lane_words[0].getMessage()
    assert "the next cycle decides it" in lane_words[0].getMessage()
    assert "breaker open" in lane_words[0].getMessage()

    # the control: a CYCLE's exit stage still says what it always said, for every lot it cannot quote
    caplog.clear()
    eng, _pf, _broker, _ = make(reads=None, lane=False, lots=(OCC, OCC2), requested=())
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng._run_exits(OPEN, {OCC: 9.10, OCC2: 9.10}, None, None)
    cycle_noise = [r.getMessage() for r in caplog.records if NO_SNAPSHOT_WARNING in r.getMessage()]
    assert len(cycle_noise) == 2 and all("cannot be exited this cycle" in m for m in cycle_noise)


def test_the_book_was_not_asked_whether_the_lot_was_gone():
    """The book is the authority on ``closed``: a line that says ``closed`` over a lot still held is
    ``sent``; a lot that is gone is ``closed`` whatever its last line said (a stop sold it)."""
    eng, pf, _broker, _ = make(reads=Reads(good_read()))
    line = f"{OCC} operator_manual: x [closed] @simulator"
    assert eng._manual_verdict(OCC, [line])[0] == "sent"
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=9.5, fees=0.0, filled_at=OPEN,
                       spread_at_fill=0.04, venue="simulator"), fill_key="sold-by-a-stop")
    failed = f"{OCC} operator_manual: x [no quote to sell against] @simulator"
    assert eng._manual_verdict(OCC, [failed])[0] == "closed"


def test_a_lot_the_caller_did_not_name_was_sold_by_the_pass():
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads, lots=(OCC, OCC2), requested=(OCC, OCC2))
    eng.run_requested_exits(OPEN, [OCC])
    assert reads.calls == [[OCC]] and sold(broker) == [OCC] and pf.positions[OCC2].is_open


def test_a_symbol_the_book_does_not_hold_was_sold_by_the_pass():
    """A request for a lot that is gone, or a short in the book, sends nothing and says why."""
    reads = Reads(good_read())
    eng, _pf, broker, _ = make(reads=reads, lots=(OCC,), requested=(OCC, OCC3))
    out = eng.run_requested_exits(OPEN, [OCC3])[0]
    assert reads.calls == [] and sold(broker) == [] and out.outcome == "failed"
    assert "open long lot" in out.words, out.words
    # a short in the book (an over-sell the ledger replayed) is never a lot to sell
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=-2, price=9.5, fees=0.0, filled_at=OPEN,
                       spread_at_fill=0.04, venue="simulator"), fill_key="an-over-sell")
    assert pf.positions[OCC].quantity == -1
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [] and sold(broker) == []
    assert out.outcome == "failed" and "open long lot" in out.words


def test_a_lot_at_another_venue_was_sold_by_the_pass():
    """The venue interlock holds in the pass: a lot held at Webull is not read or sold by a process
    wired to the simulator."""
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads, venue="webull")
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls == [] and sold(broker) == [] and pf.positions[OCC].is_open
    assert out.outcome == "failed" and "VENUE" in out.words.upper(), out


def test_two_contracts_and_two_lots_in_one_pass():
    """Two symbols: ONE read request (so one request on the window), two orders, no cross-talk."""
    reads = Reads(HeldReadResult(
        reads={OCC: held_read(bid=9.0, ask=9.2, occ=OCC),
               OCC2: held_read(bid=5.0, ask=5.2, occ=OCC2)}, requests=1))
    eng, pf, broker, _ = make(reads=reads, lots=(OCC, OCC2), qty=2)
    results = eng.run_requested_exits(OPEN, [OCC, OCC2])
    assert reads.calls == [[OCC, OCC2]], reads.calls
    assert sorted(sold(broker)) == sorted([OCC, OCC2])
    for intent, _k in broker.submitted:
        occ = intent.legs[0].quote.occ_symbol
        assert intent.quantity == 2
        assert intent.meta["printed_bid"] == {OCC: 9.0, OCC2: 5.0}[occ], (occ, intent.meta)
    assert [r.outcome for r in results] == ["closed", "closed"]
    assert all(not pf.positions[o].is_open for o in (OCC, OCC2))


def test_a_partial_fill_closed_the_request():
    """Quantity 2, 1 sold: the lot is still open, so the outcome is ``sent`` (never ``closed``), the
    attempt says so, and a second pass offers the rest."""
    broker = None
    reads = Reads(good_read(bid=9.00, ask=9.20))
    eng, pf, _b, _ = make(reads=reads, qty=2)
    eng.broker = broker = LoggingBroker(reads.trace, clock=OPEN, partial_fill_ratio=0.5,
                                        respect_quote_size=False)
    first = eng.run_requested_exits(OPEN, [OCC])[0]
    assert pf.positions[OCC].is_open and pf.positions[OCC].quantity == 1
    assert first.outcome == "sent", first
    attempt = eng.manual_close_attempts[OCC]
    assert attempt.phase == "sent" and "1 of 2" in attempt.words and attempt.limit == first.limit
    # the next pass offers the rest and closes it; the attempt is cleared with the lot
    reads.result = good_read(bid=9.00, ask=9.20, received=WALL)
    second = eng.run_requested_exits(OPEN, [OCC])[0]
    assert second.outcome == "closed" and not pf.positions[OCC].is_open
    assert [i.quantity for i, _k in broker.submitted] == [2, 1]
    assert OCC not in eng.manual_close_attempts


def test_a_declined_lane_offer_was_not_offered_again_in_the_pass():
    """EXIT-FILL retry, inside the pass as inside a cycle: the first offer is declined (cancelled, no
    fill), the retry goes one tick lower and fills. Two orders, two keys, never two live at once."""
    reads = Reads(good_read())
    eng, pf, _b, _ = make(reads=reads, exit_rules=ExitRules(first_concession_ticks=3,
                                                             retry_max_in_cycle=1))
    eng.broker = broker = DecliningBroker(reads.trace, 1, clock=OPEN)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert out.outcome == "closed" and not pf.positions[OCC].is_open
    assert len(broker.submitted) == 2
    (first, k1), (retry, k2) = broker.submitted
    assert k1 != k2 and retry.limit_price < first.limit_price
    assert retry.meta["retry_in_cycle"] == 1


def test_a_declined_lane_offer_was_called_closed():
    """With no retry left, a declined offer is ``sent`` and the lot is still open: the page says the
    offer was not filled and the next pass or cycle offers again."""
    reads = Reads(good_read())
    eng, pf, _b, _ = make(reads=reads)
    eng.broker = broker = DecliningBroker(reads.trace, 1, clock=OPEN)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert out.outcome == "sent" and pf.positions[OCC].is_open
    attempt = eng.manual_close_attempts[OCC]
    assert attempt.phase == "sent" and attempt.limit == broker.submitted[0][0].limit_price
    assert "not filled" in attempt.words, attempt.words


# ============================================================ one lot, one order
def test_two_orders_went_out_for_one_lot_after_a_wake():
    """The pass and the cycle share the engine's guards. A declined pass offer is cancelled and
    confirmed terminal before the cycle's own offer, so at most one sell is live at any moment; a
    second wake in the same second after the lot is gone makes no second order; and a raised submit
    sets ``_exit_outcome_unknown``, so the cycle sends nothing beside it."""
    # (a) declined by the pass, then sold by the cycle: two sequential orders, never concurrent
    reads = Reads(good_read())
    snap = snapshot_of(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10))
    eng, pf, _b, _ = make(reads=reads, chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.broker = broker = DecliningBroker(reads.trace, 1, clock=OPEN)
    eng.run_requested_exits(OPEN, [OCC])
    assert len(broker.submitted) == 1 and pf.positions[OCC].is_open
    eng.tick(OPEN + dt.timedelta(minutes=1))
    assert len(broker.submitted) == 2 and pf.positions[OCC].is_open is False

    # (b) a second wake in the same second, after the lot is sold: no second order
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads)
    eng.run_requested_exits(OPEN, [OCC])
    again = eng.run_requested_exits(OPEN, [OCC])[0]
    assert len(broker.submitted) == 1 and again.outcome == "failed", again

    # (c) a submit that raised leaves its outcome unknown: neither the next pass nor the cycle
    # sends a second sell beside one that may still be live
    reads = Reads(good_read())
    snap = snapshot_of(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10))
    eng, pf, _b, _ = make(reads=reads, chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.broker = broker = RaisingBroker(reads.trace, clock=OPEN)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert out.outcome == "failed" and "submit failed" in out.words, out
    assert OCC in eng._exit_outcome_unknown and len(broker.submitted) == 1
    reads.result = good_read(received=WALL)
    eng.run_requested_exits(OPEN, [OCC])
    assert len(broker.submitted) == 1, "the pass sent a second sell beside one that may be live"
    eng.tick(OPEN + dt.timedelta(minutes=1))
    assert len(broker.submitted) == 1, "the cycle sent a second sell beside one that may be live"
    assert pf.positions[OCC].is_open


def test_a_lot_the_reconcile_found_sold_was_sold_again():
    """The reconcile finds the lot gone (a venue sell filled in between): the pass books it, sends
    nothing, and says the lot left the book, so the app's resolve marks the request ``applied``."""
    reads = Reads(good_read())
    eng, pf, broker, _ = make(reads=reads)

    def reconcile():
        reads.trace.append("reconcile")
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=9.5, fees=0.0, filled_at=OPEN,
                           spread_at_fill=0.04, venue="simulator"), fill_key="venue-sold")
        return []

    broker.reconcile = reconcile
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and pf.positions[OCC].is_open is False
    assert out.outcome == "closed" and "reconcile" in out.words, out
    assert reads.calls == [], "a lot that was already out of the book was read"


def test_a_reconcile_that_raised_stopped_the_pass():
    """As ``tick`` does for every reconcile after the first: the failure is a finding and the pass
    goes on, because a venue hiccup must not be able to stop a requested sale."""
    reads = Reads(good_read())
    eng, _pf, broker, _ = make(reads=reads)

    def reconcile():
        raise RuntimeError("venue timeout")

    broker.reconcile = reconcile
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert out.reconcile_ran is False and out.outcome == "closed", out
    assert sold(broker) == [OCC]
    assert any("RuntimeError" in f for f in eng._late_venue_findings), eng._late_venue_findings


# ================================================= the stopwatch: its own, restored afterwards
def test_a_stale_clock_guard_refused_the_lane_order_after_an_idle_gap():
    """``_clear_to_send`` reads ``self._watch``, which belongs to the LAST cycle. The pass arms its
    own stopwatch: a host sleep in the idle gap before the pass (a stale watch would blame the old
    cycle) must not refuse the order, and must not write into the finished cycle's record."""
    clock = SleepyClock()
    snap = snapshot_of(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10))
    reads = Reads(good_read(), clock=None)
    eng, pf, _broker, _ = make(reads=reads, clock=clock, requested=(),
                              chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    cycle = eng.tick(OPEN)                       # a real cycle, which leaves its stopwatch behind
    assert pf.positions[OCC].is_open, "the control cycle sold the lot"
    eng.manual_close_requested = frozenset({OCC})
    stale_watch = eng._watch
    assert stale_watch is not None
    errors_before, level_before = list(cycle.errors), cycle.level
    clock.sleep(600.0)                           # the host slept after the cycle ended
    reads.result = good_read(received=clock.wall)
    out = eng.run_requested_exits(OPEN + dt.timedelta(seconds=620), [OCC])[0]
    assert out.outcome == "closed", f"the stale cycle watch refused the order: {out}"
    assert cycle.errors == errors_before and cycle.level == level_before, (
        "the pass wrote into the finished cycle's record")
    assert eng._watch is stale_watch, "the pass did not restore the cycle's stopwatch"
    assert eng.reconciled is True


def test_a_host_sleep_inside_the_pass_sent_an_order():
    """The other half: a sleep DURING the pass (the read took ten minutes of wall time and none of
    monotonic) is the exact failure OPS-D1 exists for. Nothing is sent, the lot stays open, and the
    next cycle reconciles first."""
    clock = SleepyClock()

    class SleepingReads(Reads):
        def __call__(self, symbols):
            result = super().__call__(symbols)
            clock.sleep(600.0)
            return result

    reads = SleepingReads(good_read(received=clock.wall + dt.timedelta(seconds=600)))
    eng, pf, broker, _ = make(reads=reads, clock=clock)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and pf.positions[OCC].is_open, "an order went out after a host sleep"
    assert out.outcome == "failed"
    assert eng.reconciled is False, "the next cycle was not made to reconcile first"
    assert OCC not in eng._exit_outcome_unknown, "a refusal made before the send was called unknown"
    assert OCC not in eng._deferred_exit_cycles, (
        "a send the clock guard refused was counted as an exit held back by a standing sell")


def test_a_host_sleep_note_inside_the_pass_was_lost():
    """Review E3, deviation 1: what the pass finds outside any cycle's record goes to the NEXT cycle's
    record (``_late_venue_findings``), as every late venue finding does. A host sleep inside the
    pass (the read took ten minutes of wall time and none of monotonic) is written by the clock guard
    onto the pass's own result; if that is not forwarded, the sleep is reported nowhere."""
    clock = SleepyClock()

    class SleepingReads(Reads):
        def __call__(self, symbols):
            result = super().__call__(symbols)
            clock.sleep(600.0)
            return result

    reads = SleepingReads(good_read(received=clock.wall + dt.timedelta(seconds=600)))
    eng, _pf, broker, _ = make(reads=reads, clock=clock)
    eng.run_requested_exits(OPEN, [OCC])
    assert sold(broker) == []
    assert any("slept" in finding.lower() for finding in eng._late_venue_findings), (
        f"the host sleep was reported nowhere: {eng._late_venue_findings}")


def test_a_venue_finding_of_the_passes_reconcile_was_lost():
    """The other source of ``stub.errors``: what the pass's own discovery found (a fill nobody here
    decided, a sell of a contract this book does not hold) reaches the next cycle's record."""
    reads = Reads(good_read())
    eng, _pf, _broker, _ = make(reads=reads)

    def discovered(found, result, now, snapshot):
        result.errors.append("the venue executed a sell of TSLA261030C00999000 nobody here decided")

    eng._book_discovered = discovered
    eng.run_requested_exits(OPEN, [OCC])
    assert any("nobody here decided" in finding for finding in eng._late_venue_findings), (
        eng._late_venue_findings)


def test_the_passes_own_findings_leaked_into_the_next_cycles_record(caplog):
    """The exit stage's findings made INSIDE the pass (here: the forced read gave nothing) are logged
    at WARNING and dropped, so they do not read as the next cycle's; a finding that was already
    waiting from before the pass is left exactly where it was."""
    reads = Reads(HeldReadResult(skipped="breaker open (25s)"))
    eng, _pf, _broker, _ = make(reads=reads)
    eng._exit_stage_findings.append("HELD ON A STALE BOOK: an earlier finding, not the pass's")
    with caplog.at_level(logging.WARNING, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
    assert eng._exit_stage_findings == ["HELD ON A STALE BOOK: an earlier finding, not the pass's"], (
        f"the pass left its own findings for the next cycle: {eng._exit_stage_findings}")
    assert any("manual close lane: HELD READ" in record.getMessage() and "breaker open" in
               record.getMessage() for record in caplog.records), [r.getMessage() for r in caplog.records]


def test_the_pass_did_not_restore_the_cycles_stopwatch():
    """The cycle's ``_watch`` and ``_watch_result`` come back exactly, even when the pass raises."""
    reads = Reads(raises=KeyboardInterrupt())
    eng, _pf, _broker, _ = make(reads=reads)
    marker_watch, marker_result = object(), object()
    eng._watch, eng._watch_result = marker_watch, marker_result
    with pytest.raises(KeyboardInterrupt):
        eng.run_requested_exits(OPEN, [OCC])
    assert eng._watch is marker_watch and eng._watch_result is marker_result
    eng, *_ = make(reads=Reads(good_read()))
    eng._watch, eng._watch_result = marker_watch, marker_result
    eng.run_requested_exits(OPEN, [OCC])
    assert eng._watch is marker_watch and eng._watch_result is marker_result


def test_the_pass_blanked_the_long_term_snapshots_the_cycle_still_had_to_read():
    """``_run_exits`` resets the three long_term exit-side snapshots at its top, for a cycle. A pass
    between a cycle and the code that reads them back must not blank them."""
    reads = Reads(good_read())
    eng, *_ = make(reads=reads)
    eng._long_term_exit_snapshots = {OCC: {"x": 1}}          # PAPER-5: one snapshot per lot, by contract
    eng._long_term_giveback_shadow = {"y": 2}
    eng._long_term_trend_shadow = {"z": 3}
    eng.run_requested_exits(OPEN, [OCC])
    assert eng._long_term_exit_snapshots == {OCC: {"x": 1}}
    assert eng._long_term_giveback_shadow == {"y": 2}
    assert eng._long_term_trend_shadow == {"z": 3}


# ======================================== an attempt that sent nothing reports no earlier offer
def _declined_then_held_back(*, lane_wired: bool):
    """A lot whose first offer (8.85) was declined, and whose NEXT attempt is held back by the
    unknown-outcome guard (an earlier submit's fate is unknown and a sell shows as resting)."""
    reads = Reads(good_read()) if lane_wired else None
    eng, pf, _b, _ = make(reads=reads, lane=lane_wired)
    eng.broker = broker = RestingAfterDecline(Trace(), 1, clock=OPEN)
    snap = snapshot_of(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10))
    eng._run_exits(OPEN, {OCC: 9.10}, snap, None)
    first = eng.manual_close_attempts[OCC]
    assert first.phase == "sent" and first.limit == pytest.approx(8.85), first
    broker.rest = True
    eng._exit_outcome_unknown.add(OCC)
    return eng, pf, broker, snap, reads


def test_a_cycle_attempt_that_sent_nothing_reported_the_limit_of_an_earlier_offer():
    """Review E2. ``_manual_sent`` (the limit and the instant of the last offer) was cleared only by
    the pass. Cycle 1 offers 8.85 and is declined; cycle 2 is refused ("no second sell is sent beside
    one that may still be live"): its attempt read ``failed`` with ``limit`` 8.85, so the page showed
    an offer that did not go out."""
    eng, pf, broker, snap, _reads = _declined_then_held_back(lane_wired=False)
    sent_before = len(broker.submitted)
    eng._run_exits(OPEN, {OCC: 9.10}, snap, None)
    attempt = eng.manual_close_attempts[OCC]
    assert len(broker.submitted) == sent_before and pf.positions[OCC].is_open, "a second sell went"
    assert attempt.phase == "failed" and "NOT SENT" in attempt.words, attempt
    assert attempt.limit is None, f"the attempt reported an offer that did not go out: {attempt}"


def test_a_lane_attempt_that_sent_nothing_reported_the_limit_of_an_earlier_offer():
    """The same, through the pass: the held-back pass sends nothing, so its result and its attempt carry
    no limit and no order instant (the G-loop timing line prints ``order +x.xs`` from ``order_at``)."""
    eng, pf, broker, _snap, reads = _declined_then_held_back(lane_wired=True)
    sent_before = len(broker.submitted)
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert reads.calls, "the pass did not read, so this proved nothing"
    assert len(broker.submitted) == sent_before and pf.positions[OCC].is_open, "a second sell went"
    assert out.outcome == "failed" and "NOT SENT" in out.words, out
    assert out.limit is None and out.order_at is None, (
        f"the pass reported an offer that did not go out: {out}")
    assert eng.manual_close_attempts[OCC].limit is None


def test_a_pass_whose_exit_stage_raised_reported_the_limit_of_an_earlier_offer():
    """The pass clears the lot's last-offer note BEFORE it runs the exit stage, so a stage that raised
    before its loop cannot leave an earlier offer's limit on the result."""
    eng, _pf, broker, _ = make(reads=Reads(good_read()))
    eng._manual_sent[OCC] = (8.85, WALL)               # an offer made by an earlier attempt

    def broken(*_a, **_k):
        raise RuntimeError("the exit stage raised")

    eng._run_exits = broken
    out = eng.run_requested_exits(OPEN, [OCC])[0]
    assert sold(broker) == [] and out.outcome == "failed", out
    assert out.limit is None and out.order_at is None, out
    assert eng.manual_close_attempts[OCC].limit is None


# ================================================= the cycle's own path: refresh, read, record
def test_a_click_after_the_pickup_was_missed_by_this_cycles_exit_stage():
    """T0: a request written after the pre-tick pickup waited a whole cycle. The exit stage calls
    ``manual_close_refresh`` at its top, so the SAME cycle's exit stage sells it. A hook that raises
    stops nothing; with the switch off the hook is never called."""
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    calls: list[int] = []

    def refresh():
        calls.append(1)
        eng.manual_close_requested = frozenset({OCC})

    eng, pf, broker, _ = make(reads=None, requested=(), chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.manual_close_refresh = refresh
    eng.tick(OPEN)
    assert calls and sold(broker) == [OCC] and pf.positions[OCC].is_open is False

    # a refresh that raises changes nothing about the stage
    eng, pf, broker, _ = make(reads=None, requested=(), chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []

    def broken():
        raise RuntimeError("the table is locked")

    eng.manual_close_refresh = broken
    result = eng.tick(OPEN)
    assert sold(broker) == [] and not any(e.startswith("exits:") for e in result.errors)

    # with the switch off the hook is not called at all
    calls.clear()
    eng, pf, broker, _ = make(reads=None, lane=False, requested=(),
                              chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.manual_close_refresh = refresh
    eng.tick(OPEN)
    assert calls == [] and sold(broker) == []


def test_a_cycle_sale_that_could_not_go_left_no_attempt():
    """The page needs the reason when the CYCLE could not sell a requested lot too: no quote to sell
    against is an attempt that failed, with ``lane`` false and the words the exit line carried."""
    eng, pf, broker, _ = make(reads=None, lane=False)
    eng._run_exits(OPEN, {}, snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0)), None)
    assert sold(broker) == [] and pf.positions[OCC].is_open
    attempt = eng.manual_close_attempts[OCC]
    assert isinstance(attempt, ManualAttempt)
    assert attempt.request_symbol == OCC and attempt.phase == "failed" and attempt.lane is False
    assert attempt.at.tzinfo is not None and "no quote to sell against" in attempt.words
    assert attempt.limit is None and len(attempt.words) <= 200


def test_the_attempt_of_a_lot_that_left_the_book_was_kept():
    """An attempt is only meaningful while the lot is open: a lot that closed (by this sale, a stop
    or the venue) takes its attempt with it, so a later re-buy of the same contract starts clean."""
    eng, pf, _broker, _ = make(reads=Reads(good_read()))
    eng.manual_close_attempts[OCC] = ManualAttempt(OCC, "failed", OPEN, True, None, "old")
    eng.run_requested_exits(OPEN, [OCC])
    assert pf.positions[OCC].is_open is False and OCC not in eng.manual_close_attempts
    # a stale entry for a contract that is not held at all is dropped at the next exit stage
    eng.manual_close_attempts[OCC3] = ManualAttempt(OCC3, "sent", OPEN, False, 1.0, "old")
    eng._run_exits(OPEN, {}, None, None)
    assert OCC3 not in eng.manual_close_attempts


# ================================================================== it is not a second path
def _order_path_problems(source: str) -> list[str]:
    """What in ``source`` would send an order or reach a broker: a ``.submit(`` call, an
    ``OrderIntent(`` construction, or any import naming a broker."""
    problems: list[str] = []
    for node in ast.walk(ast.parse(textwrap.dedent(source))):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "submit":
                problems.append("a .submit( call")
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "OrderIntent":
                problems.append("an OrderIntent( construction")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
            if any("broker" in n for n in names):
                problems.append("a broker import")
    return problems


def test_the_fast_lane_built_a_second_order_path():
    """The pass has no order code of its own: it calls ``_run_exits``, which holds the one exit
    ``broker.submit``. A body with ``.submit(``, ``OrderIntent(`` or a broker import fails the build.
    The detector is shown to work on a body that does each of the three (so this cannot pass
    vacuously)."""
    assert _order_path_problems(inspect.getsource(Engine.run_requested_exits)) == []
    assert _order_path_problems("def f(self):\n    self.broker.submit(a, b)") == [
        "a .submit( call"]
    assert _order_path_problems("def f():\n    return OrderIntent(legs=[])") == [
        "an OrderIntent( construction"]
    assert _order_path_problems("def f():\n    from tbot.broker import base") == [
        "a broker import"]


def test_the_exit_loop_has_one_exit_submit():
    """One implementation: the pass sends through the exit loop's own ``broker.submit`` (plus the
    retry's, which is the same call repeated for the same lot). The engine source reads the same
    two sites it did before this change."""
    def calls(source: str, what: str) -> int:
        total = 0
        for node in ast.walk(ast.parse(textwrap.dedent(source))):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                total += name == what
        return total

    whole = inspect.getsource(Engine)
    assert calls(whole, "submit") == 3, (
        "the engine's order sites changed: the entry path, the exit loop and its retry")
    assert calls(whole, "OrderIntent") == 1, "a second exit order was built somewhere"
    assert calls(inspect.getsource(Engine._run_exits), "submit") == 1
    assert calls(inspect.getsource(Engine._run_exits), "OrderIntent") == 1
    retry = inspect.getsource(Engine._retry_exit_in_cycle)
    assert calls(retry, "submit") == 1 and calls(retry, "OrderIntent") == 0


# ============================================ the line the exit stage writes, read back as a result
@pytest.mark.parametrize("line, outcome", [
    ("TSLA261030C00400000 operator_manual: x [closed] @simulator (book webull held read 2s "
     "measured)", "closed"),
    ("TSLA261030C00400000 operator_manual: x [PARTIAL: 1 of 2 sold; the remainder was cancelled "
     "and the rest of the position is still open] @simulator", "sent"),
    ("TSLA261030C00400000 operator_manual: x [did not fill; cancelled] @simulator", "sent"),
    ("TSLA261030C00400000 operator_manual: x [RETRY 1 of 1 at $8.90 against the freshly read bid "
     "$9.00 (tick term 3, the offer declined was $8.97): closed] @simulator", "closed"),
    ("TSLA261030C00400000 operator_manual: x [RETRY 1 of 1 at $8.90 against the cycle bid $9.00 "
     "(tick term 3, the offer declined was $8.97): did not fill; cancelled] @simulator", "sent"),
    ("TSLA261030C00400000 operator_manual: x [REFUSED by the venue: no size] @simulator", "failed"),
    ("TSLA261030C00400000 operator_manual: x [NOT SENT: a sell rests] @simulator", "failed"),
    ("TSLA261030C00400000 operator_manual: x [no quote to sell against] @simulator", "failed"),
    ("TSLA261030C00400000 operator_manual: x [submit failed: BrokerError: t] @simulator", "failed"),
    ("TSLA261030C00400000 operator_manual: x [dry run] @simulator", "failed"),
    ("TSLA261030C00400000 not evaluated [no fresh read: skipped: breaker open] @simulator",
     "failed"),
    ("TSLA261030C00400000 operator_manual: x [something nobody has seen before] @simulator",
     "failed"),
    ("a line that is not an exit line", "failed"),
])
def test_an_exit_line_was_read_as_the_wrong_outcome(line, outcome):
    """Unknown text is never read as a sale: only the exact words ``closed``, ``PARTIAL`` and
    ``did not fill; cancelled`` (with or without the retry prefix) say a sale or an offer happened."""
    assert ExitResult.from_line(line).outcome == outcome


def test_an_exit_line_with_the_lot_still_open_was_read_as_closed():
    """The book is the authority on ``closed``: a line that says closed with the lot still open (a
    fill the book refused) is an offer that went out, not a sale."""
    line = "TSLA261030C00400000 operator_manual: x [closed] @simulator"
    assert ExitResult.from_line(line, still_open=True).outcome == "sent"
    assert ExitResult.from_line(line, still_open=False).outcome == "closed"
    assert ExitResult.from_line("x [no quote to sell against] @s", still_open=False).outcome == \
        "closed"
