# fix-EX-E round 4: independent verification (G-E bars and WB-4 N1)

- **Verifier and time.** Independent verifier, 2026-09-24, 23:30 ET.
- **Commit under test.** `d747169c1f517295eb4affd50a154b0ac1e99996`, checked out detached in worktree `wf_e07f7f9c-037-2`.
- **Parents.** The commit's parent is `07b50c2`, which merges round 3 (`3c5b007`) onto `b0f484b`.
- **Base.** `base_tsla` has since moved to `2c4384c` (DEF-5, which also brought G-A `exits.py`). `git merge-tree --write-tree base_tsla HEAD` merges clean, to tree `3c54dbe`: the two sides touch disjoint files.
- **The diff against the fork point (4 files).**
  - `src/tbot/data/webull_quotes.py`: +430/-7.
  - `tests/test_webull_quotes_stock_bars.py`: 15 tests.
  - `tests/test_webull_quotes_off_spellings.py`: 4 tests.
  - `tests/fixtures/webull_stock_bars_1m_recorded_2026-09-24.json`.
- This file supersedes the round-3 notes at the same path.

## Verdict: SAFE TO MERGE. 0 blocking findings.

- **Round-4 list.** Every item in `fix-EX-E-round4-required.md` is cleared, and I watched each fail with its defect reinstated: B1, N1, N2a, N2b, N3, N4 and N5.
- **Time of day.** The round-3 B1 survivor is now killed at the real clock (23:30 ET) and with the clock pinned to 11:00 ET and to 22:36 ET.
- **Mutation proof.** All 19 added tests are genuine. I ran 29 mutants in 33 runs, and every run was killed.
- **Open issues.** Two non-blocking findings are below (V1, V2). Neither can touch the live bot, because `stock_bars` still has no caller.

| check | result |
|---|---|
| `ruff check src tests scripts` at the commit | **clean**, rc 0 |
| Full suite at the commit, counted from `--junitxml` `<testcase>` elements | **6,074 tests, 0 failures, 0 errors, 10 skipped** (251 s). All 19 EX-E tests are in the XML |
| Merge with current `base_tsla` (tree `3c54dbe`) | ruff **clean**. Full suite **NOT COMPLETED**: stopped at 31% when the report was required, with 0 F/E in that part (2 xfail). Not claimed as a result |
| The 19 added tests, unmutated, at 3 clocks (real 23:30 ET, pinned 11:00 ET, pinned 22:36 ET) | 19/19 pass at each |
| Mutation proof | **19 genuine, 0 decorative**. 29 mutants over 33 runs: **33 killed, 0 survived** |
| Design match (§3.1, §7 G-E) | matches. The one deviation, a separate bars breaker, was ordered by the round-4 list (N5) |
| Switch OFF means unchanged | yes. `stock_bars` has **no caller** in `src` or `scripts`. `armed_for` changes meaning only for `0`/`false`/`off`/`no` |
| Webull DATA credentials to any order call | **no path** (§4) |
| Ledger replay on one `mode=ro` copy | **ok**. `rebuild_portfolio` cash 934.5101, 0 open; `build()` ok, cash 934.5101, 0 open; live `/api/account` 934.5100552. **Matches to the cent.** Copy deleted |
| Blocking findings | **0** |

## 1. Lint and suite (step 1)

- **Interpreter.** Python 3.12 from the repo `.venv`. Pytest's `pythonpath = ["src", "."]` resolves `tbot` to the tree under test. The mutation kills in a separate exported copy confirm that mechanism.
- **Ruff.** `ruff check src tests scripts` printed "All checks passed!" and returned rc 0.
- **Suite at the commit.** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=…` ran from 22:27:39 to 22:31:53 CT and exited 0.
  - The XML has **6,074** `<testcase>` elements: 0 `<failure>`, 0 `<error>`, 10 `<skipped>`.
  - That equals the author's claimed count, which I did not take on trust.
- **Merged tree (`3c54dbe`), exported with `git archive`.**
  - `ruff check --no-cache` is clean.
  - The full suite was **still running (31%) when the orchestrator required the report**. It had 0 failures and 0 errors up to that point.
  - It is recorded as not completed. The per-group merge gate (a full suite between merges) must still run it.
- **Paused processes.** I resumed nothing.

## 2. Mutation proof (step 2)

- **Method.**
  - I exported the commit's tree into the scratchpad.
  - For each mutant I reinstated the defect textually in `webull_quotes.py`, asserting that the target text occurred exactly once. Then I ran the named test alone and restored the file.
  - Each result was a test-level `FAILED`, not a collection error.
  - The file was byte-identical to the original afterwards.
- **Clock pinning.** The pinned runs use `freezegun.freeze_time(…, tick=True)` around `pytest.main`. pandas and pyarrow are imported first, because importing them under freezegun crashes the interpreter.

| mutant (the defect reinstated) | test | result |
|---|---|---|
| M1 `closed_only` dropped | `test_a_forming_minute_bar_was_served_as_closed` | KILLED |
| M1 same | `test_the_last_bar_of_the_session_was_stamped_at_its_close` | KILLED |
| **M2 unreadable ts stamped `now()`, real clock 23:30 ET** (the round-3 survivor) | `test_the_bar_feed_went_quiet_and_the_trend_kept_voting` | **KILLED** |
| **M2 same, pinned 11:00 ET** | same | **KILLED** |
| **M2 same, pinned 22:36 ET** | same | **KILLED** |
| M3 `volume or 0.0` | `test_a_missing_bar_volume_was_read_as_zero_shares_traded` | KILLED |
| M4 single-symbol `get_history_bar` | `test_the_single_symbol_bar_path_404_was_read_as_no_bars` | KILLED |
| M5a/b/c/d (`result` group key, `result` list key, ISO parse, oldest-first sort) | `test_the_published_batch_bar_shape_was_read_as_no_bars` | KILLED ×4 |
| M6 empty series handed on | `test_an_empty_bar_response_read_as_fresh` | KILLED |
| M7 `open_/high/low or close` | `test_a_missing_high_was_invented_from_the_close` | KILLED |
| M7 same | `test_a_real_zero_open_was_not_read_as_missing` | KILLED |
| M8 stamp read as bar CLOSE (−60 s) | `test_the_last_bar_of_the_session_was_stamped_at_its_close` | KILLED |
| M9a/b session filter removed / tag ignored | `test_a_pre_market_bar_voted_in_the_trend` | KILLED ×2 |
| M9c untagged fallback removed | pre-market test | KILLED |
| M9c same | holiday test | KILLED |
| **N1** lone group taken whatever its symbol | `test_another_symbols_bars_were_read_as_this_symbols` | KILLED |
| **N1'** the round-3 `group = top[0]` line reinstated | same | KILLED |
| **N2a** ISO `except OverflowError` removed | `test_an_overflowing_timestamp_escaped_the_bar_reader` | KILLED |
| **N3 / N3a / N3b** every finiteness check / the close check only / the o/h/l check only removed | `test_a_nan_close_became_a_fresh_bar` | KILLED ×3 |
| **N4** fallback back to the clock-only `bar.is_regular_session` | `test_an_untagged_bar_on_a_holiday_was_kept_as_regular_session` | KILLED |
| **N5** `stock_bars` back on the shared breaker (open/failure/success) | `test_a_bar_rate_limit_silenced_the_option_chain` | KILLED |
| M10a/b old `armed_for` chain / quotes line | off-spelling chain / quotes tests | KILLED ×2 |
| M10c case-sensitive | both off-spelling tests | KILLED ×2 |
| M10d `"1"` no longer arms | `test_an_on_spelling_still_arms_the_chain_switch` | KILLED |
| M10e whitespace arms | `test_absence_and_whitespace_still_do_not_arm` | KILLED |

- **Genuine: 19 of 19.** Every test is killed by at least one mutant of the defect it is named after. The two over-correction guards pass on the pre-fix code by design, and each is killed by its own over-correction mutant.
- **Time of day (round-4 item 1).**
  - Both files, unmutated, pass 19/19 at the real clock, pinned at 11:00 ET, and pinned at 22:36 ET.
  - Every row `stock_bars` sees in these tests is tagged `RTH` or carries a fixed historical stamp.
  - Every `now` is passed explicitly.

## 3. Design match, and requirement zero (step 3)

**`stock_bars` against design §3.1 and §7 G-E.**

- **Request.** It calls `get_batch_history_bar([symbol], "US_STOCK", "M1", count=str(count))`: the multi-symbol path (F12), one request, no sleep. The shared `ApiClient` carries the timeouts and the pinned `auto_retry=False`.
- **What it returns.** Closed bars only, regular session only, oldest first. It returns `None`, never an empty series.
- **Named tests.** All three tests the design names for G-E are present and genuine.
- **The one deviation, ordered by the round-4 list (N5).**
  - §3.1 says "the reader's breaker". The commit gives bars its own breaker on the same reader, with the same threshold (3), the same 429 fast path and the same 900 s cooldown.
  - This host therefore has two breakers, one per endpoint. Each is still bounded, at most 3 timed-out calls before it opens, so CLAUDE.md §6's intent holds.
  - Recorded so G-F knows.
- **Round-4 items, read against the code.**

  | item | what I found |
  |---|---|
  | N1 | The lone group is taken only when its `symbol` is absent or blank |
  | N2a | The ISO path catches `OverflowError` |
  | N2b | The docstring states that a naive `now` raises `ValueError` |
  | N3 | A non-finite OHLC drops the bar |
  | N4 | The fallback uses `market_calendar.session_for`: 2026-07-03 dropped, 07-02 kept |

**Switch OFF.**

- **`stock_bars`.** A grep finds no caller in `src` or `scripts`, so nothing on the trading path changes. G-F owns the wiring and `exit_trend_mode` (default `off`).
- **`armed_for`.**
  - Absent, blank, whitespace and `"1"` read exactly as before. That is mutation-proven.
  - Only `0`/`false`/`off`/`no` (trimmed, any case) change meaning, from armed to disarmed.
  - The readers are unchanged: `from_env`, `app.py:2420` and `app.py:5082`.
- **Not re-verified this round.** A narrow grep of the host `.env` for the two switch names was **refused by the permission system**, so I did not read `.env`.
  - The round-3 verifier measured `TBOT_WEBULL_QUOTES=1` and no `TBOT_WEBULL_CHAIN`. Neither is an off spelling.
  - The operator should confirm that neither switch is written as an off spelling on this host. If one is, a restart would disarm that feed, which is the fix working, but it would still be a change.

## 4. Call path: Webull DATA credentials versus orders (step 4)

- **The path from the entry point:**
  - `tbot.app:main` (`app.py:5621`) → `build()` (`app.py:4312`);
  - → `WebullQuotes.from_env(env)` (`app.py:5070`, which reads `WEBULL_DATA_APP_KEY`/`SECRET`);
  - → `_build_data_client()`, which imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient`;
  - → `_market_client()` → `DataClient.market_data`.
- **What the new code calls and imports.**
  - The only new SDK call is `market_data.get_batch_history_bar`, a read. I checked its signature in site-packages.
  - The new imports are `tbot.data.bars` and `tbot.market_calendar`. Neither imports `webull.trade`, `TradeClient` or any broker module.
- **Structural guards.** These pass in the 6,074-test run:
  - `test_the_quotes_reader_defines_no_way_to_place_an_order`
  - `test_the_quotes_reader_holds_no_account_for_an_order_to_reach`
  - `test_the_data_keys_could_ever_reach_the_trading_venue`
- **No path exists** from the DATA keys to any order call. I placed, cancelled, amended and previewed nothing, and made no Webull call.

## 5. Ledger replay (step 5): **ok**

- **The copy.** `~/.trading-bot/tbot.sqlite3` was opened once, as `file:…?mode=ro`, and copied with the sqlite backup API (161,173,504 bytes) into `<worktree>/.vx/replay_ledger/`.
- **Isolation.**
  - The run was made from the worktree cwd, which has no `.env`. `load_dotenv` (`storage/postgres.py:503`) is cwd-relative.
  - The script asserted that no `TBOT_*`, `WEBULL_*`, `SUPABASE_*`, `ALPACA_*` or `HOOD_*` variable was set.
  - It also asserted `tbot.__file__` under the worktree's `src`.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** cash **934.5101**, 0 open.
- **`build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`:** **ok**, cash 934.5101, 0 open ("replayed 50 fills from the ledger: cash $934.51, 0 open").
- **Known boot errors.** Only the two known ERROR lines appeared: 3 cross-venue simulator fills skipped, and the desk halted at boot with no venue armed. Neither raised.
- **Live comparison.** `/api/account` (read-only GET) reports cash 934.5100552. **Matches to the cent.**
- **Cleanup.** The copy directory was deleted, together with the `lessons.json`, `trials.json` and `mirror_queue.db` that `build()` wrote.

## 6. Findings

### BLOCKING

None.

### Non-blocking (fix before G-F wires `stock_bars`)

**V1. "Never raises" still has three holes, all on implausible vendor timestamps.**

- **Scope.** A fuzz of 21 malformed bodies against the tree under test found 3 that escape as exceptions. The other 18 returned `None` or a series.
- **The three raising cases:**

  | vendor row | exception | where |
  |---|---|---|
  | tagged `RTH`, `time: "9999-12-31T23:59:00.000+0000"` | `OverflowError` | `BarSeries.closed_only` (`bars.py:204`) ← `stock_bars:1471` |
  | untagged, `time: "1500-01-02T15:00:00.000+0000"` | `ValueError` (nonexistent DST time, pandas_market_calendars) | `session_for` ← `_in_regular_session_by_calendar` (`webull_quotes.py:872`) |
  | untagged, `timestamp: -62135596800000` | `OverflowError` | `ts.astimezone(ET)` at `webull_quotes.py:872` |

- **Which of these round 4 introduced.** The second case is new in round 4, through N4. The other two existed in round 3.
- **Not a money bug.**
  - `stock_bars` has no caller.
  - The recorded vendor shape carries 2026 ISO stamps tagged `RTH`.
  - A failing stage is recorded rather than raised.
- **Fix.**
  - Wrap the per-row session check and `closed_only` in `try/except (OverflowError, ValueError)` and treat the input as unreadable. Or drop any bar whose stamp is not within a sane window of `now`.
  - Either way, G-F must call `stock_bars` inside the stage guard.

**V2. A non-finite `volume` is kept.** A row with `volume: "inf"` becomes a bar with `inf` volume (measured). N3 covers OHLC only. The trend rules use closes only, so this is harmless today. It should read `nan`, for consistency with N3.

**V3 (cosmetic, carried over).** The fixture is described as "byte-for-byte" but has one extra trailing newline.

## 7. Hygiene

- The live bot was not restarted, stopped or reconfigured. The only contact was read-only GETs to `/api/account` and `/api/freshness`.
- No Webull call was made, and no process was resumed.
- `.env` was not read and was not edited. No plist was touched.
- **Deleted:**
  - the ledger copy and everything `build()` wrote beside it;
  - the scratchpad mutation copy, the merged-tree copy, the scripts and the XMLs;
  - the worktree's `__pycache__` and `.ruff_cache` directories.
- **Location.** The harness refused a write to the main checkout (`<repo>/docs/audit/fix-EX-E-verify.md`) because this agent is worktree-isolated.
  - These notes are in this worktree at `docs/audit/fix-EX-E-verify.md`, untracked and not committed.
  - The orchestrator should copy the file over the round-3 notes in the main checkout.
