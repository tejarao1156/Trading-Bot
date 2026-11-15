"""The record-only MACD/RSI watcher: SPY and QQQ shadow trades, and every symbol's pre-market look.

**What it does, once per cycle, after the tick.** For SPY and QQQ it keeps a real-time one-minute
bar book of its own (``tbot.data.watch_bars``), asks the core's rule (``tbot.shadow_learning.compute.macd_rsi``)
about the newest closed five-minute bar, and records the answer; a CALL or PUT becomes a SHADOW
trade (``tbot.shadow_learning.compute.macd_rsi_watch``: entry at the next minute's open, exits by the stop, the
target, the core's indicator exit and the 15:40 flatten) graded on the underlying in basis points.
From 08:00 ET to the bell it records, for TSLA, SPY and QQQ, the state of RSI / MACD / ADX at the
previous close and what the rule would look for at the open. Everything goes to
``<data_dir>/macd_rsi_watch/`` (``tbot.storage.watch_log``) and is read by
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

**The four things.** *Writer / cycle*: this class, once per cycle, called by the application after
the tick (never before the TSLA exits), inside its own ``try``. *Reader*: ``/api/watch_macd_rsi``
and the page. *Across a restart*: the day's file is the state (pending signals, open trades, caps
and grades are rebuilt from it), the books seed from their own bar files, and the pre-market look
is asked again at once. *Per venue / symbol*: every row, file and book carries its symbol; the
category is ``US_ETF`` for SPY and QQQ and ``US_STOCK`` for TSLA.

**A cycle never raises.** :meth:`run_cycle` catches everything; a symbol that fails is recorded and
the next one still runs.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.bars import Bar
from tbot.data.watch_bars import (
    HISTORY_COUNT,
    PREMARKET_EVERY_S,
    RequestGate,
    build_book,
    category_for,
)
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.macd_rsi_watch import (
    LEARNED_NAME,
    SHADOW_HORIZONS_MIN,
    SHADOW_SYMBOLS,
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
    signal_row,
)
from tbot.storage.bar_book import BarBook
from tbot.storage.watch_log import WatchLog

log = logging.getLogger(__name__)

__all__ = [
    "PREMARKET_COUNT",
    "PREMARKET_FROM",
    "PREMARKET_RECORD_FROM",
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


class MacdRsiWatcher:
    """One per process. Holds a book per shadow symbol; everything else is rebuilt from disk."""

    def __init__(self, *, quotes: Any, data_dir: str | Path, config: Mapping[str, Any],
                 env: Mapping[str, str] | None = None, gate: RequestGate | None = None,
                 watch_log: WatchLog | None = None, bar_recorder: BarBook | None = None,
                 core_module: Any = None,
                 tsla_bars: Callable[[dt.datetime], Sequence[Bar] | None] | None = None) -> None:
        """``tsla_bars(now)`` returns TSLA's final one-minute bars from the application's own
        bar book (``None`` or an empty list when it has none). It adds NO request: the learned
        shadow profile reads the very tape the TSLA exits read, never a second copy."""
        self._tsla_bars = tsla_bars
        self._quotes = quotes
        self._config = dict(config)
        self._env = env
        self._core = core_module
        self.log = watch_log if watch_log is not None else WatchLog(data_dir)
        self._gate = gate if gate is not None else RequestGate()
        recorder = bar_recorder if bar_recorder is not None else BarBook(data_dir)
        self._books = {s: build_book(s, quotes, data_dir, recorder=recorder)
                       for s in SHADOW_SYMBOLS}
        self._params = params_from_config(self._config)
        self._premarket_next: dict[str, dt.datetime] = {}
        self._premarket_last: dict[tuple[dt.date, str], dict[str, Any]] = {}
        self._pre_history: dict[tuple[dt.date, str], list] = {}
        self._premarket_done: set[tuple[dt.date, str]] = set()
        self.cycles = 0
        self.last_problem: str | None = None

    # ------------------------------------------------------------------ the cycle
    def run_cycle(self, now: dt.datetime) -> dict[str, Any]:
        """One cycle at the cycle clock ``now`` (aware). Never raises. Returns a summary."""
        summary: dict[str, Any] = {"ran": False, "why": None, "symbols": {}}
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
            if now < session.open:
                for symbol in WATCHED_SYMBOLS:
                    summary["symbols"][symbol] = self._guarded(
                        symbol, lambda s=symbol: self._premarket_cycle(s, now, day, session))
            else:
                for symbol in SHADOW_SYMBOLS:
                    summary["symbols"][symbol] = self._guarded(
                        symbol, lambda s=symbol: self._session_cycle(s, now, day, session))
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
    def _session_cycle(self, symbol: str, now: dt.datetime, day: dt.date,
                       session: Any) -> dict[str, Any]:
        book = self._books[symbol]
        c = self._c()
        profile = profile_for(symbol, self._config, core_module=c)
        cycle: dict[str, Any] = {"asked": False, "skipped": None, "problem": None,
                                 "count": None, "answered": None}
        skipped = self._gate.check(now)
        if skipped is not None:
            cycle["skipped"] = skipped
        else:
            outcome = book.refresh(now)
            cycle.update(asked=outcome.asked, count=outcome.count, answered=outcome.answered,
                         problem=outcome.problem)
            if outcome.asked:
                self._gate.sent(now)
        series = book.trading_series("1m", now)
        bars = list(series.bars) if series is not None else []
        labelled = book.series("1m", now)
        decision = c.evaluate_bars(bars, profile, now)
        row = decision.record()
        if row:
            self.log.append(symbol, day, "bar", f"bar|{row['bar_ts'].astimezone(ET).isoformat()}"
                            f"|{decision.status}", {**row, "profile": "base"})
        sig = signal_row(decision)
        if sig is not None:
            self.log.append(symbol, day, "shadow_signal", f"sig|{sig['signal_key']}",
                            {**sig, "profile": "base"})
        self._advance_shadow(symbol, day, now, bars, profile, c)
        cycle["chain_room"] = self._gate.chain_room(now)
        newest = labelled.newest_final_ts
        self.log.append(symbol, day, "cycle", f"cycle|{now.astimezone(ET).isoformat()}", {
            **cycle, "status": decision.status, "side": decision.side,
            "newest_final_1m": newest, "n_final_1m": len(bars)})
        self.log.write_latest(symbol, {
            "symbol": symbol, "phase": "session", "cycle_at": now, "day": day.isoformat(),
            "cycle": cycle, "newest_final_1m": newest, "n_final_1m": len(bars),
            "bars_usable": labelled.usable, "bars_why": labelled.reason,
            "bars_delay_minutes": labelled.delay_minutes, "bars_source": labelled.source,
            "decision": {
                "status": decision.status, "side": decision.side, "reason": decision.reason,
                "in_window": decision.in_window, "slot_ts": decision.slot_ts,
                "reading": _reading_view(decision.reading)},
            "profile": profile_view(profile), "shadow_params": _params_view(self._params),
            "premarket": self._premarket_for(symbol, day),
            "breaker": self._quotes.shadow_bars_breaker_reason()})
        return {"asked": cycle["asked"], "skipped": cycle["skipped"], "status": decision.status}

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
                        "option_note": "no option quote is read for a shadow trade (a SPY or QQQ "
                                       "chain would cost 193-247 requests a minute against a "
                                       "window of 48), so there is no option price; the grade is "
                                       "the underlying's",
                        "target_bp": self._params.target_bp,
                        "stop_bp": (spec.stop_bp if spec is not None else self._params.stop_bp)})
            self.log.append(symbol, day, "shadow_open", f"open|{key}", row)
            opens[key] = row
            settle()               # a catch-up may already know how this trade ended
        settle()

    # -------------------------------------------------------------- pre-market
    def _premarket_cycle(self, symbol: str, now: dt.datetime, day: dt.date,
                         session: Any) -> dict[str, Any]:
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
        if skipped is None:
            history = self._pre_history.get((day, symbol))
            sessions, count = ("RTH", HISTORY_COUNT) if history is None else (
                "PRE,RTH", PREMARKET_COUNT)
            fetch = self._quotes.shadow_bars_fetch(
                symbol, count, now=now, category=category, sessions=sessions)
            asked = True
            self._gate.sent(now)
            if fetch is None:
                why = self._quotes.shadow_bars_breaker_reason() or "the venue gave no answer"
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
            "asked": asked, "skipped": skipped, "phase": "premarket"})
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


def _reading_view(reading: Any) -> dict[str, Any]:
    names = ("state", "why", "bar_ts", "closes_at", "age_s", "n_bars", "holes", "close", "rsi",
             "rsi_prev", "macd", "signal", "hist", "hist_prev", "hist_prev2", "adx", "move_pct",
             "move_mult")
    return {n: getattr(reading, n, None) for n in names}


def _params_view(params: Any) -> dict[str, float]:
    return {"target_bp": params.target_bp, "stop_bp": params.stop_bp,
            "cooloff_min": params.cooloff_min}
