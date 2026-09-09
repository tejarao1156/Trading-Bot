"""The risk-free rate, measured rather than assumed."""
import datetime as dt
import os
import time

import httpx
import pytest
import respx
from freezegun import freeze_time

from tbot.data.rates import DEFAULT_RATE, TreasuryRates

CSV = (
    'Date,"1 Mo","3 Mo","6 Mo","1 Yr","2 Yr","10 Yr"\n'
    "09/03/2026,3.83,3.89,3.95,4.11,4.34,4.77\n"
    "09/02/2026,3.83,3.92,4.00,4.16,4.39,4.79\n"
)
URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all"


@respx.mock
def rates(body=CSV, status=200):
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(status, text=body))
    r = TreasuryRates()
    r.refresh(year=2026)
    return r


@respx.mock
def test_the_curve_loads_and_reports_its_date():
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    r = TreasuryRates()
    assert r.refresh(year=2026)
    assert r.as_of == dt.date(2026, 9, 3)
    assert r.loaded


@respx.mock
def test_the_rate_matches_the_option_s_own_tenor():
    """A zero-day and a one-year option do not discount at the same rate, and
    the front of the curve is where tenors differ most."""
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    r = TreasuryRates()
    r.refresh(year=2026)
    assert r.rate_for(1 / 12) == pytest.approx(0.0383)
    assert r.rate_for(1.0) == pytest.approx(0.0411)
    assert r.rate_for(10.0) == pytest.approx(0.0477)


@respx.mock
def test_a_failed_fetch_falls_back_to_the_stated_default_not_to_zero():
    """A zero rate would silently overprice every call. The fallback is a
    documented constant, and the caller can see it was not loaded."""
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(503))
    r = TreasuryRates()
    assert not r.refresh(year=2026)
    assert r.rate_for(0.1) == DEFAULT_RATE
    assert not r.loaded
    assert "default" in r.describe()


@respx.mock
def test_an_empty_file_is_not_treated_as_a_zero_curve():
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text='Date,"1 Mo"\n'))
    r = TreasuryRates()
    assert not r.refresh(year=2026)
    assert r.rate_for(0.1) == DEFAULT_RATE


@respx.mock
def test_blank_cells_are_skipped_rather_than_read_as_zero():
    """Unknown is not zero, and a zero at the front of the curve would be a
    materially different market."""
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(
            200, text='Date,"1 Mo","1 Yr"\n09/03/2026,,4.11\n'))
    r = TreasuryRates()
    assert r.refresh(year=2026)
    assert r.rate_for(1 / 12) == pytest.approx(0.0411), "nearest loaded tenor"


@respx.mock
def test_the_default_is_close_to_but_not_the_measured_rate():
    """The placeholder was 4.00% against a measured 3.83% at one month.

    Small for a two-week option, and wrong in a way that never corrects itself
    and biases every theoretical value the same direction.
    """
    respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    r = TreasuryRates()
    r.refresh(year=2026)
    assert r.rate_for(1 / 12) != DEFAULT_RATE
    assert abs(r.rate_for(1 / 12) - DEFAULT_RATE) < 0.005


@respx.mock
def test_the_curve_year_comes_from_the_market_date_not_the_host_clock():
    """EC-RATES-TZ. ``dt.date.today()`` is the host's date, not the market's.

    At 21:00 Eastern on 31 December the UTC date is already 1 January, so a
    container running UTC -- which this one does; the Dockerfile sets no TZ --
    asks the Treasury for a year that has not started. That file carries no
    rows, ``refresh`` reports failure, and every option in the system reprices
    at the 4.00% default for the rest of the evening while the real curve sits
    in the previous year's file. Measured live 2026-09-08 the one-month rate
    was 3.81%, so that fallback is 19bp high at the tenor this bot trades.

    The market's date is Eastern, never UTC.
    """
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        with freeze_time("2027-01-01T02:00:00Z"):      # 2026-12-31 21:00 ET
            route = respx.get(url__startswith="https://home.treasury.gov").mock(
                return_value=httpx.Response(200, text=CSV))
            r = TreasuryRates()
            assert r.refresh()
            asked = str(route.calls[0].request.url)
            assert "/2026/" in asked, f"asked for the wrong year: {asked}"
            assert "field_tdr_date_value=2026" in asked
    finally:
        os.environ.pop("TZ", None)
        time.tzset()
