# Gap audit D: shadow strategies and learning parts (Thu 19 Nov 2026)

Written from 15:45 ET (read from `date`) to 16:20 ET. Read-only. No file, setting or process was changed.
This file is the only file written. Late results (16:00 to 16:20 ET) are in section 7.

Method: SQLite opened as `file:...?mode=ro` with `PRAGMA query_only=ON` (`~/.trading-bot/tbot.sqlite3`, `llm.sqlite3`,
`llm_daily_review_paid.sqlite3`, `llm_council_quota.sqlite3`). GET calls to `http://127.0.0.1:8787/api/...`. Code read with
grep and sed. One NTP query (`sntp time.apple.com`) to check the host clock. No credential file read. No model, broker or
market-data call. No pytest.

Labels: **M** = Measured (query or file shown). **I** = Inferred (reasoned from M facts). **O** = Opinion. A number after
I or O is my credence. Under 30 independent trades a result is "insufficient". Under 10 it is "noisy" (CLAUDE.md section 5).

"Independent" means the repo's own `independent_rows` sweep (non-overlapping `[cycle_at, resolve_after]` windows, earliest end
first). I re-implemented it in a scratch script on the `shadow_prediction` rows. Raw row sums are **not** evidence: a row
repeats the same contract every minute.

---

## 0. Answer in short

| Part | Produces anything today (19 Nov)? |
|---|---|
| `opening_drive` own trades | No. 0 own rows since 29 Oct. |
| `opening_drive` what-if rows (`opening_drive_confidence_refused`) | **Yes.** 260 rows today, 6 independent windows, 4 wins, net -$9 (independent). Ran all day. |
| `signal_desk` own trades | No. 0 readings reached the 0.33 bar. |
| `signal_desk` what-if rows (`*_below_bar`) | **Yes.** 110 rows today (4 signal names). 6 + 4 + 3 + 1 independent windows. |
| `signal_desk` signals `conviction`, `momentum`, `negative_gamma` | **No.** 0 readings since 12 Nov. |
| `macd_rsi` | **No trade, no row.** 4 call signals today. 3 "no contract", 1 "blocked (L3)". |
| Parameter tuner | Ran 18 Nov and **19 Nov 16:01** ("10 key(s) checked, 0 proposal(s), 10 insufficient"). 0 "proposed" ever. |
| Candidate test (`strategy_parameter_candidate`) | **0 rows ever.** |
| Shadow auto-promotion | Ran 18 and 19 Nov. 0 promotions ever. |
| Drive earn-back | Ran 18 and 19 Nov (16:01:15: "not yet eligible"). Reads a frozen real record (107 trades, 21.5% wins, last trade 29 Oct). The same numbers two days running. |
| Nightly rule loop | **Never ran.** No LaunchAgent, no `rule_loop.sqlite3`. 8 rules registered at 06:19 today, none judged. |
| LLM council | Ran 19 Nov 00:01, status "ok". Wrote **no board** (nothing to review). Paid ledger file is 0 bytes. |
| Daily LLM review | Failed 16, 17, 18 Nov. **Ran at 16:15:14 ET today and succeeded** (state `ok`, attempt 1, by 16:18:55): the paid fallback answered. But 38 of 68 paid calls were EMPTY (section 7). |
| End-of-day review script | Not scheduled. First real run is tonight (by hand). `docs/research/eod/` holds one by-hand file (18 Nov). |

Top 5 gaps (one line each):

1. **D1** Both automatic learners are inert by construction: they read own trades (0 since 29 Oct) and cannot see the what-if rows, the only fresh shadow evidence.
2. **D2** The nightly rule loop never ran (no LaunchAgent), so the 8 registered rules and every control are unjudged.
3. **D3** `macd_rsi` fires more now (5 signals in 2 sessions against 2 in the 4 sessions before) but every signal dies at "no contract" (friction $5 to $10 against $3.00), so it yields no option-priced evidence.
4. **D4** Jev's pinned DRIVE call is closed by a sticky `CLOCK_SKEW` pause every session since 13 Nov, while the host clock is 0.6 s from NTP.
5. **D5** The daily LLM review works again (first success since 9 Nov, 16:15 to 16:19 ET today), but 38 of its 68 paid calls came back EMPTY, every one cut off at `max_tokens`, and it cannot see the desk's 110 what-if rows.

Top 5 enhancements (one line each, best evidence first):

1. **D8** Grade what-if rows through the live exit ladder (take-profit, stop, flatten) as a second column: a rough replay flips the win/loss sign of 153 of 470 rows (M).
2. **D1/D6** Let the review and the earn-back readiness read independent what-if windows, labelled counterfactual (shadow only).
3. **D5** Fix the daily review's token cap: 38 of 38 EMPTY replies ended at `max_tokens`, 0 of 22 under it; skip the funnel question when the count is 0.
4. **D7** Add a record-only what-if row for a `macd_rsi` signal that has no contract (shadow only; dead family, so it measures and tunes nothing).
5. **D2** The operator installs the rule-loop LaunchAgent and an end-of-day review job (his action; the commands exist).

Next in line: **D4** (stop a slow reply closing Jev's gate for the day), **D14** (stop the free advisory spending 64 requests a day for 0 majorities), **D9** (silence alarm per shadow signal).

---

## 1. Per-strategy table (`shadow_prediction`, 12 Nov to 19 Nov)

Query (M): `select market_date, signal, count(*), sum(resolved), wins, losses, mean, median, refusing rule from shadow_prediction
where market_date >= '2026-11-12' group by 1, 2`, plus the independent sweep in a scratch script.

### 1.1 What rows each signal wrote per day

| Date | `opening_drive_confidence_refused` | `mean_reversion_below_bar` | `mean_reversion_inverted_below_bar` | `macd_cross_below_bar` | `macd_cross_inverted_below_bar` | `macd_rsi` (own) |
|---|---|---|---|---|---|---|
| 12 Nov | 31 | 0 | 0 | 0 | 0 | 0 |
| 13 Nov | 2 | 0 | 0 | 0 | 0 | 0 |
| 16 Nov | 9 | 0 | 0 | 0 | 0 | 0 |
| 17 Nov | 2 | 0 | 0 | 0 | 0 | 0 |
| 18 Nov | 100 (capped 14:09) | 0 | 0 | 0 | 0 | 1 (refused by R7) |
| 19 Nov | **260** (14:32 to 20:29 UTC, all day) | **91** | **15** | **3** | **1** | 0 |

The `*_below_bar` rows began on 19 Nov (item 19 went live with the 18/19 Nov restart). The drive cap moved from 100 to 400 rows a
day (`shadow_confidence_refusal_max_rows_per_day` 400 in `config_cache.json`), and the drive record now runs all day (M: rows in
every UTC hour 14 to 20 on 19 Nov).

### 1.2 Results today and over the period (graded rows only)

| Signal | Rows | Wins / losses | Mean $ (raw) | Median $ (raw) | Independent windows | Indep. wins | Indep. net $ | Verdict |
|---|---|---|---|---|---|---|---|---|
| `opening_drive_confidence_refused`, 19 Nov | 259 graded of 260 | 156 / 103 | +22.40 | +7.0 | 6 | 4 | -9 | noisy (n=6) |
| same, 18 Nov | 100 | 8 / 92 | -22.37 | -21.5 | 5 | 0 | -112 | noisy |
| same, 12 Nov | 31 | 12 / 19 | +95.35 | -14.0 | 4 | 1 | -57 | noisy; raw mean is outlier-driven |
| same, 12 to 19 Nov | 401 | 178 / 223 | +16.01 | -3.0 | **20** | **6** | **-211** | insufficient (n=20 of 30) |
| `mean_reversion_below_bar`, 19 Nov | 91 | 11 / 80 | -35.20 | -25.0 | 6 | 1 | -170 | noisy |
| `mean_reversion_inverted_below_bar`, 19 Nov | 15 | 13 / 2 | +41.93 | +43.0 | 4 | 2 | -73 | noisy |
| `macd_cross_below_bar`, 19 Nov | 3 | 1 / 2 | +42.0 | -23.0 | 3 | 1 | +126 | noisy |
| `macd_cross_inverted_below_bar`, 19 Nov | 1 | 0 / 1 | -56.0 | -56.0 | 1 | 0 | -56 | noisy |
| `macd_rsi`, 18 Nov | 1 | 0 / 1 | -5.0 | -5.0 | 1 | 0 | -5 | noisy |

Reading the table (M and I):

- The raw drive sum for 19 Nov is +$5,801, but the independent net is -$9. Raw sums mislead. 12 Nov raw +$2,956, independent -$57.
- The `mean_reversion` pair is a mirror pair (call and put on the same reading). On 19 Nov the rule lost (1 of 6 independent wins)
  and its mirror won more (2 of 4 independent; 13 of 15 raw). That is one trending day (TSLA down). It is not a finding (I, 85%).
  The ledger agrees: LL9 (547 Strategy Lab round trips over 27 days) found "every signal and its inverse both lose, so costs
  dominate"; pooled mean-reversion n=133, -$2,734. A one-day win of the mirror says nothing against that. The mirror is a hedge of
  the direction call, not a second edge.
- Every row is 1 contract, 1 hour hold, exit at the recorded bid, entry at the ask. All 19 Nov rows resolved by 15:40 ET: the
  resolve time is clamped to the 15:40 ET flatten (`resolve_after` 20:40 UTC). So there is no late grading after 16:30 for
  today's rows (M: `max(resolve_after)` 2026-11-19T20:40:00+00:00; 370 of 370 resolved at 15:46 ET).
- Cost profile of the what-if picks (M): average DTE 1.0 to 3.3, average |delta| 0.10 to 0.16, average spread 2.6% to 3.7% of mid.
  These are cheap, far-out-of-the-money, 1-DTE contracts. The drive's contract confidence is one constant (0.186) on every row,
  so no confidence bar can be tested offline on the drive rows. The desk rows carry a real contract score (0.102 to 0.229).
- Direction mix of the drive rows (M): 19 Nov 254 puts and 6 calls; 18 Nov 72 puts and 28 calls. One direction a day.

### 1.3 Which signals produce graded trades now, and why the others do not

| Signal / strategy | Graded rows now? | Why not, if none (first stage that stops it) | Evidence |
|---|---|---|---|
| `opening_drive` (own) | No since 29 Oct | Earned confidence 0.186 is under the shared bar 0.33, so every fire is refused and written as a what-if row. Earned confidence comes from real trades (frozen). | `shadow_prediction.confidence` 0.186 on all 404 rows; `/api/drive_earn_back` 107 trades, win rate 21.5%, window from 17 Sep; item 30 brief M1 |
| `opening_drive_confidence_refused` | Yes | n/a (record-only) | section 1.2 |
| `macd_rsi` (own) | No | 4 of 5 signals since 18 Nov: "min_dte 5: no contract: 0 left after the cost gate (lowest friction $5.00 / $10.00 / $7.00 / $6.00 vs the $3.00 the gate admits)". 1 of 5: "blocked: the desk did not reach the proposer this cycle (L3)". The 18 Nov signal had no contract at its bar; a pick at 14:37 ET was refused by R7 (the one `shadow_prediction` row). | `macd_rsi_bar` rows below |
| `signal_desk` own signals | No | No reading reached the 0.33 bar. Chart cap holds a chart-carried reading to 0.264. | by-hand EOD 18 Nov section 2; `signal_reading.acted_on` 0 on 56+56+26+26 (18 Nov) and 38+38+221+221 (19 Nov) |
| `signal_desk:mean_reversion`, `macd_cross` what-ifs | Yes | n/a (record-only, item 19) | section 1.2 |
| `signal_desk:conviction`, `momentum` | **No** | 0 readings since 12 Nov (13 and 14 reading days before that; `signal_reading` last date 2026-11-12). Both need a strict state (news or structure for `conviction`; rising and overbought, or falling and oversold, for `momentum`). | `select tag, max(market_date) from signal_reading` |
| `signal_desk:negative_gamma` | **No** | Never wrote a `signal_reading` row in the table's history (tags: conviction, macd_cross, mean_reversion, momentum, shock_down, strategy_space:* and mirrors). | same query |

`macd_rsi_bar` signals since 13 Nov (M, `status='signal'`):

| Bar (UTC) | Side | RSI | ADX | Outcome | 30 min underlying (bp) | 60 min underlying (bp) |
|---|---|---|---|---|---|---|
| 13 Nov 15:10 | call | 28.8 | 35.0 | blocked (desk did not reach proposer, L2) | +20.4 | -1.5 |
| 16 Nov 15:10 | call | 27.3 | 31.4 | blocked (L2) | +60.7 | +92.7 |
| 18 Nov 19:30 | call | 43.1 | 18.7 | no contract at the bar (friction $5.00 vs $3.00); a pick at 14:37 ET (call 27 Nov 420) was then refused by R7: the one `macd_rsi` row | +29.5 | +3.8 |
| 19 Nov 15:40 | call | 31.6 | 29.9 | no contract ($10.00 vs $3.00) | +3.7 | +32.3 |
| 19 Nov 17:10 | call | 29.9 | 38.1 | no contract ($7.00 vs $3.00) | +90.1 | +56.2 |
| 19 Nov 20:15 | call | 43.8 | 17.3 | no contract ($6.00 vs $3.00) | NA | NA |
| 19 Nov 20:35 | call | 42.0 | 16.0 | blocked (L3) | NA | NA |

The five graded 60-minute underlying moves average +36.7 bp (n=5, **noisy**). That is a move of TSLA, not an option P&L. The
repo's own cost bar for a one-contract round trip is 17.6 to 23.7 bp (new-strategy-rules brief LL5). Every signal so far is a
call after an oversold reading. 0 put signals in 6 sessions (I: the market fell in the period).

### 1.4 Check of the grade: the 1-hour bid exit against a simplified live ladder (M, scratch replay)

The what-if rows are graded at one fixed exit: the bid at `resolve_after` (1 hour, or the 15:40 flatten). I replayed every graded
what-if row of 18 and 19 Nov through the recorded option book (`~/.trading-bot/parquet/option_book`, column-projected,
`nice -n 19`, 35 contracts, a path found for all 470 rows). Rules in the replay: sell at the first recorded bid at or above
entry + max($0.12, 4% of entry) (the take-profit of `quick_profit_dollars` 12 and `quick_profit_fraction` 0.04); sell at the first
bid at or under 75% of entry (`stop_fraction` 0.25); else sell at the last bid in the window. **Left out:** the give-back rung, the
trend rung, the fresh-printed-bid test, fees. So this is a rough ladder, not `should_exit`.

| Signal, date | Rows | 1-hour grade: mean $ / wins | Ladder replay: mean $ / wins | Exits (TP / STOP / TIME) | Rows whose win/loss sign flips | Indep. net, 1 hour -> ladder |
|---|---|---|---|---|---|---|
| `opening_drive_confidence_refused`, 18 Nov | 100 | -22.4 / 8 | -17.0 / 30 | 28 / 58 / 14 | 26 | -112 -> -103 (n=5) |
| `opening_drive_confidence_refused`, 19 Nov | 259 | +22.4 / 156 | +0.9 / 165 | 165 / 82 / 12 | 83 | -9 -> +46 (n=6) |
| `mean_reversion_below_bar`, 19 Nov | 91 | -35.2 / 11 | -8.3 / 33 | 32 / 44 / 15 | 30 | -170 -> -100 (n=6) |
| `mean_reversion_inverted_below_bar`, 19 Nov | 15 | +41.9 / 13 | **-18.9 / 1** | 1 / 13 / 1 | 12 | -73 -> -62 (n=4) |
| `macd_cross_below_bar`, 19 Nov | 3 | +42.0 / 1 | +7.7 / 2 | 2 / 1 / 0 | 1 | +126 -> +23 (n=3) |
| `macd_cross_inverted_below_bar`, 19 Nov | 1 | -56.0 / 0 | -22.0 / 0 | 0 / 1 / 0 | 0 | -56 -> -22 (n=1) |
| `macd_rsi`, 18 Nov | 1 | -5.0 / 0 | +13.0 / 1 | 1 / 0 / 0 | 1 | -5 -> +13 (n=1) |

What this says (M for the counts, I for the meaning):

- The grade matters. Of 470 rows, 153 change sign (33%). The mirror book's 13 wins at 1 hour become 1 win under the ladder: 13 of
  its 15 rows hit the 25% stop first and recovered later (I, 70%: a stop on a noisy cheap contract sells the dip).
- The sign of the drive's day flips from the 1-hour grade (-$9) to the ladder (+$46) on independent windows. Both are n=6. Neither
  is a finding. The point is that the record the review reads is not the record the live ladder would produce.
- The first stop may fire on one print on a quote that was not "fresh printed" in the live sense, so the replay overstates stops
  (I, 60%). The give-back rung would sell some winners earlier. So the true ladder sits between these numbers and the 1-hour grade.

---

## 2. The 14:19 ET shadow settings of 18 Nov: did each change what the strategy produced?

Source of the nine rows: `docs/BUILD-STATUS.md` line 535 and the by-hand EOD. The nine rows were written 14:19 ET 18 Nov;
the bot restarted 14:22:42. One row (`signal_desk_macd_cross_floor`) was set back to 0.20 at the 18/19 Nov restart
(`strategy_parameter_version`: `signal_desk` v3 at 2026-11-19T11:17:44Z). `config_cache.json` shows today's values.

| Row | Old to new | Did it change output? | Evidence |
|---|---|---|---|
| `macd_rsi_rsi_low` | 30 to 45 | **Yes, 4 of 5 signals since need it** | Signals at RSI 43.1, 31.6, 43.8, 42.0 fail the old line (30). Only 29.9 passes it |
| `macd_rsi_rsi_high` | 70 to 55 | No effect seen | 0 put signals in 6 sessions |
| `macd_rsi_adx_flat` | 20 to 5 | **Yes, 3 of 5** | Signals at ADX 18.7, 17.3, 16.0 are under the old floor of 20 and would be "flat-ignored" |
| `macd_rsi_last_signal_min` | 330 to 385 | **Yes, 2 of 5** | Signals at 15:15 and 15:35 ET are minute 345 and 365 after the open |
| `macd_rsi_cooloff_min` | 15 to 0 | No effect seen | no two signals close together |
| `macd_rsi_max_fires_per_day` | 10 to 15 | No effect | the cap is never reached (0 fires) |
| `signal_desk_mean_reversion_rsi_low / high` | 30/70 to 45/55 | **Yes: 10x rows, weaker reading** | readings/day: 3 to 65 before (median about 15); 221 on 19 Nov. Average confidence fell from 0.60 to 0.72 (before) to 0.33 to 0.42 (after) |
| `signal_desk_macd_cross_floor` | 0.20 to 0.0 (strictest), back to 0.20 | Yes, in the wrong direction for 1 session (found 18 Nov night) | CLAUDE.md "Correction to the 14:19 ET shadow settings"; avg confidence 0.201 on 18 Nov, 0.225 on 19 Nov |

Net effect (I, 80%): the changes made the strategies fire more often, as asked. They did not make `macd_rsi` trade, because the
real stopper is the cost gate (friction $5 to $10 against $3.00 at 5 or more DTE), not the RSI line. The brief of 18 Nov
(`2026-11-18-by-hand.md` H7) said the same and left it for the operator. The desk's `mean_reversion` pair now fires on weak
readings (RSI 43 to 45), so its what-if rows are mostly low-strength signals.

Another effect (I, 70%): the loosened RSI band for the desk (45/55) means the "buy oversold" call reads up at RSI 45. At RSI 45 the
rule is a weak signal. The repo measured (M) "buy oversold" at 40.0% up over 140 five-minute observations against
a 50.2% base (`lab_signals.mean_reversion` docstring). The inverted book is the hedge of this idea.

---

## 3. Per-learner table

| Learner | Ran today / yesterday? | What it wrote | Evidence | Reads what | Verdict |
|---|---|---|---|---|---|
| Parameter tuner (`parameter_tuner.maybe_run_nightly`) | 18 Nov 16:00 ET and 19 Nov 16:01:13 ET (log: "10 key(s) checked, 0 proposal(s), 10 insufficient"). | 12 rows in `strategy_parameter_proposal`: all `insufficient`. 0 `proposed` ever. 10 history rows, all insufficient. | `parameter_tuner_nightly.json` `{"last_run_date": "2026-11-18", "last_run_now_request_id": 4}`; `/api/parameter_proposals` | Own trades only (`STRATEGY_TAGS`), cut at the last version bump | Inert (M). Reasons (M): macd_rsi 0 trades; desk 0; `long_term` 11 of 20. Drive: 24 independent but "nothing to measure" (M: 0 of the 519 own `opening_drive` rows has a `shadow_decision_features` row; the 437 feature rows since 10 Nov all belong to `opening_drive_confidence_refused`, and the tuner reads `signal='opening_drive'` only) |
| Candidate test (`parameter_candidates`) | Every cycle | **0 rows ever** | `select count(*) from strategy_parameter_candidate` = 0 | A `proposed` tuner row | Dead chain (M): a candidate needs a proposed value, none exists |
| Shadow auto-promotion | 18 Nov 16:00 ET and 19 Nov 16:01 ET | **0 rows** in `strategy_parameter_auto_promotion` | `shadow_auto_promotion_nightly.json`; `/api/shadow_auto_promotions` `{"promotions":[]}` | Tuner proposals plus candidate results | Inert (M). Cannot fire until the tuner proposes |
| Drive earn-back (`drive_earn_back`) | 18 Nov 16:00 ET and 19 Nov 16:01:15 ET | Nothing (read-only) | `/api/drive_earn_back`: window from 2026-09-17, 46 days, 107 trades, 23 wins, 84 losses, win rate 21.5%, average -$17.68, `eligible: false` | `shadow_prediction` rows tagged `opening_drive` only | Reads a frozen record (last real row 29 Oct). Never reads the 404 what-if rows (M) |
| Nightly rule loop (`scripts/rule_loop.py nightly`) | **Never** | 8 rule files in `~/.trading-bot/rules/registered/` at 06:19 today; no `rule_loop.sqlite3` | `launchctl list` shows only `ai.wybe.tbot` and `ai.wybe.tbot.morning-restart`; `docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template` not installed; `find ~ -name 'rule_loop*.sqlite3'` empty | would read a ledger copy | Not running (M). 6 of 8 rules sit in dead families with a stated reason |
| End-of-day review (`scripts/eod_review.py`) | Not scheduled. One by-hand file (18 Nov). | Markdown report | `docs/research/eod/` | Ledger, option-book parquet, `config_cache.json` | Manual. First scripted run tonight. Item 30 brief M7 says the same of the LaunchAgent |
| LLM council (sidecar) | 19 Nov 00:01 | `council_nightly.json`: status "ok", 1 attempt. **No `llm_council_board.json`.** `llm_council_paid.sqlite3` is 0 bytes (since 16 Nov). | `/api/llm_council`: "not_produced ... nothing has produced one on this host yet" | Pending tuner proposals (none are `proposed`) | Runs and does nothing (M) |
| Daily LLM review (sidecar) | 16, 17, 18 Nov each tried 3 times at 16:15 to 16:17 ET: all failed. **19 Nov: ran 16:15:14, state `ok` attempt 1 by 16:18:55** | 16 to 18 Nov: `failed`, 3 attempts, `NoUsableDailyReviewPanel`. 19 Nov: both boards now hold 2 days (9 Nov and 19 Nov); 68 paid calls, $0.0239 | sidecar log lines `the daily review pass failed` on 16, 17, 18 Nov; `/api/daily_review` `written_at` 2026-11-09T20:54 | Free pool empty (quota 64 booked against 50 a day) | The fix (live since the 06:18 sidecar start) worked: the log line `no usable free model tonight; the paid fallback answers instead` at 16:15:14. See section 7 |
| Jev trade advisory (sidecar) | 19 Nov 06:24 (board written) | `llm_trade_board.json` 120 entries | file mtime | free-model panel | Spends the free quota (64 a day) so the daily review finds none (CLAUDE.md DAILY-REVIEW-PAID-FALLBACK, "not fixed") |
| Jev pinned DRIVE call | Refused 13, 16, 18, 19 Nov (no row 17 Nov) | `llm_call` outcome empty | `llm.sqlite3` `llm_gate_state`: `CLOCK_SKEW` on 13, 16, 17, 18, 19 Nov | n/a | Closed every session since 13 Nov (M). Section 4, D4 |

Other record-only tables (M, `select count(*), max(recorded_at)` and grep for readers in `src/` and `scripts/`):

| Table | Rows | Last write | Reader found? |
|---|---|---|---|
| `vrp_shadow_structure` | 88 | 19 Nov 20:40 UTC | None in `src/` or `scripts/` (only the writer and `dead_symbols_baseline.txt`) |
| `post_exit_price_trace` | 1,257 | (no date column) | None except storage and the Postgres mirror |
| `shadow_sizing_overlay` | 1 | 18 Nov | None (baseline file lists it as a dead symbol) |
| `shadow_arm_session` | 21 | 29 Oct | Writer stopped after 29 Oct |
| `signal_reading_hold`, `reading_prior_verdict` | 0, 0 | never | Code exists, no row ever written |
| `model_proposed_book` | 0 | never | Needs a sidecar credential path that is not used |
| `exit_shadow` | 183 | 19 Nov | Tuner and API; 8 exit rules on real lots (TP8 mean +$32.4 on 27 lots; CUT5 -$29.1 on 21; MOM3 -$10.8 on 37); each under 30 independent lots; exit tuning on current entries is a **dead family** |

---

## 4. Gaps and enhancements

Each enhancement has evidence, n, credence, a test, its risk, and whether it touches paper. Shadow changes rest on the
operator's standing words of 18 Nov (14:18 ET: "in the long term, in the shadow, you can touch it and make changes";
SHADOW-DAILY-TUNING). That permission covers shadow rows and shadow code. It does **not** cover paper, any `long_term_*`
key, a risk rule, the shared act bar, or a deny-list key (`eod_review.is_denied`). Code merges stay outside 09:30 to 16:00.

| ID | Gap (kind) | Evidence (M/I/O) | Enhancement | n, credence | Test | Risk | Touches paper? |
|---|---|---|---|---|---|---|---|
| **D1** | The two automatic learners cannot learn. The tuner reads own trades only (`STRATEGY_TAGS`); own trades are 0 since 29 Oct for the three shadow strategies. The what-if rows are written but read only by `eod_review` as text. Candidate test: 0 rows. Auto-promotion: 0 rows (a learner that never has enough data, a record read by nothing on the tuning path) | M: proposals 12 rows, 0 `proposed`; candidates 0; promotions 0; what-if rows 404 (drive) + 110 (desk) in 6 sessions. M: item 30 brief M1 says the same. M: `shadow_decision_features` holds 437 `opening_drive_confidence_refused` rows (od_move, od_rsi, od_adx, od_macd_hist) since 10 Nov that the tuner cannot read | Add one labelled read path: the review (and later item 30's applier) may use independent what-if windows as a **counterfactual sample**, printed as such, with the noise label, never mixed with own trades (tiers are never blended) | 20 independent drive windows now; 30 by about 23 Nov (2 sessions at 5 to 6 a day) (I, 70%). Credence that it improves a setting: 10% (O) | A what-if-fed line is chosen on a 1-hour bid exit that the live ladder does not use (see D8); a test with a planted sign error in `LOOSER_SIGN`-like logic; a test that own-trade and what-if samples are never pooled | Steps on counterfactual noise. Daily drift, as item 30 F5 warns | No (shadow keys only, allow list). Needs the operator's word only if the allow list widens |
| **D2** | The nightly rule loop never ran. `rule_loop_enabled` is true, 8 rules are registered, no LaunchAgent exists, no `rule_loop.sqlite3` (a learner that never runs) | M: `launchctl list`; `ls ~/Library/LaunchAgents`; `find ~ -name 'rule_loop*.sqlite3'` = none; registry log `registered` 06:19:22 to 06:19:24 | Operator installs the two plists (`docs/ops/README.md`, `docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template`) and one for `scripts/eod_review.py`. Agents cannot (permission classifier; N8) | The loop needs 30 independent trips and 15 sessions per rule (kill rule S5). 0 sessions judged so far | A dry run on a ledger copy before the first night: the run writes only under the data dir | CPU at night (nice 19). 6 of 8 registered rules are in dead families with stated reasons; the first reports will say "insufficient" | No |
| **D3** | `macd_rsi` cannot produce evidence: 5 signals in 2 sessions (2.5 a session; 2 signals in the 4 sessions 12 to 17 Nov, 0.5 a session) end at "no contract" or "L3 blocked". The stopper is the cost gate at 5 or more DTE (a strategy that never trades) | M: `macd_rsi_bar` rows in section 1.3: friction $5.00, $10.00, $7.00, $6.00 vs $3.00 | Do not loosen the cost gate (CLAUDE.md section 4, 4x rule; `H7` in the by-hand EOD). Record the case instead: see D7 | n=5 signals | see D7 | see D7 | No |
| **D4** | Jev's pinned DRIVE call is closed for the whole session by a sticky `CLOCK_SKEW` pause on 5 of 5 sessions since 13 Nov. The skew is 71, 117, 246, 76, 144 s, random. The host clock is 0.58 s from NTP at 15:49 ET. A false alarm, most likely the compared interval is a slow reply (a gap that has nothing to do with the clock) | M: `llm_gate_state` 5 rows; `llm_refusal_tally` `ACCOUNT_PAUSED` 13, 16, 18, 19 Nov; `llm_call` DRIVE OK on 9, 10, 11, 12 Nov, REFUSED 13 to 19 Nov; `sntp time.apple.com`: -0.58 s. M: `gate.py:896` computes `abs(server - local)`; `egress.py:324` and `:327` pass `arrived` (taken after the reply is read) as `local` | Compute skew as `|Date - midpoint(send, arrive)|`, ignore a reply whose latency exceeds 5 s, and re-check on a second reply before a sticky pause. Lift the pause when a later reply (before 09:00 ET) is within 5 s. Keep the 60 s limit for a real skew. This fix works for either cause | 5 of 5 sessions. Cause not proven. Credence 55% (I) that reply latency is the cause (the skew events fall in the 04:00 to 04:10 ET free-model pass, whose replies take seconds to minutes). Not a sleep artefact (M): `pmset -g log` shows the host held awake by caffeinate at 03:05 to 04:20 ET on 17 Nov. Unexplained (M): the log line time and the gate row's `written_at` differ by 45 s to 282 s on the same event (16 Nov 45 s, 17 Nov 282 s, 18 Nov 56 s, 19 Nov 101 s) | Test: a reply with 150 s latency and a correct clock must not close the gate (named after the mistake: `test_a_slow_reply_closed_the_gate_for_the_day`). Test: a real 90 s skew still closes it | Loosening a safety gate. Keep it as two-sample | No (sidecar, shadow). Jev "never gates a trade" |
| **D5** | The daily review works again, but it wastes most of its paid calls. Today 38 of 68 sent calls were EMPTY (56%). **All 38 EMPTY replies ended with `completion_tokens == max_tokens`** (300 for a funnel or trades question, 700 for a discussion round). 0 of the 22 replies that finished under the cap were EMPTY. 46 replies hit the cap; 38 of them (83%) were EMPTY. The 9 Nov run showed the same: 5 of 12 EMPTY, all 5 at the cap. A reply cut at the cap is unparseable JSON (a sample reply today: `{"": "Discussion of opening_drive Strategy ... Round 11 Analysis", "": "Summary of Findings"}`; another stops mid-word in a `thought` field) | M: `llm_daily_review_paid.sqlite3` `llm_call` for 2026-11-19: 69 rows (68 sent, 1 not sent), 38 EMPTY, 30 OK; by model: deepseek 18 EMPTY / 5 OK, glm 14 / 8, minimax 6 / 17; settled 23,907 micro-dollars ($0.0239 of the $0.10 day ceiling). `/api/daily_review` and `llm_daily_discussion_board.json` (the discussion ran 12 rounds per strategy) | (a) Raise `max_tokens` for the discussion and demand a short JSON reply (an instruction plus a cap that fits it); (b) mark a cut reply `TRUNCATED` and do not count it as an answer or re-ask the same round; (c) skip the "funnel too strict" question when the funnel count is 0; (d) put the desk's what-if count in the prompt (see D13); (e) cap the discussion at fewer rounds when half the replies are empty | 68 calls today, 12 on 9 Nov. Credence 85% (I) that the cap is the cause: 38 of 38 EMPTY are at the cap, 0 of 22 under it | Test: a reply cut at the cap is `TRUNCATED` (named after the mistake: `test_a_reply_cut_at_the_cap_was_counted_as_empty`). Test: the funnel question is not asked for a count of 0 | Cost: today $0.024; a month of 21 sessions is about $0.50 against the $2.50 ceiling. A larger cap raises cost per call, so keep the day ceiling | No |
| **D6** | `drive_earn_back` and `earned_confidence` read a frozen record. The 107 real trades (win rate 21.5%) stopped on 29 Oct. The what-if rows are the only new evidence and nothing reads them for readiness (a record read by nothing that decides) | M: `/api/drive_earn_back`; `shadow_prediction.confidence` constant 0.186 | Add a second readiness line to `/api/drive_earn_back`: what-if independent windows, wins, net, noise label, "counterfactual, 1-hour bid exit". Never auto-applied. The override key stays hand-set | 20 independent now; 30 reached in about 2 sessions (I, 75%) | Test: the line exists, is labelled, and `eligible` is unchanged by it | A reader may read it as eligibility. Label and a separate field | No (read-only; the override key stays false and prod-pinned) |
| **D7** | `macd_rsi` writes nothing priced when it has no contract. Only an underlying grade (30 and 60 minute bp) exists. A record-only what-if row, as `opening_drive_confidence_refused` and the desk's `*_below_bar` rows already do, would give option P&L and an independent count | M: 5 signals, 4 no-contract; `macd_rsi_bar.grade_*` hold 5 graded 60-minute moves (+36.7 bp average, noisy) | Stage a `macd_rsi_cost_refused` row at the cheapest-friction contract, refusing rule `COST_GATE_NO_CONTRACT`, entry at the ask, exit at the bid, in `COUNTERFACTUAL_SIGNALS` (not in `STRATEGY_TAGS`), never an intent. **Dead family:** `macd_rsi_threshold_forms` (ledger M4, M6: 0 of 24 and 0 of 8). It may differ now only because the lines moved to 45/55 and the 18 Nov gate of 385 min; the row measures that and tunes nothing | Edge credence 3% (O). Value is closing the question | Test: one row per refused signal; `propose_macd_rsi` returns the same intents with the flag on and off (fingerprint test as in DESK-SHADOW-BAR); a daily row ceiling | Adds a second pricing path next to R6. It must charge friction like R6 and never be returned as an intent | No (needs a prod pin and a paper-only lock as item 19 has) |
| **D8** | What-if rows are graded at a fixed 1-hour bid exit, or at the 15:40 flatten. The live ladder sells at the take-profit (the larger of $12 and 4% of price), at -25%, on give-back or on a trend break. The two grades can differ in sign. Median raw drive P&L today +$7 with 60% wins; at a $12 target most would sell earlier | **M (section 1.4):** a rough ladder replay on the recorded book flips the win/loss sign of 153 of 470 rows (33%). The mirror book goes from 13 wins to 1. `hold_hours` 1.0; `quick_profit_dollars` 12, `stop_fraction` 0.25 in `config_cache.json` | Grade a what-if row by replaying the recorded book through the live exit rules, once, as a second column (`pnl_ladder`). Keep the 1-hour column | n=470 rows (2 sessions); credence that a decision changes: 60% (I), because the sign already differs on a third of the rows | Differential test: on real closed lots the replay equals `should_exit`. A mutation test that flips the stop | Replay cost; a wrong replay is worse than none. "Exit tuning on current entries" is a **dead family**: this is grading fidelity, tunes nothing | No |
| **D9** | Signals silent for 5 sessions with no alarm: `conviction` and `momentum` (last `signal_reading` 12 Nov), `negative_gamma` (never). Also `shadow_arm_session` stopped 29 Oct. A silent signal looks like "no setups" and also like a regression (a clean exit is a failure) | M: `select tag, count(*), max(market_date) from signal_reading group by tag`. I: the state gate is strict; 13 Nov change `b9ccebbb` added capture code beside reading collection, so a regression is **not excluded** (not verified) | A daily silence line per shadow signal: rows today, rows in 10 sessions, last row date, with a "silent N sessions" flag on the dashboard and in the EOD report | 5 sessions | Test: a signal with 0 rows for N sessions raises the flag; a counter-case where the market had no setup gives "quiet" with the gate state recorded | Noise. Keep it record-only | No |
| **D10** | The tuner's measured targets take the median feature of **winning** trades only (`_opening_drive_move_threshold_target`, `_macd_rsi_*_target`). A median of winners is not a threshold optimum: with no losers in the comparison it cannot rank a value. And `macd_rsi_threshold_forms` is a dead family | M: `parameter_tuner.py:279` to `445` (each docstring says "only WINS are read"). M: dead-families.json | Before the first `proposed` row, replace it by a winners-versus-losers contrast with a minimum count per bucket, or retire the `macd_rsi_*` keys from `TUNABLE_KEYS` and say so | Credence 70% (O) that the winners-only median is not a valid estimator | Test: a planted case where losers cluster at the same feature value must give "no target" | Touching the tuner needs its own review. Not urgent: it never proposes today (D1) | No |
| **D11** | Two stale `strategy_space` rows remain in `strategy_parameter_proposal` and appear in `/api/parameter_proposals`. The strategy was removed on 12 Nov (CLAUDE.md). A record read by the page with no owner | M: API output lists `('strategy_space','strategy_space_min_fold_fraction','insufficient',0)` and `strategy_space_bound_z` | Delete the two rows by hand, or filter the API to live strategies | n=2 rows | Test: the API lists only `TUNABLE_KEYS` strategies | None | No (a ledger row delete needs the operator's word: "bulk deletes need an explicit go") |
| **D12** | The desk what-if coverage is thin and unexplained for `macd_cross`: 4 rows from 76 view-sides on 19 Nov (5%) against 106 from 442 for `mean_reversion` (24%). The lowest contract score written is 0.102, so the 0.08 bar is not what stops them. The recorder counters are in process only; nothing serves them | M: `shadow_prediction.confidence` min 0.102 for `macd_cross_below_bar`; 38 `macd_cross` readings on 19 Nov (`signal_reading`). I: the stopper is "no contract through the cost-gated book" (item 19 brief: 59 of 164 view-sides on 18 Nov) | Persist the recorder's per-day counters (views, no contract, below bar, rotated out, capped) into the EOD report. Do not lower `signal_desk_shadow_act_threshold` (it is not binding) | 76 view-sides | Test: the counters sum to the views | None | No |
| **D13** | The daily review cannot see the strategies that do not trade. On 19 Nov it asked "was the funnel too strict?" for `macd_rsi` and `signal_desk`: 5 of 5 answers were "unclear" ("no candidates were evaluated"). Yet `signal_desk` wrote 110 what-if rows and `macd_rsi` had 4 signals. Only the drive's refused count (260) is passed to the prompt. `trades_reasonable` is asked only when a strategy traded (`long_term`: 7 trades; its one reply was "REVIEW: missing or unrecognised field") | M: `/api/daily_review` 19 Nov answers (deepseek, minimax, glm: "unclear"); `shadow_prediction` 110 desk rows; `shadow.py:1758` `door.confidence_refusals(day, strategy)` is the only what-if count in the prompt | Add `*_below_bar` counts, independent windows and the macd_rsi no-contract count to the review inputs (the same text the EOD report prints), and drop the funnel question when the input count is 0 | 5 answers | Test: the prompt for `signal_desk` states the what-if count; a zero-count funnel question is not sent | None | No |
| **D14** | The per-trade Jev advisory spends the free-model quota and answers nothing. 0 of 120 board entries (10 to 19 Nov) reached a majority: 114 `INSUFFICIENT_PANEL`, 6 `NO_MAJORITY`; 56 entries had 0 answers, 58 had 1. The sidecar log shows, every day, about 30 HTTP 200, 16 HTTP 403, 16 HTTP 404 and 3 to 12 HTTP 429. So about half of the 64 requests booked a day are a 403/404 pair that cannot answer. This spend is what empties the free pool before the 16:15 review (CLAUDE.md DAILY-REVIEW-PAID-FALLBACK: "not fixed") | M: `llm_trade_board.json` (120 entries); sidecar log `grep -o 'HTTP/1.1 [0-9]*'` per day: 16 Nov 24/15/15/12, 17 Nov 31/16/16/5, 18 Nov 30/16/16/5, 19 Nov 31/15/16/3 (200/403/404/429); `llm_council_quota.sqlite3`: 64 requests on each of 10 to 19 Nov. I: the 403 and 404 come from the same roster slots each cycle (the log does not name the model) | Put a per-model breaker on 403/404 in the advisory pass (drop the model for the day after one), or stop the free advisory until it can reach a majority. Do not raise the quota. Keep the daily review on the paid ledger | 120 entries; 8 sessions. Credence 70% (I) that halving the failed calls leaves the free pool above 0 at 16:15 (32 booked against 50) | Test: a model that returned 403 or 404 is not asked again that day (`test_a_dead_model_was_asked_16_times_a_day`). Test: the booked count equals the sent count | The advisory never gates a trade (CLAUDE.md), so the risk is a quieter board | No |

---

## 5. What the review tool should know (links to other briefs)

- The item 30 brief (`docs/research/auto-shadow-tuning-item30-2026-11-19.md`) already measured M1 to M8. I confirm M1 (0 own
  trades), M2 (keys at the loose end), M7 (LaunchAgent not installed), and add: the what-if sample (D1) and the stale record (D6).
- For D1: the independent windows per signal per session cannot exceed about 6 (1-hour holds in a 6.5-hour session). So 30 independent
  what-if trades take at least 5 sessions per signal. That is a hard ceiling on how fast any shadow signal can be judged. A
  signal with two streams (call and put counted separately) gains little: I checked the drive rows (M): 20 independent windows as one
  stream, 24 as two streams (calls 8 windows, 1 win, -$241; puts 16 windows, 6 wins, +$159; both noisy). `independent_rows` treats the
  signal as one stream, which is the safer count.

## 6. Not verified

| Item | Why not |
|---|---|
| The live settings table (Supabase) | No read path allowed without a credential. I used `config_cache.json`, which the bot rewrites each cycle (mtime 15:46 ET). It is the last-known-good overlay, not the table |
| Why `conviction` and `momentum` stopped on 12 Nov (regime or regression) | Not traced. I read the 13 Nov commit `b9ccebbb` diff only |
| Whether the clock-skew false alarm comes from reply latency (D4) | The trigger call is not identified. The gate state row times (09:02 to 11:26 UTC) fall in the 04:00 to 06:30 ET council window. The `Date` header semantics of the provider were not tested (no model call allowed) |
| A faithful ladder replay for D8 | I ran a rough one (take-profit, stop, time; section 1.4). It leaves out the give-back rung, the trend rung, the fresh-printed-bid test and fees, and it covers only 18 and 19 Nov. The last 7 snapshots of a day may not be on disk until a restart (item 30 brief M5), so late-day paths may be short |
| The 16:15 review's answer quality | I counted calls and outcomes and read 13 answers. I did not judge whether the paid models' opinions are useful (CLAUDE.md: reachable and well-formed, never shown to be correct) |
| Why the gate row's `written_at` and the log line differ by 45 s to 282 s (D4) | Not traced |
| Whether the `eod_review.py` first run produces the lines I expect | I did not run it (it refuses market hours; read-only rule) |
| Web research | I did not search the web. The briefs of 18 Nov (`new-strategy-rules`, `intelligent-exits-*`) already hold the published results; I cite them only |

---

## 7. Late results (16:00 to 16:20 ET, read from `date` and the ledgers)

| Time (ET) | What happened | Evidence (M) |
|---|---|---|
| 16:00 | `shadow_prediction` for 19 Nov is final: 370 rows, 370 resolved. The last row was written 15:37:14 ET. | `select count(*), max(recorded_at), sum(resolved)` |
| 16:01:13 | Parameter tuner ran: "10 key(s) checked, 0 proposal(s), 10 insufficient". `long_term` is at 15 independent trades (was 11 on 18 Nov), under the floor of 20. `macd_rsi`, `signal_desk`: 0. `opening_drive`: 24, "nothing to measure". | bot log; `strategy_parameter_proposal` (`proposed_at` 2026-11-19T21:00:59Z) |
| 16:01 | Shadow auto-promotion ran (state file 2026-11-19). 0 candidates, 0 promotions. | `shadow_auto_promotion_nightly.json`; both tables 0 rows |
| 16:01:15 | Drive earn-back: "opening_drive not yet eligible -- win rate 21.5% is below the 80% bar; average P&L $-17.68 is below the $0.00 floor". Same figures as 18 Nov. | bot log |
| 16:15:14 | Daily review started. Log: "no usable free model tonight; the paid fallback answers instead (its own ledger, $0.10 a day and $2.50 a month)". | `llm_sidecar.out.log` |
| by 16:18:55 | Daily review finished: `daily_review_nightly.json` = `{"last_review_date": "2026-11-19", "status": "ok", "attempts": 1}`. First success since 9 Nov. Both boards hold two days now. | state file; `/api/daily_review` `count` 2 |
| 16:19 | Paid ledger: 68 sent calls, 38 EMPTY (all at the token cap), 30 OK; $0.0239. Council board still absent. | `llm_daily_review_paid.sqlite3` |

What the first review said (M, `/api/daily_review`): `opening_drive` funnel: 1 of 3 answered, "yes, too strict: 260 candidates rejected at the confidence gate" (verdict `INSUFFICIENT_PANEL`). `macd_rsi` funnel: 2 of 3 "unclear" ("no candidates were evaluated"; verdict `NOT_TOO_STRICT`). `signal_desk` funnel: 3 of 3 "unclear" ("zero candidates"). `long_term` trades question: 1 of 3 answered, "REVIEW: missing or unrecognised field". So the review adds little today. The free-quota spend (D14) was not the blocker any more, because the paid fallback is in place.

The end-of-day review file for 19 Nov did not exist at 16:19 (`docs/research/eod/` holds only the 18 Nov by-hand file).
