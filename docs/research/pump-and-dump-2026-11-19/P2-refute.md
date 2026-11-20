# P2 refutation: "can a turn be detected in real time early enough to pay option costs?"

Written 19 Nov 2026 (read-only refuter). Target: `docs/research/pump-and-dump-2026-11-19/P2-detect.md`.
Labels: **M** = I computed it. **I** = my reading. Nothing here changes code, settings or processes.

## 0. Answer first

The main result stands. I wrote my own loader and my own four detectors from the digest's section 1 text only.
They give the same position counts (6,900 / 36,771 / 5,124 / 736) and the same gross means as the digest.
No detector pays 22.7 bp. The best 95% upper bound of any gross mean is +5.9 bp.

Four of the digest's supporting statements do not hold as written:

1. The placebo does **not** reproduce "every" hindsight number. By the digest's own null file, 10 of 23 table statistics differ from the placebo by more than 2 null sd. 8 differ by more than 3 sd.
2. The pre-stated rule "the unfinished last leg is dropped" was not followed in the code. The "frozen before computing" time is not proven by any file.
3. "TSLA mean-reverts slightly inside the day" holds only for the pooled raw variance ratio. It sits in 2018-2020, fades to zero in 2024-2025, and is not seen in non-overlapping block autocorrelation.
4. "It does not trend" ignores a morning pattern. Flips entered 09:51 to 10:30 earn +3 to +10 bp gross (post hoc, below the cost).

## 1. Table of claims

| # | Claim in the digest | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1 | Tape rows are masked by `ts_event` before any other column is used. The sealed year is never used. | CONFIRMED | Latest session date in the digest's pickle: 2025-09-16. All 1,763 session arrays equal mine where observed. | `load_tape.py` builds the mask first (`m=ch["ts_event"].values<CUT_NS`), then `ch=ch[m]`, then asserts max below the cut. My two-pass loader (timestamps first, then `nrows=cut`) gives the same 1,763 sessions. See section 5 for what each of us touched. |
| 2 | 1,751 sessions, 2018-09-05 to 2025-09-16. | CONFIRMED | 1,763 full by endpoints, minus 11 with more than 5 missing minutes = 1,752, minus the first (no S) = 1,751. Last session 2025-09-16. | `ref_load.py`, `ref_run.py` (mine). Five non-full days skipped: 2018-11-23, 2018-12-24, 2019-07-03, 2019-11-29, 2020-12-24. |
| 3 | "Full regular sessions only (390 bars)". | PARTLY | 4 early-close days (13:00 close) stay in the set: 2023-07-03, 2024-07-03, 2024-12-24, 2025-07-03. | The loader tests only that bars 0 and 389 exist. After-hours prints fill the minutes after 13:00. Removing the 4 days: D1 +1.77, D2 -0.07, D3 +2.21, D4 -4.37. No change. |
| 4 | Pre-statement SHA-256 is `7a361ff4...8816`. | CONFIRMED | I get the same hash. | It matches only with a trailing newline on the section 1 text, from the heading to the end of the "Inferred before computing" line. |
| 5 | Section 1 was frozen at 19:07:01 ET, before any detector ran. | PARTLY | Not provable. | The only saved copy is `pre.txt`, mtime 19:17:08. Tape results (`tape_real.json`) are 19:09:33. `pre.txt` has an extra `---` line and a different hash (`69f2e734...`). The earliest scratch file is `load_tape.py`, 19:07:49. The hash is real. The time is the agent's word. |
| 6 | The code runs what section 1 says. | PARTLY | Detectors: yes. Hindsight list: no. | (a) Section 1.4 item 1: "The unfinished last leg is dropped." `det.py::evaluate` keeps it (leg to the running extreme). Legs per session: 3.23 as run, 2.24 as stated. (b) Section 1.5 says 20 placebo repetitions. The digest reports 40 (tape) and 400 (live). Neither is in the deviation list (D-1 to D-3). |
| 7 | Four detectors were run with the frozen parameters only (R = 7 S, N = 10, band 1.5 S, 3x volume, 4 S run, 30 min hold, bars 20 / 359 / 370). | CONFIRMED | My code from the text alone reproduces positions and gross to the digit. | D1 6,900 / +1.745. D2 36,771 / -0.052. D3 5,124 / +2.245. D4 736 / -4.260. Halves also equal (`ref_run.py base`). Constants in `det.py` equal the text. |
| 8 | No look-ahead: closed bars only; scale S known before the open. | CONFIRMED | 900 perturbation tests, 0 mismatches. | I replaced every bar after bar j (prices and volume) with garbage in 300 sessions x 3 cut bars. Events with decision bar at or below j did not change, for all four detectors, in the digest's own `det.py` (`lookahead.py`). I changed the current and all later sessions: S did not change for any session (`s_inv.py`). Fills are at the next open. |
| 9 | Tape net results and 95% intervals. | CONFIRMED | Gross (95%), net: D1 +1.75 (-0.80, +4.17), -20.95. D2 -0.05 (-0.52, +0.43), -22.75. D3 +2.25 (-1.26, +5.83), -20.45. D4 -4.26 (-10.20, +1.39), -26.96. | My session bootstrap (2,000 draws, seed 777). Digest: D1 (-0.7, +4.4), D3 (-1.1, +5.9), D4 (-9.8, +1.2). The gaps are bootstrap noise. |
| 10 | Halves and live-bar numbers. | CONFIRMED | Halves: D1 -0.38 / +3.66, D2 +0.03 / -0.12, D3 +3.57 / +1.15, D4 -8.90 / +2.08. Live (37 sessions): D1 -7.29, D2 +0.47, D3 -13.90 (t -2.58), D4 -18.0 (n = 8). Positions 152 / 758 / 110 / 8. | `ref_run.py`, `ref_live.py`. All equal the digest. |
| 11 | (Mine) The result survives the stated deviation D-1 and the early-close days. | CONFIRMED | "Carried" variant (no session dropped): D1 +1.54, D2 -0.08, D3 +1.89, D4 -4.66 (1,762 sessions). | `ref_run.py carried`, `ref_run.py noearly`. |
| 12 | Hurdle is 22.7 bp (IQR 16.8 to 39.7) from 1,294 picks in `long_term_prediction`. | CONFIRMED | Median 22.75. IQR 16.79 to 39.74. p10 13.4, p90 46.6. Allowed 35 picks: 22.59. Spread alone: 21.07. By DTE: 17.25 (161), 23.54 (1,119), 56.44 (14). | `tbot.sqlite3`, `mode=ro`, `query_only=ON`. Formula: ((ask-bid) x 100 + 1.6) / (abs(delta) x 100 x spot) x 10,000. 16 dates. |
| 13 | The hurdle is applied once per position, and a call-to-put flip is two positions. | CONFIRMED | Each position = one open and one close = one full spread. | In a chain of flips each flip closes one position and opens the next. Steady cost is one spread per position. D2: 21.0 positions a session x 22.7 = 477 bp. |
| 14 | 22.7 is the right constant. | PARTLY | Rows: 835 of 1,294 (64.5%) come from 3 dates (2, 18, 19 Nov). Daily medians: 15.8 to 42.1. Last four days: 38.7 and 42.1 (18 and 19 Nov), 27.0 and 36.3 (17 and 16 Nov). One median per contract-day (110): 25.4. By delta: under 0.25: 41.0 (n = 443). 0.25 to 0.30: 20.8. 0.30 to 0.40: 16.8. 0.40 and over: 13.5 (n = 12). | It is the cost of the bot's own pick mix (median delta 0.27, 20 to 39 DTE). A turn trader could pick a higher delta. No short-dated or high-delta contract was priced. The conclusion does not change (best gross upper bound +5.9). The size of the gap does. |
| 15 | "A turn CAN be seen early (8 to 28 minutes after the true top or bottom)." | PARTLY | Lag and share-left numbers reproduce. They are not evidence of detection. | The pivot list is built with hindsight. D2 flips every 17 minutes, so some flip always follows a pivot. The digest says this in 2.3. The first line of the answer still reads as a finding. |
| 16 | "Placebo: every hindsight statistic of every detector equals its real value within noise." | **REFUTED** | Of 23 statistics in table 2.3 with a usable null sd: 10 differ by more than 2 sd, 8 by more than 3 sd (D1 to D3 only: 7 of 17 and 5 of 17). | Digest's own `null_tape.json` (sd over reps) against `tape_real.json`. D1 old-first 52.4% vs 49.8% (z +4.6). D3 median lag 28 vs 25.2 (z +4.7). D3 missed 50.0% vs 46.7% (z +4.1). D3 pays 45.5% vs 48.7% (z -4.0). D2 share left 0.715 vs 0.732 (z -6.5). D4 missed z +12.0, pays z -12.0. Detections a session are lower in the real tape for all four (z -3.2 to -10.6). The gaps are small for D1 to D3 (at most 3.3 points or 2.8 minutes). They are not "within noise". |
| 17 | The sign-flip null is a fair null that could have failed. | PARTLY | Fair: yes. Powerful against weak dependence: no. | It keeps |r|, time of day, clustering and volume. Signs are independent draws. It did fail on the variance ratio and on many hindsight cells (#16), so it can fail. My own 12-rep null (own mirror): D1 +0.40 (sd 1.00), D2 -0.01 (0.35), D3 +0.35 (1.51). Planted 1-minute sign persistence (P(same sign) = 0.52, 6 reps): gross moved +0.3, +0.05, -0.6. All under 1 sd. So "gross equals placebo" speaks only for effects larger than about 2 to 6 bp. That is enough for the 22.7 bp question. |
| 18 | Causal gross has expectation 0 on the null. | CONFIRMED | See #17. | Digest: D1 -0.19, D2 -0.03, D3 -0.36 (sd 1.2, 0.3, 1.8). |
| 19 | Variance ratios: real 0.953 / 0.877 / 0.827 / 0.753 at k = 5 / 15 / 30 / 60; null 0.964 / 0.914 / 0.868 / 0.804. | CONFIRMED | Real: same. Null (200 reps): 0.965 / 0.914 / 0.868 / **0.811**. Gap: -0.012 / -0.037 / -0.041 / **-0.058**. z: -1.9 / -3.4 / -2.9 / -3.1. | `ref_vr.py`. The digest's 60-minute null (8 reps) is 0.007 low. At 5 minutes z is only -1.9, not "3 to 4". The null is below 1 because the volatility profile is U-shaped and edge minutes sit in fewer overlapping windows. That explanation is right. |
| 20 | "TSLA mean-reverts slightly inside the day." | PARTLY | 60-minute gap by year: 2018 -0.166 (n 78), 2019 -0.076, 2020 -0.115, 2021 -0.043, 2022 -0.030, 2023 -0.022, **2024 +0.008, 2025 +0.007**. Equal-weighted by session (returns over S): gap -0.027, z -1.8. Non-overlapping blocks (return over S x sqrt(b)): rho 15 min +0.007 (-0.006, +0.019); 30 min +0.003 (-0.017, +0.021); 60 min -0.008 (-0.031, +0.018). | `ref_vr2.py`, `ref_acf.py`. The pooled raw statistic is dominated by high-variance and early sessions. The 5-minute gap is -0.093 in 2018 and -0.056 in 2019, which looks like print noise. The effect is small, old, and weight-dependent. It is not a stable fact about TSLA now. |
| 21 | "It does not trend." | PARTLY | Entries 09:51 to 10:30, gross per position: D1 +4.84 (t 1.6), D2 +3.33 (t 3.0), D3 +9.66 (t 2.7). Afternoon 13:30 to 15:30: D3 -5.86 (t -2.6). Live VR at 15 min: 0.962 vs null 0.864 (z +1.9). | `ref_tod.py`. Post hoc. 12 buckets. Not a finding. The pooled D2 gross of -0.05 hides +3.3 bp (n 4,033) in the morning and -0.3 to -0.6 later. Best bucket upper bound is about +16.7 bp (D3 morning), still under 22.7. |
| 22 | Big fast legs: "no excess beyond chance (+0.03 a session at 300 bp, about 3 sd; small)." | PARTLY | Real 0.335 vs null 0.305 reproduces (my zigzag: 0.335). 500 bp: 0.065 vs 0.059. | "No excess" and "3 sd" conflict. It is a small excess. Legs include the unfinished last leg (#6a). With it dropped: 2.24 legs a session. |
| 23 | `DESIGN-exits-v2.md` F10 "0 of 6" is about 6 STOP exits on a 900-second-old bid, not a loss-side trend exit. | CONFIRMED | Line 24 (F10): the STOP exits left +$290, lost $194.48, won 0 of 6, fired on a 900 s-old bid. | I read F10. Lines 237 and 451 then use F10 as an argument against a trend loss-cut ("The evidence (F10) is against it"). So the design applied it by analogy. The digest's correction is right. `long-term-reversal-exit-2026-11-10.md` section 2 quotes F10 correctly but says the loss side "was tried on the loss side, and measured". It was stops, not a trend exit. |
| 24 | D2 is the bot's TR-DON(10); D2 is "the first measurement of the rule on the underlying". | PARTLY | After any new 10-bar extreme (not flips only), move in the new direction: 15 min -0.63 bp (se 0.20, n 188,094); 30 min -0.24 (0.31); 60 min +0.17 (0.49). Flips only: -0.26 / -0.05 / +0.26. | `donchian_trend_verdict` (`risk/exits.py` line 1854): the verdict is armed by any new edge, stays on while the close is beyond the edge, re-arms on a later edge, and reads only bars since entry. D2 counts only a flip after an opposite break. D2 is a subset. The conclusion holds: about 0 on the flips; about -0.6 bp at 15 min on all breaks. |
| 25 | Section 3.2: `long_term_trend_shadow` 12 lots, 8 fired, 2 in profit, 6 not (sum -$275). `long_term_giveback_shadow` 14 rows, 7 fired, +$154. | CONFIRMED | Same. Trend: 12 lots on 12, 16, 19 Nov; fired 8; in profit +50 and +16; losers -25, -10, -20, -120, -95, -5. Give-back: 7 fired (+25, +15, +5, +15, +75, +5, +14); 3 armed, never fired. | `tbot.sqlite3` read-only. The column is P&L at the fire mark, not against holding. The digest says so. |
| 26 | 30-minute upper bounds on continuation: D1 +2.7, D2 +0.3, D3 +2.2, D4 +2.9. | CONFIRMED | +2.74, +0.32, +2.25, +2.88. | From `f30_m` and `f30_t` in `tape_real.json`. The 60-minute bound of D4 is +12.6 bp (n small). It is not quoted. |
| 27 | CUSUM benchmark (2.5). | CONFIRMED | Siegmund approximation, sigma 13.1, one false alarm a day: 3.4 bp/min flat to down: delay 56 min (digest 55). 1.7 bp/min: 115 min (digest 110). | By hand, not by the agent's script. `cusum.py` has a dead `run()` with a garbled expression. It is not used for the table. |
| 28 | Canary table (2.5). | CONFIRMED | 200 bp / 60 min: D1 91% / 17 / 127. D2 97% / 8 / 162. 300 / 30: D1 100% / 9 / 206. D2 99% / 6 / 241. 500 / 15: 100% / 3 / 388 and 100% / 5 / 315. | `ref_canary.py`, 400 draws. "Net" in the digest is the perfect-exit case. It leaves out false alarms. |
| 29 | "No dead family is reopened." | PARTLY | 4 tape cells run on 1-minute prints. | The ledger says `direction_filters_on_tape` reopens only with a new data tier (not 1-minute prints) or the final year once. The digest admits it offers neither. It adds a null. It also spent 4 of the 12 new tape cells. That is a governance note. |
| 30 | Published evidence (section 4). | PARTLY | Not checked. No network. | One-sided. LL11 in the ledger lists published intraday momentum (about 2.6 bp a day) beside end-of-day reversal. The digest cites only reversal. T01 (11 signals, includes first-to-last half hour, 0 of 11) is in the ledger already. |

## 2. Missed

1. **Decision-to-fill delay.** The digest fills at the next bar's open. In the recorded live files the 09:30 bar becomes final at 09:31:52 (`final_at`, `webull-2026-11-18.jsonl`). The bot's cycle runs at about :52. A real order goes out about 1 to 2 minutes after the digest's fill. The mean move after a detection is about 0, so the mean result does not change. Lag and share-left numbers are optimistic by that time. B-refute row 1 adds that in 128 of 1,294 proposal cycles the newest closed bar was not yet final.
2. **Time of day.** Row 21. The pooled gross hides a morning gain (+3 to +10 bp) and an afternoon loss. Not a finding. It also means "a few bp" and not "0" in the first hour. If the cost for a high-delta contract is 10 to 17 bp (row 14), the morning bucket is not clearly below it. I did not test that.
3. **The hurdle was not stress-tested.** Earlier ledger work used other bases: 4.4 to 7.3 bp (3 Oct study, `overnight-and-reversal.md` section 1) and $15 to $46 a round trip (LL11). Gross upper bounds (+2.7 to +5.9) fail at all of them. The lower bound of net is not above 0 at 4.4 bp either (D3: -5.5 to +1.5).
4. **The closest earlier study is not cited.** `docs/audit/research/overnight-and-reversal.md`, scenario S2 (sell the pump, buy the dump), 2,002 sessions: TSLA is 1% from the open within 30 minutes on 79% of days; a coin-toss price does it on 77%. TSLA gives back half its move on 80% of days; the coin-toss price on 83%. It agrees with this digest. It should be cited.
5. **First 20 minutes are excluded** by the warm-up (no decision before 09:50). Detector-free check: the largest move from the 09:30 bar close within the first 30 minutes is 12.97 S (real) against 12.51 S (null sd 0.11). It gives back 44.6% in the next 30 minutes against 47.0% (null sd 1.9 points). No clear opening pump-then-dump excess. The warm-up is probably not hiding a signal. Rough check only.
6. **Early-close days and halted days.** 4 early closes stay in (row 3). The 11 dropped sessions include 4 March 2020 days (9, 12, 16, 18 Mar) that were likely trading-halt days (my reading). Both choices change nothing (row 11).
7. **The bot's give-back rung** (a retrace from the option's own peak) has no TSLA-level test at its own scale. D1 uses 7 S (about 92 bp). Other notes cover it on lots.
8. **The CUSUM benchmark assumes iid Gaussian noise of 13.1 bp.** The real minute noise has a U-shaped profile and fat tails. This makes the benchmark kinder to the detector than real life. It does not change the direction of the conclusion.

## 3. What I checked and how

| Item | Method | Files (scratchpad `P2R/`) |
|---|---|---|
| Mask, sessions | Own loader. Pass 1: timestamp, instrument, rtype, publisher columns only. Pass 2: `nrows` = rows before the cut. Compared to the digest's pickle. | `ref_load.py`, `ref_tape.pkl` |
| Detectors | Written from section 1 text only (vectorised D2, D3; loop D1, D4). Run on the masked tape and on the 37 live sessions. | `ref_det.py`, `ref_run.py`, `ref_live.py` |
| Look-ahead | Garbage after bar j, 900 tests. S invariance. | `lookahead.py`, `s_inv.py` |
| Hurdle | SQL read-only on `long_term_prediction`. | inline |
| Placebo | Own sign-flip mirror, 12 reps; planted persistence, 6 reps; z-scores from the digest's `null_tape.json`. | `ref_null.py` |
| Variance ratio | Own code, 200 null reps; by year; equal-weight; non-overlapping block autocorrelation. | `ref_vr.py`, `ref_vr2.py`, `ref_acf.py` |
| Hindsight list | Own zigzag with the last leg dropped and kept. | `ref_zig.py`, `ref_lag.py` |
| Time of day, TR-DON | Gross by entry bucket. Forward move after any 10-bar extreme. | `ref_tod.py` |
| Canary, CUSUM | Own 400-draw canary. Siegmund formula by hand. | `ref_canary.py` |

Effect of rule #6a on the hindsight table (last leg dropped, as pre-stated, against kept, as run): D1 median lag 15 vs 19, missed 33.2% vs 24.5%. D2: 9 vs 8, 25.9% vs 18.0%, share left 0.659 vs 0.715. D3: 22 vs 28, 56.5% vs 50.0%. No economic number changes.

## 4. What I could not check

- The time at which section 1 was written. No file carries it.
- Section 4 (published papers). No network.
- The "-$864 on ticks, -$397 on cycles" and "-$975 / -$860 / -$745" notes (3.1). I saw the latter in `stale-candidates-and-between-cycle-exits-2026-11-19.md` section 3 and the Donchian replay line (-$135 to -$325) in `intelligent-exits-practice-2026-11-18.md`. I did not recompute them.
- The "11 + 12 + 10 + 8 earlier cells" figure. The ledger says tape work already spent is "at least 459 tape cells"; the "about 12" is the new budget (`money-research-2026-11-16.md`, line 869).
- Live-bar timing (16 of 38 back-filled sessions). I used the digest's live pickle.

## 5. Data-handling note (sealed year)

- The digest's loader reads each 2,000-row chunk with its price columns, builds the mask on `ts_event` first, then filters. One boundary chunk with sealed rows (up to 2,000) was in memory. No value was used or printed. This meets "mask before use". It is not zero-touch.
- Mine: I read the timestamp, instrument id, rtype and publisher columns of the second Databento file for all rows, sealed rows included, to find the cut. I read no price or volume of a sealed row. I printed the total and pre-cut row counts of that file (463,756 and 231,954). I used no sealed value.
- Live bars (28 Sep to 19 Nov 2026) are after the sealed year (it ends 2026-09-16).
- No `.env` read. No network. SQLite opened with `mode=ro` and `PRAGMA query_only=ON`. Only my own scripts and this file were written.

## 6. Counts

- Claims checked: 30.
- CONFIRMED: 17 (rows 1, 2, 4, 7, 8, 9, 10, 11, 12, 13, 18, 19, 23, 25, 26, 27, 28).
- PARTLY: 12 (rows 3, 5, 6, 14, 15, 17, 20, 21, 22, 24, 29, 30).
- REFUTED: 1 (row 16).
- Missed items: 8.
- Headline conclusion (no detector pays 22.7 bp): CONFIRMED by independent recomputation.
