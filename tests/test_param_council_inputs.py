"""``tbot.llm.param_council_inputs.ProposalDoor``: reading pending proposals,
plus the two new evidence-context fields added 8 Nov 2026 (the five-question
build) -- ``independent_n`` (echoed from the tuner's own count) and
``trading_days_spanned`` (this module's own, honestly-approximate count off
``shadow_prediction``, point-in-time gated to each row's own ``proposed_at``).

A minimal real sqlite3 file, not the full ``schema.sql``: only the columns this
module actually reads are created, since :meth:`ProposalDoor.proposed` checks
presence with ``PRAGMA table_info`` rather than trusting a richer schema to be
there.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.llm.param_council_inputs import ProposalDoor, Unreadable

UTC = dt.UTC


def _ledger(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE strategy_parameter_proposal (
            strategy TEXT NOT NULL, key TEXT NOT NULL, current_value REAL,
            proposed_value REAL, independent_n INTEGER NOT NULL, status TEXT NOT NULL,
            proposed_at TEXT NOT NULL)
    """)
    # The real ledger has both since SEGREGATION Group E (11 Nov 2026): long_term's own rows
    # live in long_term_prediction, every other strategy's in shadow_prediction.
    for table in ("shadow_prediction", "long_term_prediction"):
        conn.execute(f"""
            CREATE TABLE {table} (
                signal TEXT, resolved INTEGER NOT NULL, risk_allowed INTEGER NOT NULL,
                cycle_at TEXT NOT NULL, market_date TEXT NOT NULL)
        """)
    conn.commit()
    return conn


def _insert_proposal(conn, *, strategy, key, current, proposed, n, status, at) -> None:
    conn.execute(
        "INSERT INTO strategy_parameter_proposal "
        "(strategy, key, current_value, proposed_value, independent_n, status, proposed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (strategy, key, current, proposed, n, status, at.isoformat()))
    conn.commit()


def _insert_shadow(conn, *, signal, resolved, risk_allowed, cycle_at, market_date) -> None:
    table = "long_term_prediction" if signal == "long_term" else "shadow_prediction"
    conn.execute(
        f"INSERT INTO {table} (signal, resolved, risk_allowed, cycle_at, market_date) "
        "VALUES (?, ?, ?, ?, ?)",
        (signal, int(resolved), int(risk_allowed), cycle_at.isoformat(), market_date))
    conn.commit()


AT = dt.datetime(2026, 11, 9, 20, 0, tzinfo=UTC)


# -------------------------------------------------------------- basic reading
def test_proposed_reads_independent_n_from_the_real_column(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", current=30.0,
                     proposed=25.0, n=24, status="proposed", at=AT)
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].independent_n == 24


def test_a_missing_independent_n_column_is_unreadable_not_a_silent_guess(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE strategy_parameter_proposal (
            strategy TEXT, key TEXT, current_value REAL, proposed_value REAL,
            status TEXT, proposed_at TEXT)
    """)
    conn.execute(
        "INSERT INTO strategy_parameter_proposal VALUES (?, ?, ?, ?, ?, ?)",
        ("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0, "proposed", AT.isoformat()))
    conn.commit()
    conn.close()

    result = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert isinstance(result, Unreadable)
    assert "independent_n" in result.reason


# ------------------------------------------------------- trading_days_spanned
def test_trading_days_spanned_counts_distinct_market_dates(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", current=30.0,
                     proposed=25.0, n=24, status="proposed", at=AT)
    for day in ("2026-11-02", "2026-11-03", "2026-11-04"):
        _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                       cycle_at=AT - dt.timedelta(days=1), market_date=day)
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].trading_days_spanned == 3


def test_trading_days_spanned_excludes_rows_after_this_proposals_own_proposed_at(tmp_path):
    """Point in time (CLAUDE.md section 5): a shadow fire that happened AFTER
    this proposal was made must never inflate its evidence-span context."""
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", current=30.0,
                     proposed=25.0, n=24, status="proposed", at=AT)
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                   cycle_at=AT - dt.timedelta(days=1), market_date="2026-11-08")
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                   cycle_at=AT + dt.timedelta(days=1), market_date="2026-11-10")  # AFTER proposed_at
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(days=5))
    assert not isinstance(rows, Unreadable)
    assert rows[0].trading_days_spanned == 1


def test_trading_days_spanned_uses_each_rows_own_proposed_at_not_a_shared_cutoff(tmp_path):
    """Two pending proposals for the SAME strategy, proposed on different days,
    must each see only the shadow history up to THEIR OWN proposed_at -- never
    the later row's cutoff leaking into the earlier row's own context."""
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    early = AT
    late = AT + dt.timedelta(days=10)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", current=30.0,
                     proposed=25.0, n=10, status="proposed", at=early)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_adx_flat", current=20.0,
                     proposed=18.0, n=12, status="proposed", at=late)
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                   cycle_at=early - dt.timedelta(days=1), market_date="2026-11-08")
    # Only visible to the LATE proposal, never the early one.
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                   cycle_at=early + dt.timedelta(days=5), market_date="2026-11-14")
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=late + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    by_key = {r.key: r for r in rows}
    assert by_key["macd_rsi_rsi_low"].trading_days_spanned == 1     # the early row
    assert by_key["macd_rsi_adx_flat"].trading_days_spanned == 2    # the late row sees both


def test_trading_days_spanned_excludes_unresolved_and_risk_disallowed_rows(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    _insert_proposal(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", current=30.0,
                     proposed=25.0, n=24, status="proposed", at=AT)
    _insert_shadow(conn, signal="macd_rsi", resolved=0, risk_allowed=1,
                   cycle_at=AT - dt.timedelta(days=1), market_date="2026-11-08")  # unresolved
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=0,
                   cycle_at=AT - dt.timedelta(days=1), market_date="2026-11-07")  # risk-disallowed
    _insert_shadow(conn, signal="macd_rsi", resolved=1, risk_allowed=1,
                   cycle_at=AT - dt.timedelta(days=1), market_date="2026-11-06")  # qualifies
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].trading_days_spanned == 1


def test_trading_days_spanned_is_a_true_zero_not_none_when_the_strategy_has_no_resolved_fire(
        tmp_path):
    """CLAUDE.md section 2: unknown is not zero, and the reverse holds too -- a
    real measured zero must not be reported as unknown."""
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    _insert_proposal(conn, strategy="long_term", key="long_term_stop_fraction", current=0.20,
                     proposed=0.25, n=20, status="proposed", at=AT)
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].trading_days_spanned == 0
    assert rows[0].trading_days_spanned is not None


def test_trading_days_spanned_is_none_when_shadow_prediction_is_missing_entirely(tmp_path):
    """The proposal table alone is still fully readable; only the extra
    evidence-span context degrades, never the whole read."""
    path = tmp_path / "ledger.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE strategy_parameter_proposal (
            strategy TEXT, key TEXT, current_value REAL, proposed_value REAL,
            independent_n INTEGER, status TEXT, proposed_at TEXT)
    """)
    conn.execute(
        "INSERT INTO strategy_parameter_proposal VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0, 24, "proposed", AT.isoformat()))
    conn.commit()
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].independent_n == 24
    assert rows[0].trading_days_spanned is None


def test_trading_days_spanned_is_none_when_a_required_shadow_column_is_missing(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE strategy_parameter_proposal (
            strategy TEXT, key TEXT, current_value REAL, proposed_value REAL,
            independent_n INTEGER, status TEXT, proposed_at TEXT)
    """)
    conn.execute(
        "INSERT INTO strategy_parameter_proposal VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0, 24, "proposed", AT.isoformat()))
    # shadow_prediction exists, but without risk_allowed.
    conn.execute("""
        CREATE TABLE shadow_prediction (
            signal TEXT, resolved INTEGER, cycle_at TEXT, market_date TEXT)
    """)
    conn.commit()
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT + dt.timedelta(minutes=1))
    assert not isinstance(rows, Unreadable)
    assert rows[0].trading_days_spanned is None


def test_no_pending_proposals_means_no_shadow_query_at_all(tmp_path):
    """An empty proposal set never even opens the second snapshot -- nothing to
    attach context to."""
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    conn.close()

    rows = ProposalDoor(path).proposed(as_of=AT)
    assert rows == []


def test_naive_as_of_is_refused_before_any_query_runs(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = _ledger(path)
    conn.close()
    result = ProposalDoor(path).proposed(as_of=dt.datetime(2026, 11, 9, 20, 0))  # naive
    assert isinstance(result, Unreadable)
    assert result.reason == "NAIVE_TIMESTAMP"
