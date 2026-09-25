"""The trend exit (DESIGN-exits-v2.md section 3): TR-DON(N), profit-only,
signal on a bar's close and act on the next, off by default and gated by
``exit_trend_mode``.
"""
from __future__ import annotations

import datetime as dt

import pytest
from freezegun import freeze_time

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


# --------------------------------------------- test_a_naive_trend_bar_stamp_raised_inside_should_exit
def test_a_naive_trend_bar_stamp_raised_inside_should_exit():
    """CLAUDE.md section 1: a naive datetime is an error, not a
    default-to-UTC guess. ``should_exit`` compares ``trend_verdict.bar_ts``
    against the aware ``now`` and ``opened_at`` it already requires -- a
    naive ``bar_ts`` reaching that comparison would either raise a bare,
    confusing ``TypeError`` far from its actual cause, or -- had an
    intervening ``.astimezone()`` call silently read it as the host's zone
    -- mis-time a bar by hours without raising at all. ``TrendVerdict``
    refuses a naive ``bar_ts`` at construction instead, so the error surfaces
    at the one place that knows what went wrong: the caller building the
    verdict that is about to feed ``should_exit``.
    """
    naive_bar_ts = dt.datetime(2026, 9, 24, 10, 58, 30)   # no tzinfo

    with pytest.raises(ValueError):
        TrendVerdict(fired=True, bar_ts=naive_bar_ts, reason="edge")

    # A verdict built through some other path that skips the constructor's
    # own guard (a mock, or a future refactor) must still not be silently
    # mis-timed inside should_exit -- comparing it against the aware `now`
    # this function already requires raises TypeError rather than guessing.
    class _BypassedVerdict:
        fired = True
        bar_ts = naive_bar_ts
        reason = "edge"

    with pytest.raises(TypeError):
        decide(trend_verdict=_BypassedVerdict(), mark=2.50, sellable=2.50)

    # An aware bar_ts is unaffected -- this is not a blanket refusal of the
    # field.
    aware = TrendVerdict(fired=True, bar_ts=NOW - dt.timedelta(seconds=90),
                         reason="edge")
    assert aware.bar_ts is not None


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
    A caller-supplied ``exit_fees`` -- the real, measured cost of the sale
    -- must always be netted, even against a gross profit; firing TREND
    without netting it is a disguised second stop wearing a profit-only
    label -- exactly the harm section 3.3's profit-only gate exists to rule
    out (F10).

    Uses an explicit ``exit_fees`` throughout rather than the module's own
    conservative default: the default is fees.py's own small per-contract
    regulatory/commission/venue cost (see
    ``test_the_trend_profit_check_counted_the_spread_twice``), and a
    same-order-of-magnitude gross move would clear it on its own, which
    would not isolate the netting logic this test is named after.
    """
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")

    # Gross +$5 on 1 contract (mark 2.05 vs entry 2.00): profitable on raw
    # price alone, but a real, measured $20 exit cost turns it into a net
    # loss.
    d = decide(trend_verdict=verdict, mark=2.05, sellable=2.05, qty=1,
               exit_fees=20.0)
    assert d.reason is not ExitReason.TREND

    # A gross move large enough to clear that $20 cost (and still under the
    # +50% TARGET threshold, so TREND is what fires) does fire -- this is
    # not a stealth freeze of the whole exit.
    d3 = decide(trend_verdict=verdict, mark=2.60, sellable=2.60, qty=1,
                exit_fees=20.0)
    assert d3.reason is ExitReason.TREND

    # The real cost scales with quantity (fees.py:278): 10x the fee still
    # blocks the same per-contract move that a single contract's fee did
    # not clear either.
    d4 = decide(trend_verdict=verdict, mark=2.05, sellable=2.05, qty=10,
                exit_fees=200.0)
    assert d4.reason is not ExitReason.TREND


# ------------------------------------------------ test_the_trend_exit_priced_the_sale_at_a_mid_nobody_bid
def test_the_trend_exit_priced_the_sale_at_a_mid_nobody_bid():
    """Unknown is not zero (CLAUDE.md section 2). STOP and TRAIL both fall
    back from ``sellable`` to ``mark`` when the spread cannot be read,
    because firing late on a stale mark is worse than firing on it at all --
    but TREND is optional and profit-only, so there is no equivalent case
    where it *must* fire on a price nobody actually bid. Design section 3.3
    point 3 defines the profit check on ``sellable`` specifically. With
    ``sellable`` absent, unreadable or non-positive, TREND must be withheld,
    never priced at the mid.
    """
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")

    # No sellable at all: with the old mark-fallback (`fire_price`), this
    # would have fired on the mid, 2.60.
    d = decide(trend_verdict=verdict, mark=2.60, sellable=None)
    assert d.reason is not ExitReason.TREND

    # Non-finite and non-positive sellables must be refused the same way,
    # not just a bare `None`.
    d2 = decide(trend_verdict=verdict, mark=2.60, sellable=float("nan"))
    assert d2.reason is not ExitReason.TREND
    d3 = decide(trend_verdict=verdict, mark=2.60, sellable=0.0)
    assert d3.reason is not ExitReason.TREND

    # The identical inputs, with a real sellable this time, DO fire -- this
    # is not a stealth freeze of TREND altogether.
    d4 = decide(trend_verdict=verdict, mark=2.60, sellable=2.60)
    assert d4.reason is ExitReason.TREND


# ------------------------------------------- test_the_trend_profit_check_counted_the_spread_twice
def test_the_trend_profit_check_counted_the_spread_twice():
    """The fee-netted profit check (section 3.3 point 3) already prices the
    sale at ``sellable`` -- the bid -- so the position's own half of the
    round-trip spread is already inside ``fire_price - entry_price``
    before any fee is subtracted. A default ``trend_exit_fees_assumed``
    derived from CLAUDE.md section 4's $15-46 *bid-ask round-trip* figure
    subtracted that same spread a second time: measured, it made TREND
    unreachable before TARGET for any entry below $0.92 (it needed more
    than +92% at a $0.50 entry) even though nothing about the trade was a
    net loser -- the whole cost was just being charged twice on paper. The
    assumed default must come from ``tbot.broker.fees`` (fees.py:278)
    instead, which is a few cents per contract, not tens of dollars.

    ``trend_exit_fees_assumed`` is ``None`` on a bare ``ExitRules()`` (round
    3, N1: nothing in the dataclass may read configuration at construction
    time -- see ``test_importing_the_exit_rules_latched_the_commission_before_dotenv``),
    so the "small, real figure" claim is checked against what
    ``should_exit`` actually resolves and spends when it is not supplied,
    not against the field's own bare default.
    """
    from tbot.risk.exits import ExitRules as _ExitRules
    from tbot.risk.exits import _default_trend_exit_fee

    # The field itself carries no eager default any more (N1).
    assert _ExitRules().trend_exit_fees_assumed is None

    # The fix itself: what's actually spent is a small, real
    # regulatory/commission figure, nowhere near the old $15-46
    # spread-derived one.
    assert 0.0 < _default_trend_exit_fee(dt.date(2026, 9, 4)) < 5.0

    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    # A small, realistic gross move -- $0.50 entry to $0.55, +$5 on 1
    # contract -- clears the real fees.py exit cost (a few cents) using the
    # DEFAULT (no exit_fees passed), which the old $46 default could never
    # have cleared.
    d = decide(trend_verdict=verdict, entry_price=0.50, mark=0.55,
               sellable=0.55, qty=1)
    assert d.reason is ExitReason.TREND


# ------------------ test_importing_the_exit_rules_latched_the_commission_before_dotenv
def test_importing_the_exit_rules_latched_the_commission_before_dotenv(monkeypatch):
    """N1 (round 3): a dataclass default must never reach for configuration.

    The old ``trend_exit_fees_assumed: float = field(default_factory=_default_trend_exit_fee)``
    read ``tbot.broker.fees.commission_per_contract()`` -- a module-level
    cache latched on its FIRST call and never re-read afterwards -- the
    instant ANY ``ExitRules()`` was constructed. ``tbot.compute.watchlist``'s
    ``Watch`` dataclass has ``ExitRules()`` sitting as one of its OWN field
    defaults (``horizon_hours: float = ExitRules().max_hold_hours``), which
    Python evaluates the moment the ``class Watch:`` body executes -- which
    is the moment that module is *imported* -- and that import happens
    transitively from ``import tbot.app``, before ``app.build()`` ever calls
    ``load_dotenv()``. So the commission latched at whatever the *pre-dotenv*
    environment held (the config default, 0.0) and stayed there for the rest
    of the process however the account was really configured.

    Proven two ways, deliberately without reloading any real production
    module (a reload of ``tbot.compute.watchlist`` re-defines its ``Trigger``
    ``StrEnum`` as a *new* class object, and every other test module that
    already imported the old one would then compare enum members across two
    distinct classes and fail on identity -- exactly the kind of
    process-global pollution ``test_the_previous_tests_dotenv_does_not_reprice_this_ones_fees``
    (``tests/test_app.py``) exists to avoid, and a defect all its own to
    introduce by accident here):

    1. structurally -- the field itself must carry no ``default_factory`` at
       all, which is what makes ANY class-body-level construction of
       ``ExitRules()``, wherever in the codebase it happens, safe at import
       time; and
    2. mechanically -- a local class body with the exact same
       ``ExitRules()``-as-a-field-default shape ``Watch`` uses, executed
       (i.e. imported) here with a real, non-default commission already
       sitting in the environment but not yet read by anything.
    """
    import dataclasses

    import tbot.broker.fees as fees_mod

    assert fees_mod._commission_per_contract is None, \
        "the autouse fixture should have left this unlatched at test start"

    trend_field = next(f for f in dataclasses.fields(ExitRules)
                       if f.name == "trend_exit_fees_assumed")
    assert trend_field.default_factory is dataclasses.MISSING, (
        "the field must carry a plain default, never a default_factory that "
        "calls out to configuration the instant ExitRules() is constructed")
    assert trend_field.default is None

    # A real, non-default commission -- as it would be after `load_dotenv()`
    # merged a real `.env` -- but nothing has read it yet.
    monkeypatch.setenv("TBOT_COMMISSION_PER_CONTRACT", "0.65")

    # The exact mechanism `tbot.compute.watchlist.Watch` uses: `ExitRules()`
    # as a dataclass field's own default value, evaluated the instant this
    # class BODY runs -- which, for a module-level class, is exactly what
    # happens at import time.
    class _MimicsWatchsFieldDefault:
        horizon_hours: float = ExitRules().max_hold_hours

    assert fees_mod._commission_per_contract is None, (
        "constructing ExitRules() as a dataclass field's own default -- "
        "evaluated at import time -- must never read or latch the "
        "commission; only should_exit's own TREND branch may do that, and "
        "only when it actually needs a number")

    # And when the fee IS actually needed (should_exit's TREND branch,
    # `trend_exit_fees_assumed` left at its lazy None default), it resolves
    # the REAL, environment-supplied commission -- proving this isn't a
    # stealth freeze of fee resolution either.
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    d = decide(trend_verdict=verdict, entry_price=0.50, mark=0.55,
               sellable=0.55, qty=1)
    assert d.reason is ExitReason.TREND
    # occ 0.025 + orf 0.0125 + taf 0.00329 + commission 0.65 (just set)
    # + the measured venue fee 0.02 = 0.71079, rounded to $0.71 -- the
    # $0.65 commission dominates a total that a still-unlatched or
    # stale (0.0 commission) cache would instead put at a few cents.
    assert "$0.71" in d.detail, (
        "the $0.65 commission just set must actually be spent, not the "
        "few-cent figure a still-unlatched or stale cache would give: "
        f"{d.detail}")


# -------------------------------------------------- test_a_nan_commission_stopped_the_bot_from_importing
def test_a_nan_commission_stopped_the_bot_from_importing(monkeypatch):
    """The other half of N1: with the old eager default, a bad configured
    commission (fees.py's own ``_cost`` refuses NaN and negative values)
    raised the instant ``ExitRules()`` was constructed -- which, through
    ``tbot.compute.watchlist.Watch``'s own field default, happened at IMPORT
    time. A single bad environment variable could not just fail one trade;
    it could stop ``import tbot.app`` -- and with it the whole process --
    from completing at all.

    With the fee resolved lazily, constructing ``ExitRules()`` (including as
    a dataclass field's own default, evaluated when its class body executes
    at import time) must never raise, whatever the commission is configured
    to. Only ``should_exit``'s own TREND branch may ever touch it, and there
    the failure is caught and TREND is withheld -- unknown is not zero, and a
    fee that cannot be resolved is not a fee of zero.
    """
    monkeypatch.setenv("TBOT_COMMISSION_PER_CONTRACT", "nan")

    # Constructing ExitRules() -- including as a class body's own field
    # default, the exact shape `tbot.compute.watchlist.Watch` uses -- must
    # not raise, however the commission is misconfigured.
    class _MimicsWatchsFieldDefault:
        horizon_hours: float = ExitRules().max_hold_hours

    ExitRules()   # the bare constructor itself: must not raise either.

    # should_exit's TREND branch DOES need the number eventually, and there
    # a NaN commission (refused by fees.py) must withhold TREND rather than
    # crash the cycle (CLAUDE.md section 6: a cycle never raises) or price
    # the sale as though the fee were free.
    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")
    d = decide(trend_verdict=verdict, mark=2.60, sellable=2.60)
    assert d.reason is not ExitReason.TREND


# ------------------------------------------- test_the_trend_fee_used_the_host_date_not_the_market_date
def test_the_trend_fee_used_the_host_date_not_the_market_date():
    """CLAUDE.md section 1: the market's date is Eastern, never a guess from
    the host clock. The lazily-resolved default fee (N1/n2) must be keyed on
    the cycle's own ``now`` via ``tbot.compute.timeto.market_date`` -- never
    ``dt.date.today()``, which reads whatever calendar day the *host process*
    happens to be on.

    Proven by freezing the host wall clock to a date on the far side of a
    fee-schedule boundary from ``NOW``'s own market date (2026-09-24, between
    the 2026-04-04 and 2027-01-01 boundaries in ``fees.SCHEDULES``): a
    regression that reads ``dt.date.today()`` would ask for the schedule in
    force on the *frozen* date, not ``NOW``'s.
    """
    import unittest.mock as mock

    import tbot.broker.fees as fees_mod

    captured: dict = {}
    real_schedule_for = fees_mod.schedule_for

    def _spy(trade_date, **kw):
        captured["trade_date"] = trade_date
        return real_schedule_for(trade_date, **kw)

    closed_bar_ts = NOW - dt.timedelta(seconds=90)
    verdict = TrendVerdict(fired=True, bar_ts=closed_bar_ts, reason="edge")

    with mock.patch.object(fees_mod, "schedule_for", _spy), \
            freeze_time("2027-06-01"):
        d = decide(trend_verdict=verdict, entry_price=0.50, mark=0.55,
                   sellable=0.55, qty=1)

    assert d.reason is ExitReason.TREND
    assert captured["trade_date"] == dt.date(2026, 9, 24), (
        "the fee schedule must be keyed on NOW's own Eastern market date "
        f"(2026-09-24), never the host clock's date.today() (frozen here "
        f"at 2027-06-01 to prove the difference): got {captured['trade_date']}")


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


def test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level():
    """Section 3.3 points 1-2: an unfilled trend exit persists while the
    adverse state holds, and withdraws only when it recovers. The mistake:
    checking each bar against its own rolling N-bar window (rather than
    against the level recorded at the first edge) withdrew the verdict as
    soon as the newest bar merely wasn't itself a fresh low -- even while
    the close stayed below the level the edge was first measured at.
    Measured: flat at 400 for 12 bars, then an edge at 390 fires; the next
    bar at 391 -- still 9 points below the level the edge was recorded at
    -- read as "no adverse edge on the newest closed bar" and withdrew
    after a single bar.
    """
    flat = [(OPENED_AT + dt.timedelta(minutes=i), 400.0) for i in range(12)]
    edge_bar = (OPENED_AT + dt.timedelta(minutes=12), 390.0)
    still_below = (OPENED_AT + dt.timedelta(minutes=13), 391.0)

    at_edge = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=[*flat, edge_bar],
        opened_at=OPENED_AT, n=10,
    )
    assert at_edge.fired is True

    next_bar = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000",
        closes=[*flat, edge_bar, still_below],
        opened_at=OPENED_AT, n=10,
    )
    # 391 is still below the 400 level the edge was recorded at: must still
    # fire, not withdraw.
    assert next_bar.fired is True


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


# ------------------------------- test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position
def test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position():
    """Round-2's fix pinned the Donchian level to the FIRST adverse edge
    found walking forward from entry and never updated it again -- wording
    the orchestrator later corrected: the design (section 3.2/3.3) is that
    the MOST RECENT edge sets the level, the verdict withdraws on recovery,
    and it arms again on any later edge.

    Measured (the round-3 verifier's case): an edge at 399 that recovers to
    401, a rally to 475, then a 470->445 breakdown -- a second, wholly
    independent adverse move. Pinning the level to the first edge (~400)
    reads the final close (445) against that stale level forever: 445 is
    *above* 400, so a call verdict pinned to the first edge reads "still
    recovered" and never fires again, even though the position is 30 points
    into a fresh breakdown from its own recent high. The corrected,
    state-walking version must fire.
    """
    n = 5
    # Build the window (5 bars at 400) the first edge breaks below.
    seed = [(OPENED_AT + dt.timedelta(minutes=i), 400.0) for i in range(n)]
    edge_399 = (OPENED_AT + dt.timedelta(minutes=5), 399.0)   # first edge
    recover_401 = (OPENED_AT + dt.timedelta(minutes=6), 401.0)  # recovers
    rally = [
        (OPENED_AT + dt.timedelta(minutes=7), 420.0),
        (OPENED_AT + dt.timedelta(minutes=8), 440.0),
        (OPENED_AT + dt.timedelta(minutes=9), 460.0),
        (OPENED_AT + dt.timedelta(minutes=10), 475.0),   # the rally high
    ]
    plateau = [
        (OPENED_AT + dt.timedelta(minutes=11), 472.0),
        (OPENED_AT + dt.timedelta(minutes=12), 471.0),
        (OPENED_AT + dt.timedelta(minutes=13), 470.0),   # breakdown starts
    ]
    breakdown = (OPENED_AT + dt.timedelta(minutes=14), 445.0)

    closes = [*seed, edge_399, recover_401, *rally, *plateau, breakdown]

    # Sanity: the recovery bar on its own, with nothing after it, correctly
    # withdraws -- isolating "pinned to the first edge forever" from a
    # simple off-by-one in the walk.
    at_recovery = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=[*seed, edge_399, recover_401],
        opened_at=OPENED_AT, n=n,
    )
    assert at_recovery.fired is False

    verdict = donchian_trend_verdict(
        occ_symbol="TSLA260925C00380000", closes=closes,
        opened_at=OPENED_AT, n=n,
    )
    assert verdict.fired is True, (
        "a fresh breakdown after a full recovery and rally must re-arm the "
        "trend exit, not stay blind to it because of a wobble near entry")

    # The level reported must belong to the NEW edge (near the rally high),
    # not the stale first one near 400 -- otherwise "still holding" would be
    # true for the wrong reason.
    assert "400.0000" not in verdict.reason
    assert verdict.bar_ts == breakdown[0]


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
