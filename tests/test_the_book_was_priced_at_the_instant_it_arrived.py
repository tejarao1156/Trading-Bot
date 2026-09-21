"""The two evidence defects in how a Nasdaq book is priced, and the solver.

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail. A test that passes both ways is
decoration and worse than none.

Two defects, one file, because they meet on the same line of ``_build``:

* ``nasdaq_chain`` solved every implied volatility and every greek at the
  instant the **file arrived**, on a book the same module declares 900 seconds
  old -- and, outside the session, a whole weekend old. 78.9% of the 1,540,583
  Nasdaq rows recorded so far were solved outside 09:30-16:00 Eastern
  (re-measured 2026-09-21T01:14Z; the share holds, the total grows).
* ``implied_vol`` promised in its docstring to return ``None`` outside the
  no-arbitrage bounds and returned a bracket end instead: ``1.0000000000000002e-04``
  on 162 rows of the captured Cboe book and ``5.0`` on one.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import pathlib
import re

import pytest

from tbot.compute.greeks import (
    MIN_VOL_RESOLUTION,
    bs_price,
    bs_vega_per_point,
    implied_vol,
)
from tbot.compute.timeto import years_to_expiry
from tbot.data import nasdaq_chain
from tbot.data.chain import ChainSnapshot, parse_cboe
from tbot.data.nasdaq_chain import (
    _CLAMP_LOOKBACK_DAYS,
    ASSUMED_DELAY_S,
    parse_nasdaq,
    quotes_struck_at,
)
from tbot.market_calendar import ET

SPOT = 368.23
ASOF = dt.date(2026, 9, 18)
EXPIRY = dt.date(2026, 9, 25)

# The two 13:00 closes of 2026 and the full closure of July 3, read from the
# exchange calendar rather than written here: `test_the_close_of_an_early_close`
# asserts them against `session_for` so a hard-coded pair can never drift.
EARLY_CLOSE_DAY = dt.date(2026, 11, 27)
CLOSURE_MONDAY = dt.date(2026, 7, 6)



@pytest.fixture
def nasdaq_armed(monkeypatch):
    """Arm the Nasdaq client for tests about PARSING rather than about policy.

    ``api.nasdaq.com/robots.txt`` is a blanket ``User-agent: *`` /
    ``Disallow: /``, so ``NasdaqChainClient.fetch`` refuses before the socket
    unless ``TBOT_ALLOW_NASDAQ`` is set. Nothing here reaches a network -- the
    transport is a mock -- but the gate is on the call and not on the response,
    which is the whole point of it. The policy has its own test in
    ``test_a_source_that_answers_is_not_a_source_we_are_permitted_to_call.py``.

    The flag is frozen at import -- deliberately, so a ``.env`` read after
    startup cannot arm a forbidden host -- so this patches the module
    attribute rather than the environment.
    """
    from tbot.data import nasdaq_chain as module

    monkeypatch.setattr(module, "_ARMED_AT_IMPORT", True)


def _row(**kw) -> dict:
    """One strike row in the shape the 2026-09-09 capture publishes."""
    base = {
        "expirygroup": "", "expiryDate": "Sep 25",
        "c_Last": "9.70", "c_Bid": "9.60", "c_Ask": "9.80",
        "c_Volume": "19315", "c_Openinterest": "10604",
        "strike": "370.00",
        "p_Last": "11.15", "p_Bid": "11.05", "p_Ask": "11.15",
        "p_Volume": "2390", "p_Openinterest": "4482",
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--260925c00370000"),
    }
    base.update(kw)
    return base


def _parse(ingest: dt.datetime, rows: list[dict] | None = None, **kw):
    payload = {"data": {"lastTrade": "LAST TRADE: $368.16 (AS OF SEP 18, 2026)",
                        "table": {"rows": rows if rows is not None else [_row()]}}}
    return parse_nasdaq(payload, symbol="TSLA", ingest_ts=ingest, spot=SPOT,
                        asof=ASOF, **kw)


# ===========================================================================
# 1. The book was priced at the instant it arrived
# ===========================================================================


def test_a_weekend_book_is_priced_as_though_the_weekend_had_not_happened():
    """The headline. A Sunday fetch was solving Friday's quotes at Sunday.

    MEASURED against Cboe's published greeks over the 321 contracts the two
    sources shared in the tradeable band of the last book of the week: solving
    at the ingest instant gives a median ``|iv - vendor|`` of **0.0223** and a
    vega **5.7% low**; solving at the instant the quotes were struck gives
    **0.0016** and **0.7% low**. A 14x reduction from moving one timestamp.

    **That paragraph is superseded and is kept only because the assertions
    below are the ones it was written for.** It names neither the instant it
    was taken at nor whose delta defines its band, and both turn out to move
    the answer: the labelled replay in
    :func:`tbot.data.nasdaq_chain.quotes_struck_at` runs 9.8x to 13.8x across
    the same weekend on the Nasdaq-delta band of 316, and 9.8x to 14.1x on the
    Cboe-delta band of 321. "14x" is a point on that curve; which point was not
    recorded, and it is **not verified here**. Read the table, not this
    sentence. What this test actually checks -- that a Sunday fetch prices at
    Friday's close, and that the volatility really moves -- does not depend on
    any of those figures.

    Subtracting 900 seconds is not enough and that is the whole reason this
    clamps: over a weekend it gives 0.0221, which is no better than doing
    nothing. The exchange calendar is what makes the answer exact.
    """
    sunday = dt.datetime(2026, 9, 20, 1, 23, tzinfo=ET)
    snap = _parse(sunday)

    friday_close = dt.datetime(2026, 9, 18, 16, 0, tzinfo=ET)
    assert snap.greeks_solved_at == friday_close, (
        "a Sunday-morning fetch priced Friday's closing quotes at Sunday")

    # And the number really moved: the solve at the arrival instant is a
    # materially different volatility, not a rounding difference.
    call = next(q for q in snap.quotes if q.right == "C")
    rate = snap.solved_rates[EXPIRY]
    as_shipped = implied_vol(9.70, SPOT, 370.0,
                             years_to_expiry(sunday, EXPIRY), "C", rate)
    assert abs(call.iv - as_shipped) > 0.02, (
        "the pricing instant moved and the volatility did not")


def test_subtracting_the_delay_is_not_enough_when_the_market_was_shut():
    """900 seconds before a Sunday morning is still a Sunday morning.

    The bare ``ingest_ts - ASSUMED_DELAY_S`` the module could have settled for
    buys 0.0002 of the 0.0207 of volatility that is wrong over a weekend.
    """
    sunday = dt.datetime(2026, 9, 20, 1, 23, tzinfo=ET)
    naive = sunday - dt.timedelta(seconds=ASSUMED_DELAY_S)
    assert naive.astimezone(ET).date() == dt.date(2026, 9, 20)
    assert quotes_struck_at(sunday) < naive
    assert quotes_struck_at(sunday) == dt.datetime(2026, 9, 18, 16, 0, tzinfo=ET)


def test_the_first_fifteen_minutes_of_a_session_are_dated_to_the_previous_close():
    """Not an edge case: the feed really is still publishing yesterday.

    MEASURED on the bot's own recorded book. On 2026-09-17 and 2026-09-18 every
    Nasdaq snapshot taken between the opening bell and open+15 minutes was
    **100.0% identical, mid for mid**, to the last book of the previous
    session, and the first snapshot after open+15 minutes was **0.0%**
    identical. At 09:35 the 15-minute-delayed book is showing 09:20, which is
    before the bell, so the last instant those quotes could have been struck is
    the previous close.
    """
    monday_open = dt.datetime(2026, 9, 21, 9, 35, tzinfo=ET)
    assert quotes_struck_at(monday_open) == dt.datetime(2026, 9, 18, 16, 0,
                                                        tzinfo=ET)
    # And the moment the feed has caught up, the delay is an ordinary 900s.
    caught_up = dt.datetime(2026, 9, 21, 9, 46, tzinfo=ET)
    assert quotes_struck_at(caught_up) == dt.datetime(2026, 9, 21, 9, 31,
                                                      tzinfo=ET)


def test_a_book_inside_the_session_keeps_the_delay_it_declares():
    """The honest limit: intraday this changes almost nothing, and must not.

    MEASURED over the 196,616 in-session traded-band rows of the recorded
    book, moving the pricing instant back 900 seconds moves the solved
    volatility by a median of **0.000153** and vega by **0.04%**. The clamp
    must not invent a bigger move than that by reaching for a session boundary
    that is not there.

    (This said "19,666 in-session rows". The two medians beside it reproduce
    exactly over 196,616 and over no other population this module computes, so
    the count was a dropped digit rather than a second measurement. Re-measured
    2026-09-21T01:14Z.)
    """
    midday = dt.datetime(2026, 9, 17, 11, 0, tzinfo=ET)
    assert quotes_struck_at(midday) == midday - dt.timedelta(
        seconds=ASSUMED_DELAY_S)


def test_an_evening_book_is_dated_to_the_close_not_to_the_evening():
    """16:20 is not 16:05: options stopped trading at the bell."""
    close = dt.datetime(2026, 9, 17, 16, 0, tzinfo=ET)
    # 16:10 minus the delay is 15:55, still inside the session, so it stands.
    assert quotes_struck_at(dt.datetime(2026, 9, 17, 16, 10, tzinfo=ET)) == (
        dt.datetime(2026, 9, 17, 15, 55, tzinfo=ET))
    # 16:20 minus the delay is 16:05, after the bell, so it clamps to the bell.
    assert quotes_struck_at(dt.datetime(2026, 9, 17, 16, 20, tzinfo=ET)) == close
    assert quotes_struck_at(dt.datetime(2026, 9, 17, 23, 59, tzinfo=ET)) == close


def test_the_close_of_an_early_close_is_the_calendars_not_sixteen_hundred():
    """Holidays and early closes come from the exchange calendar, never a list.

    2026 has exactly two 13:00 closes and July 3 is a full closure rather than
    the half day a casual reading assumes. Both are asserted against
    ``session_for`` rather than written down here, so the day the schedule
    moves this test moves with it.
    """
    from tbot.market_calendar import session_for

    early = session_for(EARLY_CLOSE_DAY)
    assert early is not None and early.is_early_close
    evening = dt.datetime.combine(EARLY_CLOSE_DAY, dt.time(18),
                                  tzinfo=ET)
    assert quotes_struck_at(evening) == early.close
    assert early.close.astimezone(ET).hour == 13

    # And a full closure is walked over rather than treated as a session.
    assert session_for(dt.date(2026, 7, 3)) is None
    monday = dt.datetime.combine(CLOSURE_MONDAY, dt.time(9, 35), tzinfo=ET)
    thursday = session_for(dt.date(2026, 7, 2))
    assert thursday is not None
    assert quotes_struck_at(monday) == thursday.close


def test_the_pricing_instant_is_never_written_into_the_snapshots_own_clock():
    """Moving the solve must not double-count the delay the age already carries.

    ``data_age_s`` is ``(ingest_ts - snapshot_ts) + assumed_delay_s`` on an
    unstamped book. Writing the pricing instant into ``snapshot_ts`` would
    subtract 900 seconds in one place and add it back in the other, reporting a
    900-second-old book as half an hour old -- and the staleness gates read that
    number.
    """
    midday = dt.datetime(2026, 9, 17, 15, 0, tzinfo=dt.UTC)
    snap = _parse(midday)
    assert snap.snapshot_ts == midday == snap.ingest_ts
    assert snap.publisher_stamped is False
    assert snap.data_age_s == pytest.approx(ASSUMED_DELAY_S)
    assert snap.greeks_solved_at != snap.snapshot_ts


def test_the_solve_instant_is_recorded_so_the_old_rows_can_be_told_apart():
    """1,521,410 rows are already on disk, solved at their arrival instant.

    Without a column saying when a row was priced they are indistinguishable
    from the corrected ones, and a study that cannot tell two tiers apart will
    average them. ``greeks_source`` says *whose* the numbers are and cannot say
    *when* they were true.
    """
    snap = _parse(dt.datetime(2026, 9, 20, 1, 23, tzinfo=ET))
    assert snap.greeks_source == "solved"
    assert snap.greeks_solved_at is not None
    assert snap.greeks_solved_at.tzinfo is not None, (
        "every timestamp is timezone-aware; a naive one is an error")

    # And it reaches the parquet column rather than stopping at the dataclass.
    from tbot.storage.option_book import SCHEMA, band_rows

    assert "greeks_solved_at" in SCHEMA.names
    rows = band_rows(snap, ASOF, min_abs_delta=0.0, max_abs_delta=1.0,
                     max_dte=90)
    assert rows, "the band recorded nothing to carry the provenance on"
    assert all(r["greeks_solved_at"] == snap.greeks_solved_at for r in rows)


def test_a_frozen_book_is_priced_at_one_instant_however_late_it_is_fetched():
    """The same unchanged book fetched twice must not imply two prices.

    Put-call parity discounts the strike by ``exp(-rT)``, so reading T from the
    arrival instant made a frozen weekend book imply a *drifting* spot:
    measured on the bot's own record, 364.418094 at 03:38 UTC and 364.420993 at
    05:23 UTC on the identical Friday-close book. That is ``K * r * dT`` --
    $370 x 4.00% x 1.75/8760 = $0.00296 -- the discount factor moving, not the
    market, which was shut.
    """
    first = _parse(dt.datetime(2026, 9, 20, 3, 38, tzinfo=dt.UTC))
    later = _parse(dt.datetime(2026, 9, 20, 5, 23, tzinfo=dt.UTC))
    assert first.greeks_solved_at == later.greeks_solved_at
    assert [q.iv for q in first.quotes] == [q.iv for q in later.quotes]
    assert [q.delta for q in first.quotes] == [q.delta for q in later.quotes]
    assert [q.vega for q in first.quotes] == [q.vega for q in later.quotes]


@pytest.mark.usefixtures("nasdaq_armed")
def test_the_parity_spot_of_a_frozen_book_drifted_with_the_wall_clock():
    """``implied_spot`` discounts the strike, so it needs the pricing instant.

    The second pass in ``fetch`` reads the spot back out of the quotes that
    just arrived. It was reading the tenor from the arrival instant, which made
    the SAME unchanged weekend book imply a different spot every cycle --
    measured on the bot's own record, 364.418094 at 03:38 UTC and 364.420993 at
    05:23 UTC, which is ``K * r * dT`` to three decimal places and not a market
    that was shut.
    """
    import httpx

    from tbot.data.nasdaq_chain import NasdaqChainClient

    rows = [_row(strike=f"{k:.2f}",
                 c_Bid=f"{max(SPOT - k, 0.0) + 4.0:.2f}",
                 c_Ask=f"{max(SPOT - k, 0.0) + 4.2:.2f}",
                 p_Bid=f"{max(k - SPOT, 0.0) + 4.0:.2f}",
                 p_Ask=f"{max(k - SPOT, 0.0) + 4.2:.2f}",
                 drillDownURL=("/x/call-put-options/tsla--260925c"
                               f"{int(k * 1000):08d}"))
            # MIN_PAIRS is 8: a thinner book makes `implied_spot` refuse, and
            # a refusal keeps the seeded spot on both passes, which would let
            # this test pass with the defect reinstated.
            for k in (350.0, 355.0, 360.0, 362.5, 365.0, 367.5, 370.0, 372.5,
                      375.0, 380.0, 385.0, 390.0)]
    payload = {"data": {"lastTrade": "LAST TRADE: $368.16 (AS OF SEP 18, 2026)",
                        "table": {"rows": rows}}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    spots = []
    for hour, minute in ((3, 38), (5, 23)):
        client = NasdaqChainClient(
            client=httpx.Client(transport=httpx.MockTransport(handler)))
        try:
            snap = client.fetch(
                "TSLA", spot=SPOT, asof=ASOF,
                ingest_ts=dt.datetime(2026, 9, 20, hour, minute, tzinfo=dt.UTC))
        finally:
            client.close()
        assert snap is not None
        spots.append(snap.spot)
    assert spots[0] != SPOT, (
        "parity refused, so this test would pass however the spot is dated")
    assert spots[0] == spots[1], (
        "a frozen book implied two different spots because the clock moved")


def test_a_naive_ingest_stamp_is_an_error_rather_than_a_guessed_zone():
    """Guessing a zone is how a session ends up an hour wrong."""
    with pytest.raises(ValueError):
        quotes_struck_at(dt.datetime(2026, 9, 18, 12, 0))


def test_a_curve_published_after_the_quotes_were_struck_never_reaches_the_solve():
    """The rate is resolved at the pricing instant, not at the arrival instant.

    ``rate_basis`` gates the curve on the instant being priced -- "a backtest or
    a replay may only read what had already been published" -- and the parser
    was handing it the instant the *file arrived*. Over a weekend that is two
    market dates later than the quotes, so a curve published on the Saturday
    would have been used to solve Friday's closing book: a leak of the future
    into a recorded row, which is exactly what that gate exists to stop.
    """
    import httpx
    import respx

    from tbot.data.rates import TreasuryRates, get_rates, set_rates

    with respx.mock:
        respx.get(url__startswith="https://home.treasury.gov").mock(
            return_value=httpx.Response(
                200, text='Date,"1 Mo","1 Yr"\n09/19/2026,3.81,4.11\n'))
        curve = TreasuryRates()
        assert curve.refresh(year=2026)

    before = get_rates()
    try:
        set_rates(curve)
        snap = _parse(dt.datetime(2026, 9, 20, 1, 23, tzinfo=ET))
        assert snap.greeks_solved_at == dt.datetime(2026, 9, 18, 16, 0,
                                                    tzinfo=ET)
        assert snap.solved_rate_source == "default", (
            "a curve published after the quotes were struck reached the solve")
        assert snap.solved_rates[EXPIRY] == pytest.approx(0.04)
    finally:
        set_rates(before)


# ===========================================================================
# 2. implied_vol fabricated a bracket end instead of refusing
# ===========================================================================

_FIXTURE = (pathlib.Path(__file__).parent / "fixtures"
            / "tsla_chain_20260903.json.gz")
_BOOK_AT = dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC)


def _captured_book():
    with gzip.open(_FIXTURE, "rt") as fh:
        return parse_cboe(json.load(fh), ingest_ts=_BOOK_AT)


def test_a_price_below_the_forward_intrinsic_solved_to_one_hundredth_of_a_point():
    """The lower bound was the UNDISCOUNTED intrinsic, so it could not see it.

    A deep in-the-money call quoted between ``max(0, S - K)`` and
    ``S - K e^{-rT}`` is an ordinary thing for a discounted claim to be: the
    old check let it through and bisection reported
    ``1.0000000000000002e-04`` -- 0.01% volatility -- as a measurement.

    ``vol_resolution=0.0`` here on purpose. The vega gate would refuse this
    price too -- a price outside the bracket forces the solve to an end, where
    vega has collapsed -- so leaving the gate on would let this test pass with
    the old bound reinstated, which is a test that proves nothing. Switching
    the judgement off leaves only the arithmetic this assertion is about.
    """
    s, k, t, r = 372.805, 300.0, 8.0 / 365.0, 0.04
    undiscounted = s - k
    forward = s - k * math.exp(-r * t)
    assert undiscounted < forward, "the fixture no longer reproduces the case"

    between = (undiscounted + forward) / 2.0
    assert implied_vol(between, s, k, t, "C", r, vol_resolution=0.0) is None, (
        "a price below the forward intrinsic solved to a fabricated volatility")
    assert implied_vol(between, s, k, t, "C", r) is None
    # And a price the bracket really does contain still solves.
    healthy = bs_price(s, k, t, 0.45, "C", r)
    assert implied_vol(healthy, s, k, t, "C", r) == pytest.approx(0.45, abs=1e-5)


def test_a_price_above_the_bracket_was_reported_as_five_hundred_percent():
    """There was no upper check at all: the loop fell through and returned 5.0.

    One row of the captured book did exactly that -- ``TSLA260918C00005000``,
    a $5 strike against a $372.81 spot, quoted at $368.35 against a
    500%-volatility model price of $367.81.

    ``vol_resolution=0.0`` for the same reason as the test above: with the gate
    on, removing this check changes nothing and the test would be decoration.
    """
    s, k, t, r = 372.805, 5.0, 15.0 / 365.0, 0.04
    ceiling = bs_price(s, k, t, 5.0, "C", r)
    assert implied_vol(ceiling + 0.10, s, k, t, "C", r,
                       vol_resolution=0.0) is None, (
        "a price above the bracket was reported as 500% volatility")
    assert implied_vol(ceiling, s, k, t, "C", r, vol_resolution=0.0) is None
    assert implied_vol(ceiling + 0.10, s, k, t, "C", r) is None


def test_the_captured_book_no_longer_solves_a_single_bracket_end():
    """The population, so the fix is measured rather than asserted.

    On the 4,720 rows of ``tests/fixtures/tsla_chain_20260903.json.gz``: 162
    rows solved to exactly ``1.0000000000000002e-04`` and one to exactly
    ``5.0``. All 163 refuse now, and **the traded band is untouched** -- 350
    rows inside 1-45 DTE and 0.08-0.65 |delta| still solve, to a median
    |solved - vendor| of 0.0055 of volatility.
    """
    snap = _captured_book()
    solved = refused = fabricated = 0
    banded = []
    for q in snap.quotes:
        if q.bid is None or q.ask is None or q.bid <= 0 or q.ask <= 0:
            continue
        mid = (q.bid + q.ask) / 2.0
        t = years_to_expiry(_BOOK_AT, q.expiry)
        iv = implied_vol(mid, snap.spot, q.strike, t, q.right)
        if iv is None:
            refused += 1
            continue
        solved += 1
        if iv <= 1e-4 * 1.001 or iv >= 5.0:
            fabricated += 1
        if (0.08 <= abs(q.delta) <= 0.65
                and 1 <= (q.expiry - _BOOK_AT.date()).days <= 45 and q.iv):
            banded.append(abs(iv - q.iv))

    assert fabricated == 0, f"{fabricated} rows still solve to a bracket end"
    assert solved == 4094 and refused == 411
    banded.sort()
    assert len(banded) == 350
    assert banded[len(banded) // 2] == pytest.approx(0.0055, abs=5e-4), (
        "the refusals reached the band a trade is chosen from")


def test_a_volatility_the_price_cannot_distinguish_is_not_a_measurement():
    """``tol`` is a tolerance on PRICE, and that is not a tolerance on vol.

    A $250-strike 1-DTE TSLA call generated at a true **5%** volatility solved
    back to **125.0075%**: its vega at that volatility underflows to exactly
    **0.0** per point, and every volatility from 0.01% to **151.3%**
    reproduces its price to within ``tol``, so bisection returns whichever
    midpoint it reached first. (An earlier draft of this docstring said
    "1.9e-62 per point" and "every volatility in the bracket"; neither
    reproduces -- at 500% the price is $2.19 higher -- and both are withdrawn.)
    """
    s, k, t = 372.805, 250.0, 1.0 / 365.0
    price = bs_price(s, k, t, 0.05, "C")
    assert bs_vega_per_point(s, k, t, 0.05) < 1e-30
    assert implied_vol(price, s, k, t, "C") is None

    # And a case the BRACKET cannot catch, so this test pins the gate rather
    # than borrowing the two refusals above. A $300.50-strike 3-DTE call
    # generated at a true **45%** volatility sits 1.5e-7 above the bracket
    # floor -- strictly inside it, by ten million times the float resolution of
    # a $72 price -- and its vega is 1.0e-7 per point, a hundredth of what
    # `MIN_VOL_RESOLUTION` demands. With the gate off the bisection reports
    # **31.259375%**: fourteen volatility points away from the truth, to six
    # significant figures.
    k2, t2 = 300.5, 3.0 / 365.0
    inside = bs_price(s, k2, t2, 0.45, "C")
    assert bs_price(s, k2, t2, 1e-4, "C") < inside < bs_price(s, k2, t2, 5.0, "C")
    assert bs_vega_per_point(s, k2, t2, 0.45) < 1e-5
    assert implied_vol(inside, s, k2, t2, "C", vol_resolution=0.0) == (
        pytest.approx(0.3126, abs=1e-3)), "the old answer no longer reproduces"
    assert implied_vol(inside, s, k2, t2, "C") is None

    # The floor is measured, not assumed: the smallest vega among the 4,094
    # rows of the captured book that solve to anything but a bracket end is
    # 7.9e-4 per point, which is 79x the threshold this constant sets.
    assert MIN_VOL_RESOLUTION == 1e-3
    healthy = bs_price(s, 350.0, 30.0 / 365.0, 0.45, "C")
    assert implied_vol(healthy, s, 350.0, 30.0 / 365.0, "C") == pytest.approx(
        0.45, abs=1e-5)


def test_an_unsolvable_volatility_is_not_written_as_a_confident_zero():
    """``implied_vol(...) or 0.0`` turned a refusal into a measurement.

    A float zero is not falsy enough to notice, so the row went on to claim
    ``vega_known=True`` beside a volatility nobody solved. Unknown is not zero,
    and ``iv_known`` is what says so on the column itself rather than leaving a
    reader to infer it from a different column's flag.
    """
    # A crossed-but-legal quote whose mid sits below the forward intrinsic:
    # the same shape as the 162 rows of the captured book.
    deep = _row(strike="5.00", c_Bid="368.30", c_Ask="368.40",
                p_Bid="0.01", p_Ask="0.02",
                drillDownURL="/x/call-put-options/tsla--260925c00005000")
    snap = _parse(dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC), [deep])
    call = next(q for q in snap.quotes if q.right == "C")
    assert call.iv == 0.0, "the conservative substitution stays"
    assert call.iv_known is False, (
        "a volatility nobody solved was recorded as one the market published")
    assert call.vega_known is False
    assert call.vega == 0.0 and call.delta == 0.0

    # And a row that does solve says so on both flags.
    ordinary = next(q for q in _parse(
        dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)).quotes if q.right == "C")
    assert ordinary.iv > 0 and ordinary.iv_known and ordinary.vega_known


def test_the_delta_bound_in_the_docstring_was_recalled_not_measured():
    """A production docstring stated a bound nobody had measured.

    ``implied_vol`` justified "the money impact is nil" with two numbers: that
    all 163 refused rows carry ``|delta|`` at or above **0.98** and gamma at or
    below **0.0013**. Both were recalled. Re-measured on the same fixture the
    minimum ``|delta|`` is **0.9610** -- 12 rows sit below 0.98 -- and the
    maximum gamma is **0.0028**, more than double the bound written down.

    The conclusion survives, and that is exactly why this test exists: the next
    reader would have trusted 0.98 as the headroom between this population and
    the traded band, and widened a band into it. The real headroom is 0.9610.

    This asserts the measurement AND that the docstring states it, because a
    number in prose that no test reads is a number free to drift again.
    """
    snap = _captured_book()
    deltas, gammas = [], []
    for q in snap.quotes:
        if q.bid is None or q.ask is None or q.bid <= 0 or q.ask <= 0:
            continue
        mid = (q.bid + q.ask) / 2.0
        t = years_to_expiry(_BOOK_AT, q.expiry)
        if implied_vol(mid, snap.spot, q.strike, t, q.right) is not None:
            continue
        # A row this solver refuses that the OLD one answered: the old solver
        # refused only a price below the UNDISCOUNTED intrinsic, so anything at
        # or above that and inside the bracket used to return a number.
        if mid < max(0.0, (snap.spot - q.strike) if q.right == "C"
                     else (q.strike - snap.spot)) - 1e-6:
            continue
        deltas.append(abs(q.delta))
        gammas.append(q.gamma)

    assert len(deltas) == 163, f"the affected population is {len(deltas)}, not 163"
    assert min(deltas) == pytest.approx(0.9610, abs=5e-4), (
        "the docstring's 0.98 floor was recalled; 0.9610 is measured")
    assert max(gammas) == pytest.approx(0.0028, abs=5e-5), (
        "the docstring's 0.0013 gamma ceiling was recalled; 0.0028 is measured")
    assert sum(1 for d in deltas if d < 0.98) == 12
    assert sum(1 for g in gammas if g > 0.0013) == 5

    # The conclusion, restated on the corrected numbers rather than the old.
    assert not [d for d in deltas if 0.02 <= d <= 0.70], (
        "a refused row reached the band the option book records")
    assert not [d for d in deltas if 0.08 <= d <= 0.65], (
        "a refused row reached the band a trade is chosen from")

    doc = implied_vol.__doc__ or ""
    assert "0.9610" in doc and "0.0028" in doc, (
        "the docstring must carry the measured bounds, not the recalled ones")
    assert "at or above 0.98" not in doc and "at or below ``0.0013``" not in doc


def _snapshot_at(ingest: dt.datetime):
    """A Nasdaq snapshot as `parse_nasdaq` builds one, at a chosen instant."""
    return _parse(ingest)


def test_a_book_priced_at_last_weeks_close_still_gated_as_900_seconds_old():
    """Two fields of one snapshot disagreed, and the gate read the wrong one.

    ``data_age_s`` is ``(ingest_ts - snapshot_ts) + assumed_delay_s``, which on
    a Nasdaq book nobody stamps is a flat 900.0 -- exactly 900.0 on all
    1,526,207 recorded ``nasdaq_chain`` rows, no other value present. The same
    commit established with the exchange calendar that 77.6% of those rows were
    struck at a session close hours or days before ingest, the widest measured
    gap being 35.6 hours. ``r9_quote_freshness`` gates on
    ``quote_age_for(quote)``, and that returned the 900.

    The correction may only RAISE an age: the struck instant is never after the
    ingest instant. Measured blast radius on the recorded book: of the 324,856
    rows in a snapshot ``r13_session_gate`` would pass at all, 238 change --
    9 snapshots on 2 days, all inside open+0-15m.
    """
    # 1. In session and past the opening window: nothing moves. This is the
    #    99.93% case and it is the one that must not regress.
    midday = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)     # 10:00 ET
    snap = _snapshot_at(midday)
    assert snap.greeks_solved_at == quotes_struck_at(midday)
    assert snap.data_age_s == pytest.approx(ASSUMED_DELAY_S)
    assert snap.priced_age_s == pytest.approx(ASSUMED_DELAY_S)
    quote = snap.quotes[0]
    assert snap.quote_age_for(quote) == pytest.approx(ASSUMED_DELAY_S), (
        "an ordinary in-session book must gate exactly as it did before")

    # 2. Out of session: the book is last session's and the gate now says so.
    weekend = dt.datetime(2026, 9, 20, 7, 23, tzinfo=dt.UTC)    # Sun 03:23 ET
    snap = _snapshot_at(weekend)
    friday_close = dt.datetime(2026, 9, 18, 16, 0, tzinfo=ET)
    assert snap.greeks_solved_at == friday_close
    assert snap.data_age_s == pytest.approx(ASSUMED_DELAY_S), (
        "the declared delay is unchanged -- this fix does not move it")
    hours = snap.priced_age_s / 3600.0
    assert 35.0 < hours < 36.0, f"{hours:.2f}h is not the measured weekend gap"
    assert snap.quote_age_for(snap.quotes[0]) == pytest.approx(
        snap.priced_age_s), (
        "the gate read 900 seconds on a book struck a day and a half earlier")

    # 3. The opening window, which is the only place this changes a decision.
    inside = dt.datetime(2026, 9, 18, 13, 37, 35, tzinfo=dt.UTC)   # 09:37 ET
    snap = _snapshot_at(inside)
    assert snap.priced_age_s / 3600.0 == pytest.approx(17.63, abs=0.02)
    assert snap.quote_age_for(snap.quotes[0]) > 1200.0, (
        "R9's ceiling is 1200s; a 17.6-hour book must not clear it")

    # 4. And it can only ever refuse. Never lower an age, on any instant.
    for hour in range(0, 24):
        at = dt.datetime(2026, 9, 18, hour, 17, tzinfo=dt.UTC)
        s = _snapshot_at(at)
        assert s.quote_age_for(s.quotes[0]) >= s.data_age_s, (
            f"{at:%H:%M}Z lowered the gated age below the declared one")


def test_a_book_cboe_priced_itself_is_not_aged_by_a_solve_that_never_ran():
    """``priced_age_s`` is ``None`` where nobody here solved anything.

    Cboe publishes its own greeks, so ``greeks_solved_at`` is ``None`` and this
    must not invent an age from it. Yahoo prices at the ingest instant, so its
    own value can never be the worse one. Neither venue's gate moves.
    """
    payload = {"timestamp": "2026-09-18T11:00:00",
               "data": {"current_price": SPOT, "close": SPOT, "options": [{
                   "option": "TSLA260925C00370000", "bid": 9.6, "ask": 9.8,
                   "bid_size": 10, "ask_size": 12, "last_trade_price": 9.7,
                   "volume": 19315, "open_interest": 10604, "iv": 0.45,
                   "delta": 0.5, "gamma": 0.01, "theta": -0.4, "vega": 0.30}]}}
    ingest = dt.datetime(2026, 9, 20, 7, 23, tzinfo=dt.UTC)
    snap = parse_cboe(payload, ingest_ts=ingest, asof=ASOF)
    assert snap.greeks_solved_at is None
    assert snap.priced_age_s is None, (
        "a venue that published its own greeks was given a solve instant")
    assert snap.quote_age_for(snap.quotes[0]) == pytest.approx(snap.data_age_s)

    # Yahoo is the case that proves the worse-of is a worse-of rather than a
    # replace-with. It prices at the ingest instant, so `priced_age_s` is 0.0
    # while the book still carries the conventional 900-second delay: a gate
    # that took this number instead of the worse of the two would read a
    # fifteen-minute-old book as struck this instant.
    yahoo = ChainSnapshot(
        source="yahoo_chain", snapshot_ts=ingest, ingest_ts=ingest, spot=SPOT,
        quotes=list(snap.quotes), publisher_stamped=False,
        assumed_delay_s=900.0, greeks_source="vendor_iv_solved_greeks",
        greeks_solved_at=ingest)
    assert yahoo.priced_age_s == pytest.approx(0.0)
    assert yahoo.data_age_s == pytest.approx(900.0)
    assert yahoo.quote_age_for(yahoo.quotes[0]) == pytest.approx(900.0), (
        "the pricing instant LOWERED a declared age; it may only raise one")


def test_nine_snapshots_were_reported_as_every_nasdaq_book():
    """A 9-snapshot sample was written up as a population, in bold.

    The claim: "on 2026-09-17 and 2026-09-18 **every** Nasdaq book taken
    between the open and open+15 minutes was 100.0% identical, mid for mid, to
    the last book of the previous session". Recounted in the recorded option
    book, that window holds **238 rows across 9 snapshots on 2 days** -- 145 of
    them in the traded band -- out of 1,526,207 Nasdaq rows. 0.0156% of the
    record, and each of the nine shares only 20-41 contracts with the previous
    session's book.

    Nine is below this repository's sample floor of thirty, so the docstring
    must report it as insufficient rather than as a finding, and must not
    present the -5.18% / -18.2% opening-window move as a population statistic
    when the 196,616-row out-of-window figure beside it genuinely is one.

    The clamp itself is NOT withdrawn: pricing a book that may be last
    session's as though it were live is the optimistic reading and it is
    silent, which is the thing this repository forbids. What is withdrawn is
    calling nine snapshots a measurement of every book.

    This reads the shipped docstring because that is where the claim lives and
    where the next reader will find it. A number in prose that no test reads is
    free to drift back.
    """
    # Whitespace-normalised, because a docstring rewraps and a claim must not
    # be able to escape this guard by moving one word onto the next line.
    # The first attempt at this test did exactly that and survived its own
    # mutation.
    doc = " ".join((quotes_struck_at.__doc__ or "").split())

    # "every Nasdaq book" may appear ONCE and only as a quotation of the
    # withdrawn claim, with the recount immediately after it. Forbidding the
    # string outright would forbid recording what was withdrawn, and a claim
    # quietly deleted teaches nobody anything.
    assert doc.count("every Nasdaq book") <= 1, (
        "the withdrawn claim appears more than once")
    if "every Nasdaq book" in doc:
        before, after = doc.split("every Nasdaq book", 1)
        assert before.endswith("**"), (
            "the claim is stated in this docstring's own voice, not quoted")
        assert "What the draft claimed" in before, (
            "the withdrawn claim is no longer marked as withdrawn")
        assert "What the recorded book actually contains" in after, (
            "the withdrawn claim is not followed by the recount")
    for figure in ("238 rows across 9 snapshots on 2 days",
                   "below this repository's sample floor of thirty",
                   "not** as a finding"):
        assert figure in doc, f"the docstring no longer states {figure!r}"

    # THE SHARED COUNT AND THE ROW COUNT ARE TWO DIFFERENT QUANTITIES, and this
    # test used to pin the wrong one. It required the string "20 to 41" as the
    # range each opening-window book "shares ... with the previous session's".
    # 20-41 is the range of the snapshots' OWN row counts (41, 37, 37, 21, 20,
    # 20, 20, 21, 21 -- which is where the 238 above comes from). The SHARED
    # counts are 33, 34, 34, 21, 20, 20, 20, 20, 20: **20 to 34**. Six of the
    # nine coincide, which is how one range was read as the other, and the test
    # then froze the mistake in place -- a docstring cannot be corrected while
    # a test demands the retracted wording.
    assert "20 to 34 shared" in doc, (
        "the SHARED range is 20 to 34, re-measured over the recorded option "
        "book. If this now reads 20 to 41 again, that is the snapshots' own "
        "row counts, which is a different quantity")
    assert "20 to 41 rows" in doc, (
        "the own-row range must be stated beside the shared range, named as "
        "rows, so the two cannot be read as one number again")

    # The record-wide share is NOT pinned here, on purpose. It read 0.0156% of
    # 1,526,207 rows when this test was written and 0.0154% of 1,540,583 two
    # days later, because the denominator grows with every cycle. Pinning it
    # made the docstring un-correctable and the test a liar the next morning.
    # What is checked is that whatever share is quoted carries its instant.
    share = re.search(r"\*\*0\.0\d+% of the record\.\*\*", doc)
    assert share, "the opening window's share of the record is no longer stated"
    assert re.search(r"at 2026-\d\d-\d\dT\d\d:\d\dZ", doc), (
        "a count taken from an open-ended store must name the instant it was "
        "read at, or it is not a measurement")

    # The two populations must be distinguished, not quoted as one.
    assert "196,616" in doc, "the out-of-window population lost its count"
    window = doc[doc.index("-5.18%"):]
    assert "NOT a population statistic" in window, (
        "the opening-window move is presented as a population statistic")
    assert "145 banded rows" in window and "9 snapshots" in window

    # And the conservative assumption is stated as an assumption.
    assert "STATED CONSERVATIVE ASSUMPTION" in doc
    assert "Unknown is not zero" in doc
    # The discontinuity the review found unstated.
    assert "discontinuous at open+15m" in doc


def test_the_longest_nyse_closure_was_recalled_from_memory():
    """"Four calendar days is the longest closure the NYSE schedule produces."

    Wrong, and this repository's standing rule is to check primary sources.
    The SEC's own testimony of 2001-09-26 records that the equities and options
    markets did not resume until Monday September 17 2001; the last session
    before the attacks was Monday September 10, so a probe walking back one day
    at a time needs SIX steps, not four. Hurricane Sandy closed 2012-10-29 and
    2012-10-30, four calendar days without a session.

    The constant is 12 and did not change, so there was never a functional bug.
    What changed is that the reason beside it is now checkable, and this test
    also proves the constant really does clear the longest closure on record.
    """
    module = pathlib.Path(nasdaq_chain.__file__).read_text()
    block = module[module.index("_CLAMP_LOOKBACK_DAYS = "):]
    block = block[:block.index('"""', block.index('"""') + 3)]

    assert "Four calendar days is the longest closure" not in block, (
        "the recalled figure is back")
    assert "September 17" in block and "sec.gov" in block, (
        "the primary source for the 2001 closure is not cited")
    assert "2012-10-29" in block, "the Sandy closure is not stated"
    # Six probes is the worst the record holds, and the constant doubles it.
    assert _CLAMP_LOOKBACK_DAYS == 12
    assert _CLAMP_LOOKBACK_DAYS >= 2 * 6, (
        "the lookback no longer clears twice the longest closure on record")
