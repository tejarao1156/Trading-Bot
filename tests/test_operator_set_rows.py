"""OPERATOR-SET-ROWS (24 Nov 2026): a settings row the operator set on purpose must survive a bare
``config_sync --apply``, and the log must not tell a reader to delete it.

The operator set one row by hand on 24 Nov 2026 at 03:05:51 ET, ``long_term_stop_fraction`` = 0.15 (CLAUDE.md,
LONG-TERM-STOP-15); on Thu 26 Nov 2026 at 20:40:38 ET he answered "10%" and the listed value became 0.10 (CLAUDE.md
LONG-TERM-STOP-10, the amendment inside the LONG-TERM entry; the 15% is history and is now a row at another value). The row
differs from the built-in default 0.20 and was on no list of deliberate rows, so:

* a bare ``config_sync --apply`` (exit 0, ``deleted ['long_term_stop_fraction']``) deleted the trial; and
* the settings read printed "Clear it with: python -m tbot.storage.config_sync --apply long_term_stop_fraction"
  as a WARNING, 267 times on 24 Nov 2026, so a reader who followed the log undid the trial.

``tbot.config.OPERATOR_SET_ROWS`` is a value-exact list beside ``ACKNOWLEDGED_SHADOW_ROWS``. These tests hold
the list, the two functions that read it and the four places in ``config_sync`` that act on it. Each is named
after the mistake it prevents. Nothing here opens the real settings table or reads ``~/.trading-bot``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import pathlib
import re

import pytest

import tbot.config as cfg
from tbot.config import DEFAULTS, ENV_OVERRIDES, PROD_PINNED, load_config, standing_rollback_rows
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, describe, drift
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.test_config_sync import _Rows
from tests.test_config_sync import _Table as _SyncTable
from tests.test_config_sync_set import _blank_this_machines_settings, _Pg, _run

KEY = "long_term_stop_fraction"
STOP = 0.10
"""The listed value of the stop row since his answer of Thu 26 Nov 2026, 20:40:38 ET: "10%" (LONG-TERM-STOP-10). Every test below reads
THIS, never a typed 0.15: the list is the one truth source (the 15% of 24 Nov 2026 is history, ``OLD_TRIAL``)."""
OLD_TRIAL = 0.15
"""The stop trial of 24 Nov 2026: now a row at ANOTHER value than the listed one (warned about, deleted by a bare ``--apply``)."""
FLOOR_KEY = "long_term_profit_floor_level"
"""The second row of the list (E2, 25 Nov 2026): the profit floor's sell level 0.05, set after his yes of 14:19:41 ET."""
BOTH = {KEY: STOP, FLOOR_KEY: 0.05}
COST_KEY = "long_term_max_cost_per_contract"
"""The third row of the list (G-W, 6 Dec 2026): the per-contract cap of long_term at $700, his answer "Cap at $700 a contract (Recommended)" of
Sun 6 Dec 2026, 20:26:33 ET, because the Webull paper account shows $776 of buying power and R15 refuses a buy over 95% of it."""
COST = 700.0
STAMPS = {KEY: "2026-11-26 20:40:38", FLOOR_KEY: "2026-11-25 14:19:41", COST_KEY: "2026-12-06 20:26:33"}
"""The Eastern time of the message each entry quotes: ONE time for each key. The first build of the list held one hard-coded
time for every entry, so a second entry quoted at another time failed the transcript check (E2, 25 Nov 2026)."""
DIALOG_KEYS = {COST_KEY}
"""The entries whose quotation is the label of an option he chose in a dialog (a user record whose ``toolUseResult`` holds ``answers``), not
a message he typed. The check reads that record at its stamp; any other entry is still checked as a typed message."""
ROOT = pathlib.Path(__file__).resolve().parents[1]
BREAKING_PHRASES = ("--apply", "Clear it with", "To clear")


def _found_as_a_dialog_answer(mm, words: str, stamp: str) -> bool:
    """True when ``words`` is one of the answers of a dialog he answered, in a record stamped ``stamp`` (Eastern)."""
    import json as _json

    from tests._transcript_stamp import eastern_stamp

    needle = _json.dumps(words, ensure_ascii=False)[1:-1].encode()
    at = mm.find(needle)
    seen: set[int] = set()
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            try:
                record = _json.loads(mm[start:end])
            except ValueError:
                record = {}
            result = record.get("toolUseResult") if record.get("type") == "user" else None
            answers = result.get("answers") if isinstance(result, dict) else None
            if isinstance(answers, dict) and words in answers.values() and eastern_stamp(record) == stamp:
                return True
        at = mm.find(needle, end)
    return False


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """No variable of this machine reaches the tests, the data folder is a scratch folder, no real settings
    table is opened, and the once-per-boot memory of ``config_sync`` starts empty (each test is its own boot)."""
    def refuse():
        raise AssertionError("the test opened the real settings table")

    monkeypatch.setattr(config_sync, "_open_table", refuse)
    _blank_this_machines_settings(monkeypatch)
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    config_sync._NAMED_ONCE.clear()
    yield
    config_sync._NAMED_ONCE.clear()


def _lines(caplog, level):
    return [r.getMessage() for r in caplog.records
            if r.levelno == level and r.name.endswith("config_sync")]


def _overlay(rows, tmp_path, env=None):
    env = {**(env or {}), "TBOT_DATA_DIR": str(tmp_path)}
    base = load_config(env)
    accepted, _complaints = validate_overlay(dict(rows), base)
    return apply_overlay(base, accepted, env=env)


def _main(argv, rows, capsys):
    mirror = _Rows(rows)
    code = config_sync.main(argv, table=_SyncTable(mirror=mirror), overlay=dict(rows))
    return code, capsys.readouterr().out, mirror


# ----------------------------------------------------------------- the bare --apply
def test_a_bare_apply_deleted_the_operators_stop_row(capsys):
    """Probe 2 of the brief: exit 0 and ``deleted ['long_term_stop_fraction']``. The row is the operator's trial."""
    code, out, mirror = _main(["--apply"], {KEY: STOP}, capsys)
    assert mirror.deleted == [], f"a bare --apply deleted the operator's own row: {out}"
    assert code == 0, out
    assert KEY in out, "the tool did not say that the row stands"


def test_a_bare_apply_cleared_the_stop_row_beside_a_stale_one(capsys):
    """The other row is cleared (the tool still works); the operator's row is named as left on purpose."""
    code, out, mirror = _main(["--apply"], {KEY: STOP, "capital": 5000.0}, capsys)
    assert mirror.deleted == ["capital"], out
    assert code == 0, out
    assert "not cleared, on purpose" in out and KEY in out.split("not cleared, on purpose", 1)[1], out


def test_naming_the_stop_row_still_cleared_it(capsys):
    """Naming a key is the operator going back on purpose. The protection must not take that away."""
    code, out, mirror = _main(["--apply", KEY], {KEY: STOP}, capsys)
    assert mirror.deleted == [KEY], out
    assert code == 0, out
    code, out, mirror = _main(["--apply", KEY], {KEY: STOP, "capital": 5000.0}, capsys)
    assert mirror.deleted == [KEY], "naming the key must clear only that key"


def test_the_sync_tool_printed_a_remedy_that_deletes_the_stop_row(capsys):
    """The dry run printed "To clear these rows: ... --apply long_term_stop_fraction" and exited 1."""
    code, out, mirror = _main([], {KEY: STOP}, capsys)
    assert code == 0, out
    assert mirror.deleted == []
    for phrase in BREAKING_PHRASES:
        assert phrase not in out, f"the dry run still says {phrase!r}: {out}"
    assert "except the operator's own settings, which stand: long_term_stop_fraction" in out, out
    assert "documented rollback rows" not in out, "the operator's row is not a documented rollback row"


def test_the_operators_row_was_called_a_rollback_row_beside_the_ten_shadow_rows(capsys):
    """With the ten shadow rows present the old clause "documented rollback rows, which stand" must not list the
    operator's row (it is not one), and must still list what it listed before."""
    rows = {KEY: STOP, "macd_rsi_rsi_low": 44.3}
    code, out, _mirror = _main([], rows, capsys)
    assert code == 0, out
    rollback_clause = out.split("documented rollback rows, which stand:", 1)[1].split(";", 1)[0]
    assert "macd_rsi_rsi_low" in rollback_clause and KEY not in rollback_clause, out
    assert "operator's own settings, which stand: long_term_stop_fraction" in out, out


# ----------------------------------------------------------------- the words in the log
def test_the_log_printed_a_remedy_that_deletes_a_deliberate_row():
    base = load_config({})
    rows = {KEY: STOP}
    kept = standing_rollback_rows(base, rows)
    assert KEY in kept
    (line,) = describe(drift(base, rows), deliberate=kept)
    for phrase in BREAKING_PHRASES:
        assert phrase not in line, f"the line still says {phrase!r}: {line}"
    assert line.startswith(f"{KEY}: the settings table says {STOP}"), "the page's routine-line filter reads this phrase"
    assert "built-in configuration says 0.2" in line
    assert "Nothing to clear" in line
    assert f"--set {KEY}=0.2" in line, "the way back on purpose is --set"
    reason = cfg.OPERATOR_SET_ROWS[KEY][1]
    assert reason in line, "the dated reason never reached the line"
    assert '"10%"' in line and "20:40:38 ET" in line, "his word and its time must be in the line"
    assert "Fri 27 Nov 2026" in line, "the review date must be in the line"


def test_the_operators_row_warned_on_every_gate_read(caplog, tmp_path):
    """24 Nov 2026: 267 WARNING lines, each telling the reader to delete the row. Five gate reads now give one INFO line
    and no WARNING for the key."""
    with caplog.at_level(logging.DEBUG):
        for _ in range(5):
            merged = _overlay({KEY: STOP}, tmp_path)
    assert merged[KEY] == STOP, "the row still wins: the list changes what is said, not what runs"
    info = [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{KEY}:")]
    assert len(info) == 1, info
    assert not [ln for ln in _lines(caplog, logging.WARNING) if KEY in ln], _lines(caplog, logging.WARNING)


def test_the_operator_row_was_named_every_cycle(caplog, tmp_path):
    """Once per boot, like the ten shadow rows: a row that changes value is named again, the same row is not."""
    with caplog.at_level(logging.DEBUG):
        _overlay({KEY: STOP}, tmp_path)
        _overlay({KEY: STOP}, tmp_path)
        after_first_value = [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{KEY}:")]
        _overlay({KEY: 0.12}, tmp_path)
        _overlay({KEY: 0.12}, tmp_path)
    assert len(after_first_value) == 1, "the same row was named on every read"
    warned = [ln for ln in _lines(caplog, logging.WARNING) if ln.startswith(f"{KEY}:")]
    assert len(warned) == 2, "a row at another value is a stale row again, warned on every read as before"
    assert all("Clear it with" in ln for ln in warned)


def test_the_page_read_logged_the_operators_row(caplog, tmp_path):
    """The dashboard's own settings read is quiet (INFO and the routine "the settings table says" lines are dropped);
    the boot read logs the row once. The sentence carries the phrase the filter keys on."""
    from tbot.app import _quiet_page_read

    with caplog.at_level(logging.DEBUG):
        _overlay({KEY: STOP}, tmp_path)                               # the boot read
        with _quiet_page_read():
            _overlay({KEY: STOP}, tmp_path)
            _overlay({KEY: 0.12}, tmp_path)                           # a warning of the page read is dropped
    seen = [ln for ln in _lines(caplog, logging.INFO) + _lines(caplog, logging.WARNING) if ln.startswith(f"{KEY}:")]
    assert len([ln for ln in seen if "Nothing to clear" in ln]) == 1, seen
    assert not [ln for ln in seen if "Clear it with" in ln], "the page read wrote the routine warning"


# ----------------------------------------------------------------- value-exact and type-exact
@pytest.mark.parametrize("value", [OLD_TRIAL, 0.12, 0.1000001, 0.2000001])
def test_the_stop_row_at_another_value_was_also_protected(value, caplog, tmp_path, capsys):
    """The list keeps a row at EXACTLY the listed value. The same key at another value is a new decision nobody has
    listed: warned about as before, deleted by a bare --apply as before, and named once at INFO as a stale list."""
    base = load_config({})
    rows = {KEY: value}
    assert KEY not in standing_rollback_rows(base, rows)
    (line,) = describe(drift(base, rows), deliberate=standing_rollback_rows(base, rows))
    assert "Clear it with" in line
    with caplog.at_level(logging.DEBUG):
        _overlay(rows, tmp_path)
    assert len([ln for ln in _lines(caplog, logging.WARNING) if ln.startswith(f"{KEY}:")]) == 1
    notes = [ln for ln in _lines(caplog, logging.INFO) if "OPERATOR_SET_ROWS" in ln]
    assert len(notes) == 1 and KEY in notes[0] and repr(value) in notes[0], notes
    assert "update OPERATOR_SET_ROWS in tbot.config in the same change" in notes[0]
    code, _out, mirror = _main(["--apply"], rows, capsys)
    assert mirror.deleted == [KEY] and code == 0, "a row at another value is cleared by a bare --apply, as before"


class _FloatLookalike(float):
    """Equal to 0.1 and a float by ``isinstance``, but not the type the settings table gave back."""


def test_the_stale_list_note_was_logged_on_every_gate_read(caplog, tmp_path):
    """About 1,400 reads a day: the stale-list INFO is named once per boot and per value, like the row line. A second value is a
    new row and is named again."""
    with caplog.at_level(logging.DEBUG):
        _overlay({KEY: 0.12}, tmp_path)
        _overlay({KEY: 0.12}, tmp_path)
        _overlay({KEY: 0.12}, tmp_path)
        after_one_value = [ln for ln in _lines(caplog, logging.INFO) if "OPERATOR_SET_ROWS" in ln]
        _overlay({KEY: 0.13}, tmp_path)
        _overlay({KEY: 0.13}, tmp_path)
    notes = [ln for ln in _lines(caplog, logging.INFO) if "OPERATOR_SET_ROWS" in ln]
    assert len(after_one_value) == 1, f"the same stale-list note was logged on every read: {after_one_value}"
    assert len(notes) == 2 and "0.13" in notes[1], notes


def test_a_set_of_another_key_printed_the_operator_list_note(capsys):
    """``--set capital=...`` while the table holds the stop at another value said "update OPERATOR_SET_ROWS": the note belongs to
    a ``--set`` OF the listed key, not to every ``--set`` while some row is off the list."""
    pg = _Pg({KEY: 0.12})
    code, out, _pg = _run(capsys, "--set", "capital=1500", "--dry-run", pg=pg)
    assert code == 0, out
    assert "OPERATOR_SET_ROWS" not in out and "operator-set row" not in out, out
    code, out, _pg = _run(capsys, "--set", f"{KEY}=0.12", "--dry-run", pg=_Pg({KEY: 0.12}))
    assert "operator-set row" in out and "update OPERATOR_SET_ROWS" in out, out


@pytest.mark.parametrize("value", [
    pytest.param("0.1", id="text-0.1"), pytest.param(10, id="int-10"), pytest.param(True, id="bool-true"),
    pytest.param([0.1], id="list"), pytest.param(None, id="none"), pytest.param("10%", id="text-10-percent"),
    pytest.param(_FloatLookalike(0.1), id="float-subclass")])
def test_a_value_of_another_type_was_kept_as_the_operators(value):
    """Same type and equal: a text, an int, a bool, a list or a float subclass is not the operator's 0.1."""
    assert cfg.operator_set_rows({KEY: value}) == {}
    assert KEY not in standing_rollback_rows(load_config({}), {KEY: value})


def test_the_listed_value_is_kept_and_says_why():
    found = cfg.operator_set_rows({KEY: STOP, "capital": 5000.0})
    assert list(found) == [KEY] and found[KEY] == cfg.OPERATOR_SET_ROWS[KEY][1]
    assert cfg.operator_set_rows({}) == {}
    assert cfg.operator_set_notes({KEY: STOP}) == {}, "a row at the listed value needs no note"
    assert cfg.operator_set_notes({"capital": 5000.0}) == {}, "a key with no row needs no note"


# ----------------------------------------------------------------- another profile
def test_a_bare_apply_on_a_prod_profile_deleted_the_operators_row(monkeypatch, capsys, caplog, tmp_path):
    """The list is profile-blind on purpose (CLAUDE.md OPERATOR-SET-ROWS): a prod-host ``--apply`` must not delete the paper
    host's row from the shared table. The pin still wins: a prod profile runs its own value for a pinned key whatever the row says."""
    prod = {"TBOT_PROFILE": "prod"}
    assert KEY in standing_rollback_rows(load_config(prod), {KEY: STOP})
    monkeypatch.setenv("TBOT_PROFILE", "prod")
    code, out, mirror = _main(["--apply"], {KEY: STOP}, capsys)
    assert mirror.deleted == [] and code == 0, out
    code, out, mirror = _main(["--apply"], {KEY: STOP, "capital": 5000.0}, capsys)
    assert mirror.deleted == ["capital"] and code == 0, out
    assert "not cleared, on purpose" in out and KEY in out.split("not cleared, on purpose", 1)[1], out
    with caplog.at_level(logging.DEBUG):
        merged = _overlay({KEY: STOP, "long_term_enabled": True}, tmp_path, env=prod)
    assert merged["long_term_enabled"] is False, "the prod pin of long_term_enabled lost to a settings row"
    assert merged[KEY] == STOP, "the row still wins for the key that no pin names"
    assert [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{KEY}:") and "Nothing to clear" in ln]
    assert "long_term_enabled" in PROD_PINNED or cfg.LONG_TERM_PINNED["long_term_enabled"] is False


def test_the_operators_clause_was_printed_for_a_row_equal_to_the_default(monkeypatch, capsys):
    """If the environment sets the key to the row's own value there is no disagreement: the dry run must not say that the
    operator's row stands as an exception to a table that agrees (it also must not call it a rollback row)."""
    (name,) = [n for n, k in ENV_OVERRIDES.items() if k == KEY]
    monkeypatch.setenv(name, str(STOP))
    code, out, mirror = _main([], {KEY: STOP}, capsys)
    assert code == 0 and mirror.deleted == [], out
    assert "operator's own settings" not in out and KEY not in out, out
    assert "documented rollback rows" not in out, out


# ----------------------------------------------------------------- --set
def test_a_set_of_a_listed_key_to_another_value_said_nothing(capsys):
    """``--set long_term_stop_fraction=0.12`` moves the row off the list: the tool says to edit the list in the
    same change. ``--set`` of the listed value says neither that nor "a bare --apply deletes" (the row is kept)."""
    code, out, _pg = _run(capsys, "--set", f"{KEY}=0.12", "--dry-run")
    assert code == 0, out
    assert "OPERATOR_SET_ROWS" in out and "update OPERATOR_SET_ROWS in tbot.config" in out, out
    code, out, _pg = _run(capsys, "--set", f"{KEY}={STOP}", "--dry-run")
    assert code == 0, out
    assert "OPERATOR_SET_ROWS" not in out, out
    assert "a bare --apply deletes the row for" not in out, "the listed value is kept by a bare --apply"
    code, out, _pg = _run(capsys, "--set", f"{KEY}={OLD_TRIAL}", "--dry-run")
    assert code == 0, out
    assert "update OPERATOR_SET_ROWS in tbot.config" in out, "a --set back to the 15% trial must say that the list changes with it"


# ----------------------------------------------------------------- what the list does NOT change
def test_the_operators_list_changed_the_defaults():
    """The list adds no default and no bound: ``DEFAULTS`` still says 0.20, the freeze cannot move, and the key is
    not smuggled into the shadow list."""
    assert DEFAULTS[KEY] == 0.20
    assert load_config({})[KEY] == 0.20
    assert KEY not in cfg.ACKNOWLEDGED_SHADOW_ROWS
    assert KEY in BOUNDS, "the bound is read here, never edited"


def test_the_protected_row_moved_a_rule_freeze_hash(monkeypatch, tmp_path):
    """The freeze is built from ``load_config``, the settings cache and the profile pins. It must not read the
    operator list: the same record with the list as shipped and with it emptied (the hash of every rule covers it)."""
    import datetime as dt

    from tbot.shadow_learning.rules import frozen

    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({KEY: STOP, "long_term_same_day_only": True}))
    now = dt.datetime(2026, 11, 24, 23, 0, tzinfo=dt.UTC)
    with_list = frozen.build_frozen({}, cache, now=now)
    monkeypatch.setattr(cfg, "OPERATOR_SET_ROWS", {})
    without_list = frozen.build_frozen({}, cache, now=now)
    assert with_list.hashed_part() == without_list.hashed_part()
    digest = [hashlib.sha256(json.dumps(f.hashed_part(), sort_keys=True).encode()).hexdigest()
              for f in (with_list, without_list)]
    assert digest[0] == digest[1]
    assert with_list[KEY] == STOP
    import ast

    tree = ast.parse(pathlib.Path(frozen.__file__).read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    named = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert not [m for m in imported if m.endswith("config_sync")], "the freeze imports the sync tool"
    assert not named & {"OPERATOR_SET_ROWS", "operator_set_rows", "operator_set_notes", "standing_rollback_rows"}


# ----------------------------------------------------------------- the list itself
def test_a_listed_row_equal_to_its_default_stayed_listed():
    """Every entry is a real key, a value that DIFFERS from the default (the day he moves 0.10 into ``DEFAULTS`` this
    fails and the entry must go), of the default's type, inside its bound, accepted by the loader, with a dated
    reason that holds a year, a clock time with ET and a quotation."""
    base = load_config({})
    assert cfg.OPERATOR_SET_ROWS, "an empty list protects nothing: delete the machinery with the last entry"
    for key, (value, reason) in cfg.OPERATOR_SET_ROWS.items():
        assert key in DEFAULTS, key
        assert value != DEFAULTS[key], f"{key}: the entry equals the built-in default; remove it"
        assert type(value) is type(DEFAULTS[key]), key
        accepted, complaints = validate_overlay({key: value}, base)
        assert accepted == {key: value} and not complaints, (key, complaints)
        assert re.search(r"\b20\d\d\b", reason), f"{key}: the reason holds no year"
        assert re.search(r"\b\d\d:\d\d:\d\d ET\b", reason), f"{key}: the reason holds no clock time with ET"
        assert '"' in reason, f"{key}: the reason quotes no words"
        assert "--set" in reason or "set it back" in reason or "revert" in reason, f"{key}: no way back"


def test_the_operator_list_kept_a_prod_pinned_key_without_saying_so():
    """The list is profile-blind on purpose (like the ten shadow rows): a prod-host --apply must not delete the paper
    host's rows from the shared table. The price is paid at build time: an entry whose key a prod pin, floor or
    ceiling also names must say so in its reason. Moot today, so the guard is also run on a synthetic entry."""
    assert _unsaid_pins(cfg.OPERATOR_SET_ROWS) == []
    synthetic = {"news_cluster_enabled": (False, "set on 24 Nov 2026 03:00:00 ET: \"words\"")}
    assert _unsaid_pins(synthetic) == ["news_cluster_enabled"], "the guard cannot see a pinned key"
    said = {"news_cluster_enabled": (False, "set on 24 Nov 2026 03:00:00 ET: \"words\"; a prod profile pins it True")}
    assert _unsaid_pins(said) == []


def _unsaid_pins(rows) -> list[str]:
    """The keys of ``rows`` that a prod pin, floor or ceiling names and whose reason does not say "a prod profile"."""
    from tbot.research.eod_review import pin_table_names

    pinned = {key for name in pin_table_names() for key in getattr(cfg, name)}
    return sorted(key for key, (_value, reason) in rows.items()
                  if key in pinned and "prod profile" not in reason)


def test_the_operator_list_and_another_list_named_one_key():
    """One key, one list. A key on two lists gets two sentences and two remedies."""
    operator = set(cfg.OPERATOR_SET_ROWS)
    assert not operator & set(cfg.ACKNOWLEDGED_SHADOW_ROWS)
    assert not operator & set(cfg.OLD_KEY_ROLLBACKS)
    for name, value in vars(cfg).items():
        if name != "OPERATOR_SET_ROWS" and name.endswith("_ROLLBACK") and isinstance(value, dict):
            shared = operator & set(value)
            # G-W (6 Dec 2026): ONE named exception. `long_term_max_cost_per_contract` is a rollback row of LONG_TERM_ROLLBACK at 10.0 (the
            # floor: "the cap at the floor, moot once disabled") and, since his answer of 6 Dec 2026, an operator-set row at 700.0. The two lists
            # judge the row by EXACT value, so they never name the same row: the key is on both lists, the rows are never the same row.
            # The exception is exact (this key, this list, this rollback value, a listed value that DIFFERS) and nothing else is allowed.
            allowed = {COST_KEY} if name == "LONG_TERM_ROLLBACK" else set()
            for key in shared - allowed:
                raise AssertionError(f"{name} also names an operator-set key: {key}")
            for key in shared & allowed:
                assert cfg.OPERATOR_SET_ROWS[key][0] != value[key], f"{key}: the listed value equals the rollback value in {name}"
                assert key == COST_KEY and value[key] == 10.0 and cfg.OPERATOR_SET_ROWS[key][0] == COST


def test_the_rule_loop_support_kept_a_second_copy_of_the_trial_row(monkeypatch):
    """Two copies of one fact drift. The support module reads the list in ``tbot.config`` and holds none: it follows the
    list when the list changes (a hard-coded copy equals the list today and would pass a plain equality)."""
    from tests import _rule_loop_support as support

    assert not hasattr(support, "PAPER_TRIAL_ROWS"), "the second copy of the trial row is back"
    assert support.trial_rows() == {key: value for key, (value, _why) in cfg.OPERATOR_SET_ROWS.items()
                                    if key not in support.SEED_ROWS_NOT_APPLIED}
    assert support.live_seed_rows()[KEY] == STOP
    monkeypatch.setattr(cfg, "OPERATOR_SET_ROWS", {"some_other_key": (7, "a reason")})
    assert support.trial_rows() == {"some_other_key": 7}, "the support module holds its own copy of the row"


# ----------------------------------------------------------------- a failure inside the list
def test_an_unreadable_list_stopped_the_bare_apply(monkeypatch, capsys, caplog, tmp_path):
    """If the list cannot be read, a bare --apply must not delete a row (it raises first), and the boot overlay says
    it could not reconcile and still applies the row. Both directions keep the operator's row."""
    def boom(_rows):
        raise RuntimeError("the list could not be read")

    monkeypatch.setattr(cfg, "operator_set_rows", boom)
    mirror = _Rows({KEY: STOP, "capital": 5000.0})
    with pytest.raises(RuntimeError):
        config_sync.main(["--apply"], table=_SyncTable(mirror=mirror),
                         overlay={KEY: STOP, "capital": 5000.0})
    capsys.readouterr()
    assert mirror.deleted == [], "a row was deleted although the list could not be read"
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level(logging.DEBUG):
        merged = apply_overlay(load_config(env), {KEY: STOP}, env=env)
    assert merged[KEY] == STOP, "the overlay dropped the row because the list failed"
    assert [ln for ln in _lines(caplog, logging.WARNING) if ln.startswith("could not reconcile")]


# ----------------------------------------------------------------- the words are his
TRANSCRIPT_NAMES = ("bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl", "55d982db-e68e-4765-b261-c38b7ce86505.jsonl")
"""The session transcripts that hold his words of the list. The 24 to 26 Nov answers are in the first; his 6 Dec answer (the $700 cap)
is in the second, which is another session (G-W fix round 1, 6 Dec 2026: the check read ONE file and failed the $700 entry)."""


def _transcripts(home: pathlib.Path | None = None) -> list[pathlib.Path]:
    """Every transcript of his that is on this machine: ``TBOT_TRANSCRIPT`` (when set and present), then the named session files. No
    duplicates. Empty when none exists. The home folder comes from the password database, not ``$HOME``: the guarded test runner points
    ``$HOME`` at a scratch folder."""
    import os
    import pwd

    if home is None:
        home = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)

    found: list[pathlib.Path] = []
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env and pathlib.Path(env).exists():
        found.append(pathlib.Path(env))
    for name in TRANSCRIPT_NAMES:
        for path in sorted(home.glob(f".claude/projects/*/{name}")):
            if path not in found and all(not path.samefile(p) for p in found):
                found.append(path)
    return found


def test_a_quotation_of_his_in_the_list_is_not_in_the_transcript():
    """The reason quotes the operator. The words are found in a message of his when a session transcript is on this
    machine (the repository's pattern: ``tests/test_night_21_nov_claude_md_entries.py``); skipped only when NONE is on it. Each entry
    is checked at ITS OWN time (``STAMPS``), in ANY of the transcripts (``_transcripts``): the entries come from different sessions,
    and a check of one file failed the entry whose words sit in another."""
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    paths = _transcripts()
    if not paths:
        pytest.skip("no session transcript is on this machine")
    import mmap

    quotes = {key: re.findall(r'"([^"]+)"', reason) for key, (_v, reason) in cfg.OPERATOR_SET_ROWS.items()}

    def found_in_any(key: str, words: str) -> bool:
        stamp = STAMPS[key]
        check = _found_as_a_dialog_answer if key in DIALOG_KEYS else _found_in_transcript
        for path in paths:
            with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                if check(mm, words, stamp):
                    return True
        return False

    for key, found in quotes.items():
        assert found, f"{key}: no quotation to check"
        for words in found:
            kind = "dialog answer" if key in DIALOG_KEYS else "message"
            assert found_in_any(key, words), (
                f"{key}: {words!r} is not his {kind} of {STAMPS[key]} ET in any of {[p.name for p in paths]}")


def test_the_transcript_search_lists_every_file_that_exists(monkeypatch, tmp_path):
    """The search must not stop at ``TBOT_TRANSCRIPT``: it adds the named session files that exist, once each."""
    home = tmp_path / "home"
    proj = home / ".claude" / "projects" / "p"
    proj.mkdir(parents=True)
    for name in TRANSCRIPT_NAMES:
        (proj / name).write_text("{}\n")
    env_file = tmp_path / "other.jsonl"
    env_file.write_text("{}\n")
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(env_file))
    assert [p.name for p in _transcripts(home)] == ["other.jsonl", *TRANSCRIPT_NAMES]
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(proj / TRANSCRIPT_NAMES[0]))
    assert [p.name for p in _transcripts(home)] == list(TRANSCRIPT_NAMES)
    monkeypatch.delenv("TBOT_TRANSCRIPT")
    (proj / TRANSCRIPT_NAMES[1]).unlink()
    assert [p.name for p in _transcripts(home)] == [TRANSCRIPT_NAMES[0]]


def test_the_transcript_check_held_one_time_for_every_entry():
    """Every entry has its own time in ``STAMPS`` and no stamp is left over, and the time is the one the entry's own reason
    gives for his words (``HH:MM:SS ET``): a new entry cannot be checked against another entry's time."""
    assert set(STAMPS) == set(cfg.OPERATOR_SET_ROWS), (sorted(STAMPS), sorted(cfg.OPERATOR_SET_ROWS))
    assert len(set(STAMPS.values())) == len(STAMPS), "two entries share a time: that is the mistake this test names"
    for key, (_value, reason) in cfg.OPERATOR_SET_ROWS.items():
        clock = STAMPS[key].split()[1]
        assert f"{clock} ET" in reason, f"{key}: the reason does not give the time of his words, {clock} ET"


# ----------------------------------------------------------------- the second row: the profit floor's level (E2, 25 Nov 2026)
def test_a_bare_apply_deleted_the_floor_level_row(capsys):
    """A bare ``config_sync --apply`` deleted every row that differs from the built-in value and is on no list. The floor's
    level 0.05 is the operator's own row of 25 Nov 2026 (the built-in level is 0.0): it must stand."""
    code, out, mirror = _main(["--apply"], {FLOOR_KEY: 0.05}, capsys)
    assert mirror.deleted == [], f"a bare --apply deleted the operator's floor level: {out}"
    assert code == 0, out
    assert FLOOR_KEY in out, "the tool did not say that the row stands"


def test_a_bare_apply_cleared_one_of_the_two_operator_rows(capsys):
    """Both rows stand together; another stale row is still cleared; the tool names both as left on purpose."""
    code, out, mirror = _main(["--apply"], {**BOTH, "capital": 5000.0}, capsys)
    assert mirror.deleted == ["capital"], out
    assert code == 0, out
    tail = out.split("not cleared, on purpose", 1)[1]
    assert KEY in tail and FLOOR_KEY in tail, out


def test_naming_the_floor_level_row_still_cleared_it(capsys):
    """Naming a key is the operator going back on purpose: only that key goes, the stop row stays."""
    code, out, mirror = _main(["--apply", FLOOR_KEY], BOTH, capsys)
    assert mirror.deleted == [FLOOR_KEY], out
    assert code == 0, out


def test_the_sync_tool_printed_a_remedy_that_deletes_the_floor_level_row(capsys):
    code, out, mirror = _main([], {FLOOR_KEY: 0.05}, capsys)
    assert code == 0, out
    assert mirror.deleted == []
    for phrase in BREAKING_PHRASES:
        assert phrase not in out, f"the dry run still says {phrase!r}: {out}"
    assert "except the operator's own settings, which stand: long_term_profit_floor_level" in out, out
    assert "documented rollback rows" not in out, "the operator's row is not a documented rollback row"


def test_the_log_printed_a_remedy_that_deletes_the_floor_level_row():
    base = load_config({})
    rows = {FLOOR_KEY: 0.05}
    kept = standing_rollback_rows(base, rows)
    assert FLOOR_KEY in kept
    (line,) = describe(drift(base, rows), deliberate=kept)
    for phrase in BREAKING_PHRASES:
        assert phrase not in line, f"the line still says {phrase!r}: {line}"
    assert line.startswith(f"{FLOOR_KEY}: the settings table says 0.05"), "the page's routine-line filter reads this phrase"
    assert "built-in configuration says 0.0" in line
    assert "Nothing to clear" in line
    assert f"--set {FLOOR_KEY}=0.0" in line, "the way back on purpose is --set"
    reason = cfg.OPERATOR_SET_ROWS[FLOOR_KEY][1]
    assert reason in line, "the dated reason never reached the line"
    assert "make sure you're 100% sure." in line and "14:19:41 ET" in line, "his words and their time must be in the line"


def test_the_floor_level_row_was_warned_about_on_every_read(caplog, tmp_path):
    """Without the entry the settings read warned about the row at every refresh (the 267 lines a day of the stop row), each
    telling the reader to delete it. Five reads now give one INFO line and no WARNING for the key, and the row still wins."""
    with caplog.at_level(logging.DEBUG):
        for _ in range(5):
            merged = _overlay({FLOOR_KEY: 0.05}, tmp_path)
    assert merged[FLOOR_KEY] == 0.05, "the row still wins: the list changes what is said, not what runs"
    info = [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{FLOOR_KEY}:")]
    assert len(info) == 1, info
    assert not [ln for ln in _lines(caplog, logging.WARNING) if FLOOR_KEY in ln], _lines(caplog, logging.WARNING)


@pytest.mark.parametrize("value", [0.04, 0.0500001, 0.06, 0.049999])
def test_the_floor_level_row_at_another_value_was_also_protected(value, caplog, tmp_path, capsys):
    """The list keeps a row at EXACTLY the listed value. The same key at another value is a new decision nobody has listed:
    warned about as before, deleted by a bare --apply as before, and named once at INFO as a stale list."""
    base = load_config({})
    rows = {FLOOR_KEY: value}
    assert FLOOR_KEY not in standing_rollback_rows(base, rows)
    (line,) = describe(drift(base, rows), deliberate=standing_rollback_rows(base, rows))
    assert "Clear it with" in line
    with caplog.at_level(logging.DEBUG):
        _overlay(rows, tmp_path)
    assert len([ln for ln in _lines(caplog, logging.WARNING) if ln.startswith(f"{FLOOR_KEY}:")]) == 1
    notes = [ln for ln in _lines(caplog, logging.INFO) if "OPERATOR_SET_ROWS" in ln]
    assert len(notes) == 1 and FLOOR_KEY in notes[0] and repr(value) in notes[0], notes
    code, _out, mirror = _main(["--apply"], rows, capsys)
    assert mirror.deleted == [FLOOR_KEY] and code == 0, "a row at another value is cleared by a bare --apply, as before"


@pytest.mark.parametrize("value", [
    pytest.param("0.05", id="text-0.05"), pytest.param(5, id="int-5"), pytest.param(True, id="bool-true"),
    pytest.param([0.05], id="list"), pytest.param(None, id="none"), pytest.param("5%", id="text-5-percent")])
def test_a_floor_level_of_another_type_was_kept_as_the_operators(value):
    """Same type and equal: a text, an int, a bool or a list is not the operator's 0.05."""
    assert cfg.operator_set_rows({FLOOR_KEY: value}) == {}
    assert FLOOR_KEY not in standing_rollback_rows(load_config({}), {FLOOR_KEY: value})


def test_a_set_of_the_floor_level_to_another_value_said_nothing(capsys):
    """``--set long_term_profit_floor_level=0.04`` moves the row off the list: the tool says to edit the list in the same change.
    ``--set`` of the listed value says neither that nor "a bare --apply deletes" (the row is kept)."""
    code, out, _pg = _run(capsys, "--set", f"{FLOOR_KEY}=0.04", "--dry-run")
    assert code == 0, out
    assert "OPERATOR_SET_ROWS" in out and "update OPERATOR_SET_ROWS in tbot.config" in out, out
    code, out, _pg = _run(capsys, "--set", f"{FLOOR_KEY}=0.05", "--dry-run")
    assert code == 0, out
    assert "OPERATOR_SET_ROWS" not in out, out
    assert "a bare --apply deletes the row for" not in out, "the listed value is kept by a bare --apply"


def test_the_floor_level_reason_misquoted_him_or_named_no_way_back():
    """The reason holds his words of 25 Nov 2026 at 14:19:41 ET, the reading (his yes to this one row; the bot's three replies are
    named by their times and are NOT quoted: the transcript check reads every quotation as his), the evidence pointer and the way
    back; and it names no clock time of the row's own write (the row is written after the merge, so that time is not known when the
    list is edited): the only clock times are his message and the bot's three replies."""
    value, reason = cfg.OPERATOR_SET_ROWS[FLOOR_KEY]
    assert value == 0.05 and type(value) is float
    assert "Wed 25 Nov 2026" in reason and "14:19:41 ET" in reason
    assert ("Okay, can you add to the evening build? And can you start working on it? So just like before you start, "
            "you have to do research, make sure you're 100% sure.") in reason
    assert "read as his yes to this one row" in reason and "a reading and not his sentence about the key" in reason
    assert "research brief" in reason and "section 3" in reason
    assert "set it back" in reason and "0.0" in reason
    assert set(re.findall(r"\b\d\d:\d\d:\d\d ET\b", reason)) == {"14:19:41 ET", "14:13:05 ET", "14:14:33 ET", "14:21:45 ET"}, (
        "his message and the bot's three replies are the only clock times: no time of the row's own write")
    assert reason.count('"') == 2, "one quotation only: the transcript check reads every quoted passage at one time"


def test_the_floor_level_reading_named_the_wrong_reply():
    """Review S1 of E2 (25 Nov 2026). The reading said that "the reply before it" said the +5% level needs his yes. The reply right
    before his 14:19:41 ET message is the one of 14:14:33 ET about a dip right after a buy ("nothing is built or changed for this").
    The reply that said the level changes paper trading and needs his yes is the one of 14:13:05 ET, two replies earlier, and his
    message also asks for the dip research (E1) to be added: the bot said at 14:21:45 ET that it read his Okay as the yes for this
    row and that one no from him drops it before the merge. The reading names those three replies by their times and keeps the bot's
    words the bot's: no quotation mark holds a sentence of the bot's, and it never calls them his."""
    _value, reason = cfg.OPERATOR_SET_ROWS[FLOOR_KEY]
    assert "reply before it" not in reason, "the permanent text names a reply that did not say it"
    assert "the bot's reply of 14:13:05 ET said that the +5% level changes paper trading and needs his yes" in reason, reason
    assert "a second reply, 14:14:33 ET, about a dip right after a buy" in reason, reason
    assert "also asks to add that dip research" in reason, reason
    assert "the bot said at 14:21:45 ET that it read his Okay as the yes for this row" in reason, reason
    assert "one no from him drops it before the merge" in reason, reason
    quoted = re.findall(r'"([^"]+)"', reason)
    assert len(quoted) == 1 and quoted[0].startswith("Okay, can you add to the evening build?"), (
        f"a quotation that is not his: {quoted}")


def test_the_describe_line_promised_a_learning_window_for_a_key_that_bumps_none():
    """``--set`` of a strategy's TUNED key bumps its parameter version, so its line may say that the change also starts a new
    learning window (the stop). The floor's level is not a tuned key: ``--set`` bumps no version, so the line must not promise
    a window; it says that none starts, so a reader of ``long_term`` outcomes knows no cut is made at the change."""
    from tbot.learning.tier_promotion import STRATEGY_OF_TUNABLE_KEY

    base = load_config({})
    assert KEY in STRATEGY_OF_TUNABLE_KEY and FLOOR_KEY not in STRATEGY_OF_TUNABLE_KEY, "the premise"
    (stop,) = describe(drift(base, {KEY: STOP}), deliberate=standing_rollback_rows(base, {KEY: STOP}))
    assert "also starts a new learning window" in stop, stop
    (floor,) = describe(drift(base, {FLOOR_KEY: 0.05}), deliberate=standing_rollback_rows(base, {FLOOR_KEY: 0.05}))
    assert "also starts a new learning window" not in floor, floor
    assert "bumps no parameter version" in floor and "starts no new learning window" in floor, floor


def test_the_list_named_one_row_where_it_holds_two():
    """(G-W, 6 Dec 2026: three rows now: the per-contract cap of $700 joined; the name says two for history.) The list holds the stop,
    the floor's level and the per-contract cap, and nothing else; the support module's seed rows hold both."""
    assert set(cfg.OPERATOR_SET_ROWS) == {KEY, FLOOR_KEY, COST_KEY}
    from tests import _rule_loop_support as support

    assert support.trial_rows() == {KEY: STOP, FLOOR_KEY: 0.05}, "the cap is left out until the seeds are re-based (SEED_ROWS_NOT_APPLIED)"
    assert support.live_seed_rows()[FLOOR_KEY] == 0.05
    assert COST_KEY not in support.live_seed_rows(), "the seeds are held against the cap only after they are re-based (see SEED_ROWS_NOT_APPLIED)"


# ----------------------------------------------------------------- the third row: the per-contract cap (G-W, 6 Dec 2026)
def test_a_bare_apply_deleted_the_per_contract_cap_row(capsys):
    """The cap of $700 is the operator's own row of 6 Dec 2026 (the built-in cap is $1,000): a bare --apply must leave it."""
    code, out, mirror = _main(["--apply"], {COST_KEY: COST}, capsys)
    assert mirror.deleted == [], f"a bare --apply deleted the operator's per-contract cap: {out}"
    assert code == 0, out
    assert COST_KEY in out


def test_the_per_contract_cap_row_at_the_rollback_value_was_taken_for_the_operators():
    """The same key is a LONG_TERM_ROLLBACK row at 10.0. Each list judges the row by its exact value: 700 is the operator's and not
    the rollback; 10.0 is the rollback and not the operator's."""
    base = load_config({})
    assert cfg.operator_set_rows({COST_KEY: COST}) == {COST_KEY: cfg.OPERATOR_SET_ROWS[COST_KEY][1]}
    assert cfg.operator_set_rows({COST_KEY: 10.0}) == {}
    assert COST_KEY in standing_rollback_rows(base, {COST_KEY: COST}), "kept: the operator's row"
    assert COST_KEY in standing_rollback_rows(base, {COST_KEY: 10.0}), "kept: the documented rollback"
    assert COST_KEY not in standing_rollback_rows(base, {COST_KEY: 650.0}), "any other value is a stale row"


def test_the_per_contract_cap_reason_quotes_his_option_and_gives_the_way_back():
    value, reason = cfg.OPERATOR_SET_ROWS[COST_KEY]
    assert value == COST and type(value) is float
    assert "Sun 6 Dec 2026" in reason and "20:26:33 ET" in reason
    assert '"Cap at $700 a contract (Recommended)"' in reason
    assert reason.count('"') == 2, "one quotation: the transcript check reads every quoted passage at one time"
    assert "$776" in reason and "R15" in reason
    assert f"--set {COST_KEY}=1000" in reason, "the way back is a --set to the built-in cap"
    assert "review" in reason.lower() and "11 Dec 2026" in reason, "the review date"
    assert "reading" in reason and "not his sentence about the key" in reason


def test_a_set_of_the_per_contract_cap_to_another_value_said_nothing(capsys):
    code, out, _pg = _run(capsys, "--set", f"{COST_KEY}=650", "--dry-run")
    assert code == 0, out
    assert "update OPERATOR_SET_ROWS in tbot.config" in out, out
    code, out, _pg = _run(capsys, "--set", f"{COST_KEY}=700", "--dry-run")
    assert code == 0, out
    assert "update OPERATOR_SET_ROWS" not in out, out


def test_the_seed_files_held_the_old_cap_while_the_operator_row_said_700():
    """G-W (6 Dec 2026), a known conflict, said so in a test. The ten long_term seeds hold ``instrument.cost_cap`` 1000; the live row is 700.
    The validator would refuse the control under the live row (``long_term_max_cost_per_contract`` is not in the strategy's blocks as 1000).
    The exemption is ONE key, and this test fails the day the seeds are re-based (so the exemption must go with it)."""
    import json

    from tests import _rule_loop_support as support

    assert {COST_KEY} == support.SEED_ROWS_NOT_APPLIED
    caps = {p.name: json.loads(p.read_text())["instrument"]["cost_cap"] for p in sorted((ROOT / "rules" / "seed").glob("long_term@*.json"))}
    assert caps and set(caps.values()) == {1000.0}, caps
    assert cfg.OPERATOR_SET_ROWS[COST_KEY][0] == COST
