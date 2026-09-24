"""A second proposer overwrote the first shadow prediction.

``shadow_prediction`` is keyed on ``(cycle_at, occ_symbol)`` and the write was
``ON CONFLICT ... DO UPDATE`` of every descriptive column, ``signal``,
``rank``, ``risk_allowed`` and ``refusing_rule`` included. ``app.py`` hands the
engine the opening drive's intents and the signal desk's in ONE list, and
``Engine.tick`` appends each priced one to ``priced_candidates`` -- so two
strategies proposing the same contract in one cycle wrote one row twice. The
second silently re-attributed the first strategy's prediction to itself
(an allowed opening-drive candidate became a refused signal-desk one) and
``record_forward_cycle`` still counted 2 written.

The upsert exists for a RETRY of the same cycle -- the same candidate written
again -- and that is still an update. A write from a different strategy is not
a retry, it is a second claim on the key: refused, logged, ``False``, so the
first (higher-ranked) prediction keeps its attribution and the count is of
rows actually written. The schema's natural key is not widened here: that is a
table rebuild on the live store for a collision measured 0 times (0 cycles on
the live store, read-only 2026-09-23, carry two signals).
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.config import load_config
from tbot.engine import CycleResult
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision, Verdict
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tests.test_risk_rules import quote

OCC = "TSLA260918C00380000"
CYCLE = dt.datetime(2026, 9, 18, 10, 0, tzinfo=ET)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _write(conn, *, signal: str, allowed: bool, entry: float = 1.20,
           rank: int = 1) -> bool:
    return shadow_db.record_shadow_candidate(
        conn, cycle_at=CYCLE, market_date=CYCLE.date(), rank=rank,
        occ_symbol=OCC, root="TSLA", right="C", strike=380.0,
        expiry=dt.date(2026, 9, 18), dte=0, entry_price=entry, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=2.0, risk_allowed=allowed,
        refusing_rule=None if allowed else "R6", quantity=1,
        resolve_after=CYCLE + dt.timedelta(hours=2))


def _rows(conn):
    return conn.execute(
        "SELECT signal, risk_allowed, refusing_rule, rank, entry_price "
        "FROM shadow_prediction").fetchall()


def _intent(strategy: str) -> OrderIntent:
    return OrderIntent(
        legs=[Leg(quote=quote(occ_symbol=OCC), side=Side.BUY)], quantity=1,
        limit_price=1.42, submitted_at=CYCLE, profit_target=10.0,
        quote_age_s=5.0, underlying_age_s=5.0, meta={"strategy": strategy})


# ------------------------------------------------------------- the defect
def test_a_different_strategy_on_the_same_contract_does_not_overwrite(conn):
    """The audit's probe: opening_drive allowed, then signal_desk:vwap refused."""
    assert _write(conn, signal="opening_drive", allowed=True) is True
    assert _write(conn, signal="signal_desk:vwap", allowed=False,
                  rank=2) is False
    assert [tuple(r) for r in _rows(conn)] == [
        ("opening_drive", 1, None, 1, 1.20)], (
        "the second proposer re-attributed the first one's prediction")


def test_the_cycle_counts_one_row_when_two_proposers_share_a_contract(conn):
    result = CycleResult(at=CYCLE, level=Level.L4_FULL, market_open=True)
    result.priced_candidates = [
        (_intent("opening_drive"),
         RiskDecision(allowed=True, verdicts=[Verdict.ok("R1")])),
        (_intent("signal_desk:vwap"),
         RiskDecision(allowed=False, verdicts=[Verdict.fail("R6", "x")])),
    ]
    written = shadow_loop.record_forward_cycle(
        conn, result, config=load_config(env={}), spot=400.0,
        spot_source="cboe_delayed")
    assert written == 1, "counted a write that only replaced a row"
    assert [(r["signal"], r["risk_allowed"]) for r in _rows(conn)] == [
        ("opening_drive", 1)]


# ------------------------------------ requirement zero: a retry still updates
def test_a_retry_of_the_same_candidate_still_updates_the_row(conn):
    assert _write(conn, signal="opening_drive", allowed=True) is True
    assert _write(conn, signal="opening_drive", allowed=True,
                  entry=1.25) is True
    assert [tuple(r) for r in _rows(conn)] == [
        ("opening_drive", 1, None, 1, 1.25)]


def test_a_retry_never_disturbs_a_resolution_already_written(conn):
    assert _write(conn, signal="opening_drive", allowed=True)
    (pid,) = conn.execute("SELECT id FROM shadow_prediction").fetchone()
    assert shadow_db.resolve_prediction(
        conn, pid, exit_at=CYCLE + dt.timedelta(hours=2), exit_price=1.5,
        exit_source="k", pnl_dollars=30.0, pnl_pct=0.25, resolution="WIN")
    assert _write(conn, signal="opening_drive", allowed=True)
    assert tuple(conn.execute("SELECT resolved, resolution FROM "
                              "shadow_prediction").fetchone()) == (1, "WIN")


def test_different_contracts_from_two_strategies_are_both_recorded(conn):
    result = CycleResult(at=CYCLE, level=Level.L4_FULL, market_open=True)
    other = OrderIntent(
        legs=[Leg(quote=quote(occ_symbol="TSLA260918C00390000", strike=390.0),
                  side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=CYCLE, profit_target=10.0, quote_age_s=5.0,
        underlying_age_s=5.0, meta={"strategy": "signal_desk:vwap"})
    ok = RiskDecision(allowed=True, verdicts=[Verdict.ok("R1")])
    result.priced_candidates = [(_intent("opening_drive"), ok), (other, ok)]
    assert shadow_loop.record_forward_cycle(
        conn, result, config=load_config(env={}), spot=400.0,
        spot_source="cboe_delayed") == 2
