"""``tbot.llm.daily_review_board``: the board round trip, the once-a-day gate state,
and the token-total rollups the operator explicitly asked for.
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.daily_review_board import (
    day_entry,
    day_token_total,
    read_board,
    read_review_outcome,
    rolling_token_total,
    strategy_entry,
    write_board,
    write_review_outcome,
)

MON = dt.date(2026, 11, 9)
TUE = dt.date(2026, 11, 10)
WED = dt.date(2026, 11, 11)


def test_a_strategy_entry_has_no_numeric_answer_field():
    entry = strategy_entry(
        strategy="macd_rsi", trades_today=2, trades_verdict="NO_OBJECTION",
        trades_panel_asked=4,
        trades_all_answers=[("m1", "NO_OBJECTION", "NONE", "NONE", "")])
    row = entry["trades_question"]["all_answers"][0]
    assert set(row) == {"model_id", "verdict", "reason", "category", "severity"}
    for value in row.values():
        assert isinstance(value, str)


def test_board_round_trips_through_write_and_read(tmp_path):
    path = tmp_path / "board.json"
    rows = [strategy_entry(strategy="opening_drive", trades_today=0,
                           funnel_verdict="NOT_TOO_STRICT", funnel_panel_asked=4,
                           funnel_all_answers=[("m1", "no", "plenty passed")])]
    entry = day_entry(market_date=MON, reviewed_at=dt.datetime(2026, 11, 9, 21, 0,
                                                               tzinfo=dt.UTC),
                      strategies=rows, input_tokens=100, output_tokens=20, calls=4)
    write_board(path, [entry], now=dt.datetime(2026, 11, 9, 21, 0, tzinfo=dt.UTC))
    days = read_board(path)
    assert days is not None
    assert len(days) == 1
    assert days[0]["market_date"] == "2026-11-09"
    assert days[0]["strategies"][0]["strategy"] == "opening_drive"


def test_read_board_is_none_for_a_missing_or_malformed_file(tmp_path):
    assert read_board(tmp_path / "nope.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert read_board(bad) is None
    wrong_schema = tmp_path / "wrong.json"
    wrong_schema.write_text('{"schema": 999, "days": []}')
    assert read_board(wrong_schema) is None


def _entry(day: dt.date, in_tok: int, out_tok: int) -> dict:
    return day_entry(market_date=day, reviewed_at=dt.datetime(2026, 11, 9, 21, 0,
                                                              tzinfo=dt.UTC),
                     strategies=[], input_tokens=in_tok, output_tokens=out_tok, calls=1)


def test_day_token_total_reads_back_one_days_own_sum():
    days = [_entry(MON, 100, 10), _entry(TUE, 200, 20)]
    assert day_token_total(days, MON) == (100, 10)
    assert day_token_total(days, TUE) == (200, 20)


def test_day_token_total_is_none_for_a_day_with_no_entry():
    days = [_entry(MON, 100, 10)]
    assert day_token_total(days, WED) is None


def test_rolling_token_total_sums_the_window():
    days = [_entry(MON, 100, 10), _entry(TUE, 200, 20), _entry(WED, 50, 5)]
    assert rolling_token_total(days, as_of=WED, trading_days=2) == (250, 25)
    assert rolling_token_total(days, as_of=WED, trading_days=7) == (350, 35)


def test_rolling_token_total_ignores_days_after_as_of():
    days = [_entry(MON, 100, 10), _entry(WED, 999, 999)]
    assert rolling_token_total(days, as_of=MON, trading_days=7) == (100, 10)


def test_rolling_token_total_on_an_empty_board_is_zero_not_a_crash():
    assert rolling_token_total([], as_of=MON, trading_days=7) == (0, 0)


# --------------------------------------------------------------------- the gate
def test_review_outcome_round_trips(tmp_path):
    """CONSOLE-RELIABILITY (13 Nov 2026): the richer gate state that replaced the old bare-date
    ``read_review_state``/``write_review_state`` (removed -- no production caller survived the
    rewrite of ``_ask_daily_review`` to use this pair instead; CAP-9's own dead-symbol guard)."""
    path = tmp_path / "state.json"
    assert read_review_outcome(path) is None
    write_review_outcome(path, MON, status="ok", attempts=1, last_error=None)
    outcome = read_review_outcome(path)
    assert outcome.date == MON
    assert outcome.status == "ok"
    assert outcome.attempts == 1
    assert outcome.last_error is None


def test_review_outcome_an_unreadable_file_reads_as_never_run(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("not json")
    assert read_review_outcome(path) is None
    path.write_text('{"last_review_date": "not-a-date"}')
    assert read_review_outcome(path) is None


def test_review_outcome_reads_the_old_bare_date_schema_as_a_successful_single_attempt(tmp_path):
    """A day written by the OLD ``write_review_state`` (no ``status`` field at all) reads back
    as exactly what that schema always meant: writing the file at all meant done, on the first
    and only attempt -- never a guess, the schema's own historical meaning preserved."""
    path = tmp_path / "state.json"
    path.write_text('{"last_review_date": "2026-11-09"}')
    outcome = read_review_outcome(path)
    assert outcome.date == MON
    assert outcome.status == "ok"
    assert outcome.attempts == 1
    assert outcome.last_error is None


def test_review_outcome_records_a_failure_and_its_attempt_count(tmp_path):
    path = tmp_path / "state.json"
    write_review_outcome(path, MON, status="failed", attempts=2, last_error="OSError")
    outcome = read_review_outcome(path)
    assert outcome.status == "failed"
    assert outcome.attempts == 2
    assert outcome.last_error == "OSError"
