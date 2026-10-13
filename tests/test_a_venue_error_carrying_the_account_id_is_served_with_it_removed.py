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


def _state(tmp_path, *, account: str | None = ACCOUNT,
           extra: tuple[tuple[str, str], ...] = ()) -> DashboardState:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    for minute, (code, detail) in enumerate([
            ("STAGE_ERROR", URL_ERROR),
            ("VENUE_HALT", CLIPPED),
            ("NO_CANDIDATE", BARE),
            ("R7_BUDGET", f"{OCC} costs $412.00 against a $250.00 cap"),
            *extra]):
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


# ---------------------------------------------------------------- the halt banner
HALT_DETAIL = (
    "the venue did not answer: ConnectionError: HTTPSConnectionPool("
    "host='api.sandbox.webull.com', port=443): Max retries exceeded with url: "
    f"/trading/orders/open-orders/list?account_id={ACCOUNT} "
    "(Caused by NewConnectionError('Failed to establish a new connection'))")


@pytest.mark.parametrize("basis", ["reading", "cycle"])
@pytest.mark.parametrize("account", [ACCOUNT, None], ids=["known", "unknown"])
def test_a_venue_halt_reason_carrying_the_account_id_is_served_with_it_removed(
        basis, account):
    """``halt_reason`` is the venue-halt banner's text, and it is the probe text.

    ``_venue_halt`` fills it from ``VenueStatus.detail`` when the venue is
    remote and not connected (basis ``reading``) or from the engine's own
    ``CycleResult.venue_halt`` (basis ``cycle``) -- exactly the condition under
    which the text carries a URL. ``detail`` beside it was scrubbed; this field
    was not, and the first version of the scrub's test built its status with
    ``remote=False`` so the field was never populated in it.
    """
    status = VenueStatus(venue="webull", connected=False, remote=True,
                         checked_at=NOW, detail=HALT_DETAIL, account=account)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0},
                           venue_status=status)
    if basis == "cycle":
        state.record_cycle(CycleResult(at=NOW, level=Level.L4_FULL, market_open=True,
                                       venue_halt=HALT_DETAIL))

    response = TestClient(create_app(state)).get("/api/webull")
    assert response.status_code == 200
    body = response.json()
    assert body["halted"] is True and body["halt_basis"] == basis, body["halt_basis"]

    reason = body["halt_reason"]
    assert reason.startswith("the venue did not answer: ConnectionError: "), reason
    assert "Max retries exceeded" in reason and "api.sandbox.webull.com" in reason
    assert "<account>" in reason, reason
    # Every field of the panel, not just the two that were found: the whole body.
    assert ACCOUNT not in response.text, "the whole account id reached /api/webull"
    assert ACCOUNT[:11] not in response.text, "a prefix of it did"
    assert not _param_value_present(response.text), response.text[:400]


# ------------------------------------------------- the net when the id is unknown
LEGITIMATE = (
    OCC,                                          # 19 characters
    "ORD202610130042",                            # an order reference, 15
    "123e4567-e89b-12d3-a456-426614174000",       # a UUID: no unbroken run of 20
    "98765432109876543210123",                    # digits only, 23
    "tbot-TSLA261016C00380000-buy-1",             # hyphenated, runs of 19 and 3
)


def _scrub(text, account=None):
    from tbot.web.api import _without_account_id

    return _without_account_id(text, account)


@pytest.mark.parametrize("token", LEGITIMATE)
@pytest.mark.parametrize("account", [None, ACCOUNT], ids=["unknown", "known"])
def test_a_legitimate_token_survives_the_scrub_whether_or_not_the_id_is_known(
        token, account):
    """The net exists for an id nobody could name. A net cast at width 8 or 10
    would eat the option symbol the panel is about, in the state (account not
    yet published, or ``health()`` raised) where nothing is there to stop it."""
    text = f"submit: BrokerError: webull: order {token} was sent"
    assert _scrub(text, account) == text


def test_a_legitimate_token_survives_the_scrub_in_every_panel_when_the_id_is_unknown(
        tmp_path):
    state = _state(tmp_path, account=None, extra=(
        ("R3_SPREAD", "ORD202610130042 for " + OCC +
         " uuid 123e4567-e89b-12d3-a456-426614174000 id 98765432109876543210123"),))
    state.record_cycle(CycleResult(
        at=NOW + dt.timedelta(minutes=5), level=Level.L4_FULL, market_open=True,
        errors=[f"propose: ValueError: {OCC} ORD202610130042"]))
    try:
        client = TestClient(create_app(state))
        refusals = {r["rule_code"]: r["detail"]
                    for r in client.get("/api/refusals").json()["rules"]}
        assert refusals["R3_SPREAD"] == (
            "ORD202610130042 for " + OCC +
            " uuid 123e4567-e89b-12d3-a456-426614174000 id 98765432109876543210123")
        newest = client.get("/api/cycles").json()[0]
        assert newest["errors"] == [f"propose: ValueError: {OCC} ORD202610130042"]
    finally:
        state.conn.close()


def test_the_net_is_as_wide_as_the_id_when_known_and_twenty_when_it_is_not():
    """Both edges, so it can neither creep wider (eating tokens) nor narrower
    (leaking an id). The 20-character edge is a recorded cost, not a feature: a
    token of 20 or more letters and digits is replaced while the id is unknown,
    and a token exactly the id's width is replaced while it is known."""
    nineteen = "A1" * 9 + "B"
    twenty = "A1" * 10
    assert len(nineteen) == 19 and len(twenty) == 20
    assert _scrub(f"x {nineteen} y") == f"x {nineteen} y"
    assert _scrub(f"x {twenty} y") == "x <account> y"

    twenty_five, twenty_seven = "A1" * 12 + "B", "A1" * 13 + "B"
    assert len(twenty_five) == 25 and len(twenty_seven) == 27
    for kept in (twenty_five, twenty_seven):
        assert _scrub(f"x {kept} y", ACCOUNT) == f"x {kept} y"
    assert _scrub(f"x {ACCOUNT} y", ACCOUNT) == "x <account> y"
