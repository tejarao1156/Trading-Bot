"""The event study's arithmetic and its refusals, on small synthetic tapes.

Each test is named after the mistake it guards and was proven by reinstating that
mistake and watching the test fail. The tapes are seeded random walks over the real
exchange calendar (``test_event_synthetic_tape``), so a test that names a clock
change or an early close is using the real one.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import re
from pathlib import Path

import numpy as np
import pytest

from tbot.research import event_study as es
from tbot.research import metrics
from tbot.research.event_calendar import AbsentExpected, OtherAnnouncement
from tests.test_event_synthetic_tape import at, make_event, make_tape, trading_days

NOW = dt.datetime(2026, 10, 3, 12, 0, tzinfo=es.ET)
YEAR = trading_days(dt.date(2023, 1, 3), dt.date(2023, 12, 29))


def _day(i: int) -> dt.date:
    return YEAR[i]


def _classify(tape, events, absent=(), others=()):
    sessions = es.sessions_for(tape)
    cache = es.WindowCache(tape)
    recs = es._classify(list(events), list(others), list(absent), tape, cache, sessions)
    return {r.event.label: r for r in recs}


def _control_days(rec) -> list[dt.date]:
    return [es._minute_utc(w.start).astimezone(es.ET).date() for w in rec.minute.controls]


# =========================================================== scenarios (one tape, reused)
@pytest.fixture(scope="module")
def strong():
    """34 CPI-like events at 10:00, every fifth session from the 61st, each with a 40 bp jump."""
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 5 * 34, 5)):
        events.append(make_event("cpi", _day(i), "10:00"))
        jumps[at(_day(i), 10, 0)] = 40.0 if n % 2 else -40.0
    tape = make_tape(YEAR, jumps=jumps)
    return tape, events, es.run_study(tape, events, (), (), as_of=NOW)


@pytest.fixture(scope="module")
def null():
    """The same 34 event days with no jump at all: an ordinary day called an event."""
    events = [make_event("cpi", _day(i), "10:00") for i in range(60, 60 + 5 * 34, 5)]
    tape = make_tape(YEAR, seed=11)
    return es.run_study(tape, events, (), (), as_of=NOW)


@functools.cache
def _real_tape():
    if not es.underlying_slices():
        return None
    return es.load_tape()


# =========================================================== point in time
def test_the_reaction_used_a_bar_that_closed_after_the_horizon():
    """P(k) holds prints up to T+k and none later: a jump in the bar starting at T+15
    belongs to P(16), not to P(15)."""
    day = _day(5)
    t = at(day, 10, 0)
    tape = make_tape(YEAR[:8], sigma_bp=0.0, jumps={t + 15: 100.0})
    w = es.measure_window(tape, t)
    assert w.ok
    assert abs(w.r(15)) < 1e-6
    assert w.r(16) == pytest.approx(100.0, abs=1e-6)


def test_the_price_before_the_event_missed_the_last_print_before_it():
    """P0 is the close of the bar that started at T-1; a jump in that bar is already priced."""
    day = _day(5)
    t = at(day, 10, 0)
    before = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0, jumps={t - 1: 80.0}), t)
    at_t = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0, jumps={t: 80.0}), t)
    assert abs(before.r(1)) < 1e-6 and abs(before.r(60)) < 1e-6
    assert at_t.r(1) == pytest.approx(80.0, abs=1e-6)


def test_a_missing_minute_was_filled_with_a_zero_move_and_not_counted():
    """A minute with no print repeats the last price, is counted, and past 10% is refused."""
    day = _day(5)
    t = at(day, 10, 0)
    two = make_tape(YEAR[:8], sigma_bp=0.0, jumps={t + 3: 50.0}, drop={t + 10, t + 11})
    w = es.measure_window(two, t)
    assert w.ok and w.carried60 == 2
    assert w.r(9) == pytest.approx(50.0, abs=1e-6) == pytest.approx(w.r(11), abs=1e-6)
    seven = make_tape(YEAR[:8], sigma_bp=0.0, drop={t + k for k in range(10, 17)})
    refused = es.measure_window(seven, t)
    assert refused.status == "TOO_MANY_CARRIED" and refused.carried60 == 7
    six = make_tape(YEAR[:8], sigma_bp=0.0, drop={t + k for k in range(10, 16)})
    assert es.measure_window(six, t).ok
    quiet = make_tape(YEAR[:8], sigma_bp=0.0, drop={t + 2})
    assert es.measure_window(quiet, t).status == "NO_PRINT_IN_FIRST_5"


def test_a_stale_start_price_was_taken_as_the_price_at_the_event():
    day = _day(5)
    t = at(day, 10, 0)
    old = make_tape(YEAR[:8], sigma_bp=0.0, drop={t - k for k in range(1, 21)})
    assert es.measure_window(old, t).status == "STALE_START"
    recent = make_tape(YEAR[:8], sigma_bp=0.0, drop={t - k for k in range(1, 4)})
    assert es.measure_window(recent, t).ok


def test_a_window_that_ran_off_the_end_of_the_tape_was_measured():
    tape = make_tape(YEAR[:3], sigma_bp=0.0)
    assert es.measure_window(tape, at(YEAR[2], 19, 0)).status == "TAPE_ENDS"
    assert es.measure_window(tape, at(YEAR[2], 10, 0)).ok


def test_a_step_after_plus_60_ignored_a_gap_in_minutes_60_to_120():
    day = _day(5)
    t = at(day, 10, 0)
    gappy = make_tape(YEAR[:8], sigma_bp=0.0, drop={t + k for k in range(70, 80)})
    w = es.measure_window(gappy, t)
    assert w.ok and not w.late_ok
    assert es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0), t).late_ok


def test_the_market_date_of_the_tape_edge_was_taken_in_utc():
    """A last print at 21:34 Eastern is 01:34 UTC the next day."""
    tape, _, _ = es.build_tape([at(dt.date(2023, 6, 5), 21, 34)], [1.0], [1.0], [1.0], [1.0],
                               [1.0])
    assert es._minute_utc(int(tape.minute[0])).date() == dt.date(2023, 6, 6)
    assert tape.last_date == dt.date(2023, 6, 5) == tape.first_date


def test_the_tape_slices_overlap_double_counted_minutes():
    tape, dups, conflicts = es.build_tape([10, 20, 20, 30, 30], [1, 2, 2, 3, 3.5],
                                          [1, 2, 2, 3, 3.5], [1, 2, 2, 3, 3.5],
                                          [1, 2, 2, 3, 3.5], [5, 6, 6, 7, 7])
    assert list(tape.minute) == [10, 20, 30]
    assert dups == 2 and conflicts == 1
    assert list(tape.close) == [1, 2, 3]            # the first slice's bar is the one kept


# =========================================================== days, splits, the anchors
def test_a_split_night_was_measured_as_a_gap():
    """The tape is not split-adjusted: an overnight ratio near 5 is a split, not a gap."""
    days = YEAR[:120]
    split_day = days[50]
    tape = make_tape(days, splits={split_day: 5.0})
    sessions = es.sessions_for(tape)
    assert es.measure_day(tape, sessions, split_day).status == "SPLIT_NIGHT"
    assert es.measure_day(tape, sessions, days[51]).ok
    _, splits = es._tape_quality(tape, sessions)
    assert splits == [split_day.isoformat()]
    # never in a control pool: the largest control gap is an ordinary one
    target = es.measure_day(tape, sessions, days[90])
    controls = es._day_controls(tape, sessions, target, frozenset(), {})
    assert controls and max(abs(c.gap_bp) for c in controls) < 1000
    assert all(c.day != split_day for c in controls)
    # and an event that reacts on the split day carries no gap statistic
    event = make_event("earnings", days[49], "16:05")
    rec = _classify(tape, [event])[event.label]
    assert rec.day_reason == "SPLIT_NIGHT" and rec.day is None


def test_a_monday_gap_was_compared_with_midweek_gaps():
    """A gap over a weekend is a different statistic from one over a night."""
    days = YEAR
    tape = make_tape(days)
    sessions = es.sessions_for(tape)
    monday = next(d for d in reversed(days) if d.weekday() == 0)
    target = es.measure_day(tape, sessions, monday)
    assert target.multi_night
    controls = es._day_controls(tape, sessions, target, frozenset(), {})
    assert len(controls) == es.CONTROL_LOOKBACK
    assert all(c.multi_night for c in controls)
    tuesday = next(d for d in reversed(days)
                   if d.weekday() == 1 and (d - sessions.previous(d)).days == 1)
    mid = es._day_controls(tape, sessions, es.measure_day(tape, sessions, tuesday),
                           frozenset(), {})
    assert not any(c.multi_night for c in mid)


def test_the_close_to_close_used_an_after_hours_print_for_the_close():
    """The anchors are the 15:59 print against the previous 15:59 print, not 19:59."""
    d0, d1 = YEAR[10], YEAR[11]
    jumps = {at(d0, 10, 0): 100.0, at(d0, 17, 0): 200.0, at(d1, 11, 0): -500.0}
    tape = make_tape(YEAR[:14], sigma_bp=0.0, jumps=jumps)
    got = es.close_to_close_pct(tape, d1)
    assert got == pytest.approx((np.exp(-0.03) - 1.0) * 100.0, abs=1e-6)
    day = es.measure_day(tape, es.sessions_for(tape), d1)
    assert day.cc_bp == pytest.approx(-300.0, abs=1e-6)
    assert day.gap_bp == pytest.approx(200.0, abs=1e-6)        # the after-hours move is the gap
    assert day.oc_bp == pytest.approx(-500.0, abs=1e-6)


def test_the_four_deliveries_mornings_do_not_match_the_one_october_study():
    """Close to close on the four verified days reproduces the 1 Oct figures to 1 bp."""
    loaded = _real_tape()
    if loaded is None:
        pytest.skip("the real one-minute cache is not on this machine")
    for day, reference in es.ANCHORS:
        got = es.close_to_close_pct(loaded.tape, day)
        assert got is not None, day
        assert abs(got - reference) * 100.0 < 1.0, (day, got, reference)
    assert {-5.11, -2.57, -5.43, -7.63} == {r for _, r in es.ANCHORS}


def test_the_real_tape_split_nights_were_left_in_a_gap_statistic():
    loaded = _real_tape()
    if loaded is None:
        pytest.skip("the real one-minute cache is not on this machine")
    sessions = es.sessions_for(loaded.tape)
    _, splits = es._tape_quality(loaded.tape, sessions)
    assert splits == ["2020-08-31", "2022-08-25"]


# =========================================================== controls
def test_controls_included_a_day_with_another_event():
    event = make_event("cpi", _day(100), "10:00")
    fomc_in_window = make_event("fomc", _day(95), "14:00")
    earnings = make_event("earnings", _day(90), "16:05")
    tape = make_tape(YEAR)
    rec = _classify(tape, [event, fomc_in_window, earnings])[event.label]
    days = _control_days(rec)
    assert _day(95) not in days and _day(90) not in days
    # the session AFTER an earnings release reacts to it, so it is not an ordinary day either
    assert _day(91) not in days
    assert _day(99) in days and _day(94) in days


def test_the_session_after_an_expected_release_that_never_came_was_a_control_day():
    event = make_event("cpi", _day(100), "10:00")
    absent = AbsentExpected("jobs", "2023-05", _day(97), None, "NOT_PUBLISHED")
    other = OtherAnnouncement(dt.datetime.combine(_day(92), dt.time(10, 0), tzinfo=es.ET),
                              "FOMC framework", "https://synthetic.test/x", "")
    rec = _classify(make_tape(YEAR), [event], [absent], [other])[event.label]
    days = _control_days(rec)
    assert _day(97) not in days and _day(92) not in days
    assert _day(98) in days


def test_controls_read_a_session_that_had_not_happened_yet():
    """Previous, never later: the controls are exactly the sessions just before the event."""
    idx = 100
    event = make_event("cpi", _day(idx), "10:00")
    other = make_event("fomc", _day(95), "14:00")
    tape = make_tape(YEAR)                  # the tape runs on to the end of the year
    rec = _classify(tape, [event, other])[event.label]
    days = _control_days(rec)
    assert days and max(days) < _day(idx)
    expected = [d for d in YEAR[idx - es.CONTROL_LOOKBACK:idx] if d != _day(95)]
    assert sorted(days) == expected


def test_controls_included_an_early_close_session():
    """13:00 closes (day after Thanksgiving) have no 14:00 to compare a 14:00 event with."""
    early = dt.date(2023, 11, 24)
    assert early in YEAR
    i = YEAR.index(early) + 8
    event = make_event("fomc", _day(i), "14:00")
    rec = _classify(make_tape(YEAR), [event])[event.label]
    assert early not in _control_days(rec)
    assert dt.date(2023, 11, 22) in _control_days(rec)


def test_a_control_pool_below_twenty_was_used():
    event = make_event("cpi", _day(10), "10:00")          # only ten sessions of history
    rec = _classify(make_tape(YEAR[:30]), [event])[event.label]
    assert rec.minute_reason == "UNMATCHED" and rec.minute is None


def test_a_control_with_an_unmeasurable_window_stood_in_for_an_ordinary_day():
    t = lambda i: at(_day(i), 10, 0)                   # noqa: E731
    drop = {t(i) + k for i in range(70, 100) for k in (1, 2)}      # 30 of the 40 controls
    event = make_event("cpi", _day(100), "10:00")
    rec = _classify(make_tape(YEAR, drop=drop), [event])[event.label]
    assert rec.minute_reason == "UNMATCHED"
    ok = _classify(make_tape(YEAR), [event])[event.label]
    assert ok.minute is not None and len(ok.minute.controls) == es.CONTROL_LOOKBACK


# =========================================================== collisions and exclusions
def test_two_events_on_one_morning_were_counted_as_independent():
    d = _day(100)
    deliveries = make_event("deliveries", d, "09:00", relation="pre_market")
    jobs = make_event("jobs", d, "08:30")
    lone = make_event("cpi", _day(120), "08:30")
    tape = make_tape(YEAR)
    recs = _classify(tape, [deliveries, jobs, lone])
    assert recs[deliveries.label].minute_reason == "COLLISION"
    assert recs[jobs.label].minute_reason == "COLLISION"
    assert recs[deliveries.label].day_reason == "COLLISION"
    assert recs[lone.label].minute_reason is None
    assert jobs.label in recs[deliveries.label].collision[0]
    result = es.run_study(tape, [deliveries, jobs, lone], (), (), as_of=NOW)
    listed = result["kinds"]["deliveries"]["collisions"]
    assert len(listed) == 1 and "jobs" in listed[0]["with"][0].lower()
    assert result["kinds"]["deliveries"]["counts"]["minute_level"]["excluded"] == {
        "COLLISION": 1}


def test_a_collision_within_twenty_four_hours_of_another_date_was_missed():
    """Earnings at 16:05 and a jobs report at 08:30 the next morning share a reaction."""
    earn = make_event("earnings", _day(100), "16:05")
    jobs = make_event("jobs", _day(101), "08:30")
    far = make_event("cpi", _day(130), "08:30")
    hit = es.find_collisions([earn, jobs, far])
    assert set(hit) == {earn, jobs}
    # 14:00 on one day and 08:30 the next: different dates, different reacting sessions,
    # 18.5 hours apart -- only the 24-hour rule ties them
    fomc = make_event("fomc", _day(110), "14:00")
    jobs_next = make_event("jobs", _day(111), "08:30")
    assert set(es.find_collisions([fomc, jobs_next])) == {fomc, jobs_next}
    jobs_later = make_event("jobs", _day(112), "15:00")
    assert es.find_collisions([fomc, jobs_later]) == {}
    # time unknown: the shared reacting session alone is enough
    unknown = make_event("deliveries", _day(140), None, relation="pre_market")
    cpi = make_event("cpi", _day(140), "08:30")
    assert set(es.find_collisions([unknown, cpi])) == {unknown, cpi}
    # no clock on the first, so only the shared reacting session can tie them: after the close
    # on day 120 reacts on day 121, which is the CPI's own date
    after = make_event("earnings", _day(120), None, relation="after_close_expected")
    cpi_next = make_event("cpi", _day(121), "08:30")
    assert set(es.find_collisions([after, cpi_next])) == {after, cpi_next}
    a_week_apart = [make_event("cpi", _day(150), "08:30"), make_event("fomc", _day(155), "14:00")]
    assert es.find_collisions(a_week_apart) == {}


def test_a_scheduled_release_that_has_not_happened_entered_a_statistic():
    tape = make_tape(YEAR)
    future = make_event("fomc", _day(100), "14:00", status="NOT_YET_HELD")
    rec = _classify(tape, [future])[future.label]
    assert rec.minute_reason == rec.day_reason == "NOT_YET_HELD"
    outside = make_event("cpi", dt.date(2022, 1, 12), "08:30")
    assert _classify(tape, [outside])[outside.label].minute_reason == "OUTSIDE_TAPE"


def test_a_delayed_release_entered_the_statistics():
    moved = make_event("cpi", _day(100), "08:30", delayed_from=_day(95))
    rec = _classify(make_tape(YEAR), [moved])[moved.label]
    assert rec.minute_reason == rec.day_reason == "DELAYED"


def test_an_event_with_no_sourced_minute_entered_a_minute_statistic():
    """Day-level only: a row with no minute has a reacting session and no clock."""
    tape = make_tape(YEAR)
    row = make_event("deliveries", _day(100), None, relation="pre_market")
    rec = _classify(tape, [row])[row.label]
    assert rec.minute_reason == "TIME_UNKNOWN" and rec.minute is None
    assert rec.day_reason is None and rec.day is not None and rec.day.session == _day(100)
    after = make_event("earnings", _day(120), None, relation="after_close_expected")
    got = _classify(tape, [after])[after.label]
    assert got.day is not None and got.day.session == _day(121)
    unknown = make_event("deliveries", _day(130), None, relation="unknown_close_relation")
    assert _classify(tape, [unknown])[unknown.label].day_reason == "REACTION_SESSION_UNKNOWN"


def test_an_unscheduled_sunday_cut_entered_the_minute_level():
    sunday = dt.date(2023, 3, 12)
    cut = make_event("fomc", sunday, "17:00", unscheduled=True)
    tape = make_tape(YEAR)
    rec = _classify(tape, [cut])[cut.label]
    assert rec.minute_reason == "NO_SESSION_AT_RELEASE"
    assert rec.day_reason is None or rec.day_reason == "UNMATCHED"   # Monday 13 Mar reacts


def test_exclusions_plus_eligible_equal_the_calendar_rows(strong):
    _, events, result = strong
    for block in result["kinds"].values():
        for level in ("minute_level", "day_level"):
            c = block["counts"][level]
            assert c["eligible"] + sum(c["excluded"].values()) == c["calendar_rows"]
    assert result["kinds"]["cpi"]["counts"]["minute_level"]["eligible"] == len(events)


# =========================================================== the floor, Holm, halves
def test_a_sample_below_the_floor_was_reported_as_a_finding():
    """n under the floor carries no p-value, no number and never the word finding."""
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 5 * 12, 5)):
        events.append(make_event("cpi", _day(i), "10:00"))
        jumps[at(_day(i), 10, 0)] = 40.0 if n % 2 else -40.0
    result = es.run_study(make_tape(YEAR, jumps=jumps), events, (), (), as_of=NOW)
    tests = {t["id"]: t for t in result["preregistered"]["tests"]}
    for name in ("cpi.P1", "cpi.P2", "cpi.P3"):
        t = tests[name]
        assert t["n"] == 12 and t["label"] == "INSUFFICIENT"
        assert t["raw_p"] is None and t["adjusted_p"] is None and t["z"] is None
    ml = result["kinds"]["cpi"]["minute_level"]
    for cell in (ml["horizons"]["15"], ml["horizons"]["5"], ml["range_30_minutes"],
                 ml["continuation"], ml["volume_first_5_minutes"]):
        assert cell["label"] == "INSUFFICIENT" and cell["n"] == 12
        assert set(cell) <= {"n", "label", "floor", "preregistered"}
    assert ml["decay"]["steps"] == [] and ml["decay"]["settled_at_minute"] is None
    assert "FINDING" not in json.dumps(result)


def test_the_floor_was_retyped(monkeypatch):
    """The floor is the repository's, imported: moving it moves every label."""
    assert es.MIN_SAMPLE is metrics.MIN_SAMPLE or es.MIN_SAMPLE == metrics.MIN_SAMPLE
    # the same value typed again would pass every behavioural check; the source must import it
    source = Path(es.__file__).read_text()
    assert re.search(r"^from tbot\.research\.metrics import[^\n]*\bMIN_SAMPLE\b", source, re.M)
    assert not re.search(r"^\s*MIN_SAMPLE\s*[:=]", source, re.M)
    assert es.label_for(es.MIN_SAMPLE - 1) == "INSUFFICIENT"
    assert es.label_for(es.MIN_SAMPLE) == "DESCRIPTION"
    monkeypatch.setattr(es, "MIN_SAMPLE", 10)
    assert es.label_for(9) == "INSUFFICIENT" and es.label_for(10) == "DESCRIPTION"
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 5 * 12, 5)):
        events.append(make_event("cpi", _day(i), "10:00"))
        jumps[at(_day(i), 10, 0)] = 40.0 if n % 2 else -40.0
    result = es.run_study(make_tape(YEAR, jumps=jumps), events, (), (), as_of=NOW)
    assert result["parameters"]["sample_floor"] == 10
    p1 = next(t for t in result["preregistered"]["tests"] if t["id"] == "cpi.P1")
    assert p1["label"] != "INSUFFICIENT" and p1["raw_p"] is not None
    five = result["kinds"]["cpi"]["minute_level"]["horizons"]["5"]
    assert five["label"] != "INSUFFICIENT" and five["premium"] is not None


def test_holm_was_not_applied_across_the_family():
    adj = es.holm_adjust({"a": 0.01, "b": 0.04, "c": 0.03})
    assert adj == {"a": pytest.approx(0.03), "c": pytest.approx(0.06), "b": pytest.approx(0.06)}
    withnone = es.holm_adjust({"a": 0.01, "b": None, "c": 0.5})
    assert withnone["b"] is None
    assert withnone["a"] == pytest.approx(0.03) and withnone["c"] == pytest.approx(1.0)
    assert es.holm_adjust({"x": 0.9})["x"] == 0.9
    assert all(v <= 1.0 for v in es.holm_adjust({"a": 0.6, "b": 0.7}).values())


def _entry(i: int, p: float | None, halves: list[int] | None = None,
           n: int = 40, direction: int = 1) -> dict:
    ident = es.FAMILY[i]
    kind, number = ident.split(".P")
    e = {"id": ident, "kind": kind, "test": f"P{number}", "description": "x", "n": n,
         "floor": 30, "z": None, "raw_p": None, "adjusted_p": None, "halves": None,
         "label": "INSUFFICIENT"}
    if p is not None:
        e.update(z=3.0, raw_p=p, label="DESCRIPTION", direction=direction,
                 halves=[{"n": n // 2, "sign": s} for s in (halves or [1, 1])])
    return e


def test_fifteen_tests_were_each_judged_at_point_oh_five():
    """One raw p of 0.01 among fifteen is a raw hit and a Holm miss (0.15)."""
    family = [_entry(0, 0.01)] + [_entry(i, None) for i in range(1, 15)]
    es._finalize_family(family)
    assert family[0]["adjusted_p"] == pytest.approx(0.15)
    assert family[0]["label"] == "DESCRIPTION"
    several = [_entry(i, 0.0001) for i in range(3)] + [_entry(i, None) for i in range(3, 15)]
    es._finalize_family(several)
    assert [e["label"] for e in several[:3]] == ["FINDING"] * 3
    # 15 x 1e-4, then 14 x 1e-4 and 13 x 1e-4 are raised to the running maximum
    assert [e["adjusted_p"] for e in several[:3]] == [pytest.approx(0.0015)] * 3


def test_the_family_in_the_docstring_was_not_the_family_computed(strong):
    in_doc = set(re.findall(r"\b(?:deliveries|earnings|fomc|cpi|jobs)\.P[123]\b",
                            es.__doc__ or ""))
    computed = {t["id"] for t in strong[2]["preregistered"]["tests"]}
    assert in_doc == computed == set(es.FAMILY)
    assert len(computed) == 15 == strong[2]["preregistered"]["family_size"]
    assert strong[2]["preregistered"]["method"] == "Holm"


def test_a_finding_that_flipped_sign_between_halves_was_kept():
    flipped = [_entry(0, 0.00001, halves=[1, -1])] + [_entry(i, None) for i in range(1, 15)]
    es._finalize_family(flipped)
    assert flipped[0]["adjusted_p"] < 0.05
    assert flipped[0]["label"] == "DESCRIPTION" and "not a finding" in flipped[0]["note"]
    steady = [_entry(0, 0.00001, halves=[1, 1])] + [_entry(i, None) for i in range(1, 15)]
    es._finalize_family(steady)
    assert steady[0]["label"] == "FINDING"
    zero = [_entry(0, 0.00001, halves=[1, 0])] + [_entry(i, None) for i in range(1, 15)]
    es._finalize_family(zero)
    assert zero[0]["label"] == "DESCRIPTION"
    against = [_entry(0, 0.00001, halves=[-1, -1], direction=1)] + [
        _entry(i, None) for i in range(1, 15)]
    es._finalize_family(against)
    assert against[0]["label"] == "DESCRIPTION"


def test_a_finding_with_a_half_below_the_half_floor_was_kept():
    thin = [_entry(0, 0.00001, n=20)] + [_entry(i, None) for i in range(1, 15)]
    thin[0]["halves"] = [{"n": 5, "sign": 1}, {"n": 15, "sign": 1}]
    es._finalize_family(thin)
    assert thin[0]["label"] == "DESCRIPTION"


# =========================================================== end to end
def test_an_event_with_a_real_jump_was_not_called_an_ordinary_day(strong):
    _, events, result = strong
    ml = result["kinds"]["cpi"]["minute_level"]
    assert ml["n"] == len(events) == 34
    p1 = ml["horizons"]["15"]
    assert p1["label"] == "FINDING" and p1["preregistered"] == "cpi.P1"
    assert p1["premium"] > 3 and p1["interval90"][0] > 1
    assert ml["range_30_minutes"]["label"] == "FINDING"
    tests = {t["id"]: t for t in result["preregistered"]["tests"]}
    assert tests["cpi.P1"]["adjusted_p"] < 1e-6 and tests["cpi.P1"]["label"] == "FINDING"
    assert tests["cpi.P3"]["label"] == "DESCRIPTION"          # the jumps were not continued
    # every other kind has no event: insufficient, never a finding
    assert all(t["label"] == "INSUFFICIENT" for k, t in tests.items() if not k.startswith("cpi"))
    assert result["kinds"]["cpi"]["minute_level"]["horizons"]["1"]["median_signed_bp"] is not None


def test_an_ordinary_day_was_called_an_event(null):
    tests = {t["id"]: t for t in null["preregistered"]["tests"]}
    for name in ("cpi.P1", "cpi.P2", "cpi.P3"):
        assert tests[name]["label"] == "DESCRIPTION", name
        assert abs(tests[name]["z"]) < 3.0
        assert tests[name]["adjusted_p"] > 0.05
    p1 = null["kinds"]["cpi"]["minute_level"]["horizons"]["15"]
    assert 0.5 < p1["premium"] < 2.0


def test_a_rerun_with_the_same_inputs_gave_a_different_interval(strong):
    tape, events, first = strong
    again = es.run_study(tape, events, (), (), as_of=NOW)
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)


def test_the_result_carried_a_nan_into_the_json(strong):
    """A tape with no noise makes every control median zero: a ratio of zero over zero."""
    json.dumps(strong[2], allow_nan=False)
    flat_events = [make_event("cpi", _day(i), "10:00") for i in range(60, 60 + 5 * 34, 5)]
    flat = es.run_study(make_tape(YEAR, sigma_bp=0.0,
                                  jumps={at(e.release_date, 10, 0): 25.0 for e in flat_events}),
                        flat_events, (), (), as_of=NOW)
    text = json.dumps(flat, allow_nan=False)
    cell = flat["kinds"]["cpi"]["minute_level"]["horizons"]["15"]
    assert cell["premium"] is None and cell["interval90"] is None
    assert "NaN" not in text and "Infinity" not in text
    assert es._num(float("nan")) is None and es._num(float("inf")) is None
    assert es._num(float("-inf")) is None and es._num(None) is None


def test_the_decay_curve_lost_its_last_slice(strong):
    dec = strong[2]["kinds"]["cpi"]["minute_level"]["decay"]
    assert dec["label"] == "DESCRIPTION" and len(dec["steps"]) == 24
    assert {s["n"] for s in dec["steps"]} == {dec["n"]}
    assert dec["steps"][0]["minute"] == 5 and dec["steps"][-1]["minute"] == 120
    # the 40 bp jump lands in the first slice; later slices are ordinary
    assert dec["steps"][0]["premium"] > 3
    assert dec["first_at_or_below_minute"] is not None


def test_a_decay_step_used_events_the_other_steps_could_not_measure():
    """Late slices need clean minutes 60 to 120 on the controls too. Where the controls of
    the later events are gappy there, those events drop out of the late steps; the curve
    must then be ONE sample (the events measurable at every step), not 24 different ones."""
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 5 * 34, 5)):
        events.append(make_event("cpi", _day(i), "10:00"))
        jumps[at(_day(i), 10, 0)] = 40.0 if n % 2 else -40.0
    event_days = {e.release_date for e in events}
    gaps = {at(d, 10, 0) + k for d in YEAR[190:225] if d not in event_days
            for k in range(100, 112)}
    result = es.run_study(make_tape(YEAR, jumps=jumps, drop=gaps), events, (), (),
                          as_of=NOW)
    dec = result["kinds"]["cpi"]["minute_level"]["decay"]
    ml_n = result["kinds"]["cpi"]["minute_level"]["n"]
    assert ml_n == 34 and dec["n"] < ml_n, "the gaps should have cost the curve some events"
    assert {s["n"] for s in dec["steps"]} == {dec["n"]}


def test_the_decay_settled_before_it_stayed_settled():
    def pad(head, fill=1.0):
        return head + [fill] * (len(es.DECAY_STEPS) - len(head))

    assert es._settled_at(pad([3.0, 1.0, 2.0, 1.2, 1.1])) == 20
    assert es._first_at_or_below(pad([3.0, 1.0, 2.0, 1.2, 1.1])) == 10
    assert es._settled_at(pad([None, 1.0])) == 10          # a missing slice resets, then settles
    assert es._settled_at(pad([3.0], fill=3.0)) is None
    assert es._settled_at(pad([1.25], fill=1.25)) == 5 and es._settled_at(pad([1.26])) == 10
    assert es._settled_at(pad([1.0] * 23 + [1.26])) is None   # a late relapse leaves it unsettled


def test_the_continuation_compared_the_wrong_two_prices():
    """Continuation is sign r(5) against sign (P(35) - P(5))."""
    day = _day(5)
    t = at(day, 10, 0)
    keeps = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0,
                                        jumps={t + 1: 30.0, t + 10: 30.0}), t)
    fades = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0,
                                        jumps={t + 1: 30.0, t + 10: -30.0}), t)
    late = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0,
                                       jumps={t + 1: 30.0, t + 40: -30.0}), t)
    flat = es.measure_window(make_tape(YEAR[:8], sigma_bp=0.0, jumps={t + 1: 30.0}), t)
    assert es._cont_flags(keeps) == 1.0
    assert es._cont_flags(fades) == 0.0
    assert es._cont_flags(late) is None                                  # +40 is after P(35)
    assert es._cont_flags(flat) is None                                  # nothing after: flat


def test_the_events_after_hours_leg_was_measured_from_the_wrong_print():
    """Earnings: after-hours r from the release minute; the gap from the 15:59 close."""
    events, jumps = [], {}
    for i in range(60, 60 + 4 * 40, 4):
        d = _day(i)
        events.append(make_event("earnings", d, "16:05"))
        jumps[at(d, 16, 5)] = 30.0               # the after-hours reaction
        jumps[at(_day(i + 1), 4, 0)] = 50.0      # the overnight move into the next open
    tape = make_tape(YEAR, sigma_bp=0.0, jumps=jumps)
    result = es.run_study(tape, events, (), (), as_of=NOW)
    legs = result["kinds"]["earnings"]["earnings_legs"]
    assert legs["after_hours_r5"]["median_bp"] == pytest.approx(30.0, abs=0.01)
    assert legs["after_hours_r30"]["n"] == 40
    assert legs["gap_last_regular_print_to_next_open"]["median_bp"] == pytest.approx(
        80.0, abs=0.01)
    assert legs["open_to_close"]["median_bp"] == pytest.approx(0.0, abs=0.01)
    cont = legs["gap_continues_the_after_hours_direction"]
    assert cont["share"] == 1.0 and cont["n"] >= 30 and cont["wilson95"][0] > 0.8
    assert legs["note"] == es.NOT_PREREGISTERED


def test_a_day_level_event_was_compared_with_the_wrong_session():
    """An after-close release is judged on the NEXT session's gap, not its own day's."""
    events, jumps = [], {}
    for i in range(60, 60 + 4 * 40, 4):
        d = _day(i)
        events.append(make_event("earnings", d, "16:05"))
        jumps[at(_day(i + 1), 4, 0)] = 400.0
    result = es.run_study(make_tape(YEAR, jumps=jumps), events, (), (), as_of=NOW)
    cells = result["kinds"]["earnings"]["day_level"]["all"]["cells"]
    assert cells["gap_bp"]["label"] == "DESCRIPTION" and cells["gap_bp"]["premium"] > 5
    assert cells["open_to_close_bp"]["premium"] < 2.5
    assert result["kinds"]["earnings"]["day_level"]["all"]["note"] == es.NOT_PREREGISTERED


def test_the_bots_existing_window_was_compared_to_the_wrong_event_time(strong):
    fw = strong[2]["kinds"]["cpi"]["facing_existing_window"]
    assert fw["existing_window"]["before_minutes"] == 30
    assert fw["existing_window"]["after_minutes"] == 30
    assert fw["sentence"] == "measured; not a recommendation"
    share = fw["excess_share_inside_window"]
    assert share is not None and 0.5 < share <= 1.0       # the jump is in the first slice


def test_the_excess_after_the_bots_window_was_counted_as_inside_it():
    """A reaction that lands 36 minutes after the release is outside a 30-minute window."""
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 5 * 34, 5)):
        events.append(make_event("cpi", _day(i), "10:00"))
        jumps[at(_day(i), 10, 0) + 36] = 40.0 if n % 2 else -40.0
    result = es.run_study(make_tape(YEAR, jumps=jumps), events, (), (), as_of=NOW)
    fw = result["kinds"]["cpi"]["facing_existing_window"]
    assert fw["existing_window"]["after_minutes"] == 30
    assert fw["excess_share_inside_window"] is not None
    assert fw["excess_share_inside_window"] < 0.5


def test_a_failed_write_left_half_a_file_or_a_temp_file(tmp_path, monkeypatch):
    """The old file survives a failed write, and no temp file is left behind."""
    target = tmp_path / "event_study.json"
    es.write_text_atomically(target, "old")
    assert target.read_text() == "old" and (target.stat().st_mode & 0o777) == 0o644

    def boom(fd):
        raise OSError("disk full")

    monkeypatch.setattr(es.os, "fsync", boom)
    with pytest.raises(OSError, match="disk full"):
        es.write_text_atomically(target, "new and longer text")
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["event_study.json"]
    monkeypatch.undo()
    es.write_text_atomically(target, "newer")
    assert target.read_text() == "newer"
