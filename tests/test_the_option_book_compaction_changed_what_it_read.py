"""Four ways the option book's compaction and its reporting went wrong quietly.

Each test is named after the mistake. None of them was a money bug -- the book
feeds research and shadow scoring, never an order -- but every one of them made
the record say something different from what was on disk:

* a snapshot rewritten after its first copy was merged read one price before
  the next compaction and another after it, because compaction dropped the
  newer copy by key alone;
* a part set aside as unreadable left the book with no counter, no error and
  no line on ``tbot --status``;
* yesterday's last partial batch was never merged, because the periodic path
  only ever looked at today's directory (live tree, read-only: 18, 13, 24, 28,
  21 and 2 loose parts on six past sessions);
* a misspelled column reported every file on disk as unreadable and then raised
  ``KeyError`` from the empty-result branch anyway.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.option_book import (
    DIR_NAME,
    OptionBookRecorder,
    inventory,
    load_option_book,
)

ASOF = dt.date(2026, 9, 3)


def _quote(occ: str = "TSLA260918C00370000", strike: float = 370.0,
           **over) -> OptionQuote:
    base = dict(
        occ_symbol=occ, root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=strike,
        bid=8.20, ask=8.40, bid_size=12.0, ask_size=7.0, last=8.31,
        volume=1234.0, open_interest=5678.0,
        iv=0.4231, delta=0.5312, gamma=0.0123, theta=-0.2711, vega=0.3344)
    base.update(over)
    return OptionQuote(**base)


def _snap(quotes, minute: int = 48) -> ChainSnapshot:
    return ChainSnapshot(
        source="cboe_delayed",
        snapshot_ts=dt.datetime(2026, 9, 3, 13, minute, 11, tzinfo=dt.UTC),
        ingest_ts=dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC),
        spot=372.805, quotes=list(quotes), publisher_stamped=False,
        assumed_delay_s=900.0, underlying_last=372.805,
        underlying_realtime=False, greeks_source="vendor")


def _day(root, asof: dt.date = ASOF):
    return root / DIR_NAME / f"date={asof.isoformat()}"


def _key_rows(frame, key):
    rows = frame[frame["snapshot_key"] == key]
    return sorted(zip(rows["occ_symbol"], rows["bid"], strict=True))


# ------------------------------------------------------------- finding 53
def test_a_rewritten_snapshot_reads_the_same_before_and_after_compaction(
        tmp_path):
    """Compaction must not change what the reader returns.

    The reader keeps the most recently recorded copy of each
    ``(snapshot_key, occ_symbol)``. Compaction dropped every part row whose
    snapshot key was already in a merged file, by key alone, so a snapshot
    recorded again after its first copy was merged (a cycle-bucketed key
    re-hit after a restart inside the same minute; ``flush`` merges on
    shutdown) read bid 9.99 until the next compaction and 8.20 after it, and a
    contract only the rewrite carried vanished.
    """
    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    first = _snap([_quote(bid=8.20)], minute=48)
    rec.record(first, ASOF)
    rec.record(_snap([_quote(bid=8.30)], minute=49), ASOF)     # merges both
    assert list(_day(tmp_path).glob("part-*.parquet")) == []

    rewrite = _snap([_quote(bid=9.99),
                     _quote(occ="TSLA260918C00375000", strike=375.0,
                            bid=6.10, ask=6.30)], minute=48)
    rec.record(rewrite, ASOF)
    key0 = load_option_book(tmp_path)["snapshot_key"].iloc[0]
    before = _key_rows(load_option_book(tmp_path), key0)
    assert before == [("TSLA260918C00370000", 9.99),
                      ("TSLA260918C00375000", 6.10)]

    rec.record(_snap([_quote(bid=8.40)], minute=50), ASOF)     # merges again
    assert list(_day(tmp_path).glob("part-*.parquet")) == []
    after = load_option_book(tmp_path)
    assert _key_rows(after, key0) == before
    assert not after.duplicated(subset=["snapshot_key", "occ_symbol"]).any()
    assert after["snapshot_key"].nunique() == 3


def test_an_identical_copy_left_by_a_crash_is_still_merged_to_one_file(
        tmp_path):
    """The other direction: the rewrite must not turn the crash window into
    two merged files. A part identical to a merged snapshot folds back into
    one book and the read is unchanged."""
    import pyarrow.parquet as pq

    from tbot.storage.option_book import _part_name

    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    rec.record(_snap([_quote(bid=8.20)], minute=48), ASOF)
    rec.record(_snap([_quote(bid=8.30)], minute=49), ASOF)
    book = next(_day(tmp_path).glob("book-*.parquet"))
    table = pq.read_table(book)
    key = table.column("snapshot_key")[0].as_py()
    pq.write_table(table.filter([k == key for k in
                                 table.column("snapshot_key").to_pylist()]),
                   _day(tmp_path) / _part_name(key))
    before = load_option_book(tmp_path)

    rec.flush()
    assert list(_day(tmp_path).glob("part-*.parquet")) == []
    assert len(list(_day(tmp_path).glob("book-*.parquet"))) == 1
    after = load_option_book(tmp_path)
    assert after[["snapshot_key", "occ_symbol", "bid"]].equals(
        before[["snapshot_key", "occ_symbol", "bid"]])


# ------------------------------------------------------------- finding 54
def test_a_part_set_aside_as_unreadable_is_counted_and_shown_on_the_status_line(
        tmp_path):
    """A part compaction cannot read is renamed ``.parquet.corrupt`` -- kept as
    evidence, correctly. But nothing counted it: ``failures`` stayed 0,
    ``last_error`` stayed None, and ``inventory`` globbed only ``*.parquet``,
    so recorded data left the readable book while ``tbot --status`` and
    ``describe()`` both looked clean. Missing data must be visibly missing."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    rec.record(_snap([_quote()]), ASOF)
    clean = inventory(tmp_path)
    assert clean.set_aside_files == 0
    assert "unreadable" not in clean.describe()

    (_day(tmp_path) / "part-zzz-bad.parquet").write_bytes(b"not parquet")
    rec.flush()

    assert list(_day(tmp_path).glob("*.corrupt"))
    assert rec.failures == 1
    assert rec.last_error and "part-zzz-bad.parquet" in rec.last_error
    assert "1 part(s) set aside as unreadable" in rec.describe()

    inv = inventory(tmp_path)
    assert inv.set_aside_files == 1 and inv.set_aside_bytes == len(b"not parquet")
    assert "1 file(s) set aside as unreadable" in inv.describe()

    # The count survives the next good write, which clears `last_error`.
    rec.record(_snap([_quote()], minute=49), ASOF)
    assert "1 part(s) set aside as unreadable" in rec.describe()


# ------------------------------------------------------------- finding 55
def test_yesterdays_leftover_parts_are_merged_when_the_date_rolls_over(
        tmp_path):
    """The periodic merge only ever looked at today's directory, so a
    session's last partial batch stayed one file per cycle for ever unless
    ``flush`` ran at shutdown -- and on the live tree it had not, six times."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=30)
    for minute in (48, 49, 50):
        rec.record(_snap([_quote()], minute=minute), ASOF)
    assert len(list(_day(tmp_path).glob("part-*.parquet"))) == 3

    tomorrow = ASOF + dt.timedelta(days=1)
    rec.record(_snap([_quote()], minute=51), tomorrow)

    assert list(_day(tmp_path).glob("part-*.parquet")) == []
    assert len(list(_day(tmp_path).glob("book-*.parquet"))) == 1
    # Today's batch is not full, and it is left alone.
    assert len(list(_day(tmp_path, tomorrow).glob("part-*.parquet"))) == 1
    assert len(load_option_book(tmp_path)) == 4


def test_a_new_process_merges_the_sessions_an_old_one_left_behind(tmp_path):
    """A restart is the other way the date rolls: the new process's first
    write is on a later session than the parts the killed one left."""
    OptionBookRecorder(root=tmp_path, compact_every=30).record(
        _snap([_quote()], minute=48), ASOF)
    later = ASOF + dt.timedelta(days=3)
    OptionBookRecorder(root=tmp_path, compact_every=30).record(
        _snap([_quote()], minute=49), later)
    assert list(_day(tmp_path).glob("part-*.parquet")) == []
    assert len(list(_day(tmp_path, later).glob("part-*.parquet"))) == 1


def test_the_rollover_merge_respects_a_file_per_cycle(tmp_path):
    """The other direction: ``compact_every=1`` means never merge, and the
    rollover must not merge behind the operator's back either."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=1)
    for minute in (48, 49):
        rec.record(_snap([_quote()], minute=minute), ASOF)
    rec.record(_snap([_quote()], minute=50), ASOF + dt.timedelta(days=1))
    assert len(list(_day(tmp_path).glob("part-*.parquet"))) == 2
    assert list(_day(tmp_path).glob("book-*.parquet")) == []


# ------------------------------------------------------------ finding 104
def test_a_misspelled_column_is_named_rather_than_blamed_on_every_file(
        tmp_path, caplog):
    """``columns=["delta_typo"]`` made every file's read fail, logged each as
    "skipping unreadable", and then raised ``KeyError`` from the empty-result
    branch anyway -- a caller's typo reported as a corrupt book."""
    OptionBookRecorder(root=tmp_path, compact_every=1000).record(
        _snap([_quote()]), ASOF)
    with (caplog.at_level(logging.WARNING, logger="tbot.storage.option_book"),
          pytest.raises(ValueError, match="delta_typo")):
        load_option_book(tmp_path, columns=["delta", "delta_typo"])
    assert "unreadable" not in caplog.text

    # The other direction: a valid list still reads, exactly as before.
    frame = load_option_book(tmp_path, columns=["delta", "bid"])
    assert len(frame) == 1 and frame["bid"].iloc[0] == 8.20


def test_the_rewrite_keeps_the_newest_copy_not_the_last_file(tmp_path):
    """Guard on the tie-break: the copy recorded later wins, whatever the
    file order. Recording is dated by ``recorded_at``, so a copy dated
    earlier must lose even when it sits in the part."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    rec.record(_snap([_quote(bid=8.20)], minute=48), ASOF)
    rec.record(_snap([_quote(bid=8.30)], minute=49), ASOF)
    from tbot.storage.option_book import _part_name, _table, _write_atomic, band_rows

    rows = band_rows(_snap([_quote(bid=1.11)], minute=48), ASOF,
                     recorded_at=dt.datetime(2020, 1, 1, tzinfo=dt.UTC))
    _write_atomic(_table(rows), _day(tmp_path) / _part_name(rows[0]["snapshot_key"]))
    before = _key_rows(load_option_book(tmp_path), rows[0]["snapshot_key"])
    assert before == [("TSLA260918C00370000", 8.20)]
    rec.flush()
    assert _key_rows(load_option_book(tmp_path), rows[0]["snapshot_key"]) == before
