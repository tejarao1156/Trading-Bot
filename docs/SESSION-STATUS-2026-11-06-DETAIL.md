# Session detail, 6-8 Nov 2026 (moved out of `docs/SESSION-STATUS-2026-11-06.md`)

Moved here 8 Nov so the status file stays a single-line-per-item, colour-coded
view. Nothing below is a status — it is the record of what each item actually
was, why it was built the way it was, and the exact commits. The status file
links back here; this file is never pruned or rewritten, only appended to.

---

## Tonight's 6-group push (8 Nov): the full account

All 6 groups merged, committed and pushed to `origin/base_tsla`. Three
full-suite runs total: two discarded as contaminated (editing tracked files
in the same working tree while they ran — on me, not a real bug; fixed by
waiting for a run to fully finish before touching anything again), the third
and a fourth (Group 5's own, separate run) both passed with exactly one
failure each time, the same already-known pre-existing flake
(`test_the_trend_log_line_never_raises_when_the_reading_is_malformed`) —
accepted per standing guidance. Along the way this session's own changes
surfaced and fixed 9 real issues, none of them flakes: a forbidden `<input>`
search box on the new LLM Council tab (CLAUDE.md section 7 — replaced with
browser-native Ctrl+F guidance), a second scripted click handler the same
rule forbids (replaced with a native `<details>` disclosure), several
hardcoded 2-tab assumptions across test files that broke once the dashboard
grew to 4 tabs (including a regex that silently couldn't see a hyphenated tab
name at all), two stale table/row-count assertions after the new
`strategy_parameter_candidate` table, two "new symbol/reader needs
classifying" guards for the long_term port (`quote_age_for`'s exit-vs-entry
classifier, the shadow_prediction reader list), and one that Group 5's own
diff introduced by accident (its stale worktree's version of
`test_model_layer_import_boundary.py` deleted the exception that lets the
vendored Kronos package keep its own legitimate relative imports — restored).
Group 5 also now carries the operator's primary/backup model fallback:
`TBOT_LLM_COUNCIL_PRIMARY_MODELS` / `TBOT_LLM_COUNCIL_BACKUP_MODELS`,
comma-separated OpenRouter model ids, both empty by default (today's
behaviour, unchanged, until filled in); the backup panel is tried, once,
only when the primary panel came back empty or `INSUFFICIENT_PANEL` for that
one proposal. The bot was restarted and live-verified after each push (new
endpoints, new tabs, no console errors).

Per-task detail:

| # | Task | What happened |
|---|---|---|
| 0 | Opening-drive measured-target fn | Unblocks the whole tuning pipe — before this, every `register_measured_target` key returned "insufficient" every night, for every strategy, forever. Merged, clean full suite, committed and pushed. |
| 1 | Shared candidate framework + `opening_drive` handler | The canonical `tbot.learning.parameter_candidates` module (registry, `strategy_parameter_candidate` table, grading via `tier_promotion.MIN_TRADES`). Merged, clean full suite, committed and pushed. |
| 2 | `macd_rsi` handler | Ported onto Group 1's canonical framework (its own duplicate copy of the framework discarded), 13 tests incl. a same-side dedup case + mutation-tested, merged and pushed. |
| 3 | `strategy_space` handler (+ one read-only accessor) | Ported onto the canonical framework, 13+8 tests + mutation-tested, merged and pushed. |
| 4 | `long_term` handler (sandbox test only) | Ported onto the canonical framework (entry+exit side), 22 tests + mutation-tested, merged and pushed. Exit-side context wiring into the live cycle is a stated, documented gap — not done by this build, see the module's own "Wiring" note. |
| 5 | AI council backend (sidecar extension) | Merged, including the primary/backup model fallback mechanism (model ids still to be filled in by the operator), clean full suite, committed and pushed. |
| 6 | "LLM Council" tab + Data tab (`index.html`) | Manually integrated (its worktree was stale), panel-coverage guard fixed (hyphenated-tab-name regex gap), forbidden search `<input>` replaced, merged and pushed. |

**Worktree staleness, found and fixed along the way:** groups 1-6 did NOT
need to wait for Phase 0 to merge first (no real code dependency — they build
generic infrastructure against synthetic test data), so all 6 were launched
in parallel with Phase 0's own verification. Each group worked in its own
isolated git worktree. Group 1 merged first (2-4's interface depended on its
real shape); group 4 (`long_term`) merged last on purpose, regardless of
build order, for the most scrutiny.

Commits: `d892d67c` (Phase 0 + Groups 1-4 + 6), `cf3f533a` (Group 5),
`2df76888` (a status-doc staleness fix after the fact).

---

## Queue item #1 — raw-feature capture (done 7 Nov evening)

New `shadow_decision_features` table, sibling to `shadow_prediction` on the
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

## Queue item #2 — per-trade parameter readout in the UI (done 8 Nov)

`shadow.load_decision_features` reads item #1's `shadow_decision_features`
table back out, keyed by `(cycle_at, occ_symbol)`. Wired into
`/api/strategy_boxes` via a new readout helper so every trade/open-position
row can show what `opening_drive`/`macd_rsi` actually read at decision time;
`long_term` reads its own `why_bought['drive']` directly (its `opened_at`
isn't the decision `cycle_at`, so a table join would miss it).
`signal_desk`/`strategy_space` get an explicit `features_note` stating
plainly they aren't captured yet. Rendered in `index.html` as a collapsed
`<details>` "params" disclosure under each row, only when a reading exists.
Display-only — nothing here feeds a decision. Commit `72d224b6`.

## Queue item #3 — per-strategy "Changes" column (done 8 Nov)

Every strategy box now has a right-side "Changes" column listing what the
parameter tuner has proposed or refused for that strategy (key, old value,
proposed value, date, status) — read straight from the existing
`/api/parameter_proposals` endpoint, no backend change needed. Empty for
every strategy today: `propose_nudge` has no measured-target method yet for
any whitelisted key, stated plainly in the column ("none yet") rather than
hidden. Targeted tests green (34/34), full suite clean apart from the one
known pre-existing flake. Commit `08eeee10`, pushed, bot restarted (market
closed, Sunday), live-verified via `/api/parameter_proposals` and a
real-browser `verify_ui.py` pass (strategy-boxes-shadow rendered, no JS
errors).

## Queue item #4 — TRADE-LEARNING-LOOP Phase 3, the scheduled nightly caller (done 8 Nov)

`parameter_tuner.run_nightly_proposals` calls `propose_nudge` + `record_proposal`
for every `TUNABLE_KEYS` strategy/key pair, reading each key's live config
value. `maybe_run_nightly` gates it to once per trading day, after that day's
session closes, with state in a tiny JSON file under `config['data_dir']`
(same atomic-write pattern as `opening_drive.json`'s `FiredLog`, but
fail-open on an unreadable file since a duplicate pass is harmless —
`record_proposal` is idempotent). Wired into `app.py`'s main cycle via a new
`_run_parameter_tuner_nightly` method, called right after `_learn` and
guarded the same way every cycle stage is (try/except, never raises out of
the cycle) — no new scheduler to keep alive across a restart.
`strategy_parameter_proposal`'s `dead_tables_baseline.txt` entry is removed:
its own text named this exact build as the reason it had no reachable
writer, and that reason is gone now. **The "Jev as a second opinion" half is
not built** — no sidecar credential on this host, the same gap
`model_proposed_books`/`strategy_space` already ship around; documented
inline where that seam would go (now superseded by the AI council plan,
which is the real design for that seam, and shipped tonight — see the
6-group push above). 10 unit tests plus a real-cycle integration test in
`test_app.py`, both mutation-tested by hand (confirmed to fail with the
once-a-day gate disabled). Two real issues caught and fixed before merge: a
stale `dead_tables_baseline.txt` line, and a literal `"nightly_learning.py"`
substring in a docstring comment that false-positived an unrelated script's
"who calls this" guard. Full suite clean apart from the two known
pre-existing flakes. Commit `828f8df9`, pushed, bot restarted (market
closed, Sunday).

## Audit-driven fixes — Group A (A1-A6) and Group B (S2+S3), done 8 Nov

**Group A** (`docs/AUDIT-2026-11-07-full-system-review.md`, section 3):

| # | Finding | Fix | Commit |
|---|---|---|---|
| A1 | `net_dollars` overcounted ~20x (audit 3.4) — sums every graded row, including a still-open position re-scored every cycle, instead of deduplicating like `effective_n` already does | Sum over `independent_rows(graded)` instead of the raw list in `shadow.py` | `ba5fa22b` — live-verified: `opening_drive` now reads -$500, matching the hand-verified -$497 from the 6 Nov note |
| A2 | A demoted strategy keeps placing paper orders until someone restarts the bot (audit 3.1) — config is only loaded at boot, never re-read live | `Engine.refresh_promoted_strategies`, wired from `app.py`'s own boot settings-read/overlay logic | `2b3e8ea0` |
| A3 | `WEBULL_CHAIN_EXPECTED_GAP_S` is still the placeholder `60.0` (audit 3.9) — 6,143 real measured rows (p50=5s, p90=8s) already sit in the DB unused | `_measured_webull_chain_gap_s` computes the real p90 (confirmed 7.0s live) and logs it loudly at boot. **Not** swapped into the live `expected_gap_s` threshold — needs a sensitivity call first | `2b3e8ea0` — swap-in still open |
| A4 | Promoting a tuned parameter never resets the learning window (audit 3.5) — `bump_parameter_version` has zero callers | Called from inside `config_sync.py`'s promote step; `TUNABLE_KEYS`/`STRATEGY_OF_TUNABLE_KEY` moved to `tier_promotion.py` to respect the model-layer import-boundary test | `2b3e8ea0` |
| A5 | A rejected model-proposed book's reason is never shown; no field marks a book as model-written (audit 3.7, 3.8) | Provenance field on `BookSpec`/API response; a read path for rejected rows | `07460a41` — `BookSpec.origin` ("hand"/"model"), new `/api/model_proposed_books`, live-verified: 29 books all `origin:"hand"` |
| A6 | Stale "twelve minute" docstring in `opening_drive.py`; dashboard caveat conflates `strategy_space`'s structural zero-sample gap with the other strategies' missing-feature gap (audit 3.3 docstring half, 3.6) | Fix the docstring; one caveat sentence on the parameter-proposals panel | `1ac4c5f1` — live-verified: parameter-proposals panel shows the structural caveat on `strategy_space` |

**Group B** (shadow-only, per the 6 Nov standing principle): S2 shipped as
`lab_signals.momentum_wall_avoid` + two new Strategy Lab books
(`K_wallavoid`/`K_wallavoid_inv`, roster 27 → 29); S3 shipped as a new
`shadow_sizing_overlay` table logging a hypothetical IV-inverse quantity
beside the real fixed size, write-only, nothing reads it into a decision
yet. **S1 declined, not built** — it needs `BarSeries` plumbing into
Strategy Lab that doesn't exist yet; shipping a mislabeled approximation was
refused, same discipline as the earlier-declined long_term-variant and W5
ideas. Commit `9e6c0704`.

One combined full-suite run on the fully-settled tree (all three builds
together) — clean apart from the one known pre-existing flake. `ruff check`
clean on every touched file. `docs/AUDIT-2026-11-07-full-system-review.md`
committed alongside Group A's fix commit, since its findings are what
A2/A3/A4/S1/S2/S3 are built from.

## Per-strategy-box build, Phases 1-2 of the per-strategy learning loop, and everything else shipped 6-7 Nov

- Strategy Space — 18 textbook trading signals adapted onto TSLA options, backtested, gated by evidence, shadow-tracked live, its own "Strategies" page (2-3 Nov, multi-day build G1-G5, fully merged)
- `learning_act_threshold` revised 0.40 → 0.30 → 0.33, `news_cluster_enabled` added, pinned True on prod (2 Nov, SENSITIVITY-1102)
- `long_term`: its own R2 position cap; cleared a stale `max_cost_per_contract` row (4 Nov, `b040ba46`)
- `long_term`: stop its own held lot from starving its next candidate (4 Nov, `91a2d6c4`)
- Narrow the live hot-band to 21 DTE, paper only (4 Nov, `4d65628e`)
- `opening_drive`: record-only ADX trend-strength logging (5 Nov, `ef13c316`)
- Dashboard cut to two tabs — Paper Trading / Shadow-Learning (`a604f499`)
- Strategy tier-promotion gate — only `long_term` places real orders, the rest shadow-only (`7b6c197f`/`adfac41f`)
- `long_term_max_fires_per_day` widened 2 → 10, deployed and confirmed live (`aafa0edd`)
- Disk cleanup — ~11 GB freed; research-brief triage — 19 stale briefs deleted
- Shadow P&L & activity panel — open/closed, win/loss, net $, today/week/all-time, per strategy (`2dad6284`)
- LLM given real decision-making authority, shadow only, in Strategy Lab (`ee7227d7`); CLAUDE.md section 3 override documented with the operator's verbatim words
- ngrok tunnel (now superseded by the Cloudflare tunnel below) and the research into whether each shadow strategy can scale to 5+ trades/day (caught and corrected a real ~20x error in that research pass's own first draft before reporting it — same bug as A1 above, found independently twice now)
- Per-strategy box: potential / open / closed / all trades, for every strategy, both tabs — one box per strategy, 4 sub-sections, date/time + $ on every trade, win/loss split. `GET /api/strategy_boxes`, commit `3e3db6ed`. `long_term` correctly excluded from Shadow/Learning's display (it's promoted; shown only in Paper Trading).
- Strategy Lab's 27 books get an "all trades" list from their own event journal; the Lab roster grew 24 → 27 (`H_lowbar`, `J_rsimacd_loose`/`_inv`), commit `ce203838` — two ideas deliberately **not** built: a `long_term`-style overnight-hold variant (needs its own parallel structure) and W5 (opening-range breakout on relative volume — the data it needs isn't available in Strategy Lab's input yet). Both still open, not quietly dropped.
- Per-strategy boxes: scrollable, sorted most-recent-first, "closed"/"all trades" windowed to the last 30 days (older stays in the DB, just not displayed); `last_trade_at` stays unwindowed so a quiet strategy still says so.
- Win/loss trend summary on every box: day/week/2-week/4-week counts vs. the prior window of the same length, read from full history, no fabricated 0% when there's no prior data.
- **TRADE-LEARNING-LOOP Phases 1+2** (full design and rationale kept below) — `src/tbot/learning/parameter_tuner.py` (20-trade propose floor, bounds/dead-zone, isolate-never-apply proposal table, demotion verdict) + `GET /api/parameter_proposals` + dashboard panel. 21+5 tests passing. Documented in CLAUDE.md section 5 (TRADE-LEARNING-LOOP, 7 Nov).
- Full-suite verification done properly (two earlier ambiguous/truncated attempts correctly discarded rather than trusted); found and fixed 5 real guard-test gaps (table-count bump, pending-symbol baselines, a shadow-reader allowlist, an XSS-guard variable-name collision). The 6th and 7th flakes traced to real causes, not code bugs: a pre-existing test-order flake, and a nightly-row race caused by a standing daemon (`status_board.py`, since deleted, then re-confirmed as a second cause, `quota_sentinel.py`, which is real wanted infrastructure and stays).
- Pushed (`6d541d83`, `ac3a966f`, `3e3db6ed` and others), restarted live each time (market closed each time, one open `long_term` multi-day hold carried correctly across every restart), clean boot logs, real browser check (`verify_ui.py`) confirming every new panel renders with live content.
- Research: raw-feature-capture's own design pass — traced exactly which indicator values each proposer computes vs. what reaches storage, confirmed `volume`/`open_interest` were fetched but dropped, confirmed `strategy_space`'s separate-record gap is structural (not a capture bug), confirmed IV-rank/VIX are genuinely unavailable rather than just unstored. This research is what item #1 was built from.
- Cloudflare Quick Tunnel to the dashboard, replacing the rate-limited ngrok one — `https://halloween-brakes-smallest-develops.trycloudflare.com` (ephemeral; changes if the tunnel process restarts).
- Full-system audit — 5 reviewer passes + a professional-practice comparison + prioritized suggestions, written to `docs/AUDIT-2026-11-07-full-system-review.md`, now committed alongside the Group A fix commit (`2b3e8ea0`).
- Confirmed: the UI's 30-day display window (everything older stays in the DB) was already true before this week; shadow/paper decisions now have their raw parameters stored in the DB, live from the 7 Nov evening restart forward.

---

## Design background (reference only — why things were built the way they were)

### Why the per-strategy learning loop looks the way it does (asked 7 Nov)

The ask: a loop that "understands the strategy by watching its own result,"
across every shadow strategy, with a path to Paper Trading too, and a role
for the Jev model — "even if it make mistake, it should be able to fix
that." Confirmed buildable. Honest limit, stated up front and still true: it
can learn in a disciplined, bounded way from real evidence; it cannot
promise more profit or zero losing trades — that depends on whether a
strategy has real edge to learn from, which no amount of engineering can
manufacture.

**What already existed before this:** the only live, automatic learning loop
is `tbot.learning.calibration.calibrate` — all global, none per-strategy
(reweights news-source trust, tightens event-class priors below a 40% hit
rate, adjusts confidence-band floors, recalibrates the fill-price model).
Zero references to it anywhere in Strategy Lab, confirmed by grep.

**The real numbers that showed "just let it run" isn't enough on its own:**

| Strategy / book | Independent trades | Win rate |
|---|---|---|
| `opening_drive` | 33 | 24.2% (net **-$497**) |
| `C_middle` | 18 | 17% |
| `D_momentum` | 17 | 18% |
| `D_momentum_inv` | 18 | 61% |
| `E_meanrev` | 54 | 43% |
| `E_meanrev_inv` | 56 | 39% |

Only 3 clear the 30-trade floor; the two with a real sample are currently
net losers or coin-flips.

**The floor is split, not one flat 30:** at 10 trades, luck alone can make a
true coin-flip strategy look 80% right or wrong (±31 points of noise); at 20
it's ±22; at 30 it's ±18. Landed on: **20 trades** to *propose* a nudge
(shadow-tested only, never live), **30 trades** to actually *promote* one
for `long_term`/paper trading, no floor at all for just *looking* (the trend
counts are observing, not deciding). **Shadow auto-promotion is a dated
exception to the 30-trade promote floor (8 Nov, operator's explicit
instruction)** — see Phase 3 in the status file.

**Scope — both entry and exit timing, never a new rule:** entry-side knobs
(`opening_drive_move_threshold`, `macd_rsi_rsi_low`/`_high`,
`macd_rsi_adx_flat`, `strategy_space_bound_z`); exit-side knobs
(`long_term_stop_fraction`/`_take_profit_fraction`/`_target_dte`, Lab books'
`max_hold_hours`/`target_fraction`). Never in scope: inventing a brand-new
rule, or anything in cost-gate/fill-model/fee-schedule/R6/sample-floor/
kill-switch.

**The mechanism — one module, not six:** `tbot.learning.parameter_tuner`,
nightly, per strategy: read independent point-in-time-gated outcomes since
the last parameter change → gate at 20 → propose a bounded nudge to exactly
one pre-approved knob, same partial-move formula the news-calibration loop
already uses, clamped to `config.py`'s existing bounds → isolate, never
apply (written to a new table; where a Lab equivalent exists, the same
nudge also becomes its own new, independently-graded Lab book) → promote
only manually, via `config_sync`, once the proposal clears the full
30-trade bar (or auto-promotes at 20, for shadow only).

**Three follow-up questions, answered:**
- *Does `long_term`/Paper Trading get this too?* Not yet — it computes one
  candidate per cycle under its live config, with no parallel "27
  differently configured copies" mechanism to run an isolated trial in.
  Building a `LongTermLab` is real, separate infrastructure (Phase 2 of the
  AI-reviewed self-testing plan, done 8 Nov as part of the 6-group push —
  see the status file).
- *Where does Jev fit?* Superseded by the AI council design — 3-4 rotating
  free OpenRouter models, not just Jev, each giving an independent
  yes/no/why, never the source of the number (shipped 8 Nov as Group 5).
- *Can it fix its own mistakes (demotion, not just promotion)?* Already
  running for Strategy Lab's 27 books (`Verdict.ELIMINATE`, 2 flagged at the
  time). Missing: the same honesty for the five live shadow strategies, and
  a manually-applied demotion recommendation for `long_term` — never
  auto-applied, same as every paper-trading promotion.

Documented in `CLAUDE.md` section 5 (TRADE-LEARNING-LOOP, 7 Nov 2026) with
the operator's verbatim words, same pattern as every other standing
override there.

### Raw-feature capture — what the research found, file:line (asked 7 Nov afternoon, built 7 Nov evening)

The ask, verbatim: "can you store all these values... at what time, at what
price, and all these parameters... so that in the future we can make it to
learn." This is the direct fix for the gap Phase 1 found: `propose_nudge`
cannot compute a real target for any entry-side knob because `PredictionRow`
only stored a derived `confidence` scalar, never the raw value that drove
it.

- **`opening_drive`** — computes `DriveReading.move/.session_open/.last`,
  `ChartVerdict.macd_hist/.ema/.rsi/.close/.bars`, and
  `TrendStrengthReading.adx`. All of it was discarded at the write site
  before this build.
- **`macd_rsi`** — computes ten values (`rsi`, `rsi_prev`, `macd`, `signal`,
  `hist`, `hist_prev`, `hist_prev2`, `adx`, `move_pct`, `move_mult`); four
  never even reached `meta`. Same discard as above.
- **`long_term`** — has no indicator of its own; reads `opening_drive`'s
  `.direction` field only. Same raw features as `opening_drive`.
- **`strategy_space`** — structural finding, not a capture gap: it never
  writes to `shadow_prediction` at all; tracked separately.
- **`signal_desk`** — five sub-signals return a `ConfidenceReading` with no
  typed raw numeric field; traced the shape, not yet the exact per-generator
  source number (tracked as a follow-up in the status file).
- Already fetched, just dropped at the write site: `OptionQuote.volume` and
  `.open_interest` — now captured.
- Confirmed not a gap: bid-ask spread, minutes-since-open (both derivable).
- Confirmed genuinely unavailable: IV rank/percentile (no rolling history
  computed anywhere), VIX (zero references anywhere in this codebase).
- Schema precedent: `shadow_prediction_context` — a sibling table on the
  same `(cycle_at, occ_symbol)` key, written optionally, same pattern this
  build followed for `shadow_decision_features`.

### Credential simplification for the LLM sidecar (8 Nov 2026 evening)

Two rounds of operator simplification, each applied immediately rather than
argued against. Round 1: "There should be no fallback. All the key values
should be from .env... just remove that particular thing and just read it
from here" — removed the dedicated `llm.env` file mechanism entirely;
`load_key()` now reads only the process environment, populated by the
repo's own `load_dotenv()` (`scripts/llm_shadow.py`, not `shadow.py`
itself — kept outside the AST-scanned module list on purpose). Round 2,
after hearing the one real tradeoff (a runaway council/Jev pass could in
principle affect the main bot's own key if they ever shared a rate limit):
"just use whatever keys I have sent you... that's it" — `load_key()` now
falls back to the bot's own `OPENROUTER_API_KEY` whenever no distinct
shadow key is usable (absent, or identical to the bot's own), while
`gate.resolve_shadow_key`'s own stricter contract (refuses an identical
key) stays completely untouched — the one safety check that survived
both rounds. Four tests rewritten to match (`test_jev_shadow.py`), the
nightly-gate restart test updated to the new `environ=` signature.

### RF-3 — eight more measured-target methods (8 Nov 2026 night)

Four of the remaining eight tunable keys got a real, data-backed
`propose_nudge` method, mirroring `opening_drive_move_threshold`'s own
pattern exactly (median of one raw feature among independent WINS only,
never a fitted separator): `macd_rsi_rsi_low`/`_high` (split call/put sides
by the bounds' own disjoint ranges, no stored `side` column needed),
`macd_rsi_adx_flat`, and `long_term_target_dte` (reads `PredictionRow.dte`
directly — no raw-feature lookup needed, since DTE was always a plain
column). The other four stay `Insufficient`, each for a checked, specific
reason rather than a guess: `strategy_space_bound_z`/`_min_fold_fraction`
are blocked twice over — a structural-zero sample (strategy_space has
never written a row into the shared shadow record) and, independently, the
two keys ARE the pre-registered Bonferroni correction itself, so nudging
either toward what would have passed more past hypotheses is p-hacking,
not a measured target. `long_term_stop_fraction`/`take_profit_fraction`
are blocked by causal circularity: a LOSS's realized `pnl_pct` is already
shaped by the current stop (that's what cut it there), and no
maximum-favorable/adverse-excursion data exists anywhere reachable to
break that circularity. 39 tests (17 new), full relevant regression 176
passed. One collision found during integration, not by the build itself:
the docstring's own prose contained the literal substring
`shadow_prediction`, tripping `test_learn_rich_shadow.py`'s structural
guard against a new, undeclared reader of the shared shadow record — fixed
by rewording to "the shared shadow record" in three places, meaning
unchanged, never by touching the guard test.

### UI-8 — near-the-money options-chain table on the Data tab (8 Nov 2026 night)

A third panel on the existing Data tab: strike in the middle, calls on the
left (OI, volume, IV, delta), puts on the right, for the nearest tradeable
expiry, filtered to the same 8% near-the-money band `gex["by_strike"]`
already uses. Reuses the SAME `/api/market` read already serving the GEX
and flow panels — no second fetch, ever, on this tab. Unknown fields
(`open_interest`/`volume`/`iv`) publish `None`, never `0`, mirroring the
exact idiom `flow["top"]` already used. An open-interest bar reuses the
page's existing `.bar`/`<i style="width:...">` CSS pattern, scaled from the
rows already in hand — a static visual, no new control, no new fetch. A
dedicated IV-skew chart was deliberately skipped: the table already
carries IV per strike per side directly, and a new chart subsystem was
judged materially more risk than value on a night several other groups
were touching shared files. 5 mutation tests, one of which (the frontend
null-guard) needed a second, more realistic mutation after the first
attempt didn't catch anything — reported honestly rather than claimed as
a clean pass on the first try.

---

## Backlog push #2 (8-9 Nov): the full account

**One infra problem found and worked around:** several new agent worktrees
got silently rooted on a commit from 19 Oct (3 weeks, ~175 commits stale)
instead of the real current code — not a mistake by any agent, an
environment one. Caught it, and every relaunch since fast-forwards itself
onto the real tip before doing anything. RF-1 and RF-2's agents each burned
one extra cycle on this before landing clean.

**Batch 1 (credential-fix + RF-3 + UI-8): merged.** Committed as 4 commits
(`551ef94c`, `53bba351`, `2ff6a7af`, `0780205b`), pushed to `origin/base_tsla`.
Bot confirmed flat (0 open trades, the one held contract is `long_term`'s own
multi-week hold, not a flatten failure), restarted 23:38 ET, live-verified:
`/api/parameter_proposals` responds with real per-strategy demotion verdicts,
`/api/market`'s new `chain` field is populated (16 rows, 3 DTE). LLM sidecar
started 23:40 ET, holds its lock, reached `IDLE`/"no session today" — which
requires the credential check to have already passed, since the gate checks
the key before it checks for a session — so the fallback resolved correctly.

**Batch 2 (RF-1 + RF-2 + S4): merged.** All three reviewed individually, then
dry-run merged together in a disposable scratch worktree first — found and
resolved one real conflict (RF-2 and S4 both add an import line next to the
same `strategy_space.live` import, close enough that git's context matching
couldn't reconcile them automatically; fixed by hand, confirmed with a full
targeted regression in the scratch copy before touching the real tree).

| # | Task | What happened |
|---|---|---|
| RF-1 | Trace raw features into `shadow_decision_features` | `macd_rsi` was already fully wired (verified before building, no wasted work); built `strategy_space`'s own gap (`ss_strength`/`ss_bound`/`ss_mean`/`ss_sd`/`ss_n`/`ss_score`) |
| RF-2 | `strategy_space` never wrote into the shared shadow record | `record_resolved_shadow_prediction`, `resolved=1` baked into the SQL literal so it's never observable mid-grade; 10 tests against a real `ShadowBook`. `/api/strategy_boxes` already reads this signal tag — a previously-empty dashboard section went live on this merge. Confirmed live on HEAD 9 Nov: `record_resolved_shadow_prediction` is wired into `app.py`'s nightly grading path. |
| S4 | Standing shadow arm for volatility-selling | The VRP study CLAUDE.md cites was searched for and genuinely isn't in this repo; built a labeled reconstruction, not a fake replica. AST-proven isolated both directions. Confirmed live on HEAD: `src/tbot/research/vrp_shadow.py` exists. |
| Jev-ADV | Jev gives an advisory opinion on a trade candidate, logged, never gating | Read-only door into `shadow_prediction` (point-in-time gated on `cycle_at`), two closed questions reusing existing vocabulary, redaction verified by field inspection not docstring trust, runs only in the sidecar's own process so it is structurally incapable of touching the main engine. Confirmed live on HEAD: `src/tbot/llm/jev_trade_view.py` exists. |
| Council-Q | Extend the daily council from 1 debate question to 5 | Built on the 3rd attempt after two worktree-infra failures. Confirmed live on HEAD 9 Nov. |

**Suite #4 found 2 real regressions** (plus the known trend-strength flake):
`tests/test_jev_trade_advisory_wiring.py`'s own restart test imported
`ENV_FILENAME` from `tbot.llm.shadow` — removed by the credential-fix commit
earlier that night, before Jev-ADV's agent even started; it mirrored an old
test pattern without checking the current signature. Fixed: updated to the
real 2-tuple `load_key(environ=...)` signature. Separately, S4's own
`leg_to_dict`/`load_structures` tripped the dead-code guard — both genuinely
unwired yet, honestly documented in their own docstrings as "a future reader,
not built yet". Fixed: added to `scripts/dead_symbols_baseline.txt` with a
"pending S4" tag, not forced into a fake caller.

**Correction, 9 Nov:** an earlier version of the main status file had RF-2
listed as "investigated, not built" in its Backlog table — stale; the table
above and a direct HEAD check both confirm it shipped the same night as RF-1.

## Backlog push #3 — 8 items confirmed by the operator, 9 Nov ~00:50 ET: the full account

Full detail and the operator's own words for each: `docs/TEJAS-REVIEW.md`.
One blocking question (how low the shadow-auto-promotion floor should go) was
asked and answered before any code was written: **5 trades**, his own
confirmed choice, not a guess.

| # | Item | What happened |
|---|---|---|
| 1 | Tweak values tonight from prior trades | Answered, not buildable — checked the real numbers, every strategy's own real function returns nothing to promote tonight (zero usable wins, not a floor problem) |
| 2 | Phase 3, shadow auto-promotion, end-of-day, 5-trade floor | Pushed to `origin/base_tsla`, restarted, live-verified — `long_term` structurally excluded 3 independent ways (AST import-closure + a runtime assertion proven to fire + the literal-string allowlist), writes through the exact human `config_sync --set` path, logged loudly (log.warning + permanent dashboard row), one-row rollback, dated CLAUDE.md entry in place. `/api/shadow_auto_promotions` responded `{"available":true,"promotions":[]}` on the restarted process — correctly empty, nothing had cleared 5 trades yet |
| 3 | Daily, end-of-day, per-strategy council review (why it traded or didn't, vs GEX/funnel data), token tracking | Merged — found and fixed one real bug during verification: the new `/api/daily_review` poll had no fixture entry in `tests/ui7_routes.py`, so it 404'd on every real-browser page load and failed the entire UI-7/UI-3/UI-4 browser suite (not a product bug, a test-fixture gap) |
| 4 | Store day-to-day data (trades/params already in UI — confirming what's real; GEX etc every ~30s going forward) | Merged — `MarketDetailLog` records GEX-by-strike/flow-top/near-the-money-chain once per cycle from the snapshot `/api/market` already has, no second fetch, no reader yet (honest write-only state, same precedent as RAW-FEATURE-CAPTURE) |
| 5 | Paper = pop-up + reasoning, shadow = automatic, keep reviewing below the floor, just don't auto-act below it | Confirmed, already the design — no new build |
| 6 | Per-trade advisory panel size | 4 free models, majority-vote aggregation |
| 7 | Two more debate angles: why so few/no trades, how to enhance | Folded into item 3's daily review, not a separate build |
| 8 | Research write-up of tonight's whole conversation | `docs/audit/research/session-2026-11-09-overnight-findings.md` (local-only, gitignored) plus this status file and `docs/TEJAS-REVIEW.md` |

**Also built, not in the original 8**: the council's 3 real paid models
(deepseek-v4.1-flash-1017, glm-5.3-flash, minimax-m3.1-flash), replacing the
free catalogue as primary after that night's 0/8 free-model finding.
Reviewed in full — respects the existing locked test that `gate.settle()`
must stay a no-op for council tickets (books real cost on its own separate
ledger instead), real spend ceiling computed from real pricing ($0.02/day,
$0.50/month, ~4x headroom over worst case), JSON mode enabled on evidence
from that night's own validation runs.

Also done, not part of the 8 but directly asked for: **real (non-mocked)
validation** of the Jev per-trade advisory feature — a synthetic candidate, a
real network call, a real pinned-model answer (`verdict: unclear 0.24`,
`conviction: medium 0.79`), written to a real board, on temp files that
touched nothing live.

## Push, restart, and live verification, 06:40 ET (9 Nov): the full account

Three independently-built pieces merged onto one local branch (`batch3-work`,
based on the pushed tip `5a8d8f6e`), each verified with its own targeted
tests + ruff before merging the next, conflicts resolved by hand (all purely
additive — two features adding their own line to the same list, nothing
contradictory):

1. Council-Q + council paid panel + Jev-advisory panel + daily review
   (commit `b5fb6c03`).
2. Shadow auto-promotion, Phase 3 (commit `7b97cee0`) — merge conflicts in
   `app.py` (two independent nightly-task hooks), a schema table-count
   assertion (46→47→**48**, both S4's and this one's new table), and a
   fetch-count assertion (both sides had independently computed **51** by
   adding one endpoint each on top of a shared 49-fetch baseline that already
   counted `/api/llm_council`; with all three new endpoints present together
   the real count is **52** — fixed).
3. Durable market-detail recorder (commit `a262e197`) — clean merge, no
   conflicts. One real bug caught before merging: a `git commit` in that
   worktree ran without `git add -A` first, capturing a stale staged version
   and missing a real on-disk test fix (the test asserted on
   `volume_known=False`, but `compute_flow` *drops* an unknown-volume row
   entirely rather than nulling it, so the test could never pass as written —
   the agent had already found and fixed this on disk; amended the commit to
   capture it).

Two full suite runs on the fully-combined branch both came back clean except
for the one already-known, already-accepted pre-existing flake
(`tests/test_trend_strength_reading.py::test_the_trend_log_line_never_raises_when_the_reading_is_malformed`
— a `caplog` timing flake unrelated to this work, confirmed by reading
`_log_trend_reading` directly, not a regression). One more bug was found and
fixed between the two runs: the new "Daily review rows" panel had no entry in
`scripts/verify_ui.py`'s panel-coverage list, so the reverse-direction guard
test failed (commit `980282ff`).

**Pushed** `batch3-work` → `origin/base_tsla` as a clean fast-forward
(`5a8d8f6e..980282ff`, 7 commits, no reconciliation needed — the remote tip
hadn't moved). **Restarted** the live bot via `launchctl kickstart` at 06:36
ET (market still closed, pre-open; the one open position,
`TSLA261127C00380000`, was `long_term`'s known multi-week hold, same as every
prior restart that night — not a flatten blocker). Boot log was clean: no
errors, all dials logged with their source, settings-table overrides named.
**Live-verified** on the restarted process (PID 63660):
- `/api/health` — 28 sources reporting.
- `/api/positions` — 1 open, reconciled correctly against the venue.
- `/api/shadow_auto_promotions` — `{"available":true,"promotions":[]}`.
- `/api/daily_review` / `/api/llm_council` — both honestly `"not_produced"`.
- `/api/parameter_proposals` — real per-strategy sample counts (`opening_drive`
  24, `macd_rsi` 1, `long_term` 4, `strategy_space` 0 — all below the
  30-trade floor).
- Dashboard HTML (`GET /`) — 200, new panel ids present.
- `market_detail_log`'s JSONL file hadn't appeared yet — checked its own
  `record()` contract directly: it declines to write when `snap is None`,
  and pre-open with `webull_chain` cold that is the documented no-op, not a
  bug.

**Found during cleanup, not part of the build, needed the operator's
decision, nothing deleted:** a triage of all 146 `docs/audit/research/*.md`
files found 21 (~564 KB) safe to delete (mostly 13-Oct blind-audit/postmortem
notes whose conclusions already live in CLAUDE.md), 125 to keep, 5 unclear.
Full list: `docs/audit/research/cleanup-triage-2026-11-08.md`. Still
unresolved as of mid-morning 9 Nov — tracked on the main status file.

## Market-open incident, 9 Nov: `webull_chain` coverage flapping

Starting 09:30:51 ET (the open), `webull_chain`'s hot-coverage dispatch
oscillated between 24% and 89% against its 90% floor for roughly 20+ minutes,
tripping "critical source down" at 09:32:54 and again at 09:42:56. No new
positions could open while impaired; the one held position was correctly
protected from being marked/sold off stale quotes (900+ seconds old) during
the gap. Diagnosed as very likely caused by `SNAPSHOT_REQUESTS_PER_60S` /
`LISTING_REQUESTS_PER_60S` both sitting at 60 (the margin-free value from the
operator's 27/28 Oct instruction, CLAUDE.md §2) colliding with opening-bell
peak chain demand — CLAUDE.md's own entry for that change predicted exactly
this risk. The pre-written rollback (set both back to 48 in
`src/tbot/data/webull_chain.py`, restart) was not applied — the operator was
asked twice and had not answered as of ~10:30 ET. Separately, a real trade
closed clean during the same window: `long_term`'s `TSLA261127C00380000`
(bought $9.20, Nov 6) sold at 09:35:01 ET at $11.45 for +$224.86 net, hitting
its own 15% take-profit target exactly as designed, and a new `long_term`
position (`TSLA261127C00395000` @ $9.00) opened once coverage recovered
enough. Zero real exceptions/tracebacks in the log all morning — every
"cycle error" line was an intentional, informative refusal.

## Greeks storage — researched 9 Nov, in response to the operator's question

`shadow_prediction` (the hot-path signal table) has its own `delta`/`gamma`/
`theta`/`vega`/`iv` columns, populated at decision time from the candidate's
own `OptionQuote`. Separately, every trade's own `why_bought`/postmortem meta
carries a `greeks` dict built the same way (`{"delta": quote.delta, "theta":
quote.theta, ...}`), confirmed built in `app.py` (3 call sites),
`signal_desk.py`, and `strategy_space/live.py`.

**Gap found:** `long_term` is the one proposer that does NOT build this dict.
Its own code (`src/tbot/compute/long_term.py:293`) reads `q.delta` only as a
filter (the entry delta-band check), never packages it — or gamma/theta/vega
— into the dict that flows into the trade record. `long_term` also never
writes to `shadow_prediction` at all (confirmed by grep — zero hits), unlike
`opening_drive`/`macd_rsi`/`strategy_space`/`signal_desk`. This is why the
live trade shown to the operator this morning (`TSLA261127C00380000`) had an
empty `"greeks": {}` in its own record. Not fixed yet — a real gap, not
investigated further than this diagnosis.

**Update, same day, post-close:** fixed. See "Post-close merge pass" below —
the real cause of the `shadow_prediction` silence was different from the
"crowded out" theory above, and `webull_chain`'s flapping turned out to
persist all afternoon, not just at the open; both corrected below.

## Post-close merge pass, 9 Nov, 16:05-16:45 ET

**Merged, one at a time, each with its own review (not just trusting the
builder's report) — full suite run between merges:**

- **`bing_news` dedup fix** (commit `c1837455`, cherry-picked from
  `worktree-agent-afe52d65d4c60f727`'s `3b9ae45e`). Reviewed the actual diff:
  a new `_link_is_redirector_wrapped` guard decides whether `<guid>` or the
  stable unwrapped link wins, rather than blindly preferring one — confirmed
  by its own test that a genuine `<guid>` on a non-redirector feed still wins.
- **Daily council review opens into a real discussion** (merge commit,
  branch `daily-review-expand-2026-11-09`, commits `a8569a40` + `fdd3c992`).
  Reviewed the actual diff before merging, found and fixed one real issue:
  `ClosedTradeNote`'s own docstring claimed `tbot.llm.client.redact()`
  scrubs OCC-shaped strings from a prompt — empirically false (tested
  directly: `redact("...TSLA261127C00395000...")` leaves it untouched). The
  ACTUAL safety mechanism is that `daily_review_discussion.py` decomposes an
  OCC symbol into expiry/right/strike before any prompt text is built, with
  `leaks_account_state()` (which DOES catch an OCC symbol's shape) as a live
  backstop right before send, refuse-never-scrub — already correctly
  implemented and already tested
  (`test_redact_itself_does_not_catch_an_occ_symbol_this_is_why_decomposition_matters`).
  Corrected the misleading docstring comment to name the real mechanism;
  no functional change, no new risk — the code was already safe, the
  comment just explained it wrong.
- **`opening_drive`/`long_term` shadow-recording fix** (commit `77fe2689`,
  branch `worktree-agent-a7c1dfdd81b3c5d10`) — ready to merge once the
  post-bing_news/B1 full suite passes (held for "one at a time").

**Pruned:** the 6 confirmed-superseded worktrees
(`agent-a1544c204f6163f54`, `agent-a1aa5b17a1a4f3b08`,
`agent-aaeccd85193563fb6`, `agent-a8453511d57d36c47`,
`agent-addff4f211aa29887`, `agent-a9634d06b9cfbeced`). Verified three ways
before removing, not just a diff skim: each branch tip is a strict git
ancestor of `base_tsla` HEAD; every uncommitted draft file sitting in each
worktree already exists, committed, under the same path in HEAD (14 of 15
test files matched exactly by name); the one exception
(`test_parameter_candidates_long_term_cannot_reach_the_live_desk.py`,
worktree-only) is subsumed by the already-committed, consolidated
`test_parameter_candidates_cannot_reach_the_live_desk.py`, which already
covers `tbot.compute.long_term` in its own `LIVE_ORDER_PATH` check. All 6
were locked; unlocked and force-removed (safe — the uncommitted content was
confirmed stale, not unique).

### `webull_chain` — the real picture, not just "at the open"

Earlier diagnosis (above) only looked at the first ~20 minutes after the
09:30 open. Checked the full day's log post-close: the 90%-floor warning
fired **3,189 times today**, continuously from the open through at least
15:38 ET — not a brief opening-bell spike, moderate-to-severe degradation
(42-86% coverage) for most of the trading session. No commit ever reverted
`SNAPSHOT_REQUESTS_PER_60S`/`LISTING_REQUESTS_PER_60S` from 60 back to 48,
and the operator never answered either time he was asked. Decision on
whether to revert is still his — see the main status file.

### LLM sidecar was running stale code all day — found, fixed, retested live

While reviewing the daily-review build, traced why `/api/daily_review` and
`/api/llm_council` both still said "nothing has produced one on this host
yet" hours after close, and why `llm.sqlite3`'s `llm_call` table and
`llm_council_quota.sqlite3`'s `quota` table had **zero** council/review rows
ever, on any day — despite Jev's own, separate advisory call succeeding fine
today (confirmed: catalog refresh, credential, and 12 free models all
healthy in isolation). Root cause: `scripts/llm_shadow.py --serve` (the LLM
sidecar, a separate process from the main bot, not launchd-managed) had been
running continuously since **Nov 8 23:40** — before today's and tonight's
entire LLM-layer build history. Python doesn't hot-reload; it was running
yesterday's code the whole time.

**Fixed:** stopped the stale process (PID 48050, graceful SIGTERM — its own
handler closes the lock cleanly) and started a fresh one (PID 7757) from
current code, with the operator's explicit go-ahead first (the harness
blocked the kill as a sensitive action without it).

**Confirmed live, immediately after restart:** the daily review and the new
open discussion both fired for the real first time ever on this host, with
real data (2 real `long_term` trades, 175 `long_term` shadow-fires today,
correctly zero for the other three strategies) and real API spend (28 calls,
2,202 input / 3,700 output tokens, confirmed in `llm_daily_review_board.json`
and `llm_daily_discussion_board.json`, both written 16:24:37 ET). The
mechanism is wired correctly end to end.

**But:** every single question came back `INSUFFICIENT_PANEL` — 0 of 4 free
models answered usably, across all 32 attempts tonight. Matches a reliability
problem CLAUDE.md's own COUNCIL-9NOV entry already documented once before
("0 usable answers out of 8 free-model attempts"). Not a bug in tonight's
build — the free-tier catalogue itself just isn't answering tonight.

Separately, the parameter-tuning council had ALSO already used its one
daily attempt — before the restart, under the stale code — and produced no
board at all. With the operator's go-ahead, cleared its gate
(`rm ~/.trading-bot/council_nightly.json` — confirmed safe: a missing file
reads as "never ran," the documented reset path, not a workaround) and let
it retry on fresh code. The retry ran (state file reappeared) but still
wrote no board — checked why: `/api/parameter_proposals` shows every single
proposal tonight as `insufficient` (too few independent trades, or "no
measured-target method" for `opening_drive`), so there was nothing pending
for the council to grade — correct behaviour, not a second bug.

### New follow-up requested live, build dispatched (B4)

Reviewing the live run with the operator surfaced three more concrete asks,
all queued as background build B4 (see main status file for current state):
raw Greeks per trade (gamma specifically was found live to be tracked in
`shadow_prediction` — 1,795 of 1,802 rows have real values — but never
reaches `postmortem.py`'s own `Leg`/`explain()`, which tracks only
delta/theta/vega/iv, so it never reaches the discussion prompt either); the
review's trigger moved from "immediately after close" to close+15 minutes;
and a paid-model (deepseek/glm/minimax) fallback for the daily review when
the free panel answers nothing, on its own dedicated spend ledger mirroring
`council_paid_spend.py`'s existing isolation pattern — confirmed accepted by
the operator, cost described as "a few cents a day at most."

### Two research passes, done 9 Nov, feeding the LLM-council data work above

- **Data storage completeness** — full write-up:
  `docs/audit/research/data-storage-completeness-2026-11-09.md`. Biggest
  live-confirmed finding was the `bing_news` dedup bug above; also found
  `flow_interval`/by-strike GEX have zero historical rows before last
  night's `MarketDetailLog`, `signal_desk`/`long_term` have zero raw-feature
  capture, no stored per-strategy rollup exists anywhere, and no FK chain
  links decision → prediction → fill → postmortem (matched by convention
  across 4 tables instead). Confirmed already done well: entry/exit Greeks
  + IV in the postmortem are real and honestly refused when unreadable.
- **LLM council/daily-review feedback loop** — full write-up:
  `docs/audit/research/llm-council-feedback-loop-2026-11-09.md`. Results
  ARE stored (3 of 4 boards retain real history) but nothing reads a
  board's own past verdict back in — confirmed the model boundary stays
  intact end to end (a council "objects" verdict has zero effect on
  `shadow_auto_promotion` today). Surfaced that Jev's own board keeps only
  1 day / 48 entries by design — operator decision needed, carried to the
  main status file.
- **OCC-redaction check against the existing (pre-tonight) code** —
  confirmed clean by construction, not by luck: `jev_trade_view.py` never
  puts `occ_symbol`/strike/spot in model-facing text, and
  `daily_review*.py`/`param_council_inputs.py` had zero `occ_symbol`
  references at all before tonight's build touched them (see the daily-
  review merge review above for what tonight's build itself got right and
  wrong on this exact question).

### B4 merged: real Greeks, the 15-minute delay, the paid fallback

Three follow-ups confirmed live after watching tonight's first real daily-review
run (0 of 32 free-model attempts answered). Built in isolated worktree
`agent-a0f305bf90454e9c5`, commit `0e479cd7`, merged into `base_tsla`.

**Gamma/raw Greeks reach the discussion prompt, entry-time only.** The recorded
option book (`tbot.storage.option_book`) had always written gamma per cycle;
nothing ever read it into the trade record. `trade_postmortem` gains
`delta_in`/`gamma_in`/`theta_in`/`vega_in` (schema v11→v12, additive,
defaultless — existing rows read NULL, never backfilled, never guessed).
Deliberately entry-only: the one caller (the discussion's "what made this
fire" question) never asks for an exit-time Greek. `_trade_line()` now appends
e.g. `"entry greeks: delta=0.35 theta=-0.42 gamma=0.02 vega=0.21 iv=0.47"`,
omitting any reading that's `None` rather than showing a fabricated zero.

**The review now waits 15 minutes past the close**
(`DAILY_REVIEW_DELAY_AFTER_CLOSE`, a named constant), not the instant the bell
rings — so the day's own fills and reconciliation have settled before the
review reads them. Tested directly: a pass at close+10min does not fire, one
at close+15min does.

**Paid-model fallback, own dedicated ledger.** When the free panel answers
zero usable replies for a question, it's retried once against the same 3 paid
models the parameter council already uses, through the same metered path,
booking cost on a THIRD dedicated spend file (`daily_review_paid_spend.py`,
`llm_daily_review_paid.sqlite3`) — never `llm.sqlite3`, never the council's
own paid ledger, matching the exact isolation reasoning `council_paid_spend.py`
already documents for keeping three features' spend apart. Ceiling arithmetic,
shown rather than asserted: worst case ~2000 prompt + 700 completion tokens
per question across the 3 paid models ≈ $0.0012/question; 4 strategies × up to
3 questions ≈ $0.0145/day structural worst case; shipped at `DAY_CEILING_USD
= $0.06` (~4x margin, under Jev's own $0.10) and `MONTH_CEILING_USD = $1.50`
(same 25:1 day:month ratio as the council's own ledger). Never retried when
the free panel already answered.

**Reviewed before merge, not just trusted.** Confirmed the worktree was only
2 commits behind current `base_tsla` (not stale); read the real diff for
schema/db/postmortem/shadow.py; re-ran its 90 new/touched tests directly
against its own worktree source (confirmed via `tbot.__file__` under
pytest's own `pythonpath` convention — the exact colon-in-repo-path trap this
project has hit before; a bare `python -c "import tbot"` outside pytest
printed the main checkout's path, but the actual test run did not); ruff
clean. Its own full-suite run (run once, to completion, ~70 minutes) found 3
failures: the already-known accepted `test_trend_strength_reading` flake; the
postmortem `ADVISORY_READERS` guard — already fixed on `base_tsla` by commit
`7c23dcf3`, which this worktree predated, so not a new problem; and one real
regression it caused itself (a migration test hard-coded `schema_version = 11`
as a literal), which it found and fixed by reading the version dynamically,
matching the file's own existing pattern.

### B3 merged: manual close, the operator's own "sell button" request, built the safe way

Built in isolated worktree `agent-a937c796d2ce732ee`, final commit `44ced8f5`,
merged into `base_tsla`. The real "sell button" request directly conflicted
with CLAUDE.md §7 (the dashboard is read-only, enforced by
`tests/test_no_control_exists_anywhere_on_the_page.py`) — flagged before
building; the operator chose a CLI script instead of a dashboard control.

**One real build-process failure worth recording**: this worktree's FIRST
attempt was built against a commit that genuinely predated `long_term`
entirely (weeks stale — no `is_long_term`/`long_term_exits` anywhere in its
checked-out `engine.py`, confirmed by direct grep). Its own short-circuit
placement would have missed intercepting a manual-close request against a
`long_term` lot. Sent back explicitly with the real current code quoted
(line numbers, the actual `is_long_term` branch structure) rather than a
repeat of the original, possibly-stale brief. It merged `base_tsla` into its
own branch, moved the short-circuit to the correct point (before both the
`is_long_term` and `should_exit` arms), and added a second test
(`test_a_manual_close_request_short_circuits_a_long_term_lot_too`) proving it.

**The mechanism, confirmed by reading the merged code directly, not the
report**: `Engine._run_exits`'s per-position loop checks
`pos.occ_symbol in self.manual_close_requested` BEFORE branching into
`long_term_exits.decide`/`should_exit` — if true, it builds
`ExitDecision(ExitReason.OPERATOR_MANUAL, ..., urgency="immediate")` directly
and falls into the exact same downstream `OrderIntent`/`exit_limit`/
`broker.submit` code every other exit reason already uses. Never a second,
parallel order-submission path.

**New table `manual_close_request`** (occ_symbol, requested_at, reason,
status, applied_at, applied_price, fill_id, source): natural-key uniqueness
enforced BOTH at the app level (`AlreadyPending`) and by a DB partial unique
index (`WHERE status='pending'`) — mutation-tested: disabling the app check,
the DB index still caught it. CLI: `python -m tbot.ops.manual_close SYMBOL
[--reason TEXT] [--dry-run]` / `--list`, modeled on `tbot.capital`'s own
shape (validate → one transaction → read back → print). Paper-only, pinned
off on any prod profile via `MANUAL_CLOSE_PINNED`, the same `enforce_profile`
shape `MACD_RSI_WATCH_PINNED` already uses.

**Separately, bookkeeping for every closed position, not just manual ones**:
a new `post_exit_price_trace` table keeps recording bid/ask/mark for 2 hours
(or until session close, whichever is sooner) after any exit, read-only, so a
closed trade's dashboard entry can show whether the sale was well-timed.
Surfaced on the existing `/api/trades` and `/api/positions` fetches — no new
network call, no new button, no new listener added to the page.

**Reviewed before merge, not just trusted.** Re-confirmed the worktree had
genuinely caught up to current `base_tsla` (11 commits behind at the time,
normal drift from build duration, not stale); read the merged `engine.py`'s
actual dispatch block line by line to confirm the manual-close check really
does sit before both the `is_long_term` and `should_exit` branches; re-ran
all 7 of its own new test files plus every pre-existing test file it touched
(16 files total) directly against the merged `base_tsla`, not just inside
its worktree; ruff clean. Its own full-suite run independently found and
fixed 10 real regressions it caused — every test whose job is to exhaustively
enumerate something (every `ExitReason`, every served API field, every
declared table, a mirror reconnect's time budget) that now had to count one
more thing this feature added — and correctly triaged 4 more failures as not
its own (one pre-existing on `base_tsla` already, three a local test-venv
setup gap, one the known accepted flake), confirming each rather than
assuming.

**Known limitation, stated plainly by the build itself**: a `mark_resolved`
function was built speculatively for a future cancel/expire flow, found to
have no caller anywhere, and deleted rather than kept as an unused
convenience — matching CLAUDE.md's own "a component built, tested and never
called is not a feature." `cancelled`/`expired` remain legal states in the
schema's own CHECK constraint but have no writer today; a future CLI
`--cancel` flag would need to add one back.

### Post-close merge pass complete, restart, and live verification, ~20:50-20:55 ET

All four of tonight's builds, plus the `bing_news` fix, are merged into
`base_tsla`: `c1837455` (bing_news) → merge (B1, daily-review discussion) →
`7c23dcf3` (the postmortem-guard regression that merge surfaced, found and
fixed) → merge (B4: Greeks/15-min delay/paid fallback) → merge (B2:
opening_drive/long_term fix) → merge (B3: manual-close). Five full-suite
runs across the night, each clean except the one pre-existing accepted
`test_trend_strength_reading` flake; a sixth run (suite_4, mid-B2-merge) was
invalid — it kept running while a concurrent `git merge` rewrote files
underneath it, producing ~15 unrelated-looking failures; confirmed by
re-running 3 of them in isolation against the stable tree (all green) and
discarded rather than acted on. Several more contention-only flakes were
individually confirmed non-reproducing in isolation throughout the night,
each checked rather than assumed.

Restarted both the live bot (`launchctl kickstart`) and the LLM sidecar
(same graceful-stop-then-start procedure as earlier tonight) on the fully
merged code. Confirmed live: both `long_term` positions reconciled correctly
post-restart (same two lots, no duplication, no errors in the log);
`/api/health`, `/api/positions`, `/api/parameter_proposals` (9 proposals),
`/api/shadow_auto_promotions` (empty — nothing cleared its floor today),
`/api/daily_review`, and `/api/llm_council` all responded correctly. Reset
today's daily-review gate once more so it re-runs with the paid fallback
(B4) now actually live, rather than the free-only attempt from earlier
tonight that answered 0 of 32.
