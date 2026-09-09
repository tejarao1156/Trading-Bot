"""The underlying's price outside the regular session.

The option chain cannot answer this. Options stop trading at the close, so the
parity-implied spot the chain carries is frozen from 16:00 until the next open --
correct, and useless for the question "what has the stock done since?". The
five-minute bar feed cannot answer it either: measured 2026-09-08, it returned
312 bars of which **312 were regular session and none extended**, so there was
nothing being discarded, the source simply does not carry it.

`stockanalysis.com/api/quotes/s/{symbol}` does. Its robots.txt disallows only
`/e/` and `/p/` for `*`, verified 2026-09-08 before this was written rather than
after, which is the standing rule.

**Display and context only. This is never priced against.** The repository's
rule is that sources are never mixed inside one snapshot -- two providers once
disagreed on the same day's volume by a factor of three -- and every greek in a
chain is solved against that chain's own spot. Feeding a second provider's price
into the same book would be exactly the mixing that rule forbids. What this is
for is the operator's question: TSLA closed at 368.16 and last traded at 366.65
after hours, so the book is looking at a stock 0.41% lower than the one the
close was priced on.

**Absent is absent -- and the vendor will not do it for us.** This module used to
claim that overnight, between the after-hours close and the pre-market open, the
vendor's own ``e`` flag goes false. That was asserted rather than measured, and
it is wrong. Checked against the live endpoint at 01:44 ET on 2026-09-09::

    "ms":"closed","e":true,"ep":366.65,"ec":-1.51,"ecp":-0.41,
    "eu":"Sep 8, 2026, 7:59 PM EDT","es":"After-hours",
    "ets":1788911998900.4766

The flag never drops. The 19:59 print is replayed all night, still labelled
"After-hours", so nothing here would ever have returned ``None`` in the dark and
the guarantee rested on a vendor behaviour that does not exist.

The print itself is real -- it is the last trade there was, and withholding it
would leave the older regular close standing as the most recent price, which is
worse. What is enforced here instead is that it is not *current*: US extended
trading runs 04:00-20:00 Eastern, and a quote read outside that window has no
venue behind it, so :attr:`ExtendedQuote.is_stale` is true regardless of age.
Before that, staleness came only from the one-hour bound, so between 20:00 and
21:00 ET the dashboard painted a live green chip on a session that had closed.
A stale extended price shown as current is the kind of number that reads as
information and is not.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "EXTENDED_CLOSE_ET",
    "EXTENDED_OPEN_ET",
    "QUOTE_URL",
    "ExtendedQuote",
    "StockAnalysisQuoteClient",
    "parse_quote",
]

QUOTE_URL = "https://stockanalysis.com/api/quotes/s/{symbol}"

STALE_AFTER_S = 3600.0
"""How old an extended quote may be before it is reported as stale.

An hour. The after-hours session is thin and a symbol can genuinely go an hour
without a print, so this is not an error -- but a price with no trade behind it
for an hour is context, not a quote, and the dashboard has to be able to say so.
"""

EXTENDED_OPEN_ET = dt.time(4, 0)
EXTENDED_CLOSE_ET = dt.time(20, 0)
"""The window in which a US venue will actually quote the extended session.

04:00-20:00 Eastern. Outside it there is nothing to be current *with*, however
recent the last print is -- see the module docstring: the vendor keeps its
``e`` flag true and replays the 19:59 print until the next morning.
"""


@dataclass(frozen=True, slots=True)
class ExtendedQuote:
    """The last regular close, and the extended-session price if one exists."""

    symbol: str
    close: float
    """The regular session's closing price."""

    session: str
    """The vendor's own name for the current state: closed, After-hours,
    Pre-market, or Market open."""

    extended: float | None = None
    """Last extended-session trade, or None when the vendor reports none.

    None is a real answer, and reporting the close as an extended price would
    invent a trade that did not happen. It is not the *overnight* answer,
    though: measured 2026-09-09 at 01:44 ET the vendor still flags an extended
    session and replays its 19:59 print, so between 20:00 and 04:00 Eastern this
    is populated and :attr:`is_stale` is what says the session is shut.
    """

    extended_change: float | None = None
    extended_change_pct: float | None = None
    extended_at: dt.datetime | None = None
    fetched_at: dt.datetime | None = None

    @property
    def age_s(self) -> float | None:
        """Seconds since the extended print, or None if there is no print."""
        if self.extended_at is None or self.fetched_at is None:
            return None
        return max(0.0, (self.fetched_at - self.extended_at).total_seconds())

    @property
    def session_is_open(self) -> bool | None:
        """Whether a US venue was quoting the extended session at fetch time.

        ``None`` when there is nothing to place: no print, or no fetch clock.
        """
        if self.extended is None or self.fetched_at is None:
            return None
        t = self.fetched_at.astimezone(ET).time()
        return EXTENDED_OPEN_ET <= t < EXTENDED_CLOSE_ET

    @property
    def is_stale(self) -> bool:
        """True when the last extended print is context only rather than a quote.

        Two ways to earn that, and the second was missing. Age is the obvious
        one. The other is that the extended session is shut: the vendor keeps
        ``e`` true and replays the closing print all night, so at 20:30 ET a
        19:59 print was 31 minutes old, under the hour bound, and the dashboard
        drew it as live half an hour after the last venue that could quote it
        had closed.
        """
        if self.session_is_open is False:
            return True
        age = self.age_s
        return age is not None and age > STALE_AFTER_S

    @property
    def last(self) -> float:
        """The most recent traded price: extended if there is one, else close."""
        return self.extended if self.extended is not None else self.close

    def describe(self) -> str:
        if self.extended is None:
            return f"closed ${self.close:,.2f}"
        sign = "+" if (self.extended_change or 0) >= 0 else ""
        pct = (f" ({sign}{self.extended_change_pct:.2f}%)"
               if self.extended_change_pct is not None else "")
        # Stale is always visibly stale, in the human-readable string too: this
        # is the one place an operator reads the price without the dashboard's
        # colour to warn them.
        mark = " [stale]" if self.is_stale else ""
        return (f"{self.session} ${self.extended:,.2f}{pct}{mark} "
                f"vs ${self.close:,.2f} close")

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "close": self.close,
            "session": self.session,
            "extended": self.extended,
            "extended_change": self.extended_change,
            "extended_change_pct": self.extended_change_pct,
            "extended_at": (self.extended_at.isoformat()
                            if self.extended_at else None),
            "age_s": self.age_s,
            "is_stale": self.is_stale,
            "last": self.last,
            "describe": self.describe(),
        }


def _num(v) -> float | None:
    """A finite number, or None. Never a zero standing in for a missing price."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")) or f <= 0:
        return None
    return f


def parse_quote(payload: dict, *, symbol: str,
                fetched_at: dt.datetime) -> ExtendedQuote | None:
    """Read the vendor payload. ``None`` when it carries no usable close.

    The extended fields are all optional and all gated on the vendor's own ``e``
    flag. When it says there is no extended session, there is none: the close is
    reported alone rather than dressed up as a current price.
    """
    data = (payload or {}).get("data") or {}
    close = _num(data.get("p"))
    if close is None:
        return None

    extended = ec = ecp = None
    at = None
    if data.get("e"):
        extended = _num(data.get("ep"))
        if extended is not None:
            ec, ecp = data.get("ec"), data.get("ecp")
            ec = ec if isinstance(ec, (int, float)) else None
            ecp = ecp if isinstance(ecp, (int, float)) else None
            ts = data.get("ets")
            if isinstance(ts, (int, float)) and ts > 0:
                # Milliseconds since the epoch, and timezone-aware on arrival:
                # a naive datetime is an error here, not a default to UTC.
                at = dt.datetime.fromtimestamp(ts / 1000.0, tz=dt.UTC)

    return ExtendedQuote(
        symbol=symbol, close=close,
        session=str(data.get("es") or data.get("ms") or "unknown"),
        extended=extended, extended_change=ec, extended_change_pct=ecp,
        extended_at=at, fetched_at=fetched_at,
    )


@dataclass
class StockAnalysisQuoteClient:
    """Fetches the underlying's quote, including the extended session.

    Never raises to the caller. An absent quote is a missing panel, never a
    failed cycle: this is context, and nothing decides on it.
    """

    timeout_s: float = 10.0
    _client: object = None

    def _http(self):
        if self._client is None:
            import httpx
            self._client = httpx.Client(
                timeout=self.timeout_s, follow_redirects=True,
                headers={"User-Agent": "tbot/1.0 (contact aiteam@wybe.ai)"})
        return self._client

    def fetch(self, symbol: str = "TSLA", *,
              now: dt.datetime | None = None) -> ExtendedQuote | None:
        at = now or dt.datetime.now(dt.UTC)
        try:
            r = self._http().get(QUOTE_URL.format(symbol=symbol))
            if r.status_code != 200:
                log.info("quote endpoint returned %d", r.status_code)
                return None
            return parse_quote(r.json(), symbol=symbol, fetched_at=at)
        except Exception as exc:
            log.info("no extended quote this cycle: %s", type(exc).__name__)
            return None

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None
