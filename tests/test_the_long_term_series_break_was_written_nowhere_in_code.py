"""L2 of the G4 review (20 Nov 2026), named after the mistake: LEARN-3 changed what a ``long_term``
graded trade IS (a risk-allowed prediction row, then a row whose entry order filled), and the break
was written only in a hand-off. A reader of ``strategy_outcomes_since_version`` or of
``EligibilitySnapshot.trades`` met no word of it, and the proposal history keeps no definition
version: measured on the live ledger the tuner's independent windows go 18 to 17 and its wins 8 of
18 to 9 of 17, so the series looks continuous across a changed definition.

The break is now written where a reader meets it, and every snapshot carries the definition its
``trades`` count was made under.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import tier_promotion as tp
from tbot.storage.db import connect, migrate
from tests.test_tier_promotion import DAYS, _graded


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _flat(text: str) -> str:
    return " ".join((text or "").split())


@pytest.mark.parametrize("obj", [tp.strategy_outcomes_since_version, tp.EligibilitySnapshot])
def test_the_long_term_series_break_was_written_nowhere_in_code(obj):
    doc = _flat(obj.__doc__)
    assert "long_term" in doc and "entry order" in doc and "filled" in doc.lower(), doc
    assert "23 Nov 2026" in doc, "the date of the break is not in the docstring a reader meets"
    assert "independent windows" in doc or "proposal history" in doc, (
        "the docstring must say the series is not visibly broken")


def test_a_snapshot_says_which_definition_its_trade_count_was_made_under(conn):
    now = DAYS[0] + dt.timedelta(hours=4)
    _graded(conn, cycle_at=DAYS[0], signal="opening_drive", resolution="WIN", pnl_dollars=5.0)
    drive = tp.compute_eligibility(conn, "opening_drive", now=now)
    assert drive.trade_definition == tp.RISK_ALLOWED_DEFINITION
    lt = tp.compute_eligibility(conn, "long_term", now=now)       # no row at all: the empty snapshot
    assert lt.trade_definition == tp.FILLED_ENTRY_DEFINITION
    assert tp.FILLED_ENTRY_DEFINITION != tp.RISK_ALLOWED_DEFINITION


def test_every_order_placing_strategy_has_the_filled_entry_definition():
    for strategy in tp.ORDER_PLACING_STRATEGIES:
        assert tp.definition_of(strategy) == tp.FILLED_ENTRY_DEFINITION
    for strategy in set(tp.STRATEGIES) - set(tp.ORDER_PLACING_STRATEGIES):
        assert tp.definition_of(strategy) == tp.RISK_ALLOWED_DEFINITION
