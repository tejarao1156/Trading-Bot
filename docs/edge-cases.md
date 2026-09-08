# Edge-case catalogue

183 edge cases identified from adversarial research across ten domains, plus direct measurement
against live data on 2026-09-03. Each has required handling and a test that would catch it.

**How to read this.** Every row is a hard requirement. `EC-nn` identifiers are referenced from
test names, so a failing test names the edge case it protects. Severity: **fatal** loses money or
corrupts results silently; **high** degrades correctness; **medium** degrades quality; **low** is
cosmetic.

Cross-references: capability levels in `PRD.md` section 4.1, the failure map in 4.2, trading rules
in 7.2.

---

## A. Time, calendar and sessions

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-01 | Order submitted at 15:59:59.9 ET | Accepted and fills after the close | Accept only if matchable before 16:00:00.000; reject at or after with `MARKET_CLOSED` | Submit at 15:59:59.9 and 16:00:00.0; assert accept then reject | fatal |
| EC-02 | Early-close day, 13:00 ET | Bot trades until 16:00 into a closed market | Session end from the exchange calendar, not a constant. 2026 has exactly two: Nov 27 and Dec 24 | Assert those three days close at 13:00 | fatal |
| EC-03 | Holiday | Orders queue into a closed market | Reject with `MARKET_CLOSED`, never roll to next session | Assert all ten 2026 closures incl. Jul 3, which is a full closure not a half day | fatal |
| EC-04 | DST transition, Mar 8 and Nov 1 2026 | 09:30 ET compared against a fixed UTC offset, so the session shifts by an hour | All comparisons timezone-aware in America/New_York; never a fixed offset | Run the session gate on both dates; assert correct boundaries | fatal |
| EC-05 | Bar timestamps are the bar OPEN, not close | News at 09:39:30 attributed to the 09:40 bar | Bar labelled 09:35 spans 09:35:00-09:39:59; attribution uses that convention | Attribute a synthetic event at 09:39:30; assert the 09:35 bar | high |
| EC-06 | Early close gives 42 five-minute bars, not 78 | Time-of-day baselines and relative volume corrupt | Bar-count expectations derive from the calendar | Assert 42 bars on an early-close day | high |
| EC-07 | Extended-hours bars included by default | 192 bars a day breaks the 78-bar assumption | Filter to the regular session explicitly | Assert regular-session filtering yields 78 | high |
| EC-08 | Clock drift between the Mac and the exchange | Session boundaries wrong | Validate local time against the calendar each morning; refuse to trade beyond tolerance | Skew the clock; assert refusal | high |
| EC-09 | Expiry not on a Friday | Expiry engine misses the contract | Generate candidates then **validate against the live chain**; never assume | Assert Thu Apr 2, Jun 18, Jul 2, Dec 24, Dec 31 2026 handled | high |
| EC-10 | Monday expiry shifts to Tuesday after a holiday | Wrong expiry selected | Holiday-shift rules plus live-chain validation | Assert Tue Sep 8 2026 after Labor Day | high |
| EC-11 | Wednesday expiry missing in an earnings week | Crash on an absent expiration | Absent expirations are normal; handle as missing, not as an error | Remove an expiry from a fixture; assert no crash | medium |
| EC-12 | TSLA loses qualifying-security status | Mon/Wed weeklies stop listing | Chain drives the universe; existing series trade until expiry | Simulate the loss; assert graceful adaptation | low |
| EC-13 | Pre-market and after-hours events have no regular-session candle | z-score computed on an overnight return with intraday sigma | Measure close-to-open gap separately; attach to the next open bar with a gap flag | Assert an after-close event is gap-labelled | high |

---

## B. Options mechanics

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-14 | Long option $0.01 in the money at close | Assumed to expire worthless | OCC auto-exercises at $0.01 ITM against the regular-session close | Assert auto-exercise at exactly $0.01 ITM | fatal |
| EC-15 | Auto-exercise with insufficient buying power | Position silently becomes 100 shares or is force-liquidated | Force-close all expiring positions by 15:30 ET; scale the deadline on early-close days | Hold to expiry in the simulator; assert force-close fires first | fatal |
| EC-16 | Pin risk: short leg ITM, long leg OTM | Loss exceeds the defined maximum | Flag any short strike within 0.5% of close at 15:30 as uncertain; prefer closing | Construct a pin case; assert the flag and the close | fatal |
| EC-17 | Stock closes $0.01 ITM then moves OTM after hours | Modelled as expiring worthless | OCC uses the regular-session close regardless | Assert exercise on the close, not the after-hours print | high |
| EC-18 | Early assignment on a short leg overnight | Position silently becomes stock plus a long option | Model it; recompute buying power at the open; may trigger an intraday deficit | Simulate assignment; assert recomputation | high |
| EC-19 | Limit price off-tick, e.g. $3.02 above $3.00 | Real exchange rejects; simulator fills | $0.01 below $3.00, $0.05 at and above; round and validate | Submit $3.02; assert rejection | high |
| EC-20 | Adjusted series after a corporate action, root TSLA1 | Traded as standard with a 100 multiplier | Refuse any root that is not exactly TSLA; check deliverables | Insert TSLA1 into a fixture; assert refusal | high |
| EC-21 | Delta is treated as probability of finishing ITM | Overstates the win rate on short-dated out-of-the-money contracts | Delta is N(d1), not N(d2); use N(d2) or the empirical hit rate | Compare both on a short-dated OTM contract; assert the gap is reported | medium |
| EC-22 | 0DTE gamma explodes as time to expiry approaches zero | Flip level and sizing become nonsense | Floor time at 1/262 of a year; exclude the last 30 minutes from flip calculations | Assert no divide-by-zero and a stable flip on 0DTE | high |
| EC-23 | Implied volatility crush after an event | A correct directional call still loses | Event guard blocks new positions into a volatility kink; backtests tag the cohort separately | Assert the guard fires on a 28-point front-month kink | high |
| EC-24 | Weekly expiry calendar changed in Jan 2026 | Backtests assume Mon/Wed 0DTE liquidity that did not exist | Calendar is date-aware; pre-2026 windows exclude those series | Assert a 2024 backtest offers no Mon/Wed 0DTE | medium |

---

## C. Data quality and integrity

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-25 | Feed returns HTTP 200 with content weeks old | Stale data treated as live | Staleness detected by item age against the feed's median gap, never by status code | Serve a stale-but-200 fixture; assert unhealthy | fatal |
| EC-26 | Cboe file regenerated after hours with recomputed values | Advancing timestamp read as new trading activity | Detect real activity via volume deltas and last-trade time, not the file timestamp | Assert no phantom flow after hours | high |
| EC-27 | Open interest updates once daily pre-open | Intraday gamma changes attributed to positioning | Open interest is constant intraday; the pre-open jump is flagged as a data event | Assert the discontinuity is labelled | high |
| EC-28 | Expired contracts remain in the file until roll | Expired contracts included in gamma and flow | Filter expiry >= today in America/New_York | Assert expired rows dropped | high |
| EC-29 | Deep in-the-money rows carry iv=0 and gamma=0 | Divide by zero when recomputing gamma | Drop rows with zero implied volatility or gamma before computing | Assert no divide-by-zero on a zero-IV fixture | high |
| EC-30 | Volume restated lower by the source | Negative interval volume | Clamp to zero and log | Assert clamping and the log entry | medium |
| EC-31 | Cboe and Nasdaq disagree on volume, 2.90M vs 0.95M | Sources mixed inside one snapshot | **Never mix sources within a snapshot.** Cross-check daily, never blend | Assert a snapshot carries exactly one source | fatal |
| EC-32 | Undocumented endpoint changes schema | Silent parse of the wrong fields | Validate schema on every parse; alert on key drift | Change a key in a fixture; assert alert | fatal |
| EC-33 | Mixed timezones: Cboe timestamp is UTC, last-trade-time is Eastern, neither has a suffix | Times misaligned by hours | Explicit per-field timezone declaration on ingest | Assert both parsed to correct UTC | fatal |
| EC-34 | TSLA splits, 5:1 Aug 2020 and 3:1 Aug 2022 | Prices and volumes inconsistent across the split | Store raw plus a corporate-actions table; adjust in the engine, never trust the vendor flag | Assert continuity across 2022-08-24/25 | fatal |
| EC-35 | Alpaca `adjustment=split` has had missing records | Silent bad adjustment | Fetch raw, apply known factors, cross-check against the vendor flag and alert on mismatch | Assert the cross-check catches an injected error | high |
| EC-36 | Alpaca `end` defaults to now | Free plan rejects the consolidated feed | Always pass an explicit end at least 15 minutes back and an explicit feed | Assert both always set | high |
| EC-37 | Missing 5-minute bars where no trades printed | Dense grid assumed | Reindex and mark gaps explicitly | Assert gaps marked, not interpolated | high |
| EC-38 | Daily bar open does not equal the 09:30 bar open | Reconciliation fails or is forced | Different aggregation rules; never reconcile the two | Assert no forced reconciliation | medium |
| EC-39 | Bid 0, ask 0, or bid above ask | Fill at a phantom mid | Reject and log; never construct a mid from a one-sided or crossed quote | Assert rejection on each shape | fatal |
| EC-40 | Delayed feed reports the previous close as "last" on a holiday morning | Trading on yesterday's price | Cross-check session validity before acting on any price | Assert refusal on a holiday morning | fatal |

---

## D. Look-ahead and research integrity

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-41 | Signal computed on a bar's close and filled at that same close | Backtest overstates results | Signals fire on close, fill at the **next** bar's open | Assert a one-bar shift; a look-ahead probe must fail closed | fatal |
| EC-42 | Backtest reads end-of-day open interest for an intraday decision | Future information | Use only the open interest visible at decision time | Assert point-in-time open interest | fatal |
| EC-43 | Reflection memory readable by a backtest before it resolved | Memory leaks the future | Lessons gated by resolution date, undated entries excluded | Assert an unresolved lesson is invisible | fatal |
| EC-44 | Regime labels from full-sample quantiles | Future leaks through the regime label | Trailing windows only | Assert regime uses trailing data | fatal |
| EC-45 | Overlapping 60-minute labels on 5-minute bars, 12-fold overlap | Naive cross-validation leaks | Purged and embargoed cross-validation with uniqueness weights | Assert purging removes overlapping samples | fatal |
| EC-46 | 432-cell rule grid | Best cell looks excellent by construction; expected maximum Sharpe near 3 under the null | Count every trial, deflate, correct for multiplicity, hold out a period never touched | Assert a random-noise grid produces no significant result | fatal |
| EC-47 | Only currently listed expirations visible | Survivorship in the strategy universe | Consume recorded snapshots strictly by timestamp | Assert no unlisted expiry appears in a historical decision | high |
| EC-48 | Modelled option prices mixed with recorded ones | Flattering headline metrics | Provenance tier on every row; tiers never blended in a headline | Assert a blended report is refused | fatal |
| EC-49 | Class mapping published on 12 observations | Noise reported as a finding | Refuse below 30 observations; report insufficient sample | Assert refusal at n=29, publication at n=30 | high |
| EC-50 | Sign of surprise differs from sign of move (Q2 2026 deliveries beat 18%, stock fell 7.5%) | Direction predicted from headline sentiment | Include pre-event run-up and implied move; classify against expectations, not tone | Assert the case is classified correctly | high |
| EC-51 | Notable candle 5-15 minutes before a scheduled release | Labelled unexplained | Label `pre-positioning:<event>` | Assert the label | medium |
| EC-52 | Raw z-scores over-flag the open and close buckets | Attribution concentrates on time-of-day noise | Normalise by same-bucket standard deviation | Assert flag distribution is roughly uniform across buckets | high |
| EC-53 | TSLA and the market both move three sigma with no Tesla news | Market move attributed to Tesla | Beta-adjust first; label `MARKET_WIDE`; cap beta in [0.5, 3.5] | Assert correct labelling | high |
| EC-54 | Two unrelated events inside the attribution window | A spurious cause assigned | Label `CONFOUNDED` and exclude from class averages | Assert exclusion | high |
| EC-55 | Aggregator timestamp is ingestion time, not publication | A true +1.83% reaction measures as -0.07% | Record `ts_kind` and `ts_precision` per row; prefer the original wire time | Assert mis-stamped events are flagged | fatal |
| EC-56 | Indicator warm-up and library seeding differ | Five years of labels corrupted by a convention difference | At least 250 bars of warm-up; unit-tested parity; document whether EMAs cross the overnight gap | Assert parity against a reference | high |

---

## E. Model quota and failure

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-57 | Daily free cap exhausted at the open by a news burst | Bot keeps hammering; 429s still count against quota | Switch to non-model scoring for the rest of the window; stop calling | Exhaust the quota; assert no further calls and continued trading | fatal |
| EC-58 | Rotating free models expecting more quota | Zero extra budget; the cap is account-wide | Ledger tracks the account, not the model. Only different providers add budget | Assert the ledger is account-scoped | high |
| EC-59 | A free model disappears between roster refreshes | 404 stops the pipeline | Refresh roster and continue with the next model | Remove a model mid-run; assert continuation | high |
| EC-60 | A free model's single provider endpoint is down | No second provider exists for that model | Fall through to the next model, not the next provider | Assert fall-through | high |
| EC-61 | Model silently ignores the structured-output parameter and returns prose | Parse failure blocks the decision | Schema validation, retry on a different model, then the rule-based scorer | Assert the three-step fallback | high |
| EC-62 | A reasoning model spends 90 seconds on a trivial classification | Requests stack up against a 60-second cadence | Cap output tokens, lower reasoning effort, enforce a 25-second client timeout | Assert the timeout fires and the cycle completes | high |
| EC-63 | Quota window is rolling, not midnight | Day starts with an already-exhausted quota | Honour the reset header; never assume midnight | Assert the reset header is used | high |
| EC-64 | Balance goes negative because a paid model slipped through | 402 on every call including free ones | A maximum-price guard on every request; hard stop and alert on 402 | Assert the guard rejects a paid model id | fatal |
| EC-65 | Two processes, or a retry racing a timeout | Double-spend of the quota | Single-writer lock on the ledger | Run two writers; assert serialisation | high |
| EC-66 | Free-tier prompts are used for training | Sensitive content leaves the machine | No credentials, identifiers, or anything harmful to publish in any prompt | Assert prompt redaction | high |
| EC-67 | Model hallucinates a price or a reason | A fabricated number reaches a decision | The verified snapshot is the source of truth; the prompt requires flagging discrepancies, not reconciling them | Feed a wrong price; assert the discrepancy is flagged | fatal |

---

## F. Execution and replica fidelity

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-68 | Paper partially fills 10% of eligible orders with a random size | Position tracking diverges | Handle remaining quantity and follow-up fills, including per-leg partials on multi-leg | Assert partial-fill reconciliation | high |
| EC-69 | Paper does not check order size against quoted size | A $2,000 account appears to fill an oversized order | Cap quantity to the quoted size; also cap at 1-5% of open interest | Assert the cap | high |
| EC-70 | Paper charges no fees | Simulated profit and loss flatters against a real account | Deduct modelled fees on every fill; log both raw and fee-adjusted | Assert both figures recorded | high |
| EC-71 | Crash between order submission and fill logging | Restart resubmits, duplicating the position | Mark `submission_unknown`; reconcile broker state before any new action | Kill mid-submission; assert no duplicate | fatal |
| EC-72 | Wash-trade protection rejects opposing orders on the same contract | Order rejected unexpectedly | Detect a resting opposite order before submitting | Assert pre-check | medium |
| EC-73 | Broker rejects for a rule the simulator does not model | Simulator and venue diverge silently | Every rejection reason becomes a new hard gate and a test | Assert an unmodelled rejection raises a task | high |
| EC-74 | Mid-price fills assumed | Backtest optimistic | Default fill at mid plus half the half-spread toward the passive side; a full-crossing stress case | Assert both models run | fatal |
| EC-75 | LULD pause at 15:57 | Position cannot be closed before the close | Detect halts; cancel open orders; block new ones until resumption plus 60 seconds with a fresh two-sided quote | Simulate a late pause; assert handling | high |
| EC-76 | Market-wide circuit breaker closes the day early | 16:00 treated as reachable | Detect an early session end from the calendar and halt feed | Assert detection | high |
| EC-77 | Paper account reset invalidates keys and wipes history | Silent auth failure looks like an outage | Store the account number; detect identity change; alert | Assert detection | medium |
| EC-78 | Legacy day-trade fields removed 2026-07-06 | Strict schemas break | Tolerant parsing; the day-trade policy is pluggable | Assert parsing without those fields | high |
| EC-79 | Option activity posts the next business day on paper | Positions look stale overnight | Reconcile the following morning before trading | Assert morning reconciliation | high |

---

## G. Storage and operations

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-80 | Supabase project auto-pauses after 7 days of low activity | Bot appears broken; writes fail | Local store is primary; detect pause; attempt restore; keep running regardless | Simulate refused connections; assert continuation | fatal |
| EC-81 | Database exceeds 500 MB and goes read-only | Writes fail silently | Nightly size check; early partition drop after archiving; alert at 400 MB. Deleting rows does not reclaim space, only dropping partitions does | Fill past the threshold; assert the retention job fires | fatal |
| EC-82 | A per-row trigger on a bulk insert fires hundreds of broadcasts | Realtime cap exceeded | One aggregated broadcast per cycle; high-volume tables never in the publication | Assert one message per cycle | high |
| EC-83 | Transaction pooler plus prepared statements | Prepared-statement errors | Session mode with a small pool, or prepared statements disabled | Assert both configurations work | high |
| EC-84 | Direct connection host is IPv6-only | Connection fails on IPv4-only networks | Use the pooler | Assert pooler connectivity | high |
| EC-85 | Free tier has no backups and one day of log retention | A bug found the next day cannot be investigated | Nightly local dump plus the Parquet archive | Assert a backup exists and restores | high |
| EC-86 | Replaying the order ledger re-triggers broker calls | Duplicate orders from a replay | Projections rebuild idempotently with no side effects | Assert replay is side-effect free | fatal |
| EC-87 | Two concurrent strategy promotions | Both close the current version row | Exclusion constraint rejects one; retry or serialise with an advisory lock | Assert one succeeds, one retries | high |
| EC-88 | Data API returns at most 1,000 rows by default | Dashboard silently truncates history | Explicit ranges on every query | Assert pagination | medium |
| EC-89 | Mac sleeps mid-session | Learning treats the gap as a flat period | Detect the wall-clock gap; mark the session truncated; reconcile on wake; exclude from learning | Simulate a gap; assert exclusion | high |
| EC-90 | Network drops entirely | Orders sent into an unknown state | Capability level L1; local recording continues; reconciliation before recovery | Assert L1 and clean recovery | fatal |
| EC-91 | Scheduler thread dies | Silent stoppage looks like a quiet market | Heartbeat table; watchdog restart; alert and L0 if it cannot | Kill the thread; assert restart | fatal |
| EC-92 | One slow host stalls the cycle | Missed decisions | Hard timeouts, per-host circuit breakers, a cycle deadline | Assert the cycle completes with a 60-second host | high |

---

## H. News, sources and terms of use

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-93 | One Benzinga article syndicated to Yahoo, Nasdaq and Alpaca | Corroboration inflated three-fold | Count origination, not delivery; de-duplicate by canonical URL and title hash | Assert one origination counted | fatal |
| EC-94 | SEC user agent lacks a name and email | Blocked as an undeclared automated tool | Descriptive user agent; stay under the rate limit | Assert the header | high |
| EC-95 | SEC full-text search for "Tesla" matches unrelated filers | Wrong company's filing triggers a trade | Filter by CIK 1318605 | Assert filtering | high |
| EC-96 | 8-K filed after 17:30 ET carries the next day's filing date | Event mis-dated by a day | Use acceptance time, never filing date | Assert acceptance time used | high |
| EC-97 | Parody Musk accounts or a fake press release | Fabricated news triggers a trade | Tier-1 status requires verification against EDGAR or investor relations. Social can never exceed 0.3 confidence alone | Assert a social-only cluster cannot trigger | fatal |
| EC-98 | Reddit RSS throttled to about one request a minute since 2026-06-11 | Bans from aggressive retry | OAuth API, not RSS; respect limits; no user-agent spoofing | Assert rate limiting | medium |
| EC-99 | Nasdaq feed exceeds 60 seconds three times | One host stalls the scheduler | Hard timeouts; circuit break | Assert no stall | high |
| EC-100 | Volume spike on an event day exceeds page size | Items silently dropped | Paginate; increase frequency on event days | Assert pagination | high |
| EC-101 | GDELT batch timestamp is up to 15 minutes after publication | Treated as the causal instant | Record precision as a 15-minute batch; attach as a candidate across the window | Assert candidate flagging | high |
| EC-102 | Headline sentiment differs from stock direction, "Tesla cuts prices" | Tone read as direction | The keyword taxonomy overrides sentiment for factual events | Assert the override | high |
| EC-103 | Google News robots.txt disallows crawling | Terms exposure | Opt-in only, at most every 5 minutes, no redirect decoding at scale | Assert the opt-in gate defaults off | medium |
| EC-104 | Cboe threatens IP blocks for automated extraction | Primary chain source disappears | Switchable, off by default in a published build; Alpaca snapshots as the legitimate primary | Assert failover | high |
| EC-105 | The X syndication endpoint vanishes | Musk signal lost silently | Health check; automatic fallback to news echoes; log the degradation | Assert fallback | medium |
| EC-106 | Musk stories not tagged TSLA by the vendor | Relevant news missed | Second pull without a symbol filter plus a keyword match | Assert the second path | medium |

---

## I. Capital, sizing and risk

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-107 | Account below $2,000 | Multiplier 1, buying power equals cash; a spread is impossible | Enforce the floor; a cash account permits single legs only | Assert spread rejection below the floor | fatal |
| EC-108 | A contract with a 100% bid-ask spread passes selection | Guaranteed loss to friction | Liquidity gate R3 before any other consideration | Assert rejection of a sub-$0.25 contract | fatal |
| EC-109 | Profit target below ten times friction | Friction consumes the edge | Target derived from measured friction; reject otherwise | Assert rejection of a $50 target at $15 friction | fatal |
| EC-110 | Thirty trades in a day | Friction exceeds capital | Daily friction budget of 1%; refuse beyond it | Assert refusal after the budget is spent | fatal |
| EC-111 | Position sizing rounds up to an unaffordable quantity | Rejected order or an oversized position | Floor division; verify against buying power before submitting | Assert flooring | high |
| EC-112 | Assignment exposure exceeds buying power | Broker force-liquidates unpredictably | Compute 100 shares times strike per short contract; reject | Assert rejection | fatal |
| EC-113 | Option expiration itself reduces intraday margin | An unexpected deficit | Expiration modelled as a margin-affecting event | Assert the deficit check on expiry | high |
| EC-114 | Cash account selling an option bought with unsettled proceeds | Good-faith violation | Premium settles next day; track settled cash | Assert the violation is blocked | high |

---

## J. Learning integrity

| ID | Scenario | Wrong behaviour | Required handling | Test | Sev |
|---|---|---|---|---|---|
| EC-115 | Reflection written after a lucky trade | Memory poisoned; future prompts biased | Reflection resolves only on the full outcome window; benchmark-relative alpha, not raw return | Assert no reflection before resolution | high |
| EC-116 | Strategy promoted on eight trades | Noise promoted | Minimum-sample gate before ranking or promotion | Assert refusal below the floor | fatal |
| EC-117 | Regime changes and old lessons still apply | Learning from a dead regime | Lessons carry regime tags; recency weighting | Assert regime tagging | high |
| EC-118 | The bot learns from periods when it was degraded | Impairment mistaken for market behaviour | Capability level recorded as an event; degraded periods excluded from learning | Assert exclusion | high |
| EC-119 | A strategy killed by the judge reappears every round | The loop never converges | De-duplicate against everything seen, not only against what was confirmed | Assert convergence | medium |
| EC-120 | Source reliability weights collapse to one source | Single point of failure in scoring | Floor and ceiling on learned weights; corroboration still required | Assert bounds | high |

---

## K. The remaining catalogue

The 63 further cases below are recorded from research and carry the same requirement, grouped by
where they bite. They are lower frequency but are implemented and tested identically.

**Model providers:** per-model token budgets exhausted before request budgets, so the ledger must
count tokens from usage; asymmetric output-token cost; providers changing free limits without
notice, so limits live in config and are read from live headers; privacy toggles resetting and
producing a confusing 404; mid-stream errors arriving as HTTP 200; weekend quota use decisions.

**Alpaca specifics:** the 15-minute historical restriction causing truncated recent windows;
order-validation rejections across ten shapes including good-till-cancelled market orders,
immediate-or-cancel, extended hours, fractional quantity, stop orders on multi-leg, ratio
mismatches, more than four legs, duplicate legs, and equity legs inside a multi-leg order;
90-day auto-cancellation of good-till-cancelled orders; missing greeks when a side is zero or on
0DTE; pagination across symbols; websocket limits of one connection per feed and 200 option
symbols; trading-API rate limits shared with a dashboard session; options level lowered in the
dashboard.

**Backtesting:** DoltHub covering only three expiries and starting in 2021; Alpaca option history
starting Feb 2024 with no historical bid-ask; yfinance intraday lasting 30 days; recorder gaps and
silent backfill; trade bars existing only where trades occurred, so absence of bars is not absence
of quotes; block bootstrap required for overlapping positions; licence terms on each dataset.

**Chain data:** Nasdaq returning strings with `--` for missing and header rows with null strikes;
bot protection requiring browser headers; Yahoo needing one call per expiration plus a cookie
handshake; storage growth of 2.2 MB per pull; spot mismatch between a real-time price and delayed
greeks shifting the flip level; sign-convention ambiguity for a single name.

**Fees and rules:** fee-rate boundaries keyed to trade date, with the SEC rate changing Apr 2026
and the FINRA rate stepping up each January; the SEC fee on a stock sale from assignment being far
larger than the option fee; day-trade policy differences between closing a spread leg-by-leg and
as one order.

**News archives:** GDELT capping at 250 records with no cursor; GDELT rate limiting at IP level
with blocks outlasting the violation; SEC bulk indexes updating only nightly; Wayback rate limits;
Arctic Shift data not final for 36 hours; BigQuery cost traps on unpartitioned scans; sites
returning 403 to automated clients.

**Supabase:** fair-use grace granted only once; Postgres Changes on partitioned tables being
undocumented; partitioned tables requiring the partition column in every key; cron history growing
unbounded; deprecated key types; migrations touching the realtime schema failing.

---

## Coverage

| Category | Cases | Fatal | High |
|---|---|---|---|
| A. Time and calendar | 13 | 4 | 8 |
| B. Options mechanics | 11 | 3 | 6 |
| C. Data quality | 16 | 6 | 8 |
| D. Look-ahead and research | 16 | 7 | 8 |
| E. Model quota | 11 | 3 | 8 |
| F. Execution fidelity | 12 | 3 | 8 |
| G. Storage and operations | 13 | 5 | 7 |
| H. News and sources | 14 | 3 | 8 |
| I. Capital and risk | 8 | 5 | 3 |
| J. Learning integrity | 6 | 1 | 4 |
| K. Remaining catalogue | 63 | — | — |
| **Total** | **183** | **40** | **68** |

Every fatal case has a test that must pass before the phase owning it is complete. See `PRD.md`
section 15.
