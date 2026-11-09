"""``tbot.llm.daily_review_discussion_board``: the open-discussion board and its
backward-looking ``prior_note_for`` reader."""
from __future__ import annotations

import datetime as dt

from tbot.llm.daily_review_discussion import DiscussionReply
from tbot.llm.daily_review_discussion_board import (
    BOARD_FILENAME,
    day_entry,
    prior_note_for,
    read_board,
    strategy_entry,
    write_board,
)

AT = dt.datetime(2026, 11, 9, 21, 0, tzinfo=dt.UTC)


def _entry(day: dt.date, strategy: str, replies):
    return day_entry(market_date=day, reviewed_at=AT, strategies=[
        strategy_entry(strategy=strategy, trades_today=1, fires_today=2, panel_asked=4,
                       replies=replies)])


# ------------------------------------------------------------------------- round trip
def test_write_then_read_board_round_trips(tmp_path):
    path = tmp_path / BOARD_FILENAME
    entry = _entry(dt.date(2026, 11, 9), "long_term",
                   [DiscussionReply("m1", "it worked because X")])
    write_board(path, [entry], now=AT)
    days = read_board(path)
    assert days is not None
    assert len(days) == 1
    assert days[0]["market_date"] == "2026-11-09"
    assert days[0]["strategies"][0]["replies"][0]["text"] == "it worked because X"


def test_read_board_returns_none_for_a_missing_file(tmp_path):
    assert read_board(tmp_path / BOARD_FILENAME) is None


def test_read_board_returns_none_for_malformed_json(tmp_path):
    path = tmp_path / BOARD_FILENAME
    path.write_text("not json")
    assert read_board(path) is None


def test_read_board_returns_none_for_the_wrong_schema(tmp_path):
    import json

    path = tmp_path / BOARD_FILENAME
    path.write_text(json.dumps({"schema": 99, "days": []}))
    assert read_board(path) is None


def test_write_board_keeps_at_most_max_days(tmp_path):
    from tbot.llm.daily_review_discussion_board import MAX_DAYS

    path = tmp_path / BOARD_FILENAME
    days = [_entry(dt.date(2026, 1, 1) + dt.timedelta(days=i), "long_term", [])
            for i in range(MAX_DAYS + 10)]
    write_board(path, days, now=AT)
    read_back = read_board(path)
    assert len(read_back) == MAX_DAYS


# --------------------------------------------------------------------------- strategy_entry
def test_strategy_entry_carries_fires_today_as_none_when_unknown():
    row = strategy_entry(strategy="strategy_space", trades_today=0, fires_today=None,
                         panel_asked=4, replies=[])
    assert row["fires_today"] is None
    assert row["panel_answered"] == 0


def test_strategy_entry_panel_answered_is_the_actual_reply_count_not_panel_asked():
    row = strategy_entry(strategy="long_term", trades_today=1, fires_today=1,
                         panel_asked=4, replies=[DiscussionReply("m1", "x")])
    assert row["panel_asked"] == 4
    assert row["panel_answered"] == 1


# ------------------------------------------------------------------------- prior_note_for
def test_prior_note_for_returns_the_first_replys_text_from_the_most_recent_prior_day():
    days = [
        _entry(dt.date(2026, 11, 7), "long_term", [DiscussionReply("m1", "day 7 note")]),
        _entry(dt.date(2026, 11, 8), "long_term", [DiscussionReply("m1", "day 8 note"),
                                                    DiscussionReply("m2", "second model")]),
    ]
    note = prior_note_for(days, "long_term", before=dt.date(2026, 11, 9))
    assert note == "day 8 note"


def test_prior_note_for_never_reads_a_day_on_or_after_before():
    days = [_entry(dt.date(2026, 11, 9), "long_term", [DiscussionReply("m1", "today")])]
    note = prior_note_for(days, "long_term", before=dt.date(2026, 11, 9))
    assert note is None


def test_prior_note_for_is_none_when_no_prior_entry_for_that_strategy_exists():
    days = [_entry(dt.date(2026, 11, 8), "macd_rsi", [DiscussionReply("m1", "unrelated")])]
    note = prior_note_for(days, "long_term", before=dt.date(2026, 11, 9))
    assert note is None


def test_prior_note_for_is_none_when_the_prior_day_has_zero_replies():
    days = [_entry(dt.date(2026, 11, 8), "long_term", [])]
    note = prior_note_for(days, "long_term", before=dt.date(2026, 11, 9))
    assert note is None


def test_prior_note_for_caps_the_note_length():
    from tbot.llm.daily_review_discussion import PRIOR_NOTE_MAX_CHARS

    days = [_entry(dt.date(2026, 11, 8), "long_term",
                   [DiscussionReply("m1", "x" * 500)])]
    note = prior_note_for(days, "long_term", before=dt.date(2026, 11, 9))
    assert note is not None
    assert len(note) == PRIOR_NOTE_MAX_CHARS
