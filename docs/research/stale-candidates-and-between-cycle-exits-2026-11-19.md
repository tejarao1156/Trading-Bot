# Stale `long_term` candidates and exits between cycles (plan rows B12c and B13, item N17), 19 Nov 2026

Read-only research. Data read at about 16:10 ET, after the close. No request was sent to Webull or any vendor. No file was changed except this one. No `.env` read. The live database was opened with `mode=ro` and `PRAGMA query_only=ON`. The bot API was not called.
The gap audit's agent C digest (`docs/research/gap-audit-2026-11-19/C-long-term-gaps.md`) did not exist when I looked, so I cite nothing from it.
Labels: **Measured** (counted from a file or the database), **Inferred** (follows from code or from measured numbers), **Opinion** (with a credence). Under 30 independent observations a statistic is "insufficient" (CLAUDE.md section 5).

---

## 0. Answer in short

### Part 1: why are `long_term` candidates priced on stale rows

| # | Finding | Label |
|---|---|---|
| 1 | The pick is old more often than the rule allows. Of 302 cycle picks today, 76 (25.2%) were older than 300 s. All 76 carry R9 in `refusing_rule`; no pick older than 300 s escaped R9. Pick age: p50 127 s, p90 431 s, max 849 s. 18 Nov: 133 of 281 (47%). | Measured |
| 2 | The cause is how often the warm pass runs, not the stamp. Priority-window age p90 (the log line) had a median of 385 s over 341 session reads and was at or under 300 s in 26.7% of them. It is a clean dose-response: with no "no-warm" read in the last 4 reads the median p90 is 248 s; with 1, 2, 3, 4 such reads it is 369, 542, 606, 697 s. | Measured |
| 3 | `warm 0/0` is the 10 s budget running out. 71 of 341 shipped session reads (20.8%) asked no warm batch; 68 of those 71 lasted 10.1 s or more and used 4.3 retries on average (2.0 in reads that did ask warm). A further 47 reads were refused and never reach the warm pass. In all, 118 of 388 session reads (30.4%) asked no warm batch. | Measured |
| 4 | Yes, a timeout resets the symbol's place. `_warm_last_asked` is set for every symbol in a dispatched batch, answered or not (`webull_chain.py:2137-2138`). A warm batch is never retried in the same read (6 fresh batches reach `request_cap` 6). 14.4% of warm symbols asked got no answer today. A model says keeping the place is worth about 40 s of p90 (small). | Measured + Inferred |
| 5 | A decision-time read would work on paper, but the data for it is thin. 5 of 5 in-cycle held reads that were sent today answered (194 to 809 ms). That is n=5: insufficient. A cheaper step exists first: the picker may rank only rows R9 would pass. In 70 of the 76 R9-refused cycles the recorded book held at least one fresh survivor. | Measured (n=5) + Inferred |
| 6 | The upside in trades is small. With no lot held (76 cycles), 23 were R9-refused, only 9 of them for R9 alone. With a lot held, R14/R15 refuse 93% of cycles whatever the age. Fresh rows would add at most three entry windows today. The value is honest pricing and a clean refusal record, not more trades. | Measured + Opinion |

### Part 2: stop, target and give-back between cycles

| # | Finding | Label |
|---|---|---|
| 1 | Sampling between cycles is a small cost. In the 7 stop/target sales where the cycles were fresh around the cross, the wait from the watch's first crossing tick to the sale was 28 to 114 s (median 64 s). Stops: +$15, +$20, +$30 for a faster sale (n=3). Targets: $0, -$65, -$65, -$115 (n=4): a faster sale would have sold lower. Insufficient. | Measured |
| 2 | Blindness is the big cost, and it is mostly gone today. Fresh-bid share of lot-cycles by day: 4 Nov 64%, 6 Nov 73%, 9 Nov 57%, 10 Nov 7%, 12 Nov 18%, 16 Nov 24%, 17 Nov 2%, **19 Nov 92%**. All 26 stale lot-cycles today were held reads skipped because the shared breaker was open (25 of 30 held-read attempts; one skipped read covered two lots). The 12:02 sale of the 360P happened in such a window, with the bid above the +15% level. | Measured |
| 3 | Acting on a watch tick would not have paid in this sample. At 1, 2 or 3 consecutive ticks the replay on 21 lots gives -$975, -$860, -$745 against the real record (stops -$75 to -$130, targets -$900 to -$615). The watch covered only 44% of held time today and was silent exactly where the cycles were blind. A tick-level give-back fires on 18 of 21 lots and loses $864; on cycles it loses $397. | Measured (in-sample, n=21) |

Best-supported next step for both parts: the data-coverage plan's P2 (held read through a timeout-only pause) and its warm-pass items. Section 4 has the table.

---

## 1. Method and data

| Source | What I read |
|---|---|
| `logs/tbot.err.log`, lines from 1,754,669 (19 Nov 00:00 ET) | `webull_chain: hot a/b warm c/d`, `warm priority`, `option snapshots this read`, `hot coverage`, `consecutive timeouts`, `held read (act)`, `exit:` lines. Session = 09:30 to 16:00 ET: 388 reads (47 refused, 341 shipped). One read ends at the `option snapshots this read` line. |
| `long_term_prediction` (302 rows today) joined to `long_term_decision_features` (`quote_age_s` of the pick) | Pick age and `refusing_rule` per cycle. Times converted from UTC to Eastern (19 Nov is EST, UTC-5). |
| `trade_postmortem`, `fill`, `position_price_snapshot` (335 lot-cycles today) | 21 `long_term` lots since 4 Nov (11 sessions): entry and exit price, the bid and age the cycle saw. |
| `~/.trading-bot/held_watch/*.jsonl` | The watch's ticks (bid, ask, `quote_age_s`, stamp). Files exist for every session since 4 Nov except 11 Nov; 18 Nov holds 5 ticks. |
| `~/.trading-bot/parquet/option_book/date=2026-11-19` (215,847 rows, 350 reads) | To test whether a fresh alternative contract existed. |
| Code | `src/tbot/data/webull_chain.py` (lines 174, 322-332, 2055-2141, 2843-2865, 3017-3135), `src/tbot/data/webull_held_read.py`, `src/tbot/data/held_read.py`, `src/tbot/data/webull_quotes.py:2860-3010`, `src/tbot/risk/rules.py:687-791` (R9), `src/tbot/paper_trading/compute/long_term.py:427-482` (`pick_contract`), `src/tbot/paper_trading/risk/long_term_exits.py:227-347`, `src/tbot/risk/exit_arms.py:585-706`, `src/tbot/app.py:7459-7560`. |

Config in force (`~/.trading-bot/config_cache.json`, read as data): `max_chain_staleness_s` 1200 clamped to 300 at boot (log line "clamped from 1200s to 300.0s"), `long_term_stop_fraction` 0.2, `long_term_take_profit_fraction` 0.15, `long_term_max_cost_per_contract` 1000, `max_spread_fraction` 0.05, `min_open_interest` 200, `held_read_mode` act, `long_term_same_day_only` True.

---

## 2. Part 1 (row B12c)

### 2.1 What a "candidate" is, and how old it is

`long_term` proposes one pick a cycle (`app.py:7459-7560`). `pick_contract` ranks by closeness to 28 days to expiry, then by `abs(delta)` closeness to 0.35. It reads no quote age (`long_term.py:427-482`). R9 then refuses on `quote_age_s > 300` (`rules.py:776`).

| Measure, 19 Nov, 302 picks | Value | Label |
|---|---|---|
| Pick age p50 / p90 / max | 127 s / 431 s / 849 s | Measured |
| Older than 30 s / 120 s / 300 s | 230 (76%) / 185 (61%) / 76 (25.2%) | Measured |
| Picks with R9 in `refusing_rule` | 76. Every one is older than 300 s; no older pick passed. | Measured |
| R9 as the only refusing rule | 10 picks | Measured |
| Picks at 29 days (warm tier) | 280 of 302; 75 of them older than 300 s (with the one at 57 days, the 76) | Measured |
| Picks at 15 days (hot tier) | 16 picks; 0 older than 300 s; age p50 10 s | Measured |
| Picks at 22 and 57 days | 3 at 22 days (age 8 s); 3 at 57 days (1 older than 300 s) | Measured |
| 18 Nov | 133 of 281 picks R9-refused (47%); none allowed that day | Measured |

The pick is typical of the window: the window's own age p50 has a median of 129 s (`warm priority` lines), the pick's p50 is 127 s. The pick is three or four contracts all day (TSLA261218P345, P350, P340 = 226 of 302 picks).

R9 refusals by hour (ET): 09h 2, 10h 18, 11h 19, 12h 13, 13h 11, 14h 7, 15h 6. Share of picks over 300 s by hour: 10h 41%, 11h 42%, 12h 27%, 13h 19%, 14h 12%, 15h 21%.

Times when R9 refused a pick while **no lot was held** (the cycles where a fresh row could have led to an entry):

| Window (ET) | Cycles | Rule | Pick and age |
|---|---|---|---|
| 10:34 to 10:39 | 5 | R9 only | 261218P350: 301, 367, 430, 486, 610 s |
| 11:01 to 11:03 | 2 | R9 only | 261218P345: 608, 722 s |
| 11:10 to 11:18 | 7 | R9 and R6 | 261218P345: 368 to 844 s |
| 12:05 to 12:06 | 2 | R9 only | 261218P340: 727, 786 s |
| 12:16, 12:27 | 2 | R9 and R6 | 261218P300 (303 s), P325 (359 s) |
| 12:36 to 12:46 | 5 | R9 and R6 | 261218P350: 305 to 546 s |

What the other rules did (Measured). The 302 picks split into 76 cycles with no lot held and 226 with a lot held:

| State | Allowed | R6 only | R9 only | R9 and R6 | R14/R15 involved |
|---|---|---|---|---|---|
| No lot held (76) | 10 | 43 | 9 | 14 | 0 |
| A lot held (226) | 5 | 7 | 1 | 2 | 211 (93%) |

So R9 alone blocked an entry in 9 flat cycles (three windows). Another 14 flat cycles had R9 and R6 together; I cannot say if R6 would pass on a fresh row.

### 2.2 Question (a): does a timeout reset the symbol's place?

**Yes** (Inferred from code, Measured for the rates).

| Step | Evidence |
|---|---|
| A dispatched batch's symbols are added to `asked` at dispatch, before any answer | `webull_chain.py:2865` (`asked.extend(batches[index])`) |
| Every symbol in `warm_asked` gets `_warm_last_asked[sym] = now`, answered or not | `webull_chain.py:2137-2138` |
| The next warm slice sorts by that stamp, stalest first | `_stalest_first`, `webull_chain.py:3112-3122` |
| So a lost batch of 20 symbols goes to the back of its class. The class has about 213 symbols and 60 are asked a read, so it waits about 3.55 asked-reads (about 5 minutes at today's 70% warm-ask rate) | arithmetic |
| A warm batch cannot be retried in the same read: `request_cap = warm_cap = 6` and 6 fresh batches use all 6 sends | `webull_chain.py:2846`; 268 of 270 warm-asked reads asked exactly 120 symbols (6 batches) |
| Warm answer rate | 27,560 of 32,220 symbols asked were answered (85.5%). In 268 reads of 120 symbols, all six batches answered in 50%; none had zero answered. |

14.4% lost is above the 10% tail. The p90 of the window's age therefore sits in the group that lost one batch. I tested the effect with a trace-driven model (section 2.5): keeping the place of a lost batch lowers the median p90 by about 40 s. That is real but smaller than the budget effect.

### 2.3 Question (b): when and why is `warm 0/0`?

Measured, session 09:30 to 16:00, 388 reads:

| Read type | Reads | Share of 388 |
|---|---|---|
| Refused (hot coverage under 90%; returns before the warm pass, `webull_chain.py:2055`) | 47 | 12.1% |
| Shipped, warm asked 0 of 0 | 71 | 18.3% |
| Shipped, warm asked 120 symbols (one read asked 40 and one 20) | 270 | 69.6% |
| **No warm batch asked** | **118** | **30.4%** |

Why the 71 shipped reads asked nothing:

| Cause | Reads | Evidence |
|---|---|---|
| The 10 s budget was gone after the hot pass and its retries (`BUDGET_S = 10.0`, `webull_chain.py:174`; the check `budget_left() <= 0` before each send, `:2843`) | 68 | all lasted 10.1 s or more; retries used 4.3 on average against 2.0 in reads that did ask warm |
| A 30 s pause opened early in the read (3 timeouts in a row) | 2 (5.1 s and 7.3 s long) | `consecutive timeouts` line in the read |
| No cause found in the log | 1 (14:16:52, 4.8 s, no retry, one failed request) | |

By hour (ET), shipped reads with no warm batch: 10h 15 of 30, 11h 19 of 45, 12h 10 of 49, 13h 8 of 58, 14h 7 of 57, 15h 12 of 57. The hot-first order is by design (the comment above `_ask`: "hot always gets first claim"). The result is that a bad vendor hour starves the warm pass.

### 2.4 Question (c): what share of the window is answered a read, and its age

| Measure (341 session `warm priority` lines) | Value | Label |
|---|---|---|
| Window size | median 213 symbols (199 to 236) | Measured |
| Asked a read | 60 symbols when warm is asked (28%); 19.4% of the window averaged over all 388 reads | Measured |
| Answered a read | about 16.6% of the window averaged over all reads (19.4% times the 85.5% answer rate of the whole warm tier). The log has no per-class answered count: `prio_answered` is in `last_cycle_stats` and is not logged. | Inferred |
| Rows held of window | median 100%; under 95% in 74 reads, under 80% in 22 (rows dropped past the 900 s retention) | Measured |
| Age p90 (vendor stamp): median / p10 / p90 / max | 385 / 187 / 670 / 855 s | Measured |
| Reads with age p90 at or under 300 s | 26.7% (91 of 341) | Measured |
| Median age p90 by hour, 09h to 15h | 305, 547, 605, 486, 310, 268, 365 s | Measured |
| "fetched p90" minus "age p90" (median) | 6 s. The age is the time in our cache, not a frozen vendor stamp. | Measured |

**The dose-response.** Count the reads without a warm batch (refused or `warm 0/0`) among the last four reads:

| No-warm reads in the last 4 | Reads | Median age p90 |
|---|---|---|
| 0 | 124 | **248 s** |
| 1 | 105 | 369 s |
| 2 | 72 | 542 s |
| 3 | 30 | 606 s |
| 4 | 6 | 697 s |

When warm ran in each of the last four reads, R9's 300 s was met. Each missing warm read adds about 100 to 170 s. This is the main lever. Runs of consecutive no-warm reads: 71 runs, longest 6, 13 runs of three or more.

### 2.5 What each change is worth (model)

A trace-driven model of today: the real sequence of 388 reads, the real count of answered warm batches per read, a 213-symbol class, 3 priority batches of 20, stalest first, random choice of which batches fail. The model reads about 37 s below the log in the baseline (348 s against 385 s). It assumes independent batch failures.

| Scenario | Median p90 (model) | Log-equivalent (+37 s) | Reads at or under 300 s (model) |
|---|---|---|---|
| Baseline (3 of 6 batches, lost batch loses its place) | 348 s | 385 s | 36% |
| S2: a lost batch keeps its place | 307 s | 344 s | 43% |
| S4: 4 of 6 batches (N5, the plan's 4/2) | 249 s | 286 s | 56% |
| S1: warm asked in every shipped read | 254 s | 291 s | 55% |
| S3: window cut to 107 symbols (affordable only, the data-coverage report's P3) | 183 s | 220 s | 72% |
| S1 + S2 | 240 s | 277 s | 73% |
| S1 + S4 | 187 s | 224 s | 75% |
| S2 + S3 | 129 s | 166 s | 82% |
| S1 + S3 | 126 s | 163 s | 88% |
| S1 + S2 + S3 | 88 s | 125 s | 97% |

These match the shape of the data-coverage report's own model (`data-coverage-fix-2026-11-19.md` section 4.5). Label: Inferred. Credence in the ranking of the levers: 70%. The exact seconds are weaker (one day, one failure model).

### 2.6 Question (d): a decision-time read of the top candidates

#### What the evidence says

| Point | Value | Label |
|---|---|---|
| In-cycle held reads sent today (the HELD-WATCH-ACT pattern) | 5, all answered and usable, 194 to 809 ms | Measured, n=5, insufficient |
| Same reads skipped because the shared breaker was open | 25 of 30 attempts, 26 lots (every skip said "breaker open", 5 to 29 s left) | Measured |
| Watch ticks (one batched option request each) | 1,010 records in today's file; vendor age p50 2.1 s, p90 3.7 s (frozen-quote report) | Measured |
| A fresh row for the pick | The pick is 3 or 4 contracts. One request carries up to 20 symbols (`SYMBOLS_PER_REQUEST`). | Measured |
| Where a pick sits now | 280 of 302 picks are warm-tier rows. A hot-tier pick today had age p50 10 s and none over 300 s. | Measured |
| Does the fresh row exist at all for a quiet contract? | The stamp is the venue's last update. 0.14 to 0.22% of fresh pairs kept an old stamp, mostly deep OTM (frozen-quote report section 4). The pick has delta 0.32 to 0.35. | Inferred |

Opinion: a one-batch read puts a quote 30 s old or younger under the pick in at least 90% of the cycles where it is sent. Credence 70%. The basis is thin (5 of 5, plus the watch's ticks), so measure it first in shadow mode.

#### Would a fresh row have changed today's verdicts? (Inferred, approximate)

I rebuilt each pick from the recorded book (rules of `pick_contract`; spread measured as (ask-bid)/ask; no R6). My rebuild matched the recorded pick in 204 of 302 cycles (68%), so treat the next numbers as approximate.

| Test, 76 R9-refused picks | Value |
|---|---|
| Cycles with at least one survivor of `pick_contract`'s rules that was 300 s old or younger | 70 of 76 (92%) |
| Same test, 23 cycles with no lot held | 19 of 23 (83%) |
| Survivors per cycle, median / of which fresh, median | 6 / 3 |
| Best fresh survivor in the same expiry as the top pick | 43 of 70 |
| Extra distance from the 0.35 delta target for the best fresh survivor, median | 0.03 |

So a picker that ranked only rows R9 would pass (option D3 below) would have found a near-equal contract in most refused cycles, with no new request. This is the rule "rank only what you can buy; apply hard constraints before scoring" (CLAUDE.md working practice), applied to age.

#### Design sketch D1: one batched read of the top candidates (HELD-WATCH-ACT pattern)

| Item | Sketch |
|---|---|
| Place | `src/tbot/app.py::_long_term_intents` (line 7459), after the pick (line 7510). A new pure helper `rank_contracts` in `src/tbot/paper_trading/compute/long_term.py` returns the survivors in order (the body of `pick_contract`, lines 427-482, returns only `survivors[0]` today). |
| Trigger | A direction is set; fires remain; **no `long_term` lot is held** (R14/R15 refuse 93% of held cycles anyway, and no exit read is at stake); the top K = 3 survivors include one older than 30 s (the exits' own bound). In shadow mode: every cycle with a pick. |
| Reader | The existing `HeldReader` (`src/tbot/data/webull_held_read.py`) unchanged: one request of up to 20 symbols, gated by `held_hold_reason`, counted on the scan's `_snapshot_limiter` BEFORE it goes, never waits for a full window, never raises. Wire the instance built in `app.build` (line 11714) into the proposer. |
| After the read | A fresh two-sided, stamped quote replaces the book's row for those K symbols (`dataclasses.replace(quote, quoted_at=stamp)`, as the reader does). The same filters and ranking run again on the fresh values. `quote_age_s` on the intent is the measured age at decision (`held_read_age_s`). Open interest stays the book's T-1 value. A symbol with no fresh answer is not priced: the pick falls back to the book row and R9 decides, as today. No invented data. |
| Request budget | At most 1 request a cycle. Act mode: about 76 a day on today's flat cycles. Shadow mode: about 302 a day. The scan sends about 8,500 a day (388 reads times 22). That is 0.9% and 3.5%. The window cap is 240 a minute (R4). |
| Breaker | Skipped when `held_hold_reason()` is set (shared breaker open, or the watch path's breaker open). A timeout counts on the watch path's breaker only (as `held_snapshot` does); a 429 opens the shared breaker for 900 s. **Decision for the architect:** give the candidate read its own failure counter, so three candidate timeouts cannot pause the exit read of a lot bought one cycle later. |
| Mode and pin | New key `long_term_candidate_read_mode` (`off`, `shadow`, `act`). Pin `off` on a prod profile by exact string equality, like `HELD_READ_PINNED`. `LONG_TERM_PINNED` already holds `long_term_enabled` off on prod, so prod never reaches the proposer. Not locked to paper in code unless the new pin is added. |
| Record | Record-only table `long_term_candidate_read`: cycle, top symbol before and after, age before and after, R9 verdict before and after, answered or not, latency. Start in `shadow`. |
| Rollback | One row to set, `long_term_candidate_read_mode` `off`, then a restart. |
| Tests (named after the mistake) | `test_a_long_term_pick_was_priced_on_a_row_older_than_r9_allows`, `test_the_candidate_read_asked_while_a_lot_was_held`, `test_the_candidate_read_waited_for_a_full_window`, `test_a_candidate_read_timeout_paused_the_exit_read`, `test_a_candidate_read_in_a_429_pause_was_sent`, `test_the_fresh_quote_was_mixed_with_the_books_greeks`, `test_the_candidate_read_changed_the_pick_with_the_switch_off`. |

Risks of D1 (Opinion unless marked):

| Risk | Note |
|---|---|
| A wrong or one-sided print becomes the entry price | Keep the reader's judgement (two-sided, stamped, at most 2 s ahead, at most 30 s old). Re-run R6 and the spread rule on the fresh quote. |
| Mixed sources in one decision | Same venue, a different instant. The intent's quote, limit, greeks and age all come from one answer. The spot and surface still come from the book. Needs the architect's word. |
| It blocks inside the proposer | Up to 5 s worst case (2 s connect, 3 s read); 0.2 to 0.8 s in the five reads seen. The cycle is at about 10 s when it starts. |
| Breaker coupling | See the table. A 429 blinds the exit read for 900 s, as any request can. |
| More entries with no measured edge | `long_term` has credence about 5% (CLAUDE.md, LONG-TERM). This item raises price honesty, not expectancy. |
| `risk_allowed` changes meaning | R9 refusals fall. Any learner that reads `long_term_prediction.risk_allowed` must treat the start date as a break (CLAUDE.md section 4, PAPER-LOSS-HALTS-OFF). |

#### Two cheaper ways to the same end

| ID | Idea | Why it may be better first |
|---|---|---|
| D3 | `pick_contract` skips rows older than the R9 limit, before it ranks | No request. Uses the book as it is. 70 of 76 R9 cycles had a fresh survivor (approximate). It is not a change to R9; it is the picker honouring the bound early. The limit must be passed in from config (the module imports no risk code). |
| D2 | Pin the previous cycle's top-5 survivors into the hot tier (the `held` union in `select_universe`, `webull_chain.py:1955`) | Fresh or absent, never carried: a hot symbol's cache entry is deleted before the carry (frozen-quote report 2.2). No new request path, no new breaker. Costs about 0 requests (the last hot batch averages 8 of 20 symbols). A pick that changes costs one stale cycle. A failed hot batch makes the pick absent, and then the next survivor may be a stale warm row, so D2 is not complete alone. |

Opinion: do D3 and the warm-pass items (S1, S2, S3) first, run D1 in shadow to measure answer rates, then decide on D1 act. Credence 65% that this order gives most of the benefit for the least money-path risk.

---

## 3. Part 2 (row B13, item N17)

### 3.1 Data and definitions

| Item | Definition |
|---|---|
| Lots | 21 `long_term` lots since 4 Nov (all `trade_postmortem` rows with strategy `long_term`), 11 sessions. 16 were sold by the stop (7) or the target (9); 3 by the operator (all 19 Nov); 2 by the same-day rung (19 Nov). |
| Levels | Stop: bid at or below 0.80 times the price paid. Target: bid at or above 1.15 times the price paid. (`long_term_exits.py:306-316`.) |
| Watch cross | The first watch tick in the hold with a two-sided stamped bid at most 30 s old that is at or past the level. Ticks are 5 to 6 s apart when the watch runs. |
| Cycle cross | A `position_price_snapshot` row whose bid is at or past the level and whose `quote_age_s` is at most 30 s. The sale decision is the `exit:` log time. |
| Wait | Decision time minus the watch's first cross. "Price lost by waiting" = (bid at first cross minus the bid at the decision) times 100, per contract. A negative number means waiting gained. |

### 3.2 Today's 7 lots

| Lot (19 Nov) | Exit | Level | Watch first cross | Sold | What happened |
|---|---|---|---|---|---|
| 410C Dec 4, paid 7.85 | stop 09:54:13, bid 5.95 (-24.2%) | 6.28 | **09:53:30, bid 6.25** | 09:54:13 | Wait 43 s; waiting cost $30 (bid 6.25 to 5.95). The 09:53:03 cycle saw 6.40, above the line. The bid came back to 6.30 for one tick at 09:53:47 and fell again. Stop overshoot against the line: $33. |
| 355P Dec 18, paid 9.15 | operator 10:30:25, fill 10.15 | 7.32 / 10.52 | none | | Peak bid 10.15 (+10.9%). Never at a level. |
| 350P Dec 18, paid 9.45 | operator 11:00:29, fill 9.25 | 7.56 / 10.87 | none | | Peak 9.80. |
| 360P Dec 4, paid 7.60 | operator 12:02:36, fill 9.05 | 6.08 / 8.74 | none seen | | See 3.3: the lot was blind from 11:58:11. The fill was above the target level 8.74. |
| 340P Dec 18, paid 9.30 | stop 12:26:39, bid 7.35 (-21.0%) | 7.44 | **not seen**: the watch was silent from 12:24:13 (last tick 7.90) | 12:26:39 | The 12:25:24 cycle held a quote 57 s old and the held read was skipped ("breaker open (29s)"). The 12:26:24 cycle saw 7.35. The cross lies in a 131 s window. Overshoot against the line: $9. |
| 335P Dec 18, paid 7.10 | same-day 15:41:09, bid 7.65, fill 7.50 | 5.68 / 8.16 | none | | Peak 7.65. |
| 300P Dec 18, paid 2.68 | same-day 15:41:17, bid 2.94, fill 2.91 | 2.14 / 3.08 | none | | Peak 3.00. |

No target level was crossed today (Measured). The closest were the 360P at 8.65 against 8.74 and the 300P at 3.00 against 3.08.

### 3.3 The blind windows (the bigger cost)

Fresh-bid share of lot-cycles (`position_price_snapshot`, session only, age at most 30 s):

| Day | Lot-cycles | Fresh | Stale 30 to 90 s | Stale over 90 s |
|---|---|---|---|---|
| 4 Nov | 211 | 64% | 31 | 45 |
| 6 Nov | 232 | 73% | 34 | 29 |
| 9 Nov | 744 | 57% | 148 | 170 |
| 10 Nov | 351 | 7% | 24 | 302 |
| 12 Nov | 766 | 18% | 102 | 528 |
| 16 Nov | 181 | 24% | 24 | 113 |
| 17 Nov | 772 | 2% | 14 | 742 |
| **19 Nov** | 335 | **92%** | 24 | 2 |

Today's 26 stale lot-cycles are the 26 lots whose held read was skipped (25 reads, one covering two lots; breaker open 5 to 29 s). The 5 reads that were sent all returned a usable quote. This is the data-coverage plan's P2 case.

The 360P is the clearest case today. Its watch ticks stop at 11:58:11. The cycles at 12:01:32 and 12:02:34 held quotes 59 s and 119 s old, and the held read was skipped both times (25 s and 26 s left on the breaker). The sale at 12:02:36 filled at 9.05, above the +15% level of 8.74 (Inferred: the bid was at least 9.05). The 11:53 peak the plan mentions (8.65) was seen by the 11:53:26 cycle and confirmed by watch ticks 11:53:47 to 11:53:59. The watch gave no earlier view of it. Waiting was not the problem there; the blind four minutes after it were.

Older blind windows (not repeatable now that the held read runs): 10 Nov 09:30:51 to 09:38:47 (hot coverage 38 to 86%: the open), 12 Nov 15:08 to 15:41 (33 stale cycles), 17 Nov (377 stale cycles for the 350P).

### 3.4 Every stop and target sale: first watch cross against the sale

| Lot | Rule | First watch cross | Sold (decision) | Wait | Cross bid minus sale bid, times 100 | Cause of the wait |
|---|---|---|---|---|---|---|
| 11-04 405C | stop | 15:37:26 at 6.90 | 15:38:19 at 6.75 | 52 s | +15 | sampling |
| 11-05 357.5P | target | 09:34:55 at 10.70 | 09:35:23 at 10.70 | 28 s | 0 | sampling |
| 11-05 350P | target | 09:40:57 at 11.20 | 09:42:27 at 11.85 | 90 s | -65 | sampling, 1 stale cycle |
| 11-06 367.5C | target | 09:40:35 at 9.60 | 09:42:10 at 10.25 | 95 s | -65 | sampling, 1 stale cycle |
| 11-09 380C | target | 09:33:05 at 10.70 | 09:35:00 at 11.85 | 114 s | -115 | sampling, 1 stale cycle |
| 11-10 395C | stop | 09:30:51 at 5.65 | 09:38:47 at 7.00 | 475 s | -135 | blind (open, 7 stale cycles); the bid bounced |
| 11-10 400C | stop | 09:30:51 at 4.45 | 09:38:48 at 5.70 | 476 s | -125 | blind (same) |
| 11-12 405C | target | 15:08:50 at 8.50 | 15:41:28 at 11.05 | 1,958 s | -255 | blind (32 stale cycles) |
| 11-12 410C | target | 15:08:50 at 6.60 | 15:59:24 at 8.95 | 3,034 s | -235 | blind (49 stale cycles) |
| 11-12 415C | target | 15:09:21 at 5.75 | 15:41:38 at 7.40 | 1,936 s | -165 | blind (31 stale cycles) |
| 11-18 360P | stop | 09:30:09 at 6.95 | 09:31:14 at 6.75 | 64 s | +20 | sampling (the open) |
| 11-17 to 18 350P | stop | 11-17 09:30:51 at 6.00 (a 2-tick dip, 6.04 line) | 11-18 09:31:16 at 4.80 | 24 h | +120 | blind (377 stale cycles) |
| 11-19 410C | stop | 09:53:30 at 6.25 | 09:54:13 at 5.95 | 43 s | +30 | sampling |
| 11-04 400C, 11-11 390C, 11-19 340P | target, target, stop | none (no tick at the level; no watch file; watch silent) | | | | |

Summary of the 7 sampling cases (wait 28 to 114 s; median 64 s; n=7, insufficient):

| Group | n | Sum of (cross bid minus sale bid) times 100 |
|---|---|---|
| Stops | 3 | +$65 (waiting cost $15, $20, $30) |
| Targets | 4 | -$245 (waiting gained $0, $65, $65, $115) |

Stop overshoot beyond the -20% line on the 7 stop sales: -22.0, -22.2, -22.4, -31.8, -36.4, -24.2, -21.0%. The two overnight gaps (-31.8, -36.4) cannot be cut by a faster cycle. The other five average -22.4%, about $20 a contract past the line.

### 3.5 Crosses that came back (false alarms)

30 runs of consecutive crossing ticks over the 21 lots:

| Class | Runs | Note |
|---|---|---|
| Ended in the sale | 13 | the real crossings |
| Came back while the cycles were blind (stale quote) | 12 | 10 stops (10 and 17 Nov), 2 targets (12 Nov) |
| **Came back between two fresh cycles** | **5** | 2 lots: 4 on the 415C target line on 12 Nov (1 to 4 ticks, up to 20 s, bid 5.75 to 5.95 against the 5.75 line), 1 on today's 410C stop line (3 ticks, 12 s, 3 cents under the line, then 2 cents above it) |

So 5 of 30 runs (17%) are the false alarm a faster exit would have sold; they touch 2 of 21 lots, and each lasted 20 s or less. At two or three consecutive ticks required, 3 and 2 of the 5 would still have fired. Measured.

### 3.6 Would acting on a watch tick between cycles help?

`held_watch_mode: act` is reserved and refused (CLAUDE.md, HELD-WATCH-ACT). I replayed a rule "sell at the m-th consecutive fresh tick at or past the stop or target level" against the real record (bid at the tick against the real decision bid; no concession, fees or spread change modelled):

| Ticks required | Lots fired | Better / worse | Sum, real | Sum, replay | Difference | Stops | Targets |
|---|---|---|---|---|---|---|---|
| 1 | 13 | 4 / 8 | +$1,051 | +$76 | -$975 | -$75 | -$900 |
| 2 | 12 | 3 / 8 | +$1,051 | +$191 | -$860 | -$115 | -$745 |
| 3 | 12 | 3 / 8 | +$1,051 | +$306 | -$745 | -$130 | -$615 |

Stops at one tick: four lots gain ($15, $20, $120, $30 = +$185) and the 10 Nov open pair loses (-$135, -$125 = -$260): the bid at the first tick of the open was far below the bid 8 minutes later. Targets: a sale at +15% gave up the later rise in 6 of 7 lots. Most of that is not latency: on 12 Nov the real sale came 33 to 51 minutes late because the cycles were blind, so the real record benefited from luck. It is one trend day and a few open-minute moves.

Watch coverage limits any such rule. Today the ticks covered 44% of held time (10 s credited to each tick); tick gaps: median 6.2 s, p90 35.8 s, 242 of 1,245 gaps over 20 s, longest 403 s. The watch is silent while the scan counts failures (CLAUDE.md, HELD-WATCH-ACT), which is when the cycles are blind. It was silent in both of today's worst cases (the 340P and the 360P).

| Question | Answer | Label / credence |
|---|---|---|
| Does a tick-act rule beat the cycle on stops? | Small gain per sale (+$15 to +$30 in 3 sampling cases, +$120 in one blind case) against a loss at the open (-$260 for one event). Mean about $20 a stop; about 0 to 1 stops a day. | Measured, n=6 stops. Credence 35% that a tick rule adds money after its risks. |
| On targets? | No. 4 sampling cases lost $0 to $115 each by selling earlier. | Measured, n=4. Credence 20% that it helps. |
| On give-back? | No. See 3.7. | Measured. Credence 15% that tick-level give-back helps. |
| Is the larger gain elsewhere? | Yes: remove the blind windows (P2), which is 8% of today's lot-cycles and was 76 to 98% on 10 to 17 Nov. | Credence 75% that P2 is worth more than any tick rule. |

Risks of a tick-act path:

| Risk | Note |
|---|---|
| A single wrong print sells a lot | The open shows it: 5.65 at 09:30:51 against 7.00 eight minutes later. Needs two or more ticks, a fresh two-sided stamped bid, and a block for the first minutes after the open. |
| Two orders for one lot | The watch thread must not submit. It could only set a flag that wakes the main loop's exit stage (one order path, as now). Needs its own test (`test_two_exit_orders_went_out_for_one_lot` exists for the held read). |
| Request budget | The watch already sends 12 option requests per 60 s at most, inside the scan's window; a wake-up exit would add the held read's one request. Inside the 240 cap. A 429 opens the breaker for 900 s. |
| The data is missing when it matters | Coverage 44%; silent during failures. |
| Pooling | A faster exit changes what `long_term` outcomes mean (CLAUDE.md section 5). |

### 3.7 Give-back

The live give-back rung is not wired to `long_term` (the shadow records it: `long_term_giveback_shadow`, 14 rows, reading cycles). I replayed `giveback_fraction_trigger` (gate $5 a contract, 0.25 of the peak gain, two-tick minimum, sell only at or above the price paid) on the 21 lots:

| Reading | Lots fired | Better / worse | Real | Replay | Difference |
|---|---|---|---|---|---|
| Cycles only (what the shadow reads) | 13 | 5 / 8 | +$1,051 | +$654 | **-$397** |
| Watch ticks and cycles | 18 | 6 / 12 | +$1,051 | +$187 | **-$864** |
| Today's 7 lots, cycles | 4 | 1 / 3 | -$79 | -$6 | +$73 |
| Today's 7 lots, ticks and cycles | 4 | 1 / 3 | -$79 | -$33 | +$46 |

Today's gain is one lot: the 410C sold at +$15 at 09:37 instead of -$190 at the stop (+$205); the other three fires cost -$70, -$50 and -$12. A faster read sees more peaks and sells more often; the code says so (`giveback_fraction_trigger` docstring, `exit_arms.py:594-596`) and the PROFIT-TURN entry measured 600 against 429 sales. This replay agrees. Label: Measured, in-sample, n=21. Recommendation: keep give-back shadow-only for `long_term`; do not feed it ticks.

---

## 4. Options

Money path = the change can alter a paper order, a price an order is built on, or an exit.

| ID | Change | Evidence | n | Credence (Opinion) | Files | Risk | Money path | Needs his word |
|---|---|---|---|---|---|---|---|---|
| S1 | Ask the warm pass in every shipped read: give it its own small budget or cap hot retries when warm has not run for 2 reads | Dose-response 248 to 697 s by missed reads; model -94 s | 341 reads | 50% alone gets the median p90 under 300 s; 80% with S3 | `src/tbot/data/webull_chain.py` (budget checks at 2661 and 2843), tests | Read time up (engine ingest line is 15 s); +6 requests in 70% of reads; vendor may slow with load | Indirect (data) | Yes (request volume and cycle time, R4 class) |
| S2 | A lost warm batch keeps its place, with a per-symbol limit of 2 misses in a row | Code at 2137; model -41 s | 270 warm reads | 30% that it matters alone | `webull_chain.py` (the `_warm_last_asked` update) | A dead contract holds the front; the limit stops it | Indirect | No; tell him |
| S3 | Affordable-only priority class (the data-coverage report's P3) | Model -165 s here, -180 s there | 388 reads | 70% | `webull_chain.py` (`_priority_symbols`, `SelectionBand`), one `band=` hunk in `src/tbot/app.py` | A dear-then-cheap contract waits one rest rotation | Indirect | No; tell him (W3) |
| S4 | 4 of 6 warm batches to the priority class (N5) | Model -99 s | 388 reads | 55% | one constant in `webull_chain.py` | The rest class sweeps slower (rows past 900 s drop) | Indirect | No (his fallback) |
| D3 | `pick_contract` ranks only rows R9 would pass | 70 of 76 R9 cycles had a fresh survivor; best fresh is 0.03 delta off | 76 cycles, 68% rebuild match | 75% that R9 refusals of the pick fall under 5% of cycles | `src/tbot/paper_trading/compute/long_term.py`, `src/tbot/app.py` (`_long_term_intents`) | More entries on near-equal contracts; no edge claimed | **Yes** | **Yes** (paper `long_term` pick) |
| D2 | Pin the previous cycle's top-5 survivors into the hot tier | Hot picks: age p50 10 s, 0 over 300 s | 16 hot picks | 55% | `webull_chain.py` (new provider), `app.py` | One stale cycle after a pick change; failed hot batch drops the pick | Indirect | Tell him |
| D1 | One batched read of the top candidates at decision time, shadow first, then act | 5 of 5 held reads answered; 25 of 30 skipped by the breaker | 5 | 70% that a read gives a quote at most 30 s old in 90% of sends | `app.py`, `long_term.py` (`rank_contracts`), `src/tbot/data/webull_held_read.py` reused, `src/tbot/config.py` (new key and pin), new table | Sections 2.6; breaker coupling | **Yes** (act) / no (shadow) | **Yes** for act; shadow: tell him |
| R1 | Record-only: log `prio_answered`, answered and lost batches per class, and the pick's age and survivors per cycle | The log cannot say what share of the window was answered | n/a | 90% it removes a gap | new log line in `webull_chain.py` (not the pinned `hot a/b warm c/d` or `warm priority` lines), new table | None | No | No |
| P2 | Held read through a timeout-only pause (data-coverage plan P2, W2) | 26 of 26 stale lot-cycles today were lots whose held read was skipped (25 reads); 5 of 5 sent answered; the 360P and 340P cases | 30 attempts | 75% that it removes most stale lot-cycles | `src/tbot/data/webull_quotes.py` (`held_hold_reason`), `tests/` | One blocking call up to 5 s in a pause; a held 429 opens the breaker | **Yes** (exits) | **Yes** (W2) |
| E1 | Exit wake-up: two consecutive fresh ticks at a stop level wake the main loop's exit stage early (the watch never submits) | +$15 to +$30 per sampling stop; -$260 at the open; coverage 44% | 6 stops | 35% | `webull_chain.py` (watch), `src/tbot/engine.py`, `app.py` | Sections 3.6 | **Yes** | **Yes** (and `held_watch_mode` act is reserved) |
| E2 | Tick-act for targets | Replay -$615 to -$900 | 7 | 20% | same | same | **Yes** | **Yes**; not recommended |
| E3 | Tick-level give-back for `long_term` | Replay -$864 (ticks), -$397 (cycles) | 21 lots | 15% | `src/tbot/risk/exit_arms.py` | Sells winners on noise | **Yes** | **Yes**; not recommended. Keep shadow. |
| E4 | Record-only daily report: per lot, first watch cross, cycle sale, wait, price difference, fresh-bid share of lot-cycles; add to the end-of-day review (item 18) | This report; n grows by 0 to 7 lots a day | n/a | 85% it gives a real sample in 4 to 6 weeks | `src/tbot/research/eod_review.py` or a script under `scripts/`; no bot file | None | No | No |
| E5 | Dashboard: show the fresh-bid share of held lots ("stale data is always visibly stale") | 92% today against 2% on 17 Nov | n/a | 70% it helps the operator | `src/tbot/web/api.py`, `src/tbot/web/static/index.html` | Read-only page; the lock tests must pass | No | No |

Order I advise (Opinion, credence 65%): R1 and E4 first (no money path). Then S3, S2 (order-only data changes, tell him). Then P2 (his word, W2). Then S1 and S4 (his word on volume). Then D3, and D1 in shadow. Hold E1, E2 and E3.
The plan's tonight scope freeze applies: none of this should build tonight unless it fits one group's files and its brief is reviewed in PR3.

---

## 5. Not verified

| # | Item |
|---|---|
| 1 | No request was sent. Whether a decision-time read of non-held contracts answers as well as the five held reads is unmeasured (n=5). |
| 2 | The window model is trace-driven on one day, with independent batch failures. It reads 37 s under the log. It has no vendor reaction to more requests. |
| 3 | The answered share of the priority window is inferred from the whole warm tier. `prio_answered` is not logged. |
| 4 | The fresh-alternative test rebuilds the pick from the recorded book and matches 204 of 302 recorded picks (68%). Spread is (ask-bid)/ask, the book band may hold fewer rows than the picker saw, and R6, R14, R15 and R20 are not replayed. Whether the fresh alternative passes R6 is unknown. |
| 5 | "R14/R15 refuse 93% of held cycles" is read from `refusing_rule` text. I did not read the code of R14, R15 or R6. |
| 6 | Part 2 has 21 lots, 16 stop/target sales and 6 stops in 11 sessions. Seven lots come from one day (19 Nov). Every figure is in-sample and below the floor of 30. Most targets were sold on trend days. |
| 7 | The watch bid and the chain bid are two quotes. A cross is judged on the watch bid; a cycle's view on the chain bid or the held read. The cycle's bid is valued at its recorded time minus its age. |
| 8 | The first watch cross is unknown when the watch was silent (the 340P, the 400C of 4 Nov), when there was no file (11 Nov), or when the file holds 5 ticks (18 Nov). |
| 9 | Fills, concessions and fees are not modelled in the replays (bid to bid). The real sales include a concession (for example 7.65 bid, 7.50 fill on the 335P). |
| 10 | The "bid at least 9.05 at 12:02:35" for the 360P is inferred from the paper fill price. No quote exists for that instant (the postmortem says "unavailable"). |
| 11 | I assumed that `position_price_snapshot` carries the held read's bid and age when a read was used. I did not trace the write path. The five reads sent today did not coincide with a cross. |
| 12 | One log line is unexplained: the 14:16:52 read with `warm 0/0` (4.8 s, no retry). |
| 13 | I did not read R9's callers beyond `rules.py:687-791` and the `_long_term_intents` build. I did not design changes to R9. |
| 14 | No claim about edge. `long_term` stays at credence about 5% (CLAUDE.md). Fresher rows make the price honest; they do not make a signal. |

Scripts used (scratch only, not kept) are in the session scratchpad: a log parser per read, a SQL join of `long_term_prediction` with `long_term_decision_features`, a per-lot replay over `held_watch/*.jsonl` and `position_price_snapshot`, and a book rebuild of the pick. The method is in section 1 and in the table notes.
