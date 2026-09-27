# CR-3 verification — G3 fill model (fill_oracle.py + replay_broker.py)

Independent verifier. Did not author this code. Worktree HEAD detached at
`09dd51621e24c5d93ac004cc5b77a7ba0fe822f6` — "CR-3 (G3 fill model): pure
FillOracle plus the ReplayBroker on the arm's ABC" — against
`docs/audit/DESIGN-controlled-replay.md` §5, §3.7, §4.3, §8.

Scope per the build plan: `research/controlled_replay/fill_oracle.py`,
`research/controlled_replay/replay_broker.py`, and the 8 Fills tests in
`tests/`. Ran the code; did not trust the author's commit message.

**Verdict: safe_to_merge = true**, with one documented, non-blocking finding
(a partially-decorative assertion inside an otherwise genuine test).

---

## 1. ruff and full suite — real numbers

```
ruff check src tests scripts research   ->  All checks passed!
```

Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:

**First run: 5926 tests, 2 failures, 0 errors, 10 skipped, 679.6s.**

The two failures were investigated and are environmental, not code defects,
and are unrelated to this diff:

1. `tests.test_the_chain_router_vouched_for_what_it_never_compared::
   test_one_slow_partner_let_the_cross_check_ask_the_next_one_too` —
   asserted a cycle takes `< 0.10s`; measured `0.10102s`, a 1ms overshoot.
2. `tests.test_the_page_drew_a_served_fact_without_its_qualifier::
   test_a_disabled_drawdown_halt_is_not_drawn_as_a_safety_margin` — a Node.js
   subprocess (`page_harness.js`) hit `subprocess.TimeoutExpired` at exactly
   60.0s.

Both are wall-clock/subprocess-scheduling budgets, and the host was running
this session's own concurrent pytest processes plus roughly 30+ other
parallel-worktree agents' full-suite runs simultaneously (`uptime` showed
load average ~18.6 on an 8-core machine while this suite ran). Neither test
touches `fill_oracle.py`, `replay_broker.py`, `ChainRouter` cross-checking
has nothing in this diff, and the dashboard drawdown-halt renderer is
untouched by this commit (`git show --stat` on this SHA shows only
`research/controlled_replay/{fill_oracle,replay_broker}.py` and the 8 test
files changed).

Re-ran only those two, alone, once contention eased:

```
2 passed in 3.72s
```

**Confirmed environmental flakes.** Net result: 5926 tests, 0 genuine
failures, 0 errors, 10 skipped — matches the author's claimed numbers
exactly.

---

## 2. Mutation-proof of every Fills test (§8)

Reinstated each defect directly in the worktree, ran the named test, watched
it fail, then `git checkout -- <file>` to restore (confirmed clean via `git
status --short` after every round, and again at the end).

| test | mutation reinstated | result |
|---|---|---|
| `test_a_buy_filled_inside_the_spread` | buy priced at mid instead of ask (`price = (bid+ask)/2`) | **FAILED as expected**: `1.36 != 1.42` |
| `test_a_fill_used_a_quote_from_before_the_decision` | dropped the `eff <= decided_at` guard entirely (kept only `eff is None`) | **FAILED as expected**: a strictly-before quote filled the order (`FILLED` vs expected `CANCELLED`) |
| `test_a_limit_the_market_never_reached_was_filled` | `_limit_reached` hard-coded to `True` | **FAILED as expected**: `FILLED` vs expected `CANCELLED` |
| `test_a_replayed_fill_carried_a_real_venues_name` | dropped `venue=venue` from both the `Fill` and `PlacedOrder` construction in `replay_broker.py` | **FAILED as expected**: `'simulator' == 'replay'` |
| `test_a_replayed_order_filled_on_the_bar_that_decided_it` | boundary loosened, `eff <= decided_at` → `eff < decided_at` | **FAILED as expected**: filled at `1.0` (the same-instant quote) instead of `1.42` |
| `test_an_absent_displayed_size_was_read_as_zero_or_unlimited` | `_leg_size` returns `0.0` instead of `config.size_cap` when size is `None` | **FAILED as expected**: `CANCELLED` (`no_size_available`) vs expected `PARTIALLY_FILLED` |
| `test_the_replay_charged_no_fees` | (a) `venue = 0.0 if venue_fee is None else venue_fee` (silently zero the venue add-on) | **test still PASSED — see finding below** |
| | (b) `buy_fees` hard-coded to return `0.0` | **FAILED as expected**: `0.0 > 0.0` is false |
| `test_the_two_arms_were_filled_by_different_models` | added `"identity": str(id(self))` into the hash payload | **FAILED as expected**: two independently-built same-config oracles hashed differently |

**7 of 8 tests are fully, cleanly mutation-proven — genuine, not
decorative.**

### Finding: `test_the_replay_charged_no_fees` does not discriminate its own stated case

**Severity: low / non-blocking.** The test's comment says: "Commission-free
config, the harshest case for 'never zero': even with no commission and no
explicit venue fee, a fee must still be charged" — i.e. its intent, and the
second assertion (`fees >= MEASURED_VENUE_FEE_PER_CONTRACT`), is specifically
to pin down that `venue_fee_per_contract` defaults to
`MEASURED_VENUE_FEE_PER_CONTRACT` (design §5 rule 5) rather than silently to
`0.0`.

It doesn't catch that regression, because the regulatory fees that are
*always* present regardless of the venue add-on (`occ_per_contract +
orf_per_contract = 0.025 + 0.0125 = $0.0375`/contract) already exceed both
`0.0` and `MEASURED_VENUE_FEE_PER_CONTRACT` (`$0.02`). So a version of
`_schedule_for` that silently zeroed the venue fee — mutation (a) above —
still produces `fees = 0.0375 > 0.0` and `0.0375 >= 0.02`, and the test
passes anyway.

The test **does** genuinely guard the broader, more severe defect its own
name describes ("the replay charged no fees" — total fees identically zero,
mutation (b) above), which is the CLAUDE.md §4 rule this whole test exists
for ("charge fees the paper venue does not... never zero"). It just doesn't
additionally prove the narrower venue-fee-specific claim its comment makes.
Not blocking: the code under test (`fill_oracle.py`'s `_schedule_for`,
mirroring the real `tbot.broker.fees.schedule_for`) is correct — verified by
direct reading and cross-check against `src/tbot/broker/fees.py`, see §3 —
only the test's assertion is too weak to catch a regression in that one
line specifically. Recommend (not required for this merge) strengthening
the assertion to something like `fees >= 0.0375 + MEASURED_VENUE_FEE_PER_CONTRACT`
so the venue add-on is actually pinned.

---

## 3. Purity and cross-check against the real fee/date logic

- Grepped both files for `tbot`: zero `import tbot` anywhere (only in
  docstrings referencing the mirrored source of truth). Confirmed
  `fill_oracle.py` and `replay_broker.py` never import `tbot`, not even
  lazily.
- `_market_date` in `fill_oracle.py` re-derives
  `tbot.compute.timeto.market_date` exactly: same `ts.astimezone(ET).date()`,
  same naive-timestamp `ValueError`. Read `src/tbot/compute/timeto.py:61-69`
  side by side — identical logic.
- The re-implemented fee schedule (`_SCHEDULES`, `_FeeSchedule`,
  `_schedule_for`) matches `src/tbot/broker/fees.py`'s `SCHEDULES`,
  `FeeSchedule`, `schedule_for` field-for-field: same three effective dates
  (2025-01-01, 2026-04-04, 2027-01-01), same OCC/ORF/TAF/SEC rates, same
  `MEASURED_VENUE_FEE_PER_CONTRACT = 0.0200`, same "`None` venue_fee defaults
  to the measured figure, `0.0` explicit is a real statement" semantics.
- `effective_at` (`ingest_ts - data_age_s` under the recorded 900s
  assumption) matches `BookQuote.effective_at` in
  `src/tbot/research/option_book_replay.py:430ff` verbatim, including the
  "from `ingest_ts`, never `snapshot_ts`" rule the module's own docstring
  calls "the single most consequential line in the module" (the F19 defect
  this whole harness exists to not repeat).

No drift found between the pure re-implementation and its source of truth.

---

## 4. Design match, §3.7 / §4.3, and requirement zero

- `ReplayBroker` is built at runtime as a live subclass of the caller's own
  `kit.broker` (an arm's `tbot.broker.base.Broker`), matching "Python's own
  ABC machinery enforces the interface for whichever SHA the arm happens to
  be running." All four abstract methods (`submit`, `cancel`, `get_order`,
  `reconcile`) are implemented; `health` is defined conditionally only when
  `kit.venue_health` is supplied, exactly as documented.
- `venue = "replay"` is stamped on the broker instance and explicitly passed
  into every `Fill` and `PlacedOrder` construction (never left to the
  `"simulator"` class default) — verified both by reading the code and by
  the mutation above.
- `reconcile()` returns only `self._orders.values()` — "no discovery," as
  designed.
- No `protect` / `resting_sell_on_contract` method exists on the built
  class — "a standing sell is inert here," as designed.
- `submit` is idempotent on `idempotency_key` (returns the recorded order on
  a repeat key, never re-decides) — CLAUDE.md §6.
- `OrderIntent`/`Leg`/`Side` field names read by `_to_replay_order` (`legs`,
  `quote.occ_symbol`, `side`, `ratio`, `quantity`, `limit_price`,
  `submitted_at`, `meta`) were checked against `src/tbot/risk/order.py` —
  all match.

**Requirement zero (switch off ⇒ unchanged behaviour):** this group adds no
call site anywhere in `src/` or `scripts/` — `grep -rn "controlled_replay"
src/ scripts/` returns nothing, and `app.py` / `engine.py` are untouched by
this commit (confirmed via `git show --stat`). There is no switch yet
because there is nothing live to switch: G3 is a foundational, standalone
piece per the build plan's file-disjoint grouping (G4's `orchestrate.py`,
not yet built, is what will eventually wire an arm's engine to this
broker). The live trading path is provably unaffected by this commit as it
stands — trivially true rather than merely tested.

---

## 5. Call-path trace: Webull DATA credentials → any order call

- `grep -rn "webull.trade\|TradeClient\|import webull"
  research/controlled_replay/` — no hits.
- `grep -rn "\.submit(\|place_order\|preview_order\|cancel_order"
  research/controlled_replay/` — the only `.submit` is `ReplayBroker.submit`
  itself, which routes to the caller-supplied `fill_router` closure (in
  production, the pipe to the orchestrator's `FillOracle`, per §4.3) — never
  a venue call.
- Since nothing in `src/` or `scripts/` imports `research.controlled_replay`
  (§4 above), there is no path from `tbot.app:main`, and therefore no path
  from Webull DATA credentials, into this code at all in this commit.

---

## 6. Ledger replay (`rebuild_portfolio`, then `build()`)

Copied `~/.trading-bot/tbot.sqlite3` **once**, source opened `mode=ro` via
`sqlite3.connect("file:...?mode=ro", uri=True)` and `Connection.backup()`
into a scratch-only copy (never under the repo tree or `.claude/worktrees/`).
Ran, with `cwd` set to that scratch directory (this repo's own
`tbot.storage.postgres.load_dotenv` is a plain `Path(".env")` check relative
to cwd, not python-dotenv's upward-walking `find_dotenv` — verified by
reading it — so an isolated cwd was sufficient; no live `.env` was read: log
confirmed `no SUPABASE_DB_URL`, `no Pyth key configured`,
`no OPENROUTER_API_KEY`):

```
tbot module file: .../wf_a4e635d2-9eb-9/src/tbot/__init__.py   (this SHA, not the main checkout)
rebuild_portfolio OK: cash=934.51 open_positions=0
build() OK: app=Application(config={'symbol': 'TSLA', ...})
LEDGER_REPLAY_RESULT: ok
```

No traceback anywhere in the output. `build()` internally re-ran
`rebuild_portfolio` against the same copy (50 fills replayed, cash $934.51,
0 open) and correctly **refused rather than raised** the three known
2026-09-22 cross-venue phantom fills (the documented simulator-wiring
fault, F14) — "the book describes the venue holding each position... not
absorbed... reconcile by hand" — matching `rebuild_portfolio`'s documented
contract exactly ("A cross-venue fill is recorded and skipped, never
raised").

**Result: ok.**

Deleted the copy immediately after
(`rm -rf .../scratchpad/cr3_ledger_replay`); confirmed gone. Never opened
the live ledger for write. Live ledger's mtime/size after (20:08:37,
157,892,608 bytes) show the live bot's own normal continued activity, not
anything caused by this verification.

---

## 7. Safety checklist

- Never touched launchd, the `.env` file, or any plist.
- Live ledger opened `mode=ro` only; copy made once, deleted before
  finishing (§6).
- No socket/network code anywhere in `fill_oracle.py` or `replay_broker.py`
  (both are pure translation/computation; confirmed by reading, and by the
  module docstrings' own "no I/O" claims holding up under inspection).
- `git status --porcelain --ignored` at the end shows only ignored
  `__pycache__`/`.pytest_cache`/`.ruff_cache` directories and this report
  file — no stray scratch files left in the worktree.
- Never merged, rebased onto `base_tsla`, pushed, or moved any branch.

---

## 8. Verdict

| check | result |
|---|---|
| `ruff check src tests scripts research` | clean |
| Full suite | 5926 tests, 0 genuine failures, 0 errors, 10 skipped (2 confirmed environmental flakes, unrelated, re-ran clean) |
| Mutation-proof, 8/8 Fills tests | 7 genuine; 1 (`test_the_replay_charged_no_fees`) genuine against its named defect (all-fees-zero) but does not additionally discriminate the narrower venue-fee-defaults-to-zero sub-case its comment claims — low severity, non-blocking, code itself is correct |
| Design match (§3.7, §4.3, §5) | matches; no drift against `tbot.broker.fees` / `tbot.compute.timeto` / `option_book_replay.effective_at` |
| Requirement zero | trivially satisfied — no call site exists anywhere in `src/` or `scripts/` |
| Webull DATA → order call path | none exists; module never imports `tbot` at all |
| Ledger replay (`rebuild_portfolio`, `build()`) | ok, no raise, copy deleted |
| Safety checklist | clean |

**safe_to_merge = true.**
