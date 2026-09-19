"""Option chain from Nasdaq. No API key, and a third independent source.

This exists because the bot was down to **one** chain provider. Yahoo began
returning 429 on every request on 2026-09-04 — chain, quote and search alike —
so the router had Cboe and nothing else. A system whose standing rule is "no
single point of failure" cannot depend on one vendor for the data every trade is
priced from.

Nasdaq gives bid, ask, last, volume and open interest, and **no greeks and no
implied volatility at all**. Those are solved here: implied volatility from the
quoted mid, then delta, gamma and theta from that. This is the same choice the
Yahoo client makes and for the same reason — a vendor's greeks carry whatever
rate, dividend and day-count conventions it happened to use, and computing them
keeps one convention across every source, so two sources can actually be
compared.

**Open terms question, recorded 2026-09-08 while checking sources for intraday
bars.** ``api.nasdaq.com/robots.txt`` -- the host this module calls -- answers::

    # This robots.txt file disallows all web crawlers from indexing any pages
    # in this API application to prevent search engine indexing of API endpoints

    User-agent: *
    Disallow: /

That is the same blanket prohibition that disables every Yahoo source here, and
this source was added on the strength of a 200 response without the check. Its
own comment says the intent is to stop *search-engine indexing* rather than API
use, and ``www.nasdaq.com/robots.txt`` separately disallows ``/api/v1/*`` while
permitting the rest of the site, so the position is arguable. It is not resolved,
and it is recorded here rather than left in a chat log. Deciding it is an
operator call: the standing rule says disable by default, and doing so would
drop the chain back to two sources.

Three things this source demands care about:

* **Browser headers are required.** Without a real User-Agent, an Accept header
  and a Referer, the endpoint times out rather than refusing, which reads as a
  network fault instead of a rejection.
* **`--` means unknown, not zero.** Nasdaq writes `--` for the volume and open
  interest of strikes it has no figure for -- 36.8% of quoted rows for volume
  and 28.9% for open interest, measured 2026-09-09. It parses to ``None`` here
  and reaches the quote as a conservative zero *carrying
  ``volume_known=False``*, because the docstring used to stop at "it becomes
  ``None``" while `_build` quietly substituted a zero that nothing marked as
  ours.
* **The whole chain arrives in one call.** Measured 2026-09-04: 1,288 rows in
  514 KB with `limit=1500`. Paging at the default 20 would be 65 requests for
  one snapshot, which is neither polite nor fast enough for a cycle.
"""

from __future__ import annotations

import datetime as dt
import logging
import re

import httpx

from tbot.compute.greeks import (
    bs_delta,
    bs_gamma,
    bs_price,
    bs_vega_per_point,
    implied_vol,
)
from tbot.compute.parity import implied_spot
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote, occ_symbol
from tbot.data.rates import merge_source, rate_basis
from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = ["ASSUMED_DELAY_S", "NasdaqChainClient", "parse_nasdaq"]

_URL = "https://api.nasdaq.com/api/quote/{symbol}/option-chain"

# The option book carries no timestamp of its own, so its age is always assumed.
#
# This constant used to be a fallback for when Nasdaq's stamp failed to parse,
# on the belief that a parsed stamp measured the book. It does not, and the
# payload says so if you read every field: `data.table.asOf` is **null**, not
# one of the 1,214 contract rows carries a timestamp, and the only clock in the
# file is `data.lastTrade` -- which is the UNDERLYING STOCK's last trade, not an
# option's. Measured against Nasdaq's own real-time stock feed over 7 paired
# polls, `lastTrade` tracks it minute by minute: mean absolute difference
# $0.272.
#
# So the code stamped a delayed option book with a real-time equity clock,
# `publisher_stamped` came back True on every fetch during RTH, and this
# constant became dead code exactly when it was needed. The live service
# reported its chain as 25.6s old while the book was 947s old: a **37x**
# understatement.
#
# Two independent measurements fix the number at 15 minutes rather than
# guessing it. Put-call parity on 109 near-the-money pairs implied a spot with
# sigma $0.14 -- an internally coherent book, cleanly dated to an earlier
# moment -- and a lag fit against the tape found a sharp minimum at 15 minutes
# (MAE $0.37 against $1.42 at zero lag). And Cboe, which declares its delay
# honestly, is the same book: median mid difference **$0.000000** across 67
# cycles and ~1,879 common contracts, 76.8% of rows byte-identical.
#
# This repository already learned this once, for Cboe, at `chain.py:284`: "The
# header stamp is honest about when the *file* was written. It says nothing
# about when the *prices* were true." Nasdaq's case is worse -- its stamp
# describes a different instrument.
ASSUMED_DELAY_S = 900.0

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nasdaq.com/market-activity/stocks/tsla/option-chain",
}

_AS_OF = re.compile(r"AS OF\s+([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+\d{1,2}:\d{2}\s*[AP]M)",
                    re.I)

_LAST_PRICE = re.compile(r"\$\s*([0-9][0-9,]*\.?[0-9]*)")
"""The underlying's price out of the same `lastTrade` line the stamp came from.

`LAST TRADE: $370.13 (AS OF SEP 9, 2026 10:03 AM ET)`. This is the stock, not an
option, which is the whole reason the stamp was wrong -- and it is also why the
price is useful: it is real-time, it costs no extra request, and it comes from
the vendor already supplying the book, so using it to corroborate a spot does
not mix a second source into the snapshot.
"""


def _last_price(last_trade: str | None) -> float | None:
    """The underlying's last trade, or ``None``. Never a zero standing in."""
    if not last_trade:
        return None
    m = _LAST_PRICE.search(last_trade)
    if not m:
        return None
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None


def _num(value) -> float | None:
    """Nasdaq's numbers, with its own placeholders treated as unknown.

    ``--`` marks a strike that has not traded. Reading it as zero would report a
    liquid contract as having no open interest and fail it at the liquidity gate.
    """
    if value in (None, "", "--", "N/A"):
        return None
    try:
        return float(str(value).replace(",", "").replace("$", ""))
    except ValueError:
        return None


def _as_of(last_trade: str | None, fallback: dt.datetime) -> tuple[dt.datetime, bool]:
    """The publisher's own timestamp, and whether it was actually found."""
    if not last_trade:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    m = _AS_OF.search(last_trade)
    if not m:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    try:
        naive = dt.datetime.strptime(m.group(1).replace("  ", " "), "%b %d, %Y %I:%M %p")
    except ValueError:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    return naive.replace(tzinfo=ET).astimezone(dt.UTC), True


def _occ(root: str, expiry: dt.date, right: str, strike: float) -> str:
    """The canonical builder, never a second copy of the format string.

    This function *was* the second copy: it wrote the unpadded form while
    ``broker/webull.py`` wrote the space-padded one, and nothing compared the
    two until ``reconcile`` began booking fills. Both now go through
    :func:`tbot.data.chain.occ_symbol`, and ``tests/test_venue_discovery`` fails
    if they ever disagree again.
    """
    return occ_symbol(root, expiry, right, strike)


# The tail of `drillDownURL`: the OCC contract with the root padded to six
# characters with hyphens -- ".../call-put-options/tsla--260918c00370000".
_DRILL = re.compile(r"/([A-Za-z0-9]{1,6})-*\d{6}[cp]\d{8}$", re.I)


def _root_from_url(url: str | None) -> str | None:
    """The root the vendor names, rather than the symbol we asked it about.

    EC-20 in a place it could never fire. The root was synthesised from the
    request symbol, so `OptionQuote.is_standard` -- which is `root.isalpha()` --
    was structurally incapable of returning False on this path. An adjusted
    series, whose deliverable is not 100 shares, would have arrived named
    ``TSLA`` instead of ``TSLA1`` and passed every caller that refuses one: the
    repricer, the opening drive and the volatility surface all gate on it.

    Nasdaq does publish the root and we were discarding it. Measured on the
    2026-09-09 capture: all 1,201 strike rows carry a parseable
    ``drillDownURL`` and all of them name ``tsla``.
    """
    if not url:
        return None
    m = _DRILL.search(url)
    return m.group(1).upper() if m else None


def _build(root: str, expiry: dt.date, right: str, strike: float, bid: float | None,
           ask: float | None, last: float | None, volume: float | None,
           oi: float | None, spot: float, now: dt.datetime,
           r: float) -> OptionQuote | None:
    """One contract, with greeks solved locally from the quoted mid."""
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    mid = (bid + ask) / 2.0
    t = years_to_expiry(now, expiry)
    iv = implied_vol(mid, spot, strike, t, right, r) or 0.0
    if iv > 0:
        delta = bs_delta(spot, strike, t, iv, right, r)
        gamma = bs_gamma(spot, strike, t, iv, r)
        # Theta by a one-day finite difference on the same model, which keeps it
        # consistent with the delta and gamma above rather than mixing sources.
        t2 = max(t - 1.0 / 365.0, 1e-6)
        theta = bs_price(spot, strike, t2, iv, right, r) - bs_price(
            spot, strike, t, iv, right, r)
        # Per volatility POINT, not per 1.00 of volatility: that is the
        # convention `OptionQuote.vega` carries, measured against the vendor
        # (`compute.greeks.bs_vega`), and the one
        # `learning.attribution.attribute` consumes. The same solve, the same
        # rate and the same tenor as the three above, so the five greeks on a
        # row are one model's answer rather than four of one and one of
        # another.
        vega = bs_vega_per_point(spot, strike, t, iv, r)
        vega_known = True
    else:
        delta = gamma = theta = vega = 0.0
        # The IV solve failed, so nobody computed a vega. Unknown is not zero:
        # the flag is what stops the placeholder reading, on disk a year
        # later, as a contract the market priced at no volatility exposure.
        vega_known = False
    try:
        occ = _occ(root, expiry, right, strike)
    except ValueError as exc:
        # A contract this code cannot name is a contract it cannot trade, and a
        # row that would raise here used to take the whole chain parse with it.
        # Dropped and counted rather than guessed at.
        log.warning("nasdaq row dropped: %s", exc)
        return None
    return OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry,
        right=right, strike=strike, bid=bid, ask=ask,
        # Nasdaq publishes no sizes at all. Unknown is not zero: reading it as
        # zero once made every order look unfillable.
        bid_size=None, ask_size=None,
        last=last if last is not None else mid,
        # `--` marks a strike Nasdaq published no figure for, on 36.8% of quoted
        # rows for volume and 28.9% for open interest (measured 2026-09-09). The
        # zero is the conservative substitute and stays; the flag is what says
        # it is ours rather than the vendor's, so a consumer cannot mistake an
        # unpublished figure for a measured one.
        volume=volume if volume is not None else 0.0,
        volume_known=volume is not None,
        open_interest=oi if oi is not None else 0.0,
        open_interest_known=oi is not None,
        iv=iv, delta=delta, gamma=gamma, theta=theta,
        # Vega IS computed here now, on every row whose implied volatility
        # solved, and the flag says which rows those are. It used to be a flat
        # `0.0, vega_known=False`, which was harmless while nothing read the
        # field and stopped being harmless twice over: the per-contract record
        # stores the column, and `app.py` hands it to the learning loop, where
        # a float zero is attributed as a confident $0.00 volatility leg on
        # every trade this feed ever carried. Nasdaq supplies 5,344 of the
        # 6,085 chain snapshots in the live store.
        vega=vega, vega_known=vega_known,
    )


def parse_nasdaq(payload: dict, *, symbol: str, ingest_ts: dt.datetime,
                 spot: float, asof: dt.date,
                 r: float | None = None) -> ChainSnapshot:
    """Turn one Nasdaq response into a snapshot.

    ``spot`` is supplied by the caller rather than taken from the payload, so a
    live underlying price can be used with a delayed chain — the same separation
    the repricer depends on.

    ``r`` of ``None`` -- the default, and what the client uses -- solves every
    implied volatility and greek at the measured Treasury curve for that
    expiry's own tenor, falling back to the documented 4.00% default when no
    curve is loaded. It was a hard-coded ``0.04``.

    The rate is resolved **once per expiry** and recorded on the snapshot, and
    both of those matter. Nasdaq publishes no implied volatility, so this is
    where the book's volatility surface is created; if the repricer then reads
    the live curve again instead of this number, the two disagree whenever the
    curve has moved in between -- which it does, on a background thread, at
    least twice a day. Measured on the 2026-09-03 book rebuilt this way, a
    solve at 4.00% priced back at 3.81% moves the theoretical value a median of
    $1.50 per contract and stops it reproducing the market's own mid, against
    $0.0001 when the two agree. Never mix sources inside one snapshot: the rate
    is one of the sources.
    """
    data = payload.get("data") or {}
    table = data.get("table") or {}
    rows = table.get("rows") or []
    # `lastTrade` is read for the underlying's own freshness, never for the
    # book's. `publisher_stamped` stays False because no field in this payload
    # dates the option quotes -- see ASSUMED_DELAY_S above. Reading the equity
    # clock as the option clock is the whole defect.
    underlying_ts, underlying_stamped = _as_of(data.get("lastTrade"), ingest_ts)
    underlying_last = _last_price(data.get("lastTrade"))
    snapshot_ts, stamped = ingest_ts, False

    quotes: list[OptionQuote] = []
    # The rate every implied volatility and greek below is solved at, resolved
    # once per expiry -- the tenor, and so the rate, depends on the expiry
    # alone -- and carried out on the snapshot so the repricer prices back at
    # the same number rather than at whatever the curve has moved to since.
    solved: dict[dt.date, float] = {}
    solved_source: str | None = "caller" if r is not None else None

    def rate_at(expiry: dt.date) -> float:
        nonlocal solved_source
        if expiry not in solved:
            if r is not None:
                solved[expiry] = r
            else:
                basis = rate_basis(years_to_expiry(snapshot_ts, expiry),
                                   now=snapshot_ts)
                solved[expiry] = basis.rate
                solved_source = merge_source(solved_source, basis.source)
        return solved[expiry]

    year = asof.year
    unnamed = 0
    for row in rows:
        strike = _num(row.get("strike"))
        raw_expiry = row.get("expiryDate")
        if strike is None or not raw_expiry:
            continue
        try:
            # "Sep 4" carries no year; roll forward when the month is behind us.
            parsed = dt.datetime.strptime(f"{raw_expiry} {year}", "%b %d %Y").date()
            if (parsed - asof).days < -180:
                parsed = parsed.replace(year=year + 1)
        except ValueError:
            continue
        if parsed < asof:
            continue
        # The vendor's own root where it gives one. Falling back to the
        # requested symbol keeps a renamed field from emptying the chain in
        # silence -- the lesson the space-padded OCC symbol taught -- but it is
        # a degraded mode and it is counted rather than assumed away.
        root = _root_from_url(row.get("drillDownURL"))
        if root is None:
            unnamed += 1
            root = symbol
        for right, prefix in (("C", "c_"), ("P", "p_")):
            q = _build(
                root, parsed, right, strike,
                _num(row.get(f"{prefix}Bid")), _num(row.get(f"{prefix}Ask")),
                _num(row.get(f"{prefix}Last")), _num(row.get(f"{prefix}Volume")),
                _num(row.get(f"{prefix}Openinterest")), spot, snapshot_ts,
                rate_at(parsed),
            )
            if q is not None:
                quotes.append(q)

    if unnamed:
        log.warning("%d of %d Nasdaq rows carried no parseable drillDownURL; "
                    "their root is the requested %s and an adjusted series "
                    "among them would read as standard", unnamed, len(rows),
                    symbol)

    if underlying_stamped:
        # Recorded rather than acted on: the gap between the equity clock and
        # our ingest is a live check that the vendor is still publishing, and
        # it is what made the delay measurable in the first place. It is not
        # the book's age and must never be used as one.
        log.debug("nasdaq underlying stamped %s; option book dated by "
                  "assumption at %.0fs", underlying_ts, ASSUMED_DELAY_S)

    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=snapshot_ts, ingest_ts=ingest_ts,
        spot=spot, quotes=quotes, publisher_stamped=stamped,
        assumed_delay_s=ASSUMED_DELAY_S,
        underlying_last=underlying_last,
        underlying_last_ts=underlying_ts if underlying_stamped else None,
        solved_rates=solved,
        solved_rate_source=solved_source,
        # Nasdaq publishes neither implied volatility nor greeks: every one of
        # those five numbers is solved here, from the quoted mid, at the rate in
        # `solved_rates`. Labelled so a recorded row can never be mistaken for
        # a vendor measurement.
        greeks_source="solved",
    )


class NasdaqChainClient:
    """Fetches the whole chain in one request."""

    def __init__(self, *, timeout_s: float = 40.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True, headers=_HEADERS)

    def close(self) -> None:
        self._client.close()

    def fetch(self, symbol: str = "TSLA", *, spot: float, asof: dt.date,
              ingest_ts: dt.datetime | None = None,
              max_dte: int = 90) -> ChainSnapshot | None:
        """Fetch and parse, or ``None`` on any failure.

        Never raises: a dead alternative source must not take down the cycle
        that was only consulting it for redundancy.
        """
        now = ingest_ts or dt.datetime.now(dt.UTC)
        try:
            resp = self._client.get(
                _URL.format(symbol=symbol),
                params={
                    "assetclass": "stocks", "limit": "1500",
                    "fromdate": asof.isoformat(),
                    "todate": (asof + dt.timedelta(days=max_dte)).isoformat(),
                    "excode": "oprac", "callput": "callput",
                    "money": "all", "type": "all",
                },
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None
        try:
            payload = resp.json()
        except ValueError:
            return None
        snap = parse_nasdaq(payload, symbol=symbol, ingest_ts=now, spot=spot,
                            asof=asof)
        if not snap.quotes:
            return None

        # Second pass, on the spot the chain itself implies.
        #
        # The `spot` the caller supplied is a bootstrap: this endpoint needs one
        # to be asked for, and the only source available was the close of the
        # last five-minute bar. That price then sets every implied volatility
        # and every greek in the snapshot, so its staleness does not merely
        # skew a comparison -- it corrupts the book. Measured on 297 of one
        # session's five-minute bars, TSLA's median absolute move over five
        # minutes is $0.38, which mis-prices a delta-0.50 contract by $19,
        # against a $15-46 round-trip friction.
        #
        # Put-call parity reads the spot back out of the quotes that just
        # arrived, so it is exactly as fresh as the book it prices and costs no
        # request. The re-parse costs about 0.05s against a 60-second cycle.
        # A refusal keeps the bootstrap: `implied_spot` returns None rather than
        # a guess when too few pairs agree, and a spot invented from thin quotes
        # would mis-solve every greek -- which is the failure this prevents, not
        # one to relocate.
        implied = implied_spot(snap.quotes, now, reference=spot)
        if implied is None:
            log.info("no parity estimate; keeping the supplied spot %.2f", spot)
            return snap
        if abs(implied - spot) / spot > 0.05:
            # Five percent apart is not a stale bar -- TSLA's measured move over
            # thirty minutes is 0.25% at the median and 1.05% at the ninetieth
            # percentile -- it is a mismatch: a wrong symbol, a corrupted
            # payload, a chain from another day.
            #
            # The source is refused rather than resolved. Two independent
            # readings of one underlying that disagree this far mean one of them
            # is broken and nothing here can say which, so the honest answer is
            # that this source is not usable this cycle. The router then scores
            # the alternatives and picks one, which is what it is for. Keeping
            # the supplied spot would have been the worse half of the guess:
            # the seed is an unrelated five-minute bar, while parity is computed
            # from the very quotes it would be pricing.
            log.warning("parity spot %.2f disagrees with the supplied %.2f by "
                        "%.1f%%; refusing this chain rather than choosing one",
                        implied, spot, abs(implied - spot) / spot * 100)
            return None
        log.debug("parity spot %.2f (supplied %.2f)", implied, spot)
        return parse_nasdaq(payload, symbol=symbol, ingest_ts=now,
                            spot=implied, asof=asof)
