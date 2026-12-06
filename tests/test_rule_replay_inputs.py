"""The frozen input of a replayed session: what is read, what is recorded, what fails the run.

LEARNING-LOOP T3.1, registers R2b-S4 and R2c-B4. Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules.research import inputs
from tests._rule_replay_support import (
    SESSIONS,
    book_quote,
    minute_bars,
    write_bars,
    write_option_book,
)

DAY = SESSIONS[-1]
OPEN = session_for(DAY).open
CLOSE = session_for(DAY).close
EXPIRY = dt.date(2026, 12, 18)


def _quotes(minutes, *, source="webull_chain", strike=395.0):
    return [book_quote(at=OPEN + dt.timedelta(minutes=m, seconds=2), expiry=EXPIRY, strike=strike,
                       source=source) for m in minutes]


@pytest.fixture
def stores(tmp_path):
    root, data = tmp_path / "parquet", tmp_path / "data"
    write_bars(data, {d: minute_bars(d, seed=i + 1) for i, d in enumerate(SESSIONS)})
    return root, data


def _freeze(stores, **kw):
    root, data = stores
    return inputs.freeze_session(book_root=root, data_dir=data, session=DAY, **kw)


def test_a_session_was_frozen_at_the_close_plus_five_minutes_of_the_wrong_clock(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 30)))
    frozen = _freeze(stores)
    assert frozen.cutoff == CLOSE + dt.timedelta(minutes=5)
    assert frozen.cutoff.tzinfo is not None


def test_a_row_recorded_after_the_cutoff_was_in_the_rerun(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)), name="book-0001-a")
    first = _freeze(stores)
    late = _quotes(range(10, 20))
    write_option_book(root, late, name="book-0002-b",
                      recorded_at=CLOSE + dt.timedelta(minutes=30))
    again = _freeze(stores)
    assert [o.at for o in again.observations] == [o.at for o in first.observations]
    assert again.counts["rows_after_cutoff"] == 10


def test_an_unreadable_book_file_was_skipped_and_the_run_went_on(stores):
    root, _ = stores
    paths = write_option_book(root, _quotes(range(1, 10)))
    (paths[0].parent / "book-0009-bad.parquet").write_bytes(b"this is not parquet")
    with pytest.raises(inputs.FrozenInputError, match="could not be read"):
        _freeze(stores)


def _bar_file(stores, day=DAY):
    _root, data = stores
    return data / "bars" / f"webull-{day.isoformat()}.jsonl"


def test_an_unreadable_bar_file_was_read_as_a_day_with_no_bars(stores):
    # BarBook._read logs an unreadable file and returns an empty list; the frozen input must not
    # take that for a day with no bars. A directory where the file should be cannot be read.
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    path = _bar_file(stores)
    path.unlink()
    path.mkdir()
    with pytest.raises(inputs.FrozenInputError, match=r"bar file .* could not be read"):
        _freeze(stores)


def test_an_unreadable_look_back_bar_file_was_read_as_a_day_with_no_bars(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    path = _bar_file(stores, SESSIONS[-2])
    path.unlink()
    path.mkdir()
    with pytest.raises(inputs.FrozenInputError, match="could not be read"):
        _freeze(stores)


def test_a_session_with_no_bar_file_of_its_own_was_replayed_on_other_days_bars(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    _bar_file(stores).unlink()
    with pytest.raises(inputs.FrozenInputError, match="no bar file"):
        _freeze(stores)


def test_a_look_back_day_with_no_bar_file_was_not_said(stores):
    # a missing look-back day is not an error (the recording began on 28 Sep 2026), but it is
    # said: unknown is not zero
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    _bar_file(stores, SESSIONS[-3]).unlink()
    frozen = _freeze(stores)
    assert frozen.counts["bar_files_missing"] == 1
    assert any("no bar file" in note and SESSIONS[-3].isoformat() in note for note in frozen.notes)


def test_a_normal_session_said_bar_files_were_missing(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    frozen = _freeze(stores)
    assert frozen.counts["bar_files_missing"] == 0 and frozen.notes == ()


def test_the_other_tiers_were_mixed_into_the_judging_book(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)), name="book-0001-a")
    write_option_book(root, _quotes(range(10, 15), source="nasdaq_chain"), name="book-0002-b")
    write_option_book(root, _quotes(range(15, 18), source="cboe_delayed"), name="book-0003-c")
    frozen = _freeze(stores)
    assert len(frozen.observations) == 9
    assert {o.snapshot.source for o in frozen.observations} == {"webull_chain"}
    assert frozen.counts["excluded_tier:nasdaq_chain"] == 5
    assert frozen.counts["excluded_tier:cboe_delayed"] == 3


def test_a_session_with_only_another_tier_was_replayed_as_empty(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10), source="nasdaq_chain"))
    with pytest.raises(inputs.FrozenInputError, match="no webull_chain snapshot"):
        _freeze(stores)


def test_a_snapshot_before_the_open_was_decided_on(stores):
    root, _ = stores
    pre = book_quote(at=OPEN - dt.timedelta(minutes=30), expiry=EXPIRY)
    write_option_book(root, [pre, *_quotes(range(1, 5))])
    frozen = _freeze(stores)
    assert len(frozen.observations) == 4
    assert frozen.counts["snapshots_outside_session"] == 1


def test_a_snapshot_that_did_not_advance_the_clock_was_replayed(stores):
    root, _ = stores
    same_instant = _quotes([5, 5], strike=395.0)
    other = book_quote(at=OPEN + dt.timedelta(minutes=5, seconds=2), expiry=EXPIRY, strike=370.0,
                       key="webull_chain@another-key")
    write_option_book(root, [same_instant[0], other])
    frozen = _freeze(stores)
    assert len(frozen.observations) == 1
    assert frozen.counts["snapshots_not_advancing"] == 1


def test_the_decision_clock_was_the_capture_stamp_of_a_row(stores):
    root, _ = stores
    quote = book_quote(at=OPEN + dt.timedelta(minutes=5), expiry=EXPIRY,
                       ingest_ts=OPEN + dt.timedelta(minutes=5, seconds=40))
    write_option_book(root, [quote])
    frozen = _freeze(stores)
    assert frozen.observations[0].at == OPEN + dt.timedelta(minutes=5, seconds=40)


def test_the_file_list_and_the_digest_did_not_say_what_was_read(stores):
    root, _data = stores
    write_option_book(root, _quotes(range(1, 10)), name="book-0001-a")
    one = _freeze(stores)
    names = [n for n, _size in one.book_files]
    assert names == ["book-0001-a.parquet"] and all(size > 0 for _n, size in one.book_files)
    assert [n for n, _s in one.bar_files][-1] == f"webull-{DAY.isoformat()}.jsonl"
    assert len(one.bar_files) == 5
    assert _freeze(stores).digest == one.digest
    write_option_book(root, _quotes(range(10, 12)), name="book-0002-b")
    assert _freeze(stores).digest != one.digest
    assert one.record()["digest"] == one.digest and one.record()["book_files"]


def test_the_digest_was_called_a_hash_of_the_bytes_that_were_read(stores):
    # the digest is over file NAMES and SIZES: a file of the same size with other bytes has the
    # same digest, so the record must say what it covers instead of implying more (G7 review N1)
    root, _data = stores
    write_option_book(root, _quotes(range(1, 10)), name="book-0001-a")
    one = _freeze(stores)
    assert one.record()["digest_covers"] == "file names and sizes, not contents"
    path = _bar_file(stores)
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b"TSLA", b"TSLB", 1))          # one symbol changed, same size
    assert path.stat().st_size == len(raw) and path.read_bytes() != raw
    assert _freeze(stores).digest == one.digest


def test_a_day_with_no_session_was_frozen(stores):
    root, data = stores
    with pytest.raises(inputs.FrozenInputError, match="not a trading session"):
        inputs.freeze_session(book_root=root, data_dir=data, session=dt.date(2026, 11, 14))


def test_bar_versions_that_were_never_final_were_not_counted_as_missing(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 5)))
    frozen = _freeze(stores)
    assert frozen.counts["bar_versions_held_never_final"] == 0
    assert "bar_lines_torn" in frozen.counts


# ---------------------------------------------------------------------------- coverage
def _times(minutes):
    return [OPEN + dt.timedelta(minutes=m) for m in minutes]


def test_coverage_counted_the_whole_session_for_a_snapshot_a_minute():
    assert inputs.coverage(_times(range(390)), DAY, gap_s=180) == pytest.approx(1.0)


def test_coverage_did_not_count_the_minutes_of_an_outage():
    # no snapshot from minute 100 to 199: the snapshot of minute 99 still covers minutes 100 and
    # 101 (three minutes in all), so 98 of the 100 minutes of the outage are uncovered
    times = _times([*range(0, 100), *range(200, 390)])
    expected = (390 - 98) / 390
    assert inputs.coverage(times, DAY, gap_s=180) == pytest.approx(expected)


def test_coverage_of_overlapping_snapshots_was_counted_twice():
    assert inputs.coverage(_times([0, 0, 0, 1]), DAY, gap_s=180) == pytest.approx(4 / 390)


def test_coverage_of_nothing_was_something():
    assert inputs.coverage([], DAY, gap_s=180) == 0.0


def test_coverage_ran_past_the_close():
    assert inputs.coverage(_times([389]), DAY, gap_s=600) == pytest.approx(1 / 390)


def test_coverage_of_a_closed_day_was_a_share():
    with pytest.raises(ValueError, match="not a trading session"):
        inputs.coverage([], dt.date(2026, 11, 14), gap_s=180)
    with pytest.raises(ValueError, match="gap_s"):
        inputs.coverage([], DAY, gap_s=0)


def test_the_floor_of_a_judged_session_is_the_p14_share():
    assert inputs.COVERAGE_FLOOR == 0.90


def test_a_lot_with_no_printed_bid_was_fresh():
    last = OPEN + dt.timedelta(hours=6)
    assert inputs.lot_bid_is_fresh(None, last, threshold_s=300) is False
    assert inputs.lot_bid_is_fresh(last - dt.timedelta(seconds=300), last, threshold_s=300)
    assert not inputs.lot_bid_is_fresh(last - dt.timedelta(seconds=301), last, threshold_s=300)


# ------------------------------------------------------------------------------- clocks
def test_a_replay_started_while_the_files_were_being_compacted():
    for hh, mm, refused in ((5, 44, False), (5, 45, True), (6, 0, True), (6, 14, True),
                            (6, 15, False)):
        at = dt.datetime(2026, 11, 17, hh, mm, tzinfo=ET)
        assert (inputs.refuse_in_forbidden_hours(at) is not None) is refused, (hh, mm)
    with pytest.raises(ValueError, match="aware"):
        inputs.refuse_in_forbidden_hours(dt.datetime(2026, 11, 17, 6, 0))


def test_the_next_event_was_read_off_the_wrong_calendar():
    assert inputs.next_event_date(dt.datetime(2026, 10, 15, 12, 0, tzinfo=ET)) == dt.date(
        2026, 10, 21)
    assert inputs.next_event_date(dt.datetime(2026, 10, 21, 20, 0, tzinfo=ET)) == dt.date(
        2026, 10, 21)
    after = inputs.next_event_date(dt.datetime(2026, 11, 16, 10, 0, tzinfo=ET))
    assert after is None or after > dt.date(2026, 11, 16)
    with pytest.raises(ValueError, match="aware"):
        inputs.next_event_date(dt.datetime(2026, 10, 15, 12, 0))


def test_a_calendar_date_was_the_utc_date_at_nine_in_the_evening():
    at = dt.datetime(2026, 10, 21, 21, 34, tzinfo=ET)            # 01:34 UTC on the 22nd
    assert inputs.next_event_date(at) == dt.date(2026, 10, 21)


def test_expiry_was_settled_at_a_price_nobody_computed():
    assert inputs.settlement_close(right="C", strike=395.0, spot=400.0) == 5.0
    assert inputs.settlement_close(right="C", strike=395.0, spot=390.0) == 0.0
    assert inputs.settlement_close(right="P", strike=395.0, spot=390.0) == 5.0
    assert inputs.settlement_close(right="P", strike=395.0, spot=400.0) == 0.0
    for bad in (float("nan"), 0.0, -1.0):
        with pytest.raises(ValueError, match="spot"):
            inputs.settlement_close(right="C", strike=395.0, spot=bad)
    with pytest.raises(ValueError, match="right"):
        inputs.settlement_close(right="X", strike=395.0, spot=400.0)


def test_a_live_calendar_event_at_ten_at_night_was_dated_by_its_utc_day(monkeypatch):
    from tbot.data.events import ScheduledEvent
    late = ScheduledEvent(name="test report", when=dt.datetime(2026, 12, 1, 22, 0, tzinfo=ET),
                          kind="earnings", source="a test row")           # 03:00 UTC on the 2nd
    monkeypatch.setattr(inputs, "TSLA_SCHEDULE", [late])
    monkeypatch.setattr(inputs, "EVENTS", ())
    assert inputs.next_event_date(dt.datetime(2026, 12, 1, 12, 0, tzinfo=ET)) == dt.date(
        2026, 12, 1)
    assert inputs.next_event_date(dt.datetime(2026, 12, 2, 12, 0, tzinfo=ET)) is None


def test_a_session_whose_bars_were_final_late_was_called_point_in_time(tmp_path):
    root, data = tmp_path / "parquet", tmp_path / "data"
    write_bars(data, {d: minute_bars(d, seed=i + 1) for i, d in enumerate(SESSIONS[:-1])})
    write_bars(data, {DAY: minute_bars(DAY, seed=9)}, lag_s=20 * 3600.0)       # final a day late
    write_option_book(root, _quotes(range(1, 10)))
    late = inputs.freeze_session(book_root=root, data_dir=data, session=DAY)
    assert late.notes and "NOT POINT-IN-TIME" in late.notes[0] and "20 hours" in late.notes[0]
    assert late.counts["bar_final_lag_max_s"] > inputs.LATE_BARS_S
    assert late.record()["notes"] == list(late.notes)
    far = dt.datetime(2099, 1, 1, tzinfo=dt.UTC)
    assert len([b for b in late.tape.one_minute_at(far)
                if b.ts.astimezone(ET).date() == DAY]) == 390     # read at their real final time


@pytest.mark.parametrize("content", [b"", b"this is not a bar record\n"])
def test_an_empty_own_bar_file_was_judged_as_a_day_with_no_signal(stores, content):
    # a file that exists but holds no bar of the session is a day with NO bars; frozen, it was
    # replayed and judged as a day on which no rule saw a signal
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    _bar_file(stores).write_bytes(content)
    with pytest.raises(inputs.FrozenInputError, match="no one-minute bar of its own"):
        _freeze(stores)


def test_an_own_bar_file_of_versions_never_made_final_was_judged_as_a_day_with_no_signal(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    path = _bar_file(stores)
    kept = [line for line in path.read_text().splitlines() if '"kind": "final"' not in line
            and '"kind":"final"' not in line]
    assert 0 < len(kept) < len(path.read_text().splitlines())       # the finals were removed
    path.write_text("\n".join(kept) + "\n")
    with pytest.raises(inputs.FrozenInputError, match="no one-minute bar of its own"):
        _freeze(stores)


def test_the_late_session_label_was_only_in_the_notes(tmp_path):
    root, data = tmp_path / "parquet", tmp_path / "data"
    write_bars(data, {d: minute_bars(d, seed=i + 1) for i, d in enumerate(SESSIONS[:-1])})
    write_bars(data, {DAY: minute_bars(DAY, seed=9)}, lag_s=20 * 3600.0)
    write_option_book(root, _quotes(range(1, 10)))
    late = inputs.freeze_session(book_root=root, data_dir=data, session=DAY)
    assert late.not_point_in_time is True and late.record()["not_point_in_time"] is True


def test_a_normal_session_was_labelled_not_point_in_time(stores):
    root, _ = stores
    write_option_book(root, _quotes(range(1, 10)))
    frozen = _freeze(stores)
    assert frozen.notes == () and frozen.counts["bar_final_lag_max_s"] < 120
    assert frozen.not_point_in_time is False and frozen.counts["own_day_bars"] == 390


def test_a_bar_tape_lag_was_measured_from_the_wrong_end_of_the_minute(stores):
    root, _data = stores
    write_option_book(root, _quotes(range(1, 10)))
    median, largest = _freeze(stores).tape.final_lag_s(DAY)
    assert median == pytest.approx(25.0) and largest == pytest.approx(25.0)
    assert _freeze(stores).tape.final_lag_s(dt.date(2026, 1, 5)) == (None, None)
