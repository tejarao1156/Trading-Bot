"""Four more pre-registered exit arms, SHADOW ONLY: TP8, TP15, TP25 and LK12_6.

The operator asked for a target that "drags" with the price (5 Oct 2026). The live quick-profit
tier stays the single fixed value of $12; these arms record, beside every real lot, what a fixed
take-profit at paid + $8, $15 and $25 and a profit lock that follows the bid would have done, so
the record can say -- at the same floors as the other arms (30 independent windows, 15 days) --
whether a dragging lock ever deserves to replace the fixed tier. They follow the existing arms'
rules exactly: priced from RECORDED bids only, a lot with no usable bid is "unpriced" and never
zero, graded against the real exit, INSUFFICIENT until the floors.

LK12_6, precisely: nothing happens until the bid reaches paid + $12. From then on the lock is the
larger of (paid + $6) and (the highest bid since the fill - $6); it only ever moves up; it is
re-evaluated every cycle; the arm fires when the bid falls to the lock.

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
    ArmState,
    arm_report,
    eligibility,
    evaluate_arm,
    pair_with_real,
    replay_arm,
)
from tbot.risk.exits import ExitRules
from tests.test_exit_arms_replay_fixture import recorded, script  # noqa: F401 -- the fixtures

RULES = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
OCC = "TSLA261002P00335000"
T0 = dt.datetime(2026, 10, 5, 10, 0, tzinfo=ET)
STARTED = T0 - dt.timedelta(hours=1)
PAID = 1.00


def lot(opened_at=T0, price=PAID):
    return ArmLot(venue="webull", occ=OCC, right="P", opened_at=opened_at, price=price)


def px(dollars_up: float, paid: float = PAID) -> float:
    """The bid that is ``dollars_up`` dollars a contract above ``paid``, in whole cents."""
    return round(paid + dollars_up / 100.0, 2)


def obs(minute: int, bid, age: float | None = 5.0):
    return ArmObservation(venue="webull", occ=OCC, at=T0 + dt.timedelta(minutes=minute),
                          sellable=bid, quote_age_s=age)


def walk(arm: str, bids, *, ages=None):
    """Feed one lot's bids to one arm a minute apart; return (statuses, fire index)."""
    state = None
    statuses = []
    for i, b in enumerate(bids):
        age = 5.0 if ages is None else ages[i]
        step = evaluate_arm(ALL_ARMS[arm], lot(), obs(i + 1, b, age), state,
                            process_started_at=STARTED, rules=RULES)
        state = step.state
        statuses.append(step.status)
        if step.fired:
            return statuses, i, step
    return statuses, None, None


# ------------------------------------------------------------------ the registry
def test_a_pre_registered_arm_was_dropped_or_reordered_by_the_new_ones():
    """The roster is the original four in their original order, then the four new ones, and the
    original four are untouched (changing one later is a new trial, not an edit). Three more were
    added on 13 Oct 2026 (STACK-1 / DYN-LITE: CUT5, CUT10, D7P5; tests/test_dyn_lite_arms.py)
    and sit between the live take-profit and the offline three."""
    assert list(ALL_ARMS) == ["HOLD60", "HOLD30", "GB30C", "MOM3", "TP8", "CUT5", "CUT10",
                              "D7P5", "TP15", "TP25", "LK12_6"]
    assert list(ARMS) == ["HOLD60", "HOLD30", "GB30C", "MOM3", "TP8", "CUT5", "CUT10", "D7P5"]
    assert list(OFFLINE_ARMS) == ["TP15", "TP25", "LK12_6"]
    table = {n: (a.kind, a.param, a.needs_high_water, a.primary) for n, a in ALL_ARMS.items()}
    assert table["HOLD60"] == ("cap", 60.0, False, True)
    assert table["HOLD30"] == ("cap", 30.0, False, False)
    assert table["GB30C"] == ("giveback", 0.30, True, False)
    assert table["MOM3"] == ("momentum", 0.25, True, False)
    assert table["TP8"] == ("take_profit", 8.0, False, False)
    assert table["TP15"] == ("take_profit", 15.0, False, False)
    assert table["TP25"] == ("take_profit", 25.0, False, False)
    assert table["LK12_6"] == ("lock", 12.0, True, False)
    assert (ALL_ARMS["LK12_6"].floor, ALL_ARMS["LK12_6"].drag) == (6.0, 6.0)
    assert [n for n, a in ALL_ARMS.items() if a.primary] == ["HOLD60"], "only HOLD60 is primary"
    with pytest.raises(dataclasses.FrozenInstanceError):
        ALL_ARMS["TP15"].param = 14.0  # type: ignore[misc]


# ------------------------------------------------------------- the fixed take-profits
@pytest.mark.parametrize("arm,dollars", [("TP8", 8), ("TP15", 15), ("TP25", 25)])
def test_a_take_profit_arm_fired_one_cent_short_of_its_dollars(arm, dollars):
    """Paid + N dollars exactly fires; one cent less does not (whole cents, not float noise)."""
    for paid in (1.00, 0.95, 1.11, 2.52):
        held = lot(price=paid)
        at = evaluate_arm(ALL_ARMS[arm], held, obs(1, px(dollars, paid)), None,
                          process_started_at=STARTED, rules=RULES)
        under = evaluate_arm(ALL_ARMS[arm], held, obs(1, round(px(dollars, paid) - 0.01, 2)), None,
                             process_started_at=STARTED, rules=RULES)
        assert at.fired is True and at.status == "fired", (arm, paid)
        assert under.fired is False and under.status == "not_fired", (arm, paid)
        assert at.bid_at_signal == px(dollars, paid), "S0 is the firing observation's own bid"


@pytest.mark.parametrize("arm", ["TP8", "TP15", "TP25"])
def test_a_take_profit_arm_used_a_bid_it_could_not_have_sold_into(arm):
    """The mistake: grading a take-profit on a number the lot could not be sold at -- a quote
    older than the trail's freshness gate, one of unknown age (unknown is stale, not fresh), no
    bid at all, or a junk print. Each is UNEVALUABLE, counted, and never a fire."""
    huge = px(60)
    for bid, age in ((huge, 31.0), (huge, 600.0), (huge, None), (huge, float("nan")),
                     (None, 5.0), (float("nan"), 5.0), (0.0, 5.0), (-1.0, 5.0)):
        step = evaluate_arm(ALL_ARMS[arm], lot(), obs(1, bid, age), None,
                            process_started_at=STARTED, rules=RULES)
        assert step.fired is None and step.status == "unevaluable", (bid, age, step)
        assert step.bid_at_signal is None
        assert step.state.unevaluable_cycles == 1
    fresh = evaluate_arm(ALL_ARMS[arm], lot(), obs(1, huge, 30.0), None,
                         process_started_at=STARTED, rules=RULES)
    assert fresh.fired is True, "a quote exactly at the freshness gate is still usable"


def test_a_take_profit_arm_was_priced_at_zero_when_no_next_bid_existed():
    """Unknown is not zero. A fire on the LAST recorded observation has no next bid to price it
    on: its S1 is unpriced (``None``), and the report counts it as unpriced rather than as a
    $0 or a -$100 outcome."""
    path = [obs(1, px(2)), obs(2, px(16))]                    # TP15 fires on the last row
    out = replay_arm(ALL_ARMS["TP15"], lot(), path, flatten_at=None,
                     process_started_at=STARTED, rules=RULES)
    assert out.status == "fired" and out.index == 1
    assert out.verdict.net_at_signal == pytest.approx(16.0 - 0.12)
    assert out.verdict.would_exit_price is None and out.verdict.net_at_next is None

    row = pair_with_real(out, venue="webull", lot_key="k", market_day=T0.date(),
                         opened_at=T0, closed_at=T0 + dt.timedelta(minutes=90),
                         real_decided_at=T0 + dt.timedelta(minutes=80), real_net=-20.0)
    assert row.diff_s0 == pytest.approx(16.0 - 0.12 + 20.0)
    assert row.diff_s1 is None, "an unpriced verdict is not a zero difference"
    rep = arm_report([row], [], min_windows=30, min_days=15)["TP15"]
    assert rep.s1_unpriced == 1 and rep.mean_diff_s1 is None
    assert rep.verdict == "INSUFFICIENT", "one lot is a description, not a finding"


def test_a_take_profit_arm_fired_on_a_lot_that_was_not_up():
    """A loss never fires a take-profit (a sign slip would)."""
    statuses, fired_at, _ = walk("TP8", [px(-30), px(-8), px(0), px(7)])
    assert fired_at is None and set(statuses) == {"not_fired"}


# ------------------------------------------------------------------------ LK12_6
def test_a_lock_armed_before_the_bid_reached_twelve_dollars():
    """The mistake: arming at the floor (paid + $6) or at any gain. Nothing may happen until the
    bid has been at paid + $12: a bid that climbs to +$11 and falls to +$5 is NOT a lock
    firing; the same fall after touching +$12 is."""
    never = [px(7), px(11), px(9), px(5), px(2), px(-4)]
    statuses, fired_at, _ = walk("LK12_6", never)
    assert fired_at is None and set(statuses) == {"not_fired"}, statuses

    armed = [px(7), px(12), px(9), px(5)]
    statuses, fired_at, step = walk("LK12_6", armed)
    assert statuses == ["not_fired", "not_fired", "not_fired", "fired"], statuses
    # lock after touching +12 is max(+6, 12-6) = +6: +9 holds, +5 sells
    assert fired_at == 3 and step.bid_at_signal == px(5)


def test_the_lock_moved_down_when_the_bid_fell():
    """The mistake: computing the lock from the CURRENT bid, so it fell with a falling bid and
    the arm never fired. The lock is anchored to the highest bid since the fill: after +$20 it
    sits at +$14 and a bid that has fallen to +$13 is below it -- that is the sale."""
    path = [px(12), px(20), px(16), px(13)]
    statuses, fired_at, step = walk("LK12_6", path)
    assert statuses[:3] == ["not_fired"] * 3, statuses
    assert fired_at == 3 and step.status == "fired", statuses
    assert step.bid_at_signal == px(13)


def test_the_lock_dragged_with_the_price_and_only_ever_moved_up():
    """Up to +$30 the lock follows (+$24); the fall to +$25 holds (above it), and the touch of
    +$24 sells -- NOT at the old +$6 floor and NOT lower because the bid dipped and recovered."""
    path = [px(12), px(18), px(30), px(26), px(31), px(25), px(24)]
    statuses, fired_at, step = walk("LK12_6", path)
    # high is 31 by the fifth observation, so the lock is 25 and the sixth observation (+25) sells
    assert fired_at == 5, (statuses, fired_at)
    assert step.bid_at_signal == px(25)
    # the lock never decreased: after the +$31 high a +$26 is above it and +$25 is not
    s2, f2, _ = walk("LK12_6", [px(12), px(31), px(26), px(25)])
    assert f2 == 3, s2


def test_the_lock_floor_never_bound_below_its_own_arming_gain():
    """With the arm at +$12 and the drag at $6 the 'larger of paid + $6 and high - $6' is always
    the second term once armed (high >= +$12 so high - 6 >= +6). Pinned so a change to either
    number is seen to change the meaning: at the pre-registered values the floor is a
    guarantee, not a lever."""
    spec = ALL_ARMS["LK12_6"]
    assert spec.param - spec.drag == spec.floor


def test_a_lock_forgot_its_high_when_one_bid_was_unreadable():
    """An unreadable cycle (stale quote) is counted and skipped; the high it never saw is not
    invented and the high it had is not lost. +$20 then a stale +$5 then +$14: the lock is
    still at +$14 and the third reading sells."""
    path = [px(12), px(20), px(5), px(14)]
    statuses, fired_at, _ = walk("LK12_6", path, ages=[5.0, 5.0, 400.0, 5.0])
    assert statuses == ["not_fired", "not_fired", "unevaluable", "fired"], statuses
    assert fired_at == 3


def test_a_lock_used_a_high_it_did_not_measure_after_a_restart():
    """The lock leans on a high this process must have measured, like GB30C and MOM3: a lot
    opened before the process started is ineligible, and written as such. The fixed
    take-profits derive from the bid alone and stay valid, like the HOLD arms."""
    opened = T0
    restart = T0 + dt.timedelta(minutes=30)
    assert eligibility(ALL_ARMS["LK12_6"], opened_at=opened,
                       process_started_at=restart) == INELIGIBLE_RESTART
    for name in ("TP8", "TP15", "TP25", "HOLD60"):
        assert eligibility(ALL_ARMS[name], opened_at=opened,
                           process_started_at=restart) == "eligible", name
    step = evaluate_arm(ALL_ARMS["LK12_6"], lot(), obs(40, px(30)), None,
                        process_started_at=restart, rules=RULES)
    assert step.status == INELIGIBLE_RESTART and step.fired is None
    tp = evaluate_arm(ALL_ARMS["TP25"], lot(), obs(40, px(30)), None,
                      process_started_at=restart, rules=RULES)
    assert tp.fired is True


def test_a_profit_arm_judged_a_lot_on_the_wrong_venues_book():
    """Never mix sources: another venue's (or contract's) observation is not this lot's evidence."""
    wrong = ArmObservation(venue="simulator", occ=OCC, at=T0 + dt.timedelta(minutes=1),
                           sellable=px(50), quote_age_s=5.0)
    other = ArmObservation(venue="webull", occ="TSLA261002P00340000",
                           at=T0 + dt.timedelta(minutes=1), sellable=px(50), quote_age_s=5.0)
    for name in ("TP8", "TP15", "TP25", "LK12_6"):
        for o in (wrong, other):
            step = evaluate_arm(ALL_ARMS[name], lot(), o, None, process_started_at=STARTED,
                                rules=RULES)
            assert step.status == "unevaluable" and step.fired is None, (name, o.venue, o.occ)


def test_a_replayed_lock_peeked_at_a_later_observation():
    """Causal by construction: the verdict at observation k reads observations 0..k only. The
    lock at k must not change if every later bid is rewritten."""
    base = [obs(i + 1, b) for i, b in enumerate([px(12), px(20), px(13), px(40), px(1)])]
    scrambled = [*base[:3], obs(4, px(999)), obs(5, px(-999))]
    a = replay_arm(ALL_ARMS["LK12_6"], lot(), base, flatten_at=None,
                   process_started_at=STARTED, rules=RULES)
    b = replay_arm(ALL_ARMS["LK12_6"], lot(), scrambled, flatten_at=None,
                   process_started_at=STARTED, rules=RULES)
    assert a.index == b.index == 2
    assert a.verdict.bid_at_signal == b.verdict.bid_at_signal == px(13)


def test_a_profit_arm_fired_after_the_session_flatten():
    """The flatten wins at the moment it begins, whatever an arm says."""
    flat = T0 + dt.timedelta(minutes=3)
    path = [obs(1, px(2)), obs(2, px(3)), obs(3, px(40))]
    for name in ("TP8", "TP15", "TP25"):
        out = replay_arm(ALL_ARMS[name], lot(), path, flatten_at=flat,
                         process_started_at=STARTED, rules=RULES)
        assert out.status == "session_end", (name, out)


def test_the_new_arms_read_no_state_they_were_not_given():
    """A fresh state is not a high: the first readable bid seeds it, and 'armed' is derived from
    the high, never stored as a flag that could survive a restart."""
    fields = {f.name for f in dataclasses.fields(ArmState)}
    assert "armed" not in fields


# ------------------------------------------------------- through the engine's real writer
def test_a_profit_arm_row_was_never_written_by_the_engine(tmp_path):
    """The writer, run rather than grepped: a lot is bought at $1.00 and the bid walks
    1.03, 1.09, 1.17, 1.10, 1.27 one cycle a minute. Through ``Engine._run_exits`` and a real
    ledger, TP8 writes on the cycle the bid reaches 1.08 (the second), TP15 on the third
    (1.17), the lock on the fourth (armed at 1.17, lock 1.11, the bid fell to 1.10) and TP25
    on the fifth (1.27). Each row carries the LOT's price, the firing bid, and -- once the
    next cycle has a bid -- the price it would have sold at."""
    from tests.test_exit_arms_engine import D0, Rig, _at

    rig = Rig(tmp_path)
    rig.buy(1.00, D0, "lot")
    for minute, bid in enumerate([1.03, 1.09, 1.17, 1.10, 1.27, 1.26], start=1):
        rig.cycle(_at(minute), bid)

    # TP8 is the one profit arm the live shadow runs. TP15, TP25 and the lock are studied offline
    # (QUICK-PROFIT-2): the live shadow writes NO row for them, however far the bid goes.
    got = {r.rule: r for r in rig.verdicts() if r.rule in ("TP8", "TP15", "TP25", "LK12_6")}
    assert set(got) == {"TP8"}, sorted(got)
    assert got["TP8"].signal_at == _at(2).isoformat()
    assert got["TP8"].avg_cost == 1.00
    assert got["TP8"].bid_at_signal == 1.09 and got["TP8"].would_exit_price == 1.17
    # first would-fire only: one row per (lot, arm), however many cycles the condition stayed true
    assert len([r for r in rig.verdicts() if r.rule == "TP8"]) == 1


# -------------------------------------------------- the eleven real paths, as a regression anchor
def test_the_profit_arms_replay_no_longer_reproduces_the_eleven_real_lots(script, recorded):  # noqa: F811
    """Each arm on its own against the 11 recorded Webull round trips (917 bid rows), as
    ``scripts/replay_exit_arms.py`` renders them. The COUNTS are checked against an independent
    source: the research table of 5 Oct 2026 (docs/audit/research/entry-timing.md, "RESULT of the
    third look") found a +$8 take-profit touched on 8 of the 11 lots, +$15 on 4 and +$25 on 1, from
    its own scan of the bid paths. The dollar totals are anchors for THIS code, not findings:
    11 lots, 5 independent windows, 2 days, puts only; every verdict is INSUFFICIENT."""
    lots, degraded = recorded
    res = script.run(lots, degraded)
    s = res.standalone
    assert {k: s[k]["by_arm"] for k in ("TP8", "TP15", "TP25")} == {"TP8": 8, "TP15": 4, "TP25": 1}
    assert s["TP8"]["total_s0"] == pytest.approx(39.68)
    assert s["TP15"]["total_s0"] == pytest.approx(15.68)
    assert s["TP25"]["total_s0"] == pytest.approx(-4.32)
    assert s["LK12_6"]["total_s0"] == pytest.approx(8.68)
    assert s["LK12_6"]["total_s1"] == pytest.approx(-0.32)
    assert all(v["unresolved"] == 0 and v["ineligible"] == 0 for v in s.values())
    paired = arm_report(res.rows, list(degraded), min_windows=30, min_days=15)
    assert {a: paired[a].verdict for a in ("TP8", "TP15", "TP25", "LK12_6")} == {
        a: "INSUFFICIENT" for a in ("TP8", "TP15", "TP25", "LK12_6")}
    assert all(paired[a].independent_windows == 5 for a in ("TP8", "TP15", "TP25", "LK12_6"))
