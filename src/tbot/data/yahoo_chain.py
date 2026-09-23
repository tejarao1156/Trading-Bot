"""Option chain from Yahoo Finance. No API key required.

This exists so the whole system can run **fully virtually**, with no broker
account and no credentials at all. Execution is simulated, and now the data is
available too.

Yahoo returns bid, ask, implied volatility, open interest and volume, but **no
greeks**. Those are computed here with Black-Scholes from the quoted implied
volatility. That is an improvement rather than a compromise: a vendor's greeks
carry whatever rate, dividend and day-count conventions it happened to use,
whereas computing them keeps one convention across every source.

Two limits to respect:

* **One request per expiry.** Fetching all nineteen would be nineteen calls, so
  only the expiries inside the trading window are asked for. The bot trades up
  to ``max_dte`` = 45 days out, and the window is measured in days rather than
  counted in expiries: TSLA lists weeklies, and the nearest five reached only
  about 30 days, so the 36-45 day contracts the proposer may trade were never
  fetched.
* **Yahoo throttles hard.** A handful of rapid calls returns 429. The fetcher's
  per-host rate limit and circuit breaker apply, and the terms are personal use,
  which this is.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import math

import httpx

from tbot.compute.greeks import bs_delta, bs_gamma, bs_price, bs_vega_per_point
from tbot.compute.timeto import market_date, years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.rates import current_rate

__all__ = ["ASSUMED_DELAY_S", "YahooChainClient", "build_quote", "parse_yahoo_expiry"]

_CRUMB_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"
_COOKIE_URL = "https://fc.yahoo.com"
_CHAIN_URL = "https://query1.finance.yahoo.com/v7/finance/options/{symbol}"

# Free web option quotes are conventionally 15 minutes behind the market. Yahoo
# does not say, so this is assumed rather than measured, and is labelled as such
# everywhere it is used.
ASSUMED_DELAY_S = 900.0


def _published(row: dict, key: str) -> float | None:
    """One of Yahoo's optional numbers, or ``None`` when it did not publish it.

    ``None`` for an absent key, an explicit null, or anything unparseable --
    never a zero standing in for a figure nobody gave. The caller substitutes
    the conservative zero and sets the ``_known`` flag beside it, which is what
    keeps an unpublished figure from reading, on disk a year later, as a
    measured one.
    """
    return _finite(row.get(key))


def _finite(value: object) -> float | None:
    """``value`` as a finite float, or ``None`` when it is absent or is not one.

    JSON's ``Infinity`` and ``NaN`` parse to floats, and a non-finite figure is
    not one anybody published: an infinite implied volatility became NaN
    greeks flagged known.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _theta(s: float, k: float, t: float, sigma: float, right: str, r: float) -> float:
    """Daily theta by finite difference. Simple, and consistent across sources.

    Inside one day of expiry the step stops at the expiration moment, exactly
    as ``nasdaq_chain`` does. It used to return ``-bs_price``, the whole option
    INCLUDING its intrinsic value: -30.02 on an in-the-money 0DTE call whose
    remaining time value was 0.02, in the same column the Nasdaq path fills
    with the finite difference.
    """
    t2 = max(t - 1.0 / 365.0, 1e-6)
    return bs_price(s, k, t2, sigma, right, r) - bs_price(s, k, t, sigma, right, r)


def build_quote(
    row: dict, *, spot: float, asof: dt.date, right: str, r: float | None = None,
    now: dt.datetime | None = None
) -> OptionQuote | None:
    """Turn one Yahoo row into a quote with computed greeks.

    ``r`` of ``None`` discounts at the measured Treasury curve for this
    contract's own tenor, or at the documented 4.00% default when no curve is
    loaded. It was a hard-coded ``0.04``.

    Unlike the Nasdaq path this does **not** record the rate on the snapshot,
    and the difference is the point: the implied volatility here is Yahoo's
    own, solved by Yahoo at a rate it does not publish, and only the greeks
    below are ours. There is no solve rate for the repricer to match, so
    claiming one would be inventing it. Unknown stays unknown.
    """
    symbol = row.get("contractSymbol")
    if not symbol:
        return None
    # Every number is read through the finite-checked `_published`. A bare
    # `float()` here raised on one unparseable strike, and `parse_yahoo_expiry`
    # has no per-row guard, so one bad row lost the whole chain.
    strike = _published(row, "strike")
    if strike is None or strike <= 0:
        return None
    expiry_ts = _published(row, "expiration")
    if not expiry_ts:
        return None
    try:
        expiry = dt.datetime.fromtimestamp(int(expiry_ts), dt.UTC).date()
    except (OverflowError, OSError, ValueError):
        return None

    bid = _published(row, "bid") or 0.0
    ask = _published(row, "ask") or 0.0
    # An unpublished, unparseable or non-finite volatility is 0.0 with
    # `iv_known` False below, never an infinity priced into "known" greeks.
    iv = _published(row, "impliedVolatility") or 0.0
    # `x or 0.0` cannot tell an absent field from a published zero, and on
    # these three the difference is the whole claim. A number Yahoo did not
    # publish is not a number Yahoo published as zero -- the same mistake
    # `nasdaq_chain` records for `--`, arriving here as an omitted key.
    #
    # `bid`, `ask` and `lastPrice` are deliberately NOT flagged, and that is a
    # limit rather than an oversight: `OptionQuote` has no flag for them, every
    # consumer already reads a zero bid as "no quote" and refuses the row, and
    # inventing a fourth flag for a source that is switched off would be a
    # column nobody reads. Said here rather than left to be rediscovered.
    volume = _published(row, "volume")
    open_interest = _published(row, "openInterest")

    instant = now or dt.datetime.combine(asof, dt.time(12), tzinfo=dt.UTC)
    years = years_to_expiry(instant, expiry)
    if r is None:
        r = current_rate(years, now=instant)
    delta = gamma = theta = vega = 0.0
    # Unknown is not zero, and the flag is the only thing that can say so: a
    # row whose greeks could not be derived carries the same 0.0 as a row the
    # vendor genuinely priced flat.
    vega_known = False
    if iv > 0 and spot > 0:
        try:
            delta = bs_delta(spot, strike, years, iv, right, r)
            gamma = bs_gamma(spot, strike, years, iv, r)
            theta = _theta(spot, strike, years, iv, right, r)
            # Per volatility point, the convention `OptionQuote.vega` carries
            # and `learning.attribution` consumes. Derived from the vendor's
            # implied volatility like the three above it, which is what
            # `greeks_source="vendor_iv_solved_greeks"` on this snapshot means.
            vega = bs_vega_per_point(spot, strike, years, iv, r)
            vega_known = True
        except ValueError:
            pass

    return OptionQuote(
        occ_symbol=symbol,
        root=symbol[: len(symbol) - 15] if len(symbol) > 15 else symbol,
        expiry=expiry,
        right=right,
        strike=strike,
        bid=bid,
        ask=ask,
        bid_size=None,       # Yahoo publishes no sizes; None, never zero
        ask_size=None,
        last=_published(row, "lastPrice") or 0.0,
        # The conservative substitution stays, because every arithmetic
        # consumer of volume and open interest expects a float; the flag is
        # what says the zero is ours rather than the vendor's.
        volume=volume if volume is not None else 0.0,
        volume_known=volume is not None,
        open_interest=open_interest if open_interest is not None else 0.0,
        open_interest_known=open_interest is not None,
        iv=iv,
        # Yahoo's own, when it published one. A row with no `impliedVolatility`
        # reaches here as 0.0 and must not read as a contract the market priced
        # at no volatility -- the same claim `vega_known` makes about the vega
        # derived from it, on the same rows.
        iv_known=iv > 0,
        delta=delta,
        gamma=gamma,
        theta=theta,
        # Computed, on every row whose implied volatility the vendor
        # published. The flag still distinguishes those from the rows where it
        # could not be: the per-contract record stores this column and a bare
        # 0.0 on disk reads as a measurement a year later.
        vega=vega,
        vega_known=vega_known,
    )


def parse_yahoo_expiry(
    payload: dict | bytes | str, *, asof: dt.date, ingest_ts: dt.datetime,
    r: float | None = None
) -> tuple[list[OptionQuote], float, list[int]]:
    """Parse one expiry's response. Returns ``(quotes, spot, all_expiry_epochs)``."""
    if isinstance(payload, (bytes, str)):
        payload = json.loads(payload)
    results = payload.get("optionChain", {}).get("result") or []
    if not results:
        return [], 0.0, []
    result = results[0]
    spot = _published(result.get("quote") or {}, "regularMarketPrice") or 0.0
    # One unparseable epoch skips that expiry; it must not lose the chain.
    epochs = (_finite(e) for e in result.get("expirationDates") or [])
    expiries = [int(e) for e in epochs if e is not None]

    quotes: list[OptionQuote] = []
    for block in result.get("options", []):
        for right, key in (("C", "calls"), ("P", "puts")):
            for row in block.get(key, []):
                q = build_quote(row, spot=spot, asof=asof, right=right, r=r,
                                now=ingest_ts)
                if q is not None and q.expiry >= asof:
                    quotes.append(q)
    return quotes, spot, expiries


class YahooChainClient:
    """Fetches TSLA option chains without credentials.

    Yahoo requires a cookie and crumb handshake before the chain endpoint will
    answer. That is done once and reused; a 401 or 403 triggers exactly one
    refresh, never a loop.
    """

    def __init__(self, *, timeout_s: float = 20.0, client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh) TSLA-PaperBot/0.1"},
        )
        self._crumb: str | None = None

    def close(self) -> None:
        self._client.close()

    def _ensure_crumb(self, force: bool = False) -> str | None:
        if self._crumb and not force:
            return self._crumb
        with contextlib.suppress(httpx.HTTPError):
            # The cookie is often set by the redirect chain anyway, so a failure
            # here is not worth abandoning the crumb fetch over.
            self._client.get(_COOKIE_URL)
        try:
            resp = self._client.get(_CRUMB_URL)
        except httpx.HTTPError:
            return None
        if resp.status_code != 200 or not resp.text.strip():
            return None
        self._crumb = resp.text.strip()
        return self._crumb

    def _get(self, symbol: str, epoch: int | None) -> dict | None:
        crumb = self._ensure_crumb()
        params: dict[str, str | int] = {}
        if crumb:
            params["crumb"] = crumb
        if epoch is not None:
            params["date"] = epoch
        try:
            resp = self._client.get(_CHAIN_URL.format(symbol=symbol), params=params)
        except httpx.HTTPError:
            return None
        if resp.status_code in (401, 403):
            if self._ensure_crumb(force=True) is None:
                return None
            try:
                resp = self._client.get(
                    _CHAIN_URL.format(symbol=symbol),
                    params={**params, "crumb": self._crumb},
                )
            except httpx.HTTPError:
                return None
        if resp.status_code != 200:
            return None
        try:
            return resp.json()
        except ValueError:
            return None

    def fetch(
        self,
        symbol: str = "TSLA",
        *,
        asof: dt.date | None = None,
        now: dt.datetime | None = None,
        max_dte: int = 45,
    ) -> ChainSnapshot | None:
        """Fetch every expiry within ``max_dte`` days as one snapshot.

        ``max_dte`` defaults to ``config["max_dte"]``'s default, the window the
        proposer trades. It was ``n_expiries=5``, which for weekly-listed TSLA
        stopped at about 30 days.

        Returns ``None`` rather than a partial snapshot if the front expiry
        cannot be fetched, because a chain missing its front expiry would
        silently distort gamma and flow aggregates. The undated first response
        is whatever Yahoo chose to serve; which expiries it actually served is
        read from its quotes rather than assumed to be the front.
        """
        now = now or dt.datetime.now(dt.UTC)
        # The market's date is Eastern. Using the UTC date makes an option one
        # session short for several hours every evening.
        asof = asof or market_date(now)

        first = self._get(symbol, None)
        if first is None:
            return None
        quotes, spot, expiries = parse_yahoo_expiry(first, asof=asof, ingest_ts=now)
        if spot <= 0:
            return None

        horizon = asof + dt.timedelta(days=max_dte)
        upcoming: list[int] = []
        for epoch in expiries:
            with contextlib.suppress(OverflowError, OSError, ValueError):
                if asof <= dt.datetime.fromtimestamp(epoch, dt.UTC).date() <= horizon:
                    upcoming.append(epoch)
        upcoming.sort()
        # `upcoming[1:]` used to be fetched on the assumption that the undated
        # response WAS the front expiry. When it was not, the front was never
        # asked for and the expiry Yahoo did serve was asked for again, so its
        # contracts appeared twice. The expiries served are read, not assumed.
        served = {q.expiry for q in quotes}
        seen = {q.occ_symbol for q in quotes}
        for i, epoch in enumerate(upcoming):
            if dt.datetime.fromtimestamp(epoch, dt.UTC).date() in served:
                continue
            payload = self._get(symbol, epoch)
            if payload is None:
                if i == 0:
                    return None    # the front expiry is missing: see the docstring
                continue           # one missing later expiry degrades resolution, not the run
            more, _, _ = parse_yahoo_expiry(payload, asof=asof, ingest_ts=now)
            fresh = [q for q in more if q.occ_symbol not in seen]
            seen.update(q.occ_symbol for q in fresh)
            served.update(q.expiry for q in fresh)
            quotes.extend(fresh)

        # Yahoo publishes no snapshot timestamp. Rather than report age zero,
        # which would claim a freshness nobody verified, the snapshot is marked
        # unstamped and carries the conventional 15-minute delay for a free web
        # quote. Downstream staleness rules then treat it correctly.
        return ChainSnapshot(
            source="yahoo_chain",
            snapshot_ts=now,
            ingest_ts=now,
            spot=spot,
            quotes=quotes,
            publisher_stamped=False,
            assumed_delay_s=ASSUMED_DELAY_S,
            # Two tiers in one snapshot, and naming it is the only way a later
            # study can tell the columns apart: `impliedVolatility` is Yahoo's,
            # while delta, gamma, theta and vega are all computed here from it
            # in `build_quote`.
            greeks_source="vendor_iv_solved_greeks",
            # The instant the four derived greeks were priced at. Yahoo's
            # implied volatility is the vendor's, but delta, gamma, theta and
            # vega are computed here and a tenor was chosen to compute them --
            # this is which one, so a recorded row cannot be read as though
            # nobody chose.
            #
            # It is the INGEST instant, and unlike `nasdaq_chain` this source
            # does NOT clamp it back to the instant its quotes were struck.
            # That is stated rather than fixed: the source is off by default
            # (its robots.txt is a blanket disallow) and the store holds zero
            # yahoo rows, so there is no data to measure the correction on and
            # a change made only against tests has not been measured. See
            # `tbot.data.nasdaq_chain.quotes_struck_at` for what it is worth
            # where it could be measured.
            greeks_solved_at=now,
        )
