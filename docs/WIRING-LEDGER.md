# The wiring ledger — upstream and downstream, line by line

**Subject:** the four blocks merged Sunday 2026-09-20, commit range `4542693..e22b9e9`
(25 files, +3,861 / -234 under `src/`).
**Method:** read-only. Live bot queried at `http://127.0.0.1:8787` (never restarted,
PID unchanged, 72 cycles at the time of writing), `~/.trading-bot/tbot.sqlite3` opened
`mode=ro`, source read at `e22b9e9`, greps and AST walks over `src/ tests/ scripts/`.
**Standard applied:** CLAUDE.md — *"name four things: the writer that produces its input
and the cycle that writer runs on; the reader that consumes its output and where that
reader is visible; what happens to the value across a restart; and, for anything
per-venue, whether the consumer knows which venue is asking."*

Every claim below carries a label: **MEASURED** (I ran it or read it off the live
system), **DOCUMENTED** (the repo says so in code or docs and I confirmed the text),
**INFERRED** (follows from code I read, not observed running), **UNVERIFIED**.

---

## 1. The verdict, in one paragraph

**Everything that can touch money is wired; nothing that is broken can break a trade
today.** The two paths that have ever produced a fill — `opening_drive` (9 of 13) and
`signal_desk` (4 of 13) — read Block E's new `iv_known` flag and Block E's new
`priced_age_s` term end to end, through `quote_age_for` into `OrderIntent.quote_age_s`
and into `r9_quote_freshness`; Block D's ledger join now produces the numbers
`earned_confidence` reads (`net_source` moved from `no_ledger` to `ledger`, MEASURED);
Block C's session-aware staleness changed a real status at the merge cycle
(`cboe_delayed dead -> healthy`, the one CRITICAL source, MEASURED from the log); and
Block A's three NHTSA feeds plus the ported `sec_edgar` wrote their first rows against
live hosts after their own merge (29 and 12 rows, MEASURED). **There is no confirmed
BREAKS_A_TRADE gap.** What is broken is downstream of the money: one guard test that
cannot fail (an endpoint counts as "read" if its path appears in a `//` comment,
MEASURED — 17 of 33 routes survive deleting their own fetch), a second live kill switch
that is served in 18 fields and rendered in zero, a learned-weight map that a restart
repopulates with two source names the code deleted for safety, and roughly 188 of 987
served field-paths with no reader in the page. One latent trap deserves a name before
Monday: `opening_drive_start_min` (16.0) clears Block E's greek-pricing clamp
(`ASSUMED_DELAY_S` 900.0, releasing at 09:45:00 ET exactly) by sixty seconds of config,
nothing in `src/ tests/ scripts/ docs/` couples the two constants, and
`opening_drive_start_min` appears nowhere in `src/tbot/storage/config_table.py` — no
bound, no floor (both MEASURED). Lower it below 15 and the path that makes most of the
money stops proposing in that window with a green build. Finally: the trading half has
not run since the merge — newest `decision` row is 2026-09-18T17:41:47Z, newest
`shadow_prediction` 2026-09-18T18:47:45Z (MEASURED) — so Monday's open is the acceptance
run for `opening_drive`, `signal_desk` and Block D's shadow writer, and for nothing else.

---

## 2. The ledger

Every value the four blocks introduced or changed. `✅` = all four questions answered.
`⚠️` = one question unanswered. `❌` = writer with no reader on any path a human or a
gate can reach.

### Block A — news sources, fetch, health semantics

| # | Value | Writer + cycle | Reader + where visible | Across a restart | Venue-aware? | |
|---|---|---|---|---|---|---|
| A1 | `nhtsa_model_y` / `_model_3` / `_cybertruck` items | `sources.py` specs via the fetch loop; one slot per 900 s shared across the three (host `api.nhtsa.gov`) | `news_item` → `news_cluster_member` → `/api/news` → news panel. MEASURED: 8 / 10 / 11 rows, 29 cluster members | Rows on disk survive. Rotation restarts at member 0 (A6) | n/a (news) | ✅ |
| A2 | `nasdaq_halts` | same loop, `records_in=records_in_feed`, `sparse=True`, `HALT_SYMBOLS={TSLA}` | health row on the page; zero `news_item` rows, which is the correct reading of a day with no TSLA halt. MEASURED: live 200 OK fetch, 0 rows | health state lost; rows n/a | n/a | ✅ |
| A3 | `sec_edgar` ported to `data.sec.gov` | JSON parser, every poll | `news_item` under one key scheme `sec_edgar:urn:tag:sec.gov,2008:accession-number=…`. MEASURED: 52 rows, **zero** accessions carrying two ids — the re-key defect is closed | rows survive; key stable across the port | n/a | ✅ |
| A4 | `SOURCE_RELIABILITY` / `TIER1` minus `fred`, `nhtsa` | module constants | `news.py:557 NewsItem.reliability` via `learned_reliability` | **Shadowed.** The restored calibration reinstalls `fred` 1.0 and `nhtsa` 0.95 into `_LEARNED_RELIABILITY`, which is consulted *before* the code prior (MEASURED, §3.3) | n/a | ⚠️ |
| A5 | `consecutive_unusable` / `unusable_limit` | `SourceHealth.record_success(usable=False)` ← `fetch.py:203`, every poll | `api.py:4044` → `index.html:1904` "Nx empty of N" | **Lost** — in-memory only; the `source_health` table has 8 columns and none of them is this one (MEASURED) | per source | ⚠️ |
| A6 | `_SLOTS_TAKEN` per-host turn | `sources.py:1403`, per poll | `_turn_holder` decides who is asked | Resets to member 0. ~31 min to cover a 3-member host from boot. DOCUMENTED at `docs/MISSING-INPUTS.md` §3.2 as expected | per host | ✅ |
| A7 | `_EMPTY_STREAK` | `sources.py:1261` | the `carried <= 0` branch | Does not survive; its own docstring says so and calls it deliberate (DOCUMENTED) | per source | ✅ |

### Block C — session-aware staleness, the age floor, the ladder

| # | Value | Writer + cycle | Reader + where visible | Across a restart | Venue-aware? | |
|---|---|---|---|---|---|---|
| C1 | `market_calendar.age_at_least_s` | pure function, called per request and per cycle | **two** callers: `web/api.py:55` (header chip + freshness panel) and `data/chain_router.py:40` (`_ceiling_age`). MEASURED: live `age_at_least_s` 197,867 s vs `data_age_s` 900 | recomputed from the calendar; cannot go stale | applies to the chosen snapshot | ✅ |
| C2 | `/api/market.age_at_least_s`, `/api/freshness.book_age_at_least_s` | `_age_at_least_s` (`api.py:3108`), every request | `index.html:960` (chain chip) and `:1829` (freshness panel). MEASURED: chip renders `chain ≥2d (assumed)` class `dead` | request-scoped | single chosen source | ✅ |
| C3 | `effective_staleness_s`, `staleness_basis` | `ops/health.py:285-308`, every poll | `api.py:4038` → `healthRow` `index.html:1893-1913`. MEASURED live: `cboe_delayed` wall 15,059 s / effective 0.0 s / *"market hours only: 0s of the 15,059s elapsed fell inside a session"*, status healthy | lost with the registry (A5) | per source | ✅ |
| C4 | `ChainRouterAttempt.ceiling_age_s` | `chain_router.py:591`, every cycle | `describe()` → `/api/blockers.chain_attempts` → **no page reader** (`grep -c chain_attempts index.html` = 0, MEASURED). The floored *age itself* does reach the page through `ChainSelection.summary()` in `factors['data'].why` | derived per cycle, not persisted | one row per source ✅ | ⚠️ |
| C5 | `beyond_ceiling` / `below_bar` | `chain_router.py:126/234/237/593/652`, every cycle | prose only, via `summary()`. Neither name appears in `web/api.py` or `index.html` (MEASURED) | per cycle | per source | ⚠️ |
| C6 | `/api/market.stale` | `api.py:4102`, every request — `data_age_s > max_chain_staleness_s`, **unfloored** | `index.html:975-977` gates the word *STALE* and the R9 tooltip clause | request-scoped | chosen source | ✅ (see §4.3 — it mirrors R9 correctly, but its name lies) |
| C7 | Capability ladder level | `CapabilityLadder.evaluate`, every cycle | `/api/status.level` → header; **also stamped on every `decision` row** (MEASURED: L3×22, L4×10, none blank) | correctly recomputed from live health (rule 6). The *transition history* (`ops/health.py:521`) is in-memory and lost | n/a | ⚠️ |

### Block D — the learning record, correction at rest, evidence arithmetic

| # | Value | Writer + cycle | Reader + where visible | Across a restart | Venue-aware? | |
|---|---|---|---|---|---|---|
| D1 | `path_performance.{net_source, ledgered, priced}` | `grade_paths` with `LearningLoop(conn=conn)`, per grading cycle | `api.py:4973` → `index.html:2883-2960` (13 fields read, MEASURED). Live: both paths `net_source: "ledger"`, `ledgered` 4 and 8 | `lessons.json` | yes — see D3 | ✅ |
| D2 | `net_correction {key,was,now,source,at}` | `grade_paths` / `restate_path_performance` | **live reader**: `loop.py:954` reads `.key` as the idempotence key at every boot. MEASURED: live `restatement.unchanged = [opening_drive, mean_reversion]` is reachable only through that read. Not drawn — a written decision on the `NOT_DRAWN` allowlist, build-guarded | `lessons.json`; keys `9ddfd806…` / `977f62ef…` stamped `2026-09-20T13:15:34Z` | n/a | ✅ |
| D3 | `venue_recovered`, `venue_disagreed`, `set_aside{,_simulated,_no_fills,_split_venue,_unasked}` | `grade_paths` | `index.html:2887-2897`. MEASURED live: `opening_drive` `venue_recovered` 5, `set_aside` 4 = 1 simulated + 3 no_fills — the simulator trip is held apart, not summed | `lessons.json` | **yes, explicitly** | ✅ |
| D4 | `readiness.tiers` (recorded/webull vs simulated/simulator) | `_readiness_view`, every request | `renderReadiness` `index.html:1709-1773`, incl. `notes` | recomputed | **yes** | ✅ |
| D5 | `restatement {restated, unchanged, …}` | `loop.py:1371 last_restatement`, **once at boot** | `api.py:4984` → `index.html:2971-2990` `#learnrestate` | per-process. The disk key persists so it never re-fires; the *"$710.17 → $228.67"* sentence is only drawn in the process that did it | n/a | ⚠️ (§3.10) |
| D6 | `independent_windows`, `stats_for`, `independent_n`, `independent_rows` | definitions in `learning/evidence.py:44`, `learning/shadow.py:406-538` | **zero callers in `src/`** (MEASURED by grep and an AST reachability walk from `app.build` / `Application.run` / `Engine.tick`). Only `scripts/shadow_report.py` and `scripts/backfill_opening_drive.py` | rows persist; statistics recomputed on demand | no venue column on `shadow_prediction` | ❌ manual |
| D7 | `ResolveSummary.deferred` | `shadow.py:209/345`, every cycle | exactly one reader anywhere: `log.info` at `app.py:1193-1201` | recomputed from `resolved=0` rows | n/a | ❌ log-only |
| D8 | `calibration.source_weights` | `calibration.py:618` seeds the **whole prior map**; persisted to `lessons.json` + `calibration.json` | `loop.py:1423 set_learned_reliability` → `news.learned_reliability`; served `api.py:4966`; **no page reader** (`grep -c source_weights index.html` = 0, MEASURED) | **restores stale names** — §3.3 | n/a | ❌ |
| D9 | `Calibration.refused_sources` / `summary()` | `calibration.py:644`, every recalibration | served as `/api/learning.summary`; `index.html:2772` renders it **only when `adjustments.length`** — and live `adjustments` is `[]`, so the operator sees *"nothing learned yet"* instead (MEASURED) | survives in `as_dict`/`from_dict` | n/a | ❌ gated shut |
| D10 | schema v7 (`resolve_after` in UTC) | `_migrate_v7`, once | return value **used** at `db.py:760`. MEASURED: `schema_version` row 7 at 2026-09-20T13:15:22Z; all 115 `shadow_prediction` rows carry `+00:00`; 0 UNKNOWN remain (110 LOSS / 5 WIN) | on disk | n/a | ✅ |

### Block E — the greek pricing instant, refusals, `iv_known`

| # | Value | Writer + cycle | Reader + where visible | Across a restart | Venue-aware? | |
|---|---|---|---|---|---|---|
| E1 | `greeks_solved_at` (`ChainSnapshot`) | `nasdaq_chain.py:563/691` via `quotes_struck_at`, every chain fetch; `yahoo_chain.py:330` | `chain.py:705 priced_age_s`. MEASURED live: parquet `greeks_solved_at = 2026-09-18 20:00:00+00:00` (Fri 16:00 ET) on a book ingested 02:46Z | recomputed per fetch | **source-conditional by design** — Cboe leaves it `None` because its greeks are the vendor's | ✅ |
| E2 | `priced_age_s` → `quote_age_for` → `OrderIntent.quote_age_s` | derived per snapshot | `risk/rules.py:395 r9_quote_freshness`, via `app.py:2138` (opening_drive), `app.py:2963`, `signal_desk.py:291`. **This is on the money path** | per fetch | per source | ✅ |
| E3 | `iv_known` (live flag) | `nasdaq_chain.py:476/483`, `yahoo_chain.py:163`, `webull_quotes.py:376`, `quote_overlay.py:324` | **four readers on the paths that trade**: `app.py:2178`, `app.py:3005`, `signal_desk.py:331`, `learning/shadow.py:192` — all `quote.iv if quote.iv_known else None`, which is what `attribution.attribute`'s `None` guard needs (MEASURED by grep at HEAD) | per snapshot | per source | ✅ |
| E4 | `iv_known`, `greeks_solved_at` (**parquet columns**) | `option_book.py:391/409`, every compaction | none in `src/` or `scripts/` — and neither do 18 older siblings (`iv`, `vega`, `vega_known`, `volume`, `open_interest`, `gamma`, `quoted_at` …). The archive's stated purpose is a future study (`option_book.py:1-21`, DOCUMENTED) | on disk | row carries `source` | ⚠️ archival by design |
| E5 | `implied_vol` refusals | `compute/greeks.py`, per solve | `/api/confidence.data_accuracy`. MEASURED live: *"greek coverage 100% over the 316 contract(s) inside the tradeable band; the whole 2293-row book is 97%"* — ~69 refusals, **zero inside the band a trade is chosen from** | per solve | per source | ✅ |
| E6 | `resolve_after` compared in Python | `loop.py:215` → `storage/shadow.py:166`, per prediction | `due()` `storage/shadow.py:219` on the index `(resolved, resolve_after)`; `scripts/shadow_report.py` | serialised `loop.py:1211`, restored `loop.py:1354`. 145 live non-null rows | no venue column | ✅ |
| E7 | per-contract `measured_age_s` term | `quote_overlay.apply_overlay` ← `webull_quotes.overlay_from_snapshot` | third term of `quote_age_for` | **inert on this host** — the Webull data source is off for two independent operator-supplied reasons, both already filed in `docs/MISSING-INPUTS.md` §2.2 and §2.3 (MEASURED: `measured_age_contracts` 0, `staleness_is_measured` false) | n/a | records `(quoted_at, ov.source)` ✅ | ⚠️ declared degraded mode |

---

## 3. The gaps, ranked by consequence

### 3.0 BREAKS_A_TRADE — none

**MEASURED.** No gap found in this audit removes, blocks or mis-sizes an order today.
I checked the nearest candidate exhaustively and it does not qualify: see 3.1.
Supporting facts — all 26 fills and all 32 decisions are at or after 09:46:36 ET; the
`rejection` table holds **zero** R9 rows out of 5,026; the dashboard is read-only and
every write method is absent from `web/api.py`; and `opening_drive` at confidence 0.55
still clears `learning_act_threshold` 0.40 at both L4 and L3, with
`path_performance.verdict` still `insufficient` so `earned_confidence` returns the prior
unchanged rather than capping the path.

---

### 3.1 LATENT — one config edit away from stopping the path that makes the money

**Two constants in two files, coupled by arithmetic and by nothing else.**

`ASSUMED_DELAY_S = 900.0` (`src/tbot/data/nasdaq_chain.py:109`) makes
`quotes_struck_at` clamp any Nasdaq book ingested in `[09:30:00, 09:45:00)` ET back to
the previous session close. `priced_age_s` then reads 63,000–63,840 s on a Tuesday and
235,800 s on a Monday, `quote_age_for` takes it as the worse-of, and
`r9_quote_freshness` refuses it against `max_chain_staleness_s = 1200`. The clamp
releases at **09:45:00 exactly**. `opening_drive_start_min = 16.0`
(`src/tbot/config.py:613`, sole reader `src/tbot/compute/opening_drive.py:620`) opens the
drive at 09:46. **Sixty seconds of config is the whole margin.** (MEASURED — I ran
`quotes_struck_at` over a Monday-open grid in the repo venv.)

Why it is latent and not live:

- **MEASURED** — `grep -rn opening_drive_start_min src/ tests/ scripts/ docs/` returns
  exactly two hits: the default and its reader. No test, no doc, no comment names the
  relationship to `ASSUMED_DELAY_S`.
- **MEASURED** — `grep -n opening_drive_start_min src/tbot/storage/config_table.py`
  returns **nothing**: no `BOUNDS` entry, no floor, no range check on a knob the settings
  overlay applies at `app.py:3122`.
- **MEASURED** — the refusal is *source-conditional*, not universal: Cboe leaves
  `greeks_solved_at` `None` so `priced_age_s` is `None` and R9 falls back to
  `data_age_s` (~900–964 s) and passes. In that window across 5 recorded sessions, Cboe
  won 23 snapshots and Nasdaq 20.
- **MEASURED** — the drive would not *stop*: `app.py:2186 _note_opening_drive` records
  the day's fire only on a fill (*"A risk rejection is not a fire"*), so refused early
  proposals burn no budget, and `opening_drive_end_min = 360.0` on the live paper
  profile leaves the window open to 15:30.
- **MEASURED** — zero historical damage: the earliest decision ever recorded is
  09:46:36 ET; measured operating margin on the four first-of-day decisions was
  97–149 s, not 60 s, because the chain is fetched inside the deciding cycle.
- **DOCUMENTED** — the consequence is already stated in `quotes_struck_at`'s and
  `quote_age_for`'s docstrings, and asserted by
  `tests/test_the_book_was_priced_at_the_instant_it_arrived.py:613-614`. The clamp's
  direction is correct and conservative; it is the *coupling* that is unnamed.

**Also unguarded:** `signal_desk` has no start gate at all
(`src/tbot/compute/signal_desk.py`, called unconditionally at `src/tbot/app.py:2660`)
and its RSI/MACD signals are reachable at 09:31 because the chart series spans the prior
session. It has proposed inside 09:30–09:45 zero times in five sessions (MEASURED — its
only four decisions are 10:12–10:18 on 2026-09-18), so nothing is broken; nothing
prevents it either.

**The fix the repo's own standard asks for:** a test named after the mistake — assert
`opening_drive_start_min * 60 >= ASSUMED_DELAY_S`, or build an intent from a snapshot
ingested at `session.open + opening_drive_start_min` and assert it passes
`r9_quote_freshness` — plus a `BOUNDS` floor of 15.0 so a settings row cannot reach
below it. Today this coupling exists only in measurement, nowhere in the code.

---

### 3.2 CORRUPTS_EVIDENCE — the guard test that cannot fail

`tests/test_dashboard_render.py:420-445` —
`test_every_endpoint_the_api_serves_has_a_reader_in_the_page` — asserts
`path not in script_source()` against the **raw** script. Two holes, both MEASURED:

1. **A `//` comment satisfies it.** I simulated deleting every `get("/api/…")` call from
   the served script: **17 of 33 routes still pass** — blockers, cycles, drawdown,
   features, lab, learning, market, news, news_to_trade, pnl, precedent, protection,
   refusals, router, signals, status, webull. After also stripping comments, 5 still
   survive on error strings alone, e.g. `index.html:2296`
   *"/api/drawdown did not answer. Nothing here is current."* The other 12 survive purely
   from comments such as `index.html:2420`
   *"// /api/signals, /api/precedent and /api/refusals were served on every request"*.
2. **It is route-level, not field-level.** It says nothing about the 188 unread fields in
   §4.

The comment trap was already fixed *next door*: `_served_keys` in
`tests/test_the_page_tells_the_same_story_as_the_gates.py:34-56` imports
`_without_comments` and applies it, and `tests/test_dashboard_render.py:37-44` documents
exactly why (DOCUMENTED). That fix was not carried into the endpoint guard.

This is the highest-value item in the whole audit, because it is the guard the repository
wrote to prevent every other item in §4 — and it is the one thing here that lets a real
defect ship green.

**Fix:** assert the path appears inside a `get("…")` call in
`_without_comments(script_source())`, then extend the same guard from endpoints to
response fields against the live response shape.

---

### 3.3 CORRUPTS_EVIDENCE (shown, not computed) — the restored weight map carries two dead names and is missing the three live ones

**MEASURED, on the running process.** `/api/learning.source_weights` returns 31 keys
including `fred` and `nhtsa`, and **not** `nhtsa_model_y`, `nhtsa_model_3`,
`nhtsa_cybertruck` — the three feeds Block A actually wired. `fred` and `nhtsa` were
removed from `SOURCE_RELIABILITY` and `TIER1` today precisely because they name no
fetcher; `LearningLoop.load` → `_restore_calibration` (`loop.py:1362/1422-1423`)
reinstalls them into `news._LEARNED_RELIABILITY` from `lessons.json` at every boot.
Startup log, both runs today: *"restored 2 learned source weight(s) from the last run"*.

**Scoring is not harmed, and this is the honest part of the finding:**

- **MEASURED** — `TIER1` is a module frozenset and is untouched by the restore
  (`'fred' in news.TIER1` is `False` after replaying the restore), so the short-circuit
  that made `fred` dangerous is gone for good.
- **MEASURED** — no spec emits `fred` or bare `nhtsa` (`sources.py:1525` calls
  `spec.parser(body, spec.name)`), and the live store holds **0 rows** for either name
  out of 25,537. Two dead keys in a dict.
- **MEASURED** — `learned_reliability` falls back to
  `SOURCE_RELIABILITY.get(source, 0.30)`, which returns the correct 0.95 for each of the
  three real NHTSA names.
- **INFERRED** — `calibration.py:618` re-seeds `source_weights` from
  `dict(SOURCE_RELIABILITY)` on the next resolved lesson, so it self-heals.

**What is genuinely wrong** is the CLAUDE.md restart question, which was never asked of
this value: a restart installs a map the code no longer knows, and the operator is shown
it. Second, `news.py:91`'s docstring — *"Empty until a source clears the sample floor"* —
is false in the live process, because `recalibrate` seeds the "learned" store with the
full prior dict (31 entries of which **0** came from evidence; live `adjustments` is
`[]`).

**Fix:** store only learned *deltas*; have `load()` prune stored keys absent from
`SOURCE_RELIABILITY` and log the pruning; and guard it with a test asserting that every
key `set_learned_reliability` installs which differs from the prior is backed by an
`Adjustment` — which would have failed today.

---

### 3.4 CORRUPTS_EVIDENCE (latent) — `chain_summary.atm_iv` has no marker separating pre-merge drift from post-merge truth

**MEASURED.** Before the merge the column drifted on a frozen book: 64 consecutive
snapshots of an identical 2,293-contract Nasdaq book over a shut market produced 64
distinct, strictly increasing values, 0.39850 → 0.42118 (0.37248 → 0.42118 across the
full 37-hour weekend), because greeks were solved at the arrival instant while
time-to-expiry shrank against unchanged prices. Since 13:15Z it is flat at
0.36960/0.36962 and matches Friday's 20:15–20:59Z close band of 0.36902–0.36971. Block E
fixed it (commit `b4b4faf`).

The residual: `chain_summary` has **no** `greeks_solved_at` equivalent, so a row written
at 13:00Z and a row written at 13:15Z are not distinguishable, and 1.5 M Nasdaq contract
rows on disk were solved at the arrival instant. That is a live instance of *"Data
provenance travels with every result and tiers are never blended."*

**Why it is low urgency (and not inflated here): UNVERIFIED that anything would blend
them, because nothing in `src/` reads the column at all.** `grep -rn "FROM chain_summary"
src/ scripts/ tests/` finds, in `src/`, only the v3 migration's own copy. It is
write-only history plus a Postgres mirror — which is the *point* of a history table, and
`history.py`'s docstring says so (DOCUMENTED).

---

### 3.5 REPORTING_ONLY, ranked — the operator-visible gaps

Ranked by how much an operator would miss if it mattered.

**1. The second kill switch is invisible.** `/api/drawdown` serves `consecutive_losses`
as an 18-field object — MEASURED live: `acknowledged_days, armed, armed_at, armed_state,
breached, clear_command, cleared_at, cleared_by, day_threshold_dollars, days, float,
fraction, latched, path, reason, required, total_fraction, total_lost, traded_days`.
`grep -c consecutive_losses src/tbot/web/static/index.html` = **0**. `renderDrawdown`
(`index.html:2288-2367`, read line by line) branches only on the *top-level*
`d.latched/d.armed/d.breached`. The latch is live on the engine side — `app.py:4145`
iterates `("consecutive losing days", losing_streak)` and `app.py:4460` calls
`losing_streak(app.engine.portfolio, cfg)` (MEASURED). **If the streak halt armed, the
page would print "Not halted" while the bot refused every new position.** Two tests
assert the API serves the block (`tests/test_losing_streak.py:1025,1045`); none asserts a
reader. This is the single most consequential unread field on the surface.

**2. `nasdaq_halts` renders a permanent false alarm.** MEASURED live: `consecutive_unusable`
**47**, `unusable_limit` 3, `status` healthy, `sparse` true. `index.html:1904-1906` draws
that as "47x empty of 3" in class `warn`. The limit is never applied to a sparse source —
the guard at `ops/health.py:374` sits inside `if not self.sparse` — so a feed that is
empty by design is drawn permanently over a limit that does not bind it, beside a green
status. Two docstrings also contradict each other about who the counter is for:
`sources.py` `EMPTY_BODY_TOLERANCE` says *"The counter exists for the `sparse=True`
feeds"*; `health.py:143-175` says *"Counted for every source; it decides the status of
none that is `sparse`"*. The live row settles it: `health.py` is right, the `sources.py`
sentence is wrong (MEASURED).

**3. The gamma flip point is served and drawn nowhere.** MEASURED live: `gex.flip`
357.73 against a spot of 364.37 — the level that decides the *sign* of the regime — and
`grep -c flip index.html` = 0. `gex.net` / `call` / `put` (+137.05 M / +621.68 M /
−484.63 M) also have no direct reader, though their sign reaches the page through the
per-expiry `net_gex` column at `index.html:2624`. The two walls **are** rendered, as the
watchlist `target` column (`index.html:609`; live `call_wall` 370.0 on 20 rows) — just
never labelled as gamma walls. The provenance line (`spot_used`, `basis`, `coverage`,
`vendor_iv`, `fitted_iv`, `oi_asof`, `is_floor`, `assumptions`) is fully wired at
`index.html:2696-2705`.

**4. `gamma_factor` is on the trading path and reaches no endpoint.**
`compute/decision.py:371 _gamma_factor` returns `GAMMA_DAMPED_FACTOR` with the reason
*"positive gamma (X% above the flip at $Y): dealers dampen moves…"*, called at
`decision.py:677`, stored as `Conviction.gamma_factor` (`decision.py:730`), wired from
`app.py:2854`. `grep gamma_factor src/tbot/web/api.py` returns **zero** (MEASURED). A
multiplier actively damping conviction on the path the bot trades from is invisible to
the operator. Of the reporting-only items, this is the one closest to the money.

**5. The hard constraints and per-contract costs are served and never rendered.**
MEASURED live `/api/contracts.limits` = `{delta_min 0.08, delta_max 0.65, min_premium 0.5,
max_spread_fraction 0.05, min_open_interest 200, max_dte 45, cap 248.48, threshold 0.4,
dry_run false, may_open false}`. `buyLegend` (`index.html:1774`) reads `threshold`,
`dry_run`, `may_open` — and nothing else. `grep -c spread_fraction index.html` = 0; all
nine `friction` hits are `acct.friction_today`/`acct.friction_budget`, never
`ct.week[].friction`. House rule 4 and *"Rank only what you can buy"* both live on these
numbers.

**6. The Postgres mirror's entire health surface is unrendered.** `grep -c mirror
index.html` = **0** (MEASURED). `renderResilience` (`index.html:1156-1176`) draws five
top-level fields; the 24-field `mirror` object — `pending`, `dropped`,
`failed_connects`, `last_error`, `retry_in_s`, `behind_rows`, per-table `behind`,
`unkeyed` — is never touched. Rule 6 makes the mirror secondary, which is why this is
reporting only; a mirror silently dropping rows is still exactly what must be visible.

**7. The learning summary is gated shut in the only state it has ever occupied.**
`index.html:2772` renders `lr.summary` only when `lr.adjustments.length`. Live
`adjustments` is `[]`, so the else branch prints *"nothing learned yet · thresholds adapt
once 30 outcomes exist"* — while the server's own summary reads: *"no adjustments yet: 16
observations, all thresholds at their priors; 2 name(s) reached the source bucket that
are not sources and were refused (opening_drive, signal_desk)"* (MEASURED, both strings
verbatim from the live payload). The operator is told the only obstacle is sample size,
when in fact 16 of 16 source observations were structurally invalid names. The upstream
wrong-names defect is real but is five days old (`bd8a1f5`), documented at
`calibration.py:645-670`, guarded by `tests/test_learning_final.py:121`, and not yet
binding since `MIN_SOURCE_SAMPLE = 30` > 16 on its own.

**8. The shadow record's statistics are operator-script-only.** `stats_for`,
`independent_n`, `independent_rows`, `independent_windows` and `load_shadow_predictions`
have **zero callers in `src/`** (MEASURED by grep and AST walk). The record itself is
read back in-process every cycle — `pending_predictions` → `resolve_due` →
`app.py:1187`, proved by all 115 rows being `resolved=1` with exit provenance — so this
is *manual*, not dead. And it is a **documented deferral**: `docs/VALIDATION-end-to-end.md:841`
explicitly forbids building `/api/shadow` on the current `independent_n` until the
deflated count approaches 30, which live is 4 (`opening_drive`) and 1
(`mean_reversion`). The absence of the panel is the rule being followed.

**9. `ResolveSummary.deferred` has one reader and it is a log line.** `app.py:1193-1201`.
MEASURED: zero occurrences of *"held pending"* in 383,514 log lines — and that says
nothing, because all 115 rows are resolved and `resolve_due` has taken its early return
on every cycle since the merge. I forced the branch against the real parquet book and it
returns `deferred=1` correctly, so it is unexercised, not dead. Given this repo's history
of a stage that *"records rather than raises"* hiding 44 cycles of silent failure, a
deferral storm visible only in a log is worth a counter on an existing payload.

**10. `ceiling_age_s` / `chain_attempts` — the per-source comparison is unreadable on the
page.** MEASURED live: `chain_attempts` carries *"nasdaq_chain: … 54.8h old — past the
freshness ceiling, not priced from (calendar floor; the source claimed 15m)"* and
*"cboe_delayed: … (calendar floor; the source claimed 239m)"*, and
`grep -c chain_attempts index.html` = 0. The *conclusion* does reach the page — live
`/api/blockers factors['data'].why` reads *"using nasdaq_chain at 71% quality — BUT its
book is 54.8h old, past the 20-minute ceiling, so no source is fresh enough to open on"*,
rendered at `index.html:712-734`. What is lost is per-source: how much of each source's
age was calendar floor versus vendor claim. Pre-existing since the initial commit
`d02bef2` (MEASURED by `git log -S`), already ranked first for wiring at
`docs/VALIDATION-end-to-end.md:796`. One line in the blockers panel — `describe()` already
returns a formatted English sentence.

**11. `net_correction.at` is nowhere on the page in the steady state.** The `restated`
report is per-process; after the restart that follows a correction it is empty and the
page falls through to *"nothing to restate"* while the disk row still records
`was=710.17, at=2026-09-20T13:15:34Z` (MEASURED — live payload and `lessons.json` agree).
`net_discredited` is deliberately never drawn (`index.html:2916`), which is correct: do
not republish a withdrawn figure.

**12. Ten schema tables are dead schema.** `capability_event`, `flow_interval`,
`heartbeat`, `model_call`, `position`, `quota_ledger`, `reflection`,
`source_reliability`, `strategy`, `strategy_version` — MEASURED: zero `INSERT` in `src/`,
**zero readers anywhere**, 0 rows live. Because nothing reads them they corrupt no
evidence; the remedy is a decision (drop or write), not a bug fix. Each subsystem they
appear to strand is in fact wired elsewhere: reflections persist to `lessons.json`
(`loop.py:1132`, restored `app.py:4038`, 16 resolved — the CLAUDE.md *"the reflection log
had no writer"* defect is **fixed**); the capability level persists on every `decision`
row (L3×22, L4×10) and rule 5's degraded-period exclusion reads *that*, not
`capability_event`; source weights come from `Calibration`. The one true residue is that
`CapabilityLadder.history` is in-memory, so the *reason* and *time* of a level transition
are lost across a restart for any period that produced no decision row — already an open
item at `docs/MISSING-block-c-staleness-health-dashboard.md:110`.
(`market_session` is 0 rows correctly: `record_exchange_session` is called from
`app.py:894` and returns `False` on a closed day. Re-check after Monday's open.)

**13. Documentation that the live system contradicts.** Two items, both MEASURED:
- `src/tbot/data/chain.py:698-701` says `priced_age_s` *"does not move `data_age_s`
  itself, so **the router's own ceiling**, the dashboard's 'chain N ago' and
  `assess_data`'s staleness penalty still read the declared 900."* The router's ceiling
  reads the **floor** — `chain_router.py:679 _ceiling_age` returns
  `market_calendar.age_at_least_s`, and the live blockers sentence says 54.8h, not 900 s.
  The rest of the sentence holds (`/api/confidence`: `staleness_s` 900.0,
  `staleness_is_measured` false). Drop *"the router's own ceiling"* from the list.
- `src/tbot/data/chain_router.py:684-686` (`_ceiling_age`) asserts in the present tense
  that the floored age *"is the same number `risk.rules.r9_quote_freshness` … read"*.
  `grep -n age_at_least_s src/tbot/risk/rules.py` returns **nothing**. The divergence is
  disclosed correctly two frames up in `max_age_s` and is bidirectionally tripwired by
  `tests/test_the_ceiling_and_the_gate_read_one_age.py::test_the_ceiling_does_not_claim_a_mirror_that_r9_has_not_got`
  — which inspects `max_age_s`'s docstring only, so this one sentence sits outside the
  guard. A one-clause edit.

**14. Small unread fields, for completeness (all MEASURED).** `/api/account.float_cash`,
`fee_basis.venue_fee_per_contract`; `/api/protection.armed_key`;
`/api/freshness.{fill_basis, independent_quote, largest_divergence_dollars}`;
`/api/confidence bands[].{delta_min, delta_max, prior_floor, size_multiplier}`;
`/api/cycles [].{elapsed_s, news_items, top_confidence, truncated}`;
`/api/features.{derived, states, features[].evidence}`;
`/api/router.{free_available, paid_available, paid_enabled, spend_today, spend_ceiling,
usable_models, demoted}`; `/api/news` 21 paths including every cluster's `first_seen`,
`reasons`, `extra_headlines`, `is_social_only`, `confidence_after_ceiling` and the
top-level `confidence_ceiling`; `/api/watchlist watches[].{probability_to_expiry,
probability_horizon_hours, days_to_half, decay_note, vol_note}`; `/api/lab` 16 paths
including `books[].{hypothesis, gates, hold_hours, max_cost_per_contract, provenance}`;
`/api/pnl.{losses, week_starts}` (`grep -c losses index.html` = 0 against
`grep -c wins` = 4); `/api/webull.halt_basis`; `/api/trades` per-leg `entry_venue` /
`exit_venue` (not a defect — `venue` is a **lossless** encoding, `roundtrips.py:152-156`
returns `"entry->exit"` when the halves disagree, and `/api/webull` renders both legs
plus a *"only one half of this trade executed here"* warning, guarded by
`tests/test_webull_panel.py:405-428`).

---

## 4. The UI

### 4.1 Served with no reader

**MEASURED, against the live service.** 188 of 987 served field-paths have no reader
anywhere in the dashboard script. Method: walk every live payload for all 33 `/api`
routes, collapse genuine dynamic maps (why-sentences, `source_weights`, `repriced`,
`codes`, `outcomes`, `mirror.behind/keys/unkeyed`) to a single path, then grep the
**comment-stripped** script for each leaf. Counting every dynamic map key as a field
gives 294 of 1,106.

**188 is a floor, not a ceiling.** The check credits a field as read if its bare leaf
name appears anywhere, so `gex.net`, `gex.call` and `gex.put` score as "read" only
because the words *net*, *call* and *put* appear in the P&L and news panels — they are
rendered nowhere. Four of the 188 are false positives in the other direction
(`why_bought.factors.*` and `why_bought.greeks.*` are rendered generically via
`Object.entries` at `index.html:1310-1314`).

Per-endpoint unread counts: learning 22, news 21, lab 16, trades 15, contracts 14,
resilience 13, market 12, pnl 9, watchlist 8, drawdown 7, webull 7, blockers 7, router 7,
confidence 4, cycles 4, status 3, freshness 3, features 3, account 2, quote 2, signals 2,
and one each for forecast, closed, potential, protection, news_to_trade, refusals.

**Two endpoints came back clean with zero unread keys: `/api/health` and
`/api/news_to_trade`.** Block C's dashboard wiring is complete.

### 4.2 Read but never sent

**Exactly one genuine case, MEASURED.** `index.html:2998-2999` branches on
`bl.current_factor_value`, a key no code in this repository emits (zero occurrences
outside those two lines; absent from the 16 keys `/api/blockers` returns live).

It is **dead code, not a live defect**: `undefined != null` is `false`, so the branch can
never be taken, and the fallback — `bl.current_best` against `bl.threshold` — is the
*correct* comparison, because `threshold` gates the product, not any single factor. The
never-taken branch would have printed the binding factor's own value against a
product-level bar (live: news 0.147 against 0.4, when news in fact needs 0.567 given
flow × chart × data = 0.706). Two lines to delete; the only real nit is that the fallback
interpolates raw decimals where `reachLine()` (`index.html:672/694`) renders the same two
fields through `factorPct()` as *"Best contract sits at 10%. It trades at 40%."*

A full reverse pass binding each payload variable and each renderer parameter to its
endpoint's live keys produced **no other mismatch**. Every other candidate — `fc.why`,
`lr.note`, `d.move`, `d.fires`, `d.direction`, `d.in_window`, `d.bar_age_s`, `w.note`,
`d.at` — is a field the endpoint legitimately serves on its `available:false` branch,
confirmed by reading each route.

### 4.3 Does the page tell the truth about a 54-hour-old book, right now?

**Yes in three places, no in four. A careful operator would get the truth; a glancing one
would read the biggest number on the screen and be wrong.**

**Truthful (MEASURED, by evaluating the served helpers under `node` against the live
payloads):**

- **Chain chip** — `chainChip` returns `{text: "chain ≥2d (assumed)", cls: "dead", title:
  "age assumed: this feed publishes none, so 15m of vendor delay is assumed rather than
  measured — the market has been shut since the last close, so this book cannot be
  younger than 2d; the vendor still claims 15m"}`. Red, two days, the vendor's competing
  claim, and the reason.
- **Freshness panel** — `freshSummary` returns *"option book — at least 2d old (floored
  by the exchange calendar; the feed claims 15m)"*.
- **Blockers panel, in English** — live `factors['data'].why`: *"using nasdaq_chain at
  71% quality — BUT its book is 54.8h old, past the 20-minute ceiling, so no source is
  fresh enough to open on"*, rendered at `index.html:712-734` and again from
  `/api/news_to_trade` at `index.html:891`.

**Misleading (all MEASURED):**

1. **The header's largest number.** Live `/api/market`: `realtime_spot` 366.19,
   `realtime_sources ["pyth"]`, `realtime_age_s` 97.2 — beside a chain underlying of
   364.3658 with `age_at_least_s` 197,867 s. `index.html:2495-2503` calls
   `chip($("c-spot"), "TSLA " + money(366.19) + " · live")` with **no third argument**, so
   no colour class, no age, and **no `market_open` check at all** — the age survives only
   in a hover title. Friday's close per `/api/freshness.underlying_last` is 364.27, so the
   header shows a number nearly two dollars from the last tradable print, labelled
   *"live"*. The `else` branch immediately below **does** carry the ≥age treatment; only
   the realtime branch does not. This is the first thing that would mislead a human, and
   it sits two chips from the one that tells the truth.
2. **`/api/market.stale` is `false` about a 54.8-hour book.** Live: `data_age_s` 900.0,
   `age_at_least_s` 197,867.4, `stale` false. In fairness this field is *correct against
   the question it answers* — `r9_quote_freshness` (`risk/rules.py:397`) genuinely gates
   on the unfloored `quote_age_s`, and `grep age_at_least_s src/tbot/risk/rules.py`
   returns nothing — so the browser correctly withholds the word STALE and the
   `max_chain_staleness_s` tooltip clause, and a test
   (`test_the_chain_chip_shows_the_floor_and_not_the_vendors_fifteen_minutes`) pins that
   shape deliberately. The defect is the **name**: a field called `stale` that means
   "past R9's bound" should be called `past_r9_bound`. No non-browser consumer exists
   (repo-wide grep for `api/market` hits only `tests/` and `docs/`), so nobody is
   currently misled by it.
3. **"TSLA actually $364.27" renders as a live print.** `index.html:1841`:
   `const delayed = f.underlying_last_is_realtime === false;`. Live the value is **null**
   — unknown — so `freshSummary` emits `<dd class="">$364.27</dd>`: no delay mark, no
   colour. Unknown drawn as the optimistic case is house rule 2 inverted. One character:
   `=== false` → `!== true`, with separate wording for measured-delayed vs unknown.
4. **The freshness panel paints the same fact amber that the chip paints red.**
   `index.html:1867`: `<dd class="${secs>=600?"warn":""}">`. Same fact, two severities,
   one page.

**Related, smaller:** the "updated" chip prints the browser's own clock
(`index.html:2459`, `new Date().toLocaleTimeString()`) while the bot's real cycle time is
served and unread (`/api/status.view.cycle_at` / `captured_at`; `renderViewChip` hides
itself entirely when the parts agree). The `c-live` chip does cover a frozen bot via
`heartbeat_age_s`, which is why this is cosmetic rather than dangerous.

---

## 5. What is proven wired — with the evidence, not an assertion

### 5.1 The read-only guarantee holds, and its test covers the whole surface

**MEASURED.** All 34 `/api` routes plus `/` are GET (or GET+HEAD); zero
POST/PUT/PATCH/DELETE; no `WebSocketRoute` among the route kinds. `src/tbot/web/api.py`
contains zero `INSERT`, `UPDATE`, `DELETE FROM`, `commit()`, `mkdir` or `submit_order`,
and no `state.<attr> =` assignment anywhere in the handler region (3190–5320).
`tests/test_web.py:48` loops every route and asserts no write method; `:56` counts route
*kinds* so a websocket cannot slip past a methods-only check;
`tests/test_end_to_end.py:278` asserts `methods <= {GET,HEAD,OPTIONS}` and that
`POST /api/status` returns 404/405.

### 5.2 The greek pricing instant — the merge's biggest win, and it lands on the money

**MEASURED, reproduced independently.** `priced_at = quotes_struck_at(ingest_ts)` at
`nasdaq_chain.py:563`, in the parser's executed path. Live parquet `greeks_solved_at =
2026-09-18 20:00:00+00:00` (Fri 16:00 ET) on a book ingested 2026-09-21T02:46Z. Against
the recorded Cboe book (`part-cboe_delayed-2026-09-20T01-47-15`, 539 rows), 321 shared
contracts in the 1–45 DTE / |delta| 0.08–0.65 band:

| | median \|IV divergence\| | p90 | vega as % of vendor |
|---|---|---|---|
| pre-merge 12:45Z | 0.0281 | 0.0775 | 93.1 % |
| pre-merge 13:00Z | 0.0281 | 0.0775 | 93.1 % |
| **post-merge 13:15Z** | **0.0013** | **0.0042** | **99.34 %** |
| now, 13 h later | 0.0013 | 0.0042 | 99.35 % |

`chain_summary.atm_iv` drifted 0.4028 → 0.4212 across the weekend pre-merge and has been
frozen at 0.36959 on every snapshot since 13:15Z. These are the greeks both trading paths
price from.

### 5.3 Session-aware staleness changed a real status at the merge cycle

**MEASURED.** Log line 380,730: `2026-09-20 09:15:47 ET INFO source health: cboe_delayed
dead -> healthy` — first cycle of the post-merge process, on the one **CRITICAL** source
(a dead critical source routes the ladder to L2_DEFENSIVE, `may_open` False,
`size_multiplier` 0.0). Live right now, recomputing the counterfactual from `/api/health`:
two sources' verdicts differ between wall clock and effective clock — `cboe_delayed`
(wall 15,059 s vs a 900 s cadence = dead → effective 0 s = healthy) and `marketwatch`.
`staleness_basis` and `effective_staleness_s` are both served and both read.

### 5.4 The age floor, end to end

**MEASURED.** One definition (`market_calendar.age_at_least_s`), two importers
(`web/api.py:55`, `data/chain_router.py:40`). Live `/api/market.age_at_least_s` 197,867 s
vs `data_age_s` 900; `/api/freshness.book_age_at_least_s` 197,889 s vs `book_age_s` 900 —
agreeing to ~22 seconds. Both page readers prefer the floor over the 900 constant and both
name the basis. Recomputed from the calendar every request, so it cannot go stale.

### 5.5 Block A's sources fetch, and their rows prove it

**MEASURED.** `source_health_event` *"first observation → healthy"* for `nhtsa_model_y`
13:15:34Z, `nhtsa_cybertruck` 13:30:37Z, `nhtsa_model_3` 13:45:39Z — all after Block A's
13:07:16Z merge. `news_item`: 8 / 11 / 10 rows under keys like `nhtsa:24V051000`, plus 29
`news_cluster_member` rows, so they reach clustering. The rotation is still turning in the
current process: model_y 21:46:10 ET, cybertruck 22:01:11, model_3 22:16:12 — one host,
one slot, each of three getting a turn. `nasdaq_halts`: live fetch
`GET …feed=tradehalts "HTTP/1.1 200 OK"` at 22:20:10 ET with **0** rows, which is the
correct reading. `sec_edgar`: 52 rows, one key scheme, **zero** duplicate accessions;
40 rows pre-port Atom (18 Sep) and 12 post-port JSON (20 Sep, `ts_kind='accepted'`).

### 5.6 Schema v7 and the shadow repair

**MEASURED.** `schema_version` row 7 at 2026-09-20T13:15:22.884Z. Log: *"schema v7: shadow
predictions: 9 row(s) restamped in UTC, 7 UNKNOWN verdict(s) withdrawn because they were
reached before the snapshot they needed existed."* All 115 rows now carry `+00:00`; zero
naive, zero non-UTC; zero UNKNOWN remain (110 LOSS / 5 WIN). The 7 reopened rows are
ids 3–9, all re-resolved against the recorded book. The migration's return value is
**used** at `db.py:760`, not discarded.

### 5.7 The ledger join, and correction at rest that does not re-fire

**MEASURED.** Startup log: *"path 'opening_drive' restated from the ledger: net −56.32 →
−59.64 (ledger), n 3 → 8, key 977f62ef53e793a6"* and *"path 'mean_reversion' … 710.17 →
228.67 (ledger), n 4 → 4, key 9ddfd8060e9b165a"*. Live `path_performance` now reports
`net_source: "ledger"` (was `no_ledger`), `venue_recovered` 5, `set_aside` 4 = 1 simulated
+ 3 no_fills. `lessons.json` holds 228.67 with 710.17 retained only as `net_discredited`
provenance. On the **current** run there are no restatement log lines and
`restatement.restated` is `[]` with `unchanged: [opening_drive, mean_reversion]` — so the
fix survives a restart without re-firing, and `f08532e`'s defect (*the API stopped serving
$710.17; the file never stopped saying it*) is closed.

### 5.8 `iv_known` on the paths that trade

**MEASURED at HEAD.** Five writers and no reader before (`5ef2444`); now read at
`app.py:2178`, `app.py:3005`, `signal_desk.py:331` and `learning/shadow.py:192`, all as
`quote.iv if quote.iv_known else None`, which is what `attribution.attribute`'s `None`
guard needs — guarded by a structural test that walks every module under `src/tbot` and
fails on a fifth unguarded site. The flag is wired end to end on the path that matters;
only its archived parquet copy waits on a future study, exactly as `iv`, `vega` and
`vega_known` already do.

### 5.9 The refusals reach the live book, and never inside the traded band

**MEASURED.** `/api/confidence.data_accuracy`: *"greek coverage 100% over the 316
contract(s) inside the tradeable band (1–45 days, |delta| 0.08–0.65); the whole 2293-row
book is 97%."* About 69 of 2,293 live contracts get no greek because the solve refuses,
and **zero** of them are in the band a trade is chosen from.

### 5.10 Previously-found defects now closed

- `record_account_snapshot` — was zero callers / 0 rows; now `app.py:971` with **910**
  rows spanning 2026-09-20T00:12Z to 02:57Z, still writing (MEASURED).
- The reflection log — CLAUDE.md's own named defect — has a writer (`loop.py:1132`), a
  loader (`app.py:4038`), and a visible reader (`/api/learning`, 16 graded) (MEASURED).
- `_served_keys`' comment trap is fixed in
  `tests/test_the_page_tells_the_same_story_as_the_gates.py` (MEASURED); it survives only
  in the endpoint guard (§3.2).
- The 304 replay rule holds on the chain path: `cboe_delayed` answers *304 Not Modified*
  every 15 minutes and the router still hands on a book (MEASURED, 22:01:04 / 22:16:07 ET).

### 5.11 The suite

**MEASURED at `e22b9e9`:** 184 tests across the 17 merged-block test files pass, including
`test_a_shut_market_is_not_a_dead_feed`, `test_the_ceiling_and_the_gate_read_one_age`,
`test_the_page_tells_the_same_story_as_the_gates`,
`test_a_resolve_after_compared_as_text_came_due_four_hours_early`,
`test_iv_known_was_written_by_five_and_read_by_nobody`,
`test_the_book_was_priced_at_the_instant_it_arrived`,
`test_the_inflated_net_is_corrected_at_rest`,
`test_two_feeds_on_one_host_and_only_one_ever_got_a_turn`,
`test_a_tier_one_source_without_a_fetcher_is_an_advertisement`,
`test_a_ported_parser_changed_the_natural_key_of_every_row`,
`test_a_path_record_field_that_nothing_reads_is_not_a_feature`.

---

## 6. What could not be verified

1. **Whether R9 refuses anything between 09:30 and 09:45 ET at a real open.** The
   arithmetic is MEASURED through the real calendar and the real `quotes_struck_at`, but
   the market has not opened since the merge. Newest `decision` 2026-09-18T17:41:47Z,
   newest `shadow_prediction` 2026-09-18T18:47:45Z, `fill` 26 unchanged, `position` 0.
   **UNVERIFIED until Monday 2026-09-21.**
2. **Whether `opening_drive` and `signal_desk` behave on the merged code.** They are the
   only two paths that have ever traded, and neither has run post-merge. Everything else
   in the four blocks *has* run live and is measured above. **UNVERIFIED.**
3. **Whether `ResolveSummary.deferred` ever fires in a real session.** It depends on
   parquet compaction lag at the instant a prediction comes due, unobservable on a closed
   weekend. Forced against the real book it returns `deferred=1` correctly. **UNVERIFIED.**
4. **Whether the 188/987 figure tightens or loosens under dotted-path matching.** The leaf
   grep is generous with common names (`net`, `call`, `put`, `spot`, `note`, `at`,
   `value`). I proved it understates the problem for `gex.*` by reading the renderer
   directly; I did not re-run the whole sweep strictly. **188 is a floor of unknown
   tightness.**
5. **Whether `index.html` reads any flagged key through dynamic property access** (`d[k]`).
   Spot-checked eight against the raw file including comments; all returned zero hits. I
   did not execute the page in a browser, so "rendered" is established at the
   endpoint-plus-renderer-call level. **INFERRED.**
6. **Whether `parse_nasdaq_halts` handles a real halt.** No TSLA halt has occurred since
   the merge, so `HALT_SYMBOLS`, `_halt_instant` and `_HALT_FUTURE_GRACE_S` have only ever
   been exercised by tests. The feed is confirmed fetching and correctly empty.
   **UNVERIFIED.**
7. **Whether the merged `yahoo_chain` changes ever execute.** `yahoo_chain`,
   `yahoo_finance`, `yahoo_topstories`, `google_news`, `reuters_business` and
   `nasdaq_tsla` all report `unknown` on `/api/health` — disabled for robots.txt, never
   polled. Six of 28 registered sources. **UNVERIFIED by design.**
8. **The repo's own blast-radius figure for `priced_age_s`** (238 rows across 9 snapshots,
   145 in the traded band, out of 1,526,207 recorded Nasdaq rows). **DOCUMENTED, not
   re-measured here.**
9. **Whether a downstream study would ever blend pre- and post-merge
   `chain_summary.atm_iv` rows.** Nothing reads the column today, so the risk is real but
   unrealised. **UNVERIFIED.**
10. **`ruff check` and the full suite** were not run — this audit is read-only against a
    live service. The 184 merged-block tests above were run at `e22b9e9`; the remainder of
    the suite was not. **UNVERIFIED.**

---

## 7. If you fix five things before Monday, fix these

Ranked by money, not by tidiness.

1. **Name the 09:45 coupling.** A test asserting
   `opening_drive_start_min * 60 >= ASSUMED_DELAY_S`, plus a `BOUNDS` floor of 15.0 in
   `config_table.py`. This is the only item that can silently stop the path that makes
   9 of 13 trades, and the build would stay green today. (§3.1)
2. **Close the guard test's comment hole and extend it to fields.** It is the guard the
   repo wrote to catch everything in §4, and it currently passes on a comment. (§3.2)
3. **Render the `consecutive_losses` latch**, with its own red banner and `clear_command`,
   and add `test_a_latched_losing_streak_is_visible_on_the_page`. A halted bot must not
   read as "Not halted". (§3.5.1)
4. **Fix the header spot chip**: show `realtime_age_s`, and when `market_open` is false
   mark the chip and say the venue is shut. It is the biggest number on the page and the
   only one currently lying about a 54-hour-old market. (§4.3.1)
5. **Prune the restored `source_weights`** on load and log the pruning, so a restart stops
   reinstalling names the code deleted for safety — and so the docstring at `news.py:91`
   becomes true again. (§3.3)

Everything else in §3.5 is worth doing and none of it is worth delaying Monday's open for.
