# Verification of fix group M1-1 (commit f3c4477)

- Verifier: independent. I did not write this fix. Every number below comes from running the code, not from the author's report.
- Worktree: `.claude/worktrees/wf_a5974e5e-40c-6`, checked out with `git checkout --detach f3c4477`.
- Commits verified: `bbfb05b` and `f3c4477`, on top of base `617604c`.
- Files changed:
  - `src/tbot/compute/polarity.py`
  - `tests/test_polarity_reads_what_the_headline_says.py` (new file)
  - `tests/test_news_to_trade_panel.py` (3 tests added)
- The fix claims to close `BLIND-RUN-BCD-M1.json` survivors[1] and survivors[2]:
  - **survivors[1]:** the negation window crosses the headline join, and only the first occurrence of each word is scored.
  - **survivors[2]:** bare topic nouns (growth, top, profit, fine) score as directions, and an explicit UNCLEAR prior falls through to the keyword reader.

Note on location: the harness isolates this verifier to its worktree and refused a write to the shared checkout. These notes therefore live at the worktree copy of `docs/audit/fix-M1-1-verify.md`. This file is the only change in the worktree.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite (counted from junitxml) | **3,991 tests, 0 failures, 0 errors, 9 skipped** (190.6 s) |
| The 9 skips | All are unrelated to this change: 6 need the network, 1 is a broker spread-fill skip, and 2 say "the live ledger has moved on". None is in a changed file. |
| Added test functions that fail when their defect is put back | **16 of 16** |
| Added test cases (parametrised rows counted separately) | 56 cases. **51** fail under at least one mutation. **5** are requirement-zero anchors that no mutation related to this fix breaks (see section 2). |
| Decorative test functions | **0** |
| Call path from `tbot.app:main` | Traced. The fixed code is on the live trading path and on the dashboard path (section 3). |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. The replayed book matches the live `/api/account` to the cent. |
| New `raise` statements | None. The only `+` line containing "raise" is test data ("Tesla raises prices..."). |
| Boot or replay path reaching `polarity.py` | None directly. `build()` ran over the full live ledger without error. |
| Blocking issues still open | 0 |

## 1. Lint and full suite

- **How pytest imports the code.** Plain `python -c "import tbot"` resolves to the main checkout, through the editable `.pth` file. pytest instead puts the worktree's `src` first, via `pythonpath = ["src", "."]` in `pyproject.toml`.
- **Proof that the worktree code was tested:** a mutation made only to the sandbox copy's `src` turned the new tests red. So pytest ran the code in the tree it was pointed at, not the main checkout.
- **Command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree.
- **Counts,** parsed from the junitxml (every `testcase` element counted by hand, which agrees with the suite attribute):
  - tests = 3991, failures = 0, errors = 0, skipped = 9.
- **The new file ran.** It has 53 cases in the full run, and none failed or was skipped.
- **Lint.** `ruff check src tests scripts` passed.

## 2. Mutation proof

### Method

- All mutations ran in a **sandbox copy** of `src/`, `tests/`, `scripts/` and `pyproject.toml` inside the worktree. The full suite was running at the same time, so the real tree was never edited.
- Each mutation is a string replacement in `polarity.py`, and each replacement asserts it matched exactly once.
- For each mutation:
  1. Run both touched test files.
  2. Parse the junitxml.
  3. Restore `polarity.py`.
- **Baseline:** 56 added cases, and all 56 pass.

### Mutations that put back the audited defects

| mutation | what it puts back | cases that fail |
|---|---|---|
| M1 | Negation window without the clause split. This is the leak across the " . " join. | 12 |
| M2 | `re.search` instead of `re.finditer`, so only the first occurrence is scored. | 2 |
| M2b | Comma no longer ends a clause. | 1 |
| M3a | Bare `\btops?\b` +0.8 | 5 |
| M3b | Bare `\bgrowth\b` +0.5 | 2 |
| M3c | Bare `\bprofit(able)?\b` +0.6 | 2 |
| M3d | Bare `\bfine(s\|d)?\b` bearish | 2 |
| M4 | Explicit UNCLEAR prior made final. This is the overreach tried in `bbfb05b` and reverted in `f3c4477`. | 8 |
| PREFIX | The whole pre-fix `polarity.py` from `617604c` | 24 |

### Probes for requirement zero: over-tightening and loss of direction

| mutation | cases that fail |
|---|---|
| Z1: drop the "top ... estimates" rule | 2 |
| Z2: drop the "profit/growth + verb" rule | 2 |
| Z3: drop "swings to a profit" | 1 |
| Z4: drop "faces ... fine" | 1 |
| Z5: unmapped classes return unclear (the old machine that could only buy puts) | 27 |
| Z6: prior ignored, so the words always decide | 1 |
| Z7: `_CLAUSE_END` splits on every space, which kills all negation | 3 |
| Z8: drop `\bfined\b` | 1 |

### Which mutation proves each added test

**In `test_polarity_reads_what_the_headline_says.py`:**
- `test_a_negation_in_one_headline_does_not_flip_the_next_headline_in_the_cluster` (8 classes): M1, PREFIX
- `test_a_negation_ending_one_sentence_does_not_reach_into_the_next`: M1, PREFIX
- `test_a_negated_first_occurrence_does_not_hide_a_plain_later_one`: M1, M2, M2b, PREFIX
- `test_every_headline_in_a_cluster_is_read_not_only_the_first_mention`: M2, PREFIX
- `test_a_ceo_halt_or_price_headline_still_carries_the_direction_its_words_state` (6 rows): M4
- `test_the_engine_keeps_its_put_route_for_a_halt_headline`: M4
- `test_the_top_engineer_departing_is_not_a_reason_to_buy_calls` (2 rows): M3a, PREFIX
- `test_growth_top_profit_and_fine_are_topics_not_directions` (7 rows): every row fails under its own M3a, M3b, M3c or M3d, and under PREFIX
- `test_a_profit_that_falls_is_bearish_not_a_tie`: M3c, PREFIX
- `test_a_directional_headline_still_resolves_after_the_tightening` (15 rows): 10 rows fail under Z1, Z2, Z3, Z4, Z7 or Z8
- `test_a_bullish_cluster_in_a_class_the_words_decide_still_resolves_up` (8 classes): Z5
- `test_an_established_direction_still_decides_the_cluster`: Z6
- `test_the_engine_does_not_read_a_bullish_cluster_as_a_put`: M1, PREFIX

**In `test_news_to_trade_panel.py`:**
- `test_the_panel_does_not_show_a_put_for_a_cluster_whose_negation_leaked`: M1, PREFIX
- `test_a_ceo_share_purchase_that_lifts_the_stock_reads_up_on_the_panel`: M4
- `test_a_top_engineer_departing_is_unclear_on_the_panel`: M3a, PREFIX

### Notes on the counts

- The M4 guards do **not** fail under PREFIX. This is correct: the pre-fix code never made UNCLEAR final either. These tests guard the overreach that was reverted, and M4 proves them.
- Five rows of `test_a_directional_headline_still_resolves_after_the_tightening` pass under every mutation above:
  - "Tesla beats delivery estimates"
  - "Tesla deliveries beat estimates, shares surge"
  - "Tesla misses delivery estimates"
  - "Tesla stock slumps as deliveries fall"
  - "Tesla to hold its annual shareholder meeting in Austin" (unclear)
- These five are anchors for behaviour the fix does not change. They would catch damage to the core lexicon, but not a regression of this fix. I do not count them as decorative, because the test function they belong to is mutation-proven. They are recorded here so nobody counts them as regression guards.

## 3. Call path from `tbot.app:main`

**Trading path.**
1. `main` (`app.py:4779`)
2. `_run_loop`, or `_serve` (`app.py:4960-4963`)
3. `_supervised` (`app.py:5015`)
4. `Application.run` (`app.py:5039`, then `1243`)
5. `run_once` (`app.py:954`)
6. `self.engine.tick(at)` (`app.py:1057`)
7. `Engine.tick`, which calls `self.propose(snapshot, clusters, result)` inside a try/except that records the error (`engine.py:1242`)
8. `propose`, the closure from `_make_proposer` (`app.py:3140`). It is wired in `build` (`app.py:4704`).
9. `publish_view` (`app.py:3154`)
10. `build_view` (`app.py:2169`)
11. `direction_for_cluster(cluster)` (`marketview.py:902`)
12. `read_polarity` (`polarity.py`)

**Lab path.** `Application.run` calls `_run_lab` (`app.py:1375`), which calls `publish_view`, and from there the same chain as above.

**Dashboard reader.** `web/api.py:4402` calls `direction_for_cluster`, which feeds `/api/news_to_trade`. The 3 added panel tests exercise this endpoint.

### Upstream and downstream

- **Writer.** The news clusters are built by the news stage on every 60-second cycle. `direction_for_cluster` is a pure function of `cluster.event_class` and the first five titles.
- **Readers.**
  - The engine: `build_view` produces `view.reading.direction`, which becomes the contract side.
  - The dashboard: `/api/news_to_trade` stories, in the `direction` field and the chart verdict.
  - Both import the same single resolver, so they cannot disagree.
- **Across a restart.** Nothing is persisted. The direction is recomputed from the stored clusters on every cycle.
- **Venue.** Not per-venue. The direction is market-level.
- **"A cycle never raises."** The fix adds no raise. `propose` is also wrapped in try/except at `engine.py:1242`.

## 4. Live-ledger replay

### How the replay was run

- `~/.trading-bot/tbot.sqlite3` was opened **`mode=ro`** and copied **once** into the worktree with the sqlite backup API. The copy was 120,303,616 bytes.
- Environment for the run:
  - `TBOT_DATA_DIR` and `TBOT_SQLITE_PATH` pointed at the copy's folder, so `lessons.json`, `trials.json` and `mirror_queue.db` were written there and not into the live directory.
  - `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set present-but-empty.
  - `app._WEBULL_ARMED_AT_START` was forced to `False`.
  - The working directory was the worktree, which has no `.env`.
- `socket.connect` and `create_connection` were blocked. 0 connection attempts were recorded.
- The copy and every side file were **deleted** afterwards.

### Results

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998, 0 open.
  - This used the repo's `tbot.storage.db.connect`. My first attempt used a bare `sqlite3.connect`, and the tuple rows raised `TypeError` inside my harness, not in the code under test.
- **`build()`: OK.**
  - The log says "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two pre-existing messages also appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed. Neither message involves this change.
- **The book matches the live bot to the cent.** A read-only `curl /api/account` returned cash 957.7500341999998 and float_equity 847.719137.

## 5. The fix run over stored news (from the same copy)

I compared the pre-fix `polarity.py` from `617604c` with the fixed one on real stored data.

### Every distinct stored title

- 6,769 distinct titles; **230 reads changed**:
  - up → unclear: 214
  - unclear → down: 8
  - down → unclear: 6
  - down → up: 1
  - unclear → up: 1

### Tesla-relevant titles

- Relevance was judged with `news.SYMBOL_SPECIFIC_SOURCES` and `_RELEVANCE`, which is the same test as `NewsItem.is_relevant`.
- 1,968 distinct titles; **52 changed**:
  - 51 moved to unclear.
  - 1 moved unclear → down: "Airbnb tops consumer discretionary gainers even as travel stocks tumble...". It now reads only "tumble".
- The code comment says "1,921 ... 47 reads moved, every one to unclear". The corpus has grown since that was written, and today there is one exception.
- **Not blocking.** The comment is out of date. The behaviour is consistent with the fix.

### Stored clusters

- 2,076 stored clusters, re-resolved with `direction_for_cluster` and their stored event class. **62 changed**:
  - up → unclear: 57
  - down → unclear: 3
  - unclear → down: 1
  - down → up: 1
- The down → up cluster is this one: "$TSLA . $TSLA back to $400?? . $TSLA no hope . $TSLA launch time 🚀...".
  - Before the fix it read "not launch", because the "no" in "no hope" leaked through the join into the next headline. That is survivors[1]'s own mechanism, reproduced on live data.
- **No stored cluster ever reached the 0.40 news floor.** The maximum stored confidence is 0.336. So none of these changes would have altered a historical trade decision.

## 6. For the operator (not blocking)

- **A comma now ends the negation window.** A headline like "Tesla did not, as feared, miss estimates" loses its negation and reads down. I found no such headline in the stored corpus.
- **"launch" (+0.4) is unchanged by this fix.** It still makes "$TSLA launch time 🚀" read up. That comes from the existing lexicon, not from this diff.

## 7. Cleanup

- Ledger copy deleted. Sandbox copy, probe scripts, junit files and every `__pycache__` / `.ruff_cache` deleted.
- Before this notes file was written, `git status --porcelain --ignored` in the worktree was empty.
- The worktree is detached at `f3c4477`. Its only change is this notes file.
- No order was placed, cancelled, amended or previewed. The launchd bot was not touched. The only contact with it was read-only `curl` to `/api/account`.
