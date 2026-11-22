"""The MACD/RSI page's data: one payload per symbol, read from the watcher's files. Read-only.

**Reader of** ``tbot.shadow_learning.research.macd_rsi_watcher`` (writer, once per cycle, through
``tbot.storage.watch_log``). Served by ``GET /api/watch_macd_rsi?symbol=TSLA`` and drawn by the
MACD/RSI tab of the dashboard. It reads files and the clock it is handed; it holds no bot object,
imports no broker and no order type, and writes nothing: the dashboard cannot act on the bot.

**Stale is visibly stale.** ``live_state`` is ``LIVE`` only in session, with a watcher cycle that
is recent AND a newest final one-minute bar that is recent. The bar's own age decides, not the
cycle's: a watcher that runs on time over a feed that stopped is STALE
(``test_a_stale_spy_bar_was_shown_as_live``, named for the symbol it was first written for). Outside the session the state is ``CLOSED`` and the
age is as of the last bar.

**Unknown is not zero.** A symbol with no file is ``NO DATA``, not an empty table of zeros; a
statistic below 30 sessions is ``INSUFFICIENT`` and shows its counts and nothing else.

**NOT CLAIMED: profit, or an edge.** The paper-experiment line travels in every payload and the
page prints it first. No sentence here calls the rule profitable
(``test_the_page_called_the_rule_profitable``).
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from tbot.config import DEFAULTS
from tbot.data.watch_bars import PREMARKET_EVERY_S
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.macd_rsi_watch import (
    EVIDENCE_DOC,
    LEARNED_LABEL,
    LEARNED_NAME,
    PAPER_EXPERIMENT_LINE,
    SHADOW_HORIZONS_MIN,
    SHADOW_SYMBOLS,
    WATCHED_SYMBOLS,
)
from tbot.storage.watch_log import WatchLog, clean_symbol, json_safe

__all__ = [
    "BAR_STALE_S",
    "SAMPLE_FLOOR_SESSIONS",
    "payload",
]

SAMPLE_FLOOR_SESSIONS = 30
"""Sessions of shadow trades before any average or rate is shown (CLAUDE.md section 5)."""

BAR_STALE_S = 240.0
"""A newest final one-minute bar older than this, in session, is STALE. The same figure the Webull
bars health row uses (degraded beyond 240 s)."""

_HISTORY_DAYS = 60
_RECENT_BARS = 12

_TRADED_NOTE = (
    "TSLA trades on the paper account through the normal path (proposer, risk rules, engine). "
    "The trades below are real paper fills from the ledger, not shadow trades."
)
# UI-N11 (20 Nov 2026): what TSLA's page says when `macd_rsi_mode` is shadow (the shipped default) or
# cannot be read. `_TRADED_NOTE` is true only while the mode is `act`; it was served unconditionally.
_TSLA_SHADOW_NOTE = (
    "TSLA is a shadow strategy here: macd_rsi_mode is shadow. The rule reads the same bars and writes the "
    "same signals, graded as what-ifs, and no order is sent. Paper fills would appear below only if the "
    "mode were act."
)
_TSLA_UNKNOWN_NOTE = (
    "macd_rsi_mode could not be read, so this page does not say whether orders are sent for TSLA."
)
_SHADOW_NOTE = (
    "Record only. This symbol is not traded: no order exists. A shadow trade enters at the open "
    "of the minute after the signal bar closed and is graded on the real-time underlying in basis "
    "points. No option price is used, because no option chain is read for this symbol."
)


def _parse(text: Any) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        ts = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return ts.astimezone(ET) if ts.tzinfo is not None else None


def _age(now: dt.datetime, then: dt.datetime | None) -> float | None:
    return None if then is None else max(0.0, (now - then).total_seconds())


def _cycle_seconds(config: Mapping[str, Any] | None) -> float:
    raw = (config or {}).get("cycle_seconds", 60.0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) \
            or raw <= 0:
        return 60.0
    return float(raw)


def _live(latest: Mapping[str, Any] | None, now: dt.datetime, config: Mapping[str, Any] | None,
          in_session: bool, pre_open: bool = False) -> dict[str, Any]:
    """The live block and its honest state. The newest bar's age decides ``LIVE`` vs ``STALE``."""
    if not latest:
        return {"state": "NO DATA", "live": False,
                "why": "the watcher has written no reading for this symbol yet"}
    cycle_at = _parse(latest.get("cycle_at"))
    newest = _parse(latest.get("newest_final_1m"))
    # A minute stamped T holds data up to T + 60 s: that is the instant the reading is "as of".
    bar_asof = None if newest is None else newest + dt.timedelta(minutes=1)
    cycle_age = _age(now, cycle_at)
    bar_age = _age(now, bar_asof)
    decision = latest.get("decision") or {}
    reading = decision.get("reading") or {}
    five_closes = _parse(reading.get("closes_at"))
    state, why = "CLOSED", "the market is closed; the figures are as of the last bar"
    if in_session:
        limit = 3.0 * _cycle_seconds(config)
        phase = latest.get("phase")
        if pre_open:
            # The pre-market look is asked every five minutes, so a quiet watcher is judged on
            # three of those, not three cycles.
            plimit = max(limit, 3.0 * PREMARKET_EVERY_S)
            if phase != "premarket" or cycle_age is None or cycle_age > plimit:
                state, why = "STALE", (f"the watcher wrote its last reading {cycle_age or 0:.0f} s "
                                       f"ago (limit {plimit:.0f} s); it may not be running")
            else:
                state, why = ("PRE-MARKET", "before the open; the pre-market look is below, "
                                            "the 5-minute reading starts after the open")
        elif phase == "premarket":
            state, why = "STALE", ("the newest reading is the pre-market look; the watcher has "
                                   "written no session reading since the open")
        elif cycle_age is None or cycle_age > limit:
            state, why = "STALE", (f"the watcher wrote its last reading {cycle_age or 0:.0f} s "
                                   f"ago (limit {limit:.0f} s); it may not be running")
        elif bar_age is None:
            state, why = "STALE", "no final one-minute bar is held yet"
        elif bar_age > BAR_STALE_S:
            state, why = "STALE", (f"the newest final one-minute bar is {bar_age:.0f} s old "
                                   f"(limit {BAR_STALE_S:.0f} s); the feed may have stopped")
        elif latest.get("bars_usable") is False:
            state, why = "STALE", str(latest.get("bars_why") or "the bars are not usable")
        else:
            state, why = "LIVE", "a final one-minute bar and a recent watcher cycle"
    return {
        "state": state, "live": state == "LIVE", "why": why,
        "cycle_at": latest.get("cycle_at"), "cycle_age_s": cycle_age,
        "newest_final_1m": latest.get("newest_final_1m"), "bar_age_s": bar_age,
        "five_minute_bar_closes_at": reading.get("closes_at"),
        "five_minute_age_s": _age(now, five_closes),
        "status": decision.get("status"), "side": decision.get("side"),
        "reason": decision.get("reason"), "in_window": decision.get("in_window"),
        "reading": reading or None, "bars_delay_minutes": latest.get("bars_delay_minutes"),
        "bars_source": latest.get("bars_source"), "breaker": latest.get("breaker"),
        "phase": latest.get("phase"),
    }


def _outcomes(rows: list[dict[str, Any]], profile: str = "base"
              ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(signals, trades)`` for one day's rows of ONE profile: each raw signal with what happened
    to it, and each shadow trade with its exit and grades. A row with no ``profile`` is ``base``
    (the core's rule); the learned profile's rows are never mixed into it."""
    rows = [r for r in rows if r.get("profile", "base") == profile]
    prefix = "" if profile == "base" else f"{profile}|"
    opens = {r["signal_key"]: r for r in rows if r["kind"] == "shadow_open"}
    exits = {r["signal_key"]: r for r in rows if r["kind"] == "shadow_exit"}
    grades: dict[str, dict[int, dict[str, Any]]] = {}
    for r in rows:
        if r["kind"] == "shadow_grade":
            grades.setdefault(r["signal_key"], {})[int(r["horizon_min"])] = r
    signals = []
    for r in rows:
        if r["kind"] != "bar" or r.get("status") not in ("signal", "flat-ignored"):
            continue
        key = f"{prefix}{r.get('bar_ts')}|{r.get('side')}"
        opened = opens.get(key)
        if r["status"] == "flat-ignored":
            outcome = "ignored (ADX under the flat line)"
        elif opened is None:
            outcome = "pending (the entry minute is not served yet)"
        elif opened["status"] == "opened":
            outcome = "traded" if key in exits else "shadow trade open"
        else:
            outcome = f"{opened['status']}: {opened.get('reason')}"
        signals.append({"signal_key": key, "bar_ts": r.get("bar_ts"), "side": r.get("side"),
                        "status": r["status"], "rsi": r.get("rsi"), "hist": r.get("hist"),
                        "adx": r.get("adx"), "close": r.get("close"), "reason": r.get("reason"),
                        "outcome": outcome})
    trades = []
    for key, o in opens.items():
        if o.get("status") != "opened":
            continue
        x = exits.get(key)
        g = grades.get(key, {})
        trades.append({
            "signal_key": key, "side": o.get("side"), "entry_ts": o.get("entry_ts"),
            "entry_px": o.get("entry_px"), "target_bp": o.get("target_bp"),
            "stop_bp": o.get("stop_bp"), "option_estimate": o.get("option_estimate"),
            "state": "closed" if x else "open",
            "exit_ts": x.get("exit_ts") if x else None,
            "exit_px": x.get("exit_px") if x else None,
            "exit_reason": x.get("exit_reason") if x else None,
            "ret_bp": x.get("ret_bp") if x else None,
            "mfe_bp": x.get("mfe_bp") if x else None, "mae_bp": x.get("mae_bp") if x else None,
            "grades": {str(h): ({"grade": g[h].get("grade"), "ret_bp": g[h].get("ret_bp")}
                                if h in g else None) for h in SHADOW_HORIZONS_MIN}})
    return signals, trades


_TALLY_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_TALLY_CACHE_MAX = 512
"""One day's tally, remembered by the file's own identity (path, modification time, size): a
finished day's file never changes, so after the first request the 60-day history costs 60 stat
calls and not 60 JSON parses, and a file that DOES change (today's, or a late write) is read
again because its identity changed."""


def _day_tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The counts and results of one day's rows of the base profile."""
    opens = [r for r in rows if r["kind"] == "shadow_open"]
    exits = {r["signal_key"]: r for r in rows if r["kind"] == "shadow_exit"}
    opened = [r for r in opens if r.get("status") == "opened"]
    closed = [exits[r["signal_key"]] for r in opened if r["signal_key"] in exits]
    horizon: dict[int, list[float]] = {h: [] for h in SHADOW_HORIZONS_MIN}
    for r in rows:
        if r["kind"] == "shadow_grade" and r.get("grade") == "done" \
                and isinstance(r.get("ret_bp"), (int, float)) \
                and int(r.get("horizon_min", 0)) in horizon:
            horizon[int(r["horizon_min"])].append(float(r["ret_bp"]))
    return {
        "blocked": sum(1 for r in opens if r.get("status") == "blocked"),
        "void": sum(1 for r in opens if r.get("status") == "void"),
        "open": sum(1 for r in opened if r["signal_key"] not in exits),
        "rets": [float(x["ret_bp"]) for x in closed
                 if isinstance(x.get("ret_bp"), (int, float)) and math.isfinite(x["ret_bp"])],
        "n_closed": len(closed), "horizon": horizon}


def _tally_for(log: WatchLog, symbol: str, day: dt.date) -> dict[str, Any] | None:
    """The day's tally, or ``None`` when the symbol has no file for it."""
    path = log.path_for(symbol, day)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    hit = _TALLY_CACHE.get(key)
    if hit is not None:
        return hit
    rows = [r for r in log.read_day(symbol, day) if r.get("profile", "base") == "base"]
    tally = _day_tally(rows)
    if len(_TALLY_CACHE) >= _TALLY_CACHE_MAX:
        _TALLY_CACHE.pop(next(iter(_TALLY_CACHE)))
    _TALLY_CACHE[key] = tally
    return tally


def _totals(log: WatchLog, symbol: str, today: dt.date) -> dict[str, Any]:
    """Tallies over the last :data:`_HISTORY_DAYS` days of this symbol's files."""
    n_trades = n_blocked = n_void = n_open = 0
    sessions = 0
    ret_sum = 0.0
    wins = 0
    horizon: dict[int, list[float]] = {h: [] for h in SHADOW_HORIZONS_MIN}
    for back in range(_HISTORY_DAYS + 1):
        t = _tally_for(log, symbol, today - dt.timedelta(days=back))
        if t is None:
            continue
        n_blocked += t["blocked"]
        n_void += t["void"]
        n_open += t["open"]
        n_trades += t["n_closed"]
        if t["n_closed"]:
            sessions += 1
        for ret in t["rets"]:
            ret_sum += ret
            wins += 1 if ret > 0 else 0
        for h, values in t["horizon"].items():
            horizon[h].extend(values)
    insufficient = sessions < SAMPLE_FLOOR_SESSIONS
    out: dict[str, Any] = {
        "n_closed_trades": n_trades, "n_open": n_open, "n_blocked": n_blocked, "n_void": n_void,
        "n_sessions": sessions, "floor_sessions": SAMPLE_FLOOR_SESSIONS,
        "insufficient": insufficient,
        "label": (f"INSUFFICIENT: {sessions} of {SAMPLE_FLOOR_SESSIONS} sessions with a closed "
                  "shadow trade. These are counts, not findings." if insufficient else
                  f"{sessions} sessions. Still a paper experiment, not a measured edge."),
        "horizon_counts": {str(h): len(v) for h, v in horizon.items()},
    }
    if not insufficient:
        out.update(sum_ret_bp=ret_sum, mean_ret_bp=ret_sum / n_trades if n_trades else None,
                   wins=wins,
                   horizon_mean_bp={str(h): (sum(v) / len(v) if v else None)
                                    for h, v in horizon.items()})
    return out


def _learned_block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """TSLA's second, record-only profile (``learned_15m``), shown as its own labelled line.

    Signals, shadow trades and the newest 15-minute reading, from the rows tagged with that
    profile; nothing here is a trade and the label says what the study found.
    """
    signals, trades = _outcomes(rows, LEARNED_NAME)
    bars = [r for r in rows if r["kind"] == "bar" and r.get("profile") == LEARNED_NAME]
    latest = ({k: bars[-1].get(k) for k in
               ("bar_ts", "closes_at", "status", "side", "rsi", "hist", "adx", "close", "reason")}
              if bars else None)
    closed = [t for t in trades if t["state"] == "closed"]
    return {"name": LEARNED_NAME, "label": LEARNED_LABEL, "shadow_only": True,
            "rule": ("CALL only, on closed 15-minute bars: RSI(14) at or under 20, the MACD "
                     "histogram under zero (no turn is asked for), ADX(14) at or over 20. Exit: "
                     "RSI crosses back above 50, the shadow target, two hours, or the flatten."),
            "signals": signals, "trades": trades, "latest_bar": latest,
            "n_signals": len(signals), "n_closed": len(closed),
            "tally_note": ("Below 30 sessions these are counts, not findings."
                           if len(closed) < SAMPLE_FLOOR_SESSIONS else "")}


def _requests(rows: list[dict[str, Any]]) -> dict[str, Any]:
    cycles = [r for r in rows if r["kind"] == "cycle"]
    asked = sum(1 for r in cycles if r.get("asked"))
    skipped = [r for r in cycles if r.get("skipped")]
    return {"cycles_today": len(cycles), "asked_today": asked, "skipped_today": len(skipped),
            "last_skip": skipped[-1].get("skipped") if skipped else None,
            "budget": "at most one bars request per symbol per cycle; the watcher yields to the "
                      "TSLA chain and records every skip"}


def payload(config: Mapping[str, Any] | None, data_dir: str | Path | None, symbol: Any,
            now: dt.datetime, *,
            traded_provider: Callable[[str, dt.date], Mapping[str, Any]] | None = None
            ) -> dict[str, Any]:
    """The page data for ``symbol`` at ``now`` (aware). Never raises; JSON-safe (no NaN).

    ``traded_provider(symbol, day)`` is the trading path's own view of a symbol that TRADES (TSLA):
    a mapping with ``rows`` (its real paper fills), and optionally ``live``, ``signals`` and
    ``recent_bars`` from its own tables. It is asked for no other symbol, and a symbol that is not
    traded never reads a trading table.
    """
    sym = clean_symbol(symbol)
    base: dict[str, Any] = {
        "paper_experiment": PAPER_EXPERIMENT_LINE,
        "evidence": {"doc": EVIDENCE_DOC,
                     "line": "Evidence: 0 of 12 pre-registered forms made money on 8 years of "
                             "TSLA bars."},
        "symbols": list(WATCHED_SYMBOLS),
    }
    if sym not in WATCHED_SYMBOLS:
        return json_safe({**base, "available": False, "symbol": sym,
                          "note": f"{symbol!r} is not a watched symbol "
                                  f"({', '.join(WATCHED_SYMBOLS)})"})
    if now.tzinfo is None:
        return json_safe({**base, "available": False, "symbol": sym,
                          "note": "the request clock has no timezone"})
    try:
        root = data_dir if data_dir else Path.home() / ".trading-bot"
        log = WatchLog(root)
        today = now.astimezone(ET).date()
        session = session_for(today)
        # The page describes the session being watched: today's from 08:00 Eastern on a trading
        # day, otherwise the most recent session before it (a weekend, a holiday, the small
        # hours), so a Saturday shows Friday's record and says so.
        watching = session is not None and now >= session.open - dt.timedelta(hours=1, minutes=30)
        day = today
        if not watching:
            day = today - dt.timedelta(days=1)
            for _ in range(10):
                if session_for(day) is not None:
                    break
                day -= dt.timedelta(days=1)
            session = session_for(day)
        in_session = watching and session is not None and now < session.close
        pre_open = watching and session is not None and now < session.open
        is_shadow = sym in SHADOW_SYMBOLS
        raw_mode = (config or {}).get("macd_rsi_mode", DEFAULTS.get("macd_rsi_mode"))
        strategy_mode = raw_mode if raw_mode in ("act", "shadow") else None
        latest = log.read_latest(sym)
        rows = log.read_day(sym, day)
        # A reading from another day describes that day. While the session is being watched it is
        # NO DATA (the watcher has not written today yet); otherwise it is shown as the last one.
        latest_day = (latest or {}).get("day")
        other_day = bool(latest) and latest_day is not None and latest_day != day.isoformat()
        live = _live(None if (other_day and watching) else latest, now, config, in_session,
                     pre_open)
        if other_day:
            live = {**live, "why": f"the newest reading is from {latest_day}, not {day.isoformat()}"
                                   + ("" if watching else f" ({live['why']})")}
        traded: dict[str, Any] | None = None
        if not is_shadow and traded_provider is not None:
            try:
                traded = dict(traded_provider(sym, day))
            except Exception as exc:                  # the trading path's view may fail alone
                traded = {"available": False,
                          "note": f"the trading path's view could not be read: {type(exc).__name__}"}
        if not is_shadow and in_session and not pre_open:
            # TSLA trades: its live reading belongs to the trading path, not to this watcher.
            if traded is not None and isinstance(traded.get("live"), Mapping):
                live = dict(traded["live"])
            else:
                live = {"state": "NO DATA", "live": False,
                        "why": "the TSLA live reading is published by the trading path, which is "
                               "not attached to this page build"}
        signals, trades = _outcomes(rows)
        recent = [r for r in rows if r["kind"] == "bar"
                  and r.get("profile", "base") == "base"][-_RECENT_BARS:]
        premarket = None
        for r in reversed(rows):
            if r["kind"] == "premarket":
                premarket = r
                break
        if premarket is None and latest and not other_day:
            premarket = latest.get("premarket")
        out: dict[str, Any] = {
            **base, "available": True, "symbol": sym, "now": now,
            "mode": "shadow" if is_shadow else "traded",
            # `mode` says which LAYOUT the page draws (the trading path's own record, or the
            # watcher's files). `strategy_mode` says whether the strategy may place an order: the
            # exact string "act" or "shadow" from `macd_rsi_mode`, else None (unknown).
            "strategy_mode": strategy_mode,
            "mode_note": (_SHADOW_NOTE if is_shadow else
                          _TRADED_NOTE if strategy_mode == "act" else
                          _TSLA_SHADOW_NOTE if strategy_mode == "shadow" else _TSLA_UNKNOWN_NOTE),
            "session_date": day.isoformat(), "market_open_today": session_for(today) is not None,
            "watching": watching,
            "live": live, "profile": (latest or {}).get("profile"),
            "shadow_params": (latest or {}).get("shadow_params") if is_shadow else None,
            "recent_bars": [{k: r.get(k) for k in
                             ("bar_ts", "status", "side", "rsi", "macd", "hist", "adx", "close",
                              "reason")} for r in recent],
            "signals": signals if is_shadow else None,
            "trades": trades if is_shadow else None,
            "totals": _totals(log, sym, day) if is_shadow else None,
            "premarket": premarket, "requests": _requests(rows),
            "watch_log_problem": log.last_error,
        }
        if not is_shadow:
            if traded is None:
                out["traded"] = {"available": False,
                                 "note": "the TSLA ledger view is not attached to this build"}
            else:
                # The trading path's own record of the day: the rows and the signals come from
                # its tables (`macd_rsi_bar`, the ledger), not from the watcher's files.
                out["traded"] = {k: v for k, v in traded.items()
                                 if k not in ("live", "signals", "recent_bars")}
                if isinstance(traded.get("signals"), list):
                    out["signals"] = traded["signals"]
                if isinstance(traded.get("recent_bars"), list):
                    out["recent_bars"] = traded["recent_bars"]
            out["learned"] = _learned_block(rows)
        return json_safe(out)
    except Exception as exc:                          # a panel never raises
        return json_safe({**base, "available": False, "symbol": sym,
                          "note": f"the page data could not be read: {type(exc).__name__}"})


def payload_all(config: Mapping[str, Any] | None, data_dir: str | Path | None, now: dt.datetime,
                *, traded_provider: Callable[[str, dt.date], Mapping[str, Any]] | None = None
                ) -> dict[str, Any]:
    """Every watched symbol's page in one answer, so the dashboard makes ONE extra read a refresh:
    ``{"available": ..., "symbols": {"TSLA": payload}}`` (TSLA alone since 20 Nov 2026, N13).
    Each entry is exactly what :func:`payload` gives for that symbol, so one symbol that cannot be
    read is ``available: false`` in its own entry and never takes the others with it.
    """
    out = {sym: payload(config, data_dir, sym, now, traded_provider=traded_provider)
           for sym in WATCHED_SYMBOLS}
    return {"available": any(p.get("available") for p in out.values()),
            "paper_experiment": PAPER_EXPERIMENT_LINE, "symbols": out}
