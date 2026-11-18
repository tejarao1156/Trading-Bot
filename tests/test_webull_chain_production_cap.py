"""Build group WO-E (design ``docs/audit/DESIGN-webull-only-2026-09-27.md``
section 5.4): the option-snapshot and option-contract-list request caps move
from the sandbox-sized 24 per 60 s to 48 per 60 s (80% of the confirmed
production limit of 60 per 60 s per ``app_key`` per endpoint,
``docs/audit/webull-rate-limits-2026-09-27.md``), and ``BUDGET_S`` is
re-derived so the chain and the news stage still fit the 15 s ingest budget.

Raised again, 27/28 Oct 2026, by operator decision: 48 (the 80% margin) to
the full confirmed 60, for both endpoints, with no margin left below the
vendor's own ceiling (see ``SNAPSHOT_REQUESTS_PER_60S``'s own docstring in
``webull_chain.py`` for the operator's words and the risk this drops).

Raised again, 17 Nov 2026 (his words were written at 15:41 ET), by operator decision: 60 to 240
(80 percent of Webull's documented 300 per endpoint; see ``SNAPSHOT_REQUESTS_PER_60S``'s own
docstring for his words, the risk and the rollback, which is R4's complete removal, not a number).
His Webull rate-limit page (17:04 ET) shows 1,500 requests a minute for option snapshots and for
the option contract list; the cap stays 240. R4 is not locked to paper in code: nothing pins
these constants on a prod profile. Every test below that pinned 60 now pins 240 for that reason,
and checks the same thing: the cap is exactly what the constant says, in real time.

A 429 opens the reader's breaker for 900 s (BREAKER_COOLDOWN_S), so the
ceiling is never touched: the tests below prove the cap, the 60 s window in
REAL time, and the budget arithmetic, and every one is named after the mistake
it guards.

Everything here runs against a fake reader satisfying
:class:`~tbot.data.webull_chain.ChainReader` and a fake monotonic clock -- no
network, no credentialed SDK, nothing that can place an order.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import json
from pathlib import Path

import pytest

from tbot.config import DEFAULTS
from tbot.data.chain import OptionQuote, parse_occ_symbol
from tbot.data.chain_router import ChainRouter, SourceNotDue
from tbot.data.webull_chain import (
    BUDGET_S,
    LISTING_REQUESTS_PER_60S,
    SNAPSHOT_REQUESTS_PER_60S,
    SYMBOLS_PER_REQUEST,
    ListingRow,
    StockPrint,
    WebullChainBuilder,
    select_universe,
)
from tbot.engine import Engine

# Webull's documented production limit per endpoint: 60/60s per app_key when this file was
# written (docs/audit/webull-rate-limits-2026-09-27.md, quoting
# developer.webull.com/apis/docs/rate-limits), 300/60s for the Non-Display tier since 17 Oct
# 2026 (https://developer.webull.com/apis/docs/changelog/). The cap is 240, 80 percent of it.
PRODUCTION_LIMIT = 300

NOW = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)


# --------------------------------------------------------------- fixtures
@dataclasses.dataclass(slots=True)
class VendorAnswer:
    quote: OptionQuote
    quote_time: dt.datetime | None
    delay_minutes: float | None = None


def _raw(occ_symbol: str) -> dict:
    return {"symbol": occ_symbol, "root_symbol": "TSLA",
            "def_type": "STANDARD", "multiplier": 100, "status": "LISTING"}


def _q(occ: str, expiry: dt.date, strike: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=expiry, right="C", strike=strike,
        bid=1.00, ask=1.10, bid_size=1.0, ask_size=1.0, last=1.0, volume=10.0,
        open_interest=50.0, iv=0.50, delta=0.50, gamma=0.01, theta=-0.01,
        vega=0.05, volume_known=True, open_interest_known=True, iv_known=True,
        vega_known=True,
    )


class Timeline:
    """One continuous fake monotonic clock for a whole test, so a cycle's
    ``now`` and the real instant of each request can both be read off it."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def wall(self) -> dt.datetime:
        return NOW + dt.timedelta(seconds=self.t)


class TimedReader:
    """A ChainReader that stamps every request with the timeline's instant.

    ``first_stock_delay_s`` / ``first_list_delay_s`` make ONE call slow, so a
    cycle can spend most of its budget before its burst of requests -- the
    shape that separates a request's real instant from its cycle's ``now``.
    """

    def __init__(self, timeline: Timeline, *, listing_pages=None, answers=None,
                 stock=None, tick_s: float = 0.01,
                 first_stock_delay_s: float = 0.0,
                 first_list_delay_s: float = 0.0) -> None:
        self.timeline = timeline
        self.listing_pages = listing_pages or []
        self.answers = dict(answers or {})
        self.stock = stock
        self.tick_s = tick_s
        self.first_stock_delay_s = first_stock_delay_s
        self.first_list_delay_s = first_list_delay_s
        self.snapshot_at: list[float] = []
        self.list_at: list[float] = []
        self._stock_calls = 0
        self._list_calls = 0

    def snapshot(self, symbols):
        self.snapshot_at.append(self.timeline.t)
        self.timeline.t += self.tick_s
        return {s: self.answers[s] for s in symbols if s in self.answers}

    def list_contracts(self, underlying, pagination_key):
        self.list_at.append(self.timeline.t)
        self._list_calls += 1
        self.timeline.t += (self.first_list_delay_s if self._list_calls == 1
                            else self.tick_s)
        idx = 0 if pagination_key is None else int(pagination_key)
        if idx >= len(self.listing_pages):
            return ([], None)
        nxt = str(idx + 1) if idx + 1 < len(self.listing_pages) else None
        return (self.listing_pages[idx], nxt)

    def stock_snapshot(self, symbol):
        self._stock_calls += 1
        if self._stock_calls == 1:
            self.timeline.t += self.first_stock_delay_s
        return self.stock

    def breaker_reason(self):
        return None


def _wide_hot_book(expiries: int = 14, step: float = 0.25):
    """A book whose hot band needs far more batches than the cap, so only the
    rate limit (not the band) can stop a cycle.

    The strikes run from 50 to 650 every ``step`` dollars. The step was 1.0 while the cap
    was 60 and the hot band was 106 batches; at the cap of 240 (17 Nov 2026) the band must
    want more than 240, so the strikes are a quarter dollar apart (about four times as many
    symbols, about 420 batches). The book is wider, not different: nothing a test below
    checks was relaxed."""
    rows, answers = [], {}
    n_strikes = round((650 - 50) / step) + 1
    for i in range(expiries):
        expiry = NOW.date() + dt.timedelta(days=3 + 3 * i)
        for k in range(n_strikes):
            strike = 50 + k * step
            sym = f"TSLA{expiry:%y%m%d}C00{round(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, expiry, float(strike)), NOW - dt.timedelta(seconds=2))
    return rows, answers


def _stock() -> StockPrint:
    return StockPrint(price=350.0, bid=349.9, ask=350.1,
                      quote_time=NOW - dt.timedelta(seconds=1))


def _max_in_any_window(times: list[float], window_s: float = 60.0) -> int:
    """The most requests inside any ``window_s`` span, half-open at the old
    end -- the rolling-window count Webull's limit is about."""
    best = 0
    for start in times:
        best = max(best, sum(1 for t in times if start <= t < start + window_s))
    return best


# ============================================================ the defaults
def test_the_snapshot_cap_reached_240_the_first_step_toward_the_confirmed_limit(tmp_path: Path):
    """Operator decision, 17 Nov 2026, words written at 15:41 ET ("I'll get you the premium with
    that. Maybe you can hit multiple times and get most of the things right."; his Webull page
    at 17:04 ET shows 1,500 a minute, and the cap stays 240): the cap moves from 60 (the
    27/28 Oct decision, 'put 60 hits per min as max') to 240, 80 percent of Webull's documented
    300 per 60 s per endpoint -- see ``SNAPSHOT_REQUESTS_PER_60S``'s own docstring. A builder
    made the way the app makes it -- no cap argument -- must send 240 in a window, not 60 and not
    more. The number is written out here, not read from the constant, so a constant left at 60,
    or moved to any other value, fails this test. (Run serially: ``tests/conftest.py`` builds
    every chain at one request at a time unless a test asks.)"""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall)

    builder.fetch(timeline.wall())

    assert len(reader.snapshot_at) == 240


def test_the_listing_cap_reached_240_the_first_step_toward_the_confirmed_limit(tmp_path: Path):
    """The contract-list endpoint has its own counter and moved from 60 to 240 by the same
    17 Nov 2026 decision. A default-built builder paging a listing that never ends must stop at
    240 requests in one window, written out here rather than read from the constant."""
    pages = [[_raw(f"TSLA261020C00{100 + i:03d}000")] for i in range(300)]
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=pages, stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall)

    with pytest.raises(SourceNotDue):
        builder.fetch(timeline.wall())

    assert len(reader.list_at) == 240


# ============================================================ E1
def test_the_chain_budget_left_no_time_for_news():
    """Design test E1. The chain and the news stage share the engine's ingest
    budget: a chain that may spend 11 s leaves 4 s of the 15 for a news stage
    configured to take up to 5, and the news poll is then dropped. The read
    values are the real defaults, not copies."""
    ingest_deadline_s = next(
        f.default for f in dataclasses.fields(Engine)
        if f.name == "ingest_deadline_s")
    router_deadline_s = next(
        f.default for f in dataclasses.fields(ChainRouter)
        if f.name == "deadline_s")
    news_stage_deadline_s = DEFAULTS["news_stage_deadline_s"]

    assert ingest_deadline_s == 15.0, "the ingest budget this test reasons about moved"
    assert router_deadline_s == 12.0, "the router deadline this test reasons about moved"
    assert BUDGET_S + news_stage_deadline_s <= ingest_deadline_s
    assert router_deadline_s > BUDGET_S


def test_the_wall_clock_still_cut_the_sweep_at_the_sandbox_six_seconds(tmp_path: Path):
    """The raised cap is worth nothing if the wall clock still cuts the sweep
    at 6 s. Run a default-built builder (no ``budget_s`` argument, the way the
    app makes it) against a venue that takes half a second a request, with the
    request cap out of the way: the sweep must run to the budget -- 20
    requests at the current 10.0 s (raised from 9.0 s, 3 Nov 2026 after-close,
    see :data:`webull_chain.BUDGET_S`'s own docstring) -- and no further.
    Under the old 6 s it stops at 12, under the 9 s it ran before this change
    it stopped at 18; with no budget it runs to the hot band's whole width.
    The bound is written out, not read from ``BUDGET_S``, so the constant
    cannot move it -- a future change to ``BUDGET_S`` must update this
    number deliberately, not have it silently track."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock(), tick_s=0.5)
    builder = WebullChainBuilder(
        reader, tmp_path, clock=timeline, wall_clock=timeline.wall,
        snapshot_requests_per_60s=10_000)

    builder.fetch(timeline.wall())

    assert len(reader.snapshot_at) == 20, (
        f"{len(reader.snapshot_at)} requests at 0.5 s each: the wall-clock "
        "budget is not 10 s")


# ============================================================ the cap
def test_a_cycle_asked_fewer_batches_than_the_production_cap_allowed(tmp_path: Path):
    """With more hot batches wanted than the cap and a wall clock that is not
    the limit, the cycle sends exactly the cap -- so the raise from 24 is
    real, not decoration -- and never one more."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall)

    listing = [ListingRow(r["symbol"], "TSLA", parse_occ_symbol(r["symbol"])[1],
                          "C", parse_occ_symbol(r["symbol"])[3]) for r in rows]
    wanted = -(-len(select_universe(listing, 350.0, {}, NOW, held=[]).hot)
               // SYMBOLS_PER_REQUEST)
    assert wanted > SNAPSHOT_REQUESTS_PER_60S, (
        "the scenario does not need more batches than the cap; this test "
        "would pass with no limiter at all")

    builder.fetch(timeline.wall())

    # What the hot band ACTUALLY asked (the cold probe narrows it below what
    # the flat COLD_IV estimate above suggests): it alone must want more than
    # the cap, or a limiter that never limited would still pass this test.
    hot_batches = -(-builder.last_cycle_stats["hot_asked"] // SYMBOLS_PER_REQUEST)
    assert hot_batches > SNAPSHOT_REQUESTS_PER_60S, (
        f"the hot band wanted {hot_batches} batches, not more than the cap")
    assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S


def test_the_sandbox_cap_was_no_longer_available_to_a_caller_who_asked_for_it(tmp_path: Path):
    """Requirement zero, the way back: the raise is a default, not a change of
    mechanism. A caller that passes the sandbox figure (24) still gets exactly
    the behaviour the builder had before WO-E."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall, snapshot_requests_per_60s=24)

    builder.fetch(timeline.wall())

    assert len(reader.snapshot_at) == 24


# ============================================================ the window
def test_a_request_late_in_a_slow_cycle_was_counted_at_the_cycle_start(tmp_path: Path):
    """The limiter keyed every request to the cycle's ``now``. With a 6 s
    budget that hid at most 6 s of skew inside a 12-request margin; with a
    9 s budget and 60 requests (the full confirmed cap, no margin since the
    operator's 27/28 Oct 2026 decision) it does not; at 240 (17 Nov 2026) the
    skew is the same and the burst is four times as big. Cycle 1 spends 8 s
    before its burst (a slow stock snapshot) so 240 requests land at real
    t=8.0-9.2 but are recorded at t=0; cycle 2, at t=60, then finds the
    window empty and sends 240 more at t=60-61.2 -- 480 requests inside the
    60 s from t=8.0. The window that matters is measured in real time."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    # tick_s 0.005: 240 requests at the old 0.01 s would run to 10.4 s, past the 10 s budget,
    # and the budget (not the window) would stop the burst. The burst now spans t=8.0-9.2.
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock(), first_stock_delay_s=8.0, tick_s=0.005)
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=BUDGET_S, clock=timeline,
        wall_clock=timeline.wall)

    builder.fetch(timeline.wall())
    assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S, (
        "cycle 1 did not burst the cap late; the scenario proves nothing")
    assert min(reader.snapshot_at) >= 8.0

    timeline.t = 60.0
    builder.fetch(timeline.wall())

    assert _max_in_any_window(reader.snapshot_at) <= SNAPSHOT_REQUESTS_PER_60S, (
        f"{_max_in_any_window(reader.snapshot_at)} snapshot requests inside "
        f"one real 60 s window (cap {SNAPSHOT_REQUESTS_PER_60S}, Webull's "
        f"limit {PRODUCTION_LIMIT}): the limiter counted by cycle start, not "
        "by when each request went out")


def test_the_window_never_reopened_after_sixty_real_seconds(tmp_path: Path):
    """The contrast that keeps the fix honest: a limiter that simply never
    forgot would also pass the test above. Once the first request of the
    burst is more than 60 s old the window has room again, and the cycle
    asks."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    # tick_s 0.005: 240 requests at the old 0.01 s would run to 10.4 s, past the 10 s budget,
    # and the budget (not the window) would stop the burst. The burst now spans t=8.0-9.2.
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock(), first_stock_delay_s=8.0, tick_s=0.005)
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=BUDGET_S, clock=timeline,
        wall_clock=timeline.wall)

    builder.fetch(timeline.wall())
    first_burst = len(reader.snapshot_at)

    timeline.t = 60.0
    builder.fetch(timeline.wall())
    assert len(reader.snapshot_at) == first_burst, (
        "requests went out while the first burst was still inside 60 s")

    timeline.t = 70.0  # the whole burst (t=8.0-9.2) is now over 60 s old
    builder.fetch(timeline.wall())
    assert len(reader.snapshot_at) > first_burst, (
        "the window never reopened: the cap became a lifetime limit")
    assert _max_in_any_window(reader.snapshot_at) <= SNAPSHOT_REQUESTS_PER_60S


def test_a_listing_page_late_in_a_slow_cycle_was_counted_at_the_cycle_start(
    tmp_path: Path,
):
    """The same skew on the contract-list endpoint. Page 1 takes 8 s; the
    other pages of the cycle go out at t=8.0-9.2 but were recorded at t=0, so
    a cycle at t=60 saw an empty window and paged 240 more."""
    pages = [[_raw(f"TSLA261020C00{100 + i:03d}000")] for i in range(300)]
    timeline = Timeline()
    # tick_s 0.005, as above: 240 pages at 0.01 s would run past the 10 s budget.
    reader = TimedReader(timeline, listing_pages=pages, stock=_stock(),
                         first_list_delay_s=8.0, tick_s=0.005)
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=BUDGET_S, clock=timeline,
        wall_clock=timeline.wall)

    with pytest.raises(SourceNotDue):
        builder.fetch(timeline.wall())
    assert len(reader.list_at) == LISTING_REQUESTS_PER_60S

    timeline.t = 60.0
    with pytest.raises(SourceNotDue):
        builder.fetch(timeline.wall())

    assert _max_in_any_window(reader.list_at) <= LISTING_REQUESTS_PER_60S, (
        f"{_max_in_any_window(reader.list_at)} listing requests inside one "
        f"real 60 s window (cap {LISTING_REQUESTS_PER_60S}, Webull's limit "
        f"{PRODUCTION_LIMIT})")


# ============================================================ N7
def test_a_fetch_that_failed_unexpectedly_repeated_the_previous_refusal(tmp_path: Path):
    """WO-C verify N7. ``last_refusal`` is read as the health detail after a
    ``None`` return. A cycle that died on an unexpected exception returned
    ``None`` without touching it, so the detail repeated the PREVIOUS cycle's
    refusal ('no usable listing') as the reason this one failed, when the
    truth is a crash the log has the traceback for."""
    timeline = Timeline()
    # A listing whose contracts the venue never answers: refused on coverage.
    expiry = NOW.date() + dt.timedelta(days=20)
    sym = f"TSLA{expiry:%y%m%d}C00350000"
    reader = TimedReader(timeline, listing_pages=[[_raw(sym)]], stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, clock=timeline, wall_clock=timeline.wall)

    assert builder.fetch(timeline.wall()) is None
    stale = builder.last_refusal
    assert stale is not None and "coverage" in stale

    def _boom():
        raise RuntimeError("the reader fell over")

    reader.breaker_reason = _boom
    timeline.t += 60.0
    assert builder.fetch(timeline.wall()) is None

    assert builder.last_refusal != stale, (
        f"last_refusal still read {stale!r} after a cycle that raised")
    assert builder.last_refusal is not None
    assert "unexpectedly" in builder.last_refusal


# ============================================================ the warm refresh
def test_a_warm_refresh_page_late_in_a_slow_cycle_was_counted_at_the_cycle_start(
    tmp_path: Path,
):
    """The third dispatch-instant site. An intraday warm refresh of the
    listing pages after the cycle has already spent 8 s; the limiter must
    hold those two requests until 60 s after they LEFT (cycle start + 8 s),
    not 60 s after the cycle's ``now``. Read off the limiter: 65 s past the
    cycle start the window still holds them, where counted at the cycle
    start it would already have forgotten them."""
    pages = [[_raw(f"TSLA261020C00{100 + i:03d}000")] for i in range(5)]
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[pages[0]], stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path, clock=timeline, wall_clock=timeline.wall,
        listing_max_age_s=1.0, rate_ledger_dir=tmp_path / "rate")
    builder._ensure_listing(NOW, lambda: 10.0)
    assert len(reader.list_at) == 1

    reader.listing_pages = pages
    reader.list_at.clear()
    cycle_now = NOW + dt.timedelta(seconds=10)
    builder._cycle_started = timeline.t       # what `fetch` does on entry
    timeline.t += 8.0                         # the cycle spent 8 s already
    builder._ensure_listing(cycle_now, lambda: 10.0)
    assert len(reader.list_at) == 2, "the scenario did not page twice"

    # The cold page (recorded at NOW) has aged out by then; the two warm
    # pages left at cycle_now + 8 s and are 57 s old.
    later = cycle_now + dt.timedelta(seconds=65)
    assert builder._listing_limiter.remaining(later) == (
        LISTING_REQUESTS_PER_60S - 2), (
        "the warm refresh's pages were counted at the cycle start, not when "
        "they went out")


# ============================================================ a second process
def _two_processes_on_one_key(tmp_path: Path, rows, answers, timeline):
    """A running bot and a candidate booted beside it: own data dirs, own
    readers, one vendor key -- so one shared request ledger directory."""
    rate = tmp_path / "rate"
    readers, builders = [], []
    for name in ("live", "candidate"):
        reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                             stock=_stock())
        readers.append(reader)
        builders.append(WebullChainBuilder(
            reader, tmp_path / name, budget_s=600.0, clock=timeline,
            wall_clock=timeline.wall, rate_ledger_dir=rate))
    return readers, builders


def test_a_second_process_on_the_same_key_started_with_an_empty_window(tmp_path: Path):
    """Webull counts per app_key, not per process. The limiter lived in one
    process's memory, so a blue-green candidate (or a launchd restart) booted
    10 s after the bot's warm burst saw an empty window and sent its own cold
    cycle on top: two processes at a cap of 60 (the full confirmed limit, no
    margin since the operator's 27/28 Oct 2026 decision) put up to 120
    requests inside the vendor's 60, the 429 opened the reader's breaker for
    900 s, and there was no option book for a quarter hour. The candidate
    must find the bot's 60 already spent and ask nothing until they age
    out."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    (live_reader, cand_reader), (live, cand) = _two_processes_on_one_key(
        tmp_path, rows, answers, timeline)

    live.fetch(timeline.wall())
    assert len(live_reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S

    timeline.t = 10.0
    with contextlib.suppress(SourceNotDue):
        cand.fetch(timeline.wall())

    both = live_reader.snapshot_at + cand_reader.snapshot_at
    assert _max_in_any_window(both) <= SNAPSHOT_REQUESTS_PER_60S, (
        f"{_max_in_any_window(both)} snapshot requests from two processes "
        f"inside one 60 s window (Webull's limit {PRODUCTION_LIMIT})")


def test_the_shared_ledger_never_let_the_second_process_ask_again(tmp_path: Path):
    """The contrast that keeps the fix honest: a ledger that simply never
    forgot would pass the test above. Once the bot's burst is over 60 s old
    the candidate's window has room and it asks."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    (live_reader, cand_reader), (live, cand) = _two_processes_on_one_key(
        tmp_path, rows, answers, timeline)

    live.fetch(timeline.wall())
    timeline.t = 10.0
    with contextlib.suppress(SourceNotDue):
        cand.fetch(timeline.wall())
    assert cand_reader.snapshot_at == []

    timeline.t = 70.0
    with contextlib.suppress(SourceNotDue):
        cand.fetch(timeline.wall())
    assert cand_reader.snapshot_at, "the window never reopened for the candidate"
    both = live_reader.snapshot_at + cand_reader.snapshot_at
    assert _max_in_any_window(both) <= SNAPSHOT_REQUESTS_PER_60S


def test_a_restart_on_the_same_data_dir_started_with_an_empty_window(tmp_path: Path):
    """The crash-and-relaunch shape of the same defect: same data dir, a new
    builder object, the previous process's requests still inside the vendor's
    minute."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader1 = TimedReader(timeline, listing_pages=[rows], answers=answers,
                          stock=_stock())
    reader2 = TimedReader(timeline, listing_pages=[rows], answers=answers,
                          stock=_stock())
    rate = tmp_path / "rate"

    def make(reader):
        return WebullChainBuilder(
            reader, tmp_path / "data", budget_s=600.0, clock=timeline,
            wall_clock=timeline.wall, rate_ledger_dir=rate)

    make(reader1).fetch(timeline.wall())
    timeline.t = 5.0
    with contextlib.suppress(SourceNotDue):
        make(reader2).fetch(timeline.wall())

    assert _max_in_any_window(reader1.snapshot_at + reader2.snapshot_at) <= (
        SNAPSHOT_REQUESTS_PER_60S)


def test_an_unusable_ledger_stopped_the_cycle_or_lifted_the_cap(tmp_path: Path):
    """Degraded mode. A ledger that cannot be written (its directory is a
    file) or read (its content is not a list of timestamps) must neither
    raise -- a cycle never raises, and the builder is constructed on the boot
    path -- nor lift the per-process cap: it falls back to counting this
    process's own requests.

    Changed by DATA-HOUSEKEEPING (WO-E-NR2-FOLLOW C2), by design, for the CORRUPT
    ledger only: a process that has never read the ledger cannot see another
    writer's sends, so it sits out one 60 s window (its first fetch asks for
    nothing) and counts its own requests after it. A ledger that cannot exist at
    all (its directory is a file) has no other writer to be blind to, and still
    asks at once."""
    rows, answers = _wide_hot_book()
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the directory should be")
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "option_snapshot.json").write_text("{not json")
    for rate in (blocked, corrupt):
        timeline = Timeline()
        reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                             stock=_stock())
        builder = WebullChainBuilder(
            reader, tmp_path / f"data-{rate.name}", budget_s=600.0,
            clock=timeline, wall_clock=timeline.wall, rate_ledger_dir=rate)

        builder.fetch(timeline.wall())
        if rate is corrupt:
            assert reader.snapshot_at == [], "the blind window was not spent"
            timeline.t = 61.0
            builder.fetch(timeline.wall())

        assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S, rate.name


def test_a_ledger_entry_from_the_future_held_the_window_shut(tmp_path: Path):
    """An entry stamped an hour ahead (a wall clock stepped back after it was
    written, or a test's fake clock) is not evidence of a request within the
    last minute, and would count against the window for that whole hour. It is
    ignored."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    rate = tmp_path / "rate"
    rate.mkdir()
    ahead = (NOW + dt.timedelta(hours=1)).timestamp()
    (rate / "option_snapshot.json").write_text(json.dumps([ahead] * 48))
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path / "data", budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall, rate_ledger_dir=rate)

    builder.fetch(timeline.wall())

    assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S


def test_the_default_ledger_lived_under_the_bots_own_data_dir(tmp_path: Path, monkeypatch):
    """A candidate boots with its own data dir, so a ledger under the data dir
    is a ledger the live bot never sees. Built the way the app builds it (no
    ``rate_ledger_dir``), two builders with different data dirs must still
    share a window; the directory comes from the environment, which the suite
    points at a scratch directory so no test touches the live bot's."""
    shared = tmp_path / "shared"
    monkeypatch.setenv("TBOT_CHAIN_RATE_DIR", str(shared))
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    readers = []
    for name in ("live", "candidate"):
        readers.append(TimedReader(timeline, listing_pages=[rows],
                                   answers=answers, stock=_stock()))
        b = WebullChainBuilder(
            readers[-1], tmp_path / name, budget_s=600.0, clock=timeline,
            wall_clock=timeline.wall)
        timeline.t += 10.0
        with contextlib.suppress(SourceNotDue):
            b.fetch(timeline.wall())

    assert (shared / "option_snapshot.json").exists()
    assert not (tmp_path / "live" / "option_snapshot.json").exists()
    assert _max_in_any_window(
        readers[0].snapshot_at + readers[1].snapshot_at
    ) <= SNAPSHOT_REQUESTS_PER_60S


# ================================================== round 2: the ledger's failure modes
# The shared request ledger was added so a second process on the key sees what
# the first one spent. Its degraded modes were not proved, and one of them
# removed the cap altogether. Everything below is about the one hard
# requirement: THIS process never exceeds its own cap, whatever any file does.
import errno  # noqa: E402
import fcntl  # noqa: E402
import inspect  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from tbot.data import webull_chain, webull_quotes  # noqa: E402
from tbot.data.webull_chain import _RollingRequestLimiter  # noqa: E402


def _burst(limiter: _RollingRequestLimiter, at: dt.datetime) -> list[dt.datetime]:
    """Send as the builder does: ask ``remaining`` before each request, record
    each one; stops when the limiter says the window is spent."""
    sent = []
    while limiter.remaining(at) > 0 and len(sent) < 1000:
        limiter.record(at)
        sent.append(at)
    return sent


def _widest_window(times: list[dt.datetime], window_s: float = 60.0) -> int:
    return _max_in_any_window([t.timestamp() for t in times], window_s)


def _refuse_every_write(monkeypatch) -> None:
    """A full disk: the ledger can be read, and nothing can be written to it."""
    def _no_space(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(webull_chain.tempfile, "mkstemp", _no_space)


def test_a_ledger_that_could_be_read_but_not_written_lifted_the_cap(
    tmp_path: Path, monkeypatch,
):
    """Round-2 blocker B1. ``_absorb_ledger`` REPLACED the in-memory list with
    the file's contents on every ``remaining``. When the file could be read but
    not written (a full disk, a read-only directory) a send was kept only in
    memory, the next ``remaining`` re-read the old file over it and forgot it,
    and once the file's own entries aged out the count was 0 on every call:
    600 requests in 22 s against a cap of 48. A send this process made is
    counted until it leaves the 60 s window, whatever happens to any file."""
    path = tmp_path / "rate" / "option_snapshot.json"
    limiter = _RollingRequestLimiter(48, path)
    limiter.record(NOW - dt.timedelta(seconds=300))  # the file now exists and reads fine
    assert path.exists()
    _refuse_every_write(monkeypatch)

    sent = []
    for burst_at in range(3):
        sent += _burst(limiter, NOW + dt.timedelta(seconds=10 * burst_at))

    assert _widest_window(sent) <= 48, (
        f"{_widest_window(sent)} requests inside one 60 s window with a cap "
        f"of 48 (vendor limit {PRODUCTION_LIMIT}): a ledger that could be "
        "read but not written lifted the cap")


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_read_only_ledger_directory_lifted_the_cap(tmp_path: Path):
    """The same blocker reached the other way: the directory really is
    read-only (mode r-x) while the file inside it still reads."""
    rate = tmp_path / "rate"
    rate.mkdir()
    path = rate / "option_snapshot.json"
    limiter = _RollingRequestLimiter(48, path)
    limiter.record(NOW - dt.timedelta(seconds=300))
    rate.chmod(0o500)
    try:
        sent = []
        for burst_at in range(3):
            sent += _burst(limiter, NOW + dt.timedelta(seconds=10 * burst_at))
    finally:
        rate.chmod(0o700)

    assert _widest_window(sent) <= 48


def test_another_process_with_an_older_clock_erased_this_ones_sends(tmp_path: Path):
    """Round-2 blocker B1b. Process A sends 48 at T. Process B (a replay, a
    fake clock, a measurement script pointed at the default directory) records
    one request stamped T - 1 h. B pruned the file by ITS 'now' and the file
    then replaced A's memory: A found its window empty and sent 48 more (96
    inside a minute). Neither A's own memory nor the file a third process
    reads may lose A's sends."""
    path = tmp_path / "rate" / "option_snapshot.json"
    a = _RollingRequestLimiter(48, path)
    b = _RollingRequestLimiter(48, path)
    third = _RollingRequestLimiter(48, path)

    sent_by_a = _burst(a, NOW)
    assert len(sent_by_a) == 48
    b.record(NOW - dt.timedelta(hours=1))

    later = NOW + dt.timedelta(seconds=1)
    assert a.remaining(later) == 0, "A forgot its own sends after B wrote"
    assert third.remaining(later) == 0, (
        "B's older clock pruned A's sends out of the file for everyone else")
    assert _burst(a, later) == []


def test_a_process_counted_its_own_sends_twice_and_stopped_early(tmp_path: Path):
    """The cost of the fix, bounded: the file holds this process's own sends
    too, and counting them from both places would halve the cap (24 sends,
    then 'spent'). Own sends are recognised by their writer and counted once;
    another writer's identical timestamp is still counted."""
    path = tmp_path / "rate" / "option_snapshot.json"
    solo = _RollingRequestLimiter(48, path)
    assert len(_burst(solo, NOW)) == 48

    a = _RollingRequestLimiter(48, path)
    assert a.remaining(NOW) == 0  # solo's 48, in the file, are another writer's

    one = _RollingRequestLimiter(48, tmp_path / "rate" / "two.json")
    two = _RollingRequestLimiter(48, tmp_path / "rate" / "two.json")
    one.record(NOW)
    two.record(NOW)  # the very same instant, a different writer
    assert one.remaining(NOW) == 46
    assert two.remaining(NOW) == 46


def test_a_held_rate_lock_stopped_the_trading_cycle(tmp_path: Path):
    """Round-2 N1. ``fcntl.flock(LOCK_EX)`` blocks without limit; a process
    that stops while holding the ledger lock (bot_guard SIGSTOPs test
    processes) would freeze the trading cycle on its next request. A limit is
    honoured by not asking, never by waiting (CLAUDE.md, the Crawl-delay
    incident): with the lock held elsewhere a send is still counted, from this
    process's own memory, and the call returns at once."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    holder = open(path.with_suffix(".lock"), "a")  # noqa: SIM115 - held on purpose
    fcntl.flock(holder, fcntl.LOCK_EX)
    limiter = _RollingRequestLimiter(48, path)
    outcome: dict = {}

    def cycle():
        started = time.monotonic()
        sent = _burst(limiter, NOW)
        outcome["took"] = time.monotonic() - started
        outcome["sent"] = len(sent)

    worker = threading.Thread(target=cycle, daemon=True)
    try:
        worker.start()
        worker.join(timeout=10.0)
        assert not worker.is_alive(), (
            "the trading cycle was blocked on a lock another process held")
        assert outcome["took"] < 2.0
        assert outcome["sent"] == 48, "a held lock lifted or lowered the cap"
        assert limiter.remaining(NOW) == 0
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()
        worker.join(timeout=10.0)


def test_a_write_skipped_under_a_held_lock_was_never_shared_afterwards(tmp_path: Path):
    """A send whose write was skipped (lock held) must reach the file once the
    lock is free: the next write carries every live own send, so a second
    process sees them after that."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    holder = open(path.with_suffix(".lock"), "a")  # noqa: SIM115
    fcntl.flock(holder, fcntl.LOCK_EX)
    limiter = _RollingRequestLimiter(48, path)

    def five_sends():
        for _ in range(5):
            limiter.record(NOW)

    worker = threading.Thread(target=five_sends, daemon=True)
    try:
        worker.start()
        worker.join(timeout=10.0)
        assert not worker.is_alive(), "record() waited on a lock held elsewhere"
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()
        worker.join(timeout=10.0)
    limiter.record(NOW)

    other = _RollingRequestLimiter(48, path)
    assert other.remaining(NOW) == 48 - 6


def test_the_suite_wrote_rate_stamps_into_the_live_directory():
    """Round-2 N3. ``~/.trading-bot/webull-rate/`` on the machine the live
    paper bot runs on held fake-clock stamps from test runs. The suite's
    isolation fixture (conftest) must point every test at a scratch directory;
    remove it and this fails."""
    live = (Path.home() / ".trading-bot" / "webull-rate").resolve()
    env = os.environ.get(webull_chain.RATE_LEDGER_ENV)
    assert env, "no test isolation for the request ledger: TBOT_CHAIN_RATE_DIR is unset"
    chosen = Path(env).resolve()
    assert chosen != live and live not in chosen.parents
    assert (Path.home() / ".trading-bot").resolve() not in chosen.parents
    default = webull_chain._default_rate_ledger_dir()
    assert default is not None and default.resolve() == chosen


def test_the_snapshot_cap_docstring_stated_a_cooldown_the_code_never_had():
    """Round-2 N2. The constant's docstring promised 'a 429 costs a 120 s
    cooldown (design D4)'; D4 was never implemented, and the reader's breaker
    opens for ``BREAKER_COOLDOWN_S`` (900 s)."""
    source = inspect.getsource(webull_chain)
    start = source.index("SNAPSHOT_REQUESTS_PER_60S = ")
    doc = source[start:source.index("LISTING_REQUESTS_PER_60S = ")]
    assert "120 s cooldown" not in doc
    assert re.search(rf"\b{int(webull_quotes.BREAKER_COOLDOWN_S)} s\b", doc), (
        "the docstring does not state the reader's real breaker cooldown")


def test_a_ledger_emptied_under_a_reader_made_it_forget_what_it_had_seen(tmp_path: Path):
    """The file is other processes' to rewrite (a cleanup, a corrupt-file
    reset, a writer whose clock disagrees). What this process has already seen
    another writer send stays counted until it ages out; the vendor has not
    forgotten it because a file did."""
    path = tmp_path / "rate" / "option_snapshot.json"
    other = _RollingRequestLimiter(48, path)
    _burst(other, NOW)
    me = _RollingRequestLimiter(48, path)
    assert me.remaining(NOW) == 0

    path.write_text("[]")

    assert me.remaining(NOW + dt.timedelta(seconds=5)) == 0
    assert me.remaining(NOW + dt.timedelta(seconds=61)) == 48


# ============================================================ the live default, behaviourally
def test_the_real_limiter_defaulted_to_240_and_refused_the_241st(
    tmp_path: Path,
):
    """Operator decisions, 27/28 Oct 2026 (60) and 17 Nov 2026 (240): proved directly on the
    real ``_RollingRequestLimiter`` object -- no fake reader, no builder, no mock -- that a
    rolling 60 s window admits exactly :data:`webull_chain.SNAPSHOT_REQUESTS_PER_60S` (240, 80
    percent of the documented 300; see that constant's own docstring for the operator's words)
    and refuses the next one until the window rolls. Mutation-proof: pass 239 or 241 in place
    of the constant and this fails both ways -- 239 stops one request short of the cap the
    constant actually holds, and 241 lets one more through than the cap allows."""
    path = tmp_path / "rate" / "option_snapshot.json"
    limiter = _RollingRequestLimiter(SNAPSHOT_REQUESTS_PER_60S, path)

    sent = _burst(limiter, NOW)

    assert len(sent) == SNAPSHOT_REQUESTS_PER_60S == 240, (
        f"the real limiter, built at the module's own live default, allowed "
        f"{len(sent)} requests in one rolling window, not 240")
    assert limiter.remaining(NOW) == 0, (
        "a 241st request was allowed inside the same rolling 60 s window")

    reopened = limiter.remaining(NOW + dt.timedelta(seconds=61))
    assert reopened == SNAPSHOT_REQUESTS_PER_60S, (
        f"the window reopened to {reopened}, not the full {SNAPSHOT_REQUESTS_PER_60S}, "
        "once the burst aged past 60 s")


# ========================================================= BUDGET-GROWTH
# 3 Nov 2026, after-close (docs/audit/research/webull-chain-timeout-2026-11-03.md):
# the hot band measured in production that day ran 495-541 symbols (25-27
# batches of SYMBOLS_PER_REQUEST), well past the 21-batch figure BUDGET_S was
# originally sized against (24 Sep 2026, WB-2 verifier round 4). The exact
# incident is not reproduced end-to-end here: a fixture wide enough to hit
# today's batch count also triggers the builder's cold-start IV probe and its
# parity sanity check, both unrelated to BUDGET_S, and a test that trips one
# of those while meaning to test the wall-clock budget would pass or fail for
# the wrong reason. `test_the_wall_clock_still_cut_the_sweep_at_the_sandbox_
# six_seconds` above already proves the real mechanism (BUDGET_S bounds how
# many requests a sweep completes); this guards only the shipped constant.


def test_budget_s_is_the_documented_ten_seconds():
    """Written out, not read from the constant (this file's own convention):
    catches a silent drift either direction -- back to the stale 9.0, or past
    the 10.0 ceiling :data:`BUDGET_S`'s docstring derives from the 15 s
    ingest budget and the news stage's guaranteed 5 s."""
    assert BUDGET_S == 10.0
