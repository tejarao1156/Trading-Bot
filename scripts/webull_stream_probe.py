#!/usr/bin/env python
"""Read-only probe of Webull's PUSH market-data stream, run by the operator.

    env -u WEBULL_API_DEBUG ./.venv/bin/python scripts/webull_stream_probe.py --dry-run \\
        --option <a live contract>
    env -u WEBULL_API_DEBUG ./.venv/bin/python scripts/webull_stream_probe.py \\
        --option <a live contract> --seconds 60 --out logs/webull-stream-probe.json

(``<a live contract>`` is compact OCC form, for example ``TSLA261120C00400000``:
pick one near the money with at least a week to expiry. It has NEVER run against
a venue; the first run is the first measurement.)

**The question it answers, and nothing else.** The bot polls the venue's REST
snapshot every few seconds, which is the most the account's request budget can
fund. A push feed would be sub-second. Whether this account's DATA key is
*entitled* to push quotes for US_STOCK and for US_OPTION, on whichever host the
key belongs to, cannot be read from any document: it is answered only by
connecting, subscribing and listening. This script does that once, for one
stock symbol and (if given) one option contract, and prints one JSON object.

**What it does.**

1. Reads the DATA credentials and host the way the bot's quotes reader does: the
   bot's own ``.env`` loader (``tbot.storage.postgres.load_dotenv``), then
   ``WebullQuotes.from_env``, so the same four variable NAMES
   (``WEBULL_DATA_APP_KEY``, ``WEBULL_DATA_APP_SECRET``,
   ``WEBULL_DATA_ENDPOINT``, ``WEBULL_DATA_REGION``) and the same hostname
   check apply. The loader adds every name in the file to the process
   environment, so the names it added beyond those four are removed again
   before anything else runs. This script never opens the file itself.
2. Connects the SDK's ``DataStreamingClient`` (MQTT) with a hard deadline,
   subscribes TSLA (US_STOCK) and the optional contract (US_OPTION) for QUOTE
   and SNAPSHOT, and listens for ``--seconds`` (default 60, at most 300).
3. In a ``finally`` block: unsubscribes everything this session subscribed,
   disconnects, and waits for the stream thread to stop.
4. Prints ONE JSON summary to stdout. Everything human-readable goes to stderr.

**What it never does.** Places no order and imports no order client: the file's
own imports name nothing of the order side, no module it can reach imports the
SDK's trade package, and none defines a concrete broker. Exactly what is
reachable: at run time the real path imports ``tbot.storage.postgres`` (the
bot's own ``.env`` loader), ``tbot.storage.db`` and ``tbot.config`` at module
level, and nothing else of the bot's; the bot's broker, risk and engine modules
sit behind function-level imports that the loader never runs. The static test (``tests/test_webull_stream_probe.py``) counts
function-level imports as well, so it over-approximates, and pins that even so no
concrete broker, registry or app module is reachable. Writes nothing but stdout
and the optional ``--out`` file (mode 0600). Is imported by nothing under
``src/``. Prints no key, secret, token or any part of one: only the NAMES of the
variables that were present or missing. Builds no header, no user agent and no
URL of its own: the SDK's own request headers go out, which carry the app key
and a signature and are never logged here. The SDK's HTTP debug switch
(``WEBULL_API_DEBUG``) would print those headers and the token response past
every scrub, so the script removes it from its own environment first and
silences every logger the SDK owns.

**MARKET HOURS.** It refuses to run while the regular session is open, or while
the run's worst-case window would touch it, unless ``--allow-market-hours`` is
given. The bot is trading then, it shares this key's request quota, and a second
streaming session on the same key could displace another consumer. Pass the flag
only knowing that.

**One side effect that is not this script's, and it is the one that can reach
the live bot.** Before the stream is dialled the SDK asks the venue for its token
configuration and, when token checking is on, ALWAYS creates a token: it reads
``conf/token.txt`` under the working directory, sends the token in it when the
file exists, and writes the answer back there, even when the answer is PENDING a
two-factor approval. That is the file the bot's quotes reader uses, so a run
from the bot's own directory behaves like a bot restart and can leave a PENDING
token the bot's next start will send. ``--token-dir DIR`` points the SDK at
another directory (for the run against the host the bot does NOT use). Logging
is switched off (``logger_enable=False``): the SDK's own thread helper would
attach a stdout handler and a ``webull_data_streaming_sdk.log`` file.

``--no-tls`` puts the app key (the MQTT username) on the wire in clear, so it is
refused unless ``--allow-cleartext`` is also given.

**Pre-registered criteria, version stream-probe-criteria/1.** The verdict is a
function of what was measured and nothing else (``judge``):

* ``AUTH_FAILED``: the stream refused the connection with code 3, 103 or 104, or
  the HTTP subscribe call answered 401 with the plain ``UNAUTHORIZED`` code
  ("invalid credentials or wrong environment").
* ``CONNECTED_BUT_NOT_ENTITLED``: connected, and for at least one leg the
  subscribe call was refused with a permission or entitlement answer (HTTP 403,
  or a code naming the stream data, a subscription or a permission), or it was
  accepted and nothing (fewer than 3 data messages) arrived while the regular
  session was open, or the messages that arrived were delayed (median
  exchange-stamp lag of 60 s or more, judged only while the market was open).
* ``CONNECTED_NO_DATA_MARKET_CLOSED``: connected, accepted, fewer than 3 data
  messages, and the regular session was closed for the whole run. Not a failure
  and not a finding about entitlement.
* ``ENTITLED_AND_STREAMING``: every requested leg was accepted and delivered at
  least 3 data messages, not delayed. **After the close the delay test is not
  run** (a stamp is the last print, hours old by nature), so a 15-minute-delayed
  stream carries this same verdict then. The output says so in fields of its own:
  ``lag_judged`` (false), each leg's ``lag_note``, and a ``verdict_note``; read
  ``legs.*.lag_ms.median`` yourself (seconds is real time, minutes is delayed).
* ``ERROR``: anything else, with the cause: a connect that timed out, a DNS or
  TLS failure, ``connection limit exceeded`` (the session limit), a refusal that
  is not an auth or entitlement answer, messages that could not be attributed to
  a subscribed symbol, a preemption notice, or an interruption.

With a stock leg and an option leg the overall verdict is the WEAKEST leg
(order: AUTH_FAILED, ERROR, CONNECTED_BUT_NOT_ENTITLED,
CONNECTED_NO_DATA_MARKET_CLOSED, ENTITLED_AND_STREAMING); each leg's own verdict
is in ``legs``. Without ``--option`` the option leg is not tested and the
summary says so: that is not enough to build on.

**Exit code.** 0 a verdict was reached (the first four above); 1 ``ERROR``;
2 refused or could not start, nothing was sent (market hours, no credentials,
bad usage); 3 the verdict was reached but ``--out`` could not be written.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import itertools
import json
import logging
import math
import os
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from tbot.data.webull_quotes import (  # noqa: E402
    ARM_KEY,
    DEFAULT_DATA_ENDPOINT,
    WebullQuotes,
    endpoint_problem,
)
from tbot.market_calendar import ET, session_for  # noqa: E402

PROBE_VERSION = "webull-stream-probe/1"
CRITERIA_VERSION = "stream-probe-criteria/1"

# -------------------------------------------------------------------- verdicts
ENTITLED = "ENTITLED_AND_STREAMING"
NOT_ENTITLED = "CONNECTED_BUT_NOT_ENTITLED"
NO_DATA_CLOSED = "CONNECTED_NO_DATA_MARKET_CLOSED"
AUTH_FAILED = "AUTH_FAILED"
ERROR = "ERROR"
VERDICTS = (ENTITLED, NOT_ENTITLED, NO_DATA_CLOSED, AUTH_FAILED, ERROR)

_WEAKEST_FIRST = (AUTH_FAILED, ERROR, NOT_ENTITLED, NO_DATA_CLOSED, ENTITLED)

EXIT_JUDGED, EXIT_ERROR, EXIT_REFUSED, EXIT_WRITE_FAILED = 0, 1, 2, 3

# ------------------------------------------------------------- what is asked
DATA_ENV_NAMES = ("WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
                  "WEBULL_DATA_ENDPOINT", "WEBULL_DATA_REGION")
REQUIRED_ENV_NAMES = ("WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET")
DEFAULT_ENV_FILE = ROOT / ".env"

STOCK_CATEGORY = "US_STOCK"
OPTION_CATEGORY = "US_OPTION"
SUB_TYPES = ("QUOTE", "SNAPSHOT")
DEFAULT_SYMBOL = "TSLA"

DATA_TOPICS = ("quote", "snapshot", "tick")
NOTICE_TOPIC = "notice"
NOTICE_STATUS, NOTICE_PREEMPTED = "1001", "1002"

# ------------------------------------------------------------ pre-registered
DEFAULT_LISTEN_S = 60.0
MAX_LISTEN_S = 300.0
DEFAULT_CONNECT_TIMEOUT_S = 30.0
SUBSCRIBE_TIMEOUT_S = 40.0
HTTP_CONNECT_TIMEOUT_S = 5.0
HTTP_READ_TIMEOUT_S = 10.0
TEARDOWN_JOIN_S = 5.0
STREAMING_MIN_MESSAGES = 3
DELAYED_LAG_S = 60.0
MAX_STORED_MESSAGES = 200_000
_MIN_SECRET_LEN = 6
_TEXT_MAX = 200

CRITERIA: dict[str, Any] = {
    "version": CRITERIA_VERSION,
    "streaming_min_messages": STREAMING_MIN_MESSAGES,
    "delayed_median_lag_s": DELAYED_LAG_S,
    "lag_judged_only_while_market_open": True,
    "overall_verdict": "the weakest leg",
    "percentiles": "nearest rank",
}

_CREDENTIAL_KEY = re.compile(
    r"secret|token|password|passwd|authoriz|signature|app[-_]?key|api[-_]?key|"
    r"access[-_]?key|bearer", re.IGNORECASE)
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")
_TOKEN_TEXT = re.compile(r"(?i)\b((?:access[_-]?)?token)\s*[:=]\s*\S+")
_MASKED = re.compile(r"[A-Za-z0-9_.\-]{4,}\*{4,}[A-Za-z0-9_.\-]{4,}")

_STOCK_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
_OCC_SYMBOL = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")
_OCC_LOOSE = re.compile(r"^[A-Z]{1,6}\s*\d{6}[CP]\d{8}$")

_S_MIN, _S_MAX = 946_684_800.0, 4_102_444_800.0           # 2000 to 2100, seconds
_MS_MIN, _MS_MAX = _S_MIN * 1000.0, _S_MAX * 1000.0

# The SDK's own token step, which runs before the stream is dialled, raises with
# a message that carries the first and last six characters of the access token
# ("token:abcdef******uvwxyz"). Those codes are described here in plain words and
# the SDK's text is never printed for them.
TOKEN_STEP_MEANINGS: dict[str, str] = {
    "ERROR_CHECK_TOKEN_ENABLE": "the venue refused the token configuration request",
    "ERROR_CREATE_TOKEN": "the venue refused to create an access token",
    "ERROR_CHECK_TOKEN": ("the access token check failed (invalid or expired, or the "
                          "venue refused the check)"),
    "ERROR_INIT_TOKEN": ("the access token is not verified: a two-factor approval is "
                         "probably pending in the Webull app"),
    "ERROR_LOAD_TOKEN": "the token file could not be read",
    "ERROR_SAVE_TOKEN": "the token file could not be written",
    "ERROR_STORAGE_TOKEN": "the token directory could not be created",
}
_TOKEN_AUTH_CODES = frozenset({"ERROR_CHECK_TOKEN_ENABLE", "ERROR_CREATE_TOKEN",
                               "ERROR_CHECK_TOKEN", "ERROR_INIT_TOKEN"})

# What the stream's CONNACK codes mean, in plain words. The codes are the SDK's
# own (`webull.data.common.connect_ack.ConnectAck`); a test fails if the SDK
# defines one this table lacks.
CONNECT_MEANINGS: dict[int, str] = {
    0: "connection successful",
    1: "protocol not supported by the stream",
    2: "the session id was blank (a defect in this probe)",
    3: "the app key was blank",
    100: "unknown error from the stream",
    101: "internal error at the venue",
    102: "connection already authenticated",
    103: "connection authentication failed (the venue refused the key)",
    104: ("invalid app key (the stream does not recognise this key on this host; "
          "a sandbox key is refused by the production stream and the reverse)"),
    105: ("connection limit exceeded (the venue allows no more concurrent sessions "
          "on this key)"),
}
AUTH_CONNECT_CODES = frozenset({3, 103, 104})
SESSION_LIMIT_CODE = 105

_ENTITLEMENT_MARKERS = ("STREAM_DATA", "NOT_SUBSCRIBED", "PERMISSION", "ENTITLE")
_LIMIT_MARKERS = ("LIMIT", "TOO_MANY", "EXCEED")


# ------------------------------------------------------------------- scrubbing
def scrub_text(text: object, secrets: Sequence[str], *, limit: int = _TEXT_MAX) -> str:
    """``text`` with every known secret and any bearer token removed, collapsed
    to one line and cut to ``limit`` characters."""
    # Cut BEFORE the patterns run: a venue-controlled string is not bounded, and
    # the masked-token pattern is quadratic on a long unbroken alphanumeric run.
    out = " ".join(str(text)[: limit * 8 + 256].split())
    for secret in secrets:
        if secret and len(secret) >= _MIN_SECRET_LEN:
            out = out.replace(secret, "<redacted>")
    return _strip_token_shapes(out)[:limit]


def _strip_token_shapes(text: str) -> str:
    """Bearer tokens, ``token: ...`` fields and the SDK's masked form (six
    characters, six asterisks, six characters), which still shows a prefix and a
    suffix of the token."""
    text = _BEARER.sub("Bearer <redacted>", text)
    text = _TOKEN_TEXT.sub(r"\1:<redacted>", text)
    return _MASKED.sub("<redacted>", text)


def scrub_tree(node: Any, secrets: Sequence[str]) -> Any:
    """A copy of ``node`` with the value of every credential-shaped key replaced,
    every known secret removed wherever it appears in a string, and non-finite
    floats turned into strings so the output stays valid JSON."""
    known = [s for s in secrets if s and len(s) >= _MIN_SECRET_LEN]

    def clean(text: str) -> str:
        for secret in known:
            text = text.replace(secret, "<redacted>")
        return _strip_token_shapes(text)

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            out: dict[str, Any] = {}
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
        return value

    return walk(node)


# ----------------------------------------------------------------------- clock
def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError(f"{what} is a naive datetime; refusing to guess a zone")
    return ts


def _iso(ts: dt.datetime) -> str:
    return _require_aware(ts, "a timestamp").astimezone(ET).isoformat(timespec="milliseconds")


def _iso_ms(epoch_ms: float | int | None) -> str | None:
    if epoch_ms is None:
        return None
    return _iso(dt.datetime.fromtimestamp(float(epoch_ms) / 1000.0, dt.UTC))


def market_open_at(ts: dt.datetime) -> bool:
    """Whether the exchange calendar has the regular session open at ``ts``."""
    local = _require_aware(ts, "the clock").astimezone(ET)
    session = session_for(local.date())
    return session is not None and session.contains(local)


def window_touches_session(start: dt.datetime, end: dt.datetime) -> bool:
    """Whether ``[start, end)`` overlaps a regular session, from the calendar."""
    start = _require_aware(start, "the window start").astimezone(ET)
    end = _require_aware(end, "the window end").astimezone(ET)
    for day in {start.date(), end.date()}:
        session = session_for(day)
        if session is not None and session.open < end and start < session.close:
            return True
    return False


# ------------------------------------------------------- reading what arrived
def _epoch_ms(raw: object) -> int | None:
    """An exchange stamp as epoch milliseconds, or ``None`` when it is not one.

    Both milliseconds and seconds are read (the venue's unit is not guaranteed);
    a number that falls in neither plausible window is not a time, and no unit
    is guessed for it. Zero and blank are absent, never an instant."""
    if raw is None or isinstance(raw, bool) or raw == "":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value == 0:
        return None
    if _MS_MIN <= value <= _MS_MAX:
        return int(value)
    if _S_MIN <= value <= _S_MAX:
        return int(value * 1000)
    return None


def _positive_price(raw: object) -> Decimal | None:
    """A price greater than zero, or ``None``. Unknown is not zero, and a zero
    on a quote side is a missing side, not a price."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value


def _has_size(raw: object) -> bool:
    if raw is None or raw == "" or isinstance(raw, bool):
        return False
    try:
        return float(raw) > 0
    except (TypeError, ValueError):
        return False


@dataclasses.dataclass(frozen=True)
class _Fields:
    symbol: str | None
    exch_ms: int | None
    bid: Decimal | None = None
    ask: Decimal | None = None
    bid_size: bool = False
    ask_size: bool = False
    nonpositive: int = 0


def _extract(topic: str, payload: object) -> _Fields:
    """The few fields the probe measures, read defensively from a decoded
    payload. Never raises: an unreadable payload is a message with no fields."""
    basic = getattr(payload, "basic", None)
    symbol = getattr(basic, "symbol", None)
    symbol = str(symbol) if symbol else None
    exch_ms = _epoch_ms(getattr(basic, "timestamp", None))
    if topic != "quote":
        return _Fields(symbol, exch_ms)
    bids = list(getattr(payload, "bids", None) or [])
    asks = list(getattr(payload, "asks", None) or [])
    bid_raw = getattr(bids[0], "price", None) if bids else None
    ask_raw = getattr(asks[0], "price", None) if asks else None
    bid, ask = _positive_price(bid_raw), _positive_price(ask_raw)
    nonpositive = int(bid_raw not in (None, "") and bid is None) \
        + int(ask_raw not in (None, "") and ask is None)
    return _Fields(
        symbol, exch_ms, bid, ask,
        bid_size=bool(bids) and _has_size(getattr(bids[0], "size", None)),
        ask_size=bool(asks) and _has_size(getattr(asks[0], "size", None)),
        nonpositive=nonpositive)


def _normalise_symbol(symbol: str) -> str:
    return "".join(str(symbol).split()).upper()


def _stats(values: Sequence[float]) -> dict[str, Any]:
    """n, median, nearest-rank p90, min and max; ``None`` for each when empty."""
    if not values:
        return {"n": 0, "median": None, "p90": None, "min": None, "max": None}
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    p90 = ordered[min(n - 1, math.ceil(0.9 * n) - 1)]
    return {"n": n, "median": round(median, 3), "p90": round(p90, 3),
            "min": round(ordered[0], 3), "max": round(ordered[-1], 3)}


def _gaps_ms(times: Sequence[float]) -> list[float]:
    """Milliseconds between consecutive arrival times (monotonic seconds)."""
    return [(b - a) * 1000.0 for a, b in itertools.pairwise(times)]


class _Leg:
    """Everything measured for one subscribed symbol."""

    def __init__(self, category: str, symbol: str) -> None:
        self.category = category
        self.symbol = symbol
        self.by_type: dict[str, int] = {}
        self.data_messages = 0
        self.stored = 0
        self.truncated = False
        self.arrivals: list[float] = []
        self.arrivals_by_type: dict[str, list[float]] = {}
        self.lags_ms: list[float] = []
        self.no_exchange_stamp = 0
        self.first_wall_ms: float | None = None
        self.last_wall_ms: float | None = None
        self.first_exch_ms: int | None = None
        self.last_exch_ms: int | None = None
        self.bids: set[Decimal] = set()
        self.asks: set[Decimal] = set()
        self.pairs: set[tuple[Decimal, Decimal]] = set()
        self.top_changes = 0
        self._last_pair: tuple[Decimal, Decimal] | None = None
        self.quotes = 0
        self.quotes_with_bid = 0
        self.quotes_with_ask = 0
        self.quotes_with_both = 0
        self.bid_sizes_present = 0
        self.ask_sizes_present = 0
        self.nonpositive_prices = 0

    def add(self, topic: str, mono: float, wall_ms: float, f: _Fields,
            max_stored: int) -> None:
        self.by_type[topic] = self.by_type.get(topic, 0) + 1
        self.data_messages += 1
        if self.first_wall_ms is None:
            self.first_wall_ms = wall_ms
            self.first_exch_ms = f.exch_ms
        self.last_wall_ms = wall_ms
        if f.exch_ms is not None:
            self.last_exch_ms = f.exch_ms
        if self.stored < max_stored:
            self.stored += 1
            self.arrivals.append(mono)
            self.arrivals_by_type.setdefault(topic, []).append(mono)
            if f.exch_ms is None:
                self.no_exchange_stamp += 1
            else:
                self.lags_ms.append(wall_ms - f.exch_ms)
        else:
            self.truncated = True
        if topic != "quote":
            return
        self.quotes += 1
        self.nonpositive_prices += f.nonpositive
        if f.bid is not None:
            self.bids.add(f.bid)
            self.quotes_with_bid += 1
        if f.ask is not None:
            self.asks.add(f.ask)
            self.quotes_with_ask += 1
        self.bid_sizes_present += f.bid_size
        self.ask_sizes_present += f.ask_size
        if f.bid is not None and f.ask is not None:
            self.quotes_with_both += 1
            pair = (f.bid, f.ask)
            self.pairs.add(pair)
            if self._last_pair is not None and pair != self._last_pair:
                self.top_changes += 1
            self._last_pair = pair

    def summary(self, listen_s: float) -> dict[str, Any]:
        gaps = _gaps_ms(self.arrivals)
        span_s = None
        if self.first_wall_ms is not None and self.last_wall_ms is not None:
            span_s = (self.last_wall_ms - self.first_wall_ms) / 1000.0
        rate_window = round(self.data_messages / listen_s, 3) if listen_s > 0 else None
        rate_span = (round((self.data_messages - 1) / span_s, 3)
                     if span_s and span_s > 0 and self.data_messages > 1 else None)
        quote_gaps = _gaps_ms(self.arrivals_by_type.get("quote", []))
        return {
            "symbol": self.symbol,
            "data_messages": self.data_messages,
            "messages_by_type": dict(sorted(self.by_type.items())),
            "first_message_at_et": _iso_ms(self.first_wall_ms),
            "last_message_at_et": _iso_ms(self.last_wall_ms),
            "first_exchange_stamp_et": _iso_ms(self.first_exch_ms),
            "last_exchange_stamp_et": _iso_ms(self.last_exch_ms),
            "gap_ms": _stats(gaps),
            "quote_gap_ms": _stats(quote_gaps),
            "messages_per_second": {"over_listen_window": rate_window,
                                    "first_to_last": rate_span},
            "lag_ms": {**_stats(self.lags_ms),
                       "negative": sum(1 for v in self.lags_ms if v < 0),
                       "without_exchange_stamp": self.no_exchange_stamp,
                       "meaning": "receive wall clock minus the payload's own "
                                  "timestamp; local clock skew is not measured"},
            "bid_ask": {
                "quotes": self.quotes,
                "quotes_with_bid": self.quotes_with_bid,
                "quotes_with_ask": self.quotes_with_ask,
                "quotes_with_both": self.quotes_with_both,
                "distinct_bids": len(self.bids),
                "distinct_asks": len(self.asks),
                "distinct_bid_ask_pairs": len(self.pairs),
                "top_of_book_changes": self.top_changes,
                "bid_size_present": self.bid_sizes_present,
                "ask_size_present": self.ask_sizes_present,
                "non_positive_prices": self.nonpositive_prices,
            },
            "truncated": self.truncated,
        }


class Collector:
    """Thread-safe record of what the stream delivered. ``record`` is called from
    the stream's network thread and must never raise."""

    def __init__(self, legs: Mapping[str, str], *, max_stored: int = MAX_STORED_MESSAGES) -> None:
        self._lock = threading.Lock()
        self._legs = {category: _Leg(category, symbol) for category, symbol in legs.items()}
        self._max_stored = max_stored
        self._frozen = False
        self.total = 0
        self.by_topic: dict[str, int] = {}
        self.unmatched = 0
        self.unmatched_symbols: list[str] = []
        self.notice_counts: dict[str, int] = {}
        self.notice_samples: list[dict[str, Any]] = []
        self.status: dict[str, float] | None = None
        self.preempted = False
        self.decode_errors: dict[str, int] = {}
        self.decode_error_types: dict[str, int] = {}
        self.handler_errors = 0
        self._secrets: tuple[str, ...] = ()

    def set_secrets(self, secrets: Sequence[str]) -> None:
        self._secrets = tuple(secrets)

    def freeze(self) -> None:
        with self._lock:
            self._frozen = True

    def leg_for(self, symbol: str | None) -> _Leg | None:
        if not symbol:
            return None
        wanted = _normalise_symbol(symbol)
        for leg in self._legs.values():
            if _normalise_symbol(leg.symbol) == wanted:
                return leg
        if _OCC_LOOSE.match(wanted):
            option = self._legs.get(OPTION_CATEGORY)
            if option is not None:
                return option
        return None

    def record_decode_error(self, topic: str, exc: BaseException) -> None:
        with self._lock:
            if self._frozen:
                return
            self.decode_errors[topic] = self.decode_errors.get(topic, 0) + 1
            name = type(exc).__name__
            self.decode_error_types[name] = self.decode_error_types.get(name, 0) + 1

    def record(self, topic: str, payload: object, *, mono: float, wall_ms: float) -> None:
        try:
            with self._lock:
                if self._frozen:
                    return
                self._record(str(topic), payload, mono, wall_ms)
        except Exception:                     # a probe that raises here ends the stream
            with self._lock:
                self.handler_errors += 1

    def _record(self, topic: str, payload: object, mono: float, wall_ms: float) -> None:
        self.total += 1
        self.by_topic[topic] = self.by_topic.get(topic, 0) + 1
        if topic == NOTICE_TOPIC:
            self._notice(payload)
            return
        if topic not in DATA_TOPICS:
            return
        fields = _extract(topic, payload)
        leg = self.leg_for(fields.symbol)
        if leg is None:
            self.unmatched += 1
            shown = (_normalise_symbol(scrub_text(fields.symbol, self._secrets, limit=40))
                     if fields.symbol else "<no symbol>")
            if shown not in self.unmatched_symbols and len(self.unmatched_symbols) < 5:
                self.unmatched_symbols.append(shown)
            return
        leg.add(topic, mono, wall_ms, fields, self._max_stored)

    def _notice(self, payload: object) -> None:
        body = payload if isinstance(payload, dict) else {}
        kind = scrub_text(body.get("type", "?"), self._secrets, limit=16)
        self.notice_counts[kind] = self.notice_counts.get(kind, 0) + 1
        if kind == NOTICE_STATUS:
            numbers = {k: float(body[k]) for k in ("rtt", "drop", "sent")
                       if isinstance(body.get(k), int | float)
                       and not isinstance(body.get(k), bool)
                       and math.isfinite(float(body[k]))}
            self.status = numbers
            return
        if kind == NOTICE_PREEMPTED:
            self.preempted = True
        if len(self.notice_samples) < 5:
            self.notice_samples.append({
                "type": kind,
                "content": scrub_text(body.get("content", ""), self._secrets),
                "fields": sorted(scrub_text(k, self._secrets, limit=40) for k in body)[:12],
            })

    def categories(self) -> list[str]:
        return list(self._legs)

    def leg_summary(self, category: str, listen_s: float) -> dict[str, Any]:
        with self._lock:
            return self._legs[category].summary(listen_s)

    def totals(self) -> dict[str, Any]:
        with self._lock:
            return {
                "messages_total": self.total,
                "messages_by_type": dict(sorted(self.by_topic.items())),
                "unmatched_messages": self.unmatched,
                "unmatched_symbols": list(self.unmatched_symbols),
                "decode_errors": dict(sorted(self.decode_errors.items())),
                "decode_error_types": dict(sorted(self.decode_error_types.items())),
                "handler_errors": self.handler_errors,
                "notices": {
                    "by_type": dict(sorted(self.notice_counts.items())),
                    "last_status": self.status,
                    "preempted": self.preempted,
                    "samples": list(self.notice_samples),
                },
            }


# ------------------------------------------------------------- venue answers
def classify_refusal(http_status: object, error_code: object) -> tuple[str, str]:
    """``(kind, meaning)`` for a subscribe call the venue answered with an error.

    ``kind`` is ``auth`` (the key is not accepted here), ``entitlement`` (the key
    is accepted but not permitted this data) or ``other``. The codes are the ones
    the repository's earlier research recorded from the venue's documentation:
    ``UNAUTHORIZED`` (401) invalid credentials or wrong environment,
    ``UNAUTHORIZED_STREAM_DATA`` (401) and ``MARKET_DATA_NOT_SUBSCRIBED`` (403)
    the entitlement refusals, ``ILLEGAL_PARAMETER`` (417) a bad request. A code
    this table does not know is ``other``: unknown is not an entitlement finding.
    """
    code = str(error_code or "").upper()
    status = http_status if isinstance(http_status, int) and not isinstance(
        http_status, bool) else None
    if any(marker in code for marker in _LIMIT_MARKERS):
        return "other", "a venue limit was reached (subscriptions or sessions)"
    if any(marker in code for marker in _ENTITLEMENT_MARKERS):
        return "entitlement", "the key is accepted but is not permitted this data"
    if code == "UNAUTHORIZED" or (status == 401 and not code):
        return "auth", "invalid credentials, or the key is for another environment"
    if status == 403:
        return "entitlement", "the key is accepted but is not permitted this data"
    if status == 401:
        return "auth", "the venue did not accept the credentials"
    if status == 429:
        return "other", "rate limited by the venue"
    if status == 417 or code == "ILLEGAL_PARAMETER":
        return "other", "the venue rejected the request parameters (check the symbol)"
    if status is not None and status >= 500:
        return "other", "the venue answered with a server error"
    return "other", "the venue refused the subscription for a reason this probe does not know"


def describe_exception(exc: BaseException, secrets: Sequence[str]) -> str:
    """One scrubbed line for an exception. The SDK's token-step errors are put in
    plain words instead of printed, because their text names part of the token."""
    code = getattr(exc, "error_code", None)
    if isinstance(code, str) and code in TOKEN_STEP_MEANINGS:
        return TOKEN_STEP_MEANINGS[code]
    return scrub_text(f"{type(exc).__name__}: {exc}", secrets)


def _outcome_from_exception(exc: BaseException, secrets: Sequence[str]) -> dict[str, Any]:
    status = getattr(exc, "http_status", None)
    code = getattr(exc, "error_code", None)
    message = getattr(exc, "error_msg", None)
    if isinstance(status, int) and not isinstance(status, bool):
        kind, meaning = classify_refusal(status, code)
        return {"status": "refused", "kind": kind, "http_status": status,
                "error_code": scrub_text(code, secrets, limit=80) if code else None,
                "message": scrub_text(message or "", secrets),
                "meaning": meaning}
    return {"status": "error", "kind": None, "http_status": None,
            "error_code": scrub_text(code, secrets, limit=80) if code else None,
            "exception": type(exc).__name__,
            "message": describe_exception(exc, secrets),
            "meaning": "the subscribe request did not get a venue answer"}


# --------------------------------------------------------------- the judgement
def judge_leg(sub: Mapping[str, Any], stats: Mapping[str, Any], *, market_closed: bool,
              unmatched: int) -> tuple[str, str]:
    """``(verdict, cause)`` for one subscribed symbol. Pure."""
    status = sub.get("status")
    detail = sub.get("meaning") or ""
    code = sub.get("error_code")
    bits = [str(x) for x in (sub.get("http_status"), code) if x not in (None, "")]
    tail = f" [{' '.join(bits)}]" if bits else ""
    if status == "refused":
        if sub.get("kind") == "auth":
            return AUTH_FAILED, f"subscribe refused: {detail}{tail}"
        if sub.get("kind") == "entitlement":
            return NOT_ENTITLED, f"subscribe refused: {detail}{tail}"
        return ERROR, f"subscribe refused: {detail}{tail}"
    if status != "accepted":
        return ERROR, f"subscribe not confirmed ({status}): {detail}{tail}"
    n = int(stats.get("data_messages") or 0)
    if n >= STREAMING_MIN_MESSAGES:
        median = (stats.get("lag_ms") or {}).get("median")
        if not market_closed and median is not None and median / 1000.0 >= DELAYED_LAG_S:
            return NOT_ENTITLED, (
                f"the data is delayed: median lag {median / 1000.0:.0f} s against the "
                f"payload's own timestamp, so this key reads delayed data only")
        # Streaming, and delay was either judged and passed, or NOT judged: say
        # which, in the cause itself, so a verdict read alone cannot overclaim.
        if market_closed:
            if median is None:
                lag = "no payload timestamp was readable, delay NOT judged"
            else:
                lag = (f"median lag {median / 1000.0:.0f} s, NOT judged after the close "
                       "(a delayed stream would read the same verdict: read "
                       "lag_ms.median yourself)")
        elif median is None:
            lag = "no payload timestamp was readable, so delay could NOT be judged"
        else:
            lag = f"median lag {median / 1000.0:.1f} s, judged against {DELAYED_LAG_S:.0f} s"
        return ENTITLED, f"{n} data messages received; {lag}"
    if unmatched > 0:
        return ERROR, (f"{unmatched} message(s) arrived that could not be attributed "
                       f"to a subscribed symbol; this leg got {n}")
    if market_closed:
        return NO_DATA_CLOSED, (
            f"subscribed, {n} data message(s), and the regular session was closed: "
            "nothing to judge")
    return NOT_ENTITLED, (
        f"subscribed and accepted, only {n} data message(s) while the regular session "
        "was open: the venue accepts the subscription and pushes nothing (silent "
        "refusal). If the contract is illiquid or far from the money, rerun with a "
        "nearer strike before concluding")


def combine_legs(per_leg: Mapping[str, tuple[str, str]]) -> tuple[str, str]:
    """The overall verdict is the weakest leg; the cause names every leg that is
    not the winner so nothing is lost in the roll-up."""
    if not per_leg:
        return ERROR, "no leg was judged"
    for verdict in _WEAKEST_FIRST:
        hit = [(c, cause) for c, (v, cause) in per_leg.items() if v == verdict]
        if hit:
            parts = [f"{c}: {cause}" for c, cause in hit]
            others = [f"{c}: {v}" for c, (v, _) in per_leg.items() if v != verdict]
            return verdict, "; ".join(parts + others)
    return ERROR, "no verdict"


def _lag_judgement(category: str, leg: Mapping[str, Any], market_closed: bool
                   ) -> tuple[bool, str]:
    """``(lag_judged, lag_note)`` for one leg.

    Delay is judged only while the regular session was open the whole run: after
    the close the newest stamp can be the venue's last print, hours old by
    nature. So the 60 s test is skipped then, and a stream delayed by 15 minutes
    would carry the same verdict as a real-time one. The leg says so in a field
    of its own, with the number to read, so that nobody has to infer it from a
    criteria table."""
    median = (leg.get("lag_ms") or {}).get("median")
    if market_closed:
        seen = (f"median lag {median / 1000.0:.0f} s" if median is not None
                else "no readable payload timestamp")
        return False, (
            f"NOT judged: the regular session was closed, so delay was not tested "
            f"({seen}). Read legs.{category}.lag_ms.median yourself: a real-time "
            f"extended-hours quote is seconds old, a delayed stream minutes old "
            f"(900000 ms is 15 minutes)")
    if median is None:
        return False, "NOT judged: no payload timestamp was readable"
    return True, f"judged against {DELAYED_LAG_S:.0f} s: median lag {median / 1000.0:.1f} s"


def _verdict_note(legs: Mapping[str, Mapping[str, Any]],
                  per_leg: Mapping[str, tuple[str, str]]) -> str | None:
    """A caveat to carry with the verdict, or ``None`` when there is none: set
    when a leg streamed and its delay was not judged."""
    streamed = [c for c, (v, _) in per_leg.items() if v == ENTITLED
                and not legs[c].get("lag_judged")]
    if not streamed:
        return None
    medians = {c: (legs[c].get("lag_ms") or {}).get("median") for c in streamed}
    shown = ", ".join(f"{c} {m:.0f} ms" if m is not None else f"{c} none"
                      for c, m in medians.items())
    return (f"Delay was NOT judged for {', '.join(streamed)} (market closed, or no "
            f"readable payload timestamp). A stream delayed by 15 minutes would read "
            f"the same verdict. Median lag: {shown}. Read legs.*.lag_ms.median yourself.")


def judge(result: dict[str, Any], *, market_closed: bool) -> tuple[str, str]:
    """The probe's verdict from a run's measurements. Pure, and exercised
    directly by the tests. It also writes ``lag_judged`` and ``verdict_note``
    into ``result`` and ``verdict``, ``cause``, ``lag_judged`` and ``lag_note``
    into each leg."""
    result["lag_judged"] = None
    result["verdict_note"] = None
    if result.get("interrupted"):
        return ERROR, "interrupted before the run finished"
    connect = result["connect"]
    if connect["result"] == "refused":
        code = connect.get("rc")
        if code in AUTH_CONNECT_CODES:
            return AUTH_FAILED, f"stream refused the connection: rc {code}, {connect['meaning']}"
        if code == SESSION_LIMIT_CODE:
            return ERROR, (f"stream refused the connection: rc {code}, {connect['meaning']}. "
                           "Another session holds this key's limit")
        return ERROR, f"stream refused the connection: rc {code}, {connect['meaning']}"
    if connect["result"] in ("http_refused", "token_failed"):
        if connect.get("kind") == "auth":
            return AUTH_FAILED, (f"the venue's HTTP API did not authenticate the key before "
                                 f"the stream was dialled: {connect['meaning']}")
        return ERROR, (f"the venue's HTTP API refused a request before the stream was "
                       f"dialled: {connect['meaning']}")
    if connect["result"] != "connected":
        return ERROR, f"could not connect: {connect['result']}: {connect.get('meaning')}"
    totals = result["totals"]
    per_leg = {}
    for category, leg in result["legs"].items():
        verdict, cause = judge_leg(
            result["subscribe"].get(category, {"status": "not_attempted"}), leg,
            market_closed=market_closed, unmatched=totals["unmatched_messages"])
        leg["verdict"], leg["cause"] = verdict, cause
        leg["lag_judged"], leg["lag_note"] = _lag_judgement(category, leg, market_closed)
        per_leg[category] = (verdict, cause)
    result["lag_judged"] = bool(per_leg) and all(
        result["legs"][c]["lag_judged"] for c in per_leg)
    result["verdict_note"] = _verdict_note(result["legs"], per_leg)
    if totals["notices"]["preempted"]:
        # The legs above stay in the summary as what was seen before the permission
        # was taken; the run itself cannot be judged complete.
        return ERROR, ("the venue sent a permission-preemption notice: another session "
                       "took this key's quote permission (the session limit)")
    verdict, cause = combine_legs(per_leg)
    if OPTION_CATEGORY not in result["legs"] and verdict == ENTITLED:
        cause += ("; US_OPTION was NOT tested (no --option given): that is not enough "
                  "to build an options feed on")
    if result.get("connection_lost_after_s") is not None:
        cause += (f"; the connection was lost {result['connection_lost_after_s']:.1f} s into "
                  f"the listen window ({result.get('listen_s')} s asked for)")
    return verdict, cause


# ----------------------------------------------------------- the stream client
@dataclasses.dataclass(frozen=True)
class ProbeConfig:
    app_key: str = dataclasses.field(repr=False)
    app_secret: str = dataclasses.field(repr=False)
    http_host: str
    region: str
    stock_symbol: str
    option_symbol: str | None
    listen_s: float
    connect_timeout_s: float
    mqtt_host: str | None = None
    mqtt_port: int = 1883
    tls: bool = True
    transport: str = "tcp"
    token_dir: str | None = None

    def secrets(self) -> tuple[str, str]:
        return (self.app_key, self.app_secret)

    def legs(self) -> dict[str, str]:
        legs = {STOCK_CATEGORY: self.stock_symbol}
        if self.option_symbol:
            legs[OPTION_CATEGORY] = self.option_symbol
        return legs


ClientFactory = Callable[..., Any]


SDK_DEBUG_ENV = "WEBULL_API_DEBUG"
"""The SDK's HTTP debug switch. With the value ``sdk`` in the environment,
``webull.core.http.response`` logs every request header (the app key, the
signature, the access token) and every response body (the create-token answer
carries the token) to its OWN stderr handler, which is attached at import and
which ignores the parent logger's level. A variable exported in the operator's
shell would therefore bypass every scrub in this file."""


def neutralise_sdk_debug() -> bool:
    """Remove the SDK's HTTP debug switch from this process. True when it was
    set. The SDK reads ``os.environ`` at every request, so this is the first
    thing the script does and the client factory does it again."""
    return os.environ.pop(SDK_DEBUG_ENV, None) is not None


def _silence_sdk_logging() -> None:
    """Silence every logger the SDK owns, whatever its own level or handlers.

    Setting the ``webull`` parent to CRITICAL is not enough: a child that sets
    its own level ignores it, and ``webull.core.http.response`` does (DEBUG, with
    ``propagate = False`` and a stderr ``StreamHandler``). Every logger under
    ``webull`` is therefore set to CRITICAL, cut off from the root and stripped
    of its handlers. The stream itself is started with ``logger_enable=False``,
    so the SDK attaches nothing of its own after this."""
    import webull.core.http.response  # noqa: F401  (create the logger before silencing it)

    names = [n for n in list(logging.root.manager.loggerDict)
             if n == "webull" or n.startswith("webull.")]
    for name in {"webull", "webull.core.http.response", *names}:
        sdk_logger = logging.getLogger(name)
        sdk_logger.setLevel(logging.CRITICAL)
        sdk_logger.propagate = False
        for handler in list(sdk_logger.handlers):
            sdk_logger.removeHandler(handler)


def sdk_client_factory(**kw: Any) -> Any:
    """The SDK's ``DataStreamingClient``, with no retry, no logging, bounded HTTP
    timeouts and the token poll cut to one second.

    Imported here and nowhere else, so that a host without the SDK still runs
    ``--dry-run`` and ``--help``. The HTTP timeouts are set explicitly: the
    stream client builds its own ``ApiClient`` with none, and a default is not a
    guarantee. The token poll is cut for the reason the bot's reader cuts it: the
    SDK default waits up to five minutes for a two-factor approval.
    """
    neutralise_sdk_debug()
    from webull.core.retry.retry_policy import NO_RETRY_POLICY
    from webull.data.data_streaming_client import DataStreamingClient

    _silence_sdk_logging()
    client = DataStreamingClient(
        kw["app_key"], kw["app_secret"], kw["region_id"], kw["session_id"],
        http_host=kw["http_host"], mqtt_host=kw["mqtt_host"], mqtt_port=kw["mqtt_port"],
        tls_enable=kw["tls_enable"], transport=kw["transport"],
        retry_policy=NO_RETRY_POLICY)
    api = client.api_client
    api._connect_timeout = HTTP_CONNECT_TIMEOUT_S
    api._read_timeout = HTTP_READ_TIMEOUT_S
    api._token_check_duration_seconds = 1
    api._token_check_interval_seconds = 1
    if kw.get("token_dir"):
        client.set_token_dir(kw["token_dir"])
    return client


class _TolerantDecoder:
    """Wraps the SDK's topic decoder so one payload that does not parse is
    counted rather than raised through the network thread, which would end the
    stream for every message after it."""

    def __init__(self, inner: Any, on_error: Callable[[str, BaseException], None]) -> None:
        self._inner = inner
        self._on_error = on_error

    def register_payload_decoder(self, payload_type: Any, decoder: Any) -> Any:
        return self._inner.register_payload_decoder(payload_type, decoder)

    def decode(self, message: Any) -> Any:
        try:
            return self._inner.decode(message)
        except Exception as exc:
            self._on_error(str(getattr(message, "topic", "?")), exc)
            return None


def install_tolerant_decoder(client: Any, on_error: Callable[[str, BaseException], None]) -> bool:
    inner = getattr(client, "_quotes_decoder", None)
    if inner is None or not hasattr(inner, "decode"):
        return False
    client._quotes_decoder = _TolerantDecoder(inner, on_error)
    return True


class _State:
    """What the callbacks tell the waiting thread. Every field is written by one
    thread and read by the other after an event, so no lock is needed."""

    def __init__(self) -> None:
        self.progress = threading.Event()
        self.connected_mono: float | None = None
        self.subscribe_done = False
        self.subscribe_started = False
        self.loop_done = False
        self.loop_error: BaseException | None = None
        self.loop_ended_after_close = False
        self.closing = False
        self.subscribe: dict[str, dict[str, Any]] = {}


def _connect_outcome(exc: BaseException | None, secrets: Sequence[str], *,
                     connected: bool, timed_out: bool, elapsed_s: float) -> dict[str, Any]:
    out: dict[str, Any] = {"elapsed_ms": round(elapsed_s * 1000.0, 1)}
    if connected:
        out.update(result="connected", rc=0, meaning=CONNECT_MEANINGS[0])
        return out
    code = getattr(exc, "error_code", None)
    if exc is not None and type(exc).__name__ == "ConnectException" and isinstance(code, int):
        out.update(result="refused", rc=code, meaning=CONNECT_MEANINGS.get(
            code, "a connect code this probe has no words for"))
        return out
    status = getattr(exc, "http_status", None)
    if exc is not None and isinstance(status, int) and not isinstance(status, bool):
        kind, meaning = classify_refusal(status, code)
        out.update(result="http_refused", rc=None, http_status=status, kind=kind,
                   error_code=scrub_text(code, secrets, limit=80) if code else None,
                   meaning=f"before the stream was dialled: {meaning}")
        return out
    if exc is not None and isinstance(code, str) and code in TOKEN_STEP_MEANINGS:
        out.update(result="token_failed", rc=None, error_code=code,
                   kind="auth" if code in _TOKEN_AUTH_CODES else "other",
                   meaning=TOKEN_STEP_MEANINGS[code])
        return out
    if exc is not None:
        out.update(result="error", rc=None, exception=type(exc).__name__,
                   meaning=describe_exception(exc, secrets))
        return out
    if timed_out:
        out.update(result="timeout", rc=None,
                   meaning=("no CONNACK from the stream before the deadline. The deadline "
                            "also covers the SDK's own HTTP configuration and token "
                            "requests that run before the stream is dialled"))
        return out
    out.update(result="error", rc=None, meaning="the stream thread ended without a result")
    return out


def _stream_end(state: _State, secrets: Sequence[str]) -> dict[str, Any] | None:
    """How the stream thread ended, when it did: the SDK's own exception, named
    and scrubbed. After a disconnect this probe asked for it is expected."""
    if not state.loop_done:
        return None
    exc = state.loop_error
    code = getattr(exc, "error_code", None)
    return {
        "exception": type(exc).__name__ if exc is not None else None,
        "code": code if isinstance(code, int) and not isinstance(code, bool) else None,
        "text": describe_exception(exc, secrets) if exc is not None else None,
        "after_the_probe_disconnected": state.loop_ended_after_close,
    }


def _read_token_into(client: Any, secrets: list[str], collector: Collector) -> None:
    """Add the SDK client's live access token to the scrub list once it is known.

    The token lives inside the SDK client, not in anything the probe is given, so
    a venue error body that echoed it without a ``token:`` or ``Bearer`` label
    would otherwise pass every pattern. Never printed and never kept anywhere but
    the list the scrubs read."""
    getter = getattr(getattr(client, "api_client", None), "get_token", None)
    if not callable(getter):
        return
    try:
        token = getter()
    except Exception:
        return
    if isinstance(token, str) and len(token) >= _MIN_SECRET_LEN and token not in secrets:
        secrets.append(token)
        collector.set_secrets(secrets)


def run_stream_probe(
        cfg: ProbeConfig, *, client_factory: ClientFactory,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        learned_secrets: list[str] | None = None) -> dict[str, Any]:
    """Connect, subscribe, listen, tear down. Returns the measurements; the
    verdict is :func:`judge` over them. Never raises on a venue answer: every
    failure is recorded, and the teardown always runs.

    ``learned_secrets``, when given, receives any secret learned during the run
    (the live access token) so the caller's own final scrub can use it. It is
    never part of the returned measurements."""
    # A list, so a secret learned later (the live access token, which lives inside
    # the SDK client) is scrubbed from everything printed after it is known.
    secrets: list[str] = list(cfg.secrets())
    legs = cfg.legs()
    collector = Collector(legs)
    collector.set_secrets(secrets)
    state = _State()
    session_id = uuid.uuid4().hex
    started = monotonic()
    result: dict[str, Any] = {"interrupted": False, "connection_lost_after_s": None}
    teardown: dict[str, Any] = {"unsubscribed": None, "unsubscribe_error": None,
                                "disconnected": None, "disconnect_error": None,
                                "stream_thread_stopped": None}
    client: Any = None
    worker: threading.Thread | None = None
    listened_s = 0.0
    listen_started: float | None = None
    try:
        client = client_factory(
            app_key=cfg.app_key, app_secret=cfg.app_secret, region_id=cfg.region,
            session_id=session_id, http_host=cfg.http_host, mqtt_host=cfg.mqtt_host,
            mqtt_port=cfg.mqtt_port, tls_enable=cfg.tls, transport=cfg.transport,
            token_dir=cfg.token_dir)
        confirmed = {"flag": False}

        def on_message(_client: Any, topic: Any, payload: Any) -> None:
            collector.record(str(topic), payload, mono=monotonic(), wall_ms=wall() * 1000.0)
            if collector.preempted:
                state.progress.set()

        def on_subscribed(*_a: Any, **_k: Any) -> None:
            confirmed["flag"] = True

        def on_connect(_client: Any, _api: Any, _session: Any) -> None:
            # A CONNACK that lands after the teardown began must not subscribe:
            # nothing would unsubscribe it, and the session would outlive the run.
            if state.closing or state.subscribe_started:
                return
            state.subscribe_started = True
            state.connected_mono = monotonic()
            _read_token_into(client, secrets, collector)
            state.progress.set()
            for category, symbol in legs.items():
                confirmed["flag"] = False
                try:
                    client.subscribe([symbol], category, list(SUB_TYPES))
                except Exception as exc:
                    state.subscribe[category] = _outcome_from_exception(exc, secrets)
                    continue
                if confirmed["flag"]:
                    state.subscribe[category] = {
                        "status": "accepted", "kind": None, "http_status": 200,
                        "error_code": None, "meaning": "the venue accepted the subscription"}
                else:
                    state.subscribe[category] = {
                        "status": "unconfirmed", "kind": None, "http_status": None,
                        "error_code": None,
                        "meaning": "the subscribe call returned without a 200 confirmation"}
            state.subscribe_done = True
            state.progress.set()

        client.on_quotes_message = on_message
        client.on_subscribe_success = on_subscribed
        client.on_connect_success = on_connect
        install_tolerant_decoder(client, collector.record_decode_error)

        def stream_loop() -> None:
            try:
                client.connect_and_loop_forever(timeout=1, logger_enable=False)
            except BaseException as exc:
                state.loop_error = exc
            finally:
                state.loop_ended_after_close = state.closing
                state.loop_done = True
                state.progress.set()

        worker = threading.Thread(target=stream_loop, name="webull-stream-probe", daemon=True)
        worker.start()

        def wait_until(done: Callable[[], bool], deadline: float) -> None:
            while not done():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return
                state.progress.wait(min(remaining, 0.5))
                state.progress.clear()

        # 1. connected, or the stream ended / refused
        wait_until(lambda: state.connected_mono is not None or state.loop_done,
                   started + cfg.connect_timeout_s)
        connected = state.connected_mono is not None
        elapsed = (state.connected_mono if connected else monotonic()) - started
        result["connect"] = _connect_outcome(
            state.loop_error, secrets, connected=connected,
            timed_out=not state.loop_done, elapsed_s=elapsed)
        if connected:
            # 2. every leg's subscribe call answered
            wait_until(lambda: state.subscribe_done or state.loop_done,
                       monotonic() + SUBSCRIBE_TIMEOUT_S)
            # 3. listen
            if state.subscribe_done:
                listen_started = monotonic()
                deadline = listen_started + cfg.listen_s
                wait_until(lambda: state.loop_done or collector.preempted, deadline)
                listened_s = monotonic() - listen_started
                if state.loop_done and not collector.preempted and listened_s < cfg.listen_s:
                    result["connection_lost_after_s"] = round(listened_s, 3)
    except KeyboardInterrupt:
        result["interrupted"] = True
        result.setdefault("connect", _connect_outcome(
            None, secrets, connected=state.connected_mono is not None, timed_out=False,
            elapsed_s=monotonic() - started))
    except Exception as exc:
        result.setdefault("connect", {
            "result": "error", "rc": None, "exception": type(exc).__name__,
            "meaning": describe_exception(exc, secrets),
            "elapsed_ms": round((monotonic() - started) * 1000.0, 1)})
    finally:
        collector.freeze()
        state.closing = True
        if client is not None:
            # read again here, so an error text that echoes the token is scrubbed
            # in the teardown too
            _read_token_into(client, secrets, collector)
            if learned_secrets is not None:
                learned_secrets.extend(s for s in secrets[len(cfg.secrets()):]
                                       if s not in learned_secrets)
            if state.subscribe_started:
                try:
                    client.unsubscribe(unsubscribe_all=True)
                    teardown["unsubscribed"] = True
                except Exception as exc:
                    teardown["unsubscribed"] = False
                    teardown["unsubscribe_error"] = (
                        f"{type(exc).__name__}: {scrub_text(exc, secrets)}")
            try:
                client.disconnect()
                teardown["disconnected"] = True
            except Exception as exc:
                teardown["disconnected"] = False
                teardown["disconnect_error"] = (
                    f"{type(exc).__name__}: {scrub_text(exc, secrets)}")
        if worker is not None and worker.is_alive():
            worker.join(TEARDOWN_JOIN_S)
            teardown["stream_thread_stopped"] = not worker.is_alive()
        elif worker is not None:
            teardown["stream_thread_stopped"] = True

    result["subscribe"] = dict(state.subscribe)
    for category in legs:
        result["subscribe"].setdefault(category, {
            "status": "not_attempted", "kind": None, "http_status": None, "error_code": None,
            "meaning": "the subscribe call was never made or never answered"})
    result["legs"] = {c: collector.leg_summary(c, listened_s) for c in collector.categories()}
    result["totals"] = collector.totals()
    result["listened_s"] = round(listened_s, 3)
    result["listen_s"] = cfg.listen_s
    result["teardown"] = teardown
    result["stream_end"] = _stream_end(state, secrets)
    return result


# ------------------------------------------------------------------ environment
def default_env_loader(path: Path) -> int:
    """The bot's own ``.env`` loader, imported when needed."""
    from tbot.storage.postgres import load_dotenv

    return load_dotenv(path)


def data_environment(environ: MutableMapping[str, str], env_file: Path,
                     loader: Callable[[Path], object] | None) -> dict[str, str]:
    """The four data-key names and nothing else.

    ``loader`` is the bot's own ``load_dotenv``: it fills ``environ`` from the
    file and never overwrites a name already set, so the process environment
    wins, as it does for the bot. It adds EVERY name in the file, so the names
    it added are removed again here and a trading credential never stays in this
    process's environment. This function never opens the file.
    """
    before = set(environ)
    try:
        if loader is not None:
            loader(env_file)
        taken = {name: str(environ[name]) for name in DATA_ENV_NAMES
                 if name in environ and str(environ[name]).strip()}
    finally:
        for name in [n for n in list(environ) if n not in before]:
            with contextlib.suppress(KeyError):
                del environ[name]
    return taken


def build_config(env: Mapping[str, str], args: argparse.Namespace) -> tuple[ProbeConfig | None, str]:
    """A :class:`ProbeConfig`, or ``(None, why)``. The credentials, endpoint and
    region come from ``WebullQuotes.from_env``: the adapter's own reading."""
    missing = [n for n in REQUIRED_ENV_NAMES if not str(env.get(n, "")).strip()]
    if missing:
        return None, "missing environment names: " + ", ".join(missing)
    endpoint = str(env.get("WEBULL_DATA_ENDPOINT", "")).strip() or DEFAULT_DATA_ENDPOINT
    problem = endpoint_problem(endpoint)
    if problem is not None:
        return None, f"WEBULL_DATA_ENDPOINT is not a hostname: {problem}"
    reader = WebullQuotes.from_env({**env, ARM_KEY: "1"})
    if reader is None:
        return None, "the bot's own quotes reader refused this configuration"
    return ProbeConfig(
        app_key=reader._app_key, app_secret=reader._app_secret,
        http_host=reader._endpoint, region=reader._region,
        stock_symbol=args.symbol, option_symbol=args.option,
        listen_s=args.seconds, connect_timeout_s=args.connect_timeout,
        mqtt_host=args.mqtt_host, mqtt_port=args.mqtt_port, tls=not args.no_tls,
        token_dir=args.token_dir), ""


def venue_of(host: str) -> str:
    text = host.lower()
    if "sandbox" in text:
        return "sandbox"
    if text in ("api.webull.com", "https://api.webull.com"):
        return "production"
    return "custom"


def sdk_default_mqtt_host(region: str) -> str | None:
    """The host the SDK would dial for this region when none is given, from the
    SDK's own resolver (no network)."""
    try:
        from webull.core.common.api_type import QUOTES
        from webull.core.endpoint.default_endpoint_resolver import DefaultEndpointResolver
        from webull.core.endpoint.resolver_endpoint_request import ResolveEndpointRequest

        return DefaultEndpointResolver().resolve(
            ResolveEndpointRequest(region, api_type=QUOTES))
    except Exception:
        return None


# --------------------------------------------------------------------- the CLI
class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):                         # type: ignore[override]
        raise _UsageError(message)


def _positive_float(low: float, high: float):
    def parse(text: str) -> float:
        try:
            value = float(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{text!r} is not a number") from exc
        if not math.isfinite(value) or not (low <= value <= high):
            raise argparse.ArgumentTypeError(f"must be between {low:g} and {high:g}")
        return value
    return parse


def _port(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a port") from exc
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError("must be between 1 and 65535")
    return value


def _host_name(text: str) -> str:
    value = text.strip()
    problem = endpoint_problem(value)
    if problem is not None:
        raise argparse.ArgumentTypeError(f"not a hostname: {problem}")
    return value


def _option_symbol(text: str) -> str:
    value = "".join(text.split()).upper()
    if not _OCC_SYMBOL.match(value):
        raise argparse.ArgumentTypeError(
            "an option contract in compact OCC form, e.g. TSLA261014C00380000")
    return value


def _stock_symbol(text: str) -> str:
    value = text.strip().upper()
    if not _STOCK_SYMBOL.match(value):
        raise argparse.ArgumentTypeError("a ticker such as TSLA")
    return value


def _parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="webull_stream_probe.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Read-only probe of Webull's push market-data stream: connect, subscribe\n"
            "one stock and (optionally) one option contract, listen, report. Places no\n"
            "order and writes nothing but stdout and --out.\n\n"
            "MARKET HOURS: refuses to run while the regular session is open (or would\n"
            "be, during the run) unless --allow-market-hours is given. The bot is\n"
            "trading then, shares this key's request quota, and a second streaming\n"
            "session on the same key could displace another consumer."),
        epilog=("verdicts: ENTITLED_AND_STREAMING, CONNECTED_BUT_NOT_ENTITLED,\n"
                "CONNECTED_NO_DATA_MARKET_CLOSED, AUTH_FAILED, ERROR.\n"
                "exit codes: 0 verdict reached, 1 ERROR, 2 refused/usage (nothing sent),\n"
                "3 verdict reached but --out could not be written.\n"
                "See docs/realtime-feed-probe.md."))
    p.add_argument("--option", type=_option_symbol, default=None, metavar="OCC",
                   help="one option contract to subscribe, e.g. TSLA261014C00380000; "
                        "without it only the stock leg is tested")
    p.add_argument("--symbol", type=_stock_symbol, default=DEFAULT_SYMBOL,
                   help=f"the stock to subscribe (default {DEFAULT_SYMBOL})")
    p.add_argument("--seconds", type=_positive_float(0.05, MAX_LISTEN_S),
                   default=DEFAULT_LISTEN_S,
                   help=f"how long to listen (default {DEFAULT_LISTEN_S:g}, max {MAX_LISTEN_S:g})")
    p.add_argument("--out", default=None, metavar="FILE",
                   help="also write the same JSON here (an existing file must itself be JSON)")
    p.add_argument("--allow-market-hours", action="store_true",
                   help="run while the regular session is open (see MARKET HOURS)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the plan and whether it would be refused; read no "
                        "credential and open no connection")
    p.add_argument("--connect-timeout", type=_positive_float(1.0, 120.0),
                   default=DEFAULT_CONNECT_TIMEOUT_S, metavar="S",
                   help=f"seconds to wait for the stream to accept the connection "
                        f"(default {DEFAULT_CONNECT_TIMEOUT_S:g})")
    p.add_argument("--mqtt-host", type=_host_name, default=None, metavar="HOST",
                   help="the stream host; default is the SDK's own for the region")
    p.add_argument("--mqtt-port", type=_port, default=1883, metavar="PORT",
                   help="the stream port (SDK default 1883)")
    p.add_argument("--no-tls", action="store_true",
                   help="plain MQTT (SDK default is TLS). Refused unless --allow-cleartext "
                        "is also given: the app key is the MQTT username and would cross "
                        "the network in clear")
    p.add_argument("--allow-cleartext", action="store_true",
                   help="permit --no-tls, knowing the app key goes out in clear")
    p.add_argument("--token-dir", default=None, metavar="DIR",
                   help="where the SDK keeps its access token; default is the SDK's own "
                        "(conf/ under the working directory, shared with the bot)")
    p.add_argument("--env-file", default=str(DEFAULT_ENV_FILE), metavar="FILE",
                   help="the file handed to the bot's own .env loader (never opened here)")
    return p


def _emit(summary: dict[str, Any], secrets: Sequence[str], stdout: TextIO) -> str:
    safe = scrub_tree(summary, secrets)
    text = json.dumps(safe, indent=2, ensure_ascii=False, default=str, allow_nan=False)
    text = scrub_text_block(text, secrets)
    print(text, file=stdout)
    return text


def scrub_text_block(text: str, secrets: Sequence[str]) -> str:
    """The serialised summary with any secret that survived the tree walk
    removed. ``<redacted>`` contains no JSON metacharacter, so the text stays
    valid."""
    for secret in secrets:
        if secret and len(secret) >= _MIN_SECRET_LEN:
            text = text.replace(secret, "<redacted>")
    return _strip_token_shapes(text)


def write_out(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically. An existing file must itself be a
    JSON document (a previous probe result): ``--out .env`` must not be a way to
    destroy the credentials."""
    problem = _check_out_target(path)
    if problem:
        raise ValueError(problem)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        # 0600, created exclusively and never through a symlink: the file is
        # owner-only from the moment it exists, not after a chmod, and a name
        # pre-created in a shared directory fails the write rather than being
        # followed. The default (0644) would make a result file world-readable.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                     0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _check_out_target(path: Path) -> str | None:
    """Why ``path`` cannot be written, before anything is sent; else ``None``."""
    if path.exists():
        if not path.is_file():
            return f"{path} exists and is not a regular file"
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"{path} exists and is not a JSON document; refusing to overwrite it"
    return None


def _base_summary(started: dt.datetime, args: argparse.Namespace) -> dict[str, Any]:
    return {
        "probe": PROBE_VERSION,
        "criteria": dict(CRITERIA),
        "timezone": "America/New_York",
        "started_at_et": _iso(started),
        "requested": {
            "stock": {"category": STOCK_CATEGORY, "symbol": args.symbol},
            "option": ({"category": OPTION_CATEGORY, "symbol": args.option}
                       if args.option else None),
            "sub_types": list(SUB_TYPES),
            "listen_seconds": args.seconds,
        },
    }


def _refusal(summary: dict[str, Any], cause: str, finished: dt.datetime,
             **extra: Any) -> dict[str, Any]:
    summary.update(verdict=ERROR, cause=cause, refused=True, network_used=False,
                   finished_at_et=_iso(finished), exit_code=EXIT_REFUSED, **extra)
    return summary


def _run(args: argparse.Namespace, *, environ: MutableMapping[str, str],
         clock: Callable[[], dt.datetime], client_factory: ClientFactory,
         env_loader: Callable[[Path], object] | None, stdout: TextIO, stderr: TextIO,
         secrets_box: list[str], sdk_debug_removed: bool = False) -> int:
    try:
        now = _require_aware(clock(), "the clock")
    except ValueError as exc:
        cause = f"refused: {exc}"
        print(cause + ". Nothing was sent.", file=stderr)
        _emit({"probe": PROBE_VERSION, "verdict": ERROR, "cause": cause, "refused": True,
               "network_used": False, "exit_code": EXIT_REFUSED}, [], stdout)
        return EXIT_REFUSED
    summary = _base_summary(now, args)
    worst_case = (args.connect_timeout + SUBSCRIBE_TIMEOUT_S + args.seconds
                  + TEARDOWN_JOIN_S + 10.0)
    window_end = now + dt.timedelta(seconds=worst_case)
    touches = window_touches_session(now, window_end)
    market = {"open_at_start": market_open_at(now), "window_touches_session": touches,
              "worst_case_window_s": round(worst_case, 1)}
    summary["market"] = market

    cleartext_refused = bool(args.no_tls and not args.allow_cleartext)
    if args.dry_run:
        summary.update(
            dry_run=True, network_used=False, verdict=None,
            would_refuse=bool((touches and not args.allow_market_hours) or cleartext_refused),
            cleartext_refused=cleartext_refused,
            sdk_debug_variable_removed=sdk_debug_removed,
            finished_at_et=_iso(_require_aware(clock(), "the clock")), exit_code=EXIT_JUDGED,
            plan=("connect the SDK stream client, subscribe the requested legs, listen, "
                  "unsubscribe, disconnect; no credential is read in a dry run"))
        _emit(summary, [], stdout)
        return EXIT_JUDGED

    if touches and not args.allow_market_hours:
        cause = ("refused: the regular session is open or would open during this run's "
                 "worst-case window. The bot is trading, shares this key's request quota, "
                 "and a second streaming session on the same key could displace another "
                 "consumer. Run after 16:05 ET, or pass --allow-market-hours knowingly.")
        print(cause + " Nothing was sent.", file=stderr)
        _emit(_refusal(summary, cause, now), [], stdout)
        return EXIT_REFUSED

    if cleartext_refused:
        cause = ("refused: --no-tls sends the app key, which is the MQTT username, over "
                 "the network in clear. Add --allow-cleartext only knowing that, and never "
                 "on a shared network.")
        print(cause + " Nothing was sent.", file=stderr)
        _emit(_refusal(summary, cause, now), [], stdout)
        return EXIT_REFUSED
    if args.no_tls:
        print("warning: --allow-cleartext: MQTT without TLS sends the app key as the "
              "username in clear.", file=stderr)

    out_path = Path(args.out) if args.out else None
    if out_path is not None:
        problem = _check_out_target(out_path)
        if problem:
            print(f"refused: {problem}. Nothing was sent.", file=stderr)
            _emit(_refusal(summary, problem, now), [], stdout)
            return EXIT_REFUSED

    env = data_environment(environ, Path(args.env_file), env_loader)
    present = [n for n in DATA_ENV_NAMES if n in env]
    missing = [n for n in DATA_ENV_NAMES if n not in env]
    names = {"env_names_present": present, "env_names_missing": missing,
             "env_names_optional": ["WEBULL_DATA_ENDPOINT", "WEBULL_DATA_REGION"],
             "sdk_debug_variable_removed": sdk_debug_removed}
    cfg, why = build_config(env, args)
    if cfg is None:
        print(f"refused: {why}. Nothing was sent.", file=stderr)
        _emit(_refusal(summary, why, now, config=names), [], stdout)
        return EXIT_REFUSED
    secrets_box.extend(cfg.secrets())

    # The live access token, once the SDK client knows it, is appended to
    # `secrets_box` by the run, so the final scrub below knows it too.
    result = run_stream_probe(cfg, client_factory=client_factory,
                              learned_secrets=secrets_box)
    finished = _require_aware(clock(), "the clock")
    closed_throughout = not market["open_at_start"] and not market_open_at(finished)
    verdict, cause = judge(result, market_closed=closed_throughout)
    exit_code = EXIT_ERROR if verdict == ERROR else EXIT_JUDGED
    mqtt_default = None if cfg.mqtt_host else sdk_default_mqtt_host(cfg.region)
    summary.update(
        verdict=verdict, cause=cause, refused=False, network_used=True,
        finished_at_et=_iso(finished),
        market={**market, "open_at_end": market_open_at(finished),
                "closed_throughout": closed_throughout},
        config={**names, "venue": venue_of(cfg.http_host), "http_host": cfg.http_host,
                "region": cfg.region,
                "mqtt_host": cfg.mqtt_host or "sdk default for the region",
                "mqtt_host_sdk_default": mqtt_default, "mqtt_port": cfg.mqtt_port,
                "tls": cfg.tls, "transport": cfg.transport,
                # not named "token_...": a key like that is blanked by name
                "auth_file_location": "custom" if cfg.token_dir else "sdk default (conf/)"},
        lag_judged=result["lag_judged"], verdict_note=result["verdict_note"],
        connect=result["connect"], subscribe=result["subscribe"], legs=result["legs"],
        messages=result["totals"], listened_s=result["listened_s"],
        connection_lost_after_s=result["connection_lost_after_s"],
        interrupted=result["interrupted"], teardown=result["teardown"],
        stream_end=result["stream_end"],
        exit_code=exit_code)
    text = _emit(summary, secrets_box, stdout)
    print(f"verdict: {verdict}", file=stderr)
    if result["verdict_note"]:
        print(f"note: {result['verdict_note']}", file=stderr)
    if out_path is not None:
        try:
            write_out(out_path, text)
        except Exception as exc:
            print(f"could not write {out_path}: {type(exc).__name__}: "
                  f"{scrub_text(exc, secrets_box)}", file=stderr)
            return EXIT_WRITE_FAILED
    return exit_code


def main(argv: Sequence[str] | None = None, *, environ: MutableMapping[str, str] | None = None,
         clock: Callable[[], dt.datetime] | None = None,
         client_factory: ClientFactory | None = None,
         env_loader: Callable[[Path], object] | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    # First, before the SDK exists in this process: its HTTP debug switch would
    # print every header and the token response past every scrub in this file.
    sdk_debug_removed = neutralise_sdk_debug()
    try:
        args = _parser().parse_args(argv)
    except _UsageError as exc:
        print(f"usage error: {exc}", file=stderr)
        return EXIT_REFUSED
    except SystemExit as exc:                                # --help
        return int(exc.code or 0)
    real_environ = environ is None
    env = os.environ if environ is None else environ
    loader = env_loader if env_loader is not None else (
        default_env_loader if real_environ else None)
    secrets_box: list[str] = []
    try:
        return _run(
            args, environ=env, clock=clock or (lambda: dt.datetime.now(ET)),
            client_factory=client_factory or sdk_client_factory, env_loader=loader,
            stdout=stdout, stderr=stderr, secrets_box=secrets_box,
            sdk_debug_removed=sdk_debug_removed)
    except Exception as exc:
        text = scrub_text(f"{type(exc).__name__}: {exc}", secrets_box)
        print(f"probe aborted: {text}", file=stderr)
        summary = {"probe": PROBE_VERSION, "verdict": ERROR, "cause": text, "refused": False,
                   "network_used": None, "exit_code": EXIT_ERROR}
        with contextlib.suppress(Exception):
            _emit(summary, secrets_box, stdout)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
