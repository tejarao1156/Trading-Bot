# Independent verification: WB-2 (G2, the Webull primary-chain builder) at `1eecb4c`

Verifier: independent. I did not write this code and did not rely on the author's report.
Worktree `wf_e7bed07f-3e0-15`, `git checkout --detach 1eecb4c`. Base is `base_tsla`.
Design: `docs/audit/DESIGN-webull-primary-chain.md`, sections 1, 5, 6 (G2 and the reader protocol), 9 and 10.
Date: 2026-09-24.

## Verdict: NOT SAFE TO MERGE. 3 blocking items are open.

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!", exit 0) |
| Full suite (`pytest -q -p no:randomly --junitxml`, counted from the XML) | **5,249 testcases, 0 failures, 0 errors, 12 skipped.** 21 of them are new (`test_webull_chain_*`). |
| New tests, mutation-tested (defect reinstated in a copy of the tree, named test run, then restored) | **20 of 21 genuine. 1 decorative**: `test_the_listing_was_refetched_on_every_restart` still passes when the defect in its own name is reinstated. |
| Matches design | **No.** Section 10 is marked "binding on G1/G2" and the build does not meet it (B1). The build also breaks CLAUDE.md "unknown is not zero" (B2). Details in section 3. |
| Switch off, behaviour unchanged | **Yes, by construction.** Nothing in `src/` imports the builder, including `tbot.app` and `build()`. The `chain.py` change is identical to the base once docstrings are removed (AST comparison). The full suite is green. |
| Path from Webull DATA credentials to an order call | **None found.** The builder's transitive import closure has 0 `webull.*`, 0 broker and 0 `webull_quotes` modules. |
| Live-ledger replay (copied once from a `mode=ro` source into the worktree) | **ok.** `rebuild_portfolio`: cash 769.64, 15 positions. `build()`: cash 769.64, 15 positions. The copy is deleted. |
| Live bot | Untouched. Only read-only `GET`s to `/api/market`, `/api/health` and `/api/status`. `/api/status` returned `live: true`. |

---

## 1. Suite and lint (measured)

- `ruff check src tests scripts`: exit 0, "All checks passed!".
- Full suite with `--junitxml`: parsing the XML gives **5,249** testcases, **0** with `<failure>`, **0** with `<error>`, and **12** skipped (network-marked). pytest exited 0.
- The new tests: 16 in `tests/test_webull_chain_builder.py` and 5 in `tests/test_webull_chain_safety.py`, 21 in total.
- The pytest `pythonpath=["src", "."]` setting makes the worktree's own `src` win over the venv's editable install. I confirmed the imported module path is the worktree's file.
- The author's commit message gives 5,249 as the suite total. That matches.

## 2. Mutation testing (each defect reinstated in a copy, then the named test run)

All mutations ran in a full copy of the tree in the scratchpad, never in the worktree. The harness restored the source after each one.

| # | test | defect reinstated | result |
|---|---|---|---|
| 1 | `test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band` | COLD_IV 0.50; COLD_IV 0.90 (not the smallest); hot floor 0.09 (no margin) | **killed ×3** |
| 2 | `test_a_held_contract_outside_the_band_went_unquoted` | the held-first loop disabled | **killed** |
| 3 | `test_an_adjusted_series_entered_the_book` | every listing root gate removed | **killed**. Removing one gate alone (isalpha only, or the assembly filter only) survives. That is defence in depth, not a weakness in the test. |
| 4 | `test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles` | warm rows restamped with `ingest_ts` | **killed** |
| 5 | `test_the_book_age_was_the_freshest_row_not_the_typical_one` | `snapshot_ts = max(stamps)` | **killed** |
| 6 | `test_a_declared_fifteen_minute_delay_was_overruled_by_a_fresher_stamp` | the section 1 literal `min(median, ingest - declared)` | **killed** (see M4 on the test's name) |
| 7 | `test_a_delayed_book_was_paired_with_a_live_spot` | the `hot_age_s <= 60` guard set to `True` | **killed** |
| 8 | `test_a_partial_answer_was_filled_from_another_source` | the coverage floor disabled | **killed** |
| 9 | `test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered` | the original defect: no early return, `coverage = … if asked_hot else 1.0` | **killed**. Deleting only the early return survives, because the ZeroDivisionError is caught and becomes `None`. That mutation is not the original defect. |
| 10 | `test_a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked` | stamping `warm_to_ask` instead of `warm_asked` | **killed** |
| 11 | `test_the_cross_check_asked_webull_twice_in_one_cycle` | the memo removed | **killed** |
| 12 | `test_an_open_breaker_was_recorded_as_a_failure` | breaker returns `None` | **killed** |
| 13 | `test_a_slow_venue_spent_the_cycle` | budget check removed | **killed**. **Moving the check to after the request survives** (m1). |
| 14 | `test_the_listing_was_refetched_on_every_restart` | serving yesterday's persisted listing | killed. **The design's named mistake, refetching on every restart (persisted listing ignored), SURVIVES** (B3). |
| 15 | `test_a_stale_same_day_listing_was_never_refreshed_intraday` | the same-day guard reinstated | **killed** |
| 16 | `test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book` | warm floor 0.02; warm uncapped (slice and cap both removed) | **killed ×2**. Removing only one of the two redundant warm caps survives, because the other still holds. Changing the constant `WARM_REQUESTS_PER_CYCLE` survives by construction, because the ceiling is computed from it. |
| 17-21 | the five `test_the_chain_builder_*` safety tests | `import tbot.broker`; `from webull.trade import …`; `def place_order`; `account_id`; the reader's module name; a `WEBULL_` literal | **killed ×6** |

**Count: 20 genuine, 1 decorative** (#14 against its named mistake).

## 3. Findings

### Blocking

**B1. The builder ignores Webull's published rate limit, which section 10 binds on G2.**
- Section 10 says the builder "must stay under the SANDBOX figure per endpoint per rolling 60 s ... budget ≤ 24 per 60 s in sandbox, and read the limit from config".
- `webull_chain.py` has no rate limiter, no 60 s window and no config read (grep for rate/limit/429 finds nothing).
- Measured with a fake reader serving the 2026-09-03 fixture, one fetch per 60 s:
  - Cycle 0 (cold): **36** option-snapshot requests.
  - Cycles 1-7: **27 each**.
- 36 exceeds the hard sandbox limit of 30 per 60 s. 27 exceeds the ≤24 budget.
- The acceptance test's ceiling (`1 + hot/20 + 6`, which is 28) writes the violation into the test.
- `scripts/measure_webull_chain.py` defaults to `--interval-s 60`. Pointed at the sandbox, the section 7 gate run would itself trigger 429s on its first cycle. Section 10 warns that repeated excess "may result in temporary IP-level blocking".
- Fix: a per-endpoint rolling-window cap read from config. Hot takes priority, warm gets whatever remains, and the cold cycle is capped too. Correct the acceptance ceiling to match.

**B2. Unknown age becomes zero age.**
- When no quotable hot row carries a `quote_time`, `snapshot_ts = _median_ts([]) or ingest_ts`. The book then ships with `data_age_s = 0.0`, `age_is_measured = True`, `publisher_stamped = True` and `assumed_delay_s = 0`.
- Probe P6 measured exactly this: "book age reported: 0.0 | age_is_measured: True".
- The reader protocol allows `quote_time: None`, and illiquid rows are unmeasured (design M2).
- Such a book scores perfectly fresh, would beat Cboe in the router, and passes R9. That breaks CLAUDE.md "unknown is not zero" and "missing data must never become invented data".
- The same probe shows that an unstamped warm row **never ages out**: `_prune_warm_cache` prunes only rows with a stamp. The row stayed in the book 60 minutes after it last answered.
- Fix:
  - No hot stamps: refuse the cycle, or fall back to the declared delay as the stated conservative assumption.
  - Warm rows: age them by when they were last asked when unstamped.

**B3. A design-required test is decorative against its named mistake.**
- The name `test_the_listing_was_refetched_on_every_restart` names the section 1 rule: a persisted listing from the same market date that is under 4 h old is **reused** after a restart.
- The test checks the opposite case (a listing from a different date must be refetched).
- Reinstating "always refetch on restart" (the persisted file read replaced by an `OSError`) **passes** it.
- The behaviour itself is correct today: probe P3 made 0 list calls on a same-day restart one hour later. The guard the design asked for does not exist.
- Fix: add the same-day reuse assertion (0 list calls), or rename the test and add one with this name.

### Major (not blocking for G2, must be settled before arming)

**M1. In a delayed feed the warm tier is permanently empty.**
- `WARM_MAX_AGE_S = 900` is measured against the vendor's `quote_time`. The sandbox's rows arrive 901-915 s old (design section 2).
- Probe P2, every row stamped 905 s old: warm cache **0 on every cycle** and the book holds 364 quotes (hot only). The 6 warm requests a cycle are spent and discarded at once, which makes B1 worse for no data.
- GEX wings are never present in the only mode measured so far.

**M2. A dead listing endpoint is never recorded as a failure.**
- Section 1 says: "If no listing exists at all, the fetch fails honestly."
- The code raises `SourceNotDue("webull listing: page 0 could not be read")` on every cycle (probe P4, 3 of 3 cycles). The router records that as "not asked", so a listing that is permanently broken (entitlement, schema) builds no failure history. That is the silence CLAUDE.md says to supervise for.
- Budget exhaustion on a cold load is correctly `SourceNotDue`. A failed read is not.

**M3. A held contract that is absent from the listing is silently never quoted.**
- `select_universe` finds held symbols only by scanning `listing` (probe P5: held symbol in hot = False).
- The contract also drops out of the coverage denominator, so nothing flags it.
- The OCC symbol is already known, so held symbols can be asked directly. The design's M3 husk risk (`get_marks` back-filling an older mark) applies.

**M4. The design contradicts itself on `snapshot_ts`, and the builder picked a side.**
- Section 1 says "worse of measured and declared". Section 10 says `delay_minutes` is "advisory only".
- The builder follows section 10 and says so in the module docstring.
- Under this repository's naming convention (tests are named after the mistake), the section 6 test name `…_was_overruled_by_a_fresher_stamp` reads as calling section 10's behaviour the mistake. The builder's test asserts the opposite of that reading.
- In practice the two agree on sandbox data (stamps ≈ 900 s, declared 15 min). The operator or architect must settle it. I have not counted it as blocking.

### Minor

- **m1.** `test_a_slow_venue_spent_the_cycle` asserts only "fewer batches than unconstrained". Moving the budget check to after the request (the exact mistake section 1 names: "checked before each request, never after") passes it. Suggest asserting that no `snapshot` call begins once `budget_left() <= 0`.
- **m2.** `scripts/measure_webull_chain.py` `_pyth_underlying()` reads `underlying_realtime` from `/api/market`. The live endpoint has no such key; I checked read-only, and its keys include `realtime_spot` and `realtime_sources: ["pyth","stockanalysis"]`. So **M5's Pyth gap can never be measured** (`pyth_gap_n` is always 0). The field it probably meant is also a blend, not Pyth alone.
- **m3.** The same script's `informational_request_ceiling = 1 + SYMBOLS_PER_REQUEST + 6` (27) uses the batch *size* as a batch *count*.
- **m4.** Section 1 says the reference-spot fallback is "for selection only". The code also uses a stock print up to 300 s old as `underlying_last` and, when parity refuses on a book ≤60 s old, as the book's `spot`. `underlying_realtime` is derived from its stamp, so the mark correction is flagged off. Low impact.
- **m5.** `ingest_ts` is read after the warm batches, not after the last hot batch as section 1 says. This errs in the conservative direction (the book looks slightly older).

## 4. Design conformance, and the switch-off case

- **Conforms:**
  - Pure builder, reader by duck type, no `webull_quotes` string, `source="webull_chain"`.
  - Two tiers with held contracts first.
  - COLD_IV measured on the fixture as the smallest covering value. Mutation #1 confirms both directions.
  - Chunks of 20, serial requests, a budget checked before each request, a per-cycle memo.
  - Coverage below 0.90 gives `None`; an open breaker gives `SourceNotDue`.
  - Listing paged to the end, persisted atomically, reused on the same day under 4 h, refreshed 2 pages a cycle.
  - `quoted_at` never restamped.
  - Acceptance on the fixture: parity spot within $0.05 of 372.77, GEX within 20%, flip within $2 (the test passes at the design's own $2 bound).
- **Does not conform:** section 10 rate limit (B1). Section 1: "fails honestly" (M2), held first (M3), and the literal age formula (M4, a design contradiction).
- **Switch off.** G2 has no switch of its own; arming is G4's `TBOT_WEBULL_CHAIN`. With nothing wiring it, the build cannot change the bot:
  - `import tbot.app` leaves `tbot.data.webull_chain` out of `sys.modules`, and so does a full `build()` on the ledger copy.
  - The only other `src` change, `chain.py`, is AST-identical to `base_tsla` once string-expression statements are removed.
  - The full suite, with every pre-existing test, is green.
  - There is no G2-level "switch off unchanged" test. The design puts that test in G4 (`test_an_unarmed_host_built_a_router_that_differs_from_today`).

## 5. Call path and trading safety

- From `tbot.app:main` to `build()`, **no path reaches `WebullChainBuilder`**. Nothing in `src/` imports it; the only mentions are docstrings in `chain.py`. For now it is a component with no caller, which the design intends: G4 wires it. CLAUDE.md's "built, tested and never called" warning applies until G4 merges.
- The builder's transitive import closure, in a clean interpreter, is 17 `tbot.*` modules. It contains no `webull.*`, no `tbot.broker*` and no `webull_quotes`. The AST safety tests hold, and all 6 of their mutations were killed.
- `scripts/measure_webull_chain.py` imports only `tbot.data.webull_quotes.WebullQuotes`, the DATA reader that G1's AST tests already cover. It defines no order-method names and never imports a trade client. Its only network calls are the reader's and a read-only `GET` to the local dashboard.
- **No path from Webull DATA credentials to an order call exists in this group's code.**

## 6. Live-ledger replay

- The ledger was copied **once**: a `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/replay_ledger/tbot.sqlite3` (149,098,496 bytes).
- It ran under `env -i`: no `TBOT_*` or `WEBULL_*` in the environment, and no `.env` in the working directory, so `load_dotenv()` loaded nothing and no Postgres or venue was reached.
  - `rebuild_portfolio(connect(copy), 1000.0)`: **ok**, cash 769.64, 15 positions.
  - `tbot.app.build(env={"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`: **ok**, cash 769.64, 15 positions.
  - `build()` logged the expected "DESK HALTED AT BOOT" at ERROR, not raised: 2 lots held at webull and a simulator adapter. It did not load `webull_chain`.
- My first attempt used a bare `sqlite3.connect` without the project's row factory, and `rebuild_portfolio` raised a TypeError inside `load_fills`. That was a mistake in my harness, not the code; the rerun used `tbot.storage.db.connect` on the **same** copy. No second copy was made.
- The copy is deleted (`rm -rf <worktree>/replay_ledger`).

## 7. Housekeeping

- The requested location for this note was the shared checkout's `docs/audit/`. This agent's isolation refuses writes outside its own worktree, so the note is in the worktree at `docs/audit/fix-WB-2-verify.md`. It is the only file left behind.
- Mutations, probes and the replay scripts ran from the scratchpad, and the scratchpad copy is deleted.
- The worktree is back to a clean detached `1eecb4c` apart from this note. The caches I created are removed.
- No order was placed, cancelled, amended or previewed anywhere. No `.env` or plist was touched. No branch was moved, merged, rebased or pushed.

## 8. What would make this safe

1. **B1:** add a per-endpoint rolling 60 s request cap read from config (sandbox ≤24). Hot takes priority and warm gets what is left; cap the cold cycle too. Correct the acceptance ceiling.
2. **B2:** when no hot row is stamped, refuse the cycle or apply the declared delay. Age unstamped warm rows by when they were last asked.
3. **B3:** add the same-day, under-4-h restart-reuse assertion under the design's test name.
4. Before arming, not blocking: M1-M3, and a decision from the operator or architect on M4.
