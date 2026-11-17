"""The rule loop's database (LEARNING-LOOP T3.2, CONTRACT-wave3 section 2).

G10's Apply gate and the later failure check read this file with plain ``sqlite3``, so the
tables, the columns and the primary keys are a contract. Every test is named after the mistake it
guards: a reader that finds a column missing reads "no data" or crashes, and a promotion row that
is approved without a pass would let a setting reach paper.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import pytest

from tbot.shadow_learning.rules.research import loop_db

NOW = dt.datetime(2026, 11, 17, 17, 0, tzinfo=dt.UTC)

CONTRACT = {
    "meta": (["key", "value"], ["key"]),
    "run": (["run_id", "session_date", "started_at", "completed_at", "frozen_input_hash",
             "status"], ["run_id"]),
    "lot": (["rule_id", "version", "tier", "session_date", "lot_no"],
            ["rule_id", "version", "tier", "session_date", "lot_no"]),
    "session_result": (["rule_id", "version", "tier", "session_date", "judged", "exposure",
                        "lots", "net", "closed_net", "carried_net", "reason_none"],
                       ["rule_id", "version", "tier", "session_date"]),
    "stage": (["rule_id", "version", "rule_hash", "stage", "entered_at", "reason"],
              ["rule_id", "version", "entered_at"]),
    "judgement": (["rule_id", "version", "rule_hash", "look", "session_date", "result",
                   "p_value", "detail_json"], ["rule_id", "version", "look"]),
    "promotion": (["rule_id", "version", "rule_hash", "paper_setting_key",
                   "paper_setting_value_json", "s6_passed_at", "run_id", "approved",
                   "approved_words", "approved_at"], ["rule_id", "version"]),
}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _primary_key(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = [r for r in conn.execute(f"PRAGMA table_info({table})") if r[5] > 0]
    return [r[1] for r in sorted(rows, key=lambda r: r[5])]


def test_the_loop_database_lacked_a_table_or_column_a_reader_was_promised(tmp_path):
    conn = loop_db.open_db(tmp_path)
    for table, (columns, _key) in CONTRACT.items():
        have = _columns(conn, table)
        missing = [c for c in columns if c not in have]
        assert not missing, f"{table} lacks {missing}"


def test_the_loop_database_keyed_a_table_otherwise_than_the_contract(tmp_path):
    conn = loop_db.open_db(tmp_path)
    for table, (_names, key) in CONTRACT.items():
        assert _primary_key(conn, table) == key, table


def test_the_loop_database_did_not_say_its_schema_version(tmp_path):
    conn = loop_db.open_db(tmp_path)
    assert conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() == ("1",)


def test_opening_the_loop_database_twice_changed_it(tmp_path):
    first = loop_db.open_db(tmp_path)
    first.execute("INSERT INTO meta(key, value) VALUES ('x', 'y')")
    first.commit()
    first.close()
    second = loop_db.open_db(tmp_path)
    assert second.execute("SELECT value FROM meta WHERE key='x'").fetchone() == ("y",)


def test_a_database_of_another_schema_version_was_opened_as_if_it_were_ours(tmp_path):
    conn = loop_db.open_db(tmp_path)
    conn.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    with pytest.raises(loop_db.LoopDbError, match="schema"):
        loop_db.open_db(tmp_path)


def test_the_loop_database_used_a_write_ahead_log_a_read_only_reader_cannot_open(tmp_path):
    conn = loop_db.open_db(tmp_path)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
    conn.close()
    ro = sqlite3.connect(f"{(tmp_path / loop_db.DB_NAME).resolve().as_uri()}?mode=ro", uri=True,
                         timeout=0.5)
    ro.execute("PRAGMA query_only=ON")
    assert ro.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() == ("1",)


def test_a_transaction_that_failed_half_way_left_its_rows_behind(tmp_path):
    conn = loop_db.open_db(tmp_path)
    with pytest.raises(RuntimeError), loop_db.transaction(conn):
        conn.execute("INSERT INTO meta(key, value) VALUES ('half', 'written')")
        raise RuntimeError("the run died")
    assert conn.execute("SELECT 1 FROM meta WHERE key='half'").fetchone() is None


def _promotion(conn, *, rule_id="long_term@one_a_day", version=1, run_status="complete",
               key="long_term_max_fires_per_day", value="1", approved=0):
    conn.execute("INSERT OR REPLACE INTO run VALUES ('r1', '2027-05-03', ?, ?, 'abc', ?)",
                 (NOW.isoformat(), NOW.isoformat() if run_status == "complete" else None,
                  run_status))
    conn.execute("INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
                 "paper_setting_value_json, s6_passed_at, run_id, approved) "
                 "VALUES (?, ?, 'h', ?, ?, ?, 'r1', ?)",
                 (rule_id, version, key, value, NOW.isoformat(), approved))
    conn.commit()


def test_approve_worked_without_an_s6_pass(tmp_path):
    conn = loop_db.open_db(tmp_path)
    with pytest.raises(loop_db.ApprovalRefused, match="no S6 promotion"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "yes, do it", now=NOW)
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (0,)


def test_approve_stored_the_operators_words_changed(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn)
    words = "  Yes, apply it  --  but only for  one a day.\n"
    done = loop_db.approve_promotion(conn, "long_term@one_a_day", words, now=NOW)
    assert (done.rule_id, done.version) == ("long_term@one_a_day", 1)
    row = conn.execute("SELECT approved, approved_words, approved_at FROM promotion").fetchone()
    assert row[0] == 1 and row[1] == words and row[2] is not None


def test_approve_took_empty_words(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn)
    for words in ("", "   \n"):
        with pytest.raises(loop_db.ApprovalRefused, match="words"):
            loop_db.approve_promotion(conn, "long_term@one_a_day", words, now=NOW)
    assert conn.execute("SELECT approved FROM promotion").fetchone() == (0,)


def test_approve_overwrote_the_words_of_an_earlier_approval(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn)
    loop_db.approve_promotion(conn, "long_term@one_a_day", "first words", now=NOW)
    with pytest.raises(loop_db.ApprovalRefused, match="already approved"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "other words", now=NOW)
    assert conn.execute("SELECT approved_words FROM promotion").fetchone() == ("first words",)


def test_approve_accepted_a_pass_whose_run_never_completed(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn, run_status="running")
    with pytest.raises(loop_db.ApprovalRefused, match="run"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW)
    assert conn.execute("SELECT approved FROM promotion").fetchone() == (0,)


def test_approve_guessed_between_two_versions_of_one_rule(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn, version=1)
    conn.execute("INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
                 "paper_setting_value_json, s6_passed_at, run_id) "
                 "VALUES ('long_term@one_a_day', 2, 'h2', 'k', '1', ?, 'r1')", (NOW.isoformat(),))
    conn.commit()
    with pytest.raises(loop_db.ApprovalRefused, match="versions"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW)
    done = loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW, version=2)
    assert done.version == 2
    assert conn.execute("SELECT version FROM promotion WHERE approved=1").fetchall() == [(2,)]


def test_approve_naive_clock_was_stamped(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn)
    with pytest.raises(ValueError, match="timezone"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "words",
                                  now=dt.datetime(2026, 11, 17, 12, 0))


def test_the_loop_database_stored_a_local_time_that_sorts_wrong_across_a_clock_change():
    # an instant is stored in UTC, so two instants either side of the November clock change sort
    # in the order they happened
    before = dt.datetime(2026, 11, 1, 0, 30, tzinfo=dt.UTC).astimezone(
        dt.timezone(dt.timedelta(hours=-4)))
    after = dt.datetime(2026, 11, 1, 6, 30, tzinfo=dt.UTC).astimezone(
        dt.timezone(dt.timedelta(hours=-5)))
    assert loop_db.utc_iso(before) < loop_db.utc_iso(after)


def test_the_loop_database_was_written_outside_the_folder_it_was_given(tmp_path):
    out = tmp_path / "out"
    loop_db.open_db(out).close()
    assert sorted(p.name for p in out.iterdir()) == [loop_db.DB_NAME]
    assert not any(isinstance(p, Path) and p.name.endswith("-wal") for p in out.iterdir())


def test_approve_took_no_confirmation_from_the_operator(tmp_path):
    conn = loop_db.open_db(tmp_path)
    _promotion(conn)
    seen = []

    def refuse(pending):
        seen.append(pending)
        return False
    with pytest.raises(loop_db.ApprovalRefused, match="not confirmed"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW, confirm=refuse)
    assert conn.execute("SELECT approved FROM promotion").fetchone() == (0,)
    assert (seen[0].paper_setting_key, seen[0].paper_setting_value) == (
        "long_term_max_fires_per_day", 1)
    loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW,
                              confirm=lambda pending: True)
    assert conn.execute("SELECT approved FROM promotion").fetchone() == (1,)


def test_approve_asked_for_confirmation_of_a_pass_that_could_not_be_approved(tmp_path):
    conn = loop_db.open_db(tmp_path)
    asked = []
    with pytest.raises(loop_db.ApprovalRefused, match="no S6 promotion"):
        loop_db.approve_promotion(conn, "long_term@one_a_day", "words", now=NOW,
                                  confirm=lambda pending: asked.append(pending) or True)
    assert asked == []
