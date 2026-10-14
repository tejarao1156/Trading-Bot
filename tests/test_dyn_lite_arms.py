"""STACK-1 commit 2 (DYN-LITE): three more pre-registered exit arms, SHADOW ONLY: CUT5, CUT10, D7P5.

The operator asked, early on 13 Oct 2026, for an exit that is dynamic rather than fixed at 50
percent either way. What the replay allows is a dial and an early cut
that default to the old ladder, plus the evidence stream that decides whether to turn them on.
These arms record, beside every real lot, what the loser cut at 5 and at 10 trading minutes (the
live reach of $5, no indicator) and a price-only profit exit (once a readable bid has been at or
above paid + $5, sell at the first reading below the previous one) would have done, graded
against the real exit at the same floors as every other arm (30 independent windows, 15 days).
They follow the existing arms' rules exactly: priced from RECORDED bids only, a lot with no usable
bid path is "unpriced" and never zero, INSUFFICIENT until the floors, graded from their OWN first
row. There is no MACD arm: the replay's D6a needs a multi-session indicator history chain.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.risk.exit_arms import (
    ALL_ARMS,
    ARMS,
    INELIGIBLE_RESTART,
    OFFLINE_ARMS,
    ArmLot,
    ArmObservation,
    arm_report,
    eligibility,
    evaluate_arm,
    pair_with_real,
    replay_arm,
)
from tbot.risk.exits import ExitRules

RULES = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
OCC = "TSLA261002P00335000"
T0 = dt.datetime(2026, 10, 13, 10, 0, tzinfo=ET)
STARTED = T0 - dt.timedelta(hours=1)
PAID = 1.00
NEW = ("CUT5", "CUT10", "D7P5")


def lot(opened_at=T0, price=PAID):
    return ArmLot(venue="webull", occ=OCC, right="P", opened_at=opened_at, price=price)


def px(dollars_up: float, paid: float = PAID) -> float:
    return round(paid + dollars_up / 100.0, 2)


def obs(minute: float, bid, age: float | None = 5.0):
    return ArmObservation(venue="webull", occ=OCC, at=T0 + dt.timedelta(minutes=minute),
                          sellable=bid, quote_age_s=age)


def walk(arm: str, bids, *, ages=None, start=1.0, step=1.0, started=STARTED):
    """Feed one lot's bids to one arm ``step`` minutes apart; return (statuses, index, step)."""
    state = None
    statuses = []
    for i, b in enumerate(bids):
        age = 5.0 if ages is None else ages[i]
        s = evaluate_arm(ALL_ARMS[arm], lot(), obs(start + i * step, b, age), state,
                         process_started_at=started, rules=RULES)
        state = s.state
        statuses.append(s.status)
        if s.fired:
            return statuses, i, s
    return statuses, None, None


# ------------------------------------------------------------------ the registry
def test_a_pre_registered_arm_was_dropped_or_reordered_by_the_dyn_lite_arms():
    """The roster is the original five in their original order, then the three new ones; the
    three offline arms are untouched and are NOT in the live shadow. Changing one later is a new
    trial, not an edit."""
    assert list(ARMS) == ["HOLD60", "HOLD30", "GB30C", "MOM3", "TP8", "CUT5", "CUT10", "D7P5"]
    assert list(OFFLINE_ARMS) == ["TP15", "TP25", "LK12_6"]
    assert list(ALL_ARMS) == [*ARMS, *OFFLINE_ARMS]
    table = {n: (a.kind, a.param, a.needs_high_water, a.primary, a.reach)
             for n, a in ALL_ARMS.items() if n in NEW}
    assert table == {
        "CUT5": ("loser_cut", 5.0, True, False, 5.0),
        "CUT10": ("loser_cut", 10.0, True, False, 5.0),
        "D7P5": ("downtick", 5.0, True, False, 0.0),
    }
    assert [n for n, a in ALL_ARMS.items() if a.primary] == ["HOLD60"], "only HOLD60 is primary"
    with pytest.raises(dataclasses.FrozenInstanceError):
        ALL_ARMS["CUT5"].param = 6.0  # type: ignore[misc]
    # no indicator arm: the history chain the replay's D6a needs is not available live
    assert not [n for n in ALL_ARMS if "MACD" in n or n.startswith("D6")]


# ---------------------------------------------------------------------- the cuts
@pytest.mark.parametrize("arm, minutes", [("CUT5", 5), ("CUT10", 10)])
def test_a_cut_arm_fired_on_a_lot_that_had_been_up_five_dollars(arm, minutes):
    """The mistake: reading 'never reached' as 'is not at +$5 now'. +$5.00 exactly protects the
    lot; one cent short does not."""
    protected = [px(-3), px(5), px(-4)] + [px(-6)] * (minutes + 1)
    statuses, fired_at, _ = walk(arm, protected)
    assert fired_at is None and set(statuses) == {"not_fired"}, statuses
    never = [px(-3), px(4), px(-4)] + [px(-6)] * (minutes + 1)
    statuses, fired_at, step = walk(arm, never)
    assert fired_at is not None and step.status == "fired", statuses
    assert step.bid_at_signal == px(-6)


@pytest.mark.parametrize("arm, minutes", [("CUT5", 5), ("CUT10", 10)])
def test_a_cut_arm_fired_before_its_minutes(arm, minutes):
    """Its own age, in trading minutes from its own fill: the cycle at minute ``minutes - 1`` is
    a hold and the cycle at ``minutes`` is the cut (observations are a minute apart)."""
    bids = [px(-6)] * (minutes + 2)
    statuses, fired_at, _step = walk(arm, bids)          # observation i is at minute i + 1
    assert fired_at == minutes - 1, (statuses, fired_at)
    assert statuses[:fired_at] == ["not_fired"] * fired_at


@pytest.mark.parametrize("arm", ["CUT5", "CUT10"])
def test_a_cut_arm_sold_a_lot_that_was_not_under_its_price(arm):
    for bid in (px(0), px(3), px(-0.0), px(8)):
        statuses, fired_at, _ = walk(arm, [bid] * 14)
        assert fired_at is None, (arm, bid, statuses)
    statuses, fired_at, _ = walk(arm, [px(-1)] * 14)
    assert fired_at is not None, "a cent under the price paid is under"


@pytest.mark.parametrize("arm", ["CUT5", "CUT10", "D7P5"])
def test_a_dyn_lite_arm_used_a_bid_it_could_not_have_sold_into(arm):
    """Each of these is UNEVALUABLE, counted, and never a fire or a no-fire."""
    for bid, age in ((px(-30), 31.0), (px(-30), 600.0), (px(-30), None),
                     (px(-30), float("nan")), (None, 5.0), (float("nan"), 5.0),
                     (0.0, 5.0), (-1.0, 5.0)):
        s = evaluate_arm(ALL_ARMS[arm], lot(), obs(30, bid, age), None,
                         process_started_at=STARTED, rules=RULES)
        assert s.fired is None and s.status == "unevaluable", (bid, age, s)
        assert s.bid_at_signal is None and s.state.unevaluable_cycles == 1


@pytest.mark.parametrize("arm", ["CUT5", "CUT10"])
def test_a_cut_arm_forgot_its_high_when_one_bid_was_unreadable(arm):
    """+$6 on a readable cycle, then nine unreadable ones, then a slide: the high it saw is not
    lost and the high it never saw is not invented."""
    bids = [px(6)] + [px(40)] * 9 + [px(-8)] * 3
    ages = [5.0] + [600.0] * 9 + [5.0] * 3
    statuses, fired_at, _ = walk(arm, bids, ages=ages)
    assert fired_at is None, statuses
    assert statuses[1:10] == ["unevaluable"] * 9


@pytest.mark.parametrize("arm", ["CUT5", "CUT10", "D7P5"])
def test_a_dyn_lite_arm_used_a_high_it_did_not_measure_after_a_restart(arm):
    """They lean on the whole path since the fill, so a lot opened before the process started is
    ineligible and written as such (the HOLD and take-profit arms stay valid)."""
    restart = T0 + dt.timedelta(minutes=30)
    assert eligibility(ALL_ARMS[arm], opened_at=T0, process_started_at=restart) == (
        INELIGIBLE_RESTART)
    s = evaluate_arm(ALL_ARMS[arm], lot(), obs(40, px(-9)), None, process_started_at=restart,
                     rules=RULES)
    assert s.status == INELIGIBLE_RESTART and s.fired is None
    assert eligibility(ALL_ARMS["TP8"], opened_at=T0, process_started_at=restart) == "eligible"


def test_a_cut_arm_judged_a_lot_on_the_wrong_venues_book():
    """Never mix sources: another venue's (or contract's) observation is not this lot's evidence."""
    wrong = ArmObservation(venue="simulator", occ=OCC, at=T0 + dt.timedelta(minutes=20),
                           sellable=px(-9), quote_age_s=5.0)
    other = ArmObservation(venue="webull", occ="TSLA261002P00340000",
                           at=T0 + dt.timedelta(minutes=20), sellable=px(-9), quote_age_s=5.0)
    for name in NEW:
        for o in (wrong, other):
            s = evaluate_arm(ALL_ARMS[name], lot(), o, None, process_started_at=STARTED,
                             rules=RULES)
            assert s.status == "unevaluable" and s.fired is None, (name, o.venue, o.occ)


# ------------------------------------------------------------------------- D7P5
def test_d7p5_fired_before_a_readable_bid_reached_five_dollars():
    """Armed by a bid at or above paid + $5, never earlier: a path that climbs to +$4.99 and
    ticks down all the way is not a fire."""
    statuses, fired_at, _ = walk("D7P5", [px(1), px(4), px(3), px(2), px(-3)])
    assert fired_at is None and set(statuses) == {"not_fired"}, statuses


def test_d7p5_sold_into_the_rise_it_was_waiting_for():
    """The reading that FIRST reaches the gate cannot itself be the sale, and a flat reading is
    not below the previous one: +$5, +$5.00, +$8, +$9 are all holds."""
    statuses, fired_at, _ = walk("D7P5", [px(2), px(5), px(5), px(8), px(9)])
    assert fired_at is None and set(statuses) == {"not_fired"}, statuses


def test_d7p5_did_not_sell_the_first_reading_below_the_previous_one():
    """The sale: armed at +$8, the next reading is lower. Priced on the NEXT observation by the
    framework, with the firing bid kept beside it."""
    statuses, fired_at, step = walk("D7P5", [px(2), px(8), px(10), px(9), px(12)])
    assert fired_at == 3 and step.status == "fired", statuses
    assert step.bid_at_signal == px(9)


def test_d7p5_was_unlatched_by_a_dip_back_under_the_gate():
    """LATCHED, as the brief words it: an earlier peak at or above the gate arms it for good, so a
    down-tick that falls back under +$5 is still the sale. The replay's primary convention
    required the firing reading to still be at or above the gate; this is the arm built."""
    statuses, fired_at, step = walk("D7P5", [px(6), px(7), px(3)])
    assert fired_at == 2 and step.bid_at_signal == px(3), statuses


def test_d7p5_compared_a_reading_with_one_from_ten_minutes_ago():
    """'The first one-minute reading below the previous reading': a previous reading that old is
    not the previous minute. Unknown, not a fire (and not a quiet no-fire either)."""
    state = None
    out = []
    for minute, bid in ((1, px(8)), (2, px(10)), (12, px(7))):
        s = evaluate_arm(ALL_ARMS["D7P5"], lot(), obs(minute, bid), state,
                         process_started_at=STARTED, rules=RULES)
        state = s.state
        out.append(s.status)
    assert out == ["not_fired", "not_fired", "unevaluable"], out
    # and the next adjacent pair is judged normally again
    s = evaluate_arm(ALL_ARMS["D7P5"], lot(), obs(13, px(6)), state, process_started_at=STARTED,
                     rules=RULES)
    assert s.status == "fired", s


def test_d7p5_fired_on_a_first_reading():
    """Nothing to be below: the first readable reading of a lot is a not-fired, never a fire."""
    s = evaluate_arm(ALL_ARMS["D7P5"], lot(), obs(1, px(30)), None, process_started_at=STARTED,
                     rules=RULES)
    assert s.status == "not_fired" and s.fired is False


# --------------------------------------------------------------- pricing and grading
def test_a_dyn_lite_arm_was_priced_at_zero_when_no_next_bid_existed():
    """Unknown is not zero: a fire on the LAST recorded observation has no next bid, so its S1 is
    unpriced and the report counts it as unpriced."""
    path = [obs(i + 1, px(-6)) for i in range(5)]
    out = replay_arm(ALL_ARMS["CUT5"], lot(), path, flatten_at=None,
                     process_started_at=STARTED, rules=RULES)
    assert out.status == "fired" and out.index == 4
    assert out.verdict.would_exit_price is None and out.verdict.net_at_next is None
    row = pair_with_real(out, venue="webull", lot_key="k", market_day=T0.date(),
                         opened_at=T0, closed_at=T0 + dt.timedelta(minutes=90),
                         real_decided_at=T0 + dt.timedelta(minutes=80), real_net=-20.0)
    assert row.diff_s1 is None, "an unpriced verdict is not a zero difference"
    rep = arm_report([row], [], min_windows=30, min_days=15)["CUT5"]
    assert rep.s1_unpriced == 1 and rep.verdict == "INSUFFICIENT"


def test_a_cut_arm_fired_after_the_session_flatten():
    """The flatten wins at the moment it begins, whatever an arm says."""
    flat = T0 + dt.timedelta(minutes=3)
    path = [obs(i + 1, px(-6)) for i in range(8)]
    for name in ("CUT5", "CUT10"):
        out = replay_arm(ALL_ARMS[name], lot(), path, flatten_at=flat,
                         process_started_at=STARTED, rules=RULES)
        assert out.status == "session_end", (name, out)


def test_a_replayed_cut_peeked_at_a_later_observation():
    """Causal: the verdict at k reads observations 0..k only. Rewriting every later bid cannot
    move it."""
    base = [obs(i + 1, b) for i, b in enumerate([px(-3), px(-4)] + [px(-6)] * 5 + [px(40)])]
    scrambled = [*base[:6], obs(7, px(-999)), obs(8, px(999))]
    a = replay_arm(ALL_ARMS["CUT5"], lot(), base, flatten_at=None, process_started_at=STARTED,
                   rules=RULES)
    b = replay_arm(ALL_ARMS["CUT5"], lot(), scrambled, flatten_at=None,
                   process_started_at=STARTED, rules=RULES)
    assert a.index == b.index == 4
    assert a.verdict.bid_at_signal == b.verdict.bid_at_signal == px(-6)


def test_the_new_arms_read_no_state_they_were_not_given():
    """'Armed' is derived from the high, never stored as a flag that could survive a restart."""
    from tbot.risk.exit_arms import ArmState

    fields = {f.name for f in dataclasses.fields(ArmState)}
    assert "armed" not in fields and "reached" not in fields
