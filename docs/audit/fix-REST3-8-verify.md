# Independent verification: fix group REST3-8

**Verifier role.** Did not write this fix. Checked out
`68e3aa0dd5ee75ae4d8b5499b19e085951d854c1` detached in my own worktree
(`.claude/worktrees/wf_06f5cc81-c86-16`) and ran the code rather than trusting
the commit message.

Commit: `68e3aa0 Fix REST3-8 review finding: msn.com's own depth guard bailed
before it checked` (child of `8bb7ccc Fix REST3-8 [storage-books#4]: bing_news's
apiclick tid minted a new story on every poll`, which is itself the fix for the
assigned survivor).

## What it claims to fix

`survivors[62]` in `docs/audit/BLIND-RUN-REST3.json` = `tracker_id
"storage-books#4"`: bing_news wraps every `<link>` in an `apiclick.aspx`
redirector whose `tid` query parameter is a fresh hex token on every request.
Bing emits no `<guid>`, so `parse_rss`'s old fallback
(`node.findtext("guid") or link or title`) built `news_id` straight from the
`tid`-bearing wrapped link, so a story already stored minted a brand-new
`news_id`, and hence a brand-new row (`ON CONFLICT(news_id)` in
`news_store.py`), on every poll.

The commit at HEAD (`68e3aa0`) is not the original fix, it's a fix to the
original fix, closing a review finding: `_stable_link_id`'s unwrap reused
`_publisher_link`'s single-level `if _depth: return None` loop guard verbatim,
so for any Bing story whose `url=` payload is itself an msn.com article
(msn.com is itself in `_REDIRECTOR_HOSTS` because it republishes other
outlets), the guard fired on the very first recursive call, before checking
whether msn.com had anything further to unwrap. It doesn't -- msn.com is the
real destination. The unwrap returned `None` and the code fell back to the raw
`tid`-bearing wrapper link, reproducing the exact original defect unpatched
for a claimed ~24.3% of stored bing_news rows (claimed by the author, not
independently re-measured here -- I did not open the live ledger for this
step; the ledger was only opened, once, for step 4 below).

Fix: `_publisher_link` now takes a `_seen: frozenset[str]` of redirector hosts
already unwrapped on the current chain instead of a recursion-depth counter. A
redirector host reached with `_seen` non-empty and nothing further to unwrap
returns its own `(host, parts)` as a stable identity (not filtered as an
origin -- `origin_from_url` still explicitly filters any host in
`_REDIRECTOR_HOSTS` back to `None`, so msn.com still cannot corroborate). A
genuine loop (a redirector wrapping itself or two wrapping each other) is
still caught via `registrable in _seen`. A *top-level* redirector link with
nothing to unwrap (e.g. Bing's bare search page) still returns `None`.

Diff scope: only `src/tbot/data/news.py` (logic + docstrings),
`src/tbot/data/sources.py` (docstring only, no logic change), and the new test
file. Nothing else touched.

## 1. ruff + full suite

`ruff check src tests scripts`: **All checks passed.**

Full suite, run in the foreground and waited on to completion (no `timeout`
wrapper, since `timeout` doesn't exist on macOS):

```
.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratchpad>/junit-REST3-8.xml
```

The process was paused by `bot_guard` (STAT=T, confirmed via `ps`) for
roughly the first 3 minutes of wall time before it started actually running;
per the safety brief this was left alone (never resumed with `kill -CONT` or
anything else) and it self-resumed on its own. Counted from the junit XML via
a small script (never from the `-q` summary line):

**tests=5924, failures=0, errors=0, skipped=10.**

This matches the commit message's own claimed count exactly (5924 tests, 0
failed, 0 errors, 10 skipped), independently reproduced.

## 2. Mutation-proving every test the commit added

All three new/changed assertions in
`tests/test_a_bing_click_token_minted_a_new_story_every_poll.py` were checked
by reinstating the relevant defect, running the test, confirming it fails,
then restoring with `git checkout HEAD -- src/tbot/data/news.py` (verified
clean via `git status --porcelain` after each restore, and the full test file
re-run green afterward):

1. **`test_an_msn_wrapped_bing_story_also_keeps_its_news_id_across_tid_changes`**
   -- reinstated the pre-fix `src/tbot/data/news.py` from the parent commit
   `8bb7ccc` (`git checkout 8bb7ccc -- src/tbot/data/news.py`), i.e. the
   single-level `if _depth: return None` guard. Ran the whole test file:
   **1 failed, 5 passed**. This test failed exactly as the commit claims
   (`AssertionError: ... news_id`, the two computed ids differ only in the
   tid substring). The other 5 tests in the file passed even under this old
   code (expected: it still correctly stabilises non-msn Bing links, and the
   pre-fix code also happens to return `None` for the loop/origin cases these
   other tests check). GENUINE GUARD for the exact defect this commit fixes.

2. **`test_msn_still_does_not_corroborate_as_an_origin`** -- not explicitly
   claimed mutation-proven in the commit message, so verified independently:
   on the *fixed* code (HEAD), edited `origin_from_url` to
   `return host  # MUTANT` unconditionally, removing the
   `_REDIRECTOR_HOSTS` filter. Ran just this test: **FAILED**
   (`AssertionError: ... assert 'msn.com' is None`). Restored via
   `git checkout HEAD -- src/tbot/data/news.py`, `git status --porcelain`
   clean after. GENUINE GUARD.

3. **`test_a_redirector_wrapping_itself_is_still_a_loop_not_an_identity`** --
   commit claims mutation-proven by disabling the seen-set check. Reproduced
   independently: on the fixed code, changed `if registrable in _seen:` to
   `if False:  # MUTANT`. Ran just this test: **FAILED**
   (`_publisher_link(looped)` returned
   `('example.com', SplitResult(...))` instead of `None`). Restored via
   `git checkout HEAD -- src/tbot/data/news.py`, `git status --porcelain`
   clean after. GENUINE GUARD.

After each mutation the file was restored and `git status --porcelain` was
confirmed empty before moving to the next step; the full test file was run
clean (6 passed) after the final restore.

The other three tests in the file
(`test_a_bing_click_token_minted_a_new_story_every_poll`,
`test_the_bing_news_id_is_not_the_raw_wrapped_link`,
`test_a_bing_story_with_no_guid_still_keys_differently_from_a_different_story`)
predate this specific commit -- they guard the base `storage-books#4` fix from
`8bb7ccc`, not this commit's msn review-finding fix -- so they were not
separately re-mutation-tested here (outside this commit's diff); they did
pass in every run above.

**Result: 3 of 3 tests this commit's diff added/changed are genuine
regression guards. None decorative.**

## 3. Call path from `tbot.app:main` to the fixed code

```
tbot.app:main
  -> tbot.app:_serve  (uvicorn.run in the foreground; a background
     "tbot-loop" thread runs Engine.tick on a cycle)
  -> Engine.tick (src/tbot/engine.py:939)  self.fetch_news(now)
  -> Application._CapturingNewsPoller.__call__ (src/tbot/app.py:232)
     items = self.poll(now=now)[0]
  -> NewsPoller.poll (src/tbot/data/sources.py:2593-2600) -> fetch_news(...)
  -> _poll_one (src/tbot/data/sources.py:2281)
     parsed = spec.parser(result.body, spec.name)   # spec.parser == parse_rss
              for the bing_news SourceSpec in NEWS_SOURCES
  -> parse_rss (src/tbot/data/sources.py:325)
     guid = node.findtext("guid") or _stable_link_id(link) or link or title
     origin = ... or origin_from_url(link)
  -> _stable_link_id (src/tbot/data/sources.py:277) -> _publisher_link
     (src/tbot/data/news.py:647, THE FIXED FUNCTION)
  -> origin_from_url (src/tbot/data/news.py:613) -> _publisher_link (same)
```

Confirmed `news_poller = _CapturingNewsPoller(...)` is passed as
`fetch_news=news_poller` into the Engine constructor in `app.build`
(src/tbot/app.py:4454, :5537), and `Engine.fetch_news` is called at
engine.py:939 inside `tick`.

Downstream (idempotency / restart consumer, per CLAUDE.md 6):
`Application._record_news` (src/tbot/app.py:1820) reads
`news_poller.last_items` (the capture attribute set in the call above) and
calls `news_store.record_cycle` (src/tbot/storage/news_store.py), whose
`_ITEM_SQL` is `INSERT ... ON CONFLICT(news_id) DO UPDATE SET ...` with
`recorded_at` deliberately excluded from the `DO UPDATE` list (first-seen is
preserved, by the module's own comment). `news_id` is therefore the
deterministic natural key this fix stabilises. Grepped `src/` and `tests/` for
every caller of `origin_from_url` and `_publisher_link`: none passes
`_depth=` externally, so removing that keyword from `origin_from_url`'s public
signature is not a breaking change to any other call site.

Writer: `parse_rss`, run on every `NewsPoller.poll` cycle -- the news ingest
stage of `Engine.tick`, itself the trading loop's per-cycle call from
`_serve`'s background loop thread. Reader: `news_store.record_cycle` / the
`news_item` table, read back by every consumer that joins on `news_id`
(clustering, corroboration scoring, the dashboard's news feed). Across a
restart: the natural key means a re-poll of an already-stored story after a
restart still updates the same row rather than duplicating it -- this is what
`ON CONFLICT(news_id)` guarantees and what the fixture-based tests exercise
offline (no live network fetch was made in this verification). This is a
news-ingest path, not an order path, so no venue is involved and the
"which venue is asking" question does not apply here.

## 4. Ledger replay (rebuild_portfolio + build())

Per the safety brief, copied `~/.trading-bot/tbot.sqlite3` **once**, opening
the source strictly as `mode=ro` via the sqlite backup API (not a plain file
copy of a live WAL db), into a scratch directory under the shared scratchpad,
and deleted that copy immediately after this step completed (confirmed gone
with `ls`):

- `rebuild_portfolio(conn, 1000.0, fills=boot_fills)` (via
  `tbot.app._read_ledger_at_boot`): **REBUILD_PORTFOLIO_OK**,
  `unreadable=None`, 15 positions, cash $934.51.
- `tbot.app.build(env=..., broker=SimulatedBroker(), read_only=True)` against
  the same copy: **BUILD_OK**, 15 positions, cash $934.51,
  `reconciled_flag=False` (expected: `reconciled` is only set true after a
  live venue reconcile call, which this offline replay never performs).

One `ERROR`-level log line was emitted during replay: "replay skipped 3
cross-venue fill(s) ... refused a fill of -N `<OCC>` reported by simulator
against a position of N held at webull ... reconcile by hand". This is
expected, not a defect introduced by this commit: the live ledger's fills
were recorded against the webull venue, and this replay intentionally
constructs the app with an explicit `SimulatedBroker()` (never the live
broker, per the safety brief), so the replay's own venue label ("simulator")
legitimately mismatches the ledger's recorded venue ("webull") for those 3
positions, and the code's own cross-venue-fill guard correctly refuses to
silently absorb them rather than mis-book them. No exception propagated;
boot replay is not broken by this change. **Verdict: ok.**

This step also directly answers the task brief's "near-miss" instruction --
a new `raise` reaching `rebuild_portfolio`/replay at boot would have shown up
here as `REBUILD_PORTFOLIO_FAILED`/`BUILD_FAILED` with a traceback. Neither
happened; both calls completed and returned normally. This commit's diff
touches only `src/tbot/data/news.py` and a docstring in
`src/tbot/data/sources.py`, neither of which is imported by
`rebuild_portfolio`/`_read_ledger_at_boot`/`app.build`'s replay path
(confirmed by the call-path trace above), so this is close to a structural
non-issue for this specific commit -- but it was run rather than assumed, per
instructions.

## Verdict

**safe_to_merge: true.**

All four required checks passed:
1. `ruff check src tests scripts` clean; full suite 5924 tests, 0 failures,
   0 errors, 10 skipped (counted from junit XML, matching the commit's own
   claim independently).
2. All 3 tests this commit's diff added/changed are mutation-proven genuine
   guards (reinstate defect -> named test fails -> restore -> file clean).
   None decorative.
3. Call path traced end-to-end from `tbot.app:main` through the trading
   loop's news-ingest stage (`Engine.tick` -> `NewsPoller` -> `parse_rss`) to
   the fixed function (`_publisher_link`) and its idempotent-write downstream
   (`news_store.record_cycle`, natural-keyed on `news_id`). No caller passes
   the removed `_depth=` kwarg.
4. Ledger replay (`rebuild_portfolio` then `build()`) against a read-only,
   once-copied, since-deleted snapshot of the live ledger completed without
   raising; the one logged ERROR is an expected, unrelated cross-venue-fill
   guard firing because the replay deliberately uses `SimulatedBroker()`
   rather than the live broker, not a symptom of this commit's diff.

Nothing above failed; there is no reason found here to block the merge.
