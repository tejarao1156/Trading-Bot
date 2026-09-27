# Independent verification: fix REST-10 (TI-20)

Commit verified: `d2765d555f01ab1078015c373ae4301adde38a6d`
"Fix REST-10 (TI-20): two panel tests skipped on exactly the regression they guard"

Checked out with `git checkout --detach d2765d5` in an isolated worktree. Did
not read the author's report before running the code.

## 1. ruff and full suite

`ruff check src tests scripts` -> **All checks passed!**

Full suite via junitxml (parsed from XML attributes, not a summary line):

```
tests=4612 failures=0 errors=0 skipped=9  time=591.0s
```

Matches the commit message's claimed numbers exactly (4612/0/0/9).

Skip reasons (`-rs`), all outside the touched file:
- 6x "needs the network; run with --network" (`test_a_source_shipped_enabled_on_terms_that_were_never_read.py`,
  `test_bars.py`, `test_no_age_header_was_read_as_no_shared_cache.py`,
  `test_the_default_user_agent_was_403ed_by_the_only_first_party_source.py`,
  `test_the_spec_asked_for_a_fetch_change_that_data_fetch_already_made.py`)
- 2x "the live ledger has moved on (23 trips, not 13)" in
  `test_the_stated_reasons_match_what_the_code_does.py`
- (junit reported 9 skipped total; the visible listing above accounts for 8 —
  none are in `tests/test_news_to_trade_panel.py`, the only file this commit
  touches, which is what matters for this verification.)

## 2. Diff scope

`git show --stat HEAD`: one file, `tests/test_news_to_trade_panel.py`,
+22/-9. No production code changed. This is a test-only fix, so requirement
zero (no guard newly able to refuse a legitimate trade) is trivially satisfied
— nothing in `src/` moved.

Two tests were renamed and had their `pytest.skip(...)` preconditions replaced
with assertions:
- `test_an_unmeasured_flow_factor_says_what_was_assumed_in_its_place` ->
  `test_a_flow_factor_measured_with_no_chain_fails_rather_than_skips`
- `test_social_chatter_alone_is_named_rather_than_left_blank` ->
  `test_a_stocktwits_only_cluster_on_the_stories_panel_fails_rather_than_skips`
  (also drops a dead first `chatter = _cluster(...)` assignment and adds a
  fixture self-check: `assert chatter.sources == {"stocktwits"}`)

Cross-checked against `docs/audit/BLIND-RUN-REST.json` survivors[65] (read
from the shared checkout, not the worktree, since it's an untracked audit
file): `id: "TI-20"`, `location: tests/test_news_to_trade_panel.py:452-453`,
title "The social-chatter panel test skips on exactly the regression it
guards", evidence naming the same two locations (452-453 and 380) that the
commit's diff addresses. Matches.

## 3. Mutation proof — run, not read

Baseline (clean tree): both renamed tests pass.

**Mutation A** — `NewsCluster.is_social_only` (src/tbot/data/news.py:747)
forced to `return False`:
```
FAILED tests/test_news_to_trade_panel.py::test_a_stocktwits_only_cluster_on_the_stories_panel_fails_rather_than_skips
AssertionError: a stocktwits-only cluster reached the stories panel
```
Confirmed FAIL, not SKIP. Restored; `git diff` empty afterward.

**Mutation B** — `_blocker_flow` (src/tbot/web/api.py:1182-1183) changed from
`return None, "no chain snapshot..."` to `return 0.85, "MUTATION..."` when
`snap is None`:
```
FAILED tests/test_news_to_trade_panel.py::test_a_flow_factor_measured_with_no_chain_fails_rather_than_skips
AssertionError: a flow factor was reported as measured with no chain to measure it on
```
Confirmed FAIL, not SKIP. Restored; `git diff` empty afterward.

Both new/renamed tests are **genuine guards** (mutation-proven), not
decorative. 2 of 2 count as real regression tests. 0 decorative.

## 4. Call path — traced, not assumed

`tbot.app:main` -> (`--status`/`--once`/`--lab` aside) the server thread ->
`src/tbot/app.py:5379` `uvicorn.run(create_app(app.dashboard), ...)`, where
`create_app` is `src/tbot/web/api.py:3384`, the **same factory** the tests use
(`tests/test_news_to_trade_panel.py:112` `_client` -> `TestClient(create_app(st))`).

Inside `create_app`, `/api/news_to_trade` is registered at
`src/tbot/web/api.py:4974-4975` and calls `_news_to_trade` (api.py:1566),
which:
- reads `flow = factors.get("flow")` / `flow.get("assumed_for_product")` off
  the `/api/blockers` payload, itself produced by `_blocker_flow`
  (api.py:1159, called at api.py:4822) — the function mutated as Mutation B.
- builds `stories` (api.py:1628+) from `/api/news` cluster rows, which are
  built from `cluster.is_social_only` (api.py:4424, `NewsCluster.is_social_only`
  at `src/tbot/data/news.py:747`) — the property mutated as Mutation A — and a
  chatter-only cluster set is named in `note` (api.py:1718, "all of them social
  chatter") rather than left in `stories`.

So both tests exercise real production wiring reachable from `main`, not a
mock or an isolated fixture path.

## 5. Ledger replay (boot path)

Live bot confirmed running read-only first: `curl` to
`http://127.0.0.1:8787/api/status` returned `"live":true` — not touched
otherwise, no order/preview/cancel/amend attempted, no `.env`/plist touched.

Copied `~/.trading-bot/tbot.sqlite3` **once**, `mode=ro` source, via
`sqlite3.Connection.backup()` into the worktree's scratch area.

Step 1 — `rebuild_portfolio(conn, 5000.0)` directly: **completed, no raise**.
`cash=4957.75, positions=14`.

Step 2 — full `build(env)` boot path (`TBOT_SQLITE_PATH` pointed at the copy,
`TBOT_DATA_DIR` a scratch dir, `TBOT_DRY_RUN=true`): **completed, no raise**.
Logged `replayed 46 fills from the ledger: cash $957.75, 0 open`, then a
`DESK HALTED AT BOOT` **ERROR-level log** (not an exception) — correct,
designed behavior: this ledger records real Webull fills and the replay
process has no venue adapter armed, so `_desk_broker`'s guard refuses to let
the paper simulator "retake" a real venue's book, exactly per
`src/tbot/app.py`'s own comment about the 2026-09-22 near-miss shape. `app.close()`
returned cleanly.

This directly re-runs the boot/replay call path the prompt's near-miss note
warned about (a raise escaping `rebuild_portfolio`/`build()` at boot). No
traceback was produced by either step. **Result: ok.**

Deleted the ledger copy and the scratch data dir immediately after
(`rest10-ledger-copy.sqlite3`, `replay-data/`, helper scripts). Confirmed via
`git status --porcelain --ignored` in the worktree that only ignored cache
dirs remain — no tracked or stray files.

## Verdict

- ruff: clean
- full suite: 4612 tests, 0 failures, 0 errors, 9 skipped (matches claim,
  none in the touched file)
- both regression tests are mutation-proven genuine guards (2/2), not
  decorative
- call path traced from `tbot.app:main` through the real FastAPI app factory
  to both mutated functions
- ledger replay (`rebuild_portfolio` then `build()`) completed with no raise
  on a real copy of the live ledger; the boot path continues to fail-safe
  correctly via a logged halt, not a crash
- diff is test-only; no production code changed, so requirement zero holds
  trivially (no new guard exists that could refuse a legitimate trade)
- worktree left clean; ledger copy deleted; live bot untouched (one read-only
  status curl only)

**safe_to_merge = true**
