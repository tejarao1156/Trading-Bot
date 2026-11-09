# TSLA Trading Bot — Full System Audit

**Date:** 2026-11-07
**Branch audited:** `base_tsla`
**Scope:** read-only review of the whole codebase, five independent reviewer passes (each adversarially re-checked by a second reviewer before anything below was kept), and a comparison against how professional options desks generate edge. No code was edited to produce this report.

---

## 1. Executive summary

This bot buys TSLA options. It does not sell them, spread them, or hedge them. It trades one stock, one strategy family at a time (four "proposers" stacked on top of each other), and it closes every position the same day.

The risk controls are real and mostly work. Cost gates, position caps, and the pessimistic paper simulator do what CLAUDE.md says they should do. But we found one live safety gap: if a strategy gets demoted for poor performance while the bot is running, that demotion does not take effect until a human manually restarts the process. Nothing in the code enforces or even flags that restart.

We also found a real accounting bug. The one number most likely to be read as "did this strategy make money" — `net_dollars` — is inflated by roughly 20x for any strategy whose positions get re-scored on every cycle they stay open. The team's own research note from 6 November found this by hand and manually recomputed it once, but the bug is still live in the code and still live in the API today.

On actual performance: almost nothing here is profitable yet, and the team's own research already says so. The opening drive strategy nets -$497 (not the -$9,181 the buggy count shows). Random, no-skill entries lose -$4.58 a trade on this bot's own exit ladder. The volatility-risk-premium study the team ran found 0 of 8 structures survived. The one bright spot — the new long-term strategy's 4 real trades, net +$299 — is far too small a sample to mean anything; the bot's own 30-trade rule says so.

Compared to how professional desks trade options, this bot is missing almost every real source of edge: it never sells volatility, never uses a spread, never diversifies across names, and sizes every trade by a fixed small number rather than by risk. Some of that is a deliberate, well-researched choice (SPY/QQQ expansion and spread-selling were investigated and shelved on real evidence). Some of it is just not built yet.

Nothing here is an emergency. Everything is paper money, the pin-to-prod safety rails look intact everywhere we checked, and several "gaps" turned out to be clean on close inspection. But the bot, as it stands, has not yet shown it makes money, and several of the deeper professional techniques below have not even been tried.

---

## 2. What's actually built today

| Area | What exists |
|---|---|
| **Instrument** | TSLA options only. One symbol hardcoded (`config.py:122`). SPY/QQQ dials exist but only as multipliers of TSLA's own numbers — no live path. |
| **Strategies (proposers)** | Four, stacked: opening drive (breakout-style), MACD/RSI, long-term (2–12 week holds), strategy space (18 ported textbook signals). All long-only, all single-leg buys. |
| **Order type** | `OrderIntent`/`Leg` supports multi-leg and `Side.SELL` (`src/tbot/risk/order.py:16-33`), and risk rules for spreads exist (`rules.py:443`, `rules.py:907`). But every live order ever built uses one `Side.BUY` leg to open (`app.py:5888,6410,6503,8046`; `signal_desk.py:430`; `strategy_space/live.py:1375,1419,1755`). The only `SELL` legs close an existing long (`engine.py:4610`, `lab.py:2567`). |
| **Risk gates** | Cost/friction gate (R6), position count and dollar-exposure caps (R15), spread width and defined-risk rules written but unused, earnings blackout (R17), decay-horizon filter. All dollar-based; none are Greek-based. |
| **Execution** | Pessimistic paper simulator (crosses the spread, caps at displayed size, charges extra fees, partial fills). Measured real fills average -$19/trip at the mid. Limit orders only; no passive/working orders. |
| **Dealer positioning** | `gex.py` computes a real gamma surface and feeds a regime read into `decision.py:58,418` — but no live proposer reads it. Built, tested, never called. |
| **Volatility surface** | One richness classifier (CHEAP/FAIR/RICH/UNKNOWN), used only to filter which expiries to buy from. No per-expiry fit, no skew-aware strike selection. |
| **Sizing** | Fixed small integer per trade, scaled by a conviction "level" — not by volatility, not by Kelly, not by the strategy's own measured variance. |
| **Learning loop** | A parameter tuner that *proposes* bounded nudges to a strategy's own settings, never applies them (an explicit 7 Nov operator decision). A model-proposed-books mechanism for Strategy Lab, currently producing zero live proposals (no sidecar credential). |
| **Shadow tracking** | Every signal is tracked live, traded or not, through the real exit ladder, with sample-size (`effective_n`) and point-in-time controls. |

---

## 3. Confirmed gaps

Severity is a plain-language judgment, not a score: **live risk** (could let something unsafe keep happening), **integrity** (numbers people read are wrong or misleading), **fragility** (works today, breaks if something nearby changes), or **cosmetic/overstated** (true but not currently harmful).

### 3.1 A demotion does not stop a strategy until someone restarts the bot

**File:** `src/tbot/engine.py:7470-7482`, `src/tbot/app.py:10594`, `src/tbot/app.py:9288-9289`
**Severity: live risk.**

`Engine.promoted_strategies` reads live config every call, but that config is only ever loaded once, at boot (`app.py:9288-9289`). The `Engine` object itself is built once per process and never rebuilt (`app.py:10594`). We grepped every reference to `tier_promotion` in the codebase: there is no automatic restart-on-demotion trigger anywhere.

**What this means in practice:** if a strategy gets a demotion verdict — from the parameter tuner, or from an operator editing the settings table directly — while the bot is live, the strategy keeps placing real paper orders until a human notices and restarts. `docs/SESSION-STATUS-2026-11-06.md:90` confirms restarts here are already a manual step, not an automated reaction.

### 3.2 The decay-safety filter has exactly one checkpoint

**File:** `src/tbot/compute/signal_desk.py:140`, `src/tbot/app.py:7250-7397`, `app.py:7708-7714`, `src/tbot/risk/cost_gate.py:200-262`
**Severity: fragility, not a live bug.**

The decay ceiling genuinely is wired to `entry_decay_horizon_hours` as CLAUDE.md's DECAY-HORIZON section says. But it is enforced in exactly one place — `app.py`'s shared candidate filter — with no redundant check inside `signal_desk.py` itself or in `rules.py`. R6 (cost) is re-checked independently at the rule layer; decay is not. A future caller that bypasses that one filter (a new wiring, a reused test fixture, a refactor) would silently admit a decay-unsafe contract.

### 3.3 Opening drive is checked against an open price that is hours stale, most of the day

**File:** `src/tbot/compute/opening_drive.py:1452`, `config_cache.json`, `config.py:1297-1325`, `opening_drive.py:1-10,125-131`
**Severity: live, likely explains the losing record.**

The live window runs from minute 1 to minute 360 of the session (roughly 09:31–15:31 ET). The move threshold (0.15%) was sized off the *opening* half-hour's average bar move (35.8bp) — bigger than the average bar move at 14:00 (11.4bp). So for most of the day, this "breakout" check compares the current price to an open that happened hours ago. That is closer to "which way has TSLA drifted since 9:30, checked up to 15 times a day" than a breakout detector.

We confirmed: the module's own top docstring still describes a "twelve minute" window — it is stale, describing a design the live code no longer runs. This specific compounded effect (wide window + threshold sized for the open) is not written down anywhere else in the repo.

### 3.4 One strategy's reported net P&L was overcounted by roughly 20x

**File:** `src/tbot/storage/shadow.py:1324` (also `:1178`, `:1183-1206`, `:1309-1333`), `src/tbot/web/api.py:5867-5886`
**Severity: integrity — the exact kind of mistake CLAUDE.md warns about.**

`net_dollars` sums P&L across every graded row — including the *same still-open position*, re-scored on every cycle it stays open as the top pick. The `n`, `effective_n`, and `independent_wins` fields are correctly deduplicated to count each position once; `net_dollars` is not. `/api/shadow_pnl` serves the un-deduplicated number unchanged.

We independently confirmed this is still live in the code today. The team's own 6 November research note (`docs/audit/research/shadow-trade-frequency-scaling-2026-11-06.md:14-23`) found this exact bug by hand — the opening drive's reported net was -$9,181 against a correctly deduplicated -$497 — and manually fixed the number once for that one report. The module and the API were never patched. The bug is still live.

### 3.5 Promoting a tuned parameter does not reset the learning window

**File:** `src/tbot/learning/tier_promotion.py:229`, `src/tbot/storage/config_sync.py`
**Severity: integrity, dormant until the feature is first used.**

`bump_parameter_version` has zero operational callers anywhere. `config_sync.py` — the tool a human actually uses to apply a promoted change — never calls it, and has no reference to `tier_promotion` at all (confirmed by reading its ~30 top-level functions).

**What this means:** the first time anyone actually promotes a tuned parameter, nothing resets the evidence window. `strategy_outcomes_since_version` will keep mixing pre-change and post-change results forever — the same point-in-time leak CLAUDE.md section 5 exists to prevent, just running forward instead of backward. `docs/SESSION-STATUS-2026-11-06.md:136` describes the promote step as only "a human applying it via config_sync," leaving this second step out entirely.

### 3.6 The dashboard treats "no data yet" and "structurally no data" as the same thing

**File:** `src/tbot/learning/tier_promotion.py:28` (and `:22-37`), `src/tbot/learning/parameter_tuner.py` docstring, `src/tbot/web/api.py:9510-9521`
**Severity: integrity — could mislead a reader of the dashboard.**

`parameter_tuner`'s own docstring groups `strategy_space`'s tuning gap together with the entry-side knobs that are missing raw feature data (RSI/MACD/ADX values at the moment of each trade) — as if they're the same problem, waiting on the same fix (the raw-feature-capture work currently running). They are not. `strategy_space` tracks its fires in its own separate store, never flowing through `shadow_prediction` at all — so its sample size is structurally zero, and will stay zero after raw-feature capture ships. The dashboard panel shows both kinds of gap identically, with no caveat.

### 3.7 A rejected model-proposed book's reason is never shown anywhere

**File:** `src/tbot/learning/model_proposed_books.py:191` (and `:207`), `schema.sql:1309`
**Severity: cosmetic today, real once the feature activates.**

`proposal_rows()` is called exactly once — inside `active_books()`, filtered to `status == 'active'`. No endpoint, panel, or script ever reads a rejected row's reason, even though the schema's own design intent (`schema.sql:1309`) says a rejected proposal is "stored with status='rejected' and a reason, never silently dropped." This is moot right now because the feature itself has zero live callers (no sidecar credential). But it is wired to go silent the moment it is turned on.

### 3.8 Model-proposed Strategy Lab books are invisible as "model-proposed" on the leaderboard

**File:** `src/tbot/web/api.py:11582`, `research/lab.py:396-427`, `app.py:10366-10367`
**Severity: integrity, specific to a feature CLAUDE.md singles out for extra scrutiny.**

We confirmed `app.py:10366-10367` really does merge model-proposed books into the same scored list as the 24 hand-authored ones, live. But the `BookSpec` type has no source/provenance field, and the API's per-book field list has no provenance key either. Telling a model-authored book apart from a hand-authored one on the one dashboard built to watch this leaderboard requires manually cross-referencing book IDs against a separate, unexposed dump. CLAUDE.md section 3 treats this feature as narrowly watched precisely *because* it's model-authored — today a human can't actually see which books are.

### 3.9 The single number that decides when the live chain is "dead" was never measured

**File:** `src/tbot/app.py:4544-4561` (and wiring at `:4625-4627`), `src/tbot/ops/health.py:441-463,827-920`
**Severity: fragility — benign today, unverified.**

`WEBULL_CHAIN_EXPECTED_GAP_S = 60.0` is still the literal number its own docstring calls PROVISIONAL — "a stand-in for the number that actually belongs here... must be REPLACED by that measurement, never re-derived from memory." We confirmed: one commit ever touched this constant (`ea4d378b`), no settings row or `TBOT_*` variable can override it, and a direct read-only query of the live database gives 6,143 rows of real measured data (p50=5s, p90=8s, p99=876s, max=231,357s) sitting unused.

This number is not decorative — it decides, every cycle, when the bot's only live option-chain source is marked DEGRADED (half size) or DEAD (blocks new entries). It happens to be lenient today (measured p90 of 8s is far below the 60s/120s thresholds), so no harm is demonstrated. But the design's own go-live gate for this (M2) is untracked in current status docs — zero hits for "M2" in `SESSION-STATUS-2026-11-06.md`.

### 3.10 Two clean results, reported because they were explicitly checked

- **`strategy_space` has no second, private risk path.** (`src/tbot/strategy_space/live.py:60-72`, `app.py:7610-7639`, `app.py:~6806-6814`) Confirmed by import trace: it has no `cost_gate`/`rules` import of its own, and its intents flow through the exact same risk evaluation as every other strategy.
- **The Bonferroni statistics in `strategy_space` are correct.** (`src/tbot/strategy_space/types.py:29`, `evidence.py:10`) We independently recomputed `z=2.77` for 36 simultaneous hypotheses at 10% family-wise error — it matches exactly.

### 3.11 Dashboard wiring: no confirmed findings

The dashboard-wiring reviewer found nothing to report this pass.

---

## 4. How well is this actually performing right now

Plain numbers, no spin.

| Strategy / question | Measured result | Sample |
|---|---|---|
| Opening drive (correctly counted) | -$497 net, 24.2% win rate | — |
| Opening drive (as the buggy API reports it today) | -$9,181 net — **wrong by ~20x** | — |
| Quick-profit exit ladder, live lots | -$167 total, -$7.57/lot, 9 of 22 winners | 22 lots |
| 1-DTE entries vs 6–8 DTE entries | -$7.75/trade vs -$0.56/trade | — |
| Random, no-skill entry (control) | -$4.58/trade on this bot's own exit ladder | — |
| Long-term strategy (new, 4 Nov–7 Nov) | net +$299.48 (2 wins today +$199.86/+$124.86; first 2 trades -$25.24) | **4 trades — nowhere near the 30-trade floor** |
| Volatility-risk-premium structures (8 tested, record-only) | 0 of 8 survived; credence fell 0.35 → 0.12 | 33 sessions |
| Exit-ladder redesign (PROFIT-TURN replay) | Best design still negative: -$24/-$18/-$92 vs old ladder's -$88/-$100/-$167 | 8–10 windows, below the 30-floor |
| Real fills vs. limit price | -$19.18/trip at the mid, negative in 8 of 8 sessions measured | 26 trips |
| GEX / dealer positioning as a direction predictor | 3% credence — does not predict next-hour direction | repo's own T05 test |
| Strategy space (18 ported signals), at merge | 0 of 36 sides eligible — 28 negative, 8 below the trade floor | 10,204 picks |

**Reading this honestly:** every strategy with enough trades to judge is currently losing money or indistinguishable from a coin flip with costs attached. The only strategy showing a profit (long-term) has a 4-trade sample — the bot's own rules say that's not evidence yet, it's luck until proven otherwise. The team's own research has already run the obvious next experiments (vol-selling, exit redesigns, GEX-as-signal) and found negative or null results each time. Nothing in this section is a surprise to the team; it is all already written down in their own research docs. The gap is between "we know this isn't working yet" and "we've found something that does."

---

## 5. What professional practice suggests is missing

Compared to how hedge funds and professional options desks actually make money in short-dated single-name options, this bot is missing nearly every real mechanism — some by deliberate, evidence-based choice, some because it was never built.

| Professional mechanism | What it is | What this bot has |
|---|---|---|
| **Sell volatility, don't just buy it** | The dominant, most durable edge in short-dated options is harvesting the gap between implied and realized volatility — selling premium, not buying it. | None. The bot only buys. The team's own VRP study tested this directly (8 structures, 33 real sessions) and found 0 survived — mainly because the bot's same-day flatten (15:40 close) forfeits the overnight period where this premium is actually earned. |
| **Defined-risk structures (spreads, condors)** | Professionals almost never hold unbounded-risk naked positions; spreads cap the loss and make capital use predictable. | Explicitly out of scope by design (`PRD.md:103`). The code to build a second, opening leg exists (`Leg`, `Side.SELL`) but has never once been called to open a position. |
| **Market-making / passive liquidity** | Earning the bid-ask spread by quoting both sides, not forecasting direction. | None. The bot is a pure liquidity taker on every single fill; no passive/working orders exist. |
| **Cross-sectional diversification** | Spreading risk across uncorrelated names instead of one stock. | None live. This was investigated in real depth and deliberately shelved — 27 of 28 places in the code assume one symbol, and the credence for a buyer route on SPY/QQQ came out at only 3–5%. This is an informed choice, not an oversight. |
| **Arbitrage-free volatility surface, skew-aware structuring** | Fitting a full surface (not one number) to find which strikes/expiries are genuinely cheap or rich, and to pick strikes off the skew. | The bot has one richness classifier (CHEAP/FAIR/RICH/UNKNOWN) used only to filter which expiries to buy from. No skew-aware strike picking exists. |
| **Dealer-gamma positioning as a risk control** | Avoiding entries near a gamma wall or flip point, where price action gets unstable. | `gex.py` computes a real surface and feeds it to `decision.py`, but no live strategy reads it at all. (Using it to *predict direction* was tried and found weak — 3% credence — but using it as a *risk control near a wall* has never been tried.) |
| **Volatility- or Kelly-aware position sizing** | Sizing a trade by how much risk it actually carries, not a fixed number. | Every live sizing call uses a small fixed integer scaled by a conviction "level." No Kelly fraction and no volatility-targeting exist in the live path. |
| **Greek-level portfolio risk budgeting** | Capping the book's total delta/vega/theta exposure, not just its dollar exposure. | The bot caps position count and total dollars (R15), but never sums Greeks across all four strategies. Since all four can hold the same-direction long calls on the same stock at once, the book's true directional exposure can be more concentrated than the dollar caps suggest. |
| **Transaction cost analysis (TCA)** | Measuring execution quality against the real arrival price, not just assuming a fill. | The bot already does something close to professional-grade here: a genuinely pessimistic simulator, and its own measured -$19/trip real-fill cost, which it treats as the honest number rather than discarding. This is the one area that is *not* a gap. |

---

## 6. Prioritized suggestions — for the operator to decide

These are suggestions, not a plan. Nothing below is committed or auto-applied. Each one needs the operator's own go-ahead before any code changes.

### Fix what's already broken (small, no new strategy risk)

| # | Suggestion | Effort | What it requires |
|---|---|---|---|
| 1 | Fix the `net_dollars` ~20x overcount in shadow P&L (3.4) | Small — one function, one deduplication pass, mirrors the already-correct `effective_n` logic | Change `shadow.py:1324` to sum over `independent_rows(graded)` instead of the raw `graded` list; update `/api/shadow_pnl` callers if they assume the old scale |
| 2 | Add an automatic check (or at least a loud alert) when a strategy is demoted while the bot is live (3.1) | Small–medium | Either a periodic re-read of promotion state inside the per-cycle loop, or a clear boot-time / dashboard warning naming any demotion that hasn't been applied yet |
| 3 | Replace `WEBULL_CHAIN_EXPECTED_GAP_S` with the measured p90 it was always meant to use (3.9) | Small — the measurement already exists in the database | Compute p90 of `webull_chain.staleness_s` over the 6,143 recorded rows (or a fresh 30-cycle window per the design's own M2 gate), replace the literal `60.0`, and close out design gate M2 in status docs |
| 4 | Wire `bump_parameter_version` into the actual promote step (3.5) | Small | Add the call inside whatever `config_sync.py` function applies a promoted parameter change |
| 5 | Add a provenance flag to model-proposed Strategy Lab books, and surface rejected proposals' reasons (3.7, 3.8) | Small–medium | A field on `BookSpec`/the API response; a read path for `status='rejected'` rows |
| 6 | Correct the stale "twelve minute" docstring and the dashboard caveat conflating `strategy_space`'s zero-sample gap with the other strategies' missing-feature gap (3.3, 3.6) | Small, documentation-only | Edit the docstring; add one caveat sentence to the parameter-proposals panel |

### Strategy and research direction (bigger, needs a decision)

| # | Suggestion | Effort | What it requires |
|---|---|---|---|
| 7 | Decide whether to pursue selling volatility at all, now that the VRP study has already done the hard work | Medium — the research design is already written | Run the forward, record-only shadow arm the team's own study scoped (60+ independent sessions including an earnings window, live Webull pricing, a calibrated statistical test) before any real structure is traded. First needs one cheap check: whether the paper venue even accepts a multi-leg sell order — currently unverified. |
| 8 | Add a portfolio-level Greek cap (net delta/vega/theta across all four strategies) alongside the existing dollar cap | Medium | A new rule next to R15 that sums Greeks across every open lot, regardless of which strategy opened it |
| 9 | Use the existing gamma-wall machinery as a risk control (avoid entries near a wall/flip point), not as a direction predictor | Medium | Wire `gex.py`'s regime read into the entry gates of the live proposers, as an avoid-filter, not a buy signal |
| 10 | Move sizing toward volatility- or variance-awareness instead of a fixed integer | Medium | Scale the existing `_sized_for_level` base by trailing realized volatility or the long-term strategy's own measured win/loss variance, before considering anything Kelly-based |
| 11 | Decide explicitly whether single-name concentration (all risk in TSLA) is an accepted, stated risk or something to revisit | No build — a decision | Given SPY/QQQ expansion was already researched in depth and shelved for real, measured reasons, this is really about writing down the choice, not re-doing the research |

**Not recommended right now:** reviving dealer-gamma as a *direction* signal — the bot's own T05 test already closed that at 3% credence. Re-running the VRP Stage 1/2 analysis from scratch — it's already done, rigorously, and sitting in `docs/audit/research/`.

---

Everything above is a finding or a suggestion, not a change already made. No code was edited to produce this report.
