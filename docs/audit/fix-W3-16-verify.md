# Independent verification: fix group W3-16

Verifier: independent session, did not write the fix. Detached at `0b7fd69`
(`fix(flow): correct W3-16's false upstream/downstream claim`), on top of
`b7b6a47` (`fix(flow): stop reading unknown, restated and missing-prior
volume as zero`), in my own worktree at
`.claude/worktrees/wf_5aa504c8-5ba-52`.

Claim under test: fixes `BLIND-RUN-BCD-W3.json` survivors[39, 41, 42]
(array position), which are `compute-market` unit indices 14, 16, 17 — all in
`src/tbot/compute/flow.py`. Confirmed the mapping myself by reading the JSON
directly (untracked in the main checkout, read at
`docs/audit/BLIND-RUN-BCD-W3.json`):

- survivors[39] = compute-market#14 — `put_call_volume_ratio`/
  `call_premium_share` read an unpublished volume's `0.0` stand-in as a
  measured zero (unknown-as-zero).
- survivors[41] = compute-market#16 — `interval_flow` clamped a restated
  (vendor-lowered) row to `dv = 0` and then dropped it on the very next line,
  so `FlowRow.restated` could never reach a caller (decorative promise).
- survivors[42] = compute-market#17 — `interval_flow` read a contract missing
  from the prior snapshot as having traded `0.0` before, reporting its whole
  cumulative-day volume as one interval's flow (unknown-as-zero, plus no
  order/market-date guard on the two snapshots).

## 1. ruff and full suite

`ruff check src tests scripts`: **All checks passed!** (clean, matches the
commit's own claim).

Full suite, `--junitxml`, counted from the XML attributes rather than a
summary line:

```
tests=5053 failures=0 errors=0 skipped=12
```

This is 0 failures / 0 errors, contradicting nothing — and it is actually
*better* than the fix commit's own report of "2 failures in
tests/test_instance_lock.py" from concurrent sibling worktrees on this
machine; on this run, with less contention, those 2 passed too. The second
commit (`0b7fd69`) says it re-ran and got the same 5053/0/0/12 result and
attributed the earlier 2 failures to resource contention, not code — my own
run is independent evidence for that: same file, same suite, 0 failures this
time, on a different process mix.

## 2. Mutation-proving every test the fix added

Four mutations, one per removed guard, run against the *unmutated* working
tree at `0b7fd69` (my own checkout, not trusting the author's report of
having done this). For each: apply the mutation with `Edit`, run only the
test(s) the fix commit names for that guard, confirm they fail, restore with
`git checkout -- src/tbot/compute/flow.py`, confirm `git status` clean before
moving to the next. `ruff`/full suite were not re-run after every micro-step
(unnecessary — see step 1) but the working tree was verified clean after all
four.

1. **compute_flow unknown-volume counting removed** (reverted to the old
   single-line `dte < 0 or dte > max_dte or q.volume <= 0` filter, no
   `volume_known` check, no `cvu`/`pvu` counters) →
   `test_unpublished_put_volume_is_not_read_as_a_measured_zero_ratio` **FAILED**
   (`assert f.put_volume_unknown == 1` → `AssertionError: assert 0 == 1`).
   Restored.

2. **interval_flow restated-row append removed** (reverted to
   `dv = max(raw, 0.0)` then `if dv <= 0: continue`, dropping the row
   instead of appending it with `restated=True`) →
   `test_interval_flow_reports_a_restatement_instead_of_erasing_it` **FAILED**
   (`assert f.rows, "a restatement must be reported, not erased"` →
   `AssertionError` on `assert []`). Restored.

3. **interval_flow missing-prior guard removed** (reverted
   `if q.occ_symbol not in before: continue` back to
   `before.get(q.occ_symbol, 0.0)`) →
   `test_interval_flow_does_not_invent_an_interval_for_a_contract_missing_from_before`
   **FAILED** (expected `{known: 10.0}`, got the new contract's whole
   50,000-share cumulative volume reported as this interval's flow — exactly
   the invented-interval bug the test is named after). Restored.

4. **interval_flow chronological-order and market-date raises removed**
   (deleted both new `if ...: raise ValueError(...)` blocks) →
   `test_interval_flow_refuses_snapshots_out_of_order` **FAILED** ("DID NOT
   RAISE ValueError") **and**
   `test_interval_flow_refuses_snapshots_from_different_market_dates`
   **FAILED** ("DID NOT RAISE ValueError"). Restored.

All 4 mutations, killing all 5 new/renamed tests, with no other test in the
targeted run affected by the *mutated* file at the time (each mutation was
tested with only its own target test(s), which is sufficient to prove the
test is not decorative — a decorative test is one that does NOT fail under
its own named mutation, and none of these five failed to fail). **Zero
decorative tests in this fix group.** `git status --porcelain --ignored`
after all four restores showed only ignored cache directories
(`.pytest_cache/`, `.ruff_cache/`, `__pycache__/*`) — the working tree matches
`0b7fd69` exactly.

## 3. Call path trace, tbot.app:main -> the fixed code

- `compute_flow`'s only caller anywhere in `src`/`scripts`:
  `src/tbot/web/api.py:4845`, inside the `market()` HTTP handler — confirmed
  by grep. This is the dashboard's on-demand `/api/market` endpoint, not part
  of `tbot.app:main`'s trading cycle, `build()`, or `rebuild_portfolio`. It
  runs fresh per HTTP request; nothing is persisted, so a restart carries no
  stale `FlowTable` state.
- `interval_flow` has **zero callers** anywhere in `src` or `scripts` —
  confirmed by grep (`grep -rn interval_flow src scripts` finds only its own
  definition and comments referencing it in `flow.py` itself). This means the
  two new `raise ValueError` guards added by this fix (chronological order,
  market-date match) cannot be reached from `main`, `build()`,
  `rebuild_portfolio`, or any cycle — they are dead code today, exactly as
  the fix's own commit message states, and I traced it independently rather
  than trusting that claim.
- Checked the two other importers of `tbot.compute.flow`
  (`src/tbot/compute/marketview.py`, `src/tbot/compute/contracts.py`): both
  import only `is_unusual`, untouched by this fix and unrelated to
  `interval_flow`/`compute_flow`.
- **Today's near-miss lesson applied**: a new `raise` that reaches
  `rebuild_portfolio`/boot would relaunch-crash-loop the live process. I
  traced every caller of the two new raises in `interval_flow` and found
  none in the boot/replay path (see above and section 4, where `build()` and
  `rebuild_portfolio` both ran clean against a real ledger). The change is
  safe by absence of a caller, not merely by "should be fine."
- **The second commit's own finding, independently checked**: `0b7fd69`
  claims the first commit's upstream/downstream note was false — that there
  is no dashboard reader for `flow.put_call_ratio` / `flow.call_premium_share`
  (the fields `compute_flow`'s fix actually touches). I checked this myself:
  `grep -n "put_call_ratio\|call_premium_share" src/tbot/web/static/index.html`
  finds one hit, `b.put_call_ratio` inside `renderPutCall(sm)`, called as
  `renderPutCall(ct.summary)` — `ct` is `/api/contracts`'s response, and
  `ct.summary` comes from `_put_call_summary()` (`api.py:2584`), a *separate*
  function from `compute_flow` (`api.py:4845`, feeding `/api/market`'s
  `flow.*` fields; `api.py:5141` uses `_put_call_summary` too — confirmed
  `compute_flow`'s output is never read by `_put_call_summary`). Grepping
  `index.html` for `call_premium_share` or `mk.flow` returns nothing. So the
  correction commit's MAJOR finding is real: the honesty fix in
  `compute_flow` is correct and mutation-proven, but nothing on the live
  dashboard currently renders `flow.put_call_ratio`/`flow.call_premium_share`
  today. That is a pre-existing wiring gap the fix commit's own message
  originally misdescribed and the second commit correctly narrowed to a
  docstring-only correction (`git diff b7b6a47 0b7fd69 -- src/tbot tests` is
  21 insertions, 0 deletions, all in `src/tbot/compute/flow.py` docstrings —
  confirmed myself, no behavioural diff). This does **not** block merge: the
  fix itself (unknown is not zero) is still correct, tested and reachable
  the moment a reader is wired up; the group's file scope
  (`src/tbot/compute/flow.py`, `tests/test_gex_flow.py`) correctly excludes
  wiring `index.html`.

## 4. Ledger replay (rebuild_portfolio, then build())

Copied the live ledger **once**, read-only source:
`sqlite3 "file:$HOME/.trading-bot/tbot.sqlite3?mode=ro" ".backup '<scratch copy>'"`.

- `rebuild_portfolio(conn, 2000.0)` against the copy: **OK** — no exception.
  Replayed to cash=1957.75, 14 open positions (my own `starting_cash` of
  2000 for this direct call; not the operator's real capital figure, just a
  probe value).
- `build(env={"TBOT_DATA_DIR": "<scratch fake data dir with the ledger
  copy>", "TBOT_DRY_RUN": "true"})` (same pattern `tests/test_app.py`'s own
  `app` fixture uses, `TBOT_DATA_DIR` mapped straight to `data_dir` via
  `ENV_OVERRIDES`, confirmed in `src/tbot/config.py`): **OK** — no exception,
  `Application` returned. Logged output showed the expected, *correct*
  safety behavior for replaying a real venue-fills ledger without a venue
  armed: "replayed 46 fills from the ledger: cash $957.75, 0 open", 3
  cross-venue fills correctly refused and reported (not silently absorbed),
  and "DESK HALTED AT BOOT" (`TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK` not set) —
  this is the documented, deliberate halt-on-ambiguous-venue behavior
  (`rebuild_portfolio`'s own docstring and the desk-halt log message), not a
  crash and not caused by this fix. `app.close()` succeeded.
- **Result: ok**, both rebuild_portfolio and build() completed without
  raising, confirming the two new `raise ValueError`s in `interval_flow`
  (unreachable per section 3) do not touch the boot/replay path.
- Ledger copy and the fake data dir deleted immediately after
  (`rm -f`/`rm -rf` on the scratch paths only, never touching
  `~/.trading-bot/tbot.sqlite3` itself, which was opened `mode=ro` for the
  one `.backup` command only).

## 5. Requirement zero — nothing may degrade the app

Both new `interval_flow` raises and the `compute_flow` `None`-return changes
sit on paths with **no trading-path caller** (`compute_flow`: dashboard-only
`/api/market`; `interval_flow`: no caller at all). No guard added here can
refuse a legitimate trade because none of this code is on the trade-decision
path — confirmed by the same grep trace in section 3, not asserted.

## 6. Working tree hygiene

`git status --porcelain --ignored` in my worktree, after all mutation
probes and the ledger replay, shows only ignored cache directories
(`.pytest_cache/`, `.ruff_cache/`, `__pycache__/*` under `src`/`tests`/
`scripts`) — no stray edits, no leftover ledger copy, no leftover probe
files. The live bot (`launchd ai.wybe.tbot`) was never touched; no order,
amend, cancel or preview was placed at Webull; `~/.trading-bot/tbot.sqlite3`
was opened only as `mode=ro` for one `.backup`.

## Verdict

- ruff: clean.
- Full suite: 5053 tests, 0 failures, 0 errors, 12 skipped.
- 5 regression tests added by this fix group, all independently
  mutation-proven (reinstate → fail → restore), 0 decorative.
- Call path traced from `tbot.app:main`: `compute_flow` reachable only from
  the dashboard's `/api/market` handler (read-only, no trading effect);
  `interval_flow` has no caller anywhere, so its new raises cannot reach
  `build()`, `rebuild_portfolio`, or any trading cycle — checked, not
  assumed, per today's near-miss lesson.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: **ok**, no exception either way.
- The second commit's correction of the first commit's false
  upstream/downstream claim (a nonexistent "dashboard flow panel") was
  independently re-verified true by grep, and the diff between the two
  commits is docstring-only — no behavioural change to re-test.

**safe_to_merge: true.**
