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


def test_a_what_if_was_graded_on_a_book_nine_thousand_seconds_late(conn, book, tmp_path):  # noqa: F811
    """LEARN-5's upper edge (verifier note 4 of G3): widening the late side of the window from 900 s to 9,000 s passed
    the 12 tests of the branch and the 130 of the eight ``resolve_due`` files, because every late snapshot a test wrote
    sat inside 900 s. A snapshot more than ``DEFAULT_EXIT_TOLERANCE_S`` after the due time is not the exit: the book
    has passed the window with nothing in it, so the row scores UNKNOWN and never takes that bid. The edge itself is
    inside (the old tolerance, unchanged by LEARN-5)."""
    tolerance = shadow_loop.DEFAULT_EXIT_TOLERANCE_S
    assert tolerance == 900.0, "the late side is the old 900 s; a change of it is a change of what is graded"
    exit_at = _pending(conn)
    _write_book(book, at=exit_at + dt.timedelta(seconds=tolerance + 1), occ=OCC, bid=2.00, ask=2.40)
    _write_book(book, at=exit_at + dt.timedelta(seconds=9000), occ=OCC, bid=3.00, ask=3.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(seconds=9100))
    assert done.unknown == 1 and done.wins == 0 and done.losses == 0 and done.deferred == 0, done
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolution == "UNKNOWN" and row.exit_price is None, "the row was graded on a bid more than 900 s late"


def test_a_snapshot_exactly_at_the_late_edge_was_still_the_exit(conn, book, tmp_path):  # noqa: F811
    exit_at = _pending(conn)
    _write_book(book, at=exit_at + dt.timedelta(seconds=shadow_loop.DEFAULT_EXIT_TOLERANCE_S), occ=OCC, bid=2.00,
                ask=2.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=exit_at + dt.timedelta(seconds=1000))
    assert done.resolved == 1 and done.unknown == 0
    assert shadow_db.load_shadow_predictions(conn)[0].exit_price == 2.00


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


# ---------------------------------------------------------------------------- V7: never before the entry


def test_a_short_hold_was_graded_on_a_snapshot_from_before_its_entry(conn, book, tmp_path):  # noqa: F811
    """``exit_instant`` returns the entry itself for a candidate inside the flatten window, so a hold can be a few
    seconds long. The early side of the window (120 s) then reached before the ENTRY, and a snapshot from before the
    prediction existed could be its exit (the old window reached 900 s). The early side is the shorter of the grace and
    the hold: never before the entry. 0 of 3,455 live rows had such a hold on 20 Nov; this makes it impossible."""
    from tests.eod_review_fixture import add_prediction

    add_prediction(conn, at=AT, signal="opening_drive", risk_allowed=True, occ=OCC, right="C", hold_h=60.0 / 3600.0)
    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolve_after == AT + dt.timedelta(seconds=60), "the premise: a hold of 60 seconds"
    now = AT + dt.timedelta(seconds=200)
    _write_book(book, at=AT - dt.timedelta(seconds=30), occ=OCC, bid=5.00, ask=5.40)   # 90 s before the due time: inside
    held = shadow_loop.resolve_due(conn, str(tmp_path), now=now)                       # 120 s, but before the entry
    assert held.resolved == 0 and held.deferred == 1, "graded on a snapshot from before the prediction existed"
    assert shadow_db.load_shadow_predictions(conn)[0].exit_price is None
    _write_book(book, at=AT + dt.timedelta(seconds=20), occ=OCC, bid=2.00, ask=2.40)   # after the entry, 40 s early
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=now)
    assert done.resolved == 1
    got = shadow_db.load_shadow_predictions(conn)[0]
    assert got.exit_price == 2.00 and got.exit_at == AT + dt.timedelta(seconds=20)


def test_a_snapshot_at_the_entry_instant_was_the_earliest_exit_of_a_short_hold(conn, book, tmp_path):  # noqa: F811
    from tests.eod_review_fixture import add_prediction

    add_prediction(conn, at=AT, signal="opening_drive", risk_allowed=True, occ=OCC, right="C", hold_h=60.0 / 3600.0)
    _write_book(book, at=AT, occ=OCC, bid=2.00, ask=2.40)
    done = shadow_loop.resolve_due(conn, str(tmp_path), now=AT + dt.timedelta(seconds=200))
    assert done.resolved == 1 and shadow_db.load_shadow_predictions(conn)[0].exit_price == 2.00
