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

**Never raises, and absent is absent.** A source that fails returns ``None`` and
is simply not in the vote. A consensus of one source is still a consensus and
says so, because one reading is not corroborated and
:func:`tbot.compute.freshmark.shift_marks` must be able to tell the difference --
an uncorroborated spot is refused there rather than trusted.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import statistics
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

__all__ = [
    "MAX_READING_AGE_S",
    "RotatingSpot",
    "SpotReading",
    "nasdaq_allowed",
]

MAX_READING_AGE_S = 180.0
"""How old a source's last reading may be and still join the vote.

Three minutes, which is one full rotation of three sources on a sixty-second
loop plus a cycle's slack. A reading older than that means the source has failed
its whole turn, and a stale price voting against fresh ones is the opposite of
what the agreement check is for.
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

    def age_s(self, now: dt.datetime) -> float:
        return max(0.0, (now - self.at).total_seconds())


@dataclass
class RotatingSpot:
    """Several real-time spot sources, asked one at a time, voting together."""

    sources: list[tuple[str, object]] = field(default_factory=list)
    """``(name, callable)`` pairs. The callable returns a price or ``None`` and
    must not raise; this class defends against it anyway."""

    _last: dict[str, SpotReading] = field(default_factory=dict)
    _turn: int = 0

    def poll(self, now: dt.datetime) -> SpotReading | None:
        """Ask exactly one source -- the next in rotation -- and record it.

        One call per cycle is the whole point. Asking every source every minute
        is what a rate limiter exists to stop, and the 429 that removed Yahoo
        from this project is what it looks like when you lose that argument.
        """
        if not self.sources:
            return None
        name, fetch = self.sources[self._turn % len(self.sources)]
        self._turn += 1
        try:
            price = fetch()
        except Exception as exc:
            log.info("spot source %s failed: %s", name, type(exc).__name__)
            return None
        if price is None:
            return None
        try:
            price = float(price)
        except (TypeError, ValueError):
            return None
        if price <= 0 or price != price or price in (float("inf"), float("-inf")):
            # Unknown is not zero, and a non-finite price is not a price.
            log.info("spot source %s returned an unusable price", name)
            return None
        reading = SpotReading(price=price, source=name, at=now)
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

    def describe(self, now: dt.datetime) -> str:
        """One line for the log and the dashboard."""
        rs = self.fresh(now)
        if not rs:
            return "no live spot from any source"
        gap = self.disagreement(now)
        names = ", ".join(f"{r.source} ${r.price:,.2f}" for r in rs)
        if gap is None:
            return f"{names} (uncorroborated, one source)"
        return f"{names} (agree to ${gap:.2f})"
