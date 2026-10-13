"""A leg-less intent raised ``IndexError`` out of ``evaluate`` (AUDIT-RISK-REFUTE, C5).

R10's docstring says *a leg-less intent refuses here rather than raising* and gives
the reason: ``evaluate`` runs every rule over whatever it is handed, and a cycle
never raises (CLAUDE.md section 6). R4 had not been given the same treatment:
``abs(intent.legs[0].quote.delta)`` on ``legs=[]`` is an ``IndexError`` inside the
risk gate itself, so one malformed intent took down the whole evaluation -- and
with ``stop_early=False``, which is the default, took R10's own refusal with it.

Probed on ``base_tsla`` (527ef28), rule by rule on ``replace(single_leg(), legs=[])``::

    R4   -> RAISED IndexError: list index out of range
    R10  -> REFUSED 'no legs to evaluate'
    every other rule -> PASSED (R6 reads friction 0.0 for no legs)
    evaluate -> RAISED IndexError

Not reachable today: every producer builds exactly one ``Leg(quote, Side.BUY)``
(``app.py`` twice, ``signal_desk.py`` once). A hardening gap, closed so that a
producer regression is a refusal in the ledger and not a stage failure.
"""
from dataclasses import replace

import pytest

from tbot.risk.rules import RULES, evaluate, r4_single_leg_delta
from tests.test_risk_rules import ctx, single_leg


def _legless():
    return replace(single_leg(), legs=[])


def test_a_legless_intent_raised_out_of_the_risk_gate():
    d = evaluate(_legless(), ctx())            # must not raise
    assert not d.allowed
    assert len(d.verdicts) == len(RULES), "one verdict per rule, the raise took them all"


def test_a_legless_intent_is_refused_by_r4_with_its_own_code_and_a_reason():
    v = r4_single_leg_delta(_legless(), ctx())
    assert not v.passed
    assert v.rule == "R4", "a code the refusals panel already groups and names"
    assert "no legs" in v.detail and v.detail.strip()


def test_the_legless_refusal_is_recorded_under_r4_and_r10_together():
    """Both rules that cannot read a contract say so; neither hides the other."""
    d = evaluate(_legless(), ctx())
    assert "R4" in d.reason_codes and "R10" in d.reason_codes


def test_a_legless_intent_does_not_raise_with_stop_early_either():
    d = evaluate(_legless(), ctx(), stop_early=True)
    assert not d.allowed and d.reason_codes, "stopped on the first refusal, which is a verdict"


@pytest.mark.parametrize("rule", RULES, ids=lambda fn: fn.__name__)
def test_no_rule_raises_on_a_legless_intent(rule):
    """Structural: a rule added later inherits the guarantee or fails here by name."""
    v = rule(_legless(), ctx())
    assert v.rule and isinstance(v.passed, bool)


def test_r4_reads_a_real_single_leg_exactly_as_before():
    """The guard sits before the read and changes nothing for an intent that has a leg."""
    c = ctx()
    lo, hi = c.config["single_leg_delta_min"], c.config["single_leg_delta_max"]
    from tests.test_risk_rules import quote

    inside = r4_single_leg_delta(single_leg(quote=quote(delta=(lo + hi) / 2)), c)
    assert inside.passed and inside.detail == ""
    too_low = r4_single_leg_delta(single_leg(quote=quote(delta=lo / 2)), c)
    assert not too_low.passed
    assert too_low.detail == f"delta {lo / 2:.2f} outside {lo:.2f}-{hi:.2f}"
