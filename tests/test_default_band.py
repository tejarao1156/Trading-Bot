"""DEFAULT-BAND (16 Oct 2026): the opening drive's rich-expiry skip admits up to +25 volatility points
on paper, and what that costs to deploy.

The operator, 14 Oct 2026: "increase the price, just make it like maximum of $250 where you can buy
per each contract." and "Don't get this down, just make it like $250 or $300 minimum, but like it can
max by, so that we find all the different dogs [deals]." and, on 13 Oct, "If it is not able to buy,
then there's an issue with your thing, right?"

Four changes, one money path:

* ``opening_drive_rich_premium_max`` 0.09 -> 0.25 on paper (the top of its own range). The skip
  refused every contract on 14 Oct (the least rich expiry read +9.3 to +11.5) and 16 Oct (+14.5).
* Prod, and any real-money venue's credentials, stay at 0.05 at EVERY door.
* **The stale row.** Every settings table seeded before this change holds a copy of 0.09, a row
  outranks a default, and ``standing_rollback_rows`` used to call a row at 0.05 "kept on purpose".
  A row below the new default is now EITHER the rollback OR a seeded copy, said at WARNING every
  boot, kept from a bare ``--apply`` and cleared by name.
* ``max_trades_per_day`` joins ``PROD_CEILINGS`` (a ``min`` at 15; PROD-PINS-2).

NOT claimed: profit. The record shows no edge; admitting a trade is not predicting it. Every test is
named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import math
import os
from pathlib import Path

import pytest

import tbot
from tbot.app import build
from tbot.compute import volatility
from tbot.compute.drive_next_best import drive_rich_band
from tbot.compute.opening_drive import drive_funnel, select_contract
from tbot.compute.volatility import FAIR_BAND, Richness, VolReading
from tbot.config import (
    AMBIGUOUS_ROLLBACK_KEYS,
    DEFAULTS,
    DRIVE_TRIGGER_ROLLBACK,
    ENV_RANGES,
    PROD_CEILINGS,
    REAL_MONEY_VENUES,
    RICH_BAND_KEY,
    RICH_BAND_PREVIOUS,
    RICH_BAND_PROD,
    RICH_BAND_RANGES,
    RICH_BAND_ROLLBACK,
    SEEDED_OR_ROLLBACK_WORDS,
    enforce_profile,
    load_config,
    rich_band_row_is_below_default,
    standing_rollback_rows,
)
from tbot.risk.cost_gate import cost_gate_reading
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests._recorded_drive_chains import BASE, recorded_chains
from tests.page_harness import js, run_page
from tests.test_config_sync import _Rows, _Table
from tests.test_opening_drive import DAY, _quote, _snapshot
from tests.test_opening_drive import _reading as _read
from tests.test_quick_profit_fix_ceiling import _boot, _Capture

KEY = RICH_BAND_KEY
CAP = "max_trades_per_day"
PROD = {"TBOT_PROFILE": "prod"}
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
NOW = dt.datetime(2026, 10, 16, 12, 0, tzinfo=dt.UTC)
EXPIRY = DAY + dt.timedelta(days=2)
SECOND = DAY + dt.timedelta(days=5)
LATER = DAY + dt.timedelta(days=9)
CLEAR_BY_NAME = "python -m tbot.storage.config_sync --apply opening_drive_rich_premium_max"
OLD_BAND = 0.09     # the paper default until DEFAULT-BAND, and the value a seeded table holds


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``. Without this every red/green below could be a statement about another tree."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ============================================================================ scaffolding
def _cfg(**over) -> dict:
    """The drive's shipped paper configuration, with ``over`` laid on it."""
    return {**load_config({}), **over}


def _call(strike: float, delta: float, *, expiry: dt.date = EXPIRY, mid: float = 1.00):
    """A liquid, affordable, cost-gate-clean, slow-decaying call at ``mid`` (spread $0.02)."""
    return _quote(strike, "C", expiry, bid=round(mid - 0.01, 2), ask=round(mid + 0.01, 2),
                  delta=delta)


def _vol(expiry: dt.date, premium: float, *, realised: float = 0.287) -> VolReading:
    """A reading whose premium over realised is exactly ``premium`` (clock 1.0)."""
    return VolReading(expiry=expiry, dte=(expiry - DAY).days, implied=realised + premium,
                      realised=realised, contracts=40)


def _pick(book, cfg, *, vols=None):
    return select_contract(_snapshot(list(book)), _read("up"), asof=DAY, config=cfg, vols=vols)


def _book_of_three():
    """Two contracts at the nearest legal expiry (the higher delta must win) and one beyond."""
    top = _call(402.0, 0.30)
    second = _call(405.0, 0.22)
    mid = _call(402.0, 0.30, expiry=SECOND)
    far = _call(402.0, 0.30, expiry=LATER)
    return top, second, mid, far


# =========================================================================== the decision
@pytest.mark.parametrize("least_rich", [0.093, 0.115, 0.145, 0.20])
def test_the_drive_bought_nothing_on_a_day_every_expiry_read_over_the_old_band(least_rich):
    """14 Oct: 75+ cycles and no order, the least rich legal expiry read +9.3 to +11.5 over the
    21-day baseline; 16 Oct: +14.5. With the band at the old 0.09 every legal expiry is skipped
    and the walk ends empty -- "0 left after the rich-expiry skip". At the shipped default the
    drive picks what its UNCHANGED ranking picks: the nearest legal expiry, the highest |delta|.
    The mistake was a skip with no fallback sitting 0.2 to 5 points short of the surface."""
    top, second, mid, far = _book_of_three()
    book = (top, second, mid, far)
    vols = {EXPIRY: _vol(EXPIRY, least_rich),
            SECOND: _vol(SECOND, least_rich + 0.02),
            LATER: _vol(LATER, least_rich + 0.04)}

    at_old = _pick(book, _cfg(**{KEY: OLD_BAND}), vols=vols)
    assert at_old is None, "(the premise: the old default bought nothing on this surface)"
    funnel = drive_funnel(_snapshot(list(book)), _read("up"), asof=DAY,
                          config=_cfg(**{KEY: OLD_BAND}), vols=vols)
    assert funnel is not None and funnel.first_zero == "rich"
    assert "the band is +9" in funnel.sentence()

    shipped = _pick(book, _cfg(), vols=vols)
    assert shipped is not None, "the shipped default still bought nothing"
    assert shipped.occ_symbol == top.occ_symbol, "the ranking moved: nearest expiry, highest delta"
    # the pick is what the drive picks if the skip did not exist at all
    fair = {e: _vol(e, 0.0) for e in (EXPIRY, SECOND, LATER)}
    assert _pick(book, _cfg(**{KEY: OLD_BAND}), vols=fair).occ_symbol == shipped.occ_symbol


def test_the_default_band_bought_to_plus_25_and_refused_plus_26():
    """The all-over-band surface: every legal expiry over the old line, the nearest at the new
    line's edge. Binary-exact numbers (realised 0.25, so +25 is exactly 0.25) make the inclusive
    boundary exact: +25 is bought, +25.01 and +26 are refused, and the sentence names the band the
    drive applied (+25), not the old +9 or the shared +5."""
    only = _call(402.0, 0.30)
    book = (only,)
    for premium in (0.0901, 0.115, 0.145, 0.20, 0.2499, 0.25):
        vols = {EXPIRY: _vol(EXPIRY, premium, realised=0.25)}
        got = _pick(book, _cfg(), vols=vols)
        assert got is not None and got.occ_symbol == only.occ_symbol, premium
    for premium in (0.2501, 0.26, 0.30, 0.50):
        vols = {EXPIRY: _vol(EXPIRY, premium, realised=0.25)}
        assert _pick(book, _cfg(), vols=vols) is None, premium
    edge = {EXPIRY: _vol(EXPIRY, 0.25, realised=0.25)}
    assert edge[EXPIRY].premium == 0.25

    # the +26 refusal is a sentence that names the band the drive applied
    over = {EXPIRY: _vol(EXPIRY, 0.26, realised=0.25)}
    funnel = drive_funnel(_snapshot(list(book)), _read("up"), asof=DAY, config=_cfg(), vols=over)
    assert funnel is not None and funnel.first_zero == "rich"
    assert f"{EXPIRY:%d %b} is +26.0 pts over realised, the band is +25" in funnel.sentence()

    # the walk falls through a refused front to a later expiry that is inside the band
    near = _call(402.0, 0.30)
    far = _call(402.0, 0.30, expiry=LATER)
    vols = {EXPIRY: _vol(EXPIRY, 0.26, realised=0.25), LATER: _vol(LATER, 0.24, realised=0.25)}
    got = _pick((near, far), _cfg(), vols=vols)
    assert got is not None and got.occ_symbol == far.occ_symbol


def test_the_recorded_books_bought_nothing_with_every_expiry_over_the_old_band():
    """The development fixture is good data, so every test passed while the live path bought
    nothing (CLAUDE.md section 2). On the repository's own recorded books, with the surface laid
    so that the least rich legal expiry reads +11 and every later one reads more (all over 0.09,
    all inside 0.25), the old band buys on NO book and the shipped default on most of them -- and
    each pick is the pick the same book gives when the front reads FAIR, the unchanged ranking."""
    bought = 0
    for rec in recorded_chains():
        expiries = sorted({q.expiry for q in rec.snapshot.quotes
                           if (q.expiry - rec.asof).days >= 1})
        shape = {e: _vol_on(e, rec.asof, 0.11 + 0.002 * i) for i, e in enumerate(expiries)}
        fair = {e: _vol_on(e, rec.asof, 0.01) for e in expiries}
        for right in ("C", "P"):
            reading = rec.reading(right)
            kw = dict(asof=rec.asof, budget=137.95)
            old = select_contract(rec.snapshot, reading, config={**BASE, KEY: OLD_BAND},
                                  vols=shape, **kw)
            shipped = select_contract(rec.snapshot, reading, config=dict(BASE), vols=shape, **kw)
            if_fair = select_contract(rec.snapshot, reading, config={**BASE, KEY: OLD_BAND},
                                      vols=fair, **kw)
            assert old is None, (rec.name, right, "the old band bought through +11")
            assert shipped is not None or if_fair is None, (rec.name, right)
            if shipped is not None:
                assert if_fair is not None and shipped.occ_symbol == if_fair.occ_symbol, (
                    rec.name, right)
                bought += 1
    assert bought >= 10, bought


def _vol_on(expiry: dt.date, asof: dt.date, premium: float) -> VolReading:
    return VolReading(expiry=expiry, dte=(expiry - asof).days, implied=0.287 + premium,
                      realised=0.287, contracts=40)


# ===================================================================== the shared line stays
def test_the_shared_fair_band_moved_with_the_new_default():
    """Only the drive reads the dial. The shared line the desk, the scoring and R10 read stays +5
    whatever the drive's band is: a +9 reading and a +24 reading are RICH to every other reader
    and carry the buyer's rich penalty; no module outside the drive names the key."""
    assert volatility.FAIR_BAND == FAIR_BAND == RICH_BAND_PROD == 0.05
    for premium in (0.06, 0.09, 0.24):
        reading = _vol(EXPIRY, premium)
        assert reading.richness is Richness.RICH
        assert reading.buyer_factor < 1.0
    assert _vol(EXPIRY, 0.04).richness is Richness.FAIR

    for rel in ("compute/volatility.py", "compute/signal_desk.py", "compute/decision.py",
                "risk/rules.py", "compute/marketview.py"):
        text = (SRC / rel).read_text()
        for needle in ("opening_drive_rich_premium_max", "RICH_BAND", "drive_rich_band"):
            assert needle not in text, (rel, needle)
    # and the reader that does apply it is the drive, from this same function
    assert drive_rich_band(_cfg()) == 0.25 != FAIR_BAND


# =========================================================================== prod, every door
PROD_DOORS = ["loader default", "real-money credentials", "environment line", "settings row",
              "enforce_profile with junk types", "hand-built configuration", "build"]
VENUE_NAMES = [f"{prefix}DUMMY_CREDENTIAL" for prefixes in REAL_MONEY_VENUES.values()
               for prefix in prefixes]
JUNK = [0.25, 0.2500001, 1.0, 9.0, float("nan"), float("inf"), True, "0.25", [0.25]]


def _band_through(door: str, tmp_path, *, asked: float = 0.25):
    """``(configuration, junk?)``: what a prod profile ends up holding when ``door`` asks for
    ``asked``. The credential name is typed in (a dummy from the repository's own prefix list)."""
    env_name = "TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX"
    if door == "loader default":
        return load_config(env=dict(PROD))
    if door == "real-money credentials":
        cfg = load_config(env={"TBOT_PROFILE": "paper", VENUE_NAMES[0]: "x", env_name: str(asked)})
        assert cfg["profile"] == "prod"
        return cfg
    if door == "environment line":
        return load_config(env={**PROD, env_name: str(asked)})
    if door == "settings row":
        return apply_overlay(load_config(env=dict(PROD)), {KEY: asked}, env=dict(PROD))
    if door == "hand-built configuration":
        return {**load_config(env={}), "profile": "prod", KEY: asked}
    assert door == "build"
    (tmp_path / "config_cache.json").write_text(json.dumps({KEY: asked}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 env_name: str(asked)})
    try:
        return dict(app.config)
    finally:
        app.close()


def _prod_decision(cfg) -> None:
    """The decision, not just the number: on that host a +9.5 expiry is skipped and the next is
    bought, where the paper default would buy the +9.5 one."""
    near = _call(402.0, 0.30)
    far = _call(402.0, 0.30, expiry=LATER)
    vols = {EXPIRY: _vol(EXPIRY, 0.095), LATER: _vol(LATER, 0.0)}
    got = _pick((near, far), cfg, vols=vols)
    assert got is not None and got.occ_symbol == far.occ_symbol, "prod bought a rich expiry"
    paper = _pick((near, far), _cfg(), vols=vols)
    assert paper is not None and paper.occ_symbol == near.occ_symbol, "(paper buys the near one)"


@pytest.mark.parametrize("door", [d for d in PROD_DOORS if d != "enforce_profile with junk types"])
def test_a_prod_profile_ran_the_paper_band_of_0_25(door, tmp_path):
    """Prod keeps the shared 0.05 line whatever a row or a line says, with the paper default now
    0.25: ONE result per door. The doors are the loader's own default (nothing asked), a
    real-money venue's credential beside ``TBOT_PROFILE=paper``, an environment line, a settings
    row applied after the environment, a hand-built configuration that carries ``profile: prod``
    and the boot."""
    assert DEFAULTS[KEY] == 0.25, "the premise: paper's default is the widest band"
    cfg = _band_through(door, tmp_path)
    assert drive_rich_band(cfg) == FAIR_BAND == 0.05, f"{door}: prod ran {cfg.get(KEY)!r}"
    if door != "hand-built configuration":
        assert cfg[KEY] == RICH_BAND_PROD == 0.05, f"{door}: prod ran {cfg[KEY]!r}"
    _prod_decision(cfg)


@pytest.mark.parametrize("name", VENUE_NAMES)
def test_a_prod_profile_ran_the_paper_band_through_every_venue_credential(name):
    """Every credential prefix the repository lists forces prod and the pin, beside an explicit
    ``TBOT_PROFILE=paper`` and a line asking for the paper default."""
    cfg = load_config(env={"TBOT_PROFILE": "paper", name: "x",
                           "TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.25"})
    assert cfg["profile"] == "prod" and cfg[KEY] == 0.05, name
    assert drive_rich_band(cfg) == FAIR_BAND


@pytest.mark.parametrize("junk", JUNK, ids=repr)
def test_enforce_profile_let_a_junk_typed_band_through_to_a_prod_drive(junk):
    """``enforce_profile`` re-applied (it runs again after the settings table) to a configuration
    whose band is not a clean number: NaN, infinity, a bool, a string, a list, or the paper
    default itself. The number is clamped where it is a number; a value the clamp skips (a string,
    a list) is still read by the drive as the shared line, so the DECISION is +5 in every case."""
    cfg = enforce_profile({**load_config(env={}), KEY: junk}, dict(PROD))
    assert cfg["profile"] == "prod"
    if isinstance(junk, (int, float)):
        assert cfg[KEY] == 0.05, (junk, cfg[KEY])
    assert drive_rich_band(cfg) == FAIR_BAND == 0.05, junk
    _prod_decision(cfg)


def test_the_paper_account_kept_the_band_it_was_given_at_every_door():
    """The counter-case: the clamp is prod's. Paper ships 0.25 and obeys a row, a line or a
    hand-built value inside the bounds -- including the rollbacks, 0.09 and 0.05."""
    paper = load_config(env={})
    assert paper[KEY] == 0.25 and paper["profile"] == "paper" and drive_rich_band(paper) == 0.25
    for value in (0.05, 0.09, 0.13, 0.25):
        assert apply_overlay(paper, {KEY: value}, env={})[KEY] == value
        assert load_config(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": str(value)})[KEY] == value
        assert drive_rich_band(_cfg(**{KEY: value})) == max(FAIR_BAND, value)
    assert PROD_CEILINGS[KEY] == RICH_BAND_PROD == RICH_BAND_RANGES[KEY][0] == 0.05
    # the default is the top of its own range: no source can ask for a looser one
    assert DEFAULTS[KEY] == RICH_BAND_RANGES[KEY][1]
    assert ENV_RANGES[KEY] == BOUNDS[KEY] == RICH_BAND_RANGES[KEY] == (0.05, 0.25)
    for value in (0.2501, 0.26, 0.30, 1.0):
        accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
        assert KEY not in accepted and complaints, value


# ========================================================================= the stale row
SEEDED_ROWS = [0.09, 0.07, 0.05, 0.13]


def _running(tmp_path, rows=None, env=None):
    """The configuration a booted bot RUNS with, from a data dir whose settings copy holds
    ``rows`` -- the way the live table's cache is read."""
    if rows is not None:
        (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **(env or {})})
    try:
        return dict(app.config)
    finally:
        app.close()


def test_a_seeded_0_09_row_outranked_the_new_default_in_silence(tmp_path):
    """The trap. The live settings table already holds ``opening_drive_rich_premium_max`` 0.09 (a
    copy of round 2's default, seeded ``ON CONFLICT DO NOTHING``) and a row outranks a default, so
    a merge that moves the default to 0.25 changes NOTHING on that host: it keeps skipping at +9
    and looks deliberate. Reproduced end to end on a settings copy seeded with 0.09, then cleared
    by the one command the boot names, and only then does the new default run."""
    cfg = _running(tmp_path, rows={KEY: OLD_BAND})
    assert cfg[KEY] == OLD_BAND, "(the premise: the seeded row WINS, and nothing changed)"
    assert drive_rich_band(cfg) == OLD_BAND

    # what the boot said about it: at WARNING, the whole truth, the exact command
    records = _boot(rows={KEY: OLD_BAND})
    stale = [r for r in records if r.levelno == logging.WARNING
             and r.getMessage().startswith("RICH BAND ROW BELOW THE NEW DEFAULT")]
    assert len(stale) == 1, [r.getMessage() for r in records if "rich" in r.getMessage().lower()]
    text = stale[0].getMessage()
    assert SEEDED_OR_ROLLBACK_WORDS in text and "then the new value is NOT running" in text
    assert "cannot say which" in text and f"holds {OLD_BAND!r}" in text
    assert "skips an expiry more than +9 points" in text and "+25 was decided" in text
    assert CLEAR_BY_NAME in text and remedy_for(KEY) == CLEAR_BY_NAME, text
    # and by config_sync's own line, in the same words
    sync = [r.getMessage() for r in records if r.levelno == logging.WARNING
            and r.getMessage().startswith(f"{KEY}: the settings table says {OLD_BAND!r}")]
    assert len(sync) == 1 and SEEDED_OR_ROLLBACK_WORDS in sync[0], sync
    assert CLEAR_BY_NAME in sync[0], sync

    # naming the key clears it (the settings copy too), and then the new default runs
    table = _Table(mirror=_Rows({KEY: OLD_BAND}), cache_path=tmp_path / "config_cache.json")
    result = config_sync.clear_rows(table, [KEY], defaults=load_config({}))
    assert result.rows == 1 and result.cached == 1 and not result.complaints, result
    assert json.loads((tmp_path / "config_cache.json").read_text()) == {}
    cleared = _running(tmp_path)
    assert cleared[KEY] == 0.25 and drive_rich_band(cleared) == 0.25
    quiet = _boot(rows={})
    assert not [r for r in quiet if "BELOW THE NEW DEFAULT" in r.getMessage()]


@pytest.mark.parametrize("seeded", SEEDED_ROWS)
def test_the_boot_named_a_band_row_below_the_default_as_a_rollback_or_a_seeded_copy(seeded):
    """0.09 (the seeded copy), 0.07, 0.05 (the shortest way back) and 0.13: every legal row below
    the new default is named at WARNING in the words the drive trigger's rows use, with the exact
    clear-by-name command, and says what the process is actually running."""
    records = _boot(rows={KEY: seeded})
    stale = [r for r in records if r.levelno == logging.WARNING
             and r.getMessage().startswith("RICH BAND ROW BELOW THE NEW DEFAULT")]
    assert len(stale) == 1, seeded
    text = stale[0].getMessage()
    assert SEEDED_OR_ROLLBACK_WORDS in text and CLEAR_BY_NAME in text, text
    # the words by LITERAL too, so a change to the shared constant cannot pass by agreeing with
    # itself: both readings, and the statement that the new default is not what is running
    assert "EITHER the operator's rollback" in text and "OR a copy an earlier boot seeded" in text
    assert "then the new value is NOT running" in text and "cannot say which" in text, text
    assert f"skips an expiry more than +{seeded * 100:g} points" in text, text
    # and the settings-table line (config_sync's) is a WARNING too, not an INFO that is never read
    sync = [r for r in records if r.levelno == logging.WARNING
            and r.getMessage().startswith(f"{KEY}: the settings table says {seeded!r}")]
    assert len(sync) == 1 and CLEAR_BY_NAME in sync[0].getMessage(), seeded
    band_line = [r.getMessage() for r in records
                 if r.getMessage().startswith("opening drive rich-expiry band:")]
    assert len(band_line) == 1
    assert f"{KEY}={seeded!r} [settings row (the built-in default is 0.25)]" in band_line[0]
    assert (f"up to +{seeded * 100:g} points" in band_line[0]) == (seeded > FAIR_BAND)
    # the settings-table line is the SAME sentence the trigger rows use
    trigger = config_sync.describe(config_sync.drift(
        load_config({}), {"opening_drive_move_threshold": 0.0030}),
        deliberate={"opening_drive_move_threshold"})
    assert SEEDED_OR_ROLLBACK_WORDS in trigger[0], trigger


def test_a_row_at_the_new_default_or_no_row_said_nothing_stale():
    """The counter-cases: a row EQUAL to the new default is not drift, and no row is the default;
    neither is a stale row, and an environment line (which nothing seeds) is the operator."""
    for rows in ({KEY: 0.25}, {}):
        records = _boot(rows=rows)
        assert not [r for r in records if "BELOW THE NEW DEFAULT" in r.getMessage()], rows
        assert not [r for r in records if r.getMessage().startswith(f"{KEY}:")], rows
        line = next(r.getMessage() for r in records
                    if r.getMessage().startswith("opening drive rich-expiry band:"))
        assert "up to +25 points" in line
    env = _boot(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.09"})
    assert not [r for r in env if "BELOW THE NEW DEFAULT" in r.getMessage()]
    line = next(r.getMessage() for r in env
                if r.getMessage().startswith("opening drive rich-expiry band:"))
    assert "BELOW paper's default of +25" in line and "comes from environment" in line


def test_a_prod_boot_did_not_call_the_pinned_band_a_stale_row():
    """A prod host with a paper-shaped row runs +5 whatever the row says, and the boot says the
    pin, not an invitation to clear a row the profile would clamp anyway."""
    records = _boot(env=dict(PROD), rows={KEY: OLD_BAND})
    assert not [r for r in records if "BELOW THE NEW DEFAULT" in r.getMessage()]
    line = next(r.getMessage() for r in records
                if r.getMessage().startswith("opening drive rich-expiry band:"))
    assert "pinned at +5 points by the prod profile" in line and "WILL BUY" not in line


@pytest.mark.parametrize("value, below", [
    (0.05, True), (0.0500001, True), (0.07, True), (0.09, True), (0.13, True), (0.2499, True),
    (0.25, False), (0.2501, False), (0.30, False), (0.04, False), (0.0, False), (-1.0, False),
    (float("nan"), False), (float("inf"), False), (True, False), (False, False),
    ("0.09", False), (None, False), ([0.09], False)])
def test_the_band_below_default_predicate_read_the_boundary_wrong(value, below):
    """The one predicate the keep-rule, the boot and ``config_sync`` share. Strictly below the
    default (a row AT it is not a stale row), inside the key's range (anything else is not a legal
    band and is ordinary drift), and a bool or a string is not a number."""
    assert rich_band_row_is_below_default(value) is below


def test_the_band_rollback_row_was_cleared_by_a_bare_apply(capsys):
    """``standing_rollback_rows`` kept only 0.05. A row of 0.09 or 0.07 was ordinary drift, so a
    bare ``--apply`` deleted it -- which would have been right for the seeded copy and WRONG for a
    deliberate one -- and the 0.05 row that was kept was called "kept on purpose, nothing to
    clear", which after the default moved is also what a seeded copy looks like. Now every legal
    row below the default is kept from a bare ``--apply`` (a bulk clear must never undo a
    rollback), the tool says why it did not clear it, exits non-zero while it stands, and naming
    the key clears it."""
    config = load_config(env={})
    for seeded in (0.09, 0.07, 0.05):
        rows = {KEY: seeded}
        assert standing_rollback_rows(config, rows) == {KEY}, seeded

        mirror = _Rows(dict(rows))
        code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
        text = capsys.readouterr().out
        assert mirror.deleted == [], (seeded, mirror.deleted, text)
        assert code == 1, "the check must not be clean while a row below the default stands"
        assert "kept on purpose" not in text and "Nothing to clear" not in text, text
        assert SEEDED_OR_ROLLBACK_WORDS in text and "A bare --apply keeps it" in text, text
        assert remedy_for(KEY) in text and "not clean" in text, text

        # the read-only check: nothing written, non-zero
        mirror = _Rows(dict(rows))
        code = config_sync.main([], table=_Table(mirror=mirror), overlay=dict(rows))
        capsys.readouterr()
        assert mirror.deleted == [] and code == 1

        # naming it clears it: the operator going to the new default, on purpose
        mirror = _Rows(dict(rows))
        code = config_sync.main(["--apply", KEY], table=_Table(mirror=mirror), overlay=dict(rows))
        capsys.readouterr()
        assert mirror.deleted == [KEY] and code == 0, (seeded, mirror.deleted, code)

    # an unrelated stale row beside it IS cleared by the bare apply; the band row is not
    both = {KEY: OLD_BAND, "max_concurrent_positions": 3}
    mirror = _Rows(dict(both))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(both))
    text = capsys.readouterr().out
    assert mirror.deleted == ["max_concurrent_positions"], mirror.deleted
    assert code == 1 and "not cleared, on purpose" in text and remedy_for(KEY) in text, text

    # a row at the new default is not drift, and one that is not a legal band is ordinary drift
    assert standing_rollback_rows(config, {KEY: 0.25}) == frozenset()
    assert not config_sync.describe(config_sync.drift(config, {KEY: 0.25}))
    for illegal in (0.30, 0.01, float("nan"), True, "0.09"):
        assert standing_rollback_rows(config, {KEY: illegal}) == frozenset(), illegal


def test_the_band_and_the_trigger_rows_were_described_in_different_words():
    """"The same words": the band row and the drive trigger's rows are described by ONE sentence
    (:data:`SEEDED_OR_ROLLBACK_WORDS`), both are in :data:`AMBIGUOUS_ROLLBACK_KEYS`, and the
    entry-decay, chart-gate and exit-fill rollbacks (NEW keys, so a row is always the operator)
    are NOT -- they keep "kept on purpose"."""
    assert KEY in AMBIGUOUS_ROLLBACK_KEYS
    assert set(DRIVE_TRIGGER_ROLLBACK) <= AMBIGUOUS_ROLLBACK_KEYS
    assert frozenset({*DRIVE_TRIGGER_ROLLBACK, KEY}) == AMBIGUOUS_ROLLBACK_KEYS
    config = load_config(env={})
    band = config_sync.describe(config_sync.drift(config, {KEY: 0.09}), deliberate={KEY})
    trig = config_sync.describe(
        config_sync.drift(config, {"opening_drive_move_threshold": 0.0030}),
        deliberate={"opening_drive_move_threshold"})
    for line in (band[0], trig[0]):
        assert SEEDED_OR_ROLLBACK_WORDS in line and "A bare --apply keeps it" in line, line
        assert "kept on purpose" not in line, line
    assert remedy_for(KEY) in band[0]
    assert "EITHER the operator's rollback" in SEEDED_OR_ROLLBACK_WORDS
    assert "OR a copy an earlier boot seeded" in SEEDED_OR_ROLLBACK_WORDS
    assert "NOT running" in SEEDED_OR_ROLLBACK_WORDS
    # the new-key rollbacks still say what they always said
    decay = config_sync.describe(
        config_sync.drift(config, {"entry_decay_horizon_hours": 2.0}),
        deliberate={"entry_decay_horizon_hours"})
    assert "kept on purpose" in decay[0] and SEEDED_OR_ROLLBACK_WORDS not in decay[0], decay


def test_the_rollback_values_are_the_two_the_boot_names():
    """The boot's "set the row to X and restart" reads the constants, so a row set to either one
    is a legal row and a legal band."""
    assert RICH_BAND_ROLLBACK == (RICH_BAND_PREVIOUS, RICH_BAND_PROD) == (0.09, 0.05)
    for value in RICH_BAND_ROLLBACK:
        accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
        assert accepted == {KEY: value} and not complaints
        assert rich_band_row_is_below_default(value)


# ============================================================ what the boot and the page say
def test_the_boot_warning_described_round_twos_nine_points_after_the_default_moved():
    """The default boot line is a WARNING that tells the truth of the new default in plain words:
    the drive WILL BUY an expiry the surface calls rich, up to +25; a decision to buy rather than
    sit out; the cost per point is the earlier study's figure, measured at nine points and NOT
    re-measured; the replay is not evidence of a win; the rollback sets 0.09 or 0.05."""
    records = _boot()
    line = [r for r in records if r.getMessage().startswith("opening drive rich-expiry band:")]
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    text = line[0].getMessage()
    for phrase in (
            "WILL BUY an expiry the volatility surface calls rich",
            "up to +25 points", "(the shared fair-value line, which the signal desk and the "
            "scoring keep, is +5)", "paper's default since the operator's 14 Oct 2026 decision",
            "so paper pays up to +25 points rather than sit out",
            "A decision to buy a richer expiry, not a measured gain",
            "the RICH-FREQUENCY study put the part above the +5 line at about $10 to $16 of a "
            "$100 ask", "not re-measured for +25", "which is not evidence that they win",
            "A relative-value reading, not a forecast of profit or loss",
            f"Rollback: set {KEY} to 0.09 or 0.05 and restart", f"{KEY}=0.25 [default]"):
        assert phrase in text, (phrase, text)
    assert "guarantee" not in text.lower() and "will profit" not in text.lower()
    assert not [r for r in records if "BELOW THE NEW DEFAULT" in r.getMessage()]


def test_the_switches_page_drew_the_default_and_hid_the_stale_row(tmp_path):
    """One reading serves the boot and ``/api/switches``: the same band, the same words, and the
    page draws the stale-row sentence (a served field with no reader in the page is not a
    feature). The shipped default has none; a settings copy holding 0.09 has it."""
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    body = api_mod._switches_payload(DashboardState(config=cfg), NOW)
    rb = body["cost_gate"]["rich_band"]
    assert rb["band_points"] == pytest.approx(25.0) and rb["default_points"] == 25.0
    assert rb["widened"] is True and rb["below_default"] is False and rb["stale_row"] is None
    assert "WILL BUY" in rb["text"] and "up to +25 points" in rb["text"]
    assert f"Rollback: set {KEY} to 0.09 or 0.05 and restart" in rb["text"]
    assert rb == cost_gate_reading(cfg, None, remedy=remedy_for)["rich_band"] | {
        "sources": rb["sources"]}

    seeded_dir = tmp_path / "seeded"
    seeded_dir.mkdir()
    (seeded_dir / "config_cache.json").write_text(json.dumps({KEY: OLD_BAND}))
    seeded_cfg = {**load_config({}), KEY: OLD_BAND, "data_dir": str(seeded_dir)}
    seeded = api_mod._switches_payload(DashboardState(config=seeded_cfg), NOW)
    srb = seeded["cost_gate"]["rich_band"]
    assert srb["below_default"] is True and srb["band_points"] == pytest.approx(9.0)
    assert srb["stale_row"] and SEEDED_OR_ROLLBACK_WORDS in srb["stale_row"]
    assert CLEAR_BY_NAME in srb["stale_row"]

    out = run_page(f"""
      renderSwitches({js(seeded)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "RICH BAND ROW BELOW THE NEW DEFAULT" in out["html"], out["html"]
    assert "warn" in out["cls"], out
    clean = run_page(f"""
      renderSwitches({js(body)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "BELOW THE NEW DEFAULT" not in clean["html"], clean["html"]
    assert f"{KEY} = 0.25 (default)" in clean["html"], clean["html"]


def test_the_stale_row_sentence_has_a_command_only_when_it_can_name_one():
    """The reading can be asked without a remedy (a caller below the storage layer): the sentence
    then still says both readings, and never prints a command it does not have."""
    cfg = _cfg(**{KEY: OLD_BAND})
    sources = {KEY: "settings row (the built-in default is 0.25)"}
    bare = cost_gate_reading(cfg, sources)["rich_band"]["stale_row"]
    assert bare and SEEDED_OR_ROLLBACK_WORDS in bare and "--apply" in bare
    assert "python -m" not in bare, bare
    named = cost_gate_reading(cfg, sources, remedy=remedy_for)["rich_band"]["stale_row"]
    assert CLEAR_BY_NAME in named
    # a row whose source cannot be read is not called a settings row
    unknown = {KEY: "unknown (no readable copy of the settings table)"}
    assert cost_gate_reading(cfg, unknown, remedy=remedy_for)["rich_band"]["stale_row"] is None


# ================================================================== PROD-PINS-2 (the trade count)
CAP_DOORS = ["loader default", "real-money credentials", "environment line", "settings row",
             "hand-built clamp", "build"]


def _cap_through(door: str, asked, tmp_path):
    env_name = "TBOT_MAX_TRADES_PER_DAY"
    if door == "loader default":
        return load_config(env=dict(PROD))[CAP]
    if door == "real-money credentials":
        got = load_config(env={"TBOT_PROFILE": "paper", VENUE_NAMES[-1]: "x",
                               env_name: str(asked)})
        assert got["profile"] == "prod"
        return got[CAP]
    if door == "environment line":
        return load_config(env={**PROD, env_name: str(asked)})[CAP]
    if door == "settings row":
        return apply_overlay(load_config(env=dict(PROD)), {CAP: asked}, env=dict(PROD))[CAP]
    if door == "hand-built clamp":
        return enforce_profile({**DEFAULTS, CAP: asked}, dict(PROD))[CAP]
    assert door == "build"
    (tmp_path / "config_cache.json").write_text(json.dumps({CAP: asked}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 env_name: str(asked)})
    try:
        return app.config[CAP]
    finally:
        app.close()


@pytest.mark.parametrize("door", CAP_DOORS)
def test_max_trades_per_day_was_unclamped_on_prod(door, tmp_path):
    """The day's entry count was 15 on both profiles and clamped on neither: a row or a TBOT_
    line of 500 passed on a real-money host. ONE result per door: 15."""
    got = _cap_through(door, 500, tmp_path)
    assert got == PROD_CEILINGS[CAP] == 15, f"{door}: prod ran {got!r} trades a day"


def test_max_trades_per_day_ceiling_is_15_and_changes_nothing_on_paper():
    """The ceiling is the paper value (a literal, so the pin does not move if the shipped default
    one day does), an ``int`` like its default, and lower-is-safer; paper is untouched: the same
    15 by default, and a row or a line of 500 is still obeyed there."""
    assert PROD_CEILINGS[CAP] == 15 and type(PROD_CEILINGS[CAP]) is int
    assert DEFAULTS[CAP] == 15 and DEFAULTS[CAP] >= PROD_CEILINGS[CAP]
    assert load_config(env={})[CAP] == 15 == load_config(env=dict(PROD))[CAP]
    assert apply_overlay(load_config(env={}), {CAP: 500}, env={})[CAP] == 500
    assert load_config(env={"TBOT_MAX_TRADES_PER_DAY": "500"})[CAP] == 500
    assert enforce_profile({**DEFAULTS, CAP: 500}, {})[CAP] == 500
    assert enforce_profile({**DEFAULTS}, {})[CAP] == DEFAULTS[CAP]


def test_a_real_money_host_could_only_be_tighter_on_the_trade_count():
    """A ``min``, not a pin: a stricter prod value stands, and a negative (which R16 reads as
    "refuse everything") is kept as written rather than replaced by the looser ceiling."""
    for tight in (1, 2, 5, 14, 15):
        assert enforce_profile({**DEFAULTS, CAP: tight}, dict(PROD))[CAP] == tight, tight
        assert load_config(env={**PROD, "TBOT_MAX_TRADES_PER_DAY": str(tight)})[CAP] == tight
    assert enforce_profile({**DEFAULTS, CAP: -1}, dict(PROD))[CAP] == -1


@pytest.mark.parametrize("junk", [16, 500, 10**9, 15.5, float("nan"), float("inf"), 0, 0.0, False],
                         ids=repr)
def test_the_trade_count_ceiling_let_junk_and_zero_through_enforce_profile(junk):
    """``asked > 15`` is False for NaN, and zero is R16's "no limit" (``if max_trades and ...``,
    ``money._ZERO_IS_NO_LIMIT`` reads it the same way for the first sessions): both walked under
    the plain ``min``. A zero on prod is LOOSER than 15, so it is clamped; on paper it is still
    the host's own documented setting."""
    got = enforce_profile({**DEFAULTS, CAP: junk}, dict(PROD))[CAP]
    assert got == 15, (junk, got)
    if junk == 0:
        assert enforce_profile({**DEFAULTS, CAP: junk}, {})[CAP] == 0, "paper keeps its zero"


def test_the_trade_count_ceiling_reached_the_boot_report_as_a_prod_clamp(tmp_path):
    """The operator-caps report asked for the source of the count and printed the row as obeyed.
    On a prod host holding a row of 500 it must say it was asked 500 and is running 15 -- by
    the reading the boot logs and the page serves -- and must not call the clamp a stale row."""
    (tmp_path / "config_cache.json").write_text(json.dumps({CAP: 500}))
    records = _boot_with_dir(tmp_path, env=dict(PROD))
    caps = [r.getMessage() for r in records if r.getMessage().startswith("operator caps:")]
    assert len(caps) == 1 and f"{CAP}=15" in caps[0], caps
    assert "asked 500, clamped to 15 by the prod profile" in caps[0], caps[0]
    assert not [r for r in records if "OPERATOR CAPS" in r.getMessage()], (
        "a prod clamp is the profile deciding, not a stale row")


def _boot_with_dir(data: Path, env=None):
    cap = _Capture()
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()
    return cap.records


# ============================================================ declared once, read by both doors
def test_the_default_is_declared_once_and_in_range():
    """One declaration: the default, the range, the env door, the table door and the prod literal
    agree, and the key is spelled the same everywhere the tree scan looks for it."""
    assert KEY == "opening_drive_rich_premium_max"
    low, high = RICH_BAND_RANGES[KEY]
    assert low == RICH_BAND_PROD == FAIR_BAND and high == DEFAULTS[KEY] == 0.25
    assert RICH_BAND_PREVIOUS == 0.09 and low < RICH_BAND_PREVIOUS < high
    assert not math.isnan(DEFAULTS[KEY])
    tree = ast.parse((SRC / "storage" / "config_sync.py").read_text())
    literals = {n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert KEY not in literals, (
        "the sync tool names no config key (tests/test_config.py reads string constants to find "
        "keys nothing honours)")
