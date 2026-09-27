# W1 survivors[37] recheck, checker 1 of 2

**Finding:** app-3-06 (OPERATIONAL). `_measure_quotes` passed
`held=list(getattr(portfolio, 'positions', {}) or {})`. `Portfolio.positions`
keeps closed contracts at quantity 0, so closed contracts took the first
measured-quote overlay slots (group 1 of `measured_quote_candidates`), ahead of
every ranked candidate and with no filters applied.

**Verdict: this no longer reproduces on HEAD (bdfe5db). The fix is guarded by a test, and the test catches the defect when it is put back.**

## What HEAD does

`src/tbot/app.py:4666-4678`, inside `_measure_quotes`:

    held=[p.occ_symbol for p in (
        portfolio.open_positions if portfolio is not None
        else ())])

- `Portfolio.open_positions` (`src/tbot/risk/portfolio.py:837`) delegates to
  `Book.open_positions` (`:283`). That filters on `is_open`, which is
  `quantity != 0` (`:189`).
- Only this call site calls `measured_quote_candidates(` in `src/`.
- `dashboard.portfolio = engine.portfolio` (`app.py:5003`). So the test,
  which fills `app.engine.portfolio`, drives the same object the caller reads.

## The commit that closed it

`06770bd` "Fix group A3-4: eighteen audit findings ...", item #49: "Closed
contracts took measured-quote overlay slots as 'held': only open_positions are
passed now." `git log -S "portfolio.open_positions if portfolio is not None"`
returns only this commit. It is an ancestor of HEAD.

## The guarding test

`tests/test_a_closed_position_took_a_quote_overlay_slot.py::test_a_closed_position_took_a_quote_overlay_slot`

It goes through `build()` and the real `engine.fetch_chain`. It books a buy
and a sell of `TSLA260911C00400000`, which closes that contract. It then opens
`TSLA260911C00405000`. Both contracts are priced above the cap, so only the
"held" group can list them. The test asserts two things:

- the closed contract is not requested;
- the open contract is requested first.

This is the regression test the finding asked for.

## Evidence (run in the worktree, targeted test only)

1. On HEAD, unmodified: `1 passed`.
2. Mutation: I put the original line back,
   `held=list(getattr(portfolio, 'positions', {}) or {})`. Result: **FAILED**.
   - Assertion message: `a position closed earlier took a measured-quote slot as if it were open`
   - Symbols requested: `['TSLA260911C00400000', 'TSLA260911C00405000', ...]`.
     The closed contract was requested first. This is the defect exactly as
     reported.
3. I restored `app.py` with `git checkout`. The worktree is clean afterwards.

## Not verified

- I did not replay the live ledger. The bot running on this machine might be
  on an older build than `06770bd`. I did not check which commit it runs.
- The full suite was not run, as this task instructed.
- This file is in the worktree
  (`.claude/worktrees/wf_5568c162-cc1-5/docs/audit/`). The isolation guard
  blocked writing it to the shared checkout's `docs/audit/`.
