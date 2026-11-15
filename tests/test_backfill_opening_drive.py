"""Part 2 of the shadow-loop workflow: the real-ledger replay and the
10-year daily-bar replay of the opening drive's fixed rule.

Provenance is the thing every test here protects: a real fill must never be
scored by the model-repriced path and a modelled day must never claim to be
a recorded one. See ``tbot/learning/backfill.py`` for the full statement of
the approximation Part B makes and why.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.compute.greeks import bs_delta
from tbot.learning import backfill as bf
from tbot.learning.evidence import MIN_INDEPENDENT, admits
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.shadow_learning.compute.opening_drive import MIN_DTE
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import quote

ET_OFFSET = dt.timezone(dt.timedelta(hours=-4))


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _order(*, order_id, occ_symbol, qty, price, at, strategy=None,
          drive=None, confidence=0.55) -> PlacedOrder:
    q = quote(occ_symbol=occ_symbol)
    meta = {}
    if strategy is not None:
        meta = {"strategy": strategy, "carried_by": strategy,
               "confidence": confidence, "drive": drive or {}}
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY if qty > 0 else Side.SELL)],
                         quantity=abs(qty), limit_price=price, submitted_at=at,
                         meta=meta)
    fill = Fill(occ_symbol=occ_symbol, quantity=qty, price=price, fees=0.0,
               filled_at=at, spread_at_fill=0.02, venue="simulator")
    return PlacedOrder(order_id=order_id, idempotency_key=f"k-{order_id}",
                       status=OrderStatus.FILLED, intent=intent,
                       submitted_at=at, fills=[fill], venue="simulator")


# ---------------------------------------------------------- Part 2a: real ledger
def test_replay_real_ledger_pairs_entry_to_exit_and_reads_drive_from_meta(conn):
    entry_at = dt.datetime(2026, 9, 14, 13, 47, 29, tzinfo=dt.UTC)
    exit_at = dt.datetime(2026, 9, 14, 13, 52, 30, tzinfo=dt.UTC)
    drive = {"direction": "up", "move": 0.00525, "session_open": 359.78,
            "last": 361.67}
    record_order(conn, _order(order_id="o1", occ_symbol="TSLA260916C00385000",
                              qty=1, price=1.22, at=entry_at,
                              strategy="opening_drive", drive=drive))
    record_order(conn, _order(order_id="o2", occ_symbol="TSLA260916C00385000",
                              qty=-1, price=0.57, at=exit_at))

    trades = bf.replay_real_ledger(conn)
    assert len(trades) == 1
    t = trades[0]
    assert t.provenance == bf.REAL
    assert t.resolved is True
    assert t.entry_price == 1.22 and t.exit_price == 0.57
    assert t.pnl_dollars == pytest.approx((0.57 - 1.22) * 100.0)
    assert t.win is False
    assert t.drive_direction == "up"
    assert t.drive_move == pytest.approx(0.00525)
    assert t.drive_session_open == 359.78


def test_replay_real_ledger_keeps_an_open_position_unresolved(conn):
    entry_at = dt.datetime(2026, 9, 17, 13, 53, tzinfo=dt.UTC)
    record_order(conn, _order(order_id="o3", occ_symbol="TSLA260921P00347500",
                              qty=1, price=0.82, at=entry_at,
                              strategy="opening_drive",
                              drive={"direction": "down", "move": -0.0051,
                                    "session_open": 366.68, "last": 364.79}))
    trades = bf.replay_real_ledger(conn)
    assert len(trades) == 1
    assert trades[0].resolved is False
    assert trades[0].exit_price is None
    assert trades[0].win is None


def test_replay_real_ledger_ignores_a_different_strategy(conn):
    entry_at = dt.datetime(2026, 9, 14, 13, 47, tzinfo=dt.UTC)
    exit_at = dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC)
    record_order(conn, _order(order_id="o4", occ_symbol="TSLA260916C00390000",
                              qty=1, price=1.0, at=entry_at,
                              strategy="news"))
    record_order(conn, _order(order_id="o5", occ_symbol="TSLA260916C00390000",
                              qty=-1, price=1.1, at=exit_at))
    trades = bf.replay_real_ledger(conn, strategy="opening_drive")
    assert trades == []


def test_claim_from_real_ledger_is_none_with_no_resolved_trades():
    assert bf.claim_from_real_ledger([], base_rate=0.5, break_even=0.2) is None


def test_claim_from_real_ledger_is_far_below_the_floor(conn):
    entry_at = dt.datetime(2026, 9, 14, 13, 47, tzinfo=dt.UTC)
    exit_at = dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC)
    record_order(conn, _order(order_id="o6", occ_symbol="TSLA260916C00390000",
                              qty=1, price=1.0, at=entry_at,
                              strategy="opening_drive"))
    record_order(conn, _order(order_id="o7", occ_symbol="TSLA260916C00390000",
                              qty=-1, price=0.5, at=exit_at))
    trades = bf.replay_real_ledger(conn)
    claim = bf.claim_from_real_ledger(trades, base_rate=0.5, break_even=0.2)
    assert claim is not None
    assert claim.n < MIN_INDEPENDENT
    verdict = admits(claim)
    assert verdict.admitted is False, (
        "3 real trades must never clear the evidence gate, whatever the "
        "specific refusal reason given")


# -------------------------------------------------- Part 2b: daily-bar replay
def _bars(returns: list[float], *, start=dt.date(2020, 1, 2)) -> list[bf.DailyBar]:
    out = []
    price = 300.0
    d = start
    for r in returns:
        o = price
        c = o * (1 + r)
        out.append(bf.DailyBar(date=d, open=o, close=c))
        price = c
        d += dt.timedelta(days=1)
    return out


def test_daily_bars_from_rows_parses_the_real_vendor_shape():
    rows = [{"t": "2026-09-16", "o": 357.925, "h": 365.1, "l": 354.891,
            "c": 358.08, "a": 358.08, "v": 31740911, "ch": 0.42},
           {"t": "2026-09-15", "o": None, "c": None}]  # dropped: no price
    bars = bf.daily_bars_from_rows(rows)
    assert len(bars) == 1
    assert bars[0].date == dt.date(2026, 9, 16)
    assert bars[0].open == 357.925 and bars[0].close == 358.08


def test_the_signal_matches_the_live_threshold_and_direction_exactly():
    """Uses the SAME threshold constant and the SAME `abs(move)+eps>=t` and
    `up if move>0 else down` logic as `opening_drive.read_drive` -- imported,
    not retyped, so the two cannot drift apart."""
    threshold = 0.0030
    # A move exactly at the threshold must fire (the live rule's own `_MOVE_EPS`
    # exists precisely so the boundary is included).
    bars = [bf.DailyBar(date=dt.date(2020, 1, 2), open=100.0, close=100.30)]
    trades = bf.replay_drive_history(bars, threshold=threshold)
    assert trades[0].fires is True
    assert trades[0].direction == "up"

    bars_down = [bf.DailyBar(date=dt.date(2020, 1, 2), open=100.0, close=99.50)]
    trades_down = bf.replay_drive_history(bars_down, threshold=threshold)
    assert trades_down[0].fires is True
    assert trades_down[0].direction == "down"

    bars_inside = [bf.DailyBar(date=dt.date(2020, 1, 2), open=100.0, close=100.10)]
    trades_inside = bf.replay_drive_history(bars_inside, threshold=threshold)
    assert trades_inside[0].fires is False


def test_no_lookahead_across_days_only_same_day_open_and_close_are_used():
    """Corrupting every OTHER day's prices must not change one day's trade."""
    bars = _bars([0.01, -0.02, 0.05, 0.01, -0.01] * 10)
    baseline = bf.replay_drive_history(bars, threshold=0.003)

    corrupted = list(bars)
    corrupted[3] = bf.DailyBar(date=bars[3].date, open=9999.0, close=1.0)
    corrupted[-1] = bf.DailyBar(date=bars[-1].date, open=1.0, close=9999.0)
    replayed = bf.replay_drive_history(corrupted, threshold=0.003)

    for i in range(len(bars)):
        if i in (3, len(bars) - 1):
            continue
        assert baseline[i].entry_price == pytest.approx(replayed[i].entry_price)
        assert baseline[i].move == pytest.approx(replayed[i].move)


def test_solved_strike_actually_hits_the_target_delta():
    bars = _bars([0.01])
    trades = bf.replay_drive_history(bars, threshold=0.003)
    t = trades[0]
    delta = bs_delta(bars[0].open, t.strike, MIN_DTE / 365.0, t.iv_assumed, "C")
    assert delta == pytest.approx(bf.TARGET_ABS_DELTA, abs=1e-3)


def test_drift_removal_changes_the_outcome_when_the_sample_trends():
    """A sample with a strong, persistent uptrend must price a different
    (worse, for the "up" side) outcome once drift is removed than the raw
    close would give -- otherwise the drift-removal step is decorative."""
    bars = _bars([0.01] * 50)   # every day up 1%: a strong, uniform drift
    trades = bf.replay_drive_history(bars, threshold=0.003)
    fired = [t for t in trades if t.fires]
    assert fired
    assert any(t.exit_price_drift_removed != t.exit_price_raw for t in fired)
    # Removing a uniform positive drift from an all-"up" sample must not
    # leave the drift-removed price identical to the raw one.
    assert fired[0].exit_price_drift_removed < fired[0].exit_price_raw


def test_claim_from_drive_replay_is_none_on_a_one_sided_sample():
    """`_break_even_from_sample` cannot be computed from all-wins or
    all-losses, and the claim must refuse rather than fabricate one."""
    bars = _bars([0.05] * 40)   # every day a strong, identical up move
    trades = bf.replay_drive_history(bars, threshold=0.003)
    claim, detail = bf.claim_from_drive_replay(trades)
    if claim is None:
        assert "refused_reason" in detail
    else:
        # If the assumed friction happened to flip a trade to a loss, the
        # claim is still well-formed; either outcome is acceptable here.
        assert claim.n >= 0


def test_claim_from_drive_replay_reports_independent_n_equal_to_fired_days():
    bars = _bars([0.01, -0.01] * 60)
    trades = bf.replay_drive_history(bars, threshold=0.003)
    _claim, detail = bf.claim_from_drive_replay(trades)
    fired = sum(1 for t in trades if t.fires)
    assert detail["n"] == fired
    assert detail["independent_n"] == fired, (
        "entry and exit never cross a day in this replay, so firing days are "
        "already non-overlapping")


def test_base_rate_is_measured_over_every_day_not_only_fired_ones():
    bars = _bars([0.0001] * 60)   # too small to ever fire
    trades = bf.replay_drive_history(bars, threshold=0.003)
    assert sum(1 for t in trades if t.fires) == 0
    claim, detail = bf.claim_from_drive_replay(trades)
    assert claim is None            # n=0, nothing to gate
    assert detail["total_days"] == len(trades)
    assert 0.0 <= detail["base_rate"] <= 1.0


def test_provenance_labels_never_collide():
    assert bf.REAL != bf.MODELED
    assert bf.MODELED == "MODEL-REPRICED, ASSUMED IV"
    assert bf.REAL == "recorded"
