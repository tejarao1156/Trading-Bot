# Independent verification: fix group DEF-4

Verifier worktree: `.claude/worktrees/wf_b4028e82-4fa-17`
Branch: `worktree-wf_b4028e82-4fa-17`, HEAD `49eff8c` (== base at launch, `base_tsla`
as it stood when this worktree was created).
Claim under test: DEF-4 fixes `survivors[23]` in
`docs/audit/BLIND-RUN-DEFERRED.json`.

## 0. Headline finding: there is nothing to verify

`git checkout --detach` for the DEF-4 fix commit resolved to nothing — the
build step produced no commit. Confirmed independently, three ways:

1. **No file.** `docs/audit/BLIND-RUN-DEFERRED.json` does not exist anywhere
   in this worktree (`ls docs/audit/` shows only a pre-existing
   `PREMORTEM-2026-09-23.raw.md`). The file the claim cites to name
   `survivors[23]` is not present, so the specific defect DEF-4 is supposed
   to fix cannot even be read here. (It exists as an *untracked* file in a
   different, currently-locked worktree per the git-status snapshot passed
   into this task — untracked files never travel between worktrees, and it
   was never committed, so `git checkout` cannot bring it into this one
   either.)
2. **No commit.** `git log --all --oneline | grep -i DEF-4` returns nothing.
   No branch name contains `DEF-4` (`git branch -a` listing checked in
   full). Nothing in this worktree's own history past `base_tsla` mentions
   it.
3. **No diff, no new test.** `git status --porcelain --ignored` is empty —
   clean tree, nothing uncommitted either. `grep -rl "DEF-4" .` (excluding
   `.git`) across the whole worktree returns no hits in any `.py`, `.md`, or
   `.json` file. There is no added test to mutation-test, no changed
   production code to trace a call path into.

This matches the task's own framing exactly: "`git checkout --detach none`
— no commit created; see unresolved." The build step for DEF-4 did not
produce anything for a verifier to check.

## 1. ruff + full suite (baseline, since nothing changed)

Run against the current worktree state (`= base_tsla`, no DEF-4 changes
present to have altered these numbers):

```
$ .venv/bin/python -m ruff check src tests scripts
All checks passed!

$ .venv/bin/python -m pytest -q -p no:randomly --junitxml=.../junit_def4.xml
```

junitxml summary:

```
tests=6053 failures=0 errors=0 skipped=10 time=282.044s
```

ruff clean, suite green. This is the pre-existing baseline, not evidence
DEF-4 works — there is no DEF-4 in this tree to have broken or fixed
anything.

## 2. Mutation-proving added tests

N/A — zero tests were added by DEF-4 (no commit exists). Nothing to
reinstate-and-confirm-fails. Decorative-test count: 0 (out of 0).

## 3. Call path from `tbot.app:main` to the fixed code

N/A — there is no "fixed code" to trace into. For reference, confirmed
`tbot.app.main()` (src/tbot/app.py:5621) is the real entry point and it
calls `build()` (src/tbot/app.py:4312) on the boot path, same function this
verifier exercised directly in the ledger replay below. Had DEF-4 touched
anything on that path, this is where the trace would run.

## 4. Ledger replay (boot / replay path sanity, done anyway)

Per the standing instruction to trace every caller on the boot/replay path
before trusting a "no raise" claim, this was run independently of DEF-4
(since DEF-4 doesn't exist) to confirm the *current* base is itself safe to
stand behind as a verification baseline:

- Copied `~/.trading-bot/tbot.sqlite3` **once**, `mode=ro` source, into the
  worktree scratchpad (`/private/tmp/.../scratchpad/ledger_copy.sqlite3`),
  deleted immediately after use (deleted before this note was written).
- `rebuild_portfolio(conn, starting_cash=100000.0)` against the copy:
  completed with **no raise**. Log: "replayed 50 fills from the ledger:
  cash $934.51, 0 open", cash after rebuild `99934.51`.
- `tbot.app.build(env)` against the same copy (`TBOT_DRY_RUN=true`,
  isolated `TBOT_DATA_DIR`/`TBOT_SQLITE_PATH`): completed with **no raise**.
  It correctly refused to run a simulator against a ledger whose fills are
  recorded at a real venue (webull) — "DESK HALTED AT BOOT" — which is
  existing, intended safety behaviour (cross-venue-fill / simulator-on-
  venue-book guard), not an exception. `a.close()` ran cleanly in the
  `finally` block.
- **Result: ok.** No traceback anywhere in `rebuild_portfolio` or `build()`.
  Ledger copy deleted afterward; scratch replay workdir removed.

This baseline replay working does not certify DEF-4 — it only confirms the
tree this verifier is standing on is itself not silently broken, and gives
a template for what a real DEF-4 replay check would have looked like had a
commit existed.

## 5. Live bot safety

Read-only `curl http://127.0.0.1:8787/api/status` before/after: bot live,
`run_state: "live"`, heartbeat fresh (~9s). Not touched, not restarted. No
order was placed, previewed, cancelled or amended at Webull. `.env` and the
plist were not read or edited. No `SIGCONT`/`kill -CONT` issued; no stopped
process resumed — the many other pytest workers observed via `ps aux`
(other agents' `bot_guard`-paused `STAT=T` processes) were left untouched.

## 6. Cleanup

- `ledger_copy.sqlite3` (scratchpad): deleted.
- `def4_replay_workdir/` (scratchpad copy of the ledger + checkpoint):
  deleted.
- `junit_def4.xml`, `def4_replay.py`, empty `pytest-def4.log` left over
  from a stale prior attempt in the shared scratchpad: my own
  (`def4_replay.py`, `junit_def4.xml`) removed after extracting the summary
  above; `pytest-def4.log` (0 bytes) predates this session and was not
  created by me, left untouched per "never delete a file you did not
  create."
- `git status --porcelain --ignored` in this worktree: only this note,
  `docs/audit/fix-DEF-4-verify.md`, is new/untracked. No commit was made.

## Verdict

**safe_to_merge = false.**

Not because any code is broken — because there is no code. DEF-4 was never
built: no commit, no branch, no diff, no test, and the very defect file
(`BLIND-RUN-DEFERRED.json`) it claims to fix isn't present in this
worktree to even confirm what `survivors[23]` says. An independent verifier
cannot certify a fix that does not exist. This needs to go back to the
build stage, not to merge.
