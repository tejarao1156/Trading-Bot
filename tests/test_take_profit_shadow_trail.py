"""The trail rule of the shadow family ("trail after +15%", post hoc) and the one keyword it needs in the what-if grader (option A, 26 Nov 2026).

The trail is armed by a fresh printed bid at +15% of the price paid, then sells when a fresh printed bid falls to 90% of the highest fresh
printed bid since the fill. It runs AFTER the live exit's own decision: when `long_term_exits.decide` closes (the 30% cap, the stop, the
profit floor, the same-day sale) its sale wins. Its sale carries a reason of its own, never `long_term_target`.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib

import pytest

from tbot.research import take_profit_shadow as tps
from tbot.research import what_if_ladder as wl
from tbot.risk.exits import ExitDecision
from tests._take_profit_shadow_support import FULL, at, lot, observations, row

SRC = pathlib.Path(tps.__file__)
RULE = {r.id: r for r in tps.RULES}
T = at(FULL, 10, 0)


def _dials(rule_id: str, target: float | None = None, when: dt.datetime = T):
    base = wl.dials_at(wl.LONG_TERM_LADDER, when)
    return tps.rule_dials(base, tps.target_for(RULE[rule_id], tps.RuleInputs(None, None, None, None, None, 10.0, when, None, None))[0]
                          if target is None else target, rule_id)


def _fresh(rung, bid, *, age=2.0, when=T):
    return rung(now=when, entry_price=10.0, printed_bid=bid, quote_age_s=age)


# ----------------------------------------------------------------------------------------------------- the rung alone
def test_the_trail_armed_on_a_stale_or_unaged_bid():
    rung = tps.TrailRung()
    assert _fresh(rung, 11.6, age=45.0) is None and rung.armed is False and rung.peak is None, "a stale bid arms nothing"
    assert _fresh(rung, 11.6, age=None) is None and rung.armed is False, "an unknown age is not fresh"
    assert _fresh(rung, 11.6, age=-1.0) is None and rung.armed is False, "a negative age is not a measurement"
    assert _fresh(rung, float("nan"), age=2.0) is None and rung.armed is False
    assert _fresh(rung, 0.0, age=2.0) is None and rung.armed is False
    assert _fresh(rung, 11.6, age=30.0) is None and rung.armed is True and rung.peak == 11.6, "30 s is still fresh (the exits' bound)"


def test_the_trail_arms_at_exactly_fifteen_percent():
    rung = tps.TrailRung()
    assert _fresh(rung, 11.4999) is None and rung.armed is False
    assert _fresh(rung, 11.50) is None and rung.armed is True, "a bid exactly on the edge arms (the exits' own tolerance)"


def test_the_trail_sold_inside_its_distance_or_before_it_was_armed():
    rung = tps.TrailRung()
    assert _fresh(rung, 10.4) is None, "not armed: a fall from nothing is no sale"
    _fresh(rung, 12.5)
    assert _fresh(rung, 11.26) is None, "above 90% of the peak (11.25): held"
    sold = _fresh(rung, 11.25)
    assert isinstance(sold, ExitDecision) and sold.should_close and sold.reason == tps.TRAIL_REASON
    assert not str(sold.reason).startswith("long_term_"), "the ledger views find live exit orders by that prefix"
    assert str(sold.reason) != "long_term_target"


def test_a_stale_bid_ratcheted_the_peak_of_the_trail():
    rung = tps.TrailRung()
    _fresh(rung, 12.0)
    _fresh(rung, 15.0, age=90.0)
    assert rung.peak == 12.0, "a stale bid never raises the peak"
    assert _fresh(rung, 10.81) is None, "so the fall is read from 12.00: the line is 10.80"
    assert _fresh(rung, 10.80) is not None


def test_the_trail_state_of_one_walk_reached_another():
    """Each walk builds its own rung: a lot that armed the trail must not arm the next lot's."""
    a = lot(opened=T, bids=[10.2, 11.6, 12.5, 11.2, 11.0], paid=10.0)
    b = lot(opened=T, bids=[10.2, 10.4, 10.3, 10.4, 10.3, 10.2], paid=10.0)
    dials = _dials("trail_after_15")
    first = tps.walk_lot(a, dials=dials, rule=RULE["trail_after_15"], schedule=[])
    assert first.status == "sold" and first.reason == tps.TRAIL_REASON
    alone = tps.walk_lot(b, dials=dials, rule=RULE["trail_after_15"], schedule=[])
    again = tps.walk_lot(b, dials=dials, rule=RULE["trail_after_15"], schedule=[])
    assert alone == again and alone.status == "path_ended", "the second walk started clean"
    # the same on the candidate side: the second grade equals the grade the row gets alone
    r1, r2 = row(when=T, pid=1), row(when=T + dt.timedelta(hours=1), pid=2)
    obs1 = observations(r1.cycle_at, [10.2, 11.6, 12.5, 11.2, 11.0, 11.0])
    obs2 = observations(r2.cycle_at, [10.2, 10.4, 10.3, 10.4, 10.3, 10.2])
    inp = tps.RuleInputs(9.7, 10.0, 0.4, 0.01, 400.0, 10.0, T, 0.002, 340.0)
    g1 = tps.grade_candidate(r1, obs1, rule=RULE["trail_after_15"], inputs=inp, schedule=[])
    g2_after = tps.grade_candidate(r2, obs2, rule=RULE["trail_after_15"], inputs=dataclasses.replace(inp, entry=r2.cycle_at), schedule=[])
    g2_alone = tps.grade_candidate(r2, obs2, rule=RULE["trail_after_15"], inputs=dataclasses.replace(inp, entry=r2.cycle_at), schedule=[])
    assert g1.grade.exit_reason == tps.TRAIL_REASON
    assert g2_after == g2_alone


# ------------------------------------------------------------------------------------------ the rung in a real-lot walk
def test_the_trail_sold_before_decide_had_its_say():
    """A stop on the same point wins: the peak is +25% and the next bid is -16%. `decide` sells it as a stop at 8.40 (before the
    profit floor, which also reads it). The trail's own line (11.25) is crossed at the same point, and the trail never answers."""
    one = lot(opened=T, bids=[10.2, 11.6, 12.5, 8.4, 8.0], paid=10.0)
    res = tps.walk_lot(one, dials=_dials("trail_after_15"), rule=RULE["trail_after_15"], schedule=[])
    assert res.status == "sold" and res.reason == "long_term_stop" and res.price == 8.4


def test_the_floor_sold_first_under_a_low_peak():
    """A peak of +15.5% then a fall to +5%: the profit floor (arm 10%, level 5%) sells at 10.50, which is above the trail's line
    (0.90 x 11.55 = 10.395). For a peak under about +16.7% the floor always sells first."""
    one = lot(opened=T, bids=[10.2, 11.55, 10.5, 10.3], paid=10.0)
    res = tps.walk_lot(one, dials=_dials("trail_after_15"), rule=RULE["trail_after_15"], schedule=[])
    assert (res.status, res.reason, res.price) == ("sold", "long_term_profit_floor", 10.5)


def test_the_trail_sold_when_the_floor_could_not():
    """A peak of +25% and a fall to 11.20 (above the floor's 10.50, under the trail's 11.25): the trail sells."""
    one = lot(opened=T, bids=[10.2, 11.6, 12.5, 11.2, 11.0], paid=10.0)
    res = tps.walk_lot(one, dials=_dials("trail_after_15"), rule=RULE["trail_after_15"], schedule=[])
    assert (res.status, res.reason, res.price) == ("sold", tps.TRAIL_REASON, 11.2)
    assert res.net == pytest.approx((11.2 - 10.0) * 100.0 - sum(_fees(T.date(), 1, 11.2)))


def test_the_trail_was_capped_at_thirty_percent():
    one = lot(opened=T, bids=[10.2, 11.6, 12.5, 13.0, 13.2], paid=10.0)
    res = tps.walk_lot(one, dials=_dials("trail_after_15"), rule=RULE["trail_after_15"], schedule=[])
    assert (res.reason, res.price) == ("long_term_target", 13.0), "the 30% cap is the live target rung at 0.30"


def _fees(day, qty, price):
    from tbot.research.intraday_exit_replay import round_trip_fees

    return round_trip_fees(day, qty, price)


# ------------------------------------------------------------------------------------ the keyword of the what-if grader
FLOOR_PATH = [10.2, 11.6, 12.5, 11.2, 11.0, 11.0]


def test_the_extra_rung_changed_a_wl2_grade():
    """With `extra_rung=None` (the default) every grade is the grade of the code before the keyword existed, field by field, and the
    grader's label is unchanged."""
    assert wl.GRADER_VERSION == "wl2"
    cases = [(row(when=T), [10.2, 11.6, 12.5, 11.2, 11.0, 11.0]), (row(when=T), [9.9, 8.0, 7.5, 7.4]), (row(when=T), [10.0] * 30),
             (row(when=at(FULL, 15, 21)), [10.0] * 30), (row(when=T), [10.2, 11.0, 10.5, 10.4, 10.3])]
    for r, bids in cases:
        obs = observations(r.cycle_at, bids)
        plain = wl.grade_row(r, obs, schedule=[])
        explicit = wl.grade_row(r, obs, schedule=[], extra_rung=None)
        assert plain == explicit
    # and the grades are what the grader gave before the keyword existed (pinned: a peak of +13% then a fall to the floor's level)
    golden = wl.grade_row(row(when=T), observations(T, [10.2, 11.3, 11.2, 11.1, 10.4, 10.3]), schedule=[])
    assert (golden.exit_reason, golden.exit_price) == ("long_term_profit_floor", 10.3)
    assert wl.grade_row(row(when=T), observations(T, [10.2, 11.3, 11.2, 11.1, 11.0, 10.9]), schedule=[]).exit_reason is None, "no rung sells a lot above the floor"


def test_a_rung_that_never_fires_changed_the_grade():
    r = row(when=T)
    obs = observations(T, [10.2, 11.0, 10.5, 10.4, 10.3])
    never = wl.grade_row(r, obs, schedule=[], extra_rung=lambda **kw: None)
    assert never == wl.grade_row(r, obs, schedule=[])


def test_the_extra_rung_was_asked_after_decide_and_never_over_it():
    """A rung is asked only when `decide` holds; when it closes (the stop here) its sale stands and the rung is not asked."""
    r = row(when=T)
    asked = []

    def rung(**kw):
        asked.append(kw["printed_bid"])
        return ExitDecision(reason="tp_test", detail="x")

    obs = observations(T, [9.9, 8.0, 7.5, 7.4])
    grade = wl.grade_row(r, obs, schedule=[], extra_rung=rung)
    assert grade.exit_reason == "tp_test" and asked[0] == 9.9, "held at 9.90, the rung sold"
    asked.clear()
    obs2 = observations(T, [8.0, 7.5, 7.4])
    grade2 = wl.grade_row(r, obs2, schedule=[], extra_rung=lambda **kw: asked.append(kw) or ExitDecision(reason="tp_test", detail="x"))
    assert grade2.exit_reason == "long_term_stop" and asked == [], "the stop is decided first, the rung is not asked"


def test_the_grader_dropped_the_stop_memory_or_the_extra_rung_when_both_reached_decide():
    """The join of 27 Nov 2026 combined two edits of one function: the stop's second reading (the previous fresh bid and the memory flag handed to `decide`) and the
    extra rung. Both must reach it. A first reading under the line is a HOLD, so the rung is asked at it; a second reading closes, so the rung is not asked there."""
    r = row(when=T)
    asked = []

    def silent(**kw):
        asked.append(kw["printed_bid"])
        return None

    grade = wl.grade_row(r, observations(T, [9.9, 8.95, 8.80, 9.6]), schedule=[], extra_rung=silent)
    assert grade.exit_reason == "long_term_stop", "the stop memory did not reach decide: the stop sold nowhere or at the first reading"
    assert asked == [9.9, 8.95], f"the rung is asked at the held readings only (the pending first reading among them): {asked}"
    assert grade.exit_price == 9.6, "decided at the second reading (8.80), filled at the next observation"
    sold = []

    def at_first(**kw):
        sold.append(kw["printed_bid"])
        return ExitDecision(reason="tp_test", detail="x") if kw["printed_bid"] <= 8.95 else None

    other = wl.grade_row(r, observations(T, [9.9, 8.95, 8.80, 9.6]), schedule=[], extra_rung=at_first)
    assert other.exit_reason == "tp_test" and sold == [9.9, 8.95], "the extra rung must be asked at the pending first reading and win there"
    assert wl.grade_row(r, observations(T, [9.9, 8.95, 8.80, 9.6]), schedule=[]).exit_reason == "long_term_stop"


def test_the_extra_rung_was_given_the_inputs_the_exit_read():
    seen = {}

    def rung(**kw):
        seen.update(kw)
        return None

    wl.grade_row(row(when=T, entry=10.0), observations(T, [10.1, 10.2], age=4.0), schedule=[], extra_rung=rung)
    assert set(seen) == {"now", "entry_price", "printed_bid", "quote_age_s"}
    assert seen["entry_price"] == 10.0 and seen["quote_age_s"] == 4.0


def test_the_shared_ladder_ran_an_extra_rung_in_silence():
    """The keyword is the long_term walk's. A row of the shared ladder is refused, not graded without it."""
    r = row(when=T)
    shared = dataclasses.replace(r, table="shadow_prediction", signal="opening_drive_confidence_refused")
    with pytest.raises(ValueError):
        wl.grade_row(shared, observations(T, [10.1, 10.2]), schedule=[], extra_rung=lambda **kw: None)


def test_the_trail_grade_of_a_candidate_sold_at_the_trail():
    r = row(when=T)
    inp = tps.RuleInputs(9.7, 10.0, 0.4, 0.01, 400.0, 10.0, T, 0.002, 340.0)
    g = tps.grade_candidate(r, observations(T, FLOOR_PATH), rule=RULE["trail_after_15"], inputs=inp, schedule=[])
    assert g.target == 0.30 and g.fell_back is False
    assert g.grade.exit_reason == tps.TRAIL_REASON, "decided at 11.20, filled at the next observation (11.00)"
    assert g.grade.exit_price == 11.0


# ------------------------------------------------------------------------------------------------- no monkeypatching
def test_the_shadow_monkeypatched_a_live_function():
    """The research scripts patched `long_term_exits.decide` to run the trail. The module must never assign to an attribute of an
    imported module or call `setattr` on one."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.update(a.asname or a.name for a in node.names)
    bad = []
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        for t in targets:
            base = t
            while isinstance(base, ast.Attribute | ast.Subscript):
                base = base.value
            if isinstance(t, ast.Attribute) and isinstance(base, ast.Name) and base.id in imported:
                bad.append(f"line {node.lineno}: assigns to an attribute of {base.id}")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("setattr", "delattr")
                and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in imported):
            bad.append(f"line {node.lineno}: {node.func.id} on {node.args[0].id}")
    assert bad == [], bad
    assert "monkeypatch" not in SRC.read_text(encoding="utf-8").replace("never monkeypatch", "").replace("monkeypatch a live", "")
