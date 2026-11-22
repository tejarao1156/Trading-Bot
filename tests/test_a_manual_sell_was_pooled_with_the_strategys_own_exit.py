"""LEARN-4 (gap hunt, 20 Nov 2026), named after the mistake: the operator's manual Sells were
pooled with the strategy's own exits. 4 of the 16 usable ``long_term`` lots in
``path_performance`` ended by a Sell click (+$354.46 of the +$1,015.88), and nothing in
``lessons.json`` or ``calibration.json`` said so: the strategy's record was no longer the
strategy's.

Each ``path_performance`` row now says how many of its graded lots were closed by a manual Sell
(``manual``), what those made (``manual_net``, from the ledger) and how many have no known exit
cause (``exit_unknown``), read from the exit order's own ``meta.reason`` in the fill ledger. Record
only: ``n``, ``wins``, ``lots`` and the verdict are exactly what they were; ``manual`` is a lower
bound while ``exit_unknown`` is above zero. Unknown is not zero: with no ledger all three are None.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.calibration import MANUAL_EXIT_REASON, MANUAL_KEYS, calibrate, grade_paths
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.risk.exits import ExitReason

NOW = dt.datetime(2026, 11, 20, 20, 0, tzinfo=dt.UTC)


def _lot(n, *, path="long_term", venue="webull", impaired=False):
    return Reflection(
        decision_id=f"entry|2026-11-{10 + n:02d}|TSLA261218P00305000:buy:1|1|{n}.00#0",
        resolved_at=NOW - dt.timedelta(days=n), direction="down", event_class="STRUCTURAL",
        sources=("long_term",), venue=venue,
        outcome=Outcome(realised_pnl=10.0, friction=6.0, fees=0.5, holding_s=3600.0,
                        benchmark_move=0.01),
        lesson="", impaired=impaired, carried_by=path)


def _call(rows, ledger, reasons):
    return calibrate(rows, prior_band_floors={}, prior_source_weights={}, prior_class_direction={},
                     now=NOW, round_trip_net=ledger, exit_reason_of=reasons)


def _book():
    rows = [_lot(i) for i in range(5)]
    ledger = {r.decision_id: net for r, net in zip(rows, (50.0, -30.0, 120.0, 80.0, 10.0),
                                                   strict=True)}
    reasons = {rows[0].decision_id: "long_term_target",
               rows[1].decision_id: "long_term_stop",
               rows[2].decision_id: MANUAL_EXIT_REASON,
               rows[3].decision_id: MANUAL_EXIT_REASON,
               rows[4].decision_id: "long_term_session_end"}
    return rows, ledger, reasons


def test_the_manual_exit_word_is_the_exit_ladders_own():
    assert ExitReason.OPERATOR_MANUAL.value == MANUAL_EXIT_REASON


def test_a_manual_sell_was_pooled_with_the_strategys_own_exit():
    rows, ledger, reasons = _book()
    row = _call(rows, ledger, reasons).path_performance["long_term"]
    assert row["manual"] == 2, "the two lots a Sell click closed"
    assert row["manual_net"] == pytest.approx(200.0)
    assert row["exit_unknown"] == 0
    assert row["lots"] == 5


def test_the_manual_count_changed_what_the_learner_graded():
    """Record only: the graded sample and the verdict are what they were without the stamp."""
    rows, ledger, reasons = _book()
    with_cause = _call(rows, ledger, reasons).path_performance["long_term"]
    without = _call(rows, ledger, None).path_performance["long_term"]
    for key in ("n", "wins", "lots", "net_after_costs", "net_source", "verdict", "needs"):
        assert with_cause[key] == without[key], key


def test_no_ledger_means_the_exit_cause_is_unknown_not_none_manual():
    rows, ledger, _ = _book()
    row = _call(rows, ledger, None).path_performance["long_term"]
    assert [row[k] for k in MANUAL_KEYS] == [None, None, None]


def test_a_lot_with_no_known_exit_cause_is_counted_apart_not_as_manual_or_as_own():
    rows, ledger, reasons = _book()
    del reasons[rows[2].decision_id]                 # one manual lot has no readable cause
    row = _call(rows, ledger, reasons).path_performance["long_term"]
    assert row["manual"] == 1, "a lower bound while exit_unknown is above zero"
    assert row["exit_unknown"] == 1
    assert row["manual_net"] == pytest.approx(80.0)


def test_a_manual_lot_with_no_round_trip_net_makes_the_manual_net_unknown():
    rows, ledger, reasons = _book()
    del ledger[rows[3].decision_id]
    row = _call(rows, ledger, reasons).path_performance["long_term"]
    assert row["manual"] == 2
    assert row["manual_net"] is None, "a partial sum looks like a measurement of the whole"


def test_no_manual_lot_is_a_known_zero_net():
    rows, ledger, reasons = _book()
    reasons = {d: "long_term_target" for d in reasons}
    row = _call(rows, ledger, reasons).path_performance["long_term"]
    assert (row["manual"], row["manual_net"], row["exit_unknown"]) == (0, 0.0, 0)


def test_an_impaired_lot_is_not_counted_as_graded_manual():
    """The count is over the lots the row grades; a dropped (impaired) lesson is not one."""
    rows, ledger, reasons = _book()
    rows[2] = _lot(2, impaired=True)                 # same decision id as the manual lot above
    row = _call(rows, ledger, reasons).path_performance["long_term"]
    assert row["manual"] == 1


def test_grade_paths_takes_the_same_argument_as_calibrate():
    rows, ledger, reasons = _book()
    entry = grade_paths(rows, round_trip_net=ledger, exit_reason_of=reasons)["long_term"]
    assert entry["manual"] == 2


# ----------------------------------------- the reasons, read from the real ledger join
def _write(conn, *, key, occ, qty, price, at, meta=None, venue="webull", sell=False):
    from tbot.broker.base import Fill, OrderStatus, PlacedOrder
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.storage.trades import record_order
    from tests.test_readiness_reads_the_ledger import FEES, TRADING_TS, quote

    record_order(conn, PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key, status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.SELL if sell else Side.BUY)],
                           quantity=abs(qty), limit_price=price, submitted_at=TRADING_TS,
                           profit_target=1000.0, meta=meta),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=FEES, filled_at=at,
                    venue=venue)],
        venue=venue))


def test_the_exit_reason_comes_from_the_exit_orders_own_meta(tmp_path):
    from tbot.storage.db import connect, migrate
    from tests.test_readiness_reads_the_ledger import OCC

    base = dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    did_manual = f"entry|2026-11-20|{OCC}:buy:1|1|1.00#0"
    did_rule = f"entry|2026-11-20|{OCC}:buy:1|2|1.10#0"
    _write(conn, key=did_manual, occ=OCC, qty=1, price=1.0, at=base)
    _write(conn, key="exit|manual", occ=OCC, qty=-1, price=1.5, at=base + dt.timedelta(hours=1),
           meta={"exit": True, "reason": MANUAL_EXIT_REASON, "detail": "the operator asked"},
           sell=True)
    _write(conn, key=did_rule, occ=OCC, qty=1, price=1.1, at=base + dt.timedelta(hours=2))
    _write(conn, key="exit|rule", occ=OCC, qty=-1, price=1.6, at=base + dt.timedelta(hours=3),
           meta={"exit": True, "reason": "long_term_target", "detail": "+15%"}, sell=True)
    reasons = LearningLoop.exit_reasons(conn)
    assert reasons == {did_manual: MANUAL_EXIT_REASON, did_rule: "long_term_target"}, reasons
    conn.close()


def test_an_unreadable_ledger_gives_no_reasons_not_an_empty_map():
    assert LearningLoop.exit_reasons(None) is None


# ----------------------------- the two production wires (G4 verifier note 4, 21 Nov 2026)
# `LearningLoop.recalibrate` and `LearningLoop.restate_path_performance` each pass
# `exit_reason_of=self.exit_reasons(ledger)` to the grader. Deleting either left every test above
# green (the verifier removed each in a copy: 11 and 20 tests passed), and the live row then reads
# `manual` None: the "built, tested, never called" shape. These two run the real methods on a real
# ledger holding a manual Sell and a rule's own exit, and read the row the page reads.
def _loop_with_a_manual_sell(tmp_path):
    from tbot.storage.db import connect, migrate
    from tests.test_readiness_reads_the_ledger import OCC

    base = dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    did_manual = f"entry|2026-11-20|{OCC}:buy:1|1|1.00#0"
    did_rule = f"entry|2026-11-20|{OCC}:buy:1|2|1.10#0"
    _write(conn, key=did_manual, occ=OCC, qty=1, price=1.0, at=base)
    _write(conn, key="exit|manual", occ=OCC, qty=-1, price=1.5, at=base + dt.timedelta(minutes=30),
           meta={"exit": True, "reason": MANUAL_EXIT_REASON, "detail": "the operator asked"},
           sell=True)
    _write(conn, key=did_rule, occ=OCC, qty=1, price=1.1, at=base + dt.timedelta(hours=2))
    _write(conn, key="exit|rule", occ=OCC, qty=-1, price=1.6, at=base + dt.timedelta(hours=3),
           meta={"exit": True, "reason": "long_term_target", "detail": "+15%"}, sell=True)
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=conn)
    for n, did in enumerate((did_manual, did_rule)):
        at = base + dt.timedelta(hours=2 * n + 1)
        loop.reflections.resolved.append(Reflection(
            decision_id=did, resolved_at=at, direction="up", event_class="STRUCTURAL",
            sources=("long_term",), venue="webull",
            outcome=Outcome(realised_pnl=50.0, friction=6.0, fees=0.1, holding_s=3600.0,
                            benchmark_move=0.01),
            lesson="", carried_by="long_term"))
    return loop, conn, (did_manual, did_rule)


def test_recalibrate_did_not_pass_the_exit_reasons(tmp_path):
    loop, conn, _ = _loop_with_a_manual_sell(tmp_path)
    cal = loop.recalibrate(NOW, band_floors={}, source_weights={}, class_direction={}, conn=conn)
    assert cal is not None
    row = cal.path_performance["long_term"]
    assert row["lots"] == 2, "fixture: both lots must reach the graded tier"
    assert row["manual"] == 1, "recalibrate did not hand the exit reasons to the grader"
    assert row["exit_unknown"] == 0
    assert row["manual_net"] is not None and row["manual_net"] > 0
    conn.close()


def test_restate_path_performance_did_not_pass_the_exit_reasons(tmp_path):
    """The record AT REST: a stored row with no exit-cause counters (written before LEARN-4) is
    brought up to date at boot from the same ledger, by the same reasons."""
    loop, conn, _ = _loop_with_a_manual_sell(tmp_path)
    stored = calibrate(loop.reflections.resolved, prior_band_floors={}, prior_source_weights={},
                       prior_class_direction={}, now=NOW,
                       round_trip_net=loop.round_trip_net(conn),
                       venue_of=loop.recorded_venues(conn),
                       ledger_tier_of=loop.ledger_tiers(conn))
    assert [stored.path_performance["long_term"][k] for k in MANUAL_KEYS] == [None, None, None], (
        "fixture: the stored row must carry no exit cause")
    loop.calibration = stored
    report = loop.restate_path_performance(conn)
    assert report["ran"] is True, report
    row = loop.calibration.path_performance["long_term"]
    assert row["manual"] == 1, "restate_path_performance did not hand the exit reasons to the grader"
    assert row["exit_unknown"] == 0
    conn.close()


def test_an_unknown_exit_reason_was_kept_as_a_reason(tmp_path):
    """G4 verifier note 5 (a): a sell whose order carries no reason joins as ``unknown``. It is
    left OUT of the map (unknown is not a reason), so ``exit_unknown`` counts it. With ``unknown``
    kept as a word the lot would read as a known, non-manual exit and ``exit_unknown`` would fall."""
    from tbot.storage.db import connect, migrate
    from tests.test_readiness_reads_the_ledger import OCC

    base = dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    did = f"entry|2026-11-20|{OCC}:buy:1|1|1.00#0"
    _write(conn, key=did, occ=OCC, qty=1, price=1.0, at=base)
    _write(conn, key="exit|bare", occ=OCC, qty=-1, price=1.5, at=base + dt.timedelta(hours=1),
           meta=None, sell=True)                 # an exit order that says nothing about why
    reasons = LearningLoop.exit_reasons(conn)
    assert reasons == {}, f"an exit with no reason was filed under a reason word: {reasons}"
    lesson = Reflection(
        decision_id=did, resolved_at=base + dt.timedelta(hours=2), direction="up",
        event_class="STRUCTURAL", sources=("long_term",), venue="webull",
        outcome=Outcome(realised_pnl=50.0, friction=6.0, fees=0.1, holding_s=3600.0,
                        benchmark_move=0.01),
        lesson="", carried_by="long_term")
    row = calibrate([lesson], prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=NOW,
                    round_trip_net=LearningLoop.round_trip_net(conn),
                    exit_reason_of=reasons).path_performance["long_term"]
    assert (row["manual"], row["exit_unknown"]) == (0, 1)
    conn.close()
