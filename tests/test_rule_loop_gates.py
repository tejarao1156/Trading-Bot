"""The stage gates as pure functions (LEARNING-LOOP T3.2; registers R3c-B1, B4, B5, B6, S rows).

Every test is named after the mistake it guards. The statistics are not re-derived here
(``tests/test_rules_stats.py`` owns them): these tests check that each gate asks the right
question of them, on series whose answer is known.
"""
from __future__ import annotations

import datetime as dt
import random

import pytest

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import gates as g

D0 = dt.date(2026, 12, 1)


def trading_days(n: int, start: dt.date = D0) -> list[dt.date]:
    out, day = [], start
    while len(out) < n:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def points(nets, *, days=None, judged=True, exposure=True, **extra) -> list[g.Point]:
    days = days or trading_days(len(nets))
    return [g.Point(session=d, judged=judged, exposure=exposure, net=n, **extra)
            for d, n in zip(days, nets, strict=True)]


# ------------------------------------------------------------------------------------ S5
def test_the_safety_net_ran_before_the_30th_exposure_session():
    verdict = g.s5_check(points([-500.0] * 29), floor_sd=g.variance_floor_sd(
        overnight=False, max_open_lots=1))
    assert verdict.retire is False and verdict.insufficient is True
    assert "insufficient" in verdict.figures["note"]
    assert "cs_upper" not in verdict.figures        # no bound is shown under the floor


def test_the_safety_net_trusted_the_plain_variance_of_a_quiet_run():
    # 30 sessions of about -$10 with almost no spread: the plug-in variance would call the mean
    # surely negative and retire. The registered floor (a $250 session spread) says no.
    rng = random.Random(1)
    nets = [-10.0 + rng.gauss(0, 1.0) for _ in range(30)]
    floored = g.s5_check(points(nets), floor_sd=g.variance_floor_sd(overnight=False,
                                                                     max_open_lots=1))
    plugin = g.s5_check(points(nets), floor_sd=1e-6)
    assert floored.retire is False
    assert plugin.retire is True and "safety net" in plugin.reason


def test_the_safety_net_missed_a_run_that_was_surely_losing():
    nets = [-400.0 + 3.0 * ((-1) ** i) for i in range(400)]
    verdict = g.s5_check(points(nets), floor_sd=250.0)
    assert verdict.retire is True and "safety net" in verdict.reason


def test_futility_waited_for_the_50th_session_and_then_moved_with_later_sessions():
    # wide swings keep the safety net quiet; the first 50 average below zero
    nets = [(300.0 if i % 2 == 0 else -310.0) for i in range(49)]
    assert g.s5_check(points(nets), floor_sd=250.0).retire is False
    fifty = [*nets, -310.0]
    verdict = g.s5_check(points(fifty), floor_sd=250.0)
    assert verdict.retire is True and "futility" in verdict.reason
    # one later winning session cannot undo the check made at the 50th
    later = [*fifty, 10_000.0]
    assert g.s5_check(points(later), floor_sd=250.0).retire is True


def _mixed(judged: int, exposed: int) -> list[g.Point]:
    """``judged`` judged sessions, the last ``exposed`` of them with a lot."""
    days = trading_days(judged)
    return [g.Point(d, True, i >= judged - exposed, 5.0 if i >= judged - exposed else 0.0)
            for i, d in enumerate(days)]


def test_an_inactive_rule_was_kept_for_ever():
    verdict = g.s5_check(_mixed(60, 14), floor_sd=250.0)
    assert verdict.retire is True and "inactive" in verdict.reason


def test_a_rule_with_15_exposure_sessions_in_60_judged_was_called_inactive():
    assert g.s5_check(_mixed(60, 15), floor_sd=250.0).retire is False


def test_a_rule_was_called_inactive_before_its_60th_judged_session():
    assert g.s5_check(_mixed(59, 0), floor_sd=250.0).retire is False


def test_a_degraded_session_counted_as_one_of_exposure_or_judged():
    days = trading_days(70)
    degraded = [g.Point(d, False, True, None) for d in days[:60]]
    verdict = g.s5_check(degraded, floor_sd=250.0)
    assert verdict.exposure_sessions == 0 and verdict.judged_sessions == 0
    assert verdict.retire is False                      # nothing was judged, nothing is inactive


def test_a_net_that_was_unknown_entered_the_series_as_a_zero():
    pts = [g.Point(D0, True, True, None), g.Point(D0 + dt.timedelta(days=1), True, True, 4.0)]
    assert g.exposure_series(pts) == [4.0]


# ------------------------------------------------------------------------------------ S6
def _calendar(days, vols):
    return [g.CalendarDay(d, v) for d, v in zip(days, vols, strict=True)]


def _world(n=100, mean=80.0, sd=60.0, seed=3):
    """A hundred exposure sessions with a clear edge, a calendar with a rise then a fall, and
    volatility that cycles through all four quartiles."""
    days = trading_days(n + 25)
    rng = random.Random(seed)
    nets = [rng.gauss(mean, sd) for _ in days]
    closes = {}
    price = 300.0
    for i, d in enumerate(days):
        price += 2.0 if (i // 30) % 2 == 0 else -2.0           # 30 days up, 30 days down
        closes[d] = price
    vols = [0.010 + 0.002 * (i % 4) for i in range(len(days))]
    return days, nets, closes, vols


def _evaluate(days, nets, closes, vols, **over):
    kw = dict(closed_lots=40, look=1, rule_hash="hash-a",
              overnight=True, max_hold_minutes=64800, closes=closes, trading_days=days,
              calendar=_calendar(days, vols), list_c=None, resamples=2000)
    kw["points"] = over.pop("points") if "points" in over else points(nets, days=days)
    kw.update(over)
    return g.s6_evaluate(**kw)


def test_s6_passed_a_real_edge_through_all_the_gates():
    days, nets, closes, vols = _world()
    out = _evaluate(days, nets, closes, vols)
    assert out.result == "pass", out.detail
    assert out.detail["list_c"]["status"] == "not applicable"
    assert "no out-of-sample regime check" in out.detail["list_c"]["statement"]
    assert "drift false proposal 1-2% a window" in out.detail["list_c"]["statement"]


def test_s6_passed_a_mean_that_was_only_positive_in_a_rally():
    # strongly positive in rising stretches, negative in falling ones, positive overall
    days, nets, closes, vols = _world()
    shaped = []
    for i, d in enumerate(days):
        label = g.stretch_label(closes, days, d)
        jitter = nets[i] * 0.05
        shaped.append({"rising": 250.0, "falling": -30.0, None: 120.0}[label] + jitter)
    out = _evaluate(days, shaped, closes, vols)
    rising, falling = out.detail["stretches"]["rising"], out.detail["stretches"]["falling"]
    assert min(rising["sessions"], falling["sessions"]) >= g.STRETCH_MIN_SESSIONS
    assert out.detail["mean_session_net"] > 0.0 and falling["mean"] < 0.0
    assert out.result == "fail" and out.p <= stats.S6_ALPHA_ONE_SIDED
    assert "falling stretch" in out.detail["reasons"][0]


def test_s6_called_a_stretch_with_too_few_sessions_a_pass_or_a_fail():
    # a calendar that only rises: no falling stretch exists
    days, nets, _closes, vols = _world()
    closes = {d: 300.0 + i for i, d in enumerate(days)}
    out = _evaluate(days, nets, closes, vols)
    assert out.result == "stretch_insufficient" and out.final is False
    assert "stretch insufficient" in out.detail["reasons"][0]
    assert out.detail["stretches"]["falling"]["sessions"] < g.STRETCH_MIN_SESSIONS


def test_s6_passed_a_p_above_the_level():
    days, nets, closes, vols = _world(mean=2.0, sd=60.0)
    out = _evaluate(days, nets, closes, vols)
    assert out.result == "fail" and out.p > stats.S6_ALPHA_ONE_SIDED
    assert out.final is False


def test_s6_for_a_rule_flat_by_the_close_ignored_the_volatility_mix():
    # the calmest quartile wins, the other three lose, and the judged sample holds far more calm
    # days than the calendar does: the plain mean is positive, the quartile-weighted one is not
    days, _nets, closes, vols = _world(n=200)
    pts, seen = [], {1: 0, 2: 0, 3: 0}
    for i, (d, v) in enumerate(zip(days, vols, strict=True)):
        jitter = random.Random(i).gauss(0, 5.0)
        if v < 0.0115:
            pts.append(g.Point(d, True, True, 100.0 + jitter))
        else:
            q = round((v - 0.010) / 0.002)
            if seen[q] < 10:
                seen[q] += 1
                pts.append(g.Point(d, True, True, -60.0 + jitter))
    out = _evaluate(days, None, closes, vols, overnight=False, max_hold_minutes=370, points=pts,
                    list_c=g.ListC(mean=5.0, sessions=30))
    mix = out.detail["volatility_quartiles"]
    assert out.detail["mean_session_net"] > 0.0 > mix["weighted_mean"]
    assert out.result == "fail"
    assert any("quartile-weighted" in r for r in out.detail["reasons"])


def test_s6_for_a_rule_flat_by_the_close_called_an_absent_quartile_a_pass():
    # exposure sessions only on calm days; volatile days have no judged exposure session
    days, nets, closes, vols = _world(n=200)
    keep = [i for i, v in enumerate(vols) if v < 0.0130]
    pts = [g.Point(days[i], True, True, nets[i] + 200.0) for i in keep]
    out = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370, points=pts,
                    list_c=g.ListC(mean=5.0, sessions=30))
    mix = out.detail["volatility_quartiles"]
    assert mix["weighted_mean"] is None and mix["quartiles_without_a_judged_session"]
    assert out.result in ("quartile_insufficient", "stretch_insufficient")


def test_s6_for_an_overnight_holder_gated_on_the_volatility_mix():
    days, nets, closes, vols = _world(n=100)
    out = _evaluate(days, nets, closes, vols)
    assert "not a gate for a rule that holds overnight" in out.detail["volatility_quartiles"]["gate"]


def test_s6_for_a_rule_flat_by_the_close_treated_a_list_that_does_not_exist_as_a_pass():
    days, nets, closes, vols = _world(n=100)
    out = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370)
    assert out.result == "pending_list_c" and out.passed is False
    assert "not available: needs T2.4 row 2" in out.detail["list_c"]["statement"]


def test_s6_list_c_with_a_negative_mean_was_not_final():
    days, nets, closes, vols = _world(n=100)
    out = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370,
                    list_c=g.ListC(mean=-3.0, sessions=30))
    assert out.result == "fail" and out.final is True


def test_s6_list_c_with_a_positive_mean_passed():
    days, nets, closes, vols = _world(n=100)
    out = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370,
                    list_c=g.ListC(mean=12.0, sessions=30))
    assert out.result == "pass"


def test_s6_reported_the_arm_gaps_as_gates():
    days, nets, closes, vols = _world(n=100)
    pts = [g.Point(d, True, True, n, paired_s=-50.0, paired_r=-70.0)
           for d, n in zip(days, nets, strict=False)]
    out = _evaluate(days, nets, closes, vols, points=pts)
    assert out.result == "pass"                              # reported, not gates
    assert out.detail["vs_arm_s"] == -50.0 and out.detail["vs_arm_r"] == -70.0
    assert "not gates" in out.detail["arm_note"]


def test_s6_the_same_series_gave_a_different_p_on_another_run():
    days, nets, closes, vols = _world(n=100, mean=15.0)
    a = _evaluate(days, nets, closes, vols)
    b = _evaluate(days, nets, closes, vols)
    assert a.p == b.p
    assert g.seed_for("hash-a", 1) != g.seed_for("hash-a", 2)
    assert g.seed_for("hash-a", 1) == g.seed_for("hash-a", 1)


def test_s6_a_series_that_cannot_support_the_test_was_a_pass():
    days = trading_days(100)
    out = _evaluate(days, [0.0] * 100, {d: 300.0 for d in days}, [0.01] * 100)
    assert out.result == "fail" and "cannot support" in out.detail["reasons"][0]


def test_s6_closed_lot_net_and_the_detectable_effect_were_not_shown():
    days, nets, closes, vols = _world(n=100)
    pts = [g.Point(d, True, True, n, closed_net=n * 0.5) for d, n in zip(days, nets, strict=False)]
    out = _evaluate(days, nets, closes, vols, points=pts, degraded_lots_net=-33.0,
                    trials_total=101)
    assert out.detail["closed_lot_only_mean_session_net"] is not None
    assert out.detail["smallest_detectable_effect"]["effect"] > 0
    assert out.detail["degraded_day_sensitivity"]["net_of_lots_not_counted"] == -33.0
    assert out.detail["deflated_sharpe"]["role"] == "shown, never a gate"


# -------------------------------------------------------------------------- list C and strech
def test_list_c_applied_to_a_rule_that_holds_for_more_than_ten_sessions():
    assert g.list_c_applicable(overnight=False, max_hold_minutes=370) is True
    assert g.list_c_applicable(overnight=True, max_hold_minutes=64800) is False
    assert g.list_c_applicable(overnight=True, max_hold_minutes=14400) is True      # 10 days


def test_a_stretch_was_labelled_from_closes_that_were_not_there():
    days = trading_days(40)
    closes = {d: 300.0 + i for i, d in enumerate(days)}
    assert g.stretch_label(closes, days, days[10]) is None                 # under 21 sessions back
    assert g.stretch_label(closes, days, days[30]) == "rising"
    down = {d: 400.0 - i for i, d in enumerate(days)}
    assert g.stretch_label(down, days, days[30]) == "falling"
    gappy = dict(closes)
    del gappy[days[9]]                                                      # the start close
    assert g.stretch_label(gappy, days, days[30]) is None
    assert g.stretch_label(closes, days, dt.date(2030, 1, 1)) is None


def test_a_stretch_looked_at_the_day_itself_and_not_the_day_before():
    days = trading_days(40)
    closes = {d: 300.0 for d in days}
    closes[days[30]] = 900.0                      # the session's own close must not count
    assert g.stretch_label(closes, days, days[30]) is None


# ------------------------------------------------------------------------------------ S3
def _cand(rule_id, *, origin="claude", status="observed", day=1, exposure=0, p=None):
    return g.SlotCandidate(rule_id, 1, origin, status,
                           dt.datetime(2026, 11, day, 15, 0, tzinfo=dt.UTC), exposure, p)


def test_a_free_slot_went_to_a_waiting_candidate_before_the_best_watched_record():
    # the plan's S3 order: the operator's rules first, then the watched rule with the best record
    # and 30 or more exposure sessions, then by registration date (waiting candidates are in that
    # last tier, not ahead of the watched record)
    order = g.slot_order([
        _cand("watched_good", exposure=40, p=0.01, day=1),
        _cand("a_candidate", status="candidate", day=2),
        _cand("his_rule", origin="operator", status="observed", day=9),
        _cand("watched_new", day=3),
    ])
    assert [c.rule_id for c in order] == ["his_rule", "watched_good", "a_candidate", "watched_new"]


def test_a_waiting_candidate_was_ranked_by_its_registration_date_among_the_rest():
    order = g.slot_order([_cand("late", status="candidate", day=5), _cand("early", day=1),
                          _cand("mid", status="candidate", day=3)])
    assert [c.rule_id for c in order] == ["early", "mid", "late"]


def test_slots_went_to_the_watched_rule_with_the_worse_record():
    order = g.slot_order([
        _cand("worse", exposure=45, p=0.30, day=1),
        _cand("better", exposure=31, p=0.02, day=5),
        _cand("young", exposure=29, p=0.001, day=2),     # under 30 exposure sessions: no record
    ])
    assert [c.rule_id for c in order] == ["better", "worse", "young"]


def test_slot_order_depended_on_the_order_the_list_arrived_in():
    items = [_cand("b", day=2), _cand("a", day=2), _cand("c", day=1)]
    assert [c.rule_id for c in g.slot_order(items)] == [c.rule_id for c in
                                                         g.slot_order(list(reversed(items)))]


# ------------------------------------------------------------------------ reporting words
def test_the_next_judgement_text_promised_a_look_the_canary_had_not_cleared():
    kw = dict(looks_done=0, last_result=None, spent=0, today=dt.date(2027, 3, 1), in_slot=True,
              retired=False)
    assert "at 100 exposure sessions (40 so far)" in g.next_judgement_text(
        exposure_sessions=40, closed_lots=50, canary_ok=True, **kw)
    assert "waiting: 12 closed lots, the floor is 30" in g.next_judgement_text(
        exposure_sessions=100, closed_lots=12, canary_ok=True, **kw)
    assert "canary" in g.next_judgement_text(exposure_sessions=100, closed_lots=50,
                                             canary_ok=False, **kw)
    assert g.next_judgement_text(exposure_sessions=100, closed_lots=50, canary_ok=True,
                                 **kw) == "look 1 is due"
    assert "14 of 14" in g.next_judgement_text(
        exposure_sessions=10, closed_lots=0, canary_ok=True, **{**kw, "spent": 14})
    assert "watched only" in g.next_judgement_text(
        exposure_sessions=10, closed_lots=0, canary_ok=True, **{**kw, "in_slot": False})
    assert "ended" in g.next_judgement_text(
        exposure_sessions=10, closed_lots=0, canary_ok=True,
        **{**kw, "today": dt.date(2028, 1, 3)})


def test_stages_without_inputs_said_pass_instead_of_not_available():
    for stage in ("S1", "S2", "S7"):
        assert g.NOT_AVAILABLE[stage].startswith("not available: needs ")


def test_the_variance_floor_was_lowered_for_a_rule_that_stacks_lots():
    assert g.variance_floor_sd(overnight=True, max_open_lots=1) == 850.0
    assert g.variance_floor_sd(overnight=True, max_open_lots=5) == 1700.0
    assert g.variance_floor_sd(overnight=False, max_open_lots=1) == 250.0


def test_a_session_counted_that_opened_before_the_clock_started():
    # S5 and S6 count a session only if it opens AFTER the instant the rule filled a slot
    start = dt.datetime(2026, 12, 1, 22, 0, tzinfo=dt.UTC)       # 17:00 ET on 1 Dec, after the close
    assert g.session_open_after(dt.date(2026, 12, 1), start) is False
    assert g.session_open_after(dt.date(2026, 12, 2), start) is True
    assert g.session_open_after(dt.date(2026, 12, 5), start) is False       # a Saturday


@pytest.mark.parametrize("vol,expected", [(0.001, 0), (0.0100, 1), (0.0115, 2), (0.5, 3)])
def test_a_volatility_fell_in_the_wrong_quartile(vol, expected):
    assert g.quartile_of(vol, [0.0100, 0.0110, 0.0120]) == expected


def test_list_c_was_bought_for_a_rule_that_showed_nothing():
    days, nets, closes, vols = _world(n=100, mean=90.0)
    strong = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370)
    assert strong.detail["list_c_purchase_due"] is True
    days, nets, closes, vols = _world(n=100, mean=-20.0)
    weak = _evaluate(days, nets, closes, vols, overnight=False, max_hold_minutes=370)
    assert weak.detail["list_c_purchase_due"] is False and weak.detail["t"] < g.SECOND_LOOK_T
    held = _evaluate(days, nets, closes, vols)                  # an overnight holder has no list C
    assert held.detail["list_c_purchase_due"] is False


def test_a_waiting_candidate_with_a_record_was_ranked_among_the_watched_records():
    # the watched tier is for WATCHED rules (status observed): a waiting candidate that happens to
    # have 30 exposure sessions and a p is a candidate, and goes by registration date
    order = g.slot_order([
        _cand("watched_ok", exposure=40, p=0.20, day=5),
        _cand("candidate_with_a_record", status="candidate", exposure=45, p=0.001, day=6),
        _cand("watched_new", day=2),
    ])
    assert [c.rule_id for c in order] == ["watched_ok", "watched_new", "candidate_with_a_record"]
