"""QUICK-PROFIT-2, F7 and F8: the override is paper-only, and every door has the same bounds.

The operator's 5 Oct 2026 override (CLAUDE.md section 4: cost-gate multiple 4, a $12 quick-profit
tier, a one-hour hold) is on PAPER money. The first build tied it to nothing: a real-money
host ran it, and an environment line could set values the settings table refuses.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import logging
import tempfile

import pytest

from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    PROD_FLOORS,
    PROD_PINNED,
    QUICK_PROFIT_RANGES,
    QUICK_PROFIT_ROLLBACK,
    load_config,
)
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS

PROD = {"TBOT_PROFILE": "prod"}
OVERRIDE_ROWS = {"quick_profit_enabled": True, "target_friction_multiple": 4.0,
                 "max_hold_hours": 1.0}


# ------------------------------------------------------------------------- F7
def test_a_prod_host_ran_the_papers_cost_gate_override():
    """The reproduction: ``load_config(env={'TBOT_PROFILE': 'prod'})`` gave multiple 4.0, the
    tier ON and a one-hour hold. Prod runs the pre-override cost gate and ladder."""
    cfg = load_config(env=dict(PROD))
    assert cfg["profile"] == "prod"
    assert cfg["target_friction_multiple"] >= 10.0
    assert cfg["quick_profit_enabled"] is False
    assert cfg["max_hold_hours"] == 2.0


def test_the_paper_profile_kept_the_override_the_prod_clamp_was_added_beside():
    """The counter-case: nothing about paper moved."""
    cfg = load_config(env={})
    assert cfg["profile"] == "paper"
    assert (cfg["target_friction_multiple"], cfg["quick_profit_enabled"],
            cfg["max_hold_hours"], cfg["quick_profit_dollars"]) == (4.0, True, 1.0, 12.0)


def test_a_real_money_venue_credential_left_the_paper_override_running():
    """The dangerous direction is not 'prod by accident' but real money under paper limits: a
    venue's credentials force prod whatever ``TBOT_PROFILE`` says, and the override goes with it."""
    cfg = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert cfg["profile"] == "prod"
    assert cfg["target_friction_multiple"] >= 10.0
    assert cfg["quick_profit_enabled"] is False
    assert cfg["max_hold_hours"] == 2.0


@pytest.mark.parametrize("line, key, expected", [
    ({"TBOT_TARGET_FRICTION_MULTIPLE": "4"}, "target_friction_multiple", 10.0),
    ({"TBOT_TARGET_FRICTION_MULTIPLE": "3"}, "target_friction_multiple", 10.0),
    ({"TBOT_QUICK_PROFIT_ENABLED": "true"}, "quick_profit_enabled", False),
    ({"TBOT_MAX_HOLD_HOURS": "1"}, "max_hold_hours", 2.0),
    ({"TBOT_MAX_HOLD_HOURS": "0.5"}, "max_hold_hours", 2.0),
])
def test_an_explicit_environment_line_put_the_override_back_on_a_prod_host(line, key, expected):
    cfg = load_config(env={**PROD, **line})
    assert cfg[key] == expected


def test_prod_kept_a_stricter_multiple_than_its_floor():
    """A floor, not a setting: asking for more caution is kept."""
    assert load_config(env={**PROD, "TBOT_TARGET_FRICTION_MULTIPLE": "15"}
                       )["target_friction_multiple"] == 15.0


def test_a_settings_row_put_the_papers_override_back_on_a_prod_host():
    """The shared table is the other door, and it is applied after the environment. Rows for
    all three keys, on a prod host, change nothing."""
    prod = load_config(env=dict(PROD))
    merged = apply_overlay(prod, dict(OVERRIDE_ROWS), env=dict(PROD))
    assert merged["target_friction_multiple"] >= 10.0
    assert merged["quick_profit_enabled"] is False
    assert merged["max_hold_hours"] == 2.0
    # and the same rows on paper are obeyed: the override is the paper account's own
    paper = apply_overlay(load_config(env={}), {"target_friction_multiple": 6.0}, env={})
    assert paper["target_friction_multiple"] == 6.0


def test_the_prod_pins_and_floors_come_from_the_documented_rollback():
    """One definition of 'the way it was', so the prod clamp and the rollback cannot differ."""
    assert set(PROD_FLOORS) == {"target_friction_multiple"}
    assert PROD_FLOORS["target_friction_multiple"] == (
        QUICK_PROFIT_ROLLBACK["target_friction_multiple"])
    # `loser_cut_enabled` joined on 13 Oct 2026 (STACK-1 / DYN-LITE): the same mechanism, a new
    # paper-only switch. It is not a QUICK-PROFIT rollback value and is not in the rollback.
    # `entry_decay_horizon_hours` joined on 13 Oct 2026 (DECAY-HORIZON): the paper account's
    # one-hour entry decay horizon is paper-only, and prod keeps the two hours the filters were
    # derived on. It is the ladder's pre-override hold taken from the rollback, never a copy.
    # `giveback_enabled`, `stop_fraction` and `exit_trend_mode` joined on 13 Oct 2026
    # (PROFIT-TURN): the give-back rung, the 25% stop and the chart-reading exit are the paper
    # account's own decision; prod keeps the ladder it was measured on (no give-back, the ladder's
    # own 0.50 stop, no chart-reading exit). Their values come from `PROFIT_TURN_ROLLBACK` /
    # `TREND_ROLLBACK`, never a second literal (tests/test_profit_turn.py has the doors).
    # `quick_profit_fraction` joined on 19 Oct 2026 (FRIDAY-MODE): a take-profit that scales with
    # the price paid is the paper account's own decision; prod keeps the flat tier (zero), taken
    # from `PRE_FRIDAY`, never a second literal (tests/test_friday_mode_take_profit.py has the doors).
    # `news_cluster_enabled` joined on 2 Nov 2026 (SENSITIVITY-1102-NEWS): running on the chart
    # alone is the paper account's own experiment; prod keeps every path tried, news first, which
    # is the pre-override `True` -- the one pin in this dict that is not a conservative `False` or
    # an old literal, because `True` already IS what prod ran before this key existed.
    assert PROD_PINNED == {"quick_profit_enabled": False, "max_hold_hours": 2.0,
                           "loser_cut_enabled": False, "entry_decay_horizon_hours": 2.0,
                           "giveback_enabled": False, "stop_fraction": 0.50,
                           "exit_trend_mode": "off", "quick_profit_fraction": 0.0,
                           "news_cluster_enabled": True}
    assert PROD_PINNED["entry_decay_horizon_hours"] == QUICK_PROFIT_ROLLBACK["max_hold_hours"]
    assert dict(QUICK_PROFIT_ROLLBACK) == {
        "quick_profit_enabled": False, "target_friction_multiple": 10.0, "max_hold_hours": 2.0}


def test_a_prod_host_kept_the_news_path_on():
    """SENSITIVITY-1102-NEWS: running on the chart alone is the paper account's own
    experiment. A prod profile, or any real-money venue's credentials, keeps
    `news_cluster_enabled` True whatever a row or a line says -- the same mechanism, and the
    same test shape, as `test_a_prod_host_ran_the_papers_cost_gate_override` above."""
    cfg = load_config(env={**PROD, "TBOT_NEWS_CLUSTER_ENABLED": "false"})
    assert cfg["profile"] == "prod"
    assert cfg["news_cluster_enabled"] is True
    # The counter-case: paper obeys the same line.
    paper = load_config(env={"TBOT_NEWS_CLUSTER_ENABLED": "false"})
    assert paper["news_cluster_enabled"] is False


def test_a_prod_application_was_built_with_the_papers_exit_ladder():
    """Through the boot, not the function: the engine's ``ExitRules`` and R6's multiple."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_PROFILE": "prod",
                 "TBOT_DRY_RUN": "true"})
    try:
        r = app.engine.exit_rules
        assert r.quick_profit_enabled is False
        assert r.max_hold_hours == 2.0
        assert app.config["target_friction_multiple"] >= 10.0
    finally:
        app.close()


# ------------------------------------------------------------------------- F8
@pytest.mark.parametrize("env_name, key, bad", [
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "0.5"),
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "4.99"),
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "40.01"),
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "1000"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "99"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "0.25"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "4.01"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "1"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "2.9"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "30.1"),
])
def test_an_environment_value_outside_the_bounds_was_accepted(env_name, key, bad, caplog):
    """``TBOT_QUICK_PROFIT_DOLLARS=0.5`` (a take-profit that nets under the fee) and
    ``TBOT_MAX_HOLD_HOURS=99`` loaded without a word while the same values in a settings row
    were refused. Refused loudly -- ERROR, naming the variable -- and the default stands."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env={env_name: bad})
    assert cfg[key] == DEFAULTS[key], f"{env_name}={bad} was obeyed"
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR and env_name in r.getMessage()]
    assert errors, "the refusal was not said at ERROR"


@pytest.mark.parametrize("env_name, key, good", [
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "5"),
    ("TBOT_QUICK_PROFIT_DOLLARS", "quick_profit_dollars", "40"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "0.5"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "4"),
    ("TBOT_MAX_HOLD_HOURS", "max_hold_hours", "2"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "3"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "10"),
    ("TBOT_TARGET_FRICTION_MULTIPLE", "target_friction_multiple", "30"),
])
def test_an_environment_value_inside_the_bounds_was_refused(env_name, key, good):
    """The counter-case, ends included, and the documented rollback values among them."""
    assert load_config(env={env_name: good})[key] == float(good)


def test_the_environment_and_the_settings_table_were_given_different_bounds():
    """One declaration, two doors: a drift between them is how a value is legal by one road and
    refused by the other."""
    for key, bounds in QUICK_PROFIT_RANGES.items():
        assert ENV_RANGES[key] == bounds == BOUNDS[key], key


def test_the_rollback_values_are_inside_the_bounds_of_both_doors():
    """The way back must never be a value the bounds refuse."""
    for key, value in QUICK_PROFIT_RANGES.items():
        if key in QUICK_PROFIT_ROLLBACK:
            low, high = value
            assert low <= QUICK_PROFIT_ROLLBACK[key] <= high, key


# --------------------------------------------------------------- the rulebook
def test_the_rulebook_promised_a_hard_hour_and_did_not_say_paper_only_is_enforced():
    """CLAUDE.md section 4's first bullet is read by the next person to touch the gate. It said
    "one-hour hold", which the trend extension carries to four hours; it said "paper account
    only" with nothing enforcing it; it gave the rollback as values and not as rows to SET; and
    it did not say in what order to deploy. Each is a sentence a reader acts on."""
    import pathlib

    text = (pathlib.Path(__file__).resolve().parents[1] / "CLAUDE.md").read_text()
    section = text[text.index("## 4. Risk and money"):text.index("## 5. Learning integrity")]
    bullet = section[section.index("- **Cost gates everything.**"):
                     section.index("- **Account state is recomputed")]
    flat = " ".join(bullet.split())
    for needle in (
        "hold *limit*, not a hard cap",          # (the hour is carried to the ceiling)
        "4-hour ceiling",
        "$3.00 a contract",                      # (the effective ceiling, stated)
        "ERROR below $2.00",
        "Paper only, and enforced",              # (and what that means)
        "two-hour hold",
        "rows to **set**, not rows to clear",    # (the rollback)
        "bare `config_sync --apply`",
        "Deployment order",
        "clear the old `target_friction_multiple` row by name",
        "then start the new process",
    ):
        assert needle in flat, f"{needle!r} is missing from the cost-gate bullet"
