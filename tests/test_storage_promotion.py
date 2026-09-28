"""Baseline coverage for `tbot.storage.promotion`.

The named-after-the-mistake regressions live in
`test_a_promotion_flipped_mid_session.py`. This file is the ordinary
round-trip and schema coverage.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.research.readiness import Readiness
from tbot.storage import promotion as sp

MARKET_DATE = dt.date(2026, 9, 28)


def _verdict() -> Readiness:
    return Readiness(
        ready=True, trades=40, trading_days=20, win_rate=0.65,
        wilson_low=0.42, breakeven=0.40, net_after_costs=103.95,
        net_after_haircut=50.0, max_drawdown=0.05, n_trials=16,
        notes=["a note"])


def test_ensure_schema_is_idempotent():
    conn = sqlite3.connect(":memory:")
    sp.ensure_schema(conn)
    sp.ensure_schema(conn)  # must not raise on a second call


def test_record_and_load_round_trips_every_field():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    verdict = _verdict()
    assert sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=verdict, independent_windows=32,
        evaluated_at=at)

    record = sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive")

    assert record.market_date == MARKET_DATE
    assert record.path == "opening_drive"
    assert record.fingerprint == "fp-1"
    assert record.ready is True
    assert record.trades == 40
    assert record.independent_windows == 32
    assert record.net_after_costs == 103.95
    assert record.failures == []
    assert record.notes == ["a note"]
    assert record.summary == verdict.summary()


def test_a_different_path_on_the_same_date_is_its_own_row():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), evaluated_at=at)
    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="momentum",
        fingerprint="fp-2", verdict=_verdict(), evaluated_at=at)

    a = sp.load_promotion_verdict(conn, market_date=MARKET_DATE,
                                  path="opening_drive")
    b = sp.load_promotion_verdict(conn, market_date=MARKET_DATE,
                                  path="momentum")
    assert a.fingerprint == "fp-1"
    assert b.fingerprint == "fp-2"


def test_a_different_date_for_the_same_path_is_its_own_row():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 9, 28), path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), evaluated_at=at)
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 9, 29), path="opening_drive",
        fingerprint="fp-2", verdict=_verdict(), evaluated_at=at)

    a = sp.load_promotion_verdict(conn, market_date=dt.date(2026, 9, 28),
                                  path="opening_drive")
    b = sp.load_promotion_verdict(conn, market_date=dt.date(2026, 9, 29),
                                  path="opening_drive")
    assert a.fingerprint == "fp-1"
    assert b.fingerprint == "fp-2"


def test_a_write_against_a_broken_connection_is_reported_not_raised():
    conn = sqlite3.connect(":memory:")
    conn.close()
    ok = sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC))
    assert ok is False


def test_a_read_against_a_broken_connection_is_none_not_raised():
    conn = sqlite3.connect(":memory:")
    conn.close()
    assert sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive") is None


# --------------------------------------------------------------------------
# Round-2 review, N4: a plain (non-autocommit) file connection must not lose
# a written row silently. The suite's other tests all use `sqlite3.connect
# (":memory:")` with the DEFAULT isolation level (`""`, an implicit
# transaction) too -- but ":memory:" dies with the connection either way, so
# none of them can tell "committed" from "never flushed" apart. This test
# uses a real file and a SECOND, independent connection to read it back,
# which only sees a committed write.
# --------------------------------------------------------------------------

def test_record_promotion_verdict_commits_on_a_non_autocommit_connection(tmp_path):
    """Mistake this guards: `storage.db.connect` opens with
    `isolation_level=None` (autocommit), so a missing `conn.commit()` here
    was invisible against every connection this module was ever tested with.
    A caller that instead hands in a plain `sqlite3.connect(path)` file
    connection -- the default isolation level, an implicit transaction --
    would have the row silently discarded the moment the writer's connection
    closed, indistinguishable from "recorded" until the next boot found no
    verdict at all.
    """
    db_path = tmp_path / "promotion.sqlite3"
    writer = sqlite3.connect(str(db_path))  # DEFAULT isolation level, on purpose
    assert sp.record_promotion_verdict(
        writer, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), independent_windows=32,
        evaluated_at=dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC))
    writer.close()  # no explicit commit call from the test itself

    reader = sqlite3.connect(str(db_path))
    record = sp.load_promotion_verdict(
        reader, market_date=MARKET_DATE, path="opening_drive")
    reader.close()

    assert record is not None, (
        "the row was not committed before the writer's connection closed")
    assert record.fingerprint == "fp-1"
    assert record.independent_windows == 32


# --------------------------------------------------------------------------
# evidence_cutoffs (B1, RB1, RB2: the per-path evidence cutoff is the start of
# the CURRENT contiguous run of the running fingerprint, survives a restart,
# and is never "unrestricted" when unknown).
# --------------------------------------------------------------------------

def _at(day: dt.date, hour_utc: int = 13) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour_utc, 30, tzinfo=dt.UTC)


def _rec(conn, day: dt.date, fingerprint: str, *, path: str = "opening_drive",
         hour_utc: int = 13) -> None:
    assert sp.record_promotion_verdict(
        conn, market_date=day, path=path, fingerprint=fingerprint,
        verdict=_verdict(), evaluated_at=_at(day, hour_utc))


def _cutoff(conn, fingerprint: str, as_of: dt.date,
            path: str = "opening_drive") -> dt.date | None:
    cutoffs = sp.evidence_cutoffs(
        conn, running_fingerprint_of={path: fingerprint}, market_date=as_of)
    assert cutoffs is not None
    return cutoffs.get(path)


def test_evidence_cutoffs_is_the_first_date_of_an_unbroken_run():
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 3, 1), "fp-b")
    _rec(conn, dt.date(2026, 3, 2), "fp-b")
    assert _cutoff(conn, "fp-b", dt.date(2026, 3, 3)) == dt.date(2026, 3, 1)


def test_evidence_cutoffs_does_not_move_forward_on_a_restart():
    """Re-recording the SAME fingerprint on a later date (what a restart that
    changes nothing does) must not move the cutoff forward -- it is read back
    from what was already written, never re-derived from "today"."""
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 3, 1), "fp-b")
    before_restart = _cutoff(conn, "fp-b", dt.date(2026, 3, 10))
    _rec(conn, dt.date(2026, 3, 10), "fp-b")
    after_restart = _cutoff(conn, "fp-b", dt.date(2026, 3, 11))
    assert after_restart == before_restart == dt.date(2026, 3, 1)


def test_evidence_cutoffs_restarts_on_a_revert_rather_than_reusing_an_old_run():
    """RB1 at the storage level: A, then B, then A again. A's current run
    begins on the revert, not on A's first appearance ever."""
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 1, 1), "fp-a")
    _rec(conn, dt.date(2026, 1, 10), "fp-b")
    _rec(conn, dt.date(2026, 3, 1), "fp-a")
    assert _cutoff(conn, "fp-a", dt.date(2026, 3, 2)) == dt.date(2026, 3, 1)
    # ...and before the revert row exists, A has no current run at all.
    conn2 = sqlite3.connect(":memory:")
    _rec(conn2, dt.date(2026, 1, 1), "fp-a")
    _rec(conn2, dt.date(2026, 1, 10), "fp-b")
    assert _cutoff(conn2, "fp-a", dt.date(2026, 3, 1)) == dt.date(2026, 3, 1)


def test_a_run_that_began_mid_session_starts_on_that_date():
    """A restart after a config change writes the new fingerprint's first row
    later on a date the old one was already recorded. Recording order breaks
    the tie inside the date, so the new run starts ON that date, not the next
    one."""
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 3, 2), "fp-a", hour_utc=13)
    _rec(conn, dt.date(2026, 3, 2), "fp-b", hour_utc=16)
    assert _cutoff(conn, "fp-b", dt.date(2026, 3, 5)) == dt.date(2026, 3, 2)
    # ...and a switch BACK to A mid-session is a new run of A on that date.
    _rec(conn, dt.date(2026, 3, 5), "fp-a", hour_utc=13)
    assert _cutoff(conn, "fp-b", dt.date(2026, 3, 6)) == dt.date(2026, 3, 6)


def test_evidence_cutoffs_is_per_path():
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 3, 1), "fp-a")
    _rec(conn, dt.date(2026, 2, 1), "fp-a", path="momentum")
    _rec(conn, dt.date(2026, 3, 5), "fp-b", path="momentum")
    cutoffs = sp.evidence_cutoffs(
        conn, running_fingerprint_of={"opening_drive": "fp-a",
                                      "momentum": "fp-a"},
        market_date=dt.date(2026, 3, 10))
    assert cutoffs == {"opening_drive": dt.date(2026, 3, 1),
                       "momentum": dt.date(2026, 3, 10)}


def test_an_unrecorded_fingerprint_is_cut_off_at_the_evaluation_date():
    """RB2: no history for the running fingerprint -- always the case on the
    first evaluation after a change -- is the evaluation's own market date,
    never "no cutoff"."""
    conn = sqlite3.connect(":memory:")
    assert _cutoff(conn, "never-recorded", MARKET_DATE) == MARKET_DATE


def test_evidence_cutoffs_reads_only_the_history_up_to_the_evaluation_date():
    """Point in time: a pass evaluated as of Feb 1 cannot see that the
    configuration later changed on Mar 1."""
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 1, 1), "fp-a")
    _rec(conn, dt.date(2026, 3, 1), "fp-b")
    assert _cutoff(conn, "fp-a", dt.date(2026, 2, 1)) == dt.date(2026, 1, 1)


def test_evidence_cutoffs_against_a_broken_connection_is_none_not_raised():
    """RB2: unreadable history is reported as unreadable (``None``: promote
    nothing), never as "never seen", which would be a cutoff."""
    conn = sqlite3.connect(":memory:")
    conn.close()
    assert sp.evidence_cutoffs(
        conn, running_fingerprint_of={"opening_drive": "fp-1"},
        market_date=MARKET_DATE) is None


def test_evidence_cutoffs_refuses_a_timestamp_for_a_market_date():
    """A datetime is not a market date: which Eastern date it names depends
    on a zone the caller did not state. Refused, never guessed."""
    conn = sqlite3.connect(":memory:")
    assert sp.evidence_cutoffs(
        conn, running_fingerprint_of={"opening_drive": "fp-1"},
        market_date=dt.datetime(2026, 3, 1, 23, 0, tzinfo=dt.UTC)) is None


def test_a_path_with_no_running_fingerprint_gets_no_cutoff():
    """A path whose running fingerprint is unknown has no run to start, so it
    is left out -- and `evaluate` judges a path left out on no evidence."""
    conn = sqlite3.connect(":memory:")
    _rec(conn, dt.date(2026, 3, 1), "fp-a")
    cutoffs = sp.evidence_cutoffs(
        conn, running_fingerprint_of={"opening_drive": ""},
        market_date=dt.date(2026, 3, 2))
    assert cutoffs == {}
