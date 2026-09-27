# DESIGN: Controlled decision-path replay — does NEW trade better than OLD on the same recorded day?

Architect's design, 2026-09-24, against `base_tsla` at `20b69fe`. No code, no commits, nothing touched but this file. The live bot was not signalled, and the ledger was opened `mode=ro` only.
Line numbers are HEAD's unless a SHA is named. CLAUDE.md outranks this document. §9 lists every place where the design had to make a call the rules do not settle.

---

## 0. What this harness can and cannot answer

**It can answer:**
- On the recorded sessions, fed identical point-in-time inputs, where do OLD and NEW make different decisions?
- Which rule or stage made each difference, and which merged fix introduced it?
- What would each arm have booked under one shared pessimistic fill model?

**It cannot answer "NEW trades better" yet, and it will say so.**
- The whole recorded window holds 39 live buy decisions and about 20 round trips (F14).
- Each arm will produce the same order of magnitude. That is below the sample floor of 30 (`research/metrics.py:33`).
- The verdict will therefore be INSUFFICIENT (exit 4) until more sessions are recorded. That is the correct outcome, not a failure of the harness.

**One input blocks everything else.** 35 of the 39 live entries came from the Opening Drive (F6), which reads the five-minute chart. That chart was **never recorded**. §3.3 gives a fallback built from what the log did record, and a capture that has a deadline (§9, D1). Without one of the two, neither arm's entries can be reproduced, and the harness fails its own validation (§7) by design.

---

## 1. Facts this design rests on

"MEASURED" means measured in this session: SQLite opened `mode=ro`, parquet read-only, log read. "Read" means read from code. "Agent" means the finding comes from a read-only sub-investigation this session ran, and any part of it this design relies on was spot-checked.

| # | fact | source |
|---|---|---|
| F1 | **`ingest_ts` is the live cycle's own clock.** Each in-session snapshot's `ingest_ts` minus the preceding cycle stamp (`rejection.as_of`, µs precision) is median 0.0 s and p90 0.0 s on 9/18, 9/21, 9/22 and 9/24. | MEASURED |
| F2 | **`ingest_ts` is a key's LAST read, not its first.** <br>• Every RTH cycle held a chain: the log summary shows `chain N>0` on 389/389/388 cycles (9/21/9/22/9/24). <br>• Only 280/282/100 distinct keys were ingested in RTH. When Cboe re-serves an unchanged document, the part file is overwritten and `chain_summary` upserts (`storage/history.py:73`). <br>• So serving strictly at `ingest_ts` gives an older key than live held on 107/102/38 RTH cycles, and on 4 cycles on 9/18. The vendor-time gap is median 60 s, p90 127/373/120 s, max 840 s. <br>• Inferring first reads instead would sometimes serve a document stamped **after** the cycle (min −41 s). That is lookahead, so it is rejected. | MEASURED |
| F3 | **The recorded book is banded.** <br>• It keeps \|delta\| 0.02–0.70 and DTE ≤ 60 (`storage/option_book.py:439-457`): about 640 rows a snapshot, against a live chain of 4,612–4,674 (log). <br>• Aggregates over the whole chain therefore differ from live: GEX, `assess_data`, the surface and `count_tradeable`. <br>• Live full-chain aggregates *are* recorded per snapshot in `gex_levels` and `chain_summary` (6,933 rows each). | MEASURED |
| F4 | **One source per key.** <br>• 9/18 alternates `nasdaq_chain` (1,102 keys, `bid_size` populated on 0% of rows) and `cboe_delayed` (150 keys), switching source 161 times. Two RTH cycles recorded both sources. <br>• From 9/21 on it is `cboe_delayed` only, with sizes on 100% of rows. | MEASURED |
| F5 | **Declared age.** <br>• Recorded `data_age_s` median is 929–971 s (Cboe) and 900 s (Nasdaq); `assumed_delay_s` is 900. <br>• R9 reads `ChainSnapshot.quote_age_for`, which returns `data_age_s` (`risk/rules.py:530-579`). | MEASURED + read |
| F6 | **Where live entries came from.** <br>• 35 of 39 live buys (9/18–9/24) are Opening Drive ("… from the 370.00 open … on a bar 4"); 4 are signal desk `mean_reversion`. <br>• The drive reads `state.intraday` (`app.py:2818`), set by `get_regime` from stockanalysis five-minute bars (`app.py:4364-4452`). No store holds those bars. | MEASURED + read |
| F7 | **Logged per RTH cycle:** <br>• the summary line (level, `news N/M`, `chain N`, `cand N`, `ORDERS`): 385/389/389/389/388 lines on the five dates; <br>• `spot: stockanalysis $X, pyth $Y +/-$Z`: 387/389/389/–/388 lines; <br>• `opening drive ±X% from the open` readings (155 on 9/18). <br>9/18 lines before 18:21 carry no date. Midnight rollover places them at log lines 299,825–343,371, cross-checked against the Nasdaq `fromdate`. | MEASURED |
| F8 | **News.** <br>• `news_item.recorded_at` is first-seen wall time, written after the tick (85,289 rows; `storage/news_store.py:27-33`). <br>• The per-cycle batch is not recorded; only its count is logged. | MEASURED + agent |
| F9 | **Source health.** <br>• `source_health_event` starts 9/19 (0 rows on 9/18; 70/86/167/121 after). <br>• The log's `source health:` transition lines also start 9/19. <br>• Health reaches the ladder through `CapabilityLadder.registry` (`ops/health.py:692-803`). The chain's health is written inside `get_chain` from `ChainRouter.fetch` attempts (`app.py:4995-5077`). | MEASURED + read |
| F10 | **Boots and SHAs.** Boot lines in the log map one-to-one onto the reflog (§4.1). Eight boots may have run a dirty tree; that cannot be verified. | agent |
| F11 | **The seams are stable across all 27 SHAs:** <br>• `Engine.tick(now)`, `Application.run_once(now)`, the Engine callable fields, the `Broker` ABC and `build(env, *, broker)`; <br>• `ChainRouter.fetch(now) -> ChainSelection`, reached through `dashboard.chain_router` (checked at 1ff0438, e7c80ca, fddf0f6, e01f53e and 20b69fe); <br>• rules **R1–R18** at 1ff0438, e7c80ca, fddf0f6 and 20b69fe. The brief said R1..R16; the code has 18. | agent + MEASURED |
| F12 | **Dependencies and the venv.** <br>• Runtime dependencies are identical from 1ff0438 to 20b69fe; `pyproject.toml` differs only by `xfail_strict`. <br>• **The repo `.venv` carries an editable `.pth` pinned to the main checkout's `src`, so any interpreter using it imports HEAD whatever `PYTHONPATH` says.** | agent |
| F13 | **The live `.env` is dangerous to a replay.** <br>• It holds SUPABASE_DB_URL, OPENROUTER_API_KEY, Webull paper keys, `TBOT_ALLOW_WEBULL_PAPER=1`, `TBOT_WEBULL_QUOTES=1`, and MarketData and Databento keys. I read key names only, never values. <br>• `build()` calls `load_dotenv()` (`app.py:4233`). <br>• `storage/postgres.py:492` resolves `.env` from the working directory, and `postgres.py:676` turns the mirror on whenever SUPABASE_DB_URL is set. <br>• `data/sources.py:2004-2017` reads `TBOT_DATA_DIR` at import, and `_WEBULL_ARMED_AT_START` is also fixed at import (`app.py:223`). | MEASURED + read |
| F14 | **Live fills in the window.** <br>• 40 at webull, plus 3 at the simulator on 9/22 09:32:41, the known wiring fault (`TBOT_ALLOW_WEBULL` dropped). <br>• Rejection codes since 9/18: NO_CANDIDATE 6,448; LEVEL_SHUT 561; R16 100; INGEST_SLOW 68; TRUNCATED 16; DISCOVERY_SKIPPED 13; STAGE_ERROR 9; R2 2; EXIT_BLOCKED 1. | MEASURED |
| F15 | **Live levels in RTH**, from the log: <br>• 9/18: L4 246, L3 126, L0 13 <br>• 9/21: L4 344, L3 43, L0 2 <br>• 9/22: L4 307, L3 77, L0 5 <br>• 9/23: L2 311, L3 45, L4 29, L0 4 <br>• 9/24: L2 250, L3 137, L0 1 <br>Log `TRUNCATED` flags appear on 17 RTH cycles on 9/18 and none on the other dates. | MEASURED |
| F16 | **The decision path reads the wall clock directly** at: `app.py:4372` (`get_regime`), `app.py:4475` (`get_marks`), `app.py:2399` (`publish_view`), `compute/regime.py:240`, `data/quote.py:358`, `data/bars.py:424`, `engine.py:3818` and `:3893`, `data/sources.py:2193`, `data/rates.py:260-448`, `storage/db.py:42`, and `app.py:5299` (`_seed_todays_spend` at build). It also has about 30 `time.monotonic()` budgets and blocking sleeps in `data/fetch.py:375/595/603`. | agent, spot-checked (`app.py:4372`) |
| F17 | **The model path.** <br>• The only call is `propose → _agent_read` (`app.py:2562`, `3631-3684`), on a news-carried view, and it can only veto. <br>• No live entry in the window was news-carried (F6), and `model_call` has 0 rows. | read + MEASURED |
| F18 | **`SimulatedBroker` fills on the same bar**, on the quote embedded in the order (`broker/simulator.py:276,343`). It treats an unknown size as 1 contract (`:215-244`), and nothing ever re-checks a resting order. | agent, read |
| F19 | **`load_option_book` does no `ingest_ts` gating** (`storage/option_book.py:859-953`), and the only replay tool decides on `effective_at` (`research/option_book_replay.py:430-480`). That is the ~900 s advantage the review measured. | agent, read |
| F20 | **The 9/23 book was frozen.** Live decided on the 9/22 23:42 ET key, re-read all day. Its recorded `ingest_ts` is 9/24 13:41:31 ET because of F2. | agent + MEASURED (`chain_summary` row) |

---

## 2. Hard rules: isolation

These are rules, not preferences. A run that breaks any of them is void, and the harness refuses to report it.

- **H1. Arm worktrees live OUTSIDE the repo.** Each arm's source is a detached export under the scratch directory, made with `git archive <sha> | tar -x`. A `git worktree add` to a path outside the repo tree is also acceptable. Never under `.claude/worktrees/` and never under the checkout, because python-dotenv's `find_dotenv` walks upward and would reach the live `.env` (F13). The export records `git rev-parse <sha>:src` as its identity.
- **H2. Empty environment.** Each arm process is started with an explicit environment and nothing inherited. The allowlist is `PATH` (minimal), `HOME`, `TBOT_DATA_DIR`, `TZ`, `PYTHONHASHSEED=0`, and the pinned per-session `TBOT_*` keys (§3.9). On start the arm asserts `set(os.environ) ⊆ allowlist`.
- **H3. `HOME` and `TBOT_DATA_DIR` are in scratch.** Both are set before any `tbot` import, because `sources.py` and `_WEBULL_ARMED_AT_START` read at import (F13). `~/.trading-bot` therefore resolves inside scratch. The live data directory is read by the orchestrator only, `mode=ro`, and never by an arm.
- **H4. `load_dotenv` is a no-op.** The runner replaces `dotenv.load_dotenv` and `dotenv.find_dotenv` before importing `tbot`. The arm's working directory is its export, whose parents hold no `.env`; the runner checks that before starting.
- **H5. A socket guard fails the run on any connect.** `socket.socket.connect`, `connect_ex`, `socket.create_connection` and `getaddrinfo` raise `ReplayNetworkAttempt`, and every attempt is logged with its stack. One attempt on any cycle voids the segment; it is not counted as a stage error. There are no model calls: `TBOT_LLM_ENABLED=false`, no OPENROUTER key, so `_build_agents` returns None.
- **H6.** `test_the_replay_loaded_the_live_env_file` guards H1–H4. It plants a canary `.env` in a parent of the arm's working directory, with `TBOT_ALLOW_WEBULL=1` and a fake `SUPABASE_DB_URL`. The test fails if either value reaches the arm's `os.environ` or config, or if the mirror enables.
- **H7. One clean interpreter per arm.** The harness builds its own venv in scratch (`uv venv` plus the runtime deps in `pyproject.toml` plus freezegun) with **no** `tbot` installed. Each arm gets `sys.path = [<export>/src, <harness copy>]`, and on start asserts that `tbot.__file__` is inside its own export (F12). The repo's `.venv` is never used.
- **H8. Only the orchestrator holds the recording.** Arms never read the live store. Each cycle, the orchestrator sends an arm exactly the inputs visible at that cycle, over a pipe (§4.3). The fill oracle also runs in the orchestrator (§5), so no arm process ever holds a byte stamped after its clock.
- **H9. Nothing reaches a venue or a model, and nothing is written outside scratch.** No arm is armed; its broker is the ReplayBroker. The orchestrator checks the mtimes and sizes under `~/.trading-bot` and the repo tree before and after the run. Any change voids the run.

---

## 3. Inputs: what feeds a cycle, and how it is served point-in-time

### 3.1 The clock
- **The clock is the live cycle time.** The cycle stamps for a session are the union of:
  - `ingest_ts` in the recorded book (µs; F1);
  - `rejection.as_of`, `decision.as_of`, `signal_reading.cycle_at` and `shadow_prediction.cycle_at` (µs);
  - the log summary lines, which have second precision. A log stamp within 1 s of a µs stamp is replaced by that stamp.
- The arm is run at exactly these instants and at no others. It runs from its segment's boot instant (§4.1) to 16:15 ET, so that SESSION_END exits and late fills happen.
- `run_once(at)` is called with the live stamp. Every wall-clock read in F16 is frozen to `at` (freezegun `freeze_time(at, tick=False)`) for the whole cycle. `build()` runs frozen at the boot instant, so `_seed_todays_spend` sees the boot time.

### 3.2 The option book: seam, visibility, reconstruction
- **Seam.** The arm's own `dashboard.chain_router.fetch` is replaced on the instance with a recorded fetch that returns the arm's own `ChainSelection` and `ChainAttempt`, built by introspecting their dataclass fields per SHA.
  - Below this seam nothing runs: no router ranking and no network.
  - Above it, all of the arm's own code runs: `get_chain`, which records the chain source's health through the arm's own `record_success(now, content_ts=liveness)` (`app.py:4998-5077`), then `_measure_quotes`, then `_publish`. `_publish` is what `get_marks` and `held_quotes` read.
  - The arm's source-selection logic is therefore not exercised. Both arms get live's per-cycle winner. This is deliberate: which source had a usable book is an input, and the losing source's outcome was never recorded (F4).
- **Visibility.** A key is visible to cycle `at` only when its `ingest_ts ≤ at`. The served key is the newest visible one.
  - Because of F2, this is up to one document staler than live on about 27% of RTH cycles (median 60 s of vendor time). It errs in the pessimistic direction and applies to both arms equally.
  - First-read inference is forbidden: F2 measured that it serves future documents.
  - When no key is visible, or the log shows `chain 0` for that cycle, the fetch returns a failed attempt and the arm sees exactly the failure live saw.
- **Reconstruction.** Rows become the arm's own `OptionQuote` and `ChainSnapshot`.
  - `data_age_s`, `assumed_delay_s`, `snapshot_ts`, `ingest_ts`, `spot`, `underlying_last`, `publisher_stamped` and `solved_rate` are kept **exactly as recorded**, so R9's `quote_age_for` sees the age live saw (F5).
  - An absent value stays absent. A null size is `None` (never 0), and `volume_known` and the other flags are carried through.
  - A field the arm's class requires but the row lacks makes the snapshot unservable. The cycle then gets a failed attempt, and the fact is counted. Nothing is invented.
- **One source per snapshot.** Every recorded key is single-source (F4). The reader refuses any key with more than one `source`, and the two cycles on 9/18 that recorded two keys are served none, counted, and excluded from V3 and V5.
- **Band truncation (F3).** Whole-chain aggregates the arm computes will differ from live's. This is a known divergence, not something to fix: both arms see the same band. If V1 or V3 fail because of it, a diagnostic mode (not a verdict mode) overrides `read_gamma_regime` with the recorded `gex_levels` row for that key, so its share of the gap can be measured.

### 3.3 Bars: intraday five-minute series and daily closes (the blocking input)
- **Seam.** `StockAnalysisIntradayClient.fetch` and `StockAnalysisBarClient.closes` (`data/bars.py:592`, `:364`) are replaced on the arm's classes. `YahooBarClient` stays off.
- **What is served at `at`:** only bars whose end is ≤ `at`, in the arm's own `BarSeries`. The bar still forming is never served, because the values live saw for it were never recorded. An arm that reads the forming bar is recorded as seeing none (`bars.py:183` `closed_only` is the rule).
- **Source, in order of preference. The one that passes V7 is used, and the tier is stamped on every result.**
  1. `captured_5d`: the vendor's own 5D five-minute series, captured once (§9, D1), the same vendor live used. Tier `backfilled_same_vendor`.
  2. `logged_quotes`: five-minute OHLC rebuilt from the logged `spot: stockanalysis $X` values (F7). These are the same vendor's quote endpoint, sampled about every 60 s, with the open taken from the first print at or after 09:30. Tier `reconstructed_from_log`. Highs and lows are under-sampled, and that is stated.
  3. Neither passes V7: bars are served absent (`None`) to both arms. Entries then cannot be compared, and the report is restricted to exits and refusals.
- **Daily closes:** a one-time capture of the vendor's daily history, served as closes through D−1. Fallback: the Databento 1-minute cache through 9/17 plus the last logged stockanalysis print at 16:00 for 9/18–9/23. That is tier `reconstructed`, and the fallback stays inside one series.

### 3.4 Spot and quote (logged)
- `quote_client.fetch` returns the arm's own quote object built from the logged stockanalysis price at `at`, stamped `fetched_at = at`.
- A recorded source is appended to `spot_rotation.sources`, replaying the logged Pyth price and confidence at `at`. Its shape is probed per SHA; `pyth_source()` is None in replay because there is no key.
- The arm's own `gap_against` and mark-correction logic then run on the numbers live had. Tier `logged`.

### 3.5 News
- `engine.fetch_news` is replaced with a recorded poller. At `at` it returns the items whose `recorded_at ≤ at − cycle_seconds`. The recorder writes after the tick (F8), so this rule is conservative by one cycle.
- It also requires `published_ts ≥ at − news_window_s` (10,800 s, `data/news.py:879`), so the cluster window matches live.
- The per-cycle batch live saw cannot be rebuilt; this is a first-seen envelope. Validation compares the served item and cluster counts with the logged `news N/M`, and reports the gap.
- On cycles whose recorded refusal says news was not polled (INGEST_SLOW), the served poller is not reached, because of §4.4.

### 3.6 Source health (the ladder's input)
The ladder's *policy* is code and stays the arm's own. Its *inputs* are recorded evidence, fed through each arm's own `SourceHealth.record_success` and `record_failure`. The method names are probed per SHA; 1ff0438 has only `critical_dead`, so the probe decides what can be answered.
- **Chain source:** written by the arm's own `get_chain` (§3.2).
- **Other sources, 9/19 onward:** the harness replays the recorded transitions (`source_health_event`, plus the log's `source health:` lines) as the synthetic success or failure events that put the arm's record in the recorded status at the recorded instant.
- **9/18:** no health was recorded (F9). Non-chain sources are fed success at their measured cadence. This is an **assumption, stated**, and V1 is its test.

### 3.7 The venue (ReplayBroker)
- The ReplayBroker is built inside the arm process as a subclass of that arm's own `tbot.broker.base.Broker`, so the ABC is honoured per SHA.
- `venue = "replay"`, and the seeded lots are relabelled `replay` in both arms' starting ledgers (§3.10), so the venue interlock is consistent and no replayed fill ever carries a real venue's name.
- `health()` answers connected, with the cash balance the ReplayBroker tracks. `last_health` is updated for `engine._venue_halt` (`engine.py:2057`).
- It has no `protect` or `resting_sell_on_contract`, so standing sells are inert. `TBOT_PROTECTIVE_ORDERS_ENABLED` was live on 9/18 14:02–9/21 19:16 and **cannot be reproduced**; this is stated.
- `reconcile()` returns only its own orders, so there is no discovery.
- `dry_run` is **false**: without it `engine.py:1444` skips submission. That is safe because of H5 and H9.

### 3.8 Rates
`TBOT_RATES_AUTOREFRESH=false`. The rate is injected with `set_rates` where the SHA has it, else left at the arm's offline fallback. The value is the session's recorded `solved_rate` median from the book. Both arms get the same value, and a SHA with no injection point is listed.

### 3.9 Pinned per-session operator configuration
- **One frozen file per session, identical for both arms:** `operator_config/<date>.json`.
- **It contains the `TBOT_*` keys in effect at each boot,** from the plist and its dated backups. Before 9/18 14:02 that is `TBOT_DRY_RUN=false`. `TBOT_PROTECTIVE_ORDERS_ENABLED=true` is in until 9/21 19:16. `TBOT_ALLOW_WEBULL` is in from 9/22 09:47 but is forced off in replay.
- **It contains the settings rows** from `config_cache.json`. That is the only surviving version (9/24 15:08); the table is **not versioned**. Rows whose `updated_at` is later than the session are listed as "value at the time unknown".
- **Delivery.** The keys go into the process environment (H2) *and* into the `env` argument. `risk/exits.py:344,368` rebuilds `ExitRules` from `os.environ`. The settings rows go into the arm's scratch `config_cache.json`, and there is no Postgres.
- **The only `TBOT_*` keys in the live `.env` are venue and source switches** (`ALLOW_WEBULL_PAPER`, `ALLOW_MARKETDATA`, `WEBULL_QUOTES`), and the replay forces all three off. The `load_dotenv` ordering change at edd98cd therefore changes nothing in a replay. That is verified by listing key names, not values.
- **`TZ`** is set to the host's zone that day: ET before 9/20, Central after (agent).

### 3.10 Starting state at each session's first boot (point-in-time, identical in both arms)
- **Ledger.** The orchestrator creates a fresh database with each arm's own `connect()` and `migrate()`. It then inserts the live rows stamped before the first boot instant T0, through the column intersection with that arm's schema.
  - The tables are the ones the arm reads during `build()` and boot. They are discovered with a SQLite trace callback on a dry build, never assumed.
  - Columns resolved in place after T0 are reset to unresolved: the `signal_reading` resolution fields and the `shadow_prediction` outcome fields. That is the rule that lessons are point-in-time gated.
  - The 3 simulator-venue phantom fills are **not** seeded, because they never happened. Seeded fills are relabelled `replay`.
  - The seed is hashed, and both arms must show the same hash.
- **Files:**
  - `lessons.json`: the current file filtered to entries whose `at`, `resolved_at` or `entry.at` is before T0. Derived calibration fields are dropped and left to the arm to recompute.
  - `opening_drive.json`: entries dated before D.
  - `drawdown_halt.json`, `losing_streak_halt.json`, `checkpoint.json`: absent, as they are in the live directory.
  - Everything is copied, never linked.
- **Ablation for validation:** the same session with lessons absent. Nothing may adapt below 30 observations; the 9/24 backup holds 26. If the decisions differ, that is itself a finding.
- **Per session, not cumulative.** Each session starts both arms from **live's** book at T0, not from the arm's own previous session. That keeps sessions independent and paired. A cumulative multi-day run is out of scope.

### 3.11 Deliberately not served
- The Webull quote overlay: `quoted_at` is populated on 0% of recorded rows, so it was not live in these sessions.
- The model (F17).
- The Postgres mirror.
- Databento.
- The dashboard server: `build()` and `run_once()` are called directly, never `main()` or `_serve`, so there is no instance lock and no port.

Summary:

| input | where it was recorded | served how | tier | known divergence |
|---|---|---|---|---|
| option book | parquet `option_book` | newest key with `ingest_ts ≤ at`, at `ChainRouter.fetch` | recorded_delayed (9/18: mixed_sources) | F2 staleness; F3 band |
| 5-min / daily bars | **not recorded** | captured_5d → logged_quotes → absent | backfilled / reconstructed | forming bar never served |
| spot, quote | log `spot:` lines | quote object; recorded rotation source | logged | 9/18 has undated lines |
| news | `news_item` first-seen | envelope ≤ `at − cycle` | recorded_first_seen | batch not recorded |
| source health | `source_health_event` (9/19+) | the arm's own record API | recorded / assumed (9/18) | V1 measures it |
| operator config | plist backups, settings cache | frozen JSON per session | pinned | settings not versioned |
| start state | ledger, lessons | point-in-time seed | recorded | lessons derived fields rebuilt |

---

## 4. The two arms

### 4.1 Which code runs
- **OLD = exactly what ran**, segment by segment, with a restart at every recorded boot instant. Each segment is a new process that rebuilds from that arm's own scratch ledger, just as live did.
- SHAs with identical `src` share one export: 93f7ddf through 09cae47 equal 6c82df1, and 47a4ff9 equals 1ff0438.

| session | OLD segments (boot ET → SHA) | notes |
|---|---|---|
| 9/18 | 06:00:16 1ff0438 · 10:40:25 de2377a · 11:03:14 6c82df1 · 11:21:19 6c82df1 ⚠ · 11:35:31, 11:42:00, 11:49:35, 11:59:09, 12:11:52, 12:20:25 ⚠ (src = 6c82df1) · 14:06:42 9805fb1 · 15:45:40 ef27add · 15:59:21 788686e | 13 boots, 6 distinct src trees; mixed sources; log undated |
| 9/21 | 06:00:16 e7c80ca ⚠ · 11:39:09 252d4c5 ⚠ | cleanest session |
| 9/22 | 07:00:14 fddf0f6 ⚠ · 09:47:56 fddf0f6 ⚠ · 13:27:08 ed50297 · 14:49:55 f66ed1b | 07:00–09:47 live ran the simulator (wiring fault); holds 9/21's six calls |
| 9/23 | 07:00:14 1940b0b · 08:00:42 3d91b9e · 08:36:31 32fa71d · 11:13:49 bdfe5db · 14:36:44 af45f07 · 15:02:57 dee1d60 | **negative control only**: frozen book (F20) |
| 9/24 | 07:21:23 e01f53e (host asleep until 09:31) | book from 13:41 only; modules first imported lazily after 12:17 may have loaded newer source |

⚠ marks a boot where a clean working tree cannot be verified. Such a segment runs the committed SHA, is flagged `code_identity: unverified`, and its V-scores are reported separately.

- **NEW = `20b69fe`, with the same boot schedule.** Restarts are part of the environment, not the code, so holding them fixed is what makes the comparison controlled. A secondary NEW run with no restarts is reported beside it, never instead of it, as the cost of restarts.

### 4.2 Building an arm
1. Export each distinct `src` tree into scratch (H1).
2. Make one harness venv (H7).
3. Take one scratch data directory per arm per session. Segments of the same arm and session share it, as live did.
4. **Seam probe (fail closed):** before any replay, the runner imports the arm and checks that every seam in §3 exists with the expected shape: `ChainRouter.fetch`, `ChainSelection` and `ChainAttempt` fields, `dashboard.chain_router`, the two bar clients, the quote client, `spot_rotation.sources`, `engine.fetch_news`, the `SourceHealth` API, `set_rates`, and the `Broker` ABC methods.
   - A missing seam makes the segment INVALID, with the name of the seam. It is never replaced by a guess, and the socket guard makes sure a live client could not quietly stand in.
   - The probe's results form the per-SHA adapter table in the report.

### 4.3 Driving it, cycle by cycle
- The orchestrator runs one arm process per segment and talks to it over JSON lines on a pipe:
  - `BOOT{at, env}`: the runner freezes the clock at `at`, calls `build(env=pinned, broker=ReplayBroker(...))`, installs the seams, then answers `READY{probe}`.
  - `CYCLE{at, inputs}`: `inputs` is everything visible at `at`: book rows, bars, the quote, spot readings, news items and health events. The runner freezes the clock at `at`, calls `run_once(at)`, and answers `RESULT{…}` (§6.1).
  - `FILL?{order}` is sent from inside `ReplayBroker.submit` to the orchestrator, which answers `FILL{…}` (§5).
  - `STOP` ends the segment.
- **Every `inputs` item carries a `visible_at`.** The runner rejects any item with `visible_at > at`; that is the H8 check at the arm end.
- **Everything else runs as live ran it,** inside the arm's own `run_once`: `_record_history`, `_record_refusals`, `_learn` and `_run_lab`. It writes only into scratch.
- **Determinism:** `PYTHONHASHSEED=0` and a seeded `random`. `fetch.py:595` jitter is not reachable. Two runs must produce identical output bytes (V9).

### 4.4 The monotonic-deadline divergence (stated, partly reproduced)
- The arm's `time.monotonic` and `time.perf_counter` are a harness clock that does **not** advance with compute. A replay has no network latency, so without intervention the ingest budget (`engine.py:926-947`, 15 s), the cycle deadline (`:1397`, 30 s) and the discovery floor (`:1140`, 5 s) would never bind. Live, they did: INGEST_SLOW 68, TRUNCATED 16 and DISCOVERY_SKIPPED 13 rows (F14), and 17 truncated RTH cycles on 9/18 (F15).
- **Reproduced:**
  - Where a recorded INGEST_SLOW detail states the chain's duration ("the chain took 21.3s"), the served `ChainRouter.fetch` advances the harness clock by that duration. The arm's own engine then skips news exactly as live did.
  - `time.sleep` advances the harness clock and is counted. It must be 0 on the decision path.
- **Not reproduced:** truncation and discovery skips. Those cycles are listed, excluded from V3 and V5, and counted in the report. Nothing about them is hidden in an average.

---

## 5. The shared pessimistic fill model

- One `FillOracle` in the orchestrator, one configuration, one hash, used by both arms. The config hash is written into every fill record. `test_the_two_arms_were_filled_by_different_models` asserts that it is identical across arms.
- `ReplayBroker.submit(intent, key)` sends the intent to the oracle and returns what the oracle decides, synchronously. Both arms' engines expect a synchronous submit.

**Rules:**
1. **Fill on the next bar, against the market as it was then.** The decision at cycle `at` fills against the first recorded key whose **effective time** is strictly later than `at`.
   - Effective time is `snapshot_ts − assumed_delay_s`, the instant its prices were true; for these rows that equals `ingest_ts − data_age_s` (the `effective_at` definition, `option_book_replay.py:430-480`). It is robust to re-reads, because `data_age_s` is measured at the same read that set `ingest_ts`.
   - Deciding uses only data visible at `at` (§3.2). **Filling uses the market after `at`**, which only data recorded later can show. That future data lives only in the oracle (H8). The arm learns only the fill itself, which live also learned within seconds of submitting.
   - This is the part the exits-only tool had backwards (F19): that tool *decided* on effective time.
2. **Cross the spread.** A buy fills at that key's ask, and only if ask ≤ limit. A sell fills at the bid, and only if bid ≥ limit. Never at the mid, and never better than the touch.
3. **Cap at displayed size.** Size is the ask size for a buy and the bid size for a sell.
   - A `None` size is **unknown, not zero, and not unlimited**. It is capped at 1 contract, which is the stated conservative assumption and the one `SimulatedBroker` makes (F18).
   - It binds on 9/18 (Nasdaq rows have no sizes) and on multi-lot exits (9/22 sold 2 and 3).
4. **Partial fills, and no resting.** The fill is min(qty, size) and the remainder is cancelled. A limit the market does not reach at that key is CANCELLED, not rested, because nothing in either engine re-checks a resting order. Both arms get these IOC semantics, and they are stated.
5. **Fees the paper venue does not charge.** `broker/fees.py` `schedule_for(market_date(filled_at))` with commission and venue fee (`MEASURED_VENUE_FEE_PER_CONTRACT = 0.02`), plus TAF and SEC fees on sells. Never zero.
6. **No usable market.** If there is no key within 3 × `cycle_seconds` of effective time after `at`, or the book ends, the order is CANCELLED `no_market_at_fill`, counted and excluded as DEGRADED, as `_DEGRADED_CYCLE_MULTIPLE` does today.
7. **Provenance.** Every fill carries `tier`, `fill_source`, `decision_source`, `delay_assumption_s` and `oracle_hash`. A trip whose decision and fill come from different sources is `mixed_sources`, and a mixed-source trip is never published as a finding (`PUBLISHABLE_PRICE`, `intraday_exit_replay.py:1665`).

**Sensitivity, reported and not tuned:**
- `delay_assumption_s` is 900 (the recorded value) and 960. The prior review found the error was lowest at 960–970 s (F19 source).
- The size cap is set to 1 contract and to "whole lot".

A result that flips sign across these settings is reported as not robust.

---

## 6. Outputs, the diff, attribution and statistical honesty

### 6.1 Per session and arm (JSONL, one line per cycle, plus a summary)
- `at`, `segment_sha`, `level`, `acting_level`, `market_open`, `news_items`, `clusters`, `chain_contracts`, `candidates`.
- `priced_candidates`: occ, qty, limit, proposer tag from `meta`, allowed, and the failure list as `(rule, detail)`.
- `orders` and fills (§5 provenance), `exits` with the rule reason, `errors` (raw strings).
- `stage_errors`, `tracebacks`, `network_attempts` (must be 0), `sleeps` (must be 0) and `inputs_digest` (the hash of what was served).
- **Session summary:**
  - buy decisions;
  - refusals by rule (below);
  - fills;
  - round trips, paired FIFO per contract with every bought contract its own lot, as in `storage/roundtrips.py:519-748`. The harness keeps its own pairing and cross-checks it against `load_round_trips` in a test;
  - realised net P&L after fees;
  - open positions at 16:15, marked at the effective-time bid, tier `modelled_mark` and **never added to realised**;
  - error counts.

### 6.2 Refusals are compared on rule codes, not labels
- **Risk refusals:** counted by `RiskDecision.failures[].rule`, **R1–R18**, identical in every SHA checked (F11).
- **Everything the engine reports as an error string:** passed through **one harness-owned classifier**, a frozen copy of HEAD's `_refusal_code` (`app.py:3256-3317`), applied identically to both arms. Each arm's own label is kept beside it. Refusal taxonomy has drifted across SHAs, and comparing the arm-specific labels would report a relabelling as a behaviour change.
- **Proposer holds:** the classifier adds `DRIVE_HOLD` ("fired Nm ago…", "the same signal") and `DRIVE_BELOW` ("inside the ±0.30% threshold"), which live filed under NO_CANDIDATE.

### 6.3 The diff
- Cycles are paired by stamp. For each session the report gives:
  - **The first divergence:** the first cycle whose level, priced-candidate set (occ, qty, limit ±$0.01), allowed flags or orders differ, with both arms' inputs digest and state.
  - **The divergence table:** every later difference, tagged `path_dependent` once the books differ. It is never attributed to code on its own.
  - **Totals:** per arm, per R-code, per classifier code and per proposer, with the difference.
- A difference also present when both arms run the same SHA would be a harness defect. V9 and the self-diff (§7) catch that.

### 6.4 Attribution to merged fixes
- **Static:** the rule code, message stem or config key that differs is searched with `git log -S'<stem>' --first-parent 1ff0438..20b69fe`. The commit found is mapped to its `Merge fix <label>` in `docs/audit/MERGE-LEDGER.md`. A pre-audit commit is named as such; there are about 120, not individually verified.
- **Dynamic, only for the at most 3 differences that move P&L most:** a bisection over first-parent merges. The session is replayed up to the divergent cycle with intermediate SHAs, everything else held fixed; about 8 replays each for 257 commits. The first SHA that reproduces NEW's behaviour at that cycle is the answer.
  - A static attribution that bisection contradicts is reported as contradicted.
  - Bisection runs only on sessions that passed validation.

### 6.5 Statistics and the verdict
- **The unit is the round trip, per arm.** Minute-by-minute re-offers of one signal are autocorrelated and are not independent observations.
- **Pairing is by session:** the paired difference uses `paired_difference` (`option_book_replay.py:1802-1829`), with mean, SE, leave-one-out range and whether the sign survives dropping one trip.
- **n is always printed against the floor** (`MIN_SAMPLE = 30`). Below it the verdict is **INSUFFICIENT**, whatever the sign.
- **Exit codes:**

| exit | meaning |
|---|---|
| 0 | validated, n ≥ 30 per arm, single-tier, and NEW is not worse beyond one SE |
| 4 | INSUFFICIENT (expected now) |
| 2 | INVALID: a hard rule was broken, validation failed, or a seam was missing |
| 3 | REGRESSION: structural, see below |

- **REGRESSION (exit 3) means** NEW raises where OLD does not, NEW has a traceback, or NEW opens on the 9/23 frozen book where live and OLD did not.
- **Release gate 10** (TRACKER step 32) reads this exit code. At the current sample, gate 10 can prove "no structural regression and the harness is valid". It cannot prove "trades better". It must print that sentence, not a PASS.

---

## 7. Validating the harness itself (it is trusted only if it reproduces reality)

- **Method.** Run the OLD arm, which is what actually ran, on 9/18, 9/21, 9/22 and 9/24. Compare the output with the recorded ledger and the per-cycle log.
- **Tolerances are pre-registered** in `research/controlled_replay/tolerances.json`. The file is committed before the first validation run, and its hash is written into every report. A change after a run voids the run (`test_the_tolerances_were_changed_after_the_run`).

| id | check | pass |
|---|---|---|
| V1 | level per RTH cycle equals the logged level | ≥ 95% of cycles |
| V2 | `cand N` per cycle equals the logged count | ≥ 90% exact |
| V3 | live buy decisions (`decision` table) matched by a replayed buy on the same contract within ±1 cycle and ±$0.02 of limit; and replayed buys matched by live | recall ≥ 90% and precision ≥ 90% |
| V4 | per-session R-code counts equal live's; classifier-code counts within ±10% | both |
| V5 | live exits (sell fills) matched by a replayed exit decision on the contract within ±1 cycle | ≥ 90% |
| V6 | fill realism against the 40 live Webull fills: model price minus live price, per side | mean ≥ 0 for buys and ≤ 0 for sells (pessimistic), with the per-source delay fit reported |
| V7 | replayed `opening drive ±X% from the open` equals the logged reading | \|Δ\| ≤ 0.02 pp on ≥ 95% of cycles (validates §3.3) |
| V8 | network attempts, sleeps, writes outside scratch, foreign `tbot.__file__` | all 0 |
| V9 | two runs byte-identical; OLD-vs-OLD self-diff empty | both |

- **Pre-declared exclusions.** These are listed in the report, each with a count, and are excluded from V3 and V5 only:
  - 9/22 07:00–09:47, live's simulator-broker period, including the 09:32:41 phantom sells;
  - the unsettled order `d38037d2…` on 9/21 14:17 to 9/22 13:26;
  - truncated and discovery-skipped cycles (§4.4);
  - cycles served no chain because of the F2 staleness rule, when V3 fails only there;
  - the two 9/18 cycles with two keys (§3.2).
- **Fail closed.** A session that fails V1–V5 or V7 is INVALID for comparison. It is reported with its failing checks and excluded from §6.5. If every session fails, the harness exits 2 and the answer to the question is "not measurable from what was recorded". That is a valid result.
- **Negative control:** on 9/23 both arms must open nothing. A frozen book must hold the desk at L2, as it held live.
- **Diagnostic modes, never used for a verdict:** a level-pinned mode that pins the logged level, which separates ladder-input infidelity from decision logic; the GEX override (§3.2); and lessons-absent.

---

## 8. Build plan

**Layout.** A standalone package at the top level, `research/controlled_replay/`. It never imports `tbot` at module import time, because the orchestrator must not be pinned to either arm. The CLI is `scripts/controlled_replay.py`. Tests are in `tests/`. pytest already puts `.` on the path (`pyproject.toml`). The arm runner is copied into scratch per run (H7) and its hash recorded.

**Groups, file-disjoint:**

| group | files | depends on |
|---|---|---|
| G1 inputs | `research/controlled_replay/inputs.py`: cycle clock, book reader with ingest gating and single source, news envelope, log parser (summary, spot, drive, INGEST durations, 9/18 dating), health timeline, bars (captured_5d / logged_quotes), operator config builder, seed-ledger builder | — |
| G2 arm runner | `research/controlled_replay/arm_runner.py`, `seams.py` (per-SHA probe and adapters), `isolation.py` (H2–H5 and H7 guards, clock) | G1 message schema |
| G3 fill model | `research/controlled_replay/fill_oracle.py` (pure), `replay_broker.py` (built inside the arm on the arm's ABC) | — |
| G4 orchestrate and compare | `research/controlled_replay/orchestrate.py` (exports, venv, processes, schedule), `compare.py` (diff, classifier copy, attribution), `report.py`, `scripts/controlled_replay.py` | G1–G3 |
| G5 validation | `research/controlled_replay/validate.py`, `tolerances.json` | G1, G4 |

**Tests, each named after the mistake it catches:**
- **Isolation:**
  - `test_the_replay_loaded_the_live_env_file`
  - `test_the_replay_reached_the_network`
  - `test_an_arm_imported_the_other_arms_code`
  - `test_an_arm_worktree_was_created_inside_the_repo`
  - `test_the_replay_wrote_outside_its_scratch_directory`
  - `test_the_live_ledger_was_opened_writable`
  - `test_an_arm_process_held_data_from_after_its_clock`
- **Point-in-time:**
  - `test_the_replay_served_a_quote_fresher_than_live_saw`
  - `test_a_snapshot_was_served_before_its_ingest_ts`
  - `test_a_first_read_was_inferred_from_a_later_read`
  - `test_the_served_book_lost_its_recorded_data_age`
  - `test_two_sources_were_blended_into_one_served_snapshot`
  - `test_a_news_item_was_served_before_it_was_first_seen`
  - `test_a_bar_was_served_before_it_closed`
  - `test_the_arm_decided_on_the_wall_clock_not_the_replay_clock`
  - `test_the_starting_ledger_carried_an_outcome_resolved_after_the_open`
  - `test_a_phantom_simulator_fill_was_seeded_as_real`
  - `test_the_two_arms_started_from_different_books`
  - `test_the_operator_config_differed_between_arms`
  - `test_the_monotonic_budget_diverged_silently`
- **Fills:**
  - `test_a_replayed_order_filled_on_the_bar_that_decided_it`
  - `test_a_fill_used_a_quote_from_before_the_decision`
  - `test_a_buy_filled_inside_the_spread`
  - `test_an_absent_displayed_size_was_read_as_zero_or_unlimited`
  - `test_the_replay_charged_no_fees`
  - `test_a_limit_the_market_never_reached_was_filled`
  - `test_the_two_arms_were_filled_by_different_models`
  - `test_a_replayed_fill_carried_a_real_venues_name`
- **Outputs and statistics:**
  - `test_a_refusal_was_compared_by_its_arm_specific_label`
  - `test_a_path_dependent_difference_was_attributed_to_code`
  - `test_an_open_position_was_added_to_realised_pnl`
  - `test_a_below_floor_comparison_exited_zero`
  - `test_a_mixed_source_session_was_published_as_a_finding`
- **Validation:**
  - `test_an_unvalidated_session_reached_the_verdict`
  - `test_the_tolerances_were_changed_after_the_run`
  - `test_the_harness_is_not_deterministic`
  - `test_a_missing_seam_was_replaced_by_a_live_client`

**Acceptance criteria, in order:**
1. `ruff check` and the full suite are green. Each regression test is mutation-proven: an independent verifier reinstates the defect and confirms the named test fails (CLAUDE.md, BMAD §2b).
2. The seam probe passes for all 12 distinct `src` trees of the four comparison sessions, the 6 of the 9/23 control, and HEAD. The adapter table is published.
3. **9/21 first**: 2 segments, a dated log, one source. The OLD arm passes V1–V9. Then 9/22, 9/24 (13:41 onward), and 9/18 last, since it is mixed tier with assumed health.
4. On 9/23 both arms open nothing.
5. The OLD-vs-NEW report is produced, with first divergences, attribution and INSUFFICIENT printed against n.
6. An Opus reviewer attacks the comparison, and a verifier re-runs it from clean. Only the verifier's run is evidence.

**Order:** G1, G3 and the G2 isolation guards in parallel (file-disjoint), then G2 seams, then G4, then G5. `app.py` and `engine.py` are **not touched**: the harness adapts to the arms, never the reverse.

---

## 9. Decisions for the operator, and where the rules press

- **D1. Time-critical: the chart capture.** The vendor's 5D series holds five sessions (`bars.py:624-652`: 390 bars, 78 a session). Tonight that is 9/18–9/24. After the next session, 9/18 rolls off, and with it the only same-vendor copy of Friday's bars.
  - A one-time read-only capture of `stockanalysis.com/api/charts/s/tsla/5D/c` plus the daily history, stored under scratch with its fetch time, preserves them.
  - It must first pass the repo's robots.txt and ToS check ("check robots.txt before adding a source"). The code records `/api/` as permitted (`app.py:4373-4376`); re-check it, don't assume it.
  - I did not make this request: this task is read-only. Without it, 9/18 rests on the `logged_quotes` rebuild alone.
- **D2. The settings table is not versioned.** The 9/24 cache is applied to every session for both arms (controlled, but possibly not what ran). Decide whether that is acceptable, or add versioning going forward.
- **D3. Record what this design had to rebuild,** so future sessions are fully replayable. This is TRACKER step 34's list, extended:
  - the five-minute and daily bars as fetched;
  - the consensus spot in a table;
  - the per-cycle news batch;
  - a key's **first** read (a `first_ingest_ts` column);
  - venue health;
  - the git SHA and tree state at boot.
- **D4. Restarts are held equal in both arms** (§4.1). If the operator wants "NEW as it will actually run", the no-restart NEW run is the one to read, and it is reported beside the controlled one.
- **D5. The brief said R1..R16.** The code defines R1..R18 in every SHA checked, so the comparison uses all eighteen.

## 10. Not verified by me

- The Postgres settings table and `config_cache.json` contents. Reading the cache was blocked as credential-bearing, so §3.9 depends on a builder that reads it and redacts secrets.
- Whether the vendor's 5D window really advances intraday and drops the oldest session. The code says this is inferred, not verified (`bars.py:650-652`).
- Every per-SHA seam beyond those in F11. The G2 probe establishes them.
- Whether the harness's per-cycle compute fits a practical run time. The estimate is about 3,000 cycles across both arms, unmeasured.
- The eight possibly-dirty boots, the lazy imports on 9/24, and what triggered the boots with no reflog move (agent findings, not re-derived).

---

## D1 resolved — capture taken 2026-09-24 20:07 ET (00:07:40Z)

- **robots.txt was re-checked first** (saved beside the capture). It still reads `User-agent: * / Disallow: /e/ / Disallow: /p/`, so `/api/` is permitted. These are the same endpoints the live bot reads every cycle (`bars.py:364`, `bars.py:500`).
- **Stored at** `~/.trading-bot/replay_captures/20260925T000740Z/`: `chart_5D.json`, `chart_1D.json`, `history_daily.json`, `robots.txt`, `fetched_at_utc.txt`, `SHA256SUMS`.
- **Measured contents**, parsed with the bot's own `eastern_from_vendor_epoch`:
  - 5D: 390 bars, 78 per session, each starting 09:30, for **9/18, 9/21, 9/22, 9/23 and 9/24**. All five replay sessions are covered by the same vendor that live used.
  - 1D: 389 one-minute bars for 9/24.
  - Daily: 2,513 bars, the latest 9/24 (c 377.94).
- **Tier**: `backfilled_same_vendor`. These are the vendor's bars as served after the close, not the bars live saw mid-session. A forming bar is never served, and the harness must still gate each bar on its close time (§3.3).
- **Still open:** the bot records none of the bars it reads. Every future session has the same gap unless the bot records them. That is filed as a recording fix (release gate 6), so the next replay does not depend on a vendor window.
