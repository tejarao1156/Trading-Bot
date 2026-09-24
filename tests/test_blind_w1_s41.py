"""The simulator's corrected view is guarded by a fill, not by a substring.

Blind run W1, survivor 41 (app-3-12). ``build`` hands ``SimulatedBroker`` a
``corrected_marks`` lambda that offers the *shifted* marks the engine decided
on, so the fill is priced at the worse of the recorded and corrected views. The
only test that reached that lambda was
``assert "corrected_marks=lambda:" in inspect.getsource(build)``. It could not
see the filter, the key or the attribute: the reviewer mutated the basis literal
from ``"shifted"`` to ``"NEVER"`` and all 130 tests in the four files around it
passed. With the lambda offering nothing, a simulator desk triggers an exit on
the corrected mark and books it at the fifteen-minute-old bid -- the one-sided
flattering error ``get_marks`` measures at $25.82 per contract at the median
and $99.59 at the p90.

These tests walk the real path instead. The writer is ``build``'s own
``get_marks`` (``app.engine.marks``), run once a cycle by ``Engine.tick`` and
fed by the real ``get_chain``; only the delta-shift arithmetic is replaced, by a
fixed answer, because it reads the wall clock and is unit-tested on its own in
``test_freshmark.py``. The reader is the broker ``build`` actually handed the
engine, asked through the fill it produces. Across a restart nothing is carried:
``latest`` is process-local, so a fresh process offers no correction until its
first marks cycle, which the last test pins. The venue asking is the simulator
only -- ``_desk_broker`` is the sole constructor that receives the lambda, and a
Webull desk never sees it.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.freshmark import Mark
from tbot.data.chain import ChainSnapshot
from tbot.data.chain_router import ChainSelection
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 14, 15, 0, tzinfo=dt.UTC)
SNAP_TS = NOW - dt.timedelta(minutes=15)

SHIFTED = "TSLA260918C00380000"
RECORDED = "TSLA260918C00385000"
# Both contracts print bid 2.15 / ask 2.25, mid 2.20, half-spread 0.05.
CORRECTED = 1.10           # the underlying fell; the shifted mid is far lower


def _book() -> ChainSnapshot:
    quotes = [quote(occ_symbol=SHIFTED, strike=380.0, bid=2.15, ask=2.25,
                    delta=0.40),
              quote(occ_symbol=RECORDED, strike=385.0, bid=2.15, ask=2.25,
                    delta=0.40)]
    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=SNAP_TS, ingest_ts=SNAP_TS,
        spot=372.81, quotes=quotes, publisher_stamped=False,
        assumed_delay_s=900.0, greeks_source="solved")


def _detail(*_, **__) -> dict[str, Mark]:
    """What ``shift_marks`` answers on a cycle where one held contract is in
    the band and corrected, and the other stays on the book's own mid."""
    return {
        SHIFTED: Mark(value=CORRECTED, basis="shifted", effective_age_s=5.0,
                      shift=CORRECTED - 2.20, recorded=2.20),
        RECORDED: Mark(value=2.20, basis="recorded", effective_age_s=900.0,
                       recorded=2.20),
    }


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    """A real ``build`` on a fresh store, holding both contracts.

    No broker is injected and the venue is disarmed (``conftest``), so the
    engine's broker is whatever ``_desk_broker`` chose -- the only constructor
    that receives the lambda under test.
    """
    import tbot.app
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        for occ in (SHIFTED, RECORDED):
            app.engine.portfolio.apply_fill(
                Fill(occ_symbol=occ, quantity=1, price=2.28, fees=0.04,
                     filled_at=NOW - dt.timedelta(hours=1),
                     spread_at_fill=0.10),
                fill_key=f"entry:{occ}")
        book = _book()
        app.dashboard.chain_router.fetch = lambda now: ChainSelection(
            snapshot=book, chosen="nasdaq_chain", quality=0.63)
        monkeypatch.setattr(tbot.app, "shift_marks", _detail)
        yield app, book
    finally:
        app.close()


def _sell(broker, q, *, limit: float, key: str):
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.SELL)], quantity=1, limit_price=limit,
        submitted_at=NOW, profit_target=100.0, quote_age_s=900.0,
        underlying_age_s=900.0)
    return broker.submit(intent, key)


def test_a_simulator_desk_filled_a_corrected_exit_at_the_stale_bid(desk):
    """The engine decided on 1.10; the fill must not be booked at 2.15.

    Before this test, any of three one-token regressions in ``build``'s lambda
    -- the ``"shifted"`` literal, the ``"marks_detail"`` key, or ``m.value`` --
    left the simulator pricing the sale off the recorded bid while the trigger
    used the correction, and nothing in the suite failed.
    """
    app, book = desk
    broker = app.engine.broker
    assert type(broker) is SimulatedBroker, (
        "a fresh, disarmed store must be handed the simulator; this test is "
        "about the lambda that simulator was given")

    assert app.engine.fetch_chain(NOW) is book
    marks = app.engine.marks()
    assert marks[SHIFTED] == pytest.approx(CORRECTED), (
        "the engine is handed the corrected mark -- the premise of the test")

    assert broker.corrected_marks() == {SHIFTED: pytest.approx(CORRECTED)}, (
        "the broker must be offered exactly the shifted mark the decision used")

    order = _sell(broker, book.quotes[0], limit=1.00, key="exit:shifted")
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price == pytest.approx(CORRECTED - 0.05), (
        "the sale was booked at the stale recorded bid (2.15) although the "
        "decision acted on a corrected mid of 1.10: the paper result is "
        "flattered by $110 a contract")


def test_a_recorded_mark_was_offered_to_the_simulator_as_a_correction(desk):
    """Requirement zero, the other direction: a contract the cycle did *not*
    correct fills exactly as it always did, at the recorded bid.

    Offering the recorded mark would be a no-op on price today, which is why
    the filter is easy to delete and why the view itself is asserted: the
    moment a recorded ``value`` and the book's mid diverge -- a back-filled
    mark from an older snapshot -- an unfiltered view would price a fill off a
    number that was never a correction.
    """
    app, book = desk
    broker = app.engine.broker
    app.engine.fetch_chain(NOW)
    app.engine.marks()

    assert RECORDED not in broker.corrected_marks()
    order = _sell(broker, book.quotes[1], limit=2.00, key="exit:recorded")
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price == pytest.approx(2.15)


def test_a_fresh_process_offered_a_correction_it_had_not_computed(desk):
    """Across a restart nothing is carried: until this process's first marks
    cycle the view is empty and every fill is on the recorded book."""
    app, book = desk
    broker = app.engine.broker
    assert broker.corrected_marks() == {}
    order = _sell(broker, book.quotes[0], limit=2.00, key="exit:cold")
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price == pytest.approx(2.15)
