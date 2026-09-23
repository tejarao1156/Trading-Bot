"""A chart reading must say it is a chart reading, or the chart cap misses it.

`lab_signals.mean_reversion` and `lab_signals.macd_cross` read nothing but the
chart -- RSI and the MACD histogram -- and built their reading with
`confidence.explain()` without a `carried_by`, so it took that function's
default, ``"news"``. `score_contract` names the reading's evidence path after
`reading.carried_by`, `INSTRUMENT_READ_BY["news"]` is the news instrument, and
`combine_paths`' `held_under_chart_cap` holds only chart-instrument paths. So
the ceiling that exists so the chart cannot open a position alone whenever an
order can reach a venue never touched either rule.

Measured before the fix, at the live pairing (dry_run off: act threshold 0.40,
`effective_chart_cap` 0.32), on an RSI 82 chart: `momentum` read up 0.776
labelled chart and was held to 0.32; `mean_reversion` read down 0.776 labelled
news and the signal desk proposed it at `signal_desk` 0.7151, uncapped. The
live store holds four `filled` mean_reversion orders at webull on 2026-09-18
with recorded confidence 0.728-0.76.

Requirement zero is tested in the other direction too: where no order can
reach a venue the cap is 1.0, and both rules must still propose exactly as
before. The fix only removes trades the cap exists to refuse.
"""
from __future__ import annotations

import pytest
from test_conviction import _regime
from test_signal_desk import NOW, _rows, chain  # noqa: F401  (fixture)

from tbot.compute.conviction import effective_chart_cap
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.compute.signal_desk import propose_signal_desk
from tbot.config import load_config
from tbot.ops.health import Level
from tbot.research.lab_signals import reading_for

ACT = 0.40
# What `app.decision_levels` computes when dry_run is off, taken from the
# function that computes it rather than retyped.
LIVE_CAP = effective_chart_cap(act_threshold=ACT, live_money=True,
                               configured=0.35)


@pytest.fixture()
def rsi_view(chain):  # noqa: F811
    """RSI 82: mean_reversion reads down at its full RSI strength."""
    chart = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82)
    return build_view(chain, [], now=NOW, chart=chart)


@pytest.fixture()
def macd_view(chain):  # noqa: F811
    """A fresh MACD cross down with a large histogram, RSI in the middle so
    no other rule has a view: macd_cross is the only thing reading here."""
    chart = _regime(Momentum.FALLING, Extension.NEUTRAL, rsi=50,
                    hist=-1.5, crossed="down")
    return build_view(chain, [], now=NOW, chart=chart)


def _cfg(signal):
    others = {f"signal_desk_{n}_enabled": False
              for n in ("conviction", "momentum", "mean_reversion",
                        "macd_cross", "negative_gamma")}
    return (load_config({}) | {"learning_act_threshold": ACT} | others
            | {f"signal_desk_{signal}_enabled": True})


def _propose(view, cfg, chart_cap):
    return propose_signal_desk(
        view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg,
        cap=250.0, act_threshold=ACT, chart_cap=chart_cap,
        level=Level.L4_FULL, venue_is_remote=True)


def test_the_live_cap_is_below_the_bar_so_the_test_can_see_a_difference():
    """If the cap ever rose above the bar, the tests below would pass for the
    wrong reason -- a capped chart reading could still act."""
    assert LIVE_CAP < ACT


PAIRS = [("mean_reversion", "rsi_view"), ("macd_cross", "macd_view")]


@pytest.mark.parametrize("signal,view_name", PAIRS)
def test_a_chart_reading_labelled_news_escapes_the_chart_cap(
        signal, view_name, request):
    """The consequence, through the live desk at the live pairing: a reading
    the chart alone produced must not reach the venue past the chart cap."""
    view = request.getfixturevalue(view_name)
    uncapped = reading_for(view, signal)
    assert uncapped is not None and uncapped.confidence > ACT, (
        "the fixture must be strong enough to act if the cap were missed")
    intents, _ = _propose(view, _cfg(signal), LIVE_CAP)
    assert intents == [], (
        f"{signal} proposed {[i.meta['strategy'] for i in intents]} at "
        f"{[i.meta['confidence'] for i in intents]} past a {LIVE_CAP} chart cap")


@pytest.mark.parametrize("invert", [False, True])
@pytest.mark.parametrize("signal,view_name", PAIRS)
def test_an_rsi_or_macd_rule_is_labelled_news(signal, view_name, invert,
                                               request):
    """The label itself, and the mirror keeps it: RSI and a MACD cross are
    the chart, so `carried_by` must say "chart" -- the provenance every
    downstream reader (the cap, `LabTrade.carried_by`, the journal) takes."""
    reading = reading_for(request.getfixturevalue(view_name), signal,
                          invert=invert)
    assert reading is not None
    assert reading.carried_by == "chart", (
        f"{signal} (invert={invert}) reads only the chart and was labelled "
        f"{reading.carried_by!r}, which the chart cap skips")


@pytest.mark.parametrize("signal,view_name", PAIRS)
def test_a_chart_reading_still_trades_where_no_cap_applies(
        signal, view_name, request):
    """Requirement zero, the other direction. With dry_run on the cap is 1.0
    (`effective_chart_cap` returns it unchanged) and the relabelled rules must
    propose both the rule and its mirror, at their full strength."""
    view = request.getfixturevalue(view_name)
    assert effective_chart_cap(act_threshold=ACT, live_money=False,
                               configured=0.35) == 1.0
    intents, _ = _propose(view, _cfg(signal), 1.0)
    tags = sorted(i.meta["strategy"] for i in intents)
    assert tags == sorted([signal, f"{signal}_inverted"])
    for i in intents:
        assert i.meta["confidence"] > ACT
