"""Regression tests for BLIND-RUN-REST3.json survivors[60, 61, 64, 65] (fix
group REST3-6), all against ``src/tbot/storage/news_store.py``.

survivors[60] (storage-books#2, "a healthy rescore overwrote the raw peak of a
degraded first score") is NOT covered here: it was already fixed in commit
ae9b0cc ("Fix W5-1 ... BLIND-RUN-BCD-W5") and is guarded by
``tests/test_a_raw_news_peak_was_overwritten_by_a_healthy_rescore.py``. Reading
the current ``_CLUSTER_SQL`` confirms the two-peak-rule split described there
is already in place, and that existing test passes unmodified on this branch --
BLIND-RUN-REST3's survivor list is stale on this one finding. Verified rather
than assumed: see the reasoning in the commit message.

The other three are real and are each reproduced below before being fixed.
"""
import datetime as dt

import pytest

from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.storage import news_store
from tbot.storage.db import connect, migrate

T0 = dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "news.sqlite3")
    migrate(c)
    yield c
    c.close()


def _item(news_id="electrek:1", *, source="electrek",
          title="Tesla recalls the Cybertruck", published_ts=T0, **kw) -> NewsItem:
    return NewsItem(news_id=news_id, source=source, title=title,
                    published_ts=published_ts, **kw)


def _rows(conn, table) -> int:
    return conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]


# --------------------------------------------------- survivors[61] (#3)
# "The same news_id is seen again with published_ts missing or naive (_utc_iso
# maps naive to NULL), or with a different published_ts. The upsert
# unconditionally sets published_ts, ts_kind and ts_precision from the new
# sighting."
def test_a_missing_republish_erased_a_known_published_timestamp(conn):
    """A story is first read with a real ``published_ts``. The same feed (or
    a slower mirror of it) re-delivers the identical item later with no date
    at all -- a genuinely common shape, since several live sources publish no
    ``pubDate`` on some fraction of items. Unknown is not zero, and it must
    not become the new value for a column that already held a known instant:
    that erases the one thing this table exists to keep, the arrival time,
    for a story that already had it.
    """
    news_store.record_cycle(conn, [_item(published_ts=T0)], [], now=T0)
    first = conn.execute(
        "SELECT published_ts, ts_kind, ts_precision FROM news_item").fetchone()
    assert first["published_ts"] is not None, "fixture must start with a known instant"

    # Re-read 30 minutes later with the timestamp missing this time.
    news_store.record_cycle(
        conn, [_item(published_ts=None)], [], now=T0 + dt.timedelta(minutes=30))
    later = conn.execute(
        "SELECT published_ts, ts_kind, ts_precision FROM news_item").fetchone()

    assert later["published_ts"] == first["published_ts"], (
        "a later sighting with no date erased an already-known arrival time")
    assert later["ts_kind"] == first["ts_kind"]
    assert later["ts_precision"] == first["ts_precision"]


def test_a_naive_republish_erased_a_known_published_timestamp(conn):
    """Same mistake, reached through ``_utc_iso``'s naive-maps-to-NULL rule
    rather than an outright missing timestamp."""
    news_store.record_cycle(conn, [_item(published_ts=T0)], [], now=T0)
    naive = dt.datetime(2026, 9, 3, 14, 0)  # no tzinfo
    news_store.record_cycle(
        conn, [_item(published_ts=naive)], [], now=T0 + dt.timedelta(minutes=30))
    stored = conn.execute("SELECT published_ts FROM news_item").fetchone()[0]
    assert stored is not None, (
        "a naive re-read (stored as NULL by _utc_iso) erased a known instant")


def test_a_corrected_republish_still_updates_the_timestamp(conn):
    """Requirement zero, the other direction: a later sighting that DOES carry
    a real (if different) instant must still land -- a feed correcting its own
    misdated first delivery is exactly the case that must not be blocked by
    the fix above.
    """
    news_store.record_cycle(conn, [_item(published_ts=T0)], [], now=T0)
    corrected = T0 + dt.timedelta(minutes=5)
    news_store.record_cycle(
        conn, [_item(published_ts=corrected)], [], now=T0 + dt.timedelta(minutes=30))
    stored = conn.execute("SELECT published_ts FROM news_item").fetchone()[0]
    assert dt.datetime.fromisoformat(stored) == corrected, (
        "a genuine, non-null correction from the source must still be recorded"
    )


# --------------------------------------------------- survivors[64] (#6)
# "_executemany treats [a lock] as 'one malformed row' and retries every row
# individually... the summary still reports ok=True with every row failed."
def test_every_offered_row_failing_was_still_reported_ok(conn):
    """When literally nothing in the batch could be written -- the bulk
    ``executemany`` failed and every individual retry also failed -- the cycle
    wrote zero rows to disk. Reporting ``ok=True`` for that is indistinguishable
    from a healthy write in the log line ``_record_news`` prints, and
    ``failed_rows`` alone is easy to miss next to ``ok``. ``ok`` must mean "at
    least something landed", matching its own docstring ("False when the batch
    could not be written at all").
    """
    bad = _item("bing_news:9", source="bing_news")
    object.__setattr__(bad, "origin_domain", {"not": "bindable"})  # unbindable type

    summary = news_store.record_cycle(conn, [bad], [], now=T0)

    assert summary.failed_rows == 1
    assert summary.items == 1, "the row was still offered"
    assert summary.ok is False, "every offered row failed; nothing was written"
    assert _rows(conn, "news_item") == 0


def test_a_partial_failure_among_offered_rows_still_reports_ok(conn):
    """Requirement zero, the other direction: the existing, wanted behaviour
    (one bad row among several good ones is still a successful cycle) must
    survive the fix above. This mirrors
    ``test_news_store.test_one_unwritable_item_does_not_discard_the_whole_cycles_news``
    but lives here so REST3-6's own suite proves both directions on its own.
    """
    bad = _item("bing_news:9", source="bing_news")
    object.__setattr__(bad, "origin_domain", {"not": "bindable"})
    good_a = _item()
    good_b = _item("cnbc:2", source="cnbc")

    summary = news_store.record_cycle(conn, [good_a, good_b, bad], [], now=T0)

    assert summary.ok is True, "most of the batch landed; this is not a total failure"
    assert summary.failed_rows == 1
    assert _rows(conn, "news_item") == 2


# --------------------------------------------------- survivors[65] (#14)
# "record_cycle is documented 'it never raises', but score_cluster runs
# outside any try, and the transaction handler catches only sqlite3.Error. A
# naive `now`, or any non-sqlite error in scoring or row building, escapes."
def test_a_naive_now_scoring_a_cluster_escaped_record_cycle(conn):
    """``record_cycle``'s own docstring: "Idempotent, and it never raises."
    ``score_cluster(cluster, now, ...)`` subtracts ``now`` from the cluster's
    (timezone-aware) ``first_seen`` to compute recency decay -- and a naive
    ``now`` reaching that subtraction raises ``TypeError``, from a call site
    that sat outside every try/except in this function. This is the exact
    class of near-miss the project just paid for: a raise that is correct
    everywhere else, added to a stage the docstring and every caller assume
    cannot raise.

    The one live caller (``Application._record_news``) currently survives this
    because it wraps the whole call in ``except Exception`` -- but that is the
    caller's independent belt, not this function's brace, and it means the bug
    was invisible to every test of ``record_cycle`` itself. Fixed so the
    function's own contract holds without depending on who calls it.
    """
    cluster = NewsCluster(cluster_id="c1", event_class=EventClass.RECALL,
                          items=[_item()])
    naive_now = dt.datetime(2026, 9, 3, 16, 0)  # no tzinfo; first_seen is UTC

    summary = news_store.record_cycle(conn, [], [cluster], now=naive_now)

    assert summary.ok is True, "a scoring failure must not fail the whole cycle"
    assert summary.clusters == 0, "the unscoreable cluster was not written"
    assert summary.skipped_clusters == 1
    assert _rows(conn, "news_cluster") == 0
    assert _rows(conn, "news_cluster_member") == 0


def test_one_unscoreable_cluster_does_not_drop_the_others(conn, monkeypatch):
    """Requirement zero, the other direction: one cluster that fails to score
    must not take the rest of the cycle's news -- including a cluster that
    scores fine -- down with it. The same "one bad row" tolerance this module
    already gives ``news_item`` writes.
    """
    good = NewsCluster(cluster_id="c-good", event_class=EventClass.RECALL,
                       items=[_item()])
    bad = NewsCluster(cluster_id="c-bad", event_class=EventClass.RECALL,
                      items=[_item("cnbc:2", source="cnbc")])

    real_score_cluster = news_store.score_cluster

    def _flaky(cluster, now, *, ceiling=1.0):
        if cluster.cluster_id == "c-bad":
            raise ValueError("simulated non-sqlite scoring failure")
        return real_score_cluster(cluster, now, ceiling=ceiling)

    monkeypatch.setattr(news_store, "score_cluster", _flaky)

    summary = news_store.record_cycle(conn, [], [good, bad], now=T0)

    assert summary.ok is True
    assert summary.clusters == 1, "the good cluster must still be recorded"
    assert summary.skipped_clusters == 1
    assert _rows(conn, "news_cluster") == 1
    assert conn.execute(
        "SELECT cluster_id FROM news_cluster").fetchone()[0] == "c-good"
    assert _rows(conn, "news_item") == 2, (
        "raw items for BOTH clusters are recorded regardless of whether "
        "their cluster could be scored")
