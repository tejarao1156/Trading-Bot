"""The chain chip was red "dead" between fetches, with a fresh chain (UI-7, IS-1).

``floored = age_at_least_s > data_age_s + 1`` painted the chip dead and said "the
market has been shut since the last close". In session the floor is the claim
PLUS the time since the last fetch, so it exceeds the claim by the length of the
gap between two fetches -- and the chip was red on every refresh from 09:33 to
09:47 ET with a fresh chain.

`/api/market` now says WHY the age is what it is (``age_reason``): as fetched,
held since the last fetch, or market shut since the last close. Only the last is
a frozen market; only a chain past the bot's own limit is red.
"""
import dataclasses
import datetime as dt

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.market_calendar import ET
from tbot.web.api import DashboardState, _age_reason, create_app
from tests.test_dashboard_render import _node_eval


def _chip(payload: str) -> dict:
    return _node_eval(["chainChip", "ago"], f"chainChip({payload})")


def test_chain_chip_is_not_dead_between_cycles_while_the_market_is_open():
    chip = _chip('{available:true,stale:false,data_age_s:3.8,age_at_least_s:13.9,'
                 'age_is_measured:true,age_reason:"held since the last fetch"}')
    assert chip["cls"] != "dead", "a fresh chain between two fetches is red"
    assert chip["cls"] == "live"
    assert "shut" not in chip["title"], "the title still says the market is shut"
    assert "held since the last fetch" in chip["title"]
    # Not stale, not floored beyond the claim: also calm.
    assert _chip('{available:true,stale:false,data_age_s:2,age_at_least_s:2,'
                 'age_is_measured:true,age_reason:"as fetched"}')["cls"] == "live"


def test_a_chain_frozen_since_the_close_is_still_red():
    """The binding counter-case, and the original bug: at 22:21 ET with a chain
    frozen since the 16:00 close (`stale: true`) the chip stays RED."""
    for reason in ("market shut since the last close", "held since the last fetch",
                   "as fetched", None):
        extra = "" if reason is None else f',age_reason:"{reason}"'
        chip = _chip('{available:true,stale:true,data_age_s:900,age_at_least_s:23100,'
                     'age_is_measured:false,assumed_delay_s:900' + extra + '}')
        assert chip["cls"] == "dead", f"a stale chain ({reason}) is not visibly stale"
        assert "STALE" in chip["text"]


def test_a_market_that_shut_but_is_not_past_the_limit_is_amber_and_says_shut():
    chip = _chip('{available:true,stale:false,data_age_s:900,age_at_least_s:1100,'
                 'age_is_measured:false,assumed_delay_s:900,'
                 'age_reason:"market shut since the last close"}')
    assert chip["cls"] == "warn"
    assert "shut" in chip["title"]


def test_an_old_process_payload_kept_the_old_chip_rule():
    """No `age_reason` (a process older than UI-7): the OLD rule, unchanged --
    red when floored, with "shut" in the title. This is what keeps the pinned
    `test_the_chain_chip_shows_the_floor_and_not_the_vendors_fifteen_minutes`
    green without an edit, and what a page merged before its restart shows."""
    chip = _chip('{available:true,stale:false,data_age_s:900,age_is_measured:false,'
                 'assumed_delay_s:900,age_at_least_s:23100}')
    assert chip["cls"] == "dead" and "shut" in chip["title"]
    assert _chip('{available:true,stale:false,data_age_s:45,age_at_least_s:45,'
                 'age_is_measured:true}')["cls"] == "live"


def test_the_reason_is_decided_from_the_same_three_numbers_as_the_floor(snapshot):
    ingest = dt.datetime(2026, 9, 3, 22, 21, 0, tzinfo=dt.UTC)     # 18:21 ET, after the close
    # An UNMEASURED claim (900 s assumed, no publisher stamp): the only kind the
    # calendar's floor applies to.
    fresh = dataclasses.replace(snapshot, ingest_ts=ingest, snapshot_ts=ingest,
                                publisher_stamped=False, assumed_delay_s=900.0)
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0,
                                "max_chain_staleness_s": 1200}, snapshot=fresh)
    client = TestClient(create_app(st))
    client.get("/api/market")                # warm every lazy import outside the clock
    # Just fetched, after the close, unmeasured: the calendar's floor is what
    # makes it old -- the market really did shut.
    with freeze_time(ingest):
        body = client.get("/api/market").json()
    assert body["age_reason"] == "market shut since the last close"
    assert body["age_at_least_s"] > body["data_age_s"] + 1
    # In session, held for half a minute: the floor is just the claim plus the hold.
    struck = dt.datetime(2026, 9, 3, 14, 30, 0, tzinfo=dt.UTC)          # 10:30 ET
    in_session = dataclasses.replace(
        snapshot, ingest_ts=struck, snapshot_ts=struck,
        publisher_stamped=False, assumed_delay_s=900.0)
    st.snapshot = in_session
    with freeze_time(dt.datetime(2026, 9, 3, 14, 30, 30, tzinfo=dt.UTC)):
        body = client.get("/api/market").json()
    assert body["age_reason"] == "held since the last fetch", body
    assert body["age_at_least_s"] == body["data_age_s"] + 30.0
    # Fetched this instant, in session: nothing beyond the claim.
    with freeze_time(dt.datetime(2026, 9, 3, 14, 30, 0, tzinfo=dt.UTC)):
        body = client.get("/api/market").json()
    assert body["age_reason"] == "as fetched"


def test_age_reason_is_none_rather_than_a_guess_when_there_is_no_claim():
    snap = dataclasses.make_dataclass("S", ["data_age_s", "ingest_ts"])(None, None)
    now = dt.datetime(2026, 9, 3, 14, 30, tzinfo=ET)
    assert _age_reason(snap, now, 10.0) is None
    assert _age_reason(None, now, 10.0) is None
    ok = dataclasses.make_dataclass("S", ["data_age_s", "ingest_ts"])(3.0, now)
    assert _age_reason(ok, now, None) is None
