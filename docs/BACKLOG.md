# Backlog

What is still to be done, who has to do it, and what it is worth. Every state
below was verified against the running system on 2026-09-18 rather than
remembered.

`docs/gaps.md` records what is *wrong* and why. This records what to *do*.
Nothing is listed here without an owner and a next action.

---

## 0. 🔔 THE TRIGGER — what to build the moment real-time keys land

**Operator, 2026-09-21:** *"Whenever I give you the real-time API keys for
real-time data, then you have to implement this."*

**This item does not start until a trustworthy live price exists.** Not "is
scheduled after" — *does not start*. The gate is item 1 below, verified by
measurement, not by a key being present in `.env`.

### The gate, and how to know it has opened

1. Keys in `.env`: `WEBULL_DATA_APP_KEY` / `WEBULL_DATA_APP_SECRET` are still
   the 21- and 24-character placeholders beginning `<`. The trading key is real
   (35 chars); the data key was never filled in.
2. **Measure, do not trust the label.** Fetch an option snapshot and read BOTH
   `delay_minutes` AND `quote_time` against the wall clock. A stamp beats a
   label. If `quote_time` is seconds old, it is real-time; if ~900s, it is not.
   The `delay_minutes: 15` already on record was measured on the **free tier,
   against the sandbox**, and our own notes warn the sandbox may ignore account
   entitlements — so it settles nothing about a paid production key.
3. Confirm `/api/freshness` flips `correction_available` to **true** and
   `shifted_count` above zero. Until it does, the mark is still ~$30 wrong and
   nothing below may be built.

### Then build, in this order — see `docs/SPEC-adaptive-resting-exit.md`

| # | What | Why it is gated |
|---|---|---|
| **T1** | **The climbing stop.** Rest a stop at the venue on entry; every cycle, if the price makes a new high, **raise it. Never lower.** It fills on a real reversal. | Webull has **no native trailing stop for options** — probed: `417 invalid trailing_type` — so we compute the trail. A trail is only as good as the price behind it. |
| **T2** | **Amend on a corrected mark** — raise the resting price when the evidence extends, move it nearer when momentum fades. `replace_order(account_id, modify_orders, client_combo_order_id)` exists and is the mechanism. | Same gate. |
| **T3** | **Partial exits** — sell one lot at the target, let the rest run. Banks the certain gain, keeps the upside, and settles the either/or without a prediction. | Needs `quantity > 1` (C1), itself unblocked by tonight's per-contract cap merge. |

### The measurement that decides the shape — and it inverted the obvious answer

Every sell in the record, scored against the recorded book for the **two hours
after** we sold:

| exit type | left on the table | and |
|---|---|---|
| the 4 **TARGET** exits | **+$42 in total** | sold within pennies of the local top every time |
| the **STOP** exits | **+$290** | *and lost $194.48 on top — 0 wins in 6* |

Worst single case: `TSLA260921C00375000` stopped at **$0.75**, traded **$1.91**
within two hours — **sold at 39% of what it reached, 55 seconds after entry.**
Runner-up: `P00355000` stopped at $0.64, reached $1.48.

**So the fixed +50% target is NOT the leak. The stale stop is.** Those stops
fired on a 15-minute-old bid, at the bottom of dips that had already reversed on
the live tape. Raising the target would have earned $42 and risked $349.

### The one measurement that makes this non-negotiable

At **10:14 on 2026-09-21** the bot displayed **$1.14** while the real price was
**$0.90**. A stop trailed against that mark would have ratcheted to a high that
never existed, then fired on the way "down" from a phantom — stopping you out of
a position that had not moved.

**Live underlying → corrected mark → safe to trail.** In that order, and the
order is not negotiable.

**Do not build T1-T3 early and ship them disarmed.** Code that waits to mislead
someone is worse than no code; the standing-sell switch reached nothing for four
days while the dashboard reported `armed: true`.

---

## 1. Webull real-time option data — **scheduled, end of week commencing 2026-09-21**

**Worth:** the largest correctable error in the system. The option book is 15
minutes stale, and TSLA moves a median **0.237% / $0.86** in 15 minutes (p90
**0.761% / $2.76**, measured over 187,799 windows). Through the watchlist's own
deltas that is **~$21 of mispricing per contract, against a $3.00 round-trip
spread** — the staleness error is seven times the friction the bot optimises
against.

**Price, corrected 2026-09-18:** OPRA Real-Time is **$2.99/month**
non-professional, **complimentary in any calendar month the account trades
options at least once**. This bot placed 24 option fills in September, so the
realistic cost is **$0**. (An earlier "~$10–15/mo" note in `gaps.md` was an
estimate and was wrong.)

| # | step | owner | state |
|---|---|---|---|
| 1.1 | Complete the in-app OPRA questionnaire — Markets → stock → Options → Options Chain → "Get Started". Answer **non-professional**; professional is $45/mo. | **operator** | not started |
| 1.2 | Re-read `delay_minutes` on `get_option_snapshot`. **15 → 0 means the entitlement reached the API.** | either | **blocks 1.3** |
| 1.3 | Write `src/tbot/data/webull_chain.py` — nothing in the data layer reads a Webull quote today | claude | blocked on 1.2 |
| 1.4 | Register it in the chain router so it competes on measured quality every cycle | claude | blocked on 1.3 |
| 1.5 | Test asserting `delay_minutes == 0` and that `age_is_measured` becomes True | claude | blocked on 1.3 |

**Do 1.2 before 1.3.** The credentials point at `api.sandbox.webull.com`, an
entitlement bought on a real account may not reach the sandbox, and there is no
endpoint to ask — `/app/subscriptions/list` returns 404. The test is free; the
adapter is not, and could be built for a feed this account cannot receive.

**Already available on the FREE tier**, verified live: `bid_size`/`ask_size`
(closes §1.2 — the reason all 12 round trips are one-lots and position sizing
has never been exercised), `quote_time` (makes staleness measured rather than
assumed, half of §1.1), vendor greeks, and a **$2.00 round-trip spread against
the $3.00 the bot's own chain assumes**.

---

## 2. Step 7 of the standing sell — **armed 2026-09-18, and the venue refused**

**Deferred to the prod cutover by the operator. Owner: claude at that point.**

Armed on this host via the launchd plist (`TBOT_PROTECTIVE_ORDERS_ENABLED=true`),
**not** by changing the shipped default — `DEFAULTS` stays `False` so CI,
containers and fresh installs remain disarmed, and
`test_the_protective_switch_ships_off_and_is_overridable_by_name` still passes.
Arming is a host action, the same rule `TBOT_ALLOW_WEBULL` follows.

**What we learned, which is the point of having armed it.** It attempted a real
placement on a live position and logged:

    NO STANDING SELL for TSLA260921P00355000: the venue answered none to a
    placement under a7a8530616a631c99a25b15f2fcbc283. The position is closed by
    this process's own exit

This is the first order ever attempted through the adapter, and it is exactly the
caveat `broker/webull.py` predicted: the venue's field names for a working
order's status are read through **alias lists** rather than from an observed
response, and anything unrecognised is treated as non-terminal and unfilled,
never as a fill. We now have an observed response and it is not one the aliases
recognise.

The bot behaved correctly: it refused to claim protection it does not have,
raised an alarm, retried the next cycle, and stated that the position is covered
only by its own in-process exit. A version that shrugged and reported
"protected" would have been the dangerous outcome.

**Open question for prod:** is it the sandbox refusing stop-limit orders, or an
unrecognised response shape? Diagnose against `api.webull.com` rather than
`api.sandbox.webull.com`, since the sandbox may not support the order type at
all.

**Already correct and worth keeping:** the stop RATCHETS. It is priced at
`-stop_fraction` of `max(entry, mark)` — the same 50% `should_exit` cuts at — so
a position that runs has its stop pulled up behind it, and a retrace can never
lower it. The operator asked whether the sell price updates with the market; it
does, by design, once it can actually rest.

---

## 3. Prod cutover

**Owner: operator decision, claude to execute.** Not urgent while the profile is
`paper`, and it must not be done silently: these are the two controls that stop
real money.

| setting | now | prod ceiling |
|---|---|---|
| `profile` | `paper` | `prod` |
| `drawdown_halt_fraction` | 0.80 | **0.30** |
| `kill_switch_daily_loss_fraction` | 0.50 | **0.30** |

`PROD_CEILINGS` clamps these automatically when the profile flips, so the risk
is not forgetting them — it is flipping the profile without intending to.

---

## 4. `friction_paid` — 4 commits unmerged

**Branch:** `worktree-wf_4537351e-809-2`. **Owner: claude.**

One genuinely new field (`friction_paid`, so the spread is not charged twice)
plus three commits of work that `main` has since reimplemented independently.
Merging produced **10 conflicts across 5 files**, all of them parallel versions
of fixes `main` already has.

Deliberately not rushed: this is the learning loop, where three separate defects
have already been found, and resolving parallel reimplementations at speed is
exactly how the fourth gets introduced. Worth doing deliberately, outside market
hours.

---

## 5. Credential rotation — **operator**

`SUPABASE_DB_URL`, `OPENROUTER_API_KEY` and a Cloudflare token were exposed in a
chat transcript. `.env` is mode 600 and gitignored, and no key has been printed
since, but exposure is not undone by later care.

---

## 5b. News is read 486 times a cycle and persisted zero times — **blocks the shock plan**

**Owner: claude. Free. Do first.**

`news_item` and `news_cluster` have **0 rows**, and
`grep "INSERT INTO news_item"` across `src/` returns nothing. The tables, the
schema and the reader all exist; no writer was ever built. The bot has been
reading ~486 headlines and 299 clusters every 60 seconds for weeks and
discarding every one.

This is the sole blocker on the operator's shock-trading hypothesis
(`docs/PLAN-shock-trading.md`). Price-triggered shock trading is already measured
dead — 42.5–47% continuation against a 53% requirement, and the fade fails out of
sample — but the *news* version cannot be tested at all while no news history
exists. Every day it is deferred is a day of evidence discarded.

| # | work |
|---|---|
| 5b.1 | Writer for `news_item`, idempotent on the `news_id` the schema already defines |
| 5b.2 | Writer for `news_cluster` + `news_cluster_member` |
| 5b.3 | `shock_event` table, and backfill it from the 8 years of bars already owned |

---

## 5c. Mid-session shock detector — **record only** (`docs/PRD-shock-detector.md`)

**Owner: claude. Cheap. Does not trade.**

The bot has no mid-session shock detector: `opening_drive` only ever measures
from the session open, so a 3% spike at 14:00 produces no signal. That gap is
real and the operator identified it.

The *directional* trade on it is measured dead — 42.5–47.2% continuation against
a ~53% requirement, flat across every feature (40.1–45.5% in every bucket), and
none of 316 tested detectors predicts direction. One precursor survived:
pre-market volume ≥8× normal lifts shock-day probability from 9.8% to 42.8%, out
of sample — but it predicts *that*, never *which way*.

| # | work |
|---|---|
| 5c.1 | `compute/shock.py`, fires causally, emits `shock_up`/`shock_down` into `signal_readings` |
| 5c.2 | Pre-market volume ratio as a daily flag |
| 5c.3 | Panel row with its graded record |
| 5c.4 | Falsification test: straddles bought only on precursor bars, ~$8.70 of Databento credit |

It must not trade. `earned_confidence` already refuses any path below 30
independent observations and uses the Wilson lower bound of the real record.

---

## 6. The option chain's own information — the one untested edge

**Owner: claude. Not scheduled.**

Every source of edge tested so far has been measured and found absent: direction
at 2h (~50% over 1,492 out-of-sample sessions), direction at 5 min (0.5019
against a 0.5051 base rate, calibration worse than a coin), 961 rule variants
across six dimensions, volatility mispricing (short by a factor of **ten**),
time-of-day friction, and the convexity of a long option.

What has **not** been tested is the chain's own information — flow, put/call
balance, skew, gamma exposure. The bot collects 4,882 contracts every cycle and
has never mined one of them. It is a different information class from everything
that failed, and the data is already being gathered for free.

The prior should be low. Four false edges have died here, one of them this week.

---

## 7. Databento budget — informational

**$1.96 of $100 spent** (grant is $125; the ceiling leaves $25 in hand).
Estimates have run at exactly 1.00×. Historical only — there is no live licence
on this account and every live gateway refuses, so this money buys research and
nothing for the trading path.

---

## Closed this week, for context

- Venue provenance through the learning loop — **three** separate defects, each
  fixed at the link being looked at while the chain stayed broken.
- `signal_reading` grading, so a bot making 3 round trips a day gathers hundreds
  of independent observations instead.
- A timezone comparison that resolved every prediction inside its own cycle.
- The live price on the header, the buy threshold, a per-contract break-even,
  and three panels that reported an absence without naming its cause.
- The forecast band: 79.66% realised against 80% claimed, verified once on a
  held-out block.
