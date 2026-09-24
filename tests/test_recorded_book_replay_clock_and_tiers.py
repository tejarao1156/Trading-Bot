"""Regressions for the recorded-option-book replay, blind audit W6 (2026-09-23).

Every test here is named after a mistake that was found in
``tbot.research.option_book_replay``. Each one was watched failing on the code
as it stood, then proved by putting the mistake back after the fix and watching
the same test fail again. A test that passes both ways is decoration.

The module is research only. Its one caller is
``scripts/replay_recorded_book_exits.py``, and none of these defects could move
an order. Every one of them could move a number that a reader acts on.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import pytest

import tbot.research.option_book_replay as obr
from tbot.compute.timeto import market_date
from tbot.market_calendar import is_trading_day
from tbot.research.option_book_replay import (
    build_study,
    iter_book_snapshots,
    observations_for,
    paired_difference,
    replay_round_trip,
)
from tbot.storage.option_book import DIR_NAME
from tbot.storage.roundtrips import RoundTrip
from tests.test_option_book_replay import (
    CFG,
    DELAY,
    OCC,
    OCC_B,
    OPEN,
    SESSION,
    _row,
    _snapshots,
    _trip,
    _walk,
    _with_delta,
    _write,
)

CBOE_LAG = dt.timedelta(seconds=30)
"""How long after its own header stamp a Cboe file reached this machine.

Measured read-only on the live store, 2026-09-23: ``ingest_ts - snapshot_ts``
on ``cboe_delayed`` had a median of 46.4 s on 2026-09-21 and 49.2 s on
2026-09-22. 30 s is inside that range and a round number."""


def _cboe(*, true_at: dt.datetime, bid: float, ask: float,
          lag: dt.timedelta = CBOE_LAG, occ: str = OCC,
          recorded_after: dt.timedelta | None = None,
          key: str | None = None) -> dict:
    """A Cboe row stamped the way ``parse_cboe`` and the recorder stamp one.

    ``snapshot_ts`` is the vendor's header stamp, 900 s after the quote was
    true. ``ingest_ts`` is when this machine received the file, ``lag`` later.
    ``data_age_s`` is ``(ingest_ts - snapshot_ts) + assumed_delay_s``, which is
    what ``ChainSnapshot.data_age_s`` computes. So the age is measured from
    ingest, not from the stamp.
    """
    row = _row(true_at=true_at, bid=bid, ask=ask, occ=occ,
               source="cboe_delayed", key=key)
    row["ingest_ts"] = row["snapshot_ts"] + lag
    row["data_age_s"] = DELAY + lag.total_seconds()
    row["recorded_at"] = row["ingest_ts"] + (recorded_after or dt.timedelta())
    return row


# ------------------------------------------------------------- finding 0
def test_a_cboe_row_lands_on_the_same_instant_however_its_duplicate_key_is_kept(
        tmp_path):
    """``snapshot_ts - data_age_s`` subtracted the CDN lag twice.

    For Cboe, ``snapshot_ts`` is the vendor stamp and ``data_age_s`` is measured
    from ``ingest_ts``. Subtracting that age from the stamp took the lag off a
    second time, so a row's placement moved by however long its file happened
    to take to arrive, rather than sitting still: two rows for the very same
    quote, one delivered fast and one slow, landed at two different instants.
    It also made the placement depend on which duplicate copy of a key
    survived de-duplication -- the same failure by another name, since a
    duplicate copy is just a second delivery of one header stamp with its own
    ingest lag.

    Whether ``true_at`` here (built from the module's own
    ``assumed_delay_s``, ``DELAY`` below) is the *actual* true instant is a
    separate, open question -- see :attr:`BookQuote.effective_at`. This test
    does not depend on the answer: whatever the right offset from
    ``snapshot_ts`` turns out to be, it must not additionally move with how
    long the file took to arrive, and it must not depend on which duplicate
    the store happened to keep.
    """
    true_at = OPEN + dt.timedelta(minutes=5)
    row = _cboe(true_at=true_at, bid=1.00, ask=1.02)
    placed = observations_for(_snapshots(tmp_path, [row]), OCC)
    obs, = placed.observations
    assert obs.at == true_at, (
        f"placed {(obs.at - true_at).total_seconds():+.0f}s from when the "
        f"quote was true")

    # The same header seen again one cycle later, with a much larger ingest
    # lag (CBOE_LAG + 60s instead of CBOE_LAG). Same key. Either copy has to
    # land on the same instant regardless of that lag difference, or the
    # placement is still moving with the CDN lag under another name, and the
    # result still depends on whether compaction has run yet.
    again = _cboe(true_at=true_at, bid=1.00, ask=1.02,
                  lag=CBOE_LAG + dt.timedelta(seconds=60), key=row["snapshot_key"])
    for kept in (row, again):
        quote = obr._quote(kept)
        assert quote.effective_at == true_at, kept["ingest_ts"]


# ------------------------------------------------------------- finding 1
def test_what_live_had_in_hand_is_indexed_on_ingest_not_on_the_vendor_stamp(
        tmp_path):
    """The freshness handicap credited live with rows it had not received yet.

    "What live had in hand at T" is the newest row this machine had INGESTED by
    T. For Cboe the capture stamp is the vendor's header, and the file arrives
    about 47 s later. Indexing on the stamp made the handicap look smaller than
    it was.
    """
    lag = dt.timedelta(minutes=2)
    rows = [_cboe(true_at=OPEN + dt.timedelta(minutes=m),
                  bid=1.20 if m >= 20 else 1.00,
                  ask=1.22 if m >= 20 else 1.02, lag=lag)
            for m in range(25)]
    trip = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=24),
                             _snapshots(tmp_path, rows))
    moves = trip.staleness_bid_moves
    # The first row reaches this machine at quote minute 0 + 15 + 2 = 17, so
    # minutes 17..24 are the only ones with anything in hand: 8 decisions, of
    # which 20..24 had not yet been shown the step.
    assert len(moves) == 8, len(moves)
    assert sum(1 for m in moves if round(m, 6) == 0.2) == 5


# ------------------------------------------------------------- finding 2
THU = dt.date(2026, 9, 17)
FRI = dt.date(2026, 9, 18)
THU_OPEN = dt.datetime(2026, 9, 17, 13, 30, tzinfo=dt.UTC)
FRI_OPEN = dt.datetime(2026, 9, 18, 13, 30, tzinfo=dt.UTC)


def _day_rows(day: dt.date, start: dt.datetime, minutes: range,
              bid: float) -> list[dict]:
    rows = []
    for m in minutes:
        row = _row(true_at=start + dt.timedelta(minutes=m), bid=bid,
                   ask=bid + 0.02)
        row["market_date"] = day
        rows.append(row)
    return rows


def test_a_recording_that_stops_before_the_flatten_is_data_end_not_an_overnight_exit(
        tmp_path):
    """The ladder sold on the next session's prices, which live never could.

    build_study reads day D+1 as well, and nothing stopped the ladder walking
    into it. A Thursday recording that stopped at 10:29 with the position still
    open sold it on Friday morning at Friday's bid. It was counted as a closed,
    decided trip. On a Friday the same outage came out as DATA_END, because
    Saturday has no partition. The live rule flattens at the close of the day
    the position was opened.
    """
    _write(tmp_path, _day_rows(THU, THU_OPEN, range(60), 1.00), day=THU)
    _write(tmp_path, _day_rows(FRI, FRI_OPEN, range(60), 0.40), day=FRI)
    trip = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.95,
        entry_fees=0.0375, exit_fees=0.0425,
        opened_at=THU_OPEN + dt.timedelta(minutes=5),
        closed_at=THU_OPEN + dt.timedelta(minutes=58),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="webull", exit_venue="webull")
    study = build_study([trip], parquet_dir=tmp_path, config=CFG)
    replayed, = study.trips
    assert replayed.ladder_is_data_end is True, (
        f"the ladder closed on {replayed.ladder_exit_at} for "
        f"{replayed.ladder_reason}")
    assert replayed.ladder_closed is False
    assert market_date(replayed.ladder_exit_at) == THU
    assert replayed.ladder_exit_bid == pytest.approx(1.00)
    assert study.ladder_closed == ()


def test_a_session_recorded_to_the_close_still_closes_that_session(tmp_path):
    """The other direction: the guard must not turn a real exit into DATA_END."""
    _write(tmp_path, _day_rows(THU, THU_OPEN, range(0, 395, 2), 1.00), day=THU)
    _write(tmp_path, _day_rows(FRI, FRI_OPEN, range(60), 0.40), day=FRI)
    trip = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.95,
        entry_fees=0.0375, exit_fees=0.0425,
        opened_at=THU_OPEN + dt.timedelta(minutes=5),
        closed_at=THU_OPEN + dt.timedelta(minutes=380),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="webull", exit_venue="webull")
    replayed, = build_study([trip], parquet_dir=tmp_path, config=CFG).trips
    assert replayed.ladder_closed is True, replayed.ladder_reason
    assert market_date(replayed.ladder_exit_at) == THU
    assert replayed.ladder_exit_bid == pytest.approx(1.00)


# ------------------------------------------------------------- finding 3
def _degraded_fixture(tmp_path: Path):
    """Two gapped windows and two clean ones. The real disk's shape in small."""
    from tests.test_option_book_replay import OCC_C, OCC_D
    gappy_win = [(0, 0.98, 1.00), (1, 0.99, 1.01), (9, 1.60, 1.64),
                 (10, 1.45, 1.49)]
    gappy_loss = [(0, 0.98, 1.00), (1, 0.99, 1.01), (9, 0.45, 0.49),
                  (10, 0.50, 0.54)]
    clean_win = [(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                 (3, 1.45, 1.49)]
    clean_loss = [(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 0.45, 0.49),
                  (3, 0.50, 0.54)]
    rows: list[dict] = []
    trips: list[RoundTrip] = []
    for occ, walk, bot_exit in ((OCC, gappy_win, 0.99),
                                (OCC_B, gappy_loss, 0.54),
                                (OCC_C, clean_win, 1.40),
                                (OCC_D, clean_loss, 0.55)):
        rows += _walk(walk, occ=occ)
        trips.append(_trip(entry=1.00, exit_price=bot_exit, occ=occ,
                           opened_min=0, closed_min=1))
    _write(tmp_path, rows)
    return build_study(trips, parquet_dir=tmp_path, config=CFG)


def test_the_per_arm_ladder_stats_say_they_include_degraded_windows(tmp_path):
    """Rule 5 was applied to the paired total and to nothing else.

    ladder_stats and the summariser's block were built over every closed window,
    DEGRADED ones included, and printed with no mark. A reader of the win-rate
    block had no way to know it held windows the rule says to exclude.
    """
    study = _degraded_fixture(tmp_path)
    assert len(study.degraded_closed) == 2
    text = study.verdict()
    # Each block that holds the flagged windows says so on its own label: the
    # per-arm stats block, and the summariser's block beneath it.
    assert ("EXIT LADDER over the recorded book (entries filled at webull), "
            "INCLUDES 2 DEGRADED window(s)\n") in text
    assert "the summary below INCLUDES 2 DEGRADED window(s)" in text
    assert "EXIT LADDER excluding DEGRADED windows (CLAUDE.md rule 5)" in text
    assert study.ladder_stats_excluding_degraded is not None
    assert study.ladder_stats_excluding_degraded.n == 2


# ------------------------------------------------------------- finding 4
def test_an_unrecorded_hour_right_after_the_entry_is_a_degraded_window(tmp_path):
    """Gaps were measured only between observations, never from the entry.

    A recording that went silent for 89 minutes straight after the fill, and
    then resumed at a normal cadence, came back with a max gap of 60 s and
    was not flagged. The first hour of a position is when the exit rules matter
    most.
    """
    rows = _walk([(0, 1.00, 1.02)] + [(m, 1.00, 1.02) for m in range(90, 130)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=1, closed_min=129),
                               _snapshots(tmp_path, rows), degraded_gap_s=180.0)
    assert result.max_gap_s == pytest.approx(89 * 60.0)
    assert result.degraded is True

    # The other direction: a normal first observation a minute after the fill
    # is not a gap.
    calm = replay_round_trip(
        _trip(entry=1.00, opened_min=0, closed_min=5),
        _snapshots(tmp_path / "calm", _walk([(m, 1.00, 1.02)
                                             for m in range(6)])),
        degraded_gap_s=180.0)
    assert calm.degraded is False
    assert calm.max_gap_s == pytest.approx(60.0)


# ------------------------------------------------------------- finding 5
def _two_tier_study(tmp_path: Path):
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49)])
    _write(tmp_path, rows)
    real_a = _trip(entry=1.00, exit_price=1.45, opened_min=0, closed_min=3)
    real_b = _trip(entry=1.00, exit_price=1.20, opened_min=0, closed_min=3)
    simulated = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.35,
        entry_fees=0.04, exit_fees=0.04, opened_at=OPEN,
        closed_at=OPEN + dt.timedelta(minutes=3),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="simulator", exit_venue="simulator")
    crossed = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.62,
        entry_fees=0.04, exit_fees=0.04, opened_at=OPEN,
        closed_at=OPEN + dt.timedelta(minutes=3),
        why_bought={}, why_sold={"reason": "theta", "detail": "d"},
        entry_venue="webull", exit_venue="simulator")
    return build_study([real_a, real_b, simulated, crossed],
                       parquet_dir=tmp_path, config=CFG)


def test_the_paired_headline_never_subtracts_a_simulator_exit_from_a_venue_one(
        tmp_path):
    """The headline paired total summed four trips across three tiers.

    by_venue() refused to add a simulator trip to a webull one, and the module
    docstring said tiers are never blended. paired_difference and money() then
    did exactly that. The live read-only run had 6 of 21 trips on
    webull->simulator.
    """
    study = _two_tier_study(tmp_path)
    assert len(study.ladder_closed) == 4
    recorded = [t for t in study.ladder_closed if t.tier == "recorded"]
    assert len(recorded) == 2
    assert study.paired is not None
    assert study.paired.n == 2, "a simulator or cross-venue trip is in the headline"
    assert study.paired.total == pytest.approx(
        sum(t.delta_vs_actual for t in recorded))
    assert study.headline_tier == "recorded"
    text = study.verdict()
    assert "tier 'recorded'" in text
    assert "HELD APART" in text and "'simulated'" in text and "'mixed'" in text
    money = study.money()
    assert "over the 2 trips both arms could price" in money
    assert "held apart" in money


def test_a_single_tier_study_keeps_its_headline(tmp_path):
    """The other direction: one tier is not a blend and must not lose its total."""
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49)])
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, exit_price=1.45, opened_min=0,
                               closed_min=3),
                         _trip(entry=1.00, exit_price=1.20, opened_min=0,
                               closed_min=3)],
                        parquet_dir=tmp_path, config=CFG)
    assert study.paired is not None and study.paired.n == 2
    assert "HELD APART" not in study.verdict()


# ------------------------------------------------------------- finding 6
def test_a_simulator_fill_is_not_scored_as_an_out_of_sample_clock_check(tmp_path):
    """The simulator priced its fills off the book, so they are not out of sample.

    alignment_check and clock_check both said "fills the book never saw" and
    scored simulator fills beside webull ones. A simulator fill agrees with the
    book because it was taken from the book, which makes the clock look better
    than it is.
    """
    walk = [(m, 1.00 + 0.02 * m, 1.02 + 0.02 * m) for m in range(40)]
    _write(tmp_path, _walk(walk))
    real = _trip(entry=1.02 + 0.02 * 20, exit_price=1.00 + 0.02 * 35,
                 opened_min=20, closed_min=35)
    sim = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=9.00, exit_price=9.00,
        entry_fees=0.04, exit_fees=0.04,
        opened_at=OPEN + dt.timedelta(minutes=10),
        closed_at=OPEN + dt.timedelta(minutes=15),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="simulator", exit_venue="simulator")
    crossed = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.02 + 0.02 * 22,
        exit_price=9.00, entry_fees=0.04, exit_fees=0.04,
        opened_at=OPEN + dt.timedelta(minutes=22),
        closed_at=OPEN + dt.timedelta(minutes=30),
        why_bought={}, why_sold={"reason": "theta", "detail": "d"},
        entry_venue="webull", exit_venue="simulator")
    report = obr.alignment_check([real, sim, crossed], parquet_dir=tmp_path,
                                 grid=[DELAY])
    own = {r.label: r for r in report.rows}["the row's own data_age_s"]
    # The real trip's two fills and the crossed trip's webull entry. Never the
    # simulator's.
    assert own.n == 3, own.n
    assert own.worst == pytest.approx(0.0, abs=1e-9)
    assert "3 simulated fill(s)" in report.describe()

    study = build_study([real, sim, crossed], parquet_dir=tmp_path, config=CFG)
    text = study.clock_check()
    assert "entry: account fill - aligned ask, n=2" in text, text
    assert "exit:  account fill - aligned bid, n=1" in text, text


# ------------------------------------------------------------- finding 7
def test_a_leave_one_out_total_of_zero_does_not_keep_a_negative_sign():
    """(low > 0) == (high > 0) read a total of exactly $0 as negative.

    Deltas -5, +5, -5 total -5. Dropping one of the -5s leaves $0, so the sign
    does NOT survive dropping a single trip, and the report said it did.
    """
    paired = paired_difference([_with_delta(_trip(), d) for d in (-5.0, 5.0, -5.0)])
    assert paired is not None
    assert paired.total == pytest.approx(-5.0)
    assert paired.leave_one_out_high == pytest.approx(0.0)
    assert paired.sign_survives_one_trip is False
    assert "DOES NOT survive" in paired.describe()

    # The other direction: a total that really keeps its sign still says so.
    firm = paired_difference([_with_delta(_trip(), d) for d in (-5.0, -6.0, -7.0)])
    assert firm is not None and firm.sign_survives_one_trip is True
    up = paired_difference([_with_delta(_trip(), d) for d in (5.0, 6.0, 7.0)])
    assert up is not None and up.sign_survives_one_trip is True


# ------------------------------------------------------------- finding 8
def test_a_refused_row_is_counted_once_however_many_trips_read_it(tmp_path):
    """The header added up per-trip refusal counts.

    Two trips on the same contract and day each read the same day's rows, so
    one undateable row was reported as two.
    """
    rows = _walk([(m, 1.00, 1.02) for m in range(10)])
    rows.append(_row(true_at=OPEN + dt.timedelta(minutes=4, seconds=30),
                     bid=1.0, ask=1.02, age_s=None, key="nasdaq_chain~noage"))
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, opened_min=0, closed_min=5),
                         _trip(entry=1.00, opened_min=2, closed_min=7)],
                        parquet_dir=tmp_path, config=CFG)
    assert [t.observations_undateable for t in study.trips] == [1, 1]
    assert "1 row(s) refused for having no stated age" in study.header()


# ------------------------------------------------------------- finding 9
def test_a_venue_line_counts_the_same_trips_its_dollars_come_from(tmp_path):
    """"1 covered (covered alone $+0.00)" for a covered trip that booked +$49.92.

    The count used ``covered`` and the dollars used ``ladder_closed``. A covered
    trip whose book ran out is in the first set and not the second.
    """
    _write(tmp_path, _walk([(m, 1.00, 1.02) for m in range(6)]))
    trip = _trip(entry=1.00, exit_price=1.50, opened_min=0, closed_min=5)
    study = build_study([trip], parquet_dir=tmp_path, config=CFG)
    replayed, = study.trips
    assert replayed.covered and replayed.ladder_is_data_end
    arm, = study.actual_by_venue
    assert arm.covered == 1 and arm.ladder_closed == 0
    assert arm.covered_net == pytest.approx(0.0)
    line = study.by_venue().splitlines()[1]
    assert "1 covered, 0 closed by the ladder" in line, line
    assert "(ladder-closed alone $+0.00)" in line, line


# ------------------------------------------------------------ finding 10
def test_an_unreadable_book_file_is_reported_and_degrades_its_day(tmp_path):
    """A skipped file was a log line and nothing else.

    A study run on a partial book printed exactly what a study on the whole
    book prints. The missing observations turned into longer gaps and different
    exits, with no word that part of the input had not been read.
    """
    _write(tmp_path, _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                            (3, 1.45, 1.49)]))
    bad = tmp_path / DIR_NAME / f"date={SESSION.isoformat()}" / "part-0002-bad.parquet"
    bad.write_bytes(b"not a parquet file")
    skipped: list = []
    list(iter_book_snapshots(tmp_path, symbols=[OCC], skipped=skipped))
    assert [p for _day, p in skipped] == [bad]

    study = build_study([_trip(entry=1.00, exit_price=1.45, opened_min=0,
                               closed_min=3)],
                        parquet_dir=tmp_path, config=CFG)
    assert study.skipped_files == (str(bad),)
    assert "1 book file(s) could not be read" in study.header()
    replayed, = study.trips
    assert replayed.lost_files == 1
    assert replayed.degraded is True
    assert "lost 1 unreadable book file(s)" in study.degradation()


def test_a_clean_book_marks_nothing_degraded_for_lost_files(tmp_path):
    """The other direction: no bad file, no flag."""
    _write(tmp_path, _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                            (3, 1.45, 1.49)]))
    study = build_study([_trip(entry=1.00, exit_price=1.45, opened_min=0,
                               closed_min=3)],
                        parquet_dir=tmp_path, config=CFG)
    assert study.skipped_files == ()
    replayed, = study.trips
    assert replayed.lost_files == 0 and replayed.degraded is False
    assert "could not be read" not in study.header()


# ------------------------------------------------------------ finding 11
def test_the_clock_check_reads_the_book_at_the_fill_and_not_after_it(tmp_path):
    """Nothing asserted the entry and exit diagnostics, so a lookahead in them
    would have passed every test.

    On a tape that climbs two cents a minute, the book's ask at an entry at
    minute 5 is the minute-5 ask, and its bid at an exit at minute 10 is the
    minute-10 bid. A reading that looked past either fill gets a later price.
    """
    walk = [(m, 1.00 + 0.02 * m, 1.02 + 0.02 * m) for m in range(30)]
    result = replay_round_trip(_trip(entry=1.12, exit_price=1.20, opened_min=5,
                                     closed_min=10),
                               _snapshots(tmp_path, _walk(walk)))
    assert result.book_ask_at_entry == pytest.approx(1.02 + 0.02 * 5)
    assert result.book_bid_at_actual_exit == pytest.approx(1.00 + 0.02 * 10)
    assert result.book_at_actual_exit_at == OPEN + dt.timedelta(minutes=10)
    assert result.entry_vs_book_ask == pytest.approx(0.0, abs=1e-9)
    assert result.exit_vs_book_bid == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------------------ finding 12
def test_a_trip_row_that_crosses_a_session_prints_the_date_it_sold_on():
    """"bought at 2026-09-21 09:49:10 ET / bot: sold at 09:32:41" read as a sale
    before the purchase. The sale was the next morning."""
    opened = dt.datetime(2026, 9, 21, 13, 49, 10, tzinfo=dt.UTC)
    closed = dt.datetime(2026, 9, 22, 13, 32, 41, tzinfo=dt.UTC)
    row = obr.TripReplay(
        occ_symbol=OCC, quantity=1, opened_at=opened,
        session_date=market_date(opened), entry_price=0.86,
        actual_closed_at=closed, actual_exit_price=0.62,
        actual_reason="theta", actual_detail="", actual_fees=0.08,
        actual_net=-24.08, actual_venue="webull->simulator",
        actual_net_at_measured_fees=-24.12, covered=True,
        ladder_exit_at=closed, ladder_exit_bid=0.60, ladder_reason="stop",
        ladder_net=-26.1, ladder_fees=0.12, observations_read=5)
    text = row.describe()
    bot_line = next(line for line in text.splitlines() if "bot:" in line)
    ladder_line = next(line for line in text.splitlines() if "ladder:" in line)
    assert "2026-09-22" in bot_line, bot_line
    assert "2026-09-22" in ladder_line, ladder_line

    # The other direction: a same-session sale keeps the short form.
    same = obr.TripReplay(
        occ_symbol=OCC, quantity=1, opened_at=opened,
        session_date=market_date(opened), entry_price=0.86,
        actual_closed_at=opened + dt.timedelta(hours=1),
        actual_exit_price=0.62, actual_reason="theta", actual_detail="",
        actual_fees=0.08, actual_net=-24.08, actual_venue="webull",
        actual_net_at_measured_fees=-24.12, covered=True)
    bot_line = next(line for line in same.describe().splitlines()
                    if "bot:" in line)
    assert "2026-09-21" not in bot_line


# ------------------------------------------------------------ finding 13
def test_a_ledger_path_with_a_hash_is_opened_read_only_and_not_truncated(
        monkeypatch, tmp_path):
    """"file:{path}?mode=ro" was not encoded.

    A '#' ends the URI's path, so '?mode=ro' was lost and SQLite created a
    different file, read-write, where the path had been cut. The study then
    reported 0 trips, which looks like the normal below-the-floor refusal.
    """
    folder = tmp_path / "led#ger"
    folder.mkdir()
    path = folder / "t.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE marker (x INTEGER)")
    conn.commit()
    conn.close()

    seen: dict = {}

    def spy(conn):
        seen["tables"] = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE written (x INTEGER)")
        return [], []

    monkeypatch.setattr(obr, "load_round_trips", spy)
    obr.load_ledger_round_trips(path)
    assert seen["tables"] == ["marker"], "a different database was opened"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["led#ger"], (
        "a stray database file was created beside the real one")


# ------------------------------------------------------------ finding 14
def test_a_study_with_no_closed_trip_does_not_claim_a_blend_of_zero_tiers(tmp_path):
    """"(entries BLEND 0 venue tiers: )" was printed for an empty study."""
    text = build_study([], parquet_dir=tmp_path, config=CFG).verdict()
    assert "BLEND 0" not in text
    assert "EXIT LADDER over the recorded book\n" in text


# ------------------------------------------------------------ finding 15
def test_the_fixture_session_comment_names_the_right_weekday():
    """The fixture comment said 2026-09-18 is a Thursday. It is a Friday, so a
    day+1 test written from that comment would land on a Saturday and test
    nothing.

    A review noted the previous version of this test pinned only the source
    comment's text and guarded no behaviour: the comment could be right and a
    fixture could still silently assume the wrong thing about ``SESSION``'s
    neighbouring day, or vice versa. This version asserts the fact the
    comment exists to record -- that ``SESSION`` is itself a trading day and
    the day after it is not -- against the real exchange calendar
    (:func:`tbot.market_calendar.is_trading_day`), which is what actually
    determines whether ``SESSION + 1 day`` has a partition on disk for
    ``build_study`` to read (see finding 2, the overnight-exit defect this
    fact underlies). The source-text check stays, so the prose cannot drift
    from the calendar fact it claims either.
    """
    assert is_trading_day(SESSION), (
        f"{SESSION} is not a trading day; every fixture built on SESSION "
        f"assumes it is")
    assert not is_trading_day(SESSION + dt.timedelta(days=1)), (
        f"{SESSION} + 1 day is a trading day; a day+1 fixture built on "
        f"SESSION would no longer test the closed-market case it is meant to")
    source = (Path(__file__).parent / "test_option_book_replay.py").read_text()
    assert "2026-09-18 is a Friday" in source
    assert "2026-09-18 is a Thursday" not in source
