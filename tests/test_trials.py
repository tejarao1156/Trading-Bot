"""Counting the search, so a result from it can be read honestly."""
import datetime as dt

import pytest

from tbot.research.trials import (
    TrialRegistry,
    deflated_sharpe,
    expected_max_sharpe_from_noise,
    minimum_backtest_length,
)

NOW = dt.datetime(2026, 9, 8, 12, 0, tzinfo=dt.UTC)


def test_noise_alone_produces_a_large_sharpe_once_you_try_a_few_things():
    """The arithmetic that makes an uncounted search uninterpretable.

    Bailey, Borwein, Lopez de Prado and Zhu: with strategies whose true Sharpe is
    exactly zero, the expected *best* in-sample Sharpe rises steeply with the
    number tried. Their published anchor is that ten configurations yield an
    expected in-sample Sharpe of about 1.57 from pure noise.
    """
    assert expected_max_sharpe_from_noise(10) == pytest.approx(1.57, abs=0.05)
    assert (expected_max_sharpe_from_noise(2)
            < expected_max_sharpe_from_noise(10)
            < expected_max_sharpe_from_noise(100))
    assert expected_max_sharpe_from_noise(1) == 0.0, "one try searches nothing"


def test_more_configurations_demand_more_history():
    """MinBTL ~ 2 ln(N) / SR^2. Ten configurations need about 4.6 years at a
    target Sharpe of 1.0, and a hundred need 9.2."""
    assert minimum_backtest_length(10, 1.0) == pytest.approx(4.605, abs=0.01)
    assert minimum_backtest_length(100, 1.0) == pytest.approx(9.21, abs=0.01)
    assert minimum_backtest_length(100) > minimum_backtest_length(10)


def test_a_two_week_run_cannot_honestly_support_even_two_variants():
    """Ten trading days is 0.04 years. Whatever N is, MinBTL exceeds it at
    once -- which is why the learning run is a systems test and not an
    experiment, and why that has to be said before it starts rather than after
    its numbers are read."""
    two_weeks_in_years = 10 / 252
    assert minimum_backtest_length(2, 1.0) > two_weeks_in_years


def test_a_strong_looking_sharpe_deflates_once_the_search_is_counted():
    """The same observed number means different things after 1 try and after 50."""
    honest = deflated_sharpe(2.0, n_trials=1, n_observations=500)
    searched = deflated_sharpe(2.0, n_trials=200, n_observations=500)
    assert honest > searched
    assert searched < 0.95, "a heavily searched result is not evidence of skill"


def test_fat_tails_are_not_assumed_away():
    """Option returns are strongly right-skewed and fat-tailed. Assuming
    normality flatters exactly the payoff shape this account trades.

    Measured on this project's own 6,216-trade modelled backtest, the top five
    trades produced 57% of all gross profit -- that is the distribution being
    corrected for, not a hypothetical one.

    The observed Sharpe has to sit *above* the noise benchmark for the
    comparison to mean anything. Below it the numerator is negative and a wider
    denominator pulls the result back toward the middle, so fat tails appear to
    help; the result is already "no evidence" in that region and the comparison
    is vacuous. This test deliberately sits above the benchmark.
    """
    n_trials, observed = 10, 2.2
    assert observed > expected_max_sharpe_from_noise(n_trials)

    normal = deflated_sharpe(observed, n_trials, 30, skew=0.0, kurtosis=3.0)
    fat = deflated_sharpe(observed, n_trials, 30, skew=-1.0, kurtosis=12.0)
    assert fat < normal, "fat tails must reduce confidence, not raise it"
    assert normal > 0.95 > fat


# ------------------------------------------------------------------ registry
def test_the_count_includes_configurations_that_were_abandoned():
    """The ones a selective memory drops, and dropping them turns a search into
    a discovery."""
    r = TrialRegistry()
    r.record({"rsi_high": 70}, now=NOW, outcome="abandoned")
    r.record({"rsi_high": 65}, now=NOW, outcome="abandoned")
    r.record({"rsi_high": 60}, now=NOW, outcome="adopted")
    assert r.n == 3


def test_the_same_configuration_twice_is_one_trial():
    r = TrialRegistry()
    r.record({"dte": 30}, now=NOW)
    r.record({"dte": 30}, now=NOW)
    assert r.n == 1
    assert next(iter(r.trials.values()))["times"] == 2


def test_key_order_does_not_change_the_identity_of_a_configuration():
    r = TrialRegistry()
    r.record({"a": 1, "b": 2}, now=NOW)
    r.record({"b": 2, "a": 1}, now=NOW)
    assert r.n == 1


def test_the_count_survives_a_restart(tmp_path):
    """A count that resets is indistinguishable from having tried fewer things,
    which is the misreport this module exists to prevent."""
    p = tmp_path / "trials.json"
    first = TrialRegistry(path=p)
    for i in range(7):
        first.record({"variant": i}, now=NOW)
    assert first.n == 7

    reopened = TrialRegistry(path=p)
    assert reopened.n == 7, "the search was forgotten across a restart"


def test_the_verdict_reports_the_benchmark_the_result_has_to_beat():
    r = TrialRegistry()
    for i in range(50):
        r.record({"v": i}, now=NOW)
    v = r.verdict(observed_sharpe=1.2, n_observations=300)
    assert v["n_trials"] == 50
    assert v["noise_benchmark_sharpe"] > 1.2
    assert v["beats_noise"] is False
    assert v["deflated_sharpe"] < 0.95


def test_an_unreadable_registry_does_not_silently_restart_the_count(tmp_path):
    """An empty registry claims nothing was ever tried."""
    p = tmp_path / "trials.json"
    p.write_text("{ this is not json")
    r = TrialRegistry(path=p)
    assert r.n == 0
    assert r.load() is False, "a parse failure must be reported, not absorbed"
