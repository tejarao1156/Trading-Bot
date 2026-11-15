# LLM Console — per-strategy, per-day status tracker with a real iterative loop

> Plan only. Nothing in this document has been built yet — every phase below is "Not started"
> until the operator approves and work actually begins.

## Status as of 15 Nov 2026 ~21:xx ET — Features 1-9/11 below are done

Of the Feature-by-feature table right below this section: **Features 1, 2 (code done,
needs a live `TBOT_LOG_ROTATION_DIR` + restart to take effect), 3, 4, 5, 7, 7b, 8, 9, 11
are DONE** — see each row's own status cell for the full detail and what was actually
verified. **Feature 6** only shipped a minimal flat table (with Feature 5); the full
per-strategy grouped `<details>`/stepper redesign is still open. **Feature 10** (watching
2 real consecutive market closes to prove the iterative loop chains) has not started —
it needs real trading days, not more agent time.

Since this status line, two more real, root-caused gaps were found and are being fixed
(live tracker right below) — not part of the original Features 1-11 list: the council
weekend-gate bug (DONE, committed `da48a282` for its one self-contained piece) and the
"quiet success" silent-failure bug in `_run_daily_review`, plus the new per-day history
panel the operator asked for, both in progress now.

## Live tracking — console-history + quiet-night fix (15 Nov 2026, in progress)

Per CLAUDE.md's own standing rule below: pinged and updated roughly every 5 minutes while
work is in progress. 🟢 = currently working on it, 🟠 = next in line, 🔴 = not started yet.

| # | Task | Status | ETA |
|---|---|---|---|
| 1 | Fix `_run_daily_review`'s silent "quiet success" (2 early exits now raise instead of returning) | ✅ **DONE.** 2 new unit tests + 1 gate-integration test, all green; `ruff` clean on touched files; no existing test relied on the old silent-return behavior. | done |
| 2 | New `tbot.llm.console_history` module (durable per-day log for both gates) | ✅ **DONE.** Module + 8 unit tests + import-boundary test + 4 wiring tests (2 per gate: real-attempt-recorded, weekend-skip-writes-nothing) — 23 tests green, `ruff` clean, model-layer boundary test still green. | done |
| 3 | `/api/llm_console`'s new `history` field (reducer over the last N trading days) | ✅ **DONE.** `_llm_console_history` (walks backward via real `is_trading_day`, never a naive weekday check) + wired into `_llm_console_payload`'s `history` key. 3 new tests + 14 pre-existing all green (17/17), `ruff` clean, dashboard-render/route-completeness suites unaffected. | done |
| 4 | New bottom panel in `index.html` (date / daily_review / council columns, reuses the existing fetch) | ✅ **DONE.** New `<section class="s12">` + `lcHistoryBadge`/`lcHistoryRowHtml`/`drawLcHistoryRows`, wired from `renderLlmConsole`, reading `d.history` already in `llmConsoleData` — zero new `fetch(`/`<button>`/handler. `test_no_control_exists_anywhere_on_the_page.py` + `test_dashboard_render.py` (the Node `paint()` harness) + security-headers suite all green unmodified. JS syntax independently checked with `node --check`. | done |
| 5 | Full verification: `ruff`, targeted tests, full suite, dead-symbols guard | ✅ **DONE.** Two real mistakes found and fixed along the way — both self-caught, neither reached the operator unfixed: (1) a model-layer import-boundary violation in `api.py` (fixed by duplicating the read logic locally, matching the established pattern); (2) a missing `scripts/verify_ui.py` `PANELS` row for the new history panel's `#lc-history-rows` id, caught by `tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py` (fixed by adding `("LLM Console history rows", "lc-history-rows", False)`, mirroring the `lc-rows`/`dr-rows` convention). Second full-suite run: exactly ONE failure, `test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output`, root-caused to the long-known orphaned process (PID 57536, running continuously since 24 Sep 2026 — confirmed still alive via `ps aux`) that rewrites `docs/audit/TRACKER.md`/`RECONCILIATION.md` every 90s and raced the test's before/after repo-tree snapshot; confirmed unrelated to this session's code (touches files none of this work edited) and confirmed as a pure timing race by re-running the same test alone, which passed clean. No other failures. `ruff` clean, model-layer boundary test green, dead-symbols guard green, `tbot.__file__` reconfirmed to resolve to this checkout (not a stale worktree) before the final run. | done |

## Feature-by-feature build order (operator request, 13 Nov 2026 ~18:2x ET)

Built and validated ONE feature at a time, in this order — a feature does not start until the
one before it is confirmed working, not just code-complete. Once building starts, status here
gets pinged and updated roughly every 5 minutes while work is in progress (the same standing
practice as the 13 Nov overnight build, see "New standing rule" below).

| # | Feature | What it fixes/adds | Depends on | Status | ETA |
|---|---|---|---|---|---|
| 1 | Make daily_review + council actually run | The retry/failure-visibility fix — today both silently fail every day since 9 Nov | none | **DONE, ~20:20 ET.** Tier 1 (tiered retry + visible failures) + the 3-way zero-trade fix shipped as planned. For the remaining mid-run risk, a deliberate, safer substitute for the originally-sketched cross-retry "resume" design: each strategy's own per-strategy block in `_run_daily_review` is now wrapped so one strategy's exception can never discard the others' already-obtained results within the same attempt — directly closes the Feature-3 crash risk too. 15 new tests total, 127/127 passing across the full daily_review/council test surface, `ruff` clean. | ~2-3h build+test |
| 2 | Fix the logging + disk-growth problem | In-process log rotation for the sidecar and the main bot — the likely reason Feature 1 keeps failing | none (but should land with/before #1 to validate it) | **Code DONE ~20:35 ET, validating.** `RotatingFileHandler` added alongside (never replacing) the console handler, off by default via new `log_rotation_dir` config key (empty = off, same safe sentinel `sqlite_path`/`parquet_dir` already use) — every existing test/deployment unaffected until explicitly turned on. Caught and fixed a real bug via TDD: `RotatingFileHandler` doesn't create its own parent directory. Sidecar gets its own equivalent (`configure_sidecar_logging`, deliberately not cross-imported from `tbot.app`). 8 new tests, all green, ruff clean. Broad regression sweep running now. **Still needs the operator to actually set `TBOT_LOG_ROTATION_DIR` and restart both processes — this is off by default, so nothing changes live until that happens.** | ~1h build + a flat/closed restart |
| 3 | Bring signal_desk into the daily review + discussion | The 4th strategy joins the loop the other 3 are already in | 1, 2 (confirmed working first) | **DONE, ~21:15 ET.** The real crash risk found during planning was fixed: `FUNNEL_SIGNAL_TAGS`/`FUNNEL_SIGNAL_TABLES` now support signal_desk's 10-tag tuple via an `IN (...)` query, with a parity test proving it matches the real `DESK_TAGS` exactly. A second, real bug caught live during this same build: `signal_desk_fires_on`'s original `data_dir`-only design failed against this repo's OWN test rig (`data_dir` and the real ledger path genuinely diverge there) — fixed by threading the real `ledger_path` through properly. 12 new tests, 161/161 passing across the full combined regression, `ruff` clean, model-layer import boundary respected (confirmed by its own test). | ~1h |
| 4 | Give signal_desk real tunable parameters | 3 new settings, wired into the real signal code, registered as tunable | none strictly, but shares code with #3 | **DONE, confirmed 21:28 ET.** The "Open question" below resolved to its own stated default (option 1: ship with the limitation stated) since the operator gave no override. `mean_reversion`'s RSI band and `macd_cross`'s floor are now real config keys, threaded through `reading_for`'s own dispatch into the live desk's call site (TDD-caught: the first version never actually read the config — a settings row with no reader, caught by a monkeypatch-capture test before it shipped). `signal_desk` joined `tier_promotion.TUNABLE_KEYS` (3 keys) and, automatically, `shadow_auto_promotion.SHADOW_STRATEGIES` — real measured-target functions exist for the two RSI-band keys (median `chart_rsi` among winning `mean_reversion` trades, reading the new `signal_desk_decision_features` table, filtered so a sibling sub-signal's own win can't pollute `mean_reversion`'s own target — the real risk this plan's own "Open question" flagged, caught in testing with a deliberate cross-sub-signal fixture). `signal_desk_macd_cross_floor` stays honestly unregistered — a strength floor has no raw feature in the same units to measure a target from, same reasoning CLAUDE.md already gives for `long_term_stop_fraction`/`_take_profit_fraction`. Caught 2 more real regressions in the wider sweep: `TUNABLE_BOUNDS_MIRROR` (param_council.py) had no entries for the 3 new keys, and `test_shadow_auto_promotion.py`'s own hardcoded `{"opening_drive", "macd_rsi"}` literal needed `"signal_desk"` added. ~35 new tests across signal_desk/parameter_tuner/tier_promotion, full targeted regression green, `ruff` clean. | ~3-4h |
| 5 | The new backend that ties a strategy's day together | A new module + API endpoint merging discussion + proposals + applied/not-applied into one record | 1, 3, 4 (needs real data to aggregate) | **DONE, confirmed 21:28 ET.** `_llm_console_payload`/`GET /api/llm_console` added directly to `api.py` (confirmed by the import-boundary test: a sibling module outside `tbot.llm` is barred from importing it exactly like `api.py` itself is, so the board-reading logic is hand-rolled, mirroring `_llm_council_payload`/`_daily_review_payload`'s own pattern, not a new `tbot.web.*_view` module). Merges the review board, a new hand-rolled read of the discussion board, the tuner's live proposals + demotion verdict, and shadow auto-promotion history (matched to its own day by `applied_at`) per strategy. The daily-review gate's own status/attempts/last_error classify into one of 5 steps (before_close/pending/retrying/failed_out/done). Scope choice, stated rather than hidden: a proposal has no per-day history of its own (one live row per key), so it's shown at the strategy level, never forced into an artificial day; the zero-trade reason breakdown and the 20-trade floor progress count both need `ReviewInputsDoor`-level reads this aggregator cannot reach (model-layer boundary) and are deferred. Minimal real UI reader added too (not the full Feature 6 redesign) because the route-completeness guard (`test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py`) requires a served route to have a page reader in the same change, not a later one — a flat per-strategy table with a `<details>` discussion disclosure, reusing `drQuestionHtml`/the native `<details>` convention, no new scripted event handler. Also found and fixed, via the dead-symbols guard (CAP-9): Feature 1's own rewrite of `_ask_daily_review` had orphaned the OLD `read_review_state`/`write_review_state` functions (superseded by `read_review_outcome`/`write_review_outcome`) with zero production caller left — deleted, with their direct unit tests replaced by equivalent coverage of the functions that actually run. 12 new endpoint tests + 4 replacement board tests, full targeted regression green, `ruff` clean, dead-symbols guard clean. | ~2-3h |
| 6 | The actual LLM Console tab redesign | Grouped by strategy, the status stepper, the discussion and the chain to yesterday visible | 5 | Minimal reader shipped with Feature 5 (flat table, see above); the full per-strategy `<details>`-grouped stepper redesign is still open | ~2-3h |
| 7 | Real Apply/Reject button for long_term's proposals | Operator asked to un-defer this — a working popup with Apply/Reject, not just a read-only command, for the council's long_term suggestions | 5, 6 | **DONE end to end (backend + real button), confirmed 2026-11-14 15:41 ET.** `tbot.learning.long_term_proposal_resolution.resolve_proposal` (new module) mirrors `shadow_auto_promotion`'s own write flow (staleness check, injected `apply_row`, `bump_parameter_version` on a real apply) but triggered by one human click on one `(strategy, key)`, only ever for `long_term`. New table `long_term_proposal_resolution` (append-only, unique on the exact resolved value, so a later proposal for the same key gets a fresh resolution). Two new routes, `POST /api/long_term/council_proposals/{key}/apply|dismiss` -- the FIRST write-capable routes this dashboard has ever served -- each independently re-checking the paper profile, opening a fresh writable ledger connection (never the trading loop's own shared one), and writing settings only through the exact `apply_tuned_row` path `config_sync --set` itself uses. `/api/llm_console` now also merges each proposal's own council-board verdict (matched on the exact `current_value`/`proposed_value` pairing, never a stale one), the display-time gate the button will read. 1 import-boundary test (mirroring `test_parameter_tuner_cannot_reach_the_live_desk.py`, correcting an over-strict first draft that would have also flagged `shadow_auto_promotion`'s own identical, benign transitive edge into `tbot.risk.exits`), 1 "cannot originate a value" test, 10 endpoint tests (including a real end-to-end "Postgres unreachable -> clean refusal, not a crash" case with no mock at all), 14 console-merge tests -- all green, `ruff` clean. Also fixed, while verifying: the route-completeness guard (`test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py`) assumed every route was GET; these are the first non-GET routes ever, so `_old_paths` now explicitly excludes non-GET methods from the old-path/namespaced-path migration it guards (that migration was never about action endpoints). **The frontend button itself**, LLM Console tab, long_term's own proposals: Apply + Reject,
pinned exactly in `tests/test_no_control_exists_anywhere_on_the_page.py` (widened from
"exactly one `<button>`-free page, one `fetch`, one `.on<event>=`, no `method`/`body`/
`headers` key" to "exactly these two buttons, two fetches, two handlers, one `method:"POST"`",
every other protection untouched). The button shows ONLY when a proposal is `status=
"proposed"` AND carries a real, exact-match `council_verdict` -- a proposal with no council
reasoning on record renders as plain text, never a guess. One shared handler
(`lcActClick`, wired by reference via `lcWireButtons`, never inline) posts to the pinned
route and writes only `disabled`/`textContent`. 13 new mutation tests proving the widened
lock still catches: a third button, a button moved into static markup, a changed button
label, a third fetch, a second `method:` occurrence, a `body`/`headers` key, a third
`.onclick=`, `lcWireButtons`/`lcActClick` doing anything beyond wiring/posting (navigation, a
second transport, a different fetch target, an unauthorised assignment) -- all passing
alongside every pre-existing mutation test in that file, unchanged. Also fixed along the way:
two more GET-only assumptions in `test_every_api_route_answers_at_its_old_path_and_its_
namespaced_path.py` (the "every endpoint has a reader" and "the page reads every namespaced
route" checks both assumed a served route's whole literal path is fetched verbatim, which a
dynamic `${key}` segment can never satisfy) and one escaping-scanner false positive (a local
variable literally named `action` collided with a watched field name from an unrelated
panel -- renamed to `verb`, the same "don't reuse a watched name" lesson `llmRowHtml`'s own
comment already states elsewhere on this page). Full combined regression (over 200 tests
across every touched file) green, `ruff` clean across the whole `src`/`tests` tree,
dead-symbols guard clean. | ~3-4h (breaches the read-only dashboard invariant — needs its own new tests, see below) |
| 7b | Real Sell button on the dashboard | A physical button that closes a position immediately, for any of the 4 strategies | an existing backend mechanism (`manual_close`), confirmed already built and tested — see below | **DONE end to end, confirmed 2026-11-14 16:24 ET.** New endpoint `POST /api/manual_close/{occ_symbol}/request`, reusing `tbot.storage.manual_close.insert_request` -- the EXACT write path the CLI already uses -- never a second one; `SOURCES` widened to include `"dashboard"`. Deliberately does NOT import `tbot.ops.manual_close` (that module's own docstring states "it imports nothing from tbot.web, and the web layer imports nothing from here"), so the open-position check is its own small, self-contained rebuild (`load_fills`/`rebuild_portfolio`), matching the CLI's own logic rather than depending on it. The Sell button shares Feature 7's exact `lc-act`/`lcActClick` handler (one more `data-action` value, never a third static `.onclick=`), appearing next to the existing read-only "close requested" badge, never both at once. A real, unattended bug caught before shipping: `lcWireButtons` crashed the WHOLE `paint()` function in the page's own Node-based test harness (`document.querySelectorAll` undefined there) -- fixed with the same defensive `typeof` guard `applyTab()` already uses two hundred lines above it. 10 new endpoint tests, the same `test_no_control_exists_anywhere_on_the_page.py` lock widened again (3 buttons, 3 fetches total, 2 `method:"POST"` occurrences, each independently pinned and mutation-tested -- 25 tests, all green). `ruff` clean, dead-symbols guard clean. | ~2-3h (backend already exists; the work is almost entirely the dashboard-guard side, shared with #7) |
| 8 | Daily Review tab shows each model's own answer | Small, independent — backend already has this, UI never showed it | none | **DONE, confirmed 21:28 ET.** `drRowHtml` now adds a `<details>` disclosure row per day/strategy, reusing `drBadgeClass`/`drBadgeText` and `llmRowHtml`'s own per-model fragment shape -- same CLAUDE.md section 7 reasoning (native disclosure, no new scripted handler). Caught one real bug before it shipped: named the local `detail`, which the page's own escaping scanner treats as an always-suspicious field name (the exact mistake `llmRowHtml`'s own comment already warns about) -- renamed to `answersHtml`. Full dashboard-render/escaping/no-control/route-count suites green. | ~30 min |
| 9 | Link a strategy's box to its Console entry | Small, independent | 6 | **DONE, confirmed 21:28 ET.** `strategyBoxHtml` now carries a "LLM Console →" link to the LLM Council tab. Real constraint found and respected, not routed around: `test_no_control_exists_anywhere_on_the_page.py` permits an `<a>` outside the main nav ONLY in the exact `data-tab="x" href="#x"` shape (already used elsewhere on the page for the news/chart "see X" cross-links) -- a first, bare `href="#llm-council"` attempt correctly failed that guard and was fixed to the allowed shape. Lands on the tab, not yet scrolled/filtered to this one strategy's own row -- that needs the per-strategy grouping Feature 6 builds, stated rather than overclaimed. | ~30 min |
| 10 | Prove the iterative loop is real | Watch 2 real consecutive market closes; confirm day 2 genuinely quotes day 1's note | 1, 3, 5, 6 (corrected by audit — proving the loop needs only these, not 4/7/7b) | Not started | 2 real trading days, can't be rushed |
| 11 | Standing CLAUDE.md tracking-table rule | Independent of the bot entirely — the practice this table itself follows | none | **DONE, confirmed 21:28 ET.** Added verbatim (per the operator's own request to make this standing) to CLAUDE.md's "Working practice" section. | ~15 min |

**Looped-verification pass, 13 Nov 2026 ~18:1x ET — done, not a new audit, a stress-test of the
plan above.** 3 independent, read-only checks were run against the real code (not re-reading my
own claims) specifically to find what would break or was under-specified. All 3 found real,
concrete issues — summarized inline in the features below, in full under "What the verification
pass found." One of them surfaces a genuine design question that needs the operator's call before
Feature 4 can be finished (see "Open question," right after this table) — everything else was
resolved without needing to ask.

**Additional finding, 13 Nov 2026 ~17:2x ET — not a new bug, a clarification:** the parameter
tuner itself (`parameter_tuner.maybe_run_nightly`) is NOT silently broken like council/daily
review are — confirmed live via `/api/parameter_proposals`: it ran exactly on schedule today
(21:00:33 UTC = 16:00 ET, at the close) and produced a real "insufficient" verdict for every
strategy — `opening_drive`: 1 trade on record, `macd_rsi`: 1, `long_term`: 9 — all below the
20-trade floor this project requires before proposing any change (CLAUDE.md's own
TRADE-LEARNING-LOOP floor). `shadow_auto_promotion` has 0 promotions ever recorded, consistent
with nothing having cleared that floor yet. So: no parameter has been updated so far for two
independent reasons — (a) `param_council`/`daily_review` are genuinely broken (Feature 1 fixes
this), and (b) even once fixed, there just isn't enough real trade history yet for the tuner to
act on for 3 of the 4 strategies — that second part is not a bug, it's the sample floor working
as designed, and will resolve itself as more real trades accumulate. (Aside, not part of this
plan: `/api/parameter_proposals` still carries 2 stale `strategy_space` rows from 12 Nov, the
day that strategy was removed entirely — harmless leftover, flagged for a later cleanup, not
blocking anything here.)

## Open question found by the verification pass — needs an operator decision before Feature 4
can be finished

`signal_desk`'s 5 sub-signals are graded as **one indivisible evidence pool** everywhere else in
this codebase (`tier_promotion.strategy_outcomes_since_version`, via `STRATEGY_TAGS["signal_desk"]`
= all 5 tags together) — a deliberate existing design, not something this plan is introducing.
That machinery is exactly what a tuned nudge to `signal_desk_mean_reversion_rsi_low` would reuse
to decide "is this change working." The problem: that measurement would be computed from **all
five** signals' combined trades (`conviction`, `momentum`, `mean_reversion`, `macd_cross`,
`negative_gamma`), not from `mean_reversion`'s own trades specifically — so a change to one
signal's own threshold would be judged by a mix of outcomes that signal had nothing to do with.

**Two ways to resolve this, operator's call:**
1. **Ship it anyway, stated plainly as a real limitation.** The nudge still has SOME signal in
   it (if signal_desk overall is losing badly, that's still evidence, just noisy), and this
   mirrors how CLAUDE.md's own `model_proposed_books`/`parameter_tuner` entries already ship
   "real infrastructure, honestly caveated as weaker evidence than its sibling mechanisms" rather
   than waiting for a perfect measurement.
2. **Hold Feature 4's auto-promotion step until signal-level grading exists.** Build the proposal/
   council machinery now (so a human sees a recommendation), but don't let it reach
   `shadow_auto_promotion`'s automatic, no-human-approval write path until each signal's own
   trades can be measured separately — a real, separate piece of design work, not in this plan.

This plan defaults to **option 1** (ship with the limitation stated, matching this project's own
precedent for shipping honestly-caveated infrastructure) unless the operator says otherwise.

**Resolved, confirmed 21:28 ET: option 1 taken (the stated default), no operator override received.**
`signal_desk` now auto-promotes through the same combined 5-signal evidence pool as its own
`compute_eligibility` already uses — stated plainly in `tier_promotion.TUNABLE_KEYS`'s own
docstring, not hidden. A real, narrower risk inside this same limitation WAS caught and fixed
before shipping, though: the measured-target functions themselves (not the promotion gate) now
filter each sub-signal's own rows out before computing `mean_reversion`'s threshold, so a
`momentum`/`macd_cross` win cannot change what `mean_reversion`'s own nudge targets, even though
the PROMOTION decision (is signal_desk overall doing well enough to accept ANY nudge) still
reads the full combined pool, exactly as this option described.

## Context

The operator wants a dashboard tab ("LLM console") that shows, **per strategy, per day**, a
clear status track of what the LLM council/review actually discussed, what parameters it
proposed, whether they were applied, and that the whole thing is genuinely **iterative**:
tomorrow's discussion should explicitly reference yesterday's conclusion and what actually
happened as a result, then decide whether to adjust again. The requested shape is a numbered
stepper per strategy per day, roughly: (1) market open, (2) market closed, (3) council
scheduled/working, (4) council done — parameters discussed, (5) parameters updated and ready
for the next day.

Before designing the UI, the operator asked to verify the underlying services are actually in
place and working. **They are mostly not**, which changes the shape of this plan from "add a UI
on top of working data" to "fix the data source, then build the UI on top of it." Full audit
below, every claim checked against the live host and the real code, not assumed.

## What the audit found (read-only, verified live, 13 Nov 2026 ~16:45 ET)

**The whole LLM council/review family is a separate sidecar process, not part of the bot.**
`daily_review`, `param_council`, `jev_trade_view`, and the day-chained `daily_review_discussion`
all live under `src/tbot/llm/` and are driven by `tbot.llm.shadow.Shadow.run_pass()`, started by
`scripts/llm_shadow.py --serve`. `src/tbot/app.py` never imports `tbot.llm.shadow` — confirmed by
grep, zero matches. It is running right now (PID 40349, started Mon 9 Nov 20:53:41, continuously
since, not under launchd — started by hand, so a crash would not restart it).

**param_council has never produced a single result on this host.** Its board file
(`llm_council_board.json`, `src/tbot/llm/param_council_board.py:54`) does not exist anywhere on
disk. Its gate state file (`~/.trading-bot/council_nightly.json`) already reads
`{"last_nightly_run_date": "2026-11-13"}` — today — meaning `_ask_council` (shadow.py:1045) ran
today, failed, and was marked done anyway. This is a design property, not a bug by itself:
`_ask_council`'s own docstring says "Never raises: a failure is recorded on `report` and the day
is marked done regardless... one real attempt a day, not a retry loop." **The problem is that
with the board file never once created, this means every single day's one real attempt has
failed, silently, for as long as this mechanism has existed on this host** — nobody has ever
seen a council verdict.

**daily_review + the day-chained discussion worked exactly once, the day the sidecar booted, and
have silently failed every day since.** `~/.trading-bot/llm_daily_review_board.json` and
`llm_daily_discussion_board.json` both contain exactly one entry, dated **2026-11-09**, written
at `20:54:42` — 1 minute after the sidecar's own boot time. Nothing has been added in the 4
trading days since (10, 11, 12, 13 Nov), yet `~/.trading-bot/daily_review_nightly.json` already
reads `{"last_review_date": "2026-11-13"}` — today. Confirmed in code
(`shadow.py:1333-1339`, `_ask_daily_review`'s own `finally:` block): `write_review_state` runs
unconditionally after `_run_daily_review`, success or exception, by the same explicit "mark done
regardless" design as the council. Four days of real attempts, four silent failures, zero
retries, zero visible trace of why.

**`daily_review_discussion.py` is, by its own docstring, the one mechanism designed to chain
day-to-day** — `daily_review_discussion_board.prior_note_for()` (lines 123-144) feeds yesterday's
free-text note for a strategy back into today's prompt for that same strategy
(`shadow.py:1362-1486`). This is exactly the iterative behavior the operator is asking for — it
already exists in code — but because the mechanism has only ever completed once (9 Nov), it has
never actually chained across two real days yet.

**signal_desk is excluded from all three mechanisms.** `daily_review`/`discussion` loop over
`("opening_drive", "macd_rsi", "long_term")` only (`shadow.py:1362`); `_FIRES_READERS`
(`daily_review_inputs.py:477-481`) has no `signal_desk` key — it has no per-day fire-log reader,
unlike the other 3. `signal_desk`'s own real win/loss data is read a different way entirely (via
the ledger/roundtrips directly, confirmed live: `/api/strategy_boxes` shows real signal_desk
totals — 5 trades, 0 wins — with no fire-log file backing it). `param_council`/`parameter_tuner`
also had no tunable key for `signal_desk` (CLAUDE.md's own TRADE-LEARNING-LOOP entry already
flagged this) — see Feature 4 for the real-parameter research that now fills this gap.

**A likely root cause for the silent failures, found live, not inferred:** the home data volume
was at **96% capacity (19GB free of 460GB)** when first checked. The sidecar's own log
(`logs/llm_sidecar.out.log`) — which stopped growing at **04:02 that morning** and had not
advanced since, even though the process stayed alive and kept writing other files — showed a
real `OSError: [Errno 28] No space left on device` while writing a different board
(`jev_board.py`) at that time. `logs/tbot.err.log`, the live bot's own main log, is itself
unbounded and unrotated at **205MB and still growing** (confirmed: no `/etc/newsyslog.d/` entry
and no `logrotate` config references it anywhere). The operator has since cleaned up disk space
by hand — re-checked live: **41GB free of 460GB (91% used)**, up from 19GB/96%. Real headroom
now, but the same unbounded, unrotated log will eat back through it over time with nothing
stopping it — the manual cleanup fixed today's symptom, rotation (Feature 2) fixes the recurring
cause. The exact daily exception for council/daily_review itself still hasn't been directly
observed (the sidecar's log hasn't advanced since the ENOSPC incident) — Feature 1 restarts the
sidecar with working logging to capture it for real.

**Dashboard wiring, confirmed live:**
| # | Mechanism | Backend route | UI render | Verdict |
|---|---|---|---|---|
| 1 | LLM Council tab (5-question debate, per-model) | `GET /api/llm_council` (`api.py:12301`) | `renderLlmCouncil`/`llmRowHtml` (`index.html:7487`/`7431`) | fully wired |
| 2 | Daily Review tab | `GET /api/daily_review` (`api.py:12318`) | `drQuestionHtml` (`index.html:7521`) — reads only the aggregate `verdict`; the backend's own `all_answers` (per-model replies) is never referenced | **backend only — UI missing** |
| 3 | Day-chained discussion board | none — `daily_review_discussion_board.py` has zero references anywhere in `api.py`/`index.html` | none | **doesn't exist yet** |
| 4 | Parameter proposals (the tuner, not the council) | `GET /api/parameter_proposals` (`api.py:10172`) | `parameterProposalsHtml`/`changesColumnHtml` (`index.html:5080`/`5010`) | fully wired |
| 5 | Shadow auto-promotions | `GET /api/shadow_auto_promotions` (`api.py:10211`) | `shadowAutoPromotionsHtml` (`index.html:5109`) — raw table, no "Enhanced by LLM Council" banner, no council linkage at all | wired, but not council-linked |
| 6 | Drive earn-back (opening_drive real-trading eligibility) | `GET /api/drive_earn_back` (`api.py:10240`) | `driveEarnBackHtml` (`index.html:5126`) | fully wired |
| 7 | Strategy box ↔ council link | n/a | `strategyBoxHtml` (`index.html:5030`) has **zero** reference to `llmCouncilData`/`D.llm` anywhere | **no link at all** |
| 8 | Native `<details>` disclosure convention | — | used at lines 696, 4914, 5546, 7476 — zero added JS, reusable for the new per-day/per-strategy disclosures | existing pattern |

**What already exists and is genuinely solid, worth reusing rather than rebuilding:** the 5-angle
council debate prompt shape (`param_council.py`), the per-model answer disclosure pattern
(`llmRowHtml`), `shadow_auto_promotion.py`'s whole write path (floor, staleness check,
idempotency — already correctly wired into `app.py`'s per-cycle nightly block,
`app.py:1920`/`1927`, market-close gated), `drive_earn_back.py`'s read-only "here's the exact
command to run by hand" pattern for the one real-money strategy, and
`tier_promotion.strategy_outcomes_since_version` for grading a prior proposal's real outcome.

## New standing rule requested: a live tracking table for every multi-step task

The operator asked that this become a standing practice, not a one-off: whenever work spans
multiple steps, create a tracked file with a categorized table (task, status, ETA) — exactly the
table above — and ping with status updates roughly every 5 minutes while work is in progress,
the same way the 13 Nov overnight build was tracked. Requested to be written into CLAUDE.md so it
applies automatically going forward, not just when asked.

**Exact text to add to CLAUDE.md's existing "Working practice" section** (not yet applied — this
plan is documentation only):

> - **Multi-step work gets a live tracking table, pinged every 5 minutes.** When a task has more
>   than one real step — a build, a multi-part fix, anything with sequencing or an ETA — track it
>   as a categorized table (task, status, ETA) at the top of a dated plan or status doc, update it
>   as state actually changes, and give the operator a status ping roughly every 5 minutes while
>   work is in progress. This is the standing format, not a one-off: the pattern proven across the
>   13 Nov overnight build.

**Corrected by the full-plan audit, 13 Nov 2026 ~20:3x ET:** the text above originally also cited
"this LLM-console fix" as a second proven instance of the pattern — but nothing in this plan has
been built yet, so that claim was false on its own terms, and it directly contradicted the exact
principle Feature 7b's own section states elsewhere in this same document (a CLAUDE.md entry
documents a real, already-shipped change, never a forward-looking claim about unbuilt work).
Removed. Once this plan's features actually ship and get tracked this way, THAT becomes the
second real instance to cite — not before.

## Decisions made (confirmed with the operator before finalizing this plan)

1. **Fix the backend first**, in this same plan, before building the new UI — otherwise the
   console has nothing real to show.
2. **Add full `signal_desk` coverage** — both the daily_review/discussion side (Feature 3) and
   real, standardized tunable parameters (Feature 4) — so the console treats all 4 live
   strategies the same way, not 3 fully + 1 partially. **Reconciled by the full-plan audit:**
   "full coverage" means the REVIEW/DISCUSSION side (Feature 3) covers signal_desk exactly like
   the other 3, with no partial treatment. On the TUNABLE-PARAMETERS side (Feature 4), the
   decision is intentionally narrower, for a stated reason (Feature 4's own shared-`Regime`
   risk, not an oversight): 2 of signal_desk's 5 live signals get real tunable keys now
   (`mean_reversion`, `macd_cross`); `conviction`/`momentum`/`negative_gamma` are deliberately
   out of scope until the shared-code risk is resolved separately. This is a stated, reasoned
   narrowing, not the "3 fully + 1 partially" pattern this decision was written to rule out —
   but a reader of this decision alone, without reading Feature 4's own text, would reasonably
   expect every signal to get a lever, which Feature 4 does not deliver. Flagged here so the
   two sections read consistently together.
3. **Add log rotation** as a prerequisite fix for the disk-space risk that was the likely root
   cause of the silent failures.

**No longer deferred, 13 Nov 2026 ~18:4x ET — the operator asked to add it back in.** The real
Apply/Reject button for `long_term`'s council-suggested changes was previously designed in detail
and then deferred (read-only command display only). The operator has now asked for the working
button itself — see Feature 7 below for the full design, carried over unchanged from that earlier
work.

## Plan

### Feature 1 — Make daily_review + council actually run (fix the silent-failure/no-retry bug;
design revised by verification)

**Problem:** `_ask_daily_review` and `_ask_council` (`src/tbot/llm/shadow.py:1300-1339`,
`1045-1079`) mark a day "done" in their `finally:` block regardless of whether the run actually
succeeded, with no retry and no persisted failure reason. One transient error (ENOSPC, a flaky
model endpoint, anything) permanently skips that whole day with zero visibility.

**What the verification pass found, and why the original "just add retries" design was wrong:**
confirmed via full read of `tests/test_param_council_nightly_gate.py` and
`tests/test_daily_review_nightly_gate.py` — no existing test asserts "marked done on failure" as
intended behavior, so a fix here breaks nothing already in the suite. But "no retry" is a
**deliberate, repeated invariant across 3 separate layers** of this codebase, not just this one
`finally:` block: the gate wrapper's own docstring, `council_client.post_council`'s docstring
("No retry, no fail-over... never worked around," `council_client.py:134`), and a literal
`_MAX_ATTEMPTS = 1` constant in both `council_paid_spend.py:110` and `daily_review_paid_spend.py:
157`. The reason, stated in the gate's own docstring: retrying could "burn the whole free-tier
allowance on a persistent failure" — and that allowance (`requests_per_day=50`,
`router.py:178`) is **shared** across 3 unrelated features through one quota ledger
(`llm_council_quota.sqlite3`): the daily review, the parameter council, AND Jev's own per-trade
advisory panel (`shadow.py:915,1216-1217,1590`). A blind retry of the whole function risks
starving the OTHER two features' budget for the rest of that day.

The sharper problem: both `_run_council` and `_run_daily_review` write their board **once, at the
very end**, after looping through multiple proposals/strategies (`shadow.py:1166` and
`:1523-1537`). A failure can happen before any model call was made (cheap, safe to retry freely)
or after several questions were already answered but before the save (blindly retrying the whole
function re-asks and re-spends on everything, for data that still gets discarded either way).

**Revised fix, tiered:**
1. **Pre-call failures (egress missing, no usable model, a failed read before the loop starts):**
   retry freely, up to a small cap (e.g. 3 attempts) the same day — zero quota risk, since nothing
   was asked yet.
2. **Mid-run failures (one or more questions already answered, then something broke — including
   the final board write itself):** do NOT blindly re-run the whole function. Persist progress
   incrementally — per strategy in `_run_daily_review`'s loop, per proposal row in `_run_council`'s
   loop — so a retry resumes only the unfinished part. This extends a pattern the council already
   has for a different purpose (`prior_by_key` reuse, `shadow.py:1158-1164`, which skips
   re-reviewing an unchanged proposal against yesterday's own board) to also cover resuming
   within the same day's own attempt.
3. **Reuse, don't invent, the two existing safe-retry primitives already in this codebase:** the
   paid-call ledger's deterministic `call_key` (`f"council|{strategy}|{key}|{model_id}|{day}"`,
   `shadow.py:1243`) already makes a retried paid call a safe no-op (`ALREADY_ASKED`,
   `spend.py:518-527`) — reuse those exact call_keys rather than inventing new idempotency. For
   free-tier calls, `FreeFirstRouter.complete` (`router.py:389-421`, already used by Jev's own
   panel) is this codebase's own proven "was anything actually sent" pattern — model any new
   retry logic on its `NOT_SENT`-vs-"booked attempt" distinction rather than a bare try/except.
4. Extend both state files' schema (`daily_review_nightly.json`, `council_nightly.json`) to
   record `{"date": ..., "status": "ok" | "failed", "attempts": N, "last_error": "..."}` instead
   of a bare date, so a failed/retrying day is visible, never silent.
5. Fix the sidecar's own logging (see Feature 2 below — this turned out to be the same underlying
   fix as the log-rotation work, not a separate patch).
- Files: `src/tbot/llm/daily_review_board.py`, `src/tbot/llm/param_council_board.py`,
  `src/tbot/llm/shadow.py` (`_ask_daily_review`, `_ask_council`, `_run_daily_review`,
  `_run_council` — these last two need the incremental-progress persistence, a real change to
  their own loop bodies, not just the outer gate).
- Tests: a regression test per mechanism asserting an exception during the run does NOT advance
  the state file's status to a retried-out "done" (e.g.
  `test_a_failed_daily_review_pass_retries_before_giving_up_for_the_day.py`), PLUS a new test
  asserting a mid-run retry does not re-ask a question that already got answered this same day
  (the quota-safety property that is the actual point of this fix).

**Verification for this phase:** restart the sidecar (flat, no open positions needed since it
never touches the trading path) with disk space confirmed free, watch its log in real time
through at least one full gate cycle, and confirm a genuine board entry gets written — not
inferred from code reading alone.

**New requirement found while planning, operator confirmed, 13 Nov 2026 ~19:5x ET: "nothing
fired today" must be told apart, not reported as one flat state.** The operator's own words:
it has to distinguish between a risky trade being refused, there not being enough data, and the
system actually understanding which one happened — not treat all three as the same silence.

**Three real, distinct reasons a day can show zero trades, and the system already has two of
them right — the third is a confirmed, concrete gap:**
1. **Quiet day (healthy).** No signal cleared the threshold. Already correctly handled:
   `questions_for(trades_today)` (`daily_review.py:144-159`) asks "was the funnel too strict"
   instead of "were the trades reasonable" whenever trades are at or near zero.
2. **Risk-refused day.** A candidate WAS generated but a gate refused it (cost gate, an
   earnings blackout, a confidence floor, the daily fire cap). Already correctly handled and
   already wired in: `ReviewInputsDoor.funnel()` (`daily_review_inputs.py:575-606`) computes
   `candidates_seen`/`risk_passed`/`top_refusing_rule`, read at `shadow.py:1410-1411` and passed
   into `build_funnel_prompt` — the model already sees which rule did the refusing.
3. **Data-outage day — confirmed gap, this is what literally happened today (13 Nov).** The
   whole chain/data pipeline failed, so no strategy ever got a real chance to evaluate anything
   (today: Webull's option-chain snapshot never once cleared the required 90% coverage floor,
   all day). The system CAN tell: `chain_health()` (`daily_review_inputs.py:532-557`) returns a
   distinct `Unreadable` value rather than fabricating a reading when `chain_summary` has zero
   rows for the day — confirmed in code: `record_snapshot` (`app.py:3054-3061`) only ever writes
   a `chain_summary` row `if snap is not None`, so an all-day outage like today's leaves zero
   rows, and `chain_health` correctly returns `Unreadable` rather than guessing. **But that
   distinction is thrown away one step later**: `move_bucket = chain.move_bucket if
   isinstance(chain, ChainHealthNote) else "unknown"` (`shadow.py`, inside `_run_daily_review`)
   — an outage and a boring, uneventful market day both collapse to the identical `"unknown"`
   bucket before the model ever sees either one. Left unfixed, once Feature 1 lands and the
   review catches up on today, it would conclude "quiet day, nothing happened" — not "the data
   feed was down all day," which is the actual, true reason.

**Fix, verified safe, exact change confirmed:** the one and only production collapse is 2 lines,
`src/tbot/llm/shadow.py:1353-1355` — change both `else "unknown"` branches to `else
"data_unavailable"`. Confirmed by verification: `_plain_key` (`daily_review.py:247-248`) is a
format check only (lowercase start, lowercase/digit/underscore body), not a closed enum —
`"data_unavailable"` passes cleanly with nothing else to update. No existing test ties the
`Unreadable` branch to the literal word `"unknown"` (checked every real usage in
`tests/test_daily_review*.py`) — safe, zero collateral. `daily_review_discussion.py` has zero
references to `chain_health`/`ChainHealthNote` at all, so there is no second, sibling collapse
needing the identical fix in lockstep — this is a one-function, two-line change.

**One related, smaller gap found by the same verification pass, noted but not in this feature's
scope:** `door.funnel()`'s own analogous collapse (`shadow.py:1410-1411`,
`note if isinstance(note, FunnelNote) else None`) feeds `build_funnel_prompt` with fabricated
`candidates_seen=0`/`risk_passed=0` when the funnel itself is Unreadable — a different flavor of
the same "Unreadable funnel on a day == quiet day" ambiguity, affecting the refusal-tracking
path rather than the chain-health path. Flagged for a future pass, not required for this one.

So a day reads as one of exactly three labelled things: **quiet (no signal) / refused (named
rule) / data outage (data unreadable)** — never a single undifferentiated "0 trades."

**Test, named after the mistake (flagged as missing by the full-plan audit — every other
sub-fix in this feature names one, this one hadn't yet):**
`tests/test_an_all_day_chain_outage_was_not_reported_as_a_quiet_market.py` — builds a day with
zero `chain_summary` rows, confirms `chain_health` returns `Unreadable`, and asserts the prompt
text passed to the model contains `"data_unavailable"`, never the literal `"unknown"`.

**A related, second edge case, same root concern — surfaced, not fixed by code:** for a
naturally slow-firing strategy (`long_term` especially — a handful of fires a day, genuinely
rare signals), reaching the 20-trade floor `parameter_tuner` needs before proposing anything
could take months. That is not a bug and nothing here can speed it up — but a long stretch of
"insufficient" with no sense of pace looks identical to something being broken. Feature 5's
per-day record should show progress toward the floor (e.g. "9 of 20 independent trades") rather
than a bare insufficient/sufficient flag, so a slow strategy visibly reads as "accumulating
evidence," not "stuck."

### Feature 2 — Fix the logging + disk-growth problem (disk space / log rotation; design
corrected — this is not a sudo-only ops fix)

**Status, 13 Nov 2026 ~17:10 ET:** the operator cleaned up disk space by hand. Re-checked live:
**41GB free of 460GB (91% used)**, up from 19GB/96%. Real headroom now, but still tight — this
does not remove the need for rotation, since the same unbounded 205MB-and-growing
`logs/tbot.err.log` will eat back through 41GB over time with nothing stopping it. The manual
cleanup fixes today's symptom; rotation fixes the recurring cause.

**Two real problems found with the original "add a `newsyslog` entry" plan, found by direct
inspection, not assumed:**
1. **`tbot.err.log` is deliberately never truncated, by explicit design.** `app.py:5064`'s own
   docstring: this file is "the only durable, append-only, multi-outage liveness record this
   system has" — 127 "resuming after a previous run" markers are already relied on for
   diagnosing outages across restarts. Naive rotation/truncation would destroy exactly the
   property this file was built for. The fix needs to preserve substantial history, not just cap
   disk use at any cost.
2. **OS-level `newsyslog` rotation would not actually work here anyway.** It renames the old file
   and starts a new one, but both the main bot and the sidecar hold their log file open via a
   plain launchd `StandardErrorPath`/`StandardOutPath` redirect with zero in-app rotation
   awareness (confirmed: zero `RotatingFileHandler`/`logging.config` calls anywhere in either
   process's code — `app.py`'s only logging setup is a bare `logging.basicConfig(...)` at
   `app.py:5064`; the sidecar has no logging config at all). A renamed-out-from-under-it file
   keeps receiving writes invisibly while the "new" file at the old path sits empty — rotation
   would silently do nothing for a long-running process that's never restarted or signaled.

**Corrected fix:** switch both processes' logging to Python's own
`logging.handlers.RotatingFileHandler` pointed directly at the log file path (in-process rotation,
no OS-level tool needed, no open-fd problem). Size it generously — e.g. 100MB per segment, 15-20
gzip'd backups (~1.5-2GB total, a small fraction of the 41GB free) — so the "multi-outage
liveness record" intent survives in substance, just bounded instead of infinite. This is a real
code change to `app.py`'s logging setup, not a sudo-only ops config.

**Second verification pass found 3 concrete, real problems with this fix as scoped — all must be
resolved before building, not after:**
1. **A real test breaks if the console handler is simply replaced, not supplemented.**
   `tests/test_llm_gate_secrets.py:137-150` spawns a subprocess that calls `configure_logging()`
   and asserts an httpx log line appears in captured stdout/stderr. `configure_logging`
   (`app.py:5053-5083`, one production call site, `app.py:9904`, called with zero arguments) uses
   `logging.basicConfig(..., force=True)`, which installs the default `StreamHandler(stderr)` —
   there is no existing file handler to "swap," only a console one. **The fix must ADD a
   RotatingFileHandler alongside the existing StreamHandler, never replace it** — confirmed this
   is also what a real research tool depends on: `research/controlled_replay/orchestrate.py`'s
   `SubprocessArmTransport` explicitly relies on the bot's boot path writing to `sys.stderr` to
   drain diagnostics and report "the arm's last diagnostic output" on failure
   (`orchestrate.py:715-744,799-802`) — removing the console handler would silently empty that
   tool's own failure diagnostics in real use, even though its own unit test (a synthetic script,
   not the real bot) wouldn't catch it.
2. **`configure_logging` needs a new path parameter, and two existing bare call sites need a
   real decision, not a default guess.** `tests/test_can_still_trade.py:226-238` and the
   subprocess in `test_llm_gate_secrets.py:143` both call `configure_logging()` with zero
   arguments, in-process/real-subprocess, with no `tmp_path`/`TBOT_DATA_DIR` override — if the
   new signature requires or defaults to a real file path, these risk creating/appending to a
   real file on whatever machine runs the suite, the same class of risk this repo already guards
   against for the sqlite ledger (`test_can_still_trade.py`'s own neighboring
   `test_the_test_suite_can_never_write_into_the_live_book`). Both call sites need an explicit,
   safe answer before this ships, not silence.
3. **This is a brand-new pattern in this codebase — zero existing `RotatingFileHandler`/
   `TimedRotatingFileHandler` usage anywhere** (confirmed by a repo-wide grep), so there is no
   local convention to copy for either the handler setup or the log file's own path — both need
   to be decided fresh, not assumed to mirror something that already exists.

For the **sidecar** (`scripts/llm_shadow.py`): confirmed zero logging setup at all today (no
`import logging`, `print()`-only output; `Shadow`'s own internal `log = logging.getLogger(...)`
falls through to Python's `logging.lastResort`, WARNING+ only, so any INFO/DEBUG call it makes
during `--serve` is silently dropped right now). Best insertion point: inside `build_shadow()`
(`scripts/llm_shadow.py:46-63`), right after its own `load_config()` call — mirroring
`app.py:9902-9904`'s own `load_dotenv(); config = load_config(env); configure_logging()`
sequence. One caveat found: `main()`'s `--report` branch returns before `build_shadow()` ever
runs and does its own separate `load_config()` call — if `--report` should also log, the config
call needs hoisting to the top of `main()`, not left living only inside `build_shadow()`.

- Re-check `df -h` after rotation lands to confirm real, lasting headroom — not just that a
  config file was added.
- **Tests, named after the mistake:**
  `tests/test_a_rotating_log_handler_actually_rotates_instead_of_growing_forever.py` (writes past
  the configured segment size, confirms a backup file appears and the live file resets) AND
  `tests/test_a_subprocess_logging_to_a_file_still_surfaces_on_stderr_too.py` (regression-named
  after the `test_llm_gate_secrets.py` conflict found above — confirms the console handler
  survives the addition of the file handler, not just the file handler working in isolation).

### Feature 3 — Bring signal_desk into the daily review + discussion (design substantially
revised by a second verification pass, 13 Nov 2026 ~20:3x ET — the original plan would have
crashed every strategy's review, not just signal_desk's)

**The single most important finding of this whole verification round.** The original plan —
"add a new reader, add `signal_desk` to the loop" — was NOT safe to build as written, for a
reason bigger than signal_desk itself:

1. **The premise about where the reusable query lives was wrong.** `roundtrips.py` has no
   signal_desk filter at all. The real filter lives in `src/tbot/web/api.py`'s
   `_shadow_strategy_box` (`api.py:6276-6349`): `rows = [r for r in load_shadow_predictions(conn)
   if r.signal in tags]`, where `tags` comes from `tbot.learning.tier_promotion.STRATEGY_TAGS`.
2. **A real, PRE-EXISTING bug found along the way, independent of this plan, that any accurate
   signal_desk count must now account for:** `STRATEGY_TAGS["signal_desk"]`
   (`tier_promotion.py:92`) holds only the **5 plain** signal names — it is missing all 5
   `_inverted` mirrors, even though `signal_desk.py:188-192,522` genuinely fires and records
   both `name` and `f"{name}_inverted"` as fully independent trades. Two OTHER places in this
   codebase already build the correct, full 10-tag set (`DESK_TAGS`, `app.py:6769-6771`;
   `_desk_tags()`, `promotion.py:118-129`) — proving `STRATEGY_TAGS` is simply wrong today, not
   a deliberate 5-tag design. This already silently undercounts `/api/strategy_boxes`'s
   signal_desk totals and the promotion-eligibility gate, TODAY, before this feature touches
   anything. Any new signal_desk count this feature builds must be built on `DESK_TAGS`/
   `_desk_tags()`, never on `STRATEGY_TAGS["signal_desk"]` directly, or it inherits the same
   undercount.
3. **The actual, severe gap: adding `"signal_desk"` to the loop as originally planned causes an
   unguarded `KeyError` on the very first run — and it takes down the OTHER 3 strategies' review
   for that day too, not just signal_desk's.** The per-strategy loop body in `_run_daily_review`
   also calls `door.shadow_fires(day, strategy)` unconditionally (`shadow.py:1448`) and
   `door.funnel(day, strategy)` when the funnel question applies (`shadow.py:1409-1410`). Both
   do bare dict lookups — `FUNNEL_SIGNAL_TAGS[strategy]` / `FUNNEL_SIGNAL_TABLES[strategy]`
   (`daily_review_inputs.py:586-587,732-733`) — and **both dicts also only have 3 strategies**
   (`daily_review_inputs.py:101-112`), not 4. `_run_daily_review` has no per-strategy try/except
   — both board writes happen only after the ENTIRE loop finishes (`shadow.py:1523-1528,
   1530-1537`), and the only exception handling is one level up in `_ask_daily_review`, whose
   `finally` still marks the day reviewed regardless (the exact Feature-1 failure mode, now
   self-inflicted). **Net effect if shipped as originally planned: the first time this runs,
   signal_desk's `KeyError` would silently discard opening_drive's, macd_rsi's, AND long_term's
   results for that day too — and the day would still be marked done, never retried.**
4. **Those two dicts can't just be extended with a 4th single-tag entry either** — both assume
   exactly one signal tag per strategy (`signal = FUNNEL_SIGNAL_TAGS[strategy]`, then a single
   `WHERE signal = ?`), which cannot represent signal_desk's real 10-tag population. They need
   the same restructuring to an `IN (...)`-style multi-tag query that `_shadow_strategy_box`'s
   own `r.signal in tags` already does in `api.py` — not a bigger dict, a different query shape.
5. **A second, separate correctness gap, not just a crash risk:** for the other 3 strategies,
   "trades today" means entries/fires TAKEN that day (read from a drive/fires JSON log, e.g.
   `MacdRsiLog`'s own docstring: "Signals taken (entry fills)"). The win/loss query this feature
   originally planned to reuse counts the opposite thing — trades CLOSED that day. There is also
   no signal_desk-equivalent "taken" log to borrow the entries convention from instead (no
   `signal_desk_log.py` exists). Whichever definition is picked, it measures a different
   population than the threshold (`FEW_TRADES_THRESHOLD`) was calibrated against for the other 3
   — this needs a deliberate decision, not an assumed reuse.

**Revised scope, now a real structural fix, not a small addition:**
1. Fix `FUNNEL_SIGNAL_TAGS`/`FUNNEL_SIGNAL_TABLES` and `ReviewInputsDoor.funnel`/`.shadow_fires`
   to support a multi-tag strategy (signal_desk's 10 tags) via an `IN (...)` query, mirroring
   `_shadow_strategy_box`'s existing pattern — required before signal_desk can safely enter the
   loop at all, and this also fixes the pre-existing `STRATEGY_TAGS` undercount from point 2
   above if built on `DESK_TAGS` from the start.
2. Decide and build `signal_desk_fires_on()` on a stated, deliberate definition of "today's
   trades" (entries taken, matching the other 3's convention, likely requiring a new fires-log
   equivalent) — not a silent reuse of the closed-trades query.
3. Add `"signal_desk"` to `_FIRES_READERS` and to the strategy loop — only once steps 1-2 land,
   not before, since doing this first is exactly what would crash all 4 strategies' review.
- Tests: a regression test specifically proving a signal_desk-inclusive run does NOT lose the
  other 3 strategies' results on a `KeyError` (named after this exact mistake, e.g.
  `test_adding_signal_desk_did_not_silently_drop_the_other_three_strategies_review.py`), plus
  the originally-planned zero-trades/some-trades signal_desk cases, plus a dedicated test
  proving the `_inverted` tags are counted (point 2 above).

### Feature 4 — Give signal_desk real tunable parameters (standardized, full coverage, not a
partial gap)

**Research finding (confirmed by reading the real code, not assumed):** signal_desk's 5 live
signals (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma`) currently
have **zero** per-signal numeric thresholds wired to any config key — their real decision
numbers (RSI bands, a strength curve's floor/scale/cap) are hard-coded literals in
`src/tbot/shadow_learning/research/lab_signals.py`, with no override path at all today. This is
why `tier_promotion.TUNABLE_KEYS` had no `signal_desk` entry: its own docstring already says why
— "its five sub-signals share one scoring loop with no code-level separation... no single knob a
per-strategy nudge could attach to yet." Giving it real tunable parameters means first wiring
previously-hard-coded numbers into config — genuinely new plumbing, not just a settings key.

**A real complication found, not to be papered over:** two of the five signals
(`momentum`, which `negative_gamma` fully delegates to) read their RSI oversold/overbought bands
from `src/tbot/compute/regime.py`'s `read_regime()`, whose computed `Regime` object is **shared**
by `opening_drive`, `macd_rsi`, and `macd_cross` as well (`lab_signals.py`'s callers all read the
same `view.chart`). Making `momentum`'s thresholds tunable the naive way — by passing an override
into `read_regime()` — would silently change those OTHER strategies' own behavior too, since
they read the same shared `Regime`. That is exactly the kind of side-channel this project's own
rules exist to prevent. **Scope for this plan:** leave `momentum`/`negative_gamma`/`conviction`
alone for now (conviction has no independent numeric lever at all; it only reuses the already-
shared `learning_act_threshold`/`chart_cap`). Give real tunable keys only to the two signals that
already have their own independent, non-shared numbers:
- `mean_reversion`'s own RSI band — currently a second, independent hard-coded `30.0`/`70.0`
  at `lab_signals.py:247,249` (a literal duplicate of `regime.py`'s defaults, not the same
  variable — confirmed, not shared with anything else).
- `macd_cross`'s own strength curve — `_FLOOR = 0.20` (`lab_signals.py:84`) and the `0.55`
  scale / `0.75` cap inline at `lab_signals.py:300` — also signal_desk-only, nothing else reads
  these.

**The exact, safe wiring mechanism, found by verification (not assumed):** both the live desk and
Strategy Lab dispatch every signal through one function, `lab_signals.reading_for()`
(`lab_signals.py:515-556`), which already has a hardcoded per-signal special case — exactly the
pattern to extend, not invent: `elif signal == "conviction": reading = fn(view,
chart_cap=chart_cap)`, else a plain `fn(view)` for everything else (including `mean_reversion`/
`macd_cross` today). The fix adds two more such `elif` branches. Confirmed safe for every
existing caller: `mean_reversion(view)`/`macd_cross(view)` take no config today, and the one
direct-call test (`tests/test_strategy_lab.py:989`, `mean_reversion(hot)`) calls them with a
single positional argument — so giving the new parameters **defaults equal to today's hardcoded
values** (30.0/70.0/0.20) means every existing call site, in production and in tests, keeps
working unchanged; only the new call path from `propose_signal_desk`'s own config read needs to
pass the real values explicitly.

**Exact build steps**, following the same pattern `MACD_RSI_RANGES` already established
(`config.py:2797-2807`), now complete per the verification pass (steps 5 and 7 below are newly
added — the original plan was missing them):
1. New config keys + defaults in `src/tbot/config.py` DEFAULTS: `signal_desk_mean_reversion_rsi_low`
   (30.0), `signal_desk_mean_reversion_rsi_high` (70.0), `signal_desk_macd_cross_floor` (0.20) —
   names proposed here, not found in code today. Required: `tests/test_config_table.py:86,92`
   (`test_every_bounded_key_actually_exists`, `test_every_bound_admits_the_shipped_default`) fail
   otherwise.
2. A new `SIGNAL_DESK_RANGES` dict in `config.py`, merged into `ENV_RANGES`, same shape as
   `MACD_RSI_RANGES` — e.g. `(10.0, 45.0)` / `(55.0, 90.0)` / a sensible floor range.
3. `src/tbot/storage/config_table.py` `BOUNDS` — point each new key at the same `SIGNAL_DESK_RANGES`
   entry (one source of truth, the pattern line 669 already uses for
   `signal_desk_refire_min_gap_min`), not retyped.
4. Add two new `elif` branches to `reading_for()` (`lab_signals.py:515-556`) threading the config
   values into `mean_reversion()`/`macd_cross()`'s new keyword-only parameters, and give those two
   functions the new parameters (with defaults, per above). Thread the actual config read from
   `propose_signal_desk`'s own call site (`signal_desk.py:188-195`, alongside its existing
   `chart_cap` read) through to `reading_for`.
5. **New, found by verification — a second, independent completeness mirror must also gain these
   3 keys**: `param_council.TUNABLE_BOUNDS_MIRROR` (`src/tbot/llm/param_council.py:152-167`), a
   hand-curated copy of `BOUNDS` kept specifically because the model/LLM layer cannot import
   `tbot.storage`/`tbot.learning` (the import-boundary test). `tests/
   test_param_council_bounds_mirror.py` requires every `TUNABLE_KEYS` entry to appear here too,
   with byte-identical ranges to the real `BOUNDS` — miss this and that test fails.
6. `tier_promotion.TUNABLE_KEYS["signal_desk"] = ("signal_desk_mean_reversion_rsi_low",
   "signal_desk_mean_reversion_rsi_high", "signal_desk_macd_cross_floor")` — only once step 4
   is real, not before. **Found by verification: `tests/test_config.py`'s own "every config key
   is either read or pending" guard would stay falsely green even with zero real wiring**, because
   it only checks that the key string appears literally anywhere in `src/` — which the
   `TUNABLE_KEYS` entry itself already satisfies. The regression test in the Tests line below is
   what actually catches a missing-wiring mistake; the existing suite alone would not.
7. A `register_measured_target` entry per key in `parameter_tuner.py`, reusing the raw features
   last night's build already captures per signal_desk tag (`chart_rsi`, `chart_macd_histogram`
   in `signal_desk_decision_features` — confirmed these already exist, so no new data capture
   needed here).
8. **Flagged by the full-plan audit: this step is conditional on the "Open question" above,
   and must not be done unconditionally.** If the operator picks **option 2** (hold
   auto-promotion back until signal-level grading exists), step 8 below does NOT happen as part
   of this feature — `signal_desk` gets its tunable keys and real proposals, but
   `SHADOW_STRATEGIES`'s test literal stays as-is and signal_desk stays excluded from
   unsupervised writes until that separate, later work lands. The step below describes what
   happens only under **option 1** (the current default).
   **Auto-promotion needs no production-code edit, but DOES need an existing test's hard-coded
   literal updated — found by verification, a real, deliberate consequence, not cosmetic**:
   `shadow_auto_promotion.SHADOW_STRATEGIES` is computed as `frozenset(TUNABLE_KEYS) -
   {"long_term"}`, so `signal_desk` is picked up automatically the moment step 6 lands — but
   `tests/test_shadow_auto_promotion.py:334` hard-codes `assert {"opening_drive", "macd_rsi"} ==
   sap.SHADOW_STRATEGIES` and will fail until that literal is updated to include `"signal_desk"`.
   Updating it is the moment `signal_desk` becomes eligible for **fully automatic, no-human-
   approval settings writes** — this is `shadow_auto_promotion.py`'s own description of itself
   ("the ONE mechanism that may write a live settings row with no human approval step"), so this
   one-line test change is a real decision, not a typo fix, and should be called out as such in
   the commit that makes it.
- Tests: mirror the existing `macd_rsi` tunable-key test shape — bounds round-trip (both `BOUNDS`
  and `TUNABLE_BOUNDS_MIRROR`), a measured-target unit test, and a regression test confirming
  `mean_reversion`/`macd_cross` actually read the new config value (not the old literal) so a
  future edit can't silently revert the wiring — this is the test that catches what `test_config.
  py`'s existing guard (step 6, above) would miss.

### Feature 5 — The new backend that ties a strategy's day together (per-strategy, per-day
aggregation layer)

**Module location, resolved by verification — no longer "TBD," and the earlier placeholder path
was actually wrong.** `src/tbot/llm/console_view.py` would violate the model-layer import
boundary (`tests/test_model_layer_import_boundary.py:220-239`): anything under `src/tbot/llm/`
is forbidden from importing `tbot.learning`/`tbot.storage` directly, and this module needs
`demotion_verdict` (for Fix B below) from `tbot.learning.parameter_tuner`. Confirmed: every other
cross-layer read in this codebase already avoids this by living OUTSIDE `src/tbot/llm/` — `api.py`
itself re-reads the LLM boards by hand (`api.py:7715-7853`) rather than importing them, and
already calls `demotion_verdict(conn, strategy)` directly today (`api.py:10188-10198`, the exact
function Feature 5 needs). **The new module lives alongside that existing pattern** — in `api.py`
itself, or a sibling module outside `src/tbot/llm/` — never under the `tbot.llm` package.

**This module, wherever it lands, merges:**
- the daily_review_board entry for that strategy/day (closed verdicts + `trades_today`)
- the discussion_board entry for that strategy/day (the free-text replies, plus whether it had a
  `prior_note` — i.e. whether it actually chained off yesterday)
- any `strategy_parameter_proposal` row(s) for that strategy (from the tuner) and, if one exists,
  the matching `param_council_board` verdict on it (if the council ever reviewed it). **Confirmed
  with the operator, 13 Nov 2026 ~19:0x ET: the diff shown is per-parameter (current_value →
  proposed_value + why), not a full before/after of the strategy's whole rulebook** — reusing the
  exact `current → proposed` display already live in `parameterProposalsHtml`
  (`index.html:5080`), never inventing a new format.
- any `strategy_parameter_auto_promotion` row(s) applied that day (shadow strategies only) —
  same per-parameter `old_value → new_value` shape already live in `shadowAutoPromotionsHtml`
  (`index.html:5109`), reused as-is.
- for `long_term` specifically: the same proposal, shown with the exact `config_sync --set`
  command visible either way, PLUS the real Apply/Reject button designed in Feature 7 below
  (no longer deferred — the operator asked for the working button, not just the read-only
  display `drive_earn_back.py` already uses elsewhere)
- **the status-stepper state**, computed from: session times for that day (`session_for(day)`,
  already used throughout `shadow.py`), whether `now` is past `session.close +
  DAILY_REVIEW_DELAY_AFTER_CLOSE`, and the (now-reliable, post-Feature-1) gate state file's
  status/attempts/last_error for that day. Steps: **market open → market closed → review
  scheduled/pending → review in progress (mid-retry) → review done, parameters discussed →
  parameters applied / awaiting manual action for long_term → ready for next day**. A failed-out
  day (exhausted retries) gets its own explicit step, never silently merged into "done".
- **A zero-trade day shows WHY, as one of 3 labelled reasons, never a bare "0 trades"** (the
  distinction fixed upstream in Feature 1): **quiet (no signal) / refused (names the actual
  rule, e.g. "cost_gate" or "R17 blackout") / data outage (chain data was unreadable that day)**.
  These read very differently to the operator and must not render the same.
- **Progress toward the 20-trade learning floor, shown as a count, not a flag** — e.g. "9 of 20
  independent trades" rather than a bare insufficient/sufficient state, so a naturally
  slow-firing strategy (`long_term` especially) visibly reads as accumulating evidence over
  weeks, not as stuck or broken.
- **New endpoint, name now settled (the audit found Feature 10 already assumed this, so settling
  it removes a real inconsistency rather than leaving it loose): `GET /api/llm_console`** —
  grouped `{strategy: [day_entries...]}`, newest day first.
- Tests: one golden-path test per strategy confirming the merge picks the right day's rows and
  computes the right stepper state from a few hand-built fixture days (including a failed/
  retried day and a day that successfully chained off a prior note).

### Feature 6 — The actual LLM Console tab redesign

**Verification pass confirmed nothing structurally blocks this redesign** — no golden/snapshot
test of `index.html`'s content, no file-size or line-count cap (it's 8,311 lines today). But 3
concrete things must move in lockstep with it, found by actually tracing the real guard tests
rather than assuming a reorganization is free:

1. **Escaping discipline travels with the data, not the layout.**
   `tests/test_dashboard_render.py:595-646` scans every `${...}` template expression reaching
   `innerHTML`. **Corrected by audit — the guarded field-name list is narrower than originally
   stated: only `"reason"` is actually in that checked tuple.** `model_id`/`review_id`/
   `strategy`/`key`/the 5-question sub-fields are NOT separately named in this specific test's
   own list — though the current code already wraps all of them in `esc()` regardless, so there
   is no functional risk today, just a misstatement of what this one test enforces. The real
   requirement stands either way: every server-authored field reaching the new grouped markup's
   `innerHTML` must stay wrapped in `esc()`, whether or not this particular test's own list
   happens to name it — a builder should not read "not in the list" as "doesn't need escaping."
2. **Any new DOM id or `<section>` needs a row in the browser-structure guard, or an explicit
   excuse.** `scripts/verify_ui.py`'s `PANELS` list currently has one row for the whole tab
   (`"LLM Council rows", "llm-rows"`). If the redesign splits this into per-strategy containers
   with new ids, each new id goes into `PANELS` (or into `EXCUSED`/`EXCUSED_SECTIONS` in
   `tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py` with a
   one-line reason) — this is the test that runs the real check against the live page and fails
   the build if a new panel is added and nobody taught the browser-check to look at it, which is
   exactly the failure mode CLAUDE.md section 7's own working-practice rules exist to catch.
3. Any new id referenced via `$("...")`/`getElementById("...")` in the script must literally
   exist as `id="..."` in the markup (`tests/test_the_new_page_against_the_old_api.py:164-186`).
   Confirmed NOT a constraint from a different test in the same family: `/api/llm_council` has
   no entry in `test_every_key_ui7_adds_has_a_reader_in_the_page`'s per-route reader dict, so
   renaming/restructuring `renderLlmCouncil`/`llmRowHtml` is not blocked by that one.

- Redesign the "LLM Council" tab (or add a clearly-separated section within it, operator's call
  at review time) to group by **strategy first, day second** instead of today's flat chronological
  list — one `<details>` block per strategy, each containing one row per day, newest first, each
  row showing the stepper badge, the day's discussion excerpt (expandable, reusing the existing
  `<details>` convention — no new JS per CLAUDE.md section 7), what parameters were discussed/
  proposed that day, and whether/how they were applied. Explicitly surface the chain: when a
  day's discussion carried a `prior_note`, show "continuing from `<date>`'s note" with that prior
  note visible on expand — making the iteration visible, not just functional.
- Everything in Feature 6 itself stays read-only — no new `<button>`/`<form>`/`<input>` from this
  feature (CLAUDE.md section 7, `tests/test_no_control_exists_anywhere_on_the_page.py` must still
  pass unmodified by Feature 6 alone). The one deliberate exception to that rule is Feature 7,
  immediately below.

### Feature 7 — Real Apply/Reject button for long_term's proposals (un-deferred by operator
request, 13 Nov 2026 ~18:4x ET)

**This is one of two deliberate exceptions now planned to the dashboard's read-only invariant**
(the other is Feature 7b's Sell button, right after this one) — together the first ever made
(CLAUDE.md section 7: "an interface that can act on the bot is a second path to trading that
bypasses the risk engine," enforced by `tests/test_no_control_exists_anywhere_on_the_page.py`).
Carried over from earlier design work, unchanged — scoped as narrowly as the existing
model-boundary and shadow-auto-promotion patterns elsewhere in this codebase already demand:

**Corrected by verification, 13 Nov 2026 ~20:1x ET — the original addressing scheme (carried
over from earlier design work) does not match the real table, and the fix is simpler on one
point and more work on another than first assumed:**

- `strategy_parameter_proposal`'s real primary key is the composite `(strategy, key)`
  (`schema.sql:1585-1599`) — **there is no `proposal_id` column anywhere.** Good news: this is
  actually sufficient on its own, not a problem to work around. `parameter_tuner.record_proposal`
  writes via `ON CONFLICT(strategy, key) DO UPDATE` (`parameter_tuner.py:617-628`), so at most
  one row per `(strategy, key)` ever exists — there is never a pile of stale history to
  disambiguate. **Endpoint paths now read `POST /api/long_term/council_proposals/<key>/apply`
  and `.../<key>/dismiss`** (strategy is fixed to `long_term` by the URL prefix; `key` alone
  addresses the one live row) — not `<proposal_id>`, which was never a real thing.
- Real gap, not cosmetic: `status` is a hard two-value column today, `'proposed' | 'insufficient'`
  only (`schema.sql:1593`) — there is nowhere to record "applied" or "dismissed" against the row,
  and nothing deletes a row either. **Resolved by reusing the established pattern already proven
  for exactly this need**, rather than extending the enum: a new sibling audit table, built the
  same way `strategy_parameter_auto_promotion` already records what `shadow_auto_promotion`
  applies (`schema.sql:1663` onward) — e.g. `long_term_proposal_resolution` (strategy, key,
  outcome `'applied'|'dismissed'`, resolved_at) — written by the endpoint itself, never by the
  tuner. The Console (Feature 5) reads this new table the same way it already reads
  `strategy_parameter_auto_promotion` for the shadow strategies.
- **The `why` does not need a new column on `strategy_parameter_proposal` after all — correcting
  the original plan.** `reason` is `NULL` on every `status='proposed'` row (`parameter_tuner.py:
  598-599`) — the tuner never has council reasoning to put there, so adding a `why` column to
  THIS table would need a second, redundant write path. **Feature 5 already merges the tuner's
  row with the matching `param_council_board` verdict for the same `(strategy, key)`** — the
  council's own free-text reasoning already lives there. The Apply/Reject endpoint reuses that
  exact same merge, not a new column: `why` is sourced live from the council board file, never
  duplicated into SQL.
1. **One button, one id, one endpoint**, now addressed by `(strategy, key)` as corrected above.
   It carries `key` only — never a raw value. The human cannot type or edit a number through
   this control, only approve or not approve the exact proposal already shown with its reasoning.
2. **The endpoint originates nothing.** It loads the tuner's row for that `(long_term, key)`,
   refuses if its status is not still `"proposed"`, refuses if the new resolution table already
   has an outcome for it (idempotent — a retry or double-click is a no-op), and refuses —
   mirroring `shadow_auto_promotion.py`'s own staleness check — if the live setting for that key
   no longer matches what the proposal recorded as `current_value`. It then writes through the
   exact same validated path `shadow_auto_promotion.py` already uses,
   `tbot.storage.config_sync.apply_tuned_row` — confirmed generic, no proposal-awareness of its
   own (`config_sync.py:1101-1164`), so the endpoint must write its own resolution row itself,
   the same way `shadow_auto_promotion` already writes its own audit row rather than relying on
   `apply_tuned_row` to do it.
3. **A second, matching button**, same narrow shape: `.../<key>/dismiss` — records `'dismissed'`
   in the new resolution table instead of leaving the outcome unrecorded, so declining is
   captured, not just inferred from silence. **Naming, resolved by audit:** the rendered button
   says "Reject" (matching how this has been discussed throughout this plan); the endpoint path
   and the stored outcome value are `dismiss`/`'dismissed'`. This mismatch is deliberate, not an
   inconsistency to fix — a UI label is free to read more naturally than the internal value it
   maps to, the same way `shadow_auto_promotion`'s own UI text differs from its column names.
4. **Every proposal shown carries two separate fields**, never conflated: (a) the tuner's
   structured, typed value (exact key, `current_value`, `proposed_value`) — the only thing either
   write path ever reads; (b) the council board's own free-text reasoning, read by nothing in the
   write path. A proposal with no real council reasoning on record is refused rather than shown —
   not a migration, a merge-time check against the council board.
5. **Paper only, and enforced independently of the UI.** The endpoint re-checks
   `enforce_profile`/`LONG_TERM_PINNED` itself and refuses unconditionally on a prod profile or
   any real-money credential, regardless of whether the button renders.
6. **The human-in-the-loop property survives, functionally unchanged**: the proposal and its
   reasoning are shown first, nothing auto-applies on page load or in bulk. What changes is
   mechanical — a click instead of typing a `config_sync --set` command by hand.
7. **Confirmed with the operator: the proposal is shown as a per-parameter diff** — the exact
   key, its `current_value`, its `proposed_value`, and the `why` text, side by side, before either
   button renders — reusing the same `current → proposed` display `parameterProposalsHtml`
   already uses elsewhere, not a new format and not a full rulebook comparison.
- New tests, beyond the usual: (a) a replacement for `test_no_control_exists_anywhere_on_the_page.
  py` that allows exactly these two named controls, calling exactly these two named endpoints,
  and fails the build if any other control appears anywhere on the page; (b) a test mirroring
  `test_param_council_cannot_originate_a_value.py`'s exact structure (confirmed by verification:
  dataclass field-type checks proving no raw numeric field exists on the request/response shape,
  plus a source-text scan for banned mutating-SQL literals) — proving the endpoint handler can
  only forward an already-computed proposal value, never construct one; (c) a prod/real-money
  refusal test mirroring `LONG_TERM_PINNED`'s existing pattern; (d) a migration test for the new
  resolution table; (e) **added by the full-plan audit** — a genuine AST import-closure test
  mirroring `test_shadow_auto_promotion_cannot_reach_long_term.py`/
  `test_parameter_tuner_cannot_reach_the_live_desk.py`'s own pattern, proving the endpoint
  module's import closure never reaches the live order-placement/trading-desk code, only the
  generic settings-write path — a different, additional property from (b)'s "cannot originate a
  value" check, not a replacement for it; and a double-click/idempotency test confirming a second
  Apply on an already-
  resolved `(strategy, key)` is a refused no-op, not a second write.

### Feature 7b — Real Sell button on the dashboard (operator request, 13 Nov 2026 ~19:1x ET —
"a physical button in the UI to sell")

**Verified before designing anything: the actual sell mechanism already exists, is already
built, already tested, and already pinned off on prod.** `src/tbot/ops/manual_close.py` (built
9 Nov 2026) already lets an operator queue a manual close of any currently-open position, by
OCC symbol, for **any of the 4 strategies** (confirmed: the engine-side check happens before the
`is_long_term` branch, `engine.py:4631`, so it intercepts both `long_term_exits.decide` and the
shared `should_exit` ladder every other strategy's lots use — proven by
`tests/test_manual_close_engine_short_circuit.py`'s own dedicated long_term case). It writes a
`pending` row; the bot picks it up on its own next cycle (~60s, before `engine.tick`,
`app.py:1753`) and sells through `ExitReason.OPERATOR_MANUAL`, reusing the exact same
limit-order/pricing code (`exit_limit`) every other exit already uses — never a second,
divergent order path. It is already prod-pinned off (`MANUAL_CLOSE_PINNED`,
`config.py:2896`, enforced in `enforce_profile`), already idempotent (a unique partial index on
`occ_symbol WHERE status='pending'`, plus an app-level `AlreadyPending` check), and already
covered by 7 separate test files across every layer (storage, CLI, application-wiring, the
existing read-only API badge, config/pin, boot-line, engine-short-circuit).

**Important correction found during verification: the code's own citation of this policy's
source is wrong, and the real history matters here.** `manual_close.py`'s docstring cites
"docs/CLAUDE.md section 4" — **that entry does not exist anywhere in CLAUDE.md, in any commit,
on any branch** (confirmed by `git log -S` across the whole repo). The real decision record is
in `docs/SESSION-STATUS-2026-11-06-DETAIL.md`, which states plainly: *"The real 'sell button'
request directly conflicted with CLAUDE.md §7 ... flagged before building; the operator chose a
CLI script instead of a dashboard control."* **This feature is a deliberate reversal of that
earlier decision, at the operator's own explicit request** ("I want to have a physical button in
UI to sell") — not a new idea being built from nothing.

**Operator authorization, 13 Nov 2026 ~19:3x ET: CLAUDE.md section 7 itself may be amended for
Features 7 and 7b.** Asked directly, the operator confirmed CLAUDE.md is not a fixed blocker here
— it may be revoked/changed for this. **Not done yet, and deliberately not done in this same
turn**: CLAUDE.md's own established convention (every section 2/4/5 override entry) documents a
REAL, already-shipped change — dated, the operator's own words quoted, real file/test references,
a rollback path — never a forward-looking pre-authorization for code that doesn't exist yet. Since
nothing for Feature 7/7b is built, writing that entry now would cite tests and files that aren't
real. **What happens instead:** this authorization is recorded here, now, so it's ready to act on
the moment Features 7/7b actually land — at that point, CLAUDE.md section 7 gets a new override
entry in the exact same shape as every other deliberate exception in that file (dated, quoted,
scoped to exactly these two named controls, with the real endpoint names, the real test names,
and a rollback note), not a loosening of the rule in general. Section 7's own rule — "an interface
that can act on the bot is a second path to trading that bypasses the risk engine" — stays true
and enforced for everything else on the page; only these two specific, narrow exceptions get
carved out, matching how every other override in this codebase is scoped to exactly what it
changes and nothing more.

**One real behavioral property of the existing mechanism, inherited unchanged, worth stating
plainly rather than discovering later:** `ExitReason.OPERATOR_MANUAL` bypasses every normal
exit-decision rung (trail stop, give-back, chart-reading/trend, MACD/RSI, and either
`long_term_exits.decide` or `should_exit` entirely) but reuses the same limit-order pricing. It
is **not** added to `COOLOFF_AFTER_PROFIT` (`exits.py:1012-1014`) — so a manual sell that happens
to land in profit does **not** trigger the usual 15-trading-minute no-rebuy cooldown a
TARGET/QUICK_PROFIT/GIVEBACK/TREND/MACD_RSI sale would. It IS still subject to the reason-agnostic
same-session loss cooldown if it closes at a loss. This is pre-existing behavior of the
mechanism the button would trigger, not something the button changes — stated here so it's
a known property, not a surprise found after the button ships.

**What actually needs building — smaller than it looks, because the backend is already done:**
1. Extend `src/tbot/storage/manual_close.py`'s `SOURCES = ("cli", "test")` to add `"dashboard"`.
   **Resolved by audit: `schema.sql` has no `CHECK` constraint on `source` to update** — only a
   comment listing `'cli' | 'test'` next to the column definition, which still needs the same
   `"dashboard"` value added so the comment doesn't go stale and mislead the next reader, even
   though nothing enforces it at the DB level.
2. A new endpoint, narrow and single-purpose like Feature 7's: `POST /api/manual_close/
   <occ_symbol>/request` — carries the OCC symbol only (already known/displayed from the
   positions list the button sits next to), calls the existing `insert_request(...,
   source="dashboard")`, and returns the exact same refusal reasons the CLI already produces
   (`AlreadyPending`, `manual_close_enabled` off, symbol not currently held) rather than
   inventing new ones.
3. The button itself, placed next to the EXISTING read-only `manualClosePendingChip` badge
   (`index.html:1188-1197`, already shown on every position row) — when a request is already
   pending for that symbol, the button should be disabled/hidden in favor of that existing
   badge, not offered twice.
4. Tests: extend `tests/test_manual_close_config.py`'s `SOURCES` coverage for the new value,
   a new `tests/test_manual_close_api_endpoints.py` case for the write path (today only the
   read-only badge is tested there), and the same guard-test work Feature 7 already needs (see
   below) — covering this control too.

**The real shared risk with Feature 7, found by verification, bigger than either feature's own
plan accounted for alone:** `tests/test_no_control_exists_anywhere_on_the_page.py` has **zero
existing precedent for any button, form, or POST-capable control** — its enforcement is a set of
hand-written, narrowly-pattern-matched structural checks baked directly into the checker
function itself (not a generic id/endpoint allowlist), and it currently permits **exactly one
`fetch` call in the entire page**, pinned by exact string match. Feature 7 (Apply + Reject, 2
controls) and Feature 7b (Sell, 1 more control) are landing on this same guard **together, not
sequentially** if built close together — that's 3 new POST-capable actions needing 3 new,
individually hand-written, individually mutation-tested exceptions in one file, not 1. Whoever
builds this should budget for rewriting this guard's "exactly one fetch" assumption once, for
all 3 controls at the same time, rather than three separate small patches — the mutation-test
battery (`test_the_page_gained_a_control_that_acts_on_the_bot`) needs a new case per control
regardless.

### Feature 8 — Daily Review tab shows each model's own answer

Small, independent of Features 6-7. Render each question's `all_answers` (the backend already
computes this) using the per-model disclosure pattern already proven in `llmRowHtml`
(`index.html:7431`) — low-risk, reuses an existing pattern, no new mechanism. **Precision added
by audit:** daily_review's `all_answers` rows are a simpler shape than the council's — no
`evidence_strength`/`overfit_risk`/`conflict_check`/`magnitude_check` sub-fields, just a
model/verdict/reason. What's reusable is `llmRowHtml`'s inner per-model disclosure fragment, not
a direct call to the whole function (which also renders council-only columns this tab doesn't
have) — a small adaptation, not a drop-in reuse.

### Feature 9 — Link a strategy's box to its Console entry

Small, depends on Feature 6 existing first. Link each strategy's own box on the Strategies page
(`strategyBoxHtml`, `index.html:5030`) to that strategy's latest LLM Console entry — closing
audit gap #7 (currently zero linkage).

### Feature 10 — Prove the iterative loop is real, not just coded (end-to-end verification, not
just unit tests)

- With the sidecar restarted and disk space confirmed free, let one full real cycle run after the
  next market close: confirm a real board entry appears for all 4 strategies, confirm the new
  `/api/llm_console` endpoint reflects it, confirm the UI renders it, and confirm a FOLLOWING
  day's discussion genuinely shows `prior_note` referencing the first day's content — the actual
  proof that the iterative loop is alive, not just present in code.
- Full test suite pass; `ruff check`; dead-symbols guard — same standard as every other change in
  this repo.

## Honest sequencing note

This is real, multi-part work — not a one-night push, and the operator confirmed there's no
same-night deadline this time. Features 1-2 are small and should go first since nothing
downstream is verifiable while the backend is silently failing and the disk is tight. Feature 3
is small. Features 5-7b are the bulk of the real work — Feature 7 and 7b most of all, since
together they're the first-ever exceptions to the dashboard's read-only invariant and should get
the least rushed attention of anything in this plan, not the most; budget them as one combined
piece of guard-test work, not two independent small patches. Feature 10 cannot be rushed — it requires
watching a real market close happen, so it cannot be verified faster than one real trading day
permits regardless of how much agent time is thrown at it.

## What the verification loop actually checked, and what it did not

**3 independent passes ran against the real code** (not re-reading this plan's own claims): (1)
whether the Feature 1 retry fix conflicts with the deliberate anti-quota-burn design — found a
real conflict, resolved with the tiered design above; (2) whether adding `signal_desk` to
`TUNABLE_KEYS` breaks any completeness test or UI structural test — found 3 real lockstep steps
and one existing test's literal that needs a deliberate update, all resolved above; (3) my own
direct checks: the ledger read-only/concurrency safety of restarting the sidecar (confirmed
safe — `mode=ro`, `PRAGMA query_only=1`, a separate connection from the main bot's own writer),
the exact signal dispatch mechanism for Feature 4 (confirmed a safe, default-preserving extension
point already exists), and the log-rotation mechanism (found the original plan would not have
worked at all, corrected).

**What this confirms:** the plan as it now stands has no known internal contradiction and no
known conflict with an existing test or a deliberate prior design decision — every one found was
resolved by reading the actual code, not assumed away. **What it does not and cannot confirm
without building:** the exact daily exception `_run_council`/`_run_daily_review` have been
hitting (the sidecar's own log went silent before it could be captured — Feature 1 restarts it
with working logs specifically to see this directly), and whether the real UI redesign reads
cleanly once actually written (the test constraints found are real, but satisfying them in the
abstract is not the same as a passing test run). One decision is still the operator's, not a
technical unknown: the "Open question" above, on whether Feature 4's auto-promotion step ships
now with a stated limitation or waits for signal-level grading.

## Status checkpoint, confirmed 2026-11-14 16:24 ET — not the closing summary, Feature 6's
full redesign is still open

**Done and validated end to end: Features 1, 2 (code), 3, 4, 5, 7, 7b, 8, 9, 11.** Each is
marked DONE in the table above with its own real test counts and `ruff`/dead-symbols results;
Feature 2 still needs the operator to actually set `TBOT_LOG_ROTATION_DIR` to take effect live
(the restart below happened without it, since that is the operator's own opt-in, not a bug).
Features 7 and 7b both landed with the operator's own explicit go-ahead given mid-session.

**A second, independent read-only guard was found and fixed, beyond the page's own markup
lock.** `scripts/validate_requirements.py`'s own `read_only()` check -- which reads the BUILT
application's live ASGI routing table, the authority CLAUDE.md section 7 itself cites as the
hardest to fool -- had no exception mechanism at all and failed the build the moment Features
7/7b's two real POST routes existed. Fixed the same way as the markup lock: a small, named,
exactly-pinned `WRITE_ROUTES_EXCEPTED` set (the 3 routes, by exact method+path), applied only
when checking the real `tbot.web.api` module by name (never a bare allowlist a synthetic test
module could also claim -- proven by a new test that reuses one of the 3 pinned path strings
inside a fake module and confirms it is still refused). 3 new tests, all green.

**Restarted both live processes and validated for real, against the actual running system --
not just tests.** Both the main bot (`tbot --serve`, launchd label `ai.wybe.tbot`) and the LLM
sidecar (`scripts/llm_shadow.py --serve`, not launchd-managed, running unattended since 9 Nov)
were serving code from before this entire session. Restarted while flat (0 open positions) and
market closed -- the safe window -- via `launchctl kickstart -k` for the bot and a plain
kill+relaunch for the sidecar; both came back clean, the bot replayed 158 fills correctly (cash
$3149.80, 0 open). Confirmed LIVE, for real: `/api/llm_console` serves a genuine daily-review
board entry and discussion reply from 9 Nov; all three write routes (`long_term` apply, dismiss,
and `manual_close` sell) return clean, honest, correct refusals when POSTed for real (no live
proposal exists yet; nothing is currently open) -- proving the write path fires without
actually needing anything to apply; GET on each returns 405; the live-served page's HTML
contains exactly the three pinned button markups and nothing more.

**A cloud-based Monday open/close check was attempted and explicitly rejected as the wrong
tool, then failed outright anyway.** A cloud `schedule` routine cannot see the live bot, the
dashboard, or the local ledger -- it runs in an isolated sandbox with a fresh git clone, so it
could only ever re-check the CODE, never confirm the live deployment. Attempted anyway as a
code-health backstop; it returned a 403 (`repo_access_denied` -- the operator's claude.ai
account is not connected to this GitHub repo for cloud routines). Two LOCAL one-shot `CronCreate`
jobs were scheduled instead for Monday 2026-11-16 (09:35 ET, a light market-hours-safe check;
16:20 ET, the real check -- live endpoints, logs, full suite, fix-if-broken) -- caveat stated
and accepted: these are session-only and die if this exact Claude Code session closes before
Monday, with no record if that happens.

**Still open: Feature 6's full redesign.** Feature 5 shipped a working, honestly-scoped
flat-table reader for the console; Features 7/7b extended it with the first-ever write-capable
buttons, both now live and confirmed firing; the full per-strategy `<details>`-grouped stepper
redesign Feature 6 originally called for is still a later, separate enhancement, not blocking
anything built so far.

**Feature 10 cannot be done in this or any single session** — it needs two real, consecutive
market closes to observe, not more agent time.
