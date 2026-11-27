"""The pre-registered decision rule of the take-profit shadow: the unit is the session, the bound is a block bootstrap by session (option A, 26 Nov 2026).

A rule meets the rule only when, over the counted sessions since the last change of the control's dials: (a) at least 15 counted sessions, 5 trend
and 5 choppy; (b) it beats 15% on the trend days; (c) it beats 15% on the choppy days; (d) its 90% lower bound (the 5th percentile of 10,000
resamples of the SESSIONS) is above zero; (e) the real lots do not point the other way. The sessions of 19 to 25 Nov are in sample and are never
counted. A rule that meets the rule is a hypothesis, not a finding.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import random
import statistics

import pytest

from tbot.market_calendar import is_trading_day
from tbot.research import take_profit_shadow as tps
from tests._take_profit_shadow_support import FULL, at, bars_with, finals_for, observations, row

RIVALS = tps.RULES[1:]
RULE = {r.id: r for r in tps.RULES}


def sessions(n, start=tps.COUNTED_FROM):
    out, d = [], start
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _per_rule(value):
    return {r.id: (value[r.id] if isinstance(value, dict) else value) for r in RIVALS}


def rec(day, label, g=5.0, real=1.0, h="H1", counted=True, family=None):
    return {"family": family or tps.FAMILY, "schema": tps.SCHEMA, "day": day.isoformat(), "counted": counted, "not_counted": [] if counted else ["x"],
            "day_type": {"label": label}, "control_hash": h,
            "candidates": {"rules": {rid: {"g": v, "paired": 11, "unpaired": 0} for rid, v in _per_rule(g).items()}},
            "real": {"rules": {rid: {"n": 0 if v is None else 3, "mean": v} for rid, v in _per_rule(real).items()}}}


def fifteen(trend=10, **kw):
    days = sessions(15)
    return {d: rec(d, "trend" if i < trend else "choppy", **kw) for i, d in enumerate(days)}


# ------------------------------------------------------------------------------------------------ the day type
PINNED = {  # open, close, high, low of the five in-sample sessions, read from the final 1-minute bars (hindsight)
    dt.date(2026, 11, 19): (389.905, 374.41, 393.598, 370.81, "trend"),
    dt.date(2026, 11, 20): (370.22, 345.82, 373.8799, 344.33, "trend"),
    dt.date(2026, 11, 23): (374.84, 385.46, 393.83, 371.99, "choppy"),
    dt.date(2026, 11, 24): (383.89, 384.68, 390.09, 375.5, "choppy"),
    dt.date(2026, 11, 25): (370.23, 380.14, 383.7299, 357.64, "choppy"),
}


def test_the_day_type_disagreed_with_its_pinned_labels():
    from tbot.market_calendar import session_for

    for day, (o, c, hi, lo, label) in PINNED.items():
        bars = bars_with(day, o=o, c=c, hi=hi, lo=lo)
        got = tps.day_type(bars, session_for(day))
        assert got.label == label, (day, got)
        assert got.ratio == pytest.approx(abs(c - o) / (hi - lo)), day
        assert (got.open, got.close, got.high, got.low) == (o, c, hi, lo)


def test_the_day_type_cut_was_not_the_midpoint():
    from tbot.market_calendar import session_for

    day = FULL
    for ratio, label in ((0.5, "trend"), (0.49999, "choppy"), (0.9, "trend"), (0.0, "choppy")):
        bars = bars_with(day, o=100.0, c=100.0 + ratio * 10.0, hi=105.0, lo=95.0)
        assert tps.day_type(bars, session_for(day)).label == label, ratio


def test_a_session_with_missing_bars_got_a_day_type():
    from tbot.market_calendar import session_for

    day = FULL
    full = bars_with(day, o=100.0, c=108.0, hi=109.0, lo=99.0)
    assert tps.day_type(full[:370], session_for(day)).label == "trend", "370 of 390 is the floor (95%)"
    short = tps.day_type(full[:369], session_for(day))
    assert short.label == "unknown" and "369 of 390" in short.why
    assert tps.day_type((), session_for(day)).label == "unknown"
    half = bars_with(dt.date(2026, 11, 27), o=100.0, c=108.0, hi=109.0, lo=99.0, n=210)
    assert tps.day_type(half, session_for(dt.date(2026, 11, 27))).label == "trend", "a 13:00 close has 210 minutes, 200 are enough"
    assert tps.day_type(half[:199], session_for(dt.date(2026, 11, 27))).label == "unknown"


def test_a_flat_session_got_a_day_type():
    from tbot.market_calendar import session_for

    flat = tuple(__import__("tbot.research.eod_review", fromlist=["Bar"]).Bar(b.ts, 100.0, 100.0, 100.0, 100.0)
                 for b in bars_with(FULL, o=100.0, c=100.0, hi=100.0, lo=100.0))
    assert tps.day_type(flat, session_for(FULL)).label == "unknown", "a range of zero has no body to range"


def test_the_flip_line_was_the_label():
    """The direction line's flips are printed beside the label as information; they never set it (20 Nov reads 'choppy' by flips and is the
    model trend day; 23 Nov reads 'trend' by flips and is choppy)."""
    from tbot.market_calendar import session_for

    o, c, hi, lo, _label = PINNED[dt.date(2026, 11, 20)]
    got = tps.day_type(bars_with(dt.date(2026, 11, 20), o=o, c=c, hi=hi, lo=lo), session_for(dt.date(2026, 11, 20)))
    assert got.label == "trend" and got.flip_label in ("trend", "choppy") and isinstance(got.flips, int)


# --------------------------------------------------------------------------------------------- what counts as a session
FLAT_TO_THE_BELL = [12.4] * 346


def _build(day, *, degraded=False, drift=(), bars="ok", rows=None, obs_bids=None):
    from tbot.market_calendar import session_for

    minutes = int((session_for(day).close - session_for(day).open).total_seconds() / 60)
    bars_v = bars_with(day, o=400.0, c=380.0, hi=401.0, lo=378.0, n=minutes) if bars == "ok" else bars
    finals = tps.FinalTimes(finals_for(bars_v), 0) if bars_v else tps.FinalTimes({}, 0)
    start = at(day, 10, 0)
    rs = rows if rows is not None else [row(when=start, pid=1)]
    obs = {(r.occ_symbol, r.market_date): tuple(observations(r.cycle_at, obs_bids or [10.2, 10.9, 11.6, 11.8, 12.6, 12.4, *FLAT_TO_THE_BELL]))
           for r in rs}
    return tps.build_day(day, rows=rs, observations=obs, bars=bars_v, finals=finals, lots=[], degraded=degraded, drift=list(drift), schedule=[])


def test_the_day_type_was_an_input_of_a_rule():
    """The day type is a hindsight label of the whole session: a stratum for the decision rule, never an input of a rule. Two sessions that are
    IDENTICAL up to the entry (same bars final at 10:00) and differ afterwards (one trends, one chops) give every rule the same target and the same net."""
    from tbot.research.eod_review import Bar

    trend = bars_with(FULL, o=400.0, c=380.0, hi=401.0, lo=378.0)
    chop = list(trend[:60])
    for i in range(60, 390):
        close = 415.0 if i % 2 else 385.0
        chop.append(Bar(trend[i].ts, 400.0, 415.0, 385.0, 400.0 if i == 389 else close))
    a, b = _build(FULL, bars=trend), _build(FULL, bars=tuple(chop))
    assert a.day_type.label == "trend" and b.day_type.label == "choppy"
    for rule in tps.RULES:
        assert a.candidates[rule.id] == b.candidates[rule.id], rule.id
    assert a.real == b.real


def test_an_in_sample_session_was_counted_toward_the_decision():
    for d in (dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23), dt.date(2026, 11, 24), dt.date(2026, 11, 25)):
        day = _build(d)
        assert day.counted is False and any("in sample" in why for why in day.not_counted), d
    assert _build(tps.COUNTED_FROM).counted is True, "Fri 27 Nov is the first session that counts"


def test_a_degraded_session_was_counted():
    day = _build(FULL, degraded=True)
    assert day.counted is False and any("degraded" in why for why in day.not_counted)
    unread = tps.build_day(FULL, rows=[], observations={}, bars=None, finals=None, lots=[], degraded=None, drift=[], schedule=[])
    assert unread.counted is False and any("quality" in why for why in unread.not_counted), "an unread quality is not 'not degraded'"


def test_a_session_with_unknown_day_type_was_counted():
    day = _build(FULL, bars=())
    assert day.counted is False and any("day type" in why for why in day.not_counted)


def test_a_stale_dials_table_graded_a_counted_session():
    day = _build(FULL, drift=["long_term_stop_fraction: the grader's table says 0.15, the live settings say 0.1"])
    assert day.counted is False
    assert any("STALE" in why and "long_term_stop_fraction" in why for why in day.not_counted)


def test_a_session_with_a_rule_that_paired_no_row_was_counted():
    """Condition 4: at least one thinned row is paired under EVERY rule. A row whose path never reaches the fixed-20% target and never ends in a
    sale for it (the path ends at +16%) is a sale for the control and an unknown for the rule."""
    day = _build(FULL, obs_bids=[10.4, 11.0, 11.6, 11.7, 11.6])
    assert day.candidates["control_15"].graded == 1, "the control sold it at 11.70"
    assert day.candidates["fixed_10"].paired == 1
    assert day.candidates["fixed_20"].paired == 0 and day.candidates["fixed_20"].unpaired == 1
    assert day.counted is False and any("paired" in why and "fixed_20" in why for why in day.not_counted)


def test_an_unpaired_row_was_counted_as_a_zero_difference():
    """Two thinned rows: the first sells under the control and fixed 20%; the second sells under the control only (its path ends at +16%).
    The mean paired difference of fixed 20% is over ONE row, never over two with a zero."""
    r1, r2 = row(when=at(FULL, 10, 0), pid=1), row(when=at(FULL, 11, 0), pid=2, occ="TSLA261218C00410000")
    obs = {(r1.occ_symbol, FULL): tuple(observations(r1.cycle_at, [10.4, 11.0, 11.6, 11.7, 12.2, 12.3, 12.5])),
           (r2.occ_symbol, FULL): tuple(observations(r2.cycle_at, [10.4, 11.0, 11.6, 11.7, 11.6]))}
    bars = bars_with(FULL, o=400.0, c=380.0, hi=401.0, lo=378.0)
    day = tps.build_day(FULL, rows=[r1, r2], observations=obs, bars=bars, finals=tps.FinalTimes(finals_for(bars), 0), lots=[], degraded=False,
                        drift=[], schedule=[])
    c = day.candidates["fixed_20"]
    assert (c.paired, c.unpaired) == (1, 1)
    control = tps_net(day, "control_15", r1)
    rival = tps_net(day, "fixed_20", r1)
    assert c.g == pytest.approx(rival - control), "the mean is over the paired row alone"


def tps_net(day, rule_id, r):
    return day.candidates[rule_id].nets[r.id]


def test_the_thinned_set_depended_on_a_rules_grades():
    """Thinning is by time alone: every rule is graded on the SAME kept rows, whatever its grades."""
    rows = [row(when=at(FULL, 10, 0) + dt.timedelta(minutes=m), pid=100 + m) for m in (0, 10, 29, 30, 45, 60)]
    day = _build(FULL, rows=rows)
    assert day.thinned_ids == (100, 130, 160)
    for rule in tps.RULES:
        assert set(day.candidates[rule.id].nets) <= {100, 130, 160}, rule.id


def test_a_session_before_the_same_day_regime_was_graded():
    rows = [row(when=at(dt.date(2026, 11, 18), 10, 0), pid=1)]
    day = tps.build_day(dt.date(2026, 11, 18), rows=rows, observations={}, bars=None, finals=None, lots=[], degraded=False, drift=[],
                        schedule=[])
    assert day.rows == 0, "a row before the 19 Nov 06:18 boot is an overnight hold, another strategy"


# ------------------------------------------------------------------------------------------------------- the bound
def oracle_bound(values, rule_id):
    seed = int.from_bytes(hashlib.sha256(f"{tps.FAMILY}|{rule_id}".encode()).digest()[:4], "big")
    rng = random.Random(seed)
    means = sorted(statistics.fmean(values[rng.randrange(len(values))] for _ in values) for _ in range(10000))
    return means[499]


def test_the_bound_was_not_the_5th_percentile():
    values = [12.0, -3.0, 5.0, 8.0, -9.0, 4.0, 1.0, 22.0, -7.0, 3.0, 6.0, -2.0, 9.0, 0.0, 11.0]
    got = tps.bootstrap_bound(values, "reachable")
    assert got == pytest.approx(oracle_bound(values, "reachable"))
    assert got < statistics.fmean(values), "the 5th percentile sits under the mean"
    assert tps.bootstrap_bound([5.0] * 15, "reachable") == 5.0


def test_the_bound_changed_between_two_runs():
    values = [12.0, -3.0, 5.0, 8.0, -9.0, 4.0, 1.0, 22.0, -7.0, 3.0, 6.0, -2.0, 9.0, 0.0, 11.0]
    assert tps.bootstrap_bound(values, "reachable") == tps.bootstrap_bound(list(values), "reachable")
    assert tps.bootstrap_bound(values, "reachable") != tps.bootstrap_bound(values, "fixed_20"), "the seed is fixed PER RULE"


def test_the_bootstrap_resampled_entries_not_sessions():
    """Five sessions that each hold many entries: by ENTRY the bound would be tight and positive; by SESSION it is wide. The function takes ONE
    number per session, and the resample is of those."""
    session_means = [30.0, -25.0, 28.0, -24.0, 2.0] * 3
    bound = tps.bootstrap_bound(session_means, "reachable")
    by_entry_like = statistics.fmean(session_means) - 1.645 * statistics.pstdev(session_means) / (15 * 11) ** 0.5
    assert bound < by_entry_like, "a bound over 15 session means is wider than one over 165 entries"
    assert bound < statistics.fmean(session_means)


def test_the_bound_with_no_session_was_a_number():
    assert tps.bootstrap_bound([], "reachable") is None


# ---------------------------------------------------------------------------------------------------- the rule itself
def test_a_rule_met_the_rule_with_fewer_than_15_sessions_or_5_of_a_day_type():
    recs = {d: rec(d, "trend" if i < 7 else "choppy") for i, d in enumerate(sessions(14))}
    d = tps.decision(recs, RULE["reachable"])
    assert d.status == "not_yet" and (d.counted, d.trend, d.choppy) == (14, 7, 7)
    assert "not yet: 14 of 15 counted sessions (7 of 5 trend, 7 of 5 choppy)" in d.words
    lopsided = {d: rec(d, "trend" if i < 11 else "choppy") for i, d in enumerate(sessions(15))}
    d2 = tps.decision(lopsided, RULE["reachable"])
    assert d2.status == "not_yet" and d2.choppy == 4 and "4 of 5 choppy" in d2.words
    assert tps.decision({}, RULE["reachable"]).status == "not_yet"


def test_a_rule_that_met_every_condition_said_so():
    d = tps.decision(fifteen(trend=10), RULE["reachable"])
    assert d.status == "meets" and d.failed == () and d.bound == 5.0 and "meets the pre-registered rule" in d.words
    assert "hypothesis" in d.words, "a rule that meets the rule is a hypothesis, not a finding"
    assert "option C" in d.words or "his word" in d.words


def test_a_rule_met_the_rule_while_losing_or_tying_on_one_day_type():
    for g, failed in ((dict(trend=-1.0, choppy=4.0), "b"), (dict(trend=4.0, choppy=0.0), "c"), (dict(trend=4.0, choppy=-0.5), "c")):
        recs = {}
        for i, day in enumerate(sessions(15)):
            label = "trend" if i < 10 else "choppy"
            recs[day] = rec(day, label, g=g[label])
        d = tps.decision(recs, RULE["fixed_20"])
        assert d.status == "fails" and failed in d.failed, (g, d.failed)
        assert f"does not meet it (fails {', '.join(d.failed)})" in d.words


def test_a_rule_that_tied_on_every_choppy_day_beat_15_percent():
    """On 23 Nov every rule tied the control on every thinned row. A tie is not a win: 'beats 15% on choppy days' needs a mean above zero."""
    recs = {day: rec(day, "trend" if i < 10 else "choppy", g=3.0 if i < 10 else 0.0) for i, day in enumerate(sessions(15))}
    assert "c" in tps.decision(recs, RULE["reachable"]).failed


def test_a_rule_met_the_rule_with_a_lower_bound_under_zero():
    """Two big winners and thirteen small losers: the mean is above zero in both day types but the 5th percentile of the session resamples is not."""
    g = {}
    days = sessions(15)
    for i, day in enumerate(days):
        g[day] = 200.0 if i in (0, 10) else -5.0
    recs = {day: rec(day, "trend" if i < 10 else "choppy", g=g[day]) for i, day in enumerate(days)}
    d = tps.decision(recs, RULE["reachable"])
    assert d.mean_trend > 0 and d.mean_choppy > 0
    assert d.status == "fails" and d.failed == ("d",) and d.bound is not None and d.bound <= 0


def test_a_rule_met_the_rule_while_the_real_lots_pointed_the_other_way():
    d = tps.decision(fifteen(real=-2.0), RULE["reachable"])
    assert d.status == "fails" and d.failed == ("e",) and d.real_mean == -2.0
    none = tps.decision(fifteen(real=None), RULE["reachable"])
    assert none.status == "fails" and none.failed == ("e",) and "no real lot" in none.words, "no real lot yet is not an agreement"
    zero = tps.decision(fifteen(real=0.0), RULE["reachable"])
    assert zero.status == "meets", "(e) is 'does not point the other way': a mean of zero is allowed"


def test_the_real_lot_mean_was_taken_over_sessions_with_no_lot():
    """Condition (e) is the mean over the counted sessions that HAVE a complete real lot: a session with none is not a zero."""
    recs = fifteen(real=3.0)
    for day in list(recs)[:10]:
        recs[day]["real"]["rules"]["reachable"] = {"n": 0, "mean": None}
    d = tps.decision(recs, RULE["reachable"])
    assert d.real_mean == 3.0 and d.status == "meets"


def test_a_session_after_a_control_change_was_pooled_with_the_sessions_before_it():
    days = sessions(23)
    recs = {day: rec(day, "trend" if i % 2 == 0 else "choppy", h="A" if i < 10 else "B") for i, day in enumerate(days)}
    d = tps.decision(recs, RULE["reachable"])
    assert d.counted == 13 and d.break_day == days[10], "the count restarts at the first session under the new control dials"
    assert d.status == "not_yet" and "dials of the control changed" in d.words
    steady = tps.decision({day: rec(day, "trend" if i % 2 == 0 else "choppy") for i, day in enumerate(days)}, RULE["reachable"])
    assert steady.break_day is None and steady.counted == 23


def test_a_control_change_in_an_uncounted_session_was_missed():
    days = sessions(20)
    recs = {day: rec(day, "trend" if i % 2 == 0 else "choppy", h="A" if i < 9 else "B") for i, day in enumerate(days)}
    recs[days[9]] = rec(days[9], "trend", h="B", counted=False)
    d = tps.decision(recs, RULE["reachable"])
    assert d.break_day == days[9]


def test_the_decision_counted_in_sample_or_foreign_or_missing_records():
    recs = fifteen()
    recs[dt.date(2026, 11, 20)] = rec(dt.date(2026, 11, 20), "trend")                    # in sample: before COUNTED_FROM
    recs[dt.date(2026, 11, 23)] = None                                                    # a missing file
    recs[dt.date(2026, 11, 24)] = rec(dt.date(2026, 11, 24), "choppy", family="tp-shadow-A0")
    d = tps.decision(recs, RULE["reachable"])
    assert d.counted == 15 and d.status == "meets"


def test_the_result_was_printed_without_the_family_size():
    day = _build(tps.COUNTED_FROM)
    decisions = {r.id: tps.decision({tps.COUNTED_FROM: tps.to_json(day)}, r) for r in RIVALS}
    lines = tps.render_lines(day, decisions, {tps.COUNTED_FROM: tps.to_json(day)})
    text = "\n".join(lines)
    assert text.count("6 rules against one control; the bound is not corrected for the 6") >= 6, "beside every result"
    assert "not yet: 1 of 15 counted sessions" in text
    for rule in RIVALS:
        assert rule.name in text


def test_the_control_was_judged_against_itself():
    assert "control_15" not in {r.id for r in RIVALS}
    with pytest.raises(ValueError):
        tps.decision(fifteen(), RULE["control_15"])
