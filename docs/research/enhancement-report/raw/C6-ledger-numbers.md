# C6 - Ledger and headline-number reconciliation

Agent C6 (stage 3 refuter). Date of work: Sunday 15 Nov 2026, about 02:00 to 03:00 ET. Markets closed. Report only. No profit claim.
Tags: [V] I verified it myself (query, file:line, or arithmetic). [NV] not verified.
Severity classes: MONEY, SAFETY, STATISTICAL, REPORTING, DOC, NONE.

## 1 Scope and method

I checked 83 claims in 10 tables (groups A to J). Verdicts: CONFIRMED 51, PARTLY 26, REFUTED 3, UNVERIFIABLE 3. Severity of the rows: DOC 4, NONE 46, REPORTING 26, STATISTICAL 7. No row is MONEY or SAFETY: no ledger number I checked drives a traced order. The money-path items belong to C1. Ten more findings are in section 3 (M1 to M10).

Headline result. The authors' ledger numbers are mostly right. Almost every count of fills, trips, net P&L, exit-reason cells, per-strategy cells in I2 F4 to F7, I3 F15 to F17, lab and shadow counts reproduces from the database. The exceptions are the PARTLY and REFUTED rows. The errors are in labels, sets and statistics: a t-statistic that mixes two samples (C3), a floor that is passed only by pooling two data tiers (C4), a 35-trip subset taken for the whole record (C8), an account "base" that is equity, not capital (F2), a false 'no partial fills' (A7), and several counts that use different definitions for the same word (section 4).

What I did. For each number in my brief I first derived it from the primary store. Then I read how the author got it. I did not run repo code, tests or the bot. I wrote only this report and one progress file.

Primary stores I read (all read-only):
- `~/.trading-bot/tbot.sqlite3` through `sqlite3 -readonly` and python `mode=ro` (57 tables, 2 views). `ledger.sqlite3` is 0 bytes [V ls].
- `~/.trading-bot/lab_events.jsonl` (57,473 lines), `parquet/option_book` (44 folders, pyarrow 15.0.0), `bars/*.jsonl`, `lessons.json`, `calibration.json`, `config_cache.json`.
- `logs/tbot.err.log` by `grep` and a line counter only.
- Repo code and docs by `grep` and `sed`. No imports of repo code.

The store is live. Counts differ by time of reading. Examples: `account_snapshot` grows one row a minute, also on Sunday (48,764 at I3's read, 48,798 at R5's read, 48,827 at mine). `rejection` went from 39,144 to 39,145. The 13 Nov option-book folder changed on 15 Nov (see section 3, M2). Such small drifts are NOT counted as author errors.

Pairing rules I used (stated, so anyone can repeat them):
- RULE W (Webull only). Take the 158 fills with `venue='webull'`. Sort by `filled_at`, then `fill_id`. Per `occ_symbol`, a buy (qty > 0) joins a first-in-first-out queue. A sell (qty < 0) closes the oldest open buy. Net = (sell price - buy price) x 100 - fees of both fills. Result: 79 trips, 0 unmatched sells, 0 open lots.
- RULE A (all venues). Same, but all 163 fills and venue ignored. Result: 80 trips, 6 unmatched sells, 0 open lots. The count 80 is a coincidence (see B1).
- RULE V (per venue and contract, as I2 says). Result: 79 Webull trips + 1 simulator trip = 80, plus 3 unmatched simulator sells (fills 33-35).
- Independent windows: the repo sweep (`src/tbot/learning/shadow.py:1341`, `src/tbot/risk/exit_arms.py:1037`). Sort by (end, start). Keep a window only if its start is at or after the end of the last kept window.
- Strategy of a trip = `meta.strategy` of the entry order in `order_events`. Exit reason = `meta.reason` of the exit order.

First and last rows of the RULE W list (79 rows):
| Row | Buy fill | Sell fill | Contract | Buy (UTC) | Sell (UTC) | Buy | Sell | Net |
|---|---|---|---|---|---|---|---|---|
| first | 3 | 4 | TSLA260916C00372500 | 2026-09-15 13:54:03 | 2026-09-15 15:01:27 | 0.81 | 0.42 | -39.08 |
| last | 159 | 163 | TSLA261127C00410000 | 2026-11-12 16:04:12 | 2026-11-12 20:59:24 | 5.65 | 8.90 | +324.87 |
Sum of 79 rows: gross +1,159.00, fees 9.2005, net +1,149.7995 [V].

First and last rows of the RULE A list (80 rows): first = fills 1 -> 2 (simulator, TSLA260916C00385000, buy 1.22, sell 0.57, net -65.08). Last = the same row as RULE W. Sum = +1,105.72. Under RULE A, six Webull buys (fills 27-32, 21 Sep) pair with the three simulator sells of 22 Sep (fills 33-35), and the six Webull sells of 22 Sep (fills 43-48) stay unmatched. That is the venue incident that `src/tbot/storage/roundtrips.py:100-130` describes.

Key tables of the ledger (each fill, by venue):
| Item | Value [V] |
|---|---|
| Fills | 163: 158 `webull` (79 buys, 79 sells, 15 Sep 13:54Z to 12 Nov 20:59Z, 25 Eastern dates), 5 `simulator` (14 Sep x2, 22 Sep 13:32Z x3) |
| Fills by month | Sep 87 (82 Webull + 5 simulator), Oct 52, Nov 24 |
| Fill qty | 80 of +1, 81 of -1, one of -2, one of -3 (the -2 and -3 are the simulator sells of 22 Sep). All 158 Webull fills are +-1 |
| Mode | The ledger has no paper/live column. `config_cache.json` says `profile: paper`. Paper is [V config], not [V in the fill rows] |
| Order events | 288, all `seq` 0: filled 163, cancelled 124, accepted 1 |
| Entry orders | 145 (144 Webull + 1 simulator). Exit orders 143 (79 Webull filled, 60 Webull not filled, 4 simulator) |

### 1.1 How each report defined a round trip

| Report | Definition | Count it gives |
|---|---|---|
| I2 | FIFO per (venue, contract), net of fees; per-strategy cells use the Webull trips | 80 (79 Webull + 1 simulator); 57 at 16 Oct and 58 at 23 Oct (Webull + simulator) |
| I3 | FIFO per contract on Webull fills only; exit reason from the exit order meta | 79 (67 shared ladder + 12 long_term) |
| I4, X4, R2, R5 | The rows of `trade_postmortem` (method pm1) | 80 rows: 43 complete, 5 partial, 32 unavailable; 79 Webull + 1 simulator |
| X4 F8, R1 | Postmortem rows with `status = 'complete'` | opening_drive 35, long_term 7, macd_rsi 1 (R1 calls the 35 "real opening_drive trips") |
| LEDGER header (16 Oct) | Webull recorded tier, closed by 13 Oct | 56 trips, -520.25 |
| Brief | "73 recorded" | No report states it. 79 minus the 6 cross-venue trips = 73. It is not a ledger count |
| Mine, RULE W / A / V | see above | 79 / 80 / 80 |

### 1.2 Sessions and trading days (brief item h)

| Count | Value [V] |
|---|---|
| Weekdays 14 Sep to 13 Nov (all trading days; no holiday in the range) | 45 |
| `market_session` rows | 38 (21 Sep to 13 Nov; 20 and 21 Oct absent: host asleep; table starts 21 Sep) |
| Eastern dates with a Webull fill | 25 (24 with an entry, 23 with a close) |
| Eastern dates with a lab close | 27 |
| `chain_summary` Eastern dates | 47 (webull_chain 34, cboe_delayed 15, nasdaq_chain 7; 48 by UTC date; the tiers overlap) |
| Webull-era weekdays 28 Sep to 13 Nov | 35 weekdays; 33 option-book folders; 31 with in-session snapshots; 34 bar files with 390 bars (29 Sep on) |
| Sessions with 390 in-session option snapshots | 1 (30 Sep). With 351 or more: 11 |
| Sessions with 390 TSLA 1-minute bars | 34 (29 Sep to 13 Nov); SPY and QQQ 23 each |
| `account_snapshot` dates | 55 (weekends included) |

### 1.3 Source tiers and which reports pooled them (brief item i)

| Tier | Dates in `chain_summary` / option book | Rows |
|---|---|---|
| `cboe_delayed` (15-minute delay) | 13 Sep to 28 Sep | 1,844 summary rows; 914,295 book rows |
| `nasdaq_chain` (modelled greeks) | 14 Sep to 20 Sep Eastern (21 Sep UTC) | 5,421; 1,543,782 |
| `webull_chain` (real time from 28 Sep; 1 row on 25 Sep) | 25 Sep to 13 Nov | 6,643; about 3.91 million |

| Report and claim | Tiers pooled? |
|---|---|
| I2 F4 (62 opening_drive trips 15 Sep to 29 Oct, 35 windows) | Yes: 14 delayed + 21 real-time windows (C4). I2 F5 says it does not blend |
| X4 F1 (470 opening_drive shadow rows, 33 windows; allowed 119, 24 windows) | Yes: 12 + 21 and 11 + 13 windows by tier [V] |
| X4 F8 (35 complete trips) | No: complete = Webull chain row at both fills, so mostly real-time |
| X3 F2 (15 dense days) | Yes: 17 and 18 Sep join two delayed tiers (H6) |
| I1 F5, I4 F6, X2, X5 | No: Webull tier only |
| R5 (all 79 or 80 trips, equity series) | Fills from both eras, one equity series; no data-tier claim |

## 2 Claim table

Group A: fills and orders.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| A1 | I1 F2; I2 s1; I4 F6; X4 s1; R1 S7; R2 | "163 fills (158 Webull, 5 simulator), 14 Sep to 12 Nov" | `select venue,count(*),min(filled_at),max(filled_at) from fill group by 1` gives simulator 5 (14 Sep 13:47Z to 22 Sep 13:32Z), webull 158 (15 Sep 13:54Z to 12 Nov 20:59Z) [V] | CONFIRMED | None. The number 163 is not in the 14 Nov first scan (`docs/research/research.md` has no fill count) | NONE |
| A2 | R1 s5C(a) | "158 Webull fills, 155 with touch_residual, on 25 distinct dates" | `sum(touch_residual is not null)` = 155 for webull, 3 for simulator. Distinct Eastern dates for webull = 25 [V] | CONFIRMED | None | NONE |
| A3 | I1 F18, s4 | "158 of 163 fills have touch_price, touch_residual, touch_gap_s" | 3 simulator + 155 Webull = 158 rows with `touch_price` [V] | CONFIRMED | True, but 158 is also the Webull fill count. It is a coincidence. 155 of 158 Webull fills have touch fields | REPORTING |
| A4 | X2-2 | "all 158 Webull fills are 1-lot (max qty 1)" | `select qty,count(*) from fill where venue='webull'` gives only +1 (79) and -1 (79) [V] | CONFIRMED | True for fill rows. For orders see A7 | NONE |
| A5 | I1 F18 | "288 order events, all seq 0; filled 163, cancelled 124, accepted 1" | `select max(seq),min(seq)` = 0,0. `group by event_type` gives the same split [V] | CONFIRMED | None | NONE |
| A6 | I3 s1 | "143 exit orders" | Orders whose meta has `exit=true`: Webull filled 79, Webull not filled 60, simulator 4 = 143 [V] | CONFIRMED | None | NONE |
| A7 | I2 F8 | "Quantity is always 1, so there are no partial fills" | `json_extract(payload_json,'$.quantity')>1` gives 17 order events, all exits, 18 Sep to 29 Sep: 12 filled with qty 2, 3 filled with qty 3, 2 cancelled with qty 2. Each of the 15 filled orders booked ONE contract in `fill` (qty -1). Example: order 2dd9772f (28 Sep, qty 2) -> fill 69 (-1); a second order 56 s later -> fill 70 (-1) [V] | REFUTED | 15 filled exit orders asked for 2 or 3 contracts and the ledger shows 1 contract each. Entries are always 1. Whether the venue reported a partial fill is [NV]. None after 29 Sep | STATISTICAL |
| A8 | I2 F8 | "Real-time era: opening_drive 36 of 47 entry orders filled; long_term 12 of 18; delayed era 27 of 73" | Entry orders by first event date (Eastern): from 28 Sep opening_drive 36 filled / 11 not; long_term 12 / 6; before 28 Sep Webull opening_drive 26 filled / 46 not, plus 1 simulator filled [V] | CONFIRMED | 27 of 73 includes the 1 simulator order. At Webull it is 26 of 72 (36%) | NONE |
| A9 | X5 F37 | "216 Webull orders from the 8 to 9 real-time sessions up to 16 Oct, so about 24-27 a day" | Webull orders to 16 Oct = 216 [V]. They sit on 15 order days (15 Sep to 16 Oct). The 8 real-time days (28 Sep to 16 Oct) hold only 70. Mean = 14.4 a day. Max = 40 (22 Sep). Now 283 Webull orders on 25 days (mean 11.3) [V] | PARTLY | 216 is right as of 16 Oct. It spans 15 order days, not 8 to 9. Rate = about 14 a day, max 40. The conclusion (far below 390 a day) holds | REPORTING |

Group B: round trips.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| B1 | I2 s1; I3 s1; I4 F6; X4 s1; R2; R5 s4.4 | "80 round trips = 79 Webull + 1 simulator" (R5, X4, R2, I4: the 80 `trade_postmortem` rows) | RULE V gives 79 + 1. `trade_postmortem` has 80 rows, `method_version` pm1, 79 `webull` + 1 `simulator`. RULE A also gives 80, but with 6 phantom pairs and 6 unmatched Webull sells: net +1,105.72 against +1,084.72 for the 80 postmortem rows [V] | CONFIRMED | 80 = 79 + 1 under the per-venue rule. Under RULE A the count 80 is a coincidence. Count of Webull trips = 79 | NONE |
| B2 | I2 Check 2; I3 s1; R5 s4.4 | "79 Webull trips sum to +$1,149.80 = account_snapshot.realized_pnl (1149.7995)" | RULE W net = 1,159.00 - 9.2005 = 1,149.7995. Last snapshot `2026-11-15T06:58Z` realized_pnl = 1149.7995194 [V] | CONFIRMED | It is an internal consistency check, not an independent one: the account replays the same fills. It does not test the ledger against Webull | REPORTING |
| B3 | R5 s4.4 | "From 29 Sep the cumulative trip nets equal the snapshot to the cent. 21 to 28 Sep the snapshot runs $65.08 lower (the simulator trip)" | Snapshot minus RULE W cumulative: -65.08 on 22, 24, 25 Sep; 0.00 from the 28 Sep close. On 6 Nov and 10 Nov the gap is 0.05 (entry fee of a lot still open). First 28 Sep rows still show -69.21 [V] | PARTLY | The -65.08 gap closes during 28 Sep, not 29 Sep. "To the cent" fails by $0.05 on days a lot is held overnight | REPORTING |
| B4 | I2 s1 | "Does not reproduce the LEDGER header (56 trips, -$520.25 at 16 Oct): I get 57 trips, -$585.33 [NV cause, likely cut-off time of day]" | `trade_postmortem where venue='webull' and closed on or before 13 Oct`: 56 trips, net -520.25, gross -514.00, fees 6.25, 11 winners. This equals the LEDGER header and the R1 row of LEDGER (gross -514.00, fees 6.25, 11 winners). Adding the 14 Sep simulator trip (-65.08) gives 57 and -585.33 [V] | PARTLY | Cause found: the LEDGER header is Webull-only. I2's 57 includes the simulator trip. Time of day is not the cause. Webull trips closed by 16 Oct are 56 (no close on 14-16 Oct) | REPORTING |
| B5 | I2 Check 1 | "reproduces entry-time-of-day.md at 23 Oct (58 trips, -$598.45, mean -$10.32, sd $33.42)" | Webull trips closed by 23 Oct = 57, net -533.37. With the simulator trip: 58, -598.45 [V]. (Mean and sd not re-run) | CONFIRMED | The 58 includes the simulator trip. I2 Check 1 therefore uses 80-style counting and Check 2 uses 79-style counting. Both are right, the two checks use different sets | REPORTING |
| B6 | R2, R5, X4 | "24 sessions with a close (23 Webull)" | `count(distinct market_date)` = 24 (23 for webull). `market_date` is the CLOSE date in `trade_postmortem` [V] | CONFIRMED | None. Entry dates for Webull trips = 24 | NONE |
| B7 | I3 F16 | "79 trips, 15 Sep to 12 Nov, 23 exit days, 28 wins, net +$1,149.80 after $9.20 fees" | RULE W: 79 trips, wins (net > 0) = 28, close dates 23, fees 9.2005 [V] | CONFIRMED | None | NONE |
| B8 | I3 F16 | "long_term 12 trips ... all in 4-12 Nov, 8 trading days" | Close dates of the 12 trips: 4, 5, 6, 9, 10, 11, 12 Nov = 7 sessions. Nov 4 to 12 holds 7 weekdays (7 and 8 Nov are a weekend) [V]. R5 and X1 say 7 | PARTLY | 7 sessions, not 8 | REPORTING |
| B9 | I3 F16; R5 s4.4 | "shared ladder 67 trips, net -$458.57; the 16 Webull sessions before 4 Nov net -$458.57" | Trips with strategy not long_term: 67, net -458.57 [V]. Webull close dates before 4 Nov = 16 [V] | CONFIRMED | None | NONE |

Group C: per strategy.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| C1 | I2 F4 | "opening_drive, all Webull trips: 62 trips, 35 windows, 18 days, 15 wins, mean -$11.18, median -$12.12, total -$693.12, fees $7.20" | RULE W + meta: 62 trips, 35 windows, 18 entry days, 15 wins, mean -11.18, median -12.12, sum -693.12, fees 7.12 [V] | PARTLY | Fees are $7.12, not $7.20. All other cells reproduce exactly | REPORTING |
| C2 | I2 F4 | "without the 6 trips of 22 Sep: 56 trips, 14 wins, mean -$10.90, sd $28.45, total -$610.40, fees $6.40, 17 days" | 56 trips, 14 wins, -10.90, sd 28.45, -610.40, 6.40, 17 days [V] | CONFIRMED | None | NONE |
| C3 | I2 F4 | "Its mean of -$10.90 is about 2.3 standard errors below zero (sd 28.45 over 35 windows)" | -10.90 / (28.45 / sqrt(35)) = -2.27, so the author mixed the mean and sd of 56 overlapping trips with n = 35. On the 35 kept windows themselves: mean -11.31, sd 35.00, se 5.92, t = -1.91 [V] | REFUTED | t = -1.9 on the 35 independent windows (uncorrected, one regime). Not 2.3 | STATISTICAL |
| C4 | I2 F4 | "Only opening_drive passes the floor (35 independent windows)" | Split by data era (entry before / from 28 Sep): before = 14 windows (26 trips, -232.80); from 28 Sep = 21 windows (36 trips, -460.32, t = -2.08). 14 + 21 = 35 [V]. I2 F5 also says "I do not blend them" | PARTLY | 35 pools the 15-minute-delayed era with the real-time era (CLAUDE.md s5: never mix tiers). Each tier alone is below 30 (14 and 21). No tier passes the floor | STATISTICAL |
| C5 | I2 F4/F6; I4 F3; X1 F27; R5 | "long_term 12 trips, 9 windows, 6 days, 9 wins, +$1,608.37, mean +$134.03, median +$182.36, sd $206.05, fees $1.63; complete +1,024.04, partial +259.46, unavailable +324.87" | 12 trips, 9 windows, 6 entry days, 9 wins, +1608.37, 134.03, 182.36, 206.05, 1.63. By status: complete 7 (+1,024.04), partial 4 (+259.46), unavailable 1 (+324.87) [V] | CONFIRMED | None | NONE |
| C6 | X4 F8; operator brief | "long_term n=7, 4 sessions, mean +$146.29, t 2.40" and "+$1,608 from 7 trips on 4 sessions" | The 7 trips are the `status='complete'` rows: net +1,024.04, mean 146.29, close dates 4, 5, 6, 12 Nov. Their independent windows = 6, t = 1.89 [V]. The +1,608.37 is the 12 trips on 7 sessions | PARTLY | 7 trips / 4 sessions = +$1,024.04. +$1,608.37 = 12 trips / 7 sessions / 9 windows. The two must never be joined. X4 does not say +1,608 for 7 trips, but X4's subset is easy to misread | REPORTING |
| C7 | X4 F8 | "opening_drive n=35, 10 sessions, mean -$11.66, sd $24.10, t -2.86" | The 35 = `status='complete'` rows (Webull chain row exists at both fills). Mean -11.66, sd 24.10 reproduce. These 35 trips hold only 20 independent windows: mean -11.92, sd 29.94, t = -1.78 [V] | PARTLY | Arithmetic is right. t = -2.86 treats overlapping trips as independent (X4 F1 itself says rows are not observations). Use t = -1.78 on 20 windows. Below the 30 floor | STATISTICAL |
| C8 | R1 s5(b) "Our own Sharpe" row | "Real opening_drive trips are 35 in 10 sessions, 3.5 a session" | Real Webull opening_drive trips = 62 (18 entry days, 16 close days). 35 is the `complete` subset only [V] | REFUTED | The ledger holds 62 Webull opening_drive trips. 35 is a data-availability filter, not the record. The "3.5 a session" scale used for the Sharpe factor is built on the filter | STATISTICAL |
| C9 | I2 F4; I4 F3 | "mean_reversion (signal_desk tag): 4 trips, 2 windows, 1 day, +$228.67, fees $0.33, 18 Sep. macd_rsi: 1 trip, +$5.88, 28 Oct" | 4 trips, 3 wins, +228.67, 2 windows, 1 day. macd_rsi 1 trip +5.88 [V]. Order meta: `headline: "signal desk: mean_reversion reads up ..."`, `strategy: mean_reversion` | CONFIRMED | `signal_desk` has no trips under its own name. Its 4 trips carry the tag `mean_reversion`. Total signal_desk trips = 4 | NONE |
| C10 | I4 F3 | "opening_drive -$758.20 (63 trips)" | 62 Webull -693.12 + 1 simulator -65.08 = -758.20 [V] | CONFIRMED | 63 includes the simulator trip | NONE |
| C11 | I2 F5 | All breakdowns of the 56 trips: by exit (time 26, stop 9, session_end 9, theta 2, quick_profit 5, target 2, give-back 2, trail 1), by DTE, by hour, calls 15/0 wins/-395.72, puts 41/14/-214.68, era 20 vs 36 trips, median hold 67 min | I recomputed every cell [V]. Median hold 67.3 min. Era split 20 trips -150.08 and 36 trips 11 wins -460.32 | CONFIRMED | None | NONE |
| C12 | I2 F6 | "long_term: wins +32.2% of premium (13.5% to 57.5%), losses -21.8%, 3 stops" | 9 wins mean 32.2, min 13.5, max 57.5; 3 losses mean -21.8 [V] | CONFIRMED | None | NONE |
| C13 | I2 F7 | "Fees ... 56 trips: $6.40 of -$610.40 net, 1.0% of the loss, 0.5% of gross turnover; long_term $0.14, 0.06% of gross" | 6.40 / 610.40 = 1.05% [V]. 6.40 / sum of absolute trip gross (1,274.00) = 0.50%. Traded notional (buy + sell premium x 100) for the 56 trips = 10,876: fees = 0.059%. long_term: 1.63 / 2,700 = 0.060%; on notional 21,000 = 0.008% [V] | PARTLY | "Gross turnover" is the sum of ABSOLUTE trip gross P&L, not traded notional. Against traded notional the fee share is 0.06% (opening_drive) and 0.008% (long_term) | REPORTING |
| C14 | I2 F7 | "mean entry spread $0.0278 a share ($2.78 a contract, n=63 fills)" | Mean `spread_at_fill` of opening_drive entries: 63 incl. 1 simulator = 0.0278; 62 Webull = 0.0276 [V] | CONFIRMED | Includes 1 simulator fill. Not reported: long_term entries (12) have a mean spread of $0.183 a share = $18.33 a contract [V] | NONE |
| C15 | I2 F4/F5/s2; R5 | "the 6 manual closes of 22 Sep (documented cross-venue artifact)" | The 6 trips and their sum (-82.72) are right [V]. But `order_events` for these exits carry `meta.reason = "theta"`, venue `webull`: 22 cancelled + 6 filled orders on 22 Sep 17:28Z to 17:52Z. `manual_close_request` has 0 rows. `docs/audit/PREMORTEM-2026-09-23.raw.md:35` also says reason theta. The docstring `src/tbot/storage/roundtrips.py:124-125` says "the operator sold all six" [V] | PARTLY | The 6 are bot-issued theta exits that came after a 21-22 Sep wiring fault. "Manual" comes from a code docstring and is not in the ledger. Keep them as a separate cell ("cross-venue incident"). Whether the operator also acted is [NV] | DOC |

Group D: exit-reason table (I3 F16) and loss facts.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| D1 | I3 F16-F17 | "time 26 trips on 11 days, -$444.04, 1 win, median -$14.62, 17 Sep to 23 Oct" | 26, 11 close days, -444.04, 1 win, median -14.62, first open 17 Sep, last close 23 Oct [V] | CONFIRMED | None | NONE |
| D2 | I3 F16 | "stop (shared) 10 trips, -$361.00, 0 wins" | 10 trips, -361.00, 0 wins. Made of 9 opening_drive (-348.92) + 1 mean_reversion (-12.08) [V] | CONFIRMED | None | NONE |
| D3 | I3 F16 | "session_end 9 / -52.04; theta 8 / -158.96 / 1 win; target 5 / +399.55; quick_profit 5 / +129.40; giveback 3 / +18.64; trail 1 / +9.88; long_term_target 9 / +2,153.76; long_term_stop 3 / -545.39" | Every cell reproduces [V] | CONFIRMED | None | NONE |
| D4 | I3 F16 table | THETA row (8 trips, -$158.96) | 6 of the 8 are the 22 Sep incident (-82.72). The other 2 sum to -76.24 [V] | PARTLY | The row is not "theta at work". Two thirds of it is one incident. F22 says so in text, the table does not | REPORTING |
| D5 | I3 F22 | "7 of 67 shared-ladder trips ended on a later date than they opened: 6 incident, 1 is TSLA261009P00365000, -$52.12" | `market_date != substr(opened_at,1,10)` gives 6 (22 Sep) + 1 (7 Oct, -52.12) among shared trips [V] | CONFIRMED | None | NONE |
| D6 | I3 F25 | "Worst realised day -$360.26 on 10 Nov, second -$148.60 on 5 Oct; marked peak-to-trough -$823.50 from $2,325.50 (9 Nov 14:57Z) to $1,502.00 (10 Nov 13:30Z)" | Daily realised: 10 Nov -360.26, 5 Oct -148.60. Equity 2,325.4995 first seen 14:57Z on 9 Nov; 1,501.9995 at 13:30Z on 10 Nov [V] | CONFIRMED | The -823.50 is a mark at the 09:30 open. The two lots later closed for -360.26. A mark and a fill are different things (I3 says "marked") | NONE |
| D7 | I3 I3-12 | "4 of 12 long_term trips were overnight: +259.46 net; 8 intraday +1,348.91" | `status='partial'` 4 trips +259.46 (+224.86, -195.13, -165.13, +394.86); 1,608.37 - 259.46 = 1,348.91 [V] | CONFIRMED | None | NONE |

Group D2: exit-order fate (I3 F15).

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| D8 | I3 F15 | "Cancelled share by reason: session_end 6 of 15; stop 6 of 17; target 5 of 10; time 8 of 34; theta 24 of 35; quick_profit 3 of 8; long_term_target 8 of 17; giveback 0 of 3; long_term_stop 0 of 3. Median fill minus limit: stop +4.5 (n=10), time +3.0 (26), session_end +1.0 (9), quick_profit +8.0 (5), target +56 (5)" | Webull exit orders by reason (not filled / all): session_end 6/15, stop 6/16, target 5/10, time 8/34, theta 24/32, quick_profit 3/8, long_term_target 8/17, giveback 0/3, long_term_stop 0/3. Medians (fill - limit) x 100: stop 4.5, time 3.0, session_end 1.0, quick_profit 8.0, target 56.0 [V] | PARTLY | All medians and 7 of 9 shares reproduce. "stop 6 of 17" and "theta 24 of 35" include the 4 simulator exit orders (1 stop, 3 theta); at Webull: stop 6 of 16 and theta 24 of 32. Whole set: 60 of 139 Webull exit orders (43%) were not filled | REPORTING |

Group E: fees.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| E1 | I3 s1/F16; R5 s4.4; I2 | Total fees "$9.20" (79 Webull trips), "$9.28" (80 postmortem rows) | `sum(fees)` of Webull fills = 9.2005; all 163 fills = 9.6555; 80 postmortem rows = 9.2799; the 3 simulator sells of 22 Sep add 0.376 to the 163-fill total [V] | CONFIRMED | Right value depends on set: $9.20 (79 trips), $9.28 (80 trips), $9.66 (all 163 fills). Fee share of net P&L = 0.80%. On traded notional = 0.027% | NONE |
| E2 | I2 s2 F7; R5 | Fees are "recorded fees" / "recorded paper fills" | `fee_basis`: 88 Webull fills (15 Sep to 1 Oct, $4.81) have NULL = written before the column existed (modelled). 70 Webull fills (5 Oct to 12 Nov, $4.39) say `venue_recorded` [V; `src/tbot/broker/webull.py:3207-3211, 3369-3378`] | PARTLY | Fee total $9.20 = $4.81 modelled + $4.39 venue-recorded. Rates are the same ($0.05 buy, $0.07 to $0.09 sell). Say "modelled before 5 Oct" | REPORTING |

Group F: account base and equity.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| F1 | R5 s4.4 table | "Account base $1,071.61 on 21 Sep; low $479.75 on 13 Oct; +$520.25 on 14 Oct; +$479.75 on 4 Nov; $3,149.80 on 12 Nov" | 21 Sep 16:00 ET equity 1,071.6057. 13 Oct close 479.7495 (intraday low 463.32). `capital_event`: id 1 deposit 52,025 cents effective 14 Oct ("paper account reset to 1000"), id 2 deposit 47,975 cents effective 4 Nov (recorded 3 Nov 21:05Z). Equity 3,149.7995 at the 12 Nov close [V] | CONFIRMED | None. Deposits sum to exactly $1,000.00 | NONE |
| F2 | R5 s3 point 3, R5-2 | "Our base moved from $480 to $3,150 with two deposits" and "Dollars and returns disagree by 30 times because the base moved from $480 to $3,150" | R5 uses EQUITY at the prior close as the return denominator, and calls it "base". Equity did move from 479.75 (13 Oct close) to 3,149.80. Paid-in capital moved $1,000 (config `capital` 1000.0) -> $1,520.25 (14 Oct) -> $2,000.00 (4 Nov). Equity = 1,000 + 1,000 deposits + 1,149.80 realized = 3,149.80. Equity on deposit days: 14 Oct 479.75 -> 999.99; 4 Nov first snapshot 1,541.43 (1,061.68 + 479.75) [V] | PARTLY | Numbers are right for equity. The word "base" is wrong for capital: capital doubled ($1,000 -> $2,000), equity grew 6.6 times. The two deposits explain $1,000 of the $2,670 rise; realized profit $1,149.80 and the recovery of the 13 Oct loss explain the rest. The 30-fold Sharpe gap (2.7 vs 0.09) comes from the unit choice, not from the deposits alone | REPORTING |
| F3 | brief (f); X2 F17 | "paper equity now $2,000-$3,150"; "equity 3,149.80, buying_power 2,000.00" | Last snapshot: cash = equity = 3,149.7995, buying_power 2,000.00, realized 1,149.7995, unrealized 0, no open lot (`position` has 0 rows) [V]. `buying_power` hit its 2,000.00 cap on 12 Nov | CONFIRMED | Equity $3,149.80. Mandate/float $2,000. The gap $1,149.80 = realized profit (CLAUDE.md float/reserve design: `src/tbot/risk/drawdown.py:98-130`). Equity series is below | NONE |
| F4 | R5 s4.4 row H | "Daily equity change incl. open positions, deposits removed: 36 sessions, time-weighted growth 0.971 (-2.9%)" | 16:00 ET equity per session, deposits removed on their effective dates (14 Oct, 4 Nov), 37 sessions 22 Sep to 13 Nov: growth 0.9639 (-3.6%). Variants: end-of-day equity 0.9832; deposit on the day the equity jumps 0.9907 (end-of-day) or 0.7729 (16:00 close). None gives 0.971 [V] | PARTLY | R5 does not state the equity time or the deposit date, and 0.971 does not reproduce. The natural 16:00-close definition gives -3.6% over 37 sessions (same as the C3 note in `docs/research/enhancement-report.md`). The sign and the reading "flat or slightly negative" hold | REPORTING |
| F5 | R5 s4.4 row G | "Per-session return = net / prior-close equity (+deposit): 20 trade days, growth 0.839 (-16.1%)" | Same rule on `trade_postmortem` close-date nets, 22 Sep to 12 Nov: growth 0.8391; trade days 20 [V] | CONFIRMED | None. (my Sharpe 0.08 on 38 weekdays against R5's 0.09 on 35 days: a window difference) | NONE |
| F6 | R5 s4.4 | "Maximum drawdown $708.48 on the 79 trips in trade order = 32.6% of $2,000, 60.3% of $1,000, 13.7% of $5,000" | By close order: 708.48. Peak-relative: base 2,000 -> 32.6%; 1,000 -> 60.3%; 5,000 -> 13.7% [V]. (By open order: 758.64) | CONFIRMED | The percentages are against the running peak, not against the base. Wording only | NONE |
| F7 | R5 s2; `metrics.py:136` | "`starting_equity=2000.0` default" | `src/tbot/research/metrics.py:136` reads `starting_equity: float = 2000.0` [V] | CONFIRMED | None | NONE |

Group G: shadow, lab and store counts.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| G1 | I1 F29; I2 s1; I4 F6; X4 s1 | "shadow_prediction 1,243 rows: 588 WIN, 592 LOSS, 63 UNKNOWN; 26 sessions". Others say "1,180 graded" | `select resolved,resolution,count(*)`: 1 / WIN 588, 1 / LOSS 592, 1 / UNKNOWN 63. 26 distinct `market_date`. UNKNOWN dates: 6 Oct 1, 9 Oct 8, 16 Oct 6, 22 Oct 46, 11 Nov 1, 13 Nov 1 [V] | CONFIRMED | 1,243 = all resolved rows. 1,180 = WIN + LOSS. Both right: they differ by the 63 UNKNOWN | NONE |
| G2 | X4 F1 | Table: opening_drive 470 graded / 33 windows / 18 sessions; allowed 119 / 24 / 15; rich_lifted 612 / 5 / 3; long_term shadow 652 / 40 / 12; pooled 1,180 / 54 / 26 | I re-ran the sweep. 470/33/18, 119/24/15, 612/5/3, pooled 54 windows all reproduce. The 1,180 graded rows sit on 24 dates, not 26 (26 counts the 2 dates that hold only UNKNOWN rows). long_term shadow 652 / 40 / 12 reproduces [V] | PARTLY | Pooled sessions = 24 for graded rows | REPORTING |
| G3 | I2 F16 | "long_term_prediction 699 rows, all hold_hours 1.0; graded 652, mean -$24.76, 40 independent; allowed and graded 17, mean +$200.88, 9 independent" | `hold_hours` = 1.0 for 699 rows; 652 graded (47 UNKNOWN); mean -24.76; 40 windows; allowed 17, mean 200.88, sum 3,415, 9 windows [V] | CONFIRMED | None | NONE |
| G4 | I1 F9; I2 F17; X3 F7; R3 | "Lab: 547 closes, 23 books with trades, 29 books appear, net -$15,265.66, mean -$27.91" | `lab_events.jsonl`: 547 `close`, 547 `open`; 29 distinct books; 23 with closes; sum net -15,265.66; mean -27.908 [V] | CONFIRMED | None | NONE |
| G5 | I4 F3 | "sum of book nets -$15,265.40" | The book nets rounded to 0.1 each sum to -15,265.4; exact sum is -15,265.66 [V] | PARTLY | -$15,265.66 (rounds to -$15,266). I4 added rounded numbers | REPORTING |
| G6 | I1 F9; I2 F17; I4 F3/F2; X4 s1; research.md first scan ("about 28"); CLAUDE.md s3 ("24 hand-authored") | Number of books | The journal holds 29 books. The registry in `src/tbot/shadow_learning/research/lab.py` today holds 27: 15 in `SIGNAL_BOOKS` + 12 in `SCHEDULED_BOOKS`. `E_meanrev` and `E_meanrev_inv` were removed on 12-13 Nov (commit ac1b49af; comment at `lab.py:1082-1085`). Six live books never traded (F_macd, F_macd_inv, G_neggamma, G_neggamma_inv, J_rsimacd_loose, J_rsimacd_loose_inv). So 21 live books have traded [V] | PARTLY | "29 books, 23 traded" is the journal count. Live today: 27 books, 21 traded. The 2 retired books hold 133 of the 547 closes and -$2,734.22 of the -$15,265.66. Without them: 414 closes, -$12,531.44. CLAUDE.md "24" and research.md "about 28" are both out of date | REPORTING |
| G7 | R3 s5 | "547 closes, 373 distinct trades, 27 sessions; time 343, session_end 79, target 64, stop 57, theta 4" | 373 distinct (opened_at, occ); 27 Eastern dates; reasons 343/79/64/57/4 [V] | CONFIRMED | None | NONE |
| G8 | I4 F3 | "Strategy Lab 15 Sep-13 Nov, 39 session days" | Closes fall on 27 Eastern dates (15 Sep to 13 Nov). Any lab event (beat, skip) on 40 dates (14 Sep to 13 Nov) [V] | PARTLY | Closed trades span 27 sessions. 39 matches neither count | REPORTING |
| G9 | I4 F3, s4; X4 F3 | "No book has 30 independent windows (max 28: E_meanrev_inv); E_meanrev 27; A_short 15 windows; K0946_call n=19, mean +$34.35, sd $155, t 0.97; only 4 of 23 books have 30+ raw trades" | Windows: E_meanrev_inv 28, E_meanrev 27, A_short 15; K0946_call t = 0.97; raw n >= 30: A_short 37, C_middle 30, E_meanrev 65, E_meanrev_inv 68 [V] | CONFIRMED | Of the live 21 trading books the maximum is 21 windows (K1230_call_dte1_7) | NONE |
| G10 | I2 F10; I1 s2; X3 s2 | "signal_reading 3,293 rows, 28 dates, 18 Sep to 12 Nov; independent 5-min windows: macd_cross 56 of 92, mean_reversion 77 of 161, conviction 35 of 72, momentum 33 of 65" | 3,293 rows, 28 dates [V]. With the repo rule in `storage/signal_reading.py:319` (readings at least horizon apart, `correct` not null) I get 92 / 56, 161 / 77, 72 / 35, 65 / 33 exactly [V] | CONFIRMED | None | NONE |
| G11 | I1, I4 F6 | "decision 114 (all buy, 25 dates, 14 Sep to 12 Nov); exit_shadow 136 (8 arms, 10 to 28 rows each, 5 Oct to 12 Nov); macd_rsi_bar 908 (17 days, 11 with a signal, 1 filled); chain_summary 13,908; gex_levels 13,908; post_exit_price_trace 399 (6 lots, 10 to 12 Nov); long_term_prediction 699" | Each count and range reproduces [V]. exit_shadow arms: CUT10 10, CUT5 14, D7P5 12, GB30C 13, HOLD30 22, HOLD60 17, MOM3 28, TP8 20 on 35 lots | CONFIRMED | None | NONE |
| G12 | I1 F19; R3 s2 | "position_price_snapshot 2,319 rows, 14 lots, 7 sessions, 11 disjoint windows; 870 rows (37.5%) 15 s or fresher; 593 (25.6%) over 300 s" | 2,319 rows, 14 lots, 11 windows, 870 and 593 reproduce. Rows fall on 8 Eastern dates (29 Oct, 4, 5, 6, 9, 10, 11, 12 Nov); lots were opened on 7 of them [V] | PARTLY | 8 snapshot dates, 7 entry dates. The 14 lots are 12 long_term + 2 opening_drive (29 Oct) | REPORTING |
| G13 | I1 F2; I4 F6; X3 s1 | "57 tables" (I1); "20 of 58 empty" (I4); "58 tables" (X3) | `sqlite_master` type table = 58 including `sqlite_sequence`; 57 user tables; 20 empty (the list in I4 reproduces) [V] | PARTLY | 57 tables, 20 empty. 58 counts `sqlite_sequence` | REPORTING |
| G14 | I1 F11; I4 F6 | "databento_spend 125 rows, settled USD 32.03, $32.03 of the $100 guard" | 125 rows: SETTLED 116, RESERVED 9. Sum of `settled_usd` over both states = 32.03. The guard's own formula (`src/tbot/data/databento.py:232-239`: larger of settled and reserved for SETTLED rows, reserved for RESERVED rows) = $32.9959 [V]. X5 says about $33.0 | PARTLY | Guard-counted spend = $33.00, not $32.03. Headroom to the $100 cap = $67.00 | REPORTING |
| G15 | I2 F9; I4 F3; X4 | "calibration.json: opening_drive n=31, wins 10, Wilson 0.186-0.499, net -$471.56 over 49 lots" | The file says exactly this (`path_performance.opening_drive`: n 31, wins 10, lots 49, net_after_costs -471.56, set_aside 10 = 1 simulated + 6 split-venue + 3 no-fills; `updated_at` 12 Nov 20:59Z) [V]. The ledger holds 56 Webull trips (-610.40) after the 6 split-venue ones. 7 trips / $138.84 do not reconcile | UNVERIFIABLE | Cause of the 7-trip gap is [NV]. See M3: `lessons.json` carries 3 pre-ledger trades. Likewise `path_performance.long_term` counts 2 lots (+$324.72) while `lessons.json` has all 12 long_term lessons. Cause [NV] (I2 also says [NV]) | STATISTICAL |

Group H: sessions, snapshots and tiers.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| H1 | I1 F5 | "In-session webull_chain snapshots per day, 28 Sep to 13 Nov, 35 days: 11 days at 90% or more, 6 at 50-90%, 6 at 10-50%, 12 under 10%; total 6,462 = 47.3% of 13,650" | In-session (09:30 to 15:59 ET) webull_chain rows per Eastern day in `chain_summary` and in the parquet agree. Bins 11 / 6 / 6 / 12 reproduce; 35 days = all 35 weekdays 28 Sep to 13 Nov (20 and 21 Oct have 0); total 6,462 (+1 on 25 Sep); 35 x 390 = 13,650 [V] | CONFIRMED | None | NONE |
| H2 | I4 F6; R1 s5C(a) | "33 real-time weekdays; dense (300+) 13; middle (200-299) 4; thin (under 200) 16; 17 usable" | These use ALL-HOURS snapshot counts per option-book folder: 13 / 4 / 16 reproduce. They leave out 20 and 21 Oct (no folder) and use all-hours counts [V] | CONFIRMED | Different definition from H1. In-session counts give 13 / 3 / 16 on 32 days (31 from 28 Sep, plus 25 Sep). Say which count is used | REPORTING |
| H3 | I4 F6, X2 X2-3 "39, 90, 87, 44"; I1 F5, X5 F8 "30, 81, 71, 32" (10-13 Nov) | Snapshots on the last four sessions | 10 Nov: 39 all-hours / 30 in-session; 11 Nov: 90 / 81; 12 Nov: 87 / 71; 13 Nov: 44 / 32 [V] | CONFIRMED | Both pairs are right. 39, 90, 87, 44 = all hours. 30, 81, 71, 32 = 09:30-16:00 only | REPORTING |
| H4 | I1 F8; X3 F3 | "TSLA 1-minute bars: 390 on every session from 29 Sep to 13 Nov (34 sessions)" | Per-day files `bars/webull-2026-*.jsonl`: 390 distinct final 1-min bars on all 34 files from 29 Sep. 28 Sep has 30. 2 Nov has 394 final records (390 distinct), 11 Nov has 391 (390 distinct) [V] | CONFIRMED | Duplicate `final` records exist on 2 days. I4 "35 days" counts 28 Sep (30 bars) | NONE |
| H5 | I1 F8; X1 F6 | "SPY and QQQ 1-minute bars: 23 full sessions from 14 Oct" / "24 sessions each" | 24 files each; 23 hold 390 bars; 13 Oct has 30 [V] | CONFIRMED | 23 full + 1 partial | NONE |
| H6 | X3 F2 | "44 date partitions. Only 38 dates have any regular-hours snapshot. 15 dates have 300 or more regular-hours minutes. 21 have 200 or more. 25 have 100 or more" | I counted distinct Eastern minutes between 09:30 and 16:00 per folder: 40 folders with any (38 if the 2 weekend folders with in-session clock times are dropped); 15 / 21 / 25 reproduce [V]. The 15 are 13 Webull days + 17 Sep (369) and 18 Sep (358) | PARTLY | 17 and 18 Sep reach 300 only by adding two different delayed tiers (nasdaq_chain 276 + cboe_delayed 103; 266 + 113). Neither tier alone reaches 300. Tier-clean dense days = 13 (Webull). CLAUDE.md s2/s5: never mix sources | STATISTICAL |
| H7 | R2 s3.11; R3 s3 "44 sessions at 390 points a day"; X2 s1 "45 date partitions" | "44 option-book dates / 44 sessions", "45 partitions" | `ls parquet/option_book` = 44 folders: 40 weekdays (3 weekdays missing: 23 Sep, 20 Oct, 21 Oct), 4 weekend folders (19, 20, 26, 27 Sep). Exactly 1 session has 390 in-session snapshots (30 Sep); 11 have 351 or more [V] | PARTLY | 44 partitions, not "44 sessions at 390 points". 45 (X2) is wrong: 44. Weekday sessions with any data 38 to 40; with 300+ minutes 15 (13 Webull) | REPORTING |
| H8 | I1 F5; I4 F6 | Chain refusals: I1 "6 on 28 Oct, 166 on 29 Oct, 253 on 3 Nov, 484 on 10 Nov, 459 on 11 Nov, 464 on 12 Nov, 361 on 13 Nov"; I4 "2 Nov 81, 3 Nov 251, 4 Nov 172, 5 Nov 78, 6 Nov 190, 9 Nov 164, 10 Nov 356, 11 Nov 308, 12 Nov 316, 13 Nov 357" | Counted lines "refusing the cycle" in `logs/tbot.err.log`: all-day 6, 166, 81, 253, 321, 78, 191, 306, 484, 459, 464, 361; in-session 1, 2, 81, 251, 172, 78, 190, 164, 356, 308, 316, 357 [V] | CONFIRMED | I1 counts all-day. I4 counts 09:30-16:00. Both right | REPORTING |
| H9 | I1 F5 | "host_gap: 29 gaps, 42.2 in-session hours lost, one gap of 65.4 hours (19 Oct 19:36 to 22 Oct 13:00 ET)" | `host_gap`: 29 rows, sum(in_session_s)/3600 = 42.2, max wall = 65.4 h, start 2026-10-19T23:36Z end 2026-10-22T17:00Z [V] | CONFIRMED | None | NONE |
| H10 | I1 F4 | "Rows by tier: webull_chain 3,910,494; nasdaq_chain 1,543,782; cboe_delayed 914,295; 44 folders, 6,368,571 rows" | nasdaq 1,543,782 and cboe 914,295 match. Webull now 3,910,760; total 6,368,837 by `source` column and 6,368,857 by file metadata [V] | CONFIRMED | The 13 Nov folder grew after the authors' reads (M2). Drift, not an error | NONE |
| H11 | I3 s1; I4 F6 | "TSLA tape 2,019 dates" (I3, I4) and "2,014 sessions" (X1, R2) | I3 itself says 5 sessions have under 300 regular bars; 2,019 - 5 = 2,014. X1 defines 2,014 as "at least 300 minutes" [NV: I did not re-read the 1.7M-row tape] | UNVERIFIABLE | Consistent by the authors' own definitions. 2,019 dates, 2,014 with 300+ minutes. Tape is not our trading record | NONE |

Group J: the 14 Nov first scan (`docs/research/research.md`, written 23:54-23:59 ET 14 Nov). Only statements about our own data.

| ID | Source | Claim | My evidence | Verdict | Corrected statement | Sev |
|---|---|---|---|---|---|---|
| J1 | research.md "What this app already has" | "recorded TSLA option book (16 Sep to 13 Nov 2026), TSLA 1-minute bars (2018 to 2026, underlying only), trade ledger" | Folders 2026-09-16 to 2026-11-13 [V]. Tape 4 Sep 2018 to 16 Sep 2026 (I3, X1); Webull bars 28 Sep to 13 Nov [V] | CONFIRMED | None | NONE |
| J2 | research.md same section | "Strategy Lab: about 28 shadow books on live data" | Journal 29, registry 27 (G6) [V] | PARTLY | 27 live books today (29 in the journal) | DOC |
| J3 | research.md s6 | "Our Sharpe is `mean(pnls)/pstdev(pnls)*sqrt(252)` per trade (`src/tbot/research/metrics.py` lines 180-181)" | `metrics.py:180` `sd = statistics.pstdev(pnls)`, `:181` `sharpe = fmean / sd * sqrt(252)` [V] | CONFIRMED | None | NONE |
| J4 | research.md s5 | "A grep of src/tbot found zero hits for CSCV, PBO, BH-FDR or Benjamini" | `grep -rn -i` over `src` for benjamini, bh-fdr, cscv and pbo = no output [V] | CONFIRMED | None | NONE |
| J5 | research.md s5 | "MAE/MFE: schema.sql has no hits for excursion, mfe, mae. The missing piece is recording the data" | grep of `schema.sql` = no hits [V], but `position_price_snapshot` (2,319 rows) and `post_exit_price_trace` (399 rows) already record the path of 14 real lots [V] | PARTLY | No MAE/MFE column. A path record exists for 14 lots since 29 Oct. R3 and I4 already say so | DOC |
| J6 | research.md s3 | "Our lock has pandas 3.0.6 and numpy 2.5.3" | `uv.lock`: `numpy` 2.5.3 (line 1235), `pandas` 3.0.6 (line 1475) [V] | CONFIRMED | None | NONE |
| J7 | brief item (j) | Any fill, trip, equity or P&L count in the first scan | `research.md` has none. Its only own-data numbers are J1 to J6 | N/A | The first scan states no ledger number. "163" first appears in stage 1 | NONE |
| J8 | `docs/LAYER-CLEANUP-PLAN-2026-11-12.md:24` (not one of the 14 reports) | "net -$15,791 simulated, 0 of 29 books ever promoted" | Journal closes through 12 Nov (Eastern) = -15,250.40; final -15,265.66 [V] | UNVERIFIABLE | Plan figure does not reproduce from the journal (gap $540.60). Cause [NV] | DOC |

## 3 Missed by the authors

| ID | Finding | Evidence | Sev |
|---|---|---|---|
| M1 | Exit orders for 2 or 3 contracts booked one contract per fill (18 Sep to 29 Sep). The claim "no partial fills" (I2 F8) is false. A stop on a 2-lot position sold 1 contract and waited for the next cycle (about 60 s) for the second | A7 above. Fill 69 (28 Sep 15:47:25Z, -1) and fill 70 (15:48:21Z, -1) for one 2-lot exit. 15 filled orders in all [V] | STATISTICAL |
| M2 | The 13 Nov option-book folder and two `chain_summary` rows are being rewritten on Sunday 15 Nov. Two files `part-webull_chain-2026-11-13T21-00-03.162000...parquet` and `...163000...parquet` sit beside the Friday `book-*.parquet` files. Their keys (`webull_chain@2026-11-13T21:00:03.162` and `.163`) already exist in `book-0009-*.parquet` (402 and 363 rows). Their `ingest_ts` and `recorded_at` are 15 Nov. The `.163` file was written at 01:36 ET (307 rows). The `.162` file was written at 02:14 ET with 319 rows and rewritten at 02:28 ET with 299 rows, so a live writer is still at work (the bot, pid 77432, runs since 14 Nov 16:02 ET; it is the likely writer [NV]). Duplicate (snapshot_key, occ_symbol) pairs in that folder: 575 now, against 272 in I1 F7. The matching `chain_summary` rows now show `recorded_at` 15 Nov 06:36Z (`.163`) and 07:28Z (`.162`, it was 07:23Z a few minutes earlier). A weekend cycle appears to re-record Friday's last chain under Friday's timestamp. Cause [NV]. The loader drops exact duplicates (I1 cites `option_book.py:32-38`), but `recorded_at` of those two ledger rows is no longer the first-seen time, and the file row counts are not stable | `ls -la` of the folder (two `part-` files, mtimes); pyarrow read of `snapshot_key`, `ingest_ts`, `recorded_at` (read twice: 319 then 299 rows); `select snapshot_key,recorded_at from chain_summary order by snapshot_ts desc limit 3` [V] | STATISTICAL |
| M3 | The ledger starts on 14 Sep, the learning record on 9 Sep. `lessons.json` holds 83 lessons: 66 opening_drive + 12 long_term + 4 mean_reversion + 1 macd_rsi. The ledger holds 63 + 12 + 4 + 1. The 3 extra opening_drive lessons are trades in TSLA260911C00382500 (-$143.00), TSLA260918C00385000 (+$243.00), TSLA260914C00370000 (+$137.00), net +$237.00, with no fill in `tbot.sqlite3` (older ledger copies exist in `~/.trading-bot`). No report says that "the record" differs between the learning files and the ledger. This is one reason the calibration totals (G15) do not tie to the ledger | `lessons.json` keys `resolved` (83), `attributed` (61; 3 not in `fill`); `ls ~/.trading-bot` shows `tbot.sqlite3.bak-20260908T082751` and `-pre-webull-20260914T033517` [V] | STATISTICAL |
| M4 | Entry spread differs six-fold by strategy. opening_drive entries pay a mean spread of $0.0276 a share ($2.76 a contract). long_term entries pay $0.183 a share ($18.33 a contract; median $17.50) | `avg(spread_at_fill)` by entry strategy: opening_drive Webull 62 -> 0.0276; long_term 12 -> 0.1833 [V] | REPORTING |
| M5 | The word "recorded" hides a basis change. 88 of 158 Webull fills (15 Sep to 1 Oct) carry modelled fees. 70 (5 Oct on) carry venue-recorded fees (E2) | `group by fee_basis` [V] | REPORTING |
| M6 | Three different "35" and two different "7" sit in the reports. 35 independent windows (I2: all 62 trips), 35 "real" trips (X4, R1: the `complete` subset), 35 weekdays (I1), 35 bar files (I4). 7 trips / 4 sessions (X4: `complete` long_term) and 7 sessions (X1, R5: all 12 long_term trips). A reader can join the wrong pair | C6, C7, C8, H1, H4 [V] | REPORTING |
| M7 | The era split of the real record is not in any headline. Real-time book from 28 Sep: 36 opening_drive trips, 21 windows, net -$460.32 (t -2.08). Delayed-quote book before 28 Sep: 26 trips, 14 windows, -$232.80 (t -0.67). Reports quote one pooled -$693.12 | C4 [V] | STATISTICAL |
| M8 | chain_summary rows overlap in time across tiers: `cboe_delayed` 13 to 28 Sep (1,844 rows, 15 Eastern dates), `nasdaq_chain` 14 to 20 Sep (5,421, 7 dates), `webull_chain` 25 Sep to 13 Nov (6,643, 34 dates). On 25 Sep and 28 Sep two tiers write to the same day. "Tier by date" is not one-to-one | `select source,count(*),min(snapshot_ts),max(snapshot_ts) from chain_summary group by 1`, dates converted to Eastern [V] | REPORTING |
| M9 | The account snapshot, not the ledger, is the time series of record for equity, and it also holds weekend rows. 55 distinct dates, up to 1,437 rows a day. A session return series must pick 16:00 ET; the first row of a UTC day is not a session start. The 4 Nov first row (1,541.43) already holds the deposit recorded the evening before; the 14 Oct first row (479.75) does not (that deposit came at 04:17Z) | `account_snapshot` by date [V] | REPORTING |
| M10 | `decision` has 114 rows against 145 entry orders (144 Webull + 1 simulator) and 79 Webull entry fills. 31 entry orders have no decision row, or several orders share one decision (re-quotes). I1 I1-8 says there is no key; nobody counted the gap | `select count(*) from decision` = 114; entry orders counted from `order_events` meta [V]. Cause [NV] | REPORTING |

Equity series (my own, `account_snapshot`; 16:00 ET close unless stated) for the claim "paper equity now":
| Date | Equity | Note |
|---|---|---|
| 20 Sep (first row) | 1,103.95 | capital 1,000.00 + realized 103.95 (includes the simulator trip -65.08) |
| 21 Sep 16:00 | 1,071.61 | R5 base, confirmed |
| 13 Oct 16:00 | 479.75 | intraday low 463.32 |
| 14 Oct 16:00 | 999.9995 | after +520.25 deposit (effective 14 Oct, recorded 04:17Z) |
| 3 Nov 16:00 | 1,061.68 | deposit +479.75 recorded 21:05Z the same evening |
| 4 Nov first row | 1,541.43 | 1,061.68 + 479.75 |
| 9 Nov peak | 2,325.50 | 14:57Z; at the 10 Nov 13:30Z open equity = 1,502.00 |
| 13 Nov 16:00 | 3,149.80 | cash = equity, `position` empty, buying_power 2,000.00 |

## 4 Reconciliation table

Each row is one headline number that two or more reports state. "Right value" is the value I derived. "Why they differ" names the cause.

| # | Quantity | Report values | Right value (and the set it belongs to) | Why they differ |
|---|---|---|---|---|
| 1 | Fills | I1, I2, I4, X4, R1, R2: 163; R1, I3, X2, X4: 158 Webull; I3, X4: 5 simulator | 163 = 158 Webull + 5 simulator (A1) | Venue filter. Not a conflict |
| 2 | Fills with touch fields | I1: 158 of 163; R1: 155 of 158 Webull | 158 of 163 = 155 Webull + 3 simulator | 158 appears twice with two meanings |
| 3 | Round trips | I2, I3, I4, X4, R2, R5: 80, 79, "80 postmortem rows"; LEDGER header: 56 (16 Oct); I2: 57 at 16 Oct, 58 at 23 Oct | 80 rows in `trade_postmortem` = 79 Webull + 1 simulator. 79 = Webull. 56 = Webull closed by 13 Oct. 57 / 58 = Webull + the simulator trip | Venue scope and cut-off date. RULE A also gives 80 by coincidence; no report states 73. 73 is not a ledger count. It equals 79 minus the 6 cross-venue trips, and 73 is also the number of delayed-era entry orders in I2 F8 |
| 4 | Net of all trips | I3, I2, R5: +1,149.80 (79); R5: +1,084.72 (80); account_snapshot: 1,149.7995 | +1,149.7995 (79 Webull). +1,084.72 (80, with the simulator trip -65.08). RULE A: +1,105.72 | Simulator trip in or out. RULE A uses phantom simulator sells |
| 5 | opening_drive trips | I2: 62 (56 without 6); I4: 63; X4, R1: 35; X4: 10 sessions; I2: 18 days; calibration.json: 49 lots, n 31; lessons.json: 66 | 62 Webull (63 with simulator). 35 = `status='complete'` subset. 49, 31, 66 are learning-store counts (M3, G15) | Filters (status), venue, and the learning record starting 9 Sep |
| 6 | opening_drive net | I2: -693.12 (62), -610.40 (56); I4: -758.20 (63); X4: -408.20 (35); calibration.json: -471.56 | -693.12 (62 Webull). -758.20 with simulator. -610.40 without the 6 of 22 Sep. -408.20 = complete subset | Set definitions |
| 7 | opening_drive mean per trip | I2: -11.18 (62), -10.90 (56); X4: -11.66 (35) | -11.18 (62). -10.90 (56). -11.66 (35). On independent windows: -11.31 (35 windows) | Set definitions |
| 8 | opening_drive t-statistic | I2: -2.3; X4: -2.86 | -1.91 on 35 windows (all); -1.78 on 20 windows (complete subset); -2.08 on 21 windows (real-time era). Trip-level t (-3.21, -2.86) counts overlapping trips as independent | I2 mixed 56-trip mean and sd with n = 35. X4 used n = trips |
| 9 | opening_drive fees | I2: $7.20 (62), $6.40 (56) | $7.12 (62), $6.40 (56) | I2 arithmetic, 8 cents |
| 10 | long_term trips and net | I2, I3, I4, X1, R5: 12, +1,608.37; X4: 7, +1,024.04 (mean 146.29); calibration.json: 2, +324.72; I2 F16: shadow 17 allowed rows +3,415 | 12 trips, +1,608.37, 9 windows. 7 = `complete`. 2 = learning-store counts. 17 rows = shadow, not trades | Status filter; learning store; shadow vs real |
| 11 | long_term sessions | I3: 8 trading days; I2: 6 days; X1, R5: 7 sessions; X4: 4 sessions; I4: "4-12 Nov" | 7 close sessions (4, 5, 6, 9, 10, 11, 12 Nov). 6 entry days. 9 windows. 4 sessions = `complete` subset | I3 counted wrong (8). Others count different things |
| 12 | Exit-reason cells | I3 F16: time 26 / -444.04 / 1 win; stop 10 / -361.00; I2 F5 (56 trips): stop 9 / -348.92, theta 2 | Both right. stop 10 = 9 opening_drive + 1 mean_reversion. theta 8 = 6 incident + 2 | Strategy scope (67 shared trips vs 56 opening_drive trips) |
| 13 | Total fees | I3: $9.20; R5: $9.28; I2: per strategy; fills table: 9.6555 | $9.2005 (79 Webull trips); $9.2799 (80 trips); $9.6555 (163 fills) | Set definition. $4.81 of the $9.20 is modelled (E2) |
| 14 | Fee share | I2: 0.5% "of gross turnover" (opening_drive), 0.06% (long_term) | 0.50% and 0.06% of the sum of absolute trip gross. 0.059% and 0.008% of traded notional. 1.05% of the net loss | Label |
| 15 | Account base | R5: "$480 to $3,150"; capital_event: 2 deposits; X2: "no longer $1,000"; config `capital` 1000 | Paid-in capital $1,000 -> $1,520.25 -> $2,000.00. Equity $479.75 (13 Oct) -> $3,149.80. Float / buying power $2,000.00 | Equity and capital both called "base" in R5 |
| 16 | Paper equity "now" | X1, X2, R5: $3,149.80 / $3,150; brief: "$2,000-$3,150" | Equity $3,149.80. Float $2,000.00. Realized +$1,149.80 | Two different things named "equity" |
| 17 | Time-weighted growth 22 Sep to 13 Nov | R5 row H: 0.971 (-2.9%), 36 sessions; C3 note: -3.6% | 0.9639 (-3.6%), 37 sessions | R5 does not state equity time or deposit date; 0.971 does not reproduce under four variants |
| 18 | Shadow rows | I1, I2, I4, X4: 1,243; R3, X4: 1,180 graded | 1,243 resolved = 1,180 WIN/LOSS + 63 UNKNOWN. 26 dates; 24 for the graded rows | Definition |
| 19 | Lab books | I1, I2, I4, X4: 29; research.md: about 28; CLAUDE.md: 24; LAYER-CLEANUP plan: 29 (17 + 12) | 29 in the journal; 23 closed trades; 27 in the registry today; 21 traded live | Two books retired on 12-13 Nov; CLAUDE.md stale |
| 20 | Lab net | I2, X3: -15,265.66; I4: -15,265.40; plan: -15,791 | -15,265.66 (all 547 closes) = -12,531.44 for the 27 live books | Rounding (I4); plan unreproduced |
| 21 | Lab closes by sessions | R3: 27 sessions; I4: 39 session days | 27 close days; 40 days with any lab event | I4 does not state its rule; 39 matches neither count |
| 22 | Webull-era sessions | I1: 35 (28 Sep to 13 Nov weekdays); I4, R1: 33 (folders); X3: 34 (390-bar days); R5: 36 and 35; X2: 20 (design filter); my count: 31 days with in-session snapshots from 28 Sep (32 with 25 Sep) | 35 weekdays; 33 folders with data; 34 bar files with 390 bars; 31 days with in-session option snapshots | Different objects: calendar, folders, bars, snapshots |
| 23 | Snapshots on 10-13 Nov | I4, X2: 39, 90, 87, 44; I1, X5: 30, 81, 71, 32 | Both: all-hours vs 09:30-16:00 | Time window |
| 24 | Dense days (300+) | I4: 13 (Webull, all-hours); X3: 15 (minutes, both tiers) | 13 Webull; the 15 includes 17 and 18 Sep through two pooled delayed tiers | Tier pooling in X3 |
| 25 | Sessions with 390 snapshots | I1: "full session is 390" | Exactly 1 (30 Sep). 11 days at 351 or more | The number 390 is a maximum, almost never met |
| 26 | Option-book partitions | I4, X3, R1: 44; X2: 45; R2, R3: "44 sessions" | 44 folders = 40 weekdays + 4 weekend. Rows 6,368,837 to 6,368,857 now (6,368,571 at read time) | X2 count; "sessions" label; store drift |
| 27 | Account snapshots | I3: 48,765; I1: 48,766; R5: 48,798; mine: 48,827 | One row a minute, all day | Time of read |
| 28 | Chain refusals | I1: 484 on 10 Nov; I4: 356 on 10 Nov | 484 all-day, 356 in 09:30-16:00 | Time window |
| 29 | Databento spend | I1, I4: $32.03; X5: about $33.0 | $32.9959 by the guard's formula | $32.03 equals the sum of the `settled_usd` column over both states. The guard counts the larger of settled and reserved |
| 30 | Webull orders | X5: 216 (8 to 9 sessions); me: 283 now | 216 to 16 Oct on 15 days; 283 on 25 days | Day count in X5 |
| 31 | Tables | I1: 57; I4: 58; X3: 58 | 57 (+ `sqlite_sequence` = 58) | Internal table counted |
| 32 | TSLA tape sessions | I3, I4: 2,019; X1, R2: 2,014 | 2,019 dates; 2,014 with 300+ minutes [NV re-read] | Filter |
| 33 | Max lab-book windows | I4: 28 (E_meanrev_inv) | 28 for the journal; 21 for live books | Two retired books |
| 34 | Databento rows | I1, X5: 125 (116 SETTLED, 9 RESERVED) | 125 | Agree |

## 5 Recommendations that must change

1. Fix the pooled floor claim (C3, C4, C7, C8). Never write "35 independent windows pass the floor" for opening_drive. State: 21 windows in the real-time tier, 14 in the delayed tier, each below 30. Use t = -1.9 on 35 windows with the note "uncorrected, two tiers pooled". Remove the "2.3 standard errors" sentence and the X4 t = -2.86.
2. Name the set in every count. Use fixed labels: "62 Webull opening_drive trips", "63 with the simulator trip", "35 complete-status trips", "12 long_term trips on 7 sessions", "7 complete-status long_term trips on 4 sessions". Retire the bare numbers 35 and 7.
3. Fix the account "base" wording (F2). Capital paid in: $1,000 then $2,000. Equity: $480 low, $3,149.80 now. Say "equity at the prior close" for the return denominator. State the equity time and the deposit date in row H and use -3.6% for the 16:00 close (F4).
4. State the era split next to any real-trip headline (M7). Real-time tier from 28 Sep. Delayed tier before it.
5. Replace "6 manual closes" with "6 theta exits after the 21-22 Sep venue incident" (C15). Show them as their own cell in the THETA row (D4).
6. Replace "no partial fills" (A7, M1) with: "15 exit orders of 2 or 3 contracts booked one contract per fill, 18 to 29 Sep". Check, by a read-only look at the Webull order replies, whether the venue split them. Confirm that no multi-lot exit can happen today.
7. State the lab roster as "29 in the journal, 27 live, 21 traded live, 2 retired with 133 closes and -$2,734.22" in I1, I2, I4, X4. Update CLAUDE.md s3 "24 hand-authored" and research.md "about 28".
8. Relabel fee share (C13): "fees / sum of absolute gross P&L" or use traded notional. Add the fee basis (E2).
9. Fix small values: I2 fees $7.12; I3 "7 sessions"; I4 -15,265.66 and $33.00 and "57 tables"; X3 "15 dense days" -> 13 Webull; X2 "45 partitions" -> 44; X4 pooled sessions 24; X5 orders 14 a day; R3 "44 sessions at 390 points" -> "44 folders, 1 session at 390".
10. Investigate M2 before any point-in-time read of the 13 Nov folder. Find which process wrote the two `part-` files on Sunday and why `chain_summary.recorded_at` changed. No change to the repo is made by this report.
11. Resolve G15 and M3 by one read-only reconciliation of `lessons.json`, `calibration.json` and the ledger, with the three pre-ledger trades named.
12. Add a one-line note to every "= account_snapshot.realized_pnl" cross-check: the account replays the same fills, so it checks the arithmetic and not Webull (B2).

## 6 NOT VERIFIED

- N1. Whether Webull paper reported partial fills on the 15 exit orders (A7). No venue reply is stored; the Webull SDK logs in the repo root are not a record of order bodies [NV].
- N2. Why the two `part-` files were written on 15 Nov (M2). I did not read the writer code. `ps` shows the bot (pid 77432) running; I did not prove that it wrote the files.
- N3. Why `calibration.json` counts 49 opening_drive lots and 2 long_term lots (G15). The file does not state which lots.
- N4. The TSLA tape counts (2,019 and 2,014) and all tape-based numbers in X1, X3, R2 (not our trading record). I did not read the 1.7 million rows.
- N5. R5 rows C to F, H and I (Sharpe variants, skew, kurtosis, PSR). I re-derived A, B, G, the drawdown row and the growth of H only. Other refuters (C3) cover the rest.
- N6. R3 rows that depend on the book (Deflated Sharpe 0.069, 82 disjoint windows, the "3.5 a session" scale in R1). I re-ran only the inputs.
- N7. I3 numbers that come from config and code (dial tables, rule list, exits.py line numbers). Those belong to C1.
- N8. X1 F24 to F26 (VIX values, 5 Nov close-to-close -10.77%, IV 62.1%). They come from outside feeds and the bars; my bar read errored on field names and I did not retry.
- N9. The LAYER-CLEANUP plan's -$15,791 (J8) and "17 signal + 12 scheduled" before the removal. The plan is not one of the 14 reports.
- N10. Whether the 15-minute-delayed era (before 28 Sep) is the data tier the decisions used for each Webull fill. I used the entry date and the `chain_summary` source dates only (M8: tiers overlap on 25 to 28 Sep).
- N11. Paper vs live is not a column in the ledger. `profile: paper` in `config_cache.json` and CLAUDE.md are the evidence.
