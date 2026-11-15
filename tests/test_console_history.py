"""``tbot.llm.console_history``: the durable per-day log neither gate file ever kept
(LLM-CONSOLE-HISTORY, 15 Nov 2026). Confirmed live on this host before this module
existed: the daily_review gate claimed success through 2026-11-13 while the content
board had no new day since 2026-11-09, and nothing anywhere recorded that gap because
each gate file only ever remembers "today."
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.console_history import MAX_DAYS, read_history, record_outcome

MON = dt.date(2026, 10, 5)
TUE = MON + dt.timedelta(days=1)
NOW = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def test_round_trip(tmp_path):
    path = tmp_path / "llm_console_history.json"
    assert read_history(path) == []       # never written
    record_outcome(path, MON, field="daily_review_status", status="ok", now=NOW)
    days = read_history(path)
    assert days == [{"market_date": "2026-10-05", "daily_review_status": "ok",
                     "council_status": None}]


def test_recording_one_field_never_clobbers_the_sibling_field_for_the_same_day(tmp_path):
    path = tmp_path / "llm_console_history.json"
    record_outcome(path, MON, field="daily_review_status", status="ok", now=NOW)
    record_outcome(path, MON, field="council_status", status="failed", now=NOW)
    days = read_history(path)
    assert days == [{"market_date": "2026-10-05", "daily_review_status": "ok",
                     "council_status": "failed"}]


def test_recording_the_same_day_twice_updates_in_place_not_a_duplicate(tmp_path):
    path = tmp_path / "llm_console_history.json"
    record_outcome(path, MON, field="daily_review_status", status="failed", now=NOW)
    record_outcome(path, MON, field="daily_review_status", status="ok", now=NOW)
    days = read_history(path)
    assert len(days) == 1
    assert days[0]["daily_review_status"] == "ok"


def test_two_different_days_both_kept(tmp_path):
    path = tmp_path / "llm_console_history.json"
    record_outcome(path, MON, field="daily_review_status", status="ok", now=NOW)
    record_outcome(path, TUE, field="council_status", status="failed", now=NOW)
    days = {d["market_date"]: d for d in read_history(path)}
    assert days["2026-10-05"]["daily_review_status"] == "ok"
    assert days["2026-10-06"]["council_status"] == "failed"


def test_max_days_cap_drops_the_oldest(tmp_path):
    path = tmp_path / "llm_console_history.json"
    for i in range(MAX_DAYS + 5):
        day = MON + dt.timedelta(days=i)
        record_outcome(path, day, field="daily_review_status", status="ok", now=NOW)
    days = read_history(path)
    assert len(days) == MAX_DAYS
    assert days[0]["market_date"] == (MON + dt.timedelta(days=5)).isoformat()
    assert days[-1]["market_date"] == (MON + dt.timedelta(days=MAX_DAYS + 4)).isoformat()


def test_an_unreadable_file_reads_as_empty_never_raises(tmp_path):
    path = tmp_path / "llm_console_history.json"
    path.write_text("not json")
    assert read_history(path) == []

    path.write_text('{"schema": 1, "days": "not a list"}')
    assert read_history(path) == []

    path.write_text('{"schema": 999, "days": []}')
    assert read_history(path) == []       # wrong schema -- never trusted


def test_an_unknown_field_name_is_refused(tmp_path):
    path = tmp_path / "llm_console_history.json"
    import pytest
    with pytest.raises(ValueError):
        record_outcome(path, MON, field="bogus_status", status="ok", now=NOW)


def test_an_unknown_status_value_is_refused(tmp_path):
    path = tmp_path / "llm_console_history.json"
    import pytest
    with pytest.raises(ValueError):
        record_outcome(path, MON, field="daily_review_status", status="maybe", now=NOW)
