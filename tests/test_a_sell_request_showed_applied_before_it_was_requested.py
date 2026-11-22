"""PAPER-3 / M-9 (9a), the Sell request's stamp (P21 wave 2, 21 Nov 2026).

``Application._resolve_manual_close_requests`` marked a request ``applied`` with ``applied_at=at``, the
instant the CYCLE began. A click that lands after the cycle started (the fast lane sees it within about a
second, so this is the usual case) is then "applied" before it was "requested": ``manual_close_request``
id 5 on 19 Nov read requested 19:41:11.367 and applied 19:41:10.900, and the page computed a delay from
two instants that cannot be subtracted. ``applied_at`` is now the instant the resolution RAN (the wall
clock), never earlier than the cycle's start and never earlier than the request. It is still not the
sale's instant (the fill's own time is in the ``fill`` row and is what ``/api/account`` serves).
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_manual_close_application_wiring import AT, OCC, _quiet_app, _with_open_position

import tbot.app as app_mod
from tbot.storage.manual_close import insert_request, load_requests


@pytest.fixture()
def app(tmp_path):
    a = _quiet_app(tmp_path)
    _with_open_position(a)
    yield a
    a.close()


def _wall_at(monkeypatch, instant: dt.datetime) -> None:
    monkeypatch.setattr(app_mod, "_tail_wall", lambda: instant.timestamp())


def _applied(app) -> dt.datetime:
    stored = load_requests(app.conn)[0]
    assert stored.status == "applied"
    return dt.datetime.fromisoformat(stored.applied_at)


def test_a_sell_request_showed_applied_before_it_was_requested(app, monkeypatch):
    """The 19 Nov shape: the click is 467 ms into the cycle; the resolution runs 14 s in."""
    requested = AT + dt.timedelta(milliseconds=467)
    insert_request(app.conn, occ_symbol=OCC, requested_at=requested)
    _wall_at(monkeypatch, AT + dt.timedelta(seconds=14))

    app._resolve_manual_close_requests(AT, {OCC})

    applied = _applied(app)
    stored = load_requests(app.conn)[0]
    assert applied >= dt.datetime.fromisoformat(stored.requested_at), (
        f"applied {applied} before it was requested {stored.requested_at}")
    assert applied == AT + dt.timedelta(seconds=14), "applied_at is not the instant the resolution ran"


def test_applied_at_was_never_earlier_than_the_cycle_start(app, monkeypatch):
    """A wall clock behind the cycle's (skew, a test): the cycle's own start is the floor."""
    insert_request(app.conn, occ_symbol=OCC, requested_at=AT - dt.timedelta(seconds=30))
    _wall_at(monkeypatch, AT - dt.timedelta(seconds=5))
    app._resolve_manual_close_requests(AT, {OCC})
    assert _applied(app) == AT


def test_applied_at_was_never_earlier_than_the_request_itself(app, monkeypatch):
    """A click stamped later than both clocks (the page's clock ahead): the request is the floor."""
    requested = AT + dt.timedelta(seconds=40)
    insert_request(app.conn, occ_symbol=OCC, requested_at=requested)
    _wall_at(monkeypatch, AT + dt.timedelta(seconds=14))
    app._resolve_manual_close_requests(AT, {OCC})
    assert _applied(app) == requested


def test_a_wall_clock_that_failed_fell_back_to_the_cycle_clock(app, monkeypatch):
    """Never raises into the cycle: a clock that cannot be read leaves the old behaviour."""
    insert_request(app.conn, occ_symbol=OCC, requested_at=AT)

    def boom():
        raise OSError("no clock")

    monkeypatch.setattr(app_mod, "_tail_wall", boom)
    app._resolve_manual_close_requests(AT, {OCC})
    assert _applied(app) == AT
