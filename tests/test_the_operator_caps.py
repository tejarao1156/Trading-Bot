"""STACK-1 commit 1: the operator's three caps of 13 Oct 2026, and the rows that would hide them.

The operator, 13 Oct 2026: "Max trades per day make it 15" and "you can increase the buying
cap". Three built-in defaults moved: ``max_trades_per_day`` 20 -> 15,
``opening_drive_max_fires_per_day`` 8 -> 15 and ``max_position_fraction`` 0.25 -> 0.40. They are
the same shape of change as the 5 Oct override and carry the same two hazards:

* **A changed default reaches nothing while a settings row holds the old one.** ``seed`` writes
  every key ``ON CONFLICT DO NOTHING``, so the live table almost certainly holds 20, 8 and 0.25
  (``tests/test_config_sync.py`` and gaps 10.3: "A config change can pass 2,449 tests and not take
  effect"). The boot must name those rows and the command that clears them.
* **The position cap is paper money.** A prod profile, or any real-money venue's credentials, runs
  0.25 as it always did. The two counts only tighten on prod (15 against 20, and the drive's fire
  cap is clamped to one).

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
from tbot.config import (
    DEFAULTS,
    PREVIOUS_CAPS,
    PROD_CEILINGS,
    load_config,
)
from tbot.money import MoneyMode, first_sessions_clamp
from tbot.risk.cost_gate import CAP_KEYS, cost_gate_reading
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.page_harness import js, run_page
from tests.test_config_sync import _Rows, _Table

NOW = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
PROD = {"TBOT_PROFILE": "prod"}

# The three as they ship. The two counts were 15 and 15 from 13 Oct 2026 and are 1 and 1 since the
# operator's FRIDAY-MODE of 19 Oct 2026 ("max 1 new trade per day"); the position fraction is
# still the 13 Oct 0.40. A row at a count's 13 Oct value is judged by the FRIDAY-MODE reading
# (tests/test_friday_mode_capital.py), with its own "it was 15 before 19 Oct 2026" and its own
# command; this file's stale-row tests are about the key it still owns, the position fraction,
# and about the one reading that names all three (the panel's).
OPERATOR_CAPS = {"max_trades_per_day": 1, "opening_drive_max_fires_per_day": 1,
                 "max_position_fraction": 0.40}
OLD_ROWS = {"max_trades_per_day": 20, "opening_drive_max_fires_per_day": 8,
            "max_position_fraction": 0.25}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ------------------------------------------------------------------- the defaults
def test_the_trade_cap_default_was_not_the_operators_fifteen():
    """The reproduction: the defaults said 20 trades and 8 drive fires. The operator said 15 (13
    Oct 2026), and on 19 Oct 2026 (FRIDAY-MODE, "max 1 new trade per day") one: the test still
    guards the SAME mistake -- a default that is not the operator's number -- at the new number,
    and the rule that a fire cap is never above the day's trade cap."""
    cfg = load_config(env={})
    assert cfg["max_trades_per_day"] == 1
    assert cfg["opening_drive_max_fires_per_day"] == 1
    assert DEFAULTS["max_trades_per_day"] == 1
    # R16 is the day's hard ceiling and the drive is one strategy beneath it: a fire cap above
    # the trade cap is a number nothing can reach.
    assert cfg["opening_drive_max_fires_per_day"] <= cfg["max_trades_per_day"]
    # Both are inside the range a settings row is allowed, so the value is also writable.
    for key in ("max_trades_per_day", "opening_drive_max_fires_per_day"):
        low, high = BOUNDS[key]
        assert low <= cfg[key] <= high, (key, cfg[key], BOUNDS[key])
    # And the environment still wins over the built-in value, as for every other key.
    assert load_config(env={"TBOT_MAX_TRADES_PER_DAY": "7"})["max_trades_per_day"] == 7


def test_the_position_fraction_default_was_not_the_operators_forty_percent_and_prod_kept_it():
    """Paper takes 40% of the base for one position. A prod profile keeps 25%, whichever door an
    attempt to widen it comes through: the environment, a settings row, or a venue credential."""
    paper = load_config(env={})
    assert paper["max_position_fraction"] == 0.40
    assert paper["max_position_fraction"] <= BOUNDS["max_position_fraction"][1]

    prod = load_config(env=dict(PROD))
    assert prod["profile"] == "prod"
    assert prod["max_position_fraction"] == 0.25, "prod was given the paper's 40%"

    # the environment cannot widen it
    assert load_config(env={**PROD, "TBOT_MAX_POSITION_FRACTION": "0.5"}
                       )["max_position_fraction"] == 0.25
    # a shared settings row cannot, and is applied after the environment
    merged = apply_overlay(prod, {"max_position_fraction": 0.5}, env=dict(PROD))
    assert merged["max_position_fraction"] == 0.25
    # a real-money credential forces prod whatever TBOT_PROFILE says
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert venue["profile"] == "prod" and venue["max_position_fraction"] == 0.25
    # a floor is not a setting: a stricter number is kept
    assert load_config(env={**PROD, "TBOT_MAX_POSITION_FRACTION": "0.10"}
                       )["max_position_fraction"] == 0.10
    # and paper obeys a row, up to the bound
    assert apply_overlay(paper, {"max_position_fraction": 0.5}, env={}
                         )["max_position_fraction"] == 0.5

    # One definition of "the way it was": the ceiling IS the previous default.
    assert PROD_CEILINGS["max_position_fraction"] == PREVIOUS_CAPS["max_position_fraction"]
    # The other two never widen on prod: the drive stays at one fire, the day's count only fell.
    assert prod["opening_drive_max_fires_per_day"] == 1
    assert prod["max_trades_per_day"] <= PREVIOUS_CAPS["max_trades_per_day"]


def test_the_real_desks_first_sessions_budget_followed_the_paper_position_fraction():
    """Downstream of the clamp: the first-sessions ceiling reads ``capital x
    max_position_fraction``. With a prod profile on the paper's 40% it would have been $400 on the
    $1,000 float, 60% more than the $250 the real desk's first five sessions were designed on."""
    cfg = load_config(env=dict(PROD))
    out = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert out["daily_trading_budget"] == pytest.approx(250.0)
    # 2 a day for the real desk's first five sessions; a prod profile now runs ONE (the lower
    # number, FRIDAY-MODE of 19 Oct 2026), and the clamp only ever takes the lesser
    assert cfg["max_trades_per_day"] == 1
    assert out["max_trades_per_day"] == 1


def test_the_per_position_fraction_and_the_contract_cap_were_forced_to_agree_on_paper():
    """``capital x max_position_fraction`` used to equal ``max_cost_per_contract`` exactly (both
    $250). On paper the operator's 40% makes the fraction the looser of the two at the configured
    float, and R2 takes the lesser of them; prod keeps the identity."""
    paper = load_config(env={})
    # FRIDAY-MODE (19 Oct 2026): the paper contract cap is $1,500, above 40% of the declared
    # $1,000 float, by decision; it is reached once the deposit is on the ledger. Asked of the
    # $5,000 float the operator named.
    assert 5000.0 * paper["max_position_fraction"] >= paper["max_cost_per_contract"]
    assert paper["capital"] * paper["max_position_fraction"] < paper["max_cost_per_contract"]
    prod = load_config(env=dict(PROD))
    assert prod["capital"] * prod["max_position_fraction"] == prod["max_cost_per_contract"]


def test_the_drive_and_r2_were_sized_on_the_old_quarter_when_the_cap_moved():
    """Downstream of the default: R2's cap, the drive's budget and the candidate filter read
    ``min(base x max_position_fraction, max_cost_per_contract)`` from the SAME key. On the
    operator's $344.88 base the fraction is what binds ($137.95 at 40%, $86.22 at 25%); at the
    configured $1,000 float the $250 contract ceiling does."""
    from tbot.compute.opening_drive import drive_budget
    from tbot.risk.portfolio import Portfolio, affordable_cap
    from tbot.risk.rules import r2_max_position
    from tests.test_risk_rules import account, ctx, single_leg

    cfg = load_config(env={})
    base = 344.88
    cap = affordable_cap(cfg, Portfolio(starting_cash=base))
    assert cap == pytest.approx(0.40 * base, abs=0.005)           # $137.95
    assert drive_budget(cfg, cap) == pytest.approx(cap)
    # At the declared $1,000 the 40% fraction binds ($400); the $250 contract ceiling was what
    # bound here until FRIDAY-MODE (19 Oct 2026). With $5,000 on the book the $1,500 cap does.
    assert affordable_cap(cfg, Portfolio(starting_cash=1000.0)) == pytest.approx(400.0)
    assert affordable_cap(cfg, Portfolio(starting_cash=5000.0)) == pytest.approx(1500.0)
    assert affordable_cap(load_config(env=dict(PROD)),
                          Portfolio(starting_cash=1000.0)) == pytest.approx(250.0)

    def r2(limit):
        intent = single_leg(limit_price=limit)
        return r2_max_position(intent, ctx(config=cfg, account=account(
            equity=base, cash=base, buying_power=base, maintenance_excess=base)))

    assert r2(1.37).passed, "R2 refused a $137 order inside the 40% cap"
    assert not r2(1.39).passed, "R2 allowed a $139 order over the 40% cap"
    # and the old quarter would have refused the first: this is what the change buys
    old = {**cfg, "max_position_fraction": PREVIOUS_CAPS["max_position_fraction"]}
    assert affordable_cap(old, Portfolio(starting_cash=base)) == pytest.approx(0.25 * base,
                                                                              abs=0.005)


# ---------------------------------------------------------------- the stale row
def _boot(env=None, rows=None):
    """``app.build`` over a fresh data dir whose settings cache holds ``rows``: the records the
    ``tbot`` logger emitted and the configuration the process will run with."""
    data = Path(tempfile.mkdtemp())
    if rows is not None:
        (data / "config_cache.json").write_text(json.dumps(rows))
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    cap = _Capture(level=logging.DEBUG)
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
        config = dict(app.config)
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()
    return records, config


def _caps_lines(records, level=None):
    out = [r for r in records if "operator caps" in r.getMessage().lower()]
    if level is not None:
        out = [r for r in out if r.levelno == level]
    return out


def test_a_stale_settings_row_held_the_old_cap_and_boot_said_nothing():
    """The reproduction. The table still holds the three values the defaults used to have; the
    table wins; the bot trades 20 a day at 25% and the only trace was three WARNING lines among
    the other drift. Now one ERROR names every row, the value it holds against the one the
    operator asked for, and the single command that clears them by name."""
    records, config = _boot(rows=dict(OLD_ROWS))
    # the table DOES win -- that is the hazard, and the boot must say so
    assert (config["max_trades_per_day"], config["opening_drive_max_fires_per_day"],
            config["max_position_fraction"]) == (20, 8, 0.25)

    # Since FRIDAY-MODE (19 Oct 2026) the two COUNTS are judged by the FRIDAY-MODE reading, which
    # knows they were 15 before 19 Oct and not 20 / 8, and names its own command; the caps line
    # keeps the position fraction. Between the two, every one of the three is named, with a
    # command that clears it by name, and no key is named twice.
    errors = _caps_lines(records, logging.ERROR)
    assert len(errors) == 1, [r.getMessage() for r in _caps_lines(records)]
    text = errors[0].getMessage()
    assert "max_position_fraction=0.25" in text and "settings row" in text, text
    assert remedy_for("max_position_fraction") in text, text
    assert "max_trades_per_day" not in text and "opening_drive_max_fires_per_day" not in text, text
    assert "0.4" in text, text           # what it should be, so the operator need not look it up
    friday = [r for r in records if "friday-mode settings" in r.getMessage().lower()
              and r.levelno >= logging.WARNING]
    assert len(friday) == 1, [r.getMessage() for r in records if "friday" in r.getMessage().lower()]
    ftext = friday[0].getMessage()
    assert "max_trades_per_day=20" in ftext and "opening_drive_max_fires_per_day=8" in ftext, ftext
    assert remedy_for("max_trades_per_day", "opening_drive_max_fires_per_day") in ftext, ftext
    assert "max_position_fraction" not in ftext, ftext


def test_a_clean_boot_did_not_report_the_caps_it_was_running():
    """The counter-case: no ERROR, no WARNING, and one INFO line that always says what the three
    caps are and where each came from."""
    records, config = _boot()
    assert (config["max_trades_per_day"], config["opening_drive_max_fires_per_day"],
            config["max_position_fraction"]) == (1, 1, 0.40)
    assert not _caps_lines(records, logging.ERROR)
    assert not _caps_lines(records, logging.WARNING)
    info = _caps_lines(records, logging.INFO)
    assert len(info) == 1, [r.getMessage() for r in _caps_lines(records)]
    text = info[0].getMessage()
    for key in CAP_KEYS:
        assert f"{key}=" in text and "[default]" in text, (key, text)


def test_a_row_that_already_held_the_new_value_was_reported_as_stale():
    """A row equal to the new default is not a hazard and is not named."""
    records, _ = _boot(rows=dict(OPERATOR_CAPS))
    assert not _caps_lines(records, logging.ERROR)
    assert not _caps_lines(records, logging.WARNING)


def test_a_deliberately_tighter_row_was_called_a_stale_relic_at_error():
    """A row of 0.30 for the position share is a choice, not a seeded relic: still named, with the
    command, but at WARNING -- a boot ERROR the operator learns to ignore is worse than none. Only
    a row that equals the old default is certain to be stale. (Formerly asked of a row of 10 trades
    a day; the counts are judged by the FRIDAY-MODE reading since 19 Oct 2026 and have the same
    test there.)"""
    records, config = _boot(rows={"max_position_fraction": 0.30})
    assert config["max_position_fraction"] == 0.30
    assert not _caps_lines(records, logging.ERROR)
    warned = _caps_lines(records, logging.WARNING)
    assert len(warned) == 1, [r.getMessage() for r in _caps_lines(records)]
    assert "max_position_fraction=0.3" in warned[0].getMessage()
    assert remedy_for("max_position_fraction") in warned[0].getMessage()
    assert "opening_drive_max_fires_per_day" not in warned[0].getMessage()


def test_an_environment_line_held_the_old_cap_and_boot_named_a_row_to_clear():
    """The other door: ``TBOT_MAX_TRADES_PER_DAY=20`` in the host environment. There is no row to
    clear; the line to remove is named instead."""
    records, config = _boot(env={"TBOT_MAX_POSITION_FRACTION": "0.25"})
    assert config["max_position_fraction"] == 0.25
    errors = _caps_lines(records, logging.ERROR)
    assert len(errors) == 1, [r.getMessage() for r in _caps_lines(records)]
    text = errors[0].getMessage()
    assert "max_position_fraction=0.25 (environment" in text, text
    assert "TBOT_MAX_POSITION_FRACTION" in text, text
    assert "config_sync" not in text, "an environment line cannot be cleared from the table"


def test_a_prod_hosts_harmless_seeded_fraction_row_was_an_error_on_every_boot():
    """On prod the 0.25 row equals the profile's ceiling and changes nothing; naming it at ERROR
    on every prod boot would be a siren the operator learns to ignore."""
    records, config = _boot(env=dict(PROD), rows={"max_position_fraction": 0.25})
    assert config["max_position_fraction"] == 0.25
    assert not _caps_lines(records, logging.ERROR)
    assert not _caps_lines(records, logging.WARNING)


def test_the_remedy_the_boot_printed_did_not_clear_the_three_rows_by_name(capsys):
    """The command the boot prints must work, and clear exactly what it names: through the sync
    tool itself, three rows deleted and an unrelated stale row beside them left alone."""
    rows = {**OLD_ROWS, "capital": 5000.0}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply", *CAP_KEYS], table=_Table(mirror=mirror),
                            overlay=dict(rows))
    assert sorted(mirror.deleted) == sorted(CAP_KEYS), mirror.deleted
    assert mirror.rows == {"capital": 5000.0}
    assert code == 1, "the unrelated stale row 'capital' still disagrees, so the exit is non-zero"
    capsys.readouterr()


def test_the_old_caps_were_inside_the_bounds_of_both_doors_so_going_back_is_possible():
    """The way back is a row (or a TBOT_* line) holding the old value, so each old value must
    still be inside what a row may hold."""
    accepted, complaints = validate_overlay(dict(OLD_ROWS), DEFAULTS)
    assert accepted == OLD_ROWS and not complaints, complaints
    for key, value in PREVIOUS_CAPS.items():
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value


# --------------------------------------------------------------------- the page
def _served(tmp_path, rows=None, **config):
    if rows is not None:
        (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    cfg = {**load_config({}), "data_dir": str(tmp_path), **config}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


def test_the_switches_panel_hid_a_stale_cap_row(tmp_path):
    """The same reading the boot logs, on ``/api/switches``: values, where each came from, the
    sentence that names the rows and the command."""
    body = _served(tmp_path, rows=dict(OLD_ROWS), **OLD_ROWS)
    caps = body["cost_gate"]["caps"]
    assert set(caps["values"]) == set(CAP_KEYS)
    # the position share is this reading's; the two counts moved again on 19 Oct 2026 and are
    # judged, with the right "it was 15", by the FRIDAY-MODE reading served beside it
    assert caps["stale"] == ["max_position_fraction"]
    assert caps["problem"] and remedy_for("max_position_fraction") in caps["problem"]
    assert caps["severity"] == "error"
    friday = body["cost_gate"]["friday"]
    assert friday["stale"] == ["max_trades_per_day", "opening_drive_max_fires_per_day"]
    assert remedy_for("max_trades_per_day", "opening_drive_max_fires_per_day") in friday["problem"]

    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    clean = _served(clean_dir)["cost_gate"]["caps"]
    assert clean["problem"] is None and clean["stale"] == [] and clean["severity"] is None
    assert clean["sources"] == dict.fromkeys(CAP_KEYS, "default")


def test_the_page_never_drew_the_stale_cap_sentence(tmp_path):
    """Through the page's own script: the cost-gate line carries the cap sentence, as a warning."""
    stale_dir = tmp_path / "stale"
    stale_dir.mkdir()
    stale = _served(stale_dir, rows=dict(OLD_ROWS), **OLD_ROWS)
    out = run_page(f"""
      renderSwitches({js(stale)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert remedy_for("max_position_fraction") in out["html"], out["html"]
    assert remedy_for("max_trades_per_day", "opening_drive_max_fires_per_day") in out["html"]
    assert "warn" in out["cls"]

    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    clean = _served(clean_dir)
    out = run_page(f"""
      renderSwitches({js(clean)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "max_position_fraction = 0.4 (default)" in out["html"], out["html"]
    assert "warn" not in out["cls"]


def test_the_cap_reading_without_sources_was_called_the_default():
    """Unknown is not the default (the cost gate's own rule, held for the caps too)."""
    reading = cost_gate_reading(load_config(env={}), None)
    assert set(reading["caps"]["sources"].values()) == {"unknown"}
    assert reading["caps"]["problem"] is None
