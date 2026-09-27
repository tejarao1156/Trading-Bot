# fix-REST3-1: independent verification

- Verifier: independent. I did not write this fix.
- Commit verified: `61c107a3973e01213b5ad19cad765a0d54ec910a`. It sits on top of `966ec38`, and its parent is `bea9100`. That is older than `base_tsla` (`0063104`), so the branch has to be merged or rebased before it lands.
- Worktree: `.claude/worktrees/wf_06f5cc81-c86-32`. I ran every check detached at that commit, then went back to the worktree's own branch only to commit this file.
- Survivors it claims to fix (from `BLIND-RUN-REST3.json`): 1 (A33), 13 (app-1#16), 14 (app-3#14), 55 (ops-time-config#12), 78 (api-2#22), 79 (llm-agents#3), 83 (critic#2), 84 (critic#3), 85 (critic#4), 90 (prior-only#8), 93 (prior-only#16).
- Files changed: `src/tbot/app.py`, `src/tbot/data/bars.py`, `src/tbot/ops/instance_lock.py`, `src/tbot/ops/notify.py` (new), `src/tbot/web/api.py`, `tests/test_rest3_app_wiring.py` (new, 27 tests).

## Verdict: **NOT SAFE TO MERGE** (2 blocking items open)

The suite is green, ruff is clean and the ledger replay works. The merge is still blocked for two reasons:

- **B1.** The fix adds a network call inside the trading loop that repeats every cycle while it fails. It is the same failure this fix group solved for stockanalysis.com under critic#3.
- **B2.** For 3 of the 11 survivors (app-3#14, critic#3's app.py leg, critic#4), the only regression test still passes when the defect is put back where it was. The same is true of two more wiring sites (llm-agents#3's call site and prior-only#16's `build()` wiring). I put back all of these call-site wirings at once and the full suite still passed, 5,945 of 5,945.

---

## 1. Ruff and the full suite (run, not read)

- `ruff check src tests scripts`: **All checks passed** (rc=0).
- Full suite, in the foreground, `-p no:randomly`, counted from `--junitxml`:
  **tests=5945, failures=0, errors=0, skipped=10**. It ran from 01:05:00 to 01:09:21 CDT.
- New file alone: 27 tests, 0 failures.
- `pytest` imports the worktree's `src` through `pythonpath = ["src", "."]`. I confirmed this: the junit output contains the 27 new test cases, and those only exist in this worktree. The venv's editable install points at the main checkout, so a bare `python -c` would import the wrong code. Every ad-hoc probe below set `PYTHONPATH=src:.` and printed `tbot.app.__file__` to confirm it had the worktree copy.

## 2. Mutation testing of every added test

Method: for each test, apply one textual mutation that puts the defect back (or, for a test that checks the other direction, one that over-corrects). Then run the named test, collect junit output, and restore the file byte for byte. After all runs, `git status --porcelain` for the worktree was empty.

| # | test | mutation | result | class |
|---|------|----------|--------|-------|
| 1 | test_a_settings_table_exit_rule_never_reached_the_engine | drop `exit_rules=exit_rules` from `Engine(...)` | FAIL | guards |
| 2 | test_dashboard_exit_rules_had_no_writer | drop `dashboard.exit_rules = engine.exit_rules` | FAIL | guards |
| 3 | test_the_disarmed_guard_kept_describing_the_boot_time_book_after_it_changed | `current = disarmed` (boot snapshot) | FAIL | guards |
| 4 | test_daily_closes_served_with_no_staleness_bound | **put back the call site**: `dashboard.daily_closes = bar_cache["daily"]` | **pass** | **decorative for the defect** (fails only if the new helper itself is broken) |
| 5 | test_the_instance_lock_ignored_an_explicit_sqlite_path | `main()` locks `load_config()["data_dir"]` | FAIL | guards |
| 6 | test_the_lock_directory_matches_the_default_sqlite_path_unchanged | other direction: over-correct `lock_dir_for` to return the file, not its directory | FAIL (passes with the original defect, by design) | guards (requirement zero) |
| 7 | test_data_dir_owner_reads_the_same_directory_the_lock_writer_locks | `_data_dir_owner` peeks `data_dir` | FAIL | guards |
| 8 | test_the_router_kept_a_boot_time_copy_of_the_model_catalogue | drop `router.models = list(catalog.models)` | FAIL | guards (the call site is not guarded, see B2) |
| 9 | test_refresh_agent_catalog_is_a_no_op_with_no_panel_fields | drop the None guard | FAIL | guards |
| 10 | test_the_trading_loop_started_before_the_port_bind_was_checked | disable the preflight | FAIL | guards |
| 11 | test_port_free_reports_a_held_port_as_not_free | `_port_free` always True | FAIL | guards |
| 12 | test_port_free_does_not_report_a_time_wait_port_as_held | drop `SO_REUSEADDR` from the probe | FAIL | guards |
| 13 | test_a_failing_daily_close_fetch_was_retried_every_cycle | **put back the old call-site check** (`daily_at is None or >3600s`) | **pass** | **decorative for the defect** (fails only on the helper mutation) |
| 14 | test_intraday_bar_client_paid_full_timeout_every_cycle_with_no_breaker | remove the intraday `blocked()` check | FAIL | guards |
| 15 | test_daily_bar_client_paid_full_timeout_every_cycle_with_no_breaker | remove the daily `blocked()` check | FAIL | guards |
| 16 | test_intraday_breaker_does_not_block_a_recovering_host_below_threshold | other direction: breaker trips at N-1 | FAIL | guards (requirement zero) |
| 17 | test_quote_already_had_a_breaker_before_this_fix_group | quote breaker never opens (`if False and ...`) | **pass** | **decorative** (asserts `hasattr` only) |
| 18 | test_a_frozen_chain_snapshot_stamped_its_spot_against_the_current_clock | **put back the call site**: `spot = last_snapshot.spot` | **pass** | **decorative for the defect** (fails only on the helper mutation) |
| 19 | test_the_ordinary_cboe_delay_still_reaches_the_learning_trail | other direction: `SPOT_FREEZE_LIMIT_S = 600` | FAIL | guards (requirement zero) |
| 20 | test_a_restarted_process_left_no_trace_on_the_resilience_panel | remove the appended `Restart`; also the opposite, always append | FAIL / FAIL | guards |
| 21 | test_notify_with_no_webhook_configured_touches_no_network | drop the `enabled` check | FAIL | guards |
| 22 | test_notify_sends_once_then_throttles_the_same_message | no throttle; also a global throttle in place of per-message | FAIL / FAIL | guards |
| 23 | test_a_failing_notification_did_not_raise_into_the_loop | `except ZeroDivisionError` | FAIL | guards |
| 24 | test_webhook_url_disabled_by_default | ignore env; also always armed | FAIL / FAIL | guards |
| 25 | test_the_boot_halt_was_never_reported_to_a_human | drop the halt `notify` | FAIL | guards |
| 26 | test_the_disarmed_guard_was_never_reported_to_a_human | drop the disarmed `notify` | FAIL | guards |
| 27 | test_desk_broker_never_raises_when_no_notifier_is_given | drop both `notifier is not None` guards | **pass** | **decorative** (a flat portfolio never reaches the notifier branch) |

Totals: **22 mutation-proven** (19 by putting the defect back, 3 by an over-correction check in the other direction), **5 decorative** (tests 4, 13, 17, 18, 27).

Combined wiring mutation, run over the whole suite:
- Reverted: the call sites for app-3#14 (daily-closes bound), llm-agents#3 (`_refresh_agent_catalog` in the proposer), critic#3 (app-level daily backoff) and critic#4 (`_spot_for_settle` in `_learn`).
- Also removed: `notifier=notifier` from `build()`'s `_desk_broker(...)` call and from `Application(...)`.
- Result: **ran=5945 failed=0**.

No test anywhere guards those six wirings. I confirmed by reading that each one is wired at this commit (section 3), but nothing would catch its removal.

## 3. Call path from `tbot.app:main` (`pyproject [project.scripts] tbot = "tbot.app:main"`)

- **ops-time-config#12:** `main()` runs `load_dotenv()` (app.py:5979), then `acquire_for_process(_lock_dir_for(load_config()))` (5982), which goes to `instance_lock.lock_dir_for`.
  - Reader: `/api/resilience` goes to `_data_dir_owner`, which calls `instance_lock.lock_dir_for` (api.py:2650).
- **A33, api-2#22, prior-only#16 (boot):** `main()` calls `build()` (5989). Inside it:
  - `notifier = build_notifier(_merged_env)`.
  - `ExitRules(expiry_close_before_end_min=config[...], cycle_seconds=config[...])` is passed to `Engine(exit_rules=...)`, and `_desk_broker(..., notifier=notifier)`.
  - `dashboard.exit_rules = engine.exit_rules` (5750).
  - `Application(notifier=notifier)` (5806).
  - The exit rules are read by `Engine.tick` through `too_late_to_open` and the exit ladder, and by `/api/positions`, `/api/watchlist` and the proposer's `_candidate_universe` (app.py:3961).
- **critic#2, prior-only#8:** `main()` calls `_serve(app, port)` (6027).
  - `_port_free(host, port)` runs before `_supervised` or `worker.start()` (6309). If the port is held it returns 3.
  - `_supervised` gets `app.resume()`. If a prior run exists it appends a `Restart`, which reaches `dashboard.restarts`, `/api/resilience` and `index.html`'s "recoveries" line.
- **app-3#14, critic#3:** `_serve` → `supervise()` → `app.run()` → `run_once()` → `dashboard.regime_reader()` (app.py:1116; wired at 5536) → `get_regime()`. Inside `get_regime()`:
  - `intraday_client.fetch(now=)`, which goes through the SA breaker.
  - `_daily_closes_due(...)`, then `daily_client.closes(now=)`, which also goes through the SA breaker.
  - `_stale_daily_closes(...)`, whose result lands in `dashboard.daily_closes`.
  - The caller is wrapped in try/except, so a cycle never raises.
- **app-1#16:** `run_once()` → `_venue_status(at)` (1191, try/except) → `stranded_book(self.engine.portfolio)`. `stranded_book` never raises.
- **critic#4:** `run_once()` → `_learn(at, result)` (1239, try/except) → `_spot_for_settle(engine.last_snapshot, now)` → `loop.settle(spot=...)`.
- **llm-agents#3:** `run_once()` → `Engine.tick` → `self.propose(...)` (engine.py:1378, try/except) → `_make_proposer`'s closure → `_refresh_agent_catalog(state.agents, now)` (app.py:3847) → `ModelCatalog.refresh` → `fetch_free_models` (10s httpx timeout).
- **Replay:** `rebuild_portfolio` and `_read_ledger_at_boot` are untouched. None of the new code adds a `raise` on the boot or replay path. The only new raise is `StockAnalysisIntradayClient.fetch`'s `ValueError` on a naive `now`, and its only caller passes `dt.datetime.now(dt.UTC)`.

## 4. Ledger replay (copied once from a `mode=ro` source, then deleted)

- Copied `~/.trading-bot/tbot.sqlite3` once with the sqlite backup API. The source was opened as `file:...?mode=ro`. The destination was `<worktree>/_replay_ledger_copy/`, 164,859,904 bytes.
- `build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "true"}, broker=SimulatedBroker(), read_only=True)` returned normally (**BUILD_OK**). Its internal `rebuild_portfolio` logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
  - Live `/api/account` (read-only curl) shows cash 934.51005 and `/api/positions` returns `[]`, so the replay matches the live book to the cent.
  - One expected ERROR line: "replay skipped 3 cross-venue fill(s)". It comes from forcing `SimulatedBroker` over fills booked at webull. Other verifiers today saw the same line, and it is unrelated to this diff.
  - On that build: `engine.exit_rules == ExitRules()` (30.0 min, 60.0 s). The ledger has no settings table, so today's A33 change is behaviour-neutral for the live exit rules. `dashboard.exit_rules is engine.exit_rules`, `notifier.enabled=False`, and `_venue_status` shows the plain simulator.
- A mistake in my harness, disclosed: my standalone call to `_read_ledger_at_boot` used a bare `sqlite3.connect` with no `row_factory`, and got `TypeError: tuple indices must be integers`. That is an error in my probe, not in the code; the production path (`build()` opens the ledger its own way) replayed all 50 fills. I did not copy the ledger a second time to repeat the standalone call.
- Copy deleted, confirmed by `rmtree` and an existence check (`copy deleted: True`).
- **Verdict: ok.**

## Blocking findings

**B1. The fix group added a network call that repeats every cycle while it fails, on the trading loop (llm-agents#3 fix).**
- `_refresh_agent_catalog` runs inside the proposer on every `Engine.tick` and calls `ModelCatalog.refresh(now)`.
- `refresh` only stamps `fetched_at` on success. If the OpenRouter catalogue is unreachable at boot, or on any 6-hourly refresh after that, `due()` stays true and `fetch_free_models` (httpx, `timeout_s=10` per phase) is called again on every 60-second cycle. There is no backoff and no per-host breaker.
- Before this commit the call ran once, at boot.
- Measured with `fetch_free_models` stubbed to fail: **10 network attempts in 10 cycles 60 s apart**, both for "boot fetch failed" and for "last success 7 h ago".
- The live `.env` has an `OPENROUTER_API_KEY` set (I checked the key name only), so the live bot would take this path.
- This breaks CLAUDE.md §6 ("every network call has a timeout and a per-host breaker; one slow host cannot consume the cycle budget"). It is the same retry-every-cycle shape this group fixed for daily closes in critic#3.
- The call is not guarded for raising. `fetch_free_models` never raises and `Engine.tick` catches proposer exceptions, so the problem is cycle time, not a crash.
- Suggested fix: record a failure time and back off, the way `_daily_closes_due` does. Add a test named after the mistake.

**B2. Regression tests do not fail when the defect is put back at its call site.**
- app-3#14 (test 4), critic#3's app.py leg (test 13) and critic#4 (test 18) each test only a new pure helper. Putting the original call-site code back leaves each one passing.
- llm-agents#3's proposer call site (test 8 only checks the helper) and prior-only#16's `build()` wiring (tests 25 and 26 call `_desk_broker` directly) have the same gap.
- With all six wirings reverted together, the full suite passes 5,945 of 5,945.
- CLAUDE.md: "Tests prove a component works; they do not prove anyone calls it." Each of these needs a test that runs the real call site: `get_regime` through `build()`, `Application._learn`, the proposer closure, and `build()` with `TBOT_NOTIFY_WEBHOOK_URL` over a stranded book.

## Non-blocking observations (measured or read, not severity-inflated)

- **N1.** `scripts/webull_preview.py:835` (`bot_holding_the_account`) still peeks `load_config()["data_dir"]`. It is a third reader of "does a bot hold this data" and was not moved to `lock_dir_for`.
  - With an explicit `TBOT_SQLITE_PATH` that differs from `data_dir`, the bot now locks the sqlite directory while this script checks `data_dir`, finds it FREE, and would run its previews while the bot is running.
  - It places no orders (read-only previews), and the live config uses the default sqlite path, so it has no effect today. It is the same writer/reader split the review raised as BLOCKING for `api.py`.
- **N2.** `_port_free` uses `AF_INET` only. With `bind_host="::"` it returns False every time (measured), so `_serve` would exit 3 on every launch, forever, where uvicorn would have bound. That is not the default (`127.0.0.1`). `localhost` is fine (measured True).
  - Also measured on macOS: for held-vs-free on the same host, the probe gives the same answer uvicorn's own bind would, with or without `SO_REUSEADDR` on the holder.
- **N3.** prior-only#8 is only partly fixed.
  - Every boot that finds a checkpoint now appends exactly one `Restart`, and the counter still does not accumulate across processes (1 per process).
  - `index.html:1231` renders `rs.restarts ? "N recoveries" : "no failures"`, so after any planned redeploy the live panel will read "1 recoveries" in place of "no failures". A deploy is labelled as a failure recovery. Cosmetic.
- **N4.** critic#4 is only partly fixed. `loop.record(... spot=self.engine.last_snapshot.spot if ... else 0.0)` (app.py:2096) still passes the unchecked snapshot spot, and `0.0` for an unknown spot, on the entry leg.
- **N5.** `_spot_for_settle` withholds spot whenever the book's `_age_now` is over 1800 s. Live `/api/freshness` at 02:10 ET showed `book_age_s=5729`, so after hours the learning trail gets no spot at all. That is more honest than stamping a frozen price with the current time. I did not measure its effect on reflections whose window crosses the close.
- **N6.** The `DashboardState.exit_rules` docstring (api.py:918-933) still says `build` constructs the Engine without `exit_rules` and that nothing writes the field. It is stale now.
- **N7.** The branch is based on `bea9100`, not the current `base_tsla` (`0063104`). It needs a merge and a full re-run of the suite on the merged tree before it lands.

## Upstream and downstream (as I found it)

| Survivor | Writer | Reader | Across a restart | Venue |
|---|---|---|---|---|
| Exit rules (A33, api-2#22) | `build()` once per boot | engine every cycle, plus `/api/positions`, `/api/watchlist`, proposer | rebuilt from `config` | desk-wide |
| Lock dir (ops-time-config#12) | `main()` once | `/api/resilience` agrees (test 7); `webull_preview.py` does not (N1) | re-acquired | not per-venue |
| Notifier (prior-only#16) | built per boot | the operator's webhook | off by default; throttle resets on restart | not per-venue |
| Daily closes and breakers (app-3#14, critic#3) | `get_regime` every cycle | `MarketView` realised vol | in-memory state resets on restart | not per-venue |
| Restart record (prior-only#8) | `_supervised` per boot | `/api/resilience`, `index.html` | see N3 | not per-venue |

## Housekeeping

- The shared-checkout path `docs/audit/fix-REST3-1-verify.md` was refused by worktree isolation, so this file is committed on this worktree's own branch (`worktree-wf_06f5cc81-c86-32`) at `docs/audit/fix-REST3-1-verify.md`.
- I made no source changes. All scratch files (`suite.sh`, `mutate.py`, `genmuts.py`, `muts.json`, `replay.py`, junit XMLs), the ledger copy, and the `__pycache__` and `.ruff_cache` directories my runs created were removed.
- No order was placed, previewed, cancelled or amended. The live bot was touched only by read-only `curl` to `/api/*`.
