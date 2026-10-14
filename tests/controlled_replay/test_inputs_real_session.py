"""CR-6 on the REAL recorded stores (Checkpoint 1b F3).

`test_inputs_loader.py` proves the loader on a miniature session built in the real
shapes. These tests prove it on the real thing: the option book under
`~/.trading-bot/parquet`, the bot's log, and a `mode=ro` COPY of the live ledger
(made with `copy_live_ledger_readonly`, into a temporary directory that is removed
afterwards; the live ledger is never opened for anything else).

They read files that exist only on the operator's machine, so they skip -- loudly,
with the reason -- anywhere else. 2026-09-25 (Friday) is pinned because it is a
closed, complete session; the counts below were taken from the stores directly
(SQL, `grep`, pyarrow) and are re-derived independently inside each test, never
read back from the loader.

They also skip, with the reason, once a pinned day has left the stores (a rotated
log, a pruned partition, a replaced ledger): that is history leaving, not a loader
regression, and a merge gate must not fail on it (CR-6-FOLLOW; the guard is
`_real_store_support.py`, its tests `test_inputs_real_store_guard.py`). The live
ledger is copied only after the log and the book have shown the day is there. A day
the stores DO hold as recorded is still judged strictly: loader against store.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import os
import re
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from research.controlled_replay import inputs as m
from research.controlled_replay import report, validate
from tests.controlled_replay import _real_store_support as support
from tests.controlled_replay import _session_fixture as fx

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[2]
TOLERANCES = ROOT / "research" / "controlled_replay" / "tolerances.json"
FRIDAY = dt.date(2026, 9, 25)
MONDAY = dt.date(2026, 9, 28)

# What the stores held for each pinned day when it was recorded, taken from the raw
# stores (grep, pyarrow, SQL) and never from the loader. The guard that decides a SKIP
# and the assertions that decide a FAIL read these same names: a pinned figure exists
# once (`test_a_pinned_count_was_asserted_by_one_number_and_skipped_on_another`).
FRIDAY_SUMMARIES = 388  # cycle-summary lines in the log, and so cycles
FRIDAY_BOOK_READS = 274  # distinct (snapshot_key, ingest_ts) inside the session
FRIDAY_BUYS = 5
FRIDAY_FILLS = 12
FRIDAY_SELLS = 6
MONDAY_SUMMARIES = 389  # counted from the log on 13 Oct 2026


def _find_log() -> Path | None:
    override = os.environ.get("TBOT_REPLAY_LOG")
    if override:
        return Path(override)
    for base in (ROOT, *ROOT.parents):
        candidate = base / "logs" / "tbot.err.log"
        if candidate.is_file():
            return candidate
    return None


@pytest.fixture(scope="session")
def real_stores():
    book_root = Path.home() / ".trading-bot" / "parquet"
    live = Path.home() / ".trading-bot" / "tbot.sqlite3"
    log = _find_log()
    if not (book_root / "option_book").is_dir() or not live.is_file() or log is None:
        pytest.skip(
            "the recorded stores (~/.trading-bot parquet + ledger, and the bot's log) are not "
            "on this machine; CR-6's real-data proof runs only where they are"
        )
    # The copy of the live ledger is NOT taken here: `stores["ledger"]` takes it the first
    # time something asks, which is after a day's guard has shown the day is in the
    # stores. A run on a machine whose log has been rotated never opens the ledger.
    stores = support.RecordedStores(
        book_root=book_root, log=log, copy_live_ledger=m.copy_live_ledger_readonly
    )
    try:
        yield stores
    finally:
        stores.cleanup()


def _load(stores, day):
    return m.load_session(
        day, book_root=stores["book_root"], ledger_copy=stores["ledger"], log_path=stores["log"]
    )


@pytest.fixture(scope="session")
def friday(real_stores):
    support.require_recorded_day(
        real_stores, FRIDAY, summaries=FRIDAY_SUMMARIES, book_reads=FRIDAY_BOOK_READS
    )
    support.require_ledger_counts(
        real_stores, FRIDAY, buys=FRIDAY_BUYS, fills=FRIDAY_FILLS, sells=FRIDAY_SELLS
    )
    return _load(real_stores, FRIDAY)


@pytest.fixture(scope="session")
def monday(real_stores):
    support.require_recorded_day(real_stores, MONDAY, summaries=MONDAY_SUMMARIES)
    return m.load_session(
        MONDAY, book_root=real_stores["book_root"], ledger_copy=real_stores["ledger"],
        log_path=real_stores["log"], book_visibility="ingesting_cycle",
    )


@pytest.fixture(scope="session")
def tolerances():
    return validate.load_tolerances(TOLERANCES)


def _identity_records(session: m.LoadedSession) -> list[report.RTHCycleRecord]:
    """The replay that reproduces the recording exactly: what the bot logged and
    did, cycle by cycle, expressed as the arm output `validate` judges."""
    buys: dict[dt.datetime, list[dict]] = {}
    for row in session.live_buy_decisions():
        buys.setdefault(row.at, []).append(
            {"side": "buy", "occ": row.fields["occ_symbol"], "limit": row.fields["limit"]}
        )
    stamps = list(session.cycle_stamps)
    exits: dict[dt.datetime, list[dict]] = {}
    for row in session.live_sell_fills():
        earlier = [s for s in stamps if s <= row.at]
        exits.setdefault(earlier[-1], []).append({"occ": row.fields["occ_symbol"]})
    records = []
    for reading in session.summaries:
        records.append(
            report.RTHCycleRecord(
                at=reading.at, segment_sha="identity", level=reading.level,
                acting_level=reading.level, market_open=True, news_items=reading.news_seen,
                clusters=0, chain_contracts=reading.chain, candidates=reading.cand,
                orders=buys.get(reading.at, []), exits=exits.get(reading.at, []),
            )
        )
    return records


_INDEPENDENT_SUMMARY = re.compile(
    r"^(?P<date>\d{4}-\d\d-\d\d) \d\d:\d\d:\d\d ET INFO\s+(?P<clock>\d\d:\d\d:\d\d) "
    r"(?P<level>L\d)\s+news (?P<seen>\d+)/(?P<total>\d+)\s+chain (?P<chain>\d+)\s+cand (?P<cand>\d+)"
)


def _independent_records(stores, day: dt.date, stamps) -> list[report.RTHCycleRecord]:
    """The replay a perfect arm would produce, built from the raw stores by a
    DIFFERENT route than the loader takes: levels, candidate counts and chains come
    from a regex over the log's own text (not `parse_summary_line`), and buys and
    exits from SQL joined to `option_contract` (not `_ledger_rows`). Only the cycle
    stamp is borrowed from the session, to pair a whole-second log clock with its
    microsecond stamp. If the loader mis-reads a summary, drops a row or gets a
    column wrong, this record and the loader's side disagree and V1/V2/V3/V5 fail;
    a record built from the loader's own rows would agree with any error."""
    by_clock = {s.replace(microsecond=0): s for s in stamps}
    prefix = day.isoformat() + " "
    summaries = []
    with open(stores["log"], encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.startswith(prefix):
                continue
            hit = _INDEPENDENT_SUMMARY.match(line)
            if hit is None:
                continue
            clock = dt.datetime.combine(day, dt.time.fromisoformat(hit.group("clock")), tzinfo=ET)
            if clock in by_clock:
                summaries.append((by_clock[clock], hit))
    conn = sqlite3.connect(f"file:{stores['ledger']}?mode=ro", uri=True)
    lo, hi = f"{day.isoformat()}T00:00", f"{(day + dt.timedelta(days=1)).isoformat()}T23:59"
    buys: dict[dt.datetime, list[dict]] = {}
    for as_of, occ, limit in conn.execute(
        "SELECT d.as_of, c.occ_symbol, d.limit_price FROM decision d "
        "JOIN option_contract c ON c.contract_id = d.contract_id "
        "WHERE d.action = 'buy' AND d.as_of >= ? AND d.as_of <= ?",
        (lo, hi),
    ):
        at = dt.datetime.fromisoformat(as_of).astimezone(ET)
        if at.date() == day:
            buys.setdefault(at, []).append({"side": "buy", "occ": occ, "limit": limit})
    exits: dict[dt.datetime, list[dict]] = {}
    ordered = sorted(stamps)
    for filled_at, occ in conn.execute(
        "SELECT f.filled_at, c.occ_symbol FROM fill f "
        "JOIN option_contract c ON c.contract_id = f.contract_id "
        "WHERE f.qty < 0 AND f.filled_at >= ? AND f.filled_at <= ?",
        (lo, hi),
    ):
        at = dt.datetime.fromisoformat(filled_at).astimezone(ET)
        if at.date() == day:
            owner = max(s for s in ordered if s <= at)
            exits.setdefault(owner, []).append({"occ": occ})
    conn.close()
    return [
        report.RTHCycleRecord(
            at=stamp, segment_sha="independent", level=hit.group("level"),
            acting_level=hit.group("level"), market_open=True,
            news_items=int(hit.group("seen")), clusters=0,
            chain_contracts=int(hit.group("chain")), candidates=int(hit.group("cand")),
            orders=buys.get(stamp, []), exits=exits.get(stamp, []),
        )
        for stamp, hit in sorted(summaries, key=lambda pair: pair[0])
    ]


def _v_checks(records, session, tolerances):
    return {
        "V1": validate.check_v1_level_match(records, session.summaries, tolerances=tolerances),
        "V2": validate.check_v2_candidate_count(records, session.summaries, tolerances=tolerances),
        "V3": validate.check_v3_buy_match(
            records, session.live_buy_decisions(), tolerances=tolerances
        ),
        "V5": validate.check_v5_exit_match(records, session.live_sell_fills(), tolerances=tolerances),
    }


def test_the_replay_harness_only_ever_saw_synthetic_data(friday, real_stores, tolerances):
    """CR-5's validation had never run on a real day. Here it does: an identity
    replay of Friday 2026-09-25, loaded from the real stores, must validate --
    with the live side measured against counts taken from the stores DIRECTLY."""
    # -- what the stores hold, counted without the loader --------------------
    log_summaries = support.count_log_summaries(real_stores["log"], [FRIDAY])[FRIDAY]
    buys, fills, sells = support.ledger_counts(real_stores["ledger"], FRIDAY)
    book_reads = support.book_reads_in_window(real_stores["book_root"], FRIDAY)
    open_, close = friday.window_open, friday.window_close

    # -- the loader agrees with the stores -----------------------------------
    assert log_summaries == FRIDAY_SUMMARIES == len(friday.summaries)
    assert buys == FRIDAY_BUYS == len(friday.live_buy_decisions())
    assert (fills, sells) == (FRIDAY_FILLS, FRIDAY_SELLS)
    assert len(friday.rows("fill")) == FRIDAY_FILLS and len(friday.live_sell_fills()) == FRIDAY_SELLS
    assert (
        len([r for r in friday.book if open_ <= r.ingest_ts <= close])
        == book_reads == FRIDAY_BOOK_READS
    )
    assert len(friday.cycle_stamps) == FRIDAY_SUMMARIES

    # -- CR-5 reproduces its known result on the real session ----------------
    # The replay judged is built from the raw stores by a route that shares no code
    # with the loader (see `_independent_records`), so V1/V2/V3/V5 compare two
    # separate readings of the recording, not the loader with itself.
    independent = _independent_records(real_stores, FRIDAY, friday.cycle_stamps)
    assert len(independent) == FRIDAY_SUMMARIES == len(friday.summaries)
    assert sum(len(r.orders) for r in independent) == FRIDAY_BUYS
    assert sum(len(r.exits) for r in independent) == FRIDAY_SELLS
    checks = _v_checks(independent, friday, tolerances)
    assert {k: v.passed for k, v in checks.items()} == dict.fromkeys(("V1", "V2", "V3", "V5"), True)
    assert checks["V1"].measured["total"] == checks["V2"].measured["total"] == FRIDAY_SUMMARIES
    assert (
        checks["V3"].measured["live_total"] == checks["V3"].measured["replay_total"] == FRIDAY_BUYS
    )
    assert checks["V3"].measured["matched"] == FRIDAY_BUYS
    assert checks["V5"].measured["live_total"] == FRIDAY_SELLS
    assert checks["V5"].measured["matched"] == FRIDAY_SELLS
    # ... and the two routes agree cycle by cycle, not just in the totals
    by_at = {r.at: r for r in independent}
    for reading in friday.summaries:
        mine = by_at[reading.at]
        assert (mine.level, mine.candidates, mine.chain_contracts, mine.news_items) == (
            reading.level, reading.cand, reading.chain, reading.news_seen
        )


def test_a_broken_replay_passed_validation_on_the_real_session(friday, tolerances):
    """The negative control: the same real session judges a WRONG replay wrong. A
    check that passes both ways is decoration."""
    good = _identity_records(friday)
    dropped_buy = [
        dataclasses.replace(r, orders=[]) if r.orders else r for r in good
    ]
    assert not validate.check_v3_buy_match(
        dropped_buy, friday.live_buy_decisions(), tolerances=tolerances
    ).passed
    no_exits = [dataclasses.replace(r, exits=[]) for r in good]
    assert not validate.check_v5_exit_match(
        no_exits, friday.live_sell_fills(), tolerances=tolerances
    ).passed
    wrong_level = [
        dataclasses.replace(r, level="L0") if i % 2 else r
        for i, r in enumerate(good)
    ]
    assert not validate.check_v1_level_match(
        wrong_level, friday.summaries, tolerances=tolerances
    ).passed
    wrong_cand = [
        dataclasses.replace(r, candidates=r.candidates + 1) if i % 3 == 0 else r
        for i, r in enumerate(good)
    ]
    assert not validate.check_v2_candidate_count(
        wrong_cand, friday.summaries, tolerances=tolerances
    ).passed


def test_the_real_session_is_a_single_source_recorded_delayed_book(friday):
    book = friday.provenance["book"]
    assert book["sources"] == {"cboe_delayed": FRIDAY_BOOK_READS}
    assert book["mixed_sources"] is False
    assert book["tier_by_snapshot"] == {"recorded_delayed": FRIDAY_BOOK_READS}
    assert book["ingest_clock"]["cboe_delayed"]["is_cycle_clock"] is True  # F1 holds for Cboe
    assert friday.provenance["bars"]["tier"] == "reconstructed_from_log"
    assert friday.provenance["ledger"]["fill_venues"] == {"webull": FRIDAY_FILLS}
    cycles = friday.provenance["cycles"]  # the 60 s cadence the gap tolerance is built on
    assert cycles["n"] == FRIDAY_SUMMARIES and 55 <= cycles["median_spacing_s"] <= 65
    assert friday.solved_rate is None  # `solved_rate` is null on every recorded row: unknown, not zero
    assert friday.provenance["log"]["unattached_in_window"] >= 0


def test_the_book_ingest_was_assumed_to_be_the_cycle_clock(monday):
    """Design F1 says `ingest_ts` is the live cycle's own clock. It is, for the
    delayed Cboe book (exact on Friday). It is NOT for the Webull chain: measured
    on Monday, every read is stamped seconds AFTER its cycle began. The strict
    rule (visible only from `ingest_ts`) therefore serves Monday's book one cycle
    later than live used it; the loader measures and reports that, per source,
    instead of assuming F1."""
    clock = monday.provenance["book"]["ingest_clock"]["webull_chain"]
    assert clock["is_cycle_clock"] is False and clock["exact_matches"] == 0
    assert 1.0 < clock["median_offset_s"] < 30.0
    assert monday.provenance["book"]["tier_by_snapshot"] == {"recorded": clock["n"]}
    assert monday.provenance["book"]["reads_moved_to_their_cycle"] > 300


def test_the_strict_rule_refused_a_session_whose_book_was_recorded(real_stores):
    """Monday's first cycle logged `chain 448` at 09:30:49, and its book was read at
    09:30:55. Under the design's strict rule that cycle has no book and the session
    is refused -- with the cause named -- until the caller opts in to
    `ingesting_cycle`."""
    support.require_recorded_day(real_stores, MONDAY, summaries=MONDAY_SUMMARIES)
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(real_stores, MONDAY)
    assert any("ingesting_cycle" in g.detail for g in caught.value.gaps)


def test_a_session_with_no_recorded_book_was_loaded(real_stores, tmp_path):
    """There is no `date=2026-09-23` partition on disk at all. A replay of that day
    must be refused, not served an empty book. The refusal is about the BOOK, so the
    ledger it is handed is an empty one in the real DDL, not a 177 MB copy of the
    live one: the property needs no ledger rows, and a run should not read the live
    ledger to prove a partition is absent."""
    empty_ledger = tmp_path / "empty_ledger.sqlite3"
    fx.make_ledger(empty_ledger).close()
    with pytest.raises(m.SessionRecordingGap) as caught:
        m.load_session(
            dt.date(2026, 9, 23), book_root=real_stores["book_root"],
            ledger_copy=empty_ledger, log_path=real_stores["log"],
        )
    assert caught.value.gaps[0].kind == "book_partition_missing"


def test_a_session_whose_log_could_not_be_read_loaded_with_the_book_check_off(real_stores):
    """2026-09-18: the log's RTH lines carry no date, so not one summary is read. It
    used to LOAD -- 373 cycles, no summary, the book-gap check silently skipped, a
    mixed nasdaq/cboe book. It is refused, and the cause is named. The premise is
    re-derived from the store: the ledger holds no health event on or before that
    day (F9), which is why the session's health tier is `unrecorded`."""
    support.require_partition(real_stores, dt.date(2026, 9, 18))
    with pytest.raises(m.SessionRecordingGap) as caught:
        _load(real_stores, dt.date(2026, 9, 18))
    assert [g.kind for g in caught.value.gaps] == ["log_summary_missing"]
    assert caught.value.gaps[0].seconds == pytest.approx(6.5 * 3600)
    conn = sqlite3.connect(f"file:{real_stores['ledger']}?mode=ro", uri=True)
    first = conn.execute("SELECT MIN(at) FROM source_health_event").fetchone()[0]
    conn.close()
    assert first is not None and dt.datetime.fromisoformat(first) >= dt.datetime(
        2026, 9, 19, tzinfo=ET
    ), "the ledger holds health events from before 9/19; F9's premise no longer holds"


def test_the_real_seed_carried_the_future(friday):
    """The point-in-time seed built from the real ledger: nothing in it resolved at
    or after the open, no simulator fill survived, no real venue's name did."""
    t0 = dt.datetime(2026, 9, 25, 9, 30, tzinfo=ET)
    seed = m.build_seed_ledger(rows=friday.seed_rows, t0=t0)
    assert seed.dropped_phantom_fills >= 1  # 9/22's simulator fills are in the real ledger
    for row in seed.rows:
        f = row.fields
        assert row.at < t0
        if row.table == "signal_reading" and f["resolved"]:
            assert f["resolved_at"] is not None and f["resolved_at"] < t0
        if row.table == "shadow_prediction" and f["resolved"]:
            assert f["exit_at"] is not None and f["exit_at"] < t0
        if row.table in ("fill", "order_events"):
            assert f["venue"] == "replay"
    assert any(r.table == "signal_reading" for r in seed.rows)


def test_the_bars_fallback_was_trusted_without_running_v7(friday, tolerances):
    """§3.3: the logged-quotes bars are used only once V7 passes. Here V7 RUNS on
    the real session -- the drive recomputed from the rebuilt bars (open = the 09:30
    bar's open; last = the newest CLOSED bar's close, as the design serves them)
    against the drive readings the bot logged -- so the tier is judged, not
    presumed. The measured pass rate is reported, not asserted: a fallback that
    cannot reproduce the recorded open is a finding, not a test failure."""
    opening = next(b for b in friday.bars if b.start == friday.window_open)
    replayed = []
    for reading in friday.drive:
        closed = friday.bars_at(reading.at, allow_unverified_open=True).bars
        if not closed:
            continue
        last = closed[-1].close
        replayed.append(
            m.DriveReading(at=reading.at, pct_from_open=(last - opening.open) / opening.open * 100)
        )
    result = validate.check_v7_drive_match(replayed, friday.drive, tolerances=tolerances)
    assert result.measured["total"] > 100 and result.measured["rate"] is not None
    # ... and what V7 found is enforced: the rebuilt open (385.37) is not the
    # official one the bot logged (384.21), so no bars are served for this session.
    assert friday.provenance["bars"]["open_check"]["logged_official_open"] == 384.21
    assert friday.bars_open_verified is False
    assert friday.bars_at(friday.window_close).bars == ()
