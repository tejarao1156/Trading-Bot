"""The entry-arms module (``tbot.research.entry_arms``), the pure half of the DRIVE-WAIT shadow.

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
from tbot.research import entry_arms as ea
from tbot.research.readiness import MIN_TRADING_DAYS
from tests._entry_arms_support import (
    CALL,
    CALL2,
    DAY,
    OPEN_PX,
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
    pair_records,
    rec,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "entry_arms.py"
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


def test_overlapping_fires_were_counted_as_independent_windows():
    """Three fires 20 minutes apart are one window at a 55-minute span."""
    recs = []
    for i in range(4):
        d = dt.date(2026, 9, 1) + dt.timedelta(days=i)
        for fire in ("14:00:00", "14:20:00", "14:40:00"):
            recs.append(rec(d, "W0", 45, fire=fire, s0=-10.0, s1=-10.0))
            recs.append(rec(d, "W10", 45, fire=fire, s0=-4.0, s1=-4.0))
    s = ea.summarise_cell(ea.paired_cell(recs, "W10", 45, "S1"), **FAST)
    assert s["pairs"] == 12 and s["windows"] == 4 and s["sessions"] == 4


def test_a_stale_quote_pair_entered_the_headline():
    recs = pair_records([10.0, 10.0, 10.0])
    recs[1] = rec(dt.date(2026, 9, 1), "W10", 45, s0=0.0, s1=0.0, fresh=False)
    cell = ea.paired_cell(recs, "W10", 45, "S1")
    assert len(cell.rows) == 2 and cell.excluded["stale_quote"] == 1


# -------------------------------------------------------------- the pricing
def test_the_pessimistic_arm_was_not_pessimistic():
    """S1 is one snapshot of delay on each leg: the ask is one cent higher a minute later."""
    def ask(t):
        return 1.00 if t <= at(9, 46, 5) else 1.01 if t <= at(9, 47, 5) else 1.02

    world = World(full_day(drive_up(), ask=ask, bid=0.98))
    _f, pricing = one_fire(world)
    w0 = pricing["W0"]
    assert w0.s0[45].pnl_usd == pytest.approx((0.98 - 1.00) * 100 - 0.12)
    assert w0.s1[45].pnl_usd == pytest.approx((0.98 - 1.01) * 100 - 0.12)
    assert w0.s1[45].pnl_usd < w0.s0[45].pnl_usd, "the judge arm was not worse than the base arm"
    assert w0.s1[45].fill_at == at(9, 47, 5) and w0.s1[45].entry_ask == pytest.approx(1.01)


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
    foreign = [dataclasses.replace(s, source="nasdaq_chain") for s in full_day(OPEN_PX)[:3]]
    legs = [leg for s in foreign for leg in World(foreign).legs.get(s.key, [])]
    assert legs == [], "the pure world drops every row that is not webull_chain"
    mixed = [ea_leg for s in full_day(OPEN_PX)[:1] for ea_leg in World([s]).legs[s.key]]
    other = dataclasses.replace(mixed[0], source="nasdaq_chain")
    with pytest.raises(ca.ForeignSource):
        ca.chain_view([mixed[1], other])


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
    below = ea.summarise_cell(ea.paired_cell(pair_records([5.0] * 29), "W10", 45, "S1"))
    assert below["windows"] == 29 and below["insufficient"]
    assert below["mean_usd"] is None and below["interval_usd"] is None
    assert below["shadow_confidence"] is None and below["halves_usd"] is None
    assert below["positive_session_share"] is None and below["session_signs"] is None
    at_floor = ea.summarise_cell(ea.paired_cell(pair_records([5.0] * 30), "W10", 45, "S1"))
    assert not at_floor["insufficient"] and at_floor["mean_usd"] == pytest.approx(5.0)
    assert at_floor["shadow_confidence"] is not None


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


def test_the_promotion_rule_was_judged_on_s0_alone():
    """The judge is S1; a cell that pays only when the fill is instant is not satisfied."""
    good = _sufficient([5.0] * 30)
    bad_s0 = {**good, "mean_usd": -0.5}
    assert ea.promotion_check(good, bad_s0)[0] == "no edge shown"
    short = _sufficient([5.0] * 10)
    assert ea.promotion_check(good, short)[0] == "INSUFFICIENT"
    assert ea.promotion_check(short, good)[0] == "INSUFFICIENT"


def test_the_shadow_confidence_was_the_money_confidence_banner():
    s = _sufficient([5.0, 3.0, 7.0] * 10)
    assert 0.0 <= s["shadow_confidence"] <= 1.0
    assert s["label_shadow"].startswith("SHADOW") and "not money confidence" in s["label_shadow"]


# ---------------------------------------------------------- the calibration
def _pair(day, limit, symbol=CALL, ask=1.02, pick=CALL):
    return ea.CalibrationPair(day, symbol, limit, ask, pick)


def test_the_replayed_control_missed_the_real_fill_by_more_than_the_calibration_band():
    day = dt.date(2026, 10, 1)
    assert ea.calibration_check([_pair(day, 1.02), _pair(day, 1.03)])["status"] == "ok"
    miss = ea.calibration_check([_pair(day, 1.10), _pair(day, 1.10)])
    assert miss["status"] == "failed" and miss["mean_abs_gap_usd"] == pytest.approx(0.08)
    assert ea.calibration_check([_pair(day, 1.02, ask=None)])["status"] == "failed"
    # the band is a mean, not a worst case
    assert ea.calibration_check([_pair(day, 1.00), _pair(day, 1.04)])["status"] == "ok"


def test_a_different_pick_was_called_a_failed_calibration():
    """The RICH-expiry skip is not replayed: the pick is reported, only the price is judged."""
    day = dt.date(2026, 10, 1)
    got = ea.calibration_check([_pair(day, 1.02, pick=CALL2), _pair(day, 1.02)])
    assert got["status"] == "ok" and got["selection_matched"] == 1 and got["n"] == 2
    assert "same contract for 1 of 2" in got["reason"]


def test_a_real_entry_with_no_comparison_was_called_a_calibrated_replay():
    assert ea.calibration_check([])["status"] == "unverified"
    old = dt.date(2026, 9, 25)       # before the recorded Webull book began
    assert ea.calibration_check([_pair(old, 1.02, ask=None)])["status"] == "unverified"
    assert ea.calibration_check([_pair(dt.date(2026, 10, 1), None)])["status"] == "unverified"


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
    exp_today, nxt, later = DAY, DAY + dt.timedelta(days=1), DAY + dt.timedelta(days=3)
    rows = [(exp_today, 100.0, 0.90), (nxt, 99.0, 0.50), (nxt, 101.0, 0.60), (later, 100.0, 0.40)]
    assert ea.atm_iv(rows, 100.0, DAY) == pytest.approx(0.5, abs=0.11), "0DTE or a far expiry was used"
    assert ea.atm_iv(rows, None, DAY) is None
    assert ea.atm_iv([(nxt, 100.0, None), (nxt, 100.0, 0.0)], 100.0, DAY) is None
    assert ea.atm_iv([(exp_today, 100.0, 0.9)], 100.0, DAY) is None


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
    for path in (ROOT / "src").rglob("*.py"):
        if path == MODULE:
            continue
        text = path.read_text()
        if "entry_arms" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"the trading path reaches the shadow: {offenders}"


def test_the_entry_arms_module_loaded_a_trading_adapter_at_runtime():
    import subprocess
    import sys
    # the repository path contains a colon, so PYTHONPATH cannot be relied on: the path is
    # put on sys.path inside the child, exactly as the scripts do
    code = (f"import sys\nsys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "import tbot.research.entry_arms\n"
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
