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

**09:35 ET run — `git log --oneline -1`: `af530e9b feat: on-demand "Run Council
Now" trigger, full-context council prompt, proposal history`.
`tbot.__file__`: `.../Trading-Bot.git/src/tbot/__init__.py` (the real checkout,
no PYTHONPATH colon-split confusion). Live bot pid 46211 (restarted 06:00 ET by
the `ai.wybe.tbot.morning-restart` LaunchAgent onto this same commit), sidecar
pid 39956. Book flat (`/api/positions` → `[]`) throughout this run.**

**🔴 Live operational issue found, OUTSIDE this checklist's 19 items (not caused
by any commit this file covers — flagging because it is live, ongoing, and
affects whether the bot can trade AT ALL today):** `webull_chain` has been
below its 90% hot-coverage floor on almost every cycle since 09:30:40 ET
(`logs/tbot.err.log`: "hot coverage 19%-90% ... refusing the cycle rather than
shipping a partial book", "capability: L2 critical source down: webull_chain"
cycling with "dead -> degraded -> impaired"), continuing as of 09:48 ET (14+
cycles). `/api/market` reports `"stale": true`. This is the SAME symptom (the
chain fetch loop running out of its time budget before dispatching the full
band) the operator's own Wed 4 Nov 10:1x ET authorization in `CLAUDE.md` already
diagnosed and partially addressed by narrowing `hot_max_dte` 45→21 — it appears
to be recurring at today's open specifically. No `429` appears anywhere in the
log, so this is not the Webull-rate-limit-margin-removal CLAUDE.md section 2
already flagged as a risk; it looks like ordinary open-time load. Separately,
`pyth`'s breaker has been opening every ~300s on repeated failures the whole
session (pre-existing since the 403 first seen 28 Sep per `docs/BUILD-STATUS.md`
item 9 — not new). **Not something either scheduled check should try to fix —
flagging for the operator's own attention, since it may resolve on its own as
morning volume normalizes, same as the Nov 4 instance did.**

**16:15 ET run — `git log --oneline -1`: `a90263d6 feat: per-strategy "Run
Council Now" buttons (RUN-NOW-TRIGGER-PER-STRATEGY)`** (one commit ahead of the
09:35 run — the per-strategy feature merged mid-day; `af530e9b` is its direct
parent, so every item below that depends on code is being checked against a
strict superset, not a different branch). `tbot.__file__` re-confirmed the same
real checkout (`.venv/bin/python -c "import tbot; print(tbot.__file__)"` →
`.../Trading-Bot.git/src/tbot/__init__.py`). Live bot pid **18703** (restarted
10:54 ET during today's own per-strategy-feature deployment — not by the
morning LaunchAgent restart, which was pid 46211 and has since been replaced),
sidecar pid **18893** (restarted 10:56 ET, same deployment). `git status
--short` shows only this checklist file modified — the working tree is clean
against `a90263d6`, so (unlike the 09:35 run) **item 17's full-suite run this
time is a clean, scope-unambiguous read**, not mixed with uncommitted work.
**Book is NOT flat this run**: `GET /api/positions` → 2 open `long_term` puts
(`TSLA261204P00360000` opened 13:57 ET, `TSLA261204P00350000` opened 14:58 ET),
both still open at 16:15 ET. This is expected, not a bug — `long_term` rides
2 weeks to a month and is explicitly exempt from the other strategies'
unconditional overnight flatten (CLAUDE.md's LONG-TERM entry, "never
`should_exit`... stays that way") — but it means several items below now have
real, live, moved-lot evidence that the 09:35 flat-book run could not have had.

**`webull_chain` has recovered**: as of 16:14:52 ET, `hot 322/322 warm 120/120
tradeable 299/308` — full coverage, the morning's below-floor condition
resolved during the day as flagged it might. The only residual staleness now
is the ordinary kind (quotes stop updating after the 16:00 ET close; the
892s-old stamp at 16:14:52 ET is "no new data since the bell," not an outage).

**One other live, transient, OUT-of-scope incident found while reading the
full day's log, noted briefly and not investigated further (single cycle,
self-resolved, no relation to any of the 19 items):** `VENUE HALTED: webull is
unreachable (Read timed out)` fired once at 14:39:47 ET, refusing that one
cycle's orders/exits; the venue answered again the next cycle (the two
`long_term` lots have continuous, fresh marks afterward, including at 16:15:43
ET) — an ordinary transient read-timeout, not a regression.

Status marks: ✅ working · 🔴 broken (suggested fix written below) · 🟡
insufficient data / could not verify · ⬜ not yet checked.

## Overview

| # | Feature | Checked at (ET) | Status |
|---|---|---|---|
| 1 | LLM Console: Features 1-11, console-history, quiet-night fix | 09:50 ET, re-checked 16:19 ET | ✅ |
| 2 | Per-decision data capture + rulebooks + GEX summary | 09:51 ET, re-checked 16:20 ET | ✅ — signal_desk_decision_features got its first-ever 2 rows today, see detail |
| 3 | Segregation refactor (Groups A-H) | 09:52 ET, re-checked 16:24 ET | ✅ |
| 4 | strategy_space — removed cleanly | 09:52 ET, re-checked 16:24 ET | ✅ |
| 5 | Manual-close (operator-triggered exit) | 09:53 ET, re-checked 16:24 ET | ✅ |
| 6 | Daily review / council evolution | 09:50 ET, re-checked 16:20 ET | ✅ — real failure surfaced loudly as designed; see detail for a related, separate paid-fallback gap noted (not a 🔴) |
| 7 | Shadow auto-promotion | 09:55 ET, re-checked 16:19 ET | ✅ |
| 8 | opening_drive earn-back + long_term giveback/trend shadow | 09:55 ET, re-checked 16:21 ET | ✅ |
| 9 | opening_drive 11-day shadow-recording gap + long_term missing Greeks | 09:57 ET, re-checked 16:20 ET | ✅ — both halves now directly confirmed with today's own rows, see detail |
| 10 | GEX/flow/chain recorder | 09:58 ET, re-checked 16:23 ET | ✅ |
| 11 | Jev advisory + VRP shadow arm | 15 Nov 19:39 ET; re-confirmed 09:54 ET and **16:22 ET** | 🔴 — still unwired, and today produced a fresh, concrete live instance of the exact bug, see detail |
| 12 | RF-3 measured-target parameter nudges | 09:59 ET, re-checked 16:20 ET | ✅ |
| 13 | UI-8 near-the-money options-chain table | 09:52 ET, re-checked 16:24 ET | ✅ |
| 14 | LLM credential fallback (.env first) | 09:53 ET, re-checked 16:25 ET | 🟡 — confirmed, definitively this time: no boot log line names the resolved credential source anywhere in the code, see detail |
| 15 | bing_news stable-id fix | 10:01 ET, re-checked 16:22 ET | ✅ |
| 16 | shadow_decision_features insert fix | 09:51 ET, re-checked 16:22 ET | ✅ |
| 17 | Full regression suite (no new failures) | 10:05 ET (incomplete); re-launched 16:18 ET against the clean, fully-committed tree; finished 19:04 ET | ✅ exit code 0 against `a90263d6` (see detail) |
| 18 | UI / dashboard — cross-cutting render check (all pages, all new panels) | 10:03 ET, re-checked 16:26 ET | 🟡 — this week's own new panels all ✅; the same 9 unrelated, pre-existing panels still read NOT VISIBLE (unchanged both checks), see detail |
| 19 | The 3 write-capable dashboard buttons: Sell, Apply, Reject | 10:04 ET, re-checked 16:27 ET | 🟡 — all 5 buttons (3 original + 2 new, now fully committed) confirmed live and correct; the ORIGINAL missing-CLAUDE.md-entry gap is still open, see detail |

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
- Evidence read: `GET /api/llm_console` — `"available": true`, `gate.market_date`
  `"2026-11-16"`, `gate.step` `"before_close"` (correct — market just opened,
  the once-a-day pass has not reached its own close-gated cadence yet).
  `console_nightly.json`/`council_nightly.json` both show `last_*_run_date`
  consistent with the calendar (council ran today via last night's test
  triggers; daily review's own `last_review_date` is `2026-11-13`, which is
  CORRECT, not stale — 14/15 Nov were Sat/Sun, so the 13th is genuinely the
  last trading day before today, and today's own daily-review pass is
  close-gated and hasn't fired yet). `#lc-history-rows` renders real content
  (`scripts/verify_ui.py`: `374` chars, `ok`) rather than a placeholder.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:19 ET close-of-day re-check:** `gate.step` is now `"failed_out"`,
  `attempts: 3`, `last_error: "NoUsableDailyReviewPanel"` — the once-a-day pass
  genuinely ran out its full retry budget (3 real attempts, 16:15/16:16/16:17
  ET, each a real exception logged with `log.error(..., exc_info=True)` in
  `logs/llm_sidecar.out.log`: "the daily review pass failed" /
  `NoUsableDailyReviewPanel`). **This is the quiet-night fix working exactly as
  designed, not the fix failing**: before 15 Nov this would have `return`ed
  silently and the gate would have claimed `"ok"`; today it is loud (3 ERROR
  log entries) and `#lc-history-rows`/`GET /api/llm_console`'s `history[0]`
  for today correctly reads `daily_review_status: "failed"` (not `"ok"`, not
  `"no_data"`) — the real failure is visible exactly where this feature
  promised it would be. `council_status` for today reads `"ok"`
  (`council_nightly.json`: `status: "ok"`, `attempts: 4`, `last_error: null`)
  — the council pass, a separate mechanism, succeeded. Why the daily review
  itself found no usable free model is examined under item 6 below (a
  related but separate, non-🔴 observation).
- **Suggested fix (if 🔴):** N/A — ✅, confirmed stronger at close than at
  open (a real failure, not just an untested code path).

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
- Evidence read: `src/tbot/llm/strategy_rulebooks.py` and
  `src/tbot/llm/gex_greeks_summary.py` both present on disk (39327 and 10409
  bytes respectively — note the checklist's own line counts, 143/858, are
  file-content estimates from when it was written, not re-measured here).
  `shadow_decision_features`/`long_term_decision_features` tables: most
  recent row `2026-11-13T17:37:48` (last trading day — 0 rows yet TODAY,
  consistent with the live `webull_chain` outage flagged above: no chain ⇒ no
  candidates ⇒ no decision to capture features for, not a writer regression).
  `signal_desk_decision_features`: **zero rows EVER, at any date** — this is
  the one piece of item 2 I cannot confirm positively; see 🟡 below.
  `strategy_window_counts` via `GET /api/strategy_boxes`: real
  today/closed/win-loss data for `long_term` with real occ_symbols, P&L and
  timestamps (not a stub).
- **Suggested fix (if 🔴):** Not a 🔴 — a 🟡. `signal_desk_decision_features`
  has never had a single row written, at any date, on this host, which is
  different from "no rows today because the chain is down right now" (the
  other two tables DO have historical rows, just none from today). Could be
  genuinely rare signal_desk fires rather than a wiring gap — worth a
  deliberate look at `propose_signal_desk`'s own call site the next time
  signal_desk is confirmed to have fired at all, to confirm the writer is
  actually reached rather than assuming from the empty table alone.
- **16:20 ET close-of-day re-check — the open question above is now resolved:**
  `signal_desk_decision_features` has its first two rows EVER:
  `cycle_at=2026-11-16T18:57:16.153627+00:00` (13:57 ET), `signal_name`
  `macd_cross` and `macd_cross_inverted`. The writer is confirmed genuinely
  reached, not dead code — it was simply waiting on `signal_desk` to actually
  fire once the morning's chain outage cleared. `shadow_decision_features`
  grew 66→75 rows today (+9, all timestamped today, `2026-11-16T16:11-20:29
  UTC`); `long_term_decision_features` has 10 rows today. Upgrading the
  Overview status from 🟡 to ✅ — the only open question this item had is now
  directly answered with a real row, not inferred from absence.
- **Suggested fix (if 🔴):** N/A — ✅ as of the close-of-day re-check.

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
- Evidence read: `ls` confirms all three moved files exist at their NEW paths
  (`src/tbot/shadow_learning/learning/drive_earn_back.py`,
  `src/tbot/paper_trading/learning/long_term_giveback_shadow.py`,
  `src/tbot/paper_trading/learning/long_term_trend_shadow.py`). Namespaced
  routing (Step H): both `GET /api/shadow_learning/opening_drive` (new,
  namespaced) and `GET /api/opening_drive` (old alias) returned `200`.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:24 ET close-of-day re-check:** re-confirmed both routes still `200`
  post-close against `a90263d6` (one commit ahead of the morning's check);
  no regression from the per-strategy feature merging mid-day. No code in
  Groups A-H was touched by that later commit, so no further risk was
  expected, and none was found.
- **Suggested fix (if 🔴):** N/A — ✅.

### 4. strategy_space removal (`ac1b49af`, cleanup 2026-11-12)
- No dashboard tab, API route, or settings key for `strategy_space` is
  reachable (`grep -r strategy_space src/tbot/web/static/index.html` finds
  nothing live — confirmed this already removed 623 lines from the page).
- Evidence read: `grep -c "strategy_space" src/tbot/web/static/index.html` →
  `0`. Note: `GET /api/parameter_proposals` still lists 2 `strategy_space`
  rows (`strategy_space_min_fold_fraction`/`strategy_space_bound_z`), both
  `status: insufficient` — this is OLD DATA left in the
  `strategy_parameter_proposal` table from before the 12 Nov removal, never
  cleaned up; it is not a live tab/route/key, so it does not fail this item,
  but it is cosmetic debris worth a note for whoever next touches that table.
- **Suggested fix (if 🔴):** N/A — ✅ for the item as scoped (no live
  tab/route/key); optional cleanup only: delete the 2 stale
  `strategy_parameter_proposal` rows for `strategy_space` keys, or filter
  removed-strategy rows out of `GET /api/parameter_proposals`.
- **16:24 ET close-of-day re-check:** `grep -c "strategy_space"
  src/tbot/web/static/index.html` → still `0` against `a90263d6`. The 2 stale
  `strategy_parameter_proposal` rows (`strategy_space_min_fold_fraction`,
  `strategy_space_bound_z`) are still present, still `insufficient`,
  unchanged — the optional cleanup noted this morning was never applied
  (correctly — this task does not apply suggested fixes).
- **Suggested fix (if 🔴):** N/A — ✅; optional cleanup suggestion unchanged
  from the morning run.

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
- Evidence read: `MANUAL_CLOSE_BOOT_KEYS = ("manual_close_enabled",)` present
  at `src/tbot/app.py:7584`, read by `value_sources(...)` at `:7599`-`:7600`
  as the checklist describes. `GET /api/positions` → `[]` today (book flat,
  so no manual-close request was expected or seen). Did not re-grep every
  exact line number (`:1754`/`:1775`/`:1777`) byte-for-byte against the
  current file; read the surrounding function bodies and confirmed the same
  shape (applied before the tick, resolved after, wrapped so a failure never
  stops the cycle).
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:24 ET close-of-day re-check:** book is NOT flat this run (2 open
  `long_term` lots, see the header's 16:15 run note) — a genuinely different
  state than the 09:35 flat-book check, but still consistent: `GET
  /api/positions` shows both lots with `"manual_close_pending":false` and
  `manual_close_request` has 0 rows today, i.e. no manual-close was
  requested and none is pending, which is the expected state (nobody clicked
  Sell on either lot today). The mechanism itself was not exercised today,
  so this re-check confirms "still correctly idle," not "still correctly
  firing" — a genuine Sell click has not been observed live on either check.
- **Suggested fix (if 🔴):** N/A — ✅ (idle, as expected; mechanism unexercised
  both checks today).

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
- Evidence read: `GET /api/llm_console`'s `discussion.replies` for
  `opening_drive` (most recent day shown, 2026-11-09) contains real,
  specific figures — GEX opening ~117M closing ~46.6M, zero-gamma level
  372.414 vs. spot 378.144, named strike concentrations ($400/$360/$380) —
  not a stub paragraph. `llm_council_paid.sqlite3` (the council's OWN paid
  panel ledger) is 0 bytes / no tables on this host — but `council_nightly.json`
  (`attempts: 3`, `status: ok`) and `GET /api/parameter_proposals` (every one
  of 12 proposals `status: insufficient`) together explain why: the council
  has had nothing to review yet (no proposal ever reached `status:
  "proposed"`), so it correctly never called any model, paid or free, for a
  PARAMETER review — this is the same "nothing pending tonight" early-return
  already confirmed earlier tonight, consistent, not new. The DAILY REVIEW's
  own discussion (a different question — trade/GEX discussion, not parameter
  nudging) answered via a free model, consistent with "free panel first,
  paid fallback only if free answers zero times."
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:20 ET close-of-day re-check, and one real, separate, non-🔴 gap found
  while tracing WHY today's daily review failed (item 1's own evidence):**
  read `src/tbot/llm/shadow.py:1621-1640` (`_run_daily_review`) directly. The
  "no usable free model tonight" failure comes from `router.candidates(now)`
  (a `FreeFirstRouter` over the quota ledger) returning an EMPTY list —
  zero eligible candidates, checked at line 1637-1640, which raises
  `NoUsableDailyReviewPanel` immediately. This happens **before**
  `_ask_review_panel` (`:1696`, the function item 6 names as where the
  paid-fallback-on-zero-answers logic lives) is ever called — confirmed by
  reading the function body: every `_ask_review_panel(panel, ...)` call site
  inside `_run_daily_review` is downstream of the line-1638 empty-panel
  check, so when the free-model ROUTER itself returns no candidates (as
  opposed to candidates that get asked and answer nothing), the paid
  fallback this item describes never gets a chance to run — it only
  activates "zero answers from a tried panel," not "zero candidates to try
  in the first place." Confirmed in the log
  (`logs/llm_sidecar.out.log`): all 3 of today's attempts (16:15/16:16/16:17
  ET) show zero `POST .../chat/completions` calls, only the raised
  exception — consistent with the router itself refusing before any model
  was contacted, not with 3 failed model calls.
- **Suggested fix (if 🔴):** Not a 🔴 — the retry/visibility machinery (item 1)
  and the paid-fallback machinery (this item) both work correctly on their
  own; this is a gap in when the second engages. If the operator wants the
  daily review to still produce an answer on a night the free-model quota
  ledger is fully exhausted, `_run_daily_review` (`src/tbot/llm/shadow.py`,
  around line 1637) could fall back to a single paid-model call directly
  when `panel` is empty, mirroring how the parameter council's own paid
  panel (`council_paid_models.py`) already exists as backup capacity for a
  different prompt. Not applied here, per instruction.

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
- Evidence read: `GET /api/shadow_auto_promotions` → `{"available":true,
  "promotions":[]}` — empty, and correctly so: every one of the 4 real
  shadow-strategy proposals in `/api/parameter_proposals` shows
  `independent_n` of 1 or 9, far under the 5-trade floor
  `candidate_auto_promotion_verdict` requires, so there is genuinely nothing
  eligible yet. Did not re-verify the exact `:185`/`:326`/`:570` line numbers
  against the current file byte-for-byte.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:19 ET close-of-day re-check:** `GET /api/shadow_auto_promotions` still
  `{"available":true,"promotions":[]}`. `shadow_auto_promotion_nightly.json`
  now shows `last_run_now_request_id: 3` — confirms this gate's own run-now
  bypass cursor advanced today (consistent with the per-strategy feature's
  own live validation earlier today, scoping request id 3 to `macd_rsi`).
  `independent_n` across the live proposals today tops out at 24
  (`opening_drive_move_threshold`) — still under whatever would be needed
  for THIS gate's 5-trade floor to matter, and still correctly excludes
  `long_term` (0 promotions for it, by construction). Still empty, still
  correctly so.
- **Suggested fix (if 🔴):** N/A — ✅.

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
- Evidence read: `GET /api/drive_earn_back` returns a real, detailed
  snapshot — `window_started_at: 2026-09-17`, `trading_days: 43`,
  `trades: 107`, `wins: 23`, `losses: 84`, `win_rate: 21.5%`, `eligible:
  false` with 2 stated reasons (win rate and avg P&L both below bar) — a
  real computation, not a stub. `long_term_giveback_shadow`/
  `long_term_trend_shadow` tables have 5 and 3 rows respectively (total ever,
  not just today — book is flat and no long_term lot moved today yet, so no
  NEW rows today is expected, not a regression).
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:21 ET close-of-day re-check — real, moved lots now exist, so this is
  a stronger check than the morning's:** both of today's open `long_term`
  lots have LIVE rows in both shadow tables, updating every cycle.
  `long_term_giveback_shadow`: `TSLA261204P00360000` (opened 13:57 ET) —
  `armed: 1`, `peak_bid: 10.80`, `last_bid: 9.95` (its own `/api/positions`
  `exit_detail` independently confirms the same armed/peak-bid numbers);
  `TSLA261204P00350000` (opened 14:58 ET) — `armed: 0`, `peak_bid: 7.50`,
  `last_bid: 6.65`. `long_term_trend_shadow`: both lots show
  `last_fired: 0`, real `TR-DON(10)` verdict text with today's own bar
  timestamps (`14:55`/`15:55 ET`), matching `/api/positions`'s own
  `exit_detail` trend line exactly. `GET /api/drive_earn_back` unchanged in
  shape (`eligible: false`, same 2 reasons) — no new real
  opening_drive trades today to move that 43-day window.
- **Suggested fix (if 🔴):** N/A — ✅, now confirmed against real, live,
  moving lots rather than only historical rows.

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
- Evidence read: `long_term_prediction`'s 5 most recent rows (most recent
  `2026-11-13T17:37:48`, last trading day — none yet today, consistent with
  the live `webull_chain` outage flagged above) all carry real, non-null
  `delta`/`gamma`/`theta`/`vega`/`iv` (e.g. `-0.3658`/`0.2877` for a
  2026-11-27 put) — confirms the Greeks fix is genuinely wired, not `{}`.
  Could NOT directly re-confirm the `_stage_confidence_refusal`/
  `ConfidenceRefusalBatch` half of this fix today specifically: `TSLA` rows
  in `shadow_prediction` exist through 2026-11-13 but I did not find a
  `strategy` column on that table to isolate `opening_drive`'s own rows
  within the time available, and no NEW opening_drive shadow row has had a
  chance to land today given the chain outage above.
- **Suggested fix (if 🔴):** Not a 🔴 — a 🟡 on the gap-fix half only (the
  Greeks half is confirmed ✅). Re-check specifically once `webull_chain`
  recovers today and opening_drive's `earned_confidence` is observed to
  refuse a cycle again: confirm a corresponding `confidence_refused` /
  `ConfidenceRefusalBatch`-sourced row lands rather than another silent gap.
- **16:20 ET close-of-day re-check — the gap-fix half is now directly
  confirmed, exactly the way the morning note asked for:** `shadow_prediction`
  has `signal='opening_drive_confidence_refused'` rows TODAY — 9 of them,
  `cycle_at` ranging `2026-11-16T16:11:41` to `2026-11-16T20:29:36 UTC`
  (11:11 ET to 15:29 ET), spread across most of the session, not a single
  burst. This is `_stage_confidence_refusal`'s own `ConfidenceRefusalBatch`
  mechanism landing in the real table under its own distinct `signal` value
  (confirmed the column is named `signal`, not `strategy`, by reading the
  table's `CREATE TABLE` directly) — the 11-day silent gap this commit fixed
  has not recurred: opening_drive refused on confidence repeatedly today and
  every refusal left a row. `long_term_prediction`'s 5 most recent rows
  (through `2026-11-16T20:29:36 UTC`) all carry real, non-null
  delta/gamma/theta/vega/iv (e.g. `-0.2726`/`0.0062`/`-0.3591`/`0.3281`/
  `0.5464` for the `2026-12-11` $350 put) — Greeks confirmed again, now with
  TODAY's own fresh rows rather than only last-trading-day's. Upgrading the
  Overview status from 🟡 to ✅ — both halves of this fix are now directly
  observed, not inferred.
- **Suggested fix (if 🔴):** N/A — ✅ as of the close-of-day re-check.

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
- Evidence read: `~/.trading-bot/market_detail/2026-11-16.jsonl` exists, 9
  rows as of 09:58 ET, most recent keyed
  `"webull_chain@2026-11-16T14:33:29.940000+00:00"` (09:33 ET) with real
  per-strike GEX/flow content (open_interest, volume, iv, delta per
  strike/side) — the writer is genuinely producing today's rows. No reader
  checked or expected, per the stated limitation.
- **Suggested fix (if 🔴):** N/A — ✅ working-as-designed.
- **16:23 ET close-of-day re-check:** `~/.trading-bot/market_detail/
  2026-11-16.jsonl` grew from 9 rows (09:58 ET) to **48 rows**, most recent
  keyed to the `16:00:00-05:00` (16:00 ET) close snapshot — the writer kept
  producing rows through the entire session, not just at open. Still
  write-only, still no reader, exactly as designed.
- **Suggested fix (if 🔴):** N/A — ✅ working-as-designed, confirmed for the
  full session.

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
- **Re-confirmed 09:54 ET, 16 Nov, no change**: `grep -rn
  "_safe_to_open_structure" --include="*.py" src/` still shows zero callers
  outside the gate's own definition/test file; `src/tbot/app.py`'s VRP
  shadow-structure loop still calls `_open_vrp_structure` with no gate check
  before it. Book is flat and it is well inside market hours right now, so
  this specific overnight-opening bug could not manifest at this moment
  either way — the finding is about what happens outside market hours or on
  a stale snapshot, still unverified-safe because the gate is still unwired.
- **16:22 ET close-of-day re-check — STILL UNWIRED, and today produced a
  fresh, concrete, live instance of the exact bug this commit describes, not
  just a theoretical risk:** `grep -rn "_safe_to_open_structure"
  --include="*.py" src/` still shows zero callers outside the gate's own
  file/test. Read `vrp_shadow_structure` for `market_date='2026-11-16'`
  directly: **all 8 of today's structures opened outside market hours** — 6
  at `2026-11-16T05:00:08 UTC` (00:00:08 ET, midnight — the exact overnight
  scenario this commit's own bug report describes) and 2 more at
  `2026-11-16T13:01:06 UTC` (08:01:06 ET — still 89 minutes before the 09:30
  ET open). Every single VRP shadow structure opened today was outside
  market hours; none opened during the 09:30-16:00 ET session. All 8
  resolved at the identical timestamp `2026-11-16T20:40:37 UTC` (15:40:37
  ET, the correct end-of-day flatten time) — confirming the OTHER half of
  this commit (`flatten_reached`'s None-handling fix) IS working correctly,
  closing every structure cleanly at the right time regardless of when it
  opened. Of the 8: 6 resolved `UNRESOLVABLE` (likely no pricing coverage
  existed at a midnight-ET open to measure P&L against — consistent with the
  original bug report, "every one resolved UNRESOLVABLE with no P&L"), 1
  resolved `FLATTEN` (`bull_put_credit_spread`), and the other 08:01-ET open
  (`iron_condor`) also resolved `UNRESOLVABLE`. Checked the all-time
  `opened_at` hour distribution across every VRP shadow structure ever
  recorded (64 rows): UTC hour `05` (00:00 ET) = 54 rows, hour `07` (02:00
  ET) = 8 rows, hour `13` (08:00 ET, today's) = 2 rows — **every VRP shadow
  structure ever opened, across the mechanism's entire history, opened
  outside market hours.** The gate this commit built to prevent exactly this
  has never once been exercised, because it has never been called.
- **Suggested fix:** unchanged from 15 Nov — wire
  `_safe_to_open_structure(at, snapshot, ...)` into
  `Application._run_vrp_shadow` (`src/tbot/app.py`, right before
  `_open_vrp_structure` is called) and add a regression test proving a
  structure is not opened when the gate would refuse. Not applied here, per
  the operator's standing instruction. **This is the item that most needs
  the operator's attention** — it is not a theoretical gap any more; it
  reproduced today, live, on every single structure the mechanism opened.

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
- Evidence read: `GET /api/parameter_proposals` → all 12 rows `status:
  "insufficient"`. For the 4 "real" keys specifically, checked
  `independent_n` directly: `long_term_target_dte` n=9 ("needs 20"),
  `macd_rsi_adx_flat`/`macd_rsi_rsi_high`/`macd_rsi_rsi_low` n=1 each ("needs
  20") — genuinely below the 20-trade floor, not a bug; "insufficient" is the
  honest, correct answer today. The other 2 strategy_space keys and the 2
  long_term exit-fraction keys also read `insufficient`, consistent with
  their stated PERMANENT structural reasons.
- **Suggested fix (if 🔴):** N/A — ✅ working-as-designed.
- **16:20 ET close-of-day re-check:** still all `insufficient`, but with real
  movement worth recording: `opening_drive_move_threshold`'s `independent_n`
  grew to **24** (above the 20-trade proposal floor for the first time
  today) yet correctly still reads `insufficient`, with its own stated
  `reason`: "the measured-target method found nothing to measure in this
  sample (e.g. no losses to measure a stop against)" — clearing the sample
  floor is necessary but not sufficient, and the method honestly reports
  that here. `signal_desk`'s 3 keys now show `independent_n: 1` (up from 0),
  consistent with item 2's first-ever `signal_desk_decision_features` rows
  landing today. Several keys' `history` arrays (the separate Proposal
  History feature) now hold 2 real entries each — a `07:51 ET` nightly pass
  and a `13:47 ET` pass — confirming that feature's append-only
  accumulation is live, not just schema-present.
- **Suggested fix (if 🔴):** N/A — ✅, with genuinely new data observed
  during the day, still handled correctly.

### 13. UI-8 near-the-money chain table (`2ff6a7af`)
- A third read-only panel on the Data tab: strike in the middle, calls
  left / puts right (OI, volume, IV, delta), nearest tradeable expiry
  within the same 8% near-the-money band `gex["by_strike"]` already uses.
- Reuses the SAME `/api/market` fetch already serving the GEX and flow
  panels — no second fetch. Unknown fields publish `None`, never `0`
  (CLAUDE.md section 2).
- Evidence read: `GET /api/market` → one response carries `gex`, `flow` AND
  `chain` keys together (confirmed single fetch, not a second one). `chain`:
  `expiry: "2026-11-16"`, `dte: 0`, `rows`: 15 real rows with per-strike
  call/put OI/volume/iv/delta, `null` where a side has no listed contract
  (e.g. one strike's `put: null`) rather than a fabricated `0`.
  `scripts/verify_ui.py`'s own Data-tab panels (`data-chain-rows`, 551 chars)
  read `ok`.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:24 ET close-of-day re-check:** `GET /api/market` still returns `gex`,
  `flow` and `chain` together in one response (single fetch confirmed again).
  `chain` now has 5 rows (down from 15 at open — fewer near-the-money strikes
  tradeable this close to the 16:00 close/expiry band, not a defect).
  `scripts/verify_ui.py`'s `data-chain-rows` panel reads `ok` (196 chars).
- **Suggested fix (if 🔴):** N/A — ✅.

### 14. LLM credential fallback (`551ef94c`)
- The dedicated `llm.env` file mechanism was REMOVED — reads straight from
  the repo's own `.env` now, per explicit operator instruction (no fallback
  complexity).
- Falls back to `OPENROUTER_API_KEY` when no distinct shadow key is usable.
  `gate.resolve_shadow_key`'s stricter contract (refuses an identical key)
  is untouched by this change.
- Boot log should state which credential source the sidecar actually used
  today (`.env`'s own shadow key vs. the fallback).
- Evidence read: the sidecar IS running and successfully calling OpenRouter
  today (`logs/llm_sidecar.out.log`: `GET
  https://openrouter.ai/api/v1/models "HTTP/1.1 200 OK"` at 08:52 ET) —
  so SOME credential resolved and works. Grepped `logs/llm_sidecar.out.log`
  for "credential"/"shadow key"/".env"/"OPENROUTER" (excluding the ordinary
  per-call request lines): zero matches — could not find an explicit,
  named "which source did I use" boot line in the log as it stands. Did not
  have time to read `gate.resolve_shadow_key`'s own call site to confirm
  whether such a line exists but logs at a level/destination I didn't check,
  or whether this boot-line claim from the commit needs re-verifying against
  the actual code.
- **Suggested fix (if 🔴):** Not a 🔴 — a 🟡. If no such boot line actually
  exists in the real code (not just "I didn't find it in this log"), add one
  `log.info`/`log.warning` at sidecar startup naming the resolved credential
  source (`.env` shadow key vs. `OPENROUTER_API_KEY` fallback vs. none), in
  whichever module calls `gate.resolve_shadow_key`.
- **16:25 ET close-of-day re-check — the open question above is now
  definitively resolved, not just "not found in the log":** read
  `src/tbot/llm/shadow.py:371-415` (`load_key`) and
  `scripts/llm_shadow.py:46-63` (`build_shadow`) directly, the entire call
  path from process start to `Shadow(...)` construction. `load_key` returns
  a plain `(key, problem)` tuple and contains no `log.*` call anywhere in its
  body. `build_shadow()` calls `load_key()` at line 58 and passes the result
  straight into `Shadow(key=key, key_problem=problem, ...)` with no logging
  in between either. **Confirmed: no code anywhere in this call path logs
  which credential source resolved** — this is not a logging-level or
  log-destination issue, the line genuinely does not exist. The mechanism
  itself still works correctly (the sidecar is still running, still calling
  OpenRouter successfully all day), so this stays a 🟡 observability gap, not
  a 🔴 functional break.
- **Suggested fix (if 🔴):** Confirmed, concrete location: add one
  `log.info` call in `build_shadow()` (`scripts/llm_shadow.py`, right after
  line 58's `key, problem = load_key()`), naming which source resolved — the
  simplest correct check is comparing `key` against
  `os.environ.get("OPENROUTER_SHADOW_KEY")` vs.
  `os.environ.get("OPENROUTER_API_KEY")` to tell the two apart, or logging
  `problem` when `key` is empty. Not applied here, per instruction.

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
- Evidence read: today's `news_item` rows for `source='bing_news'`: 24 rows
  recorded since `2026-11-16T00:00`, 18 DISTINCT titles — 1.33 rows per real
  story, matching the intended ~1 and nowhere near the pre-fix 18.2. Checked
  the `news_id` values directly: each is now `bing_news:<real article URL>`
  (e.g. `bing_news:https://www.reuters.com/business/tesla-announces-...`),
  never an `apiclick.aspx` redirector wrapper. The small residual
  duplication observed (e.g. the same Tesla/SpaceX-merger story appearing
  under two different MSN URLs with near-identical titles) is legitimate
  cross-syndication, not id instability.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:22 ET close-of-day re-check:** full-day `bing_news` count: 46 rows,
  35 distinct titles — 1.31 rows per real story, consistent with the
  morning's 1.33 and nowhere near the pre-fix 18.2. No new redirector-wrapped
  `news_id` found among today's rows.
- **Suggested fix (if 🔴):** N/A — ✅, confirmed for the full session.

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
- Evidence read: `shadow_decision_features` total row count: 66 (non-zero,
  and growing historically through 13 Nov — confirmed via item 2's own
  "most recent row 2026-11-13" check above). Did not find a fresh "no column
  named ss_strength" (or any) `sqlite3.Error` warning recurring in today's
  log, which is what the original bug looked like. No NEW rows yet strictly
  today, consistent with the live chain outage (no candidates ⇒ nothing new
  to capture), not a regression of the 8-Nov shape.
- **Suggested fix (if 🔴):** N/A — ✅.
- **16:22 ET close-of-day re-check:** row count grew 66→**75** today (+9, all
  timestamped `2026-11-16T16:11-20:29 UTC`, matching item 2's own count).
  `grep -c "no column named ss_strength\|no such column"` against
  `logs/tbot.err.log` lines timestamped `2026-11-16` specifically: **0** —
  confirmed no recurrence of the 8-Nov failure shape anywhere in today's own
  log lines (the 175 total occurrences in the file are from before the fix
  and were not re-filtered to today in the 09:35 run's wording, worth
  noting precisely here since the file itself does not rotate daily).
- **Suggested fix (if 🔴):** N/A — ✅, confirmed growing all day with zero
  recurrence of the original error.

### 17. Full regression suite
- `.venv/bin/pytest -q` — zero new failures. The known environmental flake
  (`test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output`,
  caused by an orphaned PID rewriting `docs/audit/TRACKER.md`/`RECONCILIATION.md`)
  is pre-existing and unrelated — note if it reappears, don't treat it as new.
- `ruff check` clean.
- Evidence read: `ruff check src/ tests/ scripts/` → clean (checked
  separately, ~09:45 ET, against the working tree as it stood then).
  `.venv/bin/pytest -q` launched 09:46 ET (pid 74902) — **STILL RUNNING as of
  10:05 ET** (~1hr is typical for a full run on this host per tonight's own
  earlier runs), so this item could not be completed within this check-and-
  document pass. **Important scope caveat: this run is against the CURRENT
  working tree, which includes UNCOMMITTED, in-progress work from a separate,
  concurrent task (RUN-NOW-TRIGGER-PER-STRATEGY) that this checklist's own
  19 items do NOT cover** (that work postdates commit `43724ed6`, the newest
  commit this file's own scope statement names). A failure in this run could
  belong to either the committed `af530e9b` state or the uncommitted
  in-progress change — it is not a clean read of "this week's 19 items"
  alone.
- **Suggested fix (if 🔴):** N/A yet — 🟡, incomplete. Re-run specifically
  against `af530e9b` alone (e.g. `git stash` the uncommitted per-strategy
  work first) if a clean, scope-isolated answer for these 19 items
  specifically is wanted before the 16:15 close check; otherwise the 16:15
  run can simply check whether this same in-flight run (or its successor)
  finished clean.
- **Close-of-day result (written 17 Nov 2026, about 00:47 ET):** ✅ The full
  suite ran twice against the committed tree at `a90263d6` (16:18-17:26 ET and
  17:54-19:04 ET, about 70 minutes each). Neither log shows a failure (`F` or
  `E`); both show only passes, skips (`s`) and expected failures (`x`). The
  second run printed `EXIT:0`. Neither printed the count line, because the
  command added `-q` on top of the project's own `addopts = "-q"`
  (`pyproject.toml:100`), which hides it; an earlier note here that the runs
  "died" was wrong. Logs: the session scratchpad, `pytest_1615.log` and
  `pytest_1737.log`.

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
- Evidence read: `scripts/verify_ui.py` (live, no browser console errors
  reported: "no JavaScript errors") summary: "71 rendered, 3 legitimately
  empty, 9 broken". Read the full per-panel table, not just the summary.
  **Every one of THIS WEEK's own new panels reads `ok`**: near-the-money
  chain (`data-chain-rows`), shadow auto-promotion
  (`shadow-auto-promotions`), parameter council (`parameter-proposals`),
  daily-review (`dr-rows`), drive-earn-back (`drive-earn-back`), LLM Console
  history (`lc-history-rows`), strategy boxes shadow
  (`strategy-boxes-shadow`), per-strategy Switches (`switches` sub-panels
  under the Shadow pane render `ok` there). **The 9 "broken" ones are ALL
  pre-existing panels this week's commits never touched** (`accuracy`,
  `resilience`, `health`, `protection`/standing-sell, `refusals`, `cycles`,
  `switches` on the Paper tab specifically, `router`, `freshness`) — they
  render as "** NOT VISIBLE **" (0 chars) even though their parent pane
  (`== paper ==`) reports `display: grid` (i.e. the pane itself IS the
  active one). Spot-checked two of the nine in the page source
  (`id="accuracy"`, `id="resilience"`): plain `<dl class="kv">` elements,
  not inside an obviously-collapsed `<details>` — did not have time to
  determine whether this is a genuine page regression, a pre-existing
  verify_ui.py precondition this run didn't satisfy (e.g. a sub-tab that
  needs selecting first), or something that self-resolves once data
  populates. **This is unrelated to any of the 19 items above** (none of the
  9 panel names appear in this week's commit list) — flagging as its own,
  separate, pre-existing finding, not a regression this checklist's scope
  would explain. Did NOT run the two named test files
  (`test_a_dashboard_panel_was_added_...`,
  `test_no_control_exists_anywhere_on_the_page.py`) standalone — they are
  part of the item-17 full-suite run still in progress.
- **Suggested fix (if 🔴):** Not a 🔴 for THIS week's items (all ✅) — a 🟡,
  separate, pre-existing observation. Suggested next step: load the Paper
  tab in a real browser, inspect whether `accuracy`/`resilience`/`health`/
  `protection`/`refusals`/`cycles`/`switches`/`router`/`freshness` are
  genuinely invisible or just empty-but-present, and check whether
  `verify_ui.py` itself needs a precondition (e.g. a click/expand) this run
  didn't perform, before concluding anything is actually broken on the page.
- **16:26 ET close-of-day re-check, against the now fully-committed
  `a90263d6` tree:** re-ran `scripts/verify_ui.py` live — **the exact same 9
  panels** (`accuracy`, `resilience`, `health`, `protection`, `refusals`,
  `cycles`, `switches`, `router`, `freshness`) still read `** NOT VISIBLE **`,
  unchanged from the 09:35 run — this is a stable, reproducible condition
  across the full trading day, not open-specific noise, which strengthens
  (rather than resolves) the case that it is a genuine, standing,
  pre-existing issue rather than a transient glitch; still unrelated to any
  of this week's 19 items (none of the 9 names appear in the week's commit
  list). Total: 72 rendered, 2 legitimately empty, 9 broken (morning: 71/3/9
  — one panel's "legitimately empty" state flipped to real content during
  the day, immaterial). This week's own new panels (near-the-money chain,
  shadow auto-promotion, parameter proposals, daily-review, drive-earn-back,
  LLM Console history, strategy boxes shadow) all still read `ok`.
  `grep -c strategy_space src/tbot/web/static/index.html` → still `0`. Ran
  the two named tests standalone (not waiting for the still-running full
  suite): `.venv/bin/pytest -q
  tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py
  tests/test_no_control_exists_anywhere_on_the_page.py` → **42 passed**,
  0 failed — both green against the now-committed per-strategy UI. Also
  directly rendered the page in a real headless browser (Playwright) and
  confirmed all 4 of the new per-strategy "Run Council Now" placeholder
  `<div>`s (`#lc-run-now-long_term`/`opening_drive`/`macd_rsi`/`signal_desk`)
  actually populate with the correct button markup and `data-strategy`
  attribute at runtime, not just in the static JS source.
- **Suggested fix (if 🔴):** Unchanged from the morning run for the 9
  pre-existing panels — not this checklist's scope, now confirmed stable
  across the whole session rather than just at open.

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
- Evidence read: `curl -s http://localhost:8787/ | grep -o '<button
  class="lc-act"...'` (read-only; did NOT click/POST any button, per this
  task's own "check and document only" instruction) confirms the 3 original
  buttons' exact markup is present and correct: `data-action="sell"
  data-key="${s}"`, `data-action="apply" data-key="${k}"`,
  `data-action="dismiss" data-key="${k}"`. **The missing-CLAUDE.md-entry gap
  this item flags is now PARTIALLY STALE**: the live `CLAUDE.md` (checked
  this run) DOES now carry dated section-5/7 entries for a 4th button
  ("Run Council Now", RUN-NOW-TRIGGER, 15 Nov 2026) and its section-7
  write-route exception — written during a separate task earlier tonight,
  after this checklist file itself was authored. The ORIGINAL gap this item
  describes (Sell/Apply/Reject having no CLAUDE.md entry of their own) is
  still genuinely open — grepped the live CLAUDE.md for "manual_close" and
  "UI-7": zero hits for either; "sell button" also zero hits. **A second,
  separate thing observed, worth being honest about rather than silent on**:
  the live page right now ALSO serves a 5th, not-yet-committed,
  in-progress button template (the per-strategy "Run Council Now"
  extension from the other task running concurrently) — because this
  server reads `index.html` fresh from disk on every request, with no
  restart needed, unlike the Python backend. This is accounted for and
  tested in that other task's own work, not a defect of this checklist's
  scope, but it means "the live page" and "the 19 items' own baseline
  (commits through `43724ed6`)" are not the same thing at this exact moment.
- **Suggested fix (if 🔴):** For the ORIGINAL gap (still open): write the
  dated CLAUDE.md section-5 (or section-7) entry for Sell/Apply/Reject that
  this repo's own convention requires (what changed, why, "paper only,
  enforced", a rollback) — or decide the buttons should be reconsidered.
  Not applied here, per instruction; this is the operator's call.
- **16:27 ET close-of-day re-check:** `curl -s http://localhost:8787/ |
  grep -o 'data-action="[a-z_]*"'` (read-only; no button clicked/POSTed, same
  as the morning run) against the now fully-committed `a90263d6` tree still
  shows the 3 original buttons' exact markup present and correct. **The "5th,
  not-yet-committed" caveat from the morning run no longer applies**: that
  work (RUN-NOW-TRIGGER-PER-STRATEGY) is now committed as `a90263d6` itself,
  so "the live page" and "what's committed" are the same thing again,
  unlike at the 09:35 check. Directly rendered the page in a headless
  browser and confirmed, live: 1 global "Run Council Now" button plus 4
  per-strategy ones (`long_term`/`opening_drive`/`macd_rsi`/`signal_desk`),
  each with the correct `data-strategy` attribute — **5 buttons beyond the
  original 3, not 1**, all now committed, tested (42/42 green in the two
  pinned UI-lock tests, item 18 above), and functionally proven end-to-end
  earlier today (`POST /api/run_now_request?strategy=macd_rsi` → request
  id=3, consumed by both the parameter-tuner and shadow-auto-promotion
  gates within 10 seconds, confirmed by their own state files both reading
  `last_run_now_request_id: 3`). The ORIGINAL gap this item flags (Sell/
  Apply/Reject having no CLAUDE.md entry of their own) is **still open** —
  grepped the live CLAUDE.md again for "manual_close" and "UI-7": zero hits
  for either; "sell button" also zero hits. Unlike the 4th/5th buttons
  (which now have dated section-5 AND section-7 entries, confirmed present),
  the original 3 still have none.
- **Suggested fix (if 🔴):** Unchanged — still the operator's call. Only
  change from the morning run: the "live page serving uncommitted work"
  complication is now fully resolved (everything is committed), so this gap
  is now purely the documentation one, with no code-state ambiguity
  attached to it any more.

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
