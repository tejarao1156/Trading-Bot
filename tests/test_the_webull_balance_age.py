"""A18-UI: the venue panel's balance age was the age of the CHECK, not of the balance.

``VenueStatus.checked_at`` is stamped fresh on every cycle, but the balance behind it is
reused for up to ``_BALANCE_REFRESH_S`` (300 s) because nothing decides on it. The panel
served ``broker_balance_as_of = checked_at``, so a figure five minutes old read as current
(``tbot.broker.base.VenueHealth.balance_at`` documents the same trap on the reading side).

``VenueStatus.balance_at`` now carries the balance's own fetch time. Its WRITER is
``Application._venue_status`` in ``src/tbot/app.py``, which is outside this build group's
files and does not set it yet: until it does the field is ``None`` and the panel says the
age is unknown instead of showing the check time. That is the honest state of the pipe, and
``test_the_webull_endpoint_never_served_the_balances_own_age`` keeps the reader half in place.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from fastapi.testclient import TestClient

from tbot.web.api import BALANCE_STALE_S, DashboardState, VenueStatus, create_app
from tests.page_harness import js, run_page


def _served(status: VenueStatus | None) -> dict:
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True},
                           venue_status=status)
    return TestClient(create_app(state)).get("/api/webull").json()


def _status(**kw) -> VenueStatus:
    base = dict(venue="webull", connected=True, checked_at=dt.datetime.now(dt.UTC),
                detail="account endpoint answered", balance=1_000_000.0)
    base.update(kw)
    return VenueStatus(**base)


def _rendered(body: dict, tmp_path) -> str:
    return run_page(f"""
      renderWebull({js(body)});
      __out=__els['webullbroker'].innerHTML;
    """, tmp_path=tmp_path)


def test_the_balance_age_was_the_check_time():
    """checked_at = now, balance fetched four minutes earlier: the balance is ~240 s old."""
    now = dt.datetime.now(dt.UTC)
    body = _served(_status(checked_at=now, balance_at=now - dt.timedelta(minutes=4)))
    assert 230 <= body["broker_balance_age_s"] <= 260, body["broker_balance_age_s"]
    assert body["checked_age_s"] < 30, "the check itself is fresh; only the balance is not"
    assert body["broker_balance_at"] == (now - dt.timedelta(minutes=4)).isoformat()
    # The old key keeps its name and now carries the balance's own instant, never the check's.
    assert body["broker_balance_as_of"] == body["broker_balance_at"]
    assert body["broker_balance_as_of"] != body["checked_at"]


def test_a_balance_with_no_stamp_was_shown_as_fresh(tmp_path):
    """A balance with no fetch time is unknown-age: not 0 s, not the check time."""
    body = _served(_status(balance_at=None))
    assert body["broker_balance"] == 1_000_000.0
    assert body["broker_balance_age_s"] is None
    assert body["broker_balance_at"] is None
    assert body["broker_balance_as_of"] is None, "the check time stood in for the balance's"
    assert body["broker_balance_stale"] is None, "an unknown age is not 'fresh' and not 'stale'"
    text = _rendered(body, tmp_path)
    assert "age unknown" in text
    assert "the venue did not say when this balance was fetched" in text
    assert "as of" not in text, "the page printed a time for a balance with no stamp"


def test_a_naive_balance_stamp_was_guessed_into_a_zone():
    """A naive datetime is an error, not a default-to-UTC: its age is unknown."""
    naive = dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(minutes=4)
    body = _served(_status(balance_at=naive))
    assert body["broker_balance_at"] is None and body["broker_balance_age_s"] is None
    assert body["broker_balance_stale"] is None


def test_the_webull_endpoint_never_served_the_balances_own_age():
    """The keys exist in every state, including a venue nobody has checked."""
    for status in (_status(balance_at=dt.datetime.now(dt.UTC)), _status(), None):
        body = _served(status)
        for key in ("broker_balance_at", "broker_balance_age_s", "broker_balance_as_of",
                    "broker_balance_stale"):
            assert key in body, f"{key} missing for status {status!r}"
    nobody = _served(None)
    assert nobody["broker_balance"] is None and nobody["broker_balance_age_s"] is None


def test_a_stale_balance_was_not_marked_stale(tmp_path):
    """Three refresh gates (900 s): twenty minutes old is stale, four minutes is not."""
    assert BALANCE_STALE_S == 900.0
    now = dt.datetime.now(dt.UTC)
    old = _served(_status(balance_at=now - dt.timedelta(minutes=20)))
    assert old["broker_balance_stale"] is True
    assert old["broker_balance_age_s"] > 1_100
    fresh = _served(_status(balance_at=now - dt.timedelta(minutes=4)))
    assert fresh["broker_balance_stale"] is False
    text = _rendered(old, tmp_path)
    assert "stale" in text and "20 min old" in text, text
    assert "stale" not in _rendered(fresh, tmp_path)


def test_a_balance_that_was_not_reported_got_an_age(tmp_path):
    """No balance is not zero and has no age to be stale: the box says so and nothing else."""
    body = _served(_status(balance=None, balance_at=None))
    assert body["broker_balance"] is None and body["broker_balance_stale"] is None
    text = _rendered(body, tmp_path)
    assert "not reported" in text and "age unknown" not in text


def test_a_new_venue_status_field_shifted_a_positional_argument():
    """``balance_at`` is the LAST field: the engine reads ``venue_status.remote`` (app.py), and
    any construction by position must keep meaning what it meant."""
    names = [f.name for f in dataclasses.fields(VenueStatus)]
    assert names[:7] == ["venue", "connected", "checked_at", "detail", "balance", "account",
                         "remote"], names
    assert names[-1] == "balance_at", names
    at = dt.datetime(2026, 10, 2, 15, 0, tzinfo=dt.UTC)
    status = VenueStatus("webull", True, at, "ok", 12.5, "ACCT-1", True)
    assert status.remote is True and status.connected is True and status.checked_at == at
    assert status.venue == "webull" and status.balance == 12.5 and status.account == "ACCT-1"
    assert status.balance_at is None, "an unset balance time must be unknown, not a default"
