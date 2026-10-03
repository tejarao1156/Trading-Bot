#!/usr/bin/env python
"""Read-only probe of the Webull DATA key for pre-market prices and bars.

Run by hand, once per moment, on Monday 5 Oct 2026 (labels 0405, 0700, 0845,
0920 and 0927 are the planned moments; the label is free text recorded in the
file, and the clock is read from the machine):

    ./.venv/bin/python scripts/probe_webull_premarket.py --label 0405
    ./.venv/bin/python scripts/probe_webull_premarket.py --label 0405 --dry-run

**What it asks, and nothing else.** One invocation is one probe moment and makes
exactly four DATA requests, two seconds apart, each with a hard timeout:

1. bars  ``POST /market-data/stocks/bars/list``  TSLA, category US_STOCK,
   timespan M1, count 200, trading_sessions PRE,RTH
2. bars  the same for SPY, QQQ, VIXY, category US_ETF
3. snapshot  ``GET /market-data/stocks/snapshots/list``  TSLA, US_STOCK,
   extend_hour_required true
4. snapshot  the same for SPY, QQQ, VIXY, US_ETF

It sends them through the bot's own reader (``WebullQuotes``) and its market-data
client, adds no header and no identity of its own, never retries, and imports
nothing that can trade: the whole import closure is held to that by
``tests/test_probe_webull_premarket.py``. It shares the live bot's app key and
therefore its request quota, which is why it refuses to send anything between
09:28:00 and 10:00:00 Eastern on a weekday (on 1 Oct three option-snapshot reads
timed out at 09:30:09 and opened the host breaker for 900 s).

**What it writes.** ``docs/audit/webull-premarket-probe-2026-10-05.json``: a JSON
list, one record per label, written through a temporary file and an atomic
rename. The same label replaces its own record in place and never duplicates.
Each record holds, for each of the four requests, the outcome class (ok,
http_status, timeout, error or not_sent), the field names and values of the body
with every timestamp also given as an aware America/New_York time, and the
verdict. Never headers, never the app key, the secret, a token or any other
credential or identifier. A field the body does not carry is recorded as null
with the state ``absent``: never as 0 and never as the regular close.

**Pre-registered criteria, version premarket-probe-criteria/1.** The verdict is a
function of the recorded body alone (``evaluate``). ``PASS`` needs a measurement
that clears the bar; ``FAIL`` is a measurement that does not; where the data to
judge a criterion is missing the verdict is ``NOT MEASURED``, never ``PASS``. A
bad reading is evidence at any sample size, so one counter-example fails a
criterion even when another request went unmeasured.

(a) bars. Every symbol returns rows stamped PRE by the venue's own
``trading_session`` field, with a time on the probe's own Eastern date (rows from
an earlier session prove nothing about this pre-market); every group declares
``delay_minutes`` equal to exactly 0 (anything else, or absent, fails); every
volume is a finite number.

(b) snapshot. ``extend_hour_last_price`` and ``extend_hour_last_trade_time`` are
present and usable; ``pre_close`` is present; the last trade is at most
60 seconds old at the 0700, 0845, 0920 and 0927 labels and at most
300 seconds old at 0405 (a label that is not one of the five has no
pre-registered limit, so the age is NOT MEASURED); the extend-hour price is
within 0.50 dollars of the close
of the PRE one-minute bar of the same minute as that last trade (no such bar:
NOT MEASURED). The age is the time the answer was read back minus the trade
time; a trade stamped more than 5 seconds in the future is NOT MEASURED, because
it is a clock skew or a wrong unit. The documented trade time is an int64 whose
unit the Data API page warns not to assume, so both milliseconds and seconds
since the epoch are read, and a number that is neither is not a time. (b) is
judged over all four symbols; the TSLA-only line is what the pre-market
predictor needs.

(c) ETFs. Neither US_ETF request returned HTTP 403 or
MARKET_DATA_NOT_SUBSCRIBED. A timeout, a 5xx or a refusal to authenticate says
nothing about the entitlement, so it is NOT MEASURED.

**Exit code.** 0 the probe was judged (every criterion PASS or FAIL: a FAIL is a
judgement, not an error); 1 it ran but at least one criterion is NOT MEASURED;
2 it refused or could not start and sent nothing (blackout, naive clock, no
credentials, bad usage); 3 it ran but could not write the file. A failed request
never raises out of the script: it is recorded and the next request still runs.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import json
import math
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from tbot.data.webull_quotes import ARM_KEY, WebullQuotes, classify_failure  # noqa: E402
from tbot.market_calendar import ET  # noqa: E402

PASS = "PASS"
FAIL = "FAIL"
NOT_MEASURED = "NOT MEASURED"

CRITERIA_VERSION = "premarket-probe-criteria/1"
CRITERIA: dict[str, Any] = {
    "version": CRITERIA_VERSION,
    "fresh_s": {"0405": 300, "0700": 60, "0845": 60, "0920": 60, "0927": 60},
    "price_tolerance_dollars": "0.50",
    "delay_minutes": 0,
    "future_skew_allowed_s": 5,
    "blackout_et": ["09:28:00", "10:00:00"],
    "a_bars": "PRE rows on the probe's own date; delay_minutes exactly 0; finite volumes",
    "b_snapshot": ("extend-hour price and trade time present; trade age within the "
                   "label's limit; pre_close present; price within tolerance of the "
                   "PRE bar of the trade's minute"),
    "c_etf": "no HTTP 403 and no MARKET_DATA_NOT_SUBSCRIBED on either US_ETF request",
}

DEFAULT_OUT = ROOT / "docs" / "audit" / "webull-premarket-probe-2026-10-05.json"
DEFAULT_ENV_FILE = ROOT / ".env"

MAX_REQUESTS = 4
PAUSE_S = 2.0
HARD_TIMEOUT_S = 15.0
SDK_CONNECT_TIMEOUT_S = 5.0
SDK_READ_TIMEOUT_S = 10.0
BLACKOUT_START = dt.time(9, 28, 0)
BLACKOUT_END = dt.time(10, 0, 0)

EXIT_JUDGED, EXIT_UNJUDGED, EXIT_REFUSED, EXIT_WRITE_FAILED = 0, 1, 2, 3

BARS_PATH = "/market-data/stocks/bars/list"
SNAPSHOT_PATH = "/market-data/stocks/snapshots/list"

DATA_ENV_NAMES = ("WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
                  "WEBULL_DATA_ENDPOINT", "WEBULL_DATA_REGION")

SNAPSHOT_FIELDS = (
    "price", "close", "pre_close", "last_trade_time", "bid", "ask", "bid_size",
    "ask_size", "volume", "extend_hour_last_price", "extend_hour_high",
    "extend_hour_low", "extend_hour_change", "extend_hour_change_ratio",
    "extend_hour_volume", "extend_hour_last_trade_time")
TIME_FIELDS = frozenset({"last_trade_time", "extend_hour_last_trade_time"})
_TIME_KEYS = frozenset({"time", "timestamp", "trade_time", "last_trade_time", "quote_time",
                        "extend_hour_last_trade_time", "ovn_last_trade_time"})
_LIST_KEYS = ("result", "data", "items", "results", "quotes")
_BAR_LIST_KEYS = ("result", "data", "items", "bars", "klines", "candles")
_CREDENTIAL_KEY = re.compile(
    r"secret|token|password|passwd|authoriz|signature|app[-_]?key|api[-_]?key|"
    r"access[-_]?key|bearer", re.IGNORECASE)
_MIN_SECRET_LEN = 6
_ERROR_TEXT_MAX = 200

# Epoch plausibility windows (years 2000 to 2100). A number inside neither is
# not a time, and no unit is guessed for it.
_S_MIN, _S_MAX = 946_684_800.0, 4_102_444_800.0
_MS_MIN, _MS_MAX = _S_MIN * 1000.0, _S_MAX * 1000.0


# ---------------------------------------------------------------------- the spec
@dataclasses.dataclass(frozen=True)
class RequestSpec:
    name: str
    kind: str                       # "bars" or "snapshot"
    symbols: tuple[str, ...]
    category: str

    @property
    def path(self) -> str:
        return BARS_PATH if self.kind == "bars" else SNAPSHOT_PATH

    @property
    def method(self) -> str:
        return "POST" if self.kind == "bars" else "GET"


ETFS = ("SPY", "QQQ", "VIXY")
REQUESTS: tuple[RequestSpec, ...] = (
    RequestSpec("bars_tsla", "bars", ("TSLA",), "US_STOCK"),
    RequestSpec("bars_etf", "bars", ETFS, "US_ETF"),
    RequestSpec("snap_tsla", "snapshot", ("TSLA",), "US_STOCK"),
    RequestSpec("snap_etf", "snapshot", ETFS, "US_ETF"),
)
_SPEC = {s.name: s for s in REQUESTS}
_BARS_FOR = {"snap_tsla": "bars_tsla", "snap_etf": "bars_etf"}


def params_for(spec: RequestSpec) -> dict[str, str]:
    """The parameters sent beyond the symbols and the category, exactly."""
    if spec.kind == "bars":
        return {"timespan": "M1", "count": "200", "trading_sessions": "PRE,RTH"}
    # The lower-case string, as the documented wire form reads. The SDK would
    # send a Python True as "True".
    return {"extend_hour_required": "true"}


def call_sdk(market: Any, spec: RequestSpec) -> Any:
    """The one SDK call for ``spec``. The only place a request is made."""
    p = params_for(spec)
    if spec.kind == "bars":
        return market.get_batch_history_bar(
            list(spec.symbols), spec.category, p["timespan"], count=p["count"],
            trading_sessions=p["trading_sessions"])
    return market.get_snapshot(
        list(spec.symbols), spec.category,
        extend_hour_required=p["extend_hour_required"])


class BudgetExhausted(RuntimeError):
    """A fifth request was about to be sent."""


class RequestBudget:
    def __init__(self, limit: int = MAX_REQUESTS) -> None:
        self.limit = limit
        self.used = 0

    def take(self) -> None:
        if self.used >= self.limit:
            raise BudgetExhausted(f"more than {self.limit} requests in one probe")
        self.used += 1


@dataclasses.dataclass(frozen=True)
class MarketHandle:
    """The market-data client (built lazily, inside the request's deadline) and
    the host it dials. A host name is not a credential."""

    get_client: Callable[[], Any]
    host: str


# ----------------------------------------------------------------------- time
def require_aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None \
            or value.utcoffset() is None:
        raise ValueError(f"{name} is not timezone-aware; a zone is never guessed")
    return value


def in_blackout(now: dt.datetime) -> bool:
    """09:28:00 to 10:00:00 Eastern inclusive, on a weekday."""
    eastern = require_aware(now, "clock").astimezone(ET)
    if eastern.weekday() >= 5:
        return False
    return BLACKOUT_START <= eastern.time() <= BLACKOUT_END


def et_from_value(value: Any) -> dt.datetime | None:
    """An aware America/New_York time from an epoch number, a numeric string or
    an ISO-8601 string that carries its own offset; otherwise ``None``.

    A naive string is not given a zone. An epoch number is read as milliseconds
    or as seconds depending on which lands in 2000 to 2100, and as nothing if
    neither does.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if re.fullmatch(r"-?\d+(\.\d+)?", text):
            value = float(text)
        else:
            try:
                parsed = dt.datetime.fromisoformat(text)
            except ValueError:
                return None
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return None
            return parsed.astimezone(ET)
    if isinstance(value, int | float):
        x = float(value)
        if not math.isfinite(x):
            return None
        if _MS_MIN <= x <= _MS_MAX:
            x /= 1000.0
        elif not _S_MIN <= x <= _S_MAX:
            return None
        try:
            return dt.datetime.fromtimestamp(x, dt.UTC).astimezone(ET)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def iso(value: dt.datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat(timespec="seconds" if value.microsecond == 0 else "milliseconds")


def _minute(value: dt.datetime) -> dt.datetime:
    return value.replace(second=0, microsecond=0)


# ---------------------------------------------------------------------- values
def _decimal(value: Any) -> Decimal | None:
    """A finite number, or ``None``. Never zero for anything unreadable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def _field(row: Mapping[str, Any] | None, key: str) -> dict[str, Any]:
    """``{"value", "state"}``: ``absent`` when the body does not carry it (or
    carries null or an empty string), ``present`` otherwise. Times add ``et``."""
    raw = row.get(key) if isinstance(row, Mapping) else None
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {"value": None, "state": "absent"}
    out: dict[str, Any] = {"value": raw, "state": "present"}
    if key in TIME_FIELDS:
        out["et"] = iso(et_from_value(raw))
    return out


def snapshot_fields(row: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    return {name: _field(row, name) for name in SNAPSHOT_FIELDS}


def _rows(body: Any) -> list[dict]:
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    if isinstance(body, dict):
        for key in _LIST_KEYS:
            value = body.get(key)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, dict)]
        if "symbol" in body:
            return [body]
    return []


def _match(rows: list[dict], symbol: str, only: bool) -> dict | None:
    """The row for ``symbol``. A lone row naming no symbol is accepted only when
    exactly one symbol was asked for; a row naming another symbol never is."""
    for row in rows:
        if str(row.get("symbol") or "").strip().upper() == symbol:
            return row
    if only and len(rows) == 1 and not str(rows[0].get("symbol") or "").strip():
        return rows[0]
    return None


def _bars_of(group: Mapping[str, Any]) -> list[dict]:
    for key in _BAR_LIST_KEYS:
        value = group.get(key)
        if isinstance(value, list):
            return [r for r in value if isinstance(r, dict)]
    return []


def _bar_time(row: Mapping[str, Any]) -> dt.datetime | None:
    for key in ("time", "timestamp", "trade_time"):
        got = et_from_value(row.get(key))
        if got is not None:
            return got
    return None


def _session(row: Mapping[str, Any]) -> str:
    return str(row.get("trading_session") or "").strip().upper()


# --------------------------------------------------------------------- scrubbing
def scrub(node: Any, secrets: Sequence[str]) -> Any:
    """A copy with every credential removed: values of credential-shaped keys,
    and any known secret wherever it appears in a string. Non-finite floats
    become strings so the file stays valid JSON."""
    known = [s for s in secrets if s and len(s) >= _MIN_SECRET_LEN]

    def clean(text: str) -> str:
        for secret in known:
            text = text.replace(secret, "<redacted>")
        return text

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                key = clean(str(k))
                out[key] = "<redacted>" if _CREDENTIAL_KEY.search(key) else walk(v)
            return out
        if isinstance(value, list | tuple):
            return [walk(v) for v in value]
        if isinstance(value, str):
            return clean(value)
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        if value is None or isinstance(value, bool | int | float):
            return value
        return clean(str(value))

    return walk(node)


def annotate_times(node: Any) -> Any:
    """A copy in which every known time key has a sibling ``<key>_et``: the same
    instant as an aware America/New_York time, or null when it cannot be read."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            out[k] = annotate_times(v)
            if k in _TIME_KEYS and not isinstance(v, dict | list):
                out[f"{k}_et"] = iso(et_from_value(v))
        return out
    if isinstance(node, list):
        return [annotate_times(v) for v in node]
    return node


def _error_text(exc: BaseException, secrets: Sequence[str]) -> str:
    raw = getattr(exc, "error_msg", None) or str(exc) or type(exc).__name__
    return " ".join(str(scrub(str(raw), secrets)).split())[:_ERROR_TEXT_MAX]


# ----------------------------------------------------------------- one request
def _call_with_deadline(fn: Callable[[], Any], timeout_s: float) -> tuple[str, Any]:
    """Run ``fn`` on a daemon thread and give up after ``timeout_s``: a hard
    timeout the socket's own cannot be trusted to provide on a slow drip."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:
            box["error"] = exc

    worker = threading.Thread(target=target, name="probe-request", daemon=True)
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive():
        return "timeout", None
    if "error" in box:
        return "error", box["error"]
    return "value", box["value"]


def _classify(exc: BaseException) -> tuple[str, int | None]:
    status = getattr(exc, "http_status", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return "http_status", status
    if classify_failure(exc) == "timeout":
        return "timeout", None
    return "outcome_error", None


def fetch(spec: RequestSpec, handle: MarketHandle, *, clock: Callable[[], dt.datetime],
          secrets: Sequence[str], timeout_s: float, budget: RequestBudget) -> dict[str, Any]:
    """Send ``spec`` once and record what came back. Never raises on a failure
    of the request itself."""
    sent = require_aware(clock(), "clock")
    entry: dict[str, Any] = {
        "name": spec.name, "method": spec.method, "path": spec.path,
        "symbols": list(spec.symbols), "category": spec.category,
        "params": params_for(spec), "outcome": None, "http_status": None,
        "error_code": None, "error": None, "sent_at_et": iso(sent.astimezone(ET)),
        "received_at_et": None, "body": None, "summary": {},
    }
    budget.take()
    state, payload = _call_with_deadline(
        lambda: call_sdk(handle.get_client(), spec), timeout_s)
    received = require_aware(clock(), "clock").astimezone(ET)
    entry["received_at_et"] = iso(received)
    body: Any = None
    if state == "timeout":
        entry["outcome"] = "timeout"
        entry["error"] = f"hard timeout after {timeout_s:g} s"
    elif state == "error":
        outcome, status = _classify(payload)
        entry["outcome"] = "error" if outcome == "outcome_error" else outcome
        entry["http_status"] = status
        code = getattr(payload, "error_code", None)
        entry["error_code"] = str(scrub(str(code), secrets)) if code else None
        entry["error"] = _error_text(payload, secrets)
    else:
        status = getattr(payload, "status_code", None)
        status = status if isinstance(status, int) and not isinstance(status, bool) else None
        entry["http_status"] = status
        try:
            body = payload.json() if hasattr(payload, "json") else payload
        except Exception:
            body = None
            entry["outcome"] = "error"
            entry["error"] = "the response body was not readable JSON"
        else:
            entry["outcome"] = ("ok" if status is None or 200 <= status < 300
                                else "http_status")
            if isinstance(body, dict):
                code = body.get("error_code") or body.get("code")
                if code and entry["outcome"] != "ok":
                    entry["error_code"] = str(scrub(str(code), secrets))
    if body is not None:
        entry["body"] = annotate_times(scrub(body, secrets))
    entry["summary"] = summarise(spec, entry)
    return entry


def not_sent(spec: RequestSpec, reason: str) -> dict[str, Any]:
    return {
        "name": spec.name, "method": spec.method, "path": spec.path,
        "symbols": list(spec.symbols), "category": spec.category,
        "params": params_for(spec), "outcome": "not_sent", "http_status": None,
        "error_code": None, "error": reason, "sent_at_et": None, "received_at_et": None,
        "body": None, "summary": {},
    }


def summarise(spec: RequestSpec, entry: Mapping[str, Any]) -> dict[str, Any]:
    """Per symbol: what the body carried, field by field, with absent fields
    as null and the word ``absent``."""
    body = entry.get("body")
    rows = _rows(body)
    out: dict[str, Any] = {}
    sent = et_from_value(entry.get("sent_at_et"))
    for symbol in spec.symbols:
        row = _match(rows, symbol, len(spec.symbols) == 1)
        if spec.kind == "snapshot":
            out[symbol] = {"row": "present" if row is not None else "absent",
                           "field_names": sorted(row) if row else [],
                           "fields": snapshot_fields(row)}
            continue
        bars = _bars_of(row) if row is not None else []
        pre = [b for b in bars if _session(b) == "PRE"]
        today = [b for b in pre if sent is not None and _bar_time(b) is not None
                 and _bar_time(b).date() == sent.date()]
        newest = max((_bar_time(b) for b in today), default=None)
        out[symbol] = {"group": "present" if row is not None else "absent",
                       "rows": len(bars), "pre_rows": len(pre),
                       "pre_rows_today": len(today), "newest_pre_et": iso(newest),
                       "delay_minutes": _field(row, "delay_minutes")}
    return out


# ------------------------------------------------------------------- the verdict
def worst(statuses: Sequence[str]) -> str:
    """FAIL beats NOT MEASURED beats PASS; nothing to judge is NOT MEASURED."""
    if FAIL in statuses:
        return FAIL
    if not statuses or NOT_MEASURED in statuses:
        return NOT_MEASURED
    return PASS


def _why(req: Mapping[str, Any] | None) -> str:
    if not req:
        return "request missing from the record"
    outcome = req.get("outcome")
    bits = [str(outcome)]
    if req.get("http_status"):
        bits.append(f"http {req['http_status']}")
    if req.get("error_code"):
        bits.append(str(req["error_code"]))
    return " ".join(bits)


def _check(status: str, reason: str = "", **extra: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **extra}


def _delay_check(group: Mapping[str, Any]) -> dict[str, Any]:
    field = _field(group, "delay_minutes")
    if field["state"] == "absent":
        return {**field, "status": FAIL, "reason": "the group declares no delay_minutes"}
    d = _decimal(field["value"])
    if d is None:
        return {**field, "status": FAIL, "reason": "delay_minutes is not a number"}
    if d == CRITERIA["delay_minutes"]:
        return {**field, "status": PASS, "reason": ""}
    return {**field, "status": FAIL, "reason": f"delay_minutes is {d}, not 0"}


def _volume_check(bars: list[dict]) -> dict[str, Any]:
    if not bars:
        return _check(NOT_MEASURED, "no rows")
    bad = 0
    for bar in bars:
        d = _decimal(bar.get("volume"))
        if d is None or d < 0:
            bad += 1
    if bad:
        return _check(FAIL, f"{bad} of {len(bars)} rows carry no finite volume", bad=bad)
    return _check(PASS, "", rows=len(bars))


def _pre_check(bars: list[dict], sent: dt.datetime | None) -> dict[str, Any]:
    if sent is None:
        return _check(NOT_MEASURED, "the request time is unreadable")
    if bars and not any(_session(b) for b in bars):
        return _check(NOT_MEASURED, "rows carry no trading_session")
    today = [b for b in bars if _session(b) == "PRE" and _bar_time(b) is not None
             and _bar_time(b).date() == sent.date()]
    if today:
        newest = max(_bar_time(b) for b in today)
        return _check(PASS, "", pre_rows_today=len(today), newest_pre_et=iso(newest))
    return _check(FAIL, "no PRE row stamped on the probe's own date",
                  pre_rows_today=0)


def _eval_bar_symbol(symbol: str, spec: RequestSpec, req: Mapping[str, Any]) -> dict[str, Any]:
    group = _match(_rows(req.get("body")), symbol, len(spec.symbols) == 1)
    if group is None:
        return {"status": FAIL, "reason": "the venue's answer carries no group for this symbol"}
    bars = _bars_of(group)
    delay = _delay_check(group)
    volumes = _volume_check(bars)
    pre = _pre_check(bars, et_from_value(req.get("sent_at_et")))
    return {"status": worst([delay["status"], volumes["status"], pre["status"]]),
            "reason": "", "delay": delay, "volumes": volumes, "pre_rows": pre}


def _eval_bars(reqs: Mapping[str, Any]) -> dict[str, Any]:
    symbols: dict[str, Any] = {}
    for spec in REQUESTS:
        if spec.kind != "bars":
            continue
        req = reqs.get(spec.name)
        for symbol in spec.symbols:
            if not req or req.get("outcome") != "ok":
                symbols[symbol] = {"status": NOT_MEASURED, "reason": _why(req)}
            else:
                symbols[symbol] = _eval_bar_symbol(symbol, spec, req)
    return {"status": worst([s["status"] for s in symbols.values()]), "symbols": symbols}


def _price_check(field: Mapping[str, Any]) -> dict[str, Any]:
    if field["state"] == "absent":
        return _check(FAIL, "absent")
    d = _decimal(field["value"])
    if d is None or d <= 0:
        return _check(FAIL, f"unusable value {field['value']!r}")
    return _check(PASS, "", value=str(d))


def _time_check(field: Mapping[str, Any]) -> dict[str, Any]:
    if field["state"] == "absent":
        return _check(FAIL, "absent")
    got = et_from_value(field["value"])
    if got is None:
        return _check(FAIL, f"not a readable time in seconds or milliseconds: {field['value']!r}")
    return _check(PASS, "", et=iso(got))


def _age_check(label: str, trade: dt.datetime | None, received: dt.datetime | None
               ) -> dict[str, Any]:
    limit = CRITERIA["fresh_s"].get(label)
    if limit is None:
        return _check(NOT_MEASURED, f"no pre-registered age limit for label {label!r}")
    if trade is None:
        return _check(NOT_MEASURED, "no readable trade time")
    if received is None:
        return _check(NOT_MEASURED, "the time the answer was read is unreadable")
    age = (received - trade).total_seconds()
    if age < -CRITERIA["future_skew_allowed_s"]:
        return _check(NOT_MEASURED, f"trade time is {-age:.0f} s in the future "
                      "(clock skew or a wrong unit)", age_s=age, limit_s=limit)
    if age <= limit:
        return _check(PASS, "", age_s=age, limit_s=limit)
    return _check(FAIL, f"last trade {age:.0f} s old, limit {limit} s", age_s=age, limit_s=limit)


def _agreement_check(price: Decimal | None, trade: dt.datetime | None, symbol: str,
                     bars_spec: RequestSpec, bars_req: Mapping[str, Any] | None
                     ) -> dict[str, Any]:
    if price is None or trade is None:
        return _check(NOT_MEASURED, "no usable extend-hour price and trade time")
    if not bars_req or bars_req.get("outcome") != "ok":
        return _check(NOT_MEASURED, f"no bars to compare with ({_why(bars_req)})")
    group = _match(_rows(bars_req.get("body")), symbol, len(bars_spec.symbols) == 1)
    if group is None:
        return _check(NOT_MEASURED, "the bars answer carries no group for this symbol")
    want = _minute(trade)
    for bar in _bars_of(group):
        if _session(bar) == "PRE" and _bar_time(bar) is not None \
                and _minute(_bar_time(bar)) == want:
            close = _decimal(bar.get("close"))
            if close is None:
                return _check(NOT_MEASURED, "the PRE bar of that minute has no readable close")
            diff = abs(price - close)
            ok = diff <= Decimal(CRITERIA["price_tolerance_dollars"])
            return _check(PASS if ok else FAIL,
                          "" if ok else f"differs from the PRE bar close by {diff}",
                          diff=str(diff), bar_close=str(close), bar_minute_et=iso(want))
    return _check(NOT_MEASURED, f"no PRE bar for the minute {iso(want)} of the last trade")


def _eval_snapshot_symbol(label: str, symbol: str, spec: RequestSpec, reqs: Mapping[str, Any]
                          ) -> dict[str, Any]:
    req = reqs.get(spec.name)
    if not req or req.get("outcome") != "ok":
        return {"status": NOT_MEASURED, "reason": _why(req), "checks": {}, "fields": {}}
    row = _match(_rows(req.get("body")), symbol, len(spec.symbols) == 1)
    fields = snapshot_fields(row)
    price_check = _price_check(fields["extend_hour_last_price"])
    time_check = _time_check(fields["extend_hour_last_trade_time"])
    trade = et_from_value(fields["extend_hour_last_trade_time"]["value"])
    price = _decimal(fields["extend_hour_last_price"]["value"])
    bars_spec = _SPEC[_BARS_FOR[spec.name]]
    checks = {
        "extend_hour_last_price": price_check,
        "extend_hour_last_trade_time": time_check,
        "pre_close": _price_check(fields["pre_close"]),
        "age": _age_check(label, trade, et_from_value(req.get("received_at_et"))),
        "agreement": _agreement_check(
            price if price_check["status"] == PASS else None, trade, symbol, bars_spec,
            reqs.get(bars_spec.name)),
    }
    return {"status": worst([c["status"] for c in checks.values()]), "reason": "",
            "checks": checks, "fields": fields}


def _eval_snapshot(label: str, reqs: Mapping[str, Any]) -> dict[str, Any]:
    symbols: dict[str, Any] = {}
    for spec in REQUESTS:
        if spec.kind == "snapshot":
            for symbol in spec.symbols:
                symbols[symbol] = _eval_snapshot_symbol(label, symbol, spec, reqs)
    return {"status": worst([s["status"] for s in symbols.values()]), "symbols": symbols}


_NOT_SUBSCRIBED = "MARKET_DATA_NOT_SUBSCRIBED"


def _etf_part(req: Mapping[str, Any] | None) -> dict[str, Any]:
    if not req:
        return _check(NOT_MEASURED, "request missing from the record")
    text = " ".join([str(req.get("error_code") or ""), str(req.get("error") or ""),
                     json.dumps(req.get("body"), default=str)])
    if req.get("http_status") == 403 or _NOT_SUBSCRIBED in text:
        return _check(FAIL, "HTTP 403 or MARKET_DATA_NOT_SUBSCRIBED", http_status=req.get("http_status"))
    if req.get("outcome") == "ok":
        return _check(PASS, "")
    return _check(NOT_MEASURED, f"the request did not complete ({_why(req)})")


def _eval_etf(reqs: Mapping[str, Any]) -> dict[str, Any]:
    parts = {name: _etf_part(reqs.get(name)) for name in ("bars_etf", "snap_etf")}
    return {"status": worst([p["status"] for p in parts.values()]), "requests": parts}


def evaluate(record: Mapping[str, Any]) -> dict[str, Any]:
    """The verdict, as a function of the recorded body alone."""
    label = str(record.get("label", ""))
    reqs = record.get("requests") or {}
    a = _eval_bars(reqs)
    b = _eval_snapshot(label, reqs)
    c = _eval_etf(reqs)
    tsla = b["symbols"].get("TSLA", {"status": NOT_MEASURED})
    return {
        "criteria_version": CRITERIA_VERSION,
        "a_bars": a, "b_snapshot": b, "c_etf": c,
        "b_snapshot_tsla": {"status": tsla["status"], "symbol": "TSLA"},
        "judged": all(x["status"] != NOT_MEASURED for x in (a, b, c)),
    }


# ----------------------------------------------------------------------- output
def render(record: Mapping[str, Any], verdict: Mapping[str, Any], *, written: str,
           host: str) -> str:
    lines: list[str] = []
    add = lines.append
    add(f"Webull pre-market probe  label {record['label']}  "
        f"{record['started_at_et']}  host {host}")
    add(f"criteria {verdict['criteria_version']} (pre-registered, see the module docstring)")
    if "sandbox" in host.lower():
        add("! host is the sandbox (15-minute delayed data): delay_minutes will not be 0 and "
            "this is not the production pre-market. Set WEBULL_DATA_ENDPOINT to measure it.")
    add("requests: " + "  ".join(
        f"{n} {_why(r)}" for n, r in record["requests"].items()))
    notes: list[str] = []

    def symbol_line(block: Mapping[str, Any]) -> str:
        return "      " + "  ".join(f"{s} {d['status']}" for s, d in block["symbols"].items())

    a, b, c = verdict["a_bars"], verdict["b_snapshot"], verdict["c_etf"]
    add(f"a  bars: PRE rows today, delay_minutes 0, finite volumes ....... {a['status']}")
    add(symbol_line(a))
    for sym, d in a["symbols"].items():
        for key in ("delay", "volumes", "pre_rows"):
            part = d.get(key)
            if part and part["status"] != PASS:
                notes.append(f"      {sym} {key} {part['status']}: {part['reason']}")
        if d["status"] != PASS and d.get("reason"):
            notes.append(f"      {sym} {d['status']}: {d['reason']}")
    add(f"b  snapshot: extend-hour price, fresh trade, pre_close, bar match ... {b['status']}")
    add(symbol_line(b))
    add(f"      TSLA only (what the predictor needs) ......................... "
        f"{verdict['b_snapshot_tsla']['status']}")
    for sym, d in b["symbols"].items():
        if d.get("reason") and d["status"] != PASS:
            notes.append(f"      {sym} {d['status']}: {d['reason']}")
        for name, part in d.get("checks", {}).items():
            if part["status"] != PASS:
                notes.append(f"      {sym} {name} {part['status']}: {part['reason']}")
    add(f"c  ETF entitlement: no 403, no {_NOT_SUBSCRIBED} ... {c['status']}")
    for name, part in c["requests"].items():
        if part["status"] != PASS:
            notes.append(f"      {name} {part['status']}: {part['reason']}")
    lines.extend(notes[:14])
    if len(notes) > 14:
        add(f"      ... {len(notes) - 14} more in the file")
    add(("judged: yes" if verdict["judged"] else "judged: NO, at least one criterion "
         "could not be measured") + f"   file: {written}")
    return "\n".join(lines)


def _stamp(now: dt.datetime) -> str:
    return now.astimezone(ET).strftime("%Y%m%dT%H%M%S")


def write_record(path: Path, record: Mapping[str, Any], now: dt.datetime) -> str:
    """Add ``record`` to the JSON list at ``path``, or replace the record with
    the same label in place. Atomic: a temporary file in the same directory, then
    a rename. An unreadable existing file is moved aside, never overwritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text())
            valid = isinstance(loaded, list) and all(isinstance(x, dict) for x in loaded)
        except (OSError, ValueError):
            loaded, valid = None, False
        if valid:
            existing = loaded
        else:
            os.replace(path, path.with_name(f"{path.name}.corrupt-{_stamp(now)}"))
    action = "added"
    for i, old in enumerate(existing):
        if old.get("label") == record["label"]:
            existing[i] = dict(record)
            action = "replaced"
            break
    else:
        existing.append(dict(record))
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(existing, fh, indent=1, ensure_ascii=False, default=str)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return action


# ------------------------------------------------------------------ environment
def _read_env_file(path: Path) -> dict[str, str]:
    """The same parse as the bot's own ``.env`` loader: comments skipped, split
    on the first "=", surrounding quotes stripped."""
    out: dict[str, str] = {}
    try:
        text = path.read_text()
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def data_environment(environ: Mapping[str, str], env_file: Path) -> dict[str, str]:
    """Only the four data-key names, nothing else: the process environment wins
    over the file (as the bot's loader does), and a trading credential in the
    same file never enters the probe."""
    from_file = _read_env_file(env_file)
    out: dict[str, str] = {}
    for name in DATA_ENV_NAMES:
        value = environ[name] if name in environ else from_file.get(name, "")
        if str(value).strip():
            out[name] = str(value)
    return out


def connect(env: Mapping[str, str]) -> MarketHandle | None:
    """The bot's own reader, built from the data key alone. ``from_env`` is
    handed a copy that is marked armed: arming is a host action for the bot,
    and this hand-run script is the operator's own act."""
    reader = WebullQuotes.from_env({**env, ARM_KEY: "1"})
    if reader is None:
        return None
    # A one-off probe may wait longer than the trading loop does.
    reader._connect_timeout_s = SDK_CONNECT_TIMEOUT_S
    reader._read_timeout_s = SDK_READ_TIMEOUT_S
    return MarketHandle(get_client=reader._market_client, host=str(reader._endpoint))


# --------------------------------------------------------------------------- main
class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise _UsageError(message)


def _parser() -> argparse.ArgumentParser:
    p = _Parser(description="Read-only probe of the Webull DATA key for pre-market "
                            "prices. Four requests per invocation.", add_help=True)
    p.add_argument("--label", required=True, help="the probe moment, e.g. 0405 (free text)")
    p.add_argument("--out", default=str(DEFAULT_OUT), help="the JSON file to add the record to")
    p.add_argument("--env-file", default=str(DEFAULT_ENV_FILE),
                   help="a .env file read for the four WEBULL_DATA_* names only")
    p.add_argument("--request-timeout", type=float, default=HARD_TIMEOUT_S,
                   help="hard timeout per request, in seconds")
    p.add_argument("--dry-run", action="store_true",
                   help="print the four planned requests and send nothing")
    return p


def _plan(stdout: TextIO, label: str, now: dt.datetime) -> None:
    print(f"dry run, label {label}: nothing is sent, no file is written, "
          "no credential is read.", file=stdout)
    for i, spec in enumerate(REQUESTS, 1):
        params = " ".join(f"{k}={v}" for k, v in params_for(spec).items())
        print(f"planned request {i}/{len(REQUESTS)}: {spec.method} {spec.path} "
              f"symbols={','.join(spec.symbols)} category={spec.category} {params}",
              file=stdout)
    if in_blackout(now):
        print("note: it is inside 09:28-10:00 ET on a weekday, so a real run "
              "would be refused now.", file=stdout)


def _run(args: argparse.Namespace, *, environ: Mapping[str, str],
         clock: Callable[[], dt.datetime], sleeper: Callable[[float], None],
         market_factory: Callable[[Mapping[str, str]], MarketHandle | None],
         stdout: TextIO, stderr: TextIO) -> int:
    label = str(args.label).strip()
    if not label or len(label) > 40 or not label.isprintable():
        print("--label must be 1 to 40 printable characters", file=stderr)
        return EXIT_REFUSED
    try:
        now = require_aware(clock(), "the clock")
    except ValueError as exc:
        print(f"refused: {exc}. Nothing was sent.", file=stderr)
        return EXIT_REFUSED
    if args.dry_run:
        _plan(stdout, label, now)
        return EXIT_JUDGED
    if in_blackout(now):
        print("refused: it is inside the 09:28:00-10:00:00 ET weekday blackout "
              "(the probe shares the live key's quota with the bot's opening "
              "minutes). Nothing was sent.", file=stderr)
        return EXIT_REFUSED
    env = data_environment(environ, Path(args.env_file))
    handle = market_factory(env)
    if handle is None:
        print("refused: no usable Webull DATA credentials. Set WEBULL_DATA_APP_KEY and "
              "WEBULL_DATA_APP_SECRET (and, for production, a hostname-only "
              "WEBULL_DATA_ENDPOINT) in the environment. Nothing was sent.", file=stderr)
        return EXIT_REFUSED
    secrets = [env.get("WEBULL_DATA_APP_KEY", ""), env.get("WEBULL_DATA_APP_SECRET", "")]

    budget = RequestBudget(MAX_REQUESTS)
    started = require_aware(clock(), "the clock").astimezone(ET)
    results: dict[str, Any] = {}
    stopped_for_blackout = False
    for i, spec in enumerate(REQUESTS):
        if i:
            sleeper(PAUSE_S)
        if stopped_for_blackout or in_blackout(clock()):
            stopped_for_blackout = True
            results[spec.name] = not_sent(spec, "the 09:28-10:00 ET blackout began")
            continue
        results[spec.name] = fetch(spec, handle, clock=clock, secrets=secrets,
                                   timeout_s=float(args.request_timeout), budget=budget)
    finished = require_aware(clock(), "the clock").astimezone(ET)
    record: dict[str, Any] = {
        "label": label, "criteria_version": CRITERIA_VERSION,
        "timezone": "America/New_York", "started_at_et": iso(started),
        "finished_at_et": iso(finished), "endpoint_host": handle.host,
        "requests": results,
    }
    verdict = evaluate(record)
    record["verdict"] = verdict
    out_path = Path(args.out)
    write_error = None
    try:
        written = f"{write_record(out_path, record, finished)} {out_path}"
    except Exception as exc:
        write_error = f"could not write {out_path}: {type(exc).__name__}: {exc}"
        written = "NOT WRITTEN"
    print(render(record, verdict, written=written, host=handle.host), file=stdout)
    if stopped_for_blackout:
        print("stopped: the 09:28-10:00 ET blackout began part-way; the remaining "
              "requests were not sent.", file=stderr)
    if write_error:
        print(write_error, file=stderr)
        return EXIT_WRITE_FAILED
    if stopped_for_blackout:
        return EXIT_UNJUDGED
    return EXIT_JUDGED if verdict["judged"] else EXIT_UNJUDGED


def main(argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None,
         clock: Callable[[], dt.datetime] | None = None,
         sleeper: Callable[[float], None] | None = None,
         market_factory: Callable[[Mapping[str, str]], MarketHandle | None] | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    try:
        args = _parser().parse_args(argv)
    except _UsageError as exc:
        print(f"usage error: {exc}", file=stderr)
        return EXIT_REFUSED
    except SystemExit as exc:                    # --help
        return int(exc.code or 0)
    try:
        return _run(
            args, environ=os.environ if environ is None else environ,
            clock=clock or (lambda: dt.datetime.now(ET)),
            sleeper=sleeper or time.sleep,
            market_factory=market_factory or connect, stdout=stdout, stderr=stderr)
    except Exception as exc:
        env = data_environment(os.environ if environ is None else environ, Path(args.env_file))
        text = scrub(f"{type(exc).__name__}: {exc}",
                     [env.get("WEBULL_DATA_APP_KEY", ""), env.get("WEBULL_DATA_APP_SECRET", "")])
        print(f"probe aborted: {text}", file=stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
