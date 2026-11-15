"""Validation and storage for a model-proposed Strategy Lab book.

Named after the mistakes it prevents: a value outside the explored range being
clamped instead of refused, an unknown signal/gate name being accepted, a
resubmission duplicating a row instead of replacing it, and a stale `active`
row surviving a tightened bound after a restart.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.learning.model_proposed_books import (
    BookProposal,
    RejectedProposal,
    active_books,
    record_proposal,
    validate_proposal,
)
from tbot.shadow_learning.research.lab import BookSpec
from tbot.storage.db import connect, migrate

NOW = dt.datetime(2026, 11, 6, 12, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _proposal(**over) -> BookProposal:
    base = dict(book_id="model_A", name="model-proposed A", dte_min=5, dte_max=10,
               max_cost_per_contract=500.0, max_hold_hours=3.0, target_fraction=0.30,
               signal="momentum", gates="live", hypothesis="a test hypothesis")
    base.update(over)
    return BookProposal(**base)


def test_a_valid_proposal_becomes_a_real_book_spec():
    result = validate_proposal(_proposal())
    assert isinstance(result, BookSpec)
    assert result.book_id == "model_A"
    assert result.gates == "live"


def test_a_validated_proposal_is_marked_model_origin_not_hand():
    """Audit 2026-11-07 section 3.8: a model-proposed book must be tellable apart
    from a hand-authored one on the leaderboard that watches it."""
    result = validate_proposal(_proposal())
    assert isinstance(result, BookSpec)
    assert result.origin == "model"


def test_a_hand_authored_book_defaults_to_hand_origin():
    spec = BookSpec(book_id="x", name="x", dte_min=1, dte_max=10,
                     max_cost_per_contract=500.0, max_hold_hours=2.0,
                     target_fraction=0.3, hypothesis="h")
    assert spec.origin == "hand"


@pytest.mark.parametrize("field,value", [
    ("dte_min", 0), ("dte_min", 23), ("dte_max", 6), ("dte_max", 46),
    ("max_cost_per_contract", 399.0), ("max_cost_per_contract", 1000.01),
    ("max_hold_hours", 0.49), ("max_hold_hours", 4.1),
    ("target_fraction", 0.24), ("target_fraction", 0.51),
])
def test_a_value_outside_the_explored_range_is_refused_not_clamped(field, value):
    result = validate_proposal(_proposal(**{field: value}))
    assert isinstance(result, RejectedProposal)
    assert field in result.reason
    assert str(value) in result.reason


def test_dte_min_at_or_above_dte_max_is_refused():
    result = validate_proposal(_proposal(dte_min=10, dte_max=10))
    assert isinstance(result, RejectedProposal)
    assert "dte_min" in result.reason and "dte_max" in result.reason


def test_an_unknown_signal_is_refused():
    result = validate_proposal(_proposal(signal="made_up_signal"))
    assert isinstance(result, RejectedProposal)
    assert "made_up_signal" in result.reason


def test_an_unknown_gates_profile_is_refused():
    result = validate_proposal(_proposal(gates="made_up_profile"))
    assert isinstance(result, RejectedProposal)
    assert "made_up_profile" in result.reason


def test_record_proposal_requires_a_timezone_aware_clock():
    with pytest.raises(ValueError):
        record_proposal(None, _proposal(), proposed_at=dt.datetime(2026, 11, 6))  # type: ignore[arg-type]


def test_a_valid_proposal_is_stored_and_read_back_as_active(ledger):
    outcome = record_proposal(ledger, _proposal(), proposed_at=NOW)
    assert isinstance(outcome, BookSpec)
    (book,) = active_books(ledger)
    assert book.book_id == "model_A" and book.signal == "momentum"


def test_a_rejected_proposal_is_stored_but_never_served_as_active(ledger):
    record_proposal(ledger, _proposal(signal="nonsense"), proposed_at=NOW)
    assert active_books(ledger) == ()
    from tbot.shadow_learning.learning.model_proposed_books import proposal_rows
    (row,) = proposal_rows(ledger)
    assert row["status"] == "rejected" and row["rejection_reason"]


def test_a_resubmission_replaces_the_row_instead_of_duplicating_it(ledger):
    record_proposal(ledger, _proposal(target_fraction=0.30), proposed_at=NOW)
    record_proposal(ledger, _proposal(target_fraction=0.40),
                    proposed_at=NOW + dt.timedelta(minutes=5))
    from tbot.shadow_learning.learning.model_proposed_books import proposal_rows
    rows = proposal_rows(ledger)
    assert len(rows) == 1
    (book,) = active_books(ledger)
    assert book.target_fraction == 0.40


def test_a_stored_active_row_that_no_longer_validates_is_excluded_on_read(ledger, monkeypatch):
    """A row written while `BOUNDS` allowed 0.50 must not be served as active
    once `BOUNDS` tightens -- re-validated on read, not trusted from storage."""
    record_proposal(ledger, _proposal(target_fraction=0.50), proposed_at=NOW)
    assert len(active_books(ledger)) == 1
    import tbot.shadow_learning.learning.model_proposed_books as mod
    monkeypatch.setitem(mod.BOUNDS, "target_fraction", (0.25, 0.45))
    assert active_books(ledger) == ()


def test_every_bound_matches_what_the_hand_authored_books_actually_explored():
    """The bounds are measured from `tbot.shadow_learning.research.lab.BOOKS`, not invented --
    a widened bound here must widen because a human changed the lab's own
    scope, never because this file alone decided to."""
    from tbot.shadow_learning.learning.model_proposed_books import BOUNDS
    from tbot.shadow_learning.research.lab import BOOKS

    for field in ("dte_min", "dte_max", "max_cost_per_contract", "max_hold_hours",
                 "target_fraction"):
        values = [getattr(b, field) for b in BOOKS]
        lo, hi = BOUNDS[field]
        assert lo <= min(values) and max(values) <= hi, field
