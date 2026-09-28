"""A Webull book kept through an outage was shown at its ingest-time age forever.

F9 (DESIGN-webull-only-2026-09-27.md section 4.5): `_age_at_least_s` returned
`data_age_s` unchanged whenever `age_is_measured` was true, because
`market_calendar.age_at_least_s(claimed, now, measured=True)` returns the claim
untouched -- correct for a book fetched THIS cycle, where the claim and "how
old is it right now" are the same question.

It stopped being correct the day Webull became the only option-price source.
When Webull misses a cycle, `latest["chain"]` keeps the last book it fetched
and nothing refreshes `data_age_s`: a book struck at 09:30 claiming 3 seconds
old is still claiming 3 seconds old at 09:45, fifteen minutes into the outage,
because nothing about that field changes while it sits unrefreshed. Three
panels read the same adapter -- `/api/freshness`, `/api/market` and the band
panel `/api/confidence` -- and all three would go on calling a book minutes
into an outage "seconds old", exactly the "dashboard that looks fine while the
feed is dead" failure section 7 exists to prevent:

    "Stale data is always visibly stale. A dashboard that looks fine while the
     feed is dead is worse than one that is obviously broken."

The fix ages a retained book by how long this process has been holding it,
before the existing calendar floor is judged: `claimed = data_age_s +
max(0, now - ingest_ts)`. On a book fetched this cycle, `ingest_ts` is `now`,
so an ordinary trading cycle is unchanged -- see the "not into an outage"
control in each test below. Display only: the gates (R9, the router's ceiling)
do not read `_age_at_least_s` and this file does not touch them.
"""
import dataclasses
import datetime as dt

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.market_calendar import ET
from tbot.web.api import DashboardState, create_app

# 09:30 ET on an ordinary Webull cycle, and fifteen minutes later with no
# refresh in between -- the shape of an outage, not a single instant.
INGESTED = dt.datetime(2026, 9, 25, 9, 30, 0, tzinfo=ET)
FIFTEEN_MIN_LATER = INGESTED + dt.timedelta(minutes=15)
CLAIMED_AGE_S = 3.0
"""What a fresh Webull quote claims the instant it arrives (F19: p50 0.0s,
p90 0.81s; 3.0s is a realistic, slightly conservative stand-in)."""


class _WebullBook:
    """Stands in for a `ChainSnapshot` from the one real-time source: a
    vendor stamp (`age_is_measured` True), not an assumed delay."""
    data_age_s = CLAIMED_AGE_S
    age_is_measured = True
    assumed_delay_s = 0.0
    spot = 400.0
    underlying_last = None
    underlying_realtime = None
    correction_available = None
    correction_unavailable_reason = None

    def __init__(self, ingest_ts: dt.datetime):
        self.ingest_ts = ingest_ts


def _client_with_book(ingest_ts: dt.datetime) -> TestClient:
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0,
                                    "max_chain_staleness_s": 300})
    state.snapshot = _WebullBook(ingest_ts)
    return TestClient(create_app(state))


def test_a_webull_book_kept_through_an_outage_read_as_seconds_old():
    """The defect: fifteen minutes retained through an outage, read as 3s old.

    `/api/freshness`'s `book_age_at_least_s` must equal `data_age_s +
    (now - ingest_ts)` for a measured book -- not the bare, un-aged claim.
    """
    client = _client_with_book(INGESTED)

    with freeze_time(FIFTEEN_MIN_LATER):
        body = client.get("/api/freshness").json()

    elapsed = (FIFTEEN_MIN_LATER - INGESTED).total_seconds()
    expected = CLAIMED_AGE_S + elapsed
    served = body["book_age_at_least_s"]
    assert served == expected, (
        f"a Webull book ingested at {INGESTED.isoformat()} and still the only "
        f"book on the page fifteen minutes into an outage read {served}s old; "
        f"it must read data_age_s + (now - ingest_ts) = {expected:.0f}s old"
    )
    assert served > 900, (
        "fifteen minutes of an outage must not vanish from the age just "
        "because the book itself is age_is_measured"
    )

    # The control: fetched THIS cycle (ingest_ts == now), nothing is added.
    fresh_client = _client_with_book(FIFTEEN_MIN_LATER)
    with freeze_time(FIFTEEN_MIN_LATER):
        fresh_body = fresh_client.get("/api/freshness").json()
    assert fresh_body["book_age_at_least_s"] == CLAIMED_AGE_S, (
        "an ordinary cycle, not an outage, must go on reading its own claim"
    )


def test_a_panel_called_a_book_from_before_the_outage_tradeable(snapshot):
    """The defect from the reader's side: the band panel called a stale book
    tradeable because the age behind it never grew past ingest.

    The band panel's `too_old` -- served as `data_accuracy.past_staleness_bound`
    on `/api/confidence` -- must turn True once a RETAINED measured book is
    older than `max_chain_staleness_s`, exactly as it already does for an
    unmeasured (assumed-delay) one.
    """
    max_staleness_s = 300.0
    retained_later = INGESTED + dt.timedelta(seconds=max_staleness_s + 1)

    # A real chain, restamped as a Webull-style measured book: struck 3s
    # before it was ingested at 09:30, and never refreshed since.
    book = dataclasses.replace(
        snapshot, publisher_stamped=True, assumed_delay_s=0.0,
        snapshot_ts=INGESTED - dt.timedelta(seconds=CLAIMED_AGE_S),
        ingest_ts=INGESTED)

    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0,
                                    "max_chain_staleness_s": max_staleness_s})
    state.snapshot = book
    client = TestClient(create_app(state))

    with freeze_time(retained_later):
        body = client.get("/api/confidence").json()
    acc = body["data_accuracy"]

    elapsed = (retained_later - INGESTED).total_seconds()
    assert CLAIMED_AGE_S + elapsed > max_staleness_s, (
        "fixture is not actually past the staleness bound")
    assert acc["past_staleness_bound"] is True, (
        f"a book ingested at {INGESTED.isoformat()} and never refreshed since "
        f"read as {acc['age_at_least_s']}s old, {elapsed:.0f}s into an outage; "
        f"it must be past the {max_staleness_s:.0f}s staleness bound"
    )
    assert acc["tradeable"] is False, (
        "a book unrefreshed for longer than the staleness bound was still "
        "called tradeable"
    )

    # The control: the identical claim, freshly ingested, no outage.
    fresh_book = dataclasses.replace(
        snapshot, publisher_stamped=True, assumed_delay_s=0.0,
        snapshot_ts=retained_later - dt.timedelta(seconds=CLAIMED_AGE_S),
        ingest_ts=retained_later)
    fresh_state = DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0,
                "max_chain_staleness_s": max_staleness_s})
    fresh_state.snapshot = fresh_book
    fresh_client = TestClient(create_app(fresh_state))
    with freeze_time(retained_later):
        fresh_body = fresh_client.get("/api/confidence").json()
    assert fresh_body["data_accuracy"]["past_staleness_bound"] is False, (
        "a book fetched this cycle, not retained through an outage, was "
        "falsely flagged past the staleness bound"
    )
