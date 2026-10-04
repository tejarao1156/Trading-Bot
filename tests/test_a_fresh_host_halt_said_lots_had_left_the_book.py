"""Build group DATA-HOUSEKEEPING, item 4 / N2 (G-V1-FOLLOW): the sentence a fresh host's halt
carries.

The G-V1 verifier reinstated one defect that no test failed on (mutation M12):
``_desk_broker`` handing ``StrandedBookBroker`` ``no_venue=False``. The desk still halted, the
remedy and "Webull paper only" were still in the reason, but the middle sentence read "The lots
held at webull have left the book since this process started" instead of "No Webull adapter
is running in this process". On a fresh host no lot ever existed: that sentence tells the
operator something false at the moment they are deciding what to do.

The broker is the one ``build`` makes over a fresh store, read the way the dashboard and the
engine read it (``last_health.detail``), not the ``StrandedBook`` that ``_desk_broker`` builds
for its boot log line: the broker recomputes its reading on every cycle from its own flag.

No network, nothing that can place an order.
"""
from __future__ import annotations

import pytest

import tbot.app as tbot_app
from tbot.app import StrandedBookBroker, build

NO_ADAPTER = "No Webull adapter is running"
LEFT_THE_BOOK = "have left the book"


@pytest.fixture(autouse=True)
def _production_default_desk(monkeypatch):
    """The suite-wide opt-in puts a simulator on temporary stores; a fresh host in production
    has none (``_TEST_ONLY_SIMULATED_DESK`` is False)."""
    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", False)


def test_a_fresh_host_halt_said_lots_had_left_the_book(tmp_path):
    """A store that has never held a lot or recorded a fill, no venue armed: the halting
    broker says no adapter is running, and does not claim anything left the book."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        broker = app.engine.broker
        assert type(broker) is StrandedBookBroker
        assert broker.no_venue is True

        detail = broker.last_health.detail

        assert NO_ADAPTER in detail, detail
        assert LEFT_THE_BOOK not in detail, detail
        assert broker.health().detail == detail      # the other reader sees the same words
        assert broker.last_health.connected is False
    finally:
        app.close()


def test_a_halting_broker_told_it_has_no_venue_said_something_else(tmp_path):
    """The flag itself, one level down: ``_desk_broker`` is what sets it. A desk chosen with
    nothing to explain the halt (flat book, no ledger evidence, no unreadable ledger) is the
    no-venue desk, and its reading names the missing adapter."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        chosen = tbot_app._desk_broker(app.engine.portfolio, corrected_marks=lambda: {})

        assert type(chosen) is StrandedBookBroker and chosen.no_venue is True
        assert NO_ADAPTER in chosen.last_health.detail
        assert LEFT_THE_BOOK not in chosen.last_health.detail
    finally:
        app.close()
