"""R17-SAME-DAY: the configuration of ``earnings_blackout_mode``, at every door.

The mode opens R17's earnings blackout to same-day trades on the PAPER account only (the
operator, 19 Oct 2026). These tests hold the key to that: the paper default, the three doors a
value can come in by (a ``TBOT_*`` line, a settings row, the boot) each refusing a value that is
not a mode, a prod profile (or any real-money venue's credentials) pinned to ``full`` at every
one of them, the one row back kept by the sync tool, and the mode said where an operator looks:
the boot log and the Switches page. Each test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os

import pytest

from tbot.config import (
    DEFAULTS,
    EARNINGS_BLACKOUT_MODES,
    ENV_OVERRIDES,
    MACD_RSI_PINNED,
    PROD_PINNED,
    R17_PINNED,
    R17_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.data import events as events_module
from tbot.data.events import earnings_blackout_mode
from tbot.market_calendar import ET
from tbot.risk.r17_report import earnings_blackout_reading, report_earnings_blackout
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import FORMATS, validate_overlay
from tests.test_config_sync import _Rows, _Table

KEY = "earnings_blackout_mode"
PROD = {"TBOT_PROFILE": "prod"}
VENUE = {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"}
NOT_MODES = ("sameday", "same-day", "open", "FULLY", "", " ", "true", "1", "0", "none")
"""Words that are no mode at any door. ``Same_Day`` is not here: the ENVIRONMENT door reads case and
stray spaces as the mode they spell (as ``exit_trend_mode`` does), the ROW door refuses them."""
NOW = dt.datetime(2026, 10, 19, 20, 0, tzinfo=ET)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads."""
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ------------------------------------------------------------------------ the declaration
def test_the_modes_were_declared_in_two_places():
    """One declaration, read by the reader, the table's format check and the environment check."""
    assert EARNINGS_BLACKOUT_MODES == ("full", "same_day")
    assert events_module.EARNINGS_BLACKOUT_MODES is EARNINGS_BLACKOUT_MODES
    assert DEFAULTS[KEY] == "same_day" and type(DEFAULTS[KEY]) is str
    assert ENV_OVERRIDES["TBOT_EARNINGS_BLACKOUT_MODE"] == KEY
    assert KEY in FORMATS, "a text key a row can reach needs a format"


def test_the_r17_pin_and_rollback_are_one_row_of_full():
    assert R17_PINNED == R17_ROLLBACK == {KEY: "full"}
    # a separate dict from every other pin: PROD_PINNED is held to an exact equality elsewhere
    assert not set(R17_PINNED) & set(PROD_PINNED)
    assert not set(R17_PINNED) & set(MACD_RSI_PINNED)


def test_the_paper_account_ran_the_full_blackout_by_default():
    cfg = load_config(env={})
    assert cfg["profile"] == "paper" and cfg[KEY] == "same_day"
    assert earnings_blackout_mode(cfg) == "same_day"


# --------------------------------------------------------------------- paper: every door
@pytest.mark.parametrize("mode", EARNINGS_BLACKOUT_MODES)
def test_a_legal_mode_was_refused_at_a_door(mode, caplog):
    """A legal word reads as itself at every door, and the env door says nothing at ERROR about
    it: an ERROR line on the rollback word ``full`` would call the operator's rollback a fault
    (verifier mutant C15)."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        assert load_config(env={"TBOT_EARNINGS_BLACKOUT_MODE": mode})[KEY] == mode
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR
                and "TBOT_EARNINGS_BLACKOUT_MODE" in r.getMessage()], mode
    accepted, complaints = validate_overlay({KEY: mode}, dict(DEFAULTS))
    assert accepted == {KEY: mode} and not complaints, complaints
    assert apply_overlay(load_config(env={}), {KEY: mode}, env={})[KEY] == mode


def test_a_line_with_stray_case_or_spaces_was_not_read_as_the_mode_it_means():
    assert load_config(env={"TBOT_EARNINGS_BLACKOUT_MODE": " Same_Day "})[KEY] == "same_day"
    assert load_config(env={"TBOT_EARNINGS_BLACKOUT_MODE": "FULL"})[KEY] == "full"


@pytest.mark.parametrize("bad", NOT_MODES)
def test_a_line_that_is_not_a_mode_was_read_as_the_nearest_one(bad, caplog):
    """Refused at ERROR, naming the line, and the FULL blackout stands -- never ``same_day``."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env={"TBOT_EARNINGS_BLACKOUT_MODE": bad})
    if bad.strip() == "":
        return          # an empty line is no instruction (`load_config` skips it)
    assert cfg[KEY] == "full", bad
    assert any("TBOT_EARNINGS_BLACKOUT_MODE" in r.getMessage() for r in caplog.records), bad


@pytest.mark.parametrize("bad", [*NOT_MODES, "Same_Day", " full", 1, True, None, 0.0, ["same_day"]])
def test_a_row_that_is_not_a_mode_was_accepted(bad):
    accepted, complaints = validate_overlay({KEY: bad}, dict(DEFAULTS))
    assert KEY not in accepted and complaints, repr(bad)
    assert KEY in complaints[0]


# ------------------------------------------------------------------------- prod: every door
@pytest.mark.parametrize("env", [PROD, VENUE], ids=["TBOT_PROFILE=prod", "real-money credentials"])
def test_a_prod_profile_ran_the_open_window_through_the_loader(env, caplog):
    assert load_config(env=dict(env))[KEY] == "full", "the default must be full on prod"
    with caplog.at_level(logging.WARNING, logger="tbot.config"):
        cfg = load_config(env={**env, "TBOT_EARNINGS_BLACKOUT_MODE": "same_day"})
    assert cfg["profile"] == "prod" and cfg[KEY] == "full"
    assert any("R17 same-day mode" in r.getMessage() for r in caplog.records)
    assert earnings_blackout_mode(cfg) == "full"


@pytest.mark.parametrize("env", [PROD, VENUE], ids=["TBOT_PROFILE=prod", "real-money credentials"])
@pytest.mark.parametrize("asked", ["same_day", "Same_Day", True, 1, None, "open"])
def test_a_prod_profile_ran_the_open_window_through_a_settings_row(env, asked):
    """The row door is applied after the table has spoken: ``apply_overlay`` re-asserts the pin."""
    prod = load_config(env=dict(env))
    merged = apply_overlay(prod, {KEY: asked}, env=dict(env))
    assert merged[KEY] == "full" and earnings_blackout_mode(merged) == "full", asked


@pytest.mark.parametrize("asked", ["same_day", True, 1, "Full", None, ["full"]])
def test_the_pin_replaced_only_what_is_not_the_exact_word_full(asked):
    cfg = {**load_config(env=dict(PROD)), KEY: asked}
    assert enforce_profile(cfg, dict(PROD))[KEY] == "full"
    assert enforce_profile({**load_config(env=dict(PROD)), KEY: "full"}, dict(PROD))[KEY] == "full"


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def boot(tmp_path, env=None, rows=None):
    """``app.build`` over a fresh data dir whose settings cache holds ``rows``; returns the
    configuration the application runs with and the records the ``tbot`` logger emitted (the app
    configures that logger itself, so ``caplog`` on the root logger does not see them)."""
    from tbot.app import build

    if rows is not None:
        (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    cap = _Capture()
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **(env or {})})
        return dict(app.config), cap.records
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()


def boot_lines(records):
    return [r for r in records if r.getMessage().startswith("R17 earnings blackout:")]


def test_a_prod_host_booted_with_the_open_window(tmp_path):
    """Through ``build()``: a cached paper row and a paper line, on a prod profile."""
    config, records = boot(tmp_path, env={**PROD, "TBOT_EARNINGS_BLACKOUT_MODE": "same_day"},
                           rows={KEY: "same_day"})
    assert config[KEY] == "full" and earnings_blackout_mode(config) == "full"
    lines = boot_lines(records)
    assert len(lines) == 1, [r.getMessage() for r in lines]
    text = lines[0].getMessage()
    assert "FULL" in text and "pinned to 'full' by the prod profile" in text, text
    assert lines[0].levelno == logging.WARNING, "a source the profile overruled is said at WARNING"


def test_a_paper_host_booted_without_the_open_window(tmp_path):
    config, records = boot(tmp_path)
    assert config[KEY] == "same_day" and earnings_blackout_mode(config) == "same_day"
    lines = boot_lines(records)
    assert len(lines) == 1, "the boot says the mode once"
    assert lines[0].levelno == logging.WARNING, "the open window is said at WARNING"
    assert "SAME-DAY" in lines[0].getMessage() and "[default]" in lines[0].getMessage()


def test_a_settings_row_of_full_booted_the_open_window(tmp_path):
    """The rollback by the row the operator sets: the running configuration is ``full``, the boot
    says FULL with the row as its source, and R17 follows."""
    config, records = boot(tmp_path, rows={KEY: "full"})
    assert config[KEY] == "full" and earnings_blackout_mode(config) == "full"
    text = boot_lines(records)[0].getMessage()
    assert text.startswith("R17 earnings blackout: FULL") and "settings row" in text, text


# ------------------------------------------------------------------------------ the rollback
def test_the_rollback_row_was_deleted_by_the_sync_tool():
    """``full`` is the way back; the built-in default is ``same_day``, so a bare ``--apply`` that
    deleted the row would re-seed the open window under the operator's rollback."""
    config = load_config(env={})
    assert KEY in standing_rollback_rows(config, {KEY: "full"})
    assert KEY not in standing_rollback_rows(config, {KEY: "same_day"})
    for not_the_word in (True, 1, "Full", None):
        assert KEY not in standing_rollback_rows(config, {KEY: not_the_word}), repr(not_the_word)
    mirror = _Rows({KEY: "full"})
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay={KEY: "full"})
    assert mirror.deleted == [] and code == 0, mirror.deleted


def test_the_rollback_by_a_settings_row_did_not_reach_r17(tmp_path):
    """The operator's way back, end to end: a row of ``full`` loaded into the running config
    makes R17 refuse Tuesday again."""
    from tbot.risk.rules import RuleContext, r17_no_premium_across_earnings
    from tests.test_risk_rules import account, quote, single_leg

    merged = apply_overlay(load_config(env={}), validate_overlay({KEY: "full"}, dict(DEFAULTS))[0],
                           env={})
    tue = dt.datetime(2026, 10, 20, 10, 0, tzinfo=ET)
    intent = single_leg(quote=quote(expiry=dt.date(2026, 10, 23)))

    def verdict(cfg):
        return r17_no_premium_across_earnings(
            intent, RuleContext(account=account(), config=cfg, now=tue, asof=tue.date()))

    assert not verdict(merged).passed
    assert verdict(load_config(env={})).passed


# ------------------------------------------------------------------------------ the boot line
def reading(config=None, *, rows=None, env=None, now=NOW, built_in=None):
    return earnings_blackout_reading(config or load_config(env={}), built_in or DEFAULTS,
                                     rows or {}, env or {}, now=now)


def test_the_boot_line_did_not_name_the_mode_its_source_and_the_cutoff():
    r = reading()
    assert r["mode"] == "same_day" and r["source"] == "default" and r["notes"] == []
    assert r["next_event"] == {"name": "Q3 2026 earnings",
                               "when": "2026-10-21T16:05:00-04:00", "confirmed": True}
    assert r["cutoff"] == "2026-10-21T14:00:00-04:00"
    for words in ("SAME-DAY", "Q3 2026 earnings", "Wed 21 Oct 2026 16:05 ET", "confirmed by Tesla",
                  "Wed 21 Oct 2026 14:00 ET", "NOT a measured edge", "-11%",
                  "set earnings_blackout_mode full and restart"):
        assert words in r["text"], words


def test_the_boot_line_named_a_source_that_did_not_win():
    row = reading(config=load_config(env={}) | {KEY: "full"}, rows={KEY: "full"})
    assert row["mode"] == "full" and row["source"].startswith("settings row")
    env = reading(config=load_config(env={"TBOT_EARNINGS_BLACKOUT_MODE": "full"}),
                  env={"TBOT_EARNINGS_BLACKOUT_MODE": "full"})
    assert env["source"] == "environment" and env["mode"] == "full"


def test_the_boot_line_showed_a_pinned_value_as_obeyed():
    prod_env = {**PROD, "TBOT_EARNINGS_BLACKOUT_MODE": "same_day"}
    r = reading(config=load_config(env=prod_env), env=prod_env)
    assert r["mode"] == "full" and r["source"] == "environment"
    assert any("asked 'same_day', pinned to 'full' by the prod profile" in n for n in r["notes"])
    row = reading(config=load_config(env=dict(PROD)), rows={KEY: "same_day"})
    assert row["mode"] == "full" and any("pinned to 'full'" in n for n in row["notes"])


def test_the_boot_line_named_an_event_when_the_calendar_was_blind():
    blind = reading(now=dt.datetime(2027, 2, 3, 11, 0, tzinfo=ET))
    assert blind["next_event"] is None and "cannot name the next event" in blind["text"]
    assert "refuses every new position" in blind["text"]


def test_the_boot_line_was_said_at_the_wrong_level(caplog):
    """The open window is the one that can lose money: WARNING. The full blackout the operator
    asked for (the rollback row) is the quiet one: INFO. A value the prod profile replaced is
    WARNING too: a pin must never read as an obeyed request."""
    full = load_config(env={}) | {KEY: "full"}
    with caplog.at_level(logging.INFO, logger="tbot.risk.r17_report"):
        report_earnings_blackout(load_config(env={}), DEFAULTS, {}, {}, now=NOW)
        report_earnings_blackout(full, DEFAULTS, {KEY: "full"}, {}, now=NOW)
        report_earnings_blackout(load_config(env=dict(PROD)), DEFAULTS, {}, dict(PROD), now=NOW)
    levels = [r.levelno for r in caplog.records if r.name == "tbot.risk.r17_report"]
    assert levels == [logging.WARNING, logging.INFO, logging.WARNING], levels


def test_the_boot_line_raised_on_a_config_it_could_not_read():
    """A cycle never raises, and neither does the sentence about it."""
    r = earnings_blackout_reading(None, DEFAULTS, {}, {})                 # type: ignore[arg-type]
    assert r["mode"] is None and "could not be read" in r["text"]


def test_the_boot_report_raised_when_the_blackout_reading_failed(caplog):
    """The verifier found it: the failure branch of the reading carries no ``value``, and the
    boot REPORT read ``reading['value']``, so a failed reading raised ``KeyError`` inside
    ``build()``. The report must say the reading failed and return, never raise."""
    with caplog.at_level(logging.INFO, logger="tbot.risk.r17_report"):
        r = report_earnings_blackout(None, DEFAULTS, {}, {})               # type: ignore[arg-type]
    assert r["mode"] is None
    assert any("could not be read" in rec.getMessage() for rec in caplog.records)


# ---------------------------------------------------------------------------- the dashboard
def switches_row(cfg, tmp_path):
    from tbot.web import api as api_mod
    from tbot.web.api import DashboardState

    at = dt.datetime(2026, 10, 19, 20, 0, tzinfo=dt.UTC)
    body = api_mod._switches_payload(DashboardState(config={**cfg, "data_dir": str(tmp_path)}), at)
    return next(r for r in body["rows"] if r["name"] == "deliveries_blackout_intraday"), body


def test_the_switches_page_did_not_show_the_r17_mode(tmp_path):
    row, _ = switches_row(load_config(env={}), tmp_path)
    assert "R17 earnings window: SAME-DAY" in row["detail"], row["detail"]
    assert "earnings_blackout_mode='same_day'" in row["detail"] and "default" in row["detail"]
    assert "Wed 21 Oct 2026 14:00 ET" in row["detail"]
    prod_row, _ = switches_row(load_config(env=dict(PROD)), tmp_path)
    assert "R17 earnings window: FULL" in prod_row["detail"], prod_row["detail"]
    full_row, _ = switches_row(load_config(env={}) | {KEY: "full"}, tmp_path)
    assert "R17 earnings window: FULL" in full_row["detail"]


def test_the_switches_page_drew_the_r17_mode(tmp_path):
    """The page DRAWS the row's ``detail`` (``renderSwitches``): the server's sentence reaches
    the operator's screen, and the page is still read-only."""
    from tests.page_harness import js, run_page

    _, body = switches_row(load_config(env={}), tmp_path)
    out = run_page(f"""
      renderSwitches({js(body)});
      __out={{html:__els['switches'].innerHTML}};
    """, tmp_path=tmp_path)
    assert "R17 earnings window: SAME-DAY" in out["html"], out["html"][:400]


def test_the_news_panel_blackout_disagreed_with_r17_in_same_day_mode():
    """``/api/news`` reports ``event_window`` from the same reader R17 asks, with the mode of its
    own configuration: Tuesday shows no window, Wednesday after 14:00 shows the report."""
    import inspect

    from tbot.web import api as api_mod

    src = inspect.getsource(api_mod)
    assert "earnings_mode=earnings_blackout_mode(state.config)" in src
    assert events_module.is_in_event_window(
        dt.datetime(2026, 10, 20, 10, 0, tzinfo=ET), earnings_mode="same_day") is None
    assert events_module.is_in_event_window(
        dt.datetime(2026, 10, 21, 14, 30, tzinfo=ET), earnings_mode="same_day").name == (
        "Q3 2026 earnings")
