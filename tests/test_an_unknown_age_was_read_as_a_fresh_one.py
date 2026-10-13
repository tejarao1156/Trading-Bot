"""DATA-AGE: a row whose age nobody knows must never read fresher than a row
whose age somebody measured.

Two defects, one rule. Both were found by a blind audit of ``data/`` on
2026-10-13 and confirmed, then re-derived from the code by an independent
refuter (``docs/audit/research/audit-data-refuted-2026-10-13.md``). Neither is
reachable on anything recorded -- no live Webull row has ever been seen without
a ``quote_time`` or with one ahead of this machine's clock -- and both sit on
the one number ``r9_quote_freshness`` gates an entry on, so they are fixed
before they can fire rather than after.

* **F1.** ``ChainSnapshot.quote_age_for`` aged a row with no ``quoted_at`` as
  the BOOK's age, which on a primary book that stamps its own rows is the
  MEDIAN stamp. An unknown therefore read fresher than a row stamped three
  hours ago, and R9 passed it.
* **F2.** A vendor stamp ahead of this machine's clock was clamped to age zero
  and then believed. The repo already refuses that on its stock-quote and spot
  paths (``quote.MAX_CLOCK_AHEAD_S``, 30 s); the option chain, which is the
  path an order is priced on, had no such guard.

Every test below is named after the mistake. Each was proven red by reinstating
the defect and green on the fix; the evidence is in HANDOFF-REPORT.md.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

import pytest

from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, r9_quote_freshness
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

INGEST = dt.datetime(2026, 10, 13, 15, 0, tzinfo=dt.UTC)
HOURS_3 = dt.timedelta(hours=3)


# ------------------------------------------------------------------ helpers
def _row(strike: float, *, stamped_age_s: float | None) -> OptionQuote:
    """One quotable row; ``stamped_age_s=None`` is a row nobody stamped."""
    occ = f"TSLA261020C{int(strike * 1000):08d}"
    quote = _q(occ, "TSLA", EXPIRY, "C", strike)
    if stamped_age_s is None:
        return quote
    return dataclasses.replace(
        quote, quoted_at=INGEST - dt.timedelta(seconds=stamped_age_s))


def _book(rows, *, publisher_stamped: bool = True, assumed_delay_s: float = 0.0,
          age_basis: str | None = "measured_stamps",
          snapshot_age_s: float = 3.0) -> ChainSnapshot:
    return ChainSnapshot(
        source="webull_chain",
        snapshot_ts=INGEST - dt.timedelta(seconds=snapshot_age_s),
        ingest_ts=INGEST, spot=100.0, quotes=list(rows),
        publisher_stamped=publisher_stamped, assumed_delay_s=assumed_delay_s,
        age_basis=age_basis, greeks_source="vendor")


def _r9(quote: OptionQuote, snap: ChainSnapshot):
    """What ``r9_quote_freshness`` says about an entry built the way every
    construction site in ``src/`` builds one (``quote_age_for`` for the quote's
    own age, the book's declared age for the underlying's)."""
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)], quantity=1, limit_price=1.10,
        submitted_at=INGEST, profit_target=1000.0,
        quote_age_s=snap.quote_age_for(quote),
        underlying_age_s=snap.data_age_s)
    ctx = RuleContext(account=None, config=load_config(env={}), now=INGEST,
                      asof=INGEST.date())
    return r9_quote_freshness(intent, ctx)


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


# =========================================================================
# F1 -- an unstamped row on a stamped book
# =========================================================================
def test_an_unstamped_row_was_aged_as_the_books_median_and_passed_the_freshness_gate():
    """The mistake: five rows 3 s old, one stamped three hours ago, one nobody
    stamped. The unstamped one read 3.0 s -- the median -- which is FRESHER than
    the 3-hour-old row beside it, and R9 passed an entry on it.

    An unknown is not younger than the oldest thing that is known. It reads the
    book's oldest stamp: finite (the dashboard serialisers and the trail gate
    already avoid ``inf``) and conservative.
    """
    fresh = [_row(100.0 + i, stamped_age_s=3.0) for i in range(5)]
    old = _row(110.0, stamped_age_s=HOURS_3.total_seconds())
    unstamped = _row(111.0, stamped_age_s=None)
    snap = _book([*fresh, old, unstamped])

    assert snap.data_age_s == pytest.approx(3.0), "the fixture's own premise"
    assert snap.measured_age_s == pytest.approx(10_800.0)

    unknown = snap.quote_age_for(unstamped)
    assert math.isfinite(unknown), (
        "the unknown was given a non-finite age, which the trail gate turns "
        "into None and the JSON serialisers cannot print")
    assert unknown >= snap.quote_age_for(old) == pytest.approx(10_800.0), (
        f"an unstamped row read {unknown}s, fresher than the 10800s-old row "
        f"beside it: an unknown was aged as the book's median")

    verdict = _r9(unstamped, snap)
    assert not verdict.passed, (
        "R9 passed an entry on a row whose age nobody knew, on a book that "
        "holds a row stamped three hours ago")
    assert "10800s old" in verdict.detail

    # Counter-cases: the fix must not move a row that HAS an age.
    assert snap.quote_age_for(fresh[0]) == pytest.approx(3.0), (
        "a normally stamped fresh row stopped reading its own age")
    assert _r9(fresh[0], snap).passed
    assert snap.quote_age_for(old) == pytest.approx(10_800.0)


def test_an_unstamped_row_keeps_the_books_age_when_nothing_on_the_book_is_stamped():
    """The other half of the rule: with no stamp anywhere there is no "oldest
    known" to read, so today's behaviour -- the book's declared/assumed age --
    stays, and so does every source that never stamps a row.

    Three shapes, all of which must answer exactly ``data_age_s``:

    * the legacy Nasdaq/Cboe/Yahoo book (``age_basis`` None, assumed delay);
    * a Webull book that fell back to its declared delay because no hot row
      carried a ``quote_time`` (``age_basis`` "declared_delay", no row stamped);
    * an overlaid book (``age_basis`` None) in which a second source stamped
      ONE row three hours old -- the stamp speaks for that row only.
    """
    legacy = _book([_row(100.0, stamped_age_s=None),
                    _row(101.0, stamped_age_s=None)],
                   publisher_stamped=False, assumed_delay_s=900.0,
                   age_basis=None, snapshot_age_s=0.0)
    assert legacy.quote_age_for(legacy.quotes[0]) == legacy.data_age_s == 900.0

    declared = _book([_row(100.0, stamped_age_s=None)],
                     publisher_stamped=False, assumed_delay_s=900.0,
                     age_basis="declared_delay", snapshot_age_s=0.0)
    assert declared.measured_age_s is None
    assert declared.quote_age_for(declared.quotes[0]) == declared.data_age_s == 900.0

    overlaid = _book([_row(100.0, stamped_age_s=10_800.0),
                      _row(101.0, stamped_age_s=None)],
                     publisher_stamped=False, assumed_delay_s=900.0,
                     age_basis=None, snapshot_age_s=0.0)
    assert overlaid.quote_age_for(overlaid.quotes[1]) == 900.0, (
        "an overlay's stamp on one row aged a row it said nothing about; "
        "the legacy worse-of is per contract")
    assert overlaid.quote_age_for(overlaid.quotes[0]) == pytest.approx(10_800.0)


def test_an_unstamped_row_read_the_fresh_stamp_and_not_the_declared_delay():
    """The gap in F1's own counter-cases, found by the independent verifier
    (section 4.4): the unknown row reads the book's oldest stamp -- but a stamp
    is only one of two evidences about a Webull book, and the other is the
    vendor's DECLARED delay (N1: the book's age is the worse of the two).

    Five rows stamped 5 s old, one nobody stamped, and a declared delay worth
    900 s: the book is ``age_basis="declared_delay"``, ``publisher_stamped``
    False, ``assumed_delay_s`` 895 (the excess over the 5 s stamp), so
    ``data_age_s`` is 900. The oldest STAMP is 5 s. An implementation that read
    the unknown row as "the oldest stamp" instead of "no younger than the oldest
    stamp, and no younger than the book" gave this row 5 s -- fresher than the
    900 s the same book declares for every row it did stamp -- and R9 passed it.

    The unknown is never fresher than the oldest known, and the oldest known
    reading on this book is the declared 900, not the 5 s stamp.
    """
    stamped = [_row(100.0 + i, stamped_age_s=5.0) for i in range(5)]
    unstamped = _row(111.0, stamped_age_s=None)
    snap = _book([*stamped, unstamped], publisher_stamped=False,
                 assumed_delay_s=895.0, age_basis="declared_delay",
                 snapshot_age_s=5.0)

    assert snap.data_age_s == pytest.approx(900.0), "the fixture's own premise"
    assert snap.measured_age_s == pytest.approx(5.0), "the fixture's own premise"

    unknown = snap.quote_age_for(unstamped)
    assert math.isfinite(unknown)
    assert unknown >= snap.data_age_s, (
        f"an unstamped row read {unknown}s on a book that declares "
        f"{snap.data_age_s}s: the unknown was read lower than the book's own "
        f"declared age")
    # And it is no younger than a row that WAS stamped, which already reads the
    # worse-of (the control: stamping a row cannot make it look older than
    # leaving it unstamped).
    assert unknown >= snap.quote_age_for(stamped[0]) == pytest.approx(900.0)


def test_an_answer_without_a_quote_time_shipped_fresher_than_the_oldest_stamped_row(
        tmp_path):
    """F1 through the real builder rather than a hand-built snapshot: one
    vendor answer with ``quote_time=None`` and one stamped three hours before
    the cycle, on an otherwise fresh paired book. The shipped path -- the
    reader's answer, ``_stamped``, the median ``snapshot_ts`` -- must hand R9 a
    finite age no younger than the oldest stamp for the unstamped contract.
    """
    clock = {"t": NOW}
    rows, answers = _paired_book(clock, age_s=2.0)
    syms = sorted(answers)
    unstamped_sym, old_sym, fresh_sym = syms[0], syms[1], syms[2]
    unstamped_q = answers[unstamped_sym]().quote
    old_q = answers[old_sym]().quote
    answers[unstamped_sym] = lambda q=unstamped_q: VendorAnswer(q, None, None)
    answers[old_sym] = lambda q=old_q: VendorAnswer(
        q, clock["t"] - HOURS_3, None)

    _builder_obj, snap = _fetch(tmp_path, (rows, answers), clock=clock)
    assert snap is not None, "the book should ship: 16 of 18 rows are fresh"

    by_sym = {q.occ_symbol: q for q in snap.quotes}
    assert by_sym[unstamped_sym].quoted_at is None, "the fixture's own premise"
    assert snap.data_age_s == pytest.approx(2.0)
    assert snap.measured_age_s == pytest.approx(10_800.0)

    unknown = snap.quote_age_for(by_sym[unstamped_sym])
    assert math.isfinite(unknown)
    assert unknown >= snap.measured_age_s, (
        f"an unstamped answer read {unknown}s on a book whose oldest stamp is "
        f"{snap.measured_age_s}s")
    assert snap.quote_age_for(by_sym[fresh_sym]) == pytest.approx(2.0), (
        "a normally stamped fresh row stopped reading its own age")
