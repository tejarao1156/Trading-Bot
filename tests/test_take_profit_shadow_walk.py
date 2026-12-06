"""The real-lot walk of the take-profit shadow: the LIVE `long_term_exits.decide` driven over the lot's own recorded bids (option A, 26 Nov 2026).

`stop_pair.arm_result` has no profit floor and no trail, so it cannot replay the control. The shadow keeps its path machinery (`merged_path`,
`START_GAP_S`) and walks that path with the live `decide`, the floor's memory updated BEFORE the call, the release-aware flatten window and the
dials of the lot's own entry instant. A sale is struck at the bid of the SAME point that decided it (the replay of the real lots reproduced
26 of 26 real rule exits within $15 on 19 to 25 Nov: the researcher's run, not this file's).
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.research import stop_pair as sp
from tbot.research import take_profit_shadow as tps
from tbot.research import what_if_ladder as wl
from tbot.research.intraday_exit_replay import round_trip_fees
from tests._take_profit_shadow_support import (
    FULL,
    HALF,
    at,
    bars_with,
    finals_for,
    lot,
    row,
)

RULE = {r.id: r for r in tps.RULES}
T = at(FULL, 10, 0)


def control_dials(when: dt.datetime):
    return tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, when), 0.15, "control_15")


def walk(one, rule_id="control_15", target=0.15):
    dials = tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, one.opened_at), target, rule_id)
    return tps.walk_lot(one, dials=dials, rule=RULE[rule_id], schedule=[])


def fees(day, qty, price):
    return sum(round_trip_fees(day, qty, price))


# ---------------------------------------------------------------------------------------- the four real exits
def test_the_real_lot_control_did_not_reproduce_the_real_exit():
    """One fixture lot for each exit the live ladder has: target, stop, profit floor and same-day sale."""
    target = walk(lot(opened=T, bids=[10.4, 11.0, 11.5, 11.8]))
    assert (target.status, target.reason, target.price) == ("sold", "long_term_target", 11.5)
    assert target.net == pytest.approx((11.5 - 10.0) * 100.0 - fees(FULL, 1, 11.5))
    assert target.at == T + dt.timedelta(minutes=3)

    stop = walk(lot(opened=T, bids=[9.9, 9.2, 8.5, 8.0]))   # 27 Nov 2026: the live stop is 0.10 (line 9.00); 9.2 is above it, so the sale is still at 8.5
    assert (stop.reason, stop.price) == ("long_term_stop", 8.5)

    floor = walk(lot(opened=T, bids=[10.4, 11.2, 10.5, 10.2]))
    assert (floor.reason, floor.price) == ("long_term_profit_floor", 10.5)

    flat = walk(lot(opened=T, bids=[10.0] * 345))
    assert flat.reason == "long_term_session_end" and flat.price == 10.0
    assert flat.at == at(FULL, 15, 40), "the same-day sale is the first fresh bid at 15:40 (20 minutes before the 16:00 close)"


def test_the_real_lot_replay_had_no_profit_floor():
    """`long_term_decide_fn` keeps no floor memory, so a replay through it never sells a lot that peaked at +12% and fell back to +5%.
    The shadow keeps the memory and updates it BEFORE each decision, as the engine does."""
    res = walk(lot(opened=T, bids=[10.4, 11.2, 11.0, 10.5, 10.4], paid=10.0))
    assert (res.status, res.reason, res.price) == ("sold", "long_term_profit_floor", 10.5)
    # a peak under the arm (+9%) then a fall to +5%: no floor
    none = walk(lot(opened=T, bids=[10.4, 10.9, 10.5, 10.4]))
    assert none.status == "path_ended"


def test_the_replay_sold_in_a_stale_quote():
    """A bid under the stop printed on a 45 s old quote is not a sale: the live exit sells only off a fresh printed bid."""
    one = lot(opened=T, bids=[9.9, 7.9, 7.8, 9.5], ages={2: 45.0, 3: 45.0})   # 27 Nov 2026: the last bid 9.5 is above the 0.10 stop line (9.00), as 9.0 was above the 0.15 line (8.50)
    assert walk(one).status == "path_ended", "merged_path leaves the stale points out; nothing else sells"


# ------------------------------------------------------------------------- the stop's second reading (RL fix round 2, 27 Nov 2026)
def _walk_with(one, **override):
    """The control's walk with some dials values replaced (the rule loop's own way of switching a rule off in a test)."""
    base = wl.dials_at(wl.LONG_TERM_LADDER, one.opened_at)
    dials = tps.rule_dials(dataclasses.replace(base, values={**base.values, **override}), 0.15, "control_15")
    return tps.walk_lot(one, dials=dials, rule=RULE["control_15"], schedule=[])


def test_the_shadow_control_replayed_a_one_reading_stop_after_the_second_reading_went_live():
    """From Mon 30 Nov the live stop sells at the SECOND fresh reading in a row at or under -10% (LONG-TERM-STOP-2READINGS). The real-lot walk drove the live
    `decide` with no stop memory, so its control replayed the plain stop while the live bot and `grade_row` ran two readings: the fidelity check would have
    disagreed on every lot the rule changes. The walk keeps the engine's memory now: a fresh one for each lot, the previous fresh bid handed to `decide`
    and the new one kept AFTER it."""
    first, second = 8.95, 8.80                                                     # -10.5% and -12%: both under the line (9.00), neither under the hard line (8.50)
    res = walk(lot(opened=T, bids=[9.9, first, second, 9.6]))
    assert (res.status, res.reason, res.price) == ("sold", "long_term_stop", second), "the first reading under the line must hold; the second sells"
    assert res.at == T + dt.timedelta(minutes=3)
    old = walk(lot(opened=at(HALF, 10, 0), bids=[9.9, first, second, 9.6]))        # Fri 27 Nov: the dials row of that day has no second reading
    assert (old.status, old.reason, old.price) == ("sold", "long_term_stop", first), "before the rule the stop sold at the first reading"


def test_a_reading_back_above_the_line_did_not_end_the_wait_in_the_shadow_walk():
    """The engine overwrites the memory with each fresh bid, so a bid above the line is the previous reading of the next one: the count starts again."""
    res = walk(lot(opened=T, bids=[9.9, 8.95, 9.4, 8.9, 9.5, 9.6]))
    assert res.status == "path_ended", f"a lone reading under the line, a recovery, another lone reading: no stop (plain would have sold at 8.95): {res}"
    two = walk(lot(opened=T, bids=[9.9, 8.95, 9.4, 8.9, 8.85, 9.6]))
    assert (two.reason, two.price) == ("long_term_stop", 8.85), "the second reading in a row after the recovery sells"


def test_the_hard_line_was_not_a_wait_in_the_shadow_walk():
    """At or under -15% the stop sells at the first fresh reading, as the engine's does (an exact -15% bid sells: the exits' own tolerance)."""
    assert walk(lot(opened=T, bids=[9.9, 8.40, 8.3])).price == 8.40
    exact = walk(lot(opened=T, bids=[9.9, 8.50, 8.3]))
    assert (exact.reason, exact.price) == ("long_term_stop", 8.50), "an exact -15% is the hard line"


def test_the_stop_memory_of_one_lot_reached_the_next_lot_in_the_shadow_walk():
    """A fresh memory for each lot: the first lot ends under the line (its memory holds a reading under it); a second lot of the same contract that opens
    later must start with no reading at all. Handed the first lot's memory, its own first reading would have sold it."""
    ended = walk(lot(opened=T, bids=[9.9, 8.95]))
    assert ended.status == "path_ended"
    later = walk(lot(opened=T + dt.timedelta(minutes=30), bids=[8.95, 9.6, 9.7]))
    assert later.status == "path_ended", f"the second lot sold on its first reading under the line, off the first lot's memory: {later}"
    assert later == walk(lot(opened=T + dt.timedelta(minutes=30), bids=[8.95, 9.6, 9.7])), "a walk must give the same answer every time"


def test_the_stop_memory_of_one_rule_reached_the_next_rule_of_the_same_lot():
    """RL delta verify 2, note P2 (28 Nov 2026): the engine's memory is the LOT's, but the shadow walks one lot once for each RULE, and each walk is a separate replay
    of the same lot. A memory kept for the lot (a dict keyed by the lot, or one list handed to every rule) carried the first rule's last reading into the
    second rule's first point. The lot's recorded path is 8.95 (a first reading under the line 9.00), 9.6, 8.95: every rule's own walk ends with the memory at 8.95 and
    the lot open. A rule that starts with the PREVIOUS rule's memory reads its own first point (8.95) as the second in a row and sells at once. Through `build_day`, the
    one place that walks every rule over a lot: each rule's result must be the one it gives when walked alone, and none may sell."""
    one = lot(opened=T, bids=[8.95, 9.6, 8.95])
    day = _day(FULL, [_case(one)])
    results = day.lots[0].results
    for rule in tps.RULES:
        alone = walk(one, rule.id, target=day.lots[0].targets[rule.id])
        assert alone.status == "path_ended", f"{rule.id}: the lot walked alone ends open (a first reading under the line is a hold): {alone}"
        assert results[rule.id] == alone, f"{rule.id}: its walk in the day differs from its walk alone (the memory of another rule reached it): {results[rule.id]}"
    assert [r.status for r in results.values()] == ["path_ended"] * len(tps.RULES), {k: v.status for k, v in results.items()}


def test_the_shadow_walk_applied_the_second_reading_with_the_rule_off_or_on_a_prod_profile():
    """The engine's own gate (`_stop_reading`): the key exactly True and the profile exactly paper. Either lock open and the walk is the plain stop."""
    bids = [9.9, 8.95, 8.80, 9.6]
    assert _walk_with(lot(opened=T, bids=bids), long_term_stop_second_reading=False).price == 8.95, "the rule off in the dials: the plain stop"
    assert _walk_with(lot(opened=T, bids=bids), profile="prod").price == 8.95, "a prod profile has no second reading (the pin)"
    assert _walk_with(lot(opened=T, bids=bids), long_term_stop_second_reading=1).price == 8.95, "only the real boolean True switches the rule on"
    assert _walk_with(lot(opened=T, bids=bids)).price == 8.80, "and with the dials of the day the rule is on"
    # a hard line not above the stop switches the rule off (the reader's own rule): the plain stop again
    assert _walk_with(lot(opened=T, bids=bids), long_term_stop_hard_fraction=0.10).price == 8.95


def test_the_flatten_window_of_a_half_day_was_the_normal_twenty_minutes():
    """On a 13:00 close the same-day sale is at 12:40. The window is the calendar's close less the release-aware minutes, never 15:40."""
    opened = at(HALF, 10, 0)
    res = walk(lot(opened=opened, bids=[10.0] * 170))
    assert res.reason == "long_term_session_end" and res.at == at(HALF, 12, 40)


def test_the_flatten_window_of_a_release_eve_was_the_normal_twenty_minutes():
    """On the day before a deliveries release the same-day sale starts 30 minutes before the close (15:30), not 20: one calendar feeds the window and
    the next event date, as the engine reads it."""
    from tbot.data.events import ScheduledEvent

    release = ScheduledEvent(name="Q4 2026 deliveries", when=at(dt.date(2026, 12, 1), 9, 1), kind="deliveries", confirmed=True, source="t")
    held = lot(opened=T, bids=[10.0] * 345)
    dials = tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, T), 0.15, "control_15")
    eve = tps.walk_lot(held, dials=dials, rule=RULE["control_15"], schedule=[release])
    assert eve.reason == "long_term_session_end" and eve.at == at(FULL, 15, 30)
    plain = tps.walk_lot(held, dials=dials, rule=RULE["control_15"], schedule=[])
    assert plain.at == at(FULL, 15, 40)


# ------------------------------------------------------------------------------------------------- paths that end or start late
def test_a_path_that_ended_before_the_same_day_sale_was_read_as_the_real_sale():
    """The lot really sold at 12.00 at 11:00; its recorded path ends at 10:10 with no decision. The walk must not return the real sale
    (that is the old replay's mistake: the 20% arm equalled the 15% sale on every lot that stopped)."""
    one = lot(opened=T, bids=[10.0] * 10, exit_price=12.0, closed_after_s=3600.0, net=200.0)
    res = walk(one)
    assert res.status == "path_ended" and res.price is None and res.net is None and res.reason is None


def test_a_path_that_started_late_was_replayed():
    one = lot(opened=T, bids=[10.0, 10.2, 11.6], step_s=200.0)
    res = walk(one)
    assert res.status == "path_started_late" and res.price is None, "a stop or a target may have been crossed in the gap"
    assert walk(lot(opened=T, bids=[10.0, 10.2, 11.6], step_s=179.0)).status == "sold", "three cycles is the limit (180 s)"
    assert walk(lot(opened=T, bids=[], closed_after_s=300.0)).status == "path_started_late", "no fresh point at all"


def test_a_lot_with_a_path_that_could_not_be_read_was_walked():
    one = dataclasses.replace(lot(opened=T, bids=[10.0, 11.6]), path_why="no held path was recorded for this lot")
    res = walk(one)
    assert res.status == "no_path" and "no held path" in (res.why or "")


# ------------------------------------------------------------------------------------------------------- the pairing
def _case(one, matched_row=None):
    return tps.LotCase(one, matched_row)


def _day(day, lots, *, rows=(), degraded=False, bars=None, drift=()):
    bars = bars if bars is not None else bars_with(day, o=400.0, c=392.0, hi=401.0, lo=390.0)
    return tps.build_day(day, rows=list(rows), observations={}, bars=bars, finals=tps.FinalTimes(finals_for(bars), 0), lots=lots,
                         degraded=degraded, drift=list(drift), schedule=[])


def test_a_lot_left_out_of_one_rule_was_kept_in_another():
    """The lot reaches +10% and its recorded path then ends: fixed 10% sells it, every other rule's path ends. A lot left out of one rule is left
    out of EVERY rule (paired), with the reason counted."""
    one = lot(opened=T, bids=[10.3, 10.8, 11.0, 11.1, 10.9, 10.8] * 1, paid=10.0)
    day = _day(FULL, [_case(one)])
    only = day.lots[0]
    assert only.results["fixed_10"].status == "sold", "the rule alone would have sold it"
    assert only.results["control_15"].status == "path_ended"
    assert only.complete is False and only.left_out_why, "left out of every rule"
    for rule in tps.RULES:
        assert day.real[rule.id].n == 0, f"{rule.id} counted a lot that another rule could not replay"
    assert day.real_left_out == 1


def test_a_hand_sale_was_kept_as_the_rules_exit():
    """A lot the operator sold by hand is replayed by the rule's exit in every rule (F14's practice) and is labelled."""
    one = lot(opened=T, bids=[10.4, 11.0, 11.6, 11.2, *[11.2] * 345], paid=10.0, reason="operator_manual", exit_price=10.4, closed_after_s=60.0,
              net=40.0)
    day = _day(FULL, [_case(one)])
    only = day.lots[0]
    assert only.manual is True and only.complete is True
    assert only.results["control_15"].reason == "long_term_target" and only.results["control_15"].price == 11.6
    assert day.real["control_15"].n == 1 and day.real_manual == 1
    assert day.fidelity.manual == 1 and day.fidelity.lots == 0, "a hand sale is left out of the control's fidelity check"


def test_a_lot_and_its_row_got_different_targets():
    """A real lot gets the target the same rule gives the candidate row it was bought from. The row's quote spread is wide (4 x spread
    reads 0.30), so the lot must NOT sell at +15%."""
    r = row(when=T, bid=8.0, ask=10.0, entry=10.0, pid=5)                  # spread 2/9 = 22% of mid: 4 spreads is over 0.30
    one = lot(opened=T, bids=[10.5, 11.6, 11.7, 12.0, 12.9, 13.1], paid=10.0)
    day = _day(FULL, [_case(one, r)], rows=[r])
    only = day.lots[0]
    assert only.matched is True
    assert only.targets["spread_x4"] == 0.30 and only.targets["control_15"] == 0.15
    assert only.results["control_15"].price == 11.6 and only.results["spread_x4"].price == 13.1


def test_a_real_lot_got_another_target_than_the_row_it_was_bought_from():
    r = row(when=T, bid=9.7, ask=10.0, delta=0.4, gamma=0.01, spot=400.0, entry=10.0, pid=5)
    bars = bars_with(FULL, o=400.0, c=392.0, hi=401.0, lo=390.0)
    finals = finals_for(bars)
    inp = tps.inputs_for_row(r, bars=bars, finals=tps.FinalTimes(finals, 0), schedule=[])
    expected = {rule.id: tps.target_for(rule, inp) for rule in tps.RULES}
    one = lot(opened=T, bids=[10.5, 10.9, 11.2, 11.6, 11.9, 12.1, 12.4], paid=10.0)
    day = _day(FULL, [_case(one, r)], rows=[r], bars=bars)
    for rule in tps.RULES:
        assert day.lots[0].targets[rule.id] == expected[rule.id][0], rule.id
        assert day.lots[0].fallbacks[rule.id] == expected[rule.id][1], rule.id


def test_a_lot_with_no_row_got_a_made_up_target():
    """No matched row: the spread and the reachable rules have no inputs and take 0.15, counted; the others read the lot itself."""
    one = lot(opened=T, bids=[10.5, 11.6, 11.8, 12.1], paid=10.0)
    day = _day(FULL, [_case(one, None)])
    only = day.lots[0]
    assert only.matched is False
    assert only.targets["spread_x4"] == 0.15 and only.fallbacks["spread_x4"] is True
    assert only.targets["reachable"] == 0.15 and only.fallbacks["reachable"] is True
    assert only.fallbacks["fixed_20"] is False and only.targets["fixed_20"] == 0.20
    assert day.real_unmatched == 1


def test_the_real_lot_ran_under_the_dials_of_another_instant():
    """A lot opened on 20 Nov ran under the 20% stop (the boot of 19 Nov), not today's 15%: a fall to -17% that later recovers to the
    target is a target under the dials of its own day and a stop under today's."""
    day = dt.date(2026, 11, 20)
    opened = at(day, 10, 0)
    one = lot(opened=opened, bids=[9.9, 8.3, 9.5, 10.5, 11.6, 11.8], paid=10.0)
    res = walk(one)
    assert (res.status, res.reason, res.price) == ("sold", "long_term_target", 11.6), "stop 0.20: -17% is not a stop"
    today = tps.walk_lot(one, dials=tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, at(FULL, 10, 0)), 0.15, "control_15"),
                         rule=RULE["control_15"], schedule=[])
    assert today.reason == "long_term_stop", "the same path under today's dials: the walk MUST use the entry's instant"


def test_the_walk_used_the_profile_it_was_not_given():
    """The profile built from the rule's dials must read the rule's target back; one that does not is an unknown, never a graded 15%."""
    base = wl.dials_at(wl.LONG_TERM_LADDER, T)
    bad = dataclasses.replace(tps.rule_dials(base, 0.20, "fixed_20"),
                              values={**tps.rule_dials(base, 0.20, "fixed_20").values, "long_term_take_profit_fraction": 0.5})
    res = tps.walk_lot(lot(opened=T, bids=[11.6, 11.7]), dials=bad, rule=RULE["fixed_20"], schedule=[])
    assert res.status == "failed" and "take-profit" in (res.why or "")


# ----------------------------------------------------------------------------------------------- the continuation book
def test_a_carried_or_foreign_book_row_priced_the_continuation():
    """The continuation after the real exit is the option book's rows of the contract: the Webull source only, never a carried copy, and
    every point must still be fresh (age 0 to 30 s)."""
    trip = type("T", (), dict(occ_symbol="TSLA261218C00400000", quantity=1, opened_at=T, closed_at=T + dt.timedelta(minutes=2),
                              entry_price=10.0, exit_price=10.2, net=20.0, why_sold={"reason": "long_term_stop", "detail": "d"}))()
    after = T + dt.timedelta(minutes=3)
    rows = [
        {"snapshot_ts": after, "bid": 11.6, "quote_age_s": 2.0, "carried": False, "source": "webull_chain"},
        {"snapshot_ts": after + dt.timedelta(minutes=1), "bid": 12.0, "quote_age_s": 2.0, "carried": True, "source": "webull_chain"},
        {"snapshot_ts": after + dt.timedelta(minutes=2), "bid": 12.5, "quote_age_s": 2.0, "carried": False, "source": "cboe"},
        {"snapshot_ts": after + dt.timedelta(minutes=4), "bid": 12.6, "quote_age_s": 2.0, "carried": None, "source": None},
    ]
    held = type("P", (), dict(samples=((T + dt.timedelta(minutes=1), 10.1, 2.0),)))()
    built = tps.make_lot(trip, held, rows, rows_note=None)
    assert [p.bid for p in built.continuation] == [11.6, 12.0, 12.6], "the cboe row is out; a missing source reads webull, as the F14 reader does"
    assert [p.bid for p in sp.merged_path(built)] == [10.1, 11.6, 12.6], "the carried row is dropped by the path's own freshness rule"
    assert tps.make_lot(trip, None, rows, rows_note=None).path_why, "no held path is not a held path with no bid"
    assert tps.make_lot(trip, held, None, rows_note="the option book could not be read").path_why


# ------------------------------------------------------------------------------------------------------ the fidelity
def test_the_fidelity_check_counted_a_hand_sale_or_a_different_exit_as_agreement():
    ok = lot(opened=T, bids=[10.4, 11.0, 11.5, 11.8, *[11.8] * 345], paid=10.0, reason="long_term_target", exit_price=11.5, net=11.5 * 100 - 1000 - 1.0,
             closed_after_s=180.0)
    off = lot(opened=T, bids=[9.9, 9.0, 8.5, 8.0], paid=10.0, reason="long_term_stop", exit_price=8.0, net=-200.0, closed_after_s=240.0,
              occ="TSLA261218C00410000")
    day = _day(FULL, [_case(ok), _case(off)])
    fid = day.fidelity
    assert fid.lots == 2 and fid.within_15 == 1, "the first lot's replay is within $15 of the real net, the second (8.50 against 8.00) is $50 off"
    assert fid.same_reason == 2
    assert fid.mean_abs == pytest.approx((abs(day.lots[0].results['control_15'].net - ok.net) + abs(day.lots[1].results['control_15'].net - off.net)) / 2)
