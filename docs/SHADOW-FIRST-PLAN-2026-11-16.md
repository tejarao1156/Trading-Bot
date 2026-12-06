> **Superseded where it differs:** see `docs/LEARNING-LOOP-PLAN-2026-11-16.md` (17 Nov 2026).

# Shadow-first plan — 16 Nov 2026

Status: **DRAFT 6. Plan only. Nothing here is built. No code or setting was changed.**

- All five research reports are in.
- Review 1 returned NOT READY (15 findings). Review 2 returned READY AFTER FIXES
  (15 findings, 6 blocking). Review 3 returned NOT READY
  (11 findings on build detail, 6 blocking). Draft 6 applies all three. See section 11
  for the review status. Do not build before the operator approves.
- Evidence detail: `docs/research/strategy-validation-2026-11-16.md`.
- All data is from the live ledger, the live API, the code and the log, read on 16 Nov 2026.

## Contents

1 Operator's rules · 2 Gap register · 3 Design decisions · 4 Work packages (WP-0, WP-G,
WP-V with 4a, WP-L, WP-X, WP-S, WP-R, WP-C, WP-P, common items) · 5 What can be recorded ·
6 Decisions for the operator · 7 Builder rules · 8 Not verified · 9-10a Review findings ·
11a Questions and answers · 11b Before and after · 11c Items carried over from the earlier
plan · 11 Change log.

## 1. The operator's rule (16 Nov 2026)

1. Paper trading is the stable side. Today that is `long_term` only.
2. Shadow trading is the test side. It trades virtually and sends no order.
3. Every enhancement goes to shadow first. This includes enhancements to `long_term`
   and to `opening_drive`.
4. An enhancement moves to paper only after it proves good in shadow.
5. Nothing is applied to paper trading directly.
6. Paper and shadow are separate. A shadow change must not change what paper does.
7. A gap is a strategy that does not work, or a thing that can be made better.
8. Entry: take the trade whenever an opportunity is found. Exit: intelligent, not a fixed
   percentage. Operator, 16 Nov: "it has to enter whenever it finds an option, but the
   exit has to be intelligent ... It doesn't mean that if it reaches 20% it has to sell.
   It has to look at all the values and ... sell intelligently." In this plan
   "intelligent" means a rule that code computes from measured values. A language model
   does not set a price or a sale (CLAUDE.md section 3).

## 2. Gap register

Each gap has its evidence and source. "Lines" are approximate; confirm before editing.

### 2.1 Recording and learning

| # | Gap | Evidence |
|---|---|---|
| G1 | A virtual trade is recorded only when the real-order path would allow the order. The tier check is the last step. | `engine.py:2241` returns before the proposers at L2 or with no chain; tier check at `engine.py:2369`. |
| G2 | `opening_drive` writes nothing under its own tag since 29 Oct. | Confidence 0.19 under the 0.33 bar (`app.py:6492`). 945 cycles with a fire in 10 sessions; 75 rows (10-16 Nov only), all under the side tag `opening_drive_confidence_refused`, all `risk_allowed=0`. |
| G3 | `signal_desk` can never act on four of five signals. | Chart readings are capped at 0.8 x 0.33 = 0.264 (`conviction.py:144-173`, `signal_desk.py:272`). 632 readings in 10 sessions; 0 rows. Last cleared chart reading: 21 Sep. |
| G4 | `macd_rsi` signals are lost. | 9 signals in 10 sessions; 0 rows. A signal lives for one 5-minute bar. Outcomes: "did not reach the proposer (L2/L3)". |
| G5 | The learner cannot read the rows that do exist. | Tags are matched exactly (`tier_promotion.py:90-93`) and `risk_allowed=0` rows are dropped (`:358`). |
| G6 | The shadow grade is not the real exit. | Grade = bid 2 hours after entry (`learning/shadow.py:1110-1182`). `long_term_prediction`: 709 rows, all graded on a 1-hour hold; 689 have `risk_allowed=0`. 18 Sep: real +$228.67, shadow -$269 for the same contracts. |
| G7 | Confidence is frozen for shadow strategies. | Learning records real fills only (`app.py:4197`). Last lessons: `opening_drive` 29 Oct, `macd_rsi` 28 Oct, `mean_reversion` 18 Sep. |
| G8 | Most real `long_term` trades are dropped from learning. | `path_performance.long_term` n=2 against 12 closed trades (confirmed). 19 of 85 resolved lessons are impaired; the stamp is applied below level L3 (`loop.py:439`). "10 of 12 long_term lessons" is NOT verified: lessons carry no strategy field. |
| G9 | Direction evidence exists and no learner reads it. | `signal_reading`: 3,143 graded rows. Correct: `macd_cross` 61.0% (228/374), `momentum` 55.9% (137/245), `conviction` 52.7%, `mean_reversion` 50.3% (327/650). Windows overlap, so independent n is lower. Read only by `/api/learning`. |
| G10 | The learning chain has never started. | 12 proposal rows and 10 history rows, all `insufficient`; 0 candidate rows; 0 auto-promotion rows. |

### 2.2 Data inputs

| # | Gap | Evidence |
|---|---|---|
| G11 | The option chain is missing most of the session. | Cycles with a chain per session since 10 Nov: 30, 81, 71, 32, 39 of 388. The fetch is sequential: about 16 batches x 0.64 s = 10.2 s against a 10 s budget (`webull_chain.py:170`, `_ask` at 2293-2340). Request time was 0.30 s on 5 Nov; 0.25 s at the weekend. Rate limit is not the constraint (17-23 of 60 a minute). Cause of the slower requests: not found. |
| G12 | The bot never reaches level L4. | L4: 0 cycles in 10 sessions; last L4 on 5 Oct. `globe_newswire` returns HTTP 403 since 9 Oct and is still enabled. L3 reasons since 3 Nov: `globe_newswire, webull_chain` 259 events, `globe_newswire` alone 46, others name teslarati, bing_news, marketwatch, nhtsa. Removing it is necessary but not sufficient for L4 while G11 stands. L4 doubles size (0.5 to 1.0) and lifts the confidence ceiling (0.75 to 1.0) (`health.py:118-123`), so it changes paper sizing. |
| G13 | Gamma readings cover 8-21% of the session. | They come from the chain. `negative_gamma` and `momentum_wall_avoid` have almost no input. |
| G14 | News is switched off. | `news_cluster_enabled=false` since 2 Nov (operator: "ignore news for now"). If on: one outlet scores at most 0.34 against 0.40; two must confirm inside about 2 hours; 6 of 10,712 clusters reached 0.40 since 23 Oct. No source weight was ever learned. |
| G15 | Spot has one source. | 100% of in-session readings "uncorroborated, one source". Pyth returns 403 since 28 Sep, logged at INFO only. |
| G16 | The $3.00 friction ceiling excludes most cheap contracts. | $50-300 contracts: median spread $5-7; 8-17% at or under $3. |
| G17 | `long_term` spreads look wider since 10 Nov. | Median $20-25 before, $30-65 after. Few snapshots a day; an indication only. |
| G18 | No premarket input. One calendar date is wrong. | `premarket_call` 0 rows, recorder off. Next deliveries date is stored as Saturday 2 Jan 2027. |

### 2.3 Strategies

| # | Gap | Evidence |
|---|---|---|
| G19 | `opening_drive` loses in every measured slice. | 63 real trades, 15 wins, -$758.20. Calls: 1 win of 22. Average win $23.1, average loss $23.0. A 14-30 DTE contract on the same entries was worse (-$34 to -$43 a trade, n=60). Only non-negative slice: puts with a move of 1% or more, n=12, +$1.0. |
| G20 | `opening_drive` cannot earn its way back. | Window never rolls: 107 trades, 23 wins. 80% needs 313 wins in a row. The chart check runs in `record` mode (logs, refuses nothing). |
| G21 | `macd_rsi` is rare and unmeasured on options. | 3.0 signals a week. Underlying: +12.9 bp at 30 min (n=20). One signal has option quotes. Variants: extreme within 3 bars, n=42, 6.4 a week, +14.6 bp at 60 min; no second turn condition, n=33, +18.5 bp. None is over 1.5 standard errors from zero. |
| G22 | `signal_desk`: one signal is at chance, one is promising on direction only. | See G9. `negative_gamma`: 0 readings ever. |
| G23 | `long_term` has a small record from a favourable fortnight. | 12 trades, 9 wins, +$1,608.37. 10 of 12 were entered on trend days (7 trend days, 2 reversal days in 9). Replay by day type: trend +$78 a trade (n=45), reversal -$21 (n=35), flat +$78 (n=10). |
| G23a | About half of `long_term`'s gross profit is overshoot, not the +15% rule. | 5 of 9 target exits triggered at +28% to +58% (3 overnight gaps, 3 stale-quote windows). Mean win $239 against a designed $128. Replay of the live rule on the 12 days recorded every minute: 56 trades, -$137. On all days: 90 trades, +$3,561. The profit sits on thin-coverage days. |
| G23h | `long_term` does not ride the trend. The overshoot is not a rule. (Operator question, 16 Nov: "it is going on with the trend ... whenever the MACD or RSI is coming down".) | The exit module has no MACD, RSI or trend logic (`paper_trading/risk/long_term_exits.py`; the one word match is a docstring). Every sale reason reads "fresh printed bid ... at or above the 15% target". Checked on three large wins: C410 (12 Nov) sat at bid 9.05 (+60%) for 13 minutes on a quote 299-1,020 s old and sold on the first fresh quote at 15:59; C390 closed 10 Nov at 9.80, under its 10.41 target, and sold at 12.40 on the first cycle of 11 Nov (overnight gap); P350 (5 Nov) went 9.95 to 11.85 in two minutes and sold two cycles later at 12.70. C410: 294 snapshots, 48 fresh, 17 stale ones above target. One other fresh reading above target on C410 was not traced. |
| G23b | `long_term` exits are blind most of the time. | 1,552 of about 2,500 held session snapshots (62%) had a quote older than 30 s, so the exit rule returned HOLD: 93% on 10 Nov, 82% on 12 Nov, 76% on 16 Nov. The stop is blind in the same way. Cause: G11. |
| G23c | `long_term` stacks same-direction entries. | The contract picker excludes only the held contract, so the next strike is bought (12 Nov: C405, C410, C415). Only R20 (10 a day) and R21 limit it. Replay with at most 2 entries a day: higher mean in 4 of 4 test sets (n=47). |
| G23d | The shared friction budget refuses most `long_term` proposals. | 4-16 Nov: 340 proposals, 20 allowed. R7 named in 244, R15 in 198-205, R21 in 192, R9 in 100, R6 in 42. R7 refused 34 of 34 on 11 Nov. |
| G23e | `long_term` shadow evidence is lost when two lots are open. | The engine keeps one slot per cycle for the give-back and trend shadows. Its comment says at most one lot is open, which is false. C405's row stopped when C410 opened; P360's stopped when P350 opened. |
| G23f | `long_term` has no gap protection and no minimum-DTE exit. | Overnight rules are +15%, -20%, 45 days, event flatten, expiry. A 14-DTE lot can ride to expiry. The give-back and trend text on the positions page is information only. |
| G23g | Earlier `long_term` ideas did not hold up. | Move cap 2%, stops at -30/-40/-50% and "first hour only" each flip sign across four replay sets. Not worth a test: first-30-minute range filter (negative 4 of 4), VWAP agreement (no effect), puts only (regime effect), +15% then trail (worse 3 of 4). Existing exit arms on `long_term` lots (n=4-11) are all below the real result. |
| G24 | The Strategy Lab cannot test a `long_term` variant. | No open-move signal; stop is forced equal to target (`lab.py:618-627`); every position is closed at session end (0 of 547 closes cross a day); no entry window on signal books; no ADX in its indicator data. |
| G25 | Lab books that cannot trade. | MACD books: strength never seen above 0.261 against a 0.30 bar (repo note, not recomputed). Negative-gamma books: regime never negative on a usable cycle. |
| G26 | Lab results so far. | 21 books traded. 3 positive, all the 09:46 call idea (best +$477.76, n=18). 2 marked `eliminate`. Starved by G11: 20,167 of 23,498 refusals are "L2". |
| G27 | The VRP shadow arm records nothing usable. | 64 of 64 structures opened outside market hours; 31 `UNRESOLVABLE`. `_safe_to_open_structure` has no caller. |

### 2.4 Boundary and process

| # | Gap | Evidence |
|---|---|---|
| G28 | The dashboard Apply button can change `long_term` with no shadow test. | `POST /api/long_term/council_proposals/{key}/apply` (`web/api.py:12897`) to `long_term_proposal_resolution.resolve_proposal`. Checks: paper profile, whitelisted key, status `proposed`, not already resolved, unchanged live value. No shadow check. Dormant today (no `proposed` row). |
| G29 | Promotion to paper has no gate. | A tier flip is one settings row set by hand. `compute_eligibility` (30 trades, 5 days, 80% wins, average P&L >= 0) is called only for display. `long_term` itself has 75% wins. |
| G30 | One strategy has one tier and no variant id. | One `<strategy>_mode` key and one tag each (`tier_promotion.py:178`). `_long_term_intents` builds one intent. |
| G31 | The 06:00 restart does not check for open positions. | LaunchAgent `ai.wybe.tbot.morning-restart`. Two `long_term` lots are open tonight. Boot replays the ledger and reconciles first. No restart with an open `long_term` lot is in the 12-16 Nov log. |
| G32 | The AI layer gives no usable output. | Daily review: `NoUsableDailyReviewPanel`, board last written 9 Nov, no paid fallback on that path. Council board: never written. Jev: 0 majority verdicts in 72 entries. |
| G33 | Dead or unread items. | No caller: hold-horizon grading, premarket volume flag, Kronos watcher, flip shadow, entry-arm replay, `gex_greeks_summary.py`, `strategy_rulebooks.py`. No reader: give-back shadow, trend shadow, post-exit trace, VRP rows. |
| G34 | Small items from the Monday checklist. | `verify_ui.py` does not open the `trust-detail` accordion (9 panels read "not visible"); no credential-source boot line; Sell / Apply / Reject have no CLAUDE.md entry; 2 stale `strategy_space` proposal rows. |

## 3. Design decisions

| # | Decision | Reason |
|---|---|---|
| A | Shadow variants live in one new module, `src/tbot/shadow_learning/variants.py`, with new tables. `parameter_candidates.py` is not changed. The Strategy Lab is not used. | `parameter_candidates` runs only on `status='proposed'` rows (`:152-154`), records only when a candidate differs from the real decision (so a `@base` control can never be written), prices `macd_rsi` on the stock move and `opening_drive` on a mid fallback, and its table key does not fit variants (`schema.sql:1681`). Its 63 tests pin those semantics. The Lab cannot express the rules (G24). |
| B | A variant has an id, for example `long_term@max2`. A variant id is never a strategy tag. | G30. |
| C | **A variant never builds an order intent and never enters the engine's candidate loop.** The module calls only pure functions that return a reading or a quote: `read_drive`, `evaluate_bars`, the `signal_desk` reading functions, `select_contract`, `pick_contract`, `long_term_exits.decide`, `should_exit`. It never calls `_opening_drive_intents`, `_macd_rsi_intents`, `_long_term_intents`, `_best_intent` or `propose_signal_desk`. | `Engine._tier_blocks_submission` (`engine.py:7761-7778`, call site `:2369`) does not block a tag it does not know. The `_*_intents` functions and `signal_desk._best_intent` (`signal_desk.py:434-499`) build `OrderIntent` objects. `signal_desk` needs a new picker that returns a quote. |
| D | Tables: `shadow_variant_entry` keyed `(variant_id, cycle_at, occ_symbol)` and `shadow_variant_lot` for open and closed virtual lots. Nothing is written to `shadow_prediction`, `long_term_prediction` or `strategy_parameter_candidate`. | Those tables are `UNIQUE (cycle_at, occ_symbol)`; variants on the same contract would overwrite each other (`storage/shadow.py:393-408`). New tags would inflate the shadow P&L panel (`api.py:5944`, `:6005`). |
| E | Every strategy has a `@base` variant with no override. It is the control for the other variants. It is **not** a copy of the paper P&L. | See decision L. |
| F | The module may import paper code read-only (the pure pick and exit functions). It imports no `tbot.broker`, `tbot.engine` or `tbot.capital`. The order path does not import it. A two-direction import-closure test proves both. | `tests/test_parameter_candidates_cannot_reach_the_live_desk.py` shows the pattern; it passes today (4 passed). |
| G | A virtual trade needs a real ask and bid from **this cycle's** chain. The exact test is in section 4a, item 1. `engine.last_snapshot` being present is not proof. | On a refused fetch `last_snapshot` keeps the previous good book (`engine.py:1740-1746`, `:1790-1794`). No field is added to `CycleResult`, because that edits `Engine.tick`. D3 defaults to no. |
| H | Excluded from statistics: `all_degraded_windows`, as today (`storage/shadow.py:1763`: exit-not-sent rejections and host gaps). The capability level is stored on each row and shown. It is not an exclusion unless the operator decides so (D10). | In code "degraded" is not level-based. L3 is not degraded. |
| I | The floor for a variant is 30 independent trades. No automatic promotion of a variant. `shadow_auto_promotion` does not read variant tables. | CLAUDE.md section 5. |
| J | Multiple testing: Sidak-corrected z over the family of non-base variants times two grades. Today: 9 non-base variants x 2 = 18; the five `signal_desk` tag variants are controls and are not in the family. The two grades are (1) the exit the module models live, cycle by cycle, and (2) the hold-end grade (bid at the strategy's fixed hold). The Lab's `_z_for_trials` (`research/readiness.py:126`) and the `_normal_quantile` it uses (`option_backtest`) are private; copy both into the new module with a test. | — |
| K | Lots and independence are defined in WP-V. | — |
| L | A `@base` variant keeps its own virtual book. `long_term@base` applies only its own R20 and R21 to its virtual lots. It reads no paper account state (cash, budget, R7, R15). | Live `long_term` entries are decided by the shared rules on paper state (340 proposals, 20 allowed). Reading that state would couple shadow to paper. |
| M | The recorder recomputes each strategy's reading itself and builds its own market view. | Readings are produced inside the proposer, which the engine skips at L2. Details in section 4a. |
| O | At most 20 non-base variants run at once. A variant that is clearly losing after 30 independent trades is retired, not kept. | Each variant raises the correction for all others (decision J), and the module has a per-cycle time limit. |
| N | A variant is included when one of these holds: it was better in 4 of 4 replay sets; or the real ledger and the replay point the same way; or the operator asked for it. | `@cap15` (4 of 4), `@cap3` and `@stop40` (ledger and replay agree: 2 of 5 wins at a move of 2% or more; 2 of 3 real stops and 16 of 33 replayed stops recovered), `@trendhold` (operator). "Cap 2%" is left out: it flips and sits between the two cap arms. |

## 4. Work packages

| Order | WP | What | Closes | Touches the paper path? |
|---|---|---|---|---|
| 0 | WP-0 | Backup and reference cycles | — | No |
| 1 | WP-G | Promotion gate (needs D1 and D7) | G28, G29 | Restricts paper changes only |
| 2 | WP-V | Variant module: recorder, variants, lots | G1-G4, G19-G23, G30 | One hook in `Application`; proved by a differential test |
| 3 | WP-X | Exit-rule grade | G6 | No |
| 3b | WP-L | Learning loop (replay, try, learn, walk forward) | G10, G21-G23 | No; runs after the close, off the trading path |
| 4 | WP-S | Variant statistics and visibility | G5, G9, G10, G34 | No |
| 5 | WP-R | Repairs to broken shadow parts | G27, G32, G33 | Each item checked |
| parallel | D2, then WP-C | Chain fetch | G11, G13, G23b | **Yes.** Separate approval |
| later | WP-P | Other paper-side items | G12, G15, G18, G23e | **Yes.** Each needs its own approval |

WP-V can start while D2 is open. Its ceiling without the chain repair is in section 5.

Gaps this plan records and does not address: G7 (frozen confidence; decision D8), G8
(investigation only), G16 (cost ceiling), G17 (spreads), G23d (shared friction budget),
G23f (no gap protection, no minimum-DTE exit), G24-G26 (Strategy Lab limits). Each is a
candidate for a later variant or decision.

### WP-0 — Before any build (recommended)
- Copy the live database and the data directory to a dated backup (read-only copy).
- Record a reference set of recorded cycles and today's paper decisions on them. Every
  differential test ("paper behaves the same with the switch on and off") runs against it.
- Confirm decision D6 (how a merge goes live while `long_term` lots are open).

### WP-G — Promotion gate (after decisions D1 and D7)
- CLAUDE.md: a dated entry with the operator's words: a paper change needs a named
  variant with a passing record. The same entry documents Apply, Reject and Sell (G34).
- Code: the check goes in `web/api.py:_resolve_long_term_proposal` (about `:8233`) as a
  plain SQL read of the variant statistics. It does not go in `resolve_proposal`, whose
  import-closure tests would then see a variants import. The route refuses when no
  passing variant exists for that key.
- Tests to update: `tests/test_long_term_council_proposal_endpoints.py:136` and
  `tests/test_long_term_proposal_resolution.py:133` assert today that Apply succeeds.
- No behaviour of the running strategy changes; Apply is dormant today.
- Also: A tier flip to `act` logs a loud warning when `compute_eligibility` fails.
- The bar is decision D1. Until WP-S exists there is no passing variant, so Apply
  refuses every proposal. That is the intended state.

### WP-V — Variant module
- Hook: one call in `Application`, beside `_run_parameter_candidates` (`app.py:1861`),
  with the same context it builds (`app.py:2863-2871`). **No edit to `Engine.tick`.**
- Each cycle, for each variant:
  1. Check the snapshot stamp (decision G). No snapshot from this cycle: do nothing.
  2. Recompute the reading with the pure function (decision M).
  3. If the entry rule fires and the lot rules allow, pick a contract with the pure
     picker: no held or cooled-off list from paper, and the strategy's per-contract cost
     cap in place of the day budget. The cost gate result is stored as a reason code.
  4. Write the entry at the real ask. Store: variant id, raw and capped confidence,
     reason code (why a real order would not have happened), quote age, capability level.
  5. For each open virtual lot, evaluate the variant's exit rule on this cycle's bid.
  6. **Virtual P&L is charged like a real trade.** Buy at the real ask, sell at the real
     bid, one contract, times 100, minus the venue's own fee schedule per contract each
     side (the same fee model the paper ledger uses). No fill on a missing or stale
     quote. No mid-price fills. CLAUDE.md section 4: the simulator is pessimistic by
     construction. Each closed lot stores gross, fees, net, and the split of the result
     into stock move, time decay, volatility and spread (as `trade_postmortem` does).
- Not applied: capability level, day budget, cool-off from paper, per-day fire caps,
  the earned-confidence gate, the chart cap. The kill switch stops the module.
- Lot rules:
  - `opening_drive`, `macd_rsi` and `signal_desk` variants: at most one open virtual lot
    per variant. A new lot opens after the last one closed and the cool-off passed. The
    cool-off uses the same settings the live strategy reads, applied to the variant's own
    virtual lots only. `signal_desk`: per tag, with the 30-minute gap.
  - `long_term` variants: decision L. `@max2` adds "at most 2 entries a day".
  - Open lots are persisted and reloaded at boot. Boot marks the gap; no exit fill is
    modelled inside a gap.
  - Independence: holding intervals that do not overlap, by actual exit time.
- Daily cap: 100 entries per variant id.
- Time budget: the module runs in the trading thread after the tick. It has a per-cycle
  time limit; when the limit is reached it skips the rest and never delays the next cycle.
- Variants:

| Variant | Entry | Contract | Exit | Evidence |
|---|---|---|---|---|
| `long_term@base` | live rule (`read_direction`) | `pick_contract` | `long_term_exits.decide`, live settings | control |
| `long_term@max2` | base, at most 2 entries a day | base | base | higher mean in 4 of 4 replay sets, n=47 |
| `long_term@tp20` | base | base | target +20% | higher mean in 4 of 4 replay sets, n=54-88 |
| `long_term@cap15`, `@cap3` | base, no entry at a move of 1.5% (3%) or more | base | base | 1.5% better in 4 of 4; 2% flips; likely noise |
| `long_term@trendhold` | base | base | past +15%, hold while the 5-minute trend holds (MACD histogram and RSI not turning against the lot); sell when it turns, or at the stop. Exact rule to be fixed before the build | Operator's idea, 16 Nov. For: after the +15% sale the bid later stood 80% or more above the sale price on 4 of 9 winners (hindsight). Against: "+15% then trail" was worse in 3 of 4 replay sets; the give-back and trend shadows would have cut two large winners early (n=3-4). Unproven |
| `long_term@stop40` | base | base | stop -40% | flips sign; 16 of 33 replayed stops recovered; drawdown can reach -96% |
| `opening_drive@base` | `read_drive` | `select_contract` | `should_exit`, live settings | control |
| `opening_drive@put1` | base, puts only, move of 1% or more | base | base | n=12, +$1.0 |
| `opening_drive@veto` | base, but skip the entry when the 5-minute chart disagrees (today the chart check only logs, mode `record`) | base | base | Not measured. A design lever independent of any threshold (G20) |
| `macd_rsi@base` | `evaluate_bars` | `select_contract`, `macd_rsi_min_dte` | `should_exit` with the strategy's settings | control |
| `macd_rsi@3bar` | RSI extreme within the last 3 bars | base | base | n=42, 6.4 a week |
| `macd_rsi@noturn` | no second turn condition | base | base | n=33, 5 a week |
| `signal_desk@<tag>` (the 5 `LIVE_SIGNALS`, `signal_desk.py:74`) | each tag's reading function, any direction, no 0.33 bar | new quote picker with the desk's selection rules | `should_exit`, live settings | controls; direction shares in G9 |

- **Intelligent exit (operator rule 8).** Two parts:
  1. *Exit feature record.* For every open virtual lot, each cycle with a real price,
     store the values an exit could use: bid, peak bid since entry, gain and give-back
     from the peak, 5-minute RSI, MACD histogram and its change, ADX, move of the stock
     since entry, implied volatility, delta, theta cost per hour, days to expiry, gamma
     regime when known, minutes held. This is the evidence for which values matter.
  2. *Exit variants on the same entries* (each entry is graded under every exit, so the
     exits are compared on identical lots):

| Exit variant | Rule | Evidence today |
|---|---|---|
| `x_fixed` | the strategy's live exit (control) | — |
| `x_trend` | no fixed target. While in profit, hold as long as the 5-minute trend is with the lot; sell when the MACD histogram turns and RSI rolls over against it | Operator's idea. For: 4 of 9 `long_term` winners later bid 80% or more above the sale. Against: the Donchian trend shadow sold two large winners early (n=4) |
| `x_giveback` | no fixed target. Sell after the gain falls back by a share of its peak | The give-back shadow sold C390 at +$25 (real +$395) and C410 at +$15 (real +$325), n=3. "+15% then trail" was worse in 3 of 4 replay sets |
| `x_combined` | sell when two of these agree: trend turned, give-back past its share, decay cost above the remaining expected move | Not measured |
| `x_tp20` | fixed +20% | Better in 4 of 4 replay sets, n=54-88 |

  **Scope (operator, 16 Nov, late):** the exit feature record and all exit variants
  apply to every shadow variant: `opening_drive`, `macd_rsi`, every `signal_desk` tag,
  and the shadow copies of `long_term`. Paper `long_term` is left out for now: its exit
  stays the fixed +15% / -20% until a shadow exit passes the bar (D1) and the operator
  promotes it.
  Every exit variant keeps a protective stop (the strategy's live stop) and the event
  and expiry rules. Whether an exit with no stop is also tested is decision D11.
  Earlier repo research is a warning, not a verdict: on 2,014 sessions reversal exits were
  worse than a plain hold, and no exit design made money on the opening-drive lots
  (CLAUDE.md, PROFIT-TURN, 13 Oct). Those were 1-hour trades; `long_term` holds longer.
- **More entry rules (operator, 16 Nov: "can't we write more rules for the strategy so
  that it does more trades?").** Yes, in shadow, each as a named variant. Added:

| Variant | Entry rule | Expected count | Evidence |
|---|---|---|---|
| `macd_rsi@rsi35` | RSI 35/65 with the turn kept | 5.8 a week (n=38 in 33 days) | +1.6 bp at 30 min; weak |
| `macd_rsi@rsi40` | RSI 40/60 with the turn kept | 9.4 a week (n=62) | +0.2 bp at 30 min, -23 bp at 60 min in the first replay; kept to measure, expected to lose |
| `long_term@nocap` | `long_term@base` without its own R20/R21 caps: one virtual lot per signal minute, deduplicated by contract | many | none; measures the raw signal |
| `clock@0946c` | buy a call at 09:46 ET, as the Lab book `K0946_call` | 1 a day | Lab: +$477.76, n=18, the only positive Lab idea; the Lab copy is starved by the chain |
| `signal_desk@<tag>` | already listed: every reading at any strength | the largest source | 632 readings in 10 sessions |

  Limits, stated so no one is surprised: (1) the main reason for few trades is not a lack
  of rules: signals already fire hundreds of times; they are not recorded (G1-G4) and the
  chain is missing (G11). (2) Looser rules measured worse in replay (RSI 40/60). (3) Every
  extra variant enters the multiple-testing family of decision J, which raises the bar
  for all variants. (4) At most 20 non-base variants run at once (decision O).
- "Enter whenever an opportunity is found" is what the recorder does for shadow: it
  applies no budget, cool-off, confidence gate or fire cap (WP-V). Paper entries stay
  under the real risk rules.
- "MACD as a signal" (operator, 16 Nov) is `signal_desk@macd_cross`: the MACD cross tag
  recorded at any strength. A separate `macd_cross_x` variant would be the same rule,
  because the floor changes only the strength (`lab_signals.py:303-318`).
- Not included: "first hour only" and "move cap 2%" (both flip sign in the second replay).
- New switch `shadow_variants_enabled`: default on for paper profile, pinned off for
  prod, rollback row, boot line.
- Tests (named after the mistake): no row when the snapshot fails the test of section 4a item 1;
  no row without an ask and bid; no object from the module reaches `result.orders` or
  the candidate list; the module creates no `OrderIntent`; two-direction import closure;
  the module writes no paper table or file; with the switch on and off, orders, exits
  and `long_term` records are identical on recorded cycles; for `@base`, the direction
  equals the live proposal on recorded cycles, and the picked contract equals it on
  cycles where paper holds nothing, nothing is cooled off and the offered price is the
  ask (the allow/refuse difference is counted and reported, not asserted equal); open lots survive a restart;
  no exit is modelled inside a restart gap.

### 4a. WP-V technical specification (from review 3; line numbers approximate)

1. **This cycle's chain.** Accept a snapshot only when all hold: `result.market_open`;
   `result.chain_contracts > 0` (`engine.py:1781`; it is 0 when the fetch raised);
   `result.at <= snapshot.ingest_ts <= result.at + 60 s` (`ingest_ts` is the wall clock at
   receipt, `data/webull_chain.py:1866`). Per contract also require
   `snapshot.quote_age_for(quote, unstamped_scope="whole_book") <= 30 s`, because
   warm-cache rows ride in a fresh book. Do not use `book_captured_at`: it is the vendor
   quote time and is normally before the cycle start.
2. **Market view.** `dashboard.market_view` is this cycle's only when the proposer or the
   Lab ran. The hook builds its own view with `build_view` when `view.snapshot is not
   snapshot`. It never calls `publish_view` (that mutates state the Lab reads,
   `app.py:2733`). Every reading returns `None` when `view.accuracy.is_tradeable` is false
   (score under 0.60). So the capability level is not applied, but the data-accuracy
   score still is.
3. **Readings.**
   - `read_drive` (`shadow_learning/compute/opening_drive.py:1157`): call with
     `drive_log=None` or a module-owned log built from the variant's virtual lots. Never
     pass the real `opening_drive_log`; never call `drive_log.record`,
     `bar_stage.observe_drive`, `begin_cycle` or `refresh`. Inputs: `venue_is_remote` from
     `dashboard.venue_status.remote`; series and chart from `bar_stage.drive_input` and
     `chart_input` (`app.py:6353-6359`). Not verified: side effects of those two calls.
   - `evaluate_bars(one_minute, profile, now)` (`shadow_learning/compute/macd_rsi.py:553`)
     is pure. Never read or write the `MacdRsiRuntime`.
   - `reading_for(view, signal, ...)` (`shadow_learning/research/lab_signals.py:533`)
     returns direction and strength with no proposer.
   - `read_direction` (`paper_trading/compute/long_term.py:253`).
4. **Contract pick.**
   - `select_contract` (`compute/contract_selection.py:752`): `held` = the variant's own
     virtual lots; `cooled_off=None`; `offered=None`; `budget=lab_budget(config)`;
     `float_in_force=None`. For `macd_rsi`: filter the book by `min_dte` first and wrap
     the decision in a `DriveReading` (`app.py:7130-7133`).
   - `pick_contract` (`paper_trading/compute/long_term.py:397`): `held` = virtual lots only.
   - `signal_desk`: reuse the first half of `_best_intent` (`signal_desk.py:451-470`:
     side filter, `passes_cost_gate`, `rank_contracts`, `view.quote`) to return a quote.
     The hook builds the candidate rows (`_candidate_universe`, `app.py:7992`) and passes
     them in. Use `act_threshold=0` and `chart_cap=1.0`.
5. **Exit inputs for a virtual lot.** `should_exit` (`risk/exits.py:2096`) and
   `long_term_exits.decide` (`paper_trading/risk/long_term_exits.py:121`) take scalars, so
   a lot needs no portfolio. Their inputs today come from engine privates; the module
   supplies them as follows:

| Input | Source in the module |
|---|---|
| exit rules | `dashboard.exit_rules` through `event_aware_rules` and `profit_target_rules` |
| give-back state | the module's own persisted `ArmState` and peak per lot, through `giveback_step`. Blind after a restart; say so on the row |
| trend and MACD/RSI verdicts | computed by the module from the bars with the same pure functions the engine uses; if one cannot be computed outside the engine, that rung is omitted and the variant row names the omitted rung |
| next event date | `next_scheduled(now, TSLA_SCHEDULE)`. Never from `long_term_context` (it is `None` with no real lot, which would skip the event flatten) |

6. **Bid for a virtual lot.** From this cycle's snapshot row: `mark` = mid;
   `sellable = sellable_mark(mark, quote)`; `printed_bid = quote.bid`; age as in item 1.
   This matches `engine.py:4514-4541`. `Engine.marks()` covers held contracts only and is
   not used. A contract missing from the book gives no exit check; it is counted, not
   modelled. Known bias: a multi-week `long_term` lot drifts out of the fetched band, so a
   virtual stop is blind more often than a real one.

### WP-L — Learning loop: replay, try, learn from mistakes (operator, 16 Nov: "can we do something like a backtesting where it learns, it tries, it learns from its mistakes")

Evidence of what exists (checked 17 Nov, 00:2x ET):
- `src/tbot/research/backtest.py` (322 lines): a snapshot-driven option backtester that
  raises `LookAheadError` on a signal that reads the future.
- `intraday_exit_replay.py` (2,296 lines) and `option_book_replay.py` (2,683 lines):
  replay exit rules minute by minute on the option quotes this bot recorded.
- `trials.py`: a permanent count of every configuration tried, with the deflated
  Sharpe test. `readiness.py`: the eight-condition gate.
- `research_daily.py`: one command after the close that runs research tools.
- 12 replay scripts in `scripts/`. No module in `src/tbot` outside `research/` calls any
  of these; they are run by hand.
- Recorded data: option book 45 days (16 Sep - 16 Nov), about 12 with a price every
  minute; 86 bar files. `option_backtest.py` uses modelled prices; it is not used here.

The loop, run each night after the close, off the trading path:
1. **Replay.** For every shadow variant and every exit variant, replay all recorded days
   with the existing backtester: real ask in, real bid out, fees, no fill on a stale
   quote, signal on a bar's close and fill on the next.
2. **Try.** For each variant, try a small, pre-declared grid of changes (for example RSI
   band, target, stop, give-back share). Every configuration tried is written to the
   trial registry before its result is read.
3. **Learn from mistakes.** For every losing virtual or replayed trade, compare its exit
   feature values with the winners of the same variant. Code, never a model, finds the
   values that separate them and computes a candidate rule change.
4. **Walk forward.** A change counts only if it improves the result on days it was not
   fitted on (fit on older days, test on the newest unseen days, then roll forward).
5. **Propose, do not apply.** A change that passes step 4 becomes a new shadow variant
   (at most 20 run at once, decision O). It then competes live against `@base`. Losing
   variants are retired. Nothing reaches paper without D1 and the operator.
6. **Report.** A nightly table: variants tried, out-of-sample result, new variants
   proposed, variants retired, and the trial count.

Guards (CLAUDE.md section 5): point-in-time only; recorded quotes only, never mixed with
modelled ones; degraded windows excluded; a nudge moves part way toward the evidence (the
tuner's one-third rule), not all the way; under 30 independent trades is "insufficient";
the deflated Sharpe test over the full trial count.

Known limit: 45 recorded days, about 12 complete, is a small sample. A loop that tries
many changes on it will find changes that look good by chance. The walk-forward step and
the trial count are what stop that, and early on they will reject almost everything.
The sample grows by one day each session, faster with the chain repair.

### WP-X — Exit-rule grade
- For closed lots the module already holds the modelled exit. WP-X adds the offline
  replay of the same exit rule over the recorded option quotes, point-in-time, for
  entries the live module missed, and labels every such result "modelled".
- A cycle with no quote gives no fill. Report how many exit checks had no quote.

### WP-S — Variant statistics and visibility (read-only, no new control)
- **Profit is the main measure.** Per variant and per exit: total net dollars, average net
  per trade, win rate, average win and average loss, profit factor, worst trade, largest
  drawdown, and the cost split (spread, fees, decay). Also: independent trades, comparison with its `@base`
  on the same days, the Sidak correction (decision J), the 30-trade floor.
- `signal_reading` direction shares beside each signal (G9). No learner acts on them.
- A dashboard table of variants and a "why no trade" line per strategy per day (quiet,
  refused by rule X, no data).
- `signal_desk`: store the reason per tag when there is no direction ("no view",
  "unclear", "off"), written only when the state changes. Today this exists only as a
  DEBUG string, so nobody can see why four signals are silent.
- A nightly summary after the close: per variant, virtual trades today, net, the
  zero-trade reason, what the learning loop added or retired, and data health. Shown on
  the dashboard; delivered to the operator if a delivery channel is approved.
- A silent-failure list: every source that has failed for more than one trading day
  (today: `globe_newswire` 403 since 9 Oct, Pyth 403 since 28 Sep, logged at INFO only).
- The small items in G34 that are not paper-side.

### WP-R — Repairs to broken shadow parts
- Call `_safe_to_open_structure` in `Application._run_vrp_shadow` (G27).
- Daily review: use the paid panel when the free router is empty (G32). This spends
  money and needs a dated CLAUDE.md section 3 entry and a ceiling.
- Investigate G8 (which lessons are stamped impaired and why). Investigation only.
- Wire or remove the dead modules (G33). Each item is checked for a paper-path effect
  before it is touched.

### WP-C — Chain fetch (paper path; needs D2)
- Step 0 (read-only): look for a local cause of the slower requests first. One lead,
  not tested: the held-position watch made 102 option requests in session on 16 Nov and
  none on 13 Nov. If the bot itself adds requests or load, the repair may be smaller.
- Step 1 is a build: `scripts/measure_webull_chain.py` has no concurrency option
  (arguments at `:608-619`). Add one, outside market hours.
- Step 2 is a measured run. The script is a second caller on the same `app_key`, and the
  limit has no margin (60 of 60). A 429 opens the breaker for 900 s and leaves open lots
  unpriced. So: operator authorisation that names this risk; run only while flat, or
  with the combined request count held under 60 a minute.
- Step 3, only if step 2 is clean: 3 workers and one retry of a timed-out batch in
  `_ask` (`webull_chain.py:2293-2340`). `BUDGET_S` and the 90% rule stay.
- Modelled recovery: 92-95% of refused cycles (a model from log lines).
- Not verified: SDK thread safety; a vendor burst limit.

### WP-P — Other paper-side items (each needs its own approval)
- Record the give-back and trend shadows for every open `long_term` lot (G23e). This
  edits the `long_term` branch of the engine's exit pass (`engine.py:1585-1588`).
- `globe_newswire`: necessary, not sufficient, for L4; L4 doubles paper size.
- Spot second source (G15). Deliveries date (G18).
- The engine sends an order for a strategy tag it does not know (decision C).
- Keep the partial option book of a refused chain cycle as research data only (marked
  partial, never traded on). Today about 180 priced contracts per refused cycle are
  discarded; the learning loop (WP-L) would gain far more days. This edits the chain
  module, so it needs approval with WP-C.
- Turn on log rotation (`TBOT_LOG_ROTATION_DIR`): built and tested, never set. Operator
  opt-in; one environment line.

## 5. What WP-V can record

Without the chain repair, measured ceiling for 10-16 Nov (5 sessions; cycles with a
chain and a firing signal):

| Strategy | Cycles | Meaning |
|---|---|---|
| `opening_drive` | 75 (5, 28, 31, 2, 9) | about 1-3 virtual lots a day |
| `macd_rsi` | 0 of 3 signals | cannot reach 30 without WP-C |
| `signal_desk` | 13 (7, 5, 0, 0, 1) | cannot reach 30 in a useful time without WP-C |
| `long_term` | not measured | — |

With the chain repair the research estimated: `opening_drive` about 9 independent lots a
week (3.5 weeks to 30); `macd_rsi` 3.0 a week, 6.4 with `@3bar` (10 and 5 weeks);
`long_term` 3.6 a week at one a day (8 weeks). These are estimates from 18-36 recorded days.

## 6. Decisions for the operator

| # | Decision | Options and default |
|---|---|---|
| D1 | The bar to move from shadow to paper | Proposed: 30 independent trades, 15 trading days, positive after the correction of decision J, better than `@base`. The coded, unused bar is 30 trades, 5 days, 80% wins; `long_term` has 75%. |
| D2 | Chain repair (WP-C) | Authorise step 1 and step 2 with the 429 risk named, then decide on step 3. Default: nothing is done. |
| D3 | Use a chain from an earlier cycle for shadow | Default no. |
| D4 | `opening_drive` | Keep `@base` and test `@put1`, or stop testing it. |
| D5 | News for shadow | Default: stays off. |
| D6 | 06:00 restart with open `long_term` lots | Keep, or add a check. Also decides how a merge goes live while lots are open. |
| D7 | Apply button | WP-G blocks it until a variant passes. Or leave it. |
| D8 | Virtual results and shadow confidence | Default: no. Not built. |
| D9 | `long_term` is weaker than its ledger shows (G23a, G23b) | Default: paper is unchanged and `long_term@base` is measured. |
| D10 | Exclude rows by capability level | Default: no; level is stored and shown (decision H). |
| D11 | Test an exit variant with no protective stop | Default: no. Replay showed a no-stop lot can fall 96%. |
| D12 | `opening_drive` earn-back | Its window never rolls; it needs 313 wins in a row. Options: reset its window on purpose (a parameter-version change), or leave it locked and judge it by its shadow variants only. Default: leave it locked. |
| D13 | Nightly summary delivery | Dashboard only, or also a message to the operator. Default: dashboard only. |

Operator reply, 16 Nov about 23:45 ET, to "Which of D1, D2, D7 and D9 do you agree with?":
"yes all done?". Read as agreement with the four recommendations. Not yet confirmed by
the operator in plain words. D2 carries a named risk (a rate-limit error leaves open
positions unpriced for 15 minutes), so no step of WP-C starts before an explicit yes.
No build of any package has started.

## 7. Rules for any agent that builds from this plan

1. Read `CLAUDE.md` first. Its rules win over this plan.
2. Do not change `long_term`'s code, settings, exits, risk rules, order path, the
   engine, or the chain fetch. The only exceptions are approved WP-C and WP-P items.
3. The variant module never builds an order intent, never enters `Engine.tick`'s
   candidate loop, and a variant id is never used as `meta["strategy"]`.
4. A virtual trade needs a real ask and bid from this cycle's chain, proved by the
   snapshot's own capture stamp.
5. Each package adds a test that proves it cannot reach the order path, and a
   differential test where it adds a hook near the engine.
6. Each new switch needs: a dated CLAUDE.md entry with the operator's words, a paper-only
   pin (`*_PINNED` in `enforce_profile`), a rollback row, bounds in both doors, a boot
   line, and a "not claimed" statement.
7. Build in a worktree. File-disjoint groups; `app.py` belongs to one group at a time.
   Tests first. `ruff check` and the full suite must pass. Run tests from a path with no
   colon and print `tbot.__file__`. Do not pass `-q` to pytest.
8. No build, review or merge from 09:30 to 16:00 ET on a trading day without a named
   authorisation from the operator.
9. Adversarial review and an independent verifier before any merge. No merge and no
   restart without the operator's approval.
10. Under 30 independent trades is "insufficient", not a finding.

## 8. Not verified

- Why Webull requests are slower in session since 10 Nov.
- The recovery figures for the chain repair (a model from log lines).
- All replay figures (G19-G23a, G23g): produced once, not re-derived by a reviewer.
- The 945 and 632 signal counts (G2, G3).
- Which lessons belong to `long_term` among the impaired ones (G8).
- The 0.261 ceiling of the Lab MACD signal (from a repo note).
- When the tier settings rows were written. The host time zone of the 06:00 restart.
- Whether `long_term` quantity is scaled by the level's size multiplier.
- Side effects of `bar_stage.drive_input` and `chart_input`.
- The full bodies of `read_direction`, `pick_contract` and `should_exit` were not read by
  a reviewer; signatures and docstrings were.
- `@tp20` and `@cap3` replay figures come from the fifth report's table, not from section 2.
- Whether the `macd_rsi` "L2" outcomes were all caused by the missing chain.
- Webull SDK thread safety.
- G31-G33 were not re-checked by a reviewer.
- The `long_term` replay omits rules R2, R7, R9, R14, R15 (40 against 14 entries on
  4-16 Nov).
- Holds beyond about 13 days and behaviour through an earnings date cannot be measured
  from recorded data.

## 9. Review 1 findings and where each was applied

| Finding | Applied in |
|---|---|
| 1 Unknown tags are sent to the venue | Decision C, rule 3, WP-V tests, WP-P |
| 2 Degraded rows and section 5 | Decision H (corrected by review 2), D10 |
| 3 `globe_newswire` and L4 | G12, WP-P |
| 4 Stager is not gate-free | WP-V step 3 |
| 5 Variant rows overwrite each other | Decision D |
| 6 Duplicate of `parameter_candidates` | Reversed by review 2, finding 2: decision A |
| 7 Build order | Section 4, section 5 |
| 8 Old snapshot | Decision G, D3 |
| 9 Lot definition | WP-V lot rules |
| 10 Engine early return | WP-V hook, differential test |
| 11 CLAUDE.md requirements | Rules 6-9, WP-G |
| 12 Floors | Decision I |
| 13 Readers of new tags | Decision D |
| 14 Number errors | Section 2 |
| 15 G28 check list | G28 |

## 10. Review 2 findings and where each was applied

| Finding | Applied in |
|---|---|
| 1 Decision G not enforced by `last_snapshot` | Decision G, WP-V step 1 and test |
| 2 `parameter_candidates` is the wrong base | Decision A |
| 3 Boundary test was misread (it passes) | Decision F |
| 4 "Degraded" is not level-based | Decision H, D10 |
| 5 `@base` cannot copy live decisions | Decisions E and L, WP-V test |
| 6 The chain measurement is a build and a rate risk | WP-C steps 1-2, D2 |
| 7 Pickers, intents, hook location, recomputed readings | Decisions C and M, WP-V hook |
| 8 Unknown tag behaviour confirmed | Decision C |
| 9 Quantify "will record little" | Section 5 |
| 10 Sidak function is private; variant count | Decision J |
| 11 G23e edits the engine | Moved to WP-P; rule 2 |
| 12 `macd_cross@base` undefined | Variant table: `signal_desk@macd_cross_x` |
| 13 `@base` had two writers | Recorder and variants merged into WP-V |
| 14 Restart and open lots | WP-V lot rules, D6 |
| 15 Order of work | WP-G first; WP-V in parallel with D2 |

## 11a. Operator questions and answers (16 Nov) — kept so the plan holds everything discussed

| Question | Answer recorded |
|---|---|
| Is the plan "add long_term to shadow" and "tweak shadow parameters"? | Yes to both, as named variants beside an unchanged `@base` copy. There is a third part that must come first: make shadow record virtual trades at all, and grade them by the real exit rules. |
| What goes outside shadow? | Three things, each needing separate approval: the chain fetch repair (WP-C), the promotion gate (WP-G; it only restricts changes to paper), and the paper-side repairs (WP-P). |
| Will this enhance the application? | It builds the means to test changes safely. It does not promise profit. Some variants will fail in shadow; that is the system working. |
| Will it work tomorrow? | No. Nothing is built. After the build, the first day shows virtual trades being recorded, not proof that a strategy is good. Evidence needs weeks (section 5). |
| What is paper, shadow and common? | Paper: no change to `long_term`; a gate on changes to it. Shadow: recorder, real-exit grade, variants, statistics. Common (needs approval): chain fetch, dead news source, spot source, calendar date, daily review, read-only dashboard views. |
| Is `long_term` doing well because it rides the trend? | No (G23h). It sells at the first fresh price at or above +15%. The larger wins came from overnight gaps, stale quotes and fast moves. Riding the trend is now a shadow variant (`long_term@trendhold`). |
| Why not use the 30-trade rule now? | The shadow strategies record nothing, so the first task is to make them record. The 30-trade floor still applies before any promotion. |
| Should it sell at a fixed 15% or 20%? | Operator: no; enter when there is an opportunity, exit intelligently from all the values (rule 8). Plan: an exit feature record plus exit variants compared on the same entries (WP-V). No evidence yet says which exit is best; earlier research found trend exits worse than a plain hold on 1-hour trades. |
| From tomorrow, will I see real trades from this? | No. Shadow trades are virtual: no order is sent. Real paper trades still come only from `long_term`, unchanged. And nothing is built yet, so tomorrow looks like today. Once WP-V and WP-S are built and approved, virtual trades appear in a dashboard table, each with its entry, its exit under every exit variant, and its result. |
| Once implemented, will I see trades? | Yes, virtual trades for every shadow variant, in a read-only dashboard table: entry time, contract, entry price (the real ask), the reason a real order would not have happened, the result under each exit variant, and totals per variant. No order is sent. How many depends on the chain (section 5): without the repair about 1-3 a day for `opening_drive`, a few a week for `signal_desk`, none for `macd_rsi`; with it about 9 a week for `opening_drive` and 3-6 a week for `macd_rsi`. Real paper trades still come only from `long_term` until a variant is promoted. |
| Are the rate numbers money-making trades? | No. They count how many virtual trades would be recorded, good or bad. Evidence on quality: `opening_drive` lost in every slice (63 real, -$758); `macd_rsi` is about +13 bp on the stock, smaller than the option spread, option P&L not measured; `long_term@base` about break-even on full-coverage days. Many virtual trades are expected to lose. The purpose is to measure which variants and exits make money. |
| How much does it make virtually? Profit matters for learning. | Agreed: profit is the main measure. Every virtual trade is charged like a real one (real ask in, real bid out, fees, no fill on a stale price), and each variant and each exit shows total net, average per trade, win rate, profit factor, worst trade and drawdown. The promotion bar (D1) is profit-based. How much any variant will make cannot be known before it runs; the evidence so far says most will lose or break even. |
| Can't we write more rules so it does more trades? | Yes, in shadow, as variants: `macd_rsi@rsi35`, `macd_rsi@rsi40`, `long_term@nocap`, `clock@0946c`, plus every `signal_desk` reading. But the main cause of few trades is unrecorded signals and the missing chain, not too few rules; looser rules measured worse; and each extra variant makes the bar stricter for all (decisions J and O). |
| Can it backtest, try, and learn from its mistakes? | Yes, as WP-L: each night it replays every variant on recorded data, tries a small grid of changes, compares losing trades with winning ones to find a rule change, keeps only changes that work on unseen days, and adds them as new shadow variants. Built from tools already in the repo (backtester, replays, trial registry). Limit: 45 recorded days, about 12 complete; early on it will reject most changes. |
| Standing instructions | Paper trading is never changed directly. Shadow first, then promote. No implementation until the operator approves the plan. Research with evidence, not memory. Everything discussed goes into this file. |

## 11b. Overview given to the operator (16 Nov, late): gaps, effect, before and after

| Area | Gap (ids) | Effect on the application today | After the plan |
|---|---|---|---|
| Recording | Virtual trades depend on the real-order path (G1-G5) | Shadow signals fire and the learner gets 0 usable trades | Each signal with a real price from this cycle writes a virtual trade |
| Grading | Grade is "price after 1-2 hours" (G6) | Shadow results do not match what the strategy would do | Graded by the strategy's real exit rules |
| Learning | Frozen confidence, unused direction data, tuner never started (G7-G10) | Nothing improves by itself | Variant statistics exist; the learner has input |
| Data | Chain missing 80-90% of the session; never above level 3; one spot source; news off (G11-G18) | Few entries; exits blind 62% of the time; half size | Only if the chain repair is approved |
| Strategies | `opening_drive` loses; `macd_rsi` rare; `signal_desk` capped; `long_term` profit partly from gaps and stale prices (G19-G27) | One strategy trades; its record flatters it | Each idea tested as a variant beside an unchanged copy |
| Boundary | Apply button and tier change need no shadow test; one tier per strategy (G28-G30) | Paper can be changed with no evidence | A paper change needs a passing variant |
| Operations | Restart with open lots unchecked; AI review produces nothing; dead collectors (G31-G34) | Silent failures | Repaired or listed for a decision |

## 11c. Items carried over from `docs/audit/PLAN-2026-11-16-fixes-and-enhancements.md`

That earlier plan is superseded by this one. Each of its items:

| Earlier item | Where it is now |
|---|---|
| CLAUDE.md entry for Sell / Apply / Reject | WP-G |
| Log rotation never turned on | WP-P |
| `verify_ui.py` does not open the `trust-detail` accordion | G34, WP-S |
| VRP shadow gate not called | G27, WP-R |
| No credential-source boot line | G34, WP-S |
| Chain outage | G11, WP-C |
| `signal_desk` pooled grading | Solved by one variant per tag (WP-V) |
| Daily review paid fallback | G32, WP-R |
| "Why no trade" console view | WP-S |
| Automated daily report | WP-S nightly summary, D13 |
| Dead modules | G33, WP-R |
| Record `signal_desk` "unclear" reasons | WP-S |
| `opening_drive` chart check: record or veto | `opening_drive@veto` (WP-V) |
| `opening_drive` earn-back is a dead end | G20, D12 |
| `long_term`'s own "why" not on the dashboard | Not addressed; needs a stable join key first |
| Full suite result | Closed: exit code 0 on 16 Nov |
| No threshold change justified | Still true; changes are tested as variants |
| Empty candidate table | Closed: no proposal ever reached `proposed` |
| `long_term_take_profit_fraction` tuning now possible | WP-L (the learning loop tunes variants) |
| Two stale `strategy_space` proposal rows | G34, WP-S |
| `opening_drive_move_threshold` blocked: winners lack `od_move` | WP-L input check; not addressed separately |

## 10a. Review 3 findings and where each was applied

| Finding | Applied in |
|---|---|
| 1 Wrong stamp for "this cycle" | Decision G, section 4a item 1 |
| 2 Market view not current at L2 | Decision M, 4a item 2 |
| 3 `read_drive` and the real fire log | 4a item 3 |
| 4 Picker arguments | 4a item 4, WP-V test wording |
| 5 Exit inputs for a virtual lot | 4a item 5 |
| 6 Bid source; `marks()` | 4a item 6, section 8 |
| 7 `signal_desk` picker rows | 4a item 4 |
| 8 Duplicate MACD variant; family count; two grades | Variant table, decision J |
| 9 WP-G tests and insertion point | WP-G |
| 10 Time budget; paid panel; dead modules | WP-V, WP-R |
| 11 Consistency items | Decisions C and N, lot rules, "gaps not addressed", section 8 |

## 11. Change log

Correction (17 Nov 2026): the times below were not read from the clock when they were
written (the clock read 22:43 ET after several of them), so they are replaced by
"16 Nov, evening" in the order the work happened. This plan is superseded by
`docs/LEARNING-LOOP-PLAN-2026-11-16.md` where the two differ.

| Time (ET) | Change |
|---|---|
| 16 Nov, evening | Draft 1 created. |
| 16 Nov, evening | Draft 2: gap register, design, work packages, decisions. |
| 16 Nov, evening | Draft 3: fifth report added. |
| 16 Nov, evening | Review 1: NOT READY, 15 findings. Draft 4 applies them. |
| 16 Nov, evening | Review 2: READY AFTER FIXES, 15 findings, 6 blocking. Draft 5 applies them. Confirmation check pending. **Not yet reviewed.** |
| 16 Nov, evening | Added G23h (trend question checked), variant `long_term@trendhold`, and section 11a (questions and answers). |
| 16 Nov, evening | Added operator rule 8 (intelligent exit), the exit feature record, exit variants, D11, section 11b. |
| 16 Nov, evening | Exit variants scoped to all shadow variants; paper `long_term` exit unchanged for now. Q&A on "real trades tomorrow" added. |
| 16 Nov, evening | Added entry-rule variants, decision O, profit accounting, and WP-L (learning loop). |
| 16 Nov, evening | Added contents, WP-0, `opening_drive@veto`, `signal_desk` reason record, nightly summary, silent-failure list, WP-C step 0 lead, partial-book recording and log rotation (WP-P), D12, D13, section 11c (earlier plan mapped). Waiting for operator questions. |
| 16 Nov, evening | Review 3: NOT READY, 11 findings on build detail. Draft 6 applies them (section 4a, 10a). Three reviews done; all 41 findings applied. The facts in section 2 were confirmed by reviews 1 and 2. The build detail in section 4a has not been re-checked after this edit; the builder's first task is to confirm each item of 4a against the code before writing tests. |
