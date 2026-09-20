"""The risk-free rate, measured rather than assumed."""
import datetime as dt
import os
import sys
import time

import httpx
import pytest
import respx
from freezegun import freeze_time

from tbot.data.nasdaq_chain import quotes_struck_at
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
    """The fallback is a documented constant, not a zero, and the caller can
    see it was not loaded.

    Not because a zero would "overprice every call" -- it does the opposite,
    see ``test_a_zero_rate_underprices_calls_it_does_not_overprice_them`` --
    but because a rate nobody measured must not be reported as one somebody
    did, and because zero is a materially different market from 3.81%.
    """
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


# --------------------------------------------------------------------------
# Wiring. Everything below is about the defect this module was: 124 lines, six
# passing tests, zero importers, and every option in the system priced at the
# 4.00% constant regardless.
# --------------------------------------------------------------------------

import inspect  # noqa: E402
import threading  # noqa: E402
from dataclasses import replace  # noqa: E402

from tbot.compute.repricer import build_surface, reprice  # noqa: E402
from tbot.data.rates import (  # noqa: E402
    MAX_CURVE_AGE_DAYS,
    auto_refresh_allowed,
    current_rate,
    describe_rates,
    get_rates,
    rate_basis,
    refresh_rates,
    set_rates,
)
from tests.conftest import SNAP_ASOF  # noqa: E402

CURVE_DATE = dt.date(2026, 9, 3)
CURVE_INSTANT = "2026-09-03T13:50:00Z"      # 09:50 ET, the fixture's own instant
ONE_MONTH = 0.0383   # Treasury 2026-09-03, checked against the published file


@pytest.fixture(autouse=True)
def _restore_the_process_rate_provider():
    """One bot, one curve -- and one suite is many bots in one process.

    The provider is process-global by design, exactly like the learned source
    weights ``conftest`` already resets, so a test that loads a curve would
    otherwise decide what every later test prices at.

    The wall clock is pinned to the fixture curve's own date for the same kind
    of reason. ``rate_for`` was a dict lookup and is now gated on how old the
    curve is, which quietly made five previously deterministic tests in this
    file depend on the day the suite runs: the CSV below is dated 2026-09-03,
    the staleness limit is seven days, and every assertion that the fixture
    rate comes back would have started failing on 2026-09-11 -- including
    three tests this change never touched. Fixture data is read at the fixture
    instant. ``tick=True`` so ``time.monotonic`` still advances and a joined
    thread cannot hang.
    """
    with freeze_time(CURVE_INSTANT, tick=True):
        before = get_rates()
        yield
        set_rates(before)


def _loaded(body=CSV) -> TreasuryRates:
    with respx.mock:
        respx.get(url__startswith="https://home.treasury.gov").mock(
            return_value=httpx.Response(200, text=body))
        t = TreasuryRates()
        assert t.refresh(year=2026)
    return t


def _quote(days: int):
    from tbot.data.chain import OptionQuote

    expiry = CURVE_DATE + dt.timedelta(days=days)
    return expiry, OptionQuote(
        occ_symbol="TSLA261016C00375000", root="TSLA", expiry=expiry, right="C",
        strike=375.0, bid=9.20, ask=9.60, bid_size=10, ask_size=10, last=9.40,
        volume=1000, open_interest=3000, iv=0.445, delta=0.5, gamma=0.01,
        theta=-0.6, vega=0.3)


def _flat_surface(expiry, right="C", iv=0.445):
    from tbot.compute.repricer import SurfacePoint, VolSurface

    return VolSurface([SurfacePoint(expiry=expiry, right=right,
                                    log_moneyness=m, iv=iv)
                       for m in (-0.2, 0.0, 0.2)], CURVE_DATE)


def test_the_curve_was_built_tested_and_never_called():
    """EC-RATES-WIRING. This repository's signature defect.

    ``rates.py`` had six passing tests and no importer, so every option priced
    at ``r=0.04`` anyway. A component that is built, tested and never called is
    not a feature: this asserts the *default* pricing path -- what ``app.py``
    actually calls, with no ``r`` argument -- moves when the curve moves.
    """
    expiry, q = _quote(43)
    kw = dict(surface=_flat_surface(expiry), live_spot=372.805, asof=CURVE_DATE,
              staleness_s=900.0,
              now=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC))

    set_rates(TreasuryRates())                      # nothing loaded
    at_default = reprice(q, **kw)
    set_rates(_loaded())
    wired = reprice(q, **kw)

    assert at_default.rate_used == DEFAULT_RATE
    assert wired.rate_used == pytest.approx(ONE_MONTH)
    assert wired.theo != at_default.theo, \
        "the wired rate never reached the price"
    assert wired.theo == pytest.approx(reprice(q, r=ONE_MONTH, **kw).theo)


def test_provenance_travels_with_the_repriced_quote():
    """A modelled price says which rate it used and where that rate came from."""
    expiry, q = _quote(20)
    kw = dict(surface=_flat_surface(expiry), live_spot=372.805, asof=CURVE_DATE,
              staleness_s=900.0,
              now=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC))

    set_rates(TreasuryRates())
    assert reprice(q, **kw).rate_source == "default"
    set_rates(_loaded())
    assert reprice(q, **kw).rate_source == "treasury"


def test_a_missing_curve_prices_at_the_stated_default_and_never_at_zero():
    """Unknown is not zero, and it is not an invented number either.

    The direction of a zero is measured in
    ``test_a_zero_rate_underprices_calls_it_does_not_overprice_them``; what
    matters here is that a missing curve produces the *stated* constant with a
    label saying so, never a silent substitute.
    """
    set_rates(TreasuryRates())
    basis = rate_basis(1 / 12)
    assert basis.rate == DEFAULT_RATE
    assert basis.source == "default"
    assert basis.as_of is None
    assert "4.00%" in basis.describe() and "default" in basis.describe()
    assert current_rate(1 / 12) == DEFAULT_RATE
    assert "default" in describe_rates()


def test_a_stale_curve_is_not_quoted_as_todays():
    """Stale data is always visibly stale.

    The Treasury publishes every business day and the longest closure in this
    calendar is a four-day weekend, so a curve older than a week means the
    fetch has been failing. Holding it while calling it measured is the "a 200
    response is not health" mistake with a cached body.
    """
    set_rates(_loaded())
    stale_at = dt.datetime.combine(
        CURVE_DATE + dt.timedelta(days=MAX_CURVE_AGE_DAYS + 1), dt.time(12),
        tzinfo=dt.UTC)
    basis = rate_basis(1 / 12, now=stale_at)
    assert basis.source == "default"
    assert basis.rate == DEFAULT_RATE
    assert "stale" in basis.reason
    fresh = rate_basis(1 / 12, now=dt.datetime.combine(
        CURVE_DATE + dt.timedelta(days=1), dt.time(12), tzinfo=dt.UTC))
    assert fresh.source == "treasury"
    assert fresh.rate == pytest.approx(ONE_MONTH)


def test_the_rate_is_matched_to_the_option_s_own_tenor_through_the_wiring():
    set_rates(_loaded())
    assert current_rate(1 / 12) == pytest.approx(0.0383)
    assert current_rate(1.0) == pytest.approx(0.0411)


@respx.mock
def test_the_trading_loop_never_waits_on_the_treasury():
    """EC-RATES-BLOCKING. Honour a slow host by not asking, never by waiting.

    A ``Crawl-delay`` honoured with ``time.sleep`` once stopped this loop for
    ten minutes across 8 of 22 live cycles. Pricing therefore reads whatever
    curve is already in memory, and the fetch happens on a background thread.
    """
    route = respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    set_rates(TreasuryRates())
    started: list[threading.Thread] = []

    def spawn(fn):
        t = threading.Thread(target=fn)
        started.append(t)
        t.start()
        t.join(10)

    assert current_rate(1 / 12) == DEFAULT_RATE       # priced with no request
    assert not route.called, "pricing reached the network"

    refresh_rates(now=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC),
                  spawn=spawn, force=True)
    assert started, "the refresh ran on the calling thread"
    assert route.called
    assert current_rate(1 / 12) == pytest.approx(ONE_MONTH)


@respx.mock
def test_the_curve_is_fetched_once_a_day_not_once_a_cycle():
    """The curve moves daily. A 60-second loop must not ask 390 times a session."""
    route = respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    set_rates(TreasuryRates())
    morning = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)       # 10:00 ET
    for i in range(20):
        refresh_rates(now=morning + dt.timedelta(seconds=60 * i), blocking=True,
                      force=True)
    assert route.call_count == 1, f"{route.call_count} requests in one session"

    # The Treasury publishes the day's own curve in the afternoon, so one more
    # attempt after the close is allowed, and the next day starts again.
    refresh_rates(now=dt.datetime(2026, 9, 3, 20, 30, tzinfo=dt.UTC),
                  blocking=True, force=True)
    assert route.call_count == 2
    refresh_rates(now=dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC),
                  blocking=True, force=True)
    assert route.call_count == 3


@respx.mock
def test_a_failed_fetch_does_not_stop_the_cycle_and_does_not_invent_a_rate():
    """A cycle never raises, and a missing rate is not a silently wrong one."""
    respx.get(url__startswith="https://home.treasury.gov").mock(
        side_effect=httpx.ConnectTimeout("treasury is down"))
    set_rates(TreasuryRates())
    assert refresh_rates(now=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC),
                         blocking=True, force=True) is False
    assert current_rate(1 / 12) == DEFAULT_RATE
    assert rate_basis(1 / 12).source == "default"


@respx.mock
def test_no_test_reaches_the_treasury_merely_by_pricing_something():
    """The suite's standing rule: no test calls a third party unless asked.

    The wiring works with no caller of its own, which is the whole point of it
    -- and which would otherwise mean every test that prices a contract calls
    the Treasury. The gate is checked in both directions: the implicit refresh
    behind ``rate_basis``, and the explicit one a cycle would make.
    """
    route = respx.get(url__startswith="https://home.treasury.gov").mock(
        return_value=httpx.Response(200, text=CSV))
    set_rates(TreasuryRates())
    assert not auto_refresh_allowed()
    current_rate(1 / 12)
    refresh_rates(now=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC),
                  blocking=True)                      # what app.py would call
    assert not route.called


def test_parity_no_longer_discounts_at_a_rate_measured_once_in_september():
    """``implied_spot`` carried ``r=0.0383`` as a literal: the same defect in
    miniature, a measurement frozen into a constant that cannot correct."""
    from tbot.compute.parity import implied_spot

    assert inspect.signature(implied_spot).parameters["r"].default is None


def test_gamma_profile_and_the_surface_price_at_the_wired_rate():
    from tbot.compute.gex import gamma_profile

    assert inspect.signature(gamma_profile).parameters["r"].default is None
    assert inspect.signature(build_surface).parameters["r"].default is None
    assert inspect.signature(reprice).parameters["r"].default is None


def test_mismatching_the_solving_rate_and_the_pricing_rate_is_the_material_error(
        snapshot):
    """EC-RATES-MISMATCH, and the measurement that says whether this matters.

    Measured on the 2026-09-03 Cboe capture, contracts inside the traded delta
    band (0.30-0.65) at 45 days or less, repriced at a spot moved by the
    documented one-sigma 15-minute move of $2.05:

    * implied volatility solved at ``r`` and priced at the same ``r``: median
      **$0.0016 per contract** between 4.00% and the 3.83% curve, maximum
      $0.0078, and not one accept/refuse decision or limit tick moved.
    * solved at one rate and priced at another: median **$1.36** per contract,
      $2.73 at 22-45 days, up to $5.93.

    So the level of the rate is immaterial and the *mismatch* is not. This pins
    the pair: whatever the wiring does, it must use one rate for both.
    """
    near = [q for q in snapshot.quotes
            if 0 < (q.expiry - SNAP_ASOF).days <= 45 and q.mid is not None
            and abs(q.strike / snapshot.spot - 1.0) < 0.08]
    snap = replace(snapshot, quotes=near)
    now = snapshot.ingest_ts
    spot = snapshot.spot + 2.05
    kw = dict(live_spot=spot, asof=SNAP_ASOF, staleness_s=900.0, now=now)

    flat = build_surface(snap, SNAP_ASOF, recompute=True, r=DEFAULT_RATE)
    curve = build_surface(snap, SNAP_ASOF, recompute=True, r=ONE_MONTH)

    same, cross = [], []
    for q in near:
        a = reprice(q, surface=flat, r=DEFAULT_RATE, **kw)
        b = reprice(q, surface=curve, r=ONE_MONTH, **kw)
        c = reprice(q, surface=flat, r=ONE_MONTH, **kw)      # the mismatch
        if a is None or b is None or c is None:
            continue
        if not 0.30 <= abs(a.delta) <= 0.65:
            continue
        same.append(abs(a.theo - b.theo) * 100)
        cross.append(abs(a.theo - c.theo) * 100)
    assert len(same) > 50, "the band emptied; the measurement no longer applies"
    same.sort()
    cross.sort()
    assert same[len(same) // 2] < 0.01, (
        f"one rate for both should cost under a cent a contract, got "
        f"${same[len(same) // 2]:.4f}")
    assert cross[len(cross) // 2] > 0.50, (
        "the solve/price mismatch stopped costing anything; re-measure before "
        "relaxing this")


# --------------------------------------------------------------------------
# Everything below closes a hole an adversarial review opened in the section
# above. Each one is named after the mistake it caught.
# --------------------------------------------------------------------------


def test_the_staleness_gate_made_this_file_depend_on_the_day_it_runs():
    """EC-RATES-CLOCK. The gate turned fixture reads into clock reads.

    ``rate_for`` was a dict lookup; routing it through ``basis_for`` put a
    wall-clock staleness check underneath every assertion in this file that the
    2026-09-03 fixture rate comes back. Five of them -- three in tests this
    change never touched -- passed only because the suite happened to be run
    seven days after the fixture date, and would have gone red on the eighth.

    The repair is the pin in ``_restore_the_process_rate_provider``. This
    asserts the pin is there: without it the suite's colour depends on the
    calendar, which is not a property a test suite is allowed to have.
    """
    assert dt.datetime.now(dt.UTC).date() == CURVE_DATE, (
        "the module clock is not pinned to the fixture curve's own date; every "
        "rate assertion in this file is now a function of today's date")
    assert _loaded().rate_for(1 / 12) == pytest.approx(ONE_MONTH)


def test_a_curve_published_after_the_instant_being_priced_is_never_used():
    """EC-RATES-FUTURE. Point-in-time gating, which nothing was testing.

    A backtest may only read what had already resolved, and the rate is not
    exempt: handing today's curve to last month's session leaks the future into
    a result, however small the number. The gate existed and the whole
    refusal could be deleted without a single test noticing, which is the same
    class of defect as a component that is built, tested and never called.
    """
    set_rates(_loaded())                       # a 2026-09-03 curve
    before = dt.datetime(2026, 8, 1, 13, 50, tzinfo=dt.UTC)
    basis = rate_basis(1 / 12, now=before)
    assert basis.source == "default", "a future curve reached a past instant"
    assert basis.rate == DEFAULT_RATE
    assert basis.age_days is not None and basis.age_days < 0
    assert "postdates" in basis.reason

    # And it reaches the price, not just the label.
    expiry, q = _quote(43)
    kw = dict(surface=_flat_surface(expiry), live_spot=372.805,
              asof=dt.date(2026, 8, 1), staleness_s=900.0, now=before)
    rp = reprice(q, **kw)
    assert rp.rate_source == "default"
    assert rp.rate_used == DEFAULT_RATE
    assert rp.theo == pytest.approx(reprice(q, r=DEFAULT_RATE, **kw).theo)


def test_a_curve_that_carries_no_date_is_not_reported_as_measured():
    """EC-RATES-UNDATED. Unknown vintage was read as fresh.

    ``refresh`` leaves ``as_of`` unset when the ``Date`` column is missing or
    unparseable -- exactly the failure mode where the Treasury has changed its
    file format. The undated curve then skipped both age gates and came back
    labelled ``treasury``: a rate of unknown vintage reported as a measurement,
    and a thirty-six-year point-in-time leak sailing through with it.
    """
    undated = _loaded('Dt,"1 Mo","1 Yr"\n09/03/2026,3.83,4.11\n')
    assert undated.loaded and undated.as_of is None
    basis = undated.basis_for(1 / 12, now=dt.datetime(1990, 1, 1, tzinfo=dt.UTC))
    assert basis.source == "default", "an undated curve was called measured"
    assert basis.rate == DEFAULT_RATE
    assert "no date" in basis.reason
    assert "default" in basis.describe()
    assert "unusable" in undated.describe()


def test_a_refusal_to_spawn_does_not_latch_the_refresh_off_for_the_process():
    """EC-RATES-LATCH. The claim was taken before the thread was started.

    ``_inflight`` is set inside ``_claim_attempt`` and cleared only in the
    refresh's own ``finally``, so a spawn that never ran left it set forever:
    every later refresh was refused, the curve stayed on the 4.00% default for
    the life of the process, and nothing raised anywhere a cycle would notice
    -- the curve is not in ``/api/health`` either. The exception also escaped
    into ``rate_basis``, which runs inside ``reprice``, so a failed spawn
    raised out of a pricing call. A cycle never raises.
    """
    t = TreasuryRates()
    at = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)

    def refuses(fn):
        raise RuntimeError("can't start new thread")

    t.ensure_fresh(now=at, spawn=refuses)      # must not raise
    assert t._inflight is False, "the in-flight claim latched on"

    later: list = []
    assert t.ensure_fresh(now=at + dt.timedelta(days=1),
                          spawn=later.append) is False
    assert later, "the refresh was refused for the life of the process"

    set_rates(t)
    assert rate_basis(1 / 12).rate == DEFAULT_RATE   # pricing still works


def test_a_zero_rate_underprices_calls_it_does_not_overprice_them():
    """EC-RATES-DIRECTION. The justification was recorded backwards.

    Two docstrings said a zero rate "would overprice every call", which is the
    wrong way round: a higher rate raises a call's fair value. Measured here on
    the book this bot trades. The direction matters because the bot buys, and
    because it means the 4.00% fallback is the *optimistic* side of the
    measured 3.81% curve for a call buyer, not the safe one -- by 3.9 cents a
    contract, which is why the constant is tolerable at all.
    """
    from tbot.compute.greeks import bs_price

    s, k, t, sigma = 372.8, 375.0, 43 / 365, 0.445
    zero_c, zero_p = bs_price(s, k, t, sigma, "C", 0.0), bs_price(s, k, t, sigma, "P", 0.0)
    curve_c = bs_price(s, k, t, sigma, "C", 0.0381)
    default_c = bs_price(s, k, t, sigma, "C", DEFAULT_RATE)

    assert zero_c < curve_c < default_c, "a higher rate raises a call"
    assert zero_p > bs_price(s, k, t, sigma, "P", DEFAULT_RATE), \
        "a higher rate lowers a put"
    assert (curve_c - zero_c) * 100 == pytest.approx(77.3, abs=1.0)
    assert (default_c - curve_c) * 100 == pytest.approx(3.9, abs=0.5)


def test_pure_pricing_arithmetic_does_not_import_the_network():
    """EC-RATES-LAYERING. The constant pointed the wrong way.

    ``greeks`` is arithmetic that cannot fail; importing the default rate from
    ``data.rates`` made it pull in httpx, pandas and the exchange calendar for
    one float, and pointed the leaf at the module that talks to the internet.
    The constant lives in the leaf and ``rates`` re-exports it.
    """
    import subprocess

    import tbot.compute.greeks as greeks

    # Executed from its own file in a bare interpreter, so what it drags in is
    # exactly what the module itself imports -- not what the rest of the suite
    # has already loaded into `sys.modules`.
    out = subprocess.run(
        [sys.executable, "-c",
         "import importlib.util as u, sys;"
         "s = u.spec_from_file_location('leaf', sys.argv[1]);"
         "m = u.module_from_spec(s); s.loader.exec_module(m);"
         "print(m.DEFAULT_RATE);"
         "print([x for x in ('httpx', 'pandas', 'pandas_market_calendars',"
         " 'tbot.data.rates') if x in sys.modules])",
         greeks.__file__],
        capture_output=True, text=True, check=True)
    rate, leaked = out.stdout.split("\n")[:2]
    assert float(rate) == DEFAULT_RATE
    assert leaked == "[]", f"pure pricing arithmetic dragged in {leaked}"


# --------------------------------------------------------------------------
# The solve/price pair, on the source the bot is actually using. `cboe_delayed`
# was dead and `nasdaq_chain` healthy in `/api/health` on 2026-09-10, and
# `nasdaq_chain` is the one source that solves its own implied volatilities.
# --------------------------------------------------------------------------

NASDAQ_INGEST = dt.datetime(2026, 9, 9, 4, 31, tzinfo=dt.UTC)
NASDAQ_ASOF = dt.date(2026, 9, 9)
NASDAQ_SPOT = 368.23
NASDAQ_EXPIRY = dt.date(2026, 10, 16)


def _nasdaq_payload():
    """One strike row, from the 2026-09-09 capture, rolled to a 37-day expiry."""
    row = {
        "expirygroup": "", "expiryDate": "Oct 16",
        "c_Last": "9.70", "c_Change": "4.63", "c_Bid": "9.60", "c_Ask": "9.80",
        "c_Volume": "19315", "c_Openinterest": "10604", "c_colour": False,
        "strike": "370.00",
        "p_Last": "11.15", "p_Change": "-9.55", "p_Bid": "11.05",
        "p_Ask": "11.15", "p_Volume": "2390", "p_Openinterest": "4482",
        "p_colour": True,
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--261016c00370000"),
    }
    return {"data": {"totalRecord": 1,
                     "lastTrade": "LAST TRADE: $368.16 (AS OF SEP 8, 2026)",
                     "table": {"rows": [row]}}}


def _nasdaq_snapshot():
    from tbot.data.nasdaq_chain import parse_nasdaq

    return parse_nasdaq(_nasdaq_payload(), symbol="TSLA",
                        ingest_ts=NASDAQ_INGEST, spot=NASDAQ_SPOT,
                        asof=NASDAQ_ASOF)


def _curve(one_month: str) -> TreasuryRates:
    return _loaded(f'Date,"1 Mo","1 Yr"\n09/08/2026,{one_month},4.11\n')


def test_the_nasdaq_book_was_solved_at_four_percent_and_priced_at_the_curve():
    """EC-RATES-SOLVE-PRICE. Wiring the repricer alone made the live path worse.

    Nasdaq publishes no implied volatility, so ``nasdaq_chain`` solves one from
    the quoted mid and derives every greek from it -- at a hard-coded 4.00%.
    Wiring only the *pricing* side to the measured curve therefore did not
    correct a rate, it created a disagreement: solved at 4.00%, priced at
    3.81%. Measured on the 2026-09-03 Cboe capture rebuilt exactly the way
    ``_build`` builds a book, inside the traded delta band at 45 days or less
    (n=164), that mismatch moves the theoretical value a median of **$1.50 per
    contract** and stops it reproducing the market's own mid at all -- $1.52
    away from the mid, against $0.05 when the two rates agree. The level of the
    rate, once the two agree, is worth $0.0001 a contract.

    So: solved at the curve, and priced back at the same number.
    """
    set_rates(_curve("3.81"))
    snap = _nasdaq_snapshot()
    assert snap.solved_rates == {NASDAQ_EXPIRY: pytest.approx(0.0381)}
    assert snap.solved_rate_source == "treasury"

    call = next(q for q in snap.quotes if q.right == "C")
    surface = build_surface(snap, NASDAQ_ASOF)
    # Repriced at the instant the parser SOLVED at, not at the instant the file
    # arrived. This test is about the RATE, and holding the tenor fixed is what
    # keeps it about the rate: `NASDAQ_INGEST` is 00:31 Eastern, so the book it
    # describes was struck at the previous session's close and the parser now
    # prices it there (`nasdaq_chain.quotes_struck_at`). Repricing 8.5 hours
    # later than the solve moves the theoretical value by 5.4 cents of ordinary
    # overnight decay, which has nothing to do with 4.00% against 3.81%.
    struck = quotes_struck_at(NASDAQ_INGEST)
    rp = reprice(call, surface=surface, live_spot=NASDAQ_SPOT,
                 asof=NASDAQ_ASOF, staleness_s=900.0, now=struck)

    assert rp.rate_used == pytest.approx(0.0381)
    assert rp.rate_source == "treasury"
    # Solve and price on one rate: the model reproduces the book's own mid.
    assert rp.theo == pytest.approx(call.mid, abs=1e-4)

    # And what it cost when they disagreed, on this contract.
    mismatched = reprice(call, surface=surface, live_spot=NASDAQ_SPOT,
                         asof=NASDAQ_ASOF, staleness_s=900.0,
                         now=struck, r=DEFAULT_RATE)
    assert abs(mismatched.theo - call.mid) * 100 == pytest.approx(3.5, abs=0.5)


def test_a_curve_that_moves_between_the_solve_and_the_price_moves_no_price():
    """EC-RATES-RACE. Reading the live curve twice is not the same as once.

    The curve is refreshed on a background thread and it does move: once when
    it first loads over the documented default, and again after the Treasury
    publishes. A book solved before that flip and priced after it is the same
    solve/price mismatch as a hard-coded rate, arriving as a race instead of a
    constant. The snapshot therefore carries the rate it was solved at, and the
    repricer prices back at that number rather than asking the curve again.

    The 8% curve below is not realistic; it is chosen so the assertion cannot
    pass by accident. The realistic version of this is the 19 basis points
    between the 4.00% default and the measured 3.81%.
    """
    set_rates(_curve("3.81"))
    snap = _nasdaq_snapshot()
    call = next(q for q in snap.quotes if q.right == "C")
    surface = build_surface(snap, NASDAQ_ASOF)
    kw = dict(surface=surface, live_spot=NASDAQ_SPOT, asof=NASDAQ_ASOF,
              staleness_s=900.0, now=NASDAQ_INGEST)
    before = reprice(call, **kw)

    set_rates(_curve("8.00"))                  # the refresh thread lands
    after = reprice(call, **kw)

    assert after.rate_used == pytest.approx(0.0381), \
        "the price followed the curve away from the volatility it was solved at"
    assert after.theo == pytest.approx(before.theo)
    # Non-vacuous: had it followed the new curve, this is what it would cost.
    would_have = reprice(call, r=0.08, **kw)
    assert abs(would_have.theo - before.theo) * 100 > 50


def test_the_nasdaq_greeks_are_no_longer_solved_at_a_hard_coded_four_percent():
    """EC-RATES-NASDAQ. The parser was not in the first pass and is the live path.

    Every implied volatility, delta, gamma and theta on the source the bot is
    using came out of a literal ``0.04``. This is the same defect the module
    docstring describes, one layer further out.
    """
    from tbot.data.nasdaq_chain import parse_nasdaq

    assert inspect.signature(parse_nasdaq).parameters["r"].default is None

    set_rates(_curve("3.81"))
    on_curve = next(q for q in _nasdaq_snapshot().quotes if q.right == "C")
    set_rates(TreasuryRates())                 # nothing loaded: the default
    on_default = next(q for q in _nasdaq_snapshot().quotes if q.right == "C")

    assert on_curve.iv != on_default.iv, "the curve never reached the solve"
    assert on_default.iv == pytest.approx(
        _solved_at(DEFAULT_RATE), rel=1e-9), "the fallback is the stated default"


def _solved_at(r: float) -> float:
    from tbot.compute.greeks import implied_vol
    from tbot.compute.timeto import years_to_expiry

    # At the instant the quotes were struck, which is what the parser solves
    # at. `NASDAQ_INGEST` is 00:31 Eastern -- outside any session -- so that is
    # the previous session's 16:00 close, not 900 seconds before midnight.
    t = years_to_expiry(quotes_struck_at(NASDAQ_INGEST), NASDAQ_EXPIRY)
    return implied_vol(9.70, NASDAQ_SPOT, 370.0, t, "C", r)


def test_a_vendor_solved_book_records_no_rate_rather_than_inventing_one(snapshot):
    """Unknown is not zero, and it is not 4.00% either.

    Cboe and Yahoo ship their own implied volatilities, solved at a rate
    neither publishes. There is no solve rate for the repricer to match, so
    nothing is recorded and pricing falls back to the measured curve, labelled
    as such. Writing a rate onto those snapshots would be inventing data.
    """
    assert snapshot.solved_rates == {}
    assert snapshot.solved_rate_source is None

    set_rates(_loaded())
    surface = build_surface(snapshot, SNAP_ASOF)
    assert surface.solved_rates == {}
    q = next(q for q in snapshot.quotes
             if q.iv > 0 and q.mid is not None and q.is_standard)
    rp = reprice(q, surface=surface, live_spot=snapshot.spot, asof=SNAP_ASOF,
                 staleness_s=900.0, now=snapshot.ingest_ts)
    assert rp.rate_source == "treasury"
    assert rp.rate_used == pytest.approx(ONE_MONTH)


def test_the_gamma_profile_also_prices_at_the_rate_the_book_was_solved_at():
    """The same solve/price pair, one module over.

    ``gamma_profile`` recomputes gamma from each row's implied volatility
    rather than reading the vendor's, which puts it in exactly the repricer's
    position: the volatility was solved at some rate, and recomputing at a
    different one is a mismatch rather than a correction. It reads the
    snapshot's own rate for the same reason, and the flip is worth 4.7 cents
    across the whole 19 basis points anyway -- this is about the rule, not the
    number.
    """
    from tbot.compute.gex import gamma_profile

    set_rates(_curve("3.81"))
    snap = _nasdaq_snapshot()
    before = gamma_profile(snap, NASDAQ_ASOF, now=NASDAQ_INGEST)

    set_rates(_curve("8.00"))                  # the refresh thread lands
    after = gamma_profile(snap, NASDAQ_ASOF, now=NASDAQ_INGEST)
    assert [g for _, g in after] == pytest.approx([g for _, g in before])

    moved = gamma_profile(snap, NASDAQ_ASOF, now=NASDAQ_INGEST, r=0.08)
    assert [g for _, g in moved] != pytest.approx([g for _, g in before]), \
        "an 8% rate changed no gamma at all; the assertion above proves nothing"


def test_a_book_that_straddles_the_moment_the_curve_loads_says_so():
    """Never mix sources inside one snapshot -- the rate is one of the sources.

    A book resolves its rate expiry by expiry and the curve is published from a
    background thread, so a snapshot can straddle the load: first expiry on the
    documented default, second on the measured curve. The window is
    microseconds and the difference is 19 basis points, so this is not a money
    problem; calling the result "measured" when half of it was not is the
    problem. It is labelled rather than picked.
    """
    from tbot.data.rates import merge_source

    assert merge_source(None, "treasury") == "treasury"
    assert merge_source("treasury", "treasury") == "treasury"
    assert merge_source("treasury", "default") == "mixed"
    assert merge_source("default", "treasury") == "mixed"
    assert merge_source("mixed", "treasury") == "mixed"


def test_a_straddling_book_reaches_the_repriced_quote_as_mixed(monkeypatch,
                                                               snapshot):
    """And the label survives all the way out to the priced quote."""
    from dataclasses import replace as _replace

    import tbot.compute.repricer as rp_mod
    from tbot.data.rates import RateBasis

    near = [q for q in snapshot.quotes
            if 0 < (q.expiry - SNAP_ASOF).days <= 21 and q.mid is not None
            and abs(q.strike / snapshot.spot - 1.0) < 0.03]
    snap = _replace(snapshot, quotes=near)
    assert len({q.expiry for q in near}) > 1, "need two expiries to straddle one"

    seen: list[int] = []

    def flips(years, *, now=None):
        seen.append(1)
        return (RateBasis(DEFAULT_RATE, "default", None, years, None, "loading")
                if len(seen) == 1
                else RateBasis(ONE_MONTH, "treasury", CURVE_DATE, years, 0))

    monkeypatch.setattr(rp_mod, "rate_basis", flips)
    surface = build_surface(snap, SNAP_ASOF, recompute=True)
    assert surface.solved_rate_source == "mixed"

    q = next(q for q in near if q.is_standard and q.iv > 0)
    priced = reprice(q, surface=surface, live_spot=snapshot.spot,
                     asof=SNAP_ASOF, staleness_s=900.0, now=snapshot.ingest_ts)
    assert priced.rate_source == "mixed", \
        "a half-measured book was reported as measured"
