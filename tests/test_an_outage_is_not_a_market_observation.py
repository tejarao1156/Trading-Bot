"""The shadow record read back honestly: its real sample size, minus the outage.

``shadow_prediction`` is the harshest measurement this store holds -- 136 rows,
all resolved, 12.5% wins, a median of -22.4% per prediction. It is also the
most easily overstated, in two separate ways this file is named after:

* 113 of the 136 land on one day and describe the same handful of contracts
  over overlapping two-hour holds. They are not 136 independent facts.
* 12 of them resolved inside a four-hour window on 2026-09-21 during which the
  desk could not place, amend or cancel anything -- 244, 198 and 129
  consecutive refused cycles across three positions. *An outage is not a market
  condition.*

The tests that matter most are
``test_a_prediction_that_resolved_while_the_desk_was_blocked_is_not_a_market_observation``,
``test_the_degraded_window_is_found_from_the_record_not_from_a_hardcoded_date``
and ``test_a_rejection_stamp_is_parsed_never_compared_as_text``.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

import tbot.engine as engine_mod
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    DESK_BLOCKED_MARKERS,
    degraded_windows,
    graded_by_signal,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.storage.trades import record_rejection

DAY = dt.date(2026, 9, 21)
OPEN_ = dt.datetime(2026, 9, 21, 13, 40, tzinfo=dt.UTC)
BLOCKED = "EXIT NOT SENT: TSLA260925C00402500 has had its exit held back on 244 consecutive cycles because the standing sell at the venue could not be confirmed withdrawn."


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _predict(conn, *, at, occ="TSLA260925C00400000", signal="opening_drive",
             hold_h=2.0, resolution="LOSS", pnl=-30.0, pct=-0.25,
             exit_at=None, market_date=DAY):
    """One recorded prediction, resolved unless ``resolution`` is None."""
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=market_date, rank=1, occ_symbol=occ,
        root="TSLA", right="C", strike=400.0, expiry=dt.date(2026, 9, 25),
        dte=4, entry_price=1.20, bid=1.10, ask=1.30, mid=1.20, delta=0.3,
        gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=400.0,
        spot_source="t", signal=signal, confidence=0.55, hold_hours=hold_h,
        risk_allowed=True, refusing_rule=None, quantity=1, resolve_after=due)
    if resolution is None:
        return
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(
        conn, int(row["id"]), exit_at=(exit_at or due),
        exit_price=(1.20 + (pnl or 0) / 100.0), exit_source="book",
        pnl_dollars=pnl, pnl_pct=pct, resolution=resolution)


def _outage(conn, *, start, cycles=249, step_s=60, detail=BLOCKED):
    """``cycles`` consecutive cycles reporting the desk unable to act."""
    for i in range(cycles):
        record_rejection(conn, as_of=start + dt.timedelta(seconds=i * step_s),
                         rule_code="NO_CANDIDATE", detail=f"{detail} #{i}")


# ------------------------------------------------- the outage is excluded
def test_a_prediction_that_resolved_while_the_desk_was_blocked_is_not_a_market_observation(conn):
    """Four hours on 2026-09-21 in which no exit could be sent.

    Whatever a prediction did in that window is a fact about the plumbing.
    Counting it as evidence about a strategy is the mistake section 5 names.
    """
    blocked_from = OPEN_ + dt.timedelta(hours=2)
    _outage(conn, start=blocked_from, cycles=240)
    # One resolving before the block, one resolving inside it.
    _predict(conn, at=OPEN_, exit_at=OPEN_ + dt.timedelta(hours=2) -
             dt.timedelta(minutes=5), resolution="LOSS", pnl=-40.0, pct=-0.4)
    _predict(conn, at=OPEN_ + dt.timedelta(minutes=30),
             occ="TSLA260925C00397500",
             exit_at=blocked_from + dt.timedelta(hours=1),
             resolution="WIN", pnl=17.0, pct=0.17)

    rec = graded_by_signal(conn)
    assert rec.rows_read == 2
    assert rec.excluded_degraded == 1
    (drive,) = rec.by_signal
    assert drive.n == 1
    assert drive.wins == 0, "a win from inside the outage was counted"
    assert drive.net_dollars == pytest.approx(-40.0)
    assert drive.excluded_degraded == 1


def test_the_excluded_record_is_available_unfiltered_so_the_outage_can_be_priced(conn):
    """"What did the outage cost" is a different question from "what does the
    market say", and both are askable."""
    blocked_from = OPEN_ + dt.timedelta(hours=2)
    _outage(conn, start=blocked_from, cycles=240)
    _predict(conn, at=OPEN_ + dt.timedelta(minutes=30),
             exit_at=blocked_from + dt.timedelta(hours=1),
             resolution="WIN", pnl=17.0, pct=0.17)

    raw = graded_by_signal(conn, exclude_degraded=False)
    assert raw.excluded_degraded == 0
    assert raw.by_signal[0].n == 1 and raw.by_signal[0].wins == 1
    # The windows are still reported even when nothing is removed by them,
    # because a reader must be able to see the outage they were not charged for.
    assert graded_by_signal(conn).windows


def test_a_signal_whose_every_row_was_excluded_still_appears(conn):
    """Vanishing from the report is how an exclusion stops being visible."""
    blocked_from = OPEN_ + dt.timedelta(hours=2)
    _outage(conn, start=blocked_from, cycles=240)
    _predict(conn, at=OPEN_ + dt.timedelta(minutes=30), signal="mean_reversion",
             exit_at=blocked_from + dt.timedelta(hours=1))

    rec = graded_by_signal(conn)
    (mr,) = rec.by_signal
    assert mr.signal == "mean_reversion"
    assert mr.n == 0 and mr.excluded_degraded == 1
    assert mr.net_dollars is None, "no graded row is not a flat $0.00"


def test_net_dollars_does_not_repeat_the_same_resolved_trade_once_per_overlapping_row(conn):
    """Audit 2026-11-07 section 3.4: the loop re-records the same live
    candidate every cycle it stays the top pick, so three rows describing
    one $17 win, 60 seconds apart, over the identical two-hour hold, must
    sum to $17 -- not $51. `n` is still 3 (it is a row count, not a sample
    size); `effective_n`/`net_dollars` must agree on the single independent
    trade underneath."""
    _predict(conn, at=OPEN_, pnl=17.0, pct=0.17, resolution="WIN")
    _predict(conn, at=OPEN_ + dt.timedelta(minutes=1), pnl=17.0, pct=0.17,
             resolution="WIN")
    _predict(conn, at=OPEN_ + dt.timedelta(minutes=2), pnl=17.0, pct=0.17,
             resolution="WIN")

    (drive,) = graded_by_signal(conn).by_signal
    assert drive.n == 3, "a row count, not a sample size"
    assert drive.effective_n == 1, "all three rows share one overlapping hold"
    assert drive.net_dollars == pytest.approx(17.0), (
        "net_dollars must track effective_n's own subset, not every graded row")


def test_the_degraded_window_is_found_from_the_record_not_from_a_hardcoded_date(conn):
    """A hard-coded "today" is wrong the morning after the first outage
    nobody remembered to edit it for."""
    long_ago = dt.datetime(2026, 4, 2, 15, 0, tzinfo=dt.UTC)
    _outage(conn, start=long_ago, cycles=60)
    _predict(conn, at=long_ago - dt.timedelta(hours=1),
             market_date=dt.date(2026, 4, 2),
             exit_at=long_ago + dt.timedelta(minutes=10))

    (window,) = degraded_windows(conn)
    assert window.start == long_ago
    assert window.cycles == 60
    assert window.markers == ("EXIT NOT SENT",)
    assert graded_by_signal(conn).excluded_degraded == 1


def test_two_separate_outages_are_two_windows_not_one(conn):
    """The gap between them is not degraded, and a single window spanning
    both would exclude the healthy hours in the middle."""
    first = OPEN_
    second = OPEN_ + dt.timedelta(hours=3)
    _outage(conn, start=first, cycles=10)
    _outage(conn, start=second, cycles=10)
    windows = degraded_windows(conn)
    assert len(windows) == 2
    assert windows[0].start == first and windows[1].start == second

    # A prediction resolving in the clear hour between them is kept.
    _predict(conn, at=first, exit_at=first + dt.timedelta(hours=1, minutes=30))
    assert graded_by_signal(conn).excluded_degraded == 0


def test_a_rejection_stamp_is_parsed_never_compared_as_text(conn):
    """The defect this repository has now paid for three times.

    ``record_rejection`` writes ``as_of.isoformat()`` unchanged, and the
    engine's clock is Eastern, so an outage can be stamped
    ``2026-09-21T11:51:11-04:00`` -- which is 15:51 UTC. Compared as text it
    sorts before a UTC ``13:00:00+00:00`` it actually follows, and the window
    lands four hours early: every prediction inside the real outage is kept and
    an hour of healthy market is thrown away instead.
    """
    eastern = dt.timezone(dt.timedelta(hours=-4))
    start_et = dt.datetime(2026, 9, 21, 11, 51, tzinfo=eastern)   # 15:51Z
    _outage(conn, start=start_et, cycles=70)                      # -> 17:00Z

    (window,) = degraded_windows(conn)
    assert window.start == dt.datetime(2026, 9, 21, 15, 51, tzinfo=dt.UTC)
    assert window.end == dt.datetime(2026, 9, 21, 17, 0, tzinfo=dt.UTC)

    inside = dt.datetime(2026, 9, 21, 15, 55, tzinfo=dt.UTC)
    _predict(conn, at=inside - dt.timedelta(hours=2), exit_at=inside)
    assert graded_by_signal(conn).excluded_degraded == 1, (
        "an Eastern-stamped outage put the window four hours early")


def test_the_marker_this_reads_is_still_the_marker_the_engine_writes():
    """A sentence matched here is a sentence written there, and the coupling
    fails the build rather than asking anybody to remember it."""
    src = pathlib.Path(engine_mod.__file__).read_text()
    for marker in DESK_BLOCKED_MARKERS:
        assert marker in src, (
            f"{marker!r} is no longer written by the engine, so every window "
            f"it finds would be empty and every outage would read as market")


# --------------------------------------------- a row count is not a sample
def test_one_hundred_and_thirty_six_overlapping_rows_are_not_one_hundred_and_thirty_six_facts(conn):
    """The live shape: consecutive 60-second cycles against a two-hour hold.

    A reader handed only ``n`` builds an interval about six times too narrow,
    and narrow in the direction that admits a claim.
    """
    for i in range(120):
        _predict(conn, at=OPEN_ + dt.timedelta(minutes=i),
                 occ=f"TSLA260925C0040{i:04d}")
    (drive,) = graded_by_signal(conn).by_signal
    assert drive.n == 120
    assert drive.sessions == 1, "120 rows from one session is one session"
    assert drive.effective_n <= 2, (
        f"120 rows a minute apart on a two-hour hold scored as "
        f"{drive.effective_n} independent windows")
    assert "session(s)" in drive.describe()
    assert "independent window(s)" in drive.describe()


def test_the_effective_count_is_the_repositorys_own_sweep_and_not_a_second_one(conn):
    """One definition of independence. Two that can drift apart is the shape
    this repository has already paid for."""
    from tbot.learning.shadow import independent_rows
    from tbot.storage.shadow import load_shadow_predictions

    for i in range(40):
        _predict(conn, at=OPEN_ + dt.timedelta(minutes=i * 7),
                 occ=f"TSLA260925C0041{i:04d}")
    (drive,) = graded_by_signal(conn).by_signal
    graded = [r for r in load_shadow_predictions(conn)
              if r.resolution in ("WIN", "LOSS")]
    assert drive.effective_n == len(independent_rows(graded))


def test_the_resolved_window_travels_with_the_record(conn):
    """A rate with no window is a rate nobody can point-in-time gate."""
    _predict(conn, at=OPEN_)
    _predict(conn, at=OPEN_ + dt.timedelta(hours=1),
             occ="TSLA260925C00397500")
    (drive,) = graded_by_signal(conn).by_signal
    assert drive.resolved_from == OPEN_ + dt.timedelta(hours=2)
    assert drive.resolved_to == OPEN_ + dt.timedelta(hours=3)


def test_an_unknown_outcome_is_counted_and_never_folded_into_a_loss(conn):
    """Dropping it is survivorship bias; calling it a loss is invention."""
    _predict(conn, at=OPEN_, resolution="UNKNOWN", pnl=None, pct=None)
    _predict(conn, at=OPEN_ + dt.timedelta(hours=1),
             occ="TSLA260925C00397500", resolution="LOSS")
    (drive,) = graded_by_signal(conn).by_signal
    assert drive.unknown == 1
    assert drive.n == 1 and drive.losses == 1 and drive.wins == 0


def test_a_prediction_still_pending_is_not_an_outcome(conn):
    """Unresolved rows are read, placed on the timeline by their due instant,
    and counted in neither column."""
    _predict(conn, at=OPEN_, resolution=None)
    rec = graded_by_signal(conn)
    assert rec.rows_read == 1
    (drive,) = rec.by_signal
    assert drive.n == 0 and drive.unknown == 0
    assert drive.median_pnl_pct is None
