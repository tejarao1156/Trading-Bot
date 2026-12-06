# P2: can a turn be detected in real time, early enough to pay option costs?

Written 19 Nov 2026, from 19:08 ET (clock read with `date`). Read-only study. No code, setting or process was changed.
Part P2 of the "pump and dump" study. The operator's question (19 Nov 2026, about 19:01 ET): how can the bot tell that
TSLA is going up and that it is coming back down, so it sells at a small profit when a pump turns and buys again on the next leg?
No identifier went into any web request. Nothing here promises profit.

Labels: **Measured** = computed in this study from recorded bars. **Inferred** = follows from Measured facts or from a model.
**Opinion** = my judgement, with a credence.

> STATUS: complete. Section 1 (pre-state) was written at 19:07 ET, BEFORE any detector was computed. Its SHA-256 is in section 2. Sections 2 onward hold the results.

---

## 1. Pre-state (frozen before computing)

### 1.1 Data and masks

| Item | Rule |
|---|---|
| Tape | 8-year TSLA 1-minute Nasdaq prints (Databento, two files in `~/.trading-bot/databento_cache`). Every row with `ts_event` at or after 2025-09-17 00:00 ET is dropped BEFORE any other column is used. The reader stops at the first chunk that holds such a row. The sealed year (2025-09-17 to 2026-09-16) is never read. The loader asserts max `ts_event` is below the cut. |
| Tape sessions | Full regular sessions only (390 one-minute bars, 09:30 to 15:59 ET). Missing minutes inside a session are carried from the last close. |
| Live bars | Webull TSLA 1-minute bars in `~/.trading-bot/bars/webull-2026-*.jsonl` (28 Sep to 19 Nov 2026). These are after the sealed year. Final record per bar, as `R/lib.py::load_day` reads it. |
| Volume caveat | Tape volume is Nasdaq prints only. Live volume is Webull's (consolidated, as far as I know). They are not the same unit, so volume rules are judged on each source alone. Tiers are never blended. |

### 1.2 Common rules

- **Scale S.** S = standard deviation of the 1-minute close-to-close log return (in bp) over the 5 previous sessions of the same source. It is known before the open. Live bars: session 1 is dropped; sessions 2 to 5 use the sessions that exist.
- **Closed bars only.** A decision at the close of bar k uses bars 0 to k. The order fills at the OPEN of bar k+1 (signal on the close, fill on the next bar).
- **Warm-up and window.** No decision before bar k = 20 (09:50). No entry with a fill after bar 359 (15:29). A position still open is closed at the open of bar 370 (15:40), the bot's flatten time.
- **Cost hurdle H = 22.7 bp of TSLA per round trip.** Source: `docs/research/losing-trades-2026-11-19/B-refute.md` row 9 (median of 1,294 recorded picks, spread plus fees only, IQR 16.8 to 39.7). I check it in section 2. Option decay is NOT in H. Each POSITION pays one H. A flip from a call to a put is two positions.
- **Gross P&L** of a position = direction x ln(exit open / entry open) x 10,000 bp. **Net** = gross - H.
- **Unit of test = the session.** Standard errors are clustered by session. A 95% interval uses a session bootstrap (2,000 draws, seed 20261119).

### 1.3 The four detectors (one parameter set each, none tuned)

All four are causal state machines or events on closed bars. The parameters below are fixed before any computation. Each detector is ONE tape cell.

| Id | Name | Exact rule (UP-turn is the mirror of DOWN-turn) |
|---|---|---|
| D1 | Retrace from the running extreme (causal zigzag) | State UP tracks H = highest close since the state began. Flip to DOWN when close <= H x exp(-R). Then the state DOWN tracks L = lowest close. Flip to UP when close >= L x exp(+R). R = 7 S (about one standard deviation of a 1-hour move). The first state is set by the first R retrace from the session's running high or low. |
| D2 | Channel break against the move (the bot's TR-DON(10)) | Flip to DOWN when close < min(close[k-10..k-1]). Flip to UP when close > max(close[k-10..k-1]). N = 10, the bot's own default (`donchian_trend_verdict`, `src/tbot/risk/exits.py`). The first state is set by the first break. |
| D3 | Session VWAP cross with a band | VWAP(k) = cumulative sum of ((h+l+c)/3 x v) / cumulative v from the open. Flip to DOWN when close <= VWAP x exp(-1.5 S). Flip to UP when close >= VWAP x exp(+1.5 S). The first state is set by the first band break. |
| D4 | Volume spike plus reversal bar after a run | Event at bar k when v(k) >= 3 x median(v[k-20..k-1]) AND the 10-bar run before it is at least 4 S (run = ln(c[k-1]/c[k-11])) AND the bar is a rejection: for a DOWN-turn the close is below the open, below the previous close, and in the lower 40% of the bar's range; UP-turn is the mirror with a run of at most -4 S. Not a state machine. |

A **detection** is a flip (D1 to D3, the first state assignment is not a detection) or an event (D4). Its direction is the NEW direction.

### 1.4 What is measured for each detector

1. **Hindsight turn list (used only for lag and share left).** A zigzag on session closes with threshold theta = 10 S. A pivot counts only when the next opposite pivot is at least theta away. The unfinished last leg is dropped. This list is built with hindsight. It is NOT a tradable signal.
2. **Lag.** For each true pivot p with next pivot n: the first detection of the matching direction with decision bar in [p, n). Lag = (fill bar) - (pivot bar), in minutes. Pivots with no such detection are "missed".
3. **Share left.** (fill price - price at n) / (price at p - price at n), signed so that 1 means the whole leg is left and 0 means none. Also the amount left in bp. A pivot "pays" when the amount left is at least H.
4. **False alarm.** From the fill price: the old direction moves X = H = 22.7 bp before the new direction moves 22.7 bp, within 60 minutes or until 15:40. Neither reached = "undecided". Reported with undecided kept apart.
5. **Primary economic test (one per detector).** Mean NET bp per position, where a position opens at each detection and ends at the next detection (D1 to D3) or after 30 minutes (D4, one position at a time), or at 15:40. H0: mean net <= 0. A detector "leaves enough of the move" only if the 95% session-bootstrap lower bound of the mean net is above 0 on the tape AND the sign holds in both halves (2018-09 to 2021-12, 2022-01 to 2025-09-16) AND the gross is above the placebo gross (1.5) AND the live bars do not contradict it.
6. **Descriptive, same fills:** signed forward return at 15, 30 and 60 minutes after the fill (overlapping, so no test is read from them).

### 1.5 Placebo (not a tape cell)

Sign-flip null: each 1-minute bar is mirrored with a random sign in log space around the previous close (open, high, low, close all mirrored). Volumes are kept. This keeps the volatility clustering and the time-of-day pattern. It destroys any serial dependence in direction. 20 replications on the tape (seed 20261119). Each statistic in 1.4 is also computed on the placebo. The expected placebo gross is 0, so the expected placebo net is -H. The difference real minus placebo is what a detector adds.

### 1.6 Canary (not a tape cell)

A simulated pump and dump in noise with sigma = S: an up leg of M bp over T minutes, then a down leg of the same size and duration (M in {100, 200, 300, 500}, T in {15, 30, 60}), 400 draws each. It shows how big and how fast a pump must be before each detector leaves more than H of the dump.

### 1.7 Budget and priors

- Tape cells spent: 4 of the ledger's about 12 (`docs/research/money-research-2026-11-16.md`, section 3 item 2). One parameter set per detector. No second look at the tape with other parameters.
- The families `direction_filters_on_tape`, `macd_rsi_threshold_forms`, `price_bar_regime_classifiers` and `exit_tuning_on_current_entries` are dead in `dead-families.json`. D1 to D4 are close relatives of the first and third. Result reported against them in section 6.
- **Opinion, before computing.** Credence that a detector passes the full test in 1.4 item 5: D1 2%, D2 1%, D3 2%, D4 2%. Credence that any of the four does: 5%. Reason: a random walk gives a net of -H whatever the detector. The ledger's 11 + 12 + 10 + 8 earlier cells on this tape found 0 survivors.
- **Inferred before computing.** A turn detector must wait for evidence of a drift change. At 1-minute noise of about 15 bp and a leg drift of 1 to 3 bp a minute, the signal-to-noise ratio per minute is under 0.2. Standard change-detection theory then gives a delay of hours for a low false-alarm rate. Section 4 checks this.

---

## 2. Answer first, then the record

**Short answer.** A turn CAN be seen early (8 to 28 minutes after the true top or bottom, median). But that does not help. After the detector fires, the price goes on in the new direction about as often as it goes back. The mean move in the new direction is between -5 and +2 bp, against a cost of 22.7 bp. All four detectors lose the full cost on the tape. The "good" numbers (lag 8 minutes, half to three quarters of the leg left) appear only when you pick the true turns with hindsight, and they appear identically on a random walk. Lag is not the limit. False alarms are.

| Id | Detector (pre-stated) | Median lag after a true turn | Share of next leg left (median) | False alarms (old direction first, of decided) | Gross per position, tape (95% interval) | Net after 22.7 bp, tape (95% interval) | Live bars (37 sessions) gross / net |
|---|---|---|---|---|---|---|---|
| D1 | Retrace 7 S from the running extreme | 19 min (IQR 11 to 36) | 0.51 | 52.4% | +1.7 bp (-0.7 to +4.4) | -21.0 bp (-23.4 to -18.3) | -7.3 / -30.0 |
| D2 | Channel break N=10 (bot's TR-DON) | 8 min (IQR 6 to 14) | 0.72 | 49.4% | -0.05 bp (-0.5 to +0.4) | -22.8 bp (-23.2 to -22.3) | +0.5 / -22.2 |
| D3 | VWAP cross with a 1.5 S band | 28 min (IQR 15 to 57) | 0.47 | 51.1% | +2.2 bp (-1.1 to +5.9) | -20.5 bp (-23.8 to -16.8) | -13.9 / -36.6 |
| D4 | Volume spike (3x) plus reversal bar after a 4 S run | 2 min (only 144 catches; misses 97.5% of true turns) | 0.82 | 50.1% | -4.3 bp (-9.8 to +1.2) | -27.0 bp (-32.5 to -21.5) | -18.0 / -40.7 (n = 8) |

All rows: **Measured**. No detector passes the test pre-stated in 1.4 item 5 (a lower bound of the net above zero). The best 95% upper bound of any gross result is +5.9 bp, a quarter of the cost.

### 2.1 Data, counts and deviations from the pre-state

| Item | Tape | Live bars |
|---|---|---|
| Source | Databento Nasdaq 1-minute prints, masked (max `ts_event` is below 2025-09-17; the loader asserts it) | Webull 1-minute bars |
| Full sessions | 1,763 (2018-09-04 to 2025-09-16), 5 non-full days skipped | 38 (29 Sep to 19 Nov 2026), 28 Sep skipped (partial) |
| Used | 1,751 | 37 |
| S, median (bp per minute) | 13.1 (p10 9.5, p90 21.1) | 9.5 (range 6.6 to 14.3) |
| R = 7 S, theta = 10 S (median) | 92 bp, 131 bp | 67 bp, 95 bp |
| True pivots (zigzag, hindsight) | 5,655 (3.2 legs a session) | 131 |
| Positions D1 / D2 / D3 / D4 | 6,900 / 36,771 / 5,124 / 736 | 152 / 758 / 110 / 8 |

Deviations. Each was decided in the loader, before any tape result.
1. **D-1.** Sessions with more than 5 missing minutes are dropped (11 tape sessions; on the live set only the partial 28 Sep). The pre-state said "carried". Carried flat minutes distort S and VWAP.
2. **D-2.** Tape sessions 2 to 5 use fewer than 5 earlier sessions for S (the same rule as the live set). Session 1 has no earlier session and is dropped.
3. **D-3.** Extra items added AFTER the four results, labelled "post hoc" where they appear: the leg-size table (2.4), the variance ratio (2.4) and the CUSUM benchmark (2.5). They are diagnostics, not rule tests. The variance ratio is one more look at the tape.

Pre-state SHA-256: `7a361ff4b79ab5541f1d4fe35ab2acbc775becc1e9a43c6b5b75048e1f478816`. It was computed at 19:07:01 ET over the text from the heading "## 1. Pre-state (frozen before computing)" to the end of the bullet "Inferred before computing" (the last line of section 1). I re-computed it after the results and it is the same. Section 1 was not edited. Only the STATUS line above it was.

Tape budget. 4 cells spent of the ledger's about 12. One parameter set each. No second set was run.

### 2.2 The cost hurdle, checked

| Check | Result |
|---|---|
| Recompute from `long_term_prediction` (`tbot.sqlite3`, read-only): 1,294 recorded candidate picks, 16 dates. Formula (ask-bid) x 100 + $1.60, divided by (delta x 100 x spot). | Median **22.75 bp**, IQR 16.8 to 39.7, p10 13.4, p90 46.6. The 35 picks the risk rules allowed: 22.6 bp. Spread alone: 21.1 bp. |
| By days to expiry | 0 to 19 days: 17.3 bp (161 rows). 20 to 39 days: 23.5 bp (1,119 rows). 40 days and more: 56.4 bp (14 rows). |
| Confirmed against | `docs/research/losing-trades-2026-11-19/B-refute.md` row 9 (22.7 bp, IQR 16.8 to 39.7). Same figure. **Measured.** |
| What it leaves out | Time decay. For a 28-day contract that is about 0.3% of premium an hour, or about 2 bp of TSLA an hour. **Inferred** from `intelligent-exits-practice-2026-11-18.md` section 4. Gamma, which helps a little on big moves. The quotes are as recorded, and some may be stale. |
| Per position | Each position pays one hurdle. A flip from a call to a put is two positions. D2 opens 21 positions a session, so it pays about 480 bp a session in cost. D1 pays about 90 bp, D3 about 66 bp, D4 about 10 bp. **Measured** (counts) x 22.7. |

For an exit only (sell a call when the turn shows), the exit cost is paid anyway. The hurdle then bites only if the bot buys again on the next leg.

### 2.3 Why the hindsight numbers look good and mean nothing

Look at D2 (the bot's own TR-DON(10)). Same detector, two views.

| | Hindsight view (pick the true turns first) | Causal view (every detection, no selection) |
|---|---|---|
| Question | After a true top, how fast does D2 fire and how much is left? | After D2 fires, what does the price do next? |
| Result, tape | Catches 82% of 5,655 true turns. Median lag 8 min. Median 154 bp of the leg left. 81% of true turns leave at least 22.7 bp. | 36,771 detections. 49.4% old direction first. Mean move in the new direction: 15 min -0.26 bp, 30 min -0.05 bp, 60 min +0.26 bp. Net -22.8 bp. |
| Same on the random-walk placebo | lag 8.0, share left 0.73, 82% pay | gross -0.03 bp, 50.0% old first |

D2 fires 23 times a session. About 3 of those are the first match of a true turn (12.6% of its detections). The other 87% are repeats, early flips or noise. A true turn looks well served only because, with a flip every 17 minutes, some flip always lands soon after the top. The "pays" rate is high because legs are big (median 231 bp, section 2.4), not because the detector knows anything.

Placebo (sign-flip, tape, 40 repetitions; live, 400): every hindsight statistic of every detector equals its real value within noise.

| Statistic | D1 real / placebo | D2 real / placebo | D3 real / placebo |
|---|---|---|---|
| Lag, median (min) | 19 / 18.9 | 8 / 8.0 | 28 / 25.2 |
| Share left, median | 0.51 / 0.50 | 0.72 / 0.73 | 0.47 / 0.48 |
| Turns missed | 24.5% / 23.7% | 18.0% / 17.2% | 50.0% / 46.7% |
| Pays (>= 22.7 bp left), of all turns | 73.8% / 74.5% | 81.1% / 81.6% | 45.5% / 48.7% |
| False alarm, old first of decided | 52.4% / 49.8% | 49.4% / 50.0% | 51.1% / 50.0% |
| Gross per position (bp) | +1.75 / -0.19 (sd 1.2) | -0.05 / -0.03 (sd 0.3) | +2.25 / -0.36 (sd 1.8) |

D4 on the tape: lag 2 / 10.1, share left 0.82 / 0.71, turns missed 97.5% / 94.1%, gross -4.3 / +0.5 (sd 3.2). The detections are too few to read.

The difference "real minus placebo" in gross is +1.9 bp (D1, z 1.1), 0.0 (D2), +2.6 bp (D3, z 1.0) and -4.8 bp (D4, z -1.1). None is above noise. **Measured.**

### 2.4 Is there any drift for a detector to catch? (post hoc diagnostics)

| Diagnostic | Tape | Live bars |
|---|---|---|
| True legs (theta = 10 S): median size and duration | 231 bp, 67 min; 3.2 a session | 160 bp, 58 min; 3.5 a session |
| Same on the sign-flip null | 227 bp, 67 min; 3.4 a session | 164 bp, 56 min; 3.6 a session |
| Legs of 300 bp or more in 60 min or less, per session | 0.335 real, 0.305 null (sd 0.011) | 0.243 real, 0.104 null |
| Legs of 500 bp or more in 60 min or less, per session | 0.065 real, 0.059 null (sd 0.004) | 0.027 real, 0.007 null |
| Variance ratio, k = 5 / 15 / 30 / 60 min (real) | 0.953 / 0.877 / 0.827 / 0.753 | 0.969 / 0.962 / 0.813 / 0.619 |
| Variance ratio, sign-flip null (mean) | 0.964 / 0.914 / 0.868 / 0.804 (sd 0.003 to 0.016) | 0.946 / 0.857 / 0.795 / 0.711 (sd 0.03 to 0.06) |

**Measured.** Reading:
- The pumps and dumps on the tape are the size and number a random walk of the same volatility makes. The 7-year tape has no excess of big fast legs beyond chance (+0.03 a session at 300 bp, about 3 sd; small).
- The live bars (37 sessions, one trending autumn) hold more big fast legs than the null (9 legs against about 3.8 expected for 300 bp or more in 60 min). Small count. **Inferred** only: a trending spell, not a rule.
- The variance ratio is below the null by 0.01, 0.04, 0.04 and 0.05 at 5, 15, 30 and 60 minutes (3 to 4 null sd). TSLA mean-reverts slightly inside the day. It does not trend. The null is itself below 1 because the open and close minutes are rare in overlapping windows, so only the gap to the null is read.
- That small mean reversion fits the signs: after a detection the new direction has a slightly negative 15-minute mean for all four detectors (-0.7, -0.3, -0.8, -4.9 bp). It is under 5 bp, far below 22.7.

Upper bounds on continuation after a detection (30 minutes, session-clustered, 95%): D1 +2.7 bp, D2 +0.3 bp, D3 +2.2 bp, D4 +2.9 bp. **Measured, derived from the t values.** No average continuation near 22.7 bp exists on the tape for these four rules.

### 2.5 If a real drift existed, could a detector catch it? (simulation, post hoc)

Two simulations. Both use noise of 13.1 bp a minute (the tape median) and a known drift. They test detection speed only.

**Canary (pre-stated, 1.6).** Pump of M bp in T minutes, then a dump of the same size and time. 400 draws. D1, D2 shown. "Left" is the bp of the dump left after the first matching flip. "Net" is left minus 22.7 bp if the exit is perfect.

| Pump M, T | D1 caught / lag / left / net | D2 caught / lag / left / net |
|---|---|---|
| 100 bp in 30 min | 71% / 17 / 38 / +23 | 91% / 7 / 69 / +50 |
| 200 bp in 60 min (a typical true leg) | 94% / 19 / 133 / +111 | 96% / 8 / 169 / +148 |
| 300 bp in 30 min | 100% / 9 / 205 / +184 | 100% / 6 / 242 / +222 |
| 500 bp in 15 min | 100% / 3 / 386 / +365 | 100% / 5 / 316 / +292 |

D3 (VWAP) lags 10 to 41 minutes and leaves 28 to 147 bp. D4 looks best (lag 1) only because the canary puts a 3.5x volume spike at the top. That is the best case and an assumption. **Inferred.**

**Best-case benchmark: a Gaussian CUSUM that knows the drift.** It is the fastest possible detector for a known step in drift at a given false-alarm rate. A leg of 67 minutes. One false alarm costs 22.7 bp.

| Drift after the turn | False alarms a day | Mean delay | Caught inside the leg | Mean left | Cost of false alarms a day |
|---|---|---|---|---|---|
| 1.7 bp/min (a weak leg), flat to down | 1.0 | 110 min | 32% | 12 bp | 23 bp |
| 1.7 bp/min, flat to down | 6.6 | 34 min | 90% | 61 bp | 150 bp |
| 3.4 bp/min (the median leg), flat to down | 1.0 | 55 min | 73% | 73 bp | 23 bp |
| 3.4 bp/min, flat to down | 6.5 | 22 min | 98% | 156 bp | 148 bp |
| 3.4 bp/min, up to down (a V) | 1.0 | 23 min | 99% | 151 bp | 23 bp |
| 6.8 bp/min (a violent leg), flat to down | 1.0 | 23 min | 99% | 302 bp | 23 bp |

**Inferred.** Reading: IF a dump were a steady drift, the best possible detector at one false alarm a day would catch a V (3.4 bp a minute after a rise) or a violent leg (6.8 bp a minute) in about 23 minutes and leave 150 to 300 bp. For the median leg as a plain flat-to-down drift (3.4 bp a minute) it needs 55 minutes and leaves 73 bp, still above 22.7. For a weak drift (1.7 bp a minute) it needs 110 minutes and leaves 12 bp, below the cost. So lag decides only for weak legs. The tape says the drift is not there on average (section 2.4). Its legs match a random walk, and the mean continuation after a detection is about 0.

### 2.6 Halves, and the live bars

| Detector | Gross 2018 to 2021 (n positions) | Gross 2022 to 2025 (n) | Net interval, first half | Net interval, second half |
|---|---|---|---|---|
| D1 | -0.4 (3,271) | +3.7 (3,629) | -26.8 to -19.4 | -22.3 to -15.6 |
| D2 | +0.0 (17,186) | -0.1 (19,585) | -23.3 to -22.0 | -23.4 to -22.2 |
| D3 | +3.6 (2,320) | +1.2 (2,804) | -24.1 to -14.0 | -26.0 to -16.9 |
| D4 | -8.9 (425) | +2.1 (311) | -39.1 to -24.1 | -28.3 to -12.6 |

**Measured.** Only D3 has the same gross sign in both halves, and its gross is +1 to +4 bp. The sign of D1 and D4 flips. The live bars do not contradict the tape: no detector shows a positive net, and the live gross values (-7.3, +0.5, -13.9, -18.0 bp) are within the placebo noise for D1, D2 and D4 (placebo sd 6, 1.3, 28). D3 live gross -13.9 bp has t -2.6 on 110 positions in 37 sessions. One of eight live numbers. Not a finding.

---

## 3. Does any detector leave enough of the move to pay the cost?

**Plain answer: no.**

- Per true turn, picked with hindsight: yes, a detector with a lag of 8 to 19 minutes often leaves more than 22.7 bp (D1 74%, D2 81% of true turns). The same is true on pure noise, so it says nothing about skill.
- Per detection, with no hindsight: no. The mean gross is -4 to +2 bp per position. The best case among the four (+2.2 bp) is one tenth of the cost.
- Why: a 1-minute TSLA bar has 13 bp of noise. A turn detector that fires every 17 minutes (D2) or every 90 minutes (D1) is wrong about half the time. Each detection costs 22.7 bp. Quick detectors pay the cost too often. Slow detectors (D3: 28 minutes) fire after about half of the move.
- What would change this: a real, steady drift after a turn of 3 bp a minute or more, known in advance. The tape shows no such drift on average. It could exist on some days (news, volume). Section 5 says what is untested.

**Opinion.** Credence that a causal price-bar turn detector, at any threshold, makes money after the option cost on TSLA: 2% (range 0.5 to 5). Credence that the four detectors here do: under 1%. Basis: the placebo equals the real tape on every hindsight number, the upper bounds of the average continuation are 3 bp, and earlier cells on the same tape also found nothing.

### 3.1 Compared with the dead families and earlier results

| Earlier result | Source | What it found | This study |
|---|---|---|---|
| T01: 11 direction signals on the 8-year tape | ledger row T01 | 0 of 11. The tape cannot resolve 5 to 15 bp. | Same: the best gross is +2.2 bp with an interval from -1.1 to +5.9. It is below the tape's resolution and below the cost. Family `direction_filters_on_tape`. |
| M1: MACD/RSI turn rule (the operator's own "sell on turn") | ledger row M1 | Gross -8.5 bp, net -19.4 bp, wins 33.7% against 57.9% needed. The exit on the indicator lowers the win rate. | D1 to D3: gross about 0, net -20.5 to -22.8. D4 gross -4.3. Same order as M1. Family `macd_rsi_threshold_forms`. |
| 5 Oct study: exit on reversal | ledger line 181 | -4.77 bp (t -1.68); -9.23 bp on 2024 and later. | D4 (a reversal bar): -4.3 bp (t -1.5). Same sign and size. |
| M5: ADX trend, "still falling or about to turn" | ledger row M5 | After a strong down-trend the price was higher 30 minutes later 51.9% against 50.4%. No ADX band separates them. | 30-minute hit rates after a detection: 48.6% to 50.2%. Same coin flip. Family `price_bar_regime_classifiers`. |
| M6: market context for the knife-or-bottom question | ledger row M6 | No context separates a real bottom from a falling knife. 81.8% saw a worse extreme later. | D1 to D4: 50% of detections see the old direction first. Same. |
| Exit tuning on current entries | ledger T03; dead family | 13 exits all negative. | Turn exits are exits of the same kind. Family `exit_tuning_on_current_entries`. |
| Tick-level give-back on 21 `long_term` lots | `stale-candidates-and-between-cycle-exits-2026-11-19.md` section 3.7 | -$864 on ticks, -$397 on cycles. A faster read sees more peaks and sells more. | Same mechanism at the TSLA level: D2 sees 23 flips a session and pays 480 bp a session in cost. |
| Acting on 5-second watch ticks, 21 lots | same note, section 3.6 | -$975, -$860, -$745 at 1, 2, 3 ticks. | Consistent: faster noise reading loses. |
| Bot's TR-DON trend-turn replay | `intelligent-exits-practice-2026-11-18.md` section 4 | Cut winners (-$135 to -$325). | D2 is TR-DON(10) on the underlying. Gross 0 on 36,771 detections. Selling at the flip neither helps nor hurts on average. |
| Dead-family test `time_of_day_alone`, `longer_dated...` | dead-families.json | Dead. | Not touched. |

No dead family is reopened. The four detectors are close relatives of `direction_filters_on_tape`, `price_bar_regime_classifiers` and `exit_tuning_on_current_entries`. The family list asks for a new data tier or a stated reason. This study offers neither, so it adds one more null and does not reopen anything.

### 3.2 The bot's own turn detectors, and a correction

| Item | Record |
|---|---|
| `long_term_trend_shadow` (TR-DON(10), `tbot.sqlite3`, read-only, 12 `long_term` lots, 12 to 19 Nov) | 8 lots had an adverse edge. 2 were in profit at the fire (+$50 and +$16 at the fire mark). 6 were not (-$25, -$10, -$20, -$120, -$95, -$5; sum -$275). The column is the P&L at the fire mark. It is not a comparison with holding. **Measured**, n = 12 lots on 3 sessions (12, 16 and 19 Nov), below every floor. |
| `long_term_giveback_shadow` (14 rows) | 7 fired: +$25, +$15, +$5, +$15, +$75, +$5, +$14 (sum +$154). 3 more were armed and never fired. Counterfactual P&L at the fire bid. Re-based under the same-day rule, every give-back setting lost to no give-back by $184 to $687 on 21 lots (`C-refute.md` section 1.5a). |
| **Correction.** The brief for this study, and `docs/audit/research/long-term-reversal-exit-2026-11-10.md`, say that the loss-side trend exit went 0 of 6. | `DESIGN-exits-v2.md` line 24 (F10) is about 6 STOP exits that fired on a bid 900 s old and won 0 of 6. It is not a trend-exit result. No loss-side TR-DON result existed when the design said "profit-only". The shadow table above is the first record. D2 here is the first measurement of the rule on the underlying: gross 0 per flip. |

---

## 4. Published evidence (web, neutral queries)

| Source | Finding | Grade |
|---|---|---|
| Neely and Weller, intraday FX rules (search summary) | Out-of-sample profit exists with costs at zero. Once costs and trading hours are included, no excess return. | S |
| Reviews of technical rules (search summaries of several papers) | Rules look good in-sample or before cost. The edge rarely survives cost and out-of-sample tests. Data snooping removes many. | S |
| Heston, Korajczyk, Sadka 2010 (search summary) | Within the day, half-hour returns reverse. At lags of whole days they continue. | S |
| Cross-horizon return autocorrelation (search summary) | Near zero below one minute. Lowest at about 15 minutes. Sub-minute continuation in large stocks and in stress. | S |
| Page, Lorden 1971, Moustakides 1986 (search summary) | The CUSUM test is the fastest for a given false-alarm rate. Delay grows like ln(false-alarm time) divided by the divergence mu^2/(2 sigma^2) per sample. | S |
| `intelligent-exits-academic-2026-11-18.md` | No paper tests a long single-leg option exit by turn rule. Technical rules were not selectable ex ante (Bajgrowicz and Scaillet 2012). | R (earlier note) |

**Inferred.** The published picture fits the measurement here: within-day reversal, no continuation, and costs that remove the rest. No source reports a turn detector that pays after option costs.

---

## 5. What was NOT tested

- A turn detector that uses news, options flow or a regime filter set in advance. That is a new data tier. The ledger allows it. This study did not touch it.
- A "fade" version (buy the dump). The signs are mixed (D4 gross -4.3 bp means fading D4 would earn +4.3 gross), far under 22.7 bp, and it would be a fifth cell.
- Thresholds other than the pre-stated ones. One set each, by design.
- Fills at option prices. Everything is in TSLA bp with a flat 22.7 bp hurdle. Gamma helps a little on large moves. Decay costs about 2 bp an hour.
- Tape volume is Nasdaq prints only. D4 on the tape is a weaker test than D4 on consolidated volume. The live D4 has 8 positions.
- Stale or back-filled live bars. 16 of the 38 live sessions were back-filled (`B-refute.md` row 3). Their price content is the same. Only timing differs.
- Whether a rule for exits only (not re-entry) helps. The forward mean after D2 is 0 within 0.4 bp. A turn exit then neither adds nor removes expected value, and it avoids the second cost. This is a statement about the mean. It says nothing about tails.
- Multiplicity. 4 pre-stated cells, plus 3 post hoc diagnostics. No correction is needed to read "no survivors".

## 6. Files

- Scripts and outputs (scratchpad, a reboot can clear it): `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/P2/` (`load_tape.py` masked loader with volume, `load_live.py`, `det.py` the four detectors, the zigzag, the placebo mirror, `pipe.py`, `run_tape.py`, `run_live.py`, `run_null.py`, `canary.py`, `cusum.py`, `legs.py`, `vr.py`; results in `tape_real.json`, `live_real.json`, `null_tape.json`, `null_live.json`, `canary.json`, `cusum.json`).
- Sources read: `docs/audit/research/LEDGER-what-has-been-tried.md`, `dead-families.json`, `docs/audit/DESIGN-exits-v2.md`, `docs/research/intelligent-exits-academic-2026-11-18.md`, `docs/research/intelligent-exits-practice-2026-11-18.md`, `docs/research/stale-candidates-and-between-cycle-exits-2026-11-19.md`, `docs/research/gap-audit-2026-11-19/C-refute.md`, `docs/research/losing-trades-2026-11-19/B-refute.md`, `docs/research/money-research-2026-11-16.md` (section 3, budget).
- Nothing in `src/`, `tests/`, settings or the live process was changed. No `.env` was read. The sealed tape year was not read: the loader drops by `ts_event` before any other column is used. The one boundary chunk (up to 2,000 rows) is read into memory and filtered in the next statement. No value from those rows was used or printed.
