# Open gaps

Everything known to be missing or wrong, with the measurement behind it. Written
2026-09-14, before the Webull cutover. Nothing here is forgotten; each item is
deferred with a reason.

A gap is listed here whether or not anyone intends to fix it. An item that cannot
be fixed at any price is still recorded, so it is not chased again.

---

## 1. Costs money

### 1.1 Option bid/ask is fifteen minutes stale
`book_age 900s`, measured live. **Six** sources measured, all serving the same
OPRA book:

    Cboe · Nasdaq · Yahoo · optionsprofitcalculator · Webull · marketdata.app

Webull states it outright — `delay_minutes: 15`. optionsprofitcalculator prints
`data_source: 'c0'` in its own payload, and 2,338 call bids compared byte for
byte against Cboe differ by a median of **$0.0000**.

**Cost:** mark error in the traded band is **$30 median** per contract
uncorrected. On 2026-09-09 a stop fired at a true −33%. On 2026-09-10 a position
sat six minutes at a true +32% while the dashboard showed −2.4%.

**Status:** not an engineering problem. marketdata.app's `feed=live` *and*
`feed=delayed` both return HTTP 402 at zero credits, so the gate is on the feed
*parameter*, not the data — that is not proof of a delayed plan. Whether its
default feed is real-time is unsettled and measured at the open.

### 1.2 No quote sizes
`bid_size` present on **0 of 400** quoted contracts. The simulator falls back to
`assumed_size_when_unknown = 1`.

**Cost:** every fill in the entire record is a **one-lot**. Position sizing has
never once been exercised, so the trading record says nothing about size.

**Available:** marketdata.app returns sizes on **303 of 384** contracts; Webull
returned `bid_size 38 / ask_size 42` on the contract tested. Neither needs a
real-time plan.

### 1.3 No venue
`src/tbot/broker/` contains `__init__.py`, `base.py`, `fees.py`, `simulator.py`.
The simulator is the only counterparty and it always agrees with us.
`reconcile()` — whose entire purpose is to ask the venue what exists — asks the
same Python process that placed the order.

**Being addressed** by the Webull adapter.

### 1.4 Only one clearly-permitted real-time spot
Corroboration for the freshness correction comes from `api.nasdaq.com`, which
publishes a blanket `User-agent: * / Disallow: /`. Drop it on principle and the
correction refuses entirely as uncorroborated.

**Being addressed** by Pyth (`Equity.US.TSLA/USD`, median age **0.49s**, ten
distinct ticks in ten polls, ±$0.065–0.115 confidence, `fixed_rate@50ms`).
`hermes.pyth.network` serves no robots.txt and access is by an issued key.

---

## 2. Degrades quality

### 2.1 GEX coverage 66.1%
A third of the book is excluded for want of a usable vendor IV. Worse, at
`gex.py:50-52` `contract_gex` multiplies the **vendor's** gamma — computed at the
vendor's spot — by whatever spot is passed in. Two different spots inside one
number.

Measured at a $5.30 gap: per-strike error **−32% to +61%**, and the gamma peak
moves from strike 365 to strike 360, so the walls and the flip land on the wrong
strike. `gamma_profile` (`gex.py:135`) already recomputes correctly with
`bs_gamma`; `compute_gex` simply does not use it.

### 2.2 Ingest over budget
Friday: **157 breaches**, worst **73.4s** against a 15s budget. This is what
produced the "SERVICE DOWN" false alarm, and it can trip the watchdog into a
forced restart.

### 2.3 Open interest is T-1
OCC publishes once daily, before the open. **Unfixable at any price by any
vendor.** Intraday GEX movement comes from gamma and spot, never from OI.
Recorded so it is not chased again.

---

## 3. Built but never called

A component that is built, tested and never called is not a feature.

| Component | State |
|---|---|
| `refresh_rates` | merged, **0 callers** in `app.py`; rates refresh lazily from whichever pricing call touches the curve first |
| `CycleView.publish_cycle()` | reader landed (12 refs in `api.py`), writer side still four raw rebinds at `app.py:281-284`, so every request takes the `_capture_view` fallback |
| `Portfolio.replay()` | pure, tested, **no caller**; startup uses `rebuild_portfolio` instead |
| Staleness gate | written, `.claude/worktrees/wf_791da024-306-1`, ships switched off |
| Degraded mode | written, `.claude/worktrees/wf_791da024-306-4`, four reviewer items open |

---

## 4. Correctness

### 4.1 `bs_price` silently returns a put for `right="call"`
`greeks.py` tests `right.upper() == "C"` and treats every other string as a put.
It produced a wrong answer during the 2026-09-14 repricing investigation — a call
worth *more* after a $5.30 drop — which is what prompted the recheck. Internal
callers pass `"C"`/`"P"`, so the repo is safe today. It is exactly the
silent-wrong-answer shape this codebase keeps paying for.

### 4.2 `event_iv_kink_threshold` is read but absent from `DEFAULTS`
Read at `rules.py:353`, missing from `config.py`'s `DEFAULTS`. Since
`ENV_OVERRIDES` is generated from `DEFAULTS`, no `TBOT_EVENT_IV_KINK_THRESHOLD`
exists and the value silently falls back to 0.15 forever. This is the identical
bug `max_dte` already caused once.

### 4.3 The `bot_config` overlay outranks everything
`app.py:1426-1428` applies `overlay = settings.load(config)` *after* `load_config`,
so the `bot_config` table wins over both `DEFAULTS` and every `TBOT_*` env var.
Any setting believed to have been changed in `config.py` may never have taken
effect. **Audit what is actually in that table before trusting any config value.**

### 4.4 The kill switch is realised-only
It bounds realised loss, not exposure. At full exposure the day can lose
substantially more than the configured fraction implies.

### 4.5 Stale documentation
`tests/test_risk_rules.py:1` and `docs/PRD.md:431` describe rules R1–R14. There
are **18**.

### 4.6 Dead schema
15 tables have no writer, including `position`, `reflection`, `news_item`,
`source_health`, `capability_event` and `heartbeat`. `/api/closed` serves
`bought_at`/`sold_at` permanently null.

---

## 5. Deferred by choice

- **Spreads.** `r1_capital_floor` hardcodes a $2,000 equity floor, so at $1,000
  every debit spread is rejected. Single legs are unaffected and the bot has only
  ever bought single legs. Correct for now.
- **Sizing by conviction.** Quantity is hardcoded `1` at `decision.py:174`, so the
  capability ladder's `size_multiplier` floors to 1 via `max(1, ...)` and halving
  has no effect.
- **MQTT streaming fills.** Polling suffices at a 60-second cycle.
- **Strategy Lab against a real venue.** Deliberately simulator-only.
- **Webull production data keys.** Production has three hosts: `api.webull.com`
  (trading, **real money**), `data-api.webull.com` (quotes only) and
  `events-api.webull.com`. **There is no paper mode in production** — searching the
  SDK for any paper or simulated account concept returns zero matches, and
  `AccountType` is only `MARGIN`/`CASH`. The sandbox endpoint *is* the paper
  environment. If picked up: production keys reach only the quotes host, through a
  class with no `submit` method, with a test asserting the trading host is sandbox.
- **Webull market-data subscription (~$10–15/mo).** The OpenAPI exposes no
  market-data entitlement endpoint at all; `/app/subscriptions/list` returns 404;
  and a sandbox environment may ignore account entitlements by design. Tradier is
  roughly a third the price with real-time OPRA confirmed.

---

## 6. Not a gap in the code

**The record is not yet evidence.** Six trades, **every one a call**, across a week
in which TSLA moved ~$0.20 net. No put has ever been bought. Learning has resolved
**3 of 30** observations, and nothing adapts below 30.

5W/1L and +$667 came from buying calls in a tape that went nowhere, scored by a
simulator that fills every order. **The downside has never been tested.** This
cannot be bought or coded — only traded.

---

## Credentials

`.env` is mode 600 and gitignored. `SUPABASE_DB_URL`, `OPENROUTER_API_KEY` and a
Cloudflare token were pasted into chat transcripts and **should be rotated**.
Operator action, outstanding.

The Webull SDK writes a live bearer token to `./conf/token.txt` relative to the
working directory, which the launchd plist sets to this repository. `conf/` and
`webull_*.log` are now gitignored; see `.gitignore`.
