# Refutation of gap audit C (`long_term`), read-only

Written Thu 19 Nov 2026, about 16:30 ET, at HEAD `0514e49d`. Independent refuter. Nothing in the repository, the settings or the bot was changed except this file.
The ledger was opened with `mode=ro` and `PRAGMA query_only=ON`. The local API was read with GET only. No venue was called. `.env` was not read.
Every number below was recomputed from the ledger (`long_term_fills`, `trade_postmortem`, `position_price_snapshot`, `long_term_*_shadow`, `rejection`, `long_term_decision_features`), the 5-second watch files (`~/.trading-bot/held_watch/`), the 19 Nov option-book parquet and `logs/tbot.err.log` (19 Nov lines only).
Scripts: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/refC/` (`t1.py` trades, `t3.py` fresh share, `t7.py` to `t14.py` replays). A reboot can clear it.

Labels: **my replay** means a rule replay I wrote from `giveback_fraction_trigger` and `long_term_exits.decide` (target +15% of the price paid, stop -20%, flatten at the first fresh bid at or after 15:40, sale at the bid minus $0.13 fees, no exit concession). It is in-sample, hindsight and optimistic about fills. It is a tool to test the other agent's baselines, not a finding. n is far below 30 everywhere (CLAUDE.md section 5).

---

## 0. The three corrections that matter most

1. **The give-back evidence is real in sign and wrong in size and in regime.** Agent C's "real +$447 to shadow +$154 on 7 lots" and the N15 brief's "+$415 to +$25 on 12 lots" are consistent with each other (different lot sets, same sign; I reproduced both to the dollar). Neither is valid under the same-day rule that has been live since 19 Nov: 2 of C's 7 lots and 4 of N15's 12 are overnight lots whose real result (for example C 390, +$394.86 at the next open) cannot recur. Re-based to the same-day rule on all 21 lots, every give-back setting still loses to "no give-back" ($184 to $687, by read cadence), but 100% of that comes from the three 12 Nov winners (a late rally). On 19 Nov alone, the one day with today's data quality, the $5 / 25% setting costs $12 and the 10% gate costs $159. **The plan's advice "A35 gave back the least" is an artefact of one overnight lot (C 390, +$395); re-based it is the worst setting.** Meaning for tonight: shadow only is still the defensible answer, but the reason is "no setting helps in sample and the sample is 5 to 8 days", not "the rung costs $293".
2. **"$600 to $800 of the $970 is late-sale luck" is a one-sided adjustment.** The $780 is true arithmetic (first fresh +15% touch to sale) at 5-second resolution. About $490 of it survives at the bot's 60-second cadence on the three 12 Nov lots, and it is hindsight on one late rally. The same blind exit stage also cost money the other way (stops through gaps, three early manual sales, overnight gaps). A clean-rules replay of all 21 entries (same-day, prompt target, stop, flatten) gives $998 (5-second ticks), $1,323 (60-second ticks) or $1,798 (engine-visible bids) against the real $970. Without 12 Nov it gives +$709 to +$844 against the real +$85.60. So the luck adjustment is not "$780 lower"; the honest statement is only that 8 days cannot show an edge.
3. **"Late entries lose" and "break-even 61% vs 56%" are artefacts of overnight lots.** Late entries (after 11:30, n=9) are -$248.18 real. Three of the nine are overnight lots (6, 13, 14). Under the same-day rule they replay to +$85 (engine-visible bids) or -$10 (60-second ticks). Of the 7 real stops, 4 are overnight stops (lots 7, 8, 13, 14) that the live rule cannot produce; under same-day the 21 lots end 10 target / 3 stop / 8 flatten, so "win rate on decisive exits" is the wrong lens.

---

## 1. Claim table

Verdicts: CONFIRMED (my number matches), PARTLY (arithmetic matches but the reading, the baseline or a detail is wrong), REFUTED (the claim does not hold).

### 1.1 The trade list (task point 1)

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1 | 21 real round trips, 42 fills, 8 entry days | CONFIRMED | 21 pairs, 42 fills, no open leftover, 8 entry days | FIFO pairing of `long_term_fills` by contract (`t1.py`). `trade_postmortem` has 21 `long_term` rows. |
| 2 | Net +$970.20 after fees, 13 wins, 8 losses, gross +$973.00, fees $2.80 | CONFIRMED | +970.20; 13 / 8; 973.00; 2.80 | `t1.py`. Per-trade lines match C section 2 for all 21 lots. |
| 3 | 91% of net from three 12 Nov call lots (+$884.60); the other 18 lots +$85.60 | CONFIRMED | 884.60 = 91.2%; 85.60 | Lots 10, 11, 12: 334.86 + 224.87 + 324.87. |
| 4 | Since 13 Nov 9 lots -$638.17; today's 7 lots -$97.91 | PARTLY | -638.17; -97.91 | Both reproduce. "Since 13 Nov" is a cut that starts the day after the best day and includes two overnight lots (13, 14). Today's 7 lots are the only lots under the live same-day rule. |
| 5 | Entry-day t = 0.74, per-trade t = 1.0, about 93 trades for t = 2.1 | CONFIRMED | 0.739; 1.002; 92.2 | Per-day mean +121.28, sd 464.45. Bootstrap 95% interval of the day mean: -180 to +422. Per-trade t ignores that trades within a day are correlated. |
| 6 | M1 by exit reason (9 target +2,153.76; 7 stop -1,470.91; 3 manual +224.60; 2 flatten +62.75) | CONFIRMED | same | Reasons read from `order_events.meta.reason`. |

### 1.2 Exit-stage blindness (task point 2)

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 7 | Fresh bid on 6% to 21% of cycles for lots 9 to 14; 92% on 19 Nov | CONFIRMED | lots 9 to 14: 7, 17, 16, 21, 7, 6%; 19 Nov 309 of 335 = 92.2%; all other lot shares match M7 | `position_price_snapshot`, fresh = `quote_age_s` at most 30 (`t3.py`). |
| 8 | Held read on 19 Nov: 30 needed cycles, 5 usable, 25 skipped "breaker open"; 1,336 snapshot failures; 55 breaker-closed lines; 26 "HELD READ" cycle errors | CONFIRMED | 30 / 5 / 25; 1,336; 55; 26 | `log19.txt` from `logs/tbot.err.log` 19 Nov lines. |
| 9 | "The exit stage was blind on most cycles for 6 of 21 lots" is a live gap | PARTLY | All 6 lots (entered 10, 12 and 16 Nov) predate R4 (merged the night of 17 Nov) and HELD-WATCH-ACT (live from the 18 Nov restart) | On 19 Nov the 25 skipped cycles had no measured late exit (C says so). The blindness C measures is history that the 18/19 Nov code already addressed in part. |
| 10 | Also missed: on 17 Nov P 350 12-04 (lot 14) printed 6.00 at 09:30:51 (stop level 6.04) on the 5-second watch; P 360 never reached its stop that day | (added) | lot 14 would have stopped at about 6.00 on 17 Nov, against 5.05 on 18 Nov; the bid then recovered to 6.95 by the close | `held_watch/2026-11-17.jsonl`. Shows the blind stage cost lot 14 about $95 on that path and is also why the open print is not a safe signal (C's M5). |

### 1.3 Payoff geometry (task point 3)

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 11 | Win rate on decisive exits 56% (9 of 16) | PARTLY | 9 / 16 = 56.3%; Wilson 95% interval 33% to 77% | 4 of the 7 stops are overnight (7, 8, 13, 14); 3 of 9 targets are late 12 Nov sales. Under the same-day replay the mix is 10 target / 3 stop / 8 flatten, so flatten is the modal exit. |
| 12 | Break-even win rate about 61% (186 / (186 + 120)) | PARTLY | arithmetic 60.8% | The stop side uses realised losses (two of the five stops, lots 7 and 8, are overnight stops); the target side is nominal (target sales on 5 to 12 Nov filled on average about $0.23 under the bid the rule read: lot 4 sold at 11.60 on a read of 12.70). A nominal stop of -20% of $7.99 is $160, giving 57%. The metric also ignores the flatten exit. |
| 13 | Exit spread 1.8 times entry spread ($0.386 against $0.214) | PARTLY | 1.81; median ratio 1.75; **without the three open-gap exits (1.20, 1.00, 0.70) the exit mean is 0.289 = 1.35 times** | `fill.spread_at_fill`, 21 and 21, none estimated. The three outliers are overnight open exits the same-day rule removes. |

### 1.4 The "$780 of late-sale luck" (task point 4)

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 14 | Sale fill minus first fresh +15% touch bid sums to $780 over nine lots, $595 on the three 12 Nov lots | CONFIRMED | first-touch bids 8.50 / 5.75 / 6.60; excess 215 + 150 + 230 = 595 | Watch ticks on 12 Nov (`t10.py`). The touch is a real stamped quote (age 1 to 2 s) and a real move: the 15:08 one-minute TSLA bar has open 389.81 and high 398.29. |
| 15 | Was the touch a price the bot could sell at? | PARTLY | at the bot's 60-second cadence the mean excess is **$492, not $595** (C 405 $179, C 415 $134, C 410 $179; first-touch bid ranges 8.50 to 10.15, 5.75 to 6.55, 6.60 to 8.20 over read phases) | (a) On 12 Nov the exit stage had no fresh quote 15:08 to 15:41 for all three lots and `held_watch_mode` was `publish` only, so the bot could not sell on it. (b) The touch came in a spike with bid 8.50 / ask 10.00 ($1.50 wide); C 415 sat exactly on its +15% bid 5.75 for one tick and fell to 5.30 nine seconds later. (c) About 18 of C 410's 50 minutes were not blindness: the 15:41:34 target order "did not fill; cancelled" and the retry was "skipped: 1.7s of the 30s cycle left"; it sold at 15:59:24, 36 seconds before the bell. (d) Lot 9's +$60 is a fill $0.60 above the read bid at the 11 Nov open, not a delay. (e) It is hindsight on one late rally. |
| 16 | "80% that $600 to $800 of the $970 is late-sale luck" (C2) | **REFUTED as a net statement** | clean-rules same-day replay of all 21 entries: **+$998** (5 s ticks), **+$1,323** (60 s ticks), **+$1,798** (engine-visible bids), against real +$970. Without 12 Nov: +$709 / +$744 / +$844 against real +$85.60 | The adjustment takes the favourable deviations off and leaves the unfavourable ones on (overnight stops, three early manual sales, stop overshoot about $278 at best). Prompt rules also assume bid fills with no concession (about $15 to $25 a sale). The true statement is that 8 days cannot separate skill from one rally. |

### 1.5 The give-back finding (task point 5)

Source rows: `long_term_giveback_shadow` (14 rows). I reproduced N15's table exactly with the same rule: real +$415 on 12 closed lots (lots 8 to 19), rule A ($5 gate, 25%) +$25, rule D (+10% gate, 25%) +$65, A35 ($5 gate, 35%) +$360, B35 (10% gate, 35%) -$10 (`t13.py`).

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 17 | Shadow fired on 7 of 14 rows, raw +25, +15, +5, +15, +75, +5, +14 = +$154; real net on those 7 lots +$447.09; saves 2 losers (+$500.26), cuts 5 winners (-$793.35) | CONFIRMED | 154; 447.09; the two saved losers are lots 13 and 15 | Shadow table and ledger. Raw shadow gain is gross and bid-to-bid; real is net after fees (a $1 mismatch only). |
| 18 | "Matches the N15 brief ($25 against $415 on 12 lots)" | PARTLY | C: 7 lots, -$293 (net) / -$294 (gross). N15: 12 lots, -$390 | Same sign, different sets. Reconciliation: N15 adds lot 8 (400C 9 Nov, rule fires +$20 against a -$165 stop: +$185) and lot 10 (405C 12 Nov, fires +$10 against +$335: -$325), both missed by the shadow rows (400C opened before the shadow existed; the 405C row records a peak of 7.05, below the 7.30 paid). N15 leaves out the two lots open at 15:20 (335P, 300P: -$44). -294 + 185 - 325 + 44 = -390. |
| 19 | Are the replays valid under the same-day rule? (task question, not a claim of C) | **No, neither** | see table 1.5a | Overnight lots in the sets: C's 390C (+$394.86) and 360P 16 Nov (-$290.13); N15's 400C, 390C, 360P and 350P of 16 Nov. Their "real" outcomes were made at the next open and cannot recur. |
| 20 | "A35 gave back the least on the 12 lots" (plan Q12 advice, from the N15 brief; not C's claim) | **REFUTED after re-basing** | A35 minus A on the 12 lots is +$335, and all of it is lot 9 (390C, overnight +$395) not firing at 35%. Re-based, A35 is the worst setting (table 1.5a) | `t13.py`, `t14.py`. |
| 21 | C14: "20% credence that give-back at $5 / 25% improves P&L; do not let it act at the PROFIT-TURN dials" | PARTLY | direction supported; size and cause not | Table 1.5a. Insufficient: the rung fired on 5 independent days. |

**1.5a Same-day re-based totals (my replay, gross of nothing but $0.13 fees, bid fills).** "No GB" is the strategy's own rules with no give-back.

| Lot set | Data the replay sees | No GB | A $5 / 25% | D 10% / 25% | A35 $5 / 35% | B35 10% / 35% |
|---|---|---|---|---|---|---|
| All 21 lots | engine-visible fresh bids (1 a minute, as the engine saw them) | 1,798 | 1,206 | 1,344 | 1,111 | 1,264 |
| All 21 lots | watch ticks sampled at 60 s | 1,323 | 796 | 1,099 | 751 | 1,049 |
| All 21 lots | watch ticks at 5 s | 998 | 491 | 814 | 436 | 834 |
| N15's 12 lots (8 to 19) | engine-visible | 1,188 | 568 | 738 | 498 | 663 |
| 18 lots without 12 Nov | engine-visible | 844 | 942 | 685 | 847 | 645 |
| 18 lots without 12 Nov | 60 s ticks | 744 | 627 | 685 | 587 | 640 |
| 18 lots without 12 Nov | 5 s ticks | 709 | 377 | 575 | 327 | 605 |
| **19 Nov only (7 lots, dense book, 92% fresh)** | recorded book | **300** | **288** | **141** | **253** | **101** |

Reading:
- The harm of rule A against no give-back: -$592 / -$527 / -$507 on all 21 lots. The three 12 Nov winners alone: -$690 / -$410 / -$175. Without them: +$98 / -$117 / -$332. The sign outside 12 Nov depends on how often the rung sees a bid.
- On 19 Nov alone A costs $12: it saves C 410 (stop -$190 became +$15, +$205) and cuts P 360 (+$230 target became +$75, -$155), P 335 (-$50) and P 300 (-$12). The 10% gate costs $159 (it cuts P 360 and keeps nothing else).
- The mechanism is plain: a $5 gate on a $760 contract is +0.66%. A bid that ticks $0.05 above the price and drops two cents arms and sells a lot that would reach +15% to +60%. That is why the 12 Nov winners are cut to +$10 to +$15.
- Under the same-day rule the rung's real work is a lot like 19 Nov's C 410: a loser that spikes and falls. One day, one lot. Insufficient either way.
- Which lots, which prices (A, snapshots): 400C 9 Nov +$20, 390C +$25, 405C +$10, 410C-12Nov +$15, 360P-16Nov +$5, 410C-19Nov +$15, 360P-19Nov +$75 (bid 8.35 at 11:54), 335P +$5, 300P +$14.

### 1.6 Manual sales and the same-day replay (task point 6)

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 22 | Manual sales +$224.60; the rules would have made +$604.7 (n=3) | PARTLY | +154.9, +219.9, +229.9 = +604.6 on the dense 19 Nov book | P 355 target 10:57 at 10.70; P 350 target 12:13 at 11.65; P 360 target 12:04 at 9.90. Hindsight, one down day. **It treats the lots as independent, but cash was binding.** `rejection` shows buying power $355 while P 355 was held and $424 to $589 with one lot held (R14: "cost $910 exceeds buying power $355"). Lot 17 (cost $945) was bought at 10:46 only because lot 16 had been sold at 10:30. Lot 18 (cost $760) was bought at 11:23 only because lot 17 had been sold at 11:00. Holding 16 to 10:57 and 17 to 12:13 would have had R14 / R15 refuse the 10:46 and 11:23 entries. The $380 difference is not additive. C's own M10 says "19 Nov entries were mostly one lot at a time". Also: no exit concession, which was $10 to $40 a sale on target exits. |
| 23 | Same-day replay on the 6 overnight lots: +$4.40 against -$280.80 | PARTLY | lots 6, 7, 8, 9, 13, 14: -25.1, +14.9, +4.9, -10.1, +34.9, -15.1 = +4.4 | n=6, 4 days. No concession: the two real flatten sales filled $0.15 and $0.03 under the printed bid. **One-sided citation:** CLAUDE.md LONG-TERM-SAME-DAY records a 20-day replay with no stable sign: overnight holding ahead (all days +$1,939 against -$56; dense days +$1,276 against +$611); paired on the lots the rule changes, same-day is $1,916 worse on all days and $304 better on dense days. C writes "this matches the plan's own re-pricing" and leaves that out. |

### 1.7 Other measured claims I checked

| # | Claim | Verdict | My number | Evidence |
|---|---|---|---|---|
| 24 | Late entries (after 11:30, n=9) lose -$248.18; no entry after 11:30 "arm" (C8, C20, C21) | **REFUTED under the same-day rule** | real -248.18; same-day replay +$85 (engine-visible) / -$10 (60 s ticks); early 12 lots +$1,714 / +$1,334 | Lots 6, 13, 14 are overnight (real +224.86, -290.13, -250.13; replay -25.1, +34.9, -15.1). The real split is correct arithmetic (12 early +$1,218.38) but it measures the old regime. It is also one of about 25 cuts, with the 11:30 threshold chosen after looking. The family `time_of_day_alone` is dead; the proposal carries no stated reason. |
| 25 | 29-DTE lots: 0 of 5 rule-target exits; -$52.65 | PARTLY | rule-only replay of the five: +$260 (two target hits, one stop, two flatten) | The gap is mostly the three manual sales (see 22 for the capital caveat). One day. |
| 26 | Postmortem decomposition (12 complete rows) | CONFIRMED | gross 760.00; move +857.39; vol +287.69; decay -25.37; spread -285.00; venue fill -125.00; unexplained +50.29; fees 1.62 | `trade_postmortem`. |
| 27 | Fills against the touch: "14 fills with a touch"; "no sign of paper flattery" | PARTLY | 28 fills have a touch (14 sells, 14 buys); sells 0.104 under the touch bid, buys 0.054 under the ask (reproduced) | 6 of 14 sells filled above the touch bid (the open exits at +0.60 and +0.25 +0.25 among them); 5 of 14 buys filled below the ask (up to $0.40). Mixed, so "no sign" is too strong; also too weak to say flattery. |
| 28 | R21 refused 194 rows, all with R14 and R15; R20 refused 0 | CONFIRMED | 194; alone 0; R20 0 | `long_term_prediction.refusing_rule`. |
| 29 | Entry quote ages 65 s (P 355) and 129 s (P 300) of 9 recorded | CONFIRMED | entry cycles 09:56:03 = 65.2 s, 14:39:47 = 129.1 s; others 7.8 to 12.6 s | `long_term_decision_features`. |
| 30 | C4: `docs/long-term.md` says stop 0.25 and 2 fires a day; live is 0.2 and 10 | CONFIRMED | lines 79 and 81 of `docs/long-term.md`; `config_cache.json` 0.2 and 10 | |
| 31 | C13: the screen shows the mark; the target tests the bid; this contributed to the 12:02 sale (70%) | PARTLY | on 5 s ticks the P 360 mark peaked +18.1% at 11:53:47 while the bid peaked +13.8%; at 11:54:10 the mark was +14.8% | Unprovable with n=1. He wrote "almost 14.5". A mark of +17% to +18% would have shown a figure past +15%, which fits his words worse than a bid-based figure. |

---

## 2. The top 5 enhancements (task point 7)

| # | Enhancement | New? | Safe under CLAUDE.md? | Dead family? | Needs his word? | Verdict |
|---|---|---|---|---|---|---|
| E1 | Daily "fresh-quote share while held" and a `blind_exit` tag on sales | **Not new.** Enhancement report `ch5-crash.md` row CRASH-13 already says: count per session the cycles when a held lot's quote is older than 30 s, record the first fresh bid after each and its delay (verdict "DO (metric)"). The plan's F2 also measures held reads Friday. | Record-only is fine, **but it cannot be built as C describes**: `tests/test_nothing_reads_the_position_price_snapshot.py` bans any SELECT of `position_price_snapshot` anywhere in `src/` (and any mention in the risk or web layer). CRASH-13 names this ("a test bans any reader of that table"). C does not. It needs an offline script (`scripts/`) or a deliberate change to that guard. | No | No (record-only), but a guard change needs a reason on record | PARTLY |
| E2 | "Policy grade": replay the strategy's own target, stop and flatten on the recorded book for each what-if row | **Largely exists.** The nightly rule loop (`shadow_learning/rules/research/replay.py`) runs `long_term_exits.decide` on the recorded book. Seeds `long_term@base`, `@overnight`, `@target20`, `@trendhold`, `@one_a_day` exist in `rules/seed/`. The loop has not run yet (no `rule_loop.sqlite3`). C does not mention it. | Shadow only is allowed by his 14:18 ET words. | Touches `exit_tuning_on_current_entries` only as a grade, not a rule. | No | PARTLY. Also: a gate of "at least 90% fresh minutes" would NULL almost every row before 18 Nov (ledger LL30: 30 to 308 of 390 chain minutes on the entry days). |
| E3 | Let the held read pass the 30-second timeout breaker, never the 429 breaker | **Already tonight's plan.** N23 P2 / Q11 in `docs/PLAN-2026-11-19-EVENING-BUILD.md` (rows 173 and 204), "no silent default". | Changes R4's breaker use on the paper exit path; module constants, not locked to paper (the plan says so). | No | Yes, and it is already asked (Q11) | PARTLY. Does it match the design? **Mostly, with three differences.** (1) P2 gives the held read **its own timeout-only pause** (`_open_transient`, `held_hold_reason`), so an outage stops it; C says "one request a cycle" with no own pause and costs "8% of a cycle" in an outage. (2) P2 keeps **a 5xx as well as a 429** blocking; C names only the 429. (3) C omits **P1** (pause after 8 timeouts in a row, not 3), which the plan models as taking skipped held reads from 24 to 0 to 3 by itself. And on 19 Nov the 25 skipped cycles show no measured late exit. |
| E4 | Record entry minute, extension from the open, DTE bucket and spread fraction per entry | **Mostly exists.** `long_term_decision_features` already holds `cycle_at`, `dte`, `delta`, `cost`, `spread_fraction`, `quote_age_s` (and `why` text with the extension). No code is needed: an offline parse. | Record-only, fine. | The arms it feeds (late entry, extension, DTE: C8, C9, C20, C21) are `time_of_day_alone` and `direction_filters_on_tape`: refused unless a stated reason or a newer data tier is carried (`dead-families.json`). C labels them "shadow only" and does not carry the stated reason. | No | PARTLY |
| E5 | Show the bid-based gain and distance to the +15% target on the positions panel | **Partly exists.** `/api/positions` already serves `target_price`, `target_gain`, `progress` (mark-based), `stop_price` and `exit_detail` (the exit stage's own words). The new part is the bid basis. | Read-only; the page may not mention `position_price_snapshot`, so it must use the engine's live quote. | No | No | PARTLY. The causal story behind it (C13) is unprovable, see claim 31. |

C's other proposals: C14 option B (a gate as a share of the price) is an exit-tuning arm in the dead family `exit_tuning_on_current_entries`; the family says exits are not tuned until an entry passes Half B. C says so itself and still proposes it as a shadow arm with no stated reason.

---

## 3. Missed

1. **The regime break.** Only 7 lots (19 Nov, -$97.91, 4 wins) were made under the live same-day rule. Every statistic in C that pools the other 14 lots (break-even 61%, late entries, exit-spread ratio, the 91% concentration framing, "since 13 Nov") describes a rule that no longer runs. C says "the same-day rule" in headings but does not re-base.
2. **The 20-day replay with no stable sign** for overnight against same-day (CLAUDE.md LONG-TERM-SAME-DAY) is not cited. C only cites the six-lot re-pricing that agrees with the decision.
3. **Capital interplay** in the manual-sale counterfactual (claim 22). C measured it in M10 and then ignored it in M8.
4. **The nightly rule loop and its `long_term` seeds** (`long_term@base`, `@target20`, `@trendhold`, `@overnight`) are not mentioned. C's "grid replay 25% target" and "policy grade" are what that loop was built for.
5. **The guard test that forbids reading `position_price_snapshot`** (`tests/test_nothing_reads_the_position_price_snapshot.py`) blocks E1 as described.
6. **A failed exit order, not a blind stage,** delayed C 410 on 12 Nov by 18 minutes ("did not fill; cancelled", then "exit retry skipped: 1.7s of the 30s cycle left, under the 6.0s it needs"), and the sale came 36 seconds before the bell. The same retry rule applies to the 15:40 flatten on any day; the 19 Nov flatten orders both filled first time.
7. **CRASH-13** (the same enhancement as E1, already in the enhancement report) and the plan's **F2** are not cited.
8. **The cut count.** C says "about 25 cuts, no multiple-comparison correction". The late-entry, extension, DTE, side and time-of-day cuts all appear in the top gaps as if they were separate findings. Re-basing flips the late-entry cut, which is the forking-paths problem in one example.
9. **Open-gap fills.** Three exits at an open filled at or above the touch bid (11 Nov +$0.60; 18 Nov +$0.25 and +$0.25). These are the only large favourable fills, and each came at a $0.70 to $1.20 spread. C reads the fill table as "no sign of paper flattery".
10. **Counts in C's tables I could not recompute:** the learner-yardstick figures (15 of 21 signs, rank correlation 0.38), the 38-session tape table, the what-if grades by refusing rule, and N15's "one slot" claim at `engine.py:1618`. They stay as C wrote them, unverified.

---

## 4. Counts

- Claims of agent C checked: **33** (28 numbered rows in section 1 and the 5 enhancements in section 2).
- **CONFIRMED: 13** (rows 1, 2, 3, 5, 6, 7, 8, 14, 17, 26, 28, 29, 30).
- **PARTLY: 18** (rows 4, 9, 11, 12, 13, 15, 18, 21, 22, 23, 25, 27, 31 and enhancements E1 to E5). Rows 11, 13, 22 and 23 have correct arithmetic and a wrong or unsafe reading.
- **REFUTED: 2** (row 16, the "$600 to $800 of the $970 is luck" net claim; row 24, "late entries lose" under the live rule).
- Not claims of C, listed for the decision: row 10 (added by me), row 19 (my answer to "is either replay valid"), row 20 (the plan's "A35 gave back the least": **REFUTED** after re-basing). With row 20 the refuted count is 3.

## 5. What I did not do

- I did not read the transcript, so the operator's words stay as quoted in CLAUDE.md and the N15 brief.
- My replays use fresh bids only (age at most 30 s) and ignore the exit concession, order failures, capital limits and the re-buy cool-off. They test C's baselines; they do not estimate what the strategy will earn.
- The 12 Nov replay depends on watch ticks that the bot of that day did not use; at 60 s I sampled ticks with 20 phase offsets and averaged.
- No claim here says the give-back rung helps. It says the in-sample evidence cannot tell, and that the sign and size C quotes come from the wrong baseline.
