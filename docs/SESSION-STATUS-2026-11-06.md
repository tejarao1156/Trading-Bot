# Tonight's requests — status (6-8 Nov 2026, reordered 8 Nov so TO DO leads and DONE trails, per your ask — "push what are building yet to build on to the top and all done with bottom")

🟢 Done and verified · 🟠 In progress right now · 🔴 Not started yet

This file is hand-maintained as a quick-scan view of everything requested
tonight (and the last few days). It is a normal file in this repo — safe to
open, read, and leave open in VS Code; it updates whenever asked, and nothing
else writes to it. Per your "don't keep anything waiting, just keep on
running" (7 Nov) and "keep on running until everything is done" (8 Nov):
nothing below waits for a go-ahead except a real external blocker (an API key
only you can supply) — each item starts automatically once the one before it
in its own lane is done, verified, and live.

**Layout, as asked:** `## 🔴 TO DO` leads with everything not shipped yet, in
build order. `## Deferred` holds the few things explicitly paused by your own
decision — neither done nor queued. `## ✅ DONE` trails with everything
shipped and verified. A `## Design background` appendix at the very end holds
the longer explainer write-ups (why a design was chosen, the numbers behind
it) so the status buckets above stay a clean list, not a mix of status and
essay.

## Right now — live per-task status (refreshed every 5 min, or on any real state change)

Updated 2026-11-08 18:22 ET. **All 6 groups merged, committed and pushed to
`origin/base_tsla`.** Three full-suite runs total: two discarded as
contaminated (editing tracked files in the same working tree while they ran
— on me, not a real bug; fixed by waiting for a run to fully finish before
touching anything again), the third and a fourth (Group 5's own, separate
run) both passed with exactly one failure each time, the same already-known
pre-existing flake (`test_the_trend_log_line_never_raises_when_the_reading_
is_malformed`) — accepted per standing guidance. Along the way this
session's own changes surfaced and fixed 9 real issues, none of them flakes:
a forbidden `<input>` search box on the new LLM Council tab (CLAUDE.md
section 7 — replaced with browser-native Ctrl+F guidance), a second scripted
click handler the same rule forbids (replaced with a native `<details>`
disclosure), several hardcoded 2-tab assumptions across test files that
broke once the dashboard grew to 4 tabs (including a regex that silently
couldn't see a hyphenated tab name at all), two stale table/row-count
assertions after the new `strategy_parameter_candidate` table, two
"new symbol/reader needs classifying" guards for the long_term port
(`quote_age_for`'s exit-vs-entry classifier, the shadow_prediction reader
list), and one that Group 5's own diff introduced by accident (its stale
worktree's version of `test_model_layer_import_boundary.py` deleted the
exception that lets the vendored Kronos package keep its own legitimate
relative imports — restored). Group 5 also now carries the operator's
primary/backup model fallback: `TBOT_LLM_COUNCIL_PRIMARY_MODELS` /
`TBOT_LLM_COUNCIL_BACKUP_MODELS`, comma-separated OpenRouter model ids, both
empty by default (today's behaviour, unchanged, until filled in); the
backup panel is tried, once, only when the primary panel came back empty or
`INSUFFICIENT_PANEL` for that one proposal. The bot was restarted and
live-verified after each push (new endpoints, new tabs, no console errors).

| # | Task | State | ETA |
|---|---|---|---|
| 0 | Opening-drive measured-target fn (unblocks the whole tuning pipe) | 🟢 Merged, clean full suite, committed and pushed | Done |
| 1 | Shared candidate framework + `opening_drive` handler | 🟢 Merged, clean full suite, committed and pushed | Done |
| 2 | `macd_rsi` handler | 🟢 Ported onto Group 1's canonical framework (own copy discarded), 13 tests incl. a same-side dedup case + mutation-tested, merged and pushed | Done |
| 3 | `strategy_space` handler (+ one read-only accessor) | 🟢 Ported onto the canonical framework, 13+8 tests + mutation-tested, merged and pushed | Done |
| 4 | `long_term` handler (sandbox test only) | 🟢 Ported onto the canonical framework (entry+exit side), 22 tests + mutation-tested, merged and pushed. Exit-side context wiring into the live cycle is a stated, documented gap — not done by this build, see the module's own "Wiring" note | Done |
| 5 | AI council backend (sidecar extension) | 🟢 Merged, including the primary/backup model fallback mechanism (model ids still to be filled in — deferred by the operator to this evening), clean full suite, committed and pushed | Done |
| 6 | "LLM Council" tab + Data tab (`index.html`, one worktree) | 🟢 Manually integrated (its worktree was stale), panel-coverage guard fixed (hyphenated-tab-name regex gap), forbidden search `<input>` replaced, merged and pushed | Done |

**Left for a separate, unhurried session (operator's own call, not urgent
tonight):** the actual `TBOT_LLM_COUNCIL_PRIMARY_MODELS`/
`TBOT_LLM_COUNCIL_BACKUP_MODELS` model ids; a Robinhood/live-money
discussion, explicitly deferred to next week; Phase 3 (shadow
auto-promotion) and Phase 4 (the paper pop-up), which were never part of
tonight's push and still wait on `long_term`'s real candidate results.

Correction from the earlier version of this table: groups 1-6 did NOT need
to wait for Phase 0 to merge first (no real code dependency — they build
generic infrastructure against synthetic test data), so all 6 were launched
in parallel with Phase 0's own verification, not after it. Each group is
working in its own isolated git worktree, told explicitly not to commit,
push, restart the bot, or run the full suite itself — that happens
centrally, one group at a time, with a full regression run between each
merge (that part stays sequential no matter how many build in parallel).
Group 1 merges first (2-4's interface depends on its real shape); group 4
(`long_term`) merges last on purpose, regardless of build order. Phase 3
(shadow auto-promotion) and Phase 4 (the paper pop-up) are **not** in this
push — both wait for group 4's real results and get their own unhurried
session.

---

## 🔴 TO DO

### AI-reviewed, self-testing parameter tuning — approved plan, 8 Nov

Full plan: `~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md`.
Your asks, confirmed: AI-review a suggestion before anything happens to it
(3-4 free OpenRouter models, one independent round each, not a long back-and-
forth); test a cleared suggestion safely before it counts for anything;
shadow switches itself over automatically once proven at **20** independent
trades (your explicit call, not this repo's usual 30); `long_term` (paper
trading) always waits for your explicit yes, via a dashboard pop-up.

| Phase | What | Size | Status |
|---|---|---|---|
| 0 | A real measured-target method for `opening_drive_move_threshold` (the pipe was empty — every key returned "insufficient" every night) | Small | 🟢 Done — see "Right now" above (task #0) |
| 1 | The AI council — extends the existing `tbot.llm.shadow` sidecar, 3-4 live-free-verified OpenRouter models via `ModelCatalog`, closed yes/no/why reply only, never a number | Medium | 🟢 Done — "Right now" task #5 (AI council backend); primary/backup model ids still to be filled in |
| 2 | Safe testing, one strategy at a time — a parallel, zero-risk copy of a strategy's own already-pure decision function tries the proposed value on real cycle data; `opening_drive` first, then `macd_rsi`, `strategy_space`, `long_term` last | Large (4 strategies) | 🟢 Done — "Right now" tasks #1-4; `long_term`'s exit-side live-cycle wiring is a stated, documented gap |
| 3 | Shadow auto-promotes itself at 20 independent trades, structurally unable to ever fire for `long_term`; needs a new dated CLAUDE.md section 5 entry | Medium | 🔴 Designed in full, not started — deliberately held back for its own unhurried session |
| 4 | The paper-trading pop-up — reuses `tier_promotion.compute_eligibility` (built, tested, zero callers today); nothing applies without your yes | Medium | 🔴 Designed in full, not started — waits on Phase 2's `long_term` candidates earning real results first |

### UI build queue (in order; each starts once the one before it is done and verified)

| # | Item | Size | Status |
|---|---|---|---|
| 6 | Data tab — GEX + option-flow detail | Medium | 🟢 Done — "Right now" task #6. Full options-chain detail / graphs beyond GEX and the busiest-contracts table was not part of tonight's build |
| 7 | Promotion-readiness popup (5 days / 30+ trades / 80% win rate → alert → your confirm → manual promotion) — now the same thing as Phase 4 above, folded together | Small-medium | 🔴 Folded into the plan's Phase 4 |
| 8 | LLM sidecar actually running live | Blocked | 🔴 Needs you to supply `OPENROUTER_SHADOW_KEY` |
| 9 | Standing shadow research loop (model proposes its own book variants) | Blocked | 🔴 Depends on #8 |
| 10 | Real-time, scenario-aware learning for the strategy space — researched (`docs/audit/research/real-time-scenario-learning-2026-11-03.md`), never built. Different from #9: #9 is the model proposing new book ideas; this is the bot behaving differently by market scenario | Large, open research question | 🔴 Lowest priority |

### Audit-driven backlog — from `docs/AUDIT-2026-11-07-full-system-review.md`, added 8 Nov (remaining items)

**Group B — strategy-direction items, shadow-learning only** (per the 6 Nov standing principle: every new idea is built shadow-only, as its own isolated candidate; promotion is per-candidate, never bundled, and still needs your explicit go-ahead plus the 30-trade floor):

| # | Idea | What gets built | Why shadow-only first | Status |
|---|---|---|---|---|
| S4 | Selling volatility, not buying it, is the main real edge in options (audit professional-practice table) — the one-off VRP study (8 structures, 33 sessions) found 0/8 worked, mainly from giving up the overnight premium | A **standing** shadow arm tracking hypothetical multi-leg option-selling payoffs against live quotes, continuously — same record-only method as the original study, no order of any kind ever placed | Bigger build than S1-S3; needs its own schema table and design pass | 🔴 Queued — detailed, not started |
| S5 | Whether trading only TSLA is an accepted risk or worth revisiting (audit suggestion #11) | No build — SPY/QQQ was already researched in depth and shelved on real evidence | — | Needs your explicit answer, not a build |

### Raw-feature-capture follow-ups

- 🔴 Trace `signal_desk`'s five generators one level deeper to find their actual per-generator raw numbers, before deciding whether to fold them into `shadow_decision_features` too.
- 🔴 `strategy_space`'s separate-record gap (it never writes to `shadow_prediction` at all) — its own, larger, pre-existing item, tracked separately from raw-feature capture.
- 🔴 Register the other eight `register_measured_target` keys (`macd_rsi_rsi_low`/`_high`, `macd_rsi_adx_flat`, `strategy_space_bound_z`/`_min_fold_fraction`, `long_term_stop_fraction`/`_take_profit_fraction`/`_target_dte`) — `opening_drive_move_threshold` is the first, Phase 0 above.

---

## Deferred — explicitly paused by your own decision, not queued

- Paper → real/production Webull account promotion — you said don't worry about it yet; revisit once shadow→paper is proven out.
- Full codebase restructure/modularization — never confirmed as an actual request; nothing done.
- S4 and S5 above are flagged but not actively building yet (S4 needs S1-S3 to land first; S5 needs your decision, not code).

---

## ✅ DONE

### Queue item #1 — raw-feature capture (done 7 Nov evening)

🟢 New `shadow_decision_features` table, sibling to `shadow_prediction` on the
same `(cycle_at, occ_symbol)` key as the existing `shadow_prediction_context`
pattern. Captures `opening_drive`'s ADX reading (previously logged but
discarded) and `macd_rsi`'s four previously-discarded indicator values
(`rsi_prev`/`macd`/`macd_signal`/`hist_prev2`), plus `volume`/`open_interest`
for every signal regardless of which proposer fired. `signal_desk`/
`strategy_space` stay out of scope, stated plainly. Write-only by design —
nothing reads it into a decision yet. 8 new tests, `ruff` clean, full suite
clean apart from two confirmed-environmental flakes. Commit `488cf785`,
pushed, bot restarted and verified live (schema confirmed directly against
the running database).

### Queue item #2 — per-trade parameter readout in the UI (done 8 Nov)

🟢 `shadow.load_decision_features` reads item #1's `shadow_decision_features`
table back out, keyed by `(cycle_at, occ_symbol)`. Wired into
`/api/strategy_boxes` via a new readout helper so every trade/open-position
row can show what `opening_drive`/`macd_rsi` actually read at decision time;
`long_term` reads its own `why_bought['drive']` directly (its `opened_at`
isn't the decision `cycle_at`, so a table join would miss it).
`signal_desk`/`strategy_space` get an explicit `features_note` stating
plainly they aren't captured yet. Rendered in `index.html` as a collapsed
`<details>` "params" disclosure under each row, only when a reading exists.
Display-only — nothing here feeds a decision. Commit `72d224b6`.

### Queue item #3 — per-strategy "Changes" column (done 8 Nov)

🟢 Every strategy box now has a right-side "Changes" column listing what the
parameter tuner has proposed or refused for that strategy (key, old value,
proposed value, date, status) — read straight from the existing
`/api/parameter_proposals` endpoint, no backend change needed. Empty for
every strategy today: `propose_nudge` has no measured-target method yet for
any whitelisted key, stated plainly in the column ("none yet") rather than
hidden. Targeted tests green (34/34), full suite clean apart from the one
known pre-existing flake
(`test_the_trend_log_line_never_raises_when_the_reading_is_malformed`).
Commit `08eeee10`, pushed, bot restarted (market closed, Sunday),
live-verified via `/api/parameter_proposals` and a real-browser
`verify_ui.py` pass (strategy-boxes-shadow rendered, no JS errors).

### Queue item #4 — TRADE-LEARNING-LOOP Phase 3, the scheduled nightly caller (done 8 Nov)

🟢 `parameter_tuner.run_nightly_proposals` calls `propose_nudge` + `record_proposal`
for every `TUNABLE_KEYS` strategy/key pair, reading each key's live config
value. `maybe_run_nightly` gates it to once per trading day, after that
day's session closes, with state in a tiny JSON file under
`config['data_dir']` (same atomic-write pattern as `opening_drive.json`'s
`FiredLog`, but fail-open on an unreadable file since a duplicate pass is
harmless — `record_proposal` is idempotent). Wired into `app.py`'s main
cycle via a new `_run_parameter_tuner_nightly` method, called right after
`_learn` and guarded the same way every cycle stage is (try/except, never
raises out of the cycle) — no new scheduler to keep alive across a
restart. `strategy_parameter_proposal`'s `dead_tables_baseline.txt` entry
is removed: its own text named this exact build as the reason it had no
reachable writer, and that reason is gone now. **The "Jev as a second
opinion" half is not built** — no sidecar credential on this host, the
same gap `model_proposed_books`/`strategy_space` already ship around;
documented inline where that seam would go (now superseded by the AI
council plan above, which is the real design for that seam). 10 unit
tests plus a real-cycle integration test in `test_app.py`, both
mutation-tested by hand (confirmed to fail with the once-a-day gate
disabled). Two real issues caught and fixed before merge: a stale
`dead_tables_baseline.txt` line, and a literal `"nightly_learning.py"`
substring in a docstring comment that false-positived an unrelated
script's "who calls this" guard. Full suite clean apart from the two
known pre-existing flakes. Commit `828f8df9`, pushed, bot restarted
(market closed, Sunday). **Not yet observed firing in production** —
today is Sunday, no session to close; first real observation is after
Mon 9 Nov 2026's 16:00 ET close.

### Audit-driven fixes — Group A (A1-A6) and Group B (S2+S3), done 8 Nov

🟢 **Group A** (`docs/AUDIT-2026-11-07-full-system-review.md`, section 3):

| # | Finding | Fix | Status |
|---|---|---|---|
| A1 | `net_dollars` overcounted ~20x (audit 3.4) — sums every graded row, including a still-open position re-scored every cycle, instead of deduplicating like `effective_n` already does | Sum over `independent_rows(graded)` instead of the raw list in `shadow.py` | 🟢 Done, commit `ba5fa22b` — live-verified: `opening_drive` now reads -$500, matching the hand-verified -$497 from the 6 Nov note |
| A2 | A demoted strategy keeps placing paper orders until someone restarts the bot (audit 3.1) — config is only loaded at boot, never re-read live | `Engine.refresh_promoted_strategies`, wired from `app.py`'s own boot settings-read/overlay logic | 🟢 Done, commit `2b3e8ea0` |
| A3 | `WEBULL_CHAIN_EXPECTED_GAP_S` is still the placeholder `60.0` (audit 3.9) — 6,143 real measured rows (p50=5s, p90=8s) already sit in the DB unused | `_measured_webull_chain_gap_s` computes the real p90 (confirmed 7.0s live) and logs it loudly at boot. **Not** swapped into the live `expected_gap_s` threshold — needs your sensitivity call first | 🟢 Measured + logged, commit `2b3e8ea0` — swap-in still needs your decision |
| A4 | Promoting a tuned parameter never resets the learning window (audit 3.5) — `bump_parameter_version` has zero callers | Called from inside `config_sync.py`'s promote step; `TUNABLE_KEYS`/`STRATEGY_OF_TUNABLE_KEY` moved to `tier_promotion.py` to respect the model-layer import-boundary test | 🟢 Done, commit `2b3e8ea0` |
| A5 | A rejected model-proposed book's reason is never shown; no field marks a book as model-written (audit 3.7, 3.8) | Provenance field on `BookSpec`/API response; a read path for rejected rows | 🟢 Done, commit `07460a41` — `BookSpec.origin` ("hand"/"model"), new `/api/model_proposed_books`, live-verified: 29 books all `origin:"hand"` |
| A6 | Stale "twelve minute" docstring in `opening_drive.py`; dashboard caveat conflates `strategy_space`'s structural zero-sample gap with the other strategies' missing-feature gap (audit 3.3 docstring half, 3.6) | Fix the docstring; one caveat sentence on the parameter-proposals panel | 🟢 Done, commit `1ac4c5f1` — live-verified: parameter-proposals panel shows the structural caveat on `strategy_space` |

🟢 **Group B** (shadow-only, per the 6 Nov standing principle): S2 shipped
as `lab_signals.momentum_wall_avoid` + two new Strategy Lab books
(`K_wallavoid`/`K_wallavoid_inv`, roster 27 → 29); S3 shipped as a new
`shadow_sizing_overlay` table logging a hypothetical IV-inverse quantity
beside the real fixed size, write-only, nothing reads it into a decision
yet. **S1 declined, not built** — it needs `BarSeries` plumbing into
Strategy Lab that doesn't exist yet; shipping a mislabeled approximation
was refused, same discipline as the earlier-declined long_term-variant and
W5 ideas. Commit `9e6c0704`.

🟢 One combined full-suite run on the fully-settled tree (all three builds
together) — clean apart from the one known pre-existing flake
(`test_the_trend_log_line_never_raises_when_the_reading_is_malformed`,
unrelated, already tracked). `ruff check` clean on every touched file.
`docs/AUDIT-2026-11-07-full-system-review.md` committed alongside Group A's
fix commit, since its findings are what A2/A3/A4/S1/S2/S3 are built from.

### Per-strategy-box build, Phases 1-2 of the per-strategy learning loop, and everything else shipped 6-7 Nov

- 🟢 Strategy Space — 18 textbook trading signals adapted onto TSLA options, backtested, gated by evidence, shadow-tracked live, its own "Strategies" page (2-3 Nov, multi-day build G1-G5, fully merged)
- 🟢 `learning_act_threshold` revised 0.40 → 0.30 → 0.33, `news_cluster_enabled` added, pinned True on prod (2 Nov, SENSITIVITY-1102)
- 🟢 `long_term`: its own R2 position cap; cleared a stale `max_cost_per_contract` row (4 Nov, `b040ba46`)
- 🟢 `long_term`: stop its own held lot from starving its next candidate (4 Nov, `91a2d6c4`)
- 🟢 Narrow the live hot-band to 21 DTE, paper only (4 Nov, `4d65628e`)
- 🟢 `opening_drive`: record-only ADX trend-strength logging (5 Nov, `ef13c316`)
- 🟢 Dashboard cut to two tabs — Paper Trading / Shadow-Learning (`a604f499`)
- 🟢 Strategy tier-promotion gate — only `long_term` places real orders, the rest shadow-only (`7b6c197f`/`adfac41f`)
- 🟢 `long_term_max_fires_per_day` widened 2 → 10, deployed and confirmed live (`aafa0edd`)
- 🟢 Disk cleanup — ~11 GB freed; research-brief triage — 19 stale briefs deleted
- 🟢 Shadow P&L & activity panel — open/closed, win/loss, net $, today/week/all-time, per strategy (`2dad6284`)
- 🟢 LLM given real decision-making authority, shadow only, in Strategy Lab (`ee7227d7`); CLAUDE.md section 3 override documented with your verbatim words
- 🟢 ngrok tunnel (now superseded by the Cloudflare tunnel below) and the research into whether each shadow strategy can scale to 5+ trades/day (caught and corrected a real ~20x error in that research pass's own first draft before reporting it — same bug as A1 above, found independently twice now)
- 🟢 Per-strategy box: potential / open / closed / all trades, for every strategy, both tabs — one box per strategy, 4 sub-sections, date/time + $ on every trade, win/loss split. `GET /api/strategy_boxes`, commit `3e3db6ed`. `long_term` correctly excluded from Shadow/Learning's display (it's promoted; shown only in Paper Trading).
- 🟢 Strategy Lab's 27 books get an "all trades" list from their own event journal; the Lab roster grew 24 → 27 (`H_lowbar`, `J_rsimacd_loose`/`_inv`), commit `ce203838` — two ideas deliberately **not** built: a `long_term`-style overnight-hold variant (needs its own parallel structure) and W5 (opening-range breakout on relative volume — the data it needs isn't available in Strategy Lab's input yet). Both still open, not quietly dropped.
- 🟢 Per-strategy boxes: scrollable, sorted most-recent-first, "closed"/"all trades" windowed to the last 30 days (older stays in the DB, just not displayed); `last_trade_at` stays unwindowed so a quiet strategy still says so — your ask, 7 Nov.
- 🟢 Win/loss trend summary on every box: day/week/2-week/4-week counts vs. the prior window of the same length, read from full history, no fabricated 0% when there's no prior data.
- 🟢 **TRADE-LEARNING-LOOP Phases 1+2** (full design and rationale kept in Design background, below) — `src/tbot/learning/parameter_tuner.py` (20-trade propose floor, bounds/dead-zone, isolate-never-apply proposal table, demotion verdict) + `GET /api/parameter_proposals` + dashboard panel. 21+5 tests passing. Documented in CLAUDE.md section 5 (TRADE-LEARNING-LOOP, 7 Nov) with your verbatim words.
- 🟢 Full-suite verification done properly (two earlier ambiguous/truncated attempts correctly discarded rather than trusted); found and fixed 5 real guard-test gaps (table-count bump, pending-symbol baselines, a shadow-reader allowlist, an XSS-guard variable-name collision). The 6th and 7th flakes traced to real causes, not code bugs: a pre-existing test-order flake, and a nightly-row race caused by a standing daemon (`status_board.py`, since deleted, then re-confirmed as a second cause, `quota_sentinel.py`, which is real wanted infrastructure and stays).
- 🟢 Pushed (`6d541d83`, `ac3a966f`, `3e3db6ed` and others), restarted live each time (market closed each time, one open `long_term` multi-day hold carried correctly across every restart), clean boot logs, real browser check (`verify_ui.py`) confirming every new panel renders with live content.
- 🟢 Research: raw-feature-capture's own design pass — traced exactly which indicator values each proposer computes vs. what reaches storage, confirmed `volume`/`open_interest` were fetched but dropped, confirmed `strategy_space`'s separate-record gap is structural (not a capture bug), confirmed IV-rank/VIX are genuinely unavailable rather than just unstored. This research is what item #1 above was built from.
- 🟢 Cloudflare Quick Tunnel to the dashboard, replacing the rate-limited ngrok one — `https://halloween-brakes-smallest-develops.trycloudflare.com` (ephemeral; changes if the tunnel process restarts).
- 🟢 Full-system audit — 5 reviewer passes + a professional-practice comparison + prioritized suggestions, written to `docs/AUDIT-2026-11-07-full-system-review.md`, now committed alongside the Group A fix commit (`2b3e8ea0`) since A2/A3/A4/S1/S2/S3 are built directly from its findings.
- 🟢 Confirmed to you directly: the UI's 30-day display window (everything older stays in the DB) was already true before this week; shadow/paper decisions now have their raw parameters stored in the DB, live from the 7 Nov evening restart forward (covers Monday).

---

## Design background (reference only — not a status; see TO DO/DONE above for what's actually shipped)

### Why the per-strategy learning loop looks the way it does (asked 7 Nov)

Your ask: a loop that "understands the strategy by watching its own result,"
across every shadow strategy, with a path to Paper Trading too, and a role
for the Jev model — "even if it make mistake, it should be able to fix that."
Confirmed buildable. Honest limit, stated up front and still true: it can
learn in a disciplined, bounded way from real evidence; it cannot promise
more profit or zero losing trades — that depends on whether a strategy has
real edge to learn from, which no amount of engineering can manufacture.

**What already existed before this:** the only live, automatic learning loop
is `tbot.learning.calibration.calibrate` — all global, none per-strategy
(reweights news-source trust, tightens event-class priors below a 40% hit
rate, adjusts confidence-band floors, recalibrates the fill-price model).
Zero references to it anywhere in Strategy Lab, confirmed by grep.

**The real numbers that show "just let it run" isn't enough on its own:**

| Strategy / book | Independent trades | Win rate |
|---|---|---|
| `opening_drive` | 33 | 24.2% (net **-$497**) |
| `C_middle` | 18 | 17% |
| `D_momentum` | 17 | 18% |
| `D_momentum_inv` | 18 | 61% |
| `E_meanrev` | 54 | 43% |
| `E_meanrev_inv` | 56 | 39% |

Only 3 clear the 30-trade floor; the two with a real sample are currently net
losers or coin-flips.

**The floor is split, not one flat 30 (your decision, 7 Nov):** at 10 trades,
luck alone can make a true coin-flip strategy look 80% right or wrong (±31
points of noise); at 20 it's ±22; at 30 it's ±18. Landed on: **20 trades** to
*propose* a nudge (shadow-tested only, never live), **30 trades** to actually
*promote* one for `long_term`/paper trading, no floor at all for just
*looking* (the trend counts are observing, not deciding). **Shadow auto-
promotion is a dated exception to the 30-trade promote floor (8 Nov, your
explicit instruction)** — see the AI-reviewed self-testing plan above.

**Scope — both entry and exit timing, never a new rule:** entry-side knobs
(`opening_drive_move_threshold`, `macd_rsi_rsi_low`/`_high`,
`macd_rsi_adx_flat`, `strategy_space_bound_z`); exit-side knobs
(`long_term_stop_fraction`/`_take_profit_fraction`/`_target_dte`,
Lab books' `max_hold_hours`/`target_fraction`). Never in scope: inventing a
brand-new rule, or anything in cost-gate/fill-model/fee-schedule/R6/
sample-floor/kill-switch.

**The mechanism — one module, not six:** `tbot.learning.parameter_tuner`,
nightly, per strategy: read independent point-in-time-gated outcomes since
the last parameter change → gate at 20 → propose a bounded nudge to exactly
one pre-approved knob, same partial-move formula the news-calibration loop
already uses, clamped to `config.py`'s existing bounds → isolate, never
apply (written to a new table; where a Lab equivalent exists, the same nudge
also becomes its own new, independently-graded Lab book) → promote only
manually, via `config_sync`, once the proposal clears the full 30-trade bar
(or auto-promotes at 20, for shadow only — see above).

**Three follow-up questions, answered:**
- *Does `long_term`/Paper Trading get this too?* Not yet — it computes one
  candidate per cycle under its live config, with no parallel "27 differently
  configured copies" mechanism to run an isolated trial in. Building a
  `LongTermLab` is real, separate infrastructure (Phase 2 of the AI-reviewed
  self-testing plan above, last on purpose).
- *Where does Jev fit?* Superseded by the AI council design (above) — 3-4
  rotating free OpenRouter models, not just Jev, each giving an independent
  yes/no/why, never the source of the number.
- *Can it fix its own mistakes (demotion, not just promotion)?* Already
  running for Strategy Lab's 27 books (`Verdict.ELIMINATE`, 2 flagged right
  now). Missing: the same honesty for the five live shadow strategies, and a
  manually-applied demotion recommendation for `long_term` — never
  auto-applied, same as every paper-trading promotion.

Documented in `CLAUDE.md` section 5 (TRADE-LEARNING-LOOP, 7 Nov 2026) with
your verbatim words, same pattern as every other standing override here.

### Raw-feature capture — what the research found, file:line (asked 7 Nov afternoon, built 7 Nov evening)

Your ask, verbatim: "can you store all these values... at what time, at what
price, and all these parameters... so that in the future we can make it to
learn." This is the direct fix for the gap Phase 1 found: `propose_nudge`
cannot compute a real target for any entry-side knob because `PredictionRow`
only stored a derived `confidence` scalar, never the raw value that drove it.

- **`opening_drive`** — computes `DriveReading.move/.session_open/.last`,
  `ChartVerdict.macd_hist/.ema/.rsi/.close/.bars`, and `TrendStrengthReading.adx`.
  All of it was discarded at the write site before this build.
- **`macd_rsi`** — computes ten values (`rsi`, `rsi_prev`, `macd`, `signal`,
  `hist`, `hist_prev`, `hist_prev2`, `adx`, `move_pct`, `move_mult`); four
  never even reached `meta`. Same discard as above.
- **`long_term`** — has no indicator of its own; reads `opening_drive`'s
  `.direction` field only. Same raw features as `opening_drive`.
- **`strategy_space`** — structural finding, not a capture gap: it never
  writes to `shadow_prediction` at all; tracked separately above.
- **`signal_desk`** — five sub-signals return a `ConfidenceReading` with no
  typed raw numeric field; traced the shape, not yet the exact per-generator
  source number (tracked above as a follow-up).
- Already fetched, just dropped at the write site: `OptionQuote.volume` and
  `.open_interest` — now captured.
- Confirmed not a gap: bid-ask spread, minutes-since-open (both derivable).
- Confirmed genuinely unavailable: IV rank/percentile (no rolling history
  computed anywhere), VIX (zero references anywhere in this codebase).
- Schema precedent: `shadow_prediction_context` — a sibling table on the same
  `(cycle_at, occ_symbol)` key, written optionally, same pattern this build
  followed for `shadow_decision_features`.
