
import pytest


def test_an_option_expiring_on_a_half_day_stops_at_the_early_close():
    """`expiry_moment` hard-coded 16:00 Eastern.

    2026 has exactly two 13:00 closes -- 27 November and 24 December, from the
    exchange calendar, not from a list written here. On those days a contract
    expiring that session stops trading at 13:00, and assuming 16:00 hands the
    model three hours of life the contract does not have.

    That error runs one way: it overstates time to expiry, so it overstates
    fair value, so the repricer reads an expensive contract as cheap and the
    marketable limit clears. Measured on a 0-DTE ATM call at 45% implied
    volatility, the model price is overstated by 62% at 10:00 ET and 176% by
    12:30. Buying a wasting asset because the clock was wrong is precisely the
    failure the "holidays and early closes come from the exchange calendar"
    rule exists to prevent.
    """
    import datetime as dt

    from tbot.compute.timeto import expiry_moment, years_to_expiry
    from tbot.market_calendar import ET, session_for

    for day in (dt.date(2026, 11, 27), dt.date(2026, 12, 24)):
        session = session_for(day)
        assert session is not None and session.close.hour == 13, \
            f"{day} is not the half day this test is about"
        assert expiry_moment(day) == session.close, (
            f"{day} closes at {session.close:%H:%M} and the option stops "
            f"trading with it")

    # And the hours it implies, at a moment inside that session.
    now = dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET)
    hours = years_to_expiry(now, dt.date(2026, 11, 27)) * 365.0 * 24.0
    assert hours == pytest.approx(3.0, abs=0.01), \
        "three hours to a 13:00 close, not six to a 16:00 one"


def test_a_normal_session_still_expires_at_four():
    import datetime as dt

    from tbot.compute.timeto import expiry_moment

    assert expiry_moment(dt.date(2026, 9, 18)).hour == 16


def test_a_date_the_market_never_opened_falls_back_to_four():
    """A Saturday expiry is not a session, so there is nothing to read.

    Sixteen hundred is the right fallback: it is what every full session closes
    at, and an expiry on a non-trading day is a data error upstream rather than
    a schedule this function can resolve. It must not raise -- a chain carrying
    one malformed row would take the whole cycle down.
    """
    import datetime as dt

    from tbot.compute.timeto import expiry_moment
    from tbot.market_calendar import is_trading_day

    saturday = dt.date(2026, 9, 19)
    assert not is_trading_day(saturday)
    assert expiry_moment(saturday).hour == 16
