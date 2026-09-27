# Independent verification: WB-2 (G2, the Webull primary-chain builder) at `ec7a3a0`, round 6

Verifier: independent. I did not write this code. I ran every check before I read any earlier verifier note. I read `fix-WB-2-verify.round1.md` only at the end, to see whether my findings were new.
- Worktree `wf_56dc72dd-f72-2`, `git checkout --detach ec7a3a0`.
- Fork point with `base_tsla`: `5e74f76`. `base_tsla` is now at `8ad4e4b`, which includes W6-14 and W6-15.
- Design read: `docs/audit/DESIGN-webull-primary-chain.md`, sections 1, 5, 6 (G2 and the reader protocol), 7, 9 (including N1 and N2) and 10.
- This file replaced an earlier `fix-WB-2-verify.md` that was a truncated copy of `fix-WB-2-verify.round2.md`. `cmp` confirms it was a strict prefix of that file, so no content was lost. The rounds 1 to 4 notes are unchanged.

**Verdict: safe_to_merge = true.**
- **Blocking findings open against this merge: 0.**
- **Two findings must be settled before `TBOT_WEBULL_CHAIN` is ever set.** They are §5-P1 and §5-P2 below. Both appear only on a 15-minute-delayed feed, which is the only regime measured on the real venue so far. They cannot affect the running bot today, because nothing in `src/` calls the builder.
- Everything else passed:
  - ruff is clean, and the full suite is green.
  - All 74 new tests fail when the defect they are named after is put back. None of them passes both ways.
  - With the switch off, behaviour is unchanged.
  - There is no path from Webull DATA credentials to any order call.
  - The ledger replay works.

---

## 0. What the change contains

`git diff --stat 5e74f76...ec7a3a0` (this group's own diff):

| file | change |
|---|---|
| `src/tbot/data/webull_chain.py` | new, 1,575 lines |
| `src/tbot/data/chain.py` | +69 / -14 |
| `scripts/measure_webull_chain.py` | new, 506 lines |
| `scripts/compare_webull_chain.py` | the `.env` load moved from import into `main()`, using the bot's own loader |
| `tests/conftest.py` | +113: two autouse fixtures that blank the Webull DATA switches and settings and fail any test that inherits a reader |
| `tests/test_webull_chain_builder.py` | new, 45 tests |
| `tests/test_webull_chain_safety.py` | new, 6 tests |
| `tests/test_webull_chain_suite_isolation.py` | new, 4 tests |
| `tests/test_measure_webull_chain.py` | new, 19 tests |

**`chain.py` changes one line of code.** I stripped every docstring and string expression from the base and head versions and compared the unparsed ASTs. The only difference is one new dataclass field:
`ChainSnapshot.age_basis: str | None = None`.
- Every `ChainSnapshot(...)` call in `src`, `scripts` and `tests` uses keyword arguments, so inserting the field changes no call's meaning.
- Nothing serialises the dataclass by position: there is no `astuple`, `fields()` or `pickle` over it.

**File-ownership departures from design §6.** G2 owns `chain.py` for docstrings only. This change adds a field there (N2, the architect's round-4 addition). It also edits `tests/conftest.py`, which is shared, and `scripts/compare_webull_chain.py`.
- A trial merge with the current `base_tsla` is clean: `git merge-tree --write-tree ec7a3a0 base_tsla` reports no conflicts.
- Merge WB-2 before any other group that touches `conftest.py`.

## 1. ruff and the full suite (step 1)

- `ruff check src tests scripts`: **All checks passed!** (exit 0).
- Full suite, `pytest -q -p no:randomly --junitxml`, counted from the XML and not from the summary line:
  **tests 5,763, failures 0, errors 0, skipped 10.** Time was 204.8 s.
- The 74 new tests are all in that run, and all 74 pass: builder 45, measure 19, safety 6, suite isolation 4.

## 2. Mutation proof of every new test (step 2)

**Method.** I ran the mutations in a separate copy of the tree in the scratchpad, never in this worktree.
- For each mutation, a harness put the defect back into the source by exact string replacement, ran the named tests with `--junitxml`, and restored the file.
- **99 mutation runs** in total, with 0 setup errors (every target string matched exactly once).

**Result: 74 of 74 tests fail when their defect is put back. 0 are decorative.**

| test (builder) | defect put back | result |
|---|---|---|
| contracts_the_account_can_buy_were_left_out_of_the_quoted_band | COLD_IV 0.60; COLD_IV 0.85 (no longer the smallest value that covers the band) | FAIL, FAIL |
| a_held_contract_outside_the_band_went_unquoted | held set ignored | FAIL |
| an_adjusted_series_entered_the_book | root checks removed | FAIL |
| a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles | warm rows restamped with `ingest_ts` | FAIL |
| the_book_age_was_the_freshest_row_not_the_typical_one | `max(stamps)` instead of the median | FAIL |
| a_declared_delay_worse_than_a_fresh_stamp_was_ignored | declared delays dropped | FAIL |
| a_declared_delay_was_indistinguishable_from_a_measured_stamp | label says "measured_stamps"; `age_basis` not passed | FAIL, FAIL |
| an_unstamped_hot_book_was_reported_as_zero_age | assumed delay 0 | FAIL |
| an_unstamped_hot_book_with_no_declared_delay_was_refused | ships as measured, age 0 | FAIL |
| a_delayed_book_was_paired_with_a_live_spot | hot-age pairing check removed | FAIL |
| a_partial_answer_was_filled_from_another_source | coverage floor removed | FAIL |
| a_hot_band_that_asked_nothing_was_reported_as_fully_covered | 0/0 read as 100% coverage | FAIL |
| a_cycle_that_never_cleared_coverage_never_learned_a_real_delta | deltas learned only after the coverage check passes | FAIL |
| an_omitted_vendor_delta_was_cached_as_zero_and_demoted_the_contract | a 0.0 delta is cached | FAIL |
| a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked | marks every intended symbol as asked, not only those sent | FAIL |
| an_unstamped_warm_row_never_aged_out_of_the_cache | unstamped rows get age 0 | FAIL |
| the_cross_check_asked_webull_twice_in_one_cycle | no memo; a `SourceNotDue` result not memoised | FAIL, FAIL |
| an_unreadable_listing_with_a_closed_breaker_was_recorded_as_not_asked | always `SourceNotDue` | FAIL |
| an_open_breaker_was_recorded_as_a_failure | open breaker returns `None` | FAIL |
| a_slow_venue_spent_the_cycle | no budget check | FAIL (survives the "checked after" variant; see note a) |
| a_request_was_issued_after_the_budget_was_already_spent | no budget check; budget checked after the request | FAIL, FAIL |
| a_cold_cycle_ignored_the_published_rate_limit | snapshot limiter removed | FAIL (the acceptance test fails too) |
| the_listing_was_refetched_on_every_restart | persisted listing never reused | FAIL (survives "any market date"; see note b) |
| a_stale_same_day_listing_was_never_refreshed_intraday | "same market date means nothing to refresh" guard | FAIL |
| one_unreadable_refresh_page_froze_the_listing_for_the_day | `started` flag set before the result is checked | FAIL |
| a_full_cold_start_and_warm_sweep_reproduce_the_measured_book | warm floor 0.02; warm floor 0.01 | FAIL, FAIL |
| a_refused_cycle_reported_the_previous_cycles_stats | stats not reset | FAIL |
| a_stale_stock_print_was_shipped_as_this_cycles_underlying | previous print shipped; prior spot at any age | FAIL, FAIL |
| a_live_book_was_paired_with_a_stale_stock_print | print-age check removed | FAIL |
| a_declared_delay_equal_to_the_measured_age_was_labelled_declared | `>=` instead of `>` | FAIL |
| an_old_stock_print_was_flagged_realtime | always True; unstamped defaults to True | FAIL, FAIL |
| a_held_contract_missing_from_the_listing_went_unquoted | unlisted held skipped; other root allowed; expired listed allowed | FAIL x3 |
| an_unanswered_re_ask_kept_an_unstamped_warm_row_alive | pruned by when last asked | FAIL |
| an_unstamped_warm_delta_was_refreshed_as_new_every_cycle | re-dated every cycle | FAIL |
| a_wing_sweeps_iv_overwrote_this_cycles_at_the_money_iv | warm-only IV pass | FAIL |
| a_measured_age_that_contradicted_the_declared_delay_went_unlogged | logged only when declared wins | FAIL |
| the_cycle_line_reported_warm_coverage_against_symbols_never_asked | intended-count denominator; stock age missing | FAIL, FAIL |
| the_per_contract_memory_grew_without_bound | prune removed | FAIL |
| a_non_standard_or_unlisted_contract_entered_the_listing | def_type, multiplier, status, expiry and unknown-multiplier checks, each removed on its own | FAIL x5 |
| a_half_paged_listing_refresh_replaced_the_complete_one | swapped in after every page | FAIL |
| a_listing_page_through_ignored_the_published_rate_limit | listing limiter removed | FAIL |
| a_naive_now_was_accepted_as_utc | naive `now` coerced to UTC | FAIL |
| a_listing_from_last_night_was_reused_after_midnight | UTC date; any market date reused | FAIL, FAIL |
| an_even_count_median_age_took_the_fresher_middle_row | upper middle value | FAIL |
| a_reader_that_broke_its_never_raises_promise_crashed_the_cycle | exception re-raised | FAIL |

| test (safety, isolation, measure) | defect put back | result |
|---|---|---|
| safety: can_reach_neither_the_sdk_nor_the_broker | `import webull.trade`; `from tbot.broker import webull` | FAIL, FAIL |
| safety: defines_no_way_to_place_an_order | `place_order` method | FAIL |
| safety: holds_no_account_for_an_order_to_reach | `account_id` in the source | FAIL |
| safety: never_names_the_credentialed_reader_module | the reader module named in a comment | FAIL |
| safety: reads_no_webull_credential_directly | `"WEBULL_DATA_APP_KEY"` literal | FAIL |
| safety: an_unarmed_bot_built_the_chain_builder_or_its_reader | `app.build` constructs the builder; `webull_chain` added to the router | FAIL, FAIL |
| isolation: a_module_loaded_the_operators_env_at_import | literal round-4 block in `compare_webull_chain.py`; direct `load_dotenv` in the measure script; `os.environ[...]=` at import | FAIL x3 (survives wrapper or alias calls; see note c) |
| isolation: a_script_read_the_env_with_a_different_parser_than_the_bot | `from dotenv import load_dotenv` | FAIL |
| isolation: the_suite_ran_with_the_operators_webull_switches_live | blanking body removed; blanking fixture not autouse and not depended on | FAIL, FAIL |
| isolation: collecting_the_suite_armed_a_production_webull_reader | blanking gone; alarm gone; host half of the alarm gone; key half gone; not autouse | FAIL x5 |
| measure: both Pyth-key tests | `PYTH_KEY = "underlying_realtime"` | FAIL, FAIL |
| measure: remaining 17 tests | one natural defect each: hot filter, empty hot set, M2 pairing, M2 empty, M3 quotable filter, M3 empty, DTE range, UTC date, parity None, parity `abs` (both orders), temp directory not removed, bot's own `data/` directory, explicit directory deleted, breaker not counted, `.env` loaded at import, python-dotenv, `main` loads nothing, `exec_module` at collection | all FAIL |

**Notes on the four survivals.** None of them makes a test decorative, because in each case the named mistake itself is caught.
- **(a)** `test_a_slow_venue_spent_the_cycle` still passes when the budget is checked *after* each request. That variant is exactly what `test_a_request_was_issued_after_the_budget_was_already_spent` catches, and it does.
- **(b)** `test_the_listing_was_refetched_on_every_restart` still passes when the market-date check is removed. Its first half is protected by the 4 h age check instead, because yesterday's listing is 24 h old. `test_a_listing_from_last_night_was_reused_after_midnight` catches this variant.
- **(c)** `test_a_module_loaded_the_operators_env_at_import` matches `load_dotenv` and `putenv` by the called name. Two variants pass it: `_load_env(ENV_FILE)` (a wrapper) at import in the measure script, and `_ld(...)` (an alias) at import in the compare script.
  - For the measure script, the dynamic test `test_importing_the_measurement_script_loaded_the_operators_env` still catches the wrapper (mutation m15 fails).
  - **For `compare_webull_chain.py`, nothing catches an aliased or wrapped load at import.** This is non-blocking: nothing in the suite imports that script. A cheap hardening is the same subprocess import probe applied to every file in `scripts/`.

## 3. Design conformance, and switch off means unchanged (step 3)

**Matches the design (§1, §5, §6 G2, §10 including N1 and N2)**
- **Pure builder.** No `webull.*` SDK and no `tbot.broker` import. The reader module is never named. The reader is a duck type.
- **Listing.**
  - Paged to the end, with the §1 filters.
  - Written to a temp file and renamed atomically.
  - Reused only for the same Eastern market date and when under 4 h old.
  - A cold load raises `SourceNotDue` when the budget or the rate limit runs out.
  - A warm refresh reads at most 2 pages a cycle and is swapped in only when complete.
  - An unreadable page with the breaker closed is recorded as a failure, not as "not asked".
- **Selection.**
  - Hot band: held positions first (including ones missing from the listing), abs(delta) 0.06-0.70, DTE 45 or less.
  - Warm band: both legs of each strike.
  - Delta comes from a vendor value under 10 min old, else a Black-Scholes estimate with that expiry's at-the-money IV, else `COLD_IV`.
- **Budget and rate.**
  - Requests are serial, 20 symbols each.
  - The 6 s budget is checked before every request.
  - Each endpoint has its own rolling limit of 24 requests per 60 s (§10), enforced by not asking and never by sleeping.
  - A per-cycle memo covers both results and `SourceNotDue`.
- **Assembly.**
  - `source="webull_chain"`, and every field comes from Webull.
  - Each row keeps its own vendor `quoted_at`.
  - The book is refused when hot coverage is below 0.90, or when the hot band asked nothing.
  - Book age is the worse of the median measured hot-row age and the declared delay (N1).
  - An omitted delta is never cached as 0.0 (N2).
  - Spot comes from parity. The stock print is used only when both the book and the print are 60 s old or less.
  - `underlying_realtime` is based on the print's own age: None when unstamped.
- **Failure handling.** An open breaker raises `SourceNotDue`. Any other exception is logged and the cycle returns `None`. The cycle never raises.
- **One departure:** `ingest_ts` is read after the warm sweep, not "when the last hot batch returned" (§1). It can only make the measured age slightly older, which is the conservative direction.

**G2 acceptance, re-measured with my own probe.** A fake reader serves the 2026-09-03 fixture, every row stamped 2 s old, over 30 cycles:
- **Requests.**
  - Cycle 0 (cold): 24 snapshot requests, 1 listing page and 1 stock request. It returns **None**: the wide `COLD_IV` band hits the 24-request limit, and hot coverage falls below 90%.
  - From cycle 1: **25 requests a cycle** (1 stock, 21 hot, 3 warm). The design bound is 1 + 21 + 6 = 28.
- **Hot band:** 410 contracts, matching F4's 410.
- **Parity spot:** 372.77.
- **Net GEX:** 600.5M against 734.6M, which is **-18.3%**. The gate is ±20%.
- **Flip:** 341.45 against this code's own full-book flip of 343.30, a gap of **$1.85**. The gate is $2.
  - Measured against the literal $343.53 in design F3, the gap is **$2.08**, which misses the gate by $0.08.
  - The test uses the same-code baseline, which is the fair comparison. The margin is $0.15 on one book (n=1).
- **Trade band:** 350 of 350 contracts are in the hot band from cycle 5 onward.
- **Cold start costs one cycle:** the first cycle after every restart ships no Webull book, and the router falls back to Cboe. This is honest, and it should be stated in the G4 runbook.

**Switch off means unchanged.**
- In this commit, nothing in `src/` imports `webull_chain`. The only importers are `scripts/measure_webull_chain.py` and the tests.
- `app.py` is not changed. `webull_quotes.py` is not changed.
- `test_an_unarmed_bot_built_the_chain_builder_or_its_reader` builds the app unarmed and watches construction. Both of its mutations make it fail.
- My replay `build()` (§5) shows the router fetchers `['cboe_delayed', 'nasdaq_chain', 'yahoo_chain']`, identical to base.
- The new `age_basis` field defaults to `None`, and no reader in `src/` branches on it.
- The measure script with no keys, run under `env -i`, prints "nothing measured: not armed" and makes no request.

## 4. Call path from `tbot.app:main`, and the safety invariant (step 4)

- `main` calls `build`, which builds a `ChainRouter` whose fetchers are cboe, nasdaq and yahoo. **`WebullChainBuilder` is on no live path**; G4 will wire it.
- The one Webull DATA object in the live path is unchanged by this group: `WebullQuotes.from_env(env)` at `app.py:4920`. It feeds only `_measure_quotes` through `measured_quotes.overlays(...)`, which returns a snapshot.
- `webull_quotes.py` imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient`. It has no `TradeClient`, no `webull.trade` and no `tbot.broker`.
- `webull_chain.py` and `measure_webull_chain.py` contain no order-method name, no `account_id` and no trade import. Mutations s1, s1b, s2 and s3 prove that the safety tests catch each of these.
- **No path from Webull DATA credentials to any order call exists at `ec7a3a0`.**
- The new `conftest.py` fixtures also stop the suite itself from arming a DATA reader from the operator's environment. Mutations i4a to i4e show this.
- **Code that can raise.** `fetch` raises `ValueError` for a naive `now`, and `SourceNotDue`. `StockPrint` raises `ValueError` for a naive stamp. None of these is reachable from boot or replay today.
  - Their only caller, the measure script, catches `Exception`.
  - `ChainRouter` catches `SourceNotDue` and `Exception` around fetchers (`chain_router.py:729,747`), and catches `Exception` in the cross-check.

## 5. Findings

### Merge-blocking: none.

### Must be settled before `TBOT_WEBULL_CHAIN` is set (pre-arming blockers)

**P1. On a delayed feed the warm sweep is thrown away every cycle, and the G2 acceptance fails.** Round-1 verifier finding M1 is still open. I reproduced it independently before reading round 1.
- `WARM_MAX_AGE_S = 900` is measured against the vendor stamp. The sandbox's rows arrive 901-915 s old.
- Probe: the same fixture run as above, with every row stamped 905 s old and `delay_minutes=15`.
  - **Warm cache: 0 entries on every cycle.** Warm requests go out (60 of 60 answered) and are pruned the same cycle, so the book is hot rows only: 364 quotes.
  - **GEX: -43.2%, and the flip gap is $7.38**, against the G2 gates of ±20% and $2.
- Hot rows the same age are shipped, while warm rows are dropped. That asymmetry was not the design's intent: §1 says warm rows can be "up to 5 minutes older than hot rows".
- **The §7 arming gate would not catch this.** M1 allows a delayed p90 of up to 1,200 s, and M8 (GEX against Cboe) is not gated.

**P2. On a delayed feed, 11 of the 350 trade-band contracts are never asked about.**
- `DELTA_CACHE_MAX_AGE_S = 600` is also measured against the vendor stamp. A 905 s stamp means no cached vendor delta is ever used, so selection falls back to a flat per-expiry at-the-money IV that ignores skew.
- Same 905 s probe: **339 of the 350 trade-band contracts are in the hot band from cycle 5 on.** With 2 s stamps it is 350 of 350.
- CLAUDE.md, "rank only what you can buy": a contract that is never asked about can never be proposed.
- The hot-coverage check does not flag this, because coverage is answered ÷ selected, not ÷ tradeable.

Both findings follow the design text literally. The design did not reconcile its own age constants with its measured delayed regime, so this is for the architect: for example, age warm rows and cached deltas by arrival time, or relative to the hot book's age. Either change lands in G2's own file.

### Non-blocking

- **N-a.** `ChainSnapshot.age_basis` has no reader: nothing in `src/` and not the measure script. This is the "provenance computed and read by nobody" pattern CLAUDE.md names. G4 should surface it (log, `/api/health` or dashboard), or it should go.
- **N-b.** Survival (c) in §2: the import-time `.env` guard matches by name only.
- **N-c.** The flip margin is $0.15 against the same-code baseline, and the literal design figure misses by $0.08. This is n=1, and it is stated as such.
- **N-d.** The rate limiter records each request at the cycle's `now`, not at the time it was sent. With uniform timing inside a 6 s cycle and a 60 s cadence, any real 60 s window holds at most about 24 requests. This rests on that timing assumption, which the class docstring states.

## 6. Ledger replay (step 5): **ok**

- **The copy.** The live ledger was opened **once**, through `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`, and copied with the SQLite backup API into `<worktree>/wb2_verify_ledger_copy.sqlite3`. Using the backup API means pages still in the WAL file were included.
- **`rebuild_portfolio(conn, 100000.0)`:** OK. Cash is **99,934.51** with 0 open positions. This matches the W6-9 verifier's figure for the same ledger to the cent.
- **`build(env)`:** OK. The environment was the copy, a temp data directory, `TBOT_PROFILE=paper`, `TBOT_DRY_RUN=true`, and every Webull key blank. It returns an `Application`.
  - "Replayed 50 fills from the ledger: cash $934.51, 0 open."
  - The known 3 cross-venue fills were skipped and reported as one ERROR line.
  - The desk halted at boot as designed: the ledger has Webull fills and no venue was armed.
  - Router fetchers are `['cboe_delayed', 'nasdaq_chain', 'yahoo_chain']`.
- **Clean-up.** The copy was deleted, along with any -wal, -shm or -journal files. `build()` also wrote `lessons.json` beside the copy, and I deleted that as well.

## 7. Hygiene and safety

- The live bot (`ai.wybe.tbot`, port 8787) was not restarted, stopped, reconfigured or queried. No `.env` or plist was read for credentials or edited. No order was placed, cancelled, amended or previewed. No Webull host was contacted: the measure script was run only with no keys.
- `git status --porcelain --ignored` in the worktree is **empty**. I removed `.ruff_cache`, every `__pycache__` and the `lessons.json` written by the replay `build()`.
- The mutation copy lived only in my scratchpad, and I removed it. I also removed one temp directory that my m12 mutation left behind (`webull_chain_measure_oer7ox8u`). Three older `webull_chain_measure_*` directories in `$TMPDIR` pre-date this session and are not mine, so I left them.
- I did no merge, rebase or push, and moved no branch. The worktree is on a detached HEAD at `ec7a3a0`.
