"""PAPER-1 / M-3 (P21 wave 2, 21 Nov 2026): one cancelled entry, two keys, a false ERROR.

Live, 20 Nov 2026 11:43 to 11:44 ET. A buy's cancel could not be confirmed ("could not be
settled"); a cycle later the venue's history settled it as CANCELLED with 0 of 1 filled.
``reconcile`` handed the order out under the VENUE's key and the engine filed it
(``order_events`` event 326, ``venue-fill|webull|<coid>``, type ``cancelled``). The decision came
round again, and ``WebullBroker._recovered_answer`` handed the SAME cancelled order back under the
ENGINE's key; the engine filed that too. ``UNIQUE (order_id, seq)`` refused the second row, and
``Application``'s hook read the refusal as "the book holds fills a restart will not replay" -- for
an order that filled nothing.

This file covers the ledger half. A second record of an order that is already on file, with nothing
to write (no fill), is the same fact twice: it is recorded as such (True, one INFO line, no
WARNING). An order WITH fills filed under a second key is still a failure the caller must hear
about: the book has booked fills the ledger could not file. What ``_recovered_answer`` hands back is
the idempotency path and is pinned here too: it did not change.
"""
import logging
import sqlite3
from dataclasses import replace

import pytest
from test_unsettled_ghost_clears import KEY as LOST_KEY
from test_unsettled_ghost_clears import FakeVenue as HistoryVenue
from test_unsettled_ghost_clears import Resp as HistoryResp
from test_unsettled_ghost_clears import history_row, lost_order
from test_unsettled_ghost_clears import intent as lost_intent

from tbot.broker.base import BrokerError, Fill, OrderStatus
from tbot.broker.webull import client_order_id
from tbot.storage.db import connect, migrate
from tbot.storage.trades import load_fills, record_order

LOST_COID = client_order_id(LOST_KEY)


@pytest.fixture()
def ledger_path(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


@pytest.fixture()
def ledger(ledger_path):
    conn = connect(ledger_path)
    yield conn
    conn.close()


def _events(conn, order_id=LOST_COID):
    return [tuple(r) for r in conn.execute(
        "SELECT event_type, idempotency_key, seq FROM order_events WHERE order_id = ?",
        (order_id,)).fetchall()]


def _storage_records(caplog, *, at_least=logging.WARNING):
    return [r for r in caplog.records
            if r.name == "tbot.storage.trades" and r.levelno >= at_least]


def _the_reconciled(reconciled):
    """The one order of the lost id that ``reconcile`` handed out."""
    return next(o for o in reconciled if o.order_id == LOST_COID)


def _settled_cancelled_with_nothing_filled():
    """The 20 Nov sequence, with the real adapter: a lost buy, settled CANCELLED 0 of 1."""
    venue = HistoryVenue(history=HistoryResp({"data": [history_row("CANCELLED")]}))
    b = lost_order(venue)
    reconciled = b.reconcile()
    return b, venue, reconciled


def test_a_recovered_cancelled_entry_was_recorded_twice_and_raised_a_false_error(
        ledger, caplog):
    b, venue, reconciled = _settled_cancelled_with_nothing_filled()
    placed = len(venue.placed)
    first = [o for o in reconciled if o.order_id == LOST_COID]
    assert len(first) == 1 and first[0].fills == [] and first[0].is_terminal, reconciled
    # The engine files what reconcile reported, under the venue's key (event 326 of 20 Nov).
    assert record_order(ledger, first[0]) is True
    assert [r[0] for r in _events(ledger)] == ["cancelled"]
    venue_key = _events(ledger)[0][1]
    assert venue_key != LOST_KEY, "reconcile filed it under the engine's key, not the venue's"

    # The decision comes round again: the adapter hands the same order back, under the engine key.
    answer = b.submit(lost_intent(), LOST_KEY)
    assert answer.order_id == LOST_COID and answer.idempotency_key == LOST_KEY
    assert answer.fills == [] and answer.status is OrderStatus.CANCELLED
    assert len(venue.placed) == placed, "a second order went to the venue"

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        recorded = record_order(ledger, answer)

    assert recorded is True, (
        "the second write of a cancelled order that filled nothing returned False, and the "
        "caller logged 'the book holds fills a restart will not replay'")
    assert not _storage_records(caplog), [r.getMessage() for r in _storage_records(caplog)]
    said = [r.getMessage() for r in _storage_records(caplog, at_least=logging.INFO)]
    assert len(said) == 1 and LOST_COID in said[0] and "already" in said[0], said
    # One row, the first, still under the venue's key; no fill row appeared.
    assert _events(ledger) == [("cancelled", venue_key, 0)]
    assert load_fills(ledger) == []


def test_the_order_recorded_the_other_way_round_is_the_same_fact_twice(ledger):
    """Engine key first, venue key second: the same order, the same word, nothing to write."""
    b, _venue, reconciled = _settled_cancelled_with_nothing_filled()
    answer = b.submit(lost_intent(), LOST_KEY)
    assert record_order(ledger, answer) is True
    assert record_order(ledger, _the_reconciled(reconciled)) is True
    assert [(r[0], r[1]) for r in _events(ledger)] == [("cancelled", LOST_KEY)]


def test_an_order_recorded_twice_under_one_key_is_still_one_row(ledger):
    """The key conflict (ON CONFLICT DO NOTHING) is the older path and did not move."""
    b, _venue, _ = _settled_cancelled_with_nothing_filled()
    answer = b.submit(lost_intent(), LOST_KEY)
    assert record_order(ledger, answer) is True
    assert record_order(ledger, answer) is True
    assert len(_events(ledger)) == 1


def test_a_restart_between_the_two_writes_did_not_make_the_second_one_an_error(
        ledger_path, caplog):
    """The two records are a cycle apart; a restart can sit between them. The ledger decides."""
    b, _venue, reconciled = _settled_cancelled_with_nothing_filled()
    answer = b.submit(lost_intent(), LOST_KEY)
    first = connect(ledger_path)
    assert record_order(first, _the_reconciled(reconciled)) is True
    first.close()

    reopened = connect(ledger_path)
    try:
        with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
            assert record_order(reopened, answer) is True
        assert not _storage_records(caplog)
        assert len(_events(reopened)) == 1
    finally:
        reopened.close()


def test_a_recovered_order_that_filled_while_unsettled_still_raised_after_a_restart(
        ledger_path, caplog):
    """The by-design refusal stays. An order that FILLED while it was unsettled is booked through
    reconcile under the venue's key; the adapter refuses to hand it back (BrokerError), and a
    second filing of its fills under another key is still a failure the caller is told about."""
    venue = HistoryVenue(history=HistoryResp({"data": [history_row("FILLED", filled="1")]}))
    b = lost_order(venue)
    placed = len(venue.placed)
    reconciled = b.reconcile()
    filled = [o for o in reconciled if o.order_id == LOST_COID]
    assert len(filled) == 1 and filled[0].fills, reconciled

    # 1. The adapter's own refusal did not move: the decision is spent, no order, no answer.
    with pytest.raises(BrokerError):
        b.submit(lost_intent(), LOST_KEY)
    assert len(venue.placed) == placed

    # 2. The ledger: the fills went in under the venue's key before the restart.
    conn = connect(ledger_path)
    assert record_order(conn, filled[0]) is True
    conn.close()
    assert len(load_fills(connect(ledger_path))) == 1

    # 3. After the restart the same order, WITH its fill, under the engine's key, is refused by
    #    UNIQUE (order_id, seq) and the refusal is still reported: a fill the ledger could not file.
    reopened = connect(ledger_path)
    try:
        engine_keyed = replace(filled[0], idempotency_key=LOST_KEY, discovered=False)
        with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
            assert record_order(reopened, engine_keyed) is False
        warned = _storage_records(caplog)
        assert len(warned) == 1 and "order not recorded" in warned[0].getMessage(), warned
        assert len(_events(reopened)) == 1
    finally:
        reopened.close()


def test_a_different_word_for_the_same_order_is_not_called_already_recorded(ledger, caplog):
    """'Already on file' means the same fact. The ledger holding ``accepted`` for an order that
    has since been CANCELLED is a stale row, and that write still fails and says so."""
    _b, _venue, reconciled = _settled_cancelled_with_nothing_filled()
    cancelled = _the_reconciled(reconciled)
    accepted = replace(cancelled, status=OrderStatus.ACCEPTED)
    assert record_order(ledger, accepted) is True
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        engine_keyed = replace(cancelled, idempotency_key=LOST_KEY, discovered=False)
        assert record_order(ledger, engine_keyed) is False
    assert any("order not recorded" in r.getMessage() for r in _storage_records(caplog))


def test_an_unreadable_ledger_after_the_refusal_still_returned_false(ledger, monkeypatch, caplog):
    """The 'already on file' check is itself a read. If it cannot be made the answer is the old
    one (False, the WARNING): unknown is not 'already recorded'."""
    b, _venue, reconciled = _settled_cancelled_with_nothing_filled()
    cancelled = _the_reconciled(reconciled)
    assert record_order(ledger, cancelled) is True
    answer = b.submit(lost_intent(), LOST_KEY)

    class _Refusing:
        """Delegates to the real connection but refuses the read of ``order_events``."""

        def __init__(self, real):
            self._real = real

        def execute(self, sql, *a, **kw):
            if sql.lstrip().upper().startswith("SELECT EVENT_TYPE"):
                raise sqlite3.OperationalError("database is locked")
            return self._real.execute(sql, *a, **kw)

        def __getattr__(self, name):
            return getattr(self._real, name)

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        assert record_order(_Refusing(ledger), answer) is False
    assert any("order not recorded" in r.getMessage() for r in _storage_records(caplog))


def test_what_recovered_answer_hands_back_did_not_change():
    """The idempotency path: a cancelled order that filled nothing comes back under the ENGINE's
    key, terminal, with no fills and ``discovered`` False; one with fills is still refused."""
    b, _venue, _ = _settled_cancelled_with_nothing_filled()
    answer = b.submit(lost_intent(), LOST_KEY)
    assert answer.idempotency_key == LOST_KEY and answer.discovered is False
    assert answer.is_terminal and answer.fills == [] and answer.status is OrderStatus.CANCELLED

    order = b._orders[LOST_COID]
    with_fill = replace(order, fills=[Fill(occ_symbol=lost_intent().legs[0].quote.occ_symbol,
                                           quantity=1, price=1.0, fees=0.0,
                                           filled_at=order.submitted_at, spread_at_fill=0.02)])
    b._orders[LOST_COID] = with_fill
    with pytest.raises(BrokerError):
        b._recovered_answer(LOST_KEY, LOST_COID)
