"""DECAY-HORIZON (13 Oct 2026): the entry decay ceiling runs on a horizon of its own.

The operator, 13 Oct 2026, answering the diagnosis that the opening drive bought nothing from
09:31 to 10:14: "Even short trades with profits are good". The funnel
(``docs/audit/research/live-no-contract-2026-10-13.md``): the cap, the rich-expiry skip and the
decay ceiling of 65% of premium a day -- ``theta_budget 0.20 x 6.5 session hours / 2.0 hours`` --
removed every contract, and 0 of 84 affordable 14 Oct call observations sat under it. The 2.0
hours was the module constant ``ENTRY_DECAY_HORIZON_HOURS``, pinned in QUICK-PROFIT so that
shortening the ladder's hold would not move entries. The ladder has run one hour since 5 Oct
and its +$12 tier touches in 11 to 12 minutes at the median, so a two-hour decay horizon no
longer describes the trade the bot makes.

What is built: a NEW key ``entry_decay_horizon_hours`` (default 1.0, bounds 0.5 to 4.0, paper
only), read by BOTH entry filters through ONE function. What it does NOT claim: admitting these
contracts is a decision to take short trades, not a measured edge (the QUICK-PROFIT ladder
replays at -$167 on the 22 live lots).

Every test is named after the mistake it prevents, and was proved red by reinstating that
mistake (the commands and outputs are in the hand-off report).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import gzip
import json
import logging
import math
from pathlib import Path

import pytest

import tbot
import tbot.app as app_mod
from tbot.app import build
from tbot.compute import contract_selection as cs
from tbot.compute.repricer import round_to_tick
from tbot.config import (
    DEFAULTS,
    ENTRY_DECAY_PROD_HOURS,
    ENTRY_DECAY_RANGES,
    ENV_RANGES,
    PROD_PINNED,
    QUICK_PROFIT_RANGES,
    QUICK_PROFIT_ROLLBACK,
    load_config,
    standing_rollback_rows,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.risk.cost_gate import cost_gate_reading, passes_cost_gate
from tbot.risk.exits import (
    ENTRY_DECAY_HORIZON_HOURS,
    SESSION_HOURS,
    ExitRules,
    daily_decay_fraction,
    entry_decay_ceiling,
    entry_decay_horizon_hours,
)
from tbot.shadow_learning.compute.opening_drive import select_contract
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.page_harness import js, run_page
from tests.test_opening_drive import DAY, _quote, _snapshot
from tests.test_opening_drive import _reading as _read
from tests.test_quick_profit_fix_ceiling import _boot
from tests.test_quick_profit_fix_rollback import _Rows, _Table
from tests.test_the_drive_refusal_reason_reached_the_panel import AT, _propose

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
FIXTURES = Path(__file__).parent / "fixtures"
PROD = {"TBOT_PROFILE": "prod"}
NOW = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
KEY = "entry_decay_horizon_hours"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``. Without this every red/green below could be a statement about another tree."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ------------------------------------------------------------- a contract at a decay rate
def _decaying(rate: float, *, days: int = 1, delta: float = 0.30, strike: float = 402.0,
              right: str = "C", bid: float = 0.74, ask: float = 0.76) -> OptionQuote:
    """A liquid, affordable, cost-gate-clean contract whose theta is ``rate`` of its mid a day.

    $0.74 / $0.76 is a $2 round-trip friction (inside the $3.00 line), a $0.75 premium (over the
    $0.50 floor), a 2.7% spread (inside the 5% gate) and $76 a contract (inside any budget the
    drive has), so the decay ceiling is the one thing between this contract and a pick.
    """
    mid = (bid + ask) / 2.0
    return dataclasses.replace(
        _quote(strike, right, DAY + dt.timedelta(days=days), bid=bid, ask=ask,
               delta=delta if right == "C" else -delta),
        theta=-rate * mid)


def _pick(quotes, cfg, direction: str = "up", **kw):
    """The drive's own ``select_contract`` over the test book the drive tests use."""
    return select_contract(_snapshot(quotes), _read(direction), asof=DAY, config=cfg, **kw)


# ======================================================================= the ceiling
def test_the_entry_decay_ceiling_ignored_the_one_hour_hold_the_ladder_now_runs():
    """The reproduction (13 Oct 2026, 10:14 ET): the exit ladder runs a ONE-hour hold, and the
    entry filters still priced a contract against a two-hour one, a 65% a day ceiling that
    refused every affordable 1-DTE call (82 to 105% a day, median 95%). On the shipped
    configuration the horizon is the ladder's one hour, the ceiling is 130%, and the contract
    the diagnosis named is taken."""
    cfg = load_config(env={})
    assert cfg["max_hold_hours"] == 1.0, "premise: the ladder runs one hour"
    assert cfg[KEY] == cfg["max_hold_hours"] == 1.0
    assert entry_decay_ceiling(cfg) == pytest.approx(1.30)

    ninety_five = _decaying(0.95)
    chosen = _pick([ninety_five], cfg)
    assert chosen is not None and chosen.occ_symbol == ninety_five.occ_symbol, (
        "a 95%-a-day 1-DTE call, the median of the 84 observations, is still refused")
    # the old horizon is the old answer: nothing is bought at 95% a day under two hours
    assert _pick([ninety_five], {**cfg, KEY: 2.0}) is None


def test_the_decay_ceiling_boundary_moved_with_the_horizon_and_not_before_it():
    """The counter-case, so this is not a drive that stopped refusing: at one hour the line is
    130% exactly, 129% passes and 131% is refused; at two hours it is 65%."""
    cfg = load_config(env={})
    inside, outside = _decaying(1.29), _decaying(1.31)
    assert _pick([inside], cfg) is not None
    assert _pick([outside], cfg) is None
    at_two = {**cfg, KEY: 2.0}
    assert _pick([_decaying(0.64)], at_two) is not None
    assert _pick([_decaying(0.66)], at_two) is None
    # (The unmeasured-theta counter-case has a test of its own below.)
    assert ExitRules().assumed_daily_decay < 1.30 and ExitRules().assumed_daily_decay > 0.65


@pytest.mark.parametrize("horizon", [0.5, 1.0, 1.5, 2.0, 4.0])
@pytest.mark.parametrize("theta", [None, 0.0, 0.31])
def test_an_unreadable_theta_was_admitted_under_the_one_hour_ceiling(horizon, theta):
    """The consequence nobody asked for, and the reason ``_too_fast`` no longer compares.

    An unmeasured theta used to be refused BY ARITHMETIC: it was charged at the ladder's assumed
    118.8% a day and the ceiling was 65%. At a one-hour horizon the ceiling is 130%, the same
    comparison passes, and every contract with no theta -- ``chain._f`` reads a vendor's ``--``
    as 0.0, 637 of the 4,720 rows of the 09-03 capture -- would have been bought on a change
    that only meant to move a horizon. "Unknown is not zero", and zero is the permissive answer:
    refused at EVERY horizon in the bounds, by the drive and by the desk's universe alike.
    A positive theta (0.31 here) is a vendor sign error, also unreadable, and also refused.
    """
    assert ExitRules().assumed_daily_decay < 1.30, "premise: the comparison would have passed"
    cfg = {**load_config(env={}), KEY: horizon}
    unknown = dataclasses.replace(_decaying(0.5), theta=theta)
    assert _pick([unknown], cfg) is None, f"theta={theta} was bought at a {horizon} h horizon"
    # the counter-case, so this is not a drive that refuses everything: the same contract with
    # a measured, slow theta is bought at every one of those horizons
    assert _pick([_decaying(0.20)], cfg) is not None


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize("horizon", [0.5, 1.0, 2.0])
@pytest.mark.parametrize("theta", [NAN, INF, -INF])
def test_a_nan_theta_passed_the_decay_ceiling(horizon, theta):
    """The drive's decay test read a NaN theta as a slow one and PICKED the contract at 96% a day
    (found 13 Oct 2026, beside this change). ``theta >= 0.0`` is False for NaN, so it was not "no
    decay", and ``abs(nan) / mid > ceiling`` is False, so it was not "too fast"; the docstring
    said unknown counts as yes. ``inf`` and ``-inf`` are no reading either (``-inf`` was refused
    only because the quotient happens to be infinite). Refused at every horizon, by the
    selection and by the desk's universe (the next test) through one definition of "unreadable".
    """
    cfg = {**load_config(env={}), KEY: horizon}
    victim = dataclasses.replace(_decaying(0.96), theta=theta)
    assert _pick([victim], cfg) is None, f"theta={theta} was picked at a {horizon} h horizon"
    # the same contract with a READABLE theta of 96% a day: inside the one-hour ceiling, over
    # the two-hour one -- so the refusal above is the theta, not the contract
    readable = _pick([_decaying(0.96)], cfg)
    assert (readable is not None) is (horizon < 1.4)


def test_a_nan_mid_under_a_finite_theta_passed_the_decay_ceiling():
    """The other operand: a theta whose absolute value is finite over a mid that is NaN (or
    infinite, or zero, or negative) is not a rate either. Asked of the one function both entry
    filters use, because the selection would refuse such a contract at a LATER stage anyway and
    a test through ``select_contract`` could not tell the decay stage from the liquidity one."""
    assert daily_decay_fraction(-0.9, NAN) is None
    assert daily_decay_fraction(-0.9, INF) is None
    assert daily_decay_fraction(-0.9, 0.0) is None
    assert daily_decay_fraction(-0.9, -0.75) is None
    assert daily_decay_fraction(NAN, 0.75) is None
    assert daily_decay_fraction(INF, 0.75) is None
    assert daily_decay_fraction(-INF, 0.75) is None
    assert daily_decay_fraction(NAN, NAN) is None
    assert daily_decay_fraction(None, 0.75) is None
    assert daily_decay_fraction(-0.9, None) is None
    assert daily_decay_fraction(0.0, 0.75) is None and daily_decay_fraction(0.1, 0.75) is None
    # and a readable pair is the rate, to the digit
    assert daily_decay_fraction(-0.75, 0.75) == pytest.approx(1.0)
    assert daily_decay_fraction(-0.375, 0.75) == pytest.approx(0.5)
    # through the selection: a NaN quote is never picked, whichever stage refuses it
    for bid, ask in ((NAN, NAN), (INF, INF)):
        q = dataclasses.replace(_decaying(0.5), bid=bid, ask=ask)
        assert _pick([q], load_config(env={})) is None
    # and at the DECAY stage itself, which is where the guard lives in the drive: the stage
    # the selection and the funnel both ask (``DriveFilter.slow_enough``), at every horizon
    from tbot.shadow_learning.compute.opening_drive import DriveFilter

    for horizon in (0.5, 1.0, 2.0):
        flt = DriveFilter.build(_read(), asof=DAY, vols=None, budget=250.0, offered=None,
                                config={**load_config(env={}), KEY: horizon})
        readable = _decaying(0.20)
        assert flt.slow_enough(readable) and not flt.decay_is_unreadable(readable)
        for bad in (dataclasses.replace(readable, theta=NAN),
                    dataclasses.replace(readable, theta=INF),
                    dataclasses.replace(readable, theta=-INF),
                    dataclasses.replace(readable, theta=None),
                    dataclasses.replace(readable, bid=NAN, ask=NAN),
                    dataclasses.replace(readable, bid=0.0, ask=0.0)):
            assert not flt.slow_enough(bad), (horizon, bad.theta, bad.bid)
            assert flt.decay_is_unreadable(bad)


@pytest.mark.parametrize("horizon", [0.5, 1.0, 2.0])
@pytest.mark.parametrize("theta", [None, NAN, INF, -INF])
def test_the_desk_universe_admitted_a_contract_with_no_theta_under_the_one_hour_ceiling(
        horizon, theta):
    """The desk's half: ``_candidate_universe`` charged an unreadable theta at the assumed
    118.8% and compared it with the ceiling, so 130% admitted it. The recorded row with its
    theta removed must be dropped by the universe at every horizon while the measured one stays."""
    from tbot.compute.marketview import build_view

    snap, day = recorded_books()[0][1:]
    cfg = {**load_config(env={}), KEY: horizon}
    rules = ExitRules()

    def universe(snapshot):
        view = build_view(snapshot, [], now=snapshot.ingest_ts)
        return app_mod._candidate_universe(
            view, config=cfg, cap=250.0,
            exit_rules=dataclasses.replace(rules, max_hold_hours=horizon), session=day)

    base = universe(snap)
    kept = [r.occ_symbol for r in base["rows"]]
    assert kept, "premise: the recorded book keeps at least one contract at this horizon"
    victim = kept[0]
    blanked = dataclasses.replace(
        snap, quotes=[dataclasses.replace(q, theta=theta) if q.occ_symbol == victim else q
                      for q in snap.quotes])
    after = [r.occ_symbol for r in universe(blanked)["rows"]]
    assert victim not in after, f"theta={theta} stayed in the desk's universe"
    assert set(after) == set(kept) - {victim}, "removing one theta moved other contracts"


@pytest.mark.parametrize("ladder_hold", [0.5, 1.0, 2.0, 4.0])
def test_the_ladders_hold_moved_the_entry_decay_ceiling_under_the_new_key(ladder_hold):
    """QUICK-PROFIT's rule still holds under the new key: the LADDER's ``max_hold_hours`` moves
    nothing about what is bought, whatever it is set to. The entry horizon is its own setting."""
    cfg = {**load_config(env={}), "max_hold_hours": ladder_hold}
    assert entry_decay_ceiling(cfg) == pytest.approx(1.30)
    assert _pick([_decaying(1.0)], cfg) is not None
    assert _pick([_decaying(1.4)], cfg) is None


def test_the_boot_ceiling_said_a_number_the_drive_did_not_enforce():
    """The sentence the boot logs and the page serves is the arithmetic the drive applies:
    for a spread of horizons, the rate just under the stated ceiling is bought and the rate just
    over it is refused, through the real ``select_contract``."""
    for horizon in (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0):
        cfg = {**load_config(env={}), KEY: horizon}
        stated = cost_gate_reading(cfg)["entry_decay"]["ceiling_fraction_per_day"]
        assert stated == pytest.approx(0.20 * SESSION_HOURS / horizon)
        assert stated == pytest.approx(entry_decay_ceiling(cfg))
        assert _pick([_decaying(stated * 0.98)], cfg) is not None, horizon
        assert _pick([_decaying(stated * 1.02)], cfg) is None, horizon


# ====================================================================== equivalence
def _entry_snapshot(entry: dict) -> tuple[ChainSnapshot, dt.date]:
    """One REAL decision's recorded Webull chain, through no rule of ours."""
    nan = float("nan")

    def num(v):
        return nan if v is None else float(v)

    ingest = dt.datetime.fromisoformat(entry["snapshot_ingest_ts"])
    quotes = [OptionQuote(
        occ_symbol=r["occ_symbol"], root=r.get("root") or "TSLA",
        expiry=dt.date.fromisoformat(r["expiry"]), right=r["right"], strike=float(r["strike"]),
        bid=num(r["bid"]), ask=num(r["ask"]), bid_size=r.get("bid_size"),
        ask_size=r.get("ask_size"), last=num(r.get("last")), volume=num(r.get("volume")),
        open_interest=num(r.get("open_interest")), iv=num(r.get("iv")), delta=num(r.get("delta")),
        gamma=num(r.get("gamma")), theta=None if r.get("theta") is None else float(r["theta"]),
        vega=num(r.get("vega"))) for r in entry["rows"]]
    snap = ChainSnapshot(source="webull_chain", snapshot_ts=ingest, ingest_ts=ingest,
                         spot=float(entry["underlying_last"]), quotes=quotes,
                         publisher_stamped=True)
    return snap, dt.date.fromisoformat(entry["market_date"])


def _case_snapshot(case: dict) -> tuple[ChainSnapshot, dt.date]:
    """One recorded ``webull_chain`` book of the cost-alternatives fixture."""
    block = case["snapshot"]
    common = block["common"]
    nan = float("nan")
    quotes = []
    for row in block["rows"]:
        r = dict(zip(block["fields"], row, strict=True))

        def num(k, r=r):
            return nan if r.get(k) is None else float(r[k])

        quotes.append(OptionQuote(
            occ_symbol=r["occ_symbol"], root=common["root"],
            expiry=dt.date.fromisoformat(r["expiry"]), right=r["right"], strike=float(r["strike"]),
            bid=num("bid"), ask=num("ask"), bid_size=r["bid_size"], ask_size=r["ask_size"],
            last=nan, volume=nan, open_interest=num("open_interest"), iv=num("iv"),
            delta=num("delta"), gamma=num("gamma"),
            theta=None if r["theta"] is None else float(r["theta"]), vega=num("vega")))
    ingest = dt.datetime.fromisoformat(common["ingest_ts"])
    snap = ChainSnapshot(source="webull_chain", snapshot_ts=ingest, ingest_ts=ingest,
                         spot=float(common["underlying_last"]), quotes=quotes,
                         publisher_stamped=True)
    return snap, dt.date.fromisoformat(case["market_date"])


def recorded_books() -> list[tuple[str, ChainSnapshot, dt.date]]:
    """Every recorded Webull chain the repository holds: 12 real decisions and 2 cost-alternatives
    books, each ~450 to ~650 contracts."""
    with gzip.open(FIXTURES / "open_clock_real_entries.json.gz", "rt") as fh:
        entries = json.load(fh)["entries"]
    out = []
    for i, e in enumerate(entries):
        snap, day = _entry_snapshot(e)
        out.append((f"entry{i:02d}@{e['decision_at'][:16]}", snap, day))
    cases = json.loads((FIXTURES / "cost_alternatives_snapshots.json").read_text())["cases"]
    for c in cases:
        snap, day = _case_snapshot(c)
        out.append((f"book@{c['fill_at'][:16]}", snap, day))
    return out


BUDGETS = (137.95, 250.0)
"""Today's live cap and the desk's own dollar ceiling."""


def _drive_picks(cfg, books, *, dirs=("up", "down")):
    out = {}
    for label, snap, day in books:
        for direction in dirs:
            for budget in BUDGETS:
                reading = dataclasses.replace(_read(direction), at=snap.ingest_ts)
                q = select_contract(snap, reading, asof=day, config=cfg, budget=budget)
                out[(label, direction, budget)] = None if q is None else q.occ_symbol
    return out


def test_a_two_hour_horizon_changed_the_old_pick(monkeypatch):
    """Equivalence. With ``entry_decay_horizon_hours`` at 2.0 the drive picks, for calls and for
    puts, at both budgets, on EVERY recorded Webull chain, exactly the contract the code before
    this change picked. The "before" is the same ``select_contract`` with the function that
    now supplies the horizon replaced by the constant the old line used (``max(float(
    ENTRY_DECAY_HORIZON_HOURS), 1e-9)`` over 2.0): not a copy of the rule, the rule itself."""
    books = recorded_books()
    assert len(books) == 14 and all(len(s.quotes) > 400 for _, s, _ in books)
    cfg = load_config(env={})

    new = _drive_picks({**cfg, KEY: 2.0}, books)
    absent = _drive_picks({k: v for k, v in cfg.items() if k != KEY}, books)

    with monkeypatch.context() as patched:
        patched.setattr(cs, "entry_decay_horizon_hours", lambda config=None: 2.0)
        old = _drive_picks(cfg, books)

    assert new == old, {k: (old[k], new[k]) for k in new if new[k] != old[k]}
    assert absent == old, "a configuration that names no horizon moved a pick"
    # An oracle that does not go through the horizon function at all: the same 65% ceiling
    # reached by the OTHER input of the same formula (a theta budget of 0.10 over the shipped
    # one hour is 0.10 x 6.5 / 1.0). If the drive stopped reading the key, this still would not
    # agree with a horizon of 2.0 at the shipped ladder hold of 1.0.
    scaled = _drive_picks({**cfg, KEY: 1.0, "theta_budget": 0.10}, books)
    assert scaled == new, {k: (scaled[k], new[k]) for k in new if new[k] != scaled[k]}

    # Guard against a vacuous file: the default horizon really does pick differently here.
    moved = _drive_picks(cfg, books)
    changed = [k for k in moved if moved[k] != old[k]]
    assert changed, "the new default picked exactly what two hours picked: the test sees nothing"
    # and the pick never became something the old ceiling would not have allowed, from the
    # contracts both horizons share: a looser ceiling can only ADD candidates to the nearest
    # expiry, so the new pick is on the same or an earlier expiry than the old one.
    for key in changed:
        a, b = old[key], moved[key]
        if a is not None and b is not None:
            assert b[4:10] <= a[4:10], (key, a, b)


def test_a_two_hour_horizon_changed_the_desks_filter_too():
    """The desk half of the equivalence: ``_candidate_universe`` with the exit rules the call
    site now builds (the hold REPLACED by the horizon) refuses exactly what it refused when the
    call site passed the constant, on a recorded chain, at 2.0."""
    from tbot.compute.marketview import build_view

    snap, day = recorded_books()[0][1:]
    now = snap.ingest_ts
    view = build_view(snap, [], now=now)
    cfg = load_config(env={})
    rules = ExitRules()

    def universe(horizon):
        return app_mod._candidate_universe(
            view, config=cfg, cap=250.0,
            exit_rules=dataclasses.replace(rules, max_hold_hours=horizon), session=day)

    old = universe(ENTRY_DECAY_HORIZON_HOURS)
    new = universe(entry_decay_horizon_hours({**cfg, KEY: 2.0}))
    assert [r.occ_symbol for r in new["rows"]] == [r.occ_symbol for r in old["rows"]]
    assert new["decay_ceiling"] == old["decay_ceiling"] == pytest.approx(0.65)
    # and the shipped one-hour horizon is the larger set, which is the whole of the change
    wide = universe(entry_decay_horizon_hours(cfg))
    assert wide["decay_ceiling"] == pytest.approx(1.30)
    assert {r.occ_symbol for r in old["rows"]} <= {r.occ_symbol for r in wide["rows"]}
    assert len(wide["rows"]) > len(old["rows"]), "the horizon admitted nothing: a vacuous change"


def test_the_horizon_admitted_more_contracts_than_two_hours_on_the_recorded_books():
    """What the change buys on the repository's own recorded books, in contracts that pass the
    whole drive funnel (the offered price and the cost gate included): counted, not claimed.
    The number is printed by the hand-off report; here it is only held to be larger."""
    totals = {1.0: 0, 2.0: 0}
    for _label, snap, day in recorded_books():
        for direction in ("up", "down"):
            for horizon in totals:
                cfg = {**load_config(env={}), KEY: horizon}
                seen: list[OptionQuote] = []

                def offered(q, seen=seen):
                    seen.append(q)
                    return round_to_tick(float(q.ask), "up")

                select_contract(snap, dataclasses.replace(_read(direction), at=snap.ingest_ts),
                                asof=day, config=cfg, budget=137.95, offered=offered)
                totals[horizon] += sum(
                    1 for q in seen
                    if passes_cost_gate(q.round_trip_friction(), q.ask, cfg,
                                        limit_price=round_to_tick(float(q.ask), "up")))
    assert totals[1.0] > totals[2.0] >= 0, totals


# =========================================================================== prod
@pytest.mark.parametrize("bad_row", [1.0, 0.5, 1.5, 4.0])
def test_a_prod_host_ran_the_papers_decay_horizon(bad_row):
    """The reproduction of QUICK-PROFIT-2 F7 in a new place: a prod profile (or any real-money
    venue's credentials, which force it) must run the two hours the filters were measured on,
    through ALL THREE doors -- the loader, a settings row, and the environment."""
    # (1) the loader: the profile alone
    assert load_config(env=dict(PROD))[KEY] == 2.0
    assert PROD_PINNED[KEY] == ENTRY_DECAY_PROD_HOURS == 2.0
    # a real-money venue's credentials force prod whatever TBOT_PROFILE says
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert venue["profile"] == "prod" and venue[KEY] == 2.0
    # (2) the environment door, applied after the profile's pin
    env_line = {**PROD, "TBOT_ENTRY_DECAY_HORIZON_HOURS": str(bad_row)}
    assert load_config(env=env_line)[KEY] == 2.0
    # (3) the settings-row door, applied after the environment AND after the table
    prod = load_config(env=dict(PROD))
    merged = apply_overlay(prod, {KEY: bad_row}, env=dict(PROD))
    assert merged[KEY] == 2.0
    # ...and the effective ceiling the filters apply on that host is 65%
    assert entry_decay_ceiling(merged) == pytest.approx(0.65)
    assert _pick([_decaying(0.95)], merged) is None


def test_a_prod_host_booted_with_the_papers_decay_horizon(tmp_path):
    """Through the boot, not the function: the configuration the application is BUILT with, and
    the consumers on it, on a prod profile with the paper horizon asked for in a row and a line."""
    (tmp_path / "config_cache.json").write_text(json.dumps({KEY: 1.0}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_ENTRY_DECAY_HORIZON_HOURS": "1.0"})
    try:
        assert app.config[KEY] == 2.0
        assert entry_decay_horizon_hours(app.config) == 2.0
        assert _pick([_decaying(0.95)], app.config) is None
    finally:
        app.close()


def test_the_paper_account_kept_the_horizon_it_was_given():
    """The counter-case: the pin is prod's. Paper obeys a row and a line inside the bounds."""
    paper = load_config(env={})
    assert apply_overlay(paper, {KEY: 1.5}, env={})[KEY] == 1.5
    assert load_config(env={"TBOT_ENTRY_DECAY_HORIZON_HOURS": "3"})[KEY] == 3.0
    assert load_config(env={})[KEY] == 1.0


def test_the_entry_decay_horizon_has_one_value_in_three_places():
    """The two hours prod runs, the two hours a horizon-less configuration reads and the two
    hours the ladder had before QUICK-PROFIT are one number, never three copies of it."""
    from dataclasses import fields

    declared = next(f.default for f in fields(ExitRules) if f.name == "max_hold_hours")
    assert (declared == ENTRY_DECAY_HORIZON_HOURS == ENTRY_DECAY_PROD_HOURS
            == QUICK_PROFIT_ROLLBACK["max_hold_hours"] == PROD_PINNED[KEY] == 2.0)
    assert entry_decay_horizon_hours({}) == entry_decay_horizon_hours(None) == 2.0
    assert DEFAULTS[KEY] == 1.0


# ======================================================================= the desk
@pytest.fixture()
def desk_app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _desk_reading(app, snapshot, monkeypatch, **overrides):
    """Run the real proposer once and return what ``_candidate_universe`` was handed and gave."""
    seen: dict = {}
    real = app_mod._candidate_universe

    def spy(view, **kw):
        out = real(view, **kw)
        seen["hold"] = kw["exit_rules"].max_hold_hours
        seen["ceiling"] = out["decay_ceiling"]
        seen["rows"] = len(out["rows"])
        return out

    app.config.update(overrides)
    with monkeypatch.context() as patched:
        patched.setattr(app_mod, "_candidate_universe", spy)
        _propose(app, snapshot, ingest=AT + dt.timedelta(minutes=15))
    return seen


def test_the_signal_desk_kept_the_pinned_horizon(desk_app, snapshot, monkeypatch):
    """The desk's candidate universe (the one set the news path and the signal desk both score)
    was handed the PINNED constant, so the drive would have bought a 95%-a-day contract the desk
    could not even rank. Through the real proposer: the universe is built on the same horizon
    the drive's ``select_contract`` reads, for the shipped value and for others."""
    for horizon, ceiling in ((1.0, 1.30), (2.0, 0.65), (3.0, 0.2 * SESSION_HOURS / 3.0)):
        seen = _desk_reading(desk_app, snapshot, monkeypatch, **{KEY: horizon})
        assert seen, "the proposer never built the desk's candidate universe"
        assert seen["hold"] == pytest.approx(horizon)
        assert seen["ceiling"] == pytest.approx(ceiling)
        assert seen["ceiling"] == pytest.approx(entry_decay_ceiling(desk_app.config))
    # the ladder's own hold, a different key, did not travel into the desk's filter
    seen = _desk_reading(desk_app, snapshot, monkeypatch, **{KEY: 1.0, "max_hold_hours": 4.0})
    assert seen["hold"] == pytest.approx(1.0)
    # and a configuration that names no horizon is the old two hours
    desk_app.config.pop(KEY)
    seen = _desk_reading(desk_app, snapshot, monkeypatch)
    assert seen["hold"] == pytest.approx(2.0) and seen["ceiling"] == pytest.approx(0.65)


def test_the_two_entry_filters_read_the_horizon_through_one_function():
    """Structural: the drive's stage object (``DriveFilter.build``, which ``select_contract`` and
    the funnel both build) and the proposer name :func:`entry_decay_horizon_hours`, and neither
    names the pinned constant or reads the key (or the ladder's hold) itself."""
    def calls(path: Path, owner: str | None, fn_name: str) -> tuple[set[str], set[str], set[str]]:
        tree = ast.parse(path.read_text())
        scope = tree if owner is None else next(
            n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == owner)
        fn = next(n for n in ast.walk(scope)
                  if isinstance(n, ast.FunctionDef) and n.name == fn_name)
        called = {n.func.id for n in ast.walk(fn)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        keys = {n.value for n in ast.walk(fn)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        return called, names, keys

    for path, owner, fn in ((SRC / "compute" / "contract_selection.py", "DriveFilter", "build"),
                            (SRC / "app.py", None, "_make_proposer")):
        called, names, keys = calls(path, owner, fn)
        assert "entry_decay_horizon_hours" in called, f"{fn} does not call the one reader"
        assert "ENTRY_DECAY_HORIZON_HOURS" not in names, f"{fn} still names the pinned constant"
        assert KEY not in keys, f"{fn} reads the key itself instead of through the function"
    # and the selection really goes through that stage object (not a second copy of the ceiling)
    _, select_names, _ = calls(SRC / "compute" / "contract_selection.py", None, "select_contract")
    assert "DriveFilter" in select_names


# ===================================================================== the reading
def test_the_boot_said_nothing_about_the_decay_ceiling():
    """The boot logged the cost gate's ceiling in dollars and the operator's caps, and not the
    ceiling that decided there was no trade: 65% of premium a day, from a constant no log
    mentioned. It is one INFO line now, with the percent and the SOURCE of the horizon."""
    records = _boot()
    lines = [r.getMessage() for r in records
             if r.levelno == logging.INFO and r.getMessage().startswith("entry decay ceiling:")]
    assert len(lines) == 1, [r.getMessage() for r in records if "decay" in r.getMessage()]
    text = lines[0]
    assert "130% of its premium a day" in text, text
    assert "entry decay horizon of 1 h" in text, text
    assert f"{KEY}=1.0 [default]" in text, text
    assert not [r for r in records if r.levelno >= logging.ERROR
                and "ENTRY DECAY" in r.getMessage()]

    row = [r.getMessage() for r in _boot(rows={KEY: 2.0}) if r.levelno == logging.INFO
           and r.getMessage().startswith("entry decay ceiling:")]
    assert len(row) == 1 and "65% of its premium a day" in row[0], row
    assert f"{KEY}=2.0 [settings row (the built-in default is 1.0)]" in row[0], row

    env = [r.getMessage() for r in _boot(env={"TBOT_ENTRY_DECAY_HORIZON_HOURS": "0.5"})
           if r.levelno == logging.INFO and r.getMessage().startswith("entry decay ceiling:")]
    assert len(env) == 1 and "260% of its premium a day" in env[0], env
    assert f"{KEY}=0.5 [environment]" in env[0], env

    prod = [r.getMessage() for r in _boot(env=dict(PROD), rows={KEY: 1.0}) if
            r.levelno == logging.INFO and r.getMessage().startswith("entry decay ceiling:")]
    assert len(prod) == 1 and "65% of its premium a day" in prod[0], prod
    assert "pinned at 2 h by the prod profile" in prod[0], prod


def test_the_cost_gate_reading_and_the_switches_page_said_two_ceilings(tmp_path):
    """One function serves the boot line and ``/api/switches``: the same ceiling, the same
    source, and the page draws it (the repository's own rule: a served field with no reader in
    the page is not a feature)."""
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    body = api_mod._switches_payload(DashboardState(config=cfg), NOW)
    ed = body["cost_gate"]["entry_decay"]
    assert ed["ceiling_percent_per_day"] == pytest.approx(130.0)
    assert ed["horizon_hours"] == 1.0 and ed["sources"][KEY] == "default"
    assert ed == cost_gate_reading(cfg, None)["entry_decay"] | {"sources": ed["sources"]}
    assert ed["ladder_hold_hours"] == cfg["max_hold_hours"]

    out = run_page(f"""
      renderSwitches({js(body)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "Entry decay:" in out["html"] and "130% of its premium a day" in out["html"], out
    assert f"{KEY} = 1 (default)" in out["html"], out["html"]

    prod_cfg = load_config(dict(PROD)) | {"data_dir": str(tmp_path)}
    prod = api_mod._switches_payload(DashboardState(config=prod_cfg), NOW)["cost_gate"]
    assert prod["entry_decay"]["ceiling_percent_per_day"] == pytest.approx(65.0)
    assert "pinned at 2 h by the prod profile" in prod["entry_decay"]["sources"][KEY]


def test_an_unusable_horizon_in_the_configuration_was_said_nowhere():
    """A value the filters REFUSE and fall back from (a hand-built configuration; the doors keep
    the default) is a sentence in the reading, not a silent two-hour run."""
    bad = {**load_config(env={}), KEY: 99.0}
    reading = cost_gate_reading(bad, {KEY: "settings row"})["entry_decay"]
    assert reading["horizon_hours"] == 2.0
    assert reading["problem"] and "99" in reading["problem"] and "settings row" in reading["problem"]
    assert cost_gate_reading(load_config(env={}))["entry_decay"]["problem"] is None


# ===================================================================== the bounds
@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("value", [0.49, 0.25, 4.01, 99.0, 0.0, -1.0, float("nan"), float("inf")])
def test_an_out_of_range_horizon_was_accepted(door, value, caplog):
    """``TBOT_ENTRY_DECAY_HORIZON_HOURS=99`` (a 13% ceiling that refuses everything) and ``=0.01``
    (a 1,300% one that refuses nothing) must not load as written, by either door.

    Environment: refused at ERROR naming the variable, and the shipped default stands (the
    QUICK-PROFIT keys' rule). Settings row: refused with a complaint and the standing value kept
    (the table's rule: refused rather than clamped)."""
    if door == "environment":
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={"TBOT_ENTRY_DECAY_HORIZON_HOURS": str(value)})
        assert cfg[KEY] == DEFAULTS[KEY], f"{value} was obeyed"
        assert any(r.levelno >= logging.ERROR
                   and "TBOT_ENTRY_DECAY_HORIZON_HOURS" in r.getMessage()
                   for r in caplog.records), "the refusal was not said at ERROR"
    else:
        accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
        assert KEY not in accepted, f"a row of {value} was accepted"
        assert complaints and KEY in complaints[0]


@pytest.mark.parametrize("value", [0.5, 0.75, 1.0, 2.0, 4.0])
def test_a_horizon_inside_the_bounds_was_refused(value):
    """The counter-case, the ends and the documented way back (2.0) included, at both doors."""
    accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
    assert accepted == {KEY: value} and not complaints
    assert load_config(env={"TBOT_ENTRY_DECAY_HORIZON_HOURS": str(value)})[KEY] == value


def test_a_hand_built_configuration_with_an_unusable_horizon_loosened_the_ceiling(caplog):
    """The last guard, in the one reader: out of range, not a number or a bool is the two hours
    (the tighter ceiling) and is said at ERROR once; it never reaches a divide-by-zero or a
    1,300% ceiling that refuses nothing."""
    for bad in (0.0, -2.0, 0.01, 4.5, 1e9, float("nan"), float("inf"), "1.0", True):
        with caplog.at_level(logging.ERROR, logger="tbot.risk.exits"):
            assert entry_decay_horizon_hours({KEY: bad}) == 2.0, bad
        assert math.isfinite(entry_decay_ceiling({KEY: bad}))
    assert entry_decay_horizon_hours({KEY: 1}) == 1.0, "an int inside the bounds is a number"


def test_the_two_doors_were_given_different_bounds_for_the_horizon():
    """One declaration, two doors: a drift between them is how a value is legal by one road and
    refused by the other (``QUICK_PROFIT_RANGES``' rule, applied to the new key)."""
    assert ENV_RANGES[KEY] == BOUNDS[KEY] == ENTRY_DECAY_RANGES[KEY] == (0.5, 4.0)
    assert KEY not in QUICK_PROFIT_RANGES and KEY in DEFAULTS
    low, high = ENTRY_DECAY_RANGES[KEY]
    assert low <= ENTRY_DECAY_PROD_HOURS <= high, "the way back must be a legal value"


# ==================================================================== the rollback
def test_the_horizon_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default (1.0) IS the paper decision, so the documented way back is a ROW at
    2.0 -- and ``config_sync``'s bare ``--apply`` deleted every disagreeing row, which re-seeds
    1.0 and silently undoes the rollback (the QUICK-PROFIT-2 F9 mistake, in a new key)."""
    rows = {KEY: 2.0}
    config = load_config(env={})
    assert standing_rollback_rows(config, rows) == {KEY}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift, cleared by name as ever
    other = {KEY: 1.5}
    assert standing_rollback_rows(config, other) == frozenset()
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for(KEY) in lines[0]


# ============================================================== the entry-arms registry
def test_the_entry_arms_registry_pooled_picks_made_under_a_different_decay_horizon():
    """The entry-arms registry hashes every number that decides WHICH contract the control buys
    so output made under another rule never pools with the old. The horizon decides it now, and
    a hash that did not move with it would pool 130%-a-day picks with 65%-a-day ones. Adding the
    key moves every registry hash ONCE, which is expected; moving the value moves it again."""
    from tbot.shadow_learning.research import entry_arms as ea
    from tests.test_entry_arms import CFG

    assert KEY in ea.SELECTION_CONFIG_KEYS
    base = ea.registry_hash(CFG)
    assert ea.registry_hash(dict(CFG, **{KEY: 2.0 if CFG.get(KEY) != 2.0 else 1.0})) != base
    assert ea.protocol(CFG)["selection"]["config"][KEY] == entry_decay_horizon_hours(CFG)
    # a configuration with no horizon is recorded at the two hours the drive reads for it
    assert ea.protocol({})["selection"]["config"][KEY] == 2.0

