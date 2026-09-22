"""Limit-minus-fill is not slippage, and one number cannot say both things.

The tempting reading of the new residual column is "execution quality": the bot
offered $1.81 and paid $0.87, so it saved $94. It did not necessarily save
anything, and this repository already says so in two places.

``risk.exits.exit_limit``, in its own docstring::

    **Lowering a sell limit cannot book a worse price.** A marketable sell
    fills at the best *bid*, not at the limit: on a venue the limit only
    decides whether the order executes ... this changes nothing about the
    money that comes back.

and ``entry.entry_limit`` takes **the worse -- the higher -- of the recorded and
the corrected ask**, deliberately, so that an order priced against a book this
repository has measured at 900 seconds old is still reachable.

So the limit is placed *away from the touch on purpose*, and limit-minus-fill
mixes two different quantities: where this code chose to put the limit, and what
the venue actually gave us. Re-derived on the live ledger, the 13 closed round
trips are +$103.95 as recorded, **-$625.05** re-priced at the limits the bot
itself placed, and **not the same figure again** when re-priced at the touch --
because the second re-pricing answers a different question.

The fix is not to pick one. It is to store both references beside every fill,
so that the pair can never again be collapsed into a single "slippage" number.
Every test here is named after the way that collapse happens.
"""
import datetime as dt
import pathlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.trades import (
    TOUCH_GAP_CYCLES,
    fill_residuals,
    record_order,
    residual_summary,
    settle_fill_touch,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    OCC,
    order,
)

FILLED_AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)
NEXT_DAY = dt.datetime(2026, 9, 19, 20, 0, tzinfo=dt.UTC)

_BOOK_COLUMNS = ["snapshot_key", "occ_symbol", "bid", "ask", "snapshot_ts",
                 "source", "recorded_at"]


def write_book(root, rows):
    """A recorded option book on disk, in the layout ``load_option_book`` reads.

    Written with the real ``SCHEMA``'s field types rather than inferred ones,
    because the reader passes ``schema=SCHEMA`` and a column typed differently
    here would be a fixture that proves something about itself.
    """
    root = pathlib.Path(root)
    for i, row in enumerate(rows):
        day = row["snapshot_ts"].astimezone(dt.UTC).date()
        folder = root / DIR_NAME / f"date={day.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        table = pa.table(
            {k: [row.get(k, row["snapshot_ts"]) if k == "recorded_at"
                 else row.get(k)] for k in _BOOK_COLUMNS},
            schema=pa.schema([SCHEMA.field(n) for n in _BOOK_COLUMNS]))
        pq.write_table(table, folder / f"part-{row['snapshot_key']}-{i}.parquet")
    return root


def snapshot(key, *, bid, ask, at, occ=OCC, source="nasdaq_chain"):
    return {"snapshot_key": key, "occ_symbol": occ, "bid": bid, "ask": ask,
            "snapshot_ts": at, "source": source, "recorded_at": at}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def test_the_touch_and_the_limit_are_stored_as_two_different_references(
        ledger, tmp_path):
    """The whole point, at the shape the live book actually has.

    The buy is offered at $1.81 -- deliberately above the touch, because
    ``entry_limit`` takes the higher of the recorded and the corrected ask --
    and fills at $0.87. Against the limit that is a $94 improvement. Against
    the ask the book actually shows, $1.00, it is $13. Both are true, they
    answer different questions, and a store that kept one of them could never
    say which.
    """
    record_order(ledger, order("buy", qty=1, price=0.87, limit=1.81,
                               at=FILLED_AT))
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=0.98, ask=1.00,
                                at=FILLED_AT - dt.timedelta(seconds=8)),
                       snapshot("s2", bid=0.97, ask=0.99,
                                at=FILLED_AT + dt.timedelta(seconds=52))])
    out = settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()

    row = fill_residuals(ledger)[0]
    assert row["limit"] == pytest.approx(1.81)
    assert row["limit_residual"] == pytest.approx(0.94)
    # The ASK, because this is a buy. Not the bid, not the mid.
    assert row["touch"] == pytest.approx(1.00)
    assert row["touch_residual"] == pytest.approx(0.13)
    assert row["limit_residual"] != pytest.approx(row["touch_residual"]), (
        "the two references collapsed into one number")


def test_a_sell_is_measured_against_the_bid_and_never_against_the_ask(
        ledger, tmp_path):
    """The touch is the side a marketable order of that direction reaches.

    Measuring a sell against the ask credits it with the whole spread, every
    time, on a desk whose own cost gate exists because the spread runs $15-46 a
    round trip.
    """
    record_order(ledger, order("sell", qty=-1, price=1.05, limit=0.92,
                               at=FILLED_AT))
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=1.00, ask=1.40, at=FILLED_AT),
                       snapshot("s2", bid=1.00, ask=1.40,
                                at=FILLED_AT + dt.timedelta(seconds=30))])
    settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    row = fill_residuals(ledger)[0]
    assert row["touch"] == pytest.approx(1.00), "a sell was priced at the ask"
    assert row["touch_residual"] == pytest.approx(0.05)


def test_the_provenance_of_a_touch_travels_with_it(ledger, tmp_path):
    """Which snapshot, which feed, how far away. Tiers are never blended.

    Two chain sources write this book and they disagree about the same
    contract. A residual quoted without naming the feed and the gap it came
    from is a modelled number wearing a recorded number's clothes.
    """
    record_order(ledger, order("buy", qty=1, price=1.00, limit=1.50,
                               at=FILLED_AT))
    at = FILLED_AT - dt.timedelta(seconds=6)
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=1.08, ask=1.10, at=at,
                                source="cboe_delayed"),
                       snapshot("s2", bid=1.20, ask=1.22,
                                at=FILLED_AT + dt.timedelta(seconds=40),
                                source="nasdaq_chain")])
    settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    row = fill_residuals(ledger)[0]
    assert row["touch_source"] == "cboe_delayed"
    assert row["touch_asof"] == at.isoformat()
    assert row["touch_gap_s"] == pytest.approx(-6.0), (
        "the gap is signed: negative is a snapshot taken before the fill")
    summary = residual_summary(fill_residuals(ledger))
    assert summary["touch_sources"] == {"cboe_delayed": 1}, (
        "the feed behind the touch was not carried into the summary")


def test_a_snapshot_from_a_different_hour_is_not_the_touch_at_the_fill(
        ledger, tmp_path):
    """Nearest is not near enough on its own.

    The book is written once per cycle, so the nearest snapshot to a fill is
    normally seconds away -- 1 to 49 on the live ledger's 28 covered fills. A
    session whose recorder died leaves a nearest snapshot hours out, and
    stamping that as "the touch at this instant" prices a fill against a market
    that no longer existed. The ceiling is two cycles, derived from the
    declared cadence rather than typed in seconds.
    """
    record_order(ledger, order("buy", qty=1, price=1.00, limit=1.50,
                               at=FILLED_AT))
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=3.00, ask=3.10,
                                at=FILLED_AT - dt.timedelta(hours=2)),
                       snapshot("s2", bid=3.00, ask=3.10,
                                at=FILLED_AT + dt.timedelta(hours=2))])
    out = settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    assert (out.looked_up, out.resolved, out.uncovered) == (1, 0, 1)
    row = fill_residuals(ledger)[0]
    assert row["touch"] is None and row["touch_residual"] is None
    # Asked and not covered, which is not the same as never asked.
    assert row["touch_asked"] is True
    assert TOUCH_GAP_CYCLES == 2.0


def test_a_zero_bid_is_the_absence_of_a_touch_and_not_a_touch_of_zero(
        ledger, tmp_path):
    """A contract nobody bids for has no touch. Zero would say it gave it all away.

    Recorded on this book: the overnight zero-bid freeze ``exit_limit``'s
    docstring names. A sell measured against a bid of 0.0 reports the whole
    premium as improvement.
    """
    record_order(ledger, order("sell", qty=-1, price=1.05, limit=0.92,
                               at=FILLED_AT))
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=0.0, ask=0.05, at=FILLED_AT),
                       snapshot("s2", bid=0.0, ask=0.05,
                                at=FILLED_AT + dt.timedelta(seconds=30))])
    settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    row = fill_residuals(ledger)[0]
    assert row["touch"] is None, "a zero bid was stored as the touch"
    assert row["touch_residual"] is None


def test_a_fill_the_book_has_not_reached_yet_is_left_for_the_next_start(
        ledger, tmp_path):
    """A restart seconds after a fill must not freeze in a worse answer.

    ``migrate`` runs on every start, so a process that comes up moments after a
    fill would ask the book before the recorder has written the snapshot that
    covers it. Answering from the previous cycle and stamping it final buries
    the better answer that is one cycle away; leaving it unasked does not.
    """
    record_order(ledger, order("buy", qty=1, price=1.00, limit=1.50,
                               at=FILLED_AT))
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=1.30, ask=1.32,
                                at=FILLED_AT - dt.timedelta(seconds=40))])
    # "Now" is the same session as the fill, and nothing after it is recorded.
    out = settle_fill_touch(ledger, parquet_dir=book,
                            now=FILLED_AT + dt.timedelta(seconds=5))
    assert (out.looked_up, out.still_pending) == (0, 1), out.describe()
    assert fill_residuals(ledger)[0]["touch_asked"] is False

    # The next session's start settles it, and now the later snapshot exists.
    write_book(book, [snapshot("s2", bid=1.00, ask=1.02,
                               at=FILLED_AT + dt.timedelta(seconds=20))])
    out = settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()
    assert fill_residuals(ledger)[0]["touch"] == pytest.approx(1.02)


def test_a_touch_total_is_never_quoted_over_a_population_it_does_not_cover(
        ledger, tmp_path):
    """The mistake this file exists to stop, found in the brief that ordered it.

    The figure handed to this group read: *"Measured at the touch (buy@ask,
    sell@bid) the same book is -$163.89, not -$625.05."* Both numbers reproduce
    exactly on the live ledger -- and they are **not the same book**. -$625.05
    is all 13 closed round trips re-priced at the limits, against a recorded
    +$103.95. -$163.89 is the **11** round trips whose *both* halves the
    recorded option book covers, re-priced at the touch; the recorded net of
    those same 11 is **+$208.11**. Two of the 13 predate the option-book
    recorder, so the two re-pricings cannot be compared head to head: setting
    them side by side reads as a $461 gap between two *methods* when $104 of
    the baseline is a difference between two *populations*.

    So a touch total is published with the count it covers, always. Here the
    book covers one contract of two, and the summary has to say so.
    """
    other = "TSLA260928C00390000"
    record_order(ledger, order("in", qty=1, price=1.00, limit=1.20,
                               at=FILLED_AT))
    record_order(ledger, order("out", qty=-1, price=1.30, limit=1.10,
                               at=FILLED_AT + dt.timedelta(minutes=10)))
    record_order(ledger, order("in2", qty=1, price=2.00, limit=2.20,
                               at=FILLED_AT + dt.timedelta(minutes=20),
                               occ=other))
    record_order(ledger, order("out2", qty=-1, price=2.30, limit=2.10,
                               at=FILLED_AT + dt.timedelta(minutes=30),
                               occ=other))
    # Only the first contract was ever recorded into the book.
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=1.04, ask=1.06, at=FILLED_AT),
                       snapshot("s2", bid=1.24, ask=1.26,
                                at=FILLED_AT + dt.timedelta(minutes=10)),
                       snapshot("s3", bid=1.24, ask=1.26,
                                at=FILLED_AT + dt.timedelta(hours=1))])
    settle_fill_touch(ledger, parquet_dir=book, now=NEXT_DAY)

    summary = residual_summary(fill_residuals(ledger))
    assert summary["fills"] == 4
    assert summary["limit_known"] == 4
    # Four fills carry a limit; two carry a touch. The two totals below are
    # over different denominators, and both denominators are published.
    assert summary["touch_known"] == 2
    assert summary["touch_uncovered"] == 2
    assert (summary["touch_known"] + summary["touch_uncovered"]
            + summary["touch_unasked"] == summary["fills"])
    assert summary["limit_residual_usd"] == 80.0
    assert summary["touch_residual_usd"] == 12.0
    assert summary["limit_residual_usd"] != summary["touch_residual_usd"]
