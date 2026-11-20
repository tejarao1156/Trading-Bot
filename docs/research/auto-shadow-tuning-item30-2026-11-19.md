# Item 30: apply the daily shadow tuning automatically (research report)

Clock read on the host at 10:56 ET, Thu 19 Nov 2026 (market hours). This is read-only research. No code, test, setting or row was changed. Only this file was written.

What I ran: read-only SQLite queries (`mode=ro`, `query_only`), three small Python scripts in the scratchpad (import `tbot` with bytecode off, read the AST, no network, no database opened by `tbot` code), `launchctl list`, `man launchd.plist`. I did not run pytest, ruff, the bot, or the review script (it refuses market hours).

Repository state: branch `base_tsla`, HEAD `0514e49d`, `src/`, `scripts/` and `tests/` clean.

---

## 0. The answer in short

1. The review gives each shadow strategy one line a day: loosen one step, tighten one step, keep, off, already off, or paper. It sets nothing (section 1).
2. `shadow_auto_promotion` is the right model for the scaffolding (switch, prod pin, rollback row, once-a-day gate, version bump, audit row, panel, import test). It is the wrong model for the decision. It applies a value that cleared 5 independent trades in a candidate test. Item 30 moves a lever one step from a day of 0 to 5 trades (section 2).
3. **Recommended:** build one guarded applier with every effect injected. Run it out of the bot, from a script. Start by hand tonight. Move to a LaunchAgent after the operator installs it. Do **not** run the review inside the bot process (section 4, 7).
4. Eight measured facts (M1-M8) change the design (section 3). The first four:
   - The three shadow strategies made **0** graded own trades in the 14 sessions from 30 Oct to 18 Nov (last: 29 Oct). The rule will decide on n=0 almost every day.
   - 8 of the 10 signed settings already sit at the loose end of their grid, or beyond it (set by hand 18 Nov). Loosen steps will say "end of grid".
   - Every applied step bumps the strategy version. A daily bump makes the "off after 3 losing sessions" rule unreachable. It also keeps the promotion window (30 trades, 5 days) at 2 days or less.
   - `opening_drive_move_threshold` is the one key `shadow_auto_promotion` refuses to write on purpose.
5. The review and `shadow_auto_promotion` cannot be reused as they are. The review reads the settings cache, not the table. The audit table has a unique index that forbids revisiting a value.
6. Nothing here reaches a real order. A closure test "no order module in the closure" cannot pass for any writer in this repo (section 6). The repo's tests assert what can be asserted. Section 6 lists them.
7. Eight decisions are for the operator (section 7.6).

---

## 1. What the review computes today

Files: `src/tbot/research/eod_review.py` (2,207 lines), `scripts/eod_review.py` (180 lines).

### 1.1 The pipeline

| Step | What it does | Evidence |
|---|---|---|
| Gate | Refuses 09:20 to 16:05 ET on a trading day. No flag lifts it. | `eod_review.py:96-97, 185-197`; `scripts/eod_review.py:100-102` |
| Day | The last closed session, from the exchange calendar. Never the UTC date. | `eod_review.py:200-217` |
| Reads | Ledger `mode=ro` + `query_only`. Option-book parquet (snapshot times). Final 1-minute bars. The settings **cache**. | `eod_review.py:220-226, 2144-2162, 1928-1950` |
| Quality | Usable minutes. Left out: no book snapshot, capability L0-L2, inside a degraded window. | `eod_review.py:359-410` |
| Sample | Own trades only: tag in the strategy's tags, `risk_allowed`, graded, outside excluded windows, **after the strategy's latest version bump**. Independent count by `independent_rows`. | `eod_review.py:1384-1415` |
| Choice | Picks which key a step moves, from the funnel and the side that lost. | `eod_review.py:1467-1521` |
| Step | Code arithmetic on the key's grid. | `eod_review.py:1173-1195` |
| Line | One `Hypothesis` per shadow strategy. | `eod_review.py:1219-1297, 1524-1573, 1576-1633` |
| Output | One markdown file with a `changes` block that a person fills with `--record-change`. | `scripts/eod_review.py:59-72, 91-95, 160-175` |

The script runs at `nice 19` (`scripts/eod_review.py:117`). It writes one file, by temp file and rename (`:76-82`).

### 1.2 Allow list and deny list

Allow list (`eod_review.py:150-160`): 13 keys. Printed from the live code:

| Strategy | Keys |
|---|---|
| `opening_drive` | `opening_drive_move_threshold`, `opening_drive_enabled` |
| `macd_rsi` | `macd_rsi_rsi_low`, `macd_rsi_rsi_high`, `macd_rsi_adx_flat`, `macd_rsi_cooloff_min`, `macd_rsi_last_signal_min`, `macd_rsi_enabled` |
| `signal_desk` | `signal_desk_mean_reversion_rsi_low`, `signal_desk_mean_reversion_rsi_high`, `signal_desk_macd_cross_floor`, `signal_desk_enabled` |
| Shared record | `shadow_confidence_refusal_max_rows_per_day` |

Deny list (`eod_review.py:163-175`): `lab_gates.NEVER_LOOSENED`, `PROD_PINNED`, `PROD_CEILINGS`, `RISK_RULE_KEYS` (`:122-133`), `learning_act_threshold`, `chart_cap`, every `long_term_*` key, `long_term`'s tunable keys. `is_denied` also blocks the `long_term_` prefix (`:178-180`). The two lists do not meet (checked: overlap is empty).

**Finding F1 (gap in the deny list).** The deny list reads only `PROD_PINNED` and `PROD_CEILINGS`. Other prod pins and floors are separate dicts in `config.py`. Two of them name allow-list keys:

| Allow-list key | Held by | Where |
|---|---|---|
| `opening_drive_move_threshold` | `DRIVE_PROD_FLOORS` | `config.py:3359` |
| `macd_rsi_enabled` | `MACD_RSI_PINNED` (False on prod) | `config.py:3052` |

I checked all 21 dicts named `*_PINNED`, `*_CEILINGS`, `*_FLOORS` in `tbot.config`. Only those two meet the allow list. On paper this does no harm: `enforce_profile` holds prod at the pinned value whatever a row says. But the stated rule is "never a prod-pinned or prod-ceiling key". A job with no human watching should read **every** such dict and carry an explicit, reviewed list of exceptions. See D4.

### 1.3 `LOOSER_SIGN` (`eod_review.py:1102-1129`)

+1 means a higher value lets more through. Each line cites the code that reads the key.

| Key | Sign | Read at |
|---|---|---|
| `opening_drive_move_threshold` | -1 | `shadow_learning/compute/opening_drive.py:1375` |
| `macd_rsi_rsi_low` | +1 | `shadow_learning/compute/macd_rsi.py:610` |
| `macd_rsi_rsi_high` | -1 | `macd_rsi.py:612` |
| `macd_rsi_adx_flat` | -1 | `macd_rsi.py:617` |
| `macd_rsi_cooloff_min` | -1 | `app.py:7257` |
| `macd_rsi_last_signal_min` | +1 | `macd_rsi.py:257, 584` |
| `signal_desk_mean_reversion_rsi_low` | +1 | `shadow_learning/research/lab_signals.py:259` |
| `signal_desk_mean_reversion_rsi_high` | -1 | `lab_signals.py:261` |
| `signal_desk_macd_cross_floor` | +1 | `lab_signals.py:318` (the 14:19 mistake: 0.0 is the **strictest** value) |
| `shadow_confidence_refusal_max_rows_per_day` | +1 | `learning/shadow.py:805` |

`tests/test_eod_review_directions.py` pins each sign to the code. The three `<strategy>_enabled` keys have no sign. They are only ever set to false by the "off" action.

**Finding F2 (reach).** `_choose` (`eod_review.py:1467-1521`) names only 7 of the 10 signed keys. It never names `macd_rsi_adx_flat`, `macd_rsi_cooloff_min` or `macd_rsi_last_signal_min`. It moves the call-side RSI line on a loosen and the losing side on a tighten. The drift is one-sided by construction.

### 1.4 The one-step size

Code: `used = min(grid_step, max(0.10 x |current|, 0.10 x grid_step))` (`eod_review.py:1149-1195`). The grid step is 2% of the key's `BOUNDS` range (`:1094`).

| Key | Value now (default) | Step in the code | Days to cross the grid one way |
|---|---|---|---|
| RSI lines (4 keys) | 30 or 70 | 0.7 RSI points | 22 |
| `signal_desk_macd_cross_floor` | 0.20 | 0.014 | 36 |
| `opening_drive_move_threshold` | 0.0015 | 0.00015 (10% of value) | 9 (to 0.0005) |
| `shadow_confidence_refusal_max_rows_per_day` | 100 | 10 | 15 |

I measured these by calling `next_value` in a loop (scratchpad script).

**Finding F3 (text and code differ).** CLAUDE.md SHADOW-DAILY-TUNING says: "One step is 2% of the key's BOUNDS range". The code also caps a step at 10% of the value. For the drive threshold that is 6.6 times smaller than the text says. The dated entry for item 30 must say "the smaller of 2% of the range and 10% of the value".

**Finding F4 (stale comment).** The module docstring (`eod_review.py:5-10`) says the review "never sets a value" and a line "never" names "a number". The code now does name one (`Hypothesis.value`, `:1219`). The first half is still true. The second is not.

### 1.5 Noise labels (`eod_review.py:1198-1207`)

| Independent trades | Label |
|---|---|
| 0 | "no trades yet" |
| 1-9 | "noisy" |
| 10-29 | "still noisy" |
| 30 or more | "less noisy" |

No label blocks a line. The label is text only.

### 1.6 The "off" rule

`OFF_AFTER_LOSING_SESSIONS = 3` (`eod_review.py:1098`). `losing_sessions_in_a_row` (`:1418-1420`) is true when the last 3 **traded** sessions each netted under zero. The `recent` list comes from `strategy_samples` (`:1384-1415`). That function first cuts rows at the strategy's latest version bump (`after_bump`, `:1332`).

**Finding F5 (the off rule is unreachable under daily tuning).** Every applied step bumps the version. After a bump, `recent` holds only sessions after it. A strategy stepped every day never has 3 sessions in `recent`. Evidence from the live ledger: `strategy_parameter_version` has 3 bumps in 2 days (`signal_desk` at 14:19 ET 18 Nov and 06:17 ET 19 Nov, `macd_rsi` 14:19 ET 18 Nov). "Off" can fire only on a strategy whose line is "keep" (key at the end of its grid, or no key stands in the way).

**Finding F6 (off ends the experiment).** A strategy switched off makes no new rows. It can never earn its way back. One noisy streak ends the test. The operator wrote on 18 Nov 14:18 ET: "...or if it's totally an failed one we can remove it, we can turn it off, right?". That is a question and uses "we". I recommend "off" stays a report line that needs his word (D3).

### 1.7 The degraded-day rule

| Rule | Evidence |
|---|---|
| A whole day gives facts only when under 50% of session minutes are usable. | `eod_review.py:359, 392-410`; `hypothesis_lines` returns `[]` at `:1592` |
| A failed read of `capability_event`, `degraded_windows`, `rejection`, `shadow_prediction`, `long_term_prediction` or `strategy_parameter_version` makes the whole day facts only. | `DAY_WIDE_SOURCES` `:1790`; `:1867-1870` |
| A failed read of `macd_rsi_bar` drops only that strategy's line. | `STRATEGY_SOURCES` `:1794`; `:1874-1879` |
| Rows decided or graded inside an excluded window leave every count. | `drop_degraded` `:1326-1329`; `row_excluded` `:1316-1323` |
| Hand review figures: 18 Nov 94% of cycle minutes had a usable chain; 17 Nov (before R4) 6%. These are chain minutes, not the review's own usable-minute count. | `docs/research/eod/2026-11-18-by-hand.md` section 0 |

### 1.8 What the review reads that an applier must not trust

`load_effective_settings` (`eod_review.py:1928-1950`) reads `<data_dir>/config_cache.json`. It never contacts the table. It reads no `TBOT_*` line. A `Hypothesis.current` is therefore the **cache** value, not what the bot runs.

**Finding F7.** For a person, that is a courtesy. For an automatic writer it is a defect. Section 5 (G9) fixes it.

---

## 2. The existing automatic writer: `shadow_auto_promotion`

File: `src/tbot/shadow_learning/learning/shadow_auto_promotion.py` (686 lines).

### 2.1 How it runs

| Question | Answer | Evidence |
|---|---|---|
| Where does it run? | In the bot, in the cycle, right after the parameter tuner's nightly pass. | `app.py:1999` calls `_run_shadow_auto_promotion` (`:3135`) |
| What gates it? | Switch, a trading day, `now >= session.close`, and a once-a-day state file. | `shadow_auto_promotion.py:621-686`; file `shadow_auto_promotion_nightly.json` (`:201`) |
| Did it run? | Yes. State file reads `{"last_run_date": "2026-11-18", "last_run_now_request_id": 4}`, written 16:00 ET. | `~/.trading-bot/shadow_auto_promotion_nightly.json` |
| What does it write? | A settings row through a closure built in `build()` over `apply_tuned_row`. | `app.py:1383, 11704-11712, 11907` |
| What evidence does it need? | A `status='proposed'` tuner row whose exact value cleared 5 independent trades in `strategy_parameter_candidate` with verdict KEEP. | `:470-612`, `candidate_auto_promotion_verdict` |
| How many rows has it written? | **0** (`strategy_parameter_auto_promotion` is empty). | live ledger, read-only |

### 2.2 How it bumps versions

`evaluate_candidates` does three separate commits, in this order: `apply_row` (`:590`), `tier_promotion.bump_parameter_version` (`:603`), then `_record_auto_promotion` (`:426-440`, called `:610`). A crash between them leaves a written row with no bump and no audit row. Nothing reconciles it (reading only; I did not test it). `config_sync.apply_tuned_row` never bumps (`config_sync.py:1173-1175`). `config_sync --set` bumps only for keys in `TUNABLE_KEYS` (`config_sync.py:1098-1140`; `tier_promotion.py:106-122`).

**Finding F8.** `macd_rsi_cooloff_min`, `macd_rsi_last_signal_min`, `shadow_confidence_refusal_max_rows_per_day` and the three `_enabled` rows are not in `TUNABLE_KEYS`. A hand `--set` of them bumps nothing. The review then judges them from a change time that a person types into the report (`_bump_or`, `eod_review.py:1896-1909`). An automatic job must bump for **every** key it writes.

### 2.3 Prod pin

`SHADOW_AUTO_PROMOTION_PINNED = {"shadow_auto_promotion_enabled": False}` (`config.py:3425`). `enforce_profile` applies it after the environment and after the table, judged with `is not` (`config.py:4601-4609`). Rollback dict: `config.py:3555`. `standing_rollback_rows` keeps it through a bare `config_sync --apply` (`config.py:4171-4173`). `maybe_run_nightly` checks the switch again (`:660`). It does **not** check the profile a second time. `tbot.learning.shadow._is_paper_and_on` (`learning/shadow.py:882-890`) does: `profile == "paper"` and the real boolean. Use that second lock.

### 2.4 The `long_term` exclusion, three ways (plus one)

| # | Lock | Evidence |
|---|---|---|
| 1 | `SHADOW_STRATEGIES = frozenset(TUNABLE_KEYS) - {"long_term"}`. The literal string, no import. | `shadow_auto_promotion.py:186` |
| 2 | Runtime `AssertionError` before any write. | `:582-587` |
| 3 | AST import-closure test: the module reaches no `long_term` module. | `tests/test_shadow_auto_promotion_cannot_reach_long_term.py:103-131` |
| 4 | `CROSS_STRATEGY_READ_KEYS = {"opening_drive_move_threshold"}`: a key never auto-applied, "regardless of verdict". | `:149-185`, `:519-526` |

The fourth lock matters here. The 11 Nov SEGREGATION fix cut the coupling (`long_term` now has its own frozen copy of the threshold). The docstring keeps the key excluded on purpose: auto-applying the drive's trigger "is the operator's decision". The review's drive steps use this exact key. See D4.

`config_sync` keeps a parity copy of the strategy set (`config_sync.py:151`) and reads the audit table to tell a tuned row from a stale one (`:164-250`).

### 2.5 Is it the right model for item 30?

| Part | Reuse? | Why |
|---|---|---|
| Switch, prod pin, rollback row, `standing_rollback_rows`, boot line | Yes | Same pattern, proven. |
| Once-a-day gate and state file | Yes, as an idempotency key in the table, not a file alone | Fails open and is safe because writes are idempotent (`:211-226`). |
| `apply_tuned_row` as the one write path | Yes | Validates, judges the whole table, one transaction, reads back (`config_sync.py:1156-1215`). |
| Version bump after the write | Yes, for every key | See F8. |
| Audit row, `GET` route, panel | Yes, **new table** | The old table cannot hold item 30's rows (next row). |
| `strategy_parameter_auto_promotion` itself | **No** | `UNIQUE(strategy, key, new_value)` (`schema.sql:1720`) and `_already_applied` (`shadow_auto_promotion.py:417`) forbid ever writing a value twice. A daily one-step lever revisits values (loosen to 45.7, tighten to 45.0, loosen to 45.7). Also `old_value` and `new_value` are `REAL NOT NULL`: no room for a bool `_enabled` row or a `would apply` skip row. |
| "Live value" check | **No** | It compares the **boot** config to the proposal (`:544-552`). `Application.config` is never refreshed after boot (grep: no `self.config =` and no `.update(` in `app.py`). A hand `--set` made after boot is invisible to it. |
| Decision rule (KEEP at 5 trades in a candidate test) | **No** | A different question. Item 30 has no candidate test and no floor. |
| Place in the bot's cycle | Not as is | See section 4. |

Short answer: it is the right **scaffold**. The operator was told "extends an existing, tested pattern". That is true of the scaffold and not of the decision.

---

## 3. Measured facts that change the design

All from the live host on 19 Nov, read-only.

**M1. The three shadow strategies hardly trade.** Graded, `risk_allowed` own rows in `shadow_prediction`:

| Own signal | Rows | Graded and allowed | Days with one | First, last |
|---|---|---|---|---|
| `opening_drive` | 519 | 123 | 17 | 17 Sep, **29 Oct** |
| `macd_rsi` | 2 | 1 | 1 | 28 Oct (the 18 Nov row was refused by R7) |
| signal-desk signals | 5 | 5 | 1 | 18 Sep |

Since 30 Oct (14 sessions): **0** graded own trades. The one `macd_rsi` row of 18 Nov was refused by R7 (`risk_allowed` 0), so the review does not count it as an own trade. The what-if rows (`opening_drive_confidence_refused` 235, `mean_reversion_below_bar` 38 since 9 Nov) are not own trades. The review counts them only as text (`what_if_*`, `eod_review.py:1353-1381`). So the rule decides on n=0 nearly every day, and its n=0 answer is "loosen".

**M2. Most keys are already at the loose end.** From `~/.trading-bot/config_cache.json` (the rows the bot reads):

| Key | Row now | Grid | Loose end | Result of a loosen step |
|---|---|---|---|---|
| `macd_rsi_rsi_low` | 45.0 | 10-45 | 45 | none ("end of grid") |
| `macd_rsi_rsi_high` | 55.0 | 55-90 | 55 | none |
| `macd_rsi_adx_flat` | 5.0 | 5-40 | 5 | none |
| `macd_rsi_cooloff_min` | 0.0 | 0-120 | 0 | none |
| `macd_rsi_last_signal_min` | 385.0 | 60-385 | 385 | none |
| `signal_desk_mean_reversion_rsi_low/high` | 45 / 55 | same | loose | none |
| `shadow_confidence_refusal_max_rows_per_day` | 400 | 1-390 | above grid | none (`grid_note`) |
| `signal_desk_macd_cross_floor` | 0.20 | 0-0.7 | 0.7 | +0.014 possible |
| `opening_drive_move_threshold` | 0.0015 | 0.0005-0.05 | 0.0005 | -0.00015 possible |

So tonight, from the logic and the cache, I expect: drive KEEP (the confidence gate stops it; `_choose` returns keep, `:1481-1487`); `macd_rsi` KEEP (grid end); desk KEEP (act bar holds every view, `_act_bar_holds_every_view`, `:1445-1466`) or a +0.014 floor step. I did not run the review. This is a reading of the code, not a result.

The one move that can really happen: a **tighten** after a losing own trade. It moves a line off the loose end by 0.7 RSI points.

**M3. A daily bump starves every other window.** `compute_eligibility` (promotion and the earn-back readiness) starts its window at the version bump and needs 5 trading days and 30 trades (`tier_promotion.py:215-219, 396-470`). The parameter tuner's 20-trade floor reads the same cut (`strategy_outcomes_since_version`, `:309-325`). A daily bump keeps `trading_days` at 2 or less. With item 30 on, a shadow strategy **cannot** become promotion-eligible. Today this costs nothing (M1). It would the day a strategy starts trading. Hand steps already do this: 3 bumps in 2 days.

**M4. A step is live only after the next boot.** `config_sync` prints "The change takes effect at the next start of the bot" (`config_sync.py:1094`). The bot restarts at 06:00 local (`ai.wybe.tbot.morning-restart.plist`: `launchctl kickstart -k gui/501/ai.wybe.tbot`, `Hour 6`). `tbot.lock` was touched at 06:18 on 19 Nov. But `apply_tuned_row` updates `config_cache.json` at once (`_cache_set`). If a morning restart is missed, tomorrow's review reads the **new** value as live, steps from it again, and judges old-value trades as new-value trades.

**M5. Data is not final at 16:40.** The option-book recorder writes 30-snapshot files about every 30 minutes. For 18 Nov the last full file is dated 15:56. The last 7 snapshots (`book-0007-...parquet`) were written on 19 Nov at 07:33:41. The bot process had started at 06:17:57 (`ps`), so the flush came 75 minutes after the start. I did not find what triggers it. The rule-loop template says "the bot's recorder writes a session's last minutes at its next restart" (`docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template`). That is close but not exact. Either way, at 16:40 the last 7 minutes of the day are not on disk. The review drops minutes with no snapshot, so a 16:40 run leaves out about those 7 minutes. That is small against a 50% floor, but it is a fact the report must say. Also `scripts/eod_review.py:14-15` says rows from 15:00 to 16:00 "resolve after 16:30". I did not measure the last resolve time of a session.

**M6. The in-bot nightly gates run at 16:00 sharp.** Both state files read 18 Nov 16:00. A step run at 16:00 sees ungraded rows. The review has `pending` for this (`DaySample.pending`, `:1353-1381`); with `n==0` and `pending>0` it says keep (`:1550-1552`), but with `n>0` and `pending>0` it goes on.

**M7. The rule-loop LaunchAgent is still not installed.** `~/Library/LaunchAgents` holds `ai.wybe.tbot.plist` and `ai.wybe.tbot.morning-restart.plist` only (plus `.bak` files). The nightly rule-loop template (`docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template`) has waited since 17 Nov. "LaunchAgent edits are yours" (plan 19 Nov, N8). An agent cannot install one (permission classifier). Option (b) depends on a step the operator has not yet taken for a similar job.

**M8. Two automatic writers would share one counter.** `shadow_auto_promotion` is ON (cache: `shadow_auto_promotion_enabled True`). Both would write the same keys (`macd_rsi_rsi_*`, desk keys) and bump the same per-strategy version. Each resets the other's evidence window. Item 30's change makes a pending tuner proposal's `current_value` stale, so the older writer refuses (correct, by design).

---

## 4. Options for where item 30 runs

Three triggers. Option (a) has two forms.

| | (a1) in the bot, in process | (a2) in the bot, spawns the script | (b) LaunchAgent script | (c) by hand each evening |
|---|---|---|---|---|
| Who starts it | The cycle, after the close | The cycle, after the close; child at `nice 19` | launchd at 16:40 ET (and a retry at 18:00) | A person or an assistant session |
| Operator action | None | None | **Two install commands** (like `docs/ops/README.md`) | Run one command daily |
| Needs a session open | No | No | No | **Yes** (his 00:28 ET concern) |
| Bot code change | Yes: `app.py`, new nightly step | Yes: `app.py`, spawn and poll | No bot code. `config.py` keys and a boot line only | None |
| Restart to load | Yes (merge after close, restart flat) | Yes | Only for the keys and boot line | No |
| Reads the live settings | Yes, the boot `config` (not the table) | Child reads the table | Script reads the table | Script reads the table |
| Sees `TBOT_*` overrides | Yes | No (child) unless env passed | No (unless plist sets them) | No |
| Heavy read (parquet, bars) | In the loop thread unless worker thread | In a child | In a child | In a child |
| Import guard | **Blocked**: `tests/test_eod_review_cannot_reach_the_live_desk.py:27` lists `tbot.app` and `tbot.web` in `NEVER_IMPORT_IT`. Needs a relaxed guard with a reason, or a rewrite of the core. | Passes (no import) | Passes | Passes |
| File collision tonight | `app.py` is G-loop's file (N2, N3, plan 19 Nov section 1) | same | boot-line hunk only | none |
| New pattern | No | **Yes**: `app.py` has no `subprocess` use today (`grep`) | No | No |
| Host asleep | Bot asleep too | same | launchd runs a missed calendar job at wake (`man launchd.plist`) | A person must be there |
| Same code as the report | Only if the core is extracted (big) | Yes | Yes | Yes |
| Stops with one row | After a restart (boot config) | After a restart | **Next run** (reads the table fresh) | Next run |

What each needs (all options):

| Need | Required? | Note |
|---|---|---|
| Switch `shadow_daily_tuning_mode` (`off`/`shadow`/`act`) | Yes, even for (c) | One row stops it. Three states like `held_read_mode` (`config.py:864, 2630`). `shadow` logs "would apply" and writes nothing. |
| Prod pin | Yes | `SHADOW_DAILY_TUNING_PINNED = {"shadow_daily_tuning_mode": "off"}`, applied in `enforce_profile`, exact string equality. Second lock in the applier: `profile == "paper"` (pattern `learning/shadow.py:882`). |
| Rollback row | Yes | A `SHADOW_DAILY_TUNING_ROLLBACK` dict and a line in `standing_rollback_rows` so a bare `config_sync --apply` keeps it. |
| Boot line | Yes (even if the job is outside) | The switch should be read somewhere in the bot: `config_sync` lists "not-yet-read" among the checks `validate_overlay` makes (`config_sync.py:704`), so a key the bot never reads may be refused. I did not test this. Pattern: `tbot/learning/desk_shadow_bar_boot.py`, test `test_the_boot_never_reported_the_desk_shadow_bar`. |
| Dated CLAUDE.md entry with his words | Yes | Section 5, after SHADOW-DAILY-TUNING. Pinned by a test, like `tests/test_evening_18_nov_claude_md_entries.py`. |
| Tests | Yes | Section 7.4. |

Verdict:

- (a1) costs the most and breaks a guard. Not recommended.
- (a2) works and needs no install, but adds a new pattern (a bot that spawns a child) and a restart. Keep as the fallback if he will not install a LaunchAgent.
- (b) is the cleanest. It needs his two commands.
- (c) works today, with no build risk, and is what happens now. It does not meet "no session needed".

**Recommendation: (c) first, then (b).** The same script serves both. Tonight: build it and run it by hand in `shadow` mode. First `act` run Fri 20 Nov after the close, after the join and the restart. Install (b) when he is ready.

---

## 5. Safety, requirement by requirement

The applier is a separate module (section 7.1). "Live" below means the settings **table** plus the host environment, never the cache and never the boot config.

| # | Requirement | Mechanism | Evidence or pattern |
|---|---|---|---|
| G1 | Paper only | Mode `act` AND `config["profile"] == "paper"` AND prod pin. Anything not provably paper reads as off. | `config.py:3425` pattern; `learning/shadow.py:882-890` |
| G2 | Right time | A trading day only. `now >= close + 35 min`. Review day = last closed session. Refuse 09:20-16:05 (`refusal`). | `eod_review.py:185-217` |
| G3 | Never on a degraded day | Review `quality.degraded` false, **and** usable minutes at least 80% (D6), **and** no failed read. | `eod_review.py:359-410, 1867-1870` |
| G4 | Never a strategy that trades | Re-read `<strategy>_mode` from table and env at write time. Refuse `act`. A strategy can be promoted between the report and the write. | `tier_promotion.py:178-208` (`STRATEGY_MODE_KEYS`, `promoted_strategies`) |
| G5 | Never a paper key, risk rule, pinned or ceiling key | Allow list as a literal in the applier (13 keys, parity test against the review). Deny: prefix `long_term_`, `NEVER_LOOSENED`, risk rules, **every** dict named `*_PINNED`, `*_CEILINGS`, `*_FLOORS`, with a short reviewed carve-out list (F1). | `eod_review.py:150-180`; `config.py` dicts |
| G6 | Only steps | Apply `loosen` and `tighten` only. `off` and `paper` stay report lines (D3). | F5, F6 |
| G7 | Only complete samples | The strategy's own `pending == 0`. Else skip with the reason. | `eod_review.py:1353-1381, 1550` |
| G8 | One step a day per strategy | `UNIQUE(strategy, review_date)` where outcome is `applied`. A rerun the same evening finds the row and does nothing. One key per strategy per day (the review emits one line per strategy). | new table; pattern `schema.sql:1720` |
| G9 | Re-read the live value | Read the table row (`config_sync._read_rows`) and the host source (`value_sources`). Refuse if row value differs from `Step.current` (tolerance 1e-9). Refuse if the source is `environment`: a table write would do nothing. | `config_sync.py:929, 441-459`; F7 |
| G10 | The value is recomputed | The applier calls `next_value(key, live, direction)` itself. It does not trust the number in the report. It checks the grid, `BOUNDS` and `LOOSER_SIGN`. | `eod_review.py:1173-1195` |
| G11 | A tether | A key may not move more than K steps from its **anchor** (the value when the job first touched it, or the last human `--set`). Past K the line is "needs your word". Not in his words. D5. | Prior brief: `docs/research/auto-parameter-learning-2026-11-18.md:132` |
| G12 | Is the last step live? | Skip if no bot start happened after the last applied step. Signal: `tbot.lock` mtime (the rule-loop template uses it). | M4 |
| G13 | One validated write | `apply_tuned_row`: validate, whole-table check, one transaction, read back, cache update. | `config_sync.py:1156-1215` |
| G14 | Judge only after the bump | Bump the version for **every** key written, with reason `shadow-daily-tuning`. The review already cuts samples at the bump. | `tier_promotion.py:272`; `eod_review.py:1332, 1384` |
| G15 | Crash safety | Write an audit row `pending` first. Then row, then bump, then mark `applied`. On the next run reconcile a `pending` row: if the table holds the new value, finish it; else mark `failed`. | Gap in `shadow_auto_promotion` (2.2) |

Judging a change:

- The next review already shows each recorded change and the trades after its bump (`judge_change`, `eod_review.py:1342`). Feed it from the **audit table**, not from the markdown `changes` block. That closes the open test gap "item 18 sticky retire" (plan 19 Nov section 2).
- **Finding F9.** Every `loosen` and `tighten` line says `retire_rule="revert the row if tomorrow's independent net is below zero"` (`eod_review.py:1573`). A person follows that. An automatic job must not. A revert would be a second change on the same day and would fight tomorrow's own line ("tighten after a loss"). In `act` mode the applier must say instead: "no automatic revert; tomorrow's line decides".

What the operator sees for each change:

| Channel | What |
|---|---|
| Log | One `log.warning` per applied step: strategy, key, old, new, sample, noise label, version, rollback command. One `log.info` per skipped step with the reason. |
| Table | Append-only `shadow_daily_tuning` row for **every** decision, applied or not (unknown is not zero: a skip is a stated row). |
| API and page | `GET /api/shadow_daily_tuning` and a panel beside `shadow_auto_promotions` (`api.py:11065`; page `index.html:8481`). Read-only. |
| Next review | A section "Changes made by the job and what followed". |
| Boot line | Mode, source, pin, last run date, last applied step. |
| `config_sync` | A drift line that says "written by the daily tuning on DATE; deliberate, not stale" (like `describe`, `config_sync.py:292-330`). Without it a bare `--apply` tells him to clear every tuned row. |

How to stop it:

1. Set `shadow_daily_tuning_mode` to `off` (or `shadow`). The script reads the table fresh: it takes effect on the next run, with no restart.
2. LaunchAgent: `launchctl bootout gui/$(id -u)/ai.wybe.tbot.eod-tune`, then delete the plist.
3. Undo one step: `python scripts/eod_tune.py --revert STRATEGY DATE`. It sets the old value back through the same guarded path and bumps again. By hand: the `config_sync --set KEY=OLD` command printed in the log line.

Across a restart:

- State lives in the ledger table and the settings table. Nothing is in memory.
- A rerun is idempotent (G8).
- A bot restart does not undo a step. The bot loads the row at its next boot (M4).
- A restart **during** the apply is covered by G15.

---

## 6. Does anything reach a real order?

No path is needed, and none is built. What the repo can and cannot prove:

**What cannot be asserted.** "The module's import closure contains no order module" fails for every writer in this repo. Measured with the repo's own AST walk (scratchpad script):

| Module | First path to an order-path module |
|---|---|
| `shadow_auto_promotion` | `-> tbot.storage.db -> tbot.storage.trades -> tbot.broker.base`; also `-> tbot.learning.shadow -> tbot.engine -> tbot.paper_trading.risk` |
| `config_sync` | `-> tbot.storage.config_table -> tbot.storage.db -> tbot.storage.shadow -> tbot.learning.shadow -> tbot.engine` |
| `eod_review` | same, and **to `long_term`**: `-> tbot.research.option_book_replay -> tbot.research.intraday_exit_replay -> tbot.paper_trading.compute.long_term` |

`tbot.learning.shadow` imports `tbot.engine` (`learning/shadow.py:62`, for a type). `tbot.broker.base` holds shared types. The order **submit** modules are `tbot.broker.webull`, `.simulator`, `.registry`. I walked the graph for those three alone. None of `shadow_auto_promotion`, `config_sync`, `tier_promotion`, `eod_review`, `parameter_tuner` or `tbot.learning.shadow` has a path to them. Nor does `tbot.engine` (the broker is injected). None of the first five reaches `tbot.capital`, `tbot.money`, `tbot.app` or `tbot.web` either. So a "no venue module in the closure" check passes today for every writer. It guards a future edit. It does not prove more than that.

**What the repo asserts instead** (patterns to copy):

| Test | Pattern | File |
|---|---|---|
| No order-path module imports the new module, directly or transitively | Reverse direction: `LIVE_ORDER_PATH` plus `tbot.app`, `tbot.web` | `tests/test_parameter_tuner_cannot_reach_the_live_desk.py`; `tests/test_eod_review_cannot_reach_the_live_desk.py:61-93` |
| The new module reaches no `long_term` module | Forward closure to `LONG_TERM_PATH` | `tests/test_shadow_auto_promotion_cannot_reach_long_term.py:103-131` |
| The new module imports no venue and no settings writer | Direct-import check | `tests/test_eod_review_cannot_reach_the_live_desk.py:96-100` |
| No spelling of a broker import | `from tbot import broker`, relative, `importlib`, `__import__`, `exec`, `eval`, `getattr(x, "broker")`, a string `tbot.broker` | `tests/test_r17_same_day_nothing_held.py:618` (`_venue_submit_problems`, spelling half) |

The pattern, as the repo writes it (keep short):

```python
def _graph():
    return {name: {m for m, _ in _imports(path) if m.startswith("tbot")}
            for name, path in _sources()}          # ast.walk: also sees imports inside functions

def _reaches(graph, start, target_prefixes):       # a path of module names, or []
    ...
assert not _reaches(_graph(), NEW_MODULE, LONG_TERM_PATH)
assert not any(_under(m, NEW_MODULE) for name, path in _sources()
               if any(_under(name, p) for p in NEVER_IMPORT_IT) for m, _ in _imports(path))
```

**A stronger design is possible here.** If the applier takes every effect as an argument (read row, write row, bump version, record audit, clock), it imports only the standard library and `tbot.market_calendar`. Its own closure can then be asserted **empty of every order-path module**, including `tbot.engine`. No existing writer can say that. The script, which is outside `src/`, supplies the real effects. This also matches `ApplyRowFn` in `shadow_auto_promotion.py:450`.

Also assert, by AST: the applier module calls no function named `submit`, `place_order`, `cancel`, `amend`, `preview`, and defines no `OrderIntent`.

---

## 7. Recommended design

### 7.1 Parts

| Part | New or changed | Content |
|---|---|---|
| `src/tbot/learning/shadow_daily_tuning.py` | new | Pure core. `Step` (plain dataclass: strategy, action, key, current, direction, sample, quality figures), `Effects` (injected callables), `plan()` (all guards, returns one `Decision` per step with a stated reason) and `apply()`. Imports: stdlib and `tbot.market_calendar` only. Holds the allow list as a literal, the tether, the deny union (computed by a function the test calls). |
| `scripts/eod_tune.py` | new | Thin. Builds the review with the existing `build_review`, turns `Hypothesis` into `Step`, builds real `Effects` (`config_sync._open_table`, `apply_tuned_row`, `bump_parameter_version`, audit insert). `--dry-run` is the default. `--apply` needed to write. `--revert STRATEGY DATE`. Refuses market hours. `nice 19`. Does **not** extend `scripts/eod_review.py`, so that script stays read-only (`tests/test_eod_review_script.py::test_the_review_wrote_more_than_its_one_file` stays true). |
| `src/tbot/storage/schema.sql`, `db.py` | changed | Table `shadow_daily_tuning`: `strategy`, `review_date`, `key`, `action`, `old_value TEXT`, `new_value TEXT` (bools allowed), `n`, `wins`, `net`, `noise`, `quality`, `outcome` (`applied`/`skipped`/`pending`/`failed`/`reverted`), `reason`, `version_after`, `applied_at`, `recorded_at`. Unique index on `(strategy, review_date)` where outcome in (applied, pending). Needs a schema bump (v22 to v23): bot-loaded, merge after close, restart flat. The first `act` run waits for that restart. |
| `src/tbot/config.py` | changed | `shadow_daily_tuning_mode` (default `act` on paper, D2), `SHADOW_DAILY_TUNING_PINNED`, `..._ROLLBACK`, enforce loop, `standing_rollback_rows`, value check like `held_read_mode` (`config.py:4028`). |
| `src/tbot/learning/shadow_daily_tuning_boot.py` | new | Boot line. One call in `app.build`. |
| `src/tbot/storage/config_sync.py` | changed | Read the new table so a tuned row is "deliberate, not stale". Names no config key (a test holds that: `tests/test_config_sync.py`). Use the table name only. |
| `src/tbot/web/api.py`, `index.html` | changed | `GET /api/shadow_daily_tuning` and a panel. |
| `docs/ops/ai.wybe.tbot.eod-tune.plist.template` and README | new | LaunchAgent at 16:40 ET and 18:00 ET. Same style as the rule-loop template. He installs it. |
| `CLAUDE.md` | changed | Dated entry (7.5) and a fix of the "2% of range" sentence (F3). |

**File collisions tonight** (plan 19 Nov: G-loop owns `app.py`; G-page owns `index.html` and `cadence.py`): the boot call needs a 3-line hunk in `app.py`; the panel needs `index.html`. Give both to those owners, or land them after those groups merge. Everything else is file-disjoint.

### 7.2 Flow of one evening (numbered)

1. 16:40 ET. The script starts. It reads the switch and profile from the table and environment (`load_config` plus overlay). Mode `off`: exit. Mode `shadow` or `act`: continue.
2. It checks time and day (G2) and builds the review for the last closed session, read-only.
3. If the day is degraded, it records one `skipped` row per strategy and exits.
4. For each `loosen` or `tighten` line it runs G4 to G12 and records a `pending` row.
5. In `act` mode: G13, G14, mark `applied`. In `shadow` mode: record `skipped: would apply`.
6. It writes the review file (with the new section) and one summary line to the log.
7. 18:00 ET. A second run finds the rows and does nothing, or retries a day that was refused only for `pending` trades.
8. 06:00 ET next day. The morning restart loads the new rows. 06:18 `tbot.lock` moves. The next evening G12 sees a start.

### 7.3 The decision rule is not changed

The applier moves the review's step. It adds no rule of its own except the guards. I recommend no new strategy logic in the first version.

### 7.4 Tests, named after the mistake

Write first, fail first, then build. The verifier mutation-tests each (reinstate the defect, confirm the named test fails).

| Test | Mistake it stops |
|---|---|
| `test_a_long_term_key_was_tuned_by_the_daily_job` | Any `long_term_*` key, or the strategy `long_term`, reaches a write. Also asserts the runtime `AssertionError`. |
| `test_a_prod_profile_applied_a_daily_step` | Pin and second lock. Tries `TBOT_PROFILE=prod`, a settings row, a `1`, a string, `None`, a missing profile. |
| `test_a_pinned_ceiling_or_floor_key_was_tuned` | Deny union over **every** `*_PINNED`/`*_CEILINGS`/`*_FLOORS` dict. Fails if a new dict adds an allow-list key. |
| `test_the_applier_allow_list_drifted_from_the_reviews` | Parity of the literal with `eod_review.shadow_allow_list()`. |
| `test_two_steps_landed_for_one_strategy_in_one_day` | G8, with a rerun and with two processes. |
| `test_a_rerun_applied_the_same_step_twice` | Idempotency. |
| `test_the_step_was_computed_from_the_cache_and_not_the_table` | G9. A stale cache and a newer table row. |
| `test_a_hand_set_row_was_overwritten_by_the_daily_job` | G9 mismatch. |
| `test_an_environment_pinned_key_was_written_and_did_nothing` | G9 source `environment`. |
| `test_a_step_was_applied_on_a_degraded_day` | G3, including 60% usable under the 80% floor. |
| `test_a_step_was_applied_while_the_strategys_trades_were_still_open` | G7. |
| `test_the_job_ran_inside_market_hours` | G2, with a half day (close 13:00) and a holiday. |
| `test_a_strategy_promoted_to_act_was_tuned` | G4, mode flipped between report and write. |
| `test_the_version_was_not_bumped_for_a_key_outside_tunable_keys` | G14 for `macd_rsi_cooloff_min` and an `_enabled` row. |
| `test_a_crash_between_the_write_and_the_bump_left_no_record` | G15. |
| `test_the_value_walked_out_of_its_tether_in_small_steps` | G11. |
| `test_an_off_line_was_applied_by_the_job` | G6. |
| `test_the_off_streak_could_never_reach_three_after_a_daily_bump` | F5: documents the chosen behaviour (D3). |
| `test_a_key_at_the_end_of_its_grid_was_stepped` | The "end of grid" line is a skip with a reason, not a no-op write. |
| `test_the_daily_tuning_module_reached_a_venue` | Direct import, spellings (reuse `_venue_submit_problems` spelling half), and closure free of every order module. |
| `test_an_order_path_module_imported_the_daily_tuning_module` | Reverse direction, with `tbot.app` and `tbot.web`. |
| `test_the_daily_tuning_module_reached_long_term_code` | Forward closure. |
| `test_a_setting_was_written_with_no_audit_row` | Every write has a row. Every skip has a row. |
| `test_the_boot_never_reported_the_shadow_daily_tuning` | Boot line is called by `app.build`. |
| `test_a_bare_config_sync_apply_cleared_the_daily_tuning_switch` | `standing_rollback_rows`. |
| `test_a_tuned_row_was_reported_as_stale` | `config_sync` drift text. |
| `test_the_entry_said_two_percent_and_the_code_took_ten_percent_of_the_value` | CLAUDE.md text against `next_value`. |
| `test_the_entry_hid_its_conflict_with_the_sample_floor` | Extends the pinned-entry test: the entry names section 5's floor and the exceptions. |
| `test_the_revert_rule_promised_a_second_change_on_the_same_day` | F9: the line text in act mode. |
| `test_the_api_hid_a_skipped_step` | The route lists skips. Also `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`. |

### 7.5 The dated CLAUDE.md entry (outline)

Section 5, after SHADOW-DAILY-TUNING. Title: "Automatic daily shadow tuning (SHADOW-DAILY-TUNING-APPLY, 19 Nov 2026), shadow only".

His words, from the session transcript (Eastern, checked in the JSONL on 19 Nov):

- 00:28 ET: "tomorrow if any of it did not trade does it automatically chnages stargey i mean rules it make trade next day?"
- 00:28 ET, the offer he answered: "A scheduled job after the close runs the review and applies the shadow steps itself. It uses only the safe list of shadow settings: never paper, never real money (locked in code). It does one step per strategy per day, and each change is logged and can be undone with one row." and "Shall I add 'apply the daily shadow tuning automatically' to the plan, with research first and the report to you before building?"
- 00:32 ET: "we can builkd that tmw not today"
- 18 Nov 20:56 ET: "i have asked you to remove 30 trade limit right it have to do it daily with what it got"
- 18 Nov 14:18 ET: "...in the long term, in the shadow, you can touch it and make changes."

Readings, said plainly: "tmw" is read as Thu 19 Nov. His "yes" is to a build **after research and a report**; the build then waits for his answers to D1-D8. The 00:28 ET offer also said the pattern was "already" in the bot and "tested". That is true of the scaffold only.

The entry must also say: the conflict with section 5's 30-trade floor (already excepted by SHADOW-DAILY-TUNING), "the ONE mechanism that may write a live settings row with no human approval" becomes two (`shadow_auto_promotion`'s docstring, SHADOW-AUTO-PROMOTE's heading, `app.py:1383` field doc, `config_sync.apply_tuned_row` docstring), the F3 fix, the unreachable "off" rule (F5), the window effect (M3), "not locked to paper" only if true (it will be pinned), rollback (one row), deployment order, and a "not claimed" block.

### 7.6 Decisions for the operator

| # | Decision | My recommendation | Why |
|---|---|---|---|
| D1 | Where it runs | (c) now, (b) when he installs; (a2) only if he refuses (b). Never (a1). | Section 4 |
| D2 | Default mode on paper | `act` (his word: build it; shipped as the paper default like `held_read_mode`). `shadow` is the one-row middle way. | M1, M2: the first week will change almost nothing. |
| D3 | Does "off" apply by itself? | No. Report line only. | F5, F6 |
| D4 | `opening_drive_move_threshold` and `macd_rsi_enabled` in or out | Out for v1 (report only). Add after he says. | Precedent: `CROSS_STRATEGY_READ_KEYS`; F1 |
| D5 | A tether | Yes. Suggest at most 5 grid steps or 50% of the anchor, whichever is smaller. | 22 one-way days cross a whole RSI grid |
| D6 | Usable-minutes floor to apply | 80% (the review shows lines from 50%) | No human reads the day before the write |
| D7 | Accept that daily bumps starve promotion and tuner windows | Accept and say it in the entry. Put `shadow-daily-tuning` in the bump reason so readers can tell it from a code bump. | M3 |
| D8 | First `act` night | Fri 20 Nov, after the join and restart. Tonight: dry-run by hand. | Schema bump is bot-loaded |

### 7.7 Effort and gates (estimate, not measured)

About 600 lines of code and 1,000 of tests. Two file-disjoint builders: (1) core, script, tests; (2) config, schema, boot line, `config_sync`, API, panel. Start at 16:05 ET (CLAUDE.md: no builds 09:30-16:00). Gates: tests first, adversarial review, independent verifier with mutation tests, one full suite on the join head, merge after the close, restart while flat. Do not start the full suite while the live bot trades.

---

## 8. Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | **Noise thermostat.** The rule loosens on no trade and tightens after a loss. It has no measure of whether a value helps. With n of 0 to 1 a day it drifts. 5 one-way days move an RSI line 3.5 points; 22 cross the grid. | G11 tether, one key a day, keep at grid ends, a flip is logged. |
| R2 | One loss tightens a lever the operator set loose on purpose. | Tether anchor. D5. |
| R3 | Windows starved by daily bumps (M3). "Off" unreachable (F5). | D3, D7. |
| R4 | Stale cache or environment override gives a wrong `current` or a no-op write (F7). | G9. |
| R5 | A missed morning restart double-counts a step (M4). | G12. |
| R6 | Two automatic writers share one counter (M8). | Distinct bump reasons; G9 refuses when the other moved the key. |
| R7 | Incomplete data at 16:40 (M5, M6). | G7 and the 80% floor; the report says what was left out. |
| R8 | Report and applier diverge if the core is copied. | One core. The applier recomputes the value with the review's own `next_value`. |
| R9 | Host asleep at 16:40. | launchd fires at wake; the unique key makes it safe. In Oct the host lost 6 of 10 sessions to sleep (memory note); today it is on battery. |
| R10 | `apply_tuned_row` is read then write, not compare and set. A hand `--set` in the same second can lose. | G9 narrows it. State it. |
| R11 | The settings table is shared with Postgres. Every host that reads it sees the row. | Prod pins hold at every door; the keys are shadow keys. Not new. |
| R12 | A tuned row looks like a stale row to `config_sync --apply`. | New reader in `config_sync` (7.1). |
| R13 | A shadow `loosen` can create junk what-if trades that lose the spread, then tighten the next day. `macd_rsi_last_signal_min` at 385 sits after the 15:40 flatten. | Not part of item 30. Listed so it is not lost. |

---

## 9. Not claimed, and not verified

Not claimed:

- Any edge. A one-step move on a day of 0 to 5 trades is a decision, not a finding. The win rate of a coin-flip strategy spans about 31 points at 10 trades and 22 at 20 (CLAUDE.md, TRADE-LEARNING-LOOP). At 1 trade it spans everything.
- That the rule finds a better value. It is a trade-rate thermostat: it loosens when nothing trades and tightens after a loss. With no edge it wanders.
- That tuning on 5 noisy trades cannot drift. It can. The tether bounds the drift. It does not remove it.
- That the first week changes anything. From M1 and M2, probably not.
- That `act` is wise as a first state. It is the paper default he asked for, with `shadow` one row away.

Not verified:

- What the review prints tonight. I did not run it (market hours, and the brief says not to).
- When the last row of a session resolves. The script says "after 16:30". I did not measure it.
- That a missed `StartCalendarInterval` job fires at wake on this host. I read the man page only.
- That `tbot.lock` mtime changes on every bot start. It read 06:18:03 on 19 Nov and the process started 06:17:57 (`ps`), which fits. I did not test a second restart.
- What triggers the recorder's flush of a session's last snapshots (07:33:41 on 19 Nov, 75 minutes after the start).
- That the schema bump (v22 to v23) is safe with the old bot running while the script migrates the ledger. I recommend the first `act` run only after the restart.
- Whether `all_degraded_windows` includes host gaps.
- The file and line numbers are from HEAD `0514e49d`. The G-loop, G-chain and G-page builds will move `app.py` and `index.html` lines.
- Counts in M1 are own-tag rows in `shadow_prediction`. I did not rerun `independent_rows`.

---

## 10. Evidence index

| Item | File |
|---|---|
| Plan item 30, item 22, item 18 | `docs/PLAN-2026-11-18-EVENING-BUILD.md` (rows 18, 22, 30) |
| N11 | `docs/PLAN-2026-11-19-EVENING-BUILD.md` |
| Hand review | `docs/research/eod/2026-11-18-by-hand.md` |
| Earlier research on parameter learning | `docs/research/auto-parameter-learning-2026-11-18.md` (sections 5, 6) |
| Review, script | `src/tbot/research/eod_review.py`, `scripts/eod_review.py` |
| Existing writer | `src/tbot/shadow_learning/learning/shadow_auto_promotion.py`, `src/tbot/storage/config_sync.py` |
| Version and eligibility | `src/tbot/learning/tier_promotion.py` |
| Closure tests to copy | `tests/test_parameter_tuner_cannot_reach_the_live_desk.py`, `tests/test_shadow_auto_promotion_cannot_reach_long_term.py`, `tests/test_eod_review_cannot_reach_the_live_desk.py`, `tests/test_r17_same_day_nothing_held.py:618` |
| LaunchAgent pattern | `docs/ops/README.md`, `docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template` |
