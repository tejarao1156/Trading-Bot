"""The cold-start probe (design ``docs/audit/DESIGN-webull-only-2026-09-27.md``
section 5.3, build group WO-A): a fresh restart's hot band is too wide for the
per-endpoint rate limit and the cycle budget (section 5.1) because nothing has
yet been observed about this book's own volatility. Probing the at-the-money
call and put per expiry, before selection runs, narrows the estimate enough
to fit -- and every mistake this file guards against is one that either
silently reopens that gap or hides how it was closed.

Every test here is named after the mistake it guards against and is built
against a fake reader satisfying :class:`~tbot.data.webull_chain.ChainReader`
-- never a real network call, never the credentialed SDK.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
from pathlib import Path

from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote, parse_cboe
from tbot.data.webull_chain import (
    COLD_SKEW_MARGIN_IV,
    SNAPSHOT_REQUESTS_PER_60S,
    StockPrint,
    WebullChainBuilder,
)


# --------------------------------------------------------------- fixtures
@dataclasses.dataclass(slots=True)
class VendorAnswer:
    """A fake :class:`~tbot.data.webull_chain.VendorQuote`. Structural only --
    it satisfies the protocol by shape, exactly as the real reader's answer
    would, without importing anything credentialed."""

    quote: OptionQuote
    quote_time: dt.datetime | None
    delay_minutes: float | None = None


def _raw(occ_symbol: str, *, root_symbol: str = "TSLA", def_type: str = "STANDARD",
        multiplier: float = 100, status: str = "LISTING") -> dict:
    return {"symbol": occ_symbol, "root_symbol": root_symbol,
            "def_type": def_type, "multiplier": multiplier, "status": status}


def _q(occ: str, root: str, expiry: dt.date, right: str, strike: float, *,
      bid: float = 1.00, ask: float = 1.10, delta: float = 0.30,
      iv: float = 0.50) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=1.0, ask_size=1.0, last=bid, volume=10.0,
        open_interest=50.0, iv=iv, delta=delta, gamma=0.01, theta=-0.01,
        vega=0.05, volume_known=True, open_interest_known=True, iv_known=True,
        vega_known=True,
    )


class FakeReader:
    """A minimal :class:`~tbot.data.webull_chain.ChainReader` for a test.

    ``listing_pages`` is a list of raw-row pages; the last page's next key is
    always ``None``. ``answers`` maps an OCC symbol to a :class:`VendorAnswer`
    the reader gives when asked, or a zero-argument callable that returns one.
    """

    def __init__(self, *, listing_pages=None, answers=None, stock=None,
                breaker: str | None = None):
        self.listing_pages = listing_pages or []
        self.answers = dict(answers or {})
        self.stock = stock
        self.breaker = breaker
        self.snapshot_calls: list[list[str]] = []
        self.list_calls: list[str | None] = []
        self.stock_calls = 0
        self.on_snapshot = None  # optional callable(batch) run before answering

    def snapshot(self, symbols):
        self.snapshot_calls.append(list(symbols))
        if self.on_snapshot is not None:
            self.on_snapshot(symbols)
        out = {}
        for s in symbols:
            a = self.answers.get(s)
            if a is None:
                continue
            out[s] = a() if callable(a) else a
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
        self.stock_calls += 1
        return self.stock

    def breaker_reason(self):
        return self.breaker


class OnceRefusingReader(FakeReader):
    """A reader whose very FIRST ``snapshot`` call is refused (returns
    nothing) -- simulating the cold probe itself being the one thing that
    fails, while every later call in the same cycle answers normally."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self._first_call = True

    def snapshot(self, symbols):
        self.snapshot_calls.append(list(symbols))
        if self._first_call:
            self._first_call = False
            return {}
        out = {}
        for s in symbols:
            a = self.answers.get(s)
            if a is not None:
                out[s] = a() if callable(a) else a
        return out


def _vending_reader(base_quotes: dict[str, OptionQuote], now_box: dict,
                    underlying_last: float,
                    *, on_snapshot=None) -> tuple[FakeReader, list[dict]]:
    """A reader that answers ANY requested symbol from a captured book's own
    quotes, exactly as :mod:`tests.test_webull_chain_builder`'s own
    cold-start-and-warm-sweep fixture does -- an omniscient vendor, so a test
    against it isolates the BUILDER's own choices (what it asks, in what
    order, how many times) rather than a fake vendor's coverage gaps."""
    listing_page = [_raw(sym, root_symbol=q.root)
                    for sym, q in base_quotes.items()]

    class VendingReader(FakeReader):
        def snapshot(self, symbols):
            self.snapshot_calls.append(list(symbols))
            if on_snapshot is not None:
                on_snapshot(symbols)
            stamp = now_box["t"] - dt.timedelta(seconds=2)
            return {s: VendorAnswer(base_quotes[s], stamp, 0.0)
                    for s in symbols if s in base_quotes}

        def stock_snapshot(self, symbol):
            self.stock_calls += 1
            return StockPrint(price=underlying_last, bid=None, ask=None,
                              quote_time=now_box["t"] - dt.timedelta(seconds=1))

    return VendingReader(listing_pages=[listing_page]), listing_page


def _captured_book(chain_bytes) -> tuple[dt.datetime, dict[str, OptionQuote], float]:
    ingest_ts = dt.datetime(2026, 9, 3, 13, 48, 30, tzinfo=dt.UTC)
    full = parse_cboe(chain_bytes, ingest_ts=ingest_ts)
    base_quotes = {q.occ_symbol: dataclasses.replace(q, quoted_at=None)
                  for q in full.quotes if q.is_standard}
    return ingest_ts, base_quotes, full.underlying_last


NOW = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)
EXPIRY = dt.date(2026, 10, 20)  # 26 days out: inside the hot DTE band


# ============================================================ A1
def test_a_cold_start_refused_its_first_cycle(chain_bytes, tmp_path: Path):
    """The whole point of the probe (design section 5.1): at the flat
    ``COLD_IV`` estimate alone, the captured book's cold-start hot band is
    586-667 contracts, 30-34 option-snapshot requests -- over the 24-per-60s
    rolling cap this builder holds itself to, even though the 6s wall-clock
    budget alone would have allowed it (30 requests at the measured 0.19s
    worst-case each is under 6s). Reinstating the removed-probe behaviour
    (COLD_IV alone deciding the whole band) reproduces exactly that: the
    FIRST cycle after a restart refused on coverage, not shipped."""
    ingest_ts, base_quotes, underlying_last = _captured_book(chain_bytes)
    now_box = {"t": ingest_ts}
    clock_box = {"t": 0.0}

    def _advance(batch: list[str]) -> None:
        clock_box["t"] += 0.19  # the measured worst-case per-request latency

    reader, _listing = _vending_reader(base_quotes, now_box, underlying_last,
                                       on_snapshot=_advance)
    # Pinned to the 24-per-60s cap this test was measured under. At the
    # current production cap (60, the operator's 27/28 Oct 2026 decision --
    # 48 under WO-E before that) the un-probed cold band's 30-34 requests fit
    # inside the cap even more comfortably, so this cycle ships WITHOUT the
    # probe and the test would stop discriminating: it passed with the probe
    # removed. The probe is still what narrows the band; this pins the
    # condition that proves it.
    builder = WebullChainBuilder(
        reader, tmp_path, wall_clock=lambda: now_box["t"],
        clock=lambda: clock_box["t"], snapshot_requests_per_60s=24)

    snap = builder.fetch(now_box["t"])
    assert snap is not None, (
        "the cold-start cycle was refused -- without the probe narrowing "
        "the first cycle's hot band, COLD_IV alone needs more snapshot "
        f"requests than the {SNAPSHOT_REQUESTS_PER_60S}-per-60s cap allows")
    stats = builder.last_cycle_stats
    assert stats is not None
    coverage = stats["hot_answered"] / stats["hot_asked"]
    assert coverage >= 0.90, (
        f"cold-start coverage {coverage:.0%} ({stats['hot_answered']}/"
        f"{stats['hot_asked']}) fell below the 90% floor")


# ============================================================ A2
def test_the_cold_probe_left_tradeable_contracts_out_of_the_band(
    chain_bytes, monkeypatch, tmp_path: Path,
):
    """The probe path's own skew margin (design section 5.2): probing each
    expiry's at-the-money IV and using it bare (no margin) understates a
    wing's delta -- this underlying's volatility skews with moneyness, the
    wings trading at a higher implied vol than the money -- and leaves 11 of
    the 350-contract trade band unselected on the very first cycle.
    ``COLD_SKEW_MARGIN_IV`` (0.04) is the smallest measured step that covers
    all 350; one step below it (0.03) must not."""
    ingest_ts, base_quotes, underlying_last = _captured_book(chain_bytes)
    asof = market_date(ingest_ts)
    trade_band = {sym for sym, q in base_quotes.items()
                 if 0.08 <= abs(q.delta) <= 0.65
                 and 0 <= (q.expiry - asof).days <= 45}
    assert len(trade_band) == 350, "the fixture itself has drifted"

    def _run(margin: float, label: str) -> set[str]:
        monkeypatch.setattr("tbot.data.webull_chain.COLD_SKEW_MARGIN_IV", margin)
        now_box = {"t": ingest_ts}
        reader, _listing = _vending_reader(base_quotes, now_box, underlying_last)
        # No warm sweep: this measures what the HOT selection covers. With the
        # production request cap (60) the first cycle has room for warm
        # batches, and a warm row that happens to be tradeable would mask a
        # contract the hot band left out -- the band is what is under test.
        builder = WebullChainBuilder(reader, tmp_path / label,
                                     warm_requests_per_cycle=0,
                                     wall_clock=lambda: now_box["t"])
        snap = builder.fetch(now_box["t"])
        assert snap is not None, f"the {label} cold-start cycle refused entirely"
        return {q.occ_symbol for q in snap.quotes}

    covered_at_margin = _run(COLD_SKEW_MARGIN_IV, "margin")
    missing = trade_band - covered_at_margin
    assert not missing, (
        f"COLD_SKEW_MARGIN_IV={COLD_SKEW_MARGIN_IV:.2f} left {len(missing)} "
        f"tradeable contracts unselected on the cold-probe path: "
        f"{sorted(missing)[:5]}...")

    covered_one_step_lower = _run(round(COLD_SKEW_MARGIN_IV - 0.01, 2), "lower")
    assert trade_band - covered_one_step_lower, (
        f"COLD_SKEW_MARGIN_IV - 0.01 "
        f"({COLD_SKEW_MARGIN_IV - 0.01:.2f}) already covers the trade band "
        "on the probe path; the margin is not the smallest measured value "
        "and should be lowered")


# ============================================================ A3
def test_the_cold_probe_asked_a_contract_twice_in_one_cycle(
    chain_bytes, tmp_path: Path,
):
    """Every probe answer joins ``hot_answers`` before the hot band is asked
    (design section 5.3, point 3): a probed at-the-money strike almost always
    falls inside the delta band selection picks for its own expiry, so a
    builder that asked for it again anyway would double-bill the very first
    cycle's request budget for data it already had."""
    ingest_ts, base_quotes, underlying_last = _captured_book(chain_bytes)
    now_box = {"t": ingest_ts}
    reader, _listing = _vending_reader(base_quotes, now_box, underlying_last)
    builder = WebullChainBuilder(reader, tmp_path, wall_clock=lambda: now_box["t"])

    snap = builder.fetch(now_box["t"])
    assert snap is not None, "the cold-start cycle refused entirely"

    all_asked = [s for batch in reader.snapshot_calls for s in batch]
    duplicated = sorted({s for s in all_asked if all_asked.count(s) > 1})
    assert not duplicated, (
        f"{len(duplicated)} symbol(s) were dispatched in two separate "
        f"snapshot() calls in the same cycle: {duplicated[:5]} -- the cold "
        "probe's own answers were not merged into hot_answers before the "
        "hot band was asked")


# ============================================================ A4
def test_a_failed_probe_guessed_an_iv_in_silence(
    tmp_path: Path, caplog,
):
    """A probe that gets no usable answer for an expiry must say so out
    loud, not fall back to ``COLD_IV`` as though nothing had been tried
    (CLAUDE.md, "missing data must never become invented data"). A version
    of this fix that dropped the log call would leave the exact same
    selection behaviour -- COLD_IV still decides the estimate -- with no
    trace anywhere that the probe was even attempted."""
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    rows, answers = [], {}
    for strike in strikes:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50, iv=0.50),
                NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    # The reader's first snapshot() call -- the cold probe, since nothing has
    # been learned yet -- answers nothing; every later call (the hot ask)
    # answers normally.
    reader = OnceRefusingReader(listing_pages=[rows], answers=answers,
                                stock=stock)
    builder = WebullChainBuilder(reader, tmp_path, wall_clock=lambda: NOW)

    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        snap = builder.fetch(NOW)

    assert snap is not None, (
        "the scenario itself must still ship a book (a refused probe is "
        "only 2 of 18 candidates) for this test to isolate the fallback, "
        "not a coverage refusal")
    # The hot pass that follows the probe DOES learn an ATM IV for this
    # expiry from its own (unrelated) answers later in the same cycle -- that
    # is correct and expected; what this test guards is that the PROBE's own
    # failure, in between, was said out loud rather than silently absorbed.
    messages = " ".join(r.getMessage() for r in caplog.records).lower()
    assert "cold probe" in messages, (
        f"a refused probe fell back to COLD_IV with no WARNING at all: "
        f"{[r.getMessage() for r in caplog.records]}")
    assert "cold_iv" in messages, (
        "the fallback WARNING did not name COLD_IV as what it fell back to")


# ============================================================ A5
def test_the_refusal_reason_was_kept_only_in_the_log(tmp_path: Path):
    """``builder.last_refusal`` (design section 5.3, point 5) must hold the
    same reason a refused cycle already logs -- so a caller (WO-C) can put it
    on the health row instead of a bare "no data" -- and must be cleared the
    moment a later cycle ships a book, so a caller reading it right after a
    success never sees a stale reason from minutes ago."""
    strikes = list(range(90, 110))  # 20 hot contracts, one expiry
    rows = [_raw(f"TSLA261020C00{strike * 1000:06d}") for strike in strikes]
    answers = {
        f"TSLA261020C00{strike * 1000:06d}": VendorAnswer(
            _q(f"TSLA261020C00{strike * 1000:06d}", "TSLA", EXPIRY, "C",
              float(strike), delta=0.50, iv=0.50),
            NOW - dt.timedelta(seconds=2))
        for strike in strikes[:10]  # only half answered: 50% coverage
    }
    clock_box = {"t": NOW}
    reader = FakeReader(
        listing_pages=[rows], answers=answers,
        stock=StockPrint(price=100.0, bid=99.9, ask=100.1,
                        quote_time=NOW - dt.timedelta(seconds=1)))
    builder = WebullChainBuilder(reader, tmp_path, wall_clock=lambda: clock_box["t"])

    assert builder.last_refusal is None, (
        "a fresh builder must start with no refusal recorded")
    assert builder.fetch(NOW) is None, (
        "the scenario itself must refuse on coverage for this test to mean "
        "anything")
    assert builder.last_refusal is not None, (
        "a refused cycle recorded nothing in last_refusal -- the reason "
        "exists only in the log")
    assert "coverage" in builder.last_refusal.lower(), (
        f"last_refusal={builder.last_refusal!r} does not read as a "
        "coverage refusal")

    # The same builder, a later cycle, now fully answered: the book ships,
    # and the stale reason from the refused cycle above must not survive it.
    later = NOW + dt.timedelta(minutes=5)
    for strike in strikes:
        sym = f"TSLA261020C00{strike * 1000:06d}"
        reader.answers[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", float(strike), delta=0.50, iv=0.50),
            later - dt.timedelta(seconds=2))
    reader.stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                              quote_time=later - dt.timedelta(seconds=1))
    clock_box["t"] = later

    snap = builder.fetch(later)
    assert snap is not None, (
        "the follow-up cycle must ship a book for this test to prove "
        "anything about clearing last_refusal")
    assert builder.last_refusal is None, (
        "last_refusal still held a stale reason after a later cycle shipped "
        "a book")
