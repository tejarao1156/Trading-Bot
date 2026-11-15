# X2 report: option spreads, and the bid-ask cost of single legs

Agent prefix: X2. Written Sunday 15 Nov 2026 (markets closed). Read-only research. No profit is promised.
Tags: [V] verified (file:line, URL with fetch date, or query with result). [NV] not verified.
Evidence tiers: T1 measured in our own data. T2 primary source or paper. T3 secondary source. T4 reasoning only.

## 1 Scope and method

**Question.** The operator wrote "option spread to buy". I cover two meanings. (1) Multi-leg structures: vertical debit and credit spreads, iron condor, butterfly, calendar, diagonal. (2) The bid-ask cost of buying single legs.

**What I read.**
- Repo rules: CLAUDE.md sections 1-5 (parts), 6-8 and Working practice. LEDGER (all 231 lines). PRD sections 2.1, 2.2, 7.3. docs/long-term.md. Notes structures, taxonomy, literature, prereg-index-condor (grep and parts).
- Code: src/tbot/risk/order.py (all), rules.py (R1-R7, R12, R14, R15), cost_gate.py (1-290), broker/webull.py (_order_payload, submit, header), broker/simulator.py (parts), engine.py exit loop, app.py _run_vrp_shadow, shadow_learning/research/vrp_shadow.py (all), compute/repricer.py tick rule, lab.py BookSpec.
- Webull primary pages fetched 2026-11-15 by curl (robots: developer.webull.com/robots.txt returns 404, so no rule; www.webull.com/robots.txt allows /help): options.md, common-order-place.md, common-order-replace.md, account-position.md, account-balance.md, trade-api faq.md, overview.md, rate-limits.md, IndividualApplicationAPI.md, llms.txt; help FAQ 10980, 10614, 657, 10981. All developer pages show last-modified 14 Nov 2026.
- Not usable: OCC site (HTTP 403 challenge, not bypassed). SEC EDGAR (HTTP 403 rate page). Tesla 10-K PDF (downloaded, text not extractable). Academic abstracts came only through web-search summaries.
- Our data: ~/.trading-bot/parquet/option_book. 45 date partitions, 2026-09-16 to 2026-11-13, 6,368,571 rows (python3 -I with pyarrow 15.0.0, read only). ~/.trading-bot/tbot.sqlite3 read with sqlite3 -readonly. Note: ~/.trading-bot/ledger.sqlite3 is 0 bytes (dated Nov 8). The live ledger is tbot.sqlite3 (262,209,536 bytes) [V ls].

**Measurement design (T1, tier W).** TSLA rows with source = webull_chain only. 20 sessions, 2026-09-28 to 2026-11-12 (sessions with at least 8 half-hour marks). One snapshot at each half-hour mark from 10:00 to 15:00 ET (209 snapshots). Both legs need bid > 0, ask > bid and quote_age_s at most 30 s. DTE 0 is excluded (R18). Single leg = a call or put with |delta| in a band. Vertical = that leg plus the leg W dollars further out of the money, same expiry and right. Friction = full bid-ask of each leg crossed once, times 100 (the same definition as OptionQuote.round_trip_friction, chain.py:429). Fees are shown separately. Observations overlap inside a snapshot. The independent unit is the session. 20 sessions is below the 30 floor, so this is a cost description, not an edge test. The last four sessions (Nov 10-13) are thin: 39, 90, 87 and 44 snapshots against ~390 on a good day [V parquet count]. I used Nov 11 and Nov 12 only for the marks they have.

## 2 Findings

**F1 [V] Webull's API lists multi-leg option orders.** option_strategy values: SINGLE, COVERED_STOCK, VERTICAL, STRADDLE, STRANGLE, CALENDAR, BUTTERFLY, CONDOR, IRON_BUTTERFLY, IRON_CONDOR, COLLAR_WITH_STOCK, DIAGONAL (developer.webull.com/apis/docs/trade-api/options.md, 2026-11-15). A multi-leg order uses combo_type NORMAL only. Examples exist for vertical (BUY, limit 3.50) and iron condor (SELL, limit 2.00). No page says how a net credit is signed, what the tick is for a net price, or how fills split across legs.

**F2 [V] No venue stop or take-profit for spreads.** MASTER, STOP_PROFIT and STOP_LOSS work only with option_strategy SINGLE. OTO, OCO and OTOCO are equity-only (options.md; common-order-place.md). So any spread exit must be sent by our process, as a new multi-leg order, every cycle.

**F3 [V] Docs contradict each other on options.** Options page: MARKET is a supported order type, TIF is DAY or GTC. Trade FAQ item 4: options do not support MARKET, and sell-side options support DAY only. The bot sends LIMIT and DAY only (webull.py:2754-2766), so it is not hit. Also the iron condor example text says "$175/$185 call spread" but its legs are 185 and 195.

**F4 [V] Leg quantity is unsettled and spreads would hit it at once.** Doc examples set leg quantity equal to contracts (order quantity 2, leg quantity 2; order 10, legs 1000 shares and 10 contracts). The adapter sends leg.ratio (1) as leg quantity unless webull_true_leg_quantity is on, and that switch has no wiring (webull.py:2646-2658, 1409-1447). The code comment says the ratio reading was "inferred, never proven, from 8 of 8 orders". A 2-lot test would settle it.

**F5 [V] The adapter refuses any multi-leg order.** webull.py:2720-2740 raises before sending. Reason given: the venue reports one average price per order, and splitting a net price across legs would invent a cost basis. The positions API returns option_strategy plus legs, with cost_price at position level (account-position.md), so a structure-level book is possible. No multi-leg order was ever sent from this repo (prereg-index-condor note, line 34).

**F6 [V] Account rules (Webull help, 2026-11-15).** Spreads need a margin account, Level 3, and $2,000 start-of-day margin equity (FAQ 10980). Cash accounts stop at Level 2. Credit spread buying power = width x 100 x contracts (the formula has no credit term); an iron condor uses the wider side (FAQ 657). Debit spread buying power is [NV]: only a web-search summary says "premium paid". On expiry day single-leg options cannot be opened after 15:40 ET and multi-leg after 15:00 ET. Webull may liquidate near-the-money or in-the-money positions near expiry. In-app exercise works for single legs only; legs inside spreads need a phone call or help-center request (FAQ 10614).

**F7 [V] Order rate limits.** Sandbox (paper) limits are 30 requests per 60 s per endpoint for Place, Replace, Cancel and Preview. Production: Place 600/60 s, Preview 150/10 s (rate-limits.md). A spread is one Place request. Legging in would double the requests. The sandbox lists accounts "Individual Cash", "Individual Margin" and "Events", and says market data there "may be delayed or synthetic" (IndividualApplicationAPI.md). The bot's default endpoint is api.sandbox.webull.com (webull.py:297).

**F8 [V] Not documented: the paper venue's multi-leg fill model, closing rules, option level of the paper account.** position_intent "can only be set on the MASTER order" for combos. leg_in_or_out (LEG_IN, LEG_OUT) and position_id exist. The preview endpoint says it supports "simple orders" (ambiguous). [NV] how a multi-leg order is closed.

**F9 [V] Our code is built single-leg at the money path.**
- Position is keyed per OCC symbol (portfolio.py:424-437). A short leg in the book is treated as an error: "BOOK SHORT ... no exit is evaluated or sent" (engine.py:4477-4498). A short leg of a spread would sit unmanaged.
- R2, R14, R15 read intent.net_debit = limit_price x 100 x quantity (order.py:55-64). For a credit spread this reads the credit as a cost and misses the real risk (width x 100 minus credit).
- R1 refuses a spread under $2,000 equity or on a cash account (rules.py:107-119). R5 allows widths of 15 to 30 only (rules.py:443-456; config spread_width_min 15, max 30). R12 groups long cover by (right, expiry), so a calendar or diagonal reads as an uncovered short (order.py:84-95). R6 gives a spread "its stated target" and no producer states one (cost_gate.py:212-213, 234-237). R3 tests every leg, including the short leg, at 5% spread and 200 open interest (rules.py:376-401).
- The simulator already prices multi-leg intents: per-leg fill, signed net against the limit, per-leg fees, partial fills limited by the least-filled leg (simulator.py:45-75, 278-348). The Strategy Lab BookSpec has no structure field (lab.py:401-460).

**F10 [V] A standing multi-leg shadow arm exists (S4, vrp_shadow.py) and it is broken.** It builds 8 short-premium structures from the live snapshot each cycle, including bear_call_credit_spread, bull_put_credit_spread, iron_condor and iron_butterfly (vrp_shadow.py:133-142). `_safe_to_open_structure` exists but nothing calls it (vrp_shadow.py docstring; app.py:2938-2982 has no session check). Result in tbot.sqlite3 vrp_shadow_structure: 56 rows, 7 market dates, 8 structures each.
- 3 dates UNRESOLVABLE (Nov 9, 11, 13; opened 02:40 ET and 00:00 ET).
- 2 dates are Saturday Nov 14 and Sunday Nov 15: opened and "FLATTEN"-resolved in the same cycle at 05:00 UTC on a frozen Friday book. The two rows are identical (iron condor credit 162, close debit 176, pnl -14). They measure friction only.
- 2 dates (Nov 10, Nov 12) opened at 00:00 ET on the prior close book and resolved at 15:40 ET. They are accidental overnight-plus-day holds, n = 2.
- Valid in-session rows by design: 0 of 7.
The module docstring says the original VRP study is "not reconstructable from this repository". The notes exist on disk as docs/audit/research/vrp-prereg, vrp-stage1 and vrp-stage2 (T09, T09b in LEDGER). That folder is git-ignored (.gitignore:71), which explains why a git search found nothing.

**F11 [V, T1] Single leg versus vertical, same near leg, same snapshot (W = $5; pooled median; vertical % is the median of per-session medians).** n = 67,775 pairs, 20 sessions. R6 pass uses the code defaults (multiple 4, $12 tier, 4% fraction, ladder 50%; config.py:490-505). "Vertical R6" treats the vertical as one instrument priced at its natural debit. R3 = every leg inside the 5% / 200 OI test.

| DTE | near-leg delta | single friction $ | single % of mid | single R6 pass | vertical friction $ | vertical friction % of mid debit | vertical R6 pass | vertical R3 pass |
|---|---|---|---|---|---|---|---|---|
| 1-3 | .08-.20 | 3 | 2.4 | 73% | 5 | 9.3 | 26% | 82% |
| 1-3 | .20-.30 | 4 | 2.0 | 39% | 7 | 6.9 | 8% | 96% |
| 1-3 | .30-.45 | 10 | 2.2 | 13% | 14 | 8.9 | 2% | 96% |
| 1-3 | .45-.65 | 15 | 1.9 | 4% | 25 | 8.8 | 0% | 88% |
| 4-7 | .08-.20 | 5 | 3.5 | 21% | 9 | 20.8 | 1% | 37% |
| 4-7 | .20-.30 | 10 | 3.0 | 3% | 17 | 17.2 | 0% | 56% |
| 4-7 | .30-.45 | 15 | 2.6 | 1% | 25 | 15.8 | 0% | 58% |
| 8-16 | .08-.20 | 9 | 4.3 | 7% | 16 | 32.8 | 0% | 33% |
| 8-16 | .20-.30 | 15 | 3.6 | 0% | 30 | 28.0 | 0% | 37% |
| 8-16 | .30-.45 | 20 | 2.5 | 1% | 40 | 21.6 | 0% | 38% |
| 17-45 | .08-.20 | 10 | 3.5 | 2% | 21 | 44.6 | 0% | 60% |
| 17-45 | .20-.30 | 15 | 2.6 | 0% | 30 | 33.5 | 0% | 67% |
| 17-45 | .30-.45 | 20 | 1.7 | 6% | 40 | 25.2 | 0% | 66% |

The vertical's friction is about the sum of two spreads. Per unit of net delta it costs more: 4.8x to 7.5x the single leg at 1-3 DTE, 6.5x to 10x at 4-7 DTE, 9x to 15x at 8-16 DTE, 14x to 24x at 17-45 DTE (W = 5). With W = 20 the ratio falls to 1.6x-2.1x (1-3 DTE), 2.0x-2.3x (4-7), 2.5x-3.4x (8-16), 3.7x-5.1x (17-45). A sensitivity run with quote age at most 120 s gave the same rows within two points. Per-session ranges are wide: for example the 17-45 DTE .08-.20 vertical ranges 29.5% to 250.9% of debit across sessions.

**F12 [V, T1] Friction-only break-even move (spread crossed + $0.12 per leg fee, divided by net delta x 100 x spot), near-leg |delta| .15-.40, median of per-session medians.**

| DTE | single | vertical W=5 | vertical W=10 |
|---|---|---|---|
| 1-3 (.15-.27) | 4.4 bp | 19.6 bp | 10.8 bp |
| 1-3 (.27-.40) | 5.4 bp | 23.8 bp | 13.4 bp |
| 4-7 (.15-.27) | 10.4 bp | 69.8 bp | 36.9 bp |
| 4-7 (.27-.40) | 10.8 bp | 80.5 bp | 37.8 bp |

This matches T04 on the OPRA tier (verticals 17-48 bp against 9-14 bp, structures-2026-10-16.md) and so replicates it on a second data tier.

**F13 [V, T1] Credit structures. Iron condor, shorts nearest 0.16 delta (band .10-.22), both sides fresh, friction = four leg spreads crossed once.**

| DTE | wing W | n (sessions) | friction $ | mid credit $ | friction % of credit (session median [min-max]) | max loss $ |
|---|---|---|---|---|---|---|
| 1-3 | 2.5 | 229 (19) | 10 | 61 | 14.9% [10.5-29.3] | 189 |
| 1-3 | 5 | 214 (19) | 9 | 106 | 8.3% [6.5-15.9] | 394 |
| 4-7 | 2.5 | 354 (19) | 20 | 64 | 31.6% [22.5-98.9] | 186 |
| 4-7 | 5 | 374 (20) | 20 | 116 | 17.9% [12.0-52.8] | 385 |
| 8-16 | 5 | 653 (20) | 37 | 123 | 29.0% [20.9-70.2] | 377 |
| 17-45 | 5 | 593 (19) | 50 | 132 | 41.5% [29.9-69.0] | 369 |

A credit vertical is the same two strikes as the debit vertical, so its friction is the same dollars and the same % of mid value. For a seller the % of credit is the cost that matters. A held-to-expiry seller pays only the entry half; a seller who flattens at 15:40 pays both halves. This is the same order of size as T09b ($7.91 per session of entry-plus-exit friction on OPRA).

**F14 [V, T1] Calendar (sell near 1-7 DTE, buy 7-14 days later, same strike, |delta| .40-.60).** Friction is 6.9% of net debit (near leg 1-3 DTE, 19 sessions) and 10.8% (near leg 4-7 DTE, 20 sessions). Median net debit is $638 and $455, above the $250 prod cap.

**F15 [V, T1] Greeks of the near leg (|delta| .20-.35) and the vertical built on it, vendor values as recorded, per contract; observations: single 616 to 3,818 per bucket, vertical 298 to 1,930).**

| DTE | structure | theta $/day | theta % of mid | vega $ per vol pt | net delta | mid $ |
|---|---|---|---|---|---|---|
| 1-3 | single | -120.7 | -49.6% | 9.6 | 0.270 | 249 |
| 1-3 | vertical W=10 | -59.2 | -37.4% | 3.9 | 0.156 | 163 |
| 1-3 | vertical W=5 | -31.9 | -32.9% | 2.0 | 0.093 | 101 |
| 4-7 | single | -60.4 | -17.5% | 15.5 | 0.269 | 350 |
| 4-7 | vertical W=5 | -9.1 | -8.8% | 2.3 | 0.068 | 109 |
| 8-16 | single | -42.9 | -8.5% | 22.1 | 0.271 | 508 |
| 8-16 | vertical W=5 | -4.2 | -3.7% | 2.2 | 0.048 | 115 |
| 17-45 | single | -25.4 | -3.3% | 35.4 | 0.269 | 765 |
| 17-45 | vertical W=5 | -1.6 | -1.4% | 2.2 | 0.032 | 118 |

Theta per unit of delta (a carry cost): single -447, vertical W=10 -380, W=5 -343 dollars per delta per day at 1-3 DTE. At 17-45 DTE: single -95, W=10 -51, W=5 -49. So a vertical cuts carry per unit delta by 15% (1-3 DTE) to about 48% (17-45 DTE).

**F16 [V, T1+T4] R5-compliant widths are expensive.** For near leg |delta| .30-.65 and width $15-30, median mid debit is $473-$1,030 (DTE 1-7: $473 at W=15, $782 at W=30; 17-45 DTE: $608 at W=15, $1,030 at W=30). Share under the $250 prod cap: 0% to 3%. Round-trip friction $22-$50. The matching single leg costs $701-$1,708. At 17-45 DTE the single leg (median $1,702) exceeds long_term's $1,000 per-contract limit (docs/long-term.md), while a W=15-20 vertical ($608-$767) fits.

**F17 [V] The paper book is no longer $1,000.** capital_event row 2: "operator: bring the book to $2,000 total (2026-11-03)". account_snapshot 2026-11-15T06:15Z: equity 3,149.80, buying_power 2,000.00 (tbot.sqlite3). R1 reads float equity (order.py:123-139), which these rows do not show [NV]. LEDGER's premise that R1 and Level 3 close the spread route at $1,000 may be out of date on paper. The $967.25 rise between the 12 Nov and 13 Nov 20:00 UTC snapshots is not explained here (outside my topic).

**F18 [V] TSLA pays no cash dividend.** Webull stock snapshot field "yield" read 0.000000 for TSLA in the 5 Oct 2026 probe (design-universe-spy-qqq note, line 20). A web-search summary of the FY2025 Form 10-K Item 5 quotes "We have never declared or paid cash dividends on our common stock" [T3: I could not open the filing]. So no ex-dividend early exercise of short TSLA calls. Short puts and irrational retail exercise remain (Poteshman and Serbin, J. Finance 2003: many clearly irrational early exercises by discount and full-service broker customers [abstract via search, 2026-11-15]).

## 3 Enhancement points and gaps

### 3.1 Direct answers to the six questions

**(b) Does a spread make the cost gate (R6) easier or harder?** Harder, at every cell I measured (F11). Under the shipped rule (multiple 4, $12 tier, so friction must stay at or under about $3 a contract), a vertical has about twice the friction of its near leg. The vertical passes R6 in 26% of 1-3 DTE .08-.20 pairs against 73% for the single leg, and in 0% to 8% of nearly every other cell [V, T1, 20 sessions]. As coded, a spread "keeps its stated target" (cost_gate.py:212-213), so the answer also depends on a target that no producer states. If a producer stated 50% of the credit for an iron condor, R6 would pass only for the 1-3 DTE $5-wing condor (target $53 against a required $36) and fail for the $2.5 wing (target $30.5 against $40), the 4-7 DTE $5 wing ($58 against $80) and the 8-16 DTE $5 wing ($61.5 against $148) [T1 medians + T4 rule arithmetic]. If a producer stated 50% of max profit for a $5 debit vertical (about $205), R6 would pass, but the TSLA move needed is about $24 (about 6% of spot) [T4: $205 / (0.087 x 100)], which a 1-4 hour hold does not give. A width target is not a quick-profit target.

**(c) Which structure fits which holding period?** All figures are medians from F11-F16.

| Holding period | Structure | Carry and exposure (per contract) | Max loss | Exit ladder on a spread | Assignment / pin | Verdict |
|---|---|---|---|---|---|---|
| Quick profit, under 1 h to 4 h | Single long leg (today) | theta -50% of premium a day at 1-3 DTE; vega $9.6; delta 0.27 | premium | existing ladder | none if closed by 15:40 | keep |
| Same | Debit vertical W=5 or 10 | theta -33% to -37% a day; vega $2-4; delta 0.09-0.16 | debit | see below | none if flat by 15:40 | SKIP |
| 14-90 DTE (long_term) | Single leg, delta .30-.65 | median $1,702 at 17-45 DTE: over the $1,000 limit | premium | long_term's own exit | none | keep (low delta only) |
| Same | Debit vertical W=15-20 | $608-$767 debit; theta per delta cut by about half | debit | our process sends a combo order; no venue stop | short leg is long-dated; low | STUDY |
| 1-7 DTE premium selling | Iron condor, 0.16 delta | friction 8%-18% of credit ($5 wing); BP = wing x 100 | $385-$394 at $5 wings | no venue stop; 50%-take and 2x-stop are our rules | pin and early assignment if held past 15:40 | STUDY (frozen plans only) |
| Vol or term-structure bet | Calendar, diagonal | long vega, near-zero delta; debit $455-$638 | debit | needs closing rules (NV) | short leg expires before long | SKIP |

*How an exit ladder would work on a spread.* The exit value is the net bid: sell the long leg at its bid, buy the short leg at its ask. At entry that value is already below the price paid by the vertical's friction: about 7% of the debit for a $5 vertical (F11) against about 2% for the single leg. So the -25% stop has about 18 points of headroom against 23. The $5 give-back gate is below a $7 friction and would fire on noise unless it scales. The +$12 tier needs the underlying to move about $1.38 for a W=5 vertical (net delta 0.087) against about $0.48 for the single leg (delta 0.25) [T4 arithmetic on medians]. The +50% rung needs a similar dollar move for both, since delta and premium both shrink. There is no venue stop for spreads (F2), so every rung depends on our process and on a closing order whose rules Webull does not document (F8).

*Early exercise and pin risk.* TSLA pays no cash dividend (F18), so the classic dividend trigger for a short call does not apply. A short leg can still be assigned at any time, even out of the money (Webull FAQ 10614 [V]). Exercise instructions run after the close, so a structure flat before 16:00 carries no assignment risk (FAQ 10614: "the only way to ensure you are not assigned is by closing the short position prior market close"). A condor held past 15:40 meets the pin risk the refuter priced: 5 of 27 modelled trades ended with one short leg in the money and a $35,750-$38,000 stock assignment on a $1,000 float (LEDGER R3 [V, modelled]). Webull blocks new multi-leg orders after 15:00 on expiry day.

### 3.2 Points and gaps

| ID | What is missing or could improve | Evidence tier and source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| X2-1 | The only multi-leg shadow (S4) opens at 00:00 ET, on weekends and before the open, and has 0 valid in-session rows in 7 dates | T1: tbot.sqlite3 vrp_shadow_structure, app.py:2938-2982, vrp_shadow.py `_safe_to_open_structure` unwired | The iron-condor lead (LEDGER) has no clean forward data. Two rows are weekend friction measurements, two are accidental overnight holds. | Call the existing session and freshness check before opening. Label the 7 existing dates invalid in any report. Do not delete rows. | none new | CLAUDE.md sections 2 and 5: degraded periods excluded; recorded and modelled never blended | S4 (8 Nov), T09b | S | none (record-only, import wall by test) | DO |
| X2-2 | Webull multi-leg behaviour is undocumented or contradictory: leg quantity, credit sign, net tick, closing, preview support, paper fills, paper option level | T2: F1-F8; T1: all 158 webull fills in the ledger are 1-lot (max qty 1) | A 2-lot single order is unmeasured too. A spread would fail at once or book wrong sizes. | Operator, paper only: one non-mutating preview of a VERTICAL BUY and of an IRON_CONDOR SELL; one 2-lot paper single-leg order read back; then one 1-lot vertical. Record every reply. | sandbox replies | "A parse failure is never a trade"; fills pessimistic; unknown is None | LEDGER operator action 4; OD9 in prereg-overnight | S | paper money only; 30/60 s sandbox limit | DO |
| X2-3 | Recorder coverage fell to 39, 90, 87, 44 snapshots on Nov 10-13 (about 390 on a good day) | T1: parquet counts | Any spread test needs both legs at cycle cadence. Four of the last five sessions are too thin. | Find the cause before any structure study (host sleep, loop cadence, load). | restored 60 s cadence | CLAUDE.md section 5: degraded periods excluded | cadence-audit, CADENCE-GUARD (held) | S-M | none | DO |
| X2-4 | No paired "structure twin" in the Strategy Lab: nothing compares a single leg with the vertical built on it, same entry time, same ladder, net bid exits | T1: F11-F13 describe cost only; lab.py:401-460 has no structure field | Cost tables do not show P&L. A twin shows whether lower carry repays higher friction. | Record-only twin columns on existing books, frozen rule and hash first. Window: 30 independent sessions. | both legs' bid/ask each cycle (have it: option_book) | 30-observation floor; point-in-time; next-bar fill; fees charged | FEC-0 / FEC-1 design (P2) | M | none live | STUDY |
| X2-5 | Debit verticals for quick-profit holds | T1: F11-F12; T1 prior: T04 (33 OPRA sessions) | Per unit of delta the vertical costs 4.8x-7.5x at 1-3 DTE (W=5); break-even move 19.6-23.8 bp against 4.4-5.4 bp | Do nothing. The cost case is already refuted on two data tiers. | none | R5, R6 | T04, R1 refuter, taxonomy C1 (3%) | n/a | spends trial budget | SKIP |
| X2-6 | Wide debit verticals (W=15-20) as a way to buy delta that long_term cannot afford as a single leg | T1: F15-F16; T4 | Single leg at 17-45 DTE delta .30-.65 costs $1,702; vertical $608-$767; theta per delta falls about 48%. Friction per delta is still 3.7x-5.1x | Add as one arm of X2-4 for long_term lots only. No direction edge is proven for long_term, so this changes cost, not edge. | long_term entries (slow: months to 30) | R5 (15-30 fits), R21, R2 long-term cap | taxonomy C1; long-term notes | M | thin sample; wider tails per delta | STUDY |
| X2-7 | Credit spreads and iron condors on TSLA | T1: F13 (8%-42% of credit); LEDGER T09b, R3: 0 survivors, best 12% (6-22); P1/P3 frozen plans exist | Only structure class with a published premium story (index-level). TSLA: no evidence of a premium (T08: -0.7 vol pts) | Run only the already frozen plans (P1, P3, FEC-0). Open no new trial. Fix X2-1 first. | forward sessions incl. an earnings week; OPRA 120-session buy (N1) is the operator's call | PRD 2.2 (credit spreads out of scope), R1, R12; "nothing adapts below 30" | T09, T09b, R3, P1, P2, P3, S4 | M-L | tails; assignment; account level | STUDY |
| X2-8 | Calendar, diagonal, butterfly, iron butterfly | T1: F14, S4 rows; LEDGER taxonomy D2 (neg), F2 (untested) | R12 refuses calendars and diagonals as uncovered shorts. Debit $455-$638 is over the $250 prod cap. No thesis in our data | None. Do not add trials. | none | R12, R2 | taxonomy D2, F1, F2 | n/a | trial inflation | SKIP |
| X2-9 | Single-leg bid-ask cost | T1: F11 (friction $3-$40, 1.7%-4.3% of mid); T2: Muravyev-Pearson (effective spreads below quoted) | The cost is known and gated. Real fills may be better than natural. We cannot tell without real fills | No new build. Keep R6. Treat natural pricing as an upper bound for a real account; paper venue flatters about $1.70 a trip (T06) | 30+ real fills (operator's decision) | fees charged, fills pessimistic | T04 entry clock lever, N3 passive (-$5.11 a trade), mid-limit NOT SHOWN, T06 | n/a | none | SKIP (new work) |
| X2-10 | Multi-leg paper fills: no one knows if the sandbox fills at natural prices, mid, or better | NV | Paper results for spreads could be flattered by more than the $1.70 a trip seen on single legs | After X2-2, 30 one-lot paper fills with the touch columns; compare with natural and mid | 30 fills | fills pessimistic; recorded vs modelled never blended | T06, R2 refuter | M | paper only | STUDY |
| X2-11 | Rule set was written for a different cost world | T1: F9, F16 | R5 bans every $2.5-$10 vertical; R3 judges the short leg on 5% and 200 OI (about 35% of 8-16 DTE verticals pass); R2/R14/R15/R16 read net_debit, not capital at risk; R1 floor $2,000 | Write the spread rule list as a design note before any build. Prod profile stays pinned conservative | none | R1-R3, R5, R6, R12, R14-R16 | PRD 7.3 (R5 table reproduced by T1: friction % of max profit 27.8% at W=5, 12.1% at W=10, 8-16 DTE .45-.65) | M | none | STUDY |
| X2-12 | Expiry and assignment policy for any overnight structure | T2: Webull FAQ 10614; T1 modelled: R3 | A defined-risk spread can become a $38,000 stock position | Written policy: flat before 15:30 on expiry day, no short leg in the money overnight, no multi-leg open after 15:00 on expiry day | none | R11, flat-by-15:40 | R3, P3 OD8-OD13 | S (text) | assignment | DO only if an overnight arm is approved |

### 3.3 Change list in our code to support multi-leg, ordered by effort

| Effort | Item | Where | Note |
|---|---|---|---|
| S | Gate S4 on session, weekend and freshness | app.py:2938-2982; vrp_shadow.py | One call to an existing function (X2-1). |
| S | Sandbox facts: preview, leg quantity, credit sign, closing | webull.py:2646-2658, 2720-2740 | Operator action; no code until answered. |
| S | Fees: per-leg already modelled; Webull multi-leg fee unknown | fees.py; simulator.py:329-348 | $0.12 per leg per round trip (cost_alternatives); [NV] venue charge for combos. |
| M | Structure field in Strategy Lab books (single, vertical, condor) | lab.py:401-460; LabRunner | The simulator already prices legs (simulator.py:278-348). |
| M | Structure exit ladder on net bid; scaled give-back and stop | exits.py (3,180 lines); exit_arms.py | A new function, not an edit of `should_exit` (long_term did the same). |
| M | Rule changes: R5, R3 per leg, R6 target per structure, R9 per-leg age, R2/R14/R15/R16 on capital at risk | rules.py; order.py:55-64 | Prod pins stay. Every change needs its mutant test. |
| M | Shadow arms for structures | shadow_learning/research | Import-wall test pattern exists. |
| L | Structure-level position and portfolio; stop treating a short leg as BOOK SHORT | portfolio.py:424+; engine.py:4477-4498 | Highest risk: a short leg today gets no exit. |
| L | Ledger: combo id on order, fill and position; structure P&L; reconcile with the positions API (option_strategy, legs, cost_price) | schema.sql; webull.py reconcile | No per-leg cost split from the venue (F5). |
| L | Broker: multi-leg place, replace, cancel, partial fills, legging policy | webull.py `_order_payload`, `submit` | 30/60 s sandbox limit. |
| L | Dashboard: read-only structure view | web/api.py, index.html | Read-only rule. |

### 3.4 A safe way to test spreads first (shadow only, no code in this report)

1. Repair S4 (X2-1) and restore recorder coverage (X2-3). Until then S4 data is unusable.
2. Freeze a written rule and a hash before opening any data. Define the pair: one live single-leg pick and the vertical on the same near leg (W = 10 and 20 for long_term lots; W = 5 and 10 for quick-profit as a refutation check). Same entry bar, fill on the next row at natural prices, same ladder on the net bid, flat by 15:40 for intraday, fees charged per leg.
3. Run it offline on the recorded book (tier W) first, then forward and record-only in the Lab. Never blend tiers. Unit of analysis is the session. Nothing adapts below 30 independent sessions (the 20 sessions here are below it).
4. Add the OPRA tier only through the operator's N1 purchase plan (stress regimes and earnings). Keep tier O and tier W apart.
5. After X2-2, send 30 one-lot paper spread orders and compare fills with natural and mid (X2-10). Only then read any paper P&L for spreads.
6. Live use needs the 70% rule in LEDGER, the $2,000 and Level 3 rules (F6), a prod profile pinned conservative, and an operator waiver of PRD 2.2 for credit spreads.

## 4 Already done or already refuted

| Idea | Result | Source |
|---|---|---|
| Debit verticals (quick-profit) | Worst structure per unit of exposure: break-even 26-58 bp against 9-14 bp; 3.7x-5.0x worse per bp. Credence 3%. Today's tier-W cost run agrees (F11-F12). | T04, R1 refuter, taxonomy C1 |
| Long straddle, strangle | Loses at 11 of 11 entry clocks | T04 |
| TSLA defined-risk condors | 0 of 8 cells survived; H1 -$1.24 [-4.48, +1.85] a session; $5 wings inadmissible at the cap (max loss $424); credence 12% (6-22); held-to-expiry form not executable (assignment) | T08, T09, T09b, R3 |
| Iron butterfly | five of six cells -$36 to -$95 a trade | taxonomy D2 |
| Mid-point or passive limits to cut cost | NOT SHOWN (mid limit); passive then chase -$5.11 a trade (N3) | structures, N3 |
| SPY/QQQ spreads | Closed at $1,000 by Webull rule (Level 3, $2,000); registered tests P1 and P3 not run | U1, D1, P1, P3 |
| Exit combos at the venue | OCO, STOP_LOSS_PROFIT, OTOCO answered 417 invalid combo_type. These are not multi-leg strategies. Never probed: VERTICAL or IRON_CONDOR. | protect-readiness row 9, prereg-index-condor line 34 |
| PRD claim "friction falls from 66% to 4% of payoff range with width" | Reproduced on tier W for 8-16 DTE ATM-ish legs (27.8% at W=5, 12.1% at W=10 against PRD 32% and 16%). But that is friction against max profit, not against a 1-4 h target or per unit of delta. | PRD 7.3, F11 |
| Debit spreads are in scope (PRD 2.1); credit spreads out of scope (PRD 2.2) | Stated policy. S4 already records credit structures on paper. | PRD, vrp_shadow.py |

## 5 NOT VERIFIED

- Webull: net-credit sign convention; tick size for a multi-leg net price; how a multi-leg position is closed (position_intent on a NORMAL combo, LEG_OUT); whether Preview accepts multi-leg; per-leg fill reporting; partial-fill rules; multi-leg fees; the sandbox's fill model for combos; the option level and $2,000 test applied to the paper account; debit-spread buying power; what leg quantity means for orders above 1 lot.
- Whether real complex-order books fill inside the sum of leg spreads. My costs use natural prices (ask for bought legs, bid for sold legs). They are an upper bound for a skilled timer (Muravyev-Pearson abstract via search summary).
- My sample: 20 sessions (below the 30 floor), one calm regime, no earnings window (Oct 20-23 partitions are thin or absent). The quote-age filter (at most 30 s on both legs) keeps fresher, tighter quotes, so far-leg friction is probably understated. Vendor theta units (per calendar or trading day) are not stated. No P&L was simulated. Observations overlap inside a snapshot.
- Tesla Form 10-K Item 5 sentence: seen only in a web-search summary. SEC and OCC pages were blocked. The venue's yield field read 0.000000 on one day (5 Oct).
- Academic abstracts (Hu et al., Poteshman-Serbin, Muravyev-Pearson, Bogousslavsky-Muravyev) were read through search summaries on 2026-11-15, not as full text. No peer-reviewed study of retail defined-risk spreads on a single stock, or of spreads against outright returns, was found (the LEDGER literature note also lists this as NOT FOUND).
- Whether R1 would pass today: it reads float equity, which the rows I read do not show. The cause of the $967.25 equity rise on 13 Nov is outside my topic.
- Which Webull sandbox account (Cash or Margin) the bot is bound to. The engine defaults account_type to "margin" (engine.py:7960).

## 6 Sources

Webull developer docs (fetched 2026-11-15 by curl, all last-modified 14 Nov 2026): https://developer.webull.com/apis/docs/trade-api/options.md ; https://developer.webull.com/apis/docs/reference/common-order-place.md ; .../common-order-replace.md ; .../account-position.md ; .../account-balance.md ; https://developer.webull.com/apis/docs/trade-api/faq.md ; .../trade-api/overview.md ; https://developer.webull.com/apis/docs/rate-limits.md ; https://developer.webull.com/apis/docs/authentication/IndividualApplicationAPI.md ; https://developer.webull.com/apis/llms.txt ; https://developer.webull.com/apis/docs/faq.md.
Webull help (2026-11-15): https://www.webull.com/help/faq/10980-Available-Options-Strategies ; https://www.webull.com/help/faq/10614 ; https://www.webull.com/hc/faq/657 ; https://www.webull.com/help/faq/10981-Options-Strategies-Explained.
Abstract-level (search summaries, 2026-11-15): Bogousslavsky and Muravyev, An Anatomy of Retail Option Trading (https://hkubs.hku.hk/event/an-anatomy-of-retail-option-trading) ; Hu, Kirilova, Park, Ryu, Management Science 70(7) 2024 (https://pure.skku.edu/en/publications/who-profits-from-trading-options/) ; Muravyev and Pearson, RFS 33(11) 2020 (https://econpapers.repec.org/RePEc:oup:rfinst:v:33:y:2020:i:11:p:4973-5014.) ; Poteshman and Serbin, J. Finance 58(1) 2003 (https://ideas.repec.org/a/bla/jfinan/v58y2003i1p37-70.html) ; Tesla FY2025 10-K index (https://www.sec.gov/Archives/edgar/data/1318605/000162828026003952/tsla-20251231.htm, not opened).
Repo (read): CLAUDE.md; docs/audit/research/LEDGER-what-has-been-tried.md; structures-2026-10-16.md; taxonomy-2026-10-16.md; literature-2026-10-16.md; prereg-index-condor-2026-10-16.md; design-universe-spy-qqq-2026-10-16.md; docs/PRD.md; docs/long-term.md; src/tbot/risk/{order,rules,cost_gate}.py; src/tbot/broker/{webull,simulator}.py; src/tbot/engine.py; src/tbot/app.py; src/tbot/shadow_learning/research/{vrp_shadow,lab}.py.
Data (read-only): ~/.trading-bot/parquet/option_book (webull_chain rows, 20 sessions, 209 snapshots); ~/.trading-bot/tbot.sqlite3 tables vrp_shadow_structure, account_snapshot, capital_event, fill.
