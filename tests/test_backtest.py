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


# ---------------------------------------------------------------------------
# Blind audit W6 regressions. Each test is named after the mistake it catches.
# ---------------------------------------------------------------------------
AFTER_EXPIRY = dt.datetime(2026, 9, 19, 14, 0, tzinfo=dt.UTC)   # SYM expires 9/18


def test_an_option_left_to_expire_worthless_is_never_booked_as_a_loss():
    """A held contract that vanished from later snapshots was never closed and
    never settled: trades 0, equity [2000.0], and the ~$400 premium paid for an
    option that expired out of the money appeared nowhere."""
    snaps = [snap(4.00), snap(4.00, minutes=5),
             dataclasses.replace(snap(quotes=[]), snapshot_ts=AFTER_EXPIRY,
                                 ingest_ts=AFTER_EXPIRY)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 99))
    assert len(r.trades) == 1, "expiry closes the position"
    t = r.trades[0]
    # Spot 372.8 against a 380 call: worthless. The whole debit is lost.
    assert t.pnl == pytest.approx(-4.05 * 100.0 - t.fees, abs=0.01)
    assert r.equity[-1] < 2000.0 - 400.0


def test_an_expired_option_in_the_money_is_settled_at_zero():
    """Requirement zero, the other direction: settlement is at intrinsic from
    the last pre-expiry spot, not at a blanket zero."""
    last_day = dt.datetime(2026, 9, 18, 18, 0, tzinfo=dt.UTC)     # 14:00 ET
    snaps = [snap(4.00), snap(4.00, minutes=5),
             dataclasses.replace(snap(quotes=[]), snapshot_ts=last_day,
                                 ingest_ts=last_day, spot=390.0),
             dataclasses.replace(snap(quotes=[]), snapshot_ts=AFTER_EXPIRY,
                                 ingest_ts=AFTER_EXPIRY, spot=300.0)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 99))
    assert len(r.trades) == 1
    t = r.trades[0]
    assert t.pnl == pytest.approx((10.0 - 4.05) * 100.0 - t.fees, abs=0.01)


def test_a_position_still_open_at_the_end_of_data_is_silently_forgotten():
    """An unexpired position left open when the stream ended was neither marked
    nor reported. It is not invented into a trade; it is counted and the result
    says its numbers exclude it."""
    snaps = [snap(4.00), snap(4.00, minutes=5), snap(quotes=[], minutes=10),
             snap(quotes=[], minutes=15)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 99))
    assert r.trades == []
    assert r.skipped.get("unrealised at end") == 1
    assert r.metrics.insufficient
    assert "open positions unmarked" in r.metrics.reason


def _many(n):
    syms = [f"TSLA260918C00{380 + i:03d}000" for i in range(n)]

    def strategy(snapshot, positions):
        return [Signal(s, "open") for s in syms] if snapshot.snapshot_ts == T0 else []

    def snaps():
        qs = [quote(4.15, 0.10, symbol=s) for s in syms]
        return [snap(quotes=qs, minutes=5 * i) for i in range(3)]

    return strategy, snaps()


def test_open_positions_commit_more_premium_than_the_account_holds():
    """Each position was checked against the 25% cap and nothing checked the
    portfolio: ten signals on 4.15 contracts held ~$4,200 of premium against a
    $2,000 account."""
    strategy, snaps = _many(10)
    held = {}

    def recorder(snapshot, positions):
        held.update(positions)
        return strategy(snapshot, positions)

    r = Backtester(starting_equity=2000.0).run(spec(), snaps, recorder)
    committed = sum(p.entry_price * 100.0 * p.quantity for p in held.values())
    assert committed <= 2000.0
    # Requirement zero: what the cash does cover is still bought.
    assert len(held) == 4, "four $420 positions fit in $2,000; the fifth does not"
    assert r.skipped.get("exceeds cash") == 6


def test_friction_charges_the_full_spread_when_only_part_was_crossed():
    """Friction was booked as a full half-spread per leg whatever the crossing,
    so a flat 4.00 mid showed gross_pnl +20 and friction 40 when the true
    mid-to-mid gross was 0 and the spread paid was $20."""
    snaps = [snap(4.00, spread=0.40, minutes=5 * i) for i in range(4)]
    r = Backtester(crossing=0.5).run(spec(), snaps, open_then_close(0, 2))
    t = r.trades[0]
    assert t.gross_pnl == pytest.approx(0.0, abs=1e-9)
    assert t.friction == pytest.approx(20.0, abs=1e-9)


def test_the_default_simulator_crosses_only_half_of_the_spread():
    """crossing defaulted to 0.5, a quarter spread each way, where CLAUDE.md
    requires a pessimistic simulator and broker/simulator.py defaults to 1.0."""
    snaps = [snap(4.00, spread=0.40, minutes=5 * i) for i in range(4)]
    r = Backtester().run(spec(), snaps, open_then_close(0, 2))
    t = r.trades[0]
    assert t.pnl == pytest.approx(-40.0 - t.fees, abs=1e-6)


def test_two_snapshots_at_the_same_instant_let_a_signal_fill_at_its_own_time():
    """The ordering guard was `<`, so equal timestamps passed and a signal from
    the first snapshot filled on the second at its own decision instant."""
    snaps = [snap(4.00), snap(4.00), snap(4.00, minutes=5)]
    with pytest.raises(LookAheadError, match="out of order"):
        Backtester().run(spec(), snaps, open_then_close(0, 2))


def test_an_unknown_signal_action_is_silently_dropped():
    """Signal(SYM, 'buy') for three snapshots gave skipped {} and trades 0, so
    a strategy typo read as 'no trades'."""
    def typo(snapshot, positions):
        return [Signal(SYM, "buy")]

    snaps = [snap(4.00, minutes=5 * i) for i in range(3)]
    r = Backtester().run(spec(), snaps, typo)
    assert r.skipped.get("unknown action 'buy'") == 2
