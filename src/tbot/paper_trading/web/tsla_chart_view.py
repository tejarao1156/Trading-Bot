"""The Tesla chart's payload: bars, VWAP, MACD and RSI for every bar, the F2 gate's own verdicts and the lots' buys and sells. Read-only (Part S, 7 Dec 2026).

**Reader of** the one-minute tape the loop publishes each cycle (``MinuteTape``), the inputs the F2 gate prepared (``GateInputs``, the very tuple the rule is
given) and, through ``read_chart_ledger``, the rejection rows the gate writes and the fills of ``long_term`` (SELECT only, on a connection the caller opened
read-only). **Writer of** nothing: it places no order, writes no row and reads no setting; the dashboard cannot act on the bot (CLAUDE.md section 7).

Every number comes from the rule's own code: ``multi_tf_rule.timeframe_series`` for the bars and the indicators, ``timeframe_readings`` for the checks and
``evaluate`` for the verdict. No MACD or RSI formula is written here. ``unknown`` is ``None``, never 0. A bar the rule would have filled is said (``filled``).
Every instant is Eastern. The heavy part (``chart_core``) depends only on the published view, so a caller may cache it per view; the ages are worked out per
request in ``tsla_chart_payload``.

**NOT CLAIMED: any edge.** The chart shows what the rule read and what the gate said; it does not say what will happen.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import multi_tf_rule as rule
from tbot.paper_trading.compute.long_term_entry_gate import FAILED_PREFIX, NOTE_PREFIX

__all__ = [
    "FAILED_PREFIX",
    "GATE_KINDS",
    "NOTE_PREFIX",
    "WARMUP_CLOSES",
    "ChartLedger",
    "MinuteTape",
    "ParsedNote",
    "chart_core",
    "gate_code_info",
    "parse_gate_note",
    "read_chart_ledger",
    "tsla_chart_payload",
]

WARMUP_CLOSES = 181
"""Closes the rule's MACD needs before its first value (``tbot.compute.indicators.MACD_WARMUP`` is 180; a test holds the two together)."""

STALE_CYCLES = 3
"""A published tape older than this many cycles is stale (in session)."""

MAX_GATE_MARKS = 800
_LEDGER_PAD = dt.timedelta(hours=12)
_ROUTINE = "long_term: "


# ------------------------------------------------------------------------------------------------- what the loop publishes
@dataclass(frozen=True, slots=True)
class MinuteTape:
    """The one-minute tape ``long_term``'s own direction read was made from, as the loop held it at the cycle clock ``at`` (an immutable copy).

    ``reason`` is the bar book's own words when it gave nothing; ``mode`` is the bar book's mode (``on``, ``shadow`` or ``off``)."""

    at: dt.datetime
    bars: tuple[Bar, ...]
    reason: str | None
    mode: str | None


# ------------------------------------------------------------------------------------------------- the gate's words
GATE_KINDS = ("pass", "check", "calm", "no_side", "window", "bought", "mismatch", "data", "fault", "unknown")

_FIXED: dict[str, tuple[str, str]] = {
    "passed": ("pass", "The rule said buy: every check held on the 1, 5 and 15 minute bars."),
    "candidate": ("pass", "The rule said buy: every check held on the 1, 5 and 15 minute bars."),
    "before_0950": ("window", "Too early: the rule starts at 09:50, 20 minutes after the open."),
    "after_cut": ("window", "Too late: the rule stops 30 minutes before the close."),
    "outside_session": ("window", "The exchange is not open: the gate says nothing."),
    "no_0930_bar": ("data", "There is no 09:30 bar yet, so the rule has nothing to read."),
    "today_unusable": ("data", "Too many minutes of today are missing (more than 10), so the rule does not read today."),
    "stale_bar": ("data", "The newest one-minute bar is older than 120 seconds, so the rule does not trust it."),
    "d2_unknown": ("data", "The volatility label of the last 20 days (D2) is not known, so the rule says no."),
    "d2_low": ("calm", "The last 20 days were calm (D2 low): the rule does not buy on a calm stretch."),
    "d5a_unknown": ("data", "The size of the first 20 minutes against the last 20 days (D5a) is not known, so the rule says no."),
    "d5a_narrow": ("calm", "The first 20 minutes were narrow against the last 20 days (D5a narrow): the rule does not buy."),
    "no_a_signal": ("no_side", "TSLA has not moved 0.15% from the open: the rule has no side."),
    "inputs_not_wired": ("data", "The gate has no inputs object, so it cannot read the rule's history."),
    "bars_off": ("data", "The Webull bar book is not on, so the gate has no bars."),
    "bars_unusable": ("data", "The bar book gave no usable one-minute series."),
    "already_bought_today": ("bought", "long_term has bought today: the rule allows one buy a day."),
    "inputs_stale": ("data", "The prepared history is not for today's date, so the gate says no."),
    "side_mismatch": ("mismatch", "The rule's side and long_term's own direction read disagree, so there is no buy."),
}
_CHECK_WORDS = {
    "above_open": "the price is not on the side of the open that the trade needs",
    "above_vwap": "the price is not on the side of the day's VWAP that the trade needs",
    "macd": "the MACD histogram is not on the side that the trade needs",
    "rsi": "the RSI is not on the side of 50 that the trade needs",
}
_TF_FAIL = re.compile(r"^tf(\d+)_fail:([a-z_]+)$")


def gate_code_info(code: str) -> tuple[str, str]:
    """``(kind, plain words)`` for a reason code the rule or the gate writes. A code this table does not know is ``unknown`` with its text."""
    if isinstance(code, str):
        if code in _FIXED:
            return _FIXED[code]
        m = _TF_FAIL.match(code)
        if m and int(m.group(1)) in rule.RULE_TIMEFRAMES:
            k, check = int(m.group(1)), m.group(2)
            if check == "no_bar":
                return "data", f"The {k}-minute timeframe has no closed bar to read yet."
            if check in _CHECK_WORDS:
                return "check", f"The {k}-minute bar failed a check: {_CHECK_WORDS[check]}."
        if code.startswith("fault:"):
            return "fault", f"The gate raised an error ({code[6:] or 'unknown'}): there was no buy this cycle."
    return "unknown", f"The gate gave a reason this chart has no words for: {code}"


@dataclass(frozen=True, slots=True)
class ParsedNote:
    reason: str
    t_text: str | None
    side: str | None
    fault: bool


_REASON = re.compile(r"[^\s(]+")
_T_SIDE = re.compile(r"(?<![A-Za-z])t (\d{2}:\d{2}) (call|put|no side)\b")
_FAULT_CODE = re.compile(r"\(fault:(\w+)\)")
_FAULT_CLASS = re.compile(r"^\s*:?\s*(\w+):")


def parse_gate_note(text: object) -> ParsedNote | None:
    """Read the note the gate writes (``long_term: F2 gate: <reason> (...)``) or its fault note (``long_term: F2 GATE FAILED: ...``). Anything else is ``None``."""
    if not isinstance(text, str) or not text:
        return None
    body = text[len(_ROUTINE):] if text.startswith(_ROUTINE) else text
    if body.startswith(FAILED_PREFIX):
        rest = body[len(FAILED_PREFIX):]
        m = _FAULT_CODE.search(rest)
        if m:
            code = f"fault:{m.group(1)}"
        else:
            c = _FAULT_CLASS.match(rest)
            code = f"fault:{c.group(1)}" if c else "fault:unknown"
        return ParsedNote(code, None, None, True)
    if not body.startswith(NOTE_PREFIX):
        return None
    rest = body[len(NOTE_PREFIX):]
    m = _REASON.match(rest)
    if not m:
        return None
    reason = m.group(0)
    ts = _T_SIDE.search(rest)
    side = None if ts is None or ts.group(2) == "no side" else ts.group(2)
    return ParsedNote(reason, ts.group(1) if ts else None, side, False)


# ------------------------------------------------------------------------------------------------- the ledger (SELECT only)
@dataclass(frozen=True, slots=True)
class ChartLedger:
    """What ``read_chart_ledger`` read for one session. ``*_ok`` False means the read failed (``*_why`` says how): never read that as "nothing happened"."""

    gate_ok: bool
    gate_why: str | None
    gate_rows: tuple[tuple[dt.datetime, str, str], ...] = ()
    fills_ok: bool = False
    fills_why: str | None = None
    fills: tuple[dict[str, Any], ...] = field(default=())


def _text(exc: BaseException) -> str:
    return f"{type(exc).__name__}"


def _parse_stamp(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        got = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return got if got.tzinfo is not None else None


def _prefix(when: dt.datetime) -> str:
    return when.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _gate_rows(conn: Any, session_open: dt.datetime, session_close: dt.datetime) -> tuple[tuple[dt.datetime, str, str], ...]:
    lo, hi = _prefix(session_open - _LEDGER_PAD), _prefix(session_close + _LEDGER_PAD)
    rows = conn.execute(
        "SELECT as_of, rule_code, detail FROM rejection WHERE as_of >= ? AND as_of < ? "
        "AND (rule_code = 'LONG_TERM_F2_GATE' OR (rule_code = 'STAGE_ERROR' AND detail LIKE ?)) ORDER BY as_of",
        (lo, hi, _ROUTINE + FAILED_PREFIX + "%")).fetchall()
    out = []
    for r in rows:
        when = _parse_stamp(r[0])
        if when is None or not (session_open <= when < session_close) or not isinstance(r[2], str):
            continue
        out.append((when, str(r[1]), r[2]))
    return tuple(out)


def _event_meta(conn: Any, order_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not order_ids:
        return {}
    marks = ",".join("?" for _ in order_ids)
    rows = conn.execute(f"SELECT order_id, seq, payload_json FROM order_events WHERE order_id IN ({marks}) ORDER BY order_id, seq", order_ids).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        try:
            payload = json.loads(r[2])
        except (TypeError, ValueError):
            continue
        meta = payload.get("meta") if isinstance(payload, dict) else None
        if isinstance(meta, dict):
            out[str(r[0])] = meta              # the newest event that carries a meta wins
    return out


def _fills(conn: Any, session_open: dt.datetime, session_close: dt.datetime) -> tuple[dict[str, Any], ...]:
    from tbot.storage.roundtrips import read_round_trips

    lo, hi = _prefix(session_open - _LEDGER_PAD), _prefix(session_close + _LEDGER_PAD)
    rows = conn.execute(
        "SELECT f.order_id, f.filled_at, f.price, f.qty, oc.occ_symbol FROM long_term_fills AS f "
        "JOIN option_contract AS oc ON oc.contract_id = f.contract_id "
        "WHERE f.venue = 'webull' AND f.filled_at >= ? AND f.filled_at < ? ORDER BY f.filled_at", (lo, hi)).fetchall()
    picked = []
    for r in rows:
        when = _parse_stamp(r[1])
        if when is not None and session_open <= when < session_close:
            picked.append((when, r))
    metas = _event_meta(conn, sorted({str(r[0]) for _w, r in picked}))
    trips = read_round_trips(conn)
    nets: dict[str, float] = {}
    if trips is not None:
        for t in trips[0]:
            if t.exit_order_id:
                nets[t.exit_order_id] = nets.get(t.exit_order_id, 0.0) + t.net
    out = []
    for when, r in picked:
        qty = r[3]
        buy = isinstance(qty, (int, float)) and qty > 0
        meta = metas.get(str(r[0]), {})
        long_term = meta.get("long_term")
        out.append({
            "at": when.astimezone(ET),
            "order_id": str(r[0]),
            "side": "buy" if buy else "sell",
            "qty": abs(int(qty)) if isinstance(qty, (int, float)) else None,
            "price": float(r[2]),
            "occ": str(r[4]),
            "reason": None if buy else (meta.get("reason") if isinstance(meta.get("reason"), str) else None),
            "rule": long_term.get("rule") if buy and isinstance(long_term, dict) and isinstance(long_term.get("rule"), dict) else None,
            "net": None if buy else nets.get(str(r[0])),
        })
    return tuple(out)


def read_chart_ledger(conn: Any, day: dt.date, session_open: dt.datetime, session_close: dt.datetime) -> ChartLedger:
    """The gate's rows and the lots' fills of one session. ``conn`` must be a read-only connection; every statement is a SELECT. Never raises: a read that failed
    is ``*_ok`` False with the exception's name, so the page says "not read" and not "nothing happened"."""
    del day                                    # the session's own open and close bound the read
    try:
        gate_rows, gate_ok, gate_why = _gate_rows(conn, session_open, session_close), True, None
    except Exception as exc:
        gate_rows, gate_ok, gate_why = (), False, f"the gate's rows could not be read ({_text(exc)})"
    try:
        fills, fills_ok, fills_why = _fills(conn, session_open, session_close), True, None
    except Exception as exc:
        fills, fills_ok, fills_why = (), False, f"the lots' fills could not be read ({_text(exc)})"
    return ChartLedger(gate_ok, gate_why, gate_rows, fills_ok, fills_why, fills)


# ------------------------------------------------------------------------------------------------- the payload
def _num(x: object) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _iso(when: dt.datetime | None) -> str | None:
    return when.astimezone(ET).isoformat() if when is not None else None


def _unavailable(why: str) -> dict[str, Any]:
    return {"available": False, "why": why}


def _occ_words(occ: str) -> str:
    m = re.match(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$", occ)
    if not m:
        return occ
    try:
        expiry = dt.datetime.strptime(m.group(2), "%y%m%d")
    except ValueError:
        return occ
    strike = int(m.group(4)) / 1000.0
    return f"{m.group(1)} {strike:g} {'call' if m.group(3) == 'C' else 'put'}, expires {expiry:%d %b %Y}"


def _gate_section(reads: ChartLedger | None, day: dt.date) -> dict[str, Any]:
    if reads is None:
        return {"read": False, "why": "the ledger was not read for this view", "marks": [], "counts": {}, "last": None}
    if not reads.gate_ok:
        return {"read": False, "why": reads.gate_why or "the gate's rows could not be read", "marks": [], "counts": {}, "last": None}
    marks: list[dict[str, Any]] = []
    for when, _code, detail in reads.gate_rows[-MAX_GATE_MARKS:]:
        note = parse_gate_note(detail)
        if note is None:
            continue
        kind, words = gate_code_info(note.reason)
        t = None
        if note.t_text:
            hh, mm = note.t_text.split(":")
            t = dt.datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=ET)
        marks.append({"at": _iso(when), "t": _iso(t), "code": note.reason, "kind": kind, "words": words, "side": note.side})
    counts: dict[str, int] = {}
    for m in marks:
        counts[m["kind"]] = counts.get(m["kind"], 0) + 1
    return {"read": True, "why": None, "marks": marks, "counts": counts, "last": marks[-1] if marks else None}


def _fills_section(reads: ChartLedger | None) -> dict[str, Any]:
    if reads is None:
        return {"read": False, "why": "the ledger was not read for this view", "marks": []}
    if not reads.fills_ok:
        return {"read": False, "why": reads.fills_why or "the lots' fills could not be read", "marks": []}
    marks = [{"at": _iso(f["at"]), "side": f["side"], "qty": f["qty"], "price": _num(f["price"]), "occ": f["occ"], "contract_words": _occ_words(f["occ"]),
              "reason": f["reason"], "rule": f["rule"], "net": _num(f["net"])} for f in reads.fills]
    return {"read": True, "why": None, "marks": marks}


def _inputs_state(inputs: Any, day: dt.date, long_term_enabled: bool, gate_mode: str) -> tuple[bool, str | None]:
    if inputs is not None and getattr(inputs, "day", None) == day:
        return True, None
    if not long_term_enabled:
        return False, "long_term is off, so the gate prepares no history: the indicators are not shown"
    if gate_mode != "multi_tf":
        return False, f"the entry gate mode is {gate_mode}, so the gate prepares no history: the indicators are not shown"
    if inputs is None:
        return False, "the gate prepares its history at 09:30 each trading day: it has not yet (or it failed), so the indicators are not shown"
    return False, f"the prepared history is for {getattr(inputs, 'day', '?')}, not for {day}: the indicators are not shown"


def _row(sr: rule.TfSeries, j: int) -> dict[str, Any]:
    return {"end": _iso(sr.end[j]), "close": sr.c[j], "vwap": sr.vwap[j], "macd": sr.macd[j], "signal": sr.signal[j], "hist": sr.hist[j], "rsi": sr.rsi[j]}


def _diff(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _timeframe(sr: rule.TfSeries, has_inputs: bool, why_missing: str | None, check_row: rule.TfReading | None, side: int) -> dict[str, Any]:
    n = len(sr.end)
    out: dict[str, Any] = {
        "in_rule": sr.k in rule.RULE_TIMEFRAMES, "end": [_iso(e) for e in sr.end], "o": list(sr.o), "h": list(sr.h), "l": list(sr.l), "c": list(sr.c),
        "filled": list(sr.filled), "vwap": [_num(v) for v in sr.vwap], "macd": [_num(v) for v in sr.macd], "signal": [_num(v) for v in sr.signal],
        "hist": [_num(v) for v in sr.hist], "rsi": [_num(v) for v in sr.rsi], "rule_had_bar": list(sr.rule_had_bar),
    }
    if not has_inputs:
        out.update(available=False, why=why_missing, warmup=None)
    else:
        known = n > 0 and sr.hist[-1] is not None and sr.rsi[-1] is not None
        out["warmup"] = {"have": sr.history, "need": WARMUP_CLOSES}
        out["available"] = known
        out["why"] = None if known else f"warm-up: the indicators need {WARMUP_CLOSES} closes and have {sr.history}"
    if n == 0:
        out["now"] = None
        return out
    now = _row(sr, n - 1)
    prev = _row(sr, n - 2) if n >= 2 else None
    now["prev"] = prev
    now["change"] = None if prev is None else {"hist": _diff(now["hist"], prev["hist"]), "rsi": _diff(now["rsi"], prev["rsi"])}
    checks = None
    if has_inputs and side != 0 and check_row is not None and sr.k in rule.RULE_TIMEFRAMES:
        checks = {"above_open": check_row.above_open, "above_vwap": check_row.above_vwap, "macd": check_row.macd, "rsi_ok": check_row.rsi_ok}
    now["checks"] = checks
    out["now"] = now
    return out


def chart_window(view: Any) -> tuple[dt.date, dt.datetime, dt.datetime] | None:
    """The session the published tape belongs to: (its Eastern date, its open, its close), or None when the tape says nothing the chart can use. The route reads the
    ledger for exactly this window, so the ledger read and the chart are of one session. Never raises."""
    try:
        tape = getattr(view, "minute_tape", None)
        bars = [b for b in (getattr(tape, "bars", None) or ()) if isinstance(b, Bar) and b.is_regular_session]
        if not bars:
            return None
        day = max(b.ts.astimezone(ET).date() for b in bars)
        session = session_for(day)
        return None if session is None else (day, session.open, session.close)
    except Exception:
        return None


def chart_core(view: Any, reads: ChartLedger | None, *, long_term_enabled: bool = True, gate_mode: str = "multi_tf") -> dict[str, Any]:
    """Everything in the payload that depends on the published view alone (not on the clock of the request). Never raises."""
    try:
        return _chart_core(view, reads, long_term_enabled, gate_mode)
    except Exception as exc:                  # a cycle and a request never raise
        return _unavailable(f"the chart could not be built ({type(exc).__name__}: {exc})")


def _chart_core(view: Any, reads: ChartLedger | None, long_term_enabled: bool, gate_mode: str) -> dict[str, Any]:
    tape = getattr(view, "minute_tape", None)
    if tape is None:
        return _unavailable("the loop has not published the one-minute tape yet")
    if not isinstance(tape, MinuteTape) and not (hasattr(tape, "at") and hasattr(tape, "bars")):
        return _unavailable("the published tape is not a one-minute tape")
    at = getattr(tape, "at", None)
    if not isinstance(at, dt.datetime):
        return _unavailable("the published tape has no cycle clock")
    if at.tzinfo is None:
        return _unavailable("the published tape's cycle clock has no time zone")
    bars = [b for b in (getattr(tape, "bars", None) or ()) if isinstance(b, Bar)]
    reason = getattr(tape, "reason", None)
    regular = [b for b in bars if b.is_regular_session]
    if not regular:
        return _unavailable(reason if isinstance(reason, str) and reason else "the bar book has no regular-session one-minute bar yet")
    day = max(b.ts.astimezone(ET).date() for b in regular)
    session = session_for(day)
    if session is None:
        return _unavailable(f"the exchange was closed on {day}")
    today = [b for b in regular if b.ts.astimezone(ET).date() == day]
    inputs = getattr(view, "gate_inputs", None)
    has_inputs, why_missing = _inputs_state(inputs, day, long_term_enabled, gate_mode)
    prior = inputs.prior if has_inputs else ()
    a = rule.a_signal(today, session.open, at)
    if a.t is None:
        return _unavailable("no 09:30 bar yet: the chart starts with it")
    timeframes: dict[str, Any] = {}
    series = {k: rule.timeframe_series(today, prior, session.open, session.close, at, k, indicators=has_inputs) for k in rule.DISPLAY_TIMEFRAMES}
    side = a.side
    checks: dict[int, rule.TfReading] = {}
    if has_inputs:
        checks = {r.k: r for r in rule.timeframe_readings(today, prior, session.open, session.close, at, side, ks=rule.DISPLAY_TIMEFRAMES)}
    for k in rule.DISPLAY_TIMEFRAMES:
        timeframes[str(k)] = _timeframe(series[k], has_inputs, why_missing, checks.get(k), side)
    inputs_out: dict[str, Any]
    if has_inputs:
        v = rule.evaluate(today, prior, session.open, session.close, at, inputs.d2.label)
        kind, words = gate_code_info(v.reason)
        verdict = {"reason": v.reason, "kind": kind, "words": words, "side": v.side_name}
        inputs_out = {"available": True, "why": None, "day": day.isoformat(), "d2": inputs.d2.label, "d2_reason": inputs.d2.reason,
                      "n_prior_sessions": len(prior), "indicator_dates": [d.isoformat() for d in v.indicator_dates],
                      "d5a": v.d5a_label, "r20": _num(v.r20), "r20_median": _num(v.r20_median), "d5a_dates": [d.isoformat() for d in v.prior_dates]}
    else:
        verdict = {"reason": "inputs_unavailable", "kind": "data", "words": why_missing, "side": None}
        inputs_out = {"available": False, "why": why_missing, "day": day.isoformat(), "d2": None, "d2_reason": None, "n_prior_sessions": 0, "indicator_dates": [],
                      "d5a": None, "r20": None, "r20_median": None, "d5a_dates": []}
    open_px = _num(a.open_px)
    return {
        "available": True, "why": None,
        "session": {"date": day.isoformat(), "open": session.open.isoformat(), "close": session.close.isoformat(),
                    "in_session": session.open <= at < session.close},
        "tape_at": _iso(at), "newest_bar_end": _iso(a.t), "bars_mode": getattr(tape, "mode", None),
        "open_px": open_px,
        "trigger_up": None if open_px is None else open_px * (1 + rule.MOVE_THRESHOLD),
        "trigger_down": None if open_px is None else open_px * (1 - rule.MOVE_THRESHOLD),
        "window": {"from": (session.open + dt.timedelta(minutes=rule.ENTRY_AFTER_OPEN_MIN)).isoformat(),
                   "to": (session.close - dt.timedelta(minutes=rule.CUT_BEFORE_CLOSE_MIN)).isoformat()},
        "a_signal": {"side": {1: "call", -1: "put", 0: None}[a.side], "move": _num(a.move), "t": _iso(a.t)},
        "inputs": inputs_out,
        "verdict_now": verdict,
        "timeframes": timeframes,
        "gate": _gate_section(reads, day),
        "fills": _fills_section(reads),
    }


def tsla_chart_payload(view: Any, now: dt.datetime, reads: ChartLedger | None, *, core: dict[str, Any] | None = None, cycle_seconds: float = 60.0,
                       long_term_enabled: bool = True, gate_mode: str = "multi_tf") -> dict[str, Any]:
    """The payload of one request: ``chart_core`` (or the cached ``core`` of the same view) plus the ages worked out from ``now``, the clock of the request."""
    try:
        base = core if core is not None else chart_core(view, reads, long_term_enabled=long_term_enabled, gate_mode=gate_mode)
        if not base.get("available"):
            return dict(base)
        if not isinstance(now, dt.datetime) or now.tzinfo is None:
            return _unavailable("the request clock has no time zone")
        out = dict(base)
        session = dict(base["session"])
        s_open, s_close = dt.datetime.fromisoformat(session["open"]), dt.datetime.fromisoformat(session["close"])
        in_session = s_open <= now < s_close
        session["in_session"] = in_session
        out["session"] = session
        bar_age = round((now - dt.datetime.fromisoformat(base["newest_bar_end"])).total_seconds(), 1)
        cycle_age = round((now - dt.datetime.fromisoformat(base["tape_at"])).total_seconds(), 1)
        out.update(newest_bar_age_s=bar_age, tape_age_s=cycle_age, cycle_at=base["tape_at"], cycle_seconds=_num(cycle_seconds), cycle_age_s=cycle_age,
                   stale=False, stale_why=None)
        if in_session:
            why = []
            if bar_age > rule.STALE_S:
                why.append(f"the newest bar ended {bar_age:.0f} s ago; the rule treats a bar older than {rule.STALE_S:.0f} s as stale")
            if cycle_age > STALE_CYCLES * cycle_seconds:
                why.append(f"the loop last published the tape {cycle_age:.0f} s ago (more than {STALE_CYCLES} cycles)")
            if why:
                out.update(stale=True, stale_why="; ".join(why))
        return out
    except Exception as exc:
        return _unavailable(f"the chart could not be built ({type(exc).__name__}: {exc})")
