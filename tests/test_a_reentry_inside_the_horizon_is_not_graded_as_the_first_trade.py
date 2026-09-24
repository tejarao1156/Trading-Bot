"""A contract re-bought inside the horizon must not be graded as the first trade.

BLIND-RUN-BCD-W3, survivor 11. `settle` decided whether a decision's position
was flat by reading ``pos.closed_at`` at the moment the horizon matured, and
measured its money as ``pos.realised - realised_at_entry`` at that same moment.
`Portfolio.apply_fill` resets ``closed_at`` to ``None`` when the contract is
re-opened, and `Engine._cooling_off` only blocks re-entry after a LOSS, so
after a win the same contract is routinely bought again inside sixty minutes.

The audit's probe, with a real `Portfolio`: A buys @2.00 and sells @3.00 at
+10m (+$100). B buys @3.10 at +20m and sells @3.60 at +90m (+$50).

    t61  A provisional  realised 160.0         (A graded on B's mark)
    t91  A final        realised 150.0  holding 5400s
    t91  B final        realised  50.0
    book realised 150.0, graded sum 200.0

A's grade carried B's round trip, which B also books, so the graded P&L
exceeded the book by $50 and A's holding time was measured to B's exit.

The close is now frozen into the decision's entry conditions the first cycle it
is seen, persisted with them, and read by `settle` in preference to whatever
the contract has done since.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.learning.loop import LearningLoop
from tbot.risk.portfolio import Portfolio

T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"


def _at(minutes):
    return T0 + dt.timedelta(minutes=minutes)


def _fill(pf, qty, price, minutes, key):
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=qty, price=price, fees=0.0,
                       filled_at=_at(minutes)), fill_key=key)


def _record(lp, did, minutes, price, pf):
    lp.record(decision_id=did, now=_at(minutes), occ_symbol=OCC,
              direction="up", confidence=0.6, event_class="structural",
              sources=("chart",), level="L4", entry_price=price, spot=400.0,
              portfolio=pf, venue="webull")


def _cycles(lp, pf, start, stop, marks=None):
    """One settle a minute, the way the trading loop drives it."""
    out = []
    for m in range(start, stop + 1):
        out += lp.settle(_at(m), marks=marks or {OCC: 3.2}, spot=400.0 + m,
                         portfolio=pf)
    return out


def _sequence(tmp_path, *, restart=False):
    lp = LearningLoop(path=tmp_path / "lessons.json", horizon_min=60)
    pf = Portfolio(starting_cash=25_000.0)
    _fill(pf, 1, 2.00, 0, "a-buy")
    _record(lp, "A", 0, 2.00, pf)
    _fill(pf, -1, 3.00, 10, "a-sell")
    _cycles(lp, pf, 1, 19)
    _fill(pf, 1, 3.10, 20, "b-buy")
    _record(lp, "B", 20, 3.10, pf)
    if restart:
        lp = LearningLoop(path=tmp_path / "lessons.json", horizon_min=60)
        lp.load()
    graded = _cycles(lp, pf, 21, 89)
    _fill(pf, -1, 3.60, 90, "b-sell")
    graded += _cycles(lp, pf, 90, 91, marks={OCC: 3.60})
    return lp, pf, graded


def test_a_reentry_inside_the_horizon_is_not_graded_as_the_first_trade(
        tmp_path):
    lp, pf, graded = _sequence(tmp_path)
    a_first = next(r for r in graded if r.decision_id == "A")
    assert not a_first.provisional, \
        "A was flat at +10m and was graded provisionally on B's mark"
    assert a_first.outcome.realised_pnl == pytest.approx(100.0)
    assert a_first.outcome.holding_s == pytest.approx(600.0), \
        "A's holding time was measured to somebody else's exit"

    final = {r.decision_id: r for r in lp.reflections.resolved}
    assert final["A"].outcome.realised_pnl == pytest.approx(100.0)
    assert final["B"].outcome.realised_pnl == pytest.approx(50.0)
    assert (final["A"].outcome.realised_pnl + final["B"].outcome.realised_pnl
            == pytest.approx(pf.positions[OCC].realised)), \
        "the graded P&L does not add up to the book"


def test_the_frozen_close_survives_a_restart_inside_the_horizon(tmp_path):
    lp, _pf, _ = _sequence(tmp_path, restart=True)
    final = {r.decision_id: r for r in lp.reflections.resolved}
    assert final["A"].outcome.realised_pnl == pytest.approx(100.0)
    assert final["A"].outcome.holding_s == pytest.approx(600.0)


def test_a_position_still_open_at_the_horizon_is_still_graded_on_its_mark(
        tmp_path):
    """The other direction: nothing is frozen for a position that never closed."""
    lp = LearningLoop(path=tmp_path / "lessons.json", horizon_min=60)
    pf = Portfolio(starting_cash=25_000.0)
    _fill(pf, 1, 2.00, 0, "a-buy")
    _record(lp, "A", 0, 2.00, pf)
    out = _cycles(lp, pf, 1, 60, marks={OCC: 2.50})
    assert len(out) == 1 and out[0].provisional
    assert out[0].outcome.realised_pnl == pytest.approx(50.0)
    assert "closed_at" not in lp._entry["A"]
