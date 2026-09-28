"""The recorded stores' real shapes, copied from the live stores on 2026-09-28.

The synthetic-loader tests build their fixtures from THESE, not from a shape the loader
author imagined: the whole reason CR-6 exists is that the harness was only ever fed a
shape someone made up (Checkpoint 1b F3). The DDL is `sqlite_master.sql` from a mode=ro
copy of the live ledger; the book columns are the parquet schema of a real
`book-*.parquet` file.
"""

from __future__ import annotations

LEDGER_DDL = (
    "CREATE TABLE option_contract (\n    contract_id  INTEGER PRIMARY KEY AUTOINCREMENT,\n    occ_symbol   TEXT NOT NULL UNIQUE,\n    underlying   TEXT NOT NULL,\n    expiry       TEXT NOT NULL,\n    strike       REAL NOT NULL,\n    right        TEXT NOT NULL CHECK (right IN ('C','P')),\n    multiplier   INTEGER NOT NULL DEFAULT 100,\n    root_symbol  TEXT NOT NULL,               -- non-standard roots are refused downstream\n    first_seen   TEXT NOT NULL,\n    last_seen    TEXT NOT NULL\n)",
    'CREATE TABLE decision (\n    decision_id  TEXT PRIMARY KEY,\n    as_of        TEXT NOT NULL,\n    strategy_version_id INTEGER,\n    action       TEXT NOT NULL,               -- BUY | SELL | HOLD | REVIEW\n    contract_id  INTEGER,\n    qty          INTEGER,\n    limit_price  REAL,\n    confidence   REAL,\n    capability_level TEXT NOT NULL,           -- L0..L4 at decision time\n    rationale    TEXT,\n    recorded_at  TEXT NOT NULL,\n    FOREIGN KEY (strategy_version_id) REFERENCES strategy_version(strategy_version_id),\n    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)\n)',
    'CREATE TABLE fill (\n    fill_id         INTEGER PRIMARY KEY AUTOINCREMENT,\n    order_id        TEXT NOT NULL,\n    contract_id     INTEGER NOT NULL,\n    qty             INTEGER NOT NULL,\n    price           REAL NOT NULL,\n    fees            REAL NOT NULL,\n    spread_at_fill  REAL,\n    repriced_estimate REAL,                   -- for divergence measurement (PRD 6.6)\n    filled_at       TEXT NOT NULL,\n    idempotency_key TEXT NOT NULL UNIQUE, venue TEXT, spread_estimated INTEGER, limit_price REAL, limit_residual REAL, touch_price REAL, touch_residual REAL, touch_asof TEXT, touch_source TEXT, touch_gap_s REAL, touch_lookup_at TEXT, touch_rule TEXT,\n    FOREIGN KEY (contract_id) REFERENCES option_contract(contract_id)\n)',
    'CREATE TABLE rejection (\n    rejection_id INTEGER PRIMARY KEY AUTOINCREMENT,\n    as_of        TEXT NOT NULL,\n    rule_code    TEXT NOT NULL,               -- R1..R14, EC-nn\n    detail       TEXT,\n    contract_id  INTEGER,\n    recorded_at  TEXT NOT NULL\n)',
    "CREATE TABLE order_events (\n    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,\n    order_id        TEXT NOT NULL,\n    seq             INTEGER NOT NULL,\n    event_type      TEXT NOT NULL CHECK (event_type IN\n        ('created','submitted','submission_unknown','accepted','partially_filled',\n         'filled','cancel_requested','cancelled','rejected','expired','replaced')),\n    payload_json    TEXT,\n    occurred_at     TEXT NOT NULL,\n    recorded_at     TEXT NOT NULL,\n    idempotency_key TEXT NOT NULL UNIQUE, venue TEXT,\n    UNIQUE (order_id, seq)\n)",
    "CREATE TABLE signal_reading (\n    id              INTEGER PRIMARY KEY AUTOINCREMENT,\n    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock\n    market_date     TEXT NOT NULL,             -- Eastern trading date\n    tag             TEXT NOT NULL,             -- signal name, or name_inverted\n    direction       TEXT NOT NULL,             -- up | down\n    confidence      REAL,\n    acted_on        INTEGER NOT NULL DEFAULT 0, -- 1 if it cleared the acting bar\n    spot_at         REAL,                      -- underlying when the claim was made\n    spot_source     TEXT,\n    horizon_min     REAL NOT NULL,\n    resolve_after   TEXT NOT NULL,             -- cycle_at + horizon_min\n    resolved        INTEGER NOT NULL DEFAULT 0,\n    spot_at_resolve REAL,\n    realised_move   REAL,                      -- signed fraction of spot_at\n    correct         INTEGER,                   -- 1 | 0, NULL while unresolved\n    resolve_source  TEXT,\n    recorded_at     TEXT NOT NULL, underlying_realtime INTEGER, spot_age_s REAL, capability_level TEXT, resolved_at TEXT,\n    UNIQUE (cycle_at, tag, horizon_min)\n)",
    "CREATE TABLE shadow_prediction (\n    id              INTEGER PRIMARY KEY AUTOINCREMENT,\n    cycle_at        TEXT NOT NULL,             -- ISO, tz-aware, the engine's clock\n    market_date     TEXT NOT NULL,             -- Eastern trading date\n    rank            INTEGER NOT NULL,          -- position in this cycle's ranked list\n    occ_symbol      TEXT NOT NULL,\n    root            TEXT,\n    right           TEXT NOT NULL,\n    strike          REAL NOT NULL,\n    expiry          TEXT NOT NULL,\n    dte             INTEGER,\n    entry_price     REAL,                      -- marketable: crosses the spread\n    bid             REAL,\n    ask             REAL,\n    mid             REAL,\n    delta           REAL,\n    gamma           REAL,\n    theta           REAL,\n    vega            REAL,\n    iv              REAL,\n    spot            REAL,\n    spot_source     TEXT,\n    signal          TEXT,                      -- the proposing strategy\n    confidence      REAL,\n    hold_hours      REAL,                      -- the exit ladder's max_hold_hours\n    risk_allowed    INTEGER NOT NULL,           -- 1 if the risk rules allowed it\n    refusing_rule   TEXT,                       -- reason codes, when refused\n    quantity        INTEGER NOT NULL DEFAULT 1,\n    resolve_after   TEXT NOT NULL,              -- cycle_at + hold_hours\n    resolved        INTEGER NOT NULL DEFAULT 0,\n    resolution      TEXT,                       -- WIN | LOSS | UNKNOWN\n    exit_at         TEXT,\n    exit_price      REAL,\n    exit_source     TEXT,                       -- option_book snapshot key used\n    pnl_dollars     REAL,\n    pnl_pct         REAL,\n    recorded_at     TEXT NOT NULL,\n    UNIQUE (cycle_at, occ_symbol)\n)",
    'CREATE TABLE source_health_event (\n    source        TEXT NOT NULL,\n    at            TEXT NOT NULL,              -- ISO8601 UTC, when observed\n    status        TEXT NOT NULL,              -- healthy | degraded | dead\n    previous      TEXT,                       -- NULL on the first observation\n    last_success  TEXT,\n    last_failure  TEXT,\n    error_count   INTEGER NOT NULL DEFAULT 0, -- since the process started asking\n    staleness_s   INTEGER,                    -- NULL when no content was ever seen\n    detail        TEXT,\n    PRIMARY KEY (source, at)\n)',
    'CREATE TABLE news_item (\n    news_id        TEXT PRIMARY KEY,          -- source:native_id, deterministic\n    source         TEXT NOT NULL,\n    origin_domain  TEXT,                      -- origination, distinct from delivery (EC-93)\n    url            TEXT,\n    title          TEXT NOT NULL,\n    published_ts   TEXT,\n    ts_kind        TEXT NOT NULL,             -- published | accepted | seen | captured\n    ts_precision   TEXT NOT NULL,             -- second | minute | 15min_batch | day\n    title_hash     TEXT NOT NULL,\n    recorded_at    TEXT NOT NULL\n)',
)

#: (column, arrow type as printed by pyarrow) in the on-disk order.
BOOK_COLUMNS = (
    ('snapshot_key', 'string'),
    ('occ_symbol', 'string'),
    ('root', 'string'),
    ('right', 'string'),
    ('strike', 'double'),
    ('expiry', 'date32[day]'),
    ('dte', 'int16'),
    ('bid', 'double'),
    ('ask', 'double'),
    ('bid_size', 'double'),
    ('ask_size', 'double'),
    ('mid', 'double'),
    ('last', 'double'),
    ('last_trade_at', 'timestamp[us, tz=UTC]'),
    ('volume', 'double'),
    ('volume_known', 'bool'),
    ('open_interest', 'double'),
    ('open_interest_known', 'bool'),
    ('iv', 'double'),
    ('iv_known', 'bool'),
    ('delta', 'double'),
    ('gamma', 'double'),
    ('theta', 'double'),
    ('vega', 'double'),
    ('vega_known', 'bool'),
    ('snapshot_ts', 'timestamp[us, tz=UTC]'),
    ('ingest_ts', 'timestamp[us, tz=UTC]'),
    ('market_date', 'date32[day]'),
    ('source', 'string'),
    ('spot', 'double'),
    ('underlying_last', 'double'),
    ('underlying_realtime', 'bool'),
    ('data_age_s', 'double'),
    ('age_is_measured', 'bool'),
    ('assumed_delay_s', 'double'),
    ('publisher_stamped', 'bool'),
    ('greeks_source', 'string'),
    ('greeks_solved_at', 'timestamp[us, tz=UTC]'),
    ('solved_rate', 'double'),
    ('solved_rate_source', 'string'),
    ('quoted_at', 'timestamp[us, tz=UTC]'),
    ('quote_age_s', 'double'),
    ('field_sources', 'string'),
    ('recorded_at', 'timestamp[us, tz=UTC]'),
)
