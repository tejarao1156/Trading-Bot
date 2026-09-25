"""Regression tests for DEF-3 (survivors[22] of BLIND-RUN-DEFERRED.json).

test-integrity#8 -- "The restart half of trades_today (the book's count of
positions opened today) is untested."

``Engine.trades_today`` (src/tbot/engine.py) has to survive a restart: it is
the input to R16 (``max_trades_per_day``), and launchd restarts the armed
process on every deploy and every crash. The function already takes the max
of two counts -- the book's positions opened today (survives a restart,
because the book is replayed from the ledger) and this process's own entry
counter (survives nothing, since it starts empty in a fresh process) -- but
nothing in the suite exercised a *fresh* Engine over a *pre-populated* book,
so the mutant that deletes the book half (``eng_trades_today``: return only
``self._entries_by_day.get(day, 0)``) survived the full suite with 0
failures. A fresh process's ``_entries_by_day`` is empty by construction, so
that mutant reports 0 trades today no matter how many positions the replayed
ledger shows opened today, and a restarted process is handed back the whole
daily trade-count allowance regardless of what the account already did.

Upstream / downstream, as CLAUDE.md requires for anything touching this path:
  * writer: ``Portfolio.apply_fill``, run once at boot when the ledger is
    replayed (``rebuild_portfolio`` / ``_read_ledger_at_boot`` in app.py), and
    on every fill after that.
  * reader: ``Engine.trades_today``, called from ``Engine._account_state``
    every cycle and fed to ``AccountState.trades_today``, which R16
    (``src/tbot/risk/rules.py``) compares against ``max_trades_per_day``.
  * across a restart: the book survives (it is replayed from the ledger);
    ``Engine._entries_by_day`` does not (it is process memory, starts empty).
    ``trades_today`` has to keep counting even though the second input reset.
  * per-venue: not applicable -- one book, one trade count, independent of
    which venue a leg filled at.

This test file adds no production code; it only closes the coverage gap the
finding named. No fix to src/tbot/engine.py is required because the finding
itself says "current code is correct" -- the mutation-proof below is run
against a deliberately reinstated defect to confirm the test actually catches
it, then the defect is reverted, leaving the test as a standing guard.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tests.test_engine import OPEN, make_engine

# `registry`/`ladder` are duplicated from tests/test_engine.py rather than
# imported: this file owns only itself and any new test files, and an
# imported pytest fixture whose name is also a test's parameter name (the
# usual way to reuse a fixture across modules) reads to ruff as an unused
# import shadowed by that parameter (F811), which it is not -- pytest injects
# it by name. Duplicating the two small fixtures sidesteps that false
# positive without touching a file this group does not own.


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for n in r.sources:
        r.get(n).record_success(OPEN.astimezone(dt.UTC),
                                content_ts=OPEN.astimezone(dt.UTC))
    return r


@pytest.fixture()
def ladder(registry):
    lad = CapabilityLadder(registry)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


def test_trades_today_survives_a_restart_by_counting_the_replayed_book(
        ladder, snapshot):
    """A fresh process must count positions the ledger replay opened today.

    Simulates exactly what happens at boot after launchd restarts the armed
    process: a brand-new ``Engine`` (``_entries_by_day`` starts empty, as it
    does for every fresh process) is handed a ``Portfolio`` whose two
    positions were opened today by fills from *before* this process existed
    -- precisely what ``rebuild_portfolio`` produces by replaying the ledger
    at boot. Nothing this process has "entered" itself, so the process count
    alone is 0; the book count is 2. ``trades_today`` has to return the
    larger one, exactly as its own docstring says, or R16 hands the
    restarted process the operator's entire daily trade allowance back.
    """
    replayed = Portfolio(starting_cash=5000.0)
    replayed.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=4.40,
             fees=0.05, filled_at=OPEN - dt.timedelta(hours=1)),
        fill_key="restart-fill-1")
    replayed.apply_fill(
        Fill(occ_symbol="TSLA260918C00390000", quantity=1, price=3.20,
             fees=0.05, filled_at=OPEN - dt.timedelta(minutes=30)),
        fill_key="restart-fill-2")

    eng = make_engine(ladder, snapshot, portfolio=replayed)

    # This is the restart condition itself: a fresh process's entry counter
    # has seen nothing, no matter how much the replayed book shows.
    assert eng._entries_by_day == {}
    assert len(replayed.positions) == 2, (
        "the replayed book must actually hold two positions opened today, "
        "or this test proves nothing about the restart path")

    assert eng.trades_today(OPEN) >= 2, (
        "a fresh process undercounted today's trades against the replayed "
        "book -- R16 would hand a restarted process back the whole daily "
        "trade allowance"
    )
