"""F2.1 (design ``docs/audit/DESIGN-followups-2026-09-24.md``): warm rows and
cached deltas are retained by ARRIVAL age, while every row this builder
serves still carries its true VENDOR age.

Source: the WB-2 verifier's P1 and P2, carried forward as WB-4's N9.
``WARM_MAX_AGE_S`` and ``DELTA_CACHE_MAX_AGE_S`` were measured against the
vendor's own ``quote_time`` rather than against when this process actually
fetched the row. On a delayed feed every row arrives already 901-915s old
(the vendor's own declared 15-minute staleness), so:

- the warm cache was pruned on the very cycle it was fetched, leaving the
  assembled book hot rows only (GEX 43% off, the flip $7.38 off);
- a cached vendor delta was already "too old" to trust the instant it was
  cached, so selection fell back to the flat :data:`~tbot.data.webull_chain.
  COLD_IV` estimate on the very next cycle -- and for a contract whose true
  delta is inside the hot band but whose flat estimate is not, that
  contract was never asked about again (11 of 350 trade-band contracts,
  WB-2 verifier's measured figure).

The architect's 2026-09-24 decision: retention is by arrival, honesty is by
the vendor stamp, and coverage is judged against the tradeable band, not
only the selected one. Every test below is named after the mistake it
guards, and is written against
:mod:`tbot.data.webull_chain`'s own private helpers -- the same convention
``tests/test_webull_chain_builder.py`` already uses (its own ``_median_ts``
import) -- never against a real network call or the credentialed SDK.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging

import pytest

from tbot.compute.greeks import bs_delta
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import OptionQuote
from tbot.data.webull_chain import (
    COLD_IV,
    DELTA_CACHE_MAX_AGE_S,
    ListingRow,
    StockPrint,
    WebullChainBuilder,
    _estimate_delta,
    _stamped,
)

NOW = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)
EXPIRY = dt.date(2026, 10, 20)  # 26 days out: inside both hot (<=45) and warm (<=60) DTE bands


# --------------------------------------------------------------- fixtures
@dataclasses.dataclass(slots=True)
class _Answer:
    """A fake :class:`~tbot.data.webull_chain.VendorQuote`. Structural only,
    exactly like ``tests/test_webull_chain_builder.py``'s own ``VendorAnswer``
    -- it satisfies the protocol by shape without importing anything
    credentialed."""

    quote: OptionQuote
    quote_time: dt.datetime | None
    delay_minutes: float | None = None


def _quote(occ: str, strike: float, *, right: str = "C",
          delta: float = 0.50) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=EXPIRY, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=1.0, ask_size=1.0, last=1.00, volume=10.0,
        open_interest=50.0, iv=0.50, delta=delta, gamma=0.01, theta=-0.01,
        vega=0.05, volume_known=True, open_interest_known=True, iv_known=True,
        vega_known=True,
    )


def _answer(occ: str, strike: float, *, quote_time: dt.datetime | None,
           delta: float = 0.50, delay_minutes: float | None = None) -> _Answer:
    return _Answer(_quote(occ, strike, delta=delta), quote_time, delay_minutes)


def _raw(occ_symbol: str, *, root_symbol: str = "TSLA",
        def_type: str = "STANDARD", multiplier: float = 100,
        status: str = "LISTING") -> dict:
    return {"symbol": occ_symbol, "root_symbol": root_symbol,
            "def_type": def_type, "multiplier": multiplier, "status": status}


def _sym(strike: float, *, right: str = "C") -> str:
    return f"TSLA{EXPIRY:%y%m%d}{right}00{int(strike * 1000):06d}"


class _FakeReader:
    """A minimal :class:`~tbot.data.webull_chain.ChainReader`, built only for
    the scenarios below -- never a real network call, never the credentialed
    SDK."""

    def __init__(self, *, listing_pages=None, answers=None, stock=None,
                breaker: str | None = None):
        self.listing_pages = listing_pages or []
        self.answers = dict(answers or {})
        self.stock = stock
        self.breaker = breaker
        self.snapshot_calls: list[list[str]] = []
        self.list_calls: list[str | None] = []

    def snapshot(self, symbols):
        self.snapshot_calls.append(list(symbols))
        out = {}
        for s in symbols:
            a = self.answers.get(s)
            if a is not None:
                out[s] = a
        return out

    def list_contracts(self, underlying, pagination_key):
        self.list_calls.append(pagination_key)
        idx = 0 if pagination_key is None else int(pagination_key)
        if idx >= len(self.listing_pages):
            return ([], None)
        rows = self.listing_pages[idx]
        next_key = str(idx + 1) if idx + 1 < len(self.listing_pages) else None
        return (rows, next_key)

    def stock_snapshot(self, symbol):
        return self.stock

    def breaker_reason(self):
        return self.breaker


def _builder(reader: _FakeReader, tmp_path, **kw) -> WebullChainBuilder:
    kw.setdefault("wall_clock", lambda: NOW)
    return WebullChainBuilder(reader, tmp_path, **kw)


# ============================================================ F2.1: warm cache retention
def test_a_delayed_feed_pruned_the_warm_sweep_on_the_cycle_it_arrived(tmp_path):
    """WB-2 verifier P1. ``WARM_MAX_AGE_S`` (900s) was measured against the
    vendor's own ``quote_time``. On a delayed feed every row arrives already
    901-915s old, so the OLD code pruned the whole warm cache on the very
    cycle it was fetched -- the assembled book was hot rows only.

    Mutation: reverting :meth:`WebullChainBuilder._prune_warm_cache` to age a
    stamped row by ``ans.quote_time`` (the pre-F2.1 code) makes this fail,
    because a row fetched THIS cycle, with a vendor stamp already 905s old,
    would be pruned on sight."""
    reader = _FakeReader()
    builder = _builder(reader, tmp_path)  # default warm_max_age_s = WARM_MAX_AGE_S (900s)

    sym = _sym(150.0)
    delayed_stamp = NOW - dt.timedelta(seconds=905)  # a 15-min-delayed feed's own declared staleness
    builder._warm_cache[sym] = _answer(sym, 150.0, quote_time=delayed_stamp)
    builder._warm_received_at[sym] = NOW  # fetched THIS cycle

    builder._prune_warm_cache(frozenset({sym}), NOW)

    assert sym in builder._warm_cache, (
        "a row fetched this very cycle was pruned because the vendor's own "
        "905s-old stamp exceeded WARM_MAX_AGE_S -- retention must be judged "
        "by when WE fetched the row, not by the vendor's declared staleness")


def test_a_real_time_feed_changed_behaviour_under_arrival_ageing(tmp_path):
    """Design decision: 'on a real-time feed, arrival age and vendor age
    differ by about the fetch latency, so nothing moves.' Away from the
    exact ``WARM_MAX_AGE_S`` boundary, arrival ageing must reach the same
    prune/keep decision vendor-stamp ageing always did (the ``stale_sym``
    case below): a genuinely old row is still dropped. AT the boundary,
    arrival ageing must extend the full retention window from the fetch
    instant rather than cutting it short by the vendor's own small
    processing latency (the ``boundary_sym`` case).

    Mutation: reverting to vendor-stamp ageing makes ``boundary_sym`` --
    fetched 899s ago, 2s of real-time latency older at the vendor -- get
    pruned (901s > 900), which this test catches; ``stale_sym`` is pruned
    either way, proving the fix changes nothing for a row nowhere near the
    boundary."""
    reader = _FakeReader()
    builder = _builder(reader, tmp_path, warm_max_age_s=900.0)
    fetch_latency_s = 2.0  # a realistic real-time round trip

    boundary_sym = _sym(150.0)
    stale_sym = _sym(160.0)

    builder._warm_cache[boundary_sym] = _answer(
        boundary_sym, 150.0,
        quote_time=NOW - dt.timedelta(seconds=899 + fetch_latency_s))
    builder._warm_received_at[boundary_sym] = NOW - dt.timedelta(seconds=899)

    builder._warm_cache[stale_sym] = _answer(
        stale_sym, 160.0,
        quote_time=NOW - dt.timedelta(seconds=1000 + fetch_latency_s))
    builder._warm_received_at[stale_sym] = NOW - dt.timedelta(seconds=1000)

    builder._prune_warm_cache(frozenset({boundary_sym, stale_sym}), NOW)

    assert boundary_sym in builder._warm_cache, (
        "a row fetched 899s ago (inside the 900s retention window) was "
        "pruned because the vendor's stamp -- 2s older, real-time latency "
        "only -- pushed it past the boundary; retention must track the "
        "fetch instant, not the vendor's own tiny processing delay")
    assert stale_sym not in builder._warm_cache, (
        "a row fetched 1000s ago, well past WARM_MAX_AGE_S either way, was "
        "kept -- arrival ageing must still prune a genuinely stale row on a "
        "real-time feed exactly as vendor-stamp ageing always did")


# ================================================== F2.1: cached-delta retention
def test_a_delayed_feed_left_trade_band_contracts_never_asked(tmp_path):
    """WB-2 verifier P2. ``DELTA_CACHE_MAX_AGE_S`` (600s) was also measured
    against the vendor's own stamp, so on a delayed feed a cached delta was
    already 'too old' to trust the instant it was cached, and selection fell
    back to the flat :data:`COLD_IV` estimate on the very next cycle. For a
    contract whose flat estimate misses the hot band while its true delta
    does not, that contract is never selected -- and so never asked about --
    again (CLAUDE.md, 'rank only what you can buy').

    Mutation: reverting :meth:`WebullChainBuilder._learn_deltas` to date a
    cached delta by ``ans.quote_time`` makes this fail: the 905s-old vendor
    stamp plus the 300s between cycles (1,205s total) is already past the
    600s cutoff, so the second cycle would fall back to the flat estimate,
    which this scenario has verified misses the hot band."""
    reader = _FakeReader()
    builder = _builder(reader, tmp_path)
    band = builder._band

    # Strike 143, 26 days out: the flat-COLD_IV estimate undershoots the hot
    # band's floor (0.06) -- VERIFIED below, not assumed -- while the
    # vendor's real, observed delta for the same contract sits comfortably
    # inside it.
    strike = 143.0
    t = years_to_expiry(NOW, EXPIRY)
    cold_estimate = bs_delta(100.0, strike, t, COLD_IV, "C")
    assert cold_estimate < band.hot_delta_min, (
        "this scenario needs a strike whose flat COLD_IV estimate falls "
        f"below the hot floor; the flat estimate was {cold_estimate:.4f}")

    sym = _sym(strike)
    row = ListingRow(occ_symbol=sym, root="TSLA", expiry=EXPIRY, right="C",
                     strike=strike)
    true_delta = 0.065
    assert band.hot_delta_min <= true_delta <= band.hot_delta_max

    # Cycle 1 (t0): the vendor answers with a stamp already 905s old (a
    # 15-minute declared delay's own staleness), observed on the WARM pass,
    # fetched (arriving) at t0.
    t0 = NOW
    answer = _answer(sym, strike, quote_time=t0 - dt.timedelta(seconds=905),
                     delta=true_delta)
    builder._learn_deltas({sym: answer}, received_at={sym: t0}, now=t0)

    # Cycle 2, 300s later: well inside DELTA_CACHE_MAX_AGE_S (600s) measured
    # from the FETCH instant (t0), but the vendor's own stamp is already
    # 905 + 300 = 1,205s old -- past the 600s cutoff measured the old way.
    t1 = t0 + dt.timedelta(seconds=300)
    estimate = _estimate_delta(row, ref_spot=100.0, now=t1,
                               last_delta=builder._last_delta,
                               atm_iv_by_expiry={})
    assert estimate == pytest.approx(true_delta), (
        f"the cached vendor delta ({true_delta}) was not trusted 300s after "
        f"it was FETCHED ({estimate!r} was used instead) -- retention must "
        "be judged from the fetch instant, not the vendor's own, "
        "already-delayed stamp")
    assert band.hot_delta_min <= estimate <= band.hot_delta_max, (
        "the contract's true delta is inside the hot band, but the "
        "estimate selection would actually use is not -- it would never be "
        "asked about again")


# ======================================================= F2.1: served honesty
def test_a_warm_row_was_served_younger_than_its_vendor_stamp(tmp_path):
    """Retention is judged by arrival (F2.1), but a SERVED row's age is
    never optimistic: it must always carry the vendor's own ``quote_time``,
    however long ago that was, regardless of when the cache last touched it.

    Mutation: a plausible wrong fix that also let the served row's age track
    the (fresher) arrival instant -- instead of only changing retention --
    would show a 905s-old row as though it had just been fetched. This test
    guards specifically against that: it exercises :func:`_stamped`, the one
    place a cached answer becomes a served :class:`~tbot.data.chain.
    OptionQuote`, which :meth:`WebullChainBuilder._prune_warm_cache` and
    :meth:`WebullChainBuilder._learn_deltas` (both changed by F2.1) never
    touch."""
    sym = _sym(150.0)
    vendor_stamp = NOW - dt.timedelta(seconds=905)
    answer = _answer(sym, 150.0, quote_time=vendor_stamp)

    served = _stamped(answer)

    assert served.quoted_at == vendor_stamp, (
        f"served quoted_at is {served.quoted_at!r}, not the vendor's own "
        f"{vendor_stamp!r} -- a row fetched this cycle must never be shown "
        "younger than its true, vendor-measured age")


# ============================================== F2.1: coverage against tradeable
def test_hot_coverage_counted_selected_not_tradeable(tmp_path):
    """The mistake: ``last_cycle_stats`` only ever reported ``hot_answered /
    hot_asked`` -- coverage against what THIS cycle's selection pass chose
    to ask about. A contract can be genuinely tradeable (its just-observed
    vendor delta sits inside the hot band) and still never have entered
    ``hot_asked``, because at SELECTION time, before this cycle's own
    answers arrived, only the flat COLD_IV estimate was available for it.
    ``hot_answered / hot_asked`` cannot see that gap: a never-selected
    contract sits on neither side of that fraction. ``tradeable`` /
    ``tradeable_answered`` (F2.1) can (CLAUDE.md, 'rank only what you can
    buy').

    Mutation: removing the ``tradeable``/``tradeable_answered`` computation
    makes this fail outright (the keys are absent/zero). Reverting
    :meth:`WebullChainBuilder._tradeable_band` to reuse the freshness-gated
    :data:`~tbot.data.webull_chain.DELTA_CACHE_MAX_AGE_S` the way ordinary
    selection does is a *different*, narrower defect that this first
    end-to-end scenario alone cannot catch: every answer above is fetched
    2s ago, so nothing here is old enough for the two gates to disagree.
    The second scenario below, appended for exactly that reason, seeds a
    cached delta directly past :data:`DELTA_CACHE_MAX_AGE_S` and calls
    :meth:`WebullChainBuilder._tradeable_band` on its own.

    That isolated seeding is still needed to pin the exact boundary (601s,
    one second past the gate), but the ungated read this test guards is NOT
    unreachable in an end-to-end cycle (round-1 FU-2 verifier N4, correcting
    this docstring's earlier claim that it was). :meth:`WebullChainBuilder.
    _prune_memory` does evict any ``_last_delta`` entry older than
    ``DELTA_CACHE_MAX_AGE_S`` early in the cycle -- but
    :meth:`WebullChainBuilder._learn_deltas` runs again later in that same
    cycle, over the warm cache, dating each entry by its own recorded
    *arrival* (F2.1) rather than by ``now``. On a delayed feed a warm row's
    arrival can be up to ``WARM_MAX_AGE_S`` (900s) old, well past
    ``DELTA_CACHE_MAX_AGE_S`` (600s), so this second ``_learn_deltas`` call
    re-inserts exactly the kind of 600-900s-old delta :meth:`_prune_memory`
    just evicted, and :meth:`_tradeable_band` -- which runs after it,
    reading ``_last_delta`` ungated -- sees it. The path is live in
    production; the isolated scenario below exists only to pin the boundary
    precisely, not because the ungated read is otherwise unreachable."""
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    t = years_to_expiry(NOW, EXPIRY)

    # Five ordinary near-the-money contracts: the COLD_IV estimate clearly
    # clears the hot band for all of them (verified inline), so a normal
    # cycle asks and answers every one on the HOT pass.
    rows, answers = [], {}
    hot_strikes = (96.0, 97.0, 98.0, 99.0, 100.0)
    for strike in hot_strikes:
        assert bs_delta(100.0, strike, t, COLD_IV, "C") >= 0.06
        sym = _sym(strike)
        rows.append(_raw(sym))
        answers[sym] = _answer(sym, strike,
                               quote_time=NOW - dt.timedelta(seconds=2),
                               delta=0.50)

    # The sixth: the same strike 143 as the retention test above. Its
    # COLD_IV estimate falls below the hot floor (verified inline), so it is
    # never a hot candidate -- but it IS inside the wider warm band
    # (>= 0.007), gets asked there, and the vendor answers with a TRUE delta
    # of 0.065, inside the hot band.
    warm_only_strike = 143.0
    cold_estimate = bs_delta(100.0, warm_only_strike, t, COLD_IV, "C")
    assert cold_estimate < 0.06, (
        "this scenario needs the sixth contract's flat estimate below the "
        f"hot floor; got {cold_estimate:.4f}")
    warm_only_sym = _sym(warm_only_strike)
    rows.append(_raw(warm_only_sym))
    answers[warm_only_sym] = _answer(
        warm_only_sym, warm_only_strike,
        quote_time=NOW - dt.timedelta(seconds=2), delta=0.065)

    reader = _FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None
    stats = builder.last_cycle_stats
    assert stats is not None

    assert warm_only_sym not in stats["hot_symbols"], (
        "the scenario needs the sixth contract answered on the WARM pass "
        "only, or this test proves nothing")
    assert stats["hot_asked"] == stats["hot_answered"] == len(hot_strikes), (
        f"hot coverage looked less than perfect before this test even "
        f"reaches its point: {stats!r}")
    assert stats["tradeable"] == len(hot_strikes) + 1, (
        "the tradeable band must include the sixth contract -- its "
        "just-observed vendor delta (0.065) is inside the hot band, even "
        f"though it was never hot-asked this cycle: {stats!r}")
    assert stats["tradeable_answered"] == len(hot_strikes), (
        "the sixth, genuinely tradeable contract must not be counted as "
        "answered -- it was answered on the WARM pass, never asked as HOT: "
        f"{stats!r}")

    # Second scenario, isolated from the fetch cycle above: a contract whose
    # cached vendor delta is 601s old -- past DELTA_CACHE_MAX_AGE_S (600s) --
    # but whose Black-Scholes fallback misses the hot band. A fresh builder,
    # so `_atm_iv_by_expiry` is empty and the fallback sigma is exactly
    # COLD_IV, matching `stale_cold_estimate` below.
    stale_reader = _FakeReader()
    stale_builder = _builder(stale_reader, tmp_path)
    band = stale_builder._band

    stale_strike = 144.0
    stale_cold_estimate = bs_delta(100.0, stale_strike, t, COLD_IV, "C")
    assert stale_cold_estimate < band.hot_delta_min, (
        "this scenario needs the stale contract's flat estimate below the "
        f"hot floor; got {stale_cold_estimate:.4f}")
    stale_true_delta = 0.065
    assert band.hot_delta_min <= stale_true_delta <= band.hot_delta_max

    stale_sym = _sym(stale_strike)
    stale_row = ListingRow(occ_symbol=stale_sym, root="TSLA", expiry=EXPIRY,
                           right="C", strike=stale_strike)
    stale_observed_at = NOW - dt.timedelta(seconds=DELTA_CACHE_MAX_AGE_S + 1)
    # Seeded directly, never through `fetch()`, only to pin the boundary at
    # exactly 601s past DELTA_CACHE_MAX_AGE_S. The ungated read this proves
    # is NOT otherwise unreachable: in a real cycle, `_learn_deltas` running
    # over the warm cache (see the docstring above) re-inserts entries in
    # exactly this age range, past what `_prune_memory` just evicted.
    stale_builder._last_delta[stale_sym] = (stale_true_delta, stale_observed_at)

    stale_tradeable = stale_builder._tradeable_band([stale_row], ref_spot=100.0,
                                                     now=NOW)
    assert stale_sym in stale_tradeable, (
        "a cached vendor delta 601s old -- past DELTA_CACHE_MAX_AGE_S -- was "
        "excluded from the tradeable band; _tradeable_band must judge "
        "tradeability on the best-ever-observed delta, never gated by "
        "DELTA_CACHE_MAX_AGE_S the way ordinary selection is")


# ===================================================== B1 (round-2, FU-2 verifier)
def test_the_tradeable_coverage_figure_was_computed_and_read_by_nobody(
        tmp_path, caplog):
    """FU-2 round-1 verifier, B1 (blocking): F2.1 computed ``last_cycle_
    stats["tradeable"]``/``["tradeable_answered"]`` and tested them, but
    nothing read the figure -- not the builder's own per-cycle log line, not
    the dashboard, not ``scripts/measure_webull_chain.py``. CLAUDE.md: "a
    component that is built, tested and never called is not a feature."

    The fix is the builder's own ``webull_chain: hot ... warm ...`` per-cycle
    ``log.info`` line, the one place every other coverage figure it reports
    already reaches an operator.

    Mutation: removing the ``tradeable %d/%d`` field from that log.info call
    makes this fail -- ``last_cycle_stats`` still has the figure, computed
    and correct, but the one reader this fix wires it to no longer prints
    it."""
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    t = years_to_expiry(NOW, EXPIRY)
    # At the money: the flat COLD_IV estimate clears the hot band (verified
    # inline, matching the same scenario in test_hot_coverage_counted_
    # selected_not_tradeable), so a normal cycle asks and answers it on the
    # HOT pass and the cycle ships a book.
    strike = 100.0
    assert bs_delta(100.0, strike, t, COLD_IV, "C") >= 0.06
    sym = _sym(strike)
    rows = [_raw(sym)]
    answers = {sym: _answer(sym, strike,
                            quote_time=NOW - dt.timedelta(seconds=2))}
    reader = _FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    with caplog.at_level(logging.INFO):
        snap = builder.fetch(NOW)
    assert snap is not None, "this scenario needs a shipped cycle, or it proves nothing"
    stats = builder.last_cycle_stats
    assert stats is not None
    assert stats["tradeable"] is not None and stats["tradeable_answered"] is not None, (
        "this scenario needs the tradeable figure actually computed, or it "
        "proves nothing")

    expected = f"tradeable {stats['tradeable_answered']}/{stats['tradeable']}"
    assert expected in caplog.text, (
        f"the builder's per-cycle log line never printed the tradeable "
        f"coverage figure ({expected!r} not found in: {caplog.text!r}) -- "
        "it is computed and tested, and nobody reads it")


def test_a_refused_cycle_reported_zero_tradeable_instead_of_unknown(tmp_path):
    """FU-2 round-1 verifier, N1: ``last_cycle_stats["tradeable"]`` and
    ``["tradeable_answered"]`` were initialised to ``0`` at the top of every
    cycle, and only ever overwritten once that cycle both computes them AND
    clears the hot-coverage floor. On a refused cycle (hot band asked
    nothing, or hot coverage below the floor), the figure is never
    computed, but the ``0`` initial value reads as "nothing is tradeable"
    -- CLAUDE.md, "unknown is not zero" -- when the truth is "not computed
    this cycle".

    Mutation: reverting the initial value from ``None`` back to ``0`` makes
    this fail."""
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    t = years_to_expiry(NOW, EXPIRY)

    # Strike 143 (same as the retention test above): its flat COLD_IV
    # estimate falls below the hot band's floor, so it is never a hot
    # candidate -- the whole listing here is this one contract, so
    # `asked_hot == 0` and the cycle is refused before `tradeable` is ever
    # computed.
    strike = 143.0
    cold_estimate = bs_delta(100.0, strike, t, COLD_IV, "C")
    band_check = WebullChainBuilder(_FakeReader(), tmp_path,
                                    wall_clock=lambda: NOW)._band
    assert cold_estimate < band_check.hot_delta_min, (
        "this scenario needs a strike whose flat estimate misses the hot "
        f"band; the flat estimate was {cold_estimate:.4f}")

    sym = _sym(strike)
    rows = [_raw(sym)]
    reader = _FakeReader(listing_pages=[rows], answers={}, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is None, (
        "this scenario needs a refused (asked_hot == 0) cycle, or it "
        "proves nothing")
    stats = builder.last_cycle_stats
    assert stats is not None
    assert stats["hot_asked"] == 0, (
        f"this scenario needs asked_hot == 0, got {stats!r}")
    assert stats["tradeable"] is None, (
        f"a refused cycle reported tradeable={stats['tradeable']!r}, not "
        "None -- unknown must never be reported as zero")
    assert stats["tradeable_answered"] is None, (
        f"a refused cycle reported tradeable_answered="
        f"{stats['tradeable_answered']!r}, not None")
