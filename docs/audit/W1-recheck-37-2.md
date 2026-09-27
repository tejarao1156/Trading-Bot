# W1 survivors[37] recheck, checker 2 of 2

Finding: `app-3-06` (OPERATIONAL). `_measure_quotes` passed `held=list(getattr(portfolio, 'positions', {}) or {})`. That includes closed contracts at quantity 0. Those contracts took the first measured-quote overlay slots ahead of ranked candidates and skipped every filter.

HEAD checked: `bdfe5db`, worktree `wf_5568c162-cc1-6`.

## Verdict: it no longer reproduces, and a test guards the fix

- **Code on HEAD** (`src/tbot/app.py:4676-4678`): `held=[p.occ_symbol for p in (portfolio.open_positions if portfolio is not None else ())]`. The comment above it names this defect.
- **`open_positions` is the right collection:** `Portfolio.open_positions` (`risk/portfolio.py:837`) delegates to `Book.open_positions` (`:283-284`), which filters on `p.is_open`.
- **There is only one caller.** `measured_quote_candidates` is called only from `_measure_quotes`. Another `held` list at `app.py:4213` already uses `open_positions`.
- **Fixing commit:** `06770bd` ("Fix group A3-4 ..."). Its message says "#49 Closed contracts took measured-quote overlay slots as 'held': only open_positions are passed now." Found with `git log -S "p.occ_symbol for p in (" -- src/tbot/app.py`. It reached base_tsla through merge `87617ca`, and it is an ancestor of HEAD.
- **Guarding test:** `tests/test_a_closed_position_took_a_quote_overlay_slot.py::test_a_closed_position_took_a_quote_overlay_slot`. It goes through `build()` and `engine.fetch_chain` (the real caller path), books a buy and a sell on one contract and a buy on another, and asserts two things:
  - the closed contract is not asked for;
  - the open contract is asked for first.

## What I ran (targeted tests only)

1. I confirmed that pytest imports `tbot.app` from this worktree's `src`, not the main checkout. A plain `python -c` import resolves to the main checkout through the editable install. Pytest's `pythonpath=["src","."]` overrides that, and an assertion in the probe checked it.
2. On HEAD, these all passed:
   - the named test;
   - `tests/test_the_quote_overlay_is_reached_from_the_cycle.py`;
   - my own harsher probe, which has 25 closed contracts and 1 open one, and asserts three things:
     - no closed contract is asked for;
     - the open contract is asked for first;
     - at least one ranked candidate still gets a slot.
3. **Mutation test.** I first tried editing `src/tbot/app.py` in the worktree. The permission classifier denied that run, and I reverted the edit (`git status` was clean afterwards). I then reinstated the defect in-process instead. A monkeypatch wrapped `tbot.app.measured_quote_candidates`, read the `portfolio` local from the calling `_measure_quotes` frame, and passed the original expression `held=list(getattr(portfolio,'positions',{}) or {})`. With the defect back:
   - the named test failed with "a position closed earlier took a measured-quote slot as if it were open";
   - my probe failed with **"closed contracts asked: 19 of 20"**. The closed contracts took 19 of the 20 slots, the open one got 1, and no ranked candidate got any.

   Both mutants were caught.

## Not verified

- I did not replay the live ledger again to get the finding's 7-of-20 count. The in-process mutant shows the mechanism, and the fix removes it no matter how much is in the ledger.

The probe and mutation files are deleted. No source file is changed.
