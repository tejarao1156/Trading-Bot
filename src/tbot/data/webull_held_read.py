"""The one request the engine sends for its held lots (HELD-WATCH-ACT, 17 Nov 2026).

:class:`HeldReader` is what ``tbot.app`` hands the engine as ``held_reads``. Given the OCC symbols
of the lots that have no fresh chain quote, it sends ONE batched option-snapshot request through
the shared Webull reader, counts it on the shared rate window, judges each answer by the one rule
the watch already uses (:func:`tbot.data.webull_chain.judge_held_quote`), and returns what it
read as :class:`~tbot.data.held_read.HeldRead` objects. It decides nothing and places nothing: the
engine's own exit decision does both.

**Why it is not ``WebullChainBuilder.refresh``.** ``refresh`` is the watch's read between cycles
and is gated on the shared reader having no failure count, and on a scan having told it how many
requests the scan needs. A cycle whose scan has just timed out has both, which is the cycle this
read exists for. This is the cycle's OWN request, so it asks whenever the host is not saying no
(:meth:`WebullQuotes.held_hold_reason`: the watch breaker open, or the shared breaker open unless
``HELD_READ_THROUGH_TIMEOUT_PAUSE`` is True and timeouts alone opened it; a rate limit, a server
error, a 401, a connection error and an unknown cause in the run still hold the read; row 19,
21 Nov 2026) and the shared window has a request to spare.

**The rate rule.** This request is counted on the SAME
:class:`~tbot.data.webull_chain._RollingRequestLimiter` the scan and the watch count on
(``WebullChainBuilder._snapshot_limiter``, so the same ledger file other processes read). Its
size is the builder's own cap, ``SNAPSHOT_REQUESTS_PER_60S``, which R4 raised to 240 a minute on
17 Nov 2026; this module hard-codes no number. Whether the vendor's own ceiling is that high is
not claimed (CLAUDE.md section 2): a 429 opens the shared breaker for 900 s whatever the cap says.
The request is counted BEFORE it is sent (so nothing below can forget it), goes out only when the
window shows at least one request to spare, and never waits -- a full window is a skip, said in
:attr:`HeldReadResult.skipped`. One request a cycle, at most: with no held lot short of a fresh
quote it sends none.

**R4's scan is finished before this runs.** ``Engine.tick`` calls the chain fetch synchronously,
and R4's dispatcher (``_ask_parallel``) returns only when nothing is in flight, so no scan request
is outstanding at the exit stage and this request never interleaves with the breaker counting R4
does in send order. The request counts its OUTCOME as the watch's does (``held_snapshot``): a
timeout on the watch path's own breaker, anything else through the shared, locked
``_record_failure``, so a 429 still opens the shared breaker for its full cooldown.

Not touched, on purpose: ``tbot.data.webull_chain`` (the chain fetch and the scan's own request
accounting are another change's) -- the limiter arrives here as an argument, taken from the
builder at the one wiring site in ``tbot.app``.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from collections.abc import Callable, Iterable
from typing import Any, Protocol

from tbot.data.held_read import HeldRead, HeldReadResult
from tbot.data.webull_chain import SYMBOLS_PER_REQUEST, judge_held_quote

log = logging.getLogger(__name__)

__all__ = ["HeldReader"]


class _Limiter(Protocol):
    def remaining(self, now: dt.datetime) -> int: ...
    def record(self, now: dt.datetime) -> None: ...


class HeldReader:
    """``(symbols) -> HeldReadResult``. Never raises, never waits, sends at most one request.

    ``reader`` is the shared Webull reader (``held_hold_reason`` and ``held_snapshot``);
    ``limiter`` the builder's own option-snapshot limiter; ``max_age_s`` the exits' own fresh-bid
    bound (``ExitRules.trail_max_quote_age_s``): a quote whose venue stamp is older than that on
    arrival is a gap, not a mark, so it is never offered to a sale.

    ``hold_reason`` and ``snapshot`` are the two calls the read makes on ``reader``. By default they are the
    reader's own ``held_hold_reason`` and ``held_snapshot`` (the exit-side read). The ENTRY read passes the
    reader's ``entry_hold_reason`` and ``entry_snapshot`` instead (LONG-TERM-ENTRY-READ, fix round of 22 Nov
    2026, review S2): the same request, but a gate that yields to every open breaker and a failure bookkeeping
    that never touches the held path, so a failed entry read cannot hold the next cycle's stop and target read.
    """

    def __init__(self, reader: Any, limiter: _Limiter, *, max_age_s: float,
                 wall_clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
                 clock: Callable[[], float] = time.monotonic,
                 hold_reason: Callable[[], str | None] | None = None,
                 snapshot: Callable[[list[str]], Any] | None = None) -> None:
        self._reader = reader
        self._limiter = limiter
        self._max_age_s = float(max_age_s)
        self._wall_clock = wall_clock
        self._clock = clock
        self._hold_reason = hold_reason
        self._snapshot = snapshot

    def __call__(self, symbols: Iterable[str]) -> HeldReadResult:
        try:
            return self._read(symbols)
        except Exception as exc:                 # a cycle never raises: no read is HOLD
            log.exception("held read: the read raised; the exit stage prices off what it had")
            return HeldReadResult(skipped=f"the read raised {type(exc).__name__}")

    def _read(self, symbols: Iterable[str]) -> HeldReadResult:
        wanted = sorted({str(s) for s in symbols if s})
        if not wanted:
            return HeldReadResult(skipped="nothing to read")
        # Asked by ATTRIBUTE after a presence test, not by `getattr(.., "name")`: the dead-symbol
        # guard (CAP-9) sees an attribute reference and cannot see a string, so the two reader
        # methods this call exists for would read as having no caller.
        reader = self._reader
        hold_reason, snapshot = self._hold_reason, self._snapshot
        if hold_reason is None and hasattr(reader, "held_hold_reason") and callable(reader.held_hold_reason):
            hold_reason = reader.held_hold_reason
        if snapshot is None and hasattr(reader, "held_snapshot") and callable(reader.held_snapshot):
            snapshot = reader.held_snapshot
        if hold_reason is None or snapshot is None:
            return HeldReadResult(skipped="the reader has no held read path")
        why = hold_reason()
        if why is not None:
            return HeldReadResult(skipped=why)
        # One request, never two. The paper account holds a handful of lots at most and the
        # engine asks only for the long-term ones; a longer list is cut here and the rest read as
        # "not asked", which is HOLD, never a guess.
        batch = wanted[:SYMBOLS_PER_REQUEST]
        at = self._wall_clock()
        left = self._limiter.remaining(at)
        if left < 1:
            return HeldReadResult(
                skipped="the shared option window has no request to spare, and this read "
                        "does not wait")
        # Counted BEFORE the request, in memory first, exactly as the scan and the watch do:
        # nothing below may fail in a way that forgets this send.
        self._limiter.record(at)
        t0 = self._clock()
        got = snapshot(batch)
        latency_ms = max(0.0, (self._clock() - t0) * 1000.0)
        received_at = self._wall_clock()
        reads: dict[str, HeldRead] = {}
        for occ in batch:
            answer = got.get(occ) if isinstance(got, dict) else None
            if answer is None:
                reads[occ] = HeldRead(
                    occ_symbol=occ, received_at=received_at,
                    gap="the venue returned no two-sided row for this contract")
                continue
            verdict = judge_held_quote(answer, received_at, self._max_age_s)
            if verdict.mark is None:
                gap = verdict.gap
            elif verdict.stamp_at is None:
                # Unstamped, or stamped further ahead than the repo's skew bound: the quote's age
                # is unknown, and unknown is not fresh. `judge_held_quote` publishes such a mark
                # for the dashboard (and says so on its `stamp`); a SALE does not take it.
                gap = (f"the quote's own stamp is {verdict.stamp}, so its age is unknown")
            elif answer.quote.occ_symbol != occ:
                gap = "the answer was for a different contract"
            else:
                gap = None
            # The quote carries its own venue stamp, as a chain quote does (`OptionQuote.quoted_at`):
            # the reader's snapshot row keeps the stamp beside the quote, not on it, and an exit
            # retry's requote refuses an answer it cannot show to be newer than the quote in hand
            # (`Engine._requoted`), which needs the stamp to be there to compare.
            quote = answer.quote
            if verdict.stamp_at is not None:
                quote = dataclasses.replace(quote, quoted_at=verdict.stamp_at)
            reads[occ] = HeldRead(
                occ_symbol=occ, received_at=received_at, quote=quote,
                mark=verdict.mark if gap is None else None,
                stamp_at=verdict.stamp_at, gap=gap)
        return HeldReadResult(reads=reads, requests=1, latency_ms=latency_ms)
