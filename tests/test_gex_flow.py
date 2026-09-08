"""Phase 2 acceptance: reproduce the recorded figures from a stored snapshot.

Every number here was measured from the live Cboe response on 2026-09-03 and
written into docs/PRD.md Appendix F before this code existed. If the compute
layer drifts, these fail.
"""
from itertools import pairwise

import pytest

from tbot.compute.flow import compute_flow, interval_flow, is_unusual
from tbot.compute.gex import (
    MIN_DTE_DAYS,
    compute_gex,
    flip_sensitivity,
    gamma_profile,
    zero_gamma_level,
)
from tests.conftest import SNAP_ASOF


# --------------------------------------------------------------- gamma exposure
def test_contracts_used_matches_recorded(snapshot):
    assert compute_gex(snapshot).contracts_used == 3288


def test_net_gex_matches_recorded(snapshot):
    g = compute_gex(snapshot)
    assert g.total / 1e6 == pytest.approx(724.4, abs=0.1)


def test_call_and_put_gex_match_recorded(snapshot):
    g = compute_gex(snapshot)
    assert g.call_total / 1e6 == pytest.approx(1506.3, abs=0.1)
    assert g.put_total / 1e6 == pytest.approx(-781.9, abs=0.1)


def test_components_sum_to_total(snapshot):
    g = compute_gex(snapshot)
    assert g.call_total + g.put_total == pytest.approx(g.total)


def test_open_interest_matches_recorded(snapshot):
    g = compute_gex(snapshot)
    assert g.call_oi == 3_070_137
    assert g.put_oi == 2_097_743


def test_walls_match_recorded(snapshot):
    g = compute_gex(snapshot)
    assert g.call_wall == 400.0
    assert g.put_wall == 350.0


def test_put_gex_is_negative_by_convention(snapshot):
    """Sign convention: dealers short calls, long puts. A model, not a fact."""
    g = compute_gex(snapshot)
    assert g.put_total < 0 < g.call_total


def test_per_strike_sums_to_total(snapshot):
    g = compute_gex(snapshot)
    assert sum(s.net for s in g.by_strike) == pytest.approx(g.total, rel=1e-9)


def test_per_expiry_sums_to_total(snapshot):
    g = compute_gex(snapshot)
    assert sum(g.by_expiry.values()) == pytest.approx(g.total, rel=1e-9)


def test_flip_level_matches_recorded_under_default_floor(snapshot):
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF))
    assert flip == pytest.approx(343.54, abs=0.01)


def test_flip_reproduces_the_original_figure_under_a_half_day_floor(snapshot):
    """Appendix F's $344.54 came from a 0.5-day floor. Both are reproducible."""
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF, min_dte_days=0.5))
    assert flip == pytest.approx(344.54, abs=0.01)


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


def test_interval_flow_clamps_restated_volume(snapshot):
    """EC-30: a vendor restating volume lower must clamp to zero, and say so."""
    import dataclasses

    inflated = dataclasses.replace(
        snapshot,
        quotes=[dataclasses.replace(q, volume=q.volume + 1000) for q in snapshot.quotes],
    )
    # inflated -> original is a decrease, so every delta is negative
    f = interval_flow(inflated, snapshot, SNAP_ASOF)
    assert f.total_premium == 0
    assert f.rows == []


def test_interval_flow_measures_the_increment(snapshot):
    import dataclasses

    grown = dataclasses.replace(
        snapshot,
        quotes=[dataclasses.replace(q, volume=q.volume + 10) for q in snapshot.quotes],
    )
    f = interval_flow(snapshot, grown, SNAP_ASOF, max_dte=7)
    assert all(r.delta_volume == 10 for r in f.rows)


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
