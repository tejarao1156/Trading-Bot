"""LONG-TERM-ENTRY-READ (wave 3, plan row 16, L-C2): a ``long_term`` entry the venue finished CANCELLED with no
fill is sent ONCE more, at a new fresh price, inside the same cycle.

This is the one money-path item that can send a SECOND order for one decision, and it reverses the "cancelled,
not chased" rule of ``Engine._cancel_remainder`` for exactly this case. The mistakes they guard: a second order
after a partial fill, after a cancel nobody confirmed, after a rejection; two orders filled for one decision (the
first order filling after its cancel was read); a re-send that reused the cancelled order's key, skipped the
risk rules, ran the cycle past its deadline or exhausted the sandbox's order-detail window (30 calls per 60 s: a
429 on a poll is an order whose fate is unknown); a re-send at a stale limit; more than one re-send; a re-send
counted twice by R20 and R16; a second order for a host that slept in between.

NOT measured here, and said so: that the paper venue fills a limit at the fresh ask, that the re-send is often
available (the cycle deadline and the detail window will often refuse it), any edge.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

import tbot.engine as engine_module
from tbot.broker.base import Fill, OrderStatus
from tbot.data.held_read import HeldReadResult
from tests._entry_read_support import (
    BOOK_ASK,
    OCC,
    OPEN,
    Clock,
    FakeTime,
    Reads,
    ScriptedVenue,
    build,
    candidate,
    entries,
    entry_read_meta,
    read_of,
    result_of,
)

FIRST = result_of(read_of(5.10, 5.20))
SECOND = result_of(read_of(5.20, 5.30))
BOTH = [FIRST, SECOND]


def _notes(result, stem):
    return [e for e in result.errors if e.startswith(stem)]


def _run(script, answers=BOTH, *, mode="read_resend", venue=None, **kw):
    venue = venue or ScriptedVenue(script)
    eng, venue, pf = build(reads=Reads(answers), venue=venue, mode=mode, **kw)
    return eng, venue, pf, eng.entry_reads, eng.tick(OPEN)


# ================================================================ the mistake itself, and the happy path
def test_a_cancelled_entry_was_re_sent_once_at_a_new_fresh_price():
    _eng, venue, pf, reads, result = _run(["cancel", "fill"])
    assert [i.limit_price for i, _k in venue.submitted] == [5.20, 5.30]
    assert reads.calls == [[OCC], [OCC]], "the re-send must be priced off a NEW read"
    (first, first_key), (second, second_key) = venue.submitted
    assert first_key != second_key
    done = entries(result)
    assert len(done) == 1 and done[0].fills and done[0].intent.limit_price == 5.30, "only the fill is an order"
    assert pf.positions[OCC].quantity == 1 and pf.positions[OCC].avg_cost == pytest.approx(5.30)
    record = entry_read_meta(second)
    assert (record["attempt"], record["resend_of"], record["first_limit"]) == (2, "sc1", 5.20)
    assert record["fresh_ask"] == 5.30 and record["used"] is True
    assert entry_read_meta(first)["attempt"] == 1
    assert "entry_resend" not in second.meta, "the transient marker leaked into the order's meta"
    assert _notes(result, "long_term: re-send after a cancel with no fill: " + OCC)
    assert any("the entry filled nothing" in e for e in result.errors), "the first cancel is still an error"
    assert venue.budgets[-1] == 8.0 and venue.budgets[0] > 8.0, venue.budgets
    assert venue.gets == ["sc1"], "the second look at the first order was not taken exactly once"


def test_a_cancelled_entry_was_sent_twice_after_a_partial_fill():
    """A fill, however small, spends the decision. (Quantity is 1 today; the guard is for the day it is not.)"""
    _eng, venue, pf, _reads, result = _run(["partial"])
    assert len(venue.submitted) == 1 and not _notes(result, "long_term: re-send")
    assert pf.positions[OCC].quantity == 1


def test_a_resend_followed_an_unconfirmed_cancel():
    """The adapter raises "outcome is unknown" when a cancel cannot be confirmed (the 11:43 ET shape of 20 Nov):
    the order may still be live and may fill later (25 Sep, 30 minutes on). No second order."""
    _eng, venue, _pf, reads, result = _run(["unknown"])
    assert len(venue.submitted) == 1 and reads.calls == [[OCC]]
    assert any(e.startswith("submit: BrokerError") for e in result.errors), result.errors
    assert not _notes(result, "long_term: re-send")


@pytest.mark.parametrize("what", ["reject", "expire", "raise"])
def test_a_resend_followed_a_rejection(what):
    """A rejection or an expiry is not a price problem, and a raise is an unknown outcome."""
    _eng, venue, _pf, _reads, result = _run([what])
    assert len(venue.submitted) == 1, what
    assert not _notes(result, "long_term: re-send"), "a refusal that is not a cancel must stay silent"


def test_two_orders_filled_for_one_decision():
    """The venue lies: the first order reads CANCELLED at the cancel and FILLED at the second look. A re-send
    here is two contracts for one decision. The second look stops it, and says why."""

    def lying(venue, order_id):
        order = venue.placed[order_id]
        fill = Fill(occ_symbol=OCC, quantity=1, price=5.20, fees=0.05, filled_at=OPEN, spread_at_fill=0.10,
                    venue=venue.venue)
        return dataclasses.replace(order, status=OrderStatus.FILLED, fills=[fill])

    _eng, venue, _pf, _reads, result = _run(["cancel"], venue=ScriptedVenue(["cancel"], second_look=lying))
    assert len(venue.submitted) == 1, "a second order went out beside an order the venue says filled"
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the second look shows the first order filled")


@pytest.mark.parametrize("look", ["none", "raises", "working"])
def test_a_resend_went_out_after_a_second_look_that_confirmed_nothing(look):
    def second_look(venue, order_id):
        if look == "raises":
            raise RuntimeError("detail read failed")
        if look == "none":
            return None
        return dataclasses.replace(venue.placed[order_id], status=OrderStatus.ACCEPTED)

    _eng, venue, _pf, _reads, result = _run(["cancel"], venue=ScriptedVenue(["cancel"], second_look=second_look))
    assert len(venue.submitted) == 1 and _notes(result, "long_term: re-send not sent")


def test_the_resend_reused_the_cancelled_orders_key():
    """An identical limit retires the cancelled attempt's key, so the re-send is ``#1``, never the old order."""
    same = result_of(read_of(5.10, 5.20))
    _eng, venue, _pf, _reads, _result = _run(["cancel", "fill"], answers=[same, same])
    (_, first_key), (_, second_key) = venue.submitted
    assert first_key.endswith("#0") and second_key.endswith("#1") and first_key != second_key


def test_the_resend_skipped_the_risk_rules(monkeypatch):
    """The second pass runs the loop body again: the chain row's decision is struck on a fresh account state, and
    if it now refuses, nothing is sent."""
    real, calls = engine_module.evaluate, []

    def third_refuses(intent, ctx, **kw):
        calls.append(intent.limit_price)
        decision = real(intent, ctx, **kw)
        if len(calls) == 3:                                        # pass 2, the chain row's own evaluate
            from tbot.risk.rules import RiskDecision, Verdict

            return RiskDecision(allowed=False, verdicts=[Verdict.fail("R14", "no buying power now")])
        return decision

    monkeypatch.setattr(engine_module, "evaluate", third_refuses)
    _eng, venue, _pf, reads, result = _run(["cancel", "fill"])
    assert calls[:3] == [5.00, 5.20, 5.00] and len(venue.submitted) == 1 and reads.calls == [[OCC]]
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the chain row's decision now refuses it (R14)")


def test_the_resend_took_a_fresh_price_the_rules_refuse():
    """The second read is wide: the fresh decision refuses it. No second order. The cycle's pair stays the FIRST
    attempt's (allowed, ask 5.20, the order that was sent and cancelled): a refused re-send is a second look and
    does not turn the row of an order that WAS sent into a refusal. The refusal is on the cycle's notes."""
    wide = result_of(read_of(4.60, 5.30))
    _eng, venue, _pf, _reads, result = _run(["cancel", "fill"], answers=[FIRST, wide])
    assert len(venue.submitted) == 1
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the fresh quote is refused by")
    (intent, decision), = [p for p in result.priced_candidates if p[0].legs[0].quote.occ_symbol == OCC]
    assert intent.limit_price == 5.20 and decision.allowed is True
    assert entry_read_meta(intent)["attempt"] == 1


def test_a_resend_of_a_failed_read_priced_off_the_stale_book_quote():
    """A second order at the chain row's stale limit is what ``_cancel_remainder`` forbids. If the new read gives
    nothing there is no second order, and if the FIRST order was priced off the chain row there is no re-send."""
    nothing = HeldReadResult(skipped="api.webull.com: breaker open (24s)")
    _eng, venue, _pf, _reads, result = _run(["cancel", "fill"], answers=[FIRST, nothing])
    assert len(venue.submitted) == 1
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": nothing was asked (api.webull.com: breaker")
    _eng, venue, _pf, reads, result = _run(["cancel", "fill"], answers=[nothing])
    assert len(venue.submitted) == 1 and venue.submitted[0][0].limit_price == BOOK_ASK and len(reads.calls) == 1
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the first order was priced off the chain row")


def test_the_resend_count_is_one():
    assert engine_module.LONG_TERM_ENTRY_RESENDS == 1
    _eng, venue, _pf, reads, _result = _run(["cancel", "cancel", "fill"])
    assert len(venue.submitted) == 2 and len(reads.calls) == 2, "a third order went out in one cycle"


def test_the_resend_ran_in_read_mode_or_shadow_mode():
    for mode in ("read", "shadow"):
        _eng, venue, _pf, _reads, result = _run(["cancel", "fill"], mode=mode)
        assert len(venue.submitted) == 1, mode
        assert not _notes(result, "long_term: re-send"), mode


def test_a_filled_resend_was_not_paired_by_learn_3_with_the_cancelled_order():
    """LEARN-3 pairs an entry order with its prediction row by contract and by the CYCLE clock within 2 s. Both
    orders of a re-send are stamped with the cycle clock, so the filled one pairs and the cancelled one cannot."""
    _eng, venue, _pf, _reads, result = _run(["cancel", "fill"])
    assert [i.submitted_at for i, _k in venue.submitted] == [OPEN, OPEN]
    assert entries(result)[0].intent.submitted_at == OPEN


def test_a_resend_counted_twice_in_r20_or_r16():
    """A cancelled order spent nothing and a long_term fill charges neither R16 counter: after a cancel and a
    fill the day shows no trade and no spend for the other proposers, and one lot."""
    eng, _venue, pf, _reads, _result = _run(["cancel", "fill"])
    assert eng.trades_today(OPEN) == 0 and eng.spent_today(OPEN) == 0.0
    assert pf.positions[OCC].quantity == 1


def test_a_cancelled_first_order_was_missing_from_the_ledger():
    """Both orders reach the ledger hook, each with its own order id and key: the cancelled one is the record of
    what happened, the filled one the record of the lot."""
    seen = []
    eng, _venue, _pf = build(reads=Reads(BOTH), venue=ScriptedVenue(["cancel", "fill"]), on_order=seen.append)
    eng.tick(OPEN)
    assert [o.status for o in seen] == [OrderStatus.CANCELLED, OrderStatus.FILLED]
    assert len({o.order_id for o in seen}) == 2 and len({o.idempotency_key for o in seen}) == 2
    assert [o.intent.limit_price for o in seen] == [5.20, 5.30]


def test_a_host_that_slept_between_the_attempts_sent_the_resend():
    """The clock guard asks before every send: a host that slept after the first cancel sends nothing."""
    clock = Clock()

    def sleeps(n):
        if n == 1:
            clock.wall += dt.timedelta(seconds=3600)               # the wall clock moved, the monotonic did not
            clock.mono += 1.0

    eng, venue, _pf = build(reads=Reads(BOTH), venue=ScriptedVenue(["cancel", "fill"], on_submit=sleeps),
                            clock=clock)
    eng.begin_cycle(OPEN)
    eng.tick(OPEN)
    assert len(venue.submitted) == 1, "a second order went out after the host slept"
    assert len(eng.entry_reads.calls) == 1, "a read was sent for a re-send that a slept host could not send"


# ================================================================ room, the deadline and the venue's window
def _timed(script, *, step_s, delay_s=0.0, detail_room=(30, 0), monkeypatch):
    ft = FakeTime()
    venue = ScriptedVenue(script, fake_time=ft, step_s=step_s, detail_room=detail_room)
    reads = Reads(BOTH, fake_time=ft, delay_s=delay_s)
    eng, venue, _pf = build(reads=reads, venue=venue, fake_time=ft, monkeypatch=monkeypatch)
    return venue, reads, eng.tick(OPEN)


def test_the_resend_ran_the_cycle_past_its_deadline(monkeypatch):
    """The first attempt took 25 s of the 30 s cycle: under the 6 s a re-send needs, nothing is read or sent."""
    venue, reads, result = _timed(["cancel", "fill"], step_s=25.0, monkeypatch=monkeypatch)
    assert len(venue.submitted) == 1 and len(reads.calls) == 1
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": 5.0s of the 30s cycle left, under the 6.0s")


def test_the_resend_read_spent_the_room_the_order_needed(monkeypatch):
    """11 s left before the read (enough), 5 s after a 6 s read (not enough): no order, and the note says so."""
    venue, reads, result = _timed(["cancel", "fill"], step_s=19.0, delay_s=[0.0, 6.0], monkeypatch=monkeypatch)
    assert len(venue.submitted) == 1 and len(reads.calls) == 2
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the read left 5.0s of the cycle")


def test_the_resend_exhausted_the_order_detail_window(monkeypatch):
    """The sandbox allows 30 order-detail calls per 60 s and a cancelled order spends 11 to 15: the room the
    adapter reports decides. With 12 calls left not even the smallest re-send fits (worst case 17): refused. With
    18 left the 4 s budget fits and it goes, with THAT budget, not the whole 8 s."""
    venue, _reads, result = _timed(["cancel", "fill"], step_s=8.0, detail_room=(12, 0), monkeypatch=monkeypatch)
    assert len(venue.submitted) == 1
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the venue's order-detail window has room for 12")
    venue, _reads, result = _timed(["cancel", "fill"], step_s=8.0, detail_room=(18, 0), monkeypatch=monkeypatch)
    assert len(venue.submitted) == 2 and venue.budgets[-1] == 4.0, venue.budgets
    venue, _reads, result = _timed(["cancel", "fill"], step_s=8.0, detail_room=(30, 0), monkeypatch=monkeypatch)
    assert len(venue.submitted) == 2 and venue.budgets[-1] == 8.0


def test_the_window_was_checked_only_before_the_resend_read(monkeypatch):
    """The order-detail window is read before the read AND after it: the first look can say yes and the room can
    be gone when the answer is back (another call used it). With 5 calls left after the read nothing is sent."""
    ft = FakeTime()
    venue = ScriptedVenue(["cancel", "fill"], fake_time=ft, step_s=8.0)

    def read_and_spend_the_window(_reads):
        venue.detail_room = (5, 0)
        return SECOND

    eng, venue, _pf = build(reads=Reads([FIRST, read_and_spend_the_window], fake_time=ft), venue=venue,
                            fake_time=ft, monkeypatch=monkeypatch)
    result = eng.tick(OPEN)
    assert len(venue.submitted) == 1, "a re-send went out with no room left in the order-detail window"
    assert _notes(result, "long_term: re-send not sent: " + OCC + ": the venue's order-detail window has room for 5")


def test_a_second_resend_was_queued_for_a_resend():
    """One re-send only. The loop does not queue one for a re-send, and the queueing itself refuses a candidate
    that carries the marker: two locks, the second tested on its own."""
    from types import SimpleNamespace

    from tbot.broker.base import PlacedOrder

    eng, venue, _pf, _reads, _result = _run(["fill"])
    book = candidate()
    order = PlacedOrder(order_id="x1", idempotency_key="k1", status=OrderStatus.CANCELLED, intent=book,
                        submitted_at=OPEN, fills=[], reject_reason=None, venue=venue.venue)
    venue.placed["x1"] = order
    record = {"used": True, "usable": True}
    note = SimpleNamespace(errors=[])
    queued = eng._queue_entry_resend(order, book, book, record, engine_module.time.monotonic(), note,
                                     mode="read_resend")
    assert queued is not None and queued.meta["entry_resend"]["of"] == "x1", note.errors
    again = eng._queue_entry_resend(order, queued, queued, record, engine_module.time.monotonic(), note,
                                    mode="read_resend")
    assert again is None, "a re-send was queued for a re-send"
    assert eng._queue_entry_resend(order, book, book, record, engine_module.time.monotonic(), note,
                                   mode="read") is None, "a re-send was queued outside read_resend"


def test_the_entry_read_cost_one_request_per_attempt():
    """The cost per buy, in requests: ONE read per entry attempt (two with a re-send), each counted on the shared
    window by the reader. A cycle with a refused candidate sends none."""
    _eng, _venue, _pf, reads, _result = _run(["fill"])
    assert len(reads.calls) == 1
    _eng, _venue, _pf, reads, _result = _run(["cancel", "fill"])
    assert len(reads.calls) == 2
    _eng, _venue, _pf, reads, _result = _run(["fill"], intents=[candidate(quote_age_s=5000.0)])
    assert len(reads.calls) == 0
