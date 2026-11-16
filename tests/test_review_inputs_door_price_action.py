"""``ReviewInputsDoor.price_action`` (RUN-COUNCIL-NOW, Part C, 15 Nov 2026): TSLA's own real
day performance (open/high/low/close, % move within the session) for the council's
full-context prompt.

Confirmed before writing this: no function anywhere in this codebase produced a plain-English
TSLA price-action summary before now. ``gex_greeks_summary.py`` describes options/GEX metrics
only (net GEX, flip side, call/put walls), never session open/high/low/close, and has zero
callers today. ``daily_review_inputs.move_bucket_of`` buckets spot into
"flat"/"small"/"moderate"/"large" -- never the real number. This mirrors ``gex_series``'s own
min/max-over-the-day ALGORITHM exactly, applied to ``chain_summary.spot`` (a different table)
instead of ``gex_levels.total_gex``.
"""
import datetime as dt
import sqlite3

from tbot.llm.daily_review_inputs import PriceActionNote, ReviewInputsDoor, Unreadable

DAY = dt.date(2026, 11, 9)


def _ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _insert_chain(path, *, snapshot_ts: str, spot: float, seen=100, usable=90, age_s=4):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
            "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"w|{snapshot_ts}", snapshot_ts, "webull_chain", spot, seen, usable, age_s, 1,
             snapshot_ts))
        conn.commit()
    finally:
        conn.close()


def test_price_action_reports_open_high_low_close(tmp_path):
    path = _ledger(tmp_path)
    _insert_chain(path, snapshot_ts="2026-11-09T14:30:00+00:00", spot=400.0)
    _insert_chain(path, snapshot_ts="2026-11-09T16:00:00+00:00", spot=410.0)
    _insert_chain(path, snapshot_ts="2026-11-09T18:00:00+00:00", spot=395.0)
    _insert_chain(path, snapshot_ts="2026-11-09T21:00:00+00:00", spot=405.0)

    note = ReviewInputsDoor(path).price_action(DAY)
    assert isinstance(note, PriceActionNote)
    assert note.open_spot == 400.0
    assert note.close_spot == 405.0
    assert note.high_spot == 410.0
    assert note.low_spot == 395.0
    assert note.rows_today == 4


def test_price_action_computes_the_within_day_percent_move(tmp_path):
    path = _ledger(tmp_path)
    _insert_chain(path, snapshot_ts="2026-11-09T14:30:00+00:00", spot=400.0)
    _insert_chain(path, snapshot_ts="2026-11-09T21:00:00+00:00", spot=404.0)

    note = ReviewInputsDoor(path).price_action(DAY)
    assert note.pct_move == 1.0


def test_price_action_only_reads_todays_rows(tmp_path):
    path = _ledger(tmp_path)
    _insert_chain(path, snapshot_ts="2026-11-08T21:00:00+00:00", spot=999.0)
    _insert_chain(path, snapshot_ts="2026-11-09T14:30:00+00:00", spot=400.0)

    note = ReviewInputsDoor(path).price_action(DAY)
    assert note.open_spot == 400.0
    assert note.rows_today == 1


def test_price_action_is_unreadable_with_no_rows_today(tmp_path):
    path = _ledger(tmp_path)
    note = ReviewInputsDoor(path).price_action(DAY)
    assert isinstance(note, Unreadable)
