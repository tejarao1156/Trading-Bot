"""The backtester, and the look-ahead protections it exists to enforce."""
import dataclasses
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.research.backtest import Backtester, LookAheadError, Signal
from tbot.research.strategy import Category, Horizon, StrategySpec

SYM = "TSLA260918C00380000"
T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


def quote(price=4.00, spread=0.10, symbol=SYM) -> OptionQuote:
    half = spread / 2
    return OptionQuote(
        occ_symbol=symbol, root="TSLA", expiry=dt.date(2026, 9, 18), right="C",
        strike=380.0, bid=price - half, ask=price + half, bid_size=50, ask_size=50,
        last=price, volume=100, open_interest=1000, iv=0.45, delta=0.5,
        gamma=0.01, theta=-0.5, vega=0.2,
    )


def snap(price=4.00, *, minutes=0, spread=0.10, source="cboe_delayed",
         quotes=None) -> ChainSnapshot:
    ts = T0 + dt.timedelta(minutes=minutes)
    return ChainSnapshot(
        source=source, snapshot_ts=ts, ingest_ts=ts, spot=372.8,
        quotes=quotes if quotes is not None else [quote(price, spread)],
    )


def spec() -> StrategySpec:
    return StrategySpec(
        strategy_id="T1", name="test", category=Category.MOMENTUM,
        horizon=Horizon.SWING,
        entry_rule="open on the first snapshot for testing purposes",
        exit_rule="close on the configured snapshot index",
        stop_rule="exit at a forty percent loss of debit",
        take_profit_rule="exit at ten times measured friction",
        filters="none for this fixture", position_sizing="one contract",
        when_not_to_trade="never during a volatility kink",
        hypothesis="a fixture", why_edge="a fixture", main_risk="a fixture",
    )


def open_then_close(open_at=0, close_at=2):
    """A strategy that opens at one snapshot index and closes at another."""
    state = {"n": -1}

    def strategy(snapshot, positions):
        state["n"] += 1
        if state["n"] == open_at:
            return [Signal(SYM, "open")]
        if state["n"] == close_at and positions:
            return [Signal(SYM, "close")]
        return []

    return strategy


# ------------------------------------------------------------------ mechanics
def test_a_round_trip_produces_one_trade():
    snaps = [snap(4.00), snap(4.00, minutes=5), snap(6.00, minutes=10),
             snap(6.00, minutes=15)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    assert len(r.trades) == 1


def test_a_fill_happens_on_the_next_snapshot_not_the_signal_snapshot():
    """EC-41: deciding and filling on the same observation invents an edge.

    The signal fires at snapshot 0 where the price is $2. The fill must use
    snapshot 1's price of $4.80. Entry and exit then both occur at $4.80, so the
    trade is flat before costs. Had the engine filled on the signal snapshot it
    would have bought at $2 and sold at $4.80, showing a $280 gain that never
    existed.
    """
    snaps = [snap(2.00), snap(4.80, minutes=5), snap(4.80, minutes=10),
             snap(4.80, minutes=15)]
    r = Backtester(crossing=0.0).run(spec(), snaps, open_then_close(0, 2))
    assert len(r.trades) == 1
    assert r.trades[0].pnl == pytest.approx(-r.trades[0].fees, abs=0.01)
    assert r.trades[0].pnl > -1.0, "a same-bar fill would have shown a $280 gain"


def test_a_profitable_move_is_recorded_net_of_costs():
    snaps = [snap(4.00), snap(4.00, minutes=5), snap(6.00, minutes=10),
             snap(6.00, minutes=15)]
    r = Backtester(crossing=0.0).run(spec(), snaps, open_then_close(0, 2))
    t = r.trades[0]
    assert t.pnl > 0
    assert t.pnl < 200.0, "costs must reduce the gross move"


def test_crossing_the_spread_costs_money_even_on_a_flat_market():
    """The dominant cost at this account size."""
    snaps = [snap(4.00, spread=0.40) for _ in range(4)]
    snaps = [dataclasses.replace(s, snapshot_ts=T0 + dt.timedelta(minutes=5 * i),
                                 ingest_ts=T0 + dt.timedelta(minutes=5 * i))
             for i, s in enumerate(snaps)]
    r = Backtester(crossing=1.0).run(spec(), snaps, open_then_close(0, 2))
    assert r.trades[0].pnl < 0


def test_friction_is_recorded_separately_from_fees():
    snaps = [snap(4.00, spread=0.30, minutes=5 * i) for i in range(4)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    t = r.trades[0]
    assert t.friction > 0
    assert t.fees > 0
    assert t.friction > t.fees * 10, "spread dominates fees, as measured"


# --------------------------------------------------------------- protections
def test_out_of_order_snapshots_are_refused():
    """A backtest fed shuffled data would silently look ahead."""
    snaps = [snap(4.00, minutes=10), snap(4.00, minutes=0)]
    with pytest.raises(LookAheadError, match="out of order"):
        Backtester().run(spec(), snaps, open_then_close())


def test_mixing_sources_is_refused():
    """EC-31: Cboe and Nasdaq disagreed on volume by 3x on the same day."""
    snaps = [snap(4.00), snap(4.00, minutes=5, source="nasdaq")]
    with pytest.raises(LookAheadError, match="mixed sources"):
        Backtester().run(spec(), snaps, open_then_close())


def test_the_strategy_never_sees_a_future_snapshot():
    seen: list[dt.datetime] = []

    def recorder(snapshot, positions):
        seen.append(snapshot.snapshot_ts)
        return []

    snaps = [snap(4.00, minutes=5 * i) for i in range(5)]
    Backtester().run(spec(), snaps, recorder)
    assert seen == sorted(seen)
    assert len(seen) == 5


def test_the_strategy_receives_a_copy_of_positions_not_the_live_dict():
    """A strategy must not be able to mutate the engine's state."""
    def meddler(snapshot, positions):
        positions.clear()
        return [Signal(SYM, "open")] if not positions else []

    snaps = [snap(4.00, minutes=5 * i) for i in range(4)]
    r = Backtester().run(spec(), snaps, meddler)
    assert r.skipped.get("already open", 0) > 0, "engine state survived the meddling"


# ------------------------------------------------------------------- skips
def test_an_untradeable_quote_is_skipped_and_counted():
    bad = dataclasses.replace(quote(), bid=0.0)
    snaps = [snap(4.00), snap(quotes=[bad], minutes=5),
             snap(4.00, minutes=10), snap(4.00, minutes=15)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    assert r.skipped.get("no two-sided quote") == 1
    assert r.trades == []


def test_a_position_over_the_cap_is_skipped():
    snaps = [snap(50.00, minutes=5 * i) for i in range(4)]
    r = Backtester(starting_equity=2000.0).run(spec(), snaps, open_then_close(0, 2))
    assert r.skipped.get("exceeds position cap") == 1


def test_a_missing_contract_at_fill_time_is_skipped():
    snaps = [snap(4.00), snap(quotes=[], minutes=5), snap(4.00, minutes=10)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 5))
    assert r.skipped.get("contract absent at fill") == 1


def test_a_close_without_a_position_is_skipped():
    def only_close(snapshot, positions):
        return [Signal(SYM, "close")]

    snaps = [snap(4.00, minutes=5 * i) for i in range(3)]
    r = Backtester().run(spec(), snaps, only_close)
    assert r.skipped.get("close without a position", 0) > 0


def test_a_position_that_cannot_be_exited_stays_open():
    """Failing to sell must not silently delete the position."""
    bad = dataclasses.replace(quote(), bid=0.0)
    snaps = [snap(4.00), snap(4.00, minutes=5), snap(4.00, minutes=10),
             snap(quotes=[bad], minutes=15), snap(4.00, minutes=20)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    assert r.skipped.get("no exit quote") == 1
    assert r.trades == []


# ------------------------------------------------------------------ stress
def test_widening_the_spread_is_the_stress_that_matters():
    """Measured: fees are $0.09-0.12 per round trip against $20-45 of bid-ask."""
    snaps = [snap(4.00, spread=0.20, minutes=5 * i) for i in range(4)]
    normal = Backtester(crossing=1.0).run(spec(), snaps, open_then_close(0, 2))
    stressed = Backtester(crossing=1.0, stress_spread_multiplier=3.0).run(
        spec(), snaps, open_then_close(0, 2))
    assert stressed.trades[0].pnl < normal.trades[0].pnl


# -------------------------------------------------------------- provenance
def test_provenance_is_carried_into_every_trade():
    snaps = [snap(4.00, minutes=5 * i) for i in range(4)]
    r = Backtester(provenance="M").run(spec(), snaps, open_then_close(0, 2))
    assert r.trades[0].provenance == "M"
    assert r.metrics.provenance == "M"


def test_a_small_backtest_reports_insufficient_rather_than_a_win_rate():
    snaps = [snap(4.00, minutes=5 * i) for i in range(4)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    assert r.metrics.insufficient
    assert "INSUFFICIENT" in r.summary()


def test_snapshots_seen_is_reported():
    snaps = [snap(4.00, minutes=5 * i) for i in range(7)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    assert r.snapshots_seen == 7
