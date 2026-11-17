#!/usr/bin/env python
"""Measure the primary Webull chain builder against the real venue -- read-only.

This is the gate design section 7 names before ``TBOT_WEBULL_CHAIN`` is ever
set on a host: run this for at least 30 in-session cycles (the sample floor,
CLAUDE.md section 5) and check the printed report against the table in that
section before arming anything. It never places an order, never imports a
trade client, and never touches the running bot -- it builds its own
:class:`~tbot.data.webull_chain.WebullChainBuilder` against a private data
directory and reads the credentialed reader exactly as
``scripts/compare_webull_chain.py`` already does for the overlay: a
standalone tool outside ``src/``'s own safety grep, not a second entry point
into the trading loop.

**What this measures (M1-M7 of the design), and what it honestly cannot.**
Per-row age on HOT rows only (M1); the share of hot rows where the vendor's
``quote_time`` equals its own ``last_trade_time``, and field presence --
volume, open interest, IV and vega known -- among quotable hot rows (M2,
M3); requests, seconds and any rate-limit ("breaker open") event per cycle
(M4); the stock print's own age and its gap to Pyth's *actual* dashboard key,
when the dashboard is reachable (M5); the listing's total size and whether a
near (<=60 DTE) expiry is present (M6); and the parity spot against the
stock print at the book's own instant (M7). **What it does NOT measure
(M8-M9)**: GEX and regime against a live Cboe book, and agreement with Cboe
on shared contracts, both of which need a second, independently captured
chain -- out of scope for a tool that only holds Webull credentials.

**M3's one irreducible gap.** ``ChainReader.snapshot`` (design section 6) --
the only shape this module is allowed to depend on -- returns an answered
row already parsed into a :class:`~tbot.data.chain.OptionQuote`, or nothing
at all for a symbol the vendor could not price. G1's own parser
(``quote_from_snapshot``) already drops a row that has no ``bid``/``ask``
before this script (or the builder) ever sees it, so an "answered but the
vendor omitted bid/ask" row and an "unanswered" row are indistinguishable
here -- both simply lower ``hot_answered`` against ``hot_asked``. Coverage
below the design's own M3 gate (>=0.99) is the visible symptom either way;
telling the two apart needs the raw payload, which is G1's reader
(``webull_quotes.py``), not this script's or G2's to read. Say so rather than
report a fabricated split, per CLAUDE.md's "refusing to conclude is a valid
outcome" / "missing data must never become invented data".

Usage::

    ./.venv/bin/python scripts/measure_webull_chain.py --cycles 30
    ./.venv/bin/python scripts/measure_webull_chain.py --cycles 30 --output docs/audit/webull-chain-measure.json
    ./.venv/bin/python scripts/measure_webull_chain.py --cycles 30 --concurrency 3

Requires ``TBOT_WEBULL_CHAIN`` (or ``TBOT_WEBULL_QUOTES``) and the
``WEBULL_DATA_APP_KEY`` / ``WEBULL_DATA_APP_SECRET`` pair, exactly as
``tbot.data.webull_quotes`` reads them. Without them, this prints why and
exits without asking anything. They are read from the process environment
and, inside :func:`main` only, from the repository's ``.env`` through the
bot's own loader -- never at import, and never with a different parser from
the one the bot uses (see :func:`_load_env`).

**Parallel batches (``--concurrency N``, LEARNING-LOOP R2).** Default 1 is the
bot's own serial loop, unchanged: the script then builds the bot's own
:class:`~tbot.data.webull_chain.WebullChainBuilder`. With N above 1 it builds
:class:`_ConcurrentChainBuilder`, which overrides ONE private method (``_ask``)
so that up to N option-snapshot requests are in flight together. It is a
model of what a later change to the bot would do, and it lives here, in the
script, because the running bot loads ``webull_chain.py`` and this tool must not
touch it. Three things stay exactly as in the bot: the checks (budget, request
cap, the 60-a-window limit) run once per batch, in batch order, before the batch
leaves; every request is counted in the SAME shared request ledger the bot
reads (``~/.trading-bot/webull-rate``), so each one is a request the bot cannot
make; and a spent window stops the loop. **Run it only when the paper book is
flat** (plan R3): at N above 1 the burst is real traffic on the bot's key, inside the
bot's own request limit. ``main`` refuses N above 1 unless ``--confirm-flat-book`` is
given. What
is NOT verified: whether the credentialed reader and the vendor SDK are safe to
call from several threads. The reader's breaker counters carry no lock. This
script serialises the reader's first request so its lazy client build runs once;
everything after that is the measurement itself.

**Where the listing persists.** By default this writes its (private, never
the bot's own) listing cache under a temporary directory it removes itself
when the run ends -- never ``./data/``, which is the running bot's own
directory and not this script's to write into. Pass ``--data-dir`` to keep
the listing across separate invocations instead (nothing is cleaned up then;
that is the point of choosing a real, explicit path).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import contextlib
import datetime as dt
import json
import logging
import os
import pathlib
import shutil
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.data.webull_chain import SYMBOLS_PER_REQUEST, VendorQuote, WebullChainBuilder
from tbot.market_calendar import ET

log = logging.getLogger("measure_webull_chain")

ENV_FILE = pathlib.Path(__file__).resolve().parents[1] / ".env"
"""The repository's own ``.env``, read by :func:`main` and never at import."""


def _load_env(path: pathlib.Path) -> int:
    """Read ``path`` into the environment with the BOT'S OWN loader.

    Called from :func:`main` only. This module used to run python-dotenv's
    ``load_dotenv`` at import, and ``tests/test_measure_webull_chain.py``
    imported it at collection -- so a suite run put the operator's Webull
    DATA switch, keys and ``api.webull.com`` into ``os.environ`` for every
    test that followed (WB-2 verifier round 4, B1). And python-dotenv strips
    an inline comment where the bot's loader deliberately does not, so on the
    operator's line 43 this script would have dialled the production host the
    bot itself refuses (round 4, N6). One loader, one answer, read only when
    someone actually runs the script."""
    from tbot.storage.postgres import load_dotenv

    return load_dotenv(path)

REQUIRED_READER_METHODS = ("list_contracts", "stock_snapshot", "breaker_reason")
"""The design's build group G1 adds these to the credentialed reader. Until
they exist, this script has nothing to measure and says so rather than
guessing at a different shape."""

PYTH_KEY = "realtime_spot"
"""The key the live ``/api/market`` endpoint actually serves. The prior
version of this script read ``underlying_realtime`` -- a boolean freshness
flag on the WEBULL book itself, not a Pyth price -- so this key's own gap was
always computed against a number that could never be there (n=0 forever).
``test_measure_webull_chain.py::
test_the_pyth_gap_read_the_freshness_flag_instead_of_the_dashboards_own_spot_key``
guards this.

This key is ``RotatingSpot.consensus()`` (``src/tbot/data/spot.py``): the
MEDIAN of every source that answered fresh this cycle -- today Pyth AND
stockanalysis -- read off the bot's own last cycle, not fetched at this
script's instant. It is **not** a Pyth price by itself, so it no longer feeds
``m5_pyth_gap_usd_median`` (survivor 6, VALIDATE-0927-FINDINGS.json); it now
feeds only the separately-named, explicitly-labelled
``m5_consensus_gap_usd_median``, which is informational and never asserted
against the design's G5 Pyth bar."""

PYTH_GAP_MAX_PAIR_SKEW_S = 10.0
"""M5's pairing bound between the stock print's own ``quote_time``
(``ChainSnapshot.underlying_last_ts``) and Pyth's own ``publish_time``. Pyth
ticks continuously -- this module's docstring elsewhere in the codebase
(``src/tbot/data/spot.py``) measured a distinct ``publish_time`` on every
single one of twelve consecutive polls -- so two stamps more than this many
seconds apart are not describing the same instant, and a gap computed from
them would be noise dressed as a measurement (CLAUDE.md: "never mix sources
inside one snapshot" applies to one source read twice at two different
times, not only to two different sources). An operator's stated assumption,
not a live measurement; reported alongside every run so it can be revisited
against real pairing latency."""

NEAR_EXPIRY_MAX_DTE = 60
"""M6's "near expiries present" bar: the design's own warm-band ceiling
(section 1). A listing whose earliest expiry is farther out than this has
nothing this builder would ever ask about."""


def _build_reader():
    """The credentialed reader, armed from the host's own environment, or
    ``(None, reason)``. Imported here and nowhere else in this file -- the
    one place a measurement script is allowed to name it, the same as
    ``scripts/compare_webull_chain.py`` already does for the overlay reader.
    """
    from tbot.data.webull_quotes import ARM_KEY, WebullQuotes

    reader = WebullQuotes.from_env(os.environ)
    if reader is None:
        return None, (
            f"not armed: set {ARM_KEY} (or the chain switch) and the "
            "WEBULL_DATA_APP_KEY / WEBULL_DATA_APP_SECRET pair")
    missing = [name for name in REQUIRED_READER_METHODS
              if not hasattr(reader, name)]
    if missing:
        return None, (
            f"the credentialed reader is missing {missing}; the "
            "chain-reader protocol (design build group G1) is not "
            "implemented on this branch yet")
    return reader, None


class _CountingReader:
    """Wraps the real reader to time and count calls, and nothing else.

    Every call is passed straight through unchanged; this class decides
    nothing and never substitutes an answer. It exists because the
    credentialed reader itself has no reason to carry instrumentation for a
    one-off measurement script.

    **Safe to call from several threads** (``--concurrency``). Every counter and
    list is changed under one lock, held only for the arithmetic and never
    across the request itself, so the lock does not make the requests take
    turns. Two things follow from running in parallel: ``*_seconds`` totals are
    the SUM of per-request times, which exceeds the wall time of a cycle (the
    cycle's own wall time is ``m4_seconds_per_cycle``); and the FIRST snapshot
    request of a run goes through alone (:meth:`snapshot`).
    """

    def __init__(self, inner) -> None:
        self._inner = inner
        self._lock = threading.Lock()
        self._warm_lock = threading.Lock()
        self._warmed = False
        self.snapshot_requests = 0
        self.snapshot_seconds = 0.0
        self.snapshot_latencies_s: list[float] = []
        self.snapshot_empty_answers = 0
        self.list_requests = 0
        self.list_seconds = 0.0
        self.stock_requests = 0
        self.stock_seconds = 0.0
        self.breaker_open_observations = 0
        self.in_flight = 0
        self.max_in_flight = 0

    def snapshot(self, symbols):
        if not self._warmed:
            # The reader builds its SDK client the first time it is used, with no
            # lock. The first request of a run goes alone so that happens once.
            with self._warm_lock:
                if not self._warmed:
                    try:
                        return self._timed_snapshot(symbols)
                    finally:
                        self._warmed = True
        return self._timed_snapshot(symbols)

    def _timed_snapshot(self, symbols):
        with self._lock:
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        t0 = time.perf_counter()
        try:
            out = self._inner.snapshot(symbols)
        finally:
            took = time.perf_counter() - t0
            with self._lock:
                self.in_flight -= 1
        with self._lock:
            self.snapshot_seconds += took
            self.snapshot_requests += 1
            self.snapshot_latencies_s.append(took)
            if not out:
                self.snapshot_empty_answers += 1
        return out

    def list_contracts(self, underlying, pagination_key):
        t0 = time.perf_counter()
        out = self._inner.list_contracts(underlying, pagination_key)
        took = time.perf_counter() - t0
        with self._lock:
            self.list_seconds += took
            self.list_requests += 1
        return out

    def stock_snapshot(self, symbol):
        t0 = time.perf_counter()
        out = self._inner.stock_snapshot(symbol)
        took = time.perf_counter() - t0
        with self._lock:
            self.stock_seconds += took
            self.stock_requests += 1
        return out

    def breaker_reason(self):
        reason = self._inner.breaker_reason()
        if reason is not None:
            with self._lock:
                self.breaker_open_observations += 1
        return reason

    def summary(self) -> dict:
        """Every counter, read together under the lock. While requests are in flight a plain
        read of two attributes can catch one updated and the other not; this cannot."""
        with self._lock:
            return {
                "snapshot_requests": self.snapshot_requests,
                "snapshot_seconds": self.snapshot_seconds,
                "snapshot_latencies_s": list(self.snapshot_latencies_s),
                "snapshot_empty_answers": self.snapshot_empty_answers,
                "list_seconds": self.list_seconds,
                "stock_seconds": self.stock_seconds,
                "max_in_flight": self.max_in_flight,
            }


MAX_CONCURRENCY = 8
"""The most option-snapshot requests ``--concurrency`` may keep in flight. A value above it
is refused with a reason, never moved into range. This is a measuring tool, not a load test:
the plan (R4) models three parallel batches, and more than eight at once on the bot's one
key is outside anything R3 is meant to try. The count of requests in a window is the
builder's own limiter's, and is not raised by this."""


class _ConcurrentChainBuilder(WebullChainBuilder):
    """The bot's own builder with ONE method replaced: ``_ask`` keeps up to N requests in flight.

    Only the sending of the option-snapshot batches changes. Everything the bot's
    ``_ask`` does before a batch leaves still happens once per batch, in batch
    order, on the calling thread: the budget check, the ``request_cap`` check, the
    look at the 60-a-window limiter, the stop when the window is spent. Then the
    send is counted in the limiter (and so in the shared ledger file the bot
    reads) and handed to a worker. A batch is never dispatched until a slot is
    free, so the checks see the world as it is when the batch really leaves.

    **The count is one step.** The look at the window and the record of the send
    are two calls on the limiter, and the limiter has no lock. They run together
    under ``_ledger_lock``, so two threads cannot both see room for the last
    request. The test ``test_two_threads_checked_the_window_before_either_recorded``
    holds this. The lock is for callers that SHARE one builder across threads.
    ``run`` has one dispatcher thread per builder, and the worker threads only call
    the reader, so in a measured run the lock is never contended; it is there so the
    count stays right if a second thread ever asks this builder.

    With ``concurrency=1`` it hands straight to the bot's own ``_ask``.
    ``run`` does not use this class at 1 at all; the bot's own class runs.

    The signature of ``_ask`` must equal the bot's; a test fails the build if
    ``webull_chain.py`` changes it.
    """

    def __init__(self, reader, data_dir, *, concurrency: int, **kwargs) -> None:
        # An int, and not a bool: ``int(2.5)`` is 2 and ``int(True)`` is 1, so a value that is
        # not a whole number would run a different experiment from the one asked for.
        if (not isinstance(concurrency, int) or isinstance(concurrency, bool)
                or not 1 <= concurrency <= MAX_CONCURRENCY):
            raise ValueError(
                f"concurrency must be a whole number from 1 to {MAX_CONCURRENCY}, "
                f"not {concurrency!r}")
        super().__init__(reader, data_dir, **kwargs)
        self._concurrency = concurrency
        self._ledger_lock = threading.Lock()

    def _ask(
        self, symbols: list[str], budget_left: Callable[[], float],
        now: dt.datetime, *, request_cap: int | None,
    ) -> tuple[dict[str, VendorQuote], list[str]]:
        if self._concurrency == 1:
            return super()._ask(symbols, budget_left, now, request_cap=request_cap)
        out: dict[str, VendorQuote] = {}
        asked: list[str] = []
        batches = [symbols[i:i + SYMBOLS_PER_REQUEST]
                   for i in range(0, len(symbols), SYMBOLS_PER_REQUEST)]
        in_flight: set[cf.Future] = set()

        def collect(finished: set[cf.Future]) -> None:
            for fut in finished:
                in_flight.discard(fut)
                out.update(fut.result())

        with cf.ThreadPoolExecutor(max_workers=self._concurrency,
                                   thread_name_prefix="chain-batch") as pool:
            for requests, batch in enumerate(batches):
                while len(in_flight) >= self._concurrency:
                    done, _pending = cf.wait(in_flight, return_when=cf.FIRST_COMPLETED)
                    collect(done)
                if budget_left() <= 0:
                    break
                if request_cap is not None and requests >= request_cap:
                    break
                with self._ledger_lock:
                    at = self._dispatch_instant(now)
                    if self._snapshot_limiter.remaining(at) <= 0:
                        # The builder's own logger, so the report's refusal reason
                        # (:class:`_ReasonCapture`) still sees it, as it sees the serial one.
                        logging.getLogger(_WEBULL_CHAIN_LOGGER_NAME).warning(
                            "webull_chain: option-snapshot endpoint's rolling "
                            "60s rate limit spent; %d of %d batches left unasked "
                            "this cycle", len(batches) - requests, len(batches))
                        break
                    self._snapshot_limiter.record(at)
                    self._cycle_requests += 1
                    self._cycle_option_requests += 1
                asked.extend(batch)
                in_flight.add(pool.submit(self._reader.snapshot, batch))
            while in_flight:
                done, _pending = cf.wait(in_flight, return_when=cf.FIRST_COMPLETED)
                collect(done)
        return out, asked


_WEBULL_CHAIN_LOGGER_NAME = "tbot.data.webull_chain"
"""``WebullChainBuilder``'s own logger name (``__name__`` in
``src/tbot/data/webull_chain.py``). Every refusal branch in ``_fetch_
uncached`` logs a WARNING with its own reason before returning ``None`` --
:class:`_ReasonCapture` below listens for exactly that, read-only, so a
refused cycle's real reason reaches this script's report instead of only a
log line nobody keeps (survivor 7, VALIDATE-0927-FINDINGS.json)."""


class _ReasonCapture(logging.Handler):
    """Captures WARNING-and-above messages from the builder's own logger
    during one cycle's ``fetch()`` call.

    Attached and removed around a single call, never left on the logger
    between cycles -- this is instrumentation for this script's own report,
    not a change to what the builder logs or how. If a cycle logs more than
    one WARNING before refusing (not observed in the current builder, which
    returns immediately after its first refusal log), every message is kept
    and joined, rather than picking one and discarding the rest.
    """

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _percentiles(values: list[float], pct: tuple[float, ...]) -> dict[str, float | None]:
    if not values:
        return {f"p{int(p * 100)}": None for p in pct}
    ordered = sorted(values)
    out: dict[str, float | None] = {}
    for p in pct:
        k = (len(ordered) - 1) * p
        f, c = int(k), min(int(k) + 1, len(ordered) - 1)
        out[f"p{int(p * 100)}"] = (
            ordered[f] if f == c else ordered[f] + (ordered[c] - ordered[f]) * (k - f))
    return out


def _pyth_underlying() -> float | None:
    """The bot's own dashboard consensus spot -- read-only, and absent
    (rather than assumed) when the bot is not reachable or the key is not
    the one the dashboard actually serves.

    Despite the name (kept for the existing tests that pin the key-reading
    behaviour), this is ``RotatingSpot.consensus()``: the median of every
    fresh source the dashboard's last cycle saw, not a Pyth reading by
    itself. It feeds only ``m5_consensus_gap_usd_median`` -- see
    :func:`_build_pyth_client` and :func:`_m5_pyth_gap_usd` for the actual
    Pyth-vs-print measurement."""
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/api/market",
                                    timeout=5) as r:
            body = json.load(r)
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    v = body.get(PYTH_KEY)
    return float(v) if isinstance(v, int | float) and v > 0 else None


def _build_pyth_client():
    """The real Pyth client (``tbot.data.spot.pyth_source``), armed from the
    process environment, or ``(None, reason)`` when no key is configured.

    This -- not the dashboard's own consensus key above -- is what M5's gap
    to Pyth must be measured against: a reading fetched at (approximately)
    this script's own instant, from Pyth alone, never blended with any other
    source (CLAUDE.md: "never mix sources inside one snapshot")."""
    from tbot.data.spot import pyth_source

    result = pyth_source(os.environ)
    if result is None:
        return None, "no Pyth key configured (PYTH / PYTH_API_KEY unset)"
    _name, client = result
    return client, None


def _m5_pyth_gap_usd(underlying_last: float, underlying_last_ts: dt.datetime,
                     pyth_quote, max_skew_s: float,
                     ) -> tuple[float | None, str | None]:
    """M5: ``|stock print - Pyth price|``, counted only when the print's own
    stamp and Pyth's ``publish_time`` are within ``max_skew_s`` of each
    other. ``(None, reason)`` when no usable pair could be formed --
    CLAUDE.md's "missing data must never become invented data" applies to a
    gap computed from two stamps that are not describing the same instant as
    much as it applies to a gap with nothing on one side at all."""
    if pyth_quote is None:
        return None, "no Pyth reading this cycle"
    skew = abs((pyth_quote.at - underlying_last_ts).total_seconds())
    if skew > max_skew_s:
        return None, (
            f"pyth stamp skew {skew:.1f}s exceeds the {max_skew_s:.0f}s "
            "pairing bound")
    return abs(underlying_last - pyth_quote.price), None


def _hot_quotes(quotes, hot_symbols: frozenset[str] | None) -> list:
    """The cycle's HOT rows only, from a snapshot's flat ``quotes`` list.

    ``ChainSnapshot.quotes`` mixes hot rows answered THIS cycle with warm
    rows carried from the sweep cache, with no field on
    :class:`~tbot.data.chain.OptionQuote` saying which is which (design
    section 1: "field_sources empty"). M1 is specified on hot rows; a warm
    row can be up to ``WARM_MAX_AGE_S`` (900s) older, which would pull a
    hot-row age percentile toward numbers M1's own gate was never about.
    ``hot_symbols`` comes from :attr:`WebullChainBuilder.last_cycle_stats`,
    the one place that distinction still exists after ``fetch`` returns.
    """
    if not hot_symbols:
        return []
    return [q for q in quotes if q.occ_symbol in hot_symbols]


def _m2_quote_time_equals_last_trade(quotes) -> tuple[float | None, int]:
    """M2: the share of rows where the vendor's ``quote_time`` -- read as
    :attr:`~tbot.data.chain.OptionQuote.quoted_at` -- equals its own
    ``last_trade_time`` (:attr:`~tbot.data.chain.OptionQuote.last_trade_at`).
    ``(None, 0)`` when no row carries both, rather than a division by zero
    or an invented 0%."""
    pairs = [q for q in quotes
            if q.quoted_at is not None and q.last_trade_at is not None]
    if not pairs:
        return None, 0
    matches = sum(1 for q in pairs if q.quoted_at == q.last_trade_at)
    return matches / len(pairs), len(pairs)


def _field_presence(quotes) -> dict[str, float | None]:
    """M3: the share of QUOTABLE (has a mid) hot rows that carry a real
    volume, open interest, IV and vega, as opposed to the source's own
    ``*_known=False`` stand-in (CLAUDE.md, "unknown is not zero" -- the
    Nasdaq/Yahoo mistake this field exists to never repeat silently)."""
    quotable = [q for q in quotes if q.mid is not None]
    if not quotable:
        return {"n": 0, "volume_known": None, "open_interest_known": None,
                "iv_known": None, "vega_known": None}
    n = len(quotable)
    return {
        "n": n,
        "volume_known": sum(1 for q in quotable if q.volume_known) / n,
        "open_interest_known": sum(
            1 for q in quotable if q.open_interest_known) / n,
        "iv_known": sum(1 for q in quotable if q.iv_known) / n,
        "vega_known": sum(1 for q in quotable if q.vega_known) / n,
    }


def _near_expiry_present(expiries, asof: dt.date) -> bool:
    """M6's pure range check: at least one HOT row expires within
    ``NEAR_EXPIRY_MAX_DTE`` days of ``asof``, an already-resolved market
    date. F7 measured that a listing's first PAGE can hold only far-dated
    series (2026-12-18 onward on the captured page 1, no near expiry at
    all) -- this is what would have caught that on a live run instead of
    only on the captured fixture.

    This function does not decide WHICH calendar date ``asof`` is -- see
    :func:`_m6_near_expiry_present` for that, which is the one place the
    UTC-versus-market-date decision (CLAUDE.md section 1) actually lives."""
    return any(0 <= (e - asof).days <= NEAR_EXPIRY_MAX_DTE for e in expiries)


def _m6_near_expiry_present(hot_quotes, now: dt.datetime) -> bool:
    """M6, the actual caller-facing decision: whether the cycle's hot band
    has a near expiry, judged against the market's OWN date -- CLAUDE.md
    section 1, never the UTC date ``now`` itself carries. At 21:34 Eastern
    the UTC date is already tomorrow, which would misjudge every expiry's
    DTE by one calendar day right at that boundary. This function -- not
    ``_near_expiry_present`` above, which only pins the day-count arithmetic
    once ``asof`` is already correct -- is what a caller actually invokes,
    so it is what a test driving the UTC-vs-market-date mistake must call
    too."""
    asof = market_date(now)
    return _near_expiry_present((q.expiry for q in hot_quotes), asof)


def _m7_parity_gap_usd(snap) -> float | None:
    """M7: the parity spot against the stock print at the book's own
    instant. Both are already on :class:`~tbot.data.chain.ChainSnapshot` --
    ``spot`` is parity's answer (or the stock print itself when parity
    refused but the book was fresh enough), ``underlying_last`` is always
    the stock print -- so a gap of exactly 0.0 on a cycle where parity
    refused is expected, not a finding."""
    if snap.spot is None or snap.underlying_last is None:
        return None
    return abs(snap.spot - snap.underlying_last)


def run(cycles: int, interval_s: float, data_dir: pathlib.Path, *,
        concurrency: int = 1) -> dict:
    """Measure ``cycles`` fetches. ``concurrency`` 1 is the bot's own serial loop.

    Above 1 the option-snapshot batches go out up to that many at a time through
    :class:`_ConcurrentChainBuilder`. Both paths count every request in the same
    shared ledger the bot reads, because both build the bot's own builder with its
    default ledger directory."""
    reader, reason = _build_reader()
    if reader is None:
        print(f"nothing measured: {reason}")
        return {"measured": False, "reason": reason}

    counting = _CountingReader(reader)
    if concurrency == 1:
        builder = WebullChainBuilder(counting, data_dir)
    else:
        builder = _ConcurrentChainBuilder(counting, data_dir, concurrency=concurrency)
    pyth_client, pyth_client_reason = _build_pyth_client()

    hot_row_ages_s: list[float] = []
    stock_ages_s: list[float] = []
    pyth_gaps: list[float] = []
    pyth_gap_drop_reasons: list[str] = []
    consensus_gaps: list[float] = []
    requests_per_cycle: list[int] = []
    seconds_per_cycle: list[float] = []
    quote_counts: list[int] = []
    spots: list[float] = []
    hot_coverage: list[float] = []
    warm_coverage: list[float] = []
    m2_shares: list[float] = []
    m2_n_total = 0
    field_presence_samples: list[dict[str, float | None]] = []
    m7_gaps: list[float] = []
    listing_sizes: list[int] = []
    near_expiry_seen = False
    cycles_with_snapshot = 0
    cycles_refused = 0
    cycles_refused_after_warmup = 0
    breaker_open_cycles = 0
    refusals: list[dict[str, object]] = []
    webull_chain_logger = logging.getLogger(_WEBULL_CHAIN_LOGGER_NAME)

    print(f"measuring {cycles} cycles, {interval_s:.0f}s apart, "
         f"{concurrency} request(s) in flight -- read-only, no order is ever placed")
    for k in range(cycles):
        before = (counting.snapshot_requests, counting.list_requests,
                 counting.stock_requests)
        breaker_before = counting.breaker_open_observations
        t0 = time.perf_counter()
        now = dt.datetime.now(dt.UTC)
        capture = _ReasonCapture()
        webull_chain_logger.addHandler(capture)
        try:
            snap = builder.fetch(now)
        except Exception as exc:  # SourceNotDue included: a cycle never raises
            snap = None
            capture.messages.append(f"{type(exc).__name__}: {exc}")
        finally:
            webull_chain_logger.removeHandler(capture)
        elapsed = time.perf_counter() - t0
        after = (counting.snapshot_requests, counting.list_requests,
                 counting.stock_requests)
        requests_per_cycle.append(sum(after) - sum(before))
        seconds_per_cycle.append(elapsed)
        if counting.breaker_open_observations > breaker_before:
            breaker_open_cycles += 1

        stats = builder.last_cycle_stats
        if stats is not None:
            if stats["hot_asked"]:
                hot_coverage.append(stats["hot_answered"] / stats["hot_asked"])
            if stats["warm_asked"]:
                warm_coverage.append(
                    stats["warm_answered"] / stats["warm_asked"])
            listing_sizes.append(stats["listing_size"])

        if snap is None:
            cycles_refused += 1
            if cycles_with_snapshot > 0:
                cycles_refused_after_warmup += 1
            reason = ("; ".join(capture.messages) if capture.messages
                      else "refused with no reason logged by the builder")
            refusals.append({
                "cycle": k,
                "at_et": now.astimezone(ET).isoformat(),
                "reason": reason,
                "after_warmup": cycles_with_snapshot > 0,
            })
            print(f"  cycle {k}: refused ({reason})")
        else:
            cycles_with_snapshot += 1
            quote_counts.append(len(snap.quotes))
            hot_symbols = stats["hot_symbols"] if stats else None
            hot_quotes = _hot_quotes(snap.quotes, hot_symbols)
            for q in hot_quotes:
                if q.quoted_at is not None:
                    hot_row_ages_s.append(
                        max(0.0, (now - q.quoted_at).total_seconds()))
            if _m6_near_expiry_present(hot_quotes, now):
                near_expiry_seen = True
            m2_share, m2_n = _m2_quote_time_equals_last_trade(hot_quotes)
            if m2_share is not None:
                m2_shares.append(m2_share)
                m2_n_total += m2_n
            field_presence_samples.append(_field_presence(hot_quotes))
            spots.append(snap.spot)
            gap = _m7_parity_gap_usd(snap)
            if gap is not None:
                m7_gaps.append(gap)
            if snap.underlying_last_ts is not None:
                stock_ages_s.append(
                    max(0.0, (now - snap.underlying_last_ts).total_seconds()))
                pyth_quote = (pyth_client.fetch(dt.datetime.now(dt.UTC))
                             if pyth_client is not None else None)
                gap, drop_reason = _m5_pyth_gap_usd(
                    snap.underlying_last, snap.underlying_last_ts,
                    pyth_quote, PYTH_GAP_MAX_PAIR_SKEW_S)
                if gap is not None:
                    pyth_gaps.append(gap)
                elif drop_reason is not None:
                    pyth_gap_drop_reasons.append(drop_reason)
                consensus = _pyth_underlying()
                if consensus is not None and consensus > 0:
                    consensus_gaps.append(abs(snap.underlying_last - consensus))
            print(f"  cycle {k}: {len(snap.quotes)} quotes, age "
                 f"{snap.data_age_s:.0f}s, spot {snap.spot:.2f}, "
                 f"{requests_per_cycle[-1]} requests, {elapsed:.2f}s")

        if k < cycles - 1:
            remaining = interval_s - elapsed
            if remaining > 0:
                time.sleep(remaining)

    def _avg_presence(field: str) -> float | None:
        vals = [s[field] for s in field_presence_samples if s[field] is not None]
        return statistics.mean(vals) if vals else None

    ceiling = 1 + SYMBOLS_PER_REQUEST + 6  # informational only; hot varies
    totals = counting.summary()
    report = {
        "measured": True,
        "cycles": cycles,
        "cycles_with_snapshot": cycles_with_snapshot,
        "cycles_refused": cycles_refused,
        "cycles_refused_after_warmup": cycles_refused_after_warmup,
        "refusals": refusals,
        "quote_count_last": quote_counts[-1] if quote_counts else None,
        "quote_count_median": statistics.median(quote_counts) if quote_counts else None,
        "m1_hot_row_age_s": _percentiles(hot_row_ages_s, (0.50, 0.90, 0.99)),
        "m1_hot_row_age_n": len(hot_row_ages_s),
        "m2_quote_time_equals_last_trade_share_median": (
            statistics.median(m2_shares) if m2_shares else None),
        "m2_n": m2_n_total,
        "m3_hot_coverage_median": (
            statistics.median(hot_coverage) if hot_coverage else None),
        "m3_warm_coverage_median": (
            statistics.median(warm_coverage) if warm_coverage else None),
        "m3_field_presence": {
            "volume_known": _avg_presence("volume_known"),
            "open_interest_known": _avg_presence("open_interest_known"),
            "iv_known": _avg_presence("iv_known"),
            "vega_known": _avg_presence("vega_known"),
        },
        "m3_no_bid_rows_not_separable_from_unanswered": (
            "quote_from_snapshot (G1) drops a bid/ask-less row before this "
            "script ever sees it; only hot_coverage's shortfall is visible "
            "here -- see this script's own docstring"),
        "m4_requests_per_cycle": _percentiles(
            [float(r) for r in requests_per_cycle], (0.50, 0.90)),
        "m4_seconds_per_cycle": _percentiles(seconds_per_cycle, (0.50, 0.90)),
        "m4_breaker_open_cycles": breaker_open_cycles,
        "concurrency": concurrency,
        "m4_max_in_flight": totals["max_in_flight"],
        "m4_snapshot_request_seconds": _percentiles(
            totals["snapshot_latencies_s"], (0.50, 0.90, 0.99)),
        "m4_snapshot_request_seconds_max": (
            max(totals["snapshot_latencies_s"]) if totals["snapshot_latencies_s"] else None),
        "m4_snapshot_requests": totals["snapshot_requests"],
        "m4_snapshot_empty_answers": totals["snapshot_empty_answers"],
        "m5_stock_age_s": _percentiles(stock_ages_s, (0.50, 0.90)),
        "m5_pyth_gap_usd_median": statistics.median(pyth_gaps) if pyth_gaps else None,
        "m5_pyth_gap_n": len(pyth_gaps),
        "m5_pyth_gap_max_pair_skew_s": PYTH_GAP_MAX_PAIR_SKEW_S,
        "m5_pyth_gap_reason": (
            pyth_client_reason if pyth_client is None
            else (pyth_gap_drop_reasons[-1]
                 if not pyth_gaps and pyth_gap_drop_reasons else None)),
        "m5_pyth_gap_pairs_dropped": len(pyth_gap_drop_reasons),
        "m5_consensus_gap_usd_median": (
            statistics.median(consensus_gaps) if consensus_gaps else None),
        "m5_consensus_gap_n": len(consensus_gaps),
        "m5_consensus_gap_is_not_pyth": (
            "this dashboard-served value is RotatingSpot.consensus() -- the "
            "median of every fresh source (today Pyth and stockanalysis) "
            "read off the bot's own last cycle, informational only. "
            "m5_pyth_gap_usd_median above is the real Pyth comparison"),
        "m6_listing_size_last": listing_sizes[-1] if listing_sizes else None,
        "m6_near_expiry_present": near_expiry_seen,
        "m7_parity_gap_usd_median": (
            statistics.median(m7_gaps) if m7_gaps else None),
        "m7_n": len(m7_gaps),
        "snapshot_seconds_total": totals["snapshot_seconds"],
        "list_seconds_total": totals["list_seconds"],
        "stock_seconds_total": totals["stock_seconds"],
        "spot_last": spots[-1] if spots else None,
        "informational_request_ceiling": ceiling,
        "m8_m9_not_measured": (
            "GEX/regime-vs-Cboe and cross-source agreement need a second, "
            "independently captured chain and are out of scope for this "
            "credentials-only tool; capture one separately per design section 7"),
    }
    return report


def _concurrency_arg(text: str) -> int:
    """``--concurrency``: a whole number from 1 to :data:`MAX_CONCURRENCY`, or a refusal
    that says why. Never moved into range."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a whole number (1 to {MAX_CONCURRENCY})") from None
    if not 1 <= value <= MAX_CONCURRENCY:
        raise argparse.ArgumentTypeError(
            f"{value} is outside 1 to {MAX_CONCURRENCY}: this tool measures, it does "
            "not load-test the bot's one key")
    return value


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cycles", type=int, default=30,
                    help="in-session cycles to measure (30 is the sample floor)")
    ap.add_argument("--interval-s", type=float, default=60.0,
                    help="seconds between cycles")
    ap.add_argument("--data-dir", type=pathlib.Path, default=None,
                    help="where the listing persists across cycles (private "
                         "to this script, not the bot's own data_dir). "
                         "Default: a temp directory this script removes "
                         "itself when the run ends.")
    ap.add_argument("--output", type=pathlib.Path, default=None,
                    help="write the report as JSON to this path")
    ap.add_argument("--concurrency", type=_concurrency_arg, default=1,
                    help="option-snapshot requests kept in flight together (default 1 = "
                         "the bot's own serial loop, unchanged). Above 1 it sends real "
                         "burst traffic on the bot's key and counts every request in the "
                         f"bot's shared request ledger; 1 to {MAX_CONCURRENCY}. Above 1 "
                         "it needs --confirm-flat-book.")
    ap.add_argument("--confirm-flat-book", action="store_true",
                    help="say that no position is open at the venue or in the paper ledger. "
                         "Required with --concurrency above 1.")
    args = ap.parse_args()
    if args.concurrency > 1 and not args.confirm_flat_book:
        ap.error(
            f"--concurrency {args.concurrency} shares the live bot's request limit (60 option "
            "requests in any 60 s, counted on one key) and sends them in bursts. Run it only "
            "when no position is open, at the venue and in the paper ledger. Pass "
            "--confirm-flat-book to say that it is true.")

    logging.basicConfig(level=logging.WARNING)
    _load_env(ENV_FILE)

    if args.data_dir is not None:
        report = run(args.cycles, args.interval_s, args.data_dir,
                     concurrency=args.concurrency)
    else:
        tmp = tempfile.mkdtemp(prefix="webull_chain_measure_")
        try:
            report = run(args.cycles, args.interval_s, pathlib.Path(tmp),
                         concurrency=args.concurrency)
        finally:
            with contextlib.suppress(OSError):
                shutil.rmtree(tmp)

    print()
    print(json.dumps(report, indent=2, default=str))
    if args.output is not None:
        args.output.write_text(json.dumps(report, indent=2, default=str))
        print(f"\nwritten to {args.output}")
    return 0 if report.get("measured") else 1


if __name__ == "__main__":
    raise SystemExit(main())
