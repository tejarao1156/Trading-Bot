# Live-data backlog — every item deferred pending real/live data, swept 2026-09-24

Read-only sweep. Sources searched: `docs/**/*.md` (all 90+ files), `docs/audit/*.md`
(the webull/design/tracker files by name, plus a targeted grep of the ~150
`fix-*-verify.md`/`*-recheck-*.md` audit-verification files), the zephyr planning
doc at `~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md`
(the A-J feature catalogue), the other two files in `~/.claude/plans/`, the memory
files under `~/.claude/projects/.../memory/`, a full `grep -rniE` sweep of
`src/tbot` and `scripts` for deferral language, and `git log --all` for
real-time/deferred/backlog commit subjects. Six parallel research agents plus
direct primary-source reads did the work; every code-state claim below was
verified by reading the actual source, not just trusting a doc's word — file:line
citations are given so the operator can re-check.

**Coverage note, stated up front per CLAUDE.md's honesty rule:** two lower-priority
clusters were not finished before this report was due — `docs/PRD-*.md` (11 files),
`docs/REQUIREMENTS.md`, `docs/SETUP.md`, `docs/PLAN-shock-trading.md`,
`docs/edge-cases.md`, `docs/AUDIT-2026-09-09.md`, `docs/AUDIT-2026-09-18.md`,
`docs/REPORT-data-sources-2026-09-18.md`, `docs/strategy-arena-guide.md`,
`docs/tradingagents-reference.md`, `docs/specs/spec-supervision/*`, and
`docs/research/*.md` were only spot-checked (two PRDs skimmed, see §7), not read
end-to-end; the 11 memory files under `~/.claude/projects/.../memory/` were not
read (their filenames are process/workflow lessons — audit protocol, quota
windows, verifier discipline — not product backlog, so risk of a miss there is
low but not zero). **Recommended: re-run agents on exactly that file list before
treating this document as final.**

---

## How to read this

Every item has: what it is, where it's written down (often in several places —
kept as separate citations, not merged away), why it was blocked, whether
real-time Webull data (delay=0 option snapshots with bid/ask sizes, greeks, IV,
OI, quote_time; real-time stock ticks/bars; a streaming client) now unblocks it,
and the **current code state, verified by reading the code** — `exists-and-wired`,
`exists-but-off`, `partly-built`, or `not-built`.

**Headline finding:** almost nothing here is blocked by data unavailability any
more. The production Webull entitlement is confirmed live (`delay_minutes: 0.0`,
measured 2026-09-24 23:22 UTC — see §1). What blocks nearly every item now is
**code that was built and tested but never wired into `app.py`**, or a one-line
`.env` formatting bug, or an explicit ≥30-cycle measurement gate (CLAUDE.md's
sample-floor rule) that hasn't been run yet. This is exactly the repo's own
named failure mode: *"a component that is built, tested and never called is not
a feature."*

---

## PART 1 — LIVE-DATA-BLOCKED ITEMS

### 1. Webull as the PRIMARY option-chain source — the whole redesign

**What:** Replace `cboe_delayed`/`nasdaq_chain`/`yahoo_chain` with
`WebullChainBuilder`, a full two-tier (hot/warm) chain builder using real Webull
data for the entire book, not just the scored contracts.

**Where written:** `docs/audit/DESIGN-webull-primary-chain.md` (whole doc, the
architect's design, dated 2026-09-24); `docs/BACKLOG.md` §1 steps 1.1-1.5;
`docs/audit/TRACKER.md` plan-table steps 17, 23, 26, 28; `docs/audit/MERGE-LEDGER.md`
lines 111/121/143 (WB-1/2/3 merge evidence).

**Why blocked:** Cboe (`cboe_delayed`) was the sole always-on chain source and is
15-min delayed by OPRA licensing / was measured frozen for 36,802s of market
time; Nasdaq and Yahoo option-chain clients are permanently off (robots.txt
blanket disallow — see Part 2, non-data). No existing source gave real-time,
fully-sized, greeked data for the whole book.

**Real-time Webull data unblock it?** **Partly.** The data itself is exactly
what's needed and the builder is coded to use it correctly (worse-of
measured/declared age, per `webull_chain.py`'s own "N1" convention). But:
- Production OPRA "Real-Time Non-display" entitlement is **confirmed active**:
  `docs/audit/webull-data-capabilities.md`, probe at `2026-09-24 23:22 UTC`,
  `creds=data`, `Declared delay_minutes: [0.0]`, 10/10 contracts returned with
  sizes. (Earlier probes at 23:04/23:12/23:17 UTC the same day returned
  `403 MARKET_DATA_NOT_SUBSCRIBED` — the entitlement activated live during this
  session, matching `TRACKER.md` step 26's "auto-retry every 5 min for 2h.")
- The `.env` `WEBULL_DATA_ENDPOINT` line still carries a trailing `# only if y`
  comment that `endpoint_problem()` rejects, so `WebullQuotes.from_env()`
  returns `None` **right now** — confirmed live in `docs/audit/ENV-AND-DATA-SOURCES.md`
  (today's date) and independently re-confirmed by two agents reading the live
  `.env` file directly. This is a one-line formatting fix (bare hostname on its
  own line, comment moved above it), not a code change — but it means the whole
  chain (and the lighter-weight overlay in item 2) is currently dark despite
  correct credentials.
- The design's own §7 gate (M1-M9, `DESIGN-webull-primary-chain.md:244-258`)
  requires ≥30 in-session cycles measured on real keys via
  `scripts/measure_webull_chain.py` before `TBOT_WEBULL_CHAIN` is armed — no doc
  found evidence this run has completed yet, only ad-hoc single probes.

**Current code state — verified by reading `app.py` directly, twice, by two
independent agents:** **partly-built, not wired.**
- `src/tbot/data/webull_chain.py` exists (1,300-1,575 lines depending on count
  method), builds `WebullChainBuilder`, `Universe`, `select_universe`.
- **Merged into `base_tsla`/HEAD** (commit `20b69fe`): the reader (WB-1/G1,
  commit `538f8bd`), the builder (WB-2/G2, commit `d9644fc`, verified safe on
  round 5), and the router/health group logic (WB-3/G3, commit `9e8b65c`,
  merged via `edd98cd`).
- **NOT merged**: the `app.py` wiring (WB-4/G4) — commit `f52cf8a` ("WB-4 (G4
  wiring + §11): wire Webull as primary chain...") exists in git history but
  `git merge-base --is-ancestor f52cf8a HEAD` returns **false**. It lives only
  on worktree branches `worktree-wf_56265c34-6db-1` and `-4`. Confirmed directly:
  `grep -n "webull_chain" src/tbot/app.py` → **zero hits**;
  `src/tbot/app.py:4905-4908` still builds
  `ChainRouter(fetchers=[("cboe_delayed", _cboe), ("nasdaq_chain", _nasdaq), ("yahoo_chain", _yahoo)])`.
  `src/tbot/data/sources.py`'s `CHAIN_SOURCES` list has no `webull_chain` entry.
  The only importer of `webull_chain.py` anywhere in the tree is
  `scripts/measure_webull_chain.py` (an offline measurement tool) and
  `scripts/compare_webull_chain.py`.
- **NOT started**: the removal sweep (WB-5/G5 — deleting the Nasdaq/Yahoo
  option-chain *clients*, keeping their offline parsers). No `WB-5` commit
  exists anywhere in git history. `nasdaq_chain.py` and `yahoo_chain.py` are
  both still imported and registered in `app.py`.
- **Latent bug found in already-merged code**, specifically caused by having
  been built/tested against a *delayed* fixture: `docs/audit/fix-WB-2-verify.md:201-214`
  — `WARM_MAX_AGE_S = 900` and `DELTA_CACHE_MAX_AGE_S = 600` are measured
  against the vendor's own `quote_time`. On the 901-915s-old sandbox data used
  to build this, **100% of warm rows were pruned every cycle** (GEX distorted
  -43%) and 11/350 trade-band contracts silently dropped out of delta-based
  selection. On a genuinely real-time feed (rows seconds old) this defect does
  not fire — but nothing currently tests the delayed-fallback path, so it's a
  correctness gap waiting for the day Cboe-standby-only mode is exercised again.

**Suggested order:** (a) fix `.env` line 43 and restart — unblocks item 2 for
free; (b) run `scripts/measure_webull_chain.py` for ≥30 live in-session cycles,
check against DESIGN doc §7's table; (c) merge WB-4 (rebase onto current
`base_tsla`, since it predates recent merges) with the standard adversarial
review + verifier + ledger-replay process; (d) only then WB-5 (also gated on
"REST merged" for the `news.py`/`nasdaq_tsla` half, per the design's own
dependency table); (e) add a regression test pinning the delayed-fallback
warm-sweep/delta-cache behavior found above.

---

### 2. The Webull quote overlay (20-symbol/cycle sizes+greeks+IV+OI+stamp)

**What:** `WebullQuotes` (`src/tbot/data/webull_quotes.py`) + `quote_overlay.py`
— stamps real greeks, open interest, bid/ask sizes, and a genuine `quote_time`
onto the ~20 contracts scored each cycle, regardless of which chain source is
primary. Distinct from item 1: this is the lighter-weight supplement, already
wired end-to-end into the risk path.

**Where written:** `docs/RUNBOOK-enable-webull-data.md` (whole doc);
`docs/REALTIME-coverage-and-sourcing.md` (the 37-field census, esp. the
"bid/ask/last/volume", "bid_size/ask_size", and "`quoted_at`/never populated"
rows); `docs/WIRING-LEDGER.md` item E7; `docs/STATUS-BOARD.md` items SB-W1/SB-W2/SB-W3/SB-W5;
`docs/gaps.md` §1.1/§1.2/§5; `docs/PENDING.md` §2/§4;
`docs/MISSING-INPUTS.md` §2.2/§2.3; `docs/MISSING-block-E-evidence-and-maths.md` §2/§3;
`docs/MISSING-block-c-staleness-health-dashboard.md` §6/§10; `docs/DONE.md`
(confirms the code was proven correct on 2026-09-19, entitlement still open then).

**Why blocked:** no free source publishes option sizes; every chain was
15-min-delayed by OPRA licensing; `WEBULL_DATA_APP_KEY`/`SECRET` were 21/24-char
placeholders returning HTTP 401 as of mid-September.

**Real-time Webull data unblock it?** **Yes, mechanically — but currently still
dark because of the `.env` formatting bug shared with item 1.** Real credentials
are now loaded (`WEBULL_DATA_APP_KEY` 35 chars, `WEBULL_DATA_APP_SECRET` 32
chars, non-placeholder lengths, confirmed in `docs/audit/ENV-AND-DATA-SOURCES.md`)
and `TBOT_WEBULL_QUOTES=1` is set (armed). But `WEBULL_DATA_ENDPOINT` still reads
`api.webull.com      # only if y` verbatim — `endpoint_problem()`
(`webull_quotes.py:245`) trips on the `#`, so `from_env()` returns `None` and the
overlay supplies **nothing** this session, despite being armed with valid
production keys.

**Current code state:** **exists-and-wired, but inert until the `.env` line is
fixed and the process restarted.**
- `src/tbot/data/webull_quotes.py`: `ARM_KEY = "TBOT_WEBULL_QUOTES"` (line 191),
  `endpoint_problem()` (line 245), AST-enforced order-path isolation (no
  `TradeClient`, no `submit`/`place`/`cancel`, no `account_id` —
  `tests/test_webull_quotes.py:57-91`).
- `src/tbot/data/quote_overlay.py` (`apply_overlay`, `overlay_from_snapshot`)
  wires the stamp into `ChainSnapshot.quote_age_for` (`src/tbot/data/chain.py:725-860`),
  which feeds `OrderIntent.quote_age_s` → `r9_quote_freshness`
  (`src/tbot/risk/rules.py:530-578`) — confirmed on the live money path by
  reading the code directly, not just the docs.
- **Downstream consequence worth flagging to the operator directly**: R9 (the
  absolute chain-staleness risk rule) has been comparing a constant
  (`assumed_delay_s = 900.0`) against another constant for its entire life — **0
  of 5,025 historical rejections in the store carry R9**, across 2,202 distinct
  cycle stamps, because every row was unstamped. The moment the `.env` fix lands
  and real `quote_time` stamps flow, R9 will, for the first time, start actually
  rejecting stale candidates. This is a behavior change to expect and watch for,
  not a bug (`src/tbot/risk/rules.py:548-557`'s own docstring says this
  explicitly).
- **Scope limit that persists even after the fix**: this overlay only covers the
  ~20 hot-band contracts scored per cycle. The rest of the book (thousands of
  contracts) is still declared-age-only (900s assumed) until item 1's
  `webull_chain` is wired as primary. `nasdaq_chain.py:157` still hardcodes
  `ASSUMED_DELAY_S = 900.0` for the whole book.
- A separate, still-unbuilt gap even after item 1/2 land: **no cross-vendor size
  overlay exists for the primary (Nasdaq) chain's non-scored contracts** — Nasdaq
  publishes zero sizes on ~88.6% of rows, only Cboe carries them, and a
  Cboe→Nasdaq size overlay was explicitly identified as needed and explicitly
  **not built** (`docs/REALTIME-coverage-and-sourcing.md` §3.2, line 481 — flagged
  as needing its own design decision + test under CLAUDE.md's "never mix sources
  inside one snapshot" rule). Webull's overlay only reaches the 20 scored
  contracts, not this gap.

**Suggested order:** fix `.env` line 43 (bare `api.webull.com`, comment on its
own line above), restart the bot, and watch R9's rejection rate for the first
time it's non-zero — that's the confirmation signal the wiring actually took
effect.

---

### 3. The adaptive / climbing resting-stop exit ("the trigger that fires when real-time keys land")

**What:** A venue-resident protective stop that rests at Webull (survives the
bot process dying), ratchets **up only** on every new high, and amends via
`replace_order` as the momentum view changes — the operator's own design,
explicitly recorded as the first thing to build once real-time keys arrived.

**Where written:** `docs/SPEC-adaptive-resting-exit.md` (the full design, read in
full directly — see "Why this waits for live data," lines 75-172: *"Live
underlying → corrected mark → safe to trail. In that order, and the order is not
negotiable."*); `docs/BACKLOG.md` §0/T1/T2/T3 (originating commit `fddf0f6`,
"Backlog item 0: the trigger that fires when real-time keys land"); commit
`4966962` ("backlog: the standing sell was armed, attempted, and refused by the
venue"); `docs/BUILD-STATUS.md` line 14 and its commit log (lines 54-58); the
zephyr plan `B4`/`B5`/`B6`/`C1` (lines 438-449 — *"Gated on A1/A4/A5"*).

**Why blocked:** measured directly by the operator — at 10:02 the bot's mark
showed $0.945 against a real price of ~$1.10, and at 10:14 the bot showed $1.14
against a real price of ~$0.90. Ratcheting a stop or amending a limit off a
15-minute-stale mark would raise the trigger to a high that never existed, or
fire on a phantom reversal. Separately measured: the four TARGET exits in the
record left +$42 total, sold within pennies of the local top every time; the
STOP exits left +$290 **and lost $194.48 besides**, 0 wins in 6 — "the fixed
target is not the leak, the stale stop is."

**Real-time Webull data unblock it?** **Yes, for the precondition** — a
trustworthy live underlying is exactly what real-time Webull stock data
supplies. Two caveats found by code-reading, not doc-reading:
- The backlog commit's own stated activation gate — *"read `quote_time` against
  the wall clock, not `delay_minutes`"* before trusting the ratchet — was **never
  added to the code**. `grep -n "quote_time" src/tbot/engine.py` returns zero
  hits. The mechanism ratchets off whatever mark it's handed; it does not itself
  verify the mark's freshness before trusting it.
- Webull has no native trailing stop for options (probed:
  `417 invalid trailing_type`) — the trailing math is computed by this codebase,
  not the venue.

**Current code state: exists (largely built), off by an unrelated operational
flag.**
- `src/tbot/engine.py`: `PROTECTIVE_ORDERS_KEY = "protective_orders_enabled"`
  (line ~90), the standing-sell placement/maintenance machinery
  (`_maintain_one`, `_place_protection`, lines ~700-3430), the ratchet
  computation *"the reference ratchets and never falls: max(entry, mark)"*
  (line 3020), and the amend call via `replace_order` (confirmed in
  `src/tbot/broker/webull.py:2134-2212`, using `client_combo_order_id`).
- **Gated off by `protective_orders_enabled`**, default `False` in
  `src/tbot/config.py:460` (confirmed by three independent readers). Not set in
  `.env`. `docs/BUILD-STATUS.md` (2026-09-22, now somewhat stale) shows it was
  explicitly disarmed after an unrelated 4-hour deadlock incident that night —
  an operational safety decision, not the live-data gate itself; the two are
  easy to conflate and worth the operator's attention separately.
- One resting-order-at-a-time vs. two-legs-plus-cancel-on-fill: the spec's step
  4 ("two legs + cancel-on-fill, only if the divergence can be made loud") is
  explicitly deferred until step 3 (amend on corrected mark) is proven — not yet
  reached.
- **T3 (partial exits — sell one lot at target, let the rest run) is genuinely
  not-built**: needs `quantity > 1`, which is hardcoded at
  `src/tbot/compute/decision.py:722` as a **deliberate design choice**
  ("size comes from the threshold being cleared, not how far above it the score
  sits") — this is a sizing/design blocker, not a data blocker; cross-referenced
  into Part 2.
- `docs/audit/TRACKER.md` step 30 records an "Exits v2" follow-on (resting
  stop-limit + ratchet + trend exit) scheduled for after WB-4 + REST pass 2
  merge, with an Opus design due at `docs/audit/DESIGN-exits-v2.md` — **that file
  does not exist yet** (confirmed by `ls`), so this next iteration hasn't started
  design, let alone build.

**Suggested order:** add the explicit `quote_time`-vs-wall-clock freshness check
the backlog commit called for (small, code-only, independent of item 1/2's
wiring); re-arm `protective_orders_enabled` deliberately (separately from the
data question, since it was disarmed for an unrelated incident) with the
read-path-before-write-path discipline the spec itself insists on; leave T3 and
the two-leg design for after 1/2/3 above are proven live.

---

### 4. Webull 1-minute bars (stock and option) — not built at all

**What:** Real-time 1-minute OHLCV bars for both the underlying and individual
option contracts. Confirmed available at Webull:
`docs/audit/webull-data-capabilities.md` shows `stock_bars_1m` and
`option_bars_1m` both returning `HTTP 200` with real data once entitled.

**Where written:** `docs/audit/DESIGN-webull-primary-chain.md` §8-D4
("out of scope here because `bars.py` belongs to REST. Decide it separately"),
restated §9 D4 ("out of scope, a follow-up"); `docs/STATUS-BOARD.md` SB-W4
("1-minute option bars... blocked by 'the 401'"); `docs/audit/ENV-AND-DATA-SOURCES.md`
line 130 ("Not implemented... zero `bars`/`candle`/`kline` hits").

**Real-time Webull data unblock it?** The data now exists at Webull; nothing in
this codebase reads it. This is the one clean case where the data question is
fully resolved and a real build gap remains.

**Current code state: not-built.** Confirmed by three independent greps
(`grep -rniE "option.?bar|OptionBar|bars_1m" src/tbot`) — zero matches in
`webull_quotes.py` or `webull_chain.py`; no method of any kind reads this
endpoint. `opening_drive`/`signal_desk` (the two money-making strategy paths)
still read `StockAnalysisIntradayClient` (`app.py:3161`) for 5-minute bars, not
Webull. Webull real-time 1-min bars are not wired as a fallback or replacement
for that single-vendor bar dependency either (`docs/VALIDATION-the-money-path.md`
"Hole 2," lines 265-281 — both money paths depend on one 5-minute bar vendor
with no live fallback registered in `/api/health`'s 28 rows).

**Suggested order:** decide scope first (the design doc explicitly deferred this
to a "REST wave" that doesn't appear to have picked it up yet) — then build a
reader in `webull_quotes.py` or `webull_chain.py` following the same pattern as
the existing snapshot readers, and consider it as the second bar source the
money paths currently lack.

---

### 5. MQTT / streaming client — not built at all, the largest pure-code gap found

**What:** A push-based real-time feed (no 20-symbol cap, no polling latency) —
"the only path that could replace the chain wholesale."

**Where written:** `docs/STATUS-BOARD.md` SB-W6 ("blocked by `rc 104 Invalid
AppKey`").

**Real-time Webull data unblock it?** **Unknown/partly.** The task's premise
states "a streaming client is available" to the operator now — presumably a
valid streaming-specific key/entitlement clears the old `Invalid AppKey` error.
But:

**Current code state: not-built, at all.** `grep -rniE "mqtt" --include="*.py" .`
(excluding the venv) returns **zero hits anywhere in the repository**. Every
existing Webull access path (`webull_quotes.py`, `webull_chain.py`) is REST
polling — "at most twenty symbols, once a cycle." Even if the operator's
external streaming client is fully working outside this repo, nothing in
`tbot` currently consumes it. This is the one item on this list that needs new
code from scratch, not a flag flip or a merge.

**Suggested order:** lowest priority of the five build items above — items 1-3
already get most of the value (whole-book real-time chain + exits) from polling.
Worth scoping only after 1-3 are live and measured.

---

### 6. Strategy families explicitly gated on "real-time" data (unbuilt, not scheduled)

**What:** From the zephyr plan's strategy catalogue (§J6,
`~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md:649-659`):
**Gamma scalping** ("real-time ✗ needs the data we do not have") and
**Delta-neutral / dispersion** ("real-time ✗"), listed under "Volatility &
structure — none built."

**Why blocked:** literally the data question this whole sweep is about, per the
plan's own "Needs" column.

**Real-time Webull data unblock it?** **Partly.** The real-time data precondition
is now arguably met, but both strategies in this row also require **multi-leg
order support**, which is a separately shelved item (`I2` in the same plan,
"Spreads / multi-leg... halves friction, doubles complexity" — explicitly
shelved, not scheduled) and neither has any strategy-logic code written at all.
Not close to buildable even after item 1 lands.

**Current code state: not-built.** No gamma-scalping or dispersion module exists
under `src/tbot`.

**Suggested order:** far downstream — needs item 1 live and measured, plus the
shelved multi-leg support, before this is worth scoping.

---

### 7. Superseded/alternate real-time data paths (Tradier, IBKR, Databento live, marketdata.app)

**What:** Before Webull's entitlement was confirmed, three alternate paid
real-time-options routes were surveyed: **Tradier** (~$50/yr, `bidsize`/`asksize`
+ per-side `bid_date`/`ask_date`), **IBKR** (~$1.50/mo non-pro, 100 market-data
lines — "perfect for the 1-3 we hold"), and **Databento OPRA live** ($199/mo).
A fourth, `marketdata.app`, was scaffolded (`.env` has both
`TBOT_ALLOW_MARKETDATA=1` and `MARKETDATA_API_TOKEN` set) but never built.

**Where written:** zephyr plan `A4`/`A5`/`A6` (lines 423-425); `docs/PENDING.md`
§3 (Databento $199/mo); `docs/DEVLOG-2026-09.md` DEVLOG-3; zephyr plan "Deferred,
recorded" (lines 857-867, Webull production-host structure and subscription
cost notes — now stale, since the operator has since subscribed);
`docs/audit/ENV-AND-DATA-SOURCES.md` (the `marketdata.app` dead-switch finding,
also independently flagged in two earlier audit docs).

**Real-time Webull data unblock it?** **Superseded, not "unblocked."** Webull is
now the chosen live-data vendor; these alternates are moot for the purpose they
were surveyed for. Two exceptions worth the operator's awareness, not action:
Tradier's independent per-side timestamps and IBKR's independent second opinion
were valued specifically as *cross-checks*, which Webull-as-sole-primary-source
does not provide (see the "never a single point of failure" concern already
raised in the DESIGN doc's own §9-D1 discussion of standby sources).

**Current code state:** Tradier/IBKR — **not-built**, zero client code for
either anywhere in the tree. Databento — **exists, deliberately excluded from
the live path by design**: `src/tbot/data/databento.py`'s own module docstring
states *"nothing here should ever be wired into a cycle... it exists for the
learning path"* — a $125-grant, no-live-licence, historical/backfill-only
client, gated by `TBOT_ALLOW_DATABENTO` (read pre-`load_dotenv` so a stray
`.env` value can't silently spend money). `marketdata.app` — **not-built**, a
switch and a token pointing at nothing; `grep -rn MARKETDATA src/tbot scripts`
returns zero hits.

**Suggested order:** no action needed unless the operator wants a genuine
second-vendor cross-check for the chain (distinct from Pyth's spot-only
cross-check) — in which case Tradier is the cheapest.

---

### 8. Second real-time spot source for the corroboration guard (Finnhub)

**What:** `RotatingSpot.sources` (the spot-price rotation) held only Pyth as of
the zephyr plan's writing, so `gap_against` compared a price to itself and
returned `0.0` — the freshness correction refuses every candidate as
"uncorroborated" because there's structurally nothing to corroborate against.

**Where written:** zephyr plan `A2` (line 421, "~20 lines against Finnhub
directly. Unblocks the corroboration guard").

**Real-time Webull data unblock it?** **No, this is a distinct gap.** It's about
a second *independent* spot source, not about Webull's option data. Webull's own
stock snapshot is explicitly excluded from filling this role in the DESIGN doc
(§3, "Webull is **not** added to the rotation, because a source vouching for
itself is a defect already named") — it becomes the *book's own* underlying, not
the independent check. Pyth remains the sole independent vote even after item 1
lands.

**Current code state: unverified in this sweep** — the zephyr plan describing
this gap predates the current session's Webull work by three days and was not
independently re-checked against current `spot.py` in the time available for
this report. **Flagged as needing a fast follow-up check**: `grep -n "Finnhub\|finnhub" src/tbot/data/spot.py`.

---

## PART 2 — ITEMS BLOCKED ON SOMETHING OTHER THAN LIVE-DATA AVAILABILITY

Kept clearly separate, as instructed. Not unblocked by Webull real-time data —
each needs its own listed different action.

**Design / policy decisions needed from the operator**
- Position-cap policy: raise the 25% per-position cap vs. enforce it as-is
  (`docs/RESUME-HERE.md`, `docs/MISSING-INPUTS.md` §1 "Block B").
- Prod cutover (paper→prod `profile` flip, loss-control tightening to 0.30) —
  not done, awaiting operator sign-off (`docs/DEVLOG-2026-09.md`).
- `quantity = 1` hardcoded at `decision.py:722` — stated as deliberate ("size
  comes from the threshold being cleared, not how far above it the score sits"),
  not a bug; unhardcoding it (zephyr plan `C1`) is a sizing-policy decision.
- Fractional-Kelly sizing (`C4`) — blocked on the win-rate estimate (`D1`)
  reaching the 30-observation sample floor; a time/volume gate, not data.
- Multi-leg/spreads (`I2`) — explicitly shelved ("halves friction, doubles
  complexity"), not scheduled.
- `docs/BLOCK-D-WHAT-IS-MISSING.md` learning-loop items (§1-§7): three
  pre-ledger trades unrecoverable without an operator-supplied broker
  statement; shadow-scoring lag from the option-book recorder's own batching
  (not vendor delay); no base-rate design decision for the evidence gate;
  `reflection` table intentionally empty pending a decision.

**Broker/API integration bugs and gaps, unrelated to market-data timing**
- Paper-credential rename is half-done: `.env` now holds `WEBULL_APP_KEY_PAPER`
  etc., but `broker/webull.py:706-717`, `broker/registry.py`, and
  `app.py:229-271,2466` still read the bare (non-`_PAPER`) names — confirmed
  still true by direct read. The WB-4 commit (unmerged, see item 1) is what
  fixes this, but it's a credentials-routing bug, not a data-availability one.
- The standing-sell order-status alias list doesn't recognize an observed
  Webull response shape (`docs/BACKLOG.md` §2) — a parsing bug.
- `capability_event` has zero rows and no writer anywhere in `src/tbot` —
  confirmed by direct grep, only the schema (`storage/schema.sql:452`) and an
  acknowledging comment exist (`docs/MISSING-block-c-staleness-health-dashboard.md` §1).

**Terms-of-service / legal decisions**
- `TBOT_ALLOW_NASDAQ` off by design — `api.nasdaq.com` robots.txt is a blanket
  disallow (`docs/STATUS-BOARD.md`, `docs/LIVE-STATUS.md`).
- Yahoo option-chain client hardcoded off in code, no env override exists at
  all — same ToS reasoning, slated for outright removal (design §4/§9, item 1's
  G5).
- Webull's OpenAPI terms for an automated personal trading bot are ambiguous —
  the FAQ affirmatively lists "algorithmic trading"/"backtesting pipelines" as
  supported, but whether the general Non-Professional Subscriber market-data
  certification legally covers this specific use is unresolved in the primary
  sources read (`docs/audit/webull-api-terms.md` §2, explicitly flagged as "a
  legal question... I am not qualified to interpret securities law"). **Not
  solved by having the data** — a real caveat on every item in Part 1 above,
  even once code-wired.
- Tradier's subscriber agreement (professional-status classification risk) was
  never read — moot now that Webull is the chosen vendor, but flagged since it
  was an open item (`docs/MISSING-INPUTS.md` §2.4).

**Sample-size / time floors (CLAUDE.md §5)**
- Readiness gate NOT READY: 16 of 30 trades, 7 of 15 days
  (`docs/NOTE-live-trading-readiness.md`).
- Exit-edge unproven: n=11 vs. 30-floor (`docs/PENDING.md` §5).
- `docs/MISSING-block-E-evidence-and-maths.md` §1/§5: opening-window reprice
  evidence at n=145/9 snapshots/2 days, below the 30-sample floor; needs ~7 more
  market opens (arriving ~2026-10-01) regardless of data source.
- Webull chain builder's own M8 gate (GEX vs. full Cboe): n=1 today, explicitly
  "insufficient, not a finding... do not gate on it until n≥30."

**Abandoned/dead scaffolding, unrelated to the current Webull work**
- `marketdata.app`: a switch (`TBOT_ALLOW_MARKETDATA=1`) and a token
  (`MARKETDATA_API_TOKEN`) both set in `.env`, zero client code anywhere. Was
  apparently an earlier candidate real-time path, superseded by Webull, never
  cleaned up.
- Alpaca news: `TBOT_SOURCE_ALPACA_ENABLED` defaults `True` with zero fetcher
  — `data/news.py:185`'s own docstring calls it "a second orphan pointing at
  the first."

**UI/reporting completeness (not a deferred feature, a display gap)**
- 188 of 987 API-served fields have no reader in `index.html`, including the
  entire Postgres-mirror health block and `/api/news.confidence_ceiling`
  (zephyr plan `E1`).
- `/api/blockers.chain_attempts` (which already explains *why* Nasdaq/Yahoo
  aren't asked — ToS) is served but never rendered
  (`docs/audit/UI-LINE-BY-LINE.md`, `-1.md`).
- Per-row friction/spread (the §4 cost-gate numbers) are served, never drawn
  (zephyr plan `E5`).

**News-sourcing breadth (a different "more sources needed" problem, not option/stock price data)**
- `docs/BLOCK-A-what-is-missing.md` §1-§7: `nasdaq_halts` ToS unread; halt
  timestamp timezone unconfirmed; empty-body tolerance unmeasured;
  SEC-archive/NHTSA scheduling decisions — all news-pipeline items, all
  resolved by a human decision or a measurement window, not by option/stock
  market data.
- News corroboration ceiling (0.30-0.36): needs a second independent tier-one
  outlet on a story, not fresher prices (`docs/PENDING.md` §1,
  `docs/REALTIME-coverage-and-sourcing.md` §3.7, zephyr plan `I4`).

**Structural / unfixable at any price (stated for completeness, not because anything is missing)**
- Open interest is T-1 by OCC overnight clearing — "no feed and no amount of
  money changes that" (`src/tbot/compute/gex.py:185-203`'s own comment; also
  `docs/gaps.md` §2.3, `docs/PENDING.md`, `docs/STATUS-BOARD.md`'s "NOBODY CAN
  FIX THESE").
- GEX therefore also stays T-1 — it inherits OI's timing exactly.

---

## Suggested build order, across everything above

1. **Fix `.env` line 43** (`WEBULL_DATA_ENDPOINT`) and restart. Free — unblocks
   item 2 immediately, at zero code-risk. Watch R9's rejection rate move off
   zero as the confirmation signal.
2. **Run the ≥30-cycle measurement** (`scripts/measure_webull_chain.py`) against
   the now-live production entitlement, per DESIGN doc §7's M1-M9 gates.
3. **Merge WB-4** (rebase `f52cf8a` onto current `base_tsla`, adversarial review
   + independent verifier + full-suite + ledger replay, per this repo's own
   merge discipline) — this is the step that actually turns Webull into the
   primary chain source.
4. **Add the `quote_time`-vs-wall-clock freshness check** to the climbing-stop
   mechanism in `engine.py` (small, independent of 1-3), then deliberately
   re-arm `protective_orders_enabled` (separately from the unrelated incident
   that disarmed it).
5. **WB-5** (Nasdaq/Yahoo chain-client removal) once WB-4 is live and proven for
   two clean sessions, and once REST's `news.py` changes land (shared-file
   dependency for `nasdaq_tsla`).
6. **Regression test** for the delayed-fallback warm-sweep/delta-cache defect
   found in `fix-WB-2-verify.md` (P1/P2), since WB-5 keeps Cboe as a standby and
   that path will be exercised again.
7. Lower priority / not urgent: Webull 1-minute bars (item 4), MQTT streaming
   (item 5), gamma-scalping/dispersion strategies (item 6) — each needs real new
   code, not just wiring, and none is on the critical path to the exits/chain
   work above paying off.

---

## Source index (file:line references used above, for re-verification)

- `docs/audit/DESIGN-webull-primary-chain.md` — the architect's design, whole
  doc, esp. §0 facts (F1-F13), §2 router/health, §5 switches, §6 build groups
  G1-G5, §7 measurement gates M1-M9, §8/§9/§11 operator decisions.
- `docs/audit/ENV-AND-DATA-SOURCES.md` — live `.env`/env-var audit, read in
  full; the `WEBULL_DATA_ENDPOINT` bug and the `marketdata.app` dead-switch
  finding.
- `docs/audit/webull-data-capabilities.md` — the probe log proving production
  `delay_minutes: 0.0` went live during today's session (23:22 UTC).
- `docs/audit/webull-api-terms.md` — rate limits (30/60s sandbox, 60/60s
  production per endpoint), the OPRA Real-Time Non-display entitlement
  requirement, the unresolved automated-bot ToS question.
- `docs/audit/fix-WB-2-verify.md` — the delayed-feed-specific warm-sweep/delta-
  cache defect (P1/P2).
- `docs/audit/TRACKER.md` — live plan-table tracking of WB-1..WB-4 status,
  the operator's 2026-09-24 19:16 ET OPRA subscription, and the "Exits v2"
  follow-on (design doc not yet written).
- `docs/audit/MERGE-LEDGER.md` — merge evidence for WB-1/WB-2/WB-3.
- `docs/SPEC-adaptive-resting-exit.md` — the operator's own climbing-stop
  design, read in full, including the two measured mark-vs-real-price
  divergences that justify the gate.
- `docs/BACKLOG.md`, `docs/gaps.md`, `docs/PENDING.md`, `docs/MISSING-INPUTS.md`,
  `docs/MISSING-block-E-evidence-and-maths.md`,
  `docs/MISSING-block-c-staleness-health-dashboard.md` — the project's own
  running backlog/gap trackers, all read in full.
- `docs/RUNBOOK-enable-webull-data.md`, `docs/RUNBOOK-resolve-opra-symbols.md`,
  `docs/REALTIME-coverage-and-sourcing.md` (the 37-field census),
  `docs/STATUS-BOARD.md`, `docs/WIRING-LEDGER.md`, `docs/VALIDATION-the-money-path.md`,
  `docs/RCA-not-trading.md`, `docs/DEVLOG-2026-09.md`, `docs/DONE.md`,
  `docs/BUILD-STATUS.md`, `docs/LIVE-STATUS.md`, `docs/NOTE-live-trading-readiness.md`,
  `docs/RESUME-HERE.md` — all read in full.
- `~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md`
  — the A-J feature catalogue (partially read: full A-I tables, J6 strategy
  table, "Deferred, recorded" and "Watch for" sections; this doc predates and
  was the origin of `docs/gaps.md`/`docs/BACKLOG.md`, which are more current).
- Source code read directly (not taken on any doc's word):
  `src/tbot/app.py:4905-4920` (router construction, confirms Webull absent),
  `src/tbot/data/webull_chain.py`, `src/tbot/data/webull_quotes.py`,
  `src/tbot/data/quote_overlay.py`, `src/tbot/data/chain.py:725-860`,
  `src/tbot/risk/rules.py:530-579` (`r9_quote_freshness`),
  `src/tbot/engine.py` (standing-sell/ratchet mechanism, ~lines 90-3430),
  `src/tbot/broker/webull.py:706-2212`, `src/tbot/compute/decision.py:722`,
  `src/tbot/data/databento.py:1-18`, `src/tbot/data/nasdaq_chain.py:157`,
  `src/tbot/config.py:460` (`protective_orders_enabled` default), plus `git log`,
  `git show --stat`, and `git merge-base --is-ancestor` checks on commits
  `fddf0f6`, `4966962`, `f52cf8a`, `d9644fc`, `9e8b65c`, `538f8bd`.
