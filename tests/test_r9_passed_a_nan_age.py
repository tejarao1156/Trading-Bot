"""R9 passed an intent whose age was NaN (audit AUDIT-RISK-REFUTE, C4).

``r9_quote_freshness`` fails on ``lag > max_lag`` and on ``quote_age_s > max_c``.
Under IEEE 754 every ordered comparison against ``nan`` is False, so an intent
carrying ``quote_age_s=nan`` or ``underlying_age_s=nan`` walked through both
halves and came out ``R9 passed`` -- the rule whose only job is refusing inputs of
unknown or excessive age ruled that an age nobody measured was fine.

CLAUDE.md section 2: *unknown is not zero*. A NaN age is "the age is unknown", and
unknown is refused with a stated reason, never read as fresh.

Probed on ``base_tsla`` (527ef28), at the live clamp (chain 300 s, relative
120 s)::

    quote_age_s=nan, underlying_age_s=5.0   -> PASS   (the hole)
    quote_age_s=60,  underlying_age_s=nan   -> PASS   (the hole)
    quote_age_s=nan, underlying_age_s=nan   -> PASS   (the hole)
    underlying_age_s=-inf, quote_age_s=60   -> PASS   (lag -inf)
    quote_age_s=inf                         -> REFUSE "chain infs old, limit 300s"
    underlying_age_s=inf                    -> REFUSE "the spot is infs older ..."

**Scope, said plainly.** This is the rule's side only. The upstream mapping that
turns a NaN declared delay into an age of 0.0 lives in ``tbot/data/chain.py``
(``data_age_s``'s ``max(0.0, age)`` keeps the first argument when the second is
NaN) and is another group's file; until it is fixed a NaN delay is turned into a
fresh-looking 0.0 BEFORE it reaches this rule, and this guard never sees it. What
this closes is the producer that hands the rule a NaN directly, and any future
one.
"""
import math
from dataclasses import replace

import pytest

from tbot.risk.rules import RULES, evaluate, r9_quote_freshness
from tests.test_risk_rules import ctx, single_leg

# What production runs: ``max_chain_staleness_s`` clamped to 300 s at boot
# (``app.WEBULL_ENTRY_MAX_AGE_S``), the relative limit at its default of 120 s.
LIVE = {"max_chain_staleness_s": 300.0, "max_underlying_staleness_s": 120}


def _ctx():
    c = ctx()
    return replace(c, config={**c.config, **LIVE})


def _r9(**ages):
    return r9_quote_freshness(replace(single_leg(), **ages), _ctx())


# -------------------------------------------------- the mistake, by execution
@pytest.mark.parametrize("ages", [
    {"quote_age_s": math.nan, "underlying_age_s": 5.0},
    {"quote_age_s": 60.0, "underlying_age_s": math.nan},
    {"quote_age_s": math.nan, "underlying_age_s": math.nan},
    {"quote_age_s": 0.0, "underlying_age_s": math.nan},
])
def test_r9_passed_a_nan_age(ages):
    v = _r9(**ages)
    assert not v.passed, (
        f"R9 passed {ages}: every comparison with NaN is False, so neither "
        f"half of the rule could fire")
    assert v.rule == "R9"
    assert "not a finite number" in v.detail, v.detail


def test_r9_names_which_age_it_could_not_read():
    quote = _r9(quote_age_s=math.nan, underlying_age_s=5.0)
    spot = _r9(quote_age_s=60.0, underlying_age_s=math.nan)
    assert "quote" in quote.detail and "nan" in quote.detail
    assert "spot" in spot.detail and "nan" in spot.detail


def test_r9_passed_a_negative_infinite_underlying_age():
    """``-inf`` is not a fresher spot, it is no measurement: lag was ``-inf`` and passed."""
    v = _r9(quote_age_s=60.0, underlying_age_s=-math.inf)
    assert not v.passed and v.rule == "R9"
    assert "not a finite number" in v.detail


def test_a_nan_age_is_refused_through_evaluate_and_recorded_under_r9():
    d = evaluate(replace(single_leg(), quote_age_s=math.nan), _ctx())
    assert not d.allowed
    assert "R9" in d.reason_codes
    assert len(d.verdicts) == len(RULES), "one verdict per rule is still the contract"


# ------------------------------------- what the new check must NOT change
def test_an_infinite_age_keeps_the_refusal_text_the_old_code_gave_it():
    """+inf was already refused, by the half that bounds it. Same code, same words:
    the refusals panel groups by code and an operator greps the sentence."""
    assert _r9(quote_age_s=math.inf, underlying_age_s=5.0).detail == (
        "chain infs old, limit 300.0s")
    assert _r9(quote_age_s=60.0, underlying_age_s=math.inf).detail == (
        "the spot is infs older than the book it prices, limit 120s")


def test_a_nan_beside_an_age_the_absolute_half_already_refuses_reads_as_before():
    """The new check runs AFTER the two old ones, so an intent they already refused
    keeps the exact reason it had; only what they passed reaches the new one."""
    v = _r9(quote_age_s=301.0, underlying_age_s=math.nan)
    assert not v.passed
    assert v.detail == "chain 301s old, limit 300.0s"


def test_finite_ages_decide_exactly_as_before():
    """The pinned corner cases at the live limits (see the differential for the sweep)."""
    assert _r9(quote_age_s=60.0, underlying_age_s=5.0).passed
    assert _r9(quote_age_s=300.0, underlying_age_s=300.0).passed        # the boundary, inclusive
    assert not _r9(quote_age_s=300.1, underlying_age_s=300.1).passed
    assert _r9(quote_age_s=30.0, underlying_age_s=150.0).passed         # lag exactly 120
    assert not _r9(quote_age_s=30.0, underlying_age_s=150.1).passed     # lag just over
    assert _r9(quote_age_s=0.0, underlying_age_s=0.0).passed
