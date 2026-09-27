# Independent verification: fix group W4-8

- **Commit verified:** `a263e39`, checked out detached in the verifier's own worktree. Its parent is `b97cc64`.
- **Claimed scope:** survivors 23, 24 and 25 of `docs/audit/BLIND-RUN-BCD-W4.json`, all in the `ops-time-config` unit.
- **Merge base:** `1940b0b`.
- **`base_tsla` has moved since then.** It is now at `32fa71d`, after two more merges (W4-1 and W5-2). Those merges change `src/tbot/app.py`, but not the service branch of `main`. They do not touch `src/tbot/ops/service.py`. This fix touches only `service.py` and one new test file, so the two sets of files do not overlap.
- **Where this file is.** The harness refused a direct write to the shared checkout, so these notes are in the verifier worktree, at `.claude/worktrees/wf_cd197cf6-52c-47/docs/audit/fix-W4-8-verify.md`.

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` (exit 0) |
| Full suite (read from junitxml) | tests=4284, failures=0, errors=0, skipped=9; 4284 `<testcase>` elements; pytest exit 0 |
| New tests proven by mutation | **7 of 7** fail with their defect reinstated |
| Decorative tests | **0** |
| Boot replay on a one-time copy of the live ledger | **ok** (`rebuild_portfolio` ok, `build()` ok) |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

## What changed

- **`src/tbot/ops/service.py`**
  - **`_launchctl`** now returns one of three results:
    - `(True, "")` when launchctl accepts;
    - `(False, what it said)` when it refuses;
    - `(None, reason)` when the binary is missing.

    A refusal is a non-zero exit, or the word "failed" in stderr and stdout combined.
  - **`install`** raises the new `ServiceLoadFailed` when the **load** is refused. It still ignores the unload result. It still writes the plist first and keeps it.
  - **`render_plist`** now XML-escapes every string it interpolates, using `xml.sax.saxutils.escape`. That covers Label, the executable, the working directory, both log paths, PATH, and the env keys and values.
  - **`status`** now takes a row only when its last tab-separated column equals `LABEL` exactly. Before, it took any row that contained `LABEL` as a substring.
- **`tests/test_service_install_honesty.py`** is a new file with 7 tests.

## 1. Lint and full suite

- **Lint.** `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!`.
- **Suite.** I ran `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=<wt>/.verify/full.xml` over the whole tree.
  - I parsed the junitxml with ElementTree. The testsuite reports tests=4284, failures=0, errors=0, skipped=9.
  - The file holds 4284 `<testcase>` elements: 0 with a failure, 0 with an error, 9 skipped.
  - All 7 `test_service_install_honesty` tests are present and passed.
  - The existing service-related tests in `test_ops_resilience`, `test_supervisor` and `test_instance_lock` passed, 80 tests across those three files. They include `test_a_missing_launchctl_on_a_mac_does_not_lose_the_written_job` and `test_installing_where_there_is_no_launchd_says_so_instead_of_filenotfound`.
- **Environment note.**
  - Partway through the run, every pytest process on the machine was in state `T`, stopped by a signal and at 0 CPU. That included this suite and the other agents' runs.
  - I sent SIGCONT only to my own process group (pids 95322 and 95324). The run then finished normally.
  - I did not touch any other process.
  - The reported time of 1408 s includes the time the run was stopped.

## 2. Mutation proof

The harness, since deleted, did the following for each mutant:

1. confirmed the named test passes on the fix;
2. rewrote `service.py` with the defect reinstated;
3. ran only the named test;
4. restored the file byte-for-byte and asserted the restore.

Every baseline run passed (rc=0).

| mutant (defect reinstated) | test | result |
|---|---|---|
| M1a: only the exit status is read; "failed" on stderr is ignored | `test_install_said_installed_while_launchctl_load_had_failed` | FAILS: guards |
| M1b: only the "failed" text is read; the exit status is ignored | `test_install_said_installed_while_launchctl_load_exited_non_zero` | FAILS: guards |
| M1c: original defect, `install` ignores the load result | both tests above | both FAIL: guard |
| M1d: original defect, `_launchctl` always reports success | both tests above | both FAIL: guard |
| M1e: over-strict, a refused unload fails the install | `test_a_first_install_is_not_refused_because_there_was_nothing_to_unload` | FAILS: guards (requirement zero, the other direction) |
| M2a: original defect, the executable, working_dir, log paths and PATH are interpolated raw | `test_a_path_with_an_ampersand_wrote_a_plist_launchd_rejects` | FAILS: guards |
| M2b: PATH alone left raw | same test | FAILS: guards |
| M2c: over-escaping, so an ordinary path is no longer byte-identical | `test_an_ordinary_path_still_renders_the_job_it_always_did` | FAILS: guards (the other direction) |
| M3: original defect, substring label match | `test_service_status_reported_the_morning_restart_job_as_the_bot` | FAILS: guards |
| M3: same | `test_service_status_read_an_unloaded_bot_as_loaded_via_its_sibling` | FAILS: guards |

So 7 of 7 new tests are proven by mutation, and none is decorative. After the restore, `git status` showed no change under `src/` or `tests/`.

### Requirement zero: the fix does not change a legitimate install

- **Renders are byte-identical for ordinary paths.** I compared the pre-fix `service.py` (at `1940b0b`) with the fixed one across 18 ordinary input combinations. They covered executables containing spaces, quotes and `.git`, working directories with and without a space, and `env` set to `None`, `{}` and two variables. Every render was byte-identical. `saxutils.escape` leaves `'` and `"` alone, as the old code did.
- **Live, read-only status.** `launchctl list` on this host is tab-separated and lists both `ai.wybe.tbot` and `ai.wybe.tbot.morning-restart`. The fixed `service.status()` returned `{'installed': True, 'loaded': True, 'pid': 87371, 'last_exit': 0}`. That is the live bot's own row.
- **Both directions through the real CLI entry.** I ran `app.main(["--install-service"])` with a temporary HOME and a scripted `subprocess.run`, so no real launchctl ran. The only calls made were `launchctl unload` and `launchctl load`.
  - With the load accepted, it printed `installed ...` and returned 0.
  - With the load answering `Load failed: 5` on stderr, it raised `ServiceLoadFailed`. The message named the plist path and quoted what launchctl said, and the plist was kept.

## 3. Call path and raise audit

The entry point is `pyproject.toml`: `tbot = "tbot.app:main"`.

**Path to the fixed code.**
- `app.main` (app.py:4779) parses the arguments.
- At app.py:4863, `if args.install_service or args.uninstall_service or args.service_status:` imports `tbot.ops.service`. Then:
  - **`--service-status`** calls `service.status()`. It is read-only and has no new raise.
  - **`--uninstall-service`** calls `service.uninstall()`. It discards the `_launchctl` tuple, so its behaviour is unchanged.
  - **`--install-service`** calls `service.install(port, env)` at app.py:4879. `install` calls `render_plist`, writes the plist at 0600, calls `_launchctl("unload")` and ignores the result, then calls `_launchctl("load", "-w")`. It raises `ServiceLoadFailed` only when the load returns `False`.

**Every caller of the new raise.** It can escape only from the one-shot operator command `tbot --install-service`. That branch returns before the instance lock, before `build()` and before the loop.
- **Boot and replay.** Neither `build()` nor `rebuild_portfolio` imports `service`. A grep of `src` and `scripts` found no call to `service.install` other than app.py:4879. `scripts/validate_requirements.py` only names the dotted path, as a wiring check.
- **What launchd runs.** I read `ProgramArguments` with `plutil -extract`.
  - The live `ai.wybe.tbot` job runs `.venv/bin/tbot --serve --port 8787`.
  - `ai.wybe.tbot.morning-restart` runs `launchctl kickstart -k gui/501/ai.wybe.tbot`.
  - Neither invokes `--install-service`.

  So the near-miss of a boot-time restart loop cannot happen here.
- **Missing launchctl.** `(None, reason)` does not raise. The existing guarantee that a missing launchctl does not lose the written job still holds, and its existing test passes.

**Upstream and downstream.**
- **Writer:** the operator runs `tbot --install-service` by hand, once. It is not on any cycle.
- **Readers:** launchd reads the plist. `tbot --service-status` prints its report to the terminal.
- **Across a restart:** nothing in memory. The plist on disk is the persistent state. It is still written before the load and kept when the load fails.
- **Venue:** launchd is per-host and makes no per-venue decision.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, opened as `file:...?mode=ro`, using `sqlite3.backup`. It went to `<worktree>/.verify/ledger/tbot.sqlite3` and was 123,293,696 bytes.
2. **Isolation.**
   - Non-unix sockets, `getaddrinfo` and `create_connection` were blocked in-process.
   - `TBOT_*`, `WEBULL_*`, `ALPACA_*`, `OPENROUTER_*` and `SUPABASE_*` were stripped before import.
   - `load_dotenv` was a no-op in both `tbot.app` and `tbot.storage.postgres`.
   - The harness asserted that `_WEBULL_ARMED_AT_START` was False and that `tbot` was imported from the worktree `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.**
   - It returned a `Portfolio` with cash 957.7500341999998.
   - My harness printed `len(positions)`, which was 14. I did not check which entries that dict holds.
   - `build()` below reports "0 open" for the same ledger.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open" and returned an `Application`.
   - It logged the refusal of 3 cross-venue simulator fills, which was already known.
   - It came up in "DESK HALTED AT BOOT". That is the designed behaviour for a Webull ledger with no venue armed.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00. This matches the replay.
6. **Cleanup.** The copy directory was removed in a `finally` block (`copy removed: True`). The whole `.verify/` directory was deleted afterwards.

This fix touches no ledger, storage or boot code, and the replay is unaffected, as expected.

## 5. Non-blocking observations (not verified against a real launchd)

- **Traceback rather than a clean message.** `app.main` does not catch `ServiceLoadFailed`. `tbot --install-service` therefore prints a Python traceback whose last line is the operator message, and exits non-zero. `ServiceUnsupported` already behaved this way before this change. The outcome is correct, because install is no longer reported as done. A caught exception with a clean message would read better.
- **A reinstall edge case, where the new message would be wrong.**
  - Suppose `unload` is refused while the old job stays loaded, and `load` then prints "Load failed: 5".
  - `install` would raise and say "NOTHING will restart the bot", yet the old job would still be loaded.
  - Before the fix, the same case printed "installed".
  - I could not test this: launchctl load and unload are off-limits on this host.
- **The "failed" check is a heuristic.** A successful load whose output happened to contain that word would read as refused. I know of no such output. A normal successful `launchctl load -w` prints nothing.

## 6. Housekeeping

- I deleted everything I created under `<worktree>/.verify/`: the mutation, replay and CLI-demo scripts, the pre-fix copy of the module, the temporary HOMEs, the junitxml and the ledger copy. I also deleted `__pycache__`, `.ruff_cache` and `.pytest_cache`.
- After cleanup, and before this file was written, `git status --porcelain --ignored` in the worktree printed nothing.
- I did not edit `src` or `tests`. I did not restart, stop or reconfigure the live bot. I placed, cancelled, amended and previewed nothing at Webull.
