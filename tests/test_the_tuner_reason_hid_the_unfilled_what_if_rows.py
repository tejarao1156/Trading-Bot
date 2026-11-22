"""L-5 (a) (21 Nov 2026), named after the mistake: the tuner's "insufficient" reason said how many
independent trades it counted and not how many what-if rows it had LEFT OUT.

LEARN-3 made a ``long_term`` prediction row a graded trade only when its entry order filled. On the
live ledger of 20 Nov that is 29 rows counted and 31 left out (the venue cancelled the order or none
was ever sent). The tuner's reason, "only 17 independent trade(s); needs 20", reads as a record that
is three windows short of the floor, when 31 resolved rows sit outside it by definition. The reason
now says so, from the same rows and the same window the count was made from:

    only 1 independent trade(s); needs 20 (2 what-if row(s) had no filled entry order and are not counted)

Unknown is not zero: when the order ledger cannot be read the clause says that, and never claims a
count. A strategy that places no order from a prediction row has nothing to leave out, and its
reason is the old one, word for word. Record only: the count, the floor and the proposal are
unchanged.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion as tp
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tests.test_a_cancelled_entry_was_graded_as_a_trade import AT, OCC, _lt
from tests.test_tier_promotion import _graded

KEY = "long_term_target_dte"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _three(conn, statuses=("filled", "cancelled", "cancelled")):
    for hours, status in enumerate(statuses):
        at = AT + dt.timedelta(hours=3 * hours)
        _lt(conn, at=at)
        record_entry_order(conn, occ=OCC, at=at, status=status)


def _reason(conn, strategy="long_term", key=KEY):
    out = pt.propose_nudge(conn, strategy, key, current_value=28.0)
    assert isinstance(out, pt.Insufficient), out
    return out


def test_the_tuner_reason_hid_the_unfilled_what_if_rows(conn):
    _three(conn)
    out = _reason(conn)
    assert out.independent_n == 1
    assert out.reason == (
        f"only 1 independent trade(s); needs {pt.MIN_TRADES_TO_PROPOSE} "
        "(2 what-if row(s) had no filled entry order and are not counted)"), out.reason


def test_the_clause_counts_the_rows_of_the_same_window_as_the_count(conn):
    """A version bump cuts the rows the count is made from; the clause counts the same rows. The
    cancelled row BEFORE the bump is outside the window and is not in the clause."""
    _three(conn, statuses=("cancelled", "filled", "cancelled"))
    out = _reason(conn)
    assert out.independent_n == 1
    assert out.reason.endswith("(2 what-if row(s) had no filled entry order and are not counted)")
    tp.bump_parameter_version(conn, "long_term", now=AT + dt.timedelta(hours=2),
                              reason="the window starts after the first row")
    out = _reason(conn)
    assert out.independent_n == 1, "the filled row is inside the window"
    assert out.reason.endswith("(1 what-if row(s) had no filled entry order and are not counted)"), (
        out.reason)


def test_a_record_with_no_unfilled_rows_kept_its_old_reason_word_for_word(conn):
    _three(conn, statuses=("filled", "filled", "filled"))
    assert _reason(conn).reason == (
        f"only 3 independent trade(s); needs {pt.MIN_TRADES_TO_PROPOSE}")


def test_a_strategy_that_places_no_order_kept_its_old_reason_word_for_word(conn):
    """``opening_drive`` rows are what-ifs by design: there is no entry order to leave out."""
    for i in range(2):
        _graded(conn, cycle_at=AT + dt.timedelta(hours=3 * i), signal="opening_drive",
                resolution="WIN", pnl_dollars=5.0)
    key = tp.TUNABLE_KEYS["opening_drive"][0]
    assert _reason(conn, "opening_drive", key).reason == (
        f"only 2 independent trade(s); needs {pt.MIN_TRADES_TO_PROPOSE}")


def test_an_unreadable_order_ledger_was_called_unfilled_rows(conn):
    """With no order table the rows are not known to be unfilled: the clause says it could not be
    read, and gives no count."""
    _three(conn)
    conn.execute("DROP VIEW IF EXISTS long_term_fills")
    conn.execute("DROP TABLE fill")
    conn.commit()
    out = _reason(conn)
    assert out.independent_n == 0
    assert "could not be read" in out.reason, out.reason
    assert "had no filled entry order" not in out.reason, (
        "a count of unfilled rows was claimed from a ledger nobody could read")


def test_the_unfilled_count_is_its_own_public_reader(conn):
    _three(conn)
    assert tp.strategy_unfilled_what_if_since_version(conn, "long_term") == 2
    assert tp.strategy_unfilled_what_if_since_version(conn, "opening_drive") == 0
    with pytest.raises(ValueError):
        tp.strategy_unfilled_what_if_since_version(conn, "no_such_strategy")
    assert shadow_db.prediction_table_for("long_term") == "long_term_prediction"


def test_the_reason_changed_what_the_tuner_counted(conn):
    """Record only: the same record with the clause or without it gives the same count and the same
    refusal."""
    _three(conn)
    out = _reason(conn)
    rows = tp.strategy_outcomes_since_version(conn, "long_term")
    assert out.independent_n == len(rows) == 1
    assert out.strategy == "long_term" and out.key == KEY
