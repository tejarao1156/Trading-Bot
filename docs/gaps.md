# Open gaps

Everything known to be missing or wrong, with the measurement behind it.
Written 2026-09-14 before the $1,000 cutover, **revised 05:55 the same morning**
once eight features had merged. Nothing here is forgotten; each item is deferred
with a reason, and a closed item says what closed it rather than vanishing.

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

**Closed.** `WebullBroker` is merged, and its preview gate passed against the
sandbox at 05:15 — `HTTP 200`, estimated cost $100, open orders unchanged
afterwards. It ships **disarmed**: the arming switch is read from the process
environment *before* `load_dotenv()` runs, so a `.env` line cannot point the bot
at a market. See §7.

### 1.4 Only one clearly-permitted real-time spot
Corroboration for the freshness correction comes from `api.nasdaq.com`, which
publishes a blanket `User-agent: * / Disallow: /`. Drop it on principle and the
correction refuses entirely as uncorroborated.

**Closed.** Pyth is merged and live: `Equity.US.TSLA/USD`, median age **0.49s**,
ten distinct ticks in ten polls, ±$0.065–0.115 confidence. The band is used, not
discarded — a reading wider than `MAX_PYTH_CONF` does not vote. Polled at most
every 120s (~195 calls a session) to stay inside the operator's bandwidth.

---

## 2. Degrades quality

### 2.1 GEX coverage 66.1%
A third of the book is excluded for want of a usable vendor IV. Worse, at
`gex.py:50-52` `contract_gex` multiplies the **vendor's** gamma — computed at the
vendor's spot — by whatever spot is passed in. Two different spots inside one
number.

Measured at a $5.30 gap: per-strike error **−32% to +61%**, and the gamma peak
moved from strike 365 to strike 360.

**Closed.** Gamma is recomputed at the live spot and a fitted surface fills the
strikes with no vendor IV. Coverage **66.1% → 70.7%** live, `basis: recomputed`,
and the dealer-positioning assumption is published in the payload rather than
implied.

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
| ~~`refresh_rates`~~ | **fixed** — called once a cycle in `run_once`. The module had been warning about this on every cycle of every session, into a log nobody read |
| `CycleView.publish_cycle()` | reader landed (12 refs in `api.py`), writer side still four raw rebinds at `app.py:281-284`, so every request takes the `_capture_view` fallback |
| `Portfolio.replay()` | pure, tested, **no caller**; startup uses `rebuild_portfolio` instead |
| Staleness gate | written, `.claude/worktrees/wf_791da024-306-1`, ships switched off. Partly superseded by F7's move ceiling |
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

### 4.3 The `bot_config` overlay outranks everything — **FIXED, and it mattered**
`app.py:1426-1428` applies `overlay = settings.load(config)` *after* `load_config`,
so the `bot_config` table wins over both `DEFAULTS` and every `TBOT_*` env var.
Any setting believed to have been changed in `config.py` may never have taken
effect.

**This was live on 2026-09-14.** `~/.trading-bot/config_cache.json` held
`capital 5000.0` against a $1,000 mandate, so editing `config.py` alone would
have sized positions at **$800 a contract** with every test green. Six stale rows
were cleared; `llm_timeout_s: 25` was kept, because it was a deliberate operator
override from 09-08 and a blunt fix would have discarded it. `config_sync` now
reports drift rather than letting a row win in silence.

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

## 7. Found on the night of the cutover

Each of these was live, and none appeared in any plan.

### 7.1 A `.env` line could have armed a live venue
`TBOT_ALLOW_WEBULL=1` sat in `.env`, and `build()` calls `load_dotenv()`, which
writes every absent key straight into `os.environ`. A gate reading the
environment after that point would have pointed the bot at a real market on the
next unattended restart. The plist not setting it was irrelevant.

**The rule, now enforced:** credentials may come from a file, because that is how
they reach a launchd process. The switch that aims them at a market may not. The
arming flag is read at import, before `.env` loads, and a difference between the
two is logged rather than obeyed.

### 7.2 The SDK logs the App Key
Webull's client installs a DEBUG handler on stdout and writes
`./webull_trade_sdk.log` relative to the working directory — which the plist sets
to this repository — logging `json.dumps(vars(request))` on every HTTP error. A
30KB file from an early probe contained the App Key and 18 request signatures.
Silenced at source. `conf/` and `webull_*.log` are gitignored.

### 7.3 One bad timestamp took two panels down
`/api/pnl` and `/api/trades` returned 500 three times on 09-13/14 —
`TypeError: fromisoformat` out of a handler. SQLite does not enforce column
types. An undateable row is now reported as an orphan, never guessed at.

### 7.4 The book would have opened at $1,666
`rebuild_portfolio` replays realised profit onto the new starting cash, so last
week's $667 would have made the 25% cap $416 and the kill switch $416. The
$5,000-era ledger is archived beside the live one; `lessons.json`,
`calibration.json` and `trials.json` are separate files and survived.

### 7.5 The act threshold cannot be raised
Measured from the ledger: the six real trades scored **0.5264–0.5500**, and
`/api/blockers` reports a ceiling of **0.621** with a perfect story. A 0.75 or
0.60 threshold makes trading arithmetically impossible, not merely unlikely.

It stays at 0.44. The risk that carries — `combine_paths` returns a lone path's
score directly, so a chart-only signal can open a position alone — is closed by
putting the chart cap **below** the threshold at 0.35. That is the invariant
`CHART_CAP_WHEN_LIVE = 0.60` always expressed against a 0.75 bar; it had simply
been conflated with `learning_mode`. Measured: an RSI-99 chart-only signal scores
0.7695 (buy) at cap 1.00 and 0.2992 (hold) at 0.35.

### 7.6 Still open
- **The Strategy Lab stops during a venue halt.** `_run_lab` is gated on
  `may_close`, which L0 refuses, so simulated books stop when a real venue is
  down. Defensible under "periods when the system was degraded are excluded",
  but a simulated side-desk being stopped by a real outage is a real change.
- **A venue that dies mid-cycle is caught on the next one.** The health reading
  is taken once, before the tick.
- **No Webull order has ever been placed.** Every fill-shaped path is mock-only.
  The first live order is the measurement that closes it.
- **`stranded` lists only positions whose recorded venue names Webull.** One
  replayed from a pre-venue ledger reads `unknown` and shows under
  `committed_elsewhere` rather than in the alarm. Inventing a provenance is what
  `VENUE_UNKNOWN` exists to prevent.

---

## 8. The operator's plan, recorded 2026-09-14

### Phase 1 — the next two weeks (now)
Run and learn as much as possible, and try to be in profit.

Ten trading days. At the lab's measured **12 observations a session** that is ~120
observations, comfortably past the `MIN_SAMPLE` floor of 30 and the
`MIN_TRADING_DAYS` floor of 15 — so **the readiness gate should return real
verdicts for the first time**, on the scheduled books at least.

The live desk at ~1 trade a day gives ~10 trades in the same window. That is
**not** enough to conclude anything about the live path, and the readiness gate
will correctly say so.

**A tension worth naming rather than discovering.** "Learn as much as possible"
and "must be in profit" pull against each other: learning requires taking trades
that may lose, because that is how a hypothesis is falsified. Maximising profit
means taking only high-conviction trades, which is few trades and slow learning.
The current structure serves both by separating them — the live desk is
conservative and the lab explores on invented money — and that separation should
survive any pressure to make the live desk trade more.

### Phase 2 — two real accounts, after two weeks

**Robinhood · $500 · 3-4 trades a week · must make money**

Researched 2026-09-14 rather than recalled, after two claims written here from
memory turned out to be wrong.

1. **Robinhood has an OFFICIAL MCP server.** `https://agent.robinhood.com/mcp/trading`,
   OAuth, launched May 2026 -- one of the first agentic endpoints from a major US
   retail broker. It places trades in a dedicated **Agentic account**, separate
   from the primary one and funded only with what is meant to be automated. That
   separation is the same principle the Webull arming switch enforces, and it is
   the right shape.
2. **It does not trade options.** Robinhood's own support page documents equities
   and crypto; options are not listed. **This bot trades options exclusively**, so
   the MCP server cannot run this strategy as it stands. Either Robinhood adds
   options to the agentic endpoint -- it is four months old and being built out --
   or the $500 Robinhood leg becomes an *equities* strategy, which is a different
   bot from this one.
3. **There is no unofficial-API problem to solve.** The earlier note here said
   Robinhood had no supported programmatic access at all. That was true of the
   REST API and is now beside the point: the supported path exists, it simply does
   not cover this asset class.

**IBKR · day trading · no stated limit · maximise**

A documented, supported API (TWS / Client Portal) that covers options. On both
asset class and support, **this is the real first venue for this bot**, not the
second.

**The Pattern Day Trader rule no longer exists.** The SEC approved FINRA's
amendment to Rule 4210 on 2026-04-14, effective 2026-06-04, eliminating the
$25,000 minimum equity requirement and the PDT designation itself, replaced by an
intraday margin standard computed on real-time margin excess. An earlier version
of this section claimed PDT limited a $500 account to three day trades per five
business days and collided with `SESSION_END`. **That was wrong** -- the rule had
been gone for three months when it was written, recalled from memory instead of
checked. The one live caveat: brokers have until 2027-10-20 to implement, so
whether a given broker has rolled it out is a per-broker question to confirm at
account opening.

The `Broker` ABC already makes a second venue mostly an adapter exercise -- the
Webull one is the template, and its five hard-won lessons carry over: synchronous
submit, cancel in a `finally`, `spread_at_fill` from the quote the intent was
priced against, a deterministic client order id, and explicit timeouts bounded by
the cycle budget.

### What must be true before any real money
The readiness gate's own bar, unchanged: **two strategies, each with 30+ trades
over 15+ trading days, net positive after costs and a 10% slippage haircut, with
a Wilson lower bound above breakeven.** Today: 0 of 24 books qualify, and the
live desk has 1 trade on the current ledger.

### 8.1 Three venues as adaptors — planned 2026-09-14, NOT BUILT

Full PRD: https://claude.ai/code/artifact/549cea34-b62b-4382-8cae-d99b2e55d1ce

Webull, Robinhood and IBKR as interchangeable adaptors, each declared in `.env`,
each pinged every cycle, each showing its true state on its own dashboard panel.

**Researched, not recalled** (three claims in one conversation were wrong on
facts that had sources, so each of these was checked):

* **IBKR is viable, via exactly one of its two APIs.** IBKR states that a
  headless session of TWS or IB Gateway without a GUI is *not supported* --
  someone must type a password into a window, which is fatal under launchd. The
  **Web API with OAuth 1.0a is fully headless**: consumer key plus uploaded
  public keys, no gateway, no browser, no daily login, and it registers live
  *and* paper credentials against one login.
* **Robinhood's MCP server is real and official** --
  `agent.robinhood.com/mcp/trading`, OAuth, May 2026, trading into a dedicated
  **Agentic account** held apart from the primary one. That separation is a good
  pattern and worth copying.
* **Robinhood does not trade options.** Its own support page documents equities
  and crypto. This bot trades options exclusively, so Robinhood **cannot run
  this strategy at any funding level**.

**The health model needs five states, not four.** Enabled+reachable is green and
active; enabled+unreachable is RED and an issue; disabled+reachable is green and
"not active"; disabled+unreachable is grey and ignored. The fifth is forced by
Robinhood: **connected, authenticated, and unable to trade the instrument**.
Green would be a lie there and red would be a false alarm.

**The largest unanswered question is not an adaptor: one book or three?** Each
venue has its own capital, positions and P&L, and `Portfolio` is a single object
rebuilt from one ledger. Either every venue shares one book -- and the float
model spans them -- or each gets its own, and the kill switch, the drawdown halt
and the losing-streak halt all need a scope. It changes the ledger, so it must be
answered **before** a second venue exists.

**What already exists** (this is mostly generalisation, not invention): the
`Broker` ABC, `VenueHealth` and the duck-typed `health()`, the per-cycle health
publish, venue identity on every fill, the venue halt, fill discovery, and
arming from the host environment. **What is missing**: a venue registry, health
for a venue *not* in use, per-venue risk limits, a capability declaration, and
the two adaptors.

**Ordering.** Funding any real venue waits on the readiness gate -- two
strategies, 30+ trades over 15+ trading days, net positive after costs, Wilson
lower bound above breakeven. Today 0 of 24 books qualify. Three venues on an
unvalidated strategy is three ways to lose money instead of one.

---

## Credentials

`.env` is mode 600 and gitignored. `SUPABASE_DB_URL`, `OPENROUTER_API_KEY` and a
Cloudflare token were pasted into chat transcripts and **should be rotated**.
Operator action, outstanding.

The Webull SDK writes a live bearer token to `./conf/token.txt` relative to the
working directory, which the launchd plist sets to this repository. `conf/` and
`webull_*.log` are now gitignored; see `.gitignore`.
