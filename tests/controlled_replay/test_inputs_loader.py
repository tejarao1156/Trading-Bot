"""CR-6: the real-data loader (`inputs.load_session` and its parts), on a
miniature session built in the REAL stores' shapes (`_session_fixture.py`).

Every test is named after the mistake it guards. Checkpoint 1b F3 is the mistake
behind all of them: "the replay tool cannot read real data ... it has only ever run
on made-up test data". Made-up data has the shape its author imagined, so each of
these fixtures is copied from a real line, a real DDL or a real parquet schema.

Mutation proof: each test was run with its defect reinstated and confirmed to fail
(the record is in the commit message).
"""

from __future__ import annotations

import ast
import contextlib
import datetime as dt
import socket
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from research.controlled_replay import inputs as m
from research.controlled_replay import report, validate
from tests.controlled_replay import _session_fixture as fx

ET = ZoneInfo("America/New_York")
UTC = dt.UTC
DAY = fx.DAY
ROOT = Path(__file__).resolve().parents[2]


def _load(s: fx.MiniSession, **kw):
    return m.load_session(
        DAY, book_root=s.book_root, ledger_copy=s.ledger, log_path=s.log, **kw
    )


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    s = fx.build_session(tmp_path_factory.mktemp("baseline"))
    return s, _load(s)


# ---------------------------------------------------------------------------
# the log, in the real line format
# ---------------------------------------------------------------------------


def _line(raw: str) -> m.LogLine:
    return m.LogLine(at=dt.datetime(2026, 9, 25, 10, 0, 51, tzinfo=ET), raw=raw)


def test_the_summary_parser_only_understood_the_synthetic_format():
    """The synthetic fixtures said `level=L4 ...`; the real bot writes
    `L3  news 516/321  chain 5142  cand 0  errors 3` -- no `level` word. The old
    pattern matched none of the 388 real lines of a session."""
    reading = m.parse_summary_line(_line("L3  news 516/321  chain 5142  cand 0  errors 3"))
    assert reading is not None
    assert (reading.level, reading.news_seen, reading.news_total) == ("L3", 516, 321)
    assert (reading.chain, reading.cand, reading.errors) == (5142, 0, 3)
    assert reading.has_orders is False and reading.orders == 0 and reading.exits == 0


def test_the_summary_tail_counters_were_dropped():
    reading = m.parse_summary_line(
        _line("L3  news 516/325  chain 5142  cand 1  ORDERS 1 @webull  errors 2")
    )
    assert reading is not None
    assert reading.has_orders is True and reading.orders == 1 and reading.errors == 2
    exits = m.parse_summary_line(_line("L3  news 516/321  chain 5142  cand 0  EXITS 1  errors 3"))
    assert exits is not None and exits.exits == 1 and exits.has_orders is False


def test_a_market_closed_line_was_read_as_a_cycle_summary():
    assert m.parse_summary_line(_line("L0: market closed")) is None


REAL_SPOT_LINES = {
    "both": "spot: stockanalysis $372.30, pyth $372.33 +/-$0.1137 (agree to $0.03)",
    "sa_only": "spot: stockanalysis $362.80 (uncorroborated, one source)",
    "pyth_first": "spot: pyth $360.37 +/-$0.0700, stockanalysis $360.10 (agree to $0.27)",
    "pyth_only": "spot: pyth $360.37 +/-$0.0700 (uncorroborated, one source)",
    "none": "spot: no live spot from any source",
}


def test_the_spot_parser_dropped_every_line_without_a_pyth_reading():
    """The old pattern required `stockanalysis $X, pyth $Y +/-$Z` in that order: it
    matched only one of the four shapes the real log has, and lost the ~55% of
    prints (`stockanalysis $X (uncorroborated, one source)`) that carry no Pyth."""
    parsed = {k: m.parse_spot_line(_line(v)) for k, v in REAL_SPOT_LINES.items()}
    assert parsed["both"].price == 372.30
    assert parsed["sa_only"].price == 362.80
    assert parsed["pyth_first"].price == 360.10


def test_a_pyth_price_was_read_as_a_stockanalysis_price():
    """Never mix sources inside one series: a pyth-only line has no stockanalysis
    print, so it yields none. Its Pyth price is kept, but as a Pyth reading."""
    assert m.parse_spot_line(_line(REAL_SPOT_LINES["pyth_only"])) is None
    assert m.parse_spot_line(_line(REAL_SPOT_LINES["none"])) is None
    py = m.parse_pyth_line(_line(REAL_SPOT_LINES["pyth_only"]))
    assert py is not None and (py.price, py.confidence) == (360.37, 0.07)
    assert m.parse_pyth_line(_line(REAL_SPOT_LINES["pyth_first"])).price == 360.37
    assert m.parse_pyth_line(_line(REAL_SPOT_LINES["sa_only"])) is None


def test_a_dated_log_line_was_dropped_as_unresolvable(baseline):
    """`assign_log_dates` knew only bare `HH:MM:SS` lines; the real log's recent
    era is `YYYY-MM-DD HH:MM:SS ET LEVEL msg`, and every such line came back
    `at=None`. Every fixture line is in the real, dated shape."""
    s, _ = baseline
    parsed = m.parse_session_log(s.log, DAY)
    assert len(parsed.summaries) == fx.N_CYCLES
    assert parsed.counts["lines_in_session"] == len(s.log.read_text().splitlines())


def test_undated_log_lines_were_guessed_into_a_session(tmp_path):
    """The bot's old era wrote `HH:MM:SS INFO ...` with no date. Such a line is not
    placed in the session by guessing: it is not read at all."""
    s = fx.build_session(
        tmp_path,
        extra_log_lines=[
            "09:45:00 INFO    spot: stockanalysis $999.00 (uncorroborated, one source)",
            "09:45:00 ET INFO    spot: stockanalysis $999.00 (uncorroborated, one source)",
        ],
    )
    session = _load(s)
    assert all(r.price != 999.0 for r in session.spot)


def test_a_summary_was_stamped_with_the_log_write_time_not_the_cycle_time(baseline):
    """The summary is written ~9 s after its cycle began. V1/V2 pair replayed
    cycles with logged readings by stamp, so the reading must carry the CYCLE's
    stamp (the `HH:MM:SS` inside the line), never the write time."""
    _, session = baseline
    assert session.summaries[0].at == fx.cycle_clock(0)
    assert session.summaries[0].at != fx.cycle_clock(0).replace(microsecond=0) + dt.timedelta(
        seconds=9
    )


def test_a_logged_reading_could_not_be_paired_with_its_replayed_cycle(baseline):
    """The log has second precision, the engine's cycle stamp microseconds. Unless
    a logged reading is snapped to the microsecond stamp it names (§3.1), it is
    never equal to a replayed record's `at`, and V1, V2 and V7 compare nothing."""
    _, session = baseline
    stamps = set(session.cycle_stamps)
    assert {r.at for r in session.summaries} <= stamps
    assert len(session.summaries) == fx.N_CYCLES == len(stamps)
    records = [
        report.RTHCycleRecord(
            at=r.at, segment_sha="x", level=r.level, acting_level=r.level, market_open=True,
            news_items=0, clusters=0, chain_contracts=r.chain, candidates=r.cand,
        )
        for r in session.summaries
    ]
    tolerances = validate.load_tolerances(
        ROOT / "research" / "controlled_replay" / "tolerances.json"
    )
    v1 = validate.check_v1_level_match(records, session.summaries, tolerances=tolerances)
    assert v1.measured["total"] == fx.N_CYCLES and v1.passed


def test_a_cycle_written_after_midnight_was_dated_a_day_late():
    log_at = dt.datetime(2026, 9, 26, 0, 0, 3, tzinfo=ET)
    stamp = m._cycle_datetime(log_at, "23:59:58", ET)
    assert stamp == dt.datetime(2026, 9, 25, 23, 59, 58, tzinfo=ET)
    assert m._cycle_datetime(log_at, "00:00:01", ET) == dt.datetime(2026, 9, 26, 0, 0, 1, tzinfo=ET)


@pytest.mark.parametrize("spot_offset_s", [0, 1])
def test_the_replay_served_a_quote_fresher_than_live_saw_from_the_real_log(tmp_path, spot_offset_s):
    """Each cycle's own print is attached to that cycle, so the cycle sees ITS price
    -- and a stamp one second earlier sees the previous cycle's, never the next.
    The real log writes the print in the cycle stamp's own second (offset 0, the
    commonest case) or one second after it (offset 1); both must hold."""
    session = _load(fx.build_session(tmp_path, spot_offset_s=spot_offset_s))
    k = 7
    own = session.quote_at(fx.cycle_clock(k))
    assert own is not None and own.price == pytest.approx(370.0 + (k % 50) / 100)
    assert own.fetched_at == fx.cycle_clock(k) and own.tier == "logged"
    earlier = session.quote_at(fx.cycle_clock(k) - dt.timedelta(seconds=1))
    assert earlier.price == pytest.approx(370.0 + ((k - 1) % 50) / 100)
    assert session.provenance["log"]["unattached_in_window"] == 0


def test_a_spot_print_from_between_cycles_was_attached_to_one(tmp_path):
    """A print logged 30 s after a cycle's summary belongs to no cycle: it is
    counted, kept at its own write time, and never attached to a neighbour. The
    edge is pinned too: one written 3 s after the summary (the grace is 2 s) is
    equally nobody's."""
    stray = f"{DAY.isoformat()} 09:36:00 ET INFO    spot: stockanalysis $111.11 (uncorroborated, one source)"
    # cycle 9 = 09:39:30, its summary written 09:39:39: 09:39:42 is 3 s after it
    edge = f"{DAY.isoformat()} 09:39:42 ET INFO    spot: stockanalysis $222.22 (uncorroborated, one source)"
    session = _load(fx.build_session(tmp_path, extra_log_lines=[stray, edge]))
    assert session.provenance["log"]["unattached_in_window"] == 2
    at5 = session.quote_at(fx.cycle_clock(5))  # cycle 5 = 09:35:30
    assert at5.price == pytest.approx(370.0 + 5 / 100)
    late = session.quote_at(fx.cycle_clock(6) - dt.timedelta(seconds=0.5))
    assert late.price == 111.11  # visible only from its own write time (09:36:00)
    at9 = session.quote_at(fx.cycle_clock(9))
    assert at9.price == pytest.approx(370.0 + 9 / 100)  # not the 3-s-late print
    assert session.quote_at(dt.datetime(2026, 9, 25, 9, 39, 42, tzinfo=ET)).price == 222.22


def test_a_spot_print_in_its_cycles_own_second_was_attached_to_the_cycle_before(tmp_path):
    """The commonest real case: the print is logged in the SAME whole second as the
    cycle's stamp (the summary says `09:31:30`, the spot line was written
    `09:31:30`). `bisect_left` reads that as "before this cycle" and hands the print
    to the previous one -- whose summary was written 50 s earlier -- so it falls
    outside the grace and every print in the session is called unattached."""
    s = fx.build_session(tmp_path, spot_offset_s=0)
    session = _load(s)
    parsed = m.parse_session_log(s.log, DAY)
    assert parsed.unattached == () and parsed.counts["unattached_lines"] == 0
    assert session.provenance["log"]["unattached_in_window"] == 0
    assert len(parsed.spot) == fx.N_CYCLES
    k = 7  # cycle 7 = 09:37:30.4; its print is logged at 09:37:30
    own = next(r for r in parsed.spot if r.logged_at == dt.datetime(2026, 9, 25, 9, 37, 30, tzinfo=ET))
    assert own.at == fx.cycle_clock(k).replace(microsecond=0)  # its OWN cycle, not cycle 6
    assert session.quote_at(fx.cycle_clock(k)).price == pytest.approx(370.0 + k / 100)


def test_a_line_logged_after_its_summary_was_left_unattached_by_a_zero_grace(tmp_path):
    """The grace exists for the drive warning, written in the summary's own second
    or just after. It is exactly two seconds: a line two seconds after the summary
    still belongs to its cycle, one written three seconds after does not (it is
    kept at its own write time and counted, never handed to a neighbour)."""

    def drive(at: str, pct: float) -> str:
        return (
            f"{DAY.isoformat()} {at} ET WARNING cycle error: opening drive {pct:+.2f}% from the "
            f"open: {pct:+.2f}% from the 384.21 open"
        )

    # cycle 20 = 09:50:30 (summary written 09:50:39); cycle 40 = 10:10:30 (10:10:39)
    session = _load(
        fx.build_session(
            tmp_path, extra_log_lines=[drive("09:50:41", -1.11), drive("10:10:42", -2.22)]
        )
    )
    by_at = {d.at: d.pct_from_open for d in session.drive}
    assert by_at[fx.cycle_clock(20)] == -1.11  # +2 s: still cycle 20's
    stray = dt.datetime(2026, 9, 25, 10, 10, 42, tzinfo=ET)
    assert by_at[stray] == -2.22  # +3 s: nobody's; kept at its own write time
    assert fx.cycle_clock(40) not in by_at
    assert session.provenance["log"]["unattached_in_window"] == 1


def test_a_drive_reading_was_attached_to_the_wrong_cycle(tmp_path):
    s = fx.build_session(tmp_path, drive_pct={20: -3.45, 21: -2.10})
    session = _load(s)
    by_at = {d.at: d.pct_from_open for d in session.drive}
    assert by_at == {fx.cycle_clock(20): -3.45, fx.cycle_clock(21): -2.10}


def test_a_slow_ingest_duration_was_only_read_from_one_of_its_two_spellings(tmp_path):
    """The log says `the chain took 26.0s against a 15s ingest budget`; the ledger's
    INGEST_SLOW row says `ingest over budget: 15.6s against 15s`. Both count."""
    log_line = (
        f"{DAY.isoformat()} 10:00:39 ET WARNING cycle error: ingest over budget: the chain "
        "took 26.0s against a 15s ingest budget, so news was not polled this cycle"
    )

    def hook(conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO rejection (as_of, rule_code, detail, recorded_at) VALUES (?, 'INGEST_SLOW', "
            "'ingest over budget: 15.6s against 15s', ?)",
            (fx.iso(fx.cycle_clock(200)), fx.iso(fx.cycle_clock(200))),
        )

    # cycle 30 = 10:00:30; its summary is written at 10:00:39
    session = _load(fx.build_session(tmp_path, extra_log_lines=[log_line], ledger_hook=hook))
    seconds = sorted(d.seconds for d in session.ingest_durations)
    assert seconds == [15.6, 26.0]
    assert {d.at for d in session.ingest_durations} <= set(session.cycle_stamps)


# ---------------------------------------------------------------------------
# the option book
# ---------------------------------------------------------------------------


def test_a_snapshot_was_served_before_its_ingest_ts_from_the_real_book(baseline):
    _, session = baseline
    at = fx.cycle_clock(3)
    just_before = session.book_at(at - dt.timedelta(microseconds=1))
    assert just_before.served.ingest_ts == fx.cycle_clock(2)
    exactly = session.book_at(at)
    assert exactly.served.ingest_ts == at


def test_the_served_book_lost_its_recorded_data_age(baseline):
    _, session = baseline
    served = session.book_at(fx.cycle_clock(10)).served
    assert served.data_age_s == 910.5 and served.assumed_delay_s == 900.0
    assert served.snapshot_ts == fx.cycle_clock(10).astimezone(UTC) - dt.timedelta(seconds=910)
    assert served.tier == "recorded_delayed"
    assert served.fields["quotes"].num_rows == 2


def test_a_measured_age_chain_was_labelled_delayed(tmp_path):
    """A Webull chain has a measured age and NO assumed delay (null). It is neither
    delayed nor given an invented delay of zero."""

    def hook(rows):
        for r in rows:
            r.update(
                source="webull_chain", age_is_measured=True, assumed_delay_s=None,
                data_age_s=4.2, publisher_stamped=True, underlying_realtime=True,
                snapshot_key=str(r["snapshot_key"]).replace("cboe_delayed@", "webull_chain@"),
            )

    session = _load(fx.build_session(tmp_path, book_rows_hook=hook))
    served = session.book_at(fx.cycle_clock(10)).served
    assert served.assumed_delay_s is None and served.data_age_s == 4.2
    assert served.tier == "recorded" and served.source == "webull_chain"
    assert session.provenance["book"]["mixed_sources"] is False


def test_two_sources_in_one_session_were_labelled_a_single_tier(tmp_path):
    def hook(rows):
        for r in rows[100:120]:
            r.update(
                source="webull_chain", age_is_measured=True, assumed_delay_s=None, data_age_s=4.0,
                snapshot_key=str(r["snapshot_key"]).replace("cboe_delayed@", "webull_chain@"),
            )

    session = _load(fx.build_session(tmp_path, book_rows_hook=hook))
    book = session.provenance["book"]
    assert book["mixed_sources"] is True
    assert set(book["sources"]) == {"cboe_delayed", "webull_chain"}
    assert set(book["tier_by_snapshot"]) == {"recorded_delayed", "recorded"}


def test_an_absent_bid_size_was_loaded_as_zero(tmp_path):
    """Unknown is not zero: a size the vendor never published stays null all the
    way into the served quotes."""

    def hook(rows):
        for r in rows[:2]:
            r.update(bid_size=None, ask_size=None)

    session = _load(fx.build_session(tmp_path, book_rows_hook=hook))
    quotes = session.book_at(fx.cycle_clock(0)).served.fields["quotes"]
    assert quotes.column("bid_size").to_pylist() == [None, None]
    assert quotes.column("ask_size").to_pylist() == [None, None]
    other = session.book_at(fx.cycle_clock(1)).served.fields["quotes"]
    assert other.column("bid_size").to_pylist() == [10.0, 10.0]


def test_a_duplicate_book_copy_outvoted_the_newer_recording(tmp_path):
    """Compaction writes the merged book before it deletes the parts, so the same
    (key, contract) can sit in two files. The store's own rule keeps the newest
    `recorded_at` -- not whichever file is read last or first."""
    ingest = fx.cycle_clock(0).astimezone(UTC)
    key = "cboe_delayed@k"
    newer = fx.book_row(key=key, occ="TSLA260930C00370000", ingest=ingest, bid=2.0,
                        recorded_at=ingest + dt.timedelta(seconds=30))
    older = fx.book_row(key=key, occ="TSLA260930C00370000", ingest=ingest, bid=1.0,
                        recorded_at=ingest + dt.timedelta(seconds=5))
    fx.write_book(tmp_path, [newer], name="book-0001-a.parquet")
    fx.write_book(tmp_path, [older], name="part-cboe-b.parquet")
    load = m.load_book_rows(tmp_path, DAY)
    assert len(load.rows) == 1
    assert load.rows[0].fields["quotes"].column("bid").to_pylist() == [2.0]
    # and the other way round (the older copy in the file read first)
    other = tmp_path / "other"
    fx.write_book(other, [older], name="book-0001-a.parquet")
    fx.write_book(other, [newer], name="part-cboe-b.parquet")
    assert m.load_book_rows(other, DAY).rows[0].fields["quotes"].column("bid").to_pylist() == [2.0]


def test_two_sources_were_blended_into_one_loaded_snapshot(tmp_path):
    ingest = fx.cycle_clock(0).astimezone(UTC)
    rows = [
        fx.book_row(key="k", occ="TSLA260930C00370000", ingest=ingest, source="cboe_delayed"),
        fx.book_row(key="k", occ="TSLA260930C00375000", ingest=ingest, source="nasdaq_chain"),
    ]
    fx.write_book(tmp_path, rows)
    load = m.load_book_rows(tmp_path, DAY)
    assert sorted(r.source for r in load.rows) == ["cboe_delayed", "nasdaq_chain"]
    assert all(r.fields["n_quotes"] == 1 for r in load.rows)
    assert m.serve_book_at(load.rows, fx.cycle_clock(1)).served is None


def test_an_unreadable_book_file_was_skipped_silently(tmp_path):
    fx.write_book(tmp_path, [fx.book_row(key="k", occ="O", ingest=fx.cycle_clock(0).astimezone(UTC))])
    (tmp_path / "option_book" / f"date={DAY.isoformat()}" / "part-bad.parquet").write_bytes(b"nope")
    with pytest.raises(m.SessionRecordingGap) as caught:
        m.load_book_rows(tmp_path, DAY)
    assert caught.value.gaps[0].kind == "book_file_unreadable"


def test_a_missing_book_partition_was_loaded_as_an_empty_session(tmp_path):
    with pytest.raises(m.SessionRecordingGap) as caught:
        m.load_book_rows(tmp_path, DAY)
    assert caught.value.gaps[0].kind == "book_partition_missing"


def test_a_snapshot_with_no_recorded_age_was_served_with_an_invented_one(tmp_path):
    ingest = fx.cycle_clock(0).astimezone(UTC)
    fx.write_book(tmp_path, [fx.book_row(key="k", occ="O", ingest=ingest, data_age_s=None)])
    load = m.load_book_rows(tmp_path, DAY)
    assert load.rows == ()
    assert load.unservable[0][:2] == ("k", "no_single_data_age_s")


def test_a_snapshot_with_no_recorded_age_was_dropped_from_a_session_that_loaded(tmp_path):
    """`load_book_rows` reports the snapshot it cannot serve; `load_session` is what
    must act on it. A snapshot read DURING the session that has no recorded age is a
    hole in the book, so the session is refused (`book_snapshot_unservable`), not
    loaded without it. One read outside the session (a 9/28 read filed under 9/25)
    could never have been served to it and does not refuse it; one with no ingest
    stamp at all cannot be shown to be outside it, and does."""
    inside = fx.cycle_clock(50).astimezone(UTC) + dt.timedelta(seconds=4)

    def no_age(rows):
        rows.append(fx.book_row(key="k-noage", occ="TSLA260930C00370000", ingest=inside,
                                data_age_s=None))

    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path / "inside", book_rows_hook=no_age))
    gap = next(g for g in caught.value.gaps if g.kind == "book_snapshot_unservable")
    assert "k-noage" in gap.detail and "no_single_data_age_s" in gap.detail

    def after_the_session(rows):
        late = dt.datetime(2026, 9, 28, 8, 53, tzinfo=UTC)
        rows.append(fx.book_row(key="k-late", occ="TSLA260930C00370000", ingest=late,
                                data_age_s=None))

    session = _load(fx.build_session(tmp_path / "outside", book_rows_hook=after_the_session))
    assert len(session.cycle_stamps) == fx.N_CYCLES

    def no_stamp(rows):
        rows.append(fx.book_row(key="k-nostamp", occ="TSLA260930C00370000", ingest=inside,
                                ingest_ts=None))

    with pytest.raises(m.SessionRecordingGap) as unstamped:
        _load(fx.build_session(tmp_path / "unstamped", book_rows_hook=no_stamp))
    assert any(g.kind == "book_snapshot_unservable" and "no_ingest_ts" in g.detail
               for g in unstamped.value.gaps)


def test_a_book_read_after_the_session_was_served_during_it(tmp_path):
    """The 9/25 partition holds a Webull key ingested on 9/28. It is invisible to
    every 9/25 cycle -- and not counted among the session's sources."""

    def hook(rows):
        late = dt.datetime(2026, 9, 28, 8, 53, tzinfo=UTC)
        rows.append(fx.book_row(key="webull_chain@late", occ="TSLA260930C00370000", ingest=late,
                                source="webull_chain", data_age_s=219236.0, assumed_delay_s=None,
                                age_is_measured=True))

    session = _load(fx.build_session(tmp_path, book_rows_hook=hook))
    assert all(r.key != "webull_chain@late" for cycle in session.cycle_stamps
               for r in [session.book_at(cycle).served] if r)
    assert session.provenance["book"]["sources"] == {"cboe_delayed": fx.N_CYCLES}
    assert session.provenance["book"]["mixed_sources"] is False


def test_the_strict_visibility_rule_hid_a_book_the_cycle_had(tmp_path):
    """The Webull chain is read ~6 s AFTER its cycle's stamp. Under the strict rule
    the first cycle of the day has no book at all -- though its log line reports a
    chain -- and the session is refused; the refusal says why and what would serve
    it, instead of calling a recorded book missing."""
    s = fx.build_session(tmp_path, book_lag_s=6.0)
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(s)
    gap = next(g for g in caught.value.gaps if g.kind == "book_missing")
    assert "6.0s after" in gap.detail and "ingesting_cycle" in gap.detail


def test_the_webull_book_was_served_a_cycle_late(tmp_path):
    """Opt-in `ingesting_cycle`: the read made during cycle N is served TO cycle N
    (that is what live used), `ingest_ts` stays exactly as recorded, and the cycle
    before it still cannot see it."""
    s = fx.build_session(tmp_path, book_lag_s=6.0)
    session = _load(s, book_visibility="ingesting_cycle")
    served = session.book_at(fx.cycle_clock(10)).served
    assert served.ingest_ts == fx.cycle_clock(10) + dt.timedelta(seconds=6)
    assert served.visible_from == fx.cycle_clock(10)
    before = session.book_at(fx.cycle_clock(10) - dt.timedelta(microseconds=1)).served
    assert before.visible_from == fx.cycle_clock(9)
    assert session.book_at(fx.cycle_clock(0)).served is not None  # the first cycle has its book
    assert session.provenance["book"]["visibility"] == "ingesting_cycle"
    assert session.provenance["book"]["reads_moved_to_their_cycle"] == fx.N_CYCLES


def test_a_read_between_cycles_was_attributed_to_the_earlier_cycle():
    """A read more than a cycle after the newest stamp before it happened between
    cycles: it is visible only from its own `ingest_ts`, never back-dated."""
    stamp = fx.cycle_clock(0)

    def row(seconds: float) -> m.BookRow:
        return m.BookRow(
            key=f"k{seconds}", source="webull_chain", ingest_ts=stamp + dt.timedelta(seconds=seconds),
            data_age_s=4.0, assumed_delay_s=None, snapshot_ts=stamp,
        )

    rows, moved = m._rebase_to_ingesting_cycle(
        [row(6), row(60), row(75), row(0)], [stamp], within=dt.timedelta(seconds=60)
    )
    by_key = {r.key: r for r in rows}
    assert by_key["k6"].visible_from == stamp and by_key["k60"].visible_from == stamp
    assert by_key["k75"].visible_from is None  # 75 s after the only stamp: between cycles
    assert by_key["k0"].visible_from is None  # exactly on the stamp: already visible
    assert moved == 2


def test_a_read_in_a_hole_between_cycles_was_served_to_the_cycle_before_the_hole(tmp_path):
    """In a real session the cadence is 60 s, so a read is almost never further than
    a cycle from the stamp before it -- except inside a hole the tolerance allows
    (here cycles 100 and 101 are missing). A read 90 s after cycle 99 happened
    between cycles: opt-in `ingesting_cycle` must not move it back to cycle 99, or a
    quote taken after 99 is served to a moment before it."""
    hole_read = fx.cycle_clock(99).astimezone(UTC) + dt.timedelta(seconds=90)

    def extra(rows):
        rows.append(fx.book_row(key="k-in-the-hole", occ="TSLA260930C00370000", ingest=hole_read))

    s = fx.build_session(tmp_path, book_lag_s=6.0, skip_cycles=[100, 101], book_rows_hook=extra)
    session = _load(s, book_visibility="ingesting_cycle")
    (row,) = [r for r in session.book if r.key == "k-in-the-hole"]
    assert row.visible_from is None  # visible only from its own ingest_ts
    at99 = fx.cycle_clock(99)
    assert session.book_at(at99 + dt.timedelta(seconds=89)).served.key != "k-in-the-hole"
    assert session.book_at(at99 + dt.timedelta(seconds=91)).served.key == "k-in-the-hole"
    # every ordinary read was still moved to the cycle that made it
    assert session.provenance["book"]["reads_moved_to_their_cycle"] == fx.N_CYCLES - 2


def test_the_strict_rule_is_still_the_default_and_exact_for_the_cboe_book(tmp_path):
    session = _load(fx.build_session(tmp_path))
    assert session.provenance["book"]["visibility"] == "ingest_ts"
    assert session.provenance["book"]["reads_moved_to_their_cycle"] == 0
    assert all(r.visible_from is None for r in session.book)
    with pytest.raises(ValueError, match="book_visibility"):
        _load(fx.build_session(tmp_path / "again"), book_visibility="whenever")


# ---------------------------------------------------------------------------
# gaps: refuse, never guess
# ---------------------------------------------------------------------------


def test_a_recording_gap_was_filled_by_guessing(tmp_path):
    """Five cycles missing from every store: a six-minute hole. The loader refuses;
    it does not carry the last book forward or invent the missing cycles."""
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path, skip_cycles=range(100, 105)))
    gap = next(g for g in caught.value.gaps if g.kind == "cycle_stamps")
    assert gap.seconds == pytest.approx(360.0)


def test_a_gap_of_exactly_three_cycles_was_refused(tmp_path):
    """The design's tolerance is 3 x the cycle: exactly three is inside it, one
    second more is not."""
    _load(fx.build_session(tmp_path / "in", skip_cycles=[100, 101]))  # 180 s: accepted
    with pytest.raises(m.SessionRecordingGap):
        _load(fx.build_session(tmp_path / "out", skip_cycles=[100, 101, 102]))  # 240 s


def test_a_recording_that_opened_late_was_accepted_as_the_whole_session(tmp_path):
    """The hole at the OPEN edge: the first cycle is at 09:30:30, so skipping cycles
    0 and 1 leaves 150 s between the bell and the first record -- inside the
    tolerance -- and skipping 0, 1 and 2 leaves 210 s, which is not. A gap check
    that only looks between two recorded cycles never sees the session start
    late."""
    _load(fx.build_session(tmp_path / "in", skip_cycles=[0, 1]))
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path / "out", skip_cycles=[0, 1, 2]))
    gap = next(g for g in caught.value.gaps if g.kind == "cycle_stamps")
    assert gap.start == dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET)
    assert gap.seconds == pytest.approx(210.4)


def test_a_recording_that_stopped_early_was_accepted_as_the_whole_session(tmp_path):
    """The same at the CLOSE edge: the last cycle is at 15:59:30, so skipping the
    last two leaves 149.6 s to the bell and skipping the last three leaves 209.6 s."""
    n = fx.N_CYCLES
    _load(fx.build_session(tmp_path / "in", skip_cycles=[n - 2, n - 1]))
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path / "out", skip_cycles=[n - 3, n - 2, n - 1]))
    gap = next(g for g in caught.value.gaps if g.kind == "cycle_stamps")
    assert gap.end == dt.datetime(2026, 9, 25, 16, 0, tzinfo=ET)
    assert gap.seconds == pytest.approx(209.6)


def test_a_session_whose_log_gave_no_summaries_loaded_with_the_book_check_off(tmp_path):
    """The book-gap check is driven by the log's per-cycle `chain N`. With NO
    summary line readable (an era whose log lines carry no date, a rotated log)
    every cycle was skipped by that check, so a session with a 40-minute hole in
    its book loaded, and `book_at` served a 21-minute-old key as current. It is
    refused, and the refusal says the log is why."""
    hole = range(100, 140)
    s = fx.build_session(tmp_path / "hole", no_summary_for=range(fx.N_CYCLES), no_book_for=hole)
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(s)
    kinds = {g.kind for g in caught.value.gaps}
    assert "log_summary_missing" in kinds
    first = next(g for g in caught.value.gaps if g.kind == "log_summary_missing")
    assert "log summary" in first.detail
    # ... and the same hole WITH its summaries is what the book check refuses
    with pytest.raises(m.SessionRecordingGap) as with_log:
        _load(fx.build_session(tmp_path / "logged", no_book_for=hole))
    logged_kinds = {g.kind for g in with_log.value.gaps}
    assert "book_stale" in logged_kinds and "log_summary_missing" not in logged_kinds
    # a clean book but still no summaries: the check cannot run, so it is refused too
    with pytest.raises(m.SessionRecordingGap) as clean:
        _load(fx.build_session(tmp_path / "clean", no_summary_for=range(fx.N_CYCLES)))
    assert [g.kind for g in clean.value.gaps] == ["log_summary_missing"]


def test_a_stretch_of_cycles_with_no_summary_was_checked_by_nothing(tmp_path):
    """The summaries may be missing for a few cycles (tolerance 3 x the cycle, the
    same as every other hole), never for longer -- in the middle or at either end."""
    _load(fx.build_session(tmp_path / "mid_in", no_summary_for=[100, 101]))  # 180 s
    with pytest.raises(m.SessionRecordingGap) as mid:
        _load(fx.build_session(tmp_path / "mid_out", no_summary_for=[100, 101, 102]))  # 240 s
    assert [g.kind for g in mid.value.gaps] == ["log_summary_missing"]
    assert mid.value.gaps[0].seconds == pytest.approx(240.0)
    _load(fx.build_session(tmp_path / "open_in", no_summary_for=[0, 1]))  # 150 s from the bell
    with pytest.raises(m.SessionRecordingGap) as opened:
        _load(fx.build_session(tmp_path / "open_out", no_summary_for=[0, 1, 2]))
    assert opened.value.gaps[0].start == dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET)
    n = fx.N_CYCLES
    _load(fx.build_session(tmp_path / "close_in", no_summary_for=[n - 2, n - 1]))
    with pytest.raises(m.SessionRecordingGap) as closed:
        _load(fx.build_session(tmp_path / "close_out", no_summary_for=[n - 3, n - 2, n - 1]))
    assert closed.value.gaps[0].end == dt.datetime(2026, 9, 25, 16, 0, tzinfo=ET)


def test_the_gap_tolerance_was_hard_coded(tmp_path):
    s = fx.build_session(tmp_path, skip_cycles=range(100, 105))
    tolerant = m.SessionTolerances(cycle_seconds=60.0, gap_multiple=10.0)
    assert _load(s, tolerances=tolerant).tolerances.max_gap_s == 600.0
    with pytest.raises(ValueError):
        m.SessionTolerances(cycle_seconds=0.0)


def test_a_cycle_with_a_logged_chain_had_no_recorded_book(tmp_path):
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path, no_book_for=[0, 1, 2]))
    assert any(g.kind == "book_missing" for g in caught.value.gaps)


def test_a_logged_chain_zero_cycle_was_counted_as_a_hole(tmp_path):
    """Live saw no chain on those cycles either (`chain 0`), so the absence is what
    was recorded, not a hole -- and the served book reproduces live's failure."""
    session = _load(fx.build_session(tmp_path, chain_zero=[0, 1, 2]))
    outcome = session.book_at(fx.cycle_clock(1))
    assert outcome.served is None and outcome.reason == "log_shows_chain_0"


def test_a_book_that_stopped_updating_was_served_as_current(tmp_path):
    """Twenty minutes with a chain in the log and no new book read: the last key is
    served as if it were live's book. Beyond the design's measured maximum
    (F2: 840 s) it is a hole in the recording."""
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(fx.build_session(tmp_path, no_book_for=range(100, 121)))
    assert any(g.kind == "book_stale" for g in caught.value.gaps)


def test_a_market_holiday_was_loaded_as_a_session():
    with pytest.raises(ValueError):
        m.session_window(dt.date(2026, 9, 7))  # Labor Day
    with pytest.raises(ValueError):
        m.session_window(dt.date(2026, 7, 3))  # a full closure, not a half day


def test_an_early_close_was_read_as_a_full_day():
    _, close = m.session_window(dt.date(2026, 11, 27))
    assert close.hour == 13 and close.minute == 0


# ---------------------------------------------------------------------------
# the ledger: a mode=ro COPY, in its real shape
# ---------------------------------------------------------------------------


def _fake_live(tmp_path, monkeypatch) -> Path:
    live = tmp_path / "live" / "tbot.sqlite3"
    live.parent.mkdir()
    conn = fx.make_ledger(live)
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, root_symbol, "
        "first_seen, last_seen) VALUES ('TSLA260930C00370000','TSLA','2026-09-30',370,'C','TSLA','x','y')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(m, "live_ledger_paths", lambda: (live,))
    return live


def test_the_live_ledger_was_opened_writable(tmp_path, monkeypatch):
    live = _fake_live(tmp_path, monkeypatch)
    with pytest.raises(m.LiveLedgerRefused):
        m.open_ledger_copy(live)
    link = tmp_path / "alias.sqlite3"
    link.symlink_to(live)
    with pytest.raises(m.LiveLedgerRefused):
        m.open_ledger_copy(link)
    hard = tmp_path / "hard.sqlite3"
    hard.hardlink_to(live)
    with pytest.raises(m.LiveLedgerRefused):
        m.open_ledger_copy(hard)

    before = (live.stat().st_size, live.stat().st_mtime_ns)
    copy = m.copy_live_ledger_readonly(tmp_path / "copy.sqlite3")
    assert (live.stat().st_size, live.stat().st_mtime_ns) == before
    with pytest.raises(FileExistsError):
        m.copy_live_ledger_readonly(copy)
    with pytest.raises(m.LiveLedgerRefused):
        m.copy_live_ledger_readonly(live)

    opened: list[tuple[str, bool]] = []
    real_connect = sqlite3.connect

    def spy(database, *a, **k):
        opened.append((str(database), bool(k.get("uri"))))
        return real_connect(database, *a, **k)

    monkeypatch.setattr(m.sqlite3, "connect", spy)
    conn = m.open_ledger_copy(copy)
    assert opened and opened[-1][1] is True and "mode=ro" in opened[-1][0]
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO rejection (as_of, rule_code, recorded_at) VALUES ('a','b','c')")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM option_contract")
    conn.close()


def test_the_live_ledger_was_opened_read_write_to_make_the_copy(tmp_path, monkeypatch):
    """`copy_live_ledger_readonly` is the ONE place the loader touches the live
    ledger. Every connection it makes to that file must be `mode=ro` at the SQLite
    layer -- proved by what the connection can DO, not by a string: the moment it is
    opened, a write is attempted inside a transaction that is rolled back. A
    read-write open (WAL/shm side effects, a lock on the bot's ledger) writes
    nothing and so leaves the file's size and mtime untouched; only the connection
    itself can tell."""
    live = _fake_live(tmp_path, monkeypatch)
    real_connect = sqlite3.connect
    touched: list[dict] = []

    def spy(database, *a, **k):
        conn = real_connect(database, *a, **k)
        text = str(database)
        target = Path(text[len("file:"):].split("?")[0]) if text.startswith("file:") else Path(text)
        if target.resolve() == live.resolve():
            try:
                conn.execute("BEGIN")
                conn.execute("CREATE TABLE _write_probe (x)")
                writable = True
            except sqlite3.OperationalError:
                writable = False
            finally:
                with contextlib.suppress(sqlite3.OperationalError):
                    conn.execute("ROLLBACK")
            touched.append({"database": text, "uri": bool(k.get("uri")), "writable": writable})
        return conn

    monkeypatch.setattr(m.sqlite3, "connect", spy)
    copy = m.copy_live_ledger_readonly(tmp_path / "copy.sqlite3")
    assert copy.is_file()
    assert touched, "the copy never opened the live ledger (the test is not looking at it)"
    assert [t["writable"] for t in touched] == [False] * len(touched), touched
    assert all(t["uri"] and "mode=ro" in t["database"] for t in touched), touched
    check = real_connect(f"file:{live}?mode=ro", uri=True)
    assert check.execute("SELECT name FROM sqlite_master WHERE name = '_write_probe'").fetchall() == []
    check.close()


def _seed_contract(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO option_contract (contract_id, occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (7,'TSLA260930C00370000','TSLA','2026-09-30',"
        "370,'C','TSLA','x','y')"
    )


def _decision(conn, decision_id, action, at, limit=0.9):
    conn.execute(
        "INSERT INTO decision (decision_id, as_of, action, contract_id, qty, limit_price, "
        "capability_level, recorded_at) VALUES (?,?,?,7,1,?,'L3',?)",
        (decision_id, fx.iso(at), action, limit, fx.iso(at)),
    )


def _fill(conn, key, qty, at, price=0.9, venue="webull"):
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) "
        "VALUES (?,7,?,?,0.07,?,?,?)",
        (key, qty, price, fx.iso(at), key, venue),
    )


def _ledger_with_trades(conn: sqlite3.Connection) -> None:
    _seed_contract(conn)
    _decision(conn, "buy-1", "buy", fx.cycle_clock(20), 0.90)
    _decision(conn, "sell-1", "sell", fx.cycle_clock(40), 1.10)
    _decision(conn, "hold-1", "hold", fx.cycle_clock(41), 0.0)
    _fill(conn, "f-buy", 1, fx.cycle_clock(20) + dt.timedelta(seconds=12), 0.91)
    _fill(conn, "f-sell", -1, fx.cycle_clock(40) + dt.timedelta(seconds=9), 1.05)


def test_the_replay_validated_against_a_ledger_shape_that_does_not_exist(tmp_path):
    """`validate` reads `occ_symbol` and `limit` off decision rows and `side` off
    fill rows. The real `decision` has `contract_id` and `limit_price`; the real
    `fill` has a signed `qty` and no side. Fed the raw tables, V3 and V5 drop every
    row and then judge a session against an empty set."""
    session = _load(fx.build_session(tmp_path, ledger_hook=_ledger_with_trades))
    (buy,) = session.live_buy_decisions()
    assert buy.fields["occ_symbol"] == "TSLA260930C00370000" and buy.fields["limit"] == 0.90
    (sell,) = session.live_sell_fills()
    assert sell.fields["occ_symbol"] == "TSLA260930C00370000" and sell.fields["side"] == "sell"
    buys = [r for r in session.rows("fill") if r.fields["side"] == "buy"]
    assert len(buys) == 1


def test_a_sell_decision_was_counted_as_a_live_buy(tmp_path):
    session = _load(fx.build_session(tmp_path, ledger_hook=_ledger_with_trades))
    assert len(session.rows("decision")) == 3
    assert [r.fields["decision_id"] for r in session.live_buy_decisions()] == ["buy-1"]


def test_v3_and_v5_matched_nothing_on_the_real_ledger_shape(tmp_path):
    """The integration: an identity replay of the loaded ledger passes V3 and V5
    with a NON-EMPTY live side. Zero live events would 'pass' vacuously."""
    session = _load(fx.build_session(tmp_path, ledger_hook=_ledger_with_trades))
    tolerances = validate.load_tolerances(
        ROOT / "research" / "controlled_replay" / "tolerances.json"
    )
    records = [
        report.RTHCycleRecord(
            at=at, segment_sha="x", level="L3", acting_level="L3", market_open=True,
            news_items=0, clusters=0, chain_contracts=1, candidates=0,
            orders=(
                [{"side": "buy", "occ": "TSLA260930C00370000", "limit": 0.90}]
                if at == fx.cycle_clock(20) else []
            ),
            exits=(
                [{"occ": "TSLA260930C00370000"}] if at == fx.cycle_clock(40) else []
            ),
        )
        for at in session.cycle_stamps
    ]
    v3 = validate.check_v3_buy_match(records, session.live_buy_decisions(), tolerances=tolerances)
    v5 = validate.check_v5_exit_match(records, session.live_sell_fills(), tolerances=tolerances)
    assert v3.measured["live_total"] == 1 and v3.passed
    assert v5.measured["live_total"] == 1 and v5.passed


def test_a_naive_ledger_timestamp_was_assumed_utc(tmp_path):
    def hook(conn):
        _seed_contract(conn)
        conn.execute(
            "INSERT INTO decision (decision_id, as_of, action, contract_id, qty, limit_price, "
            "capability_level, recorded_at) VALUES ('naive','2026-09-25T13:40:00','buy',7,1,0.9,'L3','2026-09-25T13:40:01+00:00')"
        )

    with pytest.raises(ValueError, match="naive"):
        _load(fx.build_session(tmp_path, ledger_hook=hook))


def _seed_history(conn: sqlite3.Connection) -> None:
    _seed_contract(conn)
    before = fx.iso(dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET))
    after = fx.iso(dt.datetime(2026, 9, 25, 10, 15, tzinfo=ET))
    conn.execute(
        "INSERT INTO signal_reading (cycle_at, market_date, tag, direction, horizon_min, "
        "resolve_after, resolved, spot_at_resolve, realised_move, correct, resolve_source, "
        "recorded_at, resolved_at) VALUES (?, '2026-09-24','mean_reversion','up',5,?,1,358.1,0.0006,1,"
        "'webull_chain',?,?)",
        (before, after, before, after),
    )
    conn.execute(
        "INSERT INTO signal_reading (cycle_at, market_date, tag, direction, horizon_min, "
        "resolve_after, resolved, spot_at_resolve, realised_move, correct, resolve_source, "
        "recorded_at, resolved_at) VALUES (?, '2026-09-24','known_early','up',5,?,1,358.1,0.0006,1,"
        "'webull_chain',?,?)",
        (before, before, before, before),
    )
    for idx, (resolved, exit_at) in enumerate([(1, after), (1, None), (1, before)]):
        conn.execute(
            "INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol, right, strike, "
            "expiry, risk_allowed, resolve_after, resolved, resolution, exit_at, exit_price, "
            "exit_source, pnl_dollars, pnl_pct, recorded_at) VALUES (?, '2026-09-24', ?, "
            "'TSLA260930C00370000','C',370,'2026-09-30',1,?,?, 'LOSS', ?, 0.82,'src',-5.0,-0.05,?)",
            (fx.iso(dt.datetime(2026, 9, 24, 11, 0, idx, tzinfo=ET)), idx + 1, after, resolved, exit_at, before),
        )


def test_the_starting_ledger_carried_a_real_outcome_resolved_after_the_open(tmp_path):
    """The old reset blanked `resolution`/`resolution_reason`/`outcome_at`, names the
    real tables do not have, and left `resolved=1`, `correct=1`, the realised move
    and the P&L in the seed: the future, carried into the past."""
    session = _load(fx.build_session(tmp_path, ledger_hook=_seed_history))
    t0 = dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET)
    seed = m.build_seed_ledger(rows=session.seed_rows, t0=t0)
    signals = {r.fields["tag"]: r.fields for r in seed.rows if r.table == "signal_reading"}
    leaked = signals["mean_reversion"]
    assert leaked["resolved"] == 0 and leaked["correct"] is None
    assert leaked["realised_move"] is None and leaked["spot_at_resolve"] is None
    assert leaked["resolve_source"] is None and leaked["resolved_at"] is None
    assert leaked["direction"] == "up"  # the row itself is kept
    kept = signals["known_early"]  # genuinely resolved before t0: stays resolved
    assert kept["resolved"] == 1 and kept["correct"] == 1 and kept["realised_move"] == 0.0006
    shadows = [r.fields for r in seed.rows if r.table == "shadow_prediction"]
    by_rank = {f["rank"]: f for f in shadows}
    for rank in (1, 2):  # resolved after t0, and resolved with no stamp at all
        assert by_rank[rank]["resolved"] == 0 and by_rank[rank]["pnl_dollars"] is None
        assert by_rank[rank]["exit_price"] is None and by_rank[rank]["resolution"] is None
    assert by_rank[3]["resolved"] == 1 and by_rank[3]["pnl_dollars"] == -5.0


def test_a_resolved_row_with_no_resolution_stamp_was_trusted():
    """`resolved=1` with `exit_at` NULL cannot be shown to predate t0."""
    row = m.LedgerRow(
        table="shadow_prediction",
        at=dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET),
        fields={"rank": 1, "resolved": 1, "exit_at": None, "pnl_dollars": -5.0, "resolution": "LOSS"},
    )
    seed = m.build_seed_ledger(rows=[row], t0=dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET))
    assert seed.rows[0].fields["resolved"] == 0 and seed.rows[0].fields["pnl_dollars"] is None


def test_a_phantom_simulator_order_event_was_seeded_as_real(tmp_path):
    """The real ledger has no `order` table: its orders are `order_events`, and a
    phantom simulator `filled` event there is the same defect as a phantom fill."""

    def hook(conn):
        before = fx.iso(dt.datetime(2026, 9, 22, 9, 32, tzinfo=ET))
        for order_id, venue in (("o-sim", "simulator"), ("o-real", "webull")):
            conn.execute(
                "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
                "recorded_at, idempotency_key, venue) VALUES (?,0,'filled','{}',?,?,?,?)",
                (order_id, before, before, order_id, venue),
            )

    session = _load(fx.build_session(tmp_path, ledger_hook=hook))
    seed = m.build_seed_ledger(rows=session.seed_rows, t0=dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET))
    events = [r.fields for r in seed.rows if r.table == "order_events"]
    assert [e["order_id"] for e in events] == ["o-real"] and events[0]["venue"] == "replay"
    assert seed.dropped_phantom_fills == 1


def test_a_news_item_with_no_published_time_crashed_the_server(tmp_path):
    """The real `news_item.published_ts` is nullable. An item with no publish time
    cannot be shown to sit inside the news window, so it is never served (and never
    given a published time it did not have)."""

    def hook(conn):
        for news_id, published in (("a", fx.iso(fx.cycle_clock(1))), ("b", None)):
            conn.execute(
                "INSERT INTO news_item (news_id, source, title, published_ts, ts_kind, ts_precision, "
                "title_hash, recorded_at) VALUES (?, 's', 't', ?, 'published', 'second', 'h', ?)",
                (news_id, published, fx.iso(fx.cycle_clock(1))),
            )

    session = _load(fx.build_session(tmp_path, ledger_hook=hook))
    assert {i.item_id for i in session.news} == {"a", "b"}
    served = session.news_at(fx.cycle_clock(10))
    assert [i.item_id for i in served] == ["a"]
    assert session.news_at(fx.cycle_clock(1)) == []  # first seen this cycle: not yet


def test_a_health_status_was_flattened_to_success_or_failure(tmp_path):
    def hook(conn):
        for status, at in (("healthy", 3), ("degraded", 4), ("dead", 5)):
            conn.execute(
                "INSERT INTO source_health_event (source, at, status, error_count) VALUES (?,?,?,0)",
                (f"src-{status}", fx.iso(fx.cycle_clock(at)), status),
            )

    session = _load(fx.build_session(tmp_path, ledger_hook=hook))
    assert [(e.source, e.kind, e.status) for e in session.health] == [
        ("src-healthy", "success", "healthy"),
        ("src-degraded", "failure", "degraded"),
        ("src-dead", "failure", "dead"),
    ]
    assert session.health_recorded and session.provenance["health"]["tier"] == "recorded"


def test_an_unrecorded_health_session_was_called_recorded(tmp_path):
    """No `source_health_event` row exists before 9/19 (F9). The real 9/18 ledger
    HAS rows -- the first is stamped the NEXT MORNING (9/19 05:51Z) -- and a count
    that ran a day past the session's end called 9/18 recorded, so the stated
    "feed the non-chain sources success at cadence" assumption never applied and a
    modelled input was quoted as recorded. Health is recorded for a session only if
    an event exists by the end of ITS day."""
    empty = _load(fx.build_session(tmp_path / "none"))
    assert empty.health == () and empty.health_recorded is False
    assert empty.provenance["health"]["tier"] == "unrecorded"

    def first_event_next_morning(conn):
        conn.execute(
            "INSERT INTO source_health_event (source, at, status, error_count) VALUES "
            "('nasdaq_chain', '2026-09-26T05:51:00+00:00', 'healthy', 0)"
        )

    next_day = _load(fx.build_session(tmp_path / "next", ledger_hook=first_event_next_morning))
    assert next_day.health == () and next_day.health_recorded is False
    assert next_day.provenance["health"]["tier"] == "unrecorded"


def test_a_health_event_at_the_edge_of_the_session_day_moved_the_tier(tmp_path):
    """The session's day ends at midnight EASTERN (04:00Z in September), not at
    midnight UTC: an event one second before is the day's, one at the stroke is
    the next day's."""

    def at(stamp: str):
        def hook(conn):
            conn.execute(
                "INSERT INTO source_health_event (source, at, status, error_count) "
                "VALUES ('nasdaq_chain', ?, 'healthy', 0)",
                (stamp,),
            )
        return hook

    late = _load(fx.build_session(tmp_path / "late", ledger_hook=at("2026-09-26T03:59:59+00:00")))
    assert late.health_recorded is True and late.provenance["health"]["tier"] == "recorded"
    stroke = _load(fx.build_session(tmp_path / "stroke", ledger_hook=at("2026-09-26T04:00:00+00:00")))
    assert stroke.health_recorded is False and stroke.provenance["health"]["tier"] == "unrecorded"
    earlier = _load(fx.build_session(tmp_path / "earlier", ledger_hook=at("2026-09-24T15:00:00+00:00")))
    assert earlier.health_recorded is True  # the recorder was already running


# ---------------------------------------------------------------------------
# bars and minute closes (RL-1)
# ---------------------------------------------------------------------------


def test_modelled_bars_were_quoted_as_recorded(baseline):
    _, session = baseline
    out = session.bars_at(dt.datetime(2026, 9, 25, 10, 0, tzinfo=ET))
    assert out.tier == "reconstructed_from_log" and out.bars
    assert session.provenance["bars"]["tier"] == "reconstructed_from_log"
    assert "under-sampled" in session.provenance["bars"]["note"]


def test_bars_that_disagreed_with_the_logged_open_were_served(tmp_path):
    """§3.3: a fallback is used only if it passes V7. The bot logs the official open
    it measured the drive from ("... from the 384.21 open"); bars rebuilt from
    sampled prints whose first print is 370.00 have failed that check, and serving
    them anyway is a modelled series quoted as if it were the recorded one."""
    session = _load(fx.build_session(tmp_path, drive_pct={20: -3.45}))
    check = session.provenance["bars"]["open_check"]
    assert check == {"logged_official_open": 384.21, "rebuilt_open": 370.0, "verified": False}
    at = dt.datetime(2026, 9, 25, 10, 0, tzinfo=ET)
    refused = session.bars_at(at)
    assert refused.bars == () and refused.tier is None
    measured = session.bars_at(at, allow_unverified_open=True)
    assert measured.bars and measured.tier == "reconstructed_from_log"


def test_bars_with_no_logged_open_were_called_verified(baseline):
    _, session = baseline
    assert session.bars_open_verified is None
    assert session.provenance["bars"]["open_check"]["verified"] is None
    assert session.bars_at(dt.datetime(2026, 9, 25, 10, 0, tzinfo=ET)).bars  # unchecked, served, flagged


def test_a_bar_was_served_before_it_closed_from_the_real_log(baseline):
    _, session = baseline
    forming = session.bars_at(dt.datetime(2026, 9, 25, 9, 34, 59, tzinfo=ET))
    assert forming.bars == ()
    closed = session.bars_at(dt.datetime(2026, 9, 25, 9, 35, tzinfo=ET))
    assert [b.end for b in closed.bars] == [dt.datetime(2026, 9, 25, 9, 35, tzinfo=ET)]


def test_pyth_prints_were_mixed_into_the_stockanalysis_bars(tmp_path):
    """A pyth price is a different source. A 500.00 pyth-only print must not reach a
    stockanalysis bar."""
    stray = f"{DAY.isoformat()} 09:31:00 ET INFO    spot: pyth $500.00 +/-$0.0700 (uncorroborated, one source)"
    session = _load(fx.build_session(tmp_path, extra_log_lines=[stray]))
    assert max(b.high for b in session.bars) < 400
    assert all(p.price < 400 or p.price == 500.0 for p in session.pyth)
    assert any(p.price == 500.0 for p in session.pyth)


def test_a_forming_minute_close_was_served_before_the_minute_ended(baseline):
    """RL-1: a minute stamped by its OPEN is still forming for the whole minute."""
    _, session = baseline
    start = dt.datetime(2026, 9, 25, 9, 31, tzinfo=ET)
    assert start not in {c.start for c in session.minute_closes_at(start + dt.timedelta(seconds=59))}
    assert start in {c.start for c in session.minute_closes_at(start + dt.timedelta(seconds=60))}
    assert start in {c.start for c in session.minute_closes_at(start + dt.timedelta(seconds=61))}


def test_a_missing_minute_was_filled_forward():
    prints = [
        (dt.datetime(2026, 9, 25, 9, 30, 20, tzinfo=ET), 370.0),
        (dt.datetime(2026, 9, 25, 9, 32, 10, tzinfo=ET), 371.0),
        (dt.datetime(2026, 9, 25, 9, 32, 50, tzinfo=ET), 372.0),
    ]
    closes = m.minute_closes_from_prints(prints)
    assert [(c.start.minute, c.close) for c in closes] == [(30, 370.0), (32, 372.0)]


# ---------------------------------------------------------------------------
# safety: research code only
# ---------------------------------------------------------------------------

FORBIDDEN_IMPORTS = ("tbot", "webull", "requests", "httpx", "urllib", "socket", "dotenv", "aiohttp")


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def test_the_loader_imported_a_trade_client_or_the_network():
    imports = _imports(ROOT / "research" / "controlled_replay" / "inputs.py")
    assert not imports & set(FORBIDDEN_IMPORTS), imports & set(FORBIDDEN_IMPORTS)
    source = (ROOT / "research" / "controlled_replay" / "inputs.py").read_text()
    assert "TradeClient" not in source and "load_dotenv" not in source


def test_the_loader_reached_the_network(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the loader reached the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    _load(fx.build_session(tmp_path))


def test_the_loader_modified_its_inputs(tmp_path):
    s = fx.build_session(tmp_path)

    def digest(path: Path) -> list[tuple[str, int, int]]:
        return sorted(
            (str(p.relative_to(tmp_path)), p.stat().st_size, p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*") if p.is_file()
        )

    before = digest(tmp_path)
    _load(s)
    assert digest(tmp_path) == before


def test_the_live_bot_imports_the_replay_loader():
    """Requirement zero: research code the trading bot never imports. Off by
    construction -- there is no switch to leave on."""
    offenders = [
        str(p.relative_to(ROOT))
        for p in (ROOT / "src" / "tbot").rglob("*.py")
        if "controlled_replay" in p.read_text() or "research.controlled" in p.read_text()
    ]
    assert offenders == []


def test_the_loader_cli_refused_nothing_and_printed_nothing(baseline, capsys, tmp_path):
    s, _ = baseline
    code = m.main([DAY.isoformat(), "--book-root", str(s.book_root), "--ledger-copy", str(s.ledger),
                   "--log", str(s.log)])
    out = capsys.readouterr().out
    assert code == 0 and '"cycle_stamps": 390' in out and '"provenance"' in out
    gapped = fx.build_session(tmp_path, skip_cycles=range(100, 105))
    code = m.main([DAY.isoformat(), "--book-root", str(gapped.book_root), "--ledger-copy",
                   str(gapped.ledger), "--log", str(gapped.log)])
    assert code == 2 and "REFUSED" in capsys.readouterr().out


def test_the_cli_could_not_be_told_how_to_serve_a_webull_book(tmp_path, capsys):
    s = fx.build_session(tmp_path, book_lag_s=6.0)
    args = [DAY.isoformat(), "--book-root", str(s.book_root), "--ledger-copy", str(s.ledger),
            "--log", str(s.log)]
    assert m.main(args) == 2 and "ingesting_cycle" in capsys.readouterr().out
    assert m.main([*args, "--book-visibility", "ingesting_cycle"]) == 0
    assert '"visibility": "ingesting_cycle"' in capsys.readouterr().out


def test_the_cli_opened_the_live_ledger(baseline, monkeypatch, capsys):
    s, _ = baseline
    monkeypatch.setattr(m, "live_ledger_paths", lambda: (s.ledger,))
    code = m.main([DAY.isoformat(), "--book-root", str(s.book_root), "--ledger-copy", str(s.ledger),
                   "--log", str(s.log)])
    assert code == 2 and "live ledger" in capsys.readouterr().out


def test_arrow_is_only_imported_lazily():
    """`inputs` is imported by the orchestrator and by every test that needs a
    `Bar`; loading the arrow stack only when a session is actually read keeps that
    import light and keeps the pure builders pure."""
    tree = ast.parse((ROOT / "research" / "controlled_replay" / "inputs.py").read_text())
    top = {
        (a.name if isinstance(n, ast.Import) else n.module).split(".")[0]
        for n in tree.body
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (n.names if isinstance(n, ast.Import) else [n])
        if not (isinstance(n, ast.ImportFrom) and n.level)
    }
    assert "pyarrow" not in top and "pandas" not in top
