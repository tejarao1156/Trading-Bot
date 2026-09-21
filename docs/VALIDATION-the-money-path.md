# Validation: the money path

End-to-end revalidation against the operator's actual goal — *make money, and
not by depending on the news* — at `main = e22b9e9`, with the bot live and the
market shut (Sunday 2026-09-20, 57 cycles, heartbeat 35s, profile `paper`,
`dry_run` false, level L0 "market closed").

Read-only. Nothing under `src/`, `tests/` or `scripts/` was touched; the service
was not restarted.

Every claim below is labelled **MEASURED** (I read it from the live process, the
ledger or the code), **DOCUMENTED** (the repository states it and I confirmed the
text is current), **INFERRED** (arithmetic or reasoning from measured inputs, and
said so), or **UNVERIFIED** (I could not establish it).

---

## 1. The correction, first and plainly

**Every earlier report that led with the news score was answering a question
nobody asked.**

`/api/blockers` — the news-and-chart scoring path, currently 0.104 against a 0.40
bar — is **one proposer of three, and it has never produced a trade**. I reported
it as though it were *the* score. It is not.

**MEASURED**, every entry decision this bot has ever recorded (`decision` table,
32 rows):

| confidence | rows | what it is |
|---|---|---|
| 0.55 exactly | 28 | `opening_drive` — a clock strategy on the 5-minute bars |
| 0.728 / 0.76 | 4 | `signal_desk` → `mean_reversion` — RSI off the same bars |
| — | 0 | the news path |

**MEASURED**, every round trip (13, reconciled to the cent against `/api/pnl`,
`/api/account` and `/api/learning`):

- **9** round trips `opening_drive`
- **4** round trips `signal_desk` / `mean_reversion`
- **0** round trips from news

So the money path is `opening_drive` and `signal_desk`, and what they read is
the chart. News has contributed nothing, ever, and is not the reason this bot
does or does not make money. The rest of this document validates the path that
actually trades.

### 1a. The record, stated honestly and with tiers held apart

CLAUDE.md §5: *data provenance travels with every result, and tiers are never
blended.* The headline "+$103.95 over 13 trades" blends one **simulated** round
trip into twelve **recorded** ones. The readiness gate refuses that blend and so
does this document.

**MEASURED** (`/api/learning` `readiness.tiers`, `/api/account`
`realised_by_venue`, both reconciled against the `fill` ledger):

| tier | venue | trips | wins | net |
|---|---|---|---|---|
| **recorded** | webull | **12** | 4 | **+$169.03** |
| simulated | simulator | 1 | 0 | −$65.08 (held apart, never added) |
| *blended headline* | — | 13 | 4 | *+$103.95* |

**MEASURED**, the recorded tier split by proposer (`/api/learning`
`path_performance`, `net_source: "ledger"` on both, and both restated from wrong
figures this morning — mean_reversion from $710.17, opening_drive from −$56.32):

| path | n | wins | net | verdict |
|---|---|---|---|---|
| `mean_reversion` | 4 | 3 | **+$228.67** | insufficient, needs 26 |
| `opening_drive` | 8 | 2 | **−$59.64** | insufficient, needs 22 |

$228.67 − $59.64 = $169.03 exactly.

Three things follow, and all three matter more than any of the four merges:

1. **The path that fires most is the path that loses.** `opening_drive` is 28 of
   32 decisions and 8 of 12 recorded trips, at −$59.64.
2. **`mean_reversion`'s four trades are two independent events, not four.**
   **MEASURED**: three of them are lots of *one* contract, TSLA260928C00390000,
   bought at 14:16:16, 14:17:15 and 14:18:17 — 121 seconds apart, same confidence
   0.76, same rationale. The fourth (TSLA260921C00375000) lost $12.08. So the
   record is one loss and one 45-minute winner.
3. **At a properly-sized position the profit nearly vanishes.** **MEASURED
   arithmetic**: the position cap is $248.48; lot 1 at $152 fits, lot 2 would take
   the position to $307. One lot returns +$74.92 instead of +$240.75. The recorded
   tier at proper size is **+$3.19 over 12 trips** — within a cent of zero.
   (Blend the simulator trip back in and it is −$61.88. Do not blend it.)

**The honest statement of the record is therefore: at correct position sizes this
bot has made approximately nothing, across 12 recorded round trips on 3 trading
days, against a sample floor of 30 trips and 15 days.** `/api/learning` says the
same in its own words: *"NOT READY: 12 trades against a floor of 30; below the
floor a statistic is insufficient, not a finding"*, Wilson lower bound 13.8%
against a 19.5% break-even.

**INSUFFICIENT. Refusing to conclude about either path's edge is the correct
outcome here, and it is the outcome I am recording.**

---

## 2. The money path, input by input

### 2a. What `opening_drive` reads

**MEASURED** (`opening_drive.read_drive`, `app.py:2032-2117`): the official 09:30
open price and the latest 5-minute print. Nothing else. It fires on a ±0.30% move
from the open inside a window, and its confidence is the module constant
`OPENING_DRIVE_CONFIDENCE = 0.55` (`opening_drive.py:181`), passed through
`earned_confidence`, which returns the prior **unchanged** while n < 30
(`evidence.py:34`). All 28 recorded rows read exactly 0.55.

**DOCUMENTED**, and worth quoting because it is the honest part: 0.55 is *"not a
forecast, and deliberately not the 56.1% hit rate the review measured: that figure
carries t=1.58 and quoting it as a confidence would dress a non-result as a
measurement. It is the lowest confidence at which this bot acts at all."*

`opening_drive` reads **no GEX, no flow, no vol/OI, no news, no precedent**
(**MEASURED**: zero occurrences of `gamma`/`gex` in the module, zero calls to
`score_contract` or `rank_contracts`). It builds its `OrderIntent` directly.

### 2b. What `signal_desk` / `mean_reversion` reads

**MEASURED** (`lab_signals.py:212-246`): `view.chart.rsi` and nothing else. It
returns no view unless RSI ≤ 30 or ≥ 70, and its confidence is
`min(0.90, 0.20 + |RSI − 50| / 50 × 0.90)`. Inverting the two recorded values:
0.728 → RSI 20.67, 0.76 → RSI 18.89. Friday's trades needed RSI under 21.

**Operationally this means `mean_reversion` is silent on any ordinary session.**
Live right now: **RSI 55.0 — no view.**

**DOCUMENTED**, from the signal's own docstring: buying oversold came back at a
**40.0% up-rate over 140 five-minute observations against a 50.2% base**. It is in
the tree as a declared experiment, not as an asserted edge — and
`money_gate.real_money_refusal` blocks the whole signal desk under `profile=prod`
by construction, guarded by `tests/test_signal_desk_money_gate.py`.

### 2c. Where GEX actually sits — the operator's direct question

*"It has to follow all the GEX and everything."* Here is exactly what it does.

**MEASURED**: GEX is computed, live, and honest. `/api/market` right now: net GEX
**+$137.0M**, call wall 370.00, put wall 360.00, flip **357.73** against spot
**364.37**, coverage 75.4% of the 2,293-row book — which is **100% of the 1,729
rows that carry open interest** (1,702 on vendor IV, 27 on a fitted IV, 564
excluded for unpublished OI), `is_floor: true`, and the panel states its own
dealer-sign assumption in words. This is the data-honesty standard the rest of the
system should be held to.

**MEASURED**: GEX **does not choose direction on either money path.**

- `opening_drive` never reads it at all.
- `signal_desk` reaches it two ways, and neither originates a trade:
  - as `_gamma_factor` inside `score_contract`, whose docstring states it is *"a
    quality term … and never a view on direction"*. Its ceiling is exactly 1.0
    (`GAMMA_DAMPED_FACTOR = 0.90`), so **gamma can withdraw a trade and can never
    create one**. And `signal_desk.py:253` calls `rank_contracts(..., regime=None)`
    with no `gamma=` argument at all, so today it returns 1.0 with the reason *"no
    gamma regime read supplied; dealer positioning not priced"*.
  - as the `negative_gamma` **live signal** (`lab_signals.py:282-304`, enabled by
    default), which gates momentum on `GammaRegime.NEGATIVE`. **This is the one
    place GEX would originate direction — and it has never fired.**

**MEASURED, why it has never fired**: not wiring — regime. The `signal_reading`
table holds 30 rows and **every one is `macd_cross` or `macd_cross_inverted`;
zero `negative_gamma`, zero `mean_reversion`, zero `conviction`.** The gamma
regime has been POSITIVE on every snapshot checked: at Friday's four
`mean_reversion` buys, flip 354.7-355.2 against a 370.00 open with net GEX +$358M
to +$525M; right now flip 357.73 below spot 364.37, net +$137.0M. **The GEX signal
is reading correctly and saying "dealers are long gamma — stay quiet."**

So the honest answer to *"is it following the GEX?"* is: **yes, and today the GEX
says nothing.** That is a description, not a defect. What is *missing* is that the
operator cannot see it — the live gamma regime and `negative_gamma`'s per-cycle
verdict are not on the dashboard, and the signal-desk journal row records *"no
gamma regime read supplied"* rather than the regime that was actually read.

**MEASURED, what GEX cannot know**: open interest is the **2026-09-17 close**
(`oi_asof`), and it does not move intraday. Summed across the 14 near-spot rows,
325,816 contracts have traded since that number was struck against 26,166 of open
interest — **12.5x**. Every position opened during Friday's session, including all
eight of the bot's own, is invisible to the flip and the walls. GEX is a
structural map read against a live tape; legitimate as a quality term with a 1.0
ceiling, illegitimate as anything that moves intraday.

### 2d. Is every input live, fresh and correct right now?

**MEASURED**, at the readings above:

| input | state | verdict |
|---|---|---|
| 5-minute bars | 390 bars, newest Fri 15:55 ET, `missed_bars = 0` | **fresh** (staleness measured in session time, which is the rule) |
| RSI / MACD | RSI 55.0; MACD 0.1267 / signal 0.0590 / hist 0.0678 | **correct** — independently recomputed (Wilder RSI 55.0042) and agreeing to 4 dp |
| option book | `nasdaq_chain`, `data_age_s` 900, `age_at_least_s` 196,981 (54.7h), `stale: false` | old but correctly labelled; `may_open: false` |
| GEX | net +$137.0M, coverage 75.4%, `is_floor` | **live and honest**, T-1 OI stated |
| flow | best candidate 0.95 "20.0x open interest, 6.7x the usual at 1d" | arithmetic correct; see the caveat below |
| data quality | **0.708** against the 0.60 `is_tradeable` floor | passes, with little room |
| account | equity $1,103.95, float equity $993.92, cap **$248.48**, friction today $0 of $49.70 | healthy |
| health | 28 sources, **zero DEAD**, the one critical source (`cboe_delayed`) healthy at effective staleness **0.0s** against 14,151s of wall clock | healthy |
| ladder | **L0 — "market closed"** | correct; it is Sunday |

**The chart is the freshest input this bot has and the option book is the
stalest.** The operator's intuition on that is confirmed by measurement.

**MEASURED caveat on flow**: the vol/OI ratio's numerator is a full fresh session
and its denominator is the prior close, so it is structurally biased — but *at the
hours the bot trades* the bias runs the **conservative** way. Traced live:
TSLA260921C00375000 read 2.82x OI at its 10:12 ET fill against 9.86x at the close
— one rung lower, not higher. 11 of 13 decisions were before 10:30 ET. The
end-of-session saturation is real and is not what the engine sees.

### 2e. Every gate between a signal and a filled order

**MEASURED**, `opening_drive`, in order. Everything passes on today's state except
the two that cannot be known until the tape prints:

1. `opening_drive_enabled` ✓ · 2. learning mode ✓ · 3. `profile != prod` ✓ (paper)
· 4. `dry_run` off and venue status readable ✓ · 5. window 09:46–15:30 ET
(`start_min` 16.0, `end_min` 360.0) ✓ · 6. drive log: no row for 2026-09-21, limit
8/day, refire needs a 30-minute gap **and** a changed move ✓ ·
7. **a bar stamped exactly at 09:30 and a print no older than 780s — UNKNOWABLE
until the feed delivers** · 8. **|move from open| ≥ 0.30% — UNKNOWABLE**, and note
TSLA's opening bars average 35.8 bp, so this is decided by well under one bar ·
9. `accuracy.is_tradeable` ≥ 0.60: **0.708** ✓ · 10. `min(0.55, level ceiling)` ≥
`act_threshold` 0.40: passes at L4 (1.0) and L3 (0.75), **fails at L2/L1/L0 where
the ceiling is 0.0** · 11. `select_contract`: DTE 1-45, correct side, not RICH,
decay under ceiling, |delta| 0.08-0.65, mid ≥ $0.50, spread ≤ 5%, OI ≥ 200, and
**`ask × 100 ≤ $125` lab budget** · 12. reprice and `entry_limit` non-None ·
13. `sized_for_level` → 1 contract · 14. the eighteen risk rules · 15. the
session-end flatten window and the 30s cycle deadline.

**MEASURED, the tightest gate by a wide margin is the $125 lab budget.** Stage
counts on the live book: calls 511 in the DTE window → 272 right/standard → 161
pass delta → 108 pass liquidity → **4 inside the budget**. Puts 511 → 239 → 141 →
90 → **4**. That 96% cut, not the greeks, is where *"no contract in the nearest
expiries is inside the lab budget"* comes from.

**MEASURED**, `signal_desk` / `mean_reversion`: 1. enabled ✓ · 2.
`real_money_refusal` — paper ✓ · 3. **RSI ≤ 30 or ≥ 70 — live RSI is 55.0, NO
VIEW** · 4. `is_tradeable` 0.708 ✓ · 5. raw reading ≥ 0.40 (any firing RSI clears
it) · 6. rows on the chosen side exist · 7. **the scored product must clear 0.40 —
`conviction × flow × precedent × regime × gamma × data` (`decision.py:691`), not
the 0.728 headline.** With precedent, regime and gamma all 1.0, flow at its 0.95
ceiling and data at the live 0.708, a 0.728 reading scores **0.490**. It clears,
but not by much: a data-quality dip to 0.60 puts it at 0.415 · 8. `ask × 100 ≤
$248.48` · 9. reprice / `entry_limit` / friction · 10. size 1 · 11. the eighteen
rules · 12. flatten window and deadline.

### 2f. The two real holes on the money path

**Hole 1 — R2 sizes the ORDER and never the resulting POSITION. MEASURED, and it
already cost a 47%-of-float breach.**

`RuleContext` (`rules.py:49-57`) carries account, config, now, asof and two IVs.
`AccountState` (`order.py:104-158`) carries `open_positions` as a **bare count**
with no per-contract exposure. `quantity = 1` is hardcoded at `decision.py:722`.
So three separate one-lot intents for the same contract each pass the $248.48 cap
independently — $152, $155, $159, all inside a $248 cap, together **$466 against a
$993.92 float = 46.9%**, against a 25% rule. Nothing else catches it: R15's
`max_total_exposure_fraction` is 0.95 and `max_concurrent_positions` is 5.

**This is the one unambiguous defect on the path that trades, and it sits under
97% of the bot's entire recorded profit.**

**Hole 2 — both money paths depend on ONE 5-minute bar vendor, with no live
fallback and no place on the capability ladder. MEASURED.**

`app.py:3161` fetches bars from `StockAnalysisIntradayClient`; the Yahoo fallback
at `app.py:3187` is gated on `yahoo_allowed()`, which is False (Yahoo publishes a
blanket `Disallow: /`, and the standing rule disables such sources). `_register_sources`
registers only `NEWS_SOURCES + CHAIN_SOURCES`, so **no bar source appears in
`/api/health`'s 28 rows**. If the series goes absent or older than
`STALE_BAR_LIMIT_S = 900`, `dashboard.intraday` becomes None and `read_regime`
returns None: `opening_drive` reports *"no bar stamped at the official open"* and
`mean_reversion` returns None. **The ladder stays at L4/L3 throughout and nothing
declares a degraded state.** The failure mode is silence, not an alarm — which
CLAUDE.md §6 names as the thing to supervise for.

It is healthy right now. It is still the closest thing to a single point of
failure on the money path.

---

## 3. Enhanced or degraded versus Friday — per proposer

**Short answer: neither proposer was degraded, and none of the four merges earned
a dollar. Two of them (C, E) are correctness; one (D) is reporting; one (A) is
sourcing. The enhancement the record actually calls for is still unmerged.**

**MEASURED, decisive on money**: the `fill` ledger holds 26 rows, latest
2026-09-18T18:52:58Z. The four merges landed 2026-09-20 09:04-09:12. **Zero filled
orders postdate any of them.** Every "earns more" claim about today's merges is a
counterfactual about a session that has not happened. They are labelled below
accordingly.

| block | touches a money-path input? | verdict |
|---|---|---|
| **A** — news sources | No | **NEUTRAL.** Only non-critical sources. `_register_sources` makes `critical = spec.critical AND spec.enabled`; the only critical source is `cboe_delayed`. A degraded news source can cap the ladder at L3_REDUCED and never lower, and **L3 costs these paths nothing** (size floors at 1 contract, and the 0.75 ceiling sits above both 0.55 and 0.728). 20 of the 32 recorded decisions already ran at L3. |
| **C** — session-aware staleness | **Yes** — the ladder ceiling and `may_open` | **CORRECTNESS, not EARNS_MORE.** Real and worth keeping: a ladder that reads a weekend as a dead feed is exactly the failure CLAUDE.md §2 already paid for. But two corrections to how it was reported. **(i)** It does **not** lift L0: `health.py:531-534` returns L0_HALTED on `not market_open` *before any source health is read*. Live proof, post-merge: `/api/status` level **L0** while `/api/health` shows `cboe_delayed` healthy at effective staleness 0.0. Sunday's inability to enter is the shut market, not the staleness bug. **(ii)** The genuine pre-C exposure at Monday's open is **~3 minutes** (INFERRED): `cboe_delayed` polls at 60s and publishes a ~23s-old stamp, `cycle_seconds` 60, `upgrade_confirmations` 2, so the pre-C ladder recovers around 09:33 — thirteen minutes *before* `opening_drive`'s 09:46-09:58 window. It would have bitten `signal_desk` only, and exits run throughout because L2's `may_close` is True. |
| **D** — learning record | **Yes** — `path_performance` feeds `earned_confidence`, which gates `opening_drive` | **NEUTRAL today, REPORTING.** Its only `app.py` change wires a read-only ledger connection into the learning loop. `earned_confidence` has exactly one caller (`app.py:2051`, `opening_drive` alone) and returns the prior unchanged below n=30 — and both paths are at n=8 and n=4. Its restatements are visible and correct in the live API (mean_reversion $710.17 → $228.67; opening_drive −$56.32 → −$59.64). **Note**: `~/.trading-bot/calibration.json` at rest still reads 710.17, `updated_at` 2026-09-18. It will correct on Monday's first calibrate. Do not describe it as corrected at rest until the file has changed. |
| **E** — greeks priced when quotes were struck | **Yes** — the delta both paths filter on, and `signal_desk.py` itself | **NEUTRAL, and now measured rather than argued.** End-to-end A/B on the live book: `select_contract` picks the **identical contract in both directions** pre- and post-merge (TSLA260923C00382500 / TSLA260923P00347500, deltas differing by 0.0004). Zero rows cross the 0.08-0.65 band or the theta ceiling under an in-session re-pricing. On the full 4,720-row Cboe book the 161 newly-refused IV solves leave the in-band count at 1,375 either way — a fabricated 1e-4 IV already put every one of them at \|delta\| ≥ 0.9610, so the change swaps a 0.96 rejection for a 0.0 rejection. And across **1,542,182 recorded Nasdaq rows** (949,288 of them in the traded band) the stricter vega gate refuses **zero**. |
| **B** — **not merged** | **Yes, both halves** | **Split it.** Its **R2 per-position cap** is a pure enhancement and closes Hole 1 — merge it. Its **`carried_by` relabel** silences the only path with a positive record: see §4. |

**Per proposer, against Friday:**

- **`opening_drive`: UNCHANGED.** No merge touched `opening_drive.py`
  (`git log --since=2026-09-19 -- src/tbot/compute/opening_drive.py` is empty), it
  never calls `score_contract`, and Block E's greeks select the same contract.
- **`signal_desk` / `mean_reversion`: UNCHANGED in behaviour.** Block E edited
  `signal_desk.py` (an `iv_known` guard on recorded metadata) and Block D changed
  numbers it does not read. Nothing altered a gate it passes through.
- **Not degraded anywhere I could trace, and not measurably enhanced either.**

---

## 4. The chart-cap decision

### The arithmetic, corrected

The framing I gave earlier ("0.32 against a 0.40 bar, so the ratio must be ≥ 1.00")
was **wrong in a way that matters**: an operator acting on it would destroy the
stated invariant *and still get zero trades*.

**MEASURED**, where the cap actually binds: **not** at `signal_desk.py:187`.
`cleared = reading.confidence >= act_threshold` is computed on the **raw** reading
(0.760), and is True with or without a relabel. The cap binds one gate later, at
`sig.is_actionable` inside `score_contract`, where
`confidence = min(1.0, conviction × flow × precedent × regime × gamma × data)`
(`decision.py:691`) is applied **after** the cap.

Live pairing, **MEASURED**: `act_threshold` 0.40, `dry_run` false, configured
0.35, `CHART_CAP_RATIO` 0.80 → `effective_chart_cap = min(0.35, 0.32) = 0.32`.

So clearing needs `cap ≥ act_threshold / (flow_max × data_score)`, with flow
capped at 0.95 (`FLOW_RUNGS[0]`):

| data score | break-even cap | break-even `CHART_CAP_RATIO` |
|---|---|---|
| 1.000 (perfect) | 0.4211 | **1.0526** |
| 0.841 | 0.5008 | **1.2520** |
| **0.708 (live now)** | **0.5948** | **1.487** |

Executed against the repo venv at data 0.841 and the most favourable contract:
ratio 1.00 → confidence 0.3196, **hold**. Ratio 1.00 at a *perfect* data score →
0.3800, **hold**. Ratio 1.26 → 0.4027, **buy**.

**The conclusion is not "the ratio must be 1.00". It is that the ratio is the
wrong knob.** There is no fixed break-even at all: it moves from 1.05 to 1.49 with
the day's data quality. Any ratio you pick is silent on a bad-data day and above
the bar on a good one.

### The chart path's actual record

**MEASURED**, and this is the part that decides it:

- The relabel reaches **4 of 13 round trips**, not 13. `opening_drive` makes zero
  calls to `score_contract`/`rank_contracts`; the cap cannot touch its 9 trips.
- Those 4 trips are `mean_reversion`: **+$228.67**, which at proper position size
  is **+$62.84** (one lot instead of three), and which is **2 independent events**
  — one loss and one winner — on **one day**, inside **six minutes**.
- The path the relabel *spares* is `opening_drive`, at **−$59.64** over 8 trips.

So the relabel, applied alone, would silence the only path with a positive record
and leave the loss-making one running. That is the degradation the operator
objected to, and the objection is correct on the measurement.

### The defensible number

**There is no defensible ratio.** Here is the defensible answer instead, and it is
a number:

> **Do not change `CHART_CAP_RATIO`. Merge Block B's R2 position cap alone. Hold
> the `carried_by` relabel until `mean_reversion` has reached the sample floor —
> which is 26 more graded round trips, and at the current firing rate that is the
> defensible unit of waiting, not a ratio.**

The reasons, in order of weight:

1. **At n=2 independent events against a floor of 30, neither lifting nor keeping
   the cap is supported by evidence.** (MEASURED. `/api/learning` already says so:
   verdict `insufficient`, `needs: 26`.) Picking a number now is picking it from
   one morning.
2. **The choice is at least four-way, not binary** (DOCUMENTED, in the code the
   argument cites): (a) the ratio, (b) the `configured` ceiling inside the `min()`,
   (c) `live_money`/`dry_run`, which lifts the cap to 1.0 outright, and (d) the
   **readiness-gate promotion** that `CHART_CAP_WHEN_LIVE`'s own docstring names as
   the intended mechanism — *"the chart cannot open a position on its own **until
   the readiness gate has promoted it**."* Route (d) restores the path on evidence
   without touching the invariant, and it is the route the design already
   contemplates.
3. **Say out loud what deferring costs**, because it is not free:
   `path_performance["news"]` keeps taking credit for four trades no headline
   touched, and one chart read keeps counting as two independent witnesses beside
   `chart_path` in any caller that passes a regime. Those are **reporting**
   defects, not money ones — but they are real, and they are the honest price of
   holding the relabel.

### One more, adjacent and MEASURED

The same default causes a second mislabel. `mean_reversion` and `macd_cross` build
their readings with `confidence.explain(...)` and never pass `carried_by`, so they
inherit its default `"news"` (`confidence.py:595`). `momentum` and `negative_gamma`
do **not** have this problem — they carry `carried_by="chart"` via
`chart_only_reading` and **are** held at 0.32 today (verified through the real
`combine_paths`: 0.7180 → 0.3200). So the escape is two signals wide, not four, and
the fix is one keyword at two call sites — **not** an addition to
`INSTRUMENT_READ_BY`, which no consumer keyed on a signal name ever reaches.

---

## 5. What would earn more, ranked by evidence — and what would lose money

Ranked by the operator's stated goal: **money**. Where something is a reporting
improvement rather than a money one, it says so.

### Rank 1 — Establish whether the Webull paper venue's fills are reachable on a real venue. **MEASURED gap, potentially the whole P&L.**

**This is the single largest unverified assumption in the +$103.95, and it is
larger than every other item on this list combined.**

**MEASURED**, all 26 fills, `fill` joined to `order_events.limit_price`:

| | |
|---|---|
| buys filled at or below their own limit | **13 of 13**, median **−16.5%** |
| sells filled at or above their own limit | **13 of 13**, median **+29.7%** |
| whole ledger **at fill prices** | **+$103.95** |
| whole ledger **at the bot's own limits** | **−$625.05** |
| Friday's c38 at fill prices / at its own limits | +$241.00 / **−$68.00** |
| total sell-side price improvement | **+$384.00** |

Twenty-six of twenty-six on the favourable side. CLAUDE.md §4 requires a simulator
*pessimistic by construction* — cross the spread, cap at displayed size, charge
fees the paper venue does not. **This one is the opposite on every single fill.**
INFERRED mechanism: the decision book is ~15 minutes behind the venue's book, and
the lifetime P&L of this bot is that latency gap being closed at fill, on both
sides. It will not survive a venue that fills at the limit.

**Cost to check: near zero.** It changes no code. It decides whether anything else
here is real.

### Rank 2 — Merge Block B's R2 per-position cap. **Risk control that COSTS $165.84 on this record. Do it anyway.**

Closes Hole 1 (§2f): the 46.9%-of-float breach that the 25% rule did not catch.
**MEASURED**: it removes lots 2 and 3 of c38, taking the recorded tier from
+$169.03 to **+$3.19**. That is the honest framing — it is not an earner, it is
the 25% you set actually meaning 25%, and it is the one half of Block B that is a
pure enhancement.

Scope, **MEASURED**: add per-contract held exposure to `AccountState` (both
producers), have R2 test `held_cost(occ) + intent.net_debit` against the cap.
Guard it with a test named after the mistake —
`test_three_lots_one_minute_apart_cannot_exceed_the_position_cap`.

**Do NOT bundle the N>1 sizing formula with it.** It is not needed to close the
breach (at a $248.48 cap and a $152 contract, N = 1 anyway), and it collides with
R7: the daily friction budget is 5% of $993.92 = **$49.70**, `round_trip_friction()`
multiplies by quantity, and measured friction is $15-46 a round trip — so N=3
charges $45-138 against a $49.70 day and refuses the second trade. Sizing trades
lot count for trade count, silently. Measure that before building it.

### Rank 3 — Stop the exit trigger comparing a venue fill price to a delayed-book bid. **Correctness with a traced money consequence.**

**MEASURED**: `engine.py:1808` passes `entry_price = pos.avg_cost` — the venue's
live fill — and compares it to a `sellable` derived from the **delayed** book.
That is a cross-source comparison on the one decision that closes a position
(CLAUDE.md §2: *never mix sources inside one snapshot*). Three traced instances:

| date | contract | the bot's stop said | live change, same instant | realised |
|---|---|---|---|---|
| 09-17 14:02 | TSLA260921P00347500 | "−73% on the bid" | −34.1% | −$28.08 |
| 09-18 14:13 | TSLA260921C00375000 | "−60% on the bid" | −13.8% | −$12.08 |
| 09-18 14:55 | TSLA260921P00355000 | "−55% on the bid" | **+0.0%** | −$0.08 |

The last is the clean case: bought $0.64, sold $0.64 **sixty seconds later**, on a
book claiming −55% while the option's live transacted price had not moved.

Two honest qualifications. **(i)** The fully attributable cost is small — $0.08
plus two spread crossings on that one round trip; the other two positions were
genuinely down 34% and 14%, and whether holding would have been better is
unknowable at n=13. **(ii)** The −55% reading is *not* a bad quote: it is the
bot's own documented one-sided lower bound, correctly computed
(`freshmark.BOUND_PAST_MAX_MOVE`, reproduced to the cent — bound 0.29540, printed
−54.62% and −53.84%). **Do NOT "fix" it with a sanity gate that refuses a stop far
from the last fill** — that disables the bound on exactly the cycles it exists for,
a failure `freshmark.py:396-404` records as an $87 difference on one trade, 17% of
the float.

**The real asymmetry to fix is between entry and exit.** `should_exit` acts on the
bound in full; `entry_limit` discards it (`marketview.py:700-703`: `needed =
mark.value + half; if needed <= base: return EntryLimit(price=base,
basis="recorded", shift=0.0)`). Recorded consequence: the bot offered $1.04 for a
contract its own mark, on that same cycle, valued at $0.2954 — then stopped it 60
seconds later against that same $0.2954. **The invariant being violated is: the bot
must not buy at a price it would immediately stop.**

### Rank 4 — Record the limit-to-fill residual, and populate the refusal ledger. **Instrumentation. It is the only route to deciding whether faster data is worth buying.**

**MEASURED**: every order already carries both its limit and its fill, and nothing
computes or stores their difference. And `rejection` has **5,026 rows with
`rule_code` NULL and `detail` NULL on every one** — so opportunity cost is
untraceable from this database. That NULL ledger is precisely why earlier
validations concluded "faster data cannot be shown to have cost anything": the
instrument is blank, not the effect.

One column and one backfill turns "I could not isolate it" into a measurable
series. **Reporting only today, and the highest-value reporting item on the list.**

### Rank 5 — Make the ladder auditable, and put the GEX verdict where the operator can see it. **Reporting only, both.**

**MEASURED**: the `capability_event` table holds **0 rows**, and
`grep -rn capability_event src/tbot --include="*.py"` finds **no writer**. The
ladder's level is never persisted, so no claim about what level the bot was at on
any past date can be checked against its own record. That is CLAUDE.md's *"built,
tested and never called"* defect sitting under the subsystem that gates both money
paths. Fix it before any future ladder claim is treated as evidence.

Alongside it, the one GEX change that is money-neutral and answers the operator's
actual question: pass `gamma=view.gamma` into the signal desk **for recording
only**, so `ContractSignal.gamma_factor` and its reason travel onto the journal row
instead of reading *"no gamma regime read supplied"*, and surface the live gamma
regime and `negative_gamma`'s per-cycle verdict on the dashboard. Today it would
read: *dealers are long gamma, stay quiet.*

Two smaller reporting defects found in passing: `web/api.py:199-200` hardcodes a
GEX string from 2026-09-04 (*"spot 1.0% above the $348.26 flip"*) while the live
flip is $357.73 and spot is 1.86% above it — a dashboard that looks fine while the
number is sixteen days old; and `regime.py` gates on `MIN_BARS = 200` while its own
refusal message claims 250 are needed.

### Rank 6 — Reach the sample floor, and clamp `opening_drive` to the shape that was actually measured. **Evidence-proportionate, not a deletion.**

**MEASURED**: 12 recorded trips against a floor of 30, 3 trading days against a
floor of 15. At the current rate the floor is ~17-18 more recorded trips away —
weeks, not years. That is the real unlock, and nothing on this list substitutes
for it.

**Do NOT demote `opening_drive` to shadow.** It produced observations on 4 of 4
trading days, it is the only clock-fired path, and at n=8 with Wilson [7.1%,
59.1%] — an interval that contains 50% — there is no basis to kill it.
`earned.py:148` states the design reason in the operator's own terms: *"A strategy
capped to nothing below the floor can never reach the floor."*

**Do** apply the clamp the repo already wrote and already justified: on paper, set
`opening_drive_max_fires_per_day` to **1** and `opening_drive_end_min` to **28.0**,
matching `PROD_CEILINGS`. **DOCUMENTED**: that is the strategy as designed and as
measured — one contract, once a day. Live paper runs it at **8 fires/day over a
09:46-15:30 window**. The clamp cuts daily exposure roughly 7x and preserves one
graded observation per day, which is the whole reason the path exists.

### Rank 7 — Decide the $900/day premium budget deliberately. **UNCLEAR sign; decide it, don't drift into it.**

**MEASURED**: R16 refused 100 candidates on Friday, *"would spend $988 today, over
the $900 daily budget"*, on a $1,000 float and $1,103.95 equity. A $900/day premium
budget on a $1,000 account means *spend the whole account every day*. It bound at
$988 after nine entries and will bind again on any Monday that looks like Friday.

**Two corrections to how this has been reported.** (i) The "$2,731 of losses R16
avoided" figure is **not money** — it is 100 **mutually exclusive** one-lot
alternatives summed as if additive, which assumes the account could buy ~$11,000
of premium on a $1,104 float. The realizable counterfactual is **one to three more
lots, roughly −$27 to −$80**. (ii) All 100 rows are the **same put** over one
197-minute window on overlapping 2-hour holds — about **2 independent
observations**, not 100. Never publish the pooled figure as a recorded one.

What that data *does* support: **$466 of the $900 budget (52%) went to three lots
of one contract filled one minute apart.** The binding waste on Friday was
**concentration, not looseness** — which points back at Rank 2, not at R16.

### What would LOSE money — do not do these

1. **"More trades via a lower bar."** `macd_cross` is the only signal recording
   readings at all: 30 rows, confidence **0.206-0.261** against a 0.40 bar,
   `acted_on = 0` on every one. Its own docstring records **42.6% over 136
   observations against a 48.7% base**. Lowering the bar to let it act funds a rule
   its own measurement says is below its base rate. (And those 30 rows are a rule
   plus its exact mirror, one correct per pair by construction, sampled one minute
   apart on a 5-minute horizon — they carry the information of far fewer than 15.)
2. **Passing `gamma=view.gamma` into the signal desk as a live factor.** Gamma is
   one read of the **whole book**, identical across every row, so it cannot reorder
   candidates — and its ceiling is exactly 1.0. The only possible effect is
   multiplying candidates by 0.90 and pushing some below the bar. At Friday's
   measured POSITIVE regime it would have charged 0.90 against all four
   `mean_reversion` trades. **A trade-suppressor, not a money-maker.**
3. **Passing `regime=view.chart` into the signal desk.** Every `lab_signals`
   reading already folds the chart in; `_one_per_instrument` (`conviction.py:378-393`)
   exists because that exact mistake measured 0.80 + 0.776 → 0.955, *"one instrument
   read twice and treated as two witnesses."*
4. **Block B's `carried_by` relabel on its own.** §4. It silences the only path
   with a positive record.
5. **Adapting `earned_confidence` below the floor.** At the current rate it would
   return **0.142** for `opening_drive` and silence 9 of 13 trips — the same
   degradation by another route.
6. **Tightening the exit check interval.** 3 of the 4 targets fired within 7 points
   of +50%; the one that overshot (+122%) is **the largest winner in the book**
   (TSLA260921P00355000, 0.82 → 1.91, +$108.92). A tighter check sells it near 1.23
   instead of 1.91. And you cannot cut overshoot below the age of the price you are
   reading: the cycle is 60s and the mark is 900s old.
7. **Synthesising `OI + 0.5 × volume` to "correct" the flow denominator.** The T-1
   snapshot omits the day's *closing* trades as well as its opening ones, and on a
   contract expiring tomorrow closing flow dominates — the sign of the error is not
   established. CLAUDE.md §2: *missing data must never become invented data.*
8. **Raising the 30s cycle deadline** before chain-fetch latency is measured. The
   truncated cycles ran 30.0-50.3s with the chain fetch alone taking 22.0-33.8s; a
   longer deadline pushes the cycle past the 60s cadence. And truncation is a
   **deferral, not a loss** — it drops the tail of a ranked list, entries only,
   never an exit, and the one traceable instance re-fired 38 seconds later and lost
   $6.08.

### On the exit ladder, since it keeps being nominated

**MEASURED**: there is no detectable exit edge. The paired study is 0.45 SE from
zero, or **0.09 SE excluding degraded windows**, refuses to publish on its own
terms (*"NO FINDING: price tier is 'mixed_sources'"*, *"VERDICT: INSUFFICIENT. 11
round trips against a floor of 30"*), and its ladder arm carries a disclosed median
$10/contract per-decision information advantage the live bot did not have.

The "exits beat holding to the 2-hour horizon by +$218" claim does not survive
either: its 9 matched rows are **3 independent windows** by the repo's own
`independent_n`, its sample excludes the four earliest trips (all losers, −$170.32)
purely because the shadow loop did not exist yet, and **+$233 of the +$218 is the
one contract counted three times**. Excluding it, the mean is **−$2.50, t = −0.17**.

What *is* measured about the exits: the **trigger** is accurate (the
freshmark-corrected mark implied 2.33 / 2.44 / 2.38 against live fills of 2.27 /
2.44 / 2.36 — within 3%), while **`exit_limit` discards that correction** and
priced the orders at 1.71 / 1.86 / 1.82, **25-27% below what its own trigger said
the position was worth**. A correct trigger paired with a limit that throws the
correction away is the defect worth naming. Measure the two separately.

---

## 6. What could not be verified

1. **Whether the Webull paper venue's fill prices are reachable on a real venue.**
   I did not check them against an independent live NBBO. "Live" here means "the
   price the venue transacted at". This is Rank 1 and it is the largest open
   question in the entire record.
2. **Whether either path has an edge, in either direction.** n=8 and n=2-4 against
   a floor of 30; 3 trading days against a floor of 15. `opening_drive`'s Wilson is
   [7.1%, 59.1%] and its per-trip mean is −$7.45 with SE $17.82 (t = −0.42) — a sign
   that flips on one observation in eight. **INSUFFICIENT, in both directions.**
3. **Live intraday behaviour of anything here.** The market has been shut 54 hours.
   Every reading is Friday's close replayed through today's code. The flow
   saturation in particular will look different at 09:35 Monday, when the numerator
   is five minutes of volume against the same T-1 denominator.
4. **Whether the pre-Block-C ladder would still have been at L2 at Monday 09:46.**
   INFERRED at ~3 minutes of exposure, for `signal_desk` only. Not measured, and
   unmeasurable retrospectively because `capability_event` has no writer.
5. **The `−2% to −6%` premium expectancy in `opening_drive`'s docstring.** It is
   attributed to the operator's own research with **no primary source in the repo**.
   It should not be quoted as a measurement until that source is in hand.
6. **The exact `assess_data` curve for the Nasdaq book**, and therefore the precise
   `data_age_s` at which the 0.60 `is_tradeable` floor is crossed. The ~977s figure
   quoted in `_opening_drive_intents` is measured on the captured Cboe book. The
   live reading is 0.708 at an **assumed** 900s age (`age_is_measured: false`).
7. **Why the fill at 2026-09-18T16:52:10 (contract 32) has no `decision` row within
   eleven minutes of it.** The 9/4 split reconciles; that one entry's decision row is
   not where I expected it.
8. **Whether the chart-cap leak on `mean_reversion` and `macd_cross` is an
   oversight or intentional.** The docstrings argue forcefully for the invariant, but
   the signal registry was extended without extending the labelling, and I found no
   test naming the omission either way.
9. **Whether `mean_reversion`'s reconstructed RSI series matches any third-party
   vendor.** The bot's own emitted confidences invert to RSI 20.64-20.69 and
   18.83-18.89 — *falling* into the buys. An earlier reconstruction claiming a
   *rising* 20.23 → 25.65 → 31.01 does not reproduce either recorded confidence and
   should not be cited.

---

## Closing, in the operator's terms

> *"My aim was to make money. For that we cannot just depend upon the news. We have
> to do with all the different items."*

**The architecture already matches that, and has all along.** Eleven independent
reads run every cycle; news enters only as one multiplicative factor; the two paths
that trade read the chart, and GEX is wired, live and correctly silent because the
gamma regime is positive. **The gap was never coverage. It was that I kept
reporting the one proposer that has never traded.**

What the record actually says, after this revalidation:

- At correct position sizes, **12 recorded round trips across 3 trading days have
  produced approximately $0**.
- The path that fires most (`opening_drive`, 28 of 32 decisions) is at **−$59.64**.
- The path that made the money (`mean_reversion`) is **two events on one morning**,
  and 97% of the profit is one contract bought three times inside two minutes in
  breach of a cap.
- The fills themselves — 26 of 26 on the favourable side of the bot's own limit —
  are the largest unverified assumption in the whole result.

**None of that is a reason to stop. It is a reason not to believe anything yet.**
Seventeen or eighteen more recorded round trips reaches the floor at which any of
these questions becomes answerable. Until then the correct output is the one the
system already prints about itself: *insufficient*.

**Profit is not promised here, and nothing above should be read as promising it.**
