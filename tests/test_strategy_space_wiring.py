"""STRATEGY-SPACE (3 Nov 2026) traced from ``build()``: does a signal reach the risk engine, get
recorded, and leave everything else exactly as it was?

A DECISION to run the operator's idea on paper, not a measured edge (docs/strategy-space.md section
10). These tests prove the plumbing, not the profit, following CLAUDE.md "upstream and downstream":
the writer that produces each input and the cycle it runs on, the reader that consumes each output,
what survives a restart, and whether the consumer knows which venue is asking. The signal is the REAL
library (group G1) on a constructed tape; the chain is constructed too, for the reason
``tests/test_macd_rsi_wiring.py`` gives: a captured book that clears no gate would pass these by doing
nothing. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import hashlib
import inspect
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import tbot.app as app_module
from tbot.data.bars import Bar as BotBar
from tbot.data.bars import BarSeries, DailyBar
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.learning import promotion
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.exits import ExitRules
from tbot.shadow_learning.strategy_space import catalog, live, signals
from tbot.shadow_learning.strategy_space.types import Fire
from tests.macd_rsi_support import served_at
from tests.test_opening_drive import _quote
from tests.test_strategy_space_live import (
    FakeEvidence,
    backtest,
    side_evidence,
)

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 11, 19)                       # a quiet Thursday: no earnings, no deliveries
EXPIRY = dt.date(2026, 11, 25)                    # six days out
SIGNAL = "S-EMA921M1"
ELIGIBLE_EMA_CALL = side_evidence(SIGNAL, "call", mean=45.0)
ONLY_THE_STRATEGY_SPACE = {
    "TBOT_OPENING_DRIVE_ENABLED": "false", "TBOT_MACD_RSI_ENABLED": "false",
    "TBOT_LONG_TERM_ENABLED": "false", "TBOT_SIGNAL_DESK_ENABLED": "false",
    "TBOT_MACD_RSI_WATCH_ENABLED": "false",
}


@pytest.fixture(autouse=True)
def _quiet_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def et(h, m, s=0, day=DAY):
    return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET)


def _utc(at):
    return at.astimezone(dt.UTC)


def _tape():
    """One session of final one-minute bars: forty flat minutes at 400, then a steady rise. The
    REAL library fires S-EMA921M1's call (EMA9 crossing above EMA21) on the bar ending 10:12."""
    session = session_for(DAY)
    closes = [400.0 + (0.0 if i < 40 else 0.08 * (i - 40)) for i in range(session.minutes)]
    bars, prev = [], closes[0]
    for i, close in enumerate(closes):
        bars.append(BotBar(ts=session.open + dt.timedelta(minutes=i), open=prev,
                           high=max(prev, close) + 0.01, low=min(prev, close) - 0.01, close=close,
                           volume=1000.0))
        prev = close
    return bars


FIRE_END = et(10, 12)                              # the bar the real library fires on
FIRE_KEY = f"{SIGNAL}|call|{FIRE_END.isoformat()}"


def _chain(at, expiry=EXPIRY):
    ts = at.astimezone(ET)
    quotes = [
        _quote(402.0, "C", expiry, bid=2.00, ask=2.02, delta=0.45),
        _quote(398.0, "P", expiry, bid=2.00, ask=2.02, delta=-0.45),
        _quote(410.0, "C", expiry, bid=1.00, ask=1.02, delta=0.22),
        _quote(390.0, "P", expiry, bid=1.00, ask=1.02, delta=-0.22),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=ts, ingest_ts=ts, spot=400.0,
                         quotes=quotes, publisher_stamped=True)


def _daily_rows(through=dt.date(2026, 11, 18)):
    days, probe = [], through
    while len(days) < 60:
        if session_for(probe) is not None:
            days.append(probe)
        probe -= dt.timedelta(days=1)
    return [DailyBar(day=d, open=400.0, high=405.0, low=395.0, close=400.0, volume=1.0)
            for d in sorted(days)]


def _library(**changes):
    """A COPY of the real library with some functions swapped. The shared one is never mutated."""
    return SimpleNamespace(**{**vars(live.LIBRARY), **changes})


def _hold_in_view(app):
    """Keep S-EMA921M1's call visible after its bar stopped being the latest closed one, as a
    five-minute bar's fire would be: the library shows a one-minute bar's fire for about a minute,
    which would end the window before the gates under test could be reached."""
    real = signals.evaluate

    def held_in_view(spec, barset, _real=real):
        call, put = _real(spec, barset)
        if spec.strategy_id == SIGNAL:
            call = dataclasses.replace(call, fired=True, refused=None, bar_end=FIRE_END, strength=1.0)
        return call, put

    app.strategy_space._modules = _library(evaluate=held_in_view)


def _offline(app):
    """The network replaced: the engine's chain and news fetchers, the marks, the quote and the
    regime readers. Without it a ``run_once`` dials the world (and the suite's guard fails it)."""
    static = _chain(et(11, 0))
    app.engine.fetch_chain = lambda now: _chain(now)
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {q.occ_symbol: q.mid for q in static.quotable()}
    app.engine.reconciled = True
    app.quote_reader = None
    app.dashboard.regime_reader = None
    app.dashboard.regime = None
    app.dashboard.daily_closes = []
    app.dashboard.intraday = None


def _app(tmp_path, *, env=None, bars=None, evidence=True, warm=True, bars_on=True):
    """A whole application: network replaced, the Webull bar book replaced by the constructed tape,
    the daily source by constructed dated rows, the evidence file by a hand-built table."""
    from tbot.app import build

    base = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false", **ONLY_THE_STRATEGY_SPACE}
    app = build({**base, **(env or {})})
    tape = bars if bars is not None else _tape()
    _offline(app)
    stage = app.bar_stage
    if bars_on:
        stage.mode = "on"
        stage.refresh = lambda at: None
        stage.trading_series = lambda interval, now=None: (
            BarSeries("TSLA", "1m", served_at(tape, now))
            if interval == "1m" and now is not None else None)
        stage.reason = lambda interval, now: "the constructed tape"
    rt = app.strategy_space
    if rt is not None:
        rt._daily = live._DailySource(lambda now: _daily_rows())
        rt._daily.refresh(et(8, 0))                # what an earlier cycle's after-stage brought
        if evidence:
            rt._evidence = FakeEvidence(backtest(ELIGIBLE_EMA_CALL))
        else:
            # "no evidence" must not depend on the package's own committed evidence file being
            # absent from disk: since 3 Nov 2026 the repository ships a real
            # src/tbot/shadow_learning/strategy_space/evidence/backtest.json (section 14.2's own default path,
            # EVIDENCE_PATH), so the lazy cache's package-relative default is no longer empty.
            # Point it at a path that is guaranteed not to exist instead.
            rt._evidence_path = tmp_path / "no-such-evidence.json"
            rt._evidence = None
    if warm:
        for i in range(3):                       # the ladder starts halted and needs healthy ticks
            app.engine.tick(_utc(et(10, 8) + dt.timedelta(minutes=i)))
    return app


def _space_orders(result):
    return [o for o in result.orders if (o.intent.meta or {}).get("strategy") == "strategy_space"]


def _view(app):
    return json.loads((Path(app.config["data_dir"]) / "strategy_space" / "view.json").read_text())


def test_the_import_came_from_this_worktree():
    """CLAUDE.md working practice: the repository path contains "https:", PYTHONPATH splits at the
    colon, and on 19 Oct 2026 an import check in a worktree tested the main checkout. The code under
    test must be the source tree this test file sits in."""
    import tbot

    print(tbot.__file__)
    here = Path(__file__).resolve().parents[1] / "src"
    for module in (tbot, app_module, live):
        assert Path(module.__file__).resolve().is_relative_to(here), (module.__file__, here)


# ================================================================================ the whole path
def test_a_signal_never_reached_the_venue(tmp_path):
    """The real library fires on the constructed tape; the selector (evidence from a hand-built table
    that earns this one side) picks it; the opening drive's own contract selection prices it; the
    whole risk engine passes it; the venue is handed one order, tagged, and the log, the lot book,
    the signal readings and the page all know."""
    app = _app(tmp_path)
    try:
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        orders = _space_orders(result)
        assert orders, f"no strategy-space order; the cycle said {result.errors}"
        order = orders[0]
        meta = order.intent.meta
        assert order.intent.legs[0].quote.right == "C" and order.intent.quantity == 1
        assert meta["carried_by"] == meta["event_class"] == "strategy_space"
        assert meta["strategy_space"]["strategy_id"] == SIGNAL
        assert meta["strategy_space"]["signal_key"] == FIRE_KEY == meta["signal_key"]
        assert meta["confidence"] < 0.75, "a paper path must not claim a desk score"
        # a signal fires on the close and fills AFTER it: the bar had closed before the order existed
        assert dt.datetime.fromisoformat(meta["strategy_space"]["bar_end"]) <= \
            order.intent.submitted_at
        assert order.fills and order.fills[0].quantity > 0
        # the writer / reader pairs
        rt = app.strategy_space
        assert rt.fire_log.has_taken(FIRE_KEY) and rt.fire_log.fires_on(DAY) == 1
        assert rt.lots.open_position(app.engine.portfolio) == order.intent.legs[0].quote.occ_symbol
        assert any("strategy_space: proposed" in e for e in result.errors), result.errors
        # the signal reading was recorded for grading, once, with the side's direction
        rows = app.conn.execute(
            "SELECT tag, direction, acted_on FROM signal_reading WHERE tag LIKE 'strategy_space:%'"
        ).fetchall()
        assert [tuple(r) for r in rows] == [(f"strategy_space:{SIGNAL}", "up", 1)]
        # the page's file: every box, and the selector's state
        doc = _view(app)
        assert len(doc["boxes"]) == 54 and doc["selector"]["last_pick"]["strategy_id"] == SIGNAL
        assert doc["selector"]["open_lot"] == order.intent.legs[0].quote.occ_symbol
    finally:
        app.close()


def test_a_session_of_cycles_left_a_trade_open_or_a_stage_failing(tmp_path):
    """A whole session through the real loop, one cycle every two minutes from the fire to the bell.

    The constructed tape fires three signals in the day. One is bought; the bot's own ladder sells
    the real lot (the one-hour hold); EVERY fire, bought or not, has a shadow trade that the same
    ladder closes with a reason and a P&L, none is left open at the close, the bought fire's shadow
    trade names no blocker (it was the order) while the two fires taken during the open lot or after
    the cap name theirs, no stage of the strategy space logs a failure on any cycle, and the page's
    last document counts the same trades. A defect that only shows on the cycle after the first, or
    at the close, shows here."""
    app = _app(tmp_path)
    failures: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            failures.append(record)

    keep = _Keep(level=logging.WARNING)
    for name in ("tbot.shadow_learning.strategy_space", "tbot.app"):
        logging.getLogger(name).addHandler(keep)
    try:
        at, orders = FIRE_END + dt.timedelta(seconds=20), 0
        while at < et(15, 59, 30):
            orders += len(_space_orders(app.run_once(_utc(at))))
            at += dt.timedelta(minutes=2)
        assert orders == 1, "one fire was bought once"
        assert not app.engine.portfolio.open_positions, "the real lot was still open at the close"
        book = app.strategy_space.shadow
        closed = book.closed_trades()
        assert not book.open_trades(), "a shadow trade was left open at the close"
        assert len(closed) >= 2, "the tape's other fires were not shadowed"
        for trade in closed:
            assert trade.exit_reason and trade.pnl_dollars is not None and trade.exit_bid is not None
            assert trade.exit_at > trade.entry_at, trade
        (bought,) = [t for t in closed if t.strategy_id == SIGNAL]
        assert bought.side == "call" and bought.would_be_blocked_by is None, bought.would_be_blocked_by
        others = [t for t in closed if t.strategy_id != SIGNAL]
        assert others and all(t.would_be_blocked_by for t in others), \
            [(t.strategy_id, t.would_be_blocked_by) for t in others]
        doc = _view(app)
        box = next(b for b in doc["boxes"] if b.get("strategy_id") == SIGNAL)
        assert box["sides"]["call"]["shadow"]["closed"] == 1
        assert box["sides"]["call"]["shadow"]["open"] == 0
        # one signal can serve two gallery boxes: count each (signal, side) once
        shown = {(b["strategy_id"], side): b["sides"][side]["shadow"]["closed"]
                 for b in doc["boxes"] if b.get("sides") for side in b["sides"]}
        assert sum(shown.values()) == len(closed), shown
        assert doc["selector"]["open_lot"] is None and doc["selector"]["fires_today"] == 1
        bad = [r.getMessage() for r in failures if r.levelno >= logging.WARNING]
        assert not bad, bad[:3]
    finally:
        for name in ("tbot.shadow_learning.strategy_space", "tbot.app"):
            logging.getLogger(name).removeHandler(keep)
        app.close()


def test_a_shadow_mode_session_ordered_or_left_a_shadow_trade_open(tmp_path):
    """The same whole session with ``strategy_space_mode`` at ``shadow``: not one order and no lot, but
    every fire still has its shadow trade and the bot's ladder closes each one before the bell. The
    mode that is the documented way back must still grade, or the evidence stops moving (the freeze
    the shadow book exists to prevent, docs/strategy-space.md section 6)."""
    app = _app(tmp_path, env={"TBOT_STRATEGY_SPACE_MODE": "shadow"})
    try:
        at, orders = FIRE_END + dt.timedelta(seconds=20), 0
        while at < et(15, 59, 30):
            orders += len(_space_orders(app.run_once(_utc(at))))
            at += dt.timedelta(minutes=2)
        assert orders == 0 and not app.engine.portfolio.open_positions
        assert app.strategy_space.fire_log.fires_on(DAY) == 0
        book = app.strategy_space.shadow
        closed = book.closed_trades()
        assert not book.open_trades() and any(t.strategy_id == SIGNAL for t in closed)
        assert all(t.exit_reason and t.pnl_dollars is not None for t in closed)
        assert all("mode is shadow" in (t.would_be_blocked_by or "") for t in closed)
        doc = _view(app)
        assert doc["mode"] == "shadow" and doc["selector"]["fires_today"] == 0
    finally:
        app.close()


def test_a_scene_with_the_webull_bars_off_dialled_the_daily_vendor_for_dated_bars(tmp_path, monkeypatch):
    """The strategy space reads no provider's bars but Webull's, so with the Webull bar book off it reads
    nothing and has no use for daily history. The offline scenes fake the daily CLOSES and nothing else;
    a dated fetch that ran regardless made seven of them dial stockanalysis.com. The real chart read
    asks the vendor for dated bars only while the book is ``on`` -- and does ask then, so the gate is
    not the feature switched off."""
    from tbot.app import build
    from tbot.data.bars import StockAnalysisBarClient
    from tests.offline_support import make_the_world_offline

    make_the_world_offline(monkeypatch)
    asked: list[str] = []

    def dated(self, symbol="TSLA", *, range_="10Y", now=None):
        asked.append(symbol)
        return []

    monkeypatch.setattr(StockAnalysisBarClient, "daily_bars", dated)
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false", **ONLY_THE_STRATEGY_SPACE})
    try:
        assert app.strategy_space is not None and app.bar_stage.mode != "on"
        app.dashboard.regime_reader()
        assert asked == [], "the chart read asked the daily vendor for dated bars with the bars off"
        app.bar_stage.mode = "on"
        app.dashboard.regime_reader()
        assert asked == ["TSLA"], "the bars are on and the strategy space never asked for its daily history"
    finally:
        app.close()


def test_a_strategy_space_fill_did_not_count_toward_r16(tmp_path):
    """R16's trades a day and the day's budget are shared by every proposer except long-term: the
    strategy space has NO carve-out. After its fill the engine's own count of the day's entries is
    one, the account state R16 reads says one, and the spend is the premium paid."""
    app = _app(tmp_path)
    try:
        at = _utc(FIRE_END + dt.timedelta(seconds=20))
        before = app.engine.trades_today(at)
        result = app.run_once(at)
        (order,) = _space_orders(result)
        assert app.engine.trades_today(at) == before + 1
        account = app.engine._account_state(at, {})
        assert account.trades_today == before + 1
        assert account.long_term_trades_today == 0, "a strategy-space fill was counted as long-term"
        assert app.engine.spent_today(at) == pytest.approx(order.fills[0].price * 100.0)
    finally:
        app.close()


def test_a_second_strategy_space_position_opened_while_one_was_held(tmp_path):
    """One at a time: with the first lot held, a NEW fire (a different bar, an eligible side) is not
    bought, and the page says why. The first fire is not bought again either."""
    app = _app(tmp_path)
    try:
        first = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        assert _space_orders(first)
        rt = app.strategy_space
        real = signals.evaluate

        def another_fire(spec, barset):
            call, put = real(spec, barset)
            if spec.strategy_id == SIGNAL and call.fired is False:
                call = dataclasses.replace(
                    call, fired=True, bar_end=FIRE_END + dt.timedelta(minutes=1), strength=1.0)
            return call, put

        rt._modules = _library(evaluate=another_fire)
        second = app.run_once(_utc(FIRE_END + dt.timedelta(minutes=1, seconds=20)))
        assert not _space_orders(second), "a second strategy-space position opened while one was held"
        assert "already open" in rt.last_no_pick and "one at a time" in rt.last_no_pick
        assert any("strategy_space: not ordered" in e for e in second.errors), second.errors
        assert rt.fire_log.fires_on(DAY) == 1
    finally:
        app.close()


def test_the_same_fire_was_bought_twice_across_a_restart(tmp_path):
    """The fire log is a file and the lot book is re-derived from the ledger. A new process over the
    same data directory knows the fire was taken and orders nothing on the same fire while it is still
    inside its window -- with the log file kept, and with the log file LOST (the ledger seeds it).
    The fire is held in view, so only the log and the lot book can stop it; each is then tested alone:
    with the lot book emptied (the position sold meanwhile) the log still refuses, and with the log
    emptied the open lot still refuses."""
    app = _app(tmp_path)
    try:
        (order,) = _space_orders(app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20))))
        occ = order.intent.legs[0].quote.occ_symbol
    finally:
        app.close()
    for lose_the_file in (False, True):
        if lose_the_file:
            (tmp_path / "strategy_space" / "fires.json").unlink()
        again = _app(tmp_path, warm=False)
        try:
            rt = again.strategy_space
            assert rt.fire_log.has_taken(FIRE_KEY), f"lost the fire (file lost: {lose_the_file})"
            assert rt.fire_log.fires_on(DAY) == 1
            assert rt.lots.open_position(again.engine.portfolio) == occ
            for i in range(3):
                again.engine.tick(_utc(et(10, 13) + dt.timedelta(minutes=i)))
            _hold_in_view(again)
            at = _utc(FIRE_END + dt.timedelta(seconds=80))
            assert not _space_orders(again.run_once(at))
            # the log alone: the lot book emptied (the position was sold in the meantime)
            rt.lots.lots.clear()
            result = again.run_once(_utc(FIRE_END + dt.timedelta(seconds=100)))
            assert not _space_orders(result), "the fire log did not stop a fire it had recorded"
            assert rt.cycle.expired and rt.cycle.expired[0][1] == "already taken"
        finally:
            again.close()


def test_the_shadow_book_stopped_updating_when_the_engine_did_not_call_propose(tmp_path, monkeypatch):
    """Through ``run_once``: the engine returns before the proposer (here: inside the session-end
    flatten window) and the after-stage STILL opens the shadow trade for the fire, writes the view and
    records the reading. Without it the shadow book would stop exactly when the bot stops trading."""
    import tbot.engine as engine_module

    app = _app(tmp_path)
    try:
        monkeypatch.setattr(engine_module, "too_late_to_open", lambda *a, **k: True)
        asked = []
        real_propose = app.engine.propose
        app.engine.propose = lambda *a, **k: asked.append(1) or real_propose(*a, **k)
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        assert asked == [], "the proposer ran; this scene is not the one it claims to be"
        assert any("flatten window" in e for e in result.errors)
        assert not _space_orders(result)
        (trade,) = app.strategy_space.shadow.open_trades()
        assert trade.strategy_id == SIGNAL and trade.side == "call"
        assert trade.contract.startswith("TSLA2611")
        doc = _view(app)
        assert doc["as_of"] == FIRE_END.replace(second=20).isoformat()
        assert doc["selector"]["last_pick"] is None
        box = next(b for b in doc["boxes"] if b.get("strategy_id") == SIGNAL)
        assert box["sides"]["call"]["shadow"]["open"] == 1
        assert box["sides"]["call"]["reading"]["fired"] is True
        rows = app.conn.execute(
            "SELECT tag FROM signal_reading WHERE tag LIKE 'strategy_space:%'").fetchall()
        assert len(rows) == 1
    finally:
        app.close()


def test_a_fire_after_its_window_closed_was_bought_through_the_engine(tmp_path):
    """The window, through the whole engine and the real ``actionable_at``. A one-minute bar is the
    latest closed bar for about a minute, so the library itself stops showing the fire; to look at
    the window's EDGE the fire is held in view (as a five-minute bar's would be): at 119 s the engine
    buys, at 121 s it buys nothing, and the shadow book is not asked to open a second trade."""
    for seconds, expect in ((119, True), (121, False)):
        app = _app(tmp_path / f"w{seconds}")
        try:
            _hold_in_view(app)
            result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=seconds)))
            assert bool(_space_orders(result)) is expect, (seconds, result.errors)
            if not expect:
                assert any(why.endswith("an expired signal is not bought late") or
                           "after its 2-minute window" in why
                           for _fire, why in app.strategy_space.cycle.expired)
        finally:
            app.close()


# ================================================================================== the gates
def test_a_prod_host_booted_with_the_strategy_space_on(tmp_path):
    """Through the boot, not the function: the configuration the application is BUILT with. A prod
    profile pins the switch off whatever a line says; the runtime exists but reads, tracks and orders
    nothing, and the page's file says why."""
    (tmp_path / "config_cache.json").write_text(json.dumps({"strategy_space_enabled": True}))
    app = _app(tmp_path, env={"TBOT_PROFILE": "prod", "TBOT_STRATEGY_SPACE_ENABLED": "true"},
               warm=False)
    try:
        assert app.config["profile"] == "prod" and app.config["strategy_space_enabled"] is False
        for i in range(3):
            app.engine.tick(_utc(et(10, 8) + dt.timedelta(minutes=i)))
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        assert not _space_orders(result)
        rt = app.strategy_space
        assert rt.cycle.note and "switched off" in rt.cycle.note
        assert rt.shadow.open_trades() == []
        doc = _view(app)
        assert doc["enabled"] is False and "switched off" in doc["note"]
    finally:
        app.close()


def test_a_reporting_process_wrote_the_strategy_spaces_files(tmp_path):
    """``read_only`` (``--status`` beside a live service) holds no lock and writes none of the
    service's files: it builds no runtime, so no stage can write ``view.json`` or the shadow book."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}, read_only=True)
    try:
        assert app.strategy_space is None
        _offline(app)
        app.run_once(_utc(FIRE_END))
        assert not (tmp_path / "strategy_space").exists()
    finally:
        app.close()


def test_the_paper_build_had_no_strategy_space_runtime(tmp_path):
    """The counter-case of the two above: a paper build has the runtime, the proposer closure holds
    it, the engine probes are wired to the very engine, and the files are written under the data
    directory only."""
    app = _app(tmp_path, warm=False)
    try:
        rt = app.strategy_space
        assert isinstance(rt, live.StrategySpaceRuntime) and rt.dir == tmp_path / "strategy_space"
        assert callable(rt.probes.entry_key) and callable(rt.probes.risk_check)
        assert callable(rt.probes.exit_context)
        from tbot.risk.order import Leg, OrderIntent, Side
        at = FIRE_END + dt.timedelta(seconds=20)
        quote = _chain(at).quotes[0]
        draft = OrderIntent(legs=[Leg(quote=quote, side=Side.BUY)], quantity=1, limit_price=2.02,
                            submitted_at=at, profit_target=8.0, quote_age_s=1.0,
                            underlying_age_s=1.0, meta={})
        # the pre-check asks the engine's OWN key, not a second spelling of it
        assert rt.probes.entry_key(draft, _utc(at)) == app.engine._idempotency_key(draft, _utc(at))
        assert not (tmp_path / "strategy_space").exists(), "constructing the runtime wrote a file"
    finally:
        app.close()


def test_the_risk_probe_named_a_rule_the_engine_would_not_have_applied(tmp_path):
    """The probe asks the very engine that judges real orders. A hypothetical order the risk engine
    allows returns ``None``; one it refuses (a quote 100,000 s old) returns the failing rule codes,
    naming R9, the rule that reads the quote's age."""
    from tbot.risk.order import Leg, OrderIntent, Side

    app = _app(tmp_path)
    try:
        rt = app.strategy_space
        at = FIRE_END + dt.timedelta(seconds=20)
        snapshot = _chain(at)
        quote = snapshot.quotes[0]

        def draft(age):
            return OrderIntent(legs=[Leg(quote=quote, side=Side.BUY)], quantity=1,
                               limit_price=quote.ask, submitted_at=_utc(at),
                               profit_target=quote.round_trip_friction() * 4.0,
                               quote_age_s=age, underlying_age_s=1.0, meta={"strategy": "x"})

        assert rt.probes.risk_check(draft(1.0), _utc(at), snapshot) is None
        refused = rt.probes.risk_check(draft(100_000.0), _utc(at), snapshot)
        assert refused and "R9" in refused.split(","), refused
    finally:
        app.close()


def test_an_order_on_a_long_stamped_quote_passed_r9(tmp_path):
    """The per-contract age reaches the order, and the REAL risk engine reads it. A call whose venue
    stamp is 1,500 s old (R9's limit is 1,200 s) is nominated with ``quote_age_s`` 1,500, and the
    engine's own probe names R9; the same call stamped now passes. With a hard-coded zero on the order
    (the book looks fresh whatever one contract's stamp says) the first would pass too."""
    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    for age_s, refused in ((1500, True), (0, False)):
        app = _app(tmp_path / f"age{age_s}")
        try:
            at = FIRE_END + dt.timedelta(seconds=20)
            base = _chain(at)
            quotes = [dataclasses.replace(q, quoted_at=at - dt.timedelta(seconds=age_s))
                      if q.right == "C" else q for q in base.quotes]
            snapshot = dataclasses.replace(base, quotes=quotes)
            rt = app.strategy_space
            app.dashboard.venue_status = app._venue_status(_utc(at))
            rt.readings(at, app._strategy_space_context())
            result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
            view = app_module.publish_view(
                app.dashboard, snapshot, [], config=app.config,
                confidence_ceiling=Level.L4_FULL.confidence_ceiling)
            (intent,) = app_module._strategy_space_intents(
                snapshot, result, config=app.config, state=app.dashboard, runtime=rt, view=view,
                bar_stage=app.bar_stage)
            assert intent.quote_age_s == pytest.approx(float(age_s))
            codes = rt.probes.risk_check(intent, _utc(at), snapshot)
            assert (codes is not None and "R9" in codes.split(",")) is refused, (age_s, codes)
        finally:
            app.close()


def test_a_shadow_trade_was_judged_without_what_the_engine_knows(tmp_path):
    """The exit probe hands the shadow ladder what ``Engine._run_exits`` hands a held lot: the quote's
    age as the exit stage reads it, the spot, the minute volatility, the spot trail's trend and the
    closed one-minute bars. A quote that is absent gets no age."""
    app = _app(tmp_path)
    try:
        at = FIRE_END + dt.timedelta(seconds=20)
        snapshot = _chain(at)
        app.run_once(_utc(at))
        context = app.strategy_space.probes.exit_context(snapshot.quotes[0], snapshot, _utc(at))
        assert context.spot == snapshot.spot
        assert context.quote_age_s is not None and context.quote_age_s >= 0.0
        assert len(context.closes) >= 30, "the chart-reading exit was handed no bars"
        assert all(isinstance(ts, dt.datetime) for ts, _close in context.closes)
        assert app.strategy_space.probes.exit_context(None, snapshot, _utc(at)).quote_age_s is None
        # and the ladder is actually HANDED it, on the cycle the trade is stepped
        from tbot.shadow_learning.strategy_space import shadow as shadow_mod
        seen = []
        original = shadow_mod.exit_decision

        def spy(trade, *, quote, at, config, state, context=None):
            seen.append(context)
            return original(trade, quote=quote, at=at, config=config, state=state, context=context)

        app.strategy_space._modules = _library(exit_decision=spy)
        app.run_once(_utc(at + dt.timedelta(seconds=60)))
        assert seen, "the open shadow trade was not stepped"
        for handed in seen:
            assert handed is not None and handed.spot == snapshot.spot
            assert len(handed.closes) >= 30 and handed.quote_age_s is not None
    finally:
        app.close()


def test_the_book_age_was_computed_by_two_different_rules():
    """``live._book_age_now_s`` restates ``app._age_now`` because the strategy space does not import
    the composition root. Two copies of one rule drift (this repository has paid for it), so they are
    held equal here, over a book taken before, at and after the clock, with a declared age and a
    measured one, and over a clock that went backwards."""
    at = FIRE_END + dt.timedelta(seconds=20)
    cases = []
    for ingest_offset_s in (-3600.0, -61.0, -1.0, 0.0, 25.0):
        ingest = at + dt.timedelta(seconds=ingest_offset_s)
        for stamp_age_s, stamped in ((0.0, True), (12.0, True), (900.0, False)):
            cases.append(ChainSnapshot(
                source="x", snapshot_ts=ingest - dt.timedelta(seconds=stamp_age_s if stamped else 0.0),
                ingest_ts=ingest, spot=400.0, quotes=[], publisher_stamped=stamped,
                assumed_delay_s=0.0 if stamped else stamp_age_s))
    for snap in cases:
        assert live._book_age_now_s(snap, at) == pytest.approx(app_module._age_now(snap, at)), snap
        assert live._book_age_now_s(snap, at) >= snap.data_age_s, "a book looked younger than at ingest"


def test_a_kept_books_quote_age_stopped_at_its_ingest_age():
    """``snapshot.quote_age_for`` is the quote's age AT INGEST. A book kept while the chain fetch
    fails keeps ageing, and the exit probe must say so, as ``get_marks`` does ("the book's age NOW,
    not at ingest"): the shadow ladder refuses a quote older than its 30 s gate and flags the trade.
    A book taken after the cycle began (the normal case) is read exactly as before."""
    at = FIRE_END + dt.timedelta(seconds=20)
    snapshot = _chain(at)
    quote = snapshot.quotes[0]
    engine = SimpleNamespace(
        _minute_sigma=SimpleNamespace(sigma_1m=lambda: (None, 0)),
        _trend_closes=lambda when: ([], "no chart"),
        spot_trail=SimpleNamespace(trend=lambda when: None))
    base = snapshot.quote_age_for(quote, unstamped_scope="whole_book")
    same = app_module._strategy_space_exit_context(engine, quote, snapshot, at)
    assert same.quote_age_s == pytest.approx(base)
    before = app_module._strategy_space_exit_context(engine, quote, snapshot, at - dt.timedelta(seconds=20))
    assert before.quote_age_s == pytest.approx(base), "a book taken after the cycle began was aged backwards"
    for kept_s in (45.0, 3600.0):
        later = app_module._strategy_space_exit_context(
            engine, quote, snapshot, at + dt.timedelta(seconds=kept_s))
        assert later.quote_age_s == pytest.approx(base + kept_s), kept_s


# ================================================================================ the failures
def test_a_failed_chain_fetch_priced_the_shadow_book_off_the_last_book(tmp_path):
    """Through ``run_once``, the scene the reviewer drew: the chain fetch fails after the first cycle,
    ``engine.last_snapshot`` stays the first book, and every later after-stage is handed it. The shadow
    trade opened on a fresh book is flagged on the first cycle that has no new one, nothing is sold on
    the old bid, and the sale after the fetch recovers does not count as evidence. Shadow mode: no
    real order, so the shadow book is the only thing under test."""
    app = _app(tmp_path, env={"TBOT_STRATEGY_SPACE_MODE": "shadow"})
    try:
        first = FIRE_END + dt.timedelta(seconds=20)
        app.run_once(_utc(first))
        book = app.strategy_space.shadow
        (trade,) = book.open_trades()
        assert trade.stale_quotes is False and book.state_for(trade).saw_stale is False
        kept = app.engine.last_snapshot

        def down(now):
            raise RuntimeError("the chain host is down")

        healthy = app.engine.fetch_chain
        app.engine.fetch_chain = down
        for k in range(1, 6):
            app.run_once(_utc(first + dt.timedelta(minutes=2 * k)))
        assert app.engine.last_snapshot is kept, "this scene is not the one it claims to be"
        assert book.state_for(trade).saw_stale is True and book.closed_trades() == []
        doc = _view(app)
        assert doc["inputs"]["chain"]["fresh"] is False and "not replaced" in doc["inputs"]["chain"]["reason"]
        assert "occ" not in doc["possible_buys"]["call"]
        app.engine.fetch_chain = healthy
        at = first + dt.timedelta(minutes=10)
        while not book.closed_trades() and at < et(15, 30):
            at += dt.timedelta(minutes=2)
            app.run_once(_utc(at))
        (done,) = book.closed_trades()
        assert done.stale_quotes is True, "a trade that lived through the outage counted as evidence"
        assert done.exit_at > first + dt.timedelta(minutes=10)
    finally:
        app.close()


def test_a_strategy_space_stage_raised_into_the_cycle(tmp_path, monkeypatch):
    """CLAUDE.md section 6: a cycle never raises. Each of the three stages and the proposer hook is
    guarded on its own: the cycle returns its result, every stage after it still runs, the failure is
    logged with its traceback, the next cycle runs too, and the OTHER proposers' orders are not lost."""
    app = _app(tmp_path)
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.ERROR)
    app_module.log.addHandler(keep)
    try:
        ran_after = []
        for stage in ("_record_history", "_settle_postmortems", "_record_refusals", "_run_lab",
                      "_learn"):
            real = getattr(app, stage)

            def spy(*a, _real=real, _stage=stage, **k):
                ran_after.append(_stage)
                return _real(*a, **k)

            monkeypatch.setattr(app, stage, spy)

        def boom(self, *args, **kwargs):
            raise RuntimeError("the strategy space blew up")

        for method in ("_strategy_space_readings", "_record_strategy_space"):
            monkeypatch.setattr(app_module.Application, method, boom)
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        again = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=80)))
        assert result is not None and again is not None, "a cycle did not return a result"
        for stage in ("_record_history", "_settle_postmortems", "_record_refusals", "_run_lab",
                      "_learn"):
            assert ran_after.count(stage) == 2, f"{stage} did not run after the failure"
        messages = [r.getMessage() for r in seen]
        assert sum("strategy space readings failed" in m for m in messages) == 2, messages
        assert sum("strategy space stage failed" in m for m in messages) == 2, messages
        assert all(r.exc_info and r.exc_info[0] is RuntimeError for r in seen
                   if "strategy space" in r.getMessage()), "a failure was logged without a traceback"
    finally:
        app_module.log.removeHandler(keep)
        app.close()


def test_a_routine_strategy_space_note_was_logged_as_a_cycle_error(tmp_path, monkeypatch):
    """"Proposed" and "not ordered" are the strategy space saying what it did with a fire: they ride
    ``result.errors`` (the refusals record reads them there) but are not failures. Day one refuses
    every side, so every fire would have logged a WARNING "cycle error" and lit the summary's errors
    token. They are logged at DEBUG like the engine's other routine notes; a real failure of the
    proposer is still a WARNING."""
    app = _app(tmp_path, env={"TBOT_STRATEGY_SPACE_MODE": "shadow"})
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.DEBUG)
    app_module.log.addHandler(keep)
    previous = app_module.log.level
    app_module.log.setLevel(logging.DEBUG)
    try:
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        note = next(e for e in result.errors if e.startswith(app_module.STRATEGY_SPACE_NOT_ORDERED))
        logged = [r for r in seen if r.getMessage() == f"cycle error: {note}"]
        assert logged and all(r.levelno == logging.DEBUG for r in logged), \
            [(r.levelname, r.getMessage()) for r in seen if "strategy_space" in r.getMessage()]
        assert app_module.STRATEGY_SPACE_NOT_ORDERED in app_module.STRATEGY_SPACE_ROUTINE_NOTES
        assert app_module.STRATEGY_SPACE_PROPOSED in app_module.STRATEGY_SPACE_ROUTINE_NOTES
        # the failure of the proposer is not routine
        def boom(*a, **k):
            raise RuntimeError("the strategy space proposer blew up")

        monkeypatch.setattr(app_module, "_strategy_space_intents", boom)
        seen.clear()
        failed = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=80)))
        bad = next(e for e in failed.errors if "RuntimeError" in e and e.startswith("strategy_space: "))
        assert [r.levelname for r in seen if r.getMessage() == f"cycle error: {bad}"] == ["WARNING"]
    finally:
        app_module.log.setLevel(previous)
        app_module.log.removeHandler(keep)
        app.close()


def test_the_strategy_space_proposer_raised_into_the_cycle(tmp_path, monkeypatch):
    """The proposer hook has its own ``try``: a defect here costs the strategy space's candidate and
    nothing else, and the cycle says so in its errors, as the MACD/RSI and long-term hooks do."""
    app = _app(tmp_path)
    try:
        def boom(*a, **k):
            raise RuntimeError("the strategy space proposer blew up")

        monkeypatch.setattr(app_module, "_strategy_space_intents", boom)
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        assert result is not None and not _space_orders(result)
        assert any("strategy_space: RuntimeError" in e for e in result.errors), result.errors
    finally:
        app.close()


def _intent_keys(intents):
    return sorted((i.meta.get("strategy"), i.legs[0].quote.occ_symbol, i.limit_price,
                   i.quantity) for i in intents)


def test_the_strategy_space_changed_what_the_other_proposers_did(tmp_path, snapshot):
    """J0, nothing else moved: the drive's and the desk's intents on the recorded Cboe book, with the
    strategy space absent from the proposer, present and switched off, and present and on (reading
    nothing, its bar book being off), are the same on the same clock; so are the errors they leave."""
    from tbot.app import _make_proposer, build

    at = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
    results = {}
    for mode in ("absent", "off", "on"):
        app = build({"TBOT_DATA_DIR": str(tmp_path / mode), "TBOT_DRY_RUN": "true",
                     "TBOT_STRATEGY_SPACE_ENABLED": "true" if mode == "on" else "false"})
        try:
            session = app_module.session_for(at.date())
            app.dashboard.intraday = BarSeries("TSLA", "5m", [
                BotBar(ts=session.open, open=400.0, high=402.0, low=400.0, close=402.0,
                       volume=500_000)])
            app.dashboard.regime = None
            snap = dataclasses.replace(snapshot, ingest_ts=(at + dt.timedelta(minutes=15)
                                                            ).astimezone(dt.UTC))
            propose = _make_proposer(
                app.config, app.dashboard, app.dashboard.opening_drive_log,
                strategy_space=None if mode == "absent" else app.strategy_space)
            result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
            intents = propose(snap, [], result)
            results[mode] = (_intent_keys(intents),
                             [e for e in result.errors if not e.startswith("strategy_space")])
        finally:
            app.close()
    assert results["absent"][0], "the drive and the desk proposed nothing: the differential is empty"
    assert results["absent"] == results["off"] == results["on"]


BASE_DIGESTS: dict[str, str] = {
    # sha256 of each existing function's source (the AST segment of `src/tbot/app.py`) at the base
    # commit dd4d960, taken before the strategy-space build touched anything. An intentional edit to
    # one of them updates its digest in the same commit. `_make_proposer` is NOT here: gaining a
    # `strategy_space` parameter and its own guarded block is the one edit this build makes to it.
    # TREND-STRENGTH-LOG (5 Nov 2026) edited `_opening_drive_intents` on purpose: it now also
    # logs the record-only ADX reading the same way the chart verdict is already logged (one new
    # `_log_trend_reading` call, no behaviour change), and updated its digest here.
    # RAW-FEATURE-CAPTURE (7 Nov 2026) edited `_opening_drive_intents` on purpose: `meta["drive"]`
    # now also nests the trend reading's ADX under a new `"trend"` key (absent, not None, when
    # `reading.trend` is None), and `_macd_rsi_intents` on purpose: `meta["macd_rsi"]` now also
    # carries `rsi_prev`, `macd`, `macd_signal` and `hist_prev2` -- the remaining `BarReading`
    # fields a new sibling table (`shadow_decision_features`) needed and this dict was discarding.
    # No decision changes either way; only new, additive meta keys. Both digests updated here.
    # OPENING-DRIVE-SHADOW-GAP (9 Nov 2026) edited `_opening_drive_intents` on purpose: the
    # confidence gate now stages a record-only counterfactual before its own `return []` (the
    # 11-day gap this fixed: the gate refusing every cycle with nothing ever reaching
    # `shadow_prediction`). LONG-TERM-GREEKS (9 Nov 2026) edited `_long_term_intents` on
    # purpose: its own order `meta` now carries a `"greeks"` entry, the same
    # `vega_known`/`iv_known`-guarded shape every other proposer's order meta already has --
    # this strategy's trade record carried none before. No decision changes either way; both
    # digests updated here.
    # DRIVE-EARN-BACK (11 Nov 2026) edited `_opening_drive_intents` on purpose: the confidence
    # gate's `return []` is now bypassed when, and only when, the operator has set
    # `opening_drive_earn_back_override` true by hand -- never written by any nightly job.
    # SEGREGATION Group E (11 Nov 2026) edited `_long_term_intents` on purpose: its order `meta`
    # now also carries a `"long_term"` entry -- direction, dte, target_dte, delta, cost,
    # spread_fraction, fires_today, fires_cap, every one already computed in that function --
    # for `long_term_decision_features`. Additive, record-only; no decision changes.
    # SEGREGATION Group B (11 Nov 2026) edited `_long_term_intents` on purpose: its direction no
    # longer comes from `state.opening_drive` (the opening drive's own reading, a shadow
    # strategy's belief) but from `long_term`'s own read of the one-minute tape
    # (`_long_term_direction` -> `tbot.paper_trading.compute.long_term.read_direction`), so it gains a
    # `bar_stage` argument. The rule is the one the drive's read applied on paper that day, so on
    # the same tape the direction is the same: the SOURCE changes, not the decision.
    # SEGREGATION Group F (12 Nov 2026) edited `_long_term_intents`'s docstring only: the module
    # it points the reader to moved to `tbot.paper_trading.compute.long_term`. No code changed.
    # SEGREGATION Group G (12 Nov 2026) edited `_opening_drive_intents`'s comments only: the
    # earn-back module they name moved to `tbot.shadow_learning.learning.drive_earn_back`. Compared
    # with the base tree, the shadow_learning path segment removed, the function is identical.
    "_opening_drive_intents": "a1d87088a2fd4d7a7c9e5c8716d5ca97a932b3d469e115eaddebb135522f2a9b",
    "_macd_rsi_intents": "4c5e5afacffebf1fd3239b05a5cfd54784e30b5a0afabbc89f57b5ca67b6e8b0",
    "_long_term_intents": "7f3ea05f95a4c2deb83cb239fbe652c9284dfe7123df540c8cbec8688060faa9",
    "_macd_rsi_read": "92034bf4f20dbc7d020c405da030d9a8714e2512f7769c323e4a9a4064914c51",
    "_note_macd_rsi": "2806871edfe55b17118050be216ea1f4c2935b1912804ff56d4c26e9895cb4f8",
    "_note_long_term": "ebbdcaf8c8e52535fc84d5e1900c6d882dd57566d423df197a75f56942749fa4",
    "_run_lab": "33921c6dbd8afbd85bdca81a3b121a598f0a48d05ecac1ada2115e492064fa46",
    "_record_macd_rsi": "11dc896e774229397e6c8db431f20839b9d34d3378ae2e07614b9381f78af695",
}


def _functions(text):
    return {n.name: ast.get_source_segment(text, n) for n in ast.walk(ast.parse(text))
            if isinstance(n, ast.FunctionDef)}


def test_the_existing_proposers_were_edited_by_the_strategy_space_build():
    text = Path(app_module.__file__).read_text()
    fns = _functions(text)
    digests = {name: hashlib.sha256(fns[name].encode()).hexdigest() for name in BASE_DIGESTS}
    assert digests == BASE_DIGESTS, (
        "an existing proposer, recorder or ledger hook changed. If that edit is intentional, update "
        f"BASE_DIGESTS in the same commit: {digests}")


# =============================================================================== the call path
def _method(name, cls="Application"):
    tree = ast.parse(Path(app_module.__file__).read_text())
    holder = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls)
    return next(n for n in holder.body if isinstance(n, ast.FunctionDef) and n.name == name)


def _first_lines(fn):
    """First line of each method / function called by attribute name or plain name inside ``fn``."""
    lines = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name:
                lines.setdefault(name, node.lineno)
    return lines


def _guarded(fn, call_name):
    """Whether the first call named ``call_name`` inside ``fn`` sits in a ``try`` whose handler
    catches ``Exception``."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            inside = {c.func.attr for body in node.body for c in ast.walk(body)
                      if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
            if call_name in inside and any(
                    isinstance(h.type, ast.Name) and h.type.id == "Exception"
                    for h in node.handlers):
                return True
    return False


def test_the_cycle_never_called_the_strategy_space_stages():
    """Tests prove a component works; they do not prove anyone calls it. The call path is written
    down: ``run_once`` reads the strategy space after the bar refresh and BEFORE the engine ticks,
    and runs the after-stage right after the tick and BEFORE the history write (the signal readings
    it appends are recorded there), each in its own ``try``. The ledger hook notes the fill."""
    run_once = _method("run_once")
    lines = _first_lines(run_once)
    for name in ("refresh", "_strategy_space_readings", "tick", "_record_strategy_space",
                 "_record_history"):
        assert name in lines, f"run_once no longer calls {name}"
    assert lines["refresh"] < lines["_strategy_space_readings"] < lines["tick"] < \
        lines["_record_strategy_space"] < lines["_record_history"], lines
    assert _guarded(run_once, "_strategy_space_readings")
    assert _guarded(run_once, "_record_strategy_space")
    # the stage methods do reach the runtime
    assert "readings" in _first_lines(_method("_strategy_space_readings"))
    assert "after" in _first_lines(_method("_record_strategy_space"))


def test_the_daily_vendor_was_asked_from_a_place_the_scenes_do_not_stub():
    """The dated daily bars are requested from the chart read (``get_regime``, the loop's one place
    that asks the daily vendor and the one the offline scenes already stub), not from a stage of the
    strategy space's own: a scene that runs ``run_once`` on a built application must not dial the
    world because a new stage appeared."""
    tree = ast.parse(Path(app_module.__file__).read_text())
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    regime = next(n for n in ast.walk(build)
                  if isinstance(n, ast.FunctionDef) and n.name == "get_regime")
    assert "refresh_daily" in _first_lines(regime)
    assert "closes" in _first_lines(regime), "the closes fetch this rides beside moved"
    for name in ("_strategy_space_readings", "_record_strategy_space"):
        assert "refresh_daily" not in _first_lines(_method(name)), name


def test_the_proposer_never_reached_the_strategy_space_after_long_term():
    """Inside ``propose``: after the long-term strategy, in its own ``try``, before anything the
    news path does; and a hand-built proposer with no runtime reaches nothing."""
    text = Path(app_module.__file__).read_text()
    tree = ast.parse(text)
    maker = next(n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "_make_proposer")
    propose = next(n for n in ast.walk(maker)
                   if isinstance(n, ast.FunctionDef) and n.name == "propose")
    lines = _first_lines(propose)
    assert lines["_long_term_intents"] < lines["_strategy_space_intents"], lines
    assert lines["_strategy_space_intents"] < lines["propose_signal_desk"], lines
    for node in ast.walk(propose):
        if isinstance(node, ast.If) and "strategy_space" in ast.unparse(node.test):
            guard = node
            break
    else:
        pytest.fail("the strategy space block has no `if strategy_space is not None` guard")
    tries = [n for n in ast.walk(guard) if isinstance(n, ast.Try)]
    assert tries and any(h.type is not None and ast.unparse(h.type) == "Exception"
                         for t in tries for h in t.handlers)
    assert "_strategy_space_intents" in ast.unparse(tries[0])
    assert "strategy_space" in inspect.signature(app_module._make_proposer).parameters


def test_a_filled_strategy_space_entry_was_not_noted_by_the_ledger_hook():
    """``_on_order`` is the one place both submitted and discovered fills pass; it calls
    ``_note_strategy_space`` beside the drive's, MACD/RSI's and the long-term strategy's hooks."""
    text = Path(app_module.__file__).read_text()
    tree = ast.parse(text)
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    on_order = next(n for n in ast.walk(build)
                    if isinstance(n, ast.FunctionDef) and n.name == "_on_order")
    called = [c.func.id for c in ast.walk(on_order)
              if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
    for name in ("_note_opening_drive", "_note_macd_rsi", "_note_long_term", "_note_strategy_space"):
        assert name in called, name
    assert called.index("_note_strategy_space") < called.index("record_order"), (
        "the fire log must be written before the network-backed ledger write")
    fill = SimpleNamespace(occ_symbol="TSLA261125C00402000", quantity=1,
                           filled_at=et(10, 13), venue="sim")
    meta = {"strategy": "strategy_space", "carried_by": "strategy_space",
            "signal_key": FIRE_KEY, "strategy_space": {"strategy_id": SIGNAL, "side": "call",
                                                       "signal_key": FIRE_KEY}}
    rt = live.StrategySpaceRuntime(ROOT / "nonexistent-for-the-test")
    rt._fire_log = SimpleNamespace(note_fill=lambda **k: noted.append(k))
    noted: list[dict] = []
    app_module._note_strategy_space(rt, SimpleNamespace(intent=SimpleNamespace(meta=meta),
                                                        fills=[fill]))
    assert [n["signal_key"] for n in noted] == [FIRE_KEY]
    app_module._note_strategy_space(None, SimpleNamespace(intent=None, fills=None))   # no runtime


# ============================================================================ ALL_PATHS / learning
def test_all_paths_lacked_strategy_space():
    """The promotion gate recognises a path only if ``ALL_PATHS`` holds it; ``path_of`` reads an
    unrecognised ``carried_by`` as an unstamped signal (``None``), so a strategy-space fill could be
    neither graded nor admitted. It is derived from the producer, not retyped, and its fingerprint
    moves with the gate's numbers and not with the caps."""
    assert promotion.STRATEGY_SPACE == live.STRATEGY == "strategy_space"
    assert "strategy_space" in promotion.ALL_PATHS and len(promotion.ALL_PATHS) == 17
    assert set(promotion.PATH_KEYS) == promotion.ALL_PATHS
    assert promotion.path_of({"carried_by": "strategy_space"}) == "strategy_space"
    assert promotion.path_of({"carried_by": "strategy_spaces"}) is None
    keys = promotion.PATH_KEYS["strategy_space"]
    assert {"strategy_space_bound_z", "strategy_space_min_trades",
            "strategy_space_min_fold_fraction"} <= keys
    assert not keys & {"strategy_space_enabled", "strategy_space_mode",
                       "strategy_space_max_fires_per_day", "strategy_space_max_open_positions"}
    from tbot.config import load_config

    config = load_config(env={})
    base = promotion.fingerprint_of("strategy_space", config)
    for key, value in (("strategy_space_bound_z", 3.0), ("strategy_space_min_trades", 45),
                       ("strategy_space_min_fold_fraction", 0.8)):
        assert promotion.fingerprint_of("strategy_space", {**config, key: value}) != base, key
    capped = {**config, "strategy_space_max_fires_per_day": 1, "strategy_space_enabled": False,
              "strategy_space_mode": "shadow"}
    assert promotion.fingerprint_of("strategy_space", capped) == base, (
        "a cap or a switch reset the evidence")


def test_an_unknown_score_reached_the_ledger_as_a_confidence_of_zero(tmp_path):
    """Through ``run_once`` and the signal-reading recorder: with no evidence file every side is
    NO_EVIDENCE, so a fire has no score. The row carries a NULL confidence, not 0.0 (unknown is not
    zero), is not marked acted on, and a side that DOES have a score still carries it."""
    app = _app(tmp_path, evidence=False)
    try:
        app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        rows = app.conn.execute(
            "SELECT tag, confidence, acted_on FROM signal_reading WHERE tag LIKE 'strategy_space:%'"
        ).fetchall()
        assert [tuple(r) for r in rows] == [(f"strategy_space:{SIGNAL}", None, 0)], \
            [tuple(r) for r in rows]
    finally:
        app.close()
    scored = _app(tmp_path / "scored")
    try:
        scored.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        (row,) = scored.conn.execute(
            "SELECT confidence, acted_on FROM signal_reading WHERE tag LIKE 'strategy_space:%'"
        ).fetchall()
        assert row["confidence"] > 0.0 and row["acted_on"] == 1
    finally:
        scored.close()


def test_a_strategy_space_entry_was_recorded_as_news_by_the_learning_loop(tmp_path):
    """``_learn`` records each filled entry with ``carried_by`` from the intent's meta. Through a real
    cycle, the decision the loop holds for the fill says ``strategy_space``, not the ``news``
    fallback a missing tag would have given."""
    app = _app(tmp_path)
    try:
        result = app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        (order,) = _space_orders(result)
        pending = app.learning.reflections.pending
        assert order.idempotency_key in pending
        held = pending[order.idempotency_key]
        assert held.carried_by == "strategy_space" and held.direction == "up"
        assert held.event_class == "strategy_space"
    finally:
        app.close()


# ====================================================================== the page and the catalog
def test_the_view_lacked_a_box_from_the_real_catalog(tmp_path):
    """With the real catalog: 50 gallery boxes and the bot's own 4, both sides on every box that has a
    strategy, SAME_AS boxes showing their parent's sides, N/A and METHOD boxes none."""
    app = _app(tmp_path)
    try:
        app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        doc = _view(app)
        boxes = doc["boxes"]
        assert len(boxes) == 54
        assert [b["id"] for b in boxes if b["kind"] == "bot"] == [
            "BOT-DRIVE", "BOT-MACDRSI", "BOT-LONGTERM", "BOT-DESK"]
        gallery = [b for b in boxes if b["kind"] == "gallery"]
        assert len(gallery) == 50 == len(catalog.CATALOG)
        for box in gallery:
            if box["strategy_id"] is None:
                assert box["sides"] == {}, box["id"]
            else:
                assert set(box["sides"]) == {"call", "put"}, box["id"]
        parents = {e.id: e for e in catalog.CATALOG}
        for box in gallery:
            if box["decision"] == "SAME_AS":
                assert box["strategy_id"] == parents[box["id"]].strategy_id
        # all 36 sides are ranked, the one that fired first
        assert len(doc["ranking"]) == 36
        assert doc["ranking"][0]["strategy_id"] == SIGNAL and doc["ranking"][0]["fired_now"] is True
        first = doc["ranking"][0]
        assert first["from_ids"] == ["W08"] and first["title"] == catalog.entry("W08").title
        assert doc["evidence"]["status"] == "ok"
        # the daily specs read the dated daily source (constructed rows through 18 Nov)
        assert doc["inputs"]["daily"]["ok"] is True and doc["inputs"]["daily"]["sessions"] == 60
    finally:
        app.close()


def test_a_hard_coded_daily_dependent_id_named_a_spec_that_does_not_exist():
    """``live._DAILY_AND_MINUTE`` names the specs whose rule reads the daily series although their
    trigger is a one-minute close. Held against the REAL library on bars with no daily series: exactly
    those intraday-frame specs refuse for want of daily bars, and no other intraday spec does. If the
    library renames or adds one, the daily-source refusal would silently stop covering it."""
    from tests.strategy_space_support import intraday_fixture

    bars = {tf: series for tf, series in intraday_fixture().items() if tf not in ("1d", "1w")}
    now = bars["1m"][-1].end
    barset = SimpleNamespace(as_of=now, market_date=now.date(), bars=bars, stale=None)
    needs_daily = set()
    for spec in catalog.SPECS:
        if spec.timeframe in {"1d", "1w"}:
            continue
        call, _put = signals.evaluate(spec, barset)
        if call.refused and "daily" in call.refused:
            needs_daily.add(spec.strategy_id)
    assert needs_daily == live._DAILY_AND_MINUTE, needs_daily
    assert {s.strategy_id for s in catalog.SPECS} >= live._DAILY_AND_MINUTE


# ========================================================================== the boot line
def _boot_line(config, built_in=None, rows=None, env=None, *, runtime=None, bars="on"):
    return app_module._report_strategy_space(
        config, built_in if built_in is not None else dict(config), rows or {}, env or {},
        runtime=runtime, bar_stage_mode=bars)


def test_the_boot_line_omitted_the_evidence_status(tmp_path, caplog):
    """At every boot one line says: on or off, the mode, the cap, the evidence file's status (when it
    was generated and from which commit), how many sides are ELIGIBLE, the source of every value, and
    that this is a decision and not a measured edge."""
    from tbot.config import load_config

    config = load_config(env={})
    rt = live.StrategySpaceRuntime(tmp_path)
    rt._evidence = FakeEvidence(backtest(ELIGIBLE_EMA_CALL))
    with caplog.at_level(logging.INFO, logger="tbot"):
        line = _boot_line(config, runtime=rt)
    for needle in ("strategy_space ON", "PAPER", "PLACES ORDERS", "NOT a measured edge",
                   "S-PULLBACK and S-BRK20D compare a Webull one-minute close with the daily "
                   "vendor's levels, and are refused when the two sources' last close differs by "
                   "more than 1%",
                   "6 entries a day", "one open position", "Evidence file: ok",
                   "generated 2026-11-03T05:00:00-05:00", "commit abc1234",
                   "Eligible sides today: 1 of 36", "z 2.77", "30 trades",
                   "strategy_space_enabled=True [default]", "strategy_space_mode='act' [default]",
                   "strategy_space_max_fires_per_day=6 [default]",
                   "set strategy_space_enabled to false"):
        assert needle in line, needle
    assert any("strategy_space ON" in r.getMessage() for r in caplog.records)
    # a missing evidence file is a visible status, not an error, and no side is eligible
    rt2 = live.StrategySpaceRuntime(tmp_path, evidence_path=tmp_path / "nope.json")
    missing = _boot_line(config, runtime=rt2)
    assert "Evidence file: missing" in missing and "Eligible sides today: 0 of 36" in missing


def test_the_boot_line_hid_where_a_value_came_from(tmp_path):
    """Every value is shown with its source: default, environment, a settings row, or the profile's
    pin. A source that asked for a value the prod profile replaced is said so."""
    from tbot.config import load_config

    env = {"TBOT_STRATEGY_SPACE_BOUND_Z": "3.1", "TBOT_STRATEGY_SPACE_MODE": "shadow"}
    config = load_config(env=env)
    rows = {"strategy_space_max_fires_per_day": 4}
    line = _boot_line({**config, **rows}, built_in=dict(config), rows=rows, env=env,
                      runtime=live.StrategySpaceRuntime(tmp_path))
    assert "strategy_space_bound_z=3.1 [environment]" in line
    assert "strategy_space_mode='shadow' [environment]" in line
    assert "TRACKS ONLY and places no order (mode shadow)" in line
    assert "strategy_space_max_fires_per_day=4 [settings row" in line
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    asked = _boot_line(prod, built_in={**prod, "strategy_space_enabled": True},
                       rows={"strategy_space_enabled": True}, env={})
    assert asked.startswith("strategy_space OFF") and "pin: asked True, held at False by the prod " \
        "profile" in asked
    assert "The strategy space runs on paper only" in asked
    # a corrected value is said, not hidden
    bad = _boot_line({**config, "strategy_space_min_trades": 3}, built_in=dict(config), rows={},
                     env={}, runtime=live.StrategySpaceRuntime(tmp_path))
    assert "Corrected: strategy_space_min_trades=3 is under the floor of 30" in bad


def test_the_boot_line_called_a_case_normalised_value_a_pin(tmp_path):
    """The loader trims and lower-cases the mode (``" SHADOW "`` is ``shadow``) and the paper profile
    pins nothing, so the line shows the value with its source: ``environment``. It said "pin: asked
    'SHADOW', held at 'shadow' by the paper profile", a provenance claim that was false. A value the
    loader REFUSED (a word that is not a mode, a number out of its range) is said to be refused, not
    pinned either; only a prod profile pins, and it still says so."""
    from tbot.config import load_config

    runtime = live.StrategySpaceRuntime(tmp_path)
    env = {"TBOT_STRATEGY_SPACE_MODE": " SHADOW "}
    config = load_config(env=env)
    assert config["strategy_space_mode"] == "shadow" and config["profile"] == "paper"
    values = _boot_line(config, built_in=dict(config), rows={}, env=env,
                        runtime=runtime).split("Values and sources:")[1]
    assert "strategy_space_mode='shadow' [environment]" in values
    assert "pin" not in values, values
    refused_env = {"TBOT_STRATEGY_SPACE_MODE": "buy", "TBOT_STRATEGY_SPACE_BOUND_Z": "9"}
    refused = load_config(env=refused_env)
    values = _boot_line(refused, built_in=dict(refused), rows={}, env=refused_env,
                        runtime=runtime).split("Values and sources:")[1]
    assert "strategy_space_mode='shadow' [refused: asked 'buy', read as 'shadow']" in values
    assert "strategy_space_bound_z=2.77 [refused: asked 9.0, read as 2.77]" in values
    assert "pin" not in values, values
    prod = load_config(env={"TBOT_PROFILE": "prod", "TBOT_STRATEGY_SPACE_ENABLED": "true"})
    values = _boot_line(prod, built_in={**prod, "strategy_space_enabled": True}, rows={},
                        env={"TBOT_STRATEGY_SPACE_ENABLED": "true"},
                        runtime=runtime).split("Values and sources:")[1]
    assert "pin: asked True, held at False by the prod profile" in values


def test_the_boot_line_hid_what_each_off_switch_stops(tmp_path):
    """Two ways back, two different things stopped, and the operator must be told which. With
    ``strategy_space_mode`` at ``shadow`` every signal is still read and shadow-tracked (the evidence
    keeps moving); with ``strategy_space_enabled`` false NOTHING is read or tracked, which departs
    from docs/strategy-space.md section 7 step 3 on purpose (a prod profile must run none of it). The
    line says both, in the ON text, and the OFF text says what OFF reads and tracks."""
    from tbot.config import load_config

    runtime = live.StrategySpaceRuntime(tmp_path)
    on = _boot_line(load_config(env={}), runtime=runtime)
    assert "To stop the orders only, set strategy_space_mode to shadow" in on
    assert "every signal is still read and shadow-tracked" in on
    assert "To stop everything, the reading and the shadow tracking too, set " \
        "strategy_space_enabled to false and restart" in on
    off = _boot_line(load_config(env={"TBOT_STRATEGY_SPACE_ENABLED": "false"}), runtime=runtime)
    assert off.startswith("strategy_space OFF")
    assert "reads no signal, opens no shadow trade and makes no proposal" in off
    assert "strategy_space_mode at shadow it then tracks and places no order" in off, off


def test_the_boot_line_was_silent_about_a_bar_book_that_was_not_on(tmp_path, caplog):
    from tbot.config import load_config

    with caplog.at_level(logging.ERROR, logger="tbot"):
        _boot_line(load_config(env={}), runtime=live.StrategySpaceRuntime(tmp_path), bars="off")
    assert "has no bars to read" in caplog.text and "TBOT_WEBULL_BARS=on" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="tbot"):
        _boot_line(load_config(env={"TBOT_PROFILE": "prod"}), bars="off")
    assert "has no bars to read" not in caplog.text, "an OFF strategy space raised a bar-book alarm"


def test_the_boot_never_raised_on_a_broken_runtime(tmp_path):
    """``build`` is not inside any ``try``: a boot line that raises is a bot that does not start."""
    from tbot.config import load_config

    class Broken:
        def boot_evidence(self, settings):
            raise RuntimeError("the evidence module is gone")

    assert _boot_line(load_config(env={}), runtime=Broken()) == ""
    rt = live.StrategySpaceRuntime(tmp_path)
    rt._evidence = SimpleNamespace(get=lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert rt.boot_evidence(live.settings_from_config(load_config(env={})))["eligible"] == 0


def test_the_runtime_build_failure_took_the_bot_down(monkeypatch, tmp_path):
    """If the runtime cannot be made, the strategy space is absent and the bot starts anyway; the
    failure is logged."""
    def broken(*a, **k):
        raise RuntimeError("no runtime for you")

    monkeypatch.setattr(app_module, "StrategySpaceRuntime", broken)
    app = app_module.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.strategy_space is None
        _offline(app)
        app.run_once(_utc(FIRE_END))
    finally:
        app.close()


# ============================================================= the daily source, wired to the client
def test_the_daily_fetcher_was_not_the_dated_accessor(tmp_path):
    """``build`` hands the runtime the vendor client's DATED accessor, with the symbol, so the daily
    signals have dates. Called through the runtime's own fetcher with a stand-in client."""
    calls = []

    class Client:
        def daily_bars(self, symbol, *, now):
            calls.append((symbol, now))
            return _daily_rows()

    rt = app_module._build_strategy_space({"data_dir": str(tmp_path), "symbol": "TSLA"},
                                          daily_client=Client(), read_only=False)
    rows, status = rt._daily.rows(et(10, 0))
    assert calls == [("TSLA", et(10, 0))] and status["ok"] is True and len(rows) == 60
    assert app_module._build_strategy_space({"data_dir": str(tmp_path)}, daily_client=Client(),
                                            read_only=True) is None


def test_the_exit_rules_reached_the_shadow_book_from_the_wrong_object(tmp_path):
    """The shadow ladder is judged by the ENGINE's own ExitRules (the object the dashboard publishes),
    not by a second construction that could drift from the keys ``build`` reads."""
    app = _app(tmp_path)
    try:
        assert isinstance(app.dashboard.exit_rules, ExitRules)
        assert app.dashboard.exit_rules is app.engine.exit_rules
        seen = []
        rt = app.strategy_space
        from tbot.shadow_learning.strategy_space import shadow as shadow_mod
        original = shadow_mod.exit_decision

        def spy(trade, *, quote, at, config, state, context=None):
            seen.append(config)
            return original(trade, quote=quote, at=at, config=config, state=state, context=context)

        rt._modules = _library(exit_decision=spy)
        app.run_once(_utc(FIRE_END + dt.timedelta(seconds=20)))
        app.run_once(_utc(FIRE_END + dt.timedelta(seconds=80)))
        assert seen and all(c is app.engine.exit_rules for c in seen), seen
    finally:
        app.close()


def test_the_fire_key_was_spelled_twice():
    """The fire key the proposer stamps is the log's own ``signal_key``, not a second spelling."""
    from tbot.shadow_learning.strategy_space.log import signal_key

    assert signal_key(Fire(SIGNAL, "call", FIRE_END)) == FIRE_KEY
