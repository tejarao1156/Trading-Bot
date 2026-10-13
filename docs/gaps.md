# Open gaps

Everything known to be missing or wrong, with the measurement behind it.
Written 2026-09-14 before the $1,000 cutover, **revised 05:55 the same morning**
once eight features had merged, and again on **2026-09-17** (section 11).
Nothing here is forgotten; each item is deferred with a reason, and a closed item
says what closed it rather than vanishing.

> **`docs/BACKLOG.md` is what to DO; this file is what is WRONG.** Every item
> there names an owner and a next action.
>
> **Read section 11 first.** Sections 1 and 2 ask how well the bot executes.
> Section 11 asks whether there is anything worth executing, and measures the
> only strategy it trades at **chance** over 1,492 out-of-sample sessions. A
> gap in execution quality is worth fixing only after that one is.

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

**2026-09-17: a paid vendor was tried and does not close this.** Databento was
added with a $125 grant. Every live gateway refuses the account — the key is
valid, the entitlement is absent — and its *historical* OPRA runs **194 minutes**
behind the clock, which is worse than the 900s assumed here. See §11.5. This gap
stands, and closing it needs a live OPRA licence that has not been bought.

### 1.2 No quote sizes
`bid_size` present on **0 of 400** quoted contracts. The simulator falls back to
`assumed_size_when_unknown = 1`.

**Cost:** every fill in the entire record is a **one-lot**. Position sizing has
never once been exercised, so the trading record says nothing about size.

**2026-09-17: answerable for backtests, still not for live fills.** Historical
OPRA from Databento carries real `bid_sz_00` / `ask_sz_00` — 54,732 rows of a
single TSLA session read 311 bid / 238 ask on the first contract, against the
`assumed_size_when_unknown = 1` the simulator falls back on. So a replay can
now model a fill against displayed depth. A *live* fill cannot, because there is
no live entitlement (§11.5).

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
| ~~`CycleView.publish_cycle()`~~ | **fixed** — the four raw rebinds at `app.py:281-284` are gone; the writer publishes one frozen view and every handler reads `state.view` once |
| `Portfolio.replay()` | **superseded, not missing.** A four-line wrapper over `apply_order`, which *is* wired (`engine.py:1117`, `:1769`, `lab.py:2251`, `:2654`). The defect this row was opened for — "every restart silently reset the book to its starting cash" — is closed by `rebuild_portfolio`, which replays the **fill** table rather than an in-memory order list. `trades.py`'s own header records it. Kept for the idempotence property tests; deliberately has no live caller |
| Staleness gate | **half shipped, and the earlier entry here was wrong.** R9 `r9_quote_freshness` (`rules.py:350`, registered `:744`) is the *declared-age* half: it gates `max_chain_staleness_s` / `max_underlying_staleness_s`, which is the vendor's own claim about itself. The *measured* half — dating the book from put-call parity against a trusted real-time spot — is not on base at all (`measured_staleness`, `staleness_budget`, `staleness_error_dollars`, `explained_divergence`: 0 hits). It exists only as never-committed work in `.claude/worktrees/wf_791da024-306-1`, and **it is inert even there**: every verdict returns `GATE_NOT_WIRED` and its own wiring test is a strict xfail. A prototype, not a feature. Base is not defenceless — `freshmark.py:749` refuses the fresh-mark correction past `MAX_SPOT_DISAGREEMENT` $0.75 — but no rule refuses a *trade* on measured age. Deferred to the prod profile: R9 has fired **0 of 1,512** refusals, so tightening it buys nothing in a learning phase whose binding constraint is too few trades |
| ~~`path_performance` / `earned_confidence`~~ | **fixed 2026-09-17, and it was the worst of these.** The reader was wired, the writer was wired, and the value between them was always `None`: `LearningLoop.record` never took a venue, so `calibrate` set every reflection aside rather than blend tiers, `path_performance` stayed `{}`, and `earned_confidence` returned the prior on every path forever. The loop recorded, resolved and adapted nothing while reporting 6 observations. See §11.4 |
| Signal desk | **running, contributing nothing.** All ten tags report `no view` every cycle since it went live. Silence may be correct — the signals are documented as strict — but that is verified for one of five. See §11.7 |
| Degraded mode | **shipped, but not the cross-source half.** The capability ladder is the degraded mode CLAUDE.md §6 requires: `L2_DEFENSIVE` (manage and exit only) and `L1_FROZEN` (cannot price what it holds), computed each cycle and read at `engine.py:1010`, `:1028`, `:3072`, `:3189`. What it does **not** take is any cross-source input — `health.py:333` sees market_open, kill_switch, unpriceable, venue_halt, critical_dead, impaired, and nothing about two chain sources disagreeing. That detector is never-committed work in `.claude/worktrees/wf_791da024-306-4` and is **dormant even there** (`chain_divergence_source` is assigned nowhere; `app.py`/`engine.py` untouched). Its `DIVERGENCE_FAULT_THRESHOLD = 0.01` was derived against a 0.635 data-accuracy score with 0.035 of headroom; base's recorded live readings are 0.605–0.616, so the constant must be re-derived before it means anything. Deferred to the prod profile |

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
`source_health`, `capability_event` and `heartbeat`. (`/api/closed`'s
permanently null `bought_at`/`sold_at` is closed: UI-7 retired the route with
its panel, and `/api/trades` serves `opened_at`/`closed_at`.)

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
- **Webull market-data subscription — PRICED WRONG HERE, and corrected
  2026-09-18.** This row said "~$10-15/mo" and that figure was an estimate that
  then got quoted back as though it were researched. Webull's own market-data
  page says **OPRA Real-Time is $2.99/month for non-professional users**, $45 for
  professional — and **complimentary for any month in which the account trades
  options at least once**. This bot placed 24 option fills in September, so the
  complimentary tier covers it and the realistic price is **$0**.

  Everything else on that page is irrelevant to this system and should not be
  bought: NBBO for stocks is $9.99/mo and pyth+stockanalysis already agree to
  $0.0076 at sub-second age; Level 2 TotalView is equity depth this bot never
  reads; Level 1 NASDAQ Basic is already free and already covered.

  **Measured on the live account, 2026-09-18**, using the SDK already pinned as
  an optional dependency and the credentials already in use:
  `OptionMarketData.get_option_snapshot(["TSLA260921C00370000"], "US_OPTION")`
  answers, and returns `bid 1.39 / ask 1.41`, **`bid_size 4 / ask_size 116`**,
  vendor greeks (delta, gamma, theta, vega, rho, imp_vol), `open_interest`,
  `quote_time`, and `delay_minutes: 15`. The timestamp confirms the delay
  independently -- `quote_time` read 12:42:18 ET against a 12:57:53 clock, 15.6
  minutes.

  **Two gaps close on the FREE tier, before any subscription.** §1.2 (no quote
  sizes -- the reason all 12 round trips are one-lots and position sizing has
  never been exercised) is answered by `bid_size`/`ask_size`. Half of §1.1 is
  answered by `quote_time`, which makes staleness **measured** rather than
  assumed and would finally give R9's freshness gate something real to read
  after 0 firings in 1,512 cycles. Webull's book on the contract the bot would
  actually buy also showed **$2.00 round-trip friction against the $3.00 the
  bot's own chain assumed**.

  **The open question, and it must be answered first:** the credentials point at
  `api.sandbox.webull.com`, and an entitlement bought on a real account may not
  reach the sandbox. There is no endpoint to ask -- `/app/subscriptions/list`
  still 404s -- so the only test is to complete the in-app OPRA questionnaire
  (Markets -> stock -> Options -> Options Chain -> "Get Started") and re-read
  `delay_minutes`. 15 -> 0 means it works. That test costs nothing and must come
  before the adapter is written, or the adapter may be built for a feed this
  account cannot receive.

  **Scheduled by the operator for the end of the week commencing 2026-09-21.**
  Nothing in `src/tbot/data/` reads a Webull quote today, so the subscription
  alone changes nothing until that adapter exists.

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

### The learning loop never stops -- operator requirement, 2026-09-15

Stated in the operator's own words: *"Mine is keep on learning. Learning loop
shouldn't stop at any case. If I add real one you have parallelly trade."*

Two requirements, and the second is the one with teeth.

**1. Learning is unconditional.** It may not be switched off, throttled, or
skipped -- not on a degraded cycle, not while a halt stands, not when a venue is
unreachable, not on a restart, and not when real money arrives. It already runs
after the cycle and cannot affect it (`app.py:_learn`, guarded so a failure to
learn never stops the bot trading and a failure to trade never stops it
learning). What is NOT yet guaranteed is that it keeps running in the states
above; each needs checking and a test named after it.

Specifically to verify, none of which is currently pinned by a test:
  * a standing drawdown or losing-streak halt stops *entries*; it must not stop
    grading, reflection, calibration or the lab
  * `L0_HALTED` and `L1_FROZEN` stop opening; they must not stop learning
  * a venue halt stops orders at that venue; it must not stop learning
  * a restart must not lose the spot trail or the pending decisions the loop
    needs to grade what is already open

**2. Real money and learning run in parallel, not in sequence.** When a live
venue is funded, the paper desk and the lab keep trading and keep learning
alongside it. This is *not* "stop exploring once real money starts" -- it is two
desks running at once, and it is the resolution of the tension recorded above
between "more trades for maximum learning" and "3-4 trades a week on real
money": **paper explores, real money does not, and both run every session.**

What that requires, and none of it exists yet:
  * `learning_mode`, the act threshold and the confidence ceiling are
    process-wide today. One process cannot run exploratory settings for the
    paper venue and conservative ones for a live venue. Either those become
    per-venue, or the live venue runs in a second process with its own config.
    **This is a design decision, not a detail, and it blocks Phase 2.**
  * a trade taken to learn and a trade taken to earn must be distinguishable in
    the ledger, or the record blends two different intents into one win rate
  * the lab must keep running at full rate while a live venue trades, and its
    invented money must never touch the live book

---

### On real money, not losing outranks making -- operator, 2026-09-15

*"But with real money you have to be careful. Making money is most important
part, not losing."*

Read literally those two clauses pull apart, and the operator's meaning is the
second one: **on a real account, the cost of a wrong trade outranks the cost of
a missed one.** That is a different objective function from the paper desk, and
it has to be written into the code rather than into anyone's intentions.

What it settles, concretely:

  * **Every ambiguous call on a live venue resolves toward not trading.** A
    missing per-venue limit means zero, never the global. An unmeasured cost
    excludes the trade rather than counting as free. An unknown venue mode
    refuses to start. These are already the rules written into the three-venue
    PRD; this is why.
  * **A change that loosens entry is a change that needs a reason and a
    measurement**, not merely a green suite. Of the five repair branches built
    on 2026-09-15, the reviewers found and removed **17 separate loosenings** --
    changes that would have widened what the bot buys as a side effect of
    fixing something else. One branch took actionable buys from 2 to 32 of 74
    candidates. None of them was intended; all were caught by asking the
    question explicitly.
  * **The asymmetry is not symmetric.** Loosening what *models execution* --
    the repricer, the marks, the friction estimate -- is dangerous because it
    flatters the record. Loosening what *gates entry* is dangerous because it
    spends money. Tightening either costs only opportunity, and at this stage
    opportunity is cheap: there is no validated edge to miss.
  * **It does not mean trade less on paper.** Paper explores; that is where the
    evidence comes from. The two desks have different objectives on purpose.

### Two profiles: the paper desk learns, the live desk does not lose

Stated by the operator on 2026-09-15, and it resolves a tension recorded above:

> *"You can use all $1,000 in a day but max loss can be $300 ... once we go prod
> we can fix max loss to $300. To learn you can ignore max loss and max money.
> In prod we can't afford to lose money, but in paper we can afford to lose as
> much as we want -- in that we have to learn to make money, that's our main
> purpose."*

These are **two different objective functions** and they need two different
configurations. Conflating them truncates the learning run with a halt that
exists for money that is not at risk.

| key | PAPER (now) | PROD (at funding) | why they differ |
|---|---|---|---|
| `capital` | 1000.0 | 1000.0 | same float |
| `daily_trading_budget` | 900.0 | 900.0 | **not 1000** -- see below |
| `daily_friction_budget_fraction` | 0.05 | 0.05 | the churn ceiling, unchanged |

**Why the deployable day is $900 and not the whole $1,000.** The operator asked
for the full float to be usable in a day. It cannot be, and the reason is
arithmetic rather than caution. Two guards meet here: R7's budget must strictly
cover what a fully compliant day can cost in spread (`daily_trading_budget` x
`max_spread_fraction` = $50 at a $1,000 day), and the friction budget itself is
capped at **5% of capital** because, in `config.py`'s own words, *"above 5% of
capital a day the budget stops capping churn and starts funding it."* $50 cannot
strictly exceed $50. Raising the friction ceiling funds churn; raising
`max_spread_fraction` loosens the execution model, which is the one direction
CLAUDE.md forbids outright. So the day is $900 -- and at a $250 cap with one
position at a time, reaching even that needs four sequential full-size trades,
which no session has ever come close to.
| `drawdown_halt_fraction` | **0.80** | **0.30** | paper: do not stop the run at $300; prod: $300 and wait for approval |
| `kill_switch_daily_loss_fraction` | **0.50** | **0.30** | 0.50 is the ceiling `BOUNDS` allows -- the daily switch may never sit above the cumulative halt |
| `max_cost_per_contract` | 250.0 | 250.0 | **unchanged deliberately** -- measured: the loss rate is the same *percentage* at every cap, so raising it only raises the dollars |
| `max_position_fraction` | 0.25 | 0.25 | keeps the position limit equal to the cap at a $1,000 float |
| `consecutive_loss_day_fraction` | 0.10 x 2 | 0.10 x 2 | the *pattern* control stays on in both -- it is the one that says "something is wrong", not "you have lost enough" |

**What the paper numbers cost, stated plainly.** At 0.80 a losing run can take
the float from $1,000 to $200 before the cumulative halt fires, and any single
day may lose $500 before the daily switch does. That is the operator's
explicit choice and it is the right one for a learning desk -- but it means the
halts will almost certainly never fire on paper, so **their machinery is
exercised by tests and by nothing else** until prod. The consecutive-losing-days
control is deliberately left at 10% x 2 for exactly this reason: it is the one
brake that still speaks on a paper desk, and it reports a pattern rather than a
threshold.

**The cutover is one commit**, and it is listed here so it cannot be forgotten:
set `drawdown_halt_fraction` and `kill_switch_daily_loss_fraction` to 0.30 on
the day a real venue is funded. Guarded by
`test_the_live_desk_never_trades_real_money_on_the_paper_loss_profile`.

**This does not relax anything that models execution.** The cost gate, the
liquidity gate, the delta band, the decay ceiling, R10, R18 and the spread caps
are untouched in both profiles. Loosening what *gates entry* on a paper desk
buys evidence; loosening what *models execution* would corrupt the evidence,
and that is the line CLAUDE.md draws.

---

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

#### Corrections to the first draft of that PRD, 2026-09-14 evening

A 122-agent requirements trace of the document against this repository, each
finding attacked by two skeptics, found **eight claims that were wrong**. They
are corrected in the artifact; recorded here because each is a fact about this
codebase that will be wrong again if it is not written down.

| Claim in the draft | What is actually true |
|---|---|
| "The `bot_config` overlay outranks both `DEFAULTS` and every `TBOT_*` variable" | **True this morning, false now.** `apply_overlay` (`config_sync.py:136-142`) pins every key the environment explicitly sets, drops the row and names it in the log. Precedence is **host env > .env > bot_config > DEFAULTS**, held by three tests. The draft lifted the pre-fix sentence from 4.3 above without its "FIXED" |
| The real precedence hole | Unstated, and worse than the one described. `ENV_OVERRIDES` is `TBOT_<KEY>` generated from `DEFAULTS` (`config.py:532`), so a per-venue name outside that pattern is unreadable by `load_config`, unpinnable by `env_set_keys`, **and** refused as a settings row by `config_table.py:229`. It is silently nothing. **Every per-venue key must be declared in `DEFAULTS` under its `TBOT_*` name** |
| "43 commits · 1 venue live", and a box drawn with a filled Webull trade | **No order has ever been submitted to Webull.** `select venue,count(*) from fill` returns `simulator｜2`. Step 1 gains a precondition: one real sandbox order, submitted, filled, reconciled and booked, before anything is generalised |
| Mandates of $500 + $2,000 + $500 | A $3,000 desk drawn as settled fact against a **$500** float. $2,000 for IBKR was invented by the document; the operator stated no figure. Every per-venue `CAPITAL` is unset until the one-book-or-three decision, and declaring mandates that sum above the float is a startup error, not a sizing question |
| Venue cash "turns a $217 cap into $250,000" | Wrong gate. `max_cost_per_contract` is a hard $250 and does not scale. What scales with equity is **R2 at 50%**, R15's 60% exposure ceiling, R7's friction budget and both halts -- which against $1,000,000 would never fire |
| `ROBINHOOD_MAX_TRADES_PER_DAY=4` | The operator's ceiling was **3-4 a week**. Four a day is up to twenty a week, five times what was asked, on a real-money account. No weekly counter exists in the code, so the key as written could not express the requirement |
| "the lab books should reach the sample floor in about three sessions" | Wrong twice. They have taken **no** trades (`/api/lab`: 0 cycles, its own diagnosis "the lab has not run"), and the floor is 30 observations **and** `MIN_TRADING_DAYS` 15, **per book**, at one entry a session. Fifteen trading days is three calendar weeks from a book's first trade, so **the readiness gate cannot return a pass inside the two-week window** |
| Disabled venues drawn RED and AMBER in the box mock | Contradicted both the state matrix above it and the operator's own instruction. Colour is a function of (enabled, last reading) only; a disabled venue never produces a red box and never contributes an alarm |

**Six things the trace found missing that are now in the PRD**: a sixth and
seventh health state (`never checked`, `not configured`) plus a staleness axis
that turns a stale green amber; what each state *does* to trading, which with
three venues is a halt-scoping rule rather than a display rule; the ping's time
budget as a number, because red is only reachable by letting a timeout elapse;
an absent/malformed table where a missing limit means **zero, never the global**
(the global `max_trades_per_day` is 500); per-venue commission and day-trade
policy; and the reconcile path, which is the larger per-cycle call and whose
failures must be scoped per venue.

**And one that changes what the per-venue keys are worth**: three global caps
dominate every per-venue ceiling and are not named in the draft --
`max_concurrent_positions` 1, `daily_trading_budget` $450,
`max_total_exposure_fraction` 0.60. At a $500 float the first open position
anywhere on the desk refuses every venue's next entry, so per-venue trade
ceilings cannot bind until those are raised deliberately.

**The simulator has executed 100% of this system's fills** and appears in none
of the venue machinery. It gets a box.

---

## 9. The whole-app sweep, 2026-09-14 evening

Six lenses over the entire application -- unwired components, the money, thread
safety, production readiness, data honesty, and what a second venue breaks --
then two skeptics per finding, each told to refute and to default to refuted when
uncertain. **39 raw, 25 survived, 21 distinct after deduplication.** Fourteen of
the refutations were correct and those findings are not here.

Every item below was verified against the running system or by executing the real
modules, not by reading. Nothing here is fixed. Ordered by what it costs.

### 9.1 Blockers

| # | Gap | Where |
|---|---|---|
| B1 | **The bid-ask spread is subtracted twice from every daily-loss figure.** `day_loss_fraction` computes `-(realised_on(day) - friction_spent(day))`, but `realised_on` is built from recorded **fill prices**, which already crossed the spread; `friction_by_day` then charges one full spread per round trip on top. A $500 book, one contract bought at 1.20 and sold at 1.00 on a 0.20 spread with the stock unmoved, reports a 8.3% day loss against a real 4.0%. **Both the kill switch and the losing-streak halt therefore fire at roughly half the loss they claim, and the documented interlock with the drawdown halt is broken**: a session ending 34% down can halt for the day while `float_state` reports `breached: False` and no operator approval is required. | `risk/portfolio.py:415`, `risk/losing_streak.py:131` |
| B2 | **The single-instance lock is built, tested 36 ways, and never acquired.** `acquire_for_process` spells out the call `main` should make; nothing calls it. Live proof taken while pid 6350 traded: no `~/.trading-bot/tbot.lock`, and `/api/resilience` returns `data_dir_owner: {state: "free", detail: "no process holds this data directory"}` -- the one panel built to answer "is a second bot running" asserting nobody is, unconditionally. One `tbot --serve --port 8788`, or a launchd restart overlapping a draining predecessor, gives two processes one ledger, one venue and two `submit()` paths. | `ops/instance_lock.py:654`, `app.py:2447` |
| B3 | **A cycle that overruns its deadline refuses to send EXITS.** `_run_exits` calls `_offer_budget` before every exit; `WebullBroker.set_cycle_budget` clamps to `max(0, min(s, 8))` and `submit` raises before placing anything under `MIN_SUBMIT_BUDGET_S`. So on any cycle where 29 of the 30 seconds are gone, every exit is refused before it reaches the venue -- a stop that never gets sent. **Measured 27 times today.** Exits deliberately run unconditionally at `may_close`; the budget then overrides that. | `engine.py:1166`, `broker/webull.py:843` |
| B4 | **`publish_view` never passes `spot_disagreement`**, so `build_view` takes the documented "caller that passes nothing" path: 0 of ~4,500 marks shifted, `entry_cost` falls back to the stale recorded cost, and the gamma regime is struck at the book's 900-second spot. The corroboration exists in the process -- `spot_rotation.gap_against` is computed at `app.py:1937` -- but inside a closure the view cannot see. Worse than the miss: the panel then publishes *"the live spot is uncorroborated"* as the reason, which is false. | `app.py:918-926` |
| B5 | **`marketview.entry_limit` has no production caller.** Both live entry paths still price off `rp.marketable_limit("buy")` alone, so today's entry-correction commit landed only its candidate-book half. Its own measured justification: 19 of 185 candidates had a limit below the true live ask by a median of $25.29, against a $10.00 median round-trip friction. On a stale book the order rests and never fills while the strategy believes it is in the market -- the exact failure CLAUDE.md section 4 records for tick rounding, at 30x the magnitude. `OrderIntent` also carries no limit basis, so the ledger cannot tell a modelled limit from a printed one. | `compute/marketview.py:507`, `app.py:1189`, `app.py:1631` |
| B6 | **An order that fills further after the cycle ends is never booked.** `_fills_from_row` emits one `Fill` carrying the venue's *cumulative* quantity; `_book_discovered` filters by leg index, so a later, larger cumulative on the same order is dropped -- silently, down the path documented as "the ordinary case, and the one that must stay silent". Buy 2, one fills in-cycle, the cancel times out, the remainder fills a minute later: the venue says 2 of 2 forever, the book holds 1, and one contract sits at the venue for the rest of its life against a measured 27%-a-day decay. | `engine.py:732` |
| B7 | **Two dashboard handlers still read the loop's shared SQLite connection without the write lock**, and consume rows outside their own error guard: `order_details` (no lock, no row-shape guard, reached from `/api/webull`) and `/api/refusals` (two unlocked `fetchall()`s whose rows are consumed outside the `try`). Same class as the two live 500s fixed this morning, same shape, missed twice. | `storage/roundtrips.py:204`, `web/api.py:3071` |
| B8 | **A full-capability cycle that proposes nothing records no reason at all.** `propose` has six bare `continue`s and none touches `result.errors`; when the scorer returns an empty list the loop does not even run. Reproduced live on HEAD: L4, a 2,297-contract chain, 80 affordable, `cands=0 errors=[] rejection rows=0`. Indistinguishable from a crashed proposer. **The regression test named after this exact mistake is red on HEAD.** Section 8 says the product of the next two weeks is the collected record of what was considered and what stopped it; on these cycles there is no record. | `app.py:1620` |

### 9.2 Majors

| # | Gap | Where |
|---|---|---|
| M1 | A **sell larger than the position** takes the reducing branch, re-bases `avg_cost` to the fill price and lets quantity go negative -- an uncovered short on the book, which `_run_exits` then sells again every cycle. `Engine._unbookable` already refuses exactly this on the discovery path, with the reasoning written out; the submit path has no equivalent. Two paths into one book with opposite policies. | `risk/portfolio.py:238` |
| M2 | **Fills are stored with the venue's own UTC offset** and both readers `ORDER BY` that TEXT column, i.e. lexicographically. `'...T09:40:00-04:00'` sorts before `'...T13:35:00+00:00'` though it is five minutes later. `rebuild_portfolio` is the authoritative boot read, so a second venue in another zone can replay a sell before its buy -- which `apply_fill` refuses and discards. | `storage/trades.py:157`, `:375`, `roundtrips.py:316` |
| M3 | The **robots.txt gate for `api.nasdaq.com` is never consulted.** `nasdaq_allowed` defaults to False, is exported, has nine test references and zero callers, while the Nasdaq chain client is registered unconditionally in the router. The host publishes a blanket `Disallow: /`. Setting `TBOT_ALLOW_NASDAQ=0` changes nothing today. | `data/spot.py:222`, `app.py:2111` |
| M4 | **`record_account_snapshot` has no caller** -- `account_snapshot` is still 0 rows on the live ledger, which is the condition its own docstring describes in the past tense. No equity path, no reserve split and no `friction_spent_today` survives a restart, and the bot has restarted six times in four days. | `storage/trades.py:303` |
| M5 | **`commission_per_contract` is read from the un-overlaid config.** `fees.commission_per_contract()` calls a bare `load_config()` -- DEFAULTS plus environment, no `bot_config` overlay -- so the settings row IBKR will need is inert while `/api/status` shows it applied. | `broker/fees.py:124` |
| M6 | **SIGTERM under `--serve` never stops the trading loop.** Handlers install only on the main thread, uvicorn owns the signals, and `create_app` registers no shutdown hook. `app.close()` then tears down the fetcher, five httpx clients, the venue adapter and the mirror while a cycle is in flight, and the daemon thread dies before its `finally`. | `app.py:2695-2719` |
| M7 | **Everything `run_once` does before `Engine.tick` is outside every budget and every measurement** -- the chart read (25s + 20s fallback), the quote (10s), the spot poll (5s) and the venue health round trip. `tick` then starts a fresh 30-second deadline, so a 100-second cycle reports `elapsed_s` of 30 with no `INGEST_SLOW` row and nothing saying why. | `app.py:304` |
| M8 | **The Postgres mirror copies one table of twenty-five** -- `chain_summary` and `bot_config` -- and blanks `atm_iv` and `put_call_oi_ratio` on the rows it does send. "Local disk is the primary store, Postgres is a mirror" is the stated recovery position; the mirror holds no fill, no order, no decision, no refusal. Its `status()` is on no panel. | `app.py:672`, `:676` |
| M9 | **No build identity and no rollback.** The service runs an editable install of the working tree: whatever is in `src/` at the next restart is what trades. `version` has read `0.1.0` across every commit, no `__version__` or SHA exists anywhere, and `/api/status` carries none. No result -- fill, decision or cycle -- can be attributed to the code that produced it. | `pyproject.toml:3`, `ops/service.py:89` |
| M10 | **`/api/freshness` computes the spot-disagreement veto from one hand-picked source** (`view.quote.last`) instead of the rotation's widest gap, which is what the loop vetoes on and what `spot.py` argues for: "a corroboration check that quotes its friendliest source is not a check." The panel can show "correction: available" on a cycle the loop refused, and the inverse. | `web/api.py:2025-2026` |
| M11 | **The cross-snapshot fallback `Mark` is built without `recorded=`**, which defaults to 0.0 while `value` holds the real mid. `/api/freshness` then publishes `recorded: 0.0` with a fabricated divergence and the held-positions table renders a $792 position's recorded price as **$0.00** -- most likely exactly when the router switches source mid-session. | `app.py:1973-1975` |
| M12 | **The Nasdaq chain is seeded from the bar cache with no age bound.** Nasdaq publishes no underlying, so this seed sets every IV and every greek in the book. `get_regime` already declares a series older than 900s too stale to read -- but it only nulls `dashboard.intraday`, it never clears `bar_cache["series"]`, so the chart gives the series up and the chain keeps pricing from it. | `app.py:2145-2147` |
| M13 | **The whole trading panel is Webull-by-name.** `WEBULL = "webull"` gates positions, trades, the mandate and the stranded list; a second venue's position becomes a bare `committed_elsewhere` number with no symbol, and when that venue is halted the panel serves `stranded: []` with `stranded_cost_basis: 0` -- alarming and simultaneously reporting nothing at risk. | `web/api.py:1293`, `:1486`, `:2229` |

### 9.3 What the skeptics killed

Recorded so they are not re-found. R7's friction counter lagging by half a round
trip (no execution path -- R3 caps the spread first); the idempotency key having
no venue component (true, but `Engine` holds exactly one broker, so it is a
phase-2 item already in 8.1); the lab reading lessons without a point-in-time
gate (the lab is not a backtest and never simulates a past date); the venue panel
folding other venues into `committed` (the docstring was misread; the code
handles it).

---

## 10. Measured 2026-09-15, and reported nowhere else

Three results that existed only in a chat transcript. Each was measured; each
changes a decision; none of them was written down until now.

### 10.1 The opening-window hypothesis, on a year of real data

The operator's hypothesis, in their words: *"Tesla has expiry of Monday,
Wednesday and Friday right? So mostly Tesla makes money in the opening of the
session ... in just one or two hours you make the most profit. And the premium
for that particular day will be less."*

Three claims that can fail separately, tested separately against **251 sessions
/ 97,468 one-minute bars** fetched from a source whose robots.txt was checked
first (`api.marketdata.app`: no blanket disallow, names `anthropic-ai` with
`Allow: /`). Yahoo was **rejected** -- blanket `User-agent: * / Disallow: /`.
Stooq was **rejected** -- a JavaScript proof-of-work interstitial is an explicit
technical measure against automated access.

| claim | verdict | the numbers |
|---|---|---|
| **C1** Mon/Wed/Fri expiries | **half true, and young** | the structure has existed only since **2026-02-02** -- 32 weeks. The 20 weeks before it were Friday-only, verified independently (Mon/Wed expiries return `no_data`). Same-day expiry exists on **46% of sessions**, essentially never Tue or Thu |
| **C2** most of the move is in the open | **CONFIRMED as a fact** | first 2h carry **46.4% of the day's path** against 30.8% if uniform; 09:30-10:00 minute bars move **3.06x** the 14:00 bars. n=248, above the floor |
| **C2** ...and it is therefore an edge | **NOT SUPPORTED** | the repo's own entry rule over those sessions: **t = 0.37 / 1.87 / 0.84** at 30m / 1h / 2h. None significant, against an unconditional control of -2 to +3 bp. The split-half at 2h (+4.2bp vs +14.9bp) is not stable |
| **C3** cheaper premium pays more | **first half confirmed, second REFUTED** | premium does fall and leverage does rise toward expiry (n>=40/bucket). But at 30m, 1h **and** 2h the 1-3 DTE bucket is the **worst** of the three: its p10 is **-55.9%** at 30m against -37.2% at 8-14 DTE. **It loses faster than it wins** |

**The operator was right about something this repo had wrong.** The 65%/day
decay ceiling is *not* an independent finding about 0DTE -- it is
`theta_budget * SESSION_HOURS / max_hold_hours`, so at a 30-minute hold it
becomes **260%/day and admits every expiry-day contract**. It is an artifact of
the two-hour hold. Shortening the hold still does not make the near-dated
contract win.

**THE LIMIT THAT MATTERS MORE THAN ANY RESULT ABOVE.** No intraday option prices
exist for this account at any price. Every historical option row reachable is a
**16:00 ET snapshot**, confirmed on two independent endpoints; an intraday
datetime is silently rounded to the close. So the real P&L of buying a 0/1-DTE
contract at 09:46 and selling it at 10:16 **has never been measured** -- not by
this analysis, and not by the repo's own 270-window replay. Every option return
above is MODELLED from published greeks, never recorded, and the model holds
implied volatility constant, which **flatters** the near-dated contract because
front-expiry IV typically falls through the morning.

**What would settle it:** one month of intraday option quotes at 1-5 minute
resolution for the front two expiries. The bot already writes `chain_summary`
every cycle and stores **no per-contract quotes**; a recorder covering
09:30-11:30 is the cheapest path and needs no vendor.

### 10.2 The per-contract cap at a $1,000 float

Swept **every $25 from $50 to $1,000** against the repo's captured chain.

* **Intraday, the curve is flat.** Median break-even is **$1.30-$1.45 (0.35-0.42%
  of spot) at every cap from $125 to $1,000** -- an 11% spread across a 700%
  change in cap. Marginal value of the next $25 measured **$0.00 at 12 of 38
  steps and negative at 8**. Break-even is friction-per-share over delta, and
  both scale with the cap, so the ratio is invariant.
* **The identity underneath it.** Under the contract's own implied vol, expected
  P&L of buying at the ask and selling at the bid is **exactly -(spread + fees)**
  -- verified by Monte Carlo, 400,000 paths per contract, drift zero to within
  error against $4-$20 of friction. **The cap does not choose between positive
  and negative expectancy. It chooses the size of the negative number.**
* **Required win rate: 52.96% at $250, 53.67% at $300, 54.35% at $450.**
  Demonstrating any of them at 80% power needs **810-1,900 graded round trips**.
* **$250 stays**, and the $1,000 float is not a reason to raise it: the loss rate
  is the same *percentage* at every cap, so a bigger cap only raises the dollars.
* Caps that are simply wrong: **$50-$100** (zero tradeable contracts -- a halt
  wearing the costume of a limit); **above $500** (R2 refuses any position over
  half of equity and BOUNDS caps that fraction); **$1,000** (per-trade friction
  equals the entire daily friction budget).
* The standing **$15-46 round trip** figure describes contracts with a **median
  ask of $1,035** -- four times any reachable cap. Inside a $250 cap the measured
  median round trip is **$5.00**. R6, the cost gate, is consequently **inert**:
  17 of 17 affordable contracts clear it.

### 10.3 A config change can pass 2,449 tests and not take effect

Measured, on this machine, today. The float was moved to $1,000 in `DEFAULTS`,
the suite was green, the service was restarted -- and `/api/status` still read
`capital: 500.0`.

`~/.trading-bot/config_cache.json` held five stale rows, and the settings cache
**outranks the built-in configuration** by design. `config_sync` reported the
drift correctly and the documented remedy cleared it, but **nothing failed**:
not a test, not a boot check, not a panel. It was caught only because the
running value was read back rather than the commit being trusted.

**The lesson is not about capital.** Any operator-facing default -- a halt
fraction, a contract cap, a threshold -- can be changed, committed, tested,
deployed, and silently not applied. **After changing a default, read it back off
`/api/status` or the drift report.** A green suite says the code is right about
the file; it says nothing about which file the running process is reading.

Worth a boot-time check that logs at WARNING when the cache disagrees with
`DEFAULTS`, which is a smaller change than the class of bug it closes.

---

## 11. Nine stale branches, triaged 2026-09-15

They predate today's 60 commits and nobody knew whether they were superseded or
still wanted. Each was read against `base_tsla` with file:line evidence both
ways. **Eight are superseded. One is wanted for a single four-line edit, which
has been taken, and not for the branch.**

They are left in place rather than deleted -- they are checked out in old agent
worktrees, and the verdict below is the part worth keeping. **Do not merge any
of them.** Every one is built on a `base_tsla` that has since moved, and the
evidence for that is the point of this section: merging would *revert* newer
work in five of the nine.

| branch | verdict | if merged it would |
|---|---|---|
| `feat/intraday-bars` | superseded | **revert** `gap_adjusted()`, `closed_only()` and `missed_bars()` -- its `bars.py` is a strict subset |
| `feat/opening-drive` | superseded | **drop the `_is_rich` richness gate** at `opening_drive.py:547` -- i.e. loosen entry |
| `fix/config-and-parser-dispatch` | superseded | nothing; all three fixes and their guard tests are on base |
| `fix/dashboard-renders` | superseded | nothing; its 84-line test file is a subset of base's 738-line one |
| `fix/exits-reachable` | superseded | **reopen the `UNPRICEABLE` xfail** that base has since closed |
| `fix/learning-durability` | superseded | **loosen the friction charge on open positions back to one leg**, flipping the sign on every lesson near breakeven |
| `fix/simulator-honest-fills` | superseded | **revert `exits.py`'s `sellable` argument** and reintroduce the stop-cannot-fill defect found downstream of it |
| `fix/watchlist-honest-odds` | superseded | nothing; but its `watchlist.py` predates the affordability-before-ranking rework |
| `fix/consistency-and-durability` | **partly wanted** | four of its six fixes are already in; see below |

**The one that was wanted.** `fix/consistency-and-durability` carried six
correctness fixes. Four are on base already (the stop race, the orphaned
`gex_levels` write, the working remainder, the per-minute idempotency key). The
other two:

* **`publish_cycle` had no caller** -- taken today, as a four-line-to-one-call
  edit rather than a merge. Measured at a **35.17% torn-read rate** against the
  four-rebind writer; 0.01% after. See the commit and its call-path test.
* **The copy-on-write `Book`** (torn equity between a position and the cash that
  paid for it) -- **done 2026-09-15 20:0x ET, as the planned refactor this row
  called for and not as a merge.** The precondition the deferral stated was met
  exactly: 19:35 ET, market closed, book flat (0 open, cash == equity ==
  $895.84). The branch's design was ported onto today's 638-line `portfolio.py`
  rather than its own 226-line ancestor, so none of base's six newer fixes were
  reverted -- Eastern-date booking, the venue label and its `a+b` disagreement
  case, `fees_by_day`, `last_round_trip`, the float/reserve ratchet and the
  idempotency-key change are all still there and still tested.

---

## 12. The previous-days re-audit, 2026-09-15 evening

Asked for directly: *"check from the previous days as well. If there's something
missing, to be merged, just merge those. Or if there are any features that need
to be fixed, fix those and merge those."* Answered mechanically rather than from
memory, because §11's triage was done by reading and reading can miss things.

**Three instruments, not one.**

1. `scripts/validate_requirements.py` -- the repo's own AST call-graph tool,
   which reports every symbol unreachable from `tbot.app:main` / `:build`.
   **79 pass, 0 fail.** (16 of the 79 rest on a string match or a file
   existing, which proves presence and not wiring; that caveat is the tool's
   own and is printed on every run.)
2. `git cherry base_tsla <branch>` over **every** branch in the repo, not the
   nine that were known about. Patch-id equivalence, so it is indifferent to
   commit hashes, rebases and cherry-picks.
3. The §3 register, re-checked entry by entry against base rather than trusted.

**What the sweep found.** Ten branches are not ancestors of `base_tsla`. Seven
of the nine from 09-08 are *provably* already in base -- `git cherry` marks an
equivalent patch present. Three needed a hand read:

| branch | `git cherry` | verdict on inspection |
|---|---|---|
| `feat/opening-drive` | not in base | superseded. Base's `opening_drive.py` is **725 lines to the branch's 525**, with 1,202 lines of tests to its 700, and the same 7 config keys. The feature was rebuilt larger, so the patch-id differs |
| `fix/consistency-and-durability` | not in base | **five of six now in base; the sixth is the `Book`, done today.** See §11 |
| `worktree-wf_4537351e-809-2` | not in base (4) | traced commit by commit; every one's substance is on base |

**And the register was stale, in the direction that matters.** Three of §3's
four open rows were describing work that had since landed -- the staleness gate
is R9, degraded mode is the capability ladder, `publish_cycle` was wired this
afternoon. A backlog that over-reports open items is not harmless: it is where
real ones hide. The rows are corrected above, with file:line for each.

**Nothing is left unmerged that should be merged.** The ten branches stay in
place, unmerged, for the reason §11 gives: merging any of them would revert
newer work.

---

## Credentials

`.env` is mode 600 and gitignored. `SUPABASE_DB_URL`, `OPENROUTER_API_KEY` and a
Cloudflare token were pasted into chat transcripts and **should be rotated**.
Operator action, outstanding.

The Webull SDK writes a live bearer token to `./conf/token.txt` relative to the
working directory, which the launchd plist sets to this repository. `conf/` and
`webull_*.log` are now gitignored; see `.gitignore`.

---

## 11. Measured 2026-09-17 — the strategy has no measured edge

Eight years of TSLA one-minute bars were bought from Databento for **$1.10** to
settle this. Everything below is measured on real quotes, not modelled.

This section outranks the rest of the document. Sections 1 and 2 are about
*quality* of execution; this one is about whether there is anything to execute.

### 11.1 The opening drive picks direction at chance
Out of sample, 2018-09 to 2024-09, **1,492 sessions**, entering the way the live
rule actually fires — first crossing of the 0.30% threshold inside 09:46–09:58,
held two hours, drift removed, **one observation per session** so the windows
never overlap:

    continuation (what the bot trades)   ~49.5%
    fade (the opposite)                   50.5%
    break-even an option needs            52.9%   (ExitRules.target_fraction)

`admits` refuses every variant. A directional rule at 50% loses money by the
spread and the decay; 52.9% is where it stops doing so.

**Cost:** this is the *only* strategy the bot trades. The whole live record is
4 round trips, 4 losses, 0 wins, **−$170 on a $1,000 float (−17.0%)**. The
record is consistent with chance minus friction, and no longer needs bad luck as
an explanation.

**The threshold is not a filter either.** The median |move from open| already
reached inside that window is **1.219%** — four times the 0.30% threshold — and
the rule fires on **97.8%** of sessions. A signal that fires on 97.8% of days
selects nothing. Raising the threshold does not help: swept to 2.00% it still
does not clear the base rate.

**Not fixed, and not fixable by tuning.** The remedy is to search for a
different edge, which is what the signal desk exists to do, and to keep refusing
until something clears the gate.

### 11.2 The backfill's win rate is withdrawn
`replay_drive_history` computes `move = (close - open) / open`, takes the sign of
that as the direction, enters at `open` and exits at `close`. The same number
chooses the side and settles the trade, so it buys a call at the open on exactly
the days that closed up. Measured on the real bars:

    direction from the day's close, exit at the close      98.7%
    forward return from an entry the live rule could make   ~50%

The verdict **"ADMITTED, 2,255 independent sessions, 56.7% drift-removed against
a 50.9% base, lower bound 54.6%"**, reported on the morning of 2026-09-17, is
**withdrawn**.

The module had disclosed that its signal was the day's direction rather than a
replay of the twelve-minute window — but framed the consequence as one of *how
often* the rule fires. That made a validity problem read as a frequency one, and
a win rate was then taken off it as evidence about direction.

The frequency claim was also backwards: the live 16–28 minute window crosses
0.30% on **97.8%** of sessions against the proxy's 89.7%.

**Status:** docstring corrected, verdict withdrawn in the module itself, and
`tests/test_backfill_reads_its_own_outcome.py` fails the build if a direction
claim is read out of the replay again — including any module that builds an
evidence `Claim` from its output.

### 11.3 An artefact produced and killed the same hour
Recorded because the next person to sweep this data will reach for the same
convenient entry point.

A first pass entered at the minute of **largest** move inside 09:46–09:58 and
measured **60.1%, ADMITTED, lower bound 57.6%** over 1,518 sessions, consistent
across all seven years. It was wrong. That minute is a local extreme *by
construction*, so measuring reversion from it is circular, and at 09:46 nobody
knows 09:58 will be bigger. Re-entering at the first threshold crossing
collapsed it to 50.5%.

The gate did not catch this one — the look-ahead was inside the feature, not in
the statistics — which is why it is written down rather than merely fixed.

### 11.4 `path_performance` was permanently empty — **FIXED, and it mattered**
`LearningLoop.record` never took a venue, so every `PendingDecision` carried
`None`. `calibrate` sets an untiered reflection aside rather than blend a
simulator's wins with a venue's losses, so **every** reflection was set aside and
`path_performance` stayed `{}` forever. That dict is exactly what
`earned_confidence` reads, so every path reported "never graded" and returned its
prior unchanged.

The loop recorded, resolved, and adapted **nothing**, while looking healthy.
Measured on the live service: 6 observations, `path_performance {}`.

`fill.venue` was in scope at the call site the entire time. Fixed by passing it,
persisting it across a restart, and restoring it; guarded by a test named after
the mistake.

### 11.5 Databento cannot fix §1.1 or §1.2 — there is no live licence
The key is valid: `opra-pillar.lsg.databento.com` accepts the CRAM digest and
then answers **"A live data license is required to access OPRA.PILLAR."** The
same for `XNAS.BASIC`, `XNAS.ITCH`, `DBEQ.BASIC`, `EQUS.MINI`, `EQUS.SUMMARY`.
Zero live entitlements.

Historical is no substitute: `metadata.get_dataset_range` for OPRA ended
`2026-09-17T13:30Z` against a `16:43Z` clock — **194 minutes behind**, against the
900s the live chain already assumes.

**So the $125 credit buys backfill for the learning path and nothing for the
trading path.** §1.1 (fifteen-minute book) and §1.2 (no quote sizes) stand
unchanged for live trading.

What it *can* do, priced from the vendor's own free `metadata.get_cost`:

    TSLA option chain, true 12-min window, real NBBO, per session   $0.0141
    TSLA equity one-minute bars, two years                          $0.29
    TSLA option chain cbbo-1s, one full session                     $11.12

Historical OPRA **does** carry `bid_sz_00` / `ask_sz_00` — real displayed sizes,
which no free source publishes — so §1.2 is answerable for *backtests* even
though it is not for live fills.

**Spend guard:** `tbot.data.databento` refuses any request whose reservation
would pass `databento_budget_usd` (default $100, leaving $25 of the grant in
hand). The ceiling is checked before the socket opens, an interrupted request
keeps counting at its estimate, and the total is re-read from disk every call.
Arming is a host action (`TBOT_ALLOW_DATABENTO`), never `.env`.

### 11.6 The hold is no longer a stopwatch
Behaviour change worth recording because it makes a formerly impossible reading
normal: `hours_held` can now legitimately exceed `max_hold_hours`.

`should_exit` consults the underlying's trend before selling on the clock alone,
extending in `hold_extension_hours` steps while the move still favours the
position, capped at `max_hold_hours_ceiling` (4.0, not 6.0 — at six the
session-end flatten always arrived first, and a cap that never binds is not a
limit). The branch sits **below** every money rule, so a favourable trend cannot
carry a position through its stop, its target, the decay budget or the flatten.

An unknown trend is **not** favourable, so an empty trail after a restart falls
back to the plain limit: the degraded mode of a feature that lengthens holds is
the shorter hold.

`/api/positions` now serves `exit_reason`/`exit_detail` and the page labels a
trend-extended hold, because otherwise it is indistinguishable from a stuck exit.

### 11.7 The signal desk proposes nothing — **verified silent by design, not broken**
The desk was merged to widen the search for an edge and has contributed zero
candidates. Six independent investigations plus adversarial refutation of each
reached the same verdict: **the signals are correctly wired and correctly
silent.** No fix is warranted.

An earlier draft of this row said "all ten tags report `no view` on every cycle".
That was read off a single log line and is **wrong**. The measured behaviour:

    macd_cross:          down 0.20     (a real reading on the live view)
    macd_cross_inverted: up   0.20
    live desk requires:       >= 0.40  (learning_act_threshold)

So the desk is stopped by its *acting threshold*, not by a missing input — the
distinction that separates "strict" from "defective". Three further facts settle
it, each checked against the running process:

* **There is one `MarketView`.** A single `build_view()` call site exists in all
  of `src/` (`app.py:1174`, inside `publish_view`); `Engine._run_lab` reads the
  same published object and `propose_signal_desk(view=view, ...)` receives it.
  `MarketView` is `@dataclass(frozen=True, slots=True)`. There is no field the
  lab view has and the live view lacks, which is the failure mode this row was
  opened to rule out.
* **The reading proves the inputs are populated.** A `macd_cross` reading of
  `down 0.20` can only be produced with `view.chart`, `chart.is_known`,
  `chart.just_crossed` and `accuracy.is_tradeable` all live-populated.
* **The lab trades on these same signals through that same view** — 14 books
  with 2–4 trades each. Those books run gate profiles with a lower bar
  (`EXPLORE` 0.30, `SCHEDULED` 0.00) than the live desk's 0.40, which is the
  intended division of labour: the lab explores, the desk acts.

`momentum`'s own docstring is the general case — "an ordinary session produces
nothing here. That is the point."

**Do not lower 0.40 to 0.20 to make the desk speak.** The best live reading
observed is exactly half the bar, and §11.1 is the measured result of trading a
signal that does not clear one.

### 11.8 The shadow loop collects nothing on the days it exists for
`shadow_prediction` held **0 rows** at 14:25 on 2026-09-17, the day it was
merged, after fifteen live cycles.

Not a wiring fault — `Application._record_shadow_loop` is called from the cycle
(`app.py:770`) and the table, the writer and the resolver are all present. The
condition is upstream: `record_forward_cycle` reads
`result.priced_candidates`, which `Engine.tick` appends to **inside its loop over
proposed intents** (`engine.py:1149`). No proposal, no pricing, no recording.

And nothing proposed anything all day: news 0.131 against a 0.40 floor, the
opening drive reporting "the same signal, not a new one", and all ten
signal-desk tags reporting "no view" (§11.7).

So the loop built to learn from cycles the bot does not trade learns nothing
from exactly those cycles. Its docstring said "Every cycle — trading or not",
which was true of the intent and false of the behaviour; corrected, and guarded
by a test.

**Not fixable in that module.** A candidate needs a *direction* before it can be
ranked or priced, and direction is what a strategy supplies. Inventing one in the
shadow loop would record the shadow loop's guess rather than the desk's decision,
which is worse than recording nothing. The missing piece is a strategy with a
view — §11.1 and §11.7 — and this row exists so an empty table is not read as
evidence that nothing was happening.

### 11.9 One chart read corroborated itself in the lab's control book — **FIXED**
Found while ruling out §11.7, which is the only reason it was found at all.

`lab_signals.conviction` built its first evidence path with `news_path(...)`
regardless of where the reading came from. `INSTRUMENT_READ_BY` maps both
`chart` and `structure` onto the **chart** instrument while `news` is its own,
so a chart-carried reading labelled "news" survived `_one_per_instrument`
*alongside* `chart_path` and `combine_paths` scored the two as independent
witnesses — one chart read corroborating itself, which is precisely the failure
that map and that function exist to prevent.

Reproduced at the live pairing (chart_cap 0.32, act_threshold 0.40, a
chart-carried reading of 0.20, Regime RSI 72 RISING+OVERBOUGHT):

    mislabelled "news"   0.4560   carried_by news+chart   agreed    -> CLEARS
    true provenance      0.3200   carried_by chart        single    -> does not

**1.43×, and it flipped the decision.** It also credited *news* for a trade no
headline was part of, which corrupts `path_performance` — the per-path grading
repaired the same day in §11.4.

`conviction.reading_path`'s own docstring records this bug as already fixed *in
that module*, and `decision.py:579` (the desk) has carried the fix for some
time. Only the lab's copy still had it. The lab now uses the desk's expression
character for character, deliberately: a *safer* variant here — folding an
unknown provenance onto "chart" rather than the desk's "news" — would have made
the control book measure a different rule than the one that trades, which is the
failure `test_the_lab_and_the_desk_close_on_the_same_predicate` has already
caught twice on the exit path.

`test_the_control_book_combines_exactly_as_the_desk_combines` did **not** catch
this, and is worth studying: it is named for equivalence with the desk, but
built its expectation by calling `news_path` directly. When the desk was fixed
the test kept asserting the old desk, so it pinned the lab to a superseded
version and went green. It failed the moment the lab was brought into line —
the correct behaviour looked like the regression. A test that reconstructs what
it is comparing against can drift from it silently.

**The fix makes `conviction` fire less often.** That is the direction a
correctness fix moves in, and it is another reason nothing here should be tuned
toward more trades.

### 11.10 Entry and exit timing searched, 961 variants, nothing found
The question "did we learn when to buy and sell from past data" now has a
measured answer: **yes — that neither carries information in this data.**

Six dimensions, each swept on 2018-09..2022-09 only (≈1,000 independent
sessions, one observation per session), each candidate then re-tested on the
untouched 2022-09..2024-09 block. The 2024-09..2026-09 file was never opened.

| dimension | variants | candidates | best, and why it failed |
|---|---|---|---|
| time of day | 312 | 0 | 54.7%, lower bound 48.7% at k=312 — fails the base rate |
| **hold length (when to sell)** | 52 | 0 | flat: 9 clock exits span 49.7–52.4%, 1 s.e. is 1.58pp |
| overnight gap | 81 | 1, failing | 58.2% on n=201, lower bound 51.3% at k=1, 46.3% at k=68 |
| volatility regime | 200 | 0 | best 62% on n=100, lower bound 43.8% at k=200 |
| opening-range break | 48 | 0 | best pooled 52.58% — *below* break-even before any interval |
| intraday reversal | 268 | 0 | 26 cells above break-even against a null expectation of **26.0** |

**Zero survivors.** Three of the six are not merely unproven but affirmatively
empty:

* **Hold length carries no information.** Nine clock exits from 15 minutes to
  the close span 2.7 points when one standard error is 1.58. That is a flat
  line inside noise, not a curve with a peak, and a paired McNemar against the
  bot's existing 2h hold gives p=0.29. The dimension this project assumed was
  under-explored appears to be genuinely empty.
* **Intraday reversal is exactly noise.** A 4,000-draw null simulation matched
  to each cell's own n expected 26.0 cells above break-even; the sweep produced
  26, p=0.537. The best of 268 cells has null p(any cell ≥ this) = 0.499.
* **Opening-range breaks fail before statistics.** A coin-flip placebo on the
  same entries gives a 95% band of 46.69–53.10%, and the best pooled cell
  (52.58%) sits inside it.

The live rule was independently reproduced at **51.19%** on this split, matching
the ~50% measured out of sample in §11.1.

### 11.11 A constant `break_even` turns the evidence gate into a rubber stamp
The most valuable thing the sweep produced, and it is a defect in how the gate
is *used* rather than in the gate.

`Claim.break_even` was being passed the constant 52.9% for exit rules. That
number is the break-even of the **symmetric** +50%/-50% option pair it was
measured on. An exit rule changes the payoff shape, and with it the number:

    rule                        hit rate   its OWN break-even   expectancy
    first green close after 30m   76.7%          77.8%          -0.029%
    first green close after 60m   72.9%          72.4%           ~0
    target 1% / stop 3%           65.2%          66.1%          -0.024%
    target 1% / stop 2%           62.9%          63.0%          -0.002%

Handed 0.529, `admits` **ADMITTED** `target 1% / stop 3%` at a lower bound of
60.1% — a rule that loses money on every trade in expectation. These are
lottery-ticket-selling shapes: win small, lose big, superb hit rate.

Had the exit search found a "winner", this is the trap it would have walked
into, and the gate would have blessed it. That would have been the project's
fifth false edge and the first one the gate itself certified.

**Fixed as documentation, because the gate cannot infer a payoff shape from a
win count — only the caller knows it.** `Claim.break_even` now carries the
measurement and the warning, guarded by a test.

### 11.12 Money without direction: measured, and it is not there
Three sessions of real OPRA quotes (650 MB, $0.87) against the two ways an
option can pay when direction is unavailable. Neither survives.

**Buying premium is short by a factor of ten, not a factor of 1.1.**

    to clear the spread on a 30-minute hold, realised variance must be   3.64x implied
    measured, three sessions                                            0.85x implied
    (60-minute hold needs 2.09x; 15-minute needs 6.75x)

The straddle -- the pure no-direction bet -- lost **-$23.48 per round trip at
fill prices, 1.77% of premium**, with 12.4% of windows profitable. The toll is
$22.26 a straddle and barely moves across the day. No plausible mispricing
closes a tenfold gap, so this line of attack is closed rather than
under-sampled.

**The open is expensive, and it is where this bot trades.** The morning really
does move more -- realised/implied variance 2.18, above 1.4 on all three
sessions, so "mornings are cheap" is confirmed on the *movement* side. It does
not survive the toll:

    break-even penalty, first 5 min    +2.34 / +1.04 / +1.34 pp
    first 10 min (same sign 3/3)       +1.54 / +1.06 / +0.55 pp
    opening straddle, at fill prices   -$28.97

More movement, more spread, no net. The opening drive fires inside that window.

**Time of day is not a lever.** The full-day span of half-hour break-even is
1.12 / 0.73 / 0.64 pp, and after 10:00 the ordering does not repeat between
sessions (Spearman -0.73 to +0.39 -- the cheapest half-hour was 14:00, 14:30 and
11:00 on the three days). Against a 2.0-3.2 pp shortfall, the entire clock lever
is at most a third of the gap and is a penalty to avoid rather than an edge.

**The cross-section IS the lever -- and it is already pulled.** The cheapest
affordable contract's break-even sits 0.81-1.10 pp below the median's at any
instant, which beats the clock on 2 of 3 sessions and is available every minute.
That is exactly `app._hit_rate_needed`, `(pays + cost) / (2 * pays)`, which has
been the primary sort key for both the news path and the signal desk for some
time; its own docstring already records the same 70.0%-270.2% spread this
measurement rediscovered.

So the one lever that exists was already implemented, and the gap survives it.

**What this closes.** Every source of edge this project has tested is now
measured and absent: direction at 2 hours (~50%, 1,492 sessions), direction at 5
minutes (0.5019 against a 0.5051 base, calibration worse than a coin), 961 rule
variants over six dimensions, volatility mispricing, time-of-day friction, and
the convexity of a long option. What has NOT been tested is the option chain's
own information -- flow, put/call balance, skew, gamma exposure -- which the bot
collects on 4,882 contracts every cycle and has never mined.

---

## 12. The exit arms: what the live shadow can and cannot show (13 Oct 2026)

**Five arms run live; three are studied offline.** The shadow evaluates an arm only while
a lot is in the book, and with the operator's $12 quick-profit tier on the live exit sells
at +$12. A take-profit above +$12 (TP15, TP25) and a lock armed at +$12 (LK12_6) can
therefore never fire in the live shadow: they would read "compared, no difference" for
ever and reach the 30-window floor on a history of zeros. They are `OFFLINE_ARMS` in
`tbot.risk.exit_arms`, never written live, and are evaluated from the recorded book by
`scripts/replay_exit_arms.py` (the exit-replay study), which walks each lot's whole
recorded bid path. TP8 sits below the tier and stays in the live shadow.

**Each arm is graded from its own first row.** `/api/exit_arms` used to take the earliest
row of any arm as every arm's start, so an arm added later inherited the older arms'
lot count. An arm with no row reads "no data yet". The table records no cycle in which
the step ran, so the first row is the only evidence an arm was running; a never-firing
arm therefore stays "no data yet" until it fires once. That is the conservative reading
(unknown is not zero) and its cost: a quiet arm's sample starts at its first firing, which
biases its mean away from zero. A heartbeat row per arm per session would remove the bias;
it is not built.

---

## 13. The operator's caps of 13 Oct 2026 (STACK-1, commit 1)

**What moved.** Three built-in defaults, on the operator's words "Max trades per day make
it 15" and "you can increase the buying cap":

| key | before | now | profile |
|---|---|---|---|
| `max_trades_per_day` | 20 | 15 | every profile (a lower count only tightens prod) |
| `opening_drive_max_fires_per_day` | 8 | 15 | paper; prod stays clamped to 1 (`PROD_CEILINGS`) |
| `max_position_fraction` | 0.25 | 0.40 | **paper only**: prod keeps 0.25 (new `PROD_CEILINGS` row, `PREVIOUS_CAPS`) |

**What it is worth, measured.** On the $344.88 trading base R2's cap moves from $86.22 to
$137.95 (`min(base x fraction, max_cost_per_contract)`; at the configured $1,000 float the
$250 contract ceiling is the tighter of the two, so the old "cap and fraction agree"
identity no longer holds on paper, by decision). R7's friction budget is 5% of the base,
$17.24, and a round trip at the cost gate's $3.00 ceiling uses $3.00 of it: it binds at
about 5 to 6 trades, well before 15. The drive's 30-minute re-fire gap allows at most 12
fires a window, so its cap of 15 is one the clock never reaches. A larger position is a
larger loss on the same stop (-50% of a $138 position is $69, 20% of the base); the kill
switch (0.50) and the drawdown halt (0.80) are unchanged and are the bounds on that.

**Deployment order, and why it matters.** `ConfigTable.seed` writes every key
`ON CONFLICT DO NOTHING`, so the live settings table almost certainly holds 20, 8 and 0.25,
and a row outranks a default: merging this and starting would change nothing, silently
(section 10.3 is the same failure). Merge, then clear the three rows by name,
`python -m tbot.storage.config_sync --apply max_trades_per_day opening_drive_max_fires_per_day max_position_fraction`,
then start. The boot now logs an INFO line with the three values and where each came from,
and an ERROR (a row or line equal to the old default) or WARNING (any other disagreement)
naming every such key and that command; the Switches page draws the same reading.

**The way back** is three rows set to 20, 8 and 0.25 (or the three `TBOT_*` lines), then a
restart. Unlike the 5 Oct rollback these rows are not protected from a bare `--apply`: a row
equal to an old default cannot be told from a stale seeded one, so never run a bare
`--apply` after setting them.

**Downstream, named so nobody finds it by surprise.** The entry-arms registry hashes
`max_position_fraction` and the drive's fire cap from the shipped defaults, so its hash
changes: output made after this is a new registry and is never pooled with the earlier
forward sample (that is the registry working as designed). The open-clock replay follows
"the rule as shipped" and now prints a 40% cap; its tests that reproduce the twelve REAL
entries pin 0.25, the fraction they were decided under.

**Not verified.** No live boot against the real settings table was run (no `.env`, no
network, no Postgres); the claim that the table holds the old rows rests on `seed`'s
documented behaviour and the 14 Sep measurement in `tests/test_config_sync.py`.

---

## 14. The dynamic exit: a dial and an early cut built, the rest design only (13 Oct 2026, STACK-1 commit 2)

**Built, at the values the ladder always had.** `stop_fraction` 0.50 (0.10 to 0.50, a row and
a `TBOT_STOP_FRACTION` line alike), `loser_cut_enabled` False, `loser_cut_minutes` 10 (3 to
60), `loser_cut_reach_dollars` 5 (1 to 20), the exit reason `LOSER_CUT` (a long lot under its
price paid, `loser_cut_minutes` trading minutes after its own fill, that never printed a
readable bid at paid + the reach; a fresh printed bid and an established peak, or it does not
fire), and three shadow arms in `risk/exit_arms.py`: CUT5, CUT10 and D7P5. A merge changes no
exit decision on any path (`tests/test_dyn_lite_equivalence.py`, the eleven real recorded
paths through the rules `app.build` constructs). `loser_cut_enabled` is held OFF on a prod
profile (`PROD_PINNED`).

**What "never reached" rests on, and what it does not.** The peak is the highest readable
PRINTED bid since the fill: the engine's own readings while it watches the lot, and, after a
restart, the same readings re-derived from the recorded option book
(`tbot.risk.loser_cut.derive_peak_from_book`; no table and no writer were added). A path with
a stretch of more than five minutes unread, a book file the reader had to skip, an
unconfigured `parquet_dir` or no rows is "not established" and the cut declines the lot: the
stop is the backstop. Costs of that conservatism, named: a restart that takes more than five
minutes ends the cut for every lot held across it; a contract that leaves the option book's
research band (|delta| 0.02-0.70, dte <= 60) mid-hold does the same.

**The evidence, and its limits** (`docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md`,
git-ignored): the early cut is the only component with a consistent sign (+$55 / +$35 / +$42
against the one-hour clock on the lots that never reached +$5, sets A / A20 / B of 26 / 20 /
22 real lots), and a tighter stop is acceptable only with it. No design in the replay made
money (the best -$24 / -$18 / -$92), none passed the pre-registered robustness bar (0 of 108
cells), each set is below the floor of 30 independent windows (17 / 14 / 11) and in-sample, and
the repository's 2,014-session study found reversal exits worse than a plain hold. The cut is a
hypothesis recorded, not a finding.

**The +$55 / +$35 / +$42 is a hindsight slice, and the causal rule is not it.** It is the
cut against the clock on the lots that, looking back, never reached +$5. The rule that can
actually run also sells lots that would LATER have reached it, and the note's whole-book
totals show that: the early cut with the +$12 tier (TIER12 + E1) -$100 / -$88 / -$101
against the stop-25 ladder's -$98 / -$110 / -$141, level within noise. On the eleven REAL
recorded paths of 28-29 Sep (S0 prices, $0.12 fees, descriptive, in-sample) the cut ON would
have sold 9 of 11 lots at their first fresh reading after ten trading minutes under the
price; 6 of those 9 later printed paid + $5 or more, and three were lots the old ladder
sold for +$12 to +$15 on the tier. The total moves from -$22.32 to -$54.32. That is a
description of eleven lots (five independent windows), not a refutation of the replay's
larger sets -- and it is the reason the switch ships OFF and the arms exist.

**D7P5 is built as the brief words it:** the +$5 gate is LATCHED by an earlier peak (the
replay ran that as its LATCH sensitivity); its primary convention also required the firing
reading to be at or above the gate.

**Design only, not built:** the full switchable dynamic mode (a MACD / RSI hold vote, a profit
lock floor, a loser clock, an effective-stop accessor, the engine's bar feed) is
`docs/audit/research/design-dynamic-exit-2026-10-13.md`. There is no MACD arm: the replay's D6a
needs an indicator history chained over up to five prior sessions, which the live shadow does
not have. The order the design recommends is: collect CUT5 / CUT10 / D7P5 rows to the floor,
then decide.

**Not verified.** No live boot, no order, no real quote: everything above is code run against
recorded paths and synthetic books. The R6 cost gate is deliberately unchanged
(`min(stated target, +50%, quick_profit_dollars)`): nothing here is a target.

---

## 15. The daily research run: one command, and a page that shows it (RESEARCH-RUNNER, 13 Oct 2026)

**What this closes.** ENTRY-ARMS-2, ENTRY-TRACK and the exit-arms replay were built, tested
and verified, and nothing ran them and no page showed their output ("a component that is
built, tested and never called is not a feature"). `scripts/research_daily.py` is the one
caller, and `GET /api/research_daily` with the Learning tab's "Daily research run" panel is
the reader. **Nothing is installed or scheduled**: launchd is refused on this machine and the
runner must never run inside the trading loop, so a person, or the lead's in-session
scheduler, runs it.

**How to run it** (from the repository root, after the 16:05 ET close, on a trading day):

    ./.venv/bin/python scripts/research_daily.py

It reads the data directory from the repository's own loader (`load_config` `data_dir`);
`--data-dir`, `--parquet` and `--sqlite` override, and `--allow-non-trading-day` is passed to
the entry-arms replay (which otherwise refuses a day the market was shut). It **refuses
09:20 to 16:05 ET on a weekday** and says so, reading and writing nothing; `--force` lifts
only that refusal, not the replay script's own (a forced run in session records the replay as
`refused`). Exit codes: 0 written and no step failed, 1 a step failed (or the ledger could not
be copied), 2 the report could not be written, 3 refused.

**What it runs, in order** (each its own subprocess at `nice 19` with a ceiling of 60, 15 and
30 minutes, and a recorded outcome; a failing step is recorded and the next still runs):

| step | tool | reads | writes |
|---|---|---|---|
| `entry_arms` | `scripts/replay_entry_arms.py` | option book, bars book, the ledger copy | `<data_dir>/entry_arms.json` (its own cache, replaced by key) |
| `entry_track` | `scripts/entry_track.py` | the closed trips of the run's Eastern date and the trading session before it (from the ledger copy), the option book | `<data_dir>/research_daily/entry_track/<date>/` (only the newest run's pair) |
| `exit_arms` | `scripts/replay_exit_arms.py` | option book, the ledger copy | nothing of its own: its printed table is kept in the report |

The live ledger is opened once, on a `mode=ro` connection, and copied with sqlite's backup API
into a temporary directory that is removed afterwards; **every step reads that copy**, so the
three steps see one snapshot and none can write the live file. (A read-only open of a
WAL-mode ledger with no other process attached can leave empty `-wal`/`-shm` files beside it;
the database file itself is never touched. The live bot holds them open anyway.)

**What a step's status means.** `ok` measured something at or above its floor;
`insufficient` measured something below the 30-window floor (a description, not a finding);
`withheld` its own verdict was withheld; `no_data` measured nothing, or had nothing to run on
(the tracker is not started on an empty list); `refused` the script declined to run and wrote
nothing; `failed` a timeout, a crash, an unreadable ledger, or **exit 0 with no count of what
was measured**; `skipped` the ledger copy was not there. `ok` is never reported on an empty
step. The overall state is `failed` > `incomplete` (a step with no data, refused or skipped)
> `insufficient` > `ok`.

**What it writes.** `<data_dir>/research_daily/YYYY-MM-DD.json` (the run's Eastern market
date; rewritten whole, so a second run the same day replaces it and appends nothing) and a
`latest.json` pointer that only moves forward. Each step carries its venue, source and tier,
the exact command, exit code, seconds, input date span, the facts it printed and the tail of
its output. The page serves it with its age, the date it covers and NOT CURRENT when no run
has been written since the last close, with absolute paths reduced to file names (the page is
reachable through a tunnel).

**The four things.** Writer: this command, once after the close (its inputs are written by the
recorders once per 60-second cycle). Reader: `/api/research_daily` and the panel; the module
the endpoint imports (`tbot.research.research_daily_report`) cannot start a process or open a
database, by test. Across a restart: stateless, rebuilt from the book and the ledger. Venue:
Webull only for the arms; a track carries each entry's own fill venue; tiers are never blended.

**Not run, not verified.**

* `scripts/replay_tier.py` (TRAIN-FF) is not part of it: it needs a registry a person has
  registered, and no run can supply one.
* **Not run against the live data directory or the live ledger.** Everything above was run
  on synthetic books and ledgers built from the repository's own schema (real child
  processes, real exit codes); how long a replay takes on the real book, and what the real
  ledger's copy weighs, are unmeasured. Each step's ceiling is a guess, not a measurement.
* The entry-arms replay keeps its own clock, so no automated test of the runner can
  assert that step's `ok` at an hour inside the trading day; the classification of its real
  output is tested by running the script in-process with its clock injected.
* `scripts/replay_exit_arms.py` builds its read-only URI without percent-encoding; a
  `TMPDIR` containing `#` or `?` would break it (the runner's copy lives under the system
  temporary directory).
* A track directory is pruned to the newest run of its date. A trade that closes after a
  run therefore replaces that date's files on the next run, as intended; nothing is kept
  of the earlier pair.

**Rollback.** Stop calling it. Nothing in the bot, the loop or the dashboard's other panels
depends on it, and the page shows "not produced yet" when no report exists.
