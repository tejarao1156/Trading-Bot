"""LEARN-5 (gap hunt, 20 Nov 2026): ``resolve_due`` graded a "1-hour hold" on the book snapshot nearest the hold's end
within plus or minus 900 s, so a what-if could be graded on an exit up to 15 minutes BEFORE its hold ended (row 1595 of
``long_term_prediction``: due 15:32:02, graded on 15:20:13, +110%, the largest what-if win in the sample). The window is
now one-sided where it matters: a snapshot may be at most ``EXIT_EARLY_GRACE_S`` (two cycles) before the due time, and
up to the tolerance after it. Before it, the prediction is deferred, as a book that has not been written that far is.

Which readers see a changed value: every reader of ``exit_price``, ``pnl_dollars`` and ``resolution`` of rows graded
AFTER this build (the tier promotion, the parameter tuner, the daily review, the page's shadow totals). Rows already
graded are not touched. Measured on the ledger of 20 Nov: 78 of 1,780 graded shadow rows and 105 of 1,563 graded
long_term what-if rows were graded more than two minutes early."""
from __future__ import annotations

import datetime as dt

from tbot.config import load_config
from tbot.learning import shadow as shadow_loop
from tbot.storage import shadow as shadow_db
from tests.test_shadow_loop import (  # noqa: F401 -- fixtures by name
    AT,
    _allowed,
    _intent,
    _result,
    _write_book,
    book,
    conn,
)

OCC = "TSLA260918C00380000"


def _pending(conn):  # noqa: F811
    cfg = load_config(env={})
    shadow_loop.record_forward_cycle(conn, _result([(_intent(), _allowed())]), config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    return AT + dt.timedelta(hours=shadow_loop.hold_hours(cfg))


def test_the_early_grace_is_two_cycles_and_inside_the_tolerance():
    assert shadow_loop.EXIT_EARLY_GRACE_S == 120.0
    assert shadow_loop.EXIT_EARLY_GRACE_S < shadow_loop.DEFAULT_EXIT_TOLERANCE_S


def test_a_what_if_was_graded_on_an_exit_before_its_hold_ended(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(minutes=12), occ=OCC, bid=5.00, ask=5.40)   # 12 min early: not the exit
    held = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1))
    assert held.resolved == 0 and held.deferred == 1, "the prediction was graded on a snapshot 12 minutes early"
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolved is False and row.exit_price is None
    # the book reaches the hold's end: it is graded on THAT snapshot, never on the early one
    _write_book(book, at=exit_at + dt.timedelta(seconds=30), occ=OCC, bid=2.00, ask=2.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=5))
    assert done.resolved == 1 and done.wins == 1
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.exit_price == 2.00 and row.exit_at == exit_at + dt.timedelta(seconds=30)


def test_a_snapshot_one_cycle_early_was_still_the_exit(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(seconds=100), occ=OCC, bid=2.00, ask=2.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1))
    assert done.resolved == 1 and done.deferred == 0
    assert shadow_db.load_shadow_predictions(conn)[0].exit_price == 2.00


def test_the_nearest_snapshot_inside_the_window_won(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(seconds=90), occ=OCC, bid=5.00, ask=5.40)   # inside the grace, farther
    _write_book(book, at=exit_at + dt.timedelta(seconds=20), occ=OCC, bid=2.00, ask=2.40)   # nearest
    shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=5))
    assert shadow_db.load_shadow_predictions(conn)[0].exit_price == 2.00


def test_an_early_snapshot_with_a_book_that_passed_the_window_scored_unknown_not_early(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(minutes=12), occ=OCC, bid=5.00, ask=5.40)
    _write_book(book, at=exit_at + dt.timedelta(hours=5), occ=OCC, bid=9.00, ask=9.40)       # the book got past it
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1))
    assert done.unknown == 1 and done.wins == 0 and done.deferred == 0
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolution == "UNKNOWN" and row.exit_price is None


def test_a_late_snapshot_inside_the_tolerance_still_graded(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at + dt.timedelta(minutes=14), occ=OCC, bid=2.00, ask=2.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=15))
    assert done.resolved == 1 and shadow_db.load_shadow_predictions(conn)[0].exit_price == 2.00


def test_the_summary_counts_the_early_snapshots_it_would_have_used(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(minutes=12), occ=OCC, bid=5.00, ask=5.40)
    held = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1))
    assert held.early_skipped == 1
    clean = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=2))
    assert clean.early_skipped == 1, "it is still waiting on the same early-only book"
    assert shadow_loop.ResolveSummary(0, 0, 0, 0).early_skipped == 0


# ---------------------------------------------------------------------------- V1: the break is marked on the row


def test_a_row_graded_by_the_old_window_was_not_marked():
    """The new window grades only snapshots at most ``EXIT_EARLY_GRACE_S`` before the due time. A row graded earlier
    than that was graded by the old rule; ``PredictionRow.graded_before_hold_ended`` says so, so a reader that pools
    old and new grades can filter instead of guessing (the break in the what-if series, review finding V1)."""
    import dataclasses

    from tests.eod_review_fixture import OPEN, prediction

    row = prediction(at=OPEN)
    edge = shadow_db.EXIT_EARLY_GRACE_S
    assert edge == shadow_loop.EXIT_EARLY_GRACE_S == 120.0, "one value, named once"
    due = row.resolve_after
    assert row.exit_at == due and row.graded_before_hold_ended is False

    def early(seconds):
        return dataclasses.replace(row, exit_at=due - dt.timedelta(seconds=seconds))

    assert early(121).graded_before_hold_ended is True
    assert early(120).graded_before_hold_ended is False, "exactly at the edge is inside the new window"
    assert early(100).graded_before_hold_ended is False
    assert early(12 * 60).graded_before_hold_ended is True                # row 1595: 11.8 minutes early
    assert dataclasses.replace(row, exit_at=due + dt.timedelta(minutes=14)).graded_before_hold_ended is False
    assert dataclasses.replace(row, exit_at=None, resolved=False,
                               resolution=None).graded_before_hold_ended is False   # unknown is not early


def test_the_marker_agrees_with_what_resolve_due_will_grade(conn, book, tmp_path):  # noqa: F811
    """A row the new rule grades is never marked; the marker and the window share the one constant."""
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(seconds=110), occ=OCC, bid=2.00, ask=2.40)
    shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1))
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolved is True and row.graded_before_hold_ended is False


# ---------------------------------------------------------------------------- V3: nearest, not latest and not earliest


def test_an_early_snapshot_nearer_than_a_late_one_won(conn, book, tmp_path):  # noqa: F811
    """Nearest by distance, inside the window. The earlier test has the nearer snapshot also the LATEST one, so a
    grader that took the latest snapshot of the window (up to 900 s after the hold ended) passed it. Here the nearer
    one is the EARLIER: 10 s before the due time against 100 s after it."""
    exit_at = _pending(conn)
    _write_book(book, at=exit_at - dt.timedelta(seconds=10), occ=OCC, bid=2.00, ask=2.40)    # nearest
    _write_book(book, at=exit_at + dt.timedelta(seconds=100), occ=OCC, bid=5.00, ask=5.40)   # later, farther
    shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=5))
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.exit_price == 2.00 and row.exit_at == exit_at - dt.timedelta(seconds=10)
