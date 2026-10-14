"""HELD-WATCH-A, the four keys: every door, and every door a prod host could use.

``held_watch_mode`` accepts ``off`` and ``publish`` and nothing else. ``act`` is the name part B
will give the engine acting on a tick; it is not built, so it is refused BY NAME at every door and
is never read as ``publish`` (the nearest thing that exists). A prod profile may switch the watch
off (a rollback must work there) but never runs beyond ``publish``, never polls faster than the
paper default and never asks for more than twelve requests a minute.
"""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from tbot.app import HELD_WATCH_KEYS, _build_held_watch, _report_held_watch
from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    ENV_RANGES,
    HELD_WATCH_ACT_REFUSAL,
    HELD_WATCH_MODES,
    HELD_WATCH_RANGES,
    PROD_HELD_WATCH,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, value_sources
from tbot.storage.config_table import BOUNDS, FORMATS, validate_overlay
from tests.test_config_sync import _Rows, _Table

PROD = {"TBOT_PROFILE": "prod"}
KEY = "held_watch_mode"


# ===================================================== act was accepted before it existed
def test_held_watch_mode_act_was_accepted_before_it_was_built(caplog):
    """The mistake this guards: a mode that exists as a SPELLING and not in the code. ``act`` is
    refused at the settings-row door, the environment door, the prod clamp and the builder, with
    the same words, and at none of them is it read as ``publish``."""
    # 1. A settings row.
    accepted, complaints = validate_overlay({KEY: "act"}, DEFAULTS)
    assert accepted == {}
    assert complaints and HELD_WATCH_ACT_REFUSAL in complaints[0], complaints
    assert HELD_WATCH_ACT_REFUSAL == "act is not built yet"
    for good in ("off", "publish"):
        assert validate_overlay({KEY: good}, DEFAULTS)[0] == {KEY: good}
    for bad in ("ACT", "Publish", "", "on", "true", 1, True, None):
        assert validate_overlay({KEY: bad}, DEFAULTS)[0] == {}, bad

    # 2. The environment: refused at ERROR in the same words, and the watch is OFF -- never
    #    `publish`, which is what the shipped default would otherwise have said.
    with caplog.at_level(logging.ERROR):
        cfg = load_config({"TBOT_HELD_WATCH_MODE": "act"})
    assert cfg[KEY] == "off", f"act was read as {cfg[KEY]!r}"
    assert any(HELD_WATCH_ACT_REFUSAL in r.getMessage() for r in caplog.records
               if r.levelno >= logging.ERROR), "the refusal was not said at ERROR"
    assert load_config({"TBOT_HELD_WATCH_MODE": "Publish"})[KEY] == "publish"
    assert load_config({"TBOT_HELD_WATCH_MODE": " off "})[KEY] == "off"
    assert load_config({"TBOT_HELD_WATCH_MODE": "bogus"})[KEY] == "off"
    assert load_config({})[KEY] == "publish"

    # 3. A prod profile, through each of its doors.
    assert load_config({**PROD, "TBOT_HELD_WATCH_MODE": "act"})[KEY] == "off"
    assert enforce_profile({**DEFAULTS, KEY: "act"}, PROD)[KEY] == "off"
    merged = apply_overlay(load_config(PROD), {KEY: "act"}, env=PROD)
    assert merged[KEY] == "off"
    # and a paper host that somehow holds `act` in its config dict is not clamped silently:
    assert enforce_profile({**DEFAULTS, KEY: "act"}, {})[KEY] == "act"

    # 4. The builder: a mode this build does not have builds no watch.
    assert _build_held_watch({**DEFAULTS, KEY: "act", "data_dir": "/tmp/x"},
                             SimpleNamespace(refresh=lambda *a, **k: None),
                             read_only=False) is None


def test_the_mode_has_two_values_and_the_default_is_one_of_them():
    assert HELD_WATCH_MODES == ("off", "publish")
    assert DEFAULTS[KEY] == "publish"
    assert FORMATS[KEY][0](DEFAULTS[KEY]) is True
    assert FORMATS[KEY][0]("act") is False
    assert HELD_WATCH_ACT_REFUSAL in FORMATS[KEY][1]


# ======================================================================== the bounds
def test_every_bound_of_the_watch_admits_its_shipped_default_and_the_way_back():
    for key, (low, high) in HELD_WATCH_RANGES.items():
        assert low <= DEFAULTS[key] <= high, key
        assert BOUNDS[key] == ENV_RANGES[key] == (low, high), (
            f"{key}: the two doors were given different bounds")
    assert DEFAULTS["held_watch_seconds"] == 5.0
    assert DEFAULTS["held_watch_max_requests_per_60s"] == 12
    assert DEFAULTS["held_watch_suspend_warm"] is True
    for key in HELD_WATCH_KEYS:
        assert f"TBOT_{key.upper()}" in ENV_OVERRIDES


@pytest.mark.parametrize("key,value", [
    ("held_watch_seconds", 1.9), ("held_watch_seconds", 30.1), ("held_watch_seconds", 0.0),
    ("held_watch_seconds", -5.0), ("held_watch_seconds", float("nan")),
    ("held_watch_max_requests_per_60s", 5), ("held_watch_max_requests_per_60s", 25),
    ("held_watch_max_requests_per_60s", 0), ("held_watch_max_requests_per_60s", 12.5),
    ("held_watch_suspend_warm", "yes"), ("held_watch_suspend_warm", 1),
])
def test_a_row_outside_the_watch_s_bounds_was_accepted(key, value):
    accepted, complaints = validate_overlay({key: value}, DEFAULTS)
    assert accepted == {} and complaints, (key, value)


@pytest.mark.parametrize("key,value", [
    ("held_watch_seconds", 2.0), ("held_watch_seconds", 30.0),
    ("held_watch_max_requests_per_60s", 6), ("held_watch_max_requests_per_60s", 24),
    ("held_watch_suspend_warm", False),
])
def test_a_row_inside_the_watch_s_bounds_was_refused(key, value):
    assert validate_overlay({key: value}, DEFAULTS)[0] == {key: value}


def test_an_environment_value_outside_the_watch_s_bounds_was_accepted(caplog):
    """The environment door had no bounds for these until they were declared once and read by
    both: ``TBOT_HELD_WATCH_SECONDS=0.1`` is a poll that spends the whole window."""
    with caplog.at_level(logging.ERROR):
        assert load_config({"TBOT_HELD_WATCH_SECONDS": "0.1"})["held_watch_seconds"] == 5.0
        assert load_config({"TBOT_HELD_WATCH_SECONDS": "99"})["held_watch_seconds"] == 5.0
        assert load_config(
            {"TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "60"}
        )["held_watch_max_requests_per_60s"] == 12
    assert load_config({"TBOT_HELD_WATCH_SECONDS": "2"})["held_watch_seconds"] == 2.0
    assert load_config(
        {"TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "24"}
    )["held_watch_max_requests_per_60s"] == 24
    assert load_config({"TBOT_HELD_WATCH_SUSPEND_WARM": "false"})[
        "held_watch_suspend_warm"] is False


# ============================================================ one test per prod door
def test_a_prod_host_polled_faster_than_the_paper_default():
    """Three doors, as every paper-only key has: ``load_config`` (the environment),
    ``enforce_profile`` called again after the settings table, and a settings row through
    ``apply_overlay``. Paper keeps the operator's two seconds."""
    floor = PROD_HELD_WATCH["seconds_floor"]
    assert floor == 5.0
    assert load_config({**PROD, "TBOT_HELD_WATCH_SECONDS": "2"})["held_watch_seconds"] == floor
    assert enforce_profile({**DEFAULTS, "held_watch_seconds": 2.0},
                           PROD)["held_watch_seconds"] == floor
    assert enforce_profile({**DEFAULTS, "held_watch_seconds": float("nan")},
                           PROD)["held_watch_seconds"] == floor
    row = apply_overlay(load_config(PROD), {"held_watch_seconds": 3.0}, env=PROD)
    assert row["held_watch_seconds"] == floor
    # slower is tighter and stands; paper is never clamped
    assert load_config({**PROD, "TBOT_HELD_WATCH_SECONDS": "20"})["held_watch_seconds"] == 20.0
    assert load_config({"TBOT_HELD_WATCH_SECONDS": "2"})["held_watch_seconds"] == 2.0


def test_a_prod_host_asked_for_more_than_twelve_requests_a_minute():
    ceiling = PROD_HELD_WATCH["max_requests_ceiling"]
    key = "held_watch_max_requests_per_60s"
    assert ceiling == 12
    assert load_config({**PROD, "TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "24"})[key] == ceiling
    assert enforce_profile({**DEFAULTS, key: 24}, PROD)[key] == ceiling
    assert enforce_profile({**DEFAULTS, key: float("nan")}, PROD)[key] == ceiling
    assert apply_overlay(load_config(PROD), {key: 20}, env=PROD)[key] == ceiling
    assert load_config({**PROD, "TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "8"})[key] == 8
    assert load_config({"TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "24"})[key] == 24


def test_a_prod_host_could_not_turn_the_watch_off():
    """The mode is ORDERED, not pinned: prod holds `publish` as its ceiling and `off` is the
    rollback, which must work on a real-money host too."""
    assert load_config(PROD)[KEY] == "publish"
    assert load_config({**PROD, "TBOT_HELD_WATCH_MODE": "off"})[KEY] == "off"
    assert enforce_profile({**DEFAULTS, KEY: "off"}, PROD)[KEY] == "off"
    assert apply_overlay(load_config(PROD), {KEY: "off"}, env=PROD)[KEY] == "off"
    assert PROD_HELD_WATCH["mode_ceiling"] == "publish"


def test_a_real_money_venue_ran_the_watch_at_the_paper_numbers(caplog):
    """A real-money venue's credentials force prod whatever ``TBOT_PROFILE`` says, and the
    watch's numbers follow the profile, not the variable."""
    with caplog.at_level(logging.WARNING):
        cfg = load_config({"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "U1234567",
                           "TBOT_HELD_WATCH_SECONDS": "2",
                           "TBOT_HELD_WATCH_MAX_REQUESTS_PER_60S": "24"})
    assert cfg["profile"] == "prod"
    assert cfg["held_watch_seconds"] == 5.0
    assert cfg["held_watch_max_requests_per_60s"] == 12


# ================================================================== the rollback row
def test_the_watch_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default is `publish`, so the documented way back is a ROW at `off` -- and a
    bare ``config_sync --apply`` deletes every disagreeing row, which re-seeds `publish` under the
    operator's rollback (QUICK-PROFIT-2 F9, in a new key)."""
    rows = {KEY: "off"}
    config = load_config(env={})
    assert standing_rollback_rows(config, rows) == {KEY}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift
    assert standing_rollback_rows(config, {KEY: "publish"}) == frozenset()


# ============================================================ the boot line says it
def test_the_boot_line_named_the_value_and_the_source_of_every_key(caplog):
    env = {"TBOT_HELD_WATCH_MODE": "off"}
    built_in = dict(load_config(env))          # what `build` calls `_built_in`: env applied
    rows = {"held_watch_seconds": 8.0}
    config = {**built_in, **rows}
    with caplog.at_level(logging.INFO, logger="tbot"):
        _report_held_watch(config, built_in, rows, env, None,
                           builder_present=True, read_only=False)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "held watch: OFF" in text and "held_watch_mode is off" in text
    for key in HELD_WATCH_KEYS:
        assert f"{key}=" in text, f"the boot line does not name {key}"
    assert "[environment]" in text and "[settings row" in text and "[default]" in text

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot"):
        _report_held_watch(config, built_in, rows, {}, SimpleNamespace(
            seconds=8.0, max_requests_per_60s=12, suspend_warm=True),
            builder_present=True, read_only=False)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "held watch: ON, publish only" in text and "places no order" in text
    assert "Rollback: set held_watch_mode to off" in text


def test_the_boot_said_why_the_watch_was_not_running(caplog):
    built_in = dict(load_config({}))
    for kwargs, expect in (
            (dict(builder_present=False, read_only=False), "no Webull chain builder"),
            (dict(builder_present=True, read_only=True), "reporting process")):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="tbot"):
            _report_held_watch(built_in, built_in, {}, {}, None, **kwargs)
        assert expect in "\n".join(r.getMessage() for r in caplog.records), expect


def test_a_reporting_process_read_a_venue_the_service_was_limited_on(tmp_path: Path):
    """A ``--status`` build beside the live bot holds no watch and so reads nothing."""
    cfg = {**DEFAULTS, "data_dir": str(tmp_path)}
    builder = SimpleNamespace(refresh=lambda *a, **k: None)
    assert _build_held_watch(cfg, builder, read_only=True) is None
    assert _build_held_watch(cfg, None, read_only=False) is None
    watch = _build_held_watch(cfg, builder, read_only=False)
    assert watch is not None and watch.mode == "publish" and watch.seconds == 5.0
    assert watch.recorder is not None
    assert _build_held_watch({**cfg, KEY: "off"}, builder, read_only=False) is None


def test_the_value_sources_of_the_watch_keys_are_the_ones_the_loader_reports():
    built_in = dict(load_config({}))
    src = value_sources(HELD_WATCH_KEYS, built_in, {"held_watch_seconds": 8.0},
                        env={"TBOT_HELD_WATCH_MODE": "off"})
    assert src[KEY] == "environment"
    assert src["held_watch_seconds"].startswith("settings row")
    assert src["held_watch_suspend_warm"] == "default"


def test_the_new_switch_had_no_description(tmp_path):
    """``/api/switches`` lists every boolean key; a key with no sentence reads "no description has
    been written for this switch yet". The page is where the operator learns what a switch does."""
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    cfg = {**DEFAULTS, "data_dir": str(tmp_path)}
    body = TestClient(create_app(DashboardState(config=cfg))).get("/api/switches").json()
    row = next(r for r in body["rows"] if r["name"] == "held_watch_suspend_warm")
    assert "no description" not in row["what"], row["what"]
    assert row["state"] == "ON" and row["default"] == "ON"
    assert "places no order" in row["what"]
    assert row["change_line"] == "TBOT_HELD_WATCH_SUSPEND_WARM=false"
    # The mode is text, not a switch: it is not offered as one.
    assert all(r["name"] != KEY for r in body["rows"])
