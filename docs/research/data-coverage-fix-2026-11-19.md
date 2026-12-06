# Data coverage fix: why the bot lacks option data, and what to build tonight (N23)

Read-only research. Written 19 Nov 2026, about 14:40 ET. Log data read to 14:11 ET.
No request was sent to Webull or any vendor. No test, no ruff, no bot run. No `.env` read.
Only this file was written. Scratch scripts are in the session scratchpad and are not kept (method in section 9).

The operator's words (as given in the brief; the plan's N23 row dates them 14:09:52 ET, the brief says about 13:40 ET;
the integrator copies the exact words and time from the transcript before they go into CLAUDE.md):
"Can you add this to the plan, that need to be go today evening, post market close? And do enough research on this, how do we fix this?"
"This" is read as: the bot does not get enough option data all day.

---

## 0. Answer in short

| # | Finding | Basis |
|---|---|---|
| 1 | The vendor times out many option requests (16.9% today, 9.7% on 18 Nov). **Our own pause rule turns that into outages.** 3 timeouts in a row in send order open a 30 s pause. That happened 43 times in 279 reads (15.4%). | log, section 2 |
| 2 | 35 of the 44 refused reads (hot coverage under 90%) had a pause open. The pause stopped the retries. In 14 reads it stopped the read after 13 requests with 0 retries. | log, section 2.3 |
| 3 | 24 of the 28 held-contract reads that the exit stage needed were **skipped because of that pause**. The 4 that went out all answered in 214 to 809 ms. | log, section 4.2 |
| 4 | **Best fix tonight: raise the pause threshold for a run of timeouts from 3 to 8** (a 429 and a 5xx keep their rules). In the model, pauses fall from about 15% to under 2% of reads, refused reads from about 15% to 3 to 7%, skipped held reads from 24 to about 0 to 3. In a total outage it costs the same as today (about 8 requests an hour). | model, section 3 and 4.1 |
| 5 | **Second fix: let the held-contract read go through a timeout-only pause** (it is one request for one symbol; a 429 still blocks it). | section 4.2 |
| 6 | **Third fix (warm band): ask the priority class only for contracts that are not known to be too expensive.** Today the priority class is 215 symbols; about 107 of them can be bought under the $1,000 cap. No new request. Model: priority p90 age from about 435 s to about 255 s alone, about 195 s with the pause rule. 4/2 (N5) alone gives about 375 s. | section 4.5 and 4.6 |
| 7 | Longer read timeout: **do not**. It helps only if many timeouts are slow answers. It hurts if they are stuck requests. Nobody knows which. | section 4.3 |
| 8 | A hedged request (a duplicate after 2 s) could be the largest win in the model (refused reads under 2%), but it rests on one unproven assumption. **Friday, after N4's data.** | section 4.3 |
| 9 | Smaller batches may fail less (3.6% at about 8 symbols against 15.8% at 20, z about 9). One observation. **Measure first.** | section 4.4 |
| 10 | A second feed fixes what we cannot (the vendor's stalls). It fixes none of our own faults. **No decision before Friday's data.** | section 4.8 |

Tonight's package (section 5): P1 pause threshold, P2 held read through a timeout pause, P3 affordable-only priority class,
P4 richer N4 timing line, plus N5 (4/2) and N22 as already planned. P1 and P2 need the operator's word (section 6).

---

## 1. The brief's numbers, re-checked

| Item | Brief | Re-measured | Note |
|---|---|---|---|
| Option read timeouts 09:30-13:59 | 876 | **995** (1,040 to 14:11) | 995 say `read timeout=3.0`. The brief's 876 is older than 13:59. |
| Chain reads refused 09:30-13:59 | 42 of 268 | 42 of 268 (44 of 279 to 14:11) | matches |
| Pauses | about 19% of minutes | **42 openings in 268 reads (15.7%)**; 43 in 279 (15.4%) | 19% is the 13:14 figure (38 of 200 minutes). By hour: 10h 16, 11h 13, 12h 10, 13h 3, 14h 1. |
| Cause of every pause | 3 timeouts in a row | 43 of 43. Cooldowns: 41 x 30 s, 1 x 8 s, 1 x 60 s. None from a 429 or a 5xx. | |
| Held reads skipped | 23 | **24** of 28 needed (to 14:08) | 4 went out; all answered |
| Reads with no warm request | 39 of 193 | 55 of 235 **shipped** reads (23%). The 44 refused reads never reach the warm pass. Warm was asked in 180 of 279 reads (65%). | |
| Priority p90 age, median | 488 s | **434 s** over 235 lines (09:30-14:11). Per hour: 305, 547, 605, 486, 310, 424 s. Reads at or under 300 s: 18%. | 488 is a narrower window |
| Option requests per read | about 24 | 22.1 mean (p50 23, range 9 to 30) | about 9% of the 240 cap |
| Failure rate of option requests | about 10% | **16.9%** (1,040 of 6,154). 18 Nov: 9.7% (873 of 9,035). | |
| Rate-limit (429) lines | 0 | 0. No Webull 5xx. One `BrokenPipe` at 01:12. | |

Source for the table: `logs/tbot.err.log` lines 1754669 to 1775781 (today), read with `LC_ALL=C grep -a`, parsed in scratch.

### Today against 18 Nov, by hour (same code, same settings)

| Hour | 18 Nov timeouts | 18 Nov pauses | 19 Nov timeouts | 19 Nov pauses | 19 Nov refused reads |
|---|---|---|---|---|---|
| 09 (from 09:30) | 5.5% | 0 | 10.1% | 0 | 0 |
| 10 | 11.8% | 3 | 21.2% | 16 | 15 |
| 11 | 7.3% | 4 | 19.6% | 13 | 14 |
| 12 | 13.3% | 7 | 18.4% | 10 | 11 |
| 13 | 12.6% | 3 | 12.0% | 3 | 2 |
| 14 (to 14:11) | 8.3% (full hour) | 3 | 18.4% | 1 | 2 |
| Session | **9.7%** | 23 (6.1% of 380 reads) | **16.9%** | 43 (15.4% of 279 reads) | 44 (15.8%) |

The timeout rate rose 1.7 times. Pauses rose 2.5 times. Refused reads rose 2.5 times. The pause rule makes a rise in timeouts worse than linear.

---

## 2. How the failures behave

### 2.1 Facts from the log

| # | Fact | Number | Meaning |
|---|---|---|---|
| E1 | Failures per read are spread wider than chance | mean 3.73, variance 5.37 (a binomial at this rate gives about 3.1); lag-1 correlation between minutes 0.10, lag-2 0.18 | Some clustering inside a minute. Little across minutes. |
| E2 | Failures logged in the same second | up to 6 | **An artifact.** The reader counts outcomes in send order. One slow ticket holds the settle loop. Later failures are then logged in one burst. It does not show that 6 requests failed together. |
| E3 | Read time against failures | 0 failures: 6.5 s for 21.8 requests (3.2 to 9.1 s). Each failure adds about 0.7 s. 10 failures: 13.8 s. | A clean read is already 6.5 s. |
| E4 | Lost hot batches (sent, never answered) per read | 0: 72%, 1: 12%, 2: 5.4%, 3 to 7: 10.4%. Mean 0.74. | One batch is 20 of about 305 symbols (6.6%). A read needs 2 lost batches to fall under the 90% floor. |
| E5 | Coverage of the 44 refused reads | 87% or more: 15; 80% or more: 20; 70% or more: 25; under 50%: 6 | A floor of 85% would have shipped 15 more reads. Not recommended (section 4.9). |
| E6 | A batch lost in one read is not lost again in the next | 10 pairs of reads with a lost batch each: overlap 0.00. P(symbol missing next read given missing now) = 0.00. Lost batches fall on every block index from 1 to 14. | No "poison" symbol. No block that always fails. Skipping symbols would not help. |
| E7 | Batch size | **Last hot batch (1 to 19 symbols, about 8 on average): 8 failures in 224 requests (3.6%). 20-symbol batches: 793 in 5,004 (15.8%).** Reads with no pause only. | z about 9. Cause not proven (section 4.4). |
| E8 | Bars requests (same host, same SDK, one symbol) | 280 of 280 answered. 10 took over 3 s (3.6%). Max 4.6 s. | The stall is specific to option snapshots. |
| E9 | Bars time against chain failures in the same minute | correlation 0.06 | Not a host-wide stall. |
| E10 | Held watch (one symbol, one request at a time) | 654 ticks, 2 first-failures logged | Selection bias: the watch is silent after any failure. Not a clean rate. |
| E11 | Pauses by what they stopped | see 2.3 | |

### 2.2 In time and in send order (question 1)

The log does not record send order. What the data allows:

| Question | Answer |
|---|---|
| Are timeouts independent per request? | **No, but mostly.** An independent model at the same 16.9% rate gives about 10% pauses and 9% refused reads. The log has 15.4% and 15.8%. About two thirds of the pauses follow from the 3-in-a-row rule alone. About one third is clustering. |
| Do they cluster across minutes? | Weakly (lag-1 correlation 0.10). The read after a pause read had 4.4 failures; after a normal read 3.6. It was refused in 10% of cases against 17%. No lasting bad stretch follows a pause. |
| Do they cluster inside a read? | Yes. 21% of reads have 6 or more failures. A fit with 15% "bad reads" (35% failure) and 85% good reads (14%) matches the variance. A fit with 3 s stall episodes matches about as well (section 3). |
| What does send order change? | R4 counts outcomes in ticket order. The 3rd settled failure in a row opens the pause. A success anywhere in ticket order resets the count. So 6 failures that are spread between successes never open it. The pause needs 3 failed **neighbours** in ticket order. |

### 2.3 What each pause cost today (09:30-14:11, 43 pauses)

| Group | Reads | Requests (mean) | Retries (mean) | Failures (mean) | Hot answered |
|---|---|---|---|---|---|
| Refused. The pause **cut the dispatch** (9 to 15 of about 22 requests sent) | 14 | 13.0 | **0.0** | 3.6 | 49% |
| Refused. All symbols dispatched. A pause opened late. | 21 | 18.3 | 2.6 | 4.4 | 79% |
| Shipped although a pause opened | 8 | 22.8 | 3.1 | 5.5 | 100% |
| Refused, no pause | 9 | 19.8 | 4.1 | 5.7 | 81% |
| Shipped, no pause | 227 | 23.0 | 2.7 | 3.5 | 100% |

So 35 of the 44 refusals had a pause. The pause is not always the cause (in the 21, the failures came first). It always removes the retries that would have recovered the loss.

---

## 3. The model (what it is and is not)

A model of `_ask_parallel` and the reader's breaker, not a measurement.

| Part | Choice |
|---|---|
| Dispatcher | 6 lanes. 16 hot batches (15 of 20, 1 of 5), then 6 warm batches (cap 6, retries included). Retries after all fresh batches, up to 2 per batch, only after a timeout. Budget 10 s from the read start, pre-steps 1.3 s. |
| Breaker | Counts outcomes in ticket order. Opens at 3 consecutive failures. Count survives across reads. One more failure re-opens at once (half open). Ladder 30, 60, 120 s. A success resets. |
| Request time | Success: log-normal, median 0.8 s. Failure: 3.0 s. |
| Failure models | A: independent per request. B: each read is "bad" (probability pi, failure p_bad) or "good" (p). C: 3 s stall episodes (0.8 a minute) that kill 60% of requests in flight. |
| Fit targets (today) | failures per read 3.73 (variance 5.37), pauses 15.4%, refused 15.8%, retries per read 2.63, requests per read 22.1, lost batches 0.74, warm asked 65%, read time 9.8 s |

| Model | Fit | Failures/read | Variance | Pauses | Refused | Lost/read | Retries | Requests |
|---|---|---|---|---|---|---|---|---|
| Today (log) | | 3.73 | 5.37 | 15.4% | 15.8% | 0.74 | 2.63 | 22.1 |
| A independent, p 0.17 | none | 3.9 | 3.7 | 10.4% | 8.2% | 0.48 | 2.8 | 23.2 |
| **B1** pi 0.15, p 0.14, p_bad 0.35 | best | 3.75 | 5.4 | 14.0% | 14.8% | 0.81 | 2.5 | 22.2 |
| **B2** pi 0.10, p 0.14, p_bad 0.50 | good | 3.65 | 5.7 | 15.5% | 17.9% | 0.97 | 2.3 | 21.7 |
| **C1** stalls 0.8/min, 3 s, kill 0.6, p0 0.13 | good | 3.41 | 4.6 | 15.4% | 14.5% | 0.81 | 2.1 | 21.9 |

Limits, said plainly:

1. Three different failure models fit today. They do not predict the same fix result. I show all three. The truth may sit outside them.
2. Not fitted, and checked: reads with 0 failures (log 8.6%, B1 5.7%), with 6 or more (log 21%, B1 20%), with 8 or more (log 7.2%, B1 7.0%). The fit is fair.
3. At 18 Nov's lower rate (8.5%) the model gives 2.8% pauses; the log gave 6.1%. The model **under-states** pauses at low rates.
4. The model has no vendor reaction to our load. If the vendor slows when we send more, every "more requests" result is too good.
5. Time to settle: 0-failure reads take 6.5 s. The model gives about 6 s. Reads with failures are a little short (8.9 against 9.8 s).

---

## 4. The eight questions

### 4.1 The breaker rule

**What R4's rule does today** (`webull_quotes.py:2362-2436`, threshold at line 2422):

1. The dispatcher settles outcomes in ticket (send) order. `_record_failure` adds 1 to `_failures`.
2. At 3, or at once for a 429, it opens the shared breaker. 30 s for a run of timeouts, 900 s for anything else.
3. `_ask_parallel` stops sending as soon as the breaker is open (`webull_chain.py:2849`, `2910`). `snapshot_attempt` also sends nothing while it is open (`webull_quotes.py:2652`).
4. `_failures` stays at 3 or more after the cooldown. The next failure re-opens at once.
5. A success anywhere in ticket order sets `_failures` to 0.

**What a change would be.** One new constant, `TRANSIENT_BREAKER_THRESHOLD`. In `_record_failure` the line becomes:
`threshold = TRANSIENT_BREAKER_THRESHOLD if only_timeouts else BREAKER_THRESHOLD`, then `if rate_limited or self._failures >= threshold`.
`only_timeouts` is already computed there (a run with no 5xx, 401 or unclassified failure). Send-order counting, "counting stops once the breaker opens", the 429 rule, the straddle hold, the cut-off, the ladder and item 13 stay as they are.
The only difference: a run of timeouts and connection errors needs 8 failures in a row, in ticket order, instead of 3.

**Model results (4,000 reads each; "refused" = hot coverage under 90%).**

| Rule | Model | Pause reads | Refused | Lost batches/read | Held-read skip | Requests/read | Read time |
|---|---|---|---|---|---|---|---|
| Today (3) | B1 / B2 / C1 | 12.5 / 13.0 / 15.3% | 13.0 / 14.1 / 15.4% | 0.69 / 0.77 / 0.88 | 14.5 / 15.2 / 17.5% | 22.6 / 22.3 / 21.7 | 9.1 / 9.0 / 8.7 s |
| 5 in a row | B1 / B2 / C1 | 1.4 / 3.6 / 5.3% | 3.8 / 8.7 / 7.4% | 0.23 / 0.44 / 0.43 | 1.6 / 4.3 / 6.5% | 23.9 / 23.7 / 23.2 | 9.7 / 9.5 / 9.2 s |
| **8 in a row** | B1 / B2 / C1 | **0.0 / 0.4 / 1.4%** | **2.9 / 7.8 / 4.5%** | 0.18 / 0.35 / 0.27 | **0.0 / 0.4 / 1.7%** | 24.1 / 24.1 / 23.9 | 9.7 / 9.7 / 9.5 s |
| Never pause on timeouts | B1 / B2 / C1 | 0 / 0 / 0% | 2.9 / 7.4 / 3.9% | 0.18 / 0.33 / 0.22 | 0 / 0 / 0% | 24.1 / 24.2 / 24.1 | 9.7 / 9.7 / 9.5 s |
| Never pause, stop this read after 8 in a row | same | 0% | 2.9 / 7.4 / 3.8% | same | 0% | 24.1 | 9.5 s |
| Independent model A (for reference) | today / 8 | 10.4 / 0.0% | 8.2 / 0.3% | 0.48 / 0.09 | 11.6 / 0.0% | 23.2 / 24.3 | 9.4 / 9.9 s |

Threshold sweep (flat from 6 up): 4: pause 5 to 10%; 5: 1.5 to 7%; 6: 0.4 to 3.8%; 7: 0.1 to 2.4%; **8: 0.1 to 1.4%**; 10: 0 to 0.3%.
I choose 8 because the lane width is 6. A threshold of 7 or more needs more than one full wave of requests to fail together. 8 leaves two failures of margin.

**What it would have changed today (model range, 279 reads):** pauses 43 to 0-4; refused reads 44 to about 9-19 (B1, B2, C1; the independent model says 1); lost batches per read 0.74 to 0.18-0.35; held reads skipped 24 to 0-3; warm asked in more reads (+4 to +8 points); requests per read +1.5 to +2.4; read time +0.6 to +0.8 s.

**Dose-response (use it to read Friday, because Friday's timeout rate will differ).** Model B1 scaled to a given failure rate:

| Request failure rate | Today's rule: pauses / refused / held skipped | Threshold 8: pauses / refused / held skipped |
|---|---|---|
| 8.5% | 2.8 / 2.1 / 3.0% | 0.0 / 0.1 / 0.0% |
| 11.6% | 5.2 / 4.9 / 6.1% | 0.0 / 0.8 / 0.0% |
| 16.6% (today) | 13.2 / 12.8 / 15.0% | 0.0 / 3.5 / 0.0% |
| 21.5% | 23.8 / 27.9 / 29.6% | 0.6 / 10.2 / 0.7% |
| 26.0% | 32.1 / 44.7 / 46.1% | 1.5 / 15.0 / 1.9% |

**Risk: asking a struggling host harder.** The cost of the rule in a bad hour (model):

| Host state | Today (3) requests/hour | Threshold 8 | Never pause |
|---|---|---|---|
| Total outage (every request times out) | 7 | 8 | 270 |
| 80% fail | 22 | 21 | 334 |
| 60% fail | 74 | 291 | 386 |
| Normal day (17% fail) | about 1,320 | about 1,450 | about 1,450 |

At 8 the outage cost is the same as today. At 60% failure it is about 4 more requests a minute. The cap is 240 a minute. The 1 Oct lesson (three timeouts then 900 s of darkness) is already solved by the 30 s ladder. This change does not touch that.
A 429 still opens at once for 900 s. Item 13 still stops the sending on a 429. A 5xx or any non-timeout failure keeps the threshold of 3.
**New risks:** (a) in a real outage the first read sends 12 requests, not 6; (b) the reads are about 0.7 s longer, so a few more reads pass the engine's 15 s ingest line (22 reads did today; news is skipped then); (c) not locked to paper in code, like R4; a prod profile would run 8.

### 4.2 The held-contract read (question 2)

**Today.** `HeldReader._read` calls `reader.held_hold_reason()` (`webull_held_read.py`). That method (`webull_quotes.py:2882-2903`) returns a reason when the **shared** breaker is open or the watch breaker is open. A timeout pause opens the shared breaker. So the read is skipped in exactly the cycles that need it (the chain read has just failed, so the lot's quote is old).

| Number (today) | Value |
|---|---|
| Cycles where a held lot had no quote fresher than 30 s | 28 |
| Held read skipped because the breaker was open | **24** (10:07 to 14:01; 5 to 29 s of cooldown left each time) |
| Held read sent | 4 (10:05, 10:55, 11:37, 14:07). Latency 809, 420, 422, 214 ms. All 4 answered. |

**The proposal.** Keep the 429 and the non-timeout rules. Let the held read go when the shared breaker is open **only because of timeouts and connection errors**. Its own watch breaker still applies: 3 held timeouts in a row pause it for 30 s, then 60 s, and so on. A held timeout counts on the watch breaker only, never on the shared one (as now, `_record_watch_failure`).

How: add `self._open_transient` (False by default). Set it where `_open_until` is set in `_record_failure` (True only when `not rate_limited and only_timeouts`). Clear it in `_record_success`. In `held_hold_reason`: `if self._breaker_open() and not self._open_transient: return reason`. An unknown cause stays blocked ("unknown is not zero"). The existing test `test_the_exit_read_asked_a_host_whose_breaker_was_open` sets `_open_until` by hand and still passes.

**What it would have saved today.** Up to 24 reads. Expected answered:

| Assumption about a one-symbol request during a pause | Answered | Of 24 |
|---|---|---|
| Fails like a chain request in a bad read (35% to 50%) | 50 to 65% | 12 to 16 |
| Fails like the small batch (about 3.6%, section 2.1 E7) or like the bars step (0%) | about 97% | about 23 |
| Evidence: 4 of 4 sent reads answered (not during a pause) | | weak |

A second attempt in the same cycle (one retry) would raise 50% to 75% and cost up to 5 more seconds in the exit stage. Not recommended tonight.

**With P1 in place** the shared breaker is open for timeouts in only 0 to 2% of reads. So P2 then saves 0 to 3 reads a day. P2 still matters in a real outage and for N16 (the Sell button's exit-first read uses the same gate). P1 gives most of the benefit.

**Risk.** One blocking request (up to 2 s connect + 3 s read) inside the exit stage, only when the shared breaker is open for timeouts. Bounded by the watch breaker. A held 429 or 5xx still goes through `_record_failure` and opens the shared breaker for 900 s, as today. No new order path.

### 4.3 Timeout and hedging (question 3)

**What the log shows about time.** Per-request times are not logged. Known: success time about 1.3 s per wave of 6 (E3); a failure is cut at 3.0 s; none of the 1,040 session failures says `read timeout=2.0` (13 do, all before the open). The bars step shows 3.6% of answered requests take 3 to 4.6 s. The held-watch shows a decaying tail of successful ticks (17% over 2 s, 6.6% over 3 s, 1.7% over 4 s, 0.3% over 5 s; each tick is two requests). It cannot show what happens after 3 s, because a request is cut there.

**Longer read timeout (model; "slow" = share of today's timeouts that would answer between 3 s and T with an exponential tail of 1 s).**

| Timeout | Share slow | Refused | Lost/read | Warm batches answered/read | Read time | Failures |
|---|---|---|---|---|---|---|
| 3 s (today, B1) | | 15.1% | 0.78 | 3.8 | 8.9 s | 16.7% |
| 4 s | 0% | 15.6% | 0.85 | 3.2 | 10.1 s | 16.8% |
| 4 s | 30% | 9.8% | 0.55 | 3.7 | 10.1 s | 13.6% |
| 4 s | 60% | 4.4% | 0.25 | 4.3 | 10.2 s | 10.4% |
| 5 s | 0% | 19.4% | 1.02 | 2.9 | 11.1 s | 16.5% |
| 5 s | 30% | 10.3% | 0.59 | 3.5 | 11.1 s | 12.4% |
| 5 s | 60% | 2.8% | 0.20 | 4.1 | 10.9 s | 8.1% |
| **Threshold 8 alone (3 s)** | | **3.4%** | 0.20 | 4.2 | 9.7 s | 17.0% |

B2 and C1 give the same shape. Threshold 8 beats a longer timeout unless 60% or more of the timeouts are slow answers. If none are slow, a longer timeout makes things worse (refused 15% to 19%, read +2 s, warm starved).
**Recommendation: do not change the timeout.** The unknown share ("slow") can be measured. Friday experiment (needs the operator's word): give **retries only** a 5 s read timeout for one session. The count of retries that answer between 3 and 5 s is the slow share. Cost: a failing retry holds a lane 2 s longer. Not tonight.

**Hedged request** (send a duplicate of a request still pending after h seconds; keep the first answer). Model, duplicates drawn independently:

| Rule | Model | Refused | Requests/read | Read time | Warm asked |
|---|---|---|---|---|---|
| Today | B1 / B2 / C1 | 15.1 / 16.1 / 17.2% | 22.3 / 21.9 / 21.5 | 8.9 / 8.8 / 8.6 s | 76 / 77 / 76% |
| Threshold 8 + hedge at 2.0 s | B1 / B2 / C1 | 0.0 / 1.1 / 0.7% | 22.4 + 4.7 | 8.7 / 8.7 / 8.5 s | 97 / 93 / 95% |
| Threshold 8, hedge at 2.0 s, duplicates share the lanes (5 primary + hedge) | B1 / B2 / C1 | 0.1 / 2.0 / 1.6% | 22.2 + 4.7 | 9.3 / 9.2 / 9.1 s | 94 / 91 / 94% |

Cost: about 4.7 extra requests a read (+21%), about 27 a minute against the cap of 240. Read time does not rise.
**The assumption that decides it:** a duplicate sent 2 s later is served independently of the stuck original. The log fits "independent within a bad read" (E6: no repeat in the next read). It does not prove it for a duplicate of the same batch. The N4 per-request line (with the attempt number) gives the proof: the failure rate of **retries** against fresh requests. If retries fail at about the same rate as fresh requests, hedging works. If retries fail far more often, it does not.
Other cost: a hedge puts up to 12 requests in flight. The vendor may slow with more in flight (E3: 6 lanes give about 3 times the speed of 1, not 6). Needs the operator's word (request volume and concurrency, CLAUDE.md R4 risk).
**Recommendation: Friday**, after N4's data. Not tonight: it edits `_ask_parallel`, which N4 also edits.

### 4.4 Batch size and concurrency (question 4)

| Evidence | Value | Reading |
|---|---|---|
| Small batches fail less | 3.6% (8 of 224) at about 8 symbols; 15.8% (793 of 5,004) at 20 | A constant-per-request model predicts 35 failures in 224. Seen: 8. A per-symbol model (0.86% a symbol) predicts 15.6. Seen: 8. |
| Not a position effect | Lost blocks fall on indices 1 to 14 evenly. Block 15 (the small last one) is the only one not hit. | weak support |
| Not a persistent symbol | overlap 0.00 | |
| Concurrency | 17 Nov (1 in flight): about 10.6% timeouts. 18 Nov (6 in flight): 9.7%. 19 Nov (6): 16.9%. | The 1 to 6 change did not raise the rate. The rise on 19 Nov has another cause. |
| Speed | 6 lanes give about 3 times the speed of 1 (6.5 s for 21.8 requests; serial was 0.65 s a request). | Sub-linear. Some limit exists. |

Model with size-scaled failure (B-type only):

| Rule | Model | Refused | Requests/read | Read time |
|---|---|---|---|---|
| 20 symbols, threshold 8 | B1 / B2 / C1 | 3.4 / 6.7 / 5.8% | 24.1 | 9.7 s |
| 15 symbols (21 hot requests), threshold 8 | B1 / B2 / C1 | 1.0 / 4.6 / 3.8% | 30.7 | 9.8 s |
| **10 symbols (31 hot requests), threshold 8** | B1 / B2 / C1 | **0.3 / 3.8 / 5.1%** | 43.7 | 10.3 s |
| 20 symbols, 4 lanes, threshold 8 | B1 / B2 / C1 | 8.7 / 10.1 / 8.6% | 22.7 | 10.6 s |
| 20 symbols, 8 lanes, threshold 8 | B1 / B2 / C1 | 2.6 / 5.2 / 4.0% | 24.5 | 9.3 s |

If the stall is per request (model C), smaller batches do not help and cost twice the requests.
`SYMBOLS_PER_REQUEST` is one constant. But `WARM_REQUESTS_PER_CYCLE` (6 batches) and `WARM_PRIORITY_BATCHES` count batches, so they must double with it, or the warm band halves. `_ask`'s signature is pinned by a test.
**Recommendation: do not change batch size or lanes tonight.** The evidence is one small sample. N4 must log, for every request: **batch size `n`, in-flight count at send, phase (probe, hot, warm), attempt number (0, 1, 2), send offset, end offset, outcome kind, and ticket**. The last hot batch already varies from 1 to 19 symbols each read, which gives about 280 small requests a day. That is enough to see a size effect on Friday. Also log **the outcomes of a read as one string in send order** (for example `ooottoooftoo`, o = answer, t = timeout, e = other, - = not sent). That answers "how clustered in send order" directly.

### 4.5 Warm-band coverage (question 5)

**What limits it today.**

| Cause | Today |
|---|---|
| A refused read never asks warm (`webull_chain.py:2055-2084`, return before the warm ask) | 44 of 279 reads |
| The hot band uses the 10 s budget, so `budget_left() <= 0` stops the warm ask | 55 of 235 shipped reads (23%) |
| Warm batches fail | 84% of symbols answered (17,940 of 21,420) |
| A failed warm batch is marked asked and goes to the back | 1 failure = one full rotation lost for 20 symbols |
| `request_cap=warm_cap` (6) counts retries, and 6 fresh batches use all 6 | no warm retry is possible |
| Priority class | 213 symbols (203 to 222). 3 batches = 60 symbols a read. |

**Model of the priority window** (trace-driven: today's 279 reads and their warm answers; the log's p90 age is "vendor stamp"; the model reads about 75 s lower than the log in the baseline, so add 75 s for "log-equivalent"):

| Scenario | p90 age median (model) | Log-equivalent | Reads with p90 at or under 300 s | Rest class held |
|---|---|---|---|---|
| Today, 3/3, window 215 (check; log: 434 s, 18%) | 360 s | **435 s** | 40% | 68% |
| 4/2 (N5), window 215 | 300 s | 375 s | 57% | 48% |
| 5/1, window 215 | 240 s | 315 s | 70% | 24% |
| Pause rule (82% of reads ask warm), 3/3 | 300 s | 375 s | 58% | 83% |
| Pause rule + 4/2 | 240 s | 315 s | 78% | 60% |
| **3/3, window 107 (affordable only)** | 180 s | **255 s** | 74% | 68% |
| **4/2, window 107** | 180 s | 255 s | 81% | 48% |
| **Pause rule + 3/3, window 107** | 120 s | **195 s** | 90% | 83% |
| Pause rule + 4/2, window 107 | 120 s | 195 s | 94% | 60% |
| Pause rule + 4/2, window 64 (spread under 10%, ask under $12.50) | 60 s | 135 s | 99% | 60% |
| 12 warm requests a read (8/4), two waves, pause rule | 120 s | 195 s | 97% | 90% |
| Warm asked in every read, 4/2 | 180 s | 255 s | 95% | 72% |
| A failed batch keeps its place (not marked asked), 4/2, window 215 | 240 s | 315 s | 68% | 48% |

Reading:

1. **4/2 alone will not reach 300 s.** The model says about 375 s in log terms. N5's own brief said 265 to 480 s.
2. **Shrinking the priority class does more than any split.** It adds no request. It follows CLAUDE.md "rank only what you can buy": a hard constraint is applied before ranking.
3. The pause rule helps warm too, because refused reads stop skipping the warm pass.
4. More warm batches (Q5, 12 a read) clear 300 s with margin, but they need time. The warm pass starts after the hot pass, near the 10 s budget. A second wave of 6 adds about 1.3 s to a read. Reads are 9 to 12 s now. The engine's ingest line is 15 s, and 22 reads passed it today. **Do not do Q5 tonight.** Measure 4/2 and P3 on Friday (the plan's default for Q5).

**P3: the affordable-only priority class.**

| Item | Value |
|---|---|
| Window symbols per read (dte 22-90, delta 0.08-0.65, quoted) | 198 (log: 209 to 222) |
| With ask at or under $10 (the long_term cap is $1,000 a contract) | 91 (46%) |
| With ask at or under $12.50 (25% margin) | **107 (54%)** |
| Pass long_term's own gate (spread at most 3.75% of ask, ask at most $10) | 4.5 |
| Distinct window symbols today / ever at or under $12.50 | 247 / 152 |

Rule: a symbol leaves the priority class (goes to the rest class) only when its **last cached answer** (not older than the 900 s cache limit) had an ask above `priority_max_ask`. A symbol with no cached answer stays in. Unknown is not excluded. The cap comes from `long_term_max_cost_per_contract / 100 x 1.25`, given by `app.py` (the builder may not read config).
Where `_priority_symbols` is (`webull_chain.py:3017`): one more test per row against `self._warm_cache[sym].quote.ask`. `SelectionBand` (`:1179`) gets one optional field `priority_max_ask`.
It changes the **order** of warm requests only. It adds no request. The hot band, the 90% floor and R9 are not touched. The rest class still rotates (a contract that was dear a few minutes ago is re-checked within about 12 reads).

### 4.6 Fewer symbols (question 6)

Today (book of 19 Nov, 235 session reads, a proxy for R6 + delta + cost cap, config values read from CLAUDE.md and `config.py`):

| Measure | Value |
|---|---|
| Hot symbols asked per read | about 305 (299 rows in the book), 16 batches |
| Warm symbols asked per read | 120 of about 940 (priority 213, rest about 725) |
| Book rows per read (hot + recorded warm) | 609 |
| **Usable per read** (passes the short-term gate: spread under the $3.00 ceiling, ask under $15, delta 0.08-0.65; or the long_term gate) | **12.1 (2.0%)**. In the hot band 7.6 of 299. In the warm band 4.5 of 271. |
| Hot rows that pass the short-term gate by DTE | 0 to 1 day: 17%; 2 to 5: 0.5%; 6 to 10: 0.2%; 11 to 21: 0% |
| Distinct usable symbols all day | 130 of 817 (16%). Hot band: 88 of 401. |
| A tier of "usable in any of the last 10 reads" | 32 symbols; it holds 88% of the current usable set. Last 20 reads: 44 symbols, 92%. |

So about 2% of what we ask can be bought. A "decision tier" asked every read (about 3 batches) with the rest on a slower rotation would cut the must-have requests from 16 to about 3-5 and so most of the exposure to timeouts.
**Not tonight.** Reasons: (a) it redefines the hot band and the 90% floor; (b) the book would have rows of different ages in every read (needs N22's fetched/carried flag first); (c) the learning loop, the Strategy Lab and the shadow what-if rows read the wide book; (d) the cost-gate test must be given to the builder by `app.py` (the builder may not import risk code); (e) the gate depends on live config. A design for next week. P3 is the cheap version of the same idea.

### 4.7 Spreading the requests across the minute (question 7)

Today all requests leave in a burst of 10 to 12 s at the start of a 60 s cycle. The loop then idles about 45 s. The held-watch already runs in that gap: `WebullChainBuilder.refresh(purpose="held")` shares the request window by a reservation (`watch_share`, `WATCH_NOISE_RESERVE`). The code even says "only 'held' exists ... so the entry-ask refresh of the design note cannot be reached by accident".

| Option | What it is | Model effect | Effort | Risk |
|---|---|---|---|---|
| S1 warm refresh in the watch tick | `refresh(purpose="warm")`: one warm batch per 5 s tick, one request at a time, same window reservation, no new thread | warm asked every read with 8/4: p90 about 60 s (log-equivalent 135 s) | Medium to high: new purpose in `webull_chain.py`, a lock on `_warm_cache`, `_warm_received_at`, `_warm_last_asked`, the watch gate relaxed (it is silent after any failure), a change to the watch worker | Concurrency between the watch and the cycle. The watch does not send during the chain's window today, which is the mutual exclusion this relies on. Needs its own test list. |
| S2 a background thread in the builder | continuous refresh | same | High | Breaks R4's "one owner of the limiter" and the pool guard test (`tests/test_r17_same_day_nothing_held.py`: one `_pool` class, no new thread). |

Gain: serial single requests (no extra concurrency), so no stall interplay with the cycle.
**Recommendation: design next week**, after N22 and after Friday's numbers for P1 to P3. It is the long-term answer for warm freshness.

### 4.8 A second feed (Q9)

From the 17 Nov research (not re-read for price; prices age in 3 months): Massive (Polygon) Options Advanced about $199 a month (whole chain in 2 calls, WebSocket 1,000 contracts a connection); Alpaca Algo Trader Plus about $99 (1 call up to 1,000 a page, WebSocket 1,000 quotes). No provider has an independent latency report.

| What a second feed would fix | What it would not fix |
|---|---|
| The vendor's option-snapshot stalls (16.9% of requests today). No request-and-wait path with a push stream. | Our pause rule, our warm rotation, our carried copies (N22). All are ours. |
| A Webull outage or throttle on one key | Execution. Orders stay on Webull. |
| The 300-requests-a-minute ceiling and the 20-symbol request cap (chain in 2 calls) | Choice by quality: CLAUDE.md says choose between sources by measured quality every cycle and never blend. `chain_router.py` has that path. A new source is still a new module in the money path. |
| A different failure mode: a second view of a quote that Webull froze | The 27 Sep operator decision (Webull only) must be revisited. |

Not tonight: it needs a purchase (his word), a build, review and a month of measurement.
**Decision rule for Friday** (use measured numbers, not the model): if, with P1 to P3 in, the pause rate is under 3% of reads but the refused rate is still over 8%, or the request failure rate is over 15%, the loss is the vendor's. Then hedging (Friday) and the trial are the two options. Webull support reply (the 17 Nov and 19 Nov web reports ask for it) should arrive first. Also ask Webull whether the "100 symbols a request" on his Premium page applies to option snapshots. The public page says 20.

### 4.9 Other levers seen (not asked, noted)

| Lever | Number | Why not tonight |
|---|---|---|
| Hot coverage floor 90% to 85% (or 80%) | 15 (or 20) of 44 refused reads would have shipped | A policy dial on the money path. The old reason ("the missing rows are not a random sample") is not supported by E6 (loss is uniform across blocks). Needs the operator's word and N22 first. |
| Carry the lost block from the last read, flagged `carried` | same reads | needs N22 |
| Keep a failed warm batch at the front of the queue | +8 to +10 points of reads at or under 300 s | a dead contract would hold the front; needs a per-symbol retry limit |
| Retries sent first, before the last fresh batches | not modelled | changes the hot band order |

---

## 5. Recommended package for tonight

Order matters for reading Friday: data first, then behaviour.

| # | Item | Group | Files | Needs the operator's word | Model effect (not a promise) |
|---|---|---|---|---|---|
| P0 | **N4** (wall, timing line) and **N5** (4/2), **N22** (carried flag): already planned | G-chain | `webull_chain.py`, `option_book.py` | no (N5: his fallback) | N5 alone: about 375 s |
| P4 | N4's timing line gets six more fields and a send-order string | G-chain | `webull_chain.py` | no | data only |
| P1 | **Transient breaker threshold 3 to 8** | G-chain | `webull_quotes.py`, `tests/conftest.py` (one new fixture) | **yes** | refused 15% to 3-7%; pauses to under 2% |
| P2 | **Held read through a timeout-only pause** | G-chain | `webull_quotes.py` | **yes** | skipped held reads 24 to 0-3 (with P1) |
| P3 | **Affordable-only priority class** | G-chain + G-loop | `webull_chain.py`; `app.py` (the one `band=` hunk) | no (tell him) | p90 about 435 s to about 255 s alone; about 195 s with P1 |
| P5 | `app.py` comment at line 11092 ("3 of the 6 ... the rest 3" becomes 4 and 2) | G-loop | `app.py` (comment only) | no | none |
| P6 | CLAUDE.md entry and boot lines | integrator | `CLAUDE.md`, `webull_quotes.py` | no | none |

Build order inside G-chain: P4 (with N4), P0, P1, P2, P3. Each is small. P1 + P2 are about 60 lines of code and 14 tests. P3 is about 40 lines and 5 tests. P4 is about 30 lines on top of N4.
G-loop's share is one hunk and one comment. Nothing else in `app.py` changes.

### 5.1 P1: transient breaker threshold

| Item | Detail |
|---|---|
| Code | New `TRANSIENT_BREAKER_THRESHOLD = 8` in `webull_quotes.py` (next to `BREAKER_THRESHOLD`, line 419), with a docstring (the 19 Nov numbers, the sweep, "8 is above the lane width 6"), and in `__all__`. In `_record_failure` (line 2422): `threshold = TRANSIENT_BREAKER_THRESHOLD if only_timeouts else BREAKER_THRESHOLD`. Read the module global at call time, so a test can set it. The watch breaker (`_record_watch_failure`) and the bars breaker keep `BREAKER_THRESHOLD`. |
| Old tests | Nine files assume 3 timeouts open the breaker (`test_the_open_time_breaker*.py`, `test_the_breaker_survives_sleep_and_dns.py`, `test_webull_quotes_concurrency.py`, `test_held_read_quotes.py`, `test_held_watch_data_plane.py`, `test_webull_reader_primary_chain_support.py`, `test_the_quote_reader_leaked_its_key_and_redialled_a_dead_host.py`). Do not edit them. Add an autouse fixture in `tests/conftest.py` that sets `TRANSIENT_BREAKER_THRESHOLD` to `BREAKER_THRESHOLD`, unless a test asks for `real_transient_threshold`. This is the pattern R4 used for `CHAIN_CONCURRENCY` (`real_chain_concurrency`). `conftest.py` has no owner in the group table. **Give it to G-chain for this item and tell the other groups.** |
| Tests, named after the mistake | `test_three_timeouts_in_a_row_paused_the_chain_for_a_working_venue` (6 lanes, tickets ok, t, t, t, ok: no pause; the 43 pauses of 19 Nov)<br>`test_a_whole_wave_of_six_stalled_requests_opened_the_breaker` (6 timeouts in ticket order stay shut; the 7th and 8th open; also a cross-constant test: the threshold is above `CHAIN_CONCURRENCY`)<br>`test_a_429_waited_for_the_raised_threshold` (a 429 opens at once, 900 s)<br>`test_a_5xx_in_a_run_of_timeouts_took_the_eight_failure_threshold` (2 timeouts then a 5xx opens at 3, full cooldown)<br>`test_the_raised_threshold_counted_in_arrival_order` (R4's rule: `t, ok, t, t` in ticket order is 1, 0, 1, 2; arrival order must not matter)<br>`test_a_persistent_outage_cost_more_than_the_old_rule_allowed` (a total outage over 4 hours: at most the old rule's requests plus 6 per hour)<br>`test_the_half_open_probe_still_reopened_at_once` (after an opening, one more failure re-opens)<br>`test_a_timeout_pause_cut_the_chain_read_after_thirteen_requests` (through the real builder: 3 failures in a row no longer stop the dispatch, and the retries go) |
| CLAUDE.md | See 5.5. Do **not** edit the R4 entry's sentence "opens on the same third failure in a row". Add a dated amendment bullet and one pointer sentence ("Amended 19 Nov 2026, N23 entry below"). `tests/test_r4_claude_md_entry.py` reads the whole text from the R4 entry to "## 3. The model boundary". Re-run it. Do not write the string "15:25". |
| Boot line | One INFO line at reader construction: `webull quotes: breaker: timeouts and connection errors open it after N in a row (other failures: 3, a 429: at once)`. In `WebullQuotes.__init__` or `from_env`. Not in `app.py`. |
| Risk | Section 4.1. Not locked to paper. A prod profile or a real-money venue's credentials would run 8. |
| Rollback | Set `TRANSIENT_BREAKER_THRESHOLD` back to 3 and restart. No settings row, no `TBOT_*` variable. Or the revert branch the integrator prepares for the 19 Nov merge. |

### 5.2 P2: held read through a timeout-only pause

| Item | Detail |
|---|---|
| Code | `webull_quotes.py`: `self._open_transient = False` in `__init__` (near line 2084). In `_record_failure`, every place `_open_until` is set (lines 2421 straddle, 2423-2427 opening): set it to `kind in _TRANSIENT_KINDS and only_timeouts and not rate_limited` (call it `transient_open`). In `_record_success` (line 2459): set False. In `held_hold_reason` (line 2882): `if self._breaker_open(): if not self._open_transient: return ...` and fall through to the watch breaker test. Log once per pause: `webull quotes: held read sent during a timeout-only pause (Ns left)`. |
| Tests | `test_a_timeout_pause_blocked_the_exit_read` (24 of 28 on 19 Nov)<br>`test_a_429_pause_blocked_the_exit_read` (a 429 pause still blocks)<br>`test_a_5xx_pause_blocked_the_exit_read`<br>`test_an_unknown_cause_pause_blocked_the_exit_read` (the default False)<br>`test_an_exit_read_that_timed_out_in_a_pause_counted_on_the_shared_breaker` (it must count on the watch breaker only; `_failures` unchanged)<br>`test_the_exit_read_in_a_pause_asked_again_after_three_timeouts` (the watch breaker stops it after 3, ladder 30 s)<br>`test_a_held_429_in_a_timeout_pause_opened_the_shared_breaker_for_900s` |
| Existing tests to read | `tests/test_held_read_quotes.py` (`test_the_exit_read_asked_a_host_whose_breaker_was_open` stays valid), `tests/test_held_read_config.py`, `tests/test_held_read_reader.py` |
| CLAUDE.md | The HELD-WATCH-ACT entry (section 4) says "`held_hold_reason`, which holds only for an open shared breaker or the watch path's own transient breaker". Add an amendment: "from 19 Nov 2026 a shared breaker opened by timeouts and connection errors alone does not hold it". |
| Risk | Section 4.2. One blocking call up to 5 s in the exit stage, only in a timeout pause. Bounded by the watch breaker. |
| Rollback | Remove the `not self._open_transient` test; or the revert branch. |
| Link | N16 (Sell button, exit-first read) uses the same gate. P2 serves it. |

### 5.3 P3: affordable-only priority class

| Item | Detail |
|---|---|
| Code | `SelectionBand` (`webull_chain.py:1179`): `priority_max_ask: float | None = None`. It is valid only with the window (all four or none stays; the new field is optional). `_priority_symbols` (line 3017): after the delta test, skip a symbol when `self._warm_cache.get(sym)` exists, was received within `WARM_MAX_AGE_S`, and its `quote.ask` is above `priority_max_ask`. Unknown (no cached answer) stays in. Log the count in the existing `warm priority` line? **No**: that line is read by the monitor and a test. Put `prio_dear` in `last_cycle_stats` and in the new `snapshot timing` line only. |
| `app.py` | In the one `band=SelectionBand(...)` hunk (about line 11099), add `"priority_max_ask": float(config["long_term_max_cost_per_contract"]) / 100.0 * 1.25` inside the same conditional that adds the window (`long_term_enabled is True`). Update the comment above it. |
| Tests | `test_the_priority_class_spent_its_batches_on_contracts_nobody_could_afford` (a window of 200 symbols, 90 known dear: the first 60 asked are not dear)<br>`test_an_unseen_contract_was_dropped_from_the_priority_class_as_too_dear` (unknown stays in)<br>`test_a_dear_contract_stayed_out_of_every_batch_for_ever` (a contract dear 14 minutes ago and cheaper now is asked by the rest class within the rotation; once its cached row is older than 900 s it is back in the window)<br>`test_a_window_with_no_cap_ordered_the_warm_tier_as_before` (no `priority_max_ask`: byte for byte the 9b order)<br>`test_the_cost_cap_was_read_from_the_wrong_key` (the `app.py` hunk reads `long_term_max_cost_per_contract`) |
| CLAUDE.md | Items 9b/13 entry: add a dated amendment (the numbers of 4.5). |
| Risk | Order only. A contract that was dear at the last look and is now cheap waits up to one rest rotation (about 12 reads, 12 minutes). No new request. Prod pins `long_term_enabled` off, so prod passes no window. Not locked to paper in code. |
| Rollback | Remove the one key from the `app.py` hunk. |

### 5.4 P4: more fields in N4's timing line

N4's brief (`docs/audit/research/chain-read-deadline-and-warm-split-2026-11-19.md` section 3.2) records `sent, started, ended, seen, outcome, retry, batch, n`. Add:

| Field | Why |
|---|---|
| `inflight_at_send` | tests "more in flight, more timeouts" (4.4) |
| `phase` (probe, hot, warm) | warm and hot may differ |
| `attempt` (0, 1, 2) | the retry failure rate decides hedging (4.3) |
| `n` (already) | tests the size effect (4.4) |
| `outcomes` string for the read, in ticket order | send-order clustering (2.2) |
| `max_run`, the longest run of failures in ticket order | what the breaker sees |
| `breaker`: `none`, `opened at ticket k`, `already open` | what stopped the read |
| `prio_dear` (P3) | P3's effect |

Test: `test_the_send_order_of_outcomes_was_not_logged`, `test_the_snapshot_timing_line_had_no_batch_size_or_in_flight_count`. The two existing lines keep their exact text (the monitor reads them).

### 5.5 CLAUDE.md text (draft for the integrator)

Add one bullet at the end of section 2, after the "Webull chain, 18 Nov 2026" entry and before "## 3". Draft:

> - **Webull breaker and held read, 19 Nov 2026 (N23); not locked to paper in code.** The operator's words, [copy from the transcript, time from the transcript]: "Can you add this to the plan, that need to be go today evening, post market close? And do enough research on this, how do we fix this?" Read as: build the fixes the research (`docs/research/data-coverage-fix-2026-11-19.md`) recommends. **The two breaker changes need his separate word** (R4: a breaker or cap change needs it); [his word and time, or "not given: not built"]. **The measurement** (19 Nov 09:30-14:11): 16.9% of option requests timed out (18 Nov: 9.7%); 43 pauses of 30 s in 279 reads, every one from 3 timeouts in a row in send order; 35 of 44 refused reads had a pause; 24 of 28 needed held reads were skipped by it. **What changes.** (1) `TRANSIENT_BREAKER_THRESHOLD` 8: a run made only of timeouts and connection errors opens the shared breaker at the 8th failure in a row in send order. Anything else keeps 3. A 429 opens it at once for 900 s. Item 13 still stops the sending on a 429. (2) `held_hold_reason` lets the exit stage's held read go while the shared breaker is open for timeouts alone; its own breaker still stops it after 3 held timeouts; a held 429 or 5xx still opens the shared breaker. (3) `SelectionBand.priority_max_ask`: the warm priority class leaves out a contract whose last cached ask is above the cap. **Risks:** a real outage costs 12 requests in the first read (not 6); at 60% failure about 4 more requests a minute; reads are about 0.7 s longer; a prod profile would run all of it. **Not claimed:** that data will be there all day. The figures for what it would have changed are a model fitted to one day (three failure models, refused reads 3 to 7%, not 15%); Friday's log is the measurement. **Rollback:** `TRANSIENT_BREAKER_THRESHOLD` 3 and the `held_hold_reason` condition removed, or the prepared revert branch, then restart; remove the `priority_max_ask` key from the `app.py` hunk. No settings row.

Pointer sentences to add (do not rewrite pinned sentences): in the R4 entry after the breaker rule paragraph: "Amended 19 Nov 2026: the threshold for a run of timeouts is 8, see the N23 entry." In the HELD-WATCH-ACT entry after the `held_hold_reason` sentence: "Amended 19 Nov 2026: see N23."
Also change the docstring text in `webull_quotes.py` for `BREAKER_THRESHOLD`, `TIMEOUT_COOLDOWN_BASE_S` and the `_ask_parallel` "Retry" paragraph where they say "3 in a row".

---

## 6. What needs the operator's explicit word

| # | Question (draft) | Default | Why it needs a word |
|---|---|---|---|
| W1 | "A run of timeouts opens a 30 s pause after 3 in a row. That happened 43 times today and cut 14 reads short. Raise it to 8 in a row? A 429 keeps its 900 s pause. A real outage costs the same as now." | yes | breaker change (R4) |
| W2 | "The exit stage's one-contract read is skipped during a timeout pause (24 times today). Let it go through a timeout-only pause? A 429 still blocks it." | yes | breaker behaviour on the exit path |
| W3 | "The warm priority list holds 215 contracts and half cost more than the $1,000 cap. Drop the dear ones from the priority list (they stay in the slower list)?" | yes | order only; tell him |
| W4 (Friday) | Hedged requests (+5 requests a read, up to 12 in flight) | ask after the data | request volume and concurrency |
| W5 (Friday) | Retries with a 5 s timeout for one session (to measure slow answers) | ask after the data | cycle time |
| W6 (Friday) | Hot floor 90% to 85% | no | policy on the money path; N22 first |
| W7 | Q9: a one-month second feed | no | purchase, build, review |

---

## 7. What only Friday can measure

| What | How | Model range (to compare, not to tune to) | Pass guide |
|---|---|---|---|
| Pauses | `grep "consecutive timeouts"` per hour; N4's `breaker` field | 0 to 1.4% of reads | under 3% |
| Refused reads | `grep "hot coverage"` | 3 to 7% at today's failure rate; 0.1 to 3.5% at 8.5% | compare at the same failure rate (dose-response table 4.1) |
| Request failure rate | N4's per-request line | not predicted | note it: Friday's vendor may differ from today's |
| Retry failure rate against fresh | N4 `attempt` | model fit implies about the fresh rate within a bad read | if it is far higher, hedging will not work |
| Failure by batch size | N4 `n` (last hot batch, 1 to 19) | 3.6% at 8, 15.8% at 20 (today) | settles section 4.4 |
| Failure by in-flight count | N4 `inflight_at_send` | not predicted | settles "more lanes" |
| Send-order clustering | N4 `outcomes`, `max_run` | | |
| Held reads | `held read (act)` lines: sent, skipped, answered | skipped 0 to 3 | all answered |
| Priority p90 age | `warm priority` lines | about 195 to 255 s log-equivalent with P1 + P3 | median at or under 300 s; at least 70% of reads at or under 300 s |
| Read time and over-budget | `the chain took`, `ingest over budget` | +0.6 to 0.8 s | none over 20 s (N4's acceptance) |
| Requests per read and per minute | `option snapshots this read` | 24 to 26 | well under 240; 0 lines with 429 |
| Ingest over 15 s | `ingest over budget` | 22 today | a rise is the cost of P1 |

Friday's vendor will not equal today's. Compare by failure-rate band, not by day.

---

## 8. Not claimed

1. No promise of "data all day". The vendor's timeouts stay. P1 to P3 remove the part we caused. The model puts refused reads at 3 to 7% (clustered fits) or about 0.3% (independent), against 15.8% today. It is a model fitted to one day.
2. The model fits one day (279 reads) with three failure structures. The truth may be a fourth. It under-states pauses at low failure rates (2.8% against 6.1% on 18 Nov). It has no vendor reaction to more requests, no lane limit on hedges in the optimistic rows, and no real request-time distribution.
3. The small-batch result (3.6% against 15.8%) is one observation of 224 requests. The last hot batch is also the farthest contracts. I could not separate size from contract type. I did show losses are even across blocks.
4. I did not measure per-request time, in-flight count, attempt, or send order. The log has none. N4 adds them.
5. I do not know if the stuck requests are slow answers (a longer timeout helps) or never answered (it hurts). I do not know if a duplicate is served independently of the original.
6. The "usable 2%" counts use a proxy for R6, the delta window and the cost cap, from the recorded book. They ignore R9, R14, per-strategy windows and live config. 130 of 817 symbols is an upper bound for one day.
7. The warm model reads 75 s lower than the log in the baseline. I added 75 s to every log-equivalent figure. That is a guess that the offset stays the same.
8. P3's effect depends on a window of about 107 symbols. Prices move. Today's asks are a snapshot of one day.
9. The 876 and 19% figures in the brief were older than the log I read. I report the re-measured values (995 and 15.4%).
10. Not verified: that Webull's rate ceiling is above 240. P1 adds about 1.5 to 2.4 requests a read, and 291 requests an hour in a 60%-failure hour. The vendor's own limit is not known to be 240 (CLAUDE.md section 2).
11. Not verified: the interaction of P1 with N4's wall (16 s) and abandoned requests. A read that keeps retrying is bounded by the 10 s budget. The wall is N4's.
12. P3 and N5 change what the learning loop sees (a fresher priority window, a staler rest). The effect on GEX and the surface is as item 9b traced: a missing strike, not a stale one.
13. No claim about edge. These changes give the strategies fresher prices. They do not make a signal.

---

## 9. Method (so a reader can re-run it)

| Step | What |
|---|---|
| Log | `sed -n '1754669,$p' logs/tbot.err.log` (19 Nov from 00:00 ET), then Python parsing of: `webull quotes: snapshot failed`, `consecutive timeouts`, `answered again; breaker closed`, `webull_chain: hot a/b ...`, `warm priority`, `option snapshots this read`, `hot coverage`, `held read (act)`. One read ends at the `option snapshots this read` line. |
| 18 Nov | One `LC_ALL=C grep -a` for the same line kinds on 17 and 18 Nov, per hour. |
| Book | `~/.trading-bot/parquet/option_book/date=2026-11-19` (19 files, 154,021 rows), columns read with pyarrow: occ_symbol, dte, strike, right, delta, bid, ask, spot, ingest_ts. 235 session reads. |
| Held watch | `~/.trading-bot/held_watch/2026-11-19.jsonl`, 654 ticks, `latency_ms` (option plus stock request). |
| Model | `sim2.py` (event model of `_ask_parallel` and the breaker), `pol2.py` (policies), `fit.py` (grid fit of A, B, C), `warm2.py` (priority window, trace-driven from the day's reads). Session scratchpad, not kept. Parameters are in section 3. |
| Code read | `webull_quotes.py` lines 410-560, 690-800, 2335-2475, 2560-2700, 2840-3070; `webull_chain.py` lines 160-360, 1925-2180, 2750-2919, 3017-3100; `webull_held_read.py`; `held_read.py`; `risk/cost_gate.py`; `data/chain.py:429`; `engine.py:1770-1835`. |

Files named in this report (absolute path prefix `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/`):
`src/tbot/data/webull_quotes.py`, `src/tbot/data/webull_chain.py`, `src/tbot/data/webull_held_read.py`, `src/tbot/app.py`, `tests/conftest.py`, `CLAUDE.md`, and this report `docs/research/data-coverage-fix-2026-11-19.md`.
