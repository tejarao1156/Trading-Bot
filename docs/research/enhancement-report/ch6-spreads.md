# Chapter 6. Option spreads and bid-ask cost

Written Sunday 15 Nov 2026. Report only. No profit is promised.
Tags: [V] verified (report and section, file:line, or query). [NV] not verified. [V-W] verified by this chapter's writer by a read-only query or file read. Tiers: T1 own data, T2 primary source or paper, T3 secondary, T4 reasoning. Status: SURVIVED, CHANGED, NEW (refuter), NEW-W (chapter writer, unchallenged), DROPPED.
Repo HEAD da48a282 plus uncommitted tree. Data: `~/.trading-bot`.

"Option spread to buy" has two meanings. This chapter covers both: (1) multi-leg structures; (2) the bid-ask cost of single legs.

## 1 Answer first

1. No multi-leg order can leave the bot today. The adapter refuses it (`webull.py:2720`). All four proposers build one long leg. Only long_term acts. [V: C1 C07; C4 C52]
2. The only multi-leg record, shadow arm S4, holds zero valid rows: 56 rows, 7 dates. It opens at 00:00 ET and on weekends. On 3 dates it chose the same-day expiry and could not close. Repair it first (SPRD-1). [V-W]
3. A debit vertical costs 4.2x to 7.5x its near leg per unit of delta at 1-3 DTE (W = 5). Break-even move: 19-24 bp against 4-5 bp. LEDGER T04 found the same on 33 OPRA sessions. SKIP for quick-profit holds. [V: C4 C49-C50]
4. Credit spreads and iron condors: LEDGER credence 12% (6-22), 0 surviving cells. Only frozen plans may run, after S4 is fixed. Live use needs 60 or more sessions with an earnings week, proof of executable fills, and a waiver of PRD 2.2.
5. Webull lists 12 strategies. It does not say how a net credit is signed, the net tick, how fills split, how a combo closes, or what paper does. An operator paper probe (SPRD-3) comes before any build. Spreads need Level 3 and $2,000; Webull counts net asset value minus options, R1 counts float equity of about $2,000 (SPRD-12).
6. Single-leg bid-ask cost is known and gated (R3, R6). Keep both. Size data exist (missing on 15 of 3,910,793 Webull rows, SPRD-17). Passive or mid placement cannot be tested on paper (SPRD-19).

## 2 How it works today

### 2.1 Multi-leg: what the code does

| Area | Fact | Source |
|---|---|---|
| Modes | Only long_term is `act`. The other three are `shadow`. `account_type` is `margin` in the config cache. | C1 C07; `config_cache.json` [V-W] |
| Proposers | Each builds one BUY of one contract, a marketable limit at the displayed ask. long_term: target = 15% x ask x 100. | I2 F2; `app.py:7347-7353` [V-W] |
| Adapter refusal | `len(intent.legs) > 1` raises `BrokerError` before sending. | `webull.py:2720-2740` [V: C4 C52] |
| Payload | `option_strategy` fixed to SINGLE. `position_intent` is BUY_TO_OPEN or SELL_TO_CLOSE, taken from `legs[0]`. SELL_TO_OPEN and BUY_TO_CLOSE do not exist in code. | `webull.py:2747, 2761, 2772` [V-W] |
| Fill parser | A multi-leg row books no fills. | `webull.py:3306-3313` [V-W] |
| Leg quantity | The adapter sends `leg.ratio` (1), not the contract count. The switch `webull_true_leg_quantity` is in no config file and reads False [V-W]. The code says "inferred, never proven, from 8 of 8 orders". | `webull.py:1409-1447, 2646-2658` [V-W; X2 F4] |
| Stale comment | The refusal comment says "the account is $1,000". Equity is $3,149.80. Float is $2,000.00. | `webull.py:2733-2735`; C4 C52; C6 F3 |
| `legs[0]` readers | Engine (3 places), app (3 places), `learning/shadow.py:199`. | `engine.py:2396, 5404, 8299`; `app.py:2660, 2688, 6960` [V-W] |
| R4 | R4 returns OK for any spread ("not a single leg"). A spread has no delta check. I2 F14 calls R4 a blocker. It is a hole. | `rules.py:405-441` [V-W] |
| R1, R5 | A spread needs a margin account and float equity of $2,000 or more. Width must be 15 to 30 (live 15/30). | `rules.py:107-119, 443-456` [V: C4 C55] |
| R6 | A spread has no ladder target. It must carry a stated target; `cost_gate` raises `ValueError` without one. No producer states one. | `cost_gate.py:227, 235` [V-W; C4 C48] |
| R2, R14, R15 | They read `net_debit` = limit x 100 x quantity. A credit would read as a cost. Real risk is width x 100 minus credit. | `order.py:55-64`; X2 F9 |
| R12 | Long cover is counted per (right, expiry). A calendar or diagonal reads as an uncovered short. | `order.py:84-95` [V-W] |
| Portfolio | Position is keyed by OCC symbol. A short leg is "BOOK SHORT": no exit is evaluated or sent. | `portfolio.py:424-437`; `engine.py:4477-4498` [V-W] |
| Expiry | `_mark_the_expired` writes a $0 close at the expiry moment. Its docstring assumes the lot is far out of the money. | C1 M1; `engine.py:7358-7455` |
| Already multi-leg | `order.py`, R16, the simulator (per-leg fill, signed net against the limit, per-leg fees, thinnest-leg size), `fees.py:293`, S4. | `simulator.py:45-75, 278-348` [V-W] |
| Strategy Lab | `BookSpec` has no structure field. A Lab trade has one `occ_symbol`. | `lab.py:401-517, 1632` [V-W] |
| Scope | PRD 2.1: long calls and puts, debit spreads. PRD 2.2 out of scope: naked shorts, credit spreads. | `docs/PRD.md:89, 103` [V-W] |

### 2.2 The S4 arm (`_run_vrp_shadow`)

S4 builds 8 short-premium structures from the live snapshot (nearest expiry, 0-7 DTE), marks them, and resolves them at flatten time. It builds no order [V: `vrp_shadow.py:1-62`].

| Fact | Evidence |
|---|---|
| 56 rows = 7 market dates x 8 structures. | `vrp_shadow_structure` query [V-W; C4 C51] |
| Opens: 9 Nov 07:40 UTC (02:40 ET). Then 05:00 UTC (00:00 ET) on 10-15 Nov. | query [V-W] |
| UNRESOLVABLE: 9, 11, 13 Nov (24 rows). FLATTEN: 10, 12, 14, 15 Nov (32 rows). | query [V-W; C2-21] |
| 14 Nov (Sat) and 15 Nov (Sun): opened and resolved in the same second. Sum P&L -$240 each day (mean -$30 per structure). Iron condor: credit 162, close debit 176, P&L -14. These rows measure friction on a frozen Friday book (same credits both days). | query [V-W] |
| 10 Nov and 12 Nov FLATTEN rows opened at 00:00 ET on the prior book and closed at 15:40 ET (20:40 UTC). Sum P&L +$1,014 and +$588. These are accidental overnight-plus-day holds. They are not a result. | query [V-W] |
| `app.py:2938-2985` has no session, weekend or freshness check. `_safe_to_open_structure` (`vrp_shadow.py:376`) is called only by tests. | read [V-W; C4 C51] |
| `flatten_reached` returns True on a day with no session. So on a weekend the same cycle opens and resolves. | `vrp_shadow.py:413`; `app.py:2938-2985` [V-W] |
| Freshness constant `MAX_SNAPSHOT_AGE_S` = 1,200 s. The live R9 limit is 300 s (D3 clamp). | `vrp_shadow.py:122`; C1 C12 [V] |
| Expiry choice `MIN_DTE` = 0. All 3 UNRESOLVABLE dates have `dte_at_open` 0 on all 8 structures. All 4 FLATTEN dates have DTE 1 or 2. The cause (one-sided or missing quotes at 15:40 on an expiring leg) is [NV]. | query [V-W] |
| Nothing reads the table. `load_structures` has no caller and is in the dead-symbol baseline. No endpoint. | `storage/vrp_shadow.py:158`; `scripts/dead_symbols_baseline.txt:390` [V-W] |

Rows keep arriving every day, weekends included (C4 C51). The 16 Nov row should open at 00:00 ET on a 0-DTE Monday expiry [T4]. C2-21 writes "16:40 ET" for the 20:40 UTC close; in EST it is 15:40 ET [V-W].

### 2.3 Single-leg bid-ask: what the code does

| Area | Fact | Source |
|---|---|---|
| Entry price | A marketable limit at the displayed ask. It pays the full half-spread. Rounded up to the tick. | `app.py:7347-7353`; `repricer.py:331-356` [V-W] |
| Exit price | A limit at the printed bid, rounded down. Paper: 3 ticks under the bid, one retry, then 5% lower each unfilled cycle (cap 50%). | I3 F12 |
| R3 | Spread at most 5% of mid and open interest 200 or more, on every leg. Mid $0.50 or more on the long leg only. | `rules.py:350-403` [V-W] |
| R6 | Friction x 4 must not exceed the target. For quick-profit proposers the target is the smallest of the stated target, +50% of premium, and max($12, 4% x price x 100). | `cost_gate.py:200-240` [V-W] |
| long_term gate | Its own target (15% of the ask). So its friction ceiling is 3.75% of the ask [T4 arithmetic on `cost_gate.py` and `app.py:7347`]. | [V-W] |
| Fees | $0.1165 a round trip per contract on 79 Webull trips. Fees are 0.80% of net P&L. | C6 E1 |
| Entry spread paid | opening_drive $0.0276 a share ($2.76 a contract, 62 fills). long_term $0.1833 a share ($18.33 a contract, median $17.50, 12 fills). Six-fold. | C6 C14, M4 |
| Entry fill rate | Since 28 Sep: opening_drive 36 of 47 orders filled; long_term 12 of 18. | C6 A8 |
| Sizes | Webull rows carry `bid_size` and `ask_size`. Missing on 15 of 3,910,793 rows (25 Sep to 13 Nov). Used by the simulator, not by any gate. | query [V-W]; I2 F15 |
| Multi-lot orders | 17 order events had quantity above 1 (all exits, 18-29 Sep). 15 filled. Each booked one contract. The venue reply is not stored. | C6 A7, M1 |

## 3 What the evidence says

### 3.1 What Webull says and does not say

| Says [V] | Source |
|---|---|
| `option_strategy` lists SINGLE, COVERED_STOCK, VERTICAL, STRADDLE, STRANGLE, CALENDAR, BUTTERFLY, CONDOR, IRON_BUTTERFLY, IRON_CONDOR, COLLAR_WITH_STOCK, DIAGONAL. Multi-leg uses `combo_type` NORMAL. Examples: vertical BUY limit 3.50; iron condor SELL limit 2.00. | X2 F1; C4 C53 |
| MASTER, STOP_PROFIT, STOP_LOSS are single-leg only. OTO, OCO, OTOCO are equity-only. A spread has no venue stop or target; our process must send every exit. | C4 C53 |
| The docs contradict each other: options.md lists MARKET; the trade FAQ says options do not support it. The iron-condor example text does not match its legs. | C4 C53 |
| Spreads need a margin account, Level 3 and $2,000 start-of-day margin equity (FAQ 10980). FAQ 657 defines the $2,000 as net asset value minus non-marginable positions "such as options". | C4 C53, M9 |
| Credit-spread buying power = width x 100 x contracts; an iron condor uses the wider side. | X2 F6 [not re-run by C4] |
| Expiry day: single-leg cannot be opened after 15:40 ET, multi-leg after 15:00 ET. Webull may close risky positions. Auto-exercise at $0.01 in the money (OCC). In-app exercise is single-leg only. A short leg can be assigned at any time. | C4 C53; C1 C03; X2 F6 |
| A halted stock halts its options; a position cannot be closed until trading resumes (live accounts). | C4 C28; C1 C21 |
| Sandbox rate limit: 30 requests per 60 s per endpoint (Place, Replace, Cancel, Preview). Production Place 600/60 s. | C4 C54 |
| The positions API returns `option_strategy`, `legs` and position-level `cost_price`. | X2 F5 [not re-run] |

Webull does not say [V by absence; C4 C58 UNVERIFIABLE]:

1. The sign of a net credit.
2. The tick of a net price.
3. How a fill splits across legs.
4. How a combo closes (`position_intent` is only on the MASTER order).
5. Whether Preview accepts multi-leg.
6. Combo fees.
7. The paper fill model and the paper option level.
8. Debit-spread buying power.
9. Leg quantity above 1 lot (doc examples set it equal to contracts).

Paper expiry: two Webull pages disagree. One says no exercise and liquidation at the close; the other says exercise is mimicked. C1 C04: UNVERIFIABLE.

### 3.2 Our measured cost, with corrected ranges

Method (X2 §1): TSLA, `webull_chain` rows only, 20 sessions (28 Sep to 12 Nov), half-hour marks 10:00-15:00 ET, both legs fresh (30 s or less), DTE 0 excluded. Friction = full bid-ask of each leg crossed once, x 100. 20 sessions is below the 30 floor: a cost description, not an edge test. C4 re-ran 1-3 DTE on 3 sessions only (30 Sep, 14 Oct, 29 Oct). Rows for 4-7, 8-16, 17-45 DTE, W = 10 and W = 20 are X2 only.

**Reading R6 pass rates.** Levels move by session (C4 C48), so quote the range. The direction holds. "Vertical R6" is hypothetical: no code path states a vertical's target, and `cost_gate` raises without one.

1-3 DTE, single leg and the W = 5 vertical on the same near leg (n = 67,775 pairs):

| Near-leg delta | Single friction $ | Single % of mid | Single R6 pass (X2 20 sessions / C4 3 sessions) | Vertical friction $ | Vertical % of debit | "Vertical R6" pass (X2 / C4), hypothetical | Vertical R3 pass |
|---|---|---|---|---|---|---|---|
| .08-.20 | 3 | 2.4 | 73% / 96% | 5 | 9.3 | 26% / 40% | 82% |
| .20-.30 | 4 | 2.0 | 39% / 57% | 7 | 6.9 | 8% / 10% | 96% |
| .30-.45 | 10 | 2.2 | 13% / 10% | 14 | 8.9 | 2% / 1% | 96% |
| .45-.65 | 15 | 1.9 | 4% / 2% | 25 | 8.8 | 0% / 0% | 88% |

Longer DTE (X2 only; bands .08-.20, .20-.30, .30-.45): single R6 pass 21/3/1% at 4-7 DTE, 7/0/1% at 8-16, 2/0/6% at 17-45. Vertical friction, % of debit (W = 5): 21/17/16% at 4-7 DTE; 33/28/22% at 8-16; 45/34/25% at 17-45. These pass rates use the quick-profit gate. long_term has its own gate (2.3).

| Measure | Corrected statement | Source |
|---|---|---|
| Friction per unit delta, vertical against single, W = 5, 1-3 DTE | 4.2x to 7.5x (X2 4.8-7.5x; C4 4.2, 4.4, 4.4, 6.4 by band). X2 only: 6.5-10x (4-7 DTE), 9-15x (8-16), 14-24x (17-45). At W = 20: 1.6-2.1x, 2.0-2.3x, 2.5-3.4x, 3.7-5.1x. | X2 F11; C4 C49 |
| Friction-only break-even move, 1-3 DTE | Single 4.2-5.4 bp. Vertical W = 5: 19.1-23.8 bp; W = 10: 10.8-13.4 bp (X2 only). 4-7 DTE (X2 only): single 10.4-10.8 bp; W = 5 69.8-80.5 bp. | X2 F12; C4 C50 |
| Carry (theta per unit delta, $ a day) | 1-3 DTE: single -447, W = 10 -380, W = 5 -343. A vertical cuts carry per unit delta by 15% (W = 10) to 23% (W = 5). 17-45 DTE: -95, -51, -49: a cut of 46% to 48% (my arithmetic on X2 F15). | X2 F15 [not re-run by C4] |
| Wide verticals (W = 15-30) | Median debit $473-$1,030; round-trip friction $22-$50; the matching single leg $701-$1,708. At 17-45 DTE the single leg (median $1,702) is over the $1,000 long_term cap; a W = 15-20 vertical ($608-$767) fits. | X2 F16 [not re-run] |
| Iron condor (shorts near 0.16 delta), friction as % of credit | 1-3 DTE: W = 2.5 14.9%; W = 5 8.3% (max loss $394). 4-7 DTE: 31.6% / 17.9%. 8-16 DTE W = 5: 29.0%. 17-45 DTE W = 5: 41.5%. | X2 F13 [not re-run by C4] |
| PRD 7.3 "friction falls from 66% to 4% with width" | Tier W, 8-16 DTE: 27.8% of max profit at W = 5, 12.1% at W = 10 (PRD 32%, 16%). It is friction against max profit, not against a 1-4 hour target. | X2 §4 |

Exit ladder on a spread (T4 arithmetic on X2 medians): the exit value is the net bid, below the price paid by about 7% of the debit for a W = 5 vertical against about 2% for a single leg. The $5 give-back gate is below the vertical's $7 friction and would fire on noise. The +$12 tier needs about $1.38 of underlying move at W = 5 (net delta 0.087) against about $0.48 for the single leg.

Which structure fits which holding period (medians from the tables above; T4 reading on T1 numbers):

| Holding period | Structure | Carry and cost | Max loss | Exit | Verdict |
|---|---|---|---|---|---|
| 1 to 4 hours | Single long leg (today) | Theta -50% of premium a day at 1-3 DTE; friction 1.9-2.4% of mid | Premium | Existing ladder | Keep |
| Same | Debit vertical W = 5 or 10 | Theta -33% to -37% a day; friction 7-9% of debit; break-even 19-24 bp | Debit | Net bid | SKIP |
| 14 to 90 DTE (long_term) | Single leg | $1,702 median at 17-45 DTE, .30-.65 delta, over the $1,000 cap | Premium | long_term's own exit | Keep; low delta only |
| Same | Debit vertical W = 15-20 | $608-$767 debit; carry per delta down 46-48% | Debit | New function; no venue stop | STUDY (SPRD-7) |
| 1 to 7 DTE premium selling | Iron condor, 0.16 delta | Friction 8-18% of credit ($5 wings); buying power = wider wing x 100 | $385-$394 at $5 wings | Our rules only; pin and assignment past 15:40 | STUDY, frozen plans only |
| Volatility or term-structure bet | Calendar, diagonal | Debit $455-$638 | Debit | Closing rules NV | SKIP |

Gate effect (X2 F11): the quick-profit gate passes 2-13% of contracts above 0.30 delta at 1-3 DTE, and 0-21% beyond 4 DTE. The gate, not the cost cap, decides what those proposers can buy.

### 3.3 What LEDGER already tested

| ID | Question | Result | Credence |
|---|---|---|---|
| T04 | Another long structure? (33 OPRA sessions, 240 cells) | None positive. Verticals worst: break-even 26-58 bp against 9-14 bp; 3.7x-5.0x worse per bp. Long straddle loses at 11 of 11 clocks. | 8%; verticals 3% |
| T08 | Variance premium on TSLA? | ATM implied minus realised -0.7 vol points (CI -3.8 to +1.7). Best cell: 1-3 DTE $5-wing condor at 10:00 held to expiry +$63 a trade (27 trades), adjusted p about 0.24, worst -$382. | 35% (author) |
| T09b | Defined-risk selling, flat by 15:40 | 0 cells survived. H1 -$1.24 [-4.48, +1.85] per structure-session. Gross +$6.67; friction and fees $7.91. $5 wings: max loss $424, over the $250 cap. | 12% (6-22) |
| R3 | Does the "+$63, t 2.26" condor survive a refuter? | WEAKENED: +$36.3 (t 0.78) under an equally registered convention. Held to expiry is not executable: 5 of 27 trades end with a short leg in the money, $35,750-$38,000 of stock (modelled). | 12% today; 30% (15-42) for an overnight form needing two waivers |
| P1, P3 | SPY/QQQ $1-wing condors | Frozen. Not run. The bot cannot trade a $1 wing (R1, R5). | n/a |
| N3 | Passive limits to cut friction | Passive-then-chase -$5.11 a trade, 25 of 33 sessions negative. Mid limit NOT SHOWN. Only 2 of 216 orders ever rested. | 2% (passive alone) |
| T06 | Does paper flatter the record? | About $1.70 a round trip. Loss is at the mid: -$19.18 a trip (26 trips). | 20% (that paper transfers) |

LEDGER's gate for a live condor (T09b):

1. 60 or more independent forward sessions, with an earnings window.
2. A calibrated lower bound above 0 and a mean of at least +$5.
3. Venue acceptance of a four-leg order.
4. 30 or more paper fills about $2-3 a condor better than natural.
5. The tail rule holds with earnings in the sample.
6. Any overnight form is frozen and hashed first.

### 3.4 Outside sources (abstract level only)

Muravyev and Pearson (RFS 2020): effective spreads sit below quoted spreads, so natural pricing is an upper bound [T2]. Poteshman and Serbin (J. Finance 2003): clearly irrational early exercises occur. No peer-reviewed study of retail defined-risk spreads on one stock was found (X2 §5). The ml4t straddle cost (median 11.84% of premium) is end-of-day, S&P 500 names; it does not transfer (R3 3.9; C5 C67).

### 3.5 Assignment, exercise and pin facts

1. TSLA pays no cash dividend (venue yield field 0.000000 on 5 Oct, T1; the 10-K sentence was seen only in a search summary, T3). The dividend trigger for early exercise of a short call does not apply. A short put and irrational exercise remain (X2 F18).
2. Exercise instructions run after the close. A structure flat before 16:00 carries no assignment risk (FAQ 10614 via X2 F6).
3. A vertical that expires between its strikes leaves one leg in the money. An in-the-money long leg is auto-exercised at $0.01: 100 shares a contract, about $38,990 at the 13 Nov spot of $389.90, 12.4x bot equity (modelled, C1 M1). Whether Webull closes it first is [NV for paper].
4. The bot has no exercise or assignment code in `src/tbot/broker` (C1 C05). The $0 write-off at expiry would book an in-the-money leg wrongly (2.1).
5. On stress days quotes go stale. On 5 Nov 20.4% of quotes in the long_term band (delta 0.25-0.45, DTE 7-32) were older than 30 s; on 9 Nov 16.1% (C4 M2). An exit needing two fresh legs would fail more often.

### 3.6 Numbers corrected in this chapter

| Item | Reports | Right number |
|---|---|---|
| Option-book date partitions | X2 45 | 44 (34 hold Webull rows) [V-W] |
| Snapshots 10-13 Nov | X2 39/90/87/44 | All hours as X2. Regular hours 31/82/78/34 (C4 C57); C1 M2: 30/81/71/32. All show the collapse against 198-311 on 2-9 Nov. |

## 4 Gaps and enhancement points

The table is split in two for width; read the same ID in both. No row changes a live setting. Every shadow item stays record-only; rollback is removing the new file or call.

### 4A What, status, evidence, verdict

| ID | Source IDs | What | Challenge status | Tier and n | Verdict | Effort |
|---|---|---|---|---|---|---|
| SPRD-1 | X2-1, I2-4, I4-16, I1-20, C4 C51, M10 | Repair S4. (a) Run the session, weekend and freshness check before opening. (b) Use the live 300 s limit, not 1,200 s. (c) Study the DTE-0 defect: 3 of 3 DTE-0 dates UNRESOLVABLE, 4 of 4 DTE 1-2 dates FLATTEN. (d) Label the 7 dates invalid. | (a),(d) SURVIVED (C4 C51; C3 C34). (b),(c) NEW-W. | T1: 56 rows, 7 dates, 0 valid | DO | S |
| SPRD-2 | NEW-W | S4 has no reader. Add a read-only per-structure session report. | NEW-W | T1: grep, baseline line 390 | DO | S |
| SPRD-3 | X2-2, I2-9, C6 A7, C4 C58 | Paper venue probe by the operator: (i) preview of a VERTICAL BUY and an IRON_CONDOR SELL, (ii) a 2-lot single-leg read-back, (iii) one 1-lot vertical. Record every reply. | CHANGED: "2-lot unmeasured" is wrong (17 multi-lot exits; 15 filled; 1 contract booked each). This fits, but does not prove, the adapter's reading that the venue sizes from the leg [T4, NEW-W]. | T2 docs; T1 n = 17 orders | DO (operator) | S |
| SPRD-4 | X2-3, C4 M1, C1 M2 | Recorder uptime and a per-session completeness report (Webull-only, 370+ minutes) before any structure study. | CHANGED: merged cross-chapter task. The 20-22 Oct gap: loop down 19 Oct 19:36 ET to 22 Oct 13:00 ET, battery at 1% (ledger `host_gap`; C4 M1's 16:02 start is refuted by 214 `account_snapshot` rows from 16:02 to 19:36 ET). 10-13 Nov cause [NV]. | T1: 13 sessions at 300+ min; 9 at 370+ (C4 C38) | DO (precondition) | S-M |
| SPRD-5 | X2-4 | Structure twin: single leg against the vertical on its near leg. Offline on the recorded book first. | SURVIVED (not re-run by C4) | T1 cost only; no P&L; 20 sessions < 30 | STUDY | M |
| SPRD-6 | X2-5 | Debit verticals for quick-profit holds. | SURVIVED. Levels CHANGED to ranges. | T1: 20 sessions + T04 33 sessions | SKIP | n/a |
| SPRD-7 | X2-6 | Wide verticals (W = 15-20) to hold long_term delta the single leg cannot afford. Caveat NEW-W: long_term's gate allows friction of 3.75% of the ask. A W = 15-30 vertical's friction is of order 5% of debit (X2 F16, unpaired medians), so it fails that gate unless its target is higher. | SURVIVED; caveat NEW-W [T4] | T1 F15-F16 (not re-run) + T4 | STUDY | M |
| SPRD-8 | X2-7 | Credit spreads and condors: run only the frozen plans (P1, P3, FEC-0). Open no new trial. | SURVIVED | T1 LEDGER, 33 sessions; credence 12% | STUDY | M-L |
| SPRD-9 | X2-8 | Calendar, diagonal, butterfly, iron butterfly. | SURVIVED | T1 F14; taxonomy D2 | SKIP | n/a |
| SPRD-10 | X2-11 | Write the spread rule list as a design note before any build. | SURVIVED. CHANGED: R4 is a hole, not a blocker (NEW-W). Add `_mark_the_expired` (C1 M1). | T1 code | STUDY | M |
| SPRD-11 | X2-12, C1 C03-C05 | Written expiry, assignment and pin policy. | SURVIVED. Paper expiry UNVERIFIABLE (C1 C04). | T2 FAQ 10614 | DO (text) | S |
| SPRD-12 | C4 M9, C56 | R1 and Webull use different tests for the $2,000 floor. | NEW (refuter) | T2 FAQ 657; T1 snapshot | STUDY | S |
| SPRD-13 | X2-10 | Multi-leg paper fill fidelity: 30 one-lot paper fills, compare with natural and mid. | SURVIVED | T1 T06 ($1.70 a trip, single legs) | STUDY | M |
| SPRD-14 | X1-16, X1-21, I3-16 | Spreads, puts or VIX calls as crash protection. | SURVIVED | T1 T04; C4 M2 | SKIP | n/a |
| SPRD-15 | X1-5, I4-22, X5-4, I1-11 | Stress-day and earnings-window option data for any structure test. | CHANGED: guard spend $33.00; X5-4 cost $31 or $55-81 (C2 C2-33); sweep limit is time, not cap (C2 C2-42). | T1 on disk: 28 usable stress files | STUDY (operator buy) | M |
| SPRD-16 | X2-9 | Single-leg bid-ask: keep R3 and R6; natural prices are an upper bound. Build nothing. | SURVIVED | T1 F11; T2 abstract | SKIP (new work) | n/a |
| SPRD-17 | I2-8, R1-10 | Size at touch is not a gate. Study offline: join sizes with the 17 unfilled entries; table of sizes by delta and DTE. | SURVIVED. R1-10's "null rate NV" is answered: 15 nulls in 3,910,793 rows [V-W]. | T1 n = 17 unfilled (< 30) | STUDY | S |
| SPRD-18 | X4-8, R3-9 | Record-only drift monitors on quoted spread and `touch_residual`. Calibrate on an early window, judge on later ones. | Not individually challenged | T3 | STUDY | M |
| SPRD-19 | I1-6, I1-13, X5-7, X5-8, I3-15 | Limit-placement evidence: lifecycle events; passive or mid placement; independent NBBO; real fills. | Not individually challenged | T1 N3: only 2 of 216 orders rested | STUDY (gate: real money stage) | M |
| SPRD-20 | C6 M4 | long_term entries pay a six-fold larger spread ($18.33 against $2.76 a contract). Offline, descriptive: spread of the same contract by clock on the entry day. | NEW (refuter fact; study NEW-W) | T1 n = 12 | STUDY | S |

### 4B Why, how to close, guard, rules, prior work, risk, gate

| ID | Why it matters | How to close it (no code) | Rules touched | Prior work | Risk | Gate before it may act |
|---|---|---|---|---|---|---|
| SPRD-1 | The condor lead has no clean forward data. Weekend rows are friction only. The 10 and 12 Nov rows (+$1,014, +$588) are accidental holds, not results. | `app.py:_run_vrp_shadow`, `vrp_shadow.py`. Call `_safe_to_open_structure` first; pass the 300 s limit. Add a validity label for the 7 dates; never delete. For (c) find why a 0-DTE leg is unpriceable at 15:40; changing MIN_DTE changes the hypothesis, so bump `pricing_basis` and re-register. Guards: `test_a_shadow_structure_is_never_opened_outside_a_session`; `test_the_shadow_structure_freshness_limit_equals_the_live_r9_limit`. Rollback: remove the call. | CLAUDE.md 1, 2, 5 | S4 (8 Nov) | None; record-only, import wall | None; it never acts |
| SPRD-2 | A built-and-never-called arm is not a feature. | Read-only endpoint over `load_structures` plus the validity column. Guard: `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`. | CLAUDE.md 7, Working practice | Baselined dead | Low | None |
| SPRD-3 | Three unknowns block every build: net sign, leg quantity, closing. A wrong guess books wrong sizes. | Operator, paper only, bot stopped or flat. Record raw replies, and `total_quantity` of the 2-lot order. A probe fill leaves a venue position the ledger will not book (`webull.py:3306`): close it by hand and reconcile before restart (CLAUDE.md 6). Stay inside the sandbox limit. Guard when code follows: `test_a_multi_leg_reply_that_cannot_be_read_is_never_booked_as_a_trade`. | "A parse failure is never a trade"; unknown is None | Adapter comment; T09b "acceptance NOT VERIFIED" | A stray paper position | Operator's written go; no strategy attached |
| SPRD-4 | Every structure test needs both legs at cycle cadence. | One uptime and completeness report per session. Cause first. Owner: the data and uptime chapter. | CLAUDE.md 5 | cadence-audit; CADENCE-GUARD (held) | None | None |
| SPRD-5 | Cost tables are not P&L. | Freeze text and hash before opening data. Pair: a live single-leg pick and the vertical on its near leg (W = 10 and 20 for long_term lots; W = 5 and 10 only as a refutation check). Next-row natural fill, same ladder on the net bid, fees per leg, flat by 15:40. Extend `research/option_book_replay.py` (single contract today). Unit = session. Guard: `test_a_structure_twin_is_graded_on_independent_sessions_not_snapshots`. | 30 floor; point-in-time; next-bar fill | FEC-0/FEC-1 (P2) | Over-fit; trial count | 30 independent sessions |
| SPRD-6 | Refuted on two data tiers. | Do nothing. | R5, R6 | T04 | Trial inflation | n/a |
| SPRD-7 | Single leg $1,702 at 17-45 DTE is over the $1,000 cap. A vertical changes cost, not edge. No direction edge is proven for long_term (5-day momentum null, n = 100-167). | One arm of SPRD-5, long_term lots only. State the target before data. | R2, R5, R6, R21 | long-term notes | Months to reach 30 | 30 independent entries |
| SPRD-8 | Only class with a published premium story (index level). TSLA: none (T08). | Run P1, P3, FEC-0 as frozen, after SPRD-1 and SPRD-4. Include an earnings week (January date unconfirmed, C1 C43). | PRD 2.2; R1, R12; 30 floor | T09, T09b, R3, S4 | Tails; assignment; account level | The T09b list (3.3) plus operator waiver of PRD 2.2; prod pinned |
| SPRD-9 | R12 refuses them; debit is over the prod cap. | None. | R12, R2 | taxonomy D2, F1, F2 | Trial inflation | n/a |
| SPRD-10 | The rules were written for one long leg. | Design note, per rule: R1 NAV test; R2, R14, R15, R16 on capital at risk; R3 per leg; R4 per-leg delta; R5 widths ($2.50-$10 banned today); R6 target per structure; R9 per-leg age; R12 calendars; ladder scaling. Prod pins stay. Mutant test per change. | R1-R6, R9, R12, R14-R16 | PRD 7.3 | None (text) | Design review; independent verifier |
| SPRD-11 | A defined-risk spread can become a $38,000 stock position. | Text: flat by 15:30 on expiry day; no short leg in the money overnight; no multi-leg open after 15:00 on expiry day. Operator checks paper expiry behaviour. | R11; flat by 15:40 | R3; P3 OD8-OD13 | Assignment | Before any overnight arm |
| SPRD-12 | A real account may pass R1 and fail the venue test. If float is exactly $2,000 flat [NV], R1 passes with zero margin; any open loss fails it. | Operator reads paper account type and level. The note states which test governs. | R1 | FAQ 10980, 657 | None | Operator confirmation |
| SPRD-13 | Paper may flatter spreads by more than $1.70 a trip. | After SPRD-3: 30 one-lot paper fills with touch columns. Read no paper spread P&L before. | Fills pessimistic; tiers apart | T06; N3 | Paper only | 30 fills |
| SPRD-14 | The book is long premium already; a hedge costs theta. | Do nothing. Reopen only on a pre-registered test with stress days. | CLAUDE.md 4 | T04, T07, T09 | Theta | Pre-registration |
| SPRD-15 | The 33 OPRA sessions hold no stress day. 28 usable stress files are on disk (X1-5). | Operator decides any buy under the $100 guard ($33.00 counted). | Spend guard; tiers apart | LEDGER N1 | Small money | Operator |
| SPRD-16 | Cost is known and gated. | None. Never loosen R6. | CLAUDE.md 4 | T04, N3, T06 | None | n/a |
| SPRD-17 | A 1-lot order may meet a thin touch. The cause of the 23-33% misses is unknown. | Offline join of each cancelled entry with sizes and the next-cycle price; size table by delta and DTE. A multi-leg order is limited by its thinnest leg. | Unknown is None | `entry-fill-rate-2026-10-13.md` | None | 30 misses |
| SPRD-18 | Cost, fill and volatility are the only levers with enough n. | Calibrate on the first 20 sessions; judge later. Guard: `test_a_detector_is_never_judged_on_its_calibration_window`. | CLAUDE.md 4 | W3 T-A/T-B | Low | Record-only |
| SPRD-19 | Paper cannot answer passive or mid placement. | Store submit, ack and fill times in the poll loop. Real fills only at the real-money roadmap stage 2. Do not buy TCBBO ($200.29) for a 2% question. | CLAUDE.md 4 | N3; I3-15 | Real money | Real-money stage |
| SPRD-20 | long_term pays six times the spread. | Read-only script on `option_book`. | None | T04 (quick-profit holds only) | None | None |

## 5 Do not do

| Idea | Why | Evidence |
|---|---|---|
| Debit verticals for quick-profit holds; long straddle or strangle | 4.2x-7.5x cost per delta; break-even 19-24 bp against 4-5 bp; straddle loses at 11 of 11 clocks | C4 C49-C50; T04 |
| Calendar, diagonal, butterfly, iron butterfly | R12 refuses calendars; no thesis | X2 F14 |
| New condor trials, a live condor, a condor held to expiry | 0 survivors; credence 12%; PRD 2.2; held to expiry is not executable | T09b; R3 |
| Spreads or hedges as crash protection | A long lot's loss is already capped at its premium | T04; I3-16 |
| Passive or mid-limit entry to save spread | -$5.11 a trade; mid limit not shown; paper cannot test it | N3 |
| Reading S4's 10 and 12 Nov P&L or weekend rows as a result | Accidental holds, frozen books | 2.2 |
| Importing the ml4t 11.84% level; quoting "vertical R6" as a finding; calling 20 sessions a 30-session test; mixing tier O and tier W | See 3.2, 3.4 | C5 C67; C4 C48; CLAUDE.md 2, 5 |

## 6 Data to store or add for this area

| Field | Source | Cost | Terms | Storage a day |
|---|---|---|---|---|
| Both legs' bid, ask, sizes, age each cycle | `option_book` (already stored) | 0 | own data | about 4 MB (3.9 MB on 6 Nov; 201 MB over 44 partitions) |
| Raw replies of the venue probe | Webull sandbox | 0 | own account | under 50 KB |
| Order lifecycle events; S4 validity label; twin result rows | poll loop, ledger, Lab (record-only) | 0 | none | under 50 KB |
| Far-wing quotes (|delta| 0.02-0.06 are quoted about every 5 min; the book skips below 0.02) | Webull sweep | 249 calls a sweep; time-limited (C2-42) | 60 per 60 s ceiling; 900 s breaker on 429 | about 4 MB (T4) |
| Stress-day OPRA slices | Databento, operator buy | $67.00 headroom | tier O apart | n/a |

## 7 Order of work and dependencies

1. SPRD-1, SPRD-2, SPRD-4. No dependency. S4 then carries valid in-session rows.
2. SPRD-3 and SPRD-12 (operator; bot stopped or flat). The answers set every later step.
3. Offline twin (SPRD-5, SPRD-7) on the recorded book: 13 full sessions, 20 usable sessions (X2). Freeze text and hash first. Data needed: both legs' bid, ask and size per cycle (`option_book`), the fee table, the exchange calendar, the long_term picks. All exist.
4. Forward record-only twin in the Lab, 30 independent sessions. If it starts Tue 17 Nov and every session is valid, session 30 is Wed 30 Dec 2026 [T4: 26 Nov, 25 Dec, 1 Jan closed]. An earnings week needs the January report (date unconfirmed).
5. SPRD-13 (30 one-lot paper fills) after SPRD-3.
6. SPRD-10 and SPRD-11 as text. Then, and only then, the build below.

Change list for multi-leg support, ordered by effort:

| Effort | Item | Where |
|---|---|---|
| S | Gate and label S4; add the S4 reader; fix the stale "$1,000" comment; decide the `webull_true_leg_quantity` wiring after the 2-lot read-back | `app.py:2938`; `vrp_shadow.py`; `api.py`; `webull.py:1409-1447, 2733-2735` |
| M | `structure` field and pair records in Strategy Lab | `lab.py:401-517, 1632` |
| M | Structure exit function on the net bid with scaled give-back and stop. A new function, not an edit of `should_exit` (long_term did the same) | `exits.py` (3,180 lines); `exit_arms.py` |
| M | Rule changes per SPRD-10 (including R4 and the in-the-money `_mark_the_expired` case), each with a mutant test; shadow arms behind the import-wall test | `rules.py`; `order.py:55-64`; `engine.py:7358-7455` |
| L | Structure-level position and portfolio; stop treating a short leg as BOOK SHORT | `portfolio.py:424+`; `engine.py:4477-4498` |
| L | Ledger: combo id on order, fill and position; structure P&L; reconcile with the positions API | `schema.sql`; `webull.py` reconcile |
| L | Broker: multi-leg place, replace, cancel, partial fills, SELL_TO_OPEN and BUY_TO_CLOSE, legging policy | `webull.py:2602-2775, 3306, 5720` |
| L | Dashboard: read-only structure view | `web/api.py`, `index.html` |

Every L item touches the money path and needs the full gate: tests first, adversarial review, independent verifier, mutation test, ledger replay, flat restart.

## 8 Questions only the operator can answer

1. May the paper probe run (SPRD-3), with the bot stopped? Who closes the probe position?
2. What are the paper account's type (Cash or Margin) and option level? What does paper do at expiry (C1 C04)?
3. Does PRD 2.2 (credit spreads out of scope) stand? Any condor beyond shadow needs a written waiver.
4. Do you accept labelling the 7 S4 dates invalid, with no deletes?
5. Which comes first: a cheaper way to hold long_term delta (SPRD-7), or premium selling (SPRD-8)?
6. Do you want stress-day OPRA slices (SPRD-15)? The guard counts $33.00 of $100.
7. Is a real-money account planned? Real commission ($0.65 a contract default in `fees.py`) would add about $2.60 to a vertical round trip [T4: 2 legs x 2 sides].

## 9 Source ID map

| Source ID | Fate |
|---|---|
| X2-1, X2-2, X2-3, X2-4, X2-5, X2-6, X2-7, X2-8, X2-9, X2-10, X2-11, X2-12 | KEPT as SPRD-1, 3, 4, 5, 6, 7, 8, 9, 16, 13, 10, 11 (in that order) |
| I2-4, I1-20, I4-16 | MERGED into SPRD-1 |
| I2-8 | KEPT as SPRD-17 |
| I2-9 | MERGED into SPRD-3 (probe). The build is SPRD-10 and the change list. |
| I1-6 | KEPT as SPRD-19 |
| I1-13, X5-7, X5-8 | MERGED into SPRD-19 |
| I1-11, I4-22, X1-5, X5-4 | MERGED into SPRD-15. The far-wing sweep BELONGS TO the data-capture chapter; the straddle study to the crash chapter; the long_term backtest data to the data chapter. |
| I3-15 | MERGED into SPRD-19. Fast-market fills BELONG TO the sell-and-crash chapter. |
| I3-16, X1-16, X1-21 | MERGED into SPRD-14 |
| X4-8, R3-9 | MERGED into SPRD-18 |
| R1-10 | MERGED into SPRD-17 (SKIP as an engine feature) |
| I3-3, I3-5 | BELONG TO the sell-and-risk chapter (venue stops cannot cover a spread, F2) |
| I4-1, I4-2, I4-21 | BELONG TO the learning and backtest chapter. S4 prices at `bid_ask_cross_v1` (natural), so it is not affected. |
| I2-7, R4-5 | BELONG TO the buying chapter (same-direction lots are not a spread) and the backtest chapter (status and reason codes; reuse for multi-leg partial fills) |
| Refuter findings | C4 M9 = SPRD-12; C4 M10 = SPRD-1; C6 A7 = SPRD-3; C6 M4 = SPRD-20 |

No source gap was dropped.

## 10 NOT VERIFIED

- Paper venue: multi-leg fill model, closing rules, option level, expiry behaviour, net-credit sign, net tick, combo fees, leg quantity above 1 lot, debit-spread buying power.
- X2 F13-F16, the 4-45 DTE rows, W = 10 and W = 20. C4 re-ran only 1-3 DTE on 3 sessions.
- The 20-session sample is one calm regime, no earnings window. The 30 s age filter probably understates far-leg friction.
- Whether natural prices are an upper bound for real complex-order books (abstract only). Whether R1's float is exactly $2,000 flat (C4 C56).
- Why a 0-DTE leg cannot be priced at 15:40 (SPRD-1c). Whether a weekday S4 open uses the prior close book (inferred: the 14 Nov spot equals the 13 Nov level, about $389.90).
- The cause of the 10-13 Nov recorder collapse. Whether the venue split the 15 multi-lot exits (C6 N1).
- "Friction of order 5% of debit" for W = 15-30 (SPRD-7): X2 gives unpaired medians. R6 pass rates under the long_term gate: not computed.
- The Tesla 10-K dividend sentence; papers beyond abstracts; OCC and SEC pages (blocked).
