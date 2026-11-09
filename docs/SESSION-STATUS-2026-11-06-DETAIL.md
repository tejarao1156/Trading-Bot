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
