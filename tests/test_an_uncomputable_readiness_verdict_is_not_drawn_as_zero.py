"""A readiness verdict that could not be computed must not render as "0 of 15".

`_readiness_view`'s `except Exception` fallback exists so that a verdict which
cannot be computed never takes out the panel that explains why the bot is not
trading. It returned a dict with no `trading_days` key at all, and
`renderReadiness` drew ``${Number(v.trading_days)||0} of 15`` -- so an
unknown became a confident **0 of 15** on the page, and an unknown trade count
became a confident **0 of 30**.

Every other unknown on that row set already degrades correctly: `money(null)`
and `pctOf(null)` both draw a dash, and `assess_readiness([])` returns
`net_after_costs = None`, so the empty-population case was already honest.
This one path invented a zero.

It was harmless while the dict had no reader. Adding the panel is what made it
visible, which is the whole reason "upstream and downstream in sync is part of
done" is a rule here.

`trades` was `len(priced)` on that path -- the count of usable, priced
REFLECTIONS, not of judged trades, and by that point the population may already
have been narrowed to one provenance tier. It is reported under
`priced_population` now, where nothing can read it as a verdict.
"""
import re
from pathlib import Path

import pytest

from tbot.web.api import _readiness_view

STATIC = Path(__file__).resolve().parents[1] / "src/tbot/web/static/index.html"

# Everything `renderReadiness` reads off the verdict and renders as a number.
NUMERIC_FIELDS = ("trades", "trading_days", "win_rate", "wilson_low",
                  "breakeven", "margin", "net_after_costs",
                  "net_after_haircut", "max_drawdown")


class _Exploding:
    """A store that answers every read with a torn row."""

    def execute(self, *_a, **_k):
        raise RuntimeError("torn row")


class _Loop:
    def __init__(self, resolved):
        self.reflections = type("R", (), {"resolved": resolved})()
        self._entry = {}


class _State:
    def __init__(self, loop, conn):
        self.learning_loop = loop
        self.conn = conn
        self.config = {"capital": 1000.0}


def _priced_reflection(decision_id="d1"):
    import datetime as dt

    from tbot.learning.reflection import Outcome, Reflection
    return Reflection(
        decision_id=decision_id,
        resolved_at=dt.datetime(2026, 9, 18, 20, tzinfo=dt.UTC),
        direction="up", event_class="STRUCTURAL", sources=("chart",),
        venue="webull",
        outcome=Outcome(realised_pnl=12.0, friction=4.0, fees=0.08,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", carried_by="mean_reversion")


@pytest.fixture()
def uncomputable(monkeypatch):
    """A verdict that raises inside `assess_readiness`, with a real population."""
    import tbot.research.readiness as rd

    def boom(*_a, **_k):
        raise ZeroDivisionError("no")

    monkeypatch.setattr(rd, "assess_readiness", boom)
    return _readiness_view(_State(_Loop([_priced_reflection()]), _Exploding()))


def test_an_uncomputable_readiness_verdict_is_not_drawn_as_zero(uncomputable):
    """Every number the panel draws is present and None, never absent."""
    for field in NUMERIC_FIELDS:
        assert field in uncomputable, (
            f"{field} is absent, so the page's `Number(v.{field})||0` draws an "
            f"unknown as a confident zero")
        assert uncomputable[field] is None, (
            f"{field} is {uncomputable[field]!r}; nothing was computed, so "
            f"unknown is the only honest value")


def test_an_uncomputable_verdict_does_not_report_reflections_as_trades(
        uncomputable):
    """`len(priced)` counts priced reflections, not judged trades."""
    assert uncomputable["trades"] is None
    assert uncomputable["priced_population"] == 1
    assert any("could not be computed" in n for n in uncomputable["notes"])


def test_the_page_draws_an_absent_trade_count_as_a_dash():
    """The reader half. A guard in the API is not a guard on the page."""
    html = STATIC.read_text()
    assert "Number(v.trading_days)||0" not in html, (
        "the page draws an unknown session count as zero again")
    assert "Number(v.trades)||0" not in html, (
        "the page draws an unknown trade count as zero again")
    block = re.search(r"function renderReadiness\(v\)\{.*?\n\}", html,
                      re.S).group(0)
    assert 'count(v.trades, 30)' in block
    assert 'count(v.trading_days, 15)' in block
    assert 'x==null?`— of ${floor}`' in block
