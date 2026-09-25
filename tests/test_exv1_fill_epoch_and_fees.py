"""EXV-1.3 and EXV-1.4: a fill's own time, and its own fee, read honestly.

DESIGN-exits-v2-prereqs.md §EXV-1.3 (a venue fill epoch in 1e10-1e11 read as
seconds would date a fill in the year 2286) and §EXV-1.4 (the venue's own
itemised per-row fee, booked rather than modelled, the $0.08 row included).
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus
from tbot.broker.webull import WebullBroker
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


def broker(**kw) -> WebullBroker:
    base = dict(orders=object(), clock=lambda: TRADING_TS)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=380.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50, last=1.40,
        volume=1000, open_interest=3000, iv=0.45, delta=0.12, gamma=0.01,
        theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(**kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


# --------------------------------------------------------------- EXV-1.3
def test_a_millisecond_epoch_dated_a_fill_in_the_year_2286():
    """A raw epoch of 1e10, read as seconds because it is not ``> 1e11``,
    must not be accepted as a real fill time from centuries hence.

    ``_filled_at``'s only unit test is ``epoch > 1e11``: above it, divide by
    1000 (milliseconds); at or below it, treat the number as seconds
    outright. 1e10 seconds is the year 2286 -- past ``_EARLIEST_FEE_DATE``,
    so it is not caught by the "too early" guard either, and without a
    "too late" guard it would be accepted and used to price the fill's fee
    schedule and its ``market_date``.
    """
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)

    parsed = b._filled_at({"filled_time": "10000000000"}, fallback)

    assert parsed == fallback, (
        f"a fill time of {parsed.isoformat()} was accepted; an epoch this "
        f"repository cannot disambiguate from a misread unit must fall back "
        f"to the engine's own clock, not be read as a date centuries away")


def test_an_ordinary_millisecond_fill_time_still_parses():
    """The positive case: today's live shape (13-digit milliseconds) is
    unaffected by the future-date guard."""
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    # 2026-09-03 14:30:00 UTC in milliseconds.
    ms = str(int(dt.datetime(2026, 9, 3, 14, 30, tzinfo=dt.UTC).timestamp() * 1000))

    parsed = b._filled_at({"filled_time": ms}, fallback)

    assert parsed.year == 2026 and parsed.month == 9 and parsed.day == 3
    assert parsed != fallback


def test_a_genuine_second_epoch_within_todays_session_still_parses():
    """A plausible 10-digit *seconds* epoch (today, not 2286) is unaffected."""
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    seconds = str(int(dt.datetime(2026, 9, 3, 14, 30, tzinfo=dt.UTC).timestamp()))

    parsed = b._filled_at({"filled_time": seconds}, fallback)

    assert parsed.year == 2026 and parsed.month == 9 and parsed.day == 3


# --------------------------------------------------------------- EXV-1.4
def test_venue_row_fees_are_booked_not_modelled():
    """A row that states its own fee is booked at that figure, not the
    schedule's model -- the $0.08 row named in the design.
    """
    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fee": "0.08",
    }

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    assert len(fills) == 1
    assert fills[0].fees == pytest.approx(0.08), (
        f"the venue stated a fee of $0.08 on this row and it was not booked "
        f"at that figure (got {fills[0].fees!r})")


def test_a_row_with_no_stated_fee_still_falls_back_to_the_model():
    """Absent a per-row fee, the modelled schedule is still what prices it --
    the labelled fallback, never silence."""
    from tbot.broker.fees import schedule_for

    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
    }

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    expected = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fees == pytest.approx(expected)


def test_a_zero_venue_fee_is_booked_as_zero_not_modelled():
    """A row that states a fee of exactly $0.00 is a measurement, not an
    absence -- "unknown is not zero" cuts the other way too."""
    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fee": "0",
    }

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    assert fills[0].fees == 0.0


def test_a_stated_fee_is_never_blended_with_the_modelled_figure():
    """The row's own fee replaces the model outright; it is never added to it."""
    from tbot.broker.fees import schedule_for

    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fee": "0.08",
    }

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    modelled = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fees == pytest.approx(0.08)
    assert fills[0].fees != pytest.approx(0.08 + modelled)
    assert isinstance(fills[0], Fill)
