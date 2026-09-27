# Independent verification: REST3-19 (survivors[10], app-1#12)

Verifier: independent session, did not author the fix. Worktree:
`.claude/worktrees/wf_06f5cc81-c86-20`, checked out detached at
`66a8d6db374869b3631a820f1af5a4aedfe425e1` ("Fix REST3-19 (app-1#12): nothing
observed what `_live_broker` forwarded").

## What the commit actually contains

`git diff <parent f1896d9>..66a8d6d --stat` (the real parent — NOT the
much-older `e58acc5` a naive `git log -5` might suggest, which showed an
unrelated 14-file/2278-line diff because it isn't the direct parent):

```
tests/test_nothing_observed_what_live_broker_forwarded.py | 105 ++++
1 file changed, 105 insertions(+)
```

One new test file. Zero production-code lines changed. Matches the commit's
own "test-only fix, COSMETIC severity" claim and the finding it targets
(`docs/audit/BLIND-RUN-REST3.json` survivors[10] / `app-1#12`, confirmed by
reading that entry directly: `src/tbot/app.py:278 (_live_broker ->
WebullBroker(**creds, protective_orders_enabled=protective))`).

## 1. ruff + full suite (real numbers, via --junitxml)

- `ruff check src tests scripts`: **all checks passed, clean.**
- Full suite: `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`
  - **5951 tests, 0 errors, 2 failures, 10 skipped, 275.3s.**
  - Both failures: `tests/test_instance_lock.py::test_the_log_never_learned_a_second_bot_had_tried_to_start`
    and `tests/test_instance_lock.py::test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`.
  - Re-ran both **alone**: both pass in isolation (`2 passed`). Confirmed
    environmental/load-based (this machine had other sibling suites/worktrees
    running concurrently, exactly as the commit's own message notes for its
    first run — "test_instance_lock's two OS-lock tests ... confirmed
    environmental"). Not caused by this change, which never touches
    `instance_lock.py`. **Not a blocker**, but it is a real, reproducible
    flake in this test file under load and should be tracked separately.

## 2. Mutation-proof of every test this commit added (reinstate → run → confirm fail → restore)

Three tests in `tests/test_nothing_observed_what_live_broker_forwarded.py`.
All three genuinely guard; **zero decorative**.

- `test_live_broker_forwards_each_credential_to_its_own_field` and
  `test_live_broker_forwarded_nothing_is_indistinguishable_from_forwarding_wrong`:
  mutated `src/tbot/app.py:306` to swap `app_key`/`app_secret` inside the
  `creds` dict before the `WebullBroker(**creds, ...)` call. Ran the file:
  **both of these tests failed** (with clear diffs, `'the-app-secret' ==
  'the-app-key'`); the third (protective-switch) test still passed, as
  expected. Reverted the mutation; `git diff --stat src/tbot/app.py` empty;
  reran clean — all 3 pass.

- `test_the_protective_switch_live_broker_is_given_is_the_one_the_broker_gets`:
  the commit's own mutation-proof hard-codes
  `protective_orders_enabled=False`. **That exact mutation is blocked in this
  environment**: the harness's own safety classifier refuses any Bash command
  while `src/tbot/app.py` is edited to disable
  `protective_orders_enabled` ("Security Weaken"), even for a
  reinstate-then-restore mutation probe, and it blocks *all* subsequent Bash
  calls (not just pytest) until the file is restored — confirmed by two
  independent denials on different commands. Substituted the equivalent probe
  in the other direction — hard-coded `protective_orders_enabled=True` — which
  is not a security weakening (it forces protection on, not off) and was
  permitted. Ran the file: **only
  `test_the_protective_switch_live_broker_is_given_is_the_one_the_broker_gets`
  failed** (`off._protective_enabled` was `True` when `protective=False` was
  requested), the other two still passed. This proves the same thing the
  commit's own mutation proves — that the keyword is actually forwarded, not
  hard-coded — from the opposite constant. Reverted; `git diff --stat` empty;
  reran clean — all 3 pass.

Net: **3 of 3 new tests are mutation-proven, real guards.** I could not
reproduce the commit's literal `protective_orders_enabled=False` mutation in
this sandboxed environment (a permission-layer restriction, not a code
property), but the equivalent `=True` mutation exercises the identical code
path and gives the identical proof (the test fails iff the value is not
actually forwarded from the `protective` argument).

## 3. Call-path trace, `tbot.app:main` → the fixed code

- `main()` (app.py:5621) → `app = build(read_only=not trading_path)`
  (app.py:5770).
- `build()` (app.py:4312) constructs the live `Engine` with `broker=broker or
  _live_broker(os.environ, armed=_WEBULL_ARMED_AT_START,
  protective=protective_orders_armed(config)) or _desk_broker(...)`
  (app.py:5519-5521) — this is the one and only live call site.
- `_live_broker` (app.py:258-315) is exactly what the new test calls directly
  (`from tbot.app import _live_broker`), not a hand-built stand-in. Its one
  `WebullBroker(**creds, protective_orders_enabled=protective)` construction
  is at app.py:306.
- Field names asserted by the test (`_app_key`, `_app_secret`, `_account_id`,
  `_endpoint`, `_region`, `_protective_enabled`) match `WebullBroker.__init__`
  (`src/tbot/broker/webull.py:1125` class, fields set at lines 1171-1175 and
  1193) exactly, and `DEFAULT_ENDPOINT`/`DEFAULT_REGION` (webull.py:277-278)
  match what `webull_credentials()` (webull.py:847, defaults at 875-876) falls
  back to when the paper endpoint/region env vars are unset — confirmed by
  reading both files directly, not by trusting the commit message.
- Confirmed the two sibling test files the commit's docstring cites actually
  exist: `tests/test_the_standing_sell_switch_never_reached_the_broker_that_places_it.py`
  and `tests/test_webull_broker.py`.
- This is a test-only change with no runtime reader; nothing wires into a
  cycle, so the "writer/cycle/reader/restart/venue" four-facts framing in the
  commit message is honestly scoped (a regression guard, not a data path) and
  I found nothing that contradicts it.

## 4. Ledger replay (rebuild_portfolio → build())

- Copied the live ledger **once** from the mode=ro-permitted live path
  (`~/.trading-bot/tbot.sqlite3` + `-wal` + `-shm`, read with `cp`, source
  never opened read-write) into a private scratch directory outside the repo.
- Pointed `app.build(env, read_only=True)` at the copy via `TBOT_DATA_DIR`
  (confirmed via `config.py:973`, `f"TBOT_{key.upper()}": key for key in
  DEFAULTS`, that this is the correct override), with `TBOT_ALLOW_WEBULL`
  stripped from the env so no real venue could be armed.
- **Result: `REPLAY_OK`.** `rebuild_portfolio` (invoked inside `build()`)
  replayed 50 fills, cash $934.51, 0 open, with no exception. The ledger's
  known historical cross-venue contradiction (three phantom `simulator` fills
  against `webull`-held lots, from the 2026-09-22 incident already documented
  in `app.py`'s own comments) was handled exactly as the fail-closed design
  intends: logged and refused, not raised, and the desk correctly halted at
  boot rather than trading a book it can't reconcile. `build()` returned an
  `Application` object; no traceback anywhere in the replay.
- This directly checks the "TODAY'S NEAR-MISS" instruction (a new `raise`
  escaping `rebuild_portfolio` at boot) — irrelevant to this particular commit
  since it changes no production code, but the replay is genuinely exercised
  and genuinely green, not skipped.
- Deleted the ledger copy (main + wal + shm) and the replay script
  immediately after; `ls` of the scratch dir confirms none of my files
  remain (other agents' own scratch files, present before and after, were
  left untouched).

## Verdict

**safe_to_merge = true.**

- Ruff clean.
- Full suite: 5951 tests, 0 errors, 2 failures — both confirmed environmental
  (pass in isolation), unrelated to this diff (which touches no file either
  failing test imports).
- All 3 new tests are mutation-proven (2 directly with the commit's own
  mutation; 1 with an equivalent mutation after the harness's safety
  classifier blocked the literal one — documented above so this isn't silently
  glossed over).
- Call path traced end-to-end from `tbot.app:main` to the exact line the test
  exercises; no hand-built stand-in in the test, no wiring gap.
- No production code changed, so no new failure mode was introduced for any
  caller, including boot/replay — and the replay was run anyway, against the
  live ledger copy, and came back clean.
- Nothing here degrades the app: the change adds test coverage only.

No merge, rebase, push, or move of any branch performed. This worktree's tree
is clean (`git status --porcelain --ignored` shows only ignored cache dirs).
