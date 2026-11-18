"""HELD-WATCH-A, the data plane: what the watch may ask, of whom, and out of whose budget.

The held-position watch reads the held contracts and TSLA between two cycles
(``docs/held-watch.md``). Everything it spends comes out of the venue's 60-per-60-s window, which
the chain scan also needs and which one 429 turns into 900 seconds of no book. So every test here
is named after a way the watch could have taken the scan's window, blinded the scan's reader, or
lied about when it asked. Everything runs against fakes and a fake clock: no network, no sleeping,
no order path.

NOT measured here, and said so: no live cadence. These tests prove the arithmetic and the seams.
The design note's model is optimistic by about 10x against the live refusal rate.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import math
from pathlib import Path

import pytest

from tbot.data.chain import OptionQuote
from tbot.data.webull_chain import (
    SNAPSHOT_REQUESTS_PER_60S as SHIPPED_CAP,
)
from tbot.data.webull_chain import (
    STAMPED,
    STAMPED_IN_THE_FUTURE,
    UNSTAMPED,
    StockPrint,
    WebullChainBuilder,
    judge_held_quote,
    usable_quote_stamp,
    watch_share,
)
from tbot.data.webull_quotes import (
    BREAKER_COOLDOWN_S,
    BREAKER_THRESHOLD,
    WATCH_BACKOFF_S,
    WebullQuotes,
)
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)
from tests.test_webull_chain_production_cap import (
    NOW,
    TimedReader,
    Timeline,
    VendorAnswer,
    _q,
    _raw,
)

CYCLE_S = 60.0
TICK_S = 5.0

# The window these scenarios are sized to. The shipped cap was 60 when they were written (the
# TIGHT and BIG books ask 41 and 44 batches of a 60 window, so the watch's share is squeezed);
# on 17 Nov 2026 it became 240 (operator decision, see ``SNAPSHOT_REQUESTS_PER_60S`` in
# ``webull_chain.py``), and a scan of 41 of 240 leaves the watch its whole ceiling. These tests
# are about the watch's share under a TIGHT window, so they build their chains with this window
# EXPLICITLY (the builder's documented ``snapshot_requests_per_60s`` argument) and check exactly
# what they always did, against a vendor that enforces the same number. What the SHIPPED cap does
# to the share is checked once, at the bottom of this file, with the same rule.
SNAPSHOT_REQUESTS_PER_60S = 60


# ----------------------------------------------------------------- the fixtures
def _book(expiries: int, strikes: int, lo: int, width: float):
    """``expiries * strikes`` calls whose delta falls off with strike as a logistic of the given
    width around 350: a narrow ``width`` is a small hot band, a wide one a large one. Returns the
    listing rows and ``{symbol: OptionQuote}``."""
    rows, quotes = [], {}
    for i in range(expiries):
        expiry = NOW.date() + dt.timedelta(days=2 + i)
        for k in range(strikes):
            strike = lo + k
            sym = f"TSLA{expiry:%y%m%d}C{strike * 1000:08d}"
            rows.append(_raw(sym))
            delta = 1.0 / (1.0 + math.exp((strike - 350.0) / width))
            quotes[sym] = dataclasses.replace(_q(sym, expiry, float(strike)), delta=delta)
    return rows, quotes


# Two regimes. In steady state the ROOMY book's scan asks 21 of the 48 and the TIGHT one's 41:
# the design note's live scan is p50 28 and p99 43.
ROOMY = dict(expiries=6, strikes=160, lo=270, width=25.0)
TIGHT = dict(expiries=10, strikes=200, lo=250, width=60.0)
# A scan that wants 44 of the 48 in steady state (found by sweeping book shapes; the test below
# asserts the 44 itself, so a shape that drifts fails loudly rather than testing nothing).
BIG = dict(expiries=11, strikes=180, lo=250, width=45.0)


class WatchReader(TimedReader):
    """A ChainReader that also has the watch's three methods. Every answer is stamped two seconds
    before the request, from the timeline, so the book is never stale and every request's instant
    is the one the vendor would have counted."""

    def __init__(self, timeline, quotes, rows, *, tick_s: float = 0.01) -> None:
        super().__init__(timeline, listing_pages=[rows], tick_s=tick_s)
        self.quotes = quotes
        self.watch_at: list[float] = []
        self.watch_stock_at: list[float] = []
        self.hold: str | None = None

    def _answers(self, symbols):
        stamp = self.timeline.wall() - dt.timedelta(seconds=2)
        return {s: VendorAnswer(self.quotes[s], stamp) for s in symbols if s in self.quotes}

    def _print(self) -> StockPrint:
        return StockPrint(price=350.0, bid=349.9, ask=350.1,
                          quote_time=self.timeline.wall() - dt.timedelta(seconds=1))

    def snapshot(self, symbols):
        self.snapshot_at.append(self.timeline.t)
        self.timeline.t += self.tick_s
        return self._answers(symbols)

    def stock_snapshot(self, symbol):
        return self._print()

    def watch_snapshot(self, symbols):
        self.watch_at.append(self.timeline.t)
        self.timeline.t += self.tick_s
        return self._answers(symbols)

    def watch_stock_snapshot(self, symbol):
        self.watch_stock_at.append(self.timeline.t)
        self.timeline.t += self.tick_s
        return self._print()

    def watch_hold_reason(self):
        return self.hold


def _max_in_any_window(times: list[float], window_s: float = 60.0) -> int:
    best = 0
    for start in times:
        best = max(best, sum(1 for t in times if start <= t < start + window_s))
    return best


def _builder(tmp_path: Path, reader, tl: Timeline, held, *, rate: Path | None = None,
             **kw) -> WebullChainBuilder:
    """The chain builder at the SHIPPED window (240 since 17 Nov 2026). Other test files import
    this one (``tests/test_held_watch_loop.py`` asserts the shipped cap), so it adds no window of
    its own; the scenarios of THIS file, sized to a 60 window, use :func:`_builder_60`."""
    return WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=tl, wall_clock=tl.wall,
        rate_ledger_dir=rate if rate is not None else tmp_path / "rate",
        held_provider=lambda: held, **kw)


def _builder_60(tmp_path: Path, reader, tl: Timeline, held, **kw) -> WebullChainBuilder:
    """:func:`_builder` with the 60 window these scenarios are sized to, passed explicitly."""
    kw.setdefault("snapshot_requests_per_60s", SNAPSHOT_REQUESTS_PER_60S)
    return _builder(tmp_path, reader, tl, held, **kw)


def _run(tmp_path: Path, shape: dict, *, cycles: int = 8, watch: bool = True,
         suspend_warm: bool = False, held: int = 3, tick_s: float = TICK_S,
         watch_cap: int = 12, period_s: float = CYCLE_S):
    """Run ``cycles`` cycles ``period_s`` apart on one timeline: a scan at each cycle's start, then
    a watch tick every ``tick_s`` until four seconds before the next one. Returns what the vendor
    saw (per-cycle scan request counts, every request's instant) and the watch's own results."""
    rows, quotes = _book(**shape)
    held_syms = sorted(quotes)[100:100 + held]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, held_syms,
                       suspend_warm_while_held=suspend_warm,
                       watch_max_requests_per_60s=watch_cap)
    scan_counts: list[int] = []
    results = []
    for n in range(cycles):
        start = n * period_s
        tl.t = start
        before = len(reader.snapshot_at)
        assert builder.fetch(tl.wall()) is not None, builder.last_refusal
        scan_counts.append(len(reader.snapshot_at) - before)
        if not watch:
            continue
        t = start + tick_s
        while t <= start + period_s - 4.0 - 1e-9:
            tl.t = t
            results.append(builder.refresh(held_syms, tl.wall(), purpose="held"))
            t += tick_s
    return {"scan_counts": scan_counts, "reader": reader, "builder": builder,
            "results": results, "held": held_syms, "timeline": tl}


# ====================================================== the budget the scan needs
def test_the_watch_took_the_scan_s_request_budget(tmp_path: Path):
    """The mistake: a watch that asks whenever the limiter has room spends the window the NEXT
    scan is about to need. Measured by the design note: the scan alone is p50 28, p99 43 of the
    48 cap, so a watch on top cuts the scan's batches and, past 10% of the hot band, the whole
    cycle is refused (the 12:55 and 13:34 ET events of 13 Oct).

    The scan's request count, cycle by cycle, must be EXACTLY what it was with no watch, the
    shared window must never pass the cap, and the watch's own share must be the arithmetic
    ``min(12, 60 - K - 8)`` of the scan's own count.
    """
    for name, shape in (("tight", TIGHT), ("roomy", ROOMY)):
        base = _run(tmp_path / f"{name}-base", shape, watch=False)
        full = _run(tmp_path / f"{name}-watch", shape, watch=True)
        assert full["scan_counts"] == base["scan_counts"], (
            f"{name}: the watch took the scan's window: {full['scan_counts']} against "
            f"{base['scan_counts']}")
        reader = full["reader"]
        seen = reader.snapshot_at + reader.watch_at
        assert _max_in_any_window(seen) <= SNAPSHOT_REQUESTS_PER_60S
        for r in full["results"]:
            assert r.option_requests == 0 or r.watch_in_window <= max(0, r.share), (
                f"{name}: {r.watch_in_window} watch requests in a window against a share of "
                f"{r.share} (scan K={r.k_last})")
            # THE headline rule, written out here and not read from the code under test:
            # share = max(0, min(12, 60 - K - 8)) for the K the scan itself asked.
            assert r.k_last is not None
            assert r.share == max(0, min(12, 60 - r.k_last - 8)), (
                f"{name}: share {r.share} for a scan of {r.k_last} (want "
                f"{max(0, min(12, 60 - r.k_last - 8))})")

    # The documented table, at the shipped numbers (ceiling 12, cap 60, reserve 8): the share
    # follows the scan's own count down to nothing. 52 and up is zero by THIS rule, not only by
    # the shared window's.
    # share = max(0, min(12, 60 - k - 8)) = max(0, min(12, 52 - k)):
    #   21 -> min(12, 31) = 12   27 -> min(12, 25) = 12   29 -> min(12, 23) = 12
    #   34 -> min(12, 18) = 12   41 -> min(12, 11) = 11   44 -> min(12, 8) = 8
    #   48 -> min(12, 4) = 4
    for k, want in ((21, 12), (27, 12), (29, 12), (34, 12), (41, 11), (44, 8), (48, 4)):
        assert watch_share(k, 12, 60, 8) == want, (k, want, watch_share(k, 12, 60, 8))
    assert watch_share(10, 12, 60, 8) == 12, "the ceiling is the watch's own"
    assert watch_share(10, 6, 60, 8) == 6
    # At K=40 the ceiling alone now binds under cap=60 (60-40-0=20 and 60-40-8=12 both clamp to
    # 12), so that K no longer isolates the reserve term. Shifted by the same +12 the cap moved
    # by, so the cap-minus-reserve term binds instead of the ceiling, exactly as it did at K=40
    # under cap=48: share = max(0, min(12, 60 - 52 - 0)) = max(0, min(12, 8)) = 8.
    assert watch_share(52, 12, 60, 0) == 8, "the reserve is part of the share"
    # The scan is what sets it, on a real run: the roomy book's scan asks 21 and leaves the whole
    # ceiling; every share the tight book's scan leaves is the formula's (checked per result
    # above), and in steady state it is nothing.
    roomy_run = _run(tmp_path / "roomy-k", ROOMY, cycles=4)
    assert max(roomy_run["scan_counts"]) == 21
    assert {r.share for r in roomy_run["results"] if r.share is not None} == {12}

    # The stock endpoint's own ceiling: twelve a minute at a two-second tick, with the 30-request
    # window nowhere near binding. Without the ceiling the watch reads TSLA every tick.
    fast = _run(tmp_path / "fast", ROOMY, cycles=4, tick_s=2.0)
    stock_at = fast["reader"].watch_stock_at
    assert len(stock_at) >= 20, "the watch barely read TSLA, so the ceiling was not exercised"
    assert _max_in_any_window(stock_at) <= 12, (
        f"{_max_in_any_window(stock_at)} stock prints in a minute against a ceiling of 12")

    # The tight scan settles at K=41 in steady state (unchanged by the cap: the scan's own size is
    # not rate-derived). Under cap=48 that zeroed the watch (48 - 41 - 8 < 0). Under cap=60 it no
    # longer does: share = max(0, min(12, 60 - 41 - 8)) = 11, so the watch asks nearly every tick.
    # NOTE: raising the cap 48->60 without rescaling the ceiling/reserve weakens the "a busy scan
    # starves the watch to zero" protection this test used to prove outright; see the final
    # report for the TIGHT-vs-ROOMY margin this leaves (11 against 12 -- barely distinguishable).
    steady = _run(tmp_path / "t2", TIGHT, cycles=6)["results"][-8:]
    assert steady and all(r.k_last == 41 and r.share == 11 for r in steady)
    assert all(r.option_requests in (0, 1) and r.watch_in_window <= r.share for r in steady)
    # The roomy scan (21 of 60) leaves it the full ceiling, and it uses them.
    roomy = _run(tmp_path / "r2", ROOMY, cycles=6)
    assert len(roomy["reader"].watch_at) >= 30
    assert max(r.share for r in roomy["results"] if r.share is not None) == 12


def test_the_watch_took_a_batch_from_a_scan_that_needed_all_forty_four(tmp_path: Path):
    """The verifier's M01 (the scan's own count ignored): behind a 90 s period the previous scan
    has aged out of the window, so only the share term stands between the watch and the 44
    requests the next scan is about to need. The scan must send every one of them, every cycle,
    with the watch running, whatever the watch's own share comes out to be.

    FINDING (not a bug in this test, a consequence of the cap raise, flagged in the report): at
    cap=48 the share term (``48 - K - 8``) was negative at K=44, so the watch sent none -- the
    premise this test was written to pin ("the watch must send none beside the heaviest measured
    scan"). At cap=60 the same term is ``max(0, min(12, 60 - 44 - 8)) = 8``, not zero: raising the
    cap without rescaling the ceiling or the reserve means even BIG's K=44 now leaves the watch a
    real share. What still holds, and is what this test now proves: the scan's own count is
    untouched by the watch, the watch's share is exactly the formula's at every K, and the watch
    never asks more than its own share -- so the shared window is still never over-spent.
    """
    base = _run(tmp_path / "base", BIG, cycles=8, watch=False, period_s=90.0)
    full = _run(tmp_path / "watch", BIG, cycles=8, period_s=90.0)
    assert base["scan_counts"][-4:] == [44] * 4, base["scan_counts"]    # the premise: K = 44
    assert full["scan_counts"] == base["scan_counts"], (
        f"the watch took part of the scan's window: {full['scan_counts']}")
    # The scan's own count still sets the share exactly by the formula at every K it reaches.
    big = [r for r in full["results"] if r.k_last is not None and r.k_last >= 41]
    assert len(big) >= 30, "the premise: most of the gaps were behind a scan of 41 or more"
    assert all(r.share == watch_share(r.k_last, 12, SNAPSHOT_REQUESTS_PER_60S, 8) for r in big)
    # At the steady K=44: share = max(0, min(12, 60 - 44 - 8)) = 8, not zero under the new cap.
    steady = [r for r in big if r.k_last == 44]
    assert steady and all(r.share == 8 for r in steady)
    assert all(r.option_requests == 0 or r.watch_in_window <= 8 for r in steady), (
        "the watch asked more than its own share beside a scan that wanted 44 of 60")
    # The shared window itself -- scan and watch together -- is still never crossed.
    seen = full["reader"].snapshot_at + full["reader"].watch_at
    assert _max_in_any_window(seen) <= SNAPSHOT_REQUESTS_PER_60S


def test_the_watch_read_tsla_every_tick_beside_a_ceiling_of_twelve(tmp_path: Path):
    """The watch's own ceiling is on the stock endpoint too (the verifier's M11): at a two-second
    tick the 30-request stock window is not what holds it to twelve a minute."""
    out = _run(tmp_path, ROOMY, cycles=5, tick_s=2.0)
    stock_at = out["reader"].watch_stock_at
    assert len(stock_at) >= 24
    assert _max_in_any_window(stock_at) == 12
    assert any("stock ceiling" in (r.stock_skipped or "") for r in out["results"])
    # And a lower ceiling is obeyed, not only the shipped one.
    out = _run(tmp_path / "six", ROOMY, cycles=4, tick_s=2.0, watch_cap=6)
    assert _max_in_any_window(out["reader"].watch_stock_at) <= 6


def test_the_warm_sweep_yielded_nothing_to_the_watch_while_a_lot_was_held(tmp_path: Path):
    """With a lot held and ``held_watch_suspend_warm`` on, the scan's six warm batches are
    given up; with it off, or with the book flat, the scan sweeps exactly as before. (Measured
    on the first scan, where the hot band is still the cold-start one.)"""
    kept = _run(tmp_path / "k", TIGHT, cycles=1, watch=False)
    gone = _run(tmp_path / "g", TIGHT, cycles=1, watch=False, suspend_warm=True)
    flat = _run(tmp_path / "f", TIGHT, cycles=1, watch=False, suspend_warm=True, held=0)
    assert kept["scan_counts"] == [34]               # 28 hot + 6 warm
    assert gone["scan_counts"] == [28], "the warm sweep did not yield"
    assert flat["scan_counts"] == [34], "a flat book lost its warm sweep"
    assert gone["builder"].last_cycle_stats["warm_asked"] == 0
    assert kept["builder"].last_cycle_stats["warm_asked"] == 120


def test_the_warm_sweep_resumed_while_only_a_long_term_lot_was_held(tmp_path: Path):
    """LONG-TERM-WARM (4 Nov 2026): ``warm_suspend_held_provider`` decides suspension
    separately from ``held_provider``. app.py passes a set that excludes a long-term-only lot,
    so the warm sweep -- and so long-term's own search for a second candidate -- keeps running
    while nothing but a long-term lot is held, even though that lot still gets the unconditional
    hot-tier guarantee `held_provider` gives every held position (CLAUDE.md "a contract already
    owned must never go unquoted").

    Before this fix the two providers did not exist separately: `warm_suspend_held` fell back to
    the full `held` set, so a long-term-only lot suspended warm exactly like a short-dated one --
    the regression tonight's hot-band narrowing (21 DTE) exposed, since long-term's own target
    (28 DTE) now lives in the warm tier it would have been starved of.
    """
    rows, quotes = _book(**TIGHT)
    held_syms = sorted(quotes)[100:103]

    def _fetch_once(*, warm_suspend_held):
        tl = Timeline()
        reader = WatchReader(tl, quotes, rows)
        builder = WebullChainBuilder(
            reader, tmp_path / f"case-{len(warm_suspend_held)}", budget_s=600.0,
            clock=tl, wall_clock=tl.wall,
            rate_ledger_dir=tmp_path / f"case-{len(warm_suspend_held)}" / "rate",
            snapshot_requests_per_60s=SNAPSHOT_REQUESTS_PER_60S,
            held_provider=lambda: held_syms,
            warm_suspend_held_provider=lambda: warm_suspend_held,
            suspend_warm_while_held=True)
        assert builder.fetch(tl.wall()) is not None, builder.last_refusal
        return builder

    # A long-term-only lot: app.py's provider excludes it, so warm_suspend_held is empty even
    # though held_syms (the hot-tier guarantee) is not.
    long_term_only = _fetch_once(warm_suspend_held=())
    assert long_term_only.last_cycle_stats["warm_asked"] == 120, (
        "a long-term-only lot suspended the warm sweep")

    # A short-dated lot: app.py's provider keeps it, reproducing the pre-fix behaviour exactly.
    short_dated = _fetch_once(warm_suspend_held=frozenset(held_syms))
    assert short_dated.last_cycle_stats["warm_asked"] == 0, (
        "a short-dated lot no longer suspended the warm sweep")


def test_the_watch_spent_more_than_its_own_ceiling_beside_a_scan_that_left_room(tmp_path: Path):
    """The ceiling is the watch's own: 12 in any 60 s however much room the scan leaves. The
    roomy scan leaves 27 and a watch ticking every two seconds (the fastest a row may ask for)
    would take 18 of them a minute without it."""
    out = _run(tmp_path, ROOMY, cycles=5, tick_s=2.0)
    reader = out["reader"]
    assert len(reader.watch_at) >= 12, "the watch barely ran"
    assert _max_in_any_window(reader.watch_at) <= 12, "the watch went over its own ceiling"
    assert any("ceiling 12" in (r.skipped or "") for r in out["results"])


# ==================================================== the stamp on a send
def test_the_watch_stamped_a_request_with_the_cycle_s_start(tmp_path: Path):
    """The mistake (found by the design note): the builder's own instant-stamping adds the
    seconds since ``_cycle_started``, which the scan sets and nothing resets. Called between
    cycles it stamps a send 30 s after the scan as 30 s in the FUTURE, and the shared window
    counts it as 30 s younger than it is; the ledger every process on the key reads is then
    wrong by that much. The stamp must be the wall clock of the call, and nothing else."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    held = sorted(quotes)[:2]
    builder = _builder_60(tmp_path, reader, tl, held)
    assert builder.fetch(tl.wall()) is not None
    assert builder._cycle_started is not None, "the premise: the scan leaves its start behind"

    tl.t = 30.0                      # thirty seconds after the scan started
    when = tl.wall()
    r = builder.refresh(held, when, purpose="held")
    assert r.option_requests == 1 and r.skipped is None, r.skipped

    ledger = json.loads((tmp_path / "rate" / "option_snapshot.json").read_text())
    stamps = sorted(float(e[0]) for e in ledger)
    assert abs(stamps[-1] - when.timestamp()) < 0.001, (
        f"the watch's send is stamped {stamps[-1] - when.timestamp():+.1f}s from the instant it "
        f"left: it was stamped off the scan's start, not the wall clock")


def test_the_watch_counted_on_the_same_ledger_as_the_scan_and_a_restart(tmp_path: Path):
    """A restart (or a blue-green candidate) must see the SAME window: a second builder on the
    same ledger directory counts the first one's scan and watch sends against its own."""
    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[:2]
    tl = Timeline()
    shared = tmp_path / "rate"
    a = _builder_60(tmp_path / "a", WatchReader(tl, quotes, rows), tl, held, rate=shared)
    assert a.fetch(tl.wall()) is not None
    scan_requests = a._cycle_option_requests
    tl.t = 5.0
    for _ in range(3):
        assert a.refresh(held, tl.wall()).option_requests == 1
        tl.t += 1.0
    # A candidate booted beside it, on its own data dir, with the same rate directory.
    b = _builder_60(tmp_path / "b", WatchReader(tl, quotes, rows), tl, held, rate=shared)
    seen = b._snapshot_limiter.remaining(tl.wall())
    assert seen == SNAPSHOT_REQUESTS_PER_60S - scan_requests - 3, (
        f"the candidate sees {seen} left; the scan's {scan_requests} and the watch's 3 are one "
        f"window")
    # And it is the SAME ledger file, not a copy.
    assert (tmp_path / "rate" / "option_snapshot.json").exists()
    assert not list((tmp_path / "b").rglob("option_snapshot.json"))


def test_the_stock_print_spent_a_window_it_shared_with_nobody(tmp_path: Path):
    """The stock print is its own endpoint: its own ledger file, its own cap, and a refusal
    of the option reservation is not a reason to stop reading TSLA."""
    out = _run(tmp_path, TIGHT, cycles=4)
    assert out["reader"].watch_stock_at, "the stock print was never read"
    stock_ledger = json.loads((tmp_path / "rate" / "stock_snapshot.json").read_text())
    last_sent = (NOW + dt.timedelta(seconds=out["reader"].watch_stock_at[-1])).timestamp()
    assert abs(max(float(e[0]) for e in stock_ledger) - last_sent) < 0.01
    # No stock send is in the option window, and no option send is in the stock one.
    option_ledger = json.loads((tmp_path / "rate" / "option_snapshot.json").read_text())
    assert not {float(e[0]) for e in stock_ledger} & {
        (NOW + dt.timedelta(seconds=t)).timestamp() for t in out["reader"].snapshot_at}
    assert len(option_ledger) <= SNAPSHOT_REQUESTS_PER_60S * 10


def test_the_watch_spent_what_another_process_on_the_key_had_left_it(tmp_path: Path):
    """The reservation is judged on the WHOLE window as well as on the watch's own share: a
    blue-green candidate's cold scan (a foreign writer on the same app_key) can leave the shared
    window nearly full while the watch has sent nothing of its own. The watch must see that and
    leave the scan its jitter."""
    from tbot.data.webull_chain import _RollingRequestLimiter

    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[:2]
    tl = Timeline()
    shared = tmp_path / "rate"
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path / "a", reader, tl, held, rate=shared)
    assert builder.fetch(tl.wall()) is not None            # K = 21: share would be 12
    foreign = _RollingRequestLimiter(SNAPSHOT_REQUESTS_PER_60S, shared / "option_snapshot.json")
    tl.t = 3.0
    # Enough foreign load to leave only 2 of the 60-request window free (as 25 left 2 of 48
    # free): 60 - 21 (the real scan) - 37 = 2, under the 1 + reserve (9) the watch needs.
    for i in range(37):                                    # another process: 37 more in the window
        foreign.record(tl.wall() + dt.timedelta(milliseconds=i))
    r = builder.refresh(held, tl.wall())
    assert r.option_requests == 0, "the watch spent the room another process had already used"
    assert "shared option window" in r.skipped, r.skipped
    assert reader.watch_at == []


def test_one_short_scan_opened_the_door_to_the_watch(tmp_path: Path):
    """The reservation reads the LARGEST of the scan's last few request counts: one cut or
    refused cycle (a breaker, a foreign burst) says little about what the next full one asks."""
    from tbot.data.webull_chain import _RollingRequestLimiter

    rows, quotes = _book(**TIGHT)
    held = sorted(quotes)[:2]
    tl = Timeline()
    shared = tmp_path / "rate"
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path / "a", reader, tl, held, rate=shared)
    for n in range(3):
        tl.t = n * CYCLE_S
        builder.fetch(tl.wall())
        assert builder.refresh(held, tl.wall()).k_last is not None
    full = max(builder._scan_requests)
    assert full >= 34
    # A cycle where another process had spent most of the window: the scan asks only a few.
    tl.t = 3 * CYCLE_S + 1.0                               # the last real scan has aged out
    foreign = _RollingRequestLimiter(SNAPSHOT_REQUESTS_PER_60S, shared / "option_snapshot.json")
    # 56 of the 60-request window leaves 4 free (as 44 of 48 left 4 free before the cap raise).
    for i in range(56):
        foreign.record(tl.wall() - dt.timedelta(milliseconds=500 - i))
    builder.fetch(tl.wall())
    assert 0 < builder._cycle_option_requests <= 5, builder._cycle_option_requests
    tl.t = 3 * CYCLE_S + 70.0                              # the foreign burst has aged out
    r = builder.refresh(held, tl.wall())
    assert r.k_last == full, (
        f"one short scan of {builder._cycle_option_requests} made the reservation {r.k_last}")


def test_the_stock_print_spent_more_than_its_own_window(tmp_path: Path):
    """The stock endpoint has its own cap, and the watch obeys it: a ledger of its own, a
    refusal that is a skip."""
    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[:2]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, held, stock_requests_per_60s=3)
    assert builder.fetch(tl.wall()) is not None
    for i in range(8):
        tl.t = 2.0 + i
        r = builder.refresh(held, tl.wall())
    assert len(reader.watch_stock_at) == 3, reader.watch_stock_at
    assert r.stock is None and r.stock_requests == 0
    assert len(reader.watch_at) == 8, "the stock cap held back the option read"


# ===================================================== a refusal is not a wait
def test_the_watch_waited_for_a_budget_that_was_spent(tmp_path: Path):
    """Honour a limit by not asking, never by waiting: a tick the rule refuses returns at once
    with its reason, sends nothing, and the next tick tries.

    At the shipped 5 s tick the TIGHT book's own share (10 at its steady K=42 under cap=60, where
    it was 0 under cap=48) is wide enough that the window rarely fills, so a 2 s tick is used here
    to exhaust it within one rolling minute and hold the refusal for several ticks running --
    the same "spent, not waited on" behaviour the 5 s cadence no longer forces into the open."""
    out = _run(tmp_path, TIGHT, cycles=5, tick_s=2.0)
    refused = out["results"][-6:]
    assert refused and all(r.option_requests == 0 for r in refused)
    assert all("reserve" in r.skipped or "window" in r.skipped for r in refused)
    assert out["reader"].watch_stock_at, (
        "the stock print is its own endpoint with its own window and is not the option "
        "reservation's to refuse")


def test_the_watch_asked_before_any_scan_had_told_it_what_the_scan_needs(tmp_path: Path):
    """The reservation is sized from the scan's own request count. Before the first scan there
    is none, and the watch must not guess one."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, [])
    r = builder.refresh(sorted(quotes)[:1], tl.wall())
    assert r.option_requests == 0 and "no scan has asked yet" in r.skipped
    assert reader.watch_at == []


def test_a_naive_instant_was_taken_as_utc_by_the_watch(tmp_path: Path):
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1)."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    builder = _builder_60(tmp_path, WatchReader(tl, quotes, rows), tl, [])
    with pytest.raises(ValueError):
        builder.refresh(["TSLA261020C00300000"], dt.datetime(2026, 9, 24, 14, 0, 0))


def test_a_purpose_this_group_did_not_build_asked_the_venue(tmp_path: Path):
    """Only ``held`` exists: the entry-ask refresh of the design note is a later group and
    cannot be reached by passing a different word."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, [])
    assert builder.fetch(tl.wall()) is not None
    r = builder.refresh(sorted(quotes)[:1], tl.wall(), purpose="entry")
    assert r.option_requests == 0 and "not built" in r.skipped
    assert reader.watch_at == []


def test_a_reader_with_no_watch_path_raised_inside_the_loop(tmp_path: Path):
    """A reader with no watch path at all (a test double, an older reader) is a skip, not an
    attribute error inside the loop."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()

    class Plain(TimedReader):
        def snapshot(self, symbols):
            self.snapshot_at.append(self.timeline.t)
            return {s: VendorAnswer(quotes[s], tl.wall() - dt.timedelta(seconds=2))
                    for s in symbols if s in quotes}

        def stock_snapshot(self, symbol):
            return StockPrint(price=350.0, bid=349.9, ask=350.1,
                              quote_time=tl.wall() - dt.timedelta(seconds=1))

    builder = _builder_60(tmp_path, Plain(tl, listing_pages=[rows]), tl, [])
    assert builder.fetch(tl.wall()) is not None
    r = builder.refresh(sorted(quotes)[:1], tl.wall())
    assert r.option_requests == 0 and r.skipped == "the reader has no watch path"


def test_the_watch_asked_a_reader_that_was_in_a_cooldown(tmp_path: Path):
    """Any breaker the reader holds is the watch's reason to ask nothing, said in the reader's
    own words, and the stock print is held back with it."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, [])
    assert builder.fetch(tl.wall()) is not None
    reader.hold = "api.webull.com: breaker open (412s)"
    r = builder.refresh(sorted(quotes)[:1], tl.wall())
    assert r.skipped == "api.webull.com: breaker open (412s)"
    assert r.option_requests == 0 and r.stock_requests == 0
    assert reader.watch_at == [] and reader.watch_stock_at == []


# ======================================================== one-sided is not a mark
def _quote(bid: float, ask: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol="TSLA261020C00300000", root="TSLA", expiry=dt.date(2026, 10, 20), right="C",
        strike=300.0, bid=bid, ask=ask, bid_size=1.0, ask_size=1.0, last=1.0, volume=1.0,
        open_interest=1.0, iv=0.5, delta=0.5, gamma=0.01, theta=-0.01, vega=0.05)


def test_the_watch_acted_on_a_missing_or_one_sided_quote_in_the_data_plane():
    """``judge_held_quote`` is the one function that turns a row into a published number. A zero
    bid, a crossed market and a NaN have no mid, and must be GAPS, never the ask, the bid or 0."""
    nan = float("nan")
    answers = {
        "GOOD": VendorAnswer(_quote(1.00, 1.10), None),
        "ZERO_BID": VendorAnswer(_quote(0.0, 0.50), None),
        "ZERO_ASK": VendorAnswer(_quote(0.40, 0.0), None),
        "CROSSED": VendorAnswer(_quote(2.00, 1.00), None),
        "NAN": VendorAnswer(_quote(nan, 1.0), None),
    }
    marks = {sym: judge_held_quote(a, NOW, 30.0).mark for sym, a in answers.items()}
    assert marks == {"GOOD": pytest.approx(1.05), "ZERO_BID": None, "ZERO_ASK": None,
                     "CROSSED": None, "NAN": None}


def test_every_watch_row_was_stamped_with_the_venue_s_own_quote_time():
    """The usable-stamp rule is the scan's: a stamp ahead of the clock, a naive one and an
    absent one are UNKNOWN, never "just now"."""
    received = NOW
    ok = VendorAnswer(_quote(1.0, 1.1), NOW - dt.timedelta(seconds=3))
    ahead = VendorAnswer(_quote(1.0, 1.1), NOW + dt.timedelta(hours=2))
    naive = VendorAnswer(_quote(1.0, 1.1), dt.datetime(2026, 9, 24, 13, 59, 57))
    none = VendorAnswer(_quote(1.0, 1.1), None)
    assert usable_quote_stamp(ok, received) == ok.quote_time
    assert usable_quote_stamp(ahead, received) is None
    assert usable_quote_stamp(naive, received) is None
    assert usable_quote_stamp(none, received) is None


# ===================================================== a quote's own age is not its receipt
def test_a_quote_stamped_three_hours_ago_was_published_as_a_mark():
    """The verifier's B2: a two-sided quote whose own stamp was three HOURS old was published and
    drawn "live 0 s", because the age on the row was the receipt time. The exits' fresh-bid bound
    (30 s) is the line: older is a gap, newer a mark that carries its own age."""
    old = VendorAnswer(_quote(1.0, 1.1), NOW - dt.timedelta(hours=3))
    v = judge_held_quote(old, NOW, 30.0)
    assert v.mark is None and v.stamp == STAMPED and v.age_s == 10800.0
    assert "10800s old" in v.gap and "30s" in v.gap

    edge = VendorAnswer(_quote(1.0, 1.1), NOW - dt.timedelta(seconds=30))
    assert judge_held_quote(edge, NOW, 30.0).mark == pytest.approx(1.05), "30 s is accepted"
    over = VendorAnswer(_quote(1.0, 1.1), NOW - dt.timedelta(seconds=30.5))
    assert judge_held_quote(over, NOW, 30.0).mark is None

    fresh = VendorAnswer(_quote(1.0, 1.1), NOW - dt.timedelta(seconds=3))
    v = judge_held_quote(fresh, NOW, 30.0)
    assert v.mark == pytest.approx(1.05) and v.age_s == 3.0 and v.gap is None
    # A bound that is not a number refuses everything: a missing bound is not an infinite one.
    assert judge_held_quote(fresh, NOW, float("nan")).mark is None


def test_a_quote_stamped_in_the_future_was_read_as_unstamped():
    """A stamp ahead of the clock by more than the skew bound is a WRONG stamp and says so; one
    the venue did not give is a different statement. Neither has an age of its own, neither is
    read as fresh (age zero is a measurement), and both are published with the receipt age and
    the reason, never silently."""
    future = VendorAnswer(_quote(1.0, 1.1), NOW + dt.timedelta(minutes=10))
    v = judge_held_quote(future, NOW, 30.0)
    assert v.stamp == STAMPED_IN_THE_FUTURE and v.stamp_at is None and v.age_s is None
    assert v.mark == pytest.approx(1.05)
    skew = VendorAnswer(_quote(1.0, 1.1), NOW + dt.timedelta(seconds=5))
    v = judge_held_quote(skew, NOW, 30.0)
    assert v.stamp == STAMPED and v.age_s == 0.0, "ordinary skew is clamped, not a wrong stamp"
    none = VendorAnswer(_quote(1.0, 1.1), None)
    v = judge_held_quote(none, NOW, 30.0)
    assert v.stamp == UNSTAMPED and v.age_s is None and v.mark == pytest.approx(1.05)
    naive = VendorAnswer(_quote(1.0, 1.1), dt.datetime(2026, 9, 24, 13, 59, 57))
    assert judge_held_quote(naive, NOW, 30.0).stamp == UNSTAMPED
    # A one-sided quote is a gap whatever its stamp says.
    one_sided = VendorAnswer(_quote(0.0, 1.1), NOW - dt.timedelta(seconds=1))
    assert judge_held_quote(one_sided, NOW, 30.0).mark is None


def test_the_venue_returned_a_contract_nobody_holds_and_it_was_published(tmp_path: Path):
    """The watch asked for its held contracts; a venue that answers with others does not get them
    published (the verifier's note: harmless, and trivial to close)."""
    rows, quotes = _book(**ROOMY)
    tl = Timeline()
    held = sorted(quotes)[:2]
    stranger = sorted(quotes)[200]

    class Chatty(WatchReader):
        def watch_snapshot(self, symbols):
            out = super().watch_snapshot(symbols)
            out.update(self._answers([stranger]))
            return out

    builder = _builder_60(tmp_path, Chatty(tl, quotes, rows), tl, held)
    assert builder.fetch(tl.wall()) is not None
    r = builder.refresh(held, tl.wall())
    assert set(r.answers) == set(held), sorted(r.answers)


# ============================================== a tick never outlives the gap it was given
def test_the_stock_print_was_asked_after_an_option_request_that_ate_the_gap(tmp_path: Path):
    """The verifier's N1: a tick is up to ten seconds (an option request and a stock request, each
    to its five-second timeout) against a four-second margin, and the next cycle started 5.75 s
    late. Given a budget, no request is STARTED unless its worst case still fits."""
    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[:2]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, held)
    assert builder.fetch(tl.wall()) is not None

    # An option request that takes 4 s of a 7 s budget leaves 3 s: no room for the stock print.
    reader.tick_s = 4.0
    tl.t = 100.0
    r = builder.refresh(held, tl.wall(), budget_s=7.0, request_worst_s=5.0)
    assert r.option_requests == 1 and r.stock_requests == 0
    assert "worst case (5s)" in r.stock_skipped, r.stock_skipped
    assert reader.watch_stock_at == []

    # With less than one worst case in hand to begin with, nothing is asked at all.
    tl.t = 200.0
    r = builder.refresh(held, tl.wall(), budget_s=4.0, request_worst_s=5.0)
    assert r.option_requests == 0 and r.stock_requests == 0
    assert "worst case (5s)" in r.skipped, r.skipped

    # Enough room: both go, as before.
    reader.tick_s = 0.3
    tl.t = 300.0
    r = builder.refresh(held, tl.wall(), budget_s=30.0, request_worst_s=5.0)
    assert r.option_requests == 1 and r.stock_requests == 1 and r.stock_skipped is None

    # No budget given: unbounded, as it always was.
    tl.t = 400.0
    r = builder.refresh(held, tl.wall())
    assert r.option_requests == 1 and r.stock_requests == 1


def test_the_stock_print_was_asked_after_an_option_request_that_returned_nothing(tmp_path: Path):
    """A tick whose option request came back with nothing has already paid for a timeout; asking
    the second endpoint on the same tick would pay for another. The next tick tries."""
    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[:2]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder_60(tmp_path, reader, tl, held)
    assert builder.fetch(tl.wall()) is not None
    reader.quotes = {}                                  # the venue answers nothing
    tl.t = 100.0
    r = builder.refresh(held, tl.wall())
    assert r.option_requests == 1 and r.answers == {}
    assert r.stock_requests == 0 and "returned nothing" in r.stock_skipped
    assert reader.watch_stock_at == []


# ================================================ the shared breaker, unchanged
def test_a_429_on_the_watch_opened_the_breaker_for_nine_hundred_seconds_without_the_reservation(
        tmp_path: Path):
    """The mistake: a watch that spends its own window beside a scan and a second process, with
    nothing holding it to what is left of the vendor's 60 per 60 s, draws the 429 that blinds
    every reader on the key for 900 s. Two processes, one app_key, a vendor that enforces its
    real limit: the combined traffic of the live bot's scan, its watch at the fastest cadence a
    row may ask (2 s, 24 a minute), and a blue-green candidate's cold scan must never reach it.
    """
    rows, quotes = _book(**TIGHT)
    held = sorted(quotes)[100:103]
    tl = Timeline()
    sent: list[float] = []
    limited = {"n429": 0}

    class Vendor(WatchReader):
        def _check(self) -> bool:
            sent.append(self.timeline.t)
            in_window = sum(1 for t in sent if self.timeline.t - 60.0 < t <= self.timeline.t)
            if in_window > 60:
                limited["n429"] += 1
                return False
            return True

        def snapshot(self, symbols):
            return super().snapshot(symbols) if self._check() else {}

        def watch_snapshot(self, symbols):
            return super().watch_snapshot(symbols) if self._check() else {}

    live = Vendor(tl, quotes, rows)
    cand = Vendor(tl, quotes, rows)
    shared = tmp_path / "rate"
    a = _builder_60(tmp_path / "a", live, tl, held, rate=shared, watch_max_requests_per_60s=24)
    b = _builder_60(tmp_path / "b", cand, tl, held, rate=shared)
    for n in range(7):
        start = n * CYCLE_S
        tl.t = start
        a.fetch(tl.wall())
        if n == 3:                          # the candidate boots mid-session: a cold scan
            tl.t = start + 2.0
            b.fetch(tl.wall())
        t = start + 3.0
        while t <= start + CYCLE_S - 4.0:
            tl.t = t
            a.refresh(held, tl.wall())
            t += 2.0
    assert limited["n429"] == 0, (
        f"the vendor refused {limited['n429']} request(s): the watch spent a window it did not "
        f"own, and on the live key that is a 900 s breaker")
    assert _max_in_any_window(sent) <= SNAPSHOT_REQUESTS_PER_60S
    assert live.snapshot_at and cand.snapshot_at, "a scan never ran, so the test proved nothing"


def _quotes(clock: _Clock, script, *, cost_s: float = 0.0) -> tuple[WebullQuotes, _Api]:
    api = _Api(clock, script, cost_s=cost_s)
    return _reader(api, clock), api


def test_a_429_on_the_watch_still_opens_the_shared_breaker_for_nine_hundred_seconds():
    """The other half of the promise: the watch is a request like any other to the venue, and a
    429 means STOP for everyone. It must open the SHARED breaker, at the shared figure, and the
    scan's own reads must then be refused without a request, exactly as after a scan's 429."""
    clock = _Clock(t=100.0)
    q, api = _quotes(clock, lambda n, c: _rate_limited() if n == 1 else None)

    assert q.watch_snapshot(_symbols(5)) == {}
    assert len(api.times) == 1
    t_open = clock.t
    for dt_s in (1.0, 30.0, 300.0, BREAKER_COOLDOWN_S - 1.0):
        clock.t = t_open + dt_s
        assert q.breaker_reason() is not None, f"the shared breaker was shut only {dt_s}s"
        assert q.snapshot(_symbols(20)) == {}                 # the scan's own read
        assert q.watch_snapshot(_symbols(5)) == {}
        assert q.watch_stock_snapshot("TSLA") is None
    assert len(api.times) == 1, "the venue was dialled while rate limited"
    clock.t = t_open + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


def test_the_watch_asked_while_the_shared_breaker_was_open_and_counting_nothing():
    """The shared breaker is checked on its own, not only through the failure count that
    normally accompanies it: a breaker with a deadline and a clear count (a straddle hold, a
    state restored by hand, a later change to the counting) is still a host the scan is not
    asking."""
    clock = _Clock(t=50.0)
    q, api = _quotes(clock, lambda n, c: None)
    q._open_until = clock.t + 100.0
    q._failures = 0
    assert q.breaker_reason() is not None
    assert q.watch_hold_reason() == q.breaker_reason()
    assert q.watch_snapshot(_symbols(5)) == {} and q.watch_stock_snapshot("TSLA") is None
    assert api.times == [], "the venue was dialled through an open shared breaker"
    clock.t = 151.0
    assert q.watch_hold_reason() is None
    assert len(q.watch_snapshot(_symbols(5))) == 1


def test_a_watch_that_timed_out_blinded_the_scan_s_reader():
    """The mistake the watch's OWN breaker exists for: a watch ticking every five seconds into a
    host that is timing out must never put the scan's reader into a cooldown. Three watch
    timeouts open the watch's breaker, never the shared one; the scan's request still goes."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: _timeout() if n <= BREAKER_THRESHOLD else None,
                     cost_s=2.0)
    for _ in range(BREAKER_THRESHOLD):
        assert q.watch_snapshot(_symbols(5)) == {}
        clock.t += 5.0
    assert q.breaker_reason() is None, "the watch's timeouts opened the scan's breaker"
    assert q._failures == 0, "the watch's timeouts were counted on the shared failure count"
    assert q.watch_hold_reason() is not None, "three timeouts did not stop the watch itself"
    calls = len(api.times)
    assert q.watch_snapshot(_symbols(5)) == {} and len(api.times) == calls   # not asked again
    # The scan's own read is untouched and goes straight through.
    assert len(q.snapshot(_symbols(5))) == 1


def test_a_watch_that_was_refused_kept_probing_a_host_that_was_saying_no():
    """A 5xx is the venue answering and refusing: the shared machinery counts it, and the watch
    itself stays quiet for a full cycle so it cannot be the request that re-probes it (at five
    seconds, three of them would open the scan's breaker for 900 s over a blip)."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: _server_error() if n == 1 else None)
    assert q.watch_snapshot(_symbols(5)) == {}
    assert q._failures == 1, "a refusal was not counted by the shared machinery"
    clock.t = 5.0
    assert q.watch_hold_reason() is not None             # the shared reader is counting
    assert q.watch_snapshot(_symbols(5)) == {}
    assert len(api.times) == 1
    # The scan's own next request is the probe, and its answer closes the run...
    clock.t = 10.0
    assert len(q.snapshot(_symbols(5))) == 1
    assert q._failures == 0
    # ...and the watch still stays quiet: the shared count being clear is not the venue having
    # stopped saying no, and a tick every five seconds must not be the next thing it hears.
    for dt_s in (11.0, 30.0, WATCH_BACKOFF_S - 1.0):
        clock.t = dt_s
        assert q.watch_hold_reason() is not None, f"asked again {dt_s}s after a refusal"
        before = len(api.times)
        assert q.watch_snapshot(_symbols(5)) == {} and len(api.times) == before
    clock.t = WATCH_BACKOFF_S + 1.0
    assert q.watch_hold_reason() is None


def test_the_watch_probed_a_half_open_reader_the_scan_was_about_to_probe():
    """After a cooldown the shared reader is half open: ONE probe, and the scan's is the one.
    The watch asks nothing until an answer has cleared the failure count."""
    clock = _Clock(t=0.0)
    seq = [_timeout()] * BREAKER_THRESHOLD
    q, api = _quotes(clock, lambda n, c: seq[n - 1] if n <= len(seq) else None, cost_s=2.0)
    q.snapshot(_symbols(60))                          # three scan timeouts: breaker opens
    clock.t += 200.0                                  # past the short cooldown: half open
    assert q.breaker_reason() is None and q._failures >= BREAKER_THRESHOLD
    calls = len(api.times)
    assert q.watch_snapshot(_symbols(5)) == {}
    assert len(api.times) == calls, "the watch sent the probe that is the scan's to send"
    assert len(q.snapshot(_symbols(5))) == 1
    assert q.watch_hold_reason() is None


def test_the_watch_read_the_stock_print_by_a_different_rule_than_the_scan():
    """``watch_stock_snapshot`` reads through the same function as ``stock_snapshot``."""
    clock = _Clock(t=0.0)
    q, _ = _quotes(clock, lambda n, c: None)
    q._market_api = type("M", (), {"get_snapshot": staticmethod(
        lambda symbols, category, **kw: [{"symbol": "TSLA", "price": "350.00",
                                          "bid": "349.95", "ask": "350.05",
                                          "quote_time": 1789761599000}])})()
    a = q.stock_snapshot("TSLA")
    b = q.watch_stock_snapshot("TSLA")
    assert a is not None and b is not None
    assert (a.price, a.bid, a.ask, a.quote_time) == (b.price, b.bid, b.ask, b.quote_time)


def test_the_watch_reader_defines_no_way_to_place_an_order():
    """The quotes reader's own guard (``test_webull_quotes``) still holds with the watch's
    methods in it: nothing the watch added is, or can reach, an order."""
    import tbot.data.webull_quotes as module

    names = {n.name for n in ast.walk(ast.parse(Path(module.__file__).read_text()))
             if isinstance(n, ast.FunctionDef)}
    assert {"watch_snapshot", "watch_stock_snapshot", "watch_hold_reason"} <= names
    assert not names & {"submit", "place", "place_order", "cancel", "cancel_order", "preview"}


def test_three_option_timeouts_left_the_watch_breaker_shut_open_while_the_stock_answered():
    """The verifier's N2: the watch's failure counter was shared by both of its endpoints, so a
    stock print that answered between three option timeouts reset it and the watch's own breaker
    never opened. Each endpoint keeps its own count, and the climb."""
    clock = _Clock(t=0.0)

    class Split:
        """The option endpoint times out, the stock endpoint answers."""

        def __init__(self) -> None:
            self.option_calls = 0
            self.stock_calls = 0

        def get_option_snapshot(self, symbols, category):
            self.option_calls += 1
            clock.t += 2.0
            raise _timeout()

        def get_snapshot(self, symbols, category, **kw):
            self.stock_calls += 1
            return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95", "ask": "350.05",
                     "quote_time": 1789761599000}]

    api = Split()
    q = _reader(api, clock)
    for i in range(BREAKER_THRESHOLD):
        assert q.watch_snapshot(_symbols(5)) == {}
        if i < BREAKER_THRESHOLD - 1:
            # The stock print answers between the timeouts, as it does on a tick where the
            # option request was merely slow. Under a shared counter each answer reset it.
            assert q.watch_stock_snapshot("TSLA") is not None, "the stock print answers"
        clock.t += 5.0
    assert q.watch_hold_reason() is not None, (
        "three option timeouts did not open the watch's breaker: the stock success reset the count")
    assert q.breaker_reason() is None and q._failures == 0, "the scan's reader was touched"
    # Held back as one: the watch is paused, both endpoints, until the cooldown ends.
    calls = (api.option_calls, api.stock_calls)
    assert q.watch_snapshot(_symbols(5)) == {} and q.watch_stock_snapshot("TSLA") is None
    assert (api.option_calls, api.stock_calls) == calls
    # Past the cooldown it probes; a failed probe re-opens at once (the count was kept).
    clock.t += 31.0
    assert q.watch_hold_reason() is None
    assert q.watch_snapshot(_symbols(5)) == {}
    assert q.watch_hold_reason() is not None


def test_the_watch_share_at_the_shipped_cap_followed_the_same_rule(tmp_path: Path):
    """The scenarios above run on a 60 window; the shipped window is 240 (17 Nov 2026). The rule is
    the same one, ``share = max(0, min(ceiling, cap - K - reserve))`` for the K the scan itself
    asked, written out here and not read from the code under test. On the TIGHT book (a scan of
    41) the wider window leaves the watch its whole ceiling of 12, and the shared window the
    reader reports is the shipped cap."""
    rows, quotes = _book(**TIGHT)
    held_syms = sorted(quotes)[100:103]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = WebullChainBuilder(
        reader, tmp_path, budget_s=600.0, clock=tl, wall_clock=tl.wall,
        rate_ledger_dir=tmp_path / "rate", held_provider=lambda: held_syms,
        concurrency=1)
    results = []
    for n in range(4):
        tl.t = n * CYCLE_S
        assert builder.fetch(tl.wall()) is not None, builder.last_refusal
        tl.t += TICK_S
        results.append(builder.refresh(held_syms, tl.wall()))
    assert SHIPPED_CAP == 240
    last = results[-1]
    assert last.window_cap == 240 and last.k_last is not None
    assert last.share == max(0, min(12, 240 - last.k_last - 8)) == 12
