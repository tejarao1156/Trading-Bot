# Frozen quote check, 19 Nov 2026

Read-only check. Written at about 14:30 ET. No request was sent to Webull. No file was changed except this one.
Data read: the option book (`~/.trading-bot/parquet/option_book`, dates 13, 16, 17, 18, 19 Nov), the held-watch files, the chain log lines (`logs/tbot.err.log`, read with `grep -a`), `position_price_snapshot` (read-only, schema only), and the code.

## 1. Answer in five lines

1. The "frozen quote" finding is **our pipeline, not Webull**. 99.93% of the frozen pairs (49,797 of 49,833 in the session) are warm-tier rows that the chain builder keeps in a cache and writes again on every read.
2. A carried row is a byte-identical copy of the earlier row, with a new `ingest_ts`. The vendor stamp inside it is old, and it says so (`quote_age_s` up to about 900 s).
3. On rows that were provably fetched in both reads, the "frozen" rate is **0.14% to 0.22%** of unchanged-quote pairs, not 74%. Not one of 3,879 fresh pairs with a TSLA move of $1 or more and `|delta|` of 0.30 or more had a frozen stamp.
4. No sign that option data became delayed after 18 Nov. Declared delay is 0 s on every chain line; the held-watch quotes are 2.1 s old at receipt (median); the numbers match 16, 17 and 18 Nov.
5. **N22 should not be built as written.** Its rule would trust copies that are up to 15 minutes old. Replace it (section 7).

## 2. Question 1: how a row reaches the option book

### 2.1 The path

| Step | Where | What happens |
|---|---|---|
| 1 | `webull_chain.py:1965-1967` | Hot band is asked. `hot_answers` holds only symbols answered in THIS read. |
| 2 | `webull_chain.py:2123-2124` | Warm slice is asked (`warm_cap` batches, stalest-asked first, priority class first). |
| 3 | `webull_chain.py:2139-2141` | `self._warm_cache.update(warm_answers)`. The cache holds whole vendor answers (`VendorQuote`) between reads. Arrival time goes in `_warm_received_at[sym] = now`. |
| 4 | `webull_chain.py:2142`, `3123-3151` | `_prune_warm_cache` drops a symbol that is not in this read's `universe.warm`, and any row held longer than `WARM_MAX_AGE_S` (900 s, line 355). |
| 5 | `webull_chain.py:2180` | `ingest_ts = self._wall_clock()`. One clock for the whole book, read after all requests ended. |
| 6 | `webull_chain.py:2186-2187` | `warm_only` = every cached warm answer not in `hot_answers`. **This is the carry.** |
| 7 | `webull_chain.py:2266-2268` | `_stamped(a, ingest_ts)` on hot answers and on `warm_only`; `all_quotes` joins them. |
| 8 | `webull_chain.py:2375` | `ChainSnapshot(ingest_ts=ingest_ts, quotes=all_quotes, ...)`. |
| 9 | `engine.py:1827`, `app.py:3206`, `3218`, `4294` | `last_snapshot` is set; `_record_history` calls `option_book.record(snap, asof)`. |
| 10 | `option_book.py:344-436` (`band_rows`) | One dict per quote in the band. |

### 2.2 Answers

| Question | Answer |
|---|---|
| Are held rows merged into the recorded snapshot? | **Yes, for the warm tier.** Step 6. Per read about 100 warm answers arrive (log median 100) and about 300 warm-like rows sit in the book. |
| Are timed-out hot rows carried? | **No.** A hot symbol is not in `universe.warm`, so step 4 deletes its cache entry before step 6. A hot row is in the book only if it answered in this read. The data agrees (section 4). |
| Does a whole old snapshot get written again? | Only when the market is shut (`engine.py:1778-1783`). The key is the same, so the load de-duplicates it. No pair arises. |

### 2.3 Which fields a carried row has

| Field | Value on a carried row | Source line |
|---|---|---|
| `bid, ask, sizes, last, last_trade_at, volume, open_interest, iv, delta, gamma, theta, vega` | Old (from the cached answer) | the cached `VendorQuote` |
| `quoted_at` | Old vendor stamp | `option_book.py:431`, `_stamped` `webull_chain.py:1432-1457` |
| `quote_age_s` | `ingest_ts` minus old stamp. **Honest.** Grows to about 900 s. | `option_book.py:432` |
| `ingest_ts` | **New.** Same for every row of the read. | `option_book.py:404` |
| `snapshot_ts` | New. Median stamp of the HOT rows only. | `webull_chain.py:2207` |
| `data_age_s` | New. A book value, from hot rows only (about 10 s). | `option_book.py:410` |
| `recorded_at` | New. | `option_book.py:435` |
| `field_sources` | `NULL` on all 119,139 rows today. | `option_book.py:433` |

### 2.4 Is there a field that separates "fetched in this read" from "carried"?

**No.** `OptionQuote` has no such field (searched `src/tbot/data/chain.py`). The recorder has no such column. Three things come close:

| Field | Why it does not do the job |
|---|---|
| `quote_age_s` | A quiet fresh row also has a large age. |
| `_warm_received_at` | In memory only. Not written to the book. Hot rows have none. |
| `data_age_s` | One number for the whole book. |

This is the defect to fix (section 7).

### 2.5 What "fetched p90" in the warm log line uses

`webull_chain.py:3068-3110`. It is `now` (the read's start clock) minus `_warm_received_at[sym]`, for the priority-window rows only (line 3091). "age (vendor stamp)" on the same line is `ingest_ts` minus the row's vendor stamp. The line says "rows held 210 of 210" because it counts cached rows. It does not say how many were fetched. "asked 60" says how many were sent, not how many answered.

Today, over 192 session lines: `asked` median 60 of 212 (28%). So about 72% of the window rows are carried in a typical read.
The median of (age p90 minus fetched p90) is **6 s**. So the vendor stamp of a row was only about 6 s older than the moment we fetched it. The age of these rows is the time they spent in our cache.

## 3. Question 2: where `quoted_at` comes from

| Item | Evidence |
|---|---|
| Parser | `webull_quotes.py:1401` (`quote_from_snapshot`): `quote_time=_when(row, "quote_time")`. `_when` (line 968) reads epoch milliseconds as aware UTC. |
| Chain builder | `webull_chain.py:2266-2267` and `_stamped`: `quoted_at = answer.quote_time`. |
| SDK | `.venv/lib/python3.12/site-packages/webull/data/quotes/option_market_data.py:55-67`. `get_option_snapshot` passes the JSON through. **The SDK does not define or explain `quote_time`.** I did not read Webull's web documents (no vendor request, no web). |
| Meaning, from our data | See below. |

What the data says `quote_time` is, on 19 Nov session rows:

| Test | Result |
|---|---|
| Not the last trade. `quoted_at` later than `last_trade_at` | 97.4% of 48,433 hot interior rows. Median 256 s later. Equal in 1.0%. |
| Not the snapshot time. On a fresh row it should move at every fetch | It stalls on quiet contracts (0.2% of unchanged pairs), while the greeks keep changing (33 of 36 pairs). |
| Moves when the quote changes | 100% (25,277 of 25,277 fresh changed pairs; 48,645 of 48,645 session pairs). |
| Moves when bid and ask are unchanged | 99.78% on fresh rows (16,071 of 16,107). The venue re-quotes at the same price. |

**Reading: `quote_time` is the time of the venue's latest quote update for that contract.** A quote that nobody updated keeps its old stamp. That is correct behaviour. It is an inference from our data, not from Webull's text.

The vendor greeks (`delta`, `iv`, `gamma`) are recomputed at each fetch. On fresh unchanged pairs the greeks differ in 99.4% of pairs (16,011 of 16,107). This is what makes a byte-identical row a copy (section 4.2).

## 4. Question 3: the test again, on rows that were fetched in both reads

### 4.1 Method chosen: (a), hot band, with full coverage

I chose (a). Reasons:

1. It rests on code that I read and on counts that I checked. A hot row is in the book only if it answered in that read (section 2.2). A read with "hot N/N" has every hot symbol answered.
2. I can find the hot rows in the book without the builder's private state. Rule: `dte <= 21` and `0.06 <= |delta| <= 0.70` (the live band: `app.py:11097-11100`; `SelectionBand` in `webull_chain.py:1173-1175`).
3. I checked the rule against the log. Per session read, the rule gives a median of 299.5 rows. The log's `hot_a` is 302. The mean difference is -2.7 rows (std 2.9; held contracts and probe answers explain the gap).
4. The strict set takes the interior, `0.10 <= |delta| <= 0.65` on both rows, so the edge of the band cannot mix in a warm row. Both reads must have `hot_a == hot_b`. 161 of 192 session reads qualify.

Why not (b) and (c) as the main method:

| Method | Use | Limit |
|---|---|---|
| (b) a field that changes only on a real fetch | Used as a **cross-check**. No field is guaranteed to change. The vendor greeks do change on fresh rows (99.4% of pairs). | It is an inference. |
| (c) the held watch | Used as a **cross-check**. It is an independent request path. | Six contracts, 463 ticks. The watch does not send during the chain's request window, so there is no pair at the same instant (0 chain rows have a tick within 3 s). |

Pair rule, as the first finding had it: per symbol, consecutive rows by `ingest_ts`, gap of 20 s or more. "Frozen" means bid and ask unchanged and `quoted_at` not later. Move of TSLA means `|underlying_last|` change between the two reads. **I rebuilt the test and it reproduced the 13:2x numbers** for the subsets (6,503 and 2,355; "two thirds" is 33,284 of 49,961 = 66.6%). The totals are larger now (49,961 frozen against 47,690) because about nine more reads were written.

### 4.2 The table

All pairs of 19 Nov, `underlying_last` for the move. "q not adv" = the stamp did not move.

| Set | Pairs | Same bid/ask | q not adv | % of same | Changed bid/ask | Changed and q adv | Frozen with move >= $1 | ... and `\|delta\|` >= 0.30 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A. All pairs (the first finding) | 118,649 | 67,956 | 49,961 | 73.5% | 50,693 | 50,693 (100%) | 6,503 | 2,355 |
| B. Session only (09:31-16:00) | 115,668 | 67,023 | 49,833 | 74.4% | 48,645 | 48,645 (100%) | 6,424 | 2,323 |
| C. Session, warm-like rows | 58,361 | 50,916 | 49,797 | 97.8% | 7,445 | 7,445 (100%) | 6,423 | 2,323 |
| D. Session, hot-like rows (fresh by code) | 57,307 | 16,107 | **36** | **0.22%** | 41,200 | 41,200 (100%) | **1** | **0** |
| **E. Hot interior, both reads hot N/N** | 34,760 | 9,483 | **13** | **0.14%** | 25,277 | 25,277 (100%) | **0** | **0** |

Fresh rows, big move (the case the first finding used):

| Set | Pairs with TSLA move >= $1 and `\|delta\|` >= 0.30 | Bid/ask unchanged | Stamp frozen |
|---|---:|---:|---:|
| D. Hot-like | 3,879 | 501 (12.9%) | **0** |
| E. Hot interior, full coverage | 2,565 | 360 (14.0%) | **0** |
| C. Warm-like (carried and refreshed) | 2,853 | 2,326 | 2,323 |

### 4.3 Proof that the frozen warm rows are copies

| Check | Result |
|---|---|
| Share of the frozen pairs that sit in the warm tier | 49,797 of 49,833 = **99.93%** (session) |
| Frozen pairs identical in all 14 vendor fields (bid, ask, 2 sizes, last, last trade time, volume, open interest, iv, delta, gamma, theta, vega, stamp) | 49,799 of 49,833 (99.93%) |
| Hot pairs identical in all 14 fields | **3 of 57,307** (0.005%) |
| Warm-like pairs identical in all 14 fields | 49,796 of 58,361 (85.3%) |
| Age of the later row of a frozen pair (`quote_age_s`) | p50 252 s, p99 850 s, max 1,001 s. Share above 900 s: 0.08%. This is the 900 s cache limit (`WARM_MAX_AGE_S`). A vendor that served old data would show no such cap. |
| Age of a hot row | p50 9.7 s, p90 13.2 s, p99 17.1 s |
| Carried steps between two refreshes of one warm symbol | median 4 reads, p90 11, max 14 |
| Refresh share per read, priority window (dte 22-90, `\|delta\|` 0.08-0.65) | 16.2% |
| Refresh share per read, rest of the warm tier | 4.5% |
| Refreshed warm rows in the book per read | median 50. The log's warm answers per read: median 100. In 149 of 193 reads the book count is at or below the log count. In the 44 other reads the log shows 0 warm requests and the excess is 1-5 rows (held contracts are hot even at dte 29). |

The rotation numbers (16.2% and 4.5% a read, median 4 steps) have the shape the code gives: 60 priority symbols a read of about 212, and 60 for the rest of about 720. I did not model them exactly, because about 40% of the warm answers fall outside the recorder's band.

Share of session book rows that are carried copies: 49,799 of 115,668 pairs = **43%**.
The minimum by construction (rows minus `hot_a` minus `warm_c`, from the log): 37.6%.

### 4.4 Cross-check (c): held contracts, same symbol, two states

Six contracts were held today and watched (`~/.trading-bot/held_watch/2026-11-19.jsonl`, 463 ticks, `quote_age_s` p50 2.1 s, p90 3.7 s, max 8.5 s). A held contract is always in the hot set (`select_universe`), so its chain row is fresh while it is held. When it is not held, a dte-29 contract is warm.

| State of the same contracts | Chain pairs | Frozen pairs |
|---|---:|---:|
| Held (hot), watch ticking | 104 | **0** |
| Not held, dte 29 (warm): TSLA261218P335, P340, P350, P355 | 655 | **541** |
| Not held, dte 15 (hot-like): TSLA261204C410, P360 | 326 | 0 |

Same vendor, same day, same contracts. The stamp freezes only in the warm state.

Agreement of the chain with the watch (held, 91 chain rows matched to the watch tick nearest in `quote_time`, median 12.6 s apart): mean mid difference $0.036. The watch's own mid change over 15 s is $0.069 (mean). The chain row is as close to the watch as the watch is to itself.

The watch quotes change often: on consecutive ticks about 6 s apart, the mid is unchanged in 51% of pairs. So "a quiet price" is normal at a short span. At the chain's 60 s span, 28% of fresh pairs keep the same bid and ask (9,483 of 34,760).

### 4.5 What survives of the first finding

| Claim | Status |
|---|---|
| "The stamp moves when bid or ask change" (48,695 of 48,695) | **Survives.** 100% on fresh rows too. |
| "74% of unchanged quotes kept the old stamp" | Reproduced (73.5%). **It measures our carry, not Webull.** On fresh rows it is 0.14% to 0.22%. |
| "About two thirds of the frozen pairs came while TSLA moved $0.30 or more" | Reproduced (66.6%). **99.7% of those pairs are warm copies** (33,183 of 33,284). A copy is old by construction, so TSLA moved over its real age. |
| "Stale Webull snapshots, a real data problem" | **Not supported.** 0 of 3,879 fresh pairs with a $1 move and delta 0.30 or more had a frozen stamp. |
| "The stamp means last change" | Survives with a small change: last quote **update**. A fresh unchanged quote still moves the stamp in 99.8% of pairs. |

The 36 hot-like frozen pairs (0.07% of 49,833): mostly quiet, deep out-of-the-money contracts (`|delta|` 0.15 or less in 30 of 36; the other 6 are 0.18 to 0.70). The stamp stands still while the age grows by about 60 s a read and the greeks change. Example: TSLA261130P00325000, 13:01 to 13:06, ages 94, 154, 216, 272 s. That is a fresh fetch of a contract nobody quoted. Only 3 of the 36 are byte-identical (gap 122 to 240 s, so a read was missed; delta 0.06 and 0.70, at the band edge). Those 3 are probably cache copies.
Clusters: 24 of the 36 fall in 13:01-13:06 on 19 Nov, all expiry 30 Nov, while TSLA was nearly flat (move $0.09 at 13:04). I looked at the 13:01 and 13:04 reads. In each, 6 of 50 rows of that expiry kept the old stamp. They are mixed with rows whose stamp advanced, at deltas from 0.06 to 0.35. It is not one stale batch. On 18 Nov, 21 of 33 come from two puts (261204P315 and P320, delta 0.07 to 0.08).

## 5. Question 4: real-time or delayed

### 5.1 Evidence

The 17 Nov plan records two pages: the app screens had "OPRA Real-Time Data, Free, Authorized, Expire on 11/18/2026". The API permission "OPRA Real-Time Non-Display" shows "Renewal on 11/25/2026" (`docs/PLAN-2026-11-17-NIGHT-REVIEW-AND-NEXT.md:206`, D7 at line 1005). The plan expected old prices at 09:31 on 19 Nov if the first one mattered. The data below says it did not.

Session values (09:31-16:00 ET) per day:

| Measure | 13 Nov | 16 Nov | 17 Nov | 18 Nov | **19 Nov** |
|---|---:|---:|---:|---:|---:|
| Book reads in session | 35 | 39 | 8 | 356 | 198 |
| Declared delay in the chain log line | no log kept | 0 s | 0 s | 0 s | **0 s (all 214 lines)** |
| Age basis | n/a | measured_stamps | measured_stamps | measured_stamps | measured_stamps |
| `age_is_measured` / `assumed_delay_s` | True / null | True / null | True / null | True / null | **True / null** |
| Hot row `quote_age_s` p50 / p90 | 8.7 / 12.6 | 8.3 / 12.3 | 8.6 / 12.1 | 9.3 / 13.2 | **9.7 / 13.2** |
| Log "age" p50 / p90 | n/a | 8 / 11 | 8.5 / 10.6 | 10 / 12 | **10 / 13** |
| Chain cycle seconds p50 | n/a | 10.5 | 10.6 | 9.5 | **10.0** |
| Watch `quote_age_s` p50 / p90 | no watch | 2.2 / 5.1 | 2.6 / 7.0 | 3.8 / 9.9 (10 ticks) | **2.1 / 3.7** |
| Implied spot minus stock print, p50 / p90 | 0.09 / 0.22 | 0.06 / 0.16 | 0.24 / 0.29 | 0.10 / 0.22 | **0.11 / 0.25** |
| Hot-like frozen, share of unchanged pairs | 0.14% | 0.48% | 0% (0 of 592) | 0.07% | **0.22%** |
| Hot interior, full coverage, frozen of unchanged | no full reads | 3 of 819 | 0 of 83 | 1 of 33,870 | **13 of 9,483** |
| Frozen share of unchanged pairs, session, all rows | 29% | 36% | 5% | 67% | 74% |
| Warm-like share of pairs, session | 7% | 11% | 3% | 50% | 50% |

### 5.2 Reading

1. A 15-minute delay would give ages near 900 s, a declared delay of 15 min and a parity spot that lags the stock print by a 15-minute TSLA move (dollars). None of this appears. The age stays at about 10 s and the parity gap at about $0.10 on 19 Nov, as on 18 Nov. The watch reads 2 s.
2. Not one watch tick today is older than 8.5 s (463 ticks).
3. The frozen share of unchanged pairs (session, all rows) rises and falls with the share of warm rows in the book (the last two rows): 29%, 36%, 5%, 67%, 74% against 7%, 11%, 3%, 50%, 50%. It does not jump on 19 Nov. 18 Nov (67%) had the same wide warm band as 19 Nov (74%), and on 18 Nov the OPRA permission was still valid on the app page.
4. The hot-row frozen rate on 19 Nov (0.22%) is inside the 13-19 Nov range (0.07% to 0.48%). Counts are small (36, 33, 10, 2). I would not read a trend in them.
5. The hot row age of about 10 s is mostly our own cycle. Per read, the median hot age correlates 0.91 with the cycle time, and the median of the difference is 0.5 s. The vendor stamp of a hot row sits at the start of the read (median +0.6 s, p10 -2.7 s, p90 +2.5 s), and `ingest_ts` is written after the whole cycle (`webull_chain.py:2180`). The watch measures the vendor age directly: 2 s. This makes the book age read about 8 s high. It errs on the safe side. I did not check any gate that depends on it.

**Verdict: no sign of a delayed feed on 19 Nov.** The API entitlement seems to work. Not proven: I cannot read the entitlement itself, and I sent no request.

## 6. Question 5: how much is Webull, how much is us

| Part of the 49,833 frozen session pairs | Pairs | Share | Reading |
|---|---:|---:|---|
| Warm-tier copies from our cache | 49,797 | **99.93%** | Pipeline |
| Hot rows, unchanged quote, stamp stands still | 36 | 0.07% | Quiet contracts at the venue. Not stale snapshots (greeks moved in 33 of 36). |

Not separable from the book alone: warm rows that were really asked in a read and came back unchanged. If Webull froze those at the hot rate (0.2%), this adds at most about 20 pairs (0.2% of the 8,564 refreshed warm pairs). I did not find any.

**Result: about 99.9% pipeline, at most 0.1% venue, and that part is a quiet quote, not a data fault.**

A real vendor problem does exist, and it is a different one. Webull answers slowly and some batches time out. Today, 09:30 to 13:59: 876 "snapshot failed for 20 symbol(s) (Read timed out, read timeout=3.0)" lines. In 191 of 234 option-read log lines at least one retry was used. This loses rows. It does not freeze them.

A pipeline fact that follows: in 39 of 193 session reads the warm tier got **no request at all** (`warm 0/0`; example 10:06:20, six hot batches timed out and the retries used the request budget). Priority-window age p90 (the log line), median per hour: 09h 305 s, 10h 547 s, 11h 605 s, 12h 486 s, 13h 340 s. In 85% of session reads it is above the 300 s of R9. **Item 9b's acceptance line (p90 under 300 s) is not met today.** The cause is our rotation and the vendor timeouts. The stamp is not the cause.

## 7. What changes in N22 (`docs/PLAN-2026-11-19-EVENING-BUILD.md:126`, B13b line 58)

Do these before any build:

| # | Change | Why |
|---|---|---|
| 1 | **Strike the sentence** "those are stale Webull snapshots, a real data problem". Also strike "(real stale data)" in B13b. | Section 4.5. 99.93% is our cache. |
| 2 | **Do not build the proposed rule** ("treat an unchanged quote as current when TSLA's move times delta is under half a tick"). | It would make a carried copy current. A copy is up to 15 minutes old, and TSLA is often flat for a few minutes. R9 would pass old prices exactly where our data is oldest. It also has little to act on: fresh rows are frozen in 0.07% of hot pairs, and in 0 of 3,879 big-move cases. |
| 3 | Keep R9 and the exits' 30 s fresh-bid rule as they are. | Hot rows: p99 age 17 s. Held lots are hot, and the HELD-WATCH-ACT read supplies a fresh bid. The stamp is honest about a copy's age. |
| 4 | **New record-only item: mark every row as fetched or carried.** Add `fetched_at` (the instant the answer arrived; `_warm_received_at` already has it for warm rows; hot rows get this read's instant) and a flag `carried` to `OptionQuote`, to the book schema and to the dashboard notes. No decision reads them. | Section 2.4. Without it, every study of the book can repeat this mistake. Four things to name before the build: the writer (`_ask`/`_warm_received_at`, each read), the reader (the recorder and the studies), the restart (the cache is empty after a restart, so the first read has no carried rows), and the older parquet files that lack the columns (`load_option_book` already handles missing columns; test it). |
| 5 | **Check every reader of the book** that groups by `ingest_ts` and treats all rows as "seen then": the learning loop replay, the Strategy Lab, `shadow_prediction` pricing, the EOD review. A carried warm row has a fresh `ingest_ts` and an old price. `quote_age_s` is honest; `ingest_ts` and `data_age_s` are not a per-row age. | CLAUDE.md section 2: "Unknown is not zero". 43% of the session rows are copies. |
| 6 | Move the real work to a new research item: why `long_term` candidates are stale. Questions: `asked` is not `answered` (timeouts reset a symbol's place in the rotation, line 2135-2137 and the `_warm_last_asked` update); `warm 0/0` in 20% of reads; the priority share (3 of 6 batches); a one-batch read of the top candidates at decision time (the HELD-WATCH-ACT pattern, inside the request window). Report before any build; it touches a money path. | Section 6. |
| 7 | Add to the plan text: the test `test_a_frozen_quote_after_a_big_move_was_trusted` would assert the wrong thing. Replace both tests in N22 with: `test_a_carried_row_was_counted_as_a_fresh_quote` (a row held from an earlier read must carry `carried=True`) and `test_a_quiet_deep_otm_quote_was_read_as_a_vendor_fault` (a fresh unchanged stamp with changed greeks is not a fault). | CLAUDE.md working practice: a test named after the mistake. |

## 8. Limits of this check

| Limit | Effect |
|---|---|
| No vendor request and no Webull documents read | The meaning of `quote_time` is inferred from the data, not from Webull's text. |
| Hot rows are found by a rule on the vendor delta | Checked against the log (mean -2.7 of about 300). Strict set (interior, both reads full) gives the same answer. |
| Chain log lines are matched to book reads by time (within 3 s) | 200 of 200 reads on 19 Nov matched. |
| Watch and chain never overlap in time | Cross-check (c) is a same-contract natural experiment, not a same-instant comparison. |
| The watch file grew while I worked (463 ticks at first read, 481 at the last) | Small counts differ by that much between sections. Medians did not change. |
| A "carried copy" is an inference from byte identity | In the hot rows, identity is 0.005% (3 of 57,307), so a false match is rare. I could not test it on warm rows that were truly asked, because the book has no fetched flag (section 2.4). |
| Six held contracts | Cross-check only. The conclusion rests on 57,307 hot pairs. |
| The book grew while I worked (118,821 rows at the time of the table; 114,222 at 13:2x) | Subset counts matched the first finding exactly; totals are higher. |
| 17 Nov has 8 session reads | Day comparison on 17 Nov is weak. |
| "Delayed vs real-time" is judged from age, declared delay, parity spot and watch age | The entitlement itself is not readable from here. |
| I did not read `risk/rules.py` R9 or the exits' code in this check | The effect of the cycle-time age overstatement (section 5.2, point 5) on a gate is not traced. |

Scripts (scratch only, not kept): `…/scratchpad/{common,pairs,analyze,final,chk1..chk15}.py` in the session scratchpad. The method is in section 4.1; the pair rule is simple enough to rerun with pandas and pyarrow.
