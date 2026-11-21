"""Write down the news the trading loop has always read and thrown away.

**The defect this exists for.** ``news_item``, ``news_cluster`` and
``news_cluster_member`` have been in ``schema.sql`` since the first version,
with considered columns and a deterministic natural key. Nothing ever wrote to
them: ``grep -rn "INSERT INTO news_item" src/`` returned nothing and the live
ledger held 0 rows in all three, while the loop polled ~486 items and built
~299 clusters every 60 seconds and discarded every one at the end of the tick.
So the one question the operator actually asked -- *does a headline arriving
lead the price?* -- could not be asked of this system at all, and every day it
stayed that way destroyed another session of evidence that cannot be
re-fetched: a rolling RSS feed does not remember last Tuesday.

**What it does not do.** It writes. It decides nothing, it is read by no
decision path, and it runs after ``engine.tick`` has returned (see
``Application._record_news``). Recording news is not a claim that news trades:
price-triggered shock trading was measured at 42.5-47.2% continuation against
a ~53% break-even and the fade failed out of sample, and nothing here changes
that. This only makes the untested hypothesis testable later.

**Idempotence.** ``news_id`` is ``{source}:{guid}`` -- deterministic, so the
same story re-read on 390 consecutive cycles and again after a restart is one
row. ``cluster_id`` is ``{title_hash}-{epoch}`` of a cluster's earliest item,
and membership is keyed ``(cluster_id, news_id)``. Every write is
``INSERT ... ON CONFLICT``; none of them can duplicate.

**Two columns are deliberately never rewritten.** ``news_item.recorded_at`` is
the *first* time the bot saw the item, which is the only arrival instant this
table has for the items whose feed publishes no timestamp at all. And a
cluster's four score columns move only upward, because ``d_component`` is a
recency decay: re-scored every cycle, a story that peaked at 0.41 would be
filed as 0.02 an hour later and the recorded number would be the one no trigger
ever saw. Both rules are in the DDL comments beside the columns.

**What it costs, measured rather than modelled.** Twelve consecutive cycles
against the real sixteen feeds at the live 60-second cadence, 2026-09-18:

* 486 items polled every cycle, 300-311 clusters built every cycle.
* **12.6 new ``news_item`` rows per cycle** -- the other 473 collapse onto the
  rows already there, which is the deterministic key doing its job.
* write time **11.2 ms median, ~15 ms p90, 80.7 ms worst** of a 60,000 ms
  cadence: 0.019% of the loop, spent after the tick has returned.
* on disk, including both of this table's indexes: **562 B per item row**,
  158 B per cluster, 169 B per membership.
* extrapolated over 390 cycles: **~5,000 item rows, ~350 new clusters and
  ~4,800 memberships a day, about 3.7 MB -- roughly 77 MB a month.**

**A caveat that dominates that number.** 121 of the 141 new rows in that run
came from one source. ``bing_news`` delivers its links through
``bing.com/news/apiclick.aspx?...&tid=<token>``, and the token is regenerated
on every request -- so its 11 items get 11 brand-new ``news_id`` values every
cycle and can never deduplicate: 132 rows for 13 distinct headlines. That is
~4,290 phantom rows a day, ~86% of this table's growth and ~85% of its disk,
and worse than the disk, it means a naive ``COUNT(*)`` over arrivals reads 11
fabricated stories a minute. The fix belongs in ``data.sources.parse_rss``
(key on the unwrapped target URL, which ``origin_from_url`` already extracts),
not here: a storage layer that mints its own identifier would leave the ledger
and the running system calling different things the same story. Until then,
``title_hash`` -- which the schema already indexes -- is the handle any study
must deduplicate on. Without that source the whole record costs ~0.57 MB a
day, ~12 MB a month.

**Local disk is the primary store.** Nothing here reaches Postgres --
``storage.postgres`` deliberately excludes these tables -- so the mirror being
down costs this nothing.

**It never raises.** A cycle never raises, and the last stage of a cycle that
has already decided and already traded is the last place to start.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import time
from dataclasses import dataclass

from tbot.data.news import NewsCluster, NewsItem, score_cluster
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "NewsWriteSummary",
    "record_cycle",
]

_ITEM_SQL = """
INSERT INTO news_item
    (news_id, source, origin_domain, url, title, published_ts, ts_kind,
     ts_precision, title_hash, recorded_at, first_title, first_published_ts)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(news_id) DO UPDATE SET
    source        = excluded.source,
    origin_domain = excluded.origin_domain,
    url           = excluded.url,
    title         = excluded.title,
    published_ts  = COALESCE(excluded.published_ts, news_item.published_ts),
    ts_kind       = CASE WHEN excluded.published_ts IS NOT NULL
                        THEN excluded.ts_kind ELSE news_item.ts_kind END,
    ts_precision  = CASE WHEN excluded.published_ts IS NOT NULL
                        THEN excluded.ts_precision ELSE news_item.ts_precision END,
    title_hash    = excluded.title_hash,
    title_changed_at = COALESCE(
        news_item.title_changed_at,
        CASE WHEN excluded.title IS NOT news_item.title
                  OR (excluded.published_ts IS NOT NULL
                      AND news_item.published_ts IS NOT NULL
                      AND excluded.published_ts IS NOT news_item.published_ts)
             THEN excluded.recorded_at END)
"""
# `recorded_at` is absent from the DO UPDATE on purpose: see the module
# docstring and the column's own comment in schema.sql. It is first-seen.
#
# DATA-3 (21 Nov 2026): the same is now true of what the item FIRST said.
# `first_title` and `first_published_ts` are written by the INSERT only and are
# absent from the DO UPDATE, so `title` and `published_ts` (the latest, which
# `llm/jev_inputs.py` reads and drops after its `as_of`) can be rewritten by a
# re-stamped item (cnbc: 1,090 of 2,520 rows since 1 Oct) without the first
# headline being lost. `title_changed_at` is the first time a re-read changed
# the title or moved a stamp the item already had (`excluded.recorded_at` is
# this sighting's time); it is kept once set. **Read it as "the item was re-sent
# changed", not "the headline changed"**: a stamp-only move sets it too (the
# 1,090 cnbc rows are re-stamps). A headline change is `first_title IS NOT NULL
# AND first_title != title`. A stamp that ARRIVES for an item
# first seen without one is not a change of an instant, and a re-read with no
# stamp changes nothing. A row written before v23 has NULL `first_*`: it never
# knew them and is not handed the current title as if it were its first (unknown
# is not zero).
#
# `published_ts`/`ts_kind`/`ts_precision` move together and only when the new
# sighting actually HAS an instant. Unknown is not zero, and it is not a
# license to overwrite a known instant either: the same item re-read after its
# feed briefly drops the date (or delivers a naive one, which `_utc_iso` above
# already maps to NULL) would otherwise erase an already-known arrival time --
# the one fact this table exists to keep for the sources worst at giving it. A
# later sighting that DOES carry a real instant still replaces the stored one,
# including a different one: that is a source correcting itself, not noise.

_CLUSTER_SQL = """
INSERT INTO news_cluster
    (cluster_id, first_seen, event_class, r_component, c_component,
     d_component, confidence, recorded_at)
VALUES (?,?,?,?,?,?,?,?)
ON CONFLICT(cluster_id) DO UPDATE SET
    first_seen  = CASE WHEN {first_seen_earlier} THEN excluded.first_seen
                       ELSE news_cluster.first_seen END,
    event_class = excluded.event_class,
    r_component = CASE WHEN {raw_rises} THEN excluded.r_component
                       ELSE news_cluster.r_component END,
    c_component = CASE WHEN {raw_rises} THEN excluded.c_component
                       ELSE news_cluster.c_component END,
    d_component = CASE WHEN {raw_rises} THEN excluded.d_component
                       ELSE news_cluster.d_component END,
    confidence  = CASE WHEN {capped_rises} THEN excluded.confidence
                       ELSE news_cluster.confidence END
WHERE {raw_rises} OR {capped_rises} OR {first_seen_earlier}
""".format(
    capped_rises="excluded.confidence > COALESCE(news_cluster.confidence, -1.0)",
    raw_rises=("excluded.r_component * excluded.c_component * excluded.d_component"
               " > COALESCE(news_cluster.r_component * news_cluster.c_component"
               " * news_cluster.d_component, -1.0)"),
    # UTC ISO-8601 text sorts by instant (see `_utc_iso` and
    # `test_a_published_timestamp_is_stored_in_utc_so_text_sorts_by_instant`),
    # so a plain TEXT comparison is a correct chronological one here.
    first_seen_earlier="excluded.first_seen < news_cluster.first_seen",
)
# Two peak rules, one per column group, and they are kept apart on purpose.
#
# `confidence` is the peak AFTER the capability ceiling -- the value a trigger
# could actually have fired on. R, C and D are the peak of the RAW product,
# before the ceiling. They used to move only when the capped confidence rose,
# so a story first scored on a degraded cycle (confidence 0.0 at L2/L1/L0, full
# components) had its components overwritten by the first healthy re-score --
# decayed, but above 0.0 -- and `/api/blockers`' "the peak confidence it ever
# reached" (`max(r*c*d)`) answered 0.1527 for a story that reached 0.2152: the
# source list's measured ceiling depended on whether the story was still in the
# feed when the ladder recovered (BLIND-RUN-BCD-W5, survivor 6). The reverse
# was lost too: a stronger raw read during an outage never landed at all.
#
# Idempotent either way: replaying the same cycle offers the same values and
# neither comparison is strict-greater, so nothing is written twice. On a
# healthy run with nothing degraded the two peaks coincide and R, C and D still
# "move together with the confidence they produced".
#
# `first_seen` moves only EARLIER, on its own condition, independent of the
# R/C/D peak rules above. It used to be excluded from the UPDATE entirely, on
# the premise that a cluster_id's first_seen "cannot change" -- true only
# while cluster_id was reminted from whichever item happened to seed a batch.
# Once `cluster_items` started resolving a stable cluster_id across cycles
# (`_resolve_cluster_id`, data-feeds#4), the premise broke: a window sliding
# an old member out and a genuinely earlier item joining late is exactly the
# scenario that fix keeps a stable id FOR, and the in-memory `first_seen` on
# that later cycle reads correctly earlier -- but R, C and D typically do NOT
# rise then (age goes up, D goes down), so gating first_seen on the same
# `raw_rises OR capped_rises` condition would have frozen it at whatever the
# first-recorded cycle happened to see, forever, for that cluster_id. A LATER
# offered first_seen is never accepted (a member ageing out of the batch is
# not evidence the story broke later than already recorded); only a genuinely
# EARLIER one is. `recorded_at` is not updated because it is the first write.
# `event_class` is the latest classification, as before.

_MEMBER_SQL = """
INSERT INTO news_cluster_member (cluster_id, news_id) VALUES (?,?)
ON CONFLICT(cluster_id, news_id) DO NOTHING
"""


@dataclass(frozen=True, slots=True)
class NewsWriteSummary:
    """What one cycle's news write actually did.

    ``ok`` is False when the batch could not be written at all. The counts are
    of rows *offered* to SQLite, not of rows created: almost every item on
    almost every cycle is an upsert onto a row that already exists, which is
    the entire point of the deterministic key.
    """

    items: int = 0
    clusters: int = 0
    members: int = 0
    skipped_clusters: int = 0
    """Clusters not recorded this cycle: no usable ``first_seen`` (the column
    is NOT NULL and an invented arrival time is worse than an absent cluster),
    or ``score_cluster`` itself raised. Either way counted and named in the
    log rather than silently dropped or allowed to fail the whole cycle."""
    failed_rows: int = 0
    """Rows the row-by-row retry could still not write. Never silent."""
    elapsed_ms: float = 0.0
    ok: bool = True


def _utc_iso(value: dt.datetime | None, *, what: str) -> str | None:
    """A timestamp as UTC ISO text, or ``None`` when its instant is unknown.

    A naive datetime is an error, not a default-to-UTC. Relabelling one as UTC
    invents an instant that could be wrong by up to 26 hours, and these columns
    are compared as TEXT -- the same shape that made every shadow prediction
    resolve inside its own cycle. An unknown instant is stored as NULL, which
    downstream must read as "no arrival time", not as the epoch.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        log.warning("news: %s has a naive timestamp %s; stored as NULL rather "
                    "than guessed as UTC", what, value)
        return None
    return value.astimezone(dt.UTC).isoformat()


def _item_row(item: NewsItem, now_iso: str) -> tuple:
    """One ``news_item`` row.

    ``published_ts`` may be NULL and the item is still stored, with the
    ``ts_kind`` its source declared. Dropping those would silently delete the
    feeds that publish no date, and defaulting the date to now would make an
    item of unknown age look like breaking news -- which is the one mistake
    that matters most to the hypothesis this table exists to test.
    """
    published = _utc_iso(item.published_ts, what=f"item {item.news_id}")
    return (
        str(item.news_id),
        str(item.source),
        item.origin_domain,
        item.url,
        str(item.title),
        published,
        str(item.ts_kind),
        str(item.ts_precision),
        item.title_hash,
        now_iso,
        str(item.title),
        published,
    )


def _executemany(conn: sqlite3.Connection, sql: str,
                 rows: list[tuple]) -> int:
    """Write ``rows``, falling back to one at a time if the batch fails.

    One malformed row must not discard a whole cycle's news. A batch that
    raises is retried row by row so the rest still land; what is still
    unwritable is counted and logged rather than swallowed. Returns the number
    of rows that could not be written.
    """
    if not rows:
        return 0
    try:
        conn.executemany(sql, rows)
        return 0
    except sqlite3.Error as exc:
        log.warning("news: batch of %d row(s) failed (%s); retrying "
                    "individually", len(rows), exc)
    failed = 0
    for row in rows:
        try:
            conn.execute(sql, row)
        except sqlite3.Error as exc:
            failed += 1
            log.warning("news: row not written: %s: %.120s", exc, row)
    return failed


def record_cycle(conn: sqlite3.Connection,
                 items: list[NewsItem] | tuple[NewsItem, ...],
                 clusters: list[NewsCluster] | tuple[NewsCluster, ...],
                 *, now: dt.datetime, ceiling: float = 1.0
                 ) -> NewsWriteSummary:
    """Record one cycle's news. Idempotent, and it never raises.

    ``items`` is the raw batch the poller returned -- including the items
    ``cluster_items`` dropped for having no timestamp or for not being about
    this symbol, because "what the bot saw" is the record, not "what survived
    the filter". ``clusters`` is what the engine actually scored.

    Every item named by a cluster is written to ``news_item`` whether or not it
    appears in ``items``: ``PRAGMA foreign_keys`` is ON, so a membership row
    whose item is missing would be rejected, and a caller holding clusters but
    no raw batch (a replay, a test) must still produce a consistent record.

    ``now`` and ``ceiling`` must be the cycle's own -- ``result.at`` and
    ``result.level.confidence_ceiling`` -- so the confidence stored is
    byte-identical to the one ``engine.tick`` computed rather than a second,
    slightly later opinion. Data provenance travels with the result; two
    numbers for one cluster on one cycle is exactly the discrepancy nobody
    investigates.
    """
    started = time.monotonic()
    now_iso = utcnow_iso()

    # Deduplicated on the natural key before SQLite sees it. One story reaches
    # us through several feeds under one news_id only when the feeds agree on
    # the guid; more usefully, the same item appears in `items` and again in a
    # cluster's membership, and offering the same key twice inside one
    # `executemany` is wasted work.
    by_id: dict[str, NewsItem] = {}
    for item in items or ():
        by_id[str(item.news_id)] = item
    for cluster in clusters or ():
        for item in cluster.items:
            by_id.setdefault(str(item.news_id), item)

    cluster_rows: list[tuple] = []
    member_rows: list[tuple] = []
    skipped = 0
    for cluster in clusters or ():
        first = _utc_iso(cluster.first_seen,
                         what=f"cluster {cluster.cluster_id}")
        if first is None:
            # NOT NULL, and there is no honest value to put there. Counted and
            # logged; its members are skipped with it so the record stays
            # referentially whole.
            skipped += 1
            log.debug("news: cluster %s has no arrival time; not recorded",
                      cluster.cluster_id)
            continue
        try:
            score = score_cluster(cluster, now, ceiling=ceiling)
        except Exception as exc:
            # `record_cycle` is documented as never raising, and this is the
            # last stage of a cycle that has already decided and already
            # traded -- not a place to discover a naive `now` or any other
            # non-sqlite failure for the first time. One cluster that cannot
            # be scored is skipped and logged, the same tolerance the item
            # writes below already get for one malformed row; the rest of the
            # cycle's news still lands.
            skipped += 1
            log.warning("news: cluster %s could not be scored (%s); not "
                        "recorded", cluster.cluster_id, exc)
            continue
        cluster_rows.append((
            str(cluster.cluster_id), first, str(cluster.event_class),
            score.r, score.c, score.d, score.confidence, now_iso,
        ))
        member_rows.extend(
            (str(cluster.cluster_id), str(i.news_id)) for i in cluster.items)

    item_rows = [_item_row(i, now_iso) for i in by_id.values()]
    if not item_rows and not cluster_rows:
        return NewsWriteSummary(skipped_clusters=skipped)

    failed = 0
    try:
        with write_lock():
            # One transaction for the whole cycle. The connection is opened
            # autocommit (`isolation_level=None`), so without this each of the
            # ~486 upserts would be its own transaction and its own fsync --
            # measured at 40x the cost of the batched form on this machine.
            # `in_transaction` because the same shared connection is used by
            # every other writer and a nested BEGIN raises.
            outer = conn.in_transaction
            if not outer:
                conn.execute("BEGIN")
            try:
                # Items first: the membership rows have a foreign key onto
                # them and `PRAGMA foreign_keys` is ON.
                failed += _executemany(conn, _ITEM_SQL, item_rows)
                failed += _executemany(conn, _CLUSTER_SQL, cluster_rows)
                failed += _executemany(conn, _MEMBER_SQL, member_rows)
            except BaseException:
                if not outer:
                    conn.execute("ROLLBACK")
                raise
            if not outer:
                conn.execute("COMMIT")
    except Exception as exc:
        # sqlite3.Error covers the ordinary cases (a closed or locked
        # connection). Widened to Exception so this stage genuinely never
        # raises, matching its own docstring, rather than only when the
        # failure happens to be sqlite's own error type -- the same gap that
        # let a non-sqlite `score_cluster` failure escape from this function
        # before the try/except a few lines up was added.
        log.warning("news not recorded this cycle: %s", exc)
        return NewsWriteSummary(
            skipped_clusters=skipped, ok=False,
            elapsed_ms=(time.monotonic() - started) * 1000.0)

    offered = len(item_rows) + len(cluster_rows) + len(member_rows)
    # `ok` means "the cycle's news is on disk", not merely "no exception
    # escaped". A batch that raises is retried row by row (`_executemany`)
    # so one malformed row does not cost the other 485 -- but if literally
    # every offered row then failed too (a lock held for the whole retry, a
    # connection about to be closed), nothing landed, and that is exactly the
    # case `ok` exists to distinguish from a healthy write.
    ok = failed < offered if offered else True
    return NewsWriteSummary(
        items=len(item_rows), clusters=len(cluster_rows),
        members=len(member_rows), skipped_clusters=skipped,
        failed_rows=failed, ok=ok,
        elapsed_ms=(time.monotonic() - started) * 1000.0,
    )
