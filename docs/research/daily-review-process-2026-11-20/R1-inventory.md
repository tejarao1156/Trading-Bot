# R1 (DR-1): Inventory of every review, tuning, change-record and lesson mechanism, and the gap to his ask

Written Fri 20 Nov 2026, 14:14 ET (clock read with `date`). Read-only research. No code, setting, row or process was changed.
Ledger opened `mode=ro` with `query_only=ON`. API by GET to `127.0.0.1:8787` only. Logs and files under `~/.trading-bot` read only.
No `.env`, no credential, no network, no pytest, no subagent, no skill.
Labels: **M** measured (read from the live host or the code in this session), **I** inferred, **O** opinion.
Under 30 independent observations every figure is "insufficient"; under 10 it is "noisy" (CLAUDE.md section 5).
Nothing here claims an edge.

His ask (20 Nov 2026), in four parts. I number them so the gaps can point to them.
- **A1** Every day, before anything starts: understand what went wrong, what went well, and what enhancements were made.
- **A2** Use more than the previous day. Look at the previous week's changes and why they were made, so the same mistake is not repeated.
- **A3** If possible, after each market close the system applies these rules by itself.
- **A4** (13:43) Store in the repo the gaps found each day, why each rule was taken, and what happened.

---

## 1. The answer in ten lines

1. Twelve reviewers, learners or tuners exist (table 1). Only two move a number by themselves: `calibrate` (global, every cycle) and `shadow_auto_promotion` (nightly, shadow strategies). M
2. `shadow_auto_promotion` has never applied a change. Its input is a `proposed` row from `parameter_tuner`. The tuner wrote 0 `proposed` rows in every pass from 13 to 19 Nov (all `insufficient`). The three tables behind it hold 0 candidate rows and 0 auto-promotion rows. M
3. The shadow strategies made 0 graded own trades from 30 Oct to 19 Nov. The first own `macd_rsi` trade since then is today's (1 row, LOSS, 20 Nov). So "after each close the system applies the rules" has no actor that can fire. M
4. The new EOD review (item 18) is the only piece that reads yesterday's data with a per-strategy line. It is a manual script: it ran once (19 Nov 16:41 ET). It reads one day, plus the last 3 traded sessions for its "off" rule. It sets nothing. M
5. The nightly rule loop (the multi-session judge) has never run: no `rule_loop.sqlite3`, no `rule_loop/` folder, no LaunchAgent, no log. `rule_loop_enabled` is true in the settings cache. M
6. No single place lists every settings change with its reason and its later outcome. The facts are spread over six places (table 2), in prose, in different shapes. M
7. `config_sync --set` keeps only the latest value, note and time of each setting. It prints old and new on the console and then forgets them. The version-bump row says only "config_sync --set wrote one of this strategy's tunable keys". M
8. The EOD review has a `changes` block that the next review reads. On 19 Nov it was `[]`, although 9 shadow rows were set on 18 Nov at 14:19 ET and one more on 19 Nov at 06:17 ET. M
9. Nothing stops a change that failed before from being made again, except: the exact same value is not auto-applied twice, and the rule loop refuses a rule in a dead family. Neither covers a hand-set row. M
10. LESSONS.md has 7 entries. Five say "fix-proposed". The four of 19 Nov are not applied: CLAUDE.md has no text for two of them (0 hits for "re-based to the rules live" and for "sealed"). Only an agent that reads the file at session start sees them. M

---

## 2. Table 1: reviewers, learners and tuners

Columns: reads (window) | decides or writes | runs when, and did it run in the last 5 sessions | records WHY | checks AFTER a change | blocks a repeat of a failed change | paper or shadow.
"Last 5 sessions" means Mon 16, Tue 17, Wed 18, Thu 19, Fri 20 Nov (Fri not closed yet). Sources: state files under `~/.trading-bot/`, `logs/tbot.err.log`, `logs/llm_sidecar.out.log`, the ledger.

| # | Mechanism (file) | Reads (window) | Decides or writes | Runs when; last 5 sessions | Records WHY | Checks AFTER | Blocks repeat | Paper / shadow |
|---|---|---|---|---|---|---|---|---|
| 1 | **Calibration + reflection** (`learning/calibration.py`, `loop.py`, `reflection.py`; app `_learn`) | All resolved real trades (`lessons.json`: 96 resolved, 2 pending), point in time, floors 30 (some 20) | Writes `calibration.json`: confidence band floors, source weights, repricer error, per-path win rate and verdict. Moves live numbers | Every cycle. Last write today 13:47 ET. M | One reason string per live adjustment, current state only (`band:watch` 0.40 to 0.45, `repricer:model_error_abs` 0.2 to 0.028). No history of past adjustments. M | No. Each cycle recomputes from all trades | No | Global. Touches no strategy parameter. Real (paper) trades only |
| 2 | **`parameter_tuner`** (`learning/parameter_tuner.py`) | Each strategy's independent graded outcomes **since its current parameter version** (floor 20; it checks the floor twice) | Writes `strategy_parameter_proposal` (12 rows) and `..._history` (10 rows). Proposes one bounded nudge (a third of the way to a median-of-winners target); never applies | Nightly after the close, plus click-driven passes. Ran 17 Nov 16:01, 18 Nov 10:56 and 16:00, 19 Nov 16:01; on 16 Nov only click passes (02:51, 08:47, 10:57). Every pass: "10 key(s) checked, 0 proposal(s), 10 insufficient". M | Yes, per row: `reason` text (why insufficient) and the proposal's n and target. All 12 rows are `insufficient`. M | No | No (a rejection does not overwrite a live `proposed` row) | Both. 7 shadow keys, 3 `long_term` keys |
| 3 | **`parameter_candidates`** (`learning/parameter_candidates.py`) | Every cycle. Only `proposed` rows | Writes `strategy_parameter_candidate` (counterfactual fire per proposed value). Floor 30 for its own verdict | Called every cycle. Idle: 0 rows, because 0 `proposed`. M | Per candidate row: value, direction, entry, result | Yes, by design: grades the proposed value on later cycles (never ran) | No | Shadow strategies; also builds a `long_term` candidate |
| 4 | **`shadow_auto_promotion`** (`shadow_learning/learning/shadow_auto_promotion.py`) | The proposed value's candidate rows (floor 5 independent trades) | The only nightly **writer** of a live settings row with no human step. Via `apply_tuned_row`, bumps the parameter version, writes `strategy_parameter_auto_promotion` | Nightly 16:00. Ran 17, 18, 19 Nov 16:00-16:01: "0 candidate(s) checked, 0 applied, 0 not applied". `strategy_parameter_auto_promotion`: 0 rows. `/api/shadow_auto_promotions`: `[]`. M | Yes, richest record in the repo: old, new, n, reasons, note, time (0 rows yet). M | No | **Partly**: `_already_applied` refuses the exact same (strategy, key, value) twice; it also refuses when the live value moved since the proposal | Shadow only. Never `long_term` (three ways). Prod pinned off |
| 5 | **`compute_eligibility` + `drive_earn_back`** (`learning/tier_promotion.py`, `shadow_learning/learning/drive_earn_back.py`) | `opening_drive` shadow record since parameter version 1 (17 Sep): 47 trading days, 107 trades, 23 wins (API). Bar: 30 trades, 5 days, 80% win, avg P&L >= $0 | Writes only a once-a-day state marker. Logs and serves the verdict | Nightly 16:00. Ran 16, 17, 18, 19 Nov: the same line each night, "win rate 21.5% ... average P&L $-17.68". M | The reasons list on the API ("win rate 21.5% is below the 80% bar") | No. It is a readout | No | `opening_drive` only. The override key stays false (M: config cache) |
| 6 | **LLM council** (`llm/param_council.py`, sidecar `llm/shadow.py`) | Pending `proposed` rows (needs one). Since 15 Nov: real trades, TSLA day, the key's recent proposal trend | Writes a board file only. Five closed questions per proposal. No number from a model | `council_nightly.json`: `ok`, 1 attempt, 20 Nov 00:31. I: it has nothing to review (0 `proposed` rows) | Reasons on the board (160-char cap) | No | No | Advisory. Reaches no setting |
| 7 | **Daily LLM review + discussion** (`llm/daily_review.py`, `daily_review_inputs.py`, `llm/shadow.py`) | One day: each strategy's funnel and trades. Real P&L and GEX series since 9 Nov | Two closed questions per strategy; boards `llm_daily_review_board.json`, `llm_daily_discussion_board.json`. Writes nothing the bot reads | After the close, sidecar. **Failed 16 Nov, 17 Nov (3 tries), 18 Nov (3 tries)**; `ok` 19 Nov 16:18 on the paid fallback (69 calls, 46,161 in / 33,975 out tokens). Boards hold 2 days (9 Nov, 19 Nov). M | Free-text reasons per model, capped. 19 Nov quality: `long_term` trades question got 1 of 3 answers and it was `REVIEW`, "missing or unrecognised field" (verdict `INSUFFICIENT_PANEL`); the `opening_drive` discussion reply is `{"": "Discussion of ..."}`. M | No | No | Advisory. Section 3 boundary: no model number is a measurement |
| 8 | **Strategy Lab** (`research/lab`, `lab_events.jsonl`) | Every cycle. 27 books, fixed specs, simulated fills | Journal of simulated opens and closes. Feeds nothing back | Every cycle (file 32 MB, last write 14:05 ET today). M. 18 Nov brief: 549 closed simulated trades since 14 Sep, net -$15,495.93 (the brief did not audit them) | Each book has a hypothesis string | Grades book results, not changes | `lab_gates.NEVER_LOOSENED` keeps some keys fixed | Shadow only |
| 9 | **EOD review** (`research/eod_review.py`, `scripts/eod_review.py`) | One day (usable minutes only, degraded windows out). For the line: that day's independent own trades since the version bump. For "off": the last 3 traded sessions. For judging a change: all rows since a recorded change | Writes ONE file `docs/research/eod/<date>.md`. Sections: data quality, what each strategy did, funnel, opportunities, one tuning line per shadow strategy (keep, loosen, tighten, off), changes block. Sets nothing | **Manual script**, refuses 09:20-16:05 ET. Ran once from the script: 19 Nov 16:41 ET. 18 Nov was done by hand. 16 and 17 Nov: none (built 18 Nov). 20 Nov: due after 16:05. M | Yes, per line: evidence, why, judge, retire rule. The retire rule is text, not code. M | **Only if the change was recorded** in the changes block (`judge_change` on rows after the change). 19 Nov: "No change was recorded in an earlier report". M | No | Shadow lines only. Paper: "needs your word", no key, no value |
| 10 | **Hand-written EOD review / AAR** (`docs/research/eod/2026-11-19-review.md`, `2026-11-18-by-hand.md`) | One day, by the agent from the ledger, log, API and the day's reports | Prose: every trade, what failed and why, what worked, an AAR, carry-over to tomorrow's plan | 18 Nov and 19 Nov (written 16:43). Not scheduled. M | Yes (failure table with cause and evidence tags) | No. The next day's plan carries items; no table of "did the earlier change work" | No | Both. Paper trades listed in full |
| 11 | **Rule loop nightly** (`scripts/rule_loop.py`, `shadow_learning/rules/research/nightly.py`, `gates.py`, `learner.py`) | Each final session replayed on recorded book and bars; stage gates S1-S6; looks at 100 and 200 exposure sessions; floors 30 lots, 15 sessions | Would write `rule_loop.sqlite3`, daily report, `retired` registry lines, promotion rows. Trades nothing; writes no setting | **Never ran.** No `rule_loop.sqlite3`, no `rule_loop/`, no `logs/rule-loop-nightly.log`, no `ai.wybe.tbot.rule-loop-nightly.plist` (LaunchAgents hold only `ai.wybe.tbot` and `morning-restart`). 8 rules registered 19 Nov 06:19 ET (6 `long_term`, 2 `opening_drive`); `trial_count.json` high-water 94. Switch `rule_loop_enabled` true. M | Yes, by design (registry log with origin, hash, trial count) | Yes, by design (forward test, S5/S6) | Yes: dead-families refusal, trial counter, `retired` lines | Replay only; paper approve is his command |
| 12 | **`research_daily.py`, `nightly_learning.py`, `param_evidence_report.py`** (`scripts/`) | After the close, one day or one date; replay arms, exit arms, event study; `long_term` lot excursion table | Own digest files | Manual, "NOT installed". No `~/.trading-bot/nightly/` or `research_daily/` folder exists. M | Digests label "seen data, not evidence" | No | No | Offline |

Table 1 notes.
- Row 2's "since its current parameter version" is the window of every strategy-level learner (rows 2, 4, 5, 9). Each `config_sync --set` of a tunable key restarts it. 3 bumps in 2 days (18 Nov 14:19 ET `macd_rsi` and `signal_desk` to v2; 19 Nov 06:17 ET `signal_desk` to v3). M
- Row 9 cannot record a change to a risk, paper or code item. `Change.__post_init__` raises "is not a shadow setting this review may track" for any key outside the shadow allow-list. M
- Row 9 has no market-regime or day-type notion (0 hits for "regime" in the file). So "same mistake a couple of days back" can be matched only by hand. M

---

## 3. Table 2: where a change, its reason and its outcome are kept (record mechanisms)

| # | Record | What it keeps | Window / life | Written by | Read by (before a decision?) | Gap |
|---|---|---|---|---|---|---|
| R1 | `bot_config` row in Postgres (`config_sync.py::_upsert`; local copy `config_cache.json`) | key, `value_json`, `note`, `updated_at`. `ON CONFLICT DO UPDATE` | Latest write only. The cache holds values only | `config_sync --set`, `apply_tuned_row` | The bot at boot. The EOD review reads the **cache**, never the table | No history. A second write overwrites the first note and time. I could not read the table (Postgres, no network allowed). M for the code |
| R2 | `strategy_parameter_version` (`tier_promotion.bump_parameter_version`) | strategy, version, `started_at`, `reason`. 3 rows | Permanent | `config_sync --set` (tunable keys only), `shadow_auto_promotion` | `strategy_outcomes_since_version`, EOD review, tuner, eligibility | `reason` is the fixed text "config_sync --set wrote one of this strategy's tunable keys". No key, no old, no new. Non-tunable keys (the refusal cap, cool-off, last-signal minute) bump nothing. M |
| R3 | `strategy_parameter_proposal` + `_history` | Each nudge, n, target, status, reason | Latest row + change history (10 rows) | `parameter_tuner.record_proposal` | Dashboard, council, auto-promotion | Records proposals, not changes made by hand. All `insufficient` |
| R4 | `strategy_parameter_auto_promotion` | old, new, n, reasons, note, time | Permanent, unique on (strategy, key, new_value) | `shadow_auto_promotion` | `GET /api/shadow_auto_promotions` | 0 rows. Unique index forbids revisiting a value, even after a human reverted it (I, from the code and item 30 brief F-section) |
| R5 | EOD report `changes` block (`<!-- changes:begin -->` JSON) | strategy, key, `changed_at`, `retire_rule` text | Carried from the newest earlier report + the day's own | Operator or agent passing `--record-change` | Next EOD run (`judge_change`) | Manual. 19 Nov: `[]`. Shadow allow-list only. No old/new, no why, no expected effect. M |
| R6 | `docs/BUILD-STATUS.md` "In-session authorisations" | When, item, **his words**, scope. For 18 Nov 14:19: the 9 rows with old and new values and the rollback | Permanent, one table (line 513 on) | The agent, by hand | A human who searches. No code reads it | Prose. Covers authorisations, not every change. The restore of `signal_desk_macd_cross_floor` 0.0 to 0.20 is in plan prose only (`PLAN-2026-11-18-EVENING-BUILD.md` row 7 and a CLAUDE.md correction line) plus the version table (a v3 bump at 19 Nov 06:17 ET with the generic reason). I (that the bump was the restore); M that the prose exists. |
| R7 | `CLAUDE.md` dated entries (sections 3, 4, 5) | The design, his words, readings, "not claimed", rollback, files, tests | Permanent, very long. Tests pin the wording (`test_evening_18_nov_claude_md_entries.py`) | The agent | Agents read it at session start | The fullest "why", but not an index by date or key. 211 commits since 13 Nov (111 on 17 Nov, 86 on 18 Nov). M |
| R8 | `docs/PLAN-<date>-EVENING-BUILD.md` | Tables of items, decisions, carry-over, what each round found | One file per day, each carries yesterday's open items | The agent | The next plan, by hand | Good for code changes and "why". No outcome column for a past change |
| R9 | `docs/research/eod/<date>.md` and `docs/rules-daily/` | EOD facts; the 20 Nov README defines a per-day file with sections "Rule changes (key, old to new, why, evidence, expected effect, rollback, status)" and "What happened after earlier changes" | Per day | EOD script (R9a), the agent (R9b) | The next day's file "first checks what happened after each earlier change" (README step 6) | `docs/rules-daily/` holds only `README.md` and is untracked in git (`?? docs/rules-daily/`). No day file yet. M |
| R10 | Boot drift report (`config_sync.drift`) | One WARNING per row that differs from the built-in value (example 14:11 ET: `shadow_confidence_refusal_max_rows_per_day` table 400 vs built-in 100) | Per boot, in the log | The bot | A human reading the log | A snapshot of "now". No "when" and no "why" |
| R11 | `git log` | Code commits (211 since 13 Nov) | Permanent | The agent | Humans | Code only. Settings rows are not in git |
| R12 | `docs/LESSONS.md` + aar-loop skill (`.claude/skills/aar-loop`, `scripts/append_lesson.py`) | Dated lessons: expected, actual, why, tags | 7 entries (3 on 19 Oct, 4 on 19 Nov); 45 lines | The agent after an AAR | An agent at session start (CLAUDE.md line 7). No script and no bot code | 5 of 7 tagged `fix-proposed`. See gap G10 |
| R13 | Agent memory files (`~/.claude/projects/.../memory/*.md`) | His standing rules (e.g. every-trade-in-ui-and-daily-review, daily-plan-carry-over) | Permanent, outside the repo | The agent | The agent | Not in the repo, so not part of A4 |
| R14 | `LEDGER-what-has-been-tried.md`, `dead-families.json`, `trials.json`, `rules/registry_log.jsonl` | Research questions and results; families of rules shown dead; a count of every configuration ever evaluated; rule registration events | Permanent, append-only by rule | The agent / the bot (`TrialRegistry`) | `dead-families.json` is read only by rule registration (`rules/intake.py`, `schema.py`); `trials.json` only widens intervals; the ledger by agents | Not read by the EOD review or any tuning step. M (grep) |

---

## 4. What actually happened in the last 5 sessions (M)

| Item | Mon 16 | Tue 17 | Wed 18 | Thu 19 | Fri 20 (to 14:14) |
|---|---|---|---|---|---|
| Tuner pass | click passes only (02:51, 08:47, 10:57) | 16:01, 0 proposals | 10:56 (click) and 16:00, 0 proposals | 16:01, 0 proposals | not yet |
| Auto-promotion | 0 candidates | 0 | 0 | 0 | not yet |
| Drive earn-back | 21.5%, -$17.68 | same | same | same | not yet |
| Daily LLM review | failed (16:17) | failed, 3 tries | failed, 3 tries | ok, paid fallback, weak answers | due ~16:15 |
| EOD script report | none | none | by hand | script 16:41 + hand-written review 16:43 | due after 16:05 |
| Own graded shadow trades | 0 | 0 | 0 (`macd_rsi` row refused by R7, `risk_allowed` 0) | 0 | 1 (`macd_rsi`, LOSS) |
| All rows in `shadow_prediction` (mostly what-if) | 9 | 2 | 101 | 370 | 90 so far |
| Settings rows set by hand | | | 9 shadow rows at 14:19 ET; refusal cap row 400 (evening, per CLAUDE.md) | `signal_desk` version bump to v3 at 06:17 ET; I: that was the `signal_desk_macd_cross_floor` restore to 0.20 (cache now 0.2) | |
| Automatic settings writes | 0 | 0 | 0 | 0 | 0 |
| Rule loop | not run | not run | not run | not run | not run |

I: the daily reviews that did the "what went wrong, what went well" job in these five sessions were the two hand-written files, not a mechanism.

---

## 5. Gaps against his ask

Each gap: what is missing (with evidence), which part of his ask it hits, and the natural home (reuse before build).
Homes are options for the synthesis (DR-4). They are opinions (O) unless marked.

### G1. No single place lists every change with reason, evidence, expected effect, check date, rollback and outcome. (A2, A4)
- Evidence: table 2. Six places hold parts, in prose or in rows with different keys. M
- Home (O): the day file defined in `docs/rules-daily/README.md` section 3 already has these columns. Make it machine-readable too: either extend the EOD `changes` block (R5) or generalise the `strategy_parameter_auto_promotion` row shape (old, new, n, reasons, note, time), which is already the repo's audit pattern. DR-5 is that build.

### G2. `config_sync --set` records no history. (A2, A4)
- Evidence: `_upsert` is `ON CONFLICT (key) DO UPDATE SET value_json, note, updated_at`. `_set_rows` already computes and prints `old -> new` per key, then discards it. The version bump carries a fixed reason with no key. M
- Home: `config_sync._set_rows` and `apply_tuned_row`, right after the read-back. Constraints from the file's own docstring: the file must name no config key except `data_dir`, and must not import `parameter_tuner` (it is reachable from the order path via `tbot.capital`). Hold both. M

### G3. The EOD review judges only changes someone remembered to record, and only shadow keys. (A2)
- Evidence: 19 Nov report section 6 `[]` and "No change was recorded in an earlier report", while 10 rows had changed in the previous 36 hours. `Change` refuses any key outside the allow-list, so paper, risk and code changes cannot be judged. M
- Home: `eod_review.parse_changes` / `_previous_changes` (script) and `_bump_or`. Feed them from G2's log, not from a flag.

### G4. The look-back is one day, which is what he says caused repeated mistakes. (A2)
- Evidence: the tuning line reads that day's independent own trades. It decides on n=0 almost every day and n=0 means "loosen" (item 30 brief M1; today's table in section 4 agrees: 0 own trades on 4 of 5 days). `recent` covers only the last 3 **traded** sessions. No 5-session or 20-session view exists. M
- Home: `DaySample.recent`, `strategy_samples`, `judge_change`, and `load_shadow_predictions(start=, end=)`, which already takes a date range. The `since a change` window in `_rows_since` is the right shape for "last week's changes".
- Warning (M, item 30 brief M3): every applied step bumps the version, which restarts the window of rows 2, 4, 5 and makes the "off after 3 losing sessions" rule unreachable. A daily step starves its own judge.

### G5. Nothing stops a failed change from being made again. (A2)
- Evidence: `Change.retire_rule` is a text label ("revert the row if tomorrow's independent net is below zero"); no code reads it. `_already_applied` blocks only the exact (strategy, key, value) of an **auto** write. Dead-families and the trial counter guard rule **registration** only. A hand-set row has no guard. The 18 Nov 14:19 ET error (`signal_desk_macd_cross_floor` 0.20 to 0.0 was the strictest value, not the loosest) was found about 8 hours later (22:35 ET) by item 18's direction check, a code reading, not by an outcome check. I: it was restored 16 hours later, at the 19 Nov 06:17 ET version bump. M for the correction note, I for the timing of the restore.
- Home: `LOOSER_SIGN` (pinned by a test) already encodes direction per key; `_already_applied` is the idea (a unique index on value) but must allow a reverted value; `dead-families.json` has the right fields (`dead_until`) for "reopen only on new evidence". A per-key cool-off is new.

### G6. No actor runs the daily review by itself after the close. (A3)
- Evidence: `scripts/eod_review.py` says "NOT installed, scheduled or called by the bot". The rule-loop LaunchAgent template has waited since 17 Nov; an agent may not install a LaunchAgent (permission classifier; memory note `launchagent-edits-are-denied`). The in-bot nightly gates run at 16:00 sharp, when rows from 15:00-16:00 are not graded (they resolve after 16:30) and the book's last snapshots are written at the next restart. M (item 30 brief M5, M6, M7; script docstring)
- Home: two existing idioms. (a) In the bot: the once-a-day gate in `parameter_tuner.maybe_run_nightly` with its state file; good for a shadow-only step, but it runs against unfinished data unless moved later than 16:00. (b) A LaunchAgent (`docs/ops/` template) which only he can load. O: the data is final only after the 06:00 restart. His own words ("before we start everything") fit a run at about 06:15 ET on the previous session. The rule loop was designed that way (final at 06:15 ET after a restart).

### G7. The only automatic writer cannot fire. (A3)
- Evidence: it needs a `proposed` row; the tuner needs 20 independent trades **with raw features** per key; 12 of 12 rows `insufficient`; 0 own graded shadow trades 30 Oct to 19 Nov (only `opening_drive` ever had them: 123 graded, last on 29 Oct). Eight of ten signed shadow keys already sit at the loose end of their grid. `opening_drive_move_threshold` is refused by name (`CROSS_STRATEGY_READ_KEYS`). M
- Home: do not reuse its decision rule (a value that cleared 5 candidate trades). Reuse its scaffolding: switch, prod pin, rollback row, once-a-day gate, version bump, audit row, panel, import test (item 30 brief section 2.5). The step rule already exists in the EOD review (one step on the key's grid).

### G8. The multi-session judge does not run. (A2, A3)
- Evidence: section 2 row 11. Its own floors need about 38 sessions before a first look and judgement counts run to 2027. I (plan figures). So even installed, it cannot answer "last week" soon.
- Home: it stays the judge for **rule-shaped** hypotheses (it cannot judge a live gate). Install is his action. In the meantime the 5- and 20-session look-back (G4) has to come from the ledger tables directly.

### G9. Paper (`long_term`) rules have no automatic review at all. (A1, A2)
- Evidence: the EOD review prints "needs your word" and names no key. The tuner's three `long_term` keys sit at 15 of 20 independent trades. The Apply gate refuses every `long_term` proposal (decision P27, kept 17 Nov). The paper trade list is hand-written. M
- Home: the hand-written table in `2026-11-19-review.md` (every trade, why it sold, net) is the right content for the day file's "what happened" section. `trade_postmortem` (93 rows; 7 closed on 19 Nov) already holds closed paper trades and is what `load_paper_closed` reads.

### G10. Lessons reach only an agent that reads the file; most fixes are not applied. (A1, A2)
- Evidence: 7 entries; 5 tagged `fix-proposed`. CLAUDE.md has 0 hits for the 19 Nov replay re-basing rule and 0 for "sealed" (the sealed-final-year rule). The memory file `quote-the-operator-verbatim...` has no "5 minutes after" rule. No lesson names the setting, rule or strategy it concerns, so the daily review cannot show "this lesson applies to today's change". M
- Home: `.claude/skills/aar-loop/scripts/append_lesson.py` writes the tags; add a key or strategy tag, and let the day file's section 5 list lessons whose tag matches a changed key. The daily review should show un-applied fix plans (the "fix-proposed" tag) as open items.

### G11. "What went well" and "what went wrong" are hand-written, not produced. (A1)
- Evidence: the EOD script prints streams, a funnel and tuning lines; it has no right/wrong or AAR section. The 18 and 19 Nov "right / wrong / worked / AAR" tables are prose by the agent. M
- Home: the EOD report's sections 2-3 hold the numbers needed. The hand-written failure table (cause, evidence tag, plan item) is the format to keep. O: keep this part human-reviewed; he wants "why".

### G12. No regime or day-type tag. (A2)
- Evidence: 0 hits for "regime" in `eod_review.py`; the review gates only on data quality (usable minutes, capability level, degraded windows). So "same kind of day as Tuesday" cannot be matched. M for the code; I that no other file does it (I did not grep every module).
- Home: `chain_summary`, `gex_levels` and the `price_action` door (`daily_review_inputs.PriceActionNote`) already compute TSLA day range, open to close, and GEX series; a day label could come from those. Not built.

### G13. The LLM daily review is weak as a basis for rule changes. (A1)
- Evidence: failed 3 of the last 4 nights; on 19 Nov one of three models gave a usable answer on the trades question; discussion replies are malformed. It reads one day. By section 3 no number it emits is a measurement. M
- Home: leave as advisory input. The day file should cite it, not depend on it.

### G14. Existing "what we tried" memory is not read by any review step. (A2)
- Evidence: `dead-families.json`, `LEDGER-what-has-been-tried.md` and `trials.json` are consulted by rule registration, agents and interval widening only (R14). The EOD tuning lines never check them. M
- Home: `dead-families.json` fields (`dead_until_kind`, `dead_until`) plus the ledger's "closed unless a stated condition changes" list are the format for "do not repeat unless the evidence is new" (DR-6's wording).

### G15. Misleading boot lines (small). (A1)
- Evidence: the boot line "rule_loop ON. The nightly learning loop (...started by its own LaunchAgent after the close)" prints every boot while no LaunchAgent exists. "shadow_auto_promotion ON ... may have a cleared parameter-tuner proposal written to a live settings row with no human approval" prints while it cannot fire. M (log) / I (that a reader may take them as "running").
- Home: `rule_loop_boot.py`; one clause saying "not installed" when `rule_loop.sqlite3` is absent.

---

## 6. Missing part -> existing piece to reuse (summary)

| Missing part (his ask) | Reuse this | New work (O) |
|---|---|---|
| Change ledger with reason, evidence, expected effect, check date, rollback, outcome (A2, A4) | `strategy_parameter_auto_promotion` row shape; EOD `changes` block + `Change`; day-file template in `docs/rules-daily/README.md` | A writer called by `config_sync` after read-back (G2); widen `Change` past the shadow allow-list for read-only tracking (G3) |
| Look-back over 5 and 20 sessions, and over "since last week's changes" (A2) | `load_shadow_predictions(start,end)`, `_rows_since`, `judge_change`, `strategy_samples`, `independent_rows` | Two more windows in `DaySample`; a per-change outcome table (G4) |
| Refuse a repeat of a failed change unless the evidence is new (A2) | `LOOSER_SIGN`, `_already_applied`, `dead-families.json` shape, `Change.retire_rule` | Enforce `retire_rule` in code; per-key cool-off (G5) |
| Run after each close (A3) | `parameter_tuner.maybe_run_nightly` gate idiom; the rule-loop LaunchAgent template; `scripts/eod_review.py` | A runner at a time when the data is final; his install of the LaunchAgent (G6) |
| Apply shadow steps by itself (A3) | `apply_tuned_row`, `bump_parameter_version`, `SHADOW_AUTO_PROMOTION_PINNED` pattern, the EOD step rule | The applier with injected effects (item 30 design); distinct bump reason so two writers can be told apart (G7) |
| What went well/wrong, per strategy, incl. paper (A1) | EOD sections 2-3; `trade_postmortem`; the hand-written failure table | Generated skeleton + human "why" (G9, G11) |
| Lessons tied to changes (A1, A2) | `append_lesson.py` tags; `docs/LESSONS.md` | Key or strategy tag; list open `fix-proposed` items in the day file (G10) |
| Day-type match (A2) | `chain_summary`, `gex_levels`, `PriceActionNote` | A small label (G12) |

---

## 7. Not verified, and limits

- I did not read the Postgres `bot_config` table (no network allowed). R1's "latest only" is from the SQL in `_upsert`, not from rows. The boot log says "176 settings loaded from postgres" and "mirrored 18 local rows to Postgres". M (log)
- Whether a LaunchAgent exists is from `ls ~/Library/LaunchAgents` and `launchctl list` (only `ai.wybe.tbot` and `ai.wybe.tbot.morning-restart` for this project). M
- "Ran in the last 5 sessions" for the tuner, auto-promotion and earn-back is from log lines at 16:00-16:01 and the state files; for the sidecar, from `llm_sidecar.out.log` and `daily_review_nightly.json`. The council's sidecar log has no lines in the tail I read; its state file says `ok` on 20 Nov 00:31. I did not check what it reviewed (I: nothing, since 0 `proposed`).
- I did not run the EOD review, the rule loop or any test. I did not re-run independent counts (`independent_rows`); the "0 own graded trades" figures are row counts by `risk_allowed` and resolution from `shadow_prediction` for 12-20 Nov, and the item 30 brief's count for 30 Oct to 18 Nov.
- The Strategy Lab net (-$15,495.93) is the 18 Nov brief's figure; I did not audit it.
- A boot appears in the log at 14:11-14:12 ET today (settings loaded, 18 rows mirrored). I did not look into why. It does not change this inventory.
- R2 (retroactive change ledger) and R3 (published practice) are other briefs. This report does not judge whether a past change was right.
- Not claimed: any edge; that any mechanism listed works well; that the gaps are in priority order (the order is mine, O).
