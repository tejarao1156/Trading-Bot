# Supabase FREE tier as system of record for a real-time TSLA options paper-trading bot (limits, pausing, connections, Realtime, RLS/keys, Python client, timeseries) + SCD Type 2 and event-ledger schema design

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 39 findings, 16 recommendations, 20 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] Free plan quotas (pricing page): limit of 2 active projects; 500 MB database size on 'Shared CPU / 500 MB RAM'; 5 GB egress + 5 GB cached egress; 1 GB file storage; 50,000 MAU; Realtime 200 concurrent connections and 2 million messages/month; 500,000 Edge Function invocations; log retention 1 day (API & DB) / 1 hour (Auth audit); 'Free projects are paused after 1 week of inactivity'; automatic bac

kups and branching 'Not included'; community support.

- Source: https://supabase.com/pricing
- Dated: accessed 2026-09-03
- Notes: Pro for comparison: from $25/month, 8 GB disk, 250 GB egress, 7-day logs, daily backups kept 7 days.

### 2. [high] Free projects are paused after 'low activity over a 7-day period'; 'a few user requests to the database each day over the previous week is enough' to prevent pausing; restore is a manual 'Resume project' click in the dashboard; 'there is a 1-year window to restore the project on the platform from within Supabase Studio'; 'Paid projects cannot be paused'.

- Source: https://supabase.com/docs/guides/platform/free-project-pausing
- Dated: accessed 2026-09-03
- Notes: Official page does NOT say whether direct Postgres connections (not via API) count as activity. Third-party blogs claim one-click restore is disabled after 90 days paused (backup download only) — not found in the official doc; treat as unverified.

### 3. [high] A paused project can be restored programmatically: Management API POST https://api.supabase.com/v1/projects/{ref}/restore, authenticated with a Personal Access Token (scope projects:write) — returns 200 with empty body; 429 on rate limit. Management API standard rate limit is 120 requests/minute per user+scope.

- Source: https://supabase.com/docs/reference/api/v1-restore-a-project
- Dated: accessed 2026-09-03
- Notes: Rate limit figure from https://supabase.com/docs/reference/api/introduction. PAT is a highly privileged secret — keep off the bot host if possible.

### 4. [high] Fair Use Policy (Billing FAQ): when a Free org exceeds quotas it gets one grace period; afterwards 'if you exceed your plan limits again, you will not receive another grace period'. Restrictions may include 'Pausing projects', 'Switching databases to read-only mode', 'Disabling new project launches/transfers', and 'Responding with a 402 status code for all API requests'. Restrictions lift when quo

ta refills next billing cycle or on upgrade.

- Source: https://supabase.com/docs/guides/platform/billing-faq
- Dated: accessed 2026-09-03

### 5. [high] Free Plan projects automatically enter read-only mode when database size (pg_database_size across databases — data + indexes + materialized views, not disk/WAL) exceeds 500 MB. Deleting rows does not reclaim space until VACUUM; 'VACUUM FULL' locks the table; bloat can be inspected with 'npx supabase inspect db bloat --linked'.

- Source: https://supabase.com/docs/guides/platform/database-size
- Dated: accessed 2026-09-03
- Notes: Dropping whole partitions returns space immediately without VACUUM FULL — a key argument for partitioned snapshot tables.

### 6. [high] Free plan compute is 'Nano (free)': Shared CPU, up to 0.5 GB memory, max DB size 500 MB, 60 direct database connections, 200 pooler connections, disk 250 IOPS baseline / 11,800 burst, 5 MB/s baseline / 261 MB/s burst throughput; 'Compute resources on the Free plan are subject to change'. Micro (~$10/mo) doubles memory and IOPS baseline (500) with the same 60/200 connection limits.

- Source: https://supabase.com/docs/guides/platform/compute-and-disk
- Dated: accessed 2026-09-03

### 7. [high] Connection methods: Direct connection db.<ref>.supabase.co:5432 is IPv6 by default (IPv4 only with paid add-on); Supavisor session mode aws-<region>.pooler.supabase.com:5432 (always IPv4, for persistent backends on IPv4-only networks); Supavisor transaction mode port 6543 (always IPv4, for serverless) — 'Transaction mode does not support prepared statements'; Dedicated Pooler (PgBouncer, port 6543

) is paid-plans only.

- Source: https://supabase.com/docs/guides/database/connecting-to-postgres
- Dated: accessed 2026-09-03
- Notes: Supavisor is Supabase's own pooler (Elixir), not PgBouncer, so PgBouncer 1.22 protocol-level prepared-statement support does not apply.

### 8. [medium] IPv4 add-on costs $0.0055/hour (~$4/month) per database and is documented as 'Pro Plans+'; IPv4 hours are not covered by the Spend Cap. Both Supavisor modes are always IPv4-compatible without the add-on.

- Source: https://supabase.com/docs/guides/platform/ipv4-address
- Dated: accessed 2026-09-03
- Notes: Price from https://supabase.com/docs/guides/platform/manage-your-usage/ipv4. Free plan bots on IPv4-only hosts (most home ISPs, GitHub Actions) must use the Supavisor pooler.

### 9. [high] Connection-management guidance: if heavily using the PostgREST Data API keep the Supavisor pool size ≤40% of Database Max Connections, otherwise up to 80%; Supabase's own services (supabase_admin for monitoring/Realtime, supabase_auth_admin, supabase_storage_admin) consume reserved connections.

- Source: https://supabase.com/docs/guides/database/connection-management
- Dated: accessed 2026-09-03
- Notes: On Nano (60 max connections) a bot should hold a small fixed pool (2–5 connections).

### 10. [medium] asyncpg with a transaction-mode pooler produces 'prepared statement "__asyncpg_stmt_xx__" does not exist' errors; asyncpg FAQ remedies: statement_cache_size=0 and avoid Connection.prepare(), use asyncpg's own pool instead of the external pooler, or use session mode. SQLAlchemy asyncpg dialect additionally needs prepared_statement_cache_size=0 and a uuid-based prepared_statement_name_func. Supabase

 issue #39227 (asyncpg burst load) reports errors persisting on 6543 even with those settings and TimeoutErrors on the session pooler under 500+ concurrent requests; NullPool + direct asyncpg were the workarounds.

- Source: https://github.com/supabase/supabase/issues/39227
- Dated: accessed 2026-09-03
- Notes: Also https://magicstack.github.io/asyncpg/current/faq.html and https://docs.sqlalchemy.org/en/20/dialects/postgresql.html. Discussion #36618 remained unresolved.

### 11. [high] psycopg 3 auto-prepares a statement after prepare_threshold (default 5) executions; set connection prepare_threshold=None to disable server-side prepared statements; 'Unless a connection pooling middleware explicitly declares otherwise, they are not compatible with prepared statements'. psycopg 3.2 supports PgBouncer ≥1.22 with max_prepared_statements>0 and libpq 17.

- Source: https://raw.githubusercontent.com/psycopg/psycopg/master/docs/advanced/prepare.rst
- Dated: accessed 2026-09-03
- Notes: For Supavisor 6543 set prepare_threshold=None; for session mode (5432) prepared statements are fine.

### 12. [high] Realtime Free-plan limits: 200 concurrent connections; 100 messages/second; 100 channel joins/second; presence 20 messages/second and 10 keys/object; Broadcast payload 256 KB (3,000 KB on Pro+); Postgres Changes payload 1,024 KB; Broadcast replay retention 72 hours, 25 messages/request.

- Source: https://supabase.com/docs/guides/realtime/limits
- Dated: accessed 2026-09-03

### 13. [high] Realtime message accounting: 'Each database change counts as one message per client that listens to the event'; 'Each broadcast message counts as one message sent plus one message per subscribed client that receives it'. Free: 2 million messages/month, no overage; Pro: 5 million then $2.50 per million. Peak connections: Free 200, Pro 500, $10 per 1,000 overage; only successful connections count.

- Source: https://supabase.com/docs/guides/platform/manage-your-usage/realtime-messages
- Dated: accessed 2026-09-03
- Notes: Peak connections page: https://supabase.com/docs/guides/platform/manage-your-usage/realtime-peak-connections. Multiple browser tabs = multiple clients.

### 14. [high] Postgres Changes: tables must be added to the supabase_realtime publication ('alter publication supabase_realtime add table ...'); RLS is evaluated per subscriber ('Realtime performs 100 authorization checks — one per user'); changes are processed sequentially on a single thread to preserve order so more compute does not scale it; DELETE filters require 'alter table ... replica identity full'; fil

ters (eq, neq, lt, lte, gt, gte, like, ilike, match, imatch, in, is, isdistinct) combine with AND only; Supabase recommends Broadcast beyond ~3,000 concurrent subscribers to identical changes.

- Source: https://supabase.com/docs/guides/realtime/postgres-changes
- Dated: accessed 2026-09-03
- Notes: No official statement found about partitioned tables + Postgres Changes; Pipelines docs mention publish_via_partition_root for publications — must test.

### 15. [high] Realtime architecture: Postgres Changes acquires a logical replication slot and polls it, appending subscription IDs to each WAL record; Broadcast uses Phoenix Channels (PubSub.PG2) and, for database-originated broadcasts, reads inserts on realtime.messages from the WAL; realtime.messages is partitioned daily with 3-day (72 h) retention.

- Source: https://supabase.com/docs/guides/realtime/architecture
- Dated: accessed 2026-09-03

### 16. [high] Supabase's 'Subscribing to Database Changes' guide recommends Broadcast over Postgres Changes for 'scalability and security' (Postgres Changes 'does not scale as well'). Pattern: a SECURITY DEFINER trigger function calling realtime.broadcast_changes('topic:'||id, TG_OP, TG_OP, TG_TABLE_NAME, TG_TABLE_SCHEMA, NEW, OLD); an RLS SELECT policy on realtime.messages for authenticated; client does supaba

se.realtime.setAuth() then .channel('topic:x', {config:{private:true}}).on('broadcast', {event:'INSERT'|'UPDATE'|'DELETE'}, cb).subscribe(). realtime.send() broadcasts arbitrary payloads; REST endpoint POST /realtime/v1/api/broadcast/{topic}/events/{event} (add ?private=true) lets a server publish without a WebSocket.

- Source: https://supabase.com/docs/guides/realtime/subscribing-to-database-changes
- Dated: accessed 2026-09-03
- Notes: Broadcast details: https://supabase.com/docs/guides/realtime/broadcast. Binary payloads supported in supabase-js ≥2.91.0.

### 17. [high] Since Realtime v2.112.7 (announced 2026-07-29) the realtime schema is locked: 'creating, altering, or dropping objects fails with a permission error' ('permission denied for schema realtime'); 'RLS policies on realtime.messages still work'. Migrations/CI must not DDL in the realtime schema.

- Source: https://github.com/orgs/supabase/discussions/48441
- Dated: 2026-07-29
- Notes: Trigger functions calling realtime.broadcast_changes()/realtime.send() live in public/your schema, so the pattern is unaffected.

### 18. [high] API keys: legacy JWT 'anon' and 'service_role' keys are being deprecated 'by the end of 2026'; replacements are sb_publishable_... (client-side, RLS-bound) and sb_secret_... (server-only). Secret keys run as the service_role Postgres role which 'has the BYPASSRLS attribute, so it skips every Row Level Security policy'; secret keys are rejected from browsers via User-Agent matching. Both key system

s currently work in parallel.

- Source: https://supabase.com/docs/guides/api/api-keys
- Dated: accessed 2026-09-03

### 19. [high] RLS defaults: Postgres tables do not have RLS enabled by default; new tables in the public schema automatically receive SELECT/INSERT/UPDATE/DELETE grants to anon, authenticated and service_role, and 'adding policies does not revoke these grants'; once RLS is enabled 'no data is accessible through the API when using a publishable key, until you create policies'; service_role bypasses RLS. Policy p

erformance: index policy columns and wrap auth.uid() as (select auth.uid()).

- Source: https://supabase.com/docs/guides/database/postgres/row-level-security
- Dated: accessed 2026-09-03
- Notes: Tables created in the Dashboard table editor enable RLS by default; SQL-created tables do not (dashboard behaviour not re-verified today).

### 20. [medium] Securing the Data API: use a dedicated exposed schema (e.g. 'api') and keep internal tables unexposed; revoke default privileges on public; grants control object access, RLS controls rows; PostgREST pre-request functions can rate-limit only POST/PUT/PATCH/DELETE (GET/HEAD run read-only). No platform-level Data API request quota is published; the Data API returns at most 1,000 rows per request by d

efault ('Max rows' in Data API settings) — use .range()/pagination.

- Source: https://supabase.com/docs/guides/api/securing-your-api
- Dated: accessed 2026-09-03
- Notes: 1,000-row default confirmed via https://supabase.com/docs/reference/python/limit and community reports; absence of a hard Data API rate limit is inferred from docs silence (Auth endpoints do have limits: https://supabase.com/docs/guides/auth/rate-limits).

### 21. [high] Egress that counts toward the 5 GB Free quota: Database egress (query results), Storage downloads, 'Data pushed to clients via Supabase Realtime for subscribed events', Edge Function responses, Auth, and Shared Pooler (Supavisor) egress. Reduce by selecting fewer columns, caching, and configuring inserts/updates not to return full rows.

- Source: https://supabase.com/docs/guides/platform/manage-your-usage/egress
- Dated: accessed 2026-09-03
- Notes: Bot writes are ingress (free); results returned to the bot via the pooler ARE egress — use returning='minimal'.

### 22. [high] supabase-py: 'pip install supabase'; PyPI latest 2.31.0 released 2026-06-04, Requires Python >=3.9; the supabase-py monorepo bundles supabase, postgrest, realtime (realtime-py), supabase_auth, supabase_functions, storage3 (MIT). realtime-py's standalone repo was archived 2025-08-21 and moved into the monorepo.

- Source: https://pypi.org/project/supabase/
- Dated: 2026-06-04
- Notes: Docs page still says 'Python > 3.8' (https://supabase.com/docs/reference/python/installing). Monorepo: https://github.com/supabase/supabase-py; archive notice: https://github.com/supabase/realtime-py.

### 23. [high] Realtime in supabase-py is async-only: the sync client raises 'This feature isn't available in the sync client. You can use the realtime feature in the async client only.' Use acreate_client()/AsyncClient; channel.on_postgres_changes(...)/on_broadcast(...).subscribe() must be awaited and async work inside subscribe callbacks should use asyncio.create_task().

- Source: https://github.com/supabase/supabase-py/issues/909
- Dated: accessed 2026-09-03
- Notes: Examples: https://supabase.com/docs/reference/python/subscribe

### 24. [high] supabase-py upsert(json, on_conflict=..., ignore_duplicates=..., returning='minimal'|'representation' (default representation), count=..., default_to_null=...) accepts a list for bulk upserts; 'Primary keys must be included in the values dict to use upsert'; returning='minimal' shrinks the response payload.

- Source: https://supabase.com/docs/reference/python/upsert
- Dated: accessed 2026-09-03

### 25. [high] Edge Functions limits: 256 MB memory; wall-clock 150 s on Free (400 s paid); 2 s CPU time per request; idle timeout 150 s; bundle 20 MB (CLI) / 5 MB (server-side); 100 functions per Free project; 500,000 invocations/month included on Free (Pro 2 M then $2 per million); OPTIONS preflights not billed.

- Source: https://supabase.com/docs/guides/functions/limits
- Dated: accessed 2026-09-03
- Notes: Invocation quota: https://supabase.com/docs/guides/platform/manage-your-usage/edge-function-invocations

### 26. [high] Storage: 1 GB included on Free; max single file upload 50 MB on Free (500 GB on Pro); per-bucket size/type limits can be set below the global limit.

- Source: https://supabase.com/docs/guides/storage/uploads/file-limits
- Dated: accessed 2026-09-03

### 27. [high] Supabase Cron = pg_cron; jobs can run 'from every second to once a year'; sub-minute syntax '[1-59] seconds' (e.g. cron.schedule('job','30 seconds', $$...$$)) requires Postgres 15.1.1.61+; recommended ≤8 jobs running concurrently and ≤10 minutes per job; HTTP calls (e.g. to Edge Functions) via pg_net net.http_post; cron.job_run_details 'are not cleaned up automatically'.

- Source: https://supabase.com/docs/guides/cron
- Dated: accessed 2026-09-03
- Notes: Quickstart: https://supabase.com/docs/guides/cron/quickstart. Schedule a weekly DELETE on cron.job_run_details to protect the 500 MB budget.

### 28. [medium] Supabase Queues = pgmq extension: 'Postgres-native durable Message Queue system with guaranteed delivery', exactly-once delivery within a configurable visibility window, messages archivable for audit, accessible via SQL or client libraries through the pgmq_public schema with RLS/API-permission control. pgmq 1.5.1 is built for Postgres 15 and 17 in the Supabase image.

- Source: https://supabase.com/docs/guides/queues
- Dated: accessed 2026-09-03
- Notes: Version compatibility from https://raw.githubusercontent.com/supabase/postgres/develop/nix/ext/versions.json

### 29. [high] Postgres 17 is the current default for new Supabase projects; Postgres 14 support ended 2026-07-01 (projects using removed extensions were paused); the PG17 bundle drops timescaledb, plv8, plls, plcoffee and pgjwt. Upgrades use in-place pg_upgrade with downtime; 'Free projects will move to the latest minor version when their paused project is restored'.

- Source: https://supabase.com/changelog/45827-deprecation-notice-support-for-postgres-14-ending-on-1st-july-2026
- Dated: 2026-05-12
- Notes: Upgrade mechanics: https://supabase.com/docs/guides/platform/upgrading. No 2026 changelog entry announces Postgres 18 on the platform as of 2026-09-03.

### 30. [high] TimescaleDB on Supabase is 'TimescaleDB Apache 2 Edition' only ('Functionality only available under the Community Edition is not available' — i.e. no compression, no continuous aggregates); it 'is deprecated in projects using Postgres 17' and only supported on Postgres 15; versions.json builds timescaledb 2.9.1/2.16.1 for PG15 only. Supabase's guidance is to migrate hypertables to native partition

ing managed by pg_partman.

- Source: https://supabase.com/docs/guides/database/extensions/timescaledb
- Dated: accessed 2026-09-03
- Notes: Effectively: TimescaleDB is NOT available for a new (PG17) Free project.

### 31. [medium] pg_partman availability is contradictory: Supabase's migration guide uses 'create extension if not exists pg_partman with schema partman', partman.create_parent(p_interval:='7 days', p_premake:=7, ...) and cron.schedule('@daily', $$call partman.run_maintenance_proc()$$); the supabase/postgres nix build lists pg_partman 5.3.1 for Postgres 15, 17 and orioledb-17; but supabase/postgres issue #1586 (o

pened 2025-05-06) reported pg_partman is not available on hosted projects and remains open, and Dockerfile-17 does not reference it.

- Source: https://supabase.com/docs/guides/database/migrating-to-pg-partman
- Dated: accessed 2026-09-03
- Notes: Issue: https://github.com/supabase/postgres/issues/1586; versions: https://raw.githubusercontent.com/supabase/postgres/develop/nix/ext/versions.json. Verify on the actual project with select * from pg_available_extensions where name='pg_partman'. Fallback: hand-rolled partition creation via a pg_cron SQL job.

### 32. [high] Declarative partitioning rules: a PRIMARY KEY/UNIQUE constraint on a partitioned table 'must include all of the partition key columns' (no expressions); exclusion constraints must include the partition key columns compared with equality; BEFORE ROW INSERT triggers cannot change destination partition; the planner handles 'up to a few thousand partitions fairly well' when pruning works; partition on

 columns that dominate WHERE clauses and match your deletion pattern (drop whole partitions).

- Source: https://www.postgresql.org/docs/current/ddl-partitioning.html
- Dated: accessed 2026-09-03
- Notes: Supabase's own guide (https://supabase.com/docs/guides/database/partitions) says partition only once you observe degradation — but here partitioning is primarily for retention/space reclamation under the 500 MB cap.

### 33. [high] Postgres row overhead: 23-byte HeapTupleHeaderData per row plus a 4-byte line pointer, MAXALIGN (8-byte) padding, optional null bitmap; 8,192-byte pages with a 24-byte page header. Hence a ~15-column numeric option-quote row lands around 150–250 bytes on disk before indexes.

- Source: https://www.postgresql.org/docs/current/storage-page-layout.html
- Dated: accessed 2026-09-03
- Notes: Budget math (assumption, not sourced: TSLA lists on the order of thousands of contracts): 3,000 contracts × 390 RTH minutes × ~200 B ≈ 230 MB/day → the 500 MB cap is breached in ~2 trading days. A filtered universe of ~200 contracts/min ≈ 15 MB/day ≈ 30+ trading days before retention must kick in.

### 34. [high] BRIN (Block Range) indexes store min/max per range of physically adjacent pages (pages_per_range default 128), are 'extremely small' versus B-tree, are lossy (tuples rechecked), and suit append-only tables whose timestamp column correlates with physical order — the typical time-series snapshot table.

- Source: https://www.postgresql.org/docs/current/brin.html
- Dated: accessed 2026-09-03
- Notes: Index bytes count toward the 500 MB pg_database_size; BRIN on snapshot_ts instead of B-tree saves tens of MB at scale.

### 35. [high] Kimball Type 2 SCD: when a tracked attribute changes, 'a new row in the dimension with the updated attribute values' is added with a new surrogate key; the row carries a row-effective date/time, a row-expiration date/time and a current-row indicator; 'A new primary surrogate key is assigned and used as a foreign key in all fact tables from the moment of the update' onward, so facts reference the v

ersion in force at the time.

- Source: https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/type-2/
- Dated: accessed 2026-09-03

### 36. [high] Postgres range constraints enforce non-overlapping validity windows per key: CREATE EXTENSION btree_gist; ... EXCLUDE USING GIST (key_col WITH =, validity_tstzrange WITH &&). Canonical half-open bounds are '[)'; an open-ended current row can use an 'infinity' upper bound. This is the pre-PG18 way to guarantee SCD2 integrity.

- Source: https://www.postgresql.org/docs/current/rangetypes.html
- Dated: accessed 2026-09-03
- Notes: btree_gist is a contrib extension shipped with Supabase Postgres (present in the supabase/postgres build); confirm with pg_available_extensions.

### 37. [high] PostgreSQL 18 adds temporal keys: PRIMARY KEY/UNIQUE (id, valid_at WITHOUT OVERLAPS) (implemented as an EXCLUDE GiST constraint; valid_at must be a range/multirange; btree_gist is 'the expected way to use this feature') and FOREIGN KEY ... PERIOD for temporal referential integrity. Supabase currently offers PG17, so use the EXCLUDE pattern instead.

- Source: https://www.postgresql.org/docs/18/sql-createtable.html
- Dated: accessed 2026-09-03
- Notes: Design the SCD2 tables so they can migrate to WITHOUT OVERLAPS later (store validity as tstzrange or as valid_from/valid_to that a generated tstzrange column wraps).

### 38. [high] Event Sourcing (Fowler): 'Capture all changes to an application state as a sequence of events' in an append-only log; current state is a projection rebuildable by replaying events (with periodic snapshots to speed rebuilds); benefits are complete audit trail, temporal queries and rebuild; complications are side effects on external systems during replay, changed answers from external queries, and e

vent schema/rule evolution.

- Source: https://martinfowler.com/eaaDev/EventSourcing.html
- Dated: accessed 2026-09-03
- Notes: For a paper-trading bot: order_events/fills are the ledger; orders/positions/account_balance are projections; replay must never re-call the broker — gate side effects on a 'replay' flag.

### 39. [high] Free-project count is enforced across organizations: 'two Free Plan organizations with one project each, or one Free Plan organization with two projects', applying 'across all organizations where you are an Owner or Administrator'; usage such as egress is summed per organization on the monthly invoice.

- Source: https://supabase.com/docs/guides/platform/billing-on-supabase
- Dated: accessed 2026-09-03

---

## Recommendations

- Topology: one Free project (PG17, Nano) as system of record; keep the second free slot for a staging/dev project or leave it unused. Bot = long-running Python process on your own machine/free VM; dashboard = Next.js using supabase-js with the sb_publishable_ key + Supabase Auth (single user) and RLS; bot uses the sb_secret_ key only for PostgREST/Realtime REST calls and a dedicated Postgres role for SQL. Never use legacy anon/service_role keys (deprecated end-2026).
- Connectivity for the bot: prefer Supavisor SESSION mode (aws-<region>.pooler.supabase.com:5432, IPv4) with psycopg 3 and a tiny pool (2–5 connections, ≤10% of Nano's 60). Only use transaction mode (6543) for stateless/serverless callers and then set psycopg prepare_threshold=None (or asyncpg statement_cache_size=0 + SQLAlchemy prepared_statement_cache_size=0 + uuid prepared_statement_name_func). Avoid the direct db.<ref> host unless the host has IPv6 (IPv4 add-on is $4/mo, Pro+).
- Client split: use supabase-py (async client) for low-volume CRUD and Realtime; use psycopg 3 (or SQLAlchemy 2 + psycopg) for bulk snapshot writes (multi-row INSERT ... ON CONFLICT DO NOTHING or COPY), DDL/partition maintenance, and multi-table ledger transactions. Always request minimal returns (returning='minimal' / no RETURNING) to protect the 5 GB egress budget.
- Storage budget is the binding constraint (500 MB → read-only). Design for a ~350 MB steady state: (a) snapshot only a filtered option universe (e.g., nearest 3–5 expirations, strikes within ±10–15% of spot ≈ 150–300 contracts) at 1–2 min cadence during RTH; (b) use compact types (real/float4 or numeric(10,4), smallint/int for sizes, contract_id int FK instead of OCC symbol text); (c) range-partition every snapshot/feed table by time (weekly) with a composite PK (snapshot_ts, contract_id) and BRIN on snapshot_ts; (d) pg_cron retention job drops partitions older than N weeks (space returns immediately, no VACUUM FULL); (e) keep long-lived, low-cardinality rollups (per-snapshot chain summary, GEX aggregates, daily OHLCV) unpartitioned; (f) export dropped partitions as gzip Parquet/CSV to Supabase Storage (1 GB) or local disk before dropping.
- Partition management: attempt pg_partman 5.3.1 (create extension pg_partman with schema partman; create_parent(..., p_interval:='1 week', p_premake:=4); cron.schedule('@daily', $$call partman.run_maintenance_proc()$$)). If pg_available_extensions lacks it on the live project, fall back to a small plpgsql function run daily by pg_cron that creates next-week partitions and drops expired ones. Also schedule DELETE FROM cron.job_run_details WHERE end_time < now() - interval '7 days'.
- Realtime for the Next.js dashboard: use Broadcast-from-database triggers (realtime.broadcast_changes / realtime.send in public-schema SECURITY DEFINER functions) on LOW-volume tables only (orders, fills, positions, decisions, account_snapshot, rule_violations, bot_heartbeat) publishing to a handful of private topics (e.g., 'bot:positions', 'bot:orders'); add SELECT policies on realtime.messages for authenticated; never DDL in the realtime schema (locked since 2026-07-29). Do NOT add high-volume snapshot tables to the supabase_realtime publication and do not put per-row triggers on them (100 msgs/sec free cap and 2 M/month). For per-minute market summary pushes, emit ONE aggregated realtime.send() per snapshot cycle (statement-level or from the bot via POST /realtime/v1/api/broadcast). Budget check: 1–3 dashboard clients × ~10 events/min × 390 min × 21 days ≈ 80–250 k messages/month, well under 2 M.
- Pause prevention and recovery: the bot's per-minute writes are activity Mon–Fri, so a 7-day gap only occurs if the bot is down; add an independent daily keep-alive (e.g., GitHub Actions cron hitting a trivial PostgREST GET with the publishable key) and a startup routine that detects 'project paused' (connection refused / DNS) and, if a Management API PAT is configured, calls POST /v1/projects/{ref}/restore then polls until healthy. Expect minutes of downtime on restore and a possible minor PG version bump.
- Backups on Free are your job: nightly pg_dump --format=custom (or supabase db dump) from the bot host to local disk/private Git LFS/Storage, plus the Parquet partition archives; test a restore into the second free project quarterly.
- Nano compute hygiene: run backtests/analytics locally (DuckDB/pandas on the Parquet archives) and write only results into Supabase; avoid heavy aggregate queries during RTH; use materialized views refreshed by pg_cron off-hours for dashboard summaries; set statement_timeout for the dashboard role; keep autovacuum defaults and monitor pg_database_size daily with an alert at 400 MB that triggers early retention.
- Security: enable RLS on every exposed table; put dashboard-facing views in an 'api' schema and expose only that schema in Data API settings; grant the bot's SQL role INSERT-only on ledger tables (order_events, fills, account_ledger, decisions) and REVOKE UPDATE/DELETE so the event log is immutable at the grant level; keep raw partitions unexposed; use (select auth.uid()) = owner_id policies with indexes.
- SCD Type 2 for strategies/parameters: strategy(strategy_id bigint PK, code text UNIQUE, name, created_at) + strategy_version(strategy_version_id bigint GENERATED ALWAYS AS IDENTITY PK — the surrogate key; strategy_id FK; version_no int; params jsonb; params_hash text (sha256 of canonical JSON); code_git_sha text; valid_from timestamptz NOT NULL DEFAULT now(); valid_to timestamptz NULL; is_current bool GENERATED or maintained; change_reason text; created_by text). Integrity: CREATE EXTENSION btree_gist; EXCLUDE USING gist (strategy_id WITH =, tstzrange(valid_from, coalesce(valid_to,'infinity'), '[)') WITH &&); UNIQUE (strategy_id, version_no); CREATE UNIQUE INDEX ON strategy_version(strategy_id) WHERE valid_to IS NULL. Mutate only through a promote_strategy_version(strategy_id, params, reason) function that, in one transaction, sets valid_to=now() on the current row and inserts the new one; never UPDATE params in place. Every downstream fact (signals, decisions, orders, backtests, evaluations) stores strategy_version_id, not strategy_id. Same pattern for risk_limit_version and model_router_config_version.
- Event-sourced order/fill ledger: order_events(event_id bigint identity PK, order_id uuid, seq int, event_type text CHECK IN ('created','submitted','accepted','partially_filled','filled','cancel_requested','cancelled','rejected','expired','replaced'), payload jsonb, occurred_at timestamptz (broker/sim time), recorded_at timestamptz default now(), source text, idempotency_key text UNIQUE, UNIQUE(order_id, seq)); fills(fill_id identity PK, order_id, contract_id, qty int, price numeric(12,4), fees numeric(12,4), filled_at, idempotency_key UNIQUE). orders and positions are projections (rebuildable by replay; maintained by a trigger on order_events or by the bot in the same transaction). account_ledger is double-entry: ledger_txn(txn_id, occurred_at, kind, ref_type, ref_id) + ledger_entry(entry_id, txn_id, account text ('cash','options_mtm','fees','realized_pnl','unrealized_pnl'), amount numeric(14,4) signed, CHECK sum per txn = 0 enforced by a deferred constraint trigger); daily account_snapshot(as_of, cash, equity, buying_power, open_pnl, realized_pnl) as a checkpoint for fast replay.
- Idempotency and time semantics everywhere: deterministic natural keys (snapshot_ts+contract_id; run_id+step; broker_order_id+event) with ON CONFLICT DO NOTHING so restarts/retries are safe; two timestamps per fact — as_of (market/data time) and recorded_at (ingest time) — all timestamptz in UTC, with market-session logic done in America/New_York; store data-vendor identifiers and a data_source_version to allow re-derivation.
- Proposed table list (partitioned = weekly range on time col, BRIN on it): MARKET DATA — underlying_bar(symbol, ts, o,h,l,c,v, source) [partitioned]; underlying_quote_snapshot(snapshot_ts, bid, ask, last, iv30, rv20) [partitioned]; market_session(trading_date, open_ts, close_ts, is_half_day). OPTION CHAIN — option_contract(contract_id int PK, occ_symbol UNIQUE, underlying, expiry date, strike numeric(10,2), right char(1), multiplier, first_seen, last_seen); option_snapshot(snapshot_ts, contract_id, bid, ask, mid, last, volume, open_interest, iv, delta, gamma, theta, vega, PK(snapshot_ts, contract_id)) [partitioned, filtered universe]; chain_summary(snapshot_ts PK, spot, atm_iv, skew_25d, term_slope, put_call_oi_ratio, contracts_captured). GEX/FLOW — gex_snapshot(snapshot_ts, expiry, strike, gex_call, gex_put, gex_net, PK(snapshot_ts, expiry, strike)) [partitioned]; gex_levels(snapshot_ts PK, total_gex, zero_gamma_level, call_wall, put_wall); flow_event(flow_id, ts, contract_id, side, size, premium, aggressor, source, dedupe_key UNIQUE) [partitioned]. NEWS — news_item(news_id PK, published_at, source, url UNIQUE, title, body_hash, tickers text[]); news_score(news_id, scored_at, model_router_log_id, sentiment, relevance, novelty, rationale, PK(news_id, scored_at)). STRATEGIES (SCD2) — strategy, strategy_version, risk_limit_version. BACKTESTS — backtest_run(run_id PK, strategy_version_id, data_range tstzrange, params_override jsonb, started_at, finished_at, status, metrics jsonb, artifact_path); backtest_trade(run_id, seq, ...). SIGNALS — signal(signal_id PK, as_of, strategy_version_id, contract_id NULL, kind, strength, features jsonb, dedupe_key UNIQUE) [partitioned]. DECISIONS/AGENT RUNS — agent_run(run_id PK, started_at, finished_at, trigger, strategy_version_id, inputs_ref jsonb, status, cost_usd, error); decision(decision_id PK, run_id, as_of, action, contract_id, qty, limit_price, confidence, rationale, rejected_by_rule_id NULL); ORDERS/FILLS/POSITIONS — orders (projection), order_events (ledger), fills (ledger), position(contract_id PK, qty, avg_cost, opened_at, last_fill_id, mark, unrealized_pnl, version int for optimistic locking); position_history(as_of, contract_id, qty, mark, upl) [partitioned, EOD + intraday sample]. ACCOUNT — ledger_txn, ledger_entry, account_snapshot. MEMORY — memory(memory_id PK, created_at, kind ('reflection','lesson','fact'), scope, content text, embedding vector(768) via pgvector optional, source_run_id, superseded_by NULL, is_active); reflection(run_id, trading_date, summary, what_worked, what_failed, action_items jsonb). EVALUATIONS — evaluation(eval_id PK, subject_type ('decision','strategy_version','agent_run','model'), subject_id, evaluated_at, horizon, metric jsonb, grader, notes). MODEL ROUTER — model_router_log(log_id PK, ts, run_id, task, model_id, provider, prompt_tokens, completion_tokens, cache_read_tokens, latency_ms, cost_usd, status, prompt_hash, response_ref (Storage path), error) [partitioned]. RULES — rule(rule_id PK, code UNIQUE, description, severity, is_active) + rule_version (SCD2 if rules have parameters); rule_violation(violation_id PK, ts, rule_id, run_id, decision_id NULL, order_id NULL, details jsonb, blocked bool). OPS — bot_heartbeat(instance_id, last_seen, version, status), job_log(job, started_at, finished_at, ok, message).
- Keep LLM transcripts and large artifacts out of Postgres: store full prompts/responses/backtest artifacts as gzip JSON/Parquet in Supabase Storage (1 GB) and keep only hashes, token counts, and Storage paths in model_router_log/backtest_run.
- Instrumentation for the limits: a nightly pg_cron job writes pg_database_size(), per-partition sizes, and largest indexes into an ops table and broadcasts a warning if >400 MB; the bot tracks Realtime messages per day and dashboard connections; pull egress and message usage from the Dashboard weekly until stable.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Project auto-paused after 7 days of low activity (bot host down over a long holiday, or a data-vendor outage stopping writes) — connections refused/DNS failures; requires manual dashboard 'Resume' or a Management API restore (PAT needed, 429-rate-limited); restore takes minutes and may bump the PG minor version; unofficial reports of a 90-day one-click-restore limit.
- Database exceeds 500 MB → project goes read-only: INSERT/UPDATE fail (SQLSTATE 25006 read_only_sql_transaction); deleting rows does not shrink pg_database_size until VACUUM (VACUUM FULL locks); only dropping partitions/tables frees space immediately; recovery requires getting under 500 MB or upgrading.
- Fair Use grace period is granted once; a second overage (egress, storage, Realtime messages/connections) leads to immediate restriction — pause, read-only, or HTTP 402 on all API requests — which also breaks the dashboard and keep-alive pings.
- Realtime bursts: a per-row trigger on a bulk snapshot insert (e.g., 300 rows) fires 300 broadcasts in one second, exceeding the Free cap of 100 messages/second and 100 channel joins/second; message counts multiply per subscribed client (each open browser tab counts).
- Postgres Changes RLS is evaluated per subscriber per change; slow/unindexed policies increase latency; DELETE filters need REPLICA IDENTITY FULL (more WAL); Postgres Changes on partitioned tables is undocumented and may not emit as expected.
- Transaction pooler (6543) with psycopg/asyncpg prepared statements → 'prepared statement ... does not exist' / DuplicatePreparedStatementError; session pooler under bursty concurrency → connection acquisition TimeoutError; Nano allows only 60 direct / 200 pooler connections shared with Supabase's own services.
- Direct connection host is IPv6-only on Free; IPv4-only networks (many ISPs, CI runners) fail to connect — must use Supavisor.
- Nano shared CPU and 250 baseline IOPS: burst credits deplete under heavy analytics; long dashboard aggregates during RTH can delay snapshot writes and trip statement timeouts; compute 'subject to change'.
- supabase-py sync client cannot subscribe to Realtime — must use the async client; Realtime private channels require setAuth()/authenticated user and RLS SELECT policies on realtime.messages.
- Data API returns max 1,000 rows by default; dashboard queries without .range() silently truncate history.
- Egress budget (5 GB/month) is consumed by dashboard reads, Realtime pushes, and query results returned to the bot through the pooler; RETURNING full rows on every insert or SELECT * on snapshot tables can blow it.
- Legacy anon/service_role JWT keys are deprecated by end of 2026; secret keys are rejected from browser user-agents.
- Any migration or ORM 'sync schema' step that touches the realtime schema fails with 'permission denied for schema realtime' after 2026-07-29.
- Partitioned tables require the partition column in every PK/UNIQUE constraint; foreign keys from other tables to a partitioned table are awkward — reference contract_id/snapshot_ts pairs or avoid FKs into partitioned tables.
- pg_cron job_run_details grows unbounded and counts toward the 500 MB cap; pg_cron jobs skip while the project is paused; ≤8 concurrent jobs, ≤10 minutes each.
- Free tier has no backups/PITR and 1-day log retention — accidental deletes or bugs discovered the next day cannot be investigated from Supabase logs or rolled back without self-managed dumps.
- Time semantics: DST changes (RTH 09:30–16:00 America/New_York), half-days, and holidays; snapshot cadence must key off the market calendar, and partition boundaries should be in UTC.
- Replay of the order_events ledger must not re-trigger broker/paper-broker side effects or LLM calls; projections (orders/positions) must be rebuilt idempotently.
- SCD2 race: two concurrent promotions of the same strategy would both try to close the current row — the EXCLUDE constraint + partial unique index reject one; the bot must retry or serialize via advisory lock.
- TimescaleDB is not available on PG17 projects; migrating a PG15 project with hypertables to PG17 requires dropping the extension first; pg_partman may be absent on the hosted project despite docs.

---

## Unresolved

- Whether pg_partman is actually installable on a hosted PG17 Free project (docs + nix build say yes; issue #1586 and Dockerfile-17 suggest no) — confirm with: select name, default_version from pg_available_extensions where name in ('pg_partman','btree_gist','pgmq','pg_cron','pg_net','vector','timescaledb').
- Whether writes arriving only via the Supavisor pooler / direct Postgres (not through the API gateway) count as 'activity' for the 7-day pause timer — confirm by asking Supabase support or by observing a test project written only via SQL for 8+ days; hedge with a daily REST ping.
- Whether the reported 90-day limit on one-click restore of paused projects still exists (official docs only state a 1-year window) — confirm via support or the pausing page history in the supabase/supabase repo.
- Whether the PostgREST Data API has any undocumented per-project request-rate limit on Free — confirm by a modest load test (e.g., 20 req/s for 5 minutes) and by checking API logs for 429s.
- Which restriction Supabase applies first when a Free org breaches a quota (read-only vs pause vs 402) and the exact grace-period length — confirm via support; design for all three.
- Whether Postgres Changes emits events for partitioned tables (and whether supabase_realtime publication needs publish_via_partition_root) — test on a scratch partitioned table.
- Actual TSLA option chain cardinality per snapshot from the chosen data vendor (contracts, expirations, strikes) — needed to finalize the storage/retention model; compute from a live chain pull.
- Whether Postgres 18 (temporal WITHOUT OVERLAPS keys) will be offered on Supabase — none announced in the 2026 changelog as of 2026-09-03; re-check supabase.com/changelog before choosing EXCLUDE vs WITHOUT OVERLAPS.
- Realtime egress bytes per Broadcast message and whether Realtime egress is material against the 5 GB quota for a 1–3 client dashboard — measure in the Usage page after a week.
- Sustained write/IOPS behavior of Nano over a full trading day (burst credit exhaustion) — run a 1-day synthetic load (300 rows/min inserts + dashboard reads) and watch p95 insert latency.
- supabase-py insert() (as opposed to upsert()) exposing returning='minimal' in the current 2.31.x version — verify in the postgrest client source/docs before relying on it for egress control.
- Whether the Dashboard table editor still enables RLS by default while SQL-created tables do not (docs today emphasize SQL default off) — verify on project creation; script 'alter table ... enable row level security' in every migration regardless.
