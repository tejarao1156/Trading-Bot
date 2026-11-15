"""The entry-arms module (``tbot.shadow_learning.research.entry_arms``), the pure half of the DRIVE-WAIT shadow.

Every test here is named after a mistake, and each was proved by reinstating that mistake
and watching the named test fail. A test that passes both ways is decoration and worse than
none. Nothing here uses the network, a broker, a model or the live ledger.

The hand-computed book used throughout: the print is flat at 100.00 and jumps to 100.40
(+0.40%, over the drive's 0.30%) at the 09:46:05 snapshot, so the drive fires there. The call
asks 1.02 up to and including that snapshot and 0.90 after it (bid two cents under the ask).
So the control ``W0`` buys 1.02 and, 45 minutes on, sells the 0.88 bid: (0.88 - 1.02) x 100 -
0.12 = -14.12. ``W10`` buys at 09:56:05, 0.90, and sells 0.88 at 10:41:05: -2.12, so the
paired difference is +12.00 at S0.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import gzip
import json
from pathlib import Path

import pytest

from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.research import cost_alternatives as ca
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.shadow_learning.research import entry_arms as ea
from tests._entry_arms_support import (
    CALL,
    CALL2,
    DAY,
    OPEN_PX,
    PUT,
    S,
    World,
    all_records,
    at,
    config,
    delayed_same_contract,
    drive_up,
    fires_and_pricing,
    full_day,
    minutes,
    overlapping_records,
    pair_records,
    rec,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "shadow_learning" / "research" / "entry_arms.py"
FIXTURE = Path(__file__).parent / "fixtures" / "entry_arms_fourteen_entries.json.gz"
UTC = dt.UTC
CFG = config()
FAST = {"floor_windows": 2, "floor_sessions": 2}
"""Floors lowered for a test that needs the statistics themselves; the floors are tested apart."""


def ask_drop(t):
    return 1.02 if t <= at(9, 46, 5) else 0.90


def bid_drop(t):
    return ask_drop(t) - 0.02


def drop_world(**kw) -> World:
    return World(full_day(drive_up(), ask=ask_drop, bid=bid_drop, **kw))


def one_fire(world: World, **kw):
    (f, pricing), = fires_and_pricing(world, **kw)
    return f, pricing


# --------------------------------------------------------------- the clock
def test_a_delayed_entry_was_priced_on_a_snapshot_the_bot_did_not_yet_hold():
    """A capture stamped before the nominal time that arrived after it was not in hand."""
    snaps = [s for s in full_day(drive_up(), ask=0.95, bid=0.93)
             if s.ingest != at(9, 56, 5)]           # the regular 09:56:05 capture is missing
    late = S(at(9, 56, 7), OPEN_PX * 1.004, bid=0.48, ask=0.50, lag_s=5.0)  # taken 09:56:02
    world = World([*snaps, late])
    f, pricing = one_fire(world)
    nominal = f.at + dt.timedelta(minutes=10)
    assert late.taken <= nominal < late.ingest
    held, _why = world.timeline.held(nominal)
    assert held is not None and held.key != late.key
    d = pricing["W10"].decision
    assert d.traded and d.leg is not None
    assert d.leg.ask == pytest.approx(0.95), "the delayed arm bought a quote it did not yet hold"
    assert pricing["W10"].s0[45].entry_ask == pytest.approx(0.95)


def test_the_fire_was_stamped_with_the_snapshots_capture_instead_of_its_arrival():
    """The drive can act only when the snapshot has arrived."""
    early = S(at(9, 45, 58), OPEN_PX * 1.004, lag_s=10.0)     # captured 09:45:48, held 09:45:58
    arrives = S(at(9, 46, 3), OPEN_PX * 1.004, lag_s=20.0)    # captured 09:45:43, held 09:46:03
    world = World([S(at(9, 40, 5), OPEN_PX), early, arrives])
    fires = ea.detect_fires(world.timeline, OPEN_PX, CFG, day=DAY)
    assert [f.at for f in fires] == [arrives.ingest], "the 09:45:58 arrival is before the window"


def test_a_print_before_the_drive_window_opened_fired():
    snaps = [S(at(9, 40, 5), OPEN_PX * 1.01), S(at(9, 45, 55), OPEN_PX * 1.01),
             S(at(9, 46, 5), OPEN_PX * 1.01)]
    fires = ea.detect_fires(World(snaps).timeline, OPEN_PX, CFG, day=DAY)
    assert [f.at for f in fires] == [at(9, 46, 5)]


def test_the_shadow_window_followed_the_live_drive_start_instead_of_the_briefs_0946():
    """DRIVE-EARLY moved the live drive to 09:31 and retired ``opening_drive_start_min``. The shadow
    is pinned to the brief's 09:46: whatever the live drive's start keys say, a print at 09:40 is not
    a fire, the first fire is 09:46, and the registry hash does not move (so files written under it
    stay valid)."""
    snaps = [S(at(9, 40, 5), OPEN_PX * 1.01), S(at(9, 46, 5), OPEN_PX * 1.01)]
    early = dict(CFG, opening_drive_start_min=1.0, opening_drive_first_entry_min=1.0)
    fires = ea.detect_fires(World(snaps).timeline, OPEN_PX, early, day=DAY)
    assert [f.at for f in fires] == [at(9, 46, 5)]
    assert ea.DRIVE_START_MIN == 16.0
    assert ea.registry_hash(early) == ea.registry_hash(CFG)
    assert ea.protocol(early)["fire"]["start_min"] == ea.DRIVE_START_MIN, "the trigger start is in the pre-registered protocol"


def test_a_snapshot_held_at_the_close_of_the_drive_window_fired():
    """The window is half open, [start, end): 09:46:00 is in, 09:58:00 is out, 09:57:59 is in."""
    start = dt.timedelta(minutes=ea.DRIVE_START_MIN)
    end = dt.timedelta(minutes=float(CFG["opening_drive_end_min"]))
    open_at = at(9, 30)

    def fired(when):
        return ea.detect_fires(World([S(when, OPEN_PX * 1.01)]).timeline, OPEN_PX, CFG, day=DAY)

    assert [f.at for f in fired(open_at + start)] == [open_at + start], "the start is inside"
    assert fired(open_at + start - dt.timedelta(seconds=1)) == [], "a second early is outside"
    assert [f.at for f in fired(open_at + end - dt.timedelta(seconds=1))], "a second before the end"
    assert fired(open_at + end) == [], "the window's end is exclusive, as in the drive"


def test_the_threshold_boundary_move_did_not_fire():
    """(100.30 - 100) / 100 is 0.0029999999999999714 in binary: the exact boundary fires."""
    world = World([S(at(9, 46, 5), 100.30)])
    (fire,) = ea.detect_fires(world.timeline, OPEN_PX, CFG, day=DAY)
    assert fire.direction == "up"
    below = World([S(at(9, 46, 5), 100.29)])
    assert ea.detect_fires(below.timeline, OPEN_PX, CFG, day=DAY) == []


def test_a_snapshot_with_no_print_fired_or_stood_in_for_one():
    world = World([S(at(9, 46, 5), None), S(at(9, 47, 5), None)])
    assert ea.detect_fires(world.timeline, OPEN_PX, CFG, day=DAY) == []
    assert ea.detect_fires(world.timeline, None, CFG, day=DAY) == []
    assert ea.detect_fires(world.timeline, 0.0, CFG, day=DAY) == []


def test_a_refire_inside_the_gap_or_on_the_same_move_was_counted_as_a_new_fire():
    """The drive's own rule: 30 minutes since the last fire AND the move changed by a full 0.30%."""
    def run(path):
        snaps = [S(at(h, m, 5), p) for h, m, p in path]
        return ea.detect_fires(World(snaps).timeline, OPEN_PX, CFG, day=DAY)

    base = (9, 46, 100.40)
    # the same move, an hour later: the same signal, not a new one
    assert len(run([base, (10, 50, 100.41)])) == 1
    # a new move, but only twenty minutes on: the previous position has not had its hold
    assert len(run([base, (10, 6, 100.80)])) == 1
    # a new move and thirty minutes on: a second fire
    assert len(run([base, (10, 16, 100.80)])) == 2
    # a reversal is also a new signal
    fires = run([base, (10, 16, 99.60)])
    assert [f.direction for f in fires] == ["up", "down"]


def test_the_refire_cap_was_not_the_drives_own_cap():
    cfg = dict(CFG, opening_drive_max_fires_per_day=1)
    snaps = [S(at(9, 46, 5), 100.40), S(at(10, 20, 5), 101.00), S(at(11, 0, 5), 101.60)]
    assert len(ea.detect_fires(World(snaps).timeline, OPEN_PX, cfg, day=DAY)) == 1
    assert len(ea.detect_fires(World(snaps).timeline, OPEN_PX, dict(CFG), day=DAY)) == 3


# ------------------------------------------------------------- persistence
@pytest.mark.parametrize(("print_at_ten", "traded", "word"), [
    (100.40, True, ""),
    (100.30, True, ""),               # exactly the threshold still holds
    (100.20, False, "faded"),         # same direction, inside the threshold
    (99.50, False, "reversed"),       # the other way
    (None, False, "no print"),        # unknown does not persist
])
def test_a_delayed_arm_bought_after_the_move_had_faded(print_at_ten, traded, word):
    snaps = full_day(lambda t: OPEN_PX if t < at(9, 46) else (
        print_at_ten if t == at(9, 56, 5) else OPEN_PX * 1.004))
    _f, pricing = one_fire(World(snaps))
    assert pricing["W0"].decision.traded, "the control buys at the fire whatever happens next"
    d = pricing["W10"].decision
    assert d.traded is traded, d.reason
    if not traded:
        assert word in (d.reason or ""), d.reason
        assert pricing["W10"].s0[45].priced is False and pricing["W10"].s0[45].pnl_usd is None


def test_the_wait_arm_bought_a_contract_chosen_before_the_wait():
    """W10 chooses afresh at +10; the diagnostic W10s holds back the fire's own contract."""
    def quotes(t):
        if t <= at(9, 46, 5):
            return {CALL: (1.00, 1.02), CALL2: (2.40, 2.50)}     # CALL2 is over the budget
        return {CALL: (2.40, 2.50), CALL2: (1.00, 1.02)}         # and now CALL is

    snaps = [dataclasses.replace(s, quotes=quotes(s.ingest), occs=(CALL, CALL2))
             for s in full_day(drive_up())]
    _f, pricing = one_fire(World(snaps))
    assert pricing["W0"].decision.symbol == CALL
    assert pricing["W10s"].decision.symbol == CALL, "the diagnostic must hold the control's contract"
    assert pricing["W10"].decision.symbol == CALL2, "W10 must choose again on the snapshot then held"
    assert pricing["W15"].decision.symbol == CALL2


def test_the_delayed_arm_chose_its_contract_with_a_copy_of_the_drives_rule(monkeypatch):
    """The pick is the drive's select_contract, reached through the cost-alternatives view."""
    world = drop_world()
    monkeypatch.setattr(ca, "select_contract", lambda *a, **k: None)
    _f, pricing = one_fire(world)
    for arm in ("W0", "W10", "W15"):
        assert not pricing[arm].decision.traded
        assert "filters" in pricing[arm].decision.reason
    monkeypatch.undo()
    assert one_fire(world)[1]["W0"].decision.traded


# -------------------------------------------------------------- the pairing
def test_a_no_trade_arm_was_valued_at_zero_in_the_paired_difference():
    recs = pair_records([10.0, 10.0, 10.0, 10.0])
    recs[-1] = rec(dt.date(2026, 9, 4), "W10", 45, s0=None, s1=None, traded=False)
    cell = ea.paired_cell(recs, "W10", 45, "S1")
    assert len(cell.rows) == 3 and cell.excluded["arm_no_trade"] == 1
    s = ea.summarise_cell(cell, **FAST)
    assert s["mean_usd"] == pytest.approx(10.0), "a missing pair was averaged in as a zero"
    # and a control that did not trade is the same: no pair, never a zero
    recs2 = pair_records([10.0, 10.0, 10.0])
    recs2[0] = rec(dt.date(2026, 9, 1), "W0", 45, s0=None, s1=None, traded=False)
    cell2 = ea.paired_cell(recs2, "W10", 45, "S1")
    assert len(cell2.rows) == 2 and cell2.excluded["control_no_trade"] == 1


def test_the_wait_arm_was_paired_with_the_real_two_hour_exit_instead_of_the_same_hold():
    """The comparison is the control's *same* hold, not the drive's real exit and not another hold."""
    d = dt.date(2026, 9, 1)
    recs = [rec(d, "W0", 45, s0=-10.0, s1=-10.0), rec(d, "W0", 60, s0=-20.0, s1=-20.0),
            rec(d, "W10", 45, s0=-5.0, s1=-5.0), rec(d, "W10", 60, s0=-5.0, s1=-5.0)]
    (r45,) = ea.paired_cell(recs, "W10", 45, "S1").rows
    (r60,) = ea.paired_cell(recs, "W10", 60, "S1").rows
    assert r45.diff_usd == pytest.approx(5.0)
    assert r60.diff_usd == pytest.approx(15.0), "the 60-minute arm was paired with another hold"


def test_a_hold_cut_short_by_the_flatten_was_counted_as_a_full_hold():
    """A late fire's 45-minute hold ends at the 15:40 flatten: flagged, excluded and counted."""
    world = World(full_day(drive_up(fire=(15, 0)), ask=1.02, bid=1.00))
    _f, pricing = one_fire(world)
    p = pricing["W0"].s0[45]
    assert p.priced and p.cut_by_flatten is True
    assert p.exit_at == at(15, 40), "the cut hold must exit at the flatten, not run past it"
    recs = all_records(world)
    cell = ea.paired_cell(recs, "W10", 45, "S0")
    assert cell.rows == () and cell.excluded["cut_by_flatten"] == 1


def test_a_gap_in_the_recorded_book_was_priced_from_a_later_snapshot():
    """W10's nominal 09:56:05 falls in a hole from 09:50 to 09:57: unpriced, not the 09:58 quote."""
    snaps = [s for s in full_day(drive_up(), ask=ask_drop, bid=bid_drop)
             if not (at(9, 50, 0) <= s.ingest <= at(9, 57, 30))]
    _f, pricing = one_fire(World(snaps))
    d = pricing["W10"].decision
    assert not d.traded and "old" in d.reason
    assert pricing["W10"].s0[45].pnl_usd is None
    recs = all_records(World(snaps))
    assert ea.paired_cell(recs, "W10", 45, "S0").excluded["arm_no_trade"] == 1


def test_a_delayed_same_contract_entry_across_a_recording_gap_was_priced_from_an_old_row():
    """The anchor's own entry read: the row held at the nominal time, or nothing."""
    snaps = [s for s in full_day(drive_up(), ask=ask_drop, bid=bid_drop)
             if not (at(9, 50, 0) <= s.ingest <= at(9, 57, 30))]
    world = World(snaps)
    nominal = at(9, 56, 5)
    p = ea.price_decision(delayed_same_contract(CALL, "C", nominal), world.series, 45)
    assert p.priced is False and p.pnl_usd is None
    ok = ea.price_decision(delayed_same_contract(CALL, "C", at(9, 49, 30)), world.series, 45)
    assert ok.priced, "a row 25 seconds old is a held quote"


def test_an_exit_across_a_recording_gap_was_valued_at_zero():
    """The control's 10:31:05 exit lands in a hole: unresolved, neither zero nor the entry loss."""
    snaps = [s for s in full_day(drive_up(), ask=ask_drop, bid=bid_drop)
             if not (at(10, 20, 0) <= s.ingest <= at(10, 40, 0))]
    world = World(snaps)
    _f, pricing = one_fire(world)
    p = pricing["W0"].s0[45]
    assert p.priced is False and p.pnl_usd is None and "gap" in (p.reason or "")
    assert pricing["W0"].s1[45].pnl_usd is None
    cell = ea.paired_cell(all_records(world), "W10", 45, "S0")
    assert cell.rows == () and cell.excluded["unpriced"] == 1
    # a hole that opens only AFTER the S0 exit row: the sale at S0 is a held quote, the sale one
    # snapshot later would be the first quote after the hole, which is the hole and not a delay
    after = World([s for s in full_day(drive_up(), ask=ask_drop, bid=bid_drop)
                   if not (at(10, 31, 30) < s.ingest < at(10, 45, 0))])
    _f2, pricing2 = one_fire(after)
    assert pricing2["W0"].s0[45].priced, "the S0 exit row at 10:31:05 is held"
    s1 = pricing2["W0"].s1[45]
    assert s1.priced is False and s1.pnl_usd is None, (
        "S1 sold into the first quote after a 14-minute recording hole")
    assert "delayed exit" in (s1.reason or "")


def test_overlapping_fires_were_counted_as_independent_windows():
    """Three fires 20 minutes apart are one window at a 55-minute span, in every statistic."""
    per_day = [[10.0, 3.0, -4.0] for _ in range(4)]       # only the first fire of a day is kept
    cell = ea.paired_cell(overlapping_records(per_day), "W10", 45, "S1")
    s = ea.summarise_cell(cell, **FAST)
    assert s["pairs"] == 12 and s["windows"] == 4 and s["sessions"] == 4
    assert s["better"] == 4 and s["worse"] == 0, "better and worse count windows, not pairs"
    assert s["mean_usd"] == pytest.approx(10.0), "the mean was taken over overlapping pairs"
    assert not s["insufficient"], "the lowered test floors are met by 4 windows"
    assert [x["n"] for x in s["session_signs"]] == [1, 1, 1, 1]


def test_the_floor_counted_overlapping_pairs_as_windows():
    """29 sessions of two overlapping fires are 58 pairs and 29 windows: below the floor of 30."""
    below = ea.summarise_cell(ea.paired_cell(
        overlapping_records([[5.0, 5.0]] * (MIN_INDEPENDENT - 1)), "W10", 45, "S1"))
    assert below["pairs"] == 2 * (MIN_INDEPENDENT - 1) >= MIN_INDEPENDENT
    assert below["windows"] == MIN_INDEPENDENT - 1 and below["insufficient"]
    assert below["mean_usd"] is None and below["interval_usd"] is None
    assert below["shadow_confidence"] is None
    enough = ea.summarise_cell(ea.paired_cell(
        overlapping_records([[5.0, 5.0]] * MIN_INDEPENDENT), "W10", 45, "S1"))
    assert enough["windows"] == MIN_INDEPENDENT and not enough["insufficient"]
    assert enough["mean_usd"] == pytest.approx(5.0)


def test_the_statistics_were_computed_over_overlapping_pairs_instead_of_windows():
    """The first fire of each session pays +6..+8, the two overlapping ones after it lose $9.

    Over the 30 independent windows the mean is positive, every session is positive and both
    halves are positive; over all 90 pairs every one of those would be negative.
    """
    per_day = [[6.0 + (i % 3), -9.0, -9.0] for i in range(30)]
    s = ea.summarise_cell(ea.paired_cell(overlapping_records(per_day), "W10", 45, "S1"))
    assert s["pairs"] == 90 and s["windows"] == 30 and s["sessions"] == 30
    assert not s["insufficient"]
    assert s["mean_usd"] == pytest.approx(7.0), "the mean was taken over overlapping pairs"
    assert s["interval_usd"][0] > 0, "the interval was drawn over overlapping pairs"
    assert s["positive_session_share"] == 1.0, "the sign-share was taken over overlapping pairs"
    assert all(h > 0 for h in s["halves_usd"]), "a half was averaged over overlapping pairs"
    assert all(x["n"] == 1 and x["sign"] == "+" for x in s["session_signs"])
    assert s["shadow_confidence"] > 0.99, "the confidence was computed from overlapping pairs"


@pytest.mark.parametrize(("control_span", "arm_span"), [(45, 65), (65, 45)])
def test_a_pair_ended_when_its_earlier_leg_exited_instead_of_its_later_one(control_span, arm_span):
    """A fire at 14:00 holds until the LATER of its two exits; a second fire at 14:50 is inside it.

    Ended at the earlier exit (14:45 in the first case) the second fire would be a separate
    window and the same hours of market would be counted twice.
    """
    day = dt.date(2026, 9, 1)
    recs = []
    for fire in ("14:00:00", "14:50:00"):
        recs.append(rec(day, "W0", 45, fire=fire, s0=-10.0, s1=-10.0, hold_span_min=control_span))
        recs.append(rec(day, "W10", 45, fire=fire, s0=-4.0, s1=-4.0, hold_span_min=arm_span))
    # the 14:50 pair is only a window of its own if the first pair ended before 14:50
    s = ea.summarise_cell(ea.paired_cell(recs, "W10", 45, "S1"), **FAST)
    assert s["pairs"] == 2 and s["windows"] == 1


def test_a_stale_quote_pair_entered_the_headline():
    recs = pair_records([10.0, 10.0, 10.0])
    recs[1] = rec(dt.date(2026, 9, 1), "W10", 45, s0=0.0, s1=0.0, fresh=False)
    cell = ea.paired_cell(recs, "W10", 45, "S1")
    assert len(cell.rows) == 2 and cell.excluded["stale_quote"] == 1


# -------------------------------------------------------------- the pricing
def test_the_pessimistic_arm_was_not_pessimistic():
    """S1 is one snapshot of delay on EACH leg: a dearer ask a minute later, a lower bid a minute on.

    The ask rises one cent after the fire and the bid steps down one snapshot after the S0 exit
    row, so a judge that delayed only the buy, or only the sale, or neither, prices differently.
    """
    def ask(t):
        return 1.00 if t <= at(9, 46, 5) else 1.01 if t <= at(9, 47, 5) else 1.02

    def bid(t):
        return 0.98 if t <= at(10, 31, 5) else 0.96 if t <= at(10, 32, 5) else 0.90

    world = World(full_day(drive_up(), ask=ask, bid=bid))
    _f, pricing = one_fire(world)
    w0 = pricing["W0"]
    s0, s1 = w0.s0[45], w0.s1[45]
    assert s0.entry_ask == pytest.approx(1.00) and s0.exit_bid == pytest.approx(0.98)
    assert s0.pnl_usd == pytest.approx((0.98 - 1.00) * 100 - 0.12)
    assert s1.entry_ask == pytest.approx(1.01), "the judge did not buy one snapshot later"
    assert s1.exit_bid == pytest.approx(0.96), "the judge did not sell one snapshot later"
    assert s1.fill_at == at(9, 47, 5) and s1.exit_at == at(10, 32, 5)
    assert s1.pnl_usd == pytest.approx((0.96 - 1.01) * 100 - 0.12)
    assert s1.pnl_usd < s0.pnl_usd, "the judge arm was not worse than the base arm"
    # and the one-snapshot delay is the same for the candidate arm
    w10 = pricing["W10"]
    assert w10.s1[45].fill_at > w10.s0[45].fill_at and w10.s1[45].exit_at > w10.s0[45].exit_at


def test_the_judge_bought_a_contract_the_delayed_entry_snapshot_did_not_quote():
    """No quote of the contract one snapshot after the decision: unpriced, never the S0 quote."""
    gone = at(9, 47, 5)
    snaps = [dataclasses.replace(s, occs=(PUT,)) if s.ingest == gone else s
             for s in full_day(drive_up(), ask=1.02, bid=1.00)]
    world = World(snaps)
    _f, pricing = one_fire(world)
    assert pricing["W0"].s0[45].priced, "the S0 buy is the quote held at the fire"
    s1 = pricing["W0"].s1[45]
    assert s1.priced is False and s1.pnl_usd is None, "S1 fell back to the S0 quote"
    assert "delayed entry snapshot" in (s1.reason or "")
    cell = ea.paired_cell(all_records(world), "W0", 45, "S1")
    assert cell.rows == ()


def test_the_judge_sold_a_contract_the_delayed_exit_snapshot_did_not_quote():
    gone = at(10, 32, 5)
    snaps = [dataclasses.replace(s, occs=(PUT,)) if s.ingest == gone else s
             for s in full_day(drive_up(), ask=1.02, bid=1.00)]
    _f, pricing = one_fire(World(snaps))
    assert pricing["W0"].s0[45].priced
    s1 = pricing["W0"].s1[45]
    assert s1.priced is False and s1.pnl_usd is None
    assert "delayed exit snapshot" in (s1.reason or "")


def test_a_delayed_entry_across_a_recording_hole_was_bought_at_the_first_quote_after_it():
    """The fire's next snapshot is 13 minutes on. That is the hole, not one snapshot of delay.

    The contract is quoted on both sides of the hole, so without the hop check S1 would buy the
    09:59:05 ask and the pessimistic arm would be priced off a quote the market no longer made.
    """
    snaps = [s for s in full_day(drive_up(), ask=1.02, bid=1.00)
             if not (at(9, 46, 30) < s.ingest < at(9, 59, 0))]
    world = World(snaps)
    hop = world.timeline.step(f"webull_chain@{at(9, 46, 5).isoformat()}")
    assert hop is None, "the timeline stepped across a recording hole"
    _f, pricing = one_fire(world)
    assert pricing["W0"].s0[45].priced, "the S0 entry is the fire's own held snapshot"
    s1 = pricing["W0"].s1[45]
    assert s1.priced is False and s1.pnl_usd is None
    assert "recording-gap-free" in (s1.reason or "")


def test_a_delayed_exit_across_a_recording_hole_was_sold_at_the_first_quote_after_it():
    snaps = [s for s in full_day(drive_up(), ask=1.02, bid=1.00)
             if not (at(10, 31, 30) < s.ingest < at(10, 45, 0))]
    world = World(snaps)
    exit_key = f"webull_chain@{at(10, 31, 5).isoformat()}"
    assert world.timeline.step(exit_key) is None
    _f, pricing = one_fire(world)
    assert pricing["W0"].s0[45].priced
    s1 = pricing["W0"].s1[45]
    assert s1.priced is False and "recording-gap-free" in (s1.reason or "")


def test_a_step_inside_an_unbroken_recording_was_refused():
    """The hole check must not refuse the ordinary minute-by-minute case."""
    world = World(full_day(drive_up()))
    key = f"webull_chain@{at(9, 46, 5).isoformat()}"
    nxt = world.timeline.step(key)
    assert nxt is not None and nxt.ingest_ts == at(9, 47, 5)
    two = world.timeline.step(key, 2)
    assert two is not None and two.ingest_ts == at(9, 48, 5)
    assert world.timeline.step("no-such-key") is None
    assert world.timeline.step(f"webull_chain@{at(15, 59, 5).isoformat()}") is None, "no next one"


def test_the_hand_computed_book_prices_to_the_cent():
    _f, pricing = one_fire(drop_world())
    assert pricing["W0"].s0[45].pnl_usd == pytest.approx(-14.12)
    assert pricing["W10"].s0[45].pnl_usd == pytest.approx(-2.12)
    cell = ea.paired_cell(all_records(drop_world()), "W10", 45, "S0")
    assert [r.diff_usd for r in cell.rows] == [pytest.approx(12.0)]
    # at S1 the price had already fallen one snapshot after the fire, so waiting gains nothing
    cell1 = ea.paired_cell(all_records(drop_world()), "W10", 45, "S1")
    assert [r.diff_usd for r in cell1.rows] == [pytest.approx(0.0)]


def test_a_recorded_zero_bid_was_dropped_as_if_it_were_missing():
    world = World(full_day(drive_up(), ask=1.02, bid=lambda t: 0.0 if t >= at(10, 31, 0) else 1.00))
    _f, pricing = one_fire(world)
    p = pricing["W0"].s0[45]
    assert p.priced and p.exit_bid == 0.0 and p.pnl_usd == pytest.approx(-1.02 * 100 - 0.12)
    missing = World(full_day(drive_up(), ask=1.02, bid=lambda t: None if t >= at(10, 31, 0) else 1.00))
    assert one_fire(missing)[1]["W0"].s0[45].priced is False


def test_s1_pricing_needed_a_timeline_and_got_none():
    _f, pricing = one_fire(drop_world())
    with pytest.raises(ValueError, match="timeline"):
        ea.price_decision(pricing["W0"].decision, drop_world().series, 45, delay_snapshots=1)


# ------------------------------------------------------------ the sessions
def test_a_session_the_machine_slept_through_counted_as_a_session_with_no_fire():
    """Friday 2 Oct: the lid was closed from 09:25 and a handful of snapshots arrived at night."""
    asleep = World([s for s in full_day(OPEN_PX) if s.ingest.minute % 5 == 0][:70])
    c = ea.session_continuity(asleep.timeline, DAY)
    assert c is not None and not c.ok and c.fraction < 0.3
    awake = ea.session_continuity(World(full_day(OPEN_PX)).timeline, DAY)
    assert awake.ok and awake.recorded_minutes == awake.expected_minutes == 389
    assert ea.session_continuity(awake and World(full_day(OPEN_PX)).timeline, dt.date(2026, 9, 26)) is None


def test_the_continuity_floor_was_ninety_percent_of_the_minutes():
    snaps = full_day(OPEN_PX)
    keep = int(len(snaps) * 0.91)
    assert ea.session_continuity(World(snaps[:keep] + snaps[-5:]).timeline, DAY).ok
    drop = int(len(snaps) * 0.85)
    assert not ea.session_continuity(World(snaps[:drop]).timeline, DAY).ok


def test_a_session_on_a_half_day_was_measured_against_a_full_days_minutes():
    half = dt.date(2026, 11, 27)       # the day after Thanksgiving closes at 13:00
    snaps = minutes((9, 30), (12, 59), OPEN_PX, day=half)
    c = ea.session_continuity(World(snaps).timeline, half)
    assert c.expected_minutes == 209 and c.ok


# ---------------------------------------------------------------- the open
def _bar(kind: str, minute: str, **kw) -> dict:
    base = {"symbol": "TSLA", "interval": "1m", "source": "webull", "kind": kind,
            "bar_ts": f"2026-09-29T{minute}:00-04:00", "content_hash": "h1"}
    base.update(kw)
    return base


def test_a_session_with_no_bars_record_was_given_an_estimated_open():
    assert ea.official_open_from_bars([], DAY).price is None
    # the 09:31 bar is not the open, and neither is the earliest bar available
    only_0931 = [_bar("version", "09:31", o=361.0, first_seen="x"),
                 _bar("final", "09:31", final_at="2026-09-29T09:32:00-04:00")]
    assert ea.official_open_from_bars(only_0931, DAY).price is None
    # a 09:30 version that was never served as final is held, not an open
    held = [_bar("version", "09:30", o=360.0)]
    assert ea.official_open_from_bars(held, DAY).price is None
    final = [*held, _bar("final", "09:30", final_at="2026-09-29T09:31:10-04:00")]
    got = ea.official_open_from_bars(final, DAY)
    assert got.price == 360.0 and got.source == ea.OPEN_FROM_BARS
    # another source's bars and another symbol's are not this book
    other = [{**r, "source": "stockanalysis"} for r in final]
    assert ea.official_open_from_bars(other, DAY).price is None
    assert ea.official_open_from_bars([{**r, "symbol": "SPY"} for r in final], DAY).price is None


def test_two_final_opens_for_one_day_were_not_both_used():
    first = [_bar("version", "09:30", o=360.0, content_hash="a"),
             _bar("final", "09:30", content_hash="a", final_at="2026-09-29T09:31:10-04:00"),
             _bar("version", "09:30", o=360.5, content_hash="b"),
             _bar("final", "09:30", content_hash="b", final_at="2026-09-29T09:40:00-04:00")]
    got = ea.official_open_from_bars(first, DAY)
    assert got.price == 360.0, "the earliest-finalised open is the open"
    assert "disagree" in got.note


def test_the_official_open_was_taken_from_a_decision_rationale_and_selected_the_sample():
    """The module reads no ledger and no rationale: the only open is the bars book's."""
    code = ast.parse(MODULE.read_text())
    for node in ast.walk(code):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Module)) and node.body \
                and isinstance(node.body[0], ast.Expr) and isinstance(
                    getattr(node.body[0], "value", None), ast.Constant):
            node.body = node.body[1:] or [ast.Pass()]
    src = ast.unparse(code).lower()
    assert "rationale" not in src and "sqlite" not in src
    # and a decision-shaped record is not a bar
    decision = [{"kind": "decision", "action": "buy",
                 "rationale": "-1.58% from the 368.75 open clears +/-0.30%"}]
    assert ea.official_open_from_bars(decision, DAY).price is None


# -------------------------------------------------------- foreign sources
def test_a_snapshot_of_another_source_was_merged_into_the_entry_arms_chain():
    """A record of any other tier or venue is counted and left out of the pairs, never averaged in.

    The webull_chain-only rule is enforced at the snapshot (the replay script's tests) and again
    here, on the records the statistics read: a file that somehow held a Nasdaq-chain or a
    simulator record must not move a paired mean.
    """
    clean = pair_records([10.0, 10.0, 10.0, 10.0])
    d = dt.date(2026, 9, 5)
    foreign = [rec(d, "W0", 45, fire="14:00:00", s0=-10.0, s1=-10.0, source="nasdaq_chain"),
               rec(d, "W10", 45, fire="14:00:00", s0=500.0, s1=500.0, source="nasdaq_chain")]
    cell = ea.paired_cell([*clean, *foreign], "W10", 45, "S1")
    assert len(cell.rows) == 4 and cell.excluded["foreign_source"] == 1
    assert [r.diff_usd for r in cell.rows] == [10.0] * 4, "a foreign record moved the pairs"
    s = ea.summarise_cell(cell, **FAST)
    assert s["mean_usd"] == pytest.approx(10.0)
    # a foreign arm record cannot borrow a clean control either
    lone = [rec(d, "W0", 45, fire="14:00:00", s0=-10.0, s1=-10.0),
            rec(d, "W10", 45, fire="14:00:00", s0=500.0, s1=500.0, source="simulator")]
    cell2 = ea.paired_cell(lone, "W10", 45, "S1")
    assert cell2.rows == () and cell2.excluded["foreign_source"] == 1
    # a clean arm record cannot borrow a foreign control either: that control is not a control
    other = [rec(d, "W0", 45, fire="14:00:00", s0=-10.0, s1=-10.0, source="nasdaq_chain"),
             rec(d, "W10", 45, fire="14:00:00", s0=-4.0, s1=-4.0)]
    cell4 = ea.paired_cell(other, "W10", 45, "S1")
    assert cell4.rows == () and cell4.excluded["control_no_trade"] == 1
    # and a record that names no source at all is not evidence of webull_chain
    nameless = rec(d, "W10", 45, fire="14:00:00", s0=500.0, s1=500.0)
    del nameless["source"]
    cell3 = ea.paired_cell([lone[0], nameless], "W10", 45, "S1")
    assert cell3.rows == () and cell3.excluded["foreign_source"] == 1


# ------------------------------------------------------------- the registry
def test_the_arm_set_changed_after_the_first_run_without_a_new_trial(monkeypatch):
    base = ea.registry_hash(CFG)
    assert base == ea.registry_hash(dict(CFG)), "the hash must be a function of the protocol only"
    changed = tuple(dataclasses.replace(a, delay_min=12) if a.name == "W10" else a for a in ea.ARMS)
    monkeypatch.setattr(ea, "ARMS", changed)
    assert ea.registry_hash(CFG) != base, "a changed delay must be a new registry"
    monkeypatch.undo()
    monkeypatch.setattr(ea, "HOLDS_MIN", (45, 90))
    assert ea.registry_hash(CFG) != base, "a changed hold must be a new registry"
    monkeypatch.undo()
    assert ea.registry_hash(dict(CFG, opening_drive_move_threshold=0.004)) != base
    assert ea.registry_hash(dict(CFG, drive_refire_min_gap_min=60.0)) != base
    monkeypatch.setattr(ea, "PRIMARY", ea.Cell("W15", 60))
    assert ea.registry_hash(CFG) != base, "a different primary cell is a different trial"


def test_the_protocol_names_the_frozen_arms():
    assert [a.name for a in ea.ARMS] == ["W0", "W10", "W15", "W10s"]
    assert [a.delay_min for a in ea.ARMS] == [0, 10, 15, 10]
    assert ea.HOLDS_MIN == (45, 60) and ea.Cell("W10", 45) == ea.PRIMARY
    assert [c.label for c in ea.CELLS] == ["W10-W0 @45m", "W15-W0 @45m", "W10-W0 @60m", "W15-W0 @60m"]
    w10s = next(a for a in ea.ARMS if a.name == "W10s")
    assert w10s.same_contract and not w10s.persistence and w10s.role == "diagnostic"


# ------------------------------------------------ the selection rule is part of the registry
SELECTION_KEYS = (
    "single_leg_delta_min", "single_leg_delta_max", "max_dte",        # the delta band, the tenor cap
    "min_premium", "max_spread_fraction", "min_open_interest",        # the liquidity gate
    "capital", "max_position_fraction", "max_cost_per_contract",      # the budget rule
    "opening_drive_budget_share", "theta_budget", "max_hold_hours",   # budget share, decay ceiling
    "entry_decay_horizon_hours",                  # the horizon the ceiling is priced against
    "target_friction_multiple", "quick_profit_enabled", "quick_profit_dollars",  # the cost line
)


@pytest.mark.parametrize("key", SELECTION_KEYS)
def test_a_changed_selection_rule_pooled_with_the_old_registry(key):
    """The registry hashed the trigger, the arms, the fees and the floors, but not the numbers that
    decide WHICH CONTRACT the control buys. Moving the delta band, the tenor cap, the liquidity gate
    or the budget changes every W0, W10 and W15 pick while the hash stayed put, so the new output
    pooled with the old and the paired difference compared two different strategies. One parameter
    at a time: each must move the hash."""
    base = ea.registry_hash(CFG)
    value = CFG.get(key)
    moved = (value if value is not None else 1.0) * 1.5 + 1
    assert ea.registry_hash(dict(CFG, **{key: moved})) != base, (
        f"{key} decides which contract is bought and is not in the registry hash")
    assert key in ea.protocol(CFG)["selection"]["config"], f"{key} is not named in the protocol"


def test_a_changed_selection_constant_pooled_with_the_old_registry(monkeypatch):
    """The module-level numbers the pick reads (the expiry floor, the session length behind the decay
    ceiling, the decay the exit ladder assumes, the budget the control is held to) are selection rule
    too: a code change to one is a new registry."""
    from tbot.compute import contract_selection as cs
    base = ea.registry_hash(CFG)
    monkeypatch.setattr(cs, "MIN_DTE", cs.MIN_DTE + 1)
    assert ea.registry_hash(CFG) != base, "the expiry floor moved and the hash did not"
    monkeypatch.undo()
    monkeypatch.setattr(cs, "SESSION_HOURS", cs.SESSION_HOURS + 1.0)
    assert ea.registry_hash(CFG) != base, "the session length behind the decay ceiling moved"
    monkeypatch.undo()
    real = ea.ExitRules
    monkeypatch.setattr(ea, "ExitRules", lambda: dataclasses.replace(real(), assumed_daily_decay=2.0))
    assert ea.registry_hash(CFG) != base, "the decay the ladder assumes moved and the hash did not"
    monkeypatch.undo()
    monkeypatch.setattr(ea, "ExitRules",
                        lambda: dataclasses.replace(real(), theta_budget=0.5, max_hold_hours=3.0))
    assert ea.registry_hash(dict(CFG)) != base, "the ladder's own defaults for the decay ceiling moved"
    monkeypatch.undo()
    monkeypatch.setattr(ca, "CONTROL_BUDGET_USD", ca.CONTROL_BUDGET_USD + 1.0)
    assert ea.registry_hash(CFG) != base
    monkeypatch.undo()
    assert ea.registry_hash(CFG) == base, "the hash is not a function of the protocol alone"


def test_a_selection_key_the_drive_reads_was_left_out_of_the_registry():
    """Every configuration key ``select_contract``, the budget rule and the liquidity gate read must be
    named in the protocol. A parameter added to the drive later fails here instead of silently
    pooling output made under a different pick."""
    import inspect
    import textwrap

    from tbot.compute import contract_selection as cs
    from tbot.risk import rules

    def keys_read(fn, module) -> set[str]:
        def resolve(node) -> str:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            assert isinstance(node, ast.Name), ast.dump(node)
            value = getattr(module, node.id)
            assert isinstance(value, str), node.id
            return value
        found: set[str] = set()
        for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(fn)))):
            if (isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name)
                    and n.value.id == "config"):
                found.add(resolve(n.slice))
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "get" and isinstance(n.func.value, ast.Name)
                  and n.func.value.id == "config" and n.args):
                found.add(resolve(n.args[0]))
        return found

    # `DriveFilter.build` is where the selection's constants are read since the stage tests
    # became named pure functions (13 Oct 2026); `select_contract` stays in the scan so a key
    # read there again is still caught.
    read = (keys_read(cs.select_contract, cs) | keys_read(cs.DriveFilter.build, cs)
            | keys_read(cs.lab_budget, cs)
            | keys_read(cs._budget_share, cs) | keys_read(rules.passes_liquidity, rules))
    assert {"single_leg_delta_min", "single_leg_delta_max", "max_dte", "min_premium"} <= read, (
        "the key scan found nothing: it no longer reads the drive")
    named = set(ea.protocol(CFG)["selection"]["config"])
    assert read <= named, f"read by the pick, absent from the registry: {sorted(read - named)}"


def test_an_absent_selection_key_was_recorded_as_a_value_instead_of_unknown():
    """Unknown is not zero: a config without a key records ``None`` for it, and the protocol does not
    raise (the drive would raise on it, which is the drive's business and not the registry's)."""
    bare = ea.protocol({})["selection"]["config"]
    assert bare["single_leg_delta_min"] is None and bare["min_open_interest"] is None
    assert ea.registry_hash({}) != ea.registry_hash(CFG)
    assert bare["max_dte"] == 45, "a key the drive reads with a default is recorded at that default"


def test_the_rich_surface_filter_is_stated_as_not_replayed():
    """``select_contract`` takes the volatility surface (``vols``) and skips a RICH expiry; the shadow
    passes none. The registry says so in words, so a future change that starts replaying it has to
    change that line (a new registry) and cannot pool with output made without it."""
    assert ea.protocol(CFG)["selection"]["rich_surface_filter"] == "not replayed"


# ------------------------------------------------------------- the floors
def test_the_floors_were_retyped_instead_of_imported():
    assert ea.FLOOR_WINDOWS == MIN_INDEPENDENT and ea.FLOOR_SESSIONS == MIN_TRADING_DAYS
    tree = ast.parse(MODULE.read_text())
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
    assert {"MIN_INDEPENDENT", "MIN_TRADING_DAYS"} <= imported
    assigns = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name)}
    for name in ("FLOOR_WINDOWS", "FLOOR_SESSIONS"):
        assert isinstance(assigns[name], ast.Name), f"{name} is a literal, not an import"


def test_the_entry_arms_report_published_a_statistic_below_thirty_windows():
    """29 independent windows print no mean, no interval, no sign-share, no confidence."""
    below = ea.summarise_cell(ea.paired_cell(pair_records([5.0] * 29), "W10", 45, "S1"))
    assert below["windows"] == 29 and below["insufficient"]
    assert below["mean_usd"] is None and below["interval_usd"] is None
    assert below["shadow_confidence"] is None and below["halves_usd"] is None
    assert below["positive_session_share"] is None and below["session_signs"] is None
    at_floor = ea.summarise_cell(ea.paired_cell(pair_records([5.0] * 30), "W10", 45, "S1"))
    assert not at_floor["insufficient"] and at_floor["mean_usd"] == pytest.approx(5.0)
    assert at_floor["shadow_confidence"] is not None
    # the same count reached with overlapping pairs (58 of them) is still 29 windows
    padded = ea.summarise_cell(ea.paired_cell(
        overlapping_records([[5.0, 5.0]] * 29), "W10", 45, "S1"))
    assert padded["pairs"] == 58 and padded["windows"] == 29 and padded["insufficient"]
    assert padded["mean_usd"] is None and padded["shadow_confidence"] is None


def test_thirty_windows_in_ten_sessions_was_called_enough():
    s = ea.summarise_cell(ea.paired_cell(pair_records([5.0] * 30, fires_per_day=3), "W10", 45, "S1"))
    assert s["windows"] == 30 and s["sessions"] == 10 and s["insufficient"]
    assert s["mean_usd"] is None


# ----------------------------------------------------------------- the stats
def test_the_bootstrap_interval_was_not_a_ninety_five_percent_interval():
    """Three sessions at 0, 1, 2: the 2.5th percentile of the resampled means is 0, the 5th is 1/3."""
    lo, hi = ea.session_bootstrap({"a": [0.0], "b": [1.0], "c": [2.0]})
    assert lo == pytest.approx(0.0) and hi == pytest.approx(2.0)
    lo2, hi2 = ea.session_bootstrap({"a": [0.0], "b": [1.0], "c": [2.0]}, level=0.90)
    assert lo2 == pytest.approx(1 / 3) and hi2 == pytest.approx(5 / 3)


def test_the_bootstrap_resampled_pairs_instead_of_sessions():
    """Two fires in one session share one market: the session is the unit that is resampled."""
    lo, hi = ea.session_bootstrap({"a": [0.0, 0.0, 0.0, 0.0], "b": [10.0]})
    assert lo == 0.0 and hi == 10.0, "pooled over pairs the interval would be far narrower"
    assert ea.session_bootstrap({"a": [1.0, 2.0]}) == (1.5, 1.5)


def test_the_summary_interval_was_bootstrapped_over_windows_instead_of_sessions():
    """``session_bootstrap`` is right on its own (tested above), so the mistake that survived was one
    level up: ``summarise_cell`` handing it one singleton per window. Three fires in one session
    share one market; every session here pays the same on all three, so resampling whole sessions
    gives an interval about 1.7 times as wide as resampling the 45 windows as if independent."""
    session_means = [12.0, -4.0, 9.0, -7.0, 15.0, -2.0, 6.0, -9.0, 11.0, -5.0, 8.0, -6.0, 13.0,
                     -3.0, 10.0]
    diffs = [m for m in session_means for _ in range(3)]
    s = ea.summarise_cell(ea.paired_cell(pair_records(diffs, fires_per_day=3), "W10", 45, "S1"))
    assert s["windows"] == 45 and s["sessions"] == 15 and not s["insufficient"]
    clustered = ea.session_bootstrap({f"d{i:02d}": [m] * 3 for i, m in enumerate(session_means)})
    per_window = ea.session_bootstrap({f"w{i:02d}": [d] for i, d in enumerate(diffs)})
    assert (clustered[1] - clustered[0]) > 1.4 * (per_window[1] - per_window[0]), (
        "the fixture no longer separates the two ways of resampling")
    assert s["interval_usd"] == pytest.approx(list(clustered)), (
        "the summary's interval was not drawn by resampling whole sessions")


def test_the_same_book_printed_two_different_intervals():
    cell = ea.paired_cell(pair_records([(i * 37 % 101) / 7.0 - 4.0 for i in range(30)]),
                          "W10", 45, "S1")
    assert ea.summarise_cell(cell)["interval_usd"] == ea.summarise_cell(cell)["interval_usd"]


def _sufficient(diffs, **kw):
    cell = ea.paired_cell(pair_records(diffs, **kw), "W10", 45, "S1")
    return ea.summarise_cell(cell)


def test_the_promotion_rule_was_satisfied_by_one_good_half():
    """Mean, lower bound and sign share all pass; the second half's mean is below zero."""
    diffs = [20.0] * 15 + [1.0] * 14 + [-20.0]
    s1 = _sufficient(diffs)
    assert s1["mean_usd"] > ea.PROMOTION_MEAN_USD and s1["interval_usd"][0] > 0
    assert s1["positive_session_share"] >= ea.PROMOTION_SIGN_SHARE and s1["halves_usd"][1] < 0
    status, why = ea.promotion_check(s1, _sufficient(diffs))
    assert status == "no edge shown" and "half" in why


def test_the_promotion_rule_was_satisfied_without_a_lower_bound_above_zero():
    s1 = _sufficient([4.0, 6.0] * 15)
    assert ea.promotion_check(s1, _sufficient([4.0, 6.0] * 15))[0] == "rule satisfied"
    weak = {**s1, "interval_usd": [-0.1, s1["interval_usd"][1]]}
    status, why = ea.promotion_check(weak, s1)
    assert status == "no edge shown" and "lower bound" in why


def test_the_promotion_rule_was_satisfied_below_three_dollars_or_on_too_few_sessions():
    s = _sufficient([2.0, 2.5] * 15)
    assert s["interval_usd"][0] > 0
    assert ea.promotion_check(s, s)[0] == "no edge shown", "the mean is under +$3"
    mixed = _sufficient([8.0] * 21 + [-1.0] * 9)       # 70% of sessions positive
    assert mixed["positive_session_share"] == pytest.approx(0.7)
    assert mixed["interval_usd"][0] > 0 and mixed["mean_usd"] >= 3
    assert ea.promotion_check(mixed, mixed)[0] == "no edge shown"


def _fake_cell(mean=6.0, lo=1.0, share=0.9, halves=(5.0, 7.0), *, windows=40, sessions=20):
    """The fields promotion_check reads, by hand, so S0 and S1 can differ in every one."""
    return {"insufficient": False, "windows": windows, "sessions": sessions,
            "floor_windows": 30, "floor_sessions": 15, "mean_usd": mean,
            "interval_usd": [lo, mean + 5.0], "positive_session_share": share,
            "halves_usd": list(halves)}


STRONG = {"mean": 9.0, "lo": 4.0, "share": 1.0, "halves": (9.0, 9.0)}
"""A cell that passes every part of the rule, for the side that must not decide."""


def test_the_promotion_rule_was_judged_on_s0_alone():
    """The judge is S1. Every field the rule reads on the judge comes from the S1 cell.

    In each case below S0 is excellent on the field being tested and S1 fails it, so a rule
    that read the S0 cell there would say "rule satisfied". The S0 cell contributes one thing
    only: its mean must be above zero.
    """
    ok = _fake_cell()
    # S0 poor on every field except a positive mean: only that mean is read from it
    weak_s0 = _fake_cell(mean=0.4, lo=-30.0, share=0.0, halves=(-9.0, 9.0))
    assert ea.promotion_check(ok, weak_s0)[0] == "rule satisfied"
    cases = [
        (_fake_cell(mean=2.0), "S1 paired mean"),
        (_fake_cell(lo=-0.1), "lower bound"),
        (_fake_cell(share=0.5), "sessions are positive"),
        (_fake_cell(halves=(6.0, -1.0)), "half"),
    ]
    for weak_s1, word in cases:
        status, why = ea.promotion_check(weak_s1, _fake_cell(**STRONG))
        assert status == "no edge shown" and word in why, (word, status, why)
    # and the other way round: a failing S0 mean stops an S1 that passes
    bad = _fake_cell(mean=-9.0, lo=-12.0, share=0.0, halves=(-9.0, -9.0))
    status, why = ea.promotion_check(ok, bad)
    assert status == "no edge shown" and "S0 paired mean" in why
    # sample sizes: each side's own count is the one reported
    thin_s1 = {**ok, "insufficient": True, "windows": 7, "sessions": 3}
    status, why = ea.promotion_check(thin_s1, _fake_cell(**STRONG))
    assert status == "INSUFFICIENT" and "7 independent" in why and "3 session" in why
    thin_s0 = {**ok, "insufficient": True, "windows": 5, "sessions": 2}
    status, why = ea.promotion_check(_fake_cell(**STRONG), thin_s0)
    assert status == "INSUFFICIENT" and "S0 pricing has 5 window" in why


def _verdict_summary(s1, s0, *, calibration="ok", non_bars=0):
    return {"primary": {"S1": s1, "S0": s0}, "calibration": {"status": calibration, "reason": "r"},
            "non_bars_open_sessions": non_bars}


def test_the_verdict_was_read_from_the_s0_cell_instead_of_the_judge():
    """verdict() hands the rule (S1, S0) in that order; swapping them judges the wrong pricing."""
    status, why = ea.verdict(_verdict_summary(_fake_cell(**STRONG), _fake_cell(mean=-1.0)))
    assert status == "no edge shown" and "S0 paired mean" in why, (status, why)
    status, why = ea.verdict(_verdict_summary(_fake_cell(mean=1.0), _fake_cell(**STRONG)))
    assert status == "no edge shown" and "S1 paired mean" in why, (status, why)
    status, _ = ea.verdict(_verdict_summary(_fake_cell(**STRONG), _fake_cell(**STRONG)))
    assert status == "rule satisfied"
    thin = {**_fake_cell(), "insufficient": True, "windows": 4, "sessions": 2}
    status, why = ea.verdict(_verdict_summary(thin, _fake_cell(**STRONG)))
    assert status == "INSUFFICIENT" and "4 independent" in why


def test_the_summary_s1_cells_were_built_from_the_s0_records():
    """Every cell of the summary reads its own pricing: S1 from the s1 result, S0 from the s0.

    The four judged cells get different S0 and S1 differences, so a cell built from the other
    pricing, or the primary slot filled from the wrong one, cannot print the right number.
    """
    plan = {("W10", 45): (8.0, -3.0), ("W15", 45): (7.0, -3.0),
            ("W10", 60): (6.0, -5.0), ("W15", 60): (9.0, -11.0)}

    def build(diffs_and_shifts):
        recs = []
        for (arm, hold), (d, shift) in diffs_and_shifts.items():
            recs += pair_records([d] * 30, arm=arm, hold=hold, s1_shift=shift)
        sessions = {r["market_date"]: {"status": ea.STATUS_COMPUTED,
                                       "open_source": ea.OPEN_FROM_BARS} for r in recs}
        return ea.build_summary(recs, calibration={"status": "ok", "reason": "r"},
                                sessions=sessions, fires=[], tables=[])

    summary = build(plan)
    for (arm, hold), (d, shift) in plan.items():
        assert summary["cells"][f"{arm}|{hold}|S0"]["mean_usd"] == pytest.approx(d), (arm, hold)
        assert summary["cells"][f"{arm}|{hold}|S1"]["mean_usd"] == pytest.approx(d + shift), (
            arm, hold)
    assert summary["primary"]["S1"]["mean_usd"] == pytest.approx(5.0), "the judge slot is S1"
    assert summary["primary"]["S0"]["mean_usd"] == pytest.approx(8.0)
    assert summary["primary"]["S1"]["pricing"] == "S1"
    assert summary["primary"]["S0"]["pricing"] == "S0"
    assert summary["verdict"]["status"] == "rule satisfied", summary["verdict"]
    # S1 under +$3 while S0 is far over it: the verdict follows S1 and names it
    low = build({k: (d, -d + 1.0) for k, (d, _s) in plan.items()})
    assert low["verdict"]["status"] == "no edge shown"
    assert "S1 paired mean" in low["verdict"]["reason"]
    # S0 negative while S1 is over +$3: stopped by the S0 check and named as S0
    flipped = build({k: (-2.0, d + 2.0) for k, (d, _s) in plan.items()})
    assert flipped["verdict"]["status"] == "no edge shown"
    assert "S0 paired mean" in flipped["verdict"]["reason"]


def test_a_pairing_read_the_other_pricing_than_the_one_it_was_asked_for():
    recs = pair_records([4.0] * 3, s1_shift=-1.5)
    assert [r.diff_usd for r in ea.paired_cell(recs, "W10", 45, "S0").rows] == [4.0] * 3
    assert [r.diff_usd for r in ea.paired_cell(recs, "W10", 45, "S1").rows] == [2.5] * 3
    with pytest.raises(ValueError, match="pricing"):
        ea.paired_cell(recs, "W10", 45, "S2")


def test_the_shadow_confidence_was_the_money_confidence_banner():
    s = _sufficient([5.0, 3.0, 7.0] * 10)
    assert 0.0 <= s["shadow_confidence"] <= 1.0
    assert s["label_shadow"].startswith("SHADOW") and "not money confidence" in s["label_shadow"]


# ---------------------------------------------------------- the calibration
def _pair(day, limit, *, symbol=CALL, book="same", pick_symbol=CALL, pick="same"):
    """A real entry at ``limit``; ``book`` is the recorded ask of the real contract, ``pick`` the
    ask of the contract the replayed control would have bought. Both default to the limit."""
    book = limit if book == "same" else book
    pick = limit if pick == "same" else pick
    return ea.CalibrationPair(day, symbol, limit, book, pick_symbol, pick)


OCT1 = dt.date(2026, 10, 1)


def test_the_replayed_control_missed_the_real_fill_by_more_than_the_calibration_band():
    """The replayed control's ask against the real order's limit: a mean, in absolute dollars."""
    day = OCT1
    assert ea.calibration_check([_pair(day, 1.02), _pair(day, 1.03)])["status"] == "ok"
    miss = ea.calibration_check([_pair(day, 1.10, pick=1.02), _pair(day, 1.10, pick=1.02)])
    assert miss["status"] == "failed" and miss["mean_abs_gap_usd"] == pytest.approx(0.08)
    # the band is a mean, not a worst case: gaps of 0.00 and 0.04 average exactly the band
    mixed = ea.calibration_check([_pair(day, 1.02, pick=1.02), _pair(day, 1.00, pick=1.04)])
    assert mixed["status"] == "ok" and mixed["mean_abs_gap_usd"] == pytest.approx(0.02)
    # gaps of opposite sign must not cancel
    cancel = ea.calibration_check([_pair(day, 0.90, pick=1.02), _pair(day, 1.14, pick=1.02)])
    assert cancel["status"] == "failed" and cancel["mean_abs_gap_usd"] == pytest.approx(0.12)
    # just over the band fails, on the band passes
    assert ea.calibration_check([_pair(day, 1.00, pick=1.03)])["status"] == "failed"
    assert ea.calibration_check([_pair(day, 1.00, pick=1.02)])["status"] == "ok"
    # the band is the module's, and a stricter one is honoured
    assert ea.CALIBRATION_BAND_USD == 0.02
    assert ea.calibration_check([_pair(day, 1.00, pick=1.02)], band=0.01)["status"] == "failed"
    # a contract the book did not quote, or a control that bought nothing, is a failure to
    # reproduce and not a gap of zero
    assert ea.calibration_check([_pair(day, 1.02, book=None)])["status"] == "failed"
    nothing = ea.calibration_check([_pair(day, 1.02, pick_symbol=None, pick=None)])
    assert nothing["status"] == "failed" and "bought nothing" in nothing["reason"]
    # the book reproducing the price of the real contract is checked too
    off_book = ea.calibration_check([_pair(day, 1.02, book=1.10)])
    assert off_book["status"] == "failed" and off_book["book_mean_abs_gap_usd"] == pytest.approx(0.08)


def test_the_calibration_compared_the_real_contracts_ask_instead_of_the_replayed_controls():
    """The control is what is paired, so the control's ask is what must reproduce the order.

    On the live book the control picked the drive's contract in 1 of 8 cases. The recorded ask
    of the contract the drive bought matched its limit in all 8, and calibration read ``ok``.
    """
    day = OCT1
    far = _pair(day, 0.89, pick_symbol=CALL2, pick=1.50)      # the 29 Sep 09:46 case
    got = ea.calibration_check([far, _pair(day, 1.02)])
    assert got["status"] == "failed", got
    assert got["mean_abs_gap_usd"] == pytest.approx((0.61 + 0.0) / 2)
    assert got["book_mean_abs_gap_usd"] == pytest.approx(0.0), "the real contract's ask was fine"
    assert got["selection_matched"] == 1 and got["n"] == 2
    assert "different contract" in got["reason"]
    # fed through the summary, a failed calibration withholds a passing verdict
    s = _satisfied_summary(got)
    assert s["verdict"]["status"] == "withheld" and "does not reproduce" in s["verdict"]["reason"]


def test_a_different_pick_at_the_same_price_was_called_a_failed_calibration():
    """Only the price of what the control buys is judged: another contract at the limit passes.

    The selection is reported (the RICH-expiry skip is not replayed), and a pick whose ask does
    not reproduce the limit is the case above.
    """
    got = ea.calibration_check([_pair(OCT1, 1.02, pick_symbol=CALL2), _pair(OCT1, 1.02)])
    assert got["status"] == "ok" and got["selection_matched"] == 1 and got["n"] == 2
    assert "same contract for 1 of 2" in got["reason"]


def test_a_real_entry_with_no_comparison_was_called_a_calibrated_replay():
    assert ea.calibration_check([])["status"] == "unverified"
    old = dt.date(2026, 9, 25)       # before the recorded Webull book began
    assert ea.calibration_check([_pair(old, 1.02, book=None)])["status"] == "unverified"
    assert ea.calibration_check([_pair(dt.date(2026, 10, 1), None)])["status"] == "unverified"
    # the first recorded day is in, the day before it is out
    first = ea.CALIBRATION_SINCE
    assert ea.calibration_check([_pair(first, 1.02)])["n"] == 1
    assert ea.calibration_check([_pair(first - dt.timedelta(days=1), 1.02)])["n"] == 0


def _satisfied_summary(calibration, *, sessions=None):
    recs = pair_records([5.0] * 30)
    days = {r["market_date"] for r in recs}
    sess = sessions or {d: {"status": ea.STATUS_COMPUTED, "open_source": ea.OPEN_FROM_BARS}
                        for d in days}
    return ea.build_summary(recs, calibration=calibration, sessions=sess, fires=[], tables=[])


def test_a_failed_calibration_still_gave_a_verdict():
    ok = _satisfied_summary({"status": "ok", "reason": "ok"})
    assert ok["verdict"]["status"] == "rule satisfied"
    failed = _satisfied_summary({"status": "failed", "reason": "the ask is $0.08 off"})
    assert failed["verdict"]["status"] == "withheld" and "0.08" in failed["verdict"]["reason"]
    unverified = _satisfied_summary({"status": "unverified", "reason": "no entries"})
    assert unverified["verdict"]["status"] == "rule satisfied"


def test_the_numbers_passed_on_an_open_the_bars_book_did_not_give():
    recs = pair_records([5.0] * 30)
    days = sorted({r["market_date"] for r in recs})
    sess = {d: {"status": ea.STATUS_COMPUTED, "open_source": ea.OPEN_FROM_BARS} for d in days}
    sess[days[3]]["open_source"] = ea.OPEN_FROM_FILE
    s = ea.build_summary(recs, calibration={"status": "ok", "reason": ""}, sessions=sess,
                         fires=[], tables=[])
    assert s["verdict"]["status"] == "withheld" and s["non_bars_open_sessions"] == 1
    # a failing sample is still "no edge shown": selection by a later print can only flatter
    bad = pair_records([-5.0] * 30)
    s2 = ea.build_summary(bad, calibration={"status": "ok", "reason": ""}, sessions=sess,
                          fires=[], tables=[])
    assert s2["verdict"]["status"] == "no edge shown"


def test_a_summary_below_the_floor_was_given_a_verdict():
    s = ea.build_summary(pair_records([5.0] * 10), calibration={"status": "ok", "reason": ""},
                         sessions={}, fires=[], tables=[])
    assert s["verdict"]["status"] == "INSUFFICIENT"
    assert s["promotion_applied"] is False


# ------------------------------------------------------------ the mechanism
def _iv_timeline() -> ea.Timeline:
    """Implied volatility falls fast through the first half hour and slowly after, fire or no fire."""
    out = []
    for k in range(0, 200):
        t = at(9, 30, 5) + dt.timedelta(minutes=k)
        iv = 0.60 - 0.001 * k if k < 60 else 0.54 - 0.0002 * (k - 60)
        out.append(ea.SnapMeta(f"k{k}", t - dt.timedelta(seconds=5), t, 100.0 + 0.01 * k,
                               atm_iv=iv))
    return ea.Timeline(out)


def test_the_iv_path_line_omitted_its_control_population():
    tl = _iv_timeline()
    fire_snap = tl.snaps[16]                       # 09:46:05
    path = ea.path_after(tl, fire_snap, "up")
    assert path[5]["iv_change_pts"] == pytest.approx(-0.5)
    assert path[60]["iv_change_pts"] == pytest.approx((0.54 - 0.0002 * 16 - (0.60 - 0.016)) * 100)
    assert path[5]["spot_change_signed"] == pytest.approx(0.05)
    down = ea.path_after(tl, fire_snap, "down")
    assert down[5]["spot_change_signed"] == pytest.approx(-0.05)
    table = ea.control_table(tl, CFG, day=DAY)
    fire = {"fire_ts": fire_snap.ingest_ts.isoformat(), "direction": "up",
            "path": {str(h): v for h, v in path.items()}}
    summary = ea.mechanism_summary([fire], [table])
    five = summary["5"]
    assert five["fire_n_iv"] == 1 and five["fire_iv_change_pts"] == pytest.approx(-0.5)
    assert five["control_n_iv"] > 10 and five["control_iv_change_pts"] == pytest.approx(-0.5), (
        "the same fall with no fire is a clock effect, and the control must show it")
    later = ea.mechanism_summary(
        [{**fire, "fire_ts": tl.snaps[100].ingest_ts.isoformat()}], [table])["5"]
    assert later["control_iv_change_pts"] == pytest.approx(-0.1), (
        "a fire at 11:10 must be matched with 11:00-11:30 minutes, not with the morning's")
    lines = "\n".join(ea.mechanism_lines(summary))
    assert lines.count("matched unconditional") >= 2 * len(ea.HORIZONS_MIN)
    assert f"(n={five['control_n_iv']})" in lines and "(n=1)" in lines


@pytest.mark.parametrize("stale_start", [5.0, 30.0, None])
def test_the_control_table_window_followed_a_config_key_instead_of_the_pinned_start(
        stale_start, monkeypatch):
    """``control_table`` builds the matched unconditional population for the mechanism lines, over the
    same clock window the trigger uses. It once read the live drive's start key (retired by
    DRIVE-EARLY) and fell back to 16.0 by accident, so no test noticed: a stale settings row with
    another start would have moved the control's window while the registry hash stood still. The
    window starts at DRIVE_START_MIN whatever the config says: 09:45:05 is out, 09:46:05 is in."""
    seen: list[dt.datetime] = []
    real = ea.path_after

    def spy(timeline, snap, direction, *a, **kw):
        seen.append(snap.ingest_ts)
        return real(timeline, snap, direction, *a, **kw)

    monkeypatch.setattr(ea, "path_after", spy)
    cfg = dict(CFG) if stale_start is None else dict(CFG, opening_drive_start_min=stale_start,
                                                     opening_drive_first_entry_min=stale_start)
    ea.control_table(_iv_timeline(), cfg, day=DAY)
    assert seen, "the control population is empty"
    assert min(seen) == at(9, 46, 5), "the control window did not start at the pinned 09:46"
    assert at(9, 45, 5) not in seen


def test_a_missing_later_snapshot_was_read_as_no_change():
    tl = _iv_timeline()
    last = tl.snaps[-1]
    path = ea.path_after(tl, last, "up")
    assert all(v["iv_change_pts"] is None and v["spot_change_signed"] is None
               for v in path.values()), "an unknown later reading is not a zero change"
    summary = ea.mechanism_summary([{"fire_ts": last.ingest_ts.isoformat(), "direction": "up",
                                     "path": {str(h): v for h, v in path.items()}}], [])
    assert summary["5"]["fire_n_iv"] == 0 and summary["5"]["fire_iv_change_pts"] is None


def test_the_atm_volatility_took_an_expiry_that_is_today_or_a_zero():
    """The nearest expiry AFTER today, the strike nearest the spot, the mean of what is there."""
    today, nxt, later = DAY, DAY + dt.timedelta(days=1), DAY + dt.timedelta(days=3)
    rows = [(today, 100.0, 0.90),                  # 0DTE: never the volatility read
            (nxt, 99.0, 0.50), (nxt, 101.0, 0.60),  # the two strikes equally near the spot
            (nxt, 110.0, 0.99),                     # a strike that is not near it
            (later, 100.0, 0.40)]                   # a later expiry, at the money exactly
    assert ea.atm_iv(rows, 100.0, DAY) == pytest.approx(0.55), (
        "today's, a later expiry's, a far strike's or a single tie's volatility was used")
    # the soonest expiry with a KNOWN volatility, not the soonest expiry
    skip = [(nxt, 100.0, None), (nxt, 100.0, 0.0), (nxt, 100.0, float("nan")), (later, 100.0, 0.40)]
    assert ea.atm_iv(skip, 100.0, DAY) == pytest.approx(0.40), "a zero or null volatility was used"
    assert ea.atm_iv([(nxt, 100.0, 0.0)], 100.0, DAY) is None, "a recorded zero is not a volatility"
    # unknown is None, never zero
    assert ea.atm_iv(rows, None, DAY) is None and ea.atm_iv(rows, float("nan"), DAY) is None
    assert ea.atm_iv([(today, 100.0, 0.9)], 100.0, DAY) is None
    assert ea.atm_iv([], 100.0, DAY) is None
    # a row with no usable strike is not near anything
    assert ea.atm_iv([(nxt, None, 0.7), (nxt, 98.0, 0.45)], 100.0, DAY) == pytest.approx(0.45)
    # one strike nearer than the others wins outright
    assert ea.atm_iv([(nxt, 100.5, 0.31), (nxt, 99.0, 0.50), (nxt, 101.9, 0.60)], 100.0,
                     DAY) == pytest.approx(0.31)


# ---------------------------------------------------------------- naive times
def test_a_naive_timestamp_was_guessed_to_be_utc():
    naive = dt.datetime(2026, 9, 29, 9, 46, 5)
    with pytest.raises(ValueError, match="naive"):
        ea.SnapMeta("k", naive, at(9, 46, 5), 100.0)
    with pytest.raises(ValueError, match="naive"):
        ea.SnapMeta("k", at(9, 46, 5), naive, 100.0)
    tl = World([S(at(9, 46, 5), 100.4)]).timeline
    with pytest.raises(ValueError, match="naive"):
        tl.held(naive)
    with pytest.raises(ValueError):
        ca.hold_exit(naive, 45)


def test_an_unknown_print_became_a_zero_in_the_snapshot():
    meta = ea.SnapMeta("k", at(9, 46, 5), at(9, 46, 6), float("nan"), atm_iv=float("inf"))
    assert meta.underlying_last is None and meta.atm_iv is None


# ---------------------------------------------------- nothing trades, nothing mixes
def test_the_entry_arms_module_can_reach_a_trading_adapter():
    tree = ast.parse(MODULE.read_text())
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    bad = sorted(m for m in modules if any(f in m for f in ("tbot.broker", "tbot.app", "webull",
                                                            "tbot.engine", "TradeClient", "sqlite3")))
    assert not bad, f"the module imports a path that can trade or touch the ledger: {bad}"
    assert "TradeClient" not in MODULE.read_text()


def test_the_entry_arms_module_copied_the_drives_rules_instead_of_importing_them():
    tree = ast.parse(MODULE.read_text())
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "OpeningDriveLog", "price_structure", "hold_exit",
                 "independent_windows", "pick_at_budget", "chain_view", "read_drive"):
        assert name not in defined, f"{name} is copied into the module, not imported"
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "OpeningDriveLog" in imported
    text = MODULE.read_text()
    for call in ("ca.pick_at_budget", "ca.price_structure", "ca.hold_exit",
                 "ca.independent_windows", "drive_log.blocked"):
        assert call in text, f"{call} is no longer how the module reaches the drive's rule"


def test_nothing_in_the_bot_imports_the_entry_arms_report():
    """A shadow tool is off the trading path: only scripts and tests may import it."""
    offenders = []
    # FLIP-A (a sibling research shadow) reuses this module's snapshot timeline and bootstrap;
    # tests/test_flip_shadow.py pins that nothing under src imports FLIP-A in turn.
    peer = ROOT / "src" / "tbot" / "shadow_learning" / "research" / "flip_shadow.py"
    # The daily research runner (RESEARCH-RUNNER) is an offline tool that SPAWNS
    # scripts/replay_entry_arms.py by name and reads entry_arms.json: its step name, cache file
    # and script name contain the substring, and it imports nothing from this module. It is
    # exempt from the substring check only, and held to the stricter test below: no import of
    # this module, by name or dotted string, in any form. A path allow-list alone would let a
    # real import in later without a failure.
    runner = ROOT / "src" / "tbot" / "research" / "research_daily.py"
    for path in (ROOT / "src").rglob("*.py"):
        if path in (MODULE, peer):
            continue
        text = path.read_text()
        if path == runner:
            if _imports_the_entry_arms_module(text):
                offenders.append(f"{path.relative_to(ROOT)} (an import, not a name)")
            continue
        if "entry_arms" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"the trading path reaches the shadow: {offenders}"


def _imports_the_entry_arms_module(source: str) -> bool:
    """Whether ``source`` imports ``tbot.shadow_learning.research.entry_arms`` in any form: ``import``,
    ``from ... import``, a relative import, or ``importlib`` given the dotted name."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any("entry_arms" in a.name for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (
                "entry_arms" in (node.module or "")
                or any("entry_arms" in a.name for a in node.names)):
            return True
    return "shadow_learning.research.entry_arms" in source


def test_the_entry_arms_module_loaded_a_trading_adapter_at_runtime():
    import subprocess
    import sys
    # the repository path contains a colon, so PYTHONPATH cannot be relied on: the path is
    # put on sys.path inside the child, exactly as the scripts do
    code = (f"import sys\nsys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "import tbot.shadow_learning.research.entry_arms\n"
            "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=120)
    loaded = set(run.stdout.split())
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    assert "tbot.app" not in loaded
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the module: {sdk}"


# --------------------------------------------------------- the 14 real entries
def _fourteen():
    with gzip.open(FIXTURE, "rt") as fh:
        doc = json.load(fh)
    fields = doc["fields"]
    series = {}
    for key, rows in doc["series"].items():
        occ = key.split("|")[1]
        legs = []
        for r in rows:
            row = dict(zip(fields, r, strict=True))
            ingest = dt.datetime.fromisoformat(row["ingest_ts"])
            legs.append(ca.Leg(
                occ_symbol=occ, root="TSLA", right=occ[-9:-8], strike=float(occ[-8:]) / 1000.0,
                expiry=dt.date(2000, 1, 1), source=ca.SOURCE, snapshot_key=f"{occ}@{row['ingest_ts']}",
                taken_at=dt.datetime.fromisoformat(row["snapshot_ts"]), ingest_ts=ingest,
                bid=row["bid"], ask=row["ask"], bid_size=None, ask_size=None, delta=row["delta"],
                theta=None, vega=None, iv=None, gamma=None, open_interest=None,
                underlying_last=row["underlying_last"], quote_age_s=row["quote_age_s"]))
        series[key] = ca.LegSeries(legs)
    return doc["entries"], series


# (delay D, hold L): (n, mean paired difference, better, worse) from the research brief's
# delayed-entry table, "all priced cells" and "holds cut by the 15:40 flatten EXCLUDED".
BRIEF_ALL = {
    (5, 30): (13, -2.00, 7, 6), (10, 30): (13, 1.77, 7, 4), (15, 30): (13, 2.23, 7, 6),
    (5, 45): (13, 0.31, 6, 7), (10, 45): (13, 7.00, 8, 4), (15, 45): (13, 7.23, 9, 3),
    (5, 60): (13, -1.00, 6, 7), (10, 60): (13, 3.31, 9, 3), (15, 60): (13, 5.77, 9, 4)}
BRIEF_EXCLUDED = {
    (5, 30): (11, -1.73, 7, 4), (10, 30): (11, 2.82, 7, 2), (15, 30): (11, 3.18, 6, 5),
    (5, 45): (11, 0.91, 6, 5), (10, 45): (11, 8.91, 8, 3), (15, 45): (10, 9.30, 7, 2),
    (5, 60): (10, -1.10, 5, 5), (10, 60): (10, 4.60, 8, 2), (15, 60): (10, 7.70, 7, 3)}


def _delayed_table(delay: int, hold: int, *, exclude_cut: bool):
    entries, series = _fourteen()
    diffs = []
    for e in entries:
        occ = e["occ_symbol"]
        s = series[f"{e['market_date']}|{occ}"]
        t0 = dt.datetime.fromisoformat(e["opened_at"])

        def price(d, occ=occ, s=s, t0=t0):
            dec = delayed_same_contract(occ, occ[-9:-8], t0 + dt.timedelta(minutes=d))
            p = ea.price_decision(dec, {occ: s}, hold)
            return p if p.priced else None

        a, b = price(delay), price(0)
        if a is None or b is None or (exclude_cut and (a.cut_by_flatten or b.cut_by_flatten)):
            continue
        diffs.append(a.pnl_usd - b.pnl_usd)
    n = len(diffs)
    return (n, sum(diffs) / n, sum(1 for x in diffs if x > 0), sum(1 for x in diffs if x < 0))


@pytest.mark.parametrize("cell", sorted(BRIEF_ALL))
def test_the_entry_arms_replay_no_longer_reproduces_the_fourteen_entries(cell):
    """The W10s anchor: the same contract bought D minutes later, against D = 0, to the cent.

    The fixture is the bot's own recorded bid and ask of the 14 explained entries' contracts
    (copied from the git-ignored research folder's source, the Webull book), and the expected
    figures are the research brief's table, computed by a script with no shared code.
    """
    delay, hold = cell
    for table, exclude in ((BRIEF_ALL, False), (BRIEF_EXCLUDED, True)):
        n, mean, better, worse = _delayed_table(delay, hold, exclude_cut=exclude)
        want_n, want_mean, want_better, want_worse = table[cell]
        assert (n, better, worse) == (want_n, want_better, want_worse), (cell, exclude)
        assert mean == pytest.approx(want_mean, abs=0.005), (cell, exclude)


def test_the_anchor_fixture_holds_fourteen_real_entries():
    entries, series = _fourteen()
    assert len(entries) == 14 and len(series) == 8
    assert {e["market_date"] for e in entries} == {"2026-09-28", "2026-09-29", "2026-10-01"}
