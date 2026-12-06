# Merge notes for `docs/research/gap-audit-2026-11-19.md`

Written 19 Nov 2026, 16:48 ET (read from `date`). One line for every finding that was dropped or marked contested. Sources: the four digests (A, B, C, D), their `-refute` files, and the two reports (R-B12 and R-B12b in `route-cpu-and-book-readers-2026-11-19.md`; R-B12c and R-B13 in `stale-candidates-and-between-cycle-exits-2026-11-19.md`).

## Counts

96 findings were weighed. A finding is one ID in a digest, or one item the independent check added.

| Source | Weighed | Kept (merged duplicates included) | Dropped | Contested |
|---|---|---|---|---|
| A (3 no-row gaps, 10 mismatches, 5 other gaps, 2 missed asks) | 20 | 15 | 5 | 0 |
| B (22 gaps, 4 added by the check) | 26 | 26 | 0 | 0 |
| C (17 items, 5 ideas, 1 added by the check) | 23 | 18 | 4 | 1 |
| D (14 gaps, 9 added by the check) | 23 | 20 | 1 | 2 |
| Reports R-B12, R-B12b, R-B12c, R-B13 | 4 | 4 | 0 | 0 |
| Total | 96 | 83 | 10 | 3 |

The 57 asks of A are status rows, not findings; they are in section 1 of the report with the checker's corrections.

## Dropped findings (10)

| ID in the report | Original ID | Reason |
|---|---|---|
| GA-AM8 | A, B8 (data all day goal not reached) | REFUTED by [A-refute]. The words are a question, the plan answered it without a promise, and the ask (add to the plan, research) is met by N22 and N23. The goal is not met, but that is not a mismatch of the row |
| GA-AM9 | A, B9 (shadow boxes show no trades) | REFUTED as a separate mismatch by [A-refute]. It duplicates GA-AM3: the zero is the own-trade count, and N7 only relabels it |
| (3C) | A, 3C C2 (plan file changes every minute) | Not a gap. A note on method; plan states are quoted as read at 16:40 ET in section 7 |
| (3C) | A, 3C C4 (13 decisions wait) | Not a gap. It restates plan section 2 |
| (3C) | A, 3C C5 (8 rules cannot be judged until the loop runs) | Duplicate of GA-D2 and GA-AM5 |
| GA-C8 | C, C8 (late entries lose; no entry after 11:30 arm) | REFUTED under the same-day rule by [C-refute] (row 24): 3 of the 9 late lots are overnight lots; replayed under same-day they give +$85 or -$10. Also one of about 25 cuts, and `time_of_day_alone` is a dead family with no stated reason carried |
| GA-C9 | C, C9 (entry rule: extension, record-only columns) | The columns already exist in `long_term_decision_features` ([C-refute] E4), so there is nothing to build; the filters it feeds are in the dead family `direction_filters_on_tape`; credence 15% [C] |
| GA-C20 | C, C20 (late-entry arm and extension arm as tags) | Late-entry half refuted (see GA-C8); extension half is a dead family with no stated reason [C-refute, dead-families.json] |
| GA-C21 | C, C21 (first-hour-only variant) | Rests on the refuted late-entry cut (GA-C8) |
| GA-D23 | D, M9 of [D-refute] (board counts 69 calls, 68 were sent) | A size note only. The report writes 69 call rows (68 sent) |

## Contested findings (3)

A finding is marked contested where the digest and the check still disagree and the check has no measurement of its own for the disputed part. All three stay in the report, with the disputed part marked.

| ID in the report | Original ID | What is disputed, and why it stays contested |
|---|---|---|
| GA-C13 | C, C13 (screen shows the mark, the target tests the bid) | Digest: 70% that this caused the early manual sale. Check: unprovable with n=1; the mark peaked +18.1% and the bid +13.8% while you wrote almost 14.5, so the mark fits his number worse. Both sides rest on one lot. Kept as a low-value display idea |
| GA-D3 | D, D3 (macd_rsi cannot produce evidence), one sub-claim | The digest says the 20:35Z signal was blocked at L3. The check says L3 may open (I read `Level.may_open` in `src/tbot/ops/health.py`: L3 is allowed) and the cause is probably the 15:40 flatten window. That cause is inferred (75%) and not traced in the cycle record. The rest of D3 stands |
| GA-D5 | D, D5 (daily review wastes most paid calls), mechanism only | The cap link is confirmed (38 of 38 EMPTY replies end at the token cap, 0 of 22 under it). The digest says a cut reply is counted EMPTY. I read `src/tbot/llm/daily_review_client.py:97`: EMPTY is set only when the reply has no text, so that mechanism is wrong. The check offers hidden reasoning (60%, inferred); `reasoning_tokens` is empty on all 68 rows, so it cannot be measured today |

## Duplicates merged into one finding (counted as kept)

| Kept ID | Merged from |
|---|---|
| GA-B6 | B6 and D4 (Jev clock gate). D's fix design is dropped: item 26 is on hold by your word and the cause was shown on 18 Nov |
| GA-B5 | B5, D14, and B23 (advisory panel spend and dead members) |
| GA-B26 | B26 and D11 (two stale `strategy_space` rows) |
| GA-D15 | D6 and D-refute M1 (earn-back counts overlapping rows) |
| GA-C12 | C12 and C18 (policy grade) |
| GA-D13 | D13, D-refute M2 and M3 (review sees raw counts; unknown read as no) |
| GA-AM4 | A, B4 and B10 (N15 against N16) |

## Parts of kept findings that were dropped or corrected

| Finding | Dropped part | Source of the correction |
|---|---|---|
| GA-B4 | No outbound alert exists anywhere | `src/tbot/ops/notify.py` exists, unarmed [B-refute] |
| GA-B9 | No recorded verdict | Verdicts exist in the 18 Nov plan [B-refute] |
| GA-B6 | The clock was not verified | Verified 18 Nov (+0.3 s against time.apple.com) [B-refute, D-refute] |
| GA-B20 | Entries were missed | They were late; all three runs ended in fills [B-refute] |
| GA-B11 | 270 test files | About 15 read the file [B-refute] |
| GA-B1 | 70% of cycles red; fix is S and low risk | 11 of 30 at 16:01; 370 of 389 headers; two pinned lists and a G-exit file [B-refute] |
| GA-C2 | 80% that $600-800 of the $970 is late-sale luck | Refuted as a net claim; $492 at 60 s; clean-rules replay +$998 to +$1,798 [C-refute] |
| GA-C7 | Break-even 61% against 56% | Partly built on overnight stops; 57% with a nominal stop; ignores the flatten exit [C-refute] |
| GA-C10 | 3 of 5 29-DTE lots were manual sales (as [C-refute] wrote) | The lot list in [C] shows 2 manual, 1 stop, 2 flatten. The report uses 2 |
| GA-C14 | Manual sales would have made $380 more | Cash was binding, so it is not additive [C-refute] |
| GA-D1 | Learners cannot see what-if rows: a gap | By design, in four places [D-refute] |
| GA-D1b | 30 independent drive windows by Mon 23 Nov (70-75%) | About 17% by Mon, 57% by Tue [D-refute] |
| GA-D8 | Independent net -$9 becomes +$46 on the ladder; ceiling of 6 windows a session | Artefacts of which windows the 1-hour sweep keeps [D-refute] |
| GA-D1c | Desk what-ifs over 6 sessions | One session [D-refute] |
| GA-B6, D4 | Skew values 71 to 246 s are random | They are the last overwrite; first trips were 60 to 91 s [D-refute] |
| GA-AG1 | No row anywhere | A row exists in the 18 Nov plan and the plan now carries it in section 6 [A-refute, plan] |
| GA-AM1 | Default build date is a day later than your words | True only for the stale N11 text; Q2 has no default [A-refute] |

## Final check (`final-check.md`, verdict NOT READY: 1 BLOCKING, 30 FIX, 8 NOTE): how each item was handled

Revised 17:05 ET (read from `date`). I checked three of its facts read-only before accepting them: `git log base_tsla..ll/clk` and `..ll/jev` are empty and `~/tbot-wt/clk` holds an uncommitted `egress.py` edit and an untracked test (F6); the plan at 17:01 no longer holds the four old defects (F7); the plan's Q1 to Q13 text (F8 to F10).

**Rejected: none.** Two were applied with a change, and one was applied as the coordinator worded it:

| Item | Handling |
|---|---|
| F1 | Worded as the coordinator asked: first success since 9 Nov [D], and it failed each day from 10 to 18 Nov. The plan row B8 and CLAUDE.md count 9 Nov as failed too; the two counts differ by that one day, and the report does not repeat both |
| F12 | The dead-family item (GA-D7) stays a kept finding but its enhancement is under not supported |
| F29 | Applied as: the quarantine gain is small now; the Jev-hold question is in section 5. I read the quarantine as outside the hold (it touches the free advisory panel, not Jev selling or the clock) and said so as a reading |

**Applied as written:** B1 (one rule, tiers, one list; see the rank map below), F2 to F11, F13 to F28, F30, N1 to N8. F4 added R1 (rank 7) and E5 (inside rank 18). F22 added the CLAUDE.md section 7 alignment (rank 23) and a decision row. F17 now names the real reason per item. F18 split the 30-s entry bound from R-B12c D3 and put the bound under not supported (76% of warm picks are older than 30 s). F27 prefixed plan items (`plan D6`, `plan D17`, `plan C18`, `plan C25`, `R-B12c D3`).

**Rank map for the plan's row GA (old rank to new rank):** 1 to 1, 2 to 2, 3 to 3, 4 to 4, 5 (install loop) to 9, 6 (windows) to 10, 7 (sidecar) to 16, 8 (ledger copy) to 15, 9 (Notifier) to 17, 10 (warm pass, P3) to 5, 11 to 11, 12 to 12, 13 (dashboard) to 19, 14 (offline report) to 13, 15 (count retries) to 8, 16 (page age) to 18, 17 (envelope) to 20, 18 (hygiene) to 21, 19 (repricer) to 6, 20 (silence line) to 22, 21 (macd_rsi what-if row) to not supported, 22 (DTE grade) to 14, 23 (CLAUDE.md split) to 24, 24 (Jev fix) to 25, 25 (second feed) to 26. New: 7 (R1 log) and 23 (CLAUDE.md section 7 alignment). The counts above (96 weighed, 83 kept, 10 dropped, 3 contested) do not change.
