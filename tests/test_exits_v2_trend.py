"""The trend exit (DESIGN-exits-v2.md section 3): TR-DON(N), profit-only,
signal on a bar's close and act on the next, off by default and gated by
``exit_trend_mode``.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    TrendVerdict,
    donchian_trend_verdict,
    should_exit,
)

NOW = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 10, 2)
OPENED_AT = dt.datetime(2026, 9, 24, 10, 0, tzinfo=ET)


def _bars(n=12, step_s=60, start=None, start_price=380.0, drift=0.0):
    start = start or (OPENED_AT - dt.timedelta(minutes=1))
    out = []
    px = start_price
    for i in range(n):
        out.append((start + dt.timedelta(seconds=step_s * i), px))
        px += drift
    return out


def decide(**kw):
    base = dict(now=NOW, entry_price=2.00, mark=2.00, opened_at=OPENED_AT,
                expiry=EXPIRY, theta=None,
                rules=ExitRules(trend_mode="act"), occ_symbol="TSLA260925C00380000")
    base.update(kw)
    return should_exit(**base)


# --------------------------------------------------- test_a_trend_exit_fired_on_a_bar_that_had_not_closed
def test_a_trend_exit_fired_on_a_bar_that_had_not_closed():
    """A bar stamped T is usable at T+60s or later (design section 3.1). A
    verdict computed from -- or timestamped at -- a bar that has not reached
    that age must never be allowed to fire: acting on it is the same-bar
    fill CLAUDE.md section 5 names as the most common way a backtest invents
    an edge, worn as a live decision instead.
    """
    forming_bar_ts = NOW - dt.timedelta(seconds=10)   # 10s old: not closed
    verdict = TrendVerdict(fired=True, bar_ts=forming_bar_ts, reason="edge")
    # In profit, so the only thing that can withhold TREND here is the bar's
    # age -- isolating the guard this test is named after from the separate
    # profit-only guard the next test covers.
    d = decide(trend_verdict=verdict, mark=2.50, sellable=2.50)
    assert d.reason is not ExitReason.TREND

    closed_bar_ts = NOW - dt.timedelta(seconds=90)    # well past T+60s
    verdict2 = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    d2 = decide(trend_verdict=verdict2, mark=2.50, sellable=2.50)   # in profit
    assert d2.reason is ExitReason.TREND


# ------------------------------------------ test_a_trend_exit_sold_a_losing_position_as_a_loss_cut
def test_a_trend_exit_sold_a_losing_position_as_a_loss_cut():
    """The measured record is 0 wins in 6 stops on the loss side (F10); a
    trend exit is a second stop on the same noise there, and the design
    keeps it profit-only by construction (section 3.3.3, D2). A losing
    position must never be closed under ``ExitReason.TREND``.
    """
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    d = decide(trend_verdict=verdict, mark=1.50, sellable=1.50)   # down 25%: a loss
    assert d.reason is not ExitReason.TREND

    # At exactly breakeven it also does not fire -- "in profit" is strict.
    d2 = decide(trend_verdict=verdict, mark=2.00, sellable=2.00)
    assert d2.reason is not ExitReason.TREND

    # A move that clears both the price and the fee-netted profit floor
    # (see test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees
    # for the netting itself), and stays under the +50% TARGET threshold so
    # TREND is actually the reason under test, does fire.
    d3 = decide(trend_verdict=verdict, mark=2.60, sellable=2.60)
    assert d3.reason is ExitReason.TREND


# ---------------------- test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees
def test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees():
    """DESIGN-exits-v2.md section 3.3 point 3 defines "in profit" as
    fee-netted: ``(sellable - avg_cost)*100*qty - exit fees > 0``
    (fees.py:278), not the raw price change ``should_exit`` used to check.
    Round-trip friction runs $15-46 a contract (CLAUDE.md section 4), so a
    gross cent of profit is not a real one, and firing TREND on it is a
    disguised second stop wearing a profit-only label -- exactly the harm
    section 3.3's profit-only gate exists to rule out (F10).
    """
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")

    # Gross +$5 on 1 contract (mark 2.05 vs entry 2.00): profitable on raw
    # price alone, but nowhere near the conservative assumed exit fee.
    d = decide(trend_verdict=verdict, mark=2.05, sellable=2.05, qty=1)
    assert d.reason is not ExitReason.TREND

    # The caller's own measured fee figure must also be netted, not only the
    # conservative default.
    d2 = decide(trend_verdict=verdict, mark=2.05, sellable=2.05, qty=1,
                exit_fees=20.0)
    assert d2.reason is not ExitReason.TREND

    # A gross move large enough to clear even the conservative assumed fee
    # (and still under the +50% TARGET threshold, so TREND is what fires)
    # still fires -- this is not a stealth freeze of the whole exit.
    d3 = decide(trend_verdict=verdict, mark=2.60, sellable=2.60, qty=1)
    assert d3.reason is ExitReason.TREND

    # The assumed conservative fee scales with quantity (real per-contract
    # exit fees do too, fees.py:278): raising qty alone cannot turn the same
    # losing-after-fees per-contract move into a fee-netted profit.
    d4 = decide(trend_verdict=verdict, mark=2.05, sellable=2.05, qty=10)
    assert d4.reason is not ExitReason.TREND


# --------------------------------------- test_a_cross_before_the_entry_was_read_as_a_new_trend_signal
def test_a_cross_before_the_entry_was_read_as_a_new_trend_signal():
    """``bar_ts`` before ``opened_at`` must never be read as a signal on this
    position: it describes the market the position was opened *into*, not
    one it is being held into. Guarded twice -- inside
    ``donchian_trend_verdict``, which only ever looks at bars at or after
    entry, and again as a defence in depth inside ``should_exit`` itself.
    """
    # A call, monotonically falling straight through the entry: 15 one-minute
    # closes before ``opened_at`` and only 3 after it. If the pre-entry bars
    # leaked into the window (the mistake this test is named after), the
    # newest close would read as a new N=10-bar low against a window padded
    # out with pre-entry history and fire. Filtered correctly, only 3 bars
    # exist since entry -- short of the N=10 floor -- so the verdict is
    # "insufficient", never "fired", regardless of which way the price moved.
    pre = [(OPENED_AT - dt.timedelta(minutes=16 - i), 500.0 - 6.0 * i)
           for i in range(15)]
    post = [
        (OPENED_AT + dt.timedelta(minutes=1), 410.0),
        (OPENED_AT + dt.timedelta(minutes=2), 405.0),
        (OPENED_AT + dt.timedelta(minutes=3), 400.0),
    ]
    closes = pre + post
    verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=closes, opened_at=OPENED_AT,
        n=10,
    )
    assert verdict.fired is False

    # should_exit's own defence: even handed a verdict whose bar_ts predates
    # entry, it must not fire.
    stale_cross = TrendVerdict(fired=True,
                                bar_ts=OPENED_AT - dt.timedelta(minutes=1),
                                reason="edge before entry")
    d = decide(trend_verdict=stale_cross, mark=2.50, sellable=2.50)
    assert d.reason is not ExitReason.TREND


def test_donchian_call_fires_on_a_new_low_that_still_holds():
    closes = _bars(n=12, drift=-1.0)   # steadily falling underlying
    verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=closes, opened_at=OPENED_AT,
        n=10,
    )
    assert verdict.fired is True


def test_donchian_put_uses_the_opposite_edge():
    closes = _bars(n=12, drift=+1.0)   # steadily rising underlying
    call_verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=closes, opened_at=OPENED_AT,
        n=10,
    )
    assert call_verdict.fired is False   # a rise is not adverse to a call

    put_verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925P00380000", closes=closes, opened_at=OPENED_AT,
        n=10,
    )
    assert put_verdict.fired is True     # the same rise is adverse to a put


def test_trend_withdraws_once_the_state_recovers():
    """Section 3.3.2: an unfilled trend exit persists only while the adverse
    state still holds on the newest closed bar; it withdraws when the trend
    recovers."""
    closes = _bars(n=10, drift=-1.0)
    fell = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=closes, opened_at=OPENED_AT,
        n=8,
    )
    assert fell.fired is True

    recovered = [*closes, (closes[-1][0] + dt.timedelta(seconds=60),
                           closes[-1][1] + 50.0)]
    recovered_verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=recovered,
        opened_at=OPENED_AT, n=8,
    )
    assert recovered_verdict.fired is False


# ---------------------------------------------------------- off by default / shadow does not act
def test_shadow_mode_never_fires_the_exit():
    """``act`` is the only mode that may close a position; ``shadow`` (and
    ``off``) compute the same verdict for measurement only."""
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    shadow = decide(trend_verdict=verdict, mark=2.50, sellable=2.50,
                    rules=ExitRules(trend_mode="shadow"))
    assert shadow.reason is not ExitReason.TREND

    off = decide(trend_verdict=verdict, mark=2.50, sellable=2.50,
                 rules=ExitRules(trend_mode="off"))
    assert off.reason is not ExitReason.TREND
