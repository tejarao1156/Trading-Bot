"""The overlay is called from the loop, not merely importable from it.

This repository's most expensive recurring defect is a subsystem that is built,
tested and never called. The reflection log had no writer, the calibrator had
no caller, the proposer received news clusters and ignored them, and one single
day produced five more: `refresh_rates` merged with zero callers, `venue_status`
served and rendered with nothing writing it, restored learning loaded but never
published, `reconcile()`'s return value discarded, GEX provenance computed and
read by nobody. Every one of them passed its unit tests.

``tbot.data.webull_quotes`` was in exactly that state on purpose, with a test
saying so. These tests are what replaces that promise: they walk the real
``get_chain`` the engine calls, with a fake vendor, and assert the four things
the standing rule asks to be named before a feature is finished --

* **the writer**: ``WebullQuotes.overlays``, on the chain fetch, once a cycle;
* **the reader**: the snapshot the rest of the cycle prices from, which is what
  ``_publish`` stores and what the dashboard renders;
* **across a restart**: nothing is carried; the overlay is recomputed from the
  cycle's own book, so a restart loses a request and no state;
* **which venue is asking**: the source name travels on every field it filled.
"""
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainSelection
from tbot.data.quote_overlay import Overlay

NOW = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
SNAP_TS = dt.datetime(2026, 9, 3, 14, 45, tzinfo=dt.UTC)


class FakeQuotes:
    """A vendor that answers, recording what it was asked.

    It is a stand-in for ``WebullQuotes`` and it is deliberately the only shape
    the loop depends on: ``overlays(symbols) -> dict[str, Overlay]``. The
    trading loop holds no Webull type, so a second stamping source needs no
    change above ``data/``.
    """

    def __init__(self, answer_for=(), *, stamp=None, raises=False):
        self.asked: list[list[str]] = []
        self._answer_for = set(answer_for)
        self._stamp = stamp
        self._raises = raises

    def overlays(self, symbols):
        self.asked.append(list(symbols))
        if self._raises:
            raise RuntimeError("the vendor fell over")
        return {
            s: Overlay(source="webull_quotes", quoted_at=self._stamp,
                       bid=1.20, ask=1.24, bid_size=3.0, ask_size=4.0,
                       iv=0.44, delta=0.22, gamma=0.012, theta=-0.06,
                       vega=0.18, open_interest=9000.0)
            for s in symbols if s in self._answer_for}


def _book() -> ChainSnapshot:
    """A Nasdaq-shaped book: no sizes, and a gap of the kind the overlay fills.

    ``TSLA260911C00390000`` is complete and tradeable -- the contracts under
    consideration. ``TSLA260911C00395000`` is refused by R3 only because
    Nasdaq published ``--`` for open interest, which is 28.9% of its quoted
    rows on the live chain, and the zero substituted for it is ours.
    """
    quotes = []
    for strike, oi, oi_known, iv in ((390.0, 9000.0, True, 0.44),
                                     (395.0, 0.0, False, 0.0)):
        quotes.append(OptionQuote(
            occ_symbol=f"TSLA260911C{int(strike * 1000):08d}", root="TSLA",
            expiry=dt.date(2026, 9, 11), right="C", strike=strike,
            bid=1.20, ask=1.24, bid_size=None, ask_size=None, last=1.22,
            volume=12000.0, open_interest=oi, open_interest_known=oi_known,
            iv=iv, delta=0.22 if iv else 0.0, gamma=0.012 if iv else 0.0,
            theta=-0.06 if iv else 0.0, vega=0.0, vega_known=False))
    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=SNAP_TS, ingest_ts=SNAP_TS,
        spot=372.81, quotes=quotes, publisher_stamped=False,
        assumed_delay_s=900.0, greeks_source="solved")


@pytest.fixture()
def wired(tmp_path):
    """A real application whose only fiction is the router and the vendor."""
    from tbot.app import build

    def make(quotes):
        app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"},
                    quotes_source=quotes)
        book = _book()
        app.dashboard.chain_router.fetch = lambda now: ChainSelection(
            snapshot=book, chosen="nasdaq_chain", quality=0.63)
        return app, book
    return make


def test_the_overlay_is_asked_on_the_chain_fetch_the_engine_actually_calls():
    """The writer, and the cycle it runs on. ``engine.fetch_chain`` IS
    ``build``'s ``get_chain``: if the overlay were wired anywhere else, this
    would pass through it untouched."""
    import tempfile

    from tbot.app import build

    quotes = FakeQuotes({"TSLA260911C00390000", "TSLA260911C00395000"},
                        stamp=SNAP_TS - dt.timedelta(minutes=15))
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_DRY_RUN": "true"},
                quotes_source=quotes)
    try:
        book = _book()
        app.dashboard.chain_router.fetch = lambda now: ChainSelection(
            snapshot=book, chosen="nasdaq_chain", quality=0.63)
        out = app.engine.fetch_chain(NOW)
    finally:
        app.close()

    assert quotes.asked, "the cycle never asked the supplementary source"
    assert out is not book, "the overlaid book was not what the cycle returned"
    filled = {q.occ_symbol: q for q in out.quotes}
    gap = filled["TSLA260911C00395000"]
    assert gap.source_of("delta") == "webull_quotes"
    assert gap.open_interest == 9000.0 and gap.open_interest_known
    assert gap.has_vendor_stamp, "no contract carried a measured age"


@pytest.mark.usefixtures("offline_world")
def test_the_overlaid_book_is_what_the_rest_of_the_cycle_prices_from(wired):
    """The reader. Publishing the router's own snapshot instead would leave the
    mark fallback, the Parquet record and the view all reading a book whose
    gaps had been filled for nobody."""
    quotes = FakeQuotes({"TSLA260911C00390000"},
                        stamp=SNAP_TS - dt.timedelta(minutes=15))
    app, _ = wired(quotes)
    try:
        app.engine.fetch_chain(NOW)
        app.run_once(NOW)
        snap = app.dashboard.snapshot
    finally:
        app.close()
    assert snap is not None
    assert snap.overlaid_contracts >= 1, (
        "the book the dashboard shows has none of the overlay in it")


def test_no_more_than_the_venues_batch_cap_is_ever_asked_for(wired):
    """Twenty is enforced server-side with an HTTP 417, and a 417 mid-session
    is a source that silently stops answering. The adapter chunks; the caller
    must not hand it a list that makes chunking necessary in the first place,
    because 2,293 contracts is 115 requests and 26 seconds of a 60s cycle."""
    from tbot.data.webull_quotes import MAX_SYMBOLS_PER_REQUEST

    quotes = FakeQuotes()
    app, _ = wired(quotes)
    try:
        app.engine.fetch_chain(NOW)
    finally:
        app.close()
    assert quotes.asked
    for batch in quotes.asked:
        assert len(batch) <= MAX_SYMBOLS_PER_REQUEST, (
            f"asked for {len(batch)} symbols against a cap of "
            f"{MAX_SYMBOLS_PER_REQUEST}")


def test_a_vendor_that_falls_over_leaves_the_cycle_its_chain(wired):
    """A cycle never raises, and the degraded mode is "no sizes this cycle",
    never "no chain". A supplementary source that can end a session is a new
    single point of failure in a system whose whole design refuses them."""
    quotes = FakeQuotes({"TSLA260911C00390000"}, raises=True)
    app, book = wired(quotes)
    try:
        out = app.engine.fetch_chain(NOW)
    finally:
        app.close()
    assert out is book, "a vendor failure cost the cycle its chain"


def test_a_slow_vendor_is_skipped_rather_than_waited_on_next_cycle(wired):
    """The mistake, already paid for in full: honouring a delay by waiting.

    A ``Crawl-delay: 600`` was honoured with ``time.sleep`` and stopped the
    whole trading loop for ten minutes -- 8 of 22 live cycles took 601 seconds
    against a 60-second budget and the dashboard reported the bot as not
    running. The rule that came out of it is "skip the source, never wait", and
    the cost of asking a hanging host is paid before its answer says anything.
    So one overrun stops the asking for a cooldown.
    """
    import tbot.app as app_mod

    # The budget is moved to zero rather than the vendor being made genuinely
    # slow: a test that waits five seconds to prove the loop must not wait is
    # the same mistake in a different costume.
    slow = FakeQuotes({"TSLA260911C00390000"},
                      stamp=SNAP_TS - dt.timedelta(minutes=15))
    app, book = wired(slow)
    budget = app_mod.QUOTE_OVERLAY_BUDGET_S
    try:
        app_mod.QUOTE_OVERLAY_BUDGET_S = 0.0
        first = app.engine.fetch_chain(NOW)
        second = app.engine.fetch_chain(NOW + dt.timedelta(minutes=1))
    finally:
        app_mod.QUOTE_OVERLAY_BUDGET_S = budget
        app.close()

    assert len(slow.asked) == 1, (
        "a host that had just overrun the budget was asked again immediately")
    assert first is not book, "the first cycle still uses the answer it paid for"
    assert second is book, "the second cycle asked anyway"


def test_an_unarmed_host_asks_nothing_and_changes_nothing(wired):
    """It ships disarmed. Shipping it armed would reach a venue from every
    container and CI run that installs the package."""
    app, book = wired(None)
    try:
        out = app.engine.fetch_chain(NOW)
    finally:
        app.close()
    assert out is book
    assert out.overlaid_contracts == 0 and out.measured_age_contracts == 0


def test_a_restart_carries_no_overlay_state_to_be_stale(wired):
    """Across a restart. The overlay is recomputed from the cycle's own book
    every time, so a restart loses one request and no state -- which is the
    only answer that cannot produce a stamp from a session that has ended."""
    quotes = FakeQuotes({"TSLA260911C00390000"},
                        stamp=SNAP_TS - dt.timedelta(minutes=15))
    app, _ = wired(quotes)
    try:
        first = app.engine.fetch_chain(NOW)
        second = app.engine.fetch_chain(NOW + dt.timedelta(minutes=1))
    finally:
        app.close()
    assert len(quotes.asked) == 2, "the second cycle reused the first's answer"
    assert first.measured_age_contracts == second.measured_age_contracts


def test_the_candidate_list_covers_both_what_is_ranked_and_what_is_blocked():
    """The sample is twenty of 2,293, so which twenty is the whole feature.

    Ranking first and filling second would spend every slot on contracts that
    already pass, and the greek-coverage half of this work would never be
    asked about once -- the "rank only what you can buy" mistake with the
    groups swapped.

    Two books, because they catch different defects. The Nasdaq-shaped
    ``_book()`` proves the row refused only on an unpublished ``--`` (open
    interest and greeks both absent) lands in the blocked group at all. It
    has one row per group, so every ordering of the two groups returns the
    same set: alone it could not tell an interleave from a concatenation,
    which is how this test once passed with ``a + b``, ``b + a`` and
    ``sorted(a + b)`` in place of the interleave. The second book has two
    ranked rows and one blocked row farther from spot, where each of those
    orderings -- and a blocked-first interleave -- returns a different list;
    and with a two-slot limit the concatenation leaves the blocked row out.
    """
    from tbot.app import measured_quote_candidates

    book = _book()
    picked = measured_quote_candidates(
        book, config=_CANDIDATE_CONFIG, cap=800.0, asof=dt.date(2026, 9, 3))
    assert set(picked) == {"TSLA260911C00390000", "TSLA260911C00395000"}, (
        "the contract blocked only by an unpublished open interest was never "
        "asked about, so the gap it represents can never be filled")

    near_ranked, far_ranked = "TSLA260911C00375000", "TSLA260911C00380000"
    blocked = "TSLA260911C00700000"
    crowded = _crowded_book(n_ranked=2, n_blocked=1)
    in_order = measured_quote_candidates(
        crowded, config=_CANDIDATE_CONFIG, cap=800.0, asof=dt.date(2026, 9, 3))
    assert in_order == [near_ranked, blocked, far_ranked], (
        "ranked and blocked rows must alternate, ranked first: concatenating "
        "the groups, sorting them together by distance or putting the blocked "
        f"group first each give a different list; got {in_order}")

    two_slots = measured_quote_candidates(
        crowded, config=_CANDIDATE_CONFIG, cap=800.0, asof=dt.date(2026, 9, 3),
        limit=2)
    assert two_slots == [near_ranked, blocked], (
        "with the slots exhausted the blocked row must still be asked about; "
        f"got {two_slots}")


def test_an_open_position_is_asked_about_before_any_candidate():
    """An exit is priced every cycle, and a position the book cannot price
    drives the capability ladder to L1_FROZEN. The held names get the measured
    staleness first."""
    from tbot.app import measured_quote_candidates

    book = _book()
    picked = measured_quote_candidates(
        book, config={"max_dte": 45, "min_premium": 0.5,
                      "max_spread_fraction": 0.10, "min_open_interest": 200},
        cap=800.0, asof=dt.date(2026, 9, 3),
        held=["TSLA260911C00395000"], limit=1)
    assert picked == ["TSLA260911C00395000"]


def _crowded_book(n_ranked: int, n_blocked: int) -> ChainSnapshot:
    """A book with more rows in one group than the venue's twenty-symbol cap.

    ``_book()`` has two quotes against a limit of twenty, so it never runs out
    of slots, and on it concatenating the groups returns exactly what
    interleaving returns. The live book has 2,293 contracts and more than
    twenty in the ranked group alone, which is the case these tests pin.

    Ranked rows sit nearest spot and blocked rows farthest, so merging the two
    groups and sorting by distance -- the other way to lose the interleave --
    also queues the blocked group last and is caught by the same test.
    """
    rows = ([(375.0 + 5.0 * i, 9000.0, True) for i in range(n_ranked)]
            + [(700.0 + 5.0 * i, 0.0, False) for i in range(n_blocked)])
    quotes = [OptionQuote(
        occ_symbol=f"TSLA260911C{int(strike * 1000):08d}", root="TSLA",
        expiry=dt.date(2026, 9, 11), right="C", strike=strike,
        bid=1.20, ask=1.24, bid_size=None, ask_size=None, last=1.22,
        volume=12000.0, open_interest=oi, open_interest_known=known,
        iv=0.44, delta=0.22, gamma=0.012, theta=-0.06, vega=0.0,
        vega_known=False) for strike, oi, known in rows]
    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=SNAP_TS, ingest_ts=SNAP_TS,
        spot=372.81, quotes=quotes, publisher_stamped=False,
        assumed_delay_s=900.0, greeks_source="solved")


_CANDIDATE_CONFIG = {"max_dte": 45, "min_premium": 0.5,
                     "max_spread_fraction": 0.10, "min_open_interest": 200}


def test_concatenating_ranked_before_blocked_starves_every_unknown_open_interest_row():
    """The mistake: groups 2 and 3 concatenated instead of interleaved.

    With 25 ranked rows and a limit of 20, ``ranked + blocked`` spends all
    twenty slots on contracts that already pass, and the row refused only on a
    zero this code substituted for Nasdaq's ``--`` is never asked about. The
    greek-coverage half of the overlay then does nothing, and nothing raises.
    Measured before this test existed: that mutation passed the whole suite,
    because the test above uses a two-quote book that never runs out of slots.
    """
    from tbot.app import measured_quote_candidates
    from tbot.data.webull_quotes import MAX_SYMBOLS_PER_REQUEST

    book = _crowded_book(n_ranked=25, n_blocked=1)
    blocked = "TSLA260911C00700000"
    picked = measured_quote_candidates(
        book, config=_CANDIDATE_CONFIG, cap=800.0, asof=dt.date(2026, 9, 3),
        limit=MAX_SYMBOLS_PER_REQUEST)

    assert len(picked) == MAX_SYMBOLS_PER_REQUEST
    assert blocked in picked, (
        "25 ranked rows took every one of 20 slots and the contract blocked "
        "only by an unpublished open interest was never asked about")
    assert picked.index(blocked) == 1, (
        "the blocked group must alternate with the ranked group, not queue "
        f"behind it; it was asked at position {picked.index(blocked)}")


def test_a_crowded_blocked_group_does_not_take_the_slots_of_contracts_that_pass():
    """The same mistake in the other direction, and requirement zero.

    A quarter of Nasdaq's rows carry ``--`` for open interest, so the blocked
    group can be the crowded one. Putting it first would spend every slot on
    contracts R3 refuses today and leave the ones the proposer is about to
    price -- the contracts the measured age is for -- with no measured age.
    """
    from tbot.app import measured_quote_candidates
    from tbot.data.webull_quotes import MAX_SYMBOLS_PER_REQUEST

    book = _crowded_book(n_ranked=2, n_blocked=25)
    picked = measured_quote_candidates(
        book, config=_CANDIDATE_CONFIG, cap=800.0, asof=dt.date(2026, 9, 3),
        limit=MAX_SYMBOLS_PER_REQUEST)

    assert len(picked) == MAX_SYMBOLS_PER_REQUEST
    assert picked[0] == "TSLA260911C00375000", (
        "the nearest tradeable contract was not asked about first")
    assert {"TSLA260911C00375000", "TSLA260911C00380000"} <= set(picked), (
        "a crowded blocked group took the slots of contracts that pass R3")
