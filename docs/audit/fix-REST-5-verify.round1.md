# Independent verification: fix REST-5 (commit 8aeacff)

Verifier ran the code; did not read the author's report before running it.
Target: `8aeacffde5845e8f59aadac7a53dd2ef4c8009a1` — "news: one bad link no
longer drops a feed; one syndicated article is one origin" — claims to fix
survivors[25, 26] in `docs/audit/BLIND-RUN-REST.json`.

Checked out with `git checkout --detach 8aeacff` in an isolated worktree.
File touched: `src/tbot/data/news.py` (+ two new test files). No other files
in the diff.

## 1. ruff and full suite

`ruff check src tests scripts` → **All checks passed.**

Full suite, `--junitxml`, counted from the XML attributes (not the summary
line):

```
tests=4522  failures=0  errors=0  skipped=9
```

177s wall time. Two pytest deprecation warnings (httpx/starlette), unrelated
to this change.

## 2. Mutation-proof of every test the fix added

11 new tests across two files. For each, I reinstated a specific defect by
editing `src/tbot/data/news.py` in place, ran the narrowest relevant test
file, confirmed the named test(s) FAILED, then restored with
`git checkout -- src/tbot/data/news.py` and confirmed `git diff --stat` was
empty before moving to the next mutation. No mutation was left in place.

| # | Mutation reinstated | Test(s) that must fail | Result |
|---|---|---|---|
| 1 | Removed the `try/except ValueError` around `urlsplit` in `_publisher_link` (the original bug: an unclosed bracketed host raises out of the parser) | `test_a_malformed_bracketed_host_is_an_unknown_origin_not_an_exception`, `test_a_bing_wrapper_around_a_malformed_link_is_an_unknown_origin`, `test_one_malformed_link_dropped_the_whole_feed` | **All 3 FAILED** with `ValueError: Invalid IPv6 URL`, exactly as the commit describes |
| 2 | `_publisher_key` returns `origin` unchanged (full hostname as key, the original bug) | `test_a_regional_subdomain_is_the_same_publisher` | **FAILED** — `uk.finance.yahoo.com` and `finance.yahoo.com` counted as 2, not 1 |
| 3 | `_origin_groups` no longer unions publishers on a shared `article_key` (removed the union-find join) | `test_one_syndicated_article_counted_as_five_origins` | **FAILED** — the McClatchy syndication fixture reported 5 origins, not 1 |
| 4 | `score_cluster`'s `best_by_origin` reverted to per-item `item.origin` instead of `_origin_groups` | `test_one_syndicated_article_counted_as_five_origins` (the `c_of(five) == c_of(one)` assertion) | **FAILED** — `0.8319... != 0.300...`, confirming the score would still inflate on syndication even with `.origins` fixed |
| 5 | Country-suffix rule removed (`keep` forced to `2` always) | `test_a_two_label_country_suffix_is_not_one_publisher` | **FAILED** — `bbc.co.uk` and `telegraph.co.uk` collapsed to `co.uk`, 1 not 2 |
| 6 | Shared-hosting guard removed (`_SHARED_HOSTING_DOMAINS` check dropped) | `test_tenants_of_a_shared_host_are_separate_publishers` | **FAILED** — `alpha.substack.com` / `beta.substack.com` collapsed to `substack.com`, 1 not 2 |
| 7 | `_ARTICLE_SEGMENT` widened to match any path (`re.compile(r".*")`) | `test_a_generic_path_on_two_hosts_does_not_merge_them` | **FAILED** — an empty path joined cnbc.com and marketwatch.com, 1 not 2 |
| 8 | Free-text guard removed (`_HOSTNAME.fullmatch` check dropped from `_publisher_key`) | `test_a_source_element_name_is_not_parsed_as_a_hostname` | **FAILED** — `"U.S. News & World Report"` was mangled to `"S. News & World Report"` |
| 9 | `if not url: return None` guard removed from `_publisher_link` | `test_an_item_without_a_link_still_counts_by_its_named_origin`, `test_a_feed_name_origin_is_left_as_it_is`, `test_a_source_element_name_is_not_parsed_as_a_hostname` | **All 3 FAILED** — `AttributeError: 'NoneType' object has no attribute 'strip'` (this guard is untouched by the diff but shared by the new `article_key` code path, so it is now load-bearing for every item with `url=None`; not called out in the commit's own mutation list but genuinely caught) |
| — | Full revert of `news.py` to its parent (`bdfe5db`) | all 11 | **5 failed, 7 passed** (the 5 tied to a specific mistake fail; the other-direction guards pass, because pre-fix code has no grouping at all to over-merge) |

**One test could not be made to fail by any mutation derived from this diff:**
`test_two_independent_outlets_are_still_two_origins`. It passes on the fixed
code, passes on every one of mutations 1–9 above, and passes on a full
revert to the pre-fix module. It is a valid sanity assertion (two genuinely
distinct publishers with distinctive, non-matching article paths stay two
origins) but it does not guard any defect this diff introduces or fixes — by
the repo's own standard ("a test that passes both ways is decorative") it is
**decorative**. It does not weaken the other 10, which are all genuinely
mutation-proven against the specific defect each is named after.

**Count: 10 of 11 new tests genuinely guard a reinstated defect. 1 is
decorative.**

## 3. Call path from `tbot.app:main` to the fixed code

```
tbot.app.main()
  -> app.build(env, broker=...)
       -> Engine(..., fetch_news=news_poller, ...)   # news_poller = data.sources.NewsPoller(...)
  -> (run loop) engine.tick(now)                       # every cycle, the 60s loop
       -> news = self.fetch_news(now)                  # NewsPoller.__call__ -> .poll()
            -> data.sources.parse_rss(body, source)     # calls origin_from_url per <link> (now guarded)
       -> clusters = cluster_items(news)
       -> score_cluster(c, now, ceiling=...)            # reads c.origins (NewsCluster.origins -> _origin_groups)
                                                          # and independently computes best_by_origin via _origin_groups
```

Confirmed live: `grep` shows `engine.py:1002-1007` calls `cluster_items` and
`score_cluster` unconditionally on every `tick()` ("Score the news regardless
of level, so a halted bot still learns"), and `app.py:914` calls
`self.fetch_news(now)` inside `tick()`'s try/except (a news exception is
caught and recorded, never propagated). Both fixed functions
(`origin_from_url` / `_publisher_link`, `_origin_groups`) sit directly on this
path, not behind an unused parameter or an uncalled subsystem.

## 4. Boot / replay safety (today's near-miss, applied here)

`rebuild_portfolio` lives in `src/tbot/storage/trades.py`. Grepped its
imports: **no import of `tbot.data.news` or `tbot.data.sources` anywhere in
that file.** The fixed code is not on the boot/replay path at all, matching
the commit's own claim ("No boot or replay path rebuilds items from the
store, and news_store only writes them").

Raise audit: the diff removes one raise (the unguarded `urlsplit` inside
`parse_rss`'s call chain) and adds none. Mutation #1 above is the direct
proof — reinstating the removed try/except reproduces the exact
`ValueError: Invalid IPv6 URL` the commit describes, and confirms today's
near-miss class of bug (a new raise on a live-only stage that would escape
into `rebuild_portfolio`) does not apply here, because this fix only removes
a raise and touches no file `rebuild_portfolio` imports.

## 5. Live ledger replay

Copied `~/.trading-bot/tbot.sqlite3` (opened only as the source, never
written) **once** into the worktree scratchpad
(`.../scratchpad/ledger_copy.sqlite3`, 145,354,752 bytes). Ran, against the
copy only:

1. `rebuild_portfolio(conn, 1000.0)` directly →
   `cash=957.7500341999998 positions=14`. No exception.
2. `tbot.app.build(env=<isolated dict: TBOT_SQLITE_PATH/TBOT_DATA_DIR/TBOT_PARQUET_DIR
   pointed at the copy and a scratch temp dir>, broker=SimulatedBroker())` —
   `env` passed explicitly (never `None`) so nothing fell back to this host's
   real `os.environ` or `~/.trading-bot`, and `broker=SimulatedBroker()` was
   passed explicitly so `build()`'s `broker or _live_broker(...)` short-circuits
   and never attempts a live Webull connection. Verified beforehand that this
   shell's own environment carries no `TBOT_WEBULL_*` variable, as a second
   line of defense.
   Result: `build() OK: engine=Engine broker=SimulatedBroker
   portfolio_cash=957.7500341999998`. No exception.

One `ERROR`-level log line appeared during replay (three cross-venue fills
refused: `-1/-2/-3` contracts reported by `simulator` against positions held
at `webull`). This is the pre-existing, already-documented 2026-09-22
contradiction described in `trades.py`'s own comments
("the ledger permanently contains 2026-09-22's three phantom sells...") — it
is logged and skipped by design, not raised, and is unrelated to this fix
(news.py is not on this path at all, per §4).

**Replay: ok.**

Cleanup performed: `ledger_copy.sqlite3` deleted immediately after the run;
the `tempfile.mkdtemp` scratch data dir it created (`.../T/tbot_replay_*`,
outside the worktree, under the system temp dir) was located and deleted
too. `git status --porcelain --ignored` in the worktree afterward shows only
gitignored `__pycache__`/`.pytest_cache`/`.ruff_cache` directories — no
tracked changes, no ledger copy, no probe files left behind.

## Verdict

- ruff: clean.
- Full suite: 4522 tests, 0 failures, 0 errors (9 pre-existing skips).
- 10 of 11 new tests are genuinely mutation-proven against the exact defect
  each is named after (including one not called out in the commit's own
  mutation list: the `url=None` guard, now shared by the new `article_key`
  path). 1 (`test_two_independent_outlets_are_still_two_origins`) is
  decorative — it does not weaken the fix, it simply doesn't test anything
  this diff changes.
- Call path traced end-to-end from `tbot.app:main` through the live 60s
  `engine.tick()` loop into both fixed functions; nothing here is an
  unwired/uncalled subsystem.
- `rebuild_portfolio` (boot/replay) does not import this module; the one
  raise this diff touches is a removal, not an addition, and mutation-testing
  it reproduced the exact original crash, confirming the fix genuinely closes
  it without opening a new one on any path `rebuild_portfolio` walks.
- Live-ledger replay (`rebuild_portfolio` then `build()`) completed clean, no
  traceback, against a copy that was deleted afterward.

**safe_to_merge = true.**
