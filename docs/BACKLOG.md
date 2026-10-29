# Backlog

What is still to be done, who has to do it, and what it is worth. Every state
below was verified against the running system on 2026-09-18 rather than
remembered.

`docs/gaps.md` records what is *wrong* and why. This records what to *do*.
Nothing is listed here without an owner and a next action.

---

**Triage, 28 Oct 2026 post-close — sections 0 through 5c below were written
18-24 Sep and are largely stale.** Re-verified against the live bot, the
live sqlite ledger, and current source, not memory. Full detail:
`docs/audit/research/pre-existing-backlog-triage-2026-10-28.md`. Headline:
- **Closed as already done or superseded:** §1 (Webull real-time data —
  fully built), §0's T1/T2 (met by a different, already-live mechanism —
  the in-process trailing stop + give-back rung on real-time data, not the
  originally-specified venue-resting order), §4 (`friction_paid` — the
  identical double-counted-spread bug was independently and more robustly
  fixed already on `base_tsla`; its old branch, `worktree-wf_4537351e-809-2`,
  is 7 weeks stale and never merged — **recommend abandoning it**, not
  reviving it), §5b.1/.2 (news persistence — writer built, 134,416
  `news_item` rows / 12,680 clusters over 40 days of real data; the actual
  news-vs-shock *study* this was meant to unblock has still never been run
  — a new, separate, not-yet-scheduled research question, not part of this
  item), §5b.3 (superseded by `signal_reading`), §5c.1/.3 (the shock
  detector itself — built, live, record-only, already grading).
- **Safe to build, queued tonight:** §5c.2, a pre-market volume-ratio daily
  flag — record-only, no order, no size, no money.
- **§5c.4 — done, 29 Oct 2026.** Operator approved the spend; executed.
  Real cost **$12.4256**, not $8.70 (the PRD's own estimate) — 1.43x,
  flagged and recorded, not rounded down. The original "30 regime-
  stratified shock dates" referenced by the PRD do not exist on disk
  anywhere (checked four independent ways); a replacement 30-date sample
  was regenerated from the PRD's own stated method and labelled as a
  regeneration throughout. Result: the precursor (pre-market volume
  ≥8x normal) fired on only **1 of the 30 dates** (2020-09-01) — that one
  straddle cleared its cost, +$574.76, but **n=1** is not evidence of
  anything; this project's own floor is 30. **Not claimed:** any edge,
  for or against. One side finding worth carrying forward: this sample
  puts P(precursor | shock) at roughly 3.4%, far below the PRD's own
  P(shock | precursor) of 42.8% — a design note, not a result, for
  whoever next extends this. Full detail, every date, every dollar:
  `docs/audit/research/shock-falsification-test-2026-10-28.md`.
- **Correctly left alone, unchanged:** §0's T3 (partial exits — a risk-path
  change), §2 (standing sell/step 7 — gated on the same prod decision as
  §3), §3 (prod cutover — the bot's own readiness check still fails all 6
  of its own criteria tonight, see `docs/REAL-MONEY-READINESS.md`).
- **Not a code item:** §5 (credential rotation) — an operator action in
  third-party consoles; ask the operator directly.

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

**Added 2026-10-28, operator ask: which DTE horizon is GEX more accurate at —
2-4 weeks, or 4+ weeks?** Relevant directly to the new LONG-TERM strategy
(14-90 DTE, 28 DTE target; see CLAUDE.md section 4, LONG-TERM). Not yet
researched — no file in `docs/audit/research/` answers this; the only GEX
material on disk is vendor background reading
(`docs/audit/research/overnight-and-reversal_lenses/L3_scratch/sources/
spotgamma_gex.html`) and a dead, unwired prototype
(`docs/audit/research/llm-build_scratch/L5/proto/src_fixed/tbot/compute/
gex.py`) from an abandoned LLM-build spike — neither is a measurement.
`/api/potential` already computes and shows a live `gex` figure per contract
(`src/tbot/web/api.py`), so the raw number exists; nothing has tested whether
it predicts anything, at any horizon. Research task for a non-market-hours
window: pull the chain's own recorded GEX history (`option_book` /
`chain_summary` tables), bucket by DTE at the time each reading was taken
(2-4 weeks vs 4+ weeks), and test each bucket's GEX sign/magnitude against
the underlying's realised move over that same horizon, same floor and
same-bar/next-bar discipline as every other study in this backlog (section 5,
CLAUDE.md section 5). Write the brief to
`docs/audit/research/gex-horizon-accuracy.md` before any code change, per the
market-hours-research-only rule. Given four false edges have already died in
this exact file, go in assuming no effect until the data says otherwise.

**Answered, 28 Oct 2026 post-close — correction and a structural null.**
Correction first: GEX history is NOT missing, contrary to what this entry
said above — a `gex_levels` table already exists (11,764 rows, 13 Sep to
28 Oct 2026, chain-level `total_gex`/`call_gex`/`put_gex`/`zero_gamma_level`
/`call_wall`/`put_wall`, joined to `chain_summary` for spot). The earlier
"no table exists" claim came from a grep that missed this table's name; no
per-contract GEX table exists, but that's expected — GEX is a chain-level
concept, not a per-contract one, so the original framing was imprecise.

The actual comparison was run. **Verdict: structurally unanswerable right
now, not just insufficient.** Coverage is thin and uneven (20 usable days
of 45, real outage gaps), and almost the whole span is one uninterrupted
TSLA rally (~$352 to ~$403) — so the raw 68 "2-4wk" and 20 "4+wk" pairs are
mostly overlapping draws from the same few trajectories, not independent
observations (the true independent count is roughly 2-3 windows for one
bucket, ~1 for the other). No preference for either horizon is claimed.
Nothing more to build — the only path forward is more calendar time and,
ideally, a second market regime, then re-running this exact check. Full
write-up: `docs/audit/research/gex-horizon-accuracy.md`.

---

## 7. Databento budget — informational

**$1.96 of $100 spent** (grant is $125; the ceiling leaves $25 in hand).
Estimates have run at exactly 1.00×. Historical only — there is no live licence
on this account and every live gateway refuses, so this money buys research and
nothing for the trading path.

---

## 8. News-confidence gate — is the corroboration ceiling actually the data, or a matching gap?

**Owner: claude. Not scheduled. Added 2026-10-28, operator ask.**

The news-confidence gate has been the single binding blocker on almost every
"Potential buys" row for most of today's session (09:30-15:00 ET), sitting
around 20-25% against the 55-85% each candidate needs. Mechanism, confirmed
by reading `src/tbot/data/news.py:1-22` and a live `/api/blockers` read:

    confidence(cluster) = R x C x D

- **R** (reliability): fixed per outlet (`cnbc` 0.75, `reuters_business`
  0.8, `sec_edgar`/`ir_tesla`/`nasdaq_halts` 1.0, etc. — the full table is
  in `/api/learning`'s `source_weights`).
- **C** (corroboration): `1 - prod(1 - 0.6 * R_i)` over *independent
  originating* sources — explicitly, a single Benzinga story syndicated to
  Yahoo/Nasdaq/a broker feed is **one** origin, not four (the doc calls this
  out as a past defect, EC-93). Only a tier-1 source (R=1.0: SEC filings,
  Tesla's own IR, exchange halts, NHTSA) sets C=1 alone; everything else
  needs a second genuinely independent outlet.
- **D** (recency): `2 ** (-age / half_life)`, half-life 6h by default.

Today's best-available cluster all session: one CNBC analyst-call roundup,
`origin_count: 1`, `is_tier1: false`, capped at **C=0.45** — confirmed via a
live read, not assumed.

**What is NOT yet established, and needs a real research pass before any
code changes:**

1. **Is this a matching gap or a genuinely quiet news day?** Pull several
   of today's (and recent days') clusters where `origin_count` landed at 1
   despite the story being the kind multiple actively-polled outlets
   (`reuters_business`, `benzinga`, `marketwatch`, `yahoo_finance`, `cnbc`,
   etc. — all in `source_weights`, none behind the 3 `source_*_enabled`
   flags that actually gate anything) would plausibly also carry. If
   several outlets *did* cover the same event and the cluster still shows
   `origin_count: 1`, that's a concrete bug in the origin-matching logic
   (`_origin_groups`/`_publisher_key`, `news.py:429-460` area). If they
   genuinely didn't, there's no bug — TSLA just had thin coverage today.
2. **Is the tier-1 cutoff calibrated sensibly?** Right now only regulatory/
   filing-type sources auto-clear C=1. Worth checking, empirically, how
   often a real, market-moving TSLA story is corroborated by two outlets
   within the half-life window versus how often it never is — if genuine
   corroboration is rare even for real news, the gate may be structurally
   too strict for intraday use, not just unlucky today.
3. **Are any legitimate corroborating sources sitting disabled for
   robots.txt reasons** (`source_google_news_enabled: False` is the one
   found so far) that a compliant replacement could cover instead — per
   this project's own standing rule to check robots.txt before adding a
   source, never to route around a disallow.

**Not claimed:** that the gate is broken, or that loosening it would help.
Four other hypotheses have already died in this file; the prior here should
start low too. This is a research task for a non-market-hours window —
write findings to `docs/audit/research/news-confidence-corroboration.md`
before touching `news.py` or any threshold.

**Answered, 28 Oct 2026 post-close: no defect found.** Read
`_origin_groups`/`_publisher_key`/`cluster_items` directly — both are
already built against documented past failure cases (EC-93 et al.), not
naive. Checked today's actual blocking cluster: no other polled outlet
(checked `benzinga` specifically) wrote anything about the same story
today, so there was no second article for the matching logic to have
missed — correctly capped. **Positive control:** two other clusters today
*did* get genuine two-outlet corroboration and scored correctly higher as
a result, proving the mechanism works when real corroboration exists.
Today's thin coverage was genuine, not a bug. Full findings in
`docs/audit/research/news-confidence-corroboration.md`. Closed, same as
the other dead hypotheses in this file.

**The `reuters_business` thread — checked, resolved, working as intended.**
It delivered zero items today because it was deliberately disabled on
2026-09-04 (`src/tbot/data/sources.py:1536-1543`) after a measurement found
its feed served valid-but-abandoned content — the newest item was 428 days
stale behind a healthy 200 response, exactly the failure mode CLAUDE.md's
own "a 200 response is not health" rule names. The fetch loop correctly
honors its `enabled: false` flag; confirmed zero log mentions of it today,
consistent with it never being polled. The 0.8 weight in `source_weights`
is a separate, static per-outlet prior, used only if an item from that
outlet ever appears — it does not mean the source is being fetched. Not
claimed: that the feed is still dead today; nobody has re-measured it
since Sep 4, that would be its own separate check. No action needed.

---

## 9. Per-contract price history — not stored today; is it worth storing?

**Owner: claude. Not scheduled. Added 2026-10-28, operator ask.**

Checked the live database directly. `chain_summary` (11,717 rows) stores
one row per *cycle*, whole-chain aggregates only (spot, ATM IV, put/call OI
ratio) — never a specific contract's own price. `option_contract` (66 rows)
is a metadata registry (strike/expiry/right, first/last seen) with **no
price column at all**. Every cycle's full chain read (~1,100+ contracts,
bid/ask/last/greeks) is used live for that cycle's decision and then
discarded — nothing persists an individual contract's price over time.

**Is this worth building?** Not obviously, and the prior should start
skeptical, same as every other "add more data" idea in this file:

- An option's own price is mostly *derived* — from the underlying's move,
  time decay, and IV change. The bot already tracks all three in more
  direct, more granular form (TSLA's own price/bar history, the repricer
  that reconstructs a contract's price from exactly those three inputs,
  and a measured `model_error_abs` statistic on how far real fills deviate
  from that reconstruction). Most of what a per-contract time series would
  show is likely already visible there, indirectly.
- The one plausible, specific use this doesn't already cover: catching a
  contract trading oddly *relative to what the model says it should be
  doing* — a liquidity quirk or a squeeze on one strike that the
  underlying-based view can't see. That's a testable hypothesis, not a
  reason to build on its own.
- The real cost side: storing a full history for 1,100+ contracts every
  60s is a materially larger table than anything else in this schema —
  weigh that against a speculative benefit before writing a line of
  storage code.

**Research task, not a build:** before adding any storage, check whether
the existing `model_error_abs` residual (already measured, already stored
per fill) already captures the "contracts misbehaving relative to the
model" signal well enough on its own, using only the data already
collected. Build the history table only if that check finds a real gap a
residual-on-fills measure can't see.

**Answered, 28 Oct 2026 post-close.** Confirmed by reading the code:
`model_error_abs` (`src/tbot/learning/calibration.py:1073-1079`, fed by
`WatchLoop._fill_errors()` in `src/tbot/learning/loop.py:496-512`) is the
75th-percentile residual of `fill_price - model_price`, computed only at
the moment of an actual entry, only for contracts actually bought, as one
pooled all-time number (currently 0.03, 41 samples). It cannot flag a
contract that was never traded and has no per-contract granularity — so
the gap this section asked about is real, confirmed, not closed by the
existing statistic. **But it doesn't matter yet:** no existing strategy
reads, or would read, a per-contract mispricing signal — so the real
blocker isn't "is there a gap" (yes), it's "does anything need it" (no,
not currently). **Recommendation: do not build the table.** Full reasoning
in `docs/audit/research/per-contract-history-vs-model-residual.md`.

---

## 10. Quick-profit floor at $15/$20 instead of $12 — replayed, inconclusive on 8 trades

**Owner: claude. Not scheduled. Added 2026-10-28 post-close.**

Operator asked to check what today's 8 trades would have done at a $15 or
$20 quick-profit floor instead of $12. Replayed honestly: 4 of 8 are
unaffected either way; 2 are genuinely unknowable (one fired at exactly
$12, so what the price did afterward was never recorded; one fired at $16,
which changes the answer at $20 but not at $15); 2 likely would have
exited the same either way but this can't be confirmed from stored data.
**Not claimed:** which value is better, or that 8 trades is remotely
enough to set a new default on (this project's own floor is 30). Full
replay in `docs/audit/research/quick-profit-threshold-15-20.md`. No value
changed.

**The real finding underneath this:** there is no stored price history for
a HELD lot between its entry and exit — only entry, exit, and the peak
recorded at the moment it exited. Every future "what if the exit rule had
been different" question hits this same wall, not just this one. This is
a narrower, better-justified version of §9 above: that section correctly
declined building full-chain history for ~1,100+ contracts with no
consumer; THIS is just the 1-3 contracts actually held at any moment,
which the give-back exit already reads for its own peak-tracking — so
storing their own history as they're held (record only, changes no
decision) has a concrete, existing use: making the next "what if"
replay actually answerable instead of "likely, not confirmed." Scoped for
a future night, not tonight: add a lightweight per-cycle snapshot (bid/ask/
mark) for currently-open positions only, written alongside the existing
position-watch cycle, read by nothing live.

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
