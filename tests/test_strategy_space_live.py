"""STRATEGY-SPACE (3 Nov 2026): the live runtime, stage by stage, with the signal library scripted.

The three stages (``readings``, ``intents``, ``after``) are driven here against the REAL evidence
gate, selector, shadow book and fire log (group G3a) and a SCRIPTED signal library, so a test says
exactly which fire happened when and never depends on how an indicator is computed. The end-to-end
trace through ``build()`` and a real chain is ``tests/test_strategy_space_wiring.py``.

Nothing here claims an edge: the strategy space is a decision to run textbook rules on paper money
behind a pre-registered gate (docs/strategy-space.md sections 5 and 10). Each test is named after the
mistake it prevents, in the past tense, and was proved red by reinstating that mistake.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import math
import os
import threading
from types import SimpleNamespace

import pytest

from tbot.config import load_config
from tbot.data.bars import Bar as BotBar
from tbot.data.bars import BarSeries, DailyBar
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.portfolio import Lot, Position
from tbot.shadow_learning.strategy_space import evidence as evidence_mod
from tbot.shadow_learning.strategy_space import live
from tbot.shadow_learning.strategy_space import log as fire_log_mod
from tbot.shadow_learning.strategy_space import selector as selector_mod
from tbot.shadow_learning.strategy_space import shadow as shadow_mod
from tbot.shadow_learning.strategy_space.evidence import BacktestEvidence, BacktestSide
from tbot.shadow_learning.strategy_space.types import (
    BotStrategy,
    CatalogEntry,
    Fire,
    Reading,
    SignalSpec,
)
from tests.test_opening_drive import _quote

DAY = dt.date(2026, 11, 4)                       # a Wednesday, in session
EXPIRY = dt.date(2026, 11, 20)


def et(h: int, m: int, s: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET)


# ------------------------------------------------------------------------ the scripted library
SPEC_5M = SignalSpec("S-RSI30M5", ("O15",), "5m", "RSI14 crosses below 30",
                     "RSI14 crosses above 70", {"period": 14.0}, 15)
SPEC_1M = SignalSpec("S-EMA921M1", ("W08",), "1m", "EMA9 crosses above EMA21",
                     "EMA9 crosses below EMA21", {"fast": 9.0, "slow": 21.0}, 21)
SPEC_D = SignalSpec("S-RSI35D", ("O02", "O13"), "1d", "RSI14 crosses below 35",
                    "RSI14 crosses above 65", {"period": 14.0}, 15)
SPEC_W = SignalSpec("S-RSI35W", ("W03",), "1w", "weekly RSI14 crosses below 35",
                    "weekly RSI14 crosses above 65", {"period": 14.0}, 15)
SPEC_PB = SignalSpec("S-PULLBACK", ("O04",), "1m", "pullback above the daily SMA50",
                     "bounce below the daily SMA50", {"pct": 0.01}, 51)
SPECS = (SPEC_5M, SPEC_1M, SPEC_D, SPEC_W, SPEC_PB)


def entry(entry_id, spec=None, decision="ADAPT"):
    return CatalogEntry(
        id=entry_id, source_file=f"{entry_id}.py", source_url=f"https://example.invalid/{entry_id}",
        title=f"title {entry_id}", gallery_logic="logic", gallery_bars="5-min",
        gallery_instrument="SPY", real_signal=spec is not None, relevance=5, decision=decision,
        strategy_id=None if spec is None else spec.strategy_id, reason="because", source_lines="1-9")


def fired(spec, side, bar_end, strength=1.0):
    return Reading(strategy_id=spec.strategy_id, side=side, timeframe=spec.timeframe,
                   bar_end=bar_end, fired=True, refused=None, values={"x": 1.0}, strength=strength,
                   note="scripted")


def quiet(spec, side, bar_end=None):
    return Reading(strategy_id=spec.strategy_id, side=side, timeframe=spec.timeframe,
                   bar_end=bar_end, fired=False, refused=None, values={}, strength=None, note="")


class FakeSignals:
    """The G1 signal library, scripted. ``actionable_at`` follows the contract it states."""

    def __init__(self):
        self.script: dict[str, tuple[Reading, Reading]] = {}
        self.broken: set[str] = set()
        self.evaluated: list[str] = []

    def evaluate(self, spec, barset):
        self.evaluated.append(spec.strategy_id)
        if spec.strategy_id in self.broken:
            raise RuntimeError("the indicator blew up")
        return self.script.get(spec.strategy_id, (quiet(spec, "call"), quiet(spec, "put")))

    def actionable_at(self, spec, fire, *, next_session_open):
        if spec.timeframe in {"1m", "5m", "15m", "30m", "60m"}:
            return fire.bar_end
        opens = next_session_open(fire.bar_end.astimezone(ET).date())
        if opens is None:
            return None
        return dt.datetime.combine(opens.astimezone(ET).date(), dt.time(9, 45), tzinfo=ET)


class FakeBars:
    def __init__(self):
        self.calls: list[tuple] = []

    def from_bot_bars(self, minutes):
        return list(minutes)

    def build_barset(self, minutes, daily, *, now, stale=None):
        self.calls.append((list(minutes), list(daily), now, stale))
        return SimpleNamespace(as_of=now, minutes=list(minutes), daily=list(daily))


def modules(signals, *, catalog_entries=None, bots=()):
    """The flat library the runtime calls (``live.LIBRARY``'s shape), the signal library scripted.

    ``signals`` and ``bars`` are delegated to at CALL time, so a test can swap a method on them after
    the runtime was built. The gate, the selector, the shadow book and the fire log are the real ones.
    """
    entries = catalog_entries if catalog_entries is not None else tuple(
        entry(f"E{i}", spec) for i, spec in enumerate(SPECS))
    bars = FakeBars()
    return SimpleNamespace(
        bars=bars, signals=signals,
        from_bot_bars=lambda minutes: bars.from_bot_bars(minutes),
        build_barset=lambda minutes, daily, *, now, stale=None: bars.build_barset(
            minutes, daily, now=now, stale=stale),
        SPECS=SPECS, CATALOG=tuple(entries), BOT_STRATEGIES=tuple(bots),
        spec=lambda strategy_id: next(sp for sp in SPECS if sp.strategy_id == strategy_id),
        entry=lambda entry_id: next(e for e in entries if e.id == entry_id),
        evaluate=lambda spec, barset: signals.evaluate(spec, barset),
        actionable_at=lambda spec, fire, *, next_session_open: signals.actionable_at(
            spec, fire, next_session_open=next_session_open),
        load_backtest=evidence_mod.load_backtest, table=evidence_mod.table,
        pick=selector_mod.pick, rank=selector_mod.rank,
        ShadowBook=shadow_mod.ShadowBook, exit_decision=shadow_mod.exit_decision,
        StrategySpaceLog=fire_log_mod.StrategySpaceLog, signal_key=fire_log_mod.signal_key)


# --------------------------------------------------------------------------------- the evidence
def side_evidence(sid, side, *, n=60, mean=20.0, wobble=1.0, folds=(15.0, 18.0, 20.0)):
    samples = tuple(mean + wobble * ((i % 5) - 2) / 2 for i in range(n))
    return BacktestSide(strategy_id=sid, side=side, samples_bp=samples,
                        fold_labels=tuple(f"F{i}" for i in range(len(folds))),
                        fold_means=tuple(folds),
                        underlying_first=dt.date(2018, 9, 4), underlying_last=dt.date(2026, 9, 16))


def backtest(*sides, status="ok"):
    return BacktestEvidence(status=status, sides={(s.strategy_id, s.side): s for s in sides},
                            generated_at="2026-11-03T05:00:00-05:00", git_sha="abc1234",
                            hurdle_bp=4.0)


class FakeEvidence:
    def __init__(self, bt):
        self.bt = bt

    def get(self):
        return self.bt


ELIGIBLE_CALL_5M = side_evidence("S-RSI30M5", "call")
ELIGIBLE_PUT_5M = side_evidence("S-RSI30M5", "put", mean=30.0)
ELIGIBLE_CALL_1M = side_evidence("S-EMA921M1", "call", mean=45.0)
TOO_FEW_CALL_D = side_evidence("S-RSI35D", "call", n=12)                   # INSUFFICIENT
LOSING_PUT_D = side_evidence("S-RSI35D", "put", mean=-6.0, folds=(-5.0, -7.0, -6.0))   # NEGATIVE


# ------------------------------------------------------------------------- the account's side
def quote(right="C", strike=402.0, bid=2.00, ask=2.02, delta=0.45):
    return _quote(strike, right, EXPIRY, bid=bid, ask=ask, delta=delta)


def candidate(right="C", **kw):
    q = quote(right, **kw)
    return live._Candidate(
        quote=q, limit=SimpleNamespace(price=q.ask, basis="recorded ask", recorded=q.ask, shift=0.0),
        repriced=SimpleNamespace(theo=q.mid), friction=q.round_trip_friction(), budget=100.0,
        quote_age_s=0.0)


class Book:
    """A stand-in portfolio: open positions and the fill keys the engine's dedupe would collide on."""

    def __init__(self, positions=(), booked=()):
        self.open_positions = list(positions)
        self.booked = list(booked)
        self.float_amount = 5000.0

    def booked_under(self, prefix):
        return [k for k in self.booked if k.startswith(prefix)]


def position(occ, filled_at):
    return Position(occ_symbol=occ, quantity=1, avg_cost=2.0, opened_at=filled_at,
                    lots=(Lot(quantity=1, price=2.0, filled_at=filled_at, venue="sim"),))


def rows_through(last_day):
    """Three completed sessions of dated daily rows, the newest on ``last_day``."""
    days = []
    probe = last_day
    while len(days) < 3:
        if probe.weekday() < 5 and probe not in (dt.date(2026, 11, 26),):
            days.append(probe)
        probe -= dt.timedelta(days=1)
    return [DailyBar(day=d, open=400, high=405, low=395, close=402, volume=1) for d in sorted(days)]


def snapshot_at(at, quotes):
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=400.0,
                         quotes=list(quotes), publisher_stamped=True)


def view_stub(*, tradeable=True):
    return SimpleNamespace(
        accuracy=SimpleNamespace(is_tradeable=tradeable, score=0.9 if tradeable else 0.2),
        vols={}, surface=None, asof=DAY, mark=lambda occ: None)


def live_series(at, n=30):
    """Final one-minute bars of the Webull book, ending a minute before ``at``."""
    last_open = at - dt.timedelta(minutes=1)
    return BarSeries("TSLA", "1m", [
        BotBar(ts=last_open - dt.timedelta(minutes=n - 1 - i), open=400.0, high=400.5, low=399.5,
               close=400.0, volume=1000.0) for i in range(n)])


class Stage:
    def __init__(self, mode="on", series=None, why="the synthetic tape"):
        self.mode = mode
        self.series = series
        self.why = why

    def trading_series(self, interval, now=None):
        return self.series if interval == "1m" else None

    def reason(self, interval, now):
        return self.why


class Rig:
    """One runtime, its scripted library and everything a stage is handed."""

    def __init__(self, tmp_path, *, bt=None, config=None, daily_rows=None, positions=(),
                 booked=(), history=None):
        self.tmp = tmp_path
        self.signals = FakeSignals()
        self.mods = modules(self.signals)
        self.daily_calls = 0
        rows = (daily_rows if daily_rows is not None else
                [DailyBar(day=dt.date(2026, 11, 2), open=400, high=405, low=395, close=402, volume=1),
                 DailyBar(day=dt.date(2026, 11, 3), open=402, high=406, low=399, close=404, volume=1)])

        def fetch(now):
            self.daily_calls += 1
            return rows

        self.bar_book = SimpleNamespace(load_bars=lambda *a, **k: list(history or ()))
        self.rt = live.StrategySpaceRuntime(tmp_path, modules=self.mods, daily_fetch=fetch,
                                            bar_book=self.bar_book)
        # What an earlier cycle's chart read brought: the vendor asked the morning after the newest
        # row's session. A row counts as final only if it was fetched after its own close, so a fixture
        # that fetched on a fixed day would make every later session's row "still forming".
        self.rt._daily.refresh(et(8, 0, day=max((r.day for r in rows), default=DAY) + dt.timedelta(days=1)))
        self.rt._evidence = FakeEvidence(bt if bt is not None else backtest())
        self.config = {**load_config(env={}), "dry_run": True, **(config or {})}
        self.book = Book(positions, booked)
        self.state = SimpleNamespace(portfolio=self.book, marks={}, exit_rules=None,
                                     venue_status=SimpleNamespace(remote=False))
        self.candidates: dict[str, object] = {"up": candidate("C"), "down": candidate("P", strike=398.0)}
        self.rt._candidate = lambda ctx, direction, *, real: self.candidates[direction]

    def ctx(self, at, *, stage=None, snapshot=True, result=True, view=True):
        res = CycleResult(at=at, level=Level.L4_FULL, market_open=True) if result else None
        snap = snapshot_at(at, [quote("C"), quote("P", strike=398.0)]) if snapshot else None
        return live.StageContext(
            config=self.config, state=self.state,
            bar_stage=stage or Stage(series=live_series(at)), result=res, snapshot=snap,
            view=view_stub() if view else None, asof=DAY, float_in_force=5000.0,
            underlying_age_s=1.0)

    def cycle(self, at, **kw):
        """readings -> intents, as one engine tick does it. Returns ``(ctx, intents)``."""
        ctx = self.ctx(at, **kw)
        self.rt.readings(at, ctx)
        return ctx, self.rt.intents(ctx)

    def fire(self, spec, side, bar_end, strength=1.0):
        pair = list(self.signals.script.get(spec.strategy_id, (quiet(spec, "call"), quiet(spec, "put"))))
        pair[0 if side == "call" else 1] = fired(spec, side, bar_end, strength)
        self.signals.script[spec.strategy_id] = (pair[0], pair[1])


@pytest.fixture(autouse=True)
def _quiet_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ================================================================================== readings
def test_a_prod_profile_ran_the_strategy_space(tmp_path):
    """A prod profile (or real-money credentials, which force it) reads nothing, tracks nothing and
    orders nothing: the money gate is asked BEFORE any bar is read, with the very question the drive
    and MACD/RSI ask. The pin alone is not trusted, because the stage is also handed a config that
    never went through the loader."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"profile": "prod"})
    rig.fire(SPEC_5M, "call", et(10, 5))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert intents == []
    assert rig.rt.cycle.note.startswith("money gate:") and "prod" in rig.rt.cycle.note
    assert rig.signals.evaluated == [], "a signal was evaluated on a prod profile"
    assert rig.mods.bars.calls == [], "the bar set was built on a prod profile"
    assert rig.rt.last_no_pick.startswith("money gate:")
    # The control: the very same scene on a paper config orders. Then the profile changes under a
    # reading that is already cached (a config reloaded, a venue that appeared): the proposer asks the
    # money gate again by itself, so a cached reading cannot order on a prod profile.
    paper = Rig(tmp_path / "paper", bt=backtest(ELIGIBLE_CALL_5M))
    paper.fire(SPEC_5M, "call", et(10, 5))
    paper_ctx, paper_intents = paper.cycle(et(10, 5, 20))
    assert len(paper_intents) == 1 and paper.rt.cycle.fires, "the control scene did not order"
    paper.config["profile"] = "prod"
    assert paper.rt.intents(paper_ctx) == []
    assert paper.rt.last_no_pick.startswith("money gate:") and "prod" in paper.rt.last_no_pick


def test_a_cycle_with_no_reading_of_the_venue_ordered_for_real(tmp_path):
    """The money gate's second half: with dry run OFF the desk's orders may reach a venue, and a cycle
    with no reading of WHERE they land cannot be shown to be paper. Unknown is not zero: nothing is
    read and nothing is ordered until the venue is known to be this process or a paper account."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"dry_run": False})
    rig.fire(SPEC_5M, "call", bar_end)
    rig.state.venue_status = None
    _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == [] and "no reading of where the desk's orders go" in rig.rt.cycle.note
    assert rig.signals.evaluated == []
    known = Rig(tmp_path / "known", bt=backtest(ELIGIBLE_CALL_5M), config={"dry_run": False})
    known.fire(SPEC_5M, "call", bar_end)
    assert len(known.cycle(bar_end + dt.timedelta(seconds=20))[1]) == 1


def test_the_switch_off_still_read_or_ordered(tmp_path):
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"strategy_space_enabled": False})
    rig.fire(SPEC_5M, "call", et(10, 5))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert intents == [] and rig.signals.evaluated == []
    assert "strategy_space_enabled" in rig.rt.cycle.note


def test_the_bars_were_not_the_webull_book_and_the_space_read_another_provider(tmp_path):
    """The Webull book is the only bar source it may read, in mode ``on`` only: no fallback."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", et(10, 5))
    for mode in ("off", "shadow"):
        rig.rt.cycle = None
        _ctx, intents = rig.cycle(et(10, 5, 20), stage=Stage(mode=mode, series=live_series(et(10, 5, 20))))
        assert intents == [] and "not 'on'" in rig.rt.cycle.note, mode
    assert rig.signals.evaluated == []
    rig.rt.cycle = None
    rig.cycle(et(10, 5, 20), stage=Stage(series=None, why="the feed is delayed 15 min"))
    assert "no usable Webull one-minute series" in rig.rt.cycle.note
    assert "delayed 15 min" in rig.rt.cycle.note
    assert rig.signals.evaluated == []


def test_a_failing_strategy_space_stage_raised_into_the_cycle(tmp_path, caplog):
    """A cycle never raises. One spec that cannot be evaluated costs ONLY its own reading (it is
    recorded as refused with the exception, and the other specs are still read); a bar set that
    cannot be built is recorded in the cycle and the cycle goes on."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.signals.broken.add("S-EMA921M1")
    rig.fire(SPEC_5M, "call", et(10, 5))
    with caplog.at_level(logging.ERROR, logger="tbot.shadow_learning.strategy_space.live"):
        _ctx, intents = rig.cycle(et(10, 5, 20))
    cyc = rig.rt.cycle
    assert cyc.error is None and len(intents) == 1, "one broken indicator took the others with it"
    broken = cyc.readings[("S-EMA921M1", "call")]
    assert broken.fired is False and "RuntimeError" in broken.refused
    assert set(rig.signals.evaluated) == {s.strategy_id for s in SPECS}, "a spec was never read"

    def boom(minutes, daily, *, now, stale=None):
        raise RuntimeError("the bar set could not be built")

    rig.mods.build_barset = boom
    rig.rt.cycle = None
    ctx = rig.ctx(et(10, 6, 20))
    cyc = rig.rt.readings(et(10, 6, 20), ctx)            # must not raise
    assert "RuntimeError" in cyc.error and cyc.fires == []
    assert rig.rt.intents(ctx) == [] and "readings stage failed" in rig.rt.last_no_pick
    rig.rt.after(ctx)                                     # nor must the after-stage


def test_it_bought_a_fire_after_its_window_closed(tmp_path):
    """Section 2 rule 7: an intraday event is actionable for TWO minutes after its bar closes, and
    live entries must match what the backtest measured, so a stale signal is never bought late.
    The edge is exact: 119 s is in, 120 s is out, and the shadow book still records the fire."""
    bar_end = et(10, 5)
    for seconds, expect in ((0, True), (20, True), (119, True), (120, False), (300, False)):
        rig = Rig(tmp_path / f"w{seconds}", bt=backtest(ELIGIBLE_CALL_5M))
        rig.fire(SPEC_5M, "call", bar_end)
        _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=seconds))
        assert (len(intents) == 1) is expect, (seconds, rig.rt.last_no_pick)
        if not expect:
            fire = rig.rt.cycle.fired[0]
            assert [f for f, _why in rig.rt.cycle.expired] == [fire]
            assert "expired signal is not bought late" in rig.rt.cycle.expired[0][1]


def test_it_bought_a_daily_fire_before_0945(tmp_path):
    """A daily event (detected at the 16:00 close) is actionable on the NEXT session from 09:45 to
    10:00 ET, never before and never after. The backtest enters on the 09:45 bar."""
    bar_end = et(16, 0, day=dt.date(2026, 11, 3))          # Tuesday's daily bar
    cases = ((et(9, 44, 59), False), (et(9, 45, 0), True), (et(9, 59, 59), True),
             (et(10, 0, 0), False), (et(11, 30), False))
    for i, (at, expect) in enumerate(cases):
        rig = Rig(tmp_path / f"d{i}", bt=backtest(side_evidence("S-RSI35D", "call")))
        rig.fire(SPEC_D, "call", bar_end)
        _ctx, intents = rig.cycle(at)
        assert (len(intents) == 1) is expect, (at, rig.rt.last_no_pick)
    # the SAME fire two sessions later is not bought: only the next session's window counts
    rig = Rig(tmp_path / "late", bt=backtest(side_evidence("S-RSI35D", "call")),
              daily_rows=rows_through(dt.date(2026, 11, 4)))
    rig.fire(SPEC_D, "call", bar_end)
    _ctx, intents = rig.cycle(et(9, 50, day=dt.date(2026, 11, 5)))
    assert intents == [] and rig.rt.cycle.inputs["daily"]["ok"] is True
    assert "after its 09:45-10:00 window" in rig.rt.cycle.expired[0][1] or \
        "before its" in rig.rt.cycle.expired[0][1]


def test_a_weekly_fire_was_acted_on_the_wrong_morning(tmp_path):
    """A weekly bar closes on Friday 16:00 and is actionable on MONDAY 09:45-10:00, across the
    weekend, from the exchange calendar's next session."""
    friday_close = et(16, 0, day=dt.date(2026, 10, 30))
    monday = dt.date(2026, 11, 2)
    for at, expect in ((et(9, 44, 59, monday), False), (et(9, 46, day=monday), True),
                       (et(10, 1, day=monday), False), (et(9, 50, day=dt.date(2026, 11, 3)), False)):
        rig = Rig(tmp_path / f"w{at.isoformat()}", bt=backtest(side_evidence("S-RSI35W", "call")),
                  daily_rows=rows_through(at.date() - dt.timedelta(days=1 if at.weekday() else 3)))
        rig.fire(SPEC_W, "call", friday_close)
        _ctx, intents = rig.cycle(at)
        assert (len(intents) == 1) is expect, (at, rig.rt.last_no_pick)


def test_a_window_start_that_was_not_0945_was_trusted(tmp_path):
    """The window start comes from the library's ``actionable_at``, but a daily action time that is
    not the declared 09:45 is refused here: a library bug must not move the entry the backtest
    measured. An unknown action time (the calendar was silent) is refused too."""
    rig = Rig(tmp_path, bt=backtest(side_evidence("S-RSI35D", "call")))
    rig.fire(SPEC_D, "call", et(16, 0, day=dt.date(2026, 11, 3)))
    rig.signals.actionable_at = lambda spec, fire, *, next_session_open: et(9, 30)
    _ctx, intents = rig.cycle(et(9, 50))
    assert intents == [] and "not the declared 09:45" in rig.rt.cycle.expired[0][1]
    rig.rt.cycle = None
    rig.signals.actionable_at = lambda spec, fire, *, next_session_open: None
    _ctx, intents = rig.cycle(et(9, 50))
    assert intents == [] and "no action time" in rig.rt.cycle.expired[0][1]


def test_a_fire_already_bought_was_offered_again(tmp_path):
    """A signal bought once is not bought again: the fire log (on disk) says so, and the readings
    stage drops it from the fires the selector sees."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    key = fire_log_mod.signal_key(Fire("S-RSI30M5", "call", bar_end))
    rig.rt.fire_log.note_fill(signal_key=key, occ="TSLA261120C00402000", filled_at=bar_end,
                              strategy_id="S-RSI30M5", side="call")
    _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == [] and rig.rt.cycle.fires == []
    assert rig.rt.cycle.expired[0][1] == "already taken"


def test_the_daily_signals_ran_on_a_daily_source_that_was_down(tmp_path):
    """When the dated daily source is down or lagging, every spec that reads the daily series (the
    daily and weekly frames, and the two whose trigger is a one-minute close over a daily level) is
    refused with the source's reason; the intraday specs are untouched."""
    rig = Rig(tmp_path, bt=backtest(side_evidence("S-RSI35D", "call"), ELIGIBLE_CALL_5M),
              daily_rows=[DailyBar(day=dt.date(2026, 11, 2), open=400, high=405, low=395,
                                   close=402, volume=1)])        # Tuesday's bar is missing
    rig.fire(SPEC_D, "call", et(16, 0, day=dt.date(2026, 11, 3)))
    rig.fire(SPEC_PB, "call", et(10, 5))
    rig.fire(SPEC_5M, "call", et(10, 5))
    rig.cycle(et(9, 50))
    cyc = rig.rt.cycle
    assert cyc.inputs["daily"]["ok"] is False and "lags" in cyc.inputs["daily"]["reason"]
    for sid in ("S-RSI35D", "S-RSI35W", "S-PULLBACK"):
        for side in ("call", "put"):
            r = cyc.readings[(sid, side)]
            assert r.fired is False and r.refused.startswith("daily source:"), (sid, side)
    assert cyc.readings[("S-RSI30M5", "call")].fired is True, "an intraday spec was refused"
    assert [f.strategy_id for f in cyc.fired] == ["S-RSI30M5"]


def test_the_trading_loop_waited_on_the_daily_vendor(tmp_path):
    """No stage asks the vendor. The request is ``refresh_daily``, called from the loop's chart read
    (the one place it already asks the daily vendor), at most hourly. The readings stage, which runs
    BEFORE the engine ticks, and the after-stage ask nobody. On a runtime that has never fetched the
    daily specs are refused for want of bars, and the intraday specs are untouched."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    calls = []
    rows = rig.rt._daily._fetch(et(8, 0))
    rig.rt._daily = live._DailySource(lambda now: calls.append(now) or rows)
    rig.fire(SPEC_5M, "call", et(10, 5))
    at = et(10, 5, 20)
    ctx = rig.ctx(at)
    cyc = rig.rt.readings(at, ctx)
    assert calls == [], "the readings stage, before the tick, made the vendor request"
    assert cyc.inputs["daily"]["ok"] is False
    assert "no daily bars have been fetched yet" in cyc.inputs["daily"]["reason"]
    assert cyc.readings[("S-RSI35D", "call")].refused.startswith("daily source:")
    assert cyc.fires, "an intraday fire was lost to the daily source being empty"
    rig.rt.after(ctx)
    assert calls == [], "the after-stage made the vendor request"
    rig.rt.refresh_daily(at, rig.config)          # the chart read's call
    assert calls == [at]
    for minute in range(1, 59):
        rig.rt.refresh_daily(at + dt.timedelta(minutes=minute), rig.config)
    assert len(calls) == 1, "the vendor was asked more than once in the hour"
    rig.rt.refresh_daily(at + dt.timedelta(minutes=61), rig.config)
    assert len(calls) == 2
    later = at + dt.timedelta(minutes=62)
    rig.rt.cycle = None
    cyc = rig.rt.readings(later, rig.ctx(later))
    assert cyc.inputs["daily"]["ok"] is True, "the rows the refresh brought were not read"
    # a vendor that raises costs nothing: the refresh never raises and the source says why
    boom = live.StrategySpaceRuntime(tmp_path / "boom", modules=rig.mods,
                                     daily_fetch=lambda now: (_ for _ in ()).throw(RuntimeError("x")))
    boom.refresh_daily(at, rig.config)
    assert "RuntimeError" in boom._daily.rows(at, fetch=False)[1]["reason"]
    # a switched-off strategy space (a prod profile) asks nobody
    off_calls = []
    off = live.StrategySpaceRuntime(tmp_path / "off", modules=rig.mods,
                                    daily_fetch=lambda now: off_calls.append(now) or rows)
    off.refresh_daily(at, {**rig.config, "strategy_space_enabled": False})
    off.refresh_daily(at, {**rig.config, "profile": "prod", "strategy_space_enabled": False})
    assert off_calls == []
    off.refresh_daily(at, rig.config)
    assert off_calls == [at]


def test_the_earlier_sessions_were_not_given_to_the_signals(tmp_path):
    """S-BRK20D reads twenty sessions of one-minute bars; the live book keeps five. The earlier
    sessions come from the recorder's files, the live book wins an overlap, and the set handed to the
    library is oldest first with no duplicate minute. The daily rows are COMPLETED sessions only."""
    at = et(10, 5, 20)
    old = [BotBar(ts=et(9, 30) - dt.timedelta(days=d, minutes=-m), open=1.0, high=1.0, low=1.0,
                  close=1.0, volume=1.0) for d in (3, 2) for m in range(3)]
    live_bars = live_series(at, n=5)
    overlap = BotBar(ts=live_bars.bars[0].ts, open=9.0, high=9.0, low=9.0, close=9.0, volume=9.0)
    rig = Rig(tmp_path, history=[*old, overlap])
    rig.cycle(at, stage=Stage(series=live_bars))
    minutes, daily, now, _stale = rig.mods.bars.calls[0]
    stamps = [b.ts for b in minutes]
    assert stamps == sorted(set(stamps)), "the merged series had a duplicate or was out of order"
    assert len(minutes) == len(old) + 5
    assert next(b for b in minutes if b.ts == overlap.ts).close == 400.0, "history beat the live book"
    assert now == at
    assert all(d.end <= at for d in daily), "an unfinished daily bar reached the signals"
    # the history is read once per market date, not once a cycle
    reads = []
    rig.rt._history._book = SimpleNamespace(load_bars=lambda *a, **k: reads.append(1) or [])
    rig.rt.cycle = None
    rig.cycle(et(10, 6, 20))
    assert reads == [], "the recorder's files were re-read inside one market date"


def test_a_failed_history_load_was_not_retried_until_the_next_market_date(tmp_path):
    """One failed disk read at the open marked the earlier sessions as loaded for the day, so the
    hourly-average specs and the opening warm-up ran without them until tomorrow. The load is retried
    after five minutes (the cadence the daily source keeps), not every cycle, and once it succeeds it
    is read once for the date."""
    reads = []
    old = [BotBar(ts=et(9, 30) - dt.timedelta(days=2, minutes=-m), open=1.0, high=1.0, low=1.0,
                  close=1.0, volume=1.0) for m in range(3)]

    def load_bars(*args, **kwargs):
        reads.append(1)
        if len(reads) == 1:
            raise OSError("the disk said no")
        return list(old)

    rig = Rig(tmp_path)
    rig.rt._history._book = SimpleNamespace(load_bars=load_bars)
    at = et(9, 35, 20)
    rig.cycle(at)
    assert reads == [1] and "could not be read" in rig.rt.cycle.inputs["minutes"]["history_error"]
    assert rig.rt.cycle.inputs["minutes"]["history_sessions"] == 0
    for minutes in (1, 2, 4):
        rig.rt.cycle = None
        rig.cycle(at + dt.timedelta(minutes=minutes))
    assert reads == [1], "the failed read was repeated inside five minutes"
    rig.rt.cycle = None
    rig.cycle(at + dt.timedelta(minutes=6))
    assert reads == [1, 1], "the failed read was never retried"
    inputs = rig.rt.cycle.inputs["minutes"]
    assert inputs["history_error"] is None and inputs["history_sessions"] == 1
    for minutes in (7, 30, 60):                          # a success is read once for the date
        rig.rt.cycle = None
        rig.cycle(at + dt.timedelta(minutes=minutes))
    assert reads == [1, 1]


def _last_minute_of(day, close, *, minute=(15, 59)):
    """The final regular-session one-minute bar of ``day`` as the recorder's files hold it."""
    return BotBar(ts=et(minute[0], minute[1], day=day), open=close, high=close, low=close,
                  close=close, volume=100.0)


def test_two_providers_disagreed_and_the_daily_level_was_compared_anyway(tmp_path):
    """S-PULLBACK and S-BRK20D read a Webull one-minute close against the vendor's daily levels: two
    providers inside one comparison (CLAUDE.md section 2: never mix sources inside one snapshot). The
    daily source is pre-registered (section 13), so the rule stands, but it is checked each cycle: the
    vendor's last completed close against the Webull book's last close of the same session. Above 1%
    the two specs are refused with both numbers; every other spec is untouched."""
    monday = dt.date(2026, 11, 3)                                   # the Rig's last daily row: close 404
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), history=[_last_minute_of(monday, 380.0)])
    rig.fire(SPEC_PB, "call", et(10, 5))
    rig.fire(SPEC_5M, "call", et(10, 5))
    rig.fire(SPEC_D, "call", et(16, 0, day=monday))
    rig.cycle(et(10, 5, 20))
    cyc = rig.rt.cycle
    check = cyc.inputs["daily"]["cross_check"]
    assert check["checked"] is True and check["ok"] is False
    assert (check["vendor_close"], check["webull_close"]) == (404.0, 380.0)
    assert check["diff"] == pytest.approx(24.0 / 380.0) and check["tolerance"] == 0.01
    for side in ("call", "put"):
        refused = cyc.readings[("S-PULLBACK", side)]
        assert refused.fired is False and refused.refused.startswith("cross-check:"), side
        assert "404.00" in refused.refused and "380.00" in refused.refused and "6.3%" in refused.refused
    assert cyc.readings[("S-RSI30M5", "call")].fired is True, "an intraday spec was refused"
    assert cyc.readings[("S-RSI35D", "call")].fired is True, "a daily-frame spec reads one source"
    assert cyc.inputs["daily"]["ok"] is True, "the daily source itself is not what disagreed"


def test_agreeing_providers_were_refused_or_an_unchecked_pair_passed_in_silence(tmp_path):
    """The control and the unknowns. Within 1% the comparison runs. When the check cannot be made (no
    Webull bar for that session, or the book's last bar of it ended well before the bell) the specs
    still run -- refusing would starve both after any recorder gap -- and the page says it was
    UNCHECKED and why, never a pass."""
    monday = dt.date(2026, 11, 3)
    agree = Rig(tmp_path / "agree", history=[_last_minute_of(monday, 403.6)])
    agree.fire(SPEC_PB, "call", et(10, 5))
    agree.cycle(et(10, 5, 20))
    check = agree.rt.cycle.inputs["daily"]["cross_check"]
    assert check["checked"] is True and check["ok"] is True and check["reason"] is None
    assert agree.rt.cycle.readings[("S-PULLBACK", "call")].fired is True
    for name, history, why in (("none", [], "no Webull one-minute bar"),
                               ("early", [_last_minute_of(monday, 380.0, minute=(14, 30))],
                                "over 5 minutes before the close")):
        rig = Rig(tmp_path / name, history=history)
        rig.fire(SPEC_PB, "call", et(10, 5))
        rig.cycle(et(10, 5, 20))
        check = rig.rt.cycle.inputs["daily"]["cross_check"]
        assert check["checked"] is False and check["ok"] is None and why in check["reason"], check
        assert rig.rt.cycle.readings[("S-PULLBACK", "call")].fired is True, name
    # a half day: the session ends at 13:00 and its last minute is 12:59
    early = dt.date(2026, 11, 27)
    rows = [DailyBar(day=dt.date(2026, 11, 25), open=400, high=405, low=395, close=402, volume=1),
            DailyBar(day=early, open=400, high=405, low=395, close=404, volume=1)]
    half = Rig(tmp_path / "half", daily_rows=rows,
               history=[_last_minute_of(early, 380.0, minute=(12, 59))])
    half.fire(SPEC_PB, "call", et(10, 5, day=dt.date(2026, 11, 30)))
    half.cycle(et(10, 5, 20, day=dt.date(2026, 11, 30)))
    check = half.rt.cycle.inputs["daily"]["cross_check"]
    assert check["session"] == "2026-11-27" and check["checked"] is True and check["ok"] is False


def test_the_cross_check_failing_or_meeting_a_bad_price_cost_the_cycle_its_readings(tmp_path, monkeypatch):
    """The cross-check is an ancillary question: a zero or a NaN price in either source is UNCHECKED
    (a division by it would have raised and blanked every reading that cycle), and a defect inside the
    check itself is recorded as unchecked while the cycle's readings go on."""
    monday = dt.date(2026, 11, 3)
    for name, bad in (("zero", 0.0), ("nan", float("nan"))):
        rig = Rig(tmp_path / name, bt=backtest(ELIGIBLE_CALL_5M), history=[_last_minute_of(monday, bad)])
        rig.fire(SPEC_5M, "call", et(10, 5))
        _ctx, intents = rig.cycle(et(10, 5, 20))
        assert rig.rt.cycle.error is None and len(intents) == 1, name
        check = rig.rt.cycle.inputs["daily"]["cross_check"]
        assert check["checked"] is False and "not a usable price" in check["reason"], (name, check)
    rig = Rig(tmp_path / "boom", bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", et(10, 5))
    monkeypatch.setattr(live, "_daily_cross_check",
                        lambda rows, minutes: (_ for _ in ()).throw(RuntimeError("x")))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert rig.rt.cycle.error is None and len(intents) == 1
    assert "cross-check itself failed (RuntimeError)" in rig.rt.cycle.inputs["daily"]["cross_check"]["reason"]


def test_a_stalled_minute_feed_read_as_a_quiet_market(tmp_path):
    """A feed that stopped advancing still answers. If the newest closed one-minute bar ended more
    than three minutes ago, in session, the whole bar set is marked stale and every side is refused
    with the reason, instead of a dead feed reading as a market with nothing to say."""
    at = et(10, 30, 20)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.cycle(at, stage=Stage(series=live_series(at - dt.timedelta(minutes=10))))
    assert "ended 600s ago" in rig.mods.bars.calls[0][3]
    assert "ended" in rig.rt.cycle.inputs["minutes"]["stale"]
    rig.rt.cycle = None
    rig.cycle(at + dt.timedelta(minutes=1), stage=Stage(series=live_series(at + dt.timedelta(minutes=1))))
    assert rig.mods.bars.calls[1][3] is None, "a fresh feed was marked stale"
    # the edge: 180 s is current, 181 s is not
    for lag, expect_stale in ((180, False), (181, True)):
        rig2 = Rig(tmp_path / f"lag{lag}")
        newest_end = at - dt.timedelta(seconds=lag)
        series = live_series(newest_end + dt.timedelta(minutes=0))
        rig2.cycle(at, stage=Stage(series=series))
        assert (rig2.mods.bars.calls[0][3] is not None) is expect_stale, lag


def test_the_strategy_space_read_outside_the_session(tmp_path):
    """Signals act in session only. A cycle at 20:00, on a Saturday or before the open reads nothing
    (no indicator is run all night) and says why; the last in-session view stays and ages."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    for at, why in ((et(20, 0), "outside the regular session"),
                    (et(9, 29, 59), "outside the regular session"),
                    (et(16, 0), "outside the regular session"),
                    (et(11, 0, day=dt.date(2026, 11, 7)), "the exchange is closed today")):
        rig.rt.cycle = None
        rig.rt.readings(at, rig.ctx(at))
        assert rig.rt.cycle.note == why, (at, rig.rt.cycle.note)
    assert rig.signals.evaluated == []
    rig.rt.cycle = None
    rig.rt.readings(et(9, 30, 0), rig.ctx(et(9, 30, 0)))
    assert rig.rt.cycle.note is None or "Webull" in rig.rt.cycle.note, "the open itself is in session"


def test_a_naive_cycle_clock_reached_the_readings_stage(tmp_path):
    """A naive timestamp is an error, not a guess at a zone."""
    rig = Rig(tmp_path)
    with pytest.raises(ValueError):
        rig.rt.readings(dt.datetime(2026, 11, 4, 10, 5), rig.ctx(et(10, 5)))


# =================================================================================== intents
def test_the_intent_had_no_strategy_space_tag(tmp_path):
    """The intent is tagged so the learning loop, the promotion gate, the fire log and the ledger can
    grade this path on its own, and it carries the evidence that earned it."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    (intent,) = intents
    meta = intent.meta
    assert meta["strategy"] == meta["carried_by"] == meta["event_class"] == "strategy_space"
    info = meta["strategy_space"]
    key = fire_log_mod.signal_key(Fire("S-RSI30M5", "call", bar_end))
    assert info["strategy_id"] == "S-RSI30M5" and info["side"] == "call"
    assert info["signal_key"] == key == meta["signal_key"]
    assert info["tier"] == "underlying" and info["n"] == 60
    assert info["bar_end"] == bar_end.isoformat()
    assert info["score"] > 0.0 and meta["factors"] == {"strategy_space": info["score"]}
    # RAW-FEATURE-CAPTURE-SS, 8 Nov 2026: the raw Fire/SideEvidence reading this pick was earned
    # by, for tbot.learning.shadow._decision_features to flatten into shadow_decision_features'
    # ss_* columns -- read straight off `fire`/`evidence`, never re-derived.
    assert info["strength"] == pytest.approx(1.0), "rig.fire()'s default Fire.strength"
    assert isinstance(info["bound"], float) and isinstance(info["mean"], float) \
        and isinstance(info["sd"], float), "SideEvidence's own bound/mean/sd must survive, not just score/n"
    assert meta["confidence"] == pytest.approx(0.55) and meta["confidence"] <= \
        ctx.result.level.confidence_ceiling
    assert intent.legs[0].quote.right == "C" and intent.quantity == 1
    assert intent.limit_price == pytest.approx(2.02)
    assert intent.profit_target == pytest.approx(
        candidate("C").friction * ctx.config["target_friction_multiple"])
    json.dumps(meta, allow_nan=False)           # stored whole as JSON by the ledger
    assert rig.rt.last_pick["occ"] == intent.legs[0].quote.occ_symbol
    assert rig.rt.last_no_pick is None
    from tbot.learning.promotion import ALL_PATHS, path_of
    from tbot.shadow_learning.strategy_space.live import STRATEGY
    assert STRATEGY == "strategy_space" and path_of(meta) == "strategy_space"
    assert "strategy_space" in ALL_PATHS


def test_a_put_signal_bought_a_call(tmp_path):
    """The gallery's long entry buys a call and its declared mirror a put, each its own hypothesis."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_PUT_5M))
    rig.fire(SPEC_5M, "put", et(10, 5))
    _ctx, (intent,) = rig.cycle(et(10, 5, 20))
    assert intent.legs[0].quote.right == "P"
    assert intent.meta["strategy_space"]["side"] == "put"


def test_it_bought_an_insufficient_side(tmp_path):
    """A side below the sample floor is reported as insufficient and never bought; a side whose lower
    bound is not above zero is NEGATIVE and never bought. Only ELIGIBLE sides order."""
    rig = Rig(tmp_path, bt=backtest(TOO_FEW_CALL_D, LOSING_PUT_D))
    rig.fire(SPEC_D, "call", et(16, 0, day=dt.date(2026, 11, 3)))
    _ctx, intents = rig.cycle(et(9, 50))
    assert intents == []
    assert "INSUFFICIENT" in rig.rt.last_no_pick and "n=12" in rig.rt.last_no_pick
    rig = Rig(tmp_path / "neg", bt=backtest(TOO_FEW_CALL_D, LOSING_PUT_D))
    rig.fire(SPEC_D, "put", et(16, 0, day=dt.date(2026, 11, 3)))
    _ctx, intents = rig.cycle(et(9, 50))
    assert intents == [] and "NEGATIVE" in rig.rt.last_no_pick
    # a side the evidence file has never heard of is NO_EVIDENCE, not a pass
    rig = Rig(tmp_path / "none", bt=backtest())
    rig.fire(SPEC_5M, "call", et(10, 5))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert intents == [] and "NO_EVIDENCE" in rig.rt.last_no_pick


def test_a_missing_evidence_file_was_an_error_instead_of_a_status(tmp_path):
    """The evidence file may be absent (day one). That is a visible status, never an exception, and
    it orders nothing: every side is NO_EVIDENCE and the reason says why."""
    real = live.StrategySpaceRuntime(tmp_path, modules=modules(FakeSignals()),
                                     evidence_path=tmp_path / "nope" / "backtest.json")
    assert real.evidence.get().status == "missing"
    rig = Rig(tmp_path / "rig")
    rig.rt._evidence = real.evidence
    rig.fire(SPEC_5M, "call", et(10, 5))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert intents == [] and rig.rt.cycle.error is None
    view = rig.rt.view_document(rig.ctx(et(10, 5, 20)), rig.rt.cycle)
    assert view["evidence"]["status"] == "missing" and "no backtest file" in view["evidence"]["note"]
    side = view["boxes"][0]["sides"]["call"]["evidence"]
    assert side["status"] == "NO_EVIDENCE" and "no backtest file" in side["note"]


def test_it_bought_while_a_strategy_space_lot_was_open(tmp_path):
    """One strategy-space position at a time. The lot is found through the BOOK (the contract and
    the fill instant), so it holds across a restart; another strategy's lot does not count."""
    bar_end = et(10, 5)
    bought_at = et(9, 50)
    mine = position("TSLA261120C00402000", bought_at)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), positions=[mine])
    rig.rt.lots.note_entry(mine.occ_symbol, bought_at, side="call", qty=1, signal_key="k")
    rig.fire(SPEC_5M, "call", bar_end)
    _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == []
    assert "already open" in rig.rt.last_no_pick and "one at a time" in rig.rt.last_no_pick
    # the drive's lot in the same book is not a strategy-space lot: the order goes out
    other = Rig(tmp_path / "other", bt=backtest(ELIGIBLE_CALL_5M),
                positions=[position("TSLA261120P00398000", bought_at)])
    other.fire(SPEC_5M, "call", bar_end)
    _ctx, intents = other.cycle(bar_end + dt.timedelta(seconds=20))
    assert len(intents) == 1
    # and once the lot is gone from the book the strategy may buy again
    mine_gone = Rig(tmp_path / "gone", bt=backtest(ELIGIBLE_CALL_5M), positions=[])
    mine_gone.rt.lots.note_entry(mine.occ_symbol, bought_at, side="call", qty=1, signal_key="k")
    mine_gone.fire(SPEC_5M, "call", bar_end)
    assert len(mine_gone.cycle(bar_end + dt.timedelta(seconds=20))[1]) == 1


def test_an_unreadable_book_let_a_second_lot_open(tmp_path):
    """Unknown is not zero: a book that cannot be read is treated as holding a strategy-space lot."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.state.portfolio = SimpleNamespace(open_positions=None)          # iterating None raises
    rig.fire(SPEC_5M, "call", et(10, 5))
    _ctx, intents = rig.cycle(et(10, 5, 20))
    assert intents == [] and "already open" in rig.rt.last_no_pick


def test_it_bought_twice_on_one_fire_across_a_restart(tmp_path):
    """The fire log is a file. A new process over the same data directory knows the fire was
    bought (even if the in-memory lot book is empty) and does not buy it again; a damaged log blocks
    every order rather than risking a duplicate."""
    bar_end = et(10, 5)
    first = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    first.fire(SPEC_5M, "call", bar_end)
    _ctx, (intent,) = first.cycle(bar_end + dt.timedelta(seconds=20))
    # the engine filled it; the ledger hook notes it
    order = SimpleNamespace(
        intent=intent, fills=[SimpleNamespace(occ_symbol=intent.legs[0].quote.occ_symbol,
                                              quantity=1, filled_at=bar_end + dt.timedelta(seconds=25),
                                              venue="sim")])
    first.rt.note_order(order)
    # a restart: a NEW runtime over the same directory, an empty book, the same fire visible
    again = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    again.fire(SPEC_5M, "call", bar_end)
    _ctx, intents = again.cycle(bar_end + dt.timedelta(seconds=80))
    assert intents == [], "the same fire was bought twice across a restart"
    assert again.rt.cycle.expired[0][1] == "already taken"
    # a damaged fire log blocks everything (reading damage as "not yet bought" costs a duplicate)
    (tmp_path / "strategy_space" / "fires.json").write_text("{ this is not json")
    broken = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    broken.fire(SPEC_5M, "call", bar_end + dt.timedelta(minutes=5))
    assert broken.cycle(bar_end + dt.timedelta(minutes=5, seconds=20))[1] == []


def test_a_filled_strategy_space_entry_was_not_noted_in_the_log(tmp_path):
    """After a fill the ledger hook writes the fire log (so this signal is never taken again and the
    day's count moves) and the lot book (so a second position is not opened). A sale, another
    strategy's fill and a fill with no timezone are ignored without raising."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    _ctx, (intent,) = rig.cycle(bar_end + dt.timedelta(seconds=20))
    occ = intent.legs[0].quote.occ_symbol
    filled_at = bar_end + dt.timedelta(seconds=25)

    def order_of(meta, qty=1, at=filled_at):
        return SimpleNamespace(intent=SimpleNamespace(meta=meta),
                               fills=[SimpleNamespace(occ_symbol=occ, quantity=qty, filled_at=at,
                                                      venue="sim")])

    rig.rt.note_order(order_of({"strategy": "opening_drive"}))
    rig.rt.note_order(order_of({**intent.meta, "exit": True}, qty=-1))
    rig.rt.note_order(order_of(intent.meta, at=filled_at.replace(tzinfo=None)))
    assert rig.rt.fire_log.fires_on(DAY) == 0 and rig.rt.lots.lots == {}
    rig.rt.note_order(order_of(intent.meta))
    key = intent.meta["signal_key"]
    assert rig.rt.fire_log.has_taken(key) and rig.rt.fire_log.fires_on(DAY) == 1
    assert len(rig.rt.lots.lots) == 1
    rig.rt.note_order(order_of(intent.meta))                           # a fill reported twice
    assert rig.rt.fire_log.fires_on(DAY) == 1 and len(rig.rt.lots.lots) == 1
    rig.rt.note_order(SimpleNamespace(intent=None, fills=None))        # garbage never raises
    # the lot is now OPEN in a book that holds it
    rig.state.portfolio = Book([position(occ, filled_at)])
    assert rig.rt.lots.open_position(rig.state.portfolio) == occ


def test_the_fire_cap_was_ignored(tmp_path):
    """The day's cap counts entry FILLS from the fire log; at the cap nothing is bought, and the
    reason names the cap. A cap of zero orders nothing at all while the shadow book keeps going."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"strategy_space_max_fires_per_day": 2})
    for i in range(2):
        rig.rt.fire_log.note_fill(signal_key=f"S-X|call|{i}", occ="TSLA261120C00402000",
                                  filled_at=et(9, 40 + i), strategy_id="S-X", side="call")
    rig.fire(SPEC_5M, "call", bar_end)
    _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == [] and "cap is reached (2 of 2)" in rig.rt.last_no_pick
    zero = Rig(tmp_path / "zero", bt=backtest(ELIGIBLE_CALL_5M),
               config={"strategy_space_max_fires_per_day": 0})
    zero.fire(SPEC_5M, "call", bar_end)
    assert zero.cycle(bar_end + dt.timedelta(seconds=20))[1] == []
    below = Rig(tmp_path / "below", bt=backtest(ELIGIBLE_CALL_5M),
                config={"strategy_space_max_fires_per_day": 3})
    below.rt.fire_log.note_fill(signal_key="S-X|call|0", occ="TSLA261120C00402000",
                                filled_at=et(9, 40), strategy_id="S-X", side="call")
    below.fire(SPEC_5M, "call", bar_end)
    assert len(below.cycle(bar_end + dt.timedelta(seconds=20))[1]) == 1


def test_the_shadow_mode_ordered(tmp_path):
    """Mode ``shadow`` evaluates and shadow-tracks every signal and never orders."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"strategy_space_mode": "shadow"})
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == [] and "mode is 'shadow'" in rig.rt.last_no_pick
    rig.rt.after(ctx)
    assert len(rig.rt.shadow.open_trades()) == 1, "shadow mode stopped tracking"


def test_it_ranked_a_contract_the_account_could_not_buy(tmp_path):
    """Rank only what you can buy. The best-ranked fire is a CALL with no contract the account can
    buy (the cost gate, the budget); a PUT ranks lower and has one. The put is bought, and the view
    says why the call was not."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_1M, ELIGIBLE_PUT_5M))
    bar_end = et(10, 5)
    rig.fire(SPEC_1M, "call", bar_end, strength=5.0)            # the better score ...
    rig.fire(SPEC_5M, "put", bar_end)                           # ... and the lower
    rig.candidates["up"] = live._NoContract("no contract: 0 of 40 pass the cost gate")
    _ctx, (intent,) = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intent.meta["strategy_space"]["strategy_id"] == "S-RSI30M5"
    assert intent.legs[0].quote.right == "P"
    skipped = rig.rt.last_pick["skipped"]
    assert len(skipped) == 1 and "S-EMA921M1 call" in skipped[0] and "cost gate" in skipped[0]
    # and with neither side buyable there is no order and every reason is said
    both = Rig(tmp_path / "both", bt=backtest(ELIGIBLE_CALL_1M, ELIGIBLE_PUT_5M))
    both.fire(SPEC_1M, "call", bar_end)
    both.fire(SPEC_5M, "put", bar_end)
    both.candidates["up"] = live._NoContract("no call: over budget")
    both.candidates["down"] = live._NoContract("no put: no two-sided quote")
    assert both.cycle(bar_end + dt.timedelta(seconds=20))[1] == []
    text = both.rt.last_no_pick
    assert "no call: over budget" in text and "no put: no two-sided quote" in text


def test_three_unbuyable_calls_outranked_a_buyable_put(tmp_path):
    """Rank only what you can buy. Three eligible CALL fires outrank an eligible PUT and none of the
    calls has a contract the account can buy. Dropping the whole unbuyable direction at once lets the
    selector reach the put on its second look; dropping one fire at a time ran out of looks (the loop
    is bounded) with the put still unreached and said "the selection did not settle"."""
    bar_end = et(9, 49)
    ev_pullback = side_evidence("S-PULLBACK", "call", mean=60.0)
    ev_daily = side_evidence("S-RSI35D", "put", mean=10.0)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_1M, ELIGIBLE_CALL_5M, ev_pullback, ev_daily))
    rig.fire(SPEC_1M, "call", bar_end, strength=5.0)
    rig.fire(SPEC_5M, "call", bar_end, strength=4.0)
    rig.fire(SPEC_PB, "call", bar_end, strength=3.0)
    rig.fire(SPEC_D, "put", et(16, 0, day=dt.date(2026, 11, 3)))
    rig.candidates["up"] = live._NoContract("no contract: 0 of 40 pass the cost gate")
    _ctx, intents = rig.cycle(et(9, 50))
    assert [f.strategy_id for f in rig.rt.cycle.fires].count("S-PULLBACK") == 1
    assert len(rig.rt.cycle.fires) == 4, "the scene must put four eligible fires in their windows"
    assert len(intents) == 1, rig.rt.last_no_pick
    assert intents[0].legs[0].quote.right == "P"
    assert intents[0].meta["strategy_space"]["strategy_id"] == "S-RSI35D"
    skipped = rig.rt.last_pick["skipped"]
    assert len(skipped) == 1 and "cost gate" in skipped[0]


@pytest.fixture
def real_selection(monkeypatch):
    """The opening drive's contract selection with its pricing helpers scripted, so a test can read
    what the strategy space PASSES it. The runtime's own ``_select`` runs for real: it imports these
    names inside the method, so patching the home modules is what it sees."""
    calls: list[SimpleNamespace] = []

    def select_contract(snapshot, reading, **kwargs):
        calls.append(SimpleNamespace(direction=reading.direction, **kwargs))
        wanted = "C" if reading.direction == "up" else "P"
        return next((q for q in snapshot.quotes if q.right == wanted), None)

    monkeypatch.setattr("tbot.compute.contract_selection.select_contract", select_contract)
    monkeypatch.setattr("tbot.compute.contract_selection.drive_budget", lambda *a, **k: 100.0)
    monkeypatch.setattr("tbot.risk.portfolio.affordable_cap", lambda *a, **k: 100.0)
    monkeypatch.setattr("tbot.compute.repricer.reprice",
                        lambda q, **k: SimpleNamespace(theo=q.mid, quote=q))
    monkeypatch.setattr(
        "tbot.compute.marketview.entry_limit",
        lambda rp, mark, max_cost=None: SimpleNamespace(
            price=rp.quote.ask, basis="recorded ask", recorded=rp.quote.ask, shift=0.0))
    return calls


def _real_selection_rig(tmp_path, **kw):
    rig = Rig(tmp_path, **kw)
    del rig.rt._candidate                     # the runtime's own contract selection, not the stand-in
    return rig


def test_the_real_order_picked_a_contract_the_book_already_held_or_the_engine_would_refuse(
        tmp_path, real_selection):
    """A real order must not pick what the engine will refuse: the contracts the book already holds
    (R2 would refuse the second lot) and the contracts in their re-buy cool-off (the entry loop would
    refuse them and the cycle would end on a certain refusal while the next best sat unexamined). The
    runtime hands both to the drive's selection for a REAL order and neither for a shadow trade or the
    page's possible buy, which ask the pure book question."""
    from tbot.engine import CoolOff

    held = position("TSLA261120P00398000", et(9, 40))
    rig = _real_selection_rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), positions=[held])
    rig.fire(SPEC_5M, "call", et(10, 5))
    at = et(10, 5, 20)
    ctx = rig.ctx(at)
    ctx.result.cooled_off = {"TSLA261120C00410000": CoolOff(kind="profit", free_at=at, detail="sold flat")}
    rig.rt.readings(at, ctx)
    intents = rig.rt.intents(ctx)
    assert len(intents) == 1, rig.rt.last_no_pick
    (order_call,) = real_selection
    assert order_call.direction == "up"
    assert order_call.held == frozenset({"TSLA261120P00398000"}), order_call.held
    assert order_call.cooled_off == {"TSLA261120C00410000": ctx.result.cooled_off["TSLA261120C00410000"]}
    real_selection.clear()
    rig.rt.after(ctx)
    assert real_selection, "the after-stage priced nothing"
    for shadow_call in real_selection:
        assert shadow_call.held is None and shadow_call.cooled_off is None, shadow_call.direction


def test_the_order_carried_the_quote_age_at_ingest_not_zero(tmp_path, real_selection):
    """R9 refuses a stale quote on the number the ORDER carries. The strategy space builds the order
    from the per-contract age (``ChainSnapshot.quote_age_for``: the worse of the book's age and the
    venue's stamp on that contract), read once in the selection so the order, the risk probe and the
    page are judged on one number. A hard-coded zero would pass every stale quote."""
    at = et(10, 5, 20)
    rig = _real_selection_rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", et(10, 5))
    ctx = rig.ctx(at)
    stale = dataclasses.replace(quote("C"), quoted_at=at - dt.timedelta(seconds=1500))
    snap = snapshot_at(at, [stale, quote("P", strike=398.0)])
    ctx = dataclasses.replace(ctx, snapshot=snap)
    rig.rt.readings(at, ctx)
    (intent,) = rig.rt.intents(ctx)
    assert snap.quote_age_for(stale) == pytest.approx(1500.0)
    assert intent.quote_age_s == pytest.approx(1500.0), "the order did not carry the contract's age"
    assert ctx.config["max_chain_staleness_s"] == 1200 and intent.quote_age_s > 1200, \
        "R9's limit would pass this order on a zero"
    # and the page's blocker reads the same number through the risk probe
    seen = []
    rig.rt.probes.risk_check = lambda order, now, snapshot: seen.append(order.quote_age_s) or "R9"
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert seen and seen[0] == pytest.approx(1500.0)
    assert "R9" in trade.would_be_blocked_by


def test_the_best_ranked_fire_lost_to_a_lower_one(tmp_path):
    """Both eligible: the selector's own order decides (the higher score), not first-seen order."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M, ELIGIBLE_PUT_5M))
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    rig.signals.script["S-RSI30M5"] = (fired(SPEC_5M, "call", bar_end), fired(SPEC_5M, "put", bar_end))
    _ctx, (intent,) = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intent.meta["strategy_space"]["side"] == "put", "the put has the higher score (mean 30)"


def test_a_different_fire_on_the_same_contract_and_limit_was_swallowed_silently(tmp_path):
    """The engine's idempotency key ignores the proposer: the same session, contract, size and limit
    returns the order already filled and books NOTHING. A second, different fire reaching the same
    contract at the same limit would be sent, handed the old order back and counted as nothing,
    silently. It is refused here, by name, and the view says why (``last_no_pick``)."""
    bar_end = et(10, 5)
    occ = quote("C").occ_symbol
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M),
              booked=[f"entry|{DAY}|{occ}:BUY:1|1|2.02#0:0:1"])
    rig.rt.probes.entry_key = (
        lambda intent, now: f"entry|{now.astimezone(ET).date()}|"
        f"{intent.legs[0].quote.occ_symbol}:BUY:{intent.legs[0].ratio}|{intent.quantity}|"
        f"{intent.limit_price:.2f}#0")
    rig.fire(SPEC_5M, "call", bar_end)
    _ctx, intents = rig.cycle(bar_end + dt.timedelta(seconds=20))
    assert intents == []
    text = rig.rt.last_no_pick
    assert "already filled today" in text and occ in text and "$2.02" in text, text
    # a different LIMIT is a different decision: the order goes out
    rig2 = Rig(tmp_path / "other-limit", bt=backtest(ELIGIBLE_CALL_5M),
               booked=[f"entry|{DAY}|{occ}:BUY:1|1|2.40#0:0:1"])
    rig2.rt.probes.entry_key = rig.rt.probes.entry_key
    rig2.fire(SPEC_5M, "call", bar_end)
    assert len(rig2.cycle(bar_end + dt.timedelta(seconds=20))[1]) == 1
    # a probe that raises refuses the order rather than sending it on a guess
    rig3 = Rig(tmp_path / "boom", bt=backtest(ELIGIBLE_CALL_5M), booked=["x"])

    def boom(intent, now):
        raise RuntimeError("no key")

    rig3.rt.probes.entry_key = boom
    rig3.fire(SPEC_5M, "call", bar_end)
    assert rig3.cycle(bar_end + dt.timedelta(seconds=20))[1] == []
    assert "pre-check failed" in rig3.rt.last_no_pick


def test_the_ladder_and_the_data_quality_gates_were_skipped(tmp_path):
    """The same gates as MACD/RSI: the capability ladder sizes the order (a level that sizes it to
    zero orders nothing) and a cycle with no data-quality assessment, or one too low to price a
    trade, orders nothing."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    for view, why in ((SimpleNamespace(accuracy=None, vols={}, surface=None, asof=DAY,
                                       mark=lambda o: None), "no data-quality assessment"),
                      (view_stub(tradeable=False), "too low to price a trade")):
        assert rig.rt.intents(dataclasses.replace(ctx, view=view)) == []
        assert why in rig.rt.last_no_pick, (why, rig.rt.last_no_pick)
    assert len(rig.rt.intents(ctx)) == 1


# ==================================================================================== after
def test_the_shadow_book_stopped_updating_when_the_engine_did_not_call_propose(tmp_path):
    """The engine returns before the proposer on a halt, a degraded level, the flatten window and a
    cool-off. The after-stage runs on EVERY in-session cycle anyway: it opens a shadow trade for the
    fire (no proposer ever ran) and, a cycle later, steps it through the real exit ladder. Without it
    the shadow book would stop exactly when the bot stops trading (the 2 Nov failure)."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)                 # NO call to rig.rt.intents: the proposer never ran
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.strategy_id == "S-RSI30M5" and trade.side == "call"
    assert trade.entry_ask == pytest.approx(2.02) and trade.contract == quote("C").occ_symbol
    assert trade.would_be_blocked_by is None or isinstance(trade.would_be_blocked_by, str)
    assert rig.rt.shadow.state_for(trade) is not None
    # a later cycle, still no proposer: the open trade is looked at (the ladder is asked)
    asked = []
    real = rig.mods.exit_decision

    def spy(trade, **kw):
        asked.append((trade.strategy_id, kw["at"]))
        return real(trade, **kw)

    rig.mods.exit_decision = spy
    later = at + dt.timedelta(seconds=60)
    ctx2 = rig.ctx(later)
    rig.rt.cycle = None
    rig.rt.readings(later, ctx2)
    rig.rt.after(ctx2)
    assert asked and asked[0][0] == "S-RSI30M5", "the open shadow trade was not stepped"
    # the same fire seen again opens no second trade
    assert len(rig.rt.shadow.open_trades()) + len(rig.rt.shadow.closed_trades()) == 1


def test_a_shadow_trade_for_a_side_that_could_not_be_bought_was_opened_anyway(tmp_path):
    """"A side with no affordable contract that passes the cost gate opens no shadow trade, and the
    box says why." (docs/strategy-space.md section 6)."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest())
    rig.fire(SPEC_5M, "call", bar_end)
    rig.candidates["up"] = live._NoContract("no contract: 0 of 40 pass the cost gate")
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    assert rig.rt.shadow.open_trades() == []
    view = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    box = next(b for b in view["boxes"] if b.get("strategy_id") == "S-RSI30M5")
    assert "no shadow trade opened" in box["sides"]["call"]["shadow"]["note"]
    assert "cost gate" in box["sides"]["call"]["shadow"]["note"]


def test_a_stale_chain_priced_a_shadow_trade_as_evidence(tmp_path):
    """A shadow entry on a chain older than the engine's staleness limit is opened but FLAGGED, and a
    flagged trade is never evidence (section 6)."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(), config={"max_chain_staleness_s": 120})
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    old = ctx.snapshot.ingest_ts - dt.timedelta(seconds=600)
    ctx = dataclasses.replace(ctx, snapshot=dataclasses.replace(ctx.snapshot, ingest_ts=old,
                                                                snapshot_ts=old))
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.stale_quotes is True


def _fake_exit_engine():
    """The three engine objects ``tbot.app._strategy_space_exit_context`` reads."""
    return SimpleNamespace(
        _minute_sigma=SimpleNamespace(sigma_1m=lambda: (None, 0)),
        _trend_closes=lambda at: ([], "no chart"),
        spot_trail=SimpleNamespace(trend=lambda at: None))


def test_a_book_the_fetch_had_not_replaced_closed_a_shadow_trade_as_evidence(tmp_path):
    """The chain fetch fails from the second cycle on; ``engine.last_snapshot`` is replaced only by a
    real fetch, so the after-stage is handed the SAME old book every sixty seconds. Every age the
    ladder read was the age at ingest, so the one-hour time rung sold on a bid that was an hour old
    and the trade still counted as evidence (docs/strategy-space.md section 6: a trade on stale
    quotes is flagged and excluded). The faithful scene: the same book for seventy-four cycles, with
    the REAL exit context, then a fresh book. Nothing may be sold on the old one; the trade is
    flagged the moment a cycle has no new book; and the sale that follows the recovery is not
    evidence either."""
    from tbot.app import _strategy_space_exit_context

    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    engine = _fake_exit_engine()
    rig.rt.probes.exit_context = lambda q, snap, at: _strategy_space_exit_context(engine, q, snap, at)
    rig.fire(SPEC_5M, "call", bar_end)
    at1 = bar_end + dt.timedelta(seconds=20)
    ctx1 = rig.ctx(at1)
    s0 = ctx1.snapshot
    rig.rt.readings(at1, ctx1)
    rig.rt.after(ctx1)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.stale_quotes is False and rig.rt.shadow.state_for(trade).saw_stale is False
    for k in range(1, 75):
        at = at1 + dt.timedelta(seconds=60 * k)
        rig.rt.cycle = None
        ctx = dataclasses.replace(rig.ctx(at), snapshot=s0)           # the SAME object, k minutes old
        rig.rt.readings(at, ctx)
        rig.rt.after(ctx)
        if k == 1:
            assert rig.rt.shadow.state_for(trade).saw_stale is True, \
                "the first cycle without a new book did not flag the trade"
    assert rig.rt.shadow.closed_trades() == [], \
        "a shadow trade was closed on a book the chain fetch had not replaced"
    assert [t for t in rig.rt.shadow.open_trades()] == [trade]
    reasons = rig.rt.shadow.state_for(trade).stale_why
    assert reasons and "not replaced" in reasons[0], reasons
    # the fetch recovers: the ladder reads a FRESH bid and sells on its time rung; the trade carries the flag
    at = at1 + dt.timedelta(minutes=75)
    rig.rt.cycle = None
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (done,) = rig.rt.shadow.closed_trades()
    assert done.exit_reason == "time" and done.stale_quotes is True


def test_a_book_from_the_last_cycle_sold_a_shadow_trade_inside_the_ladders_age_gate(tmp_path):
    """The ladder's own gate (30 s) is not enough on its own. A fetch that takes forty seconds leaves
    the PREVIOUS cycle's book only twenty seconds older than this cycle's start, young enough for
    the gate, and still not this cycle's market. The trade is one the time rung wants to sell (seventy
    five minutes held); on that book nothing is sold and the trade is flagged."""
    from tbot.app import _strategy_space_exit_context

    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    engine = _fake_exit_engine()
    rig.rt.probes.exit_context = lambda q, snap, at: _strategy_space_exit_context(engine, q, snap, at)
    rig.fire(SPEC_5M, "call", bar_end)
    at1 = bar_end + dt.timedelta(seconds=20)
    ctx1 = rig.ctx(at1)
    rig.rt.readings(at1, ctx1)
    rig.rt.after(ctx1)
    (trade,) = rig.rt.shadow.open_trades()
    at2 = at1 + dt.timedelta(minutes=75)
    kept = snapshot_at(at2 - dt.timedelta(seconds=20), [quote("C"), quote("P", strike=398.0)])
    rig.rt.cycle = None
    ctx2 = dataclasses.replace(rig.ctx(at2), snapshot=kept)
    rig.rt.readings(at2, ctx2)
    rig.rt.after(ctx2)
    assert rig.rt.shadow.closed_trades() == [], "a trade was sold on a book from the previous cycle"
    assert rig.rt.shadow.state_for(trade).saw_stale is True
    # the control: the same trade, the same hour, a book taken at the cycle's start is sold
    at3 = at2 + dt.timedelta(seconds=60)
    rig.rt.cycle = None
    ctx3 = rig.ctx(at3)
    rig.rt.readings(at3, ctx3)
    rig.rt.after(ctx3)
    (done,) = rig.rt.shadow.closed_trades()
    assert done.exit_reason == "time" and done.exit_bid == pytest.approx(2.00)


def test_the_flag_was_written_to_disk_when_a_book_was_not_replaced(tmp_path):
    """The flag is state of the trade, written to the book's file with the next change, so a restart
    during the outage keeps it (a restart flags an open trade as well)."""
    from tbot.app import _strategy_space_exit_context

    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    engine = _fake_exit_engine()
    rig.rt.probes.exit_context = lambda q, snap, at: _strategy_space_exit_context(engine, q, snap, at)
    rig.fire(SPEC_5M, "call", bar_end)
    at1 = bar_end + dt.timedelta(seconds=20)
    ctx1 = rig.ctx(at1)
    rig.rt.readings(at1, ctx1)
    rig.rt.after(ctx1)
    at2 = at1 + dt.timedelta(seconds=60)
    rig.rt.cycle = None
    ctx2 = dataclasses.replace(rig.ctx(at2), snapshot=ctx1.snapshot)
    rig.rt.readings(at2, ctx2)
    rig.rt.after(ctx2)
    lines = [json.loads(x) for x in (tmp_path / "strategy_space" / "shadow.jsonl").read_text().splitlines()]
    assert lines[-1]["state"]["saw_stale"] is True and lines[-1]["state"]["stale_why"], lines[-1]


@pytest.mark.parametrize("age_s", [45, 100, 840])
def test_an_entry_was_priced_off_a_book_that_had_not_been_replaced(tmp_path, age_s):
    """The entry flag read ``max_chain_staleness_s`` (1,200 s shipped) against the book's age at
    ingest, so a book ingested fourteen minutes earlier, or one cycle earlier, priced a shadow entry
    that counted as evidence. A book that this cycle's fetch did not replace is flagged at any age,
    and the page's possible buy is not priced off it. 45 and 100 s are inside two cycles."""
    bar_end = et(10, 20)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    assert rig.config["max_chain_staleness_s"] == 1200, "this scene is the SHIPPED limit"
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    old = at - dt.timedelta(seconds=age_s)
    ctx = dataclasses.replace(rig.ctx(at), snapshot=snapshot_at(old, [quote("C"), quote("P", strike=398.0)]))
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.stale_quotes is True
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    for side in ("call", "put"):
        assert "occ" not in doc["possible_buys"][side], "a price off a kept book was shown as current"
        assert "not replaced" in doc["possible_buys"][side]["none"]
    assert doc["inputs"]["chain"]["fresh"] is False
    assert doc["inputs"]["chain"]["ingested_at"] == old.isoformat()
    box = next(b for b in doc["boxes"] if b.get("strategy_id") == "S-RSI30M5")
    assert "flagged, not evidence" in box["sides"]["call"]["shadow"]["note"]


def test_a_fresh_book_was_flagged_stale_or_stamped_with_the_wrong_time(tmp_path):
    """The control for the scene above. A book ingested at or after the cycle began is this cycle's:
    its shadow entry is NOT flagged, the page says the chain is fresh, and the possible buy is stamped
    with the time the BOOK was taken (later than the cycle clock here, as a Webull book is: the wall
    clock after the fetch finished), not with the cycle clock."""
    bar_end = et(10, 20)
    at = bar_end + dt.timedelta(seconds=20)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    taken = at + dt.timedelta(seconds=25)
    ctx = dataclasses.replace(rig.ctx(at), snapshot=snapshot_at(taken, [quote("C"), quote("P", strike=398.0)]))
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.stale_quotes is False
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    assert doc["possible_buys"]["call"]["priced_at"] == taken.isoformat()
    assert doc["inputs"]["chain"]["fresh"] is True and doc["inputs"]["chain"]["reason"] is None


def test_a_delayed_book_priced_a_shadow_entry_as_evidence(tmp_path):
    """A book ingested this cycle but declared fifteen minutes old (a delayed feed) is this cycle's
    and still too old to price an entry that counts as evidence: the age rule on its own, which the
    shipped 1,200 s limit did not catch (R9 lets a real order through at that age; evidence needs a
    book of the last two cycles)."""
    bar_end = et(10, 20)
    at = bar_end + dt.timedelta(seconds=20)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at - dt.timedelta(seconds=900), ingest_ts=at,
                         spot=400.0, quotes=[quote("C"), quote("P", strike=398.0)], publisher_stamped=True)
    ctx = dataclasses.replace(rig.ctx(at), snapshot=snap)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    assert trade.stale_quotes is True
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    assert doc["inputs"]["chain"]["fresh"] is False and "900s old" in doc["inputs"]["chain"]["reason"]
    # the engine's own limit still applies when it is the tighter one
    tight = Rig(tmp_path / "tight", bt=backtest(ELIGIBLE_CALL_5M), config={"max_chain_staleness_s": 30})
    tight.fire(SPEC_5M, "call", bar_end)
    young = ChainSnapshot(source="webull_chain", snapshot_ts=at - dt.timedelta(seconds=60), ingest_ts=at,
                          spot=400.0, quotes=[quote("C"), quote("P", strike=398.0)], publisher_stamped=True)
    tctx = dataclasses.replace(tight.ctx(at), snapshot=young)
    tight.rt.readings(at, tctx)
    tight.rt.after(tctx)
    assert tight.rt.shadow.open_trades()[0].stale_quotes is True


def test_a_blocked_shadow_trade_hid_the_rule_that_would_have_stopped_a_real_order(tmp_path):
    """The portfolio rules do not stop a shadow trade, but each trade names what would have stopped a
    real one: a strategy-space limit, an open lot, the cap, an ineligible side, a failing rule."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(TOO_FEW_CALL_D), config={"strategy_space_max_fires_per_day": 1})
    rig.rt.fire_log.note_fill(signal_key="S-X|call|0", occ="TSLA261120C00402000",
                              filled_at=et(9, 40), strategy_id="S-X", side="call")
    mine = position("TSLA261120C00402000", et(9, 40))
    rig.state.portfolio = Book([mine])
    rig.rt.lots.note_entry(mine.occ_symbol, mine.opened_at, side="call", qty=1, signal_key="k")
    rig.rt.probes.risk_check = lambda intent, now, snap: "R16,R17"
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    (trade,) = rig.rt.shadow.open_trades()
    why = trade.would_be_blocked_by
    for part in ("side is NO_EVIDENCE", "a strategy-space lot is open", "fire cap (1 of 1 today)",
                 "portfolio rules: R16,R17"):
        assert part in why, (part, why)
    # a probe that cannot answer is said, never a silent pass
    rig2 = Rig(tmp_path / "p2", bt=backtest(ELIGIBLE_CALL_5M))
    rig2.fire(SPEC_5M, "call", bar_end)
    rig2.rt.probes.risk_check = lambda intent, now, snap: (_ for _ in ()).throw(RuntimeError("x"))
    ctx2 = rig2.ctx(at)
    rig2.rt.readings(at, ctx2)
    rig2.rt.after(ctx2)
    assert "unverified" in rig2.rt.shadow.open_trades()[0].would_be_blocked_by
    # an eligible fire with nothing in the way is not blocked
    rig3 = Rig(tmp_path / "p3", bt=backtest(ELIGIBLE_CALL_5M))
    rig3.fire(SPEC_5M, "call", bar_end)
    rig3.rt.probes.risk_check = lambda intent, now, snap: None
    ctx3 = rig3.ctx(at)
    rig3.rt.readings(at, ctx3)
    rig3.rt.after(ctx3)
    assert rig3.rt.shadow.open_trades()[0].would_be_blocked_by is None


def test_a_bought_fire_was_recorded_as_blocked_by_its_own_lot(tmp_path):
    """The after-stage runs once this cycle's order has filled. The fire that was BOUGHT is the real
    order: its lot, the day's count and the portfolio rules that stand now are its own doing, so its
    shadow trade names no blocker. A fire that was not bought still names what would have stopped it
    (here the open lot and an ineligible side): the fix is not "always none"."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.rt.probes.risk_check = lambda intent, now, snap: "R2"      # the rule that fires once a lot is open
    rig.fire(SPEC_5M, "call", bar_end)                            # eligible: this is the one bought
    rig.fire(SPEC_1M, "call", bar_end)                            # no evidence: not bought
    at = bar_end + dt.timedelta(seconds=20)
    ctx, (intent,) = rig.cycle(at)
    occ = intent.legs[0].quote.occ_symbol
    filled_at = at + dt.timedelta(seconds=1)
    rig.rt.note_order(SimpleNamespace(
        intent=intent, fills=[SimpleNamespace(occ_symbol=occ, quantity=1, filled_at=filled_at,
                                              venue="sim")]))
    rig.state.portfolio = Book([position(occ, filled_at)])           # the book now holds the new lot
    assert rig.rt.lots.open_position(rig.state.portfolio) == occ
    rig.rt.after(ctx)
    by_id = {t.strategy_id: t for t in rig.rt.shadow.open_trades()}
    assert set(by_id) == {SPEC_5M.strategy_id, SPEC_1M.strategy_id}
    assert by_id[SPEC_5M.strategy_id].would_be_blocked_by is None, \
        by_id[SPEC_5M.strategy_id].would_be_blocked_by
    other = by_id[SPEC_1M.strategy_id].would_be_blocked_by
    assert "a strategy-space lot is open" in other and "side is NO_EVIDENCE" in other and "R2" in other
    # an unreadable fire log never reads as "bought": the bought fire is not given a clean record
    rig.rt.fire_log.readable = False
    fire = next(f for f in rig.rt.cycle.fires if f.strategy_id == SPEC_5M.strategy_id)
    assert "a strategy-space lot is open" in rig.rt._blocked_by(ctx, rig.rt.cycle, fire,
                                                                 rig.candidates["up"])


def test_a_fire_was_recorded_twice_in_signal_readings(tmp_path):
    """Each NEW fire is appended once to ``result.signal_readings`` (tag ``strategy_space:<id>``,
    direction up or down, the side's score or ``None`` when it has none, cleared = eligible) and not
    again on the cycles that still see it inside its window. Unknown is not zero: a side with no
    evidence has no score, and the recorder's column is nullable for exactly that."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    rig.fire(SPEC_1M, "put", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    rows = {tag: rest for tag, *rest in ctx.result.signal_readings}
    assert set(rows) == {"strategy_space:S-RSI30M5", "strategy_space:S-EMA921M1"}
    up, down = rows["strategy_space:S-RSI30M5"], rows["strategy_space:S-EMA921M1"]
    assert up[0] == "up" and up[1] > 0.0 and up[2] is True
    assert down == ["down", None, False], "an unknown score was recorded as a confidence of zero"
    later = at + dt.timedelta(seconds=60)
    ctx2 = rig.ctx(later)
    rig.rt.cycle = None
    rig.rt.readings(later, ctx2)
    rig.rt.after(ctx2)
    assert ctx2.result.signal_readings == [], "a fire was recorded again on the next cycle"


def test_the_after_stage_wrote_a_view_outside_the_session(tmp_path):
    """The view is written on in-session cycles only; at 20:00 the file keeps its last in-session
    time and ages visibly instead of being refreshed with nothing."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    path = tmp_path / "strategy_space" / "view.json"
    ctx = rig.ctx(et(20, 0))
    rig.rt.readings(et(20, 0), ctx)
    rig.rt.after(ctx)
    assert not path.exists()
    ctx = rig.ctx(et(10, 0))
    rig.rt.cycle = None
    rig.rt.readings(et(10, 0), ctx)
    rig.rt.after(ctx)
    assert json.loads(path.read_text())["as_of"] == et(10, 0).isoformat()


def test_the_open_shadow_trades_were_left_unwatched_while_the_bar_feed_was_down(tmp_path):
    """The exits of a shadow trade need only the chain. A cycle that read no bars (the Webull book
    down, the clock outside the session) still steps the open trades; a cycle on which the strategy
    space is switched off or the money gate refuses steps nothing, because it does nothing."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    assert len(rig.rt.shadow.open_trades()) == 1
    asked = []
    real = rig.mods.exit_decision
    rig.mods.exit_decision = lambda trade, **kw: asked.append(kw["at"]) or real(trade, **kw)
    down = at + dt.timedelta(seconds=60)
    ctx = rig.ctx(down, stage=Stage(series=None, why="the feed is down"))
    rig.rt.cycle = None
    rig.rt.readings(down, ctx)
    assert rig.rt.cycle.note and rig.rt.cycle.inert is False
    rig.rt.after(ctx)
    assert asked == [down], "the open shadow trade was not stepped while the bar feed was down"
    # but nothing NEW opens on a cycle that read nothing
    rig.fire(SPEC_1M, "put", down)
    assert len(rig.rt.shadow.open_trades()) + len(rig.rt.shadow.closed_trades()) == 1
    # the switch off: nothing is stepped
    off = Rig(tmp_path / "off", bt=backtest(ELIGIBLE_CALL_5M),
              config={"strategy_space_enabled": False})
    off.rt.shadow.open_for(Fire("S-RSI30M5", "call", bar_end), contract=quote("C").occ_symbol,
                           ask=2.02, at=at, blocked_by=None)
    off.mods.exit_decision = lambda trade, **kw: asked.append("off") or None
    ctx = off.ctx(down)
    off.rt.readings(down, ctx)
    assert off.rt.cycle.inert is True
    off.rt.after(ctx)
    assert "off" not in asked


def test_a_possible_buy_from_an_earlier_cycle_was_shown_as_current(tmp_path):
    """The page's possible buys are priced on a cycle and carry that time. A later cycle that reads
    nothing does not keep showing a contract it did not price: it shows why there is none."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    path = tmp_path / "strategy_space" / "view.json"
    at = et(10, 5, 20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    good = json.loads(path.read_text())["possible_buys"]
    assert good["call"]["occ"] == quote("C").occ_symbol and good["call"]["priced_at"] == at.isoformat()
    later = at + dt.timedelta(seconds=60)
    ctx = rig.ctx(later, stage=Stage(series=None, why="the feed is down"))
    rig.rt.cycle = None
    rig.rt.readings(later, ctx)
    rig.rt.after(ctx)
    stale = json.loads(path.read_text())["possible_buys"]
    assert "occ" not in stale["call"] and "no usable Webull one-minute series" in stale["call"]["none"]
    assert "occ" not in stale["put"]


def test_the_last_pick_was_forgotten_on_the_next_quiet_cycle(tmp_path):
    """``last_pick`` is the last order proposed, not this cycle's: a quiet minute after a pick does
    not erase it from the page (``last_no_pick`` says why the minute was quiet)."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    _ctx, (intent,) = rig.cycle(bar_end + dt.timedelta(seconds=20))
    picked = dict(rig.rt.last_pick)
    rig.signals.script.clear()
    rig.rt.cycle = None
    rig.cycle(bar_end + dt.timedelta(seconds=80))
    assert rig.rt.last_pick == picked and picked["occ"] == intent.legs[0].quote.occ_symbol
    assert rig.rt.last_no_pick == "no strategy fired inside its window"


# ==================================================================================== the view
def test_a_nan_reached_view_json(tmp_path):
    """Every NaN or infinity is ``null`` in the written file, and the file parses under a strict
    reader. The bare word ``NaN`` is not JSON and would blank the page."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    poisoned = Reading(strategy_id="S-RSI30M5", side="call", timeframe="5m", bar_end=bar_end,
                       fired=True, refused=None, values={"rsi": math.nan, "ema": math.inf,
                                                         "gap": -math.inf, "ok": 1.5},
                       strength=math.nan, note="")
    rig.signals.script["S-RSI30M5"] = (poisoned, quiet(SPEC_5M, "put"))
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    text = (tmp_path / "strategy_space" / "view.json").read_text()
    assert "NaN" not in text and "Infinity" not in text

    def strict(constant):
        raise AssertionError(f"a non-JSON constant {constant} was written")

    doc = json.loads(text, parse_constant=strict)
    box = next(b for b in doc["boxes"] if b.get("strategy_id") == "S-RSI30M5")
    values = box["sides"]["call"]["reading"]["values"]
    assert values == {"rsi": None, "ema": None, "gap": None, "ok": 1.5}
    assert box["sides"]["call"]["reading"]["strength"] is None
    # and the writer refuses a document it cannot make strict rather than writing a lie
    assert live.write_json_atomic(tmp_path / "x.json", {"a": math.nan, "b": [math.inf]}) is True
    assert json.loads((tmp_path / "x.json").read_text()) == {"a": None, "b": [None]}


def test_a_reader_saw_a_half_written_view(tmp_path, monkeypatch):
    """The page reads ``view.json`` while the bot writes it every minute. The write is a temporary
    file in the same directory and an ``os.replace``: a reader sees the old document or the new one,
    never half of one, and a failed write leaves the old document and no stray temporary file."""
    path = tmp_path / "strategy_space" / "view.json"
    assert live.write_json_atomic(path, {"v": "old", "pad": "x" * 100})
    seen = []
    real_replace = os.replace

    def replace_after_a_read(src, dst):
        # the instant before the swap, the temporary file exists and the live file is still whole
        seen.append((os.path.dirname(src) == os.path.dirname(dst), json.loads(path.read_text())))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace_after_a_read)
    assert live.write_json_atomic(path, {"v": "new", "pad": "y" * 5_000_000})
    assert seen == [(True, {"v": "old", "pad": "x" * 100})], seen
    assert json.loads(path.read_text())["v"] == "new"
    monkeypatch.setattr(os, "replace", real_replace)
    # a hammering reader never sees an undecodable file while the writer runs
    stop = threading.Event()
    failures = []

    def reader():
        while not stop.is_set():
            try:
                json.loads(path.read_text())
            except FileNotFoundError:
                failures.append("missing")
            except ValueError as exc:
                failures.append(str(exc))

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for i in range(40):
            live.write_json_atomic(path, {"v": i, "pad": "z" * 200_000})
    finally:
        stop.set()
        thread.join()
    assert failures == [], failures[:3]
    # a refused write keeps the old file and leaves nothing behind
    monkeypatch.setattr(os, "replace", lambda s, d: (_ for _ in ()).throw(OSError("disk full")))
    assert live.write_json_atomic(path, {"v": "lost"}) is False
    assert json.loads(path.read_text())["v"] == 39
    assert [p.name for p in path.parent.iterdir()] == ["view.json"], "a temporary file was left behind"


def test_a_view_dropped_a_box_or_a_side(tmp_path):
    """The document of section 14.1: one box per catalog entry and per bot strategy, both sides for
    every box that has a strategy, the shadow block per side, the ranking over every side with the
    selector's order first, and the possible buys priced as an order would be."""
    entries = (entry("O15", SPEC_5M), entry("O13", SPEC_D, decision="SAME_AS"),
               entry("O14", None, decision="NA"), entry("WF01", None, decision="METHOD"))
    bots = (BotStrategy(id="BOT-DRIVE", title="Opening drive", logic="...", endpoint="/api/drive",
                        tab="drive"),)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M, TOO_FEW_CALL_D))
    rig.mods.CATALOG, rig.mods.BOT_STRATEGIES = entries, bots
    bar_end = et(10, 5)
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.intents(ctx)
    rig.rt.after(ctx)
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    assert doc["schema"] == 1 and doc["as_of"] == at.isoformat() and doc["market_date"] == str(DAY)
    assert doc["enabled"] is True and doc["mode"] == "act"
    assert [b["id"] for b in doc["boxes"]] == ["O15", "O13", "O14", "WF01", "BOT-DRIVE"]
    kinds = {b["id"]: b["kind"] for b in doc["boxes"]}
    assert kinds["O15"] == "gallery" and kinds["BOT-DRIVE"] == "bot"
    box = doc["boxes"][0]
    assert box["decision"] == "ADAPT" and box["strategy_id"] == "S-RSI30M5" and box["relevance"] == 5
    assert set(box["sides"]) == {"call", "put"}
    call = box["sides"]["call"]
    assert call["reading"]["fired"] is True and call["reading"]["bar_end"] == bar_end.isoformat()
    assert call["evidence"]["status"] == "ELIGIBLE" and call["evidence"]["tier"] == "underlying"
    assert call["evidence"]["n"] == 60
    assert {"open", "closed", "wins", "pnl_sum", "last"} <= set(call["shadow"])
    assert call["shadow"]["open"] == 1
    assert doc["boxes"][1]["sides"]["call"]["evidence"]["status"] == "INSUFFICIENT"   # SAME_AS shows the parent
    assert doc["boxes"][2]["sides"] == {} and doc["boxes"][3]["sides"] == {}
    assert doc["boxes"][4] == {"id": "BOT-DRIVE", "kind": "bot", "title": "Opening drive",
                               "logic": "...", "endpoint": "/api/drive", "tab": "drive"}
    ranking = doc["ranking"]
    assert ranking[0]["strategy_id"] == "S-RSI30M5" and ranking[0]["side"] == "call"
    assert ranking[0]["status"] == "ELIGIBLE" and ranking[0]["fired_now"] is True
    assert len({(r["strategy_id"], r["side"]) for r in ranking}) == len(ranking) == 2 * len(SPECS)
    assert doc["selector"]["cap"] == 6 and doc["selector"]["fires_today"] == 0
    assert doc["selector"]["last_pick"]["strategy_id"] == "S-RSI30M5"
    assert doc["possible_buys"]["call"]["occ"] == quote("C").occ_symbol
    assert doc["evidence"]["status"] == "ok" and doc["evidence"]["git_sha"] == "abc1234"
    assert doc["evidence"]["z"] == 2.77 and doc["evidence"]["hurdle_bp"] == 4.0


def test_the_view_hid_why_nothing_was_read(tmp_path):
    """When the strategy space reads nothing (switched off, a prod profile, the bar book not on) the
    view is still written, says so in ``note`` and shows no live reading, so the page can say why
    and a stale page is never mistaken for a quiet market."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), config={"profile": "prod"})
    ctx = rig.ctx(et(10, 0))
    rig.rt.readings(et(10, 0), ctx)
    rig.rt.after(ctx)
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    assert doc["note"].startswith("money gate:") and doc["selector"]["last_no_pick"] == doc["note"]
    reading = doc["boxes"][0]["sides"]["call"]["reading"]
    assert reading["fired"] is False and reading["refused"].startswith("money gate:")
    assert rig.signals.evaluated == [] and rig.rt.shadow.open_trades() == []


def test_the_evidence_table_was_recomputed_every_cycle(tmp_path, monkeypatch):
    """The gate's table is recomputed only when an input changed: the evidence file, the shadow
    book's closed trades or the gate's numbers. Not on the 390 cycles a day in between."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    calls = []
    real = evidence_mod.table

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)

    rig.mods.table = counting
    for i in range(5):
        at = et(10, 5, 20) + dt.timedelta(minutes=i)
        rig.rt.cycle = None
        rig.rt.readings(at, rig.ctx(at))
    assert len(calls) == 1, f"the table was computed {len(calls)} times"
    rig.config["strategy_space_bound_z"] = 3.0              # a changed gate number recomputes it
    rig.rt.cycle = None
    rig.rt.readings(et(10, 20), rig.ctx(et(10, 20)))
    assert len(calls) == 2
    rig.rt._evidence = FakeEvidence(backtest(ELIGIBLE_CALL_5M))     # a reloaded file does too
    rig.rt.cycle = None
    rig.rt.readings(et(10, 21), rig.ctx(et(10, 21)))
    assert len(calls) == 3


def test_a_slow_stage_was_not_logged(tmp_path, monkeypatch, caplog):
    """Each stage is timed and logs at WARNING when it exceeds two seconds, so a stage creeping
    toward the sixty-second cycle is seen before it costs one."""
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    ticks = iter([0.0, 2.5, 2.5, 2.5, 10.0, 10.1, 10.1, 10.1, 10.1, 10.1])
    monkeypatch.setattr(live.time, "monotonic", lambda: next(ticks, 99.0))
    with caplog.at_level(logging.WARNING, logger="tbot.shadow_learning.strategy_space.live"):
        rig.rt.readings(et(10, 5, 20), rig.ctx(et(10, 5, 20)))
    assert any("readings took" in r.getMessage() and "over the 2s allowance" in r.getMessage()
               for r in caplog.records), [r.getMessage() for r in caplog.records]
    assert live.SLOW_STAGE_S == 2.0


def test_a_daily_fire_looked_actionable_all_day(tmp_path):
    """``fired_now`` means "fired on its latest closed bar", which for a daily bar stays true until
    the next close. The page needs the other fact: may it be acted on NOW (inside its window, not yet
    taken). A daily fire is actionable from 09:45 to 10:00 and at no other time of the day, and the
    reading block and the ranking both say so."""
    bar_end = et(16, 0, day=dt.date(2026, 11, 3))
    for at, expect in ((et(9, 44, 59), False), (et(9, 50), True), (et(10, 0), False), (et(11, 30), False)):
        rig = Rig(tmp_path / f"a{at.isoformat()}", bt=backtest(side_evidence("S-RSI35D", "call")))
        rig.fire(SPEC_D, "call", bar_end)
        ctx = rig.ctx(at)
        rig.rt.readings(at, ctx)
        rig.rt.after(ctx)
        doc = json.loads((tmp_path / f"a{at.isoformat()}" / "strategy_space" / "view.json").read_text())
        box = next(b for b in doc["boxes"] if b.get("strategy_id") == "S-RSI35D")
        reading = box["sides"]["call"]["reading"]
        assert reading["fired"] is True, at
        assert reading["actionable_now"] is expect, (at, reading)
        assert box["sides"]["put"]["reading"]["actionable_now"] is False
        row = next(r for r in doc["ranking"] if (r["strategy_id"], r["side"]) == ("S-RSI35D", "call"))
        assert row["fired_now"] is True and row["actionable_now"] is expect, (at, row)


def test_a_side_note_outlived_its_cycle_with_only_a_clock_time(tmp_path):
    """A box's note ("shadow trade opened on ...", "no shadow trade opened: ...") stays on the page
    until something replaces it, which can be days. It carried only HH:MM, so yesterday's 10:05 read as
    today's. It carries the market date as well."""
    bar_end = et(10, 5)
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    rig.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = rig.ctx(at)
    rig.rt.readings(at, ctx)
    rig.rt.after(ctx)
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    box = next(b for b in doc["boxes"] if b.get("strategy_id") == "S-RSI30M5")
    assert box["sides"]["call"]["shadow"]["note"].startswith("2026-11-04 10:05 shadow trade opened on ")
    refused = Rig(tmp_path / "refused", bt=backtest())
    refused.fire(SPEC_5M, "call", bar_end)
    refused.candidates["up"] = live._NoContract("no contract: 0 of 40 pass the cost gate")
    ctx = refused.ctx(at)
    refused.rt.readings(at, ctx)
    refused.rt.after(ctx)
    doc = json.loads((tmp_path / "refused" / "strategy_space" / "view.json").read_text())
    box = next(b for b in doc["boxes"] if b.get("strategy_id") == "S-RSI30M5")
    assert box["sides"]["call"]["shadow"]["note"].startswith("2026-11-04 10:05 no shadow trade opened")


def test_an_unreadable_fire_log_wrote_a_billion_fires_to_the_page(tmp_path):
    """An unreadable log counts as spent: ``fires_on`` answers 2**30, a number no cap reaches, which is
    right for the gate and wrong for the page (and for the reason a shadow trade would have been
    blocked). The page gets ``null`` and the log's own reason; every fire is refused as taken, with that
    reason, and the blocker names the log, not a count."""
    bar_end = et(10, 5)
    (tmp_path / "strategy_space").mkdir(exist_ok=True)
    (tmp_path / "strategy_space" / "fires.json").write_text("{ this is not json")
    broken = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M))
    broken.fire(SPEC_5M, "call", bar_end)
    at = bar_end + dt.timedelta(seconds=20)
    ctx = broken.ctx(at)
    broken.rt.readings(at, ctx)
    assert broken.rt.fire_log.readable is False
    assert broken.rt.cycle.fires == [] and len(broken.rt.cycle.expired) == 1
    assert "fire log is unreadable" in broken.rt.cycle.expired[0][1]
    assert broken.rt.intents(ctx) == []
    broken.rt.after(ctx)
    doc = json.loads((tmp_path / "strategy_space" / "view.json").read_text())
    assert doc["selector"]["fires_today"] is None
    assert "fires.json" in doc["selector"]["fire_log_unreadable"]
    fire = broken.rt.cycle.fired[0]
    blocked = broken.rt._blocked_by(ctx, broken.rt.cycle, fire, broken.candidates["up"])
    assert "fire log unreadable" in blocked and str(1 << 30) not in blocked
    # a readable log still writes its count
    fine = Rig(tmp_path / "fine", bt=backtest(ELIGIBLE_CALL_5M))
    fine.fire(SPEC_5M, "call", bar_end)
    fctx = fine.ctx(at)
    fine.rt.readings(at, fctx)
    fine.rt.after(fctx)
    assert json.loads((tmp_path / "fine" / "strategy_space" / "view.json").read_text()
                      )["selector"]["fires_today"] == 0


def test_the_seed_from_the_ledger_found_no_lot_after_a_restart(tmp_path):
    """The lot book is in memory, so a restart re-derives it from the ledger: an entry fill whose
    stored meta says ``carried_by == strategy_space`` is a lot, and the fire log learns of a fill
    its file missed. A fill of another strategy, and a sale, add nothing."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE fill (order_id TEXT, qty REAL, filled_at TEXT, contract_id INTEGER);
        CREATE TABLE order_events (order_id TEXT, payload_json TEXT);
        CREATE TABLE option_contract (contract_id INTEGER, occ_symbol TEXT);
    """)
    occ = "TSLA261120C00402000"
    conn.execute("INSERT INTO option_contract VALUES (1, ?)", (occ,))
    when = et(10, 6).astimezone(dt.UTC).isoformat()
    sale = et(10, 40).astimezone(dt.UTC).isoformat()
    meta_mine = {"meta": {"carried_by": "strategy_space", "signal_key": "S-RSI30M5|call|K",
                          "strategy_space": {"strategy_id": "S-RSI30M5", "side": "call",
                                             "signal_key": "S-RSI30M5|call|K"}}}
    for oid, qty, at, payload in (("o1", 1, when, meta_mine),
                                  ("o2", 1, et(10, 7).astimezone(dt.UTC).isoformat(),
                                   {"meta": {"carried_by": "opening_drive"}}),
                                  ("o3", -1, sale, {"meta": {"carried_by": "strategy_space"}})):
        conn.execute("INSERT INTO fill VALUES (?, ?, ?, 1)", (oid, qty, at))
        conn.execute("INSERT INTO order_events VALUES (?, ?)", (oid, json.dumps(payload)))
    rig = Rig(tmp_path)
    assert rig.rt.seed_from_ledger(conn) == 1
    assert rig.rt.seed_from_ledger(conn) == 0, "seeding twice added the lot twice"
    assert rig.rt.fire_log.has_taken("S-RSI30M5|call|K")
    held = Book([position(occ, et(10, 6))])
    assert rig.rt.lots.open_position(held) == occ
    # a broken ledger costs the seed and nothing else
    assert rig.rt.seed_from_ledger(sqlite3.connect(":memory:")) == 0
