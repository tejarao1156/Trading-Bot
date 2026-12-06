# Pump and dump: when it happens, can we spot it, and does "sell the pump, buy again" pay

Research report, 19 Nov 2026 (written 19:40 ET). Read-only: no code, setting or order was changed. Your ask at about
19:01 ET: identify the move up and the move back down; does it happen only at the opening, in the regular session or
near the close; sell the pump at a small profit and buy again on the next leg.

Sources, each checked by an independent refuter: `docs/research/pump-and-dump-2026-11-19/` P1 (when), P2 (spotting a
turn), P3 (sell and buy again) and `P1-refute.md`, `P2-refute.md`, `P3-refute.md`. Data: the TSLA 1-minute tape
2018-09-04 to 2025-09-16 (1,763 sessions; the sealed final year was masked before use and not read), and the bot's own
bars for 38 live sessions (29 Sep to 19 Nov 2026, in-sample). Labels: **M** measured, **I** inferred, **O** opinion
with a credence. Under 30 independent observations a number is "insufficient", under 10 "noisy".

## 0. The answer

1. **On average, no time of day has more up-and-back-down swings than TSLA's own volatility predicts** (0 of 36
   pre-stated cells) [P1, P1-refute]. This test cannot tell whether real pump-and-dumps happen: on the real tape it
   could not see a planted pump-and-dump even on 1 session in 4 [P1-refute]. The open has the most swings per hour because it is the most volatile: 29% of the day's squared moves
   fall in its first 7.7% of minutes. A random path with the same volatility makes the same number of swings.
2. **None of the four tested turn detectors pays the cost:** they fire 8 to 28 minutes after the real top or bottom (a random path gives
   similar numbers, so this is not evidence of detection), and after a detection TSLA keeps going in the new direction
   only about as often as it comes back. None of four detectors (a pullback from the high, the bot's
   10-bar channel break, a cross of the day's average price, a volume spike) pays the option cost; the best gross
   upper bound is +5.9 bp against a hurdle of about 23 bp [P2, P2-refute: rebuilt independently, same result].
3. **"Sell the pump at a small profit, buy again on the next leg" loses after costs**: about -$27 a trade on 1,763
   sessions (option prices MODELLED), negative in every year; V1 did worse than random timing with the same number of
   trades (t -2.59, uncorrected, one of 22 comparisons; V2 mixed) [P3, P3-refute].
   Each round trip costs about $28, so TSLA must move about 0.24% your way before a trade breaks even (0.30% on the
   18-19 Nov quotes). Your rule would make about 6 round trips a day: about $180 a day in costs.
4. **One lead was found by a check (not tested by anyone):** after very large, very fast moves, TSLA tended to give
   back part of the move (section 4). It was found after looking at the data, so it is a lead for a shadow record,
   not a finding.

## 1. When do pumps and dumps happen [P1, P1-refute]

| Time (ET) | Swings of 1% or more per hour, real vs chance | Fully given back within 30 min, real vs chance | More than chance? |
|---|---|---|---|
| 09:30-10:00 | 2.14 vs 2.19 | 52.5% vs 53.6% | No (equal) |
| 10:00-11:30 | 1.11 vs 1.15 | 23.6% vs 30.5% | No (fewer) |
| 11:30-14:00 | 0.58 vs 0.60 | 15.8% vs 21.5% | No (fewer) |
| 14:00-15:30 | 0.48 vs 0.49 | 21.4% vs 25.0% | No (fewer or equal) |
| 15:30-16:00 | 0.25 vs 0.25 | — | No |

- A big opening move (1% or more in the first 30 minutes) is not reversed later in the day more often than chance.
- The "fewer give-backs than chance" result is mostly produced by the chance model: against a stricter model the gap
  falls by 70-80% [P1-refute]. It does **not** mean that large moves hold.
- Since 2021, TSLA's 30-60 minute behaviour is close to random (the slight mean reversion seen earlier is mostly in
  2018-2020) [P1-refute, P2-refute].
- **Limit (refuted claim corrected):** the test is not only weak for rare events: on the real tape it could not see a
  planted 3% pump-and-dump even on 1 session in 4. "No pattern" covers average swings; it says nothing about whether
  real pump-and-dumps occur [P1-refute].

## 2. Can the bot spot the turn in time [P2, P2-refute]

| Detector | Detects (median) after the real turn | False alarms | Net per trade after costs (95%) |
|---|---|---|---|
| Pullback from the running high or low | 19 min | 52% | -21.0 bp (-23.4 to -18.3) |
| 10-bar channel break (the bot's TR-DON) | 8 min | 49% | -22.8 bp (-23.2 to -22.3) |
| Cross of the day's average price (VWAP) | 28 min | 51% | -20.5 bp (-23.8 to -16.8) |
| Volume spike with a reversal bar | 2 min, but misses 97.5% of turns | 50% | -27.0 bp (-32.5 to -21.5) |

The lag is not the problem; the false alarms are. Each detection costs about 23 bp, and after a detection the next
move is a coin flip. A small morning pattern (09:51-10:30, +3 to +10 bp, upper bound +16.7 bp) appeared after the fact and is under the
median cost (it may not be under the cost of high-delta contracts, about 13.5 bp) [P2-refute].

## 3. Sell the pump, buy again [P3, P3-refute]

| Policy (pre-stated; option prices MODELLED) | 1,763 sessions, per trade | vs holding to 15:40, per session (the hold is also modelled and flattered: +$8.9 a session, -$23.6 on a trading clock) |
|---|---|---|
| V1: sell on a pullback after a pump, buy the same side again when the move resumes | -$27.3 (-$30.7 with intraday decay) | -$184 |
| V2: buy again only on a new high of the leg | -$24.4 | -$80 |
| V3: sell once and stay out | -$30.2 | -$39 |

- With no spread at all, V1 makes only +$1.3 a trade: there is no gross gain for costs to eat [P3, P3-refute].
- On real recorded option quotes (15 sessions; corrected for a filter that dropped winners) V1 was -$19.4 a trade;
  on 18-19 Nov it was -$60.1 (12 trades) [P3-refute].
- The 3 Oct study's "perfect timing" result is a hindsight ceiling; no rule that only sees the past reaches it
  [P3-refute].
- The late-day "exit on a pump" lead is downgraded: about 4-5 bp, below the cost, in two dead families; credence 5%
  or less [P3-refute].

## 4. The one lead: very large, fast moves partly reverse

| Evidence | Size | Strength |
|---|---|---|
| After a 3-6 sigma 1-minute move, the next 30 minutes | -5.3 bp against the move (z -4.1) | post hoc [P1-refute] |
| After a 3 sigma 5-minute move between 10:00 and 11:30 | -19 bp, about 15% of the move (z -3.0) | post hoc [P1-refute] |
| After a move of 5% or more within 30 minutes (68 cases on the tape) | -48 to -62 bp in the next 20-30 minutes (t -2.0 to -2.3) | post hoc, uncorrected, no option cost [P3-refute] |

- Only the last row is larger than the option cost (about 23-30 bp). It is rare (68 cases in 7 years, 34 of them in
  2020) and was found after about 66 looks at the data, so it is **sign evidence, not a finding** (O, my opinion: 10%
  that it is real and usable).
- Today's 340 put does **not** fit this shape: it was a slow 2.5-hour slide, bought 12 minutes after the low inside a
  14-minute base. The evidence is about a 5% move within 30 minutes, not a move measured from the open; moves from
  the open tended to continue slightly, not significantly (B-entry F5; t 1.77 on the masked tape); a from-the-open cap
  was proposed as `long_term@ext2` in the losing-trades study and is not registered.
- It cannot be confirmed on the sealed final year: the entry study already used that year for distance-from-the-open
  rules. It can only be confirmed on new sessions, and with about one such move a month, slowly.
- It touches the dead family `direction_filters_on_tape`, which reopens only with a new data tier; a shadow record is
  allowed, a rule is not, until new data or your word.

## 5. What goes into the plan (Friday 20 Nov, each a proposal)

| # | Item | Kind | Your word |
|---|---|---|---|
| PD-1 | Do **not** build a sell-the-pump, buy-again loop on paper | My recommendation | Yes (your decision) |
| PD-2 | A shadow record of "big fast moves": every 3-sigma 5-minute move and every 5% move within 30 minutes (the evidence's own trigger), with the next 30 minutes and what `long_term` did | Record only (no order) | No (shadow) |
| PD-3 | Only after PD-2 has data: a shadow rule "no `long_term` buy in the direction of a 5% move within the last 30 minutes" (not a from-the-open cap: that was proposed as `long_term@ext2` in the losing-trades study and is not registered) | Shadow test, pre-registered; dead family `direction_filters_on_tape` | **Yes** (a rule in a dead family) |
| PD-4 | A shadow exit arm: sell a held lot after a large fast move in its favour | Dead family `exit_tuning_on_current_entries` (at most two exit arms allowed) | **Yes**, even for the shadow arm |
| PD-5 | Mask the sealed tape year in every future study's loader | Process (lesson logged 19 Nov) | — |

## 6. What the checks corrected

- "A random path reproduces every detection number": not every number (10 of 23 differ), but the money result is the
  same [P2-refute].
- "TSLA mean-reverts slightly within the day": only in 2018-2020; close to random since [P1-refute, P2-refute].
- "Fewer give-backs than chance means large moves hold": not supported; the direct tests show a small partial reversal
  after large fast moves [P1-refute].
- The real-quote replay dropped winners; corrected, V1 is -$19.4 a trade, not -$28.7 [P3-refute].
- The late-day exit lead: 5% or less, not 15% [P3-refute].
- The final check withdrew my example that today's 340 put fits the big-fast-move shape, and corrected PD-3 and PD-4.
- Two studies' pre-statements were saved after their results; their timing rests on the agents' word. One study's code
  kept an unfinished last leg that its pre-statement said it dropped [P1-refute, P2-refute].

## 7. Not verified

The option results use a model (P3's real-quote replay covers 15 sessions only). The live bars are 38 sessions,
in-sample, 16 of them back-filled. The published papers were read through summaries. No shadow rule named here has
been written, registered or run.
