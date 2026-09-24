"""Phase 2 acceptance: reproduce the recorded figures from a stored snapshot.

Every number here was measured from the live Cboe response on 2026-09-03 and
written into docs/PRD.md Appendix F before this code existed. If the compute
layer drifts, these fail.
"""
import datetime as _dt
from itertools import pairwise

import pytest

from tbot.compute.flow import compute_flow, interval_flow, is_unusual
from tbot.compute.gex import (
    DEALER_SIGN_ASSUMPTION,
    MIN_DTE_DAYS,
    OPEN_INTEREST_ASSUMPTION,
    GammaBasis,
    IvSource,
    compute_gex,
    contract_gex,
    flip_sensitivity,
    gamma_profile,
    priced_rows,
    zero_gamma_level,
)
from tbot.market_calendar import ET as _ET
from tests.conftest import SNAP_ASOF


# --------------------------------------------------------------- gamma exposure
#
# Two readings of one book, and the difference between them is the F8 fix.
#
#   `basis=GammaBasis.VENDOR, fill_missing_iv=False` is the pre-fix computation:
#   the vendor's own gamma column over the rows the vendor published one for. It
#   reproduces docs/PRD.md Appendix F exactly and is kept reachable so that
#   recorded figure stays checkable and so the gap can be measured.
#
#   The default recomputes every gamma at the spot it is given, from each row's
#   own implied volatility, and fills the rows the vendor left blank from this
#   snapshot's own fitted surface. That is what the bot now reads.
def test_contracts_used_matches_recorded(snapshot):
    """Appendix F counted 3,288 rows. The default now prices 3,806.

    Not a drift: 3,806 is every row in the book that carries open interest, and
    therefore every row that carries exposure. The old 3,288 was the subset the
    vendor happened to publish a gamma for, which is a fact about the feed
    rather than about the market.
    """
    assert compute_gex(snapshot, basis=GammaBasis.VENDOR,
                       fill_missing_iv=False).contracts_used == 3288
    assert compute_gex(snapshot).contracts_used == 3806


def test_net_gex_matches_recorded(snapshot):
    """$724.4M is the vendor's arithmetic; $734.6M is ours, on the same book.

    1.4% apart at the book's own spot, where the two-spot defect is not even in
    play and only the model differs -- our own Black-Scholes gamma at the
    measured curve against whatever the vendor solved at. The gap that matters
    is the one at a *live* spot, and it moves walls rather than totals.
    """
    assert compute_gex(snapshot, basis=GammaBasis.VENDOR,
                       fill_missing_iv=False).total / 1e6 == pytest.approx(724.4, abs=0.1)
    assert compute_gex(snapshot).total / 1e6 == pytest.approx(734.6, abs=0.1)


def test_call_and_put_gex_match_recorded(snapshot):
    v = compute_gex(snapshot, basis=GammaBasis.VENDOR, fill_missing_iv=False)
    assert v.call_total / 1e6 == pytest.approx(1506.3, abs=0.1)
    assert v.put_total / 1e6 == pytest.approx(-781.9, abs=0.1)
    g = compute_gex(snapshot)
    assert g.call_total / 1e6 == pytest.approx(1498.0, abs=0.1)
    assert g.put_total / 1e6 == pytest.approx(-763.5, abs=0.1)


def test_components_sum_to_total(snapshot):
    g = compute_gex(snapshot)
    assert g.call_total + g.put_total == pytest.approx(g.total)


def test_open_interest_matches_recorded(snapshot):
    v = compute_gex(snapshot, basis=GammaBasis.VENDOR, fill_missing_iv=False)
    assert v.call_oi == 3_070_137
    assert v.put_oi == 2_097_743
    # More open interest is now counted, because more rows are priced: the 518
    # rows the vendor published no usable gamma for carry open interest too.
    g = compute_gex(snapshot)
    assert g.call_oi == 3_330_025
    assert g.put_oi == 2_499_874


def test_walls_match_recorded(snapshot):
    """The pooled walls survive the fix on this book. They need not have.

    At the book's own spot the recomputation changes the *scale* of every
    strike's gamma and barely the shape, so an argmax over strikes lands in the
    same place. The shape only moves when the spot does -- see
    ``test_vendor_gamma_put_the_peak_on_the_wrong_strike``.
    """
    for g in (compute_gex(snapshot),
              compute_gex(snapshot, basis=GammaBasis.VENDOR, fill_missing_iv=False)):
        assert g.call_wall == 400.0
        assert g.put_wall == 350.0


def test_put_gex_is_negative_by_convention(snapshot):
    """Sign convention: dealers long calls, short puts. A model, not a fact."""
    g = compute_gex(snapshot)
    assert g.put_total < 0 < g.call_total


def test_per_strike_sums_to_total(snapshot):
    g = compute_gex(snapshot)
    assert sum(s.net for s in g.by_strike) == pytest.approx(g.total, rel=1e-9)


def test_per_expiry_sums_to_total(snapshot):
    g = compute_gex(snapshot)
    assert sum(g.by_expiry.values()) == pytest.approx(g.total, rel=1e-9)


def test_flip_level_matches_recorded_under_default_floor(snapshot):
    """$343.54 was measured on a population, and the population was wrong.

    The profile used to read ``usable_for_gex()`` -- vendor gamma above zero --
    **and** ``iv > 0``, which is 3,158 of this book's 3,806 rows with open
    interest. Whether the vendor published a gamma says nothing about whether
    this repository can compute one, and the rows it skipped carry real
    exposure. Measured on the 2026-09-03 capture, one floor, one clock, only the
    population moving::

        3,158 rows   vendor gamma and an IV        $343.5372   (the old figure)
        3,503 rows   any row with its own IV       $343.6156
        3,806 rows   plus a fitted IV where none   $343.2969   (the default now)

    24 cents across the whole correction, against the dollar the near-expiry
    floor is worth on the same book -- so the population is not what decides
    this number either. It is recorded because a figure that moves must say why.
    """
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF))
    assert flip == pytest.approx(343.30, abs=0.01)
    without_fill = zero_gamma_level(
        gamma_profile(snapshot, SNAP_ASOF, fill_missing_iv=False))
    assert without_fill == pytest.approx(343.62, abs=0.01)


def test_flip_reproduces_the_original_figure_under_a_half_day_floor(snapshot):
    """Appendix F's $344.54 came from a 0.5-day floor. Both floors still bracket it."""
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF, min_dte_days=0.5))
    assert flip == pytest.approx(344.29, abs=0.01)
    without_fill = zero_gamma_level(
        gamma_profile(snapshot, SNAP_ASOF, min_dte_days=0.5, fill_missing_iv=False))
    assert without_fill == pytest.approx(344.59, abs=0.01)


def test_flip_sensitivity_spans_more_than_a_dollar(snapshot):
    """The near-expiry convention matters, so the range is reported, not hidden."""
    levels = [v for v in flip_sensitivity(snapshot, SNAP_ASOF).values() if v]
    assert max(levels) - min(levels) > 1.0


def test_profile_is_monotonic_enough_to_cross_once(snapshot):
    prof = gamma_profile(snapshot, SNAP_ASOF)
    signs = [1 if g > 0 else -1 for _, g in prof]
    crossings = sum(1 for a, b in pairwise(signs) if a != b)
    assert crossings == 1


def test_spot_above_flip_means_positive_gamma_regime(snapshot):
    g = compute_gex(snapshot)
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF))
    assert g.spot > flip
    assert g.total > 0


def test_min_dte_days_is_one_business_day():
    assert pytest.approx(365.0 / 262.0) == MIN_DTE_DAYS


# ================================================== F8: our own gamma, not theirs
#
# The gap the vendor's gamma column opens, reproduced.
_BOOK_SPOT, _LIVE_SPOT = 365.48, 360.18       # a $5.30 gap, measured
_GAP_IV, _GAP_RATE = 0.45, 0.04
_GAP_EXPIRY = _dt.date(2026, 9, 18)
_GAP_NOW = _dt.datetime(2026, 9, 15, 16, 0, tzinfo=_ET)   # exactly three days out


def _gap_book(*, oi=1000, strikes=(345.0, 360.0, 365.0, 380.0), iv=_GAP_IV):
    """A four-strike call book whose vendor gamma is struck at ``_BOOK_SPOT``.

    Every strike carries the same open interest, so the gamma peak and the call
    wall are the same strike and nothing but the gamma curve can move them.
    """
    from tbot.compute.greeks import bs_gamma
    from tbot.compute.timeto import years_to_expiry
    from tbot.data.chain import ChainSnapshot

    t = years_to_expiry(_GAP_NOW, _GAP_EXPIRY)
    quotes = [
        _q(strike=k, right="C", expiry=_GAP_EXPIRY, oi=oi, iv=iv,
           gamma=bs_gamma(_BOOK_SPOT, k, t, _GAP_IV, _GAP_RATE))
        for k in strikes
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=_GAP_NOW,
                         ingest_ts=_GAP_NOW, spot=_BOOK_SPOT, quotes=quotes), t


def test_vendor_gamma_put_the_peak_on_the_wrong_strike():
    """THE defect. ``q.gamma`` is the vendor's, struck at the vendor's spot.

    Multiplying it by a live spot puts two prices inside one number, which is
    what "never mix sources inside one snapshot" exists to prevent. It is not a
    scale error that cancels out of an argmax: the whole curve reshapes.

    Measured at a $5.30 gap, book $365.48 against a live $360.18, recomputing
    each row's gamma from its own implied volatility::

        strike   gamma@book   gamma@live   error
           345      0.00934      0.01502    +61%
           360      0.02485      0.02735    +10%
           365      0.02692      0.02619     -3%
           380      0.01748      0.01187    -32%

    The peak moves from strike 365 to strike 360, so the call wall -- the level
    a take-profit target is set against -- lands a strike too high.
    """
    from tbot.compute.greeks import bs_gamma

    snap, t = _gap_book()
    measured = {345.0: (0.00934, 0.01502), 360.0: (0.02485, 0.02735),
                365.0: (0.02692, 0.02619), 380.0: (0.01748, 0.01187)}
    for k, (at_book, at_live) in measured.items():
        assert bs_gamma(_BOOK_SPOT, k, t, _GAP_IV, _GAP_RATE) == pytest.approx(
            at_book, rel=0.015), f"strike {k} at the book's spot"
        assert bs_gamma(_LIVE_SPOT, k, t, _GAP_IV, _GAP_RATE) == pytest.approx(
            at_live, rel=0.015), f"strike {k} at the live spot"

    # The bug: the vendor's gamma, scaled by a spot it was never struck at.
    stale = compute_gex(snap, _LIVE_SPOT, basis=GammaBasis.VENDOR, r=_GAP_RATE)
    assert stale.call_wall == 365.0, "the pre-fix reading, reproduced"

    # The fix: every gamma recomputed at the spot that was passed in.
    live = compute_gex(snap, _LIVE_SPOT, r=_GAP_RATE)
    assert live.call_wall == 360.0, "the peak moves a strike when spot does"

    # And at the book's own spot the two agree, which is why this went unseen.
    assert compute_gex(snap, r=_GAP_RATE).call_wall == 365.0


def test_two_spots_never_end_up_inside_one_number():
    """``contract_gex`` scaled a gamma struck at one spot by another.

    The same contract, one call at each spot: the vendor reading changes only by
    ``spot^2`` because the gamma inside it never moves, while the recomputed one
    changes by ``gamma(spot) * spot^2``. On this row the two differ by 59%.
    """
    snap, _ = _gap_book()
    q = next(x for x in snap.quotes if x.strike == 345.0)

    vendor = contract_gex(q, _LIVE_SPOT)
    recomputed = contract_gex(q, _LIVE_SPOT, now=_GAP_NOW, r=_GAP_RATE)
    assert vendor is not None and recomputed is not None
    assert recomputed / vendor == pytest.approx(1.59, rel=0.02)

    # At the book's own spot there is nothing to correct, which is exactly why
    # `compute/contracts.py` is still allowed the no-clock reading.
    at_book = contract_gex(q, _BOOK_SPOT)
    assert at_book == pytest.approx(
        contract_gex(q, _BOOK_SPOT, now=_GAP_NOW, r=_GAP_RATE), rel=1e-9)


def test_the_vendor_basis_says_out_loud_when_two_spots_are_in_one_number():
    """A reading that cannot be corrected must at least be labelled."""
    snap, _ = _gap_book()
    mixed = compute_gex(snap, _LIVE_SPOT, basis=GammaBasis.VENDOR, r=_GAP_RATE)
    assert any("two spots in one number" in a for a in mixed.assumptions)
    # At the book's own spot there is no mixing and no warning.
    clean = compute_gex(snap, basis=GammaBasis.VENDOR, r=_GAP_RATE)
    assert not any("two spots" in a for a in clean.assumptions)


def test_a_zero_implied_volatility_is_excluded_never_defaulted():
    """EC-29: ``phi(d1) / (S * sigma * sqrt(T))`` divides by zero at sigma zero.

    There is no conservative substitute for a missing volatility, so the row is
    refused and counted. ``None``, never ``0.0``: a zero here is
    indistinguishable from a contract that genuinely carries no exposure.
    """
    snap, _ = _gap_book(iv=0.0)
    assert contract_gex(snap.quotes[0], _LIVE_SPOT, now=_GAP_NOW) is None

    g = compute_gex(snap, _LIVE_SPOT, r=_GAP_RATE, fill_missing_iv=False)
    assert g.contracts_used == 0
    assert g.total == 0.0
    assert g.detail is not None and g.detail.no_iv == 4
    assert g.is_floor, "a total missing four rows of exposure is a floor, not a total"
    assert any("floor" in a for a in g.assumptions)


def test_unknown_open_interest_is_excluded_rather_than_priced_as_zero():
    """Unknown is not zero. 28.9% of live Nasdaq rows carry ``--`` for open interest.

    ``_f`` substitutes 0.0 so the arithmetic downstream survives, and
    ``open_interest_known`` records that a substitution happened. Pricing the
    substitute would publish a zero exposure the source never claimed.
    """
    import dataclasses

    snap, _ = _gap_book()
    snap = dataclasses.replace(snap, quotes=[
        dataclasses.replace(q, open_interest=0.0, open_interest_known=False)
        if q.strike == 345.0 else q
        for q in snap.quotes])
    g = compute_gex(snap, _LIVE_SPOT, r=_GAP_RATE)
    assert g.contracts_used == 3
    assert g.detail is not None
    assert g.detail.oi_unpublished == 1
    assert g.is_floor
    assert any("unpublished open interest" in a for a in g.assumptions)


# ------------------------------------------------------- coverage and provenance
def test_coverage_rises_from_the_vendor_gamma_rows_to_every_row_with_exposure(snapshot):
    """66-70% was a fact about the feed, not about the book.

    ``usable_for_gex`` keeps only rows the vendor published a gamma for: 3,288
    of the 4,720-row 2026-09-03 capture, 69.7%. Gamma needs no premium and no
    vendor greek -- only a volatility -- so every row carrying open interest can
    be priced: 3,806 of them, 100% of the exposure that exists and 80.6% of a
    book whose other 914 rows have a published open interest of exactly zero.
    """
    v = compute_gex(snapshot, basis=GammaBasis.VENDOR, fill_missing_iv=False)
    assert v.contracts_used == 3288
    assert v.coverage == pytest.approx(0.697, abs=0.001)

    g = compute_gex(snapshot)
    assert g.contracts_used == 3806
    assert g.coverage == pytest.approx(0.806, abs=0.001)
    assert g.detail is not None
    assert g.detail.positionable == 3806
    assert g.detail.fraction_of_positionable == 1.0
    assert g.detail.oi_zero == 914
    assert not g.is_floor


def test_a_fitted_volatility_is_counted_apart_from_a_vendor_one(snapshot):
    """Provenance travels. A modelled input is never quoted as a recorded one.

    Measured on the same capture: 3,503 rows priced on the vendor's own implied
    volatility and 303 on one interpolated from a surface fitted to this same
    snapshot. The two are used together and reported apart -- blending them
    silently is what the rule forbids.
    """
    g = compute_gex(snapshot)
    assert g.vendor_iv_contracts == 3503
    assert g.fitted_iv_contracts == 303
    assert g.vendor_iv_contracts + g.fitted_iv_contracts == g.contracts_used
    assert "3503 on vendor IV, 303 on a fitted IV" in g.detail.describe()

    rows, _ = priced_rows(snapshot, snapshot.spot)
    assert {r.iv_source for r in rows} == {IvSource.VENDOR, IvSource.FITTED}
    assert all(r.iv > 0 for r in rows)


def test_turning_the_fill_off_leaves_the_vendor_rows_alone(snapshot):
    """The fill adds rows; it never edits one the vendor already answered for."""
    without = compute_gex(snapshot, fill_missing_iv=False)
    assert without.contracts_used == 3503
    assert without.fitted_iv_contracts == 0
    assert without.detail is not None and without.detail.no_iv == 303
    assert without.is_floor, "303 rows of real exposure left out"


# --------------------------------------------------------- the stated assumptions
def test_the_dealer_sign_assumption_travels_with_every_number(snapshot):
    """Nobody can observe dealer positioning. The map must not imply otherwise."""
    g = compute_gex(snapshot)
    assert DEALER_SIGN_ASSUMPTION in g.assumptions
    assert "unobservable" in DEALER_SIGN_ASSUMPTION
    assert "long calls and short puts" in DEALER_SIGN_ASSUMPTION


def test_the_stated_convention_matches_the_sign_the_code_actually_uses(snapshot):
    """This module's docstring said dealers are **short** calls and long puts.

    The code signs calls positive, and a long call is long gamma, so the stated
    convention was the exact inverse of the implemented one. A reader checking
    whether the assumption applies to their book was reading the wrong sentence.
    """
    import tbot.compute.gex as gex_module

    assert "long calls and short puts" in gex_module.__doc__
    assert "short calls and long puts" not in gex_module.__doc__
    g = compute_gex(snapshot)
    assert g.call_total > 0, "calls are signed positive: dealers long calls"
    assert g.put_total < 0, "puts are signed negative: dealers short puts"


def test_open_interest_is_published_as_t_minus_one(snapshot):
    """OCC publishes once daily pre-open, for the whole market.

    Intraday position building is invisible to every GEX product there is. The
    session it actually describes comes from the exchange calendar, never from
    ``today - 1``: that is wrong every Monday and every holiday.
    """
    g = compute_gex(snapshot)
    assert OPEN_INTEREST_ASSUMPTION in " | ".join(g.assumptions)
    # The capture is Thursday 2026-09-03; the prior session is Wednesday the 2nd.
    assert g.oi_asof == _dt.date(2026, 9, 2)
    assert any("2026-09-02 close" in a for a in g.assumptions)


def test_the_regime_read_carries_the_assumptions_out(snapshot):
    """The read the trading loop consumes, not just the raw result."""
    from tbot.compute.gex import read_gamma_regime

    read = read_gamma_regime(snapshot, SNAP_ASOF)
    assert DEALER_SIGN_ASSUMPTION in read.assumptions
    assert any("T-1" in a for a in read.assumptions)
    assert read.is_floor is False


def test_the_walls_carry_the_assumptions_out(snapshot):
    from tbot.compute.gex import walls_for_expiry

    expiry = sorted({q.expiry for q in snapshot.quotes})[0]
    w = walls_for_expiry(snapshot, expiry)
    assert DEALER_SIGN_ASSUMPTION in w.assumptions
    assert any("recomputed at $" in a for a in w.assumptions)


# ------------------------------------------------ the near-expiry floor survives
def test_the_near_expiry_floor_and_the_flip_range_both_survive(snapshot):
    """Near-expiry gamma diverges, so the floor stays and the flip stays a range.

    Measured on this book under the corrected population: $341.98 at a 2-day
    floor to $344.29 at a half-day floor. A single number would be false
    precision about a modelling choice.
    """
    levels = [v for v in flip_sensitivity(snapshot, SNAP_ASOF).values() if v]
    assert len(levels) == 4
    assert max(levels) - min(levels) > 1.0

    # The floor binds: a 0-DTE row priced at its true tenor would dominate.
    g = compute_gex(snapshot)
    assert g.min_dte_days == MIN_DTE_DAYS
    assert any("floored at 1.39 days" in a for a in g.assumptions)


def test_walls_move_a_strike_on_the_live_book_when_the_spot_gaps(snapshot):
    """Not a toy: the same $5.30 gap against the real 2026-09-03 capture.

    Front expiry, put wall $360.00 on the vendor's gamma and $352.50 on gamma
    recomputed at the live spot. One week out, the call wall moves $400 to $365.
    A wall is a level a target or a stop is set against, so a strike of error is
    not cosmetic.
    """
    from tbot.compute.gex import walls_for_expiry

    gap = snapshot.spot - 5.30
    expiries = sorted({q.expiry for q in snapshot.quotes})
    front, week = expiries[0], expiries[1]

    stale = walls_for_expiry(snapshot, front, spot=gap, basis=GammaBasis.VENDOR)
    live = walls_for_expiry(snapshot, front, spot=gap)
    assert (stale.call_wall, stale.put_wall) == (370.0, 360.0)
    assert (live.call_wall, live.put_wall) == (370.0, 352.5)

    stale_week = walls_for_expiry(snapshot, week, spot=gap, basis=GammaBasis.VENDOR)
    live_week = walls_for_expiry(snapshot, week, spot=gap)
    assert stale_week.call_wall == 400.0
    assert live_week.call_wall == 365.0


def test_one_contract_and_the_whole_book_use_the_same_formula(snapshot):
    """``contract_gex`` and ``compute_gex`` both recompute gamma; they must agree.

    This repository has already been bitten by a parallel predicate -- the
    proposer's liquidity test and R3's drifted apart and proposed a contract the
    risk engine rejected every cycle. Summing the single-row function over the
    same rows the aggregate priced is the cheapest guard against the same thing
    happening between these two.
    """
    rows, _ = priced_rows(snapshot, snapshot.spot, now=snapshot.snapshot_ts)
    by_row = sum(contract_gex(r.quote, snapshot.spot, t=r.t, iv=r.iv, r=r.rate)
                 for r in rows)
    assert by_row == pytest.approx(compute_gex(snapshot).total, rel=1e-9)


def test_the_net_and_the_flip_now_read_the_same_book(snapshot):
    """``RegimeRead.agrees`` compared two populations as well as two methods.

    ``compute_gex`` read the vendor's gamma column over ``usable_for_gex()``
    while ``gamma_profile`` recomputed over ``usable_for_gex()`` *and* ``iv > 0``
    -- 3,288 rows against 3,158. A disagreement between them was partly an
    artefact of the two row sets differing, which is not a contradiction worth
    recording. Both now price the same rows on the same volatilities.
    """
    rows, _ = priced_rows(snapshot, snapshot.spot, now=snapshot.snapshot_ts)
    g = compute_gex(snapshot)
    assert g.contracts_used == len(rows)
    profile = gamma_profile(snapshot, SNAP_ASOF, now=snapshot.snapshot_ts, points=3,
                            span=0.0)
    # A zero-span profile is the same book at the same spot: the middle point of
    # the grid is exactly `compute_gex`'s total.
    assert profile[1][1] == pytest.approx(g.total, rel=1e-9)


# ------------------------------------------------------------------------ flow
def test_flow_row_count_matches_recorded(snapshot):
    assert len(compute_flow(snapshot, SNAP_ASOF, max_dte=7).rows) == 182


def test_total_premium_matches_recorded(snapshot):
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    assert f.total_premium / 1e6 == pytest.approx(59.6, abs=0.1)


def test_volumes_match_recorded(snapshot):
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    assert f.call_volume == 79_533
    assert f.put_volume == 21_822


def test_put_call_ratio_matches_recorded(snapshot):
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    assert f.put_call_volume_ratio == pytest.approx(0.27, abs=0.005)


def test_call_premium_share_matches_recorded(snapshot):
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    assert f.call_premium_share == pytest.approx(0.91, abs=0.005)


def test_top_row_matches_recorded(snapshot):
    top = compute_flow(snapshot, SNAP_ASOF, max_dte=7).top_by_premium(1)[0]
    assert top.quote.strike == 370.0
    assert top.quote.right == "C"
    assert top.quote.volume == 10_628
    assert top.premium / 1e6 == pytest.approx(8.45, abs=0.01)


def test_unusual_rule_flags_the_recorded_contracts(snapshot):
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    flagged = {(r.quote.strike, r.quote.right) for r in f.unusual_rows()}
    assert (365.0, "P") in flagged
    assert (382.5, "C") in flagged   # $2.50 increments: this is not 382


def test_unusual_rule_boundaries():
    from tests.test_chain import _q

    assert not is_unusual(_q(volume=500, open_interest=100, last=0.5))     # volume not >500
    assert not is_unusual(_q(volume=600, open_interest=100, last=0.5))     # OI not >100
    assert not is_unusual(_q(volume=600, open_interest=200, last=0.05))    # last not >0.10
    assert not is_unusual(_q(volume=600, open_interest=500, last=0.5))     # vol/OI 1.2 < 1.25
    assert is_unusual(_q(volume=600, open_interest=480, last=0.5))         # vol/OI 1.25


def test_side_classification_is_reported_unavailable(snapshot):
    """Delayed aggregate data cannot say who lifted the offer. Never guess."""
    assert compute_flow(snapshot, SNAP_ASOF).side_classification_available is False


def test_interval_flow_refuses_to_mix_sources(snapshot):
    """EC-31 again, at the comparison level."""
    import dataclasses

    other = dataclasses.replace(snapshot, source="nasdaq")
    with pytest.raises(ValueError, match="different sources"):
        interval_flow(snapshot, other, SNAP_ASOF)


def test_interval_flow_reports_a_restatement_instead_of_erasing_it(snapshot):
    """EC-30, both halves: a lower restated volume clamps to zero AND is said.

    BLIND-RUN-BCD-W3 survivor compute-market#16: the old code set `dv = 0` for
    a restated row and then dropped it on the very next line (`if dv <= 0:
    continue`), so `FlowRow.restated` could never reach a caller. A table with
    the row simply gone is indistinguishable from a contract nobody traded --
    the docstring's promise that a restatement is "clamped to zero and
    reported" was false for the reported half.
    """
    import dataclasses

    inflated = dataclasses.replace(
        snapshot,
        snapshot_ts=snapshot.snapshot_ts - _dt.timedelta(minutes=5),
        quotes=[dataclasses.replace(q, volume=q.volume + 1000) for q in snapshot.quotes],
    )
    # inflated -> original is a decrease, so every delta is negative.
    f = interval_flow(inflated, snapshot, SNAP_ASOF)
    assert f.total_premium == 0
    assert f.rows, "a restatement must be reported, not erased"
    assert all(r.restated for r in f.rows)
    assert all(r.delta_volume == 0.0 and r.premium == 0.0 for r in f.rows)


def test_interval_flow_measures_the_increment(snapshot):
    import dataclasses

    grown = dataclasses.replace(
        snapshot,
        snapshot_ts=snapshot.snapshot_ts + _dt.timedelta(minutes=5),
        quotes=[dataclasses.replace(q, volume=q.volume + 10) for q in snapshot.quotes],
    )
    f = interval_flow(snapshot, grown, SNAP_ASOF, max_dte=7)
    assert all(r.delta_volume == 10 for r in f.rows)


def test_unpublished_put_volume_is_not_read_as_a_measured_zero_ratio():
    """BLIND-RUN-BCD-W3 survivor compute-market#14: unknown is not zero.

    A stand-in 0.0 for a put whose volume the source never published must not
    be read as "no puts traded" -- the put/call ratio and the call-premium
    share must say unknown, not report a floor as a measurement.
    """
    import dataclasses

    near = _dt.date(2026, 9, 18)
    call = dataclasses.replace(_q(strike=350.0, right="C", expiry=near), volume=600.0)
    put = dataclasses.replace(
        _q(strike=350.0, right="P", expiry=near), volume=0.0, volume_known=False
    )
    f = compute_flow(_snap_with([call, put]), _dt.date(2026, 9, 4), max_dte=30)
    assert f.call_volume == 600.0
    assert f.put_volume == 0.0
    assert f.put_volume_unknown == 1
    assert f.put_call_volume_ratio is None, (
        "an unpublished put volume must not be reported as a measured "
        "zero put/call ratio"
    )
    assert f.call_premium_share is None


def test_interval_flow_does_not_invent_an_interval_for_a_contract_missing_from_before():
    """BLIND-RUN-BCD-W3 survivor compute-market#17: unknown is not zero, again.

    A contract absent from the earlier snapshot (a partial fetch, a series
    newly listed between polls) has no prior reading to subtract from. Reading
    the missing prior as 0.0 reported that contract's entire cumulative volume
    as one interval's flow -- the exact cumulative-as-interval error this
    module exists to prevent.
    """
    import dataclasses

    near = _dt.date(2026, 9, 18)
    known = _q(strike=350.0, right="C", expiry=near)
    known_prev = dataclasses.replace(known, volume=100.0)
    known_curr = dataclasses.replace(known, volume=110.0)
    new_contract = dataclasses.replace(
        known, occ_symbol="TSLA260918C00999000", strike=999.0, volume=50_000.0
    )
    prev = _snap_with([known_prev], ts=_dt.datetime(2026, 9, 4, 14, 55, tzinfo=_dt.UTC))
    curr = _snap_with([known_curr, new_contract], ts=_dt.datetime(2026, 9, 4, 15, 0, tzinfo=_dt.UTC))
    f = interval_flow(prev, curr, _dt.date(2026, 9, 4), max_dte=30)
    reported = {r.quote.occ_symbol: r.delta_volume for r in f.rows}
    assert reported == {known.occ_symbol: 10.0}, (
        "a contract absent from the earlier snapshot must not report its "
        "cumulative volume as this interval's flow"
    )


def test_interval_flow_refuses_snapshots_out_of_order():
    near = _dt.date(2026, 9, 18)
    q = _q(strike=350.0, right="C", expiry=near)
    later = _snap_with([q], ts=_dt.datetime(2026, 9, 4, 15, 0, tzinfo=_dt.UTC))
    earlier = _snap_with([q], ts=_dt.datetime(2026, 9, 4, 14, 55, tzinfo=_dt.UTC))
    with pytest.raises(ValueError, match="chronological order"):
        interval_flow(later, earlier, _dt.date(2026, 9, 4))


def test_interval_flow_refuses_snapshots_from_different_market_dates():
    near = _dt.date(2026, 9, 18)
    q = _q(strike=350.0, right="C", expiry=near)
    day1 = _snap_with([q], ts=_dt.datetime(2026, 9, 4, 20, 0, tzinfo=_dt.UTC))
    day2 = _snap_with([q], ts=_dt.datetime(2026, 9, 5, 14, 0, tzinfo=_dt.UTC))
    with pytest.raises(ValueError, match="market date"):
        interval_flow(day1, day2, _dt.date(2026, 9, 4))


# ------------------------------------------------- gamma regime, read honestly
def _q(*, strike, right, expiry, gamma=0.01, oi=1000, iv=0.45):

    from tbot.data.chain import OptionQuote
    tag = f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}"
    return OptionQuote(
        occ_symbol=tag, root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=10, ask_size=10, last=1.05, volume=100,
        open_interest=oi, iv=iv, delta=0.4 if right == "C" else -0.4,
        gamma=gamma, theta=-0.5, vega=0.2,
    )


def _snap_with(quotes, spot=353.0, ts=None):
    import datetime as _dt

    from tbot.data.chain import ChainSnapshot
    t = ts or _dt.datetime(2026, 9, 4, 15, 0, tzinfo=_dt.UTC)
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=t, ingest_ts=t,
                         spot=spot, quotes=quotes)


def test_the_regime_is_unknown_when_the_flip_estimate_straddles_spot():
    """Measured 2026-09-04: flip $351.16-$353.00 against spot $352.79.

    The flip level moves with the minimum-days-to-expiry floor, which is a
    modelling choice, not a market fact. When that range covers spot the regime
    is genuinely undetermined, and picking one would be inventing a signal.
    """
    from tbot.compute.gex import GammaRegime, RegimeRead

    r = RegimeRead(GammaRegime.UNKNOWN, spot=352.79, flip=352.0,
                   flip_low=351.16, flip_high=353.00, net_gex=-1e8, coverage=0.69)
    assert not r.is_certain
    assert "straddles spot" in r.describe()


def test_a_regime_is_not_certain_when_the_two_measures_disagree():
    """Net GEX sign and flip-relative position are independent measures.

    Measured the same minute: spot 0.7% above the flip (positive gamma) while
    net GEX was -$101.8M (negative gamma). Both are defensible; they cannot both
    be right, so the contradiction is recorded rather than resolved by taste.
    """
    from tbot.compute.gex import GammaRegime, RegimeRead

    r = RegimeRead(GammaRegime.POSITIVE, spot=352.79, flip=350.48,
                   flip_low=350.0, flip_high=351.0, net_gex=-101.8e6, coverage=0.69)
    assert not r.agrees
    assert not r.is_certain
    assert "disagree" in r.describe()


def test_agreement_makes_the_reading_certain():
    from tbot.compute.gex import GammaRegime, RegimeRead

    r = RegimeRead(GammaRegime.POSITIVE, spot=360.0, flip=350.0,
                   flip_low=349.0, flip_high=351.0, net_gex=+7.2e8, coverage=0.8)
    assert r.agrees and r.is_certain
    assert r.distance == pytest.approx((360 - 350) / 360)


def test_no_flip_in_range_is_unknown_not_a_guess():
    from tbot.compute.gex import GammaRegime, RegimeRead

    r = RegimeRead(GammaRegime.UNKNOWN, spot=353.0, flip=None, flip_low=None,
                   flip_high=None, net_gex=0.0, coverage=0.5)
    assert not r.is_certain
    assert r.distance is None
    assert "no flip level in range" in r.describe()


# ----------------------------------------------------- walls, one expiry only
def test_walls_are_computed_per_expiry_because_pooling_destroys_them():
    """Measured 2026-09-04, spot $353.25.

    Pooled across all 21 expiries the call wall and the put wall were *both*
    $350, which says nothing at all. Per expiry the call walls were $360 at 0
    days, $400 at 5 days and $370 at 7 days. A trade expiring this week does not
    care where January's gamma sits.
    """
    import datetime as _dt

    from tbot.compute.gex import walls_for_expiry

    near, far = _dt.date(2026, 9, 4), _dt.date(2027, 1, 15)
    quotes = [
        _q(strike=360.0, right="C", expiry=near, gamma=0.05, oi=9000),
        _q(strike=380.0, right="C", expiry=near, gamma=0.01, oi=500),
        _q(strike=350.0, right="P", expiry=near, gamma=0.04, oi=8000),
        # A huge far-dated position that would dominate a pooled calculation.
        _q(strike=500.0, right="C", expiry=far, gamma=0.09, oi=90000),
    ]
    w = walls_for_expiry(_snap_with(quotes), near)
    assert w.call_wall == 360.0, "the far-dated $500 strike must not leak in"
    assert w.put_wall == 350.0
    assert w.expiry == near


def test_a_wall_gives_the_room_to_the_target():
    import datetime as _dt

    from tbot.compute.gex import walls_for_expiry

    near = _dt.date(2026, 9, 4)
    w = walls_for_expiry(_snap_with(
        [_q(strike=360.0, right="C", expiry=near, gamma=0.05, oi=9000)], spot=353.0), near)
    assert w.upside_room == pytest.approx((360 - 353) / 353)


def test_an_expiry_with_no_gamma_reports_no_walls_rather_than_zero():
    """Unknown is not zero: a strike of 0.0 would be read as a real level."""
    import datetime as _dt

    from tbot.compute.gex import walls_for_expiry

    w = walls_for_expiry(_snap_with([]), _dt.date(2026, 9, 4))
    assert w.call_wall is None and w.put_wall is None
    assert w.upside_room is None


# ------------------------------------ the flip is a clock reading, not a date
def test_the_flip_counted_whole_calendar_days_and_ignored_the_session_clock(snapshot):
    """Whole days cannot express an option decaying through a session.

    Measured on the recorded 2026-09-03 book, holding every quote fixed and
    moving only the observation instant: with continuous time to the 16:00 ET
    expiration moment the flip sits at $343.77 at 09:45 ET, $344.04 at 12:00 and
    $344.53 at 15:55 -- 76 cents of drift inside one session, on a $372.81 spot.
    Counting ``(expiry - asof).days`` reported one figure for the whole day, so
    the regime read was six hours stale by the close. This is the standing rule
    in CLAUDE.md 1: time to expiry is continuous, never whole days.
    """
    import dataclasses
    import datetime as _dt

    from tbot.compute.gex import read_gamma_regime
    from tbot.compute.timeto import ET

    morning = dataclasses.replace(
        snapshot, snapshot_ts=_dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET))
    close = dataclasses.replace(
        snapshot, snapshot_ts=_dt.datetime(2026, 9, 3, 15, 55, tzinfo=ET))

    early = read_gamma_regime(morning, SNAP_ASOF).flip
    late = read_gamma_regime(close, SNAP_ASOF).flip
    assert early is not None and late is not None
    assert late > early, "six hours of decay must move the flip"
    assert late - early == pytest.approx(0.76, abs=0.05)


# ------------------------------- the flip's uncertainty band must be published
def test_a_determined_regime_publishes_the_band_it_was_determined_from():
    """The band was computed on every read and only ever printed when UNKNOWN.

    A reader told "positive gamma, flip at $350.00" cannot tell that figure from
    one with a $2 modelling range behind it, and the range is the reason
    ``flip_sensitivity`` exists. ``uncertainty`` had no caller at all.
    """
    from tbot.compute.gex import GammaRegime, RegimeRead

    r = RegimeRead(GammaRegime.POSITIVE, spot=360.0, flip=350.0,
                   flip_low=349.0, flip_high=351.0, net_gex=+7.2e8, coverage=0.8)
    assert r.uncertainty == pytest.approx(2.0 / 360.0)
    text = r.describe()
    assert "349.00" in text and "351.00" in text, "the band must be published"
    assert "0.6%" in text, "the band's width relative to spot must be published"


# ----------------------------------------- unknown is not neutral, and not zero
def test_an_expiry_with_no_call_volume_leans_unknown_rather_than_neutral():
    """``put_call_volume`` is None with no calls traded, and None became "neutral".

    Neutral is a measurement -- puts and calls traded in balance. No call volume
    at all is the absence of one, and it is the opposite of balanced when puts
    have traded: at the 09:30 open, before the first call prints, an expiry with
    only put volume was reported to the dashboard as evenly balanced.
    """
    import datetime as _dt

    from tbot.compute.contracts import ExpiryRow

    row = ExpiryRow(
        expiry=_dt.date(2026, 9, 18), dte=15, calls=40, puts=40,
        call_oi=1000.0, put_oi=900.0, call_volume=0.0, put_volume=4200.0,
        net_gex=0.0, atm_iv=0.45,
    )
    assert row.put_call_volume is None
    assert row.lean == "unknown"


def test_an_expiry_with_no_volume_at_all_leans_unknown():
    import datetime as _dt

    from tbot.compute.contracts import ExpiryRow

    row = ExpiryRow(
        expiry=_dt.date(2026, 9, 18), dte=15, calls=40, puts=40,
        call_oi=1000.0, put_oi=900.0, call_volume=0.0, put_volume=0.0,
        net_gex=0.0, atm_iv=None,
    )
    assert row.lean == "unknown"


# ------------------------------------------ one wing must not move the ATM read
def test_one_outlier_implied_vol_must_not_move_the_atm_reading():
    """The forward table averaged; ``storage.history._atm_iv`` takes the median.

    Two ATM readings on the same book by two rules is one too many, and the
    written reason for the median -- "a single stale wing quote cannot move the
    recorded value" -- applies identically here. On the live Cboe book the two
    differ by at most 1.0% because that vendor's published volatilities are
    well behaved; this test measures what happens when one is not.
    """
    import datetime as _dt

    from tbot.compute.contracts import forward_table

    expiry = _dt.date(2026, 9, 18)
    ivs = [0.44, 0.45, 0.46, 0.47, 3.00]
    quotes = [
        _q(strike=strike, right="C", expiry=expiry, iv=iv)
        for strike, iv in zip([350.0, 351.0, 352.0, 353.0, 354.0], ivs, strict=True)
    ]
    row = forward_table(_snap_with(quotes, spot=352.0), _dt.date(2026, 9, 4))[0]
    assert row.atm_iv == pytest.approx(0.46), "the median, not the 0.964 mean"
