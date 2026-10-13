"""STACK-1 commit 2 (DYN-LITE): the loser cut's memory, as pure functions.

``tbot.risk.loser_cut`` answers one question about a lot -- what is the highest readable bid it
has printed since its own fill, and is that a fact about the WHOLE path? -- from two sources that
must agree: the engine's own readings (``observe``) and the recorded option book after a restart
(``peak_from_rows`` / ``derive_peak_from_book``). The engine tests exercise both through the real
parquet; these pin each layer on its own, because one layer masks a mistake in the other (a hole
in the recorded book is also caught by the next live reading's gap check, so a test that only
goes through the engine cannot tell whether the book layer works).

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.risk.loser_cut import (
    MAX_GAP_S,
    derive_peak_from_book,
    fresh_state,
    observe,
    peak_from_rows,
    readable_bid,
)

T0 = dt.datetime(2026, 10, 13, 10, 0, tzinfo=dt.UTC)
MAX_AGE = 30.0


def at(seconds: float) -> dt.datetime:
    return T0 + dt.timedelta(seconds=seconds)


def row(seconds, bid=1.10, data_age=0.0, quote_age=None):
    return (at(seconds), bid, data_age, quote_age)


# ------------------------------------------------------------ what a readable bid is
@pytest.mark.parametrize("bid, age, ok", [
    (1.10, 0.0, True), (1.10, 30.0, True), (1.10, 30.01, False), (1.10, None, False),
    (1.10, float("nan"), False), (1.10, -1.0, False), (0.0, 5.0, False), (-1.0, 5.0, False),
    (None, 5.0, False), (float("nan"), 5.0, False), (float("inf"), 5.0, False),
])
def test_an_unreadable_bid_was_taken_as_a_reading(bid, age, ok):
    """A bid the book printed, positive, finite, on a quote no older than the gate; an unknown
    age is stale, never fresh."""
    got = readable_bid(bid, age, max_age_s=MAX_AGE)
    assert (got is not None) is ok, (bid, age, got)


# ------------------------------------------------------------- the in-process half
def test_the_peak_fell_when_the_bid_fell_or_a_stale_print_raised_it():
    state = fresh_state(T0)
    for s, bid, age in [(60, 1.10, 2.0), (120, 1.26, 2.0), (180, 1.12, 2.0), (240, 9.99, 600.0),
                        (300, 1.05, 2.0)]:
        state = observe(state, now=at(s), bid=bid, age_s=age, max_age_s=MAX_AGE)
    assert state.peak == 1.26, "the peak fell, or a quote 10 minutes old raised it"
    assert state.established


def test_an_unread_stretch_was_healed_by_the_next_reading():
    """A gap is a fact about the past: the bids in it are gone. Once the path has a hole it
    never becomes established again, however many clean readings follow."""
    state = fresh_state(T0)
    state = observe(state, now=at(60), bid=1.10, age_s=2.0, max_age_s=MAX_AGE)
    state = observe(state, now=at(60 + MAX_GAP_S + 1), bid=1.10, age_s=2.0, max_age_s=MAX_AGE)
    assert not state.established and "passed between readable bids" in state.why
    for s in range(1, 20):
        state = observe(state, now=at(400 + 60 * s), bid=1.10, age_s=2.0, max_age_s=MAX_AGE)
    assert not state.established and state.peak == 1.10


def test_the_gap_allowance_was_a_cycle_too_short_or_too_long():
    """Exactly MAX_GAP_S is allowed, one second more is not."""
    ok = observe(fresh_state(T0), now=at(MAX_GAP_S), bid=1.10, age_s=2.0, max_age_s=MAX_AGE)
    assert ok.established
    hole = observe(fresh_state(T0), now=at(MAX_GAP_S + 1), bid=1.10, age_s=2.0,
                   max_age_s=MAX_AGE)
    assert not hole.established


def test_a_clock_that_ran_backwards_was_a_continuous_path():
    state = observe(fresh_state(T0), now=at(120), bid=1.10, age_s=2.0, max_age_s=MAX_AGE)
    back = observe(state, now=at(60), bid=1.30, age_s=2.0, max_age_s=MAX_AGE)
    assert not back.established and "backwards" in back.why


def test_a_naive_fill_time_was_read_as_utc():
    with pytest.raises(ValueError):
        fresh_state(dt.datetime(2026, 10, 13, 10, 0))


# ------------------------------------------------------------ the recorded-book half
def test_a_hole_inside_the_recorded_book_was_called_a_path():
    """The layer the engine test cannot isolate: a recorded book with ten minutes missing in the
    middle is not established, whatever the live reading that follows would say."""
    rows = [row(60), row(120), row(720), row(780)]
    state = peak_from_rows(rows, since=T0, until=at(840), max_age_s=MAX_AGE)
    assert not state.established
    assert state.peak == 1.10, "the lower bound is still reported, flagged as not established"
    assert "no readable bid between" in state.why


def test_a_book_that_began_after_the_fill_was_called_a_path():
    state = peak_from_rows([row(MAX_GAP_S + 60), row(MAX_GAP_S + 120)], since=T0,
                           until=at(MAX_GAP_S + 180), max_age_s=MAX_AGE)
    assert not state.established, "the first minutes after the fill were never recorded"


def test_a_book_that_ended_before_now_was_called_a_path():
    state = peak_from_rows([row(60), row(120)], since=T0, until=at(120 + MAX_GAP_S + 60),
                           max_age_s=MAX_AGE)
    assert not state.established


def test_a_complete_recorded_book_was_not_a_path():
    rows = [row(s, bid) for s, bid in [(60, 1.10), (120, 1.26), (180, 1.12), (240, 1.11)]]
    state = peak_from_rows(rows, since=T0, until=at(300), max_age_s=MAX_AGE)
    assert state.established and state.peak == 1.26 and state.last_at == at(240)


def test_a_stale_or_unpriced_book_row_raised_the_peak():
    """A row whose book was old, whose stamp was old, or that has no bid is not a reading: it
    cannot raise the peak and it cannot fill a hole."""
    rows = [row(60, 1.10), row(120, 5.00, data_age=900.0), row(180, 5.00, quote_age=400.0),
            row(240, None), row(300, float("nan")), row(360, 1.12)]
    state = peak_from_rows(rows, since=T0, until=at(420), max_age_s=MAX_AGE)
    assert state.peak == 1.12
    assert state.established, "every gap here is one minute apart between READABLE rows or less"
    # the same rows with the readable ones further apart are a hole, not a path
    holey = [row(60, 1.10), row(120, 5.00, data_age=900.0), row(180, 5.00, quote_age=400.0),
             row(240, None), row(300, float("nan")), row(420, 1.12)]
    assert not peak_from_rows(holey, since=T0, until=at(480), max_age_s=MAX_AGE).established


def test_rows_before_the_fill_or_after_now_were_counted():
    rows = [(at(-600), 9.99, 0.0, None), row(60), row(120), (at(900), 9.99, 0.0, None)]
    state = peak_from_rows(rows, since=T0, until=at(180), max_age_s=MAX_AGE)
    assert state.peak == 1.10 and state.established


def test_no_rows_was_an_empty_path_that_never_reached():
    state = peak_from_rows([], since=T0, until=at(60), max_age_s=MAX_AGE)
    assert state.peak is None and not state.established


# ------------------------------------------------------------- the reader's refusals
class _Frame:
    """The part of a DataFrame ``derive_peak_from_book`` uses."""

    def __init__(self, records, skipped=()):
        self._records = records
        self.attrs = {"skipped_files": list(skipped)}

    def to_dict(self, orient):
        assert orient == "records"
        return list(self._records)


def _records(*secs):
    return [{"snapshot_ts": at(s), "bid": 1.10, "data_age_s": 0.0, "quote_age_s": None}
            for s in secs]


def test_an_unconfigured_book_was_an_empty_record_that_never_reached():
    for root in (None, "", "."):
        state = derive_peak_from_book(root, "OCC", since=T0, until=at(120), max_age_s=MAX_AGE,
                                      loader=lambda *a, **k: _Frame(_records(60)))
        assert not state.established and "no parquet_dir" in state.why, root


def test_a_book_that_could_not_be_read_was_an_empty_record_that_never_reached():
    def boom(*a, **k):
        raise OSError("disk gone")

    state = derive_peak_from_book("/x", "OCC", since=T0, until=at(120), max_age_s=MAX_AGE,
                                  loader=boom)
    assert not state.established and "OSError" in state.why


def test_a_skipped_book_file_was_an_empty_record_that_never_reached():
    frame = _Frame(_records(60, 120), skipped=["part-1.parquet"])
    state = derive_peak_from_book("/x", "OCC", since=T0, until=at(180), max_age_s=MAX_AGE,
                                  loader=lambda *a, **k: frame)
    assert not state.established and "could not be read" in state.why


def test_the_book_was_asked_for_one_contract_and_the_fills_own_days():
    seen = {}

    def loader(root, start=None, end=None, *, columns=None, occ_symbols=None):
        seen.update(root=root, start=start, end=end, columns=columns, occ=list(occ_symbols))
        return _Frame(_records(60, 120))

    state = derive_peak_from_book("/book", "TSLA261002P00335000", since=T0, until=at(180),
                                  max_age_s=MAX_AGE, loader=loader)
    assert state.established and state.peak == 1.10
    assert seen["occ"] == ["TSLA261002P00335000"], "the whole chain was read for one lot"
    assert seen["start"] == seen["end"] == dt.date(2026, 10, 13)
    assert {"snapshot_ts", "bid", "data_age_s", "quote_age_s"} <= set(seen["columns"])
