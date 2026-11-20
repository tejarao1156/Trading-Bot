"""N16 (the Sell button acts at once, 20 Nov 2026): the configuration side of ``manual_close_fast_lane``.

The switch turns on four things together: the loop's one-second poll of the Sell request table, the
engine's exit-only pass, the engine's top-of-exit-stage refresh of the request set, and the in-cycle
held read of a Sell lot. A pass sends a real order, so the switch is paper only and enforced at every
door, the pattern of ``tests/test_manual_close_config.py`` (``manual_close_enabled``, the switch it
sits beside).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import os

import pytest

from tbot.config import (
    DEFAULTS,
    MANUAL_CLOSE_FAST_LANE_PINNED,
    MANUAL_CLOSE_FAST_LANE_ROLLBACK,
    MANUAL_CLOSE_PINNED,
    PROD_PINNED,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)

SWITCH = "manual_close_fast_lane"
PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_fast_lane_ships_on_for_paper():
    """The operator's word was "It has to be instant" (20 Nov 2026 plan, N16): the shipped paper
    default is ON, and the paper profile reads it ON."""
    assert DEFAULTS[SWITCH] is True
    assert load_config(env={})[SWITCH] is True


def test_the_pin_and_rollback_are_false_and_disjoint_from_the_sibling_pins():
    assert MANUAL_CLOSE_FAST_LANE_PINNED == {SWITCH: False}
    assert MANUAL_CLOSE_FAST_LANE_ROLLBACK == {SWITCH: False}
    assert set(MANUAL_CLOSE_FAST_LANE_PINNED).isdisjoint(PROD_PINNED)
    assert set(MANUAL_CLOSE_FAST_LANE_PINNED).isdisjoint(MANUAL_CLOSE_PINNED)


@pytest.mark.parametrize("asked", [True, False])
def test_the_prod_profile_ran_the_fast_lane(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the switch OFF at every door, whatever a row or a line says:
    the environment, the settings table and ``enforce_profile`` called again (the boot's own path).
    Judged with ``is not``: a ``1``, a string or ``None`` is replaced by the real boolean."""
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
               {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[SWITCH] is False, env
        line = {**env, "TBOT_MANUAL_CLOSE_FAST_LANE": str(asked).lower()}
        assert load_config(env=line)[SWITCH] is False, line
    paper = load_config(env={})
    for odd in (True, 1, 0, "true", "false", 1.0, None):
        assert enforce_profile({**paper, SWITCH: odd}, dict(PROD))[SWITCH] is False, odd


def test_a_settings_row_reached_the_prod_profile_past_the_pin():
    """The settings table is read AFTER the environment, and ``enforce_profile`` runs again over its
    result (the boot's own path): a row that says true on a prod profile is replaced."""
    cfg = enforce_profile({**load_config(env=dict(PROD)), SWITCH: True}, dict(PROD))
    assert cfg[SWITCH] is False


def test_the_paper_profile_lost_the_switch_to_the_pin():
    """The pin is a prod pin: paper keeps whatever it was set to, including the rollback row."""
    paper = load_config(env={})
    assert enforce_profile({**paper, SWITCH: True}, {})[SWITCH] is True
    assert enforce_profile({**paper, SWITCH: False}, {})[SWITCH] is False
    assert load_config(env={"TBOT_MANUAL_CLOSE_FAST_LANE": "false"})[SWITCH] is False


def test_the_rollback_row_did_not_survive_a_bare_config_sync_apply():
    """``manual_close_fast_lane`` false is a row to KEEP, not clear: the key is new, so no old
    default can have seeded a stale False, and deleting it would re-seed True under the operator's
    own rollback."""
    kept = standing_rollback_rows(DEFAULTS, {SWITCH: False})
    assert SWITCH in kept


def test_a_non_bool_row_was_read_as_the_rollback():
    """Judged with ``is``, like every sibling override: a ``0`` must not be read as the operator
    going back, the mistake a bare ``==`` would make against a bool."""
    kept = standing_rollback_rows(DEFAULTS, {SWITCH: 0})
    assert SWITCH not in kept
    assert SWITCH not in standing_rollback_rows(DEFAULTS, {SWITCH: True})
