"""QUICK-PROFIT, the four settings and the places they must reach.

The four values (``target_friction_multiple`` 4, ``quick_profit_enabled`` on,
``quick_profit_dollars`` 12, ``max_hold_hours`` 1) are one operator decision on paper money
(5 Oct 2026). A setting that is declared, validated, documented and read by nothing is the
defect this repository keeps paying for, so each is traced from the file the operator edits
to the object that acts on it, and the way back (rollback) is tested as hard as the way in.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re
import tempfile

import pytest

from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
from tbot.risk.exits import ExitReason, ExitRules
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS, validate_overlay

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = ROOT / "src" / "tbot" / "web" / "static" / "index.html"
NEW_KEYS = ("quick_profit_enabled", "quick_profit_dollars", "max_hold_hours",
            "target_friction_multiple")


# ------------------------------------------------------------------ the defaults
def test_the_dataclass_defaults_stay_the_old_ladder_and_only_the_config_is_the_override():
    """Requirement Zero: a bare ``ExitRules()`` is the pre-override ladder, so every test, the
    research replays and the Strategy Lab are untouched. The operator's decision is a CONFIG
    default (as ``exit_trailing_enabled`` is), reaching the engine through ``app.build``."""
    assert ExitRules().quick_profit_enabled is False
    assert ExitRules().max_hold_hours == 2.0
    assert DEFAULTS["quick_profit_enabled"] is True
    assert DEFAULTS["max_hold_hours"] == 1.0


@pytest.mark.parametrize("key", NEW_KEYS)
def test_a_new_setting_had_no_environment_override(key):
    assert ENV_OVERRIDES[f"TBOT_{key.upper()}"] == key


def test_load_config_honours_each_environment_override():
    env = {"TBOT_QUICK_PROFIT_ENABLED": "false", "TBOT_QUICK_PROFIT_DOLLARS": "9",
           "TBOT_MAX_HOLD_HOURS": "2.0", "TBOT_TARGET_FRICTION_MULTIPLE": "10"}
    cfg = load_config(env=env)
    assert cfg["quick_profit_enabled"] is False
    assert cfg["quick_profit_dollars"] == 9.0
    assert cfg["max_hold_hours"] == 2.0
    assert cfg["target_friction_multiple"] == 10.0


def test_a_zero_hold_cap_sold_every_position_on_its_first_cycle():
    """``TBOT_MAX_HOLD_HOURS=0`` parses, and means a TIME rung that fires immediately; a zero
    ``quick_profit_dollars`` sells at any gain, including one the round trip eats. Neither is a
    setting anyone meant: both take the shipped default, at ERROR, rather than being obeyed."""
    cfg = load_config(env={"TBOT_MAX_HOLD_HOURS": "0", "TBOT_QUICK_PROFIT_DOLLARS": "0"})
    assert cfg["max_hold_hours"] == DEFAULTS["max_hold_hours"]
    assert cfg["quick_profit_dollars"] == DEFAULTS["quick_profit_dollars"]
    neg = load_config(env={"TBOT_MAX_HOLD_HOURS": "-1", "TBOT_QUICK_PROFIT_DOLLARS": "-5"})
    assert neg["max_hold_hours"] == DEFAULTS["max_hold_hours"]
    assert neg["quick_profit_dollars"] == DEFAULTS["quick_profit_dollars"]


# ---------------------------------------------------------- the settings table
def test_a_settings_row_could_set_the_quick_profit_below_what_a_round_trip_costs():
    """The measured round trip is $2.57 of spread plus $0.12 of fees. A tier under that SELLS
    AT A LOSS and calls it a profit; the floor is $5 and the ceiling $40."""
    assert BOUNDS["quick_profit_dollars"] == (5.0, 40.0)
    assert BOUNDS["quick_profit_dollars"][0] > 2.57 + 0.12
    for bad in (0.0, 2.0, 4.99, 40.01, 1000.0):
        ok, complaints = validate_overlay({"quick_profit_dollars": bad}, DEFAULTS)
        assert "quick_profit_dollars" not in ok and complaints, bad
    for good in (5.0, 8.0, 12.0, 40.0):
        ok, complaints = validate_overlay({"quick_profit_dollars": good}, DEFAULTS)
        assert ok == {"quick_profit_dollars": good} and not complaints, good


def test_the_cost_multiple_floor_refused_the_operators_own_value():
    """The floor was 10.0, so a row for 4 (and the shipped default itself) was refused. It must
    admit 3, 4 and the old 10, and still refuse what the quick-profit tier cannot hold."""
    assert BOUNDS["target_friction_multiple"][0] == 3.0
    for good in (3.0, 4.0, 10.0, 30.0):
        ok, complaints = validate_overlay({"target_friction_multiple": good}, DEFAULTS)
        assert ok == {"target_friction_multiple": good} and not complaints, good
    for bad in (1.0, 2.9, 30.1):
        ok, complaints = validate_overlay({"target_friction_multiple": bad}, DEFAULTS)
        assert "target_friction_multiple" not in ok and complaints, bad


def test_the_hold_cap_stayed_at_two_hours():
    """The mistake: ``max_hold_hours`` was a field on a dataclass and in no settings table, so
    the operator's "one hour" had nowhere to be written and the ladder went on selling on a
    two-hour clock. It is a config key now, bounded, and the live ladder is built from it."""
    assert "max_hold_hours" in DEFAULTS and DEFAULTS["max_hold_hours"] == 1.0
    assert BOUNDS["max_hold_hours"] == (0.5, 4.0)
    ok, _ = validate_overlay({"max_hold_hours": 2.0}, DEFAULTS)
    assert ok == {"max_hold_hours": 2.0}, "2.0 is the rollback and must be accepted"
    for bad in (0.0, 0.25, 4.5):
        ok, complaints = validate_overlay({"max_hold_hours": bad}, DEFAULTS)
        assert "max_hold_hours" not in ok and complaints, bad

    from tbot.app import build
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        assert app.config["max_hold_hours"] == 1.0
        assert app.engine.exit_rules.max_hold_hours == 1.0, (
            "the live ladder still sells on the two-hour clock")
        # and the dashboard reads the very object the engine decides with
        assert app.dashboard.exit_rules is app.engine.exit_rules
        assert app.dashboard.exit_rules.max_hold_hours == 1.0
    finally:
        app.close()


def test_the_rollback_was_refused_by_the_settings_bounds_or_ignored_by_the_bot():
    """Rollback needs no deploy: three settings rows put the old ladder back. They must pass
    validation AND change the configuration the bot is built from (a row outranks a default)."""
    rows = {"quick_profit_enabled": False, "target_friction_multiple": 10.0,
            "max_hold_hours": 2.0}
    ok, complaints = validate_overlay(rows, DEFAULTS)
    assert ok == rows and not complaints, complaints
    merged = apply_overlay(load_config(env={}), ok, env={})
    assert merged["quick_profit_enabled"] is False
    assert merged["target_friction_multiple"] == 10.0
    assert merged["max_hold_hours"] == 2.0


def test_a_settings_row_for_the_quick_profit_switch_was_not_a_boolean():
    ok, complaints = validate_overlay({"quick_profit_enabled": "false"}, DEFAULTS)
    assert "quick_profit_enabled" not in ok and complaints


# ------------------------------------------------------ reaching the live engine
def test_the_quick_profit_settings_never_reached_the_engines_exit_rules():
    """A key read by nothing that acts on it. Through a real ``app.build`` boot: the shipped
    defaults arrive on ``Engine.exit_rules``, and each override moves exactly its own field."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        r = app.engine.exit_rules
        assert (r.quick_profit_enabled, r.quick_profit_dollars) == (True, 12.0)
        assert r.max_hold_hours == 1.0
        assert app.config["target_friction_multiple"] == 4.0
    finally:
        app.close()

    off = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_QUICK_PROFIT_ENABLED": "false",
                 "TBOT_QUICK_PROFIT_DOLLARS": "8", "TBOT_MAX_HOLD_HOURS": "2"})
    try:
        r = off.engine.exit_rules
        assert (r.quick_profit_enabled, r.quick_profit_dollars) == (False, 8.0)
        assert r.max_hold_hours == 2.0
    finally:
        off.close()


def test_the_exit_rules_construction_reads_each_key_once_and_nothing_else_does():
    """Source check, in the manner of ``test_exit_trailing_enabled_config``: the ladder is built
    from the config in one hunk of ``app.py``."""
    import tbot.app as app_mod

    src = pathlib.Path(app_mod.__file__).read_text()
    assert 'quick_profit_enabled=bool(config["quick_profit_enabled"])' in src
    assert 'quick_profit_dollars=float(config["quick_profit_dollars"])' in src
    assert 'max_hold_hours=float(config["max_hold_hours"])' in src


# ------------------------------------------------------------- the rulebook
def test_the_rulebook_did_not_record_the_operators_override():
    """CLAUDE.md section 4's first bullet must carry one dated line recording the override:
    the multiple, the tier, the hold, the basis, and the way back. A rule silently overridden
    is worse than a rule openly amended."""
    text = (ROOT / "CLAUDE.md").read_text()
    start = text.index("## 4. Risk and money")
    end = text.index("## 5. Learning integrity")
    section = text[start:end]
    first_bullet = section[section.index("- **Cost gates everything.**"):
                           section.index("- **Account state is recomputed")]
    for needle in ("2026-10-05", "multiple is 4", "$12", "one-hour", "entry-timing.md",
                   "quick_profit_enabled", "target_friction_multiple", "max_hold_hours"):
        assert needle in first_bullet, f"{needle!r} is missing from the amended bullet"
    # and nothing else in section 4 was weakened: the other bullets are still there
    for other in ("Account state is recomputed", "A per-position limit says nothing",
                  "Limit orders only", "The simulator is pessimistic"):
        assert other in section, other


# --------------------------------------------------------------- the page
def test_the_quick_profit_reason_had_no_label_on_the_page():
    """The engine writes ``quick_profit``; ``/api/trades`` serves it as written; the page used to
    print the code bare. Every ``ExitReason`` has plain words in ONE map on the page, and every
    place that draws a sold-because goes through it."""
    html = INDEX.read_text()
    block = re.search(r"const EXIT_REASON_LABELS=\{(.*?)\};", html, re.S)
    assert block, "the page has no exit-reason map"
    labelled = dict(re.findall(r"(\w+):\"([^\"]+)\"", block.group(1)))
    for reason in ExitReason:
        assert str(reason) in labelled, f"{reason} has no words on the page"
    assert "quick profit" in labelled["quick_profit"].lower()
    # No render site prints the raw code any more.
    assert 'esc(sold.reason||"—")' not in html, "a trade row still draws the bare code"
    assert 'esc(t.closed_by||"unknown")' not in html
    assert html.count("exitReasonLabel(sold.reason)") >= 3
    assert "exitReasonLabel(t.closed_by" in html


def test_the_page_drew_the_bare_reason_code_for_a_quick_profit_trade(tmp_path):
    """The real renderers, run in node (as ``test_the_exit_arms_reader`` does): a closed trade
    whose ``why_sold.reason`` is ``quick_profit`` reads as plain English on the Trades tab, the
    Home list and the venue table, and a code the page has never heard of is shown as written."""
    from tests.page_harness import js, run_page

    out = run_page(f"""
__out = {{
  quick: exitReasonLabel("quick_profit"),
  target: exitReasonLabel("target"),
  unknown: exitReasonLabel("something_new"),
  none: exitReasonLabel(null),
  proto: exitReasonLabel("constructor"),
  every: {js([str(r) for r in ExitReason])}.map(r => [r, exitReasonLabel(r)]),
}};
""", tmp_path=tmp_path)
    assert "quick profit" in out["quick"].lower() and out["quick"] != "quick_profit"
    assert out["target"] != "target"
    assert out["unknown"] == "something_new", "an unknown code must be shown, not hidden"
    assert out["none"] == "—"
    assert out["proto"] == "constructor", "a prototype name is not a label"
    for code, words in out["every"]:
        assert words != code, f"{code} is drawn bare"
