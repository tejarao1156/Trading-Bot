# Verification of fix W2-6: yahoo_chain survivors 32, 33, 34 and 35

**Verdict: safe_to_merge = true, with 0 blocking items open.**

**Where this file lives.** The requested path was `<repo>/docs/audit/fix-W2-6-verify.md` in the main checkout. This agent is isolated in its worktree and was refused writes to the shared checkout, so the notes are at the same relative path inside the verifier's worktree: `.claude/worktrees/wf_a18a8356-52b-40/docs/audit/fix-W2-6-verify.md`. Copy the file to the main checkout if it is wanted there.

- Verifier: an independent agent that did not write the fix. Everything below comes from running the code. The author's commit message was not relied on for any result.
- Commit verified: `7c79de15c0e86f8813d9271cb78d986b2924a0ee` (checked out detached in the verifier's own worktree).
- Commit parent / merge-base: `1940b0b`. `base_tsla` is now `32fa71d`, after the W4-1 and W5-2 merges.
  - The files those merges changed do not include `yahoo_chain.py` or the new test file.
  - `git merge-tree --write-tree 32fa71d 7c79de1` produces a tree with no conflicts.
- Claimed targets: survivors [32, 33, 34, 35] in `docs/audit/BLIND-RUN-BCD-W2.json`.
  - All four are in unit `data-chains`, file `src/tbot/data/yahoo_chain.py`.
- Files changed:
  - `src/tbot/data/yahoo_chain.py`: +83 / -30
  - `tests/test_yahoo_chain_edges_waiting_for_the_source_to_return.py`: new, 12 tests

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed!** (exit 0) |
| Full suite, counted from `--junitxml` (`-p no:randomly`) | **4,289 tests, 0 failures, 0 errors, 9 skipped**. pytest exit 0. 4,289 `<testcase>` elements, 12 of them from the new file |
| Added tests that fail with their defect reinstated | **12 of 12** (18 mutation/test pairs, all rc=1) |
| Decorative added tests | **0** |
| Call path from `tbot.app:main` | Traced (section 3) |
| New `raise` / `assert` in `src/` | **none** |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash $957.75, which matches the live `/api/account` to the cent |
| Worktree clean at finish | yes, apart from this notes file (section 6) |

---

## 1. Lint and full suite

- `ruff check src tests scripts`: `All checks passed!`, exit 0.
- `pytest -q -p no:randomly --junitxml=...`, run from the worktree:
  - junit `<testsuite tests="4289" failures="0" errors="0" skipped="9">`
  - 4,289 `<testcase>` elements
  - no element has a `<failure>` or `<error>`
  - the process exited 0
- The author reported 4,289 / 0 / 0 / 9. **Reproduced exactly.**
- The terminal log has no "N passed" line. That is expected: `pyproject.toml` already sets `addopts = "-q"`, and my extra `-q` made it `-qq`. The counts come from the junit file, not from the log.

**An environmental problem, not a code problem.**
- About 28% of the way through, the suite process went into state `T` (stopped by a signal), with 0% CPU.
- At the same moment, pytest processes belonging to other agents on this machine were also in state `T`.
- I sent `SIGCONT` only to my own processes (the pytest process and its parent shell). The suite then ran to completion.
- The junit `time` of 595 s includes that stopped interval.
- The mutation harness was also stopped once, and was resumed the same way.
- Nothing in this diff sends signals.

**Import-path check.**
- A plain `python -c "import tbot"` imports from the MAIN checkout's `src/`, because of the editable install. The first ad-hoc probe I ran showed the old theta for this reason.
- pytest's `pythonpath = ["src", "."]` puts this worktree's `src/` first. The mutation results in section 2 prove that pytest imported the worktree: every edit to the worktree's source changed a test's outcome.
- Every non-pytest probe and the replay were then run with `PYTHONPATH=src`. The replay script asserts that `tbot.__file__` is under this worktree.

## 2. Mutation proof of every added test

**Method:**
1. A harness edits `src/tbot/data/yahoo_chain.py` by exact-string replacement. It asserts that each old string occurs exactly once.
2. It runs only the named test(s).
3. It records the exit code. rc=1 means a test failed; rc=2 would mean collection broke, and none did.
4. It restores the original text in a `finally` block.

After the harness finished:
- The file compared equal to the original.
- `git diff` was empty.
- The 12 new tests plus the 4 existing yahoo-importing test files (141 tests in all) passed.

| # | defect reinstated | named test | result |
|---|---|---|---|
| 32 | `_theta` returns `-bs_price` when `t <= 1 day` (the original code) | `test_a_zero_dte_yahoo_theta_was_the_whole_option_price` | FAILS |
| 32-other | over-fix: the step changed to 0.5 day at every tenor | `test_theta_beyond_one_day_is_unchanged_by_the_zero_dte_fix` | FAILS |
| 33 | original `for epoch in upcoming[1:]`, with no served check, no de-duplication and no front refusal | `test_the_front_expiry_was_skipped_when_yahoos_default_was_not_it` | FAILS |
| 33 | same | `test_an_expiry_yahoo_served_undated_was_fetched_again_and_duplicated` | FAILS |
| 33a | only the served-skip removed (de-duplication kept) | `test_an_expiry_yahoo_served_undated_was_fetched_again_and_duplicated` | FAILS |
| 33a | same | `test_when_yahoos_default_is_the_front_no_extra_request_is_made` | FAILS |
| 33b | the `if i == 0: return None` refusal removed | `test_a_front_expiry_that_failed_to_fetch_returns_no_snapshot` | FAILS |
| 33b-other | over-fix: any missing expiry refuses the whole snapshot | `test_a_later_expiry_that_failed_to_fetch_still_returns_the_rest` | FAILS |
| 34 | nearest five expiries by count (`upcoming[:5]`, with no horizon) | `test_weekly_expiries_past_the_fifth_were_never_fetched_inside_the_45_day_window` | FAILS |
| 34a | the upper `<= horizon` bound removed | same test (its "beyond" assertion) | FAILS |
| 35 | bare `float(row.get("strike") or 0.0)` | `test_one_unparseable_yahoo_strike_lost_the_whole_chain` | FAILS |
| 35 | bare `int(e)` over `expirationDates` | same test | FAILS |
| 35 | bare `float(row.get("impliedVolatility") or 0.0)` | `test_an_infinite_yahoo_iv_produced_nan_greeks_flagged_known` | FAILS |
| 35 | `_finite` with its `math.isfinite` check dropped | `test_an_infinite_yahoo_iv_produced_nan_greeks_flagged_known` | FAILS |
| 35 | same | `test_a_nan_yahoo_spot_passed_the_positive_spot_check` | FAILS |
| 35 | same | `test_one_unparseable_yahoo_strike_lost_the_whole_chain` | FAILS |
| 35-other | over-fix: `iv_known=False` always | `test_a_published_finite_iv_is_still_known_after_the_guard` | FAILS |
| 35 | bare `float(...regularMarketPrice or 0.0)` for spot | `test_a_nan_yahoo_spot_passed_the_positive_spot_check` | FAILS |

**Counts:**
- Guarding: **12 of 12**.
- Decorative: **0**.
- The four "other direction" tests (theta beyond one day, default-is-front, later-expiry failure, finite IV still known) each fail against a plausible over-fix. They guard against the fix degrading legitimate behaviour. That is requirement zero shown in both directions.

## 3. Call path from `tbot.app:main`

1. `main` (app.py:4779) calls `app = build()` (app.py:4923).
2. `build` (app.py:3724) constructs `yahoo = YahooChainClient()` (app.py:3786). This makes no network call.
3. `yahoo_enabled` is read from `CHAIN_SOURCES` (app.py:3788). The spec is at sources.py:1577, with `enabled=_yahoo_allowed()`.
4. `ChainRouter(fetchers=[..., ("yahoo_chain", _yahoo)])` (app.py:4367).
5. `get_chain` (app.py:4450) calls `chain_router.fetch(now)`. `get_chain` is passed as `Engine(fetch_chain=get_chain)` (app.py:4703).
6. The loop runs `app.run_once()` (app.py:4958), then `Application.run_once` (app.py:954), then `self.engine.tick(at)` (app.py:1057).
7. `Engine.tick` calls `self.fetch_chain(now)` (engine.py:891), which reaches `ChainRouter.fetch` (chain_router.py:531).
8. `ChainRouter.fetch` calls `_yahoo(now)` (app.py:4247):
   - When disabled, `_yahoo` raises `SourceNotDue`, and the router catches it (chain_router.py:567).
   - When enabled, it calls `yahoo.fetch(config["symbol"], now=now)` (app.py:4266).
9. `YahooChainClient.fetch` then:
   - calls `parse_yahoo_expiry`, which calls `build_quote`, which calls `_theta` / `_published` / `_finite`;
   - applies the new `max_dte` window, the served-expiry skip, the de-duplication and the front refusal.

Other callers:
- In `src/` and `scripts/`, the only importer of the module is `app.py:111`, which imports `YahooChainClient` only.
- `build_quote`, `parse_yahoo_expiry` and `_theta` have no production caller outside `yahoo_chain.py`. The other hits in `config.py`, `option_book.py` and `chain.py` are comments.
- No caller anywhere passed `n_expiries`, so removing that parameter breaks nothing.

Router safety:
- `ChainRouter.fetch` catches `Exception` per fetcher (chain_router.py:572), so a raise could not escape the cycle anyway.
- The diff adds no `raise`. Every new exception path is suppressed locally: `OverflowError`/`OSError`/`ValueError` around `fromtimestamp`, and `OverflowError` in `_finite`.

Boot and replay:
- `rebuild_portfolio` (storage/trades.py:590) calls nothing in `yahoo_chain`.
- The only work `build()` does with Yahoo is the constructor.
- So the new `return None` cannot reach a boot or replay path.

Live state (read-only):
- `curl :8787/api/health` shows `yahoo_chain` as `status: unknown`, "no content has been read from this source yet".
- The source is switched off on the running bot, so every changed line is latent in production today.

Upstream and downstream:
- **Writer:** `YahooChainClient.fetch`, on the 60 s trading cycle through the router, and only when `TBOT_ALLOW_YAHOO` enables the spec.
- **Reader:** the router's measured-quality choice, `_count_tradeable`, then the engine/proposer. Theta also reaches engine and dashboard consumers.
- **Restart:** nothing persists in this module. There are no yahoo rows to reinterpret.
- **Venue:** none. This is a market-data source.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, opened as `file:...?mode=ro` with `uri=True`, into `<worktree>/.vtmp/data/` using `sqlite3.backup`. The copy was 123,273,216 bytes.
2. **Import check.** The script asserted that `tbot.__file__` is under this worktree's `src/`.
3. **`rebuild_portfolio(copy, capital)`:**
   - Returned normally.
   - The `fill` table had 49 rows.
   - Cash **$957.75** (957.7500342).
   - 14 position entries, **0 with nonzero quantity**.
   - **Result: ok.**
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: true})`:**
   - Run from the worktree, which has no `.env`, so `load_dotenv(".env")` loaded nothing.
   - It **returned an `Application`**.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - It logged `DESK HALTED AT BOOT`. That is the designed guard for a Webull ledger in a process with no venue credentials, and it is pre-existing.
   - `app.close()` returned cleanly.
   - **Result: ok.**
5. **Cross-check.** A read-only `curl :8787/api/account` gave cash `957.7500341999998`, which matches the replay exactly.
6. **Cleanup.** The copy and its data directory (including any mirror queue or parquet written under it) were deleted.

## 5. Non-blocking observations

None of these is a defect in what the diff claims to fix, and all are latent while Yahoo is off.

1. **More requests per fetch.** With the default at the front and weekly expiries, a 45-day window is up to 7 requests per fetch (1 undated plus 6 dated). The old code made 5 (1 plus 4). Yahoo throttles hard; the spec has `min_interval_s=120`. The trade-off is intended by survivor 34, but the cost to request count has not been measured live.
2. **A new `return None` path.** When Yahoo's undated default is not the front expiry and the dated front request fails, `fetch` now returns `None`. The old code returned a chain that silently lacked its front expiry.
   - This matches the docstring's own rule.
   - When the source is enabled, a `None` is recorded as "no data" against `yahoo_chain`, whose spec is `critical=True`.
   - Whether Yahoo ever lists an expiry it then refuses (for example after the close on an expiry day) is unmeasured. robots.txt forbids measuring it.
3. **`max_dte` is not read from config.** The default is 45, matching `config["max_dte"]`'s default, but `app._yahoo` does not pass `config["max_dte"]`. The author disclosed this: `app.py` was outside the group's files.
4. **Out-of-window contracts from the first response are kept.** If Yahoo's undated default serves an expiry beyond the window, its contracts stay in the snapshot, because the first response's quotes are not window-filtered. I probed this with a default of 2026-12-18. This is pre-existing behaviour, not a regression, and no extra request is made for it.
5. **Theta near expiry.**
   - For `t` below 1e-6, `_theta` is now 0.0, because `bs_price` clamps to `MIN_T`. It was about `-bs_price`.
   - At the 1-day boundary it is now continuous: -0.042940 just inside, -0.042946 just outside, for K=370 C.
   - A deep in-the-money put can show a small positive theta. That is Black-Scholes carry, the same convention as `nasdaq_chain.py:620`.

## 6. Cleanup

- Every file I created was deleted:
  - the `.vtmp/` directory: suite log and junit, mutation harness, replay script, stack sample, pytest cache and ledger copy;
  - `__pycache__` directories;
  - `.ruff_cache`.
- The source file was restored and `git diff` is empty.
- Nothing was merged, rebased, pushed or restarted.
- No request was sent to Webull.
- The live bot was only read, through GET `/api/health` and `/api/account`.
