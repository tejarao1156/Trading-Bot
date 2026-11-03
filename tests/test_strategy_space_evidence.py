"""The strategy space's gate and evidence table: each test is named after the mistake it catches.

The rules are pre-registered in docs/strategy-space.md section 5 (the gate), section 4 (the tiers),
section 6 (what a shadow trade may count for) and section 14.2 (the file the backtest writes). A gate
that passes everything, or counts what it must not, buys contracts on a coin toss; so every test below
builds a case that sits on the boundary and checks the verdict on BOTH sides of it. None of this says
a strategy makes money. It says the gate does what it was pre-registered to do.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import statistics

import pytest

from tbot.market_calendar import ET
from tbot.strategy_space import evidence as ev
from tbot.strategy_space.types import (
    DEFAULT_BOUND_Z,
    DEFAULT_MIN_FOLD_FRACTION,
    MIN_FOLD_FIRES,
    MIN_TRADES_FLOOR,
    ShadowTrade,
)

SID = "S-RSI30M5"
Z = DEFAULT_BOUND_Z
FRAC = DEFAULT_MIN_FOLD_FRACTION


def shaped(n: int, mean: float, sd: float) -> list[float]:
    """``n`` deterministic samples whose mean and sample standard deviation (ddof 1) are as asked."""
    base = [(-1.0) ** i * (1.0 + 0.07 * (i % 7)) + 0.013 * i for i in range(n)]
    m, s = statistics.fmean(base), statistics.stdev(base)
    return [mean + (b - m) * sd / s for b in base]


def call_gate(samples, *, tier="option", z=Z, min_trades=MIN_TRADES_FLOOR, fold_means=None,
              fold_counts=None, frac=FRAC, units="u"):
    return ev.gate(samples, strategy_id=SID, side="call", tier=tier, units=units, z=z,
                   min_trades=min_trades, fold_means=fold_means, min_fold_fraction=frac,
                   fold_counts=fold_counts)


def test_the_fixture_samples_did_not_have_the_mean_and_spread_they_claimed():
    xs = shaped(30, 4.9, 10.0)
    assert statistics.fmean(xs) == pytest.approx(4.9, abs=1e-9)
    assert statistics.stdev(xs) == pytest.approx(10.0, abs=1e-9)


# ------------------------------------------------------------------------------------- the floor
def test_a_statistic_below_the_floor_was_reported_as_a_finding():
    # 29 trades, every one a big winner: with one more it is ELIGIBLE, so the only thing between a
    # finding and "insufficient" is the floor (CLAUDE.md section 5).
    xs = shaped(29, 50.0, 5.0)
    out = call_gate(xs)
    assert out.status == "INSUFFICIENT"
    assert out.n == 29
    assert out.bound is None and out.score is None and out.mean is None, \
        "a number was printed for a sample below the floor"
    assert "30" in out.note
    # The same data one trade larger passes the very same gate: the floor is the only difference.
    assert call_gate(shaped(30, 50.0, 5.0)).status == "ELIGIBLE"


def test_a_caller_lowered_the_floor_below_30():
    xs = shaped(20, 50.0, 5.0)
    for asked in (1, 10, 29, 0, -5):
        out = call_gate(xs, min_trades=asked)
        assert out.status == "INSUFFICIENT", f"min_trades={asked} lowered the floor"
    assert "raised to 30" in call_gate(xs, min_trades=10).note
    # A caller may RAISE it: 30 trades are not enough when 100 are asked for.
    assert call_gate(shaped(30, 50.0, 5.0), min_trades=100).status == "INSUFFICIENT"
    assert call_gate(shaped(100, 50.0, 5.0), min_trades=100).status == "ELIGIBLE"


def test_a_nan_sample_was_counted():
    good = shaped(29, 50.0, 5.0)
    out = call_gate([*good, math.nan, math.inf, -math.inf])
    assert out.n == 29 and out.status == "INSUFFICIENT"
    assert "3 non-finite" in out.note
    # Thirty real samples plus junk: the verdict is the verdict of the thirty.
    clean = call_gate(shaped(30, 50.0, 5.0))
    dirty = call_gate([*shaped(30, 50.0, 5.0), math.nan, math.nan])
    assert dirty.n == 30 and dirty.status == "ELIGIBLE"
    assert dirty.mean == pytest.approx(clean.mean) and dirty.sd == pytest.approx(clean.sd)
    assert dirty.bound == pytest.approx(clean.bound)


def test_a_boolean_or_a_string_was_counted_as_a_sample():
    out = call_gate([*shaped(29, 50.0, 5.0), True, "7.5", None])
    assert out.n == 29 and out.status == "INSUFFICIENT"


# ------------------------------------------------------------------------------------- the bound
def test_the_bound_used_a_single_test_z_instead_of_2_77():
    assert DEFAULT_BOUND_Z == 2.77, "the pre-registered z moved"
    # mean 4.9, sd 10, n 30: the bound is 4.9 - 2.77 * 10 / sqrt(30) = -0.157 (NEGATIVE) but with the
    # uncorrected one-sided z of 1.645 it would be +1.90 and the side would be bought.
    xs = shaped(30, 4.9, 10.0)
    out = call_gate(xs, z=Z)
    assert out.status == "NEGATIVE"
    assert out.bound == pytest.approx(4.9 - 2.77 * 10.0 / math.sqrt(30), abs=1e-6)
    assert out.bound < 0
    # ... and the z a caller passes is the z that is used.
    loose = call_gate(xs, z=1.645)
    assert loose.status == "ELIGIBLE"
    assert loose.bound == pytest.approx(4.9 - 1.645 * 10.0 / math.sqrt(30), abs=1e-6)


def test_the_standard_deviation_divided_by_n_instead_of_n_minus_1():
    # sd(ddof 1) = 10, sd(ddof 0) = 9.832. Mean 5.0: the bound is -0.0575 with ddof 1 and +0.0275 with
    # ddof 0, so counting the sample as a population waves the side through.
    xs = shaped(30, 5.0, 10.0)
    out = call_gate(xs)
    assert out.sd == pytest.approx(10.0, abs=1e-9)
    assert out.status == "NEGATIVE"
    assert out.bound == pytest.approx(5.0 - 2.77 * 10.0 / math.sqrt(30), abs=1e-6)


def test_a_bound_of_exactly_zero_was_called_eligible():
    # n = 49 (sqrt 7), mean 0.5, sd 1.0 and z 3.5 are all exact in floating point, so the bound is
    # 0.5 - 3.5 * 1.0 / 7.0 = 0.0 exactly: "not above 0" is NEGATIVE, never ELIGIBLE.
    xs = [1.5] * 24 + [-0.5] * 24 + [0.5]
    out = call_gate(xs, z=3.5)
    assert (out.mean, out.sd, out.bound) == (0.5, 1.0, 0.0)
    assert out.status == "NEGATIVE"
    # One hair more of z leaves it negative, one hair less lifts it over the line.
    assert call_gate(xs, z=3.4999).status == "ELIGIBLE" and call_gate(xs, z=3.5001).status == "NEGATIVE"


def test_a_bound_at_or_below_zero_was_called_eligible():
    # The bound sits exactly where mean = z * sd / sqrt(n): "not above 0" is NEGATIVE, never ELIGIBLE.
    sd = 10.0
    edge = Z * sd / math.sqrt(30)
    assert call_gate(shaped(30, edge - 0.01, sd)).status == "NEGATIVE"
    assert call_gate(shaped(30, edge + 0.01, sd)).status == "ELIGIBLE"


def test_the_score_was_not_the_pre_registered_unit_free_score():
    xs = shaped(40, 12.0, 20.0)
    out = call_gate(xs)
    assert out.status == "ELIGIBLE"
    assert out.score == pytest.approx(12.0 / 20.0 - Z / math.sqrt(40), abs=1e-9)
    assert out.mean == pytest.approx(12.0) and out.sd == pytest.approx(20.0)
    assert out.bound == pytest.approx(12.0 - Z * 20.0 / math.sqrt(40))
    # A NEGATIVE side still shows its score, so the page can rank what it refuses.
    assert call_gate(shaped(40, 1.0, 20.0)).score == pytest.approx(1.0 / 20.0 - Z / math.sqrt(40))


def test_a_side_with_no_spread_was_called_eligible():
    out = call_gate([7.5] * 40)
    assert out.status == "INSUFFICIENT", "every sample identical: the spread cannot be measured"
    assert "spread" in out.note and out.score is None
    assert out.n == 40


# ----------------------------------------------------------------------------------------- folds
GOOD_FOLDS = [4.0, 2.5, -1.0, 3.0, 1.0]            # 4 of 5 positive


def test_an_underlying_side_with_one_fold_was_called_eligible():
    xs = shaped(60, 20.0, 15.0)
    assert call_gate(xs, tier="underlying", fold_means=GOOD_FOLDS).status == "ELIGIBLE"
    one = call_gate(xs, tier="underlying", fold_means=[4.0])
    assert one.status == "NEGATIVE" and "fold" in one.note
    assert one.folds_counted == 1
    none = call_gate(xs, tier="underlying", fold_means=None)
    assert none.status == "NEGATIVE" and "fold" in none.note
    assert call_gate(xs, tier="underlying", fold_means=[]).status == "NEGATIVE"


def test_an_underlying_side_with_mostly_negative_folds_was_called_eligible():
    xs = shaped(60, 20.0, 15.0)
    bad = call_gate(xs, tier="underlying", fold_means=[4.0, -1.0, -2.0, -3.0, 1.0])   # 2 of 5 = 40%
    assert bad.status == "NEGATIVE" and "fold" in bad.note
    assert (bad.folds_positive, bad.folds_counted) == (2, 5)
    # Exactly 60% passes ("at least"); one fold less does not.
    edge = call_gate(xs, tier="underlying", fold_means=[4.0, 1.0, 2.0, -1.0, -3.0])
    assert edge.status == "ELIGIBLE" and (edge.folds_positive, edge.folds_counted) == (3, 5)
    assert call_gate(xs, tier="underlying", fold_means=[4.0, 1.0, -2.0, -1.0, -3.0]).status == "NEGATIVE"
    # A fold whose mean is exactly zero is not positive.
    assert call_gate(xs, tier="underlying", fold_means=[4.0, 0.0, 0.0, -1.0, 2.0]).status == "NEGATIVE"
    # The fraction a caller asks for is the fraction that is used.
    assert call_gate(xs, tier="underlying", fold_means=[4.0, 1.0, 2.0, -1.0, -3.0],
                     frac=0.8).status == "NEGATIVE"


def test_a_thin_fold_was_counted_toward_stability():
    xs = shaped(60, 20.0, 15.0)
    means = [1.0, -1.0, -1.0, 2.0, 3.0, -2.0]
    counts = [MIN_FOLD_FIRES, MIN_FOLD_FIRES - 1, MIN_FOLD_FIRES - 2, MIN_FOLD_FIRES, MIN_FOLD_FIRES + 3,
              1]
    # Only folds 0, 3 and 4 hold 5 or more fires: all three are positive.
    ok = call_gate(xs, tier="underlying", fold_means=means, fold_counts=counts)
    assert ok.status == "ELIGIBLE" and (ok.folds_positive, ok.folds_counted) == (3, 3)
    # Counted without regard to fires, 3 of 6 is 50% and fails: the counts are what lets it pass.
    assert call_gate(xs, tier="underlying", fold_means=means).status == "NEGATIVE"
    # Fewer than two folds with enough fires fails the check outright.
    thin = call_gate(xs, tier="underlying", fold_means=[1.0, 2.0, 3.0], fold_counts=[5, 4, 3])
    assert thin.status == "NEGATIVE" and thin.folds_counted == 1
    # Counts that do not line up with the means are unusable, and unusable never passes.
    skew = call_gate(xs, tier="underlying", fold_means=[1.0, 2.0, 3.0], fold_counts=[9, 9])
    assert skew.status == "NEGATIVE" and "fold" in skew.note


def test_a_nonfinite_fold_mean_was_counted_as_a_fold():
    xs = shaped(60, 20.0, 15.0)
    out = call_gate(xs, tier="underlying", fold_means=[3.0, math.nan, math.inf])
    assert out.status == "NEGATIVE"          # one usable fold is not two
    assert out.folds_counted == 1, "a NaN or infinite fold mean was counted as a fold"
    ok = call_gate(xs, tier="underlying", fold_means=[3.0, 2.0, math.nan])
    assert ok.status == "ELIGIBLE" and ok.folds_counted == 2


def test_the_fold_check_was_applied_to_the_option_tier():
    xs = shaped(40, 12.0, 20.0)
    out = call_gate(xs, tier="option", fold_means=None)
    assert out.status == "ELIGIBLE"
    assert out.folds_positive is None and out.folds_counted is None
    # And folds never rescue a failed bound.
    assert call_gate(shaped(40, 0.5, 20.0), tier="underlying", fold_means=GOOD_FOLDS).status == "NEGATIVE"


def test_the_tier_and_the_window_were_dropped_from_the_verdict():
    out = ev.gate(shaped(40, 12.0, 20.0), strategy_id="S-X", side="put", tier="option",
                  units="dollars per contract", z=Z, min_trades=30, fold_means=None,
                  min_fold_fraction=FRAC, window_first=dt.date(2026, 5, 1),
                  window_last=dt.date(2026, 10, 30))
    assert (out.strategy_id, out.side, out.tier, out.units) == ("S-X", "put", "option",
                                                                 "dollars per contract")
    assert (out.window_first, out.window_last) == (dt.date(2026, 5, 1), dt.date(2026, 10, 30))


# ------------------------------------------------------------------------------ the backtest file
def write_doc(path, **overrides):
    doc = {
        "schema": 1, "generated_at": "2026-11-03T02:00:00-05:00", "git_sha": "abc1234",
        "z": 2.77, "min_trades": 30, "min_fold_fraction": 0.6,
        "hurdle": {"bp": 3.5, "how": "median round-trip friction", "window_first": "2026-05-01",
                   "window_last": "2026-10-30", "n": 120},
        "data": {},
        "sides": [{
            "strategy_id": SID, "side": "call",
            "underlying": {"samples_bp": [1.0, 2.0, None, 3.5], "fold_labels": ["2024", "2025"],
                           "fold_means": [1.5, 2.5], "first": "2024-01-02", "last": "2025-12-30"},
            "option": {"samples_dollars": [5.0, -2.0], "first": "2026-05-04", "last": "2026-10-29"},
        }],
    }
    doc.update(overrides)
    path.write_text(json.dumps(doc))
    return doc


def test_a_missing_backtest_file_raised(tmp_path):
    out = ev.load_backtest(tmp_path / "nowhere" / "backtest.json")
    assert out.status == "missing" and not out.sides
    assert out.note


def test_an_unreadable_backtest_file_raised(tmp_path):
    bad = tmp_path / "backtest.json"
    bad.write_text("{this is not json")
    out = ev.load_backtest(bad)
    assert out.status == "unreadable" and not out.sides
    bad.write_bytes(b"\xff\xfe\x00 not utf-8")
    assert ev.load_backtest(bad).status == "unreadable"
    bad.write_text("")
    assert ev.load_backtest(bad).status == "unreadable"
    assert ev.load_backtest(tmp_path).status == "unreadable", "a directory in place of the file raised"


def test_a_backtest_with_another_schema_number_was_read_as_this_one(tmp_path):
    f = tmp_path / "backtest.json"
    write_doc(f, schema=2)
    out = ev.load_backtest(f)
    assert out.status == "wrong_schema" and not out.sides
    assert "2" in out.note
    write_doc(f, schema=True)            # True == 1 in Python; it is not the integer 1
    assert ev.load_backtest(f).status == "wrong_schema"
    f.write_text(json.dumps([1, 2, 3]))
    assert ev.load_backtest(f).status == "wrong_schema"


@pytest.mark.parametrize("drop", ["generated_at", "git_sha", "hurdle", "sides"])
def test_a_backtest_missing_a_top_level_field_was_read_as_complete(tmp_path, drop):
    f = tmp_path / "backtest.json"
    doc = write_doc(f)
    del doc[drop]
    f.write_text(json.dumps(doc))
    out = ev.load_backtest(f)
    assert out.status == "wrong_schema" and not out.sides
    assert drop in out.note


@pytest.mark.parametrize("path", [
    ("underlying",), ("option",), ("underlying", "samples_bp"), ("underlying", "fold_means"),
    ("underlying", "fold_labels"), ("option", "samples_dollars"), ("strategy_id",), ("side",),
])
def test_a_backtest_side_missing_a_field_was_read_as_complete(tmp_path, path):
    f = tmp_path / "backtest.json"
    doc = write_doc(f)
    node = doc["sides"][0]
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    f.write_text(json.dumps(doc))
    out = ev.load_backtest(f)
    assert out.status == "wrong_schema" and not out.sides, path


def test_a_backtest_side_with_an_unknown_direction_or_a_duplicate_key_was_read(tmp_path):
    f = tmp_path / "backtest.json"
    doc = write_doc(f)
    doc["sides"][0]["side"] = "straddle"
    f.write_text(json.dumps(doc))
    assert ev.load_backtest(f).status == "wrong_schema"
    doc = write_doc(f)
    doc["sides"].append(json.loads(json.dumps(doc["sides"][0])))
    f.write_text(json.dumps(doc))
    assert ev.load_backtest(f).status == "wrong_schema"


def test_a_good_backtest_file_was_not_read(tmp_path):
    f = tmp_path / "backtest.json"
    write_doc(f)
    out = ev.load_backtest(f)
    assert out.status == "ok"
    assert (out.generated_at, out.git_sha, out.hurdle_bp) == ("2026-11-03T02:00:00-05:00", "abc1234", 3.5)
    side = out.sides[(SID, "call")]
    assert side.samples_dollars == (5.0, -2.0)
    assert side.fold_labels == ("2024", "2025") and side.fold_means == (1.5, 2.5)
    assert (side.underlying_first, side.underlying_last) == (dt.date(2024, 1, 2), dt.date(2025, 12, 30))
    assert (side.option_first, side.option_last) == (dt.date(2026, 5, 4), dt.date(2026, 10, 29))
    # A null sample is unknown. It is kept as NaN so the gate drops and counts it; it is never 0.0.
    assert math.isnan(side.samples_bp[2]) and side.samples_bp[:2] == (1.0, 2.0)


def test_a_missing_hurdle_was_read_as_zero(tmp_path):
    f = tmp_path / "backtest.json"
    write_doc(f, hurdle={"bp": None})
    out = ev.load_backtest(f)
    assert out.status == "ok" and out.hurdle_bp is None


# ------------------------------------------------------------------------------------- the table
def bt_side(*, bp=(), folds=(), dollars=(), counts=None, sid=SID, side="call",
            ufirst=dt.date(2024, 1, 2), ulast=dt.date(2025, 12, 30),
            ofirst=dt.date(2026, 5, 4), olast=dt.date(2026, 10, 29)):
    return ev.BacktestSide(
        strategy_id=sid, side=side, samples_bp=tuple(bp), fold_labels=tuple(str(i) for i in
                                                                        range(len(folds))),
        fold_means=tuple(folds), fold_counts=None if counts is None else tuple(counts),
        underlying_first=ufirst, underlying_last=ulast, samples_dollars=tuple(dollars),
        option_first=ofirst, option_last=olast)


def backtest(*sides, status="ok"):
    return ev.BacktestEvidence(status=status, sides={(s.strategy_id, s.side): s for s in sides},
                               generated_at="2026-11-03T02:00:00-05:00", git_sha="abc1234",
                               hurdle_bp=3.5, note="")


def shadow(pnl, *, n=0, sid=SID, side="call", stale=False, closed=True):
    bar_end = dt.datetime(2026, 11, 3, 10, 0, tzinfo=ET) + dt.timedelta(minutes=n)
    return ShadowTrade(
        strategy_id=sid, side=side, bar_end=bar_end, contract="TSLA261120C00450000", entry_at=bar_end,
        entry_ask=1.50, exit_at=bar_end + dt.timedelta(minutes=30) if closed else None,
        exit_bid=1.60 if closed else None, exit_reason="quick_profit" if closed else None,
        pnl_dollars=pnl, stale_quotes=stale)


def run_table(bt, trades=(), **kw):
    kw.setdefault("z", Z)
    kw.setdefault("min_trades", MIN_TRADES_FLOOR)
    kw.setdefault("min_fold_fraction", FRAC)
    return ev.table(bt, list(trades), **kw)


UNDER_OK = dict(bp=shaped(60, 20.0, 15.0), folds=GOOD_FOLDS)


def test_the_option_tier_was_chosen_with_29_trades():
    opt29 = shaped(29, 30.0, 10.0)
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)))[(SID, "call")]
    assert out.tier == "underlying" and out.n == 60 and out.status == "ELIGIBLE", out
    # One more closed shadow trade makes it 30: now the money tier decides.
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [shadow(30.0)])[(SID, "call")]
    assert out.tier == "option" and out.n == 30, out
    # And 30 backtest trades alone decide it too.
    out = run_table(backtest(bt_side(dollars=shaped(30, 30.0, 10.0), **UNDER_OK)))[(SID, "call")]
    assert out.tier == "option" and out.n == 30


def test_a_stale_shadow_trade_was_counted_as_evidence():
    opt29 = shaped(29, 30.0, 10.0)
    stale = shadow(5000.0, stale=True)
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [stale])[(SID, "call")]
    assert out.tier == "underlying" and out.n == 60, "a stale-quote trade made the 30th option sample"
    # Positive control: the same trade, not stale, is the 30th sample and its pnl is in the statistic.
    fresh = shadow(5000.0, stale=False)
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [fresh])[(SID, "call")]
    assert out.tier == "option" and out.n == 30
    assert out.mean == pytest.approx(statistics.fmean([*opt29, 5000.0]))


def test_an_open_shadow_trade_was_counted_as_evidence():
    opt29 = shaped(29, 30.0, 10.0)
    # An open trade carries no result. A record that wrongly carries one is still open.
    open_trade = shadow(999.0, closed=False)
    assert not open_trade.closed
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [open_trade])[(SID, "call")]
    assert out.tier == "underlying" and out.n == 60, "an open trade made the 30th option sample"
    # A closed trade whose result is unknown is not zero either.
    unknown = shadow(None)
    out = run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [unknown])[(SID, "call")]
    assert out.tier == "underlying"
    nan = shadow(math.nan)
    assert run_table(backtest(bt_side(dollars=opt29, **UNDER_OK)), [nan])[(SID, "call")].tier == \
        "underlying"


def test_a_shadow_trade_was_pooled_into_the_wrong_side():
    opt29 = shaped(29, 30.0, 10.0)
    bt = backtest(bt_side(dollars=opt29, **UNDER_OK), bt_side(side="put", dollars=opt29, **UNDER_OK),
                  bt_side(sid="S-OTHER", dollars=opt29, **UNDER_OK))
    out = run_table(bt, [shadow(30.0, side="put"), shadow(30.0, sid="S-OTHER")])
    assert out[(SID, "call")].tier == "underlying" and out[(SID, "call")].n == 60
    assert out[(SID, "put")].tier == "option" and out[(SID, "put")].n == 30
    assert out[("S-OTHER", "call")].tier == "option" and out[("S-OTHER", "call")].n == 30


def test_the_table_ignored_the_z_it_was_given():
    xs = shaped(30, 4.9, 10.0)            # NEGATIVE at 2.77, ELIGIBLE at 1.645
    bt = backtest(bt_side(dollars=xs, **UNDER_OK))
    assert run_table(bt)[(SID, "call")].status == "NEGATIVE"
    assert run_table(bt, z=1.645)[(SID, "call")].status == "ELIGIBLE"
    # The floor and the fold fraction pass through as well.
    assert run_table(bt, z=1.645, min_trades=100)[(SID, "call")].status != "ELIGIBLE"


def test_the_underlying_tier_lost_its_folds_in_the_table():
    bt = backtest(bt_side(bp=shaped(60, 20.0, 15.0), folds=[4.0, -1.0, -2.0, -3.0, 1.0]))
    out = run_table(bt)[(SID, "call")]
    assert out.tier == "underlying" and out.status == "NEGATIVE" and "fold" in out.note
    assert (out.folds_positive, out.folds_counted) == (2, 5)
    thin = backtest(bt_side(bp=shaped(60, 20.0, 15.0), folds=[1.0, -1.0, -1.0, 2.0, 3.0, -2.0],
                            counts=[5, 4, 3, 5, 8, 1]))
    out = run_table(thin)[(SID, "call")]
    assert out.status == "ELIGIBLE" and (out.folds_positive, out.folds_counted) == (3, 3)


def test_a_side_with_no_data_was_not_no_evidence():
    out = run_table(backtest(bt_side()))[(SID, "call")]
    assert out.status == "NO_EVIDENCE" and out.n == 0 and out.tier is None
    # Some data in either tier is not "no evidence", just not enough.
    few = run_table(backtest(bt_side(bp=[1.0, 2.0, 3.0])))[(SID, "call")]
    assert few.status == "INSUFFICIENT" and few.n == 3 and few.tier == "underlying"
    only_shadow = run_table(backtest(bt_side()), [shadow(4.0)])[(SID, "call")]
    assert only_shadow.status == "INSUFFICIENT" and only_shadow.n == 1


def test_a_missing_backtest_hid_the_shadow_book():
    gone = ev.BacktestEvidence(status="missing", note="no file")
    trades = [shadow(10.0 + i % 5, n=i) for i in range(35)]
    other = [shadow(3.0, n=100 + i, sid="S-FEW") for i in range(4)]
    out = run_table(gone, trades + other)
    full = out[(SID, "call")]
    assert full.tier == "option" and full.n == 35 and full.status == "ELIGIBLE"
    assert "backtest" in full.note and "missing" in full.note
    few = out[("S-FEW", "call")]
    assert few.tier == "option" and few.status == "INSUFFICIENT" and few.n == 4
    assert (SID, "put") not in out, "a side with no shadow trade and no backtest was invented"
    # The ids a caller names are all present, and the rest are NO_EVIDENCE with the reason.
    out = run_table(gone, trades, strategy_ids=[SID, "S-NONE"])
    assert out[("S-NONE", "put")].status == "NO_EVIDENCE" and out[("S-NONE", "call")].n == 0
    assert "missing" in out[("S-NONE", "call")].note
    assert out[(SID, "put")].status == "NO_EVIDENCE"
    assert out[(SID, "call")].status == "ELIGIBLE"


def test_a_backtest_that_was_not_ok_still_served_its_samples():
    bt = ev.BacktestEvidence(status="wrong_schema", note="schema 2",
                             sides={(SID, "call"): bt_side(dollars=shaped(40, 30.0, 10.0), **UNDER_OK)})
    out = run_table(bt)
    assert (SID, "call") not in out or out[(SID, "call")].status != "ELIGIBLE", \
        "samples from a file that did not validate were used"


def test_a_fire_the_backtest_already_holds_was_counted_again_from_the_shadow_book():
    opt29 = shaped(29, 30.0, 10.0)
    inside = shadow(30.0, n=1)                                        # entered 3 Nov (ET)
    inside = ShadowTrade(**{**vars(inside), "bar_end": dt.datetime(2026, 10, 29, 10, 0, tzinfo=ET),
                            "entry_at": dt.datetime(2026, 10, 29, 10, 1, tzinfo=ET),
                            "exit_at": dt.datetime(2026, 10, 29, 10, 30, tzinfo=ET)})
    after = shadow(30.0, n=2)                                         # entered 3 Nov
    bt = backtest(bt_side(dollars=opt29, olast=dt.date(2026, 10, 29), **UNDER_OK))
    # The default is the spec: every closed, fresh shadow trade is pooled.
    assert run_table(bt, [inside, after])[(SID, "call")].n == 31
    # With the backtest's window end given, the trade the recorded books already hold is not counted twice.
    out = run_table(bt, [inside, after], exclude_shadow_through=dt.date(2026, 10, 29))[(SID, "call")]
    assert out.tier == "option" and out.n == 30, "the 29 + 1 new trade make 30"
    assert run_table(bt, [inside], exclude_shadow_through=dt.date(2026, 10, 29))[(SID, "call")].tier \
        == "underlying", "a trade inside the backtest window made the 30th option sample"
    # The day itself is excluded and the next day is not.
    assert run_table(bt, [after], exclude_shadow_through=dt.date(2026, 11, 3))[(SID, "call")].n == 60
    assert run_table(bt, [after], exclude_shadow_through=dt.date(2026, 11, 2))[(SID, "call")].n == 30


def test_the_windows_were_dropped_from_the_table():
    opt = shaped(30, 30.0, 10.0)
    out = run_table(backtest(bt_side(dollars=opt, **UNDER_OK)), [shadow(5.0)])[(SID, "call")]
    assert out.tier == "option"
    assert out.window_first == dt.date(2026, 5, 4)
    assert out.window_last == dt.date(2026, 11, 3), "the window did not reach the shadow trades"
    under = run_table(backtest(bt_side(dollars=shaped(29, 30.0, 10.0), **UNDER_OK)))[(SID, "call")]
    assert (under.window_first, under.window_last) == (dt.date(2024, 1, 2), dt.date(2025, 12, 30))


def test_a_shadow_trade_closed_after_the_close_was_dated_by_the_utc_day():
    # 21:34 Eastern on 3 Nov is already 4 Nov in UTC (CLAUDE.md section 1).
    late = dt.datetime(2026, 11, 3, 21, 34, tzinfo=ET)
    t = ShadowTrade(strategy_id=SID, side="call", bar_end=late, contract="X", entry_at=late,
                    entry_ask=1.0, exit_at=late + dt.timedelta(minutes=1), exit_bid=1.1,
                    exit_reason="time", pnl_dollars=3.0)
    opt29 = shaped(29, 30.0, 10.0)
    out = run_table(backtest(bt_side(dollars=opt29, ofirst=None, olast=None, **UNDER_OK)), [t])
    ev_ = out[(SID, "call")]
    assert ev_.tier == "option"
    assert (ev_.window_first, ev_.window_last) == (dt.date(2026, 11, 3), dt.date(2026, 11, 3))


def test_a_full_file_round_trip_judged_a_side_it_should_not_have(tmp_path):
    f = tmp_path / "backtest.json"
    write_doc(f)
    out = run_table(ev.load_backtest(f))
    only = out[(SID, "call")]
    assert only.status == "INSUFFICIENT" and only.tier == "underlying"
    assert only.n == 3, "the null sample was counted or the file's samples were not read"
    assert "non-finite" in only.note
