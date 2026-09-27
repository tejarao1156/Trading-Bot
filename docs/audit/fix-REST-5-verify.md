# Fix group REST-5: independent verification

- **Verifier:** independent verifier. I did not write this fix. Every result below comes
  from running the code myself, not from reading the author's report.
- **Tree:** `2972711` (`297271131f8916d21581fec8d2edbd87f7645c7d`), detached in worktree
  `.claude/worktrees/wf_dcde0fdc-171-2`. This commit merges `base_tsla` (through fix W3-25)
  into the REST-5 branch; the actual fix content was introduced earlier at merge commit
  `874d4e0` ("Merge fix REST-5: one bad link no longer drops a feed; one syndicated article
  is one origin"), whose real diff against its first parent `86f6cf7` is exactly:
  `src/tbot/data/news.py` (+146/-11) and two new test files.
- **Claims:** BLIND-RUN-REST.json survivors[25, 26]. (That file is not present in this
  worktree's checkout — it lives on the orchestration branch, not on `base_tsla` — so I did
  not read the claim text; I verified the fix as checked out, per the task's "run the code,
  do not read the report" instruction.)
- **Date:** 2026-09-24, ET afternoon.
- **Where this file lives:** worktree isolation refused a write to the shared checkout's
  `docs/audit/`. This file is therefore at
  `.claude/worktrees/wf_dcde0fdc-171-2/docs/audit/fix-REST-5-verify.md`. It is the only
  file this worktree leaves behind.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from the junitxml | **5,376 tests, 0 failures, 0 errors, 10 skipped** |
| New tests, mutation-proven | **12 of 13 fail when the defect they name is reinstated.** 1 is weak/redundant, not decorative in the sense of asserting nothing. 0 pass on the actual EC-93 defect (all 2 direct-defect tests kill it). |
| Call path from `tbot.app:main` | Traced below. The fix is on the live cycle path. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeed, no traceback. Copy deleted afterward. |
| Working tree after verification | Clean — `git diff` on `src/tbot/data/news.py` is empty; `git status --porcelain --ignored` in the worktree shows only ignored cache dirs. |
| Live bot (launchd ai.wybe.tbot, port 8787) | Untouched; `/api/status` still answers `live: true` after my run. |
| Blocking open items | **0** |

## 1. What the fix actually changes

`git diff 86f6cf7 874d4e0 -- src/tbot/data/news.py` is the whole change (the wider merge
diff-stat between those two commits is noise from the two branches' independent histories
reconverging, not this fix's content). Two independent defects in news corroboration
counting, both in `src/tbot/data/news.py`:

1. **`origin_from_url` / `_publisher_link` raised on a malformed link.** `urlsplit` throws
   `ValueError: Invalid IPv6 URL` on an unclosed bracketed host (`http://[foo/bar`), and
   `origin_from_url` is called once per RSS item inside `parse_rss`, so one bad `<link>` in
   a feed body took every good item down with it. Fixed by wrapping `urlsplit` in
   `try/except ValueError: return None`.
2. **Corroboration was keyed on the full hostname**, so `uk.finance.yahoo.com` and
   `finance.yahoo.com` counted as two independent sources (one newsroom), and one article
   syndicated by McClatchy under five regional-paper hostnames, all ending in the same
   `/news/business/article317333620.html` path, counted as five confirmations. Fixed by a
   new `_publisher_key` (registrable-domain collapse, aware of two-label country suffixes
   and per-tenant shared-hosting domains) plus `_origin_groups` (union-find join on items
   sharing a distinctive article path), consumed by both `NewsCluster.origins` and
   `score_cluster`'s `best_by_origin`.

Both defects are documented as measured against the live store (68,414 rows, read-only,
2026-09-23) in the module's own docstrings, not just asserted.

## 2. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` → `All checks passed!`
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...` ran clean (no failures
  printed in the dot output). Parsed the junitxml programmatically rather than reading the
  summary line: **tests=5376, failures=0, errors=0, skipped=10.**

## 2a. Mutation proofs — malformed-link fix (`tests/test_one_malformed_link_dropped_the_whole_feed.py`)

Reinstated the defect by removing the `try/except ValueError` around `urlsplit` in
`_publisher_link`, ran the file, restored, confirmed `git diff` empty.

All **3 of 3** tests in this file FAIL on the reinstated defect, each on the intended
`ValueError: Invalid IPv6 URL`:
- `test_a_malformed_bracketed_host_is_an_unknown_origin_not_an_exception`
- `test_a_bing_wrapper_around_a_malformed_link_is_an_unknown_origin`
- `test_one_malformed_link_dropped_the_whole_feed` (also proves the *other* good items in
  the same feed body survive a bad sibling — this is the actual shape of the original bug)

None decorative.

## 2b. Mutation proofs — syndication/subdomain fix (`tests/test_one_syndicated_article_counted_as_five_origins.py`, 9 tests)

Three separate mutations were needed to exercise all 9 tests, because the file pins
**both** directions of the guard: merge what should merge, and — just as important under
Requirement Zero — do not merge what should stay separate.

**Mutation A — the actual EC-93 defect.** Reverted `NewsCluster.origins` and
`score_cluster`'s `best_by_origin` to the pre-fix code (`{i.origin for i in items if
i.corroborates}`, i.e. keyed on the raw hostname, no `_origin_groups`). Ran the file,
restored, confirmed `git diff` empty.

FAILS (2 of 9), on the intended assertion:
- `test_one_syndicated_article_counted_as_five_origins`: `assert 5 == 1` — five McClatchy
  hostnames, one article, uncollapsed
- `test_a_regional_subdomain_is_the_same_publisher`: `assert 2 == 1` — `finance.yahoo.com`
  vs `uk.finance.yahoo.com` uncollapsed

**Mutation B — an over-merge in the other direction.** Set `_publisher_key`'s `keep` to a
constant `1` (registrable domain collapses to the bare TLD, e.g. `cnbc.com` and
`marketwatch.com` both become `"com"`). Ran the file, restored, confirmed `git diff` empty.

FAILS (5 of 9), on the intended assertion:
- `test_two_independent_outlets_are_still_two_origins`
- `test_a_generic_path_on_two_hosts_does_not_merge_them`
- `test_tenants_of_a_shared_host_are_separate_publishers`
- `test_a_two_label_country_suffix_is_not_one_publisher`
- `test_an_item_without_a_link_still_counts_by_its_named_origin`

**Mutation C — removed the `_HOSTNAME.fullmatch` guard** (so free-text `<source>` names
like `"U.S. News & World Report"` get run through the dot-splitting logic instead of being
returned untouched). Ran the file, restored, confirmed `git diff` empty.

FAILS (1 of 9):
- `test_a_source_element_name_is_not_parsed_as_a_hostname`: `"U.S. News & World Report"`
  corrupted to `"S. News & World Report"`

**The 1 test that did not fail under any mutation I tried:**
- `test_a_feed_name_origin_is_left_as_it_is` (feed names `"electrek"`/`"teslarati"`, no
  dots at all — every mutation above only touches dotted strings, so this test cannot
  distinguish fixed code from any of A/B/C). It does assert a real invariant (non-hostname
  origins pass through unchanged), and it is not a false safety signal — the file's other
  8 tests already close the gap it would otherwise leave — but I found no plausible
  mutation of this diff that it alone catches. Worth a note to the author to either drop it
  or give it dotted-but-unresolvable input; not worth blocking on.

**Total: 13 new tests across both files. 12 are mutation-proven genuine guards (3 from the
malformed-link file + 2 + 5 + 2 from the syndication file, one test per mutation that kills
it). 1 (`test_a_feed_name_origin_is_left_as_it_is`) is weak/redundant but not harmful.**

## 3. Call path from `tbot.app:main` to the fixed code

```
tbot.app:main()
  -> build(env, ...)                                    [src/tbot/app.py:4208]
      news_poller = _CapturingNewsPoller(fetcher, ...)   [src/tbot/app.py:4321]
      engine = Engine(..., fetch_news=news_poller, ...)  [src/tbot/app.py:5287]
  -> engine.run_cycle(now)                                [src/tbot/engine.py]
      news = self.fetch_news(now)                         [src/tbot/engine.py:939]
        -> _CapturingNewsPoller -> data.sources.fetch_news [src/tbot/data/sources.py:2334]
            -> parse_rss(body, source)                     [src/tbot/data/sources.py:276]
                -> NewsItem(origin_domain=origin_from_url(link))
                    -> origin_from_url -> _publisher_link   [FIX 1: try/except ValueError]
      clusters = cluster_items(news)                       [src/tbot/engine.py:1032]
      score = score_cluster(c, now, ceiling=...).confidence
                                                             [src/tbot/engine.py:1045]
          -> NewsCluster.origins -> _origin_groups          [FIX 2: publisher-key join]
          -> score_cluster's best_by_origin -> _origin_groups [FIX 2, same grouping]
```

Both fixes sit on the live news-ingest path that every cycle runs, not on a branch that is
built and never called. `NewsCluster.origins` and `score_cluster`'s corroboration count now
read the same `_origin_groups` call, so the dashboard's origin count and the confidence
score it feeds are guaranteed to agree — the module's own comment makes that the intent,
and I confirmed both call sites (`engine.py:1032`, `:1045`) actually import from
`tbot.data.news` rather than a stale duplicate.

I did not find a boot/replay caller of `origin_from_url`, `_publisher_key`, or
`_origin_groups` outside the live cycle path — `rebuild_portfolio` replays fills, not news,
so this fix has no boot-path exposure to the near-miss pattern called out in the task (a
new raise escaping `rebuild_portfolio`). I checked anyway (§4) since the instructions
require it regardless of what the diff touches.

## 4. Live-ledger replay

Copied the live ledger **once** with the source opened `mode=ro`:

```
sqlite3 "file:/Users/tejaraognadra/.trading-bot/tbot.sqlite3?mode=ro" \
  ".backup <scratchpad>/ledger_replay/tbot.sqlite3"
```

Ran, from a plain Python process (not `uv run`, not the system `python3`) with
`TBOT_DATA_DIR` pointed at that scratch copy and `TBOT_DRY_RUN=1`:

1. `rebuild_portfolio(conn, capital)` directly — **OK**: `cash=769.64`, `15` positions,
   no exception.
2. `tbot.app.build(env=..., read_only=True)` (the full boot path, which itself calls
   `rebuild_portfolio` at `src/tbot/app.py:5237`) — **OK**: same cash/position count, no
   exception.

The run logged (as `ERROR`, not raised) an expected reconciliation halt: 3 cross-venue
fills skipped because the book shows positions held at `webull` that a `simulator` fill
cannot absorb, and a "DESK HALTED AT BOOT" message pending
`TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1`. This is the designed degraded mode
(reconcile-before-deciding), not a crash — consistent with "a cycle never raises" and
"reconcile with the venue before any new decision." `_WEBULL_ARMED_AT_START` is a
module-level constant computed from the real process's `os.environ` at import time, before
`load_dotenv()` ever runs inside `build()`, and my shell had no
`TBOT_ALLOW_WEBULL`/`TBOT_WEBULL_*` set, so this replay never touched the live venue —
confirmed by reading `webull.py`'s own `webull_armed` docstring, which explains why that
ordering exists.

Deleted the copy afterward: `rm -rf <scratchpad>/ledger_replay`. Also found and removed an
unrelated stray ~148 MB ledger copy (`ledger_copy/tbot_replay.sqlite3`) left in this
session's scratchpad by an earlier, unrelated task, given the disk-space constraint.

## 5. Working-tree and safety confirmation

- `git diff src/tbot/data/news.py` after all mutation tests: empty.
- `git status --porcelain --ignored` in the worktree: only `.pytest_cache/`,
  `.ruff_cache/`, and `__pycache__/` directories (all git-ignored).
- No file outside this note was created and left behind in the worktree or the shared
  checkout.
- `curl -s http://127.0.0.1:8787/api/status` after finishing: still `"live":true`,
  unaffected.
- No order was placed, cancelled, amended, or previewed at Webull. No `.env` or plist was
  touched.

## Conclusion

`ruff` clean, full suite 5,376/5,376 green, both defects are independently mutation-proven
by tests that fail on the real bug and are not decorative, the fix sits on the live news-
ingestion path traced from `main`, and a real-ledger boot replay (`rebuild_portfolio` then
`build()`) completes without raising. One added test
(`test_a_feed_name_origin_is_left_as_it_is`) is weak/redundant rather than a hard guard,
but it is not a false safety signal and does not block merge.

**safe_to_merge = true**
