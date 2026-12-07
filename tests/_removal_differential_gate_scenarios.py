"""The F2 entry gate's scenarios of the removal's differential test (added 7 Dec 2026, G1 fix round, F2 of the review of G1).

THE MISTAKE. The G0b differential (``tests/_removal_differential_scenarios.py``) runs the suite's world, which the suite holds at ``long_term_entry_gate``
``legacy_1m`` (``tests/conftest.py``), and its golden was made on ``34d2eecf``, before the gate existed. So a later group that broke the gate's wiring (the gate
object, the proposer's keyword, the pre-tick step) would not be seen by it, while on the live bot every ``long_term`` buy is refused by the shipped switch
``multi_tf`` with no gate object (``inputs_not_wired``). These scenarios build the gate the way ``build()`` does (an ``EntryGateRuntime``, prepared once a date
before the tick, handed to the proposer) and run one real ``Engine.tick`` per cycle. One scenario per branch of the gate's answer:

* ``f2_gate_legacy_1m_buys`` -- the old rule: the switch is ``legacy_1m``, the gate object is wired and says nothing, ``long_term`` buys as it did.
* ``f2_gate_multi_tf_no_gate_object`` -- ``multi_tf`` and NO gate object (the lost-wiring state): no buy, ``inputs_not_wired``.
* ``f2_gate_multi_tf_inputs_not_prepared`` -- ``multi_tf``, a gate object whose inputs were never prepared: no buy, ``inputs_stale``.
* ``f2_gate_multi_tf_rule_says_no`` -- ``multi_tf``, prepared inputs, a tape on which his rule fails: no buy, the rule's own reason.
* ``f2_gate_multi_tf_passes_then_one_buy_a_day`` -- the recorded session of 24 Nov 2026 (the bot's own Webull bars): a refusal before the pass, the buy
  at the pass (its record rides in ``meta.long_term.rule``), then ``already_bought_today``.

The golden ``tests/fixtures/removal_differential_gate_golden.json`` is written ONLY on a tree whose ``src`` is that of ``d8fd691d`` (the F2 go-live head), by
running ``tests/test_removal_differential_gate.py`` with ``TBOT_WRITE_DIFFERENTIAL_GATE_GOLDEN=1``.
"""
from __future__ import annotations

import datetime as dt
import pathlib
from collections.abc import Callable

import tbot.app as app_module
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate_module
from tests import _long_term_f2_gate_support as gsup
from tests import _multi_tf_support as msup
from tests._removal_differential_support import (
    NORMAL_DAY,
    at,
    build_world,
    collect,
    cycle,
    patched_engine_time,
)

PASS_DAY = dt.date(2026, 11, 24)
"""The recorded day on which the rule passes at 10:15 for a put (``tests/test_long_term_f2_gate_wiring.py``'s ``PASS_DAY``)."""


def recorded_stage(tmp: pathlib.Path, day: dt.date):
    """The real ``_BarStage`` over a fake Webull reader that serves the RECORDED bars of ``day`` (open, high, low, close as the bot recorded them), each
    released at its own recorded ``final_at`` (so the tape at a cycle is the tape the bot held then)."""
    class Fetch:
        def __init__(self, series, delay, endpoint, requested_at, count):
            self.series, self.delay_minutes, self.endpoint, self.requested_at, self.count = series, delay, endpoint, requested_at, count

    class Reader:
        endpoint = "api.webull.com"

        def __init__(self):
            self.rows = [(b, fin) for b, fin in msup.fixture()[0][day]]

        def overlays(self, symbols):
            return {}

        def bar_breaker_reason(self):
            return None

        def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
            bars = sorted((Bar(b.ts.astimezone(ET), b.open, b.high, b.low, b.close, b.volume) for b, fin in self.rows if fin <= now), key=lambda b: b.ts)[-count:]
            return Fetch(BarSeries(symbol, "1m", bars) if bars else None, 0.0, self.endpoint, now + dt.timedelta(seconds=0.2), count)

    stage = app_module._BarStage("on", symbol="TSLA", data_dir=str(tmp / "bars"), registry=None, read_only=False)
    stage.attach(Reader())
    return stage


def _gate_cycle(world, runtime, now: dt.datetime, *, prepare: bool = True, **kwargs):
    """One cycle the way ``Application.run_once`` runs it: the gate's inputs are prepared before the tick (and never inside it), then ``Engine.tick``."""
    if prepare and runtime is not None and gate_module.entry_gate_mode(world.config) == gate_module.GATE_MULTI_TF:
        runtime.prepare(now)
    return cycle(world, now, **kwargs)


def s_legacy_1m_buys(tmp: pathlib.Path) -> dict:
    """``legacy_1m`` with a gate object wired: the gate answers ``None``, nothing is read, and the buy goes out exactly as before the gate."""
    rt, _loader = gsup.runtime_for(NORMAL_DAY)
    w = build_world(tmp, extra_rows={"long_term_entry_gate": "legacy_1m"}, long_term_gate=rt)
    with patched_engine_time(w):
        _gate_cycle(w, rt, at(NORMAL_DAY, 10, 0))
    return collect(w)


def s_no_gate_object(tmp: pathlib.Path) -> dict:
    """``multi_tf`` and no gate object: the state a lost ``long_term_gate=`` keyword leaves. Every buy is refused, with a note and no error."""
    w = build_world(tmp, extra_rows={"long_term_entry_gate": "multi_tf"}, long_term_gate=None)
    with patched_engine_time(w):
        _gate_cycle(w, None, at(NORMAL_DAY, 10, 0))
    return collect(w)


def s_inputs_not_prepared(tmp: pathlib.Path) -> dict:
    """``multi_tf`` and a gate object that the pre-tick step never prepared (a lost ``_prepare_long_term_gate`` call): ``inputs_stale``."""
    rt, _loader = gsup.runtime_for(NORMAL_DAY, with_closes=False)
    w = build_world(tmp, extra_rows={"long_term_entry_gate": "multi_tf"}, long_term_gate=rt)
    with patched_engine_time(w):
        _gate_cycle(w, rt, at(NORMAL_DAY, 10, 0), prepare=False)
    return collect(w)


def s_rule_says_no(tmp: pathlib.Path) -> dict:
    """``multi_tf``, prepared inputs, the suite's synthetic up tape (+0.3% by 10:00): his 1-, 5- and 15-minute rule does not pass, so no buy."""
    rt, _loader = gsup.runtime_for(NORMAL_DAY)
    w = build_world(tmp, extra_rows={"long_term_entry_gate": "multi_tf"}, long_term_gate=rt)
    with patched_engine_time(w):
        _gate_cycle(w, rt, at(NORMAL_DAY, 10, 0))
    return collect(w)


def s_passes_then_one_buy_a_day(tmp: pathlib.Path) -> dict:
    """The recorded 24 Nov 2026: a cycle at 10:00 (the rule says no), the pass at its recorded ``final_at`` (10:16:00.6: a put, bought), and a cycle after it
    (``already_bought_today``)."""
    rt, loader = gsup.runtime_for(PASS_DAY)
    hit = gsup.run_day(PASS_DAY, rt=rt, loader=loader, direction_for=("down",))[0]
    fin = hit[3].astimezone(ET)
    rt, _loader = gsup.runtime_for(PASS_DAY)
    stage = recorded_stage(tmp, PASS_DAY)
    w = build_world(tmp, day=PASS_DAY, now=at(PASS_DAY, 10, 0), extra_rows={"long_term_entry_gate": "multi_tf"}, long_term_gate=rt, stage_override=stage)
    with patched_engine_time(w):
        _gate_cycle(w, rt, at(PASS_DAY, 10, 0))
        _gate_cycle(w, rt, fin)
        _gate_cycle(w, rt, fin + dt.timedelta(minutes=1))
    assert session_for(PASS_DAY) is not None
    return collect(w)


GATE_SCENARIOS: dict[str, Callable[[pathlib.Path], dict]] = {
    "f2_gate_legacy_1m_buys": s_legacy_1m_buys,
    "f2_gate_multi_tf_no_gate_object": s_no_gate_object,
    "f2_gate_multi_tf_inputs_not_prepared": s_inputs_not_prepared,
    "f2_gate_multi_tf_rule_says_no": s_rule_says_no,
    "f2_gate_multi_tf_passes_then_one_buy_a_day": s_passes_then_one_buy_a_day,
}
