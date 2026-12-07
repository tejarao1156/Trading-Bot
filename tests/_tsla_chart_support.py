"""Support for the Tesla chart tests, Part S (the server half), 7 Dec 2026.

Nothing here imports the module under test at import time (each helper imports it when called), so a test of a name that does not exist fails by itself
and the file still collects. The tapes are the bot's own recorded Webull one-minute bars (``tests/fixtures/multi_tf``, 28 Sep to 4 Dec 2026), the inputs
are the ones the F2 gate's own ``EntryGateRuntime`` prepares, and the ledger is a real-schema ledger in a temporary folder. No network, no read of the live
data folder.
"""
from __future__ import annotations

import datetime as dt
import types
from pathlib import Path

from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tests import _long_term_f2_gate_support as gsup
from tests import _multi_tf_support as H

MIN = dt.timedelta(minutes=1)
DAY = dt.date(2026, 11, 24)               # a full session of the fixture, no hole
HALF = dt.date(2026, 11, 27)              # the 13:00 close of 2026 (Thanksgiving Friday); 210 recorded bars
HOLE_DAY = dt.date(2026, 12, 4)           # 44 minutes missing from 15:06
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "tsla_chart_payload_2026_12_07.json"


def view_mod():
    import tbot.paper_trading.web.tsla_chart_view as module

    return module


def rule_mod():
    from tbot.paper_trading.compute import multi_tf_rule as module

    return module


def at(day: dt.date, hhmm: str) -> dt.datetime:
    h, m = hhmm.split(":")
    return dt.datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=ET)


def runtime(day: dt.date = DAY):
    """(``EntryGateRuntime`` prepared at the open, the ``GateInputs`` for ``day``)."""
    rt, _loader = gsup.runtime_for(day)
    rt.prepare(session_for(day).open + dt.timedelta(seconds=5))
    inp = rt.inputs_for(day)
    assert inp is not None
    return rt, inp


def tape_bars(day: dt.date, fin: dt.datetime) -> list[Bar]:
    """The bars of ``day`` that were final by ``fin`` (the tape the bot held then)."""
    return list(gsup.cycle_at(day, fin).bars)


def minute_tape(day: dt.date, fin: dt.datetime, *, extra_before=(), extra_after=(), reason=None, mode="on"):
    """A ``MinuteTape`` published at ``fin`` with the day's bars (plus any ``extra_before`` and ``extra_after`` bars)."""
    m = view_mod()
    bars = tuple(sorted([*extra_before, *tape_bars(day, fin), *extra_after], key=lambda b: b.ts))
    return m.MinuteTape(at=fin, bars=bars, reason=reason, mode=mode)


def cycle_view(tape, inputs, *, published=True):
    """What the route will hold: an object with the two published fields (the real ``CycleView`` copy is tested in the publish file)."""
    return types.SimpleNamespace(minute_tape=tape, gate_inputs=inputs, published=published, captured_at=None)


def world(day: dt.date = DAY, hhmm: str = "10:15", *, with_inputs: bool = True, seconds: float = 20.0, **tape_kw):
    """(view, tape, inputs, fin): a tape at ``hhmm`` plus ``seconds`` (the cycle clock, a little after the bar closed) and the day's inputs."""
    fin = at(day, hhmm) + dt.timedelta(seconds=seconds)
    # a recorded bar became final at its own `final_at`; the cycle clock must be at or after the last bar's end
    tape = minute_tape(day, fin, **tape_kw)
    inp = runtime(day)[1] if with_inputs else None
    return cycle_view(tape, inp), tape, inp, fin


def ledger(tmp_path: Path):
    """A real-schema ledger with no rows, opened for writing: ``(conn, path)``."""
    from tbot.storage.db import connect
    from tests.eod_review_fixture import make_ledger

    path = make_ledger(tmp_path / "chart-ledger.sqlite3")
    return connect(path), path


def read_only(path: Path):
    import sqlite3

    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def synthetic_world(day: dt.date = DAY, *, slot: int = 200, skip=(), price=None, spread: float = 0.04):
    """(priors, session, today's bars through ``slot``, now just after that bar closed): a quiet synthetic prior and a climbing today."""
    priors = H.synth_priors(day)
    s = session_for(day)
    bars = H.synth_bars(s.open, slot + 1, price or H.bull_price, spread=spread, skip=set(skip))
    return priors, s, bars, s.open + (slot + 1) * MIN + dt.timedelta(seconds=20)


def series_of(bars) -> BarSeries:
    return BarSeries("TSLA", "1m", list(bars))
