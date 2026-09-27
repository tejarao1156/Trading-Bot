# Independent verification: fix group W3-1 (commit 32dd4fa)

Verifier: independent, did not write the fix. Worktree `wf_3503bdc2-f65-7`, detached at `32dd4fa`.
Claim: fixes survivors[0] (Cboe payload with no spot parsed to spot=0.0 -> ZeroDivisionError in build_view)
and survivors[8] (`RepricedQuote.limit_price` rounded a buy to the nearest tick) of `BLIND-RUN-BCD-W3.json`.

## Verdict

| item | result |
|---|---|
| ruff check src tests scripts | **clean** ("All checks passed!", exit 0) |
| Full suite (junitxml) | **tests=4676, failures=0, errors=0, skipped=9**, 886.5 s; 4676 `<testcase>` elements |
| Tests added | 12 functions, 37 test cases, all pass |
| Mutation-proven | **37 of 37** cases fail under at least one mutant |
| Decorative | **0** |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a copy of the live ledger | **ok**: `rebuild_portfolio` ok, then `build()` ok |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

Base note: the commit's parent is `adf4f1c`, not the current `base_tsla` tip (`43472bd`). The commits between
(W2-1, W2-11) touch `broker/webull.py`, `data/quote.py`, `data/sources.py` and `engine.py`, but not
`chain.py`, `repricer.py`, or `sources.fetch_chain` (0 hunks mention it). `git merge-tree --write-tree base_tsla 32dd4fa`
gives a clean tree (`a819ea3`), with no conflicts. I checked that merged tree out in the worktree and ran the new tests plus every chain, router,
repricer and integration file, and the new base_tsla tests nearest this code
(`test_a_parser_that_raised_left_its_source_reading_healthy`,
`test_a_replayed_chain_book_that_lost_its_replay_marker`, `test_quote_age_calendar_and_breaker`).
Result: tests=247, failures=0, errors=0 (junitxml). Then I reset the worktree to `32dd4fa`. The full suite was run on `32dd4fa`
itself, not on the merged tree.

## Diff (4 files, +240/-4)

- `src/tbot/data/chain.py` `parse_cboe`: raises `ValueError` when `spot` (current_price, else `_f(close)`) is not
  finite and > 0. When only current_price is missing, close still stands in.
- `src/tbot/compute/repricer.py`:
  - `build_surface` returns `VolSurface([], asof)` on a non-finite or non-positive `snap.spot`.
  - `reprice` returns `None` on a non-finite or non-positive `live_spot`.
  - `limit_price` now uses `round_to_tick(px, "up" if buy else "down")`.
- Two new test files, each named after its mistake.

## 1. Lint and suite

- `.venv/bin/python -m ruff check --no-cache src tests scripts`: exit 0, "All checks passed!".
- `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`: exit 0.
  - The testsuite element reports tests=4676, failures=0, errors=0, skipped=9, time=886.517.
  - I counted 4676 testcases. The two new files contribute 37, and none of them are non-passing.
  - This matches the author's claim of 4,676 tests.
- Environment note: while the suite ran, something outside my process tree repeatedly moved the pytest process to state `T`
  (stopped). An earlier verifier recorded the same thing. I resumed only my own PID with SIGCONT. This affected wall time only.

## 2. Mutation testing (each mutant applied, the named test file run via junitxml, then the source restored; `git status` was clean after each)

Defect reinstated:
- **M1 parser guard removed** (the original defect). 9/20 fail:
  - both "refused" tests;
  - all 7 `close` spellings (0, "0", "", "--", "NaN", -1.0, None);
  - `test_the_router_takes_the_next_source_when_cboe_has_no_spot`. Before the fix, the zero-spot book was returned.
- **M2 build_surface guard removed**. All 4 `build_surface` spot params fail (0, -1, nan, inf).
- **M3 reprice guard removed**. All 4 `reprice` spot params fail. This includes NaN, which returned a NaN RepricedQuote rather than raising.
- **M4 limit_price back to nearest**. 7/17 fail: the buy test, the sell test, and all 5 never-below/never-above params.

Over-strict guards (the requirement-zero direction):
- **M5 parser refuses when current_price is missing**. `test_close_still_stands_in_for_spot_when_only_current_price_is_missing` fails.
- **M6 build_surface always empty** and **M7 reprice always None**. `test_the_repricer_guard_refuses_nothing_at_a_real_spot` fails.
- **M12 parser refuses every book** and **M13 parser threshold spot > 1000**. `test_the_captured_book_parses_exactly_as_before` fails.
  So does the close-fallback test.
- **M8 always round up**. The sell test and the 5 bound params fail.
- **M9 naive ceil/floor without the epsilon**. `on_tick[sell-0.47]` fails.
- **M10 extra tick on buy**. All 5 `on_tick[buy-*]` fail, plus the buy test.
- **M11 extra tick on sell**. All 5 `on_tick[sell-*]` fail, plus the sell test.

Every one of the 37 cases failed under at least one mutant, so none is decorative. The requirement-zero tests pass on the
unfixed code, as they should. They are proven by the over-strict mutants instead: each fails when a guard would refuse
a legitimate book, surface, reprice or on-tick limit.

## 3. Call path from `tbot.app:main`

Parser refusal:
1. `app.main` (app.py:5071) calls `build()` (app.py:3978).
2. `build()` creates `Engine(fetch_chain=get_chain)` (app.py:4969/4993).
3. `app.run_once` / `_serve` calls `Engine.run_once`, which calls `self.fetch_chain(now)` inside `try/except Exception` (engine.py:891).
4. That is `get_chain` (app.py:4711), which calls `chain_router.fetch` (chain_router.py:597).
5. The router calls the `("cboe_delayed", _cboe)` fetcher (app.py:4466/4622), which calls `sources.fetch_chain` (sources.py:2340).
6. That dispatches through `_CHAIN_PARSERS["cboe"]` to `parse_cboe`.

The new raise has three places it can land, and none of them is a cycle traceback:
- **Live branch** (sources.py:2433). The ValueError leaves `fetch_chain` before `record_success`. `ChainRouter.fetch` catches it as
  `except Exception` (chain_router.py:645) and records `ChainAttempt(ok=False, error="ValueError")`, then goes on to the next
  source. Engine.run_once also wraps the fetch.
- **Replay/not-due branch** (sources.py:2419-2430). `except Exception` turns it into `SourceNotDue`, so a request nobody made
  is not recorded as a failure.
- **Other callers**. The only others in src or scripts are research scripts (`measure_lab_session`, `probe_cboe_underlying`,
  `measure_quote_overlay_effect`). There is no boot, `rebuild_portfolio` or ledger-replay caller. `storage/trades.py` imports neither
  module. `history.py` only mentions parse_cboe in a docstring.

Repricer guards:
- `Engine` publishes the view through `publish_view` (app.py:2175). That calls `build_view` (marketview.py:755), then `read_gamma_regime`
  (gex.py:1036), then `build_surface`. The other `build_surface` callers are gex.py:505/891 and marketview.py:867.
- `reprice` callers are app.py:2763/2802/3824, signal_desk.py:384 and research/lab.py:2641. None of the guards raises. Each returns an
  empty surface or `None`, which are that function's existing "cannot price" answers.

`limit_price` has no production caller. A grep of `.limit_price(` finds only tests/test_repricer.py:193 and tests/test_integration.py:221.

## Probe: the actual defect, run

This was run on the real fixture `tests/fixtures/tsla_chain_20260903.json.gz` at 32dd4fa.
- A payload with current_price and close removed now fails in `parse_cboe` with `ValueError: cboe payload carries no usable spot ... (close=None)`.
- The real book still parses: spot 372.805, 4720 quotes, and `build_view` returns a `MarketView`.
- A spot=0.0 snapshot built outside `parse_cboe` (`dataclasses.replace`) still makes `build_view` raise ZeroDivisionError, now at
  `compute/contracts.py:207`. The commit message states this. The refusal belongs in the parser, and Cboe is the only parser that
  falls back to a zero. See the non-blocking notes.
- Side note: the probe's pricing call refreshed the rate curve lazily. I did not block network in the probe, so it may have made
  a read-only GET to the rates source. It wrote nothing under `~/.trading-bot`.

## 4. Boot replay on a copy of the live ledger

- Source: `file:~/.trading-bot/tbot.sqlite3?mode=ro`, copied with `sqlite3.backup` into `<worktree>/vtmp/ledger/` (130,322,432 bytes).
- Isolation:
  - non-unix sockets and DNS were blocked in-process;
  - TBOT_/venue/key environment variables were stripped;
  - the working directory had no `.env`, and `load_dotenv` was stubbed in `app` and `storage.postgres`;
  - I asserted that `tbot` was imported from the worktree `src`, and that `_WEBULL_ARMED_AT_START` was False.
- `rebuild_portfolio(connect(copy), 1000.0)`: **ok**, cash 957.7500341999998.
- `build({TBOT_DATA_DIR: copy, TBOT_DRY_RUN: "true"})`: **ok**. It returned `Application` and logged:
  - "replayed 46 fills from the ledger: cash $957.75, 0 open";
  - the known refusal of 3 cross-venue simulator fills;
  - the designed "DESK HALTED AT BOOT" guard for an unarmed Webull ledger.
- Cross-check: a read-only `GET /api/account` on the live bot returned cash 957.7500341999998, which matches.
- Copy removed: True.
- **Disclosure: I made the copy twice, not once.** My first harness ended with `os._exit` before flushing stdout, so its result
  lines were lost. What survived in the log agreed with the second run: "replayed 46 fills", the same guards and no traceback.
  Both copies came from the mode=ro source, and both were deleted by the harness's `finally` block. I confirmed they were gone.

## Upstream / downstream (checked against the code)

- **Writer**: `parse_cboe`, on the chain fetch inside `Engine.run_once`, every cycle the chain is due.
- **Reader**: `ChainRouter.fetch` records the ValueError as a `ChainAttempt`. `get_chain` turns the failed attempt into a health failure
  for `cboe_delayed`, which surfaces on `/api/health` and `/api/blockers`.
  - Before the fix a spotless book stopped opens through a propose-stage traceback. Now it stops them through the normal
    critical-source-failure degraded mode.
  - I have not seen this live: no spotless Cboe payload has ever been observed.
- **Restart**: nothing is persisted. The refusal is recomputed for each payload, and replay does not touch it.
- **Venue**: none. The chain does not depend on the venue.

## Non-blocking observations

- The repricer guards alone do not make `build_view` safe on a zero spot from some *other* parser, because it then raises at
  `contracts.py:207`. The Nasdaq and Yahoo parsers were not examined for a zero-spot path. This is outside the scope of the two survivors.
- `build_surface`'s early return drops `solved_rates` and `solved_rate_source` (it returns `VolSurface([], asof)`). This only happens
  on a spotless book, which has no rates to report.
- A refused spotless Cboe payload counts as a Cboe failure. Three in a row make the critical source DEAD, and the ladder goes to
  L2_DEFENSIVE. That is the defined degraded mode and matches the stated intent. Before the fix, opens were blocked anyway.

## Not verified

- I did not observe the fix on live traffic, and a spotless Cboe payload has never been seen live.
- I did not run the full suite on the merged tree against `base_tsla`. That run covered only the 247 targeted tests.

## Cleanup

- The worktree was reset to `32dd4fa`. `git status --porcelain --ignored` is empty (the pycache directories were removed).
- The ledger copies were deleted.
- My scratch files (junit XML, scripts, logs) were deleted from the scratchpad.
