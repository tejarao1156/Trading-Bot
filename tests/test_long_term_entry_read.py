"""LONG-TERM-ENTRY-READ (wave 3, plan row 16, L-C1): a ``long_term`` entry is priced off a FRESH read of the
picked contract, and every risk rule judges that price again.

The mistakes they guard (each test is named after one): an entry priced off a warm row two minutes old (24 of 34
warm entries were cancelled on 19 and 20 Nov: the limit was a stale ask); a failed read that refused or invented a
price; a fresh read that carried the chain row's open interest or greeks away; a read for another contract, from
the future, too old or older than the row that priced the pick; a read sent for a candidate nobody would send, on
a dry run, in the shadow tier or on a prod profile; the shadow mode moving a decision; the rules not run again on
the price that will be paid; a fault in the new code ending the cycle or sending an order unjudged; a repriced
entry beside a lost order; a second order site.

Everything runs through a real ``Engine.tick`` against fakes and a fake clock: no network, no sleeping. NOT
measured here, and said so: that cancels fall, any edge, how the paper venue fills a limit at the fresh ask.
"""
from __future__ import annotations

import ast
import datetime as dt
import re
from pathlib import Path

import pytest

import tbot
import tbot.engine as engine_module
from tbot.data.held_read import HeldReadResult
from tbot.risk.order import Side
from tests._entry_read_support import (
    BOOK_ASK,
    OCC,
    OPEN,
    WALL,
    Clock,
    Reads,
    ScriptedVenue,
    build,
    candidate,
    entries,
    entry_read_meta,
    read_of,
    result_of,
    shape,
)
from tests._order_sites import assert_order_sites

SRC = Path(tbot.__file__).resolve().parent
FRESH = result_of(read_of(5.10, 5.20))


def _tick(reads=None, **kw):
    reads = Reads([FRESH]) if reads is None else reads
    eng, venue, pf = build(reads=reads, **kw)
    return eng, venue, pf, reads, eng.tick(OPEN)


# ======================================================================= the mistake itself
def test_an_entry_was_priced_off_a_quote_two_minutes_old():
    """The chain row said 5.00 and was 95 s old; the read says 5.20 and is 2 s old. The order is struck at 5.20,
    its target follows the fresh ask, and the order carries both prices and both ages."""
    _eng, venue, _pf, reads, result = _tick()
    assert reads.calls == [[OCC]], "the picked contract was not read once before the entry"
    intent, _key = venue.submitted[0]
    assert intent.limit_price == 5.20, f"the order was struck at {intent.limit_price}, the stale ask"
    assert intent.profit_target == pytest.approx(0.15 * 5.20 * 100.0), "the target stayed on the chain row's ask"
    assert intent.quote_age_s == pytest.approx(2.0)
    assert len(entries(result)) == 1 and entries(result)[0].fills
    record = entry_read_meta(intent)
    assert (record["mode"], record["attempt"], record["used"], record["usable"]) == ("read_resend", 1, True, True)
    assert (record["book_ask"], record["fresh_ask"], record["drift"]) == (5.00, 5.20, pytest.approx(0.20))
    assert record["book_quote_age_s"] == 95.0 and record["fresh_age_s"] == pytest.approx(2.0)
    lt = intent.meta["long_term"]
    assert lt["cost"] == pytest.approx(520.0) and lt["quote_age_s"] == pytest.approx(2.0)
    assert lt["carried"] is False and lt["book_tier"] == "warm"
    assert lt["quote_stamp"] == WALL.isoformat(), "the stamp must be the instant the read arrived"


def test_a_failed_read_refused_the_entry_instead_of_falling_back():
    """Line 58 of the operator's table (answered "Yes"): if the fresh read fails, buy off the normal price as
    today. A refusal here would be a feature that removes entries on a vendor hiccup."""
    reads = Reads([HeldReadResult(skipped="api.webull.com: breaker open (24s)")])
    _eng, venue, _pf, _reads, result = _tick(reads)
    assert len(venue.submitted) == 1 and venue.submitted[0][0].limit_price == BOOK_ASK
    record = entry_read_meta(venue.submitted[0][0])
    assert (record["usable"], record["used"], record["asked"]) == (False, False, False)
    assert "breaker open" in record["why"]
    assert any(e.startswith("long_term: entry read gave nothing, priced off the chain row: " + OCC)
               for e in result.errors), result.errors
    assert not any(e.startswith("ENTRY READ FAILED") for e in result.errors), "a skip is not a fault"


def test_a_one_sided_fresh_quote_priced_an_entry_off_the_stale_ask():
    """The venue answered, freshly, with NO ask. That is not a failed read: it says there is nothing to buy.
    Buying at the chain row's stale 5.00 would be perverse, so the entry is refused with R3's own words."""
    reads = Reads([result_of(read_of(0.0, 5.20))])
    _eng, venue, _pf, _reads, result = _tick(reads)
    assert venue.submitted == [], "an order went out against a market the read said was not there"
    (_intent, decision), = [p for p in result.priced_candidates if p[0].legs[0].quote.occ_symbol == OCC]
    assert decision.allowed is False and "R3" in decision.reason_codes
    assert any(e.startswith("long_term: refused on the fresh quote: " + OCC) for e in result.errors)


def test_a_fresh_read_with_a_wider_spread_still_bought():
    """The chain row's 2% spread passed R3 and R6; the fresh bid/ask is 12% wide. The rules judge the price
    that will be paid: refused, and the prediction pair says so with the fresh numbers."""
    reads = Reads([result_of(read_of(4.60, 5.20))])
    _eng, venue, _pf, _reads, result = _tick(reads)
    assert venue.submitted == []
    (intent, decision), = result.priced_candidates
    assert intent.limit_price == 5.20 and decision.allowed is False, "the pair did not become the fresh decision"
    assert {"R3", "R6"} & set(decision.reason_codes), decision.reason_codes
    assert decision in result.decisions


def test_a_fresh_ask_above_the_envelope_still_bought():
    """$1,490 held plus the book's $500 is $1,990, inside the $2,000 envelope (R21). At the fresh $5.20 it is
    $2,010: refused."""
    eng, venue, _pf = build(reads=Reads([FRESH]), held=[("TSLA260925C00400000", 14.90)])
    result = eng.tick(OPEN)
    assert venue.submitted == [], "R21 was not judged on the fresh cost"
    (_, decision), = [p for p in result.priced_candidates if p[0].legs[0].quote.occ_symbol == OCC]
    assert "R21" in decision.reason_codes, decision.reason_codes
    # the same book with the read OFF is allowed: the refusal is the read's, not the fixture's
    eng, venue, _pf = build(reads=None, mode="off", held=[("TSLA260925C00400000", 14.90)])
    eng.tick(OPEN)
    assert len(venue.submitted) == 1


def test_the_fresh_quote_replaced_the_books_open_interest_and_greeks():
    """A read row is not a listing row: R3 needs the book's KNOWN open interest and R4 the book's delta."""
    _eng, venue, _pf, _reads, _result = _tick()
    q = venue.submitted[0][0].legs[0].quote
    assert (q.bid, q.ask) == (5.10, 5.20)
    assert q.open_interest == 500 and q.open_interest_known is True
    assert q.delta == 0.35 and q.volume == 1200.0
    assert q.fetched_at == WALL and q.carried is False and q.quoted_at == WALL - dt.timedelta(seconds=2)


@pytest.mark.parametrize("name,answer", [
    ("a read whose quote is for another contract",
     result_of(read_of(5.10, 5.20, quote_occ="TSLA260925C00460000"))),
    ("a read filed under another contract", result_of(read_of(5.10, 5.20, occ="TSLA260925C00460000"))),
])
def test_a_fresh_read_for_another_contract_priced_the_entry(name, answer):
    _eng, venue, _pf, _reads, _result = _tick(Reads([answer]))
    assert venue.submitted[0][0].limit_price == BOOK_ASK, name
    assert entry_read_meta(venue.submitted[0][0])["usable"] is False


def test_a_read_stamped_in_the_future_priced_an_entry():
    """A stamp ahead of the clock reads as age zero, the freshest quote there could be, from a wrong clock."""
    _eng, venue, _pf, _reads, _result = _tick(Reads([result_of(read_of(5.10, 5.20, stamp_age_s=-10.0))]))
    assert venue.submitted[0][0].limit_price == BOOK_ASK
    assert "ahead" in entry_read_meta(venue.submitted[0][0])["why"]


def test_a_read_older_than_the_exit_bound_priced_an_entry():
    """29 s old at receipt, 5 s of the request's own time, 34 s old at the decision: past the exits' 30 s."""
    clock = Clock()
    reads = Reads([result_of(read_of(5.10, 5.20, stamp_age_s=29.0))], clock=clock, delay_s=0.0)
    eng, venue, _pf = build(reads=reads, clock=clock)
    clock.advance(5.0)                                             # the host's clock moves on before the judge
    eng.tick(OPEN)
    assert venue.submitted[0][0].limit_price == BOOK_ASK
    assert "34s old" in entry_read_meta(venue.submitted[0][0])["why"]


def test_a_read_older_than_the_books_own_row_priced_an_entry():
    """A read stamped before the chain row's own stamp is the same book or an older one: not fresher."""
    book_stamp = WALL - dt.timedelta(seconds=1)
    intent = candidate(quoted_at=book_stamp)
    eng, venue, _pf = build(reads=Reads([result_of(read_of(5.10, 5.20, stamp_age_s=3.0))]), intents=[intent])
    eng.tick(OPEN)
    assert venue.submitted[0][0].limit_price == BOOK_ASK
    assert "not newer" in entry_read_meta(venue.submitted[0][0])["why"]


def test_a_naive_clock_priced_an_entry():
    """CLAUDE.md section 1: a naive datetime is an error, not a default-to-UTC. No age, so no fresh price."""
    clock = Clock(wall=dt.datetime(2026, 9, 3, 15, 0, 20))       # naive
    _eng, venue, _pf, _reads, _result = _tick(clock=clock)
    assert venue.submitted[0][0].limit_price == BOOK_ASK


def test_the_read_was_sent_for_a_candidate_a_rule_had_refused():
    """The read can only REMOVE an entry the chain row allowed: a candidate the rules refused sends no request."""
    intents = [candidate(quote_age_s=5000.0)]                      # R9: far over the chain-staleness bound
    _eng, venue, _pf, reads, result = _tick(intents=intents)
    assert reads.calls == [] and venue.submitted == []
    (_, decision), = result.priced_candidates
    assert "R9" in decision.reason_codes


def test_a_dry_run_sent_an_entry_read():
    _eng, venue, _pf, reads, _result = _tick(dry_run=True)
    assert reads.calls == [] and venue.submitted == []


def test_a_shadow_tier_long_term_sent_an_entry_read():
    """A shadow-tier candidate is priced, judged and recorded and never handed to the venue: no request."""
    _eng, venue, _pf, reads, result = _tick(cfg_extra={"long_term_mode": "shadow"})
    assert reads.calls == [] and venue.submitted == []
    assert result.priced_candidates, "the shadow tier must still record its priced candidate"


@pytest.mark.parametrize("profile", ["prod", None, "paper "])
def test_a_prod_profile_ran_the_entry_read(profile):
    """The engine's second lock: anything but the exact profile ``paper`` is off, whatever the mode says."""
    extra = {"profile": profile} if profile is not None else {}
    eng, venue, _pf = build(reads=Reads([FRESH]), cfg_extra=extra)
    if profile is None:
        eng.config.pop("profile")
    result = eng.tick(OPEN)
    assert eng._entry_read_mode() == "off"
    assert eng.entry_reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK
    assert entry_read_meta(venue.submitted[0][0]) is None, result.errors


@pytest.mark.parametrize("mode", [None, "", "Read", "read ", "on", True, 1, "READ_RESEND"])
def test_an_unreadable_mode_priced_an_entry_off_a_read(mode):
    """An unreadable value is never read as the nearest mode: it is ``off``."""
    eng, venue, _pf = build(reads=Reads([FRESH]), mode=None, cfg_extra={"long_term_entry_read_mode": mode})
    eng.tick(OPEN)
    assert eng.entry_reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK


def test_a_book_that_was_not_the_webull_chain_sent_an_entry_read():
    _eng, venue, _pf, reads, _result = _tick(snapshot_source="cboe")
    assert reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK
    eng, venue, _pf = build(reads=Reads([FRESH]), book_source=None)        # no named source: no read
    eng.tick(OPEN)
    assert eng.entry_reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK


def test_a_missing_age_bound_made_the_read_unbounded():
    eng, venue, _pf = build(reads=Reads([FRESH]), exit_rules=None)
    eng.tick(OPEN)
    assert eng.entry_reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK


# ======================================================================= shadow and off change nothing
def test_the_entry_read_in_shadow_mode_changed_a_decision():
    """Shadow reads and records and decides nothing: the same cycle in ``off`` and in ``shadow`` produces the
    same orders, keys, limits, decisions, pairs and errors. Run on a read that would be allowed and on one that
    the rules would refuse."""
    for answer, allowed in ((FRESH, True), (result_of(read_of(4.60, 5.20)), False)):
        off_eng, _off_venue, _ = build(reads=None, mode="off")
        off = shape(off_eng.tick(OPEN))
        eng, venue, _ = build(reads=Reads([answer]), mode="shadow")
        result = eng.tick(OPEN)
        assert shape(result) == off, "shadow changed a decision"
        record = entry_read_meta(venue.submitted[0][0])
        assert (record["mode"], record["used"], record["fresh_allowed"]) == ("shadow", False, allowed)
        assert eng.entry_reads.calls == [[OCC]]
        assert venue.submitted[0][0].limit_price == BOOK_ASK
        assert not any(e.startswith("long_term:") and "entry read" in e for e in result.errors)


def test_off_mode_changed_the_order_meta():
    """With the mode off the order's meta is byte for byte what it was before the feature, reader wired or not."""
    base_eng, base_venue, _ = build(reads=None, mode=None)
    base_eng.tick(OPEN)
    eng, venue, _ = build(reads=Reads([FRESH]), mode="off")
    eng.tick(OPEN)
    assert venue.submitted[0][0].meta == base_venue.submitted[0][0].meta
    assert "entry_read" not in venue.submitted[0][0].meta["long_term"] and eng.entry_reads.calls == []


# ======================================================================= the record
def test_a_fresh_refusal_was_recorded_as_allowed():
    """The pair the shadow loop writes into ``long_term_prediction`` is the decision actually taken: the book
    allowed, the fresh price was refused, so the row says refused with the fresh refusing rules, once."""
    reads = Reads([result_of(read_of(4.60, 5.20))])
    _eng, _venue, _pf, _reads, result = _tick(reads)
    pairs = [p for p in result.priced_candidates if p[0].legs[0].quote.occ_symbol == OCC]
    assert len(pairs) == 1, f"{len(pairs)} pairs for one candidate: the row key is (cycle_at, occ_symbol)"
    assert pairs[0][1].allowed is False


def test_the_fresh_quote_was_refused_by_the_underlying_lag_half_of_r9():
    """R9's relative half: the spot older than the quote it prices by over 120 s. The book age of 19-20 Nov was
    10 to 18 s so it cannot fire; on a book 200 s old the fresh 2 s quote is refused (not hidden)."""
    stale_book = candidate(underlying_age_s=200.0)                 # lag against the row: 105 s, allowed
    eng, venue, _pf = build(reads=Reads([FRESH]), intents=[stale_book])
    result = eng.tick(OPEN)
    assert venue.submitted == []
    (_, decision), = result.priced_candidates
    assert "R9" in decision.reason_codes and "older than the book" in " ".join(v.detail for v in decision.failures)
    healthy = candidate(underlying_age_s=12.0)
    eng, venue, _pf = build(reads=Reads([FRESH]), intents=[healthy])
    eng.tick(OPEN)
    assert len(venue.submitted) == 1


def test_the_fresh_pair_replaced_the_chain_rows_pair_twice():
    _eng, _venue, _pf, _reads, result = _tick()
    assert [p[0].limit_price for p in result.priced_candidates] == [5.20]
    assert len(result.decisions) == 2, "the chain row's decision and the fresh one are both kept"


# ======================================================================= faults and room
def test_a_fault_after_the_fresh_read_sent_the_order_unjudged(monkeypatch):
    """The rules raised on the fresh quote. The order would go out on a price no rule judged: refuse, say so."""
    real, calls = engine_module.evaluate, []

    def flaky(intent, ctx, **kw):
        calls.append(intent.limit_price)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(intent, ctx, **kw)

    monkeypatch.setattr(engine_module, "evaluate", flaky)
    _eng, venue, _pf, _reads, result = _tick()
    assert calls == [5.00, 5.20] and venue.submitted == []
    assert any(e.startswith("ENTRY READ FAILED: " + OCC) for e in result.errors), result.errors
    assert not engine_module._is_routine_cycle_note(
        next(e for e in result.errors if e.startswith("ENTRY READ FAILED")))


def test_a_fault_in_the_read_stage_raised_out_of_the_cycle():
    """The reader raised. The cycle does not, the entry goes off the chain row as before, and the fault is red."""
    reads = Reads(raises=RuntimeError("socket"))
    _eng, venue, _pf, _reads, result = _tick(reads)
    assert len(venue.submitted) == 1 and venue.submitted[0][0].limit_price == BOOK_ASK
    assert any(e.startswith("ENTRY READ FAILED: " + OCC) for e in result.errors), result.errors


def test_the_entry_read_ran_with_too_little_cycle_left():
    """The read may block 5 s and the order needs time to be placed and cancelled: under the 8 s the cycle
    has left, the order goes off the chain row, as before."""
    _eng, venue, _pf, reads, result = _tick(deadline_s=7.0)
    assert reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK
    assert any("under the 8.0s a read needs" in e for e in result.errors), result.errors


def test_the_entry_read_room_is_the_adapters_submit_ceiling():
    assert engine_module.ENTRY_READ_MIN_LEFT_S == engine_module.EXIT_RETRY_BUDGET_MAX_S == 8.0


def test_the_entry_read_spent_the_last_request_of_the_window():
    """A full window is a stated skip: the reader never waits. The order goes off the chain row."""
    skipped = HeldReadResult(skipped="the shared option window has no request to spare, and this read "
                                     "does not wait")
    _eng, venue, _pf, _reads, _result = _tick(Reads([skipped]))
    assert venue.submitted[0][0].limit_price == BOOK_ASK
    assert "no request to spare" in entry_read_meta(venue.submitted[0][0])["why"]


def test_a_lost_decisions_own_retry_was_read_and_repriced():
    """The adapter would only RE-READ this decision's own lost order. A re-struck limit has another key and would
    place a NEW order beside an order that may still be live: no read, no new price, the entry as it was."""
    venue = ScriptedVenue(rereads=True)
    _eng, _venue, _pf, reads, _result = _tick(venue=venue)
    assert reads.calls == [] and venue.submitted[0][0].limit_price == BOOK_ASK
    assert "re-read" in entry_read_meta(venue.submitted[0][0])["why"]


def test_a_repriced_entry_bypassed_the_lost_order_block():
    """An order whose outcome is unknown holds the CONTRACT. The block runs before the read, so the read is not
    even sent, and the entry is held with the old words."""

    class Lost(ScriptedVenue):
        def unsettled_legs(self):
            return frozenset({(OCC, Side.BUY)})

    _eng, venue, _pf, reads, result = _tick(venue=Lost())
    assert reads.calls == [] and venue.submitted == []
    assert any("outcome is unknown" in e for e in result.errors), result.errors


def test_a_lost_order_that_appeared_during_the_read_was_not_seen():
    """The lost-order block is asked AGAIN on the re-struck limit, after the read: a read can take seconds, and
    what will be sent is not what the first question was asked about. The venue's register is empty at the first
    question and holds the contract when the read returns; the entry is held with the old words."""

    class Venue(ScriptedVenue):
        lost = False

        def unsettled_legs(self):
            return frozenset({(OCC, Side.BUY)}) if self.lost else frozenset()

    venue = Venue()

    def read_and_lose(_reads):
        venue.lost = True
        return FRESH

    _eng, _venue, _pf, reads, result = _tick(Reads([read_and_lose]), venue=venue)
    assert len(reads.calls) == 1 and venue.submitted == [], "an order went out beside a lost one"
    assert any("outcome is unknown" in e for e in result.errors), result.errors


def test_the_fresh_limit_changed_the_key_and_a_second_candidate_bought_the_same_contract():
    """Two candidates on one contract in one cycle used to collide on one key. A fresh limit makes the second
    candidate's key differ from a cancelled first one's, so the key alone no longer says "the same contract"."""
    venue = ScriptedVenue(["cancel"])
    first, second = candidate(), candidate()
    _eng, _venue, _pf, _reads, result = _tick(Reads([FRESH]), venue=venue, intents=[first, second], mode="read")
    assert len(venue.submitted) == 1, f"{len(venue.submitted)} orders for one contract in one cycle"
    assert any("already asked for the same contract" in e or "identical contract" in e
               for e in result.errors), result.errors


def test_the_prediction_pair_of_an_allowed_fresh_entry_matches_the_order():
    _eng, venue, _pf, _reads, result = _tick()
    (intent, decision), = result.priced_candidates
    assert decision.allowed and intent.limit_price == venue.submitted[0][0].limit_price == 5.20


# ======================================================================= structure: no new order site
def test_the_second_evaluate_ran_after_the_fresh_quote_and_before_the_submit():
    """The strengthened guard of ``test_an_entry_was_submitted_before_the_risk_rules_ran``: the entry loop still
    holds its two texts in the old order; the loop defines the judge of the fresh price (a rule context built
    inside the candidate loop, then ``evaluate``) BEFORE it calls the entry read; the read calls the judge on the
    fresh intent before it returns one to send; and all of it is before the submit."""
    src = (SRC / "engine.py").read_text()
    tick = src[src.index("    def tick("):src.index("    def _clear_to_send(")]
    evaluate_at = tick.index("decision = evaluate(intent, ctx)")
    refused_at = tick.index("if not decision.allowed:", evaluate_at)
    judge_at = tick.index("def judge_fresh(", evaluate_at)
    context_at = tick.index("self._rule_context(", judge_at)
    judged_at = tick.index("evaluate(fresh, fresh_ctx)", judge_at)
    read_at = tick.index("self._entry_read(", evaluate_at)
    submit_at = tick.index("self.broker.submit(intent, key)", evaluate_at)
    assert evaluate_at < refused_at < judge_at < context_at < judged_at < read_at < submit_at
    method = src[src.index("    def _entry_read("):src.index("    def _replace_priced_pair(")]
    assert method.index("judge(fresh_intent)") < method.index('return _EntryRead("fresh"')


def test_the_entry_read_build_added_an_order_site():
    """Money-path guard: ``broker.submit(`` appears 3 times and ``OrderIntent(`` 2 in the engine, 0 and 4 in the
    app, exactly as on the wave-3 base (00b15ecc). The fresh intent is a ``dataclasses.replace`` of the proposer's."""
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_entry_reader_is_wired_and_the_judge_has_a_caller():
    """A component that is built, tested and never called is not a feature."""
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    assert "fresh_entry_quote(book_q, read, wall_now, bound)" in engine
    assert "entry_reads=entry_reader" in app and "_build_entry_reader(config," in app
    assert "entry_read_book_source=WEBULL_CHAIN_SOURCE_NAME" in app
    tree = ast.parse(engine)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert {"_entry_read", "_entry_read_mode", "_queue_entry_resend", "_resend_not_sent",
            "_replace_priced_pair", "_entry_is_a_reread"} <= names


def test_the_held_read_module_stayed_a_leaf():
    """``tbot.data.held_read`` is imported by the engine: it may import no reader and no data source."""
    tree = ast.parse((SRC / "data" / "held_read.py").read_text())
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    # F11 (wave 5, 24 Nov 2026) added ``re`` and the exchange calendar (``tbot.market_calendar``, for the Eastern date of the
    # last held answer in the refusal text): neither is a reader nor a data source.
    assert imported <= {"__future__", "dataclasses", "datetime", "math", "collections.abc", "re",
                        "tbot.data.chain", "tbot.market_calendar"}, imported


def test_the_engine_priced_nothing_from_the_proposers_module():
    """The G2 M4 lesson: the engine takes the target's clamp from the leaf module, never from the proposer."""
    engine = (SRC / "engine.py").read_text()
    assert re.search(r"^from tbot\.risk\.long_term_take_profit import take_profit_fraction$", engine, re.M)
    assert "paper_trading.compute.long_term" not in engine


def test_a_fill_booked_at_the_fresh_price():
    """End to end: the lot the book now holds was paid at the fresh ask, once."""
    _eng, _venue, pf, _reads, _result = _tick()
    pos = pf.positions[OCC]
    assert pos.quantity == 1 and pos.avg_cost == pytest.approx(5.20)
