"""OPERATOR-MANUAL-CLOSE: the configuration side (``manual_close_enabled``, paper only).

Each test is named after the mistake it prevents, matching the pattern
``tests/test_macd_rsi_watch_config.py`` already uses for a sibling override.
"""
from __future__ import annotations

import os

import pytest

from tbot.config import (
    DEFAULTS,
    MANUAL_CLOSE_PINNED,
    MANUAL_CLOSE_ROLLBACK,
    PROD_PINNED,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)

SWITCH = "manual_close_enabled"
PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_switch_ships_on_for_paper():
    assert DEFAULTS[SWITCH] is True


def test_the_pin_and_rollback_are_both_false_and_disjoint_from_prod_pinned():
    assert MANUAL_CLOSE_PINNED == {SWITCH: False}
    assert MANUAL_CLOSE_ROLLBACK == {SWITCH: False}
    assert set(MANUAL_CLOSE_PINNED).isdisjoint(PROD_PINNED)


@pytest.mark.parametrize("asked", [True, False])
def test_manual_close_was_not_left_on_with_real_money_credentials(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the switch OFF through all doors, whatever a row or a
    line says. A manual close causes a real order; this is the same pin shape every other
    paper-only override in CLAUDE.md section 4/5 already uses."""
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
               {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[SWITCH] is False, env
        line = {**env, "TBOT_MANUAL_CLOSE_ENABLED": str(asked).lower()}
        assert load_config(env=line)[SWITCH] is False, line
    paper = load_config(env={})
    for odd in (1, 0, "true", "false", 1.0):
        assert enforce_profile({**paper, SWITCH: odd}, dict(PROD))[SWITCH] is False, odd


def test_the_rollback_row_survives_a_bare_config_sync_apply():
    """``manual_close_enabled`` false is a row to KEEP, not clear: the key is new, so no old
    default can have seeded a stale False, and deleting it would re-seed True under the
    operator's own rollback."""
    kept = standing_rollback_rows(DEFAULTS, {SWITCH: False})
    assert SWITCH in kept


def test_a_non_bool_row_does_not_fool_the_rollback_check():
    """Judged with ``is``, like every sibling override: a `0` must not be read as the rollback,
    the same mistake a bare ``==`` would make against a bool."""
    kept = standing_rollback_rows(DEFAULTS, {SWITCH: 0})
    assert SWITCH not in kept
