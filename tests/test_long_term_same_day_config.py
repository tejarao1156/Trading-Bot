"""LONG-TERM-SAME-DAY (18 Nov 2026): the switch ``long_term_same_day_only`` -- default, prod pin,
rollback row, the reader, and the boot line. Every test is named after the mistake it prevents.

Paper default True; ``LONG_TERM_SAME_DAY_PINNED`` holds a prod profile (or any real-money venue's
credentials) at True, judged with ``is not True``, at every door; the rollback is one row to SET,
and ``standing_rollback_rows`` keeps it. The profile field defaults to False when built directly
and reads True from the paper configuration.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import os
import pathlib

import pytest
import respx

from tbot.app import build
from tbot.config import (
    DEFAULTS,
    LONG_TERM_PINNED,
    LONG_TERM_SAME_DAY_PINNED,
    LONG_TERM_SAME_DAY_ROLLBACK,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_same_day_boot import report_long_term_same_day
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import (
    LongTermProfile,
    profile_from_config,
    same_day_only_from_config,
)
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import ExitReason
from tbot.storage.config_table import validate_overlay

KEY = "long_term_same_day_only"
PROD = {"TBOT_PROFILE": "prod"}
APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ------------------------------------------------------------------------ the default and the pin
def test_the_switch_ships_on_for_paper():
    assert DEFAULTS[KEY] is True
    assert load_config(env={})[KEY] is True


def test_the_pin_holds_true_and_the_rollback_is_false_and_neither_is_in_prod_pinned():
    assert LONG_TERM_SAME_DAY_PINNED == {KEY: True}
    assert LONG_TERM_SAME_DAY_ROLLBACK == {KEY: False}
    assert set(LONG_TERM_SAME_DAY_PINNED).isdisjoint(PROD_PINNED)
    assert KEY not in LONG_TERM_PINNED, "LONG_TERM_PINNED holds long_term_enabled OFF; not this"


@pytest.mark.parametrize("asked", [False, "false", 0, 0.0, None, "", 1, "true"])
def test_a_prod_profile_ran_with_the_same_day_rule_off(asked):
    """A row, a ``TBOT_*`` line, a mistyped profile and real-money credentials all leave a prod
    profile at exactly True, judged with ``is not True``: a ``0``, a string or ``None`` is replaced
    by the real boolean, and so is a ``1``."""
    paper = load_config(env={})
    assert enforce_profile({**paper, KEY: asked}, dict(PROD))[KEY] is True, asked
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[KEY] is True, env
        assert load_config(env={**env, "TBOT_LONG_TERM_SAME_DAY_ONLY": "false"})[KEY] is True, env
        assert enforce_profile({**cfg, KEY: asked}, dict(env))[KEY] is True, (env, asked)


def test_a_paper_profile_left_the_rollback_row_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, KEY: False}, {})[KEY] is False
    assert load_config(env={"TBOT_LONG_TERM_SAME_DAY_ONLY": "false"})[KEY] is False


def test_the_prod_profile_held_a_lot_overnight():
    """Through the exit itself: the configuration a prod profile boots with, rollback row and
    ``TBOT_*`` line notwithstanding, sells a lot from an earlier day at the first fresh bid. The
    paper profile with the rollback row carries it."""
    yesterday = dt.datetime(2026, 11, 17, 10, 0, tzinfo=ET)
    now = dt.datetime(2026, 11, 18, 9, 31, tzinfo=ET)

    def verdict(config):
        return lte.decide(now=now, entry_price=10.0, mark=10.0, sellable=10.0, opened_at=yesterday,
                          expiry=dt.date(2026, 12, 18), config=config, next_event_date=None,
                          printed_bid=10.0, quote_age_s=5.0, close_before_end_min=20.0)

    prod = enforce_profile({**load_config(env=PROD), KEY: False}, dict(PROD))
    assert verdict(prod).reason is lte.LongTermExitReason.SESSION_END
    paper_rolled_back = {**load_config(env={}), KEY: False}
    assert verdict(paper_rolled_back).reason is ExitReason.HOLD
    assert verdict(load_config(env={})).reason is lte.LongTermExitReason.SESSION_END


# ------------------------------------------------------------------------------- the rollback row
def test_the_rollback_row_survives_a_bare_config_sync_apply():
    """``long_term_same_day_only`` false is a row to KEEP, not clear: the key is new, so no old
    default can have seeded a stale False, and deleting it would re-seed True under the rollback."""
    assert KEY in standing_rollback_rows(DEFAULTS, {KEY: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_rollback_value_did_not_fool_the_rollback_check(row):
    """Judged with ``is``: a ``0`` is not the operator going back, and ``True`` is the default."""
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: row})


def test_the_settings_table_accepted_a_row_the_reader_could_not_use():
    """A bool key is type-checked against ``DEFAULTS``: False and True are accepted, a string, a
    number and None are refused (no ``BOUNDS`` entry exists for a bool)."""
    config = load_config(env={})
    for good in (True, False):
        accepted, complaints = validate_overlay({KEY: good}, dict(config))
        assert accepted == {KEY: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _complaints = validate_overlay({KEY: bad}, dict(config))
        assert KEY not in accepted, bad


def test_a_garbled_environment_line_switched_the_rule_off():
    """A ``TBOT_*`` line that is not a boolean REFUSES to boot (``ConfigError``), never a silent
    default either way: a typo in the rollback line must not read as True and must not read as
    False. The words the loader accepts for False all switch the rule off on paper, and the same
    words on a prod profile are still pinned True."""
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_SAME_DAY_ONLY": "nonsense"})
    for word in ("false", "0", "no", "off"):
        assert load_config(env={"TBOT_LONG_TERM_SAME_DAY_ONLY": word})[KEY] is False, word
        assert load_config(env={**PROD, "TBOT_LONG_TERM_SAME_DAY_ONLY": word})[KEY] is True, word
    for word in ("true", "1", "yes", "on"):
        assert load_config(env={"TBOT_LONG_TERM_SAME_DAY_ONLY": word})[KEY] is True, word


# ------------------------------------------------------------------------------- the profile field
def test_the_profile_field_defaults_false_when_built_directly_and_true_from_the_paper_config():
    direct = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                             target_dte=28, max_dte=90, take_profit_fraction=0.15,
                             stop_fraction=0.20, max_hold_days=45, max_fires_per_day=10,
                             event_flatten_lead_days=3)
    assert direct.same_day_only is False, "an older test built a profile and got the new rule"
    assert profile_from_config(load_config(env={})).same_day_only is True
    assert profile_from_config({**load_config(env={}), KEY: False}).same_day_only is False


def test_the_reader_read_a_bad_value_as_the_unsafe_default(caplog):
    """Strict bool, else the SHIPPED default (True), said once. A missing key and a mapping that
    raises on a missing key (the rule loop's frozen configuration) read the default too."""
    class Raises(dict):
        def __getitem__(self, key):
            raise LookupError(key)

        def get(self, key, default=None):
            raise LookupError(key)

    with caplog.at_level(logging.ERROR):
        for bad in ("false", 0, None, 1.0, [True]):
            assert same_day_only_from_config({KEY: bad}) is True, bad
    assert any("long_term_same_day_only" in r.getMessage() for r in caplog.records)
    assert same_day_only_from_config({}) is True
    assert same_day_only_from_config(Raises()) is True
    assert same_day_only_from_config({KEY: False}) is False


# ----------------------------------------------------------------------------------- the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_long_term_same_day(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    return returned[0]


def test_the_boot_names_the_same_day_rule_its_numbers_and_its_source(caplog):
    config = load_config(env={})
    line = _line(config, dict(config), {}, {}, caplog)
    assert line.startswith("long_term: same-day sale ON"), line
    assert f"{KEY}=True [default]" in line, line
    assert "20 minutes before the close (15:40 ET on a full day)" in line, line
    assert "30 minutes before it on the two days before a release" in line, line
    assert "first fresh printed bid" in line and "last 10 minutes" in line, line
    assert "45-day max hold" in line and "3-day event flatten stay as backstops" in line, line


def test_the_boot_line_left_out_the_report_day_flatten(caplog):
    """R17-EVERY-REPORT review N2: the early flatten also runs on the day of an after-the-close
    release (``event_aware_rules``), and the boot line named only the two days before one."""
    config = load_config(env={})
    line = _line(config, dict(config), {}, {}, caplog)
    assert "on the two days before a release and on the day of an after-the-close release" in line, line


def test_the_boot_said_overnight_carry_when_the_rule_was_off(caplog):
    built_in = load_config(env={})
    off = {**built_in, KEY: False}
    line = _line(off, built_in, {KEY: False}, {}, caplog)
    assert line.startswith("long_term: overnight carry ON (same-day sale OFF)"), line
    assert "settings row" in line and f"{KEY}=False" in line, line


def test_the_boot_reports_an_environment_source(caplog):
    built_in = load_config(env={})
    line = _line({**built_in, KEY: False}, built_in, {}, {"TBOT_LONG_TERM_SAME_DAY_ONLY": "false"},
                 caplog)
    assert "[environment]" in line and "overnight carry ON" in line, line


def test_the_boot_said_when_a_prod_profile_overruled_what_was_asked(caplog):
    """A row asks for the rollback and the prod profile held the rule ON: the line says what was
    asked and what the profile did instead of showing a bare True."""
    built_in = load_config(env={})
    pinned = enforce_profile({**built_in, KEY: False}, dict(PROD))
    line = _line(pinned, built_in, {KEY: False}, dict(PROD), caplog)
    assert "asked False" in line and "pinned to True" in line and "prod profile" in line, line
    assert line.startswith("long_term: same-day sale ON"), line


def test_a_failing_report_stopped_the_boot(caplog):
    """Never raises: a broken input is logged and the bot starts."""
    with caplog.at_level(logging.ERROR):
        assert report_long_term_same_day(load_config(env={}), None, {}, {}) == []
    assert "trading is unaffected" in caplog.text


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_build_never_called_the_same_day_boot_report():
    """The 'built, tested and never called' defect (CLAUDE.md working practice): one call line in
    ``app.build``, a statement of ``build`` itself, with the four arguments its siblings take."""
    func = _build_function()
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id in ("_report_manual_close", "report_long_term_same_day")]
    calls.sort(key=lambda n: n.lineno)
    assert [c.func.id for c in calls] == ["_report_manual_close", "report_long_term_same_day"]
    first, second = calls
    assert [ast.unparse(a) for a in second.args] == [ast.unparse(a) for a in first.args]
    statements = {s.value: i for i, s in enumerate(func.body) if isinstance(s, ast.Expr)}
    assert first in statements and second in statements
    assert statements[second] == statements[first] + 1


def test_the_boot_log_said_nothing_about_the_same_day_rule(tmp_path, capsys):
    """Start the real application (dry run, no network) and read what it logged."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    found = [m for m in lines if "long_term: same-day sale ON" in m]
    assert len(found) == 1, found
    assert f"{KEY}=True [default]" in found[0], found[0]
    manual = next(i for i, m in enumerate(lines) if "manual_close " in m)
    shadow = next(i for i, m in enumerate(lines) if "shadow_auto_promotion " in m)
    assert manual < lines.index(found[0]) < shadow
