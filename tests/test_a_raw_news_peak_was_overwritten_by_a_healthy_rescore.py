"""A story's raw peak was overwritten by the first healthy re-score after it.

BLIND-RUN-BCD-W5 survivor 6. ``news_cluster``'s upsert replaced R, C and D only
when the CAPPED confidence rose. A cluster first scored on a degraded cycle is
stored with confidence 0.0 (the level's ceiling) and its full-strength
components; the next healthy cycle re-scores the same story, decayed, at a
confidence above 0.0 -- so the upsert fired and wrote the decayed components
over the peak ones. ``/api/blockers`` reads ``max(r*c*d)`` as "the peak
confidence it ever reached", and on the lens's probe it returned 0.1527 where
the story had reached 0.2152: the measured ceiling of the source list depended
on whether a story was still in the feed when the ladder recovered.

Tested through ``news_store.record_cycle``, the real writer, not by INSERTing
rows by hand -- a hand-written row cannot reproduce an upsert rule.
"""
import datetime as dt

import pytest

from tbot.data.news import EventClass, NewsCluster, NewsItem, score_cluster
from tbot.storage import news_store
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, _recorded_news_ceiling

T0 = dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "news.sqlite3")
    migrate(c)
    yield c
    c.close()


def _cluster():
    return NewsCluster(cluster_id="c1", event_class=EventClass.RECALL, items=[
        NewsItem(news_id="electrek:1", source="electrek",
                 title="Tesla recalls the Cybertruck", published_ts=T0)])


def _raw(conn):
    return conn.execute("SELECT r_component * c_component * d_component, "
                        "confidence FROM news_cluster").fetchone()


def test_a_healthy_rescore_overwrote_the_raw_peak_of_a_degraded_first_score(conn):
    cluster = _cluster()
    peak = score_cluster(cluster, T0, ceiling=1.0).confidence
    later = score_cluster(cluster, T0 + dt.timedelta(hours=3), ceiling=1.0).confidence
    assert 0.0 < later < peak, "the fixture must decay, or this proves nothing"

    news_store.record_cycle(conn, [], [cluster], now=T0, ceiling=0.0)
    news_store.record_cycle(conn, [], [cluster], now=T0 + dt.timedelta(hours=3),
                            ceiling=1.0)
    raw, capped = _raw(conn)
    assert raw == pytest.approx(peak), (
        "the decayed components replaced the peak the story actually reached")
    assert capped == pytest.approx(later), "the capped peak rule changed"

    st = DashboardState(config={}, conn=conn)
    assert _recorded_news_ceiling(st)["sample"] == 1
    assert st.conn is conn


def test_a_stronger_later_raw_score_still_replaces_the_components(conn):
    """The other direction: a real rise in the raw product is recorded."""
    lone = _cluster()
    news_store.record_cycle(conn, [], [lone], now=T0, ceiling=0.0)
    first_raw, _ = _raw(conn)
    corroborated = NewsCluster(cluster_id="c1", event_class=EventClass.RECALL,
                               items=[*lone.items, NewsItem(
                                   news_id="cnbc:2", source="cnbc",
                                   title="Tesla recalls the Cybertruck",
                                   published_ts=T0, origin_domain="cnbc.com")])
    news_store.record_cycle(conn, [], [corroborated], now=T0, ceiling=0.0)
    raw, capped = _raw(conn)
    assert raw > first_raw
    assert capped == 0.0
