"""The end-of-day review's streams: independent counts, unknown rows, kinds kept apart, degraded windows."""
from __future__ import annotations

import datetime as dt

from tbot.learning.shadow import independent_rows
from tbot.research import eod_review as er
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL, DegradedWindow
from tests.eod_review_fixture import OPEN, prediction


def test_an_overlapping_what_if_stream_was_summed_as_that_many_trades():
    """100 one-hour what-if rows a minute apart over 17 contracts are about 2 independent trades, not
    100: the raw sum is shown only as the overlapping figure that overstates."""
    rows = [prediction(at=OPEN + dt.timedelta(minutes=i), signal=CONFIDENCE_REFUSAL_SIGNAL,
                       risk_allowed=False, refusing_rule="CONFIDENCE_BELOW_THRESHOLD",
                       occ=f"TSLA2612{4 + i % 17:02d}C00400000", pnl=-20.0 if i % 10 else 40.0,
                       resolution="LOSS" if i % 10 else "WIN", rid=i + 1)
            for i in range(100)]
    stats = er.stream_stats("opening_drive", "what_if", CONFIDENCE_REFUSAL_SIGNAL, rows)
    assert stats.rows == 100 and stats.contracts == 17 and stats.graded == 100
    assert stats.independent_n == len(independent_rows(rows)) == 2
    assert stats.independent_n < stats.graded
    assert stats.raw_net == round(sum(r.pnl_dollars for r in rows), 2)
    assert stats.floor == er.INSUFFICIENT


def test_a_row_with_no_recorded_exit_was_counted_as_a_loss():
    t = OPEN
    rows = [
        prediction(at=t, resolution="WIN", pnl=10.0, rid=1),
        prediction(at=t + dt.timedelta(hours=2), resolution="LOSS", pnl=-5.0, rid=2),
        prediction(at=t + dt.timedelta(hours=4), resolution="UNKNOWN", pnl=None, rid=3),
        prediction(at=t + dt.timedelta(hours=6), resolution="WIN", pnl=None, rid=4),
        prediction(at=t + dt.timedelta(hours=8), resolved=False, rid=5),
    ]
    stats = er.stream_stats("opening_drive", "shadow", "opening_drive", rows)
    assert (stats.graded, stats.unknown, stats.open) == (2, 2, 1)
    assert stats.raw_losses == 1 and stats.raw_wins == 1 and stats.raw_net == 5.0
    assert not er.is_graded(rows[2]) and not er.is_graded(rows[3])


def test_a_degraded_window_row_was_graded():
    inside = prediction(at=OPEN, rid=1)
    outside = prediction(at=OPEN + dt.timedelta(hours=5), rid=2)
    window = DegradedWindow(start=OPEN - dt.timedelta(minutes=5), end=OPEN + dt.timedelta(hours=3),
                            cycles=3, markers=("HOST GAP",), source="host_gap")
    stats = er.stream_stats("opening_drive", "shadow", "opening_drive", [inside, outside], [window])
    assert stats.rows == 1 and stats.excluded_degraded == 1


def test_a_what_if_row_was_mixed_into_the_shadow_stream():
    t = OPEN
    rows = [
        prediction(at=t, signal="opening_drive", risk_allowed=True, rid=1),
        prediction(at=t + dt.timedelta(minutes=1), signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
                   refusing_rule="CONFIDENCE_BELOW_THRESHOLD", rid=2),
        prediction(at=t + dt.timedelta(minutes=2), signal="macd_rsi", risk_allowed=False,
                   refusing_rule="R7", rid=3),
        prediction(at=t + dt.timedelta(minutes=3), signal="long_term", risk_allowed=False,
                   refusing_rule="R6;R7", table="long_term_prediction", rid=4),
    ]
    streams = {(s.strategy, s.kind): s for s in er.group_streams(rows)}
    assert set(streams) == {("opening_drive", "shadow"), ("opening_drive", "what_if"),
                            ("macd_rsi", "what_if"), ("long_term", "what_if")}
    assert streams[("opening_drive", "shadow")].rows == 1
    assert streams[("opening_drive", "what_if")].label == CONFIDENCE_REFUSAL_SIGNAL
    assert "refused by a risk rule" in streams[("macd_rsi", "what_if")].label


def test_a_floor_word_was_given_below_the_floor():
    assert er.floor_word(29, 15) == er.INSUFFICIENT
    assert er.floor_word(30, 14) == er.INSUFFICIENT
    assert er.floor_word(30, 15) != er.INSUFFICIENT
    assert er.floor_word(0, 0) == er.INSUFFICIENT


def test_the_coverage_counted_snapshots_and_not_minutes():
    from tbot.market_calendar import session_for

    session = session_for(dt.date(2026, 11, 18))
    snaps = [OPEN + dt.timedelta(seconds=s) for s in (5, 20)]           # one minute, two snapshots
    snaps += [OPEN + dt.timedelta(minutes=m) for m in (1, 2)]
    snaps += [OPEN - dt.timedelta(minutes=3)]                            # before the open: ignored
    cov = er.book_coverage(snaps, session)
    assert (cov.session_minutes, cov.covered_minutes, cov.snapshots) == (390, 3, 4)
    assert cov.share == 3 / 390
    assert er.book_coverage([], session).share is None
