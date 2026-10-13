"""A venue error carried the brokerage account id onto a public page.

``_masked_account`` exists because serving the account id in full "turned a
leaked dashboard URL into a leaked brokerage account identifier". It is applied
at one site (``broker_balance_account``). Three other fields carry the venue's
own exception text, and the Webull SDK puts the account id in the *query
string* of the read calls (``.../open-orders/list?account_id=<id>``), which
``requests`` then prints into a ``ConnectionError`` inside the reconcile stage:

* ``/api/cycles``   -- ``errors`` and ``notes``  (``result.errors``)
* ``/api/refusals`` -- ``rules[].detail`` and ``recent[].detail``  (the
  ``rejection`` table, which is permanent, so one occurrence is served for good)
* ``/api/webull``   -- ``detail``  (``VenueStatus.detail``, the health probe)

None of the 29 live endpoints served an id-shaped value on 13 Oct 2026; the
window is narrow (a probe that answered and a reconcile that then fails at
connection level in the same cycle). It is closed at the serving boundary and
not at the producers, so the stored record is unchanged and ``_refusal_code``
still classifies on the untouched prefix.

The id below is synthetic.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tbot.web.api import DashboardState, VenueStatus, create_app

ACCOUNT = "ACCTSYNTH0123456789ABCDEF0"
"""26 alphanumerics, the length the live (masked) account id has."""
assert len(ACCOUNT) == 26

NOW = dt.datetime(2026, 10, 9, 11, 0, tzinfo=ET)
OCC = "TSLA261016C00380000"

URL_ERROR = (
    "reconcile: BrokerError: HTTPSConnectionPool(host='api.sandbox.webull.com', "
    "port=443): Max retries exceeded with url: "
    f"/trading/orders/open-orders/list?account_id={ACCOUNT} "
    "(Caused by NewConnectionError('Failed to establish a new connection'))")
CLIPPED = ("VENUE HALTED: list_order_open failed: HTTPSConnectionPool(host="
           f"'api.sandbox.webull.com'): .../open-orders/list?account_id={ACCOUNT[:11]}…")
BARE = f"reconcile: BrokerError: venue refused account {ACCOUNT} for this call"


def _param_value_present(body: str) -> bool:
    """An ``account_id=`` (or ``accountId":``) followed by a value."""
    return re.search(r"account[_-]?id[\"']?\s*[=:]\s*[\"']?(?!<account>)[A-Za-z0-9]",
                     body, re.I) is not None


def _state(tmp_path, *, account: str | None = ACCOUNT) -> DashboardState:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    for minute, (code, detail) in enumerate([
            ("STAGE_ERROR", URL_ERROR),
            ("VENUE_HALT", CLIPPED),
            ("NO_CANDIDATE", BARE),
            ("R7_BUDGET", f"{OCC} costs $412.00 against a $250.00 cap")]):
        assert record_rejection(conn, as_of=NOW + dt.timedelta(minutes=minute),
                                rule_code=code, detail=detail)
    status = VenueStatus(venue="webull", connected=False, checked_at=NOW,
                         detail=CLIPPED, account=account)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0},
                           conn=conn, venue_status=status)
    state.record_cycle(CycleResult(
        at=NOW, level=Level.L4_FULL, market_open=True,
        errors=[URL_ERROR, BARE,
                # a normal note that happens to carry the text: it is served in
                # the other list and must be scrubbed there too
                f"inside the session-end flatten window; no new positions "
                f"(last venue read: account_id={ACCOUNT})"]))
    return state


@pytest.fixture()
def bodies(tmp_path):
    state = _state(tmp_path)
    client = TestClient(create_app(state))
    out = {path: client.get(path) for path in
           ("/api/cycles", "/api/refusals", "/api/webull")}
    for path, response in out.items():
        assert response.status_code == 200, path
    try:
        yield out
    finally:
        state.conn.close()


@pytest.mark.parametrize("path", ["/api/cycles", "/api/refusals", "/api/webull"])
def test_a_venue_error_carrying_the_account_id_is_served_with_it_removed(
        bodies, path):
    body = bodies[path].text
    assert ACCOUNT not in body, f"{path} served the whole account id"
    assert ACCOUNT[:11] not in body, f"{path} served a prefix of the account id"
    assert not _param_value_present(body), f"{path}: {body[:400]}"
    assert "<account>" in body, f"{path} dropped the text instead of marking it"


def test_the_scrub_leaves_the_prefix_and_everything_else_the_panel_needs(bodies):
    """``_refusal_code`` files a refusal by its prefix: it must survive."""
    errors = bodies["/api/cycles"].json()[0]["errors"]
    assert errors[0].startswith("reconcile: BrokerError: HTTPSConnectionPool("), errors
    assert "Max retries exceeded" in errors[0] and "api.sandbox.webull.com" in errors[0]
    assert errors[1].startswith("reconcile: BrokerError: venue refused account "), errors

    notes = bodies["/api/cycles"].json()[0]["notes"]
    assert len(notes) == 1 and notes[0].startswith("inside the session-end flatten window")

    refusals = bodies["/api/refusals"].json()
    by_rule = {r["rule_code"]: r["detail"] for r in refusals["rules"]}
    assert by_rule["STAGE_ERROR"].startswith("reconcile: BrokerError: ")
    assert by_rule["VENUE_HALT"].startswith("VENUE HALTED: ")
    # An option symbol is not an account id and must reach the page intact.
    assert by_rule["R7_BUDGET"] == f"{OCC} costs $412.00 against a $250.00 cap"
    assert {r["rule_code"] for r in refusals["recent"]} == set(by_rule)

    venue = bodies["/api/webull"].json()
    assert venue["detail"].startswith("VENUE HALTED: list_order_open failed")
    assert venue["connection"] == "disconnected"


def test_the_account_id_is_removed_when_the_dashboard_does_not_know_it(tmp_path):
    """No ``VenueStatus.account`` published yet: the parameter name still gives
    the value away, and so does a bare long identifier of the same shape."""
    state = _state(tmp_path, account=None)
    try:
        client = TestClient(create_app(state))
        for path in ("/api/cycles", "/api/refusals", "/api/webull"):
            body = client.get(path).text
            assert ACCOUNT not in body and ACCOUNT[:11] not in body, path
            assert not _param_value_present(body), path
    finally:
        state.conn.close()
