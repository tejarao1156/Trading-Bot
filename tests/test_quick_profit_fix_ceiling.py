"""QUICK-PROFIT-2, F4: the effective cost-gate ceiling is said, loudly, where it is wrong.

The override is four values and the friction ceiling they make is their ratio: the $12 tier over
a multiple of 4 is $3.00; over a stale settings row's 10 it is $1.20, which admitted 3 of the 49
entries this desk made. Nothing in the first build said so -- a refused trade is one silent row
on the refusals page -- and a stale ``target_friction_multiple`` row of 10 is exactly what the
settings cache of the live host held on 5 Oct 2026.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import tempfile
from pathlib import Path

import pytest

from tbot import app as app_mod
from tbot.config import DEFAULTS, load_config
from tbot.risk.cost_gate import (
    BOOT_ERROR_CEILING_DOLLARS,
    COST_GATE_KEYS,
    cost_gate_reading,
    friction_ceiling,
)
from tbot.storage.config_sync import remedy_for, value_sources
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def _boot(env=None, rows=None):
    """``app.build`` over a fresh data dir whose settings cache holds ``rows``; returns the
    records the ``tbot`` logger (app.py's own) emitted while it booted."""
    data = Path(tempfile.mkdtemp())
    if rows is not None:
        (data / "config_cache.json").write_text(json.dumps(rows))
    cap = _Capture()
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()
    return cap.records


def _ceiling_records(records):
    return [r for r in records if "cost gate" in r.getMessage().lower()
            or "COST GATE" in r.getMessage()]


# ------------------------------------------------------------------ the boot
def test_a_stale_row_set_the_cost_ceiling_to_one_twenty_and_boot_said_nothing_loud():
    """The reproduction: the settings table still holds ``target_friction_multiple`` 10 (seeded
    on the old default), the tier is on at $12, and the boot said nothing above a
    "the table wins" warning. Now an ERROR names the ceiling, both keys and where each came from,
    and the command that clears the row, by name."""
    records = _boot(rows={"target_friction_multiple": 10.0})
    errors = [r for r in records if r.levelno >= logging.ERROR
              and "COST GATE CEILING" in r.getMessage()]
    assert len(errors) == 1, [r.getMessage() for r in _ceiling_records(records)]
    text = errors[0].getMessage()
    assert "$1.20" in text, text
    assert "target_friction_multiple=10.0 (settings row" in text, text
    assert "quick_profit_dollars=12.0 (default)" in text, text
    assert remedy_for("target_friction_multiple") in text, text


def test_a_clean_boot_logged_a_cost_ceiling_error():
    """The counter-case, and the line that is always there: no ERROR, and an INFO line with
    the ceiling in dollars and the source of each of the four values."""
    records = _boot()
    assert not [r for r in records if r.levelno >= logging.ERROR
                and "COST GATE" in r.getMessage()]
    info = [r for r in records if r.levelno == logging.INFO
            and r.getMessage().startswith("cost gate:")]
    assert len(info) == 1, [r.getMessage() for r in _ceiling_records(records)]
    text = info[0].getMessage()
    assert "$3.00" in text, text
    for key in COST_GATE_KEYS:
        assert f"{key}=" in text and "[default]" in text, (key, text)


def test_an_environment_line_set_the_cost_ceiling_to_one_twenty_and_boot_said_nothing_loud():
    """The other source: ``TBOT_TARGET_FRICTION_MULTIPLE=10`` in the host environment. Named as
    the environment, with the line to remove."""
    records = _boot(env={"TBOT_TARGET_FRICTION_MULTIPLE": "10"})
    errors = [r.getMessage() for r in records
              if r.levelno >= logging.ERROR and "COST GATE CEILING" in r.getMessage()]
    assert len(errors) == 1, errors
    assert "target_friction_multiple=10.0 (environment)" in errors[0], errors[0]
    assert "TBOT_TARGET_FRICTION_MULTIPLE" in errors[0], errors[0]


def test_the_documented_rollback_logged_a_cost_ceiling_error():
    """Rollback (tier off, multiple 10, hold 2) is a state the operator chose: no ceiling error,
    and the INFO line says there is no fixed dollar ceiling."""
    records = _boot(rows={"quick_profit_enabled": False, "target_friction_multiple": 10.0,
                          "max_hold_hours": 2.0})
    assert not [r for r in records if r.levelno >= logging.ERROR
                and "COST GATE" in r.getMessage()]
    info = [r.getMessage() for r in records
            if r.levelno == logging.INFO and r.getMessage().startswith("cost gate:")]
    assert info and "tier is off" in info[0], info
    assert "[settings row" in info[0]


def test_a_prod_profile_clamp_was_reported_as_the_settings_row():
    """A source that says 'settings row' for a value the profile replaced would be the lie
    this reading exists to end."""
    records = _boot(env={"TBOT_PROFILE": "prod"}, rows={"target_friction_multiple": 4.0})
    info = [r.getMessage() for r in records
            if r.levelno == logging.INFO and r.getMessage().startswith("cost gate:")]
    assert info and "clamped to 10.0 by the prod profile" in info[0], info


# --------------------------------------------------------------- the arithmetic
def test_the_ceiling_in_dollars_was_computed_from_the_wrong_terms():
    cfg = load_config(env={})
    c = friction_ceiling(cfg)
    assert c.dollars == pytest.approx(3.00)
    assert c.crossover_premium == pytest.approx(0.24)          # $12 / (0.5 x 100)
    assert friction_ceiling({**cfg, "quick_profit_enabled": False}).dollars is None
    assert friction_ceiling({**cfg, "target_friction_multiple": 10.0}).dollars == (
        pytest.approx(1.20))
    assert BOOT_ERROR_CEILING_DOLLARS == 2.00


def test_a_ceiling_exactly_at_the_error_line_was_called_an_error():
    cfg = load_config(env={})
    at = cost_gate_reading({**cfg, "quick_profit_dollars": 8.0})       # 8 / 4 = 2.00
    assert at["ceiling_dollars"] == pytest.approx(2.0) and at["problem"] is None
    under = cost_gate_reading({**cfg, "quick_profit_dollars": 7.96})
    assert under["problem"] is not None


def test_a_source_nobody_named_was_called_the_default():
    """Unknown is not the default."""
    reading = cost_gate_reading(load_config(env={}), None)
    assert set(reading["sources"].values()) == {"unknown"}


def test_value_sources_follow_the_precedence_the_merge_uses():
    cfg = load_config(env={})
    out = value_sources(COST_GATE_KEYS, cfg,
                        {"target_friction_multiple": 10.0, "max_hold_hours": 1.0},
                        env={"TBOT_QUICK_PROFIT_DOLLARS": "9"})
    assert out["quick_profit_dollars"] == "environment"
    assert out["target_friction_multiple"].startswith("settings row")
    assert "built-in default is 4.0" in out["target_friction_multiple"]
    assert out["max_hold_hours"] == "settings row"
    assert out["quick_profit_enabled"] == "default"


# ----------------------------------------------------------------- the dashboard
def _served(tmp_path, rows=None, **config):
    if rows is not None:
        (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    cfg = {**load_config({}), "data_dir": str(tmp_path), **config}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_switches_panel_did_not_show_the_effective_friction_ceiling(tmp_path):
    body = _served(tmp_path)
    cg = body["cost_gate"]
    assert cg["available"] is True
    assert cg["ceiling_dollars"] == pytest.approx(3.0)
    assert cg["problem"] is None
    assert cg["sources"] == dict.fromkeys(COST_GATE_KEYS, "default")
    assert cg["values"]["target_friction_multiple"] == DEFAULTS["target_friction_multiple"]


def test_the_switches_panel_hid_a_stale_row_that_set_the_ceiling_to_one_twenty(tmp_path):
    cfg_row = {"target_friction_multiple": 10.0}
    body = _served(tmp_path, rows=cfg_row, target_friction_multiple=10.0)
    cg = body["cost_gate"]
    assert cg["ceiling_dollars"] == pytest.approx(1.2)
    assert cg["sources"]["target_friction_multiple"].startswith("settings row")
    assert cg["problem"] and "$1.20" in cg["problem"]
    assert remedy_for("target_friction_multiple") in cg["problem"]


def test_the_switches_panel_called_an_unreadable_settings_copy_the_default(tmp_path):
    """No copy of the table on this host and a value that is not the built-in one: unknown."""
    body = _served(tmp_path, target_friction_multiple=10.0)
    src = body["cost_gate"]["sources"]
    assert src["target_friction_multiple"].startswith("unknown")
    assert src["quick_profit_dollars"] == "default"


def test_the_page_never_drew_the_cost_ceiling(tmp_path):
    """Through the page's own script: the line carries the dollars and each source, and a
    problem is a warning. Plus the page's reader of every key the endpoint serves."""
    good_dir = tmp_path / "a"
    good_dir.mkdir()
    good = _served(good_dir)
    out = run_page(f"""
      renderSwitches({js(good)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "$3.00 a contract" in out["html"], out
    assert "target_friction_multiple = 4 (default)" in out["html"], out["html"]
    assert "warn" not in out["cls"]

    bad_dir = tmp_path / "b"
    bad_dir.mkdir()
    bad = _served(bad_dir, rows={"target_friction_multiple": 10.0},
                  target_friction_multiple=10.0)
    out = run_page(f"""
      renderSwitches({js(bad)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "COST GATE CEILING IS $1.20" in out["html"], out["html"]
    assert "warn" in out["cls"]

    out = run_page("""
      renderSwitches({available:true, rows:[], counts:{}, computed_at:"2026-10-13T12:00:00Z"});
      __out={html:__els['costgate'].innerHTML + __els['costgate'].textContent,
             cls:__els['costgate'].className};
    """, tmp_path=tmp_path)
    assert "no reading" in out["html"], out
    assert "warn" in out["cls"]
