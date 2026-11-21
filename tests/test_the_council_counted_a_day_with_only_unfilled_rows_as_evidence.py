"""L-5 (b) = G4 review L6 and GR-5 row 6 (21 Nov 2026), named after the mistake: the council's
"trading days spanned" counted a day on which ``long_term`` had a resolved, risk-allowed what-if row
and no filled entry order, and counted days from before the 19 Nov 2026 break beside days after it.

The parameter council's prompt says how much evidence stands behind a proposal: ``independent_n``
(the tuner's own count, from filled entries only since LEARN-3) and ``trading_days_spanned`` (this
reader's own). They answered two different questions: on the live ledger of 20 Nov the tuner counted
29 filled rows and 31 left out, while the council's day count read every resolved risk-allowed row. A
prompt that says "17 independent trades over 11 trading days" when 4 of those days had only cancelled
orders overstates the span, and one that spans the 19 Nov regime change reads two regimes as one.

``tbot.llm`` may not import ``tbot.storage`` or ``tbot.learning``, so this reader makes the same two
cuts with its own read-only SQL, in the same way the tuner makes them:

* a ``long_term`` row counts only when a filled entry order of that strategy exists for the same
  contract within :data:`ENTRY_MATCH_TOLERANCE_S` of the row's ``cycle_at`` (LEARN-3);
* and only from the strategy's current ``strategy_parameter_version`` start, when it has one (the
  same cut ``strategy_outcomes_since_version`` makes: the go-live step writes the row at the 19 Nov
  boot).

Unknown is not zero: rows exist but the order ledger cannot be read -> ``None`` ("not available for
this review"), never a count. No rows at all is a measured ``0``. Every other strategy is read as
before. Advisory input only: the council never gates a trade (CLAUDE.md section 3).
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest
from _entry_order_support import record_entry_order

from tbot.compute.timeto import market_date
from tbot.learning import tier_promotion
from tbot.llm import param_council_inputs
from tbot.llm.param_council_inputs import ProposalDoor, Unreadable
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

BREAK_AT = dt.datetime(2026, 11, 19, 11, 18, 23, tzinfo=dt.UTC)
PROPOSED_AT = dt.datetime(2026, 11, 23, 21, 30, tzinfo=dt.UTC)
DAY1 = dt.datetime(2026, 11, 17, 15, 0, tzinfo=dt.UTC)      # before the break
DAY2 = dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC)      # before the break
DAY3 = dt.datetime(2026, 11, 19, 15, 0, tzinfo=dt.UTC)      # after it
DAY4 = dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC)      # after it


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def _row(conn, *, at: dt.datetime, filled: bool | None, occ: str = "TSLA261204C00420000",
         allowed: bool = True) -> None:
    """A resolved ``long_term`` what-if row; its entry order filled, was cancelled (``filled``
    False) or was never sent (``filled`` None)."""
    end = at + dt.timedelta(hours=1)
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right="C", strike=420.0, expiry=dt.date(2026, 12, 4), dte=30, entry_price=9.05, bid=8.95,
        ask=9.05, mid=9.0, delta=0.4, gamma=0.01, theta=-0.2, vega=0.5, iv=0.55, spot=433.0,
        spot_source="test", signal="long_term", confidence=0.6, hold_hours=1.0,
        risk_allowed=allowed, refusing_rule=None if allowed else "R6", quantity=1,
        resolve_after=end, exit_at=end, exit_price=9.30, exit_source="snap", pnl_dollars=25.0,
        pnl_pct=0.02, resolution="WIN")
    if filled is not None:
        record_entry_order(conn, occ=occ, at=at, status="filled" if filled else "cancelled")


def _propose(path, strategy="long_term", key="long_term_stop_fraction") -> None:
    c = sqlite3.connect(path)
    c.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, proposed_value, "
        "independent_n, status, proposed_at, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
        (strategy, key, 0.20, 0.25, 20, "proposed", PROPOSED_AT.isoformat(),
         PROPOSED_AT.isoformat()))
    c.commit()
    c.close()


def _days(path, strategy="long_term"):
    rows = ProposalDoor(path).proposed(as_of=PROPOSED_AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable), rows
    row = next(r for r in rows if r.strategy == strategy)
    return row.trading_days_spanned


def test_the_council_counted_a_day_with_only_unfilled_rows_as_evidence(ledger):
    conn, path = ledger
    _row(conn, at=DAY1, filled=True)
    _row(conn, at=DAY2, filled=False)            # a cancelled order: no trade that day
    _row(conn, at=DAY3, filled=None)             # no order at all
    _row(conn, at=DAY4, filled=True)
    _propose(path)
    assert _days(path) == 2, "a day with only cancelled or unsent entries was counted as evidence"


def test_a_day_with_one_filled_row_among_cancelled_ones_still_counts(ledger):
    conn, path = ledger
    _row(conn, at=DAY1, filled=False, occ="TSLA261204C00420000")
    _row(conn, at=DAY1 + dt.timedelta(hours=2), filled=True, occ="TSLA261204C00425000")
    _propose(path)
    assert _days(path) == 1


def test_the_council_day_count_ignored_the_long_term_version_window(ledger):
    """One version row at the 19 Nov boot and only the days from then on are counted, the cut the
    tuner's own sample is made with."""
    conn, path = ledger
    for at in (DAY1, DAY2, DAY3, DAY4):
        _row(conn, at=at, filled=True)
    _propose(path)
    assert _days(path) == 4, "the premise: with no version row every day counts (today's pooling)"
    tier_promotion.bump_parameter_version(conn, "long_term", now=BREAK_AT, reason="19 Nov break")
    assert _days(path) == 2, "a day from before the 19 Nov break was counted beside the days after"


def test_the_council_day_count_agrees_with_the_tuners_sample(ledger):
    """The two numbers come from the same two cuts: here, one day, one row each."""
    conn, path = ledger
    _row(conn, at=DAY2, filled=True)
    _row(conn, at=DAY3, filled=False)
    _row(conn, at=DAY4, filled=True)
    tier_promotion.bump_parameter_version(conn, "long_term", now=BREAK_AT, reason="19 Nov break")
    _propose(path)
    kept = tier_promotion.strategy_outcomes_since_version(conn, "long_term")
    assert _days(path) == len({market_date(r.cycle_at) for r in kept}) == 1


def test_rows_but_no_readable_order_ledger_is_unknown_not_zero(ledger):
    conn, path = ledger
    _row(conn, at=DAY3, filled=True)
    conn.execute("DROP VIEW IF EXISTS long_term_fills")
    conn.execute("DROP TABLE fill")
    conn.commit()
    _propose(path)
    assert _days(path) is None, "a day count was claimed from an order ledger nobody could read"


def test_no_long_term_rows_at_all_is_a_measured_zero_even_without_order_tables(ledger):
    conn, path = ledger
    conn.execute("DROP VIEW IF EXISTS long_term_fills")
    conn.execute("DROP TABLE fill")
    conn.commit()
    _propose(path)
    assert _days(path) == 0


def test_another_strategys_days_are_counted_as_before(ledger):
    conn, path = ledger
    for day in (DAY1, DAY2):
        assert shadow_db.record_resolved_shadow_prediction(
            conn, cycle_at=day, market_date=market_date(day), rank=1,
            occ_symbol="TSLA261106C00435000", root="TSLA", right="C", strike=435.0,
            expiry=dt.date(2026, 11, 6), dte=2, entry_price=9.05, bid=8.95, ask=9.05, mid=9.0,
            delta=0.4, gamma=0.01, theta=-0.2, vega=0.5, iv=0.55, spot=433.0, spot_source="test",
            signal="opening_drive", confidence=0.6, hold_hours=1.0, risk_allowed=True,
            refusing_rule=None, quantity=1, resolve_after=day + dt.timedelta(hours=1),
            exit_at=day + dt.timedelta(hours=1), exit_price=9.30, exit_source="snap",
            pnl_dollars=25.0, pnl_pct=0.02, resolution="WIN")
    _propose(path, "opening_drive", "opening_drive_move_threshold")
    assert _days(path, "opening_drive") == 2, "no order and no version cut for a shadow strategy"


def test_the_proposals_own_time_still_cut_the_days(ledger):
    """The point-in-time cut is unchanged: a row after the proposal's ``proposed_at`` is not read."""
    conn, path = ledger
    _row(conn, at=DAY3, filled=True)
    _row(conn, at=PROPOSED_AT + dt.timedelta(hours=2), filled=True, occ="TSLA261204C00425000")
    _propose(path)
    assert _days(path) == 1


def test_the_entry_match_tolerance_is_the_learners(ledger):
    """The reader may not import ``tbot.learning``; its copy of the tolerance is held equal here."""
    assert param_council_inputs.ENTRY_MATCH_TOLERANCE_S == tier_promotion.ENTRY_MATCH_TOLERANCE_S


def test_the_council_docstring_dated_the_filled_entry_cut_differently_from_the_learner():
    """Review L6 (21 Nov 2026): the council's module docstring said the filled-entry definition is the
    tuner's own sample "since 20 Nov", while the learner's docstrings (and the test that pins them) date it
    from Mon 23 Nov 2026 16:00 ET, the first tuner pass after the go-live restart. The council's own cut takes
    effect at the sidecar restart that loads it, which is not that instant: the docstring says both."""
    council = " ".join((param_council_inputs.__doc__ or "").split())
    learner = " ".join((tier_promotion.strategy_outcomes_since_version.__doc__ or "").split())
    date = "Mon 23 Nov 2026 16:00 ET"
    assert date in learner, "the learner no longer dates the break: this test follows it"
    assert date in council, "the council docstring does not give the learner's date"
    assert "since 20 Nov" not in council, "the council docstring still dates the break from 20 Nov"
    assert "sidecar restart" in council, "the council docstring does not say when its own cut starts"
