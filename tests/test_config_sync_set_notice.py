"""LEARNING-LOOP T3.6, review finding R3a-F15: ``config_sync --set`` on a ``long_term_*`` key or a
``<strategy>_mode`` row, with no approved promotion in the rule loop's database, prints a notice.

The dashboard's Apply now needs an approved loop promotion. This command never did and still
does not: it is the operator's own, hand-typed route, and the notice says so instead of leaving
the difference unsaid. It is a note, never a refusal, and it is printed by the command line only
(``main``), never by ``apply_tuned_row``, which runs inside the bot and prints nothing.

Each test is named after the mistake it prevents. The settings table is the in-memory stand-in of
``tests/test_config_sync_set.py``; the loop database is ``tests/rule_loop_fixture.py``'s. Nothing
here opens the real settings table or reads ``~/.trading-bot``.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

from tbot.config import DEFAULTS
from tbot.storage import config_sync
from tests.rule_loop_fixture import DB_NAME, make_loop_db
from tests.test_config_sync_set import (
    _blank_this_machines_settings,
    _Pg,
    _run,
    _Table,
)

KEY = "long_term_stop_fraction"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """No settings table from the machine, no variable from the machine, and the data directory
    is a scratch directory: the loop database the command looks for is the test's own."""
    def refuse():
        raise AssertionError("the test opened the real settings table")
    monkeypatch.setattr(config_sync, "_open_table", refuse)
    _blank_this_machines_settings(monkeypatch)
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))


def _set(capsys, *pairs, dry=True):
    argv = ["--set", *pairs] + (["--dry-run"] if dry else [])
    return _run(capsys, *argv)


def _loop_notes(out: str) -> list[str]:
    return [line for line in out.splitlines() if "rule loop" in line]


# ------------------------------------------------------------------ the notice is printed
def test_a_long_term_row_was_set_by_hand_with_no_word_about_the_loop(capsys):
    code, out, _pg = _set(capsys, f"{KEY}=0.25")
    assert code == 0, out
    notes = _loop_notes(out)
    assert len(notes) == 1, out
    assert KEY in notes[0] and "no approved promotion" in notes[0], notes[0]
    assert "Apply" in notes[0] and "does not exist" in notes[0], notes[0]


@pytest.mark.parametrize("key", sorted(set(config_sync.STRATEGY_MODE_KEYS.values())))
def test_a_strategy_mode_row_was_set_by_hand_with_no_word_about_the_loop(capsys, key):
    code, out, _pg = _set(capsys, f'{key}="shadow"')
    assert code == 0, out
    notes = _loop_notes(out)
    assert len(notes) == 1 and key in notes[0], out


def test_every_long_term_key_is_in_scope_by_prefix_not_by_a_hand_kept_list():
    keys = sorted(k for k in DEFAULTS if k.startswith("long_term_"))
    assert len(keys) >= 5
    for key in keys:
        assert config_sync._LONG_TERM_PREFIX == "long_term_"
        assert config_sync._watched_for_loop_approval(key), key


def test_one_notice_per_row_when_several_are_set_at_once(capsys):
    _code, out, _pg = _set(capsys, f"{KEY}=0.25", 'long_term_mode="shadow"')
    assert len(_loop_notes(out)) == 2, out


# ------------------------------------------------------- the notice is not printed
@pytest.mark.parametrize("pair", ["max_trades_per_day=5", "news_cluster_enabled=false",
                                  "max_position_fraction=0.3"])
def test_a_row_outside_the_long_term_and_mode_keys_was_noted_for_the_loop(capsys, pair):
    _code, out, _pg = _set(capsys, pair)
    assert _loop_notes(out) == [], out


def test_an_approved_matching_promotion_was_still_noted(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value=0.25)
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    assert _loop_notes(out) == [], out


def test_an_approved_promotion_for_another_value_was_taken_for_a_match(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value=0.30)
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1 and "another value" in notes[0], out


def test_an_unapproved_promotion_was_taken_for_an_approval(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value=0.25, approved=0)
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1 and "not approved" in notes[0], out


# ------------------------------------------------------------ it is a note, not a refusal
def test_the_notice_stopped_the_write(capsys):
    """Setting the row by hand still works: the note informs; it never blocks."""
    code, out, pg = _set(capsys, f"{KEY}=0.25", dry=False)
    assert code == 0, out
    assert pg.rows()[KEY] == 0.25
    assert len(_loop_notes(out)) == 1


def test_the_notice_created_or_wrote_the_loop_database(capsys, tmp_path):
    _set(capsys, f"{KEY}=0.25")
    assert not (tmp_path / DB_NAME).exists()
    make_loop_db(tmp_path, key=KEY, value=0.25)
    before = (tmp_path / DB_NAME).read_bytes()
    _set(capsys, f"{KEY}=0.25")
    assert (tmp_path / DB_NAME).read_bytes() == before


def test_a_broken_loop_file_stopped_the_command(capsys, tmp_path):
    (tmp_path / DB_NAME).write_bytes(b"not a database" * 50)
    code, out, _pg = _set(capsys, f"{KEY}=0.25")
    assert code == 0, out
    assert "could not be read" in out


# ------------------------------------- finding F11: "no" and "could not tell" are different
def test_a_note_said_no_promotion_existed_when_the_file_could_not_be_read(capsys, tmp_path):
    (tmp_path / DB_NAME).write_bytes(b"not a database" * 50)
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1, out
    assert "could not confirm an approved promotion" in notes[0], notes[0]
    assert "holds no approved promotion" not in notes[0], notes[0]


def test_a_note_said_no_promotion_existed_when_the_file_was_locked(capsys, tmp_path):
    import sqlite3

    holder = sqlite3.connect(make_loop_db(tmp_path, key=KEY, value=0.25), isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    notes = _loop_notes(out)
    assert len(notes) == 1 and "locked" in notes[0], out
    assert "could not confirm an approved promotion" in notes[0], notes[0]
    assert "holds no approved promotion" not in notes[0], notes[0]


def test_a_note_said_no_promotion_existed_for_a_schema_it_could_not_read(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value=0.25, schema_version="2")
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1 and "could not confirm an approved promotion" in notes[0], out


def test_a_missing_file_still_said_no_promotion_exists(capsys):
    """No file is a definite answer: the loop holds nothing, so "holds no approved promotion"."""
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1 and "holds no approved promotion" in notes[0], out
    assert "could not confirm" not in notes[0], notes[0]


def test_an_unapproved_row_still_said_no_promotion_exists(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value=0.25, approved=0)
    _code, out, _pg = _set(capsys, f"{KEY}=0.25")
    notes = _loop_notes(out)
    assert len(notes) == 1 and "holds no approved promotion" in notes[0], out


# ------------------------------- finding F7: a note must never stop a write
def test_a_failing_notice_stopped_the_write(capsys, monkeypatch):
    def boom(new, config):
        raise RuntimeError("the notice itself broke")

    monkeypatch.setattr(config_sync, "_promotion_notes", boom)
    code, out, pg = _set(capsys, f"{KEY}=0.25", dry=False)
    assert code == 0, out
    assert pg.rows()[KEY] == 0.25
    notes = _loop_notes(out)
    assert len(notes) == 1 and "could not read the rule loop's database" in notes[0], out


def test_a_deeply_nested_loop_row_stopped_the_command(capsys, tmp_path):
    make_loop_db(tmp_path, key=KEY, value_json="[" * 200_000 + "]" * 200_000)
    code, out, pg = _set(capsys, f"{KEY}=0.25", dry=False)
    assert code == 0, out
    assert pg.rows()[KEY] == 0.25
    assert len(_loop_notes(out)) == 1, out


# ------------------------------------------------ command line only, never the bot's writer
def test_apply_tuned_row_printed_a_loop_notice(capsys):
    """`apply_tuned_row` runs inside the bot (and inside the dashboard's Apply): it prints
    nothing and never builds the command's notes."""
    table = _Table(_Pg())
    result = config_sync.apply_tuned_row(table, KEY, 0.25, note="test")
    seen = capsys.readouterr()
    assert result.written, result
    assert seen.out == "" and seen.err == ""


def test_apply_tuned_row_reaches_the_notice_helper():
    tree = ast.parse(pathlib.Path(config_sync.__file__).read_text())
    func = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "apply_tuned_row")
    called = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)}
    assert "_notes" not in called and "_promotion_notes" not in called


def test_the_command_took_the_door_from_the_gate_not_a_copy():
    """One reader of the loop database for both doors, so the two cannot disagree on what
    `approved` means."""
    from tbot.learning import rule_loop_door

    assert config_sync.check_approved_promotion is rule_loop_door.check_approved_promotion
