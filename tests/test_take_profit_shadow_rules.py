"""The take-profit shadow's family of seven rules (option A, 26 Nov 2026): what each rule says before any data judges it.

Brief: `docs/audit/research/take-profit-shadow-A-2026-11-26.md` (local only), sections 4.1 and 7. The family is fixed BEFORE the sessions
it judges; a change to a rule, a constant or a definition after the first counted session takes a new family id. Each test below is
named after a mistake the rules could make, and the formulas are written out again in the test (an independent oracle, not an import).
"""
from __future__ import annotations

import datetime as dt
import importlib
import math
import random
import statistics

import pytest

from tbot.data.events import ScheduledEvent
from tbot.paper_trading.compute.long_term import profile_from_config
from tbot.research import take_profit_shadow as tps
from tbot.research import what_if_ladder as wl
from tests._take_profit_shadow_support import (
    FULL,
    HALF,
    at,
    closes_bars,
    finals_for,
    sigma_of,
)

RULE = {r.id: r for r in tps.RULES}


def inputs(**kw):
    base = dict(bid=9.70, ask=10.00, delta=0.40, gamma=0.010, spot=400.0, paid=10.00, entry=at(FULL, 10, 0), sigma=0.0020,
                minutes=340.0)
    base.update(kw)
    return tps.RuleInputs(**base)


def clamp(x, lo, hi):
    return min(hi, max(lo, x))


# ------------------------------------------------------------------------------------------------- the family
def test_a_rule_was_added_or_changed_after_the_family_was_fixed():
    assert tps.FAMILY == "tp-shadow-A1"
    assert [r.id for r in tps.RULES] == ["control_15", "spread_x4", "time_left", "reachable", "fixed_10", "fixed_20", "trail_after_15"]
    assert [r.name for r in tps.RULES] == ["15% (control)", "4 x spread", "time left", "reachable (median of the largest move)",
                                           "fixed 10%", "fixed 20%", "trail after +15% (post hoc)"]
    assert [r.post_hoc for r in tps.RULES] == [False, False, False, False, False, False, True]
    consts = {"SPREAD_MULTIPLE": 4.0, "SPREAD_BOUNDS": (0.10, 0.30), "TIME_LEFT_BASE": 0.15, "TIME_LEFT_REF_MIN": 330.0,
              "TIME_LEFT_BOUNDS": (0.06, 0.15), "REACH_BOUNDS": (0.06, 0.30), "TRAIL_ARM": 0.15, "TRAIL_KEEP": 0.90, "TRAIL_CAP": 0.30,
              "THIN_GAP_MIN": 30.0, "MIN_RETURNS": 5, "MIN_SESSIONS": 15, "MIN_TREND": 5, "MIN_CHOPPY": 5, "BOOTSTRAP_N": 10000,
              "DAY_TYPE_CUT": 0.5, "BAR_COVERAGE": 0.95, "COUNTED_FROM": dt.date(2026, 11, 27), "TRAIL_REASON": "tp_shadow_trail"}
    for name, value in consts.items():
        assert getattr(tps, name) == value, name


def test_the_family_grew_a_rule_that_was_not_in_the_plan():
    """Fixed 8%, 12%, 25% and 30%, the implied-volatility sigma rules, the floor levels and the give-back are NOT in the family: a
    new rule is a new family id and starts its own count."""
    ids = {r.id for r in tps.RULES}
    for banned in ("fixed_8", "fixed_12", "fixed_25", "fixed_30", "d3a", "d3b", "floor_0", "giveback"):
        assert banned not in ids


def test_the_reach_quantile_drifted_from_option_bs():
    assert tps.REACH_QUANTILE == statistics.NormalDist().inv_cdf(0.75) == 0.6744897501960817


def test_the_reach_quantile_differed_from_option_bs_when_b_is_in_the_tree():
    """B's module (the entry record) may be in the tree at the join; A must not import it, but a test may read its constant."""
    try:
        theirs = importlib.import_module("tbot.paper_trading.compute.long_term_entry_record")
    except ImportError:
        pytest.skip("option B's entry-record module is not in this tree")
    constant = getattr(theirs, "REACH_QUANTILE", None)
    if constant is None:
        pytest.skip("option B's module has no REACH_QUANTILE in this tree")
    assert constant == tps.REACH_QUANTILE


# --------------------------------------------------------------------------------------------------- the targets
def test_every_rule_target_is_inside_the_setting_range():
    """The setting's range is 0.05 to 0.30 and a value outside it is silently replaced by 0.15: a rule that handed the exit 0.31 would
    be graded at 15%. Every target of many random inputs is inside the range and the profile the exit builds reads it back."""
    rng = random.Random(7)
    for _ in range(400):
        i = inputs(bid=rng.uniform(0.05, 30.0), ask=rng.uniform(0.05, 30.0), delta=rng.uniform(-1, 1), gamma=rng.uniform(0, 0.05),
                   spot=rng.uniform(100, 600), paid=rng.uniform(0.2, 40.0), sigma=rng.choice([None, 0.0, rng.uniform(0, 0.02)]),
                   minutes=rng.choice([None, -3.0, 0.0, rng.uniform(1, 380)]))
        for rule in tps.RULES:
            target, _fell = tps.target_for(rule, i)
            assert 0.05 <= target <= 0.30, (rule.id, target)
            base = wl.dials_at(wl.LONG_TERM_LADDER, i.entry)
            dials = tps.rule_dials(base, target, rule.id)
            assert profile_from_config(dials.values).take_profit_fraction == target


def test_a_rule_target_outside_the_setting_range_was_graded_at_15_percent():
    base = wl.dials_at(wl.LONG_TERM_LADDER, at(FULL, 10, 0))
    for bad in (0.31, 0.04, 0.0, -0.1, math.nan, 1.0):
        with pytest.raises(ValueError):
            tps.rule_dials(base, bad, "fixed_x")
    ok = tps.rule_dials(base, 0.30, "trail_after_15")
    assert ok.values["long_term_take_profit_fraction"] == 0.30
    assert ok.hash != base.hash, "a rule's dials carry their own hash"
    assert {k: v for k, v in ok.values.items() if k != "long_term_take_profit_fraction"} == \
           {k: v for k, v in base.values.items() if k != "long_term_take_profit_fraction"}, "ONE key replaced"


def test_the_fixed_and_control_rules_do_not_read_their_inputs():
    for rule_id, expected in (("control_15", 0.15), ("fixed_10", 0.10), ("fixed_20", 0.20), ("trail_after_15", 0.30)):
        assert tps.target_for(RULE[rule_id], inputs(bid=None, ask=None, delta=None, sigma=None, minutes=None)) == (expected, False)


def test_the_spread_rule_is_four_spreads_clamped():
    for bid, ask in ((9.70, 10.00), (9.0, 10.0), (9.95, 10.0), (5.0, 9.0)):
        spread = (ask - bid) / ((ask + bid) / 2.0)
        target, fell = tps.target_for(RULE["spread_x4"], inputs(bid=bid, ask=ask))
        assert target == pytest.approx(clamp(4.0 * spread, 0.10, 0.30)) and fell is False
    assert tps.target_for(RULE["spread_x4"], inputs(bid=9.95, ask=10.0))[0] == 0.10          # a tight quote: the floor of the clamp
    assert tps.target_for(RULE["spread_x4"], inputs(bid=5.0, ask=9.0))[0] == 0.30            # a wide one: the ceiling


@pytest.mark.parametrize("bid,ask", [(None, 10.0), (9.7, None), (0.0, 10.0), (-1.0, 10.0), (10.0, 9.0), (math.nan, 10.0), (9.7, math.inf)])
def test_a_one_sided_entry_quote_gave_a_spread_target(bid, ask):
    assert tps.target_for(RULE["spread_x4"], inputs(bid=bid, ask=ask)) == (0.15, True)


def test_the_time_left_rule_follows_the_square_root_of_the_minutes():
    for m, expected in ((330.0, 0.15), (500.0, 0.15), (100.0, 0.15 * math.sqrt(100.0 / 330.0)), (30.0, 0.15 * math.sqrt(30.0 / 330.0)),
                        (1.0, 0.06), (0.2, 0.06), (-5.0, 0.06)):          # a minute count under 1 is read as 1
        assert tps.target_for(RULE["time_left"], inputs(minutes=m)) == (pytest.approx(clamp(expected, 0.06, 0.15)), False), m
    assert tps.target_for(RULE["time_left"], inputs(minutes=0.2))[0] == pytest.approx(0.06)


def test_the_time_left_rule_used_1540_on_a_1300_close():
    """The research used a fixed 15:40. On Fri 27 Nov (a 13:00 close) the same-day sale is at 12:40, so 10:00 has 160 minutes left."""
    dials = wl.dials_at(wl.LONG_TERM_LADDER, at(HALF, 10, 0))
    assert tps.minutes_left(at(HALF, 10, 0), dials=dials, schedule=[]) == pytest.approx(160.0)
    assert tps.minutes_left(at(FULL, 10, 0), dials=dials, schedule=[]) == pytest.approx(340.0)
    assert tps.minutes_left(at(FULL, 15, 40), dials=dials, schedule=[]) == pytest.approx(0.0)
    assert tps.minutes_left(at(FULL, 15, 50), dials=dials, schedule=[]) == pytest.approx(-10.0)


def test_the_time_left_rule_ignored_the_release_eve_flatten():
    """On the day before a deliveries release the flatten starts 30 minutes before the close (15:30), not 20."""
    release = ScheduledEvent(name="Q4 2026 deliveries", when=at(dt.date(2026, 12, 1), 9, 1), kind="deliveries", confirmed=True, source="t")
    dials = wl.dials_at(wl.LONG_TERM_LADDER, at(FULL, 10, 0))
    assert tps.minutes_left(at(FULL, 10, 0), dials=dials, schedule=[release]) == pytest.approx(330.0)
    assert tps.minutes_left(at(FULL, 10, 0), dials=dials, schedule=[]) == pytest.approx(340.0)


def test_a_closed_day_gave_a_number_of_minutes_left():
    dials = wl.dials_at(wl.LONG_TERM_LADDER, at(FULL, 10, 0))
    assert tps.minutes_left(at(dt.date(2026, 11, 26), 10, 0), dials=dials, schedule=[]) is None        # Thanksgiving


def test_the_reachable_rule_is_the_median_of_the_largest_move():
    i = inputs(sigma=0.0020, minutes=340.0, delta=0.40, gamma=0.010, spot=400.0, paid=10.0)
    ds = 0.6744897501960817 * 0.0020 * math.sqrt(340.0) * 400.0
    gain = 0.40 * ds + 0.5 * 0.010 * ds * ds
    target, fell = tps.target_for(RULE["reachable"], i)
    assert target == pytest.approx(clamp(gain / 10.0, 0.06, 0.30)) and fell is False
    # a put (a negative delta) reads the same: the absolute values are used
    assert tps.target_for(RULE["reachable"], inputs(delta=-0.40))[0] == pytest.approx(target)
    # clamps
    assert tps.target_for(RULE["reachable"], inputs(sigma=0.00001))[0] == 0.06
    assert tps.target_for(RULE["reachable"], inputs(sigma=0.05))[0] == 0.30
    # a missing gamma is zero in the formula, as in the research: known, not a fallback
    gain_d = 0.40 * ds
    assert tps.target_for(RULE["reachable"], inputs(gamma=None)) == (pytest.approx(clamp(gain_d / 10.0, 0.06, 0.30)), False)


@pytest.mark.parametrize("field,value", [("sigma", None), ("delta", None), ("spot", None), ("paid", None), ("minutes", None),
                                         ("minutes", 0.0), ("minutes", -4.0), ("sigma", math.nan), ("spot", 0.0), ("paid", -1.0),
                                         ("delta", math.inf)])
def test_an_unknown_reachable_input_gave_a_target_other_than_15_percent(field, value):
    """No sigma, delta, spot or price paid, or no time left: 0.15, and the fallback is COUNTED (never a silent guess)."""
    assert tps.target_for(RULE["reachable"], inputs(**{field: value})) == (0.15, True)


def test_a_flat_tape_was_called_unknown():
    """A sigma of exactly 0.0 is a measurement (the tape did not move), not a missing one: the move is zero and the target is the floor
    of the clamp. Option B reads it the same way (its section 3.4 note 4)."""
    assert tps.target_for(RULE["reachable"], inputs(sigma=0.0)) == (0.06, False)


def test_an_unknown_number_of_minutes_gave_the_time_left_rule_a_silent_target():
    assert tps.target_for(RULE["time_left"], inputs(minutes=None)) == (0.15, True), "no minutes at all is the counted fallback"


# ------------------------------------------------------------------------------------------- the sigma (option B's)
def test_the_shadow_sigma_differed_from_option_bs_sigma():
    """B's estimator (section 3.2 of its brief): the population standard deviation of the log returns of adjacent one-minute final
    bars of the day, over bars the bar book had made final at the entry."""
    closes = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1]
    day = FULL
    bars = closes_bars(day, closes)
    finals = finals_for(bars)
    entry = at(day, 9, 30) + dt.timedelta(minutes=len(closes) + 2)                          # every bar is final by now
    got = tps.sigma_before(entry, bars, finals)
    assert got.sigma == pytest.approx(sigma_of(closes), rel=1e-12)
    assert (got.returns, got.holes, got.bad) == (len(closes) - 1, 0, 0)


def test_the_reachable_rule_read_a_bar_that_was_not_final_at_the_entry():
    """The bar ending a minute before the entry is not final yet when the bar book makes a bar final 37 s after its close: it is out,
    even though `bar.ts + 60 s <= entry`. A bar with no `final_at` at all is out too."""
    closes = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1, 405.0]
    bars = closes_bars(FULL, closes)
    finals = finals_for(bars)
    last = bars[-1]
    entry = last.ts + dt.timedelta(seconds=60.0 + 10.0)                                  # 10 s after its close: it is final 37 s after
    assert last.ts + dt.timedelta(seconds=60) <= entry < finals[last.ts]
    got = tps.sigma_before(entry, bars, finals)
    assert got.returns == len(closes) - 2 and got.sigma == pytest.approx(sigma_of(closes[:-1]), rel=1e-12)
    no_final = {k: v for k, v in finals.items() if k != bars[3].ts}
    got2 = tps.sigma_before(entry + dt.timedelta(minutes=5), bars, no_final)
    assert got2.bars_used == len(closes) - 1, "a bar with no final_at is not used"


def test_a_return_across_a_hole_in_the_bars_was_used():
    closes = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1, 401.9]
    bars = closes_bars(FULL, closes, skip={4})
    finals = finals_for(bars)
    got = tps.sigma_before(at(FULL, 9, 30) + dt.timedelta(minutes=30), bars, finals)
    present = [c for i, c in enumerate(closes) if i != 4]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if i not in (4, 5)]
    assert got.holes == 1, "the pair across the hole is skipped and counted"
    assert got.returns == len(present) - 2 and got.sigma == pytest.approx(statistics.pstdev(rets), rel=1e-12)


def test_a_bad_close_was_a_return():
    closes = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1, 401.9]
    bars = list(closes_bars(FULL, closes))
    bars[5] = type(bars[5])(bars[5].ts, 1.0, 1.0, 1.0, 0.0)                              # a close of zero
    bars[7] = type(bars[7])(bars[7].ts, 1.0, 1.0, 1.0, math.nan)                          # and one that is not a number
    finals = finals_for(bars)
    got = tps.sigma_before(at(FULL, 9, 30) + dt.timedelta(minutes=30), tuple(bars), finals)
    assert got.bad == 4, "each pair that touches a bad close is skipped and counted"
    assert got.returns == 5 and got.sigma is not None and math.isfinite(got.sigma)


def test_the_reachable_rule_read_a_bar_of_another_session():
    prior = closes_bars(dt.date(2026, 11, 27), [380.0, 395.0, 370.0, 399.0, 360.0, 410.0, 350.0, 405.0])
    today = closes_bars(FULL, [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0])
    both = (*prior, *today)
    finals = finals_for(both)
    got = tps.sigma_before(at(FULL, 9, 30) + dt.timedelta(minutes=30), both, finals)
    assert got.sigma == pytest.approx(sigma_of([400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0]), rel=1e-12)


def test_a_premarket_or_after_hours_bar_priced_the_sigma():
    """Only the regular session counts: a wild pre-market tape of the same day, final long before the entry, must not move sigma, and the pair
    09:29 -> 09:30 is no return."""
    regular = [400.0, 400.4, 399.9, 400.8, 401.2, 400.7, 401.5, 402.0, 401.1]
    pre = closes_bars(FULL, [380.0, 410.0, 385.0, 415.0, 390.0, 420.0, 395.0, 399.0], first_hour=9, first_min=22)       # 09:22 to 09:29
    both = (*pre, *closes_bars(FULL, regular))
    got = tps.sigma_before(at(FULL, 9, 30) + dt.timedelta(minutes=len(regular) + 2), both, finals_for(both))
    assert got.sigma == pytest.approx(sigma_of(regular), rel=1e-12) and got.returns == len(regular) - 1 and got.holes == 0


def test_the_estimator_took_fewer_than_five_returns():
    closes = [400.0, 400.4, 399.9, 400.8, 401.2]                                          # four returns
    bars = closes_bars(FULL, closes)
    got = tps.sigma_before(at(FULL, 10, 30), bars, finals_for(bars))
    assert got.sigma is None and got.returns == 4
    closes.append(400.9)                                                                  # five
    bars = closes_bars(FULL, closes)
    assert tps.sigma_before(at(FULL, 10, 30), bars, finals_for(bars)).sigma is not None


def test_a_sigma_was_read_from_a_naive_stamp():
    bars = closes_bars(FULL, [400.0, 401.0, 400.5, 400.2, 401.1, 401.4, 400.3])
    with pytest.raises(ValueError):
        tps.sigma_before(dt.datetime(2026, 11, 30, 10, 30), bars, finals_for(bars))


# ------------------------------------------------------------------------------------------------- the final times
def _write_bar_file(path, lines):
    import json

    path.write_text("\n".join(json.dumps(x) if not isinstance(x, str) else x for x in lines) + "\n", encoding="utf-8")


def test_the_final_stamp_was_read_from_the_first_final_line_or_from_a_version_line(tmp_path):
    """`final_at` is the stamp on the LAST `final` line of a bar; a version line or a serve line carries none; a line that does not
    parse is skipped and counted; a bar whose last final line has no `final_at` has no stamp (it is not used)."""
    bar = "2026-11-30T09:30:00-05:00"
    nxt = "2026-11-30T09:31:00-05:00"
    third = "2026-11-30T09:32:00-05:00"
    lines = [{"kind": "serve", "cycle_at": "2026-11-30T09:31:16-05:00"},
             {"kind": "version", "symbol": "TSLA", "interval": "1m", "bar_ts": bar, "first_seen": "2026-11-30T09:31:16-05:00"},
             {"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": bar, "final_at": "2026-11-30T09:31:16.972754-05:00"},
             {"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": bar, "final_at": "2026-11-30T09:31:20.000000-05:00"},
             {"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": nxt, "final_at": "2026-11-30T09:32:17-05:00"},
             {"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": third},
             {"kind": "final", "symbol": "SPY", "interval": "1m", "bar_ts": bar, "final_at": "2026-11-30T09:50:00-05:00"},
             {"kind": "final", "symbol": "TSLA", "interval": "5m", "bar_ts": bar, "final_at": "2026-11-30T09:50:00-05:00"},
             "not json at all"]
    path = tmp_path / "webull-2026-11-30.jsonl"
    _write_bar_file(path, lines)
    got = tps.final_times(path)
    first = dt.datetime.fromisoformat(bar)
    assert got.times[first] == dt.datetime.fromisoformat("2026-11-30T09:31:20-05:00"), "the LAST final line wins"
    assert dt.datetime.fromisoformat(nxt) in got.times
    assert dt.datetime.fromisoformat(third) not in got.times, "no final_at, no stamp"
    assert len(got.times) == 2, "another symbol and another interval are not this tape"
    assert got.skipped == 1


def test_a_missing_bar_file_was_read_as_an_empty_tape_with_stamps(tmp_path):
    got = tps.final_times(tmp_path / "nope.jsonl")
    assert got.times == {} and got.skipped == 0


def test_the_final_stamp_reader_wrote_a_file(tmp_path):
    path = tmp_path / "webull-2026-11-30.jsonl"
    _write_bar_file(path, [{"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": "2026-11-30T09:30:00-05:00",
                            "final_at": "2026-11-30T09:31:17-05:00"}])
    before = path.read_bytes()
    tps.final_times(path)
    assert path.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == [path.name]


# ------------------------------------------------------------------------------------------------ the thinned set
def test_two_rows_of_one_cycle_were_thinned_in_input_order():
    from tests._take_profit_shadow_support import row

    t = at(FULL, 10, 0)
    a, b = row(when=t, pid=7), row(when=t, pid=3, occ="TSLA261218C00410000")
    assert [r.id for r in tps.thinned([a, b])] == [3], "ties on cycle_at are settled by the row id, whichever order the rows came in"
    assert [r.id for r in tps.thinned([b, a])] == [3]


def test_the_thinned_set_kept_a_row_inside_thirty_minutes():
    from tests._take_profit_shadow_support import row

    rows = [row(when=at(FULL, 10, 0) + dt.timedelta(minutes=m), pid=100 + m) for m in (0, 10, 29, 30, 31, 59, 60, 61, 90)]
    kept = [r.id - 100 for r in tps.thinned(rows)]
    assert kept == [0, 30, 60, 90], kept
    assert tps.thinned([]) == []
    other = row(when=at(dt.date(2026, 12, 1), 10, 5), pid=900)
    assert [r.id for r in tps.thinned([*rows, other])][-1] == 900, "a new session starts its own spacing"
