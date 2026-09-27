# Independent verification of fix W4-11 (commit f3235ba)

The fix covers survivors [35, 36] of `docs/audit/BLIND-RUN-BCD-W4.json`, which are ops-time-config #17 and #18. Both are in `src/tbot/market_calendar.py`.

Verified on 2026-09-23 in worktree `wf_cd197cf6-52c-49`, HEAD detached at `f3235ba`. I ran the code; I did not rely on the author's report.

**Where this file is.** The requested path was `<repo>/docs/audit/fix-W4-11-verify.md` in the shared checkout. The worktree-isolation harness refused that write, so this file is at the same relative path inside the verifier's worktree.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite, counted from junitxml | **4,308 tests, 0 failures, 0 errors, 9 skipped** |
| New tests | 31 (5 in the DST file, 26 in the pre-bell file) |
| Tests that fail when the defect is reinstated (whole file reverted to `1940b0b`) | 15 of 15 defect tests |
| Tests proven by some mutation, counting the other-direction ones | **31 of 31**. 0 decorative |
| Call path from `tbot.app:main` | traced, see section 3 |
| Boot replay on one copy of the live ledger: `rebuild_portfolio`, then `build()` | **ok / ok**. Copy deleted |
| Live cross-check, read-only `/api/account` | cash 957.7500341999998, realised -40.00, 0 open. Matches the replay |
| Merge onto current `base_tsla` | `git merge-tree` is clean. None of the touched or consumer files changed on base since `1940b0b` |
| Blocking findings open | 0 |
| **safe_to_merge** | **true** |

## 1. What the diff changes

The diff changes `src/tbot/market_calendar.py` and adds two test files. Nothing else changes.

- **`seconds_since_last_close`** now subtracts UTC instants, not ET wall clocks.
- **`age_at_least_s`** keeps the old floor, `max(claimed, since(now))`. It then also takes `claimed + seconds_since_last_close(now - claimed)`, which judges the floor at the moment the book was struck.
  - The new term is wrapped in `try/except`. It is skipped when `claimed` is 0, negative or NaN, and when the struck-at lookup returns `None`.
  - It can only raise the result, never lower it. On the live store, 0 rows got a lower floor.
- **Docstring.** It no longer names `risk.rules.r9_quote_freshness` as a reader. A `**Read by:**` list is now held to the AST in both directions.
- **No new `raise`.** The only raise in `seconds_since_last_close` is the naive-timestamp check, and it was there before.

## 2. Mutation testing

**Method.** The harness ran against a byte-identical copy of `src/` and the two test files in the scratchpad. That kept the worktree untouched while other runs used it. Each mutation was applied, the two files were run with junitxml, and the original was restored. The restore was confirmed by sha256 (`restored: True` for both sets). The baseline before the mutations was 31 passed.

| mutation | what it does | tests that failed |
|---|---|---|
| M0 | Whole file reverted to `1940b0b`, the literal defect | 15: both DST closures, the header floor on a DST Sunday, pre-bell [30,31,35,44], the "does not fall seventeen hours" test, Monday counts the weekend, the day after an early close, pre-bell across DST, the short claim just after the bell, the router flags a pre-bell book, both reader-list tests |
| M1 | Wall-clock subtraction reinstated | 4: fall, spring, the header on a DST Sunday, pre-bell across DST |
| M2 | Struck-at term removed | 10: every pre-bell test, plus the router flag test |
| M3 | R9 named as a reader again | 2: both reader-list tests |
| M4 | `try/except` around the struck-at term dropped | 2: never-raises on inf and on 1e15 |
| M5 | A book struck in session re-aged by +1s | 7: not-re-aged ×5, the short claim, the router left untouched from 09:46 |
| M6 | A real reader (`web.api._age_at_least_s`) dropped from the list | 1: every reader is named |
| M7 | Out-of-session double count (`floor + struck`) | 3: out-of-session unchanged, the header on a DST Sunday, the "seventeen hours" test |
| M8 | `measured=True` floored anyway | 1: a measured age is never floored |
| M9 | Guard for a naive `now` dropped | 1: a naive `now` returns the claim |
| M10 | Closure over-counted by 1h | 15, including an ordinary weekend is unchanged |
| M11 | The caller's wall clock read as UTC | 13, including the answer does not depend on the zone |
| M12 | Non-positive guard and `try` both dropped | 3: never-raises on inf, nan and 1e15 |
| M13 | A non-positive claim raises | 3: never-raises on nan, -5 and 0 |

**Every one of the 31 tests fails under at least one mutation.**

- The 15 defect tests all fail when the defect is reinstated.
- The other 16 are requirement-zero or other-direction guards. They are meant to pass on the old code, and each one fails under a targeted mutation. None is decorative.

## 3. Call path from `tbot.app:main`

**The trading loop.**

1. `tbot.app:main` (app.py:4779) calls `build()` (app.py:3724).
2. `build()` creates `ChainRouter(fetchers=[cboe_delayed, nasdaq_chain, yahoo_chain], publish_chosen=_publish, count_tradeable=...)` (app.py:4368).
3. `get_chain` (app.py:4450) is handed to the engine as `fetch_chain=get_chain` (app.py:4703).
4. `_serve` / `_run_loop` (app.py:5057/5064) start the supervisor, which calls `Application.run_once`. Its instant is `at = now or datetime.now(UTC)` (app.py:955), so it is always UTC.
5. `engine.tick(at)` (app.py:1057, engine.py:860) calls `self.fetch_chain(now)` (engine.py:891).
6. That calls `chain_router.fetch(now)` (app.py:4452).
7. The router calls `ChainRouter._ceiling_age` (chain_router.py:586, 642, 748), which calls `market_calendar.age_at_least_s` (chain_router.py:700), which calls `seconds_since_last_close`.

**The dashboard.** `_serve` runs uvicorn on `create_app(app.dashboard)`.

- `/api/market` `age_at_least_s` (web/api.py:4303) and the panel's `book_age_at_least_s` (web/api.py:3924) both call `_age_at_least_s` (web/api.py:3301).
- That calls `age_at_least_s` (web/api.py:3344) with `datetime.now(UTC)`.
- `static/index.html` reads both fields (lines 986, 1855, 2620).

**Other callers.** `scripts/measure_struck_at_drift.py` (lines 176 and 637) passes stored timestamps as UTC. `git grep` on `base_tsla` finds no other caller.

**Boot and replay.** `rebuild_portfolio` does not reach this code, and neither does anything else in `storage/` or `risk/portfolio.py`. `storage/sessions.py` and `storage/roundtrips.py` import other names from `market_calendar`, not these two functions. No raise was added, so nothing new can escape a boot path.

**Upstream and downstream.**

- **Writer:** each chain fetcher's `data_age_s` / `age_is_measured`, once per trading cycle.
- **Readers:** the router ceiling (`ChainSelection.beyond_ceiling` / `age_s`, shown in the summary and in `/api/blockers`) and the dashboard header and market panel.
- **Restart:** a pure function of (claim, now, exchange calendar). Nothing is persisted.
- **Venue:** does not depend on the venue. It is based on the NYSE calendar.

## 4. Replay on one copy of the live ledger

- **Copy.** `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/_w411v_replay/tbot.sqlite3` (123,183,104 bytes). **Copied once.**
- **Isolation.** Non-unix socket connects and DNS were blocked in-process, and `load_dotenv` was stubbed. `TBOT_*`, `WEBULL_*`, `DATABASE_*`, `PG*`, `ALPACA_*`, `OPENROUTER_*` and `SUPABASE_*` were removed from the environment. `_WEBULL_ARMED_AT_START` was asserted False, and `tbot` was asserted to import from the worktree.
- **`load_fills`:** 49.
- **`rebuild_portfolio(conn, 1000.0)`:** returned without raising.
  - **Disclosure:** my harness then called `pf.open_positions()`. That is a property, so the harness's own print raised `TypeError: 'list' object is not callable`. The code under test did not raise.
  - The cash figure comes from the same replay inside `build()`, below.
- **`build({TBOT_DATA_DIR: copy, TBOT_DRY_RUN: "true"})`:** returned an `Application`.
  - The log reads "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - The broker was `StrandedBookBroker` (DESK HALTED AT BOOT). That is the designed guard for an unarmed process.
  - It refused 3 cross-venue simulator fills. This is known and existed before this fix.
  - After the build, the fixed function gave 61,419.8s for a 900s claim.
- **Cross-check:** read-only `/api/account` returned cash 957.7500341999998, realised -40.00000000000004 and 0 open. **They match to the cent.**
- **Copy removed:** confirmed (`copy removed: True`, and `ls` reports that the directory does not exist).

**Blast radius.** Old floor against new floor over every `chain_summary` row, run on the copy and repeated on the live file opened with `mode=ro`:

- **6,818 rows.** In-session rows whose floor changed: **51** (29 `cboe_delayed`, 22 `nasdaq_chain`). That agrees with the author's 51.
- **38** moved from within the 1,200s ceiling to beyond it. That agrees with the author's 38.
- **0** rows got a lower floor.
- **58 out-of-session rows** differ only by floating-point noise, about 1e-12s (`claimed + (since - claimed)`).
- The author's in-session total was 2,462 and my classification gives 2,461. The rows that matter agree.
- **Decisions:** 58 decisions, all `buy`. **0** fall in 09:30–09:45 ET, and the earliest is 09:46:36.
- **Fills in 09:30–09:45:** 3. They are the simulator phantom sells of 2026-09-22 at 09:32:41. They are cross-venue and are refused at replay; this is known and not related to this fix.

**Live data, out of session.** The live `/api/market` `age_at_least_s` read 60,652.25 and the fixed function read 60,652.55 about 0.3s later. The out-of-session answer is unchanged.

## 5. Non-blocking observations (none blocks merge)

1. **The new struck-at term inherits the caller's zone.**
   - `now - dt.timedelta(seconds=claimed)` is wall-clock arithmetic when `now` is ET-aware. With an ET `now`, a 20h claim, and a span over the spring-forward change, the floor reads 176,400s against a true 172,800s: an hour is invented. I measured this by running it.
   - With a UTC `now` it is exact, and 900s claims are unaffected.
   - Every production caller passes UTC: `run_once`, `web.api`, and the script's stored timestamps. So this is latent.
   - It is the same class of defect as survivor 35. The one-line hardening is `now.astimezone(dt.UTC) - dt.timedelta(seconds=claimed)`.
2. **Stale prose outside this file.** The author disclosed this.
   - `ChainRouter.max_age_s` and `ChainAttempt.ceiling_age_s` still say "0 of its 1,901 in-session rows change under it". That is now untrue for the pre-bell window.
   - `ChainRouter._ceiling_age` and `web.api._age_at_least_s` still name R9 as a reader.
3. **Behaviour change in 09:30–09:45 ET.**
   - The router now takes its beyond-ceiling path:
     - the book is still returned;
     - `app.get_chain` still publishes it (app.py:4535), so marks and exits keep a book;
     - `agreement=None`, so `sources_agreeing` is 1 and the data-score agreement term is 0.85;
     - the summary says no source is fresh enough to open on.
   - `beyond_ceiling` has no reader outside `chain_router.py`.
   - No historical buy fell in the window.
   - **Not verified:** I did not trace whether any exit rule reads the confidence score during those 15 minutes.
4. **Base.** The commit sits on `1940b0b`, not on the current `base_tsla` tip (`32fa71d`).
   - The merge is clean by `git merge-tree`.
   - `market_calendar.py`, `chain_router.py`, `web/api.py` and `data/chain.py` are unchanged on base since `1940b0b`.
   - Base adds no new caller of `age_at_least_s`, so the both-directions reader-list test holds after the merge.
   - I did not run the suite on the merged tree. Merge-one-at-a-time still requires a full regression.
5. **Shared scratchpad.** Another session overwrote my first harness in the shared scratchpad root. I moved all my files into a private subdirectory and ran only from there. The results above come from that run.

## 6. What I left behind

- The worktree has HEAD detached at `f3235ba`. This notes file is the only file left in it.
- The ledger copy, harnesses, probe, logs, junitxml, `.ruff_cache` and every `__pycache__` were deleted.
- Nothing was committed, merged, rebased or pushed, and no branch was moved.
- No order was placed, cancelled, amended or previewed. The live bot was touched only by read-only GETs and one `mode=ro` read of its ledger.
