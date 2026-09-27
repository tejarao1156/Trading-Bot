# Independent verification: WB-2 (G2, the Webull primary-chain builder) at `0343ca5`, round 3

Verifier run on 2026-09-24, in a separate worktree checked out at `git checkout --detach 0343ca5`. Base is `base_tsla` at `33bfeb8`.
I did not write this code. Everything below was run, not read from the builder's report. The round-2 notes (`fix-WB-2-verify.round2.md`) were read only **after** my own analysis was finished, to label which findings are new.

**Verdict: safe_to_merge = false.** Two blocking findings are open (B1, B2 below). Neither can degrade the running app today, because nothing in `src/` imports the builder. Both are small fixes.

| check | result |
|---|---|
| `ruff check src tests scripts` | clean (exit 0) |
| Full suite, counted from `--junitxml` | **5,593 tests, 0 failures, 0 errors, 10 skipped** |
| Mutation proof of the 42 added tests | **41 genuine, 1 decorative** (48 mutants run: 46 killed, 2 survived) |
| Design match, and behaviour with the switch off | matches except B1 and N-items below. Switch-off equivalence is structural and proven |
| Call path from `tbot.app:main`, and the DATA-key → order path | builder is not reachable from `main`. No path from DATA credentials to any order call |
| Live-ledger replay on one `mode=ro` copy | **ok**. Cash 934.5101 and flat from both `rebuild_portfolio` and `build()`. Matches live `/api/account` to the cent. Copy deleted |

---

## 0. What the change contains (`git diff 33bfeb8...0343ca5`)

- New `src/tbot/data/webull_chain.py` (1,352 lines).
- New `tests/test_webull_chain_builder.py` (23 tests), `tests/test_webull_chain_safety.py` (5), `tests/test_measure_webull_chain.py` (14).
- New `scripts/measure_webull_chain.py`.
- `src/tbot/data/chain.py`: **docstrings only.** I stripped every string-expression statement from the base and head files and compared the ASTs. They are identical.

## 1. ruff and the full suite

- `ruff check src tests scripts`: "All checks passed!", exit 0.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…`, run from the worktree.
  - `pyproject.toml` sets `pythonpath = ["src", "."]`. I confirmed that `tbot` was imported from the worktree's own `src`.
  - The XML `<testsuite>` reports tests=5593, failures=0, errors=0, skipped=10.

## 2. Mutation proof

**Method.** A harness applied one exact-string edit per mutant; each edit had to match exactly once. It ran the named test alone, recorded the exit code and restored the file byte-for-byte. `git status` was clean afterwards. A killed mutant means pytest exit code 1, a test failure, not a collection error.

### Builder tests (23/23 genuine)

| test | defect reinstated | result |
|---|---|---|
| `test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band` | `COLD_IV` 0.75. Also 0.77, the "not the smallest" half | killed, both |
| `test_a_held_contract_outside_the_band_went_unquoted` | the held-first loop disabled | killed |
| `test_an_adjusted_series_entered_the_book` | both root filters in `_listing_kept` disabled | killed |
| `test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles` | warm rows restamped to `ingest_ts` | killed |
| `test_the_book_age_was_the_freshest_row_not_the_typical_one` | `snapshot_ts = max(stamps)` | killed |
| `test_a_declared_delay_worse_than_a_fresh_stamp_was_ignored` | the worse-of check always takes the measured age | killed |
| `test_an_unstamped_hot_book_was_reported_as_zero_age` | unstamped book shipped with `publisher_stamped=True` | killed |
| `test_an_unstamped_hot_book_with_no_declared_delay_was_refused` | ships with age 0 instead of `return None` | killed |
| `test_a_delayed_book_was_paired_with_a_live_spot` | `if hot_age_s <= 60` becomes `if True` | killed |
| `test_a_partial_answer_was_filled_from_another_source` | the coverage floor disabled | killed |
| `test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered` | `0/0` gives coverage 1.0 (round-2 B1) | **killed** (fixed since round 2) |
| `test_a_cycle_that_never_cleared_coverage_never_learned_a_real_delta` | hot deltas cached only after the coverage floor | killed |
| `test_an_omitted_vendor_delta_was_cached_as_zero_and_demoted_the_contract` | `!= 0.0` guard removed (N2) | killed |
| `test_a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked` | mark the sliced list, not the dispatched one | killed |
| `test_an_unstamped_warm_row_never_aged_out_of_the_cache` | unstamped rows ageless | killed |
| `test_the_cross_check_asked_webull_twice_in_one_cycle` | (a) memo off; (b) `SourceNotDue` not memoised (round-2 B3) | **killed, both** |
| `test_an_unreadable_listing_with_a_closed_breaker_was_recorded_as_not_asked` | always `SourceNotDue` on an unreadable page (round-2 B2) | **killed** |
| `test_an_open_breaker_was_recorded_as_a_failure` | open breaker returns `None` | killed |
| `test_a_slow_venue_spent_the_cycle` | pre-request budget check removed | killed |
| `test_a_cold_cycle_ignored_the_published_rate_limit` | snapshot limiter disabled | killed |
| `test_the_listing_was_refetched_on_every_restart` | (a) persisted listing ignored | killed |
| | (b) persisted listing's market-date check removed | **survived.** See N6 |
| `test_a_stale_same_day_listing_was_never_refreshed_intraday` | "already today, no refresh" guard added | killed |
| `test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book` | `warm_delta_min` back to 0.02 | killed (the flip gate fails) |

### Safety tests (5/5 genuine)

A single line was added to `webull_chain.py`, one per mutant: `from tbot.broker import base` inside a function, `import webull.trade`, `def place_order()`, a comment naming `account_id`, one naming `webull_quotes`, and one naming `WEBULL_APP_KEY`. Each mutant was killed by its test.

### Measurement-script tests (13 genuine, 1 decorative)

- **Killed:**
  - `PYTH_KEY` set to `"underlying_realtime"` (kills both Pyth tests).
  - `_hot_quotes` returns every row, and returns every row when no hot set is given.
  - M2 counts unpaired rows, and reports 0.0 for an empty set.
  - M3 counts unquotable rows, and reports 0.0 for an empty set.
  - M7's `None` guard removed, and a signed gap instead of the absolute one.
  - The default `--data-dir` is the bot's `data/webull_chain_measure`.
  - The temp directory is not cleaned up.
  - An explicit `--data-dir` is deleted.
  - Breaker-open observations are not counted.
- **Decorative: `test_near_expiry_presence_used_the_utc_date_instead_of_the_market_date`.**
  - Reinstating the named mistake, `asof = now.date()` in place of `market_date(now)` in `run()`, **passes**.
  - The test pins only the ≤60-DTE range arithmetic, which a range mutant does kill.
  - Its own docstring concedes that the UTC mistake would be "the caller's own bug". See B2.

### Extra mutants (test gaps; all six run against all 42 new tests)

| mutant | result |
|---|---|
| budget checked **after** each request instead of before | survived (round-2 N7 still open) |
| listing-endpoint rolling limiter disabled | survived; `LISTING_REQUESTS_PER_60S` has no test |
| prior stock-print fallback never used | survived; untested |
| `underlying_realtime` always `True` | survived; untested |
| stamped warm rows never age-pruned | killed |
| listing never persisted | killed |

## 3. Match to the design, and switch-off behaviour

**Matches (checked in code, and by test or probe):**
- Listing filter, atomic persist, same-date reuse under 4 h, cold page-through with `SourceNotDue` on budget, warm refresh at 2 pages a cycle, swapped in only when complete.
- Hot and warm tiers, held positions first, stalest-first warm, and `WARM_MAX_AGE_S`.
- Checked before each request: `BUDGET_S`, and the per-endpoint rolling limit of 24 per 60 s (§10).
- Per-cycle memo, including cycles that raised. Coverage below 0.90 gives `None`. An open breaker raises `SourceNotDue`. A failed batch is never back-filled.
- The row's own `quoted_at` is kept and `field_sources` stays empty. The source is `webull_chain`. Parity spot, with the ≤60 s fallback.
- N1 (worse-of) and N2 (an omitted delta is unknown).

**Live-data check (n=1, sandbox capture, not a finding):**
- The real captured `option_listing_v2` page 1 (probe `…170330Z.json`, 1,000 rows, body keys `data` and `pagination_key`) went through G1's `_rows_from_body` and this builder's `_listing_row` and `_listing_kept`. **1,000/1,000 rows kept**, 5 expiries. The field names the builder assumes (`symbol`, `root_symbol`, `def_type`, `multiplier` = `"100.0000000000"`, `status`) are all present in the real payload.
- The 10 real near-the-money option rows went through G1's `quote_from_snapshot` and one `fetch()`. Coverage was 10/10 and nothing raised. The result was `None`, correctly: parity cannot solve from 5 strikes, and a 906 s-old book is not paired with a live print.

**Switch off: behaviour unchanged, proven structurally.**
- No module in `src/` imports `tbot.data.webull_chain`. `import tbot.app` leaves it out of `sys.modules`, and so does `build()` against the ledger copy.
- The only other `src` change is `chain.py`, whose code is AST-identical to the base.
- The G2 build has no switch of its own; the switch is G4's. G2 therefore has no committed switch-off test. G4 must add `test_an_unarmed_host_built_a_router_that_differs_from_today` (round-2 N9, still open).

**Deviations:** B1 below, and N1-N5.

## 4. Call path from `tbot.app:main`, and the safety invariant

- `webull_chain` is **not on any path from `main`**. It is reached only from the tests and `scripts/measure_webull_chain.py`.
- Importing it alone loads no `webull*`, no `tbot.broker*` and not `tbot.data.webull_quotes`. I checked `sys.modules` after a bare import.
- Its imports are only `tbot.compute.{greeks,parity,timeto}`, `tbot.data.{chain,chain_router,spot}` and the standard library. There is no `WEBULL_` string, no `account_id`, and no order-named function. All five safety tests are mutation-proven.
- The script imports `WebullQuotes` from the DATA reader inside `_build_reader()`. It imports no trade client and calls no order method. Its only other network call is a read-only `GET 127.0.0.1:8787/api/market`.
- **No path runs from the Webull DATA credentials to any order call.**
- `fetch()` raises only `SourceNotDue`, plus `ValueError` on a naive `now`. `ChainRouter.fetch` catches both (`chain_router.py:633`, `:645`). Nothing at boot or in replay calls it.

## 5. Ledger replay (one `mode=ro` copy)

- **The copy.** `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` wrote it once into `<worktree>/replay_ledger/tbot.sqlite3` (151,183,360 bytes).
- **The environment.** The replay ran under `env -i PATH=/usr/bin:/bin PYTHONPATH=src`, with no `TBOT_*` or `WEBULL_*` variables. `app.load_dotenv` was a no-op, and the worktree has no `.env`.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** ok. Cash **934.5101**, every position quantity 0.
- **`tbot.app.build(env={"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`:** ok. `engine.portfolio.cash` **934.5101**, no open positions. `webull_chain` was not imported.
  - It logged the expected "DESK HALTED AT BOOT", because this is a simulator against a webull ledger, and the 3 cross-venue skips. It did not raise.
  - `build()` was run a second time **on the same copy** to read the portfolio attribute. No second copy was made.
- **Against the live bot.** Read-only `GET /api/account`: cash 934.5100552. It matches to the cent.
- **Copy deleted** (`rm -rf <worktree>/replay_ledger`).

## 6. Findings

### Blocking (2)

- **B1 (new): one unreadable first page stops the listing refresh until the market date changes.**
  - **Where.** `_warm_refresh_listing` sets `_warm_refresh_started = True` before it checks `result is None`, and leaves the cursor at `None`. Every later call then hits `if self._warm_refresh_started and cursor is None: break` and asks nothing, until `market_date` changes.
  - **Measured (probe).** A listing was loaded at the open. At +2 h, one call returned `None`, and the venue was healthy afterwards. Over the next 20 cycles: **0 listing requests**, and a contract newly listed by the venue **never appeared**.
  - **Consequences.**
    - `LISTING_MAX_AGE_S`'s own promise is broken silently.
    - If this happens on the first cycle of a new market date, yesterday's listing serves all day.
    - Because the hot tier takes held positions only from the listing (N3), a strike added intraday and bought on a Cboe-standby cycle is never quoted by Webull that day.
  - **Test gap.** No test covers this.
  - **Fix.** Do not mark the refresh started on a `None` page, or reset the state when a page fails. Add a regression test, for example `test_one_unreadable_refresh_page_froze_the_listing_for_the_day`.
- **B2 (new): decorative test.** `test_near_expiry_presence_used_the_utc_date_instead_of_the_market_date` passes with its named mistake reinstated (§2).
  - **Fix, either way:**
    - Rename it after what it does pin (the range).
    - Or make it drive `run()`/the M6 path with a `now` at 21:34 ET, where the UTC date is already tomorrow, so that the named mistake fails it.
  - Round 2 held a decorative test to be blocking, and I apply the same standard.

### Non-blocking: fix before arming, or carry to G4

- **N1 (new): the module docstring contradicts the code.**
  - Lines 39-74 still say the builder "does not compute" the worse-of formula, and that "the measured stamp is what the book carries either way".
  - They also cite `test_a_declared_fifteen_minute_delay_was_overruled_by_a_fresher_stamp`, which no longer exists.
  - The code implements N1 worse-of. Correct the docstring to match (CLAUDE.md §8).
- **N2 (new): how worse-of is encoded changes the book's provenance.**
  - When the declared delay beats the measured age, the book ships `publisher_stamped=False`, with `assumed_delay_s` equal to the *excess*, for example 10 s. `data_age_s` is correct: it equals the declared delay.
  - On the sandbox's delayed feed (measured 901-915 s against a declared 900 s), `age_is_measured` will therefore flip from cycle to cycle.
  - `history.py` would store `assumed_delay_s` as that excess rather than as the declared 900.
  - G4's health rule ("measured → `content_ts = now - age_s`, else `liveness_ts`") would take the liveness branch on those cycles.
  - It cannot mask a frozen book: a frozen book's measured age exceeds the declared delay, so the book stays measured. It is still a provenance wart.
  - Design §1's own `snapshot_ts = min(median, ingest - declared)` with `publisher_stamped=True` gives the same age without the flip.
- **N3 (new): a held contract missing from the listing is never quoted.**
  - `select_universe` takes held positions only from `listing` (line 532). Probe: `held=['TSLA261020C00103000']` with that symbol absent from the listing gives no hot row.
  - Design §1 says "the held open positions first". The OCC symbol is known, so it can be asked directly.
- **N4 (new): the measurement script re-counts stale cycle stats.**
  - `last_cycle_stats` is set only after the hot band is asked. A cycle that raised (breaker open, listing loading, no spot) or returned early leaves the previous cycle's dict in place, and `run()` appends its coverage and listing size again. Probe: a breaker-open cycle left the stats unchanged.
  - This biases the §7 M3 gate toward the last good cycle.
  - Fix: reset `last_cycle_stats = None` at the start of each fetch, or in the script before each fetch.
- **N5 (round-2 N5, still open): the prior stock print becomes the book's spot.**
  - Probe: on a book 3 s old, with parity refused and this cycle's stock snapshot failing, `spot` = the **241 s-old** print. `underlying_realtime=False` flags it honestly.
  - Design §1 limits the prior print to "selection only".
- **N6: the market-date half of the restart test is not pinned.**
  - Removing the persisted listing's market-date check survives, because the scenario is 24 h apart and the 4 h age check also rejects it.
  - Add a scenario less than 4 h old across a date change, for example fetched 23:00 ET and restarted 01:00 ET.
- **N7: untested behaviour** (the surviving extra mutants in §2):
  - budget checked before rather than after (round-2 N7);
  - the listing-endpoint rate limit;
  - the prior-print fallback;
  - the `underlying_realtime` flag.
- **N8 (round-2 items, still true):**
  - the first cold cycle is refused (the `COLD_IV` hot band is larger than 24 requests), and the warm sweep takes about 9-10 cycles under the 24/60 s limit;
  - the per-contract memory maps are never pruned;
  - G4 owns the switch-off test.

## 7. Hygiene

- **Where these notes are.** Worktree isolation refused a write to the shared checkout's `docs/audit/fix-WB-2-verify.md`, which still holds the round-2 text. These notes are therefore in this worktree at `docs/audit/fix-WB-2-verify.md`, the one untracked file. Copy them over the shared path.
- The worktree is otherwise left detached at `0343ca5` with no changes. The `__pycache__`, `.pytest_cache` and `.ruff_cache` directories that my runs created have been removed.
- The ledger copy is deleted.
- My scratch probes and harness files were in my own scratchpad subdirectory and have been deleted.
- No branch was moved. Nothing was merged, pushed or rebased.
- The live bot was not touched, apart from read-only `GET /api/account`.
- I placed, cancelled and previewed no order.

**safe_to_merge = false: 2 blocking findings are open (B1, B2).**

---
## ARCHITECT'S ADDITIONS FOR ROUND 4 — MUST-FIX, same standard as the blocking items
- **N1:** correct the module docstring (lines ~39-74) to describe the worse-of rule the code implements, and remove the
  reference to the deleted test (CLAUDE.md §8: report what the code does).
- **N2:** when the declared delay beats the measured age, the book's provenance must say so plainly: the book's age
  basis is the DECLARED delay (not "publisher-stamped with a small excess"). Carry an explicit, truthful field
  (e.g. age_basis = "declared_delay" | "measured_stamps") so no reader mistakes a declared delay for a measured stamp;
  test named after the mistake, mutation-proven.
