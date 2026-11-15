"""The news the loop had always thrown away is now written down.

Every test here is named after what would go wrong. The defect these guard is
not a subtle one: ``news_item``, ``news_cluster`` and ``news_cluster_member``
had been in ``schema.sql`` since the first version with 0 rows, and
``grep -rn "INSERT INTO news_item" src/`` returned nothing, while the loop
read ~486 items and built ~299 clusters every 60 seconds and discarded all of
it. A rolling feed does not remember last Tuesday, so the evidence for the one
question the operator asked -- does a headline arriving lead the price? -- was
being destroyed a session at a time.
"""
import ast
import datetime as dt
import pathlib
from typing import ClassVar

import httpx
import pytest
import respx

from tbot import app as app_mod
from tbot.config import DEFAULTS, load_config
from tbot.data.news import (
    EventClass,
    NewsCluster,
    NewsItem,
    TimestampKind,
    TimestampPrecision,
    cluster_items,
    score_cluster,
)
from tbot.data.sources import NEWS_SOURCES, NewsPoller
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.storage import news_store
from tbot.storage.db import connect, migrate

T0 = dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla news</title><pubDate>Thu, 03 Sep 2026 13:45:00 GMT</pubDate>
<guid>g1</guid></item></channel></rss>"""


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "news.sqlite3")
    migrate(c)
    yield c
    c.close()


def _item(news_id="electrek:1", *, source="electrek", title="Tesla recalls the Cybertruck",
          published_ts=T0, **kw) -> NewsItem:
    return NewsItem(news_id=news_id, source=source, title=title,
                    published_ts=published_ts, **kw)


def _rows(conn, table) -> int:
    return conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]


# ------------------------------------------------- the items, and their keys
def test_a_re_read_item_does_not_duplicate_the_row(conn):
    """Every feed is re-read every 60 seconds and carries mostly the same
    items. Measured live: 486 items polled per cycle, of which 0 to 15 are
    new. Without a deterministic natural key that is ~190,000 rows a day for a
    few hundred distinct stories, and the table stops being a record of what
    arrived and becomes a record of how often we asked.
    """
    item = _item()
    for _ in range(5):
        summary = news_store.record_cycle(conn, [item], [], now=T0)
        assert summary.ok
    assert _rows(conn, "news_item") == 1


def test_a_re_read_item_stops_looking_like_it_arrived_a_minute_ago(conn):
    """`recorded_at` is the FIRST observation and must survive the upsert.

    For an item whose feed publishes no date it is the only arrival time this
    table has. Rewriting it on every re-read would stamp every story in the
    world with the current cycle, forever -- so a study of "what did the bot
    know at 09:47" would find that it knew everything.
    """
    item = _item()
    news_store.record_cycle(conn, [item], [], now=T0)
    first = conn.execute("SELECT recorded_at FROM news_item").fetchone()[0]

    # A later cycle re-reads the same item with a corrected headline.
    news_store.record_cycle(
        conn, [_item(title="Tesla recalls the Cybertruck (updated)")], [],
        now=T0 + dt.timedelta(minutes=30))
    row = conn.execute("SELECT recorded_at, title FROM news_item").fetchone()
    assert row["recorded_at"] == first, (
        "recorded_at is the first sighting; the upsert must not move it")
    assert row["title"].endswith("(updated)"), "the content itself still updates"


def test_an_item_with_no_timestamp_is_stored_with_its_ts_kind_not_dropped(conn):
    """Unknown is not zero, and it is not a dropped row either.

    A feed that publishes no date still told us something arrived. Dropping it
    deletes the sources that are worst at timestamps; defaulting the date to
    now makes an item of unknown age look like breaking news, which is the one
    error that would most flatter the hypothesis this table exists to test.
    """
    summary = news_store.record_cycle(
        conn, [_item(published_ts=None, ts_kind=TimestampKind.SEEN,
                     ts_precision=TimestampPrecision.DAY)], [], now=T0)
    assert summary.items == 1 and summary.ok

    row = conn.execute(
        "SELECT published_ts, ts_kind, ts_precision, recorded_at "
        "FROM news_item").fetchone()
    assert row["published_ts"] is None, "an absent instant is NULL, never the clock"
    assert row["ts_kind"] == "seen"
    assert row["ts_precision"] == "day"
    assert row["recorded_at"], "when we saw it is still known and still recorded"


def test_a_naive_published_timestamp_is_not_silently_relabelled_utc(conn):
    """A naive datetime is an error, not a default-to-UTC.

    Relabelling one invents an instant that can be wrong by up to 26 hours, and
    these columns are compared as TEXT -- the same shape that made every shadow
    prediction resolve inside its own cycle. So the instant is unknown, and
    unknown is NULL.
    """
    news_store.record_cycle(
        conn, [_item(published_ts=dt.datetime(2026, 9, 3, 13, 45))], [], now=T0)
    assert conn.execute(
        "SELECT published_ts FROM news_item").fetchone()[0] is None


def test_a_published_timestamp_is_stored_in_utc_so_text_sorts_by_instant(conn):
    """The shadow-prediction bug, in a different table.

    SQLite compares these as TEXT and an ISO string does not sort by instant
    across offsets: `2026-09-18T11:54:00-04:00` sorts before a UTC
    `2026-09-18T14:40:00+00:00` although it is the later moment. An event study
    ordering headlines by `published_ts` would read them backwards.
    """
    eastern = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)          # 13:45 UTC
    news_store.record_cycle(conn, [_item(published_ts=eastern)], [], now=T0)
    stored = conn.execute("SELECT published_ts FROM news_item").fetchone()[0]
    assert stored.endswith("+00:00"), stored
    assert dt.datetime.fromisoformat(stored) == eastern

    news_store.record_cycle(conn, [_item(news_id="cnbc:2", source="cnbc",
                                         published_ts=T0 + dt.timedelta(hours=1))],
                            [], now=T0)
    ordered = [r[0] for r in conn.execute(
        "SELECT news_id FROM news_item ORDER BY published_ts")]
    assert ordered == ["electrek:1", "cnbc:2"]


def test_an_item_the_clustering_dropped_is_still_recorded(conn):
    """`cluster_items` keeps only items that are timestamped AND about Tesla.

    Recording only what survived that filter would make the table a record of
    the filter rather than of the feeds. "What the bot saw" is the evidence;
    what it chose to score is a separate, later question.
    """
    unstamped = _item("bing_news:1", source="bing_news", published_ts=None)
    off_topic = _item("cnbc:2", source="cnbc", title="Ford opens a plant")
    scored = _item("electrek:3")
    batch = [unstamped, off_topic, scored]
    assert len(cluster_items(batch)) == 1, "only one of the three is clusterable"

    news_store.record_cycle(conn, batch, cluster_items(batch), now=T0)
    assert _rows(conn, "news_item") == 3
    assert _rows(conn, "news_cluster") == 1


# ------------------------------------------------------------- the clusters
def test_a_clusters_recorded_confidence_is_its_peak_not_its_decayed_tail(conn):
    """`d_component` is a recency decay, so re-scoring every cycle only ever
    lowers a cluster's confidence.

    "Latest wins" would file a story that peaked at its arrival as the number
    it had decayed to hours later, and the recorded value would be the one no
    trigger ever saw -- which is precisely the value a study of "would this
    have fired?" needs.
    """
    cluster = NewsCluster(cluster_id="c1", items=[_item()],
                          event_class=EventClass.RECALL)
    news_store.record_cycle(conn, [], [cluster], now=T0)
    peak = conn.execute("SELECT confidence, d_component FROM news_cluster").fetchone()

    news_store.record_cycle(conn, [], [cluster], now=T0 + dt.timedelta(hours=6))
    later = conn.execute("SELECT confidence, d_component FROM news_cluster").fetchone()

    assert score_cluster(cluster, T0 + dt.timedelta(hours=6)).confidence < peak[0], (
        "the fixture must actually decay, or this test proves nothing")
    assert later["confidence"] == peak["confidence"]
    assert later["d_component"] == peak["d_component"], (
        "R, C and D move together with the confidence they produced")
    assert _rows(conn, "news_cluster") == 1


def test_a_stable_cluster_id_does_not_freeze_first_seen_at_a_too_late_value(conn):
    """REST3-7 review finding: once `cluster_id` is stable across cycles
    (data-feeds#4), `news_cluster.first_seen` must be able to move earlier
    too when a genuinely earlier item joins late -- gating the update on the
    same "R/C/D peak rose" condition as the score columns froze it at
    whatever the first-recorded cycle happened to see, forever, because ageing
    an early member out and adding a later-discovered earlier one typically
    LOWERS the raw product (D falls as age grows) even though the in-memory
    `first_seen` is now more correct.

    Reproduces the reviewer's own scenario through the real
    `cluster_items` + `record_cycle` round trip, using the same three-headline
    family `test_the_same_story_keeps_its_cluster_id_when_a_different_item_
    seeds_it` (`tests/test_a_story_reseeded_or_restamped_each_cycle.py`) uses
    to prove the id itself stays stable.
    """
    x = _item("cnbc:x", source="cnbc",
              title="Tesla recalls 12,000 Model Y vehicles over suspension",
              published_ts=T0)
    y = _item("marketwatch:y", source="marketwatch",
              title="Tesla is recalling 12,000 Model Y cars for suspension "
                    "issue",
              published_ts=T0 + dt.timedelta(minutes=25))
    cycle_1 = cluster_items([x, y])
    assert len(cycle_1) == 1, "the two headlines did not cluster"
    news_store.record_cycle(conn, [x, y], cycle_1,
                            now=T0 + dt.timedelta(minutes=25))
    recorded_1 = conn.execute(
        "SELECT first_seen FROM news_cluster").fetchone()["first_seen"]
    assert recorded_1 == T0.isoformat(), (
        "premise: the first cycle must actually record T0")

    # Cycle 2: x ages out of the batch; y reappears unchanged; z is a
    # genuinely earlier item joining for the first time. y is a member
    # already known from cycle 1, so `cluster_id` stays the same (the fix
    # this file's sibling test guards) -- and the in-memory first_seen
    # correctly moves to z's earlier instant.
    z = _item("electrek:z", source="electrek",
              title="Tesla issues Model Y suspension recall covering 12,000 "
                    "vehicles",
              published_ts=T0 - dt.timedelta(minutes=10))
    y_again = _item("marketwatch:y", source="marketwatch",
                    title="Tesla is recalling 12,000 Model Y cars for "
                          "suspension issue",
                    published_ts=T0 + dt.timedelta(minutes=25))
    cycle_2 = cluster_items([z, y_again])
    assert len(cycle_2) == 1, "the two headlines did not cluster"
    assert cycle_2[0].cluster_id == cycle_1[0].cluster_id, (
        "premise: cycle 2 must resolve to the SAME cluster_id as cycle 1, or "
        "this is not the scenario the fix keeps an id stable for")
    assert cycle_2[0].first_seen == T0 - dt.timedelta(minutes=10), (
        "premise: the in-memory cluster must already read the earlier "
        "instant, or this test proves nothing about the DB write")

    news_store.record_cycle(conn, [z, y_again], cycle_2,
                            now=T0 + dt.timedelta(minutes=25))
    recorded_2 = conn.execute(
        "SELECT first_seen FROM news_cluster").fetchone()["first_seen"]
    assert recorded_2 == (T0 - dt.timedelta(minutes=10)).isoformat(), (
        f"news_cluster.first_seen stayed frozen at {recorded_2}, the first "
        f"cycle's too-late value, instead of moving to the genuinely earlier "
        f"instant a later-arriving member revealed")
    assert _rows(conn, "news_cluster") == 1, "one stable cluster_id, one row"


def test_first_seen_never_moves_later_when_an_early_member_ages_out(conn):
    """The other direction of the same rule: an early member ageing out of a
    later batch must never push the recorded first_seen forward, since that
    is not evidence the story broke later than already known -- it is only
    evidence that a slow-moving window stopped carrying the old item.
    """
    x = _item("cnbc:x", source="cnbc",
              title="Tesla recalls 12,000 Model Y vehicles over suspension",
              published_ts=T0)
    y = _item("marketwatch:y", source="marketwatch",
              title="Tesla is recalling 12,000 Model Y cars for suspension "
                    "issue",
              published_ts=T0 + dt.timedelta(minutes=25))
    cycle_1 = cluster_items([x, y])
    news_store.record_cycle(conn, [x, y], cycle_1,
                            now=T0 + dt.timedelta(minutes=25))
    recorded_1 = conn.execute(
        "SELECT first_seen FROM news_cluster").fetchone()["first_seen"]
    assert recorded_1 == T0.isoformat()

    # Cycle 2: x has aged out; only y (a known member) is present, so the
    # in-memory cluster's own first_seen -- computed from THIS batch alone --
    # reads y's later instant. The DB must still keep the true, earlier T0.
    y_again = _item("marketwatch:y", source="marketwatch",
                    title="Tesla is recalling 12,000 Model Y cars for "
                          "suspension issue",
                    published_ts=T0 + dt.timedelta(minutes=25))
    cycle_2 = cluster_items([y_again])
    assert cycle_2[0].cluster_id == cycle_1[0].cluster_id
    assert cycle_2[0].first_seen == T0 + dt.timedelta(minutes=25), (
        "premise: this batch alone has no member older than y")

    news_store.record_cycle(conn, [y_again], cycle_2,
                            now=T0 + dt.timedelta(minutes=25))
    recorded_2 = conn.execute(
        "SELECT first_seen FROM news_cluster").fetchone()["first_seen"]
    assert recorded_2 == T0.isoformat(), (
        f"first_seen moved forward to {recorded_2} when x merely aged out of "
        f"the batch, though the true earliest instant {T0.isoformat()} was "
        f"already recorded")


def test_a_stronger_later_score_does_replace_the_first_one(conn):
    """The peak rule is a maximum, not a freeze. A second outlet picking the
    story up raises corroboration, and that is exactly the moment worth
    recording.
    """
    lone = NewsCluster(cluster_id="c1", items=[_item()])
    news_store.record_cycle(conn, [], [lone], now=T0)
    first = conn.execute("SELECT confidence, c_component FROM news_cluster").fetchone()

    corroborated = NewsCluster(cluster_id="c1", items=[
        _item(), _item("cnbc:2", source="cnbc", origin_domain="cnbc.com")])
    news_store.record_cycle(conn, [], [corroborated], now=T0)
    now = conn.execute("SELECT confidence, c_component FROM news_cluster").fetchone()

    assert now["confidence"] > first["confidence"]
    assert now["c_component"] > first["c_component"]


def test_a_cluster_member_is_written_even_when_its_item_was_not_in_the_batch(conn):
    """`PRAGMA foreign_keys` is ON, so a membership row whose item is missing
    is rejected outright -- and a replay or a test holding clusters but no raw
    batch would then record clusters with no members and never say so."""
    cluster = NewsCluster(cluster_id="c1", items=[
        _item(), _item("cnbc:2", source="cnbc")])
    summary = news_store.record_cycle(conn, [], [cluster], now=T0)

    assert summary.ok and summary.failed_rows == 0
    assert _rows(conn, "news_item") == 2
    assert _rows(conn, "news_cluster_member") == 2
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_re_clustered_story_does_not_duplicate_its_membership(conn):
    """The clustering is recomputed from scratch every single cycle."""
    cluster = NewsCluster(cluster_id="c1", items=[_item()])
    for _ in range(4):
        news_store.record_cycle(conn, [], [cluster], now=T0)
    assert _rows(conn, "news_cluster_member") == 1


def test_a_cluster_with_no_arrival_time_is_counted_rather_than_given_the_clock(conn):
    """`first_seen` is NOT NULL and there is no honest value to put in it.

    Back-filling it with the recorder's own clock would invent an arrival time
    for a story of unknown age -- and that invented time is exactly what a
    "news leads price" study would measure against. Counted, logged, and its
    members skipped with it so the record stays referentially whole.
    """
    cluster = NewsCluster(cluster_id="c1", items=[_item(published_ts=None)])
    summary = news_store.record_cycle(conn, [], [cluster], now=T0)

    assert summary.skipped_clusters == 1
    assert summary.clusters == 0
    assert _rows(conn, "news_cluster") == 0
    assert _rows(conn, "news_cluster_member") == 0
    assert _rows(conn, "news_item") == 1, "the item itself is still evidence"


def test_the_recorded_confidence_is_the_one_the_engine_computed(conn):
    """Two numbers for one cluster on one cycle is the discrepancy nobody
    investigates. The recorder re-scores with the cycle's own instant and the
    cycle's own ceiling, so it reproduces `Engine.tick` exactly rather than
    filing a second opinion taken a second later under the same key.
    """
    cluster = NewsCluster(cluster_id="c1", items=[_item()])
    # A degraded capability level caps what the news may claim, so the ceiling
    # is chosen low enough to actually bind -- an assertion about a cap that
    # was never reached proves nothing.
    engine_says = score_cluster(cluster, T0, ceiling=0.05)
    assert engine_says.capped_by == "capability_level"

    news_store.record_cycle(conn, [], [cluster], now=T0, ceiling=0.05)
    row = conn.execute(
        "SELECT r_component, c_component, d_component, confidence "
        "FROM news_cluster").fetchone()

    assert row["confidence"] == engine_says.confidence
    assert row["r_component"] == engine_says.r
    assert row["c_component"] == engine_says.c
    assert row["d_component"] == engine_says.d
    assert row["confidence"] == 0.05, "the capability ceiling is honoured"


# --------------------------------------------------------- failure is quiet
def test_one_unwritable_item_does_not_discard_the_whole_cycles_news(conn):
    """A batch that raises is retried row by row. Otherwise one malformed item
    out of 486 throws away the cycle's entire news, every cycle, in silence --
    a failing stage is recorded rather than raised.
    """
    bad = _item("bing_news:9", source="bing_news")
    object.__setattr__(bad, "origin_domain", {"not": "bindable"})
    summary = news_store.record_cycle(
        conn, [_item(), _item("cnbc:2", source="cnbc"), bad], [], now=T0)

    assert summary.ok, "the cycle's news still landed"
    assert summary.failed_rows == 1, "and the loss is counted, never silent"
    assert _rows(conn, "news_item") == 2


def test_a_failing_write_does_not_take_the_cycle_down(conn):
    """A cycle never raises, and the last stage of a cycle that has already
    decided and already traded is the last place to start."""
    conn.close()
    summary = news_store.record_cycle(conn, [_item()], [], now=T0)
    assert summary.ok is False
    assert summary.items == 0


def test_a_store_that_raises_something_other_than_sqlite_does_not_reach_the_loop():
    """The outer guard. `record_cycle` catches `sqlite3.Error`; anything else
    -- a broken test double, a driver that raises its own type -- must still
    stop at `_record_news`.
    """
    class _Exploding:
        in_transaction = False

        def execute(self, *a, **k):
            raise RuntimeError("the disk is on fire")

        executemany = execute

    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = _Exploding()
    app.config = load_config(env={})

    class _Engine:
        fetch_news = None
        last_clusters: ClassVar = [NewsCluster(cluster_id="c1", items=[_item()])]
    app.engine = _Engine()

    app._record_news(CycleResult(at=T0, level=Level.L4_FULL, market_open=True))


# --------------------------------------------------------- built AND called
def test_the_news_writer_is_called_from_the_cycle_not_merely_built(tmp_path):
    """The whole point. A component that is built, tested and never called is
    not a feature, and this table's schema, its key and its reader had all
    existed for months with nothing writing to it.

    So this drives a REAL application through a REAL cycle and then reads the
    ledger off disk. A unit test of `record_cycle` passes whether or not
    anything calls it, which is exactly how the last five of these shipped.
    """
    with respx.mock:
        for spec in NEWS_SOURCES:
            if spec.enabled:
                respx.get(spec.url).mock(
                    return_value=httpx.Response(200, content=RSS))
        app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path),
                             "TBOT_DRY_RUN": "true"})
        try:
            app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
            items = _rows(app.conn, "news_item")
            clusters = _rows(app.conn, "news_cluster")
            members = _rows(app.conn, "news_cluster_member")
        finally:
            app.close()

    assert items > 0, (
        "a real cycle wrote no news_item rows: the writer has no caller again")
    assert clusters > 0, "the clusters the cycle scored were thrown away"
    assert members > 0, "a cluster with no recorded membership is not evidence"


def test_the_news_write_runs_after_the_tick_not_inside_the_ingest_budget():
    """It must never spend the budget the decision needs.

    `engine.ingest_deadline_s` and `engine.deadline_s` are both measured from a
    clock started inside `tick` and read only there, so a stage that runs after
    `tick` has returned is outside both -- but only if it really runs there.
    """
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "Application")
    names = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert "_record_news" in names

    history = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                   and n.name == "_record_history")
    called = {n.func.attr for n in ast.walk(history)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_record_news" in called, (
        "the news writer must be reached from the same place the option book "
        "and the shadow loop are")

    run_once = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                    and n.name == "run_once")
    lines = {}
    for node in ast.walk(run_once):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert lines["_record_history"] > lines["tick"]


def test_the_engines_poller_keeps_the_batch_the_recorder_needs(tmp_path):
    """The raw items live for the length of one `tick` and then go: the engine
    keeps clusters and a count, and `cluster_items` has already dropped
    everything unstamped or off-topic. The poller is the only place the whole
    batch survives the tick, and it must still be the poller the engine holds
    -- `stage_deadline_s` and `max_workers` are the operator's two levers over
    the news stage and a wrapper would have hidden them.
    """
    with respx.mock:
        for spec in NEWS_SOURCES:
            if spec.enabled:
                respx.get(spec.url).mock(
                    return_value=httpx.Response(200, content=RSS))
        app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path),
                             "TBOT_DRY_RUN": "true"})
        try:
            poller = app.engine.fetch_news
            assert isinstance(poller, NewsPoller)
            assert poller.stage_deadline_s == float(
                app.config["news_stage_deadline_s"])
            assert poller.max_workers == int(app.config["news_max_concurrency"])
            assert poller.fetcher is app.fetcher
            assert poller.last_items == (), "nothing polled yet"

            app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
            assert poller.last_items, "the batch did not survive the tick"
        finally:
            app.close()


def test_the_repeat_write_guard_skips_when_identity_and_emptiness_agree(conn):
    """``_record_news``'s own guard mechanics, given the inputs it was written
    for: the poller's batch unchanged by identity *and* ``last_clusters``
    empty. This is a unit test of the guard's arithmetic, not a claim about
    what a real skipped cycle hands it today -- see
    ``test_a_skipped_poll_no_longer_suppresses_the_repeat_write_but_it_stays_idempotent``
    below for that, and why the two are no longer the same thing since
    ``Engine.tick`` stopped emptying ``last_clusters`` on a skip (survivor
    E1-11, BLIND-RUN-BCD-W1). Kept because the guard still exists and this is
    the input shape it still refuses on.
    """
    batch = [_item()]

    class _Poller:
        last_items: ClassVar = batch

    class _Engine:
        fetch_news = _Poller()
        last_clusters: ClassVar = []

    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = load_config(env={})
    app.engine = _Engine()
    result = CycleResult(at=T0, level=Level.L4_FULL, market_open=True)

    app._record_news(result)
    written = conn.execute("SELECT recorded_at FROM news_item").fetchone()[0]

    app._record_news(result)          # same list object, clusters still empty
    assert conn.execute(
        "SELECT recorded_at FROM news_item").fetchone()[0] == written
    assert _rows(conn, "news_item") == 1


def test_a_skipped_poll_no_longer_suppresses_the_repeat_write_but_it_stays_idempotent(
        conn, monkeypatch):
    """What a *real* skipped cycle hands ``_record_news`` today, end to end.

    Before survivor E1-11 was fixed, ``Engine.tick`` emptied ``last_clusters``
    on a skip, so the guard above (identity unchanged AND clusters empty)
    reliably caught a real skip and returned before any write. The fix keeps
    the previous, non-empty world instead (a skip is not a quiet cycle) --
    which means a real skip no longer satisfies "clusters empty", and the
    guard above no longer fires for it. ``docs/audit/review-W1-1.json``
    correctly found the *old* version of this test decorative: its
    hand-built ``last_clusters = []`` no longer describes what ``tick``
    actually produces on a skip, so it passed while the guard it claimed to
    protect had stopped firing in the real loop.

    That is a real, accepted cost of the E1-11 fix -- a few redundant
    upserts on every skipped cycle -- not a correctness bug: ``_ITEM_SQL``'s
    ``ON CONFLICT ... DO UPDATE`` deliberately excludes ``recorded_at``
    (first-seen semantics, see the comment beside it in ``news_store.py``),
    so the repeat write creates no row and changes no ``recorded_at``.
    Restoring the write-avoidance optimisation means changing
    ``Application._record_news``'s guard condition in ``app.py``, which is
    outside this group's files (``engine-1``/``engine-3``, not ``app-1``);
    it is tracked as a follow-up for whoever owns that file next, not
    silently fixed here.

    Mutation-relevant: if E1-11 regressed (``last_clusters`` emptied on a
    skip again), the spy below would see an *empty* second call instead of
    the stale, non-empty one, and the first assertion after the skip would
    fail.
    """
    from tests.test_blind_w1_engine import _item as engine_news_item
    from tests.test_blind_w1_engine import engine as make_engine
    from tests.test_blind_w1_engine import ladder_confirmed_up, snapshot_of
    from tests.test_risk_rules import quote as risk_quote

    calls: list[tuple[list, list]] = []
    real_record_cycle = news_store.record_cycle

    def spy(conn, items, clusters, **kw):
        calls.append((list(items), list(clusters)))
        return real_record_cycle(conn, items, clusters, **kw)

    monkeypatch.setattr(app_mod.news_store, "record_cycle", spy)

    midday = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
    snap = snapshot_of(risk_quote(), at=midday)
    batches = iter([[engine_news_item(1), engine_news_item(2)]])
    eng = make_engine(ladder_confirmed_up(midday), snap,
                      fetch_news=lambda _now: next(batches), now=midday)

    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = load_config(env={})
    app.engine = eng
    app._last_news_batch = ()

    r1 = eng.tick(midday)
    app._record_news(r1)
    assert len(calls) == 1 and calls[0][1], "premise: cycle 1 wrote real clusters"
    rows_after_first_write = _rows(conn, "news_item")
    recorded_at = conn.execute(
        "SELECT recorded_at FROM news_item LIMIT 1").fetchone()[0]

    eng.ingest_deadline_s = -1.0            # force the ingest-budget skip
    r2 = eng.tick(midday + dt.timedelta(minutes=1))
    assert eng.last_clusters, (
        "premise (E1-11): a skip keeps the stale world, not []")

    app._record_news(r2)

    assert len(calls) == 2, (
        "the app.py guard no longer suppresses the repeat write on a real "
        "skip -- expected today; see the docstring above")
    assert calls[1][1], (
        "and it re-offers the stale, NON-empty world -- an empty second "
        "call here would mean E1-11 (last_clusters emptied on a skip) had "
        "regressed")
    assert _rows(conn, "news_item") == rows_after_first_write, (
        "the repeat write must still create no new rows")
    assert conn.execute(
        "SELECT recorded_at FROM news_item LIMIT 1").fetchone()[0] == recorded_at, (
        "and must not touch recorded_at -- the DO UPDATE excludes it on "
        "purpose, which is what keeps the unsuppressed repeat write safe")


# ------------------------------------------------------------ the operator
def test_disabling_news_persistence_stops_recording(conn):
    """A component that cannot be turned off is a component whose cost cannot
    be measured."""
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = {**load_config(env={}), "news_persistence_enabled": False}

    class _Engine:
        fetch_news = None
        last_clusters: ClassVar = [NewsCluster(cluster_id="c1", items=[_item()])]
    app.engine = _Engine()

    app._record_news(CycleResult(at=T0, level=Level.L4_FULL, market_open=True))
    assert _rows(conn, "news_item") == 0


def test_the_switch_the_gate_reads_is_declared_to_the_operator():
    """A key read but not declared cannot be set by the operator, and the
    switch is then a lie in a docstring. `max_dte` was this mistake once
    already."""
    assert DEFAULTS["news_persistence_enabled"] is True
    assert load_config(env={"TBOT_NEWS_PERSISTENCE_ENABLED": "false"})[
        "news_persistence_enabled"] is False


def test_the_news_tables_are_no_longer_writerless():
    """The audit that started this. It is a structural check on purpose: it
    fails the build rather than asking anyone to remember."""
    src = pathlib.Path(news_store.__file__).read_text()
    assert "INSERT INTO news_item" in src
    assert "INSERT INTO news_cluster" in src
    assert "INSERT INTO news_cluster_member" in src


def test_nothing_in_the_decision_path_reads_these_tables():
    """This is a research record, not a signal.

    It is written after the cycle has decided and nothing feeds it back in.
    Price-triggered shock trading was measured at 42.5-47.2% continuation
    against a ~53% break-even and the fade failed out of sample at 52.7% with
    a 40.7% lower bound, so there is no edge here to wire up by accident: a
    table that has never held a row cannot have been studied, and a decision
    reading it would be acting on a hypothesis nobody has tested yet.

    Scoped to the decision path -- the engine, the models, the maths and the
    risk rules. `tbot/web` is deliberately NOT in it: the dashboard is
    read-only by rule and enforced by its own test, so rendering what was
    recorded is exactly what it is for, and a reader there must not fail this
    build.
    """
    root = pathlib.Path(app_mod.__file__).parent
    paths = [root / "engine.py"]
    for sub in ("compute", "shadow_learning/compute", "paper_trading/compute", "risk", "paper_trading/risk", "agents", "llm"):
        paths.extend((root / sub).rglob("*.py"))
    # The Jev sidecar's input reader (LLM-JEV) opens the ledger mode=ro to RECORD
    # views of stories; it is the one reader named here, and it is not the decision
    # path: nothing under engine/compute/risk imports it
    # (tests/test_jev_structure.py::test_a_trading_module_imported_the_shadow_sidecar)
    # and nothing it returns can reach an order.
    sidecar_reader = root / "llm" / "jev_inputs.py"
    readers = [p for p in paths
               if p != sidecar_reader
               and ("FROM news_item" in p.read_text()
                    or "FROM news_cluster" in p.read_text())]
    assert readers == [], (
        f"{[p.name for p in readers]} read the news record from the decision "
        f"path; that is a trade on an untested hypothesis and belongs behind "
        f"its own review")


def test_the_ledger_migrates_these_tables_from_cold(tmp_path):
    """Schema.sql is the only migration these tables have ever needed, and a
    writer that assumes columns a migrated ledger lacks writes nothing, in
    silence, forever."""
    c = connect(tmp_path / "cold.sqlite3")
    migrate(c)
    try:
        summary = news_store.record_cycle(
            c, [_item()], [NewsCluster(cluster_id="c1", items=[_item()])],
            now=T0)
        assert summary.ok and summary.items == 1 and summary.clusters == 1
    finally:
        c.close()


def test_an_empty_cycle_writes_nothing_and_says_so(conn):
    summary = news_store.record_cycle(conn, [], [], now=T0)
    assert summary.ok and summary.items == 0 and summary.clusters == 0
    assert _rows(conn, "news_item") == 0


def test_the_store_is_indifferent_to_a_row_factory_it_did_not_set(tmp_path):
    """Readers and writers are handed ledgers opened by scripts that never
    called `connect`, and a writer that quietly depended on `sqlite3.Row`
    would fail there -- the way `has_column` did, indexed by name against a
    plain tuple."""
    c = connect(tmp_path / "plain.sqlite3")
    migrate(c)
    c.row_factory = None
    try:
        assert news_store.record_cycle(
            c, [_item()], [NewsCluster(cluster_id="c1", items=[_item()])],
            now=T0).ok
    finally:
        c.close()
