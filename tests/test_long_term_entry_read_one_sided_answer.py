"""LONG-TERM-ENTRY-READ, fix round of 22 Nov 2026, finding S1 of the review of row 16.

A fresh answer that is NOT a two-sided market (a published zero or crossed bid or ask) refuses the entry whatever its
stamp says. The venue's snapshot is its state at the time of the read; the stamp only says when the quote last changed
("no bid, unchanged for 45 s" still means there is no bid now). Before this round the refusal needed a stamp no older
than 30 s, and an answer stamped older, or unstamped, bought at the stale chain row's ask. A TWO-sided answer that cannot
be shown to be fresh still falls back to the chain row (the brief, the operator's line 58).
"""
from __future__ import annotations

import pytest

from tbot.data.held_read import fresh_entry_quote
from tests._entry_read_support import (
    OCC,
    OPEN,
    WALL,
    Reads,
    ScriptedVenue,
    book_quote,
    build,
    entry_read_meta,
    read_of,
    result_of,
)

FIRST = result_of(read_of(5.10, 5.20))

NOT_TWO_SIDED = [
    pytest.param(dict(bid=0.0, ask=5.20, stamp_age_s=45.0), id="no bid, stamped 45 s ago"),
    pytest.param(dict(bid=0.0, ask=5.20, stamp=False), id="no bid, no stamp"),
    pytest.param(dict(bid=5.30, ask=5.20, stamp_age_s=45.0), id="crossed, stamped 45 s ago"),
    pytest.param(dict(bid=5.30, ask=5.20, stamp=False), id="crossed, no stamp"),
    pytest.param(dict(bid=0.0, ask=5.20, stamp_age_s=-120.0), id="no bid, stamp ahead of the clock"),
    pytest.param(dict(bid=0.0, ask=0.0, stamp_age_s=3600.0), id="no market at all, stamped an hour ago"),
    pytest.param(dict(bid=0.0, ask=5.20, stamp_age_s=2.0), id="no bid, stamped 2 s ago (always refused)"),
]


def _tick(answer, *, mode="read", script=()):
    eng, venue, _pf = build(reads=Reads([answer]), venue=ScriptedVenue(list(script)), mode=mode)
    return eng, venue, eng.tick(OPEN)


@pytest.mark.parametrize("kw", NOT_TWO_SIDED)
def test_a_no_bid_or_crossed_answer_was_bought_off_the_stale_chain_row(kw):
    """The venue answered NOW with a market that is not two-sided. Before the fix an answer older than 30 s, or
    one with no stamp, fell back and bought at the chain row's 5.00."""
    _eng, venue, result = _tick(result_of(read_of(mark=None, **kw)))
    assert venue.submitted == [], "bought a contract the venue shows with no market, at the stale chain ask"
    (intent, decision), = [p for p in result.priced_candidates if p[0].legs[0].quote.occ_symbol == OCC]
    assert decision.allowed is False and "R3" in decision.reason_codes
    assert any(e.startswith("long_term: refused on the fresh quote: " + OCC) for e in result.errors), result.errors
    assert entry_read_meta(intent)["used"] is True


@pytest.mark.parametrize("kw", NOT_TWO_SIDED[:3])
def test_a_resend_read_with_no_market_sent_a_second_order(kw):
    """The same on the re-send: the first attempt was cancelled, and the new read shows a market that is not
    two-sided and old. No second order."""
    eng, venue, _pf = build(reads=Reads([FIRST, result_of(read_of(mark=None, **kw))]),
                            venue=ScriptedVenue(["cancel", "fill"]), mode="read_resend")
    result = eng.tick(OPEN)
    assert len(venue.submitted) == 1, "a second order went out against a market that is not there"
    assert any(e.startswith("long_term: re-send not sent: " + OCC) for e in result.errors), result.errors


def test_a_shadow_read_with_no_market_changed_the_order():
    """Shadow decides nothing: the order still goes off the chain row, and the record says what the read showed."""
    _eng, venue, _result = _tick(result_of(read_of(0.0, 5.20, stamp_age_s=45.0, mark=None)), mode="shadow")
    assert len(venue.submitted) == 1 and venue.submitted[0][0].limit_price == 5.00
    record = entry_read_meta(venue.submitted[0][0])
    assert record["used"] is False and record["fresh_allowed"] is False and record["fresh_refusing"] == "R3"


@pytest.mark.parametrize("kw, status", [
    (dict(bid=0.0, ask=5.20, stamp_age_s=45.0), "no_market"),
    (dict(bid=0.0, ask=5.20, stamp=False), "no_market"),
    (dict(bid=5.30, ask=5.20, stamp_age_s=45.0), "no_market"),
    (dict(bid=float("nan"), ask=5.20, stamp_age_s=2.0), "no_market"),
    # a TWO-SIDED answer that cannot be shown to be fresh still falls back (the brief, line 58)
    (dict(bid=5.10, ask=5.20, stamp_age_s=45.0), "unusable"),
    (dict(bid=5.10, ask=5.20, stamp=False), "unusable"),
    (dict(bid=5.10, ask=5.20, stamp_age_s=2.0), "usable"),
])
def test_the_judge_answered_a_one_sided_market_by_the_age_of_its_stamp(kw, status):
    read = read_of(mark=None if status == "no_market" else ..., **kw)
    verdict = fresh_entry_quote(book_quote(), read, WALL, 30.0)
    assert verdict.status == status, (verdict.status, verdict.why)


def test_a_one_sided_answer_was_refused_only_while_the_bound_was_readable():
    """A refusal does not need the age bound: a missing or unreadable bound makes every TWO-sided answer unusable,
    and still refuses a market that is not there."""
    one_sided = read_of(mark=None, bid=0.0, ask=5.20, stamp_age_s=45.0)
    for bound in (None, float("nan"), -1.0, True):
        assert fresh_entry_quote(book_quote(), one_sided, WALL, bound).status == "no_market", bound
        assert fresh_entry_quote(book_quote(), read_of(5.10, 5.20), WALL, bound).status == "unusable", bound
