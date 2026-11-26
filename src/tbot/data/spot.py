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
With several sources on a sixty-second loop each host sees a request every few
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

**Where the rotation stands since 26 Nov 2026 (P1).** The rotation holds no
polled source. The one independent reading is the stockanalysis quote, which the
cycle *notes* into it (:meth:`RotatingSpot.note`) while the exchange is in session
and which costs no request here. A consensus of one source is still a consensus
and says so ("uncorroborated, one source"); with no fresh reading the mark
correction refuses and nothing is corrected, a stated degraded mode. The class
keeps its polling for any source added later.

**Permission is decided per source, before it is added, and recorded here.**

* ``stockanalysis.com`` -- ``robots.txt`` disallows only ``/e/`` and ``/p/``;
  ``/api/`` is permitted. Measured 2026-09-09: 899 requests, **0 failures**,
  vendor-stamp age p50 4.87s / p90 9.99s, agreeing with an independent real-time
  reading to a median of **-$0.010**. On by default.
* ``api.nasdaq.com`` -- publishes a blanket ``User-agent: * / Disallow: /``.
  Its two readers here, and the ``TBOT_ALLOW_NASDAQ`` switch that gated them,
  are removed (WO-B, design ``DESIGN-webull-only-2026-09-27.md``); nothing in
  this module calls it.
* ``quote.cnbc.com`` and ``api.twelvedata.com`` -- blanket ``Disallow: /``.
  Not included at all; there is no flag for them.
* Pyth Hermes -- **removed on 26 Nov 2026 (P1).** It was added on 2026-09-14
  through an issued key and priced TSLA for 13 days; from 2026-09-28 01:14 ET
  every price request answered HTTP 403 (9,414 answers and no 200 since), so no
  Pyth price voted for 59 days. Its client, parser, key reader and constants were
  deleted, and the settings key ``spot_poll_min_interval_s`` stays only because
  eight registered rules froze it.

**A fresh stamp is not a fresh trade.** A reading whose own stamp is fresh may
still carry a price that has not moved since the close, so nothing here gates on
the clock: the refusal that matters for a frozen option book outside the session
is :func:`tbot.compute.freshmark.refusal_reason`, which will not correct a book
that stopped trading whatever the underlying does.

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
import statistics
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

__all__ = [
    "MAX_READING_AGE_S",
    "MIN_POLL_INTERVAL_S",
    "RotatingSpot",
    "SpotReading",
]

MIN_POLL_INTERVAL_S = 120.0
"""Seconds that must pass before the *same* source is asked again.

The operator's decision, not a measurement, made for Pyth's bandwidth: rotation
alone asks one source per cycle, so a 60-second loop would ask the one keyed
source about 390 times across a 6.5-hour session, and at 120 seconds that is
about 195. That source was removed on 26 Nov 2026 (P1); no polled source remains,
so nothing is asked at this interval now. The number stays because the settings
key that carries it was frozen by eight registered rules, and because a source
added later would need the same gate.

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
  another cycle behind one of its peers: **120 + N x 60**, which was 240s at
  the two sources this deployment could configure (Pyth was the second; P1).
* 300s leaves one further cycle of margin on that 240.

Five minutes was three before the gate existed, when rotation alone meant a
source was asked every N cycles. What it still means is unchanged: a reading
older than this is a source that has failed its turn rather than one waiting for
it, and a stale price voting against fresh ones is the opposite of what the
agreement check is for. A source whose fetch *fails* is retried 120s later and
its previous reading is by then 240-360s old, so it drops out -- which is the
gate working, not the schedule breaking it.
"""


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

    It may instead return an object carrying ``.price`` and ``.conf`` -- what a
    source that publishes its own error bar returns -- so it can state that error
    rather than have it dropped on the way in.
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

        The dashboard fetches the stockanalysis quote every cycle inside the
        exchange's extended session (N1, 26 Nov 2026) for its own panel. Adding
        that host to :attr:`sources` would ask it a *second* time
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
