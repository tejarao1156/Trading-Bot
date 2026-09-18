"""One $241 round trip booked three times, in the number that gates a path.

On 2026-09-18 three decisions bought `TSLA260928C00390000` one minute apart.
`Position.realised` is a single pool for the whole contract, and
`realised_at_entry` exists so a decision is credited only with the part since it
opened -- which works when a contract is traded twice in SEQUENCE, the case the
comment at the call site was written for, and fails completely when several lots
are bought before any is sold. All three captured `realised_at_entry: 0.0`,
because nothing had been sold yet, and all three settled to the position's FULL
$241.00.

The live `calibration.json` carried the consequence exactly:

    path_performance["mean_reversion"]  net_after_costs: 710.17
                                        = 3 x (241 - 0.2494) + (-12 - 0.0798)

`calibrate` requires `net_after_costs` to be positive before a path may act, so
the error runs in the LOOSENING direction -- a path looks three times as
profitable as the venue actually paid. It is held back today only by
`MIN_PATH_SAMPLE = 30` against n=4.

Every test is named after the specific way that goes wrong.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.learning.loop import LearningLoop
from tbot.risk.portfolio import Portfolio

NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
SYM = "TSLA260928C00390000"
LOTS = ((1.52, 2.27), (1.55, 2.44), (1.59, 2.36))   # the real fills


def _buy(pf, price, i):
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=1, price=price, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=i), venue="webull"),
                  fill_key=f"in{i}")


def _sell(pf, price, i):
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=-1, price=price, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=40 + i),
                       venue="webull"), fill_key=f"out{i}")


def _loop_with_three_concurrent_lots():
    """Three lots bought before any is sold, then all three sold."""
    pf = Portfolio(starting_cash=5000.0)
    lp = LearningLoop(horizon_min=60)
    for i, (buy, _) in enumerate(LOTS):
        _buy(pf, buy, i)
        assert lp.record(
            decision_id=f"d{i}", now=NOW + dt.timedelta(minutes=i),
            occ_symbol=SYM, direction="up", confidence=0.62,
            event_class="structural", sources=("chart",), level="L4",
            entry_price=buy, spot=400.0, quantity=1, portfolio=pf,
            venue="webull", carried_by="chart")
    for i, (_, sell) in enumerate(LOTS):
        _sell(pf, sell, i)
    return lp, pf


def test_three_lots_of_one_contract_do_not_each_book_the_whole_position():
    """The defect, at the size it actually occurred."""
    lp, pf = _loop_with_three_concurrent_lots()
    pool = pf.positions[SYM].realised
    assert pool == pytest.approx(241.0, abs=0.01), "fixture no longer matches"

    out = lp.settle(NOW + dt.timedelta(minutes=70),
                    marks={SYM: 2.36}, spot=404.0, portfolio=pf)
    assert len(out) == 3, "three decisions did not settle"

    booked = [r.outcome.realised_pnl for r in out]
    assert sum(booked) == pytest.approx(pool, abs=0.01), (
        f"the three lessons book ${sum(booked):.2f} for a position that "
        f"realised ${pool:.2f}")
    # And no single lesson claims the whole pool.
    assert max(booked) < pool * 0.9


def test_each_lot_is_credited_by_quantity_because_the_book_averaged_their_cost():
    """`apply_fill` weighted-averages the lots into one `avg_cost`, so after the
    second buy the position cannot tell them apart. Any split finer than "by
    quantity" would invent a precision the book does not have."""
    lp, pf = _loop_with_three_concurrent_lots()
    pool = pf.positions[SYM].realised
    out = lp.settle(NOW + dt.timedelta(minutes=70),
                    marks={SYM: 2.36}, spot=404.0, portfolio=pf)
    for r in out:
        assert r.outcome.realised_pnl == pytest.approx(pool / 3, abs=0.01)


def test_the_fee_side_is_split_too_not_only_the_profit():
    """`fees = pos.fees_paid - fees_at_entry` had the identical zero baseline,
    so the cost was tripled alongside the gain."""
    lp, pf = _loop_with_three_concurrent_lots()
    paid = pf.positions[SYM].fees_paid
    out = lp.settle(NOW + dt.timedelta(minutes=70),
                    marks={SYM: 2.36}, spot=404.0, portfolio=pf)
    booked = [r.outcome.fees for r in out if r.outcome.fees is not None]
    assert booked, "no lesson recorded a fee at all"
    assert sum(booked) == pytest.approx(paid, abs=0.01), (
        f"the lessons charge ${sum(booked):.4f} against ${paid:.4f} really paid")


def test_a_contract_traded_twice_in_sequence_is_still_credited_in_full():
    """The case `realised_at_entry` was written for must not regress.

    Two SEQUENTIAL round trips are not one pool: the second decision reads a
    baseline of the first trip's result, so each keeps its own. Settled in the
    order they really occur -- the first lesson resolves before the contract is
    bought again, which is what `_attributed` is for.
    """
    pf = Portfolio(starting_cash=5000.0)
    lp = LearningLoop(horizon_min=5)

    _buy(pf, 1.00, 0)
    assert lp.record(decision_id="first", now=NOW, occ_symbol=SYM,
                     direction="up", confidence=0.6, event_class="structural",
                     sources=("chart",), level="L4", entry_price=1.00,
                     spot=400.0, quantity=1, portfolio=pf, venue="webull")
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=-1, price=2.00, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=2),
                       venue="webull"), fill_key="s1")      # +$100

    out = lp.settle(NOW + dt.timedelta(minutes=6),
                    marks={SYM: 2.00}, spot=404.0, portfolio=pf)
    assert [r.outcome.realised_pnl for r in out] == pytest.approx([100.0], abs=0.01)

    # Bought again only after the first lesson was graded.
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=1, price=1.00, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=7),
                       venue="webull"), fill_key="b2")
    assert lp.record(decision_id="second", now=NOW + dt.timedelta(minutes=7),
                     occ_symbol=SYM, direction="up", confidence=0.6,
                     event_class="structural", sources=("chart",), level="L4",
                     entry_price=1.00, spot=400.0, quantity=1, portfolio=pf,
                     venue="webull")
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=-1, price=1.50, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=9),
                       venue="webull"), fill_key="s2")      # +$50

    out2 = lp.settle(NOW + dt.timedelta(minutes=13),
                     marks={SYM: 1.50}, spot=404.0, portfolio=pf)
    assert [r.outcome.realised_pnl for r in out2] == pytest.approx([50.0], abs=0.01), \
        "a sequential re-entry is being credited with the earlier trip too"


def test_a_single_lot_is_unaffected_by_the_split():
    """The ordinary case -- one decision, one contract -- must keep its whole
    result. A denominator that crept above 1 here would quietly halve every
    lesson the bot has ever learned."""
    pf = Portfolio(starting_cash=5000.0)
    lp = LearningLoop(horizon_min=5)
    _buy(pf, 1.00, 0)
    assert lp.record(decision_id="only", now=NOW, occ_symbol=SYM,
                     direction="up", confidence=0.6, event_class="structural",
                     sources=("chart",), level="L4", entry_price=1.00,
                     spot=400.0, quantity=1, portfolio=pf, venue="webull")
    pf.apply_fill(Fill(occ_symbol=SYM, quantity=-1, price=2.00, fees=0.04,
                       filled_at=NOW + dt.timedelta(minutes=2),
                       venue="webull"), fill_key="s1")
    (r,) = lp.settle(NOW + dt.timedelta(minutes=6),
                     marks={SYM: 2.00}, spot=404.0, portfolio=pf)
    assert r.outcome.realised_pnl == pytest.approx(100.0, abs=0.01)
