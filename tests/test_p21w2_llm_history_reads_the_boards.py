"""P-12 (W2-PAGE, UI-N16, 21 Nov 2026): the LLM history table said "No data" for a day the Daily review and Console
tables showed four reviewed rows for.

The history table reads `llm_console_history.json` (the gate's own log, `console_history.record_outcome`). A day the
log never recorded reads "no_data", although the daily review board (`llm_daily_review_board.json`) and the council
board hold that day's rows: two sources of one fact. A day with no history entry now falls back to the boards the other
two tables read: "ok" with `*_from_board: true` so the page says where it came from. A status the log DID record
(including "failed") is never overridden by a board.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.web.api import _llm_console_history
from tests.page_harness import js, run_page
from tests.test_llm_console_endpoint import (
    MON,
    TUE,
    _council_entry,
    _review_day,
    _write_council_board,
    _write_review_board,
)

FRI = dt.date(2026, 11, 6)


def _four_rows_day(day: dt.date) -> dict:
    out = _review_day(market_date=day, strategy="opening_drive", trades_today=0)
    for name in ("macd_rsi", "signal_desk", "long_term"):
        out["strategies"].append(_review_day(market_date=day, strategy=name, trades_today=1)["strategies"][0])
    assert len(out["strategies"]) == 4
    return out


def _row(history, day: dt.date) -> dict:
    return next(r for r in history if r["market_date"] == day.isoformat())


def test_the_llm_history_said_no_data_for_a_reviewed_day(tmp_path):
    _write_review_board(tmp_path, [_four_rows_day(MON)])
    history = _llm_console_history(tmp_path, TUE, review_dates=_review_dates(tmp_path), trading_days_back=3)
    row = _row(history, MON)
    assert row["daily_review_status"] == "ok" and row["daily_review_from_board"] is True, row
    assert _row(history, TUE)["daily_review_status"] == "no_data", "a day no board holds stays no_data"


def _review_dates(tmp_path) -> set[str]:
    """What the payload passes: the market dates of the review board's days that carry a strategy row."""
    doc = json.loads((tmp_path / "llm_daily_review_board.json").read_text())
    return {d["market_date"] for d in doc["days"] if d["strategies"]}


def test_the_payload_read_the_boards_for_the_history(tmp_path):
    """End to end through `_llm_console_payload`: the same boards the other two tables read."""
    from tbot.storage.db import connect, migrate
    from tbot.web.api import DashboardState
    from tbot.web.api import _llm_console_payload as payload

    _write_review_board(tmp_path, [_four_rows_day(MON)])
    _write_council_board(tmp_path, [_council_entry(review_id="r1", strategy="opening_drive", key="k",
                                                   current_value=1.0, proposed_value=2.0)])
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        state = DashboardState(conn=conn, config={"data_dir": str(tmp_path)})
        body = payload(state, dt.datetime(2026, 11, 10, 22, 0, tzinfo=dt.UTC))
    finally:
        conn.close()
    row = _row(body["history"], MON)
    assert row["daily_review_status"] == "ok" and row["daily_review_from_board"] is True, row
    # the council entry was reviewed 2026-11-09T21:05Z = 16:05 Eastern on the 9th
    assert row["council_status"] == "ok" and row["council_from_board"] is True, row


def test_a_failed_history_day_was_overwritten_by_the_board(tmp_path):
    from tbot.llm.console_history import record_outcome

    _write_review_board(tmp_path, [_four_rows_day(MON)])
    record_outcome(tmp_path / "llm_console_history.json", MON, field="daily_review_status", status="failed",
                   now=dt.datetime(2026, 11, 9, 16, 30, tzinfo=dt.UTC))
    row = _row(_llm_console_history(tmp_path, TUE, review_dates=_review_dates(tmp_path), trading_days_back=3), MON)
    assert row["daily_review_status"] == "failed", "a status the gate recorded is never overridden"
    assert "daily_review_from_board" not in row


def test_a_recorded_ok_day_was_labelled_from_the_board(tmp_path):
    from tbot.llm.console_history import record_outcome

    record_outcome(tmp_path / "llm_console_history.json", MON, field="daily_review_status", status="ok",
                   now=dt.datetime(2026, 11, 9, 16, 30, tzinfo=dt.UTC))
    _write_review_board(tmp_path, [_four_rows_day(MON)])
    row = _row(_llm_console_history(tmp_path, TUE, review_dates=_review_dates(tmp_path), trading_days_back=3), MON)
    assert row["daily_review_status"] == "ok" and "daily_review_from_board" not in row


def test_a_board_day_with_no_strategy_row_counted_as_reviewed(tmp_path):
    empty = _four_rows_day(MON)
    empty["strategies"] = []
    _write_review_board(tmp_path, [empty])
    row = _row(_llm_console_history(tmp_path, TUE, review_dates=_review_dates(tmp_path), trading_days_back=3), MON)
    assert row["daily_review_status"] == "no_data"


def test_a_council_review_after_the_utc_midnight_counted_for_the_next_day(tmp_path):
    """16 Nov... 21:34 Eastern is already the next UTC day (CLAUDE.md section 1): the board's `reviewed_at` is judged
    by its Eastern date."""
    from tbot.storage.db import connect, migrate
    from tbot.web.api import DashboardState
    from tbot.web.api import _llm_console_payload as payload

    late = _council_entry(review_id="late", strategy="opening_drive", key="k", current_value=1.0, proposed_value=2.0)
    late["reviewed_at"] = "2026-11-10T02:34:00+00:00"           # 21:34 Eastern on the 9th
    _write_council_board(tmp_path, [late])
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        body = payload(DashboardState(conn=conn, config={"data_dir": str(tmp_path)}),
                       dt.datetime(2026, 11, 10, 22, 0, tzinfo=dt.UTC))
    finally:
        conn.close()
    assert _row(body["history"], MON)["council_status"] == "ok"
    assert _row(body["history"], TUE)["council_status"] == "no_data"


@pytest.mark.parametrize("flag", [True, False])
def test_the_page_drew_a_board_derived_day_like_a_logged_one(tmp_path, flag):
    day = {"market_date": "2026-11-09", "daily_review_status": "ok", "council_status": "no_data"}
    if flag:
        day["daily_review_from_board"] = True
    html = run_page(f"__out=lcHistoryRowHtml({js(day)});", tmp_path=tmp_path)
    assert "Done" in html
    assert ("from the board" in html) is flag, html
    assert "No data" in html, "the council column of the same row is still no data"


def test_a_history_text_was_drawn_as_markup(tmp_path):
    day = {"market_date": "<img src=x onerror=alert(1)>", "daily_review_status": "ok", "council_status": "ok",
           "daily_review_from_board": True, "council_from_board": True}
    html = run_page(f"__out=lcHistoryRowHtml({js(day)});", tmp_path=tmp_path)
    assert "<img" not in html
