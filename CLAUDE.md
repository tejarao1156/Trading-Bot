# Rules for this repository

Read before changing anything. These are not style preferences. Every one was
paid for by a bug that reached working code, and the test that now guards it is
named after the mistake.

When a request touches an area below, apply the rule without being asked. When a
request conflicts with one, say so before building.

---

## 1. Time and dates

- **The market's date is Eastern, never UTC.** At 21:34 Eastern the UTC date is
  already tomorrow. Using it priced every option one session short, made the
  whole book look 4-8% cheap, and the bot refused every trade as overpriced.
  Use `tbot.compute.timeto.market_date`.
- **Time to expiry is continuous, not whole days.** An option is worth less at
  Monday's close than at Monday's open. Use `years_to_expiry`, which measures to
  the 16:00 Eastern expiration moment.
- **Every timestamp is timezone-aware.** A naive datetime is an error, not a
  default-to-UTC. Guessing a zone is how sessions end up an hour wrong.
- **Holidays and early closes come from the exchange calendar.** Never a
  hard-coded list. July 3 2026 is a full closure, not the half day a casual
  reading assumes, and 2026 has exactly two 13:00 closes.

## 2. Data honesty

- **Unknown is not zero.** Yahoo publishes no bid/ask sizes. Reading that as zero
  made every order unfillable. Absent data gets `None` and a conservative
  assumption that is stated, never an optimistic one that is silent.
- **A 200 response is not health.** Two feeds returned valid XML over a year
  old. Health is content freshness against that feed's own measured cadence.
- **Sparse sources are judged on request success, not content age.** Tesla files
  8-Ks a median of 21 days apart; treating that as staleness killed a working
  tier-one source.
- **Cadence thresholds come from the 90th percentile, not the median.** Using the
  median marked a healthy feed dead during a normal quiet spell.
- **Never mix sources inside one snapshot.** Two providers disagreed on the same
  day's volume by a factor of three.
- **A source that answers is not a source that is usable.** Six minutes into a
  session one provider returned 52 usable quotes out of 1,005 while another
  returned 4,516 out of 4,854. Choose between alternatives by measured quality
  every cycle, never by position in a list. The development fixture was good
  data, so every test passed while the live path was unusable.
- **Missing data must never become invented data.** Return `None` or an explicit
  sentinel that instructs downstream not to estimate.

## 3. The model boundary

- **Models generate hypotheses; code computes results.** No number a language
  model emits is ever treated as a measurement.
- **A model has no field in which to express a price, size, limit or contract.**
  This is enforced structurally by the schemas and by test, not by convention.
- **A parse failure is never a trade.** Unresolvable output produces a REVIEW
  sentinel, never a neutral default. A silent "hold" makes a parser bug
  indistinguishable from a considered decision.
- **Every prompt is public.** Free tiers train on inputs. Redact before sending.
- **The trading loop never waits on a model.** When quota is exhausted the
  deterministic path decides, at a lower confidence ceiling.

## 4. Risk and money

- **Cost gates everything.** A trade whose friction exceeds a tenth of its target
  is rejected before any other consideration. Measured: bid-ask runs $15-46 per
  round trip, and options under $0.25 have a median spread of 100% of mid.
- **Account state is recomputed for every candidate, never once per tick.** Cash
  and the day's friction move as orders fill. A single snapshot let six orders
  through on a budget with room for fewer.
- **A per-position limit says nothing about the portfolio.** Four positions each
  inside the 25% cap together committed 88% of the account.
- **Limit orders only, and round in the direction that fills.** Rounding a buy
  limit to the nearest tick left it a cent short, so orders rested forever while
  the strategy believed it was in the market.
- **The simulator is pessimistic by construction.** Cross the spread, cap at
  displayed size, charge fees the paper venue does not, produce partial fills.
  A kind simulator produces a strategy that dies on contact with a venue.

## 5. Learning integrity

- **Nothing adapts below its sample floor.** Thirty observations minimum, and a
  statistic below it is reported as insufficient, never as a finding.
- **Reflections resolve only after the full outcome window.** Judging early turns
  a lucky first hour into a permanent lesson.
- **Lessons are point-in-time gated.** A backtest may only read what had already
  resolved. Without this, memory leaks the future into every result.
- **Periods when the system was degraded are excluded.** An outage is not a
  market condition.
- **Learning moves part way toward the evidence, not all the way.** One unusual
  month must not erase a prior built over years.
- **Signals fire on a bar's close and fill on the next.** Same-bar fills are the
  most common way a backtest invents an edge.
- **Data provenance travels with every result** and tiers are never blended.
  Modelled prices must never be quoted as recorded ones.

## 6. Failure and resilience

- **No single point of failure.** Every component has a defined degraded mode.
  The capability ladder declares one of five levels each cycle, computed from
  live health rather than asserted.
- **Local disk is the primary store.** Postgres is a mirror. The bot runs
  indefinitely without it.
- **Every write is idempotent** on a deterministic natural key. Restarts and
  retries cannot duplicate.
- **Reconcile with the venue before any new decision** after a restart. The venue
  is authoritative about what exists.
- **Replay is pure.** Rebuilding state from the event log must not re-submit an
  order or call a model.
- **Every network call has a timeout and a per-host breaker.** One slow host
  cannot consume the cycle budget.
- **A cycle never raises.** A failing stage is recorded and the loop continues.

## 7. Interface

- **The dashboard is read-only.** An interface that can act on the bot is a
  second path to trading that bypasses the risk engine. Enforced by test.
- **Stale data is always visibly stale.** A dashboard that looks fine while the
  feed is dead is worse than one that is obviously broken.
- **The bot does not depend on the dashboard.** Separate process; either can die
  alone.

## 8. Honesty

- **Profit is never promised.** The objective is maximum expectancy under strict
  risk caps, measured out of sample.
- **Report what was measured, and say when something was not verified.** If a
  source contradicts itself, record the contradiction and settle it empirically.
- **Refusing to conclude is a valid outcome** and usually the correct one at this
  sample size.
- **Terms of service are respected.** Sources that prohibit automated access are
  disabled by default with the reason stated in code.

---

## Working practice

- Tests first, and every bug gets a regression test named after the mistake.
- Run the code against live data before believing it works. Five real bugs in
  this repository were invisible to review and obvious on the first live run.
- Verify facts against primary sources rather than memory. Recalled figures have
  been wrong twice here, including a published reference table.
- `ruff check` and the full suite pass before anything is called done.

- **Rank only what you can buy.** Filtering for affordability *after* ranking
  put contracts the account could never afford at the top of every list, and the
  engine proposed nothing for a full session while 23 affordable contracts in
  the delta band went unexamined. Apply hard constraints before scoring, never
  after.
- **A component that is built, tested and never called is not a feature.** The
  reflection log had no writer, the calibrator had no caller, and the proposer
  received news clusters as an argument and ignored them. Every one had passing
  tests. Trace the call path from the entry point before believing a subsystem
  is wired in.
- **Upstream and downstream in sync is part of done, not a later check.** Before
  a feature is called finished, name four things: the writer that produces its
  input and the cycle that writer runs on; the reader that consumes its output
  and where that reader is visible; what happens to the value across a restart;
  and, for anything per-venue, whether the consumer knows *which* venue is
  asking. Then guard it with a test named after the mistake.
  `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` is the model:
  it fails the build rather than asking anyone to remember. One day produced
  five instances of the same defect — `refresh_rates` merged with zero callers,
  `venue_status` served and rendered with nothing writing it, restored learning
  loaded but never published to the view, `reconcile()`'s return value
  discarded, GEX provenance computed and read by nobody. All five passed their
  tests. Tests prove a component works; they do not prove anyone calls it.
- **A clean exit is a failure.** A loop that returns without being asked has
  stopped working, and because nothing raised, nothing looks wrong. Supervise
  for silence, not only for exceptions.

- **Check robots.txt before adding a source, not after.** Two hosts this project
  depended on publish a blanket `User-agent: * / Disallow: /`, and a third
  disallows the exact feed path while naming two other crawlers as allowed. All
  three had been added on the strength of a 200 response. A source that answers
  is not a source you are permitted to use, and the check costs one request.
- **A conditional request that returns 304 means unchanged, not empty.** Dropping
  the body on a 304 made every feed's news exist for exactly one cycle and then
  vanish, so a 60-second loop against feeds that update every 30 minutes saw an
  almost empty world. Cache what was parsed and replay it while the source says
  nothing has changed.
- **Honour a crawl delay by not asking, never by waiting.** A robots.txt
  `Crawl-delay: 600` was honoured with `time.sleep`, which stopped the entire
  trading loop for ten minutes: 8 of 22 live cycles took 601 seconds against a
  60-second budget, the dashboard reported the bot as not running, and the
  chain, the news and every decision waited on one blog. Skip the source and
  replay what it last returned.
- **A background thread cannot use the main thread's SQLite connection.** Every
  history write from the trading loop failed silently for 44 cycles, because a
  failing stage is recorded rather than raised. Open with
  `check_same_thread=False` and serialise with a lock.
