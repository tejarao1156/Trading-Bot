# P1-refute: independent refutation of P1-when.md

Refuter. Read-only. Written Thu 19 Nov 2026 19:35 ET (shell clock). Only this file was written in the repository.
Labels: **(M)** measured by my own script. **(I)** inferred. **(O, x%)** opinion.
Scripts and arrays: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/P1R/` (own C zig-zag `zzr.c`, loader `load.py`, checks `c1.py` to `c23.py`).

## 0. Data and seal (checked first)

- I read only `R/sess_masked.pkl`. It holds 1,763 sessions, first 2018-09-04, last **2025-09-16**. My loader asserts `max(date) < 2025-09-17`. It passed (M).
- P1's `tape_paths.npz` is identical to my paths: same dates, same prices (M).
- I read no raw Databento file. I never read 2025-09-17 to 2026-09-16.
- Live bars: I read P1's `live_paths.npz` and the bar-book `final_at` stamps for 2026-09-29 and later only. No live date lies in the sealed window (M).
- `R/tape.py` drops rows at or after 2025-09-17 00:00 ET by `ts_event` before it uses any other column. It stops at the first chunk that crosses the line. This can only lose pre-cutoff rows, never keep post-cutoff rows (I read the code).
- No `.env`, no network, no pytest, no database, no sub-agent, no skill.

## 1. The contradiction: verdict first

**Both measurements are true. They do not conflict. But both authors read too much into them, and P1's reading ("continuation, large moves hold") has no support.**

1. A "give-back" is a large 30-minute excursion (back to the leg start, 1% or more). A path with less 15-to-60-minute spread than random signs would give (variance ratio below 1) makes fewer of them, in both directions. So "mean reversion in the bulk" and "fewer full give-backs" can both hold. Fewer give-backs is not continuation (I; M for the pieces below).
2. Most of P1's gap is made by the null, not by the tape. Against N3, RT30 at X = 1.0% is -6.9 pt in B2 and -5.5 pt in B3 (z -10.2, -8.8; I reproduce P1). Against a conditional null (real path kept up to the confirmation of the pivot, only the later signs randomised) it is **-1.7 pt (z -4.0) and -1.8 pt (z -4.4)**. About 70 to 80% of the headline gap goes away (M).
3. The gap does not follow the variance ratio. In 2021 to 2025 the variance ratio at 30 minutes is **1.001**, yet the RT30 gap against N3 is still -6.2 pt (B2) and -4.6 pt (B3). So N3 regenerates the tops differently from the real tape (M).
4. What the tape does after a confirmed top: the signed 30-minute drift is **-1.4 bp (z -1.6)**. To the close it is +2.1 bp (z +1.1) in B3. That is no drift, not continuation (M).
5. What the tape does after a large fast move (direct tests, expectation exactly zero under random signs): after a 1-minute move of 3 to 6 times its expected size, the next 30 minutes go **-5.3 bp (z -4.1)** against the move. After a 5-minute move of 3 times its size at 10:00 to 11:30: **-19.2 bp (z -3.0)**, on an average move of 127 bp. That is a partial reversal, about 15% of the move (M; post hoc, about 66 looks, see section 4).
6. The mean reversion that P2 and P1 measure is an old-sample feature. Variance ratio at 30 minutes: **0.832 in 2018 to 2020, 1.001 in 2021 to 2025**. P2's gap to its null (the -0.04 to -0.05): -0.096 at 30 minutes in 2018 to 2020, -0.017 in 2021 to 2025. Lag-1 autocorrelation of 1-minute returns in 2018 and 2019 is -0.052 and -0.034 (bid-ask bounce on thin Nasdaq-only prints), and +0.005 to +0.021 after (M).
7. Adjacent 30-minute windows are uncorrelated: rho **-0.001** size-weighted (z -0.1), +0.008 standardised (z +1.2). The first 30 minutes and the rest of the day have a slope of +0.12 (z +2.5), a mild continuation of the opening (M).

**Which statement is right about 30 to 60 minutes?** For the present era (2021 to 2025): no net mean reversion or continuation between adjacent windows. A small partial reversal after unusually large, fast moves. P2's "mean-reverts slightly" is correct in sign for the direct tests but holds as a variance ratio only in 2018 to 2020. P1's "fewer give-backs, so large moves hold" is wrong as a reading (O, 80%).

## 2. Claim table

| # | Claim in P1 | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1 | Sample is 1,763 masked sessions, 2018-09-04 to 2025-09-16, sealed year unread | CONFIRMED | 1,763; last date 2025-09-16; P1 array equals mine | Section 0. `load.py` assert passed. |
| 2 | The zig-zag and the cells are computed correctly | CONFIRMED | Legs per session 15.23 / 5.02 / 2.24 (P1: 15.2 / 5.0 / 2.2). RT30 at X = 1.0%, real vs N3: B1 52.5 vs 53.1, B2 23.6 vs 30.5, B3 15.8 vs 21.2, B4 21.4 vs 25.2 (P1: 53.6, 30.5, 21.5, 25.0). X = 0.5% and 1.5% agree to 0.6 pt | My own C zig-zag, written from the pre-statement text, 30 N3 replicates per session (52,890 paths). Hand path of 8 prices gives the 2 legs P1 reports (`c19.py`). |
| 3 | Zig-zag legs and RT30 are a fair description (look-ahead is fine for a description) | PARTLY | Mean confirmation lag 23.3 min in B2 (N3: 20.8). A leg with lag over 30 min cannot give back inside 30 min: 0 of 2,104 such legs did | A top is known at the confirmation c, not at the extreme b. The RT30 window starts at b. So RT30 = P(lag 30 min or less) x P(return in the time left). The lag part is 21% of B2 legs, 41% of B3 legs. P1 says the top is known late (section 10) but not that RT30 mixes speed with reversal. |
| 4 | No time block has more reversals than chance (0 of 36 cells) | CONFIRMED | `decide.py` re-run: 36 cells, 0 on the "more" side. Largest "more" z is +0.3 (rate, X = 1.5%, B1). Against my conditional null: RT30 B1 +0.9 pt (z +1.2) at 1.0%, +0.4 pt (z +0.4) at 1.5%. None at the bar | `c4.py`. Read with row 14: the test could not have seen a pump-and-dump. |
| 5 | After 10:00 FEWER full give-backs than chance, z about -10 | PARTLY | N3 gap reproduced: B2 -6.9 pt (z -10.2), B3 -5.5 pt (z -8.8), B4 -3.8 pt (z -3.8). Conditional null: -1.7 (z -4.0), -1.8 (z -4.4), -1.1 (z -1.7). At X = 0.5%: -1.3, -1.4, -1.3. At X = 1.5%: -1.3, -1.1, -0.1 | `c1.py`, `c4.py`. The number is right for N3. Its size is mostly a property of N3 (section 1, points 2 and 3). Window from the confirmation instead of the top: -7.0, -4.0, -2.9 pt against N3; -3.0, -2.5, -2.3 against the conditional null (`c1.py`, `c3.py`). |
| 6 | "Large TSLA moves are mostly one-way moves that hold" (I; O, 60%) | REFUTED (not supported) | After a confirmed top: -1.4 bp at 30 min (z -1.6). After a 3 to 6 sigma 1-minute move: -5.3 bp (z -4.1), and -3.8 bp (z -2.5) in 2021 to 2025. After a 3-sigma 5-minute move: -19.2 bp in B2 (z -3.0), -26.0 bp in B1 (z -2.3) | `c2.py`, `c8.py`, `c14.py`. The sign is "reverses", not "holds". These tests are post hoc (section 4). |
| 7 | The opening 30-minute move is not reversed more than chance | CONFIRMED | O1 at T = 1.0%: 46.5% opposite (n = 869, z -2.1). Conditional null for O2: -4.2 pt (z -3.3), -4.2 (z -2.8), -5.1 (z -2.8) at T = 0.5, 1.0, 1.5%. Slope of rest of day on first 30 min +0.12 (z +2.5) | `c22.py`, `c6.py`. All nine cells lean to continuation. One cell reaches z -3.3 on the "continues" side against the conditional null. P1 reports 2.9 as its largest. |
| 8 | 29% of squared returns fall in 7.7% of the minutes | CONFIRMED | 29.4% pooled. Per-session mean 31.4%, median 31.0%. First minute alone 2.4%. Without it 27.7%. By year 27.2 to 34.6% | `c9.py`. It is intraday 1-minute returns only. The overnight gap is not in the path. |
| 9 | Leg rate at the open is about 4 times midday and equals chance | CONFIRMED | 2.142 vs 0.578 legs/hr = 3.7 times. N3: 2.19 vs 0.60 | `c1.py`. |
| 10 | 47% of sessions have a 1.0% up-leg given back within 60 min; chance 53%. At 1.5%: 22% vs 25% | CONFIRMED | 47.4% vs 52.4% (z -4.8). 21.6% vs 24.6% (z -3.3) | `c9.py`. |
| 11 | Variance ratios 1.000 / 0.949 / 0.933 / 0.931 at 5 / 15 / 30 / 60 min, lag-1 autocorrelation +0.003 | CONFIRMED | Whole day 1.000 / 0.949 / 0.933 / 0.931. B3 at 30 min 0.903, B4 0.879 | `c6.py`. Numbers equal P1's. |
| 12 | The variance ratios show "a small mean reversion at 15 to 60 minutes in the bulk of the moves" | PARTLY | Variance ratio at 30 min by year: 0.842, 0.855, 0.824 (2018 to 2020); 1.013, 0.970, 0.955, 1.062, 1.021 (2021 to 2025). 2021 to 2025 pooled 1.001. Overlapping-window ratio (P2 style), gap to null: -0.096 (2018 to 2020), -0.017 (2021 to 2025) | `c6.py`, `c7.py`, `c17.py`, `c20.py`. P1 pools all years. The effect is an early-sample effect (2018 and 2019 also carry bid-ask bounce). |
| 13 | Planted signs: persistent signs give more legs, reversing signs fewer; "the deficit is not a plain minute-level sign effect" | CONFIRMED | Consistent with the conditional-null result: the deficit is not a minute-level sign effect | Not re-run. The statement agrees with my finding that N3 regenerates the tops. |
| 14 | Power: a planted 2% hump on 1 session in 4 reaches z +3.0; "I cannot exclude a rare, small pump and dump on fewer than about 1 session in 4" | REFUTED | On the real tape: 3% in 5 min then back in 5 min, on 25% of sessions: RT30 (B2) real minus N3 stays **-6.3 pt (z -9.0)**. Count of up-legs given back in 60 min: **-0.172 per session (z -7.8)**; baseline -0.139 (z -6.6). A 2% hump on **every** session: RT30 (B2) +0.1 pt (z +0.1). N2 also fails (-5.9 pt, z -8.7). Leg-rate cell (B2, X = 1.0%): a 2% hump over 10+10 min on 25% of sessions gives +4.7% (z +3.5) for N3; a sharp 3% hump in 5+5 min gives -5.4% (z -4.5) | `c12.py`, `c13.py`, `c21.py`, `c23.py`. P1's power tests (`power*.py`) use synthetic sessions with iid signs, so the baseline is 0. On the real tape the baseline is -7 pt, and N3 makes more round trips from a planted burst than the burst adds. The share cells cannot see a pump-and-dump. |
| 15 | Three nulls N1, N2, N3 agree, so the result is robust | PARTLY | N2 and N3 give the same RT30 gaps (-6.9 vs -6.8 pt in B2). My conditional null (a fourth, different type) gives -1.7 | All three regenerate the pivots from exchangeable increments. Their agreement is one piece of evidence, not three. N1 not re-run by me. |
| 16 | 36 defined cells, bar z 3.2, 10 cells beyond the bar, 4 meet the rule | CONFIRMED | 0.05/39 gives z 3.22; 0.05/36 gives 3.19. `decide.py`: 10 cells with abs z of 3.2 or more (9 RT30 cells and rate X = 1.5% B3), 4 meet the rule. Rate X = 0.5% B3 is z -3.154, under the bar | The 36 cells overlap (nested X, adjacent blocks), so the bar is conservative. The rule was written for the "more" side. The "fewer" verdicts are post hoc. P1 says both (section 11). |
| 17 | Live bars: 38 sessions, 29 Sep to 19 Nov 2026, 0.74% zero-return minutes, 16 back-filled | CONFIRMED | 38 sessions, 2026-09-29 to 2026-11-19. Zero-return share 0.74%. 15 sessions have over 50% of bars finalised over 10 min late (16 at 49% or more) | `c15.py`, `c18.py`. Tape for comparison: zero-return 1.45%, RMS 1-minute 0.158% vs live 0.112%. |
| 18 | Live bars "neither confirm nor contradict" the tape | PARTLY | Live variance ratio at 30 min, whole day **1.332 [0.920, 1.845]**. The top 5 sessions (9 Nov 4.7, 5 Nov 3.6, 29 Sep, 28 Oct, 30 Sep) give 41% of the numerator; without them 0.929. In blocks: B3 0.769 [0.600, 0.947], B4 0.791 [0.572, 1.000]. First 30 minutes carry 41% of squared returns | `c16.py`. P1 does not show the live variance ratio. No decision weight, as P1 says. Live B3 and B4 look more mean-reverting than the old tape; the whole day looks trending. |
| 19 | The pre-statement was frozen at 19:06 ET, before any swing number | NOT VERIFIABLE | Frozen copy `prestatement_frozen_copy.md` has mtime 19:19:21. `data_check.py` 19:06:59, `zz.c` 19:07:54, `p1_run.py` 19:08:14, `p1_report.py` 19:09. The copy's text equals the report's pre-statement (only the title lines differ) | The copy was made after the results existed. It shows the text did not change after 19:19. It cannot show when it was first written. |
| 20 | Descriptive numbers: mean day range 4.35%, median 3.79%; mean open-to-close 2.35%; mean absolute 1-minute move by block 22.2 / 12.5 / 8.4 / 7.9 / 8.5 bp | CONFIRMED | 4.35%, 3.80%, 2.35%; 22.2 / 12.5 / 8.4 / 7.9 / 8.5 bp | `c19.py`, `c9.py`. B5 is "slightly higher" than B3 and B4 on the mean only. The median of B5 (5.8 bp) is below B3 (5.9 bp). |

## 3. Missed by P1

1. **The window starts at the top, not at the signal.** Mean lag from the top to the confirmation is 9.8, 23.3, 34.9 and 24.5 min in B1 to B4 at X = 1.0%. RT30 therefore asks "is the whole leg given back in the 30 minutes after the top, with the first 23 minutes spent confirming it". Real tops are slower to confirm than N3 tops (23.3 vs 20.8 min in B2). Share of B2 legs confirmed within 30 min: 78.9% real, 81.3% N3 (M).
2. **Why N3 tops differ.** The mean size of the 5 minutes before the top and after it (scaled to the clock minute): real B2 591 then 554 (after is 6% lower), B3 627 then 585, B4 663 then 631. N3: 562 then 563, 583 then 581, 623 then 626. Real tops follow an impulsive burst and then calm. N3 tops sit in the middle of the burst, with random signs (M, `c5.py`; the scale unit is arbitrary, only the ratio matters).
3. **Era split.** The variance ratio, the lag-1 autocorrelation and the signed forward returns after large moves are all stronger in 2018 to 2020 (section 1, point 6; `c8.py`: after 1 to 3 sigma minutes -1.7 bp at 30 min in 2018 to 2020, +0.1 bp in 2021 to 2025). P1 shows thirds for RT30 only.
4. **Power was tested on the wrong data** (row 14). It was tested on iid-sign synthetic sessions. The real baseline is not zero.
5. **No direct, well-powered test.** Signed forward return after a large fast move has expectation zero under random signs, so it needs no regenerated null. P1 never ran one. It gives a partial reversal (row 6).
6. **The give-back over the rest of the day, against the conditional null.** B3 legs: -5.0 pt (z -7.3) fewer returns to the start before the close; B2 -2.8 pt (z -4.3); 2021 to 2025 B3 -4.3 pt (z -5.0). The signed drift to the close is about 0 (+2.1 bp, z +1.1). So this is less spread than random signs give, not a drift (M, `c10.py`, `c11.py`).
7. **The time-free measure.** The next leg is at least as large as this leg: B2 44.3% vs 47.5% N3 (z -4.3), B3 41.2% vs 44.7% (z -4.1), B1 +0.9 pt (z +0.9) (M, `c9.py`). The fewer-give-back sign survives with no 30-minute window. It is smaller than the RT30 gap (3.3 pt vs 6.9 pt in B2).
8. **Opening continuation.** O-cells are all on the "continues" side. One reaches z -3.3 against the conditional null (T = 0.5%, O2). P1 reads "not beyond the bar" (true for N3: 2.9).
9. **Fixed percent thresholds.** X is 0.5%, 1.0%, 1.5% for all years. TSLA's volatility changed several times. Not tested.
10. **No event, volume or news conditioning.** A "pump and dump" in the user's sense is often a news or flow event. P1 says so in section 10 item 4. The test family cannot answer it.

## 4. Limits of this refutation

- My direct reversal tests (rows 6, 12; `c2.py`, `c8.py`, `c14.py`) are post hoc. I ran about 66 cells (bucket x period x block x horizon). A z of -3 to -4 does not pass any bar for that family. Read them as sign evidence against "moves hold". They are not findings.
- Moves overlap in time inside a session. All z values use a session bootstrap (1,000 to 2,000 resamples), as P1 does.
- Reproduction used 30 N3 replicates per session (P1: 200). Cells agree to 0.6 pt.
- Conditional null: 200 to 400 sign draws per leg. It is exact only if the signs after the confirmation are fair and independent of the past. It is not a model of TSLA. It answers: "after this top, does the real path return more or less often than the same minutes with random signs".
- The real path after 15 minutes of a pump can be affected by news that the tape does not hold.
- N1 was not re-run. The live bars (38 sessions) carry no weight.
- Not refuted: P1's narrow statement that no block shows more give-backs than N3, and its opinion (O, 85%) that no time-of-day rule exists that a bot can use. The cost hurdle (17.6 to 23.7 bp) is larger than every reversal I measured (about 5 bp at 30 min after a 3-sigma minute; about 19 bp after a 3-sigma 5-minute move at 10:00 to 11:30, before costs).

## 5. Counts

| Item | Number |
|---|---|
| P1 claims checked | 20 |
| CONFIRMED | 12 (rows 1, 2, 4, 7, 8, 9, 10, 11, 13, 16, 17, 20) |
| PARTLY | 5 (rows 3, 5, 12, 15, 18) |
| REFUTED | 2 (rows 6, 14) |
| NOT VERIFIABLE | 1 (row 19) |
| Missed items listed | 10 |
| Sessions used (tape) | 1,763 (live 38) |
| Legs at X = 1.0% (real) | 8,855 (8,639 with a full 30-minute window from the top; 8,264 from the confirmation) |
| N3 replicates in the reproduction | 30 per session = 52,890 null paths per X |
| Scripts written by me | 24 check scripts (`c1.py` to `c23.py` and `c12m.py`) plus `zzr.c`, `zzr.py`, `load.py` |
| Sealed rows read | 0 |
