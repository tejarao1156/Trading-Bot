"""BLIND-RUN-REST2, survivor 102: a stranded SHORT was marked at $0.00.

``_mark_the_unsellable`` writes a bid-less LONG position down to nothing
after five consecutive no-bid cycles, and that is honest: "sold at the bid"
is a floor under what a long is worth, and zero is what nobody bidding
means. A BOOK SHORT -- the ledger inconsistency A3-1 leaves standing with no
exit sent against it -- is not a long read backwards. Its mark is a
liability: ``Portfolio.equity`` adds ``mark * 100 * quantity`` with
``quantity`` negative, so writing that mark down to $0.00 *erases* the
liability rather than floors it. Five bidless cycles on a stranded short
would have inflated equity by its whole cost basis and lifted the L1 freeze
that exists precisely to hold a ledger inconsistency in front of a person
until it is reconciled.
"""
import datetime as dt

from tbot.broker.base import Fill
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def _short_book():
    """Long 1 @ 2.28, then an over-sell of 2: the book ends short 1, exactly
    the ledger-replay shape ``rebuild_portfolio`` produces and
    ``test_a_short_book_is_never_sold_as_though_it_were_long`` already
    covers on the exit side."""
    pf = _book()
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=-2, price=2.50, fees=0.04,
             filled_at=NOW - dt.timedelta(minutes=30)),
        fill_key="an-over-sell-the-ledger-replayed")
    assert pf.positions[HELD].quantity == -1, "the premise: a short replayed"
    return pf


def test_a_stranded_short_is_not_marked_at_zero():
    dead = quote(occ_symbol=HELD, bid=0.0, ask=0.05)
    pf = _short_book()
    eng = _engine(pf, None)

    at = NOW
    marks: dict = {}
    lines: list = []
    for _ in range(6):
        at += dt.timedelta(minutes=1)
        marks, lines = eng._mark_the_unsellable(
            {}, _snap([dead], at), market_open=True)

    assert marks.get(HELD) is None, (
        "a stranded SHORT was marked at $0.00, which erases its liability "
        "rather than floors it -- equity was inflated by the position's "
        "whole cost basis and the L1 freeze it should hold in place was "
        "lifted")
    assert not any(HELD in line for line in lines), lines


def test_a_stranded_long_is_still_marked_at_zero_beside_a_short():
    """Requirement zero: excluding shorts must not cost a long its floor.

    Two positions, one of each sign, in the same book: only the long gets
    written down after five bidless cycles.
    """
    short_occ = HELD                            # the over-sell: quantity -1
    other_long_occ = "TSLA260918C00400000"       # an ordinary long: quantity 1
    pf = _short_book()
    pf.apply_fill(
        Fill(occ_symbol=other_long_occ, quantity=1, price=1.10, fees=0.04,
             filled_at=NOW - dt.timedelta(minutes=30)),
        fill_key=f"entry:{other_long_occ}")
    assert pf.positions[other_long_occ].quantity == 1

    eng = _engine(pf, None)
    dead_short = quote(occ_symbol=short_occ, bid=0.0, ask=0.05)
    dead_long = quote(occ_symbol=other_long_occ, bid=0.0, ask=0.05,
                      expiry=dt.date(2026, 9, 18))

    at = NOW
    marks: dict = {}
    for _ in range(6):
        at += dt.timedelta(minutes=1)
        marks, _lines = eng._mark_the_unsellable(
            {}, _snap([dead_short, dead_long], at), market_open=True)

    assert marks.get(other_long_occ) == 0.0, (
        "the short's exclusion cost an unrelated long its own stranding floor")
    assert marks.get(short_occ) is None, (
        "the short position was marked at all; it must stay unpriceable")
