"""Fix round of the take-profit shadow (option A, 26-27 Nov 2026), after the adversarial review of `f96ea1b7`.

The review found no code defect. It found that twelve lines of the pre-registered rule and of the rule formulas could change with no test failing, and
that the report printed a figure of one session with no "insufficient" and no standard error. Each test below is named after the mistake it catches;
the first group passes on the code of `f96ea1b7` BY DESIGN (the code was right, the line was unguarded) and fails with the review's mutant put back;
the second group failed on `f96ea1b7` for the reason it names.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import math
from types import SimpleNamespace

import pytest

from tbot.research import stop_pair as sp
from tbot.research import take_profit_shadow as tps
from tbot.research import what_if_ladder as wl
from tests import test_take_profit_shadow_review as review_tests
from tests._take_profit_shadow_support import (
    FULL,
    at,
    closes_bars,
    finals_for,
    lot,
    row,
)
from tests.test_take_profit_shadow_decision import RIVALS, RULE, _build, fifteen, rec, sessions
from tests.test_take_profit_shadow_rules import inputs

T = at(FULL, 10, 0)


# =========================================================== the pre-registered rule: lines that nothing guarded (A07, A08, A13)
def test_a_record_that_was_not_counted_was_counted_by_the_decision():
    """`decision` must read `counted` itself: a record of a degraded, STALE or unread-quality session (`counted` False, or not the boolean True) never
    enters the sessions, whatever its numbers say. Fifteen counted sessions that meet the rule, and a sixteenth record that is not counted with a
    huge loss on a trend day: still fifteen sessions and still a bound of 5.0."""
    recs = fifteen(trend=10)
    extra = sessions(16)[15]
    recs[extra] = rec(extra, "trend", g=-500.0, real=-500.0, counted=False)
    d = tps.decision(recs, RULE["reachable"])
    assert (d.counted, d.status, d.bound) == (15, "meets", 5.0), "an uncounted record changed the decision"
    short = {day: rec(day, "trend" if i < 7 else "choppy") for i, day in enumerate(sessions(14))}
    short[extra] = rec(extra, "choppy", g=9.0, counted=False)
    assert tps.decision(short, RULE["reachable"]).status == "not_yet", "an uncounted record was the fifteenth session"
    for not_true in ("yes", 1, None):
        odd = dict(fifteen(trend=10))
        odd[extra] = rec(extra, "trend", g=-500.0)
        odd[extra]["counted"] = not_true
        assert tps.decision(odd, RULE["reachable"]).counted == 15, f"counted={not_true!r} is not the boolean True"


def test_a_tie_on_the_trend_days_beat_15_percent():
    """(b) needs a mean above zero on the trend days: a rule that ties the control on every trend day does not beat it there (the tie on the choppy
    days is `test_a_rule_that_tied_on_every_choppy_day_beat_15_percent`)."""
    recs = {day: rec(day, "trend" if i < 10 else "choppy", g=0.0 if i < 10 else 3.0) for i, day in enumerate(sessions(15))}
    d = tps.decision(recs, RULE["reachable"])
    assert d.mean_trend == 0.0 and d.status == "fails" and "b" in d.failed


def test_the_bound_was_taken_over_the_trend_sessions_only():
    """(d) is the 90% lower bound of the g of ALL the counted sessions. Ten trend sessions at +3 and five choppy ones (one +200, four -30) have a mean
    above zero on both kinds of day, a bound over the trend days alone of +3.0, and a bound over all fifteen under zero: the rule fails (d)."""
    g = {}
    for i, day in enumerate(sessions(15)):
        g[day] = 3.0 if i < 10 else (200.0 if i == 10 else -30.0)
    recs = {day: rec(day, "trend" if i < 10 else "choppy", g=g[day]) for i, day in enumerate(sessions(15))}
    trend_only = tps.bootstrap_bound([3.0] * 10, "reachable")
    over_all = tps.bootstrap_bound(list(g.values()), "reachable")
    assert trend_only == 3.0 and over_all <= 0.0, "the scenario no longer separates the two bounds"
    d = tps.decision(recs, RULE["reachable"])
    assert d.mean_trend > 0 and d.mean_choppy > 0
    assert d.bound == over_all and d.status == "fails" and d.failed == ("d",)


def test_the_bootstrap_seed_was_not_the_one_the_entry_states():
    """The seed is the first 4 bytes of `sha256("tp-shadow-A1|<rule id>")`: two literal bounds of one list, pinned. The values are not whole numbers on
    purpose: a mean of whole numbers over fifteen sessions moves in steps of 1/15, and two seeds then give the same 500th mean (a seed without the
    family gave the same bound for a list of integers)."""
    values = [12.37, -3.11, 5.93, 8.41, -9.27, 4.05, 1.66, 22.19, -7.38, 3.52, 6.74, -2.08, 9.91, 0.33, 11.46]
    assert tps.FAMILY == "tp-shadow-A1"
    assert tps.bootstrap_bound(values, "reachable") == 0.9600000000000001
    assert tps.bootstrap_bound(values, "fixed_20") == 1.0113333333333334


# ================================================================================ the review script's unread quality (A12)
class _NoQualityRead:
    """A quality object with no `degraded` verdict at all."""


class _UnreadQuality:
    degraded = None


class _WordQuality:
    degraded = "no"


@pytest.mark.parametrize("quality", [_NoQualityRead, _UnreadQuality, _WordQuality, None])
def test_an_unread_quality_counted_a_session_on_the_review_path(tmp_path, monkeypatch, quality):
    """`day_section` hands `build_day` the verdict as a boolean only; a verdict that was not read, or is not a boolean, is "not read", and an unread
    quality is not "not degraded": the session is NOT counted (the path the review uses, not `build_day` alone)."""
    monkeypatch.setattr(review_tests, "_Quality", quality if quality is not None else _NoQualityRead)
    if quality is None:
        monkeypatch.setattr(review_tests, "_Quality", lambda: None)
    day = dt.date(2026, 11, 27)
    _lines, side = review_tests._end_to_end(tmp_path, day, settings={}, bell_minutes=170)
    assert side["counted"] is False, "an unread quality was read as not degraded"
    assert any("quality" in why for why in side["not_counted"]), side["not_counted"]
    assert side["degraded"] is None


def test_a_read_and_clean_quality_still_counted_a_session(tmp_path):
    """The control of the test above: with the quality read and not degraded, the same session counts."""
    _lines, side = review_tests._end_to_end(tmp_path, dt.date(2026, 11, 27), settings={}, bell_minutes=170)
    assert side["counted"] is True and side["degraded"] is False


# ========================================================================================== the rule formulas (A24, A01)
def test_the_reachable_rule_dropped_the_gamma_term():
    """A target that no clamp hides (sigma 0.0006): the gain is delta x move + half gamma x move squared, over the price paid. Gamma 0.05 adds
    about 2 points of the price paid; a rule that forgets the term gives the gamma-free number."""
    ds = 0.6744897501960817 * 0.0006 * math.sqrt(340.0) * 400.0
    with_gamma = (0.40 * ds + 0.5 * 0.050 * ds * ds) / 10.0
    without = (0.40 * ds) / 10.0
    assert 0.06 < without < with_gamma < 0.30, "the case must sit inside the clamp"
    target, fell = tps.target_for(RULE["reachable"], inputs(sigma=0.0006, gamma=0.050))
    assert fell is False and target == pytest.approx(with_gamma) and target != pytest.approx(without)
    put, _ = tps.target_for(RULE["reachable"], inputs(sigma=0.0006, gamma=-0.050, delta=-0.40))
    assert put == pytest.approx(with_gamma), "a put: the absolute values are used for both terms"


def test_a_bar_made_final_at_the_entry_instant_was_not_used_for_sigma():
    """The point-in-time rule is "final AT OR BEFORE the entry" (the bar stage refreshes before the tick, and a trading read serves `final_at <= now`):
    a bar the bar book made final at exactly the instant of the entry is used. On the real rows of 24 and 25 Nov 259 of 260 and 306 of 306 have such
    a bar."""
    closes = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1, 405.0]
    bars = closes_bars(FULL, closes)
    finals = finals_for(bars)
    entry = finals[bars[-1].ts]
    assert bars[-1].ts + dt.timedelta(seconds=60) <= entry
    at_entry = tps.sigma_before(entry, bars, finals)
    assert at_entry.bars_used == len(closes) and at_entry.returns == len(closes) - 1, "a bar final at exactly the entry instant is final"
    just_before = tps.sigma_before(entry - dt.timedelta(microseconds=1), bars, finals)
    assert just_before.bars_used == len(closes) - 1, "a bar final one microsecond after the entry is not"


# ============================================================================================ the real lots (A02, A05, A10)
def _trip(**over):
    base = dict(venue="webull", why_bought={"strategy": "long_term"}, closed_on=dt.date(2026, 11, 25), opened_at=T)
    base.update(over)
    return SimpleNamespace(**base)


def test_a_simulator_or_foreign_lot_was_read_as_a_real_long_term_lot():
    """Only a closed Webull `long_term` lot of the session (from the 19 Nov regime) is a real lot."""
    good = _trip()
    other_venue = _trip(venue="simulator")
    other_strategy = _trip(why_bought={"strategy": "opening_drive"})
    no_strategy = _trip(why_bought=None)
    other_day = _trip(closed_on=dt.date(2026, 11, 24))
    before_regime = _trip(closed_on=dt.date(2026, 11, 18))
    day = dt.date(2026, 11, 25)
    got = tps._day_trips([good, other_venue, other_strategy, no_strategy, other_day, _trip(venue=None)], day)
    assert got == [good], "a simulator, foreign-strategy, other-day or venue-less trip was read as a real lot"
    assert tps._day_trips([before_regime], dt.date(2026, 11, 18)) == [], "a lot before 19 Nov is an overnight hold, another strategy"
    assert tps._day_trips(None, day) == []


def test_a_path_that_started_exactly_180_seconds_late_was_left_out():
    """The start gap is a limit of 180 s: `> 180`, so a first fresh bid exactly 180 s after the fill is replayed."""
    res = tps.walk_lot(lot(opened=T, bids=[10.0, 10.2, 11.6], step_s=180.0),
                       dials=tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, T), 0.15, "control_15"), rule=RULE["control_15"], schedule=[])
    assert sp.START_GAP_S == 180.0 and res.status == "sold" and res.price == 11.6
    late = tps.walk_lot(lot(opened=T, bids=[10.0, 10.2, 11.6], step_s=180.001),
                        dials=tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, T), 0.15, "control_15"), rule=RULE["control_15"], schedule=[])
    assert late.status == "path_started_late"


def test_a_bid_at_the_fill_instant_decided_the_real_lot():
    """The walk starts AFTER the fill: a recorded point at exactly the fill instant (the entry's own snapshot) never decides. A bid of 11.6 at the
    fill instant, then 10.0, never sells the lot at 11.6; with a later point at +15% the sale is at the later point."""
    dials = tps.rule_dials(wl.dials_at(wl.LONG_TERM_LADDER, T), 0.15, "control_15")
    at_fill = lot(opened=T, bids=[11.6, 10.0, 10.0], first_s=0.0)
    assert sp.merged_path(at_fill)[0].at == T, "the fixture really holds a point at the fill instant"
    res = tps.walk_lot(at_fill, dials=dials, rule=RULE["control_15"], schedule=[])
    assert res.status == "path_ended" and res.price is None, "a point at the fill instant decided the lot"
    later = tps.walk_lot(lot(opened=T, bids=[11.6, 11.7], first_s=0.0), dials=dials, rule=RULE["control_15"], schedule=[])
    assert (later.status, later.price, later.at) == ("sold", 11.7, T + dt.timedelta(minutes=2))


# ======================================================================================= the fidelity edge and a dials change
def _lot_day(sim_net, real_net, *, manual=False):
    results = {r.id: tps.LotResult(r.id, "sold", at=T, price=10.0, reason="long_term_target", net=sim_net if r.id == "control_15" else sim_net + 1.0)
               for r in tps.RULES}
    return tps.LotDay("TSLA261218C00400000", T, True, manual, True, None, {r.id: 0.15 for r in tps.RULES}, {r.id: False for r in tps.RULES},
                      results, real_net, "long_term_target")


def test_a_replay_exactly_15_dollars_off_was_not_within_15():
    """`within_15` is "at most $15": a replay that differs from the real net by exactly $15.00 is within, one by $15.01 is not."""
    _real, _out, _manual, _unmatched, fid = tps._real_stats([_lot_day(100.0, 85.0), _lot_day(100.0, 84.99), _lot_day(100.0, 100.0)])
    assert fid.lots == 3 and fid.within_15 == 2
    assert fid.max_abs == pytest.approx(15.01) and fid.mean_abs == pytest.approx((15.0 + 15.01 + 0.0) / 3)


def test_a_change_of_the_controls_dials_inside_a_session_was_not_a_reason(monkeypatch):
    """The control's dials other than the take-profit (here the stop, after 11:00 ET) change inside one session: the session is NOT counted, and its
    record carries both hashes."""
    real = wl.dials_at

    def changing(ladder, when):
        found = real(ladder, when)
        if found is not None and when >= at(FULL, 11, 0):
            return dataclasses.replace(found, values={**found.values, "long_term_stop_fraction": 0.12}, hash="changed")
        return found

    monkeypatch.setattr(wl, "dials_at", changing)
    rows = [row(when=at(FULL, 10, 0), pid=1), row(when=at(FULL, 11, 30), pid=2, occ="TSLA261218C00410000")]
    day = _build(FULL, rows=rows)
    assert len(day.control_hashes) == 2 and day.control_hash is None
    assert day.counted is False and any("dials of the control changed inside the session" in why or "changed inside the session" in why
                                        for why in day.not_counted)
    steady = _build(FULL, rows=rows[:1])
    assert steady.counted is True and len(steady.control_hashes) == 1


# ======================================================================== what failed on f96ea1b7: the words of condition (e)
def test_condition_e_with_no_real_lot_was_said_to_be_not_judged_while_the_code_failed_it():
    """The code fails (e) when no counted session has a complete real lot (the pre-registered reading: no real lot yet is not an agreement). The words
    must say that, and not that (e) "cannot be judged", which reads as a condition that was left out."""
    d = tps.decision(fifteen(real=None), RULE["reachable"])
    assert d.status == "fails" and d.failed == ("e",)
    assert "cannot be judged" not in d.words
    assert "no real lot in any counted session" in d.words and "(e) is not met" in d.words


# ======================================================================== what failed on f96ea1b7: n, SE and "insufficient"
def _lines(day):
    decisions = {r.id: tps.decision({day.day: tps.to_json(day)}, r) for r in RIVALS}
    return tps.render_lines(day, decisions, {day.day: tps.to_json(day)})


def test_a_per_session_g_was_printed_without_its_n_its_standard_error_or_insufficient():
    """A mean paired difference of one session (here three thinned rows; on 20 Nov 12 rows of one session) carries its n, why there is no standard error
    (one session: the rows of one day are not independent) and "insufficient" under 30 windows."""
    rows = [row(when=at(FULL, 10, 0), pid=1), row(when=at(FULL, 10, 40), pid=2, occ="TSLA261218C00410000"),
            row(when=at(FULL, 11, 20), pid=3, occ="TSLA261218C00420000")]
    day = _build(FULL, rows=rows)
    assert len(day.thinned_ids) == 3
    rival_lines = [ln for ln in _lines(day) if "paired " in ln and "thinned" in ln and any(r.name in ln for r in RIVALS)]
    assert len(rival_lines) == 6
    for ln in rival_lines:
        assert "n=3 windows on 1 session" in ln, ln
        assert "insufficient: n=3 of 30, a reading, not a finding" in ln, ln
        assert "SE n/a (one session" in ln, ln
        assert "upper bound on the independent windows" in ln, ln
    one = [ln for ln in _lines(_build(FULL)) if "paired " in ln and "thinned" in ln and any(r.name in ln for r in RIVALS)]
    assert all("insufficient: n=1 of 30" in ln and "SE n/a (fewer than 2 values)" in ln for ln in one)


def test_a_real_lot_sum_was_printed_without_its_n_its_standard_error_or_insufficient():
    from tests.test_take_profit_shadow_walk import _case, _day

    one = lot(opened=T, bids=[10.4, 11.0, 11.5] + [11.5] * 345, paid=10.0, reason="long_term_target", exit_price=11.5, net=148.0, held_count=3)
    two = lot(opened=at(FULL, 10, 10), bids=[9.9, 9.0, 8.5], paid=10.0, reason="long_term_stop", exit_price=8.5, net=-152.0,
              closed_after_s=180.0, occ="TSLA261218C00410000")
    day = _day(FULL, [_case(one), _case(two)])
    text = "\n".join(_lines(day))
    real_lines = [ln for ln in text.splitlines() if ln.startswith("  - Real lots,") and "after modelled fees" in ln and "n=2 lots" in ln]
    assert len(real_lines) == 6, text
    for ln in real_lines:
        assert "insufficient: n=2 of 30" in ln and "SE n/a (one session" in ln, ln
    assert any(r.name in ln for ln in real_lines for r in RIVALS)


def test_the_decision_rule_read_the_standard_error_of_the_report():
    """The standard error and the "insufficient" word are display: the decision rule, the bootstrap bound, the session record and the side file never name
    the money summary or the report's reading (they read `g` by session and the bound)."""
    for func in (tps.decision, tps.bootstrap_bound, tps.build_day, tps.to_json, tps._real_stats, tps.day_type):
        tree = ast.parse(inspect.getsource(func))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not names & {"pnl", "_reading", "summarize", "summary_text", "se_text", "se"}, (func.__name__, names & {"pnl", "_reading", "summarize"})
