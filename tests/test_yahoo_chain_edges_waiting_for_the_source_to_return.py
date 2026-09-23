"""Four defects in ``yahoo_chain`` that were waiting for the source to return.

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail.

Yahoo is switched off today -- its robots.txt is a blanket disallow and the
store holds zero yahoo rows -- so none of these is a live corruption. They are
what the first cycle after an operator re-enabled it would have produced:

* ``_theta`` returned the negative of the whole option price, intrinsic value
  included, for any contract inside one day of expiry: -30.02 on an in-the-money
  0DTE call whose one-day decay is a few cents, and the opposite of the
  convention ``nasdaq_chain`` writes into the same column.
* ``fetch`` assumed Yahoo's undated response was the front expiry and skipped
  ``upcoming[0]`` without checking. When it was not, the front expiry was never
  requested and the one Yahoo did serve was requested again, so its contracts
  appeared twice -- the distortion to gamma and flow aggregates the method's own
  docstring names as the reason it refuses partial snapshots.
* ``fetch`` took the nearest five expiries. TSLA lists weeklies, so five reach
  about 30 days, and the 36-45 day contracts the proposer is allowed to trade
  (``config["max_dte"]`` = 45) were never fetched.
* ``build_quote`` did ``float(row.get("strike") or 0.0)`` with no guard, so one
  unparseable strike raised out of ``parse_yahoo_expiry`` and lost the whole
  chain, and an infinite implied volatility produced NaN greeks flagged known.
"""

from __future__ import annotations

import datetime as dt
import math

from tbot.compute.greeks import bs_price
from tbot.data.yahoo_chain import YahooChainClient, _theta, build_quote, parse_yahoo_expiry

ASOF = dt.date(2026, 9, 23)
INGEST = dt.datetime(2026, 9, 23, 15, 0, tzinfo=dt.UTC)
SPOT = 400.0
DAY = 1.0 / 365.0


def _epoch(d: dt.date) -> int:
    return int(dt.datetime.combine(d, dt.time(), tzinfo=dt.UTC).timestamp())


def _row(expiry: dt.date, right: str = "C", strike: float = 400.0, **kw) -> dict:
    # The symbol is built from a sane strike even when the row's own strike is
    # the malformed value under test.
    occ = f"TSLA{expiry:%y%m%d}{right}{400000:08d}"
    base = {"contractSymbol": occ, "strike": strike, "expiration": _epoch(expiry),
            "bid": 9.6, "ask": 9.8, "lastPrice": 9.7, "volume": 100,
            "openInterest": 1000, "impliedVolatility": 0.5}
    base.update(kw)
    return base


def _payload(expiries: list[dt.date], served: dt.date) -> dict:
    return {"optionChain": {"result": [{
        "quote": {"regularMarketPrice": SPOT},
        "expirationDates": [_epoch(e) for e in expiries],
        "options": [{"expirationDate": _epoch(served),
                     "calls": [_row(served, "C")], "puts": [_row(served, "P")]}]}]}}


class _FakeYahoo(YahooChainClient):
    """Serves one payload per requested expiry; ``None`` is Yahoo's default."""

    def __init__(self, expiries: list[dt.date], default: dt.date,
                 fail: set[dt.date] | None = None):
        super().__init__()
        self.expiries, self.default, self.fail = expiries, default, fail or set()
        self.requested: list[dt.date | None] = []

    def _get(self, symbol, epoch):
        served = (self.default if epoch is None
                  else dt.datetime.fromtimestamp(epoch, dt.UTC).date())
        self.requested.append(None if epoch is None else served)
        if served in self.fail:
            return None
        return _payload(self.expiries, served)


def _fetch(expiries, default, **kw):
    client = _FakeYahoo(expiries, default, **kw)
    try:
        return client.fetch("TSLA", asof=ASOF, now=INGEST), client.requested
    finally:
        client.close()


WEEKLIES = [dt.date(2026, 9, 25) + dt.timedelta(weeks=i) for i in range(10)]


# ------------------------------------------------------------------- theta
def test_a_zero_dte_yahoo_theta_was_the_whole_option_price():
    """-30.02 for an in-the-money call worth 30.02, of which 30 is intrinsic.

    One day of decay cannot exceed the time value the option has left, and it
    must be the same finite difference ``nasdaq_chain`` writes to the column.
    """
    s, k, t, sigma, r = 400.0, 370.0, 0.5 / 365.0, 0.5, 0.04
    price = bs_price(s, k, t, sigma, "C", r)
    time_value = price - max(s - k, 0.0)
    theta = _theta(s, k, t, sigma, "C", r)
    assert theta <= 0.0
    assert abs(theta) <= time_value + 1e-9, (
        f"theta {theta:.4f} on an option with {time_value:.4f} of time value: "
        "the intrinsic value was charged as one day's decay")
    nasdaq_convention = (bs_price(s, k, max(t - DAY, 1e-6), sigma, "C", r) - price)
    assert theta == nasdaq_convention


def test_theta_beyond_one_day_is_unchanged_by_the_zero_dte_fix():
    """The other direction: a normal tenor keeps the one-day difference exactly."""
    s, k, t, sigma, r = 400.0, 370.0, 10.0 / 365.0, 0.5, 0.04
    assert _theta(s, k, t, sigma, "P", r) == (
        bs_price(s, k, t - DAY, sigma, "P", r) - bs_price(s, k, t, sigma, "P", r))


# ----------------------------------------------------------- front expiry
def test_the_front_expiry_was_skipped_when_yahoos_default_was_not_it():
    snap, requested = _fetch(WEEKLIES, default=WEEKLIES[1])
    assert snap is not None
    assert WEEKLIES[0] in {q.expiry for q in snap.quotes}, (
        "the front expiry was never requested because upcoming[0] was assumed "
        "to be whatever Yahoo served undated")
    assert WEEKLIES[0] in requested


def test_an_expiry_yahoo_served_undated_was_fetched_again_and_duplicated():
    snap, requested = _fetch(WEEKLIES, default=WEEKLIES[1])
    assert snap is not None
    symbols = [q.occ_symbol for q in snap.quotes]
    assert len(symbols) == len(set(symbols)), (
        f"duplicated contracts: {sorted(s for s in symbols if symbols.count(s) > 1)}")
    assert requested.count(WEEKLIES[1]) == 0, "an expiry already served was asked for again"


def test_when_yahoos_default_is_the_front_no_extra_request_is_made():
    """The normal case must not cost Yahoo, which throttles hard, one more call."""
    snap, requested = _fetch(WEEKLIES, default=WEEKLIES[0])
    assert snap is not None
    assert requested[0] is None
    assert WEEKLIES[0] not in requested[1:]
    assert len(requested) == len(set(requested))


def test_a_front_expiry_that_failed_to_fetch_returns_no_snapshot():
    """The docstring's own rule: a chain missing its front expiry is not returned."""
    snap, _ = _fetch(WEEKLIES, default=WEEKLIES[1], fail={WEEKLIES[0]})
    assert snap is None


def test_a_later_expiry_that_failed_to_fetch_still_returns_the_rest():
    """The other direction: a missing later expiry degrades resolution only."""
    snap, _ = _fetch(WEEKLIES, default=WEEKLIES[0], fail={WEEKLIES[2]})
    assert snap is not None
    got = {q.expiry for q in snap.quotes}
    assert WEEKLIES[0] in got and WEEKLIES[1] in got and WEEKLIES[2] not in got


# ------------------------------------------------------------- DTE window
def test_weekly_expiries_past_the_fifth_were_never_fetched_inside_the_45_day_window():
    snap, requested = _fetch(WEEKLIES, default=WEEKLIES[0])
    assert snap is not None
    inside = {e for e in WEEKLIES if (e - ASOF).days <= 45}
    assert len(inside) > 5, "the fixture must list more than five tradeable weeklies"
    missing = inside - {q.expiry for q in snap.quotes}
    assert not missing, (
        f"tradeable expiries never fetched: {sorted(str(m) for m in missing)}")
    beyond = [e for e in requested if e is not None and (e - ASOF).days > 45]
    assert not beyond, "expiries past the trading window cost Yahoo requests"


# ------------------------------------------------------------ bad numbers
def test_one_unparseable_yahoo_strike_lost_the_whole_chain():
    expiry = WEEKLIES[0]
    payload = {"optionChain": {"result": [{
        "quote": {"regularMarketPrice": SPOT},
        "expirationDates": ["abc", _epoch(expiry), float("inf")],
        "options": [{"calls": [_row(expiry, strike=400.0),
                               _row(expiry, strike="abc"),
                               _row(expiry, strike=float("nan")),
                               _row(expiry, strike=float("inf"))],
                     "puts": [_row(expiry, "P", strike=400.0)]}]}]}}
    quotes, spot, expiries = parse_yahoo_expiry(payload, asof=ASOF, ingest_ts=INGEST)
    assert spot == SPOT
    assert expiries == [_epoch(expiry)]
    assert sorted(q.right for q in quotes) == ["C", "P"]
    assert all(q.strike == 400.0 for q in quotes)


def test_an_infinite_yahoo_iv_produced_nan_greeks_flagged_known():
    for bad in (float("inf"), float("nan"), "abc"):
        q = build_quote(_row(WEEKLIES[0], impliedVolatility=bad), spot=SPOT,
                        asof=ASOF, right="C", now=INGEST)
        assert q is not None, f"a bad iv {bad!r} dropped a quotable row"
        assert not q.iv_known and not q.vega_known, f"iv {bad!r} flagged known"
        for name in ("iv", "delta", "gamma", "theta", "vega"):
            assert math.isfinite(getattr(q, name)), f"{name} is {getattr(q, name)}"


def test_a_published_finite_iv_is_still_known_after_the_guard():
    """The other direction: the guard must not unflag a real implied volatility."""
    q = build_quote(_row(WEEKLIES[0]), spot=SPOT, asof=ASOF, right="C", now=INGEST)
    assert q is not None and q.iv == 0.5 and q.iv_known and q.vega_known
    assert q.delta > 0 and q.gamma > 0 and q.theta < 0 and q.vega > 0


def test_a_nan_yahoo_spot_passed_the_positive_spot_check():
    """``NaN <= 0`` is False, so a NaN spot reached a snapshot and every greek."""
    payload = _payload([WEEKLIES[0]], WEEKLIES[0])
    payload["optionChain"]["result"][0]["quote"]["regularMarketPrice"] = float("nan")
    _, spot, _ = parse_yahoo_expiry(payload, asof=ASOF, ingest_ts=INGEST)
    assert spot == 0.0, f"spot {spot} would pass fetch's `spot <= 0` refusal"
