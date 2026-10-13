"""DATA-AGE F2: a vendor stamp from the future read as a fresh quote.

The blind audit of ``data/`` (2026-10-13) found that a ``quote_time`` ahead of
this machine's clock was clamped to age zero on the option rows and the book,
and (on the stock print) labelled real-time. An independent refuter confirmed it
from the code and downgraded the stock-print half to a label: the shifted price
is vetoed independently, and ``correction_available`` reads ``is not False``.

The repo already knows a stamp from the future is a fault where it matters most
-- ``quote.MAX_CLOCK_AHEAD_S`` (30 s), applied to the stock quote and the spot
-- and the option chain, the path an order is priced on, did not. A stamp more
than that ahead of the ingest clock is a WRONG stamp and is read as UNSTAMPED
(then ``ChainSnapshot.quote_age_for`` ages it at the book's oldest stamp, which
is the F1 rule in ``test_an_unknown_age_was_read_as_a_fresh_one.py``). Ordinary
skew still clamps to zero.

Not reachable on anything recorded: the Friday-close capture stamps the 16:00:00
ET close to the second, and the premarket probe's stamps sit 0.1-23 s BEHIND
this clock. Fixed before it can fire, not after.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.data.quote import MAX_CLOCK_AHEAD_S
from tbot.data.webull_chain import StockPrint
from tests.test_webull_chain_builder import (
    EXPIRY,
    NOW,
    FakeReader,
    VendorAnswer,
    _builder,
    _paired_book,
    _q,
    _stock,
)

HOURS_3 = dt.timedelta(hours=3)


def _fetch(tmp_path, rows_answers, *, stock_age_s: float | None = 1.0,
           clock=None, **builder_kw):
    clock = clock if clock is not None else {"t": NOW}
    rows, answers = rows_answers
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=(_stock(clock, age_s=stock_age_s)
                               if stock_age_s is not None else None))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"],
                       **builder_kw)
    return builder, builder.fetch(NOW)


# F2 -- a vendor stamp from the future
# =========================================================================
def test_a_future_vendor_stamp_read_as_a_fresh_quote(tmp_path):
    """The mistake: every answer stamped three hours AHEAD of this machine's
    clock (a zone fault -- local time written as UTC -- is the shape the repo
    has already met once, ``ops-time-config#3``). ``data_age_s`` clamped it to
    0.0, so the whole book read as the freshest data it had ever seen, the stock
    print stamped an hour ahead read as real-time, and R9 and the router
    ceiling both passed it.

    A stamp more than ``MAX_CLOCK_AHEAD_S`` ahead is a wrong stamp, and a wrong
    stamp is an UNSTAMPED row, not the freshest possible one.
    """
    clock = {"t": NOW}

    # (a) Every row from the future, no declared delay: there is no stamp left
    # to measure an age from, and an unmeasured book is refused -- the existing
    # no-stamp branch -- not shipped at age zero. The refusal names the cause.
    builder, snap = _fetch(
        tmp_path / "a", (_paired_book(clock, age_s=-HOURS_3.total_seconds())),
        stock_age_s=-3_600.0, clock=clock)
    assert snap is None, (
        "a book whose every quote_time was three hours in the future shipped "
        f"at age {snap.data_age_s if snap is not None else '?'}: a wrong stamp "
        "was read as the freshest quote there could be")
    assert builder.last_refusal is not None
    assert "ahead" in builder.last_refusal, builder.last_refusal

    # (a2) The same book with a declared 15-minute delay: the stamps are
    # dropped, the declared delay is the stated assumption, and no row carries
    # a stamp it did not earn.
    rows2, answers2 = _paired_book(
        clock, age_s=-HOURS_3.total_seconds(), delay_minutes=15.0)
    _b2, declared = _fetch(tmp_path / "a2", (rows2, answers2),
                           stock_age_s=-3_600.0, clock=clock)
    assert declared is not None
    assert declared.data_age_s == pytest.approx(900.0), (
        f"age {declared.data_age_s}s: a future stamp bought a fresh book "
        "past the declared delay")
    assert declared.age_basis == "declared_delay"
    assert all(q.quoted_at is None for q in declared.quotes), (
        "a row kept a vendor stamp three hours ahead of the clock")
    assert declared.quote_age_for(declared.quotes[0]) == pytest.approx(900.0)
    assert declared.underlying_realtime is not True, (
        "a stock print stamped an hour ahead promoted the book to real-time")

    # (b) ONE row from the future on a fresh book: the book keeps its age, and
    # that row reads as unstamped -- which F1 then ages at the oldest stamp --
    # never as 0.0.
    rows_b, answers_b = _paired_book(clock, age_s=2.0)
    ahead_sym = sorted(answers_b)[0]
    ahead_q = answers_b[ahead_sym]().quote
    answers_b[ahead_sym] = lambda q=ahead_q: VendorAnswer(
        q, clock["t"] + dt.timedelta(seconds=600), None)
    builder_b, one = _fetch(tmp_path / "b", (rows_b, answers_b), clock=clock)
    assert one is not None
    assert one.data_age_s == pytest.approx(2.0), (
        "one future stamp moved the book's median age")
    row = next(q for q in one.quotes if q.occ_symbol == ahead_sym)
    assert row.quoted_at is None, (
        "the wrong stamp was kept on the row and clamped to age zero")
    assert one.quote_age_for(row) == pytest.approx(one.measured_age_s)
    assert one.quote_age_for(row) > 0.0
    # It is recorded, not dropped in silence.
    assert builder_b.last_cycle_stats is not None
    assert builder_b.last_cycle_stats["unusable_stamps_dropped"] == 1


def test_a_small_vendor_clock_skew_still_clamps_to_age_zero(tmp_path):
    """The counter-case that makes the guard narrow: a stamp a few seconds
    ahead is normal (it is struck during the request, ``now`` is the cycle's
    start) and keeps today's clamp -- rows stay stamped, the book reads age
    0.0, the stock print is real-time. The bound is the repo's own 30 s, and
    exactly 30 s is inside it."""
    for ahead_s in (5.0, MAX_CLOCK_AHEAD_S):
        clock = {"t": NOW}
        builder, snap = _fetch(
            tmp_path / f"ahead{int(ahead_s)}",
            _paired_book(clock, age_s=-ahead_s), stock_age_s=-ahead_s, clock=clock)
        assert snap is not None, f"{ahead_s}s of ordinary skew refused the book"
        assert snap.data_age_s == 0.0
        assert all(q.quoted_at is not None for q in snap.quotes), (
            f"a stamp {ahead_s}s ahead was treated as a wrong stamp")
        assert snap.quote_age_for(snap.quotes[0]) == 0.0
        assert snap.underlying_realtime is True
        assert builder.last_cycle_stats["unusable_stamps_dropped"] == 0

    # And one second past the bound is on the other side of it: every stamp is
    # wrong, none is left, and an unmeasured book with no declared delay is
    # refused rather than shipped at age zero.
    clock = {"t": NOW}
    builder_past, past = _fetch(
        tmp_path / "past", _paired_book(clock, age_s=-(MAX_CLOCK_AHEAD_S + 1.0)),
        stock_age_s=1.0, clock=clock)
    assert past is None, (
        f"stamps {MAX_CLOCK_AHEAD_S + 1.0}s ahead of the clock were read as "
        "age zero")
    assert "ahead" in (builder_past.last_refusal or "")


def test_a_stock_print_from_the_future_was_labelled_real_time(tmp_path):
    """The label half of F2, and only a label (the refuter downgraded it: a
    shifted price is already vetoed by ``spot_rotation.gap_against`` and
    ``refusal_reason``, and ``correction_available`` reads ``is not False``, so
    ``None`` permits exactly what ``True`` did). A print stamped an hour ahead
    measured nothing, so it must not be reported as MEASURED real-time:
    ``underlying_realtime`` is ``None`` -- the vendor's stamp is unusable --
    and everything that consumed ``True`` behaves as before."""
    clock = {"t": NOW}
    _b, future = _fetch(tmp_path / "future", _paired_book(clock, age_s=2.0),
                        stock_age_s=-3_600.0, clock=clock)
    assert future is not None
    assert future.underlying_realtime is None, (
        "a stock print stamped an hour in the future was labelled real-time")
    assert future.correction_available is True, (
        "the label change must not switch the mark correction off or on")
    assert future.underlying_last == pytest.approx(100.0)

    clock2 = {"t": NOW}
    _b2, normal = _fetch(tmp_path / "normal", _paired_book(clock2, age_s=2.0),
                         stock_age_s=-5.0, clock=clock2)
    assert normal is not None and normal.underlying_realtime is True, (
        "ordinary skew on the stock print lost its real-time label")


def test_a_future_stamped_wing_kept_its_stamp_from_the_warm_cache(tmp_path):
    """The warm band is a second place a stamp enters the book: a wing answered
    (here, in the same cycle) and read back from ``_warm_cache``, outside the
    hot answers the book's median is taken over. Its stamp is attached by the
    same ``_stamped`` and must be refused by the same rule -- a wing three hours
    ahead of the clock is an unstamped wing, counted, and aged at the book's
    oldest stamp rather than at zero."""
    hot_sym = "TSLA261020C00100000"     # near the money: hot band
    warm_sym = "TSLA261020C00150000"    # far OTM: warm band only
    answers = {
        hot_sym: VendorAnswer(
            _q(hot_sym, "TSLA", EXPIRY, "C", 100.0, delta=0.55, iv=0.76),
            NOW - dt.timedelta(seconds=2)),
        warm_sym: VendorAnswer(
            _q(warm_sym, "TSLA", EXPIRY, "C", 150.0, bid=0.20, ask=0.25,
               delta=0.03), NOW + HOURS_3),
    }
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[[
        {"symbol": s, "root_symbol": "TSLA", "def_type": "STANDARD",
         "multiplier": 100, "status": "LISTING"} for s in (hot_sym, warm_sym)]],
        answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None
    wing = next(q for q in snap.quotes if q.occ_symbol == warm_sym)
    assert wing.quoted_at is None, (
        f"a warm wing stamped three hours ahead kept {wing.quoted_at}")
    assert snap.quote_age_for(wing) == pytest.approx(snap.measured_age_s)
    assert snap.quote_age_for(wing) > 0.0
    assert builder.last_cycle_stats["unusable_stamps_dropped"] == 1


def test_a_naive_vendor_stamp_was_neither_trusted_nor_allowed_to_crash_the_cycle(
        tmp_path):
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1).

    The reader's contract is "aware UTC or None", so a naive ``quote_time`` is a
    bug upstream. It must not be believed (a naive stamp has no instant to
    subtract) and must not take the cycle down with a ``TypeError`` out of the
    median either: it is read as UNSTAMPED, counted, and the aware rows beside
    it keep the book's age.
    """
    clock = {"t": NOW}
    rows, answers = _paired_book(clock, age_s=2.0)
    naive_sym = sorted(answers)[0]
    naive_q = answers[naive_sym]().quote
    answers[naive_sym] = lambda q=naive_q: VendorAnswer(
        q, (clock["t"] - dt.timedelta(seconds=2)).replace(tzinfo=None), None)

    builder, snap = _fetch(tmp_path, (rows, answers), clock=clock)
    assert snap is not None
    assert snap.data_age_s == pytest.approx(2.0)
    row = next(q for q in snap.quotes if q.occ_symbol == naive_sym)
    assert row.quoted_at is None, "a naive stamp was attached to the row"
    assert snap.quote_age_for(row) == pytest.approx(snap.measured_age_s)
    assert builder.last_cycle_stats["unusable_stamps_dropped"] == 1
