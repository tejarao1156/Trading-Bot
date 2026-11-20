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
