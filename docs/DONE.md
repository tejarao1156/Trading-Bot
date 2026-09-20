# 🟢 DONE — everything that works, verified

Moved out of `docs/STATUS-BOARD.md` on 2026-09-19 so the board carries **gaps
only**. Nothing here needs action; it is the record of what has been built and
proved.

`main = faabc34` · ruff clean · full suite exit 0 · service live · equity
**$1,103.9507** preserved to the cent across every restart.

---

## Shipped 2026-09-19 — 13 of 14 PRD items, six groups merged

| group | items | commit |
|---|---|---|
| **A** | Databento exit replay driving 16 of the 18 live risk rules | `ccb15f9` |
| **B** | Webull free tier: measured staleness + the greek gap | `f77c803` |
| **T5** | The ladder over the bot's **own** recorded book, real identity | `018f9f8` |
| **G1** | T1–T4 — the money truth | merged |
| **G2** | T6–T12 — honest greeks and the unwired components | merged |
| **G3** | T11, T13 — plumbing | merged |

### The gate now tells the truth

    before   16 trades   +$711.95    a contract's CUMULATIVE figure, 6.8x high
    after    12 trades   +$169.03    money_source=ledger, tier=recorded
                                     reconciles_with_pnl = TRUE

It publishes **three named failures**, including a Wilson failure at 13.81%
against a 19.50% break-even **that it previously believed it passed**.

### The exit edge was finally measured

    PAIRED DIFFERENCE, ladder minus bot, same 11 entries
      +$51.00 total, +$4.64 a trip  --  0.45 SE from zero
      leave-one-out -$23 to +$113: the sign does NOT survive dropping one trip
    excluding the two DEGRADED windows, as CLAUDE.md rule 5 requires
      +$9.00 total, +$1.00 a trip  --  0.09 SE from zero

**No detectable difference between the ladder and what the bot actually did.**
The study refuses to publish, and not on the sample floor but on price tier.

### Figures retracted by reviewers — the process working

* T6's lift was **1.0216, not 1.1062** — one fifth of the claim, zero actionable
  crossings
* The corrupted endpoint is **31 characters, not 35**
* The PRD's T2 premise — *"the same inflated number gates a strategy path"* — is
  **wrong**: it was published, never acted on
* My own 15-minute figure: **$3.50/contract (1.00× the spread), not $35**
* Across the two research workflows, **43 of 56** and **35 of 38** claims were
  refuted before reaching a document

### Measured improvements visible live

| | before → after |
|---|---|
| data quality, `nasdaq_chain` | **64% → 71%** |
| `account_snapshot` rows | **0 → 1** (the writer had no caller) |
| `gex_levels.oi_asof` | absent → present on **6,099** rows |
| shadow vega | 81 of 115 rows a fabricated `0.00` → the 82nd is `NULL` |

---

# 🟢 THE GREENS

## Working, verified live

| | what | evidence |
|---|---|---|
| 🟢 | **TSLA stock price** | **4.87s** (pyth), second source agreeing to **$0.01** |
| 🟢 | **Webull trading** | 24 fills, **$0.00** divergence from the venue |
| 🟢 | **The exits** | +$87 win / −$27 loss — the only thing earning |
| 🟢 | Service | live, **0 failures**, 0 recoveries |
| 🟢 | Book / ledger | **$0.00** divergence, all 13 trades visible |
| 🟢 | Restart safety | idempotent replay, blue-green boot verified |
| 🟢 | Webull quote agreement | **$0.000** median over 18 contracts |
| 🟢 | Enable/disable switch | `TBOT_WEBULL_QUOTES`, verified across **6** combinations |

## Merged 2026-09-19 — Group A, the exit replay

An intraday replay driving the **real** exit code — `should_exit` plus **16 of
the 18 live risk rules** through the live `risk.rules.evaluate` — over 5.7M
recorded one-minute OPRA quotes. Buys at the ask, sells at the bid, fills on the
next minute, charges the measured $0.0575/contract.

**What running the real gates changed:** the book fell from **104 → 18 round
trips**. The earlier figure had no live gates behind it. `R16` alone refused
**72,834** candidate-minutes on 2026-09-11.

    n=18 (7W/11L)  pnl=-$243.18  prices=recorded  identity=fixture
    NO FINDING: contract identity is 'fixture', not 'vendor_map'.

**It refuses to publish a margin**, and that is the correct behaviour — the
Databento CSVs carry only an integer `instrument_id`, so it is running on
invented identity. It also measured the mid-to-mid giveback at **16.1% / 18.2%
/ 20.6% of mid**, which is what a replay that quoted mid-to-mid would have
handed itself for free.

Five defects were caught before merge. The one worth naming: **eleven live gates
were absent and undisclosed**, and account state was never recomputed per
candidate — so the replay had been measuring a far wider universe than the bot
can actually trade. `evaluate()` gained an optional `rules` argument that
defaults to the full set; `engine.py:1191` is unchanged, so **anything that
submits an order still runs every rule.**

Merged `ccb15f9`. 3,130 tests, ruff clean, suite exit 0. No byte was bought —
every cache file still carries its original mtime.

## Merged 2026-09-19 — Group B, measured staleness

| | what | before → after |
|---|---|---|
| 🟢 | **Staleness** | asserted 900.0 constant → **measured per contract**, worse-of |
| 🟢 | **R9 freshness gate** | read the constant → reads `quote_age_for(quote)` |
| 🟢 | Greek gap | open interest filled from the free tier, per-field provenance |

Four defects were caught before merge, each proven by **reinstating the bug and
watching the named test fail**:

1. the worse-of rule was conditional on an unrelated fill — **permanently inert
   on Cboe**, the source that often wins the router
2. a half-published size was overwritten, breaking the one invariant the module
   exists for
3. R9 still read the 900.0 constant, so the stated gain **was not delivered**
4. the stamp was borrowed from a vendor quoting a **different market**, which
   could let a supplementary source stop trading

Merged `f77c803`. Ruff clean, suite exit 0, restarted and verified live:
equity **$1,103.9507 unchanged to the cent**, heartbeat 2.1s, overlay **disarmed
as shipped**. It does **not** make option data real-time and is not sold as that.

## Fixed this weekend

| | what | before → after |
|---|---|---|
| 🟢 | Chain fetch | **unbounded, max 139.5s** → capped at 12s |
| 🟢 | Staleness ceiling | a **21-hour** book could be selected → refused above 20 min |
| 🟢 | Weekend polling | ~73,000 → **~4,900** requests |
| 🟢 | Cross-source agreement | never reached a partner → **repaired** |
| 🟢 | Closed trades | **8 of 13** shown → all 13, in Eastern |
| 🟢 | P&L | simulator blended with venue → carried separately |
| 🟢 | **Learning record** | one $241 trade counted **three times** → once |
| 🟢 | Grading after an outage | 5-min claim vs a **day-old** price → refused |
| 🟢 | Header staleness | "15m old" for a **6.5-hour** price → `≥6.5h` |
| 🟢 | Fee model | $0.97 charged vs $1.45 paid → **charges $1.45, labelled inferred** |
| 🟢 | `source_health` | 0 rows → **18 rows** |
| 🟢 | `market_session` | no writer → writes Monday, early closes in **ET** |
| 🟢 | Broker pluggability | hardcoded to Webull → **a venue is a row** |

---
