# P3. Does "sell the pump, re-buy the next leg" pay on TSLA options after costs?

Read-only study, part P3 of the pump-and-dump study. Written Thu 19 Nov 2026 (request received about 19:01 ET). Short plain sentences (ASD-STE100).
The operator's words (19 Nov 2026, about 19:01 ET): when TSLA pumps, sell at a small profit; if it is coming down, sell; if it goes up again, buy the contract again.
Labels: **Measured** = a query or a replay of recorded data shows it. **Inferred** = derived from measured numbers by a stated step. **Opinion** = my judgement, with a credence. **MODELLED** = computed from a pricing model, never a recorded price.
Sample rule: under 30 independent observations is a description, not a finding (CLAUDE.md section 5).
Sealed data: every tape row from 2025-09-17 on was dropped by the masked loader before any value was used (masked tape: 1,763 full sessions, 2018-09-04 to 2025-09-16). Nothing from 2025-09-17 to 2026-09-16 was read. Live bars start 2026-09-29; the option book was read from 2026-09-17 on only. No `.env` read, no test run, no code or setting changed.

## 0. Answer

**No. The policy does not pay after costs.** Three pre-stated variants, all negative on the masked tape, none clearly better than random timing.

| Item | Result | Label |
|---|---|---|
| Round-trip cost, bot contracts ($300 to $1,000 premium, delta 0.24 to 0.38) | $26 to $30 (real trips: $26.2 paid, $29.3 at the printed far side); model $28.7 | Measured |
| **Break-even TSLA move for one round trip** | **about 24 bp (0.24%, $0.92 at $380)**; range 18 to 32 bp over delta 0.24 to 0.38 and cost $26 to $30; 13 bp on the tighter Sep-Oct quotes, 21 bp on the Nov quotes | Measured + Inferred |
| Share of TSLA legs above 24 bp | 54% / 66% / 74% of all 15 / 30 / 60-minute windows (masked tape); 38% / 50% / 59% (live). But a rule that confirms the pump (0.25%) and sells a retrace (0.25%) needs a leg above 0.74%: 35% of 0.25%-zigzag legs, 58% of 0.40%-zigzag legs (masked); 29% and 54% (live) | Measured |
| Round trips a day, operator-literal policy (V1) | 6.4 (masked, cap 8 binds on most days), 4.8 (live) | Measured |
| What the trades actually earned (V1, 11,276 trades) | TSLA moved **-1.2 bp** per trade in the trade's direction (95% CI -2.6 to +0.3), against 24 bp needed. Gross at mid +$1.4 a trade; cost $28.7; **net -$27.3 a trade, -$175 a session** | Measured (MODELLED option) |
| vs buy-and-hold to 15:40 (same entry) | V1 -$184 a session (t -24.0), V2 -$80 (t -8.8), V3 -$39 (t -4.3); live: -$153 (t -3.8), -$94 (t -1.7), -$46 (t -0.9) | Measured (MODELLED) |
| vs random timing, same exits, same number of trades | per trade V1 -27.3 against -27.2 (random side) and -24.7 (random, bot side rule); V2 -24.4 against -27.8 and -21.4; V3 -30.2 against -26.7 and -25.3. Re-buy timing is **not better than random**; V1 and V2 are worse than random timing with the bot's side rule (t -2.59 and -2.35) | Measured (MODELLED) |
| Zero spread (fees only) | V1 +$1.3, V2 +$4.2, V3 -$1.7 a trade: there is no gross edge for a spread to eat | Measured (MODELLED) |
| Real recorded quotes, 15 dense live sessions | V1 -$28.7 a trade (52 of 63 trades matched), V2 -$32.9 (34 of 40), V3 +$1.7 (14 of 15). A description (n=15 sessions); the model said -26.6, -26.3, +16.6 on the same sessions | Measured |
| Credence the operator-literal policy is net-positive going forward on this account | **2%** (V2 3%, V3 5%) | Opinion |

**The one part that might help (Opinion, credence 15% that it is real and positive):** use a late-day pump as the **exit** of a lot that is already held (14:00 to 15:25), not as a new entry. After a 30-minute pump of 0.5% to 1.0% the next 20 to 30 minutes moved -4 to -5 bp against the pump on the masked tape (n 712 to 1,523 per cell, uncorrected t -1.8 to -2.6; it does not survive a 32-cell correction). That is about $6 a contract at delta 0.33 and costs no extra round trip. It is far below the 24 bp a new round trip needs. It deserves a shadow arm, not a build.

## 1. What the 3 Oct 2026 study tested, and how this question differs

Source: `docs/audit/research/overnight-and-reversal.md`, section 2.2 (rows E11 to E18), 2,002 TSLA sessions, 2018-09-04 to 2026-09-16 (this study uses only the part before 2025-09-17).

| 3 Oct test | What it did | Result |
|---|---|---|
| E11, E12 | Counted days with a 1.0% move from the open within 30 minutes, and give-backs of half that move within 2 hours, against a coin-toss path with the same minute volatility | 79% against 77%; give-back 80% against 83%. TSLA is no more "pump then fade" than a random path |
| E15 | The operator's earlier leg: after the half give-back, buy the OPPOSITE side for 60 minutes | +7.2 bp gross against a 7.3 bp hurdle |
| E16 (FL05) | Ride the first leg, then reverse | +16.9 bp gross, +4.5 bp over its hurdle, 43% of it from 2022; without 2022 the excess over the hurdle is -1.2 bp |
| E17 | **Hindsight flip**: sell the realised peak and fade 60 minutes (an oracle) | **+302 bp a session on TSLA against +297 bp on a random path** with the same volatility; causal rules capture 3 to 7% of it |

**Reading, said exactly.** The oracle is NOT unprofitable: +302 bp a session is about 12 times the 24 bp break-even here. The finding is that the oracle's prize comes from TSLA's volatility, not from any TSLA-specific structure: a coin-toss path pays the oracle the same. So no persistence or reversal pattern was found to help a causal rule, and the causal rules reached 9 to 21 bp a session gross. CLAUDE.md section 4 (LONG-TERM-TREND-SHADOW) records the same reading when it scoped out "an automatic rebuy after a reversal-sell".

**This question differs in three ways.** (1) It re-buys the SAME side when the move resumes; the 3 Oct test faded or flipped to the opposite side. (2) It prices real option costs each trip ($28.7 a round trip, 6.4 trips a day), where the 3 Oct hurdle was a single flip. (3) It starts from the bot's own entry rule and exit ladder and compares against hold and against random timing with the same exits. It does not contradict the 3 Oct result; it confirms it for a new policy shape.

## 2. Frozen pre-statement (written before any replay result)

Three policy variants, the entry rule, the option model, the costs, the controls and the pass rule are fixed here. Nothing in this section was changed after a result was seen. If a later section differs, the later section says so and gives the reason.

**Data.** Tape: `sess_masked.pkl` made by the masked loader (rows before 2025-09-17 00:00 ET only; 1,763 full sessions, 2018-09-04 to 2025-09-16; the sealed year was never read). Live: the bot's own 1-minute TSLA bars from 2026-09-28 (`bars/webull-*.jsonl`, `load_day`), which start after the sealed window.

**Time.** A decision uses a closed 1-minute bar. The fill is at the open of the next bar. No entry from 15:30 (bar index 360). Every open lot is sold at the open of the 15:40 bar.

**Entry (the bot's own read_direction).** After the close of a bar, direction = sign(close / session open - 1) when the move is at least 0.15%, else none. The first bar with a direction starts the first round trip: call if up, put if down.

**Option model (MODELLED, not recorded).** Black-Scholes, r = 4%, no dividend, constant sigma = 0.50, 15 days to expiry at entry (29 days as a sensitivity). The strike is chosen at each entry so that |delta| = 0.33. The option is re-valued from the underlying with time running to the 16:00 expiry moment. P&L is scaled to a TSLA price of 390 (premium about $850). Buy at mid x (1 + s/2), sell at mid x (1 - s/2), s = 3.3% of mid, fee $0.13 per round trip. Sensitivity: s = 2.5% and 3.7%. The model has no change of implied volatility, no skew and no stale quote, so it flatters a long-premium trade.

**Exits (the same in all three variants).** All tests are on the underlying, on closed bars.
- Take profit (TP): the favourable move from the fill price is at least 0.50%.
- Give-back (GB): once the favourable move has reached 0.25% (on closes), sell when the close is 0.25% of price below the peak close.
- Stop: the adverse move from the fill price is at least 1.30% (about minus 20% of the premium).
- Flat: sell at the 15:40 open.

**Re-entry.**
- **V1 operator-literal.** After a sale, buy the SAME side again when the close is at least 0.25% beyond the lowest (call) or highest (put) close since the sale, and at least 15 minutes after the sale (the bot's re-buy cool-off). At most 8 round trips a day.
- **V2 breakout re-buy.** As V1, but the close must also exceed the best close of the previous leg (a new high for a call, a new low for a put).
- **V3 sell and stay out.** The same exits, no re-buy: one round trip a day.

**Comparators.**
- H1 hold: the same first entry, sold at the 15:40 open, no stop.
- H2 bot ladder: the same first entry, take profit at +1.00% of the underlying (about +15% of premium), stop at -1.30%, sold at 15:40; one round trip.
- RND-side: the same exit rules on random entry times, same number of round trips per session as the variant, random side. 200 draws per session.
- RND-dir: as RND-side, but the side is the bot's direction at the random time (random if none).

**Q1 definitions.** Break-even move B = the TSLA move that pays the round-trip cost at the contract's delta, with the gamma and the time cost of the hold stated. Legs = zigzag swings of 1-minute closes at reversal thresholds 0.25%, 0.40% and 0.60%. Share of legs above B, and share of all 15, 30 and 60-minute windows with a move above B.

**Pass rule (frozen).** A variant "pays" only if all four hold. (1) Mean net P&L per session on the masked tape is above zero. (2) It beats H1 and RND-side by an amount whose session-level t-statistic is at least 2.4 (the 0.05 level over 3 variants, two-sided). (3) The same sign holds on the live sessions. (4) The result survives s = 3.7% and one extra bar of lag. Otherwise: "does not pay". Under 30 independent sessions a number is a description. A model result is labelled MODELLED.

Pre-statement file sha256 (the text of section 2 above, as written at 19:05 ET, before any replay): `b303ffd3182580148adbab54b9c663d7efaf14dad9c135a4199ecaa030e931a4`.

## 3. Deviations from the pre-statement (all disclosed)

| # | What changed | Why | Effect |
|---|---|---|---|
| 1 | The random control was first built as sequential non-overlapping draws. It made 2.3 trades a session against 6.4 for V1. I replaced it with n independent random-time trades, same exit rules. | The count did not match the variant. | Per-trade results were the same in both builds (-26.9 and -27.3 a trade for V1). I report the matched build. |
| 2 | Added a sensitivity: implied vol = trailing 20-session realised vol (5-minute returns plus the overnight gap), floor 0.30, cap 1.20. | Constant 0.50 flatters a long-premium trade in the high-vol years (2018: 0.66, 2020: 0.81 realised). The pre-statement already said the model flatters. | Shown as a row in the sensitivity table. Conclusions do not change. |
| 3 | A third control, RND-re (first trade kept, the later trades at random times, same side), was added for V1 and V2. | It isolates the re-buy timing, which is the operator's idea. | Reported. |
| 4 | The live set has 38 sessions (2026-09-29 to 2026-11-19), 1,000 random draws a session. The masked set has 100 draws a session. | Cost of compute. | None. |

## 4. Q1: the cost arithmetic

### 4.1 What a round trip costs (Measured)

Recorded book, `option_book` from 2026-09-17, unique quotes, window = the bot's picks: 14 to 30 days to expiry, |delta| 0.24 to 0.38, mid $3 to $10, spread under 10% of mid (169,398 quotes, 42 sessions).

| Period | quotes | median spread | median delta | median gamma | median theta/day | break-even TSLA move (median, p10 to p90) |
|---|---|---|---|---|---|---|
| Sep to Oct (30 sessions) | 147,206 | $0.15 (2.0% of mid) | 0.298 | 0.0090 | $0.33 | 13.0 bp (8.5 to 21.3) |
| Nov (12 sessions) | 22,192 | **$0.25 (3.3%)** | 0.300 | 0.0089 | $0.43 | **21.1 bp (12.9 to 41.5)** |
| Nov, spread within the bot's 3.75% gate | 13,359 | $0.20 (2.6%) | | | | 17.2 bp (11.6 to 23.0) |
| 21 real `long_term` round trips, 4 to 19 Nov (C-costs, refuted and confirmed) | | $26.2 paid, $29.3 at the printed far side | | | | 22.5 to 25.9 bp at delta 0.30 |

The recorded Nov spread is the spread the bot meets today. The Sep to Oct spread was tighter, so the 3 Oct and 16 Oct briefs saw cheaper options than 19 Nov does. The model spread of 3.3% of mid ($28.7 on a $865 contract) matches Nov.

### 4.2 Break-even TSLA move (Inferred: cost divided by delta, with a gamma term; spot $380, gamma 0.009)

| Round-trip cost | delta 0.24 | delta 0.30 | delta 0.38 |
|---|---|---|---|
| $26 | 28.0 bp ($1.06) | 22.5 bp ($0.86) | 17.9 bp ($0.68) |
| $28 | 30.1 bp ($1.14) | **24.2 bp ($0.92)** | 19.2 bp ($0.73) |
| $30 | 32.2 bp ($1.22) | 25.9 bp ($0.99) | 20.6 bp ($0.78) |

Time cost of the hold: theta $0.33 to $0.43 a day is about $1.4 to $1.8 a contract an hour. A 60-minute hold adds about 1 bp to the break-even. It is not the lever; the spread is.

**Rule of thumb (Inferred).** A sale at a gross profit under about $28 a contract is a net loss by construction. The bot's R6 cost gate (CLAUDE.md section 4: friction must be at most a quarter of the target) wants a target of at least about $112 gross, about 0.9% of TSLA at delta 0.33, which is what the +15% `long_term` target already is. A "small profit" sale sits below R6's own bar.

### 4.3 How many round trips a day

| Policy | trips a day, masked (1,763 sessions) | live (38 sessions) | friction a day at $28.7 a trip |
|---|---|---|---|
| V1 operator-literal | mean 6.4, median 7, 90th percentile 8; 84% of sessions at 5 or more; the cap of 8 binds | mean 4.8, median 4; 47% at 5 or more | **$184 masked, $138 live** |
| V2 breakout re-buy | mean 2.9, median 2; 19% at 5 or more | 2.7, median 2 | $84 / $78 |
| V3 sell and stay out | 1 | 1 | $29 |

The bot's own limits would allow this: R20 caps `long_term` fires at 10 a day, and R21's $2,000 envelope allows two lots of $865 at once. V1 never hits 10.

### 4.4 TSLA legs against the break-even move (Measured)

Zigzag swings of 1-minute closes. A swing is a leg once the price has reversed by the threshold R. Every leg is at least R by construction, so "above 24 bp" is trivially 100% when R is 0.25% or more. The useful column is the leg size a causal rule needs: 24 bp break-even + 25 bp to confirm the pump + 25 bp give-back = 74 bp.

| R | sample | sessions | legs a session (mean) | median leg | share of legs above 33 bp | above 50 bp | **above 74 bp** | above 100 bp |
|---|---|---|---|---|---|---|---|---|
| 0.25% | masked | 1,763 | 36.9 | 0.57% | 84% | 58% | **35%** | 20% |
| 0.25% | live | 38 | 23.6 | 0.52% | 80% | 52% | **29%** | 16% |
| 0.40% | masked | 1,763 | 20.5 | 0.84% | 100% | 85% | **58%** | 38% |
| 0.40% | live | 38 | 12.0 | 0.78% | 100% | 85% | **54%** | 35% |
| 0.60% | masked | 1,763 | 11.5 | 1.17% | 100% | 100% | **84%** | 62% |
| 0.60% | live | 38 | 6.8 | 1.07% | 100% | 100% | **78%** | 57% |

| Window | masked: median \|move\|, share above 24 bp | live: median \|move\|, share above 24 bp |
|---|---|---|
| 15 min | 0.27%, 54% | 0.17%, 38% |
| 30 min | 0.37%, 66% | 0.24%, 50% |
| 60 min | 0.51%, 74% | 0.31%, 59% |

**Inferred.** Big legs are common (TSLA is volatile, and 2026 is calmer than 2018 to 2022). The hard part is not that legs are too small. A causal rule enters after the move has started and sells after it has turned, so it keeps a slice of the leg, and the slice has to beat 24 bp. Section 5 measures that slice.

## 5. Q2: the replays

### 5.1 Setup in one paragraph (details are in section 2)

Entry: the bot's own direction rule (first bar whose close is 0.15% or more from the session open; call if up, put if down). Exits on closed 1-minute bars, fills at the next bar's open: take profit at +0.50% of TSLA, give-back of 0.25% after a 0.25% peak, stop at -1.30%, flat at 15:40. V1 re-buys the same side after a 0.25% resume and a 15-minute cool-off. V2 re-buys only on a new leg high. V3 stays out. Option: Black-Scholes, 15 days, delta 0.33, sigma 0.50, spread 3.3% of mid, $0.13 fees, P&L scaled to a $390 TSLA (premium about $865). **MODELLED.**

### 5.2 Primary result, per contract (spread 3.3%, 15 days, sigma 0.50)

Masked tape, 1,763 sessions (2018-09-04 to 2025-09-16). "Per trade" is net after cost.

| Policy | trips a session | net a session | t | net a trade (95% CI, session bootstrap) | gross at mid a trade | sessions up |
|---|---|---|---|---|---|---|
| H1 hold to 15:40 | 1.00 | +8.9 | 0.92 | +8.9 | +38.3 a session | 44% |
| H2 bot ladder (+1.0% / -1.3%) | 1.00 | -25.1 | -6.56 | -25.1 | +3.7 | 52% |
| **V1 operator-literal** | 6.40 | **-174.7** | -31.3 | **-27.3** (-29.0 to -25.6) | +1.4 | 23% |
| **V2 breakout re-buy** | 2.93 | **-71.5** | -19.3 | **-24.4** (-27.3 to -21.8) | +4.4 | 37% |
| **V3 sell, stay out** | 1.00 | **-30.2** | -11.1 | **-30.2** (-35.3 to -24.9) | -1.5 | 52% |

Live bars, 38 sessions (2026-09-29 to 2026-11-19). A description (under 100 trades for V2 and V3).

| Policy | trips a session | net a session | t | net a trade (95% CI) | gross at mid a trade |
|---|---|---|---|---|---|
| H1 hold | 1.00 | +62.4 | 1.11 | +62.4 | +92.6 a session |
| H2 bot ladder | 1.00 | +12.2 | 0.53 | +12.2 | +41.7 |
| V1 | 4.82 | -91.1 | -2.76 | -18.9 (-32.6 to -6.2) | +9.9 |
| V2 | 2.71 | -31.9 | -1.80 | -11.8 (-24.8 to +0.2) | +17.1 |
| V3 | 1.00 | +16.1 | 1.39 | +16.1 (-7.5 to +37.6) | +45.6 |

**Measured.** All three variants lose on the masked tape, in every one of the 8 years (V1 per trade by year 2018 to 2025: -27.4, -25.5, -26.2, -24.1, -30.9, -28.5, -26.7, -28.8). On the live 38 sessions V1 and V2 lose and V3 is up $16 a session with a 95% interval that includes zero.

**Why V1 loses (Measured, masked tape, V1 trades by exit).**

| Exit | share of trades | net a trade | TSLA move | hold |
|---|---|---|---|---|
| Take profit (+0.50%) | 43.2% | +$51.4 | +61.7 bp | 21 min |
| Give-back (retrace after a pump) | 31.0% | -$25.9 | +2.8 bp | 27 min |
| Stop (-1.30%) | 18.6% | -$196.7 | -142.5 bp | 46 min |
| Flat at 15:40 | 7.2% | -$68.7 | -30.3 bp | 108 min |
| All | 100% | **-$27.3** | -1.2 bp | 34 min |

**Inferred.** "Sell at a small profit" makes a win worth +$51 and the average other trade worth -$87 (stop -$197, give-back -$26, flat -$69). Break-even needs 63% of trades to end at the take profit (p x 51.4 = (1 - p) x 87.2); the policy gets 43%. The sell-on-retrace leg ("if it is coming down, sell") earns +2.8 bp of TSLA, which is zero after a 24 bp cost. Every re-buy adds one more full spread.

### 5.3 Against hold and against random timing (paired, session level, $ a session)

Random controls use the same exit rules and the same number of trades as the variant. RND-side = random side; RND-dir = the bot's side rule at the random time; RND-re = first trade kept, re-buys at random times on the same side.

| Comparison | masked: mean difference (t) | live: mean difference (t) |
|---|---|---|
| V1 minus H1 | -183.5 (-24.0) | -153.4 (-3.79) |
| V2 minus H1 | -80.3 (-8.8) | -94.3 (-1.71) |
| V3 minus H1 | -39.1 (-4.3) | -46.3 (-0.89) |
| V1 minus RND-side | -0.8 (-0.14) | +38.2 (1.13) |
| V1 minus RND-dir | -16.7 (-2.59) | +18.9 (0.52) |
| V1 minus RND-re | -4.2 (-1.13) | -1.9 (-0.08) |
| V2 minus RND-side | +9.8 (2.31) | +39.4 (2.19) |
| V2 minus RND-dir | -8.9 (-2.35) | +23.4 (1.28) |
| V2 minus RND-re | **-16.8 (-6.34)** | -21.2 (-1.57) |
| V3 minus RND-side | -3.5 (-1.28) | **+42.8 (3.70)** |
| V3 minus RND-dir | -5.0 (-1.78) | +38.7 (3.21) |

Per trade, net (masked): V1 -27.3 against -27.2 / -24.7 / -26.7 (RND-side / dir / re); V2 -24.4 against -27.8 / -21.4 / -18.7; V3 -30.2 against -26.7 / -25.3.

**Measured.** On 1,763 sessions the re-buy timing is no better than random timing. V2's "buy the new high" re-buy is clearly worse than a random re-buy (t -6.3): buying the breakout buys the local top, on average. The only positive-looking cell is V3 against random timing on the 38 live sessions (+$43 a session, t 3.7). It is not repeated on the 1,763 masked sessions (-$3.5, t -1.3), it rests on the bot's side rule being right in the 38 live sessions (H1 earned +50 bp of TSLA there against -9.5 bp on the masked tape), and V3 is still one trade a day at $29 cost. Treat it as a lead for the shadow log, not a result.

### 5.4 Pass rule (frozen in section 2) applied

| Variant | (1) net above zero on the masked tape | (2) beats H1 and RND-side, t at least 2.4 | (3) same sign on live | (4) survives s 3.7% and one bar of lag | Verdict |
|---|---|---|---|---|---|
| V1 | No (-174.7) | No (-183.5; -0.8, t -0.14) | No (-91.1) | n/a | **does not pay** |
| V2 | No (-71.5) | No (-80.3; +9.8 but t 2.31, below 2.4) | No (-31.9) | n/a | **does not pay** |
| V3 | No (-30.2) | No (-39.1; -3.5) | Yes (+16.1, not significant) | n/a | **does not pay** |

### 5.5 Sensitivity (net a trade; H1 is a session figure; masked tape; RND-dir in the last three columns)

| Config | H1 a session | V1 | V2 | V3 | RND-dir V1 | RND-dir V2 | RND-dir V3 |
|---|---|---|---|---|---|---|---|
| Primary: spread 3.3%, 15 d, sigma 0.50 | +8.9 | -27.3 | -24.4 | -30.2 | -24.7 | -21.4 | -25.3 |
| Spread 2.5% | +16.0 | -20.4 | -17.5 | -23.3 | -17.8 | -14.4 | -18.4 |
| Spread 3.7% | +5.3 | -30.8 | -27.9 | -33.7 | -28.2 | -24.8 | -28.7 |
| 29 days to expiry | -15.3 | -39.2 | -36.6 | -42.8 | -36.4 | -33.0 | -36.9 |
| Sigma = trailing realised vol | -8.1 | -34.0 | -30.5 | -35.7 | -31.3 | -27.3 | -30.5 |
| One extra bar of lag | +8.7 | -27.1 | -24.1 | -30.9 | -24.5 | -21.4 | -25.2 |
| **Zero spread, fees only** | +38.1 | **+1.3** | **+4.2** | **-1.7** | +3.9 | +7.3 | +3.3 |

Live 38 sessions, the same table (net a trade): V1 -18.9 / -12.0 / -22.4 / -30.3 / -10.3 / -27.3 and +9.7 at zero spread; V2 -11.8 / -4.8 / -15.3 / -23.2 / -3.1 / -29.0 and +17.0; V3 +16.1 / +23.2 / +12.5 / +4.3 / +24.8 / +3.6 and +45.5. V1 and V2 are negative in every cost-bearing row; V3 is positive in every live row; at n=38 the primary row's 95% interval includes zero.

**Measured.** The verdict does not depend on the spread assumption: at a spread of zero the variants earn about $1 to $4 a trade. A 24 bp cost is what turns a zero-edge policy into a loss. The H1 gross of +$38 a session is a model artefact: with sigma fixed at 0.50 a long option gains from TSLA's large moves (gamma), while the TSLA move itself in the H1 trades averaged -9.5 bp. With sigma tracking realised vol, H1 is -$8.

### 5.6 Real recorded quotes (15 dense live sessions, Measured; a description)

Method: the same trade schedule (entry bar, exit bar, side) from the underlying replay. Entry: the recorded TSLA contract of the side with |delta| nearest 0.33 (hot band 14 to 21 days, mid $3 to $10, spread at most 5%, quote age at most 30 s), at the first snapshot at or after the fill bar's open (within 120 s), at the ask. Sale: the first recorded quote of the same contract at or after the exit bar's open (within 180 s), at the bid. A trade with no quote is dropped. Sessions with 250 or more snapshot times: 2026-09-29, 09-30, 10-01, 10-05, 10-07, 10-08, 10-13, 10-14, 10-19, 10-28, 10-29, 11-02, 11-05, 11-18, 11-19.

| Policy | trades | matched | real net a trade | real mid-to-mid a trade | spread of the entry quote | model net a trade, same sessions |
|---|---|---|---|---|---|---|
| H1 | 15 | 10 | -105.1 | -83.3 | 28.5 | +36.0 |
| H2 | 15 | 13 | -34.0 | -9.8 | 28.1 | -6.5 |
| V1 | 63 | 52 | **-28.7** | -8.2 | 21.3 | -26.6 |
| V2 | 40 | 34 | **-32.9** | -12.4 | 21.8 | -26.3 |
| V3 | 15 | 14 | **+1.7** | +27.1 | 28.2 | +16.6 |
| RND-side / dir / re for V1 (same exits) | 63,000 each | 79 to 89% | -20.5 / -27.7 / -24.8 | | | |

**Measured.** On recorded quotes V1 and V2 lose about as much as the model said (-28.7 and -32.9 against -26.6 and -26.3). The model is not too harsh on the variants. The sessions are mostly Sep to Oct, when the spread was $0.15 (about $21 a round trip); Nov quotes cost more, so this is the kinder cost. 10 to 14 matched trades for H1 and V3 are noise.

### 5.7 The pump itself, on the underlying (Measured; before any option cost)

First time in each time bucket that the 30-minute close-to-close move reaches 0.5% (or 1.0%), up or down. Forward move in the pump's direction from the next bar's open, in bp (positive = continuation = the re-buy side wins; negative = reversal = the sell-the-pump side wins). Masked tape, one event per session per bucket. t in brackets, uncorrected.

| Bucket | pump size | n | +10 min | +20 min | +30 min | +60 min |
|---|---|---|---|---|---|---|
| 09:45-11:00 | 0.5% | 1,759 | +3.6 (2.20) | +3.7 (1.69) | +2.7 (1.04) | +1.4 (0.42) |
| 11:00-14:00 | 0.5% | 1,750 | +3.2 (2.80) | +2.9 (1.82) | +4.1 (2.17) | +5.9 (2.30) |
| 14:00-15:10 | 0.5% | 1,523 | +1.0 (1.03) | +0.8 (0.58) | +0.2 (0.12) | 0.0 (0.01) |
| 15:10-15:25 | 0.5% | 1,033 | -1.5 (-1.26) | **-5.2 (-2.56)** | | |
| 09:45-11:00 | 1.0% | 1,615 | +4.6 (2.62) | +4.4 (1.90) | +4.7 (1.71) | +3.4 (0.97) |
| 11:00-14:00 | 1.0% | 1,321 | +3.9 (2.77) | +4.4 (2.18) | +6.6 (2.76) | +6.3 (2.02) |
| 14:00-15:10 | 1.0% | 712 | -1.6 (-0.83) | -4.4 (-1.80) | -5.3 (-1.82) | -8.0 (-1.66) |
| 15:10-15:25 | 1.0% | 352 | -2.1 (-0.73) | -3.3 (-0.67) | | |

Live (n 3 to 38 a cell): every cell has |t| under 1.5. A description.

**Measured.** After a pump TSLA continues by 3 to 7 bp in the morning and midday and gives back 4 to 8 bp late in the afternoon. Both are 3 to 8 times smaller than the 24 bp break-even. Of the 24 cells with data (32 planned; the +30 and +60 minute cells after 15:10 have no room before the flatten) none reaches the corrected bar (|t| about 3.1; the largest is 2.80). The share of +20-minute moves above 24 bp is 27% to 38%; for comparison 40% to 44% of the V1 trades and of their random-timing controls moved more than 24 bp in their direction. **Inferred:** a re-buy after the pump is a bet on a +3 to +7 bp drift that costs 24 bp.

## 6. Q3: what the published literature says

Labels: **C** = cited from a page I opened through a search (abstract, repository or summary page). I did not read the full papers; any figure I took from a secondary summary is marked second-hand. No request carried any identity.

| Source | What it finds | Fit to this policy |
|---|---|---|
| Gao, Han, Li, Zhou, "Market intraday momentum", J. Financial Economics 129(2), 2018, 394-414 ([EconPapers](https://econpapers.repec.org/RePEc:eee:jfinec:v:129:y:2018:i:2:p:394-414)) | S&P 500 ETF, 1993 to 2013: the first half-hour return predicts the last half-hour return. Also found in ten other ETFs (C) | An index effect on the LAST half-hour. The bot flattens at 15:40, so the last half-hour is outside its window. It is about one ETF, not a single stock, and it says nothing about re-buying after a retrace |
| Baltussen, Da, Lammers, Martens, "Hedging demand and market intraday momentum", JFE 142(1), 2021 ([IDEAS](https://ideas.repec.org/a/eee/jfinec/v142y2021i1p377-403.html)) | Market intraday momentum across asset classes, 1974 to 2020, attributed to gamma hedging demand (C, second-hand summary) | Same: an end-of-day market-level effect |
| Heston, Korajczyk, Sadka, "Intraday patterns in the cross-section of stock returns", J. Finance 65(4), 2010 ([EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:65:y:2010:i:4:p:1369-1407)) | A stock's return in a half-hour predicts its returns at the same half-hour of later days (lags of 13, 26, 39 half-hours), for about 40 trading days. Short-term reversal is put down to temporary liquidity imbalances of under an hour plus bid-ask bounce. Timing trades can cut costs by about the effective spread (C) | A cross-day pattern, not a within-day pump. The within-hour reversal is the same size class as the 3 to 8 bp I measured |
| Zarattini, Aziz, Barbon, "Beat the Market: an effective intraday momentum strategy for S&P500 ETF (SPY)", SFI 24-97 ([IDEAS](https://ideas.repec.org/p/chf/rpseri/rp2497.html)) | Noise-area breakout on SPY, 2007 to 2024: 19.6% a year, Sharpe 1.33 net of assumed costs, in-sample (second-hand summary). A third-party QuantConnect run attributed to it shows Sharpe 0.486 (unverified) | Shares or an index ETF, where costs are far below 24 bp. In-sample. One position a day, not a re-buy loop |
| Zarattini, Barbon, Aziz, "A profitable day trading strategy for the U.S. equity market", SFI 24-98 ([IDEAS](https://ideas.repec.org/p/chf/rpseri/rp2498.html)) | 5-minute opening-range breakout on over 7,000 stocks, 2016 to 2023, stocks in play; a Sharpe of 2.81 is quoted by a summary ([CXO Advisory](https://www.cxoadvisory.com/individual-investing/intraday-trading-of-overactive-stocks-via-opening-range-breakout/)); the abstract was behind a paywall (second-hand) | Shares, stocks screened for unusual volume; the repository's ledger (LL11) lists it among the positive published results, "from the authors' own backtests". No option costs |
| Non-news and news moves, "Jumps, news, and subsequent return dynamics: an intraday study", working paper ([SSRN 2667658 mirror](https://www1.villanova.edu/dam/villanova/VSB/assets/marc/marc2018/SSRN-id2667658.pdf)) | Returns without news tend to reverse; returns with news tend to continue (C, working paper, review status not confirmed) | A pump on news continues and a pump without news fades. I did not join news times to the tape, so I could not test the split. It is the one lead with a mechanism |
| Q. Review of Economics and Finance 81 (2021) 123-133, via search result ([EconPapers](https://econpapers.repec.org/RePEc:eee:quaeco:v:81:y:2021:i:c:p:123-133)); authors not confirmed | Extreme one-minute moves in Nasdaq-100 stocks: about 31% of the move reverses in the next minute (C, second-hand) | Reversal lives at the one-minute scale, which a 60-second cycle and a spread of 3.3% of premium cannot trade |
| Muravyev and Pearson, "Options trading costs are lower than you think", RFS 33(11), 2020, 4973-5014 ([EconPapers](https://econpapers.repec.org/RePEc:oup:rfinst:v:33:y:2020:i:11:p:4973-5014)) | Effective spreads of traders who time executions are under 40% of the conventional measure; the average is about a quarter lower; the gain goes to traders who can predict quote changes (C, second-hand) | A retail market-order round trip pays the quoted spread: the 21 real trips cost $26.2 on paper fills and $29.3 at the printed far side. It does not rescue a 24 bp cost |
| This repository, ledger row LL11 (`docs/audit/research/LEDGER-what-has-been-tried.md`) | Published intraday edges are 2 to 6 bp a day gross; 7,846 intraday rules on 5-minute SPY data: none significant after data-snooping control | Same size class as my 3 to 8 bp |

**Inferred answer.** The published momentum and reversal effects are real in the sense that they were found, but they are small and they are for shares or index products. The best gross edges quoted are 2 to 6 bp a day, and my own event study on TSLA gives 3 to 8 bp after a pump. A round trip on the bot's contracts costs about 24 bp of TSLA, 4 to 10 times the gross edge. The effects do not survive option costs. The one unusually large published number (Sharpe 2.81, shares, stocks in play) uses a screen for unusual activity on thousands of names and one entry a day, and does not describe a re-buy loop on options.

## 7. Q4: the answer

**Does the operator's policy pay after costs? No.**

| Claim | Evidence | n | Credence |
|---|---|---|---|
| Sell the pump at a small profit, sell if it comes down, re-buy the same side when it resumes (V1) does not pay | Net -$27.3 a trade, -$175 a session, negative in 8 of 8 years; TSLA moved -1.2 bp (CI -2.6 to +0.3) per trade against 24 bp needed; equals random timing; zero-spread gross is +$1.3 a trade; real quotes -$28.7 a trade | 11,276 trades in 1,763 sessions; 183 trades in 38 live sessions; 52 trades on real quotes (15 sessions) | **98% that it does not pay** (credence it pays: 2%) |
| Re-buying only on a breakout (V2) does not pay | -$24.4 a trade; worse than random re-buy (t -6.3) | 5,158 trades | 97% that it does not pay |
| Selling at a small profit and staying out (V3) does not pay on the long tape | -$30.2 a trade on 1,763 sessions; +$16.1 on 38 live sessions, interval includes zero | 1,763 / 38 sessions | 95% that it does not pay (5% pays) |
| A "small profit" under about $28 gross is a net loss by construction | cost arithmetic, section 4.2 | | near certain (Inferred) |

**Which part might pay (Opinion).**

| Idea | Why it might | Why it probably does not | Credence it adds money |
|---|---|---|---|
| Use a late pump as the exit of a lot already held (14:00 to 15:25), no new round trip | After a 30-minute pump of 0.5% to 1.0% the next 20 to 30 minutes gave back 4 to 8 bp (n 712 to 1,523 a cell). That is about $6 a contract at delta 0.33 with no extra spread | Uncorrected t -1.8 to -2.6, fails a 24-cell correction; live n 6 to 24; at $6 a lot it is about 20% of one spread | **15%** that it is real; worth a record-only arm, not a build |
| Fewer round trips | Each avoided round trip saves $28.7 with certainty. V1 makes 6.4 a day | It only removes the loss; it does not make a gain | n/a (sign is certain: fewer is better) |
| A cheaper contract | Spread 2.5% gives -$20 a trade, 2.0% about -$16 | Still negative while the gross edge is about zero | below 5% |
| Pumps on news continue, pumps without news fade | Published working paper, mechanism is clear | Not tested here (no news times joined); the bot has no news-timed entry; a screen on news is a new data tier | 8% that it clears costs on options |
| Sell at the +15% target, not at +0.5% | The bot's own ladder (H2) at +1.0% / -1.3% earns -$25 a trade on the tape and +$12 a session live: no better | The ladder's target is already the one R6 allows | n/a |

**What would change my answer.** A spread below about 0.5% of premium (not available on single-name options), or a measured mean continuation of 24 bp or more per leg (the tape gives 3 to 8 bp and a 1,763-session interval of -2.6 to +0.3 bp for V1), or a news filter that finds legs worth 24 bp. None exists today.

**Recommendation (Opinion).** Do not build a re-buy loop on paper. If the operator wants the idea tracked, add V1, V2 and V3 as record-only shadow arms on the recorded book, so the evidence grows without risking paper money. CLAUDE.md section 4 and the 70% rule in the ledger apply: nothing near 70% exists here.

## 8. Limits and what was not verified

1. **The option is a model.** Black-Scholes with constant sigma, no change of implied volatility, no skew, a spread fixed at 3.3% of mid. It flatters a long-premium trade (the ledger measured IV falling 0.7 to 1.4 points in the first hour after morning fills). The real-quote replay on 15 sessions agrees with it for V1 and V2 (-28.7 and -32.9 against -26.6 and -26.3) but not for H1 or V3 (10 to 14 trades).
2. **Triggers are on closed 1-minute underlying bars.** The bot's exits read a fresh printed bid on a 60-second cycle and can be refused or delayed (stale quote, breaker). One extra bar of lag changes nothing here; a real delay of several minutes was not modelled. The model pays no slippage beyond the spread; paper fills are $3.2 a trip kinder than the printed far side.
3. **Policy numbers were fixed once** (+0.50%, 0.25%, 0.25%, 1.30%, 15 minutes, cap 8). I did not tune them. Other values are untested; the cost arithmetic says a smaller take profit only makes it worse and a larger one is the bot's own ladder (H2).
4. **The entry rule is the bot's own (read_direction).** On the masked tape it has no skill (H1: -9.5 bp of TSLA per trade). The comparison of the re-buy against random timing does not depend on it (RND-dir and RND-side agree), but a better entry signal is a different study.
5. **Independence.** Session-level t-statistics assume sessions are independent. Volatility regimes cluster; the same sign in each of 8 years limits the risk but does not remove it. Live n=38 and real-quote n=15 are descriptions.
6. **The tape is Nasdaq prints, not the national best bid and offer;** it contains the 2020 and 2022 splits (all measures are returns; the realised-vol sensitivity drops gaps over 25%). The first live session available is 2026-09-29 (the 28th had under 380 bars).
7. **Not tested:** the opposite-side flip (the 3 Oct study did), expiries other than 15 and 29 days beyond one sensitivity, a news-timed pump, intrabar highs and lows (closes only), a put-and-call pair. The unopened sealed year was not used, and I would not use it for this: the tape only screens and a pass would prove nothing (dead-families.json, direction_filters_on_tape).
8. **Literature** was read through search summaries and abstract pages, not the full papers. Figures from secondary summaries are second-hand.
9. **Dead-family check.** The idea sits inside `direction_filters_on_tape` and `time_of_day_alone` (dead-families.json): no measured edge on the data held. This study adds 11,276 more trades to that record and finds the same.

## 9. Reproduce (read-only; scratch files, not in the repository)

Folder: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/P3/`. `lib3.py` (masked and live loaders; asserts the tape ends before 2025-09-17 and skips live dates up to 2026-09-16), `sim3.py` (option model, exit tables, variants, controls), `run3.py` (trade lists), `eval3.py` / `eval5.py` / `eval6.py` / `ci.py` (tables, sensitivity, exit mix, intervals), `real3.py` with `loadbook2.py` (real quotes), `q1a.py` / `q1b.py` / `q1c.py` (costs, break-even, legs), `pump_events.py` (section 5.7), `prestate.md` (the frozen text). Random seed 20261119.
