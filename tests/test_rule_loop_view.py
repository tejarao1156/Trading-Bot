"""The loop report reader (``tbot.web.rule_loop_view``): what a missing, broken, stale or
null-carrying report must look like to the page.

Each test is named after the mistake it prevents. The report is built from the wave-3
contract's schema (``tests/rule_loop_support.py``), never from the nightly writer's code.
"""
from __future__ import annotations

import datetime as dt
import os

import pytest

from tbot.market_calendar import ET
from tbot.web import rule_loop_view as view
from tests import rule_loop_support as S

TUE_2PM = dt.datetime(2026, 11, 17, 14, 0, tzinfo=ET)      # Mon 16 Nov closed 16:00 ET
TUE_9AM = dt.datetime(2026, 11, 17, 9, 0, tzinfo=ET)       # before Mon's close + 18 h (10:00 ET)


@pytest.fixture(autouse=True)
def _fresh_cache():
    view._CACHE.clear()
    yield
    view._CACHE.clear()


def _cfg(tmp_path):
    return {"data_dir": str(tmp_path)}


# ------------------------------------------------------------------ missing and broken
def test_a_missing_report_gave_a_500(tmp_path):
    """The file does not exist: an answer in words, available false, and no exception."""
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is False and out["status"] == "missing"
    assert "no loop report" in out["note"] and out["report"] is None
    assert out["stale"] is None, "an absent report is unknown, never 'fresh'"
    assert out["auto_pause"] == {"state": "none", "record": None, "note": None}


@pytest.mark.parametrize("content, status, word", [
    ("{not json", "unreadable", "not valid JSON"),
    ("[1, 2]", "unreadable", "not a JSON object"),
    ('{"schema": "rule_loop_report/2", "run_complete": true, "session_date": "2026-11-16"}',
     "wrong_schema", "rule_loop_report/2"),
    ('{"schema": "rule_loop_report/1", "session_date": "2026-11-16"}',
     "incomplete", "completion marker"),
    ('{"schema": "rule_loop_report/1", "run_complete": false, "session_date": "2026-11-16"}',
     "incomplete", "completion marker"),
    ('{"schema": "rule_loop_report/1", "run_complete": true, "session_date": "soon"}',
     "unreadable", "session_date"),
])
def test_a_report_that_is_broken_is_no_data_not_a_pass(tmp_path, content, status, word):
    S.write_report(tmp_path, content)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is False and out["status"] == status, out
    assert word in out["note"]
    assert out["report"] is None and out["stale"] is None


def test_a_report_over_the_size_limit_is_refused_not_parsed(tmp_path):
    S.write_report(tmp_path, b" " * (view.MAX_REPORT_BYTES + 1))
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is False and out["status"] == "too_large"


def test_an_unreadable_report_directory_never_raises(tmp_path):
    (tmp_path / "rule_loop").write_text("a file where the folder should be")
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is False                       # missing or unreadable, said plainly


# -------------------------------------------------------------------- null is not zero
def test_a_null_net_showed_as_zero(tmp_path):
    """``net_today`` and ``net_total`` null stay null all the way out."""
    doc = S.report(rules=[S.rule(net_today=None, net_total=None, reason_none="coverage 80%")])
    S.write_report(tmp_path, doc)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    row = out["report"]["rules"][0]
    assert row["net_today"] is None and row["net_total"] is None
    assert row["reason_none"] == "coverage 80%"
    assert out["report"]["rules"][0]["vs_arm_s"] is None


def test_a_good_report_is_served_whole_with_its_label(tmp_path):
    S.write_report(tmp_path, S.report())
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is True and out["status"] == "ok"
    assert out["report"]["registry"]["judgements_cap"] == 14
    assert out["labels"] == ["virtual replay, not paper"]
    assert out["session_date"] == "2026-11-16"


# ---------------------------------------------------------------------------- staleness
def test_a_stale_report_looked_fresh(tmp_path):
    """Mon 16 Nov closed at 16:00 ET; by Tue 14:00 its report was due (10:00 ET) and the one
    on disk is Fri 13 Nov's."""
    S.write_report(tmp_path, S.report("2026-11-13"))
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is True
    assert out["stale"] is True
    assert out["latest_completed_session"] == "2026-11-16"
    assert out["fresh_until"].startswith("2026-11-17T10:00:00")
    assert "2026-11-13" in out["stale_reason"] and "2026-11-16" in out["stale_reason"]


def test_a_report_for_the_latest_session_is_not_stale(tmp_path):
    S.write_report(tmp_path, S.report("2026-11-16"))
    assert view.payload(_cfg(tmp_path), TUE_2PM)["stale"] is False


def test_a_report_is_not_called_stale_before_its_eighteen_hours_are_up(tmp_path):
    """At 09:00 ET the nightly (which may run until 09:00) can still be writing Monday's."""
    S.write_report(tmp_path, S.report("2026-11-13"))
    out = view.payload(_cfg(tmp_path), TUE_9AM)
    assert out["stale"] is False
    assert "not due until 2026-11-17 10:00 ET" in out["stale_reason"]
    after = view.payload(_cfg(tmp_path), TUE_9AM.replace(hour=10, minute=1))
    assert after["stale"] is True


def test_the_weekend_does_not_make_fridays_report_stale(tmp_path):
    S.write_report(tmp_path, S.report("2026-11-20"))                   # Friday
    for moment in (dt.datetime(2026, 11, 21, 12, 0, tzinfo=ET),        # Saturday noon
                   dt.datetime(2026, 11, 22, 18, 0, tzinfo=ET),        # Sunday
                   dt.datetime(2026, 11, 23, 9, 0, tzinfo=ET)):        # Monday before the open
        assert view.payload(_cfg(tmp_path), moment)["stale"] is False, moment


def test_the_day_after_thanksgiving_early_close_sets_the_deadline(tmp_path):
    """Fri 27 Nov 2026 closes at 13:00 ET; its report is due 07:00 ET Saturday, not 10:00.
    Thursday the 26th is a full closure, so Wednesday's report is still the newest before it."""
    S.write_report(tmp_path, S.report("2026-11-25"))
    friday_2pm = dt.datetime(2026, 11, 27, 14, 0, tzinfo=ET)
    out = view.payload(_cfg(tmp_path), friday_2pm)
    assert out["latest_completed_session"] == "2026-11-27"
    assert out["fresh_until"].startswith("2026-11-28T07:00:00")
    assert out["stale"] is False
    assert view.payload(_cfg(tmp_path), dt.datetime(2026, 11, 28, 7, 1, tzinfo=ET))["stale"] is True
    thursday = dt.datetime(2026, 11, 26, 14, 0, tzinfo=ET)
    assert view.payload(_cfg(tmp_path), thursday)["latest_completed_session"] == "2026-11-25"


def test_a_report_two_sessions_old_looked_fresh_after_the_close(tmp_path):
    """The mistake: the report was compared only with the LATEST completed session, so from each
    close until 10:00 ET the next day a report of ANY age read as not stale. The yardstick is the
    newest session whose report is already DUE."""
    S.write_report(tmp_path, S.report("2026-11-12"))                   # a Thursday
    # Tue 17 Nov 09:00: Mon's report is not due yet, but Fri 13 Nov's was due Sat 14 Nov 10:00.
    out = view.payload(_cfg(tmp_path), TUE_9AM)
    assert out["stale"] is True, "a report three sessions old read as fresh before 10:00 ET"
    assert out["due_session"] == "2026-11-13"
    assert out["due_by"].startswith("2026-11-14T10:00:00")
    assert "2026-11-12" in out["stale_reason"] and "2026-11-13" in out["stale_reason"]
    # Tue 17 Nov 17:00, an hour after Monday's close: Monday's report is not due, Friday's is.
    evening = dt.datetime(2026, 11, 17, 17, 0, tzinfo=ET)
    out = view.payload(_cfg(tmp_path), evening)
    assert out["stale"] is True
    assert out["due_session"] == "2026-11-16", "Tuesday's own close is not due until Wednesday"
    # ... and the report that covers the due session is fine at the same instant.
    S.write_report(tmp_path, S.report("2026-11-16"))
    os.utime(tmp_path / "rule_loop" / "latest.json", (1, 7))
    assert view.payload(_cfg(tmp_path), evening)["stale"] is False


def test_a_month_old_report_looked_fresh_every_evening(tmp_path):
    """The reviewer's probe: a 2026-10-01 report at 17 Nov 17:00 ET gave False. A month-old
    report must be stale at every instant of every day, in the evening gap and the morning gap."""
    S.write_report(tmp_path, S.report("2026-10-01"))
    for day in range(16, 21):                                          # Mon 16 .. Fri 20 Nov
        for hour, minute in ((9, 0), (9, 59), (10, 1), (16, 1), (16, 30), (17, 0), (23, 59)):
            moment = dt.datetime(2026, 11, day, hour, minute, tzinfo=ET)
            out = view.payload(_cfg(tmp_path), moment)
            assert out["stale"] is True, f"a month-old report read as fresh at {moment}"
    # Saturday and Sunday too.
    for moment in (dt.datetime(2026, 11, 21, 9, 0, tzinfo=ET),
                   dt.datetime(2026, 11, 22, 20, 0, tzinfo=ET)):
        assert view.payload(_cfg(tmp_path), moment)["stale"] is True


def test_the_due_session_is_the_newest_one_whose_eighteen_hours_are_up(tmp_path):
    assert view.due_session(TUE_9AM).date == dt.date(2026, 11, 13)         # Fri: due Sat 10:00
    assert view.due_session(TUE_9AM.replace(hour=10, minute=1)).date == dt.date(2026, 11, 16)
    assert view.due_session(dt.datetime(2026, 11, 27, 14, 0, tzinfo=ET)).date == dt.date(2026, 11, 25)
    assert view.due_session(dt.datetime(2026, 11, 28, 7, 1, tzinfo=ET)).date == dt.date(2026, 11, 27)


def test_a_calendar_with_no_due_session_is_unknown_not_fresh(tmp_path, monkeypatch):
    S.write_report(tmp_path, S.report("2026-11-13"))
    monkeypatch.setattr(view, "session_for", lambda day: None)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["stale"] is None and out["due_session"] is None and out["due_by"] is None


def test_the_error_answer_carries_the_due_fields_as_none(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("disk")

    monkeypatch.setattr(view, "report_block", boom)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["due_session"] is None and out["due_by"] is None
    missing = view.payload(_cfg(tmp_path / "nothing"), TUE_2PM)
    assert missing["due_session"] is None and missing["due_by"] is None


def test_a_report_for_today_read_in_the_evening_was_told_it_covered_the_previous_session(tmp_path):
    """Tue 17 Nov 17:00 ET, an hour after the close. The report on disk is Tuesday's own. The
    newest session whose report is DUE is Monday's (Tuesday's is due Wednesday 10:00), so the
    reason fell to the "due is older than latest" branch and said "the report covers the
    2026-11-16 session; the 2026-11-17 session's report is not due until ...": the report's own
    date was named wrong. A report that covers the latest completed session says so."""
    S.write_report(tmp_path, S.report("2026-11-17"))
    evening = dt.datetime(2026, 11, 17, 17, 0, tzinfo=ET)
    out = view.payload(_cfg(tmp_path), evening)
    assert out["stale"] is False
    assert out["latest_completed_session"] == "2026-11-17" and out["due_session"] == "2026-11-16"
    assert out["stale_reason"] == "the report covers the 2026-11-17 session", out["stale_reason"]


def test_a_report_for_the_due_session_read_in_the_evening_still_says_the_next_is_not_due(tmp_path):
    """The branch the new one sits before is still reached: Monday's report on Tuesday evening
    covers Monday, and Tuesday's is not due until Wednesday 10:00."""
    S.write_report(tmp_path, S.report("2026-11-16"))
    out = view.payload(_cfg(tmp_path), dt.datetime(2026, 11, 17, 17, 0, tzinfo=ET))
    assert out["stale"] is False
    assert "covers the 2026-11-16 session" in out["stale_reason"]
    assert "2026-11-17 session's report is not due until 2026-11-18 10:00 ET" in out["stale_reason"]


def test_a_report_dated_after_the_latest_session_named_the_latest_session_as_its_own(tmp_path):
    """A report whose session_date is later than the newest completed session (a clock set behind,
    a session still open) covers the session it says it covers. The reason named the LATEST
    completed session, a date the report is not for."""
    S.write_report(tmp_path, S.report("2026-11-17"))
    out = view.payload(_cfg(tmp_path), TUE_2PM)                       # newest completed: Mon 16 Nov
    assert out["latest_completed_session"] == "2026-11-16" and out["stale"] is False
    assert out["stale_reason"] == "the report covers the 2026-11-17 session", out["stale_reason"]


def test_a_report_dated_after_the_latest_session_is_not_stale(tmp_path):
    S.write_report(tmp_path, S.report("2026-11-17"))
    assert view.payload(_cfg(tmp_path), TUE_2PM)["stale"] is False


def test_a_calendar_that_cannot_answer_is_unknown_not_fresh(tmp_path, monkeypatch):
    S.write_report(tmp_path, S.report("2026-11-13"))
    monkeypatch.setattr(view, "session_for", lambda day: None)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is True and out["stale"] is None
    assert "no completed session" in out["stale_reason"]


def test_the_report_age_is_measured_from_when_it_was_written(tmp_path):
    S.write_report(tmp_path, S.report("2026-11-16", written_at="2026-11-16T17:05:00-05:00"))
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["age_s"] == pytest.approx(((14 * 60) - (17 * 60 + 5)) * 60 + 24 * 3600)
    S.write_report(tmp_path, S.report("2026-11-16", written_at="2026-11-16T17:05:00"))
    os.utime(tmp_path / "rule_loop" / "latest.json", (1, 2))
    assert view.payload(_cfg(tmp_path), TUE_2PM)["age_s"] is None, (
        "a naive written_at is not guessed into a zone")


# --------------------------------------------------------------------------- the cache
def test_the_report_is_parsed_once_until_its_file_changes(tmp_path, monkeypatch):
    path = S.write_report(tmp_path, S.report())
    calls = []
    real = view._parse_report
    monkeypatch.setattr(view, "_parse_report", lambda raw: (calls.append(1), real(raw))[1])
    view.payload(_cfg(tmp_path), TUE_2PM)
    view.payload(_cfg(tmp_path), TUE_2PM)
    view.payload(_cfg(tmp_path), TUE_2PM)
    assert len(calls) == 1, "the page's poll re-parsed an unchanged file"
    S.write_report(tmp_path, S.report(registry={"registered": 99, "candidates": 0, "observed": 0,
                                                "controls": 0, "trials_total": 1,
                                                "judgements_spent": 0, "judgements_cap": 14}))
    os.utime(path, (os.stat(path).st_atime, os.stat(path).st_mtime + 5))
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert len(calls) == 2 and out["report"]["registry"]["registered"] == 99


def test_staleness_is_recomputed_on_every_request_not_cached(tmp_path):
    S.write_report(tmp_path, S.report("2026-11-13"))
    assert view.payload(_cfg(tmp_path), TUE_9AM)["stale"] is False
    assert view.payload(_cfg(tmp_path), TUE_2PM)["stale"] is True, (
        "the verdict was cached with the parse")


def test_a_file_that_appears_after_a_miss_is_read(tmp_path):
    assert view.payload(_cfg(tmp_path), TUE_2PM)["available"] is False
    S.write_report(tmp_path, S.report())
    assert view.payload(_cfg(tmp_path), TUE_2PM)["available"] is True


def test_the_reader_holds_no_connection_and_no_lock():
    """The route reads files. A shared connection or the write lock in this path is how a
    panel once stalled the trading loop."""
    import inspect

    src = inspect.getsource(view)
    for word in ("sqlite3", "state.conn", "write_lock", "threading", "Lock("):
        assert word not in src, word


# ---------------------------------------------------------------- the automatic pause
def test_no_pause_file_is_no_automatic_cause(tmp_path):
    assert view.pause_block(_cfg(tmp_path)) == {"state": "none", "record": None, "note": None}


def test_a_recorded_pause_is_served_with_its_numbers_as_one_line(tmp_path):
    S.write_pause(tmp_path, S.pause_record())
    block = view.pause_block(_cfg(tmp_path))
    assert block["state"] == "recorded"
    rec = block["record"]
    assert rec["action"] == "pause" and rec["strategy"] == "long_term" and rec["written"] is True
    assert rec["numbers_text"] == "sessions 31; upper_bound -4.2"
    assert rec["fired_at"].startswith("2026-11-17T16:25:00")


def test_a_pause_that_was_not_written_keeps_written_false(tmp_path):
    S.write_pause(tmp_path, S.pause_record(written=False))
    assert view.pause_block(_cfg(tmp_path))["record"]["written"] is False


@pytest.mark.parametrize("over, word", [
    ({"written": "yes"}, "written"),
    ({"written": None}, "written"),
    ({"action": "halt"}, "unknown action"),
    ({"strategy": ""}, "no strategy"),
    ({"fired_at": "2026-11-17T16:25:00"}, "no timezone"),
    ({"fired_at": "tonight"}, "fired_at"),
    ({"schema": "paper_auto_switch/2"}, "schema"),
    ({"check": None}, "no check"),
])
def test_a_pause_record_that_cannot_be_trusted_is_unreadable_not_ignored(tmp_path, over, word):
    S.write_pause(tmp_path, S.pause_record(**over))
    block = view.pause_block(_cfg(tmp_path))
    assert block["state"] == "unreadable" and word in block["note"], block
    assert block["record"] is None


def test_a_pause_file_that_is_not_json_is_unreadable(tmp_path):
    S.write_pause(tmp_path, "{broken")
    assert view.pause_block(_cfg(tmp_path))["state"] == "unreadable"


def test_the_pause_file_is_cached_by_modified_time_too(tmp_path, monkeypatch):
    path = S.write_pause(tmp_path, S.pause_record())
    calls = []
    real = view._parse_pause_state
    monkeypatch.setattr(view, "_parse_pause_state", lambda raw: (calls.append(1), real(raw))[1])
    view.pause_block(_cfg(tmp_path))
    view.pause_block(_cfg(tmp_path))
    assert len(calls) == 1
    S.write_pause(tmp_path, S.pause_record(written=False))
    os.utime(path, (os.stat(path).st_atime, os.stat(path).st_mtime + 5))
    assert view.pause_block(_cfg(tmp_path))["record"]["written"] is False and len(calls) == 2


def test_the_payload_never_raises_even_when_a_half_fails(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("disk")

    monkeypatch.setattr(view, "report_block", boom)
    monkeypatch.setattr(view, "pause_block", boom)
    out = view.payload(_cfg(tmp_path), TUE_2PM)
    assert out["available"] is False and "RuntimeError" in out["note"]
    assert out["auto_pause"]["state"] == "unreadable"
