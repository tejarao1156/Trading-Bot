"""MACD-RSI (18 Oct 2026): the configuration of the operator's reversal rule, on PAPER money.

The operator wrote, about options on TSLA: "just use macd rsi to buy a sell the options you can make
money out of it ... detect when flat and ignore", and "make existing stable and make sure macd adn
rsi works for tmw". What is built is a decision, not a finding: this repository's own study found
no edge (+0.58 bp at 30 minutes, t +0.25; a sell-on-reversal exit at -4.77 bp, t -1.68).

These tests hold the configuration side of it: every number has a bound at both doors, the strategy
is OFF on a prod profile at every door, the one row back is kept by the sync tool, the Switches page
says what each switch is, and every key has a reader somewhere in ``src``. Each is named after the
mistake it prevents and was proved red by reinstating that mistake.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import math
import os
import re
from pathlib import Path

import pytest

import tbot
from tbot.app import build
from tbot.config import (
    _CEILINGS,
    DEFAULTS,
    ENV_RANGES,
    MACD_RSI_PINNED,
    MACD_RSI_RANGES,
    MACD_RSI_ROLLBACK,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.shadow_learning.compute import macd_rsi as rule
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.test_quick_profit_fix_rollback import _Rows, _Table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}

SWITCHES = ("macd_rsi_enabled", "macd_rsi_indicator_exit_enabled")
# TIER-PROMOTION (5 Nov 2026): the strategy's own act/shadow mode, added to this prefix group
# the same way `macd_rsi_enabled` was -- a text key, not a number, so it is excluded from
# NUMERIC below exactly as the two SWITCHES booleans are.
MODES = ("macd_rsi_mode",)
# The record-only watcher's keys (MACD/RSI pages, docs/macd-rsi-pages.md) share the prefix and have
# their own tests (tests/test_macd_rsi_watch_config.py); this file covers the strategy's thirteen.
KEYS = sorted(k for k in DEFAULTS if k.startswith("macd_rsi_")
              and not k.startswith(("macd_rsi_watch_", "macd_rsi_spy_", "macd_rsi_qqq_")))
NUMERIC = sorted(k for k in KEYS if not isinstance(DEFAULTS[k], (bool, str)))
INTEGERS = ("macd_rsi_max_fires_per_day", "macd_rsi_min_dte")
"""The two whole-number keys: an environment line for one of them is an integer, or it is refused
loudly (``ConfigError``) like every other count in the configuration."""
RANGED = sorted(MACD_RSI_RANGES)
"""Every numeric key that has a range at BOTH doors (all but the fire count)."""


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads."""
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``. Without this every red and green below could be a statement about another tree."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


def test_the_keys_this_change_declared_are_the_ones_the_tests_below_cover():
    """A key added later with no row in these tests would be the mistake all over again."""
    assert sorted([
        "macd_rsi_adx_flat", "macd_rsi_cooloff_min", "macd_rsi_enabled",
        "macd_rsi_first_signal_min", "macd_rsi_indicator_exit_enabled", "macd_rsi_last_signal_min",
        "macd_rsi_max_fires_per_day", "macd_rsi_min_dte", "macd_rsi_mode", "macd_rsi_rsi_exit",
        "macd_rsi_rsi_high", "macd_rsi_rsi_low", "macd_rsi_take_profit_dollars"]) == KEYS, KEYS
    assert [k for k in KEYS if isinstance(DEFAULTS[k], bool)] == sorted(SWITCHES)
    assert all(DEFAULTS[k] is True for k in SWITCHES)
    assert [k for k in KEYS if isinstance(DEFAULTS[k], str)] == sorted(MODES)
    from tbot.config import PROPOSER_TIER_MODES
    assert DEFAULTS["macd_rsi_mode"] in PROPOSER_TIER_MODES
    for key in INTEGERS:
        assert type(DEFAULTS[key]) is int, key
    for key in NUMERIC:
        if key not in INTEGERS:
            assert type(DEFAULTS[key]) is float, key
    # FRIDAY-MODE (19 Oct 2026, "max 1 new trade per day") moved this to 1; the operator's 27 Oct
    # 2026 decision reverted it back to 10 ("try multiple different strategies at a time").
    assert DEFAULTS["macd_rsi_max_fires_per_day"] == 10 and DEFAULTS["macd_rsi_min_dte"] == 5


# ---------------------------------------------------------------------------------------------
# bounds, at both doors
# ---------------------------------------------------------------------------------------------
def test_a_bound_was_missing_for_a_macd_rsi_key():
    """Every numeric ``macd_rsi_*`` key has a range a settings row is held to, the SAME range an
    environment line is held to, and a default inside it. A key with none is obeyed as written: a
    row of ``macd_rsi_rsi_low`` 99 makes the CALL signal unreachable and says nothing."""
    for key in NUMERIC:
        assert key in BOUNDS, f"{key} has no settings-row bound"
        low, high = BOUNDS[key]
        assert low <= DEFAULTS[key] <= high, (key, DEFAULTS[key], BOUNDS[key])
    for key in RANGED:
        assert key in DEFAULTS and key in NUMERIC, f"{key} is ranged and is not a numeric key"
        assert BOUNDS[key] == MACD_RSI_RANGES[key] == ENV_RANGES[key], (
            f"{key}: the two doors were given different bounds")
    # the fire count is the one key outside MACD_RSI_RANGES, as the drive's is: a count in
    # `_CEILINGS` (a sign typo refuses rather than loosens), a row-door bound, no environment range
    count = "macd_rsi_max_fires_per_day"
    assert sorted(set(NUMERIC) - set(RANGED)) == [count]
    assert BOUNDS[count] == (1, 15)
    assert count not in ENV_RANGES and count in _CEILINGS
    assert "opening_drive_max_fires_per_day" in _CEILINGS and \
        "opening_drive_max_fires_per_day" not in ENV_RANGES, "the model this one follows changed"
    # the cool-off may be zero (none); a take-profit target of zero or less is not a target
    assert MACD_RSI_RANGES["macd_rsi_cooloff_min"][0] == 0.0
    assert MACD_RSI_RANGES["macd_rsi_take_profit_dollars"] == (20.0, 40.0)
    assert MACD_RSI_RANGES["macd_rsi_first_signal_min"] == (5.0, 90.0)     # 09:35 to 11:00 ET
    assert MACD_RSI_RANGES["macd_rsi_min_dte"] == (0.0, 30.0)
    # the two RSI lines cannot cross and the window ends stay inside the session
    assert MACD_RSI_RANGES["macd_rsi_rsi_low"][1] < MACD_RSI_RANGES["macd_rsi_rsi_high"][0]
    assert MACD_RSI_RANGES["macd_rsi_last_signal_min"][1] <= 390.0


def test_the_macd_rsi_reader_and_the_settings_row_bounded_a_dial_differently():
    """``shadow_learning.compute.macd_rsi._PARAM_RANGES`` is the reader's own lock: a bad value there falls back to
    the shipped default. If it drifts from the range the settings row and the environment line are
    held to, a value is legal by one road and silently replaced on the other.

    Compared on the keys both declare: the six dials always, and the take-profit target once the
    reader names it."""
    reader = rule._PARAM_RANGES
    assert {"macd_rsi_rsi_low", "macd_rsi_rsi_high", "macd_rsi_rsi_exit", "macd_rsi_adx_flat",
            "macd_rsi_first_signal_min", "macd_rsi_last_signal_min"} <= set(reader), (
        "the reader no longer locks one of the six dials")
    for key, bounds in reader.items():
        assert key in MACD_RSI_RANGES, f"the reader locks {key}, which has no config range"
        assert tuple(bounds) == tuple(MACD_RSI_RANGES[key]) == tuple(BOUNDS[key]), (
            key, bounds, MACD_RSI_RANGES[key])


def _env_text(key: str, value: float) -> str:
    """The text of an environment line for ``value``: a whole number for a count."""
    return str(int(value)) if key in INTEGERS else str(value)


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("key", RANGED)
def test_an_out_of_range_macd_rsi_number_was_obeyed(door, key, caplog):
    """A number a typo makes meaningless must not load as written, by either door: an RSI low of 99,
    an exit line of 5, a window that ends after the close, a minimum of 40 days to expiry."""
    low, high = MACD_RSI_RANGES[key]
    tried = [v for v in (low - 1e-6 if low > 0 else -1.0, high + 1.0, 0.0, -5.0, float("nan"),
                         float("inf"), 100.0 + high) if not low <= v <= high]
    assert tried, key
    for value in tried:
        if door == "environment":
            if key in INTEGERS and not math.isfinite(value):
                # a count is parsed as an integer: "nan" is refused loudly, never defaulted
                with pytest.raises(ConfigError):
                    load_config(env={f"TBOT_{key.upper()}": str(value)})
                continue
            if key in INTEGERS and value != int(value):
                continue                    # a fraction of a day is not an environment line
            with caplog.at_level(logging.ERROR, logger="tbot.config"):
                cfg = load_config(env={f"TBOT_{key.upper()}": _env_text(key, value)})
            assert cfg[key] == DEFAULTS[key], f"{key}={value} was obeyed"
        else:
            accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
            assert key not in accepted, f"a row of {value} was accepted for {key}"
            assert complaints and key in complaints[0]


@pytest.mark.parametrize("key", RANGED)
def test_a_macd_rsi_number_inside_its_bounds_was_refused(key):
    """The counter-case: both ends and the shipped default are legal at both doors."""
    low, high = MACD_RSI_RANGES[key]
    for value in (low, high, DEFAULTS[key]):
        value = int(value) if key in INTEGERS else value
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert accepted == {key: value} and not complaints, (key, value, complaints)
        assert load_config(env={f"TBOT_{key.upper()}": _env_text(key, value)})[key] == value


def test_the_macd_rsi_fire_count_was_not_held_like_the_drives():
    """A whole number from 1 to 15 at the row door; a sign typo in a line REFUSES (kept as written,
    negative) instead of loading the looser shipped four; a row of 2.5 is refused, not rounded."""
    key = "macd_rsi_max_fires_per_day"
    for good in (1, 10, 15):
        assert validate_overlay({key: good}, dict(DEFAULTS))[0] == {key: good}
    for bad in (0, 16, -1, 2.5, True):
        accepted, complaints = validate_overlay({key: bad}, dict(DEFAULTS))
        assert key not in accepted and complaints, (bad, complaints)
    assert validate_overlay({key: 3.0}, dict(DEFAULTS))[0] == {key: 3}
    assert load_config(env={f"TBOT_{key.upper()}": "-2"})[key] == -2, (
        "a sign typo on a count must stay a refusal, not become the shipped default")
    assert load_config(env={f"TBOT_{key.upper()}": "6"})[key] == 6
    # The loader keeps the typo as written; the REFUSAL happens in the reader the proposer uses.
    # Until 19 Oct 2026 nothing here called that reader, so the docstring's claim was never checked
    # (verifier finding B1, mutant M43). Read the loaded typo through it: no entries, not ten.
    typo = load_config(env={f"TBOT_{key.upper()}": "-2"})
    assert rule.profile_from_config(typo, "TSLA").max_fires_per_day == 0, (
        "a sign typo on the fire count was read as the shipped default instead of no entries")
    six = load_config(env={f"TBOT_{key.upper()}": "6"})
    assert rule.profile_from_config(six, "TSLA").max_fires_per_day == 6


def test_an_unreadable_macd_rsi_fire_count_loaded_ten_entries_not_zero(monkeypatch, caplog):
    """The fire count is a CEILING, so an unreadable one must mean NO entries, never the looser
    shipped ten (verifier finding B1, mutant M43: ``return int(DEFAULTS[_FIRES_KEY])`` in place of
    ``return 0`` survived every test). Called on the real reader, ``profile_from_config``, with
    hand-picked values for the fire-count key.

    Hand arithmetic. The key's bound is 15 (``_FIRES_BOUND`` in the module; the row door's
    ``BOUNDS`` entry is ``(1, 15)``). A value is readable when it is a real number (not a bool),
    finite, whole and not below zero. Then the day's cap is ``min(value, 15)``.

    * Unreadable, so 0 entries: -3 (negative), NaN, +inf, -inf (not finite), 2.5 (not whole),
      ``True`` and ``False`` (a bool is not a count), ``"10"`` and ``""`` (text), ``None``, a list.
    * Readable: 0 stays 0, 7 stays 7, 3.0 is 3, 15 stays 15, 16 and 10**9 are held at 15.
    * The key absent from the mapping is NOT unreadable: it is the shipped count (ten; FRIDAY-MODE
      of 19 Oct 2026 moved it to one, the operator's 27 Oct 2026 decision moved it back).
    """
    key = "macd_rsi_max_fires_per_day"
    assert rule._FIRES_BOUND == BOUNDS[key][1] == 15, "the reader's ceiling and the row bound differ"
    assert DEFAULTS[key] == 10
    unreadable = (-3, float("nan"), float("inf"), float("-inf"), 2.5, True, False, "10", "",
                  None, [10])
    for raw in unreadable:
        monkeypatch.setattr(rule, "_REPORTED", set())            # say it again: one line a value
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger=rule.log.name):
            got = rule.profile_from_config({key: raw}, "TSLA").max_fires_per_day
        assert got == 0, (
            f"{key}={raw!r} loaded {got} entries a day; an unreadable count must be 0, not "
            f"the shipped {DEFAULTS[key]}")
        assert any(key in r.getMessage() and "NO entries" in r.getMessage()
                   for r in caplog.records), f"{raw!r} was refused without a word"
    for raw, expected in ((0, 0), (7, 7), (3.0, 3), (15, 15), (16, 15), (10**9, 15)):
        assert rule.profile_from_config({key: raw}, "TSLA").max_fires_per_day == expected, raw
    assert rule.profile_from_config({}, "TSLA").max_fires_per_day == DEFAULTS[key] == 10


def test_the_signal_window_did_not_start_at_the_first_closed_bar():
    """The operator's decision (18 Oct 2026): the rule reads from the FIRST closed five-minute bar,
    09:35 ET, to 15:00 ET. The shipped default had been 20 minutes (09:50). Read through the rule's
    own ``profile_from_config`` and ``window_bounds`` on a real session, in Eastern time."""
    from tbot.market_calendar import ET, session_for

    profile = rule.profile_from_config(load_config(env={}), "TSLA")
    session = session_for(dt.date(2026, 10, 23))
    assert session is not None
    first, last = rule.window_bounds(session, profile)
    assert first.astimezone(ET).strftime("%H:%M") == "09:35", first
    assert last.astimezone(ET).strftime("%H:%M") == "15:00", last
    assert DEFAULTS["macd_rsi_first_signal_min"] == 5.0
    assert DEFAULTS["macd_rsi_last_signal_min"] == 330.0


# ---------------------------------------------------------------------------------------------
# paper only, at every door
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("asked", [True, False])
def test_the_strategy_was_not_pinned_off_with_real_money_credentials(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs BOTH switches OFF through all THREE doors (the loader, a
    settings row and the application's own boot), whatever a row or a line says. The
    QUICK-PROFIT-2 F7 mistake, in a new key."""
    assert {k: False for k in SWITCHES} == MACD_RSI_PINNED
    assert set(MACD_RSI_PINNED).isdisjoint(PROD_PINNED), "an exact-equality test owns that dict"
    # (1) the loader: the profile alone, a real-money venue, a mistyped profile
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod", env
        assert all(cfg[k] is False for k in SWITCHES), env
        # (2) the environment door, applied after the profile
        line = {**env, **{f"TBOT_{k.upper()}": str(asked).lower() for k in SWITCHES}}
        assert all(load_config(env=line)[k] is False for k in SWITCHES), line
    # (3) the settings-row door, applied after the environment AND after the table
    paper = load_config(env={})
    merged = apply_overlay(paper, {k: asked for k in SWITCHES}, env=dict(PROD))
    assert merged["profile"] == "prod"
    assert all(merged[k] is False for k in SWITCHES)
    # a value that is not the literal False is replaced too: `0 == False` must not slip by
    for odd in (1, 0, "true", "false", 1.0):
        forced = enforce_profile({**paper, **{k: odd for k in SWITCHES}}, dict(PROD))
        assert all(forced[k] is False for k in SWITCHES), odd


def test_a_prod_host_booted_with_the_macd_rsi_strategy_on(tmp_path):
    """Through the boot, not the function: the configuration the application is BUILT with."""
    (tmp_path / "config_cache.json").write_text(json.dumps({k: True for k in SWITCHES}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 **{f"TBOT_{k.upper()}": "true" for k in SWITCHES}})
    try:
        assert app.config["profile"] == "prod"
        assert all(app.config[k] is False for k in SWITCHES)
    finally:
        app.close()


def test_the_paper_account_kept_the_macd_rsi_strategy_it_was_given():
    """The counter-case: the pin is prod's. Paper ships both switches ON, and obeys a row or a line
    that turns one off, which is the documented rollback (no deploy)."""
    paper = load_config(env={})
    assert paper["profile"] == "paper" and all(paper[k] is True for k in SWITCHES)
    for key in SWITCHES:
        assert apply_overlay(paper, {key: False}, env={})[key] is False
        assert load_config(env={f"TBOT_{key.upper()}": "false"})[key] is False
    only_exit_off = apply_overlay(paper, {"macd_rsi_indicator_exit_enabled": False}, env={})
    assert only_exit_off["macd_rsi_enabled"] is True, "the two switches are independent"
    assert apply_overlay(paper, {"macd_rsi_rsi_low": 25.0}, env={})["macd_rsi_rsi_low"] == 25.0


# ---------------------------------------------------------------------------------------------
# the way back
# ---------------------------------------------------------------------------------------------
def test_a_macd_rsi_rollback_row_was_cleared_by_a_bare_config_sync(capsys):
    """The built-in default (ON) IS the paper decision, so the documented way back is a ROW at
    False -- and ``config_sync``'s bare ``--apply`` deletes every row that disagrees with the
    default, which re-seeds ON and silently undoes the rollback (the QUICK-PROFIT-2 F9 mistake, in
    a new key)."""
    assert {k: False for k in SWITCHES} == MACD_RSI_ROLLBACK
    config = load_config(env={})
    rows = {k: False for k in SWITCHES}
    assert standing_rollback_rows(config, rows) >= set(SWITCHES)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift, cleared by name as ever
    other = {"macd_rsi_rsi_low": 25.0}
    assert "macd_rsi_rsi_low" not in standing_rollback_rows(config, other)
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for("macd_rsi_rsi_low") in lines[0]
    # judged with `is`: a 0 is not the operator going back, and True is not a rollback
    assert not (standing_rollback_rows(config, {"macd_rsi_enabled": 0}) & set(SWITCHES))
    assert not (standing_rollback_rows(config, {"macd_rsi_enabled": True}) & set(SWITCHES))


# ---------------------------------------------------------------------------------------------
# the Switches page
# ---------------------------------------------------------------------------------------------
def _switch_rows(config):
    now = dt.datetime(2026, 10, 19, 12, 0, tzinfo=dt.UTC)
    body = api_mod._switches_payload(DashboardState(config=config), now)
    return {r["name"]: r for r in body["rows"] if r["kind"] == "config"}


def test_the_switch_page_had_no_words_for_the_macd_rsi_switches():
    """Every boolean key of ``DEFAULTS`` is a row on the Switches page, and an undescribed one says
    "no description has been written". The operator reads this page to know what a switch IS, and
    these two start a strategy that has shown no edge: each says so, says paper only, and says the
    one row back."""
    rows = _switch_rows({**load_config(env={}), "data_dir": "/nonexistent-for-the-test"})
    for key in SWITCHES:
        row = rows[key]
        what = row["what"].lower()
        assert "no description" not in what, f"{key} is undescribed"
        assert row["state"] == "ON" and row["env"] == f"TBOT_{key.upper()}"
        for phrase in ("not a measured edge", "-4.77", f"{key} to false",
                       "restart", "prod profile always sets this switch to off"):
            assert phrase in what, (key, phrase)
    # UI-N8 (20 Nov 2026): the master text is built from the running configuration. At the shipped
    # default `macd_rsi_mode` is shadow, so it must NOT say "paper money only" (the rule places no
    # order there); the indicator-exit text is still static and still says it.
    assert "paper money only" in rows["macd_rsi_indicator_exit_enabled"]["what"].lower()
    assert "paper money only" not in rows["macd_rsi_enabled"]["what"].lower()
    assert "shadow strategy" in rows["macd_rsi_enabled"]["what"].lower()
    master = rows["macd_rsi_enabled"]["what"]
    for phrase in ("+0.58 bp", "t +0.25", "r17", "earnings_blackout_mode is", "09:35",
                   "$30", "quick-profit", "macd_rsi_take_profit_dollars", "macd_rsi_min_dte",
                   "macd_rsi_max_fires_per_day"):
        assert phrase in master.lower(), phrase
    # on a prod profile both read OFF, so the page cannot show the strategy running with real money
    prod = _switch_rows({**load_config(env=dict(PROD)), "data_dir": "/nonexistent-for-the-test"})
    assert [prod[k]["state"] for k in SWITCHES] == ["OFF", "OFF"]


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip())


def test_the_macd_rsi_switch_words_were_not_simple_technical_english():
    """The operator asked for every text meant for people in ASD-STE100 Simplified Technical
    English: one topic per sentence, at most 25 words in a descriptive sentence and 20 in an
    instruction, no semicolon or dash that joins two topics, and no phrasal verb from the list of
    ones the first draft used. Code names, numbers and file names stay as they are."""
    phrasal = ("turned up", "turn up", "turned down", "turn off", "turns off", "falls back",
               "fall back", "go through", "goes through", "crossed up", "cross up", "set up",
               "picks", "pick up", "look at", "find out", "carry out", "run out")
    for key in SWITCHES:
        text = api_mod._SWITCH_WHAT[key]
        assert ";" not in text and " — " not in text and "—" not in text, key
        for bad in phrasal:
            assert bad not in text.lower(), (key, bad)
        for sentence in _sentences(text):
            words = len(sentence.split())
            limit = 20 if sentence.startswith("To ") else 25
            assert words <= limit, (key, words, limit, sentence)
        assert len(_sentences(text)) >= 8, "the sentences were not split on full stops"


# ---------------------------------------------------------------------------------------------
# every key has a reader
# ---------------------------------------------------------------------------------------------
def _readers(root: Path, key_set: set[str], *, skip=("config.py", "config_table.py"),
             presentation=("web/api.py",)) -> dict[str, set[str]]:
    """``{key: {module}}`` for every key that appears as an exact string constant in ``root``.

    ``config.py`` and ``config_table.py`` only DECLARE and BOUND a key. ``web/api.py`` names every
    boolean key because the Switches page lists them all: that is a description, not a reader (the
    existing ``test_every_config_key_is_either_read_or_listed_as_pending`` counts it, which is why
    this is stricter for these keys)."""
    found: dict[str, set[str]] = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if path.name in skip or rel in presentation:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value in key_set):
                found.setdefault(node.value, set()).add(rel)
    return found


def test_the_reader_scan_counted_a_description_or_a_declaration_as_a_reader(tmp_path):
    """The scan is the guard below; this holds the scan. A key named only by the declaring modules
    or by the page that lists every switch has NO reader; one named by a module that decides does."""
    (tmp_path / "web").mkdir()
    (tmp_path / "compute").mkdir()
    (tmp_path / "config.py").write_text('DEFAULTS = {"macd_rsi_enabled": True}\n')
    (tmp_path / "web" / "api.py").write_text('WHAT = {"macd_rsi_enabled": "a sentence"}\n')
    (tmp_path / "compute" / "rule.py").write_text('V = cfg.get("macd_rsi_rsi_low")\n')
    got = _readers(tmp_path, {"macd_rsi_enabled", "macd_rsi_rsi_low"})
    assert got == {"macd_rsi_rsi_low": {"compute/rule.py"}}, got


def test_a_macd_rsi_key_was_read_by_nobody():
    """A key that is declared, bounded, described on the Switches page and read by nothing is the
    "built, tested and never called" defect: the operator sets it, nothing changes. Each key must
    appear as an exact string constant in a module that is not ``config.py``, ``config_table.py``
    or the page that lists every switch -- the dials in ``shadow_learning/compute/macd_rsi.py``, the switches, the
    fire count, the cool-off and the take-profit target in the module that proposes, exits and
    boots. (Expected red on the settings-and-page branch alone, until the strategy's own wiring is
    merged: that wiring is what these names are for.)"""
    named = _readers(SRC, set(KEYS))
    unread = sorted(set(KEYS) - set(named))
    assert not unread, (
        f"{unread}: in DEFAULTS and read by no module that decides anything. Wire the key up, "
        "in the proposer, the exit or the boot.")
