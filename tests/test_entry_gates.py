"""The chart cap, which is a statement about an instrument.

Named after the mistake: the ceiling was applied to the function called
``chart_path`` rather than to the *instrument* the direction came from, so the
identical chart read cleared the bar by being relabelled ``structure``.
"""
import datetime as dt

import pytest

from tbot.compute.confidence import Action, ConfidenceReading
from tbot.compute.contracts import ContractRow
from tbot.compute.conviction import chart_path, combine_paths, reading_path
from tbot.compute.decision import score_contract
from tbot.compute.marketview import structural_reading
from tbot.compute.regime import Extension, Momentum, Regime
from tbot.compute.volatility import VolReading


def _row(**over) -> ContractRow:
    base = dict(
        occ_symbol="TSLA260918C00370000", strike=370.0, right="C",
        expiry=dt.date(2026, 9, 18), dte=10, premium=3.20, cost=320.0,
        bid=3.15, ask=3.25, spread_fraction=0.031, volume=9000.0,
        open_interest=4000.0, vol_oi=2.25, gex=1e6, delta=0.35, iv=0.45,
        friction=14.0, unusual=True)
    base.update(over)
    return ContractRow(**base)


def _hot_chart(rsi=72.0) -> Regime:
    """Rising and overbought: the one side `Regime.direction` still originates."""
    return Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                  rsi=rsi, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                  bars_used=300)


def _cheap_front() -> dict[dt.date, VolReading]:
    """A front expiry priced 9 volatility points under realised."""
    e = dt.date(2026, 9, 18)
    return {e: VolReading(expiry=e, dte=10, implied=0.36, realised=0.45,
                          contracts=40)}


class _Data:
    """The live data score measured in config.py's own terms."""

    score = 0.841
    label = "good"
    is_tradeable = True


def _quiet_news() -> ConfidenceReading:
    return ConfidenceReading(
        confidence=0.19, band="watch", action=Action.WATCH, direction="unclear",
        timing="none", size_multiplier=1.0, meaning="", reasons=[], blockers=[],
        data=None, suggestion=None)


# --------------------------------------------- the cap belongs to the instrument
def test_a_structural_thesis_cannot_outrank_the_chart_cap_it_takes_its_direction_from():
    """docs/gaps.md 7.5 records the invariant as closed. It was not.

    The cap was applied to the *function* named ``chart_path`` and to nothing
    else, while ``structural_reading`` takes its direction from
    ``Regime.direction`` -- it returns None without one -- and enters
    ``score_contract`` under its own name at up to 0.80.
    ``_one_per_instrument`` then correctly recognises the two as one instrument
    and keeps the **stronger**, which is the uncapped one, and ``combine_paths``
    returns a lone path's score unchanged.

    Measured against the shipped live configuration -- act_threshold 0.44,
    chart_cap 0.35, dry_run False, data accuracy 0.841 -- on a chart at RSI 72
    with a front expiry priced 9 points under realised:

        via chart_only_reading -> conviction 0.35, confidence 0.2796, hold
        via structural_reading -> conviction 0.80, confidence 0.6392, BUY

    The same chart read was worth 2.3x more by taking the structural route, and
    the only extra condition on that route is a volatility comparison with no
    directional content at all.
    """
    from tbot.app import decision_levels
    from tbot.config import load_config

    cap, bar = decision_levels({**load_config(env={}), "dry_run": False})
    assert cap < bar, "the fixture for this test is the live pairing"

    chart = _hot_chart()
    reading = structural_reading(_cheap_front(), chart, _Data())
    assert reading is not None and reading.carried_by == "structure"
    assert reading.confidence == pytest.approx(0.80)

    s = score_contract(_row(), reading, regime=chart, data=_Data(),
                       chart_cap=cap, act_threshold=bar)
    assert s.conviction_factor <= cap + 1e-9, (
        f"a chart-derived thesis reached {s.conviction_factor} against a chart "
        f"cap of {cap}")
    assert s.action == "hold", (
        f"a chart-only cycle cleared {bar} at a cap of {cap}")


def test_a_chart_read_under_another_name_is_still_held_under_the_chart_cap():
    """The cap is a statement about the *instrument*, not about a function name.

    ``INSTRUMENT_READ_BY`` already says ``structure`` reads the chart, and says
    why -- "that is where its direction comes from". Any future path that takes
    a direction from ``Regime.direction`` and is given a new name must be held
    by the same ceiling without anyone remembering to add it.
    """
    from tbot.compute.conviction import INSTRUMENT_READ_BY

    cap = 0.35
    for name, reads in INSTRUMENT_READ_BY.items():
        if reads != "chart":
            continue
        c = combine_paths([reading_path(0.80, "up", name=name)], chart_cap=cap)
        assert c.score <= cap + 1e-9, (
            f"path {name!r} reads the chart and cleared the chart cap")
        assert c.direction == "up", "the cap must hold the score, not the view"

    # And the news path is untouched: it is a different instrument.
    news = combine_paths([reading_path(0.80, "up", name="news")], chart_cap=cap)
    assert news.score == pytest.approx(0.80)


def test_the_capped_chart_still_loses_to_a_stronger_independent_witness():
    """The cap must not turn into a veto on the news path beside it.

    The chart may raise a trade another path was already close on -- the
    tiebreaker role its own measurement supports -- so capping it must leave
    the corroboration arithmetic intact.
    """
    capped = combine_paths(
        [reading_path(0.60, "up", name="news"),
         chart_path(_hot_chart(88.0))], chart_cap=0.35)
    assert capped.direction == "up"
    assert capped.agreement == "agreed"
    assert capped.score > 0.60, "corroboration still adds something"
    assert capped.score < 1.0
