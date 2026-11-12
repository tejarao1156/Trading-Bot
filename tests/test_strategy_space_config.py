"""STRATEGY-SPACE (3 Nov 2026): the configuration of the operator's strategy space, on PAPER money.

The operator asked for every strategy of a gallery to be validated on past data and for the bot to
buy "depending upon which strategy works". What is built is a decision, not a finding
(docs/strategy-space.md section 10): these are textbook rules and this repository measured random
entries at -$4.58 a trade.

These tests hold the configuration side of it: every number has a bound at both doors, the strategy
space is OFF on a prod profile at every door, the one row back is kept by the sync tool, an
unreadable mode can never order, and the reader holds what a range cannot. Each is named after the
mistake it prevents and was proved red by reinstating that mistake.
"""
from __future__ import annotations

import ast
import logging
import math
import os
from pathlib import Path

import pytest

import tbot
from tbot.config import (
    _CEILINGS,
    DEFAULTS,
    ENV_RANGES,
    PROD_PINNED,
    STRATEGY_SPACE_MODES,
    STRATEGY_SPACE_PINNED,
    STRATEGY_SPACE_RANGES,
    STRATEGY_SPACE_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.shadow_learning.strategy_space import live
from tbot.shadow_learning.strategy_space.types import (
    DEFAULT_BOUND_Z,
    DEFAULT_MIN_FOLD_FRACTION,
    MIN_TRADES_FLOOR,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, FORMATS, validate_overlay
from tests.test_quick_profit_fix_rollback import _Rows, _Table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}

KEYS = sorted(k for k in DEFAULTS if k.startswith("strategy_space_"))
RANGED = sorted(STRATEGY_SPACE_RANGES)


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


def test_a_strategy_space_default_was_not_the_decided_one():
    """The seven keys and their paper defaults (docs/strategy-space.md section 9), and the gate's
    numbers are the pre-registered ones the shared types carry, not a second copy that can drift."""
    assert sorted([
        "strategy_space_enabled", "strategy_space_mode", "strategy_space_max_fires_per_day",
        "strategy_space_max_open_positions", "strategy_space_min_trades", "strategy_space_bound_z",
        "strategy_space_min_fold_fraction"]) == KEYS, KEYS
    assert DEFAULTS["strategy_space_enabled"] is True
    assert DEFAULTS["strategy_space_mode"] == "act"
    assert DEFAULTS["strategy_space_max_fires_per_day"] == 6
    assert DEFAULTS["strategy_space_max_open_positions"] == 1
    assert DEFAULTS["strategy_space_min_trades"] == MIN_TRADES_FLOOR == 30
    assert DEFAULTS["strategy_space_bound_z"] == DEFAULT_BOUND_Z == 2.77
    assert DEFAULTS["strategy_space_min_fold_fraction"] == DEFAULT_MIN_FOLD_FRACTION == 0.6
    for key in ("strategy_space_max_fires_per_day", "strategy_space_max_open_positions",
                "strategy_space_min_trades"):
        assert type(DEFAULTS[key]) is int, key
    assert type(DEFAULTS["strategy_space_bound_z"]) is float


# ---------------------------------------------------------------------------------------------
# bounds, at both doors
# ---------------------------------------------------------------------------------------------
def test_a_bound_was_missing_for_a_strategy_space_key():
    """Every ranged key has a range a settings row is held to, the SAME range an environment line is
    held to, and a default inside it. A key with none is obeyed as written: a row of
    ``strategy_space_bound_z`` 0.1 makes nearly every side eligible and says nothing."""
    assert RANGED == ["strategy_space_bound_z", "strategy_space_min_fold_fraction",
                      "strategy_space_min_trades"]
    for key in RANGED:
        low, high = STRATEGY_SPACE_RANGES[key]
        assert BOUNDS[key] == ENV_RANGES[key] == STRATEGY_SPACE_RANGES[key], key
        assert low <= DEFAULTS[key] <= high, (key, DEFAULTS[key])
    assert STRATEGY_SPACE_RANGES["strategy_space_min_trades"] == (30, 500)
    assert STRATEGY_SPACE_RANGES["strategy_space_bound_z"] == (1.64, 4.0)
    assert STRATEGY_SPACE_RANGES["strategy_space_min_fold_fraction"] == (0.5, 1.0)


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("key", RANGED)
def test_an_out_of_range_strategy_space_number_was_obeyed(door, key, caplog):
    """A number a typo makes meaningless must not load as written, by either door: a sample floor of
    10, a bound of 0.5 sigma, a fold fraction of zero."""
    low, high = STRATEGY_SPACE_RANGES[key]
    is_int = type(DEFAULTS[key]) is int
    tried = [v for v in (low - 1, high + 1, 0, -5, 10 * high) if not low <= v <= high]
    assert tried, key
    for value in tried:
        value = int(value) if is_int else float(value)
        if door == "environment":
            with caplog.at_level(logging.ERROR, logger="tbot.config"):
                cfg = load_config(env={f"TBOT_{key.upper()}": str(value)})
            assert cfg[key] == DEFAULTS[key], f"{key}={value} was obeyed"
        else:
            accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
            assert key not in accepted, f"a row of {value} was accepted for {key}"
            assert complaints and key in complaints[0]
    for nan_text in ("nan", "inf"):
        if not is_int:
            cfg = load_config(env={f"TBOT_{key.upper()}": nan_text})
            assert cfg[key] == DEFAULTS[key], (key, nan_text)


@pytest.mark.parametrize("key", RANGED)
def test_a_strategy_space_number_inside_its_bounds_was_refused(key):
    """The counter-case: both ends and the shipped default are legal at both doors."""
    low, high = STRATEGY_SPACE_RANGES[key]
    for value in (low, high, DEFAULTS[key]):
        value = int(value) if type(DEFAULTS[key]) is int else float(value)
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert accepted == {key: value} and not complaints, (key, value, complaints)
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value


def test_the_fire_cap_had_no_bound():
    """``strategy_space_max_fires_per_day`` is a whole number from 0 to 15 at the row door, a count in
    ``_CEILINGS`` (a sign typo REFUSES, kept as written, instead of loading the looser shipped six)
    and has no ``ENV_RANGES`` entry, exactly as MACD/RSI's and the drive's counts. Zero is legal: no
    orders today, shadow tracking untouched. A row of 16, 2.5, a bool or a negative is refused."""
    key = "strategy_space_max_fires_per_day"
    assert BOUNDS[key] == (0, 15)
    assert key in _CEILINGS and key not in ENV_RANGES
    for good in (0, 1, 6, 15):
        assert validate_overlay({key: good}, dict(DEFAULTS))[0] == {key: good}
    for bad in (-1, 16, 2.5, True, "6"):
        accepted, complaints = validate_overlay({key: bad}, dict(DEFAULTS))
        assert key not in accepted and complaints, (bad, complaints)
    assert validate_overlay({key: 3.0}, dict(DEFAULTS))[0] == {key: 3}
    assert load_config(env={f"TBOT_{key.upper()}": "-2"})[key] == -2, (
        "a sign typo on a count must stay a refusal, not become the shipped default")
    typo = live.settings_from_config(load_config(env={f"TBOT_{key.upper()}": "-2"}))
    assert typo.max_fires_per_day == 0, "a sign typo on the fire count was read as the shipped six"
    assert live.settings_from_config(load_config(env={f"TBOT_{key.upper()}": "4"})
                                     ).max_fires_per_day == 4


def test_the_reader_obeyed_a_fire_cap_above_fifteen():
    """The settings row is bounded 0 to 15, but a mapping that went through neither door (a hand-built
    one, a cached file) can hold 99. The reader holds the cap at 15, the same number the row's bound
    carries, and says so; 15 itself is obeyed as written. Without the clamp a cap above the bound
    would be a limit nothing could reach."""
    key = "strategy_space_max_fires_per_day"
    assert live._FIRES_BOUND == BOUNDS[key][1] == 15, "the reader and the row bound the cap differently"
    base = load_config(env={})
    for asked in (16, 99, 10**6):
        settings = live.settings_from_config({**base, key: asked})
        assert settings.max_fires_per_day == 15, asked
        assert any(key in note and "held at 15" in note for note in settings.notes), (asked, settings.notes)
    exact = live.settings_from_config({**base, key: 15})
    assert exact.max_fires_per_day == 15 and exact.notes == ()


def test_a_format_comment_sat_above_the_wrong_key():
    """A comment block inside ``FORMATS`` explains the key under it. The strategy-space entry was
    inserted between the HELD-WATCH comment and its own key, so the comment sat above the wrong one."""
    lines = (SRC / "storage" / "config_table.py").read_text().splitlines()
    for key, tag in (("held_watch_mode", "HELD-WATCH"), ("strategy_space_mode", "STRATEGY-SPACE")):
        at = next(i for i, line in enumerate(lines) if line.strip().startswith(f'"{key}":'))
        block, i = [], at - 1
        while lines[i].strip().startswith("#"):
            block.append(lines[i].strip())
            i -= 1
        assert block and block[-1].startswith(f"# {tag}"), (key, block)


def test_a_row_raised_the_strategy_space_past_one_open_position():
    """Its range would be 1 to 1, a constant, which the settings table refuses as a range
    (``test_every_bound_admits_a_whole_range_and_not_a_single_point``), so the key has no bound and
    the READER holds it at one: a row or a line asking for three is told no, in words."""
    key = "strategy_space_max_open_positions"
    assert key not in BOUNDS and key not in ENV_RANGES
    for asked in (3, 2, 0, -1, 10**6):
        cfg = {**load_config(env={}), key: asked}
        settings = live.settings_from_config(cfg)
        assert settings.max_open_positions == 1, asked
        assert any(key in note for note in settings.notes), asked
    assert live.settings_from_config(load_config(env={})).notes == ()
    assert live.OPEN_POSITION_LIMIT == 1


# ---------------------------------------------------------------------------------------------
# the reader holds what a range cannot
# ---------------------------------------------------------------------------------------------
def test_the_sample_floor_went_below_thirty():
    """CLAUDE.md section 5: thirty observations minimum. Whatever reaches the reader, the floor is
    thirty or more; an unreadable one is the floor, never zero and never the loose side of a range."""
    base = load_config(env={})
    for asked in (29, 10, 0, -4, float("nan"), None, True, "30", 2.5):
        settings = live.settings_from_config({**base, "strategy_space_min_trades": asked})
        assert settings.min_trades == MIN_TRADES_FLOOR, (asked, settings.min_trades)
    assert live.settings_from_config({**base, "strategy_space_min_trades": 45}).min_trades == 45
    assert live.settings_from_config({**base, "strategy_space_min_trades": 10**6}
                                     ).min_trades == 500


def test_a_loose_gate_number_reached_the_selector():
    """A bound ``z`` under the one-sided 5% line, or a fold fraction under a bare majority, would
    admit sides the pre-registration refuses. The reader reads the PRE-REGISTERED number instead."""
    base = load_config(env={})
    for asked in (0.0, 1.0, 1.6, 4.5, float("nan"), None, True, "2.77"):
        assert live.settings_from_config({**base, "strategy_space_bound_z": asked}
                                         ).bound_z == DEFAULT_BOUND_Z, asked
    for asked in (0.0, 0.3, 1.01, float("inf"), None, False, "0.6"):
        assert live.settings_from_config({**base, "strategy_space_min_fold_fraction": asked}
                                         ).min_fold_fraction == DEFAULT_MIN_FOLD_FRACTION, asked
    inside = live.settings_from_config({**base, "strategy_space_bound_z": 3.0,
                                        "strategy_space_min_fold_fraction": 0.75})
    assert (inside.bound_z, inside.min_fold_fraction) == (3.0, 0.75)


def test_an_unreadable_mode_was_read_as_act(caplog):
    """The mode places orders or it does not. A value nobody can read is NEVER the nearest real one
    and never the shipped ``act``: it is refused at ERROR and read as ``shadow``, the reading that
    tracks every signal and cannot order. A settings row of any other spelling is refused."""
    assert STRATEGY_SPACE_MODES == ("act", "shadow")
    assert "strategy_space_mode" in FORMATS
    for bad in ("buy", "ACTS", "", "act now", "on"):
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={"TBOT_STRATEGY_SPACE_MODE": bad}) if bad else load_config(env={})
        if bad:
            assert cfg["strategy_space_mode"] == "shadow", bad
        accepted, complaints = validate_overlay({"strategy_space_mode": bad}, dict(DEFAULTS))
        assert "strategy_space_mode" not in accepted and complaints, bad
    for good in ("act", "shadow"):
        assert validate_overlay({"strategy_space_mode": good}, dict(DEFAULTS))[0] == {
            "strategy_space_mode": good}
    # the exact lower-case words only for a row; a line is trimmed and lower-cased like the others
    assert load_config(env={"TBOT_STRATEGY_SPACE_MODE": " Shadow "})["strategy_space_mode"] == "shadow"
    assert load_config(env={"TBOT_STRATEGY_SPACE_MODE": "ACT"})["strategy_space_mode"] == "act"
    # and the reader, handed a mapping that never went through either door
    for raw in (None, 0, True, ["act"], "Act!", "ordering"):
        settings = live.settings_from_config({**load_config(env={}), "strategy_space_mode": raw})
        assert settings.mode == "shadow" and not settings.acts, raw


def test_the_switch_was_read_as_on_from_a_value_that_is_not_true():
    """``1``, ``"true"`` and a missing key are not the literal ``True``: the strategy space is off."""
    base = load_config(env={})
    assert live.settings_from_config(base).enabled is True and live.settings_from_config(base).acts
    for odd in (1, "true", "yes", None, 1.0, [True]):
        assert live.settings_from_config({**base, "strategy_space_enabled": odd}).enabled is False
    no_key = {k: v for k, v in base.items() if k != "strategy_space_enabled"}
    assert live.settings_from_config(no_key).enabled is False
    shadow = live.settings_from_config({**base, "strategy_space_mode": "shadow"})
    assert shadow.enabled is True and shadow.acts is False


# ---------------------------------------------------------------------------------------------
# paper only, at every door
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("asked", [True, False])
def test_a_prod_profile_ran_the_strategy_space(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the strategy space OFF through all THREE doors (the loader,
    a settings row and the application's own boot), whatever a row or a line says."""
    assert STRATEGY_SPACE_PINNED == {"strategy_space_enabled": False}
    assert set(STRATEGY_SPACE_PINNED).isdisjoint(PROD_PINNED), "an exact-equality test owns that dict"
    key = "strategy_space_enabled"
    # (1) the loader: the profile alone, a real-money venue, a mistyped profile
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod", env
        assert cfg[key] is False, env
        # (2) the environment door, applied after the profile
        line = {**env, f"TBOT_{key.upper()}": str(asked).lower()}
        assert load_config(env=line)[key] is False, line
    # (3) the settings-row door, applied after the environment AND after the table
    paper = load_config(env={})
    merged = apply_overlay(paper, {key: asked}, env=dict(PROD))
    assert merged["profile"] == "prod" and merged[key] is False
    # a value that is not the literal False is replaced too: `0 == False` must not slip by
    for odd in (1, 0, "true", "false", 1.0, "act"):
        assert enforce_profile({**paper, key: odd}, dict(PROD))[key] is False, odd


def test_a_settings_row_turned_the_strategy_space_on_for_prod():
    """The row door by itself: a shared durable row saying ``true`` and ``act`` reaches a prod
    host, and the pin still wins. The mode is left alone (it cannot order while the switch is off)."""
    paper = load_config(env={})
    rows = {"strategy_space_enabled": True, "strategy_space_mode": "act",
            "strategy_space_max_fires_per_day": 15}
    accepted, complaints = validate_overlay(rows, dict(DEFAULTS))
    assert accepted == rows and not complaints, "the row itself is legal; only the profile refuses"
    merged = apply_overlay(paper, accepted, env=dict(PROD))
    assert merged["strategy_space_enabled"] is False
    assert not live.settings_from_config(merged).enabled
    assert not live.settings_from_config(merged).acts


def test_the_paper_account_kept_the_strategy_space_it_was_given():
    """The counter-case: the pin is prod's. Paper ships the switch ON and the mode ``act``, and obeys
    a row or a line that turns either off, which is the documented rollback (no deploy)."""
    paper = load_config(env={})
    assert paper["profile"] == "paper" and paper["strategy_space_enabled"] is True
    assert paper["strategy_space_mode"] == "act"
    assert apply_overlay(paper, {"strategy_space_enabled": False}, env={})[
        "strategy_space_enabled"] is False
    assert load_config(env={"TBOT_STRATEGY_SPACE_ENABLED": "false"})[
        "strategy_space_enabled"] is False
    assert apply_overlay(paper, {"strategy_space_mode": "shadow"}, env={})[
        "strategy_space_mode"] == "shadow"
    assert apply_overlay(paper, {"strategy_space_bound_z": 3.0}, env={})[
        "strategy_space_bound_z"] == 3.0


# ---------------------------------------------------------------------------------------------
# the way back
# ---------------------------------------------------------------------------------------------
def test_a_strategy_space_rollback_row_was_cleared_by_a_bare_config_sync(capsys):
    """The built-in default (ON, ``act``) IS the paper decision, so the documented way back is a ROW
    at ``false`` (or the mode at ``shadow``) -- and ``config_sync``'s bare ``--apply`` deletes every
    row that disagrees with the default, which re-seeds ON and ``act`` and silently undoes the
    rollback. A re-seeded ``act`` is the dangerous direction: an order the operator had stopped."""
    assert STRATEGY_SPACE_ROLLBACK == {"strategy_space_enabled": False,
                                       "strategy_space_mode": "shadow"}
    config = load_config(env={})
    rows = dict(STRATEGY_SPACE_ROLLBACK)
    assert standing_rollback_rows(config, rows) >= set(STRATEGY_SPACE_ROLLBACK)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift, cleared by name as ever
    other = {"strategy_space_bound_z": 3.0}
    assert "strategy_space_bound_z" not in standing_rollback_rows(config, other)
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for("strategy_space_bound_z") in lines[0]
    # judged by exact type and value: a 0 is not the operator going back, and True / act are not one
    keep = standing_rollback_rows(config, {"strategy_space_enabled": 0})
    assert "strategy_space_enabled" not in keep
    keep = standing_rollback_rows(config, {"strategy_space_enabled": True,
                                           "strategy_space_mode": "act"})
    assert not keep & set(STRATEGY_SPACE_ROLLBACK)


# ---------------------------------------------------------------------------------------------
# every key has a reader
# ---------------------------------------------------------------------------------------------
def _readers(root: Path, key_set: set[str], *, skip=("config.py", "config_table.py"),
             presentation=("web/api.py",)) -> dict[str, set[str]]:
    """``{key: {module}}`` for every key that appears as an exact string constant in ``root``.

    ``config.py`` and ``config_table.py`` only DECLARE and BOUND a key; ``web/api.py`` names every
    boolean key because the Switches page lists them all, which is a description and not a reader."""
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


def test_a_strategy_space_key_was_read_by_nobody():
    """A key that is declared, bounded and read by nothing is the "built, tested and never called"
    defect: the operator sets it, nothing changes. Each must appear as an exact string constant in a
    module that decides, which here is the reader ``shadow_learning/strategy_space/live.py``."""
    named = _readers(SRC, set(KEYS))
    unread = sorted(set(KEYS) - set(named))
    assert not unread, f"{unread}: in DEFAULTS and read by no module that decides anything"
    for key in KEYS:
        assert "shadow_learning/strategy_space/live.py" in named[key], (key, named[key])


def test_the_reader_scan_counted_a_description_or_a_declaration_as_a_reader(tmp_path):
    """The scan is the guard above; this holds the scan. A key named only by the declaring modules
    or by the page that lists every switch has NO reader; one named by a module that decides does."""
    (tmp_path / "web").mkdir()
    (tmp_path / "compute").mkdir()
    (tmp_path / "config.py").write_text('DEFAULTS = {"strategy_space_enabled": True}\n')
    (tmp_path / "web" / "api.py").write_text('WHAT = {"strategy_space_enabled": "a sentence"}\n')
    (tmp_path / "compute" / "rule.py").write_text('V = cfg.get("strategy_space_bound_z")\n')
    got = _readers(tmp_path, {"strategy_space_enabled", "strategy_space_bound_z"})
    assert got == {"strategy_space_bound_z": {"compute/rule.py"}}, got


def test_the_reader_and_the_settings_row_bounded_a_gate_number_differently():
    """The reader's ranges ARE the config module's (one dict, imported), so a value is legal by one
    road and silently replaced on the other only if someone copies them. Held by identity."""
    assert live.STRATEGY_SPACE_RANGES is STRATEGY_SPACE_RANGES
    for key, (low, high) in STRATEGY_SPACE_RANGES.items():
        assert math.isfinite(low) and math.isfinite(high) and low < high, key
