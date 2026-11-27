"""LONG-TERM-SESSION-END-STALE (24 Nov 2026): the key, its prod pin, its rollback row, the reader, the boot line and the Switches
text. Every test is named after the mistake it prevents.

``long_term_session_end_stale_ok`` (paper default True, a bool). A prod profile (or any real-money venue's credentials) holds it
at False at every door, judged with ``is not False``; the rollback is one row to SET and ``standing_rollback_rows`` keeps it. The
rung only adds a sale off an OLD print, so an unreadable value restrains (reads OFF).
"""
from __future__ import annotations

import ast
import logging
import os
import pathlib
import re

import pytest
import respx

from tbot.app import build
from tbot.config import (
    DEFAULTS,
    LONG_TERM_PINNED,
    LONG_TERM_SESSION_END_STALE_PINNED,
    LONG_TERM_SESSION_END_STALE_ROLLBACK,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_session_end_stale_boot import report_long_term_session_end_stale
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import BOUNDS, FORMATS, NEVER_SHARED, validate_overlay

ON = "long_term_session_end_stale_ok"
PROD = {"TBOT_PROFILE": "prod"}
APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
REAL_MONEY = ({"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
              {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}, dict(PROD))


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _fresh_reader_memory():
    lte._STALE_REPORTED.clear()
    yield
    lte._STALE_REPORTED.clear()


def test_the_close_sale_ships_on_for_paper_and_off_for_prod_in_the_pin():
    assert DEFAULTS[ON] is True
    assert LONG_TERM_SESSION_END_STALE_PINNED == {ON: False}
    assert LONG_TERM_SESSION_END_STALE_ROLLBACK == {ON: False}
    assert ON not in PROD_PINNED and ON not in LONG_TERM_PINNED
    assert load_config(env={})[ON] is True
    assert ON not in BOUNDS and ON not in FORMATS and ON not in NEVER_SHARED


@pytest.mark.parametrize("asked", [True, "true", 1, 1.0, "on", None, "", 0, 0.0])
def test_the_stale_switch_was_on_for_a_prod_profile(asked):
    """A prod profile holds the switch at exactly False, judged with `is not False`, at every door: the row, the environment
    and `enforce_profile` called again after the settings table. 0 and 0.0 are in the list because ``0 != False`` is False: a pin
    written with `!=` would leave a prod profile holding the integer 0 (mutant S11), which is not the boolean the engine's exact test reads."""
    paper = load_config(env={})
    assert enforce_profile({**paper, ON: asked}, dict(PROD))[ON] is False, asked
    for env in REAL_MONEY:
        cfg = load_config(env=env)
        assert cfg[ON] is False, env
        assert load_config(env={**env, "TBOT_LONG_TERM_SESSION_END_STALE_OK": "true"})[ON] is False, env
        assert enforce_profile({**cfg, ON: asked}, dict(env))[ON] is False, (env, asked)


def test_a_real_money_venues_credentials_ran_the_close_sale():
    for env in ({"HOOD_USERNAME": "x", "HOOD_PASSWORD": "y"}, {"IBKR_ACCOUNT": "x"}):
        assert enforce_profile({**load_config(env={}), ON: True}, env)[ON] is False, env


def test_a_paper_profile_left_the_stale_row_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, ON: False}, {})[ON] is False
    assert enforce_profile({**paper, ON: True}, {})[ON] is True
    assert load_config(env={"TBOT_LONG_TERM_SESSION_END_STALE_OK": "false"})[ON] is False
    assert load_config(env={"TBOT_LONG_TERM_SESSION_END_STALE_OK": "true"})[ON] is True


def test_the_stale_rollback_row_was_deleted_by_a_bare_apply():
    """A bare `config_sync --apply` deletes a row that equals nothing deliberate: the rollback row `False` must be kept, because
    the built-in default (True) would be re-seeded under it."""
    assert ON in standing_rollback_rows(DEFAULTS, {ON: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_stale_rollback_value_did_not_fool_the_rollback_check(row):
    assert ON not in standing_rollback_rows(DEFAULTS, {ON: row})


def test_the_settings_table_accepted_a_stale_row_the_reader_could_not_use():
    config = load_config(env={})
    for good in (True, False):
        accepted, complaints = validate_overlay({ON: good}, dict(config))
        assert accepted == {ON: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({ON: bad}, dict(config))
        assert ON not in accepted, bad


def test_a_garbled_stale_environment_line_switched_the_rung():
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_SESSION_END_STALE_OK": "nonsense"})


def test_a_non_bool_stale_switch_read_as_on(caplog):
    """The reader asks for exactly True. A string, a number or None reads OFF (unknown restrains: the rung only adds a sale off
    an old print), with one ERROR said once. A configuration without the key (a rule frozen before it existed) is OFF, silently."""
    assert lte.stale_sale_before_end_min({ON: True}) == lte.STALE_SALE_LEAD_MIN
    assert lte.stale_sale_before_end_min({ON: False}) is None
    with caplog.at_level(logging.ERROR):
        for bad in ("true", 1, 1.0, "on", None, 0):
            assert lte.stale_sale_before_end_min({ON: bad}) is None, bad
        assert lte.stale_sale_before_end_min({ON: "true"}) is None            # said once
    errors = [r for r in caplog.records if ON in r.getMessage()]
    assert len(errors) == 6, [r.getMessage() for r in errors]               # six different values, each said once
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        assert lte.stale_sale_before_end_min({}) is None
        assert lte.stale_sale_before_end_min(None) is None
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], "a missing key is not an error"


def test_a_frozen_config_from_before_the_close_sale_raised_on_the_missing_key(caplog):
    """A rule registered before this change froze every DEFAULTS key of that day: the new key is missing, and a frozen
    configuration RAISES on a missing key. The reader asks with `in` first and reads OFF (a replay never passes the window)."""
    old = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED and k != ON}
    frozen = FrozenConfig(old)
    assert ON not in frozen
    with caplog.at_level(logging.ERROR):
        assert lte.stale_sale_before_end_min(frozen) is None
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_the_stale_lead_was_a_setting_or_a_literal_clock():
    """The lead is a module constant (a margin, not a dial), and it is minutes before the calendar's close: the module holds no
    typed clock time for it."""
    assert lte.STALE_SALE_LEAD_MIN == 10.0
    assert ON in DEFAULTS and "long_term_session_end_stale_lead_min" not in DEFAULTS
    tree = ast.parse(pathlib.Path(lte.__file__).read_text())
    helper = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_stale_close_sale")
    hours = [n.value for n in ast.walk(helper) if isinstance(n, ast.Constant) and n.value in (15, 16, 13)]
    assert not hours, f"a typed clock hour in the rung: {hours}"


# ------------------------------------------------------------------------------- the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_long_term_session_end_stale(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    assert f"{ON}={config.get(ON)!r}" in returned[0], returned[0]
    return returned[0]


def test_the_boot_said_the_close_sale_without_saying_it_prices_off_an_old_print(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert on.startswith("long_term close sale on an old print: ON"), on
    assert "10 minutes before the close" in on and "exchange calendar" in on, on
    assert "OLD print" in on and "venue fills at its own bid" in on, on
    assert "never a print from before today's open" in on, on
    # 26 Nov 2026 (his answer of 20:33:21 ET): the event flatten and the max hold are covered for a lot that is due for the same-day sale.
    assert "does not cover the event flatten or the max hold" not in on, on
    assert ("also covers a lot that the event flatten or the max hold would hold for want of a fresh printed bid "
            "(such a lot is due for the same-day sale too)") in on, on
    assert f"set {ON} to false and restart" in on, on
    assert "Paper only" in on, on
    caplog.clear()
    prod = enforce_profile(dict(config), dict(PROD))
    off = _line(prod, dict(config), {}, PROD, caplog)
    assert off.startswith("long_term close sale on an old print: OFF"), off
    assert "pinned to False by the prod profile" in off, off


def test_the_boot_line_said_on_for_a_switch_the_same_day_rule_made_moot(caplog):
    """With the same-day sale OFF no lot is ever due, so the rung never runs: the line says so rather than ON."""
    config = {**load_config(env={}), "long_term_same_day_only": False}
    line = _line(config, dict(config), {}, {}, caplog)
    assert "same-day sale is OFF" in line and "never runs" in line, line


def test_the_boot_report_raised_into_build():
    assert report_long_term_session_end_stale(None, {}, {}, {}) == []   # type: ignore[arg-type]


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_the_boot_never_reported_the_close_sale():
    names = [n.func.id for n in ast.walk(_build_function())
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "report_long_term_session_end_stale" in names, "app.build never calls the close-sale boot report"


def test_the_boot_log_said_nothing_about_the_close_sale(tmp_path, capsys):
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    found = [m for m in lines if f"{ON}=" in m and "long_term close sale on an old print: ON" in m]
    assert len(found) == 1, found


# ------------------------------------------------------------------------------- the switches page
def test_a_served_switch_had_no_description():
    from tbot.web.api import _SWITCH_WHAT

    assert ON in _SWITCH_WHAT, "the Switches page would say no description has been written"


def test_the_close_sale_switch_text_was_not_simple_technical_english_or_not_true():
    from tbot.web.api import _SWITCH_WHAT

    text = _SWITCH_WHAT[ON]
    assert ";" not in text and "—" not in text
    for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
        limit = 20 if sentence.startswith("To ") else 25
        assert len(sentence.split()) <= limit, (len(sentence.split()), sentence)
    assert "always sets this switch to OFF" in text, "the pin says False on a prod profile"
    assert f"settings row {ON} to false" in text and "restart" in text
    assert "old" in text and "10 minutes" in text
    for word in re.findall(r"\b[a-z]+(?:_[a-z0-9]+){2,}\b", text):
        assert word in DEFAULTS, f"the text names {word}, which is not a setting"
    assert "On is the paper default" in text and DEFAULTS[ON] is True
