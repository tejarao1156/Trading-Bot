"""VAL-3 survivor 2: an exit line named the rule and the price, never the book.

``_run_exits`` receives ``snapshot: ChainSnapshot | None`` and decides every
exit with it in scope, but before this fix neither ``_log_exit``'s line nor
the exit's recorded order said ``snapshot.source``, ``snapshot.data_age_s`` or
``snapshot.age_is_measured``. After Webull is armed the router can hand this
stage ``webull_chain`` one cycle (seconds old, measured) and ``cboe_delayed``
the next (900 seconds, assumed, on a fallback), and an operator reading a
fired stop in the log had no way to tell which book it fired on.

Reporting only: every case below fires the identical stop at the identical
price on the identical book of quotes, and the assertions are entirely about
what the line and the recorded order *say*, never about whether or at what
price the exit happens.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_engine import make_engine
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)
OPENED = NOW - dt.timedelta(minutes=20)

# `registry`/`ladder` are duplicated from tests/test_engine.py rather than
# imported: this file owns only itself, and an imported pytest fixture whose
# name is also a test's parameter name reads to ruff as an unused import
# shadowed by that parameter (F811), which it is not -- pytest injects it by
# name. See tests/test_deferred_wave_g22.py for the same note.


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for n in r.sources:
        r.get(n).record_success(NOW.astimezone(dt.UTC),
                                content_ts=NOW.astimezone(dt.UTC))
    return r


@pytest.fixture()
def ladder(registry):
    lad = CapabilityLadder(registry)
    lad.evaluate(NOW, market_open=True)
    lad.evaluate(NOW, market_open=True)
    return lad


def _stopped_out_portfolio(occ: str) -> Portfolio:
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=1.20, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04),
        fill_key=f"entered-{occ}")
    return pf


def _fire_the_stop(ladder, snapshot, *, dry_run=True, on_order=None):
    """The same -50% stop, on whatever book ``snapshot`` describes."""
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = _stopped_out_portfolio(q.occ_symbol)
    eng = make_engine(ladder, snapshot, dry_run=dry_run, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [],
                      marks=lambda: {q.occ_symbol: 0.61}, on_order=on_order)
    return eng.tick(NOW)


def test_an_exit_line_did_not_say_how_old_its_book_was(ladder):
    """A real-time book and a 15-minute-old one must not read the same.

    ``webull_chain`` here is stamped and 2 seconds old (``publisher_stamped``
    default True, ``ingest_ts`` 2s after ``snapshot_ts``); ``cboe_delayed`` is
    unstamped with a declared 900-second delay. The rule that fired, the
    numbers it fired on and the outcome are identical in both cases -- only
    the book differs, and the line must say so.
    """
    fresh = ChainSnapshot(
        source="webull_chain",
        snapshot_ts=NOW - dt.timedelta(seconds=2), ingest_ts=NOW,
        spot=353.0, quotes=[quote(bid=0.59, ask=0.63, last=0.61)])
    stale = ChainSnapshot(
        source="cboe_delayed",
        snapshot_ts=NOW, ingest_ts=NOW, spot=353.0,
        quotes=[quote(bid=0.59, ask=0.63, last=0.61)],
        publisher_stamped=False, assumed_delay_s=900.0)

    fresh_result = _fire_the_stop(ladder, fresh)
    stale_result = _fire_the_stop(ladder, stale)

    assert fresh_result.exits, "the stop never fired on the fresh book"
    assert stale_result.exits, "the stop never fired on the stale book"
    fresh_line, stale_line = fresh_result.exits[0], stale_result.exits[0]

    # Both lines still say what they always said.
    assert "stop" in fresh_line and "stop" in stale_line

    # And now they say how old the book behind the decision was, and the two
    # do not read the same.
    assert "webull_chain 2s measured" in fresh_line, fresh_line
    assert "cboe_delayed 900s assumed" in stale_line, stale_line


def test_a_remembered_quote_names_its_own_book_not_the_cycle_that_has_none(
        ladder):
    """No chain reached THIS cycle, but the memory that priced the exit did
    come from one, and the line says so (VAL-3 review round 2).

    ``_run_exits`` still runs off marks and this engine's own remembered
    quotes with ``snapshot=None`` this cycle -- that is the point of the
    remembered-quote layer (``REMEMBERED_QUOTE_MAX_AGE_S``). Before this
    round, the line named no book at all here, on the reasoning that "no
    chain reached this cycle" -- which conflated two different facts: this
    *cycle* fetched nothing, but the *quote* the exit was actually priced
    against is a real, identifiable print from two cycles ago. Naming
    nothing understated what an operator could actually be told. The memory
    has to be warmed by a prior cycle that DID see a book, on the same
    engine instance, or the position is simply unpriceable and no quote
    reaches the exit at all -- see
    ``test_a_position_with_no_quote_anywhere_names_no_book``.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = _stopped_out_portfolio(q.occ_symbol)
    warm_at = NOW - dt.timedelta(minutes=1)
    warm = ChainSnapshot(source="webull_chain", snapshot_ts=warm_at,
                         ingest_ts=warm_at, spot=353.0, quotes=[q])
    eng = make_engine(ladder, warm, dry_run=True, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [],
                      marks=lambda: {q.occ_symbol: 1.20})
    warmup = eng.tick(warm_at)
    assert warmup.exits == [], "the warm-up cycle must not itself stop"

    eng.fetch_chain = lambda now: None
    eng.marks = lambda: {q.occ_symbol: 0.61}
    result = eng.tick(NOW)

    assert result.exits, "the stop never fired off the remembered quote"
    line = result.exits[0]
    assert "stop" in line, line
    # Named, and named distinctly from a book this cycle actually read: never
    # "measured" or "assumed" (the two bases a fresh `ChainSnapshot` can
    # carry), always "remembered" -- so a reader can tell a live read from a
    # memory of one at a glance, never confusing the two formats.
    assert "webull_chain 60s remembered" in line, line
    assert "measured" not in line and "assumed" not in line, line


def test_a_position_with_no_quote_anywhere_names_no_book(ladder):
    """Never warmed, never quoted: nothing to attribute a book to at all.

    Distinct from the remembered-quote case above -- there the memory holds a
    real, identifiable print; here there has never been one, this engine's
    memory is empty for this contract, and the position simply has no quote
    to sell against. The line must not invent a book for either failure to
    be told apart from a genuine one.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = _stopped_out_portfolio(q.occ_symbol)
    eng = make_engine(ladder, None, dry_run=True, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [],
                      # With no quote at all, the stop trigger falls all the
                      # way back to the bare mark rather than a sellable price
                      # half a spread lower -- see `sellable_mark` -- so the
                      # mark needs enough room to clear -50% on its own.
                      marks=lambda: {q.occ_symbol: 0.40})
    eng.fetch_chain = lambda now: None
    result = eng.tick(NOW)

    assert result.exits, "the position was never even considered"
    line = result.exits[0]
    assert "no quote to sell against" in line, line
    assert "book" not in line, line


def test_a_position_missing_from_a_fresh_book_is_not_credited_to_it(ladder):
    """VAL-3 review round 2 (BLOCKING): the exact gap the finding named.

    A fresh chain DOES reach this cycle -- real-time, measured, seconds old
    -- but it does not carry this specific held contract, so the exit is
    still priced off this engine's own remembered quote from an older,
    differently-sourced cycle. Before this fix, ``book`` was computed once
    per ``_run_exits`` call from the cycle-level chain snapshot and handed to
    *every* position regardless of which layer actually priced it -- so this
    exit's line and its recorded order both claimed the fresh, current-cycle
    ``webull_chain`` book fired it, when what actually priced the stop was a
    300-second-old ``cboe_delayed`` print, defeating the exact
    operator-visibility guarantee survivor 2 was filed to provide.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = _stopped_out_portfolio(q.occ_symbol)
    # Cycle 1: a stale, assumed cboe_delayed book quotes and warms the memory.
    warm_at = NOW - dt.timedelta(seconds=300)
    warm = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=warm_at, ingest_ts=warm_at,
        spot=353.0, quotes=[q], publisher_stamped=False,
        assumed_delay_s=900.0)
    recorded = []
    eng = make_engine(ladder, warm, dry_run=False, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [],
                      marks=lambda: {q.occ_symbol: 1.20},
                      on_order=recorded.append)
    warmup = eng.tick(warm_at)
    assert warmup.exits == [], "the warm-up cycle must not itself stop"

    # Cycle 2: a fresh, real-time webull_chain book -- but it does not carry
    # this contract at all, only some other one.
    other = quote(occ_symbol="TSLA260918C00999000", strike=999.0,
                 bid=0.01, ask=0.02)
    fresh = ChainSnapshot(
        source="webull_chain", snapshot_ts=NOW - dt.timedelta(seconds=2),
        ingest_ts=NOW, spot=353.0, quotes=[other])
    eng.fetch_chain = lambda now: fresh
    eng.marks = lambda: {q.occ_symbol: 0.61}
    result = eng.tick(NOW)

    assert result.exits, "the stop never fired off the remembered quote"
    line = result.exits[0]
    assert "stop" in line, line
    assert "cboe_delayed 300s remembered" in line, line
    assert "webull_chain" not in line, (
        "the line must not credit this cycle's fresh, unrelated book with "
        f"pricing an exit it never quoted: {line}")

    exits = [o for o in recorded if (o.intent.meta or {}).get("exit")]
    assert exits, "the stop never reached `_record`"
    assert exits[0].intent.meta["book"] == "cboe_delayed 300s remembered", (
        exits[0].intent.meta)
    assert exits[0].intent.meta["book"] in result.exits[0]


def test_the_recorded_exit_order_carries_the_same_book_the_line_named(ladder):
    """The provenance survives past the log line, into what gets replayed.

    ``record_order`` writes ``intent.meta`` whole into
    ``order_events.payload_json``, so whatever the exit order's ``meta``
    carries here is what a restart's ledger replay would read back. A reader
    of the log and a reader of the ledger must not disagree about which book
    an exit fired on.
    """
    stale = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW, spot=353.0,
        quotes=[quote(bid=0.59, ask=0.63, last=0.61)],
        publisher_stamped=False, assumed_delay_s=900.0)
    recorded = []
    # dry_run=False so the order actually reaches `_record` (`on_order`).
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = _stopped_out_portfolio(q.occ_symbol)
    eng = make_engine(ladder, stale, dry_run=False, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [],
                      marks=lambda: {q.occ_symbol: 0.61},
                      on_order=recorded.append)
    result = eng.tick(NOW)

    assert result.exits and "stop" in result.exits[0], result.exits
    # `_run_exits` never appends to `result.orders` -- only the entry stage
    # does (`Engine._run_entries`, line ~1547) -- so the submitted exit order
    # is read the way `_record` actually hands it out: through `on_order`,
    # which is `record_order`'s own path to `order_events.payload_json`.
    exits = [o for o in recorded if (o.intent.meta or {}).get("exit")]
    assert exits, "the stop never reached `_record`"
    assert exits[0].intent.meta["book"] == "cboe_delayed 900s assumed", (
        exits[0].intent.meta)
    # And the same string the log line carried.
    assert exits[0].intent.meta["book"] in result.exits[0]
