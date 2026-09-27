# Friday 2026-09-25 fill accuracy and P&L — validation notes

Run 2026-09-27 (Sunday) evening ET, read-only. Ledger opened as
`sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`. API calls
against `http://127.0.0.1:8787`. Source read from
`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/src`.
Log read from `logs/tbot.err.log` (602,088 lines; 45,537 on 2026-09-25). All times
below are ET unless marked UTC; the ledger stores UTC and I converted (UTC-4, EDT).

No repo file was modified. `.venv/bin/python` was used only to `import` the repo's
own `tbot.storage.trades` module against the read-only connection, to reuse its
`fill_residuals`/`residual_summary` functions rather than re-implement the
sign convention myself (source at `src/tbot/storage/trades.py:193-217` and
`:1557-1674`). No write call (`settle_fill_touch`, `record_decision`, etc.) was
invoked.

## 0. Scope confirmed

Friday 2026-09-25 has exactly **12 fills** in the ledger (`fill_id` 54-65), all
between 09:56:03 and 15:40:07 ET, all `venue='webull'`, all TSLA puts expiring
2026-09-30 (contract_id 114 = 350P, 121 = 352.5P, 126 = 355P, multiplier 100
confirmed via `option_contract`). Query: `SELECT * FROM fill WHERE filled_at >=
'2026-09-25T00:00:00' AND filled_at < '2026-09-26T00:00:00'`. No fill sits near a
UTC/ET date-boundary ambiguity (earliest 13:56 UTC / 09:56 ET, latest 19:40 UTC /
15:40 ET), so the UTC-string filter and the ET session agree; no `market_date`
edge case applies here.

## 1. Every fill: decision/limit price, fill price, fee, time (ET)

All 6 buys carry `meta.strategy == "opening_drive"` in `order_events.payload_json`
(entries); all 6 sells carry `meta.exit == True` (risk-engine exits, not
model/strategy decisions — see §6 on why the `decision` table only ever holds
`action='buy'` rows).

| fill | time ET | side | contract | qty | limit | fill $ | fee $ | reason |
|---|---|---|---|---|---|---|---|---|
| 54 | 09:56:03.288 | buy | 350P | 1 | 0.77 | 0.52 | 0.05 | opening_drive entry |
| 55 | 10:15:00.475 | sell | 350P | 1 | 0.80 | 1.02 | 0.07 | exit: target, "+58% against a +50% target" |
| 56 | 10:31:09.629 | buy | 350P | 1 | 1.05 | 0.96 | 0.05 | opening_drive entry |
| 57 | 11:33:19.927 | buy | 350P | 1 | 0.89 | 0.75 | 0.05 | opening_drive entry |
| 58 | 11:56:07.849 | buy | 352.5P | 1 | 0.87 | 0.87 | 0.05 | opening_drive entry (order placed 11:26:09.639, rested ~30 min — see §6) |
| 59 | 11:58:27.766 | buy | 352.5P | 1 | 0.99 | 0.83 | 0.05 | opening_drive entry |
| 60 | 12:31:26.837 | sell | 350P | 1 | 0.55 | 0.67 | 0.07 | exit: time, "held 2.0 trading hours" (1 of 2 lots; order asked qty=2, filled 1 — see §5b) |
| 61 | 12:32:33.078 | sell | 350P | 1 | 0.53 | 0.70 | 0.07 | exit: time, "held 2.0 trading hours" (2nd lot, follow-up order 66s later) |
| 62 | 13:46:48.629 | buy | 355P | 1 | 1.03 | 1.02 | 0.05 | opening_drive entry |
| 63 | 13:57:55.234 | sell | 352.5P | 1 | 0.69 | 0.73 | 0.07 | exit: time, "held 2.0 trading hours" (1 of 2 lots) |
| 64 | 13:59:48.585 | sell | 352.5P | 1 | 0.71 | 0.72 | 0.07 | exit: time, "held 2.1 trading hours" (2nd lot, follow-up order 113s later) |
| 65 | 15:40:07.367 | sell | 355P | 1 | 1.03 | 1.08 | 0.07 | exit: session_end, "20 min to close" |

Source: `fill` joined to `option_contract` and `order_events.payload_json` (the
`filled` event, one per order_id). Every buy limit is ≥ its fill (all 12 fills
are limit orders that never crossed their own limit against the trader —
confirmed below).

## 2. Limit-minus-fill residual, buys vs sells, mean and median

Computed by re-running the repo's own `fill_residuals()` / `residual_summary()`
(`src/tbot/storage/trades.py`) against the 12 Friday rows, then independently
recomputing mean/median from the raw `limit_price`/`price` columns as a
cross-check (both agree to the cent).

Sign convention (verified against `residual_of()`, `trades.py:216-217`):
`buy: limit - fill`, `sell: fill - limit`. Positive = fill was **better** than
the limit. All 12 Friday fills are non-negative (11 favourable, 1 exactly at the
limit — fill 58, the anomalous one — 0 adverse). **No fill crossed its own limit
the wrong way.**

| | n | sum ($) | mean ($) | median ($) |
|---|---|---|---|---|
| Buys | 6 | 65.00 | 10.83 | 11.50 |
| Sells | 6 | 61.00 | 10.17 | 8.50 |
| All 12 | 12 | 126.00 | 10.50 | 10.50 |

(Multiplier 100/contract, qty 1 throughout, so $ = price-units residual × 100.)

## 3. Realised P&L per round trip (FIFO), gross and net — matched to the cent

All three contracts (114, 121, 126) opened and closed to flat within the day
(3 buys + 3 sells on 114; 2+2 on 121; 1+1 on 126), so every Friday fill pairs
into a complete round trip. I FIFO-matched by hand from raw `fill.qty`/`price`
(oldest open lot closes first) and it agrees exactly, fill-for-fill, with
`/api/closed`'s FIFO pairing (which reads `load_round_trips`):

| symbol | opened | closed | gross $ | fees $ | net $ |
|---|---|---|---|---|---|
| 355P | 13:46:48.629 | 15:40:07.367 | +6.00 | 0.12 | +5.88 |
| 352.5P (2nd) | 11:58:27.766 | 13:59:48.585 | -11.00 | 0.12 | -11.12 |
| 352.5P (1st) | 11:56:07.849 | 13:57:55.234 | -14.00 | 0.12 | -14.12 |
| 350P (3rd) | 11:33:19.927 | 12:32:33.078 | -5.00 | 0.12 | -5.12 |
| 350P (2nd) | 10:31:09.629 | 12:31:26.837 | -29.00 | 0.12 | -29.12 |
| 350P (1st) | 09:56:03.288 | 10:15:00.475 | +50.00 | 0.12 | +49.88 |
| **Total** | | | **-3.00** | **0.72** | **-3.72** |

**Compared to `/api/closed`** (`GET /api/closed`, default `limit=20`, newest
first): exact match on all 6 rows — symbol, opened_at, closed_at, `realised`,
`fees`, to the cent. (`/api/closed`'s default `limit=20` — `src/tbot/web/api.py:4336`
— returns fewer rows than the account's all-time round-trip count, 20 vs. the
30 webull + 1 simulated `/api/pnl` reports all-time; that is the `limit`
parameter, not a data gap, and it does not affect Friday, whose 6 trips are the
6 most recent in the whole ledger.)

**Compared to `/api/pnl`**: there is no per-day breakday endpoint (`today` is
now Sunday with 0 trades; only `week` and `all_time` exist). I summed all 18
`week` round trips from `/api/closed` (week_starts 2026-09-21) independently:
gross **-171.00**, fees **2.1606**, net **-173.1606** — matches `/api/pnl`'s
`week` block (`gross:-171.0, fees:2.1606, net:-173.16`) exactly, and Friday's
6 trips are correctly included inside that 18 with no double-count or omission
(verified by filtering `/api/closed` on `closed_at` date).

**Compared to `/api/account`**: `realised_pnl` (-66.00) and `fees_paid`
(3.2099) are all-time-since-inception, not day-specific, so there is no
single field to match Friday against directly; it is internally consistent
with `/api/pnl`'s `all_time.book_total` (gross -66, fees 3.2099, net -69.21),
which itself is `webull` (30 trips, gross -1.00) plus `simulator` (1 trip,
gross -65.00, held apart because "the venue was its own counterparty"). No
discrepancy found anywhere; every number reconciles to the cent.

## 4. Book age at decision time

Two different "ages" exist in this system and they must not be conflated:

**(a) The options-chain book that prices the limit is delayed by 900 seconds
(15 min) *by design*, not merely as observed drift.** Source:
`src/tbot/compute/marketview.py:650` — `entry_limit`'s own docstring: *"The buy
limit for one candidate, corrected for a book 900 seconds old."* And
`src/tbot/risk/exits.py:1672` — `exit_limit`'s docstring: *"the bid printed in
a book this repository has measured at 900 seconds old, four ways."* This
matches `/api/health`'s live `cboe_delayed` row (`expected_gap_s: 900`,
`critical: true`) and the log: `cdn-api.cboe.com/.../delayed_quotes/options/
TSLA.json` is polled every ~15 minutes all day 2026-09-25 (grep on the log,
e.g. lines 547774-548424). `settle_fill_touch` (`trades.py:1271-1475`)
confirms the mechanism used to reconstruct the *true* contemporaneous quote:
it reads `assumed_delay_s` (900 for cboe_delayed) off the recorded book file
itself and computes `quoted_at = snapshot_ts - assumed_delay_s`.

For every buy this maps to **`limit_basis`** in `order_events.payload_json.meta`
— all 6 opening_drive buys show `"limit_basis": "recorded", "limit_shift": 0.0"`,
meaning `entry_limit` used the raw 900-second-old recorded ask **unmodified**
(no upward correction fired; `entry_limit` only ever raises the limit, never
lowers it, per `marketview.py:657-676`). So on Friday, 100% of the entry-side
gap between limit and fill traces to the *raw* staleness of the recorded book,
not to a deliberate correction/pessimism buffer riding on top of it. Exits
carry no equivalent `limit_basis` field in their meta (only `exit`, `reason`,
`detail`), but `exit_limit`'s code is symmetric by construction: it takes
`round_to_tick(bid, "down")` off the same 900-second-old book, worse-of against
any correction (`exits.py:1696-1707`), never better.

**(b) The underlying-stock "drive" signal that *triggers* an opening_drive
entry is fresher, measured per-decision, and logged directly in the
rationale/headline** (this is a different feed from the options chain):

| fill | headline (order_events meta) |
|---|---|
| 54 | "opening drive -2.44% ... clears +/-0.30% on a bar 5.8 minutes old" |
| 56 | "... bar 6.0 minutes old" |
| 57 | "... bar 3.2 minutes old" |
| 58 | "... bar 6.2 minutes old" |
| 59 | "... bar 3.3 minutes old" |
| 62 | "... bar 6.7 minutes old" |

So the *signal* that fires the trade is 3-7 minutes old; the *options price*
used to set the limit for that same trade is up to ~15 minutes old by
construction. These are two different clocks and the gap between them is
exactly what §5 quantifies.

**No persisted per-cycle freshness history exists for Friday to query
directly.** `source_health_event` (the transition log) has 1,124 rows total
across its whole life but **zero** for `cboe_delayed` or `nasdaq_chain` on
2026-09-25 — because those sources stayed `healthy` all day and this table
only logs status *transitions*, not every cycle's reading. `/api/freshness`
only exposes the *current* (now, Sunday) state, not history. The closest thing
to a per-fill book-age measurement that *is* persisted is the `touch_*` family
on the `fill` row itself (see §5), which is reconstructed after the fact from
the recorded option-book parquet files, not read live at decision time.

One directly-logged confirmation of the mechanism, at the exact cycle that
produced fill 54 (`logs/tbot.err.log:561251-561253`, 09:56:05 ET):
`"marks not corrected this cycle: 0 of 1 held contracts are priced on the
measured correction; 1 on a recorded mid -- TSLA260930P00350000: there is no
live underlying price to correct towards"` — the bot's own words, same cycle,
confirming pricing off the recorded (stale) mid because no live correction was
available. The same cycle line (`561254`, `09:55:50 L3 news 516/325 chain 5142
cand 1 ORDERS 1 @webull errors 2`) matches the `decision` row's
`capability_level='L3'` for fill 54 exactly.

## 5. How much of the day's apparent "improvement" is the delayed book, not real edge

**This is an execution-quality decomposition, not a restatement of realised
P&L** — round-trip P&L (§3) nets an entry leg's price against an exit leg's
price; the limit/touch residuals below compare each *individual* fill only to
its own resting limit and to the true market at that instant. They answer a
different, narrower question than §3, and I keep them separate rather than
implying $126 or $123 "is" part of the -$3.00 gross figure.

**(a) Limit-vs-fill ($126.00 total, §2) is what the bot's own dashboard
(`/api/webull`'s `slippage` block) would call "price improvement."** The code
itself already warns against reading it that way — `_slippage_sentence()`
(`src/tbot/web/api.py:3413-3419`): *"This is NOT slippage: exit_limit offers
the worse of the printed and the corrected bid and entry_limit takes the
higher of the recorded and the corrected ask, so the limit sits away from the
touch on purpose. Limit-minus-fill says where this code put the limit; only
the touch ... says what the venue gave us."*

**(b) Touch-vs-fill is the correction.** `touch_price`/`touch_residual` on
each `fill` row reconstruct the *true* contemporaneous NBBO (ask for a buy,
bid for a sell) by matching the fill's instant against the recorded book's own
declared `assumed_delay_s` offset (`settle_fill_touch`, `trades.py:1405-1450`).
All 12 Friday fills are covered (`touch_source: cboe_delayed` for all 12,
`touch_known: 12`, `touch_unasked/uncovered: 0`).

| | n | sum ($) | mean ($) | median ($) |
|---|---|---|---|---|
| Buys, touch | 6 | 4.00 | 0.67 | 0.00 |
| Sells, touch | 6 | -1.00 | -0.17 | 0.00 |
| All 12, touch | 12 | **3.00** | 0.25 | 0.00 |

**Result: $126.00 of apparent limit-vs-fill improvement, only $3.00 (2.4%) of
it survives against the true contemporaneous touch.** $123.00 (97.6%) is
explained by the gap between the resting limit and the true market at fill
time — i.e., by the recorded book being stale when the limit was set, exactly
as §4(a) documents structurally (`limit_basis="recorded"`, no correction
fired). Per-fill:

| fill | side | limit-vs-fill $ | touch-vs-fill $ | gap ($, = staleness-attributable) | touch_gap_s |
|---|---|---|---|---|---|
| 54 | buy | 25.00 | 4.00 | 21.00 | 28.7 |
| 55 | sell | 22.00 | -1.00 | 23.00 | -1.5 |
| 56 | buy | 9.00 | 0.00 | 9.00 | -9.6 |
| 57 | buy | 14.00 | 1.00 | 13.00 | -17.9 |
| 58 | buy | 0.00 | 0.00 | 0.00 | 1.2 |
| 59 | buy | 16.00 | 0.00 | 16.00 | -18.8 |
| 60 | sell | 12.00 | 0.00 | 12.00 | -15.8 |
| 61 | sell | 17.00 | 0.00 | 17.00 | -22.1 |
| 62 | buy | 1.00 | -1.00 | 2.00 | 24.4 |
| 63 | sell | 4.00 | 0.00 | 4.00 | 17.8 |
| 64 | sell | 1.00 | 1.00 | 0.00 | 25.4 |
| 65 | sell | 5.00 | -1.00 | 6.00 | 9.6 |
| **Total** | | **126.00** | **3.00** | **123.00** | |

(`touch_gap_s` is small throughout — under 30s — meaning the touch match is a
precise reconstruction of the market at each fill's own instant, not a loose
approximation; the residual against it is a tight measurement.)

**Reading this correctly:** Webull filled these 12 orders essentially at the
real market (net +$3.00, statistically indistinguishable from zero/tick
noise across 12 fills) — consistent with the code's own stated model
(`/api/freshness.fill_basis`, live: *"webull prices the fill and the simulator
is not in the path ... a fill here is the venue's own price"*). The $126 figure
some dashboard consumer might read as "the desk captured $126 of edge on
fills" is not that; it is a measurement of how far the *reference the bot
itself chose to rest limits at* (a ~15-minute-old book, unmodified) sat from
the real market, and the account did **not** in fact make $123 more than the
$3 the venue actually gave it, because the entry/exit price legs used to
compute realised P&L (§3) are the fill prices, not the limits. This is an
execution-quality/interpretation caveat, not a claim that cash moved the wrong
way.

**All-time context (not Friday-specific, for scale):** the *live* `/api/webull`
`slippage` block (fetched 2026-09-27, all 65 fills ever recorded) shows the
same pattern at 5x the population: limit-vs-fill $970.00 total vs. touch-vs-fill
-$15.00 total (60 of 65 fills covered by the recorded book) — i.e. ~101.5% of
the all-time "improvement" figure evaporates against the true touch. A code
comment at `trades.py:186-190` cites an earlier, smaller snapshot of the same
measurement (+$405 touch vs +$729 limit over 28 fills) — that number is stale
(written before more fills accrued) and I did not use it as evidence; I only
recomputed live.

## 6. Anomaly found: one buy has no matching `decision` row

`decision` table: 65 rows total, **every one `action='buy'`** — exits never
get a `decision` row (they are risk-engine rules — target/time/session_end —
not opening_drive strategy output; consistent with `order_events.meta` for
exits carrying no `confidence`/`headline`/`greeks` fields, only `exit`,
`reason`, `detail`).

For Friday's 6 buys, 5 have a matching `decision` row whose `as_of` equals the
`order_events.occurred_at` of that order's `filled` event to the microsecond
(verified exactly, e.g. fill 54: both `2026-09-25T13:55:50.960881+00:00`).
**Fill 58 does not.** I searched the whole `decision` table (all-time, not
just Friday) for `contract_id=121` and separately for `limit_price=0.87`:
zero rows either way. Yet `order_events.payload_json.meta` for fill 58's order
carries the full opening_drive payload (confidence 0.55, `limit_basis:
"recorded"`, greeks, drive%, headline) — the same shape as the other 5 — so a
decision was clearly computed and acted on; it was just never written to the
`decision` table.

Distinguishing fact: for fill 58, `order_events.occurred_at` (15:26:09.639093
ET-as-UTC... `2026-09-25T15:26:09.639093+00:00` = 11:26:09.639 ET) is **~30
minutes before** `fill.filled_at` (`2026-09-25T15:56:07.849000+00:00` =
11:56:07.849 ET). Every other Friday fill's `occurred_at` sits 4-13 **seconds**
before its `filled_at` (order placed, filled almost immediately). Fill 58's
order rested as a working limit order for ~30 minutes before it actually
filled — a real, order-of-magnitude outlier among Friday's 12.

**Plausible mechanism (not fully proven — flagged as a hypothesis, not a
confirmed root cause):** `record_decision` is called from exactly one site,
`Application._record_refusals` (`src/tbot/app.py:1473-1483`), and only
`for order in result.orders` — i.e. only for orders `Engine.tick` decides
belong to *this* cycle. `Engine.tick`'s own comment
(`src/tbot/engine.py:1534-1549`) documents a check,
`self._not_this_cycles_order(order)`, that exists specifically to keep an
order discovered on a *later* cycle (e.g. a resting order whose fill is only
confirmed on a subsequent poll) from being reported — and hence decision-
logged — a second time. I did not trace `_not_this_cycles_order`'s exact
condition far enough to confirm whether it is *this* gate, applied on the
*first* cycle (before any fill exists), that dropped fill 58's decision write,
or a different cause. What I did confirm: the order itself, its meta, its
fill, and its P&L are all correctly recorded everywhere else (`order_events`,
`fill`, `/api/closed`, `/api/account`) — this is a gap in the `decision` table
specifically, on the one Friday order whose fill did not complete within the
cycle it was placed.

**Severity: OPERATIONAL, not MONEY.** No cash or position moved the wrong
way — fill 58 executed exactly at its own limit (the day's one `at_limit`
fill) and is correctly reflected in every P&L total in this report. The harm
is to auditability/learning: anything that reads confidence-by-outcome or
capability-level-by-outcome from the `decision` table (CLAUDE.md §5, "nothing
adapts below its sample floor") would silently under-count this trade, and the
missing population is not random — it is specifically orders that rest past
one cycle, which may correlate with worse entry conditions (further from the
touch) than the ones that fill immediately. Regression-test candidate name in
the spirit of this repo's convention:
`test_a_decision_that_rests_past_one_cycle_still_gets_a_decision_row`.

## 7. Partial-fill splits (not a bug — matches documented behaviour)

Two of Friday's six exits were requested as a single 2-lot order and executed
as two separate order_ids / fills, seconds to minutes apart, at two different
prices:

- Contract 114 (350P): order `fe37c0f1...` (`meta.quantity=2`, limit 0.55)
  filled only 1 lot (fill 60, $0.67, 12:31:26.837 ET); the remaining lot was
  placed as a new order `e2f17af0...` (`meta.quantity=1`, limit 0.53) and
  filled 66 seconds later (fill 61, $0.70, 12:32:33.078 ET).
- Contract 121 (352.5P): order `4290ab68...` (`meta.quantity=2`, limit 0.69)
  filled only 1 lot (fill 63, $0.73, 13:57:55.234 ET); remainder placed as
  order `2cf276f2...` (`meta.quantity=1`, limit 0.71), filled 113 seconds
  later (fill 64, $0.72, 13:59:48.585 ET).

This matches CLAUDE.md §4's "the simulator is pessimistic by construction ...
produce partial fills" pattern at the **venue** (webull), not the simulator —
both fills of each pair are `venue='webull'`. FIFO round-trip attribution
(§3) treats each lot as its own leg against the correct FIFO-oldest open lot,
which is what `/api/closed` does too, and the two match exactly.

## 8. What I did not verify

- **Root cause of the fill-58 decision-row gap** (§6): named the two most
  likely call sites (`app.py:1473-1483`, `engine.py:1534-1549`) but did not
  step through `_not_this_cycles_order`'s exact branch logic against this
  specific order. UNVERIFIED beyond the observed facts (no row exists; the
  order rested 30 minutes; everything else about it is recorded correctly).
- **Whether anything downstream (calibrator, reflection, learning loop)
  actually reads the `decision` table's confidence/capability_level as a
  training signal.** I did not trace that consumer; I only confirmed the
  table's population gap. If nothing reads it, §6 is a pure audit-trail gap;
  if something does, it is a quiet undercount in a learning input. Not
  checked either way.
- **Whether `capability_level` L3 vs L4 (fills 54/56/57 vs 59/62) reflects a
  materially different confidence ceiling or degraded-mode behaviour that
  day.** I only read the raw values off the `decision` rows; I did not read
  the capability-ladder computation to interpret the L3→L4 transition.
- Robots.txt was not re-checked in this session (no new source was added;
  all sources used were already-configured ledger/API/log/source reads).
  No Webull order was placed, cancelled, amended or previewed; only `SELECT`
  reads against the read-only ledger connection and read-only GETs against
  the local API were performed. `.env` was not opened.
