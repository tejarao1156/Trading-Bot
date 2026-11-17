"""LEARNING-LOOP: the configuration side of the two new switches (17 Nov 2026).

``rule_loop_enabled`` -- the nightly learning loop (T3.4). ON on paper, pinned OFF on a prod
profile or any real-money venue's credentials (``RULE_LOOP_PINNED``).

``rule_promotion_gate_enabled`` -- the Apply gate (T3.6). ON for every profile. Being off on
paper only removes a restriction (Apply then works as it did before 17 Nov 2026), so paper may
lift it; a prod profile is held ON (``RULE_PROMOTION_GATE_PINNED``), and prod refuses Apply
anyway.

Each test is named after the mistake it prevents, in the pattern of
``tests/test_manual_close_config.py``.
"""
from __future__ import annotations

import os

import pytest

import tbot.config as config_module
from tbot.config import (
    DEFAULTS,
    PROD_PINNED,
    RULE_LOOP_PINNED,
    RULE_LOOP_ROLLBACK,
    RULE_PROMOTION_GATE_PINNED,
    RULE_PROMOTION_GATE_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.storage.config_table import validate_overlay

LOOP = "rule_loop_enabled"
GATE = "rule_promotion_gate_enabled"
PROD = {"TBOT_PROFILE": "prod"}
REAL_MONEY_ENVS = (
    dict(PROD),
    {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
    {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"},
    {"TBOT_PROFILE": "production"},
)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ------------------------------------------------------------------ the defaults
def test_both_switches_ship_on_for_paper():
    assert DEFAULTS[LOOP] is True
    assert DEFAULTS[GATE] is True
    paper = load_config(env={"TBOT_PROFILE": "paper"})
    assert paper[LOOP] is True and paper[GATE] is True


def test_the_pins_and_rollbacks_have_the_documented_shape():
    assert RULE_LOOP_PINNED == {LOOP: False}
    assert RULE_LOOP_ROLLBACK == {LOOP: False}
    assert RULE_PROMOTION_GATE_PINNED == {GATE: True}
    assert RULE_PROMOTION_GATE_ROLLBACK == {GATE: False}
    for pinned in (RULE_LOOP_PINNED, RULE_PROMOTION_GATE_PINNED):
        assert set(pinned).isdisjoint(PROD_PINNED)


def test_a_new_constant_was_left_out_of_the_public_list():
    for name in ("RULE_LOOP_PINNED", "RULE_LOOP_ROLLBACK", "RULE_PROMOTION_GATE_PINNED",
                 "RULE_PROMOTION_GATE_ROLLBACK", "RULE_LOOP_SWITCHES"):
        assert name in config_module.__all__, name


def test_a_bool_switch_had_a_bounds_entry_it_cannot_use():
    """A bool has no BOUNDS entry; it is type-checked against DEFAULTS (plan section 7, rule 6)."""
    from tbot.storage.config_table import BOUNDS

    assert LOOP not in BOUNDS and GATE not in BOUNDS
    for key in (LOOP, GATE):
        accepted, complaints = validate_overlay({key: False}, DEFAULTS)
        assert accepted == {key: False} and not complaints, (key, complaints)
        for odd in (1, 0, "false", None):
            accepted, complaints = validate_overlay({key: odd}, DEFAULTS)
            assert accepted == {} and complaints, (key, odd)


# ------------------------------------------------------------- rule_loop_enabled on prod
@pytest.mark.parametrize("asked", [True, False])
def test_the_loop_was_left_on_with_real_money_credentials(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the loop OFF through every door, whatever a row or a
    line says."""
    for env in REAL_MONEY_ENVS:
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[LOOP] is False, env
        line = {**env, "TBOT_RULE_LOOP_ENABLED": str(asked).lower()}
        assert load_config(env=line)[LOOP] is False, line
    paper = load_config(env={})
    for odd in (1, 0, "true", "false", 1.0, None):
        assert enforce_profile({**paper, LOOP: odd}, dict(PROD))[LOOP] is False, odd


def test_a_settings_row_put_the_loop_back_on_for_prod():
    """`enforce_profile` runs after the table: a row of True does not survive it."""
    prod = load_config(env=PROD)
    assert enforce_profile({**prod, LOOP: True}, dict(PROD))[LOOP] is False


def test_paper_can_turn_the_loop_off_by_line_and_by_row():
    assert load_config(env={"TBOT_RULE_LOOP_ENABLED": "false"})[LOOP] is False
    paper = load_config(env={})
    assert enforce_profile({**paper, LOOP: False}, {})[LOOP] is False


# -------------------------------------------------------- rule_promotion_gate_enabled
def test_the_gate_was_lifted_on_a_prod_profile_by_a_row_or_a_line():
    """Prod holds the gate ON, whatever a row or a line says. Judged with `is not`, so a `1`
    (which `==` calls True), a string or None is replaced with the real boolean."""
    for env in REAL_MONEY_ENVS:
        cfg = load_config(env=env)
        assert cfg[GATE] is True, env
        assert load_config(env={**env, "TBOT_RULE_PROMOTION_GATE_ENABLED": "false"})[GATE] is True
    paper = load_config(env={})
    for odd in (False, 0, 1, "false", "true", None):
        assert enforce_profile({**paper, GATE: odd}, dict(PROD))[GATE] is True, odd


def test_paper_can_lift_the_gate_and_says_it_removes_a_restriction():
    """The one switch that is True on every profile and may be turned off on paper: off only
    takes a restriction away (Apply returns to its pre-17 Nov behaviour)."""
    assert load_config(env={"TBOT_RULE_PROMOTION_GATE_ENABLED": "false"})[GATE] is False
    paper = load_config(env={})
    assert enforce_profile({**paper, GATE: False}, {})[GATE] is False


# ----------------------------------------------------------------- the rollback rows
def test_the_rollback_rows_survive_a_bare_config_sync_apply():
    """Both rollbacks are a row of False to KEEP, not clear: both keys are NEW, so no old
    default can have seeded a stale False, and deleting the row would re-seed True under the
    operator's rollback."""
    assert LOOP in standing_rollback_rows(DEFAULTS, {LOOP: False})
    assert GATE in standing_rollback_rows(DEFAULTS, {GATE: False})


def test_a_row_that_is_not_the_rollback_is_not_kept():
    assert LOOP not in standing_rollback_rows(DEFAULTS, {LOOP: True})
    assert GATE not in standing_rollback_rows(DEFAULTS, {GATE: True})


def test_a_non_bool_row_does_not_fool_the_rollback_check():
    """Judged with ``is``: a `0` is not the operator going back, the mistake a bare ``==``
    makes against a bool."""
    assert LOOP not in standing_rollback_rows(DEFAULTS, {LOOP: 0})
    assert GATE not in standing_rollback_rows(DEFAULTS, {GATE: 0})


def test_a_bare_apply_would_not_delete_either_rollback_row():
    from tbot.storage import config_sync

    notes = config_sync._notes({LOOP: False, GATE: False}, {})
    assert not [n for n in notes if "bare --apply deletes" in n], notes


# ----------------------------------------------------------- the one list of the two
def test_the_two_switches_are_one_list_the_boot_line_reads():
    assert config_module.RULE_LOOP_SWITCHES == (LOOP, GATE)
    assert set(config_module.RULE_LOOP_SWITCHES) <= set(DEFAULTS)
