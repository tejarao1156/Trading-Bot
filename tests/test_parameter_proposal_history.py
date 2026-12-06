"""`strategy_parameter_proposal` is `PRIMARY KEY (strategy, key)` -- each new tuner pass
overwrites the prior row. Harmless at once-a-day cadence; a real loss once the pipeline can
run on demand, several times a day (RUN-NOW-TRIGGER, 15 Nov 2026): a recommendation can be
silently replaced before anyone ever sees it, with zero trace. This is the fix: a full,
append-only history of every recommendation ever computed, never just the live one.
"""
import datetime as dt

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_a_changed_proposal_appends_to_the_history_table(ledger):
    first = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                        current_value=0.20, proposed_value=0.25,
                        measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, first, now=BASE)
    second = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                         current_value=0.20, proposed_value=0.30,
                         measured_target=0.40, independent_n=28)
    pt.record_proposal(ledger, second, now=BASE + dt.timedelta(hours=1))

    rows = pt.proposal_history_for(ledger, "long_term", "long_term_stop_fraction")
    assert [r["proposed_value"] for r in rows] == [0.30, 0.25]   # newest first


def test_an_unchanged_resubmission_does_not_duplicate_in_history(ledger):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=BASE)
    pt.record_proposal(ledger, proposal, now=BASE + dt.timedelta(hours=1))

    rows = pt.proposal_history_for(ledger, "long_term", "long_term_stop_fraction")
    assert len(rows) == 1


def test_a_changed_status_also_appends_even_with_the_same_proposed_value(ledger):
    """Status is part of the dedup key too -- an insufficient->proposed (or the reverse)
    transition for the same bare number is still a real change worth keeping."""
    rejection = pt.Insufficient("long_term", "long_term_stop_fraction", 5, "only 5")
    pt.record_proposal(ledger, rejection, now=BASE)
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=BASE + dt.timedelta(hours=1))

    rows = pt.proposal_history_for(ledger, "long_term", "long_term_stop_fraction")
    assert len(rows) == 2
    assert rows[0]["status"] == "proposed"
    assert rows[1]["status"] == "insufficient"


def test_proposal_history_for_respects_limit_and_orders_newest_first(ledger):
    for i in range(8):
        proposal = pt.Proposal(strategy="opening_drive", key="opening_drive_move_threshold",
                               current_value=0.003, proposed_value=0.003 + i * 0.0001,
                               measured_target=0.004, independent_n=20 + i)
        pt.record_proposal(ledger, proposal, now=BASE + dt.timedelta(hours=i))

    rows = pt.proposal_history_for(ledger, "opening_drive", "opening_drive_move_threshold",
                                   limit=3)
    assert len(rows) == 3
    assert rows[0]["proposed_value"] == pytest.approx(0.003 + 7 * 0.0001)


def test_proposal_history_is_independent_per_strategy_and_key(ledger):
    a = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                    current_value=0.20, proposed_value=0.25,
                    measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, a, now=BASE)
    b = pt.Proposal(strategy="long_term", key="long_term_take_profit_fraction",
                    current_value=0.15, proposed_value=0.18,
                    measured_target=0.22, independent_n=24)
    pt.record_proposal(ledger, b, now=BASE)

    rows = pt.proposal_history_for(ledger, "long_term", "long_term_stop_fraction")
    assert len(rows) == 1
    assert rows[0]["key"] == "long_term_stop_fraction"


def test_the_live_strategy_parameter_proposal_table_still_only_ever_has_one_row_per_key(ledger):
    """The history table is new; the existing upsert-in-place table's own contract (exactly
    one row per (strategy, key), always the latest) must be unchanged by this addition."""
    first = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                        current_value=0.20, proposed_value=0.25,
                        measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, first, now=BASE)
    second = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                         current_value=0.20, proposed_value=0.30,
                         measured_target=0.40, independent_n=28)
    pt.record_proposal(ledger, second, now=BASE + dt.timedelta(hours=1))

    rows = pt.proposal_rows(ledger)
    assert len(rows) == 1
    assert rows[0]["proposed_value"] == 0.30
