# Independent verification: WB-2 (G2, the Webull primary-chain builder) at `376a0b6`, round 2

Verifier: independent. I did not write this code and did not rely on the author's report. I did not read the builder's report or the round-1 notes before running anything.
Worktree `wf_ad7afca2-571-4`, `git checkout --detach 376a0b699f7edb4d1cb77be83c78f32f6f811ce6`.
Design: `docs/audit/DESIGN-webull-primary-chain.md`, sections 1, 6 (G2 and the reader protocol), 9 and 10.
The round-1 notes (commit `1eecb4c`) are kept unchanged at `fix-WB-2-verify.round1.md`.

**Verdict: safe_to_merge = false.**
- 3 blocking findings are open. All three are small, and none of them can degrade the running bot today, because nothing in `src` calls the builder yet.
- The verdict is false because step 2 found a decorative test, and step 3 found two measured departures from design section 1, one of them on a path that a named G2 test was meant to guard.
- Everything else passed: ruff, the full suite, 25 of 26 mutation proofs, the safety invariant, and the boot plus ledger replay (which matches the live book to the cent).

---

## 0. What the change contains

`git diff d41a793..376a0b6 --stat` (d41a793 is the merge-base with `base_tsla`):

| file | change |
|---|---|
| `src/tbot/data/webull_chain.py` | new, 1,258 lines |
| `src/tbot/data/chain.py` | +35 / -6 |
| `tests/test_webull_chain_builder.py` | new, 21 tests |
| `tests/test_webull_chain_safety.py` | new, 5 tests |
| `scripts/measure_webull_chain.py` | new |

- **`chain.py` has docstring changes only.** I stripped every string-expression statement from the base and head versions and compared the two ASTs. They are identical.
- No other file in `src` changed.

## 1. ruff and the full suite

- `ruff check src tests scripts`: **All checks passed**, exit 0.
- Full suite with `PYTHONPATH=src` (so the worktree's code is imported; the venv's editable install points at the main checkout), `pytest -q -p no:randomly --junitxml`. Numbers from the XML:
  - **5,551 tests, 0 failures, 0 errors, 10 skipped** (the xfails are counted as skipped), 202 s.
  - All 26 `webull_chain` test cases passed.

## 2. Mutation proof of every added test

**Method.** The harness is a scratch script, since deleted. It ran on a copy of `src` and `tests` so that the full-suite run was not disturbed. For each mutation it:
1. reinstated the defect,
2. ran only the named test,
3. restored the file,
4. ran the test again to confirm it passes once restored.

Every restored run passed.

| # | test | defect reinstated | mutated result |
|---|---|---|---|
| 1 | `test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band` | `COLD_IV` 0.76 → 0.70 (band not covered); separately 0.76 → 0.80 (not the smallest value that covers) | FAIL, FAIL |
| 2 | `test_a_held_contract_outside_the_band_went_unquoted` | held rows no longer forced into hot | FAIL |
| 3 | `test_an_adjusted_series_entered_the_book` | both listing root filters removed (with and without `is_standard`) | FAIL, FAIL |
| 4 | `test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles` | warm rows restamped with `ingest_ts` | FAIL |
| 5 | `test_the_book_age_was_the_freshest_row_not_the_typical_one` | `snapshot_ts = max(stamps)` | FAIL |
| 6 | `test_a_declared_fifteen_minute_delay_was_overruled_by_a_fresher_stamp` | declared delay applied as the worse of the two readings | FAIL |
| 7 | `test_an_unstamped_hot_book_was_reported_as_zero_age` | unstamped book gets `snapshot_ts = ingest_ts` and `publisher_stamped = True` | FAIL |
| 8 | `test_an_unstamped_hot_book_with_no_declared_delay_was_refused` | same as #7; separately, assume a zero delay | FAIL, FAIL |
| 9 | `test_a_delayed_book_was_paired_with_a_live_spot` | `if hot_age_s <= 60` → `if True` | FAIL |
| 10 | `test_a_partial_answer_was_filled_from_another_source` | coverage floor removed | FAIL |
| 11 | **`test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered`** | `asked_hot == 0` guard removed and coverage defaulted to 1.0; separately, guard removed only | **PASS, PASS: decorative** |
| 12 | `test_a_cycle_that_never_cleared_coverage_never_learned_a_real_delta` | hot deltas cached only after the coverage check | FAIL |
| 13 | `test_a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked` | `for sym in warm_to_ask` | FAIL |
| 14 | `test_an_unstamped_warm_row_never_aged_out_of_the_cache` | an unstamped warm row is given no age | FAIL |
| 15 | `test_the_cross_check_asked_webull_twice_in_one_cycle` | memo removed | FAIL |
| 16 | `test_an_open_breaker_was_recorded_as_a_failure` | open breaker returns `None` | FAIL |
| 17 | `test_a_slow_venue_spent_the_cycle` | budget check removed from `_ask` | FAIL (see N7) |
| 18 | `test_a_cold_cycle_ignored_the_published_rate_limit` | snapshot limiter off | FAIL |
| 19 | `test_the_listing_was_refetched_on_every_restart` | persisted listing ignored, so it refetches on every restart | FAIL |
| 20 | `test_a_stale_same_day_listing_was_never_refreshed_intraday` | same-market-date guard in the warm refresh | FAIL |
| 21 | `test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book` | warm floor 0.01 → 0.02; single-leg warm; snapshot limiter off | FAIL, FAIL, FAIL (see N8) |
| 22 | `test_the_chain_builder_can_reach_neither_the_sdk_nor_the_broker` | `import webull.trade`; separately `from tbot.broker import webull` | FAIL, FAIL |
| 23 | `test_the_chain_builder_defines_no_way_to_place_an_order` | define `place_order` | FAIL |
| 24 | `test_the_chain_builder_holds_no_account_for_an_order_to_reach` | name `account_id` | FAIL |
| 25 | `test_the_chain_builder_never_names_the_credentialed_reader_module` | name the credentialed reader module in a comment | FAIL |
| 26 | `test_the_chain_builder_reads_no_webull_credential_directly` | read `WEBULL_DATA_APP_KEY` | FAIL |

**Genuine: 25. Decorative: 1 (#11, blocking finding B1).** The three round-1 findings are fixed, and each fix has a test that fails when its defect is put back (#12, #14, #18 and #19): the rate limit, unknown age read as zero, and the decorative restart test.

**Mutants that no test catches.** I ran a second set of mutations against both files together. Each change below leaves the whole group green:
- `underlying_realtime` threshold inverted
- hot rows restamped with `ingest_ts`
- listing-endpoint rate limiter off
- `def_type`, `multiplier` and `status` filters removed
- expired contracts kept
- warm request cap ignored
- warm cache not pruned when a symbol leaves the band
- the 5-minute limit on the prior stock print removed
- the cold listing's budget running out returns `None` instead of `SourceNotDue`
- an unreadable listing page returns `None` instead of `SourceNotDue`
- `fetch`'s catch-all narrowed, so the cycle raises (the router catches it anyway)

These are coverage gaps, not decorative tests. See N3.

## 3. Match to the design, and switch-off behaviour

**Switch off: behaviour is unchanged. This is proven by structure; no committed test proves it.**
- `grep webull_chain src/` finds only docstrings in `chain.py` and `webull_quotes.py`. No module imports the builder.
- Importing `tbot.app` and running `build()` on the ledger copy both leave `tbot.data.webull_chain` out of `sys.modules`.
- `chain.py` is identical to the base once docstrings are removed.
- The suite is green, and no existing test was changed or removed.
- G2 has no switch of its own. `TBOT_WEBULL_CHAIN` lives in `webull_quotes.armed_for` (G1) and is wired by G4. The design gives the committed switch-off test (`test_an_unarmed_host_built_a_router_that_differs_from_today`) to G4.

**What matches the design:**
- The reader is taken by duck type and never imported.
- The source is `"webull_chain"`, distinct from the overlay's id.
- Every row keeps its own vendor `quoted_at`. The book age is the median hot stamp. `field_sources` is empty.
- The hot band is held positions first, then DTE ≤ 45 and delta 0.06-0.70. Warm is both legs, DTE ≤ 60, stalest first.
- Hot coverage below 0.90 returns `None`. Warm rows older than 900 s are dropped.
- An open breaker raises `SourceNotDue`.
- The budget is checked before each request.
- Parity spot is used. If parity refuses, the stock print is used only when the book is ≤ 60 s old; otherwise there is no book.
- `underlying_realtime` is True at ≤ 30 s, False when older, None when unstamped.
- The listing is paged to the end, written atomically to `data_dir/webull_listing.json`, reused for the same market date if under 4 h old, and refreshed warm at 2 pages a cycle.
- Section 10 rate limit: 24 requests per endpoint per rolling 60 s, set at construction, honoured by not asking.
- `COLD_IV = 0.76` was measured, and test #1 proves it is the smallest value that covers the band.

**The listing field names match the real payload.** The builder's docstring says the listing schema is "asserted, not verified" and that no captured payload exists. One does exist, outside the tree: `webull-probe-trading-sandbox-20260924T170330Z.json` in this session's workflow directory.
- Every row carries `symbol` (OCC), `root_symbol`, `def_type`, `multiplier` (`"100.0000000000"`) and `status`.
- I ran `_listing_row` and `_listing_kept` on that captured page 1: **1,000 of 1,000 rows parsed and kept**.
- For 0 rows did the identity parsed from the OCC symbol disagree with `expiration_date`, `strike_price` or `option_type`.

**The G2 acceptance run, measured cycle by cycle** (fake reader serving the 2026-09-03 fixture, 60 s apart):

| cycle | book | hot selected | snapshot requests | GEX vs full book | flip (baseline 343.30) |
|---|---|---|---|---|---|
| 0 (cold) | **None** (rate limit, then hot coverage below the floor) | – | 24 | – | – |
| 1 | ok | 434 | 24 | 75.6% | 344.72 |
| 5 | ok | 406 | 24 | 81.2% | 341.45 |
| 9-11 | ok (928 quotes, sweep complete) | 410 | 24 | 81.7% | 341.45 |

- Parity spot is 372.772 on every cycle.
- The final flip gap is **$1.85 against the $2 gate**, and GEX is **-18.3% against the 20% gate**. Both pass, and both are close to the edge (n=1).
- Steady state is 21 hot requests plus 3 warm, which hits the 24 limit. The warm sweep therefore takes about 9-10 cycles, not the design's "about 5" (see N6).

**Where the build departs from the design:**
- **B2 (§1, "If no listing exists at all, the fetch fails honestly").** An unreadable listing page raises `SourceNotDue` even when the breaker is closed. Measured: `list_contracts` returns `None`, `breaker_reason()` returns `None`, and the result is `SourceNotDue('webull listing: page 0 could not be read')`.
- **B3 (§1, "a second `fetch(now)` with the same `now` asks nothing").** Only returned results are memoised. A cycle that raised `SourceNotDue` is not.
  - Measured: a cold listing ran out of budget on the first call (3 pages, then `SourceNotDue`).
  - A second `fetch` with the **same** `now` then issued **2 listing + 1 stock + 1 snapshot** requests, spending another 4 fake seconds.
  - The router's `_cross_check` calls every non-chosen fetcher with the same `now`, including one that just raised `SourceNotDue`. So once G4 wires the builder in, Webull is asked twice in one cycle on every cold-start or no-spot cycle. That is the exact mistake `test_the_cross_check_asked_webull_twice_in_one_cycle` is named for, and it covers only the success path.
- **N1 (§1 against §10), recorded rather than resolved.** Section 1 sets `snapshot_ts = min(median stamp, ingest - declared delay)`. Section 10 (binding) says `delay_minutes` is advisory only. The builder follows §10 and says so in its docstring.
  - By this repo's convention a test's name names the mistake. So the design's §6 name `test_a_declared_fifteen_minute_delay_was_overruled_by_a_fresher_stamp` reads as if §1's worse-of rule was intended. The test now asserts the opposite.
  - The measured sandbox quote ages (901-915 s from `quote_time`) are consistent with §10's reading.
  - The operator or the architect should settle this, and the test should then be renamed to match whichever rule stands.

## 4. Call path from `tbot.app:main`, and the safety invariant

- The builder is not reachable from `main`: no import in `src`, and it is absent from `sys.modules` after `build()`. This is expected until G4. As CLAUDE.md puts it, "a component that is built, tested and never called is not a feature". G4 has to wire it and trace it.
- Importing `tbot.data.webull_chain` on its own loads no `tbot.broker.*`, no `webull.*` SDK module and not `tbot.data.webull_quotes` (checked in `sys.modules`).
- The source contains no `webull_quotes`, no `WEBULL_`, no `account_id` and no order-method names. The five AST and grep safety tests are all mutation-proven.
- In `src`, only `app.py` and `webull_quotes.py` name `webull_quotes`, which is the two-hit invariant.
- `scripts/measure_webull_chain.py` builds the reader with `WebullQuotes.from_env` and calls only `snapshot`, `list_contracts`, `stock_snapshot` and `breaker_reason`, through a counting wrapper. `webull_quotes.py` imports only `ApiClient` and `DataClient`, lazily.
- **No path runs from the Webull DATA credentials to any order call.**

## 5. Ledger replay on a one-time copy

- **The copy.** `~/.trading-bot/tbot.sqlite3` was opened once as `file:…?mode=ro`, copied with `sqlite3.backup()` into `<worktree>/.wb2-replay/` (150,200,320 bytes), and **deleted afterwards**.
- **The environment.** Every `WEBULL*`, `TBOT_*`, LLM and Postgres variable was removed from the process. `app.load_dotenv` was replaced with a no-op, although the worktree has no `.env` anyway.
- **Result: ok.** The replay ran against the worktree's `src` (asserted by path).
  - `storage.trades.rebuild_portfolio(conn, 1000.0)` via `tbot.storage.db.connect`: OK, **cash 769.6350, 1 open**.
  - `tbot.app.build(env={TBOT_SQLITE_PATH, TBOT_DATA_DIR})`: returned an `Application`, and `close()` ran cleanly.
  - `build()` logged `replayed 48 fills from the ledger: cash $769.64, 1 open`, the same 3 known cross-venue refusals, and `DESK HALTED AT BOOT`. The halt is the designed guard on an unarmed boot against a book holding Webull lots, not a crash.
- **Against the live bot.** A read-only `GET /api/account` returned `cash 769.6350341999998, open_positions 1`, which matches **to the cent**.

## 6. Findings

### Blocking (3)

- **B1: decorative test.** `test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered` passes when its named defect is reinstated: remove the `asked_hot == 0` guard and default coverage to 100%.
  - The round-1 fix (refuse a book with no stamp and no declared delay) made the guard redundant. With zero hot answers there are zero stamps, so the later refusal returns `None` anyway.
  - **Fix:** make the test observe what only the guard does. For example, list a warm-only contract and assert that no warm `snapshot` request is spent on an empty-hot cycle. Or delete the redundant guard and drop or rename the test. Then mutation-prove it.
- **B2: an unreadable listing is recorded as not asked (§1).** In `_cold_fetch_listing`, a `None` from `list_contracts` with the breaker closed raises `SourceNotDue`. No test catches this: the mutant that returns `None` instead survives.
  - Once wired, a Webull whose listing endpoint fails every cycle, below the breaker threshold, never earns a failure.
  - **Fix:** after a `None`, ask `breaker_reason()`. If the breaker is open, raise `SourceNotDue`; otherwise return `None`. Add a mutation-proven test, for example `test_an_unreadable_listing_was_recorded_as_not_asked`.
- **B3: the per-cycle memo skips cycles that raised `SourceNotDue` (§1).** Measured above: a second same-`now` call issued 2 listing, 1 stock and 1 snapshot requests. The router's cross-check makes that second call.
  - **Fix:** memoise the `SourceNotDue` too (store it and re-raise on the same `now`). Extend `test_the_cross_check_asked_webull_twice_in_one_cycle` with a not-due cycle and a no-spot cycle.

### Non-blocking: carry to G4 or to arming

- **N1: declared delay, §1 against §10.** See section 3. This is an operator decision. The test name should follow whichever rule stands.
- **N2: unknown delta read as zero, across groups.** The G1 reader builds `delta=_f(row,"delta") or 0.0` and has no `delta_known` flag. The builder's `_update_caches` then caches that 0.0 as a measured vendor delta for 10 minutes.
  - Probe: an ATM call whose vendor delta was omitted was **moved from the hot tier to warm** on the next cycle. It stayed in the book only because the put leg kept the strike in warm.
  - Held contracts are unaffected, since they are always hot.
  - **Fix in G1 (add `delta_known`) or in G2 (do not cache a delta the vendor did not send).**
- **N3: behaviours with no test** (the surviving mutants in section 2). The first two matter most once wired:
  - The `underlying_realtime` threshold decides whether marks are corrected.
  - Hot-row `quoted_at` is what R9 reads per contract, and a stale hot row would be scored at the median age.
  - The rest: the listing-endpoint limiter (§10), the `def_type`, `multiplier`, `status` and expiry filters, the warm request cap, pruning of symbols that leave the warm band, the 5-minute stock-print fallback, and the cold listing's budget-out raising `SourceNotDue`.
- **N4: the measurement script is the §7 arming gate and would under-measure.**
  - `_pyth_underlying` reads `body["underlying_realtime"]`. Live `/api/market` has no such key; it serves `realtime_spot` (379.65 when read). So **M5's gap to Pyth is always n=0**.
  - The docstring says "Report M1-M7 fully", but the script does not compute:
    - M2: the share of rows where `quote_time` equals `last_trade_time`
    - M3: which fields are present, and how a no-bid contract is represented
    - M6: that near expiries are present
    - M7: parity against the stock print
  - M1 row ages include warm rows, but §7 specifies hot rows.
  - 429 responses are not counted.
  - The script writes its listing under `./data/` by default.
  - Fix all of this before §7 is run.
- **N5: the prior stock print is used for more than selection.** §1 says the previous spot is "for selection only". When the stock print fails, the builder also uses the prior print (up to 300 s old):
  - as `underlying_last`, which keeps its own honest timestamp,
  - as the parity reference,
  - as the book's spot, when parity refuses and the hot book is ≤ 60 s old. That pairs a fresh book with a print up to 5 minutes old.
- **N6: the warm sweep is slower than the design says, and the cold cycle is refused.** On the fixture the section 10 limit (24) leaves 3 warm batches per cycle, so the sweep takes about 9-10 cycles, not about 5. Cycle 0 (cold) is refused, because the wide `COLD_IV` hot band exceeds 24 requests, so the first book arrives on cycle 1. Both follow from the limit and are handled; they are stated here so risk (c) is sized correctly.
- **N7: `test_a_slow_venue_spent_the_cycle` does not pin where the check sits.** A mutant that checks the budget *after* each request instead of before still passes, because both give 2 requests in that scenario. A scenario where the budget is already spent before the hot band is asked would pin it.
- **N8: the acceptance spot gate cannot tell parity from the stock print.** On the fixture the stock print (372.805) is within $0.05 of the parity target (372.77), so the mutant "spot = stock print" passes.
- **N9: no committed switch-off test in G2.** This is by design (G4), but G4 must add `test_an_unarmed_host_built_a_router_that_differs_from_today`.
- **N10: slow memory growth.** `_warm_last_asked`, `_last_delta` and `_atm_iv_by_expiry` are never pruned of expired contracts.
- **N11: the docstring is out of date.** A captured listing payload exists (see section 3). The docstring should cite it instead of saying the schema is unverified.

## 7. Hygiene

- I created the ledger copy (`.wb2-replay/`), then pytest, ruff and `__pycache__` directories in the worktree, and scratch files in the session scratchpad. All were deleted.
- The only file written outside scratch is this notes file.
- No `.env`, plist or launchd change. No branch was merged, rebased, pushed or moved; the worktree HEAD is detached at `376a0b6`.
- The live bot was touched only by read-only `GET /api/market` and `GET /api/account`. Webull was not called.

**Summary:**
- **safe_to_merge = false**, with 3 blocking findings open.
- Suite: 5,551 tests, 0 failures, 0 errors; ruff clean.
- Mutation: 25 genuine, 1 decorative.
- Boot and ledger replay on the copy: ok, matching the live book to the cent.

---
## ARCHITECT'S ADDITIONS FOR ROUND 3 — these are MUST-FIX, same standard as the blocking items above

- **N2 (CLAUDE.md "unknown is not zero"):** never cache or use a delta the vendor did not send. A missing vendor delta
  is unknown (None), not 0.0; tiering must not demote a contract because its delta is unknown. Test named after the
  mistake (e.g. `test_an_omitted_vendor_delta_was_cached_as_zero_and_demoted_the_contract`), mutation-proven.
  Keep the change inside G2's files (do not edit webull_quotes.py; treat a 0.0-with-no-field as unknown at the
  builder boundary if the reader cannot say).
- **N4 (the §7 arming gate must measure correctly):** fix scripts/measure_webull_chain.py: read the live spot from the
  key /api/market actually serves (`realtime_spot`), compute M2/M3/M6/M7 as §7 specifies, measure M1 on HOT rows only,
  count 429s, and write nothing into ./data/ by default (use a temp dir the script cleans up).
- **N1 decided (design owner):** the book's age = the WORSE of the measured median hot-row age and the declared
  delay when a declared delay is present; with no declared delay, the measured age alone. Conservative by design.
  Tests must follow this rule and be named for it.
