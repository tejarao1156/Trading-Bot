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

**Asked only inside the extended session (N1, 26 Nov 2026).** Outside that
window the answer is the last close replayed, and nothing reads it: the spot
rotation ignores a print the window has shut, the mark-correction veto is refused
outside the regular session anyway, and the pre-market recorder reads it only
from 09:25 to 09:30 ET. From 14 Nov to 17:22 ET on 26 Nov 2026, 7,973 of the
14,929 requests the bot made (53.4%) fell outside the window. His answer of Thu 26 Nov 2026,
13:52:25 ET, was "Yes, 04:00-20:00 only (Recommended)". :func:`quote_ask` is the
one place that says when the quote is asked: the exchange calendar's own
``pre``/``post`` of the cycle's EASTERN date, so a weekend and a market holiday
are never asked and a 13:00 half day ends at the calendar's 17:00 (a reading of
his 20:00, said in CLAUDE.md). :data:`ASK_ONLY_IN_EXTENDED_SESSION` is the
rollback.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import dataclass
from functools import lru_cache

import pandas as pd
import pandas_market_calendars as mcal

from tbot.compute.timeto import market_date
from tbot.data.fetch import BOT_USER_AGENT
from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "ASK_ONLY_IN_EXTENDED_SESSION",
    "EXTENDED_CLOSE_ET",
    "EXTENDED_OPEN_ET",
    "MAX_CLOCK_AHEAD_S",
    "QUOTE_BREAKER_COOLDOWN_S",
    "QUOTE_BREAKER_FAILURES",
    "QUOTE_URL",
    "ExtendedQuote",
    "StockAnalysisQuoteClient",
    "parse_quote",
    "quote_ask",
    "quote_hours_boot_line",
]

QUOTE_URL = "https://stockanalysis.com/api/quotes/s/{symbol}"

STALE_AFTER_S = 3600.0
"""How old an extended quote may be before it is reported as stale.

An hour. The after-hours session is thin and a symbol can genuinely go an hour
without a print, so this is not an error -- but a price with no trade behind it
for an hour is context, not a quote, and the dashboard has to be able to say so.
"""

MAX_CLOCK_AHEAD_S = 30.0
"""How far the vendor's stamp may sit *ahead* of our clock before it is a fault.

A stamp from the future is a broken clock on one side or the other, not the
freshest print there could be, and clamping it to age zero hid exactly that.
Thirty seconds was the bound of the Pyth source's stamp rule (removed 26 Nov 2026,
P1) and is still the one in ``webull_chain.MAX_STOCK_PRINT_REALTIME_AGE_S``;
measured on this endpoint 2026-09-23 07:31 ET, ``ets`` sat 3s *behind* our clock.
"""

QUOTE_BREAKER_FAILURES = 3
QUOTE_BREAKER_COOLDOWN_S = 300.0
"""After three consecutive failures, the host is not dialled for five minutes.

Every network call has a timeout *and a per-host breaker*. This one had only
the timeout: the live log shows 28 consecutive per-cycle failures from 23:08 to
23:35 ET on 2026-09-22, every one dialled, and nine of that night's 104 failures
a full 10-second ReadTimeout on the serial path before the tick. Same numbers
as the Pyth source's breaker beside it (three failures, 300 s; removed 26 Nov 2026,
P1). A skipped cycle is an absent quote, which is
what a failed one already was.
"""

EXTENDED_OPEN_ET = dt.time(4, 0)
EXTENDED_CLOSE_ET = dt.time(20, 0)
"""An ordinary day's extended window, 04:00-20:00 Eastern -- documentation, not
the rule. The rule is the exchange calendar's own ``pre``/``post`` for the date.

This used to be the rule, and on a half day it is wrong: on the 13:00 early
closes "NYSE American Equities, NYSE Arca Equities, NYSE National, and NYSE
Texas late trading sessions will close at 5:00 p.m." (nyse.com/markets/
hours-calendars, read 2026-09-23), which is what the pinned calendar's ``post``
column says too. On a full closure there is no extended session at all.
Outside the window there is nothing to be current *with*, however recent the
last print is -- see the module docstring: the vendor keeps its ``e`` flag true
and replays the 19:59 print until the next morning.
"""


@lru_cache(maxsize=8)
def _extended_schedule(year: int) -> pd.DataFrame:
    return mcal.get_calendar("NYSE").schedule(
        start_date=f"{year}-01-01", end_date=f"{year}-12-31",
        start="pre", end="post")


@lru_cache(maxsize=64)
def _extended_window(day: dt.date) -> tuple[dt.datetime, dt.datetime] | None:
    """``(pre, post)`` for ``day`` from the exchange calendar; ``None`` if shut."""
    sched = _extended_schedule(day.year)
    key = pd.Timestamp(day)
    if key not in sched.index:
        return None
    row = sched.loc[key]
    return row["pre"].to_pydatetime(), row["post"].to_pydatetime()


ASK_ONLY_IN_EXTENDED_SESSION = True
"""N1 (26 Nov 2026): the loop asks the stockanalysis quote only inside the exchange calendar's extended session of the cycle's Eastern date
(04:00-20:00 ET on a full trading day, 04:00-17:00 ET on a 13:00 half day), never on a weekend or a market holiday. His answer of 13:52:25 ET was
"Yes, 04:00-20:00 only (Recommended)".

``False`` is the rollback: the quote is asked every cycle, day and night, as before N1 (then restart). It is a module constant and not a settings
row on purpose: a new ``DEFAULTS`` key moves the frozen-configuration hash of every unregistered rule, and this is a host's request policy toward
one vendor, not a trading dial. Only the boolean ``True`` gates; any other value reads as off."""

_CALENDAR_FAULT_LOGGED = False
"""One WARNING per process when the calendar cannot answer: a cycle must not write one a minute."""

_NEXT_TRADING_DAY_WORDS = "the next trading day's 04:00 ET"


def _day_words(day: dt.date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


def _next_ask_words(at: dt.datetime, day: dt.date,
                    window: tuple[dt.datetime, dt.datetime] | None) -> str:
    """When the quote is asked again, from the calendar: this morning's ``pre`` if ``at`` is before it, else the first later day (within ten) that
    has a window. Never raises."""
    try:
        pre = None
        if window is not None and at < window[0]:
            pre = window[0]
        else:
            probe = day
            for _ in range(10):
                probe += dt.timedelta(days=1)
                later = _extended_window(probe)
                if later is not None:
                    pre = later[0]
                    break
        if pre is None:
            return _NEXT_TRADING_DAY_WORDS
        local = pre.astimezone(ET)
        return f"{local:%H:%M} ET {_day_words(local.date())}"
    except Exception:
        return _NEXT_TRADING_DAY_WORDS


def quote_ask(at: dt.datetime) -> tuple[bool, str]:
    """``(asked, sentence)``: whether the cycle at ``at`` asks the quote, and why, in words the log and the page use.

    Asked when ``pre <= at < post`` of the exchange calendar's extended session of ``at``'s EASTERN date (``pre`` inclusive, ``post`` exclusive: the
    comparison :attr:`ExtendedQuote.session_is_open` makes), and not on a day the calendar calls closed. The Eastern date, never the UTC date: at 19:30
    ET the UTC date is already tomorrow. It never raises and it fails OPEN: the three cases that cannot be placed (the switch off, a naive clock, a
    calendar that raises) all say ``asked``, which is what the loop did before N1, so a fault here cannot blind the in-session veto. One function, so
    the gate, the state line and the boot line cannot say different things."""
    global _CALENDAR_FAULT_LOGGED
    if ASK_ONLY_IN_EXTENDED_SESSION is not True:
        return True, "asked: ASK_ONLY_IN_EXTENDED_SESSION is False"
    try:
        aware = isinstance(at, dt.datetime) and at.utcoffset() is not None
    except Exception:
        aware = False
    if not aware:
        return True, "asked: the cycle clock is not an aware time, so the calendar cannot place it"
    try:
        day = market_date(at)
        window = _extended_window(day)
    except Exception as exc:
        if not _CALENDAR_FAULT_LOGGED:
            _CALENDAR_FAULT_LOGGED = True
            log.warning("stockanalysis quote: the exchange calendar could not answer (%s); the quote is asked every cycle until it can",
                        type(exc).__name__)
        return True, f"asked: the exchange calendar could not answer ({type(exc).__name__})"
    words = _day_words(day)
    if window is None:
        return False, (f"not asked: the exchange is closed on {words} (exchange calendar); "
                       f"asked again from {_next_ask_words(at, day, None)}")
    pre, post = window
    span = f"{pre.astimezone(ET):%H:%M}-{post.astimezone(ET):%H:%M} ET"
    if pre <= at < post:
        return True, f"asked: inside the extended session of {words}, {span} (exchange calendar)"
    return False, (f"not asked: outside the extended session of {words}, {span} (exchange calendar); "
                   f"asked again from {_next_ask_words(at, day, window)}")


def quote_hours_boot_line(now: dt.datetime) -> str:
    """The one boot line: the rule, what it says now, and the way back."""
    if ASK_ONLY_IN_EXTENDED_SESSION is not True:
        return "stockanalysis quote: asked once a cycle, day and night (ASK_ONLY_IN_EXTENDED_SESSION is False)."
    _asked, why = quote_ask(now)
    return ("stockanalysis quote: asked once a cycle only inside the exchange calendar's extended session "
            "(04:00-20:00 ET on a full trading day, 04:00-17:00 ET on a 13:00 half day), never on a weekend or a market holiday; "
            f"now: {why}. Rollback: set ASK_ONLY_IN_EXTENDED_SESSION to False in src/tbot/data/quote.py, then restart.")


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
    price_at: dt.datetime | None = None
    """The vendor's stamp on the regular price ``close`` (its ``ts``).

    Read because it is the only age that price has when there is no extended
    print; without it the price was noted into the spot vote at age zero.
    """

    @property
    def age_s(self) -> float | None:
        """Seconds since the extended print, or None if there is no print."""
        if (self.extended_at is None or self.fetched_at is None
                or self.fetched_at.tzinfo is None):
            return None
        return max(0.0, (self.fetched_at - self.extended_at).total_seconds())

    @property
    def session_is_open(self) -> bool | None:
        """Whether a US venue was quoting the extended session at fetch time.

        ``None`` when there is nothing to place: no print, or no fetch clock.
        """
        if (self.extended is None or self.fetched_at is None
                or self.fetched_at.tzinfo is None):
            return None
        window = _extended_window(market_date(self.fetched_at))
        if window is None:
            return False                      # a full closure: no venue at all
        pre, post = window
        return pre <= self.fetched_at < post

    @property
    def is_stale(self) -> bool:
        """True when the last extended print is context only rather than a quote.

        Two ways to earn that, and the second was missing. Age is the obvious
        one. The other is that the extended session is shut: the vendor keeps
        ``e`` true and replays the closing print all night, so at 20:30 ET a
        19:59 print was 31 minutes old, under the hour bound, and the dashboard
        drew it as live half an hour after the last venue that could quote it
        had closed.

        And an age that cannot be known is not an age of zero. The price
        :attr:`last` reports is the extended print when there is one and the
        regular price otherwise, so its stamp is ``extended_at`` or
        ``price_at``. When that stamp is missing, or sits more than
        :data:`MAX_CLOCK_AHEAD_S` in the future, the price is stale. Both used
        to answer "fresh", and ``app.py`` notes only a fresh quote into the
        spot vote.

        A quote with no fetch clock at all is not judged (False, as before):
        :func:`parse_quote` always supplies one, so only a hand-built instance
        can lack it. A naive fetch clock cannot be placed, so it is stale.
        """
        if self.fetched_at is None:
            return False
        if self.fetched_at.tzinfo is None:
            return True
        if self.session_is_open is False:
            return True
        stamp = self.extended_at if self.extended is not None else self.price_at
        if stamp is None:
            return True
        age = (self.fetched_at - stamp).total_seconds()
        return age > STALE_AFTER_S or age < -MAX_CLOCK_AHEAD_S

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


def _finite(v) -> float | int | None:
    """A finite JSON number of either sign, or None.

    Not ``isinstance(v, (int, float))``: that admits ``NaN`` (Python's json
    parses it) and ``True`` (a bool is an int), which printed "(nan%)" and
    "+1.00%" for changes the vendor never reported.
    """
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) else None


def _stamp(v) -> dt.datetime | None:
    """Vendor milliseconds since the epoch, timezone-aware on arrival, or None."""
    ms = _finite(v)
    if ms is None or ms <= 0:
        return None
    try:
        # A naive datetime is an error here, not a default to UTC.
        return dt.datetime.fromtimestamp(ms / 1000.0, tz=dt.UTC)
    except (OverflowError, OSError, ValueError):
        return None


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
            ec, ecp = _finite(data.get("ec")), _finite(data.get("ecp"))
            at = _stamp(data.get("ets"))

    return ExtendedQuote(
        symbol=symbol, close=close,
        session=str(data.get("es") or data.get("ms") or "unknown"),
        extended=extended, extended_change=ec, extended_change_pct=ecp,
        extended_at=at, fetched_at=fetched_at,
        price_at=_stamp(data.get("ts")),
    )


@dataclass
class StockAnalysisQuoteClient:
    """Fetches the underlying's quote, including the extended session.

    Never raises to the caller. An absent quote is a missing panel, never a
    failed cycle: this is context, and nothing decides on it.

    Since N1 (26 Nov 2026) the loop asks it only inside the exchange calendar's
    extended session (:func:`quote_ask`); this client does not know the hour and
    answers whatever it is asked.

    A failed request is counted, and after :data:`QUOTE_BREAKER_FAILURES` in a
    row the host is not dialled for :data:`QUOTE_BREAKER_COOLDOWN_S`. One failed
    probe after the cooldown reopens it and one success closes it. The state is
    in memory only, so a restart dials once, which is the right first move.
    """

    timeout_s: float = 10.0
    _client: object = None
    _failures: int = 0
    _open_until: dt.datetime | None = None

    def _http(self):
        if self._client is None:
            import httpx
            self._client = httpx.Client(
                timeout=self.timeout_s, follow_redirects=True,
                headers={"User-Agent": BOT_USER_AGENT})
        return self._client

    def fetch(self, symbol: str = "TSLA", *,
              now: dt.datetime | None = None) -> ExtendedQuote | None:
        at = now or dt.datetime.now(dt.UTC)
        if self._open_until is not None and at < self._open_until:
            return None
        try:
            r = self._http().get(QUOTE_URL.format(symbol=symbol))
            if r.status_code != 200:
                log.info("quote endpoint returned %d", r.status_code)
                self._failed(at)
                return None
            payload = r.json()
        except Exception as exc:
            log.info("no extended quote this cycle: %s", type(exc).__name__)
            self._failed(at)
            return None
        self._failures = 0
        self._open_until = None
        try:
            return parse_quote(payload, symbol=symbol, fetched_at=at)
        except Exception as exc:
            # The host answered; the body is what failed, so it is not counted.
            log.info("unreadable quote body this cycle: %s", type(exc).__name__)
            return None

    def _failed(self, at: dt.datetime) -> None:
        self._failures += 1
        if self._failures >= QUOTE_BREAKER_FAILURES:
            self._open_until = at + dt.timedelta(seconds=QUOTE_BREAKER_COOLDOWN_S)
            log.info("quote breaker open for %.0fs after %d failures",
                     QUOTE_BREAKER_COOLDOWN_S, self._failures)

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None
