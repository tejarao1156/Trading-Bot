"""The Webull primary-chain builder: universe selection and book assembly.

Every test here is named after the mistake it guards against, per the design
(``docs/audit/DESIGN-webull-primary-chain.md`` section 6, build group G2), and
is built against a fake reader satisfying :class:`~tbot.data.webull_chain.
ChainReader` -- never a real network call, never the credentialed SDK.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import tempfile
from pathlib import Path

import pytest

from tbot.compute.gex import compute_gex, gamma_profile, zero_gamma_level
from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote, parse_cboe, parse_occ_symbol
from tbot.data.chain_router import SourceNotDue
from tbot.data.webull_chain import (
    COLD_IV,
    LISTING_REQUESTS_PER_60S,
    SNAPSHOT_REQUESTS_PER_60S,
    SYMBOLS_PER_REQUEST,
    WARM_REQUESTS_PER_CYCLE,
    ListingRow,
    StockPrint,
    WebullChainBuilder,
    select_universe,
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
    """A :class:`~tbot.data.webull_chain.ChainReader` built for a test.

    ``listing_pages`` is a list of raw-row pages; the last page's next key is
    always ``None``. ``answers`` maps an OCC symbol to a :class:`VendorAnswer`
    the reader gives when asked, or a zero-argument callable that returns one
    -- used where a test needs the stamp to track the reader's own clock
    rather than a value fixed at construction.
    """

    def __init__(self, *, listing_pages=None, answers=None, stock=None,
                breaker: str | None = None, unreadable_listing: bool = False):
        self.listing_pages = listing_pages or []
        self.answers = dict(answers or {})
        self.stock = stock
        self.breaker = breaker
        # When set, `list_contracts` always returns None (an unreadable
        # page) instead of paging `listing_pages` at all -- B2's scenario:
        # the venue answers, but the page cannot be read, and the breaker
        # (`self.breaker`) is separately controlled, so a test can hold it
        # CLOSED while pages are unreadable.
        self.unreadable_listing = unreadable_listing
        self.snapshot_calls: list[list[str]] = []
        self.list_calls: list[str | None] = []
        self.stock_calls = 0
        self.on_snapshot = None  # optional callable(batch) run before answering
        self.on_list_contracts = None  # optional callable(pagination_key)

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
        if self.on_list_contracts is not None:
            self.on_list_contracts(pagination_key)
        if self.unreadable_listing:
            return None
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


NOW = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)
EXPIRY = dt.date(2026, 10, 20)  # 26 days out: inside both the hot and warm DTE bands


def _builder(reader: FakeReader, tmp_path: Path, **kw) -> WebullChainBuilder:
    # Every test below reasons about stamp ages relative to the fixed `NOW`
    # above, never the real clock, so `wall_clock` defaults to it here -- a
    # test that wants the real clock (none currently do) can still override
    # it by passing its own.
    kw.setdefault("wall_clock", lambda: NOW)
    return WebullChainBuilder(reader, tmp_path, **kw)


# ============================================================ select_universe
def test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band(
    snapshot, monkeypatch,
):
    """The cold-start hot selection, at :data:`COLD_IV`, must never leave out
    a contract the account could actually trade.

    Measured on the captured 2026-09-03 book: the traded band (abs(delta)
    0.08-0.65, DTE<=45) is 350 contracts. Filtering for affordability -- or
    here, for tradeability -- *after* ranking is the standing mistake this
    repository has already paid for once (CLAUDE.md, "rank only what you can
    buy"); the mirror image for a cold-start estimate is leaving a tradeable
    contract out of the very set that gets *asked about* in the first place,
    because no answer ever arrives for a contract nobody requested.
    """
    asof = market_date(snapshot.ingest_ts)
    listing = [ListingRow(q.occ_symbol, q.root, q.expiry, q.right, q.strike)
              for q in snapshot.quotes if q.is_standard]
    trade_band = {q.occ_symbol for q in snapshot.quotes
                 if 0.08 <= abs(q.delta) <= 0.65
                 and 0 <= (q.expiry - asof).days <= 45}
    assert len(trade_band) == 350, "the fixture itself has drifted"

    universe = select_universe(listing, snapshot.spot, {}, snapshot.ingest_ts,
                               held=[])
    hot_syms = {r.occ_symbol for r in universe.hot}
    missing = trade_band - hot_syms
    assert not missing, (
        f"{len(missing)} tradeable contracts were never selected for a "
        f"cold-start quote request: {sorted(missing)[:5]}...")

    # COLD_IV must be the smallest measured value that does this: one step
    # below it must NOT cover the band, or a lower value should be used.
    monkeypatch.setattr("tbot.data.webull_chain.COLD_IV", round(COLD_IV - 0.01, 2))
    lower = select_universe(listing, snapshot.spot, {}, snapshot.ingest_ts,
                            held=[])
    lower_syms = {r.occ_symbol for r in lower.hot}
    assert trade_band - lower_syms, (
        f"COLD_IV - 0.01 ({COLD_IV - 0.01:.2f}) already covers the trade "
        "band; COLD_IV is not the smallest value measured to do so and "
        "should be lowered")


def test_a_held_contract_outside_the_band_went_unquoted():
    """A position already open must be asked about every cycle, whatever its
    current estimated delta -- a held contract does not stop being a position
    just because it drifted out of the scanning band."""
    deep_itm = ListingRow("TSLA261020C00010000", "TSLA", EXPIRY, "C", 10.0)
    normal = ListingRow("TSLA261020C00100000", "TSLA", EXPIRY, "C", 100.0)
    listing = [deep_itm, normal]

    held_universe = select_universe(listing, 100.0, {}, NOW,
                                    held=[deep_itm.occ_symbol])
    assert deep_itm.occ_symbol in {r.occ_symbol for r in held_universe.hot}

    # And the contrast: without being held, the same far-ITM contract is NOT
    # in band (its estimated delta is near 1.0, far past 0.70) -- proving the
    # first assertion is about the held rule, not a band wide enough to
    # include it anyway.
    unheld_universe = select_universe(listing, 100.0, {}, NOW, held=[])
    assert deep_itm.occ_symbol not in {r.occ_symbol for r in unheld_universe.hot}


def test_an_adjusted_series_entered_the_book(tmp_path):
    """A non-standard root (a post-corporate-action series) is never traded
    or counted here -- its deliverable is not 100 shares."""
    normal = "TSLA261020C00100000"
    adjusted = "TSLA1261020C00100000"  # root "TSLA1": not alphabetic-only
    listing_pages = [[_raw(normal), _raw(adjusted, root_symbol="TSLA1")]]
    answers = {
        normal: VendorAnswer(_q(normal, "TSLA", EXPIRY, "C", 100.0, delta=0.50),
                             NOW - dt.timedelta(seconds=2)),
        adjusted: VendorAnswer(
            _q(adjusted, "TSLA1", EXPIRY, "C", 100.0, delta=0.50),
            NOW - dt.timedelta(seconds=2)),
    }
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=listing_pages, answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None
    syms = {q.occ_symbol for q in snap.quotes}
    assert normal in syms
    assert adjusted not in syms
    # And it was never even asked about: the listing filter is the first
    # line of defence, not only the final assembly.
    asked = {s for batch in reader.snapshot_calls for s in batch}
    assert adjusted not in asked


# ================================================================== fetch()
def test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles(tmp_path):
    """A vendor stamp is carried onto the quote exactly as given -- never
    replaced with the cycle's own clock, whether the row is hot or warm."""
    hot_sym = "TSLA261020C00100000"     # near the money: hot band
    warm_sym = "TSLA261020C00150000"    # far OTM: warm band only
    listing_pages = [[_raw(hot_sym), _raw(warm_sym)]]
    fresh_stamp = NOW - dt.timedelta(seconds=2)
    old_stamp = NOW - dt.timedelta(minutes=5)
    answers = {
        # iv=COLD_IV: the cold-start probe (WO-A) learns this expiry's ATM IV
        # from this very answer before selection runs, and a lower value
        # here would narrow the estimated delta for the far-OTM warm_sym
        # below what COLD_IV alone used to clear -- a fixture artefact, not
        # what this test is about (see _paired_book's own docstring).
        hot_sym: VendorAnswer(
            _q(hot_sym, "TSLA", EXPIRY, "C", 100.0, delta=0.55, iv=0.76),
            fresh_stamp),
        warm_sym: VendorAnswer(
            _q(warm_sym, "TSLA", EXPIRY, "C", 150.0, bid=0.20, ask=0.25,
              delta=0.03), old_stamp),
    }
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=listing_pages, answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None
    wing = next(q for q in snap.quotes if q.occ_symbol == warm_sym)
    assert wing.quoted_at == old_stamp, (
        f"the wing's stamp was overwritten: {wing.quoted_at} != {old_stamp}")


def test_the_book_age_was_the_freshest_row_not_the_typical_one(tmp_path):
    """The book's own age is the MEDIAN measured stamp across the hot band,
    not the single freshest row -- one outlier must not make a mostly-stale
    book report as though it were all fresh.

    Both a call and a put at each strike, and enough strikes, so parity can
    solve a spot regardless of the age question this test is actually about
    -- otherwise the "delayed book, no live spot" refusal (a different named
    test) would fire first and this test would never reach its own assertion.
    """
    stale = NOW - dt.timedelta(seconds=500)
    rows, answers = [], {}
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    for i, strike in enumerate(strikes):
        stamp = (NOW - dt.timedelta(seconds=2)) if i == 0 else stale
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50), stamp)
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None
    assert abs(snap.data_age_s - 500.0) < 5.0, (
        f"data_age_s={snap.data_age_s:.1f}s -- the one fresh row pulled the "
        "book's own age toward it instead of the typical (median) row")


def test_a_declared_delay_worse_than_a_fresh_stamp_was_ignored(tmp_path):
    """N1, decided at WB-2 round 3 (design section 10): the book's age is the
    WORSE of the measured median hot-row age and any declared delay -- not
    the measured stamp alone, whatever the round-1 fix on this same test
    once asserted. A venue's declared entitlement tier is evidence about
    staleness too; a fresh-looking stamp must not silently overrule a worse
    declared delay.

    Both a call and a put at each strike, exactly like
    ``test_the_book_age_was_the_freshest_row_not_the_typical_one``, so
    parity can solve a spot regardless of the age question this test is
    actually about -- otherwise the "delayed book, no live spot" refusal (a
    different named test) would fire first and this test would never reach
    its own assertion.
    """
    rows, answers = [], {}
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    for strike in strikes:  # 9 strikes: clears parity's own MIN_PAIRS floor
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50),
                NOW - dt.timedelta(seconds=3), delay_minutes=15.0)
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    snap = builder.fetch(NOW)
    assert snap is not None
    assert snap.publisher_stamped is False, (
        "a declared delay WORSE than the measured stamp left the book "
        "marked publisher_stamped=True")
    assert snap.data_age_s >= 899.0, (
        f"data_age_s={snap.data_age_s:.1f}s -- a declared 15-minute delay, "
        "worse than the 3s-old measured stamp, was ignored in favour of "
        "the fresher (but worse-case-wrong) measured reading")


def test_a_declared_delay_was_indistinguishable_from_a_measured_stamp(tmp_path):
    """N2 (WB-2 verifier round 3, architect's round-4 addition):
    ``publisher_stamped=False`` alone cannot tell a reader WHICH of two very
    different provenance stories produced a book's age. A worse-of book
    where the declared delay only barely beats a nearly-as-old measured
    stamp carries a SMALL ``assumed_delay_s`` (just the excess) under
    ``publisher_stamped=False`` -- from that boolean alone, indistinguishable
    from a book that was never stamped at all and fell back to the FULL
    declared delay. ``age_basis`` exists so a reader never has to guess which
    case it was from the size of a number that was never meant to answer
    that question -- it says so directly, and it must not simply mirror
    ``publisher_stamped`` by accident (the two are correlated by
    construction, but a caller that hard-codes the wrong string, or omits
    setting it on one branch, ships a lie CLAUDE.md section 8 forbids)."""
    rows, answers = [], {}
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    for strike in strikes:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50),
                NOW - dt.timedelta(seconds=3), delay_minutes=15.0)
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    snap = builder.fetch(NOW)
    assert snap is not None
    assert snap.publisher_stamped is False, (
        "the scenario itself needs the declared delay to win, exactly as "
        "test_a_declared_delay_worse_than_a_fresh_stamp_was_ignored proves")
    assert snap.age_basis == "declared_delay", (
        f"age_basis={snap.age_basis!r} -- a book whose age was decided by "
        "the DECLARED delay (worse than a nearly-as-old measured stamp) "
        "did not say so plainly")

    # The mirror case, in the SAME builder run type (a fresh delay well
    # inside the measured stamp): the measured reading wins, and the book
    # must say THAT plainly too, not just "not declared_delay".
    fresh_rows, fresh_answers = [], {}
    for strike in strikes:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            fresh_rows.append(_raw(sym))
            fresh_answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50),
                NOW - dt.timedelta(seconds=3), delay_minutes=0.0)
    fresh_reader = FakeReader(listing_pages=[fresh_rows], answers=fresh_answers,
                              stock=stock)
    fresh_builder = _builder(fresh_reader, tmp_path / "fresh", wall_clock=lambda: NOW)
    fresh_snap = fresh_builder.fetch(NOW)
    assert fresh_snap is not None
    assert fresh_snap.publisher_stamped is True
    assert fresh_snap.age_basis == "measured_stamps", (
        f"age_basis={fresh_snap.age_basis!r} -- a book whose age was decided "
        "by the MEASURED stamp (a 0-minute declared delay never beats a "
        "3s-old stamp) did not say so plainly")


def test_an_unstamped_hot_book_was_reported_as_zero_age(tmp_path):
    """When NO quotable hot row carries a vendor ``quote_time`` at all,
    ``snapshot_ts = ingest_ts`` must never stand in silently -- that reports
    ``data_age_s == 0.0``, an invented, optimistic freshness for a book
    whose true age was never measured (CLAUDE.md, "unknown is not zero" /
    "missing data must never become invented data"). The venue's own
    DECLARED delay is carried instead, as a STATED assumption
    (``publisher_stamped=False``, ``assumed_delay_s``) -- the same
    mechanism ``chain.parse_cboe`` already uses for ``CBOE_DELAY_S``."""
    rows, answers = [], {}
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    for strike in strikes:  # calls AND puts: parity must solve regardless
        for right in ("C", "P"):  # of the (declared, > 60s) age question
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50),
                None, delay_minutes=15.0)  # answered, but no vendor stamp
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    snap = builder.fetch(NOW)
    assert snap is not None
    assert snap.publisher_stamped is False, (
        "an unstamped hot book was marked publisher_stamped=True")
    assert snap.data_age_s >= 899.0, (
        f"data_age_s={snap.data_age_s:.1f}s -- an unstamped hot book with a "
        "declared 15-minute delay was reported as fresh (near zero) instead "
        "of using the declared delay as a stated conservative assumption")
    assert snap.age_basis == "declared_delay", (
        f"age_basis={snap.age_basis!r} -- a book with no measured stamp at "
        "all, entirely dependent on the declared delay, did not say so "
        "plainly (N2)")


def test_an_unstamped_hot_book_with_no_declared_delay_was_refused(tmp_path):
    """The other half of the same fix: when neither a vendor stamp NOR a
    declared delay is available for any quotable hot row, there is nothing
    left to assume the age from -- the cycle refuses outright rather than
    reporting a silently guessed age (zero or otherwise)."""
    rows, answers = [], {}
    strikes = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)
    for strike in strikes:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50),
                None)  # no stamp, no declared delay either
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    assert builder.fetch(NOW) is None, (
        "an unstamped hot book with no declared delay either was shipped "
        "instead of being refused")


def test_a_delayed_book_was_paired_with_a_live_spot(tmp_path):
    """When parity cannot solve a spot (too few paired strikes) AND the hot
    book is itself stale, the cycle refuses rather than quietly pairing a
    delayed option book with a stock print that happens to be fresh."""
    # Calls only: parity needs a call AND a put at the same strike, so this
    # can never solve, whatever the strikes are.
    rows, answers = [], {}
    for strike in (90.0, 95.0, 100.0, 105.0, 110.0):
        sym = f"TSLA261020C00{int(strike * 1000):06d}"
        rows.append(_raw(sym))
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", strike, delta=0.50),
            NOW - dt.timedelta(seconds=300))  # stale: > the 60s fallback floor
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))  # fresh
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    assert builder.fetch(NOW) is None, (
        "a stale (300s) hot book with no parity solution was paired with the "
        "fresh stock print instead of being refused")

    # The contrast: the same shape, but the hot book itself is fresh. Now the
    # fallback to the stock print is the documented, correct behaviour.
    fresh_answers = {
        sym: VendorAnswer(a.quote, NOW - dt.timedelta(seconds=3))
        for sym, a in answers.items()
    }
    reader2 = FakeReader(listing_pages=[rows], answers=fresh_answers, stock=stock)
    builder2 = _builder(reader2, tmp_path / "fresh", wall_clock=lambda: NOW)
    snap = builder2.fetch(NOW)
    assert snap is not None and snap.spot == pytest.approx(100.0)


def test_a_partial_answer_was_filled_from_another_source(tmp_path):
    """Hot coverage below 90% refuses the whole cycle rather than shipping a
    partial book -- the missing rows are exactly the ones a struggling venue
    is least able to answer, never a random, harmless sample."""
    rows, answers = [], {}
    for i, strike in enumerate(range(90, 110)):  # 20 hot contracts
        sym = f"TSLA261020C00{strike * 1000:06d}"
        rows.append(_raw(sym))
        if i < 10:  # only half answered: 50% coverage
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, "C", float(strike), delta=0.50),
                NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    assert builder.fetch(NOW) is None
    # It WAS asked about -- this is a coverage refusal, not "nothing asked".
    # (Not every listed strike clears the hot delta band, so the asked count
    # is somewhat below the 20 listed; what matters is that it is not zero.)
    asked = {s for batch in reader.snapshot_calls for s in batch}
    assert asked, "the coverage floor fired without the source being asked"
    assert len(answers.keys() & asked) < len(asked), (
        "every asked contract was answered -- this scenario is not "
        "exercising the partial-coverage path at all")


def test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered(tmp_path):
    """``asked_hot == 0`` must never divide to a default 100% coverage and
    ship a zero-quote book stamped fresh (``data_age_s`` 0) and
    ``publisher_stamped=True`` -- that reproduces exactly the F1 failure
    category (design section 0: a feed that answers 200 with frozen or empty
    content, reported healthy) this whole design exists to fix. A cycle whose
    selection produced no hot candidates at all is an anomaly, never a
    legitimately fully-covered book.

    Asserting only ``snap is None`` is NOT enough to guard this: a listing
    with nothing in EITHER band also refuses later, downstream, when no
    quotable hot row carries a stamp or a declared delay -- so a guard that
    silently treated the empty hot band as "fully covered" would still end
    the cycle in ``None`` for the unrelated, later reason, and the test
    would pass whether or not the guard did anything at all. A WARM-only
    listing tells the two apart: with the guard doing its job, an empty hot
    band refuses BEFORE the warm sweep is ever attempted, so the WARM-only
    symbol is never among the symbols dispatched this cycle -- the
    cold-start probe (WO-A) may still ask about ``far_otm``'s own expiry
    (it precedes selection and does not yet know the hot band will end up
    empty), so a bare "nothing was asked at all" is no longer the right
    check.
    """
    # A strike so far from any plausible spot that its estimated delta clears
    # neither the hot nor the warm band, whatever COLD_IV is.
    far_otm = _raw("TSLA261020C99999000")
    # A second contract that DOES clear the WARM band (DTE 46-60, near spot)
    # but never the HOT one (DTE > hot_max_dte 45) -- so `select_universe`
    # returns an empty hot tier and a non-empty warm one for this listing.
    warm_expiry = NOW.date() + dt.timedelta(days=50)
    warm_only = _raw(f"TSLA{warm_expiry:%y%m%d}C00100000")
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(
        listing_pages=[[far_otm, warm_only]],
        answers={f"TSLA{warm_expiry:%y%m%d}C00100000": VendorAnswer(
            _q(f"TSLA{warm_expiry:%y%m%d}C00100000", "TSLA", warm_expiry,
              "C", 100.0, delta=0.50), NOW - dt.timedelta(seconds=2))},
        stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is None, (
        "an empty hot band (asked_hot == 0) was shipped as a fully-covered, "
        "zero-quote book instead of refusing the cycle")
    dispatched = {s for batch in reader.snapshot_calls for s in batch}
    warm_only_sym = f"TSLA{warm_expiry:%y%m%d}C00100000"
    assert warm_only_sym not in dispatched, (
        "an empty hot band still spent a request on the warm sweep -- the "
        "empty-hot guard was bypassed (defaulted to 'fully covered') "
        "rather than refusing before the warm sweep was ever attempted")


def test_a_cycle_that_never_cleared_coverage_never_learned_a_real_delta(
    tmp_path,
):
    """Caching an answered contract's real vendor delta must not wait for
    the WHOLE cycle to also clear ``HOT_MIN_COVERAGE`` -- a cold-start's
    ``COLD_IV`` estimate is deliberately wide (``COLD_IV``'s own docstring:
    it must COVER the true band, so it also selects extra contracts beyond
    it), and it only narrows toward a contract's real delta once that
    contract has actually been answered. A cycle that answers fewer than
    ``HOT_MIN_COVERAGE`` of what it asked -- because the per-endpoint rate
    limit (B1) left the tail of a wide cold-start band unasked, or for any
    other reason -- but never caches what it DID answer would repeat the
    identical, still-too-wide estimate forever: it would never converge."""
    rows, answers = [], {}
    for days in (10, 20, 30, 40):  # a hot band wide enough that the rate
        expiry = NOW.date() + dt.timedelta(days=days)  # limit (B1) leaves it
        for strike in range(50, 651):  # under HOT_MIN_COVERAGE on cycle one
            sym = f"TSLA{expiry:%y%m%d}C00{strike * 1000:06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", expiry, "C", float(strike), delta=0.50),
                NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=350.0, bid=349.9, ask=350.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    # A tight per-endpoint rate cap, not a wide selection band, is what must
    # fail coverage here: the cold-start probe (WO-A) learns a real (if
    # still flat, delta=0.50-implied) ATM IV from this scenario's own
    # answers before selection runs, which can narrow the estimated band
    # enough to fit the *default* 24-request cap on its own -- and this test
    # is about the caching behaviour on ANY under-coverage cycle, not about
    # reproducing one specific band width.
    builder = _builder(reader, tmp_path, budget_s=120.0,
                       snapshot_requests_per_60s=2)

    assert builder._last_delta == {}, "nothing observed yet"
    snap = builder.fetch(NOW)
    assert snap is None, (
        "this scenario needs a cycle that FAILS hot coverage for the "
        "cache-update-timing question to mean anything")
    assert builder._last_delta, (
        "a refused cycle (coverage below the floor) cached nothing it "
        "actually answered -- the next cycle will re-estimate with the "
        "identical, too-wide COLD_IV band and can never converge")


def test_an_omitted_vendor_delta_was_cached_as_zero_and_demoted_the_contract(
    tmp_path,
):
    """G1's reader has no ``delta_known`` flag: an OMITTED vendor delta and a
    genuinely zero delta both arrive here as ``OptionQuote.delta == 0.0``
    (CLAUDE.md, "unknown is not zero"). Caching that 0.0 as though it were a
    measured value would, on the NEXT cycle, estimate this same
    near-the-money contract as though it had none of the time value it
    actually has -- demoting or dropping a still-live, still-tradeable
    contract for no reason but a blank field in one answer (round-3
    architect addition N2)."""
    strikes = (125.0, 127.0, 129.0, 131.0, 133.0)  # near spot=130, ATM
    rows, answers = [], {}
    for strike in strikes:
        sym = f"TSLA{EXPIRY:%y%m%d}C00{int(strike * 1000):06d}"
        rows.append(_raw(sym))
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", strike, delta=0.0),  # omitted field
            NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=130.0, bid=129.9, ask=130.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)
    assert snap is not None, (
        "the scenario itself must produce a book (cold-start selection "
        "uses Black-Scholes, not the cache, so an omitted vendor delta in "
        "the ANSWER must not stop these near-the-money strikes being asked "
        "about in the first place)")
    assert not builder._last_delta, (
        f"an omitted (0.0) vendor delta was cached as a measured value: "
        f"{builder._last_delta!r} -- the next cycle's selection would "
        "estimate this near-the-money contract as far out of the money "
        "and demote it out of the hot band")


def test_a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked(
    tmp_path,
):
    """A warm symbol sliced into this cycle's target list but never actually
    dispatched to the reader (the budget ran out first) must not be stamped
    into ``_warm_last_asked`` -- doing so makes :meth:`WebullChainBuilder.
    _stalest_first`'s ordering stop distinguishing "genuinely just fetched"
    from "merely considered", and the unreached tail is silently,
    indefinitely starved: it never gets a warm-cache entry, so
    ``WARM_MAX_AGE_S`` (which only prunes rows that were once cached) never
    flags the gap either (design section 1, "a full sweep takes about 5
    cycles")."""
    rows, answers = [], {}
    # A handful of near-the-money, near-dated contracts so the hot band is
    # non-empty (this test is about the WARM bookkeeping, not the separate
    # asked_hot==0 refusal) -- one batch's worth, so it always gets fully
    # asked before the budget is spent on the warm sweep below.
    for strike in (125, 127, 129, 131, 133):
        sym = f"TSLA{EXPIRY:%y%m%d}C00{strike * 1000:06d}"
        rows.append(_raw(sym))
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", float(strike), delta=0.50),
            NOW - dt.timedelta(seconds=2))
    # 60 far-OTM-but-not-too-far strikes, 50-60 DTE: outside the hot band
    # (max_dte 45) so every one lands in warm only, and close enough to spot
    # that the flat-vol cold estimate safely clears the warm delta band
    # regardless of the exact volatility guess.
    warm_expiry = NOW.date() + dt.timedelta(days=50)  # > hot_max_dte(45), <= warm_max_dte(60)
    warm_syms: set[str] = set()
    for strike in range(100, 160):  # 60 strikes near spot=130
        sym = f"TSLA{warm_expiry:%y%m%d}C00{strike * 1000:06d}"
        rows.append(_raw(sym))
        warm_syms.add(sym)
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", warm_expiry, "C", float(strike), delta=0.40),
            NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=130.0, bid=129.9, ask=130.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)

    # Each snapshot batch "costs" 0.3s of the fake clock. The hot band (one
    # batch of 5) always clears; a 0.8s budget then lets exactly one of the
    # (at least three) warm batches out before the next batch's pre-request
    # budget_left() check trips.
    clock = {"t": 0.0}
    reader.on_snapshot = lambda _b: clock.__setitem__("t", clock["t"] + 0.3)
    builder = _builder(reader, tmp_path, budget_s=0.8, clock=lambda: clock["t"],
                       warm_requests_per_cycle=10)

    snap = builder.fetch(NOW)
    assert snap is not None, "the scenario refused the cycle before reaching the warm sweep"

    dispatched = {s for batch in reader.snapshot_calls for s in batch}
    never_dispatched = set(answers) - dispatched
    assert never_dispatched, (
        "the scenario needs at least one warm symbol the budget cut off "
        "before it was ever dispatched, or this test proves nothing")
    falsely_marked = never_dispatched & set(builder._warm_last_asked)
    assert not falsely_marked, (
        f"{len(falsely_marked)} warm symbols were never asked about but "
        f"were stamped into _warm_last_asked as though they had been: "
        f"{sorted(falsely_marked)[:5]}")


def test_an_unstamped_warm_row_never_aged_out_of_the_cache(tmp_path):
    """``WARM_MAX_AGE_S`` only pruned rows that carried a vendor
    ``quote_time`` -- a row the vendor answered with NO stamp at all stayed
    in the warm cache forever (measured: 60 minutes after it last
    answered). An unstamped row is aged by when its answer ARRIVED
    instead, the one clock this builder controls that dates the answer
    (round 5: not by when it was last ASKED -- see
    ``test_an_unanswered_re_ask_kept_an_unstamped_warm_row_alive``)."""
    reader = FakeReader()
    builder = _builder(reader, tmp_path, warm_max_age_s=100.0)

    stale_sym = "TSLA261020C00150000"
    fresh_sym = "TSLA261020C00160000"
    for sym, strike in ((stale_sym, 150.0), (fresh_sym, 160.0)):
        builder._warm_cache[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", strike, delta=0.03),
            quote_time=None)  # answered, but the vendor sent no stamp
    builder._warm_received_at[stale_sym] = NOW - dt.timedelta(seconds=200)
    builder._warm_received_at[fresh_sym] = NOW - dt.timedelta(seconds=10)

    builder._prune_warm_cache(frozenset({stale_sym, fresh_sym}), NOW)

    assert stale_sym not in builder._warm_cache, (
        "an unstamped warm row last ASKED about 200s ago, against a 100s "
        "WARM_MAX_AGE_S, was never pruned from the cache")
    assert fresh_sym in builder._warm_cache, (
        "an unstamped warm row asked about only 10s ago was pruned anyway "
        "-- this scenario proves nothing if every unstamped row is dropped "
        "regardless of when it was last asked")


def test_the_cross_check_asked_webull_twice_in_one_cycle(tmp_path):
    """A second ``fetch(now)`` with the identical ``now`` -- the router's own
    cross-check -- must ask nothing new. Comparing a 3-second-old book against
    itself measured as 900 seconds stale is not a disagreement between
    sources; it is asking the same source twice and double-billing the
    request budget for it."""
    rows, answers = [], {}
    for strike in (95.0, 97.0, 99.0, 101.0, 103.0):
        sym = f"TSLA261020C00{int(strike * 1000):06d}"
        rows.append(_raw(sym))
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", strike, delta=0.50),
            NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, wall_clock=lambda: NOW)

    first = builder.fetch(NOW)
    calls_after_first = (len(reader.snapshot_calls), len(reader.list_calls),
                        reader.stock_calls)
    second = builder.fetch(NOW)
    calls_after_second = (len(reader.snapshot_calls), len(reader.list_calls),
                         reader.stock_calls)

    assert calls_after_second == calls_after_first, (
        f"a repeated fetch(now) issued new requests: {calls_after_first} -> "
        f"{calls_after_second}")
    assert second is first or second == first

    # -- extension (B3, WB-2 verifier round 2): a cycle that RAISED
    # SourceNotDue, not only one that returned a result, must also be
    # memoised -- the router's cross-check calls every non-chosen fetcher
    # with the identical `now`, including one that just raised.

    # (i) a NOT-DUE cycle: the cold listing runs out of its request budget
    # mid-page and raises SourceNotDue with a cursor left to resume from.
    # Without the fix, a second same-`now` call resumes paging (and issues
    # more `list_contracts` requests) instead of re-raising the same event.
    listing_rows2, answers2 = [], {}
    for strike in (95.0, 97.0, 99.0):
        sym = f"TSLA261020C00{int(strike * 1000):06d}"
        listing_rows2.append(_raw(sym))
        answers2[sym] = VendorAnswer(
            _q(sym, "TSLA", EXPIRY, "C", strike, delta=0.50),
            NOW - dt.timedelta(seconds=2))
    fake_clock = {"t": 0.0}

    def _advance_clock(_pagination_key):
        fake_clock["t"] += 2.0  # exceeds budget_s below after the 1st page

    reader2 = FakeReader(
        listing_pages=[listing_rows2[:1], listing_rows2[1:2],
                      listing_rows2[2:3]],
        answers=answers2, stock=StockPrint(
            price=100.0, bid=99.9, ask=100.1,
            quote_time=NOW - dt.timedelta(seconds=1)))
    reader2.on_list_contracts = _advance_clock
    builder2 = _builder(reader2, tmp_path / "notdue", budget_s=1.0,
                        clock=lambda: fake_clock["t"])

    with pytest.raises(SourceNotDue):
        builder2.fetch(NOW)
    list_calls_after_first = len(reader2.list_calls)
    assert list_calls_after_first == 1, (
        "the scenario itself must run the budget out after exactly one "
        f"listing page, not {list_calls_after_first}")

    with pytest.raises(SourceNotDue):
        builder2.fetch(NOW)
    assert len(reader2.list_calls) == list_calls_after_first, (
        f"a repeated fetch(now) resumed cold-start listing paging: "
        f"{list_calls_after_first} -> {len(reader2.list_calls)} "
        "list_contracts calls -- the raised SourceNotDue was not memoised")

    # (ii) a NO-SPOT cycle: the listing loads fine but the stock snapshot is
    # unavailable and nothing is cached yet, so `_reference_spot` returns
    # None and the cycle raises SourceNotDue. Without the fix, a second
    # same-`now` call re-asks `stock_snapshot` (the listing is already
    # cached in memory by then, so only the stock call differs).
    reader3 = FakeReader(listing_pages=[listing_rows2], answers=answers2,
                        stock=None)
    builder3 = _builder(reader3, tmp_path / "nospot")

    with pytest.raises(SourceNotDue):
        builder3.fetch(NOW)
    assert reader3.stock_calls == 1

    with pytest.raises(SourceNotDue):
        builder3.fetch(NOW)
    assert reader3.stock_calls == 1, (
        f"a repeated fetch(now) re-asked stock_snapshot ({reader3.stock_calls}"
        " calls) instead of re-raising the memoised SourceNotDue")


def test_an_unreadable_listing_with_a_closed_breaker_was_recorded_as_not_asked(
    tmp_path,
):
    """An unreadable listing page must be a genuine, RECORDED failure when
    the breaker is CLOSED -- raising ``SourceNotDue`` instead hides it as
    "nothing was asked", so a Webull whose listing endpoint fails every
    cycle, below the breaker's own threshold, would never accrue a failure
    and would never show as degraded (design section 1, "if no listing
    exists at all, the fetch fails honestly")."""
    reader = FakeReader(listing_pages=[[_raw("TSLA261020C00100000")]],
                        unreadable_listing=True, breaker=None)
    builder = _builder(reader, tmp_path)

    snap = builder.fetch(NOW)  # must NOT raise SourceNotDue
    assert snap is None, (
        "an unreadable listing page with a CLOSED breaker was raised as "
        "SourceNotDue (not asked) instead of returned as None (a recorded "
        "failure)")
    assert reader.list_calls, "the scenario itself must have asked for a page"


def test_an_open_breaker_was_recorded_as_a_failure(tmp_path):
    """An open breaker means nothing was asked, so the router must not record
    a failure -- ``SourceNotDue``, never a ``None`` return that would age a
    critical source toward DEAD for a minute nobody spent."""
    reader = FakeReader(breaker="api.sandbox.webull.com: breaker open (600s)")
    builder = _builder(reader, tmp_path)

    with pytest.raises(SourceNotDue):
        builder.fetch(NOW)
    assert not reader.snapshot_calls
    assert not reader.list_calls


def test_a_slow_venue_spent_the_cycle(tmp_path):
    """The budget is checked BEFORE each request, never after: once the
    budget is gone, no further request is issued that cycle.

    Measured against an *unconstrained* run of the identical scenario, rather
    than a hand-computed batch count: how many of the 100 listed strikes
    clear the hot delta band is this module's own business, not this test's
    to duplicate, and asserting against the wrong ceiling would pass whether
    or not the budget check does anything at all.
    """
    def scenario(tmp: Path, *, slow: bool) -> FakeReader:
        rows, answers = [], {}
        for strike in range(80, 180):  # 100 candidate strikes
            sym = f"TSLA261020C00{strike * 1000:06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, "C", float(strike), delta=0.50),
                NOW - dt.timedelta(seconds=2))
        stock = StockPrint(price=130.0, bid=129.9, ask=130.1,
                           quote_time=NOW - dt.timedelta(seconds=1))
        reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
        if not slow:
            builder = _builder(reader, tmp)
        else:
            clock = {"t": 0.0}
            reader.on_snapshot = lambda _b: clock.__setitem__(
                "t", clock["t"] + 0.35)  # each request "takes" 0.35s
            builder = _builder(reader, tmp, budget_s=0.5,
                              clock=lambda: clock["t"])
        builder.fetch(NOW)
        return reader

    unconstrained = scenario(tmp_path / "fast", slow=False)
    full_batches_needed = len(unconstrained.snapshot_calls)
    assert full_batches_needed >= 2, (
        "the scenario itself needs at least two batches for this test to "
        "mean anything")

    throttled = scenario(tmp_path / "slow", slow=True)
    assert len(throttled.snapshot_calls) < full_batches_needed, (
        f"{len(throttled.snapshot_calls)} of {full_batches_needed} batches "
        "were asked despite the budget running out first")


def test_a_cold_cycle_ignored_the_published_rate_limit(tmp_path):
    """Webull publishes a per-``app_key``-per-endpoint cap on the
    option-snapshot endpoint of 30 requests per rolling 60 seconds in
    sandbox (design section 10, "binding on G1/G2"). ``BUDGET_S``'s
    6-second wall clock alone does not keep a cold cycle under it: measured
    against a real captured book, a cold cycle sent 36 requests in one
    minute -- over the hard sandbox limit -- and every steady-state cycle
    afterward sent 27, over this builder's own 24-per-60s working budget.
    A generous wall-clock budget is used here deliberately, so this test
    fails for the RATE reason and not because BUDGET_S also happened to cut
    it off."""
    rows, answers = [], {}
    for days in range(5, 45, 4):  # ten expiries: needs more hot batches than the cap
        expiry = NOW.date() + dt.timedelta(days=days)  # batch's worth of hot
        # Strikes every quarter dollar (every dollar while the cap was 60): at the cap of 240
        # (17 Nov 2026) the hot band must still want MORE batches than the cap, or this test
        # would pass with no limiter at all. The assertion below holds it to that.
        for k in range(2401):
            strike = 50 + k * 0.25
            sym = f"TSLA{expiry:%y%m%d}C00{round(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", expiry, "C", float(strike), delta=0.50),
                NOW - dt.timedelta(seconds=2))
    stock = StockPrint(price=350.0, bid=349.9, ask=350.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
    builder = _builder(reader, tmp_path, budget_s=120.0)  # not the wall clock

    # How many hot batches this cycle would need with NO rate limit at all
    # (only SelectionBand and the delta estimate decide the count) -- proof
    # the scenario itself asks for more than the rate limit permits, so a
    # limiter that did nothing would be caught by the assertion below.
    listing = [ListingRow(r["symbol"], "TSLA",
                          parse_occ_symbol(r["symbol"])[1], "C",
                          parse_occ_symbol(r["symbol"])[3]) for r in rows]
    unlimited_hot = select_universe(listing, 350.0, {}, NOW, held=[])
    unlimited_batches = -(-len(unlimited_hot.hot) // SYMBOLS_PER_REQUEST)
    assert unlimited_batches > SNAPSHOT_REQUESTS_PER_60S, (
        f"the scenario's hot band ({unlimited_batches} batches unlimited) "
        f"does not exceed the {SNAPSHOT_REQUESTS_PER_60S}-per-60s rate "
        "limit -- this test would pass even with no limiter at all")

    builder.fetch(NOW)

    assert len(reader.snapshot_calls) <= SNAPSHOT_REQUESTS_PER_60S, (
        f"{len(reader.snapshot_calls)} option-snapshot requests were sent "
        f"in one 60-second cycle -- over this builder's own "
        f"{SNAPSHOT_REQUESTS_PER_60S}-per-60s rolling budget, and Webull's "
        "sandbox may answer that many with HTTP 429")


def test_the_listing_was_refetched_on_every_restart(tmp_path):
    """The design's section 1 restart rule, both directions: a persisted
    listing from a DIFFERENT market date is not trusted as-is across a
    restart -- a fresh process instance must refetch rather than silently
    serving yesterday's contracts as today's. And its necessary contrast,
    the actual rule this test is named after ("refetched on every restart"
    would itself be the bug): a persisted listing from the SAME market date,
    under ``LISTING_MAX_AGE_S`` old, IS reused across a restart -- a fresh
    process instance must not re-page the venue for a listing it already has
    on disk. A version of this test that checked only the first half passed
    with "always refetch, ignore the persisted file" reinstated -- the
    opposite of what the name promises."""
    yesterday_now = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)
    today_now = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)

    old_row = _raw("TSLA260925C00100000")
    old_row["symbol"] = "TSLA260925C00100000"  # expires the day after "yesterday"
    reader1 = FakeReader(listing_pages=[[old_row]])
    builder1 = _builder(reader1, tmp_path)
    rows1 = builder1._ensure_listing(yesterday_now, lambda: 10.0)
    assert rows1 is not None and len(rows1) == 1
    assert (tmp_path / "webull_listing.json").exists()

    new_row = _raw("TSLA261016C00110000")
    reader2 = FakeReader(listing_pages=[[new_row]])
    builder2 = _builder(reader2, tmp_path)  # a fresh instance: simulates a restart
    rows2 = builder2._ensure_listing(today_now, lambda: 10.0)

    assert reader2.list_calls, (
        "a restarted builder served yesterday's persisted listing without "
        "ever asking the venue for today's")
    assert {r.occ_symbol for r in rows2} == {"TSLA261016C00110000"}, (
        "the restarted builder is still serving yesterday's contracts")

    # The flip side of the same rule: today's own listing, freshly persisted
    # (by builder2 just above) and well under LISTING_MAX_AGE_S (4h) old, IS
    # reused by yet another fresh instance -- another restart an hour later
    # must not re-page the venue for a listing it already has.
    same_day_now = today_now + dt.timedelta(hours=1)
    reader3 = FakeReader(listing_pages=[[new_row]])
    builder3 = _builder(reader3, tmp_path)  # another fresh instance: another restart
    rows3 = builder3._ensure_listing(same_day_now, lambda: 10.0)

    assert not reader3.list_calls, (
        "a restarted builder re-fetched a same-day, under-4h-old persisted "
        "listing from the venue instead of reusing it from disk")
    assert {r.occ_symbol for r in rows3} == {"TSLA261016C00110000"}, (
        "the restarted builder did not correctly load the persisted, "
        "still-fresh listing from disk")


def test_a_stale_same_day_listing_was_never_refreshed_intraday(tmp_path):
    """``LISTING_MAX_AGE_S``'s own docstring promises a listing loaded before
    the open does not go the whole session without seeing a contract added
    intraday. Once the persisted listing is older than that ceiling, even on
    today's own market date, the builder must actually page a fresh listing
    -- not silently keep serving the stale one because its market date
    already reads "today"."""
    open_now = dt.datetime(2026, 9, 24, 13, 30, tzinfo=dt.UTC)
    original_row = _raw("TSLA261020C00100000")
    reader = FakeReader(listing_pages=[[original_row]])
    builder = _builder(reader, tmp_path, listing_max_age_s=3600.0)

    rows1 = builder._ensure_listing(open_now, lambda: 10.0)
    assert {r.occ_symbol for r in rows1} == {"TSLA261020C00100000"}
    calls_before = len(reader.list_calls)

    # 5.5 hours later, same market date, past the 1-hour max age -- and the
    # venue now lists one more contract.
    later_now = open_now + dt.timedelta(hours=5.5)
    new_row = _raw("TSLA261020C00110000")
    reader.listing_pages = [[original_row, new_row]]

    rows2 = None
    for _ in range(10):  # _WARM_LISTING_PAGES_PER_CYCLE=2/cycle; one page here
        rows2 = builder._ensure_listing(later_now, lambda: 10.0)

    assert len(reader.list_calls) > calls_before, (
        "a listing older than LISTING_MAX_AGE_S, but on today's own market "
        "date, was served without the venue ever being asked for a refresh")
    assert {r.occ_symbol for r in rows2} == {
        "TSLA261020C00100000", "TSLA261020C00110000"}, (
        "an intraday-stale listing was still being served unrefreshed, or "
        "the refresh never picked up the newly listed contract")


def test_one_unreadable_refresh_page_froze_the_listing_for_the_day(tmp_path):
    """A single unreadable page during an intraday WARM refresh must not
    permanently stop that refresh for the rest of the market date.

    The defect: ``_warm_refresh_started`` was set to ``True`` BEFORE the
    page's own result was checked. A page that failed (returned ``None``) as
    the very FIRST page of a refresh left the cursor at ``None`` with the
    flag already ``True`` -- and every LATER call's own guard
    (``started and cursor is None``) then read that combination as "already
    finished, nothing left to page", asking the venue nothing for the rest
    of the day even once it answered normally again one cycle later.
    Verifier's probe (round 3, B1): a listing loaded at the open, one call at
    +2h returning ``None`` while the venue was otherwise healthy, and then
    ZERO listing requests over the next 20 cycles -- a contract the venue
    newly listed never appeared, silently breaking ``LISTING_MAX_AGE_S``'s
    own promise."""
    open_now = dt.datetime(2026, 9, 24, 13, 30, tzinfo=dt.UTC)
    original_row = _raw("TSLA261020C00100000")
    reader = FakeReader(listing_pages=[[original_row]])
    builder = _builder(reader, tmp_path, listing_max_age_s=3600.0)

    rows1 = builder._ensure_listing(open_now, lambda: 10.0)
    assert {r.occ_symbol for r in rows1} == {"TSLA261020C00100000"}

    # Past LISTING_MAX_AGE_S, same market date: the next call must warm-
    # refresh. The venue's very first page of that refresh is unreadable.
    fail_now = open_now + dt.timedelta(hours=2)
    new_row = _raw("TSLA261020C00110000")
    reader.listing_pages = [[original_row, new_row]]
    reader.unreadable_listing = True
    calls_before_failure = len(reader.list_calls)
    builder._ensure_listing(fail_now, lambda: 10.0)
    assert len(reader.list_calls) > calls_before_failure, (
        "the scenario itself never asked for the failing page")

    # The venue recovers immediately afterward. Twenty more cycles must be
    # enough to complete a refresh that only ever needs one page.
    reader.unreadable_listing = False
    calls_before_recovery = len(reader.list_calls)
    rows2 = None
    for _ in range(20):
        rows2 = builder._ensure_listing(
            fail_now + dt.timedelta(minutes=1), lambda: 10.0)

    assert len(reader.list_calls) > calls_before_recovery, (
        "a single unreadable page froze the listing refresh for the rest "
        "of the day: the venue recovered but was never asked again")
    assert rows2 is not None and {r.occ_symbol for r in rows2} == {
        "TSLA261020C00100000", "TSLA261020C00110000"}, (
        "the refresh never picked up the newly listed contract after the "
        "venue recovered from one unreadable page")


# =========================================================== G2 acceptance
def test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book(
    chain_bytes,
):
    """The G2 acceptance criteria (design section 6): run the builder against
    a fake reader that serves the captured 2026-09-03 Cboe book, over enough
    cycles for one full warm sweep, and check the assembled book against the
    facts the design measured on that same book (F2-F4).

    **The flip gate is the design's own number, not a widened one.** An
    earlier version of this test loosened the $2 bound (design section 6,
    "within $2 of $343.53") to $3, because a flat-volatility cold-start delta
    estimate placed 40 of 992 "both legs" contracts outside every tier (18 of
    them the single most delta-sensitive next-day-expiry contract), which
    moved the reconstructed flip an extra $0.39 past the design's gate.
    Loosening the test to match what the code happened to do, instead of
    fixing the code or getting the design's number revised, is exactly what
    CLAUDE.md warns against ("a test that passed with the defect
    reinstated"). The actual fix is in :data:`~tbot.data.webull_chain.
    SelectionBand.warm_delta_min`'s docstring: the warm band's floor is
    measured down to 0.007 (from the recorded 0.02; 0.01 until round 5, when
    fixing the at-the-money IV overwrite moved the flip to $2.33 and the
    floor was re-measured rather than this bound widened) by the same
    sweep-and-measure discipline as :data:`COLD_IV`, which lets enough of
    those 40 contracts back into the warm tier -- and therefore lets a real
    vendor delta for them get observed and cached on the next cycle -- to
    clear the $2 gate outright.
    """
    ingest_ts = dt.datetime(2026, 9, 3, 13, 48, 30, tzinfo=dt.UTC)
    full = parse_cboe(chain_bytes, ingest_ts=ingest_ts)
    asof = market_date(ingest_ts)

    base_quotes = {q.occ_symbol: dataclasses.replace(q, quoted_at=None)
                  for q in full.quotes if q.is_standard}
    listing_page = [_raw(sym, root_symbol=q.root)
                    for sym, q in base_quotes.items()]

    now_box = {"t": ingest_ts}

    class VendingReader(FakeReader):
        def snapshot(self, symbols):
            self.snapshot_calls.append(list(symbols))
            stamp = now_box["t"] - dt.timedelta(seconds=2)
            return {s: VendorAnswer(base_quotes[s], stamp, 0.0)
                    for s in symbols if s in base_quotes}

        def stock_snapshot(self, symbol):
            self.stock_calls += 1
            return StockPrint(price=full.underlying_last, bid=None, ask=None,
                              quote_time=now_box["t"] - dt.timedelta(seconds=1))

    reader = VendingReader(listing_pages=[listing_page])
    with tempfile.TemporaryDirectory() as td:
        builder = WebullChainBuilder(reader, td, wall_clock=lambda: now_box["t"])

        result = None
        max_requests_seen = 0
        for k in range(8):  # comfortably more than "about five cycles"
            now_box["t"] = ingest_ts + dt.timedelta(seconds=60 * k)
            before = (len(reader.snapshot_calls), len(reader.list_calls),
                     reader.stock_calls)
            result = builder.fetch(now_box["t"])
            after = (len(reader.snapshot_calls), len(reader.list_calls),
                    reader.stock_calls)
            if k >= 4:  # steady state, after the sweep has stabilised
                max_requests_seen = max(max_requests_seen,
                                        sum(after) - sum(before))

    assert result is not None

    hot_now = [q for q in result.quotes
              if 0.06 <= abs(q.delta) <= 0.70 and 0 <= (q.expiry - asof).days <= 45]
    # The snapshot endpoint's own rolling 60s rate limit (design section 10,
    # B1) binds FIRST: an uncapped "1 stock + hot batches + warm batches"
    # ceiling can and did exceed the sandbox's documented 30-per-60s limit on
    # this very fixture (measured: a 30-batch hot band alone), which is
    # exactly the violation B1 named. The real ceiling is whichever is
    # smaller.
    uncapped = -(-len(hot_now) // SYMBOLS_PER_REQUEST) + WARM_REQUESTS_PER_CYCLE
    request_ceiling = 1 + min(uncapped, SNAPSHOT_REQUESTS_PER_60S)
    assert max_requests_seen <= request_ceiling, (
        f"{max_requests_seen} requests in a steady-state cycle exceeds the "
        f"ceiling of {request_ceiling} (1 stock + hot/warm batches, capped "
        f"at {SNAPSHOT_REQUESTS_PER_60S} snapshot requests per rolling 60s)")
    assert max_requests_seen <= 1 + SNAPSHOT_REQUESTS_PER_60S, (
        f"{max_requests_seen} requests in one steady-state cycle exceeds "
        f"the option-snapshot endpoint's own rolling 60s budget of "
        f"{SNAPSHOT_REQUESTS_PER_60S} (design section 10, binding on G2) "
        "-- Webull's sandbox may answer this with HTTP 429")

    assert result.spot == pytest.approx(372.77, abs=0.05)

    baseline = compute_gex(full)
    mine = compute_gex(result)
    rel_diff = abs(mine.total - baseline.total) / baseline.total
    assert rel_diff <= 0.20, (
        f"net GEX differs from the full book by {rel_diff:.1%}, over the "
        f"20% band ({mine.total / 1e6:.1f}M vs {baseline.total / 1e6:.1f}M)")

    baseline_flip = zero_gamma_level(gamma_profile(full, asof))
    my_flip = zero_gamma_level(gamma_profile(result, asof))
    assert baseline_flip is not None and my_flip is not None
    # The design's own gate (section 6): within $2 of the oracle-delta flip,
    # not a bound loosened to match whatever this implementation happened to
    # measure. See the docstring above.
    assert abs(my_flip - baseline_flip) <= 2.0, (
        f"flip {my_flip:.2f} vs baseline {baseline_flip:.2f}, a "
        f"{abs(my_flip - baseline_flip):.2f} gap")

    trade_band = {q.occ_symbol for q in full.quotes
                 if 0.08 <= abs(q.delta) <= 0.65 and 0 <= (q.expiry - asof).days <= 45}
    covered = trade_band & {q.occ_symbol for q in result.quotes}
    assert len(covered) / len(trade_band) >= 0.99, (
        "the traded band itself (not just the wider warm sweep) lost "
        "coverage after a full warm sweep")


# ======================================= round 5: the whole-module re-read
_PAIRED_STRIKES = (92.0, 94.0, 96.0, 98.0, 100.0, 102.0, 104.0, 106.0, 108.0)


def _paired_book(clock: dict, *, age_s: float = 2.0,
                 delay_minutes: float | None = None, rights=("C", "P"),
                 iv: float = 0.76) -> tuple[list[dict], dict]:
    """A hot band parity can solve (a call and a put at nine strikes around
    100), every answer stamped ``age_s`` before the clock box's CURRENT
    instant, so a test that advances ``clock["t"]`` gets fresh stamps on the
    next cycle without rebuilding the reader.

    ``iv`` defaults to :data:`~tbot.data.webull_chain.COLD_IV`'s own value,
    not a smaller round number: the cold-start probe (WO-A) learns this
    book's own at-the-money IV from these very strikes before selection
    runs, and a lower default here would narrow the estimated delta for a
    far-OTM wing tests add on top of this fixture below what COLD_IV alone
    used to clear -- a fixture artefact, not something any of those tests are
    actually about."""
    rows, answers = [], {}
    for strike in _PAIRED_STRIKES:
        for right in rights:
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            quote = _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50, iv=iv)
            answers[sym] = (lambda q=quote: VendorAnswer(
                q, clock["t"] - dt.timedelta(seconds=age_s), delay_minutes))
    return rows, answers


def _stock(clock: dict, *, age_s: float = 1.0, price: float = 100.0):
    return StockPrint(price=price, bid=price - 0.1, ask=price + 0.1,
                      quote_time=clock["t"] - dt.timedelta(seconds=age_s))


def test_a_refused_cycle_reported_the_previous_cycles_stats(tmp_path):
    """``last_cycle_stats`` describes THIS cycle or nothing.

    It was only ever overwritten once a cycle reached its hot ask, so a
    cycle that raised ``SourceNotDue`` (breaker open, listing still loading,
    no reference spot) or returned before asking left the previous cycle's
    counts in place, and ``scripts/measure_webull_chain.py`` counted that
    earlier cycle's coverage and listing size a second time (WB-2 verifier
    round 3 N4, round 4 N3). Stale state after a failed request."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"])

    assert builder.fetch(NOW) is not None
    assert builder.last_cycle_stats is not None

    clock["t"] = NOW + dt.timedelta(seconds=60)
    reader.breaker = "api.sandbox.webull.com: breaker open (600s)"
    with pytest.raises(SourceNotDue):
        builder.fetch(clock["t"])
    assert builder.last_cycle_stats is None, (
        "a cycle that asked nothing still reported the previous cycle's "
        f"stats: {builder.last_cycle_stats!r}")


def test_a_stale_stock_print_was_shipped_as_this_cycles_underlying(tmp_path):
    """When this cycle's stock snapshot fails, the fallback is for SELECTION
    only (design section 1: "the previous Webull book's spot for selection
    only, provided it is under 5 min old").

    The round-4 builder instead carried the prior stock PRINT, up to 300 s
    old, into the book as ``underlying_last`` -- and, when parity refused on
    a fresh book, as the book's ``spot`` itself: a print from minutes ago
    presented as this cycle's underlying (round-3 N5, round-4 N3)."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"])
    first = builder.fetch(NOW)
    assert first is not None and first.underlying_last == pytest.approx(100.0)

    # The stock snapshot fails; the option book is still fresh and parity
    # still solves. Selection may lean on the previous book's spot, but the
    # book must not claim a stock print it did not get this cycle.
    clock["t"] = NOW + dt.timedelta(seconds=60)
    reader.stock = None
    second = builder.fetch(clock["t"])
    assert second is not None, (
        "the previous book's spot (60s old) should have served selection")
    assert second.underlying_last is None, (
        f"underlying_last={second.underlying_last!r}: a stock print from a "
        "previous cycle was shipped as this cycle's")
    assert second.underlying_last_ts is None
    assert second.underlying_realtime is None

    # Past five minutes there is nothing left to select with.
    clock["t"] = NOW + dt.timedelta(seconds=60 + 301)
    with pytest.raises(SourceNotDue):
        builder.fetch(clock["t"])

    # Parity refuses (calls only) on a fresh book: the round-4 builder used
    # the old print as the book's SPOT. With no print this cycle, no book.
    clock2 = {"t": NOW}
    call_rows, call_answers = _paired_book(clock2, rights=("C",))
    reader2 = FakeReader(listing_pages=[call_rows], answers=call_answers,
                         stock=_stock(clock2))
    builder2 = _builder(reader2, tmp_path / "calls",
                        wall_clock=lambda: clock2["t"])
    assert builder2.fetch(NOW) is not None, (
        "the scenario needs a first book (fresh, stock-print spot)")
    clock2["t"] = NOW + dt.timedelta(seconds=60)
    reader2.stock = None
    assert builder2.fetch(clock2["t"]) is None, (
        "parity refused and there was no stock print this cycle, yet a book "
        "shipped -- its spot can only have been a previous cycle's print")


def test_a_live_book_was_paired_with_a_stale_stock_print(tmp_path):
    """The mirror of ``test_a_delayed_book_was_paired_with_a_live_spot``.

    When parity refuses, the stock print may stand in as the book's spot
    only if the book is fresh (<= 60 s). The print's OWN age was never
    checked: a ten-minute-old print, or one with no stamp at all, became
    the spot of a two-second-old book -- two instants, one snapshot."""
    def spot_for(stock_age_s, sub):
        clock = {"t": NOW}
        rows, answers = _paired_book(clock, rights=("C",))  # parity refuses
        stock = (StockPrint(price=100.0, bid=99.9, ask=100.1, quote_time=None)
                 if stock_age_s is None else _stock(clock, age_s=stock_age_s))
        reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
        return _builder(reader, tmp_path / sub).fetch(NOW)

    fresh = spot_for(1.0, "fresh")
    assert fresh is not None and fresh.spot == pytest.approx(100.0), (
        "the contrast: a fresh print beside a fresh book is the documented "
        "fallback")
    assert spot_for(600.0, "stale") is None, (
        "a ten-minute-old stock print became the spot of a fresh book")
    assert spot_for(None, "unstamped") is None, (
        "a stock print of unknown age became the spot of a fresh book")


def test_a_declared_delay_equal_to_the_measured_age_was_labelled_declared(
    tmp_path,
):
    """Worse-of means strictly worse. A declared delay that only EQUALS the
    measured age did not decide anything the measurement had not already
    decided, so the book is measured (``age_basis`` "measured_stamps",
    ``publisher_stamped`` True), as ``ChainSnapshot.age_basis`` documents."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock, age_s=900.0, delay_minutes=15.0)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    snap = _builder(reader, tmp_path).fetch(NOW)
    assert snap is not None
    assert snap.age_basis == "measured_stamps"
    assert snap.publisher_stamped is True


def test_an_old_stock_print_was_flagged_realtime(tmp_path):
    """``underlying_realtime`` is the print's own measured age against
    ``webull_chain.MAX_STOCK_PRINT_REALTIME_AGE_S`` (30 s; the number was ``spot.MAX_PYTH_STAMP_AGE_S`` until P1, 26 Nov 2026): True inside it, False past it, and
    None when the vendor sent no stamp -- never True by default."""
    def realtime_for(age_s, sub):
        clock = {"t": NOW}
        rows, answers = _paired_book(clock)
        stock = (StockPrint(price=100.0, bid=99.9, ask=100.1, quote_time=None)
                 if age_s is None else _stock(clock, age_s=age_s))
        reader = FakeReader(listing_pages=[rows], answers=answers, stock=stock)
        snap = _builder(reader, tmp_path / sub).fetch(NOW)
        assert snap is not None
        return snap.underlying_realtime

    assert realtime_for(5.0, "fresh") is True
    assert realtime_for(120.0, "old") is False, (
        "a two-minute-old stock print was flagged real-time")
    assert realtime_for(None, "unstamped") is None, (
        "an unstamped stock print was given a real-time verdict")


def test_a_held_contract_missing_from_the_listing_went_unquoted():
    """A held position is quoted even when the listing does not carry it.

    ``select_universe`` only added held contracts it found in the listing,
    so a position whose contract the listing filtered out (a status other
    than LISTING, a schema drift under F9's unread-schema caveat) was never
    asked about, and its mark back-filled from an older book (round-3 N3).
    Only the builder's own underlying is added: a held position in another
    root must never enter a TSLA book, and an expired one cannot be quoted."""
    listed = ListingRow("TSLA261020C00100000", "TSLA", EXPIRY, "C", 100.0)
    missing = "TSLA261020C00010000"          # deep ITM, and not listed
    other_root = "AAPL261020C00100000"
    expired = "TSLA260918C00100000"          # before NOW's market date
    # Yesterday's in-memory listing still serves while today's refresh
    # pages, so an expired contract CAN be in the listing a cycle sees.
    expired_listed = ListingRow("TSLA260923C00100000", "TSLA",
                                dt.date(2026, 9, 23), "C", 100.0)

    universe = select_universe([listed, expired_listed], 100.0, {}, NOW,
                               held=[missing, other_root, expired,
                                     expired_listed.occ_symbol])
    hot = {r.occ_symbol for r in universe.hot}
    assert missing in hot, (
        "a held contract absent from the listing was never asked about")
    assert other_root not in hot
    assert expired not in hot
    assert expired_listed.occ_symbol not in hot, (
        "an expired held contract was asked about: no answer can come, and "
        "the empty slot only lowers the hot band's coverage")
    assert universe.hot[0].occ_symbol == missing, "held first"


def test_an_unanswered_re_ask_kept_an_unstamped_warm_row_alive(tmp_path):
    """An unstamped warm row ages from when it was ANSWERED, not asked.

    The round-4 prune aged an unstamped row by ``_warm_last_asked``. The
    sweep re-asks a warm symbol whether or not the venue answers, so a row
    answered once and never again had its age reset every cycle and stayed
    in the book indefinitely, older than ``WARM_MAX_AGE_S`` -- stale state
    kept alive by the very requests that failed to refresh it."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    wing = "TSLA261020C00150000"   # far OTM: warm band only
    rows.append(_raw(wing))
    answers[wing] = VendorAnswer(
        _q(wing, "TSLA", EXPIRY, "C", 150.0, bid=0.20, ask=0.25, delta=0.03),
        None)                       # answered, with no vendor stamp
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, warm_max_age_s=100.0,
                       wall_clock=lambda: clock["t"])

    first = builder.fetch(NOW)
    assert first is not None and wing in {q.occ_symbol for q in first.quotes}
    del reader.answers[wing]        # the venue stops answering for it

    snap = None
    for k in (1, 2, 3):
        clock["t"] = NOW + dt.timedelta(seconds=60 * k)
        snap = builder.fetch(clock["t"])
        assert snap is not None
    asked_last = set(reader.snapshot_calls[-1]) | {
        s for batch in reader.snapshot_calls[-2:] for s in batch}
    assert wing in asked_last, "the scenario needs the wing re-asked"
    assert wing not in {q.occ_symbol for q in snap.quotes}, (
        "an unstamped warm row answered 180s ago, against a 100s "
        "WARM_MAX_AGE_S, was still in the book because it kept being asked")


def test_an_unstamped_warm_delta_was_refreshed_as_new_every_cycle(tmp_path):
    """A cached vendor delta keeps the instant it was OBSERVED.

    Every cycle re-ran the whole warm cache through the delta cache with
    ``observed_at = quote_time or now``, so an unstamped warm answer's delta
    was re-dated to the current cycle each time and never passed
    ``DELTA_CACHE_MAX_AGE_S``: a delta from many minutes ago steered
    selection as though it had just been observed."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    wing = "TSLA261020C00150000"
    rows.append(_raw(wing))
    answers[wing] = VendorAnswer(
        _q(wing, "TSLA", EXPIRY, "C", 150.0, bid=0.20, ask=0.25, delta=0.03),
        None)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"])

    assert builder.fetch(NOW) is not None
    assert builder._last_delta[wing][1] == NOW
    del reader.answers[wing]

    for seconds in (300, 700):
        clock["t"] = NOW + dt.timedelta(seconds=seconds)
        assert builder.fetch(clock["t"]) is not None

    _value, observed_at = builder._last_delta.get(wing, (None, NOW))
    assert observed_at == NOW, (
        f"a delta answered at {NOW:%H:%M:%S} is dated {observed_at:%H:%M:%S}"
        " -- re-dated by a cycle that never observed it")


def test_a_wing_sweeps_iv_overwrote_this_cycles_at_the_money_iv(tmp_path):
    """The at-the-money IV per expiry is the median over EVERY near-the-money
    row the builder holds, not whichever pass wrote last.

    The hot pass computed it from this cycle's hot answers, and the warm
    pass then overwrote the same expiry with a median over the warm cache
    alone -- the in-the-money legs a delta filter left out of hot -- so
    this cycle's hot observations for that expiry were thrown away."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock, iv=0.50)
    for strike in (90.0, 91.0):
        put = f"TSLA261020P00{int(strike * 1000):06d}"
        call = f"TSLA261020C00{int(strike * 1000):06d}"
        rows += [_raw(put), _raw(call)]
        answers[put] = VendorAnswer(
            _q(put, "TSLA", EXPIRY, "P", strike, delta=-0.30, iv=0.50),
            NOW - dt.timedelta(seconds=2))
        # In-the-money calls within 10% of spot: warm, not hot, at COLD_IV.
        answers[call] = VendorAnswer(
            _q(call, "TSLA", EXPIRY, "C", strike, delta=0.75, iv=0.90),
            NOW - dt.timedelta(seconds=2))
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"])

    snap = builder.fetch(NOW)
    assert snap is not None

    # Scenario precondition, not the regression guard below. The cold-start
    # probe (WO-A) answers the single nearest-to-spot strike per expiry and
    # folds its answers into `hot_answers` (webull_chain.py:939), so
    # `reader.snapshot_calls[1:]` -- everything after that one probe call --
    # is hot-PLUS-warm, not warm alone: a symbol lands there whether the
    # delta filter kept it in hot or pushed it to warm. Asserting membership
    # in that union would still pass even if this scenario stopped producing
    # a genuine hot/warm split, which would make the assertion below pass
    # for the wrong reason -- exactly the shape of a decorative test.
    # `_warm_cache` is what `_learn_atm_iv`'s join actually reads
    # (webull_chain.py:1055), so it is the one signal that is true only when
    # the in-the-money call was answered into the WARM pass specifically.
    assert "TSLA261020C00090000" in builder._warm_cache, (
        "the scenario needs the in-the-money calls answered into the WARM "
        "cache, not the hot pass -- if a hot pass had already seen this "
        "call's IV, the join this test guards would be indistinguishable "
        "from the overwrite it replaced")

    # The substantive assertion. Mutation-confirmed: reverting the join at
    # webull_chain.py:1055 from `self._learn_atm_iv({**self._warm_cache,
    # **hot_answers}, ref_spot)` to `self._learn_atm_iv(self._warm_cache,
    # ref_spot)` alone makes this fail with ATM IV 0.90, not 0.50.
    assert builder._atm_iv_by_expiry[EXPIRY] == pytest.approx(0.50), (
        f"ATM IV {builder._atm_iv_by_expiry[EXPIRY]:.2f}: the warm pass "
        "replaced this cycle's hot at-the-money IV instead of joining it")


def test_a_measured_age_that_contradicted_the_declared_delay_went_unlogged(
    tmp_path, caplog,
):
    """The module docstring promised that a disagreement of more than 60 s
    between the measured stamp age and the declared delay is logged "either
    way, win or lose" (design section 1). The code logged only when the
    DECLARED delay won, so a feed declaring real time while its stamps were
    five minutes old said nothing at all."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock, age_s=300.0, delay_minutes=0.0)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path)

    with caplog.at_level("WARNING", logger="tbot.data.webull_chain"):
        snap = builder.fetch(NOW)
    assert snap is not None and snap.age_basis == "measured_stamps"
    said = [r.getMessage() for r in caplog.records if "disagree" in r.getMessage()]
    assert said, (
        "a 300s measured age against a declared 0-minute delay was not "
        "logged as a contradiction")

    # And inside 60 s it is not a contradiction worth a warning.
    caplog.clear()
    clock2 = {"t": NOW}
    rows2, answers2 = _paired_book(clock2, age_s=3.0, delay_minutes=0.0)
    reader2 = FakeReader(listing_pages=[rows2], answers=answers2,
                         stock=_stock(clock2))
    with caplog.at_level("WARNING", logger="tbot.data.webull_chain"):
        assert _builder(reader2, tmp_path / "agree").fetch(NOW) is not None
    assert not [r for r in caplog.records if "disagree" in r.getMessage()]


def test_the_cycle_line_reported_warm_coverage_against_symbols_never_asked(
    tmp_path, caplog,
):
    """The per-cycle log line is this source's reader (design section 1,
    "the log is the reader"): requests, seconds, hot and warm coverage,
    measured versus declared age, stock age.

    It divided warm answers by the symbols the cycle INTENDED to ask, not
    the ones it dispatched, so a budget-cut sweep read as a venue that
    ignored most of what it was asked. And it carried neither the request
    count, nor which age decided the book, nor the stock print's age."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    warm_expiry = NOW.date() + dt.timedelta(days=50)
    for strike in range(80, 140):
        sym = f"TSLA{warm_expiry:%y%m%d}C00{strike * 1000:06d}"
        rows.append(_raw(sym))
        answers[sym] = VendorAnswer(
            _q(sym, "TSLA", warm_expiry, "C", float(strike), delta=0.40),
            NOW - dt.timedelta(seconds=2))
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock, age_s=4.0))
    tick = {"t": 0.0}
    reader.on_snapshot = lambda _b: tick.__setitem__("t", tick["t"] + 0.3)
    builder = _builder(reader, tmp_path, budget_s=0.8,
                       clock=lambda: tick["t"], warm_requests_per_cycle=10)

    with caplog.at_level("INFO", logger="tbot.data.webull_chain"):
        snap = builder.fetch(NOW)
    assert snap is not None
    lines = [r.getMessage() for r in caplog.records
             if r.getMessage().startswith("webull_chain: hot ")]
    assert len(lines) == 1, lines
    line = lines[0]
    # Identified by symbol (the warm expiry's own date), not by call
    # position: the cold-start probe (WO-A) may dispatch a batch of its own
    # before the hot ask, so "everything after the first call" is no longer
    # necessarily the warm sweep.
    warm_tag = f"TSLA{warm_expiry:%y%m%d}"
    warm_dispatched = sum(
        1 for batch in reader.snapshot_calls for s in batch
        if s.startswith(warm_tag))
    import re
    m = re.search(r"warm (\d+)/(\d+)", line)
    assert m is not None, line
    assert int(m.group(2)) == warm_dispatched, (
        f"{line!r}: warm coverage is divided by symbols never asked "
        f"({warm_dispatched} were dispatched)")
    requests = len(reader.snapshot_calls) + len(reader.list_calls) + reader.stock_calls
    assert f"{requests} requests" in line, line
    assert "measured_stamps" in line, line
    assert "stock 4s" in line, line


def test_the_per_contract_memory_grew_without_bound(tmp_path):
    """The builder lives for the whole process. Its per-contract maps --
    cached deltas, at-the-money IV per expiry, when each warm symbol was
    last asked or answered -- were never pruned, so every contract ever
    listed stayed in memory for the life of the bot (round-2/3/4 N7).
    Entries nothing can use any more go: an expired expiry, a delta past
    ``DELTA_CACHE_MAX_AGE_S``, a symbol no longer in the listing."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    reader = FakeReader(listing_pages=[rows], answers=answers,
                        stock=_stock(clock))
    builder = _builder(reader, tmp_path, wall_clock=lambda: clock["t"])
    gone_expiry = dt.date(2026, 9, 18)
    delisted = "TSLA260918C00100000"
    builder._atm_iv_by_expiry[gone_expiry] = 0.6
    builder._last_delta[delisted] = (0.4, NOW - dt.timedelta(hours=2))
    builder._warm_last_asked[delisted] = NOW - dt.timedelta(hours=2)
    builder._warm_received_at[delisted] = NOW - dt.timedelta(hours=2)

    assert builder.fetch(NOW) is not None
    assert gone_expiry not in builder._atm_iv_by_expiry
    assert delisted not in builder._last_delta
    assert delisted not in builder._warm_last_asked
    assert delisted not in builder._warm_received_at


def test_a_non_standard_or_unlisted_contract_entered_the_listing(tmp_path):
    """Design section 1 keeps a listing row only when it is the right root,
    ``def_type`` STANDARD, multiplier 100, status LISTING and not already
    expired against the market's own date. Only the root was tested, so any
    of the other four could be deleted with the suite still green (WB-2
    verifier round 4, N1). An unknown multiplier is not 100."""
    kept = _raw("TSLA261020C00100000")
    rejected = [
        _raw("TSLA260923C00100000"),                           # expired
        _raw("TSLA261020C00101000", def_type="ADJUSTED"),
        _raw("TSLA261020C00102000", multiplier=10),
        _raw("TSLA261020C00103000", status="DELISTED"),
        {**_raw("TSLA261020C00104000"), "multiplier": None},  # unknown
    ]
    reader = FakeReader(listing_pages=[[kept, *rejected]])
    rows = _builder(reader, tmp_path)._ensure_listing(NOW, lambda: 10.0)
    assert {r.occ_symbol for r in rows} == {"TSLA261020C00100000"}, (
        f"kept {sorted(r.occ_symbol for r in rows)}")


def test_a_half_paged_listing_refresh_replaced_the_complete_one(tmp_path):
    """A warm refresh pages two a cycle while the old listing keeps serving;
    the new one is swapped in only when it is complete (design section 1).
    Serving a half-paged listing drops every contract on the pages not yet
    read -- near expiries are on LATER pages (F7)."""
    open_now = dt.datetime(2026, 9, 24, 13, 30, tzinfo=dt.UTC)
    a, b, c = (_raw("TSLA261020C00100000"), _raw("TSLA261020C00110000"),
               _raw("TSLA261020C00120000"))
    reader = FakeReader(listing_pages=[[a]])
    builder = _builder(reader, tmp_path, listing_max_age_s=3600.0)
    assert {r.occ_symbol for r in builder._ensure_listing(open_now, lambda: 10.0)} == {
        "TSLA261020C00100000"}

    # The refreshed listing's FIRST page differs from the old listing, so a
    # refresh swapped in after any page but the last is visible.
    reader.listing_pages = [[b], [a], [c]]
    later = open_now + dt.timedelta(hours=2)
    mid = builder._ensure_listing(later, lambda: 10.0)
    assert {r.occ_symbol for r in mid} == {"TSLA261020C00100000"}, (
        "a refresh with one page still unread replaced the complete listing")
    done = builder._ensure_listing(later + dt.timedelta(minutes=1), lambda: 10.0)
    assert {r.occ_symbol for r in done} == {
        "TSLA261020C00100000", "TSLA261020C00110000", "TSLA261020C00120000"}


def test_a_request_was_issued_after_the_budget_was_already_spent(tmp_path):
    """The budget is checked BEFORE each request. A stock snapshot that eats
    the whole budget leaves nothing for the hot band: not one snapshot
    request may go out. Checking after each request instead sends one
    request past the budget every cycle (round-2/4 N1: the existing
    slow-venue test could not tell the two apart)."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    tick = {"t": 0.0}

    class SlowStock(FakeReader):
        def stock_snapshot(self, symbol):
            tick["t"] += 10.0
            return super().stock_snapshot(symbol)

    reader = SlowStock(listing_pages=[rows], answers=answers,
                       stock=_stock(clock))
    builder = _builder(reader, tmp_path, budget_s=6.0, clock=lambda: tick["t"])
    assert builder.fetch(NOW) is None
    assert reader.snapshot_calls == [], (
        f"{len(reader.snapshot_calls)} snapshot request(s) went out after "
        "the budget was already spent")


def test_a_listing_page_through_ignored_the_published_rate_limit(tmp_path):
    """The option-contract LIST endpoint has its own per-60s cap
    (design section 10). A cold page-through longer than that stops and
    resumes next window, recorded as not asked -- it never sends one more."""
    pages = [[_raw(f"TSLA261020C00{100 + i:03d}000")]
             for i in range(LISTING_REQUESTS_PER_60S + 6)]
    reader = FakeReader(listing_pages=pages)
    builder = _builder(reader, tmp_path, budget_s=600.0)
    with pytest.raises(SourceNotDue):
        builder._ensure_listing(NOW, lambda: 600.0)
    assert len(reader.list_calls) == LISTING_REQUESTS_PER_60S, (
        f"{len(reader.list_calls)} listing requests in one 60s window")


def test_a_naive_now_was_accepted_as_utc(tmp_path):
    """A naive ``now`` is an error, not a default to UTC (CLAUDE.md section
    1), and it is refused before anything is asked."""
    reader = FakeReader(listing_pages=[[_raw("TSLA261020C00100000")]])
    with pytest.raises(ValueError):
        _builder(reader, tmp_path).fetch(NOW.replace(tzinfo=None))
    assert not reader.list_calls and not reader.snapshot_calls


def test_a_listing_from_last_night_was_reused_after_midnight(tmp_path):
    """A persisted listing is reused after a restart only for the SAME market
    date. At 21:30 Eastern a listing is written for that session; a restart
    at 00:30 Eastern is three hours later -- inside ``LISTING_MAX_AGE_S`` --
    but a new market date, and yesterday's listing still holds the contracts
    that expired yesterday (round-3/4 N6: only the age half was tested)."""
    evening = dt.datetime(2026, 9, 24, 1, 30, tzinfo=dt.UTC)   # 21:30 ET 9/23
    after_midnight = dt.datetime(2026, 9, 24, 4, 30, tzinfo=dt.UTC)  # 00:30 ET
    assert market_date(evening) != market_date(after_midnight)

    reader1 = FakeReader(listing_pages=[[_raw("TSLA260923C00100000")]])
    _builder(reader1, tmp_path)._ensure_listing(evening, lambda: 10.0)

    reader2 = FakeReader(listing_pages=[[_raw("TSLA261016C00110000")]])
    rows = _builder(reader2, tmp_path)._ensure_listing(after_midnight,
                                                       lambda: 10.0)
    assert reader2.list_calls, (
        "last night's persisted listing was reused on a new market date")
    assert {r.occ_symbol for r in rows} == {"TSLA261016C00110000"}


def test_an_even_count_median_age_took_the_fresher_middle_row():
    """On an even count the book's median stamp is the OLDER middle row --
    the conservative side, never the fresher one."""
    from tbot.data.webull_chain import _median_ts

    older, newer = NOW - dt.timedelta(seconds=90), NOW - dt.timedelta(seconds=10)
    assert _median_ts([newer, older]) == older
    assert _median_ts([NOW, newer, older, NOW]) == newer


def test_a_reader_that_broke_its_never_raises_promise_crashed_the_cycle(
    tmp_path,
):
    """The reader protocol promises never to raise. If one does anyway, the
    builder records it and returns ``None`` -- a cycle never raises."""
    clock = {"t": NOW}
    rows, answers = _paired_book(clock)

    class Broken(FakeReader):
        def snapshot(self, symbols):
            raise RuntimeError("a reader that broke its promise")

    reader = Broken(listing_pages=[rows], answers=answers, stock=_stock(clock))
    assert _builder(reader, tmp_path).fetch(NOW) is None
