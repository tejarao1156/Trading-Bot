# A. Paper strategy `long_term`: Thursday 19 Nov 2026 and Friday 20 Nov 2026 (to 14:05 ET)

Written Fri 20 Nov 2026, about 14:15 ET, by a read-only analyst. Nothing was changed: no code, no setting, no file in the repo.
Ledger opened read-only (`mode=ro`, `query_only`). Bot API: GET only. TSLA tape: the bot's own bars of 18-20 Nov only (the sealed year was not touched).
Labels: **M** measured (a query or file shows it), **I** inferred (a model or a reading), **O** opinion with a credence.
Under 30 independent observations a number is "insufficient"; under 10 it is "noisy" (CLAUDE.md section 5). Every day here is one observation.

## 0. The answer in ten lines

1. 19 Nov: 7 trades, 4 wins, **-$97.91** (M). 20 Nov to 14:05: 4 closed trades, 4 wins, **+$419.47**, plus 2 lots still open (M). Whole record: 25 trades, 17 wins, +$1,389.67 (M).
2. The strategy is **one lot at a time**, and the cause is the account float, not a rule named for it. The float was $1,459.70 on 19 Nov and $1,361.80 on 20 Nov at the open (M). A $900-$1,000 lot uses most of it. R15 refused the pick on 211 of 302 cycles (19 Nov) and 181 of 237 (20 Nov); R14 refused 211 and 154. Every one of these 392 refusals came **while a lot was held** (M).
3. **R6 refused 69% and 61% of picks** (M). The refused picks sit at 3.9-4.9% spread-to-ask, just over a 3.75% line. That line is `take_profit_fraction` 0.15 divided by the cost multiple 4. So the take-profit dial silently sets which contracts may be bought (G2).
4. The picker returns **one** contract. If a rule refuses it, the cycle buys nothing, although another contract would pass (CLAUDE.md "rank only what you can buy"). This is a code gap (C1).
5. 92% of picks are the 28-29 day expiry, which is in the warm band. Warm quotes are stale. **24 of 34 warm-band entry orders were cancelled by the venue on 19-20 Nov, against 0 of 3 hot-band orders** (M; since 4 Nov: warm 28 of 47 cancelled, hot 2 of 10, Fisher p 0.036). The orders that were cancelled mostly carried a quote 60 s or older (19 of 24). The entry minute is set by that, not by the market (G3).
6. The operator's three manual sells on 19 Nov cost money in hindsight: on those three lots the bot's own target would have paid **+$601 against the +$225 actually made** (I, path replay; n=3; hindsight) (G6).
7. I replayed the whole strategy on the three days with a dense recorded book (18, 19, 20 Nov to 13:45). The model reproduces every sale the rules made within $10 (7 of 7) and the same contracts at the same minutes for 4 entries (I). **The noise floor of this replay is about +/-$90 for the whole 3-day total** (null perturbations). No setting I tested beats the live rows by more than that, except some that are clearly worse.
8. **APPLY: none tonight on evidence.** One change is a size decision, not an edge, and needs his word: `long_term_max_cost_per_contract` 1000 -> 500 **together with** `long_term_capital_dollars` 2000 -> 1000 (LF-1). Alone, the cap 500 raises the number of lots held at once to 3-4 and the money deployed to $1,435 (I), so it does not make the worst day safer. With the pair the replay holds exposure at <= $905, halves the biggest single loss (-$101 against -$196), and keeps the trade count at 14 (I).
9. **SHADOW FIRST:** the pair above; `long_term_stop_fraction` 0.25 (+$134 in the replay, inside the noise, dead family). **DO NOT:** `take_profit_fraction` 0.10 or 0.20, `stop_fraction` 0.15, any DTE key, `max_fires_per_day`, `held_read_mode`, `same_day_only`.
10. Needs code, for the plan: entry order priced off a fresh read of the picked contract (C1/C2), a gate-first picker (C3), no opposite-side lot while another is held (C4), and a shadow arm that skips the first 15 minutes (C5, dead family, +$406 in 3 days only).

## 1. What happened

### 1.1 Every trade (M: `trade_postmortem`, `order_events`, `fill`; times Eastern)

Cost is the fill price x 100. "TSLA at entry" is the move from the open that the rule read.

| id | day | entry | contract | cost | TSLA at entry | hold (min) | exit reason | sold at | net |
|---|---|---|---|---|---|---|---|---|---|
| 83 | 19 Nov | 09:33:12 | 4 Dec 410 C | $785 | +0.49% | 21 | stop (-24.2%) | 5.95 | -$190.13 |
| 84 | 19 Nov | 09:56:18 | 18 Dec 355 P | $915 | -0.99% | 34 | operator Sell | 10.15 | +$99.86 |
| 85 | 19 Nov | 10:46:26 | 18 Dec 350 P | $945 | -2.38% | 14 | operator Sell | 9.25 | -$20.13 |
| 86 | 19 Nov | 11:23:30 | 4 Dec 360 P | $760 | -2.39% | 39 | operator Sell | 9.05 | +$144.87 |
| 87 | 19 Nov | 12:18:44 | 18 Dec 340 P | $930 | -3.98% | 8 | stop (-21.0%) | 7.35 | -$195.13 |
| 88 | 19 Nov | 13:02:44 | 18 Dec 335 P | $710 | -3.00% | 158 | same-day sale 15:40 | 7.50 | +$39.87 |
| 89 | 19 Nov | 14:40:07 | 18 Dec 300 P | $268 | -3.23% | 61 | same-day sale 15:40 | 2.91 | +$22.88 |
| **19 Nov** | | | | | | | | | **-$97.91** (4 wins of 7) |
| 90 | 20 Nov | 09:51:35 | 18 Dec 330 P | $820 | -0.28% | 33 | target (+15%) | 9.55 | +$134.87 |
| 91 | 20 Nov | 10:24:48 | 15 Jan 300 P | $825 | -2.18% | 78 | target | 9.60 | +$134.87 |
| 92 | 20 Nov | 11:29:02 | 18 Dec 300 P | $540 | -3.16% | 34 | target | 6.30 | +$89.87 |
| 93 | 20 Nov | 12:03:02 | 4 Dec 335 P | $1,000 | -4.47% | 104 | operator Sell 13:47 | 10.60 | +$59.86 |
| **20 Nov to 14:05** | | | | | | | | | **+$419.47** (4 wins of 4) |

Open at 14:05 on 20 Nov (M, `/api/positions`): 18 Dec 300 P bought 13:57 at $6.70 (+$20 marked) and 18 Dec 310 P bought 14:03 at $8.85 (-$7.50 marked). Neither is in the totals above.

TSLA on the two days (M, bars): 19 Nov open 389.90, high 393.60 at 09:35, low 370.81 at 12:06, close 374.41 (range 5.8%). 20 Nov open 370.22, high 373.88 at 10:00, low 349.81 at 13:48, last 350.93 (range 6.5% so far). The rule read "up" for 8 minutes of 360 on 19 Nov and "down" for 345; on 20 Nov "down" 245 of 270 minutes, with one bounce read "up" from 09:54 to 10:08 (M, from the bars).

Split of 19 Nov by who sold (M): bot rules (2 stops, 2 same-day sales) -$322.51; operator (3 Sells) +$224.58.

Costs on the 11 same-day trades (M, `trade_postmortem`): the spread cost was $285 over 9 trades with the figure ($31.67 a trade); fees $1.44; the gross at the fills is +$323, the net +$321.60. At the mid the gross would be about +$608, so the spread took about 47% of it.

### 1.2 Candidates and the rules that refused them (M: `long_term_prediction`, rank 1, one row per cycle that had a direction)

The same contract can be listed on several cycles. A cycle may be refused by more than one rule.

| | 19 Nov | 20 Nov (to 14:05) |
|---|---|---|
| Cycles with a pick | 302 | 237 |
| Allowed by every rule | 15 | 21 |
| Refused by R6 (cost gate) | 208 | 145 |
| Refused by R9 (quote older than 300 s) | 76 | 21 |
| Refused by R15 (exposure) | 211 | 181 |
| Refused by R14 (buying power) | 211 | 154 |
| Refused by R21 ($2,000 envelope) | 0 | 10 |
| Float rules only (R15/R14, no R6 or R9) | 57 | 65 |
| R6 only | 50 | 27 |
| R9 only | 10 | 6 |
| Orders sent | 15 (7 filled, 8 cancelled) | 22 (6 filled, 16 cancelled) |

Every one of the 211 and 181 R15/R14 refusals happened while a lot was held; none happened while flat (M). On 19 Nov a lot was held for 336 lot-minutes of 390. On 20 Nov: 250 of 390 so far.

## 2. Why each rule exists, and what it did on these two days

Sources: code and `CLAUDE.md`. Line numbers are in the current checkout.

| Rule (value now) | Why it exists | What it did on 19-20 Nov |
|---|---|---|
| **Direction** = sign of (last closed 1-minute close - 09:30 open), at least 0.15%, read 09:31-15:30. Constants `DIRECTION_MOVE_THRESHOLD`, `DIRECTION_FIRST_ENTRY_MIN` (`paper_trading/compute/long_term.py:123`, `:371`) | The operator asked on 27 Oct for a long-term strategy. The rule is the opening drive's read, copied on 11 Nov so a shadow strategy can no longer move what paper buys. "A decoupling, not a better signal." No setting exists for it. Measured hit rate 50.7% over 30 minutes (B-entry, B-refute: 230 of 454 windows) | 19 Nov: first read "up" at 09:32:59 (+0.49%); the call lost. Then "down" from 09:45 to the close. 20 Nov: "down" almost all day; 4 of 4 puts won. The rule is right on a one-way day and wrong on a reversal (18 Nov in the replay lost on both of its entries) |
| **Picker** (`pick_contract`, `long_term.py:427-482`): 14-90 days to expiry, |delta| 0.08-0.65, spread <= 5% of mid, open interest >= 200, cost <= $1,000. Ranks by expiry nearest 28 days, then |delta| nearest 0.35. Returns ONE contract | The operator's words of 27 Oct: "$1,000" a contract, "1 month, from 2 weeks to 1 month". The delta band is the shared `single_leg_delta_min/max` | 280 of 302 picks on 19 Nov were the 18 Dec expiry (29 days); 222 of 237 on 20 Nov (28 days). Both are the warm band (22+ days) |
| **R6** cost gate: target (15% of the ask) >= 4 x friction. For `long_term` the target is its own `take_profit_fraction` (`risk/rules.py:476-553`) | CLAUDE.md section 4: cost gates everything. 4 is the operator's override of 5 Oct | Refused 69% and 61% of picks. It is the biggest single refuser |
| **R9** quote age <= 300 s (`rules.py:687`; the live limit is clamped to 300 in `app.py:10362-10375`) | An entry must not be priced off an old quote | 76 and 21 picks refused. The refused rows were 301-849 s old; the passed rows 7-299 s (M) |
| **R14, R15** buying power and exposure (`rules.py:1100`, `:1132`). `Engine._account_state` hands them the **float** (cash minus a reserve), `engine.py:8258` | The float is the money the risk rules may size against | The float was $1,459.70 / $1,361.80. One lot of $900-$1,000 leaves $460-$560 cash and blocks the next pick |
| **R20** 10 entries a day; **R21** $2,000 open cost (`rules.py:1027`, `:1057`) | The operator's "$2,000 at place" | Never binding. The most fires in a day was 7 (19 Nov). R21 refused 10 picks on 20 Nov |
| **Exit**: target +15%, stop -20%, both on a fresh printed bid (age <= 30 s); same-day sale from 15:40; no new entry from 15:29 (`risk/long_term_exits.py:307-312`, `:96`) | Target is the operator's "10 or 20%"; the stop is the builder's own, from a 27 Oct sweep. Same-day sale: his words of 18 Nov 10:32 | Stops fired at -24.2% and -21.0%. Three targets fired on 20 Nov. Two same-day sales on 19 Nov at 15:40 |
| **Held read** (`held_read_mode` act) | HELD-WATCH-ACT (17 Nov): a lot with no fresh chain quote gets one batched read so its stop and target can fire | 25 of 30 reads were skipped on 19 Nov and 7 of 8 so far on 20 Nov, because the shared Webull breaker was open (M, log) |
| **Paper halts and R7 off** (18 Nov) | His words of 18 Nov: paper should not stop | Nothing halted. Not a factor on either day |

## 3. Gaps found, with the cause traced

| # | Gap | Cause, from the data | Cost or effect | Label |
|---|---|---|---|---|
| G1 | **The float, not the rules, limits the book to one lot.** The entry minute is set by when a lot is sold, not by the market | R15/R14 refuse the pick only while a lot is held (392 of 392 cycles). Float $1,459.70 and $1,361.80 at the open (`account_snapshot`). R20's 10 and R21's $2,000 never bind | A lot of $785-$1,000 is 54% to 73% of the day's opening float. A stop is -$157 to -$200, 11% to 15% of it | M |
| G2 | **R6 is wired to the take-profit dial.** The line is `take_profit_fraction` / `target_friction_multiple` = 0.15 / 4 = 3.75% spread-to-ask | 94 of 302 picks (19 Nov) and 92 of 237 (20 Nov) pass at 3.75%. All of them pass at 5% (the R3 cap). So a change of `take_profit_fraction` to 0.20 would switch off R6 for this strategy in practice | A hidden entry dial. See 4.4 | M |
| G3 | **Warm-band picks are stale and half are cancelled.** The expiry nearest 28 days is in the warm band | R9 refused 76 of 302. Fresh share of rows (age <= 30 s): 87% for 0-21 days, 17% for 22-40 days (M, book 19 Nov). Entry orders: warm 24 cancelled of 34 on 19-20 Nov; hot 0 of 3. Since 4 Nov: warm 28 of 47, hot 2 of 10, p 0.036. By the intent's own quote age: **19 of 24 cancelled orders had a quote 60 s or older; 9 of 13 filled orders had one under 30 s** (Fisher p 0.006). Still, 5 of the 24 cancels had a quote under 15 s old, so staleness is not the whole cause | Entries come 1-13 minutes late and by chance: 20 Nov first order 09:38, cancelled twice, filled 09:51 | M; cause I |
| G4 | **Entry at minute 3 into a reversal** (lot 83) | The first closed bar read +0.49%; the opening bar's own range was 0.68%. Nothing in the inputs separates it from a winner (today-3-losers, B-entry). Also 18 Nov in the replay: the 09:35 put stopped out | -$190.13. In the replay the first-15-minute entries were 18 Nov put -$182, 19 Nov call -$170, 20 Nov put +$136 (I) | M / I |
| G5 | **Stops sold past the line** | Lot 83: 43 s from the first tick under -20% to the fill; the bid fell 6.25 to 5.95. Lot 87: a blind cycle (breaker open, no print for 117 s) | $33 and $9 over the designed stop (today-3-losers) | M |
| G6 | **Manual sells cut the winners.** Lots 84, 85, 86 were sold by hand on 19 Nov | The path replay (validated, see section 7) says the +15% target would have fired at 10:57, 12:13 and 12:04 | Rules: +$154.9, +$218.8, +$226.9 = +$600.6. Actual: +$224.6. **Difference +$376** (hindsight; n=3; I). On 20 Nov the one manual sale (lot 93) was about equal to the rule path | I |
| G7 | **Exits are blind when the Webull breaker is open** | Held reads skipped: 25 of 30 (19 Nov), 7 of 8 (20 Nov). 1,351 read-timeout lines on 19 Nov, 650 so far on 20 Nov. All 3 stops/targets that fired did so on a fresh print | Risk, not measured loss. Already planned as N23 P2 / Q11 | M |
| G8 | **The direction rule flips and nothing stops a lot on the other side** | 5 changes on 19 Nov, 8 on 20 Nov, 26 on 18 Nov (from the bars). On 20 Nov the pick was a call on all 15 cycles from 09:55 to 10:09, and R15 refused every one while the put was held. In the replay with the picker gated first the bot buys a put at 09:33 (stop -$205 at 09:55) and then a call at 09:55 on the bounce (stop -$185 at 10:16); with a $500 cap two lots of opposite sides are open together on 19 Nov (call 09:34, put 09:52) | Only the float prevented it | M (flips) / I (replay) |
| G9 | **The same-day sale is offered under the bid** (must-fill concession) | Lot 88 printed bid 7.65, filled 7.50 (-$15). Lot 89 printed 2.94, filled 2.91 (-$3) | $18 on two sales. CLAUDE.md says the doubled concession is by design | M |
| G10 | **The pick ignores what it can buy** | `pick_contract` applies cost, delta and liquidity before ranking, but not R6, R9, R14, R15. So on 287 of 302 cycles (19 Nov) the one pick was refused. In the replay a contract that passes all four existed on most of them (C3) | Fewer, later entries. Not a measured loss | M (refusals) / I |
| G11 | **Late lots earn little** | Lots 88 and 89 (entered 13:02 and 14:40, held to 15:40) made +$39.87 and +$22.88 after $20 and about $15 of spread | Small. Two lots | M |

**What worked (M):** 20 Nov: 4 of 4 wins on a day TSLA fell 5%, with the three targets fired on fresh printed bids at +15% inside 33-78 minutes and no stop. The same-day sale ran on live code on 19 Nov at 15:40:56 on fresh bids. Both stops fired when crossed.

## 4. Settings-row changes that can be made tonight

All keys exist in `config.py` and `config_table.BOUNDS`. The profile is read by `profile_from_config` (`long_term.py`); rows are read at boot, so each needs a restart (repo convention, CLAUDE.md section 4). Current values are from `~/.trading-bot/config_cache.json` (13:46 ET) and agree with `/api/switches` for the two booleans.

### 4.0 How I tested (so the table can be trusted no further than this)

- A replay of the strategy on the recorded option book: 18 Nov (367 cycles), 19 Nov (353), 20 Nov to 13:45 (about 250). It applies the picker, R6, R9, R14, R15, R21, R20, the cool-offs, the exits and the 15:29 / 15:40 times, with the float as the engine builds it. It models: entries at the row's ask (adjusted by delta x TSLA move since the row was quoted when the row is older than 5 s), exits at the bid, $0.13 fees, a held read always available. It does **not** model venue cancels, the operator's sells, or R7 (off on paper anyway).
- Validation (I): for the 7 lots that the rules sold, the replay's exit price is within $10 of the real fill (largest gap $9.50), and the minute is the same or one off for all 7. It finds the same contracts at the same minutes as the bot for entries 83, 87, 88 and the 14:33 order.
- Noise floor (I): delaying the first entry by 1, 2, 3, 5 and 8 minutes, and nothing else, moves the 3-day total between +$171 and +$350 against +$275. So **differences under about $150 are not a finding.**
- Scope: three days, in-sample, two of them one-way days. This is "insufficient" on every count. It tests whether a change is plainly worse, not whether it is good.

### 4.1 Results (I; 3 days; net in dollars, after fees; "worst" is the biggest single trade loss)

| Variant | trades | net | wins | worst | stops | targets | max $ deployed | per day 18 / 19 / 20 |
|---|---|---|---|---|---|---|---|---|
| **live rows** | 14 | +275 | 9 | -196 | 3 | 7 | 1,666 | -324 / +131 / +469 |
| cap 500 | 21 | +310 | 13 | -101 | 2 | 9 | 1,435 (4 lots) | -232 / +249 / +293 |
| **cap 500 + `long_term_capital_dollars` 1000** | 14 | +375 | 10 | -101 | 1 | 7 | 905 (2 lots) | -87 / +185 / +277 |
| cap 600 + envelope 1000 | 17 | +258 | 11 | -124 | 3 | 8 | 995 | -185 / +172 / +270 |
| cap 750 | 22 | +156 | 13 | -195 | 5 | 11 | 1,594 | -254 / -115 / +525 |
| take-profit 0.20 | 23 | -107 | 10 | -195 | 9 | 8 | 1,670 | -473 / +109 / +257 |
| take-profit 0.10 | 11 | +115 | 5 | -200 | 1 | 5 | 1,555 | -142 / -25 / +282 |
| stop 0.25 | 13 | +409 | 8 | -235 | 1 | 7 | 1,666 | -147 / +87 / +469 |
| stop 0.30 | 13 | +357 | 8 | -255 | 1 | 7 | 1,666 | -147 / +35 / +469 |
| stop 0.15 | 15 | -244 | 7 | -153 | 7 | 5 | 1,006 | -485 / +75 / +166 |
| take-profit 0.20 + stop 0.25 | 14 | +87 | 8 | -235 | 4 | 5 | 1,488 | -298 / +128 / +258 |
| target DTE 21 | 17 | -456 | 8 | -205 | 7 | 5 | 1,525 | -392 / -16 / -48 |
| target DTE 14 | 18 | -553 | 8 | -205 | 8 | 5 | 1,525 | -392 / -112 / -48 |
| max DTE 21 (hot band only) | 18 | -563 | 8 | -205 | 8 | 6 | 1,525 | -392 / -154 / -17 |
| min DTE 21 | 14 | +286 | 9 | -200 | 3 | 7 | 1,666 | -209 / +26 / +469 |
| max fires 3 | 8 | +245 | 5 | -182 | 2 | 5 | 1,264 | -324 / +238 / +332 |
| max fires 2 | 6 | -96 | 3 | -182 | 2 | 3 | 1,264 | -324 / +25 / +204 |
| max fires 1 | 3 | -216 | 1 | -182 | 2 | 1 | 897 | -182 / -170 / +136 |

The exits alone, on the **11 real lots of 19-20 Nov** with the real entries (I, path replay): live +15% / -20% = +$660. +30% / -25% = +$1,338. Hold to 15:40 with no target and no stop = +$1,364. Both days were one-way, so a wider target wins; it would lose on a reversal day. This is the dead family `exit_tuning_on_current_entries`, and the 21-trade study re-based to the same-day rule found no tuning that helps. I do not use it.

### 4.2 `long_term_max_cost_per_contract` 1000 -> 500, with `long_term_capital_dollars` 2000 -> 1000 (LF-1)

| Item | Value |
|---|---|
| Current value | 1000 and 2000 (M, config cache) |
| Proposed | 500 and 1000 |
| In `BOUNDS` | Yes: (10, 5000) and (0, 5000) |
| What it changes | The picker drops any contract over the cap (`long_term.py:474`). R2 uses the same key as the per-position ceiling (`rules.py:278`). R21 refuses a lot when open `long_term` cost plus the new cost would pass the envelope (`rules.py:1057-1085`). Pair: no more than two $500 lots open, so deployed money stays at about $1,000, as today |
| Evidence (I) | Table 4.1. The first-order TSLA move needed for +15% is 1.33% (cap 500) against 1.50% (live): the cheap contract is the same bet at half the dollars. Per-lot stop: -$101 at worst against -$196. Cost of a lot: $396 against $768 on average |
| Effect | Trades: same (14). Net: +$100 in the replay, inside the noise. Worst single loss: halves. Worst day: 18 Nov -$87 against -$324 |
| Why the pair and not the cap alone | Cap alone: 21 trades, 3-4 lots at once, $1,435 deployed (19 Nov). Three correlated lots stopping together is -$287, worse than one lot at -$196. The float lets this happen as soon as the lots get small |
| Risk | The picker moves to far out-of-the-money contracts (|delta| 0.12 against 0.21). On a reversal day the same-direction lots all stop. Hedged pairs become possible (G8) until C4 is built. A cap of $500 contradicts his 27 Oct "$1,000" as a maximum only in the narrow sense that $500 is under it. Orders increase if the cap alone is used |
| Dead family | No |
| Rollback | Set `long_term_max_cost_per_contract` 1000 and `long_term_capital_dollars` 2000 (the shipped defaults; clearing the rows by name gives the same). Restart |
| **Verdict** | **SHADOW FIRST.** It needs his word (LF-1). If he says yes tonight the replay does not argue against it. It is a size cut, not an edge: **O, 10%** that it raises net by $20 a trade over 30 sessions; **O, 95%** that it lowers the largest single loss. The nightly loop that would host `long_term@cap500` is not installed (Q6), so "shadow first" in practice needs that step |

### 4.3 `long_term_stop_fraction` 0.20 -> 0.25

| Item | Value |
|---|---|
| Current / proposed / bounds | 0.20 / 0.25 / (0.10, 0.50), inside |
| What it changes | `long_term_exits.decide` stop line (`long_term_exits.py:312`); R2/R6 do not read it |
| Evidence (I) | Replay +$409 against +$275 (+$134, inside the noise): better on 18 Nov (+$177), worse on 19 Nov (-$44), equal on 20 Nov. Lot replay: +$122. 0.15: -$244 and 7 stops. 0.30: +$357 |
| Effect | -$235 worst single loss against -$196 (larger). Trades 13 against 14 |
| Risk | Each stop loses 25% of the premium. The overshoot makes it larger (lot 83 sold at -24.2% against a -20% line) |
| Dead family | Yes: `exit_tuning_on_current_entries`. It reopens only with an entry that has passed the frozen Half B test |
| Rollback | Set 0.20 (default). Restart |
| **Verdict** | **SHADOW FIRST** (a shadow arm costs nothing). Not tonight. **O, 7%** it helps over 30 sessions |

### 4.4 `long_term_take_profit_fraction` 0.15 -> 0.20 (or 0.10)

| Item | Value |
|---|---|
| Bounds | (0.05, 0.30), inside |
| What it changes | The target (`long_term_exits.py:307`) **and R6**: R6 for `long_term` tests 15% of the ask >= 4 x friction (`rules.py:553`, `cost_gate.py`). At 0.20 the line moves from 3.75% to 5% spread-to-ask, which every pick passes (G2) |
| Evidence (I) | Replay at 0.20: 23 trades, 9 stops, -$107 (-$382 against live). At 0.10: 11 trades, +$115. Both are beyond the noise floor on the downside for 0.20 |
| Risk | At 0.20 the friction share of the target is 29% to 33% against the 25% line, on more trades |
| Dead family | Yes (exit tuning) |
| Rollback | Set 0.15. Restart |
| **Verdict** | **DO NOT.** Say plainly that the take-profit dial is also an entry-admission dial. If the operator wants more entries, raise it deliberately with `target_friction_multiple` in mind (that key is shared with the shadow strategies) |

### 4.5 `long_term_target_dte` 28 -> 21 or 14; `long_term_min_dte` / `long_term_max_dte`

| Item | Value |
|---|---|
| Current / bounds | 28, min 14, max 90. Bounds (14, 90), (1, 120), (14, 120) |
| What it changes | The sort in `pick_contract` (`long_term.py:481`): expiry nearest the target first. A target of 21 or 14 picks the 4 Dec expiry (hot band, quotes fresh, entry orders filled 3 of 3) |
| Evidence (I) | Replay: target 21 -$456, target 14 -$553, max DTE 21 -$563 (against +$275). **Negative on all three days** against live. 7-8 stops against 3: the 4 Dec contracts picked carry delta 0.27-0.34 and cost $780-$995, so a stop is larger and fires more often |
| Why I still list it | The hot band fixes G3 (stale quotes, cancelled orders). The replay assumes immediate fills, so it cannot credit that benefit. The mechanism is M; the P&L is not shown |
| Dead family | No (it moves the other way from `opening_drive_on_longer_contracts`) |
| Rollback | 28 / 14 / 90 |
| **Verdict** | **DO NOT** tonight. A shadow arm `long_term@dte21` is worth registering. **O, 8%** it raises P&L |

### 4.6 `long_term_max_fires_per_day` 10 -> 3 (or 2, 1)

Bounds (1, 10), inside. It does not bind (the most used was 7 on 19 Nov; `app.py:7499-7503`). In the replay, caps of 3, 2 and 1 give +$245, -$96 and -$216 against +$275. The earlier study found -$12.50 / -$217 / -$466 on 21 trades (in the gap audit). It removes winners. Not a dead family. **DO NOT.** Rollback: 10.

### 4.7 `held_read_mode` (act), `long_term_same_day_only` (true), `long_term_mode` (act)

No change. `held_read_mode` already is `act`; `shadow` would send the read and decide nothing, which makes G7 worse. The replay with held reads off (chain rows only) gives +$371 against +$275, which is inside the noise; I do not read it. `same_day_only` is the operator's risk rule of 18 Nov. **DO NOT** for all three.

### 4.8 What does not exist as a key

There is **no setting** for the entry delay, the 0.15% move threshold, the first entry minute, the last entry minute, or the direction source. They are constants (`long_term.py:123-140`, `long_term_exits.py:96`), pinned by `test_long_terms_own_direction_numbers_are_pinned`. Changing them is code (section 5).

### 4.9 Verdict list

| Verdict | Keys |
|---|---|
| APPLY | none on evidence |
| SHADOW FIRST | `long_term_max_cost_per_contract` 500 + `long_term_capital_dollars` 1000 (on his word, LF-1); `long_term_stop_fraction` 0.25 |
| DO NOT | `long_term_take_profit_fraction` (0.10 or 0.20); `long_term_stop_fraction` 0.15 / 0.30; `long_term_target_dte`, `long_term_min_dte`, `long_term_max_dte`; `long_term_max_fires_per_day`; `held_read_mode`; `long_term_same_day_only`; `long_term_mode` |

## 5. Changes that need code (for tonight's plan, not tonight's restart)

| # | Change | Reason and evidence | Label |
|---|---|---|---|
| C1 | **Price the entry off a fresh read of the picked contract**, as the held read already does for a held contract (`HeldReader`), and send the limit at that ask | 24 of 34 warm-band entry orders were cancelled on 19-20 Nov, 0 of 3 hot-band. The limit is the stale chain ask. 19 of 24 cancels had a quote 60 s or older (9 of 13 fills had one under 30 s; p 0.006), but 5 of 24 cancels had a quote under 15 s old, so a fresh read may fix only part. Entries are 1-13 minutes late by chance | M; fix I |
| C2 | Re-send once on a cancel at a fresh ask, with a stated cap on attempts | Same data. 20 Nov: 16 cancels and 6 fills. This is not a passive order (dead family `passive_limit_orders`); it is still a marketable limit | I |
| C3 | **Gate-first picker:** apply R6, R9, R14, R15, R21 inside `pick_contract` before ranking, so a refusable pick does not hide an admissible one | CLAUDE.md "rank only what you can buy". 287 of 302 cycles on 19 Nov refused the one pick. **Caution:** in the replay it raises the trades from 14 to 19 and the 3-day net falls to -$347 (noise ±$90; worse on 2 of 3 days). With cap 500 + envelope 1000 it gives +$419 on 19 trades. It buys more and not better. Build it only if more trades are wanted; do not expect a gain | M; effect I |
| C4 | **No lot on the opposite side while another is held** (or a hysteresis on the direction) | G8: the direction changed 5, 8 and 26 times on 19, 20, 18 Nov. Only the float stops a call beside a put. A $500 cap removes that protection | I |
| C5 | **Shadow arm: first entry after 15 minutes** (`long_term@skip15`). Not paper | Replay: first entry after 15 min +$681 against +$275, better on every day (+$182, +$146, +$77); after 30 min +$423; after 60 min +$235. No entry after 12:00: +$402. **It is the dead family `time_of_day_alone`**, and the 1,763-session masked tape found no variant that beats a 09:35 baseline (B-refute). Three days that contain two early losers prove nothing. A shadow record only. **O, 8%** | I |
| C6 | Log the operator's Sell reason and the rule's own verdict beside it | G6: +$376 of hindsight on 3 lots. The sells are his decision (CLAUDE.md section 7). The log would let a later study see which manual sells paid | I |
| C7 | A boot line and `/api/switches` row that says the effective R6 spread line (`take_profit_fraction` / `target_friction_multiple`) | G2: the coupling is invisible | I |
| C8 | N23 P2 / Q11: keep the held read alive through a timeout-only pause (already in the plan) | G7: 25 of 30 and 7 of 8 reads skipped | M |

## 6. What to check tomorrow (Mon 23 Nov), per change

Judge nothing on one day. The replay noise is about +/-$90 a 3-day total, so one day moves by more than any setting here. The measurements below say whether the mechanism worked.

| Change | Check | Pass line (a reading, not a proof) |
|---|---|---|
| Pair cap 500 + envelope 1000 | Largest single stop loss; lots open at once; money deployed; trades; friction per trade; R6 refusal share of picks | Largest loss <= about $110; never more than 2 lots; deployed <= $1,000; R6 refusal share not above 70% |
| Stop 0.25 (shadow) | Count of lots that crossed -20% and then crossed back above -10% before the close | Evidence only; no pass line |
| DTE (shadow `dte21`) | Entry orders cancelled / sent by band (`order_events`, `meta.long_term.dte`); R9 refusals; the minute of the first entry | Hot-band fill share above 70% over 20 or more orders |
| C1 / C2 | Cancels per fill; minutes from first allowed pick to fill | Cancels per fill under 1 |
| C4 | Cycles where the direction changed while a lot was held; lots on both sides at once | Zero opposite pairs |
| Any day | Held reads sent / skipped; stops sold past -20% (and by how much); the operator's Sells and their rule-path counterfactual | Report only |
| Any day | `long_term` net by exit reason; same-day sale fills against the printed bid | Report only |

Standing frame (CLAUDE.md section 5): the strategy has 25 trades over 9 trading days. Under 30 independent observations every number here is "insufficient". The 91% of the record from three 12 Nov lots (+$884.60) still holds.

## 7. Method, limits, not verified

- All figures marked M come from the ledger or the bot's files. The replay figures are I: a model with the assumptions in 4.0. It lacks venue cancels, the operator's sells, partial fills, R7 and the exact held-read behaviour (25 of 30 reads were skipped live; the replay assumes a read is always available, which makes live exits slower than modelled).
- The 20 Nov data ends at 13:45 ET for the replay (the book grows by the minute) and at 14:05 for the trade tables. Two lots were open at 14:05.
- The replay starts each day with the float read from `account_snapshot` at the open (18 Nov 1,459.70 after the old lots left, 19 Nov 1,459.70, 20 Nov 1,361.80). 18 Nov is a counterfactual: the bot did not trade `long_term` that day.
- Paper fills are not real-money fills. The fills of lots 88 and 89 were at or under the printed bid.
- The "first-order TSLA move needed" ignores gamma.
- I did not run the unit tests and did not change anything. I used `nice -n 19` for every script.
- Scripts and tables (read-only, may be cleared on a reboot): `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/rules-daily/A-work/` (`sim.py`, `lots.py`, `final_variants.py`, `final_variants.csv`, `trades_19_20.csv`).

Not claimed: any edge. Every setting above is a size or a plumbing choice. The strategy's own entry rule has no measured hit-rate edge (50.7% over 454 windows), and that is the cause no setting reaches.
