"""`chain_summary.put_call_oi_ratio` summed open interest nobody published.

Nasdaq prints ``--`` for open interest on 28.9% of usable rows (measured
2026-09-09). The parser substitutes ``0.0`` and sets
``open_interest_known=False`` beside it, so every consumer can tell the stand-in
from a measurement -- GEX, the contract ranking and the per-contract book all
honour the flag. The history writer did not: both sums in
``_chain_summary_row`` read ``q.open_interest`` for every quote, flag or no
flag.

The consequence is a stored number nobody measured. When every put on the book
is unpublished the put sum is the substitute zeros added together, and the row
records ``put_call_oi_ratio = 0.0`` -- a ratio that reads as "no put open
interest at all", byte-identical to a book where the exchange really did print
zero on every put. Unknown is not zero. And the stand-in need not be zero: a
leg rebuilt from a venue order carries ``open_interest=NaN`` with the flag
False, and summed blind that poisons the ratio to NaN.

The ratio is not on the decision path -- its readers are the history table,
its Postgres mirror and the frozen-book diagnostic -- which is why this is a
provenance defect rather than a money one. But the table exists so a later
study can ask whether positioning predicted anything, and a study cannot
separate a substituted zero from a measured one after the fact.

Both directions are guarded. A published zero is a measurement and must stay
``0.0``; a partly published book must still give a ratio from the rows that
were published, or the fix would have nulled a column that was honest.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.db import connect, migrate
from tbot.storage.history import _chain_summary_row, record_snapshot

FRIDAY = dt.date(2026, 9, 18)
TS = dt.datetime(2026, 9, 18, 14, 30, tzinfo=dt.UTC)


def _quote(right: str, strike: float, oi: float, *, known: bool = True) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA260925{right}{int(strike * 1000):08d}", root="TSLA",
        expiry=dt.date(2026, 9, 25), right=right, strike=strike,
        bid=5.0, ask=5.2, bid_size=None, ask_size=None, last=5.1,
        volume=100.0, open_interest=oi, iv=0.45,
        delta=0.45 if right == "C" else -0.45,
        gamma=0.012, theta=-0.2, vega=0.3, open_interest_known=known,
    )


def _snap(quotes: list[OptionQuote]) -> ChainSnapshot:
    return ChainSnapshot(source="nasdaq_chain", snapshot_ts=TS, ingest_ts=TS,
                         spot=372.8, quotes=quotes,
                         publisher_stamped=False, assumed_delay_s=900.0)


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _stored_ratio(db, quotes: list[OptionQuote]) -> float | None:
    assert record_snapshot(db, _snap(quotes), FRIDAY) is True
    rows = db.execute("SELECT put_call_oi_ratio FROM chain_summary").fetchall()
    assert len(rows) == 1
    return rows[0][0]


def test_put_call_oi_ratio_with_every_put_unpublished_is_none_not_zero(db):
    """The defect as found: all puts ``--``, calls published.

    Before the fix the row stored ``0.0``: the put side's substitute zeros,
    summed, and divided as if they were a count of open contracts.
    """
    ratio = _stored_ratio(db, [
        _quote("C", 370.0, 4000.0),
        _quote("C", 375.0, 2000.0),
        _quote("P", 370.0, 0.0, known=False),
        _quote("P", 365.0, 0.0, known=False),
    ])
    assert ratio is None


def test_put_call_oi_ratio_does_not_count_a_stand_in_open_interest(db):
    """An unpublished row's number is a stand-in, whatever its value.

    One published put of 1,500 against 6,000 published calls is 0.25. The
    unpublished put carries 9,000 here -- no parser in this tree writes that,
    but the flag's contract is "this number is not the vendor's", not "this
    number is zero", and a writer that relies on the stand-in happening to be
    zero is safe only by coincidence of two assignments.
    """
    ratio = _stored_ratio(db, [
        _quote("C", 370.0, 4000.0),
        _quote("C", 375.0, 2000.0),
        _quote("P", 370.0, 1500.0),
        _quote("P", 365.0, 9000.0, known=False),
    ])
    assert ratio == pytest.approx(0.25)


def test_put_call_oi_ratio_is_not_poisoned_by_a_nan_stand_in():
    """The stand-in a rebuilt venue leg actually carries is NaN.

    Read straight off the derived row: SQLite would store a NaN as NULL and
    hide the difference between "poisoned" and "correctly unknown".
    """
    row = _chain_summary_row(_snap([
        _quote("C", 370.0, 4000.0),
        _quote("P", 370.0, 1000.0),
        _quote("P", 365.0, float("nan"), known=False),
    ]), None)
    ratio = row[7]
    assert ratio is not None and not math.isnan(ratio)
    assert ratio == pytest.approx(0.25)


# ----------------------------------------------- requirement zero: no over-reach
def test_put_call_oi_ratio_keeps_a_published_zero_as_a_measurement(db):
    """The exchange printing zero on every put IS a measurement: 0.0, not None.

    Cboe publishes a figure on every row, 3,592 of 4,720 of them a zero that
    means zero. Nulling those would have thrown away real history to fix a
    column that was only wrong for unpublished rows.
    """
    ratio = _stored_ratio(db, [
        _quote("C", 370.0, 4000.0),
        _quote("P", 370.0, 0.0),
        _quote("P", 365.0, 0.0),
    ])
    assert ratio == 0.0


def test_put_call_oi_ratio_on_a_partly_published_book_uses_the_published_rows(db):
    """A quarter of the book unpublished is the normal Nasdaq case.

    The ratio must still be recorded from the rows that were published --
    requiring every row to be known would null this column on almost every
    live snapshot.
    """
    ratio = _stored_ratio(db, [
        _quote("C", 370.0, 4000.0),
        _quote("C", 375.0, 0.0, known=False),
        _quote("P", 370.0, 2000.0),
        _quote("P", 365.0, 0.0, known=False),
    ])
    assert ratio == pytest.approx(0.5)


def test_put_call_oi_ratio_with_every_call_unpublished_is_none(db):
    """The mirror image, which was already None and must stay None."""
    ratio = _stored_ratio(db, [
        _quote("C", 370.0, 0.0, known=False),
        _quote("P", 370.0, 2000.0),
    ])
    assert ratio is None
