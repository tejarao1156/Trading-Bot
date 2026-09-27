# CR-3b verification — sell/buy fee floors in fill_oracle.py

Independent verifier. Did not author this code. Worktree HEAD detached at
`bf1e489` — "Fix CR-3b: fill_oracle's sell fee undercut what Webull actually
charged" — against `docs/audit/DESIGN-controlled-replay.md` §5, and against
`docs/audit/INVESTIGATIONS-2026-09-24.md` V4 and `docs/audit/fix-CR-3-verify.md`
§2, which this fix is a response to.

Scope: `research/controlled_replay/fill_oracle.py` (the fee-floor change only;
`replay_broker.py` is untouched by this commit — confirmed, `git log` shows
its last change is the original CR-3 commit `09dd516`), plus
`tests/test_the_replay_charged_no_fees.py` (rewritten) and the new
`tests/test_the_replay_charged_less_than_the_venue_did_on_a_sell.py`.

**Verdict: safe_to_merge = true.**

---

## 1. ruff and full suite — real numbers

```
ruff check src tests scripts   ->  All checks passed!
ruff check research            ->  All checks passed!
```

Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`,
counted from the junit XML's `<testsuite>` attributes (never from the summary
line):

```
tests=6004  failures=0  errors=0  skipped=10  time=482.8s
```

Matches the author's claimed numbers exactly (6004/0/0/10). No flakes this
run (unlike the CR-3 verifier's run, which had two unrelated, confirmed
environmental flakes — none recurred here).

---

## 2. Mutation-proof of every test this commit added or rewrote

Reinstated each defect directly in the worktree, ran the named test alone,
watched it fail, restored with `git checkout --`, confirmed `git status
--porcelain` clean after every round.

| test | mutation reinstated | result |
|---|---|---|
| `test_the_replay_charged_no_fees` (rewritten) | `_schedule_for`: `venue = 0.0 if venue_fee is None else venue_fee` (silently zero the venue add-on — the exact mutation `fix-CR-3-verify.md` §2 found the OLD assertion missed) | **FAILED as expected**: `assert 0.05 >= (0.0375 + 0.02)` is false. The CR-3b buy floor ($0.05) itself is what's exposed here: with the venue add-on zeroed, `natural=0.0375` but `floor=0.05`, so `buy_fees` returns `0.05` — still below the test's `0.0375+0.02=0.0575` bound. The rewritten assertion now genuinely discriminates the case the old one missed. |
| `test_the_replay_charged_less_than_the_venue_did_on_a_sell` (new) | removed the sell floor entirely (`sell_fees` reverted to its pre-CR-3b body, dropping `floor`/`max`) | **FAILED as expected**: `assert 0.06295... >= 0.08` is false — reproduces the exact ~$0.063/contract the commit message and the test's own docstring claim the un-floored model produces, which is below every measured SELL row (`$0.07`/`$0.08`) in V4. |
| `test_the_replay_charged_less_than_the_venue_did_on_a_sell_at_two_contracts` (new) | same mutation as above | **FAILED as expected**: `assert 0.12591... >= 0.16` is false — confirms the floor is genuinely per-contract (scales with size), not a flat per-fill add-on. |

After each mutation: `git checkout -- research/controlled_replay/fill_oracle.py`,
then re-ran all three tests together — **all pass restored**, `git status
--porcelain` empty.

All three tests are genuine, not decorative. The commit's stated purpose —
that `test_the_replay_charged_no_fees` previously passed even with the venue
add-on zeroed (`fix-CR-3-verify.md` §2's finding) — is directly falsified by
mutation: the new bound `regulatory_floor + MEASURED_VENUE_FEE_PER_CONTRACT`
(`0.0575`) sits strictly above the CR-3b buy floor alone (`0.05`), so zeroing
the venue add-on now fails the test exactly as the fix claims.

---

## 3. Numbers cross-checked against V4's own measurement

`docs/audit/INVESTIGATIONS-2026-09-24.md` V4 (`git log`/`git blame` not
checked — the file is untracked in this repo, consistent with the rest of
`docs/audit/` being scratch investigation output, not committed docs; content
read directly): "Venue `fees` arrays: 24 BUY rows at $0.05, 23 SELL at $0.07
and 1 SELL at $0.08 (refuter-found), total $2.89." This matches the new
constants exactly:

- `MEASURED_VENUE_BUY_FEE_FLOOR_PER_CONTRACT = 0.05` — equals V4's BUY figure
  exactly (all 24 rows were $0.05, so a floor at $0.05 is the true minimum,
  not an overstatement).
- `MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT = 0.08` — the *maximum* of V4's
  SELL rows ($0.07 x23, $0.08 x1), matching the task's instruction ("sell >=
  $0.08 per contract") and the module's own docstring citation of CLAUDE.md
  §2's cadence rule ("90th percentile, not the median... applied here to a
  fee instead of a cadence"). Using the max rather than the $0.07 median/mode
  is the conservative, CLAUDE.md-consistent choice.

Both floors are applied as `max(natural, floor)` **after** every other fee
component (regulatory schedule, commission, inferred venue add-on, SEC on
sells) — confirmed by reading `_FeeSchedule.buy_fees`/`sell_fees` — so a
config that already prices a fee above the measured floor is never reduced.
This is the correct pessimistic direction per CLAUDE.md §4 ("the simulator is
pessimistic by construction... charge fees the paper venue does not").

`src/tbot/broker/fees.py` (the real, production fee schedule — separate from
this research-only re-implementation, per the module's own "must never import
tbot" purity rule) is untouched by this commit and still carries
`MEASURED_VENUE_FEE_PER_CONTRACT = 0.0200`. This is correctly out of scope:
the task and the design (§5, group G3) both place this fee floor fix only in
`research/controlled_replay/fill_oracle.py`, the standalone replay harness's
pure fill model, not the live bot's own `SimulatedBroker`/`WebullBroker` path.

---

## 4. Design match, §5 rule 5, and requirement zero

- Design §5 rule 5 ("fees... never zero") is still satisfied, and the
  correction goes further: never below the venue's own measured maxima, per
  the task's explicit instruction. This is stated as a documented
  strengthening in the new docstring, not a silent reinterpretation.
- **Requirement zero (switch off ⇒ unchanged behaviour):** still trivially
  satisfied. `grep -rn "controlled_replay" src/ scripts/` returns nothing —
  this fix adds no new caller and the code it touches
  (`research/controlled_replay/fill_oracle.py`) still has zero callers
  anywhere in `src/` or `scripts/`. The live trading path cannot be affected
  by this commit; there is no switch to test because there is nothing live to
  switch, exactly as the CR-3 verifier found for the original commit.
- Purity preserved: `grep -n "import tbot" research/controlled_replay/fill_oracle.py
  research/controlled_replay/replay_broker.py` returns nothing — the module
  still never imports `tbot`, matching its own docstring's rule.

---

## 5. Call-path trace: Webull DATA credentials → any order call

- `grep -rn "webull\.trade\|TradeClient\|import webull" research/controlled_replay/`
  — no hits.
- `grep -rn "\.submit(\|place_order\|preview_order\|cancel_order" research/controlled_replay/`
  — no hits (the module contains no broker/order-submission code at all —
  it is the pure fee/fill pricing function only).
- `grep -rn "controlled_replay" src/ scripts/` — no hits, so there is no path
  from `tbot.app:main` into this code in this commit, and therefore no path
  from Webull DATA credentials into it either. Unchanged from the CR-3
  verifier's finding; this commit does not touch that boundary.

---

## 6. Ledger replay (`rebuild_portfolio`, then `build()`)

Copied `~/.trading-bot/tbot.sqlite3` **once**, source opened
`mode=ro` (`sqlite3.connect("file:...?mode=ro", uri=True)`) and
`Connection.backup()`'d into a scratch-only copy under
`/private/tmp/.../scratchpad/cr3b_ledger_replay/home/.trading-bot/` — never
under the repo tree or `.claude/worktrees/`. `HOME` was pointed at that
scratch directory (and `TBOT_DATA_DIR` set to match) **before** `tbot` was
imported, since `tbot.config`'s `DEFAULTS["data_dir"]` resolves
`os.path.expanduser("~")` at module-import time. Ran with this worktree's
`src` first on `sys.path`:

```
tbot module file: .../wf_7fb651a1-aa5-7/src/tbot/__init__.py   (this SHA)
COPIED ledger read-only -> .../cr3b_ledger_replay/home/.trading-bot/tbot.sqlite3 (159666176 bytes)
rebuild_portfolio OK: cash=999934.51 open_positions=0
build() OK: Application config symbol= TSLA
LEDGER_REPLAY_RESULT: ok
```

No traceback. `build()` internally re-ran `rebuild_portfolio` against the
same scratch copy (log: "replayed 50 fills from the ledger: cash $934.51, 0
open") and correctly **refused rather than raised** the three known
2026-09-22 cross-venue phantom simulator fills ("replay skipped 3 cross-venue
fill(s)... reconcile by hand"), then correctly halted the desk at boot
("DESK HALTED AT BOOT... this ledger records fills at webull... a simulator
running against it would write fills that never happened") — matching
`rebuild_portfolio`'s documented contract exactly, and matching the CR-3
verifier's own finding on the same rule.

No live `.env` was read: log confirmed `no SUPABASE_DB_URL`,
`no Pyth key configured`, `no OPENROUTER_API_KEY`. No `TBOT_ALLOW_WEBULL*` was
present in this shell's environment at any point (`env | grep -i
"WEBULL\|SUPABASE\|OPENROUTER\|TBOT_"` returned nothing before starting), and
the script additionally strips any such key from its own environment dict
before calling `build()`.

**Result: ok.**

Deleted the copy immediately after (`rm -rf .../scratchpad/cr3b_ledger_replay/home`);
confirmed gone (`find ... -name "*.sqlite3"` returned nothing). Live ledger
was opened `mode=ro` only, never for write. Live ledger's size before
(159,629,312 bytes, 21:30) and after this verification (unchanged file,
confirmed via a later `ls`) reflects only the live bot's own normal continued
activity — its `/api/health` endpoint answered 200 throughout.

---

## 7. Safety checklist

- Never touched launchd, `.env`, or any plist.
- Never resumed a stopped/paused process; the full-suite pytest process was
  briefly paused by `bot_guard` under heavy concurrent-worktree load (peak
  `uptime` load average ~25 on an 8-core host) and left alone until it
  resumed on its own.
- Live ledger opened `mode=ro` only; copy made once, deleted before
  finishing (§6).
- No socket/network code anywhere in `fill_oracle.py` (pure computation,
  confirmed by reading — no imports of `socket`, `requests`, `httpx`, etc.).
- `git status --porcelain --ignored` at the end of this worktree shows only
  this report file plus ignored `__pycache__`/`.pytest_cache`/`.ruff_cache`
  directories — no stray scratch files left in the worktree; the ledger copy
  and its scratch directory were deleted, not left behind.
- Never merged, rebased onto `base_tsla`, pushed, or moved any branch.

---

## 8. Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` / `research` | clean |
| Full suite (junit XML, not a summary line) | 6004 tests, 0 failures, 0 errors, 10 skipped |
| Mutation-proof, 3/3 new/rewritten fee tests | genuine — all fail on the reinstated defect, pass restored |
| Numbers vs. V4's measured ledger rows | buy floor ($0.05) matches all 24 measured BUY rows; sell floor ($0.08) matches the measured maximum of 23x$0.07 + 1x$0.08, per CLAUDE.md §2's "max, not median" rule |
| Design match (§5 rule 5) and requirement zero | matches; still zero call sites in `src/`/`scripts/`, so trivially unaffects the live path |
| Webull DATA → order call path | none exists; module still never imports `tbot`, contains no submit/order code |
| Ledger replay (`rebuild_portfolio`, `build()`) | ok, no raise, copy deleted |
| Safety checklist | clean |

**safe_to_merge = true.**
