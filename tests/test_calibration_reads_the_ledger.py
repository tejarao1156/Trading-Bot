"""The same inflated number gated a strategy path.

`calibrate` summed `outcome.realised_pnl - outcome.fees` per evidence path.
`realised_pnl` is read off `Position.realised`, which is one pool for the whole
CONTRACT, so several lots of one contract bought before any is sold each booked
the position's entire run.

Measured on the live store, read-only:

* `~/.trading-bot/calibration.json` (written 2026-09-18) --
  `mean_reversion {n: 4, wins: 3, net_after_costs: 710.17, verdict:
  insufficient, needs: 26}`
* the ledger's four matching FIFO round trips total **+$228.67**
* `opening_drive` read **-$56.32** against the ledger's **-$56.24**

3.1x, and in the loosening direction: `calibrate` requires `net > 0` before a
path may read `positive` and earn its confidence. Only `MIN_PATH_SAMPLE = 30`
against n=4 was holding it back.

With the ledger supplied, the same store now reports
`mean_reversion net_after_costs 228.67, net_source "ledger", ledgered 4`.
Without one it reports `None` -- never the inflated figure, and never zero.
"Nobody could establish what this path made" and "this path made nothing" are
opposite claims, and `earned_confidence` already refuses to act on `None`.

Every test here is named after the specific way that goes wrong.
"""
import datetime as dt
from pathlib import Path

import pytest

from tbot.learning.calibration import calibrate
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 9, 18, 20, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"
POOL = 240.75
"""The realised pool of the contract that was bought three times in a minute."""


def _lot(px, *, realised=POOL, fees=0.2494, path="mean_reversion",
         venue="webull"):
    did = f"entry|2026-09-18|{OCC}:buy:1|1|{px:.2f}#0"
    return Reflection(
        decision_id=did, resolved_at=NOW, direction="up",
        event_class="STRUCTURAL", sources=("chart",), venue=venue,
        outcome=Outcome(realised_pnl=realised, friction=6.0, fees=fees,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", carried_by=path)


def _three_lots():
    """The live shape: three lots, each carrying the contract's whole $240.75."""
    return [_lot(1.96), _lot(2.07), _lot(2.04)]


def _call(rows, ledger):
    return calibrate(rows, prior_band_floors={}, prior_source_weights={},
                     prior_class_direction={}, now=NOW, round_trip_net=ledger)


# --------------------------------------------------------------------------
def test_three_lots_of_one_contract_do_not_book_the_position_three_times_in_calibration():
    """$710.17 against a true $228.67, on the field that gates a path.

    FIFO pairs the three lots to three different exits: +$74.92, +$88.92 and
    +$76.92, which is $240.75 -- the pool, booked once.
    """
    rows = _three_lots()
    ledger = {r.decision_id: n for r, n in
              zip(rows, (74.92, 88.92, 76.92), strict=True)}
    cal = _call(rows, ledger)
    path = cal.path_performance["mean_reversion"]

    assert path["net_after_costs"] == pytest.approx(240.76)
    assert path["net_after_costs"] < 300.0, (
        "one contract's realised pool was booked more than once")
    assert path["net_source"] == "ledger"
    assert path["ledgered"] == 3


def test_a_path_with_no_ledger_reports_an_unknown_net_not_an_inflated_one():
    """Unknown is not zero, and it is certainly not 3.1x the truth.

    With no store to join against there is nothing that can say what a round
    trip made, so the net is `None`. `earned_confidence` already refuses to act
    on `None`, which makes the honest answer the conservative one too.
    """
    cal = _call(_three_lots(), None)
    path = cal.path_performance["mean_reversion"]
    assert path["net_after_costs"] is None
    assert path["net_source"] == "no_ledger"
    assert path["ledgered"] == 0


def test_a_partly_unledgered_path_reports_unknown_rather_than_a_partial_sum():
    """A partial sum is worse than unknown: it looks like the whole path.

    Three of the live log's sixteen resolved rows have no round trip in the
    current ledger -- they are real simulator trades from a store replaced on
    2026-09-14. Adding up whichever rows happen to join would publish a number
    describing a sample nobody chose.
    """
    rows = _three_lots()
    cal = _call(rows, {rows[0].decision_id: 74.92})
    path = cal.path_performance["mean_reversion"]
    assert path["net_after_costs"] is None
    assert path["net_source"] == "partly_unledgered"
    assert path["ledgered"] == 1


def test_an_unmeasured_cost_still_makes_the_net_unknown_with_a_ledger():
    """The ledger supplies the money; it does not vouch for the costs.

    A row whose friction was never measured has incomplete costs, and that is a
    statement about the trade rather than about the ledger. It must keep making
    the path's net unknown even when every round trip joins.
    """
    rows = _three_lots()
    rows[0] = Reflection(
        decision_id=rows[0].decision_id, resolved_at=NOW, direction="up",
        event_class="STRUCTURAL", sources=("chart",), venue="webull",
        outcome=Outcome(realised_pnl=POOL, friction=None, fees=0.2494,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", carried_by="mean_reversion")
    ledger = {r.decision_id: n for r, n in
              zip(rows, (74.92, 88.92, 76.92), strict=True)}
    path = _call(rows, ledger).path_performance["mean_reversion"]
    assert path["net_after_costs"] is None
    assert path["net_source"] == "costs_unmeasured"


def test_a_positive_verdict_is_never_reached_on_an_unknown_net():
    """`positive` unlocks a path's confidence, and it needs a measured net."""
    rows = [_lot(1.0 + i / 100, realised=40.0) for i in range(31)]
    for i, r in enumerate(rows):
        object.__setattr__(r, "decision_id", f"win-{i}")
        object.__setattr__(r.outcome, "benchmark_move", 0.01)
    assert _call(rows, None).path_performance["mean_reversion"]["verdict"] == (
        "unproven")
    ledger = {r.decision_id: 39.5 for r in rows}
    assert _call(rows, ledger).path_performance["mean_reversion"]["verdict"] == (
        "positive")


def test_the_simulator_tier_is_still_set_aside_when_the_ledger_is_supplied():
    """One tier, not two. A ledger does not make a simulated fill real."""
    rows = [*_three_lots(), _lot(9.99, venue="simulator")]
    ledger = {r.decision_id: 10.0 for r in rows}
    cal = _call(rows, ledger)
    path = cal.path_performance["mean_reversion"]
    assert path["n"] == 3, "a simulated venue entered the graded sample"
    assert path["set_aside_untiered"] == 1


def test_the_loop_reads_the_ledger_it_was_handed_and_never_opens_its_own(
        tmp_path):
    """`LearningLoop.conn` is injected, never discovered.

    A loop that reached for `load_config()["sqlite_path"]` on its own would read
    the developer's live store from inside a unit test, and would give nobody a
    way to point it at a different ledger. `None` is a supported state.
    """
    from tbot.broker.base import Fill, OrderStatus, PlacedOrder
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_order
    from tests.test_risk_rules import TRADING_TS, quote

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    for key, qty, px, mins in ((did, 1, 1.96, 0), ("out", -1, 2.75, 60)):
        record_order(conn, PlacedOrder(
            order_id=f"webull-{key}", idempotency_key=key,
            status=OrderStatus.FILLED,
            intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                               quantity=1, limit_price=px,
                               submitted_at=TRADING_TS, profit_target=1000.0),
            submitted_at=TRADING_TS,
            fills=[Fill(occ_symbol=OCC, quantity=qty, price=px, fees=0.05,
                        filled_at=NOW + dt.timedelta(minutes=mins),
                        venue="webull")],
            venue="webull"))

    loop = LearningLoop()
    loop.reflections.resolved.append(_lot(1.96))
    loop._entry[did] = {"at": NOW, "confidence": 0.55, "occ": OCC,
                        "quantity": 1}

    assert loop.round_trip_net(None) is None, "an absent ledger is not an empty one"

    blind = loop.recalibrate(NOW, band_floors={}, source_weights={},
                             class_direction={})
    assert blind.path_performance["mean_reversion"]["net_after_costs"] is None

    loop.conn = conn
    seeing = loop.recalibrate(NOW, band_floors={}, source_weights={},
                              class_direction={})
    path = seeing.path_performance["mean_reversion"]
    assert path["net_source"] == "ledger"
    # 2.75 - 1.96 = 0.79 a share, less $0.10 of fees.
    assert path["net_after_costs"] == pytest.approx(78.90, abs=0.01)


@pytest.mark.xfail(strict=True, reason=(
    "NOT WIRED. `Service._learn` calls `loop.recalibrate(...)` without a "
    "ledger and `build()` constructs `LearningLoop(path=...)` without "
    "`conn=conn`, so in production every path's net reads `None` -- correct "
    "and conservative, but unknown rather than measured. The one-line fix is "
    "`conn=conn` on the LearningLoop construction in src/tbot/app.py, beside "
    "the existing `dashboard.conn = conn`. src/tbot/app.py is owned by another "
    "group this round and was deliberately not touched. Delete this marker the "
    "moment the wiring lands."))
def test_the_calibrator_is_handed_the_trade_ledger_in_the_app():
    """A component that is built, tested and never called is not a feature."""
    src = Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
    body = src.read_text()
    assert "LearningLoop(" in body
    start = body.index("LearningLoop(")
    assert "conn=conn" in body[start:start + 200], (
        "the learning loop is built without the ledger, so `recalibrate` can "
        "never measure a path's net")
