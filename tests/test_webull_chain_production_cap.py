"""Build group WO-E (design ``docs/audit/DESIGN-webull-only-2026-09-27.md``
section 5.4): the option-snapshot and option-contract-list request caps move
from the sandbox-sized 24 per 60 s to 48 per 60 s (80% of the confirmed
production limit of 60 per 60 s per ``app_key`` per endpoint,
``docs/audit/webull-rate-limits-2026-09-27.md``), and ``BUDGET_S`` is
re-derived so the chain and the news stage still fit the 15 s ingest budget.

A 429 costs a 120 s cooldown (design D4), so the ceiling is never touched: the
tests below prove the cap, the 60 s window in REAL time, and the budget
arithmetic, and every one is named after the mistake it guards.

Everything here runs against a fake reader satisfying
:class:`~tbot.data.webull_chain.ChainReader` and a fake monotonic clock -- no
network, no credentialed SDK, nothing that can place an order.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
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

# The confirmed production limit (docs/audit/webull-rate-limits-2026-09-27.md,
# quoting developer.webull.com/apis/docs/rate-limits: 60/60s per app_key per
# endpoint for both option endpoints).
PRODUCTION_LIMIT = 60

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


def _wide_hot_book(expiries: int = 14):
    """A book whose hot band needs far more than 48 batches, so only the
    rate limit (not the band) can stop a cycle."""
    rows, answers = [], {}
    for i in range(expiries):
        expiry = NOW.date() + dt.timedelta(days=3 + 3 * i)
        for strike in range(50, 651):
            sym = f"TSLA{expiry:%y%m%d}C00{strike * 1000:06d}"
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


# ============================================================ the constants
def test_the_snapshot_cap_stayed_at_the_sandbox_figure_in_production():
    """The live log of 2026-09-28: every in-session cycle said 'option-snapshot
    endpoint's rolling 60s rate limit spent; 2-3 of 6 batches left unasked',
    because the cap was sized for the 30/60 s SANDBOX while production
    allows 60/60 s. 48 = 80% of 60: the margin the sandbox figure (24/30)
    already kept, and never the ceiling itself."""
    assert SNAPSHOT_REQUESTS_PER_60S == 48
    assert SNAPSHOT_REQUESTS_PER_60S <= 0.8 * PRODUCTION_LIMIT


def test_the_listing_cap_stayed_at_the_sandbox_figure_in_production():
    """The contract-list endpoint has the same confirmed 60/60 s and its own
    counter; the design keeps both caps at the same 80% margin."""
    assert LISTING_REQUESTS_PER_60S == 48
    assert LISTING_REQUESTS_PER_60S <= 0.8 * PRODUCTION_LIMIT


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


def test_the_wall_clock_still_cut_the_sweep_at_the_sandbox_six_seconds():
    """The other direction: the raised cap is worth nothing if the wall clock
    still cuts the sweep at 6 s. At the venue's worst measured latency
    (0.231 s per request) 6 s fits 25 requests; the 48 the cap now allows
    need about 11 s, and the design settles on 9 s as the most the ingest
    arithmetic (E1) can afford."""
    assert BUDGET_S == 9.0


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
    9 s budget and 48 requests it does not. Cycle 1 spends 8 s before its
    burst (a slow stock snapshot) so 48 requests land at real t=8.0-8.5 but
    are recorded at t=0; cycle 2, at t=60, then finds the window empty and
    sends 48 more at t=60-60.5 -- 96 requests inside the 60 s from t=8.0.
    The window that matters is measured in real time."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock(), first_stock_delay_s=8.0)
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
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock(), first_stock_delay_s=8.0)
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=BUDGET_S, clock=timeline,
        wall_clock=timeline.wall)

    builder.fetch(timeline.wall())
    first_burst = len(reader.snapshot_at)

    timeline.t = 60.0
    builder.fetch(timeline.wall())
    assert len(reader.snapshot_at) == first_burst, (
        "requests went out while the first burst was still inside 60 s")

    timeline.t = 70.0  # the whole burst (t=8.0-8.5) is now over 60 s old
    builder.fetch(timeline.wall())
    assert len(reader.snapshot_at) > first_burst, (
        "the window never reopened: the cap became a lifetime limit")
    assert _max_in_any_window(reader.snapshot_at) <= SNAPSHOT_REQUESTS_PER_60S


def test_a_listing_page_late_in_a_slow_cycle_was_counted_at_the_cycle_start(
    tmp_path: Path,
):
    """The same skew on the contract-list endpoint. Page 1 takes 8 s; the
    other pages of the cycle go out at t=8.0-8.5 but were recorded at t=0, so
    a cycle at t=60 saw an empty window and paged 48 more."""
    pages = [[_raw(f"TSLA261020C00{100 + i:03d}000")] for i in range(200)]
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=pages, stock=_stock(),
                         first_list_delay_s=8.0)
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
