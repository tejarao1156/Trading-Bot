"""The market lane: a RECORD-ONLY reading of the market, SPY and QQQ one-minute bars (F16, 24 Nov 2026).

**What it is.** Once a cycle, after the tick, in session, ONE batched ``US_ETF`` one-minute bars
request for SPY and QQQ together (``WebullQuotes.market_bars_fetch``). Each symbol has a
:class:`~tbot.data.webull_bars.WebullBarBook` over a shared :class:`~tbot.storage.bar_book.BarBook`, so
the answer is stored in the format the 29 old SPY and QQQ files used (13 Oct to 20 Nov 2026):
``bars/webull-SPY-<ET date>.jsonl`` and ``bars/webull-QQQ-<ET date>.jsonl``, with the source labels
``webull-SPY`` and ``webull-QQQ``. No schema change.

**Nothing reads it on the trading path.** The engine, the risk rules, the proposers and the exits never
import this module (``test_the_market_reading_reached_the_live_desk``); only ``tbot.app`` wires it. It
places no order, sends no order and holds no order type. The research code reads the files, later. The
operator removed SPY and QQQ from the MACD/RSI WATCHER on 19 Nov 2026 (N13) and approved this separate,
record-only lane on 24 Nov 2026 at 03:04:26 ET ("I'm good with what all you suggested"), after he was told
that it partly reverses that removal. The watcher stays TSLA-only and its guards are unchanged.

**Why a lane of its own.** The vendor counts per endpoint and per key, so a local breaker cannot lower the
vendor's count; it decides only how the bot reacts after a 429. The lane has its own breaker in
``WebullQuotes`` (one 429: 900 s; three failures in a row: 300 s) and shares none of the state the chain,
the held read, the entry read, the TSLA bars or the watcher's look stop on.

**It cannot hold the loop.** It is a class-B step after the tick (``Application._tail_may_run``: skipped
with under 10 s of the cycle left, forced after five skips), and the request runs on ONE daemon thread
behind a wall (:class:`_WallDeadlineBatch`): at most 8 s (15 s for a history of more than 200 bars) and at
most the room left less a second; past that the loop moves on, the request is abandoned and its late answer
is discarded. While an abandoned request lives no second request is sent. Not locked to a wall by the
vendor client: the reader's own timeouts bound single socket steps, not the DNS lookup or a trickle of
bytes (the N3b entry of CLAUDE.md says why).

**Unknown is not a reading.** A yielded cycle, a failed request, a missing group and a late answer write
no bar. There is no zero and no carry-forward. A bar is readable only from its ``final`` line, and a
reader must use ``confirmed_by`` as the instant the bot held the bar, not ``final_at``: the lane runs AFTER
the tick, so its request leaves about 15 to 21 s after the cycle clock that ``final_at`` carries (the F16
brief, section 5.5). The 09:30 bar is first readable at about 09:32.

**No health row.** The brief asked for a non-critical ``market_bars`` row in the source registry. A
registered source that is not HEALTHY counts as *impaired* and lowers the capability ladder to L3
(``SourceRegistry.group_impaired``), whether or not it is critical, so a dead record-only lane would have
shrunk the real trades of ``long_term``. The lane keeps its own counters (:meth:`MarketLane.status`) and
logs them; it registers nothing (``test_a_dead_market_lane_changed_the_capability_level``).

**The four things.** *Writer / cycle*: :meth:`MarketLane.run_cycle`, once a cycle after the tick, in its
own ``try``. *Reader*: nothing that decides; the files are read by research. *Across a restart*: the files
are the state (``WebullBarBook.seed`` reloads five sessions); the first request asks for 1,200 bars, which
backfills about three sessions, written as late-final copies. *Per venue*: the Webull data host only,
through the shared reader; no broker is touched.

Module constants, not locked to paper in code beyond the switch: ``market_reading_enabled`` is pinned
False on a prod profile and with real-money credentials (``MARKET_READING_PINNED``), and
:func:`market_lane_allowed` checks the profile again.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from tbot.data.webull_bars import (
    _BOOT_COUNT,
    _COUNT_PAD_MINUTES,
    _MIN_COUNT,
    FINALISE_AFTER_CLOSE_S,
    RefreshOutcome,
    WebullBarBook,
)
from tbot.data.webull_chain import _default_rate_ledger_dir, _RollingRequestLimiter
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook

log = logging.getLogger(__name__)

__all__ = [
    "MARKET_BARS_DEADLINE_S",
    "MARKET_CATEGORY",
    "MARKET_EVERY_CYCLES",
    "MARKET_SOURCES",
    "MARKET_SYMBOLS",
    "MIN_REQUEST_ROOM_S",
    "OWN_CAP_PER_60S",
    "SILENT_AFTER_CYCLES",
    "SILENT_RETRY_S",
    "MarketBarReader",
    "MarketLane",
    "MarketLaneGate",
    "market_lane_allowed",
]

MARKET_SYMBOLS = ("SPY", "QQQ")
"""The lane's two symbols, in the order of the request. The venue reader's ``MARKET_BARS_SYMBOLS`` is its
own copy (this module never imports the reader: only the application may), and
``test_the_market_lane_guard_lists_disagreed`` holds the two equal."""

MARKET_CATEGORY = "US_ETF"
"""The venue category. A copy of ``MARKET_BARS_CATEGORY``, held equal by the same test."""

MARKET_SOURCES: dict[str, str] = {"SPY": "webull-SPY", "QQQ": "webull-QQQ"}
"""The recording source per symbol: the file ``bars/<source>-<ET date>.jsonl``. The TSLA bar book's source
is ``webull``, so an ETF file can never be the TSLA file; and the TSLA panel's glob
(``webull-????-??-??.jsonl``) cannot match either name."""

MARKET_EVERY_CYCLES = 1
"""One batched request every cycle (390 a session). A longer cadence delays "final" by that many cycles and
widens ``count``. Not a setting: "a dial for a vendor limit invites a number below the vendor's window"
(the HELD-READ-EVERY-5S entry). The switch is the way back."""

OWN_CAP_PER_60S = 6
"""The lane's own sends in any rolling 60 s (``market_bars.json``). One is the norm; six leaves room for a
restart or a retry after an abandoned request without ever approaching the vendor's limit (60 per 60 s on
the Display tier, 300 on Non-Display: the safe figure is used). It is a local guard, not the vendor's
counter, which also counts the TSLA bar book's requests that no ledger records."""

MARKET_BARS_DEADLINE_S = 8.0
"""Wall seconds a market request may take before the loop moves on (the connect timeout 2 s, the read
timeout 3 s and 3 s for the DNS lookup and the TLS handshake, which neither timeout covers). A healthy
request takes 0.2 to 0.3 s (the 5 Oct 2026 probe). A module constant, not a setting."""

HISTORY_DEADLINE_FACTOR = 15.0 / 8.0
"""A request for more than :data:`_HISTORY_ABOVE` bars (the boot history, up to 1,200 per symbol) waits
this many times as long: 15 s at the default deadline."""

_HISTORY_ABOVE = 200
MIN_REQUEST_ROOM_S = 2.0
"""No request is sent with less room than this left in the cycle (the deadline would be under a second)."""

_ROOM_MARGIN_S = 1.0
"""Kept free of the cycle's room when the deadline is cut to it."""

_STUCK_ERROR_AFTER_S = 600.0
"""An abandoned request still alive after this long is said once, as an ERROR."""

_LATE_AFTER_CLOSE_S = FINALISE_AFTER_CLOSE_S + 180.0
"""The lane runs from the open to this long after the bell: the book's own finalising request is 120 s after
the close and may take up to three attempts."""

_LOG_EVERY_S = 3600.0
"""One summary INFO line this often (the cycle clock)."""

SILENT_AFTER_CYCLES = 3
"""Asked cycles in a row in which the venue ANSWERED and a symbol delivered no bar, before the symbol is called silent
(F16 fix round, review F4). One request has one ``count`` for both symbols, so a symbol that never comes back kept every
request at the 1,200-bar history for both: a full-size request, a 15 s deadline and a warning a cycle for the whole session.
A silent symbol no longer sets the count (the short window), is said once (WARNING), and is asked for its long history
once every :data:`SILENT_RETRY_S`."""

SILENT_RETRY_S = 1800.0
"""Seconds between the long-history probes of a silent symbol."""

_WARN_AFTER_FAILED_CYCLES = 3
_WARN_EVERY_FAILED_CYCLES = 30
_OWN_LEDGER = "market_bars.json"

_UNSET: Any = object()


# ------------------------------------------------------------------------------ the switch
def market_lane_allowed(config: Mapping[str, Any], env: Mapping[str, str] | None = None, *,
                        read_only: bool = False, reader: Any = _UNSET,
                        bars_mode: Any = _UNSET) -> tuple[bool, str]:
    """``(True, "")`` when the lane may run, else ``(False, why)``.

    Off unless ``market_reading_enabled`` is exactly ``True``; off on a prod profile or with any
    real-money venue's credentials, whatever the row says (the second lock behind
    ``MARKET_READING_PINNED``); off in a reporting process (it must not ask a venue the service is
    rate-limited on); off with no ``data_dir`` (it writes only under the configured folder, never a
    default under the home directory); off when the host's bar switch ``TBOT_WEBULL_BARS`` is off ("off
    means no bars request, from anyone"); off with no Webull reader or one without the lane's method.
    ``reader`` and ``bars_mode`` are checked only when given.
    """
    from tbot.config import PROD, active_profile, real_money_venues

    source = os.environ if env is None else env
    if read_only:
        return False, "a reporting process never asks the venue"
    if config.get("market_reading_enabled") is not True:
        return False, "market_reading_enabled is not true"
    venues = real_money_venues(source)
    if venues:
        return False, f"pinned off: credentials for {', '.join(venues)} are present"
    if active_profile(source) == PROD:
        return False, "pinned off: this is a prod profile"
    if not config.get("data_dir"):
        return False, "the configuration names no data folder, and the lane writes nowhere else"
    if bars_mode is not _UNSET and bars_mode == "off":
        return False, ("the Webull bar switch TBOT_WEBULL_BARS is off, and off means no bars request "
                       "at all; set it to shadow or on to record")
    if reader is not _UNSET:
        if reader is None:
            return False, ("no Webull data reader was built (no data credentials, or the venue is "
                           "not armed), so there is nothing to ask with")
        if not (callable(getattr(reader, "market_bars_fetch", None))
                and callable(getattr(reader, "market_bars_breaker_reason", None))):
            return False, "the Webull data reader has no market lane, so there is nothing to ask with"
    return True, ""


# -------------------------------------------------------------------------------- the gate
class MarketLaneGate:
    """May the lane send a bars request now? ``None`` yes, else the reason it yields.

    Pure of the network: it reads one ledger file and three callbacks. ``chain_hold`` is
    ``WebullChainBuilder.hold_reason`` (the TSLA chain's breaker), ``tsla_bars_hold`` the TSLA bars
    reader's ``bar_breaker_reason`` and ``own_hold`` the lane's own breaker
    (``market_bars_breaker_reason``); each defaults to "nothing held". A callback that raises is read as
    HELD (an unknown state is not a licence to ask). Its own window is ``market_bars.json`` beside the
    chain's ledgers, :data:`OWN_CAP_PER_60S` sends in 60 s. It does NOT read the option window: the option
    snapshot is a different endpoint, and the old check of it cost the watcher 1.9% of its cycles for
    nothing. It writes only its own file.

    ``clock`` is the wall clock the window is judged at: the lane runs after the tick but is handed the
    cycle's START instant, so a window judged there would be about 15 to 21 s behind the send. The windows
    are judged at the LATER of the caller's instant and ``clock()``; a clock that is absent, raises, is
    naive or runs behind the caller is not used.
    """

    def __init__(self, ledger_dir: str | Path | None = None, *,
                 chain_hold: Callable[[], str | None] | None = None,
                 tsla_bars_hold: Callable[[], str | None] | None = None,
                 own_hold: Callable[[], str | None] | None = None,
                 own_cap: int = OWN_CAP_PER_60S,
                 clock: Callable[[], dt.datetime] | None = None) -> None:
        directory = Path(ledger_dir) if ledger_dir is not None else _default_rate_ledger_dir()
        self._own = _RollingRequestLimiter(
            own_cap, None if directory is None else directory / _OWN_LEDGER)
        self._chain_hold = chain_hold
        self._tsla_bars_hold = tsla_bars_hold
        self._own_hold = own_hold
        self._clock = clock

    def _instant(self, now: dt.datetime) -> dt.datetime:
        if self._clock is None:
            return now
        try:
            wall = self._clock()
        except Exception:
            return now
        if not isinstance(wall, dt.datetime) or wall.tzinfo is None:
            return now
        return max(now, wall)

    @staticmethod
    def _held(callback: Callable[[], str | None] | None, what: str) -> str | None:
        if callback is None:
            return None
        try:
            reason = callback()
        except Exception:
            return f"{what} state could not be read"
        return f"{what} is held: {reason}" if reason else None

    def check(self, now: dt.datetime) -> str | None:
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        held = (self._held(self._chain_hold, "the TSLA chain")
                or self._held(self._tsla_bars_hold, "the TSLA bars reader")
                or self._held(self._own_hold, "the market lane"))
        if held:
            return held
        if self._own.remaining(self._instant(now)) <= 0:
            return "the market lane's own request window is spent"
        return None

    def sent(self, now: dt.datetime) -> None:
        """Count one send in the lane's OWN ledger."""
        self._own.record(self._instant(now))


# -------------------------------------------------------------------------------- the wall
class _Flight:
    """One batched bars request running on its own daemon thread."""

    __slots__ = ("abandoned", "error", "event", "started", "value")

    def __init__(self, started: float) -> None:
        self.started = started
        self.event = threading.Event()
        self.abandoned = False
        self.value: Any = None
        self.error: Exception | None = None


class _WallDeadlineBatch:
    """The venue reader's ``market_bars_fetch`` with a WALL deadline.

    The reader's connect (2 s) and read (3 s) timeouts bound single socket steps. They do not bound the
    DNS lookup, the number of addresses tried or a server that sends a byte every 3 s, so one request can
    hold the whole loop for minutes. A hung request cannot be stopped from outside its thread; the only fix
    is to STOP WAITING for it (the N3b entry of CLAUDE.md, applied to this lane with a slot of its own: a
    stuck market request must not silence the watcher's pre-market look, and the reverse).

    ``market_bars_fetch`` runs the real request on one daemon thread and waits at most the deadline and at
    most the room the cycle has left (:attr:`room_s`) less a second. On time it returns the answer, or
    re-raises the error the request raised. Past the deadline it returns ``None`` and the request is
    abandoned: a late answer is discarded (never written to any book), and the real method's own breaker
    bookkeeping, which runs inside the request, still counts a real failure. **One request at a time:**
    while an abandoned request lives a new call returns ``None`` at once with :attr:`last_note` saying so;
    no second request is sent and no threads pile up. :attr:`last_call_started` says whether the last call
    started a request at all, so the cycle's send count is true. One WARNING per episode and one ERROR if an
    abandoned request lives over ten minutes. ``threading.Thread`` and ``threading.Event`` only.
    """

    def __init__(self, quotes: Any, *, deadline_s: float = MARKET_BARS_DEADLINE_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._quotes = quotes
        self._deadline_s = float(deadline_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._flight: _Flight | None = None
        self._said_deadline = False
        self._said_stuck = False
        self.room_s: float | None = None
        self.last_note: str | None = None
        self.last_call_started = False

    def _deadline_for(self, count: int) -> float:
        base = self._deadline_s * (HISTORY_DEADLINE_FACTOR if count > _HISTORY_ABOVE else 1.0)
        room = self.room_s
        if room is not None:
            base = min(base, max(0.0, room - _ROOM_MARGIN_S))
        return base

    def market_bars_fetch(self, symbols: Any, count: int, *, now: dt.datetime) -> Any:
        self.last_note = None
        self.last_call_started = False
        with self._lock:
            flight = self._flight
            if flight is not None and flight.event.is_set():
                if flight.abandoned:                       # the episode is over
                    self._said_deadline = self._said_stuck = False
                self._flight = flight = None
            if flight is not None:
                age = self._clock() - flight.started
                self.last_note = f"previous request still in flight ({age:.0f} s)"
                if age > _STUCK_ERROR_AFTER_S and not self._said_stuck:
                    self._said_stuck = True
                    log.error("market lane: the abandoned bars request is still running after "
                              "%.0f s; the lane asks for nothing until it ends", age)
                return None
            room = self.room_s
            if room is not None and room < MIN_REQUEST_ROOM_S:
                self.last_note = f"only {max(0.0, room):.1f} s of the cycle is left; no request sent"
                return None
            deadline = self._deadline_for(int(count))
            flight = _Flight(self._clock())
            self._flight = flight
            self.last_call_started = True

        def work() -> None:
            try:
                flight.value = self._quotes.market_bars_fetch(symbols, count, now=now)
            except Exception as exc:                       # re-raised in the caller's thread
                flight.error = exc
            finally:
                flight.event.set()

        try:
            threading.Thread(target=work, name="market-lane-bars", daemon=True).start()
        except BaseException:                  # no thread could be started: free the slot, say so
            with self._lock:
                if self._flight is flight:
                    self._flight = None
                self.last_call_started = False
            raise
        arrived = flight.event.wait(deadline)
        with self._lock:
            if not arrived and flight.event.is_set():      # it landed as the wait ended
                arrived = True
            if arrived:
                if self._flight is flight:
                    self._flight = None
            else:
                flight.abandoned = True
                self.last_note = (f"no answer in {deadline:.1f} s; the loop moved on "
                                  "(the request may still run)")
                first = not self._said_deadline
                self._said_deadline = True
        if arrived:
            if flight.error is not None:
                raise flight.error
            return flight.value
        if first:
            log.warning("market lane: the bars request has not answered in %.1f s; the loop moved on "
                        "(the request may still run)", deadline)
        return None


# ------------------------------------------------------------------------------ the reader
class MarketBarReader:
    """What :class:`~tbot.data.webull_bars.WebullBarBook` needs of a reader, over ONE batched request.

    The book's contract is two methods: ``stock_bars_fetch(symbol, count, now=, end_time=)`` and
    ``bar_breaker_reason()``. Two books (SPY, QQQ) share one reader: the FIRST call of a cycle sends the
    one batched request for both symbols; the second call returns the cached answer for its symbol. A failed
    first request caches "no answer" for both: **no second request**. ``end_time`` is refused (the lane
    never pages back). A symbol that is not one of the two gets ``None`` and no request.

    **The batch size is the reader's, not the book's** (F16 fix round, review F4). One request has one
    ``count``, so it is the larger of what the two symbols need. A symbol needs: the 1,200-bar history when it
    has no bar at all, neither delivered in this process nor stored (a book seeds from disk before it asks);
    otherwise the minutes since its newest bar, plus three, at least ten. A symbol that the venue answered
    without a bar for :data:`SILENT_AFTER_CYCLES` asked cycles in a row is **silent**: it needs only the short
    window (ten bars), it is said once (WARNING), it is asked for its long history once every
    :data:`SILENT_RETRY_S`, and a return is said once (INFO). The book's own ``count`` is not used: a book
    that never delivered asks 1,200 for ever, which is the mistake.

    ``bar_breaker_reason`` is what makes a held cycle a recorded cycle: it returns why the gate said no
    this cycle, or why this cycle's request gave nothing, or the lane breaker's reason, so the book writes
    a ``serve`` line with ``answered: false`` and the reason in ``problem``, and no bar. (The book writes
    ``asked: true`` on that line although nothing was sent; the reason is in ``problem``.)
    """

    def __init__(self, quotes: Any, wall: _WallDeadlineBatch | None = None, *,
                 stored_newest: Callable[[str, dt.datetime], dt.datetime | None] | None = None) -> None:
        self._quotes = quotes
        self._wall = wall if wall is not None else _WallDeadlineBatch(quotes)
        self._stored_newest = stored_newest
        self._hold: str | None = None
        self._note: str | None = None
        self._batch_at: dt.datetime | None = None
        self._answer: dict[str, Any] | None = None
        self._last_ok: dict[str, dt.datetime] = {}
        self._misses: dict[str, int] = {}
        self._silent_since: dict[str, dt.datetime] = {}
        self._probe_at: dict[str, dt.datetime] = {}
        self.request_started = False

    # ----------------------------------------------------------------- the cycle
    def begin_cycle(self, at: dt.datetime, *, hold: str | None = None,
                    room_s: float | None = None) -> None:
        """Forget the last cycle. ``hold`` is the gate's reason to yield (``None``: free to ask)."""
        self._hold = hold or None
        self._note = None
        self._batch_at = None
        self._answer = None
        self.request_started = False
        self._wall.room_s = room_s

    @staticmethod
    def _gap_count(since: dt.datetime, now: dt.datetime) -> int:
        minutes = math.ceil(max(0.0, (now - since).total_seconds()) / 60)
        return max(_MIN_COUNT, min(_BOOT_COUNT, minutes + _COUNT_PAD_MINUTES))

    def _need(self, symbol: str, now: dt.datetime) -> int:
        """Bars this symbol needs. Sets the probe time of a silent symbol when it returns the long history."""
        since = self._last_ok.get(symbol)
        if since is None and self._stored_newest is not None:
            try:
                since = self._stored_newest(symbol, now)
            except Exception:                    # a disk that cannot be read is no stored bar
                since = None
        wanted = _BOOT_COUNT if since is None else self._gap_count(since, now)
        silent_at = self._silent_since.get(symbol)
        if silent_at is None:
            return wanted
        if (now - self._probe_at.get(symbol, silent_at)).total_seconds() >= SILENT_RETRY_S:
            self._probe_at[symbol] = now
            return wanted
        return _MIN_COUNT

    def _note_delivery(self, answer: dict[str, Any], now: dt.datetime) -> None:
        for sym in MARKET_SYMBOLS:
            fetch = answer.get(sym)
            if fetch is not None and getattr(getattr(fetch, "series", None), "bars", None):
                self._last_ok[sym] = now
                self._misses[sym] = 0
                if self._silent_since.pop(sym, None) is not None:
                    self._probe_at.pop(sym, None)
                    log.info("market lane: %s delivers again; the back-off is over", sym)
                continue
            self._misses[sym] = self._misses.get(sym, 0) + 1
            if self._misses[sym] >= SILENT_AFTER_CYCLES and sym not in self._silent_since:
                self._silent_since[sym] = now
                log.warning("market lane: %s has delivered no bar in %d asked cycles; backing off: the "
                            "short window (%d bars) sets the size of the request, and its long history "
                            "is asked once every %.0f minutes (said once for this episode)",
                            sym, self._misses[sym], _MIN_COUNT, SILENT_RETRY_S / 60.0)

    # ---------------------------------------------------------- the book's contract
    def stock_bars_fetch(self, symbol: str, count: int = 200, *, now: dt.datetime,
                         end_time: dt.datetime | None = None) -> Any | None:
        """The cached answer for ``symbol``; the first call of a cycle sends the batch. ``count`` (the
        book's own) is not used: the reader sizes the batch (see the class)."""
        if symbol not in MARKET_SYMBOLS or end_time is not None or self._hold is not None:
            return None
        if self._batch_at is not None and now == self._batch_at:
            return None if self._answer is None else self._answer.get(symbol)
        self._batch_at = now
        self._answer = None
        try:
            asked = max(self._need(s, now) for s in MARKET_SYMBOLS)
        except (TypeError, ValueError, OverflowError):
            asked = _BOOT_COUNT
        try:
            answer = self._wall.market_bars_fetch(MARKET_SYMBOLS, asked, now=now)
        except Exception as exc:                  # a cycle never raises; the book records the problem
            self._note = f"the market bars request raised {type(exc).__name__}"
            answer = None
        self.request_started = self.request_started or self._wall.last_call_started
        if not isinstance(answer, dict):
            self._note = (self._note or self._wall.last_note
                          or self._reason_from_quotes() or "the market bars endpoint gave no answer")
            return None
        self._answer = answer
        self._note_delivery(answer, now)
        return answer.get(symbol)

    def _reason_from_quotes(self) -> str | None:
        try:
            return self._quotes.market_bars_breaker_reason() or None
        except Exception:
            return None

    def bar_breaker_reason(self) -> str | None:
        return self._hold or self._note or self._reason_from_quotes()


# ---------------------------------------------------------------------------------- the lane
class MarketLane:
    """One per process: the two books, the reader and the gate. Never raises."""

    def __init__(self, *, quotes: Any, recorder: BarBook | None, gate: MarketLaneGate | None = None,
                 wall: _WallDeadlineBatch | None = None) -> None:
        self.gate = gate if gate is not None else MarketLaneGate()
        self.reader = MarketBarReader(quotes, wall, stored_newest=self._stored_newest)
        self.books: dict[str, WebullBarBook] = {
            symbol: WebullBarBook(self.reader, symbol=symbol, recorder=recorder,
                                  source=MARKET_SOURCES[symbol])
            for symbol in MARKET_SYMBOLS}
        self.cycles = 0
        self.asked = 0
        self.answered = 0
        self.yielded = 0
        self.failed_in_a_row = 0
        self.last_answered_at: dt.datetime | None = None
        self.last_problem: str | None = None
        self._window: dict[str, int] = {"cycles": 0, "asked": 0, "answered": 0, "yielded": 0,
                                        "no_answer": 0}
        self._window_reasons: dict[str, int] = {}
        self._last_logged: dt.datetime | None = None
        self._ep_kind: str | None = None             # "room" or "hold": the lane is not asking
        self._ep_cycles = 0

    def _stored_newest(self, symbol: str, now: dt.datetime) -> dt.datetime | None:
        """The start of the newest FINAL stored bar of ``symbol`` (seeding its book from disk first), or ``None``:
        the reader sizes its first request from this, so a symbol with bars on disk asks for the minutes it
        missed and only a symbol with none asks for the history."""
        book = self.books[symbol]
        book.seed(now)
        return book.series("1m", now).newest_final_ts

    # ------------------------------------------------------------------------- the cycle
    @staticmethod
    def in_window(at: dt.datetime) -> bool:
        """From the open to a few minutes after the bell, from the exchange calendar alone."""
        session = session_for(at.astimezone(ET).date())
        return (session is not None
                and session.open <= at < session.close + dt.timedelta(seconds=_LATE_AFTER_CLOSE_S))

    def run_cycle(self, at: dt.datetime, *, room_s: float | None = None) -> dict[str, Any]:
        """One cycle at the cycle clock ``at`` (aware): the gate, then at most ONE request for both
        symbols, then what it earned recorded. Never raises. Returns a small summary."""
        try:
            return self._run_cycle(at, room_s)
        except Exception:
            log.exception("market lane: the cycle failed; the loop goes on")
            return {"error": True}

    def _run_cycle(self, at: dt.datetime, room_s: float | None) -> dict[str, Any]:
        if not isinstance(at, dt.datetime) or at.tzinfo is None:
            log.warning("market lane: the cycle clock %r is naive (no timezone); ignored, not guessed",
                        at)
            return {"skipped": "naive clock"}
        if not self.in_window(at):
            self._ep_kind, self._ep_cycles = None, 0       # the session's end ends an episode, silently
            return {"skipped": "outside the session"}
        if isinstance(room_s, bool) or not isinstance(room_s, (int, float)) \
                or math.isnan(room_s) or room_s == math.inf:
            room_s = None                       # no limit; NaN, a string or infinity is not zero
        if room_s is not None and room_s < MIN_REQUEST_ROOM_S:
            self._count_skip("no room")
            why = f"only {max(0.0, room_s):.1f} s of the cycle is left"
            self._episode("room", why)
            return {"skipped": why}
        hold = self.gate.check(at)
        self._episode("hold" if hold is not None else None, hold or "")
        self.reader.begin_cycle(at, hold=hold, room_s=room_s)
        outcomes: dict[str, RefreshOutcome] = {s: b.refresh(at) for s, b in self.books.items()}
        if self.reader.request_started:
            self.gate.sent(at)
        return self._account(at, hold, outcomes)

    # --------------------------------------------------------------------------- the account
    def _episode(self, kind: str | None, why: str) -> None:
        """Say ONCE (INFO) when the lane stops asking (no room, or the gate says no), and once when it asks again:
        a lane that only yields was silent (review F5), and a hole in the tape is the product here."""
        if kind == self._ep_kind:
            if kind is not None:
                self._ep_cycles += 1
            return
        if self._ep_kind is not None:
            log.info("market lane: asking again after %d cycle(s) with no request", self._ep_cycles)
        self._ep_kind, self._ep_cycles = kind, (1 if kind is not None else 0)
        if kind is not None:
            log.info("market lane: not asking this cycle (%s); said once for the episode, and again "
                     "when the lane asks again", why)

    def _count_skip(self, why: str) -> None:
        self._window_reasons[why] = self._window_reasons.get(why, 0) + 1

    def _account(self, at: dt.datetime, hold: str | None,
                 outcomes: dict[str, RefreshOutcome]) -> dict[str, Any]:
        asked = any(o.asked for o in outcomes.values()) and hold is None
        answered = bool(outcomes) and all(o.answered for o in outcomes.values())
        # a request-level failure is a cycle in which NO symbol was answered; one symbol that the venue
        # leaves out of its answer is the reader's silent-symbol episode, said once, not a failed cycle
        answered_any = any(o.answered for o in outcomes.values())
        problem = next((o.problem for o in outcomes.values() if o.problem), None)
        self.cycles += 1
        self._window["cycles"] += 1
        if hold is not None:
            self.yielded += 1
            self._window["yielded"] += 1
            self._count_skip(hold)
        elif asked:
            self.asked += 1
            self._window["asked"] += 1
            if answered:
                self.answered += 1
                self._window["answered"] += 1
                self.last_answered_at = at
            else:
                self._window["no_answer"] += 1
        self.last_problem = problem
        if asked and not answered_any:
            self.failed_in_a_row += 1
            n = self.failed_in_a_row
            if n == _WARN_AFTER_FAILED_CYCLES or (
                    n > _WARN_AFTER_FAILED_CYCLES and n % _WARN_EVERY_FAILED_CYCLES == 0):
                log.warning("market lane: no usable answer for %d asked cycle(s) in a row (%s); "
                            "nothing is recorded for those minutes, and the next request asks for "
                            "the minutes it missed", n, problem or "no problem named")
        elif asked and answered_any:
            if self.failed_in_a_row >= _WARN_AFTER_FAILED_CYCLES:
                log.info("market lane: answered again after %d cycle(s)", self.failed_in_a_row)
            self.failed_in_a_row = 0
        self._summarise(at)
        return {"asked": asked, "answered": answered, "yielded": hold is not None,
                "problem": problem}

    def _summarise(self, at: dt.datetime) -> None:
        if self._last_logged is not None and (at - self._last_logged).total_seconds() < _LOG_EVERY_S:
            return
        first = self._last_logged is None
        self._last_logged = at
        if first:
            self._window = {k: 0 for k in self._window}   # the first line says "started", not a window
            self._window_reasons = {}
            log.info("market lane: first in-session cycle at %s", at.astimezone(ET).strftime("%H:%M:%S ET"))
            return
        w = self._window
        reasons = "; ".join(f"{n}x {why}" for why, n in sorted(self._window_reasons.items(),
                                                                key=lambda kv: -kv[1])[:3]) or "none"
        newest = {s: b.series("1m", at).newest_final_ts for s, b in self.books.items()}
        shown = ", ".join(f"{s} {'-' if t is None else t.astimezone(ET).strftime('%H:%M')}"
                          for s, t in newest.items())
        log.info("market lane: last hour: %d cycles, asked %d, both answered %d, no answer %d, "
                 "yielded %d (%s); newest final minute: %s", w["cycles"], w["asked"], w["answered"],
                 w["no_answer"], w["yielded"], reasons, shown)
        self._window = {k: 0 for k in self._window}
        self._window_reasons = {}

    # ------------------------------------------------------------------------------ the page
    def status(self) -> dict[str, Any]:
        """Counters for the log and tests. Display only: nothing that decides reads it."""
        return {"cycles": self.cycles, "asked": self.asked, "answered": self.answered,
                "yielded": self.yielded, "failed_in_a_row": self.failed_in_a_row,
                "last_answered_at": self.last_answered_at, "last_problem": self.last_problem}

    def describe_boot(self) -> str:
        return ("market lane: ON, record only (it places no order, and nothing that trades reads it). "
                "It records SPY and QQQ one-minute bars (category US_ETF): ONE batched request each "
                "cycle, in session only, after the tick, as a class-B step with its own 8 s wall and "
                "its own breaker (3 failures: 300 s; one HTTP 429: 900 s; the chain, the held read, the "
                "TSLA bars and the watcher are not affected). About 390 requests a session. Files: "
                "bars/webull-SPY-<date>.jsonl and bars/webull-QQQ-<date>.jsonl. The MACD/RSI watcher "
                "stays TSLA-only. NOT a measured edge: no market reading has predicted TSLA here "
                "(docs/audit/research/spy-qqq-market-reading-2026-11-24.md). Rollback: set "
                "market_reading_enabled to false, then restart.")
