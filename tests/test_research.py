"""Metrics that refuse to overclaim, and the Arena pipeline."""
import random

import pytest

from tbot.research.metrics import (
    MIN_SAMPLE,
    TradeResult,
    compute_metrics,
    deflated_sharpe,
    max_drawdown,
    wilson_interval,
)
from tbot.research.strategy import (
    RANK_WEIGHTS,
    Category,
    Evaluation,
    Horizon,
    StrategySpec,
    Verdict,
    correlation,
    diversity_check,
    eliminate,
    rank,
)


def trade(pnl, *, friction=15.0, fees=0.1, provenance="R") -> TradeResult:
    return TradeResult(pnl=pnl, gross_pnl=pnl + friction + fees, friction=friction,
                       fees=fees, held_s=3600, provenance=provenance)


def spec(sid="S1", **kw) -> StrategySpec:
    base = dict(
        strategy_id=sid, name="Test", category=Category.MOMENTUM, horizon=Horizon.SWING,
        entry_rule="buy when RSI(14) closes below 30 and event class is DELIVERIES",
        exit_rule="close when RSI(14) closes above 55 or after 5 sessions",
        stop_rule="exit if the option loses 40 percent of its debit",
        take_profit_rule="exit at ten times measured round-trip friction",
        filters="only when spread is at most 5 percent of mid",
        position_sizing="one contract, at most 25 percent of capital",
        when_not_to_trade="never into a front-month volatility kink above 15 points",
        hypothesis="oversold readings after a delivery release mean-revert",
        why_edge="retail overreaction to a scheduled number",
        main_risk="the move continues and theta compounds the loss",
    )
    base.update(kw)
    return StrategySpec(**base)


# --------------------------------------------------------------- sample floor
def test_a_small_sample_is_reported_as_insufficient_not_as_a_result():
    """EC-49: eight trades is noise, and must never be quoted as a win rate."""
    m = compute_metrics([trade(100) for _ in range(8)])
    assert m.insufficient
    assert m.win_rate is None
    assert "below the floor" in m.reason
    assert "INSUFFICIENT" in m.summary()


def test_the_floor_is_thirty_trades():
    assert MIN_SAMPLE == 30
    assert not compute_metrics([trade(10) for _ in range(30)]).insufficient
    assert compute_metrics([trade(10) for _ in range(29)]).insufficient


def test_totals_are_still_reported_below_the_floor():
    """Cost totals are facts even when the statistics are not."""
    m = compute_metrics([trade(100) for _ in range(5)])
    assert m.total_pnl == pytest.approx(500)
    assert m.total_friction == pytest.approx(75)


# ------------------------------------------------------------------ intervals
def test_win_rate_carries_a_wilson_interval():
    rng = random.Random(1)
    m = compute_metrics([trade(10 if rng.random() < 0.6 else -10) for _ in range(200)])
    lo, hi = m.win_rate_ci
    assert lo < m.win_rate < hi
    assert lo >= 0.0 and hi <= 1.0


def test_a_wider_interval_for_a_smaller_sample():
    small = wilson_interval(18, 30)
    large = wilson_interval(180, 300)
    assert (small[1] - small[0]) > (large[1] - large[0])


def test_wilson_never_goes_below_zero_or_above_one():
    assert wilson_interval(0, 30)[0] >= 0.0
    assert wilson_interval(30, 30)[1] <= 1.0


def test_expectancy_carries_a_bootstrap_interval():
    m = compute_metrics([trade(5) for _ in range(50)])
    lo, hi = m.expectancy_ci
    assert lo <= m.expectancy <= hi


def test_a_coin_flip_strategy_has_an_interval_spanning_zero():
    """The whole point: an edge must be distinguishable from luck."""
    rng = random.Random(3)
    m = compute_metrics([trade(rng.choice([100, -100])) for _ in range(100)])
    lo, hi = m.expectancy_ci
    assert lo < 0 < hi


# ------------------------------------------------------------------- costs
def test_cost_share_shows_where_an_apparent_edge_goes():
    m = compute_metrics([trade(50, friction=30) for _ in range(40)])
    assert m.cost_share > 0.3


def test_a_gross_winner_can_be_a_net_loser_after_friction():
    m = compute_metrics([trade(-5, friction=20) for _ in range(40)])
    assert m.gross_pnl > 0 > m.total_pnl


# -------------------------------------------------------------- provenance
def test_mixed_provenance_reports_at_the_weakest_tier():
    """EC-48: a headline metric must never be flattered by synthetic fills."""
    trades = [trade(10, provenance="R") for _ in range(35)]
    trades += [trade(10, provenance="M") for _ in range(5)]
    assert compute_metrics(trades).provenance == "M"


def test_pure_recorded_data_reports_as_recorded():
    assert compute_metrics([trade(10) for _ in range(35)]).provenance == "R"


# ------------------------------------------------------------------- other
def test_max_drawdown_measures_peak_to_trough():
    assert max_drawdown([100, 120, 60, 90]) == pytest.approx(0.5)


def test_max_drawdown_of_a_rising_curve_is_zero():
    assert max_drawdown([100, 110, 120]) == 0.0


def test_deflated_sharpe_discounts_for_the_number_of_trials():
    """EC-46: 432 variants produce an expected maximum Sharpe near 3 under the null."""
    raw = 2.0
    assert deflated_sharpe(raw, n_trials=432, n_obs=250) < raw
    assert deflated_sharpe(raw, n_trials=1, n_obs=250) == raw


# ----------------------------------------------------------------- testability
def test_a_vague_strategy_is_rejected_before_it_costs_anything():
    ok, problems = spec(entry_rule="buy when it looks strong").is_testable()
    assert not ok
    assert any("subjective" in p for p in problems)


def test_a_missing_rule_is_rejected():
    ok, _problems = spec(stop_rule="").is_testable()
    assert not ok


def test_an_inverted_delta_band_is_rejected():
    ok, problems = spec(delta_min=0.7, delta_max=0.3).is_testable()
    assert not ok
    assert any("delta" in p for p in problems)


def test_a_fully_specified_strategy_passes():
    ok, problems = spec().is_testable()
    assert ok, problems


def test_a_spec_has_nowhere_to_record_a_result():
    """The guide's central rule, enforced structurally: a model proposing a
    strategy has no field in which to assert how it performed."""
    fields = set(StrategySpec.__slots__)
    # Rule fields legitimately mention profit; result fields are what must not exist.
    rule_fields = {f for f in fields if f.endswith(("_rule", "_rules"))}
    outcome_fields = fields - rule_fields
    for forbidden in ("pnl", "win_rate", "sharpe", "return", "backtest",
                      "profit", "score", "result", "equity"):
        offenders = [f for f in outcome_fields if forbidden in f]
        assert not offenders, f"a spec must not carry {offenders}"


def test_the_params_hash_is_stable_and_sensitive():
    assert spec().params_hash() == spec().params_hash()
    assert spec().params_hash() != spec(delta_min=0.45).params_hash()


# ----------------------------------------------------------------- elimination
def test_a_negative_expectancy_strategy_is_eliminated():
    m = compute_metrics([trade(-10) for _ in range(40)])
    verdict, reasons = eliminate(m)
    assert verdict is Verdict.ELIMINATE
    assert any("expectancy" in r for r in reasons)


def test_an_untested_strategy_is_reviewed_not_eliminated():
    """Discarding for lack of evidence is as wrong as promoting."""
    verdict, reasons = eliminate(compute_metrics([trade(10) for _ in range(5)]))
    assert verdict is Verdict.REVIEW
    assert "insufficient" in reasons[0]


def test_a_strategy_whose_interval_spans_zero_is_eliminated():
    rng = random.Random(5)
    m = compute_metrics([trade(rng.choice([80, -80])) for _ in range(100)])
    verdict, reasons = eliminate(m)
    assert verdict is Verdict.ELIMINATE
    assert any("interval includes zero" in r for r in reasons)


def test_a_consistent_winner_is_kept():
    rng = random.Random(11)
    m = compute_metrics([trade(rng.uniform(20, 60)) for _ in range(60)])
    verdict, reasons = eliminate(m)
    assert verdict is Verdict.KEEP, reasons


# -------------------------------------------------------------------- ranking
def test_ranking_uses_the_documented_weights():
    assert RANK_WEIGHTS == {
        "performance": 0.30, "risk_adjusted": 0.25, "consistency": 0.20,
        "drawdown": 0.15, "robustness": 0.10,
    }
    assert sum(RANK_WEIGHTS.values()) == pytest.approx(1.0)


def test_ranking_excludes_anything_below_the_sample_floor():
    """A leaderboard mixing 200 trades with 8 is worse than none."""
    rng = random.Random(2)
    good = Evaluation(spec=spec("BIG"),
                      metrics=compute_metrics([trade(rng.uniform(10, 40)) for _ in range(80)]))
    tiny = Evaluation(spec=spec("TINY"),
                      metrics=compute_metrics([trade(500) for _ in range(4)]))
    ranked = rank([good, tiny])
    assert [e.spec.strategy_id for e in ranked] == ["BIG"]


def test_ranking_orders_by_score():
    rng = random.Random(4)
    a = Evaluation(spec=spec("A"),
                   metrics=compute_metrics([trade(rng.uniform(20, 50)) for _ in range(60)]))
    b = Evaluation(spec=spec("B"),
                   metrics=compute_metrics([trade(rng.uniform(-5, 10)) for _ in range(60)]))
    ranked = rank([a, b])
    assert ranked[0].spec.strategy_id == "A"
    assert ranked[0].score >= ranked[1].score


def test_ranking_an_empty_field_returns_nothing():
    assert rank([]) == []


# ------------------------------------------------------------------ diversity
def test_identical_strategies_are_flagged_as_one():
    """Five finalists moving together are not five strategies."""
    series = [1.0, -2.0, 3.0, -1.0, 2.0, 0.5]
    pairs = diversity_check({"A": series, "B": list(series), "C": [-x for x in series]})
    names = {frozenset((a, b)) for a, b, _ in pairs}
    assert frozenset(("A", "B")) in names
    assert frozenset(("A", "C")) not in names


def test_uncorrelated_strategies_are_not_flagged():
    rng = random.Random(9)
    a = [rng.gauss(0, 1) for _ in range(200)]
    b = [rng.gauss(0, 1) for _ in range(200)]
    assert diversity_check({"A": a, "B": b}) == []


def test_correlation_refuses_a_tiny_sample():
    assert correlation([1.0, 2.0], [1.0, 2.0]) is None


def test_correlation_of_a_flat_series_is_undefined_not_zero():
    assert correlation([1.0, 1.0, 1.0, 1.0], [1.0, 2.0, 3.0, 4.0]) is None
