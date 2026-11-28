"""The warm tier's priority class: ``long_term``'s pick window is read first (item 9b, 18 Nov 2026).

THE MISTAKE. ``long_term`` buys 14 to 90 day contracts, and from 22 days out every contract is WARM
(the hot band is 0 to 21 days). The warm tier was one rotation, stalest first: R3's model has about
942 warm symbols and about 95 answered a read, so a warm row was up to about 10 minutes old, and
R9 refuses a row older than 300 s. ``long_term`` found stale or no contracts. Its own window (22 to
90 days, ``abs(delta)`` 0.08 to 0.65) is about 218 of those symbols.

THE FIX. The builder is told that window (``SelectionBand.priority_*``; ``app.py`` passes
``long_term``'s). Of the 6 warm batches a read may ask, 4 are reserved for the priority class
(:data:`WARM_PRIORITY_BATCHES`; it was 3 until the 20 Nov 2026 build, N5: 4/2 is the fallback R3 and
the operator named), both classes stalest first, an empty class gives its slots back, and the request
count does not change. The hot band is untouched and stays first.
The age of the priority rows is logged on a line of its own. The ``webull_chain: hot ... warm a/b ...
requests in Ns, age Ns`` line keeps its exact format, which the data-quality monitor parses.

Nothing here touches a network: a fake reader, virtual time, one thread (serial dispatch).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import re
from pathlib import Path

import pytest

import tbot.data.webull_chain as wc
from tbot.compute.greeks import bs_delta
from tbot.compute.timeto import market_date, years_to_expiry
from tbot.data.webull_chain import (
    COLD_IV,
    SYMBOLS_PER_REQUEST,
    WARM_PRIORITY_BATCHES,
    WARM_PRIORITY_FALLBACK,
    WARM_REQUESTS_FALLBACK,
    WARM_REQUESTS_PER_CYCLE,
    ListingRow,
    SelectionBand,
    StockPrint,
    WebullChainBuilder,
    select_universe,
)
from tests.test_webull_chain_builder import FakeReader, VendorAnswer, _q, _raw

NOW = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)      # Thu 10:00 ET
ASOF = market_date(NOW)
SPOT = 100.0
HOT_DAYS = (1, 2, 3, 4, 7, 9, 11)          # inside the hot band: days 0 to 21
WARM_DAYS = (25, 32, 39)                    # warm only: days 22 and over
STRIKES = range(40, 161)
# `long_term`'s window as app.py passes it: days 14 to 90, abs(delta) 0.08 to 0.65.
PRIO_SYMS, REST_SYMS = 80, 40               # 4 and 2 batches of 20 (N5, 20 Nov 2026; it was 60 and 60)
WINDOW = dict(priority_min_dte=14, priority_max_dte=90, priority_delta_min=0.08,
              priority_delta_max=0.65)
# The monitor's own pattern (webull_quality_monitor.py:88, READ_OK), copied here so that this file
# fails the build when the line stops matching it. The file lives outside this repository.
MONITOR_READ_OK = re.compile(r"^webull_chain: hot (\d+)/(\d+) warm (\d+)/(\d+)\b.*?"
                             r"(\d+) requests in ([\d.]+)s, age (-?\d+)s")


def _occ(expiry: dt.date, right: str, strike: float) -> str:
    return f"TSLA{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


def _listing(days=HOT_DAYS + WARM_DAYS, strikes=STRIKES) -> list[ListingRow]:
    out = []
    for d in days:
        expiry = ASOF + dt.timedelta(days=d)
        for k in strikes:
            for right in "CP":
                out.append(ListingRow(_occ(expiry, right, float(k)), "TSLA", expiry, right, float(k)))
    return out


def _delta_of(row: ListingRow, now: dt.datetime = NOW) -> float:
    """What the builder estimates before it has an answer, and what the fake vendor answers: the
    flat-volatility Black-Scholes delta at COLD_IV. The two agree, so a row's class does not move
    when it is first answered."""
    return abs(bs_delta(SPOT, row.strike, years_to_expiry(now, row.expiry), COLD_IV, row.right))


@dataclasses.dataclass
class World:
    builder: WebullChainBuilder
    reader: LossyReader
    rows: list[ListingRow]
    state: dict
    asks: list      # (symbols passed in, request_cap, symbols actually asked), every _ask call

    def read(self, minutes: float = 1.0):
        """One chain read, ``minutes`` after the last (virtual time)."""
        self.state["t"] += dt.timedelta(minutes=minutes)
        self.reader.stock = StockPrint(price=SPOT, bid=SPOT - 0.1, ask=SPOT + 0.1,
                                       quote_time=self.state["t"] - dt.timedelta(seconds=1))
        return self.builder.fetch(self.state["t"])

    def warm_calls(self):
        return [a for a in self.asks if a[1] is not None]

    def hot_calls(self):
        return [a for a in self.asks if a[1] is None]


class LossyReader(FakeReader):
    """A fake reader; every ``lose_every``-th batch whose first symbol is in ``lossy`` is lost
    (answered with nothing), the way a timed-out request is."""

    def __init__(self, *a, lossy=frozenset(), lose_every=0, **k):
        super().__init__(*a, **k)
        self.lossy = lossy
        self.lose_every = lose_every
        self._seen = 0
        self.options_requests = 0

    def snapshot(self, symbols):
        self.options_requests += 1
        if self.lose_every and symbols and symbols[0] in self.lossy:
            self._seen += 1
            if self._seen % self.lose_every == 0:
                self.snapshot_calls.append(list(symbols))
                return {}
        return super().snapshot(symbols)


def _world(tmp_path: Path, sub: str, *, priority: bool = True, window: dict | None = None,
           days=HOT_DAYS + WARM_DAYS, strikes=STRIKES, lose_every: int = 0,
           warm_priority_batches: int | None = None, request_s: float | None = None,
           budget_s: float = 10.0, **builder_kw) -> World:
    rows = _listing(days, strikes)
    state = {"t": NOW - dt.timedelta(minutes=1), "mono": 0.0}

    def answer(row: ListingRow):
        def make():
            quote = _q(row.occ_symbol, "TSLA", row.expiry, row.right, row.strike,
                       delta=_delta_of(row, state["t"]) * (1 if row.right == "C" else -1),
                       iv=COLD_IV - wc.COLD_SKEW_MARGIN_IV)
            return VendorAnswer(quote, state["t"] - dt.timedelta(seconds=2))
        return make

    warm_expiries = {ASOF + dt.timedelta(days=d) for d in days if d > 21}
    lossy = frozenset(r.occ_symbol for r in rows if r.expiry in warm_expiries)
    reader = LossyReader(listing_pages=[[_raw(r.occ_symbol) for r in rows]],
                         answers={r.occ_symbol: answer(r) for r in rows}, lossy=lossy,
                         lose_every=lose_every)
    if request_s is not None:
        reader.on_snapshot = lambda batch: state.__setitem__("mono", state["mono"] + request_s)
    band = SelectionBand(hot_max_dte=21, warm_max_dte=90,
                         **((window if window is not None else WINDOW) if priority else {}))
    (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    builder = WebullChainBuilder(
        reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate", band=band,
        clock=(lambda: state["mono"]) if request_s is not None else (lambda: 0.0),
        wall_clock=lambda: state["t"], budget_s=budget_s,
        warm_priority_batches=warm_priority_batches, **builder_kw)
    asks: list = []
    original = builder._ask

    def spy(symbols, budget_left, now, *, request_cap):
        answers, asked = original(symbols, budget_left, now, request_cap=request_cap)
        asks.append((list(symbols), request_cap, list(asked)))
        return answers, asked

    builder._ask = spy
    return World(builder, reader, rows, state, asks)


def _priority_set(rows: list[ListingRow], window: dict = WINDOW) -> set[str]:
    """The contracts inside the window, worked out here and not by the builder (days from the
    market date, ``abs(delta)`` as the fake vendor answers it)."""
    return {r.occ_symbol for r in rows
            if window["priority_min_dte"] <= (r.expiry - ASOF).days <= window["priority_max_dte"]
            and window["priority_delta_min"] <= _delta_of(r) <= window["priority_delta_max"]}


def _warm_symbols(rows: list[ListingRow]) -> set[str]:
    """The warm tier of the first read (what ``select_universe`` leaves after the hot band)."""
    band = SelectionBand(hot_max_dte=21, warm_max_dte=90)
    universe = select_universe(rows, SPOT, {}, NOW, [], band)
    return {r.occ_symbol for r in universe.warm}


# ================================================================== the model is the right size
def test_the_model_is_the_size_r3_described():
    """A sanity check on the fixture, so that the tests below mean something: a priority class of a
    few hundred symbols (R3: 218) inside a warm tier of several hundred (R3: 942), more than the 80
    symbols four batches ask, and a hot band of a few hundred (R3: about 350)."""
    rows = _listing()
    universe = select_universe(rows, SPOT, {}, NOW, [], SelectionBand(hot_max_dte=21, warm_max_dte=90))
    warm = {r.occ_symbol for r in universe.warm}
    prio = _priority_set(rows) & warm
    assert 200 <= len(prio) <= 300, len(prio)
    assert 600 <= len(warm) - len(prio) <= 900
    assert 200 <= len(universe.hot) <= 400
    assert len(prio) > 4 * SYMBOLS_PER_REQUEST * 2
    # R1 step 1 (26 Nov 2026): 4 and 6 are the FALLBACK pair now (a read that is not known to be clean: every read in this file, which
    # uses a one-at-a-time fake reader); the clean pair is 7 and 9 (tests/test_webull_chain_more_warm_batches.py).
    assert WARM_PRIORITY_FALLBACK == 4 and WARM_REQUESTS_FALLBACK == 6
    assert WARM_PRIORITY_BATCHES == 7 and WARM_REQUESTS_PER_CYCLE == 9


# ================================================================== the order of the warm batches
def test_the_priority_band_was_not_read_first(tmp_path):
    """The first read: of the 120 warm symbols asked, the first 80 (four batches; three before the
    20 Nov 2026 build, N5) are inside the window and the other 40 are not. Before the fix the warm tier was one list, stalest first, and
    on a cold start that is symbol order: the near-dated rest came first and the window, which sits
    in the later expiries, came after it."""
    w = _world(tmp_path, "new")
    assert w.read() is not None
    prio = _priority_set(w.rows)
    [(to_ask, cap, asked)] = w.warm_calls()
    assert cap == WARM_REQUESTS_FALLBACK and len(to_ask) == 120      # 26 Nov 2026 (R1 step 1): this reader cannot say that no request failed
    assert all(s in prio for s in to_ask[:PRIO_SYMS]), "a symbol outside the window took a reserved slot"
    assert not any(s in prio for s in to_ask[PRIO_SYMS:]), "the rest of the warm tier got no slots"
    assert asked == to_ask

    # The control, the tier as it was: no window, no class. The first 60 are NOT all inside it.
    old = _world(tmp_path, "old", priority=False)
    assert old.read() is not None
    [(old_ask, _cap, _asked)] = old.warm_calls()
    assert not all(s in prio for s in old_ask[:PRIO_SYMS]), "the control already read the window first"


def test_the_hot_band_lost_its_place_to_the_priority_band(tmp_path):
    """The hot band is asked first and is the same list with or without the window, and nothing in
    the window displaces a hot contract: no hot symbol is asked again as a warm one. With a budget
    that lets only three warm requests go, those three are the first three PRIORITY batches (of the four
    reserved), never
    a rest batch, and never a hot one cut for them."""
    new, old = _world(tmp_path, "n"), _world(tmp_path, "o", priority=False)
    for w in (new, old):
        assert w.read() is not None
    hot_new = [a for a in new.asks if a[1] is None]
    hot_old = [a for a in old.asks if a[1] is None]
    assert hot_new and [a[0] for a in hot_new] == [a[0] for a in hot_old], "the hot band changed"
    assert new.asks.index(new.warm_calls()[0]) > max(new.asks.index(a) for a in hot_new), \
        "a warm call came before a hot call"
    hot_symbols = {s for a in hot_new for s in a[0]}
    warm_symbols = {s for a in new.warm_calls() for s in a[0]}
    assert hot_symbols.isdisjoint(warm_symbols)

    # A short budget. 1 s a request, 10 s: the probe, the hot band and then three warm requests.
    short_new = _world(tmp_path, "sn", days=(1, 4, 11, 25, 32, 39), strikes=range(60, 141),
                       request_s=1.0)
    short_old = _world(tmp_path, "so", days=(1, 4, 11, 25, 32, 39), strikes=range(60, 141),
                       request_s=1.0, priority=False)
    for w in (short_new, short_old):
        assert w.read() is not None
    hot_requests = sum(-(-len(a[2]) // SYMBOLS_PER_REQUEST) for a in short_new.hot_calls())
    assert hot_requests == sum(-(-len(a[2]) // SYMBOLS_PER_REQUEST) for a in short_old.hot_calls()), \
        "the window cost the hot band a request"
    prio = _priority_set(short_new.rows)
    [(_to, _cap, asked)] = short_new.warm_calls()
    assert 0 < len(asked) < 120, "the budget did not bind: the fixture is wrong"
    assert all(s in prio for s in asked), "a short budget spent a request on the rest before the window"
    [(_to, _cap, old_asked)] = short_old.warm_calls()
    assert not all(s in prio for s in old_asked), "the control already asked the window first"


def test_an_empty_priority_class_gave_its_slots_back(tmp_path):
    """No contract inside the window (days 200 to 300) is the tier as it was: the same 120 warm
    symbols in the same order. A class smaller than its quota gives the unused slots to the rest, and a
    rest smaller than its quota gives them to the window; the total is always the same."""
    nothing = _world(tmp_path, "none", window=dict(WINDOW, priority_min_dte=200, priority_max_dte=300))
    plain = _world(tmp_path, "plain", priority=False)
    for w in (nothing, plain):
        assert w.read() is not None
    assert nothing.warm_calls()[0][0] == plain.warm_calls()[0][0], \
        "an empty window changed the order of the warm tier"

    b = _world(tmp_path, "unit").builder
    prio = [f"P{i:03d}" for i in range(100)]
    rest = [f"R{i:03d}" for i in range(100)]
    n = SYMBOLS_PER_REQUEST
    assert b._warm_slice(prio, rest, 6) == prio[:PRIO_SYMS] + rest[:REST_SYMS]
    assert b._warm_slice(prio[:10], rest, 6) == prio[:10] + rest[:110], "a short class kept its slots"
    assert b._warm_slice(prio, rest[:10], 6) == prio[:110] + rest[:10], "a short rest kept its slots"
    assert b._warm_slice([], rest, 6) == rest[:120]
    assert b._warm_slice(prio, [], 6) == prio[:120]
    assert b._warm_slice(prio[:5], rest[:5], 6) == prio[:5] + rest[:5]
    assert b._warm_slice(prio, rest, 0) == []
    for cap in range(0, 13):
        for p in (0, 7, 100, 400):
            for r in (0, 7, 100, 400):
                got = b._warm_slice([f"P{i:03d}" for i in range(p)],
                                    [f"R{i:03d}" for i in range(r)], cap)
                assert len(got) <= cap * n, "more symbols than the warm cap allows"
                assert len(got) == min(cap * n, p + r), "a slot was left unused with symbols waiting"
                assert len(set(got)) == len(got)


def test_a_priority_quota_starved_the_rest_of_the_warm_band(tmp_path):
    """The window is bigger than its four batches (so it could take every slot), and the rest still
    gets its two batches a read, every read, and is swept: each rest symbol is asked within a bounded
    number of reads."""
    w = _world(tmp_path, "starve")
    prio = _priority_set(w.rows)
    rest_seen: set[str] = set()
    warm_rest = None
    for reads in range(1, 9):
        assert w.read() is not None
        _to_ask, _cap, asked = w.warm_calls()[-1]
        rest_asked = [s for s in asked if s not in prio]
        assert len(rest_asked) >= REST_SYMS, f"the rest got {len(rest_asked)} symbols on read {reads}"
        rest_seen.update(rest_asked)
        if warm_rest is None:
            warm_rest = {s for s in _warm_symbols(w.rows) if s not in prio}
    sweep_reads = -(-len(warm_rest) // REST_SYMS)
    assert len(rest_seen) >= min(len(warm_rest), REST_SYMS * 8) * 0.95, "the rest was asked the same symbols again"
    assert sweep_reads >= 9, "the fixture's rest is too small to show the sweep"


def test_the_warm_request_count_did_not_change(tmp_path):
    """The priority class moves requests between symbols, never adds one: over five reads the option
    requests are the same number with and without the window, read by read."""
    new, old = _world(tmp_path, "cn"), _world(tmp_path, "co", priority=False)
    counts = {"new": [], "old": []}
    for _ in range(5):
        for name, w in (("new", new), ("old", old)):
            before = w.reader.options_requests
            assert w.read() is not None
            counts[name].append(w.reader.options_requests - before)
    assert counts["new"] == counts["old"], counts
    assert all(c > 0 for c in counts["new"])
    for w in (new, old):
        assert all(cap == WARM_REQUESTS_FALLBACK and len(to) <= 120 for to, cap, _a in w.warm_calls())   # 26 Nov 2026 (R1 step 1)


def test_a_partial_priority_window_was_accepted():
    """Refused with a reason, never completed: a window of one number is a caller's bug."""
    with pytest.raises(ValueError):
        SelectionBand(priority_min_dte=14)
    with pytest.raises(ValueError):
        SelectionBand(priority_min_dte=14, priority_max_dte=90, priority_delta_min=0.08)
    with pytest.raises(ValueError):
        SelectionBand(**dict(WINDOW, priority_min_dte=True))
    assert not SelectionBand().has_priority and SelectionBand(**WINDOW).has_priority


def test_an_inverted_priority_window_failed_the_boot_or_took_a_slot(tmp_path):
    """Two ``long_term`` dials that each pass their own bounds can be inverted (``long_term_min_dte``
    100 and ``long_term_max_dte`` 14 find no contract either). That must not fail the boot with a
    ValueError, and it must not take a warm slot: the window holds no contract and the warm tier is
    asked exactly as without a window."""
    for window in (dict(WINDOW, priority_min_dte=100, priority_max_dte=14),
                   dict(WINDOW, priority_delta_min=0.7, priority_delta_max=0.1)):
        band = SelectionBand(hot_max_dte=21, warm_max_dte=90, **window)
        assert band.has_priority
        inverted = _world(tmp_path, f"inv{window['priority_min_dte']}{window['priority_delta_min']}",
                          window=window)
        plain = _world(tmp_path, f"plain{window['priority_min_dte']}{window['priority_delta_min']}",
                       priority=False)
        for w in (inverted, plain):
            assert w.read() is not None
        assert inverted.warm_calls()[0][0] == plain.warm_calls()[0][0]
        assert inverted.builder.last_cycle_stats["prio_size"] == 0


@pytest.mark.parametrize("bad", [-1, 10, 2.5, True, "3"])    # 7 was refused at the cap of 6; 26 Nov 2026 (R1 step 1): the cap is 9, so 10
def test_a_bad_warm_priority_batch_count_was_accepted(bad, tmp_path):
    with pytest.raises(ValueError):
        WebullChainBuilder(FakeReader(), tmp_path, rate_ledger_dir=tmp_path / "rate",
                           warm_priority_batches=bad)


# ================================================================== the log
def test_the_chain_log_line_no_longer_matches_the_monitor(tmp_path, caplog):
    """The data-quality monitor reads ``webull_chain: hot a/b warm c/d ... N requests in Ts, age As``.
    That line is written exactly as before (the monitor's own pattern matches it, with the numbers of
    this read), once a read, and the priority age is a SEPARATE line that does not start like it, so
    the monitor can neither lose the read nor take the new line for one."""
    w = _world(tmp_path, "log")
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(3):
            assert w.read() is not None
    messages = [r.getMessage() for r in caplog.records]
    reads = [m for m in messages if m.startswith("webull_chain: hot ") and "warm" in m]
    assert len(reads) == 3, reads
    for m in reads:
        found = MONITOR_READ_OK.match(m)
        assert found, f"the read line no longer matches the monitor: {m!r}"
        hot_ok, hot_asked, warm_ok, warm_asked, requests, _secs, age = found.groups()
        assert int(hot_ok) <= int(hot_asked) and int(warm_ok) <= int(warm_asked)
        assert int(requests) > 0 and int(age) >= 0
        # the exact template, field by field
        assert re.fullmatch(
            r"webull_chain: hot \d+/\d+ warm \d+/\d+ tradeable \d+/\d+, \d+ requests in [\d.]+s, "
            r"age -?\d+s \((?:measured_stamps|declared_delay): measured (?:\d+s|none), declared "
            r"(?:\d+s|none)\), stock (?:\d+s|unstamped|none), spot [\d.]+", m), m
    priority = [m for m in messages if m.startswith("webull_chain: warm priority")]
    assert len(priority) == 3, "the age of the priority rows was not logged once a read"
    for m in priority:
        assert not MONITOR_READ_OK.match(m), "the monitor would read the priority line as a read"
        assert re.fullmatch(
            r"webull_chain: warm priority: asked \d+ of \d+, rows held \d+ of \d+, age \(vendor stamp\) "
            r"p50 (?:\d+s|none) p90 (?:\d+s|none) max (?:\d+s|none), fetched p90 (?:\d+s|none), "
            r"unstamped \d+, warm rows held \d+ of \d+", m), m
        # not one of the monitor's error strings either
        for error in ("rate limited (HTTP 429)", "fetch failed unexpectedly",
                      "could not count a snapshot outcome", "a snapshot batch of"):
            assert error not in m


def test_no_window_wrote_no_priority_line(tmp_path, caplog):
    """A caller that names no window gets the log it always had: no priority line, and stats that say
    "no window" (a size of 0) and not an age of zero."""
    w = _world(tmp_path, "nolog", priority=False)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    assert not [r for r in caplog.records if "warm priority" in r.getMessage()]
    stats = w.builder.last_cycle_stats
    assert stats["prio_size"] == 0 and stats["prio_age_p90_s"] is None and stats["prio_rows"] is None


def test_the_priority_rows_age_was_not_in_the_cycle_stats(tmp_path):
    """``last_cycle_stats`` carries the window's size, what was asked and answered, how many rows the
    book holds, and the age of those rows by the vendor's own stamp (the age R9 reads): here the fake
    vendor stamps every answer 2 s before the read it answers."""
    w = _world(tmp_path, "stats")
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    prio = _priority_set(w.rows)
    warm = _warm_symbols(w.rows)
    assert stats["prio_size"] == len(prio & warm)
    assert stats["prio_asked"] == PRIO_SYMS and stats["prio_answered"] == PRIO_SYMS
    assert stats["prio_rows"] == PRIO_SYMS, "the first read holds the 80 it asked"
    # `_listing` answers are stamped 2 s before `read`'s clock (the fake stamps at answer time)
    assert stats["prio_age_p50_s"] == stats["prio_age_p90_s"] == stats["prio_age_max_s"] == 2.0
    assert stats["prio_unstamped"] == 0
    # unknown is not zero: before the warm pass ran, or on a refused read, these are `None`
    refused = _world(tmp_path, "refused")
    refused.reader.lose_every = 0
    refused.reader.answers = {}
    assert refused.read() is None
    r = refused.builder.last_cycle_stats
    assert r["prio_asked"] is None and r["prio_rows"] is None and r["prio_age_p90_s"] is None


def test_the_price_of_the_split_to_the_rest_of_the_warm_tier_was_not_logged(tmp_path, caplog):
    """C5 of the review. 4/2 gives the rest of the warm tier a third of the batches; whether that costs the
    book its wings and its GEX strikes was invisible, because only the window was logged. The warm
    priority line (appended to, never reshaped: the monitor reads the ``hot ...`` line) and
    ``last_cycle_stats`` now say how many warm rows the book holds of how many the tier has."""
    w = _world(tmp_path, "price")
    warm = _warm_symbols(w.rows)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(3):
            book = w.read()
            assert book is not None
    stats = w.builder.last_cycle_stats
    held = sum(1 for q in book.quotes if q.occ_symbol in warm)
    assert stats["warm_tier_size"] == len(warm) and stats["warm_rows_held"] == held
    assert 0 < held < len(warm), "the fixture's tier is too small to show a price"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("webull_chain: warm priority")][-1]
    assert line.endswith(f", warm rows held {held} of {len(warm)}"), line
    # unknown is not zero: a refused read never reached the warm pass
    refused = _world(tmp_path, "price_refused")
    refused.reader.answers = {}
    assert refused.read() is None
    r = refused.builder.last_cycle_stats
    assert r["warm_tier_size"] is None and r["warm_rows_held"] is None
    # no window: the numbers are still recorded (the line is the window's, so none is written)
    plain = _world(tmp_path, "price_plain", priority=False)
    assert plain.read() is not None
    assert plain.builder.last_cycle_stats["warm_tier_size"] == len(warm)
    assert plain.builder.last_cycle_stats["warm_rows_held"] == 120


def _restamp(world, whens):
    """Give some answers a vendor stamp of the test's choosing: ``whens[symbol]`` is a function of the
    instant of the read that returns the ``quote_time`` (or ``None``)."""
    for sym, when in whens.items():
        original = world.reader.answers[sym]

        def make(original=original, when=when):
            return dataclasses.replace(original(), quote_time=when(world.state["t"]))

        world.reader.answers[sym] = make


def test_a_priority_row_without_a_usable_stamp_was_aged_at_zero(tmp_path, caplog):
    """Unknown is not zero. A priority row whose vendor stamp is absent, naive (no zone) or ahead of this
    machine's clock by more than the skew bound has an UNKNOWN age. It is counted as unstamped and left
    out of the percentiles; it is not a row of age zero (which would pull p50 and p90 down and make the
    window look fresher than it is), and it is still a row the book holds. The first 60 window
    symbols are asked on the first read; the first three get the three bad stamps, the other 57 get
    ages 13 to 69 s, so a zero in the list moves the 50th percentile."""
    w = _world(tmp_path, "unstamped")
    first = sorted(_priority_set(w.rows) & _warm_symbols(w.rows))[:PRIO_SYMS]
    naive = dt.datetime(2026, 9, 24, 14, 0)
    whens = {first[0]: lambda t: None, first[1]: lambda t: naive,
             first[2]: lambda t: t + dt.timedelta(hours=1)}
    whens.update({sym: (lambda t, i=i: t - dt.timedelta(seconds=10 + i))
                  for i, sym in enumerate(first) if i >= 3})
    _restamp(w, whens)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["prio_asked"] == PRIO_SYMS and stats["prio_rows"] == PRIO_SYMS, \
        "an unstamped row left the book"
    assert stats["prio_unstamped"] == 3
    assert (stats["prio_age_p50_s"], stats["prio_age_p90_s"], stats["prio_age_max_s"]) == (51.0, 82.0, 89.0)
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("webull_chain: warm priority")]
    assert len(line) == 1 and "unstamped 3" in line[0] and "p50 51s p90 82s max 89s" in line[0], line

    # Nothing usable at all: no percentile is invented. Every row is unstamped, the ages are None.
    none = _world(tmp_path, "nostamp")
    _restamp(none, {s: (lambda t: None) for s in sorted(_priority_set(none.rows) & _warm_symbols(none.rows))[:PRIO_SYMS]})
    assert none.read() is not None
    s = none.builder.last_cycle_stats
    assert s["prio_rows"] == PRIO_SYMS and s["prio_unstamped"] == PRIO_SYMS
    assert s["prio_age_p50_s"] is None and s["prio_age_p90_s"] is None and s["prio_age_max_s"] is None


def test_the_priority_window_used_the_utc_date_in_the_evening(tmp_path):
    """The market's date is Eastern, never UTC (CLAUDE.md section 2). At 19:30 ET in November the UTC
    date is already tomorrow. The window's days to expiry are counted from the Eastern date, so a
    window of exactly 14 days holds the contract 14 Eastern days out, not 13 or 15. Counted from the UTC
    date, the 14-day contract is read as 13 days (out) and the 15-day one as 14 (in): the window moves by
    a day, the same mistake that priced every option one session short."""
    evening = dt.datetime(2026, 11, 19, 0, 30, tzinfo=dt.UTC)        # Wed 18 Nov, 19:30 ET
    assert evening.date() != market_date(evening), "the instant is not an Eastern evening"
    asof = market_date(evening)
    rows = {}
    for days in (13, 14, 15):
        expiry = asof + dt.timedelta(days=days)
        rows[days] = ListingRow(_occ(expiry, "C", 100.0), "TSLA", expiry, "C", 100.0)
    band = SelectionBand(hot_max_dte=21, warm_max_dte=90, priority_min_dte=14, priority_max_dte=14,
                         priority_delta_min=0.0, priority_delta_max=1.0)
    (tmp_path / "eve").mkdir()
    builder = WebullChainBuilder(FakeReader(), tmp_path / "eve", rate_ledger_dir=tmp_path / "eve" / "rate",
                                 band=band)
    inside = builder._priority_symbols(list(rows.values()), SPOT, evening)
    assert inside == {rows[14].occ_symbol}, sorted(inside)
    # and at noon, when both dates agree, the same answer: the evening is not a special case
    noon = dt.datetime(2026, 11, 18, 17, 0, tzinfo=dt.UTC)
    assert noon.date() == market_date(noon)
    assert builder._priority_symbols(list(rows.values()), SPOT, noon) == {rows[14].occ_symbol}


def test_a_stamp_that_stopped_moving_looked_like_a_slow_rotation(tmp_path, caplog):
    """The vendor-stamp age cannot tell a slow rotation (the window is asked too seldom) from a stamp
    that stopped moving (the vendor re-serves the same quote time). The priority line also says when
    each row was FETCHED (``fetched p90``, from the builder's own arrival clock). Here every answer
    carries the same stamp 1,000 s before the first read, so the vendor age is 1,060 s at the second
    read; but 80 rows arrived on the first read (60 s old) and 80 on the second (0 s old), so the
    fetched p90 is 60 s: the rotation is fine and the stamp is the problem."""
    w = _world(tmp_path, "stuck")
    stuck = NOW - dt.timedelta(seconds=1000)
    _restamp(w, {sym: (lambda t: stuck) for sym in _priority_set(w.rows)})
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(2):
            assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["prio_rows"] == 2 * PRIO_SYMS
    assert stats["prio_age_p90_s"] == 1060.0 and stats["prio_age_max_s"] == 1060.0
    assert stats["prio_fetched_p90_s"] == 60.0
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("webull_chain: warm priority")][-1]
    assert "p90 1060s" in line and "fetched p90 60s" in line, line


def test_a_row_with_no_arrival_time_was_given_a_fetched_age(tmp_path):
    """A priority row in the book with no recorded arrival has an unknown fetched age: it is left out
    of the fetched percentile, never counted as just fetched."""
    w = _world(tmp_path, "noarrival")
    assert w.read() is not None
    for sym in list(w.builder._warm_received_at):
        del w.builder._warm_received_at[sym]
    stats = w.builder.last_cycle_stats
    assert stats["prio_fetched_p90_s"] == 0.0           # the first read: every row arrived just now
    builder = w.builder
    builder._log_warm_priority(frozenset(w.builder._warm_cache), dict(builder._warm_cache),
                               w.state["t"], w.state["t"])
    assert builder.last_cycle_stats["prio_fetched_p90_s"] is None


def test_a_truthy_long_term_enabled_that_is_not_true_got_a_priority_window(tmp_path, monkeypatch):
    """Every other reader of ``long_term_enabled`` in ``app.py`` tests ``is True``, so a settings row
    that holds a string (``"false"`` is truthy) or a number does not turn the strategy on. The
    band must agree: it passes a window only for ``True``."""
    import tbot.app as app_module
    real_load = app_module.load_config

    def load(env=None):
        config = real_load(env)
        config["long_term_enabled"] = "false"            # truthy, and not True
        return config

    monkeypatch.setattr(app_module, "load_config", load)
    band = _band_given_to_the_builder(tmp_path, monkeypatch)
    assert not band.has_priority


# ================================================================== the model
def _run_model(tmp_path, sub, *, priority, batches=None, reads=40, lose_every=10):
    """40 reads a minute apart. One warm batch in ``lose_every`` is lost (R3: 95 of 105-120 warm
    symbols answered a read). Returns the age of every window row in every book after read 15 (the
    warm-up), by the vendor's own stamp, the age R9 reads."""
    w = _world(tmp_path, sub, priority=priority, lose_every=lose_every,
               warm_priority_batches=batches)
    window = _priority_set(w.rows)
    ages: list[float] = []
    for i in range(reads):
        book = w.read()
        assert book is not None
        if i >= 15:
            held = {q.occ_symbol: q for q in book.quotes}
            for sym in window:
                q = held.get(sym)
                # A window row the book does not hold at all is as bad as a stale one: R9 has no
                # row to read and `long_term` finds no contract. It counts as older than any limit.
                ages.append(float("inf") if q is None or q.quoted_at is None
                            else (book.ingest_ts - q.quoted_at).total_seconds())
    return sorted(ages), len(window)


def _p90(values):
    return values[min(len(values) - 1, -(-9 * len(values) // 10) - 1)]


def test_the_warm_sweep_let_the_long_term_window_go_stale_for_ten_minutes(tmp_path):
    """R3's model, on this fixture: a warm tier of about 1,000, the window about 250 of it, one warm
    batch in ten lost. As the warm tier was (one rotation, stalest first) the window's rows are, at the
    90th percentile, older than R9's 300 s limit. With the window read first, 4 of 6 batches (3 of 6
    until the 20 Nov 2026 build), the 90th percentile is under 300 s. It is a MODEL; the live number is
    measured, and on 19 Nov at 3/3 it was a median of 487 s."""
    old_ages, size = _run_model(tmp_path, "old", priority=False)
    new_ages, _ = _run_model(tmp_path, "new", priority=True)
    assert 200 <= size <= 300
    assert _p90(old_ages) > 300, f"the model no longer shows the old staleness: {_p90(old_ages)}"
    assert _p90(new_ages) < 300, f"the window is still stale at the 90th percentile: {_p90(new_ages)}"
    assert new_ages


def test_the_priority_window_was_not_swept_inside_300s(tmp_path):
    """N5 (20 Nov 2026): 4 priority batches of 6, 3 before. With every read asking the warm tier and
    one warm batch in ten lost, one read a minute, the 90th percentile of the window's age is under
    300 s at 4/2 and lower than at 3/3. On THIS fixture it is 242 s at 3/3 and 182 s at 4/2 (the design
    brief's calibrated model gives about 360 s and 265 s: another fixture, the same direction). It is a
    model; it does not say the live window clears 300 s when the hot band takes the whole budget in 4
    reads in 10 (the design's phase 2: about 480 s at 4/2), which is why Friday's ``warm priority`` lines
    decide and not this test."""
    three, _ = _run_model(tmp_path, "b3", priority=True, batches=3)
    four, size = _run_model(tmp_path, "b4", priority=True, batches=4)
    assert WARM_PRIORITY_FALLBACK == 4, "the split of a read not known to be clean is not 4/2"   # 26 Nov 2026 (R1 step 1): 4 is the fallback
    assert 200 <= size <= 300
    assert _p90(four) <= 300, f"one pass of the window was not swept inside 300 s: {_p90(four)}"
    assert _p90(four) < _p90(three), (_p90(four), _p90(three))
    # the shipped default is the 4/2 of the model, not a number this test passed in
    shipped, _ = _run_model(tmp_path, "b_default", priority=True)
    assert shipped == four


def test_the_rest_of_the_warm_tier_stayed_inside_its_retention(tmp_path):
    """The price of the quota. The rest of the warm tier gets a third of the batches (two of six), so
    it is swept more slowly; its rows must still be mostly held (the cache keeps a row 900 s from its
    arrival). On this fixture the books hold 98 percent of the warm tier on average after the warm-up at
    3/3 and 90 percent at 4/2 (the design brief's model on its own fixture: 95 and 87). The bar moves from
    90 to 85 percent: the price of N5, said here and in CLAUDE.md. A lost strike is a missing row, never a
    stale one. A fall below 85 percent is the signal to go back to 3/3.

    **What this bar does NOT say (review C5).** Every read in this fixture reaches the warm pass. On 19 Nov
    about 42 percent of the reads after 10:06 did not (the hot band took the whole budget), and the review's
    model at 58 percent of reads reaching warm gives about 0.66 held at 3/3 and 0.54 at 4/2 (a model, not
    a measurement): this bar guards an optimistic case and says nothing about the live figure. The live
    figure is ``warm_rows_held`` of ``warm_tier_size`` on the ``warm priority`` line and in
    ``last_cycle_stats``, which Friday reads."""
    w = _world(tmp_path, "ret", lose_every=10)
    warm = _warm_symbols(w.rows)
    held: list[int] = []
    for i in range(40):
        book = w.read()
        assert book is not None
        if i >= 20:
            held.append(sum(1 for q in book.quotes if q.occ_symbol in warm))
    assert sum(held) / len(held) >= 0.85 * len(warm), (sum(held) / len(held), len(warm))


# ================================================================== the price cap (N23 P3, 20 Nov 2026)
CAP = 12.5          # `long_term_max_cost_per_contract` 1,000 / 100 x 1.25 (the integrator's app.py hunk)
DEAR_ASK, CHEAP_ASK = 50.0, 5.0


def _price(world, asks: dict) -> None:
    """Give some answers an ask of the test's choosing (the fake vendor otherwise answers 1.10)."""
    for sym, ask in asks.items():
        original = world.reader.answers[sym]

        def make(original=original, ask=ask):
            a = original()
            return dataclasses.replace(a, quote=dataclasses.replace(a.quote, ask=ask))

        world.reader.answers[sym] = make


def _capped_world(tmp_path, sub, *, cap=CAP, half_dear=True, **kw):
    """A world whose window rows are priced: every other window symbol (sorted) is dear, the rest cheap.
    Returns (world, window symbols in the warm tier, the dear ones)."""
    window = dict(WINDOW, priority_max_ask=cap) if cap is not None else WINDOW
    w = _world(tmp_path, sub, window=window, **kw)
    warm_window = sorted(_priority_set(w.rows) & _warm_symbols(w.rows))
    dear = set(warm_window[::2]) if half_dear else set()
    _price(w, {s: (DEAR_ASK if s in dear else CHEAP_ASK) for s in warm_window})
    return w, warm_window, dear


def test_the_priority_class_spent_its_batches_on_contracts_nobody_could_afford(tmp_path):
    """The mistake (data-coverage brief, P3): only about half of the window is a contract the account
    could buy (the ask is under the long_term cap), yet every window symbol took a reserved slot. Run the
    window round once (three reads of 80; the fourth asks the 14 never asked, then the stalest again).
    With the cap, a symbol whose last answer (not older than 900 s) was dear is no longer in the class, so
    the fourth read's 80 reserved slots hold none of them; without the cap they hold some."""
    capped, window, dear = _capped_world(tmp_path, "cap")
    free, _w, _d = _capped_world(tmp_path, "free", cap=None)
    for w in (capped, free):
        for _ in range(3):
            assert w.read() is not None
    known_dear = set()
    for to_ask, _cap, _asked in capped.warm_calls():
        known_dear |= {s for s in to_ask if s in dear}
    assert len(known_dear) > 60, "the fixture asked too few dear contracts to show the cap"
    for w in (capped, free):
        assert w.read() is not None
    fourth = capped.warm_calls()[-1][0][:PRIO_SYMS]
    assert len(fourth) == PRIO_SYMS
    assert not [s for s in fourth if s in known_dear], "a contract known to be dear took a reserved slot"
    assert set(fourth) <= set(window), "a reserved slot went outside the window"
    control = free.warm_calls()[-1][0][:PRIO_SYMS]
    assert [s for s in control if s in known_dear], "the control (no cap) did not re-ask dear contracts"
    assert capped.builder.last_cycle_stats["prio_dear"] == len(known_dear)
    assert free.builder.last_cycle_stats["prio_dear"] == 0


def test_an_unseen_contract_was_dropped_from_the_priority_class_as_too_dear(tmp_path):
    """Unknown is not dear. A window symbol with no cached answer stays in the class whatever it will
    cost: on the first read (empty cache) the whole window is in, nothing is dear, and the reserved
    slots hold window symbols exactly as without a cap."""
    capped, _window, _dear = _capped_world(tmp_path, "unseen")
    free, _w, _d = _capped_world(tmp_path, "unseen_free", cap=None)
    for w in (capped, free):
        assert w.read() is not None
    assert capped.builder.last_cycle_stats["prio_dear"] == 0
    assert capped.warm_calls()[0][0] == free.warm_calls()[0][0], "an unseen contract left the class"
    assert capped.builder.last_cycle_stats["prio_size"] == free.builder.last_cycle_stats["prio_size"]


def test_a_dear_contract_stayed_out_of_every_batch_for_ever(tmp_path):
    """A contract that was dear when last looked at is not lost to the book. (1) Its cached row is good
    for 900 s: older than that it is unknown again and back in the class (the cache is only pruned AFTER
    the read's classification, so the age is checked here, not assumed). (2) A row that is now cheap is
    in the class again at once. (3) In the live loop the rest class re-asks it within the rotation."""
    w, window, dear = _capped_world(tmp_path, "forever")
    assert w.read() is not None
    now = w.state["t"]
    b = w.builder
    rows = [r for r in w.rows if r.occ_symbol in set(window)]
    sym = sorted(dear & set(b._warm_cache))[0]
    asked_at = b._warm_received_at[sym]
    assert asked_at == now and b._warm_cache[sym].quote.ask == DEAR_ASK
    assert sym not in b._priority_symbols(rows, SPOT, now + dt.timedelta(seconds=1))
    assert sym not in b._priority_symbols(rows, SPOT, asked_at + dt.timedelta(seconds=899))
    assert sym in b._priority_symbols(rows, SPOT, asked_at + dt.timedelta(seconds=901)), \
        "a row older than the cache's retention still kept a contract out of the class"
    cheaper = dataclasses.replace(b._warm_cache[sym],
                                  quote=dataclasses.replace(b._warm_cache[sym].quote, ask=CHEAP_ASK))
    b._warm_cache[sym] = cheaper
    assert sym in b._priority_symbols(rows, SPOT, now + dt.timedelta(seconds=1)), \
        "a contract that is cheap now stayed out of the class"

    # (3) the loop: a dear contract asked on read 1 is asked again by the rest class (or, once its
    # row is 900 s old, by the class) inside 25 reads.
    loop, _wnd, loop_dear = _capped_world(tmp_path, "forever_loop")
    assert loop.read() is not None
    victim = sorted(loop_dear & set(loop.builder._warm_cache))[0]
    again = False
    for _ in range(25):
        assert loop.read() is not None
        if victim in loop.warm_calls()[-1][2]:
            again = True
            break
    assert again, "a contract that was dear once was never asked again"


def test_a_window_with_no_cap_ordered_the_warm_tier_as_before(tmp_path):
    """``priority_max_ask`` None (the default): the order of the warm tier is the 9b order byte for byte,
    whatever the asks are. Two worlds, one with half the window dear and one with every ask cheap, both
    with no cap, ask the same symbols in the same order for five reads."""
    dear_world, _w, _d = _capped_world(tmp_path, "nocap_dear", cap=None)
    cheap_world, _w2, _d2 = _capped_world(tmp_path, "nocap_cheap", cap=None, half_dear=False)
    for _ in range(5):
        assert dear_world.read() is not None and cheap_world.read() is not None
    assert [a[0] for a in dear_world.warm_calls()] == [a[0] for a in cheap_world.warm_calls()]
    assert SelectionBand(**WINDOW).priority_max_ask is None
    assert dear_world.builder.last_cycle_stats["prio_dear"] == 0


@pytest.mark.parametrize("bad", [0, 0.0, -1.0, float("nan"), float("inf"), True, "12.5"])
def test_a_bad_priority_price_cap_was_accepted(bad):
    """Refused with a reason, never moved into range."""
    with pytest.raises(ValueError):
        SelectionBand(**WINDOW, priority_max_ask=bad)


def test_a_priority_price_cap_without_a_window_was_accepted():
    """A cap on a class that does not exist is a caller's bug, as a partial window is."""
    with pytest.raises(ValueError):
        SelectionBand(priority_max_ask=12.5)
    assert SelectionBand(**WINDOW, priority_max_ask=12.5).priority_max_ask == 12.5


def test_a_zero_ask_was_called_dear(tmp_path):
    """A cached row with no ask (0.0, the vendor's one-sided quote) is not a dear contract: unknown is
    not dear, so it stays in the class."""
    w, _window, _dear = _capped_world(tmp_path, "zero")
    assert w.read() is not None
    b = w.builder
    sym = sorted(b._warm_cache)[0]
    b._warm_cache[sym] = dataclasses.replace(
        b._warm_cache[sym], quote=dataclasses.replace(b._warm_cache[sym].quote, ask=0.0))
    assert b._known_dear(sym, CAP, w.state["t"]) is False


@pytest.mark.parametrize("ask", [None, float("nan"), float("inf"), True, "50", object()])
def test_an_unknown_ask_was_called_dear(tmp_path, ask):
    """C4 of the review (mutant M6b). An ask that is not a number (None, NaN, infinity, a bool, a string,
    anything else) is UNKNOWN, never dear: the contract stays in the class. A fake that treats it as dear
    would cap a contract on data nobody has."""
    w, _window, _dear = _capped_world(tmp_path, "unknownask")
    assert w.read() is not None
    b = w.builder
    sym = sorted(b._warm_cache)[0]
    quote = dataclasses.replace(b._warm_cache[sym].quote, ask=ask)
    b._warm_cache[sym] = dataclasses.replace(b._warm_cache[sym], quote=quote)
    assert b._known_dear(sym, CAP, w.state["t"]) is False


def test_a_row_with_no_recorded_arrival_was_called_known(tmp_path):
    """C4 (mutant M6c). A cached answer whose arrival this builder did not record has an unknown age, and
    unknown is not young: it is not "known dear" however dear its ask, so its contract stays in the class
    (the prune drops such a row for the same reason)."""
    w, window, dear = _capped_world(tmp_path, "noarrival_dear")
    assert w.read() is not None
    b = w.builder
    sym = sorted(dear & set(b._warm_cache))[0]
    assert b._warm_cache[sym].quote.ask == DEAR_ASK and b._known_dear(sym, CAP, w.state["t"]) is True
    del b._warm_received_at[sym]
    assert b._known_dear(sym, CAP, w.state["t"]) is False
    rows = [r for r in w.rows if r.occ_symbol in set(window)]
    assert sym in b._priority_symbols(rows, SPOT, w.state["t"] + dt.timedelta(seconds=1))


def test_the_cost_cap_was_read_from_the_wrong_key(tmp_path, monkeypatch):
    """JOIN TEST for the integrator's ``app.py`` hunk (N23 P3). The cap the band is given is the
    ``long_term_max_cost_per_contract`` dial in dollars a contract, per share (/ 100), with 25 percent of
    margin: 1,000 gives 12.5. It is passed only where the window is (``long_term_enabled`` true), so a prod
    profile and a disabled ``long_term`` pass none. RED in the group's worktree until the join hunk is in."""
    from tbot.config import load_config
    config = load_config({})
    band = _band_given_to_the_builder(tmp_path, monkeypatch)
    assert band.priority_max_ask == pytest.approx(config["long_term_max_cost_per_contract"] / 100.0 * 1.25)
    assert band.priority_max_ask == pytest.approx(12.5)
    (tmp_path / "off").mkdir()
    (tmp_path / "prod").mkdir()
    off = _band_given_to_the_builder(tmp_path / "off", monkeypatch, TBOT_LONG_TERM_ENABLED="false")
    assert off.priority_max_ask is None
    prod = _band_given_to_the_builder(tmp_path / "prod", monkeypatch, TBOT_PROFILE="prod")
    assert prod.priority_max_ask is None


# ================================================================== app.py hands the window in
def _band_given_to_the_builder(tmp_path, monkeypatch, **env):
    """Build the application with the chain armed and a fake reader, and return the ``band`` that
    ``app.py`` handed the chain builder. The builder is the real one, wrapped to read its arguments."""
    import tbot.app as app_module
    from tests.test_webull_chain_wiring import _FakeReader
    given = []

    class _Spy(WebullChainBuilder):
        def __init__(self, *args, **kwargs):
            given.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(app_module, "WebullChainBuilder", _Spy)
    app = app_module.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                            "TBOT_WEBULL_CHAIN": "1", **env}, quotes_source=_FakeReader())
    try:
        assert len(given) == 1, "the chain builder was not built once"
        return given[0]["band"]
    finally:
        app.close()


def test_the_long_term_window_never_reached_the_chain_builder(tmp_path, monkeypatch):
    """On paper, with ``long_term_enabled``, the band ``app.py`` passes names ``long_term``'s own
    pick window: its days (``long_term_min_dte`` to ``long_term_max_dte``) and the traded delta band
    (``single_leg_delta_min`` to ``_max``), the values ``pick_contract`` selects with. The hot band
    stays at 21 days and the warm band at ``chain_warm_max_dte``."""
    from tbot.config import load_config
    config = load_config({})
    band = _band_given_to_the_builder(tmp_path, monkeypatch)
    assert band.has_priority
    assert band.priority_min_dte == config["long_term_min_dte"] == 14
    assert band.priority_max_dte == config["long_term_max_dte"] == 90
    assert band.priority_delta_min == config["single_leg_delta_min"] == 0.08
    assert band.priority_delta_max == config["single_leg_delta_max"] == 0.65
    assert band.hot_max_dte == 21 and band.warm_max_dte == config["chain_warm_max_dte"]


def test_a_disabled_long_term_still_got_a_priority_window(tmp_path, monkeypatch):
    """Nothing is read first for a strategy that is off: with ``long_term_enabled`` false the band
    names no window and the warm tier is as it was."""
    band = _band_given_to_the_builder(tmp_path, monkeypatch, TBOT_LONG_TERM_ENABLED="false")
    assert not band.has_priority
    assert band.priority_min_dte is None and band.priority_delta_max is None


def test_a_prod_profile_got_a_priority_window(tmp_path, monkeypatch):
    """A prod profile pins ``long_term_enabled`` off (``LONG_TERM_PINNED``), so it passes no window,
    and its hot band stays at 45 days. Not a lock in this module: the window is empty there because
    the strategy is."""
    band = _band_given_to_the_builder(tmp_path, monkeypatch, TBOT_PROFILE="prod")
    assert not band.has_priority
    assert band.hot_max_dte == 45


def test_the_priority_window_was_read_from_the_config_at_boot_only():
    """The window is a value in the band, passed once when the builder is made; nothing in the
    builder reads a config, an environment variable or a settings row."""
    source = Path(wc.__file__).read_text()
    assert "load_config" not in source
    assert "from tbot.config" not in source and "import tbot.config" not in source
    assert "from tbot.storage" not in source
