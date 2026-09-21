# 🔴 STATUS BOARD — the gaps, grouped by what fixes each one

Everything that already works is in [`DONE.md`](DONE.md). This file is gaps only.

Verified live **2026-09-21 00:1x ET**. `main` green, service live, equity
**$1,103.95** (`/api/account`, read 2026-09-21T05:15Z).
**Re-run at 2026-09-21T05:14:08Z** in this block's worktree:
`ruff check src tests scripts` → *All checks passed*, and `pytest` → **exit 0,
3,677 collected: 3,670 passed, 6 skipped, 1 xfailed**. The board said
**3,673**; a suite size is a figure like any other, so it now carries the
instant and the tree it was counted in rather than standing bare.

**Merged since the last board:** Block R (every figure carries the instant it
was measured; the Nasdaq terms gate), Block N (Tesla's own IR feed, shipped
off because its terms could not be read), and three wiring fixes — the opening
drive's seven unbounded numbers, a latched streak halt that rendered as "Not
halted", and an endpoint guard a `//` comment could satisfy.

**Jump to what fixes it:** [🅆 Webull](#-webull) · [🅳 Databento](#-databento) ·
[📰 News sources](#-news-sources--the-binding-constraint) ·
[🛠️ Code](#️-code--things-i-can-build) · [⏱️ Time](#️-time--nothing-else-closes-these) ·
[🚫 Nobody](#-nobody-can-fix-these)

---

# ⚠️ CORRECTIONS — 2026-09-20/21, after 165 audit agents

**Eleven things on this board were wrong. They are corrected here rather than
quietly edited, because a board that misreports is the defect it exists to
prevent.** Items 10 and 11 were added at 01:2x ET on 2026-09-21 and are
corrections to figures **this board published a few hours earlier** — the
freshness table below, and a spot-agreement figure I was asked to change and
could not verify.

### 1. 🚨 The Webull HTTP 401 was never a valid test — and the route is closed

`WEBULL_DATA_APP_KEY` is **21 characters beginning with `<`** — the literal
placeholder `<production data key>`. `WEBULL_DATA_APP_SECRET` likewise. The
working trading key is 35 real characters, which is the contrast that makes it
obvious. **Every 401 I reported was the server rejecting placeholder text.**

I put that 401 at the top of this board as *"the binding blocker"* six times.

**And fixing it would not have helped.** Webull's own caution box documents that
**the consumer OPRA subscription does not carry to OpenAPI**. The "two free
questions" I told you to ask first are already answered in their docs: **no**.
Filling those credentials is hygiene, not a route to real-time.

### 2. Real-time options at **$0** does exist — Tradier

*"Real-time data is available to all Tradier Brokerage account holders for
US-based stocks and options."* **Lite plan $0/mo**, API included, $0 minimum,
OPRA's $1.25 absorbed. Supplies **19 of 23** fields in one call — including
`bid_date`/`ask_date`, **per-side publisher timestamps**, the field this repo
most needs and has on **zero rows, ever**.
**Unverified:** professional status is not addressed anywhere in their docs. Do
not assume $0 until the subscriber agreement is read.

### 3. A dead critical source means **no entries**, not half size

I wrote that L3 halves position size. Measured: `critical_dead` routes to
**L2_DEFENSIVE** — `may_open: False`, size multiplier **0.0**. `cboe_delayed` is
`critical: true, status: dead` right now. **I understated this one.**

### 4. `bing_news` reports **HEALTHY** and returns **zero items**

Three fetches with the bot's own UA: HTTP 200, 662 bytes, **0 items**. It
supplies **14,719 of 16,274** stored news items — **90.5%** of the corpus — and
news is the binding constraint. The two feeds this board *does* name as dead are
merely quiet on a weekend; the one it does not name is empty.

### 5. Equity is **$1,103.4707**, not $1,103.9507

Stated in bold three times, and DONE.md calls it *"preserved to the cent"*. The
fee correction applies to future fills only; all 26 existing rows carry the old
basis. **Overstated by exactly $0.48005.**

### 6. The chain-age gap is only **half** blocked

`_age_at_least_s` already computes an honest floor from the exchange calendar,
**with no credential and no vendor**, and is serving **117,878 s** on
`/api/market` while R9, the router ceiling and the freshness term all read
**900** — **131× understated**. The honest number is written, merged, and wired
to a dashboard header only.

### 7. `r9_quote_freshness` has **never bound**

`quote_age_s` returns the 900.0 constant for every unstamped row, and **every
row is unstamped**. The `_age_at_least_s` floor lives in `web/api.py`, not in
`risk/`. **The system cannot tell 900 seconds from 31 hours** — which is the
real argument for a publisher-stamped feed, not the 15 minutes.

### 8. The GEX two-spot defect **no longer exists**

I listed it as live. Both call sites pass `snap.spot`; there is exactly one spot
in the number. No dollar error to quantify.

### 9. `PENDING.md`'s readiness figures are stale on all four numbers

It says 13 trades / 4 days / Wilson 12.68% / breakeven 25.30%. Live: **12 / 3 /
13.81% / 19.50%**. This board matches the live system; PENDING.md does not.

### 10. The Cboe-vs-Nasdaq freshness table was wrong in twelve of its sixteen cells

I published it at 00:1x ET tonight. Four audit agents independently called one
cell "arithmetically impossible". They were right, and the cause was a method I
never wrote down, which is the whole reason this repository requires a figure to
carry its instant and its population.

**The method I actually used, recovered by reproducing it exactly:** effective
age = `data_age_s + (recorded_at − snapshot_ts)`. That adds the **SQLite write
latency** — the gap between building a snapshot and writing its summary row —
to an age that the risk engine never sees, because the decision is taken in the
same cycle from the in-memory snapshot. Worse, for Cboe it **double-counts**:
`data_age_s` is already `(ingest_ts − snapshot_ts) + assumed_delay_s`
(`src/tbot/data/chain.py:670-671`, the implementation, not the docstring), so the
vendor-file gap goes in twice.

| cell | published 00:1x ET | re-derived 05:07:57Z | why |
|---|---|---|---|
| snapshots, Nasdaq | 1,353 | **1,343** | reproduced the mistake exactly: a 13:30–20:00 **UTC** clock window with no trading-day test returns 1,353 = 1,344 in-session **+ 9 weekend rows** (5 on Sat 09-19, 4 on Sun 09-20). CLAUDE.md §1: the session comes from the exchange calendar, never a clock. Under the calendar: 1,343 by `recorded_at`, 1,344 by `snapshot_ts` |
| snapshots, Cboe | 556 | **559** | 556 is the `snapshot_ts` population and reproduces exactly; 559 is the `recorded_at` population, which is the one a gate runs on |
| contracts seen, Nasdaq | 2,269 | **2,268** | it was a mean (2,268.35), rounded the wrong way and never labelled a mean |
| contracts seen, Cboe | 4,931 | **4,931** | correct — mean 4,931.26 |
| contracts usable, Cboe | 4,715 | **4,714** | mean 4,714.67 on the `snapshot_ts` population, 4,713.94 on the `recorded_at` one |
| cadence p90, Nasdaq | 120s | **130s** | and it is our poll interval, not a vendor cadence |
| cadence median/p90, Cboe | 171s / 480s | **170s / 421s** | 171 was the poll gap; p90 is 420–421s by either definition, 540s only at p95 |
| effective age median | 912s / 988s | **900s / 935s** | 912 and 988 reproduce **only** under the double-counting formula above |
| effective age p90 | 922s / 1,042s | **900s / 963s** | same |
| over the ceiling, Cboe | 2.5% | **1.61%** (9/559) | 2.52% (14/556) reproduces under the wrong formula; 1.44% (8/556) is the right formula on the same population |
| **over the ceiling, Nasdaq** | **0.6%** | **0.00% (0 of 1,343)** | **impossible by construction.** `data_age_s` is exactly 900.0 on **all 5,421** Nasdaq rows — one distinct value. Nothing can be over 1,200. Even under my own wrong formula the Nasdaq maximum is **969s** |
| bid/ask sizes on "all 4,674" | 4,674 | **not reproducible** | `chain_summary` records no size columns, and the recorded option book holds 539–573 Cboe rows per snapshot, not 4,674. Sizes are on 100% of rows in all three uncompacted Cboe writes, so the *property* holds and the *count* does not |

**The board argued with itself and I did not notice.** Correction 7 on this same
page says `r9_quote_freshness` "has never bound" because `quote_age_s` returns
the 900.0 constant for every unstamped row. A page cannot say that and also
report 0.6% of Nasdaq cycles refused on freshness. Two figures, one page,
contradicting each other in the same scroll.

**The test that should guard this does not exist yet**, and this block may only
touch this file, so it is named here instead of written:
`test_a_freshness_figure_cannot_be_over_a_ceiling_its_column_cannot_reach` —
assert that for any source whose `data_age_s` has a single distinct value, the
published over-ceiling rate is 0 or 1 and nothing between. It must be proved by
reinstating the defect: restore `data_age_s + (recorded_at − snapshot_ts)` and
confirm the named test goes red.

### 11. "Pyth and Yahoo two cents apart" — what I can and cannot verify

I was asked to correct this to **34 cents** ($366.69 vs $366.35), on the ground
that a $0.34 spot error drops the delta correction's win rate to 64-69% from
82.5%. **I checked, and I am not publishing that correction, because I cannot
reproduce any part of it.**

- The only "two cents apart" in this tree is
  `tests/test_a_fifty_two_hour_old_print_was_labelled_a_live_after_hours_session.py:15-16`,
  and it reads **$366.33 against Yahoo's $366.35** — which genuinely *is* two
  cents. It appears **once**, not twice, and **not on this board at all**.
- **`366.69` occurs nowhere in this repository** — not in the working tree and
  not in `git log --all -S"366.69"` (0 commits). Searched
  **2026-09-21T05:16:33Z**; the only occurrences now are the two lines you are
  reading.
- **`82.5%` occurs nowhere either**, same search, same instant. The
  repository's own measured in-band win rate is **84.1%**
  (`src/tbot/compute/freshmark.py:59-60`), against **46.3%** across the whole
  book.
- The injected-spot-error curve that *is* measured and merged reads: **$0.50
  still beats the stale mid, $1.00 is worse than doing nothing, $2.00 is four
  times worse, break-even ≈ $0.75**
  (`src/tbot/compute/freshmark.py:233-240`, `MAX_SPOT_DISAGREEMENT = 0.75`).
  A $0.34 disagreement is **inside that tolerance**: the guard does not refuse
  it, and the nearest measured point above it ($0.50) still beats the stale
  mid. That the correction therefore still wins at $0.34 is an **inference
  between two measured points, not a measurement** — but it is the opposite
  direction from the conclusion I was asked to publish, and nothing measured
  supports that one.
- I tried to re-measure the $0.34 point myself and **could not**. The recorded
  option book (`~/.trading-bot/parquet/option_book`, 202 files) holds **13
  in-session snapshots on 09-17 and 12 on 09-18, spaced ~30 minutes**, and
  **not one in-session `nasdaq_chain` snapshot** — so the 900s stale/true
  pairing the experiment needs does not exist on this disk. Refusing to
  conclude, per §8, rather than pairing at a different horizon and calling the
  answer the same.

So: the $0.34 figure is **recorded here as unverified**, not adopted. If it came
from a live measurement tonight, it needs its instant, its population and its
method attached before it belongs on this board. That is correction 10's own
lesson, applied to the figure that was offered as its companion — and applying
it to a figure I was told to publish is the only version of the rule that is
worth anything.

---

# 🟥 ONE DECISION IS YOURS, AND IT TAKES EFFECT AT **07:00 ET** BY ITSELF

`ai.wybe.tbot.morning-restart` kickstarts the service at **06:00 CDT / 07:00 ET**.
That restart loads the merged code, and the merged code **does not call Nasdaq**.

**Why.** An audit read Nasdaq's own documents rather than trusting this repo's
account of them. `https://api.nasdaq.com/robots.txt` — the host the chain client
actually calls — is `User-agent: *` / `Disallow: /`, a blanket prohibition. The
mitigation in our code cited `www.nasdaq.com/robots.txt`, which is **a different
host** and therefore binds neither way, and it omitted that file's own
`Crawl-delay: 30`. Decisive and not previously on the table:
`https://www.nasdaq.com/legal`, fetched 2026-09-21T03:13Z, forbids

> "any process, whether automated or manual, to capture data or content from the
> Service"

and separately forbids extraction "for the purpose of training, coding or
development of artificial intelligence systems, machine learning models, or any
other form of data analysis software". This bot captures the option chain every
sixty seconds to feed a trading model. It is named twice.

CLAUDE.md §8 says a source that prohibits automated access ships **off by
default with the reason in code**, and that is what merged. `TBOT_ALLOW_NASDAQ`
is frozen at import, so a `.env` read after startup cannot arm it.

### What Cboe-only actually costs — re-derived **2026-09-21T05:07:57Z**

> **The table that stood here until 01:2x ET was wrong, and one cell of it was
> impossible.** It is corrected in place and the old figures are kept below
> rather than deleted. See [correction 10](#10-the-cboe-vs-nasdaq-freshness-table-was-wrong-in-twelve-of-its-sixteen-cells).

**Method, stated so it can be attacked.** Read-only from
`~/.trading-bot/tbot.sqlite3` (`sqlite3.connect("file:…?mode=ro", uri=True)`),
table `chain_summary`, **at 2026-09-21T05:07:57Z = 01:07:57 ET**. Every
timestamp is parsed with `datetime.fromisoformat` in Python and compared as a
datetime — never as SQL text. A row counts as *in session* when its
`recorded_at` — the instant the bot actually held the book and a gate could have
run on it — falls inside a regular session by the exchange calendar
(`market_calendar.session_for(day).contains(ts)`, which honours early closes).
Population: **the five sessions 2026-09-14 … 2026-09-18**, 1,343 Nasdaq rows and
559 Cboe rows. That population is frozen — Nasdaq's last write of any kind was
2026-09-20T23:40 ET and no session has opened since Friday's close — so these
numbers are reproducible by anyone who runs the same query tonight.

| per in-session snapshot, 2026-09-14 … 09-18 | `nasdaq_chain` | `cboe_delayed` |
|---|---|---|
| snapshots recorded in session | 1,343 | 559 |
| contracts seen, mean / median | 2,268 / 2,336 | **4,931 / 4,958** |
| contracts **usable**, mean / median | 2,268 / 2,336 | **4,714 / 4,705** — 2.08× on the means |
| **our own poll interval**, median / p90 | 60s / 130s | 170s / 421s |
| vendor stamp advance, median / p90 | **none published** | 180s / 420s |
| `data_age_s` — the age R9 reads — median | **900s exactly** | 935s |
| same, p90 | **900s exactly** | 963s |
| same, max | **900s exactly** | 1,460s |
| **snapshots whose age exceeds R9's 1,200s ceiling** | **0 of 1,343 = 0.00%** | **9 of 559 = 1.61%** |

**Nasdaq has no age distribution, because Nasdaq publishes no timestamp.**
`data_age_s` is `(ingest_ts − snapshot_ts) + assumed_delay_s`, and on every one
of the **5,421** `nasdaq_chain` rows in the store `snapshot_ts` *is* the ingest
instant, so the column is **exactly 900.0 on all 5,421 rows — one distinct
value, `age_is_measured` 0 on every row**. A constant has no median but itself
and cannot be over any ceiling above it. The "60s cadence" in the old table was
never a vendor publish cadence either: it is **this bot's own poll interval**,
and it is renamed above rather than kept.

**Cboe does publish a stamp, and that is why it has a distribution at all.**
Its `snapshot_ts` is the vendor file's own instant, a median 35s before our
ingest; the age column therefore moves, from 896s to 1,460s, and **9 of 559
in-session snapshots (1.61%) carry an age above the 1,200s ceiling** — so
**98.4% are inside it**. That is a count of snapshots, not of refused orders:
per correction 7 the gate has never actually bound, and the two are not the
same claim. Yahoo publishes no bid/ask sizes at all; on all three uncompacted
Cboe writes in the recorded book, sizes are present on **100% of rows**. The
"all 4,674" in the old sentence is **not reproducible** — see correction 10.

**Coverage is not the cost — freshness is, and it is smaller than I published.**
Cboe carries 2.08× the usable contracts on the means, its file advances every
~3 minutes against our ~1-minute poll of Nasdaq, and the age the risk engine
reads runs 935s median against a flat 900s. *(The "all six unexpired contracts
this bot has ever traded are present in tonight's Cboe chain" line is carried
over from the earlier board and was **not re-verified in this pass** — it needs
its own instant before it is trusted.)*

### Which gate actually refuses an entry — one, and it is not `assess_data`

Three things were being called "the freshness gate" on this board. Only one of
them can stop an order.

| candidate | file:line | what it does |
|---|---|---|
| **`r9_quote_freshness`** | **`src/tbot/risk/rules.py:397`** | **`if intent.quote_age_s > max_c: return Verdict.fail(...)`. This is the refusal.** |
| `max_chain_staleness_s` | `src/tbot/config.py:365` | the number R9 reads (`rules.py:391`), default **1200**. Not a gate; the gate's argument |
| `assess_data(max_staleness_s=1200.0)` | `src/tbot/compute/confidence.py:388` | **refuses nothing.** At `:495` it zeroes a freshness *term* and at `:496-497` appends a note. Its only callers are `web/api.py`, `compute/marketview.py` and `data/chain_router.py` — a dashboard, a view and a source *preference*. None writes an order |

`r9_quote_freshness` is in `RULES` at `rules.py:774`, and a `Verdict.fail` from
any rule in that list is what refuses the trade. The old table named
`assess_data`'s ceiling; that was the wrong one, even though both numbers happen
to be 1200.

**One caveat, stated rather than left to be found.** R9 does not read
`data_age_s` directly — it reads `ChainSnapshot.quote_age_for(...)`
(`src/tbot/data/chain.py:802-810`), a worse-of over `data_age_s`,
`priced_age_s` and any per-contract vendor stamp. `chain_summary` records
`data_age_s` and not `greeks_solved_at`, so the table above measures the
**floor** of what R9 sees, not the whole of it. Every stamp field in the store
is empty (`age_is_measured` is 0 on all 6,164 rows), so today the floor and the
value coincide on every row except inside open+0-15m, where `priced_age_s` can
raise a Nasdaq age to 17.5 hours — see correction 7, which says the same thing
from the other side: **R9 has never bound.**

**The real cost is redundancy.** With Yahoo and Nasdaq both off on terms
grounds, Cboe is the *only* chain source, and CLAUDE.md §6's "no single point of
failure" is no longer satisfied for the data every trade is priced from.

**Proven in a live process, not only in tests.** A blue-green boot on port 8799
with its own `TBOT_DATA_DIR` and a copy of the ledger came up clean:
**0 calls to `api.nasdaq.com`, 1 to `cdn.cboe.com`.**

### If you want Nasdaq back, this is the whole change

Add to `EnvironmentVariables` in `~/Library/LaunchAgents/ai.wybe.tbot.plist`:

```xml
<key>TBOT_ALLOW_NASDAQ</key>
<string>true</string>
```

then `launchctl kickstart -k gui/501/ai.wybe.tbot`. **`.env` alone will not do
it, deliberately** — the value is frozen at import so a file read after startup
cannot arm a host the policy forbids, which is the same safety property
`_WEBULL_ARMED_AT_START` exists for.

**I did not set it.** It is a terms decision and the repo rule puts it with you.

---

# ⛔ FIRST: we are **not** getting real-time data

**Only the stock price is real time (~4.9s, pyth).** Option quotes are **15
minutes** behind by OPRA rule; open interest is **a full day** behind and
changes **zero times** during market hours. **Nothing merged today changed
that** — the work made the bot honest about its staleness, not fresher.

---

# 🅆 WEBULL

## What Webull could still fix

| | gap | what Webull gives | blocked by |
|---|---|---|---|
| 🔴 | **Chain age is ASSUMED** — a hardcoded 900.0s, `age_is_measured` false on all 6,085 snapshots | a real per-contract `quote_time`, so staleness becomes **measured** | the 401 |
| 🔴 | **Quote sizes missing** — Nasdaq publishes none, so every fill is modelled | bid/ask sizes on every contract it answers | the 401 |
| 🔴 | **Open interest unpublished on ~25% of the book** | fills the gap from the free tier | the 401 |
| 🔴 | **Option bar history** — listed BLOCKED in requirements | 1-minute option bars, 1,200 per request | the 401 |
| 🔴 | **Option bid/ask 15 min delayed** | **real time, IF** the OPRA entitlement reaches OpenAPI | unknown — ask |
| 🔴 | **MQTT streaming** — the only path that could replace the chain wholesale, no symbol cap, push-based | a live push feed | `rc 104 Invalid AppKey` |

## What is blocking every one of them

| | blocker | measured state | fix |
|---|---|---|---|
| 🔴 | **HTTP 401** | on **both** `api.webull.com` **and** `api.sandbox.webull.com`. **This is the binding blocker** — nothing above works until it clears | working data credentials in `WEBULL_DATA_APP_KEY` / `WEBULL_DATA_APP_SECRET` |
| 🔴 | **`.env` line 43** | **still broken.** The value contains a `#`, so the hostname becomes `api.webull.com␣␣␣␣␣␣# only if y`. `load_dotenv` strips quotes and whitespace but **not inline comments**. `.env` is gitignored — no code change can ship this | put a bare hostname on its own line |
| 🔴 | Production key | needed for MQTT and production REST | Webull **developer portal**, separate from the app account |
| 🟡 | **Two free questions** | **ask these first** — they cost nothing and decide whether anything paid is worth buying | 1) does **OpenAPI** honour the consumer OPRA subscription, or does API access carry its own entitlement? 2) does it apply to **sandbox**, or production only? |

**The honest risk, stated before you spend:** the endpoint is
`api.sandbox.webull.com`. A sandbox is simulated and **may report
`delay_minutes: 15` whatever you buy.** Those two questions settle it for free.

**Code side is done.** The adapter, the overlay, per-field provenance,
per-side sizes, the endpoint guard and order-path isolation are all merged and
tested. Webull **trading** already works — 24 fills, **$0.00 divergence**.
Everything outstanding is a credential or an answer.

---

# 🅳 DATABENTO

## What Databento can fix

| | gap | cost | verdict |
|---|---|---|---|
| 🔴 | **Real-time option quotes** — genuine 42µs cross-connect / 590µs internet | **$199/month** + a client that does not exist | **not now** — see below |
| 🟡 | **Contract identity** for the 680 MB already bought (rows carry only an integer `instrument_id`) | **$0.025048** — `definition` × 3 sessions | only alongside a loader |
| 🟡 | **The 2 round trips our own book cannot see** | **$0.285386** | after the above |
| 🟡 | **Volatility-stratified history** — our 3 owned sessions are the **quietest quartile** of 501 | **≈$3.40** for 10 sessions | the honest next purchase |

## What Databento cannot fix

| | why |
|---|---|
| 🚫 | **Open interest** — `statistics` prices at **$0.000000 across the entire regular-hours session**. It is a pre-open artefact. Nothing arrives intraday, at any price |
| 🚫 | **Greeks** — Databento is *raw market data*. It publishes no greeks and no IV in any schema |

## Why real-time is not bought yet

* the account has **no live licence** — `opra-pillar.lsg.databento.com` accepts
  the CRAM digest (**so the key is valid**) and answers *"A live data license is
  required to access OPRA.PILLAR"*
* the repo has **no live client, no CRAM handshake, no DBN decoder**, and the
  SDK is **not installed**. Our module speaks HTTP to `hist.databento.com` only
* `chain_poll_seconds` is 120, so a feed swap moves staleness error from ~293%
  of the spread to ~107% — **not to zero**
* **it would not make the bot trade**: perfect data reaches **0.136** against a
  0.40 bar
* **`freshmark` already corrects ~89%** of the error for free — median $7.50 →
  **$3.08**

**Budget: $98.04 of $100 left** (and the guard is set $25 below your $125
credit — one config value, **T14**). **Recommendation: buy none of it today.**

---

# 📰 NEWS SOURCES — the binding constraint

**This is the only gap that decides whether the bot makes money.**

    news 0.183  ×  flow 0.95  ×  chart 1.05  ×  data 0.708  =  0.13
    the bar is 0.40

| | gap | measured |
|---|---|---|
| 🔴 | **News never reaches the bar** | best of **554** clusters = **0.334**. `corroboration` caps at **0.3**; the stated fix is *"needs a second independent outlet on one story"* |
| 🔴 | **Only tier-one sources clear it alone** | `sec_edgar`, `fred`, `nhtsa`, `nasdaq_halts` reach corroboration 1.0 from a single origin. A Tesla 8-K scores ~0.90 — but Tesla files a median of **21 days apart** |
| 🔴 | **`globe_newswire` and `marketwatch` show dead** | both return **HTTP 200 with fresh items** — their thresholds are **weekday cadences** and the health check does not know the market is shut. See 🛠️ below |

**Adding general outlets is proven not to work** — measured, not assumed:
`pr_newswire` returned **157 items and zero** Tesla-relevant; `globe_newswire`
**53 and zero**. The lever is **more tier-one-grade primary publishers**:
California DMV autonomous-vehicle reports, the Federal Register, CPSC recalls,
Tesla's own IR feed, court filings.

**Nothing else on this board changes whether the bot trades.**

---

# 🛠️ CODE — things I can build

| # | gap | why it matters | when |
|---|---|---|---|
| 1 | 🚨 **Session-aware staleness** | `L3_REDUCED` is *"a non-critical source down: trade, **smaller**"*, and `app.py:3686` — *"DEGRADED pins the ladder to L3 and **half size**"*. Two feeds quiet over a weekend can **halve every position at Monday's open** | **before Monday 09:30** |
| 2 | **Tier-one news sources** | the only lever that changes whether it trades | next build |
| 3 | **T2's wiring half** | `LearningLoop(` at `app.py:3979` has **no `conn=`**, so path nets publish `null`. Guarded by a strict xfail. Note the PRD's premise was **wrong**: that number was *published*, never acted on | reporting fix |
| 4 | **Six residuals** | AST guard evades on `float(q.vega)` and `q.vega or 0.0`; T5's degraded-count regex catches only word-spelled numbers; `priced_population` served with no UI reader; `load_shadow_predictions` has no caller in `src/`; two docstrings freeze drifted counts; 97 worktrees / 1.9 GB | housekeeping |

---

# ⏱️ TIME — nothing else closes these

| | gap | measured |
|---|---|---|
| 🔴 | **Readiness gate: NOT READY** | **12 trades** vs a floor of **30**; **3 trading days** vs **15**. Publishes three failures, including a Wilson lower bound of **13.81%** against a **19.50%** break-even |
| 🔴 | **Exit edge unproven** | **measured, and no difference is detectable**: paired difference **0.45 SE from zero**, or **0.09 SE** excluding the two degraded windows. The sign flips if you drop any single trade |

Both need the same thing: **~30 round trips over 15 trading days.**

---

# 🚫 NOBODY CAN FIX THESE

| | gap | why |
|---|---|---|
| 🚫 | **Option quotes 15 min delayed** | **OPRA licenses real-time.** Every free feed is delayed *by rule* |
| 🚫 | **Open interest T-1** | the OCC computes it from **overnight clearing**. Confirmed twice — Databento `statistics` at $0.000000 across RTH, Barchart once daily at ~09:50 ET |
| 🚫 | **GEX measures yesterday** | follows from the above. The maths is live; the positions are a day old |

**Measured so nobody has to guess:** open interest changes **zero times** during
market hours (390,400 RTH pairs). Polling more often buys **literally nothing**.
Net GEX moved **−0.4%** over a full session, and the flip, both walls and the
peak strike moved in **0 of 79** snapshot-pairs — but that is **n=2 day-pairs:
INSUFFICIENT, not a finding.**

---

# 🎯 IN ORDER

| # | do this | cost | who |
|---|---|---|---|
| **1** | **Fix `.env:43`** | free | 🅆 you |
| **2** | **Ask Webull the two questions** | free | 🅆 you |
| **3** | **Session-aware staleness** — before Monday's open | free | 🛠️ me |
| **4** | **Rotate credentials** — Supabase, OpenRouter, Cloudflare, Webull app key | free | 🔑 you |
| **5** | **Working Webull data credentials** — clears the 401, unblocks six gaps | free? | 🅆 you |
| **6** | **Build tier-one news sources** | free | 📰 me |
| **7** | Let it run — the gate needs 30 trades over 15 days | time | ⏱️ |

### The single sentence

**Nothing here is blocked on money.** Six gaps clear the moment Webull's 401
does; three are physics; one decides whether this ever makes money and it is
**news**; the rest need trades.
