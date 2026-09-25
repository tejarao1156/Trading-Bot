"""BLIND-RUN-REST3 app-1#14: nothing drove ``Application._record_news`` at a
degraded capability level and checked what landed in ``news_cluster``.

The finding, verbatim: "No test drives _record_news at a low-ceiling level and
checks the stored cluster confidence." (``src/tbot/app.py`` around
``_record_news``, which passes ``result.at`` and
``result.level.confidence_ceiling`` into ``news_store.record_cycle`` rather
than a fresh clock and a silent default of 1.0).

``tests/test_news_store.py::test_the_recorded_confidence_is_the_one_the_engine_computed``
already proves ``news_store.record_cycle`` itself honours a low ``ceiling``
keyword -- but it calls that function directly. Nothing drove it through
``Application._record_news``, the method that actually reads
``result.level.confidence_ceiling`` off a live ``CycleResult`` and decides
what number to pass. A regression in that one line -- a hardcoded 1.0, a typo
reading ``.confidence`` instead of ``.confidence_ceiling``, a level that never
reaches the store -- would have left every unit test above green while a
degraded cycle filed the same overconfident number the operator relied on the
cap to prevent. This test drives the real method end to end and reads the row
back off disk.
"""
import datetime as dt
from typing import ClassVar

from tbot import app as app_mod
from tbot.config import load_config
from tbot.data.news import NewsCluster, NewsItem, score_cluster
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.storage.db import connect, migrate

T0 = dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


def _item(news_id="sec_edgar:1", *, source="sec_edgar",
          title="Tesla files an 8-K", published_ts=T0, **kw) -> NewsItem:
    return NewsItem(news_id=news_id, source=source, title=title,
                    published_ts=published_ts, **kw)


class _Poller:
    last_items: ClassVar = ()


def _app(conn, cluster: NewsCluster) -> app_mod.Application:
    class _Engine:
        fetch_news = _Poller()
        last_clusters: ClassVar = [cluster]

    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = load_config(env={})
    app.engine = _Engine()
    return app


def test_record_news_was_never_driven_at_a_low_ceiling(tmp_path):
    """L2_DEFENSIVE caps at 0.0 (``Level.confidence_ceiling``): may_open is
    False there, and a cluster with real, positive raw evidence must still be
    filed at exactly 0.0 -- never at the raw product, and never at the 1.0 a
    missing or hardcoded ceiling would silently produce.

    ``sec_edgar`` is tier one (reliability 1.00, ``c=1.0``) and
    ``cluster.first_seen == result.at`` so the age is zero and the recency
    decay cannot itself explain a low number -- the only thing that can drive
    the stored confidence to 0.0 here is the ceiling actually reaching the
    store.
    """
    conn = connect(tmp_path / "news.sqlite3")
    migrate(conn)
    try:
        cluster = NewsCluster(cluster_id="c1", items=[_item()])
        result = CycleResult(at=T0, level=Level.L2_DEFENSIVE, market_open=True)

        # Premise: at full ceiling this cluster's raw confidence is not
        # already 0 -- otherwise a stored 0.0 would prove nothing about the
        # ceiling at all.
        uncapped = score_cluster(cluster, T0, ceiling=1.0)
        assert uncapped.confidence > 0.0, (
            "fixture must carry real evidence, or a capped 0.0 is vacuous")

        expected = score_cluster(cluster, T0, ceiling=Level.L2_DEFENSIVE.confidence_ceiling)
        assert expected.confidence == 0.0
        assert expected.capped_by == "capability_level", (
            "premise: the low ceiling must actually bind for this test to "
            "mean anything")

        app = _app(conn, cluster)
        app._record_news(result)

        row = conn.execute(
            "SELECT r_component, c_component, d_component, confidence "
            "FROM news_cluster").fetchone()
        assert row is not None, "the degraded cycle's cluster was not recorded at all"
        assert row["confidence"] == 0.0, (
            "Application._record_news did not forward "
            "result.level.confidence_ceiling into the stored confidence")
        # The raw components are the peak of the UNCAPPED product (see
        # news_store.py's module docstring); they must still show the real
        # evidence rather than also having been clamped to 0.
        assert row["r_component"] == expected.r > 0.0
        assert row["c_component"] == expected.c > 0.0
    finally:
        conn.close()


def test_record_news_at_full_ceiling_still_files_the_uncapped_number(tmp_path):
    """The companion case: L4_FULL's ceiling is 1.0, so the same cluster
    scored on the same cycle must file its full, uncapped confidence. Without
    this, a fix that clamped every cycle to 0.0 (rather than forwarding the
    cycle's own ceiling) would pass the low-ceiling test above for the wrong
    reason.
    """
    conn = connect(tmp_path / "news.sqlite3")
    migrate(conn)
    try:
        cluster = NewsCluster(cluster_id="c1", items=[_item()])
        result = CycleResult(at=T0, level=Level.L4_FULL, market_open=True)
        expected = score_cluster(cluster, T0, ceiling=Level.L4_FULL.confidence_ceiling)
        assert expected.confidence > 0.0
        assert expected.capped_by is None, (
            "premise: the full ceiling must not bind here")

        app = _app(conn, cluster)
        app._record_news(result)

        row = conn.execute(
            "SELECT confidence FROM news_cluster").fetchone()
        assert row["confidence"] == expected.confidence
    finally:
        conn.close()
