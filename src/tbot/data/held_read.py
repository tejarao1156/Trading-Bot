"""The held-contract read the exit stage may price a lot off (HELD-WATCH-ACT, 17 Nov 2026).

Types and one pure function, and nothing else: no reader, no clock, no network, no import of a
data source. :mod:`tbot.engine` imports this module and no other piece of the read, so the engine
stays free of the venue's reader (``tbot.data.webull_held_read`` is the one that asks, wired in by
``tbot.app``).

**Why a read of its own.** On 17 Nov 2026 a ``long_term`` lot could neither stop out nor take
profit for 69 cycles in a row: the chain scan was refused, so the exit stage found no fresh quote,
and ``long_term_exits.decide`` sells only off a FRESH, PRINTED bid. The held-position watch had
the prices (a bid every few seconds) and the engine could not use them, because a tick is 8 to
190 seconds old by the time the exit stage runs and the watch is silent exactly when the scan is
failing (``docs/audit/research/held-watch-act-2026-11-17.md``, section 2.2). So the engine asks
once, itself, right before the exit stage, and prices the lot off what comes back.

**Unknown is not zero, and unknown is not fresh.** A read carries a price only when the venue
answered two-sided and stamped it, and the stamp is not in the future. :func:`held_read_age_s` is
the one place that turns a read into an age, measured at the instant of the decision and never at
the instant it was received; ``None`` is "no age", which the exit rules read as stale, so no sale.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from tbot.data.chain import OptionQuote

__all__ = [
    "MAX_STAMP_AHEAD_S",
    "HeldRead",
    "HeldReadResult",
    "held_read_age_s",
]

MAX_STAMP_AHEAD_S = 2.0
"""How far the venue's stamp may sit ahead of the instant the answer was received before the read
has no age at all.

The repo's general skew bound is 30 s (``tbot.data.quote.MAX_CLOCK_AHEAD_S``), and a stamp 29 s
ahead of the machine's clock reads as age 0 -- the freshest quote there could be, from a clock that
is wrong. For a SALE that is the optimistic reading of an unknown, so this read holds itself to
2 s. It costs nothing measured: of 3,110 held-quote observations on 16 and 17 Nov 2026, none was
stamped ahead of its receipt. (It was 5 s in the first build; the adversarial review of 18 Nov 2026
had the data for the tighter number.) A stamp further ahead than this is unknown, and unknown means
no sale (``test_a_held_read_stamped_in_the_future_was_sold_on``).
"""


@dataclass(frozen=True, slots=True)
class HeldRead:
    """What one held contract's read said (HELD-WATCH-ACT)."""

    occ_symbol: str
    received_at: dt.datetime
    """The host's wall clock (aware) when the answer was in hand: the base every later age is
    measured from."""
    quote: OptionQuote | None = None
    """The venue's own answer, as the book's quote type, or ``None`` when no two-sided row came
    back for this contract."""
    mark: float | None = None
    """The mid the read may be priced at, or ``None``: a GAP, never a price. Set only by the
    reader's own judgement of the answer (``judge_held_quote``): two-sided, above zero, stamped,
    and no older than the exits' own fresh-bid bound at receipt."""
    stamp_at: dt.datetime | None = None
    """The venue's stamp of the last change to the quote (aware), or ``None`` when absent."""
    gap: str | None = None
    """Why there is no mark, in words, or ``None`` when there is one."""


@dataclass(frozen=True, slots=True)
class HeldReadResult:
    """What one in-cycle request did (HELD-WATCH-ACT): every number a later reader audits the
    cost and the answer rate from."""

    reads: Mapping[str, HeldRead] = field(default_factory=dict)
    """One entry per contract that was ASKED (an unanswered one carries its gap)."""
    requests: int = 0
    """Option-snapshot requests actually sent: 0 when the read was skipped, 1 otherwise."""
    skipped: str | None = None
    """Why nothing was asked, in words (a breaker, a full window, no reader path), or ``None``."""
    latency_ms: float | None = None
    """Wall time the request took, or ``None`` when none was sent."""


def held_read_age_s(read: HeldRead | None, wall_now: dt.datetime) -> float | None:
    """How old the venue's quote is at ``wall_now``, or ``None`` when it has no age.

    ``None`` is returned, and means NO SALE, for: no read; a read with no quote or no mark; no
    stamp; a naive instant of any kind (a naive datetime is an error, not a guess); a stamp more
    than :data:`MAX_STAMP_AHEAD_S` ahead of the instant the answer was received; and a number that
    is not finite. Otherwise the age is ``wall_now`` minus the venue's stamp, never negative, and
    measured from the later of ``wall_now`` and the receipt (a clock that stepped back must not
    make the quote younger than it was when it arrived).

    The caller passes the instant the DECISION is made, not the instant the read was received: the
    seconds between the two are real, and a quote that was 29 s old on arrival is 31 s old when the
    order is built. The exit rules refuse anything past their own bound
    (``ExitRules.trail_max_quote_age_s``, 30 s) off this number.
    """
    if read is None or read.quote is None or read.mark is None or read.stamp_at is None:
        return None
    for instant in (read.stamp_at, read.received_at, wall_now):
        if getattr(instant, "tzinfo", None) is None:
            return None
    if (read.stamp_at - read.received_at).total_seconds() > MAX_STAMP_AHEAD_S:
        return None
    at = max(wall_now, read.received_at)
    age = max(0.0, (at - read.stamp_at).total_seconds())
    return age if math.isfinite(age) else None
