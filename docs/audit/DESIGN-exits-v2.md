# DESIGN: Exits v2 (a resting stop-limit at Webull, a trailing stop that only rises, and a trend exit)

Architect's design, 2026-09-24 evening, against `base_tsla` at `20b69fe`. It contains no code and makes no commits.
Line numbers are from that tree. REST pass 2 and WB-4 are still merging, so the numbers will drift; the function names will not.
CLAUDE.md outranks this document. Section 10 lists where the operator's request presses against a rule.

**The design in one paragraph.** Every open lot has exactly one sell resting at Webull: a DAY `STOP_LOSS_LIMIT`. The existing protective path (engine.py:2764-3751, webull.py:1989-2557) is kept, and four defects in it are fixed. The stop only ever moves up. It moves by an atomic `replace` under the same client order id, and only on a price read from a fresh real-time quote. A trailing rule, off by default, sets how far the stop sits below the high: the distance scales with volatility, and the trail switches on only once it would lock in at least breakeven. A trend exit on closed TSLA 1-minute bars sells only positions that are in profit. It goes through the same release interlock as every other in-process exit. Nothing is armed until two things have happened. First, the live bot must pass a paper acceptance run: place, read back through two independent paths, replace, restart and re-adopt, cancel and confirm, re-place, then exit. Second, a replay of the recorded sessions must fail to reject the defaults. Every piece has its own switch, and every switch ships off.

---

## 0. Facts this design rests on

| # | fact | source |
|---|---|---|
| F1 | Live bot right now: `/api/protection` returns `armed:false`. `/api/freshness` shows a `cboe_delayed` book 924 s old, with `correction_available:false` and `underlying_last_is_realtime:false`. No positions are open. | MEASURED, read-only GET, 19:40 ET |
| F2 | Webull **sandbox** trading limits are **30/60 s per endpoint per app_key** for place, replace, cancel, open orders, order detail and order history. Production: place/replace/cancel 600/60 s; open orders and order detail **2/2 s**. A 429 rejects the request outright. Repeated 429s "may result in temporary IP-level blocking". | fetched today: developer.webull.com/apis/docs/rate-limits.md, "Orders — Trading/Query" |
| F3 | `client_order_id`: "Maximum length is 32 characters and **must be unique per account**." The existing protective id is fixed per position: sha256 of venue\|occ\|opened_at, with no counter (base.py:472-496). After a cancel, `_maintain_one` (engine.py:3375-3386) calls `protect` again under **the same id** (webull.py:2027,2097). Whether the venue rejects that reuse has **never been observed**. §1.2 removes the dependency. | fetched: reference/common-order-place.md; code read |
| F4 | `replace` addresses the order by `client_order_id`, and the id stays the same. For stop-limit orders, "only order_type, time_in_force, quantity, limit_price and stop_price can be modified; order_type only to LIMIT". That rule is published under the **futures** heading, so it is unstated for options. | fetched: reference/common-order-replace.md |
| F5 | Options reject OTO, OCO and OTOCO. The documented closing combo for take-profit and stop-loss uses `combo_type STOP_LOSS`, and that combo allows only `order_type STOP_LOSS`, which is a stop-**market**. This bot sends no market orders on options, because options under $0.25 have a median spread of 100% of mid. `TRAILING_STOP_LOSS`: "Options not supported"; the 9/21 probe got `417 invalid trailing_type`. | place doc; docs/SPEC-adaptive-resting-exit.md:38-45 |
| F6 | **The 9/21 deadlock.** At 11:40 ET three STOP_LOSS_LIMITs were sent; the venue reported each as `unknown` (logs/tbot.err.log:408308-408310). From 11:51 the log reads "exit held back … could not be confirmed withdrawn" for 3, then 4, … 22+ consecutive cycles (log:409398 onward). The totals were 244/198/129 blocked cycles and −$53 (docs/BUILD-STATUS.md:31, SPEC:105). Cause: the rows nest legs, so the parser could not read them back. The parser is now fixed (base.py:748-860, webull.py:3088). The only alarm was one log line per cycle. | log read |
| F7 | Recorded book partitions: 09-16, 17, 18, 21, 22 and 24. **There is no 09-23 partition.** 09-24 is `cboe_delayed` frozen since about 03:40 UTC (TRACKER #22), so it is a degraded day. 09-16 to 09-18 interleave `cboe_delayed` and `nasdaq_chain` snapshots. 09-21 and 09-22 are `cboe_delayed` only. | MEASURED, parquet footers |
| F8 | **Noise on the held-like universe.** Filter: `cboe_delayed` only, bids placed at `ingest_ts − data_age_s` as in option_book_replay.py:30-96, mid $0.40-2.50, abs(Δ) 0.20-0.60, DTE 1-10, spread ≤10%. Fall of the bid from its own running high: within **15 min**, p50 7.2% / 7.9%, p90 14.2% / 15.5%, p95 17.6% / 18.6%; within **30 min**, p90 19.2% / 21.3%, p95 22.2% / 26.7%. In units of σ_opt(h) = abs(Δ)·S·σ_1m·√h, the 15-min p95 is **1.46 / 1.52** and the 30-min p95 is 1.31 / 1.52. TSLA σ_1m was 0.000705 / 0.000551 (1-hour σ $2.05 / $1.61). The two figures in each pair are 9/21 and 9/22. The windows overlap, so the effective sample is **2 sessions: a sanity check, not a finding**. Sampling at a 60 s cadence misses dips inside the minute, so the true noise is larger. | MEASURED (scratch script, repo untouched) |
| F9 | Ledger fills on Webull by date: 9/15 1+1, 9/17 3+3, 9/18 8+8, 9/21 6 buys, 9/22 4 buys and 10 sells, 9/24 2+2. That is about 20 real round trips in the window, **below the floor of 30**. | MEASURED, ledger `mode=ro` |
| F10 | Measured exit leak (SPEC:138-153): the 4 TARGET exits left **+$42** on the table. The STOP exits left **+$290**, lost $194.48, and won 0 of 6. Those stops fired on a 900 s-old bid at the bottom of dips that had already reversed. The existing ratchet `max(entry, mark)·0.5` (engine.py:3053-3060) trails the **delayed** mark, which is exactly the phantom-high risk SPEC:165-171 names. | cited |
| F11 | exits.py measured and rejected two ideas for **firing** a stop: requiring the breach to persist N cycles (exits.py:56-73), and gating on freshness, which cost −$54,470 (exits.py:75-84). "Freshness may add an exit, never take one away." | cited |
| F12 | Sandbox 1-minute stock bars work through the multi-symbol path; the single-symbol path returns 404 (docs/audit/webull-data-capabilities.md, 17:03 UTC run). The engine has **no bar input** today; its callables are listed at engine.py:490-498. | cited; read |
| F13 | Venue calls on a list-read endpoint: `health` (webull.py:2609), `reconcile` (webull.py:2687), plus one `_read_open_rows` for each protective question (webull.py:2450). `_refresh_protection` reads once per position because reconcile does not hand its rows back (engine.py:2910-2918). | read |

---

## 1. Order model: exactly one resting sell per lot

### 1.1 The invariant

At every instant, each held lot has **at most one** sell at the venue, whether it is ours or anyone else's. The only permitted forms are:

- the protective `STOP_LOSS_LIMIT` (SELL_TO_CLOSE, DAY, the whole held quantity); **or**
- one in-process exit limit, sent by `submit`, which never returns while the order is still working (webull.py:1418).

Never both, never two of either. The venue will accept two resting sells on one lot (SPEC:42), so this invariant is enforced here and nowhere else. The existing interlock already asks both questions: the identity-keyed one (`_withdraw`, engine.py:3712) and the contract-keyed one that ignores ids (`resting_sell_on`, base.py:625; `_nothing_else_rests`, engine.py:3580). Both are kept.

### 1.2 Identity: a generation in the client order id (fixes F3)

`protective_client_order_id(venue, occ, opened_at, gen)`, base.py:472, keeps the same digest shape with `|g{gen}` appended. `gen` starts at 0 and advances by 1 on every **placement**. A replace does not advance it (F4: a replace keeps the id).

- **Write-ahead.** Before `place_order` is sent, the engine writes an `order_events` row (schema.sql:260-273):
  - `order_id` = the new client order id, `event_type='created'`;
  - payload `{"kind":"protective","occ","opened_at","gen","stop","limit","qty"}`;
  - `idempotency_key = protect|{venue}|{occ}|{opened_at}|g{gen}:created`.

  A crash between that write and the send only burns a generation number, so ids stay unique. The events 'accepted', 'replaced' (with the new stop, limit and high-water mark), 'cancel_requested', 'cancelled' and 'filled' follow the same key pattern.
- **Restart.** The next free generation is 1 + the highest `gen` recorded for (occ, opened_at). Adoption searches the open rows for any id in gen 0..n−1. `order_key_for` (trades.py:379) then resolves a stop that filled while the bot was down to a **known** key rather than `venue-fill|…` (engine.py:238-253).
- **Reader audit (G-D).** Every reader of `order_events` must skip `kind=protective`. The known readers are trades.py:379-430 and trades.py:781-830.

### 1.3 Prices and offsets

- **Base stop** = `avg_cost × (1 − ExitRules.stop_fraction)`: 0.50, the same rule the in-process STOP fires on (exits.py:196).
- **Limit** = `stop − max(0.10·stop, current spread, 1 tick)`, keeping `PROTECTIVE_LIMIT_SLIP_FRACTION` (engine.py:120-151, 3063-3069).
- **Rounding.** The stop rounds **up**, so it fires sooner; the limit rounds **down**, so it fills (webull.py:2327-2342, repricer.py:326-340). The limit is never above the stop (webull.py:2442).
- **Trailing on (§2).** The stop is `max(base, trail)`.
- **Never send a stop that is already marketable.** If the desired stop is ≥ `bid − 1 tick`, the venue is not asked. It is an exit: the in-process TRAIL fires this cycle.

### 1.4 Lifecycle

| event | action | confirmation (§1.6) | on failure |
|---|---|---|---|
| Entry fill, same cycle (`_arm_protection`, engine.py:3072) | write `created g0`, then place | order detail says WORKING **and** the next open-list read shows it | the reading is UNKNOWN: place nothing more; the in-process exits govern |
| Each cycle (`_maintain_protection`, engine.py:3228, **after** the exits, engine.py:1238-1265) | read the lot's state from this cycle's **single** open-list snapshot; ratchet if §2 says so | a replace is confirmed by order detail: same id, the new stop, WORKING | the stop stays where it was; the attempt is counted |
| Resting quantity ≠ held quantity | resting < held (after an add-on buy): replace the quantity **up to held**. Resting > held: replace **down** at once. Going down is allowed even under budget pressure because it reduces risk. | order detail | alarm `QTY MISMATCH` |
| In-process exit (default path E2, engine.py:2425) | release: cancel every generation of the lot that may be live, then confirm with **both** read paths, then `submit` the exit limit | as §1.5 | the exit waits; §1.6 deadlock bound |
| Exit unfilled and cancelled (`submit` never leaves one resting) | the same cycle's maintain step places **gen+1** at the current desired stop | as for entry | as for entry |
| Protective filled (seen in history, or detail says FILLED) | latch (webull.py:2553); nothing is placed under that id again; discovery books the fill under the protective key (§1.2) | — | — |
| Position closed by any route | release every live generation (engine.py:3271-3338) | both paths | retried every cycle; alarm |

### 1.5 Replace versus cancel-before-replace

- **Ratchet: replace only.** One id, one atomic server-side amend (webull.py:2120-2208). Cancel-then-place leaves the lot naked between the two calls and turns every ratchet into a chance to lose the stop. If acceptance step A4 shows replace **fails** for option stop-limits, the fallback is cancel, confirm, then place gen+1. That fallback runs at most once per 5 minutes per lot and only while the process is alive; during the gap the in-process STOP/TRAIL still covers the lot.
- **Exit: cancel before the sell, always.** The sequence is cancel, confirm gone, then submit (engine.py:3437-3523).
- **A cancel that is not confirmed** (the venue still reports WORKING or PENDING_CANCEL, or a read is UNKNOWN):
  - **no** sell of any kind is placed on that lot this cycle;
  - the old stop is assumed to be resting. It is still a protective order, so the lot is covered at the last confirmed level, never naked;
  - every known generation is asked to cancel again next cycle. Cancel is idempotent on a finished order;
  - it counts toward the deadlock bound in §1.6.
- **After a place, replace or cancel that timed out**, the state is UNKNOWN, which neither places nor cancels (base.py:288-294). The next cycle's read settles it.

### 1.6 Two read paths, and a bounded deadlock (the 9/21 lesson)

- **Path 1** is the open-order list, read **once per cycle** by `reconcile`. G-B exposes the rows as `last_open_rows()`, and every `protection_state(open_rows=…)` question in that cycle uses them (webull.py:2275-2308).
- **Path 2** is order detail by client order id (`get_order_detail`, webull.py:1612). It is a different endpoint, so it has its own rate bucket (F2), and a single-order row does not depend on parsing a list.
- **"The lot is clear"** requires both of these:
  - every live generation reports CANCELLED, FILLED or EXPIRED on path 2; **and**
  - `resting_sell_on` on a *fresh* path-1 read returns `False`. An unparseable row counts as a sell (base.py:645-648).
- **Any write** (place or replace) is preceded by that fresh path-1 read. Status and ratchet eligibility come from the cycle's single snapshot.
- **Bound.** After **3** consecutive cycles in which an exit is held back, or in which the two paths disagree:
  - `/api/protection` shows verdict **FAULT**, with a red banner that names the contract, every live id, and the remedy ("cancel it in the Webull app");
  - **entries are refused** (engine.py:1346 gate, recorded refusal `PROTECTION FAULT`);
  - the bot keeps retrying every cycle.

  On 9/21 the bot could not safely sell (two sells would leave a naked short) and did not say so loudly; this bound fixes the second half. The acceptance run (§4) exists to make the first half, rows it cannot read, unlikely before anything is armed.

### 1.7 Session end and expiry

- The stop is DAY and the venue expires it at 16:00, or at 13:00 on the calendar's early closes (market_calendar).
- `SESSION_END` fires at close − 20 min (exits.py:336). `EXPIRY` fires for contracts under the DTE floor at close − 30 min (exits.py:343, config.py:385). Both go through the §1.4 exit path.
- No ratchet is sent within `close_before_end_min + 5` minutes. The flatten will release the stop anyway, and skipping the ratchet saves budget.
- **If a lot is carried overnight** (the flatten was blocked): on the first cycle of the next session, gen+1 is placed at `max(base, last confirmed stop)`. If that level is ≥ the bid, TRAIL/STOP fires instead, as in §1.3.

### 1.8 Restart reconcile (before any decision; CLAUDE.md §6)

1. Replay the ledger (pure, no venue calls; see the test `test_replaying_the_protective_log_sent_an_order`). This restores the positions with their `opened_at` (portfolio.py:698,748) and, from the protective `order_events` rows, the generations, the last confirmed stop/limit/qty and the high-water mark.
2. The first reconcile is the gate (engine.py:1137-1162). For each held lot:
   - **(a)** exactly one WORKING protective under a known generation: **adopt it**. Set `_protected_since`. The resting stop is the venue's number. Place nothing.
   - **(b)** none resting, and both paths readable: place gen n.
   - **(c)** two or more sells on the lot: `TWO SELLS ON ONE LOT`, FAULT. Cancel every one of **our** generations except the highest stop, confirm, and never place. A foreign sell is alarmed, and exits wait.
   - **(d)** UNKNOWN: do nothing and retry.
   - **(e)** FILLED in history: discovery books it and the lot closes.
3. The high-water mark after a restart is `max(persisted HWM, first fresh sellable)`. The **resting stop is the ratchet's memory**, so a lost HWM can delay the next raise but can never lower the stop.

### 1.9 Disarm drains

If `protective_orders_enabled` is off and `order_events` shows a generation that may be live on a held or recently held lot, the engine cancels it by id and confirms. The adapter gains `cancel_protective(coid)`, which is allowed while disarmed because a cancel only reduces risk. Today the switch-off path only makes exits wait on an orphan (engine.py:3525-3578) and nothing ever withdraws it. Test: `test_turning_the_stop_off_left_a_sell_resting_at_the_venue`.

### 1.10 Venue call budget (sandbox 30/60 s per endpoint, F2; N ≤ 5 lots on paper, config.py:268; N = 1 in prod, config.py:979)

| endpoint | steady state per cycle | worst cycle (ratchet on every lot, one exit) |
|---|---|---|
| open orders | 2 (health + reconcile) | 2 + 1 crude check per write ≤ 2 + 2N |
| order detail | 0 | ≤ 2N + a few exit polls |
| replace | 0 | ≤ N/2 (§2.4: at most one per 120 s per lot) |
| cancel / place | 0 | ≤ N + entries/exits |

The adapter keeps a rolling 60 s count per endpoint (`_VenueBudget`), with the limits set per host (sandbox 30; production from F2).

- **Optional** calls (trail ratchets) are refused once an endpoint is ≥ 70% used.
- **Risk-reducing** calls (cancel, quantity-down, exit) are never refused for budget. A 429 on one of them becomes UNKNOWN, and the next cycle retries.
- The data reader's 60/60 s production limit (docs/audit/webull-api-terms.md) is a separate app key and a separate set of buckets.

---

## 2. Trailing stop (switch `exit_trailing_enabled`, off)

### 2.1 Basis

The trail is measured on the **option's sellable price** (the bid) from the live book. The stop is expressed in option dollars because that is the price the venue triggers on. The **distance** comes from the **underlying's** measured volatility (§2.2), because TSLA's real-time 1-minute tape is cleaner than a quote on a cheap option.

Trailing the underlying and converting through delta was rejected. The venue would still trigger on the option, so every delta, IV or theta error would become a gap between the intended stop and the real one.

### 2.2 Distance: volatility-scaled, with floors

```
σ_opt(h) = |Δ| · S · σ_1m · √h                 h = 15 min
σ_1m     = stdev of the last 30 closed, regular-session 1-min log returns of TSLA
           (realised_vol, volatility.py:330, de-annualised; overnight gap removed as
            bars.gap_adjusted does)
D        = max(k · σ_opt(15),  2 · spread,  0.10 · HWM)          k = 2.0
trail    = HWM − D, active only once HWM − D ≥ entry
           (it only ever locks in at least breakeven; the loss side stays with the
            base stop)
stop     = max(base, last confirmed stop, trail), rounded up to the tick
```

Why these numbers:

- **k = 2.0 at h = 15.** Measured (F8), the 15-min noise drawdown has its p95 at 1.46-1.52 σ_opt. So the trail sits beyond the p95 of the 15-minute noise windows seen on 9/21-22.
  - Over 30 minutes the same p95 is about 1.5 × √2 ≈ 2.1 σ_opt(15). A k = 2 trail is therefore still touched by noise in roughly 5-10% of 30-minute windows. That remaining whipsaw is exactly what the replay's whipsaw metric (§5) prices.
  - This is a design check on 2 sessions, not a fit.
- **A fixed-percent trail was rejected** because it ignores the day's volatility. On the same data a 15% trail is reached inside 30 minutes in about a quarter of windows (the 30-min p75 is 14.6% / 16.4%). On a busier day it would be reached far more often.
- **Activation at breakeven** keeps the change on the upside only. The measured leak (F10) was on the loss side, from stale stops. A trail active from entry would put a −20 to −25% stop on every lot, which over a 2-hour hold is mostly noise.
- **Worked example.** Entry $2.00, abs(Δ) 0.30, S $380, σ_1m 0.00063:
  - σ_opt(15) = $0.278, so D = $0.556;
  - the trail activates once the bid high reaches ≈ $2.56 (+28%);
  - a high of $2.90 with delta unchanged gives a stop of 2.90 − 0.556 = $2.344, rounded up to $2.35 (+17%). A rising delta widens D, so the real stop sits somewhat lower;
  - TARGET (+50%) still fires at $3.00.

### 2.3 Ratchet only up

- `stop_new > resting` is the only direction that can be sent. The adapter refuses a lower stop (webull.py:2181-2188), and so does the engine (engine.py:3414).
- **The high-water mark** moves only on the **lesser of the last two fresh sellables**, taken no more than 90 s apart. A bid that flashes for one cycle cannot pull the stop up. Exits.py rejected a persistence rule for *firing* stops (F11); raising a stop is the opposite direction, and this persistence rule applies only there.
- **Firing** (the in-process TRAIL, bid ≤ stop) uses whatever quote there is, stale or not, exactly as STOP does (F11).

### 2.4 Minimum step and budget

A replace is sent only if all of these hold:

- `stop_new − resting ≥ max(2 ticks, 0.25·D)`;
- at least **120 s** since this lot's last replace;
- `_VenueBudget` has room (§1.10).

A lot therefore ratchets at most once per 2 minutes and only when the stop moves by at least a quarter of the trail distance. For N = 5, that is ≤ 2.5 replaces a minute against the 30/60 s limit.

### 2.5 Stale or absent real-time quote: freeze, never loosen

The stop stays **exactly** where it is, with no raise and no lower, when any of the following is true. The reason is shown in the row (§4.3).

- the quote is unstamped, which is every Cboe row today (F1);
- `quoted_at` is older than **30 s** (`measured_age_s`, chain.py:341). 30 s is `MAX_PYTH_STAMP_AGE_S` (spot.py:197) and the real-time gate M1 in DESIGN-webull-primary-chain §7;
- the quote is one-sided or the spread is above `max_spread_fraction`;
- the vendor delta is absent. That is unknown, not 0 (DESIGN-webull §10 N2);
- σ_1m is unknown: fewer than 30 returns, or `BarSeries.missed_bars(now) ≥ 2` (bars.py:208);
- the protective state is not WORKING;
- the venue budget is short.

**Consequence.** On today's 900 s Cboe book the trail is frozen for the whole session by construction. It starts only when the Webull real-time book is winning **and** its per-row stamps are fresh. That is the SPEC:165-171 ordering ("live underlying → corrected mark → safe to trail"), enforced by measurement rather than by a label.

### 2.6 Parity

The rule is pure functions in `risk/exits.py`: `trail_distance`, `desired_stop`, and `should_exit(trail_stop=…)`, which adds `ExitReason.TRAIL` after STOP. The live engine, the Strategy Lab and `ExitLadder` (intraday_exit_replay.py:493) all call it. There is one copy, held to it by `test_the_lab_and_the_desk_trail_on_different_predicates`.

---

## 3. Trend exit (switch `exit_trend_mode` = `off` | `shadow` | `act`, default `off`)

### 3.1 Bars

- TSLA **1-minute** regular-session bars from the Webull data reader. G-E adds `stock_bars(symbol, count)` using the multi-symbol path (F12): one request a cycle, the reader's breaker, and never a sleep.
- The engine receives them through a new callable `fetch_bars`, beside `fetch_chain` (engine.py:495).
- Only `BarSeries.closed_only(now)` is used (bars.py:184). A bar stamped T is usable at T+60 s or later.
- The bars count as fresh only if `missed_bars(now) ≤ 1` (bars.py:208). Stale or absent bars mean **no trend verdict**. That only withholds this optional exit; every other exit is unaffected.

### 3.2 Rules

These are pre-registered, computed by code, and use closes only, so the replay can feed them from the recorded spot path. The **default is TR-DON(10)**; the replay can only reject it (§5).

- **TR-DON(N):** a call's adverse *edge* is `close[t] < min(close[t−N..t−1])`; a put's is `close[t] > max(close[t−N..t−1])`. The grid is N ∈ {5, 10, 15}.
- **TR-EMA(f,s):** the adverse edge is EMA_f crossing EMA_s against the position on bar t, with `bar_ts ≥ opened_at` so that a cross before entry is not read as a new signal. The grid is (5,20) and (9,21).

### 3.3 When it fires

`should_exit` gains `trend=TrendVerdict` and returns `ExitReason.TREND` when all three hold:

1. an adverse edge has occurred on a closed bar since `opened_at`;
2. the adverse **state** still holds on the newest closed bar (the close is still below the Donchian level, or EMA_f is still below EMA_s). An unfilled trend exit therefore persists, and it withdraws when the trend recovers, which is ExitLadder's re-decide semantics (intraday_exit_replay.py:534-600);
3. the position is **in profit net of its own sale**: `(sellable − avg_cost)·100·qty − exit fees > 0` (fees.py:278).

**Signal on the bar's close, action on the next bar.** The decision is taken on the first cycle at or after T+60 s. The exit limit is priced from that cycle's quote, never from the signal bar's close. The replay fills it on the next observation's bid.

**Profit-only, deliberately.** On the loss side the measured record is 0 wins in 6 stops, with +$290 left behind by stops that fired at the bottom of dips that reversed (F10). A trend loss-cut would be a second stop on the same noise. The loss-cut variant runs in the replay as an arm and in `shadow` mode as information; enabling it is an operator decision after at least 30 observations (§10, D2).

### 3.4 Precedence and interaction with the stop

The new order in `should_exit` (exits.py:600-799):

1. expired
2. UNPRICEABLE
3. DTE floor
4. SESSION_END
5. TARGET
6. STOP (base)
7. **TRAIL**
8. **TREND**
9. THETA
10. TIME and the hold extension (unchanged; it still uses SpotTrail, exits.py:476)

TREND is an in-process exit. It goes through the §1.4 release interlock like any other: while the cancel is not confirmed it waits, and the resting stop keeps covering the lot. In v2 it **never moves the venue stop**. The variant "tighten the stop to breakeven+ on a trend flip" (the operator's "keep the sell price near", SPEC:14-18) is a replay arm only.

### 3.5 Shadow before act

- `shadow` computes the verdict every cycle and writes each would-fire event to a new `exit_shadow` table. The natural key is (occ, opened_at, rule, bar_ts). The row resolves when the position closes, with the shadow P&L priced at the next observation's bid.
- `act` **refuses to arm** until there are at least **30 resolved** shadow rows, the sample floor (CLAUDE.md §5). The refusal is logged, and `/api/protection` shows the shadow count and the paired P&L difference.

---

## 4. Read-path proof before arming: the paper acceptance run

### 4.1 Conditions

- The run happens **inside the live bot** on Webull paper, so the code being tested is the adapter and engine that will run armed.
- Switches: `protective_orders_enabled=true` and `protective_acceptance_run=true`. Trailing, trend `act` and exit-by-amend stay off.
- It runs on the bot's next held lot. That lot is either organic, or one the operator buys by hand in the paper app: reconcile discovers it as a venue fill and manages it (§10, D1).
- Hours: 10:00-15:00 ET, not in the flatten window.
- Every step writes the raw venue rows, with the account id redacted, to `~/.trading-bot/protective_acceptance.json`, stamped with the git SHA and the sha256 of `broker/webull.py` + `broker/base.py`.
- **Checked on every read throughout the run:** open sells on the contract ≤ **1**; no UNKNOWN reading; no 429; endpoint counts inside budget.

### 4.2 Steps

| step | action | pass criterion |
|---|---|---|
| A0 | Preconditions | Sandbox endpoint (paper-only invariant, DESIGN-webull §11.1). The open-order list reads OK and is **empty** for 3 consecutive cycles. |
| A1 | Place gen0 base stop | Order detail and the next list read **both** show WORKING, and every field equals what was sent: id, STOP_LOSS_LIMIT, SELL, SELL_TO_CLOSE, stop and limit to the cent, qty = held, the contract. |
| A2 | Hold for 3 cycles | Identical readings each cycle. Exactly **1** place call for the lot. |
| A3 | Refuse a lower stop (request stop − 1 tick) | No replace call is counted, and the resting stop is unchanged. |
| A4 | Replace **up** by 1 tick (still ≥ 20% below the bid) | Same id, new stop, WORKING on both paths; still 1 sell. A failure here puts the ratchet on the §1.5 fallback, and trailing stays off until an operator decides. |
| A5 | **Restart** (blue-green) while the stop rests. The process stays down for **≥ 60 s**, during which the operator confirms the order in the Webull app (a human third read path). | The new process adopts the order: WORKING, same id and numbers, `_protected_since` restored, next generation = 1 restored from `order_events`, **0** place calls in its first 3 cycles. |
| A6 | Release: cancel, then confirm | Path 2 shows CANCELLED **and** path 1 shows no sell on the contract, both within 1 cycle. |
| A7 | **Id-reuse probe:** place again under **gen0's** id (safe, because nothing is resting) | Record whether the venue accepted or rejected it. If accepted, cancel and confirm it at once. This settles F3 empirically; v2 never relies on either answer. |
| A8 | Place gen1 | As A1. |
| A9 | Exit. E2: release gen1 → submit the exit limit. If the operator also enabled the probe, E1: replace gen1 to `order_type LIMIT` at `exit_limit` (F4; or to a stop ≥ market if the type change is refused). | The position is flat at the venue **and** in the book. No open orders remain. The ledger equals the venue's fills to the cent. No `venue-fill|…` key appears for our own orders. The run-wide maximum of open sells on the contract is 1. |

**PASS** latches the evidence file for that adapter hash. `exit_trailing_enabled` and `protective_exit_by_amend` **refuse to arm** without a PASS for the running hash (`test_the_trailing_stop_armed_without_a_read_back_proof`).

**Any failure** latches FAULT and does four things:

1. place and replace stop;
2. every generation this lot was given is cancelled by id and confirmed on both paths;
3. exits follow §1.6;
4. the FAIL is written with the raw rows.

A failed run is **not** retried automatically.

### 4.3 The "protection is working" signal

`/api/protection` (api.py:3180, 4780) gains a `verdict`, computed every cycle in the engine and published by `app.run_once` beside `protection_readings` (app.py:1225):

| verdict | meaning |
|---|---|
| OFF | switch off, and no generation that may be live |
| DRAINING | switch off, and a cancel is in progress (§1.9) |
| PROBATION | armed, and no acceptance PASS for this adapter hash |
| PROTECTED | every held lot has exactly one WORKING stop, path 1 and path 2 agree with what was last sent (± ½ tick), and the reading is at most 2 cycles old |
| DEGRADED | a lot has read UNKNOWN for ≤ 2 cycles, or the trail is frozen. It is still covered at the last confirmed level. |
| FAULT | a lot is naked (NONE for more than 1 cycle while armed), there are 2+ sells on a lot, the paths disagree, or §1.6 hit its bound. Entries are refused. |

- **Per-row fields:** gen, id, resting stop/limit/qty, desired stop, HWM, `trail_frozen_reason`, quote age, `read_paths_agree`, `replaces_60s` per endpoint, trend verdict and shadow count.
- The panel (index.html:494-503) shows the verdict chip, a red banner on FAULT with the remedy, and the acceptance status.
- A reading older than `_protection_max_age_s` (api.py:163) is shown as stale, never as PROTECTED.
- The page stays read-only (index.html:491).

---

## 5. Measurement before arming: the replay

- **Sessions.**
  - Main set: 09-21 and 09-22 (single source).
  - Also: 09-16, 09-17 and 09-18, **one source per session**. Use whichever source won most of the session's cycles in `chain_summary`; the rows of the other source are dropped, never merged (CLAUDE.md §2).
  - Excluded: 09-24, a degraded feed, frozen (F7). 09-23 has no partition; record it as a gap.
  - Clock: `ingest_ts − data_age_s` (option_book_replay.py:30-96).
- **Bars:** 1-minute closes built from the recorded `spot` on the same clock. A minute with no reading within 90 s is a missing bar, never filled forward. Provenance tier: `recorded`. If Webull's historical 1-minute bars are fetched for comparison, they are reported separately as `vendor-historical` and never blended.
- **Entries.**
  - **P1:** every real round trip in the ledger, about 20 (F9), through `option_book_replay.replay_round_trip` (option_book_replay.py:1075).
  - **P2:** neutral entries. Every contract that passes the hard constraints, entered every 15 minutes, as in intraday_exit_replay.py.
  - One `ExitLadder` (intraday_exit_replay.py:493) is extended with trail and trend state, and it is the only copy.
- **Arms**, all pre-registered in `docs/audit/EXITS-V2-REPLAY-PLAN.json` **before** the run:
  - B0: today's live ladder;
  - B0r: the existing `0.5·max(entry, mark)` ratchet;
  - V1(k), k ∈ {1.5, 2.0, 2.5, 3.0}, the default being 2.0;
  - V2: vol-scaled trail active from entry;
  - V3(p), a percent trail, p ∈ {0.15, 0.20, 0.25};
  - V1 without TARGET;
  - trend TR-DON(5/10/15) and TR-EMA(5,20)/(9,21), each profit-only and each also as loss-cut;
  - "trend tightens the stop instead of selling".
- **Fill model:** buy at the ask, sell at the bid. The decision is taken on one observation and filled on the next. The venue stop triggers when an observed bid ≤ stop and fills at min(limit, next bid). If the next bid < limit, it does not fill and becomes a resting limit. Sampling at 60 s misses dips inside the minute, which **understates** venue-stop triggers; this bias is stated with every number.
- **Metrics**, paired against B0 per position:
  - mean and median net P&L, with a session-clustered SE;
  - p05, p01 and the worst trip;
  - give-back = (HWM − exit)/(HWM − entry);
  - MFE capture;
  - whipsaw rate: exited, then within 30 min the bid came back to ≥ exit + D;
  - stop-outs;
  - hold time;
  - replaces per lot and the maximum in any 60 s (budget check);
  - frozen share;
  - a per-session table.
- **Decision rule, under the floor.** There are 2-5 sessions and about 20 real trips, which is below 30, so **no expectancy number is a finding**, and each is printed as `INSUFFICIENT (n=…)`. The replay may only **reject**. A default arm is rejected if:
  - its p05 or worst trip is worse than B0 in the majority of sessions; or
  - its budget peak is more than 50% of 30/60 s; or
  - its paired mean is below B0 by more than 1 clustered SE.

  If the default is rejected, the next **wider** pre-registered value is taken (k 2.5, then 3.0; N 15). Nothing is fitted.
- **Output:** `docs/audit/EXITS-V2-REPLAY.md`.
- **Live measurement after arming.**
  - **M-T:** for every venue-triggered stop, record bid, ask, last and `last_trade_time` at the trigger time, to learn which price Webull triggers on (engine.py:3043-3051 records this as unverified). Classify only after ≥ 30 triggers. Until then the in-process bid rule stays primary and the venue stop is the backstop.
  - **M-P:** paper fills are Webull's simulation. The acceptance run proves the API contract, not live execution quality.

---

## 6. Switches, rollback, arming order

| key (config.py DEFAULTS; `TBOT_*` override is automatic, config.py:972) | default | reaches | refuses to arm unless |
|---|---|---|---|
| `protective_orders_enabled` (exists, config.py:460) | False | `app.build` → adapter `_protective_enabled`; `Engine._protective_venue` (engine.py:2847) | — |
| `protective_acceptance_run` (new) | False | engine acceptance state machine (`ops/protection_acceptance.py`) | protective on, trailing/amend/trend-act off |
| `exit_trailing_enabled` (new) | False | `ExitRules.trailing` → `should_exit` and `_maintain_one` | acceptance PASS for the adapter hash; the venue part only if protective is on |
| `exit_trend_mode` (new: off / shadow / act) | "off" | `fetch_bars` wiring and `should_exit(trend=…)` | `act`: ≥ 30 resolved `exit_shadow` rows |
| `protective_exit_by_amend` (new; E1) | False | exit path in `_run_exits` | acceptance A9-E1 PASS |

The numeric parameters (k, h, floors, step, 120 s, 30 s, N) are `ExitRules` fields with stated defaults, not config keys: fewer knobs, and one definition shared by the lab, the replay and the desk.

**Rollback.** Set the key false and restart. Settings rows lose to an explicit environment value (log:388166).

- Trailing off: the stop stays where it is (it is never lowered) and stops ratcheting.
- Trend off: nothing rests, so there is nothing to undo.
- Protective off: the first cycle drains every live generation (§1.9).

**Arming order.**

1. Merge the groups (§7), one at a time.
2. Restart disarmed and confirm the book to the cent. The verdict reads OFF.
3. Run the Webull real-time gate (DESIGN-webull §7 M1-M5).
4. Run the acceptance (§4).
5. Arm protective (base stop only) for at least 30 clean protective lifecycles with 0 FAULT. Set trend to `shadow`.
6. Arm `exit_trailing_enabled`.
7. Set trend to `act` after 30 shadow rows.
8. E1, optional.

---

## 7. Build groups (file-disjoint; one owner per file; merge one at a time, full suite + ledger replay between)

| grp | owns | depends on | tests first (named after the mistake) |
|---|---|---|---|
| **G-A rules** | `src/tbot/risk/exits.py`, `tests/test_exits_v2_*.py` | — | `test_a_trailing_stop_was_lowered_on_a_stale_quote` · `test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book` · `test_a_one_cycle_bid_flash_pulled_the_stop_up` · `test_the_trail_sat_inside_the_spread` · `test_a_trail_was_sized_on_a_volatility_from_eleven_bars` · `test_an_unknown_delta_became_a_zero_width_trail` · `test_a_trail_armed_before_it_could_lock_in_breakeven` · `test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting` · `test_a_trend_exit_fired_on_a_bar_that_had_not_closed` · `test_a_trend_exit_sold_a_losing_position_as_a_loss_cut` · `test_a_cross_before_the_entry_was_read_as_a_new_trend_signal` · `test_a_stale_trail_quote_stopped_the_trail_exit_from_firing` (firing must not wait on freshness, F11) |
| **G-R replay** | `src/tbot/research/intraday_exit_replay.py`, `src/tbot/research/option_book_replay.py`, new `scripts/replay_exits_v2.py` | G-A | `test_the_replay_filled_a_trail_exit_on_the_bar_that_triggered_it` · `test_the_replay_ratcheted_on_a_quote_the_live_bot_would_have_called_stale` · `test_the_replay_blended_two_chain_sources_in_one_session` · `test_the_replay_filled_a_missing_minute_forward` · `test_the_lab_and_the_desk_trail_on_different_predicates` |
| **G-B adapter** | `src/tbot/broker/webull.py`, `src/tbot/broker/base.py` | — | `test_a_cancelled_protective_id_was_reused_and_the_venue_refused_it` · `test_two_resting_sells_on_one_lot_went_short` · `test_a_replace_was_confirmed_on_the_http_status_alone` · `test_the_open_order_list_was_read_once_per_position_per_cycle` · `test_a_trail_ratchet_spent_the_budget_an_exit_needed` · `test_a_restarted_process_could_not_find_its_own_second_generation_stop` · `test_the_two_read_paths_disagreed_and_the_lot_was_called_clear` · `test_a_disarmed_adapter_could_not_withdraw_its_own_stop` |
| **G-D storage** | `src/tbot/storage/schema.sql` (`exit_shadow`), `src/tbot/storage/trades.py` (protective event writer, `order_key_for`, reader skips) | — | `test_a_generation_was_written_after_the_place_it_named` · `test_the_protective_log_wrote_one_event_twice` · `test_a_protective_row_was_read_as_an_entry_limit` · `test_a_stop_that_filled_while_the_bot_was_down_was_booked_as_a_strangers_fill` |
| **G-E bars** | `src/tbot/data/webull_quotes.py` (`stock_bars`) | WB-4 merged (it owns this file now) | `test_a_forming_minute_bar_was_served_as_closed` · `test_the_bar_feed_went_quiet_and_the_trend_kept_voting` · `test_the_single_symbol_bar_path_404_was_read_as_no_bars` |
| **G-C engine** | `src/tbot/engine.py`, new `src/tbot/ops/protection_acceptance.py` | G-A, G-B, G-D | `test_an_unconfirmed_cancel_was_followed_by_a_place` · `test_the_exit_waited_on_the_stop_for_four_hours_without_an_alarm` · `test_turning_the_stop_off_left_a_sell_resting_at_the_venue` · `test_a_ratchet_raced_the_exit_on_the_same_cycle` · `test_the_trailing_stop_armed_without_a_read_back_proof` · `test_trend_act_mode_armed_below_the_sample_floor` · `test_replaying_the_protective_log_sent_an_order` · `test_a_protection_fault_let_a_new_position_open_unprotected` · `test_a_quantity_mismatch_was_left_resting_above_the_held_size` · `test_a_failed_acceptance_step_retried_itself` |
| **G-F wiring** | `src/tbot/app.py`, `src/tbot/config.py` | G-C, G-E; WB-4 and REST pass 2 merged | `test_the_trail_switch_reached_nothing` · `test_the_bars_were_fetched_but_never_handed_to_the_engine` · `test_the_protection_verdict_was_computed_and_never_published` |
| **G-G dashboard** | `src/tbot/web/api.py`, `src/tbot/web/static/index.html` | G-F | `test_the_protection_verdict_had_no_reader_in_the_page` · `test_a_stale_protection_reading_rendered_as_protected` · `test_the_protection_panel_grew_a_button` |

**Sequence.**

1. G-A.
2. Then G-R (the replay report decides the defaults), running in parallel with G-B, G-D and G-E.
3. Then G-C.
4. Then G-F.
5. Then G-G.

Each group gets an adversarial reviewer. A verifier then reinstates every defect and confirms that the named test fails.

---

## 8. Upstream and downstream (CLAUDE.md "four things")

| value | writer, and the cycle it runs on | reader, and where it is visible | across a restart | venue |
|---|---|---|---|---|
| protective gen / id | `_place_protection` write-ahead, each placement | `_refresh_protection`, adoption; `/api/protection` rows | rebuilt from `order_events` | venue is part of the id |
| resting stop, limit, qty | venue, read by reconcile every cycle | `_maintain_one`, verdict; panel | re-read (the venue is authoritative) | `Protection.venue` |
| HWM, desired stop, freeze reason | `_maintain_one`, every cycle while trailing | in-process TRAIL; panel row | the HWM is persisted in 'replaced' payloads; otherwise the resting stop | per lot |
| 1-min bars | `fetch_bars` (app → engine), every cycle | `should_exit(trend)`; panel trend column | refetched; bars since the open come from the vendor | data key, not trading |
| trend shadow rows | engine, each bar that would fire | act-mode floor gate; panel count | the `exit_shadow` table (disk first, mirrored) | per venue in the key |
| verdict | engine, end of the maintain stage | `/api/protection`, banner, entry gate | UNKNOWN until the first reconcile | per venue |
| acceptance evidence | `ops/protection_acceptance.py` | the arming gates; panel | a file on disk, keyed by adapter hash | venue named in the file |

---

## 9. What is NOT verified (stated rather than assumed)

- Whether Webull paper supports `replace` on option stop-limits. Acceptance A4 answers it.
- Whether it enforces id uniqueness after a cancel. A7 answers it; v2 does not depend on the answer.
- Whether a stop-limit can be changed to LIMIT, or can take a stop at or above the market. A9-E1 answers it.
- **Which price the venue triggers an option stop on** (M-T, which needs ≥ 30 triggers).
- Whether paper Webull executes an orphaned second SELL_TO_CLOSE as a short, or rejects it. v2 never tests this, because two sells are never sent.
- The production real-time option quote age and the meaning of `quote_time` on illiquid rows (DESIGN-webull §7 M1/M2).
- The noise figures (F8) come from 2 quiet sessions sampled every 60 s. They understate the noise inside each minute.

---

## 10. Needs the operator's decision

- **D1. Acceptance lot.** Waiting for an organic position may take days, since trading is at L2 while Cboe is frozen. Buying one cheap in-band contract by hand in the paper app starts the run on demand. Recommendation: the operator buys 1 lot in the paper app.
- **D2. Trend exit as a loss cut.** The operator's words ("depending on the trend going up or down, sell") include one. The evidence (F10) is against it. Recommendation: profit-only in `act`, the loss-cut in `shadow`, and revisit at 30 rows.
- **D3. Uncapped upside.** SPEC:128-133 asks for "no ceiling", but TARGET (+50%) is kept by default because it measured as no leak (+$42 left in 4 exits). Recommendation: keep TARGET; decide on replay arm "V1 without TARGET" once ≥ 30 trailing lifecycles exist.
- **D4. FAULT refuses entries.** This is a trading-path change. Recommendation: yes, because with the switch on, the operator has asked that every position carry a stop at the venue.
- **D5. Replace rather than cancel-before-replace for the ratchet.** The brief asked for cancel-before-replace sequencing. This design ratchets by atomic replace, because cancel-before-replace leaves the lot naked on every ratchet, and keeps cancel-first only for exits and as the fallback in §1.5. Recommendation: as designed.

## Decisions taken (design owner, 2026-09-24 night — operator: "don't ask, decide")
- **D1** Acceptance run starts on the bot's NEXT NATURAL paper entry — no hand-placed orders; only the bot sends orders.
- **D2** Trend exit: profit-taking only, `shadow` first; `act` after 30 resolved shadow observations. Loss-cut use is a later decision on evidence.
- **D3** Keep the +50% target until measured evidence says otherwise (J5.7 friction re-derivation is the vehicle).
- **D4** FAULT blocks new entries (no new position while any resting stop cannot be read back).
- **D5** Trailing moves by atomic `replace` IF acceptance step A4 proves paper Webull supports it; otherwise cancel → confirm → place.
- **Latent defect (fix before re-arming protective orders):** client_order_id reused on re-place after cancel (engine.py:3375 → webull.py:2097)
  vs Webull's "must be unique per account" — append a generation suffix recorded in order_events before send; test
  `test_a_replaced_stop_reused_its_client_order_id`.
