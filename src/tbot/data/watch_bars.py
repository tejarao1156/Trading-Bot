"""The request gate and the constants of the record-only MACD/RSI watcher's pre-market look.

**SPY and QQQ were removed on 20 Nov 2026 (N13).** The operator, 19 Nov 2026 11:07 ET: "I don't
want that to trade for spy and qqq, right? Add to a plan, remove it." The watcher no longer keeps a
bar book per symbol, so this module no longer builds one: ``ShadowBarReader``, ``build_book`` and
``source_for`` are gone, and ``SYMBOL_CATEGORY`` holds TSLA alone. In session the watcher sends no
request at all; before the open it asks for TSLA's pre-market bars, through
:meth:`WebullQuotes.shadow_bars_fetch` (the record-only lane, with its OWN breaker). Nothing here
imports a trade client, an order type or the risk engine: ``test_a_shadow_trade_sent_an_order``
holds the watcher's import closure to that.

**The request budget, stated.** At most ONE bars request per symbol per :data:`PREMARKET_EVERY_S`
before the open (the first step of the day asks for the regular-session history, every later one for
the pre-market), and none in session. TSLA's scan asks 27 / 31 / 33 option requests (p50 / p90 /
max) of the shared window. The bars endpoint is a different endpoint with its own venue limit, but
the key is one, so the watcher is a guest: :class:`RequestGate` lets it ask only when (a) the TSLA
chain is not in a breaker, (b) the TSLA bars book is not in a breaker, (c) the shared
option-snapshot window the chain counts in (``<TBOT_CHAIN_RATE_DIR>/option_snapshot.json``, read,
never written) has at least :data:`MIN_OPTION_ROOM` requests free, which is the held-position
watch's own ceiling, so a lot being watched always has the window first, and (d) its own ledger
(``shadow_bars.json`` beside it) shows fewer than :data:`OWN_CAP_PER_60S` sends in the last 60 s.
When it yields, the cycle is recorded as skipped with the reason; it never waits and never retries.
The watcher writes NOTHING to the chain's ledger: the chain's window is the chain's.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from pathlib import Path

from tbot.data.webull_chain import (
    SNAPSHOT_REQUESTS_PER_60S,
    WATCH_NOISE_RESERVE,
    _default_rate_ledger_dir,
    _RollingRequestLimiter,
)

log = logging.getLogger(__name__)

__all__ = [
    "HISTORY_COUNT",
    "MIN_OPTION_ROOM",
    "OWN_CAP_PER_60S",
    "PREMARKET_EVERY_S",
    "SYMBOL_CATEGORY",
    "RequestGate",
    "category_for",
]

SYMBOL_CATEGORY: dict[str, str] = {"TSLA": "US_STOCK"}
"""The venue category per watched symbol: TSLA alone since 20 Nov 2026 (N13; SPY and QQQ, ``US_ETF``,
were removed). A symbol not listed is not asked: the watcher's universe is this table."""

MIN_OPTION_ROOM = 12
"""Free requests the shared option-snapshot window must show for the watcher to ask. Twelve is the
held-position watch's own ceiling (``watch_max_requests_per_60s``), so while the chain and a held
lot's watch are using the window the watcher yields. After a normal scan (27-33 of 60) 27-33 are
free; after a cold first cycle (up to 60) none."""

OWN_CAP_PER_60S = 6
"""The watcher's own sends in any rolling 60 s, all symbols together. TSLA alone is at most one
a cycle, and none in session; six leaves room for a restart or a pre-market refresh without ever
approaching the venue's limit."""

HISTORY_COUNT = 1200
"""Minutes asked for in the one history request of the pre-market look. It is the reader's own
maximum (``BAR_COUNT_MAX`` in the Webull quotes module; a test holds the two equal), written here
so that this side of the wiring never imports that module: only the application may."""

PREMARKET_EVERY_S = 300.0
"""Seconds between one symbol's pre-market requests (08:00 to the open): the pre-market minutes
change slowly and the analysis needs no more."""

_OWN_LEDGER = "shadow_bars.json"
_CHAIN_LEDGER = "option_snapshot.json"


def category_for(symbol: str) -> str | None:
    """The venue category for ``symbol``, or ``None`` when it is not a watched symbol."""
    return SYMBOL_CATEGORY.get((symbol or "").strip().upper())


class RequestGate:
    """May the watcher send a bars request now? ``None`` yes, else the reason it yields.

    Pure of the network: it reads two ledger files and two callbacks. ``chain_hold`` is
    ``WebullChainBuilder.hold_reason`` (the chain's breaker) and ``tsla_bars_hold`` is the TSLA
    bars reader's ``bar_breaker_reason``; both default to "nothing held". A callback that raises
    is read as HELD (an unknown state is not a licence to ask).

    ``clock`` (WATCH-GATE-CLOCK, 19 Oct 2026) is the wall clock the windows are judged at. The
    watcher runs AFTER the tick but is handed the cycle's START instant. The chain stamps each
    send with the cycle start plus the seconds spent inside the scan
    (``WebullChainBuilder._dispatch_instant``), so a stamp is about 1.2 to 1.6 s BEHIND the wall
    clock (independent verifier, live ledger, 19 Oct 2026); it is not 15 to 22 s ahead of the
    cycle start. The limiter counts a window of (t - 60 s, t + 120 s] around the judging instant
    ``t``. The cycle period is 60.2 s. Judged at the cycle start, that window held all of this
    cycle's scan (stamped after ``t``, inside the 120 s skew allowance) and nearly all of last
    cycle's scan (only its first 0.2 s fell out): two scans counted, 0 of 48 free, and the watcher
    asked nothing all session. The windows are judged at the LATER of the caller's instant and
    ``clock()``. A clock that is absent, raises, is naive or runs behind the caller is not used,
    which can only count more of the chain's sends, never fewer.
    """

    def __init__(self, ledger_dir: str | Path | None = None, *,
                 chain_hold: Callable[[], str | None] | None = None,
                 tsla_bars_hold: Callable[[], str | None] | None = None,
                 min_option_room: int = MIN_OPTION_ROOM,
                 own_cap: int = OWN_CAP_PER_60S,
                 option_cap: int = SNAPSHOT_REQUESTS_PER_60S,
                 clock: Callable[[], dt.datetime] | None = None) -> None:
        directory = Path(ledger_dir) if ledger_dir is not None else _default_rate_ledger_dir()
        # Two limiter OBJECTS on two files. The chain's file is only ever read here
        # (`remaining`); `record` is never called on it, so the watcher cannot spend the
        # chain's window. The watcher's own file is the only one it writes.
        self._chain = _RollingRequestLimiter(
            option_cap, None if directory is None else directory / _CHAIN_LEDGER)
        self._own = _RollingRequestLimiter(
            own_cap, None if directory is None else directory / _OWN_LEDGER)
        self._chain_hold = chain_hold
        self._tsla_bars_hold = tsla_bars_hold
        self._min_room = max(int(min_option_room), int(WATCH_NOISE_RESERVE))
        self.option_cap = int(option_cap)
        self._clock = clock

    def _instant(self, now: dt.datetime) -> dt.datetime:
        """The instant a window is judged at: the later of ``now`` and the wall clock."""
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
                or self._held(self._tsla_bars_hold, "the TSLA bars reader"))
        if held:
            return held
        at = self._instant(now)
        room = self._chain.remaining(at)
        if room < self._min_room:
            return (f"the TSLA chain's request window has {room} of {self.option_cap} free "
                    f"(the watcher needs {self._min_room}); the chain and a held lot come first")
        if self._own.remaining(at) <= 0:
            return "the watcher's own request window is spent"
        return None

    def sent(self, now: dt.datetime) -> None:
        """Count one send in the watcher's OWN ledger. Never the chain's."""
        self._own.record(self._instant(now))

    def chain_room(self, now: dt.datetime) -> int:
        """Free requests in the chain's window, for the record. Read-only."""
        return self._chain.remaining(self._instant(now))
