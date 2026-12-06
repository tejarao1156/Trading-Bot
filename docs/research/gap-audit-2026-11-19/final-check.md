# Final check of `docs/research/gap-audit-2026-11-19.md`

Written 19 Nov 2026, about 17:00 ET, by the final independent checker. Read-only. Report checked at HEAD `0514e49d`, report file time 16:48:45. The plan file changed at 16:54:43 (after the report); rows F7 below depend on that.
Sources read: the four digests and four refute files, `merge-notes.md`, both after-close reports, both EOD files, `docs/PLAN-2026-11-19-EVENING-BUILD.md`, `dead-families.json`, `CLAUDE.md` sections 4, 5, 7.
My own read-only re-checks (ledger opened `mode=ro`, `query_only=ON`; git; `stat`): see section 3.

Severity: BLOCKING = wrong or misleading. FIX = imprecise, stated too strongly, or out of date. NOTE = small.

## 1. Findings

| # | Report line or ID | Problem | Severity | Source and correct statement |
|---|---|---|---|---|
| B1 | Section 0 lines 20-27 against section 4 lines 203-233 | Two rankings of the same fixes disagree, and neither follows the order rule at line 205. Section 0 ("ranked by money-path risk and evidence") puts 1 stale-quote flag and readers, 2 held read, 3 Sell, 4 learning, 5 supervision. Section 4 puts held read 1, Sell 2, label provisional 3, readers 4, install loop 5, supervision 7. Line 205 says money-path first, then data honesty, then learning, then operations, then display. Rank 10 (data and pricing) sits after operations (7-9). Rank 19 (money path: the repricer) sits after display (13, 16, 17). The plan (section 6, row GA) already quotes section 4's ranks, so the operator holds two orders. | BLOCKING | Use one order. Either rewrite section 0 from section 4, or rewrite section 4 and the plan's GA row. Say which rule decides: line 205 (category) or "expected value". Move ranks 10 and 19 or drop the rule. |
| F1 | Line 14 (and 3c Daily review row) | "first success since 9 Nov [D-refute]". The words are in [D] (line 45, line 284), not in [D-refute]. Plan row B8 and the EOD review (line 64) say "failed every day 9-18 Nov". CLAUDE.md (DAILY-REVIEW-PAID-FALLBACK) says failed every day from 9 Nov. | FIX | Cite [D]. State the conflict or write "first success since the paid fallback was built (9 Nov test rows exist)". Do not repeat both versions. |
| F2 | Rank 1 (line 209); section 0 item 2 | Evidence is stated stronger than it is. (a) "credence 75% it beats any tick rule" is [R-B13]'s figure for P2 alone (and 75% "removes most stale lot-cycles"). P1 (8 timeouts, not 3) has only a one-day model. (b) [C-refute] and the report's own GA-C1: no late exit was measured on 19 Nov, and the fresh-bid share was already 92%. (c) "5 of 5 sent answered" is n=5: noisy. (d) Expected effect "fresh stop and target prices" is not measured for today. Against rank 5 the claim "better supported" is not shown. Rank 1 is a measured defect (25 of 30 skipped) with an unmeasured benefit and a real risk. Rank 5 is a certain defect (loop never ran) with an unmeasured benefit. | FIX | Write: P2 credence 75% (inferred); P1 model only; benefit unmeasured on 19 Nov; n=5 noisy. Say rank 1 leads because of the money-path rule, not because its evidence is stronger. |
| F3 | Rank 10 (line 218) and R-B12c row (line 121) | The model figure "385 s to about 125 s" is for S1+S2+S3 [R-B12c 2.5]. The row lists S3, S2 and D3. S1 (warm in every read) is not in the row. S1 needs your word (request volume, cycle time, R4 class). S2+S3 gives 166 s, S3 alone 220 s (log-equivalent). | FIX | Quote the figure for the items listed (S2+S3: about 166 s) or add S1 and its word. "Your word" must name S1. |
| F4 | Sections 2 and 4 | [R-B12c] section 4 puts R1 first: record-only log of `prio_answered`, answered and lost batches per class, the pick's age and survivors (credence 90%, no word, no money path). It is absent. E5 (show the fresh-bid share of held lots on the page) is also absent. | FIX | Add R1 (small, no word) to section 4. Add E5 or drop it with a reason. |
| F5 | GA-C16 (line 164) | "Net -$135 over 7 stops [C]" reads as the P&L of the stops. [C] M5 and C16: -$135 is the net effect of acting on the first fresh 5-s tick against the actual sales, over 7 stops. Real stops total -$1,470.91 [C-refute M1]. The line also joins -$135 to "-$745 to -$975" ([R-B13], stops plus targets, a different baseline). | FIX | "Acting on the first 5-s tick would change the 7 stops by -$135 [C]; stops and targets on 21 lots -$745 to -$975 [R-B13]". |
| F6 | GA-A28 (line 75) against GA-B6/D4 (line 125) and rank 24 (line 232) | The report contradicts itself. GA-A28: "no Jev code exists (`ll/clk` and `ll/jev` hold nothing beyond `base_tsla`)". GA-B6 and rank 24: "The 6-line fix is on `ll/clk`". Checked: `git log base_tsla..ll/clk` is empty. The fix exists only as an uncommitted edit in the worktree `~/tbot-wt/clk` (`egress.py` +14 -2, and an untracked test `tests/test_a_slow_reply_was_read_as_a_wrong_host_clock.py`). | FIX | "The clock fix is an uncommitted change in `~/tbot-wt/clk` (branch `ll/clk` has no commit for it). No Jev selling code exists." |
| F7 | GA-AM1 (line 100), GA-AM4 (line 103), line 283-284, GA-AC3 mention | The plan changed at 16:54:43. Checked now: master row 6 (plan line 102) says "No silent default: Q2, Q9, Q11, Q12 (silent = N15 not built)"; N11 (line 192) says "Q2, your answer, no default"; Q12 (line 174) gives the 11:58:44 promise and the report-first rule, not "a wish" (no hit for "wish"); SB-4 (line 290) no longer says "still exposes". The report says the plan "still" holds each of these. Section 7 (line 294) says states are as read at 16:40, but "still" is now false. | FIX | Change to "was (fixed in the plan at 16:54)" or delete the "Corrections to tonight's plan" row and the two stale clauses. |
| F8 | Section 5 (lines 244-259) | The section is the decision list but omits plan Q3 (minute record D1-D4), Q4 (VIX test), Q5 (more warm requests), Q7 (finer TSLA tape) and Q8 (verifier model). Each is a plan decision with a default. Section 1 cites Q3, Q4, Q5, Q7. | FIX | Add the five rows with the plan's options and advice (Q3 build Fri; Q4 TSLA's own IV; Q5 not tonight; Q7 after N20; Q8 Sonnet). |
| F9 | Section 5, Q6 (line 252) | Advice differs from the plan. Plan Q6: "By hand tonight (N8); install when you can". Report: "Install now". The options also differ ("by hand each night"). | FIX | Use the plan's advice, or write "my advice differs from the plan: install now, run by hand tonight". |
| F10 | Section 5, Q2 (line 251) | Same option and same advice (Friday), but the reason is not the plan's. Plan: about 600 lines of code, 1,000 of tests, a schema change, six groups already. Report cites "the review counts what-if windows for the desk" and the 33% flip rate (a D8 grading figure: 470 rows = 35 contracts on 2 days). | FIX | Give the plan's reason first. Keep the D8 figure only with its caveat (35 contracts, 2 days). |
| F11 | Rank 6 (line 214) against section 5 row "New" (line 254) | Rank 6 says "Your word: no; tell you" for "count independent windows in the review ... send them to the review". Section 5 asks for your word to "let the review and earn-back readiness show independent what-if windows". [D-refute R12]: a change of sample basis needs your word and a CLAUDE.md entry; a labelled read-only field is milder. Same item, two labels. | FIX | State the split: own-trade window counts (D15, D16) no word; what-if windows in the review (D13/D6) your word. |
| F12 | Rank 21 (line 229); GA-D7 (line 186) | The item is in dead family `macd_rsi_threshold_forms`. `dead-families.json`: `dead_until_kind` is `new_data_tier`, and "a rule in one of these families is refused unless it carries a stated_reason, or uses a data tier newer than the one named". D7 offers no new tier. The report marks the column "yes" but ranks it and lists "later". [D-refute] also says it needs a prod pin and a paper-only lock (like item 19); the report says nothing. | FIX | Say "refused by the dead-family rule unless a new data tier; the cheaper question is `macd_rsi_min_dte`". Move it to the "Not supported" list or keep it with that sentence. Add the pin note. |
| F13 | GA-D3 (line 181) | "Lever is `macd_rsi_min_dte` (5), not the cost gate" is [D-refute R37]: inferred, 70%. The report states it flat. "5 signals in 2 sessions (2.5 a session)" has no "noisy" label (n=5; [R36] says noisy). | FIX | "Probably `macd_rsi_min_dte` (inferred, 70%)". Add "noisy". |
| F14 | GA-D1d (line 187) | The title "The 14:19 loosening made strategies fire more" states a cause. The evidence is rsi_low changing 4 of 5 signals and a rise in signal rate (n=5, noisy) on a down-trend day (19 Nov). The desk's 221 against 26 readings has the same confound. | FIX | "Rates rose after the loosening; cause not separated from the trend day; n=5." |
| F15 | GA-D1b, GA-D21, GA-D12 (lines 178-184) | No sample label on n=6 (4 wins, -$9), "4 of 76 view-sides", or the 17% and 57% chances. Under 10 is "noisy". The 17% and 57% are [D-refute R13] inferences from 6 observed days, shown as plain numbers. | FIX | Add "noisy (n=6)" and "(inferred)". |
| F16 | Line 111 ("All rows are measured unless marked I") | Not true for R-B12 (dashboard 52% of a core is "Inferred (strong)", [R-B12] answer 3), R-B12c (trace-driven model; the 70-of-76 test is "approximate"), R-B12b-4 (the buffer shortfall is computed from a formula, not observed). | FIX | Mark those rows I. |
| F17 | Line 143 | "The `api.py`, `index.html`, `config.py`, `engine.py` and `webull_chain.py` items do not fit; they go to Friday." The plan's group table gives each file an owner (G-spy, G-page, G-exit, G-chain). The freeze rule is "fits one existing group's files". An item in one owner's file fits by that rule. The true limits: items that span two groups (B1: `engine.py` plus `api.py`; F1 plus F2: `api.py` plus `index.html`), a brief that must pass PR3, and G-exit being the money-path group. | FIX | Name the real reason per item. |
| F18 | GA-C3 (line 157), section 5 row "New" (line 255) | "30-s entry bound ... 2 of 9 entries" understates it. [R-B12c 2.1]: 230 of 302 cycle picks (76%) were older than 30 s. A 30-s bound would refuse almost every warm-tier pick, so it is a much bigger change than "2 of 9". D3 and a 30-s bound also pull in opposite directions (D3 admits rows up to 300 s). | FIX | Add the 76% figure. Split the two decisions in section 5. |
| F19 | Line 14; GA-A03 | "(+7.7%, +9.7%)" are the log's percentages on the printed bid. The fills were $7.50 and $2.91 (ledger fills 180 and 181): +5.6% and +8.6%, net +$39.87 and +$22.88. The plan (line 157) has the same bid-based wording. | FIX | "sold at 15:41 for +$39.87 and +$22.88 (fills $7.50, $2.91; the log's +7.7% and +9.7% are on the bid)". |
| F20 | 3c Drive earn-back row (line 195) | "independent windows are 24; the 30-trade floor is met by about 3 windows" is confusing and reads as the floor being met. 24 is below 30. The "3 windows" is an older docstring measure (108 rows = 3 windows) in [D-refute R14]. | FIX | "107 rows count as trades; they are 24 independent windows, under the floor of 30." |
| F21 | Line 91 | Status counts add to 60 (25+10+6+11+3+3+2), not 57. [A] counts the 3 "no row" items in Table 3A, outside the 57 asks. | FIX | Drop "3 with no row" from that list. |
| F22 | R-B12 row (line 122) | The finding that breaks a CLAUDE.md rule (section 7: "Separate process; either can die alone"; the code runs uvicorn and the loop in one process) has no enhancement or decision. [R-B12] F5 (align CLAUDE.md with the code, or split later) and F3 (fetch only the shown tab) are dropped. Editing a rule needs your word. | FIX | Add F5 to section 4 and a row to section 5. |
| F23 | GA-B2 (line 129) and rank 18 (line 226) | "53% of WARNING lines are one message" is wrong. It is 11 messages repeated 305 times each (10 drift keys plus `llm_enabled` ignored) [B-refute]. | FIX | "11 repeated warnings, 305 times each, 53% of WARNING lines". |
| F24 | Line 16 and GA-A16 | "macd_rsi writes none". [D] (line 127) and [A-refute] A6: macd_rsi wrote one what-if row on 18 Nov (the 14:37 pick refused by R7). None on 19 Nov. | FIX | "no what-if row on 19 Nov (one on 18 Nov)". |
| F25 | GA-A52 (line 40) | "19 and 20 Nov are never stored". [A] says the strategy reads and gates of those days are lost; bar-derived blocks can be back-filled (P1b). | FIX | Narrow the statement. |
| F26 | R-B12b-4 (line 119) | "rows 65 s and 129 s old; allowance short $0.066 and $0.10" is paired in the wrong order. [R-B12b case 3]: fill 170 (65 s) short $0.10; fill 179 (129 s) short $0.066. | FIX | Pair them: 65 s with $0.10, 129 s with $0.066. |
| F27 | Lines 7, 137, 143, 258 | Line 7 says "no bare D number is used". The report uses D3 (rank 10, section 5), D6 (GA-B21, section 5) and D17 (GA-A27). D3 collides with item 30's D3. Also GA-B21 is "D6 (needs your word)" in the table but "NEW, not in the plan" in line 143. | FIX | Write `R-B12c D3`, `plan D6`. Make line 143 match the table. |
| F28 | Rank 11 (line 219) | "Better review at the same cost (about $0.50 a month)" beside the risk "Higher cap may raise cost". $0.50 is today's rate, not the rate after a cap change [D]: "a larger cap raises cost per call". [D-refute]: a short CLAUDE.md note is needed. | FIX | "cost may rise; today about $0.50 a month; the ceilings $0.10 and $2.50 hold". Add the note. |
| F29 | Rank 7 (line 215) | The expected effect "free pool above 0 at 16:15 (credence 70%)" omits [D] line 287: the free-quota spend "was not the blocker any more, because the paid fallback is in place". The review runs on the paid ledger either way. Also the quarantine touches the Jev advisory in the sidecar; confirm it is outside your "jev one hold" (T2-3). | FIX | Say the benefit is small now. Ask the hold question in section 5. |
| F30 | "Not supported" list (line 237) and GA-C14 (line 160) | "Acting on watch ticks ... -$745 to -$975" omits the caveat in [R-B13 3.6]: most of the difference is not latency. On 12 Nov the real sales came 33-51 minutes late (blind cycles), so the real record benefited from luck. Stops alone: -$75 to -$130. The conclusion (do not build; credence 20-35%) stands, the number alone overstates it. | FIX | Add the caveat. Quote stops and targets separately. |
| N1 | GA-C7 (line 153) | "about 93 trades" - [C-refute] row 5 recomputed 92.2. | NOTE | "about 92". |
| N2 | Sell waits (line 18, rank 2) | 24, 33, 44 s ([B-refute], request to pickup) against 25, 34, 47 s in the plan (N16, EOD review). Different measures. | NOTE | Say which. |
| N3 | Rank 14 (line 222) | "fits tonight (a script)". A script under `scripts/` is in no group's file list, and plan row GA (section 6) carries ranks 4-7, 9, 11-25 to 20 Nov. [R-B12c E4] also offers `eod_review.py`. | NOTE | "outside every group; carried to 20 Nov by the plan". |
| N4 | Rank 8 (line 216), GA-B24 | A copy of a 277 MB live ledger: use the SQLite backup call, or copy only while the bot is stopped (B16b). | NOTE | Add the method. |
| N5 | Section 1 "Plan row" column ("section 6") | Means plan section 6, not this report's section 6 (which is "What the checks corrected"). | NOTE | Write "plan section 6". |
| N6 | Section 3a | [C-refute] "missed" items not carried: the "about 25 cuts, no multiple-comparison correction" caution (item 8); CRASH-13 as the source of E1 (item 7). | NOTE | Add one line each. |
| N7 | EOD files | The EOD script's stream table (usable minutes only) shows the drive at 6 windows, 3 wins, -$178; the report and the written review show 6, 4, -$9 (all rows). Different bases. | NOTE | Say "all rows" next to -$9. |
| N8 | Rank 22 (line 230) | "Dead family: no". [C] section 6 lists `longer_dated_itm_vertical_structures` as touched by C10 (it proposes a shorter DTE). A DTE-bucket grade is grading only. | NOTE | Add "grading only". |

## 2. Questions answered

| Question | Answer |
|---|---|
| Numbers in sections 0 and 4 against sources | All match except those in F1 (source), F3 (item set), F5 (label), F19 (bid against fill), F26 (pairing), N1, N2. |
| 15 or more rows of sections 2 and 3 | 45 rows read against source. Differences are in F5, F6, F13-F16, F20, F23, F26 and N1. |
| Is rank 1 better supported than rank 5? | Not shown. See F2. It is defensible only by the money-path rule. |
| Section 5 against plan Q1-Q13 | Q1/Q10, Q9, Q11, Q12, Q13: same options and advice. Q2: same advice, different reason (F10). Q6: advice differs (F9). Q3, Q4, Q5, Q7, Q8 missing (F8). |
| Refutations ignored | None of the main corrections (C2, C7, C14, Q12 advice, D1, D5, D8, B4, B1, B20, A45) is ignored. Smaller ones are not carried: F4, F23, N6. |
| Dead family listed as an enhancement | Rank 21 (F12). Marked, but not refused. |
| "Needs your word" or "money path" labels | Right for ranks 1, 2, 3, 4, 8, 9, 12, 15, 19, 23, 24. Wrong or split: rank 6 (F11), rank 10 (F3), rank 21 (F12). |
| Stated more strongly than the sample allows | F2, F13, F14, F15, F30. |

## 3. My own re-checks (read-only)

| Check | Result |
|---|---|
| `trade_postmortem`, strategy `long_term`: count, net, wins | 21 trades, +$970.20, 13 wins. 12 Nov: 3 lots, +$884.60 (91.2%). 19 Nov: 7 lots, -$97.91, 4 wins. 18 Nov plus 19 Nov: -$638.17. Entry days 8. Matches. |
| `long_term_fills` of 19 Nov | 14 fills. Sells at $7.50 and $2.91. `touch_price` NULL on all 14. Matches C5 and F19. |
| `shadow_prediction`, 19 Nov | Drive: 260 rows, 17 contracts, 254 puts, raw +$5,801, one confidence value 0.1857. Desk: 91 + 15 + 3 + 1 = 110. All rows 370, 369 graded. Matches. |
| `git log base_tsla..ll/clk`, `..ll/jev` | Both empty. Worktree `~/tbot-wt/clk` has an uncommitted `egress.py` edit and an untracked test (F6). |
| Plan file time and text | Modified 16:54:43. Lines 102, 192, 174, 290 changed as in F7. |
| `dead-families.json` | `macd_rsi_threshold_forms`: `dead_until_kind` `new_data_tier` (F12). |
| Merge counts | 96 = 83 + 10 + 3. Table sums match. |

## 4. Verdict

**NOT READY: 1 blocking item (B1: the two rankings disagree and break the stated order rule).** Counts: 1 BLOCKING, 30 FIX (F1-F30), 8 NOTE (N1-N8). Fix B1 first, then F1-F12 (they change what you are asked or told), then the rest. After B1 and F7 the report can go.

## 5. Re-check 2

Written 19 Nov 2026, 17:08 ET (file time). Report re-read in full at its 17:05:52 revision (309 lines), plus `merge-notes.md`. Scope: B1, F1-F30 (and N1-N8), new errors from the revision. The plan file changed again at 17:07:44 (after the revision); I re-read it.

### 5.1 B1 (the blocking item): fixed

| Test | Result |
|---|---|
| One ranking | Yes. Section 0 now says its top 5 are section 4 ranks 1-5. Checked item by item: 1 held read, 2 Sell, 3 provisional label, 4 readers use the flag, 5 warm pass. Same order as section 4. |
| One stated rule | Yes (lines 20 and 206): four tiers, then evidence and cost inside a tier. Ranks 1-8 tier 1, 9-14 tier 2, 15-17 tier 3, 18-22 tier 4, 23-26 rule edits, holds, purchase. The old breaks are gone: the warm pass (old 10) is now rank 5, the repricer (old 19) is now rank 6. |
| The plan agrees | Yes. Plan row GA (line 305, plan time 17:07:44) now quotes the new ranks (rank 5 P3 in B3, rank 15 ledger copy in B16b, ranks 4, 6-14, 16-26 carried). Plan B10 (line 123) carries the "provisional" label; plan B16b (line 127) carries the ledger copy with the backup API. |
| Residual | Inside tier 1 the list still breaks the rule as worded. See R2-1 (FIX). |

### 5.2 Status of F1-F30 and N1-N8

| Item | Status | Note |
|---|---|---|
| F1 | Fixed | Cited [D] (line 14, line 199). The plan, EOD review and CLAUDE.md count 9 Nov as a failed day; the report says "failed each day from 10 to 18 Nov". The one-day difference is explained in merge-notes only (R2-7, NOTE). |
| F2 | Fixed | Section 0 item 1 and rank 1: P2 75% inferred, P1 one-day model, n=5 noisy, benefit not measured, leads by the money-path rule. |
| F3 | Fixed | Rank 5 now lists S3, S2, S1 and D3. Figures match [R-B12c 2.5]: S3 about 220, S2+S3 about 166, S1+S2+S3 about 125, baseline 385 (log-equivalent). S1 needs your word is stated. |
| F4 | Fixed | R1 is rank 7 (90%, no word). E5 is inside rank 18 (70%). |
| F5 | Fixed | GA-C16 now says -$135 is the effect of acting on the first 5-s tick; real stops -$1,470.91; -$745 to -$975 is a different baseline. |
| F6 | Fixed | GA-A28, GA-B6 and rank 25 agree: uncommitted edit in `~/tbot-wt/clk`, no commit on `ll/clk`, no Jev selling code. |
| F7 | Fixed, then stale again | GA-AM1, AM4 and section 6 row 298 now say fixed at 16:54. New staleness: R2-2. |
| F8 | Fixed | Section 5 has Q1-Q13. I compared each with plan section 2: options and advice match (Q3 defaults, Q4, Q5, Q7, Q8 added). |
| F9 | Fixed | Q6 gives the plan's advice first, then the audit's "install soon". |
| F10 | Fixed | Q2 gives the plan's reason first. The 33% figure carries its caveat. |
| F11 | Fixed | Rank 10 splits (a) own-trade counts, no word; (b) what-if windows, your word. Section 5 "Audit" row says the same. |
| F12 | Fixed | GA-D7 says refused unless a new data tier and needs a prod pin. The item is in the not supported list. Rank 21 is gone. |
| F13 | Fixed | "noisy" added. "Probably the lever is `macd_rsi_min_dte` (inferred, 70%)". |
| F14 | Fixed | GA-D1d retitled; cause not separated from the down-trend day. |
| F15 | Mostly fixed | GA-D1b, D1c, D12 labelled; the 17% and 57% marked inferred. GA-D21 still has no n label (R2-5, NOTE). |
| F16 | Fixed | Line 111 and the rows R-B12, R-B12b-4, R-B12c carry (I). |
| F17 | Fixed | Line 143 gives the real reasons (two-group span, config.py owner, flag first, no brief). |
| F18 | Fixed | GA-C3 carries 230 of 302; the 30-s bound is in the not supported list and in section 5. |
| F19 | Fixed | Line 14 and GA-A03: fills $7.50 and $2.91, net +$39.87 and +$22.88. Checked against ledger fills 180 and 181. |
| F20 | Fixed | "107 rows count as trades; they are 24 independent windows, under the floor of 30". |
| F21 | Fixed | 25+10+6+11+3+2 = 57. |
| F22 | Fixed | Rank 23 and an "Audit" row in section 5; F3 of [R-B12] is in rank 19. |
| F23 | Fixed | "11 repeated warnings, 305 times each" in GA-B2 and rank 21. |
| F24 | Fixed | Line 16 and GA-A16. |
| F25 | Fixed | GA-A52. |
| F26 | Fixed | R-B12b-4 pairs 65 s with $0.10 and 129 s with $0.066. Rank 6 keeps the same order. |
| F27 | Fixed | ID key (line 7) prefixes `plan D6`, `R-B12c D3`, `plan C18`. I ran a pattern check for bare D3, D6, D17: only prefixed uses remain, plus "GA-D16, D17" shorthand. |
| F28 | Fixed | Rank 11: cost may rise; ceilings hold; CLAUDE.md note needed. |
| F29 | Fixed | Rank 16 says the gain is small; the Jev-hold question is in section 5. |
| F30 | Mostly fixed | The not supported list has the caveat (stops -$75 to -$130; 12 Nov luck). The paragraph at line 172 ("would have lost $745-$975") has no caveat (R2-6, NOTE). |
| N1-N8 | Fixed | 92 trades; the two sell-wait measures named; rank 13 outside every group; SQLite backup call; "plan section 6"; two [C-refute] cautions added; the EOD -$178 note; rank 14 "grading only". |

### 5.3 New problems in the revision

| # | Report line | Problem | Severity | Source and correct statement |
|---|---|---|---|---|
| R2-1 | Lines 20, 206; ranks 1, 2, 6, 7 | The stated rule is "inside a tier, stronger evidence and lower cost come first". Tier 1 does not follow it. Rank 1 says it "leads by the money-path rule, not by stronger evidence than ranks 3-5"; money path first is not in the rule. Rank 2 (size L) sits before rank 3 (size S, stronger evidence). Rank 6 (a money-path item, evidence inferred, size M) sits before rank 7 (record-only, 90%, size S) and after the data items 3-5, so "money path first" does not hold either. The report is open about rank 1, so this misleads little; it is still a rank that breaks its own rule. | FIX | Add to the rule: "inside tier 1, the money path first (ranks 1, 2, 6), then data; evidence and cost order the rest". Then move rank 6 above rank 3, or say why it is below. |
| R2-2 | Line 101 (GA-AM2), line 298, line 309 | Stale again. The plan changed at 17:07:44. (a) N16 no longer names "a target under 5 s" (plan N16 now ends "Target: Q13"; the only "under 5 s" left is the history sentence in Q13). The report says "Still open: N16 names a target under 5 s". (b) Line 309 says "the plan's GA row quotes the old ranks"; the plan's GA row (line 305) now quotes the new ranks. | FIX | Line 101: "fixed in the plan at 17:07". Line 298: delete the "Still open" sentence. Line 309: delete the clause about the GA row. |
| R2-3 | Line 206 | "Ranks 23-26 ... each waits for your word, so they sit last". Ranks 1, 6, 12, 17 also wait for your word and are not last. The true reason is the category (rule edits, holds, a purchase). | NOTE | Drop "so they sit last" or write "by category". |
| R2-4 | Rank 5 status (line 214) | "S1 and D3 later" against the section 5 "Audit" row (line 268): "Friday, after N5 and P3 are measured". | NOTE | Use one word. |
| R2-5 | GA-D21 (line 180) | No n label ("effective evidence is about 2 days"). | NOTE | Add "n=2 days, noisy". |
| R2-6 | Line 172 | "Acting on a watch tick would have lost $745-$975 on 21 lots" has no caveat; the caveat is only in the not supported list. | NOTE | Add "(mostly the 12 Nov luck; see not supported)". |
| R2-7 | Line 14 | "failed each day from 10 to 18 Nov" and "first success since 9 Nov" differ by one day from plan B8, the EOD review and CLAUDE.md ("failed every day 9-18 Nov / from 9 Nov"). Not stated in the report, only in merge-notes. I could not verify 9 Nov from logs (the sidecar log starts 16 Nov). | NOTE | Add "(source [D]; plan counts 9 Nov as failed)". |
| R2-8 | Line 20 | "One rule orders every list in this report and section 4": sections 1-3 are grouped by area, not by tier. | NOTE | "orders section 4 and the top 5 in section 0". |

### 5.4 Checks of new numbers

Rank 5 figures: baseline 385, S3 about 220 (183 + 37), S2+S3 about 166 (129 + 37), S1+S2+S3 about 125 (88 + 37). Match [R-B12c 2.5]. R1 credence 90% and E5 credence 70% match [R-B12c 4] and [R-B13 4]. Sum on line 91 is 57. Section 5 rows Q1-Q13 match plan section 2. Fills $7.50 and $2.91 match the ledger. No new numeric error found.

### 5.5 Verdict (re-check 2)

**READY: 0 BLOCKING open.** Open: 2 FIX (R2-1, R2-2) and 6 NOTE (R2-3 to R2-8). R2-2 is a one-minute edit and should be made before it goes. R2-1 can go with a one-line rule edit.
