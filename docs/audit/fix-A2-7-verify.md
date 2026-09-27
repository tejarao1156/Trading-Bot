# Fix A2-7: independent verification

- Verifier: independent, not the author.
- Commit checked out detached: `8c484c0`. Parent is `a33da6e`; base is `617604c`.
- Claimed scope: survivors[75, 82] in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
  - **75:** `week_table` kept only `q.volume > 0`. A vendor-blank volume (`volume_known=False`, substituted as 0.0) therefore became a hidden hard constraint on the engine universe, `MarketView.rows`.
  - **82:** `ExpiryRow.net_gex` summed nothing to `0` when no row in an expiry could be priced, and the dashboard printed that as "$0.0M". It also filtered on `open_interest > 0` instead of `open_interest_known`.
- Diff `617604c..8c484c0`:
  - `src/tbot/compute/contracts.py`
  - `src/tbot/compute/marketview.py`
  - two new test files, 8 tests between them.

## Verdict: SAFE TO MERGE

Every check below was run, and none failed. No blocking items are open.

## 1. Lint and full suite (run, not read)

- `ruff check src tests scripts`: **All checks passed** (rc=0).
- Full suite: `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, counted from the junit XML rather than the summary line.
  - **tests=3943, failures=0, errors=0, skipped=9.** Time 146.4 s, rc=0.
  - My first attempt wrote to a junit path that other agents in the shared scratchpad were also writing to. I killed it and re-ran to a unique path. These numbers come from the re-run.

## 2. Mutation proof of every added test

Method: apply one mutant, run all 8 new tests through junitxml, then restore. After every mutant I checked the sha256 of both source files; the restore was confirmed each time (`RESTORED OK True`).

**Two groups of tests:**
- **Reinstating the defect:** T1 is `test_an_unknown_volume_contract_reaches_the_ranker` and G1 is `test_an_expiry_with_no_priceable_gex_row_is_unknown_not_zero`. Restoring both source files from `617604c` makes T1 and G1 fail.
- **Guarding over-correction:** the other six tests pass on the old code. That is expected, because the old code did not over-correct. Each one is proven by its own mutant in the table.

| # | Mutant (defect reinstated) | Target test | Result |
|---|---|---|---|
| M1 | `build_view` passes `admit_unknown_volume=False` (defect 75) | `test_an_unknown_volume_contract_reaches_the_ranker` | KILLED |
| M2 | `q.volume > 0 or admit_unknown_volume` (also admits a *published* zero) | `test_a_published_zero_volume_is_still_left_out_of_the_book` and `test_a_fully_published_book_yields_the_same_universe_as_before` | both KILLED |
| M3 | default `admit_unknown_volume=True` (the dashboard's "busiest" table admits blanks) | `test_the_busiest_table_still_ranks_only_what_traded` | KILLED |
| M4 | `_net_gex` returns `float(sum(priced))`, never None (defect 82) | `test_an_expiry_with_no_priceable_gex_row_is_unknown_not_zero` | KILLED |
| M5 | `open_interest >= 0` changed to `> 0` (a published zero open interest no longer counts) | `test_an_expiry_that_is_measured_flat_still_reads_zero` | KILLED |
| M6 | all-or-nothing: any unpublished open interest makes the whole expiry None | `test_one_unpublished_open_interest_does_not_blank_the_whole_expiry` | KILLED |
| M7 | gate on `volume_known` as well as `open_interest_known` | `test_an_unknown_volume_does_not_unprice_a_row_whose_open_interest_is_published` | KILLED |
| M8 | gate on `volume_known` instead of `open_interest_known` | the same test (G1 also fails) | KILLED |

- **8 of 8 added tests guard their mistake: each fails under its named mutant. 0 are decorative.**
- **Requirement zero is covered in both directions:**
  - The widening itself is proven by T1 and G1.
  - The six tests that stop it widening too far are each proven against the over-correction they name.

## 3. Call path from `tbot.app:main` to the fixed code

Traced in the source at `8c484c0`.

**Trading path (fix 75)**

1. `app.main` (app.py:4779) calls `_serve` or `_run_loop` (app.py:4963 and 5057).
2. `_supervised` runs `run()` under the Supervisor. That calls `Application.run` (app.py:1243).
3. `Application.run` calls `run_once` (app.py:954), which calls `self.engine.tick(at)` (engine.py:797).
4. At engine.py:1242, `tick` calls `self.propose(snapshot, clusters, result)`. The call sits inside `try/except Exception`, so a failure here cannot raise out of the cycle.
5. `propose` is `_make_proposer(...).propose` (app.py:3108 and 3140, wired at app.py:4704).
6. `propose` calls `publish_view` (app.py:3154, defined at 2125), which calls `build_view` (app.py:2169).
7. `build_view` calls `week_table(..., admit_unknown_volume=True)` (marketview.py:864).
8. That table becomes `MarketView.rows`, which `affordable_funnel` reads (marketview.py:586).
9. `affordable_funnel` feeds `_candidate_universe` (app.py:3000) and the lab: `view.affordable` at lab.py:2446 and `view.rows` at lab.py:2393, reached through the `publish_view` hook at app.py:1371-1375.

**Dashboard path (fix 82)**

1. `create_app` serves `GET /api/contracts` (api.py:4466).
2. The handler calls `forward_table` (api.py:4476), which calls `_net_gex` (contracts.py:213).
3. The value is returned as `"net_gex"` (api.py:4526).
4. `index.html:2731` renders it with `mm()`, which prints an em dash for null (index.html:588).

**Other callers and readers**

- The other four `week_table` callers (api.py:1188, 4031, 4475 and 4648) do not pass the new flag. They keep the old behaviour, which is correct for a table ranked by volume.
- Nothing else reads `ExpiryRow.net_gex`. The `net_gex` at decision.py:418 belongs to `GammaRegime`, a different type.

**Upstream and downstream in sync**

- **Writer:** the chain fetch, which runs in `engine.tick` once per trading cycle (`cycle_seconds`). `/api/contracts` recomputes `forward_table` on every request.
- **Reader:** the engine's candidate universe and the lab. The result is visible in the dashboard's per-expiry table.
- **Restart:** nothing is persisted. Both values are recomputed from the snapshot, so a restart changes nothing.
- **Venue:** the fix does not depend on the venue. It reads only the chain vendor's `volume_known` and `open_interest_known` flags.
- **Where `volume_known=False` comes from:**
  - `nasdaq_chain` (disabled by default), `yahoo_chain`, `webull_quotes`, and the Cboe parser's `_known`.
  - `quote_overlay` does not overwrite volume.
  - The legs built at `broker/webull.py:3004` are order legs, not chain quotes.
- **How the ranker treats a newly admitted unknown-volume row:**
  - It arrives with `vol_oi == 0.0`.
  - `flow_baselines` drops it from the baseline (decision.py:238).
  - It lands on the lowest flow rung, 0.55 ("quiet"). That is the conservative direction.
  - It must still pass R3 and every other gate.
- **Crash risk:** no consumer of `ContractRow.volume` divides by it.

## 4. Ledger replay

- The live ledger was copied once. The source was opened with `mode=ro` and copied with the SQLite backup API.
- The replay ran from this worktree's `src`, confirmed through `tbot.__file__`. Network sockets were blocked and `TBOT_DATA_DIR` pointed at the copy.
- **`rebuild_portfolio`: OK.** 46 fills replayed; cash $957.75; 0 open positions.
- **`build()`: OK.** It restored 26 lessons and closed cleanly. The live `lessons.json` is unchanged.
- The boot log also shows two things that were already there before this fix and are unrelated to it:
  - "DESK HALTED AT BOOT", because the harness has no venue adapter.
  - Refusal lines for cross-venue fills.
  Neither goes through `contracts.py` or `marketview.py`.
- The copy (`<worktree>/replay_data/`) was **deleted** afterwards.

## 5. Live-data run

Not required. I ran it because passing tests on a fixture is not evidence that the code works on live data.

- **Fetch:** one read-only GET of the public Cboe delayed TSLA chain, parsed with this worktree's `parse_cboe`.
- **The book:** snapshot 2026-09-23 03:42:33Z, asof 2026-09-22, spot 379.15, 4,612 quotes.
  - `volume_known=False`: 0 rows.
  - `volume == 0`: 2,186 rows.
  - `open_interest_known=False`: 0 rows.
- **Universe:** `build_view(...).rows` returned 869 rows. The legacy filter also returned 869, **in identical order**. There were 185 affordable candidates at a $800 cap.
- **Forward table:** 11 expiries, none of them None, and **none differ from the pre-fix expression**.
- **Conclusion:** on today's live Cboe book, which is the source the bot runs on, the fix changes nothing. That shows requirement zero on live data. The fix only changes output when a vendor blanks volume or open interest.
- **Not fetched:** Nasdaq. Its robots.txt disallows automated access, and the code disables it by default.
- **Live bot:** `/api/contracts` was read read-only. All 11 expiries showed a non-zero `net_gex`; that endpoint is still serving the old code.

## 6. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not touched. No `.env` or plist was read or edited.
- The ledger copy, the caches and the scratch scripts were deleted.
- HEAD is detached at `8c484c0`. `git status --porcelain --ignored` shows only this notes file.
- **Where these notes are:** writing to the shared-checkout path was refused, because this agent is isolated in its worktree. The notes are therefore in the worktree copy at `docs/audit/fix-A2-7-verify.md`.
