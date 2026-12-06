# Lessons

Written by /aar-loop after each session's After Action Review. Read this file before starting a new task in this project. Every entry should be concrete and checkable, never vague.

## 2026-10-19 -- This repo path contains 'https:', so PYTHONPATH=<worktree>/src splits at the colon and Python imports the main checkout instead. Print tbot.__file__ in every test run, and run worktree tests from a 'git archive' export to a path with no colon.
- Expected: The import check in .claude/worktrees/integration-1019 tests the integration branch.
- Actual: On 19 Oct 2026 the check printed the MAIN checkout's src/tbot/__init__.py, so it tested main, not the integration branch.
- Why: PYTHONPATH uses ':' as its separator, and the editable install of main answers the import. Fix plan proposed (CLAUDE.md Working practice), not applied.
- tags: testing,worktree,pythonpath,fix-proposed

## 2026-10-19 -- A background agent with no progress output stalled after 600 s and lost the whole run. Every agent brief for work longer than 10 minutes must require one progress line in scratch/progress.txt after each step, and split work into runs of 10 minutes or less.
- Expected: The simple-rule replay agent (16 Oct 2026) finishes its test in about 75 minutes.
- Actual: The agent stopped with 'Agent stalled: no progress for 600s' and wrote no file. The re-run with progress lines worked until the operator stopped it.
- Why: The agent ran one long silent step. The watchdog stops an agent after 600 s with no output. Context lesson; the rule is in every brief since 18 Oct.
- tags: agents,stall,watchdog

## 2026-10-19 -- Agent-judgement confidence numbers moved a lot after refuters (TSLA condor 35% to 12%; P1 pass 77% to 66%; P1 20% to 12.7% to 15%). Show the operator a confidence number only with its kind (S, P or E), its range, and the word 'opinion' when the prior decides it (CONFIDENCE-RATE.md section 2c).
- Expected: The first confidence numbers that agents gave stay near their final values.
- Actual: Refuters R3 and R5 and the Stage 2 test changed several numbers by 10 to 23 points; the first numbers were too high.
- Why: Each agent set its own prior and likelihood after it read the result; nothing hashed the inputs. Context lesson; the rules exist in CONFIDENCE-RATE.md 2c.
- tags: confidence,refuter,calibration

## 2026-11-19 -- Before advising an exit setting, re-base every replay to the exit rules live on the decision day and name that rule set in the table header. A replay that uses an outcome the live rules forbid (an overnight hold after the same-day sale went live on 19 Nov) can flip the advice.
- Expected: The 12-lot give-back replay (N15 brief) ranked the settings for tonight's paper decision: 35% best (+$360 against +$25 at 25%).
- Actual: On 19 Nov 16:26 ET the check (gap-audit C-refute) re-based it to same-day on all 21 lots: every setting lost $184-687 against no give-back, and 35% was the WORST. The 35% lead came from one overnight lot (+$395). My Q12 advice was wrong for about an hour.
- Why: The replay used real overnight outcomes; the same-day sale rule removed them. Fix plan proposed (CLAUDE.md section 5), not applied.
- tags: replay,exits,long_term,fix-proposed

## 2026-11-19 -- Age an option quote by the vendor's quote_time (quote_age_for), never by ingest_ts. The chain fetch's warm cache re-writes copies up to 900 s old (WARM_MAX_AGE_S) with a fresh ingest_ts, so every reader that ages a row by ingest_ts or snapshot_ts takes an old bid for a fresh one.
- Expected: Shadow what-if grades (learning/shadow.py resolve_due), the end-of-day review's exit bid and the learning-loop replay use current prices.
- Actual: 19 Nov: 43.8% of session book rows and 84.6% of warm-tier rows were carried copies; 78.7% of long_term what-if exit bids were copies (p90 668 s, one 850 s); 14.2% of those grades flip win/loss on the next fresh bid.
- Why: resolve_due picks the row nearest in snapshot_ts with no age or carried check; replay.py stamps last_bid at ingest. Fix is plan item N22 (fetched_at/carried flag, then its readers); a code change waiting for the operator's go.
- tags: data,warm-cache,shadow,grading,fix-proposed

## 2026-11-19 -- Before writing a reading of the operator's words into a plan (wish, yes, build order), search the transcript for MY OWN reply within 5 minutes after his message; a promise I made there (for example 'Plan: item N15, built tonight') decides the reading.
- Expected: Plan v4 stated why N15 needed his explicit answer.
- Actual: Plan v4 said his 11:57:05 words were 'a wish, not a build order', but at 11:58:44 I had told him 'Plan: item N15, built tonight after the close'. The gap audit's check (A-refute) caught it; the true reasons were new evidence and his 18 Nov 21:09:55 rule 'give me report befor eadding'.
- Why: I read only his message, not the conversation turn. Fix plan proposed (memory file quote-the-operator-verbatim), not applied.
- tags: operator-words,plans,transcript,fix-proposed

## 2026-11-19 -- Every brief for an agent that reads the 8-year TSLA tape (the Databento files) must say: mask every row after 2025-09-16 before any value is used; the final year is sealed for one out-of-sample test (LEDGER line 35, prereg.py:124).
- Expected: The 19 Nov entry-timing study (losing-trades B) would screen rules on the open tape only.
- Actual: Its five tape scripts loaded both files with no date mask: all 251 sealed sessions (2025-09-17 to 2026-09-16) were read, so the one-time final-year test is spent for clock, first-move and distance-from-open rules. The refuter re-ran the tests on a masked loader.
- Why: My brief did not name the seal. Fix plan proposed (a standard paragraph in every tape-reading brief; a loader that refuses unmasked reads), not applied.
- tags: research,sealed-data,briefs,fix-proposed

## 2026-11-20 -- A test that matches text written by other code (an adapter, the engine, the API) must take its strings from that code: import the constant or read the real texts from the source. Never type the expected text into the test.
- Expected: The page's 'an order may exist' warning (N16) shows for every engine and adapter text that means an order may be live.
- Actual: On 20 Nov the page test passed on a string the builder invented ('outcome unknown'); none of the 9 real texts matched the page's pattern until commit 3fc83bac.
- Why: The test and the pattern were written from the same wrong guess, so the test could not fail. Fix applied in code (3fc83bac); rule for briefs proposed (n-common-brief.md), not applied.
- tags: testing,page,fix-proposed

## 2026-11-20 -- Every builder, reviewer and verifier brief must say: put shell text only in quoted here-documents (<<'EOF'), and never run a writing command with the live checkout as the working directory.
- Expected: A verifier only reads the live checkout and writes its report in its own worktree.
- Actual: On 20 Nov the G-loop verifier wrote its report through an unquoted here-document from the live checkout; words of the report ran as commands there. Checked after: git status showed only the known docs, caches unchanged, the bot fine.
- Why: An unquoted here-document expands backticks and dollar signs. Tonight's gap-hunt brief has the rule; adding it to ~/tbot-wt/n-common-brief.md is proposed, not applied.
- tags: agents,shell,live-checkout,fix-proposed

## 2026-11-20 -- After two fix rounds in which each fix moves the defect somewhere else, cut the item from the night's build and carry it to a design round. Do not start a third patch on a money path.
- Expected: N4 (the 16 s chain read wall) is fixed in one review round and joins the 20 Nov build.
- Actual: Round 1: the breaker could open earlier than R4's send-order rule (11 of 300 sequences). Round 2: both rules held, but a hung host got 90 requests against R4's 36 and an abandoned probe closed the breaker. N4 was cut at 13:51 ET and carried as F-N4; the rest of the join went live.
- Why: Each patch changed the breaker counting, which shares state with R4's send-order rule; the design, not the code, was wrong. Context lesson (systematic-debugging's three-fix rule, applied at two on a money path).
- tags: process,fix-rounds,chain

## 2026-11-20 -- A guard that refuses work while a marker file exists must ignore a marker older than the job it marks can run, and print 'stale marker' on the row it holds back.
- Expected: The validation board's heavy checks (test groups, browser checks) run each evening outside market hours.
- Actual: ~/tbot-wt/r4-night-check.running (0 bytes, 18 Nov 08:30) blocked every heavy check until 20 Nov 21:41; 19 rows kept results from 17-18 Nov with no sign. Found by the gap hunt (OPS-2).
- Why: board_gate._default_heavy_guard refused on the file's existence only. Fix applied 20 Nov 21:41: a marker older than 6 h is ignored, heavy checks wait for mains power with that reason, the marker moved to r4-night-check.running.stale-2026-11-20.
- tags: ops,board,fix-applied

## 2026-11-20 -- When a plan step has a start time (the 16:05 full suite), arm a timer for it when the plan is written (a ScheduleWakeup or Monitor at that minute). Do not rely on attention during other work.
- Expected: The full suite on the join head starts at 16:05 ET, right after the close.
- Actual: On 20 Nov it started at 16:40 and ended 17:01; I told the operator 'the audit starts 15:50' at 16:40. The merge then waited for mains power until his 21:1x words.
- Why: Several agents' reports arrived around 16:00 and no timer was armed for 16:05. Fix proposed: every dated plan step gets a wake-up armed in the same turn; not applied.
- tags: process,timing,fix-proposed

## 2026-11-20 -- Run the GET-only headless render of the live dashboard (every tab, console errors, non-GET count) in every evening review, as a standing plan row, not only when the operator asks.
- Expected: UI issues are found by the evening review before the operator sees them.
- Actual: On 20 Nov the operator asked at 16:39:40 ET whether his UI changes were looked at; the live audit then found 20 new issues (UI-N1 to UI-N20). Tonight's render after the go-live also showed a 'PAGE NOT CURRENT' header while three refuters read the API (cause not confirmed).
- Why: The plan had page code reviews but no live render row. Fix proposed: a 'live render' row in each day's plan template; not applied.
- tags: dashboard,process,fix-proposed

## 2026-11-20 -- After any commit on the live branch (even docs only), run 'git merge-base --is-ancestor base_tsla <rollback branch>'. A rollback branch built on an older tip cannot fast-forward, so the rollback the CLAUDE.md entries describe would refuse.
- Expected: ll/n-rollback-1120 stays a one-step fast-forward rollback for tonight's go-live.
- Actual: On 20 Nov my docs commit 99493c58 moved base_tsla; the rollback branch (d063aa25, on 32c4ed56) no longer fast-forwarded. Caught at once by the ancestry check and rebuilt as 909fc4c9 (code = 6a426998).
- Why: The same trap as R4's ll/r4-rollback on 18 Nov (CLAUDE.md, the 18 Nov chain entry). Fix applied: the check is written into the Monday plan's state table and BUILD-STATUS.
- tags: rollback,git,fix-applied

## 2026-11-21 -- After ANY integrator commit on a join branch (even a test-only one), run every tests/*cannot_reach*, *boundary*, *import* and moved-module guard before the next step; a test file can break a guard as easily as source can.
- Expected: Tonight's integrator guard fix (166e49a2) and the CLAUDE.md entry test (dc579241) were checked by their own tests and merged.
- Actual: Both broke the moved-module guard (test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved): one walked risk/ but not paper_trading/risk/, the other spelled moved modules by their old paths. Found only by W2-MONEY's wider regression; fixed on the join.
- Why: The checks run were scoped to the files changed; the guards that scan every file were not in the scope. Fix applied: the go-live checklist runs all guards after each integrator commit.
- tags: integration,guards,fix-applied

## 2026-11-21 -- There are TWO moved-module guards (test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved.py for paper_trading, test_a_boundary_test_kept_guarding_a_shadow_module_path_after_it_moved.py for shadow_learning). Select guards by the glob '*kept_guarding*' plus '*cannot_reach*', '*boundary*', '*import*', never by the one file that fired.
- Expected: The join fix 4d15762f (old module paths built from two parts) cleared the moved-module guard.
- Actual: It cleared the paper guard only. The final wave-1 full suite (e941d3cd, 21 Nov 15:19 ET) failed 3 cases of the shadow guard: the same test file still spelled three shadow-side old paths whole. Fixed in 02ffbc17.
- Why: After 4d15762f I re-ran the guard that had fired, not the family. Fix applied: the join checks now run every file matching the globs above (25 files) plus every test file that reads CLAUDE.md.
- tags: integration,guards,fix-applied

## 2026-11-21 -- A join fix that edits a line another commit added can break a rollback order CLAUDE.md already states. After any join fix, run tests/test_night_21_nov_claude_md_entries.py (it applies every stated order on a clone) from a git checkout, not an export.
- Expected: The G3 entry's order "166e49a2 a7700b58 ..." stayed clean after 4d15762f.
- Actual: 4d15762f changed the risk-folder line that 166e49a2 added, so `git revert 166e49a2` conflicted. Found by the rollback test on 21 Nov, after the final full suite; the entry now restores that one file at 166e49a2^ first (166e49a2 touches only that file), and the harness has a `restore` step.
- Why: The rollback test needs .git, so the export-based full suite skips it; I ran it only after the full suite. Fix applied: it is part of the join checks after every join fix.
- tags: integration,rollback,fix-applied
