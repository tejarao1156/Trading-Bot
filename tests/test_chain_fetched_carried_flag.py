"""Every quote and book row says whether it was fetched in this read or carried (N22 a, 20 Nov 2026).

THE MISTAKE. The warm cache (``WebullChainBuilder._warm_cache``, kept up to 900 s) is re-written into the
option book at EVERY read with that read's ``ingest_ts``. A row fetched ten minutes ago and a row fetched
a second ago then looked the same in the book except for ``quote_age_s``, and ``ingest_ts`` and
``data_age_s`` were taken as the age of every row. On 19 Nov 43 percent of the session's book rows were
such copies (``docs/research/frozen-quote-check-2026-11-19.md``), and the readers (the shadow grading, the
replay, the end-of-day review) priced off them as if fresh. The book had no column that could tell the two
apart (section 2.4 of that brief).

THE FIX (record only, no reader changes tonight). ``OptionQuote.fetched_at`` is the instant this builder
received the answer (this read's ``now`` for a row answered in this read, the arrival of the cached answer
for a copy) and ``OptionQuote.carried`` is True for a warm-cache copy that was NOT answered in this read.
The option book gets the same two columns. A quote from a source that never says (every other source in the
tree) has ``fetched_at`` None, and its ``carried`` is stored as NULL, never False: unknown is not zero.
Nothing reads the two columns yet: gap audit rank 4, carried to Friday.

No network, no thread: a fake reader and virtual time.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pyarrow.parquet as pq
import pytest

from tbot.data.chain import OptionQuote
from tbot.storage.option_book import DIR_NAME, OptionBookRecorder, band_rows, load_option_book
from tests.test_option_book import ASOF as BOOK_ASOF
from tests.test_option_book import _quote, _snap
from tests.test_webull_chain_priority_band import ASOF, _world


def _warm_and_hot(world, book):
    """(hot symbols answered this read, warm symbols asked this read) for the read that built ``book``."""
    hot = set(world.builder.last_cycle_stats["hot_symbols"])
    warm_asked = set(world.warm_calls()[-1][2])
    return hot, warm_asked


def test_a_carried_row_was_counted_as_a_fresh_quote(tmp_path):
    """Two reads. In the second, the 120 warm symbols of the first read are held in the cache and NOT asked
    again (the second read asks the next 120): they are carried copies, with the first read's instant as
    ``fetched_at`` and the first read's vendor stamp, and a hot row or a warm row answered in the second
    read is not."""
    w = _world(tmp_path, "carry")
    first = w.read()
    t1 = w.state["t"]
    assert first is not None
    for q in first.quotes:
        assert q.carried is False, f"{q.occ_symbol}: a row fetched in this read was marked carried"
        assert q.fetched_at == t1, f"{q.occ_symbol}: fetched_at is not this read's instant"
        assert q.fetched_at.tzinfo is not None, "fetched_at is naive: every timestamp is aware"
    first_warm = {q.occ_symbol for q in first.quotes} - set(w.builder.last_cycle_stats["hot_symbols"])
    assert len(first_warm) == 120

    second = w.read()
    t2 = w.state["t"]
    assert second is not None and t2 > t1
    hot, asked = _warm_and_hot(w, second)
    by_sym = {q.occ_symbol: q for q in second.quotes}
    carried = {s for s, q in by_sym.items() if q.carried}
    assert carried == first_warm - hot - asked, "the carried rows are not the cached copies"
    assert len(carried) == 120
    for s in carried:
        q = by_sym[s]
        assert q.fetched_at == t1, "a copy was given this read's instant"
        assert q.quoted_at == t1 - dt.timedelta(seconds=2), "the copy's own vendor stamp moved"
        assert q.fetched_at < second.ingest_ts
    for s, q in by_sym.items():
        if s in carried:
            continue
        assert s in hot or s in asked, f"{s}: neither fetched this read nor carried"
        assert q.carried is False and q.fetched_at == t2


def test_a_cached_warm_copy_was_stored_as_a_fresh_reading(tmp_path):
    """The book. A carried copy is written with the read's ``ingest_ts`` (as it always was) AND with
    ``carried`` True and its own ``fetched_at``, so a study can tell it from a fresh row; a row fetched in
    this read is ``carried`` False with ``fetched_at`` of this read. Written and read back through the real
    recorder and loader."""
    w = _world(tmp_path, "book")
    w.read()
    t1 = w.state["t"]
    second = w.read()
    t2 = w.state["t"]
    assert second is not None
    rows = band_rows(second, w.state["t"].date(), min_abs_delta=0.0, max_abs_delta=1.0, max_dte=400)
    assert rows, "the band kept nothing"
    carried = [r for r in rows if r["carried"] is True]
    fresh = [r for r in rows if r["carried"] is False]
    assert len(carried) == 120 and len(carried) + len(fresh) == len(rows), "a row has no carried flag"
    assert all(r["fetched_at"] == t1 and r["ingest_ts"] == second.ingest_ts for r in carried)
    assert all(r["fetched_at"] == t2 for r in fresh)
    assert all(r["fetched_at"] < r["ingest_ts"] for r in carried), \
        "a carried row looks as new as the read that re-wrote it"

    recorder = OptionBookRecorder(root=tmp_path / "ob", compact_every=1000)
    # through the recorder: its default band is narrower than the one above, so it keeps fewer rows
    assert recorder.record(second, ASOF) > 0
    frame = load_option_book(tmp_path / "ob")
    assert {"fetched_at", "carried"} <= set(frame.columns)
    assert frame["carried"].map(lambda v: v is True or v is False).all(), "a row read back with no flag"
    assert (frame["carried"] == True).any() and (frame["carried"] == False).any()  # noqa: E712
    for _, r in frame[frame["carried"] == True].iterrows():  # noqa: E712
        assert r["fetched_at"].to_pydatetime() == t1


def test_a_source_that_never_says_was_written_as_not_carried(tmp_path):
    """Unknown is not zero. A Cboe, Nasdaq or Yahoo quote has no ``fetched_at`` and ``carried`` None (C9 of the
    review: in memory too, not only in the book; the first version defaulted to False, which a reader
    of ``q.carried`` alone would read as "fetched fresh"), so the book stores NULL in both columns for it."""
    q = _quote()
    assert q.fetched_at is None and q.carried is None
    rows = band_rows(_snap([q]), BOOK_ASOF)
    assert len(rows) == 1
    assert rows[0]["fetched_at"] is None and rows[0]["carried"] is None, \
        "a source that never says was recorded as having fetched fresh"

    recorder = OptionBookRecorder(root=tmp_path, compact_every=1000)
    recorder.record(_snap([q]), BOOK_ASOF)
    frame = load_option_book(tmp_path)
    assert len(frame) == 1
    assert frame["carried"].isna().all() and frame["fetched_at"].isna().all()


def test_a_copy_with_an_unknown_arrival_was_stored_as_not_carried():
    """A carried copy whose arrival instant is not known keeps its True (a fact) and has no
    ``fetched_at`` (never this read's instant)."""
    [row] = band_rows(_snap([_quote(carried=True)]), BOOK_ASOF)
    assert row["carried"] is True and row["fetched_at"] is None


def test_the_two_new_fields_have_the_defaults_the_interface_names():
    """``OptionQuote.fetched_at`` None and ``OptionQuote.carried`` None by default: unknown is not False
    (C9 of the review; the 19 Nov plan's interface table said ``bool = False``, changed on the
    coordinator's word), so every existing producer is unchanged, the quote stays frozen and hashable, and
    a producer that never says reads as "unknown" in memory and in the book."""
    fields = {f.name: f for f in dataclasses.fields(OptionQuote)}
    assert fields["fetched_at"].default is None and fields["carried"].default is None
    q = _quote()
    assert q.fetched_at is None and q.carried is None
    hash(q)
    with pytest.raises(dataclasses.FrozenInstanceError):
        q.carried = True  # type: ignore[misc]
    assert dataclasses.replace(q, carried=True, fetched_at=dt.datetime(2026, 9, 3, tzinfo=dt.UTC)).carried


def test_an_older_book_file_without_the_two_columns_was_skipped_as_unreadable(tmp_path):
    """The history stays readable: a file written before the columns existed reads back with both NULL
    (``schema=SCHEMA`` fills them), the whole file is kept, and asking for the new column by name returns
    the rows rather than an empty frame."""
    recorder = OptionBookRecorder(root=tmp_path, compact_every=1000)
    recorder.record(_snap([_quote()]), BOOK_ASOF)
    path = next(iter((tmp_path / DIR_NAME / f"date={BOOK_ASOF.isoformat()}").glob("*.parquet")))
    narrowed = pq.read_table(path).drop_columns(["fetched_at", "carried"])
    assert "carried" not in narrowed.schema.names
    pq.write_table(narrowed, path)
    whole = load_option_book(tmp_path)
    assert len(whole) == 1, "an older file was skipped as unreadable"
    assert whole["carried"].isna().all() and whole["fetched_at"].isna().all()
    asked = load_option_book(tmp_path, columns=["delta", "carried"])
    assert len(asked) == 1 and "carried" in asked.columns
    assert not whole.attrs["skipped_files"]


def test_a_parsed_cboe_quote_read_as_not_carried(snapshot):
    """C9: every quote of the captured Cboe book says nothing about being fetched or carried, in memory:
    ``carried`` is None and ``fetched_at`` None, never ``carried`` False."""
    assert snapshot.quotes
    assert all(q.carried is None and q.fetched_at is None for q in snapshot.quotes)
    rows = band_rows(snapshot, dt.date(2026, 9, 3))
    assert rows and all(r["carried"] is None and r["fetched_at"] is None for r in rows)


def test_fetched_at_was_the_instant_the_answer_arrived(tmp_path):
    """C9: ``fetched_at`` is the read's START instant (the cycle's ``now``, the clock ``_warm_received_at``
    already uses), not the instant the answer came back, which can be up to the 16 s wall later. The
    test fixes the meaning: every row fetched in a read carries that read's ``now`` exactly."""
    w = _world(tmp_path, "start")
    book = w.read()
    assert book is not None
    assert {q.fetched_at for q in book.quotes} == {w.state["t"]}
