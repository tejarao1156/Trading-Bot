"""A COPY of three other readings into the entry record of a ``long_term`` buy, and the one guarded call that builds
the record (LONG-TERM-ENTRY-RECORD, 24 Nov 2026). Record only.

**The conflict this module is built around.** SEGREGATION (11 Nov 2026) says ``long_term`` reads no shadow strategy's
reading: a change made to the opening drive or MACD/RSI for its own reasons must never move what ``long_term`` buys
(``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py``,
``tests/test_long_term_bought_whatever_direction_the_opening_drive_read.py``). A RECORD of what those strategies and the
chart said at the buy is not a read for a decision, and it is what the day review needs to ask whether they agreed. So
the copy lives HERE, outside ``long_term``'s two decision modules; it takes duck-typed objects (``getattr`` with
defaults) and imports no shadow module; and what it returns goes ONLY into ``meta`` (never into a call to a function
of ``long_term``'s picker or exit). ``tests/test_the_entry_record_reached_a_decision.py`` fails the build if any other
module reads the key back, and ``tests/test_the_entry_record_imported_a_shadow_module.py`` fails it if this module or
the two it works with import a shadow module.

A reading from another cycle is never recorded as this cycle's: it must carry the cycle's own clock. One that cannot be
read (an object with no such field, a stub, a strategy that is off) is ``{"why": ...}``, never a default and never
zero. Nothing here raises.

**NOT CLAIMED: that any of the three readings is information.** They all read one price path (the 23 Nov day review's
R1): the record copies what each said and does not score them.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Callable
from typing import Any

from tbot.data.bars import BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.paper_trading.compute.long_term_entry_record import build_entry_record

log = logging.getLogger(__name__)

__all__ = ["collect_readings", "entry_record_for"]

_FAULTS_LOGGED: set[str] = set()


def _num(value: object, digits: int = 6) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return round(number, digits) if math.isfinite(number) else None


def _text(value: object) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


def _stamp(value: object) -> str | None:
    return value.isoformat() if isinstance(value, dt.datetime) else None


def _same_cycle(stamp: object, at: dt.datetime) -> bool:
    """Whether a reading's own clock is this cycle's clock. A reading with no clock is not placed: it is not this
    cycle's by assumption."""
    return isinstance(stamp, dt.datetime) and stamp.tzinfo is not None and stamp == at


def _drive(state: object, at: dt.datetime) -> dict[str, Any]:
    reading = getattr(state, "opening_drive", None)
    if reading is None:
        return {"why": "no opening-drive reading this cycle"}
    if not _same_cycle(getattr(reading, "at", None), at):
        return {"why": "the drive's reading is from another cycle, or carries no clock, so it is not copied"}
    chart = getattr(reading, "chart", None)
    if chart is None:
        return {"why": "the chart was never asked (the move did not clear, or the gate is off)"}
    trend = getattr(reading, "trend", None)
    failed = getattr(chart, "failed", ())
    return {
        "state": _text(getattr(chart, "state", None)),
        "failed": [str(f) for f in failed] if isinstance(failed, tuple | list) else None,
        "mode": _text(getattr(chart, "mode", None)),
        "adx": _num(getattr(trend, "adx", None), 3),
        "rsi": _num(getattr(chart, "rsi", None), 3),
        "macd_hist": _num(getattr(chart, "macd_hist", None), 5),
        "at": _stamp(getattr(reading, "at", None)),
        "same_cycle": True,
    }


def _macd(cycle: object, at: dt.datetime) -> dict[str, Any]:
    if cycle is None:
        return {"why": "macd_rsi did not run this cycle (off, or no runtime)"}
    if not _same_cycle(getattr(cycle, "at", None), at):
        return {"why": "the MACD/RSI cycle is from another cycle, or carries no clock, so it is not copied"}
    decision = getattr(cycle, "decision", None)
    if decision is None:
        return {"why": str(getattr(cycle, "note", None) or "macd_rsi read no bar this cycle")}
    reading = getattr(decision, "reading", None)
    return {
        "state": _text(getattr(decision, "status", None)),
        "reading_state": _text(getattr(reading, "state", None)),
        "side": _text(getattr(decision, "side", None)),
        "outcome": _text(getattr(cycle, "outcome", None)),
        "rsi": _num(getattr(reading, "rsi", None), 3),
        "rsi_prev": _num(getattr(reading, "rsi_prev", None), 3),
        "hist": _num(getattr(reading, "hist", None), 5),
        "hist_prev": _num(getattr(reading, "hist_prev", None), 5),
        "adx": _num(getattr(reading, "adx", None), 3),
        "bar_ts": _stamp(getattr(reading, "bar_ts", None)),
    }


def _regime(view: object) -> dict[str, Any]:
    chart = getattr(view, "chart", None)
    if chart is None:
        return {"why": "no chart regime this cycle"}
    return {
        "momentum": _text(getattr(chart, "momentum", None)),
        "extension": _text(getattr(chart, "extension", None)),
        "rsi": _num(getattr(chart, "rsi", None), 3),
        "macd_histogram": _num(getattr(chart, "macd_histogram", None), 5),
        "just_crossed": _text(getattr(chart, "just_crossed", None)),
        "direction": _text(getattr(chart, "direction", None)),
        "source": _text(getattr(chart, "source", None)),
    }


def collect_readings(*, state: object, view: object, macd_cycle: object, at: dt.datetime) -> dict[str, Any]:
    """The three readings the other desks hold at this cycle's clock, copied as plain data: ``drive`` (the opening
    drive's chart verdict, ``chart.state`` pass, veto or unreadable, the terms that failed, its mode, its ADX),
    ``macd_rsi`` (the rule's reading of the newest closed five-minute bar and how far its signal got) and ``regime``
    (the shared chart regime of ``build_view``), and ``donchian``, which is NOT computed for a candidate:
    ``donchian_trend_verdict`` needs a held position's ``opened_at``, so it is recorded as unread. Each group is
    guarded alone. Never raises."""
    out: dict[str, Any] = {}
    for name, build in (("drive", lambda: _drive(state, at)), ("macd_rsi", lambda: _macd(macd_cycle, at)),
                        ("regime", lambda: _regime(view))):
        try:
            out[name] = build()
        except Exception as exc:
            cause = f"{name}|{type(exc).__name__}: {exc}"
            if cause not in _FAULTS_LOGGED:
                _FAULTS_LOGGED.add(cause)
                log.exception("long_term entry record: the %s reading could not be copied; the record says so", name)
            out[name] = {"fault": f"{type(exc).__name__}: {exc}"}
    out["donchian"] = {"why": "not computed for an entry (it needs a held position's opened_at)"}
    return out


def entry_record_for(*, enabled: bool, at: dt.datetime, series: BarSeries | None, snapshot: ChainSnapshot,
                     quote: OptionQuote, profile: Any, asof: dt.date, state: object, view: object,
                     macd_cycle: object, iv_history: object | None,
                     atm_iv_of: Callable[[ChainSnapshot], float | None] | None = None,
                     flatten_min_of: Callable[[dt.datetime], object] | None = None) -> dict[str, Any] | None:
    """The entry record for this cycle's pick, or ``None`` when the switch is off. **Never raises**: any fault, even
    outside the record's own groups, is ``{"v": 1, "fault": "..."}`` (one log line per cause) and the order is
    exactly the order it would have been. Only ``enabled`` ``True`` builds a record. ``atm_iv_of`` is the RECORDER's own
    ATM IV function (``tbot.storage.history.atm_iv``, handed in by the proposer so that this module imports no ledger
    module), so the rank compares like with like; without it the ATM IV is unknown. ``flatten_min_of`` is the engine's own
    flatten window as a callable (REACHABLE-RANGE, option B, 26 Nov 2026), handed on to the record's ``reach`` group, which
    asks it inside its own guard; ``None`` leaves that group with no time-based number."""
    if enabled is not True:
        return None
    try:
        atm = None if atm_iv_of is None else atm_iv_of(snapshot)
        rank = None
        if iv_history is not None:
            rank = iv_history.rank(snapshot.source, at, atm)       # type: ignore[attr-defined]
        readings = collect_readings(state=state, view=view, macd_cycle=macd_cycle, at=at)
        return build_entry_record(at=at, series=series, snapshot=snapshot, quote=quote, profile=profile, asof=asof,
                                  atm_iv=atm, iv_rank=rank, readings=readings, flatten_min_of=flatten_min_of)
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        if f"record|{cause}" not in _FAULTS_LOGGED:
            _FAULTS_LOGGED.add(f"record|{cause}")
            log.exception("long_term entry record: the record could not be built (%s); the order is unchanged", cause)
        return {"v": 1, "fault": cause}
