"""A wire release by another company is not Tesla speaking.

``pr_newswire`` and ``globe_newswire`` carry a 0.85 prior because "primary
wires carry the company's own words". That is true of a Tesla release and
false of a release by KIDZ AI that names Tesla in its title. Measured on the
stored corpus (4 Oct 2026, read-only): of 10,772 wire items, FOUR pass the
Tesla-relevance filter, and all four are releases by someone else. Each became
a one-member cluster at R x C x D = 0.85 x 0.51 x ~1.0 = 0.432, over the 0.40
news floor with no second outlet. They are 4 of the 12 clusters whose stored
raw product ever reached 0.40.

The one that landed inside a session (KIDZ AI, 30 Sep 13:52 ET) kept the news
path carrying a reading for about 42 minutes: in that window 0 of 86
NO_CANDIDATE refusals said "no news cluster above the 40% floor", against about
a third of them either side. Here the arithmetic is the test.

The repair lowers a third-party wire item's reliability. It never raises
anything, it never deletes an item, and it leaves ``SOURCE_RELIABILITY`` (which
the calibrator seeds from) untouched. "Unknown is not Tesla": a headline that
does not lead with Tesla, or that has no text, takes the low level.
"""
from __future__ import annotations

import datetime as dt

import pytest

import tbot.data.news as news
from tbot.data.news import (
    SOURCE_RELIABILITY,
    EventClass,
    NewsCluster,
    NewsItem,
    cluster_items,
    issued_by_tesla,
    score_cluster,
    set_learned_reliability,
)

AT = dt.datetime(2026, 9, 30, 17, 57, tzinfo=dt.UTC)
FIVE_MIN_AGO = AT - dt.timedelta(minutes=5)

# Verbatim from the ledger: the four wire items that passed the relevance filter.
THIRD_PARTY = [
    ("globe_newswire", "KIDZ AI Submits Fleet Procurement Intention for 500 Tesla "
                       "Robotaxis and Plans to Launch Autonomous Fleet Operations Strategy"),
    ("globe_newswire", "TOMI Environmental Solutions Targets Next Phase of Growth in "
                       "the Scaling Robotaxi, Drone and Robotics Economy"),
    ("pr_newswire", "Bybit Expands TradFi Perp Options with Tesla, QQQ, SOXL and More, "
                    "Launches Trading Challenge with Up to 70,000 USDT in Prizes"),
    ("globe_newswire", "Sunrun and Tesla Dispatch 580 Megawatts To California's Grid "
                       "During Heat Wave, Marking Largest Residential Distributed Power "
                       "Plant Event In History"),
]


def _item(source: str, title: str, origin: str | None = None, n: int = 0) -> NewsItem:
    host = origin or {"globe_newswire": "globenewswire.com",
                      "pr_newswire": "prnewswire.com"}.get(source, f"{source}.com")
    return NewsItem(news_id=f"{source}:{n}", source=source, title=title,
                    published_ts=FIVE_MIN_AGO, origin_domain=host)


def _cluster(*items: NewsItem, event=EventClass.UNCLASSIFIED) -> NewsCluster:
    return NewsCluster(cluster_id="c", event_class=event, items=list(items))


@pytest.mark.parametrize("source, title", THIRD_PARTY)
def test_a_third_party_wire_release_was_scored_as_tesla_speaking(source, title):
    item = _item(source, title)
    assert item.reliability == pytest.approx(news.THIRD_PARTY_WIRE_RELIABILITY)
    assert item.reliability < SOURCE_RELIABILITY[source], "the rule only ever lowers"
    solo = score_cluster(_cluster(item), AT, ceiling=1.0)
    assert solo.r == pytest.approx(news.THIRD_PARTY_WIRE_RELIABILITY)
    assert solo.raw < 0.20, solo      # not even the 0.20 level, let alone the 0.40 floor


@pytest.mark.parametrize("title", [
    "Tesla, Inc. files 8-K - Results of Operations",
    "Tesla Announces Date of Third Quarter 2026 Financial Results",
    "TESLA, INC. Reports Production and Deliveries",
    "tesla to host its annual shareholder meeting",
    "“Tesla” Announces a New Supercharger Program",
    "  Tesla’s Q3 report",  # noqa: RUF001 - a curly apostrophe is the case
    "- Tesla Reports Third Quarter 2026 Financial Results",
    "_Tesla Reports Third Quarter 2026 Financial Results",  # "_" is skipped like other punctuation
])
@pytest.mark.parametrize("source", ["pr_newswire", "globe_newswire"])
def test_a_release_issued_by_tesla_keeps_the_wire_reliability(source, title):
    assert issued_by_tesla(title)
    item = _item(source, title)
    assert item.reliability == pytest.approx(SOURCE_RELIABILITY[source])
    solo = score_cluster(_cluster(item), AT, ceiling=1.0)
    assert solo.r == pytest.approx(0.85) and solo.raw > 0.40


@pytest.mark.parametrize("title", [None, "", "   ", "$TSLA moves", "Teslarati reports",
                                   "Not Tesla: a charging network",
                                   "2026 Tesla charging study", "Rosen on Tesla"])
def test_a_wire_item_with_no_readable_issuer_was_given_the_company_credit(title):
    """Unknown is not Tesla. A title that does not lead with Tesla, or has no
    text, falls to the low level; the rule can only lower, so a miss here fails
    toward the behaviour the bot would have had without the credit."""
    assert not issued_by_tesla(title)
    # A NewsItem is typed ``title: str``, but nothing stops a row with no title
    # reaching the property, and it must neither raise nor take the credit.
    for source in ("globe_newswire", "pr_newswire"):
        item = NewsItem(news_id=f"{source}:x", source=source, title=title,
                        published_ts=FIVE_MIN_AGO, origin_domain="wire.example.com")
        assert item.reliability == pytest.approx(news.THIRD_PARTY_WIRE_RELIABILITY), title


@pytest.mark.parametrize("title", [
    "KIDZ AI Submits Fleet Procurement Intention for 500 Tesla Robotaxis",
    # Tesla's own words on Tesla's own host, with the word Tesla nowhere in the
    # headline: the shape the relevance filter has to exempt for ir_tesla
    "Q2 2026 Delivery Consensus",
])
@pytest.mark.parametrize("source", ["cnbc", "benzinga", "marketwatch", "electrek",
                                    "stocktwits", "sec_edgar", "ir_tesla"])
def test_the_cap_is_for_the_two_wires_only(source, title):
    """A title that does not lead with Tesla is normal at an outlet, and is
    Tesla's own voice at ``ir_tesla`` and ``sec_edgar``. Applying the rule to
    every source would silence them."""
    item = _item(source, title)
    assert item.reliability == pytest.approx(SOURCE_RELIABILITY[source])


def test_the_wire_set_is_the_two_wires_and_nothing_else():
    assert set(news.WIRE_SOURCES) == {"pr_newswire", "globe_newswire"}
    assert set(SOURCE_RELIABILITY).issuperset(news.WIRE_SOURCES)


def test_the_issuer_rule_is_exported():
    for name in ("issued_by_tesla", "WIRE_SOURCES", "THIRD_PARTY_WIRE_RELIABILITY"):
        assert name in news.__all__, name


def test_a_learned_weight_below_the_cap_was_raised_to_it():
    """``min``, not an assignment: a calibrator that has learned a wire is worse
    than the cap keeps its lower number, for third-party and Tesla releases alike."""
    set_learned_reliability({"globe_newswire": 0.10})
    third = _item("globe_newswire", THIRD_PARTY[0][1])
    first = _item("globe_newswire", "Tesla, Inc. files 8-K")
    assert third.reliability == pytest.approx(0.10)
    assert first.reliability == pytest.approx(0.10)


def test_a_learned_weight_above_the_cap_does_not_lift_a_third_party_release():
    set_learned_reliability({"globe_newswire": 0.95})
    assert _item("globe_newswire", THIRD_PARTY[0][1]).reliability == pytest.approx(
        news.THIRD_PARTY_WIRE_RELIABILITY)
    assert _item("globe_newswire", "Tesla, Inc. files 8-K").reliability == pytest.approx(0.95)


def test_the_wire_priors_the_calibrator_seeds_from_are_untouched():
    """The lazy repair is to lower the dict. That strips Tesla's own releases
    and moves what ``calibrate`` is seeded with (``app.py`` passes
    ``dict(SOURCE_RELIABILITY)``)."""
    assert SOURCE_RELIABILITY["pr_newswire"] == 0.85
    assert SOURCE_RELIABILITY["globe_newswire"] == 0.85


def test_a_third_party_release_still_adds_a_little_corroboration_to_a_real_story():
    """Smallest rule: lower its weight, do not delete it. Beside one 0.75 outlet
    the release lifts C a little and does not lift R at all."""
    assert news.THIRD_PARTY_WIRE_RELIABILITY == 0.20, (
        "0.30 would let one outlet plus one release reach 0.40; that is a "
        "decision for the operator, not a drift")
    outlet = _item("cnbc", "Tesla robotaxi fleet order lands", origin="cnbc.com", n=1)
    wire = _item("globe_newswire", THIRD_PARTY[0][1], n=2)
    alone = score_cluster(_cluster(outlet), AT, ceiling=1.0)
    both = score_cluster(_cluster(outlet, wire), AT, ceiling=1.0)
    assert both.r == pytest.approx(alone.r) == pytest.approx(0.75)
    assert alone.c < both.c < 0.60
    assert both.raw < 0.40, "release plus ONE outlet must still need a second outlet"


def test_the_four_stored_releases_still_form_clusters_through_the_real_clusterer():
    """Never deletes data: the production path (``cluster_items``) keeps every
    release as a member of a cluster, scored low rather than dropped."""
    items = [_item(src, title, n=i) for i, (src, title) in enumerate(THIRD_PARTY)]
    clusters = cluster_items(items)
    members = [i for c in clusters for i in c.items]
    assert sorted(i.news_id for i in members) == sorted(i.news_id for i in items)
    for c in clusters:
        s = score_cluster(c, AT, ceiling=1.0)
        assert s.r == pytest.approx(news.THIRD_PARTY_WIRE_RELIABILITY)
        assert s.raw < 0.20, s


def test_the_recorded_cluster_row_carries_the_capped_reliability(tmp_path):
    """Writer and reader agree: ``news_cluster.r_component`` is what the panel
    and every later study read back, and it must say 0.20, not 0.85."""
    from tbot.storage import news_store
    from tbot.storage.db import connect, migrate

    conn = connect(str(tmp_path / "t.sqlite3"))
    migrate(conn)
    try:
        item = _item("globe_newswire", THIRD_PARTY[0][1])
        news_store.record_cycle(conn, [item], [_cluster(item)], now=AT, ceiling=1.0)
        (r,) = conn.execute("SELECT r_component FROM news_cluster").fetchone()
        assert r == pytest.approx(news.THIRD_PARTY_WIRE_RELIABILITY)
    finally:
        conn.close()


def test_a_third_party_release_no_longer_carries_the_news_path(snapshot):
    """End to end, the path that trades. The KIDZ title reads UP on "launch"
    (weight 0.4) and, at 0.432, carried the news path for ~42 minutes on 30 Sep.
    Now it is a one-member cluster below the floor: the view is not news-carried.
    The control is a Tesla-issued release with the same shape, which still is."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view
    from tbot.compute.polarity import direction_for_cluster

    at = snapshot.ingest_ts

    def one(title: str, source: str = "globe_newswire") -> NewsCluster:
        item = NewsItem(news_id=f"{source}:e2e", source=source, title=title,
                        published_ts=at - dt.timedelta(minutes=5),
                        origin_domain="globenewswire.com")
        return _cluster(item)

    control = one("Tesla launches a new Robotaxi service area")
    assert direction_for_cluster(control) == "up"
    assert score_cluster(control, at, ceiling=1.0).confidence >= NEWS_FLOOR
    assert build_view(snapshot, [control], now=at).carried_by == "news", (
        "the control must be carried by news or this test proves nothing")

    third_party = one(THIRD_PARTY[0][1])
    assert direction_for_cluster(third_party) == "up", "the reading itself is unchanged"
    assert score_cluster(third_party, at, ceiling=1.0).confidence < NEWS_FLOOR
    assert build_view(snapshot, [third_party], now=at).carried_by != "news"


def test_the_issuer_rule_imports_no_model_layer():
    """The rule is deterministic code. ``data/news.py`` must not reach the model
    layer (the plan's import boundary, E-124/E-125)."""
    import ast
    import inspect

    names: list[str] = []
    for node in ast.walk(ast.parse(inspect.getsource(news))):
        if isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
        elif isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
    assert not [n for n in names if n.startswith(("tbot.llm", "tbot.agents"))], names
