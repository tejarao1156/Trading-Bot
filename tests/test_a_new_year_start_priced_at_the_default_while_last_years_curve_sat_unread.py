"""W2-12 / survivor 47. The curve was asked for in one year only.

``refresh`` asked the Treasury for ``market_date(now).year`` and nothing else.
Between 1 January and the first posting of the new year that file is empty --
the audit lens measured the unpublished 2027 file answering HTTP 200 with zero
bytes -- so a bot started in that window priced every option at the 4.00%
default until the first new-year row appeared, while last year's final curve,
one or two days old and entirely usable, sat unread in the previous year's
file. The refresh then retried the empty file every fifteen minutes.

A process already running kept its loaded curve, so only a start inside the
window was affected; the label stayed honest. The fix reads the previous
year's file when, and only when, the current one answers but carries no usable
row.
"""
import datetime as dt

import httpx
import respx
from freezegun import freeze_time

from tbot.data.rates import DEFAULT_RATE, TreasuryRates

BASE = ("https://home.treasury.gov/resource-center/data-chart-center/"
        "interest-rates/daily-treasury-rates.csv/{}/all")
DEC = ('Date,"1 Mo","3 Mo","1 Yr"\n'
       "12/31/2026,3.71,3.74,3.80\n"
       "12/30/2026,3.72,3.75,3.81\n")
JAN = ('Date,"1 Mo","3 Mo","1 Yr"\n'
       "01/02/2027,3.69,3.73,3.79\n"
       "12/31/2026,3.71,3.74,3.80\n")

# 2027-01-01 10:00 ET: New Year's Day, the Treasury has posted nothing for 2027.
NEW_YEAR = "2027-01-01T15:00:00Z"


@respx.mock
def test_a_new_year_start_reads_last_year_s_final_curve_not_the_default():
    empty = respx.get(url__startswith=BASE.format(2027)).mock(
        return_value=httpx.Response(200, text=""))
    last = respx.get(url__startswith=BASE.format(2026)).mock(
        return_value=httpx.Response(200, text=DEC))
    with freeze_time(NEW_YEAR, tick=True):
        r = TreasuryRates()
        assert r.refresh(), "an empty new-year file left the bot on the default"
        assert empty.called, "the market's own year must still be asked first"
        assert last.called
        assert r.as_of == dt.date(2026, 12, 31)
        basis = r.basis_for(1 / 12, now=dt.datetime(2027, 1, 2, 15, 0,
                                                    tzinfo=dt.UTC))
    assert basis.measured, basis.describe()
    assert basis.rate == 0.0371


@respx.mock
def test_the_explicit_year_the_loop_passes_also_falls_back():
    """``ensure_fresh`` passes ``year=`` explicitly, so the fallback cannot
    live only on the ``year is None`` branch."""
    respx.get(url__startswith=BASE.format(2027)).mock(
        return_value=httpx.Response(200, text='Date,"1 Mo"\n'))
    respx.get(url__startswith=BASE.format(2026)).mock(
        return_value=httpx.Response(200, text=DEC))
    with freeze_time(NEW_YEAR, tick=True):
        r = TreasuryRates()
        assert r.ensure_fresh(now=dt.datetime.fromisoformat(NEW_YEAR),
                              blocking=True)
    assert r.as_of == dt.date(2026, 12, 31)


@respx.mock
def test_a_published_new_year_file_is_read_without_asking_for_last_year():
    """The other direction: once the new year has a row, it is the curve and
    the previous year's file costs no request."""
    respx.get(url__startswith=BASE.format(2027)).mock(
        return_value=httpx.Response(200, text=JAN))
    last = respx.get(url__startswith=BASE.format(2026)).mock(
        return_value=httpx.Response(200, text=DEC))
    with freeze_time("2027-01-02T22:00:00Z", tick=True):
        r = TreasuryRates()
        assert r.refresh()
    assert r.as_of == dt.date(2027, 1, 2)
    assert not last.called


@respx.mock
def test_a_host_failure_is_not_retried_against_last_year():
    """A 503 means the host is down, not that the year is unpublished. Asking
    a down host twice in a row buys nothing, and the curve stays honest."""
    down = respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(503))
    with freeze_time(NEW_YEAR, tick=True):
        r = TreasuryRates()
        assert not r.refresh()
    assert down.call_count == 1
    assert r.rate_for(1 / 12) == DEFAULT_RATE
