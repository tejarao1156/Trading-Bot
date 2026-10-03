"""The risk-free rate, from the Treasury rather than from a constant.

Every pricing call in this system defaulted to ``r = 0.04``. That was a
reasonable placeholder and it is not a measurement. Measured 2026-09-03 the
actual curve was 3.83% at one month and 3.89% at three, so the constant was
about 12 basis points high at the tenors this bot actually trades — small for a
two-week option, and wrong in a way that never corrects itself and quietly
biases every theoretical value in the same direction. Re-checked against the
published file on 2026-09-10: 3.81% at one month, 3.95% at three.

``home.treasury.gov/robots.txt`` is ``User-agent: *`` / ``Allow: /``, verified
2026-09-04 and again 2026-09-10. No key, no terms question, and it is the
primary source rather than a vendor's copy of it.

The rate is matched to the option's own tenor. A zero-day contract and a
forty-five-day contract do not discount at the same rate, and the front of the
curve is where the difference between tenors is largest.

**How much this is worth, measured live.** 2026-09-10, the real Nasdaq book --
``cboe_delayed`` was dead and ``nasdaq_chain`` healthy, so this is the source
the bot is actually using -- 1,989 quotes across 12 expiries, and the 142
contracts 7 to 45 days out and within 5% of spot:

* solved and priced on one rate: the theoretical value reproduces the book's
  own mid to a **median of $0.0000 per contract**, at most $0.0001.
* solved at the measured curve and priced back at the 4.00% constant: a median
  of **$1.6762 per contract**, up to $4.7466 -- pure model error, since the
  model no longer reproduces the mid it was solved from.
* the *level* of the rate, once the two agree: $0.0001 per contract between
  4.00% and 3.81% on the 2026-09-03 capture rebuilt the same way, and not one
  accept/refuse decision or limit tick moved.

So the level of the rate is immaterial to this book, and the **mismatch** is
four orders of magnitude larger than the thing it would be introduced to fix.
Wiring the pricing side alone would therefore have made the live path worse,
not better, because Nasdaq ships no implied volatility and this system solves
its own at whatever rate it is given.

That is why the rate a book was solved at travels *on the snapshot*
(``ChainSnapshot.solved_rates``) and the repricer prices back at that number
rather than asking the curve again. One rate solves and prices a book, and
"never mix sources inside one snapshot" covers the rate as much as the quotes.
The honest summary for an operator is that this dependency buys correctness and
provenance, not money.

**Nothing here happens in the hot loop.** Pricing reads whatever curve is
already in memory; the fetch runs at most twice an Eastern calendar date on a background
thread, and a failure leaves the documented default in place and says so.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import os
import threading
import time
from dataclasses import dataclass

import httpx

from tbot.compute.greeks import DEFAULT_RATE
from tbot.compute.timeto import market_date
from tbot.data.fetch import BOT_USER_AGENT
from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_RATE",
    "MAX_CURVE_AGE_DAYS",
    "RateBasis",
    "TreasuryRates",
    "auto_refresh_allowed",
    "current_rate",
    "describe_rates",
    "get_rates",
    "merge_source",
    "rate_basis",
    "refresh_rates",
    "set_rates",
]

# `DEFAULT_RATE` is defined in `tbot.compute.greeks`, the leaf that does the
# arithmetic, and re-exported here so callers can keep asking the rates module
# for it. Pointing it the other way made pure pricing code import httpx.
MAX_CURVE_AGE_DAYS = 7
"""How old a published curve may be before it stops counting as measured.

The Treasury publishes every business day, and the longest closure this
calendar contains is a four-day weekend, so a curve a week old means the fetch
has been failing rather than that the market was shut. Beyond this the rate is
reported as the default with the reason attached: holding a cached body while
calling it current is the "a 200 response is not health" mistake in another
costume. It is not a switch to a *different* number — the two are 17 basis
points apart — it is a switch to an honest label.
"""

_RETRY_S = 900.0
"""How long to wait before trying again while nothing at all is loaded.

Only applies when there is no curve; a loaded curve waits for the next
publication window. Fifteen minutes against a 60-second cycle is four attempts
an hour, which is a rounding error against the chain and news fetches and still
recovers within a session from a morning outage.
"""

_PUBLICATION_HOUR_ET = 16
"""The Treasury posts the day's curve mid-afternoon Eastern.

A bot that starts at 09:30 fetches and correctly gets *yesterday's* row, which
is the most recent published curve and is what a trader would use. One more
attempt is allowed after this hour so today's row is picked up the same day
rather than tomorrow. Two requests an Eastern calendar date, and never in
the hot path.
"""

_URL = ("https://home.treasury.gov/resource-center/data-chart-center/"
        "interest-rates/daily-treasury-rates.csv/{year}/all")

_BILL_YEARS = 1.0
"""The longest tenor that counts as the front of the curve.

A row is a curve only if it carries at least one point here, in the Treasury
*bill* segment (the 52-week bill is the longest). Nearest-tenor matching means
a row carrying only the thirty-year point would otherwise price a one-week
option at the thirty-year rate and call it measured -- the audit lens produced
exactly that, ``4.60% at 0.019y``, from a row with only ``30 Yr`` filled. The
bound is a year rather than six months because a row with the front blank and
the one-year bill present has always been accepted here and is still a
bill-market rate.
"""

_PLAUSIBLE = (-0.01, 0.25)
"""The band a published par yield must fall in to be read, as a fraction.

Bills have printed at and fractionally below zero, and nothing in the Treasury's
published history of this file approaches 25%. A cell outside it is a unit or
format change -- ``380`` for ``3.80`` read as 380% -- and is dropped as unknown
rather than loaded as a measurement.
"""

# Column heading to tenor in years, as the Treasury names them.
_TENORS: dict[str, float] = {
    "1 Mo": 1 / 12, "1.5 Month": 1.5 / 12, "2 Mo": 2 / 12, "3 Mo": 0.25,
    "4 Mo": 4 / 12, "6 Mo": 0.5, "1 Yr": 1.0, "2 Yr": 2.0, "3 Yr": 3.0,
    "5 Yr": 5.0, "7 Yr": 7.0, "10 Yr": 10.0, "20 Yr": 20.0, "30 Yr": 30.0,
}


@dataclass(frozen=True, slots=True)
class RateBasis:
    """A rate and where it came from. Provenance travels with the number.

    ``source`` is ``"treasury"`` for a published curve point and ``"default"``
    for the documented constant. A modelled price built on the constant must
    never be reported as one built on the measured curve, which is the same
    rule this repository applies to modelled and recorded option prices.
    Downstream, :class:`tbot.compute.repricer.RepricedQuote` carries the same
    two values plus ``"caller"``, for a rate passed in explicitly by a caller
    that this module never saw.
    """

    rate: float
    source: str                 # "treasury" | "default"
    as_of: dt.date | None
    tenor_years: float
    age_days: int | None
    reason: str = ""            # why the default is in use; "" when measured

    @property
    def measured(self) -> bool:
        return self.source == "treasury"

    def describe(self) -> str:
        if self.measured:
            return (f"{self.rate:.2%} at {self.tenor_years:.3f}y, Treasury "
                    f"curve of {self.as_of}")
        why = f" ({self.reason})" if self.reason else ""
        return f"{self.rate:.2%} at {self.tenor_years:.3f}y, stated default{why}"


class TreasuryRates:
    """The daily par yield curve, cached and refreshed at most twice a day.

    A failure returns the default rate rather than raising. A missing rate is
    not a reason to stop pricing, and the fallback is a documented constant
    rather than a zero. This docstring used to say a zero would "overprice
    every call"; measured on this book (372.80 spot, 375 strike, 43 days, 44.5%
    implied) a call is $21.6779 at zero against $22.4895 at 4.00%, so a zero
    **under**prices calls and overprices puts. The direction is written down
    because it was written down backwards, and this bot buys.

    Instances are safe to share across threads. The curve is published by
    swapping in a new dict under a lock, so a reader sees either the old curve
    or the new one and never a half-built one. That is deliberate rather than
    incidental: the last time this repository guessed at what a background
    thread could share with the main one, 44 cycles of history writes failed
    silently. ``httpx.Client`` is documented as thread-safe; SQLite connections
    are not, which is why one is shared here and the other never is.

    **This deliberately does not go through** :class:`tbot.data.fetch.Fetcher`,
    and the deviation is stated rather than hidden. That client's 10-second
    timeout is shorter than this host's measured response -- 19.4 seconds for
    the year file on 2026-09-10 -- and its per-host rate limiter waits, which
    is the one thing a source is never allowed to make this bot do. What the
    breaker is there to prevent is prevented more strictly here: at most two
    requests an Eastern calendar date, none of them on the cycle's critical
    path, and a
    failure that costs nothing but a label. The trade is that the curve does
    not appear in ``/api/health``; the rate's provenance rides on every
    repriced quote instead.
    """

    def __init__(self, *, timeout_s: float = 25.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": BOT_USER_AGENT})
        self._curve: dict[float, float] = {}
        self._as_of: dt.date | None = None
        # The newest published rows, newest first -- at most two, so an instant
        # earlier on the newest row's own date is priced on the row that had
        # already been published -- and the moment this process held them.
        self._curves: list[tuple[dt.date | None, dict[float, float]]] = []
        self._fetched_at: dt.datetime | None = None
        self._lock = threading.Lock()
        self._attempt_key: tuple[dt.date, bool] | None = None
        self._last_attempt: float | None = None
        self._inflight = False

    def close(self) -> None:
        self._client.close()

    @property
    def as_of(self) -> dt.date | None:
        return self._as_of

    @property
    def loaded(self) -> bool:
        return bool(self._curve)

    def refresh(self, *, year: int | None = None) -> bool:
        """Fetch the most recent curve. Returns whether it succeeded.

        The year is the **market's**, not the host's. ``dt.date.today()`` reads
        the process's local clock, and this bot's container sets no TZ, so it
        runs UTC: at 21:00 Eastern on 31 December the UTC date is already
        1 January and the request goes to a year the Treasury has not published
        yet. That file has no rows, ``refresh`` returns False, and every option
        reprices at the 4.00% default for the rest of the evening -- 19bp high
        against the 3.81% one-month rate measured 2026-09-08 -- while the real
        curve sits in the previous year's file.

        The same empty file is also what the market's *own* year looks like
        between 1 January and the Treasury's first posting of it, so a file
        that answers with no usable row is followed by the previous year's.
        """
        y = year or market_date(dt.datetime.now(dt.UTC)).year
        rows = self._fetch_rows(y)
        if rows is None:
            return False
        picked = _pick_curves(rows)
        if not picked:
            # The file answered and carried no usable row. Between 1 January
            # and the first posting of the new year that is the normal state of
            # the market's own year -- the unpublished file answers 200 with no
            # body -- while last year's final curve, a day or two old, sits in
            # the previous file. A host failure (`None` above) is not retried:
            # asking a down host twice buys nothing.
            picked = self._usable_fallback(_pick_curves(
                self._fetch_rows(y - 1) or []))
        if not picked:
            return False
        # Taken after the body arrived: the rows were demonstrably published
        # by now, whatever the Treasury's nominal posting hour says.
        fetched_at = dt.datetime.now(dt.UTC)
        # One swap, under the lock: a reader never sees a half-built curve,
        # and never a curve paired with the wrong date.
        with self._lock:
            self._curves = picked
            self._as_of, self._curve = picked[0]
            self._fetched_at = fetched_at
        return True

    def _usable_fallback(self, picked: list[tuple[dt.date | None,
                                                  dict[float, float]]]
                         ) -> list[tuple[dt.date | None, dict[float, float]]]:
        """The previous year's curves, or ``[]`` when taking them loses.

        The same answering-but-unusable body arrives mid-year too -- a
        transient empty 200 or an HTML maintenance page -- and the fallback
        used to be taken regardless. It replaced a fresh measured curve with
        last December's, which ``basis_for`` then labels the stale default,
        while ``refresh`` reported success and so logged nothing; and at a
        mid-year start the stale curve made ``_curve`` non-empty, disarming the
        fifteen-minute retry for the session. So the fallback is taken only
        when it could be a measurement and displaces nothing newer: dated, no
        older than :data:`MAX_CURVE_AGE_DAYS` against today's market date, and
        no older than the curve already held. Returning ``[]`` makes the
        refresh a failure, which is what it was before the fallback existed:
        the curve held stays, and an empty provider keeps retrying.
        """
        if not picked or picked[0][0] is None:
            return []
        newest = picked[0][0]
        today = market_date(dt.datetime.now(dt.UTC))
        if (today - newest).days > MAX_CURVE_AGE_DAYS:
            return []
        with self._lock:
            held = self._as_of
        if held is not None and newest < held:
            return []
        return picked

    def _fetch_rows(self, year: int) -> list[dict] | None:
        """The year file's rows, or ``None`` when the host did not answer."""
        try:
            resp = self._client.get(
                _URL.format(year=year),
                params={"type": "daily_treasury_yield_curve",
                        "field_tdr_date_value": str(year), "_format": "csv"})
            if resp.status_code != 200:
                return None
            return list(csv.DictReader(io.StringIO(resp.text)))
        except (httpx.HTTPError, csv.Error, UnicodeDecodeError):
            return None

    def rate_for(self, years: float) -> float:
        """The rate at the option's own tenor, or the default if none loaded.

        Nearest tenor rather than interpolated. The curve's own points are
        already coarse at the front — one month, then two — and interpolating
        between them would imply a precision the published data does not carry.
        """
        return self.basis_for(years).rate

    def basis_for(self, years: float, *,
                  now: dt.datetime | None = None) -> RateBasis:
        """The rate at this tenor **and** where it came from.

        Four ways this refuses the loaded curve and says the default instead,
        each of them a labelling decision rather than a change of number:

        * nothing loaded at all;
        * a curve that carries **no date**. ``refresh`` leaves ``as_of`` unset
          when the ``Date`` column is missing or unparseable, which is exactly
          the failure mode where the Treasury has changed its file format. An
          undated curve used to skip both gates below and be reported as
          measured: unknown vintage read as fresh, which is "unknown is not
          zero" inverted. A rate whose age cannot be checked is not a
          measurement this system will stand behind;
        * a curve older than :data:`MAX_CURVE_AGE_DAYS`, which means the fetch
          has been failing rather than that the market was closed;
        * a curve published *after* the instant being priced. A backtest or a
          replay may only read what had already been published, and today's
          curve in last month's session is a leak of the future, however small
          the number. "Published" is the Treasury's posting hour on the
          curve's own date, or the moment this process held it if that was
          earlier; before it, the previous row the same fetch carried is used,
          which is the curve the bot was actually pricing on at that instant.
        """
        t = max(years, 0.0)
        with self._lock:
            curves, fetched_at = self._curves, self._fetched_at
        if not curves:
            return RateBasis(DEFAULT_RATE, "default", None, t, None,
                             "no curve loaded")
        newest = curves[0][0]
        if newest is None:
            return RateBasis(DEFAULT_RATE, "default", None, t, None,
                             "the curve carries no date, so its age cannot be "
                             "checked")
        at = now or dt.datetime.now(dt.UTC)
        today = market_date(at)                 # a naive `at` raises here
        # The newest row that had been published at `at`. Counting calendar
        # days alone handed a curve posted at 16:00 on D to 09:35 on D -- a
        # replay or research run that evening -- and labelled it measured.
        as_of, curve = next(
            ((d, c) for d, c in curves
             if d is not None and at >= _available_from(d, fetched_at)),
            curves[0])
        age = (today - as_of).days
        if age < 0 or at < _available_from(as_of, fetched_at):
            # The calendar check stays on its own: a host clock behind the
            # curve's date would otherwise let `fetched_at` vouch for a curve
            # dated in the priced instant's future.
            return RateBasis(DEFAULT_RATE, "default", as_of, t, age,
                             f"the {as_of} curve postdates the instant "
                             f"being priced")
        if age > MAX_CURVE_AGE_DAYS:
            return RateBasis(DEFAULT_RATE, "default", as_of, t, age,
                             f"stale: the curve is {age} days old, past "
                             f"the {MAX_CURVE_AGE_DAYS}-day limit")
        nearest = min(curve, key=lambda k: abs(k - t))
        return RateBasis(curve[nearest], "treasury", as_of, t, age)

    # ---------------------------------------------------------------- fetching
    def _claim_attempt(self, now: dt.datetime) -> bool:
        """Whether this caller may fetch, and mark the attempt if so.

        Throttling lives here rather than in the caller because every caller is
        a 60-second loop. The key is the Eastern calendar date plus whether the
        Treasury's publication hour has passed, so a session asks twice: once
        at start-up for the most recent published curve, once after the close
        for today's.

        Deliberately the *calendar* date and not the session date. A bot
        started on a Saturday still needs Friday's curve, so it must be allowed
        to ask; the cost of that choice is that a weekend or a holiday spends
        the same two requests a trading day does, which against ``Allow: /``
        and no crawl-delay is nothing. Saying "twice a market date" would have
        been the tidier claim and the false one.
        """
        key = (market_date(now), now.astimezone(ET).hour >= _PUBLICATION_HOUR_ET)
        with self._lock:
            if self._inflight:
                return False
            due = self._attempt_key != key or (
                not self._curve
                and (self._last_attempt is None
                     or time.monotonic() - self._last_attempt >= _RETRY_S))
            if not due:
                return False
            self._attempt_key = key
            self._last_attempt = time.monotonic()
            self._inflight = True
            return True

    def _release(self) -> None:
        with self._lock:
            self._inflight = False

    def ensure_fresh(self, *, now: dt.datetime | None = None,
                     blocking: bool = False, spawn=None) -> bool:
        """Fetch if one is due, without ever making the caller wait for it.

        Returns whether a curve is loaded when this returns. The default hands
        the request to a daemon thread: a slow host must be honoured by not
        asking, never by waiting, which this repository learned when a
        ``Crawl-delay`` served with ``time.sleep`` took 8 of 22 live cycles to
        601 seconds against a 60-second budget.

        ``blocking`` is for start-up and for scripts, where waiting once is
        exactly right. ``spawn`` is an injection point for tests.
        """
        at = now or dt.datetime.now(dt.UTC)
        if not self._claim_attempt(at):
            return self.loaded

        def run() -> bool:
            try:
                ok = self.refresh(year=market_date(at).year)
            except Exception:                      # a cycle never raises
                log.exception("the Treasury refresh raised")
                ok = False
            finally:
                self._release()
            if not ok:
                log.warning("no Treasury curve: pricing at the %.2f%% default",
                            DEFAULT_RATE * 100)
            return ok

        if blocking:
            return run()
        try:
            (spawn or _spawn)(run)
        except Exception:
            # `_inflight` is claimed before the spawn and cleared only inside
            # `run`'s `finally`, so a spawn that never runs used to latch the
            # refresh off for the life of the process -- silently, since
            # nothing raised anywhere a cycle would notice and the curve is not
            # in `/api/health`. CPython raises `RuntimeError: can't start new
            # thread` under thread exhaustion and at interpreter shutdown, and
            # these are daemon threads. The exception also escaped into
            # `rate_basis`, which runs inside `reprice`, so a failed spawn
            # raised out of a pricing call. A cycle never raises.
            log.exception("could not spawn the Treasury refresh; pricing "
                          "stays on the %.2f%% default", DEFAULT_RATE * 100)
            self._release()
        return self.loaded

    def describe(self) -> str:
        # Read under the lock like every other reader: the refresh thread
        # swaps `_curve` and `_as_of` together, and reading them outside it is
        # how a line ends up pairing one day's rates with another day's date.
        with self._lock:
            curve, as_of = self._curve, self._as_of
        if not curve:
            return f"no curve loaded; using the {DEFAULT_RATE:.2%} default"
        front = self.basis_for(1 / 12)
        if not front.measured:
            return f"curve of {as_of} unusable: {front.reason}"
        return (f"Treasury curve {as_of}: {front.rate:.2%} at one month, "
                f"{self.basis_for(1.0).rate:.2%} at one year")


def _parse_curve(row: dict) -> dict[float, float]:
    """One row's tenors, dropping blank, unparseable and implausible cells."""
    curve: dict[float, float] = {}
    lo, hi = _PLAUSIBLE
    for label, years in _TENORS.items():
        raw = (row.get(label) or "").strip()
        if not raw:
            continue
        try:
            value = float(raw) / 100.0
        except ValueError:
            continue
        if lo <= value <= hi:
            curve[years] = value
    return curve


def _pick_curves(rows: list[dict]) -> list[tuple[dt.date | None,
                                                   dict[float, float]]]:
    """The newest two dated curves, newest first, from a year file's rows.

    By the ``Date`` column rather than by position: the file is served
    newest-first today, and "first row wins" would load the oldest curve of
    the year the day that ordering changes. A row counts only if it carries a
    bill-segment tenor (:data:`_BILL_YEARS`). When no row carries a parseable
    date, the first usable row is returned undated, exactly as before, and
    ``basis_for`` refuses to call it measured.
    """
    dated: dict[dt.date, dict[float, float]] = {}
    undated: dict[float, float] | None = None
    for row in rows:
        curve = _parse_curve(row)
        if not curve or min(curve) > _BILL_YEARS:
            continue
        try:
            as_of = dt.datetime.strptime(row["Date"], "%m/%d/%Y").date()
        except (KeyError, TypeError, ValueError):
            if undated is None:
                undated = curve
            continue
        dated.setdefault(as_of, curve)
    if dated:
        return [(d, dated[d]) for d in sorted(dated, reverse=True)[:2]]
    return [(None, undated)] if undated is not None else []


def _available_from(as_of: dt.date, fetched_at: dt.datetime | None) -> dt.datetime:
    """The first instant a curve dated ``as_of`` may be read at.

    The Treasury's posting hour on that date, or the moment this process held
    the curve if that was earlier: a curve in hand at 09:50 had demonstrably
    been published by 09:50. The live path always prices at or after its own
    fetch, so this never moves it off the curve it holds.
    """
    posted = dt.datetime.combine(as_of, dt.time(_PUBLICATION_HOUR_ET),
                                 tzinfo=ET)
    return posted if fetched_at is None else min(posted, fetched_at)


def _spawn(fn) -> None:
    threading.Thread(target=fn, daemon=True, name="tbot-rates").start()


# --------------------------------------------------------------------------
# The process-wide provider.
#
# One bot, one curve, following the precedent of the learned source weights and
# the news replay cache. It exists so that the pricing default -- what every
# caller in `app.py` uses, since not one of them passes `r` -- is the measured
# rate rather than a constant. A component that is built, tested and never
# called is not a feature, and that is precisely what this module was.
# --------------------------------------------------------------------------

_provider_lock = threading.Lock()
_provider: TreasuryRates | None = None
_explicit_refresh_seen = False
_lazy_warned = False


def _warn_if_only_the_lazy_path_is_wiring_this() -> None:
    """Say once, loudly, when a pricing call is the only thing refreshing."""
    global _lazy_warned
    if _explicit_refresh_seen or _lazy_warned:
        return
    _lazy_warned = True
    log.warning(
        "the risk-free curve is being refreshed lazily from a pricing call: "
        "nothing has called refresh_rates(). Pricing is correct either way, "
        "but the declared wiring is one refresh_rates(now=at) per cycle in "
        "Application.run_once")


def get_rates() -> TreasuryRates:
    """The process-wide provider, created on first use."""
    global _provider
    with _provider_lock:
        if _provider is None:
            _provider = TreasuryRates()
        return _provider


def set_rates(rates: TreasuryRates | None) -> None:
    """Replace the process-wide provider. For start-up wiring and for tests.

    The provider being replaced owns an ``httpx.Client``, so it is closed on
    the way out unless it is the very object being installed. Without this the
    suite leaked one open client per test that swapped the provider.
    """
    global _provider
    with _provider_lock:
        old, _provider = _provider, rates
    if old is not None and old is not rates:
        try:
            old.close()
        except Exception:                          # nothing here may raise
            log.debug("closing the replaced rates provider failed",
                      exc_info=True)


def auto_refresh_allowed() -> bool:
    """Whether this process may fetch the curve at all, unasked.

    Off under pytest, because the suite's standing rule is that no test reaches
    a third party unless the operator asked for one -- and the whole point of
    this wiring is that it works with no caller, which would otherwise mean
    every test that prices a contract calls the Treasury. Off when
    ``TBOT_RATES_AUTOREFRESH`` is false, which pins the bot to the documented
    default. A caller that means it passes ``force=True``.
    """
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return os.environ.get("TBOT_RATES_AUTOREFRESH", "true").strip().lower() \
        not in ("0", "false", "no", "off")


def refresh_rates(*, now: dt.datetime | None = None, blocking: bool = False,
                  spawn=None, force: bool = False) -> bool:
    """Refresh the process-wide curve if one is due. Never raises, never waits.

    Safe to call on every cycle -- it fetches at most twice an Eastern calendar
    date, and
    it is inert wherever :func:`auto_refresh_allowed` says this process may not
    reach the Treasury, so a cycle test does not become a live request. Pass
    ``force=True`` from a script or a test that means it, and ``blocking=True``
    where waiting once is right: the host is slow, measured at 19.4 seconds for
    the file on 2026-09-10, which is why nothing in the loop waits on it.
    """
    global _explicit_refresh_seen
    _explicit_refresh_seen = True
    if not force and not auto_refresh_allowed():
        return get_rates().loaded
    return get_rates().ensure_fresh(now=now, blocking=blocking, spawn=spawn)


def rate_basis(years: float, *, now: dt.datetime | None = None) -> RateBasis:
    """The rate for this tenor, with its provenance. The wiring's entry point.

    ``now`` is the instant being priced, and it gates the curve rather than
    triggering anything: a backtest passing a historical instant will not be
    handed a curve published after it. The background refresh is keyed off the
    wall clock, not off ``now``, so replaying an old session cannot make the
    bot fetch anything.

    The refresh behind this call is a **safety net, not the declared wiring**.
    The declared wiring is one ``refresh_rates(now=at)`` per cycle in
    ``Application.run_once``, where the call path is visible from the entry
    point; this exists so that a bot whose entry point has not been wired
    prices at a measured curve rather than at a constant, which is the exact
    failure this module was. When it is the only thing refreshing the curve it
    says so, once, at WARNING -- a lazy side effect inside a pricing function
    is not something to discover from a diff.
    """
    provider = get_rates()
    if auto_refresh_allowed():
        _warn_if_only_the_lazy_path_is_wiring_this()
        provider.ensure_fresh()
    return provider.basis_for(years, now=now)


def merge_source(seen: str | None, source: str) -> str:
    """Fold one more rate's provenance into a book's. ``None`` seeds it.

    A book resolves its rate expiry by expiry, and the curve is published from
    a background thread, so the resolution can straddle the moment it loads:
    the first expiry on the documented default, the second on the measured
    curve. That is two sources inside one snapshot, which is the mistake two
    providers disagreeing about a day's volume by a factor of three taught this
    repository not to let happen quietly. It is rare -- the window is the
    microseconds between two dictionary lookups -- and it is not silent. The
    book says ``"mixed"`` rather than picking whichever source it saw last.
    """
    return source if seen is None or seen == source else "mixed"


def current_rate(years: float, *, now: dt.datetime | None = None) -> float:
    """The rate for this tenor. The measured curve, or the stated default."""
    return rate_basis(years, now=now).rate


def describe_rates() -> str:
    """One line for the log and the dashboard: which rate, and from where."""
    return get_rates().describe()
