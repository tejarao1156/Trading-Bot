"""The learning loop sat downstream of the filter that refuses (LEARN-RICH-SHADOW).

14 Oct 2026. The operator, on paper money: "You need to find the ways to trade and make
money or learn from it ... fast forward the trading activity, to learn more things. That
didn't happen." The shadow loop wrote ZERO rows that day: ``shadow_prediction``'s newest
market date was 13 Oct and ``/api/shadow`` said the last row was about 80,000 seconds old.

``record_forward_cycle`` records ``result.priced_candidates``, which ``Engine.tick`` appends
to inside its loop over the intents the proposer PRODUCED. When the opening drive fired and
the rich-expiry skip removed every contract (75+ consecutive cycles, about 1,060 contracts
reaching that stage), the proposer returned no intent and nothing was recorded: the loop
learned least on the days the bot refused most, and "do contracts that read RICH lose more on
a one-hour scalp?" could not be answered while the filter hid them.

The recorder under test writes, on a cycle the drive FIRED and the skip left it nothing, the
top contracts that passed EVERY OTHER stage, as shadow rows of their own signal, so the
existing resolver grades them. It is RECORD-ONLY: no intent, no order, no decision moved.

Each test is named after the mistake it prevents; the module is mutation-tested (the
mutants are listed in ``docs/learn-rich-shadow.md``).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import logging
import pathlib
import random
import re
import sqlite3
from functools import cache

import pytest
from fastapi.testclient import TestClient

import tbot.app as app_module
import tbot.compute.contract_selection as selection_module
from tbot.app import _make_proposer, _stage_rich_lifted, build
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
    DriveFilter,
    drive_funnel,
    rank_like_the_drive,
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
from tests.page_harness import js, run_page

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
CAP = 137.95
LIFTED = shadow_db.RICH_LIFTED_SIGNAL


# ============================================================================ the book
def _rich_vols(rec, premium_pts: float = 20.0) -> dict:
    """Every tradeable expiry priced ``premium_pts`` over realised: RICH at every band."""
    expiries = sorted({q.expiry for q in rec.snapshot.quotes
                       if (q.expiry - rec.asof).days >= 1})
    return {e: VolReading(expiry=e, dte=(e - rec.asof).days, implied=0.30 + premium_pts / 100,
                          realised=0.30, contracts=40) for e in expiries}


@cache
def _book():
    """A recorded 29 Sep chain on which the drive fires, buys nothing, and 11 contracts
    passed every rule but the skip."""
    rec = next(r for r in recorded_chains() if r.name == "webull-2026-09-29-1017")
    vols = _rich_vols(rec)
    kw = dict(asof=rec.asof, config=dict(BASE), vols=vols, budget=CAP)
    reading = rec.reading("C")
    funnel = drive_funnel(rec.snapshot, reading, **kw)
    assert select_contract(rec.snapshot, reading, **kw) is None
    assert funnel is not None and not funnel.survivors and len(funnel.rich_alone) >= 6
    return rec, reading, vols, funnel


def _price(q):
    """A stand-in for the drive's pricing step: the recorded ask, the way `entry_limit` reads
    an unshifted book. The real pricing is held to the real drive below."""
    return EntryLimit(price=q.ask, basis="recorded", recorded=q.ask)


def _batch(*, at=None, top_n=5, price_of=_price, **over):
    rec, _, vols, funnel = _book()
    kw = dict(price_of=price_of, vols=vols, band=0.09, quantity=1,
              cycle_at=at or rec.at, spot=rec.snapshot.spot, spot_source="webull_chain",
              confidence=0.55, top_n=top_n)
    kw.update(over)
    return shadow_loop.stage_rich_lifted(rank_like_the_drive(funnel.rich_alone), **kw)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _rows(conn, signal=LIFTED):
    return [r for r in shadow_db.load_shadow_predictions(conn) if r.signal == signal]


def _count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# ====================================== the mistake itself: the loop wrote nothing on a refused day
@pytest.fixture()
def app(tmp_path, monkeypatch):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = 0.5
    # The geometry the recorded Cboe capture's picks were measured at: the two-hour entry
    # horizon and no chart gate. This file's subject is the skip, not those two.
    a.config.update(LEGACY_ENTRY_HORIZON)
    a.config.update(LEGACY_NO_CHART_GATE)
    yield a
    a.close()


AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
FRESH = AT + dt.timedelta(minutes=15)


def _cycle(app, snapshot, *, at=AT, closes=None, fires=True):
    """The real proposer on a +0.50% open (the drive fires) and, with ``closes`` of almost no
    movement, a realised volatility so low that every expiry reads RICH."""
    session = session_for(at.date())
    close = 402.0 if fires else 400.0
    app.dashboard.intraday = BarSeries("TSLA", "5m", [
        Bar(ts=session.open, open=400.0, high=402.0, low=400.0, close=close,
            volume=500_000)])
    app.dashboard.regime = None
    app.dashboard.daily_closes = list(closes) if closes is not None else []
    snap = dataclasses.replace(snapshot, ingest_ts=FRESH.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    intents = propose(snap, [], result)
    return intents, result, snap


CALM = [400.0 + 0.05 * (i % 3) for i in range(40)]
"""Forty closes that barely move: realised volatility near zero, so every expiry is RICH."""


def test_the_shadow_loop_wrote_nothing_on_a_day_the_rich_skip_removed_every_contract(
        app, snapshot, monkeypatch):
    """The 14 Oct mistake, through the real proposer and the real writer.

    The drive fires, ``select_contract`` returns nothing because the skip removed everything,
    the proposer returns no intent -- so ``result.priced_candidates`` is empty and
    ``record_forward_cycle`` has nothing to record. Rows must exist anyway, tagged as the
    counterfactual they are, and the proposer must still return nothing.
    """
    intents, result, snap = _cycle(app, snapshot, closes=CALM)
    assert [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"] == []
    assert result.priced_candidates == [], "the premise: nothing was proposed or priced"
    batch = app.dashboard.rich_lifted
    assert batch is not None and batch.rows, (
        "the drive fired on a rich surface and the funnel's rich-only contracts were not staged")
    assert batch.cycle_at == result.at

    assert _count(app.conn, "shadow_prediction") == 0
    app._record_shadow_loop(result, snap)

    rows = _rows(app.conn)
    assert len(rows) == len(batch.rows) >= 1
    assert all(r.signal == LIFTED and not r.risk_allowed for r in rows)
    assert {r.refusing_rule for r in rows} == {shadow_db.RICH_SKIP_RULE}
    assert [r.rank for r in rows] == list(range(1, len(rows) + 1))
    # and the table's OWN signal is untouched: no row of the drive's record was written
    assert _rows(app.conn, "opening_drive") == []
    stats = app.dashboard.rich_lifted_stats
    assert stats is not None and stats.rows_written == len(rows) and stats.failures == 0


# ====================================== record-only: no order, no intent, no decision moved
def test_a_lifted_candidate_was_recorded_as_an_order_the_bot_placed(conn):
    """A counterfactual is not an order and must not be readable as a refusal either."""
    batch = _batch()
    assert shadow_loop.record_rich_lifted(conn, batch, config=load_config(env={})) == 5
    for table in ("order_events", "fill", "decision", "rejection"):
        assert _count(conn, table) == 0, f"the recorder wrote a row to {table}"
    for r in _rows(conn):
        assert r.signal == LIFTED != "opening_drive"
        assert r.risk_allowed is False
        assert r.refusing_rule == "RICH_SKIP"
        assert not re.fullmatch(r"R\d+[A-Z]?", r.refusing_rule), (
            "the refusing rule is spelled like a risk rule's code")
        assert r.resolved is False and r.resolution is None and r.exit_price is None
    # nothing in the risk package can emit the name
    # ...and long_term's own exit module, moved under paper_trading/risk (segregation F).
    risk_text = "\n".join(p.read_text() for p in [*(SRC / "risk").rglob("*.py"),
                                                  *(SRC / "paper_trading" / "risk").rglob("*.py")])
    assert "RICH_SKIP" not in risk_text


def test_the_recorder_gained_an_order_path():
    """The staging and writing code builds no intent, imports no broker, and submits nothing."""
    forbidden_names = {"OrderIntent", "Leg", "Side", "submit", "place_order", "send_order",
                       "Broker", "SimulatedBroker", "WebullBroker"}
    tree = ast.parse((SRC / "learning" / "shadow.py").read_text())
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))
             and n.name in {"stage_rich_lifted", "record_rich_lifted", "RichLiftedBatch",
                            "RichLiftedRow", "RichLiftedStats"}]
    assert len(nodes) == 5
    app_tree = ast.parse((SRC / "app.py").read_text())
    nodes.append(next(n for n in app_tree.body if isinstance(n, ast.FunctionDef)
                      and n.name == "_stage_rich_lifted"))
    for node in nodes:
        used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        used |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        assert not (used & forbidden_names), (node.name, used & forbidden_names)
    imports = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not [m for m in imports if m.startswith("tbot.broker")], imports


def test_the_recorder_changed_what_the_drive_bought(app, snapshot, monkeypatch):
    """The differential: the same cycles with the recorder ON and OFF buy the same things.

    Both switch positions, calls and puts, a rich surface and a fair one, the fire that buys
    and the fire that does not: the intents (compared whole, ``meta`` included), the cycle's
    errors, the chip's sentence and the drive log are identical. And a recorder that raises on
    the staging path moves nothing either.
    """
    def run(enabled: bool, closes, right_up: bool, boom: bool = False):
        app.dashboard.opening_drive_log.days.clear()
        app.config["shadow_rich_lifted_enabled"] = enabled
        session = session_for(AT.date())
        app.dashboard.intraday = BarSeries("TSLA", "5m", [
            Bar(ts=session.open, open=400.0, high=402.0 if right_up else 400.0,
                low=400.0 if right_up else 398.0, close=402.0 if right_up else 398.0,
                volume=500_000)])
        app.dashboard.regime = None
        app.dashboard.daily_closes = list(closes)
        snap = dataclasses.replace(snapshot, ingest_ts=FRESH.astimezone(dt.UTC))
        propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
        result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
        with pytest.MonkeyPatch.context() as m:
            if boom:
                def raising(*a, **k):
                    raise RuntimeError("staging blew up")
                m.setattr(shadow_loop, "stage_rich_lifted", raising)
            intents = propose(snap, [], result)
        drive_intents = [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"]
        # `repr`, not `==`: a recorded quote carries NaN greeks and NaN != NaN
        return ([repr(i) for i in drive_intents],
                [e for e in result.errors if e.startswith("opening drive")],
                app.dashboard.opening_drive.why)

    staged_somewhere = False
    for closes in (CALM, []):
        for up in (True, False):
            off = run(False, closes, up)
            assert app.dashboard.rich_lifted is None
            on = run(True, closes, up)
            staged_somewhere |= app.dashboard.rich_lifted is not None
            assert on == off, (len(closes), up)
            assert run(True, closes, up, boom=True) == off, (
                "a staging failure changed the drive's decision")
    # and the guard is not vacuous: a rich surface really did stage something with it ON
    assert staged_somewhere
    assert run(False, CALM, True)[0] == [], "the premise: the skip leaves the drive nothing"


def test_the_lifted_rank_one_was_not_what_the_drive_would_pick():
    """2,700 seeded surfaces: the lifted set is the drive's own candidate set, ranked as it ranks.

    Recorded chains x calls and puts x 90 seeded volatility surfaces (each expiry: no reading,
    FAIR, or RICH at a random premium), a random budget, decay horizon and rich band, priced at
    the recorded ask or ten cents over it. Wherever the real selection returns nothing:

    * every contract in ``rich_alone`` is refused by the rich skip and by NO other rule
      (``refusals`` with the skip lifted is empty; with it, it is exactly ``["rich"]``);
    * rank one of the lifted set IS what ``select_contract`` returns with the skip lifted, and
      the lifted selection is empty exactly when ``rich_alone`` is -- so "what the drive would
      have proposed" is not a second implementation of the drive;
    * peeling the selection pick by pick returns the lifted set in the drive's own order.
    """
    n = nothing = with_lifted = peeled = 0
    for rec in recorded_chains():
        expiries = sorted({q.expiry for q in rec.snapshot.quotes
                           if (q.expiry - rec.asof).days >= 1})
        for right in ("C", "P"):
            reading = rec.reading(right)
            for seed in range(90):
                rng = random.Random(f"{rec.name}|{right}|{seed}")
                vols = {}
                for e in expiries:
                    kind = rng.random()
                    if kind < 0.15:
                        continue                                     # no reading: not rich
                    prem = rng.choice([0.01, 0.03]) if kind < 0.4 else rng.uniform(0.05, 0.30)
                    vols[e] = VolReading(expiry=e, dte=(e - rec.asof).days,
                                         implied=0.30 + prem, realised=0.30, contracts=40)
                cfg = {**BASE,
                       "theta_budget": rng.choice([0.25, 0.31, 1.0]),
                       "opening_drive_rich_premium_max": rng.choice([0.05, 0.09, 0.13])}
                offer = rng.choice([None, lambda q: round(q.ask + 0.10, 2)])
                kw = dict(asof=rec.asof, config=cfg, vols=vols or None,
                          budget=rng.choice([None, CAP, 60.0, 250.0]), offered=offer)
                n += 1
                if select_contract(rec.snapshot, reading, **kw) is not None:
                    continue
                nothing += 1
                funnel = drive_funnel(rec.snapshot, reading, **kw)
                assert funnel is not None and not funnel.survivors
                ranked = rank_like_the_drive(funnel.rich_alone)
                lifted = select_contract(rec.snapshot, reading, **{**kw, "vols": None})
                if not ranked:
                    assert lifted is None, (rec.name, right, seed)
                    continue
                with_lifted += 1
                assert lifted is not None and lifted.occ_symbol == ranked[0].occ_symbol, (
                    rec.name, right, seed, lifted and lifted.occ_symbol, ranked[0].occ_symbol)
                flt_on = DriveFilter.build(reading, asof=rec.asof, config=cfg,
                                           vols=vols or None, budget=kw["budget"],
                                           offered=offer)
                flt_off = DriveFilter.build(reading, asof=rec.asof, config=cfg, vols=None,
                                            budget=kw["budget"], offered=offer)
                for q in ranked:
                    assert flt_off.refusals(q, limit=12) == [], (rec.name, right, seed)
                    assert flt_on.refusals(q, limit=12) == ["rich"], (rec.name, right, seed)
                if n % 9 == 0:
                    quotes = list(rec.snapshot.quotes)
                    picks = []
                    for _ in range(min(3, len(ranked))):
                        book = dataclasses.replace(rec.snapshot, quotes=quotes)
                        got = select_contract(book, reading, **{**kw, "vols": None})
                        if got is None:
                            break
                        picks.append(got.occ_symbol)
                        quotes = [q for q in quotes if q.occ_symbol != got.occ_symbol]
                    assert picks == [q.occ_symbol for q in ranked[:len(picks)]], (
                        rec.name, right, seed)
                    peeled += 1
    assert n >= 2000, n
    assert nothing >= 600 and with_lifted >= 300 and peeled >= 25, (nothing, with_lifted, peeled)


def test_a_lifted_tie_was_broken_the_other_way_from_the_drive():
    """Two contracts of one expiry with the same |delta|: the drive's
    ``max(..., key=(abs(delta), occ_symbol))`` takes the LAST symbol, and the lifted ranking
    must, or "rank one" is not the contract the drive would have bought. Real chains rarely
    tie, so the tie is made: the top contract twice under two symbols."""
    rec, reading, _vols, funnel = _book()
    top = rank_like_the_drive(funnel.rich_alone)[0]
    a = dataclasses.replace(top, occ_symbol=top.occ_symbol[:-1] + "0")
    b = dataclasses.replace(top, occ_symbol=top.occ_symbol[:-1] + "1")
    for order in ([a, b], [b, a]):
        assert rank_like_the_drive(order)[0].occ_symbol == b.occ_symbol
    quotes = [q for q in rec.snapshot.quotes if q.occ_symbol != top.occ_symbol] + [a, b]
    book = dataclasses.replace(rec.snapshot, quotes=quotes)
    picked = select_contract(book, reading, asof=rec.asof, config=dict(BASE), vols=None,
                             budget=CAP)
    assert picked is not None and picked.occ_symbol == b.occ_symbol


# ====================================== bounded, idempotent, never raises
def test_a_restart_duplicated_the_lifted_rows(tmp_path):
    """The same cycle recorded again, after a restart, writes nothing new -- and does not
    undo a resolution the first pass's grader already wrote."""
    path = tmp_path / "t.sqlite3"
    cfg = load_config(env={})
    first = connect(path)
    migrate(first)
    batch = _batch()
    assert shadow_loop.record_rich_lifted(first, batch, config=cfg) == 5
    row = _rows(first)[0]
    shadow_db.resolve_prediction(first, row.id, exit_at=row.resolve_after, exit_price=1.0,
                                 exit_source="book", pnl_dollars=-5.0, pnl_pct=-0.1,
                                 resolution="LOSS")
    first.close()

    second = connect(path)                                    # the restarted process
    migrate(second)
    again = shadow_loop.record_rich_lifted(second, batch, config=cfg)
    assert again == 5, "an update of a held row is a write, not a refusal"
    assert len(_rows(second)) == 5
    assert _count(second, "shadow_prediction_context") == 5
    assert [r.resolution for r in _rows(second)].count("LOSS") == 1, (
        "the replay disturbed a resolution already written")
    # a replay with a different price is still one row per key, not a second row
    cheaper = _batch(price_of=lambda q: EntryLimit(price=q.ask - 0.01, basis="shifted",
                                                   recorded=q.ask))
    shadow_loop.record_rich_lifted(second, cheaper, config=cfg)
    assert len(_rows(second)) == 5 and _count(second, "shadow_prediction_context") == 5
    second.close()


def test_the_daily_row_ceiling(conn):
    """A long refused day cannot flood the table: at most N NEW rows per Eastern date, counted
    from the table so a restart does not reset it, and an update of a held row is not new."""
    cfg = {**load_config(env={}), "shadow_rich_lifted_max_rows_per_day": 7}
    rec, *_ = _book()
    stats = shadow_loop.RichLiftedStats()
    cycles = [rec.at + dt.timedelta(minutes=k) for k in range(4)]
    out = [shadow_loop.record_rich_lifted(conn, _batch(at=c), config=cfg, stats=stats)
           for c in cycles]
    assert out == [5, 2, 0, 0]
    assert len(_rows(conn)) == 7 and stats.rows_over_ceiling == 3 + 5 + 5
    # a replay of a cycle already on disk is an update, even at the ceiling
    assert shadow_loop.record_rich_lifted(conn, _batch(at=cycles[0]), config=cfg) == 5
    assert len(_rows(conn)) == 7
    # a restart (a fresh stats object, the same table) is still at the ceiling
    assert shadow_loop.record_rich_lifted(
        conn, _batch(at=rec.at + dt.timedelta(minutes=9)), config=cfg,
        stats=shadow_loop.RichLiftedStats()) == 0
    # per CYCLE the bound is the top-N of the shadow loop
    wide = {**load_config(env={}), "shadow_loop_top_n": 2}
    assert shadow_loop.record_rich_lifted(
        conn, _batch(at=rec.at + dt.timedelta(days=1)), config=wide) == 2


def test_the_ceiling_counted_utc_days(conn):
    """At 21:34 Eastern the UTC date is already tomorrow: the day is the market's, not UTC's."""
    cfg = {**load_config(env={}), "shadow_rich_lifted_max_rows_per_day": 5}
    late = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)       # 01:34 UTC on the 29th
    morning = dt.datetime(2026, 9, 29, 9, 46, tzinfo=ET)
    assert shadow_loop.record_rich_lifted(conn, _batch(at=late), config=cfg) == 5
    assert shadow_loop.record_rich_lifted(conn, _batch(at=morning), config=cfg) == 5
    assert {r.market_date for r in _rows(conn)} == {dt.date(2026, 9, 28), dt.date(2026, 9, 29)}


def test_a_recorder_failure_stopped_the_cycle(conn, caplog, monkeypatch):
    """A cycle never raises: the writer failing is counted, logged once per cause, and the
    rest of the loop (the real candidates, the resolution) still runs."""
    cfg = load_config(env={})

    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(shadow_db, "record_shadow_candidate", boom)
    stats = shadow_loop.RichLiftedStats()
    with caplog.at_level(logging.DEBUG, logger="tbot.learning.shadow"):
        for _ in range(3):
            assert shadow_loop.record_rich_lifted(conn, _batch(), config=cfg, stats=stats) == 0
    warns = [r for r in caplog.records if r.levelno == logging.WARNING
             and "rich-lifted recorder failed" in r.getMessage()]
    assert len(warns) == 1, "one WARNING per cause, then DEBUG"
    assert stats.failures == 3 and "disk on fire" in (stats.last_failure or "")
    # a staging failure is swallowed at the app seam too, and sets nothing
    state = DashboardState()
    rec, _reading, vols, funnel = _book()
    snap = rec.snapshot

    def pricing_blew_up(*a, **k):
        raise ValueError("no surface")
    monkeypatch.setattr(app_module, "reprice", pricing_blew_up)
    _stage_rich_lifted(state, funnel=funnel, result=CycleResult(
        at=rec.at, level=Level.L4_FULL, market_open=True), snapshot=snap,
        config=dict(BASE), vols=vols, surface=None, view=None, asof=rec.asof, now=rec.at,
        budget=CAP, confidence=0.55)
    assert state.rich_lifted is not None and not state.rich_lifted.rows
    assert state.rich_lifted.unpriced >= 1, "a contract nobody could price was not counted"


def test_an_unpriced_lifted_contract_was_recorded_at_an_invented_price(conn):
    """Missing data must never become invented data: a contract the drive could not have
    priced is skipped and counted, and a premium nobody read is NULL, never 0.0."""
    _rec, _, vols, funnel = _book()
    ranked = rank_like_the_drive(funnel.rich_alone)
    skip = {ranked[0].occ_symbol, ranked[2].occ_symbol}

    def price_of(q):
        if q.occ_symbol in skip:
            return None
        if q.occ_symbol == ranked[1].occ_symbol:
            return EntryLimit(price=float("nan"), basis="recorded", recorded=1.0)
        return _price(q)

    no_reading = {e: v for e, v in vols.items() if e != ranked[3].expiry}
    batch = _batch(price_of=price_of, vols=no_reading)
    assert batch.unpriced >= 3
    assert not ({r.quote.occ_symbol for r in batch.rows} & (skip | {ranked[1].occ_symbol}))
    assert [r.rank for r in batch.rows] == list(range(1, len(batch.rows) + 1))
    shadow_loop.record_rich_lifted(conn, batch, config=load_config(env={}))
    assert all(r.entry_price is not None and r.entry_price > 0 for r in _rows(conn))
    ctx = shadow_db.load_context(conn, LIFTED)
    premiums = {k[1]: v["rich_premium"] for k, v in ctx.items()}
    for row in batch.rows:
        if row.quote.expiry == ranked[3].expiry:
            assert premiums[row.quote.occ_symbol] is None, "an absent reading became a number"
        else:
            assert premiums[row.quote.occ_symbol] == pytest.approx(0.20)


def test_a_lifted_row_priced_a_contract_differently_from_the_candidate_writer(conn):
    """One mapping, two writers: every column both write is the same for the same quote."""
    rec, _, _, funnel = _book()
    q = rank_like_the_drive(funnel.rich_alone)[0]
    batch = _batch(top_n=1)
    shadow_loop.record_rich_lifted(conn, batch, config=load_config(env={}))
    from tbot.risk.order import Leg, OrderIntent, Side
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
        submitted_at=rec.at, profit_target=10.0, quote_age_s=5.0, underlying_age_s=5.0,
        meta={"strategy": "opening_drive", "confidence": 0.55})
    from tbot.risk.rules import RiskDecision, Verdict
    result = CycleResult(at=rec.at + dt.timedelta(minutes=30), level=Level.L4_FULL,
                         market_open=True)
    result.priced_candidates = [(intent, RiskDecision(allowed=True,
                                                      verdicts=[Verdict.ok("R1")]))]
    shadow_loop.record_forward_cycle(conn, result, config=load_config(env={}),
                                     spot=rec.snapshot.spot, spot_source="webull_chain")
    a = next(r for r in shadow_db.load_shadow_predictions(conn) if r.signal == LIFTED)
    b = next(r for r in shadow_db.load_shadow_predictions(conn) if r.signal == "opening_drive")
    same = ("occ_symbol", "right", "strike", "expiry", "dte", "entry_price", "bid", "ask",
            "mid", "delta", "gamma", "theta", "vega", "iv", "spot", "spot_source",
            "hold_hours", "quantity", "market_date")
    for col in same:
        assert getattr(a, col) == getattr(b, col), col


# ====================================== graded by the existing resolver, at the right instant
def _write_book(recorder, quote, *, at, bid, ask):
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at, spot=368.0,
                         quotes=[dataclasses.replace(quote, bid=bid, ask=ask)])
    recorder.record(snap, market_date(at))


def test_the_lifted_rows_were_graded_at_the_wrong_instant(conn, tmp_path):
    """Graded by ``resolve_due`` with no new grading code: at the bid (never the mid), on the
    recorded book of the instant the hold ends -- the EARLIER of the hold and the session
    flatten, so a row struck at 15:30 is graded at 15:40, not on an after-close bid."""
    cfg = load_config(env={})
    _rec, _, _, funnel = _book()
    q = rank_like_the_drive(funnel.rich_alone)[0]
    book = OptionBookRecorder(root=tmp_path, compact_every=1000)

    # a mid-session row: due one hour later
    at = dt.datetime(2026, 9, 29, 10, 17, tzinfo=ET)
    batch = _batch(at=at, top_n=1)
    shadow_loop.record_rich_lifted(conn, batch, config=cfg)
    due = at + dt.timedelta(hours=shadow_loop.hold_hours(cfg))
    # the fabricated later cycle: bid 2.00 / ask 2.40 -> mid 2.20; a sale gets the bid
    _write_book(book, q, at=due, bid=2.00, ask=2.40)
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=due + dt.timedelta(minutes=1))
    assert summary.resolved == 1 and summary.wins == 1
    row = _rows(conn)[0]
    entry = batch.rows[0].limit_price
    assert row.resolve_after == due and row.resolution == "WIN"
    assert row.exit_price == 2.00, "graded at the mid, not the bid"
    assert row.pnl_dollars == pytest.approx((2.00 - entry) * 100.0)

    # a late row: struck 15:30 ET with a one-hour hold, the flatten (15:40) comes first
    late = dt.datetime(2026, 9, 29, 15, 30, tzinfo=ET)
    shadow_loop.record_rich_lifted(conn, _batch(at=late, top_n=1), config=cfg)
    flat = dt.datetime(2026, 9, 29, 15, 40, tzinfo=ET)
    assert shadow_loop.exit_instant(late, cfg) == flat
    _write_book(book, q, at=flat, bid=0.10, ask=0.12)                       # the flatten's bid
    _write_book(book, q, at=late + dt.timedelta(hours=1), bid=5.0, ask=5.2)  # past the close
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=late + dt.timedelta(hours=2))
    assert summary.resolved >= 1
    graded = next(r for r in _rows(conn) if r.cycle_at == late.astimezone(dt.UTC))
    assert graded.resolve_after == flat.astimezone(dt.UTC)
    assert graded.exit_price == 0.10 and graded.resolution == "LOSS", (
        "graded on a bid recorded after the session flatten")


def test_the_lifted_rows_priced_what_the_drive_would_have_paid(app, snapshot, monkeypatch):
    """The limit on a lifted row is the limit the real drive offers, from the same functions.

    Run the real proposer twice on the same book: once with the skip in force (it buys nothing
    and stages rows), once with the skip lifted by monkeypatching the one predicate that makes
    it (it buys its rank-one contract). The staged rank-one row and the real order name the
    same contract at the same limit and the same size.
    """
    _, _, _snap = _cycle(app, snapshot, closes=CALM)
    staged = app.dashboard.rich_lifted
    assert staged is not None and staged.rows
    first = staged.rows[0]

    app.dashboard.opening_drive_log.days.clear()
    monkeypatch.setattr(selection_module, "_is_rich", lambda vols, expiry, band=0.0: False)
    intents, result, _ = _cycle(app, snapshot, closes=CALM)
    drive = [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"]
    assert len(drive) == 1, result.errors
    bought = drive[0]
    assert bought.legs[0].quote.occ_symbol == first.quote.occ_symbol
    assert bought.limit_price == pytest.approx(first.limit_price)
    assert bought.quantity == staged.quantity
    assert bought.meta["confidence"] == staged.confidence
    assert app.dashboard.rich_lifted is None, "a cycle that bought still staged a counterfactual"


# ====================================== the stale batch, the disagreeing funnel, the switch
def test_a_batch_from_another_cycle_was_written(app, snapshot):
    """A batch is for one cycle: a later cycle (which did not fire) must not write it again,
    and the drive read clears it before any early return."""
    _, _result, _snap = _cycle(app, snapshot, closes=CALM)
    assert app.dashboard.rich_lifted is not None
    # the next cycle: the drive does not fire (the open has not moved)
    later = AT + dt.timedelta(minutes=1)
    _, result2, snap2 = _cycle(app, snapshot, at=later, closes=CALM, fires=False)
    assert app.dashboard.rich_lifted is None, "the previous cycle's batch was left in place"
    # and even if it were left in place, the writer refuses a batch from another cycle
    app.dashboard.rich_lifted = shadow_loop.RichLiftedBatch(
        cycle_at=AT, rows=_batch().rows, quantity=1, band=0.09, confidence=0.5, spot=1.0,
        spot_source="x", candidates=1, unpriced=0)
    app._record_shadow_loop(result2, snap2)
    assert _rows(app.conn) == []


def test_a_staged_limit_was_over_the_budget_the_drive_would_have_refused_it_at():
    """The drive offers a contract only inside its budget, applied to the price it offers
    (``entry_limit(..., max_cost=budget)``). The counterfactual is held to the same line: a
    contract the drive could not have bought at its own limit is skipped and counted, never
    recorded at a price the drive would not have paid. Real ``reprice`` on the recorded book."""
    from tbot.compute.repricer import build_surface
    state = DashboardState()
    rec, _, vols, funnel = _book()
    _stage_rich_lifted(
        state, funnel=funnel, result=CycleResult(
            at=rec.at, level=Level.L4_FULL, market_open=True), snapshot=rec.snapshot,
        config=dict(BASE), vols=vols, surface=build_surface(rec.snapshot, rec.asof),
        view=None, asof=rec.asof, now=rec.snapshot.ingest_ts, budget=50.0, confidence=0.55)
    staged = state.rich_lifted
    assert staged is not None
    assert staged.unpriced >= 1, "nothing was priced out by a $50 budget: the premise is vacuous"
    for row in staged.rows:
        assert row.limit_price * 100.0 <= 50.0, (row.quote.occ_symbol, row.limit_price)


def test_the_staged_rows_were_not_in_the_drives_order():
    """PUTS, where the drive's order and a symbol sort are opposite (a higher |delta| is a
    higher strike, a later symbol): the staged rows keep the drive's own order, nearest expiry
    then highest |delta|, with ranks counted among the priceable. Real ``reprice`` on the
    recorded book, at the drive's budget."""
    from tbot.compute.repricer import build_surface
    rec = next(r for r in recorded_chains() if r.name == "webull-2026-09-29-1125")
    vols = _rich_vols(rec)
    kw = dict(asof=rec.asof, config=dict(BASE), vols=vols, budget=CAP)
    reading = rec.reading("P")
    funnel = drive_funnel(rec.snapshot, reading, **kw)
    assert select_contract(rec.snapshot, reading, **kw) is None
    assert funnel is not None and len(funnel.rich_alone) >= 4
    state = DashboardState()
    _stage_rich_lifted(
        state, funnel=funnel, result=CycleResult(
            at=rec.at, level=Level.L4_FULL, market_open=True), snapshot=rec.snapshot,
        config=dict(BASE), vols=vols, surface=build_surface(rec.snapshot, rec.asof),
        view=None, asof=rec.asof, now=rec.snapshot.ingest_ts, budget=CAP, confidence=0.55)
    staged = state.rich_lifted
    assert staged is not None and len(staged.rows) >= 3
    drives_order = [q.occ_symbol for q in rank_like_the_drive(funnel.rich_alone)]
    got = [r.quote.occ_symbol for r in staged.rows]
    assert got == [o for o in drives_order if o in set(got)], (got, drives_order)
    assert got != sorted(got), "the premise: on puts the drive's order is not symbol order"
    assert [r.rank for r in staged.rows] == list(range(1, len(got) + 1))
    # and the head of that order is what the drive itself picks with the skip lifted
    lifted = select_contract(rec.snapshot, reading, **{**kw, "vols": None})
    assert lifted is not None and lifted.occ_symbol == drives_order[0]


def test_a_funnel_that_disagreed_with_the_selection_was_recorded(app, snapshot, monkeypatch):
    """The selection said nothing and the funnel found a survivor: they were handed different
    inputs, and this is not a book to count."""
    state = DashboardState()
    rec, _reading, vols, funnel = _book()
    with_survivor = dataclasses.replace(funnel, survivors=(funnel.rich_alone[0],))
    _stage_rich_lifted(
        state, funnel=with_survivor, result=CycleResult(
            at=rec.at, level=Level.L4_FULL, market_open=True), snapshot=rec.snapshot,
        config=dict(BASE), vols=vols, surface=None, view=None, asof=rec.asof, now=rec.at,
        budget=CAP, confidence=0.55)
    assert state.rich_lifted is None
    for none_funnel in (None, dataclasses.replace(funnel, rich_alone=())):
        _stage_rich_lifted(
            state, funnel=none_funnel, result=CycleResult(
                at=rec.at, level=Level.L4_FULL, market_open=True), snapshot=rec.snapshot,
            config=dict(BASE), vols=vols, surface=None, view=None, asof=rec.asof,
            now=rec.at, budget=CAP, confidence=0.55)
        assert state.rich_lifted is None


def test_the_switches_were_ignored(app, snapshot):
    """The record-only features ship ON, the switch really turns it off, and the master
    switch of the shadow loop turns this one off with it."""
    assert DEFAULTS["shadow_rich_lifted_enabled"] is True
    assert DEFAULTS["shadow_rich_lifted_max_rows_per_day"] == 600
    assert DEFAULTS["shadow_loop_top_n"] == 5
    assert load_config(env={})["shadow_rich_lifted_enabled"] is True
    assert load_config(env={"TBOT_SHADOW_RICH_LIFTED_ENABLED": "false"})[
        "shadow_rich_lifted_enabled"] is False

    app.config["shadow_rich_lifted_enabled"] = False
    _cycle(app, snapshot, closes=CALM)
    assert app.dashboard.rich_lifted is None

    app.config["shadow_rich_lifted_enabled"] = True
    app.dashboard.opening_drive_log.days.clear()
    _, result, snap = _cycle(app, snapshot, closes=CALM)
    assert app.dashboard.rich_lifted is not None
    app.config["shadow_loop_enabled"] = False
    app._record_shadow_loop(result, snap)
    assert _rows(app.conn) == []
    app.config["shadow_loop_enabled"] = True
    app.config["shadow_rich_lifted_enabled"] = False       # switched off after staging
    app._record_shadow_loop(result, snap)
    assert _rows(app.conn) == []


def test_the_rich_lifted_recorder_is_called_from_the_cycle_not_merely_built():
    """Writer and reader are both reached from the cycle, in the right order."""
    tree = ast.parse((SRC / "app.py").read_text())

    def calls(fn: ast.FunctionDef) -> dict[str, int]:
        out: dict[str, int] = {}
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
    assert "_stage_rich_lifted" in c, "the drive path never stages the counterfactual"
    assert c["select_contract"] < c["drive_funnel"] < c["_stage_rich_lifted"]
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
               and n.name == "Application")
    rec = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
               and n.name == "_record_shadow_loop")
    c = calls(rec)
    # N3a (20 Nov 2026) moved the grading call out of `_record_shadow_loop` into its own method,
    # `_resolve_shadow_due`, which the loop still calls last (and `run_once` calls at the end of the
    # tail): the call the test follows is that one, and the method holds `resolve_due`.
    assert "record_rich_lifted" in c and "_resolve_shadow_due" in c
    assert c["record_forward_cycle"] < c["record_rich_lifted"] < c["_resolve_shadow_due"], (
        "the counterfactual must be written after the real candidates and before the grading")
    resolver = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                    and n.name == "_resolve_shadow_due")
    assert "resolve_due" in calls(resolver)


# ====================================== every reader of shadow_prediction
KNOWN_READERS = {
    "src/tbot/storage/shadow.py": "the writer, the resolver, the graded read: groups by signal",
    "src/tbot/learning/shadow.py": "the recorders and the resolver",
    "src/tbot/app.py": "the writer's seam: after the tick, after the real candidates",
    "src/tbot/storage/db.py": "the timestamp migration: signal-agnostic, restamps to UTC",
    "src/tbot/web/api.py": "/api/shadow: by_signal, counts, newest -- LIFTED excluded by name",
    "src/tbot/web/trades_view.py": (
        "the all-trades view (item 17, 18 Nov 2026): reads shadow_prediction row by row and "
        "decides every counterfactual by NAME. A COUNTERFACTUAL_SIGNALS row is `what_if` "
        "whatever its risk_allowed, never `shadow`; an own-tag row is `shadow` only when "
        "risk_allowed is 1; `sources` is keyed per (table, kind) so a counterfactual row never "
        "stands for the bot's own newest pick (the mistake "
        "test_a_confidence_refusal_row_made_the_shadow_page_look_fresh names)"),
    "src/tbot/research/eod_review.py": (
        "the end-of-day review (item 18, 18 Nov 2026): reads shadow_prediction directly and "
        "through trades_view.build_day. It decides every counterfactual by NAME: a "
        "COUNTERFACTUAL_SIGNALS row (the rich-lifted row included) or a risk-refused row is a "
        "what-if stream, never the strategy's own record (eod_review.py, the stream classifier); "
        "its per-strategy samples count only own-tag rows with risk_allowed 1"),
    "scripts/shadow_report.py": "the report: per signal, the block is its own",
    "scripts/daily_rule_review.py": (
        "the daily review's command (W3-REVIEW, 21-22 Nov 2026; joined in the wave-3 join): reads "
        "load_shadow_predictions and hands the rows to rule_review.window_practice, which decides every "
        "counterfactual by NAME through eod_review.strategy_samples. A strategy's own practice trade is a "
        "graded row of its EXACT tag with risk_allowed 1. A COUNTERFACTUAL_SIGNALS row (the rich-lifted "
        "row, the arm rows, the confidence refusal, the desk's <tag>_below_bar rows) or a risk-refused "
        "row is a what-if stream, never a strategy's own record; for the drive and the desk only "
        "(rule_review.WHAT_IF_COUNTS_FOR) a graded what-if row answers the review's 'traded or not', "
        "labelled what-if and counted by independent windows. Since 22 Nov 2026 the same rows also give "
        "a MONEY sample (rule_review.day_money): it leaves out the desk's _inverted mirror rows "
        "(reported apart, never counted), the drive's experiment arms and rich-lifted rows (by name) and "
        "rows graded by the old window (graded_before_hold_ended), and never adds own and what-if rows. "
        "It writes no learning state: a day file and change-ledger rows in the data folder"),
    "scripts/what_if_regrade.py": (
        "the what-if re-grade's command (25 Nov 2026): reads load_shadow_predictions of BOTH prediction tables, read only, "
        "and prints a second grade (wl1: the strategy's own exit replayed on the recorded book) beside the one-hour grade "
        "(wl0). It decides every counterfactual by NAME (tbot.research.what_if_ladder.stream_kind, from "
        "COUNTERFACTUAL_SIGNALS and the desk's _inverted_ mirror) and prints each (table, signal) stream apart: a "
        "counterfactual row is a what-if stream, never the strategy's own record, and the streams are never added. It "
        "writes only a side file of its own (what_if_grades.sqlite3) and only when asked; no learner reads it yet"),
    "src/tbot/research/what_if_ladder.py": (
        "the re-grade's grader: takes rows the command loaded, never queries the ledger for rows itself (the one SELECT is "
        "the real lots' fills). Every row keeps its own table, signal and risk_allowed in the grade; counterfactual signals "
        "and the mirror are labelled by name (stream_kind) and summarised per (table, signal), so a re-grade can never "
        "stand for the bot's own record of a strategy"),
    "src/tbot/research/take_profit_shadow.py": (
        "the offline take-profit shadow (option A, 26 Nov 2026): reads load_shadow_predictions of the long_term table only, one session "
        "at a time, read only, and grades each row under seven take-profit rules through the what-if grader. A row is a what-if "
        "(a fill at the row's ask that no order may have had) and is labelled so; it never adds a row to any strategy's own record, writes "
        "no prediction row and no ledger row, and feeds no learner: its one output is a report block and a side file of its own"),
    "src/tbot/learning/tier_promotion.py": (
        "the promotion gate: filters on the EXACT real strategy tags "
        "(opening_drive/macd_rsi/long_term/strategy_space/the five signal_desk sub-signals) -- "
        "RICH_LIFTED_SIGNAL ('opening_drive_rich_lifted') and the arm rows "
        "('opening_drive_arm_N0'/'_L1'/'_L2') carry different signal strings and never match, "
        "so they are excluded by construction, never counted toward a strategy's eligibility"),
    "src/tbot/learning/parameter_tuner.py": (
        "does not read shadow_prediction directly -- the one match is a docstring mention, "
        "not a query. Its only data path is tier_promotion.strategy_outcomes_since_version, "
        "which calls the SAME _graded_rows the promotion gate above does, filtered on the "
        "SAME exact STRATEGY_TAGS; RICH_LIFTED_SIGNAL and the arm rows are excluded by that "
        "filter already, not re-decided here"),
    "src/tbot/learning/parameter_candidates.py": (
        "does not read shadow_prediction at all -- the one match is a module-docstring "
        "mention (candidate_verdict grades strategy_parameter_candidate's own resolved rows, "
        "completely apart from shadow_prediction), not a query"),
    "src/tbot/shadow_learning/learning/drive_earn_back.py": (
        "does not read shadow_prediction directly -- the matches are docstring mentions of "
        "what it calls. Its only data path is tier_promotion.compute_eligibility, the SAME "
        "_graded_rows the promotion gate above uses, filtered on the SAME exact STRATEGY_TAGS; "
        "RICH_LIFTED_SIGNAL and the arm rows are excluded by that filter already, not "
        "re-decided here, same pattern as parameter_tuner.py above"),
    "src/tbot/llm/jev_trade_inputs.py": (
        "the trade-advisory sidecar's own read-only door (TRADE-ADVISORY, 8 Nov 2026): "
        "filters on rank = 1 AND signal IN KNOWN_STRATEGIES (the exact four real-proposer "
        "tags, mirroring tier_promotion.STRATEGY_TAGS), so RICH_LIFTED_SIGNAL "
        "('opening_drive_rich_lifted') and the arm rows carry a different signal string "
        "and never match -- excluded by the same exact-tag construction tier_promotion.py "
        "already uses, never re-decided here"),
    "src/tbot/llm/shadow.py": (
        "does not read shadow_prediction directly -- the one match is a module-docstring "
        "mention of the table jev_trade_inputs.py actually queries (JevTradeDoor, listed "
        "above); shadow.py's own send/log step takes that reader's already-filtered rows"),
    "src/tbot/llm/param_council_inputs.py": (
        "the council's own evidence-span context (added 8 Nov 2026, the five-question build): "
        "reads shadow_prediction directly (it may not import tbot.learning.tier_promotion, the "
        "model-layer import boundary), filtered on signal = the proposal's own EXACT strategy "
        "name -- the same STRATEGY_TAGS one-for-one mapping tier_promotion's own filter uses for "
        "these four tunable strategies. RICH_LIFTED_SIGNAL ('opening_drive_rich_lifted') and the "
        "arm rows ('opening_drive_arm_N0'/'_L1'/'_L2') carry different signal strings and never "
        "match an exact strategy name, so they are excluded by construction here too, never "
        "counted toward trading_days_spanned"),
    "src/tbot/llm/daily_review_inputs.py": (
        "the daily review's own funnel reader (added 9 Nov 2026): reads shadow_prediction "
        "filtered on signal = FUNNEL_SIGNAL_TAGS[strategy], the exact opening_drive/macd_rsi/ "
        "long_term tags, mirroring tier_promotion.STRATEGY_TAGS's own mapping for the same "
        "three (a parity test holds this equal and fails on drift). strategy_space is "
        "deliberately absent from FUNNEL_SIGNAL_TAGS -- its shadow mode never writes "
        "shadow_prediction at all -- so its funnel is never read from this table, never guessed "
        "at via a different strategy's rows. A SEPARATE count (confidence_refusals, 10 Nov "
        "2026) reads only signal = CONFIDENCE_REFUSAL_SIGNAL_TAGS[strategy] "
        "('opening_drive_confidence_refused'), as labelled context for the panel, never added "
        "to the funnel's counts; the lifted and arm rows match neither tag"),
}


def test_a_new_reader_of_shadow_prediction_decided_nothing_about_the_lifted_rows():
    """Every file that reads the table is listed, with how it treats the counterfactual. A new
    reader fails here until someone decides -- the way the readers below each decided."""
    needle = re.compile(r"shadow_prediction\b|load_shadow_predictions|graded_by_signal|"
                        r"pending_predictions|unresolved_due_times|record_forward_cycle|"
                        r"record_rich_lifted|record_arm_batch|shadow_arm_session|"
                        r"load_arm_sessions|resolve_due\(")
    found = set()
    for base in (ROOT / "src", ROOT / "scripts"):
        for p in base.rglob("*.py"):
            if needle.search(p.read_text()):
                found.add(str(p.relative_to(ROOT)))
    extra = found - set(KNOWN_READERS)
    assert not extra, f"a new reader of the shadow record decided nothing: {sorted(extra)}"
    # none of the learning that ADAPTS reads the table: calibration, lessons, learned rates.
    # tier_promotion.py is the SECOND deliberate exception (TIER-PROMOTION, 5 Nov 2026): it never
    # adapts a learned weight or bucket, it computes a stateless, point-in-time eligibility
    # snapshot (CLAUDE.md section 5) that needs an EXACT cycle_at cutoff at a parameter-version
    # boundary -- graded_by_signal's own start/end are Eastern market DATES, coarser than the
    # instant a version bump may land on, so the precise filter has to sit beside
    # load_shadow_predictions directly, the same reason shadow.py itself is exempt.
    # ...and long_term's own learning modules, moved under paper_trading/learning (segregation F),
    # and the shadow strategies' own, moved under shadow_learning/learning (segregation G).
    for p in [*(SRC / "learning").rglob("*.py"), *(SRC / "paper_trading" / "learning").rglob("*.py"),
              *(SRC / "shadow_learning" / "learning").rglob("*.py")]:
        if p.name in ("shadow.py", "tier_promotion.py"):
            continue
        assert "shadow_prediction" not in p.read_text(), p
        assert "load_shadow_predictions" not in p.read_text(), p
    for pkg in ("compute", "shadow_learning/compute", "paper_trading/compute", "risk", "paper_trading/risk"):
        for p in (SRC / pkg).rglob("*.py"):
            text = p.read_text()
            assert "shadow_prediction" not in text and "graded_by_signal" not in text, p


def _predict(conn, *, at, occ, signal, resolution, pnl, risk_allowed=True, rule=None,
             hold_h=1.0, entry=1.20, context=None):
    due = at + dt.timedelta(hours=hold_h)
    shadow_db.record_shadow_candidate(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right="C", strike=400.0, expiry=dt.date(2026, 10, 16), dte=4, entry_price=entry,
        bid=1.10, ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5,
        spot=400.0, spot_source="t", signal=signal, confidence=0.55, hold_hours=hold_h,
        risk_allowed=risk_allowed, refusing_rule=rule, quantity=1, resolve_after=due,
        context=context)
    row = conn.execute("SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
                       (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    shadow_db.resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=entry + pnl / 100,
                                 exit_source="book", pnl_dollars=pnl, pnl_pct=pnl / 120.0,
                                 resolution=resolution)


BASE_AT = dt.datetime(2026, 10, 7, 10, 0, tzinfo=ET)


def _seed(conn, *, lifted: int, own: int = 3):
    """``own`` opening-drive rows (one refused by a risk rule) and ``lifted`` counterfactual
    rows, the latter the NEWEST in the table, each its own non-overlapping hour."""
    for k in range(own):
        _predict(conn, at=BASE_AT + dt.timedelta(hours=2 * k), occ=f"TSLA261016C004{k}0000",
                 signal="opening_drive", resolution="WIN" if k == 0 else "LOSS",
                 pnl=40.0 if k == 0 else -30.0, risk_allowed=(k != 1),
                 rule=None if k != 1 else "R7")
    for k in range(lifted):
        _predict(conn, at=BASE_AT + dt.timedelta(days=1, hours=2 * k),
                 occ=f"TSLA261016C005{k:02d}000", signal=LIFTED, resolution="WIN",
                 pnl=99.0, risk_allowed=False, rule="RICH_SKIP",
                 context={"rich_premium": 0.10 + 0.01 * k, "rich_band": 0.09,
                          "richness": "RICH", "limit_basis": "recorded", "limit_shift": 0.0})


def _own_record(conn):
    return next(r for r in shadow_db.graded_by_signal(conn).by_signal
                if r.signal == "opening_drive")


def test_the_rich_lifted_rows_leaked_into_the_opening_drive_shadow_statistics(tmp_path):
    """Every reader of ``shadow_prediction``, with the counterfactual present and newer than
    the bot's own rows. The drive's statistics, the risk-refusal count, the last-recorded age
    and the excluded count must be exactly what they are without it."""
    lone = connect(":memory:")
    migrate(lone)
    _seed(lone, lifted=0)
    both = connect(tmp_path / "t.sqlite3")
    migrate(both)
    _seed(both, lifted=6)

    # 1. graded_by_signal: its own entry, and the drive's entry is byte-identical
    assert _own_record(both) == _own_record(lone)
    names = [r.signal for r in shadow_db.graded_by_signal(both).by_signal]
    assert names == ["opening_drive", LIFTED]

    # 2. the dashboard's facts: refused-by-risk, newest, excluded
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=both)
    ok, facts = api_module._ro_read(state, api_module._read_shadow_facts)
    assert ok
    assert facts["refused"] == 1, "a RICH_SKIP row was counted as refused by a risk rule"
    assert facts["newest"] == (BASE_AT + dt.timedelta(hours=4)).astimezone(dt.UTC), (
        "the age of the newest REAL candidate moved for a counterfactual")
    assert facts["lifted_newest"] is not None and facts["lifted_newest"] > facts["newest"]
    assert facts["lifted_by_date"] == {"2026-10-08": 6}

    # 3. /api/shadow: by_signal is the drive's alone; the block is separate and below the floor
    body = TestClient(create_app(state)).get("/api/shadow").json()
    assert body["available"] is True, body
    assert [s["signal"] for s in body["by_signal"]] == ["opening_drive"]
    assert body["refused_by_risk"] == 1
    rl = body["rich_lifted"]
    assert rl["signal"] == LIFTED and rl["rows"] == 6 and rl["market_dates"] == 1
    res = rl["result"]
    assert res["n"] == 6 and res["effective_n"] == 6 and res["verdict"] == "insufficient"
    assert res["win_rate"] is None and res["interval"] is None
    assert res["independent_wins"] is None, "a win/loss split was served below the floor"
    assert rl["floor"] == 30 and "counterfactual" in rl["definition"]
    assert rl["rows_by_market_date"] == {"2026-10-08": 6}

    # 4. the report: --signal opening_drive never shows it; the whole report shows a block of
    # its own that says it is a counterfactual and that the evidence is insufficient
    spec = importlib.util.spec_from_file_location("shadow_report_lrs", ROOT / "scripts"
                                                  / "shadow_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import contextlib
    import io
    for argv, expect_lifted in ((["--signal", "opening_drive"], False), ([], True)):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert mod.main(["--db", str(tmp_path / "t.sqlite3"), *argv]) == 0
        text = buf.getvalue()
        assert ("signal: " + LIFTED in text) is expect_lifted
        if expect_lifted:
            block = text.split("signal: " + LIFTED)[1]
            assert "COUNTERFACTUAL" in block and "INSUFFICIENT" in block
            assert "rows per market date: {'2026-10-08': 6}" in block
            assert "RICH_SKIP" in block
            assert "min +10.0, median +13.0, max +15.0 over 6 of 6 rows" in block, block
            own = text.split("signal: opening_drive\n")[1].split("signal: ")[0]
            assert "RICH_SKIP" not in own and "COUNTERFACTUAL" not in own
    lone.close()
    both.close()


def test_the_lifted_rows_were_never_queued_for_the_grader(conn, tmp_path):
    """The resolver reads every unresolved row, the lifted ones included: they are graded by
    the same grader (no new grading code) and counted in the same waiting/due queue."""
    shadow_loop.record_rich_lifted(conn, _batch(), config=load_config(env={}))
    pending = shadow_db.pending_predictions(
        conn, _batch().cycle_at + dt.timedelta(hours=3))
    assert len(pending) == 5 and {p.signal for p in pending} == {LIFTED}
    unresolved = shadow_db.unresolved_due_times(conn)
    assert len(unresolved.due_times) == 5


def test_the_floor_is_thirty_non_overlapping_windows_not_rows(tmp_path):
    """Below 30 independent windows the lifted block is 'insufficient' with no split; at 30 it
    is measured. Counted per window, never per row."""
    c = connect(tmp_path / "floor.sqlite3")
    migrate(c)
    # 40 rows in 5 windows
    for k in range(5):
        for r in range(8):
            _predict(c, at=BASE_AT + dt.timedelta(hours=2 * k, minutes=r),
                     occ=f"TSLA261016C006{r:02d}000", signal=LIFTED, resolution="LOSS",
                     pnl=-10.0, risk_allowed=False, rule="RICH_SKIP")
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=c)

    client = TestClient(create_app(state))
    res = client.get("/api/shadow").json()["rich_lifted"]["result"]
    assert res["n"] == 40 and res["effective_n"] == 5 and res["verdict"] == "insufficient"
    # 31 windows
    for k in range(5, 36):
        _predict(c, at=BASE_AT + dt.timedelta(hours=2 * k), occ="TSLA261016C00700000",
                 signal=LIFTED, resolution="WIN", pnl=20.0, risk_allowed=False,
                 rule="RICH_SKIP")
    res = client.get("/api/shadow").json()["rich_lifted"]["result"]
    assert res["effective_n"] >= 30 and res["verdict"] == "measured"
    c.close()


def test_an_older_reader_met_the_new_table_or_the_old_one(tmp_path):
    """The dashboard process may open a ledger the writer has not migrated (no sibling table):
    the context read is empty, not an error; and the statements the old writer ran are
    unchanged, so a ledger written by it carries no context and still reads."""
    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript((SRC / "storage" / "schema.sql").read_text())
    c.execute("DROP TABLE shadow_prediction_context")
    assert shadow_db.load_context(c) == {}
    assert shadow_db.count_signal_rows(c, LIFTED, dt.date(2026, 10, 14)) == 0
    # a write that carries a context on a ledger WITHOUT the sibling table still stores the row
    ok = shadow_db.record_shadow_candidate(
        c, cycle_at=BASE_AT, market_date=BASE_AT.date(), rank=1, occ_symbol="TSLA261016C00400000",
        root="TSLA", right="C", strike=400.0, expiry=dt.date(2026, 10, 16), dte=2,
        entry_price=1.0, bid=0.9, ask=1.0, mid=0.95, delta=0.2, gamma=None, theta=-0.5,
        vega=None, iv=None, spot=1.0, spot_source="t", signal=LIFTED, confidence=0.5,
        hold_hours=1.0, risk_allowed=False, refusing_rule="RICH_SKIP", quantity=1,
        resolve_after=BASE_AT + dt.timedelta(hours=1), context={"rich_premium": 0.1})
    assert ok is True, "an annotation that could not be written cost the prediction"
    assert _count(c, "shadow_prediction") == 1
    c.close()


# ====================================== the page: the reader is visible
def test_the_rich_lifted_block_had_no_reader_in_the_page(tmp_path):
    """The endpoint serves ``rich_lifted`` and the Top picks panel draws it, as its own line,
    saying it is a counterfactual and that below the floor there is nothing to conclude."""
    body = {
        "available": True, "note": None, "hold_hours": 1.0, "flatten_at": "15:40 ET",
        "provenance": "modelled", "definition": "d", "floor": 30, "computed_at": None,
        "computed_age_s": None, "last_recorded_at": None, "last_recorded_age_s": None,
        "waiting": 0, "due": 0, "overdue": 0, "undatable": 0, "grace_hours": 4.0,
        "refused_by_risk": 0, "excluded_rows": 0, "excluded_windows": 0, "searched_for": "x",
        "by_signal": [],
        "rich_lifted": {
            "signal": LIFTED, "label": "Rich expiries the opening drive skipped (what-if)",
            "enabled": True, "definition": "A counterfactual: never proposed.", "floor": 30,
            "rows": 12, "market_dates": 2,
            "rows_by_market_date": {"2026-10-14": 7, "2026-10-15": 5},
            "per_day_ceiling": 600, "last_recorded_at": None, "last_recorded_age_s": None,
            "result": {"verdict": "insufficient", "effective_n": 3, "independent_wins": None,
                       "interval": None},
            "recorder": {"rows_written": 12, "cycles_written": 3, "rows_collided": 1,
                         "rows_over_ceiling": 0, "unpriced": 2, "failures": 0,
                         "last_failure": None},
        },
    }
    out = run_page(f"renderShadow({js(body)}); __out=__els['shadowstatus'].innerHTML;",
                   tmp_path=tmp_path)
    assert "Rich expiries the opening drive skipped" in out
    assert "12 row(s) over 2 market date(s)" in out and "2026-10-14: 7" in out
    assert "not enough yet: 3 of 30" in out
    assert "12 written on 3 checks" in out and "2 the drive could not have priced" in out
    # the counters are this process's, and the page says so rather than reading as the record
    assert "Recorder since this process started" in out
    assert "A counterfactual" in out


# ====================================== `unpriced` counts what it says and nothing else
def test_the_rich_unpriced_counter_counted_more_than_the_contracts_it_examined():
    """``RichLiftedBatch.unpriced`` is "of those examined, how many the drive could not have
    priced" (TEST-HYGIENE-3; the LEARN-RICH-SHADOW verifier's section 3 observation). Examined means
    walked in the drive's order until ``top_n`` rows are priced: a contract past the last row is not
    examined and not counted; one the pricing step prices is not counted; a price that is ``None``,
    NaN, infinite, zero, negative or a bool is unusable and counted once each; a pricing step that
    RAISES is counted too (the drive would have refused the contract) and never raises out of
    the staging; and ``candidates`` stays the size of the whole ranked list throughout."""
    from types import SimpleNamespace

    _, _, _, funnel = _book()
    ranked = rank_like_the_drive(funnel.rich_alone)
    n = len(ranked)
    assert n >= 6, "the premise: more contracts than the largest top_n below"

    # three unpriced, then priced: the walk stops at the second priced row, not at the end
    asked: list[str] = []

    def three_dead_then_priced(q):
        asked.append(q.occ_symbol)
        return None if len(asked) <= 3 else _price(q)

    batch = _batch(top_n=2, price_of=three_dead_then_priced)
    assert (batch.unpriced, len(batch.rows), batch.candidates) == (3, 2, n)
    assert asked == [q.occ_symbol for q in ranked[:5]], (
        "contracts past the last row were examined, or ones before it were skipped")
    assert [r.quote.occ_symbol for r in batch.rows] == [q.occ_symbol for q in ranked[3:5]]

    # everything priced: nothing is unpriced, and only top_n of them were looked at
    asked.clear()

    def priced_and_spied(q):
        asked.append(q.occ_symbol)
        return _price(q)

    batch = _batch(top_n=5, price_of=priced_and_spied)
    assert (batch.unpriced, len(batch.rows), batch.candidates) == (0, 5, n)
    assert len(asked) == 5
    assert _batch(top_n=0, price_of=priced_and_spied).unpriced == 0

    # every unusable price, on every contract: all are examined, all are counted, none is a row
    for bad in (None, float("nan"), float("inf"), float("-inf"), 0.0, -1.0, True):
        def unusable(q, bad=bad):
            if bad is None:
                return None
            return SimpleNamespace(price=bad, basis="recorded", shift=None)

        batch = _batch(top_n=5, price_of=unusable)
        assert (batch.unpriced, len(batch.rows), batch.candidates) == (n, 0, n), bad

    def boom(q):
        raise RuntimeError("no surface")

    batch = _batch(top_n=5, price_of=boom)
    assert (batch.unpriced, len(batch.rows), batch.candidates) == (n, 0, n)


def test_the_rich_recorder_counted_unpriced_for_a_batch_it_did_not_record(conn):
    """``RichLiftedStats.unpriced`` adds a batch's count once per recorded batch and nothing when
    the recorder is switched off (the page shows it as the recorder's own, since this process
    started)."""
    batch = _batch(top_n=5, price_of=lambda q: None)
    assert batch.unpriced > 0 and not batch.rows
    stats = shadow_loop.RichLiftedStats()
    cfg = load_config(env={})
    shadow_loop.record_rich_lifted(conn, batch, config=cfg, stats=stats)
    assert stats.unpriced == batch.unpriced
    shadow_loop.record_rich_lifted(
        conn, batch, config={**cfg, shadow_loop.LIFTED_ENABLED_KEY: False}, stats=stats)
    assert stats.unpriced == batch.unpriced, "the switched-off recorder still counted"
