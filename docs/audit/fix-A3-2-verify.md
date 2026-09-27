# Independent verification: fix group A3-2

- **Commit verified:** `ffb5da307d6f5a7d171b922e721c8d7ff2c0dd1d`, checked out detached in a separate worktree.
- **Commits on top of the fork point `617604c`:**
  - `deaa04e` Fix A3-2
  - `ffb5da3` A3-2 review
- **Claims:** fixes for survivors 14, 15, 16, 17, 19 and 20 in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
- **Method:** I did not read the author's report. Everything below comes from runs I did myself.
- **Where this file is:** the worktree is isolated from the main checkout, so this notes file is at `.claude/worktrees/wf_23c05409-b7f-36/docs/audit/fix-A3-2-verify.md` and not at the main checkout's `docs/audit/`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` (fix commit) | All checks passed, exit 0 |
| Full suite, fix commit (junit) | tests=3976, failures=0, errors=0, skipped=9. The junit root and a count of `<testcase>` elements agree. Exit 0 |
| Full suite, current `base_tsla` (`e2471d5`) with this fix applied (junit) | tests=4098, failures=0, errors=0, skipped=9. Exit 0. ruff clean |
| Added tests fail with their defect reinstated | 41 of 41 cases (18 functions) fail under at least one mutation. **0 decorative** |
| Named regression tests fail with the whole pre-fix `webull.py` reinstated | 34 of 41 fail. The other 7 are other-direction or pin cases, and each fails under its own over-enforcing mutation |
| Call path from `tbot.app:main` | traced, every changed site is reachable (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok**, on both the fix commit and base+fix, in both venue modes |
| New `raise` statements | 1, in `WebullBroker.__init__`. Every caller was traced (section 3a) |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python` 3.12.
- **Import path:** pytest's `pythonpath = ["src", "."]` puts this worktree's `src` first.
  - Outside pytest, the venv resolves `tbot` to the MAIN checkout.
  - So the replay harness sets `PYTHONPATH=src` and asserts that `tbot.__file__` is inside the worktree.
- **Command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`.
  - The counts above come from the junit XML, not from the summary line.
- **Scratchpad incident:** the shared session scratchpad lost my first run's log while that run was still going (another workflow agent writes to the same directory).
  - I killed that run and reran it with its outputs inside this worktree.
  - The numbers above come from the clean rerun.
- **Merged-state run:**
  - `base_tsla` advanced to `e2471d5` during this run. That includes M2-2, which also edits `src/tbot/broker/webull.py`.
  - The fix diff `617604c..ffb5da3`, saved as a patch, applies cleanly (`git apply --check`) onto `e2471d5`.
  - Full suite on that tree: 4098 / 0 / 0 / 9 skipped. ruff clean.
  - I did not merge or commit anything. The tree was restored to `ffb5da3` afterwards.

## 2. Mutation testing

**Method**

- Copy `src`, `tests` and `pyproject.toml` into a sandbox.
- Apply one mutation to the sandbox `webull.py`.
- Run the six added test files with junit and list every failing case.
- Restore the file byte for byte. The driver asserted the restore after every run.

**Results**

| mutation | failing cases (of 41) |
|---|---|
| control | 0 |
| M0: whole pre-fix `webull.py` from `617604c` | 34 |
| M1a: endpoint allowlist check removed (#17) | 4: `test_a_file_could_point_the_paper_adapter_at_a_real_market[api.webull.com / https://api.webull.com / evil.example.com]`, `..._registry_adapter_...` |
| M1b: allowlist emptied (over-enforce, requirement zero) | 32, including all 3 `test_the_paper_host_the_live_bot_uses_still_builds[...]` |
| M1c: constructor `.strip().lower()` removed | 0 (see note a) |
| M2: `or` before `strip` reinstated (blank endpoint) | 1: `test_a_blank_endpoint_line_became_an_empty_host` |
| M3a: full #14 defect (epoch guard, fee-date check and `_poll` broad except all removed) | 19: every `..._escaped_submit_and_the_retry_placed_again[*]` (7), every `..._stopped_reconcile[*]` (7), `readable[*]` (3), `poll_could_not_read`, `unholdable` |
| M3b: only the `_poll` `except Exception` removed | 1: `test_a_poll_that_could_not_read_the_row_raised_through_submits_finally` |
| M3c: only the `_filled_at` epoch guards removed | 9 |
| M3d: only the fee-date check removed | 3 (`stopped_reconcile[0001-...]`, `[2025-01-01T02:00...]`, `unholdable`) |
| M3e: only `isfinite / <= 0` removed, `try` kept | 0 (see note b) |
| M3f: over-enforce, every fill time becomes the fallback | 4: all `readable_venue_fill_time_is_still_the_venues_own[*]` and `retried_lost_order_keeps_the_venues_own_fill_time` |
| M4a: place-failure warning removed (#15) | 2 |
| M4b: warning on every terminal order | 1: `test_a_place_that_did_not_raise_says_nothing_about_a_failure` |
| M5a: retry ts override removed (#16) | 3 |
| M5b: over-reach, every placement dated by the register | 1: `test_a_first_placement_is_still_dated_by_its_own_intent` |
| M6a: entry-path strike `:g` reinstated (#19) | 2 (`1037.125`, `1233.333`) |
| M6b: standing-sell strike `:g` reinstated (#19) | 2 (same) |
| M6c: strike as `.3f` (breaks accepted shapes) | 4 (`360`, `2.5`, `12.5`, `0.5`) |
| M6d: strike as `str(float)` | 1 (`360`) |
| M7a: orphan `_HEALTH_DETAIL_CHARS` docstring reinstated (#20) | 2 |
| M7b: "Three gaps" reinstated | 1 |
| M7c: "No order has ever been placed" reinstated | 1 |

**Outcome**

- **Genuine guards:** 41 of 41 cases, 18 of 18 functions.
- **Decorative: 0.**
- **Requirement zero is guarded in both directions:**
  - The live paper host still builds (M1b).
  - A readable venue fill time stays the venue's own (M3f).
  - A clean place does not warn (M4b).
  - A first placement keeps its own stamp (M5b).
  - The strike shapes the venue has accepted are pinned (M6c and M6d).

**Notes on the two surviving mutations.** Neither exposes a decorative test. Both are redundant code, recorded here for the reviewer.

- **(a) M1c.** `webull_credentials` already strips, so the constructor's normalisation is redundant for every value that reaches it from `src`.
  - Its `.lower()` also admits an upper-case `API.SANDBOX.WEBULL.COM`, and no test pins that.
  - The only effect is to accept a paper host, never a non-paper one.
- **(b) M3e.** The `try/except (ValueError, OverflowError, OSError)` around `fromtimestamp`, together with the fee-date check, already routes `0`, `-1`, `nan` and `inf` to the fallback.
  - The `isfinite / <= 0` line is belt-and-braces.

## 3. Call path from `tbot.app:main`

**Boot and construction**

- `main` → `build()`:
  - `rebuild_portfolio(conn, capital)` at app.py:4659.
  - `Engine(broker=... or _live_broker(os.environ, armed=_WEBULL_ARMED_AT_START, ...) or _desk_broker(...))` at app.py:4685.
- `_live_broker` → `webull_credentials(env)`, which carries the blank-endpoint fix, → `WebullBroker(**creds, ...)`, which carries the paper-host allowlist (#17).

**Every cycle: reconcile**

- `Engine.tick` → `self.broker.reconcile()` at engine.py:1018.
- From there, `_settle_one`, `_describe_foreign` and `_read_response` → `_placed_from_row` → `_filled_at`, which carries the #14 guards.

**Every cycle: entries and exits**

- `Engine.tick` → `self.broker.submit(intent, key)` at engine.py:1358 (entries) and 2200 (exits).
- Inside `submit`:
  - the retry of an unsettled coid dates the order by the register's context (#16);
  - `_order_payload` → `_leg_payload` → `_resolve_contract` sends `_strike_text` (#19);
  - the poll loop → `_poll`, with the broad except (#14);
  - a terminal order after a failed place now logs a warning (#15).

**Standing sell**

- `Engine` → `broker.protect()` at engine.py:2876 → `_protective_contract` → `_strike_text` (#19).

**Docstrings (#20)**

- These are documentation only.

### 3a. The one new raise, every caller traced

`WebullBroker.__init__` now raises `BrokerError` for a host outside `PAPER_ENDPOINTS`. Its callers:

- **`app._live_broker`** (app.py:280): wrapped in `except Exception` → log → `None` → `_desk_broker`. Boot does not raise.
- **`registry._webull_sandbox`** (registry.py:136): wrapped in `except Exception` → `None`.
- **`scripts/webull_preview.py:630`**: uncaught.
  - This is an operator CLI.
  - It raises before any request is sent, so it refuses rather than sending.
  - It is not a boot, cycle or replay path.
- **Replay:** `rebuild_portfolio` and the ledger replay never construct a broker.

**Requirement zero, checked read-only**

- The live `.env` holds exactly `WEBULL_ENDPOINT=api.sandbox.webull.com`. I read only that key.
- The live log's two most recent `LIVE VENUE ARMED` lines name that host.
- The armed-mode replay below shows `build()` constructing `WebullBroker` on it with this code.

**No new raise on the cycle paths.** Every other change converts a raise into a fallback (`_filled_at`, `_poll`) or adds a log line.

### 3b. Upstream and downstream

**Endpoint**

- **Writer:** the `.env` / host environment, read once in `build()`.
- **Reader:** the adapter's `_api()`, visible in the `LIVE VENUE ARMED` log line.
- **Restart:** it is re-read at every boot.
- **Venue:** Webull only.

**Fill time**

- **Writer:** the venue row. It is read on every submit poll and every reconcile.
- **Reader:** `Fill.filled_at` → `schedule_for(market_date(...))` and the trade row.
- **Restart:** a fill that was booked is replayed from the ledger, and this code does not run again for it.

**Retry stamp**

- **Writer:** `_remember_unsettled`, the only writer to `_unsettled`. It always writes a context with `submitted_at=ts`.
- **Reader:** the `submit` retry, and `_settle_one` on reconcile.
- **Restart:** the register is in-memory and empty after a restart, so this path is reached only within one process.

**Strike string**

- **Writer:** the OCC symbol. The value is computed per order.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once**, using the sqlite backup API, into `<worktree>/replay_data/` (120,549,376 bytes).
- `TBOT_DATA_DIR` pointed at the copy, and I asserted that `sqlite_path` resolved there.
- The cwd was the worktree, which has no `.env`. `load_dotenv` reads a cwd-relative `.env`.
- `socket.connect` and `create_connection` were blocked.

**Runs**

- **Disarmed** (`_WEBULL_ARMED_AT_START=False`, no credentials):
  - `rebuild_portfolio`: OK. Cash 957.75, 0 open.
  - `build()`: OK. It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - The engine broker is `StrandedBookBroker`. The expected pre-existing errors appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT", because the venue is disarmed.
- **Armed** (`_WEBULL_ARMED_AT_START=True`, FAKE credentials, `WEBULL_ENDPOINT=api.sandbox.webull.com`, sockets blocked):
  - `rebuild_portfolio`: OK. Cash 957.75.
  - `build()`: OK. It logged `LIVE VENUE ARMED ... api.sandbox.webull.com`, and the engine broker is `WebullBroker` on that host.
  - This is the boot path of the new raise, exercised on production data. The allowlist admits the live configuration.
- **Both modes repeated on base_tsla `e2471d5` plus this fix:** identical results.

**Matches the live bot.** Read-only `curl /api/account` returned cash 957.7500341999998, which agrees with the replay to the cent.

**Cleanup**

- The copy was **deleted**.
- `~/.trading-bot` shows only the live bot's own cycle writes. `trials.json` there is still at 02:14; the replay's own went into the copy.

## 5. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured. `.env` and the plists were read, not edited.
- No branch was moved, merged, rebased or pushed. HEAD is left detached at `ffb5da3`.
- Everything I created was deleted: the ledger copy, the sandbox copy, the mutation driver, the patch, the junit/log files, `.ruff_cache` and `__pycache__`.
  - Afterwards, `git status --porcelain --ignored` in the worktree shows only this notes file.
