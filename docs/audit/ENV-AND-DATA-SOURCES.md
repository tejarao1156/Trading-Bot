# Environment variables and market-price data sources — read-only audit

Repo `Trading-Bot.git`, branch `base_tsla`, `.venv/bin/python`. Produced by grepping
`os.environ` / `os.getenv` across `src/tbot` and `scripts`, reading
`~/Library/LaunchAgents/ai.wybe.tbot.plist` (key names only), reading `.env`
structurally (key names, lengths, presence of `#`, never values), and two
read-only `GET`s against the live bot on port 8787. **No code, config or `.env`
was changed. No secret value appears below.**

Live facts used throughout:
- **`~/Library/LaunchAgents/ai.wybe.tbot.plist` → `EnvironmentVariables` is an
  empty `Dict {}`.** The plist sets zero named environment variables. Every
  `TBOT_*` / `WEBULL_*` / vendor key the bot sees comes from `.env` via
  `tbot.storage.postgres.load_dotenv()`, called inside `app.build()` — never
  from launchd.
- `.env` has 43 lines, 15 unique keys, one of which
  (`WEBULL_DATA_ENDPOINT`) carries an inline `#` comment that `load_dotenv`
  deliberately does not strip (confirmed live, read-only, below).
- `GET /api/health` and `GET /api/blockers` were read once each; figures below
  are that single snapshot (2026-09-24, market closed).

---

## 1. Environment variables

### 1a. Read directly via `os.environ` (credentials, arm switches, host-action switches)

| Variable | Reader (file:line) | Controls | Default when absent | `.env`/plist | Verdict |
|---|---|---|---|---|---|
| `WEBULL_APP_KEY` | `broker/webull.py:706` (`webull_credentials`); also `app.py:2466` (prompt-scrub list) | TRADING venue key | no trading credentials → `webull_credentials` returns `None`, adapter can't arm | **ABSENT** (operator renamed to `WEBULL_APP_KEY_PAPER`, see §11.1 finding below) | **MISSING-BUT-NEEDED** under the *current* code, or **SET-BUT-UNUSED** under the *renamed* `.env` — see synthesis |
| `WEBULL_APP_SECRET` | `broker/webull.py:707` | TRADING venue secret | same as above | **ABSENT** (renamed to `WEBULL_APP_SECRET_PAPER`) | same as above |
| `WEBULL_ACCOUNT_ID` | `broker/webull.py:708` | TRADING venue account id | same as above | **ABSENT** (renamed to `WEBULL_ACCOUNT_ID_PAPER`) | same as above |
| `WEBULL_ENDPOINT` | `broker/webull.py:717` | TRADING venue host | `api.sandbox.webull.com` (`DEFAULT_ENDPOINT`, `webull.py:270`) | **ABSENT** (renamed to `WEBULL_ENDPOINT_PAPER`) | falls back to sandbox default — safe by accident, not by design |
| `WEBULL_REGION` | `broker/webull.py:718` | TRADING venue region | `"us"` (`DEFAULT_REGION`) | ABSENT | OK (default applies) |
| `TBOT_ALLOW_WEBULL` | `broker/webull.py:692` (`webull_armed`), read from **pre-`load_dotenv` `os.environ`** at `app.py:223` import time | Host-only arm switch for real order placement; `webull_armed` must be true for `_live_broker` to ever build a broker | absent → not armed (no orders reach Webull) | **ABSENT** in both plist and `.env` (operator set `TBOT_ALLOW_WEBULL_PAPER` instead, which nothing reads) | **MISSING-BUT-NEEDED** if the operator intends the paper venue to arm at all; today no order of any type reaches Webull, which is consistent with `dry_run=True` |
| `WEBULL_DATA_APP_KEY` | `data/webull_quotes.py:712` (`WebullQuotes.from_env`) | DATA (read-only) venue key for chain/quote overlay | absent → `from_env` returns `None`, no measured quotes | **PRESENT** (35 chars) | OK |
| `WEBULL_DATA_APP_SECRET` | `data/webull_quotes.py:713` | DATA venue secret | same | **PRESENT** (32 chars) | OK |
| `WEBULL_DATA_ENDPOINT` | `data/webull_quotes.py:731`, validated by `endpoint_problem()` (`webull_quotes.py:245`) | DATA host (real-time OPRA feed) | absent → `DEFAULT_DATA_ENDPOINT` = `api.sandbox.webull.com` (15-min delayed) | **PRESENT, HAS-`#`** (31 chars, confirmed: value reads `api.webull.com      # only if y`, comment not stripped by design) | **BROKEN**, confirmed live below |
| `WEBULL_DATA_REGION` | `data/webull_quotes.py:749` | DATA host region | `"us"` | ABSENT | OK |
| `TBOT_WEBULL_QUOTES` | `data/webull_quotes.py:190` (`ARM_KEY`), read in `armed_for()` | Arms the Webull quote/greeks **overlay** on top of the chosen chain | absent → source does not exist | **PRESENT** (`"1"`) | Set, but currently produces nothing — see BROKEN endpoint above |
| `TBOT_WEBULL_CHAIN` | `data/webull_quotes.py:180` (constant), read in `armed_for()` | Design §5's switch for Webull as the **primary chain builder** (`data/webull_chain.py`) | absent → chain-builder half of `armed_for()` not set | **ABSENT** | N/A today — see wiring gap below |
| `TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED` | `broker/webull.py:400` (`CLEAR_ABSENT_UNSETTLED_ENV`), read at `webull.py:442` | Arms the speculative half of unsettled-order reconciliation | absent → off (register keeps stale ids) | ABSENT | OK (feature ships disarmed by design) |
| `TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK` | `app.py:335` | **Disarms** the guard that refuses a simulator fill against a real venue position | absent → guard ARMED (safer state) | ABSENT | OK |
| `TBOT_VENUE` | `broker/registry.py:75` (`VENUE_KEY`) | Which venue `broker_from_env` selects | absent/unknown → `None` | ABSENT | N/A — `broker/registry.py` has **no importer in `app.py`** (confirmed: `grep -n "tbot.broker.registry" src/tbot/app.py` = 0 hits); the module's own docstring says "registered but not yet wired." Setting this today does nothing. |
| `TBOT_ALLOW_REAL_MONEY` | `broker/registry.py:79` (`REAL_MONEY_KEY`) | Second consent switch for a funded venue | absent → real-money venues refuse to build | ABSENT | N/A, same dormant-module caveat as `TBOT_VENUE` |
| `TBOT_ALLOW_NASDAQ` | `data/nasdaq_chain.py:970` (frozen at import, **pre-`load_dotenv`**), `data/sources.py:181` (`_nasdaq_allowed`, forwards), `data/spot.py:227` (separate `nasdaq_allowed`, spot-side) | Arms Nasdaq as an option-chain source AND (separately) a spot source | absent → off; `api.nasdaq.com/robots.txt` is a blanket disallow | ABSENT | OK (correctly off; confirmed off in `/api/blockers.chain_attempts`) |
| `TBOT_ALLOW_YAHOO` | `data/bars.py:322`, `data/sources.py:181` | Arms Yahoo as a 5-minute-bar source (chart/MACD/RSI). **Does NOT gate `data/yahoo_chain.py`**, which has no env override at all (hardcoded off, confirmed by grep — zero `TBOT_ALLOW_YAHOO` references in `yahoo_chain.py`) | absent → off; MACD/RSI/regime go quiet without it | ABSENT | OK, but worth knowing: `yahoo_chain` (the option-chain client) can never be turned on by this or any variable — it is disabled outright in code, pending the design's G5 removal |
| `TBOT_ALLOW_IR_TESLA` | `data/news.py:230` | Grants `ir_tesla` tier-1 news status; read once at import | absent → not tier-1 | ABSENT | OK |
| `TBOT_RATES_AUTOREFRESH` | `data/rates.py:630` | Whether the Treasury-rate refresh may run at all | `"true"` (on) unless `PYTEST_CURRENT_TEST` is set | ABSENT | OK (default applies) |
| `TBOT_ALLOW_DATABENTO` | `data/databento.py:140` | Whether the $125-budget historical Databento client may spend at all | absent → off | ABSENT | OK — matches `DATABENTO` value being a real token that is currently inert |
| `DATABENTO_API_KEY` / `DATABENTO` | `data/databento.py:153`, checked in that order | Databento API key (historical only; 194 min behind live, backfill-only) | absent → `"no Databento key"` at request time | **PRESENT as `DATABENTO`** (32 chars, legacy name; the newer `DATABENTO_API_KEY` name is checked first and is absent) | OK — the legacy name is explicitly supported (`databento.py:148` docstring), not a bug |
| `TBOT_DATABENTO_CACHE` | `research/opra_cache.py:135` | Override for where paid Databento downloads are cached | absent → `DEFAULT_CACHE_DIR` | ABSENT | OK |
| `PYTH` / `PYTH_API_KEY` | `data/spot.py:475` (`pyth_key`), checked in that order | Pyth Hermes API key for the real-time spot vote | absent → `pyth_key()` returns `None`, client still works unauthenticated per Pyth's public feed but is treated as the deployment's named key | **PRESENT as `PYTH`** (44 chars) | OK |
| `TBOT_ALLOW_MARKETDATA` | **no reader anywhere in `src/`** (confirmed: `grep -rn "MARKETDATA" src/tbot scripts` = 0 hits) | Intended to gate a `marketdata.app` OPRA-quotes client, per the `.env` comment on the line above it and per `docs/REALTIME-coverage-and-sourcing.md` and `docs/VALIDATION-end-to-end.md`, both of which independently flagged this exact gap earlier | n/a | **PRESENT** (`"1"`) | **SET-BUT-UNUSED.** No client, no fetcher, no test references `marketdata.app`. This was already documented as unresolved in two prior audit docs in this repo; still true today. |
| `MARKETDATA_API_TOKEN` | same — no reader anywhere in `src/` | Would be the API token for the above | n/a | **PRESENT** (59 chars) | **SET-BUT-UNUSED**, same finding |
| `SUPABASE_DB_URL` | `storage/postgres.py:676`; also named in `app.py:2462` prompt-scrub list | Postgres mirror DSN (CLAUDE.md §6: "Postgres is a mirror, local disk is primary") | absent → `self.dsn = None`, mirror disabled, bot runs on local SQLite alone | **PRESENT** (123 chars) | OK |
| `SUPABASE_SERVICE_KEY` | **only** `app.py:2462` (prompt-scrub allowlist) — no functional reader found anywhere else in `src/` | Named defensively so it's redacted from model prompts if ever set | n/a | **ABSENT** | OK (harmless — nothing currently uses it even if set) |
| `OPENROUTER_API_KEY` | `app.py:2515` (`_build_agents`) | LLM layer's API key; absent → deterministic path decides, no model is ever consulted | absent → `llm_enabled` path silently produces `(None, [])` | **PRESENT** (73 chars) | OK |
| `ALPACA_API_KEY` / `ALPACA_API_SECRET` | **only** named in `app.py:2461` prompt-scrub list and `_CREDENTIAL_PREFIXES` — **zero functional reader** (confirmed: no `ALPACA_` file under `src/tbot`, no read in `data/news.py`) | Would authenticate an Alpaca news/data client | n/a | **ABSENT** | N/A today, but note: `config.source_alpaca_enabled` (`TBOT_SOURCE_ALPACA_ENABLED`, defaults **True**) is itself a switch with **no fetcher** — `data/news.py:185` calls `alpaca_news` "a second orphan pointing at the first" in its own docstring. Pre-existing, self-documented dead code path, not something this audit is the first to notice. |
| `HOOD_*` / `ROBINHOOD_*` | `config.py:54` (`REAL_MONEY_VENUES`), scanned by prefix in `config.real_money_venues()` | Presence of ANY var under these prefixes forces `profile=prod` regardless of `TBOT_PROFILE` | absent → no effect | ABSENT | OK |
| `IBKR_*` / `IB_GATEWAY_*` | `config.py:55` | Same real-money-forces-prod mechanism | absent → no effect | ABSENT | OK |
| `XPC_SERVICE_NAME` | `ops/instance_lock.py:418` | One of two signals used to detect "is this process running under launchd" (for the stale-lock heuristic) | set automatically by launchd itself when the service runs — never from `.env` or the plist's `EnvironmentVariables` | n/a (launchd sets this at process spawn) | OK |
| `PYTEST_CURRENT_TEST` | `data/rates.py:628` | Suppresses live Treasury-rate refresh under pytest | absent in production | n/a (test-runner only) | OK |
| `USER` | `risk/drawdown.py:784`, `risk/losing_streak.py:593` | Default value for `--by` (who cleared a halt) on the CLI tools, informational only | OS-level default | n/a | OK |
| `PATH` | `ops/service.py:144` | Copied into a *generated* launchd plist template (not read from the live one) | `os.environ.get('PATH', '/usr/bin:/bin')` | n/a | OK |
| `TBOT_DATA_DIR` | `data/sources.py:2014`, `ops/instance_lock.py` (operator-message text), several `scripts/*.py` | Overrides `~/.trading-bot` for a second, deliberately separate bot instance (blue-green) | absent → `~/.trading-bot` | ABSENT | OK — and note: `ops/instance_lock.py:418-421` warns this variable has **no effect if placed in `.env`**, because `app.build()` calls `load_config()` (which reads `TBOT_DATA_DIR` via the mechanism in §1b) **before** `load_dotenv()` merges the file. It must be a real host/shell variable to matter. |

### 1b. `TBOT_<KEY>` config overrides — one mechanism, 85 variables

`src/tbot/config.py:972-974` builds `ENV_OVERRIDES = {f"TBOT_{key.upper()}": key for key in DEFAULTS}` —
**every** key in `DEFAULTS` (`config.py:75-968`) automatically gets a `TBOT_<KEY>`
override, read once by `load_config()` (`config.py:1373-1412`), coerced by type,
range-checked, and clamped tighter (never looser) when `profile=prod`
(`PROD_CEILINGS`, `config.py:976-1009`). **None of these 85 names appear in
`.env` today** (checked against the full key list above) — the bot is running
on 100% shipped defaults for this mechanism. Verdict for all 85: **OK**
(ABSENT, default applies; the defaults are the operator's tuned paper-trading
values, extensively justified in `config.py`'s own comments).

The 85: `symbol, profile, capital, drawdown_halt_fraction, account_type,
day_trade_policy, daily_trading_budget, max_trades_per_day,
max_cost_per_contract, max_position_fraction, max_concurrent_positions,
max_total_exposure_fraction, min_premium, max_spread_fraction,
min_open_interest, single_leg_delta_min, single_leg_delta_max,
spread_width_min, spread_width_max, max_dte, target_friction_multiple,
daily_friction_budget_fraction, max_underlying_staleness_s,
max_chain_staleness_s, expiry_no_open_after, expiry_close_before_end_min,
fee_occ_per_contract, fee_orf_per_contract, fee_taf_per_contract_sell,
fee_sec_per_million_sell, commission_per_contract, cycle_seconds,
chain_poll_seconds, news_poll_seconds, news_max_concurrency,
news_stage_deadline_s, spot_poll_min_interval_s, dry_run,
protective_orders_enabled, learning_mode, learning_act_threshold, chart_cap,
kill_switch_daily_loss_fraction, consecutive_loss_day_fraction,
consecutive_loss_days, opening_drive_enabled, opening_drive_start_min,
opening_drive_end_min, opening_drive_move_threshold,
opening_drive_max_cost_fraction, opening_drive_max_bar_age_s,
opening_drive_max_fires_per_day, drive_refire_min_gap_min,
signal_desk_enabled, signal_desk_conviction_enabled,
signal_desk_momentum_enabled, signal_desk_mean_reversion_enabled,
signal_desk_macd_cross_enabled, signal_desk_negative_gamma_enabled,
lab_enabled, bind_host, data_dir, sqlite_path, supabase_url, parquet_dir,
databento_budget_usd, signal_grading_enabled, signal_grading_horizon_min,
option_book_enabled, option_book_min_abs_delta, option_book_max_abs_delta,
option_book_max_dte, option_book_compact_every, shadow_loop_enabled,
shadow_loop_top_n, news_persistence_enabled, source_cboe_enabled,
source_alpaca_enabled, source_x_syndication_enabled,
source_google_news_enabled, llm_enabled, llm_daily_call_cap,
llm_spend_ceiling_usd, llm_timeout_s, llm_cycle_budget_s`.

Two worth flagging explicitly since they sound like data-source switches but are not chain/spot related:
- `TBOT_SOURCE_CBOE_ENABLED` (default `False`) gates a **Cboe news** source (`data/sources.py:1720`), not the `cboe_delayed` **option chain** client in `data/chain.py`, which has no switch at all (see Table 2).
- `TBOT_SOURCE_ALPACA_ENABLED` (default `True`) is the orphaned Alpaca-news switch noted in §1a.

---

## 2. Market price data sources

Read from `data/chain.py`, `data/nasdaq_chain.py`, `data/yahoo_chain.py`,
`data/webull_quotes.py`, `data/webull_chain.py`, `data/spot.py`, `data/bars.py`,
`data/databento.py`, plus one live `GET /api/health` and `GET /api/blockers`.

| Source | Host | Env switch | Live health (2026-09-24, market closed) | Duplicates Webull? |
|---|---|---|---|---|
| **cboe_delayed** — option chain, quotes, OI | `cdn.cboe.com/api/global/delayed_quotes/...` | **none — always on** | `/api/health`: healthy, `critical: true`. `/api/blockers`: 4,668 contracts, 96% two-sided, but **2.9h old**, past the 20-min freshness ceiling — not priced from right now | **DUPLICATES-WEBULL** (chain + quotes + OI) |
| **nasdaq_chain** — option chain, quotes, greeks, OI | `api.nasdaq.com/api/quote/{symbol}/option-chain` | `TBOT_ALLOW_NASDAQ` (default off — blanket `robots.txt` disallow) | `/api/health`: `unknown` (never asked). `/api/blockers.chain_attempts`: "not asked (switched off...)" | **DUPLICATES-WEBULL** |
| **yahoo_chain** — option chain, quotes, greeks | `query1.finance.yahoo.com/v7/finance/options/{symbol}` | **none** — hardcoded off in code (confirmed: zero env references in `yahoo_chain.py`); `TBOT_ALLOW_YAHOO` does **not** touch it | `/api/health`: `unknown`. `/api/blockers`: "not asked (switched off: Yahoo's robots.txt is a blanket disallow...)" | **DUPLICATES-WEBULL**; slated for outright removal, design §4/§9 |
| **webull_chain** (`WebullChainBuilder`, `data/webull_chain.py`) — designed as the primary option-chain builder from Webull DATA keys | `api.webull.com` (via the DATA reader) | `TBOT_WEBULL_CHAIN` (unset) | **Module exists, fully built, zero importers anywhere in `src/`** (confirmed: `grep -rln "from tbot.data.webull_chain" src/tbot` = 0 hits). `app.py`'s live `chain_router` is still `fetchers=[cboe_delayed, nasdaq_chain, yahoo_chain]` — Webull is not in it. Setting `TBOT_WEBULL_CHAIN` today would not make Webull the primary chain source; the wiring step (design §6 "G4") has not landed. | is the design's **replacement for** the three rows above, once wired |
| **WebullQuotes overlay** (`data/webull_quotes.py`) — option snapshots with greeks/IV/OI/sizes, stamped onto whichever chain the router chose | `api.webull.com` (DATA keys) | `TBOT_WEBULL_QUOTES` (set `"1"`) | **Confirmed BROKEN, live, read-only**: `WebullQuotes.from_env(os.environ)` (after `load_dotenv`) returns `None` because `WEBULL_DATA_ENDPOINT` contains an inline `#` comment (`endpoint_problem()` trips). `armed_for()` returns only `{'quotes'}`. No network call was made to reach this conclusion. | is meant to enrich/duplicate the OI/greeks/sizes fields of whichever chain is primary — **currently supplying nothing** |
| **Webull stock/spot snapshot** (`WebullQuotes.stock_snapshot`) | `api.webull.com` | same `TBOT_WEBULL_QUOTES`, same break | same as above — not currently reachable | **DUPLICATES-WEBULL** trivially (it is Webull); would duplicate Pyth/StockAnalysis spot once working |
| **Webull 1-minute bars** | n/a | n/a | **Not implemented.** `data/webull_quotes.py` and `data/webull_chain.py` have no bars/candle method (confirmed: zero `bars`/`candle`/`kline` hits). The operator's description of Webull's market-data API (bars) is not currently exercised by this codebase, whatever the venue itself supports. | n/a — nothing to duplicate; would duplicate Yahoo/StockAnalysis bars if built |
| **Pyth Hermes** — real-time spot/underlying | `hermes.pyth.network` | **none — always on** (part of `RotatingSpot`; `PYTH` key present arms the deployment-named client, but the class works even without a key) | Not separately reported by `/api/health` (spot sources aren't in that endpoint's list); `/api/blockers` shows `data` factor at 69% quality from `cboe_delayed`, not spot | **DUPLICATES-WEBULL** (stock snapshot last price); no kill switch today |
| **StockAnalysis** — 5-min bars (`StockAnalysisIntradayClient`) and spot | `stockanalysis.com`, `api.stockanalysis.com` | **none — always on** (robots.txt permits it) | not separately health-checked | **DUPLICATES-WEBULL** (1-min/5-min bars, spot); no kill switch today |
| **Yahoo bars** (`YahooBarClient`) — 5-min OHLCV, fallback only | `query1.finance.yahoo.com` | `TBOT_ALLOW_YAHOO` (default off) | off | duplicates StockAnalysis bars, not specifically Webull |
| **Databento** — historical only, 194 min behind live | Databento API | `TBOT_ALLOW_DATABENTO` (default off) | off (key present, switch off — budget ceiling `$100` unspent) | Not a live-trading duplicate: historical/backfill tier only, provenance never blends with live per CLAUDE.md §5 |
| **marketdata.app** | `api.marketdata.app` | `TBOT_ALLOW_MARKETDATA` (present, `"1"`) — **but no client exists to read it** | n/a — never called | Would duplicate Webull's OPRA chain/OI/sizes (per `docs/REALTIME-coverage-and-sourcing.md`'s own comparison) if ever built; today it is a token and a switch pointing at nothing |

---

## Synthesis (as requested)

**Duplicate sources with NO switch today**, matching design §11 (`docs/audit/DESIGN-webull-primary-chain.md`):
- `cboe_delayed` (option chain) — design proposes `TBOT_STANDBY_CBOE`
- Pyth Hermes (spot) — design proposes `TBOT_STANDBY_PYTH`
- StockAnalysis (spot/bars) — design proposes `TBOT_STANDBY_STOCKANALYSIS`
- `TBOT_ALLOW_MARKETDATA` already exists as a name but gates nothing (inverse problem: a switch with no source behind it, not a source with no switch)

**What the operator must still set in `.env`, concretely:**

*(a) Paper trading with `*_PAPER` keys* — **the rename is half-done.** `.env` now
holds `WEBULL_APP_KEY_PAPER`, `WEBULL_APP_SECRET_PAPER`, `WEBULL_ACCOUNT_ID_PAPER`,
`WEBULL_ENDPOINT_PAPER`, `TBOT_ALLOW_WEBULL_PAPER`. **The code that would read
those `_PAPER` names does not exist yet** — `broker/webull.py`,
`broker/registry.py` and `app.py` (lines 229-271, 2466) still read the bare
`WEBULL_APP_KEY` / `WEBULL_APP_SECRET` / `WEBULL_ACCOUNT_ID` / `WEBULL_ENDPOINT` /
`TBOT_ALLOW_WEBULL`, exactly as design doc §11.1 states and plans to change.
Net effect right now: the trading venue has **no** usable credentials and **no**
armed switch under either naming scheme, so no order of any kind can reach
Webull — consistent with this being a paper bot and `dry_run=True` by default,
but not consistent with the operator's intent to actually arm paper trading.
Until §11.1's code change lands, either (i) also keep the bare (non-`_PAPER`)
names populated in `.env`, or (ii) land the code change.

*(b) Real-time data with the real `WEBULL_DATA_*` keys* — keys are present and
correctly named, but **`WEBULL_DATA_ENDPOINT` must be fixed**: put the bare
hostname alone on its line (e.g. `WEBULL_DATA_ENDPOINT=api.webull.com`) and
move the `# only if...` note to its own comment line above it. Confirmed live
that the current value fails `endpoint_problem()` and `WebullQuotes.from_env()`
returns `None`, so the Webull data overlay (greeks/IV/OI/sizes, stock snapshot)
is silently supplying nothing this session despite valid keys and
`TBOT_WEBULL_QUOTES=1`. This is evaluated once when the chain router is built
in `app.build()`, so the fix will need the process restarted to take effect —
noted for the operator, not done here per the read-only/no-restart instruction.

---
## Correction (verified by the orchestrator, 2026-09-24 ~19:10 ET)
The claim above that the launchd plist's EnvironmentVariables is empty is **wrong**. `plutil` on
~/Library/LaunchAgents/ai.wybe.tbot.plist shows EnvironmentVariables = {PATH, TBOT_ALLOW_WEBULL=1, TBOT_DATA_DIR,
TBOT_DRY_RUN=false}, and the running bot process carries TBOT_ALLOW_WEBULL=1 and TBOT_DRY_RUN=false. The Webull arm
switch therefore comes from the plist (as app.py requires), not from .env; renaming it to TBOT_ALLOW_WEBULL_PAPER in
.env changes nothing. Everything else in this report stands as written.
