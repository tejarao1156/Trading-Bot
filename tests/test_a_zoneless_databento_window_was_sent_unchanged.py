"""A zone-less start or end was priced and bought exactly as typed.

``timeseries_params`` passed a string through untouched and called
``.isoformat()`` on a naive datetime, so ``2026-09-21T09:30`` -- an Eastern
session open to whoever typed it -- reached ``get_cost`` and the billable
``get_range`` with no offset at all, and the vendor chose the zone. Found by
the blind audit (REST survivor 33). How Databento reads a zone-less stamp was
not verified live, because verifying it bills; it does not matter, because a
naive time is an error here, not a default.

The live ledger shows the shape (read-only, 2026-09-23): six purchases, every
one with ``start_at`` like ``2026-09-16T13:30`` and no zone.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import httpx
import pytest

from tbot.data.databento import DatabentoClient, timeseries_params
from tbot.storage.db import connect, migrate

ET = ZoneInfo("America/New_York")
Q = ("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m")


def test_a_naive_datetime_window_was_sent_without_a_zone():
    with pytest.raises(ValueError, match="zone"):
        timeseries_params(*Q, dt.datetime(2026, 9, 21, 9, 30),
                          dt.datetime(2026, 9, 21, 16, 0))


def test_a_zoneless_time_string_from_the_cli_was_sent_unchanged():
    with pytest.raises(ValueError, match="zone"):
        timeseries_params(*Q, "2026-09-17T09:30", "2026-09-17T16:00:00+00:00")
    with pytest.raises(ValueError, match="zone"):
        timeseries_params(*Q, "2026-09-17T13:30:00Z", "2026-09-17 20:00")


def test_an_eastern_session_is_sent_as_the_same_instant_in_utc():
    """Requirement zero: an aware window is accepted and keeps its meaning."""
    p = timeseries_params(*Q, dt.datetime(2026, 9, 21, 9, 30, tzinfo=ET),
                          dt.datetime(2026, 9, 21, 16, 0, tzinfo=ET))
    assert p["start"] == "2026-09-21T13:30:00+00:00"
    assert p["end"] == "2026-09-21T20:00:00+00:00"


def test_a_string_carrying_its_zone_is_accepted():
    """Requirement zero: the CLI's own tests and a careful operator write ``Z``."""
    p = timeseries_params(*Q, "2026-09-18T13:30:00Z", "2026-09-18T16:00-04:00")
    assert p["start"] == "2026-09-18T13:30:00+00:00"
    assert p["end"] == "2026-09-18T20:00:00+00:00"


def test_a_bare_date_is_a_calendar_day_and_passes_unchanged():
    """A date names a day, not an instant, and carries no hour to misplace."""
    p = timeseries_params(*Q, "2026-09-11", "2026-09-17")
    assert (p["start"], p["end"]) == ("2026-09-11", "2026-09-17")


def test_a_zoneless_window_is_refused_before_anything_is_priced(tmp_path):
    """The refusal must come before ``get_cost``, never after the purchase."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    calls: list[str] = []

    def fake_get(endpoint, params):                  # pragma: no cover
        calls.append(endpoint)
        return httpx.Response(200, json=0.0,
                              request=httpx.Request("GET", "https://x"))

    client = DatabentoClient(conn, budget_usd=10.0, key="db-test")
    client._get = fake_get
    with pytest.raises(ValueError):
        client.billable("timeseries.get_range",
                        **timeseries_params(*Q, "2026-09-17T09:30",
                                            "2026-09-17T16:00"))
    assert calls == []
    n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
    assert n == 0
    conn.close()
