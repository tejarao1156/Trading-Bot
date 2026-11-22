"""F-19a (rule review of 20 Nov 2026; research 21 Nov): 37% of the signal desk's what-if attempts lost their row to a
drive row. ``shadow_prediction`` is unique on ``(cycle_at, occ_symbol)``; the desk writes last, so on a cycle where
the opening drive's confidence-refusal row already holds a contract the desk's view of the same contract was declined
and nothing said it had pointed there. Whether the displaced views differ from the kept ones is NOT measured: a displaced view is a cycle in which another row,
mostly the opening drive's, held the contract, so the desk's graded record may leave that regime out.

The fix is attribution only: a side table ``shadow_prediction_also`` holds the displaced desk signal, its contract
score and the signal that holds the row. It is written in the collision branch, read by the review's "also on a drive
row" line, and never joined into a count: a displaced desk row is NOT a second graded row (it would count one trade
twice) and the key is never widened.

Each test is named after the mistake it prevents."""
from __future__ import annotations

import datetime as dt
import logging

import pytest
from test_desk_shadow_bar import (  # noqa: F401  (fixtures by name)
    AT,
    _batch,
    _ledger,
    _paper,
    _views,
    cfg,
    hot_view,
)
from test_signal_desk import chain  # noqa: F401  (the fixture hot_view builds on)

from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.storage import shadow as shadow_db
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL
from tests.all_trades_support import predict
from tests.eod_review_fixture import AFTER_CLOSE, OPEN, add_prediction, make_ledger, seed

PREDICTION_SIBLINGS = ("shadow_prediction", "shadow_prediction_context", "shadow_decision_features",
                       "shadow_sizing_overlay")


def _dump(conn) -> dict[str, list[tuple]]:
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in PREDICTION_SIBLINGS}


def _also(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM shadow_prediction_also ORDER BY cycle_at, occ_symbol, signal")]


def _drive_on(conn, occ: str, *, at: dt.datetime = AT) -> None:
    predict(conn, at=at, occ=occ, signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
            rule="CONFIDENCE_BELOW_THRESHOLD", resolution=None)


def _collide(hot_view, cfg, tmp_path):  # noqa: F811
    """A ledger where the drive holds the contract the desk's FIRST staged view claims, and the batch written over it."""
    conn = _ledger(tmp_path)
    batch = _batch(_views(hot_view, cfg))
    assert batch is not None and len(batch.rows) == 2, "the fixture stages two contracts"
    taken, free = batch.rows[0], batch.rows[1]
    _drive_on(conn, taken.quote.occ_symbol)
    stats = shadow_loop.DeskShadowStats()
    written = shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats)
    return conn, batch, taken, free, stats, written


def test_a_desk_what_if_lost_its_attribution_to_a_drive_row(hot_view, cfg, tmp_path):  # noqa: F811
    conn, _unused, taken, free, stats, written = _collide(hot_view, cfg, tmp_path)
    assert written == 1 and stats.rows_collided == 1, "the fixture must collide exactly one row"
    (row,) = _also(conn)
    assert row["signal"] == taken.signal, row
    assert row["occ_symbol"] == taken.quote.occ_symbol
    assert row["held_by_signal"] == CONFIDENCE_REFUSAL_SIGNAL
    assert row["confidence"] == pytest.approx(taken.confidence)
    assert row["cycle_at"] == AT.astimezone(dt.UTC).isoformat()
    assert row["market_date"] == AT.astimezone(ET).date().isoformat()
    assert row["recorded_at"]
    held = {r.occ_symbol: r.signal for r in shadow_db.load_shadow_predictions(conn)}
    assert held == {taken.quote.occ_symbol: CONFIDENCE_REFUSAL_SIGNAL, free.quote.occ_symbol: free.signal}


def test_a_displaced_desk_row_was_graded_twice(hot_view, cfg, tmp_path):  # noqa: F811
    """One trade, one graded row. The displaced view is an attribution row: it has no entry, no exit and no result, the
    resolver does not see it, and the prediction table holds exactly the two rows it held before the side table."""
    conn, _unused, taken, _free, _stats, _written = _collide(hot_view, cfg, tmp_path)
    assert len(shadow_db.load_shadow_predictions(conn)) == 2
    columns = {r[1] for r in conn.execute("PRAGMA table_info(shadow_prediction_also)")}
    assert not columns & {"entry_price", "exit_price", "pnl_dollars", "resolution", "resolved", "resolve_after"}, columns
    summary = shadow_loop.resolve_due(conn, str(tmp_path / "no-book"), now=AT + dt.timedelta(hours=12))
    assert summary.resolved == 2, "the resolver graded the displaced attribution row as well"
    graded = shadow_db.load_shadow_predictions(conn)
    assert len(graded) == 2 and all(r.resolved for r in graded)
    record = shadow_db.graded_by_signal(conn, exclude_degraded=False)
    assert record.rows_read == 2, f"the record read {record.rows_read} rows for two predictions and one attribution row"
    assert [r["signal"] for r in _also(conn)] == [taken.signal], "grading changed the attribution row"


def test_the_collision_side_table_changed_a_prediction_row(hot_view, cfg, tmp_path):  # noqa: F811
    """Every column of the prediction tables is the same with the side table writing and without it: the same batch is
    written over the same drive row twice, once with the side table (the real ledger) and once with the side table's
    table dropped (a control where the side write can only fail)."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    conn_a = _ledger(tmp_path / "a")
    conn_b = _ledger(tmp_path / "b")
    batch = _batch(_views(hot_view, cfg))
    for conn in (conn_a, conn_b):
        _drive_on(conn, batch.rows[0].quote.occ_symbol)
    conn_b.execute("DROP TABLE shadow_prediction_also")
    shadow_loop.record_desk_shadow(conn_a, batch, config=_paper())
    shadow_loop.record_desk_shadow(conn_b, batch, config=_paper())
    assert len(_also(conn_a)) == 1

    def dump(conn, table):
        columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        keep = [c for c in columns if c not in ("id", "recorded_at")]
        return [tuple(r) for r in conn.execute(f"SELECT {', '.join(keep)} FROM {table} ORDER BY cycle_at, occ_symbol")]

    for table in PREDICTION_SIBLINGS:
        assert dump(conn_a, table) == dump(conn_b, table), f"{table} differs when the attribution row is written"
    assert dump(conn_a, "shadow_prediction"), "the control compared two empty tables"


def test_a_desk_row_that_kept_its_row_wrote_no_attribution(hot_view, cfg, tmp_path):  # noqa: F811
    conn = _ledger(tmp_path)
    shadow_loop.record_desk_shadow(conn, _batch(_views(hot_view, cfg)), config=_paper())
    assert len(shadow_db.load_shadow_predictions(conn)) == 2 and _also(conn) == []


def test_a_replayed_collision_wrote_a_second_attribution_row(hot_view, cfg, tmp_path):  # noqa: F811
    conn, batch, _taken, _free, _stats, _written = _collide(hot_view, cfg, tmp_path)
    shadow_loop.record_desk_shadow(conn, batch, config=_paper())
    shadow_loop.record_desk_shadow(conn, batch, config=_paper())
    assert len(_also(conn)) == 1, "a retried cycle duplicated the attribution row"


def test_a_row_the_ceiling_declined_was_called_displaced(hot_view, cfg, tmp_path):  # noqa: F811
    """A desk row the day's ceiling declined was not displaced by anything: no attribution row."""
    conn = _ledger(tmp_path)
    batch = _batch(_views(hot_view, cfg))
    _drive_on(conn, batch.rows[0].quote.occ_symbol)
    stats = shadow_loop.DeskShadowStats()
    shadow_loop.record_desk_shadow(conn, batch, config=_paper(shadow_signal_desk_max_rows_per_day=1), stats=stats)
    # the ceiling is 1: the first row (the contract the drive holds) was tried and collided; the second was written
    assert len(_also(conn)) == 1 and stats.rows_collided == 1 and stats.rows_written == 1, (
        "the colliding row below the ceiling was not attributed, or the free row was not written")
    later = _batch(_views(hot_view, cfg), at=AT + dt.timedelta(minutes=1))
    _drive_on(conn, later.rows[0].quote.occ_symbol, at=AT + dt.timedelta(minutes=1))
    before = len(_also(conn))
    stats2 = shadow_loop.DeskShadowStats()
    shadow_loop.record_desk_shadow(conn, later, config=_paper(shadow_signal_desk_max_rows_per_day=1), stats=stats2)
    assert stats2.rows_over_ceiling == 2 and len(_also(conn)) == before, "a declined row was attributed to a drive row"


def test_a_failed_attribution_write_cost_the_desk_its_cycle(hot_view, cfg, tmp_path, caplog):  # noqa: F811
    """The side write is an annotation. If it fails (a ledger without the table) the collision is reported exactly as
    before: the row is declined, the counter counts it, the cycle goes on and nothing is raised."""
    conn = _ledger(tmp_path)
    batch = _batch(_views(hot_view, cfg))
    _drive_on(conn, batch.rows[0].quote.occ_symbol)
    conn.execute("DROP TABLE shadow_prediction_also")
    stats = shadow_loop.DeskShadowStats()
    with caplog.at_level(logging.DEBUG):
        written = shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats)
    assert written == 1 and stats.rows_collided == 1 and stats.failures == 0


def test_a_what_if_of_another_kind_was_attributed_when_it_collided(tmp_path):
    """Only a desk what-if (``<tag>_below_bar``) leaves an attribution row: a drive row that collides with a real
    candidate is not this table's business."""
    conn = _ledger(tmp_path)
    kwargs = dict(cycle_at=AT, market_date=AT.astimezone(ET).date(), rank=1, occ_symbol="TSLA261120C00400000",
                  root="TSLA", right="C", strike=400.0, expiry=dt.date(2026, 11, 20), dte=2, entry_price=1.2, bid=1.1,
                  ask=1.3, mid=1.2, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=400.0, spot_source="t",
                  confidence=0.5, hold_hours=1.0, risk_allowed=False, refusing_rule="R7", quantity=1,
                  resolve_after=AT + dt.timedelta(hours=1))
    assert shadow_db.record_shadow_candidate(conn, signal="opening_drive", **kwargs) is True
    assert shadow_db.record_shadow_candidate(conn, signal=CONFIDENCE_REFUSAL_SIGNAL, **kwargs) is False
    assert _also(conn) == []
    desk = shadow_db.DESK_BELOW_BAR_SIGNALS[0]
    assert shadow_db.record_shadow_candidate(conn, signal=desk, **kwargs) is False
    (row,) = _also(conn)
    assert row["signal"] == desk and row["held_by_signal"] == "opening_drive"


# ------------------------------------------------------------------------------------------------ the review line
DAY = dt.date(2026, 11, 18)


def _line(tmp_path, fill):
    ro = er.open_readonly(seed(make_ledger(tmp_path / "a.sqlite3"), fill))
    try:
        return er.desk_also_lines(er.load_desk_also(ro, DAY), rows_written=3)
    finally:
        ro.close()


def _put_also(conn, n: int, *, signal: str, held_by: str | None, day: dt.date = DAY) -> None:
    at = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET) + dt.timedelta(minutes=n)
    conn.execute("INSERT INTO shadow_prediction_also (cycle_at, occ_symbol, signal, market_date, confidence, "
                 "held_by_signal, recorded_at) VALUES (?,?,?,?,?,?,?)",
                 (at.astimezone(dt.UTC).isoformat(), f"TSLA261204C00{400 + n}000", signal, day.isoformat(), 0.2,
                  held_by, at.astimezone(dt.UTC).isoformat()))


def test_the_review_had_no_also_on_a_drive_row_line(tmp_path):
    desk = shadow_db.DESK_BELOW_BAR_SIGNALS

    def fill(conn):
        _put_also(conn, 0, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL)
        _put_also(conn, 1, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL)
        _put_also(conn, 2, signal=desk[2], held_by="opening_drive")
        _put_also(conn, 3, signal=desk[2], held_by=desk[4])                 # another desk row
        _put_also(conn, 4, signal=desk[4], held_by=None)                    # holder not recorded
        _put_also(conn, 5, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL, day=DAY - dt.timedelta(days=1))
    text = "\n".join(_line(tmp_path, fill))
    assert "also on a drive row: 3" in text, text
    assert "another desk row: 1" in text and "holder not recorded: 1" in text, text
    assert "5 attempts" in text and "3 rows written" in text, text
    assert "attribution only" in text and "never a second graded row" in text, text
    assert f"{desk[0]} 2" in text and f"{desk[2]} 2" in text, text


def test_the_review_called_an_unmeasured_record_not_biased(tmp_path):
    """R1 of the wave-2 review: the line said the desk record is "understated in size, not biased in sign" and nobody measured
    that. A displaced view is a cycle in which another row, mostly the drive's, held the contract, so the graded record may
    leave that regime out. The line says what is known and that the rest is not measured."""
    desk = shadow_db.DESK_BELOW_BAR_SIGNALS

    def fill(conn):
        _put_also(conn, 0, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL)
    text = "\n".join(_line(tmp_path, fill))
    assert "biased" not in text and "understated" not in text, text
    assert "Not measured whether the displaced views differ from the kept ones" in text, text
    assert "may leave that regime out" in text and "opening drive" in text, text


def test_a_day_with_no_displaced_attempt_said_so(tmp_path):
    text = "\n".join(_line(tmp_path, lambda conn: None))
    assert "none recorded for this day" in text and "not a measured zero" in text, text


def test_an_unreadable_attribution_table_said_unread(tmp_path):
    def fill(conn):
        conn.execute("DROP TABLE shadow_prediction_also")
    ro = er.open_readonly(seed(make_ledger(tmp_path / "b.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE,
                                 snapshot_times=[AT.replace(day=18) + dt.timedelta(minutes=i) for i in range(5)],
                                 bar_set=None)
    finally:
        ro.close()
    assert "shadow_prediction_also" in review.failed_reads
    assert "could not be read" in "\n".join(er.desk_also_lines(None, rows_written=0))


def test_the_report_carried_the_attribution_line(tmp_path):
    desk = shadow_db.DESK_BELOW_BAR_SIGNALS

    def fill(conn):
        _put_also(conn, 0, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL)
    ro = er.open_readonly(seed(make_ledger(tmp_path / "c.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE,
                                 snapshot_times=[dt.datetime(2026, 11, 18, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i)
                                                 for i in range(390)], bar_set=None)
    finally:
        ro.close()
    assert "also on a drive row: 1" in er.render_markdown(review)


def test_the_also_line_said_zero_what_if_rows_written_on_a_day_that_had_105(tmp_path):
    """D2 of the second verification: the F-19a line took ``rows_written`` from the streams of ``strategy == "signal_desk"``, but
    ``strategy_of_row`` returns the signal's own name for a what-if row, so the figure was always 0 (the real review said
    "0 what-if rows written" on 19 and 20 Nov, which had 110 and 105). It is the day's count of desk what-if rows."""
    desk = shadow_db.DESK_BELOW_BAR_SIGNALS

    def fill(conn):
        for n, signal in enumerate((desk[0], desk[0], desk[2], desk[3])):
            add_prediction(conn, at=OPEN + dt.timedelta(minutes=30 * n), signal=signal, risk_allowed=False,
                           refusing_rule=shadow_db.DESK_BELOW_BAR_RULE, occ=f"TSLA261218P00{350 + n}000",
                           resolve=("LOSS", -5.0))
        add_prediction(conn, at=OPEN + dt.timedelta(minutes=200), signal="opening_drive", risk_allowed=True,
                       occ="TSLA261218C00400000", resolve=("WIN", 7.0))                 # another strategy's row: not counted
        _put_also(conn, 0, signal=desk[0], held_by=CONFIDENCE_REFUSAL_SIGNAL)
    ro = er.open_readonly(seed(make_ledger(tmp_path / "d2.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i, seconds=5)
                                                                           for i in range(390)], bar_set=None)
    finally:
        ro.close()
    text = "\n".join(review.desk_also)
    assert "4 rows written" in text and "0 rows written" not in text, text
