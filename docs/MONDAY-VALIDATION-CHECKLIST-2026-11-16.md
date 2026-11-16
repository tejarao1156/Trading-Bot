# Monday 2026-11-16 live validation checklist

Covers every feature merged to `base_tsla` in the 7 days before this file was
written (commits `3521c3d3`..`43724ed6`, 75 commits, 19 items below). Two
scheduled checks run against this file today: ~09:35 ET (market open) and
~16:15 ET (after the 16:00 close).

**Both runs are CHECK-AND-DOCUMENT ONLY. Neither run changes any code, commits
anything, or pushes anything, automatically.** If something is found broken,
the fix is written down here as a suggestion for the operator to review and
apply by hand — never applied automatically. This file itself gets edited in
place with the results (the Overview table's Time/Status columns, and a
"Suggested fix" line under any item that failed); that edit is NOT committed
or pushed automatically either, so the operator sees the update first (the
file is already open in VS Code) and decides whether to commit it.

Print `python -c "import tbot; print(tbot.__file__)"` and `git log --oneline -1`
at the start of each run, so the result below states exactly which
checkout/commit it ran against.

Status marks: ✅ working · 🔴 broken (suggested fix written below) · 🟡
insufficient data / could not verify · ⬜ not yet checked.

## Overview

| # | Feature | Checked at (ET) | Status |
|---|---|---|---|
| 1 | LLM Console: Features 1-11, console-history, quiet-night fix | ⬜ | ⬜ |
| 2 | Per-decision data capture + rulebooks + GEX summary | ⬜ | ⬜ |
| 3 | Segregation refactor (Groups A-H) | ⬜ | ⬜ |
| 4 | strategy_space — removed cleanly | ⬜ | ⬜ |
| 5 | Manual-close (operator-triggered exit) | ⬜ | ⬜ |
| 6 | Daily review / council evolution | ⬜ | ⬜ |
| 7 | Shadow auto-promotion | ⬜ | ⬜ |
| 8 | opening_drive earn-back + long_term giveback/trend shadow | ⬜ | ⬜ |
| 9 | opening_drive 11-day shadow-recording gap + long_term missing Greeks | ⬜ | ⬜ |
| 10 | GEX/flow/chain recorder | ⬜ | ⬜ |
| 11 | Jev advisory + VRP shadow arm | **15 Nov 19:39 ET (found while writing this file, not a scheduled run)** | 🔴 — session gate built but never wired in, see detail |
| 12 | RF-3 measured-target parameter nudges | ⬜ | ⬜ |
| 13 | UI-8 near-the-money options-chain table | ⬜ | ⬜ |
| 14 | LLM credential fallback (.env first) | ⬜ | ⬜ |
| 15 | bing_news stable-id fix | ⬜ | ⬜ |
| 16 | shadow_decision_features insert fix | ⬜ | ⬜ |
| 17 | Full regression suite (no new failures) | ⬜ | ⬜ |
| 18 | UI / dashboard — cross-cutting render check (all pages, all new panels) | ⬜ | ⬜ |
| 19 | The 3 write-capable dashboard buttons: Sell, Apply, Reject | ⬜ | ⬜ |

When you check an item: edit its row above (fill in the real time, e.g.
`09:37 ET`, and the status mark), then go to that item's section below and
fill in the evidence you actually read. If it's 🔴, add a `**Suggested fix:**`
line describing exactly what should change and in which file — do not make
that change yourself.

## Detail

### 1. LLM Console (commit `43724ed6`)
- `GET /api/llm_console` → `_llm_console_payload` (`src/tbot/web/api.py:8100`,
  called from the route at `:12816`). For `2026-11-16`,
  `daily_review_status`/`council_status` (built by `_llm_console_history`,
  `:8069`, reading `console_history.read_history`,
  `src/tbot/llm/console_history.py:46`) must not both still read `"no_data"`
  after the close run.
- The "quiet success" fix: `_run_daily_review` (`src/tbot/llm/shadow.py:1516`)
  now `raise`s `NoDailyReviewCredential` (defined `:536`, raised `:1528`) or
  `NoUsableDailyReviewPanel` (`:541`) instead of returning silently — these
  feed the existing retry machinery (`CONSOLE-RELIABILITY`, 13 Nov: up to 3
  real attempts/day before giving up, same pattern `_ask_council`'s own gate
  at `:1166`/`_run_council` at `:1259` already had).
- `console_history.record_outcome` (`:66`) is called only on a REAL concluded
  attempt (success or failure), never on a skipped day — a trading day with
  no entry at all is itself the signal something didn't run.
- Dashboard LLM Console tab renders `#lc-history-rows` with a real row for
  today, not a "no history recorded yet" placeholder.
- Feature 7 (Apply) / Feature 7b (Sell): see item 19 — full detail there,
  not duplicated here.
- Evidence read:
- **Suggested fix (if 🔴):**

### 2. Per-decision data capture + rulebooks + GEX summary (`6ecea312`, `b9ccebbb`, `d8180b4c`, `0b2bcbbe`)
- `b9ccebbb`: adds why/freshness/market-context fields to the shared
  `shadow_decision_features` table (opening_drive, macd_rsi) and to
  `long_term_decision_features`; new `signal_desk_decision_features` table,
  keyed by `(cycle_at, signal_name)` since more than one of its 10 signal
  variants can fire per cycle. Wired through `propose_signal_desk` and
  `Application._record_signal_readings`.
- `6ecea312`: new `src/tbot/llm/strategy_rulebooks.py` (143 lines, one
  plain-English rulebook per live strategy) and
  `src/tbot/llm/gex_greeks_summary.py` (858 lines) — the latter reads the
  EXISTING `gex_levels`/`chain_summary` rows (13k+ since 13 Sep), never a new
  recorder. A real bug was caught and fixed in this same commit:
  `strategy_rulebooks.py` had hard-coded opening_drive's prod threshold as
  the literal `"0.30%"`, tripping
  `test_a_hard_coded_point_three_percent_survived_the_key_change` — fixed by
  describing the default without a specific number that could drift.
- `d8180b4c`: `_OD_FEATURE_FIELDS`/`_MR_FEATURE_FIELDS` extended with the new
  `od_*`/`mr_*` columns; `load_signal_desk_decision_features` built as
  signal_desk's first-ever feature reader, replacing a "not captured yet"
  placeholder.
- `0b2bcbbe`: `strategy_window_counts` (`roundtrips.py`) — a real
  today/this-week/all-time win-loss count (all-time = no date filter at all,
  distinct from the existing 30-day "all" slice), wired into
  `/api/strategy_boxes` for all 4 strategies from each one's own full,
  unwindowed row list.
- **Known, deliberately unfinished scope** (flagged by the builder, not
  silently dropped): `long_term`'s own `why` (`LongTermDirection.why`) is
  still NOT surfaced on the dashboard — joining it by `cycle_at` against a
  round trip's fill-time `opened_at` would reproduce the exact
  decision-time/fill-time drift CLAUDE.md's point-in-time-gating rules
  reject elsewhere. Needs its own follow-up; do not report this as broken,
  it's a known gap.
- Evidence read:
- **Suggested fix (if 🔴):**

### 3. Segregation refactor, Groups A-H (`3521c3d3`..`c7ea6e80`)
- Step 1 (`3521c3d3`, test-only): `long_term` cannot read a shadow
  strategy's decision — guarded by its own test.
- Step B (`5f2a0dfb`): `long_term` reads its own direction, never
  opening_drive's.
- Step 3 (`8f6d5969`): the shared contract-selection code moved out of
  opening_drive into a neutral module.
- Step 4 (`581f1421`): one Switches table per strategy on the dashboard
  (was one shared table).
- Step E (`fabd5453`): `long_term` gets its own prediction tables and
  read-only ledger views.
- Step F (`e45f8dc1`): `long_term`'s own six files moved under
  `tbot.paper_trading`.
- Step G (`99f8d463`): the shadow strategies' own files moved under
  `tbot.shadow_learning` — this is why item 8's `drive_earn_back.py` now
  lives at `src/tbot/shadow_learning/learning/drive_earn_back.py` and
  long_term's shadow arms at
  `src/tbot/paper_trading/learning/long_term_giveback_shadow.py` /
  `long_term_trend_shadow.py` — paths moved mid-week, check the NEW paths.
- Step H (`72ed09af`): every `/api/*` route namespaced by bucket, old paths
  kept as working aliases.
- Evidence read:
- **Suggested fix (if 🔴):**

### 4. strategy_space removal (`ac1b49af`, cleanup 2026-11-12)
- No dashboard tab, API route, or settings key for `strategy_space` is
  reachable (`grep -r strategy_space src/tbot/web/static/index.html` finds
  nothing live — confirmed this already removed 623 lines from the page).
- Evidence read:
- **Suggested fix (if 🔴):**

### 5. Manual-close (`06ea1e8d`, `0247b8cb`, `01075672`, `e7d1db43`, `44ced8f5`)
- `manual_close_enabled` checked at `src/tbot/app.py:3303`. Boot-line keys
  `MANUAL_CLOSE_BOOT_KEYS` declared at `:7584`, printed via the check at
  `:7610`, naming how to disable it (`:7619`) if it's ever off.
- Applied every cycle, BEFORE the tick: `self._apply_manual_close_requests(at)`
  at `:1754`; resolved after: `self._resolve_manual_close_requests(at,
  closed_now)` at `:1775`, wrapped so a failure here never stops the cycle
  (`:1777`, caught and logged, never raised).
- No code path calls it automatically — only the CLI (`python -m
  tbot.ops.manual_close`) and, as of today, the dashboard Sell button (see
  item 19) ever write a request row.
- Evidence read:
- **Suggested fix (if 🔴):**

### 6. Daily review / council evolution (`b5fb6c03`, `a8569a40`, `0e479cd7`, `f9dde980`)
- `_ask_daily_review` (`src/tbot/llm/shadow.py:1454`) waits the documented
  15 minutes past the session's own close (constant near `:305`) before
  calling `_run_daily_review` (`:1516`) via `:1501`.
- Free-model panel first, paid fallback via `_ask_review_panel` (`:1759`,
  called from 3 sites: `:1591`, `:1619`, `:1698`) if the free panel answers
  zero times on a question — check `llm_council_paid.sqlite3` /
  `council_paid_spend` for any spend today, should be under $0.02/day.
- Today's review must reference real trades/GEX/features for each live
  strategy, not a stub paragraph.
- Evidence read:
- **Suggested fix (if 🔴):**

### 7. Shadow auto-promotion (`8a8f837a`, `7b97cee0`, `39aed690`, `ee3ea996`)
- `SHADOW_STRATEGIES` (`src/tbot/shadow_learning/learning/shadow_auto_promotion.py:185`)
  = `frozenset(tier_promotion.TUNABLE_KEYS) - {"long_term"}` — `long_term` is
  excluded by name, checked again defensively right before any write
  (belt-and-braces over the frozenset itself).
- `candidate_auto_promotion_verdict` (`:326`) grades at a 5-trade floor (not
  20 or 30 — a deliberate, dated operator choice, noisier evidence than the
  rest of this repo uses, documented as such).
- `maybe_run_nightly` (`:570`) is the nightly entry point.
- `GET /api/shadow_auto_promotions` — any promotion today is never for
  `long_term`. An empty list is a valid, expected result at this sample
  size, not a failure.
- Evidence read:
- **Suggested fix (if 🔴):**

### 8. opening_drive earn-back + long_term giveback/trend shadow (`c5825ba5`, `5888f1f6`, `ebc7de95`)
- `drive_earn_back.maybe_run_nightly` —
  `src/tbot/shadow_learning/learning/drive_earn_back.py:113` (state helpers
  `:75`/`:79`/`:96`). `GET /api/drive_earn_back` should return today's real
  eligibility snapshot, not stale from before this week.
- `long_term_giveback_shadow.record_giveback_shadow_reading` —
  `src/tbot/paper_trading/learning/long_term_giveback_shadow.py:61`
  (`giveback_shadow_rows` reader at `:110`).
- `long_term_trend_shadow.record_trend_shadow_reading` —
  `src/tbot/paper_trading/learning/long_term_trend_shadow.py:84`
  (`trend_shadow_rows` reader at `:140`).
- Both shadow modules are evidence-only by construction — confirmed they
  cannot write anything else (`*_cannot_reach_the_live_desk.py` tests). Any
  open, moved long_term lot today should have produced real rows in both.
- Evidence read:
- **Suggested fix (if 🔴):**

### 9. opening_drive 11-day shadow gap + long_term missing Greeks (`77fe2689`)
- Root cause: `_opening_drive_intents` returns `[]` the instant
  `earned_confidence` falls below the acting threshold, before
  `select_contract` ever runs — so the forward shadow loop
  (`record_forward_cycle`) never saw the cycle at all. Confirmed live before
  the fix: the strategy's last `shadow_prediction` row was from 29 Oct, 11
  days of silence, despite its own chart-gate log line proving it was
  evaluated every cycle in between.
- Fix: `_stage_confidence_refusal` re-selects the contract the drive would
  have picked (never affecting, and running after, the real `return []`)
  and stages a `ConfidenceRefusalBatch` on `state.confidence_refused`,
  consumed by `Application._record_shadow_loop` the same way
  `rich_lifted`/`arms` already are. Capped at 100 rows/day (this gate can
  fire every cycle, unlike the event-driven rich-expiry skip it mirrors).
- `_long_term_intents` now builds a real `"greeks"` entry in its order
  `meta` (the same `vega_known`/`iv_known`-guarded shape opening_drive,
  macd_rsi, signal_desk already used) — before this fix it was always `{}`.
- `long_term`'s shadow predictions should carry real Greeks fields today,
  not null; opening_drive's shadow-recording path should have rows from
  today (the 11-day gap should not recur).
- Evidence read:
- **Suggested fix (if 🔴):**

### 10. GEX/flow/chain recorder (`fe6eacc6`, `a262e197`)
- Writes once per engine cycle from the SAME snapshot `/api/market` already
  computes (never a second fetch) — GEX by strike, flow's top contracts,
  the near-the-money chain. Day-keyed JSONL, modeled on
  `tbot.storage.kronos_log`.
- **Known, stated limitation: there is NO reader yet.** This is write-only
  infrastructure by design (same honest state `RAW-FEATURE-CAPTURE` shipped
  in earlier). Do not report "nothing shows this in the UI" as broken —
  that's expected. Only check that the writer itself is actually producing
  rows with today's timestamps.
- Evidence read:
- **Suggested fix (if 🔴):**

### 11. Jev advisory + VRP shadow arm (`e5be4b4f`, `d5cb307a`) — 🔴 ALREADY FOUND BROKEN

**Jev advisory** (`e5be4b4f`) — working as designed, no issue found:
- Reads the rank=1 `shadow_prediction` row for each real proposer
  (opening_drive, macd_rsi, long_term, strategy_space-era code now moot),
  asks the pinned Jev model two closed questions over a REDACTED state
  (strategy, side, dte, rounded confidence/moneyness — never an
  occ_symbol, strike, spot, quantity or dollar figure), logs the answer to
  its own board.
- Runs only in the sidecar's own process/pass, AFTER the real cycle's own
  candidate is already recorded — structurally incapable of delaying,
  blocking or altering a real order, proven by an AST import-closure test
  covering every live-order module in both directions.
- Check today: Jev's advisory logged for real candidates, confirmed
  non-blocking (a trade fired even if Jev's logged opinion was negative, if
  that happened).

**VRP shadow arm session gate (`d5cb307a`) — CONFIRMED UNWIRED, verified
15 Nov 19:39 ET while writing this file, not something Monday needs to
discover:**
- The bug this commit describes: "Its first live day opened all 8
  structures at 02:40 ET, overnight, and every one resolved UNRESOLVABLE
  with no P&L." The fix added `_safe_to_open_structure`
  (`src/tbot/shadow_learning/research/vrp_shadow.py:376`) — refuses opening
  outside market hours, on a stale snapshot, or on a non-trading day.
- The commit's OWN message says: *"ready for the live cycle to call once
  that wiring lands separately."* That separate wiring never landed.
- **Verified by grep**: `_safe_to_open_structure` has zero callers anywhere
  in `src/` outside its own definition and its own test file.
- **Verified by reading the live call site**: `Application._run_vrp_shadow`
  (`src/tbot/app.py:2938`) checks `self.conn`, `self.engine.last_snapshot`,
  and `reached` (the OTHER half of the same commit, `flatten_reached`'s
  None-handling fix — that part IS wired, via `_vrp_flatten_reached` at
  `:2964`) — but never calls `_safe_to_open_structure` before opening a
  structure at `:2966`-`:2974`.
- **Net effect: the overnight-opening bug this commit was written to fix is
  still live right now.** If this process is running (or restarts) outside
  market hours with a fresh-enough snapshot in memory, it can still open
  VRP structures overnight exactly as the original bug described. Only the
  `flatten_reached`-returns-`None`-on-a-non-trading-day half of the fix
  actually shipped.
- Evidence read: `grep -rn "_safe_to_open_structure" --include="*.py" src/`
  (zero callers outside its own file and its own test); read
  `src/tbot/app.py:2938`-`2980` directly, confirmed no gate call before
  `_open_vrp_structure`.
- **Suggested fix:** in `Application._run_vrp_shadow`
  (`src/tbot/app.py`, around line 2965, right before building/opening a
  fresh structure), call `_safe_to_open_structure(at, snapshot, ...)` and
  skip opening (`continue`) when it returns false — the same place
  `reached` is already checked. Add a regression test asserting a shadow
  structure is NOT opened when the gate would refuse it (mirroring this
  commit's own existing gate tests, which test the gate function in
  isolation but never its absence from the real call site). Do not apply
  this yourself per the operator's standing instruction — this is written
  down for the operator to apply.

### 12. RF-3 measured-target parameter nudges (`53bba351`)
- 4 keys now produce a real, data-backed `propose_nudge` result:
  `macd_rsi_rsi_low`, `macd_rsi_rsi_high`, `macd_rsi_adx_flat`,
  `long_term_target_dte` (median of one raw feature among independent
  wins, mirroring `opening_drive_move_threshold`'s own pattern).
- **The other 4 of the original 8 stay "Insufficient" PERMANENTLY, by
  design, not just because of sample size** — do not report these as
  broken if they never clear: strategy_space's two keys are blocked by a
  structural-zero sample (strategy_space is removed) AND by being the
  pre-registered Bonferroni correction itself (nudging either would be
  p-hacking the correction); long_term's two exit-fraction keys
  (`long_term_stop_fraction`, `long_term_take_profit_fraction`) are blocked
  by causal circularity — a loss's own `pnl_pct` is already shaped by the
  CURRENT stop, so averaging it back mostly measures the existing setting
  at itself.
- `GET /api/parameter_proposals` — the 4 real keys show something other
  than "insufficient" IF enough data has accumulated; the other 4 should
  always show "insufficient" with the structural reason, not a bug.
- Evidence read:
- **Suggested fix (if 🔴):**

### 13. UI-8 near-the-money chain table (`2ff6a7af`)
- A third read-only panel on the Data tab: strike in the middle, calls
  left / puts right (OI, volume, IV, delta), nearest tradeable expiry
  within the same 8% near-the-money band `gex["by_strike"]` already uses.
- Reuses the SAME `/api/market` fetch already serving the GEX and flow
  panels — no second fetch. Unknown fields publish `None`, never `0`
  (CLAUDE.md section 2).
- Evidence read:
- **Suggested fix (if 🔴):**

### 14. LLM credential fallback (`551ef94c`)
- The dedicated `llm.env` file mechanism was REMOVED — reads straight from
  the repo's own `.env` now, per explicit operator instruction (no fallback
  complexity).
- Falls back to `OPENROUTER_API_KEY` when no distinct shadow key is usable.
  `gate.resolve_shadow_key`'s stricter contract (refuses an identical key)
  is untouched by this change.
- Boot log should state which credential source the sidecar actually used
  today (`.env`'s own shadow key vs. the fallback).
- Evidence read:
- **Suggested fix (if 🔴):**

### 15. bing_news stable-id fix (`c1837455`)
- Root cause: bing_news's `<guid>` is sometimes just the
  `apiclick.aspx`-wrapped link restated verbatim (tid included) — exactly
  as volatile as the link itself, defeating the Sept 24 stable-id fix.
  Measured before this fix: 19,005 `bing_news` rows collapsed to only 1,047
  distinct titles (18.2 rows per real story, not the intended ~1).
- Fix: `_stable_link_id` now tried first, but ONLY when the link's host is
  a known redirector (`_link_is_redirector_wrapped`) — a bare non-None
  check would have made it win over every feed's legitimate `<guid>` too.
- **Forward-fix only — the existing duplicate rows already on disk are NOT
  cleaned up.** Do not expect historical bing_news rows before this fix to
  look clean; only check that NEW rows since the fix stopped duplicating.
- Evidence read: today's bing_news rows (post-fix) should not show the same
  story with a different id on every poll.
- **Suggested fix (if 🔴):**

### 16. shadow_decision_features insert fix (`6a0bf096`)
- Root cause: `schema.sql` declared strategy_space's 6 `ss_*` columns on
  this table on 8 Nov, but no migration ever added them to the live
  database — every INSERT for every strategy raised "no column named
  ss_strength" since then, caught by a broad `except sqlite3.Error` and
  only ever logged as a warning (175 occurrences in one day's log alone,
  which is why nobody noticed).
- Fix: `_migrate_v13` (schema v12→v13), additive/defaultless, mirroring
  `_migrate_v12`'s own pattern.
- **Forward-only — rows lost between 8 Nov and this fix are gone forever,
  not recoverable, nothing to backfill.**
- Check today: row count in `shadow_decision_features` actually grows
  (confirms no regression of the same shape).
- Evidence read:
- **Suggested fix (if 🔴):**

### 17. Full regression suite
- `.venv/bin/pytest -q` — zero new failures. The known environmental flake
  (`test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output`,
  caused by an orphaned PID rewriting `docs/audit/TRACKER.md`/`RECONCILIATION.md`)
  is pre-existing and unrelated — note if it reappears, don't treat it as new.
- `ruff check` clean.
- Evidence read:
- **Suggested fix (if 🔴):**

### 18. UI / dashboard — cross-cutting render check
Ten commits touched `src/tbot/web/static/index.html` this week (`2ff6a7af`,
`8a8f837a`, `b5fb6c03`, `c5825ba5`, `581f1421`, `72ed09af`, `ac1b49af`,
`0b2bcbbe`, `d8180b4c`, `43724ed6`) — roughly +960/-717 lines, the biggest
single deletion being strategy_space's full teardown (-623 lines). Each
panel is already checked under its own feature item above; this item checks
the UI as a whole, which nothing else does.
- Load every tab in a real browser (Dashboard, Strategies, Data, Switches,
  LLM Console) and read the browser console: zero JS errors on any of them.
- Every panel added this week actually renders with real content or an
  honest empty-state message — never a blank section, a perpetual spinner,
  or `undefined`/`NaN` printed to the page: near-the-money chain table (Data
  tab), shadow auto-promotion panel, parameter council panel, Jev-advisory
  panel, daily-review panel, drive-earn-back panel, long_term
  trend/giveback-shadow panel, per-strategy Switches tables, Strategies
  page win/loss summary, LLM Console history panel (`#lc-history-rows`).
- No leftover reference to `strategy_space` anywhere in the rendered page or
  its JS (`grep -r strategy_space src/tbot/web/static/index.html` → nothing
  live; a CLAUDE.md mention is fine).
- Every `/api/*` call the page makes actually resolves (no 404s from the
  segregation-H route rename) — check the Network tab, not just that the
  page loaded.
- Re-run `scripts/verify_ui.py` and
  `tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py`
  and `tests/test_no_control_exists_anywhere_on_the_page.py` — all green.
- Evidence read:
- **Suggested fix (if 🔴):**

### 19. The 3 write-capable dashboard buttons: Sell, Apply, Reject
These are the ONLY controls that exist anywhere on this dashboard — confirmed
by `tests/test_no_control_exists_anywhere_on_the_page.py`, which pins the
exact count (3) and the exact markup of each; a 4th button of any kind, or
either of these in different markup, fails that test. There is **no Buy
button anywhere** — opening a new position from the dashboard remains
impossible, untouched by any of this.

**Sell** (`src/tbot/web/static/index.html`, built by `manualCloseButtonHtml`,
shipped `43724ed6`, "LLM-CONSOLE Feature 7b", 14 Nov 2026):
- Markup: `<button class="lc-act" data-action="sell" data-key="${s}">Sell</button>`,
  one per currently-open position row.
- Click → `POST /api/manual_close/${occ_symbol}/request`, handled by
  `_resolve_manual_close_request` (`src/tbot/web/api.py:8295`).
- That handler does **not** place an order. It inserts one row into
  `manual_close_request` via `tbot.storage.manual_close.insert_request` —
  the exact same write path the original CLI tool
  (`python -m tbot.ops.manual_close`, 9 Nov 2026) already used. It first
  rebuilds the portfolio fresh from fills (never a cached/stale view) to
  confirm the symbol is actually open, refuses if `manual_close_enabled` is
  off or the table doesn't exist yet, and refuses (never silently queues) on
  an already-pending request for the same symbol.
- The running bot picks the row up on its **next cycle** (~1 minute, no
  restart needed) via `Application._apply_manual_close_requests` →
  `Engine.manual_close_requested`, which short-circuits that one lot to
  `ExitReason.OPERATOR_MANUAL` and sells it through the **exact same
  order-building code every other exit reason already uses** — confirmed:
  never a second, parallel order-submission path.
- A restart replays nothing special: the row stays `pending` on disk until
  picked up.

**Apply / Reject** (built by `lcProposalRowHtml`, shipped `43724ed6`,
"LLM-CONSOLE Feature 7", 14 Nov 2026) — **not buy/sell at all**:
- Markup: `<button class="lc-act" data-action="apply"|"dismiss" data-key="${k}">Apply|Reject</button>`,
  one pair per pending `long_term` parameter-tuner proposal (e.g. a proposed
  change to `long_term_stop_fraction`).
- Click → `POST /api/long_term/council_proposals/{key}/apply` or `/dismiss`
  (`src/tbot/web/api.py:12822`), handled by code that re-checks
  `active_profile() == PAPER` **independently** of whatever `state.config`
  says and refuses outright on any other profile, then calls
  `tbot.learning.long_term_proposal_resolution.resolve_proposal`, which
  writes the settings row through `tbot.storage.config_sync.apply_tuned_row`
  — the same validated write path every other settings change in this repo
  uses.
- This changes a settings VALUE (a tunable parameter), never places or
  closes a trade.

**The gap to flag, not fix:** both of these are, in their own docstrings,
explicitly named as deliberate exceptions to CLAUDE.md section 7's rule
("The dashboard is read-only... Enforced by test"). Every OTHER exception
anywhere in CLAUDE.md gets a dated, explicit writeup (what changed, why,
"paper only, enforced", a rollback). **This one has none** — grepped the
live CLAUDE.md for "manual_close", "UI-7", "sell button": zero hits. This is
not something either scheduled check should try to fix; it's a documentation
decision for the operator: either write the CLAUDE.md entry this repo's own
convention requires, or reconsider whether these buttons should exist.
- Evidence read:
- **Suggested fix (if 🔴):** (N/A for the missing-CLAUDE.md-entry gap — flag
  it for the operator's decision, do not write the entry yourself.)

## Rules for whoever (or whatever) fills this in

- Never write "looks fine" without naming the exact thing read (a URL hit, a
  file path, a row count, a timestamp).
- Never mark ✅ for something not actually observed from the live host. If a
  check genuinely cannot be done (no trade fired today, data not available
  yet), mark 🟡 and say why — that is a valid, honest outcome.
- A 🔴 gets a concrete, specific suggested fix (file + what to change) —
  never a vague "investigate this."
- Several items above have a KNOWN, PERMANENT limitation stated in their own
  detail section (item 10's "no reader yet", item 12's "4 keys stay
  Insufficient forever", items 15/16's "forward-fix only") — these are not
  bugs. Do not report them as 🔴; report them as ✅ working-as-designed with
  the limitation restated, or 🟡 if something about even the limited scope
  can't be confirmed.
- Edit this file directly. Do not edit any other file. Do not run `git
  commit` or `git push`. Leave that decision to the operator.
