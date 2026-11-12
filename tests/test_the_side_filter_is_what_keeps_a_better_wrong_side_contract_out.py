"""The signal desk's side filter, tested where it is the only thing that bites.

`tbot.shadow_learning.compute.signal_desk._best_intent` ranks only the side a reading
expresses: `side_rows = [r for r in rows if r.right == want]`. The module
docstring says why -- `tbot.shadow_learning.research.lab.StrategyLab` measured on 2026-09-08
that without it "a book and its own mirror both held calls AND puts, and the
pair -- the thing that makes an inverted book interpretable -- measured
nothing."

The regression named for that mistake,
`test_signal_desk.test_only_the_side_the_reading_expresses_is_ranked`, stayed
green with the filter deleted (`side_rows = list(rows)`), and so did every other
test that touches the desk. Its chain holds one call and one put that are
identical in every respect, so `score_contract`'s 0.35 wrong-side flow factor
alone ranks the right side first, and the right side is always priceable. The
filter never had to do anything in the one test that was supposed to prove it
does. That test now also withholds each side in turn, so it fails without the
filter as well; this file keeps the case where the wrong side is the better
contract on every measure but side.

When the filter does bite, measured on this file's own fixture: the flow
penalty is a multiplier, not a veto. At the exploring bar of 0.20 the
wrong-side contract scores 0.2635 -- actionable -- against 0.7151 for a
right-side one. So whenever the expressed side has no candidate this cycle
(nothing on it survived the desk's own affordability walk, or its best
contract is refused by the repricer), an unfiltered desk falls through to the
other side and buys it. With the filter deleted, the chain below makes
`conviction` and `momentum` -- both reading "up" -- buy puts, the same puts
their own mirrors buy, and `mean_reversion_inverted` ("up") likewise. That is
the "pair measured nothing" defect, reproduced in this desk.

Requirement zero, the other direction: the filter must not cost the side that
*is* expressed anything. Every tag whose side is in the book still proposes,
and on the side the chain favours, and that is asserted here too, so a
"fix" that made the desk propose nothing would fail this file rather than pass
it.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_conviction import _regime
from test_strategy_lab import _quote

from tbot.compute.decision import rank_contracts
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import propose_signal_desk
from tbot.shadow_learning.research.lab_signals import reading_for

NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET, a full session
EXPIRY = dt.date(2026, 9, 18)
SPOT = 356.55
BAR = 0.20      # the exploring bar `test_signal_desk.cfg` uses, and the reason
                # a 0.35 flow penalty is not fatal on its own


def _chain(better: str) -> ChainSnapshot:
    """One call and one put, the ``better`` side beating the other on
    everything but side: a one-tick spread against fifteen cents, ten times the
    volume and open interest. The worse side is the side some tags express.
    """
    strong = {"volume": 90000.0, "oi": 20000.0}
    weak = {"volume": 3000.0, "oi": 2000.0}

    def leg(strike: float, right: str):
        if right == better:
            return _quote(EXPIRY, strike, right, 1.75, 1.76, delta=0.35,
                          theta=-0.05, **strong)
        return _quote(EXPIRY, strike, right, 1.70, 1.85, delta=0.35,
                      theta=-0.05, **weak)

    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=SPOT, quotes=[leg(370.0, "C"), leg(345.0, "P")],
                         publisher_stamped=True, underlying_last=SPOT,
                         underlying_realtime=True)


def _desk(better: str):
    """Everything the desk is called with, the way `test_signal_desk` calls it."""
    cfg = load_config({}) | {"learning_act_threshold": BAR}
    # RSI 82, rising and overbought: `conviction` and `momentum` read "up",
    # `mean_reversion` reads "down", and every mirror reads the opposite.
    view = build_view(_chain(better), [], now=NOW,
                      chart=_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82))
    rows = view.affordable(config=cfg, max_cost=250.0, dte_min=1, dte_max=45,
                           delta_min=cfg["single_leg_delta_min"],
                           delta_max=cfg["single_leg_delta_max"])
    readings: list = []
    intents, note = propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=BAR, chart_cap=1.0, level=Level.L4_FULL,
        venue_is_remote=None, readings_out=readings)
    return view, rows, readings, intents, note


def _side(direction: str) -> str:
    return "C" if direction == "up" else "P"


@pytest.mark.parametrize("better", ["P", "C"])
def test_the_side_filter_is_what_keeps_a_better_wrong_side_contract_out(better):
    view, rows, readings, intents, note = _desk(better)
    worse = "C" if better == "P" else "P"

    # The premise, pinned so this file cannot quietly become the decorative
    # test it replaces. (1) Only the better side reaches the desk this cycle.
    assert {r.right for r in rows} == {better}, [r.right for r in rows]
    # (2) A reading on the OTHER side would still find that contract
    # actionable if nothing but the flow penalty stood in the way -- so the
    # filter, and only the filter, is what keeps it out below.
    wants_worse = next(tag for tag, d, _c, cleared in readings
                       if cleared and _side(d) == worse)
    name, invert = ((wants_worse[: -len("_inverted")], True)
                    if wants_worse.endswith("_inverted") else (wants_worse, False))
    reading = reading_for(view, name, invert=invert, chart_cap=1.0)
    unfiltered = rank_contracts(rows, reading, regime=None, data=view.accuracy,
                                chart_cap=1.0, act_threshold=BAR)
    assert any(s.is_actionable and s.row.right == better for s in unfiltered), (
        "fixture no longer offers the wrong side as an actionable fallback")

    direction = {tag: d for tag, d, _c, cleared in readings if cleared}
    by_tag = {i.meta["strategy"]: i for i in intents}

    # Every leg the desk proposes is on the side its own reading expresses.
    for tag, intent in by_tag.items():
        assert intent.legs[0].quote.right == _side(direction[tag]), (
            f"{tag} reads {direction[tag]} and bought a "
            f"{intent.legs[0].quote.right}")

    # A tag whose side has nothing to buy proposes nothing -- not the other side.
    starved = {t for t, d in direction.items() if _side(d) == worse}
    assert starved, "fixture must leave some cleared tag with no contract"
    assert starved.isdisjoint(by_tag), sorted(starved & set(by_tag))

    # Requirement zero: the filter costs the expressed side nothing. Every
    # cleared tag whose side is in the book still proposes, on that side.
    fed = {t for t, d in direction.items() if _side(d) == better}
    assert fed and fed <= set(by_tag), sorted(fed - set(by_tag))
    assert note is not None
