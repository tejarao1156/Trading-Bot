# Refutation of autopsy A (`long_term` losing trades), read-only

Written Thu 19 Nov 2026, evening ET, at HEAD `0514e49d`. Independent refuter of `A-autopsy.md`.
Nothing in the repository, the settings or the bot was changed. The only file written is this one.
The ledger (`~/.trading-bot/tbot.sqlite3`) was opened with `mode=ro` and `PRAGMA query_only=ON`. No API call, no venue call, no POST. `.env` was not read. No test run.
I rebuilt the 21 trips, the entry features, the exit accounting, the price paths and all 34 comparisons from the ledger, the 1-minute bar store and the 5-second watch files. I did not reuse A's results. I used A's `master.json` only to compare, after my own run.
Scripts: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/refA/` (`trips.py`, `feats.py`, `ext.py`, `cmp.py`, `acct.py`, `cf.py`, `rule2.py`, `ticks.py`). A reboot can clear it.
Verdicts: CONFIRMED (my number matches and the reading holds), PARTLY (the arithmetic matches but the reading, the baseline or a detail is wrong), REFUTED.
Sample rule used throughout: 21 lots is under 30 independent observations ("insufficient"). 8 losers is under 10 ("noisy"). The 21 lots come from 8 entry days.

---

## 0. The three corrections that matter most

1. **The +$285 "same-day rule" figure is real arithmetic on four hold episodes, and its sign flips if you drop one of two of them.** The six overnight lots are four episodes (6 to 9 Nov, 9 to 10 Nov, 10 to 11 Nov, 16 to 18 Nov). Without the 9 to 10 Nov episode the rule's effect is -$95. Without the 16 to 18 Nov episode it is -$275. The repository's own 20-day, 88-lot replay (CLAUDE.md, 18 Nov) says the paired same-day rule was $1,916 WORSE on all days and $304 better on dense days. A calls that "no stable sign" in section 10 and leaves both numbers out of the headline box. F1's 50% credence has no support in either sample.
2. **F8 (the held read may pass the timeout pause) does not touch the $54 of same-day stop overshoot it is sold on.** Lots 15 and 19 stopped on fresh quotes (lot 15: all 21 cycles had quote age 6 to 11 s; 92% of 19 Nov cycles had a fresh bid). The held read runs only when the chain quote is older than 30 s. The $95 lot 14 case is an overnight loss that the same-day rule already removed. F8 as written reduces none of the dollars it cites.
3. **A's friction total ($625.78, $29.80 a lot, 64% of net) is $75 above `C-costs.md` ($550.8, $26.2 a lot, 57% of net), and the difference is two winning lots, not a disagreement about losers.** Both reconcile to the ledger net +$970.20. They differ only in which cycle's mid is the "exit decision": A takes the cycle of the final order, C takes the first exit cycle. On the 8 losers both give $173.5 (11.6%). C's number is the cleaner friction figure (section 2).

Also: A's X14 (prior-15-minute move) is wrong for 4 of 21 lots (the window crosses the overnight gap). Corrected p is 0.316, not 0.928 (REFUTED row 13). A's cause label for lot 17 depends on a 0.004 point margin and on a rule order that contradicts the lot's own money identity (row 5).

---

## 1. Claim table

| # | Claim (A) | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1 | 21 round trips, 42 fills, 13 won, 8 lost, net +$970.20, 8 entry days, losers from 4 entry days (4, 9, 16, 19 Nov) | CONFIRMED | 21 / 42 / 13 / 8 / +970.20 / 8 / 4 | FIFO pairing of `long_term_fills` by contract (`trips.py`). Per-lot nets match A to the cent. |
| 2 | Entry table: DTE, delta, paid, spread, reading, minutes after open, extension | CONFIRMED | all 21 rows reproduce | `long_term_prediction` row at the entry cycle (lag 0.0 s for 21 of 21). Extension recomputed from the bar store: 1.39, 2.51, 1.35, 3.37, 0.43, 3.22, 4.41, 4.51, 1.77, 1.04, 1.73, 1.19, 2.15, 2.46, 0.49, 0.97, 2.38, 2.39, 3.98, 3.00, 3.23. Same as A. |
| 3 | TSLA moved with the side at +15 / +30 / +60 min in 13 / 12 / 14 of 21 lots | CONFIRMED | 13 / 12 / 14 | `ext.py`, fixed horizons from the entry cycle. Max difference from A's `master.json`: 0.0. |
| 4 | Cause table: overnight gap -$900.52 (60.4%, lots 7, 8, 13, 14), wrong direction -$385.26 (25.8%, lots 15, 19), late reversal -$185.13 (12.4%, lot 2), cost -$20.13 (1.4%, lot 17); total -$1,491.04 | CONFIRMED (arithmetic) | 900.52 / 385.26 / 185.13 / 20.13 = 1,491.04; shares 60.4 / 25.8 / 12.4 / 1.4 | Sums of per-lot nets. Overshoot by cause (224 / 42 / 12) and friction by cause (103.0 / 32.8 / 7.6 / 30.1) also reproduce. The labels are judged in row 5. |
| 5 | The pre-stated rules were applied consistently; lot 17 is "cost" | **PARTLY** | lot 17: TSLA at exit -0.146%; worst point in first 30 min -0.303%. If lot 17 moves: wrong direction -$405.39 (27.2%), cost $0 | (a) Rule 2 text says TSLA's move "over the first 30 minutes". A read it at the END point (deviation 0.4, chosen after the work). At the worst point lot 17 is -0.303%, well past the -0.15% line, so under the natural reading it is "wrong direction". Lot 2 stays out: worst point -0.11%. (b) The rule ORDER is the defect. Rule 2 runs before rule 3, but lot 17's mid price ROSE $10 (A's own table 6.1). "TSLA moved against the side" cannot be the cause of a lot whose option gained at the mid. "Cost" is the label that fits the money identity. A reached the right label by a 0.004 accident. (c) The -0.15% line is the strategy's ENTRY threshold. It is about 2% of premium at delta 0.3, far from any stop. Rule 4's empty "too slow" row follows from that low line. |
| 6 | Stop overshoot $278 over 7 stops (18.6% of loser dollars); $54 is 60-second cadence on lots 2, 15, 19 | CONFIRMED (arithmetic) | 278.00; 224 overnight, 42 wrong direction, 12 late reversal; 54 on lots 2, 15, 19 | (level - fill) x 100 per stop. "Cadence" is an inference, but lot 15 fell 6.40 to 5.95 in one cycle and lot 19 fell 7.85 to 7.35 in one cycle (`snaps.json`). |
| 7 | Losers: market (mid-to-mid) -$1,317.50 (88.4%), friction -$173.54 (11.6%) | CONFIRMED | -1,317.5 / -173.5 | `acct.py`. C-costs gives the same 11.6%. |
| 8 | Friction on 21 lots $625.78 (entry 109.5, exit 513.5, fees 2.80), 64% of net, 39% of gross, $29.80 a lot, "matches C's about $30" | **PARTLY** | A's definition reproduces: 109.5 + 513.5 + 2.8 = 625.8. C: 109.5 + 438.5 + 2.8 = 550.8 ($26.2 a lot, 36% of gross $1,521, 57% of net) | Reconciled in section 2. The $75 gap is lot 4 (+$87.5) and lot 12 (-$12.5). "Matches C's about $30" is a coincidence with C-M12's half-spread estimate (($0.214 + $0.386) / 2 x 100 = $30), a different measure. |
| 9 | "Delta times TSLA's move explains $519.7 of $520.0" for the 4 same-day losers; decay and IV "net to -$0.3" | **PARTLY** | delta effect -167.9, -180.4, -14.2, -157.2 = -519.7; mid -177.5, -195.0, +10.0, -157.5 = -520.0. Residuals -9.6, -14.6, **+24.2**, -0.3 | Arithmetic reproduces. The -$0.3 is cancellation. The residuals are as large as $24 per lot and cancel in the sum. Lot 17's delta effect has the WRONG SIGN (delta says -$14.2, the mid rose $10). With gamma added (+10.8, +14.2, +0.1, +11.1) and theta (-5.0, -0.7, -0.3, -0.2 per calendar day) the residuals are -15.4, -28.1, +24.4, -11.2 (sum -30.3, absolute sum 79.1). So TSLA's move explains about 94% of the 4-lot mid loss, not 99.9%. The conclusion "they lost because TSLA moved, not because the option bled" survives. The precision does not. n = 4 lots on 2 days. |
| 10 | Overnight counterfactual: the 4 overnight losers sold at the first fresh bid at or after 15:40 give +$39.48 (against -$900.52); the 2 overnight winners give -$35.26 (against +$619.72) | CONFIRMED | +39.48 / -35.26 / sum +4.22 | `cf.py`. Also checked on 5-second ticks: none of the six lots touched its +15% target or -20% stop before 15:40 on the entry day (`ticks.py`), so no earlier same-day sale was missed. |
| 11 | "The rule's net effect on these 6 lots: +$285" | **PARTLY** | 285.02 (arithmetic). Per lot benefit (counterfactual minus real): lot 6 -250.0, lot 7 +210.0, lot 8 +170.0, lot 9 -405.0, lot 13 +325.0, lot 14 +235.0 | See section 3. Robust to fill assumptions (+$265 on 15:40:00 ticks, +$195 with $0.15 slippage, +$105 with $0.30). NOT robust to the episode count: 4 independent episodes, and dropping one of two of them flips the sign. A labels it "insufficient, n=6", which is fair. It omits the contrary 88-lot replay. |
| 12 | 17 pre-stated comparisons, all reported, exact permutation over 203,490 splits or Fisher | CONFIRMED | all 17 p-values in table 7.1 and all 17 in 7.2 reproduce | `cmp.py`. Only the AUC of X6 differs (0.70 against A's 0.68; 0.73 against 0.72 in 7.2): a tie convention. |
| 13 | X14: TSLA's signed move in the 15 minutes BEFORE entry, p 0.928 (all), 0.532 (same-day) | **REFUTED** (data defect) | lots 3, 4, 5, 15 enter 2.0, 9.1, 4.8, 3.0 minutes after the open; their "prior 15 minutes" value is +4.21, +6.17, +1.96, +2.11. Corrected on the 17 lots with 15 minutes of session: losers 0.85, winners 0.18, p **0.316** | The bar store has no bar before 09:30, so "the last closed bar 15 minutes earlier" is the previous day's 15:59 bar. The feature includes the overnight gap for 4 of 21 lots. A's own `master.py` line 55 does it. The direction of the difference reverses (A: winners 1.09 above losers 1.01; corrected: losers above winners). Not significant. Not a finding either way. It is still a mistake in a "pre-stated" table. |
| 14 | Smallest p is X13 (extension from the open) 0.087; AUC 0.71; chance of a p this small among 17 looks about 79%; Bonferroni line 0.003 | CONFIRMED (arithmetic) | 0.0872; AUC 0.71; 1 - 0.913^17 = 78.8%; 0.05 / 17 = 0.0029 | `cmp.py`. |
| 15 | The multiple-comparison note is right: 17 looks, nothing is corrected, every p is descriptive | **PARTLY** | within-day permutation p for X13 = 0.41; day-level Spearman (mean extension against day net, n = 8) = -0.76, p = 0.028 | The arithmetic is right. The COUNT of looks is understated. (i) A read C and C-refute first (section 10 item 1 says so). X13 is C's M11 (extension of at least 2%); C-refute says the study already ran "about 25 cuts". The honest look count is 17 + about 25 + the 3 post-hoc cuts + the outcome table, so a p of 0.087 is even less informative than "8 in 10". (ii) The lots are not independent draws. 19 Nov alone is 7 of 21 lots. Permuting outcome labels only inside each day gives p = 0.41. (iii) The day-level view (8 days) is a different post-hoc look. It is stronger (rho -0.76) and driven by two days: 9 Nov (mean extension 4.46%, net -$360) and 12 Nov (1.32%, +$885). Not a finding. (iv) Fisher tests on 1-of-21 counts cannot reach a small p, so "17 independent looks" also overcounts a little. The direction of A's conclusion ("not a finding") is safe. |
| 16 | Post-hoc cuts (7.3): extension at least 2.0%: 7 of 8 losers against 5 of 13 winners, p 0.067, net -$668.57 (12 lots) against +$1,638.77 (9); a 3% cap would gain $68 on all 21 and lose $67 on the same-day 15 | CONFIRMED | -668.57 / +1,638.77; 3% cut -67.92 (7 lots); same-day 3% cut +67.48 (4 lots) | `ext.py`. Note: lot 20 sits at +3.002%, so a "<= 3.0" line excludes a +$39.87 winner by 0.002 points. And the "outside the cut" 2% figure is dominated by 12 Nov (+$884.60 of +$1,243.91 on the same-day lots). |
| 17 | F3 (3% extension cap) is in dead family `direction_filters_on_tape` and needs a `stated_reason` | CONFIRMED | `DEAD_FAMILY_MATCH["direction_filters_on_tape"]` is any condition on `move_from_open_pct`, `vwap_gap_pct` or `session_range_pos` (`vocabulary.py` line 284-285). `schema.py` lines 946-947 refuse a rule in a dead family without a `stated_reason`. | `docs/audit/research/dead-families.json` (9 families). The file's `dead_until_kind` for this family is `new_data_tier`, so the code is looser than the file: a stated reason is enough to register. A's remark that "the reason is weak" is right. The values +3.0 and -3.0 are on the feature grid; a rule may hold 3 conditions. |
| 18 | F3's forward test is buildable as described (pre-register 3.0% now; what-if re-cut; loop rule `long_term@ext3`; pass line: beats the control by more than $20 a trade over at least 30 independent windows, with at least 30 in the 3% bucket) | **PARTLY** | see section 4 | The rule can be written. The test as described is not a usable test. (a) The pass line is not the loop's own gate. The loop judges by S5/S6 (a one-sided p, a stretch and quartile check, list C), not by "$20 a trade". (b) It has no power. Ledger LL26: minimum detectable effect $88 at n = 50 and $51 at n = 150, at sd about $210 a trade. At n = 30 the standard error is about $38, so a $20 line is cleared about 30% of the time with ZERO true effect. (c) Part (a) grades the what-if rows (1-hour mark). C-M13 found those agree in sign with real outcomes on 15 of 21 lots (rank correlation 0.38), and A's own item 12 says 78.7% of 19 Nov what-if exit bids are carried copies. (d) The bucket holds 7 of 21 lots (0.6 lots a day if the mix holds), so 30 windows in the bucket is at least 10 weeks (my estimate). (e) A cap at 3% touches ONE of the two "wrong direction" lots it is aimed at: lot 15 has extension 0.49%. |
| 19 | F1 (keep same-day; forward test `long_term@base` against `long_term@overnight` in the nightly loop; credence 50% that same-day beats overnight) | **PARTLY** | seed file exists and carries a `stated_reason`; no loop database exists; the registry holds 8 rules and none is a seed | `rules/seed/long_term@overnight.json` carries the `stated_reason` (checked). `~/.trading-bot/rules/registry_log.jsonl` has 8 `registered` lines (6 `long_term@` entry rules, 2 `opening_drive@`), none of the seeds. No `rule_loop.sqlite3` exists, so the loop has never run. A says all this. Missing from A: LL32 (single-session tests cannot judge overnight holds; the only consecutive data is 59 sessions in one rally); LL30 (the recorded book cannot replay `long_term` entries: 30 to 308 of 390 chain minutes a day); and the 29-DTE picks come from the warm tier, which is a carried copy about 84% of the time (C-costs 4.1), so the loop would not price them. The 50% credence also sits against the 88-lot replay (correction 1). |
| 20 | F8 cuts stop overshoot (-$54 on three same-day stops) and the blind-stop type of loss (about $95, lot 14); small dollars but plumbing | **REFUTED** (as justified) | lot 15: all 21 cycles fresh (age 6.4 to 11.0 s), bid 6.40 then 5.95 in one cycle, level 6.28. Lot 19: one stale row (57 s, bid 7.85, level 7.44), so no stop was missed; the next fresh row was 7.35. Lot 2 (4 Nov) predates the held read. 19 Nov: 309 of 335 cycles had a fresh bid (92.2%, C-refute row 7). | The held read (N23 P2) acts only when a held lot has no chain quote fresher than 30 s. On the days of the $54 the quotes were fresh. The overshoot there is the one-minute cycle. The between-cycle exit note, not N23 P2, is the lever. The $95 on lot 14 is an overnight, 17 Nov loss and cannot recur under the same-day rule. F8 may still be worth building for data honesty. It removes none of the dollars A cites. |
| 21 | Top 3 are F1, F3, F8 | **PARTLY** | A's own credences: F1 50%, F8 25%, F7 15%, F5 10%, F3 8% | F3 is #2 in the list but 5th by A's own credence. A also says (credence 85%) that no entry filter built from these 21 lots will survive 30 more windows, and then ranks an entry filter #2 because it has "the only signal" (p 0.087 of 17 looks, row 15). F8's rank rests on row 20. |
| 22 | Same-day lots: TSLA's first-30-minute move median -0.67% for losers against +0.68% for winners (outcome variable, not a predictor) | CONFIRMED | -0.665 / +0.68 | `rule2.py`. A labels this correctly as known after entry. |
| 23 | F2 figures: bid gain at 15:40 for the overnight lots: losers +1.5%, 0.0%, -0.7%, -4.0%; winners -1.6%, -2.2% | PARTLY | last fresh bid at or before 15:45: lot 13 +1.5%, lot 7 0.0%, lot 8 -1.4%, lot 14 -3.3%; lots 6 and 9 -1.6%, -1.1%. First fresh bid at or after 15:40: +3.5, +1.7, +0.7, -2.0; -2.7, -1.1 | Three of the six differ by 0.6 to 1.1 points from A (lots 8, 9, 14). Conclusion unchanged: no variable at 15:40 separates 4 losers from 2 winners (n = 6). |
| 24 | Lot 14 on 17 Nov: watch saw 6.00 at 09:30:51 (stop 6.04); the exit stage was blind; a stop near 6.00 would have lost about $95 less | CONFIRMED | stale snapshot 5.65 (age 837 s) at 09:30:02; 8 fresh rows of 381 on 17 Nov (2.1%); sold 5.05 on 18 Nov | `path1314.py`. Hindsight caveat: the bid recovered to 7.00 by 15:31 on 17 Nov. |
| 25 | Lots 13 and 14 are "overnight gap (2 nights)": gaps of -0.67% and -1.34% against | PARTLY | lot 13: bid 9.25 (16 Nov close), 9.65 (17 Nov 15:31), 6.75 (18 Nov 09:30:52). Lot 14: 6.65, 7.00, 4.80. | The first night did no lasting damage. Both lots RECOVERED on 17 Nov. About $265 of lot 13's $290 and about $195 of lot 14's $250 came across ONE night (17 to 18 Nov: TSLA close 380.11 to open 385.19, +1.34% against puts, opening spread $1.00). The "overnight gap" label holds. "Two nights" overstates it. |

**Counts: 25 claims. CONFIRMED 13 (rows 1, 2, 3, 4, 6, 7, 10, 12, 14, 16, 17, 22, 24). PARTLY 10 (rows 5, 8, 9, 11, 15, 18, 19, 21, 23, 25). REFUTED 2 (rows 13, 20).**

---

## 2. Friction: which is right, $625.78 (A) or $550.8 (C-costs)?

Both identities close to the ledger net. Check: A 1,596.0 - 109.5 - 513.5 - 2.8 = 970.2. C 1,521.0 - 109.5 - 438.5 - 2.8 = 970.2.

| Item | A | C | Difference |
|---|---|---|---|
| Entry crossing, 21 lots | 109.5 | 109.5 | 0 |
| Fees | 2.80 | 2.80 | 0 |
| Exit crossing, 21 lots | 513.5 | 438.5 | +75.0 |
| Mid-to-mid move | +1,596.0 | +1,521.0 | +75.0 |
| 8 losers (all three terms) | 173.54 | 173.5 | 0 |
| 13 winners | 452.2 | 377.3 | +75.0 |

The whole $75 is two winning lots with a retried exit:

- **Lot 4** (5 Nov put, target). Book cycles 09:42:04, 09:43:04, 09:44:05: bid 11.85, 12.00, 12.70. The venue declined three limits and paid 11.60. A takes the mid of the LAST cycle (12.85): exit crossing $125.0. C takes the FIRST cycle (11.975): $37.5. Difference +$87.5. C-costs 3.2 notes the book bid was never sellable on the venue ("the venue never showed a bid at the book level"). So A charges the book's later rise as friction.
- **Lot 12** (12 Nov call, target). The quote carried a stale copy from 15:41 to 15:58 (age 780 to 1,020 s). The fresh row came at 15:59:06 (mid 9.075). A uses 9.075: $17.5. C uses the first cycle's 9.2: $30.0. Difference -$12.5. Here A's choice is the better one.

My ruling. Neither is wrong arithmetic. For "what did crossing the spread cost", the decision-cycle figure (C) is the standard one, and A's lot 4 is the largest single item in A's own "net slippage $123.0" (A section 6.1 says "lot 4 alone is $110"). Use **$550.8 (26.2 a lot, 57% of net, 36% of gross)** as the friction number, and state that a retried exit adds book-versus-venue drift that is not spread. For the loser dollars (the question of the study) the two agree at $173.5, 11.6%. A's sentence "It matches C's 'about $30'" compares a realised crossing cost with C-M12's half-spread estimate. C-costs's own structural total is $615 ($29.3 a lot).

---

## 3. The +$285 counterfactual in detail

Reproduced: real overnight lots -$280.80; same-day at the first fresh bid at or after 15:40: +$4.22; difference +$285.02.

| Lot | Entry day | Real net | Sale at first fresh bid at or after 15:40 (net of $0.13) | Benefit of same-day |
|---|---|---|---|---|
| 6 | Fri 6 Nov | +224.86 | -25.13 | -249.99 |
| 7 | Mon 9 Nov | -195.13 | +14.87 | +210.00 |
| 8 | Mon 9 Nov | -165.13 | +4.87 | +170.00 |
| 9 | Tue 10 Nov | +394.86 | -10.13 | -404.99 |
| 13 | Mon 16 Nov | -290.13 | +34.87 | +325.00 |
| 14 | Mon 16 Nov | -250.13 | -15.13 | +235.00 |

| Episode | Benefit | Total without it |
|---|---|---|
| 6 to 9 Nov (lot 6, weekend) | -250.0 | +535.0 |
| 9 to 10 Nov (lots 7, 8) | +380.0 | **-95.0** |
| 10 to 11 Nov (lot 9) | -405.0 | +690.0 |
| 16 to 18 Nov (lots 13, 14) | +560.0 | **-275.0** |

- Four episodes, two lost nights and two won nights. The sign of the total depends on keeping both lost nights.
- Fill sensitivity: +$265 (5-second ticks at 15:40:00), +$195 (every sale $0.15 under the printed bid; the two real flatten sales on 19 Nov were $0.03 and $0.15 under), +$105 ($0.30 under). The sign holds. The size is soft.
- No lot hit a target or a stop before 15:40 on its entry day at 5-second resolution (max bids 10.30, 9.50, 7.80, 9.60, 10.80, 7.60 against targets 10.58, 10.35, 8.45, 10.41, 11.39, 8.68).
- The cause table counts only losers, so "overnight gap 60%" is a loser-only share. The same cause made the two overnight winners (+$619.72). Net of all six overnight lots: -$280.80. The honest sentence is "four overnight nights, two against and two for".
- Against it: CLAUDE.md (LONG-TERM-SAME-DAY, "Not claimed") records a 20-day, 88-lot replay in which, paired on the lots the rule changes, same-day is $1,916 worse on all days and $304 better on dense days. 6 real lots and 88 replay lots point in opposite directions. Neither is a finding.

---

## 4. The top three, one by one

| Candidate | Dead family? | Buildable as described? | What is wrong |
|---|---|---|---|
| F1 keep same-day; test against `long_term@overnight` | `exit_tuning_on_current_entries` flags it (its exit differs from the derived base); the seed has a `stated_reason`. A is right. | Needs registration (not done) and the nightly runner (never run: no `rule_loop.sqlite3`). Then at least 30 exposure sessions, so at least 6 weeks. LL32 and LL30 limit what the replay can say about overnight holds and 29-DTE picks. | Credence 50% against an 88-lot replay (section 3). |
| F3 3% extension cap | CONFIRMED in `direction_filters_on_tape` by the predicate. | Rule: yes. Test: no (row 18). | Aimed at "wrong direction" but lot 15 has 0.49% extension. In sample worth about $0 on the same-day set. Duplicates the record-only chart gate and six registered entry rules (below). |
| F8 held read passes the timeout pause | Not a dead family. | Q11 is the operator's word; P2 is a module constant change. | Does not reach the dollars it cites (row 20). |

---

## 5. Missed

1. **X14 contamination** (row 13). 4 of 21 lots, in both the all-lots and the same-day table.
2. **Clustering.** 19 Nov is 7 of 21 lots. Lot-level exact p-values treat them as independent. Within-day permutation of X13 gives p 0.41. The day-level view (n = 8) gives rho -0.76, p 0.028, a new post-hoc look driven by 9 Nov and 12 Nov. A mentions "4 entry days" but computes nothing at day level.
3. **Leave-one-episode-out and the contrary 88-lot replay** (section 3). Not in A's box or in F1.
4. **The friction definition choice** (section 2): a retried exit's drift is not spread.
5. **F8's link to the overshoot** (row 20). A cites C-refute for "5 of 30" but not C-refute's 92% fresh-bid share on 19 Nov, which answers it.
6. **Earlier work on the same idea.** (a) `docs/audit/research/entry-exhaustion-filter-2026-11-09.md`: the bot already has a record-only chart gate (`chart_gate_mode` = record, with an "exhausted move" term, RSI at 75 or over) that logs a would-veto every cycle. On 9 Nov the note found it would veto 64% to 99.6% of cycles on the 4 trading days then and, of 5 checkable entries, would have blocked 4, including the two best winners. That log is a free, larger forward sample than 21 lots. (b) The registry already holds six `long_term@` entry-condition rules registered 19 Nov 06:19 (`range_high_calls`, `range_low_calls`, `vwap_above_calls`, `impulse_calls`, `impulse_fade_puts`, `inverse`); `trial_count.json` high-water is 94. A new `long_term@ext3` adds a trial. A cites none of this.
7. **The power of the proposed test** (row 18, LL26).
8. **Lot 17's mid rose $10** (row 5): the rule order, not the 0.004, is the defect.
9. **Lot 20 at +3.002%** sits on the 3% line (row 16). Whether "3%" is `>` or `>=` moves a $39.87 winner.
10. **"Two nights" for lots 13 and 14** (row 25).
11. **A's blind was not blind** (A says so in section 10 item 1). X13 was C's M11, so its place in the "pre-stated" list was chosen by sight of C. This is disclosed, but the multiple-comparison note does not carry it into the count of looks.

---

## 6. Not verified by me

- I did not replay the exit code. Counterfactual sale prices are printed fresh bids from `position_price_snapshot` and the 5-second ticks, with a flat $0.13 fee.
- I did not check A's postmortem-based IV figures for lots 7, 8, 13, 14 (rows are `partial`).
- I did not re-run the 20-day replay quoted in CLAUDE.md. I cite its numbers as the repository states them.
- The 30%-false-pass figure in row 18 is my arithmetic from LL26's sd of about $210 (a normal approximation, one-sided, SE = 210 / sqrt(30) = $38). The real sd of the arm-minus-control difference is smaller because the arms overlap, so the false-pass rate is lower than 30%. The MDE point stands: $20 is far below what 30 windows can resolve.
- "At least 10 weeks" for the 3% bucket is my estimate from 7 of 21 lots and about 1.75 lots a day.
- I did not read all of the research ledger. I read the `LL4` to `LL6`, `LL22`, `LL26`, `LL30` to `LL32` rows and searched it for "exhaust", "chase" and "extension" (no hit outside the 9 Nov note).
