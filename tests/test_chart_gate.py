"""CHART-GATE (13 Oct 2026): the opening drive looks at the chart before it buys.

The operator, 13 Oct 2026: "It has to look into the graphs it has to look into graphs and
everything before it makes trade", "whenever you think it is going up and if you think that it's
going down you have to sell it", "We can increase number of trades, right?". The drive fired on
ONE input: the move from the official open clearing +/-0.30% on a one-minute bar. It read no
indicator at all.

What is built (paper account only, off on prod): after the move clears and before a contract is
chosen, the drive reads the five-minute chart from CLOSED bars only and buys only when it agrees
with the move -- (a) the MACD(12,26,9) histogram has the move's sign and has not shrunk against the
previous closed bar, (b) the last closed close is on the move's side of its 20-bar EMA, (c)
RSI(14) is not exhausted (under 75 going up, over 25 going down). A chart that cannot be read
(missing, stale, too short, not a number) REFUSES, with the reason named. A veto never creates a
trade. And one thing is allowed that was not: a re-entry after ten minutes instead of thirty,
only when the gate is on and has just passed.

What this does NOT claim: no chart indicator has been shown to have an edge on this bot's trades
(the repository's own 60-session opening-range study had t=1.58, and its 2,014-session study found
reversal exits worse than a plain hold). The gate is the operator's decision, built so that it can
be measured.

Every test below is named after the mistake it prevents and was proved red by reinstating that
mistake (the commands and outputs are in the hand-off report).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import logging
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

import tbot
import tbot.app as app_mod
from tbot.app import build
from tbot.compute.regime import MIN_BARS, read_regime
from tbot.config import (
    CHART_GATE_PINNED,
    CHART_GATE_RANGES,
    DEFAULTS,
    ENV_RANGES,
    PROD_PINNED,
    load_config,
    standing_rollback_rows,
)
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute import opening_drive as od
from tbot.shadow_learning.compute.opening_drive import (
    CHART_GATE_KEY,
    CHART_REFIRE_GAP_KEY,
    ChartInput,
    OpeningDriveLog,
    chart_agreement,
    read_drive,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.chart_gate_replay import BOOK_SESSIONS, five_minute_series, verdict_at
from tests.chart_gate_tape import NOW, find_cut, spec, tape, wave
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.test_quick_profit_fix_rollback import _Rows, _Table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}
DAY = NOW.date()

KEYS = ("chart_gate_enabled", "chart_gate_mode", "chart_gate_rsi_ceiling",
        "chart_gate_rsi_floor", "chart_gate_ema_period", "drive_refire_gap_chart_agrees_min")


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


# ------------------------------------------------------------------ the drive's own side
def _drive_bars(*, open_px: float = 400.0, last_px: float = 402.0,
                last_at: dt.time = dt.time(10, 0)) -> BarSeries:
    """The five-minute series the drive measures its move on: the 09:30 open and a newest bar.

    Only the first and last carry meaning for the drive (the official open and the newest print).
    """
    bars = [Bar(ts=dt.datetime.combine(DAY, dt.time(9, 30), tzinfo=ET), open=open_px,
                high=open_px, low=open_px, close=open_px, volume=1e6)]
    t = dt.datetime.combine(DAY, dt.time(9, 35), tzinfo=ET)
    end = dt.datetime.combine(DAY, last_at, tzinfo=ET)
    while t < end:
        bars.append(Bar(ts=t, open=open_px, high=open_px, low=open_px, close=open_px,
                        volume=5e5))
        t += dt.timedelta(minutes=5)
    bars.append(Bar(ts=end, open=open_px, high=max(open_px, last_px), low=min(open_px, last_px),
                    close=last_px, volume=5e5))
    return BarSeries("TSLA", "5m", bars)


@pytest.fixture()
def cfg():
    """The shipped paper configuration, one fire a day and the drive's own two-hour horizon.

    ``chart_gate_mode`` is ``veto`` here ON PURPOSE: this file is about the gate that refuses,
    the behaviour of 4453217 and of the one row back (the paper default is ``record``; what that
    does is ``tests/test_chart_gate_record_mode.py``'s subject).
    """
    # Pinned to the 0.30% trigger and thirty-minute base gap this file was written on, ON
    # PURPOSE (13 Oct 2026, DRIVE-TRIGGER): its figures are "+0.50% clears 0.30%" and a chart-
    # agrees gap of ten SHORTENING a base of thirty. What ships is `tests/test_drive_trigger.py`.
    return load_config({}) | {"opening_drive_max_fires_per_day": 1,
                              "opening_drive_end_min": 360.0, "chart_gate_mode": "veto",
                              **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER}


def _read(cfg, chart, *, series=None, now=NOW, log=None, config_over=None):
    config = cfg | (config_over or {})
    return read_drive(now=now, series=series or _drive_bars(), config=config, drive_log=log,
                      venue_is_remote=False, chart=chart)


def _chart(closes, *, until=NOW, source="webull", **kw):
    return ChartInput(tape(closes, until, **kw), source)


# =========================================================================================
# the mistakes the lead named
# =========================================================================================
def test_a_call_was_bought_while_the_chart_was_falling(cfg):
    """+0.50% from the open and the five-minute chart falling: the drive bought the call.

    The chart here has a negative MACD histogram that is moving further against an up move and a
    last close under its 20-bar EMA -- (a) and (b) both fail. The gate must refuse, and say which
    terms failed with their numbers; with the gate OFF the very same inputs fire (the mistake as
    it was). The mirror image (a put into a rising chart) is the same mistake on the other side.
    """
    falling = find_cut("up", ("a", "b"))
    rising = find_cut("down", ("a", "b"))

    # the chart in hand really is what it is claimed to be, from the raw indicators
    (failed, (h1, _h0, e, _r)) = spec(falling, "up")
    assert failed == ("a", "b") and h1 < 0 and falling[-1] < e

    r = _read(cfg, _chart(falling))
    assert r.fires is False and r.direction == "none"
    assert r.chart is not None and r.chart.state == "veto" and r.chart.failed == ("a", "b")
    assert "(a)" in r.why and "(b)" in r.why and "(c)" not in r.why, r.why
    assert f"{h1:+.3f}" in r.why and f"{e:.2f}" in r.why, r.why
    assert "+0.50%" in r.describe()

    # the same inputs, gate off: it fires. That is the mistake being prevented.
    assert _read(cfg, _chart(falling), config_over={CHART_GATE_KEY: False}).fires is True

    # a put into a rising chart
    put = _read(cfg, _chart(rising), series=_drive_bars(last_px=398.0))
    assert put.fires is False and put.chart.state == "veto" and put.chart.direction == "down"
    assert put.chart.failed == ("a", "b")
    assert _read(cfg, _chart(rising), series=_drive_bars(last_px=398.0),
                 config_over={CHART_GATE_KEY: False}).fires is True


def test_the_chart_that_agrees_let_the_move_through(cfg):
    """The counter-case: a chart that agrees on all three terms does not stand in the way, and the
    reading says what it agreed on, with the numbers, in the drive's own ``why``."""
    agree = find_cut("up", ())
    r = _read(cfg, _chart(agree))
    assert r.fires is True and r.direction == "up"
    assert r.chart.state == "pass" and r.chart.failed == ()
    assert "chart agrees" in r.why and "webull" in r.why and "5m" in r.why
    assert "clears +/-0.30%" in r.why, "the drive's own sentence is kept, not replaced"
    # the verdict carries what it was computed from
    rec = r.chart.record()
    assert rec["state"] == "pass" and rec["interval"] == "5m" and rec["source"] == "webull"
    assert rec["bars"] == len(agree) and rec["newest_bar_ts"] is not None
    assert rec["closed_age_s"] == pytest.approx(30.0)    # the 09:55 bar closed at 10:00:00
    for k in ("macd_hist", "macd_hist_prev", "ema", "rsi", "close"):
        assert isinstance(rec[k], float) and math.isfinite(rec[k]), k
    json.dumps(rec)                                         # a record is JSON as it stands


def test_a_buy_acted_on_a_bar_that_had_not_closed(cfg):
    """Signals fire on a bar's close and fill on the next. The bar still forming at the cycle
    clock, and every bar stamped after it, must change nothing -- reading them is the same-bar
    fill in another costume (CLAUDE.md section 5).

    A chart is built that VETOES an up move on its closed bars, and a forming bar is appended
    whose close would turn every term in favour of the move. The gate must read the same
    verdict with and without it. (Mirror: a passing chart and a forming bar that would veto.)
    """
    vetoed = find_cut("up", ("a", "b"))
    base = tape(vetoed, NOW)
    last = base.bars[-1]
    forming = Bar(ts=last.ts + dt.timedelta(minutes=5), open=last.close, high=last.close + 40,
                  low=last.close, close=last.close + 40.0, volume=1.0)
    assert forming.ts + dt.timedelta(minutes=5) > NOW, "the fixture's bar must still be forming"
    future = Bar(ts=forming.ts + dt.timedelta(minutes=5), open=0, high=0, low=0,
                 close=last.close + 80.0, volume=1.0)

    clean = chart_agreement(base, "up", now=NOW, config=load_config({}), source="webull")
    with_forming = chart_agreement(BarSeries("TSLA", "5m", [*base.bars, forming, future]),
                                   "up", now=NOW, config=load_config({}), source="webull")
    assert clean.state == "veto"
    assert with_forming == clean, "a bar that had not closed moved the verdict"
    assert with_forming.newest_ts == last.ts

    # and at the instant that bar HAS closed the verdict may legitimately move
    later = forming.ts + dt.timedelta(minutes=5, seconds=10)
    after = chart_agreement(BarSeries("TSLA", "5m", [*base.bars, forming]), "up",
                            now=later, config=load_config({}), source="webull")
    assert after.newest_ts == forming.ts and after.bars == clean.bars + 1

    # mirror
    passing = find_cut("up", ())
    pbase = tape(passing, NOW)
    plast = pbase.bars[-1]
    crash = Bar(ts=plast.ts + dt.timedelta(minutes=5), open=plast.close, high=plast.close,
                low=plast.close - 60, close=plast.close - 60.0, volume=1.0)
    still = chart_agreement(BarSeries("TSLA", "5m", [*pbase.bars, crash]), "up", now=NOW,
                            config=load_config({}), source="webull")
    assert still.state == "pass" and still.newest_ts == plast.ts


@pytest.mark.parametrize("what", [
    "no_series", "empty", "one_bar", "just_under_the_minimum", "stale_forty_minutes",
    "stale_yesterday_at_ten", "one_minute_series", "nan_close_in_history", "nan_last_close",
    "naive_timestamp", "duplicate_bar", "out_of_order", "hole_before_the_newest",
    "no_chart_input_at_all",
])
def test_an_unreadable_chart_was_read_as_agreement(cfg, what):
    """A chart that cannot be read is not a chart that agrees. Every way of being unreadable
    refuses the entry, names the reason, and is never read as a neutral pass (CLAUDE.md sections
    2 and 3: unknown is not zero; a parse failure is never a trade).

    The control is the same move on a chart that agrees, which fires; each case below is that
    chart made unreadable in one way.
    """
    good = find_cut("up", ())
    assert _read(cfg, _chart(good)).fires is True, "the control must fire"

    series = tape(good, NOW)
    bars = list(series.bars)
    chart: ChartInput | None
    if what == "no_series":
        chart = ChartInput(None, "webull", "the Webull book answered with no bars")
    elif what == "empty":
        chart = ChartInput(BarSeries("TSLA", "5m", []), "webull")
    elif what == "one_bar":
        chart = ChartInput(BarSeries("TSLA", "5m", bars[-1:]), "webull")
    elif what == "just_under_the_minimum":
        chart = ChartInput(BarSeries("TSLA", "5m", bars[-(MIN_BARS - 1):]), "webull")
    elif what == "stale_forty_minutes":
        chart = _chart(good, until=NOW - dt.timedelta(minutes=40))
    elif what == "stale_yesterday_at_ten":
        # yesterday's bars read at 10:05 today: the session has run 35 minutes and printed
        # nothing the chart has seen
        chart = _chart(good, until=dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET))
    elif what == "one_minute_series":
        chart = ChartInput(BarSeries("TSLA", "1m", bars), "webull")
    elif what == "nan_close_in_history":
        bars[40] = dataclasses.replace(bars[40], close=float("nan"))
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "nan_last_close":
        bars[-1] = dataclasses.replace(bars[-1], close=float("nan"))
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "naive_timestamp":
        bars[-1] = dataclasses.replace(bars[-1], ts=bars[-1].ts.replace(tzinfo=None))
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "duplicate_bar":
        chart = ChartInput(BarSeries("TSLA", "5m", [*bars, bars[-1]]), "webull")
    elif what == "out_of_order":
        bars[-1], bars[-2] = bars[-2], bars[-1]
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "hole_before_the_newest":
        del bars[-2]
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    else:
        chart = None

    r = _read(cfg, chart)
    assert r.fires is False, f"{what}: an unreadable chart was read as agreement"
    assert r.chart is not None and r.chart.state == "unreadable", (what, r.chart)
    assert r.chart.failed == (), "an unreadable chart names a cause, not a failed term"
    assert r.chart.record()["state"] == "unreadable"
    assert "chart" in r.why and "could not be read" in r.why, r.why
    assert r.chart.why in r.why

    # and a vetoed or unreadable chart is not the same thing as a chart that is switched off
    off = _read(cfg, chart, config_over={CHART_GATE_KEY: False})
    assert off.fires is True and off.chart is None


def test_the_gate_and_the_replay_read_the_chart_two_ways(tmp_path):
    """A replay that builds its five-minute bars or its indicators differently from the live
    gate says nothing about the gate. The replay's whole path -- one-minute closes, the book's own
    aggregator, ``chart_agreement`` -- must produce, to the last digit, what the gate produces
    from the series the Webull book serves at the same clock.

    Five real sessions of one-minute bars go through a real ``WebullBarBook`` (fake reader); at
    several cycle clocks the book's served five-minute series is compared bar for bar with the
    replay's, and so are both verdicts, in both directions.
    """
    from tbot.data.webull_bars import _SEED_SESSIONS, WebullBarBook
    from tests.test_webull_bar_book import FakeReader

    assert BOOK_SESSIONS == _SEED_SESSIONS, "the replay keeps a different history than the book"

    days = [dt.date(2026, 9, 30), dt.date(2026, 10, 1), dt.date(2026, 10, 2),
            dt.date(2026, 10, 5), dt.date(2026, 10, 6)]
    reader = FakeReader(day=days[0])
    for d in days[1:]:
        reader.truth.update(FakeReader(day=d).truth)
    # a wiggle the fake's straight line lacks, so MACD and RSI have something to say
    reader.truth = {
        ts: dataclasses.replace(b, close=b.close + 0.8 * math.sin(i / 7.0)
                                + 0.3 * math.sin(i / 2.3))
        for i, (ts, b) in enumerate(sorted(reader.truth.items()))}
    book = WebullBarBook(reader)
    config = load_config({})

    compared = 0
    for hh, mm, ss in ((9, 36, 40), (10, 5, 30), (11, 50, 5), (14, 22, 45)):
        at = dt.datetime(2026, 10, 6, hh, mm, ss, tzinfo=ET)
        book.refresh(at)
        served = book.trading_series("5m", at)
        minutes = book.trading_series("1m", at)
        assert served is not None and minutes is not None
        replayed = five_minute_series(minutes.bars, now=at)
        # the replay is given the WHOLE tape, the future included, and must still see only what
        # had closed at the clock: a replay that read a bar the live gate could not is the
        # backtest that invents an edge
        everything = sorted((b for b in reader.truth.values() if b.ts >= minutes.bars[0].ts),
                            key=lambda b: b.ts)
        assert any(b.ts > at for b in everything), "the fixture holds no future minutes"
        assert [b.ts for b in five_minute_series(everything, now=at).bars] == \
               [b.ts for b in served.bars], at
        assert [(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in replayed.bars] == \
               [(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in served.bars], at
        for direction in ("up", "down"):
            live = chart_agreement(served, direction, now=at, config=config, source="webull")
            replay = chart_agreement(replayed, direction, now=at, config=config, source="webull")
            assert replay == live, (at, direction)
            # and the replay's own entry point, the one the ledger replay calls
            assert verdict_at(minutes.bars, at, direction, config) == live, (at, direction)
            compared += live.state != "unreadable"
    assert compared >= 4, "the replay was never compared on a readable chart"


def test_the_faster_refire_ran_with_the_gate_off(cfg):
    """``drive_refire_gap_chart_agrees_min`` (10) is the re-entry gap ONLY when the gate is on and
    has just passed. With the gate off, or on and vetoing, the gap is the old thirty minutes.

    One fire is on record 15 minutes before the cycle, with the move since it a full threshold
    different (so the move condition is not what binds). Fifteen minutes is inside thirty and
    outside ten.
    """
    agree = find_cut("up", ())
    veto = find_cut("up", ("a", "b"))
    config = cfg | {"opening_drive_max_fires_per_day": 15}
    fired_at = NOW - dt.timedelta(minutes=15)

    series = _drive_bars(last_px=402.0)               # +0.50% from the open
    # one fire on record 15 minutes ago at -0.45%: the move since it differs by a full threshold,
    # so the move condition is clear and only the gap can be what binds
    fired = OpeningDriveLog(path=None)
    fired.record(DAY, occ_symbol="TSLA260909P00400000", direction="down", move=-0.0045,
                 at=fired_at)
    assert fired.blocked(DAY, limit=15, move=0.005, now=NOW, min_gap_min=10.0,
                         min_move_change=0.003) is None, "the move condition must be clear"
    assert fired.blocked(DAY, limit=15, move=0.005, now=NOW, min_gap_min=30.0,
                         min_move_change=0.003) is not None

    # gate ON and passing: the ten-minute gap applies, the fire is allowed
    r = _read(config, _chart(agree), series=series, log=fired)
    assert r.fires is True and r.chart.state == "pass", r.why
    # gate ON and vetoing: not allowed, and not by the gap alone
    v = _read(config, _chart(veto), series=series, log=fired)
    assert v.fires is False and v.chart.state == "veto"
    # gate OFF with the very same key at 10: the old thirty minutes, so refused for the gap
    off = _read(config, _chart(agree), series=series, log=fired,
                config_over={CHART_GATE_KEY: False})
    assert off.fires is False and "re-entry needs 30m" in off.why, off.why
    assert off.chart is None
    # the key is read only through the gate: gate ON but the key set to thirty is the old gap
    slow = _read(config, _chart(agree), series=series, log=fired,
                 config_over={CHART_REFIRE_GAP_KEY: 30.0})
    assert slow.fires is False and "re-entry needs 30m" in slow.why

    # 8 minutes after the fire is still inside the ten-minute gap
    recent = OpeningDriveLog(path=None)
    recent.record(DAY, occ_symbol="TSLA260909P00400000", direction="down", move=-0.0045,
                  at=NOW - dt.timedelta(minutes=8))
    early = _read(config, _chart(agree), series=series, log=recent)
    assert early.fires is False and "re-entry needs 10m" in early.why, early.why

    # the daily cap is untouched by the fast gap: the 15th fire has been taken
    capped = OpeningDriveLog(path=None)
    for i in range(15):
        capped.record(DAY, occ_symbol="TSLA260909P00400000", direction="down",
                      move=-0.0045, at=NOW - dt.timedelta(minutes=20 + i))
    full = _read(config, _chart(agree), series=series, log=capped)
    assert full.fires is False and "already fired 15x" in full.why, full.why


# =========================================================================================
# the rule is the brief's, and the gate is only ever a veto
# =========================================================================================
@pytest.mark.parametrize("kw", [
    dict(),
    dict(period=41.0, amp=1.2),
    dict(period=83.0, amp=3.0, drift=0.01),
])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_the_gate_applied_a_rule_other_than_the_one_the_brief_states(kw, direction):
    """Every prefix of three waves, both directions: the gate's failed terms, its pass and the
    numbers it read are exactly what the brief's rule gives from the raw indicators."""
    series = wave(470, **kw)
    config = load_config({})
    seen_pass = seen_fail = 0
    for n in range(210, 471, 3):
        want = spec(series[:n], direction)
        got = chart_agreement(tape(series[:n]), direction, now=NOW, config=config,
                              source="webull")
        assert want is not None
        failed, (h1, h0, e, r) = want
        assert got.failed == failed, (n, got.failed, failed)
        assert got.state == ("pass" if not failed else "veto")
        assert got.macd_hist == pytest.approx(h1) and got.macd_hist_prev == pytest.approx(h0)
        assert got.ema == pytest.approx(e) and got.rsi == pytest.approx(r)
        assert got.bars == n and got.close == series[n - 1]
        seen_pass += not failed
        seen_fail += bool(failed)
    assert seen_pass and seen_fail


def test_a_veto_created_a_trade(cfg):
    """The gate may only remove entries. On the same gap, every scenario in which the gated drive
    fires is one in which the ungated drive fired too -- over every cut of three waves, both
    directions, with and without a fire on record."""
    config = cfg | {"opening_drive_max_fires_per_day": 15,
                    CHART_REFIRE_GAP_KEY: 30.0}          # the gap held equal, so only the veto differs
    fired = OpeningDriveLog(path=None)
    fired.record(DAY, occ_symbol="TSLA260909P00400000", direction="down", move=-0.0045,
                 at=NOW - dt.timedelta(minutes=45))
    checked = 0
    for kw in (dict(), dict(period=41.0, amp=1.2), dict(period=83.0, amp=3.0, drift=0.01)):
        series = wave(470, **kw)
        for n in range(205, 471, 11):
            for last_px in (402.0, 398.0, 400.2):
                for log in (None, fired):
                    chart = _chart(series[:n])
                    on = _read(config, chart, series=_drive_bars(last_px=last_px), log=log)
                    off = _read(config, chart, series=_drive_bars(last_px=last_px), log=log,
                                config_over={CHART_GATE_KEY: False})
                    assert not (on.fires and not off.fires), (kw, n, last_px)
                    if on.fires:
                        assert (on.direction, on.move, on.last) == (off.direction, off.move,
                                                                    off.last)
                    checked += 1
    assert checked > 300


def test_the_gate_read_a_different_chart_from_the_regime():
    """The bot already has one chart reading (``read_regime``: regular session, closed bars, gap
    adjusted so the overnight move is not read as a five-minute bar). The gate must read the same
    numbers off the same bars, on a tape with real overnight jumps in it, or "the chart" means two
    things."""
    closes = wave(300, period=57.0, amp=2.0)
    series = tape(closes, NOW, gapped=3.5)
    regime = read_regime(series, now=NOW, source="webull")
    assert regime.is_known
    v = chart_agreement(series, "up", now=NOW, config=load_config({}), source="webull")
    assert v.state in ("pass", "veto")
    assert v.macd_hist == pytest.approx(regime.macd_histogram, abs=6e-5)
    assert v.rsi == pytest.approx(regime.rsi, abs=6e-3)
    assert v.bars == regime.bars_used
    # and the unadjusted reading is a different number: the jumps are really in this tape
    raw = [b.close for b in series.bars]
    assert spec(raw, "up")[1][0] != pytest.approx(regime.macd_histogram, abs=1e-3)


def test_the_refusal_did_not_say_which_term_failed(cfg):
    """The sentence the operator reads must say which of (a), (b) and (c) failed, in words, with
    the numbers, and must name the bars it was read from (interval, source, count, newest bar)."""
    only_c = find_cut("up", ("c",))
    r = _read(cfg, _chart(only_c))
    assert r.fires is False and r.chart.failed == ("c",)
    assert "(c)" in r.why and "(a)" not in r.why and "(b)" not in r.why
    assert "RSI" in r.why and "75" in r.why
    assert f"{spec(only_c, 'up')[1][3]:.1f}" in r.why
    assert "5m webull" in r.why and f"{len(only_c)} closed" in r.why

    only_a_alive = None
    for kw in (dict(), dict(period=41.0, amp=1.2), dict(period=83.0, amp=3.0, drift=0.01)):
        series = wave(470, **kw)
        for n in range(210, 471):
            got = spec(series[:n], "up")
            # momentum still positive, but smaller than a bar ago: term (a) fails on its
            # second half, and the sentence must say fading rather than "not above zero"
            if got is not None and "a" in got[0] and got[1][0] > 0:
                only_a_alive = series[:n]
                break
        if only_a_alive is not None:
            break
    assert only_a_alive is not None, "no case where momentum is positive but fading"
    fading = _read(cfg, _chart(only_a_alive))
    assert "a" in fading.chart.failed
    assert "(a)" in fading.why and "fading" in fading.why and "shrunk" in fading.why, fading.why

    both = _read(cfg, _chart(find_cut("up", ("a", "c"))))
    assert both.chart.failed == ("a", "c") and "(a)" in both.why and "(c)" in both.why


def test_the_thresholds_are_the_pre_registered_ones_and_are_read_from_the_configuration():
    """75 / 25 / 20 are the brief's numbers, and the three are keys, not literals. A different
    key value changes the verdict; the defaults are the shipped ones."""
    assert DEFAULTS["chart_gate_rsi_ceiling"] == 75.0
    assert DEFAULTS["chart_gate_rsi_floor"] == 25.0
    assert DEFAULTS["chart_gate_ema_period"] == 20
    assert DEFAULTS["drive_refire_gap_chart_agrees_min"] == 10.0
    assert DEFAULTS["chart_gate_enabled"] is True

    only_c = find_cut("up", ("c",))
    rsi_now = spec(only_c, "up")[1][3]
    loose = load_config({}) | {"chart_gate_rsi_ceiling": min(95.0, rsi_now + 1.0)}
    v = chart_agreement(tape(only_c), "up", now=NOW, config=loose, source="webull")
    assert v.state == "pass" and v.rsi_limit == pytest.approx(loose["chart_gate_rsi_ceiling"])
    # a wider EMA is a different term (b)
    agree = find_cut("up", ())
    other = chart_agreement(tape(agree), "up", now=NOW,
                            config=load_config({}) | {"chart_gate_ema_period": 50},
                            source="webull")
    assert other.ema_period == 50
    assert other.ema == pytest.approx(spec(agree, "up", ema_period=50)[1][2])


# =========================================================================================
# the verdict is recorded, and reaches the places the operator looks
# =========================================================================================
def test_the_verdict_was_not_recorded_with_the_fire(cfg, tmp_path):
    """Every verdict has a place: the reading (and so ``/api/opening_drive``), the order's meta
    (and so ``why_bought.drive``), and the drive's own log row, which survives a restart.

    The row keeps the LATEST fire's verdict with that fire's ``at`` and ``move`` (it is one row a
    day); a row written without a verdict is byte for byte the row it always was.
    """
    agree = find_cut("up", ())
    r = _read(cfg, _chart(agree))
    rec = r.chart.record()
    path = tmp_path / "opening_drive.json"
    log = OpeningDriveLog(path=path)
    log.record(DAY, occ_symbol="TSLA260909C00400000", direction="up", move=r.move, at=NOW,
               chart=rec)
    again = OpeningDriveLog(path=path)                       # a restart
    row = again.days[DAY.isoformat()]
    assert row["chart"] == rec and row["direction"] == "up" and row["fires"] == 1

    plain = OpeningDriveLog(path=tmp_path / "plain.json")
    plain.record(DAY, occ_symbol="TSLA260909C00400000", direction="up", move=0.005, at=NOW)
    assert "chart" not in plain.days[DAY.isoformat()]
    assert set(plain.days[DAY.isoformat()]) == {"occ_symbol", "direction", "move", "at", "fires"}


def test_a_vetoed_entry_was_written_by_nothing_that_reads_it(cfg):
    """A veto is a refusal like any other: it goes through ``result.errors`` (the writer of
    ``/api/refusals``) and the reading the chip shows -- there is no second route and no second
    writer for it. Here at the unit level: the cycle's own line for a non-firing drive is
    ``reading.describe()``, and it carries the verdict."""
    veto = find_cut("up", ("a", "b"))
    r = _read(cfg, _chart(veto))
    assert r.in_window and not r.fires
    line = r.describe()
    assert line.startswith("opening drive +0.50% from the 400.00 open: ") or \
        line.startswith("opening drive +0.50% from the open: "), line
    assert r.chart.why in line
    assert len(line) < 400, "the ledger clips a refusal at 400 characters; the figures must fit"


def test_a_drive_caller_never_passed_the_chart():
    """Every ``read_drive(...)`` call in the source passes ``chart=``. The gate refuses when no
    chart is supplied, so a caller that forgot would turn the drive off silently on one path --
    and a gate that is built, tested and never fed is not a feature."""
    calls = 0
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and ((isinstance(node.func, ast.Name) and node.func.id == "read_drive")
                         or (isinstance(node.func, ast.Attribute)
                             and node.func.attr == "read_drive"))):
                calls += 1
                assert any(k.arg == "chart" for k in node.keywords), (
                    f"{path.relative_to(ROOT)}:{node.lineno} calls read_drive without chart=")
    assert calls >= 2, "the scan found fewer read_drive calls than the app has"


def test_the_new_keys_are_read_by_one_module_only():
    """``drive_refire_gap_chart_agrees_min`` and the gate switch are read in the drive and
    nowhere else (``app.py`` only NAMES them, in the boot lines). The signal desk reads its OWN
    re-fire key (``signal_desk_refire_min_gap_min``: it read ``drive_refire_min_gap_min`` until
    DRIVE-TRIGGER, 13 Oct 2026, took the drive's gap to one minute) and must never read the
    chart-agrees key: the desk is not a chart-gated path and its gap is not shortened."""
    # `web/api.py` only DESCRIBES the effective mode on the Switches page (it calls the drive's
    # own `chart_gate_mode`); it makes no decision.
    # `research/decision_rows.py` (DECISION-ROWS, 25 Nov 2026) is an offline reader: it lists the six settings of the drive's re-fire
    # rule by NAME (`KEYS`, pinned equal to the drive's own constants by `tests/test_decision_rows.py`) to replay that rule over the
    # stored rows for the end-of-day review. It makes no decision, nothing in the trading path calls it, and it takes the values from
    # a configuration it is given. (Found by the full suite of the night build, not by its verifier: join fix J3.)
    allowed = {"config.py", "storage/config_table.py", "shadow_learning/compute/opening_drive.py", "app.py",
               "web/api.py", "research/decision_rows.py"}
    for key in KEYS:
        found = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                       if f'"{key}"' in p.read_text())
        assert set(found) <= allowed, (key, found)
        assert "shadow_learning/compute/opening_drive.py" in found or "config.py" in found
    text = (SRC / "app.py").read_text()
    assert 'config.get("signal_desk_refire_min_gap_min"' in text
    assert 'config.get("drive_refire_min_gap_min", 30.0)' not in text
    # every mention of the new keys in app.py is the boot report's, never a decision's
    tree = ast.parse(text)
    for top in tree.body:
        name = getattr(top, "name", None)
        if name is None and isinstance(top, ast.AnnAssign) and isinstance(top.target, ast.Name):
            name = top.target.id
        if name is None and isinstance(top, ast.Assign):
            name = next((t.id for t in top.targets if isinstance(t, ast.Name)), None)
        mentions = [n for n in ast.walk(top) if isinstance(n, ast.Constant)
                    and n.value in KEYS]
        if mentions:
            assert name in {"CHART_GATE_BOOT_KEYS", "_report_chart_gate",
                            "DRIVE_TRIGGER_BOOT_KEYS", "_report_drive_trigger"}, (name, mentions)


# =========================================================================================
# prod: the gate is the paper account's, at every door
# =========================================================================================
@pytest.mark.parametrize("bad_row", [True, False])
def test_a_prod_host_ran_the_papers_chart_gate(bad_row):
    """A prod profile (or any real-money venue's credentials, which force it) runs the gate OFF
    and the re-entry gap at thirty, through ALL THREE doors -- the loader, the environment and a
    settings row -- the QUICK-PROFIT-2 F7 mistake in a new place."""
    # (1) the loader: the profile alone
    prod = load_config(env=dict(PROD))
    assert prod[CHART_GATE_KEY] is False and prod[CHART_REFIRE_GAP_KEY] == 30.0
    assert CHART_GATE_PINNED[CHART_GATE_KEY] is False
    assert CHART_GATE_PINNED[CHART_REFIRE_GAP_KEY] == 30.0
    assert set(CHART_GATE_PINNED).isdisjoint(PROD_PINNED), "an exact-equality test owns that dict"
    # a real-money venue's credentials force prod whatever TBOT_PROFILE says
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert venue["profile"] == "prod"
    assert venue[CHART_GATE_KEY] is False and venue[CHART_REFIRE_GAP_KEY] == 30.0
    # (2) the environment door, applied after the profile's pin
    env_line = {**PROD, "TBOT_CHART_GATE_ENABLED": str(bad_row).lower(),
                "TBOT_DRIVE_REFIRE_GAP_CHART_AGREES_MIN": "5"}
    asked = load_config(env=env_line)
    assert asked[CHART_GATE_KEY] is False and asked[CHART_REFIRE_GAP_KEY] == 30.0
    # (3) the settings-row door, applied after the environment AND after the table
    merged = apply_overlay(prod, {CHART_GATE_KEY: bad_row, CHART_REFIRE_GAP_KEY: 5.0},
                           env=dict(PROD))
    assert merged[CHART_GATE_KEY] is False and merged[CHART_REFIRE_GAP_KEY] == 30.0


def test_a_prod_host_booted_with_the_papers_chart_gate(tmp_path):
    """Through the boot, not the function: the configuration the application is BUILT with."""
    (tmp_path / "config_cache.json").write_text(json.dumps({CHART_GATE_KEY: True}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_CHART_GATE_ENABLED": "true",
                 "TBOT_DRIVE_REFIRE_GAP_CHART_AGREES_MIN": "5"})
    try:
        assert app.config[CHART_GATE_KEY] is False
        assert app.config[CHART_REFIRE_GAP_KEY] == 30.0
        assert od.chart_gate_mode(app.config) == "off"
    finally:
        app.close()


def test_the_paper_account_kept_the_chart_gate_it_was_given():
    """The counter-case: the pin is prod's. Paper ships the gate ON and obeys a row and a line
    inside the bounds, which is how it is rolled back with no deploy."""
    paper = load_config(env={})
    assert paper[CHART_GATE_KEY] is True and paper[CHART_REFIRE_GAP_KEY] == 10.0
    assert apply_overlay(paper, {CHART_GATE_KEY: False}, env={})[CHART_GATE_KEY] is False
    assert apply_overlay(paper, {CHART_REFIRE_GAP_KEY: 20.0}, env={})[CHART_REFIRE_GAP_KEY] == 20.0
    assert load_config(env={"TBOT_CHART_GATE_ENABLED": "false"})[CHART_GATE_KEY] is False
    assert od.chart_gate_mode({}) == "off", "a configuration that names no gate runs none"
    assert od.chart_gate_mode({CHART_GATE_KEY: "yes", "profile": "paper"}) == "off", (
        "only a real True is on")


# =========================================================================================
# bounds, at both doors, and the way back
# =========================================================================================
_NUMERIC = ("chart_gate_rsi_ceiling", "chart_gate_rsi_floor", "chart_gate_ema_period",
            "drive_refire_gap_chart_agrees_min")


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("key", _NUMERIC)
def test_an_out_of_range_chart_threshold_was_accepted(door, key, caplog):
    """A threshold a typo makes meaningless must not load as written, by either door: an RSI
    ceiling of 100 switches term (c) off, a floor of 0 likewise, an EMA period of 1 is the price
    itself, a re-entry gap of 0 re-fires on the same reading."""
    low, high = CHART_GATE_RANGES[key]
    for value in (low - 1e-6 if low > 0 else -1.0, high + 1.0, 0.0, -5.0, float("nan"),
                  float("inf"), 100.0 + high):
        if low <= value <= high:
            continue
        if door == "environment":
            with caplog.at_level(logging.ERROR, logger="tbot.config"):
                cfg = load_config(env={f"TBOT_{key.upper()}": str(value)})
            assert cfg[key] == DEFAULTS[key], f"{key}={value} was obeyed"
        else:
            accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
            assert key not in accepted, f"a row of {value} was accepted for {key}"
            assert complaints and key in complaints[0]


@pytest.mark.parametrize("key", _NUMERIC)
def test_a_chart_threshold_inside_the_bounds_was_refused(key):
    """The counter-case, the ends included and the documented way back (thirty minutes)."""
    low, high = CHART_GATE_RANGES[key]
    for value in (low, high, DEFAULTS[key]):
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert accepted == {key: value} and not complaints, (key, value, complaints)
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value
    assert CHART_GATE_RANGES["drive_refire_gap_chart_agrees_min"][0] <= 30.0 <= \
        CHART_GATE_RANGES["drive_refire_gap_chart_agrees_min"][1]


def test_the_two_doors_were_given_different_bounds_for_the_chart_gate():
    """One declaration, two doors (the QUICK-PROFIT ranges' rule): a drift between them is how a
    value is legal by one road and refused by the other."""
    for key in _NUMERIC:
        assert ENV_RANGES[key] == BOUNDS[key] == CHART_GATE_RANGES[key], key
    assert CHART_GATE_RANGES["drive_refire_gap_chart_agrees_min"] == (5.0, 60.0)
    lo, hi = CHART_GATE_RANGES["chart_gate_rsi_ceiling"]
    flo, fhi = CHART_GATE_RANGES["chart_gate_rsi_floor"]
    assert lo <= 75.0 <= hi and flo <= 25.0 <= fhi and fhi < lo, "the two RSI ends cannot cross"


def test_the_chart_gate_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default (ON) IS the paper decision, so the documented way back is a ROW at
    False -- and ``config_sync``'s bare ``--apply`` deletes every row that disagrees with the
    default, which re-seeds ON and silently undoes the rollback (the QUICK-PROFIT-2 F9 mistake,
    in a new key)."""
    rows = {CHART_GATE_KEY: False}
    config = load_config(env={})
    assert CHART_GATE_KEY in standing_rollback_rows(config, rows)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift, cleared by name as ever
    other = {CHART_REFIRE_GAP_KEY: 20.0}
    assert CHART_REFIRE_GAP_KEY not in standing_rollback_rows(config, other)
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for(CHART_REFIRE_GAP_KEY) in lines[0]


# =========================================================================================
# through the real proposer: the writer, the ledger, the panel, the order
# =========================================================================================
AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
"""The first cycle at which the early drive can price: Thursday 3 Sep 2026, 09:31:49 ET."""


@pytest.fixture()
def drive_app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    # The geometry the drive tests on this recorded chain were measured on: a $125 budget on the
    # $1,000 float, the two-hour decay horizon and the pre-override cost gate. The subject here
    # is the chart gate, not which contract is picked.
    a.config["opening_drive_budget_share"] = 0.5
    a.config.update(LEGACY_COST_GATE)
    a.config.update(LEGACY_ENTRY_HORIZON)
    a.config["chart_gate_mode"] = "veto"      # this file's subject is the gate that refuses
    yield a
    a.close()


def _book_tape(closes: list[float], *, open_px: float = 400.0, last_px: float = 402.0
               ) -> BarSeries:
    """History that ended at yesterday's close, then the session's forming 09:30 bar.

    At 09:31:49 the newest CLOSED five-minute bar is yesterday's 15:55: the chart is read from
    the prior sessions, which is what a human looking at the chart at 09:31 sees too.
    """
    session = session_for(AT.date())
    assert session is not None
    prior = tape(closes, session.open)
    today = Bar(ts=session.open, open=open_px, high=max(open_px, last_px),
                low=min(open_px, last_px), close=last_px, volume=5e5)
    return BarSeries("TSLA", "5m", [*prior.bars, today])


def _propose(app, snapshot, series, *, at=AT):
    from tbot.app import _make_proposer
    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    app.dashboard.intraday = series
    app.dashboard.regime = None
    snap = dataclasses.replace(snapshot, ingest_ts=(at + dt.timedelta(minutes=15)
                                                    ).astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    out = [i for i in propose(snap, [], result)
           if (i.meta or {}).get("strategy") == od.STRATEGY]
    return out, result


def test_the_veto_reached_the_refusal_writer_the_chip_and_the_ledger(drive_app, snapshot):
    """The writer is ``_opening_drive_intents``; the durable record is ``_record_refusals``; the
    readers are ``/api/refusals`` and ``/api/opening_drive`` ``why``. No new route, no new table."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    app = drive_app
    assert app.config[CHART_GATE_KEY] is True
    veto = find_cut("up", ("a", "b"))
    intents, result = _propose(app, snapshot, _book_tape(veto))
    assert intents == []
    lines = [e for e in result.errors if e.startswith("opening drive")]
    assert len(lines) == 1 and "chart gate" in lines[0] and "(a)" in lines[0], lines
    reading = app.dashboard.opening_drive
    assert reading.fires is False and reading.chart.state == "veto"

    app._record_refusals(AT, result)
    client = TestClient(create_app(app.dashboard))
    recent = client.get("/api/refusals").json()["recent"]
    stored = [r["detail"] for r in recent if r["detail"].startswith("opening drive")]
    assert stored == lines
    chip = client.get("/api/opening_drive").json()
    assert chip["why"] == reading.why and "(a)" in chip["why"] and chip["fires"] is False
    assert "(b)" in chip["why"] and "5m" in chip["why"]


def test_an_unreadable_chart_through_the_proposer_bought_nothing(drive_app, snapshot):
    """The one-bar series every drive test before this used is an unreadable chart: the paper
    drive buys nothing and says why. This is the behaviour change the other drive tests pin the
    gate OFF to avoid -- and a stale or missing feed reads the same way, loudly."""
    app = drive_app
    one = BarSeries("TSLA", "5m", [Bar(ts=session_for(AT.date()).open, open=400.0, high=402.0,
                                       low=400.0, close=402.0, volume=5e5)])
    intents, result = _propose(app, snapshot, one)
    assert intents == []
    assert any("could not be read" in e and "chart" in e for e in result.errors), result.errors
    assert app.dashboard.opening_drive.chart.state == "unreadable"
    # switched off, the same inputs buy (the control)
    app.config[CHART_GATE_KEY] = False
    app.dashboard.opening_drive_log.days.clear()
    intents, _ = _propose(app, snapshot, one, at=AT + dt.timedelta(seconds=1))
    assert len(intents) == 1 and "chart" not in intents[0].meta["drive"]


def test_the_pass_was_recorded_with_the_order_and_survived_the_fill(drive_app, snapshot,
                                                                    tmp_path):
    """The pass's writer is the drive (``reading.chart``), its readers are the chip
    (``/api/opening_drive`` ``why``), the order's meta (``why_bought.drive.chart`` in
    ``/api/trades``) and the drive's own log row, which a restart reads back."""
    from fastapi.testclient import TestClient

    from tbot.storage.roundtrips import _why_bought
    from tbot.web.api import create_app

    app = drive_app
    agree = find_cut("up", ())
    intents, result = _propose(app, snapshot, _book_tape(agree))
    assert len(intents) == 1, result.errors
    drive = intents[0].meta["drive"]
    assert drive["chart"]["state"] == "pass" and drive["chart"]["bars"] == len(agree)
    assert {"direction", "move", "session_open", "last"} <= set(drive)
    reading = app.dashboard.opening_drive
    assert reading.fires is True and "chart agrees" in reading.why

    # the chip says so, in the drive's own `why`
    chip = TestClient(create_app(app.dashboard)).get("/api/opening_drive").json()
    assert chip["fires"] is True and chip["why"] == reading.why
    # the trigger the app RUNS, never a typed 0.30% (it is 0.15% on paper since 13 Oct 2026)
    trigger = app.config["opening_drive_move_threshold"]
    assert "chart agrees" in chip["why"] and f"clears +/-{trigger:.2%}" in chip["why"]
    # the trades list passes the drive's meta through whole
    assert _why_bought(intents[0].meta)["drive"]["chart"] == drive["chart"]

    # and the fill writes it into the drive's log row, which survives a restart
    log = OpeningDriveLog(path=tmp_path / "opening_drive.json")
    order = SimpleNamespace(intent=intents[0], fills=[object()], submitted_at=None)
    app_mod._note_opening_drive(log, order)
    row = OpeningDriveLog(path=tmp_path / "opening_drive.json").days[AT.date().isoformat()]
    assert row["chart"] == drive["chart"]
