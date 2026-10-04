"""Build group DATA-HOUSEKEEPING, item 2 (PM-C-FOLLOW, the cluster copy).

The armed pre-market stage handed the recorder ``copy.deepcopy`` of EVERY news cluster the
engine held, every cycle it asked: about 70 ms at 320 clusters, 720 ms at 3,000 and 2.3 s at
10,000, and nothing capped it. The recorder then threw almost all of them away:
``compute.premarket.read_news`` discards every cluster first seen before the previous
session's close, or after the call time. The copy is there so a recorder that sorted or
edited what it was handed cannot edit the engine's own world (B5); it was never there to
copy what is about to be discarded.

The feed now selects the clusters ``read_news`` would keep by reading ``first_seen`` only
(a read, no copy), and deep-copies those. If more survive than any real overnight set
(``PREMARKET_MAX_CLUSTERS``) the provider RAISES, so the recorder records a ``clusters``
error and the news reading is UNKNOWN. It never samples, truncates or tallies a subset: a
vote count over part of the clusters is invented data (CLAUDE.md section 2).

The stage is record-only and its switch stays OFF; nothing here can change what the bot buys.
"""
from __future__ import annotations

import copy
import datetime as dt
from types import SimpleNamespace

import pytest
from _premarket_support import (
    MON,
    SESSION,
    SYMBOL,
    Providers,
    cluster,
    et,
    gap_quote,
    healthy_feeds,
    make_db,
    recorder,
)
from premarket_wiring_support import QuoteDesk, make_app

import tbot.app as app_mod
from tbot.app import PREMARKET_MAX_CLUSTERS, PremarketClustersOverCap, _PremarketFeed
from tbot.compute import premarket as pm
from tbot.data.news import NewsCluster, NewsItem
from tbot.learning.premarket import votes_from_clusters
from tbot.market_calendar import ET
from tbot.storage import premarket_call as store

CYCLE = et(9, 26)                               # a Monday; the previous close is Friday 16:00
FRIDAY_CLOSE = dt.datetime(2026, 9, 25, 16, 0, tzinfo=ET)
SOURCE = "reuters_business"
HEADLINE = "Tesla holds its annual shareholder meeting"


class CountedCluster(NewsCluster):
    """A real cluster that counts the times it is deep-copied (not the copies of what it
    holds): the number of clusters the stage copied."""

    copies = 0

    def __deepcopy__(self, memo):
        type(self).copies += 1
        return NewsCluster(self.cluster_id, copy.deepcopy(self.items, memo), self.event_class)


@pytest.fixture(autouse=True)
def _reset_the_counter():
    CountedCluster.copies = 0
    yield
    CountedCluster.copies = 0


def made(cid: str, first_seen: dt.datetime | None, *, title: str = HEADLINE) -> CountedCluster:
    real = cluster(cid, title, SOURCE, first_seen or CYCLE)
    items = real.items if first_seen is not None else []
    return CountedCluster(real.cluster_id, list(items), real.event_class)


def feed_over(clusters: list, at: dt.datetime = CYCLE) -> _PremarketFeed:
    feed = _PremarketFeed(dashboard=None, engine=SimpleNamespace(last_clusters=clusters),
                          registry=None, bar_stage=None, gap_reader=lambda *_a: None)
    feed.begin_cycle(at)
    return feed


def unreadable(cid: str) -> CountedCluster:
    """A REAL cluster whose ``first_seen`` cannot be read: one item stamped with a timezone and
    one without, so ``min()`` cannot order them and the property raises ``TypeError``. (The
    window filter reads ``first_seen``; this is the one input on which that read fails.)"""
    return CountedCluster(cid, [
        NewsItem(f"n-{cid}-aware", SOURCE, HEADLINE, et(8, 30)),
        NewsItem(f"n-{cid}-naive", SOURCE, HEADLINE, dt.datetime(2026, 9, 28, 8, 30)),
    ])


def stale_and_live(stale: int = 400):
    """``stale`` clusters from before the previous close, three the morning's rule reads,
    two it never reads (stamped after the call time)."""
    old = [made(f"old{i:04d}", FRIDAY_CLOSE - dt.timedelta(minutes=1 + i)) for i in range(stale)]
    live = [made(f"live{i}", et(8, 30 + i)) for i in range(3)]
    future = [made(f"later{i}", CYCLE + dt.timedelta(minutes=5 + i)) for i in range(2)]
    return old + live + future, [c.cluster_id for c in live]


# ------------------------------------------------------------------------ the copy
def test_the_premarket_stage_copied_every_cluster_it_would_discard():
    """400 stale clusters, 3 the rule can read and 2 stamped after the call: exactly 3 are
    deep-copied, and they are the 3 the rule reads."""
    engine_clusters, live_ids = stale_and_live()
    feed = feed_over(engine_clusters)

    got = feed.clusters()

    assert CountedCluster.copies == len(live_ids), (
        f"{CountedCluster.copies} clusters copied; only {len(live_ids)} can be read")
    assert sorted(c.cluster_id for c in got) == sorted(live_ids)


def test_the_premarket_filter_aliased_or_edited_the_engines_clusters():
    """The B5 contract survives the filter: what the provider returns is a copy (never the
    engine's own object), and the engine's list and every cluster in it are unchanged."""
    engine_clusters, _live = stale_and_live(stale=10)
    before = [(id(c), c.cluster_id, [i.news_id for i in c.items], id(c.items))
              for c in engine_clusters]
    engine_list_id = id(engine_clusters)

    got = feed_over(engine_clusters).clusters()
    got.sort(key=lambda c: c.cluster_id, reverse=True)
    for c in got:
        assert all(c is not e for e in engine_clusters)
        c.items.append(c.items[0])
        c.event_class = "vandalised"

    assert id(engine_clusters) == engine_list_id
    assert [(id(c), c.cluster_id, [i.news_id for i in c.items], id(c.items))
            for c in engine_clusters] == before
    assert all(c.event_class != "vandalised" for c in engine_clusters)


def test_the_premarket_filter_changed_the_news_the_rule_would_have_read():
    """The selection is a superset of what ``read_news`` keeps, so the reading is the one
    the unfiltered copy gave: every boundary, at the earliest call clock, the latest the
    loop can produce (cycle start + 30 s + 30 s) and one in between. Naive and missing
    stamps are discarded by the rule either way."""
    naive = NewsCluster("naive", [NewsItem("n-naive", SOURCE, HEADLINE,
                                           dt.datetime(2026, 9, 28, 8, 0))])
    boundaries = [
        made("a_before_close_by_a_microsecond", FRIDAY_CLOSE - dt.timedelta(microseconds=1)),
        made("b_at_the_close", FRIDAY_CLOSE),
        made("c_overnight", et(2, 0)),
        made("d_at_the_cycle_start", CYCLE),
        made("e_after_start_before_the_clock", CYCLE + dt.timedelta(seconds=45)),
        made("f_at_the_latest_clock", CYCLE + dt.timedelta(seconds=60)),
        made("g_after_every_clock", CYCLE + dt.timedelta(seconds=60, microseconds=1)),
        made("h_no_stamp", None),
        naive,
    ]
    feeds = healthy_feeds(CYCLE)
    for clock_s in (0, 12, 45, 60):
        clock = CYCLE + dt.timedelta(seconds=clock_s)
        feed = feed_over(list(boundaries))
        kept = feed.clusters()
        full = pm.read_news(votes_from_clusters(copy.deepcopy(boundaries), clock),
                            feeds, SESSION, clock)
        narrowed = pm.read_news(votes_from_clusters(kept, clock), feeds, SESSION, clock)

        assert narrowed == full, f"the filter changed the reading at clock +{clock_s} s"
    assert len(kept) < len(boundaries), "the filter selected nothing out"
    ids = {c.cluster_id for c in kept}
    assert {"b_at_the_close", "f_at_the_latest_clock"} <= ids      # inclusive at both ends
    assert not ids & {"a_before_close_by_a_microsecond", "g_after_every_clock", "naive"}


def test_a_cluster_whose_first_seen_could_not_be_read_stopped_the_stage_or_was_copied():
    """A cluster the filter cannot date is left out, the way ``votes_from_clusters`` leaves it
    out: the provider does not raise, nothing is copied for it, and the news reading is the one
    the unfiltered copy gives (the rule never counted it). The three readable clusters the rule
    reads are still returned."""
    broken = [unreadable("mixed_a"), unreadable("mixed_b")]
    for each in broken:
        with pytest.raises(TypeError):        # the precondition: the read really fails
            _ = each.first_seen
    engine_clusters, live_ids = stale_and_live(stale=20)
    engine_clusters.insert(5, broken[0])
    engine_clusters.append(broken[1])

    got = feed_over(engine_clusters).clusters()

    assert sorted(c.cluster_id for c in got) == sorted(live_ids)
    assert CountedCluster.copies == len(live_ids), "a cluster nobody could date was copied"
    feeds = healthy_feeds(CYCLE)
    narrowed = pm.read_news(votes_from_clusters(got, CYCLE), feeds, SESSION, CYCLE)
    full = pm.read_news(votes_from_clusters(copy.deepcopy(engine_clusters), CYCLE),
                        feeds, SESSION, CYCLE)
    assert narrowed == full


def test_a_cluster_whose_first_seen_could_not_be_read_counted_toward_the_cap():
    """The cap counts the clusters the rule would read. Ones the filter cannot date are not
    among them: the cap's worth of readable clusters plus five undatable ones is at the cap,
    not over it, and no undatable one is returned."""
    readable = [made(f"c{i:05d}", et(8, 0) + dt.timedelta(seconds=i))
                for i in range(PREMARKET_MAX_CLUSTERS)]
    held = [*readable, *(unreadable(f"u{i}") for i in range(5))]

    got = feed_over(held).clusters()

    assert len(got) == PREMARKET_MAX_CLUSTERS
    assert not any(c.cluster_id.startswith("u") for c in got)


def test_the_premarket_window_took_its_session_from_the_utc_date():
    """CLAUDE.md section 1: the market's date is Eastern. At 21:34 Eastern on Monday the UTC
    date is already Tuesday, and Tuesday's session starts its news at Monday's close: a
    window cut there drops what Monday's own session produced. The session is the
    one the recorder reads with (``session_for(market_date(at))``), so the stage keeps what
    that rule keeps."""
    evening = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)
    assert evening.astimezone(dt.UTC).date() > evening.date()      # the precondition
    held = [made("friday_night", FRIDAY_CLOSE + dt.timedelta(hours=1)),
            made("monday_session", et(10, 0)),
            made("monday_evening", et(20, 0))]

    kept = feed_over(list(held), at=evening).clusters()

    assert {c.cluster_id for c in kept} == {"friday_night", "monday_session", "monday_evening"}
    feeds = healthy_feeds(evening)
    assert (pm.read_news(votes_from_clusters(kept, evening), feeds, SESSION, evening)
            == pm.read_news(votes_from_clusters(copy.deepcopy(held), evening), feeds, SESSION,
                            evening))


def test_a_window_with_no_previous_session_still_filtered_the_news(monkeypatch):
    """No previous session means no window; ``read_news`` then reports the news unknown
    anyway, so the filter is off rather than guessing a start."""
    monkeypatch.setattr(app_mod.premarket_rule, "news_window_start", lambda _session: None)
    engine_clusters, _live = stale_and_live(stale=20)

    got = feed_over(engine_clusters).clusters()

    assert len(got) == len(engine_clusters)


# --------------------------------------------------------------------------- the cap
def test_the_premarket_stage_had_no_cap_on_what_it_would_copy():
    """Past ``PREMARKET_MAX_CLUSTERS`` clusters the rule would read, the provider raises;
    at the cap it does not. Nothing is copied for a raise."""
    at_cap = [made(f"c{i:05d}", et(8, 0) + dt.timedelta(seconds=i))
              for i in range(PREMARKET_MAX_CLUSTERS)]
    assert len(feed_over(at_cap).clusters()) == PREMARKET_MAX_CLUSTERS

    CountedCluster.copies = 0
    over = [*at_cap, made("one_too_many", et(9, 0))]
    with pytest.raises(PremarketClustersOverCap):
        feed_over(over).clusters()
    assert CountedCluster.copies == 0


def test_the_cap_counts_what_the_rule_would_read_not_what_the_engine_holds():
    """A big stale pile is not a flood: 3,000 clusters from before the previous close and a
    handful the rule reads are well within the cap."""
    stale = [made(f"s{i:05d}", FRIDAY_CLOSE - dt.timedelta(minutes=1 + i))
             for i in range(3 * PREMARKET_MAX_CLUSTERS)]
    live = [made(f"live{i}", et(8, 30 + i)) for i in range(3)]

    got = feed_over(stale + live).clusters()

    assert sorted(c.cluster_id for c in got) == ["live0", "live1", "live2"]
    assert CountedCluster.copies == 3


def test_a_flood_of_clusters_was_truncated_into_a_vote_count(tmp_path):
    """Through the recorder: more clusters than the cap means the news reading is UNKNOWN
    (NO CALL ``news_unknown``, the error recorded), never a vote over the first thousand. The
    same morning with the cap respected makes its call."""
    flood = [made(f"c{i:05d}", et(8, 0) + dt.timedelta(seconds=i))
             for i in range(PREMARKET_MAX_CLUSTERS + 1)]
    calm = flood[:PREMARKET_MAX_CLUSTERS]
    outcomes = {}
    for name, held in (("flood", flood), ("calm", calm)):
        conn = make_db(tmp_path / name)
        feed = feed_over(list(held))
        rec = recorder(conn, Providers(quote=gap_quote()), clusters=feed.clusters)

        rec.run(CYCLE)

        outcomes[name] = store.get_row(conn, MON, SYMBOL)

    assert outcomes["flood"]["call"] == "no_call"
    assert outcomes["flood"]["reason"] == "news_unknown"
    assert "clusters PremarketClustersOverCap" in (outcomes["flood"]["last_error"] or "")
    assert outcomes["calm"]["call"] == "up" and outcomes["calm"]["reason"] == "follow_gap"


def test_a_cluster_copy_that_raised_left_no_timing_for_the_log_line():
    """The per-cycle log line reports ``clusters_copy_ms`` from the feed; a provider that
    raised still measured its time, so the line says how long the failure took."""
    flood = [made(f"c{i:05d}", et(8, 0) + dt.timedelta(seconds=i))
             for i in range(PREMARKET_MAX_CLUSTERS + 1)]
    feed = feed_over(flood)
    assert feed.last_copy_ms is None

    with pytest.raises(PremarketClustersOverCap):
        feed.clusters()

    assert feed.last_copy_ms is not None and feed.last_copy_ms >= 0.0


# ----------------------------------------------------------------- wired in the cycle
def test_the_premarket_feed_was_never_told_the_cycles_date(tmp_path, monkeypatch):
    """The call path, not the helper alone: ``Application._record_premarket`` tells the feed
    the cycle's start, and the clusters the recorder is handed through the application's own
    feed are only the ones inside the window."""
    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())
    try:
        engine_clusters, live_ids = stale_and_live(stale=50)
        app.engine.last_clusters = engine_clusters
        seen: dict = {}

        class Spy:
            symbol = "TSLA"

            def run(self, at):
                seen["ids"] = sorted(c.cluster_id for c in app._premarket_feed.clusters())
                return ()

        app.premarket = Spy()

        app._record_premarket(CYCLE)

        assert seen["ids"] == sorted(live_ids)
    finally:
        app.close()
