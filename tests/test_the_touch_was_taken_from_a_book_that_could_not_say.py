"""Two ways `settle_fill_touch` recorded a touch the book never showed.

**A book that could not be read was recorded as "asked, not covered".**
`load_option_book` swallows a per-file error ("skipping unreadable") and
returns an empty typed frame, so the `except` around it in
`settle_fill_touch` -- whose comment says a book that cannot be read "must not
be recorded as asked" -- could never fire. The empty frame reached the
past-day branch, every fill of that session was stamped `touch_lookup_at` with
no touch, and later passes select only `touch_lookup_at IS NULL`: repairing the
file changed nothing. Reproduced by two refuters with a truncated part file.

**A fifteen-minute-old quote was presented as the touch at the fill.** The
lookup matched each fill to the book row whose `snapshot_ts` was nearest. Both
live sources are delayed: `nasdaq_chain` stamps `snapshot_ts = ingest_ts` and
declares `assumed_delay_s = 900`, Cboe stamps its file header and declares the
same. So the quotes behind the "nearest" row were true ~15 minutes BEFORE the
fill, while `touch_gap_s` reported seconds. Measured read-only on the live
store: every stored touch came from rows with `data_age_s` 900-1127 against
`touch_gap_s` of -113..+49 s -- drift, served as execution quality.
"""
import datetime as dt
import pathlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.option_book import DIR_NAME, SCHEMA, load_option_book
from tbot.storage.trades import fill_residuals, record_order, settle_fill_touch
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    OCC,
    order,
)

FILLED_AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)
NEXT_DAY = dt.datetime(2026, 9, 19, 20, 0, tzinfo=dt.UTC)
_COLS = ["snapshot_key", "occ_symbol", "bid", "ask", "snapshot_ts", "source",
         "recorded_at", "assumed_delay_s"]


def _write(root, rows) -> pathlib.Path:
    root = pathlib.Path(root)
    paths = []
    for i, row in enumerate(rows):
        day = row["snapshot_ts"].astimezone(dt.UTC).date()
        folder = root / DIR_NAME / f"date={day.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        full = {"recorded_at": row["snapshot_ts"], "assumed_delay_s": None, **row}
        table = pa.table({k: [full.get(k)] for k in _COLS},
                         schema=pa.schema([SCHEMA.field(n) for n in _COLS]))
        path = folder / f"part-{row['snapshot_key']}-{i}.parquet"
        pq.write_table(table, path)
        paths.append(path)
    return paths


def _snap(key, *, ask, at, delay=None, source="nasdaq_chain"):
    return {"snapshot_key": key, "occ_symbol": OCC, "bid": ask - 0.02,
            "ask": ask, "snapshot_ts": at, "source": source,
            "assumed_delay_s": delay}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


# ------------------------------------------------ the book that could not say
def test_an_unreadable_book_left_its_fills_asked_and_uncovered_for_ever(
        ledger, tmp_path):
    record_order(ledger, order("buy", qty=1, price=0.87, limit=1.81,
                               at=FILLED_AT))
    root = tmp_path / "parquet"
    (path,) = _write(root, [_snap("s1", ask=1.00,
                                  at=FILLED_AT + dt.timedelta(seconds=20))])
    good = path.read_bytes()
    path.write_bytes(good[:20])                       # truncated on disk

    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert out.looked_up == 0 and out.still_pending == 1, (
        f"a book that could not be read was recorded as asked: {out.describe()}")
    assert not fill_residuals(ledger)[0]["touch_asked"]

    # Repaired, the same fill is answered -- which the old stamp prevented.
    path.write_bytes(good)
    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()
    assert fill_residuals(ledger)[0]["touch"] == pytest.approx(1.00)


def test_the_loader_says_which_files_it_could_not_read(tmp_path):
    root = tmp_path / "parquet"
    (bad, _ok) = _write(root, [
        _snap("s1", ask=1.00, at=FILLED_AT),
        _snap("s2", ask=1.01, at=FILLED_AT + dt.timedelta(seconds=60))])
    bad.write_bytes(b"not parquet")
    frame = load_option_book(root, start=FILLED_AT.date(), end=FILLED_AT.date())
    assert len(frame) == 1
    assert frame.attrs.get("skipped_files") == [str(bad)]


# ------------------------------------------------------- the delayed quote
def test_a_fifteen_minute_delayed_book_was_the_touch_at_the_fill(
        ledger, tmp_path):
    """Nasdaq's shape: `snapshot_ts` is the ingest, the quotes are 900 s older.

    s1 was ingested 10 s after the fill and carries quotes from 14:01 -- a
    quarter of an hour before it. s2 was ingested 910 s after the fill and
    carries the quotes that stood 10 s after it: that is the touch.
    """
    record_order(ledger, order("buy", qty=1, price=0.87, limit=1.81,
                               at=FILLED_AT))
    root = tmp_path / "parquet"
    _write(root, [
        _snap("s1", ask=1.81, at=FILLED_AT + dt.timedelta(seconds=10),
              delay=900.0),
        _snap("s2", ask=1.00, at=FILLED_AT + dt.timedelta(seconds=910),
              delay=900.0)])
    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()
    row = fill_residuals(ledger)[0]
    assert row["touch"] == pytest.approx(1.00), (
        "the touch was a quote from fifteen minutes before the fill")
    assert row["touch_gap_s"] == pytest.approx(10.0), (
        "the gap reported seconds while the quote was 900 s older")


def test_only_delayed_quotes_near_the_ingest_are_uncovered_not_invented(
        ledger, tmp_path):
    """The other direction of the same fix: a delayed book whose quotes never
    came within the ceiling of the fill is 'not covered', not the nearest
    ingest."""
    record_order(ledger, order("buy", qty=1, price=0.87, limit=1.81,
                               at=FILLED_AT))
    root = tmp_path / "parquet"
    _write(root, [_snap("s1", ask=1.81, at=FILLED_AT + dt.timedelta(seconds=10),
                        delay=900.0)])
    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert (out.looked_up, out.resolved, out.uncovered) == (1, 0, 1), \
        out.describe()


def test_a_measured_book_is_matched_exactly_as_before(ledger, tmp_path):
    """Requirement zero: `assumed_delay_s` NULL means the age was MEASURED, so
    `snapshot_ts` is when the quotes were true and nothing moves."""
    record_order(ledger, order("buy", qty=1, price=0.87, limit=1.81,
                               at=FILLED_AT))
    root = tmp_path / "parquet"
    _write(root, [_snap("s1", ask=1.00, at=FILLED_AT - dt.timedelta(seconds=8),
                        source="webull_quotes"),
                  _snap("s2", ask=0.99, at=FILLED_AT + dt.timedelta(seconds=52),
                        source="webull_quotes")])
    settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    row = fill_residuals(ledger)[0]
    assert row["touch"] == pytest.approx(1.00)
    assert row["touch_gap_s"] == pytest.approx(-8.0)
