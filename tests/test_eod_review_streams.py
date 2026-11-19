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
    assert stats.sample_note == "noisy"                      # a shadow stream: a noise label, not the floor word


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


def test_the_trades_by_kind_section_was_drawn_without_its_kinds_apart():
    """One line per strategy and kind, a block that could not be read said so, and the right and wrong
    rows are named; nothing is pooled across kinds."""
    row = {"contract": "TSLA261204P00360000", "pnl_dollars": -290.13, "at": "11:05", "gate": "stop",
           "result": "loss", "repeats": 1}
    win = {"contract": "TSLA261204C00400000", "pnl_dollars": 40.0, "at": "10:05", "gate": "target",
           "result": "win", "repeats": 2}
    payload = {"days": [{"strategies": [
        {"name": "long_term", "kinds": {
            "paper": {"ok": True, "counts": {"rows": 2, "contracts": 2, "independent_n": 2, "independent_wins": 1,
                                             "independent_net": -250.13, "verdict": "insufficient",
                                             "unknown": 0, "open": 0, "excluded_degraded": 0},
                      "rows": [row, win]},
            "what_if": {"ok": False, "note": "the table could not be read", "counts": None, "rows": []}}},
        {"name": "macd_rsi", "kinds": {"blocked": {"ok": True, "counts": {"rows": 1, "bars": 70, "signals": 1},
                                                   "rows": [{"contract": None, "side": "call", "at": "14:30",
                                                             "gate": "no-contract"}]}}},
        {"name": "signal_desk", "kinds": {"shadow": {"ok": True, "counts": {"rows": 0}, "rows": []}}},
    ], "ceilings": [{"label": "confidence refusals", "used": 100, "max": 100, "reached": True,
                     "reached_at": "14:09"}], "excluded_degraded": 3, "desk": {"ok": False}}]}
    text = "\n".join(er.render_trades_by_kind(payload))
    assert "long_term / paper: 2 rows" in text and "(insufficient)" in text and "net -$250.13" in text
    assert "long_term / what_if: could not be read" in text
    assert "right: TSLA261204C00400000 $40.00" in text and "wrong: TSLA261204P00360000 -$290.13" in text
    assert "macd_rsi / blocked: 1 signals stopped" in text and "stopped: call at 14:30: no-contract" in text
    assert "signal_desk: no row of any kind today" in text
    assert "reached at 14:09 ET" in text and "3 rows were left out" in text
    assert er.render_trades_by_kind(None) == ["trades by kind: not wired in this build"]
    assert er.render_trades_by_kind({"days": []}) == ["trades by kind: the view returned no day"]


def test_the_trades_section_showed_a_stamp_with_microseconds():
    payload = {"days": [{"strategies": [{"name": "opening_drive", "kinds": {"what_if": {
        "ok": True, "counts": {"rows": 1, "verdict": "insufficient"},
        "rows": [{"contract": "TSLA261120P00365000", "pnl_dollars": 105.0,
                  "at": "2026-11-18T10:21:02.841484-05:00", "gate": "G", "repeats": 1}]}}}],
        "ceilings": [{"label": "x", "used": 100, "max": 100, "reached": True,
                      "reached_at": "2026-11-18T14:09:23.555388-05:00"}]}]}
    text = "\n".join(er.render_trades_by_kind(payload))
    assert "at 10:21 (G" in text and "reached at 14:09 ET" in text and ".841484" not in text


def test_a_paper_stream_lost_its_floor_word_and_a_shadow_stream_kept_it():
    """The 30-trade floor word stays on the paper strategy (`long_term`); a shadow stream carries a noise
    label whatever its size (the operator, 18 Nov 2026)."""
    rows = [prediction(at=OPEN + dt.timedelta(hours=2 * i), signal="long_term", risk_allowed=False,
                       refusing_rule="R7", table="long_term_prediction", rid=i + 1) for i in range(6)]
    paper = er.stream_stats("long_term", "what_if", "long_term proposals", rows)
    assert paper.independent_n == 6 and paper.sample_note == er.INSUFFICIENT
    shadow = er.stream_stats("macd_rsi", "shadow", "macd_rsi", rows)
    assert shadow.sample_note == "noisy" and er.INSUFFICIENT not in shadow.sample_note
    assert er.stream_stats("macd_rsi", "shadow", "macd_rsi", []).sample_note == "no trades yet"
