# Independent verification: fix group W2-2

- **Verifier:** an independent verifier who did not write the fix. I ran the code; I did not read the author's report.
- **Commit verified:** `116637380728f32e9ccbff7e2822f86209f3d4f6`, checked out detached in worktree `wf_9a968800-adf-2`.
  - Its merge-base with `base_tsla` is `d85270e`, which is the current tip of `base_tsla`.
- **Claims to fix:** survivors 2, 3, 4 and 12 of `docs/audit/BLIND-RUN-BCD-W2.json`, which are audit findings DS-3, DS-4, DS-5 and DS-14.
- **Files changed:**
  - source: `src/tbot/data/fetch.py`, `src/tbot/ops/health.py`
  - new tests: four files, 21 tests in total
- **Date:** 2026-09-23

**Where this file is.** The harness refused writes to the shared checkout's `docs/audit/`, because this agent is isolated to its worktree. So this file is at the same relative path inside the worktree: `.claude/worktrees/wf_9a968800-adf-2/docs/audit/fix-W2-2-verify.md`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite (counted from junitxml) | 4,667 tests: 0 failures, 0 errors, 9 skipped (rc 0, 443 s) |
| Added tests that fail when their defect is reinstated | **21 of 21** |
| Decorative added tests (pass either way) | **0** |
| Call path from `tbot.app:main` to the fixed code | traced; both the chain path and the news path reach it (section 3) |
| Boot replay on a one-time copy of the live ledger | **ok**: `rebuild_portfolio` ok, then `build()` ok |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

## 1. Lint and full suite

- `ruff check src tests scripts` printed "All checks passed!" and returned 0.
- I ran the full suite with `python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` and counted the junitxml:
  - testcases 4,667, failures 0, errors 0, skipped 9;
  - the root `testsuite` element says the same: tests=4667 failures=0 errors=0 skipped=9;
  - all 21 new tests ran and all 21 passed.
- **Environment note:** on this host, the pytest processes I started in the background were stopped (ps state `T`) partway through.
  - Several other agents' pytest processes were also in state `T` at the same time.
  - I resumed mine with `SIGCONT` and they ran to completion with rc 0.
  - The shared scratchpad directory was also being cleaned by other agents, so I moved all my outputs into a private directory in my worktree.

## 2. Mutation proof: reinstate each defect, run the named tests, restore

The harness wrote each mutant into the working tree, ran the four new test files, counted pass and fail from junitxml, and then restored the original bytes. Afterwards `git status --porcelain src tests` was empty, which confirms the restore.

### 2a. Whole-file reverts: the defect exactly as it was on `base_tsla`

| mutant | tests that fail |
|---|---|
| `fetch.py` reverted to base | 10: every fetch-side named regression (DS-3 x4, DS-4 x1, DS-5 x3, DS-14 x2) |
| `health.py` reverted to base | 3: `recovered_outage...`, `too_few_recent_attempts...`, `five_clean_recent_attempts...` |
| both files reverted | 13 |

The four tests named after the mistakes all fail against the original code:

- `test_a_retry_after_was_honoured_by_sleeping_on_the_trading_loop`
- `test_a_dripping_host_was_not_bounded_by_the_timeout`
- `test_an_open_breaker_recorded_failures_for_requests_never_sent`
- `test_retries_ignored_the_hosts_crawl_delay`

### 2b. Targeted mutants, one per behaviour

Several tests protect the fix from going too far (requirement zero) and would pass against the base code. Each of those was proven with its own targeted mutant.

| mutant | what it reinstates | tests that fail |
|---|---|---|
| DS3_sleep_on_retry_after | old `sleep(min(Retry-After,30))` then retry | honoured, http_date, elapsed, enormous |
| DS3_hold_off_noop | Retry-After not stored as a host floor | same four |
| DS3_date_form_ignored | HTTP-date form falls through | `test_an_http_date_retry_after_is_read_rather_than_ignored` |
| DS3_no_cap | no cap at breaker cooldown | `test_an_enormous_retry_after_cannot_retire_a_source_for_the_day` |
| DS3_garbage_is_long_wait | an unreadable header read as 900 s | `test_an_unreadable_retry_after_is_not_read_as_a_long_wait` |
| DS3_short_wait_not_retried | short in-allowance wait refused | `test_a_short_retry_after_still_gets_its_retry` |
| DS4_no_deadline | no wall-clock check on the body | `test_a_dripping_host_was_not_bounded_by_the_timeout` |
| DS4_deadline_zero | deadline too tight | `test_a_body_that_arrives_steadily_is_still_read_whole`, gzip |
| DS4_raw_bytes | `iter_raw` (undecoded) | `test_a_gzip_body_is_still_handed_back_decoded` |
| DS4_ignore_owed | a complete body arriving after the deadline is discarded | **none** (see observation 1) |
| DS5_breaker_records_failure | old breaker branch | named, replay, still_probes |
| DS5_breaker_no_replay | no last body on refusal | `test_a_breaker_refusal_is_a_skip_that_replays_the_last_body` |
| DS5_breaker_no_detail | detail not updated | same |
| DS5_window_removed | lifetime rate only | recovered_outage, five_clean |
| DS5_window_always_clears | window always clears | errors_inside_the_last_hour, too_few |
| DS5_floor_4 / DS5_floor_6 | floor of 5 moved | too_few / five_clean |
| DS5_window_adds_verdict | window may add DEGRADED | `test_the_window_never_degrades_what_the_lifetime_rate_passes` |
| DS14_retry_without_slot | retry without a slot claim | named, `test_a_503_is_not_retried_inside_the_hosts_floor` |
| DS14_connect_errors_not_exempt | ConnectError needs a slot | `test_a_request_that_never_reached_the_host_is_still_retried` |
| DS14_never_retry_reached | no retry even with no floor | `test_a_host_with_no_floor_still_gets_its_retries` |

**Tally.** Each of the 21 added tests failed under at least one reinstated defect:

- retry-after file: 6 of 6
- crawl-delay file: 4 of 4
- dripping file: 3 of 3
- breaker/health file: 8 of 8

**Genuine: 21. Decorative: 0.**

### 2c. The survivors' own probes, re-run against the fixed code

- **DS-3** (fixture floor 60 s, `time.sleep` recorded):
  - With `Retry-After: 120`: status 0 "HTTP 429", 1 send, sleeps `[]`, and the next `get()` is `not_due`.
  - The HTTP-date form gives the same result. Before the fix the triager recorded `[30.0, 30.0]` and jitter respectively.
- **DS-4** (loopback, 12 bytes 0.5 s apart, `timeout_s=1.0`):
  - With `max_retries=0`: `_DeadlineExceeded` after 1.01 s. The triager measured 200 after 5.55 s before the fix.
  - Chunked with no Content-Length: 1.01 s.
  - With a 60 s floor and `max_retries=2`: 1.01 s.
- **DS-5** (500 feed, 15 one-minute gets):
  - 3 requests sent; consecutive_failures 3, errors_1h 3, attempts_1h 3; status dead.
  - detail: `circuit open for feeds.example.test; last error: HTTP 500`.
  - The triager's figures were 15/15/15.
- **DS-14** (600 s floor):
  - ReadTimeout: 1 attempt, where the triager recorded 3.
  - ConnectTimeout and ConnectError: still 3 attempts. This is by design, see observation 2.
- **Live timing** (one read-only GET of the Cboe chain URL, gzip): 300,863 bytes, ttfb 0.32 s, total 0.35 s. The new 10 s whole-request deadline therefore has large headroom on the chain source.

## 3. Call path from `tbot.app:main` to the fixed code

1. `app.main` (app.py:5071) calls `build()`. `build` (app.py:3978) creates `Fetcher(registry=registry)` (app.py:4027) and calls `set_rate_limit` for every spec's host.
2. `build` passes `ladder=CapabilityLadder(registry)`, `fetch_news=news_poller` and `fetch_chain=get_chain` to the `Engine` (app.py:4970, 4992, 4993).
3. `main` calls `_run_loop` (app.py:5349), which calls `Application.run` (app.py:1287), which calls `self.engine.tick(at)` (app.py:1101).
4. **Chain path.** `Engine.tick` (engine.py:860) calls `self.fetch_chain(now)` inside a try (engine.py:891).
   - That goes `get_chain` (app.py:4711) → `chain_router.fetch` → `_cboe` (app.py:4466). `_cboe` checks the breaker first, then calls `fetch_chain(fetcher, spec)` (sources.py:2340).
   - `fetch_chain` calls `Fetcher.get` (sources.py:2375), which calls `_send`, `_may_retry`, `_hold_off` and `_retry_after_s`.
5. **News path.** `Engine.tick` calls `self.fetch_news(now)` inside a try (engine.py:914).
   - That goes `NewsPoller.__call__` (sources.py:2323) → `fetch_news` (sources.py:2114) → `_poll_one` on worker threads → `Fetcher.get` (sources.py:2066). The breaker-refusal branch is reached here.
   - `fetch_news` wraps `future.result()` in `except Exception`.
   - A breaker refusal is now `not_due`, so the contended-host turn is not moved on (sources.py:2223). This is correct because every member of a contended host shares that host's breaker.
6. **Health.** `Fetcher.get` calls `SourceHealth.record_success`/`record_failure`, which call `_note_attempt`. `Engine.tick` then calls `self.ladder.evaluate` (engine.py:989), which calls `SourceHealth.status`, which reads the window. `/api/health` shows `status` and `detail` on the dashboard.

**Raise audit.**

- The new raise is `_DeadlineExceeded`. It is raised only inside `_send`, and `_send`'s only caller is inside `get`'s `try/except Exception`.
- `_retry_after_s` is called outside that try. I fuzzed 28 header values (empty, garbage, nan/inf, 1e400, zone-less, year 99999, day 32, year 1 and 9999 with extreme offsets, RFC 850 and asctime forms, `None`). None raised. The 9999-year date returns about 2.5e11 s, and `_hold_off` caps that at the 900 s cooldown.
- The removed method `_sleep_backoff` has no remaining reference in src, scripts or tests.
- No boot, `rebuild_portfolio` or replay path imports or calls `Fetcher.get`. `build()` constructs the Fetcher and registry and makes no request (proven under a socket and DNS block in section 4).

**Upstream and downstream.**

- **Writer:** `Fetcher.get`, run every cycle by the chain stage (main thread) and by the news stage (worker threads, under the fetcher lock).
- **Reader:** `CapabilityLadder.evaluate` each cycle and `/api/health` on the dashboard.
- **Restart:** `_not_before` (Retry-After floors) and `_recent` (the error-rate window) are in memory only and are forgotten on restart. The docstrings say so.
  - A forgotten Retry-After costs at most one request before the host's next 429 sets it again.
  - A forgotten window falls back to the lifetime rule, which is the prior behaviour.
- **Venue:** not venue-specific. These are data-source fetches only.

## 4. Boot replay on a one-time copy of the live ledger

1. **Copy.** I copied the ledger once, with `sqlite3.backup` from `file:~/.trading-bot/tbot.sqlite3?mode=ro`, into `<worktree>/.verify_w22/ledger/tbot.sqlite3` (130,109,440 bytes).
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `TBOT_*`, venue, key, token and secret environment variables were stripped.
   - The working directory had no `.env`, and `load_dotenv` was stubbed in `app` and `storage.postgres`.
   - I asserted that `tbot` and `tbot.data.fetch` were imported from the worktree `src` and that the fixed `Fetcher._may_retry` exists.
   - I asserted that `_WEBULL_ARMED_AT_START` was False.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** It returned cash 957.7500341999998.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.** It returned an `Application` and logged:
   - "replayed 46 fills from the ledger: cash $957.75, 0 open";
   - the already-known refusal of 3 cross-venue simulator fills;
   - the designed "DESK HALTED AT BOOT" guard for an unarmed venue ledger.

   On the booted application, `fetcher._not_before` exists and there are 29 registered sources. `SourceHealth.status()` over all 29 raised nothing.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998, which matches the replay.
6. **Cleanup.** The copy directory was removed in a `finally` (`copy removed: True`).

**Result: ok.**

## 5. Non-blocking observations (not merge blockers)

1. **One requirement-zero branch has no test.** The DS-4 deadline check keeps a body whose declared `Content-Length` has fully arrived even after the deadline (`owed is None or resp.num_bytes_downloaded < owed`).
   - The mutant that drops this condition (DS4_ignore_owed) passed all tests.
   - The behaviour is correct as written, but no test pins it.
   - Live exposure is small: the Cboe chain measured 0.35 s against a 10 s deadline.
2. **The DS-14 fix is narrower than the survivor's literal probe.** The triager's probe used `ConnectTimeout`, and that still makes 3 attempts in one `get()`.
   - The fix deliberately exempts connect-phase failures (`ConnectError`, `ConnectTimeout`, `PoolTimeout`), because no HTTP request reached the host.
   - The stated defect is closed for ReadTimeout, 429, 503 and the new deadline failure: 1 attempt against a floor.
   - Connect-phase retries can still take up to about 3 x `timeout_s` of the cycle. That behaviour predates this fix, and the fix does not make it worse.
3. **The whole-request bound depends on a host floor.** With no floor, a dripping host with `max_retries=2` still ran 4.3-5.2 s at `timeout_s=1.0`, because each retry gets a fresh deadline.
   - Every live spec has a floor (`SourceSpec.min_interval_s` defaults to 30 s, and the declared floors are 60-900 s), so the live bound is about `timeout_s` plus one read phase.
4. **Some rescues are now given up. The cost is not measured.** For every live host, a failure after the request reached it (ReadTimeout, 429, 503, deadline) is no longer retried inside the same `get()`. That is what DS-14 asks for, but a transient error that a retry used to rescue now records one failure (DEGRADED) until the next cycle's success.
   - The live ledger's `source_health_event` (2026-09-19 to 2026-09-23) holds 8 ReadTimeout degradations that already outlasted two retries under the old code. How many transient errors the old retries silently rescued is not recorded, so the added DEGRADED rate is unmeasured.
   - A DEGRADED source, critical or not, caps the ladder at L3_REDUCED (health.py:639-642). `may_open` is still True there. Only a DEAD critical source (3 consecutive failures) reaches L2 (health.py:628-630).
   - I traced no refused trade from this. It was not measured live.
5. **A theoretical Content-Length edge.** A `Content-Length` of a non-ASCII digit (for example `\xb2`) passes `isdigit()` and then fails `int()`.
   - This happens inside `_send`, under `get`'s `except Exception`, so it becomes a recorded failure, not a raise.
   - I found no instance live.
6. **The window changes status only one way.** It is read from other threads without the lock (`len(deque)` and an int). A torn read can only choose between two verdicts that are each correct, and the window can only clear a lifetime DEGRADED verdict, never add one. This is proven by `test_the_window_never_degrades_what_the_lifetime_rate_passes` and its mutant.

## 6. Hygiene

- I used only read-only `curl` against the live bot on port 8787, plus one read-only `mode=ro` query of the live ledger's `source_health_event`.
- No order was placed, cancelled, amended or previewed. The live bot was not touched.
- I deleted everything I created in the worktree:
  - the mutation, probe, replay and suite harnesses, and their junitxml and logs, all in the private `.verify_w22/` directory;
  - the ledger copy;
  - every `__pycache__` and `.ruff_cache`.
- The only file left is this notes file.
- HEAD is still detached at `1166373`. Nothing was committed, merged, rebased or pushed.
