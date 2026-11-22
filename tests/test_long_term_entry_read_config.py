"""LONG-TERM-ENTRY-READ (wave 3, plan row 16), the dial: ``long_term_entry_read_mode`` at every door a prod host
could use, its rollback row, its boot line and its wiring.

``long_term_entry_read_mode`` is ``off``, ``shadow``, ``read`` or ``read_resend`` (paper default ``read_resend``:
the operator's "yes" to row 16 and to lines 58 and 59 of the answered table). It is a NEW key. A prod profile, or
any real-money venue's credentials, runs ``off`` whatever a row or a line says; an unreadable value reads ``off``,
never the nearest mode. The way BACK is ``off``; ``read`` (the re-send off alone) and ``shadow`` are step-downs.
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

import tbot.app as app_module
from tbot.app import _build_entry_reader
from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    LONG_TERM_ENTRY_READ_MODES,
    LONG_TERM_ENTRY_READ_PINNED,
    LONG_TERM_ENTRY_READ_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_entry_boot import report_long_term_entry_read
from tbot.risk.exits import ExitRules
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import FORMATS, validate_overlay
from tests.test_config_sync import _Rows, _Table

PROD = {"TBOT_PROFILE": "prod"}
KEY = "long_term_entry_read_mode"


def test_the_default_is_read_resend_and_all_four_modes_are_legal_rows():
    assert LONG_TERM_ENTRY_READ_MODES == ("off", "shadow", "read", "read_resend")
    assert DEFAULTS[KEY] == "read_resend"
    assert f"TBOT_{KEY.upper()}" in ENV_OVERRIDES
    for good in LONG_TERM_ENTRY_READ_MODES:
        assert validate_overlay({KEY: good}, DEFAULTS)[0] == {KEY: good}
    for bad in ("Read", "READ", "read ", "resend", "on", "true", "", None, True, 1, ["read"]):
        accepted, complaints = validate_overlay({KEY: bad}, DEFAULTS)
        assert accepted == {} and complaints, bad
    assert FORMATS[KEY][0]("read") is True and FORMATS[KEY][0]("OFF") is False


def test_an_unreadable_entry_read_mode_was_read_as_the_nearest_mode(caplog):
    """A value the operator typed that this build cannot honour must not quietly become ``read_resend`` (the
    shipped default) or ``read`` (the next word over): it reads ``off`` at ERROR."""
    for bad in ("readresend", "on", "resend", "true", "1", "yes", "enable"):
        caplog.clear()
        with caplog.at_level(logging.ERROR):
            cfg = load_config({"TBOT_LONG_TERM_ENTRY_READ_MODE": bad})
        assert cfg[KEY] == "off", f"{bad!r} was read as {cfg[KEY]!r}"
        assert any(KEY in r.getMessage() or "LONG_TERM_ENTRY_READ_MODE" in r.getMessage()
                   for r in caplog.records if r.levelno >= logging.ERROR), bad
    assert load_config({"TBOT_LONG_TERM_ENTRY_READ_MODE": " Read "})[KEY] == "read"
    assert load_config({"TBOT_LONG_TERM_ENTRY_READ_MODE": "OFF"})[KEY] == "off"
    assert load_config({"TBOT_LONG_TERM_ENTRY_READ_MODE": "shadow"})[KEY] == "shadow"
    assert load_config({})[KEY] == "read_resend"


@pytest.mark.parametrize("asked", ["read_resend", "read", "shadow", "Read", "READ_RESEND", "Off", "OFF", " off",
                                    True, 1, None, "resend"])
def test_the_entry_read_ran_on_a_prod_profile(asked):
    """Every door a prod host could use pins ``off``: the environment, ``enforce_profile`` called again after
    the settings table, a settings row through ``apply_overlay``, and a real-money venue's credentials, which
    force prod whatever ``TBOT_PROFILE`` says."""
    assert load_config(PROD)[KEY] == "off"
    assert load_config({**PROD, "TBOT_LONG_TERM_ENTRY_READ_MODE": "read_resend"})[KEY] == "off"
    assert enforce_profile({**DEFAULTS, KEY: asked}, PROD)[KEY] == "off"
    assert apply_overlay(load_config(PROD), {KEY: "read_resend"}, env=PROD)[KEY] == "off"
    assert load_config({"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "U1234567",
                        "TBOT_LONG_TERM_ENTRY_READ_MODE": "read_resend"})[KEY] == "off"
    assert load_config({"HOOD_USERNAME": "x"})[KEY] == "off"
    assert LONG_TERM_ENTRY_READ_PINNED == {KEY: "off"}
    # and a paper host that holds `read_resend` in its config is not clamped:
    assert enforce_profile({**DEFAULTS, KEY: "read_resend"}, {})[KEY] == "read_resend"


def test_the_entry_read_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default is ``read_resend``, so the documented way back is a ROW at ``off``: a bare
    ``config_sync --apply`` deletes every disagreeing row, which re-seeds ``read_resend`` under the operator's
    rollback. ``read`` (the re-send off alone) and ``shadow`` are deliberate rows too; a row AT the default is
    not a rollback and is not kept."""
    config = load_config(env={})
    assert LONG_TERM_ENTRY_READ_ROLLBACK == {KEY: "off"}
    for kept in ("off", "read", "shadow"):
        rows = {KEY: kept}
        assert standing_rollback_rows(config, rows) == {KEY}, kept
        mirror = _Rows(dict(rows))
        code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
        text = capsys.readouterr().out
        assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
        assert "kept on purpose" in text and "Clear it with" not in text, text
    for other in ("read_resend", "Off", "OFF", 0, False, None, "on"):
        assert standing_rollback_rows(config, {KEY: other}) == frozenset(), other


def test_the_way_back_is_off_and_not_the_default():
    """The page's own guard wants a documented way back that is not the value the mode already has."""
    assert LONG_TERM_ENTRY_READ_ROLLBACK[KEY] == "off" != DEFAULTS[KEY]
    assert LONG_TERM_ENTRY_READ_MODES[0] == "off", "the page test uses the first legal value as its probe"


# ============================================================ the boot line
def test_the_boot_line_named_the_value_the_source_the_cost_and_the_way_back(caplog):
    env = {"TBOT_LONG_TERM_ENTRY_READ_MODE": "read"}
    built_in = dict(load_config(env))
    with caplog.at_level(logging.INFO):
        lines = report_long_term_entry_read(dict(built_in), built_in, {}, env, reader_built=True)
    (line,) = lines
    assert line.startswith("long_term: entry read ON, read."), line
    assert f"{KEY}='read' [environment]" in line
    assert "fresh" in line and "every risk rule judges that price again" in line
    assert "NOT a measured edge" in line and "one option-snapshot request per allowed entry candidate" in line
    assert f"set {KEY} to off and restart" in line and f"TBOT_{KEY.upper()}=off" in line
    assert "A cancelled entry is not sent again in the same cycle" in line
    default = dict(load_config({}))
    (line,) = report_long_term_entry_read(default, default, {}, {}, reader_built=True)
    assert line.startswith("long_term: entry read ON, read_resend.") and f"{KEY}='read_resend' [default]" in line
    assert "ONCE more" in line and "will often be refused" in line and "6 s left" in line
    (line,) = report_long_term_entry_read({**default, KEY: "shadow"}, default, {KEY: "shadow"}, {},
                                          reader_built=True)
    assert "RECORDED" in line and "decides nothing" not in line and "nothing is decided on the read" in line


def test_the_boot_line_said_a_prod_pin_was_obeyed_and_an_unwired_reader_was_an_error(caplog):
    prod = dict(load_config(PROD))
    built_in = {**prod, KEY: "read_resend"}
    (line,) = report_long_term_entry_read(prod, built_in, {}, PROD, reader_built=False)
    assert line.startswith("long_term: entry read OFF.") and "prod profile keeps it off" in line, line
    assert f"{KEY}='off' [default" in line or f"{KEY}='off' [" in line
    paper = dict(load_config({}))
    with caplog.at_level(logging.ERROR):
        lines = report_long_term_entry_read(paper, paper, {}, {}, reader_built=False)
    assert len(lines) == 2 and "holds no in-cycle reader" in lines[1]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)
    asked = dict(paper)
    (line,) = report_long_term_entry_read({**asked, KEY: "off"}, {**asked, KEY: "read_resend"},
                                          {KEY: "read_resend"}, {}, reader_built=None)
    assert "asked 'read_resend', pinned to 'off'" in line, line


# ============================================================ the wiring: when a reader exists
class _Limiter:
    def remaining(self, now):
        return 5

    def record(self, now):
        return None


def _builder():
    return SimpleNamespace(_snapshot_limiter=_Limiter())


def _quotes():
    """The shared Webull reader as the entry reader needs it: its own two calls. The held ones raise, so a reader
    built over them is caught (review S2 of 22 Nov 2026: the entry read has its own path on the shared reader)."""

    def held_snapshot(symbols):
        raise AssertionError("the entry reader used the held read's request")

    def held_hold_reason():
        raise AssertionError("the entry reader used the held read's gate")

    return SimpleNamespace(entry_snapshot=lambda symbols: {}, entry_hold_reason=lambda: None,
                           held_snapshot=held_snapshot, held_hold_reason=held_hold_reason)


def test_an_entry_reader_was_built_where_the_read_must_not_run():
    rules = ExitRules()
    paper = {**load_config({}), KEY: "read_resend"}
    for mode in ("shadow", "read", "read_resend"):
        assert _build_entry_reader({**paper, KEY: mode}, _builder(), _quotes(), rules,
                                   read_only=False) is not None, mode
    for why, cfg, builder, quotes, read_only in (
            ("mode off", {**paper, KEY: "off"}, _builder(), _quotes(), False),
            ("an unreadable mode", {**paper, KEY: "Read"}, _builder(), _quotes(), False),
            ("a prod profile", {**paper, "profile": "prod"}, _builder(), _quotes(), False),
            ("no profile", {k: v for k, v in paper.items() if k != "profile"}, _builder(), _quotes(), False),
            ("a reporting process", paper, _builder(), _quotes(), True),
            ("no chain builder", paper, None, _quotes(), False),
            ("no Webull reader", paper, _builder(), None, False),
            ("a reader with no entry read", paper, _builder(), SimpleNamespace(), False),
            ("an older reader with the held read only", paper, _builder(),
             SimpleNamespace(held_snapshot=lambda symbols: {}, held_hold_reason=lambda: None), False),
            ("a builder with no window", paper, SimpleNamespace(), _quotes(), False)):
        assert _build_entry_reader(cfg, builder, quotes, rules, read_only=read_only) is None, why


def test_the_entry_reader_asked_the_entry_path_and_never_the_held_one():
    """The reader built by ``app`` hands the entry calls to ``HeldReader``: a read goes through ``entry_snapshot`` and
    is gated by ``entry_hold_reason``, and the held ones (which raise in this fixture) are never touched."""
    sent, gated = [], []
    quotes = SimpleNamespace(entry_snapshot=lambda symbols: sent.append(list(symbols)) or {},
                             entry_hold_reason=lambda: gated.append(1),
                             held_snapshot=_quotes().held_snapshot, held_hold_reason=_quotes().held_hold_reason)
    reader = _build_entry_reader({**load_config({}), KEY: "read"}, _builder(), quotes, ExitRules(), read_only=False)
    got = reader(["TSLA261218C00450000"])
    assert gated == [1] and sent == [["TSLA261218C00450000"]] and got.requests == 1


def test_the_entry_reader_does_not_depend_on_the_held_read_mode():
    """A host that rolled the EXIT read back to ``off`` still prices its entries off a read."""
    cfg = {**load_config({}), KEY: "read_resend", "held_read_mode": "off"}
    assert _build_entry_reader(cfg, _builder(), _quotes(), ExitRules(), read_only=False) is not None


def test_the_entry_reader_was_given_the_exits_own_age_bound_and_the_shared_window():
    rules, builder = ExitRules(), _builder()
    reader = _build_entry_reader({**load_config({}), KEY: "read"}, builder, _quotes(), rules, read_only=False)
    assert reader._max_age_s == rules.trail_max_quote_age_s == 30.0
    assert reader._limiter is builder._snapshot_limiter, "a second limiter would be a second window"


def test_the_entry_reader_was_built_and_never_handed_to_the_engine():
    """A component that is built, tested and never called is not a feature: ``build`` makes the reader and hands
    it to the one ``Engine(...)`` it constructs, with the source name the read is allowed for, and reports it."""
    tree = ast.parse(Path(app_module.__file__).read_text())
    build = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "build")
    assigned = [n for n in ast.walk(build) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "entry_reader" for t in n.targets)
                and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", None) == "_build_entry_reader"]
    assert assigned, "build never makes `entry_reader` from `_build_entry_reader`"
    engines = [n for n in ast.walk(build) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Engine"]
    assert len(engines) == 1
    keywords = {k.arg: k.value for k in engines[0].keywords}
    assert isinstance(keywords.get("entry_reads"), ast.Name) and keywords["entry_reads"].id == "entry_reader"
    assert isinstance(keywords.get("entry_read_book_source"), ast.Name) \
        and keywords["entry_read_book_source"].id == "WEBULL_CHAIN_SOURCE_NAME"
    reports = [n for n in ast.walk(build) if isinstance(n, ast.Call)
               and getattr(n.func, "id", None) == "report_long_term_entry_read"]
    assert reports, "the boot never says what the entry read does"


def test_the_refusal_code_of_the_entry_read_fault_is_a_stage_error_and_never_a_stuck_exit():
    from tbot.app import _refusal_code

    assert _refusal_code("ENTRY READ FAILED: TSLA260925C00450000: the reader raised RuntimeError") == "STAGE_ERROR"
    # the page's stuck-exit stems (web/static/index.html STUCK_EXIT_FINDINGS) match `stem + ":"` at the START
    for stem in ("EXIT NOT FILLING", "EXIT NOT SENT", "HELD READ FAILED", "HELD READ"):
        assert not "ENTRY READ FAILED: x".startswith(stem + ":")
