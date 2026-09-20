"""NHTSA publishes days. The scorer measures hours. Neither may pretend.

``ReportReceivedDate`` is ``DD/MM/YYYY`` and carries no time at all. Day-first
is measured, not assumed: of the 28 Tesla campaign dates read on 2026-09-20, 20
have a first field above 12 and none has a second field above 12.

The recency term decays with age, so where inside a day the event is placed
decides its score. Placing it at midnight Eastern -- the earliest the date can
mean -- is the conservative reading, and the honest consequence is stated in
`_nhtsa_day` and asserted below: **a recall cannot clear the acting bar during
a session**, because at 09:30 Eastern a recall received today is already 9.5
hours old against a six-hour half-life. That is a property of the API, not of
the bot's caution, and the fix is a source that publishes a time -- not a
half-life chosen to make this one score.

The other half of this file is the silent-empty trap. ``?make=tesla`` alone,
and ``?make=tesla&modelYear=2026``, both answer **HTTP 400** with the body
``{"Count":0,"Message":"Results returned successfully","results":[]}``. A
success message inside a failure status is the worst shape absent data can
take, and 15 of the 28 vehicle combinations probed answered exactly that.
"""
import datetime as dt
import math

import pytest

from tbot.data.news import (
    HALF_LIFE_S,
    NHTSA_SOURCES,
    SYMBOL_SPECIFIC_SOURCES,
    TIER1,
    EventClass,
    TimestampPrecision,
    cluster_items,
    score_cluster,
)
from tbot.data.sources import (
    NEWS_SOURCES,
    NHTSA_VEHICLES,
    UnreadableBody,
    parse_nhtsa_recalls,
)

SPECS = {spec.name: spec for spec in NEWS_SOURCES}

RECALLS = b"""{"Count":2,"Message":"Results returned successfully","results":[
 {"Manufacturer":"Tesla, Inc.","NHTSACampaignNumber":"26V558000",
  "parkIt":false,"parkOutSide":false,"overTheAirUpdate":false,
  "ReportReceivedDate":"01/09/2026",
  "Component":"SUSPENSION:CRITICAL FASTENERS",
  "Summary":"Tesla, Inc. (Tesla) is recalling certain 2026 Model Y vehicles.",
  "ModelYear":"2026","Make":"TESLA","Model":"MODEL Y"},
 {"Manufacturer":"Tesla, Inc.","NHTSACampaignNumber":"25V735000",
  "parkIt":true,"parkOutSide":false,"overTheAirUpdate":false,
  "ReportReceivedDate":"28/10/2025","Component":"EXTERIOR LIGHTING",
  "Summary":"Tesla, Inc. (Tesla) is recalling certain 2024 Cybertruck vehicles.",
  "ModelYear":"2024","Make":"TESLA","Model":"CYBERTRUCK"}]}"""

SILENT_EMPTY = (b'{"Count":0,"Message":"Results returned successfully",'
                b'"results":[]}')


def test_a_recall_date_is_read_day_first():
    """``01/09/2026`` is 1 September, not 9 January, and the difference is 8 months."""
    items = {i.news_id: i for i in parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")}
    received = items["nhtsa:26V558000"].published_ts
    assert received.astimezone(dt.UTC).date() == dt.date(2026, 9, 1), (
        "read month-first this lands on 9 January and the recall looks eight "
        "months stale")


def test_a_recall_is_placed_at_the_earliest_instant_its_date_can_mean():
    """Midnight Eastern, because the conservative reading is the older one.

    Placing a day-precision event at the end of its day would make a recall
    received yesterday tradeable this morning on a timestamp nobody published.
    """
    from tbot.market_calendar import ET

    item = parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")[0]
    local = item.published_ts.astimezone(ET)
    assert (local.hour, local.minute, local.second) == (0, 0, 0)
    assert item.published_ts.tzinfo is not None, "a naive datetime is an error"
    assert item.ts_precision is TimestampPrecision.DAY, (
        "the API publishes no time; saying so is what stops a reader treating "
        "midnight as a measurement")


def test_a_recall_cannot_clear_the_acting_bar_inside_a_session():
    """Stated rather than engineered around, and asserted so it stays true.

    If this test starts failing because the RECALL half-life was lengthened,
    the half-life was changed to make a source score rather than because
    anything measured how long a recall moves the stock.
    """
    from tbot.market_calendar import ET

    item = parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")[0]
    received = item.published_ts
    open_bell = received.astimezone(ET).replace(hour=9, minute=30)
    cluster = cluster_items([item])[0]
    assert cluster.event_class is EventClass.RECALL
    score = score_cluster(cluster, open_bell.astimezone(dt.UTC), ceiling=1.0)
    assert score.confidence < 0.40, (
        f"a recall received this morning scores {score.confidence:.4f} at the "
        f"open; NHTSA publishes days and the scorer measures hours")

    # And the arithmetic behind it, so the number is not a coincidence.
    half_life = HALF_LIFE_S[EventClass.RECALL]
    assert score.d == pytest.approx(2.0 ** (-9.5 * 3600.0 / half_life), abs=1e-3)
    assert math.isclose(score.r, 0.95)


def test_the_silent_empty_envelope_is_never_read_as_a_successful_poll():
    """HTTP 400 carrying "Results returned successfully" and Count 0.

    The status is the only thing that separates this body from a real answer,
    and the message inside it argues the other way. 15 of the 28 vehicle
    combinations probed on 2026-09-20 answered exactly this, so a reader that
    trusts the envelope over the status would record more than half of them as
    healthy polls that found no recalls.

    Driven through the real poller rather than through the parser alone,
    because the parser cannot see a status code and the mistake is made where
    the two meet.
    """
    import httpx
    import respx

    from tbot.data.fetch import Fetcher
    from tbot.data.sources import _LAST_ITEMS, _PENDING, SourceSpec, fetch_news
    from tbot.ops.health import SourceRegistry

    _LAST_ITEMS.clear()
    _PENDING.clear()
    spec = SourceSpec("nhtsa_model_y", "https://nhtsa.test/recalls",
                      parse_nhtsa_recalls, expected_gap_s=19_094_400,
                      sparse=True, min_interval_s=0.0)
    registry = SourceRegistry()
    registry.register(spec.name, expected_gap_s=spec.expected_gap_s, sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    try:
        with respx.mock:
            respx.get(spec.url).mock(
                return_value=httpx.Response(400, content=SILENT_EMPTY))
            items, results = fetch_news(fetcher, [spec], now=dt.datetime(
                2026, 9, 20, 14, 0, tzinfo=dt.UTC), stage_deadline_s=5.0)
        assert items == []
        assert not results["nhtsa_model_y"].ok, (
            "a 400 carrying 'Results returned successfully' was read as an "
            "answer; absent data must never become a confident empty")
        assert registry.sources["nhtsa_model_y"].consecutive_failures == 1
    finally:
        fetcher.close()
        _LAST_ITEMS.clear()
        _PENDING.clear()


def test_a_success_envelope_with_no_results_is_refused_not_read_as_zero():
    """The assertion this file used to make was decoration.

    It asserted ``parse_nhtsa_recalls(SILENT_EMPTY) == []``, which HOLDS with
    the envelope guard deleted -- the ``not isinstance(results, list)`` check
    below it catches the same cases -- so the clause the docstring credited
    could be removed and the whole suite stayed green. It was the only
    assertion in the seven files of that change that survived its own defect.

    What must actually be true: a body claiming success while carrying no
    results is an error page, measured six times out of six on 2026-09-20 --
    every zero-result query answered HTTP 400 with exactly this body, and no
    200 carried it -- and the parser must refuse it rather than report that
    Tesla has no recalls.
    """
    with pytest.raises(UnreadableBody) as refusal:
        parse_nhtsa_recalls(SILENT_EMPTY, "nhtsa_model_y")
    assert "Results returned successfully" in str(refusal.value)

    # A real answer carrying real campaigns is untouched by the guard.
    assert len(parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")) == 2


def test_the_guard_is_the_success_claim_and_not_the_presence_of_a_key():
    """`"results" not in payload` cannot see the body it was written for.

    The error body HAS a ``results`` key. This is the assertion that fails if
    the guard is ever rewritten as a key check.
    """
    assert b'"results"' in SILENT_EMPTY
    with pytest.raises(UnreadableBody):
        parse_nhtsa_recalls(SILENT_EMPTY, "nhtsa_model_y")
    # An empty list with no success claim is merely unreadable, not a lie, and
    # the stage reads it as "no readable records" either way.
    assert parse_nhtsa_recalls(b'{"results":[]}', "nhtsa_model_y") == []


def test_an_unreadable_recall_body_yields_nothing_rather_than_guessing():
    """Bodies that claim nothing get the ordinary empty, not a raise."""
    assert parse_nhtsa_recalls(b'{"Message":"whatever"}', "nhtsa_model_y") == []
    assert parse_nhtsa_recalls(b"not json", "nhtsa_model_y") == []
    assert parse_nhtsa_recalls(b'{"results":"nonsense"}', "nhtsa_model_y") == []


def test_a_refused_body_reaching_the_stage_is_health_not_an_exception():
    """A cycle never raises, and a refusal must still cost the source.

    `fetch_news`'s catch-all writes nothing against health, so a refusal routed
    there would have cost this feed nothing at all. `_poll_one` catches it and
    records it as the empty body it is.
    """
    import httpx
    import respx

    from tbot.data.fetch import Fetcher
    from tbot.data.sources import (
        _EMPTY_STREAK,
        _LAST_ITEMS,
        _PENDING,
        EMPTY_BODY_TOLERANCE,
        SourceSpec,
        fetch_news,
    )
    from tbot.ops.health import SourceRegistry

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    spec = SourceSpec("nhtsa_model_y", "https://nhtsa.test/recalls",
                      parse_nhtsa_recalls, expected_gap_s=19_094_400,
                      sparse=True, min_interval_s=0.0)
    registry = SourceRegistry()
    registry.register(spec.name, expected_gap_s=spec.expected_gap_s, sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    try:
        with respx.mock:
            # 200, because a 400 never reaches the parser -- `Fetcher.get`
            # refuses it first. This is the case the second line of defence
            # exists for.
            respx.get(spec.url).mock(
                return_value=httpx.Response(200, content=SILENT_EMPTY))
            for minute in range(EMPTY_BODY_TOLERANCE):
                items, results = fetch_news(
                    fetcher, [spec],
                    now=dt.datetime(2026, 9, 20, 14, minute, tzinfo=dt.UTC),
                    stage_deadline_s=5.0)
        assert items == [], "a refused body must not become news"
        assert results["nhtsa_model_y"].status == 200, (
            "the refusal is about the body, not about the request")
        health = registry.sources["nhtsa_model_y"]
        assert health.last_success is None, (
            "an error page in a success envelope was recorded as a good poll")
        assert health.consecutive_failures == 1
        assert "Results returned successfully" in health.detail
    finally:
        fetcher.close()
        for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
            store.clear()


def test_one_campaign_under_three_vehicle_queries_is_one_row():
    """Campaigns name several models, so the queries overlap by construction.

    Keying on the campaign number rather than on the feed means the same recall
    seen through Model Y and through Model 3 is one item, not two origins.
    """
    a = parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")[0]
    b = parse_nhtsa_recalls(RECALLS, "nhtsa_model_3")[0]
    assert a.news_id == b.news_id == "nhtsa:26V558000"
    assert a.origin == b.origin == "nhtsa.gov"


def test_a_do_not_drive_recall_says_so_in_the_headline():
    items = {i.news_id: i for i in parse_nhtsa_recalls(RECALLS, "nhtsa_model_y")}
    assert "[do not drive]" in items["nhtsa:25V735000"].title
    assert "Tesla recalls 2026 Model Y" in items["nhtsa:26V558000"].title
    assert "SUSPENSION" in items["nhtsa:26V558000"].title


def test_every_nhtsa_query_names_make_model_and_year_together():
    """The API's 400 is what enforces this; the spec table must not rely on it."""
    assert set(NHTSA_VEHICLES) == NHTSA_SOURCES
    assert NHTSA_SOURCES <= TIER1
    assert NHTSA_SOURCES <= SYMBOL_SPECIFIC_SOURCES, (
        "every item is make=tesla, so relevance is a property of the query")
    for name in NHTSA_VEHICLES:
        url = SPECS[name].url
        for required in ("make=tesla", "model=", "modelYear="):
            assert required in url, (
                f"{name} omits {required}; the API answers HTTP 400 with "
                f'"Results returned successfully" to a partial query')
        assert SPECS[name].sparse, (
            "a recall is a day-precision event eight times a year; content "
            "age says nothing about whether the API works")
