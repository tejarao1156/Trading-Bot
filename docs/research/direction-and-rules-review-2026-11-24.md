# Why calls lost on an up day: the direction reading, every rule, and what to change (24 Nov 2026)

Research only. No code, setting, rule or live process is changed by this work. Every proposal waits for his word, one item at a time.

## Live status (updated as each part lands; times read from the clock, Eastern)

| # | Part | Status | Started | ETA | Note |
|---|---|---|---|---|---|
| R1 | Every bullish/bearish reading: what it measures, what it said on 23 Nov, how often it is right | **done** | 02:23 | 02:54 | The buy signal is a level (above today's open), not a trend; no reading beats a coin on 40 sessions |
| R2 | The market against TSLA: was the market up, how TSLA follows it, what a market reading would cost to add | **done** | 02:23 | 02:44 | All of the market's gain was the gap: QQQ closed 0.75% below its open; TSLA rose 2.83% from its open |
| R3 | Why a right direction still lost money: option prices, IV, spread, contract choice, day type | **done** | 02:23 | 02:56 | The lots needed about +1.1% to +1.4% of TSLA after entry; TSLA gave at most +1.25% and then gave it back |
| R4 | Every rule of the four strategies, its evidence, and how each can be validated | **done** | 02:23 | 02:45 | Every rule has unit tests; none has a running forward money test (the nightly loop is not installed) |
| R5 | Outside evidence: gap days, IV after gaps, intraday trend signals, market data sources | **done** | 02:23 | 02:39 | 23 Nov was a market-wide rebound (S&P +4.73%, Nasdaq +6.51%); most of it was in the opening gap |
| V | Independent check of the report's numbers and proposals | **done** | 03:01 | 03:19 | 11 of 13 claims confirmed; the IV and spread split, the 10% arithmetic and the market reading corrected; a 15% stop replay added |
| F | Final report | **done** | 03:19 | 03:19 | This file |

## His words (24 Nov 2026, 02:19:52 ET, copied from the session)

"Can you do a detailed research on what is going on? Because you're buying calls, but a market is going up, but the Tesla was not going up, right? This is one of the issue. I'm not able to understand what is exactly wrong with this thing, because market is going up, but we were not able to make money, right? So there are multiple things. So you have a thing which shows you it is bullish or bearish. Can you look into everything, and can you look into all the rules and how we can validate and how we can enhance those? And if we need something that need to be integrated, also do that research, do that end-to-end, make no mistake, and then suggest me what changes we have to make. In terms of code and everything, all the new features, and as well as strategies and rules. Make no mistakes."


## 0. Short answer

1. **Why the paper calls lost on 23 Nov (-$530.53, 4 lots).** They were bought after the move was over. TSLA gapped +8.39% at the open and rose 3.7% more in 8 minutes. The 4 buys came at $387 to $389, about 65% to 72% of the way from the open to the day's high. After 10:11 TSLA went nowhere ($388.88 at 10:11, $388.48 at 15:40). Each lot needed about +$4.40 to +$5.40 of TSLA for its +15% target; TSLA gave at most +$4.85 and then gave it back. IV fell after each buy, and the spread cost about $140. (M; R1, R3, V)
2. **The "bullish" reading.** It is one number: is TSLA's last closed price at least 0.15% above today's 09:30 open? It is a level, not a direction of motion. After a large gap it stays "up" all day unless TSLA falls back 3% to 5%. On 23 Nov it read "up" on 230 of 230 recorded cycles. The header chip "drive up +x%" shows the same number. (M; R1, V C1)
3. **"The market went up, TSLA did not."** The data says the opposite inside the day. All of the market's gain was the opening gap: QQQ opened +7.81% and closed 0.75% below its open; SPY +5.00% and -0.28%. TSLA rose 2.83% from its open and led QQQ by 4.0 to 4.6 points at every snapshot from 10:02 to 15:01. The calls lost because the move was already spent, not because TSLA lagged the market. (M; R2, V C8)
4. **Other readings did turn away from "up"** (the chart gate, the 5-minute MACD, the trend check, the MACD/RSI rule), but `long_term` reads none of them. On 40 sessions none of them, and no simple alternative, beats a coin at 30 or 60 minutes. The live rule is right 50.4% of 30-minute windows (n=419). (M; R1, V C7)
5. **The economics.** The +15% target and the 20% stop need about the same stock move (about $5). The spread costs about 3.5% of the premium up front. A fair-price model gives about -$21 to -$30 a lot for this rule with no edge. The same-day era (19 lots, 3 sessions) made +$140.50, and all of it came from one trend day (20 Nov, +$768.94); the other 13 lots lost $628. (M and modelled; R3, V C10, C11)
6. **A data gap at the day's high.** The held price read got no price from 10:31:57 to 10:39:30 ET (read timeouts, HTTP 500, then HTTP 401), and TSLA made its high at 10:32 inside that gap. Lot 3's unseen peak may have reached its +15% target (a delta estimate, I); the bot could not sell on a price it never received. (M for the gap; I for the peak; V C3)
7. **Stops.** On the 18 same-day lots, replayed on recorded fresh bids: stop 20% +$751; stop 15% +$371; stop 10% +$176 (target 15% in each). 15% was better only on 23 Nov (+$135) and worse on 19 Nov (-$240) and 20 Nov (-$275). The operator chose 15% for this week on 24 Nov at 03:04:26 ET; it is set (section 6). (M, hindsight, before fees, insufficient; V C6, C6b)
8. **Validation.** Every rule has unit tests. None has a running forward money test: the nightly loop is not installed, no control rule is registered, and the daily review has never written a row. Without these, no idea gets forward evidence. (M; R4, V C9)
9. **Not claimed:** any edge; that any proposed rule would have made money beyond Monday; that 2.5 sessions of the 15% stop can show anything (insufficient by construction).

## 1. What happened on Mon 23 Nov 2026 (M)

| Item | Value | Source |
|---|---|---|
| TSLA Friday close, Monday open | 345.82, 374.84 (+8.39%) | bot bars; public close 385.46 matches to the cent |
| TSLA high | 393.83 at 10:32 ET | bars |
| TSLA at 10:11 and 15:40 | 388.88 and 388.48 (bar opens) | bars |
| QQQ | +7.81% gap, -0.75% open to close, +7.00% close to close | stockanalysis.com, stocktitan.net (R2, V) |
| SPY | +5.00% gap, -0.28% open to close | same |
| Lot 1: 18 Dec 420C | 09:38 $9.85 -> stop 09:52 $7.70: -$215.13 | ledger |
| Lot 2: 11 Dec 420C | 10:04 $7.25 -> stop 12:49 $5.75: -$150.13 (best recorded bid +11.0%) | ledger |
| Lot 3: 11 Dec 415C | 10:11 $8.60 -> stop 13:36 $6.85: -$175.13 (best recorded bid +12.2%) | ledger |
| Lot 4: 18 Dec 415C | 13:38 $9.65 -> 15:40 sale $9.75: +$9.86 | ledger |
| Split of -$530.53 | stock about -$157; IV -$181 to -$216; spread and slip -$140 to -$180; time -$14 (the IV and spread parts depend on the entry quote used) | R3, V C4 |

## 2. The gaps in `long_term`'s rules

| # | Gap | Evidence |
|---|---|---|
| G1 | "Up" means "above today's open", not "rising" | R1: 230 of 230 cycles "up"; flat after 10:11 |
| G2 | No check for buying late in a move | buys 65% to 72% of the way from the open to the high |
| G3 | No gap or market awareness | QQQ was below its own open at every buy (R2) |
| G4 | No check of the option price | window IV above every earlier recorded session at that clock (R3); IV fell after each buy |
| G5 | Stacking on one signal | lot 3 bought 7 minutes after lot 2 while lot 2 was open; R22 blocks only the opposite side |
| G6 | No pause after a stop | lot 4 bought 2 minutes after lot 3's stop |
| G7 | No profit protection | lots 2 and 3 reached +11% and +12% and ended at the -20% stop |
| G8 | Target and stop of equal size in stock terms; the spread up front | R3 section 6.1 |
| G9 | Blind minutes on the held read during a Webull 401/500 spell | V C3: no price 10:31:57 to 10:39:30 |

What the evidence says about fixing them (R1, R2, R3, V; LEDGER and dead-families): G1 and G2 sit in the dead families `direction_filters_on_tape` and `price_bar_regime_classifiers` (0 of 11 signals on 1,173 sessions; the extension cap tested worse in 8 of 9 sets). G3: a QQQ-from-open reading leans 52% to 56% right at 30 minutes on 28 sessions, post hoc and not established (V corrected R2's "no prediction"). G4: IV level did not separate winners from losers on the lots. No reading in the first 30 or 60 minutes predicts what TSLA does after minute 60 (1,743 tape sessions, Holm p 1.0). So no gap has a measured fix; each candidate is a hypothesis.

## 3. The readings in the bot (R1)

| Reading | What it measures | Acts or records | On 23 Nov |
|---|---|---|---|
| `long_term` `read_direction` | last closed close vs the 09:30 open, at least 0.15% | **acts** (paper buys) | up on every cycle |
| opening drive chart gate | 5-min MACD histogram not shrinking, close vs EMA20, RSI not exhausted | records (mode `record`) | pass at lot 1; veto at lots 2, 3, 4; 203 of 235 reads were vetoes |
| 5-min MACD/RSI rule | RSI extremes plus a histogram turn | shadow | PUT signals at 10:00 and 10:10 |
| desk mean reversion | RSI bands | shadow | "down" 75 times from 09:35 to 12:29 |
| Donchian trend, regime | 10-bar channel; momentum regime | records / exit shadow | down at lot 4 |
| header chip "drive up +x%" | the same move from the open | display | showed "up" all day |

## 4. What is not a fix (already tested or dead)

Stop 10% (-$1,094 on 20 days; -$575 on 18 lots), the +13% to +18% band, an early sale near +10% or a give-back (Q12, held), waiting after the open, one entry a day, an extension cap, skipping gap days, the chart-gate veto on paper, a different contract (R3: alternatives had the same sign on 12 of 12 lots), longer or in-the-money contracts, and wider MACD/RSI lines (since the 18 Nov loosening 3 of 11 signals were right, against 8 of 12 before). See `docs/research/day-review-2026-11-23.md` section 6.3.

## 5. What changes, as approved on 24 Nov 2026 (the build plan, section A7)

Paper (`long_term`): (1) the stop 15% for this week (done 03:05:51 ET); (2) a profit floor (arm +10%, sell at the price paid), research and replay running, live only when every gate passes. Records (bot code, no decision change): the entry record with the gap, the climb already made, the move needed, the IV against the same clock, the other readings; the post-mortem fix; one give-back and trend record per lot; the drive arms while refused; the `macd_rsi` priced what-if rows; the desk's silent readings; the 401 text; SPY and QQQ recorded (no trading; VIX stays held, Q4). Reports: the fair-price benchmark; desk plain and mirror apart; the daily 15% against 20% table. Page: the chip says "above today's open". Shadow tests, one field each against the current rule: `@stop20`, one open lot, a pause after a stop, `@floor_ride`, `@dte21`, trend agrees, market agrees, skip expensive options, the stop on the mid, `macd_rsi` default lines, the drive's ADX and fade, and chain-derived direction. **Arms that use price-bar features (trend agrees, gap) are in dead families: each needs a stated reason in its rule file; his words of 24 Nov are that reason, a hypothesis acted on by decision.** Nothing touches a held row (20, 46, 49, Q12, Q4, 52, PAPER-2).

## 6. The 15% stop (set 24 Nov 2026, 03:05:51 ET)

One settings row, `long_term_stop_fraction` 0.15 (was 0.2), read back; `long_term` parameter version 4; loaded at the 06:00 restart. A 15% stop fires on a TSLA fall of about $3.4 to $4.0 for these calls (IV flat), against about $4.8 to $5.7 at 20%. The replay of the same-day lots favours 20% (section 0, item 7). Rollback: `config_sync --set long_term_stop_fraction=0.2`, then a restart. Side effects: a WARNING line on each settings refresh; never run a bare `config_sync --apply` (it would delete the row). Dated entry: CLAUDE.md, LONG-TERM-STOP-15.

## 7. Sources

Digests (local, scratch): R1 direction readings, R2 market, R3 option economics, R4 rules and validation, R5 outside evidence, V the checker: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/research-1124/digests/`. Ledger copy of 23 Nov 16:39:53 ET. CLAUDE.md, LEDGER-what-has-been-tried.md, dead-families.json.

## 8. Not verified

The unseen peak of lot 3 (no price exists). R5's news causes for the market rebound (outside sources, not checked by the checker). The fair-price model is a model (its time convention moves each cell by up to about $15). The 15% replay uses about one book snapshot a minute; the real stop reads 5-second ticks.
