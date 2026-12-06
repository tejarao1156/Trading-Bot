"""PAPER-1 / M-3, the ``app.py`` half (P21 wave 2, 21 Nov 2026): a false ERROR, and a false line.

The ledger half (``tests/test_a_recovered_cancelled_entry_was_recorded_twice_and_raised_a_false_error.py``)
makes a second write of a cancelled order that filled nothing the same fact twice. This file is the
other half, through the real ``_on_order`` hook ``app.build`` hands the engine:

* the ERROR "the book holds fills a restart will not replay" is true only for an order WITH fills; an
  order with none that still could not be recorded says what is true, at WARNING;
* ``_discovered_lessons`` wrote "a fill discovered at the venue ... carries no recorded belief" for an
  order that filled nothing (live, 20 Nov 11:44:06 ET, the cancelled buy).

The texts come from the producing code (module constants of ``tbot.app``), not from this file.
"""
from __future__ import annotations

import logging
from dataclasses import replace

import pytest
from test_unsettled_ghost_clears import KEY as LOST_KEY
from test_unsettled_ghost_clears import FakeVenue as HistoryVenue
from test_unsettled_ghost_clears import Resp as HistoryResp
from test_unsettled_ghost_clears import history_row, lost_order
from test_unsettled_ghost_clears import intent as lost_intent

from tbot import app as app_mod
from tbot.broker.base import Fill, OrderStatus
from tbot.broker.webull import client_order_id

LOST_COID = client_order_id(LOST_KEY)


@pytest.fixture()
def seen():
    """The application's own logger, because ``build`` can drop a caplog handler."""
    records: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            records.append(record)

    keep = _Keep(level=logging.DEBUG)
    app_mod.log.addHandler(keep)
    old = app_mod.log.level
    app_mod.log.setLevel(logging.DEBUG)
    yield records
    app_mod.log.removeHandler(keep)
    app_mod.log.setLevel(old)


@pytest.fixture()
def app(tmp_path):
    a = app_mod.build({"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _hook_messages(seen, fn):
    seen.clear()
    fn()
    # The application logger is the parent of the storage logger's, so its handler sees both:
    # keep what ``app.py`` wrote.
    return [(r.levelno, r.msg) for r in seen
            if "not recorded" in str(r.msg) and r.pathname.endswith("/tbot/app.py")]


def _recovered_pair(history_status: str = "CANCELLED", filled: str = "0"):
    venue = HistoryVenue(history=HistoryResp({"data": [history_row(history_status, filled=filled)]}))
    b = lost_order(venue)
    reconciled = next(o for o in b.reconcile() if o.order_id == LOST_COID)
    return b, reconciled


def _rows(app):
    return [tuple(r) for r in app.conn.execute(
        "SELECT event_type, idempotency_key FROM order_events WHERE order_id = ?",
        (LOST_COID,)).fetchall()]


def test_a_recovered_cancelled_entry_raised_a_false_error_through_the_hook(app, seen):
    """The 20 Nov sequence through the real hook: reconcile's order, then the engine-key answer."""
    b, reconciled = _recovered_pair()
    hook = app.engine.on_order
    hook(reconciled)
    answer = b.submit(lost_intent(), LOST_KEY)
    assert answer.idempotency_key == LOST_KEY and answer.fills == []

    said = _hook_messages(seen, lambda: hook(answer))

    assert said == [], f"the hook complained about an order that was already on file: {said}"
    assert len(_rows(app)) == 1, _rows(app)


def test_an_order_with_fills_not_recorded_still_raised_the_error(app, seen):
    """By design: fills the book holds and the ledger could not file are an ERROR."""
    _b, filled = _recovered_pair("FILLED", filled="1")
    assert filled.fills
    hook = app.engine.on_order
    hook(filled)
    engine_keyed = replace(filled, idempotency_key=LOST_KEY, discovered=False)

    said = _hook_messages(seen, lambda: hook(engine_keyed))

    assert said == [(logging.ERROR, app_mod.UNRECORDED_ORDER_WITH_FILLS)], said


def test_a_fill_less_order_that_could_not_be_recorded_said_a_fill_was_lost(app, seen):
    """An order with no fill whose second write DOES fail (the ledger holds another word for it)
    is a WARNING that says no fill is affected, not the ERROR about fills a restart will not replay."""
    _b, cancelled = _recovered_pair()
    hook = app.engine.on_order
    hook(replace(cancelled, status=OrderStatus.ACCEPTED))
    engine_keyed = replace(cancelled, idempotency_key=LOST_KEY, discovered=False)

    said = _hook_messages(seen, lambda: hook(engine_keyed))

    assert said == [(logging.WARNING, app_mod.UNRECORDED_ORDER_NO_FILLS)], said
    assert "fills a restart will not replay" not in app_mod.UNRECORDED_ORDER_NO_FILLS


def test_a_fill_discovered_line_was_written_for_an_order_with_no_fill(seen):
    """``_discovered_lessons`` on a discovered order that filled nothing must not say a fill was
    discovered; on one that did fill, the line is unchanged."""
    _b, cancelled = _recovered_pair()
    assert cancelled.fills == []
    assert app_mod._discovered_lessons([cancelled]) == []
    no_fill = [r.getMessage() for r in seen if "no recorded belief" in r.getMessage()]
    assert len(no_fill) == 1 and "a fill discovered" not in no_fill[0], no_fill
    assert "filled nothing" in no_fill[0] and LOST_COID in no_fill[0], no_fill

    _b2, filled = _recovered_pair("FILLED", filled="1")
    placeholder = replace(filled, fills=[Fill(occ_symbol=lost_intent().legs[0].quote.occ_symbol,
                                              quantity=1, price=1.0, fees=0.0,
                                              filled_at=filled.submitted_at, spread_at_fill=0.02)])
    seen.clear()
    app_mod._discovered_lessons([placeholder])
    with_fill = [r.getMessage() for r in seen if "no recorded belief" in r.getMessage()]
    assert len(with_fill) == 1 and with_fill[0].startswith("a fill discovered at the venue"), with_fill
