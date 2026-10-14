# CHART-GATE: the opening drive reads the chart before it buys (13 Oct 2026)

**Status (14 Oct 2026)** built on base_tsla 9e5245d, paper account only, **off on prod**, and
since 14 Oct 2026 **recording, not refusing, on paper** (section 0). A decision, not a
finding: no chart indicator has been shown to have an edge on this bot's trades (the repository's
own 60-session opening-range study had t=1.58, not significant; its 2,014-session study found
reversal exits worse than a plain hold). It is built so that it can be measured, and it claims
nothing.

The operator, 13 Oct 2026 (verbatim): *"It has to look into the graphs it has to look into graphs
and everything before it makes trade that is what I'm trying to say"*; *"whenever you think it is
going up and if you think that it's going down you have to sell it"*; *"We can increase number of
trades, right?"*.

## 0. The decision of 14 Oct 2026: the gate RECORDS on paper and refuses nothing

**What changed, and why.** The operator, 13 Oct 2026, verbatim: *"If it is not able to buy,
then there's an issue with your thing, right?"* and *"I don't want it to move after it moved ...
Before it moves, you have to buy."* The measured record behind the shipped gate (this document's
section 4, re-derived by the independent verifier to the cent; in-sample, below the 30-window
floor, so a description and not a finding):

| | shipped veto gate |
|---|---|
| entries the drive proposes per session | **36% fewer** on the derived tier (6.65 to 4.25 a session, 20 sessions), **51% fewer** on the recorded Webull tier (5.89 to 2.89, 9 sessions) |
| readable entries vetoed | **70%** |
| an unreadable chart | refuses every one (the recorded book reaches the 200 bars it needs only on 1 Oct) |
| the entries it would have PASSED vs vetoed | passed did worse: derived tier pass 14 / -$399.56 / 1 win, veto 35 / -$270.04 / 7 wins; recorded tier pass 5 / -$195.60 / 0 wins, veto 6 / -$163.72 / 0 wins |

MACD "not shrinking" is a **lagging confirmation**: it removes exactly the early entries the
operator asked for. So the lead decided, on his words and not on a finding: the gate stays built
and keeps RECORDING its verdict on every drive read, and on paper it no longer REFUSES.

**The mode.** `chart_gate_mode`: `off` (no chart read) | `record` (**paper default**: the
verdict is computed and recorded on the reading, the order's meta, the drive log row, the page, and
one INFO line `chart_gate: mode=record state=... fires=...` per read; it NEVER turns a fire into a
refusal, an unreadable chart included) | `veto` (the behaviour of 4453217: a disagreeing or
unreadable chart refuses). **The one row back to the veto: `chart_gate_mode` veto** (or
`TBOT_CHART_GATE_MODE=veto`), then a restart. A row to keep, not to clear
(`standing_rollback_rows`).

**`chart_gate_enabled` stays the master switch**, so no two keys can disagree: one function,
`opening_drive.chart_gate_mode`, resolves them. `chart_gate_enabled` False is `off` in every mode
(the old rollback row still works), a prod profile is `off`, a configuration that names the
switch and no mode is `veto` (the gate as it was), and an unusable mode is `veto` at ERROR. The
boot line says `chart gate RECORD|VETO|OFF` with the value and source of every number, and the
Switches page shows the effective mode on the `chart_gate_enabled` row.

**Prod, stated exactly.** At 4453217 `CHART_GATE_PINNED` held `chart_gate_enabled` **False** on
prod, so prod's effective mode was `off`, not `veto` -- and the drive does not run on prod at all
(`read_drive` refuses a prod profile first). That is unchanged. The new key is pinned `veto` there
so that no door (loader, a real-money credential, an environment line, a settings row, the boot)
can make prod `record` or `off`; the effective prod mode stays `off`. One test per door.

**The faster re-entry survives, as a speed-up.** In `record` and `veto` alike the ten-minute gap
and the 0.15% change apply when the chart was read and AGREES with this move; when it does not
agree (or cannot be read) the standing 30 minutes and 0.30% apply -- a speed-up is never a refusal
(`test_a_faster_reentry_was_refused_in_record_mode`). **This is a decision on the operator's words,
not a finding**: nothing here shows that either mode has an edge, and `record` exists so that the
verdict can be measured against the entries it did not refuse.

**Grading, now that nothing is refused.** Every entry carries `meta.drive.chart` (mode, state,
failed terms, indicator values, bars, newest bar, age) in the ledger and its drive log row, so
the record is a plain split of real entries by verdict: pass against would-have-vetoed against
unreadable, on the same sessions, on the same fills. That split is the experiment; it needs 30
independent windows before it says anything.

## 0a. Merged with DRIVE-TRIGGER-015 and DRIVE-NEXT-BEST (13 Oct 2026)

Two other decisions landed on the integration branch beside this one. Both are kept; this is
what each does to the gate and what the gate does to each. Sections 1 to 5 below were measured
at the **0.30% trigger and thirty-minute base gap**; they have not been re-measured at the
shipped numbers (see "Not verified").

| from | what | effect on the gate |
|---|---|---|
| DRIVE-TRIGGER-015 | paper `opening_drive_move_threshold` 0.30% to **0.15%**, `drive_refire_min_gap_min` 30 to **1.0** (prod floors 0.30% / 30) | the chart is read on every move that clears the SHIPPED trigger (`_trigger(config)`, the one reader), so a +0.20% move now has a verdict: `test_the_chart_was_not_asked_on_a_move_between_the_new_trigger_and_the_old_one` |
| DRIVE-TRIGGER-015 | the signal desk keeps its OWN thirty-minute key, `signal_desk_refire_min_gap_min` | the desk never reads `drive_refire_gap_chart_agrees_min` (`test_the_new_keys_are_read_by_one_module_only`) |
| DRIVE-TRIGGER-015 | `CHART_GATE_PINNED` no longer copies the shipped default | prod's chart-agrees gap is the literal 30 (`DRIVE_REFIRE_GAP_PROD`) |
| DRIVE-NEXT-BEST | a held contract is excluded BEFORE ranking, and a drive-only rich band | downstream of the gate: a verdict is recorded before a contract is chosen and nothing in the selection reads it |

**The re-entry speed-up, on the shipped paper numbers.** The drive takes the SMALLER of the base
gap and the chart-agrees gap, and the smaller of the standing move change and the chart-agrees
one. With the base gap at one minute the ten-minute chart-agrees gap is **moot** (it can never
lengthen the wait: `test_the_chart_agrees_gap_lengthened_the_base_gap`), and what a RECORDED
agreement still buys on paper is the move change: 0.15% instead of 0.30%
(`test_the_recorded_agreement_did_not_speed_up_the_reentry_at_the_shipped_numbers`). In `record`
mode that is a speed-up on a recorded verdict and never a refusal, as before.

**Test posture.** The gate's own test files and `tests/chart_gate_fires.py` pin the 0.30% / 30
minute trigger (`tests.legacy_drive_trigger.LEGACY_DRIVE_TRIGGER`) and `chart_gate_mode` `veto`
ON PURPOSE, so they keep their subject; what ships is `tests/test_drive_trigger.py` and
`tests/test_chart_gate_record_mode.py`.

**Not verified.** The measured table in section 0 and the replay in section 4 are at 0.30% / 30
minutes. At 0.15% the drive fires on smaller moves, the gate would read the chart on more of
them, and how often it would say veto there has not been run. `record` makes no claim that
either answer is good.

## 1. What the drive does with the chart (veto mode; paper ships `record`, section 0)

After the move from the official open clears +/-0.30% and **before** a contract is chosen
(`compute/opening_drive.py::read_drive`), the drive asks the five-minute chart whether it agrees
with the move's direction `d` (up = calls, down = puts), from **closed bars only**:

| term | up | down |
|---|---|---|
| (a) MACD(12,26,9) histogram | above zero **and** not below the previous closed bar's | below zero **and** not above the previous closed bar's |
| (b) last closed close vs its EMA (`chart_gate_ema_period`, 20 bars) | above | below |
| (c) RSI(14) (`chart_gate_rsi_ceiling` 75 / `chart_gate_rsi_floor` 25) | under 75 | over 25 |

PASS only when (a), (b) and (c) all hold. The three thresholds are the pre-registered defaults,
bounded as config keys, and were **not fitted to any data**.

* **A veto never creates a trade.** The gate can only turn a fire into a refusal. (Test:
  `test_a_veto_created_a_trade`; mutation: skipping the log on a pass is killed.)
* **An unreadable chart refuses, loudly, and says why**: no series, a one-minute series, fewer
  than `MIN_BARS` (200) closed bars, a newest bar more than `MAX_MISSED_BARS` (3) bars of session
  time old, a hole before the newest bar, a duplicate or out-of-order stamp, a naive timestamp,
  a bar with no usable close, an indicator that is not a number, or no chart input at all
  (`test_an_unreadable_chart_was_read_as_agreement`, 14 cases).
* **The refusal names the failing terms with their numbers**, e.g.
  `chart gate vetoed this up move (5m webull, 312 closed bars, newest 10:15 closed 2.2 min ago):
  (a) the MACD histogram -0.021 (previous -0.034), not above zero; (b) the last closed close
  361.20 is under its 20-bar EMA 361.90`.

### The chart is the bot's own chart

The gate does not invent a second chart. It reads what `compute/regime.py::read_regime` reads:
regular session, `closed_only(now)`, the overnight move differenced out (`gap_adjusted`, because
both indicators are recursive and one overnight jump propagates), and takes `MIN_BARS` and
`MAX_MISSED_BARS` from that module. `test_the_gate_read_a_different_chart_from_the_regime` holds
the gate's histogram and RSI to the regime's on a tape with real overnight jumps.

### Bar source, history, age (CLAUDE.md section 2: never mix sources inside one snapshot)

* `on` mode (the live configuration): the move is measured on the Webull book's final one-minute
  series and the chart is the **same book's five-minute aggregate of that same tape**
  (`_BarStage.chart_input` -> `WebullBarBook.trading_series("5m")`). `off`/`shadow`: both the
  move and the chart are the stockanalysis five-minute series. No provider was added and no
  network call was made.
* History: the book holds the last 5 session dates (`_SEED_SESSIONS`), so at 09:31 it holds up
  to 4 prior sessions = **up to 312 closed five-minute bars**, against the 200 needed. On the
  recorded sessions the count at the 09:31 entry of 5 Oct was exactly 312.
* **What the gate reads at 09:31-09:35.** No five-minute bar of the session has closed before
  09:35:00, so the newest CLOSED bar is the previous session's 15:55 and the chart read is the
  prior sessions' chart (a human looking at a five-minute chart at 09:31 sees the same). The
  freshness test is the regime's: bars missing since the newest, in **session** time, so the
  overnight gap is not "stale". The sentence says "the previous session's last bar" rather than a
  number of minutes. Of the 54 real entries, 1 was decided before 09:35:05.
* Every verdict carries `source`, `interval`, `bars`, `first_bar_ts`, `newest_bar_ts`, and
  `closed_age_s` (seconds since the newest bar CLOSED; bar stamps are bar OPENS).

## 2. The re-fire rule (the "more trades" part, and the fade fix)

Three keys and one fix, all in `OpeningDriveLog.blocked` / `read_drive`:

| key | paper | prod (pinned) | bounds | what it does |
|---|---|---|---|---|
| `drive_refire_directional` | **True** | **False** | bool | The move condition is one-sided: on the side the last fire was taken a re-entry needs the move to have EXTENDED by the change; a fade toward the open is refused ("the move has faded to +0.64% from +1.04% when it fired"); a move across the open is a reversal and stays a new signal. |
| `drive_refire_min_move_change` | 0.003 | 0.003 | 0.05% - 0.60% | The standing change (fraction of the open). **Was read since 15 Sep and never declared** (no `TBOT_*` line or row could reach it); declared now at the value the reader fell back to. |
| `drive_refire_gap_chart_agrees_min` | 10 | 30 | 5 - 60 min | The re-entry gap, used **only when the gate is on and has just passed**. `drive_refire_min_gap_min` (30) is untouched and still what the signal desk reads. |
| `drive_refire_min_move_change_when_chart_agrees` | 0.0015 | 0.003 | 0.05% - 0.30% | The change a re-entry needs, **only when the gate is on and has just passed**. Never larger than the standing change (the reader takes the smaller). |

Untouched and shown to still bind (`test_the_faster_refire_bypassed_the_daily_cap_or_the_cool_off`,
`test_the_daily_trade_cap_and_the_cost_gate_still_bound_a_relaxed_drive`): the 15-fires-a-day cap
(at the smallest gap and change, the 16th is refused), R16's daily trade count, R6's cost gate,
the cool-off after a profitable sale, one position per contract, R7. Nothing downstream
(`risk/`, `engine.py`, `broker/`) reads any new key (asserted by source scan).

**The refusal text names which condition blocked**: the gap says how long ago and how long it
needs ("fired 6m ago and a re-entry needs 10m"); the move says the move now, the move at the
fire, and what a new signal needs, in the one-sided words (`faded`, `extended by only 0.15%,
short of the 0.30% a new signal needs`). When the chart did not agree, the numbers shown are the
standing 30m / 0.30%, said as that.

### What a restart does to the prior move

The one-sided rule's prior is the drive log row's `move` (`data_dir/opening_drive.json`, one row
per Eastern date, written atomically on a fill by `_note_opening_drive`). It is on disk: a
restart reads the same number back, so a fade is refused across a restart
(`test_a_restart_forgot_the_move_the_last_fire_was_taken_at`). A row whose move will not parse
refuses ("cannot be shown this is a new signal"); an unreadable file holds the drive off for the
day. The row keeps the **latest** fire's `at`/`move`/`chart` (a late-discovered earlier fill does
not rewind it).

## 3. Where every verdict goes (writer, reader, restart)

| | writer | reader | across a restart |
|---|---|---|---|
| input bars | `WebullBarBook.refresh(at)` once a cycle (`_BarStage.refresh`), recorded to `bars/webull-<date>.jsonl` | `_BarStage.chart_input` -> `chart_agreement` | the book seeds the last 5 sessions from disk at the first cycle |
| the verdict | `chart_agreement`, called by `read_drive` inside `_opening_drive_intents` each in-window cycle the move clears the threshold | the chip (`/api/opening_drive` `why`; `DriveReading.chart` for python readers); the shadow line `webull_drive_shadow` | recomputed every cycle from the book |
| a **veto / unreadable in `veto` mode** | `result.errors` -> `Application._record_refusals` -> `rejection` table (rule code `NO_CANDIDATE`, detail begins `opening drive ... chart gate`) | `/api/refusals` `recent[].detail` | the ledger row |
| **any verdict in `record` mode** (pass, would-have-vetoed, unreadable) | the same `chart_agreement`; the reading carries it, `_log_chart_verdict` writes one INFO line (`chart_gate: mode=record state=... fires=...`) per read, **including a blocked re-fire**; a fire's order carries it | the chip (`why`: "chart gate (record only, not enforced) would have vetoed ... the drive goes ahead"), the log, and below | every cycle; the order and the row on disk |
| a verdict on an **order** (any mode) | `meta.drive.chart` (with `mode` and `enforced`); `OpeningDriveLog.record(chart=)` | `/api/trades` `why_bought.drive.chart`; `opening_drive.json` row | ledger + the drive log row |
| a record-mode read the drive then **did not act on** (no contract, budget, risk) | the refusal line is built from `reading.why`, which carries the chart sentence | `/api/refusals` | the ledger row |
| the boot line | `_report_chart_gate` (INFO, one line: `chart gate RECORD/VETO/OFF`, value and SOURCE of the ten numbers, a prod pin said as a pin) | the log | every boot |
| the effective mode | `chart_gate_mode(config)` (the one reader of the switch and the mode) | the Switches page's `chart_gate_enabled` row (`detail`), the boot line | every request / boot |

Proven end to end by `test_the_veto_reached_the_refusal_writer_the_chip_and_the_ledger` and
`test_the_pass_was_recorded_with_the_order_and_survived_the_fill` (TestClient over the real
proposer, the ledger write and `/api/opening_drive`, `/api/refusals`).

### Grading a vetoed entry later (not built; how it would be)

**In `record` mode (paper's default since 14 Oct 2026) a would-have-vetoed fire is an ORDER**, so
the grading is the plain one: split the real entries by `meta.drive.chart.state` (`pass` /
`veto` / `unreadable`), same sessions, same fills, same ledger -- no option book needed. It needs
30 independent windows before it means anything. In `veto` mode:
each veto is a `rejection` row: `as_of` is the cycle clock, the detail carries the direction, the
bar source and every number. To grade: take `as_of` and the direction, run the drive's own
`select_contract` on the option book recorded at that clock (`storage/option_book`,
`research/option_book_replay`), follow the picked contract's recorded bid path under the exit
ladder, and set it beside the passes (same `meta.drive.chart` fields, same dates). Vetoes repeat
each cycle the move stays cleared: de-duplicate by (date, direction) before counting.

## 4. Replay on the real entries (in-sample; below the 30-window floor; a description, not a finding)

`tests/chart_gate_replay.py` (the gate's own `chart_agreement`, the book's own aggregator) and
`tests/chart_gate_fires.py`. Inputs: a COPY of the ledger (54 Webull round trips: 50 opening-drive
+ 4 signal-desk mean-reversion; 55 with one simulator trip: **net -$545.09, 11 winners = 20%**)
and per-session minute closes cached by an earlier read-only study. Nothing was fetched.

**Tier U2, recorded Webull 1-minute closes** (the only recorded tier; the bar book began 28 Sep,
and 28 Sep holds 30 bars): 11 of 54 entries are readable (the 200-bar floor needs ~2.6 sessions of
history, reached on 1 Oct at ~11:00). All 11 are drive entries.

| verdict | n | net $ | mean $ | wins |
|---|---|---|---|---|
| pass | 5 | -195.60 | -39.12 | 0 |
| veto | 6 | -163.72 | -27.29 | 0 |
| unreadable | 43 | -120.69 | -2.81 | 11 |

(unreadable: 36 with no recorded bars before 28 Sep, 7 with fewer than 200 closed bars.)

**Tier U1, put-call-parity-derived underlying** (NOT recorded bars; covers all 54; labelled and
never pooled with U2): 53 of 54 readable.

| verdict | all 54 n / net $ | drive only (50) n / net $ / mean / wins |
|---|---|---|
| pass | 14 / -399.56 | 14 / -399.56 / -28.54 / 1 |
| veto | 39 / -41.37 | 35 / -270.04 / -7.72 / 7 |
| unreadable | 1 / -39.08 | 1 / -39.08 / -39.08 / 0 |

Failing terms among the 35 drive vetoes: (a) 32, (b) 12, (c) 4. **The gate refused 70% of the
readable drive entries.** In this sample the passed set did worse than the vetoed set; with n=14
against 35 on one derived tier, 14 sessions and no out-of-sample, that is a description, not a
finding, and it is the opposite of what the gate's hypothesis predicts.

**Re-fires after a fade** (`--fades`: each drive entry classified against the entry before it on
the same decision date, by the move the drive recorded in `meta.drive.move`): 50 drive entries on
14 decision dates, 36 re-fires.

| class | n | net $ | mean $ | wins |
|---|---|---|---|---|
| same side, **faded** (refused by the one-sided rule) | 15 | -97.76 | -6.52 | 4 |
| same side, extended >= 0.30% | 16 | -235.84 | -14.74 | 2 |
| reversal | 5 | -112.52 | -22.50 | 0 |
| first of its date | 14 | -262.56 | -18.75 | 2 |

Fifteen of the 50 actual drive entries were same-direction re-fires after a fade, netting
-$97.76. Per trade they lost **less** than the extensions did in this sample (n=15 vs 16): the
one-sided rule is the operator's and the coordinator's reasoning about momentum draining, not
something this record supports or refutes.

**Drive proposals per session** (`--fires`, 14 sessions with an official open on record, tier U1;
the real `read_drive` and `OpeningDriveLog`, a cycle a minute from 09:31:10; the contract search,
risk rules, cost gate and cash are NOT modelled, so these are ceilings on what the DRIVE would
have proposed, not on what would have filled):

| rule set | proposals (14 sessions) | per session |
|---|---|---|
| actual fills in the ledger | 50 | 3.6 |
| base (9e5245d: no gate, symmetric, 30 min, 0.30%) | 91 | 6.5 |
| one-sided rule only | 55 | 3.9 |
| gate only (standing 30 min, 0.30%) | 45 | 3.2 |
| **relaxed numbers alone** (10 min, 0.15%, no gate) | 197 | **14.1** (+7.6) |
| **shipped paper configuration** (gate + one-sided + 10 min / 0.15% on a pass) | 52 | **3.7** |

On the **recorded Webull tier** (U2; 7 sessions, of which 28 Sep holds 30 bars and 29 Sep and the
morning of 1 Oct lack the 200 bars the gate needs, so those sessions are read as unreadable):
actual fills 24, base 34 (4.9 a session), one-sided only 24, gate only 15, relaxed numbers alone
81 (11.6 a session; the gate would veto 42, could not read 23, pass 16), **shipped 18 (2.6 a
session)**. The same direction as the derived tier, on fewer and shorter sessions.

Of the 197 proposals the relaxed numbers alone would allow, the chart gate would have vetoed
**131**, could not read 15 (the first session, one session of history) and passed 51: 9.4 vetoed
per session. The 15-a-day cap binds on 11 of the 14 sessions under the relaxed numbers alone.

**Said plainly.** "More trades" is the operator's explicit request, and the relaxed re-entry keys
are the only place this group adds any. On these sessions the shipped configuration proposes
**fewer** entries than the drive did before (3.7 against 6.5 per session), because the veto and
the one-sided rule remove more than the faster re-entry adds. More fires from the same direction
are allowed on a chart that agrees; each trade's expected value is what the 55-trade record says
it is (net -$545.09, 20% winners). The cap, R7's friction budget and the cost gate are what bound
the downside, and none of them was touched.

## 5. Config keys, bounds, rollback

| key | paper | prod | bounds |
|---|---|---|---|
| `chart_gate_enabled` | True | **False** (pinned) | bool; the master switch: False is `off` in every mode |
| `chart_gate_mode` | **`record`** | **`veto`** (pinned; effective mode `off` through the switch) | `off` / `record` / `veto` |
| `chart_gate_rsi_ceiling` | 75 | (inert, gate off) | 60 - 90 |
| `chart_gate_rsi_floor` | 25 | (inert) | 10 - 40 |
| `chart_gate_ema_period` | 20 | (inert) | 5 - 60 bars |
| `drive_refire_gap_chart_agrees_min` | 10 | 30 | 5 - 60 |
| `drive_refire_min_move_change` | 0.003 | 0.003 | 0.0005 - 0.006 |
| `drive_refire_min_move_change_when_chart_agrees` | 0.0015 | 0.003 | 0.0005 - 0.003 |
| `drive_refire_directional` | True | **False** (pinned) | bool |

Declared once (`config.CHART_GATE_RANGES`) and read by both doors (`config_table.BOUNDS` for a
row, `config.ENV_RANGES` for a `TBOT_*` line); an out-of-range environment value falls back to
the default at ERROR, an out-of-range row is refused. The prod pins (`config.CHART_GATE_PINNED`)
are applied by `enforce_profile` after the environment AND after the settings table, and a real
-money venue's credentials force prod (one test per door each). They live in their own dict
rather than `PROD_PINNED` because `test_the_prod_pins_and_floors_come_from_the_documented_
rollback` holds `PROD_PINNED` to an exact equality and another group is editing the same file;
moving them is a one-line change.

**To the veto, no deploy:** SET the row `chart_gate_mode` veto (or `TBOT_CHART_GATE_MODE=veto`),
then restart. **Rollback, no deploy:** SET (never clear) the rows `chart_gate_enabled` false and/or
`drive_refire_directional` false, then restart. They are rows to keep: the built-in defaults ARE
the paper decision, so a bare `config_sync --apply` would otherwise delete them as drift and
re-seed ON (`standing_rollback_rows` names them). Deployment order: there are no stale rows (the
keys are new); merge, restart.

## 6. Proposed CLAUDE.md paragraph (section 4, for the lead to place; CLAUDE.md is not edited here)

> - **The drive reads the five-minute chart and RECORDS what it says; on paper it refuses
>   nothing, and a fade is not a new signal.** *Operator, 13 Oct 2026, paper account only:* "It
>   has to look into the graphs ... before it makes trade" built a gate that, after the move
>   clears +/-0.30%, read the closed five-minute chart from the SAME Webull book the move was
>   measured on -- MACD(12,26,9) histogram with the move and not shrinking, last close on its side
>   of its 20-bar EMA, RSI(14) under 75 (up) or over 25 (down). **Measured, in-sample and below
>   the 30-window floor (a description, not a finding):** as a veto it proposed 36% fewer
>   entries (derived tier, 6.65 to 4.25 a session) and 51% fewer (recorded Webull tier, 5.89 to
>   2.89), vetoed 70% of the readable entries, refused every unreadable chart, and the entries it
>   would have passed did worse than the ones it would have vetoed. The operator, 13 Oct 2026:
>   "If it is not able to buy, then there's an issue with your thing, right?", "Before it moves,
>   you have to buy." **So `chart_gate_mode` is `off | record | veto` and paper ships `record`:**
>   the verdict is computed and recorded on the reading, the order's meta (`why_bought.drive.
>   chart`), the drive log row, the page and one log line per read, and it NEVER refuses (an
>   unreadable chart included). The one row to the veto is `chart_gate_mode` veto, and
>   `chart_gate_enabled` stays the master switch (False is off in every mode). A re-entry may be
>   faster (10 minutes and a 0.15% extension instead of 30 and 0.30%) only when the chart was read
>   and agrees; that is a speed-up and never a refusal. A re-entry on the side already traded is a
>   new signal only if the move EXTENDED (13 Oct: fired at +1.04%, faded to +0.64%, a second call
>   bought into a falling stock); a reversal across the open stays new. The 15-fire cap, R7, the
>   cost gate and the cool-off are untouched. **No chart indicator has been shown to have an edge
>   here** (60-session ORB t=1.58; reversal exits worse than a hold over 2,014 sessions): this is
>   a decision on the operator's words, built so it can be measured against the entries it did
>   not refuse. A prod profile keeps the mode `veto`, the gate switch OFF, the symmetric rule, 30
>   minutes and 0.30%, whatever a row or a line says (`CHART_GATE_PINNED`); its effective mode is
>   off, as it was. Rollback needs no deploy: SET `chart_gate_enabled` false, `drive_refire_
>   directional` false, or `chart_gate_mode` veto, then restart. Spec and replay:
>   `docs/chart-gate.md`.

## 7. What was not verified

* Whether any of this has an edge: nothing here measures expectancy out of sample.
* The recorded tier covers 11 of 54 entries (the bar book began 28 Sep; the 200-bar floor needs
  ~2.6 sessions); the 53-of-54 coverage is on a derived underlying and is a different source.
* The fires table is the drive's ceiling: the contract search, risk rules, cost gate, cash and
  per-contract friction are not modelled, and the configuration differed across those weeks.
* The entry-arms shadow (`research/entry_arms.py`) replays the pre-gate trigger: it models
  neither the gate nor the relaxed re-fire, so it remains a control for "the drive without the
  chart". Its registry hash is unchanged (the numbers it hashes are unchanged).
* The Switches page lists `chart_gate_enabled` and `drive_refire_directional` automatically (it
  enumerates every boolean default) with the placeholder "no description has been written for
  this switch yet": `web/api.py::_SWITCH_WHAT` was outside this group's file list.
* Live behaviour: nothing here was run against the live feed, the venue or the live bot.
* A declared `drive_refire_min_move_change` no longer follows `opening_drive_move_threshold`: a
  row that moves the threshold alone used to move the re-fire change with it by an accident of
  the reader's fallback. On every shipped configuration the two are 0.003 and nothing differs.
