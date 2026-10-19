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
