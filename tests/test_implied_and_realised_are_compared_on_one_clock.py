"""Implied volatility and realised volatility must be read on the same clock.

The mistake: ``VolReading.premium`` subtracted a realised volatility annualised
on 252 close-to-close sessions from an implied volatility solved on a 365-day
calendar clock. Measured on the captured 2026-09-03 Cboe book
(``tests/fixtures/tsla_chain_20260903.json.gz``), Cboe's published ``iv``
reproduces from the mid on the continuous calendar clock
(``years_to_expiry``) to a median ratio of 0.991-0.999 on every one of the
eight nearest expiries, while the trading-session clock is off by 1.49 at the
front. So the two numbers were on different clocks.

On a sub-week tenor that makes a contract priced at exactly the stock's own
per-session variance read RICH and pay the 0.70 penalty; across a weekend it
reads CHEAP and earns the 1.10 lift. Both are the unit error, not the market.
"""
import datetime as dt
import math

import pytest

from tbot.compute.timeto import (
    OVERNIGHT_SHARE,
    sessions_to_expiry,
    years_to_expiry,
)
from tbot.compute.volatility import (
    TRADING_DAYS,
    Richness,
    assess_volatility,
    realised_vol,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET

SPOT = 350.0


def _closes(step: float = 0.02715, n: int = 40) -> list[float]:
    """Alternating +step/-step log returns: realised of about 43.1%."""
    out = [100.0]
    for i in range(n):
        out.append(out[-1] * math.exp(step if i % 2 == 0 else -step))
    return out


CLOSES = _closes()
RV = realised_vol(CLOSES)


def _quote(expiry: dt.date, right: str, iv: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}00350000", root="TSLA",
        expiry=expiry, right=right, strike=SPOT, bid=2.00, ask=2.10,
        bid_size=None, ask_size=None, last=2.05, volume=100.0,
        open_interest=100.0, iv=iv, delta=0.5, gamma=0.01, theta=-0.1,
        vega=0.1)


def _snap(now: dt.datetime, expiry: dt.date, iv: float) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now,
                         spot=SPOT,
                         quotes=[_quote(expiry, "C", iv), _quote(expiry, "P", iv)])


def _read(now: dt.datetime, expiry: dt.date, iv: float):
    asof = now.astimezone(ET).date()
    return assess_volatility(_snap(now, expiry, iv), asof,
                             daily_closes=CLOSES)[expiry]


def _et(y, m, d, hh, mm=0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm, tzinfo=ET)


# ------------------------------------------------ the finding, reproduced
def test_a_zero_dte_priced_at_realised_per_session_variance_does_not_read_rich():
    """Friday 10:00 ET, expiring 16:00 today, priced at exactly realised.

    ``iv_cal`` is what a calendar-clock solver publishes for a contract whose
    variance to expiry equals the stock's own per-session variance over the
    time that is actually left. Before the fix this read RICH at about +0.36
    and paid a 0.70 penalty on a fairly priced contract.
    """
    now = _et(2026, 9, 4, 10)
    expiry = dt.date(2026, 9, 4)
    t_cal = 6.0 / (365.0 * 24.0)
    t_sess = (1.0 - OVERNIGHT_SHARE) * (6.0 / 6.5) / TRADING_DAYS
    iv_cal = RV * math.sqrt(t_sess / t_cal)
    assert iv_cal - RV > 0.20, "the calendar-clock premium must look large"

    r = _read(now, expiry, iv_cal)
    assert r.premium == pytest.approx(0.0, abs=1e-6)
    assert r.richness is Richness.FAIR
    assert r.buyer_factor == 1.0


def test_a_weekend_spanning_contract_does_not_read_cheap_on_calendar_time():
    """Friday 15:00 ET, expiring Wednesday 2026-09-09 across Labor Day.

    121 calendar hours hold only 2.1 sessions of variance. A calendar IV of
    37% against 43.1% realised read CHEAP and earned the 1.10 lift; on the
    session clock it is 47.5%, not cheap.
    """
    now = _et(2026, 9, 4, 15)
    r = _read(now, dt.date(2026, 9, 9), 0.37)
    assert r.richness is not Richness.CHEAP
    assert r.buyer_factor <= 1.0
    assert r.calendar_premium < -0.05, "the old reading was CHEAP"


# ------------------------------------------- requirement zero, both ways
def test_the_session_clock_never_manufactures_a_cheap_verdict():
    """CHEAP is the one verdict that lifts a score and opens the structural
    thesis, and the session clock's two approximations both lean optimistic
    for a buyer before noon. So a CHEAP that exists only on the session clock
    reads FAIR: neutral, neither the unit error's penalty nor a new lift.
    """
    now = _et(2026, 9, 14, 10)
    r = _read(now, dt.date(2026, 9, 14), 0.60)
    assert r.premium < -0.05, "cheap on the session clock"
    assert r.calendar_premium > 0.05, "rich on the calendar clock"
    assert r.richness is Richness.FAIR
    assert r.buyer_factor == 1.0
    assert "session clock only" in r.describe()


def test_a_genuinely_rich_zero_dte_still_pays_the_penalty():
    now = _et(2026, 9, 14, 10)
    r = _read(now, dt.date(2026, 9, 14), 1.60)
    assert r.richness is Richness.RICH
    assert r.buyer_factor == pytest.approx(0.70)


def test_a_genuinely_cheap_contract_on_both_clocks_still_reads_cheap():
    now = _et(2026, 9, 14, 12)
    r = _read(now, dt.date(2026, 10, 9), 0.30)
    assert r.calendar_premium < -0.05 and r.premium < -0.05
    assert r.richness is Richness.CHEAP
    assert r.buyer_factor == pytest.approx(1.10)


def test_a_month_out_verdict_barely_moves():
    """A month out the two clocks nearly agree and the verdict holds.

    Not exactly: Monday noon to a Friday four weeks on is 25.2 calendar days
    holding 19.4 sessions, where 252/365 would predict 17.4, because it spans
    three weekends rather than the three and a half a year averages. The
    clock is 0.946 -- a 5% correction, not the 48% one at the front.

    The reviewer's finding: reinstating the old defect (``VolReading.clock``
    stuck at its dataclass default of ``1.0``, i.e. the calendar-clock
    subtraction this fix removed) also gives ``abs(1.0 - 1.0) < 0.07`` and a
    RICH verdict at iv=0.55 against 43.1% realised, so the old assertions
    passed on the mutant. Pinning ``r.clock`` against the same
    session-clock/calendar-clock ratio ``test_the_clock_is_the_ratio_of_the_
    two_year_fractions`` checks, and requiring that ratio be measurably off
    1.0 (not just close to it), means a clock stuck at 1.0 fails the first
    assertion outright rather than slipping under the 7% band by coincidence.
    """
    now = _et(2026, 9, 14, 12)
    expiry = dt.date(2026, 10, 9)
    r = _read(now, expiry, 0.55)
    expected_clock = math.sqrt(years_to_expiry(now, expiry)
                               / (sessions_to_expiry(now, expiry) / TRADING_DAYS))
    assert r.clock == pytest.approx(expected_clock)
    assert 0.01 < abs(expected_clock - 1.0) < 0.07, \
        "a real but small correction, not the unclocked default of exactly 1.0"
    assert r.richness is Richness.RICH


def test_a_snapshot_whose_clock_cannot_be_read_is_unknown_not_a_raise():
    """A cycle never raises. A naive stamp cannot be placed on either clock,
    so the premium is unknown -- never the calendar-clock guess."""
    naive = dt.datetime(2026, 9, 14, 10)
    snap = _snap(naive, dt.date(2026, 9, 14), 0.60)
    r = assess_volatility(snap, dt.date(2026, 9, 14),
                          daily_closes=CLOSES)[dt.date(2026, 9, 14)]
    assert r.premium is None
    assert r.richness is Richness.UNKNOWN
    assert r.buyer_factor == 1.0


# ------------------------------------------------------- the session clock
def test_sessions_to_expiry_counts_only_what_is_left_of_today():
    w = 1.0 - OVERNIGHT_SHARE
    assert sessions_to_expiry(_et(2026, 9, 4, 10), dt.date(2026, 9, 4)) \
        == pytest.approx(w * 6.0 / 6.5)
    # Before the open the overnight gap is still ahead: a whole session.
    assert sessions_to_expiry(_et(2026, 9, 4, 9), dt.date(2026, 9, 4)) \
        == pytest.approx(1.0)
    # After Thursday's close, Friday's expiry is one whole session away.
    assert sessions_to_expiry(_et(2026, 9, 3, 16, 30), dt.date(2026, 9, 4)) \
        == pytest.approx(1.0)


def test_sessions_to_expiry_reads_holidays_and_half_days_from_the_calendar():
    w = 1.0 - OVERNIGHT_SHARE
    # Labor Day, Monday 2026-09-07, is closed: Tuesday and Wednesday remain.
    assert sessions_to_expiry(_et(2026, 9, 4, 15), dt.date(2026, 9, 9)) \
        == pytest.approx(w / 6.5 + 2.0)
    # 2026-11-27 closes at 13:00: at 10:00 three of three and a half hours.
    assert sessions_to_expiry(_et(2026, 11, 27, 10), dt.date(2026, 11, 27)) \
        == pytest.approx(w * 3.0 / 3.5)


def test_sessions_to_expiry_is_floored_and_refuses_a_naive_stamp():
    after = sessions_to_expiry(_et(2026, 9, 4, 17), dt.date(2026, 9, 4))
    assert 0.0 < after == pytest.approx((1.0 - OVERNIGHT_SHARE) / 6.5)
    with pytest.raises(ValueError):
        sessions_to_expiry(dt.datetime(2026, 9, 4, 10), dt.date(2026, 9, 4))


def test_the_clock_is_the_ratio_of_the_two_year_fractions():
    now = _et(2026, 9, 4, 10)
    expiry = dt.date(2026, 9, 4)
    r = _read(now, expiry, 0.50)
    expected = math.sqrt(years_to_expiry(now, expiry)
                         / (sessions_to_expiry(now, expiry) / TRADING_DAYS))
    assert r.clock == pytest.approx(expected)
    assert r.premium == pytest.approx(0.50 * expected - RV)
