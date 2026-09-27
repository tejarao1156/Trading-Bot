# Fix group A-3: independent verification

- **Commit verified:** `0f4cf72`, which sits on `bc09501`, which sits on base `4dc7d6e` (`base_tsla`)
- **Claims to fix:** BLIND-RUN-A-2026-09-22 survivors [41, 71]. Both are MONEY: the opening drive chose a contract under its budget and then offered over it.
- **Files changed against base:** `src/tbot/app.py`, `src/tbot/compute/opening_drive.py`, and one new test file, `tests/test_the_drive_chose_under_its_budget_and_offered_over_it.py` (11 tests).
- **Verifier:** independent. I did not write this fix. Everything below comes from running the code, not from reading the commit message.
- **Where this file is:** the harness refused a write to the shared checkout's `docs/audit/`, so this file is in the verifier's worktree at the same relative path.

## Verdict

**safe_to_merge: TRUE.** No blocking finding is open. There is one change in live behaviour the operator should know about before the merge (§6).

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from junitxml | **3,910 tests, 0 failures, 0 errors, 9 skipped** |
| New tests proven by mutation | **11 of 11** fail under a reinstated defect or an over-refusal mutation |
| Decorative tests | **0** |
| Call path from `tbot.app:main` | traced and reached (§3) |
| Live-ledger replay, `rebuild_portfolio` then `build()` | **OK**, and it matches the live API to the cent (§4) |
| New `raise` statements | none. The only `raise` lines in the diff are in comments. No boot, replay or rebuild path reaches the changed code. |

## 1. Lint and suite

- The suite ran from the worktree with `PYTHONPATH=src:.`. I confirmed `tbot.__file__` resolves to the worktree and not to the main checkout's editable install.
- Command: `-m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`
- Counts were parsed from the junitxml: tests=3910, failures=0, errors=0, skipped=9.
- These match the author's claim of 3,910 / 0 / 0 / 9.
- `ruff check src tests scripts` is clean.

## 2. Mutation proof of each added test

Setup:
- Each mutation was applied to a scratch copy of `src` and `tests`, so the running full suite was not disturbed.
- The new test file was run under each mutation with junitxml, and the copy was then restored.
- The baseline on the copy was 11 tests with 0 failed.

### Defect reinstated → tests that fail

| mutation | failing tests |
|---|---|
| ORIG: desk `$250` `max_cost` + no `budget` + no `offered` (the shipped defect) | shifted_limit_cannot_exceed, drawn_down_picked_r2_would_refuse, handed_the_desks_whole_live_cap, ranked_a_contract_it_would_refuse, still_capped_when_selection_could_not_price_it |
| Backstop `max_cost` back to the desk cap | still_capped_when_selection_could_not_price_it |
| Backstop `max_cost` dropped | still_capped_when_selection_could_not_price_it |
| App does not pass `offered=` (the bc09501 shape: filter after ranking) | ranked_a_contract_it_would_refuse |
| `select_contract` ignores `offered` | ranked_a_contract..., select_contract_ranks_on_the_offered_price |
| `offered` filter NaN-unsafe (the `isfinite` check dropped) | select_contract_ranks_on_the_offered_price |
| `drive_budget` without the fraction (`min(lab, live_cap)`) | still_buys_the_contract_its_lab_fraction_affords, takes_the_lab_fraction_of_the_live_cap_too, handed_the_desks_whole_live_cap |
| App composes `min(lab_budget, affordable_cap)` | handed_the_desks_whole_live_cap |
| `drive_budget` NaN-unsafe argument order | takes_the_lab_fraction_of_the_live_cap_too |
| App budget = `lab_budget` only (live equity ignored) | drawn_down_picked_r2_would_refuse, handed_the_desks_whole_live_cap |
| `select_contract` ignores `budget` | drawn_down_picked_r2..., still_buys_..._lab_fraction_affords, handed_the_desks_whole... |
| `budget` replaces `lab_budget` in select (can loosen) | budget_argument_can_only_tighten |
| NaN-unsafe `min` order in select | budget_argument_can_only_tighten |
| App omits `budget=` | drawn_down_picked_r2..., handed_the_desks_whole... |
| Selection-None diagnostic lost (generic message) | shifted_limit_cannot_exceed |
| Backstop diagnostic lost ("above fair value") | still_capped_when_selection_could_not_price_it |

### Requirement zero: over-refusal mutations → tests that fail

| mutation | failing tests |
|---|---|
| Backstop `max_cost=budget*0.9` | inside_the_lab_budget_still_trades, handed_the_desks_whole... |
| `offered` filter refuses everything | inside..., unshifted_drive_is_untouched, handed..., ranked..., select_contract_ranks... |
| `offered` filter at `budget*0.9` | inside..., handed... |
| `drive_budget` fixed at $100 | 8 of 11 |
| An unpriceable (None) contract is refused instead of judged on its ask | select_contract_ranks_on_the_offered_price |
| Live fraction squared | 8 of 11 |

### Per-test result

Every one of the 11 tests fails under at least one mutation that reinstates the defect it names, or that over-refuses in the direction it protects.

| test | killed by |
|---|---|
| `test_a_shifted_drive_limit_cannot_exceed_the_lab_budget` | ORIG, diag-lost |
| `test_a_shifted_drive_limit_inside_the_lab_budget_still_trades` | R backstop 0.9, R offered tight |
| `test_an_unshifted_drive_is_untouched_by_the_budget_fix` | R offered refuses all |
| `test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse` | ORIG, budget=lab only, app omits budget |
| `test_a_drawn_down_float_still_buys_the_contract_its_lab_fraction_affords` | drive_budget no-fraction, select ignores budget |
| `test_the_drive_budget_takes_the_lab_fraction_of_the_live_cap_too` | no-fraction, NaN order |
| `test_the_drive_budget_argument_can_only_tighten_the_lab_budget` | budget replaces lab, NaN order |
| `test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap` | app min(lab, cap) (**unique killer**) |
| `test_the_drive_ranked_a_contract_it_would_refuse_at_its_offered_price` | app omits `offered=` (**unique killer**) |
| `test_select_contract_ranks_on_the_offered_price_not_the_recorded_ask` | offered NaN-unsafe, select ignores offered |
| `test_the_offered_price_is_still_capped_when_selection_could_not_price_it` | backstop desk cap / none / diag lost |

Result: **11 mutation-proven, 0 decorative.**

One claim has no test. No test proves that `_offer`'s `try/except` keeps `propose` alive when `reprice` or `entry_limit` raises. The code does catch `Exception` and return None, and I read that directly. Engine.tick also catches a raising `propose`, but at the cost of dropping every intent that cycle. This is a small coverage gap and does not block the merge.

## 3. Call path from the entry point

1. `tbot.app:main` (app.py:4779)
2. `build()` (app.py:3724) calls `Engine(..., propose=_make_proposer(config, dashboard, drive_log))` (app.py:4704). `dashboard.portfolio = engine.portfolio` is at app.py:4712.
3. `_run_loop` / `_serve` → Supervisor `run()` → `Application.run` (app.py:1243) → `run_once` (app.py:954) → `self.engine.tick(at)` (app.py:1057)
4. `Engine.tick` (engine.py:761) → `self.propose(snapshot, clusters, result)` inside a try (engine.py:1206)
5. `propose` (app.py:3140) → `_opening_drive_intents(...)` when `drive_log is not None` (app.py:3237)
6. `_opening_drive_intents` → `drive_budget(config, affordable_cap(config, state.portfolio, state.marks))` (app.py:2657) → `select_contract(..., budget=budget, offered=_offered)` (app.py:2690) → `entry_limit(rp, mark, max_cost=budget)` → `OrderIntent.limit_price` → risk rules → venue

Other facts about the call path:
- `affordable_cap` gets the same arguments as the news path's call at app.py:3270.
- The only callers of `select_contract` and `drive_budget` in `src` and `scripts` are the ones above. The mentions in `learning/backfill.py`, `volatility.py` and `config.py` are prose only.
- Nothing on the boot, replay or rebuild path reaches the changed code.

Upstream and downstream:
- **Writer:** `propose` recomputes the budget on every 60-second tick.
- **Reader:** the select filter and the `entry_limit` cap. Refusals go to `result.errors` and show in the cycle log.
- **Restart:** nothing is persisted. The budget is recomputed from the rebuilt book, and §4 shows the rebuilt book gives the same figure.
- **Venue:** there is one engine book (webull), which both the budget and R2 read.

## 4. Live-ledger replay

How the copy was made and run:
- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** into the worktree with the sqlite backup API, 119,316,480 bytes including WAL content.
- The copy was run under the worktree code with cwd = the worktree, so no `.env` was loaded.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set present-but-empty, and `_WEBULL_ARMED_AT_START` was forced False.
- `socket.connect` was blocked. Four outbound connects to 443 were attempted during `build` and all were refused.
- The copy was **deleted** afterwards.

Results:
- **`rebuild_portfolio`: OK.** Starting 1000.0, cash 957.75, float_equity 847.7191, 0 open.
- **`build()`: OK.** 46 fills replayed, cash $957.75, 0 open. The pre-existing "replay skipped 3 cross-venue fills" error and "DESK HALTED AT BOOT" message both appeared. The halt is expected with the venue disarmed, and neither comes from this change.
- **The book matches the live API to the cent.** `/api/account` (read-only curl) reports cash 957.75, reserve 110.03, float_equity 847.719137. The replay gives the same.
- **Budget on this book:** `affordable_cap` = 211.93, `lab_budget` = 125.00, `drive_budget` = **105.96**.

## 5. The same probe run on three versions, on the replayed live book

The real proposer was run on the Cboe fixture at 09:47 with a +0.50% open:

| version | unshifted mark | shifted mark 1.40 |
|---|---|---|
| base `4dc7d6e` | buys TSLA260909C00410000 @ 1.09 | **buys it @ 1.43 ($143, over the $125 lab budget: the defect reproduced)** |
| `bc09501` | buys @ 1.09 | refused: "shifted limit $143.00 is over the drive's $125.00 budget" |
| `0f4cf72` (this group) | **no intent**: no contract in band inside $105.96 | no intent |

## 6. For the operator (not blocking)

On today's live book the drive's budget becomes **$105.96, down from $125**. This is because commit 2 applies the lab fraction to the live float equity ($847.72) as well as to the declared capital.

Consequences:
- On the fixture, the $109 contract that base and bc09501 would buy on an unshifted mark is no longer bought on this book.
- The test named `test_an_unshifted_drive_is_untouched_by_the_budget_fix` holds only on a fresh book at the declared float. On the live book the unshifted drive *is* tightened.
- The commit discloses the $400-float cost and says that "at the declared float this is exactly lab_budget". It does not say that the live book is not at the declared float today.

Why I do not block on it:
- It is conservative: it only tightens, and it can never loosen past `lab_budget` or R2.
- It matches `lab_budget`'s own docstring, which defines the budget as "a fraction of the desk's per-contract cap", and the desk's cap on this book is $211.93.
- It still sizes at half of what R2 would allow.

It is still a sizing policy change that takes effect at the next open, so the operator should know it before merging. If the operator wants $125 back while the float is drawn down, the one-line change is in `drive_budget` (`opening_drive.py`), and `test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap` would then need to be revisited.

## 7. Hygiene

The following were all deleted:
- the worktree ledger copy, `.ruff_cache` and every `__pycache__`
- the scratch mutation copy and the probe files

After cleanup, the only untracked file in the worktree is this notes file. Nothing was merged, pushed or rebased. The live bot was never touched beyond read-only GETs, and no order was placed, cancelled or previewed.
