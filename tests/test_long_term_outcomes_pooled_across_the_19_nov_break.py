"""GR-5 (21 Nov 2026), named after the mistake: ``long_term_prediction.risk_allowed`` changed meaning
at the restart of 19 Nov 2026, and nothing in code marks the break.

At the boot of 19 Nov 2026 at 06:18:23 ET (11:18:23 UTC) two things changed together:

* R7 (the day's friction budget) stopped refusing a real-tier ``long_term`` buy on paper
  (PAPER-LOSS-HALTS-OFF), so a row that R7 would have refused before is ``risk_allowed`` after; and
* ``long_term`` began to sell every lot the day it is bought (LONG-TERM-SAME-DAY).

CLAUDE.md says a later reader of ``long_term`` outcomes "must treat 19 Nov 2026 as a break". The one
mechanism the readers share for a break is the strategy's parameter version: every reader of the
table that counts trades does it through ``tier_promotion.strategy_outcomes_since_version``, which
cuts at the strategy's current version start. ``long_term`` has NO version row today, so
``current_parameter_version`` answers ``(1, None)`` -- "every graded row counts" -- and a count made
on 23 Nov pools both regimes: measured on the live ledger on 21 Nov, 60 allowed rows (18 independent
windows, 8 wins, +$984) of which 20 rows (11 windows) are before the break and 40 rows (7 windows)
after it.

This file does NOT write that version row. It is a ledger write on the live bot, made once, by the
operator's integrator, while flat, at the go-live restart (``HANDOFF.md`` of W2-LEARN has the
command). What it does is pin the two states of the one mechanism:

* ``test_a_long_term_version_with_no_row_pooled_both_regimes`` records TODAY's behaviour. When the
  go-live step has run on the live ledger this test still passes (it builds its own scratch ledger):
  it says what the live ledger would do WITHOUT the row, so a reader of this file knows the row is
  what the cut rests on.
* ``test_long_term_outcomes_pooled_across_the_19_nov_break`` proves the cut works for every counting
  reader: with one version row at the boot instant, the strategy's outcomes, its eligibility
  snapshot, its demotion verdict and the tuner's sample size see only the rows after it.

Not claimed: that the ledger is cut. Until the row is written the live readers pool.
The list of readers that must treat the date as a break is in
``tests/test_long_term_prediction_readers.py`` (``REVIEWED_READERS``).
"""
from __future__ import annotations

import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.compute.timeto import market_date
from tbot.learning import parameter_tuner, tier_promotion
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

LONG_TERM_BREAK_AT = dt.datetime(2026, 11, 19, 11, 18, 23, tzinfo=dt.UTC)
"""The boot line of the 19 Nov 2026 restart: 06:18:23 ET, 11:18:23 UTC (``logs/tbot.err.log``:
``paper_friction_budget OFF on paper`` and ``long_term: same-day sale ON``)."""

BREAK_REASON = ("19 Nov 2026: R7 off for real-tier long_term buys (PAPER-LOSS-HALTS-OFF); "
                "long_term sells the same day (LONG-TERM-SAME-DAY)")

# Three rows before the boot (18 Nov, 10:00, 11:30 and 13:00 ET) and two after (19 Nov, 10:00 and
# 11:30 ET), each an hour long and so each its own independent window.
BEFORE = [dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC) + dt.timedelta(minutes=90 * i)
          for i in range(3)]
AFTER = [dt.datetime(2026, 11, 19, 15, 0, tzinfo=dt.UTC) + dt.timedelta(minutes=90 * i)
         for i in range(2)]
NOW = dt.datetime(2026, 11, 23, 21, 30, tzinfo=dt.UTC)       # the first tuner pass after go-live


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _row(conn, *, at: dt.datetime, occ: str, pnl: float) -> None:
    """One resolved, risk-allowed ``long_term`` prediction row whose entry order filled."""
    end = at + dt.timedelta(hours=1)
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right="C", strike=420.0, expiry=dt.date(2026, 12, 4), dte=30, entry_price=9.05, bid=8.95,
        ask=9.05, mid=9.0, delta=0.4, gamma=0.01, theta=-0.2, vega=0.5, iv=0.55, spot=433.0,
        spot_source="test", signal="long_term", confidence=0.6, hold_hours=1.0,
        risk_allowed=True, refusing_rule=None, quantity=1, resolve_after=end, exit_at=end,
        exit_price=9.30, exit_source="snap", pnl_dollars=pnl, pnl_pct=pnl / 905.0,
        resolution="WIN" if pnl > 0 else "LOSS")
    record_entry_order(conn, occ=occ, at=at)        # LEARN-3: a filled entry order makes it a trade


def _ledger(conn) -> None:
    for i, at in enumerate(BEFORE):
        _row(conn, at=at, occ=f"TSLA261204C00{400 + i}000", pnl=100.0)
    for i, at in enumerate(AFTER):
        _row(conn, at=at, occ=f"TSLA261204C00{410 + i}000", pnl=-20.0)
    assert conn.execute("SELECT count(*) FROM long_term_prediction").fetchone()[0] == 5


def _all_readers(conn):
    """Every counting reader of the table, through the public function each one uses: the strategy's
    outcome rows, the eligibility snapshot, the demotion verdict (what the dashboard and the
    council show) and the tuner's own sample (the number in its "needs 20" reason)."""
    rows = tier_promotion.strategy_outcomes_since_version(conn, "long_term")
    snapshot = tier_promotion.compute_eligibility(conn, "long_term", now=NOW)
    _verdict, _reasons, verdict_n = parameter_tuner.demotion_verdict(conn, "long_term")
    key = tier_promotion.TUNABLE_KEYS["long_term"][0]
    outcome = parameter_tuner.propose_nudge(conn, "long_term", key, current_value=0.2)
    assert isinstance(outcome, parameter_tuner.Insufficient), outcome   # 5 rows is far below 20
    return rows, snapshot, verdict_n, outcome.independent_n


def test_a_long_term_version_with_no_row_pooled_both_regimes(conn):
    """TODAY's behaviour, written down: with no ``long_term`` version row the readers see every row,
    on both sides of the 19 Nov boot, as one series."""
    _ledger(conn)
    assert tier_promotion.current_parameter_version(conn, "long_term") == (1, None)
    rows, snapshot, verdict_n, tuner_n = _all_readers(conn)
    assert sorted(r.cycle_at for r in rows) == sorted(BEFORE + AFTER)
    assert any(r.cycle_at < LONG_TERM_BREAK_AT for r in rows)
    assert any(r.cycle_at >= LONG_TERM_BREAK_AT for r in rows)
    assert (snapshot.trades, snapshot.wins, snapshot.losses) == (5, 3, 2)
    assert snapshot.parameter_version == 1 and snapshot.window_started_at == min(BEFORE)
    assert verdict_n == 5 and tuner_n == 5


def test_long_term_outcomes_pooled_across_the_19_nov_break(conn):
    """One version row at the boot instant and every counting reader sees the rows after it only."""
    _ledger(conn)
    version = tier_promotion.bump_parameter_version(
        conn, "long_term", now=LONG_TERM_BREAK_AT, reason=BREAK_REASON)
    assert version == 2
    assert tier_promotion.current_parameter_version(conn, "long_term") == (2, LONG_TERM_BREAK_AT)
    stored = conn.execute("SELECT reason FROM strategy_parameter_version WHERE strategy = ? "
                          "AND version = 2", ("long_term",)).fetchone()
    assert stored is not None and stored[0] == BREAK_REASON

    rows, snapshot, verdict_n, tuner_n = _all_readers(conn)
    assert sorted(r.cycle_at for r in rows) == sorted(AFTER), "a row from before the boot was counted"
    assert all(r.cycle_at >= LONG_TERM_BREAK_AT for r in rows)
    assert (snapshot.trades, snapshot.wins, snapshot.losses) == (2, 0, 2)
    assert snapshot.parameter_version == 2 and snapshot.window_started_at == LONG_TERM_BREAK_AT
    assert verdict_n == 2 and tuner_n == 2


def test_the_other_strategies_were_not_cut_by_the_long_term_break(conn):
    """The cut is ``long_term``'s own version row: ``opening_drive`` still reads every row it has."""
    _ledger(conn)
    tier_promotion.bump_parameter_version(
        conn, "long_term", now=LONG_TERM_BREAK_AT, reason=BREAK_REASON)
    assert tier_promotion.current_parameter_version(conn, "opening_drive") == (1, None)
    assert tier_promotion.current_parameter_version(conn, "macd_rsi") == (1, None)


def test_a_second_break_bump_cut_the_series_at_a_later_instant(conn):
    """The risk of the go-live step, documented (GR-5 section 7): ``bump_parameter_version`` is
    idempotent in effect, not in call count. A second call makes version 3 and cuts at the later
    instant, so the rows between the two instants fall out of every reader. The step is run once,
    by hand, flat, and the row is read back."""
    _ledger(conn)
    tier_promotion.bump_parameter_version(
        conn, "long_term", now=LONG_TERM_BREAK_AT, reason=BREAK_REASON)
    later = AFTER[1]
    assert tier_promotion.bump_parameter_version(
        conn, "long_term", now=later, reason="a second call") == 3
    rows = tier_promotion.strategy_outcomes_since_version(conn, "long_term")
    assert [r.cycle_at for r in rows] == [later], "the first post-break row should have been cut"
