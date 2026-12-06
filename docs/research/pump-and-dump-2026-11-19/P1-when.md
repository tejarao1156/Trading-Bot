# P1: When does TSLA "pump and dump"? Swings by time of day, tested against chance

Research agent P1. Read-only. The pre-statement (sections 0 and 1) was written Thu 19 Nov 2026 19:06 ET, BEFORE any swing, reversal or null-model number was computed. Results (sections 2 to 12) were added after it, finished Thu 19 Nov 2026 19:21 ET (read from the shell clock).
Labels: **(M)** Measured: a script shows it. **(I)** Inferred. **(O, x%)** Opinion with credence. Style: short sentences, tables (ASD-STE100).
Nothing in the repository or the live bot was changed except this file. No `.env` read. No network. No pytest. No sub-agent. Scripts and scratch output: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/P1/` (key scripts: `p1_run.py`, `p1_stats.py`, `p1_report.py`, `decide.py`, `strata_report.py`, `vr.py`, `pd_days.py`, `power*.py`, `validate.py`; the frozen copy of the pre-statement is `prestatement_frozen_copy.md`).

## Answer in one box

**No time block shows more reversals than TSLA's own volatility predicts (M).** A "pump and dump" looks common because a random walk with TSLA's volatility makes one on about half of all days (M). Where the real path and chance differ, the real path gives its swings back LESS often than chance, not more. The difference is largest from 10:00 to 14:00 (M).

Sample: 1,763 full sessions of the masked 1-minute tape (2018-09-04 to 2025-09-16; the sealed year was not read). Chance = N3: the same minute moves with random signs (keeps the volatility profile, clustering and tails). A swing = a zig-zag leg of at least X = 1.0% (central cell; 0.5% and 1.5% are in section 5).

| Block (ET) | Legs of 1.0% or more per hour, real | Chance predicts | Share of those legs fully given back within 30 min, real | Chance predicts | More reversals than chance? |
|---|---|---|---|---|---|
| B1 09:30-10:00 | 2.14 | 2.19 | 52.5% | 53.6% | **No.** Equal (diff -1.1 pt, z -1.2). Half of the legs reverse, and chance says half. |
| B2 10:00-11:30 | 1.11 | 1.15 | 23.6% | 30.5% | **No. Fewer** (-6.9 pt, z -10.3). |
| B3 11:30-14:00 | 0.58 | 0.60 | 15.8% | 21.5% | **No. Fewer** (-5.7 pt, z -9.5). |
| B4 14:00-15:30 | 0.48 | 0.49 | 21.4% | 25.0% | **No. Fewer or equal** (-3.6 pt, z -3.5; at X = 1.5%: equal). |
| B5 15:30-16:00 | 0.25 | 0.25 | not defined (30-minute window runs past 16:00) | | **No.** Swing rate equal to chance. Post hoc, to-the-close version: 27.3% vs 32.6% (z -1.8). |
| Opening 30-minute move (1.0% or more, 869 sessions) reverses later | the rest-of-day move opposes it: 46.5% | chance 50.1% (z -2.1) | the whole move is given back at some point: 36.6% | chance 40.4% (z -2.3) | **No.** Not above chance, and not beyond the 3.2 bar. |

Short readings (labels in brackets):

1. **When do the big swings come?** Mostly at the open. B1 is 7.7% of the day's minutes and 29% of its squared returns. Legs per hour at the open are about 4 times the midday rate (2.14 against 0.58 at X = 1.0%). Chance predicts the same ratio (2.19 against 0.60). So "more swings at the open" is volatility, not a special pump (M).
2. **Near the close?** No. B5 has a slightly higher per-minute volatility than B3 and B4 (mean absolute 1-minute move 8.5 bp against 8.4 and 7.9 bp). Its leg rate still equals chance (0.245 against 0.247 per hour at X = 1.0%) (M).
3. **How common is it?** On 47% of sessions TSLA makes at least one up-leg of 1.0% or more that is fully given back within 60 minutes. A coin-flip walk with the same volatility makes one on 53% of sessions. At 1.5%: 22% against 25% (M). A person who watches TSLA will see "pump and dump" often. Chance explains it (I).
4. **Why fewer give-backs than chance?** I do not know. My reading: large TSLA moves are mostly one-way moves that hold (jumps from news or flow), not spikes that revert. Random signs on the same minute sizes undo moves by chance, and the real path does not (I; O, 60%). Check: the finding holds at 5-minute resolution, after matching leg size, in all three sub-periods, and against all three nulls in B2 and B3 (section 5).
5. **Limit (important).** The test is weak for rare events. A planted 2% hump (up 20 minutes, down 20 minutes) on 1 session in 4 reaches only z = +3.0 (section 3). So: no excess of reversals on average. I cannot exclude a rare, small pump and dump on fewer than about 1 session in 4 (M for the power test).
6. **Fit with the ledger (I).** This agrees with the dead families `time_of_day_alone` and `direction_filters_on_tape` and with the 3 Oct oracle study. No time block is special. A time-of-day rule for "sell the top" has nothing to stand on.
7. **Opinion (O, 85%).** There is no time-of-day pump-and-dump regularity in TSLA's 1-minute path that a rule could use. (O, 10%): a rare, larger event type exists that my pipeline cannot see. (O, 5%): a flaw in the null that hides a real excess.


## Pre-statement (frozen, written before any computation)

## 0. What I read first, and what is NOT blind (said before computing)

- I read the ledger notes, `dead-families.json` and the refuter's notes on the tape (`B-refute.md`). They say: the entry clock alone (`time_of_day_alone`), direction filters on the tape (`direction_filters_on_tape`), price-bar regime classifiers and exit tuning are dead. The 3 Oct 2026 study found that an oracle that sells the exact top and buys the exact bottom earns about what a random path offers.
- Not blind: the refuter's masked tape run (B-refute row 13) found that a "follow the first 0.15% move" entry at 09:31 has a mean 30-minute result of -9.6 bp (t = -2.47) on the masked tape. That hints at a small opening reversal. I read it before I wrote the pre-statement. So the opening-reversal cells (section 1.6) are NOT a blind test of that hint.
- Not blind: B and the "today-3-losers" note show TSLA moved +0.49% then -1.4% on 19 Nov at the open. That is one day. It sets no cell.

## 1. Pre-statement (frozen before computing)

### 1.1 Data

| Sample | Source | Rule | Role |
|---|---|---|---|
| Tape (masked) | Databento XNAS.ITCH 1-minute bars of TSLA, `~/.trading-bot/databento_cache`, both files | Mask by `ts_event` at load: every row at or after 2025-09-17 00:00 ET is dropped before any other column is used. The refuter's loader `R/tape.py` does this; I re-read it. It already left a pickle of 1,763 full sessions (2018-09-04 to 2025-09-16). I check the maximum date myself (section 2.1). I never read 2025-09-17 to 2026-09-16. | Main sample. Independent unit = one session. |
| Live bars | Bot bar book `~/.trading-bot/bars/webull-2026-*.jsonl`, TSLA 1m, newest `final` version, loader `R/lib.py` | Full sessions only (390 bars). About 38 sessions, 29 Sep to 19 Nov 2026. 16 were back-filled. A different source: never mixed with the tape. | In-sample second look. No decision weight. |

Session path: point 0 = the 09:30 open. Point j (j = 1..390) = the close of the bar that ends at 09:30 + j minutes. So 391 points. Missing minutes were forward-filled by the loader (zero return). I count them and report the share. The path is in log price.

### 1.2 Swing definition (zig-zag on closes)

- A **leg** is the move between two successive confirmed pivots of a zig-zag with reversal threshold X. A pivot is confirmed when the price retraces X from the running extreme. So every leg is at least X in size, and every leg is followed by a reverse move of at least X.
- X = **0.5%, 1.0%, 1.5%** (simple percent, applied as ln(1+X) on log price). Reason: a +15% target or -20% stop on the contracts the bot buys needs about 0.9% to 2.0% of TSLA.
- Start: the zig-zag starts at the open. The first pivot is the open extreme once the price has moved X from it. A leg is counted only when it ends at a confirmed pivot (the second pivot onward). The last, unconfirmed extreme of a day is not a leg (right-censoring). The same code runs on the real path and on every null path, so the censoring is the same.
- A leg belongs to the time block of its **end pivot** (the turn).
- Confirmation lag: the minutes from the extreme to the minute the pivot is confirmed. I report it: you cannot know a top before the price has fallen X.

### 1.3 Time blocks (Eastern; by the minute of the end pivot)

| Block | Window | Pivot index j | Hours |
|---|---|---|---|
| B1 | 09:30-10:00 | 1..30 | 0.5 |
| B2 | 10:00-11:30 | 31..120 | 1.5 |
| B3 | 11:30-14:00 | 121..270 | 2.5 |
| B4 | 14:00-15:30 | 271..360 | 1.5 |
| B5 | 15:30-16:00 | 361..390 | 0.5 |

### 1.4 Statistics per block and threshold X (all reported)

| Id | Statistic |
|---|---|
| S1 | Legs per hour: the number of legs that end in the block, divided by the block hours (mean over sessions). |
| S2 | Mean leg size (log percent) and S3 mean leg duration (minutes), pooled over legs ending in the block. |
| S4 | **Round-trip share RT30**: of the legs ending in the block, the share after which the price returns to the leg's start level within 30 minutes of the end pivot (up-leg: the minimum close in the next 30 minutes is at or below the leg's start; down-leg: the maximum is at or above). A leg whose 30-minute window runs past 16:00 is dropped from the denominator, in the real and the null alike. This is the "pump and dump" (and "dump and pump") measure. |
| S5 | RT60: the same with 60 minutes. |
| S6 | RT30 and RT60 for up-legs only (pump, then dump). |
| S7 | Mean confirmation lag (minutes). |

### 1.5 Null models

| Id | Null | What it keeps | What it destroys |
|---|---|---|---|
| **N3 (primary)** | **Sign randomisation**: each minute's log return keeps its size and its minute-of-day position; its sign is replaced by a fair coin (zero returns stay zero). 200 replicates per session on the tape, 1,000 on the live bars. | The exact per-minute volatility profile, the volatility clustering, the fat tails and each day's volatility level. | Any dependence between signs: trending and reversal. So a difference from N3 is a sign-dependence (momentum or reversal) effect, not a volatility effect. |
| N2 | Within-block time shuffle: the session's own minute returns are permuted inside each of the five blocks. 200 replicates. This is "a block bootstrap of the same day's returns with the time order shuffled". | The block's own return distribution and the day's volatility level in each block. | Order inside the block, so also the volatility clustering. |
| N1 | Simulated random walk: minute return = (tape-wide relative volatility profile for that minute) x (the session's own RMS return) x (a standardised residual drawn with replacement from the pooled tape residuals). 200 replicates. | The volatility profile, the day's level and the fat tails. | Clustering and signs. The brief's "random walk with the same volatility profile". |

N3 is primary because it is the strictest answer to "more swings than volatility predicts": it keeps all of the volatility.

### 1.6 Opening-move reversal (sessions are the unit)

Opening move m0 = (price at 10:00) / (open) - 1. Eligible if |m0| >= T, T = **0.5%, 1.0%, 1.5%** (nested). Outcomes:

| Id | Outcome |
|---|---|
| O1 | The 10:00-to-16:00 move has the opposite sign to m0. (Under N3 this is exactly 50% by symmetry.) |
| O2 | After 10:00 the price returns to the open level at least once (the whole opening move is given back). |
| O3 | The 16:00 close is on the other side of the open from m0. |

In each null replicate, eligibility and outcome are recomputed on the replicate's own path. So the null is the rate among sessions that look the same (a big opening move) under the null. I also report in which block the give-back (O2) first happens.

### 1.7 Extra descriptive cells (no decision weight)

- Volatility profile: per block, share of the day's squared returns, mean absolute 1-minute return, mean high-low range.
- High-of-day and low-of-day: the share of sessions whose high (low) falls in each block, against N3.
- Share of sessions with at least one round trip (RT60, X = 1.0%).

### 1.8 Decision rule (frozen)

- The test family: S1 and S4 (RT30) x 5 blocks x 3 X = 30 cells, plus the 9 opening-reversal cells (3 outcomes x 3 T) = **39 cells**. Bonferroni at 5%: |z| >= **3.2**.
- Test statistic: real minus N3, session-bootstrap (2,000 resamples of sessions; z = difference / bootstrap SE). Ratios use the pooled ratio of sums, not a mean of session ratios.
- A block is "special" (more reversals than chance) only if all three hold: |z| >= 3.2 with the real value on the reversal side (more legs, or a higher round-trip share, or a higher give-back share); the effect is at least 10% relative (rates) or 5 percentage points (shares); and the sign is the same in both halves of the tape (2018-09 to 2021-12, and 2022-01 to 2025-09-16).
- If no cell meets all three, the answer is "no time block is special: a pump and dump is volatility".
- The live bars (38 sessions) are reported in the same cells. They carry no decision weight: below the 30-observation floor for most cells and in-sample.
- Cells beyond the 39 (sizes, durations, RT60, up-only, N2, N1, sub-periods) are descriptive. I do not use them to claim a finding.

### 1.9 Known limits, stated before computing

1. The tape is Nasdaq prints only (XNAS.ITCH), not the consolidated tape. A different source from the live Webull bars. Never mixed.
2. 1-minute closes hide the order of the high and the low inside a bar. A swing smaller than a minute is invisible.
3. The sign-randomisation null removes the 1-minute bid-ask bounce (negative autocorrelation) and the leverage effect. At X >= 0.5% (about 2.5 times a typical 1-minute move) the bounce is small. I do not correct for it.
4. The tape has 1,763 sessions but its years are not independent in volatility level. A bootstrap over sessions does not capture year-level shifts. I split into two halves and, as a descriptive check, three sub-periods.
5. 13:00 half days and any session without all 390 bars are dropped by the loader. I count them.
6. No option prices are used. A swing in the stock is not a profit in the option (the ledger's cost hurdle of 17.6 to 23.7 bp stands).

## 2. Data checks (M)

| Check | Result |
|---|---|
| Tape mask | The masked pickle `R/sess_masked.pkl` holds 1,763 sessions. First 2018-09-04, last **2025-09-16**. The script asserts `max(date) < 2025-09-17`; it passed. The loader `R/tape.py` reads the two Databento cache files in 2,000-row chunks, drops every row at or after 2025-09-17 00:00 ET by `ts_event` before it uses any other column, and stops at the first chunk that crosses the line. I read that code. I did not read the raw files myself. I never read 2025-09-17 to 2026-09-16. |
| Tape quality | Zero-return minutes (forward-filled or unchanged): 1.45% of minutes, 0.7% to 2.4% by year. Largest 1-minute move 5.7% (one minute above 5%). Prices are not split-adjusted; every path is one session, so returns are not affected. Source: Nasdaq prints only (XNAS.ITCH). |
| Sessions in the tape sample | Only sessions with all 390 bars (09:30 to 15:59). Half days and gaps are not in it. Halves: H1 = 2018-09 to 2021-12 (834 sessions), H2 = 2022-01 to 2025-09-16 (929). Thirds: 2018-09 to 2020 (582), 2021 to 2022 (503), 2023 to 2025-09-16 (678). |
| Live bars | 39 TSLA files (28 Sep to 19 Nov 2026). 38 have all 390 bars. 28 Sep has 30 bars and is dropped. Zero-return minutes 0.74%. 16 of the 38 sessions were back-filled. Source: Webull bars from the bot's bar book (a different source: never mixed with the tape). |

## 3. Checks that the method works (M)

| Test | Result |
|---|---|
| Zig-zag unit test on a hand-built path (100 to 102 to 98 to 101, X = 1%) | 2 legs, sizes sum 5.98 log-%, durations 20 min, confirmation lags 3 and 7 min, one round trip of two. As worked out by hand. Passed. |
| Leg-level routine against the aggregate routine, 300 tape sessions, 3 thresholds | Legs, RT30-eligible and RT30 counts identical. Passed. |
| Planted signs (600 sessions with real minute sizes; signs from a Markov chain) | Independent signs: all cells within about +-1.5 z. Persistent signs (stay 56%): MORE legs (rate z up to +5.7). Reversing signs (stay 44%): FEWER legs (rate z down to -3.7). So the leg rate is a variance-ratio detector: below chance means less variance at 15-60 minutes than the 1-minute sizes imply. |
| Power: planted pump and dump, count of up-legs of at least X given back within 60 min, real minus N3 | Sharp (3% in 5 min, back in 10) on 25% of sessions: z = +0.3 (X = 1.0%) and +2.7 (X = 1.5%). Smooth hump (2% over 20 min, back over 20) on 25% of sessions: z = +0.9 and +3.0. On 10% of sessions: z at most +2.2 in every cell. |

**What the power test means (I).** N3 keeps every minute's size. A planted spike made of big minutes is also "volatility" for N3. So the test sees coherent signs, but only when the pattern is frequent. The real result is z = -5 to -10 on the other side, so the claim "no excess of reversals on average" stands. The claim "no pump and dump ever" is not tested and would not be supported by this test.

## 4. When TSLA swings (descriptive, M)

Typical size: the mean day range (high to low, 1-minute closes) is 4.35% on the tape (median 3.79%) and 3.17% on the live bars. The mean absolute open-to-close move is 2.35% (tape) and 1.76% (live). Legs per session on the tape: 15.2 at X = 0.5%, 5.0 at 1.0%, 2.2 at 1.5% (live: 9.1, 2.8, 1.1; the live bars are calmer).

| Block | Minutes | Share of day's squared 1-min returns, tape | Same, live | Mean abs 1-min return, tape (bp) | Mean block high-low range, tape |
|---|---|---|---|---|---|
| B1 09:30-10:00 | 30 of 390 (7.7%) | 29.4% | 41.0% | 22.2 | 2.22% |
| B2 10:00-11:30 | 90 of 390 (23.1%) | 29.3% | 27.2% | 12.5 | 2.28% |
| B3 11:30-14:00 | 150 of 390 (38.5%) | 23.4% | 17.2% | 8.4 | 1.96% |
| B4 14:00-15:30 | 90 of 390 (23.1%) | 12.7% | 9.1% | 7.9 | 1.37% |
| B5 15:30-16:00 | 30 of 390 (7.7%) | 5.2% | 5.5% | 8.5 | 0.83% |

Reading: the first 30 minutes carry 29% of the day's variance on the tape (41% on the live bars). The last 30 minutes carry 5%. The 30-minute variance shares through the day are 29.4, 13.5, 8.9, 6.8, 6.0, 4.8, 4.4, 4.4, 3.8, 4.4, 4.0, 4.2, 5.2 (percent; tape). A mild rise into the close, no spike.

Leg statistics (N3 null in brackets). Size is in log-percent. The RT60 columns are the share of legs after which the price returns to the leg's start within 60 minutes (B4 includes only legs that end before 15:00; B5 has none).

| X | Block | Mean leg size, real (null) | Mean duration min, real (null) | Mean confirmation lag min, real (null) | Up-legs share | RT60 real (null) | Up-leg RT60 real (null) |
|---|---|---|---|---|---|---|---|
| 0.5% | B1 | 1.29 (1.26)% | 6.4 (6.3) | 3.7 (3.6) | 50% | 67.0 (69.2) | 67.3 (69.1) |
| 0.5% | B2 | 1.29 (1.27)% | 16.1 (15.7) | 7.2 (6.8) | 50% | 55.4 (59.6) | 55.3 (59.6) |
| 0.5% | B3 | 1.19 (1.20)% | 29.8 (28.8) | 12.4 (11.4) | 50% | 51.0 (54.3) | 51.2 (54.4) |
| 0.5% | B4 | 1.18 (1.19)% | 34.0 (33.9) | 11.8 (11.3) | 50% | 51.2 (54.8) | 50.0 (54.9) |
| 0.5% | B5 | 1.21 (1.23)% | 27.2 (27.8) | 6.5 (6.4) | 47% | n/a | n/a |
| 1.0% | B1 | 1.96 (1.91)% | 9.7 (9.7) | 9.8 (9.4) | 49% | 62.1 (63.7) | 62.7 (63.8) |
| 1.0% | B2 | 2.30 (2.19)% | 32.5 (31.1) | 23.3 (20.7) | 50% | 35.5 (42.9) | 35.7 (42.9) |
| 1.0% | B3 | 2.22 (2.20)% | 66.6 (64.7) | 34.9 (32.2) | 49% | 28.5 (34.4) | 30.8 (34.3) |
| 1.0% | B4 | 2.15 (2.20)% | 77.3 (77.7) | 24.5 (23.4) | 48% | 36.3 (37.9) | 35.9 (37.9) |
| 1.0% | B5 | 2.32 (2.31)% | 49.1 (51.4) | 8.9 (8.8) | 49% | n/a | n/a |
| 1.5% | B1 | 2.58 (2.50)% | 11.8 (11.9) | 18.9 (18.7) | 49% | 55.9 (58.7) | 57.1 (58.8) |
| 1.5% | B2 | 3.06 (2.92)% | 42.6 (41.2) | 46.2 (40.9) | 49% | 24.0 (31.9) | 23.2 (32.0) |
| 1.5% | B3 | 3.25 (3.09)% | 92.6 (90.5) | 56.3 (52.4) | 49% | 17.1 (23.4) | 19.9 (23.4) |
| 1.5% | B4 | 3.21 (3.18)% | 115.2 (110.0) | 30.9 (30.9) | 49% | 30.2 (29.6) | 35.6 (29.6) |
| 1.5% | B5 | 3.54 (3.36)% | 71.9 (66.7) | 8.9 (9.7) | 48% | n/a | n/a |

Reading: size, duration, up-share and confirmation lag are within about 5% of the null in nearly every cell. Real legs are slightly longer to confirm in B2 to B3 (X = 1.0%: 23.3 against 20.7 min; 34.9 against 32.2). A 1.0% top is confirmed 9.8 min (B1), 23.3 (B2), 34.9 (B3) and 24.5 (B4) minutes after it printed, on average, and by then the price is already 1.0% below it (M). That is the cost of identifying a top by its fall.

## 5. Reversal tests: the primary cells (N3), tape, 1,763 sessions (M)

Cell definitions are in section 1. z = (real minus null) / bootstrap standard error over sessions (2,000 resamples). The bar is |z| >= 3.2. Verdict "MEETS RULE" needs the bar, an effect of at least 10% (rates) or 5 points (shares), and the same sign in both halves. Rounding: a z shown as -3.2 can be just under the bar.

| X | Block | Legs/hr real | Legs/hr null N3 | Rel. diff | z | Halves z (H1, H2) | Verdict (rate) | RT30 real | RT30 null | Diff (pt) [95% CI] | z | Halves z (H1, H2) | Legs in RT30 | Verdict (RT30) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.5% | B1 | 5.975 | 6.159 | -3.0% | -3.1 | -0.9, -3.1 | ns | 60.7% | 62.3% | -1.7 [-2.6, -0.7] | -3.3 | -2.7, -2.0 | 5267 | fewer: z only (effect below floor) |
| 0.5% | B2 | 3.147 | 3.210 | -2.0% | -2.6 | -3.0, -0.8 | ns | 46.3% | 50.0% | -3.7 [-4.6, -3.0] | -9.4 | -7.0, -6.5 | 8321 | fewer: z only (effect below floor) |
| 0.5% | B3 | 1.784 | 1.828 | -2.4% | -3.2 | -1.8, -2.6 | ns | 38.0% | 41.9% | -3.9 [-4.7, -3.1] | -9.8 | -7.9, -5.7 | 7861 | fewer: z only (effect below floor) |
| 0.5% | B4 | 1.640 | 1.667 | -1.6% | -1.5 | -0.8, -1.2 | ns | 38.7% | 42.3% | -3.6 [-4.8, -2.5] | -6.5 | -4.5, -4.6 | 4338 | fewer: z only (effect below floor) |
| 0.5% | B5 | 1.216 | 1.256 | -3.2% | -1.3 | -1.3, -0.6 | ns | n/a | n/a | n/a | n/a | n/a | 0 | n/a (window past 16:00) |
| 1.0% | B1 | 2.142 | 2.185 | -2.0% | -1.1 | -0.5, -1.0 | ns | 52.5% | 53.6% | -1.1 [-3.0, +0.7] | -1.2 | -0.2, -1.4 | 1888 | ns |
| 1.0% | B2 | 1.114 | 1.149 | -3.0% | -2.2 | -2.5, -0.7 | ns | 23.6% | 30.5% | -6.9 [-8.2, -5.6] | -10.3 | -8.2, -6.6 | 2947 | fewer: MEETS RULE |
| 1.0% | B3 | 0.578 | 0.602 | -4.0% | -2.7 | -2.2, -1.7 | ns | 15.8% | 21.5% | -5.7 [-6.8, -4.5] | -9.5 | -7.4, -5.8 | 2548 | fewer: MEETS RULE |
| 1.0% | B4 | 0.475 | 0.488 | -2.7% | -1.2 | -2.3, +0.5 | ns | 21.4% | 25.0% | -3.6 [-5.5, -1.6] | -3.5 | -4.0, -1.1 | 1256 | fewer: z only (effect below floor) |
| 1.0% | B5 | 0.245 | 0.247 | -0.9% | -0.2 | -0.6, +0.4 | ns | n/a | n/a | n/a | n/a | n/a | 0 | n/a (window past 16:00) |
| 1.5% | B1 | 0.956 | 0.947 | +1.0% | +0.3 | -0.1, +0.6 | ns | 41.8% | 45.2% | -3.4 [-6.3, -0.5] | -2.3 | -1.4, -1.9 | 843 | ns |
| 1.5% | B2 | 0.554 | 0.569 | -2.7% | -1.4 | -2.4, +0.3 | ns | 12.9% | 19.5% | -6.6 [-8.1, -5.0] | -8.2 | -7.2, -4.7 | 1464 | fewer: MEETS RULE |
| 1.5% | B3 | 0.251 | 0.281 | -10.7% | -5.2 | -6.4, -1.2 | fewer: MEETS RULE | 8.0% | 12.9% | -5.0 [-6.4, -3.5] | -7.0 | -5.9, -3.5 | 1105 | fewer: z only (effect below floor) |
| 1.5% | B4 | 0.178 | 0.194 | -8.0% | -2.4 | -3.0, -0.5 | ns | 15.9% | 17.6% | -1.7 [-4.7, +1.4] | -1.1 | -2.3, +0.9 | 471 | ns |
| 1.5% | B5 | 0.071 | 0.077 | -7.7% | -0.9 | -0.3, -1.0 | ns | n/a | n/a | n/a | n/a | n/a | 0 | n/a (window past 16:00) |

**Rule outcome (frozen rule, section 1.8).** 36 defined cells (15 swing-rate cells, 12 RT30 cells, 9 opening-move cells; the 3 RT30 cells of B5 are not defined). **More reversals than chance: 0 cells.** Cells beyond |z| 3.2: 10, all on the FEWER side. Cells that meet all three criteria, on the fewer side: RT30 at X = 1.0% in B2 and B3, RT30 at X = 1.5% in B2, and legs per hour at X = 1.5% in B3. The opening-move cells are in section 6; none reaches the bar.

Three nulls (RT30 diff in points, z; legs per hour relative diff, z):

| X | Block | RT30 diff (pt), z: N3 | N2 | N1 | Legs/hr rel. diff, z: N3 | N2 | N1 |
|---|---|---|---|---|---|---|---|
| 0.5% | B1 | -1.7, -3.3 | -1.3, -2.6 | -1.2, -2.4 | -3.0%, -3.1 | -0.3%, -0.3 | +3.0%, +2.4 |
| 0.5% | B2 | -3.7, -9.4 | -3.8, -9.8 | -3.3, -8.2 | -2.0%, -2.6 | -2.7%, -3.7 | -0.2%, -0.2 |
| 0.5% | B3 | -3.9, -9.8 | -3.7, -9.4 | -3.3, -7.4 | -2.4%, -3.2 | -3.6%, -4.7 | -2.4%, -2.4 |
| 0.5% | B4 | -3.6, -6.5 | -3.7, -6.7 | -2.2, -3.4 | -1.6%, -1.5 | -3.6%, -3.6 | -2.8%, -1.8 |
| 0.5% | B5 | n/a | n/a | n/a | -3.2%, -1.3 | -3.4%, -1.6 | -1.5%, -0.5 |
| 1.0% | B1 | -1.1, -1.2 | +0.0, +0.0 | -0.7, -0.7 | -2.0%, -1.1 | +0.9%, +0.5 | +2.1%, +1.0 |
| 1.0% | B2 | -6.9, -10.3 | -6.9, -10.6 | -6.3, -8.8 | -3.0%, -2.2 | -3.5%, -2.7 | -2.0%, -1.3 |
| 1.0% | B3 | -5.7, -9.5 | -5.3, -9.0 | -3.6, -5.5 | -4.0%, -2.7 | -5.0%, -3.6 | -4.1%, -2.5 |
| 1.0% | B4 | -3.6, -3.5 | -3.7, -3.7 | +0.4, +0.4 | -2.7%, -1.2 | -4.2%, -2.1 | -2.8%, -1.0 |
| 1.0% | B5 | n/a | n/a | n/a | -0.9%, -0.2 | +0.5%, +0.1 | +18.1%, +2.2 |
| 1.5% | B1 | -3.4, -2.3 | -2.1, -1.5 | -3.5, -2.3 | +1.0%, +0.3 | +3.7%, +1.4 | +2.9%, +0.9 |
| 1.5% | B2 | -6.6, -8.2 | -6.5, -8.2 | -5.7, -6.9 | -2.7%, -1.4 | -2.0%, -1.1 | -2.6%, -1.2 |
| 1.5% | B3 | -5.0, -7.0 | -4.7, -6.7 | -2.2, -2.7 | -10.7%, -5.2 | -9.6%, -4.9 | -11.0%, -4.9 |
| 1.5% | B4 | -1.7, -1.1 | -2.1, -1.4 | +2.7, +1.5 | -8.0%, -2.4 | -7.4%, -2.4 | -3.9%, -0.9 |
| 1.5% | B5 | n/a | n/a | n/a | -7.7%, -0.9 | -9.1%, -1.1 | +36.1%, +2.2 |

N3 and N2 (within-block shuffle) agree closely in B2 and B3. N1 (simulated walk) agrees in B1 to B3 and does not show the fewer-give-back effect in B4. N1 shows a few excess-swing cells at the open and the close (B1 at X = 0.5%: +3.0%, z +2.4; B5 at X = 1.0%: +18%, z +2.2). These are 2.2 to 2.4 z, below the bar, and N1 is the null that loses the volatility clustering. None is a reversal cell.

**Robustness of the fewer-give-back result (M).**

| Check | Result (X = 1.0%, RT30, real minus chance) |
|---|---|
| Leg size matched (null re-weighted to the real size mix: 1-1.5X, 1.5-2X, 2-3X, 3X or more) | B1 -0.4 pt (z -0.4), B2 -5.1 (z -8.6), B3 -5.4 (z -9.2), B4 -4.2 (z -4.3). Real legs are not larger than null legs; the deficit is not a size effect. |
| 5-minute closes instead of 1-minute closes (N3) | B1 -1.7 (z -1.2), B2 -5.9 (z -7.9), B3 -3.9 (z -5.8), B4 -2.4 (z -2.0). Not a 1-minute noise effect. |
| Sub-periods (N3) | B2: -7.9 / -7.5 / -5.1 pt in 2018-20 / 2021-22 / 2023-25. B3: -6.8 / -6.6 / -3.4. Same sign in all three; smaller in the newest years. |

| Sub-period (sessions) | Block | RT30 real | RT30 null | Diff (pt) | z | Legs/hr real | null | z |
|---|---|---|---|---|---|---|---|---|
| 2018-09 to 2020 (582) | B1 | 52.7% | 54.4% | -1.7 | -1.1 | 2.388 | 2.382 | +0.1 |
| 2018-09 to 2020 (582) | B2 | 26.2% | 34.1% | -7.9 | -7.2 | 1.174 | 1.239 | -2.4 |
| 2018-09 to 2020 (582) | B3 | 20.4% | 27.2% | -6.8 | -6.3 | 0.663 | 0.706 | -2.5 |
| 2018-09 to 2020 (582) | B4 | 26.0% | 30.4% | -4.4 | -2.8 | 0.515 | 0.572 | -2.9 |
| 2021 to 2022 (503) | B1 | 55.5% | 54.8% | +0.7 | +0.4 | 2.115 | 2.191 | -1.0 |
| 2021 to 2022 (503) | B2 | 23.8% | 31.3% | -7.5 | -6.2 | 1.170 | 1.210 | -1.3 |
| 2021 to 2022 (503) | B3 | 14.0% | 20.6% | -6.6 | -6.0 | 0.598 | 0.616 | -1.0 |
| 2021 to 2022 (503) | B4 | 20.6% | 24.1% | -3.5 | -2.0 | 0.547 | 0.553 | -0.3 |
| 2023 to 2025-09-16 (678) | B1 | 49.9% | 51.9% | -2.0 | -1.1 | 1.950 | 2.010 | -1.0 |
| 2023 to 2025-09-16 (678) | B2 | 20.9% | 26.0% | -5.1 | -4.7 | 1.022 | 1.027 | -0.2 |
| 2023 to 2025-09-16 (678) | B3 | 12.0% | 15.4% | -3.4 | -3.7 | 0.490 | 0.503 | -1.0 |
| 2023 to 2025-09-16 (678) | B4 | 17.0% | 18.8% | -1.8 | -0.9 | 0.386 | 0.369 | +1.1 |

Why the planted-sign test matters here (I): a sign dependence of 12% (stay probability 56% or 44%) moved RT30 by at most 2.7 points. The tape moves it by 4 to 7 points. So the deficit is not a plain minute-level sign effect. Variance ratios (M): VR(5 min) = 1.000 [0.985, 1.015] for the whole day; VR(15) = 0.949 [0.926, 0.975]; VR(30) = 0.933 [0.900, 0.965]; VR(60) = 0.931 [0.889, 0.973]. Lag-1 autocorrelation of 1-minute moves: +0.003 [-0.003, +0.008]. VR(30) is 0.90 in B3 and 0.88 in B4. So there is a small mean reversion at 15 to 60 minutes in the bulk of the moves (VR below 1) while the large legs are given back less often than chance. Both are measured. Their join (jumps that hold, noise that reverts) is my reading (I; O, 55%). It does not change the answer to the question asked.

## 6. The opening 30-minute move: does it reverse later in the day? (M)

Opening move m0 = price at 10:00 over the 09:30 open, minus 1. 1,287 of 1,763 sessions have |m0| at least 0.5%, 869 at least 1.0%, 572 at least 1.5%. Null N3: outcomes recomputed on each replicate path with the same eligibility rule.

| Outcome | T | Sessions with big opening move (of 1,763) | Real | Null N3 | Diff (pt) [95% CI] | z | Halves z (H1, H2) |
|---|---|---|---|---|---|---|---|
| O1 rest-of-day (10:00-16:00) move opposes the opening move | 0.5% | 1287 | 47.7% | 50.1% | -2.4 [-5.2, +0.3] | -1.7 | -1.1, -1.3 |
| O2 price returns to the open level after 10:00 | 0.5% | 1287 | 45.2% | 49.3% | -4.1 [-6.8, -1.4] | -2.9 | -2.1, -2.0 |
| O3 close is on the other side of the open | 0.5% | 1287 | 24.0% | 25.8% | -1.7 [-4.2, +0.6] | -1.5 | -1.4, -0.7 |
| O1 rest-of-day (10:00-16:00) move opposes the opening move | 1.0% | 869 | 46.5% | 50.1% | -3.6 [-7.1, -0.4] | -2.1 | -1.6, -1.5 |
| O2 price returns to the open level after 10:00 | 1.0% | 869 | 36.6% | 40.4% | -3.8 [-7.2, -0.8] | -2.3 | -2.2, -1.1 |
| O3 close is on the other side of the open | 1.0% | 869 | 18.1% | 21.1% | -3.0 [-5.6, -0.4] | -2.3 | -2.0, -1.3 |
| O1 rest-of-day (10:00-16:00) move opposes the opening move | 1.5% | 572 | 45.6% | 50.0% | -4.4 [-8.7, -0.5] | -2.1 | -2.0, -1.1 |
| O2 price returns to the open level after 10:00 | 1.5% | 572 | 29.2% | 33.4% | -4.2 [-7.9, -0.6] | -2.3 | -2.2, -1.0 |
| O3 close is on the other side of the open | 1.5% | 572 | 14.9% | 17.4% | -2.6 [-5.4, +0.3] | -1.7 | -2.2, -0.5 |

All nine cells are on the "fewer" side. The largest |z| is 2.9 (O2 at 0.5%). None reaches the 3.2 bar. All nine have the same sign in both halves. So after a big opening move the rest of the day continues the move (or at least does not reverse it) a little more often than chance, not less (M); the size is 2 to 4 points and it is not significant at the pre-stated bar.

When the give-back happens (O2, first return to the open level after 10:00; real against chance, share of give-back sessions): at T = 1.0%: 10:00-11:30 55.7% (chance 56.7%), 11:30-14:00 34.6% (28.9%), 14:00-15:30 7.9% (11.0%), 15:30-16:00 1.9% (3.5%). The give-back, when it comes, comes mostly before 11:30. Same as chance (M).

Post hoc (added after I saw the high-of-day result in section 7): after an opening move of at least 1.0% UP, the day's high is set inside the first 30 minutes in 17.1% of sessions (chance 16.1%, diff +1.0 pt, z +0.6, 450 sessions). After a move of at least 1.0% DOWN, the day's low is set in the first 30 minutes in 16.7% (chance 16.3%, z +0.2, 419 sessions). At 1.5%: 14.3% against 15.0% and 15.8% against 15.1%. So "the opening spike is never exceeded" is no more common than chance (M).

## 7. Other cells

**High and low of the day by block (pre-stated, descriptive).** The day's high falls in the first 30 minutes on 41% of sessions and its low on 40%. Chance (same minute sizes, random signs) says 36%.

| Share of sessions whose... | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| high of day falls in the block, real | 40.9% | 19.8% | 15.0% | 11.1% | 13.2% |
| ... null N3 | 36.0% | 19.7% | 17.3% | 13.4% | 13.6% |
| ... z | +4.1 | +0.1 | -2.7 | -3.1 | -0.5 |
| low of day falls in the block, real | 39.8% | 22.1% | 16.3% | 10.9% | 10.9% |
| ... null N3 | 36.3% | 19.7% | 17.1% | 13.4% | 13.5% |
| ... z | +3.0 | +2.4 | -1.0 | -3.4 | -3.5 |

The open sets the day's extreme 3.5 to 4.9 points more often than chance (z +3.0 for the low, +4.1 for the high). The 14:00 to 15:30 block sets the high or the low less often (z -3.1 and -3.4), and the last 30 minutes set the low less often (z -3.5). This does not separate a "pump at the open" from a trend day that starts at the open: section 6 shows that after a big opening move the opening extreme holds no more often than chance. (I; not a pre-stated cell.)

**How often a "pump and dump" occurs per session (pre-stated: share of sessions with at least one; the count per session is added).** Pump and dump = an up-leg of at least X given back to its start within N minutes of its top. Tape, 1,763 sessions, real against N3.

| X | N | Pump-and-dump legs per session, real | Chance | z | Sessions with at least one, real | Chance | Diff (pt), z |
|---|---|---|---|---|---|---|---|
| 0.5% | 60 | 3.86 | 4.20 | -8.4 | 89.7% | 92.2% | -2.5, -3.8 |
| 1.0% | 30 | 0.68 | 0.81 | -7.1 | 37.2% | 41.8% | -4.6, -4.8 |
| 1.0% | 60 | 0.94 | 1.07 | -6.6 | 47.4% | 52.6% | -5.3, -5.2 |
| 1.5% | 30 | 0.20 | 0.26 | -6.2 | 13.9% | 17.1% | -3.2, -4.6 |
| 1.5% | 60 | 0.32 | 0.39 | -5.3 | 21.6% | 25.0% | -3.4, -4.0 |

Dump-then-pump (down-legs given back) gives the same picture (X = 1.0%, N = 60: 0.92 against 1.07 per session; 49.1% against 52.9% of sessions). Legs of either direction given back within 60 minutes at X = 1.0%: 67.4% of sessions against 71.8% by chance (M).

**Last block, round trip to the close (post hoc, because RT30 is not defined in B5).** Window = the minutes left before 16:00. Legs ending in B5: X = 0.5% 39.1% real, 39.2% chance (z -0.1, 1,072 legs); X = 1.0% 27.3% against 32.6% (z -1.8, 216 legs); X = 1.5% 22.2% against 29.4% (z -1.4, 63 legs). Nothing special near the close (M).

## 8. Live bars, 38 sessions, in-sample, no decision weight (M)

N3 with 1,000 replicates per session. Most cells have fewer than 30 legs. z values on small counts are unreliable. Read the sign and the interval, nothing more.

| X | Block | Legs/hr real | null N3 | z | RT30 real | null | Diff (pt) [95% CI] | z | Legs |
|---|---|---|---|---|---|---|---|---|---|
| 0.5% | B1 | 4.368 | 5.165 | -1.9 | 57.8% | 58.1% | -0.2 [-8.7, +7.6] | -0.1 | 83 |
| 0.5% | B2 | 1.912 | 2.002 | -0.7 | 31.2% | 39.9% | -8.7 [-13.2, -4.0] | -3.7 | 109 |
| 0.5% | B3 | 0.895 | 0.870 | +0.3 | 18.8% | 25.3% | -6.4 [-11.9, -1.1] | -2.3 | 85 |
| 0.5% | B4 | 0.842 | 0.732 | +1.5 | 16.7% | 26.3% | -9.6 [-18.4, -0.2] | -2.1 | 48 |
| 0.5% | B5 | 1.158 | 0.706 | +2.6 | n/a | n/a | n/a | n/a | 0 |
| 1.0% | B1 | 1.579 | 1.606 | -0.1 | 56.7% | 45.0% | +11.6 [-5.5, +26.6] | +1.4 | 30 |
| 1.0% | B2 | 0.825 | 0.645 | +2.1 | 17.0% | 17.1% | -0.1 [-9.6, +11.0] | -0.0 | 47 |
| 1.0% | B3 | 0.168 | 0.247 | -2.2 | 6.2% | 8.4% | -2.2 [-9.4, +6.3] | -0.5 | 16 |
| 1.0% | B4 | 0.175 | 0.160 | +0.4 | 0.0% | 12.2% | -12.2 [-18.4, -3.7] | -3.3 | 10 |
| 1.0% | B5 | 0.158 | 0.075 | +1.0 | n/a | n/a | n/a | n/a | 0 |
| 1.5% | B1 | 0.579 | 0.596 | -0.1 | 36.4% | 33.1% | +3.3 [-20.5, +28.1] | +0.3 | 11 |
| 1.5% | B2 | 0.333 | 0.279 | +0.9 | 5.3% | 7.7% | -2.4 [-10.3, +10.6] | -0.4 | 19 |
| 1.5% | B3 | 0.063 | 0.094 | -1.5 | 0.0% | 3.9% | -3.9 [-7.0, -0.2] | -2.2 | 6 |
| 1.5% | B4 | 0.088 | 0.048 | +1.1 | 0.0% | 8.4% | -8.4 [-14.3, -0.7] | -2.3 | 5 |
| 1.5% | B5 | 0.053 | 0.013 | +0.8 | n/a | n/a | n/a | n/a | 0 |

Reading (I): the live bars neither confirm nor contradict the tape. The cells with enough legs (X = 0.5%, B2 to B4: RT30 -8.7, -6.4, -9.6 pt against chance, 48 to 109 legs) point the same way as the tape. The X = 1.0% B1 cell is +11.6 pt on 30 legs (interval -5.5 to +26.6): noise. The live opening-move cells (30, 22 and 15 sessions with a big opening move): O1 43.3% / 54.5% / 46.7% against 50% chance; O2 23.3% / 22.7% / 0.0% against 39% / 28% / 20%. At T = 1.5% none of 15 sessions gave the open back; the bootstrap z for that cell (-11) is not meaningful with a zero count. Pump-and-dump days at X = 1.0%, N = 60: 31.6% of live sessions against 32.2% by chance (z -0.1). One live cell is above chance on the swing rate: B5 at X = 0.5% (1.16 against 0.71 legs per hour, z +2.6, 38 sessions). It is one cell of 15, below the bar, and the tape shows nothing like it (1.22 against 1.26). No weight.

## 9. Decision (frozen rule applied)

| Question | Answer | Label |
|---|---|---|
| Any time block with more reversals than volatility predicts (z >= 3.2, effect floor, both halves)? | **No block.** 0 of 36 cells. | M |
| Any block with fewer reversals than volatility predicts? | B2 and B3 (10:00 to 14:00): yes, 4 to 7 points fewer legs fully given back within 30 minutes (X = 0.5% to 1.5%), z -7 to -10, both halves, three sub-periods, three nulls, 5-minute bars, size-matched. B4: weaker. B1 and B5: equal to chance. The rule was written for the "more" side. I applied the same bars to the "fewer" side after I saw the data. | M; rule use post hoc |
| Does the opening 30-minute move reverse more than chance later in the day? | No. Slightly less, not at the bar. | M |
| Is "pump and dump" just volatility? | Yes, at the level of average swings. About half of all sessions contain a 1.0% up-leg that is fully given back within an hour, and chance alone produces that. | M (I for the plain reading) |
| Is there a time block that is special? | Only in volatility: the open (29% of variance in 7.7% of the time). Not in reversals. | M |

## 10. What this means for the bot (I and O)

1. **No time-of-day filter for reversals (I).** B1 reverses as often as chance says. B2 and B3 reverse less. A rule that treats the open as "the pump-and-dump window" buys no edge from the reversal itself. It also meets the widest option spreads (`B-entry.md` section 3.4).
2. **A top is known late (M).** A 1.0% leg top is confirmed 10 to 35 minutes after it prints, at a price already 1.0% off the top. The give-back to the start then happens in 16% to 24% of legs in B2 and B3 (chance: 22% to 31%). I did not measure the move after confirmation. The numbers imply that, after the first 1.0% retrace, price returns all the way less often than chance (I).
3. **Fits the ledger (I).** `time_of_day_alone`, `direction_filters_on_tape`, `price_bar_regime_classifiers` and exit tuning stay dead. This does not reopen any of them.
4. **What a better question would be (O, 60%).** Whether a single day's swing can be told in advance from information the tape does not hold (news, option flow, event calendar). P1 does not answer that. Pump-and-dump classification from the 1-minute path alone has no measured basis here.
5. **Credence summary.** (O, 85%) no time-of-day pump-and-dump regularity in the 1-minute path. (O, 60%) the fewer-give-back effect is "large moves hold, small moves revert". (O, 10%) a rare, larger event type exists and my pipeline cannot see it. (O, 5%) a flaw in the null hides a real excess.

## 11. Deviations from the pre-statement, and limits

1. **B5 RT30 is not defined.** A 30-minute window after a pivot in B5 runs past 16:00. The pre-statement dropped such legs. So B5 has no RT30 cell and the family has 36 cells, not 39. I kept the bar at 3.2 (conservative).
2. **Post hoc additions, not in the frozen list:** the size-matched comparison, the 5-minute re-run, variance ratios, the planted-sign and power tests, the round-trip to the close in B5, the opening-extreme conditional (section 6), the dump-then-pump and either-direction counts, and the thirds. Each is labelled. None changes a pre-stated cell.
3. **The rule was written for the "more reversals" side.** The "fewer" verdicts use the same bars, chosen after I saw the data.
4. **Not blind:** the refuter's masked first-entry result (-9.6 bp at 30 minutes, t -2.47) hinted at an opening reversal. The opening cells did not confirm it (section 6), but I read it before writing them.
5. **Power is low for rare events** (section 3). The conclusion is about average swings.
6. **Source and resolution.** Nasdaq prints only. 1-minute closes hide the order of highs and lows inside a bar. Swings below one minute are invisible. The sign-randomisation null removes bid-ask bounce and the leverage effect; at X >= 0.5% I judge the effect small, and the 5-minute re-run agrees (I).
7. **Sessions are independent, years are not in volatility level.** The session bootstrap does not capture year-level shifts. The thirds table shows the same sign in all three; the effect is smaller in 2023 to 2025 (M).
8. **No option prices were used.** A stock swing is not an option profit. The cost hurdle of the ledger stands.
9. **Live bars:** 38 sessions, in-sample, one rally in early November (B-entry), 16 back-filled. No weight.
10. **Not verified:** that the masked pickle was built only by `R/tape.py` (I checked its content: last date 2025-09-16; I did not re-read the raw files); the share of half days dropped by the loader (not counted by me).

## 12. Files

- Digest: `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/docs/research/pump-and-dump-2026-11-19/P1-when.md`.
- Scratch (scripts, arrays, tables): `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/P1/`. Order of use: `data_check.py` (arrays), `zz.c` and `zzl.c` (zig-zag in C), `p1_run.py` (cells, three nulls), `p1_stats.py` and `p1_report.py` (bootstrap), `decide.py` (rule), `strata_report.py` (size match), `p1_run5.py` (5-minute), `vr.py` (variance ratios), `pd_days.py` (days with a pump and dump), `validate.py` and `power*.py` (checks), `open_extreme.py` (post hoc), `make_tables.py` (tables).
