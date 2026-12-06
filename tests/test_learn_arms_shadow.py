"""The friction ceiling hid every longer-dated contract from the record (LEARN-RICH-SHADOW 2).

14 Oct 2026, a read-only replay of 12 recorded fire sessions
(``docs/audit/research/arms-replay-2026-10-14.md``): a $330 cap and unbounded delta bought the
SAME contract as the drive in 9 of 9 sessions. What decides the buy is the $3.00 friction ceiling
(R6, the cost gate) plus the 5% spread rule; under them a 5-9 DTE contract was eligible in 2 of 12
fire sessions and a 10+ DTE contract in 0 of 12. The drive only ever sees far-OTM 1-2 DTE
tickets. Moving the ceiling is the operator's section-4 decision and has not been made, so the
evidence is collected RECORD-ONLY: on the first cycle the drive fires in a session, per direction,
the contract three ARMS would have taken with the cost gate, the spread rule and the rich skip
lifted (N0 the nearest legal expiry, L1 the nearest 5-9 DTE, L2 the nearest 10+ DTE), one row per
arm per session per direction, graded by the same resolver.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import importlib.util
import io
import logging
import pathlib
import random

import pytest
from fastapi.testclient import TestClient

import tbot.app as app_module
import tbot.compute.contract_selection as selection_module
from tbot.app import _make_proposer, _stage_arms, build
from tbot.compute.marketview import EntryLimit
from tbot.compute.timeto import market_date
from tbot.compute.volatility import VolReading
from tbot.config import DEFAULTS, load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.shadow_learning.compute.opening_drive import (
    ARM_COST_GATE,
    ARM_RICH_SKIP,
    ARM_SPREAD,
    ArmPick,
    DriveFilter,
    arm_picks,
    select_contract,
)
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.storage.option_book import OptionBookRecorder
from tbot.web import api as api_module
from tbot.web.api import DashboardState, create_app
from tests._recorded_drive_chains import BASE, recorded_chains
from tests.legacy_chart_gate import LEGACY_NO_CHART_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY
from tests.page_harness import js, run_page

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
ARMS = shadow_db.ARM_SIGNALS
CAP = 137.95
BIG = 330.0


# ================================================================== the book
@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _price_recorded(q):
    """The drive's pricing on an unshifted book: the recorded ask."""
    return float(q.ask)


def _vols(rec, premium_pts: float | None):
    """Every tradeable expiry priced ``premium_pts`` over realised, or no surface at all."""
    if premium_pts is None:
        return None
    return {e: VolReading(expiry=e, dte=(e - rec.asof).days, implied=0.30 + premium_pts / 100,
                          realised=0.30, contracts=40)
            for e in sorted({q.expiry for q in rec.snapshot.quotes
                             if (q.expiry - rec.asof).days >= 1})}


def _chain(name="webull-2026-09-29-1017"):
    return next(r for r in recorded_chains() if r.name == name)


def _result(rec, right, *, budget=BIG, vols=None, config=None, priced=_price_recorded,
            held=None, cooled=None):
    return arm_picks(rec.snapshot, rec.reading(right), asof=rec.asof,
                     config=dict(config or BASE), vols=vols, budget=budget, priced=priced,
                     held=held, cooled_off=cooled)


def _batch(*, at=None, right="C", rec=None, result=None, drive_occ=None, vols=None):
    rec = rec or _chain()
    result = result or _result(rec, right, vols=vols)
    limits = {p.candidate.quote.occ_symbol: EntryLimit(price=p.candidate.price,
                                                       basis="recorded",
                                                       recorded=p.candidate.price)
              for p in result.picks}
    return shadow_loop.build_arm_batch(
        result, limits=limits, vols=vols, band=0.09, quantity=1, cycle_at=at or rec.at,
        right=right, direction="up" if right == "C" else "down", fire_move=0.0042,
        spot=rec.snapshot.spot, spot_source="webull_chain", confidence=0.55,
        drive_occ=drive_occ)


def _rows(conn, signal=None):
    rows = shadow_db.load_shadow_predictions(conn)
    return [r for r in rows if (r.signal == signal if signal else r.signal in ARMS)]


def _count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# ===================================== the mistake: the ceiling hid the longer-dated contracts
def test_the_friction_ceiling_hid_every_longer_dated_contract_from_the_record():
    """Across the 15 recorded chains, calls and puts, at the drive's own geometry: the longer
    dated arms find contracts the drive's own filter refuses for the COST GATE or the SPREAD
    RULE, and every label is that filter's own verdict (a contract it admits is labelled
    NONE; one it refuses is labelled with exactly the lifted stages that refused it). The
    drive's selection on those books never takes a 5+ DTE contract the label says was hidden."""
    hidden = 0
    for rec in recorded_chains():
        for right in ("C", "P"):
            res = _result(rec, right)
            reading = rec.reading(right)
            flt = DriveFilter.build(reading, asof=rec.asof, config=dict(BASE), vols=None,
                                    budget=BIG, offered=_price_recorded)
            pick = select_contract(rec.snapshot, reading, asof=rec.asof, config=dict(BASE),
                                   vols=None, budget=BIG, offered=_price_recorded)
            for p in res.picks:
                c = p.candidate
                refused = set(flt.refusals(c.quote, limit=12))
                assert ("cost" in refused) == (ARM_COST_GATE in c.failed), (rec.name, p.arm)
                assert ("liquidity" in refused) == (ARM_SPREAD in c.failed), (rec.name, p.arm)
                assert refused <= {"cost", "liquidity", "rich"}, (rec.name, p.arm, refused)
                if p.arm in ("L1", "L2") and c.failed:
                    hidden += 1
                    assert pick is None or pick.occ_symbol != c.quote.occ_symbol
    assert hidden >= 10, (
        f"only {hidden} longer-dated arm picks were hidden by the ceiling on 30 books")


def test_a_longer_dated_arm_took_a_zero_dte_expiry():
    """DTE 0 is never an arm: the window stage is kept. A perfect same-day contract (the book's
    best, cloned onto today's expiry) must not become N0, and L1/L2 stay in their ranges."""
    rec = _chain()
    res = _result(rec, "C")
    top = max((p.candidate.quote for p in res.picks), key=lambda q: abs(q.delta))
    zero = dataclasses.replace(top, occ_symbol=f"TSLA{rec.asof:%y%m%d}C00999000",
                               expiry=rec.asof, delta=0.60)
    book = dataclasses.replace(rec.snapshot, quotes=[*rec.snapshot.quotes, zero])
    out = arm_picks(book, rec.reading("C"), asof=rec.asof, config=dict(BASE), vols=None,
                    budget=BIG, priced=_price_recorded)
    assert out is not None and out.picks
    for p in out.picks:
        dte = (p.candidate.quote.expiry - rec.asof).days
        assert dte >= 1, (p.arm, dte)
        assert p.candidate.quote.occ_symbol != zero.occ_symbol
        assert {"N0": dte >= 1, "L1": 5 <= dte <= 9, "L2": dte >= 10}[p.arm], (p.arm, dte)


def test_an_arm_took_an_expiry_beyond_the_drives_window():
    """The expiry window is a KEPT stage: ``max_dte`` bounds every arm, so with the drive's
    window cut to a week no arm may take a contract past it and L2 (10+ DTE) has nothing."""
    rec = _chain()
    wide = _result(rec, "C")
    assert any((p.candidate.quote.expiry - rec.asof).days > 7 for p in wide.picks), (
        "the premise: without the cut some arm sits beyond a week")
    out = _result(rec, "C", config={**BASE, "max_dte": 7})
    assert out.picks, "the premise: something is left inside the week"
    for p in out.picks:
        assert (p.candidate.quote.expiry - rec.asof).days <= 7, p.arm
    assert "L2" not in {p.arm for p in out.picks}


def test_the_session_slot_was_not_the_writers_own_guard(conn):
    """The one-row-per-session key is the WRITER's guard, not only the recorder's pre-check:
    called directly, twice, on two cycles of one session, the second is refused and the
    prediction is not written."""
    rec = _chain()
    p = _result(rec, "C").picks[0]
    q = p.candidate.quote
    asof = market_date(rec.at)
    common = dict(
        market_date=asof, rank=1, occ_symbol=q.occ_symbol,
        **shadow_db.candidate_columns(q, asof), entry_price=p.candidate.price,
        spot=1.0, spot_source="t", signal=ARMS[0], confidence=0.5, hold_hours=1.0,
        risk_allowed=False, refusing_rule="NONE", quantity=1,
        arm_context={"arm": "N0", "cycle_at": rec.at, "stages_failed": "NONE"})
    first = rec.at + dt.timedelta(microseconds=1)
    second = rec.at + dt.timedelta(minutes=5, microseconds=1)
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=first, resolve_after=first + dt.timedelta(hours=1), **common) is True
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=second, resolve_after=second + dt.timedelta(hours=1), **common) is False
    assert len(_rows(conn)) == 1 and _count(conn, "shadow_arm_session") == 1
    # a prediction the table declines (another signal holds the key) releases the slot
    other = rec.at + dt.timedelta(days=1)
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=other, resolve_after=other + dt.timedelta(hours=1),
        **{**common, "signal": "opening_drive", "arm_context": None,
           "market_date": market_date(other)}) is True
    held = shadow_db.record_shadow_candidate(
        conn, cycle_at=other, resolve_after=other + dt.timedelta(hours=1),
        **{**common, "market_date": market_date(other)})
    assert held is False
    assert not shadow_db.arm_slot_taken(conn, market_date=market_date(other),
                                        signal=ARMS[0], right=q.right), (
        "a declined prediction left its session slot claimed")


def test_an_arm_pick_was_not_the_highest_delta_of_the_nearest_expiry_in_its_range():
    """2,700 seeded surfaces (15 recorded chains x calls and puts x 90 seeds: seeded vol surface,
    budget, delta band, decay horizon, offered price, held set). For every arm: its DTE range,
    nearest expiry that has a candidate, highest |delta|, symbol tie to the last; every pick
    passes every KEPT stage; and a contract that fails a kept stage is never picked."""
    n = picks_seen = 0
    for rec in recorded_chains():
        expiries = sorted({q.expiry for q in rec.snapshot.quotes
                           if (q.expiry - rec.asof).days >= 1})
        for right in ("C", "P"):
            reading = rec.reading(right)
            for seed in range(90):
                rng = random.Random(f"arms|{rec.name}|{right}|{seed}")
                vols = {}
                for e in expiries:
                    if rng.random() < 0.2:
                        continue
                    prem = rng.choice([0.01, 0.03, rng.uniform(0.05, 0.30)])
                    vols[e] = VolReading(expiry=e, dte=(e - rec.asof).days,
                                         implied=0.30 + prem, realised=0.30, contracts=40)
                cfg = {**BASE, "theta_budget": rng.choice([0.25, 0.31, 1.0]),
                       "single_leg_delta_min": rng.choice([0.05, 0.08, 0.15]),
                       "single_leg_delta_max": rng.choice([0.40, 0.65])}
                shift = rng.choice([0.0, 0.10])
                held = (frozenset(q.occ_symbol for q in rec.snapshot.quotes[:3])
                        if rng.random() < 0.3 else None)
                budget = rng.choice([None, CAP, 60.0, BIG])
                out = arm_picks(rec.snapshot, reading, asof=rec.asof, config=cfg,
                                vols=vols or None, budget=budget,
                                priced=lambda q, s=shift: round(q.ask + s, 2), held=held)
                n += 1
                assert out is not None
                flt = DriveFilter.build(reading, asof=rec.asof, config=cfg, vols=vols or None,
                                        budget=budget, offered=lambda q, s=shift:
                                        round(q.ask + s, 2), held=held)
                for p in out.picks:
                    picks_seen += 1
                    q = p.candidate.quote
                    dte = (q.expiry - rec.asof).days
                    lo, hi = {"N0": (1, 10_000), "L1": (5, 9), "L2": (10, 10_000)}[p.arm]
                    assert lo <= dte <= hi, (rec.name, right, seed, p.arm, dte)
                    # every KEPT stage passes; what failed is only what was lifted
                    stages = set(flt.refusals(q, limit=12))
                    assert stages <= {"rich", "cost", "liquidity"}, (rec.name, seed, stages)
                    expect = []
                    if "cost" in stages:
                        expect.append(ARM_COST_GATE)
                    if "liquidity" in stages:
                        expect.append(ARM_SPREAD)
                    if "rich" in stages:
                        expect.append(ARM_RICH_SKIP)
                    assert tuple(expect) == p.candidate.failed, (rec.name, seed, stages,
                                                                 p.candidate.failed)
                    assert (p.candidate.price * 100.0) <= flt.budget + 1e-9
    assert n >= 2000, n
    assert picks_seen >= 3000, picks_seen


# ===================================== once per session, not every cycle
@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = 0.5
    a.config.update(LEGACY_ENTRY_HORIZON)
    a.config.update(LEGACY_NO_CHART_GATE)
    # five firing cycles in a row need the fifteen fires a day this was written under; FRIDAY-MODE
    # (19 Oct 2026) took the drive to one. The subject is "once per session", not the cap.
    a.config.update(LEGACY_FRIDAY)
    yield a
    a.close()


AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
FRESH = AT + dt.timedelta(minutes=15)


def _cycle(app, snapshot, *, at=AT, up=True, closes=None):
    """The real proposer on a +/-0.50% open (the drive fires) at clock ``at``."""
    session = session_for(at.date())
    app.dashboard.intraday = BarSeries("TSLA", "5m", [
        Bar(ts=session.open, open=400.0, high=402.0 if up else 400.0,
            low=400.0 if up else 398.0, close=402.0 if up else 398.0, volume=500_000)])
    app.dashboard.regime = None
    app.dashboard.daily_closes = list(closes or [])
    snap = dataclasses.replace(snapshot, ingest_ts=FRESH.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    intents = propose(snap, [], result)
    return intents, result, snap


def test_an_arm_was_recorded_every_cycle_not_once_per_session(app, snapshot, monkeypatch):
    """A 75-cycle day must not look like 75 observations. The real proposer and the real writer,
    five consecutive firing cycles a minute apart: one row per arm per direction, the book
    looked at ONCE, and the second direction later the same session is its own observation."""
    looks = []
    real = app_module.arm_picks
    monkeypatch.setattr(app_module, "arm_picks",
                        lambda *a, **k: looks.append(1) or real(*a, **k))
    for k in range(5):
        at = AT + dt.timedelta(minutes=k)
        _, result, snap = _cycle(app, snapshot, at=at, up=True)
        app._record_shadow_loop(result, snap)
    assert len(looks) == 1, "the book was re-read on every firing cycle"
    rows = _rows(app.conn)
    assert sorted(r.signal for r in rows) == sorted(["opening_drive_arm_N0",
                                                     "opening_drive_arm_L1"]), rows
    assert _count(app.conn, "shadow_arm_session") == 2
    assert {r.right for r in rows} == {"C"}
    # the other direction the same session is a second observation, once
    for k in range(5, 8):
        _, result, snap = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=k), up=False)
        app._record_shadow_loop(result, snap)
    assert len(looks) == 2
    assert sorted((r.signal, r.right) for r in _rows(app.conn)) == sorted(
        [("opening_drive_arm_N0", "C"), ("opening_drive_arm_L1", "C"),
         ("opening_drive_arm_N0", "P"), ("opening_drive_arm_L1", "P")])
    # and the true cycle instant, not the microsecond key, is what the session row says
    sessions = shadow_db.load_arm_sessions(app.conn)
    assert {v["cycle_at"] for v in sessions.values() if v["right"] == "C"} == {
        AT.astimezone(dt.UTC).isoformat()}
    stats = app.dashboard.arms_stats
    assert stats.rows_written == 4 and stats.failures == 0


def test_a_restart_wrote_the_arm_twice(tmp_path):
    """After a restart the process has forgotten it already looked: it stages the session again
    on its next fire, and the table's own key (market_date, signal, right) writes it once --
    including a later cycle of the same session, and without disturbing a resolution."""
    path = tmp_path / "t.sqlite3"
    cfg = load_config(env={})
    first = connect(path)
    migrate(first)
    batch = _batch()
    assert shadow_loop.record_arm_batch(first, batch, config=cfg) == len(batch.rows) >= 2
    row = _rows(first)[0]
    shadow_db.resolve_prediction(first, row.id, exit_at=row.resolve_after, exit_price=0.5,
                                 exit_source="book", pnl_dollars=-50.0, pnl_pct=-0.4,
                                 resolution="LOSS")
    first.close()

    second = connect(path)                                     # the restarted process
    migrate(second)
    stats = shadow_loop.ArmStats()
    later = _batch(at=_chain().at + dt.timedelta(minutes=7))   # the next cycle of the session
    assert shadow_loop.record_arm_batch(second, later, config=cfg, stats=stats) == 0
    assert shadow_loop.record_arm_batch(second, batch, config=cfg, stats=stats) == 0
    assert stats.rows_duplicate == 2 * len(batch.rows)
    assert len(_rows(second)) == len(batch.rows)
    assert _count(second, "shadow_arm_session") == len(batch.rows)
    assert [r.resolution for r in _rows(second)].count("LOSS") == 1
    second.close()


def test_the_arm_session_was_keyed_on_the_wrong_day_or_direction(conn):
    """The unit is (Eastern market date, direction): a 21:34 ET cycle belongs to that day, the
    next morning is a new one, and a put and a call the same day are two observations."""
    cfg = load_config(env={})
    late = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)          # 01:34 UTC on the 29th
    morning = dt.datetime(2026, 9, 29, 9, 46, tzinfo=ET)
    n = len(_batch(at=late).rows)
    assert shadow_loop.record_arm_batch(conn, _batch(at=late), config=cfg) == n
    assert shadow_loop.record_arm_batch(conn, _batch(at=late + dt.timedelta(minutes=1)),
                                        config=cfg) == 0
    assert shadow_loop.record_arm_batch(conn, _batch(at=morning), config=cfg) == n
    put = _batch(at=morning + dt.timedelta(minutes=2), right="P")
    assert shadow_loop.record_arm_batch(conn, put, config=cfg) == len(put.rows) >= 1
    dates = {r.market_date for r in _rows(conn)}
    assert dates == {dt.date(2026, 9, 28), dt.date(2026, 9, 29)}


def test_an_arm_that_named_the_drives_own_contract_was_dropped(conn):
    """The label is the point. Two arms on one contract, and an arm on the contract the drive's
    own row names on the same cycle: every one is recorded, tagged ``same_as``, in a table whose
    key is (cycle_at, occ_symbol) -- which is why each arm's key is the cycle plus its own
    microseconds and the true instant is in the session row."""
    rec = _chain()
    res = _result(rec, "C")
    top = res.picks[0].candidate.quote
    # the same contract named by every arm, and the drive's own selection
    pick = res.picks[0]
    forced = dataclasses.replace(res, picks=tuple(
        ArmPick(arm=a, candidate=pick.candidate, eligible=pick.eligible)
        for a in ("N0", "L1", "L2")))
    batch = _batch(rec=rec, result=forced, drive_occ=top.occ_symbol)
    assert [r.same_as for r in batch.rows] == [("L1", "L2", "DRIVE"), ("N0", "L2", "DRIVE"),
                                               ("N0", "L1", "DRIVE")]
    # the drive's own candidate row on the same cycle, written first by the real writer
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.rules import RiskDecision, Verdict
    intent = OrderIntent(
        legs=[Leg(quote=top, side=Side.BUY)], quantity=1, limit_price=top.ask,
        submitted_at=rec.at, profit_target=10.0, quote_age_s=5.0, underlying_age_s=5.0,
        meta={"strategy": "opening_drive", "confidence": 0.55})
    cyc = CycleResult(at=rec.at, level=Level.L4_FULL, market_open=True)
    cyc.priced_candidates = [(intent, RiskDecision(allowed=True,
                                                   verdicts=[Verdict.ok("R1")]))]
    assert shadow_loop.record_forward_cycle(
        conn, cyc, config=load_config(env={}), spot=1.0, spot_source="t") == 1
    assert shadow_loop.record_arm_batch(conn, batch, config=load_config(env={})) == 3
    by_signal = {r.signal for r in shadow_db.load_shadow_predictions(conn)}
    assert by_signal == {"opening_drive", *ARMS}
    sessions = shadow_db.load_arm_sessions(conn)
    assert sorted(v["same_as"] for v in sessions.values()) == ["L1,L2,DRIVE", "N0,L1,DRIVE",
                                                              "N0,L2,DRIVE"]
    assert len({k[0] for k in sessions}) == 3, "the three arms share one cycle key"


# ===================================== pricing: the drive's own, never a second model
def test_an_arm_was_priced_at_a_different_limit_than_the_drive_would_use(
        app, snapshot, monkeypatch):
    """Run the real proposer twice on the same book. With the cost gate and the spread rule
    lifted by monkeypatching the two predicates that make them, the drive buys the contract N0
    names, at the limit and size N0's row carries (``reprice`` then ``entry_limit`` under the
    drive's budget, from the same functions)."""
    _, result, _snap = _cycle(app, snapshot)
    arms = app.dashboard.arms
    assert arms is not None and arms.rows
    n0 = next(r for r in arms.rows if r.arm == "N0")

    app.dashboard.opening_drive_log.days.clear()
    app.dashboard.arm_sessions_done.clear()
    app.config["max_spread_fraction"] = 10.0
    monkeypatch.setattr(selection_module, "passes_cost_gate", lambda *a, **k: True)
    intents, result, _ = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=1))
    bought = [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"]
    assert len(bought) == 1, result.errors
    assert bought[0].legs[0].quote.occ_symbol == n0.quote.occ_symbol
    assert bought[0].limit_price == pytest.approx(n0.limit_price)
    assert bought[0].quantity == arms.quantity
    assert n0.limit_basis in ("recorded", "shifted")
    # and now that it IS the drive's own contract, the arm says so, at the same limit
    again = next(r for r in app.dashboard.arms.rows if r.arm == "N0")
    assert "DRIVE" in again.same_as and again.failed == ()
    assert again.limit_price == pytest.approx(bought[0].limit_price)


def test_an_arm_limit_was_over_the_budget_the_drive_would_have_refused_it_at():
    """The drive offers a contract only inside its budget, applied to the price it OFFERS
    (``entry_limit(..., max_cost=budget)``), which a shifted mark raises above the recorded ask.
    The arm is held to the same line, on the real ``reprice`` and a real recorded book: with
    the mark shifted ten cents and a budget five dollars over the top contract's ask, the
    contract is skipped (its offered limit is over the budget), never recorded at a price the
    drive would not have paid."""
    from tbot.compute.freshmark import Mark
    from tbot.compute.repricer import build_surface

    rec = _chain()
    reading = rec.reading("C")
    by_occ = {q.occ_symbol: q for q in rec.snapshot.quotes}
    surface = build_surface(rec.snapshot, rec.asof)

    class _View:
        def mark(self, occ):
            q = by_occ[occ]
            return Mark(value=q.mid + 0.10, basis="shifted", effective_age_s=0.0,
                        shift=0.10, recorded=q.mid)

    def stage(budget):
        st = DashboardState()
        _stage_arms(st, reading=reading, snapshot=rec.snapshot,
                    result=CycleResult(at=rec.at, level=Level.L4_FULL, market_open=True),
                    config=dict(BASE), vols=None, surface=surface, view=_View(), asof=rec.asof,
                    now=rec.snapshot.ingest_ts, budget=budget, held=None, cooled={},
                    confidence=0.55, drive_occ=None)
        return st.arms

    loose = stage(BIG)
    assert loose is not None and loose.rows
    shifted = [r for r in loose.rows if r.limit_basis == "shifted"]
    assert shifted, "the premise: the shifted mark moved at least one arm's limit"
    top = max(shifted, key=lambda r: r.limit_price)
    budget = top.limit_price * 100.0 - 5.0                  # over the ask, under the offer
    tight = stage(budget)
    assert tight is not None
    for row in tight.rows:
        assert row.limit_price * 100.0 <= budget + 1e-9, (row.arm, row.limit_price, budget)
    assert tight.unpriced >= 1, "nothing was priced out: the budget did not bind on the offer"


def test_an_unpriced_arm_contract_was_recorded_at_an_invented_price():
    """A contract the drive's pricing returns None / NaN / zero for is skipped and counted: it
    could not have been bought, and a row with a made-up limit would be graded as a loss."""
    rec = _chain()
    full = _result(rec, "C")
    skip = {p.candidate.quote.occ_symbol for p in full.picks}

    def priced(q):
        if q.occ_symbol in skip:
            return float("nan") if q.occ_symbol == sorted(skip)[0] else None
        return _price_recorded(q)

    res = _result(rec, "C", priced=priced)
    assert res.unpriced >= len(skip)
    assert not ({p.candidate.quote.occ_symbol for p in res.picks} & skip)
    for p in res.picks:
        assert p.candidate.price > 0


# ===================================== bounded, record-only, never raises
def test_the_arm_daily_row_ceiling(conn):
    """A stated backstop on NEW rows a day (the key already caps it at 3 arms x 2 directions)."""
    cfg = {**load_config(env={}), "shadow_arms_max_rows_per_day": 2}
    stats = shadow_loop.ArmStats()
    call = _batch(right="C")
    put = _batch(right="P", at=_chain().at + dt.timedelta(minutes=3))
    assert len(call.rows) + len(put.rows) > 2
    written = (shadow_loop.record_arm_batch(conn, call, config=cfg, stats=stats)
               + shadow_loop.record_arm_batch(conn, put, config=cfg, stats=stats))
    assert written == 2 and len(_rows(conn)) == 2
    assert stats.rows_over_ceiling == len(call.rows) + len(put.rows) - 2
    assert DEFAULTS["shadow_arms_max_rows_per_day"] == 6 == 3 * 2


def test_a_recorder_failure_stopped_the_cycle(conn, monkeypatch, caplog):
    """A cycle never raises: the arm writer failing is counted and logged once per cause, and
    a staging that raises leaves no batch and costs the drive nothing."""
    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(shadow_db, "record_shadow_candidate", boom)
    stats = shadow_loop.ArmStats()
    with caplog.at_level(logging.DEBUG, logger="tbot.learning.shadow"):
        for _ in range(3):
            assert shadow_loop.record_arm_batch(conn, _batch(), config=load_config(env={}),
                                                stats=stats) == 0
    warns = [r for r in caplog.records if r.levelno == logging.WARNING
             and "arm recorder failed" in r.getMessage()]
    assert len(warns) == 1 and stats.failures == 3
    # the stager at the app seam
    state = DashboardState()
    rec = _chain()
    monkeypatch.setattr(app_module, "arm_picks",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("no surface")))
    _stage_arms(state, reading=rec.reading("C"), snapshot=rec.snapshot,
                result=CycleResult(at=rec.at, level=Level.L4_FULL, market_open=True),
                config=dict(BASE), vols=None, surface=None, view=None, asof=rec.asof,
                now=rec.at, budget=CAP, held=None, cooled={}, confidence=0.55,
                drive_occ=None)
    assert state.arms is None
    assert state.arm_sessions_done == set(), "a failed look was recorded as taken"


def test_the_arm_recorder_changed_what_the_drive_bought(app, snapshot, monkeypatch):
    """The differential on the real proposer: the arms ON, OFF and staging forced to raise buy
    the same intents (compared whole), the same errors and the same chip, on both sides, on
    the calm and the no-baseline surface, at the legacy and the shipped geometry."""
    def run(enabled, closes, up, geometry, boom=False):
        app.dashboard.opening_drive_log.days.clear()
        app.dashboard.arm_sessions_done.clear()
        app.config.update(geometry)
        app.config["shadow_arms_enabled"] = enabled
        with pytest.MonkeyPatch.context() as m:
            if boom:
                def raising(*a, **k):
                    raise RuntimeError("staging blew up")
                m.setattr(app_module, "arm_picks", raising)
            intents, result, _ = _cycle(app, snapshot, up=up, closes=closes)
        drive = [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"]
        return ([repr(i) for i in drive],
                [e for e in result.errors if e.startswith("opening drive")],
                app.dashboard.opening_drive.why)

    calm = [400.0 + 0.05 * (i % 3) for i in range(40)]
    staged = 0
    shipped = {"entry_decay_horizon_hours": 1.0, "opening_drive_budget_share": 1.0}
    for geometry in (shipped, {**LEGACY_ENTRY_HORIZON, "opening_drive_budget_share": 0.5}):
        for closes in ([], calm):
            for up in (True, False):
                off = run(False, closes, up, geometry)
                assert app.dashboard.arms is None
                on = run(True, closes, up, geometry)
                staged += app.dashboard.arms is not None
                assert on == off, (bool(closes), up, geometry)
                assert run(True, closes, up, geometry, boom=True) == off
    assert staged >= 4, "the guard is vacuous: the arms staged on too few books"


def _select_trace(rec, reading, cfg, vols, budget, shift):
    """What ``select_contract`` returns and the contracts ``offered`` was asked about, in order."""
    seen: list[str] = []

    def offered(q):
        seen.append(q.occ_symbol)
        return None if shift is None else round(q.ask + shift, 2)
    got = select_contract(rec.snapshot, reading, asof=rec.asof, config=cfg, vols=vols,
                          budget=budget, offered=offered)
    return (got.occ_symbol if got else None, tuple(seen))


def _arm_trace(rec, reading, cfg, vols, budget, shift):
    out = arm_picks(rec.snapshot, reading, asof=rec.asof, config=cfg, vols=vols,
                    budget=budget, priced=lambda q: round(q.ask + (shift or 0), 2))
    return [(p.arm, p.candidate.quote.occ_symbol) for p in out.picks]


def test_the_arm_stager_moved_the_selection_or_the_funnel_inputs():
    """2,100 seeded surfaces: asking the arms leaves ``select_contract`` where it was -- the
    same pick and the same sequence of contracts ``offered`` is asked about -- before and after,
    and ``arm_picks`` is itself deterministic."""
    n = 0
    for rec in recorded_chains():
        for right in ("C", "P"):
            reading = rec.reading(right)
            for seed in range(70):
                rng = random.Random(f"diff|{rec.name}|{right}|{seed}")
                vols = _vols(rec, rng.choice([None, 4.0, 20.0]))
                cfg = {**BASE, "quick_profit_dollars": rng.choice([12.0, 5.0, 30.0])}
                budget = rng.choice([None, CAP, BIG])
                shift = rng.choice([None, 0.10])
                before = _select_trace(rec, reading, cfg, vols, budget, shift)
                a = _arm_trace(rec, reading, cfg, vols, budget, shift)
                b = _arm_trace(rec, reading, cfg, vols, budget, shift)
                assert _select_trace(rec, reading, cfg, vols, budget, shift) == before, (
                    rec.name, right, seed)
                assert a == b
                n += 1
    assert n >= 2000, n


def test_the_arms_switches_were_ignored(app, snapshot):
    """Record-only features ship ON; the key turns it off; the master switch of the shadow loop
    turns the arms off with the rest."""
    assert DEFAULTS["shadow_arms_enabled"] is True
    assert load_config(env={})["shadow_arms_enabled"] is True
    assert load_config(env={"TBOT_SHADOW_ARMS_ENABLED": "false"})["shadow_arms_enabled"] is False
    app.config["shadow_arms_enabled"] = False
    _cycle(app, snapshot)
    assert app.dashboard.arms is None and app.dashboard.arm_sessions_done == set()
    app.config["shadow_arms_enabled"] = True
    _, result, snap = _cycle(app, snapshot)
    assert app.dashboard.arms is not None
    app.config["shadow_loop_enabled"] = False
    app._record_shadow_loop(result, snap)
    assert _rows(app.conn) == []
    app.config["shadow_loop_enabled"] = True
    app.config["shadow_arms_enabled"] = False                  # switched off after staging
    app._record_shadow_loop(result, snap)
    assert _rows(app.conn) == []


def test_an_arm_batch_from_another_cycle_was_written(app, snapshot):
    """A batch is one cycle's: cleared at the top of every drive read and refused by the writer
    if it is not this cycle's."""
    _, _result, _snap = _cycle(app, snapshot)
    assert app.dashboard.arms is not None
    _, result2, snap2 = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=1))
    assert app.dashboard.arms is None, "the previous cycle's batch was left in place"
    app.dashboard.arms = _batch()
    app._record_shadow_loop(result2, snap2)
    assert _rows(app.conn) == []


def test_the_arms_are_called_from_the_cycle_not_merely_built():
    """The stager runs right after the selection (whether or not it found anything) and the
    writer after the real candidates and the rich-lifted rows, before the grading; neither
    builds an order."""
    tree = ast.parse((SRC / "app.py").read_text())

    def calls(fn):
        out = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Call):
                name = (n.func.attr if isinstance(n.func, ast.Attribute)
                        else getattr(n.func, "id", None))
                if name:
                    out.setdefault(name, n.lineno)
        return out

    drive = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "_opening_drive_intents")
    c = calls(drive)
    assert c["select_contract"] < c["_stage_arms"] < c["drive_funnel"], c
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
               and n.name == "Application")
    rec = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
               and n.name == "_record_shadow_loop")
    c = calls(rec)
    # N3a (20 Nov 2026): the grading call is `_resolve_shadow_due` (its own method since then)
    assert c["record_forward_cycle"] < c["record_rich_lifted"] < c["record_arm_batch"] \
        < c["_resolve_shadow_due"], c
    forbidden = {"OrderIntent", "Leg", "Side", "submit", "place_order", "Broker"}
    stage = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "_stage_arms")
    ltree = ast.parse((SRC / "learning" / "shadow.py").read_text())
    nodes = [stage] + [n for n in ltree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                       and n.name in {"build_arm_batch", "record_arm_batch", "ArmBatch",
                                      "ArmRow", "ArmStats"}]
    dtree = ast.parse((SRC / "shadow_learning" / "compute" / "opening_drive.py").read_text())
    nodes += [n for n in dtree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))
              and n.name in {"arm_picks", "ArmPick", "ArmCandidate", "ArmResult"}]
    assert len(nodes) == 1 + 5 + 4
    for node in nodes:
        used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        used |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        assert not (used & forbidden), (node.name, used & forbidden)


# ===================================== graded by the same resolver, at the right instant
def test_the_arm_rows_were_graded_at_the_wrong_instant(conn, tmp_path):
    """Graded by ``resolve_due`` with no new grading code: at the bid on the recorded book of
    the instant the hold ends -- the earlier of the hold and the session flatten -- from the
    key instant, a microsecond past the cycle."""
    cfg = load_config(env={})
    book = OptionBookRecorder(root=tmp_path, compact_every=1000)
    at = dt.datetime(2026, 9, 29, 15, 30, tzinfo=ET)            # inside the 15:40 flatten
    batch = _batch(at=at)
    assert shadow_loop.record_arm_batch(conn, batch, config=cfg) == len(batch.rows)
    flat = dt.datetime(2026, 9, 29, 15, 40, tzinfo=ET)
    for when, bid in ((flat, 0.20), (at + dt.timedelta(hours=1), 9.0)):
        # ONE snapshot per instant holding every arm's contract, as the recorder writes one
        snap = ChainSnapshot(
            source="cboe_delayed", snapshot_ts=when, ingest_ts=when, spot=368.0,
            quotes=[dataclasses.replace(r.quote, bid=bid, ask=bid + 0.05)
                    for r in {r.quote.occ_symbol: r for r in batch.rows}.values()])
        book.record(snap, market_date(when))
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=at + dt.timedelta(hours=2))
    assert summary.resolved == len(batch.rows)
    for row in _rows(conn):
        assert row.resolve_after == flat.astimezone(dt.UTC)
        assert row.exit_price == 0.20 and row.resolution == "LOSS"
        assert row.risk_allowed is False
        want = {r.quote.occ_symbol: (";".join(r.failed) if r.failed else "NONE")
                for r in batch.rows}
        assert row.refusing_rule == want[row.occ_symbol], (row.occ_symbol, row.refusing_rule)
    assert any(r.failed for r in batch.rows), "the premise: some arm was hidden by a lifted stage"


# ===================================== every reader: never in the opening_drive statistics
def _predict(conn, *, at, occ, signal, resolution, pnl, risk_allowed=True, rule=None,
             right="C", arm_context=None):
    due = at + dt.timedelta(hours=1)
    ok = shadow_db.record_shadow_candidate(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right=right, strike=400.0, expiry=dt.date(2026, 10, 16), dte=4, entry_price=1.20,
        bid=1.10, ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5,
        spot=400.0, spot_source="t", signal=signal, confidence=0.55, hold_hours=1.0,
        risk_allowed=risk_allowed, refusing_rule=rule, quantity=1, resolve_after=due,
        arm_context=arm_context)
    assert ok
    row = conn.execute("SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
                       (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    shadow_db.resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.2 + pnl / 100,
                                 exit_source="book", pnl_dollars=pnl, pnl_pct=pnl / 120.0,
                                 resolution=resolution)


BASE_AT = dt.datetime(2026, 10, 7, 10, 0, tzinfo=ET)


def _seed(conn, *, sessions: int):
    """Three opening-drive rows (one refused by a risk rule) and ``sessions`` days of ARM rows,
    the arm rows the NEWEST in the table, one per arm per day, a session apart."""
    for k in range(3):
        _predict(conn, at=BASE_AT + dt.timedelta(hours=2 * k), occ=f"TSLA261016C004{k}0000",
                 signal="opening_drive", resolution="WIN" if k == 0 else "LOSS",
                 pnl=40.0 if k == 0 else -30.0, risk_allowed=(k != 1),
                 rule=None if k != 1 else "R7")
    for d in range(sessions):
        day = BASE_AT + dt.timedelta(days=1 + d)
        for i, sig in enumerate(ARMS):
            _predict(conn, at=day + dt.timedelta(microseconds=i + 1),
                     occ=f"TSLA261023C005{i}0000", signal=sig, resolution="WIN", pnl=77.0,
                     risk_allowed=False, rule="COST_GATE;SPREAD",
                     arm_context={"arm": sig[-2:], "cycle_at": day, "abs_delta": 0.15,
                                  "cost": 120.0, "spread_dollars": 6.0,
                                  "spread_fraction": 0.05, "friction": 6.0,
                                  "rich_premium": 0.10, "rich_band": 0.09,
                                  "stages_failed": "COST_GATE;SPREAD", "same_as": None,
                                  "fire_move": 0.004, "limit_basis": "recorded"})


def _own(conn):
    return next(r for r in shadow_db.graded_by_signal(conn).by_signal
                if r.signal == "opening_drive")


def test_an_arm_row_leaked_into_the_opening_drive_statistics(tmp_path):
    """Every reader of ``shadow_prediction``, with arm rows present and the newest in the table:
    the drive's statistics, the risk-refusal count, the last-recorded age, the excluded count and
    the report are what they are without them, and the arms are read apart; below 30 sessions
    an arm is `insufficient` with no win/loss split on the wire."""
    lone = connect(":memory:")
    migrate(lone)
    _seed(lone, sessions=0)
    both = connect(tmp_path / "t.sqlite3")
    migrate(both)
    _seed(both, sessions=4)

    # 1. graded_by_signal: the drive's record is byte-identical; each arm its own entry
    assert _own(both) == _own(lone)
    assert [r.signal for r in shadow_db.graded_by_signal(both).by_signal] == [
        "opening_drive", *sorted(ARMS)]

    # 2. the dashboard's facts
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=both)
    ok, facts = api_module._ro_read(state, api_module._read_shadow_facts)
    assert ok
    assert facts["refused"] == 1, "an arm row was counted as refused by a risk rule"
    assert facts["newest"] == (BASE_AT + dt.timedelta(hours=4)).astimezone(dt.UTC), (
        "the age of the newest REAL candidate moved for a counterfactual")
    assert set(facts["arms_newest"]) == set(ARMS)
    assert all(v > facts["newest"] for v in facts["arms_newest"].values())
    assert all(sum(facts["arms_by_date"][s].values()) == 4 for s in ARMS)

    # 3. /api/shadow
    body = TestClient(create_app(state)).get("/api/shadow").json()
    assert body["available"] is True, body
    assert [s["signal"] for s in body["by_signal"]] == ["opening_drive"]
    assert body["refused_by_risk"] == 1
    arms = body["arms"]
    assert arms["unit"] == "sessions" and arms["floor"] == 30
    assert [a["signal"] for a in arms["arms"]] == list(ARMS)
    for a in arms["arms"]:
        res = a["result"]
        assert a["rows"] == 4 and a["market_dates"] == 4
        assert res["sessions"] == 4 and res["verdict"] == "insufficient"
        assert res["win_rate"] is None and res["interval"] is None
        assert res["independent_wins"] is None, "a win/loss split was served below the floor"

    # 4. the report
    spec = importlib.util.spec_from_file_location("shadow_report_arms",
                                                  ROOT / "scripts" / "shadow_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for argv, expect in ((["--signal", "opening_drive"], False), ([], True)):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert mod.main(["--db", str(tmp_path / "t.sqlite3"), *argv]) == 0
        text = buf.getvalue()
        assert ("signal: " + ARMS[0] in text) is expect
        if expect:
            block = text.split("signal: " + ARMS[0])[1].split("signal: ")[0]
            assert "ARM / COUNTERFACTUAL" in block and "INSUFFICIENT" in block
            assert "friction=$6.00" in block and "failed=COST_GATE;SPREAD" in block
            own = text.split("signal: opening_drive\n")[1].split("signal: ")[0]
            assert "COUNTERFACTUAL" not in own and "COST_GATE" not in own
    lone.close()
    both.close()


def test_an_arm_read_as_measured_before_thirty_sessions(tmp_path):
    """The floor is sessions: 29 sessions are insufficient, 30 are measured. Rows are not
    sessions (a day has an up and a down fire), and the verdict reads the smaller of sessions
    and non-overlapping windows."""
    c = connect(tmp_path / "f.sqlite3")
    migrate(c)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=c)
    client = TestClient(create_app(state))
    sig = ARMS[1]

    def one_session(d):
        day = BASE_AT + dt.timedelta(days=d)
        for right, off in (("C", dt.timedelta(microseconds=1)),
                           ("P", dt.timedelta(hours=3, microseconds=2))):
            _predict(c, at=day + off, occ=f"TSLA261030{right}00400000",
                     signal=sig, resolution="WIN", pnl=10.0, risk_allowed=False, rule="NONE",
                     right=right,
                     arm_context={"arm": "L1", "cycle_at": day, "abs_delta": 0.1,
                                  "cost": 90.0, "spread_dollars": 4.0,
                                  "spread_fraction": 0.03, "friction": 4.0,
                                  "rich_premium": None, "rich_band": 0.09,
                                  "stages_failed": "NONE", "same_as": None,
                                  "fire_move": 0.003, "limit_basis": "recorded"})

    for d in range(29):
        one_session(d)
    res = next(a for a in client.get("/api/shadow").json()["arms"]["arms"]
               if a["signal"] == sig)
    assert res["rows"] == 58 and res["market_dates"] == 29
    # 58 non-overlapping windows but 29 sessions: the unit is the session
    assert res["result"]["effective_n"] == 58 and res["result"]["sessions"] == 29
    assert res["result"]["verdict"] == "insufficient"
    assert res["result"]["win_rate"] is None and res["result"]["interval"] is None
    one_session(29)
    res = next(a for a in client.get("/api/shadow").json()["arms"]["arms"]
               if a["signal"] == sig)
    assert res["result"]["sessions"] == 30
    assert res["result"]["verdict"] == "measured" and res["result"]["interval"] is not None
    c.close()


def test_an_unreadable_arm_measurement_was_stored_as_zero(conn):
    """Unknown is not zero: a premium the surface did not give, and a spread nobody could read,
    are NULL in the session row."""
    rec = _chain()
    res = _result(rec, "C", vols=None)
    batch = _batch(rec=rec, result=res, vols=None)
    assert shadow_loop.record_arm_batch(conn, batch, config=load_config(env={})) >= 1
    for v in shadow_db.load_arm_sessions(conn).values():
        assert v["rich_premium"] is None, "an absent reading became a number"
        assert v["rich_band"] == pytest.approx(0.09)
        assert v["friction"] is not None and v["friction"] > 0
        assert v["cost"] > 0 and v["dte"] >= 1 and 0 < v["abs_delta"] < 1
        assert v["stages_failed"] != ""
    # the writer itself
    assert shadow_db._number(None) is None and shadow_db._number(float("nan")) is None


# ===================================== the page
def test_the_arms_block_had_no_reader_in_the_page(tmp_path):
    """The endpoint serves ``arms`` and the Top picks panel draws one line per arm, below the
    floor 'not enough yet' with no split, with the recorder's counters as this process's own."""
    arm = lambda sig, label, rows: {                              # noqa: E731
        "arm": sig[-2:], "signal": sig, "label": label, "rows": rows, "market_dates": 2,
        "rows_by_market_date": {"2026-10-14": 1, "2026-10-15": 1}, "last_recorded_at": None,
        "last_recorded_age_s": None,
        "result": {"verdict": "insufficient", "effective_n": 2, "sessions": 2,
                   "independent_wins": None, "interval": None}}
    body = {
        "available": True, "note": None, "hold_hours": 1.0, "flatten_at": "15:40 ET",
        "provenance": "modelled", "definition": "d", "floor": 30, "computed_at": None,
        "computed_age_s": None, "last_recorded_at": None, "last_recorded_age_s": None,
        "waiting": 0, "due": 0, "overdue": 0, "undatable": 0, "grace_hours": 4.0,
        "refused_by_risk": 0, "excluded_rows": 0, "excluded_windows": 0, "searched_for": "x",
        "by_signal": [],
        "arms": {
            "enabled": True, "definition": "The arms: counterfactuals.", "floor": 30,
            "unit": "sessions", "per_day_ceiling": 6,
            "arms": [arm("opening_drive_arm_N0", "Arm N0: nearest (what-if)", 2),
                     arm("opening_drive_arm_L1", "Arm L1: 5-9 DTE (what-if)", 2)],
            "recorder": {"rows_written": 4, "sessions_staged": 2, "rows_duplicate": 1,
                         "rows_collided": 0, "rows_over_ceiling": 0, "unpriced": 3,
                         "arms_missing": 2, "failures": 0, "last_failure": None},
        },
    }
    out = run_page(f"renderShadow({js(body)}); __out=__els['shadowstatus'].innerHTML;",
                   tmp_path=tmp_path)
    assert "Arm N0: nearest (what-if)" in out and "Arm L1: 5-9 DTE (what-if)" in out
    assert "2 row(s) over 2 session(s)" in out
    assert "not enough yet: 2 of 30 sessions graded" in out
    assert "Arm recorder since this process started" in out
    assert "4 written on 2 first fires" in out and "2 arms with no priceable contract" in out


# ===================================== the kept stages the first verifier found unguarded
# (TEST-HYGIENE-3: LEARN-RICH-SHADOW verifier, section 10: A04, A06, A20, B10 and section 3's
# `unpriced` observation. Each test below fails with that defect reinstated; the edits are in
# docs/test-hygiene-3.md.)
def _stage(*, at, held=None, cooled=None, budget=BIG, rec=None):
    """The real stager at the app seam, on a recorded book, at the cycle clock ``at``."""
    from tbot.compute.repricer import build_surface

    rec = rec or _chain()
    st = DashboardState()
    _stage_arms(st, reading=rec.reading("C"), snapshot=rec.snapshot,
                result=CycleResult(at=at, level=Level.L4_FULL, market_open=True),
                config=dict(BASE), vols=None, surface=build_surface(rec.snapshot, rec.asof),
                view=None, asof=rec.asof, now=rec.snapshot.ingest_ts, budget=budget,
                held=held, cooled=cooled if cooled is not None else {}, confidence=0.55,
                drive_occ=None)
    return st


def test_an_arm_took_a_contract_the_engine_would_have_refused_for_its_cool_off():
    """The re-buy cool-off is a KEPT stage (A04): a contract the engine refuses this tick, after a
    profitable sale or a loss, is not a candidate for ANY arm -- the arm would otherwise record a
    counterfactual on a contract the bot could not have bought. With every arm's pick on its
    cool-off the arms move on to the next best (the candidates fall by exactly that many), a
    cool-off on a contract no arm picked changes nothing, and a cool-off of either kind counts."""
    from tbot.engine import CoolOff

    rec = _chain()
    base = _result(rec, "C")
    assert len(base.picks) >= 2 and base.unpriced == 0
    picked = [p.candidate.quote.occ_symbol for p in base.picks]
    assert len(set(picked)) == len(picked), "the premise: the arms name different contracts"

    for kind in ("profit", "loss"):
        cooled = {occ: CoolOff(kind, None, "") for occ in picked}
        out = _result(rec, "C", cooled=cooled)
        assert not ({p.candidate.quote.occ_symbol for p in out.picks} & set(picked)), (
            kind, [p.candidate.quote.occ_symbol for p in out.picks])
        assert out.candidates == base.candidates - len(picked), (kind, out.candidates)
        assert out.picks, "the premise: something else was left for the arms"

    # one arm's pick alone: that arm moves, the others stay put
    first = base.picks[0]
    one = _result(rec, "C", cooled={first.candidate.quote.occ_symbol: CoolOff("loss", None, "")})
    moved = {p.arm: p.candidate.quote.occ_symbol for p in one.picks}
    assert moved.get(first.arm) != first.candidate.quote.occ_symbol
    for p in base.picks[1:]:
        assert moved[p.arm] == p.candidate.quote.occ_symbol, p.arm

    # a cool-off on a contract that is nobody's pick, or nothing at all, leaves every pick alone
    for harmless in ({"TSLA261231C00500000": CoolOff("profit", None, "")}, {}, None):
        same = _result(rec, "C", cooled=harmless)
        assert [(p.arm, p.candidate.quote.occ_symbol) for p in same.picks] == [
            (p.arm, p.candidate.quote.occ_symbol) for p in base.picks], harmless

    # and through the stager the cycle calls, not only through the pure function
    staged = _stage(at=rec.at)
    n0 = next(r for r in staged.arms.rows if r.arm == "N0")
    refused = _stage(at=rec.at, cooled={n0.quote.occ_symbol: CoolOff("profit", None, "")})
    assert refused.arms is not None
    assert n0.quote.occ_symbol not in {r.quote.occ_symbol for r in refused.arms.rows}


def test_an_arm_took_a_contract_whose_ask_was_over_the_budget_because_the_offer_was_under_it():
    """The budget at the ASK is a kept stage of its own (A06): ``ask x 100`` over the budget is
    refused whatever the pricing step offers. With the drive's real pricing the offered limit is
    the worse of the recorded and the corrected ask, never under it, so the offered-price check
    subsumes this one and the stage cannot be seen through ``entry_limit`` (near-equivalent in
    production, said so). It is visible through any pricing step that undercuts the ask, and the
    contract that stage states is "the budget is checked against what the contract costs": every
    arm's pick fits the budget at its ask, and the picks equal the ones a pricing step that
    offers the ask itself would give."""
    rec = _chain()
    wide = _result(rec, "C")
    dearest = max(wide.picks, key=lambda p: p.candidate.quote.ask)
    budget = dearest.candidate.quote.ask * 100.0 - 1.0           # a dollar under its ask
    assert budget > 0

    def half_the_ask(q):
        return round(q.ask * 0.5, 2)

    undercut = _result(rec, "C", budget=budget, priced=half_the_ask)
    control = _result(rec, "C", budget=budget)                   # offers the ask itself
    assert undercut.picks and control.picks
    for p in undercut.picks:
        assert p.candidate.quote.ask * 100.0 <= budget, (
            p.arm, p.candidate.quote.occ_symbol, p.candidate.quote.ask, budget)
    assert dearest.candidate.quote.occ_symbol not in {
        p.candidate.quote.occ_symbol for p in undercut.picks}
    assert [(p.arm, p.candidate.quote.occ_symbol) for p in undercut.picks] == [
        (p.arm, p.candidate.quote.occ_symbol) for p in control.picks]
    assert undercut.candidates == control.candidates


def test_the_arm_stager_keyed_the_session_on_the_utc_date():
    """The stager's own session day is the EASTERN market date (A20), not the UTC date: a firing
    cycle at 21:34 ET on Monday 28 Sep is 01:34 UTC on Tuesday the 29th, and the once-per-session
    slot it takes belongs to Monday. Equivalent in market hours (the two dates agree until 20:00
    ET), which is why nothing failed; the cycle clock here is deliberately after it. The recorder
    was already held to the same day by
    ``test_the_arm_session_was_keyed_on_the_wrong_day_or_direction``; this is the stager."""
    late = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)
    assert late.astimezone(dt.UTC).date() == dt.date(2026, 9, 29), "the premise: UTC is tomorrow"
    st = _stage(at=late)
    assert st.arms is not None and st.arms.cycle_at == late
    assert st.arm_sessions_done == {(dt.date(2026, 9, 28), "C")}, st.arm_sessions_done
    # the same slot the next morning is a new session, not the same one
    morning = dt.datetime(2026, 9, 29, 9, 46, tzinfo=ET)
    again = _stage(at=morning)
    assert again.arm_sessions_done == {(dt.date(2026, 9, 29), "C")}


def test_arm_picks_looked_at_a_book_on_a_cycle_the_drive_did_not_fire():
    """``arm_picks`` answers ``None`` unless the drive FIRED in a known direction (B10): it is
    public, its only caller happens to pass a firing reading, and the guard is what makes "not a
    look" a fact of the function rather than a habit of its caller. A reading that did not fire,
    or fired with no direction, gets no arms -- the book is not even read."""
    rec = _chain()
    fired = rec.reading("C")
    assert fired.fires and fired.direction == "up"
    assert _result(rec, "C") is not None, "the premise: a firing reading gets an answer"
    for fires, direction in ((False, "up"), (False, "down"), (False, "none"),
                             (True, "none"), (True, ""), (True, "sideways")):
        reading = dataclasses.replace(fired, fires=fires, direction=direction)
        got = arm_picks(rec.snapshot, reading, asof=rec.asof, config=dict(BASE), vols=None,
                        budget=BIG, priced=_price_recorded)
        assert got is None, (fires, direction, got)


# ===================================== `unpriced` counts what it says and nothing else
def test_the_unpriced_counter_counted_more_than_the_contracts_the_drive_could_not_price():
    """``ArmResult.unpriced`` is "contracts that passed every kept stage and that the drive could
    not have priced" -- exactly that population, no larger (the verifier's section 3 observation).
    The pricing step is asked about precisely the contracts that passed the kept stages, so a
    contract that failed one is never counted; a price that is ``None``, NaN, infinite, zero,
    negative or a bool is unusable and counted once; a pricing step that RAISES is ``unreadable``,
    a different counter; a usable price over the budget is refused by the budget and is not a
    pricing failure at this layer (the app's pricing closure folds that case into ``None``
    itself, which ``test_an_arm_limit_was_over_the_budget_the_drive_would_have_refused_it_at``
    pins at the seam)."""
    rec = _chain()
    asked: list[str] = []

    def spy(q):
        asked.append(q.occ_symbol)
        return _price_recorded(q)

    ok = _result(rec, "C", priced=spy)
    population = ok.candidates
    assert population >= 6 and ok.unpriced == 0 and ok.unreadable == 0
    assert sorted(asked) == sorted(set(asked)) and len(asked) == population, (
        "the pricing step must be asked about exactly the contracts that passed the kept stages")
    assert len(rec.snapshot.quotes) > 3 * population, "the premise: most of the book fails a stage"

    for bad in (None, float("nan"), float("inf"), float("-inf"), 0.0, -1.0, True):
        res = _result(rec, "C", priced=lambda q, bad=bad: bad)
        assert (res.unpriced, res.candidates, res.picks, res.unreadable) == (
            population, 0, (), 0), (bad, res.unpriced, res.candidates)

    # half of them unpriced: the two counters partition the population, and match what was asked
    def half(q):
        return None if int(q.strike) % 2 == 0 else _price_recorded(q)

    res = _result(rec, "C", priced=half)
    by_occ = {q.occ_symbol: q for q in rec.snapshot.quotes}
    refused = sum(1 for occ in asked if int(by_occ[occ].strike) % 2 == 0)
    assert 0 < refused < population, "the premise: the split is not all or nothing"
    assert (res.unpriced, res.candidates) == (refused, population - refused)

    # a pricing step that raises is "unreadable", not "unpriced"
    def boom(q):
        raise RuntimeError("no surface")

    res = _result(rec, "C", priced=boom)
    assert (res.unpriced, res.unreadable, res.candidates) == (0, population, 0)

    # a usable price over the budget: refused by the budget, not a pricing failure
    res = _result(rec, "C", priced=lambda q: 1000.0)
    assert (res.unpriced, res.candidates, res.picks) == (0, 0, ())


def test_the_arm_recorder_counted_unpriced_for_a_batch_it_did_not_record(conn):
    """``ArmStats.unpriced`` adds one batch's count once per recorded batch, and nothing when the
    arms are switched off: a counter that moved with the recorder off would be the page's only
    evidence of a recorder that was not running."""
    rec = _chain()
    res = _result(rec, "C", priced=lambda q: None)
    batch = _batch(rec=rec, result=res)
    assert batch.unpriced == res.unpriced > 0 and not batch.rows
    stats = shadow_loop.ArmStats()
    cfg = load_config(env={})
    shadow_loop.record_arm_batch(conn, batch, config=cfg, stats=stats)
    assert stats.unpriced == batch.unpriced
    shadow_loop.record_arm_batch(conn, batch, config={**cfg, "shadow_arms_enabled": False},
                                 stats=stats)
    assert stats.unpriced == batch.unpriced, "the switched-off recorder still counted"
