"""The record-only MACD/RSI watcher: TSLA's pre-market look and TSLA's second, record-only profile.

**SPY and QQQ were removed on 20 Nov 2026 (N13).** The operator, 19 Nov 2026 11:07 ET: "I don't
want that to trade for spy and qqq, right? Add to a plan, remove it." The watcher no longer keeps a
bar book per symbol, no longer asks the venue for SPY or QQQ bars and no longer records shadow
trades for them. In session it sends NO request at all. The stored SPY and QQQ files under
``<data_dir>/macd_rsi_watch/`` and ``<data_dir>/bars/`` stay on disk as history.
``test_the_watcher_still_asked_for_spy_and_qqq_bars`` holds this with a fake clock.

**What it does, once per cycle, after the tick.** From 08:00 ET to the bell it records, for TSLA,
the state of RSI / MACD / ADX at the previous close and what the rule would look for at the open
(one bars request every five minutes before the open; none after). In session it runs TSLA's second,
record-only profile (``learned_15m``, ``tbot.shadow_learning.compute.macd_rsi_watch``): it reads the
application's own TSLA tape (no request), asks the learned rule about the newest closed 15-minute
bar, and records the answer; a CALL becomes a SHADOW trade (entry at the next minute's open, exits by
the rule's own exit, the target, two hours and the 15:40 flatten) graded on the underlying in basis
points. Everything goes to ``<data_dir>/macd_rsi_watch/`` (``tbot.storage.watch_log``) and is read by
``GET /api/watch_macd_rsi`` and the MACD/RSI tab.

**It cannot trade.** It imports no broker, no order type, no risk engine and no intent; it holds a
``WebullQuotes`` (read-only: a data client that has no ``submit``) and asks it for bars only. Nothing
it writes is read by anything that decides. ``test_a_shadow_trade_sent_an_order`` holds that by the
module's import closure. It is a paper experiment on a rule with no measured edge
(``docs/audit/research/macd-rsi-2026-10-18.md``); the operator decided to run it.

**Pinned off for real money.** ``macd_rsi_watch_enabled`` false, a prod profile or any real-money
venue's credentials (``tbot.config.active_profile`` / ``real_money_venues``) make :meth:`run_cycle` do
nothing at all, whatever a settings row or a ``TBOT_`` line says
(``test_the_watcher_ran_with_real_money_credentials``): the same pin the strategy has, applied to a
component that only records, because a record-only component that can reach a real-money host is
still a request on that account's key.

**A request cannot hold the loop (N3b, 20 Nov 2026).** The two timeouts of the venue client bound
single socket steps, not DNS, not the number of addresses tried and not a slow trickle of bytes. A
request made through :class:`_WallDeadlineQuotes` waits at most ``bars_deadline_s`` (8 s, 15 s for a
history of more than 200 bars) and at most the room the cycle has left; past that the loop moves on
and the request is abandoned on its own daemon thread (one at a time). Module constants, not locked
to paper in code: no prod pin and no settings row; the watcher itself is pinned off for real money
(above). Rollback: ``bars_deadline_s=None`` (a code change) or revert the commit, then a restart.
``bars_deadline_s=None`` restores the direct call of the reader on the loop's own thread
(``test_the_rollback_argument_still_wrapped_the_reader``) and nothing else: the ``room_s`` skip
(a pre-market request is not sent with under :data:`MIN_REQUEST_ROOM_S` left) belongs to the tail
budget (N3a), is not part of that rollback and stays
(``test_the_room_skip_did_not_survive_the_rollback_argument``).

**The four things.** *Writer / cycle*: this class, once per cycle, called by the application after
the tick (never before the TSLA exits), inside its own ``try``. *Reader*: ``/api/watch_macd_rsi``
and the page. *Across a restart*: the day's file is the state (pending signals, open trades, caps
and grades are rebuilt from it) and the pre-market look is asked again at once. *Per venue /
symbol*: every row and file carries its symbol; the category is ``US_STOCK`` for TSLA.

**A cycle never raises.** :meth:`run_cycle` catches everything; a symbol that fails is recorded and
the next one still runs.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.bars import Bar
from tbot.data.watch_bars import (
    HISTORY_COUNT,
    PREMARKET_EVERY_S,
    RequestGate,
    category_for,
)
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.macd_rsi_watch import (
    LEARNED_NAME,
    SHADOW_HORIZONS_MIN,
    WATCHED_SYMBOLS,
    check_caps,
    core,
    entry_for,
    grade_horizon,
    learned_decision,
    learned_signal_row,
    learned_spec,
    params_from_config,
    premarket_analysis,
    profile_for,
    profile_view,
    scan_exit,
)
from tbot.storage.watch_log import WatchLog

log = logging.getLogger(__name__)

__all__ = [
    "HISTORY_DEADLINE_FACTOR",
    "MIN_REQUEST_ROOM_S",
    "PREMARKET_COUNT",
    "PREMARKET_FROM",
    "PREMARKET_RECORD_FROM",
    "WATCHER_BARS_DEADLINE_S",
    "MacdRsiWatcher",
    "watcher_allowed",
]

PREMARKET_FROM = dt.time(8, 0)
"""Eastern. The pre-market look starts here (the operator: "start from the pre-market")."""

PREMARKET_RECORD_FROM = dt.time(9, 20)
"""Eastern. The day's recorded pre-market look is the last one at or before the first cycle at or
after this time (once a day per symbol): the final look before the open."""

PREMARKET_COUNT = 400
"""Minutes asked for in each pre-market step after the first: 04:00 to 09:30 is 330 minutes, and
the rest is the tail of the previous session."""

_AFTER_CLOSE = dt.timedelta(minutes=10)
"""Cycles keep running this long after the bell so the books finalise and the last grades land."""

WATCHER_BARS_DEADLINE_S = 8.0
"""Wall seconds a pre-market bars request may take before the loop moves on (N3b): the connect
timeout (2 s) plus the read timeout (3 s) plus 3 s for the DNS lookup and the TLS handshake, which
neither timeout covers. A healthy request takes 0.5 to 2 s. A module constant, not a setting."""

HISTORY_DEADLINE_FACTOR = 15.0 / 8.0
"""A request for more than :data:`_HISTORY_ABOVE` bars (the pre-market history, 400 to 1,200 bars)
waits this many times as long: 15 s at the default deadline."""

_HISTORY_ABOVE = 200
"""Bars. A request for more than this is a history request and gets the longer deadline."""

MIN_REQUEST_ROOM_S = 2.0
"""A pre-market request is not sent when the cycle has less room than this left (the deadline then
has under a second to work with): the watcher records the skip and still runs its local work."""

_ROOM_MARGIN_S = 1.0
"""Kept free of the cycle's room when the deadline is cut to it."""

_STUCK_ERROR_AFTER_S = 600.0
"""An abandoned request still alive after this long is said once, as an ERROR."""


def watcher_allowed(config: Mapping[str, Any], env: Mapping[str, str] | None = None
                    ) -> tuple[bool, str]:
    """``(True, "")`` when the watcher may run, else ``(False, why)``.

    Off when ``macd_rsi_watch_enabled`` is not exactly ``True``, and off on a prod profile or with
    any real-money venue's credentials in the environment, whatever the row says.
    """
    from tbot.config import PROD, active_profile, real_money_venues

    source = os.environ if env is None else env
    if config.get("macd_rsi_watch_enabled", True) is not True:
        return False, "macd_rsi_watch_enabled is not true"
    venues = real_money_venues(source)
    if venues:
        return False, f"pinned off: credentials for {', '.join(venues)} are present"
    if active_profile(source) == PROD:
        return False, "pinned off: this is a prod profile"
    return True, ""


class _Flight:
    """One bars request running on its own daemon thread."""

    __slots__ = ("abandoned", "error", "event", "started", "symbol", "value")

    def __init__(self, symbol: str, started: float) -> None:
        self.symbol = symbol
        self.started = started
        self.event = threading.Event()
        self.abandoned = False
        self.value: Any = None
        self.error: Exception | None = None


class _WallDeadlineQuotes:
    """The venue reader with a WALL deadline on its record-only bars request (N3b).

    **Why.** The reader's connect (2 s) and read (3 s) timeouts bound single socket steps. They do
    not bound the DNS lookup, the number of addresses tried or a server that sends a byte every
    3 s, so one request can hold the whole loop for minutes. A hung request cannot be stopped from
    outside its thread; the only fix here is to STOP WAITING for it.

    **How.** ``shadow_bars_fetch`` runs the real request on one daemon thread and waits for it for
    at most the deadline (and at most the room the cycle has left, :attr:`room_s`, less a second).
    On time it returns the answer, or re-raises the error the request raised, exactly as a direct
    call would. Past the deadline it returns ``None`` and the request is abandoned: a late answer
    is discarded (never written to any book), and the real method's own breaker bookkeeping, which
    runs inside the request, still counts a real failure. **One request at a time:** while an
    abandoned request is alive a new call returns ``None`` at once with :attr:`last_note` saying so;
    no second request is sent and no threads pile up. Every other attribute passes through to the
    reader (the breaker reason, the gate wiring). :attr:`last_call_started` says whether the last
    call sent a request at all, so the cycle's "asked" count is true.

    **Said, not silent.** One WARNING per episode (an episode ends when the abandoned request ends)
    and one ERROR if an abandoned request lives over ten minutes. ``threading.Thread`` and
    ``threading.Event`` only: no executor and none of its method names appear in this file
    (``tests/test_r17_same_day_nothing_held.py`` fails on that text). It sends no order and no write: it calls
    ``shadow_bars_fetch`` and nothing else.
    """

    def __init__(self, quotes: Any, *, deadline_s: float,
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

    def __getattr__(self, name: str) -> Any:
        # Only reached for a name this object does not have: everything else is the reader's.
        if name.startswith("__") or name == "_quotes":
            raise AttributeError(name)
        return getattr(self._quotes, name)

    def _deadline_for(self, count: int) -> float:
        base = self._deadline_s * (HISTORY_DEADLINE_FACTOR if count > _HISTORY_ABOVE else 1.0)
        room = self.room_s
        if room is not None:
            base = min(base, max(0.0, room - _ROOM_MARGIN_S))
        return base

    def shadow_bars_fetch(self, symbol: str, count: int = 200, *, now: dt.datetime,
                          category: str = "US_STOCK", sessions: str = "RTH") -> Any:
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
                self.last_note = f"previous request still in flight ({flight.symbol}, {age:.0f} s)"
                if age > _STUCK_ERROR_AFTER_S and not self._said_stuck:
                    self._said_stuck = True
                    log.error("macd_rsi watcher: the abandoned bars request for %s is still "
                              "running after %.0f s; the watcher asks for nothing until it ends",
                              flight.symbol, age)
                return None
            deadline = self._deadline_for(int(count))      # before the slot is taken: it may raise
            flight = _Flight(symbol, self._clock())
            self._flight = flight
            self.last_call_started = True

        def work() -> None:
            try:
                flight.value = self._quotes.shadow_bars_fetch(
                    symbol, count, now=now, category=category, sessions=sessions)
            except Exception as exc:                       # re-raised in the caller's thread
                flight.error = exc
            finally:
                flight.event.set()

        try:
            threading.Thread(target=work, name="macd-rsi-watcher-bars", daemon=True).start()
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
            log.warning("macd_rsi watcher: the bars request for %s has not answered in %.1f s; "
                        "the loop moved on (the request may still run)", symbol, deadline)
        return None


class MacdRsiWatcher:
    """One per process. It holds no market state of its own: everything is rebuilt from disk."""

    def __init__(self, *, quotes: Any, data_dir: str | Path, config: Mapping[str, Any],
                 env: Mapping[str, str] | None = None, gate: RequestGate | None = None,
                 watch_log: WatchLog | None = None, core_module: Any = None,
                 tsla_bars: Callable[[dt.datetime], Sequence[Bar] | None] | None = None,
                 bars_deadline_s: float | None = WATCHER_BARS_DEADLINE_S) -> None:
        """``tsla_bars(now)`` returns TSLA's final one-minute bars from the application's own
        bar book (``None`` or an empty list when it has none). It adds NO request: the learned
        shadow profile reads the very tape the TSLA exits read, never a second copy.

        ``bars_deadline_s`` is the wall deadline of a pre-market bars request (N3b; a history
        request waits :data:`HISTORY_DEADLINE_FACTOR` times as long). ``None`` calls the reader
        directly, as before N3b (tests and the rollback); the ``room_s`` skip of :meth:`run_cycle`
        still applies, because it is not part of that rollback."""
        self._tsla_bars = tsla_bars
        self._quotes = (_WallDeadlineQuotes(quotes, deadline_s=bars_deadline_s)
                        if quotes is not None and bars_deadline_s is not None else quotes)
        self._config = dict(config)
        self._env = env
        self._core = core_module
        self.log = watch_log if watch_log is not None else WatchLog(data_dir)
        self._gate = gate if gate is not None else RequestGate()
        self._params = params_from_config(self._config)
        self._premarket_next: dict[str, dt.datetime] = {}
        self._premarket_last: dict[tuple[dt.date, str], dict[str, Any]] = {}
        self._pre_history: dict[tuple[dt.date, str], list] = {}
        self._premarket_done: set[tuple[dt.date, str]] = set()
        self.cycles = 0
        self.last_problem: str | None = None

    # ------------------------------------------------------------------ the cycle
    def run_cycle(self, now: dt.datetime, *, room_s: float | None = None) -> dict[str, Any]:
        """One cycle at the cycle clock ``now`` (aware). Never raises. Returns a summary.

        ``room_s`` is the time the loop has left in this cycle (N3a/N3b): a pre-market request
        waits at most that less a second, and is not sent at all under
        :data:`MIN_REQUEST_ROOM_S`; the local work always runs. ``None`` (the default) is no
        limit beyond the request's own deadline."""
        summary: dict[str, Any] = {"ran": False, "why": None, "symbols": {}}
        if isinstance(room_s, bool) or not isinstance(room_s, (int, float)) \
                or not math.isfinite(room_s):
            room_s = None        # a room that is not a number says nothing: no limit, not zero
        try:
            if not isinstance(now, dt.datetime) or now.tzinfo is None:
                summary["why"] = "the cycle clock has no timezone; nothing ran"
                return summary
            ok, why = watcher_allowed(self._config, self._env)
            if not ok:
                summary["why"] = why
                return summary
            if self._quotes is None:
                summary["why"] = "no Webull data reader; the watcher has nothing to ask"
                return summary
            day = market_date(now)
            session = session_for(day)
            local = now.astimezone(ET)
            if session is None:
                summary["why"] = "the market is closed today"
                return summary
            if local.time() < PREMARKET_FROM or now >= session.close + _AFTER_CLOSE:
                summary["why"] = "outside the watcher's hours (08:00 ET to ten minutes after the close)"
                return summary
            summary["ran"] = True
            self.cycles += 1
            if isinstance(self._quotes, _WallDeadlineQuotes):
                self._quotes.room_s = room_s
            if now < session.open:
                for symbol in WATCHED_SYMBOLS:
                    summary["symbols"][symbol] = self._guarded(
                        symbol, lambda s=symbol: self._premarket_cycle(
                            s, now, day, session, room_s=room_s))
            else:
                # In session the watcher sends no request (N13): TSLA's learned profile reads the
                # application's own tape, and the pre-market look is recorded from memory.
                if self._tsla_bars is not None:
                    summary["symbols"]["TSLA"] = self._guarded(
                        "TSLA", lambda: self._learned_cycle("TSLA", now, day))
                for symbol in WATCHED_SYMBOLS:
                    self._guarded(symbol, lambda s=symbol: self._record_premarket(s, day, now))
        except Exception as exc:                      # a cycle never raises
            self.last_problem = f"{type(exc).__name__}: {exc}"
            log.exception("macd_rsi watcher: the cycle failed")
            summary["why"] = f"the watcher cycle failed: {type(exc).__name__}"
        return summary

    def _guarded(self, symbol: str, fn) -> dict[str, Any]:
        try:
            return fn() or {}
        except Exception as exc:                      # one symbol failing stops no other
            self.last_problem = f"{symbol}: {type(exc).__name__}: {exc}"
            log.exception("macd_rsi watcher: %s failed", symbol)
            return {"error": type(exc).__name__}

    def _c(self) -> Any:
        return self._core if self._core is not None else core()

    # ------------------------------------------------------------- in session
    def _learned_cycle(self, symbol: str, now: dt.datetime, day: dt.date) -> dict[str, Any]:
        """TSLA's SECOND, record-only profile (``learned_15m``), beside the live one.

        Reads the application's own TSLA bar tape (no request), asks the learned rule about the
        newest closed 15-minute bar and keeps its shadow trades under profile ``learned_15m`` in
        the same day file. It places no order and changes nothing the live profile does.
        """
        c = self._c()
        bars = list(self._tsla_bars(now) or [])
        profile = profile_for(symbol, self._config, core_module=c)
        decision = learned_decision(bars, now, profile=profile, core_module=c)
        r = decision["reading"]
        if decision.get("slot_ts") is not None:
            slot = decision["slot_ts"].astimezone(ET).isoformat()
            self.log.append(symbol, day, "bar", f"bar|{LEARNED_NAME}|{slot}|{decision['status']}", {
                "bar_ts": decision["slot_ts"], "closes_at": decision["closes_at"],
                "status": decision["status"], "side": decision["side"],
                "reason": decision["reason"], "rsi": r.get("rsi"), "hist": r.get("hist"),
                "adx": r.get("adx"), "close": r.get("close"), "profile": LEARNED_NAME})
        sig = learned_signal_row(decision)
        if sig is not None:
            self.log.append(symbol, day, "shadow_signal", f"sig|{sig['signal_key']}",
                            {**sig, "profile": LEARNED_NAME})
        self._advance_shadow(symbol, day, now, bars, profile, c, name=LEARNED_NAME,
                             spec=learned_spec(self._params, core_module=c))
        return {"status": decision["status"], "profile": LEARNED_NAME}

    def _advance_shadow(self, symbol: str, day: dt.date, now: dt.datetime, bars: list,
                        profile: Any, c: Any, *, name: str = "base", spec: Any = None) -> None:
        """Move this profile's shadow state forward: settle the open trades, resolve the pending
        signals, settle again. Everything is read from the day's file, so a restart loses nothing.

        The open trades are settled BEFORE the pending signals are resolved, so a sale decided
        earlier is on file when the next entry asks "is a position still open?". They are settled
        again after, because a restart can catch up several minutes in one cycle."""
        rows = [r for r in self.log.read_day(symbol, day) if r.get("profile") == name]
        signals = [r for r in rows if r["kind"] == "shadow_signal"]
        opens = {r["signal_key"]: r for r in rows if r["kind"] == "shadow_open"}
        exits = {r["signal_key"]: r for r in rows if r["kind"] == "shadow_exit"}
        graded = {(r["signal_key"], r["horizon_min"]) for r in rows if r["kind"] == "shadow_grade"}

        def settle() -> None:
            for key, trade in opens.items():
                if trade.get("status") != "opened":
                    continue
                if key not in exits:
                    done = scan_exit(trade, bars, profile, self._params, now, core_module=c,
                                     spec=spec)
                    if done is not None:
                        row = {"signal_key": key, "side": trade["side"], "profile": name,
                               "entry_px": trade["entry_px"], "entry_ts": trade["entry_ts"],
                               **done}
                        self.log.append(symbol, day, "shadow_exit", f"exit|{key}", row)
                        exits[key] = row
                for horizon in SHADOW_HORIZONS_MIN:
                    if (key, horizon) in graded:
                        continue
                    grade = grade_horizon(trade, horizon, bars, now)
                    if grade is not None:
                        self.log.append(symbol, day, "shadow_grade", f"grade|{key}|{horizon}",
                                        {"signal_key": key, "side": trade["side"],
                                         "profile": name, **grade})
                        graded.add((key, horizon))

        settle()
        for sig in sorted(signals, key=lambda r: r.get("closes_at") or ""):
            key = sig["signal_key"]
            if key in opens:
                continue
            verdict, fields = entry_for(sig, bars, now)
            if verdict == "wait":
                continue
            base = {"signal_key": key, "side": sig["side"], "slot_ts": sig.get("slot_ts"),
                    "profile": name}
            if verdict == "void":
                row = {**base, "status": "void", "reason": fields["reason"]}
            else:
                entry_ts = dt.datetime.fromisoformat(fields["entry_ts"])
                opened = [o for o in opens.values() if o.get("status") == "opened"]
                blocked = check_caps(opened, exits, entry_ts,
                                     int(getattr(profile, "max_fires_per_day", 0)),
                                     self._params.cooloff_min)
                row = ({**base, "status": "blocked", "reason": blocked, **fields}
                       if blocked else
                       {**base, "status": "opened", "reason": None, **fields,
                        "option_estimate": None,
                        "option_note": "no option quote is read for a shadow trade, so there is no "
                                       "option price; the grade is the underlying's",
                        "target_bp": self._params.target_bp,
                        "stop_bp": (spec.stop_bp if spec is not None else self._params.stop_bp)})
            self.log.append(symbol, day, "shadow_open", f"open|{key}", row)
            opens[key] = row
            settle()               # a catch-up may already know how this trade ended
        settle()

    # -------------------------------------------------------------- pre-market
    def _premarket_cycle(self, symbol: str, now: dt.datetime, day: dt.date,
                         session: Any, *, room_s: float | None = None) -> dict[str, Any]:
        """One pre-market step for one symbol: at most ONE request.

        The first step of the day asks for the regular-session history (1,200 minutes, about 2.5
        sessions) and keeps it in memory; every later step, five minutes apart, asks for the last
        400 minutes INCLUDING the pre-market ones. They are two requests because one request of
        1,200 minutes would hold fewer and fewer previous-session bars as the pre-market minutes
        pile up (by 09:25 only 875 regular minutes, under the 181 five-minute bars the indicators
        need). After a restart the history is asked for again: one extra request.
        """
        due = self._premarket_next.get(symbol)
        if due is not None and now < due:
            return {"asked": False, "skipped": "not due"}
        category = category_for(symbol)
        c = self._c()
        profile = profile_for(symbol, self._config, core_module=c)
        skipped = self._gate.check(now)
        analysis: dict[str, Any] | None = None
        asked = False
        retry = dt.timedelta(seconds=60)
        if skipped is None and room_s is not None and room_s < MIN_REQUEST_ROOM_S:
            skipped = (f"the cycle has {max(room_s, 0.0):.1f} s left, under "
                       f"{MIN_REQUEST_ROOM_S:.0f} s; no request this cycle")
        if skipped is None:
            history = self._pre_history.get((day, symbol))
            sessions, count = ("RTH", HISTORY_COUNT) if history is None else (
                "PRE,RTH", PREMARKET_COUNT)
            fetch = self._quotes.shadow_bars_fetch(
                symbol, count, now=now, category=category, sessions=sessions)
            # A wall-deadline wrapper says whether it sent a request at all (an abandoned one still
            # in flight sends none); a plain reader always did.
            asked = bool(getattr(self._quotes, "last_call_started", True))
            if asked:
                self._gate.sent(now)
            if fetch is None:
                why = (self._quotes.shadow_bars_breaker_reason()
                       or getattr(self._quotes, "last_note", None)
                       or "the venue gave no answer")
                skipped = f"no answer: {why}"
            elif fetch.delay_minutes != 0:
                skipped = (f"the feed declared a delay of {fetch.delay_minutes}; nothing is "
                           "computed from a feed that is not real time")
            else:
                bars = list(fetch.series.bars) if fetch.series is not None else []
                if history is None:
                    if bars:
                        self._pre_history[(day, symbol)] = bars
                    else:
                        skipped = "the venue served no regular-session history"
                else:
                    merged = {b.ts: b for b in history}
                    merged.update({b.ts: b for b in bars})
                    analysis = premarket_analysis(
                        symbol, sorted(merged.values(), key=lambda b: b.ts), profile, now,
                        core_module=c)
                    analysis["fetched_at"] = fetch.requested_at
                    self._premarket_last[(day, symbol)] = analysis
            if analysis is not None:
                retry = dt.timedelta(seconds=PREMARKET_EVERY_S)
        self._premarket_next[symbol] = now + retry
        last = self._premarket_for(symbol, day)
        self.log.append(symbol, day, "cycle", f"cycle|{now.astimezone(ET).isoformat()}", {
            "asked": asked, "skipped": skipped, "phase": "premarket",
            "chain_room": self._gate.chain_room(now)})
        self.log.write_latest(symbol, {
            "symbol": symbol, "phase": "premarket", "cycle_at": now, "day": day.isoformat(),
            "cycle": {"skipped": skipped}, "premarket": last,
            "profile": profile_view(profile), "shadow_params": _params_view(self._params),
            "decision": None, "newest_final_1m": None, "n_final_1m": 0})
        self._record_premarket(symbol, day, now)
        return {"asked": asked, "skipped": skipped}

    def _premarket_for(self, symbol: str, day: dt.date) -> dict[str, Any] | None:
        mine = self._premarket_last.get((day, symbol))
        if mine is not None:
            return mine
        for r in reversed(self.log.read_day(symbol, day)):
            if r["kind"] == "premarket":
                return r
        return None

    def _record_premarket(self, symbol: str, day: dt.date, now: dt.datetime) -> None:
        """Record the day's pre-market look once per symbol, from 09:20 ET (the final look)."""
        if (day, symbol) in self._premarket_done or now.astimezone(ET).time() < PREMARKET_RECORD_FROM:
            return
        analysis = self._premarket_last.get((day, symbol))
        if analysis is None:
            analysis = {"status": "not-computed",
                        "why": "this process had no pre-market look before 09:20 ET "
                               "(started late, or every request was refused or unanswered)",
                        "symbol": symbol, "indicators": None, "premarket": None, "look_for": []}
        self.log.append(symbol, day, "premarket", f"premarket|{day.isoformat()}", analysis)
        self._premarket_done.add((day, symbol))


def _params_view(params: Any) -> dict[str, float]:
    return {"target_bp": params.target_bp, "stop_bp": params.stop_bp,
            "cooloff_min": params.cooloff_min}
