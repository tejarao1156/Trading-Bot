# Independent verification: WB-2 (G2, the Webull primary-chain builder) at `fe674d0`, round 4

I ran this verification on 2026-09-24 in worktree `wf_1a789242-4ef-2`, after `git checkout --detach fe674d0`. The fork point with `base_tsla` is `edd98cd`, and `base_tsla` is now at `26292ef`.

I did not write this code. Everything below comes from running it. I read the round-3 notes (`fix-WB-2-verify.round3.md`) only to check whether its findings had been fixed.

**Verdict: safe_to_merge = false. Two blocking findings are open.**
- **B1 (new, safety).** When the full suite runs in the main checkout, the new test module arms a Webull DATA reader against **production `api.webull.com`** using the operator's real `.env` credentials. I measured this with a mirror `.env` that has dummy values. Details are in §6.
- **B2.** One decorative test. Details are in §2.

Neither finding can degrade the running bot today, because nothing in `src/` imports the builder.

| check | result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!", exit 0) |
| Full suite, counted from `--junitxml` | **5,624 tests, 0 failures, 0 errors, 10 skipped** (204 s) |
| Mutation proof of the 45 tests this change adds | **44 genuine, 1 decorative**. I ran 74 mutants: 58 named-defect mutants (56 killed, 2 survived) and 16 extra coverage mutants, all run against all 45 tests (4 killed, 12 survived) |
| Design match; behaviour with the switch off | Matches, with the deviations listed in §3. Switch-off behaviour is unchanged. I proved this structurally and by running `build()` on the ledger copy |
| Call path from `tbot.app:main`; path from DATA keys to an order | The builder is not reachable from `main`. There is no path from the DATA credentials to any order call |
| Replay on one `mode=ro` copy of the live ledger | **ok**. `rebuild_portfolio` gives cash 934.5101 with 0 open. `build()` gives 934.5100552 with 0 open. Live `/api/account` shows 934.5100552, a match to the cent. The copy is deleted |
| Trial merge onto `base_tsla` | `git merge-tree --write-tree base_tsla fe674d0` gives clean tree `bf2d694`. Since the fork, `base_tsla` changed only `research/opra_*` and their tests, which do not overlap these files. I did not run the suite on the merged tree |

---

## 0. What the change contains (`git diff edd98cd...fe674d0`)

- New `src/tbot/data/webull_chain.py` (1,383 lines).
- New `scripts/measure_webull_chain.py`.
- New tests: `tests/test_webull_chain_builder.py` (25), `tests/test_webull_chain_safety.py` (5) and `tests/test_measure_webull_chain.py` (15), for 45 in total.
- `src/tbot/data/chain.py`: docstrings, **plus one code change**, the new dataclass field `ChainSnapshot.age_basis: str | None = None`.
  - I stripped every string-expression statement from the base and head files and diffed the ASTs. The single `AnnAssign` for this field is the only difference.
  - Design §6 gives G2 "docstrings only" in `chain.py`. The field is what the architect's round-4 must-fix N2 asked for, so I record it as an authorised deviation, not as a defect.
  - An AST scan of `src`, `tests` and `scripts` found that every `ChainSnapshot(...)` construction uses keywords only, with at most 0 positional arguments. No `asdict` or `ChainSnapshot(**d)` round-trip exists. Inserting the field therefore cannot shift any argument.

## 1. ruff and the full suite

- `ruff check src tests scripts`: exit 0.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…`, run from the worktree with `rc=0`. The XML `<testsuite>` reports tests=5624, failures=0, errors=0, skipped=10.
- The replay probe printed `tbot.__file__` from the worktree's own `src`, so the code under test was this commit.

## 2. Mutation proof (74 mutants)

**Method.**
- I made a private copy of the tree (`src`, `tests`, `scripts`, `pyproject.toml`).
- For each mutant, a harness applied exact-string edits (each had to match exactly once), ran the named test(s), recorded pytest's exit code and restored the bytes.
- "Killed" means exit code 1, a test failure.
- Afterwards, `diff -rq` against the worktree showed the copy restored.

### Builder tests: 25/25 genuine

| test | defect reinstated | result |
|---|---|---|
| `test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band` | `COLD_IV` 0.75; and 0.77 (the "not the smallest" half) | killed, both |
| `test_a_held_contract_outside_the_band_went_unquoted` | held-first loop disabled | killed |
| `test_an_adjusted_series_entered_the_book` | both root filters in `_listing_kept` disabled | killed |
| `test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles` | warm rows restamped to `ingest_ts` | killed |
| `test_the_book_age_was_the_freshest_row_not_the_typical_one` | `snapshot_ts = max(stamps)` | killed |
| `test_a_declared_delay_worse_than_a_fresh_stamp_was_ignored` | worse-of always takes the measured age | killed |
| `test_a_declared_delay_was_indistinguishable_from_a_measured_stamp` (N2) | (a) declared branch labelled `measured_stamps`; (b) `age_basis=` dropped at the `ChainSnapshot` call; (c) measured branch labelled `declared_delay` | killed, all three |
| `test_an_unstamped_hot_book_was_reported_as_zero_age` | (a) `publisher_stamped=True`; (b) `age_basis` mislabelled | killed, both |
| `test_an_unstamped_hot_book_with_no_declared_delay_was_refused` | ships at age 0 instead of returning `None` | killed |
| `test_a_delayed_book_was_paired_with_a_live_spot` | `if hot_age_s <= 60` becomes `if True` | killed |
| `test_a_partial_answer_was_filled_from_another_source` | coverage floor disabled | killed |
| `test_a_hot_band_that_asked_nothing_was_reported_as_fully_covered` | `0/0` gives coverage 1.0 | killed |
| `test_a_cycle_that_never_cleared_coverage_never_learned_a_real_delta` | hot deltas cached only after the coverage floor | killed |
| `test_an_omitted_vendor_delta_was_cached_as_zero_and_demoted_the_contract` | `!= 0.0` guard removed | killed |
| `test_a_budget_truncated_warm_sweep_falsely_marked_unfetched_symbols_as_just_asked` | the sliced list is marked instead of the dispatched one | killed |
| `test_an_unstamped_warm_row_never_aged_out_of_the_cache` | unstamped rows ageless | killed |
| `test_the_cross_check_asked_webull_twice_in_one_cycle` | (a) memo off; (b) `SourceNotDue` not memoised | killed, both |
| `test_an_unreadable_listing_with_a_closed_breaker_was_recorded_as_not_asked` | always `SourceNotDue` | killed |
| `test_an_open_breaker_was_recorded_as_a_failure` | open breaker returns `None` | killed |
| `test_a_slow_venue_spent_the_cycle` | pre-request budget check removed | killed |
| `test_a_cold_cycle_ignored_the_published_rate_limit` | snapshot limiter disabled | killed |
| `test_the_listing_was_refetched_on_every_restart` | (a) persisted listing ignored (the named defect) | killed |
| | (b) market-date check on the persisted listing removed | **survived** (round-3 N6, still open; not the named defect) |
| `test_a_stale_same_day_listing_was_never_refreshed_intraday` | "already today" guard added to the warm refresh | killed |
| `test_one_unreadable_refresh_page_froze_the_listing_for_the_day` (round-3 B1) | `_warm_refresh_started = True` set before the `None` check | **killed**, so the fix holds |
| `test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book` | `warm_delta_min` back to 0.02 | killed |

### Safety tests: 5/5 genuine

One mutant per test, each appending one line to `webull_chain.py`:
- a function body with `from tbot.broker import base`
- a function body with `import webull.trade`
- `def place_order()`
- a comment naming `account_id`
- a comment naming `webull_quotes`
- a comment naming `WEBULL_APP_KEY`

Every one was killed. The first test is covered by the first two mutants.

### Measurement-script tests: 14 genuine, 1 decorative

**Killed:**
- `PYTH_KEY = "underlying_realtime"`, run against each Pyth test separately and against both together.
- The hot filter returns every row.
- No hot set returns every row.
- M2 counts unpaired rows.
- M2 empty returns 0% instead of `None`.
- M3 counts unquotable rows.
- M3 empty returns 0.0.
- M6 range widened.
- **M6 caller uses `now.date()` (UTC)**: killed, so round-3 B2 is fixed.
- M7 `None` guard removed.
- M7 `underlying - spot`.
- Default `--data-dir` is the bot's `data/webull_chain_measure`.
- Temp directory not cleaned up.
- Explicit `--data-dir` deleted.
- Breaker observations not counted.

**Decorative (B2): `test_parity_gap_was_computed_as_the_absolute_difference`.**
- Reinstating the named mistake in its most natural form **passes**. That form is deleting `abs()` to give `return snap.spot - snap.underlying_last`.
- The fixture has `spot` 100.25 above `underlying_last` 100.10, so the signed and absolute gaps are both 0.15. Only the reversed sign (`underlying - spot`) is caught.
- **Fix:** put `spot` below `underlying_last` in the fixture, or assert both orderings.
- Round 3 treated a decorative test as blocking, and I apply the same standard.

### Extra mutants (coverage gaps; each run against all 45 tests)

| mutant | result |
|---|---|
| budget checked **after** each request instead of before | survived (open since round 2) |
| listing-endpoint rolling limiter disabled (cold and warm) | survived |
| prior stock-print fallback never used | survived |
| `underlying_realtime` always True | survived |
| listing filters: expired kept / `def_type` / `multiplier` / `status` disabled | **all 4 survived.** Only the root filter is tested, although design §1 lists all five |
| `_median_ts` tie picks the newer row | survived |
| naive `now` accepted | survived |
| `fetch` lets unexpected exceptions escape | survived. The router's `except Exception` still contains them |
| warm `request_cap` ignored | survived |
| warm listing refresh swapped in **before** it is complete | **survived.** Design §1 says "swapped in only when it is complete"; untested |
| warm cache keeps rows no longer in the targets | survived |
| stamped warm rows never age-pruned | killed |
| `HOT_MIN_COVERAGE` 0.50 | killed |
| stalest-first ordering dropped | killed (by the acceptance gate) |
| cold listing never persisted | killed |
| in-memory `LISTING_MAX_AGE_S` ignored | killed |

## 3. Match to the design, and switch-off behaviour

**Matches (checked in the code, and by the tests or probes above):**
- Listing: the §1 filters; atomic temp-file-and-rename persist; reuse on the same date under 4 h; cold page-through that raises `SourceNotDue` when the budget runs out; warm refresh at 2 pages a cycle, swapped in when complete.
- Tiers and caps:
  - Hot and warm tiers, with held positions first. The warm tier is swept stalest first and dropped past `WARM_MAX_AGE_S`.
  - The budget is checked before each request.
  - The §10 per-endpoint rolling limit is 24 per 60 s.
  - The per-cycle memo covers raised cycles too.
- Book assembly and failure handling:
  - Hot coverage below 0.90 gives `None`. An open breaker raises `SourceNotDue`. Nothing is back-filled from another source.
  - Each row keeps its own `quoted_at`. The source is `webull_chain`. Parity gives the spot, with the ≤60 s fallback to the stock print.
- The round-3 decisions: N1 (worse-of) and N2 (an omitted delta is unknown; the book carries `age_basis`).

**G2 acceptance, run on the fixture through a fake reader** (probe, 12 cycles at 60 s):
- Cycle 0 is refused. The cold `COLD_IV` hot band is 586 contracts, and the 24/60 s limit answers only 480 of them (82%).
- From cycle 1 there is a book every cycle.
- Steady state is 24 snapshot requests a cycle: 21 hot and 3 warm. The hot band is 410 of 410, and the warm set converges at 928 quotes.
- Parity spot is 372.77.
- Net GEX is $600.4M against $734.6M for the full book: −18.3% against a 20% gate.
- The flip is $341.45 against $343.30: a $1.85 gap against a $2 gate.
- With a declared 15-minute delay, age is 900 s, `age_basis="declared_delay"` and `publisher_stamped=False`. With a 0-minute delay, age is 2 s and `age_basis="measured_stamps"`.
- **The margins are thin (n=1).** See N5.

**Deviations (none blocking):**
- `chain.py` gained a field (§0, authorised by the architect's round-4 N2).
- `ingest_ts` is read after the warm sweep, not "when the last hot batch returned" (§1). This errs in the conservative direction: the measured age comes out slightly older.
- The reference-spot fallback uses the prior **stock print**, up to 300 s old, as the book's spot. The design says the previous book's spot, "for selection only" (round-3 N5, still open).
- A held contract absent from the listing is still never quoted (round-3 N3, still open; `select_universe` line 531).

**Switch off: behaviour unchanged.**
- G2 has no switch of its own; `TBOT_WEBULL_CHAIN` belongs to G1/G4.
- No module in `src/` imports `tbot.data.webull_chain`.
- On the ledger copy, `build()` leaves both `tbot.data.webull_chain` and every `webull*` SDK module out of `sys.modules`. The router is still built from `[cboe, nasdaq, yahoo]`.
- The only other `src` change is the defaulted `age_basis` field. Every existing producer leaves it at `None`, and nothing reads it.
- The full suite is green, and the ledger replay matches to the cent.
- A committed switch-off test (`test_an_unarmed_host_built_a_router_that_differs_from_today`) belongs to G4 and is still owed there.

## 4. Call path from `tbot.app:main`, and the safety invariant

- `webull_chain` is not on any path from `main`. It is reached only from its tests and from `scripts/measure_webull_chain.py`.
- Its imports are the standard library plus `tbot.compute.{greeks,parity,timeto}` and `tbot.data.{chain,chain_router,spot}`.
  - It contains no `webull` import, no `tbot.broker` import, and neither the string `webull_quotes` nor `WEBULL_`.
  - It holds no `account_id` and defines no order-named function. All five of these are mutation-proven.
- The script imports only `ARM_KEY` and `WebullQuotes` from the DATA reader, inside `_build_reader()`.
  - It imports no trade client and calls no order method.
  - Its only other network call is a read-only `GET 127.0.0.1:8787/api/market`.
- **There is no path from the Webull DATA credentials to any order call.**
- `fetch()` raises only `SourceNotDue`, plus `ValueError` on a naive `now`. `ChainRouter.fetch` (lines 729 and 747) and `_cross_check` (line 1066) catch both. Nothing at boot or in replay calls it.

## 5. Ledger replay (one `mode=ro` copy)

- **The copy.** `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` wrote it once to `<worktree>/replay_ledger/tbot.sqlite3` (152,264,704 bytes).
- **The environment.** The process ran with only `PATH`, `HOME`, and `TBOT_DATA_DIR` set to the copy's directory. The worktree has no `.env`.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** ok. Cash 934.5101, 0 open.
- **`tbot.app.build(env={"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`:** ok. Cash 934.5100552, 0 open. It logged "replayed 50 fills", plus the expected 3 cross-venue skips and "DESK HALTED AT BOOT" (a simulator against a webull ledger). It did not raise.
- **Against the live bot.** Read-only `GET /api/account`: cash 934.5100552. Equal.
- **The copy is deleted** (`rm -rf replay_ledger`).

## 6. Findings

### Blocking (2)

**B1 (new): importing the test module loads the operator's real `.env` with a different parser. In the main checkout this arms a production-endpoint Webull DATA reader in 9 unrelated tests.**
- **Mechanism.**
  - `tests/test_measure_webull_chain.py` runs `scripts/measure_webull_chain.py` at **collection**, which is before any test and before any fixture.
  - Line 77 of the script calls **python-dotenv**'s `load_dotenv(<repo>/.env)` at module import.
  - For the operator's line 43, `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`, python-dotenv strips the inline comment and yields `'api.webull.com'`. The project's own `storage.postgres.load_dotenv` deliberately yields `'api.webull.com      # only if y'`, which `endpoint_problem` refuses. I measured both parsers on a dummy file with that exact line shape.
  - The `.env` keys persist in `os.environ` for the whole session. `_pristine_environment` restores each test to the environment it started with, and that environment already includes them.
  - The operator's `.env` sets `TBOT_WEBULL_QUOTES`, `WEBULL_DATA_APP_KEY` and `WEBULL_DATA_APP_SECRET`. I read the key names only, plus the non-secret switch and endpoint lines.
  - No conftest fixture blanks `TBOT_WEBULL_QUOTES` or `TBOT_WEBULL_CHAIN`; the existing fixture disarms only the trading switch.
- **Measured.** I ran the full suite twice in private copies. Each copy had a `.env` with the operator's key names and line-43 shape but dummy values. A probe logged every `WebullQuotes.from_env` that returned a reader, and blocked every non-loopback DNS lookup.
  - **With this test file:** 18 `from_env(os.environ)` calls returned an **armed reader for `endpoint='api.webull.com'`**, across 9 tests. The tests were:
    - in `test_app.py`: `test_the_cli_status_command_exits_zero`, `test_once_trades_the_live_account_with_no_flag_to_stop_it` and `test_only_the_serve_path_watches_the_loop_for_a_stall`;
    - two tests in `test_blind_w1_app.py`;
    - one test each in `test_float_and_reserve.py`, `test_instance_lock.py` and `test_losing_streak.py`.
  - **Without it (control):** 0.
  - Both runs were green: 5,624 and 5,609 tests.
  - No DNS lookup to any `*webull*` host was attempted in either run. So the reader was constructed but not asked. This is **not** evidence that a real call would never happen; it is the result of one run with these tests.
- **Why blocking.**
  - The merge procedure runs the full suite in the main checkout, which has the real keys.
  - The conftest's stated invariants are that no test depends on this machine's `.env` and that the suite never reaches a real venue.
  - `api.webull.com` is also the real-money order host (design §7-f). One test that runs a cycle against a `build()` with the default environment is enough to send the DATA keys there.
  - This also defeats the `endpoint_problem` guard that currently keeps the reader off on this host (design D5).
- **Fix.**
  - Move `load_dotenv` into `main()`, and use the project's own `tbot.storage.postgres.load_dotenv`, so the script sees the same endpoint the bot sees.
  - Add a regression test named after the mistake, for example `test_importing_the_measurement_script_loaded_the_operators_env`. It should assert that importing the module leaves `os.environ` unchanged.
  - Defence in depth, for G4 or conftest owners: blank `TBOT_WEBULL_QUOTES` and `TBOT_WEBULL_CHAIN` in the autouse disarm fixture.

**B2: decorative test.** `test_parity_gap_was_computed_as_the_absolute_difference` passes with `abs()` removed (§2). Swap the fixture ordering.

### Non-blocking: fix before arming, or carry to G4

- **N1: coverage gaps** (the surviving extra mutants in §2):
  - the listing filters for expiry, `def_type`, multiplier and status;
  - "swapped in only when complete";
  - budget checked before rather than after;
  - the listing-endpoint limiter;
  - the prior-print fallback;
  - `underlying_realtime`;
  - warm request cap;
  - naive `now`;
  - the market-date half of the restart test (round-3 N6).
- **N2: `age_basis` has no reader.** Nothing in `src/` reads it. `history.py` still stores `assumed_delay_s` as the *excess*, which is the round-3 N2 provenance wart. Under CLAUDE.md ("built, tested and never called is not a feature"), G4 must wire it into the persisted record and/or health. Otherwise the N2 fix stops at the object.
- **N3 (round-3 N3/N4/N5, still open, checked by reading):**
  - a held contract missing from the listing is never quoted;
  - `last_cycle_stats` is not reset when a cycle raises, so the script re-counts the previous cycle;
  - the prior stock print, up to 300 s old, becomes the book's `spot`.
- **N4: the rate limit leaves little room.**
  - Under the 24/60 s sandbox limit, steady state is 21 hot plus 3 warm requests.
  - A hot band above about 533 contracts can never reach 0.90 coverage, so Webull would never produce a book.
  - The first cold cycle is always refused (586 contracts in the hot band).
  - G4 must pass the production limit once it is confirmed (§10).
- **N5: thin acceptance margins, n=1.** GEX is −18.3% against the 20% gate, and the flip gap is $1.85 against the $2 gate. On one book this is a sanity check, not a finding.
- **N6: the script's endpoint differs from the bot's.** This is the same parser mismatch as B1. As written, running `measure_webull_chain.py` on this host today would dial production `api.webull.com`, while the bot refuses that endpoint. Fix `.env` line 43 first (D5), or adopt the B1 fix.
- **N7:** the per-contract memory maps (`_last_delta`, `_atm_iv_by_expiry`) are never pruned (round-2/3, still true).

## 7. Hygiene

- **Where these notes are.** Worktree isolation refused a write to the shared checkout's `docs/audit/fix-WB-2-verify.md`, which still holds the round-2 text. These notes are therefore in this worktree at `docs/audit/fix-WB-2-verify.md`, the one untracked file. Copy them over the shared path.
- The worktree is left detached at `fe674d0`. I removed the caches my runs created.
- The ledger copy is deleted.
- My scratch trees, harness, mirror `.env` (dummy values) and probe logs were under `$TMPDIR/wb2v`, and all of it has been deleted.
- No branch was moved. Nothing was merged, pushed or rebased; `merge-tree` writes no ref.
- The live bot was not touched apart from a read-only `GET /api/account`. No order was placed, cancelled or previewed.
- I read no secret values from `.env`, only key names and the non-secret switch and endpoint lines.

**safe_to_merge = false: 2 blocking findings are open (B1, B2).**

---
## ARCHITECT'S DIRECTION FOR ROUND 5 (author: Opus) — MUST-FIX
- B1 root cause, fixed at the root: NO module in scripts/ or src/ may load `.env` (or mutate os.environ) at IMPORT.
  measure_webull_chain.py loads configuration only inside main(), through the project's own loader
  (storage.postgres.load_dotenv), never python-dotenv. Its test must not execute the script at collection.
- Add a suite-wide guard in tests/conftest.py (you may edit it this round): every test runs with TBOT_WEBULL_QUOTES,
  TBOT_WEBULL_CHAIN and all WEBULL_DATA_* removed from the environment unless the test sets them itself; and a test
  that fails if any test constructs a Webull reader for a non-sandbox host without setting that itself
  (named after this mistake, e.g. test_collecting_the_suite_armed_a_production_webull_reader).
- Then clear the other blocking/decorative items in the notes above, and re-read the WHOLE module once for the
  classes of defect the earlier rounds found (unknown-as-zero, stale state after a failed request, provenance
  honesty, docstrings that contradict code) — fix any further instance you find, each with a named test.
