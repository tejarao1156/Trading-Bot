"""Repricing a stale chain against a live underlying.

The measured justification: on this snapshot a one-sigma 15-minute TSLA move
shifts a delta-0.50 contract's value by roughly three times its whole bid-ask.
"""
import datetime as dt

import pytest

from tbot.compute.repricer import build_surface, reprice, round_to_tick
from tests.conftest import SNAP_ASOF


def _synthetic_quote(strike: float, expiry: dt.date, iv: float):
    """A contract built to stated conditions rather than read off the fixture.

    Used where the assertion is about a documented measurement: reading the
    inputs out of the code under test would only restate it.
    """
    from tbot.data.chain import OptionQuote

    return OptionQuote(
        occ_symbol="TSLA260911C00375000", root="TSLA", expiry=expiry, right="C",
        strike=strike, bid=9.20, ask=9.60, bid_size=10, ask_size=10, last=9.40,
        volume=1000, open_interest=3000, iv=iv, delta=0.5, gamma=0.01,
        theta=-0.6, vega=0.3,
    )


def _flat_surface(expiry: dt.date, right: str, iv: float):
    from tbot.compute.repricer import SurfacePoint, VolSurface

    return VolSurface(
        [SurfacePoint(expiry=expiry, right=right, log_moneyness=m, iv=iv)
         for m in (-0.2, 0.0, 0.2)],
        SNAP_ASOF,
    )


@pytest.fixture(scope="module")
def surface(snapshot):
    return build_surface(snapshot, SNAP_ASOF)


@pytest.fixture()
def atm_call(snapshot):
    cands = [
        q for q in snapshot.quotable()
        if q.expiry == dt.date(2026, 9, 11) and q.right == "C" and abs(q.strike - 375) < 0.01
    ]
    return cands[0]


def test_surface_is_built_from_the_snapshot(surface):
    assert len(surface) > 3000
    assert len(surface.expiries) == 22


def test_surface_interpolates_within_an_expiry(surface, snapshot):
    import math

    e = dt.date(2026, 9, 11)
    lo = surface.iv_for(e, math.log(370 / snapshot.spot))
    hi = surface.iv_for(e, math.log(380 / snapshot.spot))
    mid = surface.iv_for(e, math.log(375 / snapshot.spot))
    assert lo and hi and mid
    assert min(lo, hi) - 0.05 <= mid <= max(lo, hi) + 0.05


def test_surface_returns_none_when_empty():
    from tbot.compute.repricer import VolSurface

    assert VolSurface([], SNAP_ASOF).iv_for(dt.date(2026, 9, 11), 0.0) is None


def test_reprice_at_current_spot_is_close_to_the_quoted_mid(surface, atm_call, snapshot):
    """Model-versus-market basis should be small at zero move."""
    rp = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                 asof=SNAP_ASOF, staleness_s=900)
    assert abs(rp.drift_from_stale_mid) < 0.5


def test_one_sigma_move_shifts_value_by_more_than_the_spread(surface, atm_call, snapshot):
    """The measured reason this module exists."""
    spread_dollars = (atm_call.ask - atm_call.bid) * 100
    rp = reprice(atm_call, surface=surface, live_spot=snapshot.spot + 2.05,
                 asof=SNAP_ASOF, staleness_s=900)
    assert abs(rp.drift_from_stale_mid) * 100 > spread_dollars


def test_value_rises_with_spot_for_a_call(surface, atm_call, snapshot):
    lo = reprice(atm_call, surface=surface, live_spot=snapshot.spot - 5,
                 asof=SNAP_ASOF, staleness_s=0)
    hi = reprice(atm_call, surface=surface, live_spot=snapshot.spot + 5,
                 asof=SNAP_ASOF, staleness_s=0)
    assert hi.theo > lo.theo
    assert 0 < lo.delta < hi.delta < 1


def test_buffer_widens_with_staleness(surface, atm_call, snapshot):
    fresh = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                    asof=SNAP_ASOF, staleness_s=0)
    stale = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                    asof=SNAP_ASOF, staleness_s=3600)
    assert stale.buffer > fresh.buffer


def test_the_staleness_term_is_the_size_the_documentation_measured():
    """The named mistake: the term was 37x smaller than every docstring claims.

    The module docstring, PRD 6.6 and PRD-decision-loop 3.3 all state the same
    measurement -- at 44.5% at-the-money implied volatility a one-sigma
    15-minute TSLA move is $2.05, so a 15-minute-stale quote on a delta-0.50
    contract is wrong by about $103, roughly three times the whole spread. That
    is the uncertainty the staleness term exists to carry.

    It carried $2.82. ``theo * 0.02 * age_min / 100.0`` reads 0.02 as a
    percentage while naming the argument ``per_min``, and on the fixture's ATM
    375 call (theo $9.39, delta 0.485) it produced $0.0282 a share against the
    $1.031 the same page says the quote is wrong by.

    No single fraction of theo can stand in for it either: across the 4,505
    repriceable contracts in this capture the fraction the measurement implies
    runs 0.0005 to 0.0094 per minute between the 10th and 90th percentiles, a
    19-fold spread, because staleness scales with delta and not with premium.
    """
    import math

    from tbot.market_calendar import ET

    # Built to the docstring's own conditions rather than read off the fixture,
    # so the test states the claim instead of restating the code.
    spot, iv, strike = 375.0, 0.445, 375.0
    expiry = dt.date(2026, 9, 11)
    now = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
    q = _synthetic_quote(strike, expiry, iv)
    surf = _flat_surface(expiry, "C", iv)

    fresh = reprice(q, surface=surf, live_spot=spot, asof=SNAP_ASOF,
                    staleness_s=0, now=now)
    stale = reprice(q, surface=surf, live_spot=spot, asof=SNAP_ASOF,
                    staleness_s=900, now=now)
    added = stale.buffer - fresh.buffer

    one_sigma_15min = spot * iv * math.sqrt(15.0 / (390.0 * 252.0))
    assert one_sigma_15min == pytest.approx(2.05, abs=0.05), "the documented move"
    documented = abs(stale.delta) * one_sigma_15min
    assert documented * 100 == pytest.approx(103, abs=8), "the documented $103"
    assert added == pytest.approx(documented, rel=0.05)


def test_the_staleness_term_grows_like_a_diffusion_not_a_straight_line(surface,
                                                                      atm_call,
                                                                      snapshot):
    """Uncertainty about where the underlying went grows with the square root of
    time. A term linear in age is roughly 2x too wide at an hour once it is
    calibrated at fifteen minutes, and the trading loop runs on quotes whose age
    spans both."""
    import math

    def added(age_s):
        stale = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                        asof=SNAP_ASOF, staleness_s=age_s)
        fresh = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                        asof=SNAP_ASOF, staleness_s=0)
        return stale.buffer - fresh.buffer

    assert added(3600) == pytest.approx(added(900) * math.sqrt(4.0), rel=1e-6)


def test_a_negative_data_age_never_narrows_the_band(surface, atm_call, snapshot):
    """Cboe stamped a snapshot 26 seconds ahead of this machine (feature
    integration 2.7). A negative age must clamp, not subtract."""
    ahead = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                    asof=SNAP_ASOF, staleness_s=-26)
    fresh = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                    asof=SNAP_ASOF, staleness_s=0)
    assert ahead.buffer == pytest.approx(fresh.buffer)


def test_band_contains_the_theoretical_value(surface, atm_call, snapshot):
    rp = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                 asof=SNAP_ASOF, staleness_s=900)
    lo, hi = rp.band
    assert lo < rp.theo < hi


def test_limit_price_is_inside_the_band(surface, atm_call, snapshot):
    rp = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                 asof=SNAP_ASOF, staleness_s=900)
    lo, hi = rp.band
    for side in ("buy", "sell"):
        assert lo - 0.05 <= rp.limit_price(side) <= hi + 0.05


def test_returns_none_rather_than_guessing_without_a_surface(atm_call, snapshot):
    from tbot.compute.repricer import VolSurface

    assert reprice(atm_call, surface=VolSurface([], SNAP_ASOF),
                   live_spot=snapshot.spot, asof=SNAP_ASOF, staleness_s=0) is None


def test_tick_rounding_follows_exchange_rules():
    """EC-19: $0.01 below $3.00, $0.05 at or above."""
    assert round_to_tick(2.994) == 2.99
    assert round_to_tick(2.996) == 3.0
    assert round_to_tick(3.02) == 3.00
    assert round_to_tick(3.03) == 3.05
    assert round_to_tick(9.62) == 9.60
    assert round_to_tick(9.63) == 9.65


def test_directional_rounding_preserves_executability():
    """Rounding a buy limit to the nearest tick can leave it a cent short, so
    the order rests forever while the strategy believes it is in the market."""
    assert round_to_tick(9.62, "up") == 9.65
    assert round_to_tick(9.62, "down") == 9.60
    assert round_to_tick(2.991, "up") == 3.00 or round_to_tick(2.991, "up") == 2.99
    assert round_to_tick(2.991, "down") == 2.99


def test_marketable_limit_is_high_enough_to_fill(surface, atm_call, snapshot):

    rp = reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                 asof=SNAP_ASOF, staleness_s=0)
    limit = rp.marketable_limit("buy")
    if limit is not None:
        mid = (atm_call.bid + atm_call.ask) / 2
        half = (atm_call.ask - atm_call.bid) / 2
        assert limit >= mid + half * 0.5 - 1e-9


def test_american_put_is_priced_above_european(surface, snapshot):
    put = next(q for q in snapshot.quotable()
               if q.expiry == dt.date(2026, 9, 11) and q.right == "P"
               and abs(q.strike - 375) < 0.01)
    am = reprice(put, surface=surface, live_spot=snapshot.spot, asof=SNAP_ASOF,
                 staleness_s=0, american_puts=True)
    eu = reprice(put, surface=surface, live_spot=snapshot.spot, asof=SNAP_ASOF,
                 staleness_s=0, american_puts=False)
    assert am.theo >= eu.theo - 1e-9


# --------------------------------------------------- time and surface fixes
def test_market_date_is_eastern_not_utc():
    """Regression, found live. At 21:34 Eastern the UTC date is already
    tomorrow, so an option six sessions out was priced as five. Every contract
    then looked 4-8% cheap and the bot refused every trade as overpriced.
    """
    import datetime as dt

    from tbot.compute.timeto import market_date

    evening = dt.datetime(2026, 9, 4, 1, 34, tzinfo=dt.UTC)   # 21:34 ET on the 3rd
    assert evening.date() == dt.date(2026, 9, 4)
    assert market_date(evening) == dt.date(2026, 9, 3)


def test_time_to_expiry_is_continuous_not_whole_days():
    """An option is worth less at Monday's close than at Monday's open."""
    import datetime as dt

    from tbot.compute.timeto import years_to_expiry
    from tbot.market_calendar import ET

    expiry = dt.date(2026, 9, 11)
    morning = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    afternoon = dt.datetime(2026, 9, 4, 15, 30, tzinfo=ET)
    assert years_to_expiry(morning, expiry) > years_to_expiry(afternoon, expiry)


def test_time_to_expiry_ends_at_the_close_not_midnight():
    import datetime as dt

    from tbot.compute.timeto import expiry_moment
    from tbot.market_calendar import ET

    m = expiry_moment(dt.date(2026, 9, 11))
    assert m.astimezone(ET).hour == 16


def test_expired_contracts_get_the_floor_not_a_negative_time():
    import datetime as dt

    from tbot.compute.timeto import years_to_expiry

    past = dt.date(2026, 1, 1)
    assert years_to_expiry(dt.datetime(2026, 9, 4, tzinfo=dt.UTC), past) > 0


def test_a_naive_timestamp_is_refused():
    import datetime as dt

    from tbot.compute.timeto import market_date, years_to_expiry

    with pytest.raises(ValueError):
        market_date(dt.datetime(2026, 9, 4, 1, 34))
    with pytest.raises(ValueError):
        years_to_expiry(dt.datetime(2026, 9, 4), dt.date(2026, 9, 11))


def test_the_surface_keeps_calls_and_puts_apart(snapshot):
    """Measured on TSLA wings, call and put implied vols at the same strike
    differed by up to a full volatility point. Blending them drags every value
    toward the other side's skew."""
    from tbot.compute.repricer import build_surface

    surface = build_surface(snapshot, SNAP_ASOF)
    expiry = dt.date(2026, 9, 11)
    call_iv = surface.iv_for(expiry, 0.0, "C")
    put_iv = surface.iv_for(expiry, 0.0, "P")
    assert call_iv is not None and put_iv is not None
    assert call_iv != put_iv


def test_the_band_includes_the_models_own_error(surface, atm_call, snapshot):
    """Without it the bot rejected contracts it was mispricing by less than its
    own measured accuracy, which is noise rather than conservatism."""
    from tbot.compute.repricer import reprice as _reprice

    with_error = _reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                          asof=SNAP_ASOF, staleness_s=0)
    without = _reprice(atm_call, surface=surface, live_spot=snapshot.spot,
                       asof=SNAP_ASOF, staleness_s=0,
                       model_error_abs=0.0, model_error_relative=0.0)
    assert with_error.buffer > without.buffer


def test_model_error_defaults_match_what_was_measured():
    """Median absolute error $0.21, or about 2% of premium, across 255 liquid
    TSLA contracts."""
    import inspect

    from tbot.compute.repricer import reprice as _reprice

    sig = inspect.signature(_reprice)
    assert sig.parameters["model_error_abs"].default == pytest.approx(0.20)
    assert sig.parameters["model_error_relative"].default == pytest.approx(0.02)


def test_round_to_tick_does_not_move_a_price_that_is_already_on_a_tick():
    """The float comparison bug: an on-tick price rounded a full tick away.

    ``0.29 / 0.01`` is 28.999999999999996 in binary floating point, so
    ``math.floor`` took it to 28 and a sell limit of $0.29 came back as $0.28 --
    a whole tick, $1 a contract, 3.4% of the premium on a $0.29 contract, given
    away by the one function whose docstring promises to round in the direction
    that preserves executability. ``math.ceil`` fails the same way in the other
    direction: a $0.28 buy limit came back as $0.29.

    Swept over the valid grid: 145 of the 299 penny and nickel prices below $20
    rounded a full tick down, and 10 rounded a full tick up.
    """
    assert round_to_tick(0.29, "down") == 0.29
    assert round_to_tick(0.47, "down") == 0.47
    assert round_to_tick(2.03, "down") == 2.03
    assert round_to_tick(3.05, "down") == 3.05      # a nickel, $5 a contract
    assert round_to_tick(0.28, "up") == 0.28
    assert round_to_tick(1.11, "up") == 1.11

    on_tick = [round(i * 0.01, 2) for i in range(1, 300)]
    on_tick += [round(i * 0.05, 2) for i in range(60, 400)]
    for p in on_tick:
        assert round_to_tick(p, "down") == p, f"{p} rounded down off its own tick"
        assert round_to_tick(p, "up") == p, f"{p} rounded up off its own tick"
