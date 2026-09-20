# Does staleness matter? Open interest at a day, quotes at 15 minutes

Answering the question as asked: *"open interest, if it is 15 min old — will that
work? Does anything change in 15 min?"*

Every number below is labelled **MEASURED** (computed from data on this disk),
**DOCUMENTED** (read out of source or a vendor/exchange rule), or **INFERRED**
(a step of reasoning on top of measured inputs). Nothing modelled is quoted as
recorded.

---

## 0. The question has two halves, and they have opposite answers

**Open interest is not 15 minutes old — it is a full trading day old.** It is
published once per session, lands pre-open, and does not move again until the
next pre-open; a 15-minute-old open interest is bit-identical to a live one, so
the 15 minutes costs exactly nothing. **The 15-minute delay is on the quotes**,
and there the answer reverses: a 15-minute-old mid on a contract this account
can actually buy is wrong by about its entire bid-ask spread at the median, and
by roughly five spreads at the 90th percentile.

So: *nothing* changes in 15 minutes for open interest. Quite a lot changes in
15 minutes for quotes.

---

## 1. Does 15 minutes matter for quotes?

### The headline

On the universe the bot is allowed to buy — the repo's own hard constraints
applied *before* anything is ranked (mid ≥ `min_premium` $0.50, cost ≤
`max_cost_per_contract` $250, spread ≤ `max_spread_fraction` 5% of mid, both
sizes ≥ 1) — a 15-minute-stale mid is wrong by:

| statistic | $/contract | as a multiple of the whole spread |
|---|---|---|
| median | **$3.50** | **1.00×** |
| p75 | $8.00 | 2.33× |
| p90 | $16.50 | 4.83× |
| p99 | $49.50 | 18.17× |
| mean | $6.76 | — |

MEASURED. n = 191,341 T→T+15 pairs across three full OPRA cbbo-1m sessions
(2026-09-11, 09-15, 09-16). Median mid $1.28, median spread $0.03 (3.1% of mid).
**46.6% of the time the 15-minute move exceeds the entire bid-ask spread; 18.7%
of the time it exceeds three times it.** As a share of premium: median 2.77%,
p90 12.26%, p99 35.53%.

METHOD (DOCUMENTED): the cached OPRA quotes are real-time consolidated quotes.
A 15-minute delay was **simulated** by comparing each contract's quote at minute
T to the same contract's quote at T+15. Nothing here measures a delayed feed's
own latency — but a constant feed delay cancels in a T vs T+15 comparison, so
the simulation is valid for this purpose. Null sentinels (`price ==
9223372036854775807`, `ts_event == 18446744073709551615`) were read as absent,
never as zero or a number.

### Corroboration from a second, independent book

MEASURED on the bot's *own* recorded option book (`nasdaq_chain` only, never
blended with `cboe_delayed`), sessions 2026-09-17 and 09-18, band |delta|
0.08–0.65 / dte ≤ 45 / mid ≥ $0.50 / two-sided, n = 249,168 contract-minutes
over 427 contracts: median |15-min Δmid| **$17.50/contract against a median
spread of $15.00 — 1.17×**; p90 $92.50 = 6.2× the spread.

The dollar figures differ from the table above by 5× because the two universes
are priced differently (a $39 median mid in the wide book versus $1.28 in the
affordable one). **The ratio is the invariant, and both datasets put it at
roughly one whole spread at the median.** Pooled over *all* two-sided contracts
(n = 5,305,115, median mid $39.67) the dollar move is $15.00 but only 0.13× the
spread — which is why the dollar number alone is meaningless without the
denominator.

By delta bucket (MEASURED, recorded book; median move / median spread / ratio):

| \|delta\| | move | spread | ratio |
|---|---|---|---|
| 0.08–0.20 | $7.50 | $6.00 | 1.25× |
| 0.20–0.35 | $17.50 | $15.00 | 1.17× |
| 0.35–0.45 | $27.50 | $15.00 | 1.83× |
| 0.45–0.55 | $35.00 | $20.00 | 1.75× |
| 0.55–0.65 | $37.50 | $40.00 | 0.94× |

### These are the quietest days on disk — every figure is a floor

**The three OPRA sessions used are the 5th/6th, 14th and 24th percentile of the
trailing 501 sessions by intraday range** (1.93%, 2.33%, 2.82% against a
trailing-501 median of 3.76%), and all three are near-flat open-to-close
(+0.33%, −0.58%, +0.08%). MEASURED from the cached XNAS.ITCH 1-minute bars.
The two recorded-book sessions are the same regime (2.63% and 2.52%, ~20th
percentile).

**Every 15-minute quote figure in this document is therefore a LOWER BOUND on a
normal day.** The effect is monotone in the day's range within the sample —
median move $12.50 → $20.00 → $30.00 per contract as the range percentile rises
5.6 → 14.2 → 24.2 — so a median session is worse. With n = 3 sessions I will
not publish a scaling factor; the direction is measured, the multiplier is not.

### The number that actually costs money: adverse selection

|Δmid| is symmetric. Fills are not. MEASURED on the tradeable universe
(n = 191,291): a buy limit left at the **stale ask fills 60.2% of the time**,
with E[Δmid | filled] = **−$5.79** against E[Δmid | not filled] = **+$8.10** —
a **$13.90/contract adverse-selection wedge**. You fill precisely when the
market moved against you and miss precisely when it moved for you. The stale
mid already sits **outside the live bid/ask 61.7% of the time.** And 39.8% of
the time the order simply does not fill — the repo's own named failure, where
"orders rested forever while the strategy believed it was in the market."

Against the repo's own gate (`target_friction_multiple` 10.0, whose worked
example is $4.00 of friction on a $50 target, leaving $1.00 of headroom): the
**mean** 15-minute stale-quote error of $6.76 exceeds the entire $5.00 friction
budget on its own. INFERRED from two measured inputs.

### One caveat on the "15 minutes" itself

`age_is_measured` is **False on 100% of 1,706,324 recorded book rows**, and
`nasdaq_chain`'s `data_age_s` is the literal constant 900.0 on all 1,510,750 of
its rows — that is `assumed_delay_s` echoed back, not an observation. MEASURED.

But the 900 is not a guess. MEASURED, at one remove: Cboe's file stamp minus
the newest `last_trade_at` across the book is **median 901.0 s, min 900.0, max
903.0** over 219 in-session snapshots — a 3-second spread, i.e. a hard cutoff.
And a lag fit of Cboe against Nasdaq mids on common contracts has a sharp
minimum at −1 minute (median |Δmid| $0.005, 43.8% byte-identical), rising
monotonically to $0.100 at ±15 minutes. A true delay of 1,100 s is excluded by
data already on this disk. The residual risk is **not** that the delay is worse
than 900 s — it is that **nothing would notice if the feed's delay changed**,
because the number is re-asserted every cycle rather than re-measured.

---

## 2. Does a day matter for open interest?

### First, the structural fact

MEASURED: open interest changes **zero times** during 09:30–16:00 ET. Across
390,400 RTH 15-minute pairs (101,039 `cboe_delayed`, 289,361 `nasdaq_chain`,
four recorded days, honouring `open_interest_known` so an unknown is never read
as zero): **no change, either source, any day.** `nasdaq_chain` steps exactly
once per session — 554 contracts at 07:03:07 ET on 09-17, 538 at 07:02:28 ET on
09-18 — and never again. Saturday 2026-09-19 published nothing (497/497
contracts identical to Friday).

**A 15-minute-old open interest is byte-identical to a live one. There is
nothing to fix and nothing to buy.**

That the served value is **T-1** is confirmed by a constraint that does not
depend on vendor behaviour: |ΔOI| can never exceed the volume that produced it.
MEASURED: |ΔOI| ≤ volume(T-1) holds for **571/574 contracts (99.5%)**, against
400/533 (69.7%) for T-2; Spearman 0.784 versus 0.542.

### The effect on GEX — the number that matters, not per-contract OI

Per-contract day-over-day |ΔOI| looks alarming and is the wrong statistic:
median 11.4% / 14.3%, p75 37.9% / 57.2%, **p90 138.6% / 185.6%** (MEASURED,
nasdaq-only, n = 592 / 596; `cboe_delayed` independently 11.1% / 14.1%, p90
132.2% / 182.0%). That p90 is dominated by single-digit-lot contracts and
**overstates the error on any GEX-shaped quantity by roughly 10×.**

The honest weightings:

- **OI-weighted** aggregate turnover: **11.65%** (09-16→17) and **18.16%**
  (09-17→18). MEASURED.
- **Gamma-dollar-weighted** (the correct weight for GEX): **15.5%** and
  **29.2%**. MEASURED.

Recomputing GEX on the same snapshot's greeks, swapping T-1 open interest for
that day's own settled OI:

| what | 2026-09-17 | 2026-09-16 |
|---|---|---|
| pooled net GEX, median change | **−0.4%** (p10..p90 −5.5%..+6.6%, max 12.3%) | **+33% to +174%**, median ~+40% |
| net GEX sign flip | 0 of 91 snapshots | 0 of 50 |
| pooled call wall moved | 2 of 56 | **50 of 50** (370 → 360) |
| pooled put wall / peak strike | 0 of 91 | — |
| zero-gamma flip | median **+$1.82**, same sign at all 91 | same (negative) sign at all 50 |

MEASURED. **The pooled net barely moves on 09-17 because the error cancels, not
because it is absent.** On the same snapshot T-1 understates call dollar-gamma
by **+20.6% ($165M)** and put dollar-gamma by **+42.1% ($171M)**; only the
signed difference is small, and only because that day's flow built calls and
puts nearly in proportion. Net GEX is a difference of two large numbers and is
the one metric on which this error hides.

Where it does **not** cancel, on 2026-09-17 itself — the per-expiry walls, which
`storage/history.py` stores and `watchlist.py:403` publishes to the operator as
a price target (MEASURED, n = 56 snapshots):

| expiry | gamma share | call wall moved | median / max shift | put wall moved |
|---|---|---|---|---|
| 09-18 (monthly OPEX) | 53.4% | 2/56 | $0 / $10 | 1/56 |
| 09-21 | 5.2% | 0/56 | — | 0/56 (net GEX median **+94%**) |
| 09-23 | 2.8% | **54/56** | $2.50 / $12.50 | **55/56** |
| 09-25 | 10.8% | 0/56 | — | **30/56** (max $10) |
| 09-28 | 0.8% | **55/56** | **$10** / $35 | 0/56 |
| 09-30 | 0.4% | **55/56** | **−$35** | 11/56 |

Only the expiry holding 53% of the gamma is stable. `gex.Walls`' own docstring
says the pooled wall "says nothing at all"; the per-expiry wall is the one shown
to the operator, and it is the one that moves.

The **zero-gamma flip** moves a median of $1.82–$1.89 with the *same sign* at
every snapshot on both days — a persistent bias, not noise. $1.89 is 0.51% of
spot, but spot is a level, not a scale of movement. Against 187,875 RTH windows
over the trailing 501 sessions, the median TSLA 15-minute move is $0.85 and the
p90 is $2.70, so **a $1.89 flip error is the 80th percentile of a 15-minute
move**, and 19% of 09-17's entire realised range. MEASURED.

### Sample floor — this is INSUFFICIENT, not a finding

Only **two usable day-transitions** exist on disk (09-16→17 and 09-17→18);
09-19 is the Saturday null. The 79–91 snapshot-pairs are **not** independent
observations — they are the same two OI updates re-scored at different spots
and clocks within a session. `cboe_delayed` and `nasdaq_chain` carry
**byte-identical** open interest (2,420/2,420 contract-days, max |diff| 0.0), so
the "two sources" are one OCC file recorded twice — no corroboration exists.
Both transitions sit inside monthly-OPEX week (2026-09-18 is the third Friday),
and the OPEX session's own OI change — the largest in the window, 3.09M contracts
against 1.64M — is **not on disk at all**, because it would first be served on
09-21. And the two measured days **disagree in sign and magnitude** (−0.5% median
on 09-17 versus +39.6% on 09-16).

Against this repository's own 30-observation floor, **n = 2 is INSUFFICIENT**. I
am reporting two measured days, not a distribution. A single further day could
change the headline.

---

## 3. Does either change a DECISION, or only a display?

This is the part worth acting on. Separating them:

### Costs money

1. **Quote staleness on the ENTRY price.** `decision.py`'s own module docstring
   records the freshness correction as "worth a measured **$25.29 a contract**"
   on `MarketView.entry_cost` and `marketview.entry_limit`. DOCUMENTED (the
   repo's own recorded measurement, not re-verified here). This is not an exit-
   only problem; every entry limit is struck off a 900-second-old book.

2. **Quote staleness on the EXIT.** MEASURED: 10 of the bot's 13 recorded exits
   fired on a *price* (6 stop, 4 target) rather than a clock; `should_exit`
   reads a quote for both. Driving the real, unmodified `should_exit` with a
   15-minute-staler mark over the bot's own recorded book changes the exit
   minute on **23.7–24.6%** of 6,107 replayed positions, and on **100%** of the
   positions where both arms fire the same reason it moves the exit by a median
   of exactly 15 minutes.

   **The aggregate dollar sign of this is NOT established and I will not claim
   one.** The net is ±$0.50/position depending on one unstated basis assumption,
   and it flips sign between the two available sessions. What *is* sign-
   consistent across every session measured is the **profit-target** exit:
   −$46.31, −$19.97, −$0.74 (OPRA replay, n = 99 / 1,283 / 1,889) and −$9.80
   (recorded book, n = 605) per contract, stale minus fresh. Staleness makes
   exits late almost exclusively (1,654 late vs 26 early), and a late target
   sells after the excursion that triggered it has partly reverted. STOP exits
   come out *positive*, but that is a bounce caught by a stop that fired too
   late, not risk control working.

3. **The mitigation that already exists, and where it stops.** `freshmark`
   corrects held marks by `mid + delta × (live_spot − book_spot)` and is wired
   on the exit path (`app.py:3331`, `marketview.py:889` → `MarketView.marks` →
   `engine.py:1793` → `sellable_mark` → `should_exit`). DOCUMENTED. Scored out
   of sample against the market's own later recorded print (MEASURED, n =
   44,794): it cuts the median error **$7.50 → $3.08** and p90 **$35.00 →
   $12.91**, and the error is ~89% explained by `delta × underlying move`
   (sign agreement 89.8% against 50% for pure noise, R² 0.89–0.92). **So the
   dominant component of quote staleness is correctable for free, and already
   is.**

   Its live gap: above a **$4.00** 15-minute underlying move (`MAX_MOVE`) the
   correction reverts to a loose bound, and in that bin the residual error is
   median **$33.00**, p90 **$90.50** per contract — 13–36% of a $250-capped
   position. That bin is 0.0–1.6% of windows on the quiet cached days but
   **5.3% on the median session and 23.7% at the 99th percentile.** MEASURED.
   The guard switches the correction off precisely when a stale mark is most
   wrong.

4. **T-1 open interest, near the gamma flip.** `_gamma_factor` is three-valued
   (0.90 / 1.00) and in all eight measured arms it returned 0.90 — the regime
   never changed. But it is a **step function of OI magnitudes**, not a function
   blind to them: `regime` is spot versus a flip level that is the zero-crossing
   of an OI-weighted gamma sum, and `agrees` is the sign of that same sum.
   MEASURED: one day of OI staleness moves the flip **$0.62–$2.77** (median
   $1.67 = 0.47% of spot, n = 5 refreshes), and across 6,087 recorded snapshots
   the flip sits within $1.67 of spot **12.9%** of the time and within $2.39
   **26.1%** of the time (23% and 20% on 09-14 and 09-15). The flip side and the
   net-GEX sign disagree in **4.3%** of all snapshots, and 18% of 09-15's.
   Sweeping hypothetical spot ±$10 over the full 09-17 book, the swap flips the
   factor 0.90 → 1.00 at spot $360–361.

   The correct statement is **"not observed on the days available"**, not "could
   not happen". When it flips it is +11.1% on *every* candidate's conviction at
   once.

5. **T-1 open interest in the FLOW denominator — and it points the wrong way.**
   OI is the denominator of `ContractRow.vol_oi`, which `_flow_factor` uses.
   MEASURED: correcting T-1 OI to settled flips the flow rung for **15.9%** and
   **22.7%** of contracts, and through the path that actually decides
   (`min(table rung, peer rung)`) it flips **23 down and 10 up** on 09-17. T-1
   OI systematically **overstates** flow, because OI mostly accretes while the
   bot divides by yesterday's smaller number. **Fixing it makes the bot trade
   less, not more.**

### Reporting only

6. **Contract- and expiry-level GEX.** `ContractRow.gex` and `ExpiryRow.net_gex`
   are consumed only at `api.py:1264`, `api.py:3977` and `index.html:2377/2399`
   — the dashboard. `decision.py`'s `net_gex` comes from `RegimeRead` on the
   recomputed path, not from these. DOCUMENTED. The per-expiry **walls** are
   the exception: they reach the operator as a published price target at
   `watchlist.py:402-403`, and those do move (§2).

7. **R3's open-interest floor.** MEASURED: T-1 OI under-counts the in-band
   OI ≥ 200 universe by 31 of 270 and 41 of 322 contracts (11–13%), and against
   the decisions the floor actually governs it wrongly **refuses** 14.7%
   (38/258) and 20.2% (49/242) of contracts that in fact met the floor.
   **But R3's `rule_code` fired ZERO times in 5,025 rejections across 2,202
   live cycles** (2026-09-14 → 09-19), and 84% of cycles (1,853) ended in
   `NO_CANDIDATE` upstream of contract selection entirely. MEASURED. **The cost
   of this defect is currently zero, because the gate never binds.**

   Two things that must travel with it: the "stale OI never wrongly admits a
   contract" half is **unmeasured**, not measured — open interest *falls* on
   11.0% and 12.6% of contracts day over day, a false accept exists in the book
   at the live floor (`TSLA260923P00325000`, 222 used vs 189 true), and the
   falsifying case (the post-OPEX Friday→Monday unwind) is structurally absent
   from this disk. And a **larger** OI defect sits next to it: 62,835 rows carry
   `open_interest_known = False` stored as `open_interest = 0.0`, and
   `risk/rules.py:136,176` never consults the flag — roughly a quarter of quoted
   Nasdaq rows carry "--" for OI and are refused on a zero that is ours, not the
   vendor's. That is ~25% versus 5.6% from staleness.

### What none of this does

**None of it makes the bot trade.** Live: news 0.131 × flow 0.95 × chart 1.05 ×
data 0.641 = **0.084 against a 0.40 bar**, and the binding factor is **news**.
Open interest reaches that product through flow (0.95, and fixing it lowers
it) and through `_gamma_factor` (range 0.90–1.00). Quotes reach it through the
data factor's freshness term, which is 0.35 of a score with a ceiling of 1.00.
With every data-side input perfect and news unchanged, the product does not
approach the bar. Fixing staleness makes the bot **honest about the positions
it holds and the prices it offers** — it does not open one.

One asymmetry worth knowing before anyone "fixes" freshness: `is_tradeable`
is a cliff at score ≥ 0.60, and the live data score is 0.641 — **0.041 above
it**. Freshness is 0.35 of that score against a 1200 s ceiling, so a *measured*
age above ~1,040 s (17 min 21 s, 141 seconds past the assumed 900) would drop
the score under 0.60 and hard-block every contract. `cboe_delayed` already
records 79 of 741 snapshots past that line. INFERRED from measured inputs.
**Measuring staleness honestly is more likely to close the entry gate than to
open it.** That is the correct outcome, not a regression.

---

## 4. What would actually have to change, and what it would cost

| | what it fixes | cost | verdict |
|---|---|---|---|
| **Poll open interest more often** | nothing — the file does not change intraday | any | **Do not do this.** MEASURED zero. |
| **Real-time open interest** | nothing purchasable exists | — | **Impossible.** OCC computes OI from overnight clearing; the T-1 vintage is not a vendor choice. DOCUMENTED. |
| **Real-time OPRA quotes** | the entire §1 error | **$199/month**, plus a live client, CRAM handshake and DBN decoder that do not exist in this repo | The only real fix, and it does not change the trade score. |
| **Keep `freshmark` healthy** | ~59% of median quote error, ~89% of its variance, **free** | already built and called | **Highest value per dollar.** Guards to check: corroborated live spot, `SHIFT_DELTA_MIN` 0.08 matching R4's floor, and the `MAX_MOVE` $4.00 cliff. |
| **Raise or soften `MAX_MOVE`** | the $33 median / $90 p90 residual bin, which is 5.3% of a median session and 23.7% of a p99 one | engineering only | Worth a measurement. Currently the correction disables itself exactly when it is needed most. |
| **Measure the delay instead of asserting it** | `age_is_measured` is False on 100% of 1.7M rows | blocked by **Webull HTTP 401** | Would not move any number in this document — 901 s is already confirmed at one remove — but nothing would notice if the feed's delay changed. |
| **Fix unknown-OI-read-as-zero in R3** | ~25% of quoted Nasdaq rows refused on a fabricated zero | engineering only, and larger than the staleness effect | Do this before touching OI staleness. |
| **Re-measure on ≥30 range-stratified sessions** | turns §2 from INSUFFICIENT into a finding | time only | Required before any OI-staleness conclusion is acted on. |

---

## 5. The short answer, plainly

**Open interest at 15 minutes: yes, that works, exactly — and asking for it
fresher buys literally nothing, because the number does not change during the
session.** MEASURED, zero changes in 390,400 RTH pairs. The staleness that does
exist is a full day, and on the two day-pairs on disk it moves the pooled net
GEX by less than a percent on one day and by tens of percent on the other, moves
every per-expiry wall except the one holding half the gamma, and moves the
zero-gamma flip by an 80th-percentile 15-minute move in a consistent direction.
**n = 2 is below this repository's own floor; that is INSUFFICIENT, not a
finding, and it is not "staleness does not matter".**

**Quotes at 15 minutes: no, that does not work.** The median affordable contract
moves its entire spread; a buy limit at a stale ask fills 60% of the time and
fills adversely by $13.90 a contract; and the mean error alone exceeds the whole
friction budget the cost gate is built on. Measured on the calmest quartile of
the last two years, so that is a floor.

**And the honest part that saves money: most of the quote error is already being
corrected for free.** It is `delta × (underlying move)`, the underlying is
real-time and costs nothing, and `freshmark` is built, measured and wired into
the exit path. The $199/month line item buys the remaining fraction — on the
days the existing correction switches itself off. That is a real question, but
it is a much smaller one than "the bot is trading off 15-minute-old prices".
