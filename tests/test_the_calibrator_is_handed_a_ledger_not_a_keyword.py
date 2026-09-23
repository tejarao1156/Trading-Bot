"""The guard on the calibrator's ledger checked a keyword, not a ledger.

`test_the_calibrator_is_handed_the_trade_ledger_at_both_sites` walks the AST of
`app.py` and asserts that every `LearningLoop(...)` and every `.recalibrate(...)`
call carries a keyword NAMED `conn`. It never looks at what is passed. MEASURED
by the 2026-09-22 blind audit, twice, independently: change `build()`'s
`conn=conn` and `_learn`'s `conn=self.conn` both to `conn=None`, and the full
suite stays green -- 3,890 passed. With both sites nulled, `round_trip_net`,
`recorded_venues` and `ledger_tiers` all receive `None`, every path reports
`net_source: "no_ledger"`, and no lesson can be tiered from the ledger. That is
the "built, tested and never called" shape CLAUDE.md names, guarded by a test
that would not have noticed.

So these tests build the application the way `main` does, put a real closed
round trip in its ledger, and ask the calibrator what it measured. The answer
is a VALUE -- `net_source == "ledger"` and the dollars the ledger holds -- and a
`conn=None` at either site changes it.

Two sites, two tests, because each site answers a different question and one
can be wired while the other is not:

* `build()` decides what the loop can read after a RESTART. The first test
  calls `recalibrate` with no `conn`, so only the loop's own field can supply
  the ledger.
* `Application._learn` decides what the calibrator reads on the cycle that
  resolves a lesson. The second test hands `_learn` a loop built with
  `conn=None`, so the `self.conn` fallback cannot rescue a nulled call site,
  and drives a real settle to a real lesson.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.app import build
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.engine import CycleResult
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 18, 20, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"
DID = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
PATH = "mean_reversion"
LEDGER_NET = 78.90
"""2.75 - 1.96 = 0.79 a share, 100 shares, less $0.10 of fees."""


def _seed_a_closed_round_trip(sqlite_path) -> None:
    """One decision, bought at 1.96 and sold at 2.75, at a real venue.

    Written BEFORE `build()`, so the boot replay (`rebuild_portfolio`) reads it
    exactly as it reads the production ledger -- a flat position, nothing
    stranded.
    """
    conn = connect(sqlite_path)
    migrate(conn)
    for key, qty, px, mins in ((DID, 1, 1.96, 0), ("out", -1, 2.75, 60)):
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
    conn.close()


@pytest.fixture
def app(tmp_path):
    sqlite_path = tmp_path / "tbot.sqlite3"
    _seed_a_closed_round_trip(sqlite_path)
    application = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                         "TBOT_SQLITE_PATH": str(sqlite_path)})
    try:
        yield application
    finally:
        application.close()


def _priced_lesson() -> Reflection:
    """A resolved lesson for the seeded decision, with both costs measured."""
    return Reflection(
        decision_id=DID, resolved_at=NOW, direction="up",
        event_class="STRUCTURAL", sources=("chart",), venue="webull",
        outcome=Outcome(realised_pnl=79.0, friction=2.0, fees=0.10,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", carried_by=PATH)


def test_build_hands_the_learning_loop_a_ledger_not_a_keyword_set_to_none(app):
    """After a restart the loop must be able to read the money from the ledger.

    `recalibrate` is called with NO `conn`, which is how every caller other
    than `_learn` reaches it -- so the only ledger it can read is the one
    `build()` put on the loop. With `conn=None` at `build()` this reads
    `no_ledger` and a net of `None`.
    """
    loop = app.learning
    assert loop is not None, "build() no longer constructs a LearningLoop"
    loop.reflections.resolved.append(_priced_lesson())
    loop._entry[DID] = {"at": NOW, "confidence": 0.55, "occ": OCC,
                        "quantity": 1}

    cal = loop.recalibrate(NOW, band_floors={}, source_weights={},
                           class_direction={})

    path = cal.path_performance[PATH]
    assert path["net_source"] == "ledger", (
        "build() handed the learning loop no ledger: every path reports "
        f"{path['net_source']!r} and no lesson can be tiered from the fills "
        "the bot actually made")
    assert path["net_after_costs"] == pytest.approx(LEDGER_NET, abs=0.01)
    assert path["ledgered"] == 1


def test_learn_hands_recalibrate_a_ledger_not_a_keyword_set_to_none(
        app, tmp_path):
    """The cycle that resolves a lesson must grade it against the ledger.

    The loop here is built with `conn=None` on purpose. `recalibrate` falls
    back to `self.conn`, so on a loop that `build()` wired a nulled call site
    in `_learn` is invisible -- which is exactly why the call site is passed
    explicitly and why it is tested on a loop that cannot rescue it.

    Driven through `_learn` for real: the decision is recorded, the clock runs
    past the holding window, `settle` resolves it off the engine's marks and
    the portfolio the boot replay rebuilt, and `_learn` recalibrates.
    """
    loop = LearningLoop(path=tmp_path / "lessons-unwired.json", conn=None)
    app.learning = loop
    app.engine.marks = lambda: {OCC: 2.75}

    loop.record(decision_id=DID, now=NOW, occ_symbol=OCC, direction="up",
                confidence=0.55, event_class="STRUCTURAL", sources=("chart",),
                level="L4", entry_price=1.96, spot=390.0, quantity=1,
                entry_friction=2.0, portfolio=app.engine.portfolio,
                carried_by=PATH, venue="webull")
    later = NOW + dt.timedelta(minutes=loop.horizon_min + 1)

    app._learn(later, CycleResult(at=later, level=Level.L4_FULL,
                                  market_open=True))

    assert loop.reflections.resolved, (
        "the lesson never resolved, so this test proved nothing about the "
        "call site")
    cal = loop.calibration
    assert cal is not None, "_learn resolved a lesson and did not recalibrate"
    path = cal.path_performance[PATH]
    assert path["net_source"] == "ledger", (
        "_learn called recalibrate without the trade ledger: the lesson it "
        f"just resolved was graded {path['net_source']!r}")
    assert path["net_after_costs"] == pytest.approx(LEDGER_NET, abs=0.01)
