"""The frozen input of the nightly replay: rows the recorder wrote after the cutoff are not read.

LEARNING-LOOP T3.1 / register R2b-S4. ``iter_book_snapshots(recorded_by=...)`` is an additive
argument of the existing reader. Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.research.option_book_replay import iter_book_snapshots
from tests._rule_replay_support import book_quote, write_option_book

AT = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC)
EXPIRY = dt.date(2026, 12, 18)
CUTOFF = dt.datetime(2026, 11, 16, 21, 5, tzinfo=dt.UTC)          # 16:05 Eastern


def _write(tmp_path, *, early_at, late_at):
    early = book_quote(at=AT, expiry=EXPIRY, strike=395.0)
    late = book_quote(at=AT + dt.timedelta(minutes=1), expiry=EXPIRY, strike=395.0)
    write_option_book(tmp_path, [early], name="book-0001-aaaa", recorded_at=early_at)
    write_option_book(tmp_path, [late], name="book-0002-bbbb", recorded_at=late_at)


def test_a_rerun_read_rows_the_recorder_wrote_after_the_cutoff(tmp_path):
    _write(tmp_path, early_at=AT, late_at=CUTOFF + dt.timedelta(minutes=30))
    counts: dict[str, int] = {}
    frozen = list(iter_book_snapshots(tmp_path, recorded_by=CUTOFF, frozen_counts=counts))
    assert [s.taken_at for s in frozen] == [AT]
    assert counts == {"rows_after_cutoff": 1}
    everything = list(iter_book_snapshots(tmp_path))
    assert len(everything) == 2                      # without the argument nothing changes


def test_a_row_with_no_recorded_time_was_trusted_without_being_counted(tmp_path):
    _write(tmp_path, early_at=None, late_at=AT)
    counts: dict[str, int] = {}
    frozen = list(iter_book_snapshots(tmp_path, recorded_by=CUTOFF, frozen_counts=counts))
    assert len(frozen) == 2
    assert counts == {"rows_without_recorded_at": 1}


def test_the_cutoff_row_itself_was_dropped(tmp_path):
    _write(tmp_path, early_at=CUTOFF, late_at=CUTOFF + dt.timedelta(microseconds=1))
    frozen = list(iter_book_snapshots(tmp_path, recorded_by=CUTOFF))
    assert len(frozen) == 1                          # recorded no later than the cutoff stays


def test_a_naive_cutoff_was_read_as_utc(tmp_path):
    _write(tmp_path, early_at=AT, late_at=AT)
    with pytest.raises(ValueError, match="aware"):
        list(iter_book_snapshots(tmp_path, recorded_by=dt.datetime(2026, 11, 16, 21, 5)))
