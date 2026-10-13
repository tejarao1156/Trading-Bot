"""The Jev view's table: one row per subject and phase, finalised once (LLM-JEV).

Every test is named after the mistake it prevents. The store opens the same
``llm.sqlite3`` file as the spend ledger and must neither disturb it nor depend on
it; nothing here reaches the trading ledger.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import stat
import threading

import pytest
from _llm_gate_support import MON, et

from tbot.agents.schemas import YesNo
from tbot.llm.jev_store import FLOOR_N, JevStore, StoreBusy, iso_et, parse_et, read_report
from tbot.llm.shadow_views import JevAnswer
from tbot.llm.spend import SpendLedger


@pytest.fixture
def store(tmp_path):
    s = JevStore(tmp_path / "llm.sqlite3")
    yield s
    s.close()


def begin(store, subject="news|a", phase="session", day=MON, kind="news", at=None, state="{}"):
    return store.begin(subject=subject, phase=phase, kind=kind, market_date=day,
                       asked_at=at or et(10, 0), prompt_version="jev-view-1",
                       state_text=state, call_key="ck-" + subject + phase)


def test_a_restart_asked_the_same_story_again(store):
    """The natural key is (subject, phase): the second begin is refused."""
    assert begin(store) is True
    assert begin(store) is False
    assert begin(store, phase="preopen") is True, "another phase is another view"
    assert begin(store, subject="news|b") is True
    assert store.counts(MON)["PENDING"] == 3


def test_a_late_reply_overwrote_the_first_outcome(store):
    begin(store)
    assert store.answered("news|a", "session", answer=JevAnswer(YesNo.NO, 71),
                          answered_at=et(10, 0, 3), latency_ms=900, served_model="m") is True
    assert store.answered("news|a", "session", answer=JevAnswer(YesNo.YES, 99),
                          answered_at=et(10, 5), latency_ms=1, served_model="m") is False
    assert store.missed("news|a", "session", reason="LATE") is False
    row = store.view("news|a", "session")
    assert (row["status"], row["word"], row["confidence"]) == ("ANSWERED", "no", 71)


def test_a_missed_view_was_overwritten_by_a_later_answer(store):
    begin(store)
    assert store.missed("news|a", "session", reason="BAD_CONFIDENCE") is True
    assert store.answered("news|a", "session", answer=JevAnswer(YesNo.YES, 80),
                          answered_at=et(10, 1), latency_ms=1, served_model="m") is False
    row = store.view("news|a", "session")
    assert (row["status"], row["word"], row["reason"]) == ("MISSED", None, "BAD_CONFIDENCE")


def test_a_restart_asked_the_model_again_for_an_answer_it_had_already_paid_for(tmp_path):
    """Every row left PENDING by a dead process is LOST_RESTART, and stays so."""
    first = JevStore(tmp_path / "llm.sqlite3")
    begin(first)
    begin(first, subject="news|b")
    first.answered("news|b", "session", answer=JevAnswer(YesNo.YES, 60),
                   answered_at=et(10, 1), latency_ms=1, served_model="m")
    first.close()
    second = JevStore(tmp_path / "llm.sqlite3")
    try:
        assert second.sweep_lost_restart() == 1
        assert second.view("news|a", "session")["reason"] == "LOST_RESTART"
        assert second.view("news|b", "session")["status"] == "ANSWERED"
        assert begin(second) is False, "and it is never asked again"
    finally:
        second.close()


def test_a_transient_refusal_burned_the_view(store):
    begin(store)
    assert store.withdraw("news|a", "session") is True
    assert begin(store) is True, "withdrawn: the next pass may ask"
    store.missed("news|a", "session", reason="NOT_SENT:USE_CAP")
    assert store.withdraw("news|a", "session") is False, "a finalised row is never withdrawn"


def test_a_grade_was_written_twice_with_different_prices(store):
    begin(store)
    store.answered("news|a", "session", answer=JevAnswer(YesNo.YES, 60),
                   answered_at=et(10, 0, 5), latency_ms=1, served_model="m")
    kw = dict(unresolved_reason=None, entry_at=et(10, 1), entry_spot=100.0, exit_at=et(11, 1),
              exit_spot=101.0, ret_bp=100.0, scored=1, graded_at=et(11, 2))
    assert store.write_grade("news|a", "session", outcome="UP", **kw) is True
    assert store.write_grade("news|a", "session", outcome="DOWN",
                             **{**kw, "exit_spot": 99.0, "scored": 0}) is False
    row = store.view("news|a", "session")
    assert (row["outcome"], row["scored"], row["exit_spot"]) == ("UP", 1, 101.0)


def test_a_missed_view_was_graded(store):
    begin(store)
    store.missed("news|a", "session", reason="TIMEOUT")
    assert store.write_grade("news|a", "session", outcome="UP", unresolved_reason=None,
                             entry_at=None, entry_spot=None, exit_at=None, exit_spot=None,
                             ret_bp=None, scored=1, graded_at=et(11, 0)) is False
    assert store.ungraded() == []


def test_a_naive_timestamp_was_stored_as_if_it_were_eastern(store):
    with pytest.raises(ValueError):
        iso_et(dt.datetime(2026, 10, 5, 10, 0))
    with pytest.raises(ValueError):
        begin(store, at=dt.datetime(2026, 10, 5, 10, 0))
    assert parse_et("2026-10-05T10:00:00") is None, "a naive stamp on disk is not an instant"
    assert parse_et("2026-10-05T10:00:00-04:00") == et(10, 0)
    assert iso_et(et(10, 0).astimezone(dt.UTC)) == "2026-10-05T10:00:00-04:00"


def test_the_view_table_changed_the_gates_own_ledger(tmp_path):
    """The view store and the spend ledger share one file and one WAL, and neither
    touches the other's tables."""
    path = tmp_path / "llm.sqlite3"
    ledger = SpendLedger(path)
    store = JevStore(path)
    try:
        begin(store)
        conn = sqlite3.connect(path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master"
                                                 " WHERE type='table'")}
            assert {"llm_call", "llm_budget_day", "jev_view", "jev_story_member"} <= tables
            assert conn.execute("SELECT COUNT(*) FROM llm_call").fetchone()[0] == 0
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        finally:
            conn.close()
        mode = stat.S_IMODE(os.stat(path).st_mode)
        assert mode == 0o600, oct(mode)
    finally:
        store.close()
        ledger.close()


def test_a_background_thread_used_the_main_threads_connection(store):
    """check_same_thread=False behind one lock: a write from another thread works."""
    results: list[bool] = []

    def worker(n: int) -> None:
        results.append(begin(store, subject=f"news|t{n}"))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [True] * 8 and store.counts(MON)["PENDING"] == 8


def test_a_closed_store_raised_instead_of_saying_so(store):
    store.close()
    with pytest.raises(StoreBusy):
        begin(store)


def test_the_same_story_under_a_new_cluster_id_was_asked_again(store):
    """Identity survives growth: a candidate sharing a headline hash with a story
    held that date IS that story. A different date starts over."""
    a = store.story_key_for(["h1", "h2", "h3"], MON)
    grown = store.story_key_for(["h2", "h3", "h4", "h5"], MON)
    assert grown == a
    assert store.story_key_for(["h9"], MON) != a
    assert store.story_key_for(["h1"], MON + dt.timedelta(days=1)) != a
    with pytest.raises(ValueError):
        store.story_key_for([], MON)
    assert len(a) == 20


def test_a_subject_asked_in_one_phase_was_asked_again_in_the_other(store):
    begin(store, phase="preopen")
    assert store.asked_on("news|a", MON) is True
    assert store.asked_on("news|a", MON + dt.timedelta(days=1)) is False
    assert store.asked_on("news|zzz", MON) is False


def test_an_unasked_fire_was_recorded_as_a_view(store):
    assert store.record_unasked(subject="drive|2026-10-05|1", kind="drive", phase="session",
                                market_date=MON, at=et(9, 50), reason="NO_VIEW_BEFORE_FIRE")
    assert not store.record_unasked(subject="drive|2026-10-05|1", kind="drive",
                                    phase="session", market_date=MON, at=et(9, 51),
                                    reason="x")
    row = store.view("drive|2026-10-05|1", "session")
    assert (row["status"], row["reason"], row["word"]) == (
        "MISSED", "NO_VIEW_BEFORE_FIRE", None)
    assert store.count_views(MON, "drive", "session") == 0, \
        "a fire nobody asked about is not a view that was sent"


def test_a_hit_rate_below_the_floor_was_reported_as_a_finding(store, tmp_path):
    for n in range(FLOOR_N - 1):
        begin(store, subject=f"news|r{n}")
        store.answered(f"news|r{n}", "session", answer=JevAnswer(YesNo.YES, 70),
                       answered_at=et(10, 0, 1), latency_ms=1, served_model="m")
        store.write_grade(f"news|r{n}", "session", outcome="UP", unresolved_reason=None,
                          entry_at=et(10, 1), entry_spot=1.0, exit_at=et(11, 1),
                          exit_spot=1.1, ret_bp=1.0, scored=1, graded_at=et(11, 2))
    record = store.record()
    assert record["sufficient"] is False
    assert record["text"] == f"insufficient (n={FLOOR_N - 1} of {FLOOR_N})"
    report = read_report(tmp_path / "llm.sqlite3")
    assert report["sufficient"] is False and report["record"].startswith("insufficient")
    begin(store, subject="news|last")
    store.answered("news|last", "session", answer=JevAnswer(YesNo.YES, 70),
                   answered_at=et(10, 0, 1), latency_ms=1, served_model="m")
    store.write_grade("news|last", "session", outcome="UP", unresolved_reason=None,
                      entry_at=et(10, 1), entry_spot=1.0, exit_at=et(11, 1),
                      exit_spot=1.1, ret_bp=1.0, scored=1, graded_at=et(11, 2))
    assert store.record()["text"] == f"{FLOOR_N} of {FLOOR_N} right"


def test_the_report_created_a_file_that_was_not_there(tmp_path):
    missing = tmp_path / "nowhere.sqlite3"
    assert read_report(missing)["available"] is False
    assert not missing.exists(), "a read-only report writes nothing, not even an empty file"
    empty = tmp_path / "other.sqlite3"
    sqlite3.connect(empty).close()
    assert read_report(empty)["available"] is False
