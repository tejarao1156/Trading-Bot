# Finished steps: build plan of Wed 25 Nov 2026 evening to Fri 27 Nov 2026

The heartbeat of `docs/PLAN-2026-11-25-EVENING-BUILD.md` writes the finished steps of that file here, newest first, every minute.

<!-- DONE-STATUS:START -->
**Finished steps, newest first** (written 2026-11-25 19:42 ET by the heartbeat)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| | **DONE (12)** | | | | | |
| D12 | D12: remove the model layer from the code and the UI: research (wiring + gap hunt), brief, build, review, verify, merge | done | 100% | done 19:29 | — | LIVE; independent verifier VERIFIED WITH NOTES (0 diffs in 3,150 Engine.tick scenarios; 36/37 mutants) |
| E2 | E2: profit floor sell level 0% to +5%: wiring research, tests first, build, review, verify; merge after 16:00 | done | 100% | done 18:07 | — | LIVE (row 0.05, boot line +5%) |
| JR | Join rehearsal in a scratch clone: E2 + D12 onto af6915bf, conflicts, resolution patch, targeted tests | done | 100% | done 17:52 | — | no conflict either order; same tree; only D12's own 2 red tests (being fixed) |
| D12R | D12 review, part 1 (committed source up to 7014be9a): money differential, page and Sell, config freeze, routes, imports, mutants | done | 100% | done 17:28 | — | MERGE AFTER FIXES: no money-path defect; 0 diffs in 700 Engine.tick scenarios; 2 red tests + 3 should-fix + notes |
| TL | My own check scripts after the model layer goes, and the after-restart check golive_25nov_check.py | done | 100% | done 17:04 | — | scripts tolerant of D12 and the 13:00 close; golive_25nov_check.py: before 16/16, after fails on the 10 expected |
| D8 | Monitor tools for the Fri 27 Nov 13:00 close | done | 100% | done 16:52 | — | monitor + validate read the 13:00 close; drift check passes for 2026 |
| D9 | Replay-R7 single-session check (20 Nov: 9 lots, +$973.76) | done | 100% | done 16:40 | — | reproduces: 9 lots +$973.76 at floats 2000 and 5000 on af6915bf; before-side figures equal; hash moved to 2512ca2c929d (new keys) |
| D11 | D11: research: do we need the LLM council? (wiring; record and cost; read only) | done | 100% | done 15:02 | — | answered No; wiring and record agree |
| E1 | E1: the loss when a lot falls right after the buy: research (data, code trace, earlier research), then a build only on confident: yes | done | 100% | done 14:29 | — | confident: no; 13 rules tested, none passes; nothing built; 3 questions for him |
| D6 | D. Spread test in replay: the tightest-spread contract of the same expiry (research only) | done | 100% | done 12:38 | — | spread 3.65% -> 3.26% of the mid (a tenth, about $3-4 a lot); contract choice moves the cost little |
| D1 | Research: dynamic (per-contract) take-profit: replays + 3 Opus agents (code trace, earlier research, literature) | done | 100% | done 12:36 | — | no per-contract rule beats 15%; the spread and the stops are the levers |
| D2 | Status file with every item, the best things and the plan (this file) | done | 100% | done 12:36 | — |  |
<!-- DONE-STATUS:END -->
