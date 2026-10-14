"""The differential for the R9 / R4 hardening: no decision moved on a finite age.

The NaN guard (``test_r9_passed_a_nan_age``) and the leg-less guard
(``test_a_legless_intent_raised_out_of_the_risk_gate``) are hardening, and the one
way a hardening goes wrong is by quietly moving a decision it was not about. This
file is the proof that it did not, built the way the brief asked for:

* the REFERENCE is the rule as it stood on ``base_tsla`` (527ef28), copied below
  verbatim as arithmetic -- so a later edit to ``rules.py`` is compared with the
  past and not with itself;
* the INPUTS are every observation of the repo's recorded entry series (a real
  Webull book, 28 Sep - 1 Oct 2026, 2,991 observations of the 14 explained entries)
  and 1,000 seeded random (row age, spot age, relative limit, chain limit)
  triples, drawn to put real mass on both boundaries;
* the CLAIM is equality of ``(passed, detail)`` -- the text too, because the refusals
  panel groups by code and an operator greps the sentence -- and, separately, the
  invariant the brief named: *a negative lag never passes an order the absolute
  half refuses*.

What is deliberately NOT here: the relative half's NEGATIVE side (a fresher spot
than the row). See ``docs/audit-rules-harden.md``: closing it moves lab decisions
unless the lab producer is changed in the same commit, so it is a follow-up and
this file pins the half as it is, byte for byte.
"""
import datetime as dt
import gzip
import json
import math
import pathlib
import random
from dataclasses import replace

import pytest

from tbot.risk.rules import r4_single_leg_delta, r9_quote_freshness
from tests.test_risk_rules import ctx, quote, single_leg

FIXTURE = (pathlib.Path(__file__).parent / "fixtures"
           / "entry_arms_fourteen_entries.json.gz")
LIVE_LIMITS = {"max_chain_staleness_s": 300.0, "max_underlying_staleness_s": 120}


def r9_on_base_tsla(quote_age_s: float, underlying_age_s: float,
                    max_lag: float, max_c: float) -> tuple[bool, str]:
    """``r9_quote_freshness`` at 527ef28, as arithmetic. Do not 'fix' this copy."""
    lag = underlying_age_s - quote_age_s
    if lag > max_lag:
        return False, (f"the spot is {lag:.0f}s older than the book it prices, "
                       f"limit {max_lag}s")
    if quote_age_s > max_c:
        return False, f"chain {quote_age_s:.0f}s old, limit {max_c}s"
    return True, ""


def _new(quote_age_s: float, underlying_age_s: float, max_lag, max_c) -> tuple[bool, str]:
    c = ctx()
    c = replace(c, config={**c.config, "max_chain_staleness_s": max_c,
                           "max_underlying_staleness_s": max_lag})
    v = r9_quote_freshness(
        replace(single_leg(), quote_age_s=quote_age_s, underlying_age_s=underlying_age_s), c)
    return v.passed, v.detail


def _recorded_ages() -> list[tuple[float, float]]:
    """(quote_age_s, underlying_age_s) of every recorded observation.

    ``quote_age_s`` is the fixture's own column (the per-contract worse-of the
    bot gated on). The spot's age is the book's, as the fixture records it:
    ``ingest_ts - snapshot_ts``. That is the fixture's approximation of what
    ``app.underlying_age_s`` returns (``snapshot.data_age_s``); it is within a
    few seconds of the live figure, which is all a differential between two
    versions of one rule needs -- both versions read the same pair.
    """
    data = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    out = []
    for rows in data["series"].values():
        for ingest, snap, _bid, _ask, _delta, qage, _last in rows:
            book_age = (dt.datetime.fromisoformat(ingest)
                        - dt.datetime.fromisoformat(snap)).total_seconds()
            out.append((float(qage), max(0.0, book_age)))
    return out


# --------------------------------------------------------------- recorded
def test_every_recorded_intents_r9_verdict_is_the_one_base_tsla_gave():
    ages = _recorded_ages()
    assert len(ages) == 2991, "the recorded series changed; re-derive, do not trim"
    differing = [(q, u) for q, u in ages
                 if _new(q, u, **{"max_lag": 120, "max_c": 300.0})
                 != r9_on_base_tsla(q, u, 120, 300.0)]
    assert not differing, f"{len(differing)} recorded observations changed: {differing[:3]}"
    refused = sum(1 for q, u in ages if not r9_on_base_tsla(q, u, 120, 300.0)[0])
    assert 0 < refused < len(ages), "a differential over nothing but passes proves nothing"


# ---------------------------------------------------------------- random
def _triples(n: int = 1000, seed: int = 20261013):
    rng = random.Random(seed)

    def age(max_c, max_lag):
        k = rng.random()
        if k < 0.35:
            return rng.uniform(0.0, 30.0)
        if k < 0.60:
            return rng.uniform(0.0, max_c * 1.5)
        if k < 0.80:
            return max_c + rng.uniform(-3.0, 3.0)        # the absolute boundary
        if k < 0.90:
            return rng.uniform(0.0, 3600.0)
        return max_lag + rng.uniform(-3.0, 3.0)          # the relative boundary

    out = []
    for _ in range(n):
        max_lag = rng.choice([5, 30, 60, 120, 120, 120, 300, 900, 3600])
        max_c = rng.choice([30.0, 120.0, 300.0, 300.0, 300.0, 1200.0, 7200.0])
        out.append((age(max_c, max_lag), age(max_c, max_lag), max_lag, max_c))
    return out


def test_a_thousand_seeded_triples_decide_exactly_as_base_tsla_did():
    triples = _triples()
    assert len(triples) == 1000
    differing = [t for t in triples if _new(*t) != r9_on_base_tsla(*t)]
    assert not differing, f"{len(differing)} triples changed: {differing[:3]}"


def test_the_triples_put_real_mass_in_every_region_so_the_equality_is_not_vacuous():
    regions = {"lag_ge_0": 0, "negative_lag_absolute_refuses": 0,
               "negative_lag_absolute_passes": 0}
    for q, u, _max_lag, max_c in _triples():
        lag = u - q
        if lag >= 0:
            regions["lag_ge_0"] += 1
        elif q > max_c:
            regions["negative_lag_absolute_refuses"] += 1
        else:
            regions["negative_lag_absolute_passes"] += 1
    assert all(n >= 100 for n in regions.values()), regions


def test_a_negative_lag_never_passes_an_order_the_absolute_half_refuses():
    """The brief's invariant, over the same triples: ``quote_age_s > max_c`` is a
    refusal whatever the spot's age, in particular a FRESHER spot (negative lag)."""
    checked = 0
    for q, u, max_lag, max_c in _triples():
        if q > max_c:
            passed, detail = _new(q, u, max_lag, max_c)
            assert not passed, (q, u, max_lag, max_c)
            if u - q <= max_lag:                     # the relative half did not decide
                assert detail.startswith("chain "), detail
            checked += 1
    assert checked >= 100


@pytest.mark.parametrize("quote_age_s, underlying_age_s", [
    (math.inf, 5.0), (60.0, math.inf), (math.inf, math.inf), (-math.inf, 5.0)])
def test_an_infinite_age_is_refused_with_the_words_it_always_had(quote_age_s, underlying_age_s):
    new = _new(quote_age_s, underlying_age_s, 120, 300.0)
    old = r9_on_base_tsla(quote_age_s, underlying_age_s, 120, 300.0)
    assert new == old and not new[0]


# ------------------------------------------------------------------- R4
def test_r4_reads_every_delta_exactly_as_it_did_on_base_tsla():
    c = ctx()
    lo, hi = c.config["single_leg_delta_min"], c.config["single_leg_delta_max"]
    for k in range(-1000, 1001):
        d = k / 1000.0
        v = r4_single_leg_delta(single_leg(quote=quote(delta=d)), c)
        inside = lo <= abs(d) <= hi
        assert v.passed is inside, d
        if not inside:
            assert v.detail == f"delta {abs(d):.2f} outside {lo:.2f}-{hi:.2f}"
