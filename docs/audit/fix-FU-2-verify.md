# FU-2 independent verification, round 2 (design F2.1-F2.4)

- **Verifier:** independent. I did not write this build and did not rely on its report or commit message; every figure below is from my own run.
- **Commit verified:** `598b429` (detached), whose parent is `66cf939`. The FU-2 diff was taken against the merge base with `base_tsla`, `0137184`.
- **Date:** 2026-09-24, about 21:05-21:25 CT (22:05-22:25 ET), market closed.
- **Worktree:** `.claude/worktrees/wf_c6ec4f9e-b26-2`.
- **Where this file lives.** The task asked for these notes at the shared checkout's `docs/audit/fix-FU-2-verify.md`. The worktree-isolation guard refused that write, so the file is at the same relative path inside the worktree. It is the only file left there, uncommitted. Copy it over the round-1 file when merging.
- **Round 1 notes** (verifier of `6978dca`, verdict NOT SAFE, blocking B1 plus N1-N4) are superseded by this file; their findings are re-checked in section 6.

## Verdict: SAFE TO MERGE. No blocking finding is open.

| item | result |
|---|---|
| ruff `check src tests scripts` | clean (rc 0) |
| full suite, counted from junit XML | **5978 tests, 0 failures, 0 errors, 10 skipped**, 268 s |
| added tests proven by mutation | **12 of 12** |
| decorative tests | 0 |
| switch off, behaviour unchanged | yes: spy test plus mutant M10, and the replay's router set |
| path from Webull DATA credentials to any order call | none |
| replay on a ledger copy | **ok**: cash 934.5101, 0 open, copy deleted |
| round-1 B1 and N1-N4 | all cleared, each re-proven by mutation (section 6) |
| blocking findings open | 0 |

---

## 1. Lint and full suite, as run

- `ruff check src tests scripts`: **All checks passed!** (rc 0).
- `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` from the worktree root, at HEAD `598b429`. I counted from the XML, not from a summary line:

| tests | failures | errors | skipped | time |
|---|---|---|---|---|
| 5978 | 0 | 0 | 10 | 267.96 s |

- **The build's claim:** its commit message says 5978 / 0 / 0 / 10. **My run confirms it.**
- **The suite was not paused.** `ps` showed STAT `RN`/`SN` throughout, never `T`. No timing-bound test failed.
- **Import source.** `pyproject.toml` sets `pythonpath = ["src", "."]`, so the suite imports the worktree's own `src`, not the main checkout's editable install. The mutation runs in section 2 prove this: they edited the worktree's `src` and the tests failed.

## 2. Mutation proof: reinstate each defect and confirm the named test fails

**Method.**

- A driver script applied one exact text replacement to each mutant. It asserted that the old text occurs exactly once.
- It ran the named tests through junit, then restored the file byte for byte and asserted the restored bytes equal the original.
- `git status --porcelain` was clean after every mutant.
- Baseline: all 12 added tests passed (12 testcases in the junit, none failing).

| # | defect reinstated | test that must fail | result |
|---|---|---|---|
| M1 | `_prune_warm_cache` ages a stamped row by vendor `quote_time` again (the pre-F2.1 code, with its unstamped fallback) | `test_a_delayed_feed_pruned_the_warm_sweep_on_the_cycle_it_arrived` | **FAIL** |
| M1 | same | `test_a_real_time_feed_changed_behaviour_under_arrival_ageing` | **FAIL** |
| M2 | `_learn_deltas` dates a delta by `ans.quote_time or (...)` again | `test_a_delayed_feed_left_trade_band_contracts_never_asked` | **FAIL** |
| M3a | `_stamped` serves `quoted_at=None` | `test_a_warm_row_was_served_younger_than_its_vendor_stamp` | **FAIL** |
| M4 | `tradeable` / `tradeable_answered` never computed (left at 0) | `test_hot_coverage_counted_selected_not_tradeable` | **FAIL** |
| M5 | `_tradeable_band` gated by `DELTA_CACHE_MAX_AGE_S` (`max_age_s=None` removed) | same | **FAIL** |
| M6 | `tradeable_answered` also counts warm-cache answers | same | **FAIL** |
| M7 | the tradeable band replaced by the selected hot band (`universe.hot`) | same | **FAIL** |
| M8 | `compare_webull_chain.py` reads `os.environ.get("WEBULL_APP_KEY")` | `test_a_script_read_the_legacy_trading_names` | **FAIL** |
| M9 | `webull_preview.py` message names the legacy variables again | `test_the_preview_message_named_the_legacy_trading_variables` | **FAIL** (survived in round 1, see N2) |
| M10 | A1c: `WebullChainBuilder` constructed unconditionally, never inserted | `test_an_unarmed_host_constructed_a_chain_builder_it_never_used` | **FAIL** |
| M10 | same | old `test_an_unarmed_host_built_a_router_that_differs_from_today` | PASS (confirms WB-4 N8: the old test is vacuous) |
| M11 | `LEGACY_TRADING_ENV_NAMES` drops `WEBULL_ENDPOINT` | `test_the_legacy_names_pinned_here_are_the_four_the_broker_refuses` | **FAIL** |
| M12 | `tradeable %d/%d` removed from the per-cycle `log.info` line (B1) | `test_the_tradeable_coverage_figure_was_computed_and_read_by_nobody` | **FAIL** |
| M13 | the initial `tradeable` / `tradeable_answered` values go back to `0` (N1) | `test_a_refused_cycle_reported_zero_tradeable_instead_of_unknown` | **FAIL** |
| M14 | `SCRIPTS_DIR = pathlib.Path("scripts")` (relative again, N3) | `test_the_script_scan_passed_with_nothing_scanned` | **FAIL** |

**Extra N3 check.** I applied M8 and ran `test_webull_scripts_credential_names.py` from `tests/` as the working directory. `test_a_script_read_the_legacy_trading_names` **FAILED** at line 95. The scan no longer passes vacuously from another directory. In round 1 it passed with 0 files scanned from there.

**Result: 12 of 12 added tests are genuine. None is decorative.**

- **M3b not re-run.** M3b is the "served stamped with its arrival time at the assembly site" wrong fix. `_stamped` and its call sites are unchanged since round 1, where the existing `test_webull_chain_builder.py::test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles` caught M3b. I rely on that result.

## 3. Does the build match the design, and is switch-off unchanged?

The design is `DESIGN-followups-2026-09-24.md` §F2.

### F2.1

**Retention by arrival. Matches the design.**

- `_prune_warm_cache` ages every row by `_warm_received_at`. A row with no arrival time counts as infinitely old.
- `_learn_deltas` dates hot answers by `now` and warm answers by their recorded arrival.
- The constants are unchanged: `WARM_MAX_AGE_S = 900`, `DELTA_CACHE_MAX_AGE_S = 600`.

**Honesty by the vendor stamp. Matches the design.**

- `_stamped` is untouched, so a served row carries the vendor `quote_time` and its age is `ingest_ts - quote_time`. That is the vendor delay plus the time held.
- Book age is still computed from hot rows only.

**Downstream consumers of older warm rows.** Round 1 left this unverified; I traced it this time.

- On a delayed feed, warm rows can now reach about 1,800 s by vendor stamp. Every consumer of per-row `quoted_at` reads that age in the conservative direction:
  - `ChainSnapshot.measured_age_s` is the oldest stamp.
  - `quote_age_for` feeds R9's absolute chain-staleness reject.
  - Confidence uses the band's oldest stamp, and the whole book's oldest only when the band is empty.
- So older warm rows can only make a book look older or make R9 reject. They never make anything look fresher.
- Warm rows sit in the wing band (delta 0.007-0.06), outside the hot trading band.

**Real-time behaviour unchanged.** Covered by test. M1 proves that only a row within fetch latency of the 900 s boundary changes, and it changes towards being kept.

**Coverage against the tradeable band.** Computed by `_tradeable_band`, which is ungated by `DELTA_CACHE_MAX_AGE_S` (M5), and now **read**: the builder's per-cycle `log.info` prints `tradeable %d/%d` (M12). A refused cycle leaves it `None`, not `0` (M13).

### F2.2, F2.3, F2.4

**F2.2. Matches the design.**

- `webull_preview.py` names the `_PAPER` variables, now tested (M9).
- `compare_webull_chain.py --use-trading-credentials` goes through `webull_credentials()` (M8).
- There is a correct behaviour change in that probe, already noted in round 1:
  - It now needs `WEBULL_ACCOUNT_ID_PAPER` as well.
  - The endpoint defaults to the sandbox.

**F2.3. Matches the design.** The spy test fails under A1c (M10). The old test does not.

**F2.4. Matches the design.**

- The runbook has a table row and a note.
- `grep -rn TBOT_ALLOW_WEBULL_PAPER src scripts tests` returns **0 hits**.
- No reader was added.

### Files, switch-off, and merge readiness

**Files.** Every change is inside the design's F2 list plus new test files:

- `src/tbot/data/webull_chain.py`
- the two scripts
- `tests/test_webull_chain_wiring.py`
- the runbook

There is no change to `app.py`, `config.py`, `web/` or `conftest.py`.

**Switch OFF means the same behaviour as before.**

- Every F2.1 change lives inside `WebullChainBuilder`.
- Unarmed, `app.build` never constructs one. The spy test proves this with a reader present, and M10 proves the spy test works.
- The replay's `build()` gave router fetchers `['cboe_delayed', 'nasdaq_chain', 'yahoo_chain']`, exactly the unarmed set.
- Neither script is on the bot's path.

**A cycle never raises.**

- The new `_tradeable_band` runs inside `fetch()`.
- `ChainRouter.fetch` wraps every fetcher in `except Exception` (`chain_router.py:747`).
- `_tradeable_band` makes no network call. It uses `market_date` for the Eastern date, as the rules require.

**Across a restart.** `_last_delta`, `_warm_cache` and `_warm_received_at` are in memory only. A restart empties them; it never carries a stale arrival time forward. Only the listing is persisted, and FU-2 did not touch that.

**Trial merge onto the current `base_tsla` (`aee1d6d`).**

- `base_tsla` has since gained CR-1, FU-1 and REST2-1. FU-2's merge base is older (`0137184`).
- `git merge-tree --write-tree base_tsla HEAD` merged cleanly to tree `06fd033`, with no overlapping files.
- I extracted that tree into a scratch directory and ran:
  - the FU-2 tests
  - `test_webull_chain_wiring.py`, `test_webull_chain_builder.py` and `test_webull_chain_safety.py`
  - FU-1's `test_the_suite_could_reach_paid_and_live_services.py`
- Result: **81 tests, 0 failures, 0 errors**. I did not move any ref. The merge step's own full regression is still required.

## 4. Call path from `tbot.app:main`, and whether data credentials can reach an order call

- `main` calls `build`. FU-2 changed nothing in `app.py`.
- In `build`:
  - `measured_quotes` is `quotes_source` or `WebullQuotes.from_env(env)`, the DATA reader on `DataClient`.
  - It is passed only to `WebullChainBuilder` (when armed) and to `measured_quotes.overlays(...)`.
  - It is never passed to a broker.
- `src/tbot/data/` has no import of `webull.trade`, `TradeClient` or `tbot.broker`. The only hits are in docstrings.
- `webull_quotes.py` lazily imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient`.
- `scripts/compare_webull_chain.py` now imports `tbot.broker.webull` at module level.
  - That module imports `TradeClient` only lazily, inside the adapter's client construction (line 1357).
  - The script calls only `webull_credentials()`, a pure env reader, and builds a `WebullQuotes` data reader from the result.
  - The credentials flow from the trading keys into a data reader. Nothing flows from the data keys to the order path.
- The new N2 test calls `webull_preview.main([])`. Before that call it:
  - deletes every `_PAPER` and legacy name, and
  - replaces the module's `load_dotenv` with a no-op.

  So `webull_credentials` returns `None`, and `main` returns `EXIT_NO_CREDENTIALS` before any venue call. Nothing was sent.
- **Conclusion: there is no path from Webull DATA credentials to any order call.** FU-2 introduces none.

## 5. Replay of the live ledger

- **Source.** Opened once, with `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`. Copied with the backup API into `<worktree>/replay_ledger/tbot.sqlite3` (159,367,168 bytes).
- **Environment.** The shell carried no `TBOT_*` or `WEBULL_*` names; the script asserted it. The worktree has no `.env`, and `load_dotenv` reads the relative `.env` only.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** cash **934.5101**, **0** open.
- **`tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`:** ok.
  - The log said "replayed 50 fills from the ledger: cash $934.51, 0 open".
  - The portfolio was cash 934.5101, 0 open.
  - Router fetchers were `['cboe_delayed', 'nasdaq_chain', 'yahoo_chain']`.
  - It logged "DESK HALTED AT BOOT" (a simulator against a venue ledger). This is pre-existing behaviour, unrelated to FU-2, and identical to round 1.
- **Consistency.** The figures match the round-1 and WB-4 verifiers' replays.
- **Verdict: REPLAY OK.**
- **Cleanup.** `rm -rf replay_ledger` was confirmed; `ls` reports "No such file".
- **The live bot was never touched.** I made one read-only GET to `/api/status`. It returned `live: true`, heartbeat about 32 s, market closed.

## 6. Round-1 findings, re-checked

| finding | status | evidence |
|---|---|---|
| **B1** (blocking): the tradeable figure had no reader | **cleared** | The per-cycle log line prints `tradeable %d/%d` from `last_cycle_stats`. The caplog test fails under M12. |
| N1: unknown shown as zero on a refused cycle | **cleared** | Initial values are `None`. The test fails under M13. The log line runs only after the figure is computed, so `%d` never sees `None`. |
| N2: the preview message was untested | **cleared** | The new test fails under M9. |
| N3: the scan passed vacuously outside the repo root | **cleared** | Anchored on `__file__`, with a non-empty assertion. The test fails under M14, and the M8 run from `tests/` fails. |
| N4: wrong reachability prose | **cleared** | The docstring now states that `_learn_deltas` over the warm cache re-inserts 600-900 s-old deltas, which `_tradeable_band` reads ungated. That matches the code order (`_prune_memory`, then `_learn_deltas(warm)`, then `_tradeable_band`). |

## 7. Non-blocking observations (none gates the merge)

- **O1. The only reader is a log line.** It satisfies the round-2 requirement. `scripts/measure_webull_chain.py` and the dashboard still do not show `tradeable`. Those files are outside FU-2's list, so this is a candidate follow-up.
- **O2. A module-name leak between tests.** `_load_preview()` registers `webull_preview_credential_names` in `sys.modules` and never removes it. This matches the existing convention in `test_webull_preview_certifies_only_what_it_measured.py` and is harmless.
- **O3. A misleading commit-message phrase.** The build's commit says it "merged ... onto base_tsla via `git merge --no-ff`". The branch's merge base with the current `base_tsla` is `0137184`, not `aee1d6d`. The trial merge in section 3 is clean, but the merge step must still run its full regression on the merged tree.

## Not verified

- **The live effect of F2.1.** I did not measure it on a delayed feed with the chain armed: the WB-2 figures of GEX 43% off, the flip $7.38 off and "11 of 350". The market was closed, the chain is not armed on this host, and arming it is forbidden here. The fix is verified by unit scenarios and mutation only.
