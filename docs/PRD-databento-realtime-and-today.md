# PRD — Real-time from Databento, and what can be fixed **today, right now**

**Written 2026-09-19, against HEAD `ec448a9` on `base_tsla`.**
Every figure below is either re-measured in this session or labelled as not.
**Money spent producing this document: $0.0000.** Only `DatabentoClient.free()`
was used (`metadata.get_cost`, `metadata.get_dataset_range`), which structurally
refuses any billable endpoint. `TBOT_ALLOW_DATABENTO` was never set and
`billable()` was never called. The ledger is unchanged: **6 settled requests,
$1.9564 spent, $98.0436 remaining** against a configured guard of $100.00.

## 0. How to read the labels

| label | means |
|---|---|
| **MEASURED** | I ran it in this session and am quoting the output |
| **MEASURED (prior)** | measured earlier by this project, re-read from the artefact, not re-run today |
| **DOCUMENTED** | quoted from a primary source (a vendor page, an exchange PDF, the code) |
| **UNVERIFIED** | believed, not established — named as such so nobody budgets on it |

No estimate in this document is presented as a measurement. Where a number is
an estimate it says "estimate" in the same sentence.

---

## 1. Can Databento give us real time, and what does it cost?

**$199.00 a month, and it will not make this bot trade.** Databento's OPRA
Standard plan is $199.00/month, billed monthly with no annual contract, and at
that tier the OPRA exchange licence fees are *included* rather than passed
through — the pricing page states "No license fees" on the Standard card and
"Up to 2 devices / License fees included" in its comparison table
(**DOCUMENTED**). That price holds only for a **personal-use, non-professional**
subscriber on at most 2 devices; commercial use requires OPRA **Plus at
$1,500/month on an annual contract**, and OPRA's own fee schedule prices
**Category 1 Non-Display Use at $2,000/month**, waived only in a calendar month
where the recipient is a single natural person, is not a broker-dealer, and
averages **no more than 390 listed-option orders per day** for its own account
(**DOCUMENTED**, OPRA Fee Schedule footnote 10). Usage-based (pay-per-message)
live OPRA was **discontinued 2025-06-03**, so there is no cheap metered taste of
it; the $125 grant *may* cover the first month — Databento's credits FAQ says
credits "can be used towards the cost of the first month of a subscription plan"
while its pricing blurb says historical only, a contradiction I am recording
rather than resolving, to be settled at checkout in the portal. Three further
things must be said before anyone budgets the $199. **(a)** This account cannot
receive live OPRA at all today: the live gateway accepts the CRAM digest — so
the key is valid — and answers *"A live data license is required to access
OPRA.PILLAR"* (**MEASURED (prior)**, 2026-09-17, recorded in
`src/tbot/data/databento.py`). **(b)** The repository cannot consume a live
stream even if entitled: there is no live gateway client, no CRAM handshake, no
DBN decoder, and the `databento` SDK is **not installed** (`find_spec('databento')
is None`, **MEASURED**) — the module speaks HTTP to `hist.databento.com` only.
**(c)** A feed swap alone does not deliver microsecond quotes to the decision:
`cycle_seconds` is 60 and `chain_poll_seconds` is 120 (`src/tbot/config.py:380-381`,
**MEASURED**), so quote age at decision time is set by the poll, not the wire.
Live OPRA behind the existing poll moves the staleness error from ~293% of the
spread to ~107% and leaves `compute/repricer.py` load-bearing; getting to
"no repricing needed" needs a streaming subscriber, which is a separate build.
**Databento historical is not a substitute:** `metadata.get_dataset_range` today
returns `end = 2026-09-19T00:00:00Z` (**MEASURED**) — publication is on a day
boundary, so the current session never exists.

**Verdict: real time from Databento is purchasable at $199/month plus
engineering, is not purchasable today without an entitlement and a client that
does not exist, and is not the constraint on this bot trading.**

---

## 2. The red board, with a verdict on each

Verdicts are mine, measured today; the "board says" column is
`docs/STATUS-BOARD.md` as of 2026-09-19 02:30 ET. **Five items moved.**

| # | red item | board says | **verdict now** | why it moved |
|---|---|---|---|---|
| 1 | Option bid/ask 15 min delayed | 🔑 Webull key, $0–2.99/mo | **FIXABLE WITH MONEY** — Webull unknown, Databento $199/mo + a client that does not exist | — |
| 2 | Chain age **ASSUMED** (`900.0`, `measured=False`) | 🛠️ $0 with the Webull free tier, "adapter built, not wired" | **↔ MOVED → FIXABLE WITH TIME (blocked on a vendor credential), with a $0 partial today** | the adapter *is* wired and armed (`TBOT_WEBULL_QUOTES=1`), but the data credentials return **HTTP 401 UNAUTHORIZED on both `api.webull.com` and `api.sandbox.webull.com`** (**MEASURED**, 16:48 ET). `age_is_measured` is still **0 on all 6,085** chain snapshots. It is not $0 and it is not today. |
| 3 | Greeks only 69% | 🛠️ $0 with the Webull free tier | **↔ MOVED → FIXABLE TODAY, $0, and it is not a data gap** | **MEASURED** on the live 2,293-contract book: whole-book gamma coverage **82.60%**, but inside the band the bot may actually buy (DTE ≤ 45, 0.02 ≤ \|delta\| ≤ 0.70, `config.py:857-858`) it is **533/533 = 100.00%**. The 73.2% the score uses is `gamma>0 AND open_interest>0` over the *whole* book. |
| 4 | Exit edge unproven (0.51σ) | 🛠️ Databento, "~448 trading days" | **↔ MOVED → FIXABLE TODAY, $0, for 11 of 13 round trips** | the bot's own `~/.trading-bot/parquet/option_book/` holds **373–376 two-sided RTH snapshots per traded contract-day** at a 60 s median cadence for 2026-09-17 and 09-18 (**MEASURED**). No purchase and no Databento loader is needed to replay those. |
| 5 | Open interest is T-1 | 🚫 nobody can fix | **CANNOT BE FIXED — confirmed** | OPRA disseminates open interest once, ~06:30 ET (Appendix C, **DOCUMENTED**). Measured today: OPRA.PILLAR `statistics` for TSLA.OPT prices **$0.000000 for the whole 13:30–20:00Z session** and $0.262651 over the full UTC day, with $0.057616 in the 10:30–10:35Z (06:30 ET) burst. Nothing arrives intraday, at any price. |
| 6 | GEX measures yesterday's positions | 🚫 nobody can fix | **CANNOT BE FIXED** (positions) — **but its provenance is FIXABLE TODAY** | the maths is live; `oi_asof` is pure clock arithmetic and is not persisted. See T9. |
| 7 | News never reaches the bar | ⏱️ needs a Tesla 8-K | **CANNOT BE FIXED WITH MONEY OR DATA** | live `/api/blockers`: binding factor **news**, capping term **corroboration 0.3**, best of **554** recorded clusters **0.334** (**MEASURED**). |
| 8 | Trade score ceiling | ⛔ stated | **CANNOT BE FIXED BY DATA — confirmed** | live now: news 0.137 × flow 0.95 × chart 1.05 × data 0.641 = **0.087** against a 0.40 bar; with data driven to a perfect 1.0 it is **0.136**, and with the best news ever recorded **0.333** (**MEASURED**). Data quality cannot move it. |
| 9 | Readiness gate reads P&L 6.8× too high | 🚨 found 2026-09-19 | **↔ MOVED → FIXABLE TODAY, $0, 3 hours** | still live: `/api/learning` says 16 / 37.5% / **+$711.95**, `/api/pnl` says 13 / 30.8% / **+$103.95** (**MEASURED**). I built and ran the corrected join; it reconciles **to the cent**. See T1. |
| — | Production REST 401 / MQTT `Invalid AppKey` | 🔑 needs a production key | **FIXABLE WITH MONEY** (vendor credential, price unknown) | unchanged. |
| — | Statistical significance | 🚫 only more trades | **FIXABLE WITH TIME — only** | unchanged, and nothing in this PRD changes it. |

### What moved, in one line each

1. **#2 got worse, not better.** The board files chain-age under "$0 with a
   service we already have". Measured today, the service returns 401. It is a
   vendor-credential blocker, not a weekend's work.
2. **#3 is not a data gap.** Greek coverage inside the tradeable band is
   already 100.00%; the metric is scored over contracts the risk engine forbids
   buying, and 35% of the reported shortfall is *open interest* wearing a
   greek's name.
3. **#4 no longer needs Databento to start.** The bot has been recording the
   per-contract book since 2026-09-16 19:10 UTC; 11 of 13 round trips are
   already replayable for $0.
4. **#9 is fully actionable today** and the fix is a join, not a schema change.
5. **#5 is confirmed unfixable** — and it is now confirmed by a free price
   probe, not by recall.

---

## 3. THE TODAY LIST

Ordered by value ÷ risk. Every item states how it was verified, and every item
carries the regression test that should fail the build rather than ask anyone to
remember. **Nothing in this list will make the bot trade more** — see §5.

**If you only do three: T1, T2, T3.** They are the same defect in three places,
they gate real money, and together they are ~7 hours at LOW risk.

---

### T1 — The readiness gate reads net P&L 6.8× too high, in the loosening direction

* **What is wrong.** `_readiness_view` builds its trade list from
  `state.learning_loop.reflections.resolved` and takes each trade's money from
  `outcome.realised_pnl`, which is the *contract's cumulative* realised figure,
  not that round trip's. Three lots of `TSLA260928C00390000` bought one minute
  apart each book the position's whole **+$241.00**.
* **File and line.** `src/tbot/web/api.py:1871` —
  `self.net = o.realised_pnl - (o.fees or 0.0)`. The line's own comment about
  fees-vs-friction is correct; the *source* is what is wrong.
* **How it was verified broken (MEASURED, this session).**
  * `/api/learning` → `trades 16, win_rate 0.375, net_after_costs 711.95,
    wilson_low 0.1848, breakeven 0.1491, margin +0.0357, trading_days 7`.
  * `/api/pnl` → `trades 13, wins 4, win_rate 0.3077, gross 105.0, fees 1.0493,
    net 103.95`. `load_round_trips()` agrees: 13 trips, **0 orphans**, net
    **103.95**.
  * `~/.trading-bot/lessons.json`: 16 resolved rows summing to **$714.00**, with
    `TSLA260928C00390000` appearing three times at **240.99999999999994** each.
* **The fix.** Keep the reflections as the *integrity filter* and take the
  *money* from the ledger. In `_readiness_view`:
  1. If `state.conn` is None, keep today's path verbatim and say so in `notes` —
     the gate must never blank.
  2. Otherwise `trips, _ = load_round_trips(state.conn)` and build
     `by_decision = {order_events.idempotency_key[trip.entry_order_id]: trip}`.
     **The join key already exists and needs no schema change**: `order_events`
     stores `idempotency_key` values that are byte-identical to the reflection
     `decision_id` (verified: `sim-892daa2b9952f3d2` →
     `entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0`).
  3. Leave the `usable_for_learning` / `costs_known` / impaired / provisional
     filters **exactly as they are**.
  4. Replace only three fields on `_T`: `net = trip.net`,
     `opened = trip.opened_on`, `won = trip.net > 0`.
  5. A priced reflection with **no** matching round trip is excluded and counted
     into a new `unledgered` field, naming the decision_ids. There are exactly
     three today (2026-09-09/10/11, +$126.66) and they are **real simulator
     trades from a ledger replaced on 2026-09-14** — they exist in
     `tbot.sqlite3.bak-pre-webull-20260914T033517` (**MEASURED**). Silently
     keeping them re-imports the bug; silently dropping them hides a ledger
     disagreement.
* **Measured result of the fix (I ran it).** `assess_readiness` over the joined
  trips returns: **13 trades, 4 trading days, win rate 30.77%, net $103.95,
  net after haircut $44.41, max drawdown 18.95%, wilson_low 12.68%, breakeven
  25.30%.** Two consequences, both worth stating plainly:
  * The **point-estimate margin improves**, as the board says it would:
    30.8% against a 25.30% breakeven is **+5.5 points**, versus the gate's
    current **+3.6**. (The board's independently computed +7.0 uses a 23.8%
    breakeven derived from average win and average loss; `assess_readiness`
    computes 25.30% internally. Both are better than +3.6 — the direction of the
    correction is not in dispute.)
  * The gate's **Wilson test flips from pass to fail**: a *third* failure
    appears, *"Wilson lower bound 12.7% does not clear the 25.3% breakeven win
    rate (point estimate 30.8%)"*. The gate today believes it passes that test.
    It does not.
* **Hours: 3. Value: HIGH. Risk: LOW** (read-only join, panel-local, no engine path).
* **Regression test.**
  `test_the_readiness_gate_and_the_pnl_panel_agree_to_the_cent` — build a ledger
  where one contract is bought three times before any lot is sold; assert
  `_readiness_view(...)["net_after_costs"] == pnl_summary(...)["all_time"]["net"]`,
  and assert an impaired reflection still excludes its round trip.

---

### T2 — The same inflated number gates a strategy path

* **What is wrong.** `calibrate` sums the same cumulative field.
  `~/.trading-bot/calibration.json` records
  `mean_reversion.net_after_costs = 710.17` against a true **$228.67**
  — 3.1×, again in the loosening direction. `calibrate` requires `net > 0` for a
  `positive` verdict; only `MIN_PATH_SAMPLE = 30` against `n=4` is holding it back.
* **File and line.** `src/tbot/learning/calibration.py:282` —
  `net = round(sum(r.outcome.realised_pnl - r.outcome.fees ...))`.
* **How it was verified broken (MEASURED).** `calibration.json` read directly:
  `mean_reversion {n: 4, wins: 3, net_after_costs: 710.17, verdict: insufficient,
  needs: 26}`. The ledger's four matching round trips total **+$228.67**.
* **The fix.** Apply the identical join. Keep every existing filter. A path whose
  reflections cannot *all* be joined to round trips reports
  `net_after_costs: None` and `verdict: "unproven"` — the module already handles
  `None` correctly and already refuses to act on it. **Unknown is not zero.**
* **Hours: 2. Value: HIGH. Risk: LOW.**
* **Regression test.**
  `test_three_lots_of_one_contract_do_not_book_the_position_three_times_in_calibration`.

---

### T3 — Three provenance tiers are summed into one headline

* **What is wrong.** CLAUDE.md §5: *"Data provenance travels with every result and
  tiers are never blended."* Both money panels blend.
  * The readiness gate's 16 "trades" contain **3 simulator round trips** from a
    ledger that was replaced on 2026-09-14, alongside webull trips.
  * `/api/pnl`'s headline **+$103.95** blends **1 simulator round trip
    (−$65.08)** with **12 webull round trips (+$169.03)** (**MEASURED**, by
    `RoundTrip.venue`).
  * Every fill in the pre-webull backup carries an order id prefixed `sim-`
    (**MEASURED**) — so the +$540 gross 2026-09-08 session that appears in
    *neither* artefact is also simulator, not a missing venue record.
* **File and line.** `src/tbot/web/api.py:1745-1915` (gate) and the `/api/pnl`
  summary path via `src/tbot/storage/roundtrips.py:422 pnl_summary`.
* **How it was verified broken (MEASURED).** `load_round_trips` grouped by venue:
  `simulator 1 trip / 0 wins / −65.08`, `webull 12 trips / 4 wins / +169.03`.
  Backup ledger `fill` rows for 09-08…09-11 all join to `sim-*` order ids.
* **The fix.** Report per tier and never add across tiers in a headline. Running
  `assess_readiness` on the **webull tier alone** gives **12 trades, 3 trading
  days, win rate 33.3%, net +$169.03, breakeven 19.5%, wilson_low 13.8%** —
  point-estimate margin **+13.8 points**, and the Wilson test still fails.
  That is the honest number the gate should judge live-money readiness on.
* **Hours: 2. Value: HIGH. Risk: LOW.**
* **Regression test.**
  `test_a_simulator_round_trip_is_never_added_to_a_venue_headline`.

---

### T4 — The multi-lot fix shipped, but no row on disk ever received it

* **What is wrong.** `_pool_shares` divides a contract's realised pool by the
  number of lots, with the denominator fixed when the lot is recorded. Every one
  of the 16 persisted entry records carries `pool_lots: None`
  (**MEASURED**: `Counter({'None': 16})`), so `int(entry.get("pool_lots", qty) or qty)`
  yields 1 and the share is 1.0. The fix is live and **inert on history**;
  resolved reflections are terminal and are never re-graded.
* **File and line.** `src/tbot/learning/loop.py:482` (the fallback),
  `:507` (where `pool_lots` is written), state in `~/.trading-bot/lessons.json`.
* **How it was verified broken (MEASURED).** JSON read: 16 entries, `pool_lots`
  None on all 16; three resolved rows at $241.00 each.
* **The fix.** Do T1 and T2 *first* — once the gate and the calibrator read money
  from the ledger, this stops gating anything. Then a one-off repair pass:
  back up `lessons.json` (the `.bak` rotation convention already exists in that
  directory), group entry records by `(occ, realised_at_entry)`, write
  `pool_lots`, and divide the affected resolved outcomes. Do **not** repair
  before T1: a hand-edited learning log with no ledger cross-check is how a 6.8×
  error survived in the first place.
* **Hours: 1.5. Value: MEDIUM-HIGH. Risk: LOW** (data edit; reversible from `.bak`).
* **Regression test.**
  `test_one_contracts_realised_pool_is_never_booked_twice` — fail the build if
  the summed resolved `realised_pnl` for any contract exceeds that contract's
  position pool.

---

### T5 — Replay the exits on data the bot already recorded, for $0

* **What is wrong.** The exit shape is the only thing earning money and it is
  unproven at 0.51σ. The board proposes buying Databento history to test it.
  **That purchase is not needed to start**: the bot has been writing its own
  per-contract book since 2026-09-16 19:10:53 UTC. A reader already exists
  (`load_option_book`, called from `src/tbot/learning/shadow.py:184`), and
  nothing drives `should_exit` from it.
* **How it was verified (MEASURED, this session).**
  `~/.trading-bot/parquet/option_book/` holds partitions `date=2026-09-16` …
  `2026-09-19`. For every contract-day the bot actually traded on 09-17 and
  09-18: **1,138–1,233 rows each, of which 373–376 are inside RTH, 100%
  two-sided**, median inter-snapshot gap **60.09 s**, p90 84–88 s, max 411–511 s.
  Columns include `bid, ask, mid, bid_size, ask_size, iv, delta, gamma, theta,
  vega, vega_known, source, spot, data_age_s, age_is_measured`. That covers
  **11 of the 13** round trips. The 09-14 and 09-15 trades predate the writer.
  `should_exit` (`src/tbot/risk/exits.py:548`) is a pure function, so the replay
  drives the **real** exit code rather than a copy.
* **The fix.** A reader over the parquet that feeds `should_exit` at the
  reconstructed poll phases with their real jitter. Four disciplines, all
  required:
  1. **Never fire on an intra-snapshot extreme the loop never observed.** Signals
     resolve at an observation point, fills at the next one (CLAUDE.md §5).
  2. **One source per snapshot.** The partition mixes `nasdaq_chain` and
     `cboe_delayed`; pick one per replayed snapshot and carry which.
  3. **Carry provenance and the 900 s assumed age** onto every replayed decision.
  4. **Report it as a diagnostic, not a P&L claim.** 11 round trips is below the
     30-observation floor; the correct output is "insufficient", with the
     distribution of what the exits would have done.
* **Hours: 8. Value: HIGH. Risk: MEDIUM** (easy to build something that flatters
  itself — the disciplines above are the guard).
* **Regression test.**
  `test_a_replayed_exit_never_fills_at_the_snapshot_that_triggered_it`.

---

### T6 — `greek_coverage` is scored over contracts the bot may not buy, and 35% of it is open interest

* **What is wrong.** `assess_data` computes
  `greeks = len(snap.usable_for_gex()) / total`, and `usable_for_gex` is
  `gamma > 0 AND open_interest > 0` over the **whole** book — including deep-ITM
  and >0.70-delta rows the option book structurally refuses. This is
  "rank only what you can buy" applied to scoring instead of ranking.
* **File and line.** `src/tbot/compute/confidence.py:233` and `:289`
  (`score = 0.35*freshness + 0.25*greeks + 0.20*quotable + 0.20*agreement`);
  `src/tbot/data/chain.py:705-711`.
* **How it was verified broken (MEASURED, live chain, this session).**
  2,293 contracts: `gamma>0` **82.60%**, `open_interest>0` **75.40%**, both
  **73.22%** — and `assess_data` returned `score 0.641, greek_coverage 0.732,
  quotable_share 1.0, staleness_s 900.0, staleness_is_measured False,
  measured_age_contracts 0, greeks_from_overlay 0`. Restricted to the tradeable
  band (DTE ≤ 45, 0.02 ≤ |delta| ≤ 0.70): **533 contracts, gamma 533/533 =
  100.00%, gamma+OI 497/533 = 93.25%.**
* **The fix.** (a) Pass the band into `assess_data` and score coverage over it,
  keeping the whole-book figure as a separate reported field so nothing that
  reads the old value silently changes meaning. (b) Split the metric into
  `greek_coverage` (gamma alone) and `positionable_share` (open interest known
  and > 0) so the dashboard stops blaming the wrong input. `usable_for_gex`
  stays as it is — GEX legitimately needs both.
* **Measured value.** Data quality **0.641 → 0.6911** on the band figure, or
  **→ 0.7080** on gamma alone. That is honesty and headroom. **It does not make
  the bot trade**: the binding factor is news at 0.137, and with data at a
  perfect 1.0 the score is 0.136 against a 0.40 bar.
* **Hours: 3. Value: MEDIUM. Risk: LOW.**
* **Regression test.**
  `test_an_unknown_open_interest_is_not_reported_as_a_missing_greek`.

---

### T7 — The volatility leg of every trade attribution reports a fabricated $0.00

* **What is wrong.** Three sites build the greeks dict handed to the learning
  loop and drop `vega_known`. `attribution` guards only on `None`, so a float
  `0.0` sails through and `vega_pnl = 0.0 × (iv_out − iv_in) × 100 × mult`
  = exactly $0.00 — indistinguishable from a measurement. That term selects
  `primary_cause` and writes the lesson the calibrator reads.
* **File and line.** `src/tbot/app.py:2051`, `src/tbot/app.py:2869`,
  `src/tbot/compute/signal_desk.py:323` (all `"vega": quote.vega, "iv": quote.iv`);
  consumed at `src/tbot/learning/loop.py:355` and guarded at
  `src/tbot/learning/attribution.py:146`.
* **How it was verified broken (MEASURED).** Both chain parsers hard-write
  `vega=0.0, vega_known=False` (`src/tbot/data/nasdaq_chain.py:255`,
  `src/tbot/data/yahoo_chain.py:120-121`), and `nasdaq_chain` supplies **5,344 of
  6,085** chain snapshots. The `vega_known` flag exists for exactly this
  distinction and is discarded one call later.
* **The fix.** Write `"vega": quote.vega if quote.vega_known else None` at all
  three sites. `attribution.py:146` already handles `None` correctly and will
  report the leg as unmeasured.
* **Hours: 1. Value: HIGH (per hour). Risk: LOW.**
* **Regression test.**
  `test_the_volatility_leg_is_unmeasured_when_nobody_computed_vega` — assert a
  `nasdaq_chain` quote yields `vega_pnl is None`, not `0.0`.

---

### T8 — An unknown gamma is rendered to the dashboard as `$0`

* **What is wrong.** `contracts.py` substitutes `0.0` when the vendor gamma is
  missing, and the page prints it as a real GEX value. `contract_gex` already
  returns `None` rather than `0.0` for precisely this reason; the caller throws
  that away.
* **File and line.** `src/tbot/compute/contracts.py:127` —
  `gex=contract_gex(q, spot) if q.gamma > 0 else 0.0`.
* **How it was verified broken (MEASURED).** Live book: 17.40% of 2,293
  contracts have `gamma <= 0`, and each of those renders as `$0` rather than as
  unknown. **Unknown is not zero** (CLAUDE.md §2).
* **The fix.** `gex=contract_gex(q, spot, now=snap.snapshot_ts)`, make
  `ContractRow.gex` `float | None`, and render `None` as an em dash — which
  `index.html` already does for the adjacent `vol_oi` column.
* **Hours: 2. Value: MEDIUM. Risk: LOW.**
* **Regression test.** `test_an_unknown_gamma_is_not_rendered_as_zero_gex`.

---

### T9 — `oi_asof` is clock arithmetic, and it does not survive a restart

* **What is wrong.** Two defects in one field.
  (a) `oi_asof = _previous_session(market_date(at))` is computed from the wall
  clock and never reads the data, so it is one session too recent for any GEX
  computed between midnight and OPRA's ~06:30 ET open-interest cycle.
  (b) `gex_levels` has **no column for it**, so none of the 6,085 stored GEX rows
  can state which session's open interest produced them, while the API serves it
  and the page renders it.
* **File and line.** `src/tbot/compute/gex.py:675` and `:1070`;
  `src/tbot/storage/schema.sql:105-117` (ten columns, no `oi_asof`);
  served at `src/tbot/web/api.py:3782`, rendered at
  `src/tbot/web/static/index.html:2475`.
* **How it was verified broken (MEASURED).** `PRAGMA table_info(gex_levels)`
  returns exactly `snapshot_key, snapshot_ts, total_gex, call_gex, put_gex,
  zero_gamma_level, call_wall, put_wall, source, recorded_at`; the table holds
  **6,085 rows**. The OPRA publication time is **DOCUMENTED** (Appendix C,
  "6:30 a.m. Open Interest messages") and corroborated by a free price probe:
  `statistics` for 2026-09-18 costs $0.000000 across the whole RTH session and
  **$0.057616 in the 10:30–10:35Z window** (06:30 ET).
* **The fix.** (a) Step back one further session when the Eastern-local time of
  `at` precedes the publication boundary; return `None` when the calendar cannot
  answer, and cite Appendix C in the docstring so the constant is sourced rather
  than recalled. (b) Add an `oi_asof TEXT` column via a migration and write it;
  backfill existing rows as **NULL**, never as a retroactively computed date.
* **Hours: 4. Value: MEDIUM. Risk: LOW.**
* **Regression test.**
  `test_oi_asof_before_the_opra_open_interest_cycle_is_not_yesterday`, plus a
  `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`-shaped guard:
  every provenance field the GEX API serves must also be persisted on the row it
  describes.

---

### T10 — `record_account_snapshot` has no caller; the table has 0 rows and is faithfully mirrored empty

* **What is wrong.** The writer exists, is tested, is in the Postgres mirror, and
  is called from nowhere. The equity curve, the realised total and the day's
  friction exist only inside a process that has been replaced many times.
* **File and line.** `src/tbot/storage/trades.py:303` (definition) and `:58`
  (`__all__`) — the only two references in `src/`.
* **How it was verified broken (MEASURED).** `grep -rn record_account_snapshot src/`
  returns the definition and the export, nothing else; `select count(*) from
  account_snapshot` returns **0** while its siblings `source_health` (18) and
  `chain_summary` (6,085) are populated.
* **The fix.** One guarded call inside `Application._record_observability`,
  beside the two writers already there — it already runs after `tick` and already
  wraps each writer in its own `try/except`. Then extend the existing AST guard
  test with `assert "record_account_snapshot" in called`, so the build fails
  rather than anyone remembering.
* **Hours: 1. Value: MEDIUM. Risk: LOW.**
* **Regression test.** the existing
  `test_the_observability_writers_are_reached_from_run_once`, extended.

---

### T11 — `.env` line 43 makes the Webull data host unresolvable (and fixing it does **not** unblock the source)

* **What is wrong.** `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`.
  `load_dotenv` strips whitespace and quotes but not inline comments, and
  `WebullQuotes.from_env` `.strip()`s only, so the endpoint becomes the literal
  35-character string including the `#`.
* **File and line.** `.env:43`; `src/tbot/data/webull_quotes.py:376-401`.
* **How it was verified broken (MEASURED, this session).**
  `repr(os.environ["WEBULL_DATA_ENDPOINT"])` → `'api.webull.com      # only if y'`,
  and a live snapshot call fails with
  `Failed to resolve 'api.webull.com%20%20%20%20%20%20'`.
  **With a clean endpoint it still fails**, on both hosts:
  `api.webull.com` → `{"error_code":"UNAUTHORIZED","http_status":401}`;
  `api.sandbox.webull.com` → the same. `WEBULL_DATA_APP_KEY` is 21 characters and
  `WEBULL_DATA_APP_SECRET` 24, against the working trading pair's 35 and 32.
* **The fix.** Put a bare hostname on its own line, and make `from_env` **refuse**
  an endpoint containing whitespace or `#`, logging the reason — a source that
  answers is not a source you may use, and a configuration that cannot resolve
  should say so rather than fail every cycle. Do **not** teach `load_dotenv` to
  strip `#` globally: a secret may legitimately contain one, and silently
  truncating a credential is the worse failure.
* **Hours: 0.5. Value: LOW (it does not unblock red #2). Risk: LOW.**
* **Regression test.**
  `test_a_dotenv_inline_comment_is_refused_as_an_endpoint_not_dialled`.
* **Say this out loud:** the board's "$0, wire the free tier" for red #2 and #3
  is **not available today**. Two independent blockers were measured, and the
  binding one is the credential, not the typo.

---

### T12 — `bs_vega` does not exist, so "the full greek set" is unreachable at any price

* **What is wrong.** `greeks.py.__all__` is
  `["DEFAULT_RATE", "MIN_T", "binomial_put", "bs_delta", "bs_gamma", "bs_price",
  "d1_d2", "implied_vol"]` — no vega and no closed-form theta. Both parsers
  therefore hard-write `vega=0.0, vega_known=False`.
* **File and line.** `src/tbot/compute/greeks.py:39-40`.
* **How it was verified broken (MEASURED).** Read the export list; grepped both
  parsers.
* **The fix.** `bs_vega(s, k, t, sigma, r) = s * sqrt(t) * npdf(d1)`, documenting
  the per-1.00-of-vol convention (`attribution.py:148` multiplies by
  `iv_out − iv_in` directly). Wire it into both parsers alongside the existing
  delta/gamma solve and set `vega_known=True` **only** where it was computed.
  Compute cost is a non-issue: solving IV + delta + gamma for the whole
  2,293-contract book takes ~0.04 s against a 60 s cycle (**MEASURED (prior)**).
* **Hours: 3. Value: MEDIUM. Risk: LOW.**
* **Regression test.** `test_vega_is_computed_not_declared_zero`.

---

### T13 — The reservation margin is duplicated as a literal in the CLI

* **What is wrong.** `databento_cli.py` prints `cost * 1.25` and gates
  affordability on `cost * 1.25`, rather than reading `DEFAULT_MARGIN`. Changing
  the constant would silently desync what the CLI shows from what the guard
  reserves.
* **File and line.** `src/tbot/data/databento_cli.py:84` and `:86`, against
  `src/tbot/data/databento.py:89 DEFAULT_MARGIN = 1.25`.
* **How it was verified broken (MEASURED).** Grepped both.
* **The fix.** Import the constant. **Leave the value at 1.25** — the "estimates
  ran exactly 1.00×" figure is a tautology (`billable()` settles at the estimate,
  so `settled_usd == estimate_usd` by construction) and is not evidence the
  margin is too wide.
* **Hours: 0.25. Value: LOW. Risk: LOW.**
* **Regression test.** `test_the_cli_reserves_what_the_guard_reserves`.

---

### T14 — The spend guard stops $25 short of the free credit (a decision, not a bug)

* **What.** `src/tbot/config.py:815` sets `databento_budget_usd: 100.0`. The
  operator's free credit is **$125**. The ledger holds **6 settled requests,
  $1.9564 spent, $98.0436 remaining** (**MEASURED**). The guard therefore refuses
  the last **$25** of money that is already free.
* **The decision, framed honestly.** Raising it to 125.0 is one config value and
  risks nothing beyond the grant *if* the grant is still live — credits expire
  **6 months after signup** and that date is visible only in the portal
  (**UNVERIFIED** here). Raising it also removes the deliberate cushion that
  currently guarantees no request can reach real billing. Worth telling you;
  yours to choose. **I recommend leaving it at $100 until a purchase actually
  needs the headroom** — nothing on the menu in §4 comes close to $98.
* **Hours: 0.1. Value: informational. Risk: LOW.**

---

### Not on the today list, and why

* **`INGEST_SLOW` × 667** (333 of them inside RTH, ~17.5% of in-session cycles)
  drops the news poll when the chain fetch exceeds the 15 s ingest budget. Real,
  measured, and it starves the one path to the bar. But the fix is concurrency in
  the single stage that has none, against a SQLite connection already shared
  across threads. **MEDIUM-to-HIGH risk, not a today item.**
* **`DISCOVERY_SKIPPED` × 49** — cycles that never asked the venue what executed,
  some ending *past* the deadline, against the standing reconcile-first rule.
  Worth doing; needs a design decision about deferred reconciliation, not an
  afternoon.
* **`protective_orders_enabled: False`** (`config.py:447`). Flipping it moves the
  stop leg to a venue-resident order that fires independent of the 60 s cycle.
  That is a **trading behaviour change**, not a defect fix, and it belongs to the
  operator, not to a cleanup list.

---

## 4. The costed Databento menu

All prices **MEASURED today** via free `metadata.get_cost`, OPRA.PILLAR,
`symbols=TSLA.OPT`, `stype_in=parent`, one full session (13:30–20:00Z) unless
stated. **These are historical prices. None of them buys real time.**

| # | purchase | price | the question it answers |
|---|---|---|---|
| A | `definition` × the 3 owned sessions (09-11/15/16) | **$0.025048** ($0.008352 + $0.008318 + $0.008379) | *Which contract is this row?* The 680 MB already paid for carries only an integer `instrument_id`. Nothing strike- or expiry-aware can read it until this lands. |
| B | `cbbo-1m` + `definition` for 2026-09-14 | **$0.285386** ($0.277245 + $0.008141) | *What did the 2 round trips the parquet cannot see actually do?* (09-15's trip is already covered by the owned 09-15 session, once A lands.) |
| C | `statistics`, one full **UTC day** | **$0.262651** | *Does it carry open interest, and of what vintage?* Note: priced at **$0.000000** for the whole RTH session — it is a pre-open and post-close artefact. The 06:30 ET burst alone is **$0.057616**. |
| D | Stratified `cbbo-1m` + `definition`, 10 sessions across five volatility bands | **≈$3.40** (estimate; each date must be priced individually, and a fixed UTC window silently loses the last trading hour on EST dates) | *Does the exit edge survive days that were not the quietest quartile?* The three sessions on disk sit at the 6th, 14th and 24th percentile of 501 and all finished flat. |
| E | `cbbo-1s`, whole chain, one session | **$10.381727** | *What happens between observation points?* **Do not buy at chain scope.** The 8 contracts ever filled cost cents at symbol scope. |
| F | `cmbp-1` / `trades` / `tcbbo`, whole chain, one session | **$6.910106 / $9.802056 / $12.252570** | fill-quality realism. **Defer.** Event-driven schemas are wildly non-linear in symbol count and must be priced on the exact symbol list, never extrapolated. |
| G | `ohlcv-1m`, whole chain, one session | **$3.264312** | per-contract traded volume. **Not a substitute for quotes** — no bid, no ask. Only buy if volume/range is the question. |
| H | Databento OPRA **Standard**, live | **$199.00/month** | *Can we stop repricing stale quotes?* Requires an entitlement this account does not have, plus a live client, DBN decoder and streaming subscriber that do not exist. **Not now.** |

### Recommendation: buy **none of it today**.

The cheapest purchase that can never be wasted is **A, at $0.025048** — but its
value is unlocked by a loader that does not exist yet, and nothing in `src/`
references the Databento cache (**MEASURED**: `grep` over `research/` and
`learning/` returns nothing). Buying A today would add a second unread dataset
to the first.

**The order I would follow:**

1. **T5 first, for $0** — replay the exits on the parquet the bot already wrote.
   11 of 13 round trips, no vendor, no loader, no money.
2. **Then A ($0.025)**, and only as part of writing the Databento loader, with a
   test that fails the build on any unmapped `instrument_id`.
3. **Then B ($0.285)** if the two missing round trips matter to the answer.
4. **Then D (≈$3.40)** if and only if T5 produces something worth stressing
   against days that were not calm.
5. **H ($199/month) is not on this path at all** until the exit question has an
   answer and a streaming client exists.

Total of steps 1–4: **under $4 of the $98.04 remaining.**

---

## 5. What this does **not** do, and what stays red

* **It does not make the bot trade, and nothing here should be sold as doing so.**
  Measured live this session: news 0.137 × flow 0.95 × chart 1.05 × data 0.641
  = **0.087** against a 0.40 bar. Drive data quality to a *perfect* 1.0 and the
  score is **0.136**. Pair perfect data with the **best story in 554 recorded
  clusters** (0.334) and it reaches **0.333** — still short. The binding factor
  is news corroboration at 0.3, and the stated fix is "a second independent
  outlet on one story". T6 is worth **+0.050 of data quality**. That is honesty
  and headroom, not a trade.
* **It does not prove the exit edge.** T5 replays 11 round trips. The floor is
  30. The correct output remains "insufficient", and refusing to conclude is the
  right answer at this sample size.
* **It does not make option quotes real-time.** Red #1 stays red. Databento
  historical publishes on a day boundary; Webull's data credentials return 401.
* **It does not make open interest intraday.** Red #4 and #5 stay red, and are
  now confirmed unfixable by a free price probe as well as by the OPRA spec.
  T9 fixes the *label*, not the vintage.
* **It does not make chain age measured.** Red #2 stays red until a working
  Webull data credential exists. `age_is_measured` is 0 on all 6,085 snapshots
  and will stay 0.
* **It does not increase the sample.** Red "statistical significance" stays red;
  only more trades fix it.
* **What it does do:** it stops the gate that decides whether real money moves
  from judging on a number **6.8× too high**, stops a strategy path from being
  calibrated on one **3.1× too high**, stops three provenance tiers being summed
  into one headline, stops an unknown being rendered as a zero in three places,
  and turns the exit question from "wait four months or spend money" into
  "run it this afternoon on data we already have."

---

## 6. Edge cases that would make any of this wrong

1. **The join key could drift.** T1 relies on `order_events.idempotency_key`
   being byte-identical to the reflection `decision_id`. It is today
   (**MEASURED**). If the decision-id format ever changes, the join silently
   returns fewer trades and the gate quietly shrinks its sample. The
   `unledgered` counter in T1 is what makes that visible; it must be rendered,
   not just computed.
2. **The three unledgered reflections are simulator trades from a replaced
   ledger.** If a future ledger restore brings those fills back, they must come
   back **tiered**, not merged — otherwise T3's fix is undone by a restore.
3. **The 2026-09-08 session (+$540 gross, simulator) is in neither artefact.**
   Anyone computing "lifetime P&L" from either panel is computing it over a
   truncated history. State the window, always.
4. **`option_book` mixes sources within a day.** The 09-17/09-18 partitions
   contain both `nasdaq_chain` and `cboe_delayed` rows. A replay that ignores
   `source` violates "never mix sources inside one snapshot" and its result is
   void.
5. **The parquet's `data_age_s` is the 900 s assumption, not a measurement**
   (`age_is_measured = 0`). A replay that treats those quotes as fresh measures
   a bot that does not exist.
6. **A 60 s median cadence has a 511 s tail.** The p90 gap is 84–88 s and the
   worst is 8.5 minutes. An exit rule evaluated only at observation points is
   correct; one evaluated on interpolation is invented.
7. **The live chain figures are a Saturday reading of Friday's closing book.**
   The 100.00% band coverage and the 0.641 data score should be re-measured
   intraday on Monday before T6 is merged — a closing book is not a live one.
8. **`assess_data`'s breakeven and the board's breakeven differ** (25.30% vs
   23.8%) because they are computed differently. Quote which one you mean, or
   the "+5.5 vs +7.0 points" difference will read as a contradiction when it is
   a definition.
9. **Databento's `get_cost` is a vendor estimate, not an invoice.** `billable()`
   settles every row at the estimate, so the ledger's "estimates ran 1.00×" is a
   tautology of that line, not a validation. Treat every price in §4 as
   MODELLED-BY-VENDOR.
10. **A fixed UTC window is wrong for half the year.** Pricing an EST session as
    13:30–20:00Z buys an hour of pre-market and drops the closing hour — about
    13% of the day's bytes. The market's date and session are Eastern.
11. **Databento's $199 is conditional on a non-professional, personal-use,
    ≤2-device determination made by a questionnaire that has not been run.** A
    professional or commercial answer moves the floor to $1,500/month, and
    OPRA's Category 1 Non-Display fee ($2,000/month) is waived only while the
    desk stays a single natural person, non-broker-dealer, under **390 listed
    option orders per day averaged over a complete calendar month** — orders,
    not trades, counted under the participant exchanges' rules. Cancel/replace
    re-pricing inflates that count.
12. **The $125 credit may already be partly expired.** Credits expire 6 months
    after signup; the signup date is visible only in the portal. If T14 is acted
    on, confirm the balance there first.
