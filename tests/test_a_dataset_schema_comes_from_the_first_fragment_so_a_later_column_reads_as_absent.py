"""A column only the newest files carry vanished from a whole-tree schema read.

THE MISTAKE
    ``pyarrow.dataset(root)`` infers ONE schema for the whole tree, and it
    infers it from the FIRST fragment it opens. The recorded option book is
    partitioned by date, so the first fragment is the oldest file -- written
    before ``greeks_solved_at`` existed. The column therefore does not appear
    in ``d.schema.names`` at all: no warning, no error, no missing-column
    exception. A silent false negative.

    A verification run that way concluded "the column is absent from all five
    date partitions of the recorded book, so no snapshot has been written since
    `quotes_struck_at` landed", and ``src/tbot/data/nasdaq_chain.py`` shipped
    that as an unqualified universal: "EVERY Nasdaq row already on disk was
    solved at its own ingest_ts and reads back absent here ... The share is
    100% and stays 100% until this code next writes a row, which it has not yet
    done."

    Read file by file at 2026-09-21T02:2xZ: **4,264** Nasdaq rows on disk
    carried a NON-NULL ``greeks_solved_at``, the earliest in
    ``part-nasdaq_chain-2026-09-20T13-15-00-00-00-4c2de5e1e9c8.parquet``,
    written 2026-09-20T13:15Z -- twelve hours *before* the stated verification
    instant. One of those rows reads ``greeks_solved_at = 2026-09-18T20:00Z``
    (Friday 16:00 ET) against ``ingest_ts = 2026-09-20T13:15Z``: the clamp
    working exactly as designed, in the very rows the comment said did not
    exist.

WHAT THIS PINS
    Two things, and the second is the one that matters.

    1. The trap is real and is reproduced here from scratch, so nobody has to
       take it on trust: a two-file tree where only the newer file carries the
       column reads back as not having it at all.
    2. :func:`tbot.storage.option_book.column_coverage` -- which reads every
       file's own schema -- finds it. Every claim about what the recorded book
       does or does not carry must go through a per-file count, never through a
       unified schema.

    A count is a measurement. A schema is not.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import re

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from tbot.storage.option_book import column_coverage

COLUMN = "greeks_solved_at"
# The instant the clamp puts a Monday-morning Nasdaq book at: Friday's close.
FRIDAY_CLOSE = dt.datetime(2026, 9, 18, 20, 0, tzinfo=dt.UTC)


def _write(path: pathlib.Path, rows: int, *, source: str,
           solved: dt.datetime | None) -> None:
    """One parquet file, with or without the column -- as the real writer did."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"source": [source] * rows}
    schema = [("source", pa.string())]
    if solved is not None:
        data[COLUMN] = [solved] * rows
        schema.append((COLUMN, pa.timestamp("us", tz="UTC")))
    pq.write_table(pa.table(data, schema=pa.schema(schema)), path)


def _book(tmp_path: pathlib.Path) -> pathlib.Path:
    """The shape of the live tree: an older partition, then a newer one."""
    root = tmp_path / "parquet"
    base = root / "option_book"
    # Written before the column existed. This is the FIRST fragment.
    _write(base / "date=2026-09-16" / "part-old.parquet", 900,
           source="nasdaq_chain", solved=None)
    # Written after it landed, and populated.
    _write(base / "date=2026-09-20" / "part-nasdaq_chain-2026-09-20T13-15.parquet",
           100, source="nasdaq_chain", solved=FRIDAY_CLOSE)
    return root


def test_a_unified_dataset_schema_reports_the_later_column_as_absent(tmp_path):
    """The trap itself, reproduced. This is the read that produced "100%"."""
    root = _book(tmp_path)
    data = ds.dataset(root / "option_book", format="parquet",
                      partitioning="hive")

    assert COLUMN not in data.schema.names, (
        "pyarrow no longer infers the unified schema from the first fragment "
        "alone. That is good news, but this test is the reason a claim about "
        "the recorded book must still be a row count: update the mechanism "
        "described here rather than deleting the rule")


def test_column_coverage_counts_the_rows_the_schema_read_could_not_see(tmp_path):
    """The fix: per file, per row. 100 rows carry it, and 900 do not."""
    root = _book(tmp_path)

    coverage = column_coverage(root, COLUMN, source="nasdaq_chain")

    assert coverage.rows == 1000
    assert coverage.present == 100, (
        "column_coverage must read every file's own schema. Falling back to a "
        "dataset-level schema would report 0 here, which is exactly the false "
        "negative that put an unqualified 'EVERY row reads back absent' into a "
        "shipped comment")
    assert coverage.absent == 900
    assert coverage.carried == 100
    assert coverage.first_file is not None
    assert "2026-09-20" in coverage.first_file, (
        "the earliest file carrying a value is what DATES the change, and "
        "dating it is what refutes 'this code has not yet written a row'")


def test_a_source_that_never_wrote_the_column_is_not_credited_with_it(tmp_path):
    """Tiers are never blended: Cboe publishes its own greeks and solves none.

    Counting the column across the whole book and calling it a Nasdaq share
    would mix two provenances in one number.
    """
    root = _book(tmp_path)
    _write(root / "option_book" / "date=2026-09-20" / "part-cboe.parquet", 50,
           source="cboe_delayed", solved=None)

    assert column_coverage(root, COLUMN, source="cboe_delayed").present == 0
    assert column_coverage(root, COLUMN, source="nasdaq_chain").present == 100
    assert column_coverage(root, COLUMN).rows == 1050


def test_the_comment_states_a_measured_share_and_not_an_unqualified_every():
    """The prose the false negative reached, held to a count with an instant.

    "EVERY Nasdaq row ... reads back absent" and "the share is 100%" were both
    false when written. The replacement must quote a measured share with the
    instant it was read at, name the per-file counter that can answer the
    question, and name the trap. The retracted sentence may stay -- this
    repository quotes what it retracts -- but only as a quotation, never as a
    live claim.
    """
    module = (pathlib.Path(__file__).resolve().parents[1]
              / "src" / "tbot" / "data" / "nasdaq_chain.py").read_text()
    start = module.index('greeks_source="solved"')
    end = module.index("greeks_solved_at=priced_at")
    comment = module[start:end]
    flat = " ".join(comment.replace("#", " ").split())

    for universal in ("stays 100%", "The share is 100%", "EVERY Nasdaq row"):
        if universal not in flat:
            continue
        preamble = flat[:flat.index(universal)][-400:]
        assert "earlier draft" in preamble, (
            f"{universal!r} reads as a live claim. It was refuted by a row "
            f"count on the day it was written: keep it only as a quoted "
            f"retraction, introduced as one")

    measured = re.search(
        r"([\d,]+) of ([\d,]+) Nasdaq rows on disk carry a non-null", flat)
    assert measured, (
        "the comment must state the share as a COUNT read per file -- "
        "'<n> of <total> Nasdaq rows on disk carry a non-null value' -- "
        "because a schema-level absence is not a measurement")
    assert int(measured.group(1).replace(",", "")) > 0, (
        "the count of rows carrying the column is what refutes 'this code has "
        "not yet written a row'; zero here means the false negative is back")
    assert re.search(r"20\d\d-\d\d-\d\dT\d\d:\d\d", flat), (
        "a count from an open-ended store is a measurement only with the "
        "instant attached")
    assert "column_coverage" in flat, (
        "the comment must name the per-file counter that can actually answer "
        "the question, so the next author does not reach for "
        "pyarrow.dataset(...).schema and get a silent false negative")
    assert "pyarrow.dataset" in flat and "first fragment" in flat.lower(), (
        "the trap must be named where the claim is made, or it will be walked "
        "into again")
