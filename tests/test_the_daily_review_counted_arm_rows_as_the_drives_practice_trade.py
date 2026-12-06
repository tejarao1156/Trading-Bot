"""The daily review read the drive's test arms (N0, L1, L2) as the drive's own "practice trade" (fix round of F8,
24 Nov 2026; finding 1 of the adversarial review of ARMS-WHILE-REFUSED).

``eod_review.strategy_of_row`` names any signal that starts with ``opening_drive`` the drive, and ``kind_of_row`` calls a
counterfactual signal a what-if row, so an arm row was one of the drive's what-if rows. ``rule_review.window_practice`` takes the
what-if count of ``eod_review.strategy_samples`` for "did the drive trade" (``DayPractice.traded``): rule 4's "no trade: why, then
loosen" branch, the first verdict of a loosening step and the clean-session test all read it. The money sample already left the arm
rows out by name (``EXPERIMENT_SIGNALS``); the first verdict did not. Nobody saw it because no arm row was written after 29 Oct;
ARMS-WHILE-REFUSED writes them again, on exactly the days the drive fires and finds no contract.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.storage.shadow import (
    ARM_SIGNALS,
    CONFIDENCE_REFUSAL_SIGNAL,
    RICH_LIFTED_SIGNAL,
    DegradedWindow,
)
from tests.eod_review_fixture import DAY, OPEN, prediction

DRIVE = "opening_drive"


def _what_if(pnl: float = -20.0):
    return prediction(at=OPEN + dt.timedelta(minutes=6), rid=1, signal=CONFIDENCE_REFUSAL_SIGNAL,
                      risk_allowed=False, refusing_rule="CONFIDENCE", resolution="LOSS", pnl=pnl)


def _arms(pnls=(60.0, 70.0, 80.0), *, at=None):
    """One arm row each, as the recorder writes them: the cycle plus a microsecond apiece, ``risk_allowed`` False."""
    at = at or OPEN + dt.timedelta(minutes=6)
    return [prediction(at=at + dt.timedelta(microseconds=i + 1), rid=10 + i, signal=sig, risk_allowed=False,
                       refusing_rule="COST_GATE", resolution="WIN" if pnl > 0 else "LOSS", pnl=pnl,
                       occ=f"TSLA261204C00{410 + 10 * i}000")
            for i, (sig, pnl) in enumerate(zip(ARM_SIGNALS, pnls, strict=True))]


def _practice(rows, windows=()):
    return rr.window_practice(rows, [DAY], list(windows))[(DRIVE, DAY)]


def test_a_drive_day_with_only_arm_rows_was_read_as_a_day_the_drive_traded():
    """The reviewer's case C: the drive fired, no contract fit (what-if row: none), the lifted arms found one each and resolved
    as wins. That is a no-trade day for the drive, so rule 4 asks why and the day's blended figure carries no arm dollars."""
    rows = _arms()
    sample = er.strategy_samples(rows, DAY)[DRIVE]
    assert (sample.what_if_n, sample.what_if_wins, sample.what_if_net, sample.n) == (0, 0, 0.0, 0)
    practice = _practice(rows)
    assert practice.traded is False and practice.label == "none"
    assert (practice.what_if_n, practice.what_if_net) == (0, 0.0)


def test_an_arm_row_beside_the_drives_what_if_row_moved_the_drives_day():
    """Case B: the what-if row and three arm rows on one cycle read exactly as the what-if row alone (case A) -- the arm rows
    are not added, and they do not win the one-hour window by ending first."""
    alone = _practice([_what_if()])
    assert alone.traded is True and (alone.what_if_n, alone.what_if_net) == (1, -20.0)
    # the arms stamped a microsecond BEFORE the what-if row, so they would sort first in the independent sweep
    early = [prediction(at=OPEN + dt.timedelta(minutes=6) - dt.timedelta(microseconds=3 - i), rid=20 + i, signal=sig,
                        risk_allowed=False, refusing_rule="COST_GATE", resolution="WIN", pnl=60.0,
                        occ=f"TSLA261204C00{410 + 10 * i}000")
             for i, sig in enumerate(ARM_SIGNALS)]
    both = _practice([_what_if(), *_arms(), *early])
    assert (both.what_if_n, both.what_if_wins, both.what_if_net) == (alone.what_if_n, alone.what_if_wins, alone.what_if_net)
    assert both.traded is True and both.label == alone.label


def test_an_arm_row_inside_a_degraded_window_made_the_drives_session_look_like_it_lost_rows():
    """``excluded_rows`` counts the rows a degraded window took out of the strategy's day ("a session that lost its rows is not a
    no-trade day"). An arm row is not a row of the drive's day, so a window that took only arm rows leaves no claim."""
    window = DegradedWindow(start=OPEN, end=OPEN + dt.timedelta(hours=1), cycles=1, markers=("HOST GAP",), source="host_gap")
    sample = er.strategy_samples(_arms(), DAY, [window])[DRIVE]
    assert sample.excluded_rows == 0
    # a what-if row of the drive's own inside the same window is still counted as lost
    assert er.strategy_samples([_what_if(), *_arms()], DAY, [window])[DRIVE].excluded_rows == 1


def test_the_arm_rows_left_the_money_sample_but_not_the_first_verdict():
    """The two samples of one day agree about the arms: the money sample counted them as experiments and the first verdict
    counted them as the drive's what-if trade. After the fix both leave them out (the money sample counts them apart)."""
    rows = _arms()
    practice = _practice(rows)
    assert practice.money is not None
    assert practice.money.what_if_n == 0 and practice.money.experiment_rows == 3
    assert practice.what_if_n == practice.money.what_if_n == 0 and practice.traded is False


def test_the_arm_exclusion_took_other_what_if_rows_out_of_the_drives_day():
    """Only the arms are left out: the drive's own refused what-if row and the rich-lifted row (a different counterfactual,
    left as it was) still read as before, and ``long_term`` and the desk are not touched."""
    assert _practice([_what_if()]).traded is True
    rich = prediction(at=OPEN + dt.timedelta(minutes=9), rid=40, signal=RICH_LIFTED_SIGNAL, risk_allowed=False,
                      refusing_rule="RICH_SKIP", resolution="WIN", pnl=30.0)
    assert er.kind_of_row(rich) == "what_if" and er.strategy_of_row(rich) == DRIVE
    assert er.strategy_samples([rich], DAY)[DRIVE].what_if_n == 1
