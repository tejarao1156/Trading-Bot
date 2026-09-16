"""The gate, tested against the three real mistakes of 2026-09-16.

Each of these was believed at the time. If the gate would have admitted any of
them it is not a gate, so they are the test.
"""
from __future__ import annotations

from tbot.learning.evidence import (
    MIN_INDEPENDENT,
    Claim,
    admits,
    independent_windows,
)


def _claim(**kw):
    base = dict(name="test", wins=20, n=30, base_rate=0.50, break_even=0.70,
                hypotheses_tested=1, out_of_sample=True, drift_removed=True)
    base.update(kw)
    return Claim(**base)


# ======================================== mistake 1: the sample's own drift
def test_it_refuses_the_credit_spread_that_was_seventy_percent_drift():
    """Measured +6.1% expectancy, 69.3% win rate, on five sessions in which
    TSLA drifted down 0.108% per 2-hour window. De-meaned, the expectancy fell
    from +$9.45 to +$2.83 -- 70% of it was the drift."""
    v = admits(_claim(name="call credit spread", wins=69, n=100,
                      drift_removed=False))
    assert v.refused
    assert "drift" in v.reason


# ==================================== mistake 2: measuring against 50%, not base
def test_it_refuses_the_eighty_one_percent_that_was_the_base_rate():
    """"RSI>=55, go short" scored 81.6% over 2-hour windows. TSLA fell on 62%
    of those windows, so "go short" started at 62% knowing nothing. Against 50%
    it looks like a discovery; against the base rate it is +19pp with n=49."""
    v = admits(_claim(name="RSI>=55 short", wins=40, n=49, base_rate=0.62,
                      break_even=0.70, hypotheses_tested=12))
    assert v.refused
    assert "base rate" in v.reason or "independent observations" in v.reason


def test_the_same_claim_measured_against_fifty_percent_would_have_passed():
    """The counterfactual, so the base-rate rule is shown to be load-bearing
    rather than decorative."""
    against_base = admits(_claim(wins=90, n=100, base_rate=0.62, break_even=0.60,
                                 hypotheses_tested=1))
    against_coin = admits(_claim(wins=90, n=100, base_rate=0.50, break_even=0.60,
                                 hypotheses_tested=1))
    assert against_coin.admitted
    assert against_base.admitted  # 90% clears even a 62% base -- as it should
    # but a 68% rate clears a coin flip and not the real base:
    a = admits(_claim(wins=68, n=100, base_rate=0.62, break_even=0.55))
    b = admits(_claim(wins=68, n=100, base_rate=0.50, break_even=0.55))
    assert b.admitted and a.refused, "the base rate is not actually being used"


# =========================== mistake 3: overlapping windows counted as independent
def test_overlapping_windows_are_not_independent_observations():
    """344 two-hour windows drawn from 374 five-minute bars share all but one
    bar with their neighbours. The effective count is 374 // 24 = 15, and a
    claim at z=5.36 on 344 was p=0.35 on 15."""
    assert independent_windows(374, 24) == 15
    assert independent_windows(374, 1) == 374
    assert independent_windows(0, 24) == 0


def test_it_refuses_the_morning_effect_at_its_real_sample_size():
    """68.1% with z=5.36 on the overlapping count; three observations on the
    honest one."""
    v = admits(_claim(name="mornings rise", wins=2, n=3, base_rate=0.375))
    assert v.refused
    assert f"floor of {MIN_INDEPENDENT}" in v.reason


# ========================================================= the other guards
def test_it_refuses_an_in_sample_result_however_good():
    """A rule chosen after seeing the outcome describes the past."""
    v = admits(_claim(wins=99, n=100, out_of_sample=False))
    assert v.refused and "in-sample" in v.reason


def test_searching_harder_raises_the_bar():
    """Twelve rules tried and the best at z=2.42 is noise; alone it is a finding.

    Same data, same rate -- only the honesty about how much was searched
    changes, and it must change the verdict.
    """
    one = admits(_claim(wins=62, n=100, base_rate=0.50, break_even=0.52,
                        hypotheses_tested=1))
    many = admits(_claim(wins=62, n=100, base_rate=0.50, break_even=0.52,
                         hypotheses_tested=40))
    assert one.admitted, "a single well-powered test should pass"
    assert many.refused, "forty hypotheses did not raise the bar"
    assert many.lower_bound < one.lower_bound


def test_an_edge_that_does_not_pay_for_itself_is_refused_by_name():
    """Beating the base rate is not enough; it has to beat the toll. The
    distinction matters because the reason reaches an operator."""
    # 140/200 = 70%, which is EXACTLY break-even -- so the point estimate
    # ties and the lower bound cannot clear it.
    v = admits(_claim(wins=140, n=200, base_rate=0.50, break_even=0.70))
    assert v.refused
    assert "break-even" in v.reason or "does not pay" in v.reason


def test_it_reads_the_lower_bound_and_never_the_point_estimate():
    """Every one of the three mistakes reported a point estimate.

    A claim whose observed rate clears the bar but whose lower bound does not
    must be refused -- that is the entire difference between this gate and
    believing the headline.
    """
    v = admits(_claim(wins=16, n=20, base_rate=0.50, break_even=0.70))
    assert 16 / 20 > 0.70          # the point estimate clears it
    assert v.refused               # the gate does not


def test_a_genuine_edge_is_admitted():
    """The gate must be passable, or it is just an off switch."""
    v = admits(_claim(name="real", wins=340, n=500, base_rate=0.50,
                      break_even=0.55, hypotheses_tested=5))
    assert v.admitted, v.reason
    assert v.lower_bound > 0.55


def test_the_reason_is_always_stated():
    """A refusal an operator cannot read is a refusal that gets overridden."""
    for c in (_claim(out_of_sample=False), _claim(drift_removed=False),
              _claim(n=3), _claim(wins=51, n=100, base_rate=0.50),
              _claim(wins=340, n=500, base_rate=0.50, break_even=0.55)):
        v = admits(c)
        assert v.reason and len(v.reason) > 30
        assert c.name in v.reason
