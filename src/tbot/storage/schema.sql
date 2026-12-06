-- Trading-Bot local store (SQLite). This is the PRIMARY store.
-- Supabase Postgres is a mirror, never a dependency (PRD 4.3, 12.1).
--
-- Design rules enforced here:
--   * every fact carries as_of (market time) and recorded_at (ingest time)
--   * deterministic natural keys so restarts and retries cannot duplicate
--   * order_events is append-only; orders and positions are projections
--   * raw option snapshots live in Parquet, not here (221 MB/day would not fit)

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- sessions
-- WHAT THE EXCHANGE DID. NOT WHAT THE BOT DID.
--
-- Every row here is copied from the NYSE calendar by
-- `tbot.storage.sessions.record_exchange_session`, and it says one thing: the
-- exchange opened at `open_ts`, closed at `close_ts`, and that session held
-- `expected_bars` five-minute bars. It is true for 1927 and it will be true
-- for a date next year. It carries NO claim that this bot was running, polled
-- anything, saw a quote, or placed an order on that date.
--
-- The distinction is written here because the next reader will assume
-- otherwise, and the assumption is dangerous in one specific direction:
-- joining this table to anything to conclude "the bot traded on 247 days"
-- would count days the process was not even installed. What the bot observed
-- lives in `chain_summary`, `order_events` and `fill`, each of which is
-- written only when it happened.
--
-- `trading_date` is the EASTERN date, never the UTC one. At 21:34 Eastern the
-- UTC date is already tomorrow.
CREATE TABLE IF NOT EXISTS market_session (
    trading_date   TEXT PRIMARY KEY,          -- YYYY-MM-DD, Eastern
    open_ts        TEXT NOT NULL,             -- ISO8601 UTC
    close_ts       TEXT NOT NULL,
    is_early_close INTEGER NOT NULL DEFAULT 0,
    expected_bars  INTEGER NOT NULL,
    recorded_at    TEXT NOT NULL
);

-- ------------------------------------------------------------- instruments
CREATE TABLE IF NOT EXISTS option_contract (
    contract_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    occ_symbol   TEXT NOT NULL UNIQUE,
    underlying   TEXT NOT NULL,
    expiry       TEXT NOT NULL,
    strike       REAL NOT NULL,
    right        TEXT NOT NULL CHECK (right IN ('C','P')),
    multiplier   INTEGER NOT NULL DEFAULT 100,
    root_symbol  TEXT NOT NULL,               -- non-standard roots are refused downstream
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_contract_expiry ON option_contract(underlying, expiry, strike);

-- --------------------------------------------------------------- rollups
-- One row per chain snapshot. Raw per-contract rows go to Parquet.
--
-- The key is `snapshot_key`, not `snapshot_ts`. `snapshot_ts` was the PRIMARY
-- KEY and stopped being deterministic the moment `nasdaq_chain` correctly gave
-- up reading the underlying's clock as the option book's: `snapshot_ts` became
-- `now()` at microsecond precision, which no restart and no retry can ever
-- reproduce. Measured on the live ledger 2026-09-10 -- 3,979 nasdaq rows in
-- 3,957 minute buckets, 22 buckets holding two rows 0-53 seconds apart, all
-- inside the 60-second cycle. The rule this table's header claims was gone,
-- not merely unexercised.
--
-- `snapshot_key` is built by `tbot.storage.db.chain_snapshot_key`, which is
-- also what the migration replayed over the rows already on disk:
--   * a source that dates its own file keeps that stamp    -> "source@<stamp>"
--     (Cboe publishes distinct files as little as 44 seconds apart, closer
--      than the bucket, so quantising every source would not be safe)
--   * a source that dates nothing is keyed by the cycle    -> "source~<bucket>"
-- The cycle is `cycle_seconds` as the operator configured it, not a frozen 60:
-- a bucket wider than the cycle discards the extra cycles in silence, and at
-- the configured minimum of 5 that is eleven snapshots in twelve.
-- The source is *in* the key. Without it two feeds arriving on the same second
-- were one row and one observation vanished.
--
-- The migration that re-keyed the rows already on disk deletes a row only when
-- it is proved to be one fetch written twice: same key, *and* ingested within
-- one cycle of its twin by `recorded_at`. On the operator's ledger that is 2
-- rows out of 4,310. An earlier version folded on the bucket alone and would
-- have deleted 21 genuinely distinct observations, because for rows written
-- before `parse_nasdaq` was fixed `snapshot_ts` is a delayed publisher clock
-- and two rows can share a minute and be 5.9 hours apart in reality. A legacy
-- observation that shares a key with another but is not its retry keeps a key
-- naming the cycle it was ingested in -> "source~<bucket>#<ingest bucket>".
CREATE TABLE IF NOT EXISTS chain_summary (
    snapshot_key      TEXT PRIMARY KEY NOT NULL,  -- SQLite lets a TEXT PK be NULL
    snapshot_ts       TEXT NOT NULL,           -- the moment really observed, unrounded
    source            TEXT NOT NULL,
    spot              REAL,
    contracts_seen    INTEGER NOT NULL,
    contracts_usable  INTEGER NOT NULL,
    atm_iv            REAL,
    put_call_oi_ratio REAL,
    data_age_s        INTEGER NOT NULL,
    age_is_measured   INTEGER,                 -- NULL on rows written before v2
    assumed_delay_s   REAL,                    -- NULL when the age was measured
    recorded_at       TEXT NOT NULL,
    -- DATA-2 (v23, 21 Nov 2026): which part of the day the book describes and how much of the
    -- chain it holds. Record only. A pre-open or after-close book is the hot band plus 120
    -- warm symbols, stored as if it were the whole chain (put/call 0.48, 1.49, 0.40 and 1.48
    -- across one closed market), so a reader that takes the first or last row of a date cannot
    -- tell. NULL = unknown, on every row written before v23 and whenever the writer could not
    -- say: never 'full', never 'session'. session_phase: pre | session | post | closed.
    -- book_scope: full | partial.
    session_phase     TEXT,
    book_scope        TEXT
);
CREATE INDEX IF NOT EXISTS ix_chain_summary_ts ON chain_summary(source, snapshot_ts);

CREATE TABLE IF NOT EXISTS gex_levels (
    snapshot_key      TEXT PRIMARY KEY NOT NULL,  -- SQLite lets a TEXT PK be NULL
    snapshot_ts       TEXT NOT NULL,
    total_gex         REAL,
    call_gex          REAL,
    put_gex           REAL,
    zero_gamma_level  REAL,
    call_wall         REAL,
    put_wall          REAL,
    source            TEXT,                    -- NULL on rows written before v2
    -- Which session's CLOSE the open interest behind these numbers describes.
    -- OPRA publishes it once, ~06:30 ET, so it is T-1 by design and no feed
    -- can fix that -- but a row that cannot say which session it means cannot
    -- be studied at all. NULL on rows written before v6: those rows do not
    -- know their own vintage and must never be handed a computed one.
    oi_asof           TEXT,
    recorded_at       TEXT NOT NULL,
    -- DATA-2 (v23): the same two words as `chain_summary`, for the same book. NULL = unknown.
    session_phase     TEXT,
    book_scope        TEXT,
    FOREIGN KEY (snapshot_key) REFERENCES chain_summary(snapshot_key)
);

-- Still keyed on the raw timestamp: this table has no writer anywhere in the
-- repository and no rows on the live ledger, so it has no key problem yet. It
-- gets `snapshot_key` when it gets a writer, and not before -- migrating an
-- empty table would be a change nothing could test.
CREATE TABLE IF NOT EXISTS flow_interval (
    snapshot_ts    TEXT NOT NULL,
    contract_id    INTEGER NOT NULL,
    delta_volume   INTEGER NOT NULL,
    premium        REAL NOT NULL,
    vol_oi_ratio   REAL,
    is_unusual     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_ts, contract_id),
    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)
);

-- ------------------------------------------------------------------- news
-- Written by `tbot.storage.news_store`, from `Application._record_news` after
-- the tick has returned. Every feed is re-read every 60 seconds and carries
-- mostly the same items, which is exactly why `news_id` is deterministic:
-- ~486 items a cycle collapse onto the few hundred distinct stories a day.
--
-- `news_id` is `<publisher>:<native id>`, and the publisher is USUALLY the feed
-- name. Two parsers state, in their own code, why theirs is not:
--   * `parse_nhtsa_recalls` prefixes `nhtsa`, because three specs are three
--     QUERIES against one API and one recall must be one row, not three;
--   * `parse_sec_submissions` keeps the Atom `urn:tag:` spelling the rows
--     already on disk use, because changing a primary key duplicates every row
--     it names rather than updating it.
-- Whatever the spelling, it is derived from the publisher's own identifier for
-- the thing and it does not change between runs. That is the property the
-- upsert depends on; the shape is a convention.
CREATE TABLE IF NOT EXISTS news_item (
    news_id        TEXT PRIMARY KEY,          -- publisher:native_id, deterministic
    source         TEXT NOT NULL,
    origin_domain  TEXT,                      -- origination, distinct from delivery (EC-93)
    url            TEXT,
    title          TEXT NOT NULL,
    published_ts   TEXT,                      -- UTC ISO, or NULL when the feed gave none
    ts_kind        TEXT NOT NULL,             -- published | accepted | seen | captured
    ts_precision   TEXT NOT NULL,             -- second | minute | 15min_batch | day
    title_hash     TEXT NOT NULL,
    -- FIRST observation, never rewritten by the upsert that re-reads the item
    -- on the next cycle. It is the only honest arrival time this table has for
    -- an item whose feed published no timestamp (`published_ts` NULL) or a
    -- day-precision one, and "when did the bot first see it" is the whole
    -- question an event study asks. Overwriting it each cycle would make every
    -- story look like it arrived a minute ago, forever.
    recorded_at    TEXT NOT NULL,
    -- DATA-3 (v23, 21 Nov 2026): the upsert keeps the first `recorded_at` but rewrote the title
    -- and `published_ts` on every re-read (cnbc: 1,090 of 2,520 rows since 1 Oct). These three
    -- keep what the item first said, beside the latest. NULL = unknown: a row written before v23
    -- never knew its first title, and is not handed the current one as if it were.
    -- `title_changed_at` is the `recorded_at` of the first re-read that came back CHANGED, kept once
    -- set: a changed title OR a `published_ts` that moved on an item that already had one. Read it as
    -- "the item was re-sent changed", NOT "the headline changed": a stamp-only move sets it too (the
    -- 1,090 cnbc rows are re-stamps). A headline change is `first_title` differing from `title`.
    first_title         TEXT,
    first_published_ts  TEXT,
    title_changed_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_news_published ON news_item(published_ts);
CREATE INDEX IF NOT EXISTS ix_news_hash ON news_item(title_hash);

-- One row per cluster, holding its PEAK score rather than its latest one.
-- `d_component` is a recency decay, so a cluster re-scored every cycle falls
-- monotonically towards zero: "latest wins" would file a story that peaked at
-- 0.41 as a 0.02 an hour later, and the recorded number would be the one no
-- trigger ever saw. `news_store.record_cluster` updates the four score columns
-- only when the new confidence is higher, so the row keeps the value a trigger
-- would have fired on, with the R/C/D that produced it.
--
-- `first_seen` moves only EARLIER on a re-write, never later: `cluster_id` is
-- stable across cycles once any member has been seen before (`news.py`'s
-- `_resolve_cluster_id`), and a window sliding an old member out while a
-- genuinely earlier item joins late is a real scenario that fix exists to
-- keep the id stable FOR -- so first_seen for a given cluster_id CAN move
-- earlier. It must never move later: a member merely ageing out of a batch
-- is not evidence the story broke later than already recorded. See
-- `news_store.py`'s `_CLUSTER_SQL` for the one-directional update.
CREATE TABLE IF NOT EXISTS news_cluster (
    cluster_id   TEXT PRIMARY KEY,
    first_seen   TEXT NOT NULL,               -- UTC ISO; a cluster with none is not recorded
    event_class  TEXT,
    r_component  REAL,                        -- source reliability
    c_component  REAL,                        -- corroboration
    d_component  REAL,                        -- recency decay
    confidence   REAL,
    recorded_at  TEXT NOT NULL                -- first write, never rewritten
);

CREATE TABLE IF NOT EXISTS news_cluster_member (
    cluster_id TEXT NOT NULL,
    news_id    TEXT NOT NULL,
    PRIMARY KEY (cluster_id, news_id),
    FOREIGN KEY (cluster_id) REFERENCES news_cluster(cluster_id),
    FOREIGN KEY (news_id)    REFERENCES news_item(news_id)
);

-- ------------------------------------------------------- strategies (SCD2)
CREATE TABLE IF NOT EXISTS strategy (
    strategy_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strategy_version (
    strategy_version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_id  INTEGER NOT NULL,
    version_no   INTEGER NOT NULL,
    params_json  TEXT NOT NULL,
    params_hash  TEXT NOT NULL,
    valid_from   TEXT NOT NULL,
    valid_to     TEXT,                        -- NULL means current
    change_reason TEXT,
    UNIQUE (strategy_id, version_no),
    FOREIGN KEY (strategy_id) REFERENCES strategy(strategy_id)
);
-- Exactly one current version per strategy (EC-87).
CREATE UNIQUE INDEX IF NOT EXISTS ux_strategy_current
    ON strategy_version(strategy_id) WHERE valid_to IS NULL;

-- -------------------------------------------------------------- decisions
CREATE TABLE IF NOT EXISTS decision (
    decision_id  TEXT PRIMARY KEY,
    as_of        TEXT NOT NULL,
    strategy_version_id INTEGER,
    action       TEXT NOT NULL,               -- BUY | SELL | HOLD | REVIEW
    contract_id  INTEGER,
    qty          INTEGER,
    limit_price  REAL,
    confidence   REAL,
    capability_level TEXT NOT NULL,           -- L0..L4 at decision time
    rationale    TEXT,
    recorded_at  TEXT NOT NULL,
    FOREIGN KEY (strategy_version_id) REFERENCES strategy_version(strategy_version_id),
    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)
);

CREATE TABLE IF NOT EXISTS rejection (
    rejection_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of        TEXT NOT NULL,
    rule_code    TEXT NOT NULL,               -- R1..R14, EC-nn
    detail       TEXT,
    contract_id  INTEGER,
    recorded_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rejection_rule ON rejection(rule_code, as_of);

-- ------------------------------------------------- execution (event-sourced)
CREATE TABLE IF NOT EXISTS order_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        TEXT NOT NULL,
    seq             INTEGER NOT NULL,
    event_type      TEXT NOT NULL CHECK (event_type IN
        ('created','submitted','submission_unknown','accepted','partially_filled',
         'filled','cancel_requested','cancelled','rejected','expired','replaced')),
    payload_json    TEXT,
    occurred_at     TEXT NOT NULL,
    recorded_at     TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    venue           TEXT,                     -- NULL on rows written before v4
    UNIQUE (order_id, seq)
);

CREATE TABLE IF NOT EXISTS fill (
    fill_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        TEXT NOT NULL,
    contract_id     INTEGER NOT NULL,
    qty             INTEGER NOT NULL,
    price           REAL NOT NULL,
    fees            REAL NOT NULL,
    spread_at_fill  REAL,
    repriced_estimate REAL,                   -- for divergence measurement (PRD 6.6)
    filled_at       TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    -- Which venue executed this fill. NULL on rows written before v4, and read
    -- back as `VENUE_UNKNOWN` rather than as the simulator: those rows do not
    -- know their own provenance, and answering for them would be a positive
    -- claim about where money moved, made on no evidence. Provenance travels
    -- with every result (PRD rule 5) and the venue is the provenance of a fill.
    venue           TEXT,
    -- Was `spread_at_fill` measured against the book the decision was priced
    -- from, or estimated from a later quote? 1 only on a fill this process did
    -- not submit and found at the venue, where the quote that was crossed is
    -- unrecoverable. NULL on rows written before v5, which reads as 0 -- not a
    -- default but a proof: no producer of an estimated spread existed then.
    spread_estimated INTEGER,
    -- v8: what was offered, and the two references a fill can be measured
    -- against. Declared here as well as in `_migrate_v8` because the Postgres
    -- mirror learns its columns from THIS file (`postgres.declared_columns`),
    -- and a column it has never heard of is dropped from the copy -- so the
    -- one table the mirror exists to protect would arrive without the record
    -- of how its executions went.
    --
    -- The limit THIS desk placed. NULL on a venue-discovered fill, where there
    -- is no limit of ours at all: `WebullBroker._describe` builds such an
    -- order's intent with `limit_price` falling back to `or 0.01` purely so
    -- the dataclass can exist, and nothing may price off it. NULL, never 0.0 --
    -- 0.0 in `limit_residual` reads as "filled exactly at the limit", which
    -- five of the live ledger's 32 fills genuinely did.
    limit_price     REAL,
    -- Favourable-positive on both sides: limit minus fill on a buy, fill minus
    -- limit on a sell. Written by `trades.residual_of` and by nothing else.
    -- NULL exactly when `limit_price` is NULL.
    limit_residual  REAL,
    -- The touch the recorded option book shows at the fill instant: the ask for
    -- a buy, the bid for a sell. NOT the limit, and the distinction is the
    -- point -- `exits.exit_limit` offers the worse of the printed and the
    -- corrected bid and `entry.entry_limit` takes the higher of the recorded
    -- and the corrected ask, so the limit is placed away from the touch on
    -- purpose. Limit-minus-fill says where the code put the limit; only this
    -- says what the venue gave us. NULL when the book does not cover the
    -- instant, or when the quote was one-sided or zero.
    touch_price     REAL,
    touch_residual  REAL,
    -- Provenance of that touch: the snapshot it came from, the feed that wrote
    -- it, and how far the snapshot sits from the fill (signed; negative is
    -- before). Tiers are never blended, and a touch 49 seconds away is not a
    -- touch 1 second away.
    touch_asof      TEXT,
    touch_source    TEXT,
    touch_gap_s     REAL,
    -- That the book was ASKED, which is a different fact from what it said.
    -- Four live fills predate the option-book recorder and can never be
    -- covered; without this they would be rescanned at every start forever and
    -- "asked, nothing there" would be indistinguishable from "not yet asked".
    touch_lookup_at TEXT,
    -- The rule the touch was matched under (`trades.TOUCH_RULE`). NULL beside
    -- a stamped `touch_lookup_at` is the superseded ingest-stamp rule, which
    -- the next start asks once more; a touch is never summed with another
    -- rule's. Declared here as well as added by `_migrate_v8`, because the
    -- Postgres mirror builds its DDL from this file.
    touch_rule      TEXT,
    -- v11: where `fees` came from -- 'venue_recorded' (the venue's own itemised
    -- fee rows) or 'modelled' (the fee schedule). Written by `record_order` from
    -- `Fill.fee_basis`, which `WebullBroker._fills_from_row` stamps on every live
    -- fill. NULL on every row written before v11 and on every simulator fill,
    -- and read back as None: a row that never said where its fee came from is
    -- not a modelled one (unknown is not zero), and the label never changes a
    -- number. Declared here as well as added by `_migrate_v11`, because the
    -- Postgres mirror builds its DDL from this file.
    fee_basis       TEXT,
    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)
);

CREATE TABLE IF NOT EXISTS position (
    contract_id   INTEGER PRIMARY KEY,
    qty           INTEGER NOT NULL,
    avg_cost      REAL NOT NULL,
    opened_at     TEXT NOT NULL,
    mark          REAL,
    unrealized    REAL,
    version       INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)
);

CREATE TABLE IF NOT EXISTS account_snapshot (
    as_of         TEXT PRIMARY KEY,
    cash          REAL NOT NULL,
    equity        REAL NOT NULL,
    buying_power  REAL NOT NULL,
    realized_pnl  REAL NOT NULL,
    unrealized_pnl REAL NOT NULL,
    friction_spent_today REAL NOT NULL DEFAULT 0,
    recorded_at   TEXT NOT NULL
);

-- --------------------------------------------------------------- learning
CREATE TABLE IF NOT EXISTS reflection (
    reflection_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id   TEXT NOT NULL,
    pending       INTEGER NOT NULL DEFAULT 1,
    outcome_raw   REAL,
    outcome_alpha REAL,
    holding_minutes INTEGER,
    resolved_at   TEXT,                       -- point-in-time gate (EC-43)
    text          TEXT,
    recorded_at   TEXT NOT NULL,
    FOREIGN KEY (decision_id) REFERENCES decision(decision_id)
);

CREATE TABLE IF NOT EXISTS source_reliability (
    source      TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    weight      REAL NOT NULL,
    PRIMARY KEY (source, valid_from)
);

-- ------------------------------------------------------------- operations
-- The CURRENT health of each source, one row per source, written by
-- `tbot.storage.health_log.record_source_health` only when the status changes.
-- `updated_at` is therefore when this state BEGAN, not when the loop last ran:
-- a row reading `dead` at 14:03 means dead since 14:03.
--
-- `unknown` is never written. A source nothing has asked is not a source that
-- failed -- five feeds are disabled for robots.txt reasons and will never be
-- polled -- and recording the absence of evidence as a health state would fill
-- this table with restarts instead of outages.
--
-- `error_count_1h` DOES NOT MEASURE AN HOUR. `SourceHealth.errors_1h`, the only
-- counter that exists to fill it, is incremented on every failure and reset by
-- nothing, so it counts errors since the process started asking. The column
-- name is the schema's and is left alone -- renaming a declared column is not a
-- display-only change -- but the writer states the discrepancy rather than
-- letting a lifetime count be read as an hourly rate.
CREATE TABLE IF NOT EXISTS source_health (
    source        TEXT PRIMARY KEY,
    last_success  TEXT,
    last_failure  TEXT,
    error_count_1h INTEGER NOT NULL DEFAULT 0,
    staleness_s   INTEGER,
    status        TEXT NOT NULL,              -- healthy | degraded | dead
    detail        TEXT,
    updated_at    TEXT NOT NULL
);

-- Every CHANGE of a source's health, appended.
--
-- `source_health` above is keyed on the source, so it holds exactly one row
-- per source and a recovered outage overwrites itself out of existence. That
-- is the whole defect: the ladder computed health for 24 sources every cycle
-- and persisted none of it, so after the fact nobody could say whether a feed
-- had been down, for how long, or what it said while it was. The current-state
-- table answers "is it down now"; this one answers "was it down then", and
-- only the second survives the recovery.
--
-- Appended on change, not on cycle. Measured on the live ledger: ~1,300 cycles
-- a day against 24 registered sources is ~31,200 writes a day to say the same
-- 24 things, every one of them taking the same `write_lock()` the trading
-- loop's own ledger writes take. A status change is a few tens of rows a day.
--
-- Idempotent on (source, at): `at` is the cycle's own timestamp, so a retried
-- cycle rewrites the same key. The stronger guarantee is upstream -- the write
-- happens only when the stored status differs from the observed one, so a
-- repeat with nothing changed writes nothing at all.
CREATE TABLE IF NOT EXISTS source_health_event (
    source        TEXT NOT NULL,
    at            TEXT NOT NULL,              -- ISO8601 UTC, when observed
    status        TEXT NOT NULL,              -- healthy | degraded | dead
    previous      TEXT,                       -- NULL on the first observation
    last_success  TEXT,
    last_failure  TEXT,
    error_count   INTEGER NOT NULL DEFAULT 0, -- since the process started asking
    staleness_s   INTEGER,                    -- NULL when no content was ever seen
    detail        TEXT,
    PRIMARY KEY (source, at)
);
CREATE INDEX IF NOT EXISTS ix_source_health_event_at ON source_health_event(at);

CREATE TABLE IF NOT EXISTS capability_event (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    level       TEXT NOT NULL CHECK (level IN ('L0','L1','L2','L3','L4')),
    reason      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_capability_at ON capability_event(at);

CREATE TABLE IF NOT EXISTS model_call (
    call_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at           TEXT NOT NULL,
    provider     TEXT NOT NULL,
    model        TEXT NOT NULL,
    task         TEXT NOT NULL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    cost_usd     REAL NOT NULL DEFAULT 0,
    latency_ms   INTEGER,
    status       TEXT NOT NULL,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS ix_model_call_at ON model_call(at);

CREATE TABLE IF NOT EXISTS quota_ledger (
    provider     TEXT NOT NULL,
    window_start TEXT NOT NULL,
    requests     INTEGER NOT NULL DEFAULT 0,
    tokens       INTEGER NOT NULL DEFAULT 0,
    reset_at     TEXT,
    PRIMARY KEY (provider, window_start)
);

CREATE TABLE IF NOT EXISTS heartbeat (
    component  TEXT PRIMARY KEY,
    last_seen  TEXT NOT NULL,
    status     TEXT NOT NULL,
    detail     TEXT
);

CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

-- --------------------------------------------------------- the shadow loop
-- What the bot WOULD do every cycle, whether or not it traded, and what
-- actually happened once the hold elapsed. See tbot.learning.shadow.
--
-- Idempotent on (cycle_at, occ_symbol): the same cycle recorded twice (a
-- retry, a restart) replaces the row rather than duplicating it. Unresolved
-- until scored, and scored predictions carry "resolution" of WIN, LOSS or
-- UNKNOWN -- UNKNOWN is a real, kept outcome (no option-book snapshot near
-- the exit instant), never a dropped row and never read as a loss.
CREATE TABLE IF NOT EXISTS shadow_prediction (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock
    market_date     TEXT NOT NULL,             -- Eastern trading date
    rank            INTEGER NOT NULL,          -- position in this cycle's ranked list
    occ_symbol      TEXT NOT NULL,
    root            TEXT,
    right           TEXT NOT NULL,
    strike          REAL NOT NULL,
    expiry          TEXT NOT NULL,
    dte             INTEGER,
    entry_price     REAL,                      -- marketable: crosses the spread
    bid             REAL,
    ask             REAL,
    mid             REAL,
    delta           REAL,
    gamma           REAL,
    theta           REAL,
    vega            REAL,
    iv              REAL,
    spot            REAL,
    spot_source     TEXT,
    signal          TEXT,                      -- the proposing strategy
    confidence      REAL,
    hold_hours      REAL,                      -- the exit ladder's max_hold_hours
    risk_allowed    INTEGER NOT NULL,           -- 1 if the risk rules allowed it
    refusing_rule   TEXT,                       -- reason codes, when refused
    quantity        INTEGER NOT NULL DEFAULT 1,
    resolve_after   TEXT NOT NULL,              -- cycle_at + hold_hours
    resolved        INTEGER NOT NULL DEFAULT 0,
    resolution      TEXT,                       -- WIN | LOSS | UNKNOWN
    exit_at         TEXT,
    exit_price      REAL,
    exit_source     TEXT,                       -- option_book snapshot key used
    pnl_dollars     REAL,
    pnl_pct         REAL,
    recorded_at     TEXT NOT NULL,
    UNIQUE (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_shadow_pending
    ON shadow_prediction(resolved, resolve_after);
CREATE INDEX IF NOT EXISTS ix_shadow_market_date
    ON shadow_prediction(market_date);

-- When a strategy's own parameters last changed (TIER-PROMOTION, 5 Nov 2026). See
-- tbot.learning.tier_promotion.
--
-- A SIBLING of shadow_prediction, not a column on it, for the SAME reason
-- shadow_prediction_context below is one: shadow_prediction is the one table the whole learning
-- record is read from, and this is written so rarely (a parameter changes a handful of times a
-- year, not once a cycle) that putting it there would mean stamping a version onto every row of
-- the hot path to answer a question one row per change already answers. The eligibility clock
-- (CLAUDE.md section 5: "lessons are point-in-time gated") is DERIVED, never stored on the
-- prediction row: a strategy's current window is every `shadow_prediction` row with
-- `cycle_at >= ` the latest row here for that strategy, or every row ever recorded when this
-- table holds none for it yet (version 1, implicit, never bumped). A strategy with no row here
-- has never had its parameters changed since it started being tracked.
--
-- `started_at` is the operator's clock (the instant the new parameters took effect, tz-aware),
-- never this table's own `recorded_at` (when the row was written) -- the two can differ when a
-- change is recorded after the fact, and the eligibility window must cut on the former.
-- Idempotent on (strategy, version): a retried bump cannot duplicate a version number, and the
-- version is assigned by reading the table's own maximum, never passed in by the caller, so a
-- crash between the read and the write just repeats the read next time rather than colliding.
-- Local disk only, like shadow_prediction; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS strategy_parameter_version (
    strategy        TEXT NOT NULL,
    version         INTEGER NOT NULL,
    started_at      TEXT NOT NULL,   -- ISO, tz-aware: the cutoff shadow_prediction.cycle_at is compared against
    reason          TEXT,            -- human note on what changed, optional
    recorded_at     TEXT NOT NULL,   -- ISO, tz-aware: when this row was written, never the cutoff
    PRIMARY KEY (strategy, version)
);
-- Ascending, not descending: the one reader (`current_parameter_version`) orders DESC in its
-- own query and the planner can walk an ascending index backwards just as well, and `DESC` as a
-- bare word inside an index definition is exactly what the schema's own Postgres translator
-- cannot parse (test_the_real_schema_leaves_no_reserved_word_bare) -- a correctness-free word
-- costs a mirror outage for free.
CREATE INDEX IF NOT EXISTS ix_strategy_parameter_version_strategy
    ON strategy_parameter_version(strategy, version);

-- What a shadow prediction's own reason to exist was measured on (LEARN-RICH-SHADOW).
--
-- A SIBLING of shadow_prediction, not columns on it, on purpose: `shadow_prediction` is the
-- one table the whole learning record is read from, `ALTER`ing it would put a migration and a
-- version bump on the hot path of every other signal, and an older reader of the same file
-- (the dashboard process, scripts/shadow_report.py) must keep reading a table whose shape it
-- knows. A row here is written by the SAME function that writes the prediction
-- (`storage.shadow.record_shadow_candidate`, its `context` argument), in the same lock, only
-- when that prediction was actually written, under the same UTC `cycle_at` string, so the join
-- is on the prediction's own natural key. Only the rich-expiry-lifted rows have one today.
--
-- Unknown is not zero: `rich_premium` is NULL when the volatility surface gave no premium for
-- the expiry, never 0.0. `limit_basis` says whether `entry_price` was the book's own ask
-- ('recorded') or a corrected one ('shifted'): a modelled price is never quoted as a recorded
-- one. Local disk only, like the table it describes; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS shadow_prediction_context (
    cycle_at        TEXT NOT NULL,             -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol      TEXT NOT NULL,
    signal          TEXT NOT NULL,             -- the prediction's signal (a row of another signal is not overwritten)
    market_date     TEXT NOT NULL,             -- Eastern trading date
    rich_premium    REAL,                      -- the expiry's premium over realised, a fraction of vol; NULL = none read
    rich_band       REAL,                      -- the drive's own line at the time, a fraction of vol
    richness        TEXT,                      -- the surface's own word for the expiry
    limit_basis     TEXT,                      -- 'recorded' | 'shifted': how entry_price was struck
    limit_shift     REAL,                      -- dollars per share a correction moved the limit
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_shadow_context_signal_date
    ON shadow_prediction_context(signal, market_date);

-- The raw decision-time values a strategy actually read, that `shadow_prediction` itself has
-- no column for (RAW-FEATURE-CAPTURE, 7 Nov 2026). The operator's own words: "can you store all
-- these values... at what time, at what price, and all these parameters... so that in the
-- future we can make it to learn."
--
-- A SIBLING of shadow_prediction, not columns on it, for the same reason shadow_prediction_context
-- is one, immediately above: shadow_prediction is the hot-path table every signal writes and
-- every older reader already knows the shape of. Written by the SAME function that writes the
-- prediction (`storage.shadow.record_shadow_candidate`, its `features` argument), in the same
-- lock, only when that prediction was itself written, under the same UTC `cycle_at` string --
-- the join is on the prediction's own natural key, exactly like the context table.
--
-- `od_*` columns are the opening drive's own reading (`DriveReading`/`ChartVerdict`/
-- `TrendStrengthReading`); `mr_*` columns are `macd_rsi`'s own reading (`BarReading`, read as
-- `r` at its call site); `ss_*` columns are `strategy_space`'s own evidence for the firing side
-- (`Fire.strength`, `SideEvidence.bound`/`mean`/`sd`/`n`/`score` -- `bound`/`score` are exactly
-- what `strategy_space_bound_z` feeds into `mean - z*sd/sqrt(n)`/`mean/sd - z/sqrt(n)`;
-- RAW-FEATURE-CAPTURE-SS, 8 Nov 2026). A row carries ONLY the columns its own signal actually
-- has -- an opening_drive row's `mr_*`/`ss_*` columns are NULL, a macd_rsi row's `od_*`/`ss_*`
-- columns are NULL, a strategy_space row's `od_*`/`mr_*` columns are NULL, and a row from any
-- other signal (signal_desk, long_term) carries none of the three, because that proposer
-- supplies no raw numbers this table exists to hold. `volume`/`open_interest` are the one pair
-- every signal's candidate quote already carries, win or lose which proposer fired.
--
-- Unknown is not zero, same as every other table in this file: a column is NULL when the
-- upstream reading itself was never computed (the chart/trend gate was off, the series could
-- not be read, the source didn't publish a size), never a placeholder 0.0.
--
-- `od_why`/`od_bar_age_s`/`od_in_window`/`od_quote_age_s`/`od_underlying_age_s` (OD-MAXIMAL-
-- CAPTURE, 13 Nov 2026, `docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md` Tier 1 item 4):
-- `od_why` is `DriveReading.why` verbatim, `od_bar_age_s`/`od_in_window` are
-- `DriveReading.bar_age_s`/`.in_window`, and `od_quote_age_s`/`od_underlying_age_s` are the real
-- `OrderIntent`'s own `quote_age_s`/`underlying_age_s` (already computed for every strategy's
-- order, never new computation) -- `None` on the confidence-refusal counterfactual, which builds
-- no real `OrderIntent` to read them from.
--
-- `mr_reason`/`mr_bar_ts`/`mr_closes_at`/`mr_age_s`/`mr_holes`/`mr_in_window`/`mr_slot_ts`
-- (MR-MAXIMAL-CAPTURE, 13 Nov 2026, same plan doc, Tier 1 item 5): `mr_reason` is
-- `Decision.reason` (the fuller of the two candidate text fields at this write site --
-- `BarReading.why` is the empty string whenever a signal actually fires, since it is only ever
-- populated on a non-`ok` state, so it is not captured here as its own column; see
-- `docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`'s own status table for the note).
-- `mr_bar_ts`/`mr_closes_at` are `BarReading.bar_ts`/`.closes_at`; `mr_age_s`/`mr_holes` are
-- `BarReading.age_s`/`.holes`; `mr_in_window`/`mr_slot_ts` are `Decision.in_window`/`.slot_ts`.
-- `mr_rsi_prev`/`mr_hist_prev` already existed before this entry (RAW-FEATURE-CAPTURE, 7 Nov
-- 2026) -- the plan doc's own inventory of what was missing was wrong on that point, confirmed
-- by reading this table's existing columns and `decision_features`'s existing mapping. No
-- `mr_quote_age_s`/`mr_underlying_age_s`: `od_quote_age_s`/`od_underlying_age_s` (immediately
-- above) are already the real `OrderIntent`'s own age fields for EVERY signal's row in this
-- table, macd_rsi included (`decision_features`'s `quote_age_s`/`underlying_age_s` parameters
-- are not gated by which strategy fired) -- a second, `mr_`-prefixed copy of the identical two
-- numbers would be pure duplication, not new information.
--
-- WRITE-ONLY INFRASTRUCTURE as of 7 Nov 2026: nothing reads this table into any decision yet.
-- `tbot.learning.parameter_tuner.register_measured_target` is what this is FOR -- it still
-- honestly returns "insufficient -- no measured-target method" for every key until a later
-- phase computes a real target off rows accumulated here. Local disk only, like the table it
-- describes; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS shadow_decision_features (
    cycle_at        TEXT NOT NULL,             -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol      TEXT NOT NULL,
    signal          TEXT NOT NULL,             -- the prediction's signal (a row of another signal is not overwritten)
    market_date     TEXT NOT NULL,             -- Eastern trading date
    od_move             REAL,                  -- opening_drive: fraction of the official open
    od_session_open     REAL,
    od_last             REAL,
    od_why              TEXT,                  -- opening_drive: DriveReading.why, free text (OD-MAXIMAL-CAPTURE)
    od_bar_age_s        REAL,                  -- opening_drive: DriveReading.bar_age_s
    od_in_window        INTEGER,               -- opening_drive: DriveReading.in_window, 0/1
    od_quote_age_s      REAL,                  -- opening_drive: the real OrderIntent's own quote_age_s
    od_underlying_age_s REAL,                  -- opening_drive: the real OrderIntent's own underlying_age_s
    od_macd_hist        REAL,                  -- opening_drive's chart gate (CHART-GATE)
    od_ema              REAL,
    od_rsi              REAL,
    od_close            REAL,
    od_bars             INTEGER,
    od_adx              REAL,                  -- TREND-STRENGTH, ADX(14), record-only
    mr_rsi              REAL,                  -- macd_rsi's own BarReading
    mr_rsi_prev         REAL,
    mr_macd             REAL,
    mr_signal           REAL,                  -- the MACD signal LINE, not the fired pattern's name
    mr_hist             REAL,
    mr_hist_prev        REAL,
    mr_hist_prev2       REAL,
    mr_adx              REAL,
    mr_move_pct         REAL,
    mr_move_mult        REAL,
    mr_reason           TEXT,                  -- macd_rsi: Decision.reason, free text (MR-MAXIMAL-CAPTURE)
    mr_bar_ts           TEXT,                  -- macd_rsi: BarReading.bar_ts, Eastern ISO
    mr_closes_at        TEXT,                  -- macd_rsi: BarReading.closes_at, Eastern ISO
    mr_age_s            REAL,                  -- macd_rsi: BarReading.age_s
    mr_holes            INTEGER,               -- macd_rsi: BarReading.holes
    mr_in_window        INTEGER,               -- macd_rsi: Decision.in_window, 0/1
    mr_slot_ts          TEXT,                  -- macd_rsi: Decision.slot_ts, Eastern ISO
    ss_strength         REAL,                  -- strategy_space: the firing Fire's own trigger reading
    ss_bound            REAL,                  -- strategy_space: SideEvidence.bound, mean - z*sd/sqrt(n)
    ss_mean             REAL,                  -- strategy_space: SideEvidence.mean
    ss_sd               REAL,                  -- strategy_space: SideEvidence.sd
    ss_n                INTEGER,               -- strategy_space: SideEvidence.n backing mean/sd/bound
    ss_score            REAL,                  -- strategy_space: SideEvidence.score, mean/sd - z/sqrt(n)
    volume              REAL,                  -- the candidate quote's own OptionQuote.volume
    open_interest       REAL,
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_shadow_features_signal_date
    ON shadow_decision_features(signal, market_date);

-- MEASUREMENT ONLY, changes no order: what a volatility-aware position size WOULD have been for
-- a candidate the desk already sized with a fixed integer (VOL-SIZING-OVERLAY, 8 Nov 2026,
-- docs/AUDIT-2026-11-07-full-system-review.md professional-practice comparison -- "every live
-- strategy sizes with a fixed integer... never by volatility"). A SIBLING of shadow_prediction,
-- same pattern and same (cycle_at, occ_symbol) key as shadow_prediction_context and
-- shadow_decision_features, written by the SAME function and under the SAME lock, only when the
-- prediction itself was written.
--
-- `shadow_prediction.quantity` already holds the actual size the desk used; this table holds
-- ONLY the hypothetical alternative, so a reader comparing the two always joins back to the
-- prediction row for the real number rather than this table duplicating it.
--
-- `iv_used` is the contract's own already-fetched implied volatility (the same `OptionQuote.iv`
-- `shadow_prediction.iv` stores, read again here rather than re-fetched) -- NOT trailing realised
-- volatility of the underlying, which is not available at this write site without new plumbing
-- `view.realised_vol` never reaches `record_forward_cycle`'s call site today. Stated here, not
-- hidden, same as every other scope limit this repository's sibling tables record. `basis`
-- names which formula produced `vol_aware_quantity`, so a later change to the formula does not
-- retroactively relabel an old row's number.
--
-- Unknown is not zero: a row with no readable IV writes NULL to `vol_aware_quantity` and
-- `iv_used`, never a 0 or a copy of the actual quantity.
--
-- WRITE-ONLY INFRASTRUCTURE as of 8 Nov 2026: nothing reads this table into any decision, and
-- nothing it computes ever changes a real or paper order's actual size. Local disk only, like
-- the sibling tables above it; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS shadow_sizing_overlay (
    cycle_at            TEXT NOT NULL,          -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol          TEXT NOT NULL,
    signal              TEXT NOT NULL,          -- the prediction's signal (a row of another signal is not overwritten)
    market_date         TEXT NOT NULL,          -- Eastern trading date
    iv_used             REAL,                   -- the contract's own OptionQuote.iv at this cycle
    vol_aware_quantity  REAL,                    -- the hypothetical size; NULL when iv_used is NULL
    basis               TEXT NOT NULL,          -- which formula produced vol_aware_quantity
    recorded_at         TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_shadow_sizing_signal_date
    ON shadow_sizing_overlay(signal, market_date);

-- One graded observation per ARM per SESSION per direction (LEARN-RICH-SHADOW 2).
--
-- An arm is the contract the opening drive WOULD have taken on the cycle it first fired, with
-- the cost gate, the spread rule and the rich-expiry skip lifted (signals
-- `opening_drive_arm_N0`, `_L1`, `_L2`; the rows themselves are in `shadow_prediction`, graded
-- by the same resolver). The independent unit is the session, so the natural key of this table
-- IS `(market_date, signal, right)`: the primary key is the guard that a restart on the same
-- session, or a loop that fires seventy-five times, writes ONE row, not seventy-five. It lives
-- here and not as a unique index on `shadow_prediction` because that table's key cannot be
-- widened without a rebuild and it holds many rows per signal per day.
--
-- `cycle_at` is the cycle's TRUE instant; the prediction is stored a few microseconds later
-- (`key_cycle_at`: +1 N0, +2 L1, +3 L2) because `shadow_prediction` is unique on
-- `(cycle_at, occ_symbol)` and two arms may pick the same contract. Unknown is not zero: a
-- number nobody could read is NULL. Local disk only, like the table it describes.
CREATE TABLE IF NOT EXISTS shadow_arm_session (
    market_date     TEXT NOT NULL,             -- Eastern trading date of the session
    signal          TEXT NOT NULL,             -- opening_drive_arm_N0 | _L1 | _L2
    right           TEXT NOT NULL,             -- C (an up drive) | P (a down drive)
    arm             TEXT NOT NULL,             -- N0 | L1 | L2
    cycle_at        TEXT NOT NULL,             -- the cycle the drive first fired on, UTC ISO
    key_cycle_at    TEXT NOT NULL,             -- the prediction's own cycle_at (cycle_at + arm us)
    occ_symbol      TEXT NOT NULL,
    dte             INTEGER,
    abs_delta       REAL,
    cost            REAL,                      -- dollars: limit x 100 x quantity
    spread_dollars  REAL,                      -- (ask - bid) x 100: one round trip's spread
    spread_fraction REAL,                      -- (ask - bid) / mid
    friction        REAL,                      -- round_trip_friction(): the cost gate's input
    rich_premium    REAL,                      -- the expiry's premium over realised, a fraction of vol
    rich_band       REAL,                      -- the drive's own rich line at the time
    stages_failed   TEXT NOT NULL,             -- COST_GATE;SPREAD;RICH_SKIP in that order, or NONE
    same_as         TEXT,                      -- other arms / DRIVE that picked this contract
    fire_move       REAL,                      -- the move from the open the drive fired on
    limit_basis     TEXT,                      -- 'recorded' | 'shifted': how entry_price was struck
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (market_date, signal, right)
);
CREATE INDEX IF NOT EXISTS ix_shadow_arm_session_arm
    ON shadow_arm_session(arm, market_date);

-- A STANDING shadow arm for selling option premium, hypothetically, continuously (S4, 8 Nov
-- 2026 backlog item, docs/AUDIT-2026-11-07-full-system-review.md section 5/6: "every live
-- strategy only buys... the team's own VRP study tested [selling volatility] directly (8
-- structures, 33 real sessions) and found 0 survived -- mainly from giving up the overnight
-- premium"). That one-off study's exact structure list and pricing/resolution rule are NOT
-- found anywhere else in this repository (checked: `git log --all -S` for "VRP", "33
-- sessions", "8 structures" and "volatility risk premium" across every branch matches only
-- the audit document itself and the status file copied from it -- no commit, module, test or
-- research note ever built or ran it). `tbot.shadow_learning.research.vrp_shadow` states this plainly and
-- reconstructs eight STANDARD short-premium structures by name rather than inventing a
-- replica of an unfound original; see that module's own docstring for exactly which eight and
-- why. NOT CLAIMED: any edge -- the prior study (as described) found 0 of 8 worked, and this
-- arm exists to keep measuring the same hypothesis forward, not to act on it.
--
-- NOT a sibling of `shadow_prediction` -- there is no per-candidate prediction here to join
-- against; a structure is not any proposer's candidate, it is built independently off the
-- cycle's own chain snapshot. The shape instead extends `shadow_arm_session` immediately
-- above: ONE independent observation per STRUCTURE per SESSION, so the natural key is
-- `(market_date, structure)` -- the primary key is the idempotency guard that a restart, or a
-- loop that ticks this cycle hundreds of times, opens the structure once, not once per tick.
-- Unlike `shadow_arm_session`, a row here is touched on EVERY cycle it is open, not written
-- once: the legs are fixed at `opened_at` and never rewritten after that (so a later cycle's
-- differently-selected strikes can never overwrite what was actually opened), while
-- `last_debit_to_close`/`last_mtm_pnl`/`last_priced_at` are updated every cycle the structure
-- stays open, continuously marking the hypothetical position to the live book exactly as the
-- cycle that opened it saw it. `resolved`/`resolution`/`realized_*` are written exactly once,
-- at this session's own flatten cutoff (the same same-day-only constraint every live strategy
-- here already has -- never held overnight -- which is the literal mechanism the prior study
-- attributed its own result to) or `UNRESOLVABLE` when a leg's contract can no longer be
-- priced at all before that cutoff arrives.
--
-- Every price is pessimistic by construction, like the paper simulator: opening a SELL leg is
-- priced at that leg's own `bid` (the worst a seller crossing the spread would receive) and a
-- BUY leg at its own `ask`; closing reverses both. Unknown is not zero: `credit_received`,
-- `last_debit_to_close`, `last_mtm_pnl`, `realized_debit_to_close` and `realized_pnl` are NULL
-- whenever a leg cannot be priced that cycle, never a fabricated number, and `resolution`
-- names `UNRESOLVABLE` rather than guessing a result. `legs` is a JSON array of
-- `{occ_symbol, right, strike, action}`, one entry per leg, written once at open and read back
-- (never re-derived) by every later cycle's repricing. `pricing_basis` names the one function
-- version that produced every dollar figure in the row, so a later change to the pricing
-- convention never retroactively relabels an old row's numbers.
--
-- WRITE-ONLY INFRASTRUCTURE as of 8 Nov 2026: nothing reads this table into any decision, and
-- nothing it computes can ever build an `OrderIntent` or reach a real or paper order --
-- `tbot.shadow_learning.research.vrp_shadow` imports no part of `tbot.engine`/`tbot.risk`/`tbot.broker`/
-- `tbot.capital`/`tbot.money`/`tbot.app`/any proposer, enforced by
-- `tests/test_vrp_shadow_cannot_reach_the_live_desk.py`. Local disk only, like every sibling
-- table above it; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS vrp_shadow_structure (
    market_date             TEXT NOT NULL,        -- Eastern trading date of the session
    structure               TEXT NOT NULL,        -- short_straddle | short_strangle_16d | ...
    expiry                  TEXT NOT NULL,        -- the expiry chosen when opened, YYYY-MM-DD
    dte_at_open             INTEGER NOT NULL,
    opened_at               TEXT NOT NULL,        -- UTC ISO, the cycle that first built this
    spot_at_open            REAL NOT NULL,
    legs                    TEXT NOT NULL,         -- JSON [{occ_symbol, right, strike, action}]
    credit_received         REAL,                  -- dollars, pessimistic open; NULL = unpriceable
    pricing_basis           TEXT NOT NULL,         -- which formula priced every figure in this row
    last_priced_at          TEXT,                  -- UTC ISO of the most recent mark
    last_debit_to_close     REAL,                   -- dollars to close right now; NULL = unpriceable
    last_mtm_pnl            REAL,                   -- credit_received - last_debit_to_close
    resolved                INTEGER NOT NULL DEFAULT 0,
    resolved_at             TEXT,
    resolution              TEXT,                   -- FLATTEN | UNRESOLVABLE
    realized_debit_to_close REAL,
    realized_pnl            REAL,
    recorded_at             TEXT NOT NULL,          -- this row's own last write time
    PRIMARY KEY (market_date, structure)
);
CREATE INDEX IF NOT EXISTS ix_vrp_shadow_structure_resolved
    ON vrp_shadow_structure(resolved, market_date);

-- ----------------------------------------------------- exits v2: trend shadow
-- What the trend exit (`risk.exits.should_exit(trend=...)`) WOULD have sold,
-- on every closed bar the rule fires on, whether or not `exit_trend_mode` is
-- armed to act on it. See docs/audit/DESIGN-exits-v2.md §3.5.
--
-- `exit_trend_mode` has three settings and this table is the gate between the
-- last two: `off` writes nothing here at all; `shadow` writes one row every
-- cycle the verdict would fire and takes no action; `act` refuses to arm
-- until at least 30 of these rows have RESOLVED -- CLAUDE.md's sample floor
-- ("Nothing adapts below its sample floor"), enforced by counting
-- `resolved = 1` rather than trusted to whatever counts every row including
-- the ones still open. The config default stays `off`
-- (DESIGN-exits-v2.md §3: "default off"), not `shadow` -- this comment
-- named the wrong one until EXV-2 corrected it.
--
-- **Natural key: (venue, occ_symbol, opened_at, rule, bar_ts).** Venue is in
-- the key, not decoration -- DESIGN-exits-v2.md §8 names this explicitly
-- ("trend shadow rows ... per venue in the key"), because a would-fire
-- verdict is a claim about what one specific venue's book would have done on
-- that bar, and two venues computing the same rule on the same bar are two
-- observations, never one (CLAUDE.md: "never mix sources inside one
-- snapshot"). `rule` carries the variant along with the rule name (e.g.
-- "TR-DON(10)" versus "TR-DON(10)+loss_cut", §3.3/§10 D2): the profit-only
-- rule and its loss-cut sibling are computed on the same bar for the same
-- position and must never collapse into one row -- CLAUDE.md is explicit
-- that data provenance travels with every result and tiers are never
-- blended, and a profit-only verdict is not the same finding as a loss-cut
-- one just because they shared an instant.
--
-- Idempotent on that key, `ON CONFLICT DO NOTHING` exactly like
-- `order_events`: the same cycle re-evaluating the same closed bar for a
-- position that has not yet resolved writes nothing a second time.
--
-- **Unresolved until the position actually closes.** `resolved_at`,
-- `would_exit_price` and the `pnl_*` columns stay NULL until then, and the
-- shadow exit is priced on the bar AFTER the one the verdict fired on, never
-- the firing bar's own close -- the same same-bar-fill mistake CLAUDE.md
-- names for every backtest here ("signals fire on a bar's close and fill on
-- the next"). A row is a real observation, priced against what the market
-- actually did next, never a promise about what the rule would have gotten.
--
-- Point-in-time gated like every lesson this project keeps (CLAUDE.md §5): a
-- row counts toward the 30-observation floor only once `resolved = 1`, so
-- `act` cannot arm on verdicts the position has not yet lived through.
CREATE TABLE IF NOT EXISTS exit_shadow (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    venue             TEXT NOT NULL,
    occ_symbol        TEXT NOT NULL,
    opened_at         TEXT NOT NULL,           -- ISO8601, tz-aware; the lot's key
    rule              TEXT NOT NULL,           -- e.g. "TR-DON(10)", "...+loss_cut"
    bar_ts            TEXT NOT NULL,           -- the closed bar the verdict fired on
    signal_at         TEXT NOT NULL,           -- the cycle clock that took the verdict
    avg_cost          REAL NOT NULL,           -- the lot's entry, for the shadow P&L
    qty               INTEGER NOT NULL,
    bid_at_signal     REAL,                    -- EA-2: the firing observation's own bid (S0); NULL = none
    would_exit_at     TEXT,                    -- the NEXT observation, never the firing bar
    would_exit_price  REAL,                    -- priced at that observation's bid
    resolved          INTEGER NOT NULL DEFAULT 0,
    resolved_at       TEXT,                    -- when the position actually closed
    exit_reason       TEXT,                    -- how the position actually closed
    pnl_dollars       REAL,
    pnl_pct           REAL,
    recorded_at       TEXT NOT NULL,
    UNIQUE (venue, occ_symbol, opened_at, rule, bar_ts)
);
CREATE INDEX IF NOT EXISTS ix_exit_shadow_pending
    ON exit_shadow(resolved);
CREATE INDEX IF NOT EXISTS ix_exit_shadow_rule
    ON exit_shadow(rule, resolved);

-- One row per held lot per cycle: its bid/ask/mark, nothing else. RECORD ONLY.
-- Before this table there was no stored price between a position's entry and
-- its exit: `Position` carries no bid/ask/mark field and the engine's own
-- high-water-mark state lived in memory, lost on every restart. Only the
-- entry, the exit and the peak recorded at exit time existed, so "what if
-- the exit rule had been different" could never be answered with
-- confidence, only guessed at. Written by
-- `Engine._record_position_price_snapshot`, called from `_run_exits`'s own
-- per-position loop with the exact `quote`/`mark` the real exit decision used
-- this cycle -- no second fetch, no second source. Read by nothing that
-- trades, and by nothing at all today: see
-- test_nothing_reads_the_position_price_snapshot.py.
CREATE TABLE IF NOT EXISTS position_price_snapshot (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at      TEXT NOT NULL,           -- UTC ISO: the engine's own tick clock (`now`)
    venue         TEXT NOT NULL,
    occ_symbol    TEXT NOT NULL,
    opened_at     TEXT NOT NULL,           -- ISO8601, tz-aware; the lot's key, so a
                                            -- closed-and-reopened contract is never blended
    bid           REAL,                    -- NULL = unknown, never 0.0
    ask           REAL,
    mark          REAL,
    quote_age_s   REAL,                    -- NULL = unknown/unstamped, never 0
    recorded_at   TEXT NOT NULL,           -- wall-clock write time, UTC ISO
    UNIQUE (venue, occ_symbol, opened_at, cycle_at)
);
CREATE INDEX IF NOT EXISTS ix_position_price_snapshot_symbol
    ON position_price_snapshot(occ_symbol, cycle_at);

-- Every Databento request that could be billed, and what it cost.
--
-- The operator's grant is $125 of credit and the instruction was to stop
-- before reaching it. That makes this table the enforcement point, not a
-- report: `tbot.data.databento` refuses to issue a request whose reservation
-- would carry the running total past the configured ceiling, and the total is
-- read from here on every single call rather than held in memory, for the same
-- reason account state is recomputed for every candidate -- a cached total is
-- a total that is wrong as soon as anything else spends.
--
-- Append-only, one row per attempt. Deliberately NOT idempotent on the query
-- fingerprint: two identical requests are two real charges, and a UNIQUE that
-- collapsed them would under-count the bill. Avoiding the second charge is the
-- response cache's job, which is a different concern and sits upstream.
CREATE TABLE IF NOT EXISTS databento_spend (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    requested_at    TEXT NOT NULL,              -- ISO, tz-aware
    endpoint        TEXT NOT NULL,              -- e.g. timeseries.get_range
    fingerprint     TEXT NOT NULL,              -- stable hash of the parameters
    dataset         TEXT,
    schema_name     TEXT,
    symbols         TEXT,
    start_at        TEXT,
    end_at          TEXT,
    estimate_usd    REAL NOT NULL,              -- get_cost, before the request
    reserved_usd    REAL NOT NULL,              -- estimate * margin; what we hold
    settled_usd     REAL,                       -- NULL while in flight
    bytes_received  INTEGER,
    state           TEXT NOT NULL,              -- RESERVED | SETTLED | REFUSED | FAILED
    detail          TEXT,
    settled_at      TEXT
);
CREATE INDEX IF NOT EXISTS ix_databento_spend_state
    ON databento_spend(state);

-- Every directional reading a signal produced, whether or not it was acted on.
--
-- The bot learns from round trips, and it makes about three a day while
-- discarding roughly 3,900 readings -- ten signal tags across ~390 cycles, each
-- carrying a direction and a confidence. At three observations a day a strategy
-- needs ten trading days before `earned.MIN_INDEPENDENT` even permits it to
-- adapt, which is why nothing in this system has ever adapted.
--
-- A reading is a testable claim on its own: "momentum says down at 0.20, now".
-- Grading it against the underlying costs nothing, risks nothing, and needs no
-- option book -- only the spot then and the spot later. On a five-minute horizon
-- the readings five minutes apart do not overlap, so one session yields ~78
-- independent observations per tag instead of three.
--
-- DELIBERATELY A SEPARATE TABLE FROM `fill` AND `shadow_prediction`. These are
-- predictions about the underlying, never trades, and CLAUDE.md is explicit that
-- data provenance travels with every result and tiers are never blended. A
-- reading that was right is not evidence that a trade would have paid: it says
-- nothing about spread, decay or fill. Keeping them in one table would make that
-- mistake a single careless JOIN away.
--
-- Idempotent on (cycle_at, tag, horizon_min): a retried cycle or a restart
-- replaces the row rather than duplicating it.
CREATE TABLE IF NOT EXISTS signal_reading (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock
    market_date     TEXT NOT NULL,             -- Eastern trading date
    tag             TEXT NOT NULL,             -- signal name, or name_inverted
    direction       TEXT NOT NULL,             -- up | down
    confidence      REAL,
    acted_on        INTEGER NOT NULL DEFAULT 0, -- 1 if it cleared the acting bar
    spot_at         REAL,                      -- underlying when the claim was made
    spot_source     TEXT,
    horizon_min     REAL NOT NULL,
    resolve_after   TEXT NOT NULL,             -- cycle_at + horizon_min
    resolved        INTEGER NOT NULL DEFAULT 0,
    spot_at_resolve REAL,
    realised_move   REAL,                      -- signed fraction of spot_at
    correct         INTEGER,                   -- 1 | 0, NULL while unresolved
    resolve_source  TEXT,
    recorded_at     TEXT NOT NULL,
    UNIQUE (cycle_at, tag, horizon_min)
);
CREATE INDEX IF NOT EXISTS ix_signal_reading_pending
    ON signal_reading(resolved, resolve_after);
CREATE INDEX IF NOT EXISTS ix_signal_reading_tag
    ON signal_reading(tag, market_date);

-- The hold-horizon grade of a signal reading (PRD J5.4). A SEPARATE table from
-- `signal_reading` above, for exactly the reason that table's own header gives:
-- CLAUDE.md requires provenance to travel with every result and tiers to never
-- be blended. A 5-minute direction grade and a hold-horizon (today 120-minute)
-- direction grade are different claims, graded on different windows and
-- different entry rules, and joining them in one query would be the same
-- mistake as storing a reading beside a fill.
--
-- See docs/audit/DESIGN-learning-speedup-2026-09-27.md section 4.1, which
-- this DDL is copied from. Not wired to any writer or reader yet (that is
-- section 7 groups L2/L4/L5): creating this table changes no behaviour.
--
-- Every reading the desk emits gets a row here, including one that can never
-- count toward the prior: `excluded_reason` names why (delayed | stale_spot |
-- reduced | degraded | crosses_close | no_entry | gap | source_switch), and a
-- row is never dropped silently and never counted while excluded_reason is set.
--
-- Idempotent on (cycle_at, tag, horizon_min), like `signal_reading`.
CREATE TABLE IF NOT EXISTS signal_reading_hold (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at            TEXT NOT NULL,        -- UTC, tz-aware
    market_date         TEXT NOT NULL,        -- Eastern
    tag                 TEXT NOT NULL,
    direction           TEXT NOT NULL,        -- up | down
    horizon_min         REAL NOT NULL,        -- shadow.hold_hours(config)*60 at record time
    capability_level    TEXT,                 -- result.level at record time; NULL = unknown = never counted
    worst_level         TEXT,                 -- lowest level observed on any cycle in [entry_at, resolve_after]
    level_seen_at       TEXT,                 -- the last cycle that observed the level for this pending row
    spot_source         TEXT,
    underlying_realtime INTEGER,              -- 1 | 0 | NULL
    spot_age_s          REAL,                 -- now - snap.ingest_ts
    session_close       TEXT,                 -- market_calendar.session_for(market_date).close, never a constant
    flatten_at          TEXT,                 -- session_close - close_before_end_min (exits.py:398)
    entry_at            TEXT,                 -- first FRESH same-source real-time spot on a LATER cycle
    entry_spot          REAL,
    entry_source        TEXT,
    resolve_after       TEXT,                 -- entry_at + horizon; set only at entry, and only if it fits before flatten_at
    resolved            INTEGER NOT NULL DEFAULT 0,
    resolved_at         TEXT,                 -- the point-in-time stamp (signal_reading lacked this; see the v9 migration)
    exit_spot           REAL,
    realised_move       REAL,
    correct             INTEGER,
    resolve_source      TEXT,
    excluded_reason     TEXT,                 -- delayed | stale_spot | reduced | degraded | crosses_close | no_entry | gap | source_switch
    recorded_at         TEXT NOT NULL,
    UNIQUE (cycle_at, tag, horizon_min)
);
CREATE INDEX IF NOT EXISTS ix_signal_reading_hold_pending
    ON signal_reading_hold(resolved, resolve_after);
CREATE INDEX IF NOT EXISTS ix_signal_reading_hold_tag
    ON signal_reading_hold(tag, market_date, horizon_min);

-- The per-tag, refute-only prior computed over `signal_reading_hold`, one row
-- per scheduled look (design section 4.2). L1 owns this file and creates the
-- table; the writer (`learning/reading_prior.py`) belongs to build group L2.
--
-- Idempotent on (look_date, tag, horizon_min): a restart or a retried look
-- replaces that look's row rather than duplicating it.
CREATE TABLE IF NOT EXISTS reading_prior_verdict (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    look_date      TEXT NOT NULL,        -- Eastern
    tag            TEXT NOT NULL,        -- parent tag; a mirror is the same claim
    horizon_min    REAL NOT NULL,
    study_start    TEXT NOT NULL,
    look_no        INTEGER NOT NULL,
    max_looks      INTEGER NOT NULL,
    k_claims       INTEGER NOT NULL,
    k_total        INTEGER NOT NULL,
    z              REAL NOT NULL,
    n              INTEGER NOT NULL,
    sessions       INTEGER NOT NULL,
    wins           INTEGER NOT NULL,
    lower          REAL,
    upper          REAL,
    base           REAL,                 -- NULL below the floor: no rate is quoted
    verdict        TEXT NOT NULL,        -- insufficient | unsettled | refuted | supported
    loso_holds     INTEGER NOT NULL,     -- 1 only if every leave-one-session-out verdict equals verdict
    status         TEXT NOT NULL,        -- the acted-on state after hysteresis
    armed          INTEGER NOT NULL,
    as_of          TEXT NOT NULL,
    recorded_at    TEXT NOT NULL,
    UNIQUE (look_date, tag, horizon_min)
);
CREATE INDEX IF NOT EXISTS ix_reading_prior_verdict_tag
    ON reading_prior_verdict(tag, horizon_min, look_date);

-- The watch-only pre-market call (docs/audit/DESIGN-premarket-predictor-
-- 2026-09-28.md section 6). One row per Eastern market date per symbol: what the
-- rule called before the open, every input it used, and -- once graded -- what
-- TSLA actually did from the official open to open + 15 minutes.
--
-- **Never read by the trading path.** Nothing here places, sizes or blocks an
-- order; the table exists so a report can say, after 30 graded calls, whether
-- the rule beat chance after costs.
--
-- **No migration and no SCHEMA_VERSION bump.** A new table is not a change to an
-- existing one, and migrate() runs this whole file on every start, the same as
-- exit_shadow and signal_reading_hold (test_a_new_table_bumped_the_schema_
-- version).
--
-- Every timestamp is UTC ISO-8601 with microseconds and an explicit offset, so a
-- SQL string comparison IS a time comparison -- the write guards below rely on
-- it. The guards live in the SQL (storage/premarket_call.py), not only in the
-- caller: call fields change only while `final = 0` and before session_open,
-- outcome fields only while `graded = 0`. A graded row is never rewritten.
--
-- Unknown is NULL, never 0: an absent gap, an unknown news health and a GEX row
-- that could not be used are all recorded as absent, with the reason beside
-- them (gap_why, news_why, gex_why).
CREATE TABLE IF NOT EXISTS premarket_call (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    -- identity
    market_date         TEXT NOT NULL,           -- Eastern session date
    symbol              TEXT NOT NULL,
    rule_version        TEXT NOT NULL,           -- rows of two versions are never pooled
    params_json         TEXT NOT NULL,           -- every pre-registered constant, as stored
    session_open        TEXT NOT NULL,
    session_close       TEXT NOT NULL,
    recorded_at         TEXT NOT NULL,           -- first write; never moved
    -- the call
    call                TEXT NOT NULL,           -- up | down | no_call | missed
    reason              TEXT NOT NULL,
    reason_detail       TEXT,
    final               INTEGER NOT NULL DEFAULT 0,
    called_at           TEXT,                    -- NULL on a missed morning
    first_attempt_at    TEXT,
    attempts            INTEGER NOT NULL DEFAULT 0,
    lead_s              REAL,                    -- session_open - called_at
    last_error          TEXT,
    -- gap
    gap                 REAL,
    gap_price           REAL,
    gap_price_at        TEXT,
    gap_age_s           REAL,
    prior_close         REAL,
    gap_source          TEXT,
    gap_usable          INTEGER,
    gap_why             TEXT,
    -- news (pre-ceiling confidence; social never votes)
    news_ok             INTEGER,
    news_net            REAL,
    news_up             INTEGER,
    news_down           INTEGER,
    news_unclear        INTEGER,
    news_why            TEXT,
    news_clusters_json  TEXT,
    -- social (recorded, not voting)
    social_up           INTEGER,
    social_down         INTEGER,
    social_unclear      INTEGER,
    social_up_conf      REAL,
    social_down_conf    REAL,
    social_unclear_conf REAL,
    -- gex (recorded, not voting; values copied because the source row can be
    -- overwritten in place after called_at)
    gex_snapshot_ts     TEXT,
    gex_source          TEXT,
    gex_oi_asof         TEXT,
    gex_age_s           REAL,
    gex_usable          INTEGER,
    gex_why             TEXT,
    zero_gamma_level    REAL,
    call_wall           REAL,
    put_wall            REAL,
    total_gex           REAL,
    -- calendar
    events_json         TEXT,
    -- outcome (a market fact for every row, called or not)
    outcome_source      TEXT,
    open_price          REAL,
    first_close         REAL,
    end_price           REAL,
    move                REAL,
    move_tradeable      REAL,                    -- descriptive only; never the verdict
    cost_frac           REAL,
    outcome             TEXT,                    -- up | down | flat
    result              TEXT,                    -- right | wrong | flat | not_scored
    graded              INTEGER NOT NULL DEFAULT 0,  -- 1 = closed for good, excluded or not
    graded_at           TEXT,
    grade_attempts      INTEGER NOT NULL DEFAULT 0,
    next_grade_after    TEXT,
    grade_why           TEXT,
    excluded_reason     TEXT,
    UNIQUE (market_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_premarket_call_pending
    ON premarket_call(graded, final);

-- Why each closed Webull round trip made or lost money (TRADE-POSTMORTEM, PM-1).
-- Display only: nothing that trades reads it (a test scans the trading path for
-- the name). One row per (round trip, method version), written ONCE with a
-- definitive answer and never rewritten: INSERT ... ON CONFLICT DO NOTHING. A new
-- table is not a change to an existing one, so there is no migration and no
-- SCHEMA_VERSION bump (precedent: premarket_call).
CREATE TABLE IF NOT EXISTS trade_postmortem (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_key          TEXT NOT NULL,     -- "<entry_order_id>><exit_order_id>#<n>": deterministic, restart-proof
    method_version    TEXT NOT NULL,     -- "pm1": rows of two versions are never pooled
    entry_order_id    TEXT NOT NULL,
    exit_order_id     TEXT NOT NULL,
    occ_symbol        TEXT NOT NULL,
    quantity          INTEGER NOT NULL,
    venue             TEXT,              -- NULL when the halves disagree
    strategy          TEXT,              -- NULL when unattributed
    market_date       TEXT NOT NULL,     -- Eastern date of the close
    opened_at         TEXT NOT NULL,     -- UTC ISO with offset
    closed_at         TEXT NOT NULL,
    status            TEXT NOT NULL,     -- complete | partial | unavailable
    why               TEXT,              -- JSON list: every reason a leg is unknown
    book_source       TEXT,              -- "webull_chain"; tiers are never blended
    entry_snapshot_ts TEXT,
    entry_quoted_at   TEXT,
    entry_gap_s       REAL,
    exit_snapshot_ts  TEXT,
    exit_quoted_at    TEXT,
    exit_gap_s        REAL,
    gross             REAL,              -- the ledger's, copied for the identity test
    fees              REAL,
    net               REAL,
    move_usd          REAL,
    volatility_usd    REAL,
    decay_usd         REAL,
    spread_usd        REAL,
    venue_fill_usd    REAL,
    unexplained_usd   REAL,              -- includes the dollars of any NULL leg
    identity_error    REAL,
    spot_in           REAL,
    spot_out          REAL,
    iv_in             REAL,
    iv_out            REAL,
    delta_in          REAL,     -- entry-time raw Greek (RAW-GREEKS-DAILY-REVIEW); no exit column
    gamma_in          REAL,     -- entry-time raw Greek; was recorded in option_book, never read here
    theta_in          REAL,     -- entry-time raw Greek
    vega_in           REAL,     -- entry-time raw Greek
    mid_in            REAL,
    mid_out           REAL,
    elapsed_book_s    REAL,
    conditions_json   TEXT,              -- entry conditions; a new condition needs no migration
    computed_at       TEXT NOT NULL,
    UNIQUE (trip_key, method_version)
);
CREATE INDEX IF NOT EXISTS ix_trade_postmortem_day
    ON trade_postmortem(market_date, strategy);

-- ----------------------------------------------------------------------------
-- The capital ledger (CAPITAL-CORE, docs/audit/research/capital-ledger.md).
--
-- Money the operator adds, takes out, or moves from the reserve back into the
-- float, recorded by `python -m tbot.capital` and only outside a regular
-- session. APPEND-ONLY: a mistake is corrected by another row, never by an
-- edit, so the replay at boot and the live pickup read the same history.
--
--   deposit          cash +X, float +X
--   withdrawal       cash -X, float -X
--   reserve_release  reserve -X, float +X
--
-- None of the three touches a fill, a position or a profit-and-loss figure.
-- Amounts are exact integer cents (the command refuses a fraction of a cent
-- rather than rounding it). Created by `migrate` on every start, which is also
-- why SCHEMA_VERSION is not bumped: CREATE TABLE IF NOT EXISTS is the whole
-- migration and a fresh and an old ledger converge on the same table.
CREATE TABLE IF NOT EXISTS capital_event (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,  -- local surrogate (the mirror's key)
    event_key       TEXT NOT NULL UNIQUE,               -- natural key: <batch_key>:<index>
    batch_key       TEXT NOT NULL,                      -- one operator command groups its rows
    kind            TEXT NOT NULL CHECK (kind IN ('deposit', 'withdrawal', 'reserve_release')),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0 AND amount_cents <= 100000000),
    effective_date  TEXT NOT NULL,   -- ISO Eastern market date of the first session it counts from
    recorded_at     TEXT NOT NULL,   -- ISO-8601 WITH offset (UTC); a naive stamp is refused at replay
    note            TEXT,            -- free text, mirrored to Postgres: no names or account numbers
    source          TEXT NOT NULL,   -- 'cli' | 'test'; never a user name (outbound identity rule)
    config_capital_cents INTEGER     -- the `capital` setting when recorded; NULL on a hand-made row
);
CREATE INDEX IF NOT EXISTS idx_capital_event_recorded ON capital_event(recorded_at);

-- ------------------------------------------------------ host cadence (CADENCE-GUARD)
-- A stretch of a regular session in which the bot's loop began no cycle, closed by
-- the cycle that did (tbot.ops.cadence). The part of CLAUDE.md 5 that says periods
-- when the system was degraded are excluded reads these through
-- `tbot.storage.shadow.all_degraded_windows`, beside the desk-could-not-exit windows
-- it already reads from `rejection`. A gap cannot be found from `rejection`: no cycle
-- ran, so no row was written.
--
-- Keyed on the previous cycle's instant (UTC), so a retry, a restart or a re-read of
-- the same gap rewrites one row. APPEND-ONLY in meaning: nothing deletes a gap.
-- Created by `migrate` on every start; SCHEMA_VERSION is not bumped because
-- CREATE TABLE IF NOT EXISTS is the whole migration (the same as capital_event).
CREATE TABLE IF NOT EXISTS host_gap (
    start_utc     TEXT PRIMARY KEY,   -- ISO-8601 UTC: the last cycle before the gap
    end_utc       TEXT NOT NULL,      -- ISO-8601 UTC: the cycle that closed it
    wall_s        REAL NOT NULL,      -- end - start
    in_session_s  REAL NOT NULL,      -- the part of it inside a regular session (the exchange calendar)
    state         TEXT NOT NULL CHECK (state IN ('late', 'act', 'asleep')),
    after_restart INTEGER NOT NULL DEFAULT 0,  -- 1: the start was read from disk, the previous process's last cycle
    evidence      TEXT,               -- JSON: thresholds, power state, open positions at the time
    recorded_at   TEXT NOT NULL       -- ISO-8601 UTC
);
CREATE INDEX IF NOT EXISTS idx_host_gap_end ON host_gap(end_utc);

-- ----------------------------------------------------------------------------
-- The MACD/RSI strategy's per-bar record (MACD-RSI, docs/macd-rsi.md).
--
-- One row per evaluated CLOSED five-minute bar inside the 09:35 to 15:00 ET window, whatever
-- the rule concluded: signal, flat-ignored, no-signal, warming, stale, gap, no-bars. The
-- natural key is (day, bar_ts): the Eastern market date and the bar's OPEN stamp, so a
-- retried cycle or a restart writes the same row and never a second. A real evaluation is
-- never overwritten by a weaker status (a bar the feed did not serve cannot erase what an
-- earlier cycle read from it), and `outcome` only moves forward (a fill is terminal).
--
-- The grade columns are filled later, from the bars and the live book, and are NULL until
-- then: unknown is not zero. `fill_px` is the OPEN of the one-minute bar that starts when
-- the signal bar closes (a signal fires on a bar's close and fills on the next); `und_30m`
-- and `und_60m` are the opens 30 and 60 minutes later, `ret_*_bp` are signed in the
-- signal's direction (a put gains when the underlying falls). `grade_*` says why a horizon
-- has no number: 'done', 'NA' (the horizon is past the session's close) or 'UNKNOWN' (the
-- bars needed are not there). `entry_ask`/`bid_*` are the picked contract's recorded ask
-- at the proposal and its recorded bid at each horizon, from the live book, never modelled.
-- Local disk only, like shadow_prediction; not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS macd_rsi_bar (
    day             TEXT NOT NULL,             -- Eastern market date
    bar_ts          TEXT NOT NULL,             -- the five-minute bar's OPEN stamp, UTC ISO
    closes_at       TEXT NOT NULL,             -- when it closed, UTC ISO
    status          TEXT NOT NULL,             -- signal | flat-ignored | no-signal | warming | stale | gap | no-bars
    side            TEXT,                      -- call | put: a raw signal (also flat-ignored), else NULL
    reason          TEXT NOT NULL,             -- the rule's own words
    rsi             REAL,
    macd            REAL,
    signal          REAL,
    hist            REAL,
    hist_prev       REAL,
    adx             REAL,
    close           REAL,
    n_bars          INTEGER,
    holes           INTEGER,
    move_pct        REAL,                      -- the bar's own move, close/open - 1, in percent (record only)
    move_mult       REAL,                      -- that move / the median |move| of the 20 bars before it (record only)
    outcome         TEXT NOT NULL,             -- none | blocked:<why> | no-contract | proposed | refused-by-<rules> | filled
    outcome_detail  TEXT,
    occ_symbol      TEXT,                      -- the contract picked, when one was
    limit_price     REAL,
    quantity        INTEGER,
    entry_ask       REAL,                      -- the picked contract's recorded ask at the proposal
    cycle_at        TEXT,                      -- UTC ISO: the cycle clock of the last write
    fill_px         REAL,
    und_30m         REAL,
    und_60m         REAL,
    ret_30m_bp      REAL,
    ret_60m_bp      REAL,
    grade_30m       TEXT,                      -- NULL pending | done | NA | UNKNOWN
    grade_60m       TEXT,
    bid_30m         REAL,
    bid_60m         REAL,
    bid_30m_at      TEXT,
    bid_60m_at      TEXT,
    recorded_at     TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    -- S-C8 (v23, 21 Nov 2026): `outcome` is the LATEST cycle's word and the last cycle's
    -- outcome overwrote the first (4 cycles refused, one flickered from $3 to $6: one bar
    -- counted as blocked and as a trade). `best_outcome` is the furthest outcome this bar ever
    -- reached and is never lowered; `best_outcome_at` is the UTC ISO stamp of the write that first
    -- raised it to its present value: the WALL clock (`set_outcome` takes a cycle clock when a caller
    -- passes one, and no caller does today). NULL = a row written before v23, which does not know its
    -- furthest outcome.
    best_outcome    TEXT,
    best_outcome_at TEXT,
    PRIMARY KEY (day, bar_ts)
);
CREATE INDEX IF NOT EXISTS ix_macd_rsi_bar_ungraded ON macd_rsi_bar(side, grade_60m);

-- ----------------------------------------------------------------------------
-- OPERATOR-MANUAL-CLOSE (9 Nov 2026, paper account only, docs/CLAUDE.md section 4).
--
-- A one-step manual trigger -- `python -m tbot.ops.manual_close` -- asks this exact
-- held lot to be closed right now. Never the dashboard, which stays read-only
-- (CLAUDE.md section 7): this is a separate process the operator runs, the same
-- pattern `capital_event` already uses for `python -m tbot.capital`. The natural
-- key is `occ_symbol`, and the unique partial index below refuses a SECOND pending
-- request for the same contract (SQLite has no partial-unique-by-expression
-- shortcut here, so it is a plain unique index on `occ_symbol` for 'pending' rows
-- only, enforced by filtering: see `tbot.storage.manual_close.insert_request`,
-- which checks first and relies on this index as the structural backstop against
-- a race between two writers). A resolved request (`applied`/`cancelled`/`expired`)
-- leaves no row behind at this key, so the SAME contract can be asked again later --
-- a new lot of it is a new request, never blocked by an old one's history.
--
-- Read by `Application`, once a cycle, BEFORE the exit stage runs
-- (`Engine.manual_close_requested`). Local disk only, like `shadow_prediction` and
-- `macd_rsi_bar`; not on the Postgres mirror list -- a request this short-lived
-- gains nothing from a mirror and the mirror queue must never become a second path
-- that could resubmit one.
CREATE TABLE IF NOT EXISTS manual_close_request (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    occ_symbol     TEXT NOT NULL,
    requested_at   TEXT NOT NULL,        -- ISO-8601 WITH offset (UTC); a naive stamp is refused
    reason         TEXT,                 -- the operator's own free text, optional
    status         TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'cancelled', 'expired')),
    applied_at     TEXT,                 -- ISO-8601 UTC, set once resolved; NULL until then
    applied_price  REAL,                 -- the real fill/postmortem price, when a matching record
                                          -- was found; NULL (never invented) when it was not
    fill_id        TEXT,                 -- the order/fill this request resolved against, when known
    source         TEXT NOT NULL         -- 'cli' | 'test' | 'dashboard'; never a user name (outbound
                                          -- identity rule) -- LLM-CONSOLE Feature 7b, 14 Nov 2026
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_manual_close_pending_symbol
    ON manual_close_request(occ_symbol) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_manual_close_requested ON manual_close_request(requested_at);

-- ----------------------------------------------------------------------------
-- Post-exit price trace (OPERATOR-MANUAL-CLOSE part B, 9 Nov 2026, record-only).
--
-- Bookkeeping for EVERY closed position, not only a manual close: did the price
-- keep going the way the sale bet it would, or against it, in the minutes after?
-- Samples the SAME bid/ask/mark the live book already prints, at roughly the same
-- ~60s cadence, for a BOUNDED window after the position left the book -- never an
-- open-ended watch, and never a reason to re-quote or re-request anything the exit
-- stage would not already be asking for. The exact bound (two hours, or session end,
-- whichever is sooner) is a judgment call, stated plainly rather than measured; see
-- `tbot.app._record_post_exit_trace`'s own docstring.
--
-- Natural key is (occ_symbol, sampled_at): a retried cycle or a restart that reads
-- the same quote at the same stamp writes the same row, never a second. `minutes_
-- since_exit` is derived and stored rather than recomputed at read time, so a page
-- that reads this later needs no second join against the (possibly since-rotated)
-- close record to label its own x-axis.
CREATE TABLE IF NOT EXISTS post_exit_price_trace (
    occ_symbol         TEXT NOT NULL,
    sampled_at          TEXT NOT NULL,    -- ISO-8601 UTC
    closed_at           TEXT NOT NULL,    -- ISO-8601 UTC: when the position left the book
    minutes_since_exit  REAL NOT NULL,
    bid                 REAL,             -- NULL when the book had none this sample: never invented
    ask                 REAL,
    mark                REAL,
    exit_price          REAL,             -- the price the position was actually sold at (copied, not re-derived)
    exit_reason         TEXT,             -- the ExitReason that closed it, for display beside the trace
    PRIMARY KEY (occ_symbol, closed_at, sampled_at)
);
CREATE INDEX IF NOT EXISTS idx_post_exit_trace_closed ON post_exit_price_trace(occ_symbol, closed_at);

-- ----------------------------------------------------------------------------
-- BACKLOG.md 5c.2 / PRD-shock-detector.md section 3: pre-market volume versus
-- "normal" as a daily, record-only flag. The one precursor out of 316 tested
-- that survived an out-of-sample split (>=8x normal lifts shock-day
-- probability from 9.8% to 42.8%). It predicts THAT a large move happens,
-- never WHICH WAY, so it is never written into `signal_reading` (which grades
-- a direction against a future spot move) and never read by any order, size,
-- exit or risk decision -- see tbot.storage.premarket_volume_flag's module
-- docstring and tests/test_premarket_volume_flag.py.
--
-- Natural key (market_date, symbol): one row a day, idempotent on restart or
-- a retried cycle, like signal_reading and premarket_call. `premarket_volume`,
-- `baseline_volume`, `ratio` and `flagged` are NULL together with a `why`
-- when they could not be computed -- unknown is not zero -- never a number
-- invented to fill the day's row. Created by `migrate` on every start;
-- SCHEMA_VERSION is not bumped because CREATE TABLE IF NOT EXISTS is the
-- whole migration (the same as capital_event and host_gap).
CREATE TABLE IF NOT EXISTS premarket_volume_flag (
    market_date       TEXT NOT NULL,   -- Eastern market date (ISO), tbot.compute.timeto.market_date
    symbol            TEXT NOT NULL,
    premarket_volume  REAL,            -- shares traded pre-market; NULL: no live source wired
    baseline_volume   REAL,            -- trailing mean "normal" over baseline_window prior sessions
    baseline_window   INTEGER NOT NULL,
    ratio             REAL,            -- premarket_volume / baseline_volume; NULL unless both are known
    threshold         REAL NOT NULL,   -- ratio at/above which `flagged` is 1 (PRD section 3: 8.0)
    flagged           INTEGER,         -- 0/1; NULL unless `ratio` is known (never a silent 0)
    why               TEXT,            -- why premarket_volume/baseline_volume is NULL, else NULL
    source            TEXT,            -- the provider's own name, or NULL
    computed_at       TEXT NOT NULL,   -- UTC ISO-8601: the cycle clock that produced this row
    recorded_at       TEXT NOT NULL,   -- UTC ISO-8601: when the row was written to disk
    PRIMARY KEY (market_date, symbol)
);

-- A model-proposed Strategy Lab book (CLAUDE.md section 3, the shadow-only override:
-- see tbot.shadow_learning.learning.model_proposed_books). The model never writes a price, a size or a
-- fill -- only these declarative fields, the same ones a hand-authored BookSpec in
-- tbot.shadow_learning.research.lab carries. `gates` is always a name tbot.shadow_learning.research.lab_gates.PROFILES
-- knows, so NEVER_LOOSENED applies to every row here exactly as it does to the 24
-- hand-authored books; a row whose `gates`/`signal`/numeric fields fail validation is
-- stored with status='rejected' and a reason, never silently dropped or clamped into
-- range (CLAUDE.md section 3: "a parse failure is never a trade").
-- Idempotent on `book_id`: a resubmitted proposal for the same id replaces the row
-- rather than duplicating it, so a retried write or a revised proposal cannot pile up.
-- Local disk only; not on the Postgres mirror list -- a handful of rows, read by the
-- lab's own book list, never by anything in the live/paper order path.
CREATE TABLE IF NOT EXISTS model_proposed_book (
    book_id                  TEXT NOT NULL PRIMARY KEY,
    name                     TEXT NOT NULL,
    dte_min                  INTEGER NOT NULL,
    dte_max                  INTEGER NOT NULL,
    max_cost_per_contract    REAL NOT NULL,
    max_hold_hours           REAL NOT NULL,
    target_fraction          REAL NOT NULL,
    signal                   TEXT NOT NULL,
    gates                    TEXT NOT NULL,
    hypothesis               TEXT NOT NULL,
    status                   TEXT NOT NULL,   -- 'active' | 'rejected'
    rejection_reason         TEXT,            -- set iff status='rejected', else NULL
    proposed_at              TEXT NOT NULL,   -- UTC ISO-8601: when the model answered
    recorded_at              TEXT NOT NULL    -- UTC ISO-8601: when this row was written
);
CREATE INDEX IF NOT EXISTS ix_model_proposed_book_status
    ON model_proposed_book(status);

-- A per-strategy parameter-tuning proposal (CLAUDE.md section 3/5, TRADE-LEARNING-LOOP, 7 Nov
-- 2026: see tbot.learning.parameter_tuner). Never written by anything that can place an order,
-- and never read by anything that does either -- a proposal here is, at most, a NUDGE to one
-- already-approved knob (tbot.learning.parameter_tuner.TUNABLE_KEYS), computed from the
-- strategy's own resolved outcomes, isolated and reviewable, never auto-applied (CLAUDE.md
-- section 3: "a parse failure is never a trade", generalised to "a proposal is never a trade
-- either"). status='insufficient' is the honest, expected state until a real measured-target
-- method exists for a given key -- never silently absent, per CLAUDE.md section 2 (unknown is
-- not zero): a key with no computable signal says so by name, rather than reporting nothing.
-- Idempotent on (strategy, key): a resubmitted proposal for the same pair REPLACES the row
-- (ON CONFLICT ... DO UPDATE), the same reason model_proposed_book is, so a retried write or a
-- revised proposal lands rather than being silently swallowed (CLAUDE.md section 6).
-- Local disk only; not on the Postgres mirror list, for the same reason model_proposed_book
-- is not: a handful of rows, read only by this dashboard panel.
-- `source` (MODEL-SOURCED-NUDGE, 9 Nov 2026): 'measured' for a parameter_tuner.propose_nudge
-- statistical nudge, 'model' for a tbot.learning.model_proposed_nudges proposal -- the only way
-- a reader can tell the two apart, mirroring model_proposed_book's own `origin` field exactly.
-- NULL on a row written before this column existed (additive and defaultless, like every
-- migration here since v4); every reader of this column treats NULL as 'measured', since
-- parameter_tuner.propose_nudge was the only writer of this table before this column existed.
CREATE TABLE IF NOT EXISTS strategy_parameter_proposal (
    strategy                 TEXT NOT NULL,
    key                      TEXT NOT NULL,
    current_value            REAL,            -- NULL iff status='insufficient' and the
                                               -- caller had no current value on hand
    proposed_value           REAL,            -- NULL unless status='proposed'
    measured_target          REAL,            -- NULL unless status='proposed'
    independent_n            INTEGER NOT NULL,
    status                   TEXT NOT NULL,   -- 'proposed' | 'insufficient'
    reason                   TEXT,            -- set iff status='insufficient', else NULL
    proposed_at              TEXT NOT NULL,   -- UTC ISO-8601: when this was computed
    recorded_at              TEXT NOT NULL,   -- UTC ISO-8601: when this row was written
    source                   TEXT,            -- 'measured' | 'model'; NULL reads as 'measured'
    PRIMARY KEY (strategy, key)
);
CREATE INDEX IF NOT EXISTS ix_strategy_parameter_proposal_status
    ON strategy_parameter_proposal(status);

-- Append-only history of every value `strategy_parameter_proposal` ever held for a given
-- (strategy, key), never just the live one (RUN-NOW-TRIGGER, 15 Nov 2026,
-- docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md Part A). `strategy_parameter_proposal` is itself
-- PRIMARY KEY (strategy, key) -- each new tuner pass REPLACES that row, which is harmless at
-- once-a-day cadence but silently drops a still-unresolved recommendation the instant a
-- different one supersedes it before anyone acts on either. Same columns, no unique
-- constraint: `parameter_tuner.record_proposal` appends a new row here only when the computed
-- value/status actually differs from the most recent existing row for that pair, so an
-- unchanged resubmission is a no-op here even though it still upserts the live table above.
CREATE TABLE IF NOT EXISTS strategy_parameter_proposal_history (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy                 TEXT NOT NULL,
    key                      TEXT NOT NULL,
    current_value            REAL,
    proposed_value           REAL,
    measured_target          REAL,
    independent_n            INTEGER NOT NULL,
    status                   TEXT NOT NULL,
    reason                   TEXT,
    proposed_at              TEXT NOT NULL,
    recorded_at              TEXT NOT NULL,
    source                   TEXT
);
CREATE INDEX IF NOT EXISTS ix_strategy_parameter_proposal_history_strategy_key
    ON strategy_parameter_proposal_history(strategy, key, id);

-- One operator click asking the council/tuner pipeline to run on its next cycle instead of
-- waiting for the once-a-trading-day cadence (RUN-NOW-TRIGGER, 15 Nov 2026,
-- docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md Part B). Append-only, unlike manual_close_request:
-- no status column and no AlreadyPending-style refusal, because this one shared signal is
-- independently consumed by three separate gates (two in the main bot process, one in the
-- sidecar), each tracking its OWN "have I acted on this id yet" cursor in its own existing
-- nightly-state file. A second click before the first is consumed just produces a higher
-- id; every downstream pass is already idempotent on its own natural key.
CREATE TABLE IF NOT EXISTS run_now_request (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    requested_at  TEXT NOT NULL,   -- ISO-8601 WITH a UTC offset; a naive stamp is refused
    reason        TEXT,            -- optional free text; NULL from the dashboard
    source        TEXT NOT NULL,   -- 'cli' | 'test' | 'dashboard'; never a user name
    strategy      TEXT             -- NULL = all strategies (RUN-NOW-TRIGGER-PER-STRATEGY,
                                    -- 16 Nov 2026); named = scoped to just that one
);
CREATE INDEX IF NOT EXISTS ix_run_now_request_requested ON run_now_request(requested_at);

-- ----------------------------------------------------------------------------
-- Wave 2 of the 20-21 Nov 2026 night build (schema v23). Four new tables, all record only and
-- all LOCAL DISK ONLY: none is on the Postgres mirror list (`postgres.LEDGER_TABLES`). `apply_schema`
-- also creates them in the shared Postgres like every table in this file, and the nine v23 columns are
-- added there: they were HELD BACK until the operator said yes (21 Nov 2026, 19:00:26 ET), so
-- `postgres.HELD_BACK_FROM_SHARED_DATABASE` is empty now (the hold mechanism stays, tested).
-- Each is keyed on a natural key (a retry or a restart cannot duplicate a row) and is read by
-- the end-of-day review only: nothing on the trading path reads any of them.

-- F-19a. A desk what-if whose (cycle_at, occ_symbol) was already held by a drive row lost its
-- own row to `shadow_prediction`'s UNIQUE key (37% of the desk's what-if attempts). The desk is
-- not graded twice (that would count one trade twice) and the key is never widened: this table
-- only says "this desk signal also pointed at that contract in that cycle", so the review can
-- print an "also on a drive row" line. Never joined into a count of trades.
CREATE TABLE IF NOT EXISTS shadow_prediction_also (
    cycle_at        TEXT NOT NULL,             -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol      TEXT NOT NULL,
    signal          TEXT NOT NULL,             -- the displaced desk signal (<tag>_below_bar)
    market_date     TEXT NOT NULL,             -- Eastern trading date, as shadow_prediction.market_date
    confidence      REAL,                      -- its contract score, as the lost row would have held it
    held_by_signal  TEXT,                      -- the signal of the row that holds the key; NULL = unknown
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol, signal)
);
CREATE INDEX IF NOT EXISTS ix_shadow_prediction_also_day
    ON shadow_prediction_also(market_date);

-- S-C7. "Why was this signal silent": one row per (Eastern date, desk signal, reason code), the
-- count of cycles counted under that code, the latest detail sentence (it carries the figure that
-- said no) and the first and last cycle it happened. An upsert per cycle inside the recorder's
-- guard. The code `read` means the signal had a reading that cycle, so "silent X of Y cycles" is
-- the other codes over all codes of one signal. An unreadable chart has a code of its own
-- (`chart_unknown`): unknown is not "the rule said no".
CREATE TABLE IF NOT EXISTS signal_desk_silence (
    day          TEXT NOT NULL,             -- Eastern market date
    signal       TEXT NOT NULL,             -- conviction | momentum | mean_reversion | macd_cross | negative_gamma
    code         TEXT NOT NULL,             -- rsi_below_overbought | ... | chart_unknown | read
    n            INTEGER NOT NULL,          -- cycles counted under this code that day
    last_detail  TEXT,                      -- the last cycle's own text ("RSI max 56.6")
    first_at     TEXT NOT NULL,             -- cycle clock, UTC ISO
    last_at      TEXT NOT NULL,
    PRIMARY KEY (day, signal, code)
);

-- PD-2. A big fast move of the underlying (a 3-sigma 5-minute move, or 5% in 30 minutes), the
-- next 30 minutes, and what `long_term` did. Computed from the stored tape once a day after the
-- close; never a per-cycle step on the loop thread. `spot_plus_30m` and `spot_plus_30m_at` NULL =
-- not yet known (the row was written before the tape reached 30 minutes after the move);
-- `long_term_action` NULL = not read. A move inside a degraded window is recorded and labelled
-- (`quality`), never counted as a market event. Record only: nothing on the trading path reads it.
CREATE TABLE IF NOT EXISTS big_move_record (
    day               TEXT NOT NULL,        -- Eastern market date
    trigger           TEXT NOT NULL,        -- sigma5m | pct30m
    started_at        TEXT NOT NULL,        -- UTC ISO: start of the move's window
    triggered_at      TEXT NOT NULL,        -- UTC ISO: the instant the trigger was first crossed
    direction         TEXT NOT NULL,        -- up | down
    move_pct          REAL NOT NULL,        -- the window's move, percent
    sigma_mult        REAL,                 -- NULL for pct30m
    spot_at_trigger   REAL NOT NULL,
    spot_plus_30m     REAL,                 -- NULL = not yet known
    spot_plus_30m_at  TEXT,                 -- UTC ISO of the print used; NULL = not yet known
    quality           TEXT NOT NULL,        -- clean | degraded | unknown
    tape_source       TEXT,                 -- which stored tape the move was read from
    long_term_action  TEXT,                 -- NULL = not read
    recorded_at       TEXT NOT NULL,
    PRIMARY KEY (day, trigger, started_at)
);

-- PD-2 coverage (review R2 of W2-RECORDS, 21 Nov 2026). `big_move_record` holds the moves a once-a-day pass
-- FOUND; an empty day there reads the same whether the market was quiet or the pass never ran or its write
-- failed. One row per Eastern session date says which: `ran` (the pass read the tape and wrote what it
-- found; `moves` is how many), `no_tape` (the stored tape was missing or too short to judge: no move is
-- claimed either way), `write_failed` (the pass found moves and could not write them). `moves` and
-- `tape_rows` are NULL until the pass says them: unknown is not zero. `detail` is the pass's own words.
-- Local disk only, like `big_move_record`: not on the Postgres mirror list.
CREATE TABLE IF NOT EXISTS big_move_coverage (
    session_date  TEXT PRIMARY KEY NOT NULL,   -- Eastern market date
    ran_at        TEXT NOT NULL,               -- UTC ISO: when the pass ran
    status        TEXT NOT NULL CHECK (status IN ('ran', 'no_tape', 'write_failed')),
    moves         INTEGER,                     -- moves found; NULL = not known
    tape_rows     INTEGER,                     -- stored tape rows read; NULL = not known
    detail        TEXT
);

-- A parallel, zero-risk trial of a parameter-tuner proposal (CLAUDE.md section 3/5,
-- TRADE-LEARNING-LOOP Phase 4: see tbot.learning.parameter_candidates). A SIBLING of
-- shadow_prediction and strategy_parameter_proposal, never a column on either: this table
-- holds a second, counterfactual copy of a strategy's own decision -- run with ONE proposed
-- value substituted for the live one -- recorded completely apart from the strategy's real
-- fires and from shadow_prediction's own record of them, so a proposal can be graded on its
-- own evidence before anyone considers promoting it. tbot.learning.parameter_tuner never
-- applies a proposal; this table is how one gets TESTED first, still never applied.
-- Never written by anything that can place an order, and never read by anything that does
-- either. status='open' is a fired candidate still waiting on a real mark to resolve against;
-- status='resolved' carries resolution (WIN|LOSS) and pnl_dollars, priced off the real book's
-- own marks, never a modelled or invented price.
-- Idempotent on (strategy, key, proposed_value, cycle_at, contract): a retried cycle or a restart
-- replaces the row rather than duplicating it (ON CONFLICT ... DO UPDATE, guarded so a row
-- already resolved is never clobbered back to open by a later replay of the same cycle).
-- `contract` (schema v24, wave 3, 21 Nov 2026) is the row's occ_symbol, or '' when it has none
-- (macd_rsi tests a signal and never selects a contract). It is in the key so that two lots that fire
-- on one cycle, key and value are two rows and never one replacing the other. It is NOT NULL on
-- purpose: SQLite treats NULLs as distinct in a UNIQUE key, so a NULL contract would let a retry
-- duplicate a row. It is the LAST column so that a ledger migrated by `_migrate_v24` and one built
-- from this file have the same table. NO INDEX MAY NAME `contract` IN THIS FILE: `migrate` runs this
-- script first on an old ledger, where the column does not exist yet, and the boot would fail.
-- Local disk only, like shadow_prediction and strategy_parameter_proposal; not on the
-- Postgres mirror list (tbot.storage.postgres.LEDGER_TABLES).
CREATE TABLE IF NOT EXISTS strategy_parameter_candidate (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy        TEXT NOT NULL,
    key             TEXT NOT NULL,
    proposed_value  REAL NOT NULL,
    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock this fired on
    market_date     TEXT NOT NULL,             -- Eastern trading date
    occ_symbol      TEXT,                      -- NULL until a contract could be selected
    direction       TEXT,                      -- 'up' | 'down', NULL until known
    entry_price     REAL,                      -- per-share; NULL until a contract priced
    quantity        INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL,             -- 'open' | 'resolved'
    resolution      TEXT,                      -- 'WIN' | 'LOSS', set iff status='resolved'
    pnl_dollars     REAL,                      -- set iff status='resolved'
    resolved_at     TEXT,                      -- ISO, UTC; set iff status='resolved'
    recorded_at     TEXT NOT NULL,             -- UTC ISO-8601: when this row was written
    contract        TEXT NOT NULL DEFAULT '',  -- occ_symbol, or '' when the row has none (v24)
    UNIQUE (strategy, key, proposed_value, cycle_at, contract)
);
CREATE INDEX IF NOT EXISTS ix_strategy_parameter_candidate_open
    ON strategy_parameter_candidate(strategy, status);
CREATE INDEX IF NOT EXISTS ix_strategy_parameter_candidate_grading
    ON strategy_parameter_candidate(strategy, key, proposed_value, status);

-- The audit trail of the ONE mechanism in this codebase that may write a live settings row
-- with no human approval step first (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE, 9 Nov 2026,
-- see tbot.shadow_learning.learning.shadow_auto_promotion). A SIBLING of strategy_parameter_proposal and
-- strategy_parameter_candidate, never a column on either -- this table only grows when a
-- write actually happens; a day with nothing eligible writes NO row here, which is itself
-- the complete, honest answer to "what changed today", not a gap to fill with a negative
-- row. Never written by anything that can place an order, and never read by anything that
-- does either -- read-only, by GET /api/shadow_auto_promotions and the dashboard panel of
-- the same name.
-- `reasons` is the `eliminate` verdict's own reasons list, JSON-encoded; empty ('[]') on
-- every real row today, since only a Verdict.KEEP (no reasons) is ever applied. `note` is
-- the exact text written to the settings row's own `note` column, so the settings table and
-- this audit trail can always be read back as the same event.
-- Local disk only, like its two siblings; not on the Postgres mirror list
-- (tbot.storage.postgres.LEDGER_TABLES) -- this audit trail lives in SQLite even though the
-- settings row it describes was written to Postgres by a completely different path
-- (tbot.storage.config_sync.apply_tuned_row, the SAME path `config_sync --set` itself uses).
-- The UNIQUE index is a second, structural backstop for the idempotency
-- tbot.shadow_learning.learning.shadow_auto_promotion._already_applied already checks before writing: the
-- exact same (strategy, key, new_value) can never be recorded twice.
CREATE TABLE IF NOT EXISTS strategy_parameter_auto_promotion (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy        TEXT NOT NULL,
    key             TEXT NOT NULL,
    old_value       REAL NOT NULL,
    new_value       REAL NOT NULL,
    independent_n   INTEGER NOT NULL,
    reasons         TEXT NOT NULL,             -- JSON list; '[]' on every real row today
    note            TEXT NOT NULL,             -- the exact note written to the settings row
    applied_at      TEXT NOT NULL,             -- ISO, UTC: the engine's clock this fired on
    recorded_at     TEXT NOT NULL              -- UTC ISO-8601: when this row was written
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_strategy_parameter_auto_promotion_value
    ON strategy_parameter_auto_promotion(strategy, key, new_value);

-- The human-approved Apply/Reject record for long_term's own parameter-tuner proposals
-- (LLM-CONSOLE Feature 7, 14 Nov 2026, tbot.learning.long_term_proposal_resolution). Mirrors
-- strategy_parameter_auto_promotion's own shape exactly, append-only and unique on the exact
-- value resolved (never on (strategy, key) alone), so a NEW proposal for the same key -- a
-- different proposed_value -- gets its own fresh resolution, never blocked by an old one's
-- history. strategy is always 'long_term' today, by construction (the endpoint has no other
-- caller), kept as a real column rather than hard-coded so a reader never has to assume it.
CREATE TABLE IF NOT EXISTS long_term_proposal_resolution (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy        TEXT NOT NULL,
    key             TEXT NOT NULL,
    proposed_value  REAL NOT NULL,
    outcome         TEXT NOT NULL,             -- 'applied' | 'dismissed'
    resolved_at     TEXT NOT NULL,             -- UTC ISO-8601: the operator's own click
    recorded_at     TEXT NOT NULL              -- UTC ISO-8601: when this row was written
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_long_term_proposal_resolution_value
    ON long_term_proposal_resolution(strategy, key, proposed_value);

-- Shadow evidence of the real give-back rung on long_term's real lots (LONG-TERM-GIVEBACK-
-- SHADOW, 10 Nov 2026, see tbot.paper_trading.learning.long_term_giveback_shadow). long_term's own exit
-- function has no profit-protection rung at all; tbot.risk.exit_arms.giveback_step is
-- already computed every cycle for long_term's lots too (Engine._giveback_reading has no
-- strategy check) but the reading was discarded because long_term_exits.decide never reads
-- it. This table is the missing record of that already-computed reading -- never fed back
-- into the real decision, never applied, read-only evidence collection below the 30-trade
-- floor. One row per lot (occ_symbol, opened_at), upserted every cycle for last_bid/peak_bid/
-- armed; fired_at/fired_bid/counterfactual_pnl_dollars latch on the FIRST cycle the rung
-- would have fired and are never overwritten after.
-- counterfactual_pnl_dollars is the raw bid-to-bid gain, never net of the real round-trip
-- friction ($15-46/contract measured elsewhere) -- stated plainly so it is never mistaken
-- for a net result.
-- Local disk only, like its siblings above; not on the Postgres mirror list
-- (tbot.storage.postgres.LEDGER_TABLES).
CREATE TABLE IF NOT EXISTS long_term_giveback_shadow (
    occ_symbol                   TEXT NOT NULL,
    opened_at                    TEXT NOT NULL,   -- ISO, UTC: the lot's own fill time
    venue                        TEXT NOT NULL,
    price_paid                   REAL NOT NULL,
    quantity                     REAL NOT NULL,
    first_seen_at                TEXT NOT NULL,   -- UTC ISO-8601: first cycle this lot was seen
    last_seen_at                 TEXT NOT NULL,   -- UTC ISO-8601: most recent cycle seen
    last_bid                     REAL,            -- this cycle's fresh printed bid, or NULL
    peak_bid                     REAL,            -- the highest readable bid since the fill
    armed                        INTEGER NOT NULL DEFAULT 0,  -- 0/1: has the give-back gate latched
    fired_at                     TEXT,            -- UTC ISO-8601: first cycle the rung would
                                                   -- have sold, or NULL if never
    fired_bid                    REAL,            -- the bid that cycle, or NULL
    counterfactual_pnl_dollars   REAL,            -- raw bid-to-bid gain at fired_bid, or NULL
    PRIMARY KEY (occ_symbol, opened_at)
);

-- Shadow evidence of the chart-reading trend exit on long_term's real lots, LOSS SIDE
-- INCLUDED (LONG-TERM-TREND-SHADOW, 11 Nov 2026, see tbot.paper_trading.learning.long_term_trend_shadow).
-- donchian_trend_verdict (tbot.risk.exits, "TR-DON(N)") already reads the underlying's own
-- closed 1-minute bars every cycle for long_term's lots too (Engine._trend_verdict has no
-- strategy check) but the verdict is discarded, because long_term_exits.decide has no trend
-- logic on either side (architecturally isolated from the shared should_exit ladder by
-- design). The shared ladder's own TREND rung already uses this exact function, but fires
-- only in profit (should_exit's own net-of-fees gate) -- deliberately, after a measured
-- loss-side record of 0 wins in 6 stops on a DIFFERENT, ~1-hour-hold strategy
-- (DESIGN-exits-v2.md F10). This table collects long_term-specific evidence, on BOTH sides,
-- never applied: never fed back into long_term's own exit decision, read-only evidence
-- collection below the 30-trade floor. One row per lot (occ_symbol, opened_at), upserted
-- every cycle for last_fired/last_bar_ts/last_reason (the verdict's own current reading, never
-- stale -- donchian_trend_verdict is recomputed fresh from history every call, there is no
-- "unreadable, keep the old value" case the way a bid can go stale); fired_at/fired_bar_ts/
-- fired_mark/fired_in_profit/counterfactual_pnl_dollars latch on the FIRST cycle the verdict
-- fired AND a sellable mark was available to price it, and are never overwritten after.
-- counterfactual_pnl_dollars is the raw mark-to-mark gain, never net of the real round-trip
-- friction ($15-46/contract measured elsewhere) -- stated plainly so it is never mistaken for
-- a net result.
-- Local disk only, like its siblings above; not on the Postgres mirror list
-- (tbot.storage.postgres.LEDGER_TABLES).
CREATE TABLE IF NOT EXISTS long_term_trend_shadow (
    occ_symbol                   TEXT NOT NULL,
    opened_at                    TEXT NOT NULL,   -- ISO, UTC: the lot's own fill time
    venue                        TEXT NOT NULL,
    price_paid                   REAL NOT NULL,
    quantity                     REAL NOT NULL,
    first_seen_at                TEXT NOT NULL,   -- UTC ISO-8601: first cycle this lot was seen
    last_seen_at                 TEXT NOT NULL,   -- UTC ISO-8601: most recent cycle seen
    last_fired                   INTEGER NOT NULL DEFAULT 0,  -- 0/1: this cycle's own verdict
    last_bar_ts                  TEXT,            -- UTC ISO-8601: the verdict's own newest bar
    last_reason                  TEXT,            -- the verdict's own plain-text reason
    fired_at                     TEXT,            -- UTC ISO-8601: first cycle fired with a
                                                   -- sellable mark, or NULL if never
    fired_bar_ts                 TEXT,            -- the verdict's bar_ts that cycle, or NULL
    fired_mark                   REAL,            -- the sellable mark that cycle, or NULL
    fired_in_profit               INTEGER,         -- 0/1: was the lot above cost at that mark
    counterfactual_pnl_dollars   REAL,            -- raw mark-to-mark gain at fired_mark, or NULL
    PRIMARY KEY (occ_symbol, opened_at)
);

-- ---------------------------------------------------- long_term's own learning tables
-- SEGREGATION Group E (11 Nov 2026, docs/SEGREGATION-PLAN-2026-11-11.md, "Database table
-- segregation"). The operator's own ask: paper trading and shadow learning in separate tables,
-- no overlap, each side only ever touching its own. Until this build `long_term` -- the one
-- strategy placing real (paper) orders -- was a row TYPE inside the shared shadow tables, told
-- apart from the shadow strategies only by the `signal` text column. Measured on the live
-- ledger 11 Nov 2026: 664 `long_term` rows in shadow_prediction, 39 in
-- shadow_decision_features, 214 in shadow_sizing_overlay.
--
-- The three tables below are long_term's own copies of those three. ONE function routes every
-- write (`tbot.storage.shadow.prediction_table_for`), and `move_long_term_rows` (schema v15,
-- `tbot.storage.db._migrate_v15`) moved every existing row across, ids kept, idempotently.
-- After it, the shared tables hold no `long_term` row and these hold nothing else
-- (tests/test_long_term_prediction_and_shadow_prediction_never_share_a_row.py).
--
-- The real-order ledger (fill, order_events, trade_postmortem, position, account_snapshot) is
-- deliberately NOT split: the shared risk engine must see every real fill of every strategy.
-- long_term's window onto it is two read-only VIEWS, long_term_fills and long_term_trades,
-- created by `tbot.storage.db._long_term_ledger_views` rather than here, because this file is
-- also sent to the Postgres mirror and Postgres takes no `CREATE VIEW IF NOT EXISTS` (the same
-- reason the capital ledger's triggers live in db.py).
--
-- Local disk only, like the shadow tables they mirror; not on the Postgres mirror list.

-- long_term's forward predictions: IDENTICAL columns, keys and resolution rules to
-- shadow_prediction above (the same resolver, `tbot.learning.shadow.resolve_due`, grades both;
-- each row is resolved in the table it was read from, because `id` numbers each table on its
-- own and the same number can exist in both).
CREATE TABLE IF NOT EXISTS long_term_prediction (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock
    market_date     TEXT NOT NULL,             -- Eastern trading date
    rank            INTEGER NOT NULL,          -- position in this cycle's ranked list
    occ_symbol      TEXT NOT NULL,
    root            TEXT,
    right           TEXT NOT NULL,
    strike          REAL NOT NULL,
    expiry          TEXT NOT NULL,
    dte             INTEGER,
    entry_price     REAL,                      -- marketable: crosses the spread
    bid             REAL,
    ask             REAL,
    mid             REAL,
    delta           REAL,
    gamma           REAL,
    theta           REAL,
    vega            REAL,
    iv              REAL,
    spot            REAL,
    spot_source     TEXT,
    signal          TEXT,                      -- always 'long_term'
    confidence      REAL,
    hold_hours      REAL,                      -- the exit ladder's max_hold_hours
    risk_allowed    INTEGER NOT NULL,           -- 1 if the risk rules allowed it
    refusing_rule   TEXT,                       -- reason codes, when refused
    quantity        INTEGER NOT NULL DEFAULT 1,
    resolve_after   TEXT NOT NULL,              -- cycle_at + hold_hours
    resolved        INTEGER NOT NULL DEFAULT 0,
    resolution      TEXT,                       -- WIN | LOSS | UNKNOWN
    exit_at         TEXT,
    exit_price      REAL,
    exit_source     TEXT,                       -- option_book snapshot key used
    pnl_dollars     REAL,
    pnl_pct         REAL,
    recorded_at     TEXT NOT NULL,
    UNIQUE (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_long_term_pending
    ON long_term_prediction(resolved, resolve_after);
CREATE INDEX IF NOT EXISTS ix_long_term_market_date
    ON long_term_prediction(market_date);

-- long_term's raw decision-time reading (the capture designed in
-- docs/audit/research/long-term-decision-features-2026-11-11.md): the values
-- `app._long_term_intents` already computed, surfaced as `meta["long_term"]` and flattened by
-- `tbot.learning.shadow.decision_features` into its `lt_*` keys. Columns are named plainly --
-- this table is long_term's alone, so a prefix would only repeat its name. A SIBLING of
-- long_term_prediction exactly as shadow_decision_features is of shadow_prediction: written by
-- the same call, in the same lock, only when the prediction itself was written, under the same
-- UTC `cycle_at`. Unknown is not zero: a column is NULL when the value was never computed or is
-- not a finite number, never a placeholder. WRITE-ONLY INFRASTRUCTURE, like its shadow sibling:
-- nothing reads it into any decision.
CREATE TABLE IF NOT EXISTS long_term_decision_features (
    cycle_at        TEXT NOT NULL,             -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol      TEXT NOT NULL,
    signal          TEXT NOT NULL,             -- always 'long_term'
    market_date     TEXT NOT NULL,             -- Eastern trading date
    direction       TEXT,                      -- 'up' | 'down', the direction long_term bought on
    dte             INTEGER,                   -- the picked contract's days to expiry
    target_dte      INTEGER,                   -- long_term_target_dte in force
    delta           REAL,                      -- the picked contract's delta
    cost            REAL,                      -- dollars for one contract at the printed ask
    spread_fraction REAL,                      -- (ask - bid) / mid of the picked contract
    fires_today     INTEGER,                   -- long_term fires already today (R20's count)
    fires_cap       INTEGER,                   -- long_term_max_fires_per_day in force
    volume          REAL,                      -- the candidate quote's own OptionQuote.volume
    open_interest   REAL,
    why             TEXT,                      -- LongTermDirection.why: the reasoning sentence
    quote_age_s     REAL,                      -- the picked quote's own OrderIntent.quote_age_s
    underlying_age_s REAL,                     -- the same OrderIntent's underlying_age_s
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol)
);
CREATE INDEX IF NOT EXISTS ix_long_term_features_date
    ON long_term_decision_features(market_date);

-- long_term's hypothetical volatility-aware size: IDENTICAL columns to shadow_sizing_overlay
-- (VOL-SIZING-OVERLAY). MEASUREMENT ONLY, changes no order, written by the same call as the
-- prediction it annotates. Not named in the segregation plan, which did not know `long_term`
-- rows were in the shared overlay table: split for the same reason, on the same evidence.
CREATE TABLE IF NOT EXISTS long_term_sizing_overlay (
    cycle_at            TEXT NOT NULL,          -- the prediction's cycle_at, UTC ISO, verbatim
    occ_symbol          TEXT NOT NULL,
    signal              TEXT NOT NULL,          -- always 'long_term'
    market_date         TEXT NOT NULL,          -- Eastern trading date
    iv_used             REAL,                   -- the contract's own OptionQuote.iv at this cycle
    vol_aware_quantity  REAL,                    -- the hypothetical size; NULL when iv_used is NULL
    basis               TEXT NOT NULL,          -- which formula produced vol_aware_quantity
    recorded_at         TEXT NOT NULL,
    PRIMARY KEY (cycle_at, occ_symbol)
);

-- signal_desk's own per-signal, per-cycle decision-time reading (SIGNAL-DESK-MAXIMAL-CAPTURE,
-- 13 Nov 2026, docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md Tier 1 item 6; storage
-- architecture per docs/LAYER-CLEANUP-PLAN-2026-11-12.md's "Agent 3" section: a narrow table of
-- signal_desk's own, following long_term_decision_features's own shape, never a FOURTH prefix
-- group bolted onto the shared shadow_decision_features table). Keyed on (cycle_at, signal_name)
-- rather than (cycle_at, occ_symbol): unlike opening_drive/macd_rsi/long_term, most signal_desk
-- readings never reach a contract at all (`propose_signal_desk` records every directional
-- reading, cleared or not, and only a cleared, priced one ever has an occ_symbol), so occ_symbol
-- is not this table's natural key. WRITE-ONLY INFRASTRUCTURE, like its siblings: nothing reads
-- it into any decision. Unknown is not zero: a column is NULL when the value was never computed
-- or is not a finite number, never a placeholder.
CREATE TABLE IF NOT EXISTS signal_desk_decision_features (
    cycle_at            TEXT NOT NULL,          -- the reading's cycle_at, UTC ISO, verbatim
    market_date         TEXT NOT NULL,          -- Eastern trading date
    signal_name         TEXT NOT NULL,          -- the lab_signals tag, e.g. 'momentum', 'momentum_inverted'
    direction           TEXT,                   -- 'up' | 'down', ConfidenceReading.direction
    confidence          REAL,                   -- ConfidenceReading.confidence, the raw uncapped claim
    why                 TEXT,                   -- reasons joined, or ConfidenceReading.meaning when reasons is empty
    reasons             TEXT,                   -- ConfidenceReading.reasons, JSON array of strings; NULL when empty
    blockers            TEXT,                   -- ConfidenceReading.blockers, JSON array of strings; NULL when empty
    carried_by          TEXT,                   -- ConfidenceReading.carried_by: 'news' | 'structure' | 'chart' | 'clock'
    chart_rsi           REAL,                   -- view.chart.rsi at the decision instant
    chart_macd_line     REAL,                   -- view.chart.macd_line
    chart_macd_signal   REAL,                   -- view.chart.macd_signal
    chart_macd_histogram REAL,                  -- view.chart.macd_histogram
    chart_momentum      TEXT,                   -- view.chart.momentum.value: 'rising'|'falling'|'flat'|'unknown'
    chart_extension     TEXT,                   -- view.chart.extension.value: 'oversold'|'overbought'|'neutral'|'unknown'
    chart_just_crossed  TEXT,                   -- view.chart.just_crossed: 'up'|'down'|NULL
    chart_bars_used     INTEGER,                -- view.chart.bars_used
    gamma_regime        TEXT,                   -- view.gamma.regime.value: 'positive'|'negative'|'unknown'
    gamma_flip          REAL,                   -- view.gamma.flip
    net_gex             REAL,                   -- view.gamma.net_gex
    quote_age_s         REAL,                   -- the fired OrderIntent's own quote_age_s; NULL when no intent fired
    underlying_age_s    REAL,                   -- the fired OrderIntent's own underlying_age_s; NULL when no intent fired
    recorded_at         TEXT NOT NULL,
    PRIMARY KEY (cycle_at, signal_name)
);
CREATE INDEX IF NOT EXISTS ix_signal_desk_features_date
    ON signal_desk_decision_features(market_date);

-- ----------------------------------------------------------------------------
-- Wave 3 of the 20-21 Nov 2026 night build (schema v24): this table, and `contract` in the unique key
-- of strategy_parameter_candidate above (a rebuild: `db._migrate_v24`). Local disk only: it is not on the
-- Postgres mirror list (`postgres.LEDGER_TABLES`). `apply_schema` would also create it in the shared
-- Postgres like every table in this file, so it, and the one new column, are HELD BACK from the shared
-- database until the operator says yes (`postgres.HELD_BACK_FROM_SHARED_DATABASE`, built from
-- `db.V24_NEW_TABLES` and `db.V24_NEW_COLUMNS`). His yes of 21 Nov 2026, 19:00:26 ET, named wave 2's list only.

-- Row 17, the gate-first picker's record (record only: nothing on the trading path reads it). On a check
-- where the live long_term pick was refused by the rules, one row says which contract, in rank order,
-- would have passed every rule, and why the others did not. `cycle_at` is the exact text
-- `long_term_prediction.cycle_at` uses (UTC ISO of the cycle's clock), so the two tables join.
-- One row per (cycle, live pick): a retry cannot duplicate it. Unknown is NULL, never 0.
CREATE TABLE IF NOT EXISTS long_term_gate_first (
    cycle_at                    TEXT NOT NULL,      -- UTC ISO, the same text as long_term_prediction.cycle_at
    market_date                 TEXT NOT NULL,      -- Eastern trading date
    direction                   TEXT,               -- 'up' | 'down'
    live_occ                    TEXT NOT NULL,      -- the live pick
    live_allowed                INTEGER NOT NULL,   -- 1 when every rule passed the live pick, else 0
    live_refusing               TEXT,               -- the live pick's refusing rule codes, joined by a semicolon
    n_ranked                    INTEGER,            -- ranked survivors seen; a lower bound when walk_end is 'cap'
    n_examined                  INTEGER,            -- alternatives evaluated; the live pick is not counted
    first_allowed_occ           TEXT,               -- NULL = none passed in what was examined
    first_allowed_rank          INTEGER,            -- 1 = the live pick
    first_allowed_ask           REAL,
    first_allowed_quote_age_s   REAL,               -- NULL when unknown, never 0
    walk_end                    TEXT NOT NULL,      -- skipped | found | exhausted | cap | deadline
    first_allowed_book_tier     TEXT,               -- 'hot' | 'warm' | NULL
    first_allowed_carried       INTEGER,            -- NULL = unknown, never 0 (OptionQuote.carried)
    examined_blockers           TEXT,               -- JSON {rule: count} over the examined alternatives
    recorded_at                 TEXT NOT NULL,      -- UTC ISO-8601, aware
    PRIMARY KEY (cycle_at, live_occ)
);
