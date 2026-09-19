# PRD — what can be fixed this weekend, with today's setup

Asked 2026-09-18: *"We'll take three or four days to get the real-time thing
done. Until then let's go with what we're using today. Apart from that, what all
can be fixed — plan for it."* And: *"Don't start implementing. Give me the PRD,
make sure you're 100% sure and you've covered all the edge cases."*

**Nothing in this document needs a subscription, a new credential, or the
Webull entitlement.** Everything runs on today's configuration.

**Nothing here is implemented.** This is the plan. Approve it and the items move
to 🔵 on the status board while they are built, then 🟢 when live and verified.

---

## 0. On "100% sure"

I cannot be, and claiming it would be the most dangerous line in this document.
What each item carries instead: what was **measured**, what was **not**, and what
breaks if it changes. Three claims I made earlier this session were wrong and
were corrected — *sizes end one-lot trading* (false: `quantity = 1` is hardcoded),
*Webull free is fresher* (false: identical 900s), and *the news path scored zero
for its whole life* (false: I read a backfill as a history). A fourth was
corrected while writing this PRD, in §1.3.

Every number below was measured tonight against the running system.

---

## 1. The finding that orders everything else

### 1.1 The trade score, decomposed exactly

    news 15% × flow 95% × chart 105% × data 63% = 9.4%   against a 40% bar

### 1.2 Data quality is 63%, and here is precisely why

`assess_data` (`compute/confidence.py:158`) is
`0.35·freshness + 0.25·greeks + 0.20·two_sided + 0.20·agreement`. On the live
snapshot:

    freshness  0.250 × 0.35 = 0.087    900s against a 1200s ceiling
    greeks     0.690 × 0.25 = 0.172    69% coverage
    two-sided  1.000 × 0.20 = 0.200
    agreement  0.850 × 0.20 = 0.170    the single-source default
                        TOTAL  0.630   ← the dashboard's 63%, to the digit

**What each available fix is worth:**

| fix | data quality | trade score |
|---|---|---|
| fill the greek gap 69% → 100% (Webull, **free**) | 0.708 | 0.106 |
| a second source cross-checking | 0.660 | 0.099 |
| **both** | **0.738** | 0.110 |
| real-time chain (needs OPRA) | 0.892 | 0.134 |
| **everything perfect** | 1.000 | **0.150** |

**Even with everything perfect, the trade score is 0.150 against 0.40.** No
amount of data work reaches the bar. This is why the data items below are
ranked *second*, not first, despite being the easiest.

What the data fixes DO buy is real: they lower the bar news must clear.

    news needed, data at 0.630   →  64%
    news needed, data at 0.738   →  54%

### 1.3 News CAN clear the bar — and there is exactly one route

> **REVISED after the validation sweep.** The first version of this section
> proposed adding Reuters/AP/Bloomberg as the highest-value work. **That was
> wrong**, and the measurement below is why. It is the fifth correction to my own
> work this session and the most consequential: it removes the single most
> expensive item from the weekend plan.

**What the scorer actually does.** `r` is `max(i.reliability)` over the cluster
— the **delivering feed's** prior, not the publisher's. And tier-1 short-circuits
corroboration entirely (`news.py`):

    if any(i.is_tier1 for i in cluster.items):
        c = 1.0

**The recorded history.** 473 clusters stored, **max confidence 0.3340, and not
one has ever reached 0.40.** The news path has never cleared its floor.

**Why — and this is the finding.** The high-reliability feeds are generic wire
firehoses that do not carry Tesla:

    source            items   Tesla-relevant
    pr_newswire         157        0   (0.0%)   basement waterproofing, art prices
    globe_newswire       53        0   (0.0%)
    marketwatch          20        0   (0.0%)
    cnbc                 44        1   (2.3%)
    sec_edgar            40       40   (100%)

Everything that reliably carries Tesla is low-reliability — `bing_news` 0.50,
`electrek` 0.50, `notateslaapp` 0.50. Reclustering the whole live corpus and
scoring every cluster at its own `first_seen` (D=1.0, the most generous instant
it will ever have), **the best non-tier-1 cluster reaches 0.428** against the
0.637 news needs at data 0.63.

**So adding general news outlets cannot work.** More 0.50–0.75 sources produce
more clusters that cannot clear the bar. Dropped from the plan.

**The one route that does work:**

    a Tesla 8-K through sec_edgar
      r = 1.00   (tier-1 prior)
      c = 1.00   (tier-1 short-circuit — no second outlet needed at all)
      d ≈ 0.90   (inside its 90-minute half-life)
              →  confidence ≈ 0.90, against a 0.40 bar

It clears **more than twice over**, and needs no corroboration, because the
filing IS the primary source.

**Why it has never fired:** Tesla files 8-Ks a median of **21 days apart**, and
this bot has been running about two weeks. All 40 `sec_edgar` items in the store
are historical archive pulls with D ≈ 0 — the decay function working correctly on
old filings, not a defect.

**What this means for the weekend.** The expensive news work is cancelled. What
replaces it is cheap: prove the route end to end before it fires for real, and
instrument the path so that when a filing lands we can see what happened. The
bot is already configured to catch it.

---

## 2. The work, ranked by value

Effort is my estimate. **TRADING-PATH** items are read by a risk rule, the
proposer or an exit; **DISPLAY-ONLY** items cannot change what the bot buys.

### A. News — cut from ~12 h to ~6 h by the sweep

| # | item | effort | path |
|---|---|---|---|
| **A1** | **Prove the 8-K route end to end.** Synthesise a *fresh* `sec_edgar` filing through the real `cluster_items` + `score_cluster` + the desk, and assert it reaches ≥0.85 and produces a directional reading. This is the only route that can clear the bar and **it has never once executed** — it must not first run for real on a live filing | 3 h | DISPLAY-ONLY (test) |
| **A2** | ~~Add independent outlets~~ **CANCELLED.** The sweep measured it: high-reliability feeds carry 0 Tesla items, and the best non-tier-1 cluster in the entire corpus reaches 0.428 against a 0.637 need. More general outlets cannot clear the bar | ~~6 h~~ | — |
| **A3** | **Instrument the path** — record per cycle the best cluster's `r`, `c`, `d`, origin count and capping term, so that when a filing lands there is a record of what happened rather than an inference | 3 h | DISPLAY-ONLY |
| **A4** | **`/api/blockers` says `reachable: true` against a ceiling this source list cannot produce.** It computes the ceiling assuming news can reach 1.0 — true *only* for a tier-1 item — so the panel tells you to "wait for a strong enough story" when what it should say is "wait for a filing". Publish the measured ceiling beside the theoretical one | 4 h | DISPLAY-ONLY |

**A4 is new, found by the sweep, and it is the same defect class as "a 200
response is not health":** the panel whose entire job is naming the constraint
is naming the wrong one. It says *"needs a second independent outlet"* because
corroboration is locally the smallest term — but a second outlet on a
0.50-reliability story still cannot clear the bar, and a tier-1 filing needs no
second outlet at all.

### B. Data quality — lowers the news bar from 64% to 54%

| # | item | effort | path |
|---|---|---|---|
| **B1** | **Fill the greek gap from Webull's free tier.** 69% → 100% coverage is worth **+0.078** data quality. The adapter exists, is tested and is wired to nothing; this gives it its first reader, for the ≤20 candidates under consideration | 8 h | TRADING-PATH |
| **B2** | **Restore cross-source agreement.** Worth +0.030. `sources_agreeing` sits at its single-source default because the cross-check partner is not answering. Investigate and repair before adding anything new | 4 h | TRADING-PATH |

### C. Correctness — money and measurement

| # | item | effort | path |
|---|---|---|---|
| **C1** | **Fee model 33% light** — $0.97 charged against $1.45 paid. First read whether the venue reports a per-fill fee we are discarding; only fall back to the inferred constant if it does not. Closes the last $0.48 between your two screens | 3 h | TRADING-PATH |
| **C2** | **26 cancelled orders recorded nowhere.** More than half of all orders placed. Measured from the export, the repricing loop walks the price down — 0.54 → 0.42 in one sequence — and that cost is currently unmeasurable and plausibly exceeds C1 | 4 h | DISPLAY-ONLY |
| **C3** | **A hard staleness ceiling.** `cboe_delayed` has been selected at **75,564s — 21 hours** old. The router scores by quality but has no ceiling | 2 h | TRADING-PATH |
| **C4** | **`chain_poll_seconds: 120` is declared and not honoured** — the chain is fetched every ~61s. Either wire it or delete it; a config key that lies is worse than one that is absent | 1 h | TRADING-PATH |

### D. Observability

| # | item | effort | path |
|---|---|---|---|
| **D1** | `market_session` — zero rows. Fillable from `market_calendar.session_for` as a statement about the **exchange**, never about what the bot did | 2 h | DISPLAY-ONLY |
| **D2** | `source_health` — zero rows, no writer. The ladder computes health every cycle and persists none of it, so no outage is reviewable after the fact | 3 h | DISPLAY-ONLY |

---

## 3. Explicitly NOT doing

* **Lowering the 40% acting threshold.** It would "fix" the symptom by removing
  the gate. Five independent tests put direction at chance; a lower bar buys
  more losing trades, faster.
* **Touching the exits.** They are the only thing earning anything: winners
  +$87.42, losers cut at −$27.30, break-even 23.8% against a 30.8% win rate — a
  **+7 point margin**. Changing them mid-sample also destroys the comparability
  of the 13-trade record.
* **Changing the corroboration formula** to make stories look better
  corroborated than they are. That is inventing evidence.
* **Recovering the msn origins** (§1.3).
* **Anything needing production credentials** — parked for three to four days by
  your own decision.
* **Re-scoring the three inflated lessons on disk.** At n=4 against a floor of
  30, nothing acts on them, and hand-editing a learning record is a separate
  decision with its own risks.

---

## 4. Edge cases

1. **robots.txt before any source.** Three hosts were added on a 200 response
   and two publish a blanket `Disallow`. A2 does not begin until each candidate's
   robots.txt is read and recorded.
2. **Honour a crawl delay by not asking, never by waiting.** A `Crawl-delay: 600`
   honoured with `time.sleep` once stopped the entire loop for ten minutes.
3. **Adding feeds costs ingest budget.** The chain was just capped at 12s inside
   a 15s budget; news must still fit. A2 measures its own cost or it re-creates
   the starvation just fixed.
4. **Never mix sources inside one snapshot.** B1 attaches Webull greeks to
   another vendor's quotes — provenance must travel per field, or the panel will
   report a Webull greek as a Nasdaq one.
5. **Unknown is not zero.** A contract Webull does not answer for keeps
   `greek_coverage` as it was; it must not read as 100%.
6. **The 20-symbol cap.** B1 must chunk. The adapter already does; a caller that
   forgets gets HTTP 417 mid-session.
7. **Two venues in one measurement.** C1 must not charge a Webull fee schedule
   against a simulator fill.
8. **Idempotency.** C2 and D1/D2 write rows every cycle; each needs a
   deterministic natural key or a restart duplicates them.
9. **A cycle never raises.** Every new fetch, writer and lookup is wrapped: a
   failing stage is recorded and the loop continues.
10. **Mid-sample measurement changes.** C1 alters the cost charged to every
    future trade. The 13 existing round trips keep their recorded fees, so the
    old and new samples are not directly comparable — that must be stated
    wherever the two are shown together.
11. **`market_session` is about the exchange, not the bot.** Filling it from the
    calendar is safe only if nothing reads it as evidence of what the bot
    observed.
12. **Trading resumes Monday 09:30 ET.** Anything TRADING-PATH must be merged,
    full-suite green and restarted with time to watch a cycle — see §6.

---

## 5. What each item is worth, honestly

| item | moves the trade score? | what it actually buys |
|---|---|---|
| **A1** | **no — but it protects the only route that can** | proof the 8-K path works before it fires for real |
| A2 | cancelled | — |
| A3 | no | a record of what happened when a filing lands |
| A4 | no | the blockers panel stops naming the wrong constraint |
| B1 | +0.012 | lowers the news bar 64% → ~57% |
| B2 | +0.005 | lowers it further; restores a broken cross-check |
| C1 | no | honest costs; the last $0.48 |
| C2 | no | makes the repricing cost measurable |
| C3 | no | prevents a 21-hour book being traded on |
| C4 | no | removes a config key that lies |
| D1, D2 | no | outages become reviewable |

**Nothing on this list makes the bot trade.** The one thing that can is a Tesla
8-K, and the bot is already configured to catch it — A1 exists to prove that
before it happens rather than after. Everything else is correctness and honesty.
Saying so plainly is the point of this section: a weekend spent on the easy
items is not progress toward trading, and should not be reported as such.

---

## 6. Order, and the stop line

    Sat  A1  prove the 8-K route              3 h   DISPLAY-ONLY (test)
         C4  the lying config key             1 h   TRADING-PATH
         C3  staleness ceiling                2 h   TRADING-PATH
         C1  fee model                        3 h   TRADING-PATH
    Sun  A4  blockers names the right thing   4 h   DISPLAY-ONLY
         B1  greeks from Webull               8 h   TRADING-PATH
         A3  instrument the news path         3 h   DISPLAY-ONLY
    Mon  C2  cancelled orders                 4 h   DISPLAY-ONLY
    (am) D1/D2 writers                        5 h   DISPLAY-ONLY
         B2  cross-source agreement           4 h   TRADING-PATH  (only if
                                                    Sunday's stop line allows)

    A2 cancelled by the sweep: ~6 h returned to the budget.

**STOP LINE: nothing TRADING-PATH ships after Sunday 20:00 ET.** That leaves a
full night before Monday's open, with the service restarted and at least one
cycle watched. Display-only work may continue Monday morning.

Every item: full suite green, `ruff` clean, a regression test named after the
mistake, safe merge, restart, and verified against the running service — the
same procedure as the fourteen commits already landed today.

---

## 7. Success criteria

* A1: the panel and the log name the binding term and the origin count for the
  best cluster, every cycle
* A2: every added host has its robots.txt recorded in the repo before use, and
  the measured origin-count distribution moves
* A3: a synthesised 8-K with four origins scores ≥0.60 through the real scorer
* B1: `greek_coverage` rises above 0.69 on the candidate set, with provenance
  per field, and no Webull value is ever reported as another vendor's
* C1: the dashboard's venue figure and Webull's statement agree to the cent
* C3: no snapshot older than the ceiling can be selected, proven by test
* Nothing in §3 is done
* The 13-trade record is still comparable, or where it is not, the document says
  so

---

## 8. The sweep reported, and it changed this document

13 agents across four dimensions, each finding attacked by two independent
skeptics. Two of its findings materially changed the plan and both are folded in
above rather than appended:

* **§1.3 rewritten.** The sweep measured what I had asserted, and A2 — adding
  Reuters/AP/Bloomberg, the most expensive item on the original plan — is
  **cancelled**. High-reliability feeds carry zero Tesla items; the best
  non-tier-1 cluster in the whole corpus reaches 0.428 against a 0.637 need.
  Roughly six hours returned to the budget, and a wrong priority removed.
* **A4 added.** `/api/blockers` publishes `reachable: true` from a ceiling that
  assumes news can reach 1.0. Nobody had looked at that endpoint.

One of the sweep's own claims was itself too strong and is not reproduced here:
it argued the bar is *arithmetically* unreachable without tier-1. It is not —
`pr_newswire` and `globe_newswire` are enabled at 0.85 and three such origins
would clear it. They simply never carry Tesla. That is a **source-coverage**
fact, not an impossibility, and the distinction matters because coverage can
change while arithmetic cannot.

That makes five corrections to my own work this session. They are listed rather
than smoothed over because the pattern is the point: on this system the
confident claim is the one to check.
