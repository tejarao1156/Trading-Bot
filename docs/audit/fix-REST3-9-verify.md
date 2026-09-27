# Independent verification: fix group REST3-9

Commit under review: `d9f59d22ff6e92bfcadaa3abea1bbfaaebf4b029` ("Fix REST3-9
(compute-market#2): watchlist rebuilt a confidence the desk never computes"),
checked out detached in a scratch worktree, HEAD-only (single commit, no
parent-chain build-up beyond `base_tsla`'s history).

**Target identity, checked against the source, not the commit message.**
`docs/audit/BLIND-RUN-REST3.json` `survivors[33]` (0-indexed) is the record
with `"id": "compute-market#2"`, `"rest2_index": 33`, title "This runs on
every `/api/watchlist` call. The panel rebuilds confidence as
`news*flow*prec*regime*data`. `score_contract` (decision.py:691) uses
`conviction*flow*prec*reg*gamma*data` plus blockers...". Matches the commit's
own claim. Confirmed by reading the JSON array directly, not by trusting the
commit trailer.

Files touched: `src/tbot/compute/watchlist.py` (+37/-7) and one new test file
`tests/test_the_watchlist_rebuilt_a_confidence_the_desk_never_computes.py`
(+107). No other file in the diff.

## 1. ruff

```
ruff check src tests scripts
All checks passed!
```
Clean, exactly as claimed.

## 2. Full suite (real numbers, `--junitxml`, counted from the XML attributes,
not a summary line)

```
tests=5923 errors=0 failures=0 skipped=10
time=261.351s
```

This differs from the author's own report of "2 failures in
tests/test_instance_lock.py (pre-existing, load-artifact)" — my run had **0
failures**, i.e. a strictly better (and fully green) result. Consistent with
the author's own explanation that those were a flock/instance-lock artifact
of contention from ~20 sibling pytest processes sharing this machine
tonight (confirmed independently: `ps aux` during my run showed several
other worktrees' pytest processes running concurrently). Not investigated
further since the outcome here is unambiguous: 0/5923 failing, 0 errors.

## 3. Mutation-proof of every test the commit added

All 5 new tests live in one file. For each, I reinstated the exact defect the
test's own docstring names, ran the file alone, confirmed the named
assertion(s) failed for the right reason, then restored the file with
`git checkout -- src/tbot/compute/watchlist.py` and re-ran to confirm green
again (diff against `HEAD` is empty after each restore).

**Mutation A — reinstated defect #1/#3** (reverted `_releasable_confidence`'s
product back to `news_factor * flow * precedent * regime * data`, dropping
`conviction_factor` and `gamma_factor`, exactly the pre-fix code):
- `test_releasable_confidence_multiplied_the_raw_news_reading_not_the_conviction_that_entered_the_score` — **FAILED** (`released` came back `0.0` instead of the expected conviction-based product) — genuinely guards.
- `test_a_chart_carried_watch_with_no_headline_did_not_price_every_trigger_at_zero` — **FAILED** (`confidence_if_triggered == 0.0`) — genuinely guards.
- `test_the_gamma_factor_is_part_of_the_releasable_product_not_dropped` — **FAILED** (`0.39` vs expected `0.9`, i.e. gamma never entered the product) — genuinely guards.
- The two blocker tests were unaffected by this mutation, as expected (still passed).

**Mutation B — reinstated defect #2** (removed the `if sig.blockers and
sig.direction in ("up","down"): return Trigger.BLOCKED, ...` branch from
`_binding_constraint` entirely, the pre-fix behaviour):
- `test_the_panel_named_a_releasable_trigger_for_a_hard_blocked_signal` — **FAILED** (trigger came back `NEWS` instead of `BLOCKED`) — genuinely guards.
- `test_a_blocked_signal_is_never_shown_as_ready` — **FAILED** on the `is Trigger.BLOCKED` assertion (trigger came back `NEWS`; the weaker `is not READY` half of the same test still passed on its own, confirming the test does add coverage beyond what `is_actionable` alone already gives) — genuinely guards.

**Result: 5/5 tests are mutation-proven regression guards. 0 decorative.**
After each mutation the file was restored via `git checkout --` and the test
file was re-run green; final state confirmed identical to `HEAD` via
`git status --porcelain` (empty) before moving on.

## 4. Call-path trace from `tbot.app:main` to the fixed code

- `tbot.app:main` → `--serve`/default path → `Application.build()` (already
  called before `main`'s dispatch in the normal run) → FastAPI app built by
  `create_app` (`src/tbot/web/api.py`), which registers
  `GET /api/watchlist` (api.py:5248, `def watchlist()`).
- `watchlist()` → `_watchlist_for(view)` (api.py:5275) →
  `build_two_sided_watchlist` (api.py:5328, imported from
  `tbot.compute.watchlist`) → `build_watchlist` (watchlist.py:387) →
  `_binding_constraint` (watchlist.py:451) and `_releasable_confidence`
  (watchlist.py:493).
- Confirmed by grep that `_binding_constraint` and `_releasable_confidence`
  each have **exactly one caller**, `build_watchlist`, and `build_watchlist`
  itself is only reachable from the dashboard's read-only `/api/watchlist`
  GET handler — not from the trading loop, not from boot, not from replay.
- **No `raise` was added anywhere in the diff** (confirmed by reading the
  full diff hunk-by-hunk; both changed functions still return normally on
  every branch). Given tonight's near-miss (a new `raise` that was correct
  for a live stage but escaped `rebuild_portfolio` at boot), I specifically
  checked this diff does not touch `rebuild_portfolio`, `build()`, or any
  replay path at all — it doesn't; it is confined to one read-only
  dashboard-panel module.
- Cross-checked the new formula against its stated source of truth,
  `src/tbot/compute/decision.py:691`:
  `confidence = min(1.0, conviction.score * flow * prec * reg * gam * data_factor)`.
  The new `_releasable_confidence` multiplies
  `sig.conviction_factor * sig.flow_factor * sig.precedent_factor *
  sig.regime_factor * sig.gamma_factor * sig.data_factor` — term-for-term
  the same product. `ContractSignal.conviction_factor` and `.gamma_factor`
  are real fields (decision.py ~688-730), set from `conviction.score` and
  `gam` respectively at signal construction — not something the fix
  invented.
- `Trigger.BLOCKED` is a plain `StrEnum` member (`"blocked"`). Verified the
  one place it is serialized downstream: `api.py:5371`,
  `"trigger": str(w.trigger), "needs": w.detail` — generic, no
  trigger-specific branching. Verified the one place the dashboard renders
  it: `index.html`'s `renderWatchlist()` prints `x.needs` as escaped text
  with no switch on trigger value, so the new enum member needed, and got,
  no frontend change. Upstream/downstream in sync: writer is
  `build_watchlist` on every `/api/watchlist` GET (on-demand, not a
  background cycle); reader is the dashboard table row (visible in the
  "needs" column); nothing here has restart-persistence semantics (it is
  computed fresh from the ledger-free in-memory signal on each request);
  and there is no per-venue distinction to get wrong — this panel is
  index/contract-scoped only.

## 5. Ledger replay (copy the live ledger ONCE, mode=ro source, delete after)

```
cp -p ~/.trading-bot/tbot.sqlite3  <scratchpad>/ledger_replay/tbot.sqlite3
md5 of source and copy matched (e9335cd117f644e3458292c78dc91ecd) before use
```

Ran, against the **copy only** (never opened the live path except via `cp`):
1. `tbot.storage.trades.rebuild_portfolio(conn, capital)` →
   `REBUILD_PORTFOLIO OK: cash=934.51 positions=15`. Logged (expected, not
   an error): "replayed 50 fills from the ledger: cash $934.51, 0 open"
   followed by 3 cross-venue fills correctly refused with "the venue is
   authoritative about what exists ... reconcile by hand" (simulator fills
   recorded against a book the ledger says is held at webull — the guard
   working as designed, not a crash).
2. `tbot.app.build(env={"TBOT_DATA_DIR": <copy dir>, "TBOT_ALLOW_WEBULL":
   "0"}, read_only=True)` → `BUILD OK: Application`. Logged (expected, not
   an error): "DESK HALTED AT BOOT: ... no venue adapter here can retake the
   check ... set TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1" — the exact guard
   CLAUDE.md's "reconcile with the venue before any new decision" describes,
   correctly refusing to let an unarmed process trade a book the ledger says
   is real. No traceback, no unhandled exception, from either call.
3. Deleted the copy immediately after
   (`rm -rf <scratchpad>/ledger_replay`); confirmed absent afterward. Live
   ledger at `~/.trading-bot/tbot.sqlite3` was only ever touched by `cp` as
   the read source; never opened for write; live bot's `/api/health`
   confirmed responsive before and after.

**Replay: ok.**

## 6. Requirement zero — could this guard refuse a legitimate trade?

This diff adds no risk gate; it only changes what the read-only watchlist
*panel* reports. `_binding_constraint`'s new `BLOCKED` branch fires only when
`sig.blockers` is already non-empty — i.e. the signal was already
non-actionable via `is_actionable` (`action in ('buy','sell') and not
blockers`, decision.py:511) before this function ever ran. Nothing here
changes `action`, `quantity`, or any risk-rule input; it only relabels which
sentence names the same already-blocked state. `_releasable_confidence`
feeds only `Watch.confidence_if_triggered`, a display-only field for a
watch that, by construction, is not currently actionable. Neither function
is on the path from a signal to an order. No proof of "refuses a legitimate
trade" is needed because there is no trade decision downstream of this code
at all — confirmed by the call-path trace in §4.

## Verdict

- ruff: clean
- Full suite: 5923 tests, 0 errors, 0 failures (strictly better than the
  author's reported 2 pre-existing/load-related failures, 0 here)
- 5/5 new tests are mutation-proven; 0 decorative
- Call path confirmed: read-only `/api/watchlist` dashboard panel only, no
  raise added, no boot/replay path touched
- Ledger replay (`rebuild_portfolio` + `build()`) against a copy of the live
  ledger: **ok**, copy deleted
- Live bot: never restarted, stopped, reconfigured, or ordered against;
  `.env`/plist untouched; worktree left clean
  (`git status --porcelain --ignored` shows only ignored cache dirs)

**safe_to_merge: true**
