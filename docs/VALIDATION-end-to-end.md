# End-to-end validation

**Scope:** the whole system, entry point to venue and back — 117 modules, 66,801
lines, 145 test files, 31 docs, against the live process on
`http://127.0.0.1:8787` and a read-only open of `~/.trading-bot/tbot.sqlite3`.

**Date:** 2026-09-19, against `main` = `5ebb7d9`.

**Method:** every claim below is labelled **MEASURED** (I ran it or read it out
of the live store this session), **DOCUMENTED** (the repo says so in code or
docs), **INFERRED** (reasoning over measured inputs) or **UNVERIFIED** (I could
not settle it). Findings that survived an adversarial refutation pass are marked
as such; the ones that did not survive are recorded in §3.4 as *withdrawn*, with
the reason, because a refuted finding is itself a result.

**This is a report. Nothing was fixed.** No file under `src/`, `tests/` or
`scripts/` was touched, nothing was committed, no service was restarted.

---

## 1. The verdict on purpose

**This system does what it claims structurally and has not yet demonstrated that
it can do it profitably, and it is the only trading codebase I have audited that
says so itself before I do.** The stated objective — maximum expectancy under
strict risk caps, measured out of sample — is honoured on the *risk caps* half
and is *unproven* on the *expectancy* half, and the honest reading of the
evidence is that there is no measured edge here yet: 13 round trips, 4 wins, a
Wilson lower bound of 13.8% against a 19.5% break-even, against the repo's own
floor of 30 trades and 15 trading days (MEASURED, `/api/learning`). The system's
own readiness gate refuses to conclude, correctly, and says why in plain English.
Three things qualify that verdict and none of them softens it. First, the bot has
essentially stopped trading: the binding constraint is the news term at
0.1453 × 0.95 × 1.05 × 0.708 = **0.103 against a 0.40 bar** (MEASURED,
`/api/blockers`), and perfect data quality would move that to 0.145 — still a
third of the bar. Second, the one entry path that produced the profit reached the
venue by *escaping* a risk control rather than by clearing it (§3.1.2), and a
second control was enforced against the order rather than the position, which let
one contract reach ~$466 of cost basis against a documented 25% per-position cap
(§3.1.1) — that trade won, and it would have lost with equal ease. Third, the
learning subsystem has never adapted and, as currently wired, two of its five
cells *cannot* adapt at any sample size, because the writer records a strategy
name where the reader expects a news source (§3.2.2). So: well-engineered, deeply
honest, structurally sound, **no demonstrated edge**, and with its profitable
record produced by the two places the risk engine was looking the other way.
Refusing to conclude about the edge is the correct outcome at n=13 and this report
does so; refusing to act on the two risk gaps is not, and they are ranked first.

---

## 2. What works — and it is a lot

This codebase has real discipline in it. A report that read as uniformly negative
would be a false report.

1. **The system argues against itself in the code that implements the thing
   argued against.** (DOCUMENTED) `conviction.py` states the chart path has no
   measured standalone edge and gives the number — 1 rule of 42 survived over
   4,626 bars. `opening_drive.py` says outright *"why does it exist? One honest
   reason, and it is not about edge"* and quotes the review that contradicts the
   operator's own research (t=1.58, split-half +0.744% / −0.002%). `signal_desk.py`
   opens with *"Not a claim of edge."* This is why an audit of this depth was
   possible at all.

2. **`/api/blockers` is the best single piece of engineering in the system.**
   (MEASURED) It publishes `reachable: false`, the binding factor by name, the
   news score decomposed into R/C/D, which term is capping (`C`, 0.36) and the
   fix for it, the ceiling over the whole recorded cluster history, and a verdict
   in English. A bar nothing can clear, *published as* a bar nothing can clear,
   is a refusal rather than a silent failure.

3. **Provenance tiering holds under pressure.** (MEASURED) `/api/learning` judges
   the recorded tier alone (12 trips, $169.03), holds the single simulated trip
   apart, and *states the direction of the split* — including that holding tiers
   apart is **more** flattering than blending them, which is exactly the
   disclosure a system trying to flatter itself would omit. `/api/pnl` carries
   `book_total` separately and labels it. The same discipline caught the repo's
   own error today: the discredited $710.17 is served as `net_discredited` with
   `net_source: "stale_precorrection"` rather than deleted or quietly kept.

4. **"Unknown is not zero" is honoured where it costs something.** (MEASURED)
   `net_after_costs` is `None` with an explicit `net_source` sentinel rather than
   a partial sum — `calibration.py` refuses the partial sum on the stated ground
   that *"a partial sum is worse than unknown: it looks like a measurement of the
   whole path."* `AccountState.spent_today` is `None` rather than `0.0` for the
   same reason, and the rule that reads it says in its rejection text what it
   actually measured instead.

5. **Account state is genuinely recomputed per candidate.** (MEASURED, code
   trace) `engine.py:1191` builds a fresh `RuleContext` *inside* the per-intent
   loop; `_account_state` reads the portfolio live; `_record_entry` and
   `portfolio.apply_order` both run before the next iteration. CLAUDE.md's
   "a single snapshot let six orders through" failure does not exist here.

6. **Every failing verdict is recorded, not just the first.** (MEASURED)
   `evaluate()` runs the full 18-rule set with `stop_early=False`, and every
   failure is written. That is the harder and better choice, and it is why the
   zero-counts in §3.3 are trustworthy rather than an artefact of
   short-circuiting.

7. **The exit ladder is the only part of the system with a thesis that survived
   measurement — and it is a cost thesis, not an alpha one.** (DOCUMENTED) Theta
   at 9–94%/day across the affordable universe; three defences measured over
   ~139,000 replayed positions, **one adopted and two rejected with the rejection
   arithmetic recorded**. Recording what was considered and rejected is worth
   more than recording what was adopted.

8. **The statistics are better than the trading.** (DOCUMENTED + MEASURED)
   Non-overlapping observations only, Wilson *lower* bound never the observed
   rate, a correction for `hypotheses_tested`, and all three of the project's
   prior false edges named in the code as the reason for each choice. The
   published `independent` count for a tag is 4 where the naive count is 15 —
   the system's own number is the honest one.

9. **The read-only dashboard invariant is real, not asserted.** (MEASURED) All
   routes resolve to `{GET, HEAD}`; no `INSERT`/`UPDATE`/`DELETE`/`.commit()` and
   no order submission anywhere in `web/api.py`. Enforced by two tests, the
   second written specifically for the hole the first one had.

10. **The repo keeps honest ledgers of its own gaps.** (MEASURED)
    `config_table.NOT_YET_READ` lists eleven config keys that are stored, coerced
    and read by nothing — I independently scanned all 117 modules and the list is
    *accurate*, with no false entries and no misses. `broker/registry.py` carries
    "Status: registered but not yet wired" at module level. An `xfail(strict=True)`
    marker already stands on the calibrator-ledger wiring so the build breaks the
    moment it lands unaccompanied. Declared, tested, and impossible to mistake
    for a feature.

11. **`effective_chart_cap` is the right answer to the exact class of defect this
    audit found elsewhere.** (MEASURED) Rather than pin a number, it derives the
    chart ceiling as `CHART_CAP_RATIO × the threshold in force`, with the
    docstring saying why: *"so the two cannot drift apart again."* Verified live:
    `min(0.35, 0.80 × 0.40) = 0.32`. This is the pattern the rest of the
    duplicated constants in §4 should follow.

12. **146 test files, all green, and the names carry the mistakes.**
    `test_the_chart_read_a_bar_that_had_not_closed_yet`,
    `test_a_signal_and_its_mirror_can_never_both_be_wrong`,
    `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`. Every finding
    below is something the tests cannot see, not something the tests are failing
    to run.

---

## 3. The gaps, ranked by (value to making money) / (risk of breaking something)

Three classes, and they are not interchangeable:

| class | meaning |
|---|---|
| **COSTS_MONEY** | traced to a decision that reaches a venue. Fixing it changes an order. |
| **CORRUPTS_EVIDENCE** | a wrong or unattributable number enters the record the system learns or reports from. No order moves today. |
| **REPORTING_ONLY** | a number nobody acts on, or a gap in what is visible. Real, cheap, and not money. |

**A constraint that governs every recommendation below.** MEASURED, live: the
score is `news 0.1453 × flow 0.95 × chart 1.05 × data 0.708 = 0.103` against a
0.40 bar; the binding factor is **news** and the capping term inside it is
**corroboration**, `C = 0.36`. Perfect data quality reaches **0.145**. Nothing in
this report moves the news term, and where a section claims a fix makes the bot
trade, it is wrong — I have not made that claim anywhere. Items are ranked on
risk reduction and evidence integrity, which is what is actually available.

---

### 3.1 COSTS_MONEY — two, both risk-control gaps, both on the path that traded

#### 3.1.1 The 25% per-position cap is enforced against one **order**, never against the resulting **position**

*(survived adversarial refutation; MEASURED)*

**Where:** `src/tbot/risk/rules.py:96` `r2_max_position`; `:545`
`r15_concurrent_exposure`; `src/tbot/risk/portfolio.py:187` `open_positions`;
`src/tbot/compute/signal_desk.py` `propose_signal_desk`.

**What.** `r2_max_position` tests `intent.net_debit` — the cost of *this order* —
against `equity × 0.25`. `Portfolio.positions` is keyed by OCC symbol, so
repeated buys of the same contract merge into **one** position and consume
**one** of R15's five concurrency slots. There is no per-symbol cap anywhere in
`rules.py` (MEASURED: `grep occ_symbol src/tbot/risk/rules.py` returns only R3's
liquidity messages and R16's per-contract cost message — no aggregation), and
`AccountState` carries `open_positions: int`, a count, with no per-contract
held-cost map. There is also no re-entry memory: `propose_signal_desk` has no
equivalent of `OpeningDriveLog`'s once-a-day durable record, so a signal that is
still true sixty seconds later proposes again.

**Evidence (MEASURED, from the `fill` table joined to `option_contract`):**

```
fill_id  contract           qty  price   filled_at (UTC)
15       TSLA260928C00390000   1   1.52   2026-09-18T14:16:16
16       TSLA260928C00390000   1   1.55   2026-09-18T14:17:15
17       TSLA260928C00390000   1   1.59   2026-09-18T14:18:17
```

Three separate BUY orders, three consecutive minutes, one OCC symbol, running
cost basis $152 → $307 → **$466**. Rejections recorded on 2026-09-18: `NO_CANDIDATE`
1323, `R16` 100, `INGEST_SLOW` 48, `TRUNCATED` 16, `DISCOVERY_SKIPPED` 12,
`STAGE_ERROR` 2 — **no R2, no R15** (MEASURED). R2's own docstring reads *"No
position exceeds 25% of capital… above it a single trade can end the account."*
The cap it enforces is `float_equity × 0.25`; live float equity is $993.92, so the
cap is **$248.48** and the position reached **1.88× it** (MEASURED). INFERRED:
equity that morning was lower — realised P&L through 2026-09-17 was −$177.40 — so
the true figure that day was nearer 57% of the account in one contract.

**Why it was not noticed:** the position made **+$240.75**. (MEASURED, exits at
2.27 / 2.44 / 2.36.)

**Class: COSTS_MONEY.** It reached a venue, it filled, and the mechanism is
symmetric — the same three orders on a losing contract are a 3× loss with no rule
in the way. CLAUDE.md already carries this lesson one level up (*"a per-position
limit says nothing about the portfolio"*); the sibling case — **a per-order limit
says nothing about the position** — is unguarded.

**Enhancement.** Two changes, both **pure refusals**: they can only withdraw a
trade, never create one, so the risk of breaking something is as low as it gets.
(a) Have R2 test the *resulting* position: `existing_cost_for(occ_symbol) +
intent.net_debit` against the cap, which needs one new field on `AccountState` (a
per-contract held-cost map) produced in `Engine._account_state` from
`portfolio.open_positions`. (b) Give the signal desk the re-entry memory the
opening drive already has — at minimum one open lot per `(tag, occ_symbol)` per
session, written durably so a restart cannot reset it. Guard with a regression
test named after the mistake, built from the three real 2026-09-18 fills:
`test_a_per_order_limit_does_not_become_a_per_position_limit`. **This is the
highest (value / risk) item in the report.** Estimated ~5 hours. It does **not**
make the bot trade.

---

#### 3.1.2 A chart reading that forgets to say it is a chart reading escapes the chart cap — and the capability ladder

*(survived refutation with its severity label corrected; MEASURED)*

**Where:** `src/tbot/research/lab_signals.py:245` (`mean_reversion`) and `:278`
(`macd_cross`) call `explain(...)` with no `carried_by=` and no `ceiling=`;
`src/tbot/compute/confidence.py:563,595` default `carried_by = "news"` and
`ceiling = 1.0`; `src/tbot/compute/decision.py:578` names the evidence path from
that field; `src/tbot/compute/conviction.py:83` `INSTRUMENT_READ_BY` maps only
`news`/`chart`/`structure`; `:315` `held_under_chart_cap` caps only what reads
`chart`.

**What.** `mean_reversion` reads nothing but the chart — RSI — and `macd_cross`
nothing but the MACD histogram. Both enter the conviction as **news** witnesses,
so the 0.32 chart cap never touches them. `momentum` and `negative_gamma` escape
this only because they route through `marketview.chart_only_reading`, which names
`carried_by="chart"` explicitly. Same instrument, two ceilings, selected by which
helper a signal happened to call.

**Evidence (MEASURED — I ran the real modules against the live config):**

```
effective_chart_cap(act_threshold=0.40, live_money=True, configured=0.35) = 0.32
combine_paths([reading_path(0.76,"up", name=N)], chart_cap=0.32):
    N="news"            -> 0.76     (reads: news)
    N="mean_reversion"  -> 0.76     (reads: mean_reversion — not in the map)
    N="macd_cross"      -> 0.76     (reads: macd_cross      — not in the map)
    N="chart"           -> 0.32     (reads: chart)
    N="structure"       -> 0.32     (reads: chart)
explain(0.76, ...) with no carried_by  ->  carried_by='news', ceiling=1.0
× the live multiplier product 0.95 × 1.05 × 0.708 = 0.7062:
    as "news"  0.5367  >= 0.40  -> TRADE
    as "chart" 0.2260  <  0.40  -> hold
```

**Reachable, and it acted.** Four entry decisions on 2026-09-18 carry the
rationale *"signal desk: mean_reversion reads up"* at confidence 0.728/0.76, and
all four filled. Those four round trips netted **+$228.67** against a whole-ledger
recorded net of $169.03 — i.e. every other path combined is −$59.64 (MEASURED).

**The repo already fixed this once, in the sibling function.**
`lab_signals.py:144-168` carries twenty lines documenting exactly this defect for
the `conviction` book, with its own measurement (*"mislabelled 'news' 0.4560 →
CLEARS the bar; true provenance 0.3200 → does not. 1.43×, and it flipped the
decision"*) — and the copy in the two sibling functions survived the fix.

**Second half of the same one-line omission:** `ceiling` also defaults to 1.0, so
`_capped()` — the ladder's real enforcement point — is a no-op on desk readings.
MEASURED: the 14:16:04 decision is recorded at **L3 with confidence 0.76** where
`Level.L3_REDUCED.confidence_ceiling` is **0.75**.

**Class: COSTS_MONEY (risk-control bypass on the money path), realised effect
+$228.67 at n=4 — *insufficient*.** It is **not** "this defect cost money": on
the only record that exists it produced all of it. It is not reporting-only
either: it reached a venue and filled. At n=4 against a floor of 30 the correct
statement is that a control was bypassed and nobody decided to bypass it.

**Enhancement — declare, do not silently cap.**
(a) Add every `LIVE_SIGNALS` tag and its `_inverted` mirror to
`INSTRUMENT_READ_BY` with the instrument it actually reads, and make
`propose_signal_desk` raise on a tag with no entry — a `KeyError` next cycle
rather than a silent default. (b) Pass `carried_by=<tag>` explicitly in both
`explain(...)` calls, which also closes a provenance split: `signal_desk` writes
`meta["carried_by"] = tag` onto the order while `ContractSignal.carried_by` from
the same trade says "news", so the journal and the conviction disagree about what
carried the trade. (c) Pass `level.confidence_ceiling` into those readings the way
`marketview` already does. (d) Guard with
`test_a_chart_read_cannot_escape_the_chart_cap_by_being_called_a_signal`.

**Then make an explicit decision, and do not let the fix make it for you.**
Applying the 0.32 cap to those tags puts `mean_reversion`'s *entire* range under
the bar (max 0.2152 against 0.40). With `momentum` and `negative_gamma` already
capped, `conviction` dead on news, and `macd_cross` never observed above 0.261,
the signal desk would produce **zero** intents indefinitely and the opening drive
would become the only entry path. That is further from the 30 graded outcomes the
readiness gate needs, not closer. The coherent arrangements are: **(i)** cap every
chart-reading tag and say plainly the desk cannot open positions — grading is
unaffected, because `signal_desk.py` appends every reading to `readings_out`
*before* the `cleared` check; or **(ii)** let a tag promoted by measurement act
uncapped and cap the unpromoted ones.

**A finding underneath this one, worth more than the two-line fix (MEASURED):**
`conviction.py`'s module docstring says arrangement (ii) already exists —
*"`PROMOTED_PATHS` governs which paths may clear the threshold when money is
real. A path is promoted by the readiness gate… and by nothing else."*
`grep -rn PROMOTED_PATHS` over the whole repo returns **one** hit: that sentence.
No object, no reader, no test. The governance the cap's own docstring points at
is prose.

---

### 3.2 CORRUPTS_EVIDENCE — the record the system will learn from

#### 3.2.1 Five-minute directional readings are graded across two different 15-minute-delayed feeds

*(survived refutation; MEASURED)*

**Where:** `src/tbot/app.py:1055` resolve loop (`spot_now=spot, source=source` —
whatever source answered this cycle); `src/tbot/storage/signal_reading.py`
`resolve_reading`.

**Evidence (MEASURED, all 30 rows of `signal_reading`):** **14 of 30** rows record
the entry spot from one feed and the resolution spot from another (id 71:
`nasdaq_chain` → `cboe_delayed`; id 75: `cboe_delayed` → `nasdaq_chain`). **18 of
30** rows are graded on `|realised_move| < 0.001` — moves of 8.3e-05, 1.49e-04,
−2.68e-03, i.e. 0.008% to 0.27% of spot. DOCUMENTED: both feeds are ~900 s
delayed (`assumed_delay_s: 900`, `age_is_measured: false`), and
`realtime_why: "no source answered inside its freshness window"` right now.

CLAUDE.md's rule is *"never mix sources inside one snapshot."* This is the same
failure across a time interval rather than within one snapshot, and the verdict it
writes into `correct` is what `learned_rates` — and therefore the whole
learned-confidence subsystem — is built from.

**Class: CORRUPTS_EVIDENCE.** No order moves: `acted_on = 0` on all 30 rows
(MEASURED), and the only production reader of `learned_rates` is a dashboard
panel. But it poisons the record at the point of writing, which is the expensive
kind.

**Enhancement — two cheap refusals.** (a) Require the resolve spot to come from
the **same** source as the entry spot; if that source has not answered, leave the
reading due rather than grading it cross-source — `expire_stale_readings` already
closes unscored readings and `score_by_tag` already has `correct IS NOT NULL` as
a load-bearing clause, so an unscored row costs nothing downstream. (b) Add a
minimum-move floor: below a *measured* cross-source error band, score
`correct = NULL` rather than 0 or 1. **Measure the band first** from
`chain_summary`, which holds both feeds' spot per cycle (6,110 rows, MEASURED) —
that measurement is worth doing on its own and costs one query. ~6 hours.

---

#### 3.2.2 Two of the five calibration cells are unreachable *at any sample size*, because the writer records a strategy name where the reader expects a news source

*(survived refutation with severity corrected to evidence/reporting; MEASURED)*

**Where:** writer `src/tbot/app.py:1300` `sources=tuple(sorted(factors))` and the
`event_class` written beside it; reader `src/tbot/learning/calibration.py:418-450`
(source weights) and `:471` (class direction).

**Evidence (MEASURED, from `~/.trading-bot/lessons.json` and live `/api/learning`):**

```
resolved lessons: 16
sources:     {('opening_drive',): 12, ('signal_desk',): 4}
event_class: {'opening_drive': 12, 'mean_reversion': 4}
refused_sources (live): {"opening_drive": 12, "signal_desk": 4}
adjustments: []      class_direction: {}      is_learning: false
all 31 source weights sit byte-identical at their frozen priors
```

Not one of the 31 real feed names has ever been written into a reflection. The
calibrator's refusal branch (which is itself a *fix* for an earlier bug that
invented five plausible weights) therefore fires on 16 of 16 rows, and the
learning branch would adjust nothing at n=30, n=300 or n=30,000. Same for
`class_direction`: the classes are strategy names, so `prior_class_direction.get(cls)`
is never `"up"`/`"down"` and the branch is dead on live data regardless of n.

**This is not a sample-floor problem.** The nine floors of 30 and
`MIN_TRADING_DAYS=15` are correct, correctly reported, and are not the binding
constraint on these two cells — 16 observations disable learning; the constants
merely say so out loud, which is the behaviour CLAUDE.md asks for.

**Class: CORRUPTS_EVIDENCE at the boundary / NEVER_CALLED.** Nothing is invented —
the calibrator refuses, counts and publishes the refusal on the dashboard, which
is the rule working. What is wrong is that the evidence trail records the wrong
field, so the loop can never close.

**Enhancement.** Pass the real feed names into `Reflection.sources`, and record
the news `event_class` alongside the path (keeping the path where it already lives
in `carried_by`). Guard with `test_a_reflection_records_the_feed_not_the_path`.
**Do this because the evidence is currently wrong, not because it will make the
bot trade** — see §5.4 for the arithmetic showing it cannot.

---

#### 3.2.3 The published news ceiling blends a one-cycle archive backfill with the live-scored population, and calls the result sufficient

*(partially refuted; the corrected version is below; MEASURED)*

**Evidence (MEASURED, `news_cluster`, 595 rows):** **302 of 595** rows share a
single `recorded_at` of `2026-09-18T18:06:48.796344+00:00` — the first poll after
news persistence was enabled, in which every RSS feed returned its backlog. Their
`first_seen` dates run 2023-04-05 to 2026-09-18. **All 40** clusters in the entire
ledger with corroboration `C = 1.0` are tier-one (`sec_edgar`), and all score
`r×c×d ≈ 0` purely on recency decay. The live-path recording window spans roughly
**33 hours**. `news_ceiling_measured` publishes `sample: 595, sample_floor: 30,
sufficient: true` and the note *"best of 595 recorded clusters, each at the peak
confidence it ever reached."*

**What is and is not true.** The headline number is *not* corrupted: `max(r×c×d)`
= 0.334001948562493 belongs to a **live** row (MEASURED — the archive batch's own
max is lower), so the ceiling the operator acts on is unaffected. Two things are
wrong anyway:

1. **`sample` reads as breadth of independent observation and half of it is one
   instant.** Live-path breadth is 293 clusters over ~33 hours, not 595 over any
   period. And the estimator is a **maximum over a rare-event process**; a
   30-observation floor designed for means does not certify a max drawn from a
   window containing **zero** fresh tier-one events. `sufficient: true` is the
   wrong call here, and `reachable_on_the_record: false` is over-claimed.
2. **The verdict's diagnosis is a false lead.** *"The constraint is the SOURCE
   LIST, not the story"* points the operator at rebuilding the source list. But
   the tier-one path is wired and works: 40 clusters already carry `C = 1.0`. They
   score ~0 because the newest `sec_edgar` filing published **2026-07-22**, 59 days
   ago, and the feed is `healthy` and polled every 60 seconds. The honest
   statement is *"no qualifying tier-one event has occurred inside the 33 hours
   recorded."* That is falsifiable against the same ledger; the current one is not.

**Class: REPORTING_ONLY on the number, CORRUPTS_EVIDENCE on the claim.** No
decision reads `news_cluster` — `_recorded_news_ceiling` has exactly one caller
feeding a read-only panel. The cost is misdirected operator effort on the one
gap the board calls *"the only gap that decides whether the bot makes money."*

**Enhancement.** Publish `recording_window_hours` and `tier1_events_in_window`
beside `sample`; report `sufficient: false` for a max estimator whose window
contains zero draws of the determining event class; gate the "source list"
verdict on a measured tier-one arrival count. Separately (MEASURED, medium value,
low risk): `news_store.py:118`'s peak rule gates on the **ceiling-capped**
`confidence` while the reader consumes raw `r×c×d`, and **192 of 595 rows carry a
positive `r×c×d` with a stored `confidence` of zero** — for every one of those
`0.0 > 0.0` is false, so R/C/D are frozen at first observation and cannot update
when corroboration later improves. That is a real one-expression defect in the
instrument the operator reads.

---

#### 3.2.4 The published source-weight table names ten sources that do not exist, three of them tier-one

*(corrected upward from the submitted two; MEASURED)*

`SOURCE_RELIABILITY` holds 31 names; `NEWS_SOURCES` holds 21 news specs. **Ten**
names have a weight, are published live by `/api/learning`, and have no fetcher,
no poller, no `source_health` row and no `news_item` row: `alpaca_news`,
`business_wire`, `fred`, `gdelt`, `nasdaq_halts`, `nasdaq_rss`, `nhtsa`,
`polymarket`, `reddit`, `x_syndication`. **Three of them — `fred` (1.00),
`nasdaq_halts` (1.00), `nhtsa` (0.95) — are members of `TIER1`**, the set
`score_cluster` short-circuits to `C = 1.0`. Only `sec_edgar`, the fourth, is
actually fetched. Separately, the four `source_*_enabled` config keys have no
production reader; gating is done by `SourceSpec.enabled`.

**Class: REPORTING_ONLY** for the weights themselves (a keyed lookup never hit;
the calibrator refuses unknown names by design; `source_reliability` holds 0 rows
and has no writer at all). The missed tier-one coverage is **opportunity, not
loss** — the bot is not losing money on these, it is failing to earn on them.

**Enhancement.** Derive or test the weight table against the spec list, so a name
cannot be *published* as a source without a fetcher:
`test_every_published_source_weight_has_a_fetcher`. See §5.2 for which of the
phantoms are worth building and §5.4 for the two that are not.

---

### 3.3 REPORTING_ONLY — real, cheap, and explicitly not money

Grouped by kind. None of these moves an order at the live bar; I have said so in
each case rather than letting the list imply otherwise.

**(a) Built, tested and never called — the repo's own named defect class**

| what | evidence (MEASURED) | note |
|---|---|---|
| Ten sqlite tables with **zero writers and zero rows** | `capability_event`, `reflection`, `quota_ledger`, `source_reliability`, `model_call`, `strategy_version`, `strategy`, `position`, `heartbeat`, `flow_interval` — all 0 | `reflection`'s absence is already DOCUMENTED at `postgres.py:204`. Degraded-period exclusion does **not** depend on `capability_event`: `reflection.py:268` stamps `impaired` from `decision.capability_level`, and all 32 decisions are stamped (L3×22, L4×10). Dead schema, not data loss. |
| `verdict_for` | zero callers in `src/` | a *display formatter* returning English, not a gate. Wiring it is the wrong move (§5.4). |
| `learned_rates` | exactly one caller: `web/api.py:2999`, a dashboard panel | the graded-reading record gates no trade. |
| `band_floors`, `class_direction`, `model_error_abs` | read only by the dashboard | `model_error_abs` is a real input to `reprice()` and **none** of its four call sites passes it. |
| `shift_for_execution`, `lessons_asof` | zero callers in `src/` | **not** unarmed guards — both invariants are independently enforced where they matter (`regime.py:244 closed_only(now)`; `backtest.py`'s `pending` queue) with their own named tests. Utility-function-scale hygiene. |
| `PROMOTED_PATHS` | one hit repo-wide, inside a docstring | the object does not exist. See §3.1.2. |
| The trade ledger is not passed to the live calibrator at either site | `net_after_costs: null`, `net_source: "no_ledger"` | already guarded by `@pytest.mark.xfail(strict=True)` on `test_the_calibrator_is_handed_the_trade_ledger_at_both_sites`; the build fails as XPASS the moment the wiring lands and the marker is not removed. **Deliberately deferred**, not missed. |

**(b) The page states things the code does not do**

- **`buy_condition`** is served as *"buys when a strategy's LEARNED rate beats
  that contract's own break-even"* and rendered in bold. MEASURED: no code
  anywhere compares a `LearnedRate` to a break-even outside tests. The real gate
  is `reading.confidence >= act_threshold`. The existing test only asserts the
  *string* is rendered.
- **The resilience panel prints "no failures"** while `/api/resilience.mirror`
  carries `last_error: "option_contract: OperationalError: … server closed the
  connection unexpectedly"` and `unkeyed: {"gex_levels": "no unique index on
  snapshot_key"}` — 18 mirror fields, **zero** read by the page.
- **`app.py:2012`** asserts `OPENING_DRIVE_CONFIDENCE` *"sits below the 0.75 live
  threshold so this path cannot survive a switch to live mode by accident."*
  MEASURED: `earned_confidence` at n=30/w=28 with the shipped `break_even=0.70`
  returns **0.7868**, above 0.75. The comment is false as written. (Compound
  hypothetical — learning mode off × 27 more trades × a 93% hit rate on a path
  whose live record is 1/3 — but wrong today.)
- **The book-age floor reached one reader of three.** `age_at_least_s` is served
  (live: **112,424 s**, i.e. ≥31 hours) and read only by the header spot chip, and
  only on the branch where no real-time spot answered. `chainChip` and
  `freshSummary` both still print *"15 min (assumed)"* off `data_age_s: 900`. In
  session the two agree, so no decision can read the understated number; out of
  session — ~70% of wall-clock time — the page understates the book's age by
  >120×.

**(c) Rules that cannot fire, and the funnel that actually decides**

MEASURED across 5,025 rejections: `NO_CANDIDATE` 4190, `INGEST_SLOW` 667, `R16`
100, `DISCOVERY_SKIPPED` 49, `TRUNCATED` 16, `STAGE_ERROR` 2, `R15` 1. **Fifteen
of eighteen rules have never recorded a rejection.** Because `evaluate()` runs the
whole set, those zeros are real.

- **R6 is an identity.** All three live producers set `profit_target =
  quote.round_trip_friction() × target_friction_multiple`, and R6 recomputes
  `(intent.round_trip_friction() / quantity) × the same multiple`. At quantity 1
  the two sides are bit-identical. The live cost gate is really **R3**. The lab
  does this correctly — it feeds R6 an *independent* target — so R6 binds in the
  lab and not in production. (A dormant float artefact at quantities 3, 6 and 7
  is unreachable three ways: quantity is hardcoded to 1 at `decision.py:719`, at
  `app.py:2083`, and `Level.size_multiplier` never exceeds 1.0.)
- **R9's relative arm compares a number with itself** (`underlying_age_s` and
  `quote_age_s` are both `snapshot.data_age_s`), and its absolute arm is a real
  and load-bearing backstop on the router's deliberate beyond-ceiling fallback —
  so "both halves inert" is wrong, but the relative half is dead by construction
  because put-call-parity spot derivation removed the premise it was written for.
- **R1, R5, R12** gate a spread no proposer builds; **R8** gates a MARKET order no
  producer constructs; **R3/R4** re-run predicates the proposer applied before
  ranking (which is *"rank only what you can buy"* working, not the rules
  failing); **R11** is subsumed by R18 for every BUY.
- **Exits never pass through the risk engine.** `evaluate()` has exactly one
  production call site — the entry loop. Roughly half the orders this bot sends
  are ungated by R8 and R13. Defensible by design; undocumented in `rules.py`.
- **Three risks have no rule at all:** an underlying halt / LULD band, an adjusted
  option root after a corporate action (`is_standard` exists and is checked in six
  places, none of them a rule), and displayed size (`nasdaq_chain` sets
  `bid_size=None`/`ask_size=None` on every row; no live rule reads size). All three
  are latent at quantity 1. Say plainly that halts are unprotected rather than
  build a gate on a feed the bot does not have.

**(d) An evidence instrument that would publish a false edge the moment anyone
reads it**

`shadow.py:313` deflates overlap with `len({r.resolve_after for r in graded})`.
`resolve_after` is a continuous timestamp, so predictions 1–3 minutes apart have
distinct values and the set-dedupe removes nothing. MEASURED: running
`scripts/shadow_report.py` read-only against the live store prints
`n=110 independent_n=108 … win rate: 4/108 = 3.7% … evidence gate: NOT RUN --
108 clears the sample floor`, where the 100 refused rows are **one contract**
(`TSLA260921P00355000`) over 3h17m against a constant 2.0 h hold — roughly **1.6**
genuinely non-overlapping windows. The same output blends risk-allowed (4W/4L) and
risk-refused (0W/100L) into one rate, which are different populations by
construction. Nothing reads this today (`config.py:873` documents the loop as
never feeding a decision back in; no `/api/shadow`), so it is REPORTING_ONLY — and
it becomes COSTS_MONEY the moment anyone acts on "108 clears the sample floor."

**(e) The guard test proves the door is used and says nothing about the rooms**

`test_every_endpoint_the_api_serves_has_a_reader_in_the_page` checks endpoint
**paths** only. All 33 pass honestly. MEASURED by walking every live response to
its leaves: **224 served field-paths have no reader in the page**, including
`confidence_ceiling`, `is_social_only` (on `/api/news` — the binding factor),
`consecutive_losses`, `min_open_interest` / `max_spread_fraction`, `sparse` /
`expected_gap_s` (the sparse-source rule), the entire 21-path `mirror.*` block,
`chain_attempts` (the per-cycle measured-quality comparison behind the `data`
factor), and `losses` on `/api/pnl` — a P&L panel that draws wins and not losses
is the one cosmetic defect here that could genuinely mislead a funding decision.
There is also a substring hole: `/api/news` is a strict prefix of
`/api/news_to_trade`, so deleting the news fetch would leave the test green while
the news panel went dark.

**(f) Small, true, and low value**

- **9 of 16 resolved lessons carry `venue=None`** and are correctly set aside as
  untiered, leaving `path_performance` graded on 7 rows. This is *"unknown is not
  zero"* working. **No repair exists** — `scripts/repair_lessons_from_the_ledger.py`
  re-prices money only and never writes `venue` (MEASURED). The ceiling on any
  future backfill is 12, not 16: 3 rows have no `order_events` row at all and 1
  was `simulator`. And it changes nothing — `earned_confidence` returns the prior
  unchanged at n=3, n=8 and n=12 alike.
- **`drive_break_even` is a hardcoded 0.70 wearing a `config.get()` costume.**
  MEASURED: absent from `DEFAULTS`; `load_config` writes only `ENV_OVERRIDES`
  keys; the settings table refuses unknown keys on the way in. No env var, `.env`
  entry or Postgres row can set it. MEASURED sensitivity: at the live 0.40 bar the
  act/no-act decision is **identical** for `break_even ∈ {0.70, 0.95}` at every
  `(n, wins)` I tried — only the recorded number moves.
- **Eleven `TBOT_*` env vars are accepted, coerced and ignored**, because
  `ENV_OVERRIDES` is built over all of `DEFAULTS` while the settings table refuses
  the same eleven keys with an explanation. The two override channels disagree:
  a Postgres row is refused out loud, an env var in silence.
- **The Cboe ToS switch is inert** (`enabled=True` hardcoded; `DEFAULTS` ships
  `source_cboe_enabled: False` "off by default: terms prohibit automated
  extraction"), and — worse than the switch — **the test that guards it is
  vacuous**: `tests/test_app.py:45-56` asserts
  `"TBOT_..." in {k for k in load_config(env={}) if False}` (an unconditionally
  empty set) `or "source_cboe_enabled" in load_config(env={})` (true because the
  key exists). The whole assertion reduces to *"the key is present."* A green test
  standing behind a false claim is the stronger defect here.
- **`decision.strategy_version_id` is NULL on all 32 rows** and its FK target
  table is empty. The mirror faithfully copies an empty dimension table to satisfy
  a constraint no row uses. The moment two strategy versions are in play, no
  completed trade is attributable to the version that chose it — which quietly
  defeats out-of-sample measurement, the system's stated objective.
- **R17's earnings calendar is a dated chore, not a defect.** DOCUMENTED and
  already alarmed: `test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything`
  turns the build red on **2026-10-07**, and the first session R17 refuses
  outright is **2026-10-23** (2026-10-19 through 10-22 are the blackout working as
  designed on t=19.55 evidence). MEASURED: `rejection` holds **zero R17 rows** in
  the system's entire history. Check ir.tesla.com / EDGAR for the Q3 date before
  2026-10-07 and replace the entry in place.
- **`shadow_prediction.cycle_at` stores mixed UTC offsets** (106 `+00:00`, 9
  `-04:00`) in a column ordered lexicographically. MEASURED: 0 of 114 consecutive
  pairs are currently out of true order. Latent only — and it becomes real the
  moment anyone builds the shadow reader.

---

### 3.4 Withdrawn — findings that did not survive verification

Recorded because a refuted finding is a result, and because each was refuted by
something already in the repo.

| claimed | why it is withdrawn |
|---|---|
| "A pending reflection is discarded on a hard kill; `save()` is called in only two places." | **FALSE.** Four call sites; `loop.py:231` is the last statement of `record()`. Commit `a07a103` (2026-09-08), *"Persist a belief when it is recorded, not when something else settles"*, fixed exactly this, and `test_a_recorded_belief_is_on_disk_before_anything_settles` guards it. The auditor quoted the repo's narration of a **fixed** bug as a live one. |
| "The reflection log has no durable, idempotent write." | **FALSE.** `mkstemp → fsync → os.replace` with a `.bak` kept and a per-row corruption-tolerant `load()`. Idempotency is enforced one layer up in `ReflectionLog.store()`/`resolve()` on `decision_id`; MEASURED: 16 resolved, 16 distinct ids, 0 duplicates. |
| "`earned_confidence` promotes on win rate alone — a path that won 58 of 60 while losing $9,999 is promoted." | **Mechanism real, severity wrong and magnitude fictional.** It is the repo's documented design, stated in three places. MEASURED: at the live 0.40 bar the accept/reject is byte-identical for prior 0.55 vs promoted 0.8864 at *every* ladder level; nothing sizes, prices or risk-gates on confidence. It also needs ≥26/30 wins on a path at n=3. **One real residue:** `wins` counts `gross_pnl > 0`, i.e. profitable *before* friction, and `break_even` is a hit **rate** — no hit rate rescues a path whose wins are all smaller than a $15–46 round trip. That is a docstring correction, not a guard. |
| "`capability_event` being empty means degraded periods cannot be excluded." | **FALSE.** The exclusion is a *population filter*, not a note: `reflection.py:268` → `usable_for_learning` → `web/api.py:1867` filters before `assess_readiness`. Live: `"graded":16,"unusable":0`. The level is persisted three other ways. Dead schema — delete it, do not build a writer. |
| "Rejection de-duplication makes 'which rule dominates' unanswerable." | **FALSE.** MEASURED: `MAX(candidates per cycle) = 1` across all 115 `shadow_prediction` rows; the 100 R16 rejections map 1:1 to 100 shadow rows on one contract. No collapse has occurred. And the per-contract dataset already exists in `shadow_prediction` — it is one `GROUP BY refusing_rule` away. |
| "The chart has no down leg, so the readiness gate would promote a book never tested against a falling tape." | **FALSE.** MEASURED: 13 round trips, **6 of them puts**, all from the opening drive (`opening_drive.py:668,780`, wired at `app.py:2564`), including the −1.98% open of 2026-09-18. The correct scope is *"`score_contract`'s three evidence paths are long-only"*, which is deliberate and already guarded by `test_the_chart_can_only_ever_originate_an_up_view_and_the_record_must_say_so`. **Real residue:** `assess_readiness` is called on the *pooled* ledger while `lab.py:1194` states the opposite rule for the lab — a long-only signal path and a two-sided momentum path blended into one 13-trade verdict. |
| "Signal readings for `mean_reversion` are silently missing from the graded record." | **FALSE, and backwards.** MEASURED: `sqlite_sequence` = 100 while `min(id)` = 71 — ids 1–70 were issued and deleted *on purpose*, by commit `de2377a`, *"An ISO string does not sort by instant"*: 70 poisoned readings with `realised_move` exactly 0.0, scoring a signal and its own mirror both wrong at the same instant. The deletion was the correction. |
| "The kill switch (0.50) sits below the drawdown halt (0.80) — the documented inversion." | **The operative invariant is the other one**, `kill <= halt`, asserted against unmodified config at `tests/test_prod_profile.py:341` and enforced structurally by `BOUNDS` (kill capped at 0.50, halt at 0.95). It is satisfied. **Real residue:** `config.py:545` still says the two are *"set equal on purpose, which is the whole reconciliation between the two brakes"* — they are 0.50 and 0.80 — and `tests/test_float_and_reserve.py:354` asserts `kill >= halt` against a fixture that overrides **both keys to the same value first**. `0.5 >= 0.5`. It passes at any `DEFAULTS` and can never fail. |
| "R16's per-contract cap measures a price the order will not pay." | **Descriptively true, unreachable.** Two guards already bind on `limit_price`: `_capped` at the producer (all three BUY producers pass `max_cost`), and **R2 runs at index 7, ahead of R16 at index 16**, on `intent.net_debit`. At live float equity R2's cap is $248.48 — tighter than the operator's $250. The proposed one-liner also breaks an existing named regression test. |
| "The blended float equity loosens every sizing rule." | **MEASURED FALSE.** Replaying the ledger both ways: blended and webull-only both give `float_equity = $993.9198` to four decimals, because the sweep ratchet absorbs the simulator's −$65.08 one-for-one (that round trip precedes every webull fill). R2, R7, R15 and `affordable_cap` are bit-identical. |

---

## 4. Inconsistencies — docs vs code vs live

All MEASURED against `load_config(env={})` and the live endpoints this session.

**4.1 The founding documents describe a different machine.** `PRD.md` (874 lines)
is written throughout for a **$2,000 Alpaca** paper account (R1 *"clears the
$2,000 Reg T margin floor"*; R4 *"delta 0.40–0.65"*; R7 *"$50 at $2,000"*).
`PRD-decision-loop.md §2.6` publishes a threshold table in which **Act = 0.75**
and **0.40 = "Watch, do not trade"**. `edge-cases.md` EC-107 rates an account
below $2,000 **fatal**. Live: capital $1,000, venue `webull`, act bar **0.40**,
`single_leg_delta_min` **0.08** — and `/api/blockers` reports the highest reachable
|delta| in the affordable universe as ~0.356, so under the PRD's 0.40 delta floor
the bot could never open anything. An agent told to "follow the PRD" will
re-derive a 0.75 bar and conclude the live config is a bug.

**4.2 `STATUS-BOARD.md` names the wrong cap on its single most load-bearing
sentence.** It says *"`corroboration` caps at 0.3."* It does not: `c = 1 - Π(1 -
0.6·reliability)`, and observed values in the ledger reach **1.0**. The 0.30 is
`SOCIAL_CONFIDENCE_CAP`, a cap on the *final* confidence of a social-only cluster,
applied at a different stage. The same section carries "554 clusters" (live 595)
and a src line citation that was wrong within a day.

**4.3 `lab_gates.py` has a drift detector that guards the values and not the
prose, and the two now contradict each other inside one file.** Line 226 records
the drift honestly (*"act 0.44 → 0.40, concurrent 1 → 5, exposure 0.60 → 0.95"*)
and `test_the_live_desk_settings_are_untouched_by_the_scheduled_books` caught all
three — so the **values are right**. Lines 3, 11, 147, 159 and 302 still state the
retired ones as current, including *"sized for a $500 float"* and a whole design
argument for how many slots the lab explores that rests on a float that no longer
exists.

**4.4 `config.py` carries two opposite arguments for `max_concurrent_positions`,
thirty lines apart, and the stale one is left standing** — line 212 concludes
FOUR, line 238 concludes FIVE, the value is 5. Adjacent comments derive
`daily_trading_budget` as $450 against a $500 float (value: 900.0) and
`max_cost_per_contract` as *"$500 × 0.50"* (live: $1,000 × 0.25). The invariants
still **hold** at the live numbers — $45 spread ceiling under a $49.70 friction
budget, confirmed at `/api/account` — but a reader checking the arithmetic is
checking a different account. This is the mechanism behind 4.3 and behind the
kill-switch comment in §3.4.

**4.5 One setting, three fallbacks.** `learning_act_threshold` is 0.40 in
`DEFAULTS`; `app.decision_levels` falls back to **0.44**; `api._threshold_in_force`
falls back to **ACT_THRESHOLD = 0.75**. Not firing today (`load_config` always
fills `DEFAULTS`, and live `/api/blockers` reports 0.4) — latent the moment any
caller passes a partial dict, which the lab and several tests already do. It is
the defect that function's **own docstring** says it was written to fix.

**4.6 `learned_rate.py`'s design justification is off by ~20× on its own live
record.** The docstring claims *"~78 INDEPENDENT observations per tag per day"*
against *"~3 per day"* — that ratio is the entire argument for the module
existing. MEASURED: **4 independent per tag** after a full session, from 15 raw
readings per tag. At 4/day the 30-floor is ~8 trading days, the same order as the
route it was built to beat. The guarding test only greps the source for the string
`score_by_tag`; it cannot fail on this.

**4.7 `/api/account` attaches today's fee provenance to historical numbers.**
`fee_basis` reports `basis: "venue_measured", measured: true, venue_fee_per_contract: 0.02`
next to `fees_paid: 1.0493` — and every stored fill was priced **schedule-only**
(MEASURED: webull fills are $0.04041/contract; individual buys carry exactly
0.0375 = 0.025 OCC + 0.0125 ORF, with no venue term). The fees module's own
docstring says the venue charged $1.45 where this module priced $0.9699. The gap
is $0.48 on $170 gross and moves no verdict — but it is the rule the repo pays
most attention to (provenance travels with the result) failing **inside a panel
that asserts provenance**.

**4.8 `ruff check` fails while the board says "ruff clean".** MEASURED: **33
errors**, exit 1 — 27 in `docs/research/scripts/indicator_edge_stress.py`, 4 in
`docs/research/scripts/indicator_edge.py`, 2 in `test_selfcheck.py` at the repo
root. **None in `src/` or `tests/`**, so the claim is true for the code that ships
and false for the command as CLAUDE.md states it. The point is not the lint: a
green claim on the board should correspond to a command anyone can run and see
green.

**4.9 Frozen illustrative counts.** `app.py:870` says `chain_summary` held 6,058
rows on 2026-09-19; `app.py:909` says 6,088 the same stated day; live is **6,110**
and grew during this audit. `api.py:1483` justifies using the raw product with
*"90 of 486 rows carry a positive r×c×d with a stored confidence of zero"*;
re-running its own query gives **192 of 595**. The *reasoning* is still correct —
only the illustrations have moved.

---

## 5. The enhancement roadmap

### 5.1 First — the two refusals (risk, not revenue)

Both can only *withdraw* a trade. Neither can create one. Neither moves the news
term, and I am not claiming either makes the bot trade.

1. **§3.1.1 — make R2 test the resulting position, and give the signal desk
   re-entry memory.** The single highest (value / risk) item in this report: it
   closes the only mechanism in the system that put ~57% of the account into one
   contract, and the fix is two pure refusals plus one new `AccountState` field.
   ~5 h.
2. **§3.1.2 (a) and (b) — declare each signal's instrument, and pass
   `carried_by` explicitly.** Do the *declaration* now — a missing entry in
   `INSTRUMENT_READ_BY` should fail the build. **Do not apply the 0.32 cap to the
   desk in the same change**; decide first what the signal desk is for (§3.1.2
   arrangements (i) and (ii)), because capping it silences the only path that has
   opened a position in a week and moves the system *away* from the 30 graded
   outcomes the readiness gate needs. ~3 h to declare; the decision is free and
   is the valuable half.

### 5.2 Second — evidence that will be wrong forever if it is not fixed before the record grows

3. **§3.2.1 — stop grading a five-minute reading across two feeds**, and floor the
   minimum gradeable move at a *measured* cross-source band. Measure the band from
   `chain_summary` first; that measurement is worth having on its own. ~6 h.
4. **§3.2.2 — record the feed, not the path, in `Reflection.sources`**, and the
   news event class beside it. Without this no amount of trading ever teaches this
   bot anything about a source. **Do it because the evidence is wrong, not as a
   route to trading** (§5.4).
5. **§3.2.3 — publish the recording window and the tier-one arrival count beside
   `sample`**, report `sufficient: false` for a max estimator over a window with
   zero draws of the determining event class, and fix the peak-rule gate so a
   cluster whose corroboration improves during an L0 cycle can actually update
   (192 of 595 rows are currently frozen). One line of SQL, one line of API, one
   regression test named after the mistake.
6. **§3.3(d) — fix the shadow deflator before anything reads it.** Bucket by
   non-overlapping window rather than timestamp equality, and split the report by
   `risk_allowed` before computing any statistic. Zero risk — nothing in the loop
   calls it — and it prevents the single most plausible future false edge in the
   codebase.

### 5.3 Third — the wiring ledger, as tests that fail the build

The repo's own rule is that *a component built, tested and never called is not a
feature*, and it names
`test_every_endpoint_the_api_serves_has_a_reader_in_the_page` as the model. Extend
that one idea in four directions rather than fixing §3.3 item by item:

- every **leaf field** an endpoint serves has a reader in the page, with an
  explicit `ALLOWED_UNREAD` list carrying a one-line reason per entry (converts
  224 silent omissions into a reviewed list);
- every **schema table** has a writer in `src/` or sits on a named exclusion list
  (would have caught all ten empty tables);
- every **published source weight** has a fetcher (would have caught all ten
  phantom sources, including three tier-one);
- every **docstring that quotes a desk constant** is checked against `DEFAULTS`
  (would have caught §4.3, §4.4 and the kill-switch comment in one pass).

Highest information-per-line wiring items, in order: `chain_attempts` under the
data factor on the blockers panel (one line, already a formatted English
sentence); the mirror block and its `last_error` on the resilience panel, whose
tag currently prints "no failures" while holding an error string; a tier column on
the `/api/pnl` by-day table, which is the last surviving provenance blend on the
page; `losses` beside `wins`; `expected_gap_s` and `sparse` on the health table so
a 2-day-old sparse source and a 46-minute-old fast source stop looking identical.

Then the documentation debt in §4, cheapest first: a dated *superseded-by* header
on `PRD.md` and `PRD-decision-loop.md` (five minutes each, and it stops the next
agent re-deriving a 0.75 bar); the corroboration/social-cap sentence on the board;
the `lab_gates` and `config.py` prose; the Cboe comment and its **vacuous test**;
`ruff` either fixed or excluded with the reason stated.

### 5.4 What NOT to do — explicitly

1. **Do not lower the acting bar again**, and do not re-derive corroboration so
   volume substitutes for source quality. MEASURED: 271 of 595 clusters sit at
   R = 0.20 and the origin mix is aggregator-dominated. Loosening `C` raises
   confidence on exactly the syndicated-chatter class `corroborates` exists to
   exclude. It is the one change here that could turn a reporting problem into a
   money problem.
2. **Do not close the source-weight learning loop as a route to trading.**
   MEASURED: with one origin `C = 0.6·R`, so news ∝ R²; clearing 0.40 would need
   **R = 1.16**, impossible at reliability 1.0. Granting every source in every one
   of the 595 clusters its maximum learnable weight, the best achievable score is
   **0.3689** — still under the bar. And at the measured 30.8% hit rate the
   calibrator would **lower** every weight. Fix it for evidence integrity (§5.2
   item 4) and say plainly it is not a path to trading.
3. **Do not build `alpaca_news` or `x_syndication`.** Alpaca at R = 0.80 ceilings
   at 0.384 single-origin against a 0.566 requirement, and its free feed is
   Benzinga-supplied — which already has a spec, so it would most likely raise an
   existing origin's weight rather than add an origin at all. `x_syndication` is a
   ToS question, not a coverage one. If a source is built, the candidates are
   **`nhtsa`** and **`nasdaq_halts`** — the two phantom tier-ones that can fire on
   a TSLA-specific event and reach `C = 1.0` from a single origin — and
   **`robots.txt` and the p90 cadence must be checked before either is built**,
   per the repo's own rule that the check costs one request. **Do not build
   `fred` as tier-one**: at R = 1.00 and C = 1.0 a routine macro print would clear
   the bar and fire a TSLA options trade on a story with no TSLA content.
4. **Do not apply the chart cap to the signal desk before deciding what the desk
   is for** (§3.1.2). And **do not** change `Level.confidence_ceiling` to a ratio
   of the acting threshold: `0.80 × 0.40 = 0.32` is below the bar, which turns L3
   into a silent no-trade level — and L3 is 22 of 32 recorded decisions and 6 of
   13 entries.
5. **Do not build `/api/shadow` on the current `independent_n`.** It would publish
   *"108 observations, 3.7% win rate, floor cleared"* where there are ~2
   independent windows on one contract — manufacturing the exact false edge the
   deflator exists to prevent. Fix the deflator (§5.2 item 6); revisit the panel
   when the deflated count approaches 30, which is weeks of sessions away.
6. **Do not wire `verdict_for` into the buy path.** It returns an English phrase,
   not a number, by design; and nothing has a ready rate (macd_cross: 4 of 30).
   Gating the only desk that trades on an unearned record is a larger risk than
   the wrong string it would replace. Correct the `buy_condition` string instead.
7. **Do not add per-contract rows to the rejection log**, do not add a per-rule
   ran/passed/failed counter, and do not add a per-cycle readings-produced-vs-written
   counter. All three duplicate information two populated tables already hold, and
   all three add write amplification inside the trading loop's SQLite — in a repo
   where history writes already failed silently for 44 cycles on a threading
   defect.
8. **Do not fix R6's floating-point tie-break, do not lower `max_chain_staleness_s`,
   and do not re-price historical fills.** R6's artefact is unreachable at every
   quantity the system can produce; 900 s is the OPRA licence, not a fault, and
   biting there refuses every candidate on every cycle; the fills are a record —
   fix the *label* that describes them (§4.7), not the numbers.
9. **Do not add a `net <= 0` guard to `earned_confidence`.** With `net`
   permanently `None` it is inert, and the number it would change gates nothing at
   the live threshold. If anything is ever coded there the right guard is a
   median-gross-win-vs-friction check, and it belongs with the ledger wiring, not
   before it.
10. **Do not consolidate the nine `30`s.** Hygiene with a small regression risk
    and no return.

---

## 6. What I could not verify

- **Whether `nhtsa` and `nasdaq_halts` permit automated access, and their p90
  cadence.** UNVERIFIED. CLAUDE.md requires the `robots.txt` check *before* a
  source is added, and I made no external request. Both must precede any decision
  to build them.
- **Whether Cboe's notice "prohibits" or "discourages" automated extraction.**
  UNVERIFIED and self-contradictory in the repo: `sources.py:354` says
  *discourages*, `PRD.md:251` says *prohibits* and promises "off by default in any
  published build". CLAUDE.md §8 requires the contradiction to be recorded and
  settled empirically; it has not been. Under "discourages", the operator's
  recorded 2026-09-04 decision plus a 60 s minimum interval and a descriptive user
  agent is compliance.
- **The magnitude of cross-source spot disagreement.** UNVERIFIED. I established
  that 14 of 30 readings are graded cross-source and 18 of 30 on moves under 0.1%,
  but I did not measure the `cboe_delayed` vs `nasdaq_chain` spot disagreement
  distribution, so I cannot say how much of the grading is noise. The band is
  measurable from `chain_summary` in one query and is the first thing §5.2 item 3
  should do.
- **Account equity on the morning of 2026-09-18.** INFERRED (~$822.60 from
  `/api/pnl` by-day realised), not measured — `account_snapshot` holds only this
  process's 169 rows. The measured statement that stands without it: the cap is
  25% of float equity, live float equity is $993.92, and $466 in one contract is
  1.88× the cap at *any* equity this account has been observed to hold.
- **Whether `OPENROUTER_API_KEY` reaches the launchd service.** UNVERIFIED. The
  name is present in `.env`; it is absent from my process environment and I could
  not inspect the service's. `model_call` and `quota_ledger` hold 0 rows. The same
  env-not-reaching-the-service pattern is already documented at `app.py:236` for
  `TBOT_ALLOW_WEBULL`. (Note: the model layer degrades correctly — the loop never
  waits on it — and a working agent layer would make the bot trade *less*, since
  a model may only veto.)
- **`TBOT_ALLOW_MARKETDATA` / `MARKETDATA_API_TOKEN`.** Present in `.env` by name;
  **zero** references anywhere in `src/`. UNVERIFIED whether this was planned and
  not built or removed and not cleaned. Worth one question to the operator rather
  than a change: if it was meant to supply real-time option quotes it speaks
  directly to the measured $3.50/contract staleness cost.
- **The full test suite was not re-run this session.** I ran `ruff` (33 errors, all
  outside `src/` and `tests/`) and individual targeted checks. The suite is
  DOCUMENTED green at `5ebb7d9` with one `xfail`; I did not reproduce that.
- **`market_session` on a trading day.** MEASURED 0 rows, and that is *correct*
  today — today is Saturday, `session_for(2026-09-19)` returns `None`, and the
  writer correctly declines. The calendar half of that writer has therefore never
  run on a day it can write. Check it Monday after 09:30 ET: one row for
  2026-09-21 with `is_early_close = 0` is the whole verification.
- **Whether the exit ladder's shape is right.** DOCUMENTED as unproven by the repo
  itself (0.09 SE excluding two degraded windows; the study refuses to publish).
  I did not re-derive it. The distinction worth preserving: the ladder's *shape*
  is unproven; the decision to exit at all, and to exit on a sellable mark rather
  than the mid, is measured and one-sided.
- **Anything about expectancy.** At 13 round trips, 4 wins, a Wilson lower bound
  of 13.8% against a 19.5% break-even and 3 trading days against a floor of 15,
  no statement about this system's edge is available in either direction.
  Refusing to conclude is the correct outcome, and it is the system's own
  published verdict.
