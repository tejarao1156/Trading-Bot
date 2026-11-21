"""The Databento spend ledger kept the window of 24 of 125 requests with no zone (DATA-9).

The gap hunt of 20 Nov 2026 read `databento_spend.start_at` and `end_at`: ids 1-6 are
`2026-09-16T13:30` (a time, no offset: bought before `timeseries_params` refused such a window),
ids 44-61 are `2018-09-04` (bare calendar days, which `timeseries_params` still passes through to
the vendor as typed), ids 123-125 carry `+00:00`. CLAUDE.md section 1: "Every timestamp is
timezone-aware. A naive datetime is an error, not a default-to-UTC." The table is the record of what
was bought, and the zone of 24 windows was not written down.

What is fixed is what the LEDGER writes. The request itself is untouched (the vendor still receives
a bare date as typed, because the request's fingerprint names the cache file, and changing it would
re-buy every cached download). The ledger records a window as the vendor read it: the vendor reads an
unmarked time as UTC (its own documentation: "Assumes UTC as timezone unless otherwise specified"),
so a bare day is recorded as that day's UTC midnight and an unmarked time as the same time in UTC,
both with the offset spelled out. That is a record of the vendor's reading, not a zone chosen for the
typist, and it is not a check of what the 24 old rows were typed as.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import httpx
import pytest

from tbot.data.databento import FREE_ENDPOINTS, DatabentoClient, timeseries_params
from tbot.storage.db import connect, migrate

ET = ZoneInfo("America/New_York")
Q = ("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m")


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Door:
    def __init__(self, cost=1.0):
        self.cost = cost
        self.sent: list[dict] = []

    def __call__(self, endpoint, params):
        req = httpx.Request("GET", f"https://hist.databento.com/v0/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=self.cost, request=req)
        if endpoint in FREE_ENDPOINTS:
            return httpx.Response(200, json=[], request=req)
        self.sent.append(dict(params))
        return httpx.Response(200, content=b"x" * 10, request=req)


def _client(conn, door, *, budget=10.0):
    c = DatabentoClient(conn, budget_usd=budget, key="db-test")
    c._get = door
    return c


def _windows(conn):
    return [(r["start_at"], r["end_at"], r["state"]) for r in conn.execute(
        "SELECT start_at, end_at, state FROM databento_spend ORDER BY id")]


def _aware(text: str) -> bool:
    when = dt.datetime.fromisoformat(text)
    return when.tzinfo is not None and when.utcoffset() == dt.timedelta(0)


def test_a_databento_window_was_stored_without_a_zone(conn):
    door = _Door()
    c = _client(conn, door)
    c.billable("timeseries.get_range", **timeseries_params(*Q, "2026-09-11", "2026-09-17"))
    c.billable("timeseries.get_range", **timeseries_params(
        *Q, dt.datetime(2026, 9, 21, 9, 30, tzinfo=ET), dt.datetime(2026, 9, 21, 16, 0, tzinfo=ET)))

    rows = _windows(conn)

    assert rows == [("2026-09-11T00:00:00+00:00", "2026-09-17T00:00:00+00:00", "SETTLED"),
                    ("2026-09-21T13:30:00+00:00", "2026-09-21T20:00:00+00:00", "SETTLED")]
    assert all(_aware(s) and _aware(e) for s, e, _ in rows)


def test_a_window_with_a_time_and_no_offset_was_stored_as_typed(conn):
    """The call that bypasses `timeseries_params` (the six purchases of 16-18 Sep were this)."""
    c = _client(conn, _Door())
    c.billable("timeseries.get_range", dataset="OPRA.PILLAR", symbols="TSLA.OPT",
               schema="cbbo-1m", start="2026-09-16T13:30", end="2026-09-16T13:42",
               stype_in="parent")

    assert _windows(conn) == [("2026-09-16T13:30:00+00:00", "2026-09-16T13:42:00+00:00",
                               "SETTLED")]


def test_a_refused_request_was_stored_without_a_zone_too(conn):
    c = _client(conn, _Door(cost=50.0), budget=10.0)
    with pytest.raises(Exception, match="refusing"):
        c.billable("timeseries.get_range", **timeseries_params(*Q, "2026-09-11", "2026-09-17"))

    assert _windows(conn) == [("2026-09-11T00:00:00+00:00", "2026-09-17T00:00:00+00:00",
                               "REFUSED")]


def test_a_window_nobody_can_read_was_invented(conn):
    """Unknown is not zero: text that is not a time is stored as it came, not as a date."""
    c = _client(conn, _Door())
    c.billable("timeseries.get_range", dataset="OPRA.PILLAR", symbols="TSLA.OPT",
               schema="cbbo-1m", start="yesterday", end="2026-09-17", stype_in="parent")

    start, end, _ = _windows(conn)[0]
    assert start == "yesterday" and end == "2026-09-17T00:00:00+00:00"


def test_the_ledger_fix_changed_the_request_sent_to_the_vendor(conn):
    """What is sent, and so the cache key, is exactly what the caller built."""
    door = _Door()
    c = _client(conn, door)
    params = timeseries_params(*Q, "2026-09-11", "2026-09-17")
    c.billable("timeseries.get_range", **params)

    assert door.sent == [params]
    assert door.sent[0]["start"] == "2026-09-11" and door.sent[0]["end"] == "2026-09-17"


def test_the_databento_wording_claimed_the_old_rows_were_utc():
    """Review D11 (20 Nov 2026): "the 24 old rows are UTC" is an inference from the vendor's
    documentation, not a check of what was typed, and the ledger helper records a window "as the
    vendor read it" -- it does not decide a zone for the typist (CLAUDE.md section 1: a naive
    datetime is an error, not a default). The words say what is known and no more."""
    from tbot.data.databento import _ledger_stamp

    doc = " ".join(_ledger_stamp.__doc__.split())
    assert "they are UTC" not in doc and "applies to them too" not in doc
    assert "as the vendor read it" in doc
    assert "not verified" in doc
    module = " ".join(__doc__.split())
    assert "was a matter of guessing" not in module
