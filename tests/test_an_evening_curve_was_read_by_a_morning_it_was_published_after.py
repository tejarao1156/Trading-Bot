"""W2-12 / survivor 49. The point-in-time gate counted calendar days only.

``basis_for`` refused a curve only when its date was *after* the priced
instant's market date (``age < 0``). A curve dated D is posted in the
afternoon of D, so an instant earlier on D -- 09:35, say, repriced that evening
by a replay or a research run (``repricer`` passes ``now=snapshot_ts``) -- was
handed a rate that did not exist yet and labelled it measured. The lens probed
it: a 2026-09-22 curve and ``basis_for(1/12, now=09:35 ET)`` returned
``measured=True``. A few basis points, and a same-day look-ahead against
"lessons are point-in-time gated".

A curve is now available from the Treasury's publication hour on its own date,
or from the moment this process actually held it if that was earlier -- a
curve in hand at 09:50 had demonstrably been published by 09:50. An instant
before that is priced on the previous published row, which the fetch already
carried and which is what the bot was using at that instant; only when there
is none does it get the stated default, with the reason.

Requirement zero: the live path prices at or after the moment it fetched, so
it is never moved off the curve it holds. Tested below in both directions.
"""
import datetime as dt

import httpx
import pytest
import respx
from freezegun import freeze_time

from tbot.data.rates import DEFAULT_RATE, TreasuryRates

ET = dt.timezone(dt.timedelta(hours=-4))           # EDT, 2026-09-22
TWO_DAYS = ('Date,"1 Mo","1 Yr"\n'
            "09/22/2026,3.79,4.02\n"
            "09/21/2026,3.84,4.06\n")
ONE_DAY = 'Date,"1 Mo","1 Yr"\n09/22/2026,3.79,4.02\n'


def _fetched_at(when: str, body: str = TWO_DAYS) -> TreasuryRates:
    with respx.mock:
        respx.get(url__startswith="https://home.treasury.gov").mock(
            return_value=httpx.Response(200, text=body))
        with freeze_time(when, tick=True):
            r = TreasuryRates()
            assert r.refresh(year=2026)
    return r


def test_an_evening_curve_is_not_read_by_the_morning_before_it_was_published():
    evening = _fetched_at("2026-09-23T00:30:00Z")          # 20:30 ET on the 22nd
    morning = dt.datetime(2026, 9, 22, 9, 35, tzinfo=ET)
    basis = evening.basis_for(1 / 12, now=morning)
    assert basis.as_of != dt.date(2026, 9, 22), (
        f"a curve published after 09:35 priced 09:35: {basis.describe()}")
    # The previous published curve is what was actually known at 09:35.
    assert basis.measured and basis.as_of == dt.date(2026, 9, 21)
    assert basis.rate == pytest.approx(0.0384)


def test_with_no_earlier_row_the_morning_gets_the_stated_default_and_why():
    evening = _fetched_at("2026-09-23T00:30:00Z", ONE_DAY)
    basis = evening.basis_for(1 / 12,
                              now=dt.datetime(2026, 9, 22, 9, 35, tzinfo=ET))
    assert basis.source == "default"
    assert basis.rate == DEFAULT_RATE
    assert "postdates" in basis.reason


# ------------------------------------------------ requirement zero: no refusal
def test_the_same_evening_live_price_keeps_the_curve_it_holds():
    evening = _fetched_at("2026-09-23T00:30:00Z")
    basis = evening.basis_for(1 / 12,
                              now=dt.datetime(2026, 9, 22, 20, 31, tzinfo=ET))
    assert basis.measured and basis.as_of == dt.date(2026, 9, 22)
    assert basis.rate == pytest.approx(0.0379)


def test_the_close_itself_may_read_that_day_s_curve():
    """A delayed book is struck at the session close (``quotes_struck_at``),
    16:00 ET, and the curve published that afternoon is available at it."""
    evening = _fetched_at("2026-09-23T00:30:00Z")
    close = dt.datetime(2026, 9, 22, 16, 0, tzinfo=ET)
    assert evening.basis_for(1 / 12, now=close).as_of == dt.date(2026, 9, 22)


def test_a_curve_already_in_hand_is_available_from_the_moment_it_was_held():
    """If the Treasury posted before 16:00 and the bot fetched it at 15:45,
    pricing at 15:50 reads it: it had demonstrably been published."""
    early = _fetched_at("2026-09-22T19:45:00Z")            # 15:45 ET
    at = dt.datetime(2026, 9, 22, 15, 50, tzinfo=ET)
    basis = early.basis_for(1 / 12, now=at)
    assert basis.measured and basis.as_of == dt.date(2026, 9, 22)


def test_the_next_morning_reads_yesterday_s_curve_as_before():
    evening = _fetched_at("2026-09-23T00:30:00Z")
    basis = evening.basis_for(1 / 12,
                              now=dt.datetime(2026, 9, 23, 9, 35, tzinfo=ET))
    assert basis.measured and basis.as_of == dt.date(2026, 9, 22)
    assert basis.age_days == 1


def test_the_publication_gate_compared_a_naive_instant_before_it_was_refused():
    """The gate added here compares the priced instant with an aware
    publication moment. Run before ``market_date`` has refused a naive
    instant, that comparison fails first, and the caller gets Python's
    "can't compare offset-naive and offset-aware datetimes" ``TypeError``
    instead of this repository's stated rule -- every timestamp is
    timezone-aware -- as the ``ValueError`` it has always raised here. The
    order in ``basis_for`` is therefore load-bearing: the date check first."""
    evening = _fetched_at("2026-09-23T00:30:00Z")
    with pytest.raises(ValueError, match="timezone-aware"):
        evening.basis_for(1 / 12, now=dt.datetime(2026, 9, 22, 9, 35))
