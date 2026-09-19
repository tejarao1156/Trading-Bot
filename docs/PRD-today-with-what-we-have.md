# PRD — what can be fixed today, with services already paid for

2026-09-19. Scope: **no new subscription, no new credential, no waiting.**
Everything here runs on what is already bought and working.

**Nothing is implemented.** Approve it and the items go 🔵 on the board, then 🟢
when live and verified.

---

## 0. One correction before anything is planned on it

**None of this makes option data real-time.** The Webull free tier reports
`delay_minutes: 15` — the same 900 seconds `nasdaq_chain` already assumes. What
it adds is that the staleness becomes **measured instead of asserted**, which is
worth having and is not the same thing.

The only real-time data available is the **stock price**, and that already works
at **4.87s** (pyth, second source agreeing to $0.01). Option prices are 15
minutes delayed from every free source because **OPRA licenses real-time**, and
no amount of code changes that.

If the plan below is read as "we will finally get real-time options", it is
being read wrong.

---

## 0b. Verified before building — and one figure was wrong

Three assumptions this plan rests on, checked against the live system rather
than asserted. **The check paid for itself: one was wrong by 85%.**

### ❌ The cost. My estimate was $0.218 per trading day. It is ~$0.32.

Priced through Databento's own free `metadata.get_cost`:

    1 week      $1.14     affordable
    1 month     $6.30     affordable
    3 months   $19.80     affordable
    1 YEAR     $81.64     REFUSED — would pass the ceiling

$0.218/day came from four small pulls and did not hold at scale. The real figure
is **$19.80 / 63 trading days ≈ $0.314**, and a year prices at $81.64.

**So $98.04 does NOT buy 448 trading days.** After the guard's 1.25× safety
margin the affordable raw spend is ~$78.43, which buys **~240 trading days** —
about one year, not 1.8. The PRD claimed 448. That was wrong and is corrected
here rather than quietly adjusted.

**Revised scope: start with three months, $19.80.** That is ~63 trading days,
roughly **145 round trips against the 16 real ones — 9× the sample** — and it
leaves $78 of budget for a second pull if the first says something interesting.
Buying a year up front spends four times as much to answer the same question.

### ✅ The spend guard blocks BEFORE the request

The one-year refusal above was not a calculation I did; it is the guard
refusing. $81.64 × 1.25 exceeds the $98.04 remaining, so it declined without
sending anything. Reserve-then-settle works, and it was verified for free.

### ✅ The live exit code can be driven by a replay

`risk/exits.should_exit` is a **pure function**:

    should_exit(*, now, entry_price, mark, opened_at, expiry,
                theta=None, sellable=None, rules=None,
                occ_symbol='', trend=None) -> ExitDecision

No engine, no portfolio, no broker. A replay can call the real thing with real
quotes, which is what A2 requires — *"the replay must drive the LIVE exit code,
not a copy"* is achievable rather than aspirational.

---

## 1. The finding that reorders the work

The bot's only earner is the **exit shape**: winners +$87.42, losers cut at
−$27.30 by the ratcheting stop. Break-even **23.8%** against a **30.8%** win
rate — a **+7 point margin**. At 16 trades that is **0.51 standard errors from
zero.** It may be real. It may be noise.

**There is already a backtest, and it cannot answer the question.**
`research/option_backtest.py` says so itself:

> *"Backtest the option-buying rules over real TSLA history, **with modelled
> prices**."*

Two reasons it cannot test the exits:

1. **The option prices are invented.** Black-Scholes from a modelled IV, with a
   modelled spread. The module is honest about it — `provenance="modelled"` —
   and the standing rule is that modelled prices are never quoted as recorded
   ones.
2. **It runs on DAILY bars** (`_Bar(d, o, h, low, c)`). Every live exit fired
   **intraday** — 22, 25, 33, 39, 67 minutes. A daily-bar replay cannot see a
   ratcheting stop move, a target hit at 10:57, or a `session_end` flatten.

**Databento closes both gaps with money already spent.** Priced through the free
cost endpoint: **three months is $19.80** — ~63 trading days, roughly **145 round
trips against the 16 real ones, 9× the sample** — and it leaves $78 of the
budget. See §0b for why this is three months and not a year.

---

## 2. The work — two groups, file-disjoint, parallel

### 🅰 Real option quotes for the exit test — the high-value item

| # | item | touches | hours |
|---|---|---|---|
| A1 | **A Databento → bar loader** for `TSLA.OPT cbbo-1m`, under the existing spend guard. Reserve-then-settle, "unknown is not zero", hard stop at the ceiling | `data/`, new module | 4 |
| A2 | **An intraday exit replay** that runs the REAL exit rules — ratcheting stop, target, theta, time, session-end flatten — over 1-minute real quotes | `research/`, new module | 6 |
| A3 | **Report the margin with its error bar**, not a point estimate: win rate, avg win, avg loss, break-even, margin, and the standard error over ~145 trades | `research/` | 2 |

**A2 must call the live exit code, not a copy.** A re-implementation would test
the re-implementation. `risk/exits.py` is the source of truth and the replay
drives it — verified achievable in §0b: `should_exit` is a pure function needing
no engine, portfolio or broker.

### 🅱 Measured staleness and full greeks — free tier, already paid

| # | item | touches | hours |
|---|---|---|---|
| B1 | **Wire `quote_time`** for the contracts under consideration, so `age_is_measured` becomes True for the first time in 6,015 snapshots. Feeds `assess_data`'s freshness term and finally gives R9 something real | `data/`, `compute/confidence.py` | 5 |
| B2 | **Fill the greek gap**, 69% → 100%, from the same call. Worth **+0.078** data quality | `data/` | 3 |

**B is deliberately second.** Measured: with data quality *perfect* the trade
score reaches 0.150 against a 0.40 bar — it cannot make the bot trade. It makes
the bot honest, and lowers the bar news must clear from 64% to ~54%.

**Groups A and B share no file.** A is `data/databento*` plus new `research/`
modules; B is `data/webull_quotes` wiring plus `compute/confidence.py`. They run
in parallel and merge one at a time with a full regression between.

---

## 3. Edge cases — the ones that would make this wrong

### Money and the spend guard
1. **The $98 ceiling is hard.** Every fetch goes through the existing
   reserve-then-settle door. A run that would exceed the ceiling must refuse
   *before* the request, not discover it after.
2. **RESERVED rows count at estimate.** "Unknown is not zero" — a request whose
   cost is not yet settled is charged at its estimate until it is.
3. **Per-run cap, not just a lifetime ceiling.** A loop bug must not spend $98
   in one afternoon. Cap the day's pull and log what was skipped.

### The backtest being honest
4. **Point-in-time only.** The replay may read a bar only once its minute has
   closed. Same-bar fills are "the most common way a backtest invents an edge".
5. **Signals fire on close, fill on the next bar.** The live loop does this; the
   replay must too.
6. **Real quotes, real spread.** Buy at the ask, sell at the bid. A mid-to-mid
   replay would manufacture the very margin being tested.
7. **Never blend provenance.** A Databento-quoted trade and a modelled one must
   never appear in one statistic. `provenance` travels with every result.
8. **Fees charged at the measured rate** — $0.0575/contract, the number the fee
   fix just established — not the old $0.0375.
9. **Selection must mirror the live ranker.** If the replay picks contracts a
   different way, it tests a different strategy. Where it cannot mirror exactly,
   say so in the result rather than quietly differing.
10. **Databento historical runs 194 minutes behind live.** Irrelevant for a
    backtest, fatal for trading. The loader must be unreachable from the cycle,
    as `data/databento.py` already is by design.
11. **Overlapping positions.** The live bot holds up to N at once; `allow_overlap`
    exists in the old backtest and must match live behaviour, not be convenient.
12. **A result below the sample floor is insufficient, not a finding** — even at
    145 trades, report the Wilson lower bound, never the observed rate.

### The Webull wiring
13. **It stays disarmed by default.** Arming is a host action. Shipping it armed
    would reach a venue on machines that never asked.
14. **20 symbols per request**, enforced server-side with HTTP 417. The adapter
    already chunks; do not undo it.
15. **Unknown is not zero.** A contract Webull does not answer for keeps its
    coverage as it was and must not read as 100%.
16. **Never mix sources inside one snapshot.** A Webull greek attached to a
    Nasdaq quote must carry its own provenance per field.
17. **`age_is_measured` becoming True changes `assess_data`.** That is a
    TRADING-PATH change: data quality multiplies every rating. It must be
    measured on real data before merge, exactly as the news fix was.
18. **A vendor failure degrades, never fails.** `snapshot` returns `{}` and the
    cycle continues on the existing chain.

---

## 4. What this does NOT do

* **Does not make option data real-time.** §0.
* **Does not change what the bot buys**, except B1's effect on data quality,
  which is measured before merge.
* **Does not touch the exits.** They are what is being *tested*. Changing them
  mid-measurement would destroy the comparison.
* **Does not add a data source to the live cycle.** Databento stays CLI-only and
  unreachable from `tick`.
* **Does not promise the margin survives.** If 145 trades say the +7 points was
  noise, that is the answer and it will be reported as the answer.

---

## 5. Success criteria

* The exit margin is reported over **at least 100** round trips with a standard
  error, from **real** option quotes, with `provenance` on every row
* Databento spend stays under the ceiling, with the actual cost recorded
* `age_is_measured` is True for the contracts under consideration — the first
  time in 6,015 snapshots
* `greek_coverage` above 0.69 on the candidate set, with per-field provenance
* B1's effect on the trade score is **measured on real data before merge**
* Full suite green, ruff clean, a regression test named after each mistake
* Nothing in §4 happens

---

## 6. Order

    parallel:  A1 → A2 → A3        (10-12 h, the answer to "does it work")
               B1 → B2             (8 h, honest data)

    then:      merge one at a time, full regression between each
               one end-to-end integration pass
               safe restart, verify live, board 🔵 → 🟢

**A before B if only one can be done.** B makes the bot honest; **A tells you
whether the thing making money is real.** At 0.51σ, that is the only question
on this board whose answer changes what you should do next.
