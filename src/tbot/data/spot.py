"""A real-time underlying price, rotated across sources so none is hammered.

The option book is fifteen minutes old and no free source fixes that -- measured
across four that look independent and are one: Cboe, Nasdaq, Yahoo and
optionsprofitcalculator all serve the same delayed OPRA feed, 2,338 call bids
compared byte for byte with a median difference of **$0.0000** and
``data_source: 'c0'`` printed in the last one's own payload.

The *underlying* is a different matter. It is free, it is genuinely real-time,
and it is what :mod:`tbot.compute.freshmark` corrects the delayed book against.
So this module exists to make that one input as reliable as the rest of the
system: several providers, each asked rarely, each checked against the others.

**Rotation, not redundancy theatre.** One source is asked per cycle, in turn.
With three sources on a sixty-second loop each host sees one request every three
minutes -- far inside any published limit, and far from the behaviour that got
this project 429'd off Yahoo on 2026-09-04 and kept it off. Every source's last
reading is kept, so the consensus is still computed from all of them; only the
*asking* rotates.

**Agreement is the check, and it is the point.** ``freshmark`` refuses to correct
a mark when two spot sources disagree by more than $0.75, because the correction
is measured to be worse than doing nothing past that. Two sources can only
disagree; three can outvote a bad tick. The consensus is the **median**, which
needs two sources to be wrong in the same direction before it moves, rather than
the mean, which one bad print drags.

**Permission is decided per source, before it is added, and recorded here.**

* ``stockanalysis.com`` -- ``robots.txt`` disallows only ``/e/`` and ``/p/``;
  ``/api/`` is permitted. Measured 2026-09-09: 899 requests, **0 failures**,
  vendor-stamp age p50 4.87s / p90 9.99s, agreeing with an independent real-time
  reading to a median of **-$0.010**. On by default.
* ``api.nasdaq.com`` -- publishes a blanket ``User-agent: * / Disallow: /``,
  the same prohibition that disables every Yahoo source in this repository. Its
  own comment says the intent is to stop *search-engine indexing of API
  endpoints* rather than API use, and ``www.nasdaq.com`` separately permits most
  of the site, so the position is arguable and **unresolved**. The standing rule
  is disable by default, so both Nasdaq readers here are **off** unless
  ``TBOT_ALLOW_NASDAQ`` is set -- exactly the shape of the existing
  ``TBOT_ALLOW_YAHOO`` gate. Deciding it is an operator call, not this module's.
* ``quote.cnbc.com`` and ``api.twelvedata.com`` -- blanket ``Disallow: /``.
  Not included at all; there is no flag for them.

* ``hermes.pyth.network`` -- **serves no robots.txt at all** (404, checked
  2026-09-14 before the source was added), and its public site publishes
  ``User-agent: * / Allow: /``. Access is by an issued key rather than by
  crawling: without an ``Authorization: Bearer`` header the endpoint answers
  **401**. Clean, and it is what lets this bot stop depending on the Nasdaq
  reader above. Measured the same night over 13 polls: the publish stamp was a
  median **0.49-0.56s** old, worst 1.09s, with a distinct ``publish_time`` on
  every single poll -- ten times fresher than any other source here.

**Pyth states its own error bars, and they are used.** Every Pyth price ships a
``conf`` -- the aggregate's own confidence band -- and a widening band is the
publisher saying its contributors no longer agree. Discarding it and keeping the
midpoint would be "unknown is not zero" run backwards: reporting a number as
certain because the uncertainty was dropped before anyone looked. So a band
wider than :data:`MAX_PYTH_CONF` means the reading does **not vote** at all. It
is not turned into a wider price -- a range is not a print, and voting the edge
of one would invent a trade.

**A fresh stamp is not a fresh trade.** Pyth ticks through the night: measured
at 02:07 Eastern, twelve consecutive polls carried twelve different
``publish_time`` values and *the same price to four decimals*. The feed's own
schedule says 0930-1600 and the feed ignores it. So nothing here gates on the
clock -- the band is the guide, and the refusal that matters for a frozen option
book outside the session is :func:`tbot.compute.freshmark.refusal_reason`, which
will not correct a book that stopped trading whatever the underlying does.

**Never raises, and absent is absent.** A source that fails returns ``None`` and
is simply not in the vote. A consensus of one source is still a consensus and
says so, because one reading is not corroborated and
:func:`tbot.compute.freshmark.shift_marks` must be able to tell the difference --
an uncorroborated spot is refused there rather than trusted.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import os
import statistics
from dataclasses import dataclass, field

from tbot.compute.freshmark import MAX_SPOT_DISAGREEMENT

log = logging.getLogger(__name__)

__all__ = [
    "MAX_PYTH_CONF",
    "MAX_PYTH_STAMP_AGE_S",
    "MAX_READING_AGE_S",
    "MIN_POLL_INTERVAL_S",
    "PYTH_BREAKER_COOLDOWN_S",
    "PYTH_BREAKER_FAILURES",
    "PYTH_FEEDS_URL",
    "PYTH_HERMES_URL",
    "PYTH_SYMBOL",
    "PYTH_TSLA_FEED_ID",
    "PythQuote",
    "PythSpotClient",
    "RotatingSpot",
    "SpotReading",
    "nasdaq_allowed",
    "parse_pyth",
    "pyth_key",
    "pyth_source",
]

MIN_POLL_INTERVAL_S = 120.0
"""Seconds that must pass before the *same* source is asked again.

The operator's decision, not a measurement: Pyth's bandwidth is limited and the
quota has to last the session. Rotation alone asks one source per cycle, so with
Pyth as the only keyed source a 60-second loop asks it once a cycle -- about 390
times across a 6.5-hour session. At 120 seconds that is about 195, and the
default is this number for exactly that reason.

Honoured by **not asking**, never by waiting. A source that is not yet due is
skipped and the next one in rotation is tried, so a cycle still gets a reading
where one is available. This project has already paid for the other reading of
"honour the interval": a ``Crawl-delay: 600`` obeyed with ``time.sleep`` stopped
the whole trading loop for ten minutes, 8 of 22 live cycles took 601 seconds
against a 60-second budget, and the dashboard reported the bot as not running.

Overridable per deployment through ``spot_poll_min_interval_s`` in
:data:`tbot.config.DEFAULTS`, which also gives it a ``TBOT_*`` override.
"""

MAX_READING_AGE_S = 300.0
"""How old a source's last reading may be and still join the vote.

This has to outlive the poll gate above, or a source would age out of the vote
before it was next allowed to speak, and gating the *asking* would silently gate
the *voting* too. The arithmetic, for the loop this runs in:

* :data:`MIN_POLL_INTERVAL_S` is 120s and ``cycle_seconds`` is 60. A source
  becomes due 120s after its last ask and is asked at the first cycle at or
  after that, so a cycle landing at 119s finds it not due and the next one asks
  at 179s: **120 + one cycle = 180s** in the worst alignment.
* One ask per cycle, so with ``N`` sources in the rotation a due source can wait
  another cycle behind one of its peers: **120 + N x 60**, which is 240s at the
  two sources this deployment can configure.
* 300s leaves one further cycle of margin on that 240.

Five minutes was three before the gate existed, when rotation alone meant a
source was asked every N cycles. What it still means is unchanged: a reading
older than this is a source that has failed its turn rather than one waiting for
it, and a stale price voting against fresh ones is the opposite of what the
agreement check is for. A source whose fetch *fails* is retried 120s later and
its previous reading is by then 240-360s old, so it drops out -- which is the
gate working, not the schedule breaking it.
"""


PYTH_HERMES_URL = "https://hermes.pyth.network/v2/updates/price/latest"
PYTH_FEEDS_URL = "https://hermes.pyth.network/v2/price_feeds"

PYTH_SYMBOL = "Equity.US.TSLA/USD"
"""The *stock*, not the 24/7 index.

``/v2/price_feeds?query=TSLA&asset_type=equity`` returns two feeds. The other is
``Equity.Index.TSLA/USD``, "PYTH PRICE IN USD FOR TSLA 24/7", which is a
different product with a different price. Matching on the substring "TSLA"
would take whichever the endpoint happened to list first.
"""

PYTH_TSLA_FEED_ID = (
    "16dad506d7db8da01c87581c87ca897a012a153557d4d578c3b9c9e1bc0632f1"
)
"""Resolved from :data:`PYTH_SYMBOL` against the live endpoint on 2026-09-14.

Pinned as the fallback rather than as the answer: :class:`PythSpotClient`
re-resolves the symbol once per process and only keeps this id when the lookup
fails or matches nothing. Hardcoding an id with no way to re-resolve it is how a
source quietly starts pricing the wrong instrument.
"""

MAX_PYTH_CONF = MAX_SPOT_DISAGREEMENT / 2.0
"""Dollars of published confidence band above which the reading does not vote.

Derived, not chosen. :data:`tbot.compute.freshmark.MAX_SPOT_DISAGREEMENT` is the
**measured** point -- $0.75 -- at which spot error makes correcting a mark worse
than leaving it stale. Corroboration takes two sources, so a single source whose
*own* stated uncertainty already consumes half that budget cannot be the one
certifying the other: whatever the two prices do, the pair is already at the
edge of the band where the correction stops paying.

Measured 2026-09-14 over 13 readings: $0.0300 to $0.1150, 2.5 bp of price. That
is three to twelve times inside this gate, so it excludes nothing normal -- and
it fires exactly when Pyth's own contributors stop agreeing, which is the moment
the tick deserves to be distrusted.
"""

MAX_PYTH_STAMP_AGE_S = 30.0
"""How far the vendor's publish stamp may be from our clock, either way.

Measured: age p50 0.56s, max 1.09s across 12 polls, with a fresh
``publish_time`` on every one. Thirty seconds is ~27x the worst observed, so it
fires only when the feed has genuinely stopped -- or when one of the two clocks
is wrong, which is equally disqualifying. Symmetric because a stamp *ahead* of
our clock by minutes is not freshness, it is a clock nobody may price against.

Note what this does **not** do: it does not detect the overnight replay, because
there is nothing to detect -- the stamp really is fresh while the price has not
moved since the close. See the module docstring.
"""

PYTH_BREAKER_FAILURES = 3
PYTH_BREAKER_COOLDOWN_S = 300.0
"""The per-host breaker, in the smallest form this one source needs.

Every network call has a timeout and a per-host breaker. Rotation already keeps
the request rate at one per cycle, so this is not about politeness volume: it is
so a dead or angry host cannot spend the cycle budget on a call that is going to
fail, three cycles running and then every cycle after.
"""


def nasdaq_allowed(env: dict | None = None) -> bool:
    """Whether the operator has opted in to a host that says ``Disallow: /``.

    Default **False**. See the module docstring: the prohibition is real, its
    stated intent is arguably about indexing rather than API use, and the
    standing rule resolves that ambiguity by disabling.
    """
    raw = (env or os.environ).get("TBOT_ALLOW_NASDAQ", "")
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True, slots=True)
class SpotReading:
    """One source's most recent answer, with where and when it came from."""

    price: float
    source: str
    at: dt.datetime
    """When *this process* received it. Not the vendor's stamp: a vendor clock
    is what the whole freshness problem was, and this is only used to decide
    whether the reading is too old to vote."""

    conf: float | None = None
    """The source's own published error bar in dollars, or ``None``.

    ``None`` means the source publishes no band -- stockanalysis does not -- and
    that is *unknown*, not zero. Recording 0.0 would claim a vendor asserted
    perfect certainty it never asserted, which is the same defect as reading
    Yahoo's absent bid size as a size of zero.
    """

    def age_s(self, now: dt.datetime) -> float:
        return max(0.0, (now - self.at).total_seconds())


@dataclass
class RotatingSpot:
    """Several real-time spot sources, asked one at a time, voting together."""

    sources: list[tuple[str, object]] = field(default_factory=list)
    """``(name, callable)`` pairs. The callable returns a price or ``None`` and
    must not raise; this class defends against it anyway.

    It may instead return an object carrying ``.price`` and ``.conf`` -- what
    :class:`PythSpotClient` returns -- so a source that measures its own error
    can state it rather than have it dropped on the way in.
    """

    min_interval_s: float = MIN_POLL_INTERVAL_S
    """Seconds before the *same* source may be asked again. See
    :data:`MIN_POLL_INTERVAL_S` for why it exists and what the default costs."""

    _last: dict[str, SpotReading] = field(default_factory=dict)
    _asked: dict[str, dt.datetime] = field(default_factory=dict)
    """When each source was last *asked*, which is not when it last answered.

    The budget this gate spends is requests, so a request that failed, that the
    breaker declined to make, or that came back unusable still counts. Keying it
    off the last successful reading instead would let a failing host be
    hammered every cycle -- precisely the host least able to take it.
    """

    _turn: int = 0

    def due(self, name: str, now: dt.datetime) -> bool:
        """Whether ``name`` may be asked again yet. A source never asked is."""
        last = self._asked.get(name)
        if last is None:
            return True
        return (now - last).total_seconds() >= self.min_interval_s

    def poll(self, now: dt.datetime) -> SpotReading | None:
        """Ask at most one source -- the next in rotation that is due.

        One call per cycle is the whole point. Asking every source every minute
        is what a rate limiter exists to stop, and the 429 that removed Yahoo
        from this project is what it looks like when you lose that argument.

        :data:`MIN_POLL_INTERVAL_S` narrows that further, per source. A source
        that is not yet due is **skipped and the next one tried**, never waited
        on: a cycle that could have had a reading from another host must not
        come back empty because one host is on a timer, and a ``time.sleep``
        that honoured an interval by blocking once cost this bot ten minutes a
        cycle. When nothing is due the poll simply asks nobody, and every
        source's last reading keeps voting -- which is what
        :data:`MAX_READING_AGE_S` is sized for.
        """
        if not self.sources:
            return None
        n = len(self.sources)
        for offset in range(n):
            index = (self._turn + offset) % n
            name, fetch = self.sources[index]
            if not self.due(name, now):
                continue
            # The turn advances past the source actually asked, so a skipped
            # one keeps its place at the front of the queue and is taken the
            # moment it comes due rather than losing its slot to the rotation.
            self._turn = index + 1
            # Recorded before the call, not after: a request that raises, times
            # out or is refused by the breaker has still been made, or has still
            # cost the decision not to make it, and either way the next one is
            # not due any sooner.
            self._asked[name] = now
            try:
                answer = fetch()
            except Exception as exc:
                log.info("spot source %s failed: %s", name, type(exc).__name__)
                return None
            if answer is None:
                return None
            # A bare price, or an answer that carries its own band. `getattr`
            # rather than a type check so any source able to state its
            # uncertainty can.
            return self._record(name, getattr(answer, "price", answer), now,
                                conf=getattr(answer, "conf", None))
        log.debug("no spot source is due this cycle; the last readings stand")
        return None

    def note(self, name: str, price: object, now: dt.datetime, *,
             conf: float | None = None) -> SpotReading | None:
        """Record a reading this process already holds, without asking anybody.

        The dashboard fetches the stockanalysis quote every cycle for its own
        panel. Adding that host to :attr:`sources` would ask it a *second* time
        for a price already in memory -- more requests for no more information,
        from the project that has already been 429'd off a vendor for exactly
        that behaviour. Rotation is about asking; this is a reading that costs
        no ask at all.

        Validated exactly like a polled one: the caller does not get to smuggle
        a zero in through the side door.
        """
        return self._record(name, price, now, conf=conf)

    def _record(self, name: str, price: object, now: dt.datetime, *,
                conf: float | None) -> SpotReading | None:
        try:
            price = float(price)
        except (TypeError, ValueError):
            return None
        if price <= 0 or not math.isfinite(price):
            # Unknown is not zero, and a non-finite price is not a price.
            log.info("spot source %s returned an unusable price", name)
            return None
        try:
            band = None if conf is None else float(conf)
        except (TypeError, ValueError):
            band = None
        if band is not None and (not math.isfinite(band) or band < 0):
            band = None
        reading = SpotReading(price=price, source=name, at=now, conf=band)
        self._last[name] = reading
        return reading

    def fresh(self, now: dt.datetime) -> list[SpotReading]:
        """Every reading young enough to vote, newest first."""
        out = [r for r in self._last.values()
               if r.age_s(now) <= MAX_READING_AGE_S]
        return sorted(out, key=lambda r: r.at, reverse=True)

    def consensus(self, now: dt.datetime) -> float | None:
        """The median of the fresh readings, or ``None`` when there are none.

        Median rather than mean: one source printing a bad tick moves a mean
        immediately and cannot move a median of three at all. That is the whole
        reason to have a third source.
        """
        vals = [r.price for r in self.fresh(now)]
        return statistics.median(vals) if vals else None

    def disagreement(self, now: dt.datetime) -> float | None:
        """Widest gap between fresh sources, or ``None`` if fewer than two.

        ``None`` means *uncorroborated*, which is not the same as *agreeing*.
        `freshmark` refuses to correct on an uncorroborated spot, so this must
        never report 0.0 for a single source -- that would be a measurement
        nobody made, and it would switch the correction on with no second
        opinion behind it.
        """
        vals = [r.price for r in self.fresh(now)]
        return (max(vals) - min(vals)) if len(vals) >= 2 else None

    def gap_against(self, price: float | None,
                    now: dt.datetime) -> float | None:
        """Widest gap between an outside price and the fresh readings.

        This is what :func:`tbot.compute.freshmark.shift_marks` actually wants.
        The number the correction moves *towards* is the chain snapshot's own
        underlying -- the same vendor as the book, so nothing is mixed inside
        the snapshot -- and what this class supplies is the independent second
        opinion that decides whether that number may be trusted at all.

        Widest, not nearest: a corroboration check that quotes its friendliest
        source is not a check.

        ``None`` means *uncorroborated* -- no fresh source, or no usable price
        to compare -- and never 0.0, for the same reason
        :meth:`disagreement` never reports 0.0 for one source. An absent input
        and perfect agreement must not look the same to the guard that reads
        them.
        """
        if price is None:
            return None
        try:
            price = float(price)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(price) or price <= 0:
            return None
        vals = [r.price for r in self.fresh(now)]
        return max(abs(price - v) for v in vals) if vals else None

    def describe(self, now: dt.datetime) -> str:
        """One line for the log and the dashboard."""
        rs = self.fresh(now)
        if not rs:
            return "no live spot from any source"
        gap = self.disagreement(now)
        # The band is shown where a source publishes one. A source's stated
        # uncertainty is part of its reading, and an operator reading a price
        # without it is reading a number that looks more certain than it is.
        # Four decimals, because rounded to cents a $0.0049 band and a $0.0000
        # one print identically and the difference is the entire point.
        names = ", ".join(
            f"{r.source} ${r.price:,.2f}"
            + (f" +/-${r.conf:.4f}" if r.conf is not None else "")
            for r in rs)
        if gap is None:
            return f"{names} (uncorroborated, one source)"
        return f"{names} (agree to ${gap:.2f})"


# --------------------------------------------------------------------- Pyth
#
# The permitted real-time source, and the one that lets this bot stop depending
# on a host that says `Disallow: /`. Everything below is measured against the
# live endpoint on 2026-09-14; the numbers are in the module docstring and in
# `tests/test_pyth_spot.py`, which pins the exact payload that was returned.


def pyth_key(env: dict | None = None) -> str | None:
    """The issued Hermes key, or ``None`` when the operator has not set one.

    ``PYTH`` is the name in this deployment's ``.env``; ``PYTH_API_KEY`` is
    accepted because it is the name anyone would guess. Absent is absent: an
    unkeyed deployment loses corroboration, and therefore loses the mark
    correction, which is a stated degraded mode rather than a crash.

    The value is never logged, printed or put in a URL. It is a bearer
    credential and it travels in a header only.
    """
    src = env if env is not None else os.environ
    for name in ("PYTH", "PYTH_API_KEY"):
        raw = src.get(name)
        if raw is None:
            continue
        val = str(raw).strip()
        if val:
            return val
    return None


@dataclass(frozen=True, slots=True)
class PythQuote:
    """One Pyth reading: a price, the publisher's own error bar, and a stamp."""

    price: float
    conf: float
    """The aggregate's published confidence band, in dollars. Never ``None``
    here -- a reading whose band is missing or non-positive is refused in
    :func:`parse_pyth` rather than carried as certain."""

    at: dt.datetime
    """The vendor's ``publish_time``, timezone-aware. Used only to check the
    feed is still moving; the reading's own age in the vote is measured from
    when *this process* received it."""

    feed_id: str
    """Which instrument this is. Provenance travels with the number, and the
    endpoint serves a second TSLA feed that is not the stock."""

    def stamp_age_s(self, now: dt.datetime) -> float:
        """Signed seconds between our clock and the vendor's stamp.

        Signed deliberately: a stamp *ahead* of us is a broken clock, not a
        fresh print, and clamping it at zero would hide that.
        """
        return (now - self.at).total_seconds()

    def describe(self) -> str:
        return (f"pyth ${self.price:,.2f} +/-${self.conf:.4f} "
                f"at {self.at:%H:%M:%S}Z")


def _scaled(value: object, expo: object) -> float | None:
    """Pyth ships an integer mantissa and an exponent. Neither alone is a price.

    Reading ``"36049500"`` as dollars makes TSLA $36 million; the ``expo`` of
    ``-5`` is where the point goes. Division by an exact power of ten rather
    than multiplication by ``1e-5``: the divisor is exact in binary floating
    point and the multiplier is not.
    """
    try:
        mantissa = int(str(value).strip())
        e = int(expo)
    except (TypeError, ValueError):
        return None
    if abs(e) > 18:
        return None
    return mantissa / (10 ** -e) if e <= 0 else float(mantissa * (10 ** e))


def _same_feed(a: object, b: object) -> bool:
    """Feed ids compared as ids: case and a ``0x`` prefix are not differences."""
    def norm(x: object) -> str:
        return str(x or "").strip().lower().removeprefix("0x")
    left, right = norm(a), norm(b)
    return bool(left) and left == right


def parse_pyth(payload: object, *, feed_id: str) -> PythQuote | None:
    """Read one Hermes ``/v2/updates/price/latest`` body. ``None`` if unusable.

    Refuses, rather than estimates, on every branch: an absent or zero price, an
    absent or non-positive confidence band, a stamp that is not a number, and a
    body that answers for a different feed.
    """
    try:
        parsed = (payload or {}).get("parsed")
    except AttributeError:
        return None
    if not isinstance(parsed, list) or not parsed:
        return None
    first = parsed[0]
    if not isinstance(first, dict):
        return None
    if not _same_feed(first.get("id"), feed_id):
        # Never mix sources inside one snapshot -- or instruments either. The
        # body says which feed it answered for, and if that is not the feed we
        # asked about, the price belongs to something that is not this stock.
        log.info("pyth answered for a different feed; the reading is refused")
        return None
    block = first.get("price")
    if not isinstance(block, dict):
        return None
    expo = block.get("expo")
    price = _scaled(block.get("price"), expo)
    conf = _scaled(block.get("conf"), expo)
    if price is None or not math.isfinite(price) or price <= 0:
        return None
    if conf is None or not math.isfinite(conf) or conf <= 0:
        # Unknown is not zero. A band of exactly zero is not a publisher
        # claiming certainty, it is a publisher that did not say -- and the
        # single reason to prefer this source is that it normally does.
        log.info("pyth reading carries no usable confidence band; refused")
        return None
    ts = block.get("publish_time")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts <= 0:
        return None
    try:
        # A stamp the platform clock cannot hold (1e20, inf, nan -- which
        # slips past `ts <= 0` -- or a year past 9999) is unusable like any
        # other bad stamp, and must not escape `fetch`, which calls this
        # outside its `try`.
        at = dt.datetime.fromtimestamp(float(ts), tz=dt.UTC)
    except (OverflowError, OSError, ValueError):
        log.info("pyth publish_time is outside the platform clock; refused")
        return None
    return PythQuote(price=price, conf=conf, at=at,
                     feed_id=str(feed_id).strip().lower().removeprefix("0x"))


@dataclass
class PythSpotClient:
    """Reads the underlying from Pyth Hermes. Never raises to the caller.

    Usable directly as a :class:`RotatingSpot` source -- it is callable and
    returns a :class:`PythQuote`, so the reading reaches the vote with its
    confidence band attached instead of flattened to a bare float.
    """

    key: str | None = field(default=None, repr=False)
    """``repr=False`` is not cosmetic. A dataclass prints every field, and this
    object ends up inside ``RotatingSpot.sources``, inside a pytest assertion
    line and inside any ``log.info("%s", client)`` anyone ever writes. A bearer
    credential that reaches a log file is a leaked credential."""

    feed_id: str = PYTH_TSLA_FEED_ID
    symbol: str = PYTH_SYMBOL
    query: str = "TSLA"
    timeout_s: float = 5.0
    """Five seconds against a measured p50 of 53ms and a worst of 200ms: 25x
    the slowest response actually seen, and a third of the cycle's 15s ingest
    budget. One slow host cannot consume the cycle."""

    max_conf: float = MAX_PYTH_CONF
    _client: object = None
    _resolved: bool = False
    _failures: int = 0
    _open_until: dt.datetime | None = None

    # -------------------------------------------------------------- plumbing
    def _http(self):
        if self._client is None:
            import httpx
            self._client = httpx.Client(
                timeout=self.timeout_s, follow_redirects=True,
                headers={"User-Agent": "tbot/1.0 (contact aiteam@wybe.ai)"})
        return self._client

    def _auth(self) -> dict:
        """The credential, in a header and nowhere else.

        Not a query parameter: a URL ends up in proxy logs, exception text and
        this repository's own ``log.info`` lines.
        """
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def _failed(self, at: dt.datetime) -> None:
        self._failures += 1
        if self._failures >= PYTH_BREAKER_FAILURES:
            self._open_until = at + dt.timedelta(seconds=PYTH_BREAKER_COOLDOWN_S)
            log.info("pyth breaker open for %.0fs after %d failures",
                     PYTH_BREAKER_COOLDOWN_S, self._failures)

    # ------------------------------------------------------------ resolution
    def _resolve_feed(self) -> None:
        """Resolve :attr:`symbol` to its feed id -- once, at first use.

        Once per process, not once per cycle: rotation exists so hosts are
        asked rarely, and a lookup on every cycle would undo it. A failed or
        empty lookup keeps the pinned id, which was resolved against this same
        endpoint and verified live, so an unreachable directory is not a reason
        to stop reading prices.
        """
        if self._resolved:
            return
        self._resolved = True
        try:
            r = self._http().get(
                PYTH_FEEDS_URL,
                params={"query": self.query, "asset_type": "equity"},
                headers=self._auth())
            if r.status_code != 200:
                log.info("pyth feed lookup returned %d; keeping the pinned id",
                         r.status_code)
                return
            rows = r.json()
        except Exception as exc:
            log.info("pyth feed lookup failed (%s); keeping the pinned id",
                     type(exc).__name__)
            return
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            attrs = row.get("attributes")
            if not isinstance(attrs, dict):
                continue
            # Exact symbol, never a substring: the same query returns
            # `Equity.Index.TSLA/USD`, a 24/7 product that is not the stock.
            if str(attrs.get("symbol") or "") != self.symbol:
                continue
            fid = str(row.get("id") or "").strip().lower().removeprefix("0x")
            if len(fid) == 64 and all(c in "0123456789abcdef" for c in fid):
                if fid != self.feed_id:
                    log.info("pyth resolved %s to a feed id that is not the "
                             "pinned one; using the resolved id", self.symbol)
                self.feed_id = fid
            return
        log.info("pyth lists no feed for %s; keeping the pinned id", self.symbol)

    # ---------------------------------------------------------------- reading
    def fetch(self, now: dt.datetime | None = None) -> PythQuote | None:
        """One reading, or ``None``. A failure is an absent vote, never a raise.

        Three ways to come back empty, and they are different things:

        * the host failed -- counted against the breaker;
        * the body was unreadable, the stamp is not moving, or the band is too
          wide -- the host is healthy and the *reading* does not vote, so
          nothing is counted against it;
        * no key is configured -- nothing is asked at all, because the endpoint
          is measured to answer 401 without one.
        """
        at = now or dt.datetime.now(dt.UTC)
        if not self.key:
            return None
        if self._open_until is not None and at < self._open_until:
            return None
        self._resolve_feed()
        try:
            r = self._http().get(PYTH_HERMES_URL,
                                 params={"ids[]": self.feed_id},
                                 headers=self._auth())
            if r.status_code != 200:
                log.info("pyth returned %d", r.status_code)
                self._failed(at)
                return None
            payload = r.json()
        except Exception as exc:
            log.info("no pyth reading this cycle: %s", type(exc).__name__)
            self._failed(at)
            return None
        self._failures = 0
        self._open_until = None

        q = parse_pyth(payload, feed_id=self.feed_id)
        if q is None:
            return None
        age = q.stamp_age_s(at)
        if abs(age) > MAX_PYTH_STAMP_AGE_S:
            # Measured max 1.09s over 12 polls. Thirty seconds out means the
            # feed has stopped or a clock is wrong, and both disqualify.
            log.info("pyth stamp is %+.0fs from our clock; it does not vote", age)
            return None
        if q.conf > self.max_conf:
            # The band is the honest signal to distrust the tick. Refused, not
            # widened: a range is not a print.
            log.info("pyth band $%.4f is past the $%.2f gate; it does not vote",
                     q.conf, self.max_conf)
            return None
        return q

    def __call__(self, now: dt.datetime | None = None) -> PythQuote | None:
        """So the client itself is a :class:`RotatingSpot` source."""
        return self.fetch(now)

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None


def pyth_source(env: dict | None = None,
                **kwargs) -> tuple[str, PythSpotClient] | None:
    """``("pyth", client)`` for :attr:`RotatingSpot.sources`, or ``None``.

    ``None`` when no key is configured. The caller keeps the client so it can
    be closed with the other HTTP clients at shutdown.
    """
    key = pyth_key(env)
    if key is None:
        log.info("no Pyth key configured; the spot rotation runs without it, "
                 "and an uncorroborated spot means marks are not corrected")
        return None
    return ("pyth", PythSpotClient(key=key, **kwargs))
