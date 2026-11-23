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
:attr:`HeldReadResult.skipped`. One request a cycle, at most, with ``held_read_keep_trying`` OFF; with it ON, up to
two requests (the second only after a request that failed, see :data:`HELD_RETRY_WITHIN_S`). With no
held lot short of a fresh quote it sends none.

**Two rules for what holds it (fix round 1, S1).** The paragraph above about the watch breaker, the shared breaker and the
unknown cause is row 19's rule, which is the rule with ``held_read_keep_trying`` OFF (the rollback). With it ON (the paper default)
the read is held only by a rate-limit wait (HTTP 429) or a hold after a refusal of access (HTTP 401 or 403): the shared pause
and the held path's own pause no longer hold it. ``held_read_request_words`` and
the Webull reader's ``held_read_pause_words`` say the rule in force at boot.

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

__all__ = ["HELD_RETRY_WITHIN_S", "HeldReader", "held_read_request_words"]

HELD_RETRY_WITHIN_S = 4.0
"""The in-cycle read asks ONCE more after a failed request only when fewer than this many seconds have passed since the first
request started (HELD-READ-EVERY-5S, ``held_read_keep_trying`` ON). **Fix round 1, N2: 4 s, not 8 s.** The reader's timeouts
bound each socket operation (2 s connect, 3 s read), so a failed request ends at about 3 s (a read timeout after a fast
connect) and at 5 s at the most. With 8 s the retry could start at 7.9 s and end at 13 s. With 4 s the read costs about 6.2 s in
the realistic bad case (two read timeouts of 3 s and a little) and 9 s in the bounded worst case (a first request that fails at just
under 4 s, then a retry that takes its full 2 s connect and 3 s read). The Sell lane starts a pass with 8 s of room
(``LANE_MIN_ROOM_S``): the realistic case fits, the bounded worst case is 1 s over, and the read still has no wall of its own
(F-N4). **The choice, said plainly: the retry is CAPPED and the lane's room is NOT retuned** (it is an ``app.py`` constant). A
first request that fails between 4 s and 5 s gets no retry. At most TWO requests for one read, whatever happens to the second."""

_RETRY_KINDS = ("timeout", "connection", "server")
"""The failure kinds worth one more request: a slow read, a connection error and a server error (the words of the Webull
reader's ``classify_failure``). Never a rate limit (the held path waits), a refusal of access (asking
again cannot fix it) or an unclassified failure; and never a venue that ANSWERED with no row."""


class _Limiter(Protocol):
    def remaining(self, now: dt.datetime) -> int: ...
    def record(self, now: dt.datetime) -> None: ...


def held_read_request_words(keep_trying: bool | None = None) -> str:
    """How many option requests one in-cycle read may send, in words for the held-read boot line (fix round 1, S1).
    ``False`` (``held_read_keep_trying`` OFF): one. ``True``: two, the second only after a request that failed. ``None``
    (the state is not known): both, so the sentence is true in either. Never raises."""
    if keep_trying is False:
        return "one option request"
    if keep_trying is True:
        return "two option requests (the second only after a request that failed)"
    return ("one option request (two with held_read_keep_trying on, the paper default: the second only after a request "
            "that failed)")


class HeldReader:
    """``(symbols) -> HeldReadResult``. Never raises, never waits. It sends one request, or two requests with
    ``held_read_keep_trying`` on (a second only after a request that failed: at most two, see :data:`HELD_RETRY_WITHIN_S`).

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

    @property
    def keeps_trying(self) -> bool:
        """Whether this read retries after a failed request (``held_read_keep_trying`` ON in the reader, and the
        exit-side default gate and snapshot): the state the held-read boot line prints. The ENTRY read never does."""
        try:
            return self._retries(self._reader)
        except Exception:
            return False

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
        requests = 1
        failed_words: str | None = None
        if self._retries(reader):
            # HELD-READ-EVERY-5S: the engine's own read asks once more after a request that FAILED (a slow read, a
            # connection error, a server error), never after a venue that answered with no row.
            first = reader.held_snapshot_checked(batch)
            if first.sent == 0:
                # The gate closed between the check above and the request (a rate limit came in, or another held
                # request was in flight): nothing was sent. The window count above is an over-count, the safe side.
                return HeldReadResult(
                    skipped="the held read was held back at the last moment (a rate limit came in, or another "
                            "held request was in flight)")
            got = first.answers
            if first.failed:
                failed_words = f"the request failed ({first.kind})"
                if first.kind in _RETRY_KINDS:
                    again = self._retry(reader, hold_reason, batch, t0)
                    if again is not None and again.sent > 0:
                        requests, got = first.sent + again.sent, again.answers
                        failed_words = (f"the request failed ({again.kind}) and was asked once more"
                                        if again.failed else None)
        else:
            got = snapshot(batch)
        latency_ms = max(0.0, (self._clock() - t0) * 1000.0)
        received_at = self._wall_clock()
        reads: dict[str, HeldRead] = {}
        for occ in batch:
            answer = got.get(occ) if isinstance(got, dict) else None
            if answer is None:
                reads[occ] = HeldRead(
                    occ_symbol=occ, received_at=received_at,
                    gap=failed_words or "the venue returned no two-sided row for this contract")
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
        return HeldReadResult(reads=reads, requests=requests, latency_ms=latency_ms)

    def _retries(self, reader: Any) -> bool:
        """Does this read retry? Only the exit-side read (the default gate and snapshot; the ENTRY read injects its
        own and never retries) over a reader that says ``held_read_keep_trying`` is ON and can tell a failed request
        from an empty answer. A fake reader without them gives the old single request."""
        return (self._snapshot is None and self._hold_reason is None
                and hasattr(reader, "held_keep_trying") and reader.held_keep_trying is True
                and hasattr(reader, "held_snapshot_checked") and callable(reader.held_snapshot_checked))

    def _retry(self, reader: Any, hold_reason: Callable[[], str | None], batch: list[str],
               t0: float) -> Any:
        """The one retry, or ``None`` when it may not go: the first request started :data:`HELD_RETRY_WITHIN_S` or
        more ago, the gate says wait (a 429 or a refusal of access came in between), or the shared window has no
        request to spare. Counted on the window BEFORE it is sent, like the first."""
        if self._clock() - t0 >= HELD_RETRY_WITHIN_S:
            return None
        if hold_reason() is not None:
            return None
        at = self._wall_clock()
        if self._limiter.remaining(at) < 1:
            return None
        self._limiter.record(at)
        return reader.held_snapshot_checked(batch)
