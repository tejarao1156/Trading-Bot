"""HELD-WATCH-ACT (17 Nov 2026), the dial: ``held_read_mode`` at every door a prod host could use.

``held_read_mode`` is ``off``, ``shadow`` or ``act`` (paper default ``act``: a reading of his
yes to L2, not his words about it). It is a NEW key beside ``held_watch_mode`` on purpose: a settings row seeded
at that key's old default ``publish`` would outrank a changed default, and a key nobody has seen has
no stale row to hold it off. A prod profile, or any real-money venue's credentials, runs ``off``
whatever a row or a line says, and an unreadable value is read as ``off`` -- never the nearest mode.
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from tbot.app import HELD_READ_KEYS, _build_held_reader, _report_held_read
from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    HELD_READ_MODES,
    HELD_READ_PINNED,
    HELD_READ_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.risk.exits import ExitRules
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import FORMATS, validate_overlay
from tests.test_config_sync import _Rows, _Table

PROD = {"TBOT_PROFILE": "prod"}
KEY = "held_read_mode"


def test_the_default_is_act_and_all_three_modes_are_legal_rows():
    assert HELD_READ_MODES == ("off", "shadow", "act")
    assert DEFAULTS[KEY] == "act"
    assert f"TBOT_{KEY.upper()}" in ENV_OVERRIDES and HELD_READ_KEYS == (KEY,)
    for good in HELD_READ_MODES:
        assert validate_overlay({KEY: good}, DEFAULTS)[0] == {KEY: good}
    for bad in ("Act", "ACT", "publish", "on", "true", "", None, True, 1, ["act"]):
        accepted, complaints = validate_overlay({KEY: bad}, DEFAULTS)
        assert accepted == {} and complaints, bad
    assert FORMATS[KEY][0]("act") is True and FORMATS[KEY][0]("Act") is False


def test_an_unreadable_held_read_mode_was_read_as_the_nearest_mode(caplog):
    """A value the operator typed that this build cannot honour must not quietly become ``act``
    (the shipped default) or ``shadow`` (the next word over): it reads ``off`` at ERROR."""
    for bad in ("actt", "on", "publish", "true", "1", "yes", "enable"):
        caplog.clear()
        with caplog.at_level(logging.ERROR):
            cfg = load_config({"TBOT_HELD_READ_MODE": bad})
        assert cfg[KEY] == "off", f"{bad!r} was read as {cfg[KEY]!r}"
        assert any("held_read_mode" in r.getMessage() or "HELD_READ_MODE" in r.getMessage()
                   for r in caplog.records if r.levelno >= logging.ERROR), bad
    assert load_config({"TBOT_HELD_READ_MODE": " Shadow "})[KEY] == "shadow"
    assert load_config({"TBOT_HELD_READ_MODE": "OFF"})[KEY] == "off"
    assert load_config({"TBOT_HELD_READ_MODE": "act"})[KEY] == "act"
    assert load_config({})[KEY] == "act"


@pytest.mark.parametrize("asked", ["act", "shadow", "Act", "ACT", "Off", "OFF", " off", True, 1, None,
                                    "publish"])
def test_held_read_ran_on_a_prod_profile(asked):
    """Every door a prod host could use pins ``off``: the environment, ``enforce_profile`` called
    again after the settings table, a settings row through ``apply_overlay``, and a real-money
    venue's credentials, which force prod whatever ``TBOT_PROFILE`` says."""
    assert load_config(PROD)[KEY] == "off"
    assert load_config({**PROD, "TBOT_HELD_READ_MODE": "act"})[KEY] == "off"
    assert enforce_profile({**DEFAULTS, KEY: asked}, PROD)[KEY] == "off"
    assert apply_overlay(load_config(PROD), {KEY: "act"}, env=PROD)[KEY] == "off"
    assert load_config({"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "U1234567",
                        "TBOT_HELD_READ_MODE": "act"})[KEY] == "off"
    assert load_config({"HOOD_USERNAME": "x"})[KEY] == "off"
    assert HELD_READ_PINNED == {KEY: "off"}
    # and a paper host that holds `act` in its config is not clamped:
    assert enforce_profile({**DEFAULTS, KEY: "act"}, {})[KEY] == "act"


def test_the_held_read_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default is ``act``, so the documented way back is a ROW at ``off`` -- and a
    bare ``config_sync --apply`` deletes every disagreeing row, which re-seeds ``act`` under the
    operator's rollback (QUICK-PROFIT-2 F9, in a new key). A ``shadow`` row is deliberate too."""
    config = load_config(env={})
    assert HELD_READ_ROLLBACK == {KEY: "off"}
    for kept in ("off", "shadow"):
        rows = {KEY: kept}
        assert standing_rollback_rows(config, rows) == {KEY}, kept
        mirror = _Rows(dict(rows))
        code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
        text = capsys.readouterr().out
        assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
        assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is not kept on purpose (and `Off` is not `off`)
    for other in ("act", "Off", "OFF", 0, False, None):
        assert standing_rollback_rows(config, {KEY: other}) == frozenset(), other


def test_the_boot_line_named_the_value_and_the_source_of_the_mode(caplog):
    env = {"TBOT_HELD_READ_MODE": "shadow"}
    built_in = dict(load_config(env))
    config = dict(built_in)
    reader = SimpleNamespace()
    with caplog.at_level(logging.INFO, logger="tbot"):
        line = _report_held_read(config, built_in, {}, env, reader,
                                 builder_present=True, read_only=False)
    assert line.startswith("held read: ON, shadow."), line
    assert "held_read_mode='shadow' [environment]" in line
    assert "decides nothing" in line and "Rollback: set held_read_mode to off" in line

    default = dict(load_config({}))
    line = _report_held_read(default, default, {}, {}, reader,
                             builder_present=True, read_only=False)
    assert line.startswith("held read: ON, act."), line
    assert "held_read_mode='act' [default]" in line
    assert "may SELL a held long_term lot's stop or target" in line
    assert "ONE batched read" in line and "30s" in line and "2s ahead" in line
    assert "No other strategy's lot is read" in line and "NOT a measured edge" in line
    # N16 (19 Nov 2026): the one exception, a lot with a pending Sell request while the fast lane is on
    assert "except a lot with a pending Sell request" in line and "manual_close_fast_lane" in line
    from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S
    assert f"({SNAPSHOT_REQUESTS_PER_60S} a minute since R4)" in line and "60-per-60s" not in line
    assert "same exit decision and the same order path" in line


def test_the_boot_line_said_a_prod_pin_was_obeyed_and_why_the_read_was_not_running(caplog):
    prod = dict(load_config(PROD))
    built_in = {**prod, KEY: "act"}                    # what the row or default asked
    line = _report_held_read(prod, built_in, {}, PROD, None, builder_present=True,
                             read_only=False)
    assert line.startswith("held read: OFF (") and "prod profile" in line, line
    assert "asked 'act', held to 'off' by the prod profile" in line, line

    paper = dict(load_config({}))
    for kwargs, expect in (
            (dict(builder_present=False, read_only=False), "no Webull chain builder"),
            (dict(builder_present=True, read_only=True), "reporting process")):
        line = _report_held_read(paper, paper, {}, {}, None, **kwargs)
        assert expect in line, (expect, line)
    off = dict(load_config({"TBOT_HELD_READ_MODE": "off"}))
    assert "held_read_mode is off" in _report_held_read(
        off, off, {}, {"TBOT_HELD_READ_MODE": "off"}, None, builder_present=True,
        read_only=False)


# ============================================================ the wiring: when a reader exists
class _Limiter:
    def remaining(self, now):
        return 5

    def record(self, now):
        return None


def _builder():
    return SimpleNamespace(_snapshot_limiter=_Limiter())


def _quotes():
    return SimpleNamespace(held_snapshot=lambda symbols: {}, held_hold_reason=lambda: None)


def test_a_reader_was_built_where_the_read_must_not_run():
    rules = ExitRules()
    paper = {**load_config({}), KEY: "act"}
    assert _build_held_reader(paper, _builder(), _quotes(), rules, read_only=False) is not None
    assert _build_held_reader({**paper, KEY: "shadow"}, _builder(), _quotes(), rules,
                              read_only=False) is not None
    for why, cfg, builder, quotes, read_only in (
            ("mode off", {**paper, KEY: "off"}, _builder(), _quotes(), False),
            ("an unreadable mode", {**paper, KEY: "Act"}, _builder(), _quotes(), False),
            ("a prod profile", {**paper, "profile": "prod"}, _builder(), _quotes(), False),
            ("a reporting process", paper, _builder(), _quotes(), True),
            ("no chain builder", paper, None, _quotes(), False),
            ("no Webull reader", paper, _builder(), None, False),
            ("a reader with no exit read", paper, _builder(), SimpleNamespace(), False),
            ("a builder with no window", paper, SimpleNamespace(), _quotes(), False)):
        assert _build_held_reader(cfg, builder, quotes, rules, read_only=read_only) is None, why


def test_the_reader_was_given_the_exits_own_age_bound():
    """The read's freshness is the exits' own fresh-bid bound, never a number of its own."""
    rules = ExitRules()
    reader = _build_held_reader({**load_config({}), KEY: "act"}, _builder(), _quotes(), rules,
                                read_only=False)
    assert reader._max_age_s == rules.trail_max_quote_age_s == 30.0
    assert reader._limiter is not None


def test_the_reader_shared_the_builders_own_request_window():
    """Counted on the SAME limiter object the scan and the watch count on: a second limiter would
    be a second window, and the vendor has one."""
    builder = _builder()
    reader = _build_held_reader({**load_config({}), KEY: "act"}, builder, _quotes(),
                                ExitRules(), read_only=False)
    assert reader._limiter is builder._snapshot_limiter


def test_the_reader_was_built_and_never_handed_to_the_engine():
    """A component that is built, tested and never called is not a feature (CLAUDE.md working
    practice). Traced from the entry point: ``build`` makes the reader with ``_build_held_reader``
    and hands it to the one ``Engine(...)`` it constructs, as ``held_reads``; and ``build`` reports
    it at boot."""
    import tbot.app as app

    tree = ast.parse(Path(app.__file__).read_text())
    build = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "build")
    assigned = [n for n in ast.walk(build) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "held_reader" for t in n.targets)
                and isinstance(n.value, ast.Call)
                and getattr(n.value.func, "id", None) == "_build_held_reader"]
    assert assigned, "build never makes `held_reader` from `_build_held_reader`"
    engines = [n for n in ast.walk(build) if isinstance(n, ast.Call)
               and getattr(n.func, "id", None) == "Engine"]
    assert len(engines) == 1, "build constructs a different number of engines than it did"
    keywords = {k.arg: k.value for k in engines[0].keywords}
    assert isinstance(keywords.get("held_reads"), ast.Name) \
        and keywords["held_reads"].id == "held_reader", "the engine was never handed the reader"
    reports = [n for n in ast.walk(build) if isinstance(n, ast.Call)
               and getattr(n.func, "id", None) == "_report_held_read"]
    assert reports, "the boot never says whether the in-cycle read runs"


def test_a_chain_builder_that_hid_its_request_window_left_the_read_unwired(tmp_path):
    """The reader takes its window from the REAL chain builder at the one wiring site, by the
    name the builder gives it. A builder that stops carrying it turns the read OFF (an ERROR line,
    never a raise, never a second window) -- so this fails the build, rather than the read going
    quietly dark on the first live cycle that needed it."""
    from tbot.data.webull_chain import WebullChainBuilder

    builder = WebullChainBuilder(SimpleNamespace(), tmp_path, rate_ledger_dir=tmp_path)
    reader = _build_held_reader({**load_config({}), KEY: "act"}, builder, _quotes(),
                                ExitRules(), read_only=False)
    assert reader is not None, "the real chain builder no longer carries the window the read counts on"
    assert reader._limiter is builder._snapshot_limiter


def _entry() -> str:
    text = " ".join((Path(__file__).resolve().parents[1] / "CLAUDE.md").read_text().split())
    start = text.index("*Held-contract read at the exit stage, 2026-11-17 (HELD-WATCH-ACT)")
    end = text.find(" - **", start + 1)
    return text[start:] if end == -1 else text[start:end]


def test_the_entry_quoted_the_plan_file_s_row_and_not_the_chat_row_he_answered():
    """The operator answered a chat table (rows L1 to L10), not the plan file. The entry must quote
    the chat row, say the "Change B ... (D3)" wording is the plan file's, say his answer is one
    answer to a whole table read as yes to L2, and not say he asked for `act` by name."""
    entry = _entry()
    for words in (
        'The chat message he answered (17 Nov 2026, 22:49 ET) listed rows L1 to L10',
        'said "To move a row into a build, say yes to it."',
        "`| L2 | Stop and target act on the watcher's prices | The next night after R4, with your "
        "yes (my advice: yes) |`",
        '(The wording "Change B: ... (D3)" is the plan file\'s.)',
        'His answer, at 22:51 ET (22:50:57), was: "yes to all".',
        "that is one answer to a whole table, and it is read as yes to L2.",
        'his later "try getting this done by mng" (22:57 ET) is read as asking for that.',
        "That is a reading, not his words about L2.",
        "The quotations were checked against the session transcript on 18 Nov 2026.",
        "`act` is the shipped paper default (a reading of his yes to L2); the research brief advised "
        "one session in shadow first, which is not followed; set `held_read_mode` to `shadow` for "
        "one session of logging first.",
    ):
        assert words in entry, f"the entry no longer says: {words!r}"
    assert entry.count("Change B") == 1, "the plan file's wording is quoted as if it were his row"
    assert "asked for this behaviour by name" not in entry
    assert "the operator's choice" not in entry
    root = Path(__file__).resolve().parents[1]
    for rel in ("src/tbot/config.py", "docs/held-watch.md"):
        text = " ".join((root / rel).read_text().split())
        assert 'to the row "Change B' not in text, f"{rel} quotes the plan file's row as his"
        assert "L2" in text and "yes to all" in text, rel


def test_the_entry_said_the_event_flatten_and_the_max_hold_sell_off_a_read_too():
    entry = _entry()
    assert "EVENT_FLATTEN" in entry and "MAX_HOLD" in entry and "fresh_printed_bid" in entry
    assert "about one request a minute" in entry and "BLOCKING call of up to 5 s" in entry
    assert "76 to 97%" in entry
