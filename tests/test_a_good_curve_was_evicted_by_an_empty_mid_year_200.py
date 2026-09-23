"""W2-12 review. The new-year fallback ran all year and evicted a good curve.

The fix for survivor 47 follows an answering-but-unusable year file with the
previous year's, so a start between 1 January and the Treasury's first posting
reads last year's final curve rather than the default. As written it took that
fallback **unconditionally**: mid-September, one transient 200 with an empty
or HTML body on the 2026 file replaced the 2026-09-22 curve already held with
2025-12-31's, ``refresh`` returned True (so nothing was logged), and every
solve and reprice until the next attempt key was labelled the 4.00% default,
"stale: the curve is 266 days old". Before the fallback the same response
returned False and kept the curve. A bad 200 at process start was worse: the
stale curve made ``_curve`` non-empty, which disarmed the fifteen-minute retry
for the rest of the session.

The fallback is now taken only when it could be a measurement and loses
nothing: dated, no older than :data:`MAX_CURVE_AGE_DAYS` against today's
market date, and no older than the curve already held. Requirement zero in the
other direction: the early-January case it exists for still loads, and a
repeated early-January refresh that finds the same curve is not a failure.
"""
import datetime as dt

import httpx
import pytest
import respx
from freezegun import freeze_time

from tbot.data.rates import TreasuryRates

BASE = ("https://home.treasury.gov/resource-center/data-chart-center/"
        "interest-rates/daily-treasury-rates.csv/{}/all")
SEPT_2026 = ('Date,"1 Mo","3 Mo","1 Yr"\n'
             "09/22/2026,3.79,3.97,4.02\n"
             "09/21/2026,3.84,3.96,4.06\n")
DEC_2025 = ('Date,"1 Mo","3 Mo","1 Yr"\n'
            "12/31/2025,4.10,4.05,3.95\n"
            "12/30/2025,4.11,4.06,3.96\n")
DEC_2026 = ('Date,"1 Mo","3 Mo","1 Yr"\n'
            "12/31/2026,3.71,3.74,3.80\n"
            "12/30/2026,3.72,3.75,3.81\n")
JAN_2027 = ('Date,"1 Mo","3 Mo","1 Yr"\n'
            "01/05/2027,3.66,3.70,3.76\n"
            "01/04/2027,3.68,3.72,3.78\n")

# The bodies a host serves while answering 200: the unpublished-year file
# measured live, and a maintenance page.
BAD_200 = pytest.mark.parametrize("body", [
    "", "<html><body>Access Denied</body></html>"], ids=["empty", "html"])


def _mock(year: int, body: str) -> respx.Route:
    return respx.get(url__startswith=BASE.format(year)).mock(
        return_value=httpx.Response(200, text=body))


@BAD_200
def test_an_empty_mid_year_200_does_not_evict_the_curve_already_held(body):
    with respx.mock:
        _mock(2026, SEPT_2026)
        with freeze_time("2026-09-23T13:30:00Z", tick=True):   # 09:30 ET
            r = TreasuryRates()
            assert r.refresh(year=2026)
    assert r.as_of == dt.date(2026, 9, 22)

    with respx.mock:
        _mock(2026, body)
        _mock(2025, DEC_2025)
        with freeze_time("2026-09-23T20:05:00Z", tick=True):   # 16:05 ET
            ok = r.refresh(year=2026)
            basis = r.basis_for(1 / 12)
    assert not ok, "a bad 200 was reported as a successful refresh"
    assert r.as_of == dt.date(2026, 9, 22), (
        f"last December's curve evicted the one held: as_of={r.as_of}")
    assert basis.measured, basis.describe()
    assert basis.rate == pytest.approx(0.0379)


@BAD_200
def test_a_bad_200_at_a_mid_year_start_keeps_the_fifteen_minute_retry(body):
    """Nothing held, so the eviction rule alone cannot refuse the fallback:
    last December's curve is 266 days old, would be labelled the default
    anyway, and loading it disarmed the retry that recovers within a
    session."""
    with respx.mock, freeze_time("2026-09-23T13:30:00Z") as frozen:
        _mock(2026, body)
        _mock(2025, DEC_2025)
        r = TreasuryRates()
        at = dt.datetime(2026, 9, 23, 13, 30, tzinfo=dt.UTC)
        assert not r.ensure_fresh(now=at, blocking=True)
        assert not r.loaded, (
            f"a curve {r.as_of} too stale to measure anything was loaded")

        _mock(2026, SEPT_2026)              # the host recovers
        frozen.tick(dt.timedelta(seconds=901))
        assert r.ensure_fresh(now=at + dt.timedelta(seconds=901),
                              blocking=True), "the retry was disarmed"
    assert r.as_of == dt.date(2026, 9, 22)


def test_an_empty_early_january_200_does_not_evict_the_new_year_s_first_curve():
    """Early January, where last year's final curve is still fresh enough to
    measure: the only thing that can refuse it is that a newer one is held."""
    with respx.mock:
        _mock(2027, JAN_2027)
        with freeze_time("2027-01-05T22:00:00Z", tick=True):
            r = TreasuryRates()
            assert r.refresh(year=2027)
    assert r.as_of == dt.date(2027, 1, 5)

    with respx.mock:
        _mock(2027, "")
        _mock(2026, DEC_2026)
        with freeze_time("2027-01-06T14:00:00Z", tick=True):
            assert not r.refresh(year=2027)
            basis = r.basis_for(1 / 12)
    assert r.as_of == dt.date(2027, 1, 5)
    assert basis.measured and basis.rate == pytest.approx(0.0366)


def test_a_repeated_early_january_refresh_of_the_same_curve_is_not_a_failure():
    """Requirement zero: before the first 2027 posting every attempt reads the
    same 2026-12-31 curve from the fallback. That is the newest curve that
    exists, so it is a success, not a warning twice a day."""
    with respx.mock:
        _mock(2027, "")
        _mock(2026, DEC_2026)
        with freeze_time("2027-01-01T15:00:00Z", tick=True):
            r = TreasuryRates()
            assert r.refresh(year=2027)
        with freeze_time("2027-01-01T21:05:00Z", tick=True):
            assert r.refresh(year=2027), "the same newest curve was refused"
            basis = r.basis_for(1 / 12)
    assert r.as_of == dt.date(2026, 12, 31)
    assert basis.measured and basis.rate == pytest.approx(0.0371)
