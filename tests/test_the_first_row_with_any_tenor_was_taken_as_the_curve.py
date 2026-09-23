"""W2-12 / survivor 48. Any row, any tenor, any number, labelled measured.

``refresh`` took the first row of the file that carried *any* parseable tenor
and divided every cell by 100 without a range check. The audit lens probed it:

* a newest row carrying only ``30 Yr`` = 4.60 came back as
  ``4.60% at 0.019y, Treasury curve of ...`` -- a one-week option priced at
  the thirty-year rate and labelled a measurement;
* a ``1 Mo`` of ``380`` (a unit change, basis points for percent) came back as
  ``380.00%``, labelled a measurement;
* and "first" meant *first in the file*, so a file served oldest-first would
  have loaded the oldest curve of the year.

The module already defended the missing-``Date`` variant of the same risk. The
fix picks the newest dated row, requires the row to carry at least one point in
the Treasury-bill segment of the curve (a year or less), and drops any cell
outside a plausible band. The published file's real shape still loads exactly
as before -- that direction is tested below too.
"""
import datetime as dt

import httpx
import pytest
import respx
from freezegun import freeze_time

from tbot.data.rates import DEFAULT_RATE, TreasuryRates

# The Treasury's own header for this file, every tenor it publishes, and the
# 2026-09-03 row as the module docstring records it (3.83% at one month).
REAL = ('Date,"1 Mo","1.5 Month","2 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr",'
        '"3 Yr","5 Yr","7 Yr","10 Yr","20 Yr","30 Yr"\n'
        "09/03/2026,3.83,3.85,3.86,3.89,3.91,3.95,4.11,4.34,4.40,4.52,4.64,"
        "4.77,5.06,5.02\n"
        "09/02/2026,3.83,3.86,3.88,3.92,3.95,4.00,4.16,4.39,4.45,4.57,4.68,"
        "4.79,5.08,5.04\n")
PRICED_AT = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)      # 10:00 ET


def _refresh(body: str) -> tuple[TreasuryRates, bool]:
    with respx.mock:
        respx.get(url__startswith="https://home.treasury.gov").mock(
            return_value=httpx.Response(200, text=body))
        with freeze_time("2026-09-03T22:00:00Z", tick=True):   # 18:00 ET
            r = TreasuryRates()
            ok = r.refresh(year=2026)
    return r, ok


def test_a_newest_row_with_only_long_tenors_does_not_price_a_week_at_30_years():
    body = ('Date,"1 Mo","3 Mo","30 Yr"\n'
            "09/03/2026,,,4.60\n"
            "09/02/2026,3.83,3.92,5.04\n")
    r, ok = _refresh(body)
    assert ok
    basis = r.basis_for(7 / 365, now=PRICED_AT)
    assert basis.rate != pytest.approx(0.0460), (
        f"a one-week option priced at the thirty-year rate: {basis.describe()}")
    assert basis.measured and basis.as_of == dt.date(2026, 9, 2)
    assert basis.rate == pytest.approx(0.0383)


def test_a_file_with_no_bill_tenor_at_all_is_not_a_curve():
    r, ok = _refresh('Date,"10 Yr","30 Yr"\n09/03/2026,4.77,4.60\n')
    assert not ok
    basis = r.basis_for(7 / 365, now=PRICED_AT)
    assert basis.source == "default" and basis.rate == DEFAULT_RATE


def test_a_unit_change_to_basis_points_is_not_read_as_380_percent():
    body = ('Date,"1 Mo","3 Mo"\n'
            "09/03/2026,380,3.89\n")
    r, ok = _refresh(body)
    assert ok
    basis = r.basis_for(1 / 12, now=PRICED_AT)
    assert basis.rate < 0.25, f"an implausible cell was loaded: {basis.describe()}"
    assert basis.rate == pytest.approx(0.0389), "the plausible neighbour"


def test_a_file_entirely_in_basis_points_leaves_the_stated_default():
    r, ok = _refresh('Date,"1 Mo","3 Mo"\n09/03/2026,383,389\n')
    assert not ok
    assert r.basis_for(1 / 12, now=PRICED_AT).source == "default"


def test_an_oldest_first_file_still_loads_the_newest_curve():
    body = ('Date,"1 Mo","3 Mo"\n'
            "01/02/2026,4.30,4.35\n"
            "09/02/2026,3.83,3.92\n"
            "09/03/2026,3.81,3.89\n")
    r, ok = _refresh(body)
    assert ok
    assert r.as_of == dt.date(2026, 9, 3), "the oldest row of the year won"
    assert r.basis_for(1 / 12, now=PRICED_AT).rate == pytest.approx(0.0381)


# ------------------------------------------------ requirement zero: no refusal
def test_the_published_file_s_real_shape_loads_exactly_as_before():
    r, ok = _refresh(REAL)
    assert ok
    assert r.as_of == dt.date(2026, 9, 3)
    for years, want in ((1 / 12, 0.0383), (0.25, 0.0389), (0.5, 0.0395),
                        (1.0, 0.0411), (10.0, 0.0477), (30.0, 0.0502)):
        basis = r.basis_for(years, now=PRICED_AT)
        assert basis.measured, basis.describe()
        assert basis.rate == pytest.approx(want)


def test_a_negative_or_zero_front_rate_is_plausible_and_kept():
    """Bills have printed at and just below zero. Unknown is not zero, but a
    published zero is a measurement, and the band must not refuse it."""
    r, ok = _refresh('Date,"1 Mo","3 Mo"\n09/03/2026,-0.05,0.00\n')
    assert ok
    assert r.basis_for(1 / 12, now=PRICED_AT).rate == pytest.approx(-0.0005)
    assert r.basis_for(0.25, now=PRICED_AT).rate == 0.0


def test_a_row_carrying_only_the_one_year_bill_still_loads():
    """The one-year point is a bill tenor, and a row with the front blank but
    the one-year present is a curve this module has always accepted."""
    r, ok = _refresh('Date,"1 Mo","1 Yr"\n09/03/2026,,4.11\n')
    assert ok
    assert r.basis_for(1 / 12, now=PRICED_AT).rate == pytest.approx(0.0411)
