"""Helpers for the F2 entry gate tests (G-W, 6 Dec 2026).

The gate is driven the way the bot drives it: ``EntryGateRuntime`` is prepared once per Eastern date with a loader, the daily closes are noted
from the hourly fetch, and ``entry_gate_verdict`` is called once a cycle with the one-minute tape. The loader here is a fake book over the
recorded fixture (``tests/fixtures/multi_tf``, the bot's own Webull bars of 28 Sep to 4 Dec 2026): it builds the SAME ``PriorSessions`` records
the real loader builds (``tbot.paper_trading.data.multi_tf_inputs``), from the same rules (usable: at most 10 minutes missing; first20: all of
09:30 to 09:49 present). Nothing here reads the live folder.
"""
from __future__ import annotations

import datetime as dt
import math

from tests import _multi_tf_support as sup
from tbot.data.bars import BarSeries
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tbot.paper_trading.data import multi_tf_inputs as inputs

MIN = dt.timedelta(minutes=1)
CONFIG = {"long_term_entry_gate": "multi_tf"}


class FakeBook:
    """What ``BarBook`` is to ``PriorSessionLoader``: ``load_bars(symbol, interval, source, as_of=, sessions=)``. It serves the recorded fixture's
    bars of the sessions before ``day`` that were final by ``as_of``, so the REAL loader (the real usable and first-20 rules) picks the sets."""

    def __init__(self, day: dt.date):
        self.day = day
        self.reads = 0

    def load_bars(self, symbol, interval, source, *, as_of, sessions):
        self.reads += 1
        out = []
        for d in sup.days():
            if d < self.day:
                out.extend(sup.final_bars(d, as_of))
        return out


def FakeLoader(day: dt.date) -> inputs.PriorSessionLoader:     # noqa: N802 - a constructor-shaped helper
    loader = inputs.PriorSessionLoader(FakeBook(day))
    loader.book = loader._book                                  # for the tests that count reads
    return loader


def middle_closes(today: dt.date) -> list[tuple[dt.date, float]]:
    """271 dated daily closes ending the session before ``today`` for which R-D's D2 label reads ``middle``. The newest 20 daily returns
    are scaled until it does (a deterministic search; the label is the real ``d2_label``)."""
    sessions: list[dt.date] = []
    d = today
    while len(sessions) < inputs.D2_CLOSES_NEEDED:
        d -= dt.timedelta(days=1)
        if session_for(d) is not None:
            sessions.append(d)
    sessions.reverse()
    base = [0.012 * (1.0 + 0.6 * math.sin(i / 7.0)) * (1 if i % 2 else -1) for i in range(len(sessions) - 1)]
    for scale in (1.0, 0.9, 0.8, 1.1, 1.2, 0.7, 1.3, 0.6, 1.5, 0.5, 2.0, 0.4):
        rets = base[:-inputs.D2_RV_WINDOW] + [r * scale for r in base[-inputs.D2_RV_WINDOW:]]
        px = [100.0]
        for r in rets:
            px.append(px[-1] * math.exp(r))
        rows = list(zip(sessions, px, strict=True))
        if inputs.d2_label(rows, today).label == inputs.MIDDLE:
            return rows
    raise AssertionError("no middle D2 series was found")


def runtime_for(day: dt.date, *, with_closes: bool = True) -> tuple[gate.EntryGateRuntime, FakeLoader]:
    loader = FakeLoader(day)
    rt = gate.EntryGateRuntime(loader)
    if with_closes:
        s = session_for(day)
        rt.note_daily_closes(middle_closes(day), fetched_at=s.open - dt.timedelta(hours=3))
    return rt, loader


def series_of(bars) -> BarSeries:
    return BarSeries("TSLA", "1m", list(bars))


def cycle_at(day: dt.date, fin: dt.datetime):
    """The tape the bot would hold at ``fin``: the bars of ``day`` that were final by then."""
    return series_of(sup.final_bars(day, fin))


def run_day(day: dt.date, *, config=CONFIG, rt=None, loader=None, direction_for=None, fires=0):
    """Run the gate over every cycle of ``day`` (one at each bar's own final_at, from 09:50, the bar newest at that time only: the idealised
    cycle of G-A's pinned fires). Returns ``[(t_hhmm, GateDecision, direction, fin, tape)]`` of the FIRST buy (empty when none)."""
    s = session_for(day)
    if rt is None:
        rt, loader = runtime_for(day)
    rt.prepare(s.open + dt.timedelta(seconds=5))
    out = []
    cycles = sup.fixture()[0][day]
    for bar, fin in cycles:
        t_end = bar.ts + MIN
        if t_end < s.open + dt.timedelta(minutes=20) or fin >= s.close:
            continue
        tape = cycle_at(day, fin)
        if max(b.ts for b in tape.bars) != bar.ts:
            continue
        for direction in (direction_for or ("up", "down")):
            d = gate.entry_gate_verdict(config, rt, bar_mode="on", series=tape, at=fin, direction=direction, fires_today=lambda: fires)
            if d is not None and d.buy:
                out.append((t_end.astimezone(ET).strftime("%H:%M"), d, direction, fin, tape))
                return out
    return out
