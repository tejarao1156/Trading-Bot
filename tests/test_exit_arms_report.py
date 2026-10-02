"""What the arm report counts, and what it refuses to call evidence (EA-1).

The report's unit is a lot graded against an arm. Three disciplines decide
whether its numbers mean anything, each paid for elsewhere in this repository:
only the Webull venue counts (a simulator lot is a different market), a window
the desk could not exit in is not a market condition, and lots held together are
one trial repeated, not many. Models:
``test_the_shadow_report_counted_degraded_periods.py`` and
``test_concurrent_lots_counted_as_independent_promotion_evidence.py``.
"""
from __future__ import annotations

import datetime as dt
import math
import random
import types

import pytest

from tbot.learning import calibration
from tbot.market_calendar import ET
from tbot.risk.exit_arms import (
    ARMS,
    ArmLot,
    ArmObservation,
    ArmOutcome,
    PricedVerdict,
    ReportRow,
    arm_report,
    independent_window_count,
    lot_net,
    pair_with_real,
    replay_arm,
)
from tbot.risk.exits import ExitRules

D0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
FLOOR_W, FLOOR_D = 30, 15
RULES = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
OCC = "TSLA261002P00335000"


def row(i=0, *, venue="webull", start_min=0, minutes=30, day=0, arm="HOLD60",
        status="compared", d0=1.0, d1=1.0, unevaluable=0):
    opened = D0 + dt.timedelta(days=day, minutes=start_min)
    return ReportRow(venue, f"lot{i}", arm, opened.date(), opened,
                     opened + dt.timedelta(minutes=minutes), status, d0, d1, unevaluable)


def report(rows, degraded=(), **kw):
    return arm_report(rows, list(degraded), min_windows=FLOOR_W, min_days=FLOOR_D, **kw)


def test_a_simulator_lot_counted_in_the_webull_arm_comparison():
    rows = [row(0), row(1, start_min=60), row(2, venue="simulator", start_min=120, d1=500.0)]
    r = report(rows)["HOLD60"]
    assert r.lots == 2 and r.excluded_other_venue == 1
    assert r.independent_windows == 2
    assert r.mean_diff_s1 == pytest.approx(1.0)      # the simulator's +500 is not in it


def test_the_arm_report_counted_a_degraded_window():
    """A lot whose holding window overlaps a span the desk could not exit in is a
    fact about the plumbing, not the strategy."""
    outage = (D0 + dt.timedelta(minutes=100), D0 + dt.timedelta(minutes=140))
    rows = [row(0, d1=2.0),                               # 0-30: clear
            row(1, start_min=90, minutes=30, d1=-900.0),   # 90-120: overlaps the outage
            row(2, start_min=130, minutes=30, d1=-900.0),  # 130-160: overlaps its tail
            row(3, start_min=200, d1=4.0)]                # clear
    r = report(rows, degraded=[outage])["HOLD60"]
    assert r.excluded_degraded == 2 and r.lots == 2
    assert r.mean_diff_s1 == pytest.approx(3.0)
    assert report(rows)["HOLD60"].lots == 4               # without the outage they count


def test_the_arm_report_counted_concurrent_lots_as_independent():
    """Five lots opened and closed together are ONE window, not five."""
    five_together = [row(i, start_min=0, minutes=60) for i in range(5)]
    r = report(five_together)["HOLD60"]
    assert r.lots == 5 and r.independent_windows == 1
    assert report([*five_together, row(9, start_min=120)])["HOLD60"].independent_windows == 2


def _calibration_count(windows):
    """What ``learning.calibration._independent`` keeps of the same windows. It reads
    only ``resolved_at`` and ``outcome.holding_s``, so a stand-in carrying those two is
    the real input."""
    rows = [types.SimpleNamespace(
        resolved_at=end, outcome=types.SimpleNamespace(holding_s=(end - start).total_seconds()))
        for start, end in windows]
    return len(calibration._independent(rows))


def _w(start_min, end_min):
    return (D0 + dt.timedelta(minutes=start_min), D0 + dt.timedelta(minutes=end_min))


def test_the_independent_window_sweep_matches_the_calibrations_own():
    """Compared with ``calibration._independent`` on the same windows, including the
    case that separates sweeping by END from sweeping by START: one long window opened
    first with two short ones inside it. By end the short two are independent (2); by
    start the long one is kept first and swallows both (1)."""
    a, b, c = _w(0, 30), _w(30, 60), _w(10, 50)       # b starts at a's end; c straddles both
    long_, early, late = _w(0, 100), _w(10, 20), _w(20, 30)
    point = _w(30, 30)                                 # a zero-length window ending with b
    for windows, expected in (([a, b], 2), ([a, b, c], 2), ([], 0),
                              ([long_, early, late], 2), ([late, long_, early], 2),
                              ([point, a], 2), ([a, point], 2), ([point, b, a], 3)):
        assert independent_window_count(windows) == expected == _calibration_count(windows)


def test_the_independent_window_sweep_disagreed_with_the_calibration_on_random_windows():
    """The same sweep, compared with ``calibration._independent`` itself on 300 random
    sets of windows (ties, abutting ends and containment all occur at 5-minute steps)."""
    rng = random.Random(20261001)
    for _ in range(300):
        windows = []
        for _ in range(rng.randint(0, 12)):
            start = rng.randrange(0, 120, 5)
            windows.append(_w(start, start + rng.randrange(5, 90, 5)))
        assert independent_window_count(windows) == _calibration_count(windows), windows


def test_the_arm_report_ruled_below_the_floor():
    """Thirty rows are not thirty observations. INSUFFICIENT until 30 independent
    windows over 15 trading days, whatever the means look like."""
    def spread(windows, days):
        return [row(i, day=i % days, start_min=60 * (i // days)) for i in range(windows)]

    assert report(spread(29, 15))["HOLD60"].verdict == "INSUFFICIENT"
    assert report(spread(30, 14))["HOLD60"].verdict == "INSUFFICIENT"
    assert report(spread(30, 15))["HOLD60"].verdict == "AT_FLOOR"
    assert report([row(i) for i in range(60)])["HOLD60"].verdict == "INSUFFICIENT"   # one window


def test_the_arm_report_counted_concurrent_lots_toward_the_floor():
    """Sixty lots are not sixty observations: four lots held together each day for
    fifteen days are 15 independent windows, below the floor of 30, even though the
    lot count (60) and the day count (15) both clear theirs."""
    rows = [row(4 * d + k, day=d, start_min=0, minutes=60) for d in range(15) for k in range(4)]
    r = report(rows)["HOLD60"]
    assert r.lots == 60 and r.independent_windows == 15
    assert r.verdict == "INSUFFICIENT"
    # the same fifteen days with two distinct windows a day are 30 and reach the floor
    two_a_day = [row(4 * d + k, day=d, start_min=0 if k < 2 else 120, minutes=60)
                 for d in range(15) for k in range(4)]
    assert report(two_a_day)["HOLD60"].verdict == "AT_FLOOR"


def test_the_arm_report_dropped_a_lot_that_only_touched_an_outage():
    """Overlap is strict: a lot that closed the instant the outage began, or opened the
    instant it ended, was never inside it and still counts."""
    start, end = D0 + dt.timedelta(minutes=100), D0 + dt.timedelta(minutes=140)
    rows = [row(0, start_min=70, minutes=30),        # 70-100: ends as the outage starts
            row(1, start_min=140, minutes=30),       # 140-170: starts as it ends
            row(2, start_min=99, minutes=2)]         # 99-101: one minute inside
    r = report(rows, degraded=[(start, end)])["HOLD60"]
    assert r.lots == 2 and r.excluded_degraded == 1


def test_the_arm_report_counted_a_lot_it_never_compared_toward_the_floor():
    """An ineligible-restart lot is not an observation: its window and its day do not
    count toward the floor, each separately: the windows are enough but the days are
    not, then the days are enough but the windows are not."""
    def ineligible(i, **kw):
        return row(i, status="ineligible_restart", d0=None, d1=None, **kw)

    # 30 compared windows on 14 days; an ineligible lot on a 15th day
    short_days = [row(i, day=i % 14, start_min=60 * (i // 14)) for i in range(30)]
    r = report([*short_days, ineligible(99, day=14)])["HOLD60"]
    assert (r.independent_windows, r.trading_days, r.ineligible_restart) == (30, 14, 1)
    assert r.verdict == "INSUFFICIENT"
    # 29 compared windows on 15 days; an ineligible lot in a 30th window
    short_windows = [row(i, day=i % 15, start_min=60 * (i // 15)) for i in range(29)]
    r = report([*short_windows, ineligible(98, day=3, start_min=600)])["HOLD60"]
    assert (r.independent_windows, r.trading_days, r.ineligible_restart) == (29, 15, 1)
    assert r.verdict == "INSUFFICIENT"


def test_the_arm_report_miscounted_better_worse_same_and_unevaluable():
    """The paired tally: strictly better, strictly worse, exactly equal, and the cycles
    an arm could not read, summed over the compared lots only."""
    rows = [row(0, d1=3.0, unevaluable=2), row(1, start_min=60, d1=-1.0, unevaluable=1),
            row(2, start_min=120, d1=0.0), row(3, start_min=180, d1=5.0),
            row(4, start_min=240, d1=None, unevaluable=4),
            row(5, start_min=300, status="ineligible_restart", d0=None, d1=None, unevaluable=9),
            # differences smaller than a dollar are differences: 12 cents better, 12 worse
            row(6, start_min=360, d1=0.12), row(7, start_min=420, d1=-0.12)]
    r = report(rows)["HOLD60"]
    assert (r.better_s1, r.worse_s1, r.same_s1, r.s1_unpriced) == (3, 2, 1, 1)
    assert r.unevaluable_cycles == 7


def test_the_arm_report_zero_filled_a_missing_next_bid():
    """S1 is the next observation's bid; with none yet the S1 difference is
    unknown, counted as unpriced, never averaged in as zero."""
    rows = [row(0, d0=2.0, d1=None), row(1, start_min=60, d0=2.0, d1=4.0)]
    r = report(rows)["HOLD60"]
    assert r.mean_diff_s1 == pytest.approx(4.0) and r.s1_unpriced == 1
    assert r.mean_diff_s0 == pytest.approx(2.0)
    assert report([row(0, d0=None, d1=None)])["HOLD60"].mean_diff_s1 is None


def test_a_restart_lot_was_averaged_into_the_giveback_comparison():
    rows = [row(0, arm="GB30C", d1=3.0),
            row(1, arm="GB30C", start_min=60, status="ineligible_restart", d0=None, d1=None)]
    r = report(rows)["GB30C"]
    assert r.lots == 1 and r.ineligible_restart == 1 and r.mean_diff_s1 == pytest.approx(3.0)


def test_the_report_blended_two_arms_into_one_row():
    rows = [row(0, arm="HOLD60", d1=1.0), row(1, arm="GB30C", d1=-7.0)]
    out = report(rows)
    assert out["HOLD60"].mean_diff_s1 == 1.0 and out["GB30C"].mean_diff_s1 == -7.0


def _outcome(status, at_min, bid_sig, bid_next, price=1.00):
    verdict = PricedVerdict(bid_sig, bid_next, lot_net(price, bid_sig), lot_net(price, bid_next))
    return ArmOutcome("HOLD60", status, 3, D0 + dt.timedelta(minutes=at_min), verdict, 0)


def _verdict_outcome(net):
    """A fired outcome whose verdict nets exactly ``net`` at both prices."""
    verdict = PricedVerdict(1.0, 1.0, net, net)
    return ArmOutcome("HOLD60", "fired", 3, D0 + dt.timedelta(minutes=30), verdict, 0)


def _pair(outcome, real_decided_min=60, real_net=-5.0):
    return pair_with_real(outcome, venue="webull", lot_key="x", market_day=D0.date(),
                          opened_at=D0, closed_at=D0 + dt.timedelta(minutes=real_decided_min + 1),
                          real_decided_at=D0 + dt.timedelta(minutes=real_decided_min),
                          real_net=real_net)


def test_an_arm_that_fired_after_the_real_exit_was_credited_with_a_difference():
    """Arm P&L is its own only if it fired BEFORE the real exit; otherwise the real
    exit's, so the paired difference is exactly zero -- also on a tie."""
    early = _pair(_outcome("fired", 30, 1.10, 1.05))
    assert early.diff_s0 == pytest.approx(9.88 + 5.0)
    assert early.diff_s1 == pytest.approx(4.88 + 5.0)
    for later in (_outcome("fired", 61, 1.50, 1.50), _outcome("fired", 60, 1.50, 1.50)):
        paired = _pair(later)
        assert (paired.diff_s0, paired.diff_s1) == (0.0, 0.0)


def test_an_arm_flatten_was_credited_as_an_arm_fire():
    assert _pair(_outcome("session_end", 30, 1.5, 1.5)).diff_s0 == 0.0


def test_a_paired_difference_carried_float_residue():
    """Whole cents on both sides: ``-4.12 - -4.12`` must be exactly zero, not -1e-15."""
    out = _pair(_outcome("fired", 30, 0.95, 0.95), real_net=-5.12)
    assert out.diff_s0 == 0.0 and out.diff_s1 == 0.0


def test_a_paired_difference_was_printed_as_minus_zero_or_kept_residue_below_a_cent():
    """A residue of a trillionth below zero rounds to ``-0.0``, which prints as "-0.00"
    and is not 'no difference'; adding 0.0 makes it a plain zero. Differences are kept to
    a hundredth of a cent (both sides are whole cents): 0.00004 is residue, 0.0123 is not."""
    for tiny in (-1e-13, 1e-13):
        out = _pair(_verdict_outcome(-5.0 + tiny), real_net=-5.0)
        for d in (out.diff_s0, out.diff_s1):
            assert d == 0.0 and math.copysign(1.0, d) == 1.0, tiny
    out = _pair(_verdict_outcome(-5.0 + 0.00004), real_net=-5.0)
    assert out.diff_s0 == 0.0 and out.diff_s1 == 0.0
    out = _pair(_verdict_outcome(-5.0 + 0.0123), real_net=-5.0)
    assert out.diff_s0 == pytest.approx(0.0123, abs=1e-9) and out.diff_s1 == out.diff_s0


# ------------------------------------------------------------------ rows made by the function
def _replayed(arm, bids, *, started=D0 - dt.timedelta(hours=1), price=1.00):
    """A real ``replay_arm`` outcome on a path one minute apart from a minute after the fill."""
    lot = ArmLot("webull", OCC, "P", D0, price)
    obs = [ArmObservation("webull", OCC, D0 + dt.timedelta(minutes=1 + i), b, 5.0)
           for i, b in enumerate(bids)]
    return replay_arm(ARMS[arm], lot, obs, flatten_at=None, process_started_at=started,
                      rules=RULES)


def _paired(outcome, *, real_net=-5.0):
    return pair_with_real(outcome, venue="webull", lot_key="x", market_day=D0.date(),
                          opened_at=D0, closed_at=D0 + dt.timedelta(minutes=121),
                          real_decided_at=D0 + dt.timedelta(minutes=120), real_net=real_net)


def test_a_restart_lot_was_paired_with_the_real_exit_as_a_zero_difference():
    """The row the function makes for a lot opened before the process started is
    ``ineligible_restart`` with NO difference -- not a compared lot whose difference is
    zero, which would be counted toward the floor and the mean. Driven from a real
    ``replay_arm`` outcome through ``pair_with_real`` into ``arm_report``; the HOLD arm
    on the same restart is still compared."""
    restart = D0 + dt.timedelta(minutes=20)
    bids = [1.0] * 70
    gb = _replayed("GB30C", bids, started=restart)
    assert gb.status == "ineligible_restart" and gb.unevaluable_cycles == 0
    made = _paired(gb)
    assert (made.status, made.diff_s0, made.diff_s1) == ("ineligible_restart", None, None)
    assert made.arm == "GB30C" and made.unevaluable_cycles == 0
    r = report([made])["GB30C"]
    assert (r.lots, r.ineligible_restart, r.independent_windows) == (0, 1, 0)
    hold = _paired(_replayed("HOLD30", bids, started=restart))
    assert hold.status == "compared" and hold.diff_s0 is not None


def test_a_missing_next_bid_was_paired_as_a_zero_difference():
    """The firing observation is the last one recorded: S0 is known, S1 is not. The row
    made by ``pair_with_real`` carries ``None`` for S1 -- zero would be a measured tie --
    and the S0 difference is still the arm's net less the real one."""
    out = _replayed("HOLD30", [1.00] * 29 + [1.10])
    assert out.status == "fired" and out.index == 29
    assert out.verdict.would_exit_price is None and out.verdict.net_at_next is None
    made = _paired(out)
    assert made.status == "compared"
    assert made.diff_s0 == pytest.approx(9.88 + 5.0) and made.diff_s1 is None
    r = report([made])["HOLD30"]
    assert r.s1_unpriced == 1 and r.mean_diff_s1 is None


def test_an_unreadable_firing_bid_was_paired_as_a_zero_difference():
    """The cap fires on the clock, whatever the book shows: when the firing
    observation's own bid is unreadable S0 is unknown (``None``), while the next
    observation's bid prices S1."""
    out = _replayed("HOLD30", [1.00] * 29 + [None, 0.90])
    assert out.status == "fired" and out.index == 29
    assert out.verdict.bid_at_signal is None and out.verdict.net_at_signal is None
    made = _paired(out)
    assert made.diff_s0 is None
    assert made.diff_s1 == pytest.approx(((0.90 - 1.00) * 100 - 0.12) + 5.0)
