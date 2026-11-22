# Research brief: the daily review judges a change by money, and leaves a strategy in profit alone

Written Sun 22 Nov 2026, 12:17 ET (clock read with `date` in the same command). Read-only research. No code, setting, row or live file was changed.
Base read: `base_tsla` HEAD `a97625df` (the wave-3 join; the review code is on it). Every `file:line` below is from that head.
Data read: the ledger `~/.trading-bot/tbot.sqlite3` opened with `eod_review.open_readonly` (`mode=ro`, `query_only`), from a
`git archive a97625df` export in the scratchpad (no colon in its path; `tbot.__file__` printed and checked). No `.env`, no network, no
pytest. Nothing was written under `~/.trading-bot`. The change ledger `change_ledger.jsonl` and the folder `rules-daily` do NOT exist
on the live host yet: the review has not run in production. So no old ledger row exists today; the build must still read one.
Labels: M measured, I inferred, O opinion. Under 30 independent observations a figure is "insufficient"; under 10 it is "noisy".

---

## 0. The answer in twelve lines

1. **Build it.** Both parts are small and shadow-only. No bot code changes. No setting changes. No paper (`long_term`) key is touched.
2. **The first verdict stays as it is.** `worked` / `no_effect` answers "did the strategy trade". It is written once. Do not stretch it.
3. **Add a SECOND verdict, written once, when a money window closes.** Words: `money_ok` and `money_lost`. Same ledger event
   (`verdict`), same file, no new event name. Old code ignores the new words (`rule_review.py:393-410`).
4. **A step is "did not work (money)"** when the trades after it lost money AND did no better than before it (the coordinator's
   "against before"). Then the existing 10-session repeat block applies to that key and direction (`rule_review.py:805-820`).
5. **Window: 5 clean sessions after the step went live, or until the next change of the same strategy goes live, whichever is first.**
   One constant (`MONEY_WINDOW_SESSIONS`). Alternatives in section 3.2.
6. **Profit lock:** over its last 10 sessions a strategy in profit (net above zero, at least one independent trade) gets NO step
   after a losing streak (rule 6). One constant puts the same lock on the no-trade loosening (rule 4). Default: off (his approved scope).
7. **The row choice decides the answer (M).** With today's blended counts the drive reads +$9 and the desk +$59 over 10 sessions
   ("in profit": locked). With the rows a money figure must use, the drive reads -$371 and the desk -$332 ("not in profit").
   Three row rules cause it: leave out the desk's opposite-side mirror rows, leave out rows graded by the old window (LEARN-5), and
   never add own and what-if rows (section 7).
8. **So the money figure is a NEW sample function, not `DayPractice.n` and `DayPractice.net`.** Those two stay as they are. They answer
   "did it trade", and tests pin them.
9. **Every money figure says:** basis (own or what-if), "before fees", independent windows, the noise label, and what was left out.
10. **The review never undoes a step.** A `money_lost` step is shown with its rollback line. Undoing it stays his decision.
11. **Not built, said plainly:** a trigger that steps a strategy that traded and lost but has no three-session streak (S6 of the first
    review, carried); any per-trade attribution of a trade to one step; a floor for the lock.
12. **Confident: yes** (section 10). Three questions for him (section 9). Each has a default and is one constant. None blocks the build.

---

## 1. His words and the readings

His words (Eastern time, copied from the session transcript by exact search on 22 Nov 2026; both were typed between turns):

| ET | Words |
|---|---|
| Sun 22 Nov 2026, 11:55:47 | "what do you think it is good and do you take the previous chnages into consifderation aswell so that you understand what chanegs you made previously depeling on it and you can check how market performed if that st=rategy is working or not if working good else if not worked and you already made that change and it didnt work you can try in a diffeent way. and if a rule is working and making money never mess it." |
| Sun 22 Nov 2026, 12:00:48 | "that looks good. if i am good with this you do a research and u will be 100% sure befor eyou make any build right. same with all features?" |

(`docs/BUILD-STATUS.md` line 701 onward gives the first message without a time. The two times above are from the transcript. The
CLAUDE.md quotation test `test_a_quotation_of_his_is_not_in_the_transcript` needs the exact time of each quotation.)

Readings (the coordinator's, said plainly):

| # | Reading | From |
|---|---|---|
| R1 | (a) A change is judged by money too. A change whose trades lose money counts as "did not work". The repeat block applies. A different step is tried. | "if not worked and you already made that change and it didnt work you can try in a diffeent way" |
| R2 | (b) A shadow strategy in profit over its last 10 sessions is not stepped, even after three losing traded sessions. It amends rule 6 of `docs/rules-daily/README.md` (his 21 Nov 19:44:20 ET words "update the parameters and rerun it again. Not stopping it."). | "if a rule is working and making money never mess it" |
| R3 | Shadow only. Daily tuning has no sample floor (CLAUDE.md SHADOW-DAILY-TUNING). Every money figure carries the noise label, says before/after fees, and says own or what-if. | his 18 Nov words; his 21 Nov 19:23:24 words |
| R4 | "Research first, 100% sure before a build" means: this brief ends with a clear yes or no. | 12:00:48 |

---

## 2. How it works today (M, with file and line)

### 2.1 The ledger

| Fact | Evidence |
|---|---|
| File `<data_dir>/change_ledger.jsonl`. Append-only JSON lines. A `change` line and `event` lines. | `change_ledger_door.py:1-30`, `:151-201` |
| Events: `planned, written, live, not_live, abandoned, verdict, reversed, note`. A line with another name is a bad line. | `change_ledger_door.py:44`, `:172` |
| State events move a change's state. `verdict` and `note` only annotate it. | `change_ledger_door.py:45`; writer `change_ledger.py:42-48` (no order rule for `verdict`) |
| The writer allows any number of `verdict` events for one change. "Written once" is NOT enforced by the writer. | `change_ledger.py:123-136` |
| "Written once" is kept in two places: the READ takes the FIRST terminal verdict, and the SCRIPT does not append a second. | `rule_review.py:393-410` (`_stored_terminal`); `daily_rule_review.py:272-284` |
| A verdict event carries `verdict, note, n_before, n_after, session`. | `daily_rule_review.py:281-283` |

### 2.2 The verdict words

| Word | Meaning today | Terminal | Block |
|---|---|---|---|
| `worked` | loosening: the strategy traded on its first full session after live. Tightening: net per trade after is not below before. | yes | no |
| `no_effect` | loosening: still no practice trade on that session ("did not work"). | yes | yes |
| `worse` | tightening: net per independent trade after is below before. | yes | yes |
| `wrong_way` | the move opposes its stated intent. | yes | yes |
| `reversed` | he rolled it back by hand. | yes | yes |
| `pending`, `insufficient` | not judged yet. `insufficient` = tightening with no trade on one side. | no | the key is held (`_unjudged_keys`) |
| `expired`, `not_live`, `operator`, `auto` | not judged; never a block; never written. | no | no |

Evidence: `rule_review.py:325-343` (the sets), `:413-497` (`judge_changes`: stored verdict first at `:456`; `expired` at `:465-470`;
first clean session at `:471-476`; loosening at `:479-488`; tightening at `:489-496`).

Facts a builder must know:
- The loosening verdict reads ONE question: did `DayPractice.traded` hold on the first clean session (`:479-487`). It has no money in it.
- The tightening verdict IS money: `net_a < net_b` per independent trade (`:493`). It is written at the first run where both sides have a
  trade. After one session `n_after` can be 1. Its note has the noise label (`:494`) but says neither "own or what-if" nor "before fees".
- The sums use `DayPractice.n` and `.net` (`:289-294`). They take own rows if the day has any, else what-if rows (drive and desk only).
  So a window can add own days and what-if days into one net. They also include the desk's mirror rows and the drive's experiment arms.

### 2.3 The 10-session repeat block

`_failed_in_window` (`rule_review.py:805-820`) builds the set of `(key, intent)` pairs with a verdict in `FAILED`. It counts a verdict only if
its `session` (or the day of the step) is inside the 10-session look-back (`tried < first -> skip`). `_why_not_this_key` skips a key when
`(key, direction)` is in that set (`:849-850`). A key with a live step not judged yet is skipped in BOTH directions (`:847-848`).
Both `choose_step` (looser) and `choose_tighten` (tighter) call it (`:741`, `:909-933`).

### 2.4 How rule 6 fires today

`decide` (`rule_review.py:936-960`): if the day traded, `losing_streak` (`:873-882`) takes the last three TRADED sessions of the window
and needs each net under zero. If the streak ends today (`streak[-1] == ctx.day`, `:954`) it calls `choose_tighten`. The key follows the
side that lost (`worst_group`, `:885-906`; `TIGHTEN_KEYS`, `:862-870`). A no-trade day only loosens (`:951-952`). Today there is no look at
profit anywhere. The script calls `decide` at `daily_rule_review.py:298-300`.

### 2.5 What a "practice trade" is

`DayPractice` (`rule_review.py:260-294`) and `window_practice` (`:297-322`): own = risk-allowed graded rows of the strategy's exact tags;
what-if = counterfactual or risk-refused graded rows; for the drive and the desk a what-if row counts as the practice trade
(`WHAT_IF_COUNTS_FOR`, `:95`); for `macd_rsi` it does not. The desk's what-if rows are its ten `<tag>_below_bar` signals, plain and
`_inverted` (`storage/shadow.py:203-216`). Counts are independent windows: `independent_rows` keeps non-overlapping hold windows
(`learning/shadow.py:1829-1869`). The window reads across parameter versions (no `after_bump` cut: `window_practice` calls
`eod_review.strategy_samples(..., None)`).

### 2.6 What a shadow dollar is

`pnl_dollars = (exit bid - entry) * 100 * quantity` (`learning/shadow.py:1700-1701`). Entry is the intent's limit price (`:281`, `:671`).
The exit is the book's bid near the due time. There is NO fee term in the row. So the spread is inside, and the fee is not. Every
shadow and what-if net is "before fees" (`eod_review.py:1316-1320`, `:2765-2768`). There is no "after fees" figure for a modelled row.
The what-if grades are provisional: 14.2% of the 19 Nov grades flip on the next fresh bid (`rule_review_record.py:25-30`, from `LESSONS.md`).

---

## 3. The definitions to build (recommended, with alternatives)

### 3.1 The money sample: which rows count (new function; do not reuse `DayPractice.n`)

**Recommended.** A new per-day record `DayMoney` on a new optional field `DayPractice.money` (default `None` = "not computed"). It is built
in `window_practice` from the same rows, with these rules:

| Rule | Why (evidence) |
|---|---|
| Only graded rows (`eod_review.is_graded`) outside degraded windows (`eod_review.drop_degraded`). | CLAUDE.md section 5: degraded periods are excluded. |
| **Own** = rows of the strategy's exact tags with `risk_allowed`. | As `DayPractice.own_*`. |
| **What-if, drive:** its confidence-refused and risk-refused rows. **Leave out** `ARM_SIGNALS` and `RICH_LIFTED_SIGNAL` by name. | They are cost-gate-lifted experiments, not the drive's rule (`storage/shadow.py:197-201`). Rich-lifted rows ended 22 Oct and arm rows ended 29 Oct (M); they are no longer written, so today's numbers do not change. |
| **What-if, desk:** the PLAIN `<tag>_below_bar` rows only. The `_inverted_below_bar` rows are a MIRROR: reported apart as `mirror_n` and `mirror_net`, never counted. | The mirror is the opposite bet (`signal_desk.py:269`). `strategy_group_of` does not know it (`tier_promotion.py:162-171`). A blended net depends on which of a call and its opposite the sweep keeps. M: 20 Nov blended +$205, plain -$162, mirror +$547. |
| **What-if, `macd_rsi`:** none. A what-if row is not its trade. | The review's own rule (`rule_review.py:95`, README rule 4). |
| **Leave out** rows with `PredictionRow.graded_before_hold_ended`. Count them in `old_window_rows` and say so. | LEARN-5 break: the grading window changed at the 22 Nov restart; CLAUDE.md says to filter on this flag (`storage/shadow.py:285-297`). M: 11 of the 30 independent drive windows of 10-20 Nov carry it. |
| **Window basis:** own if the window has any own independent trade, else what-if (drive, desk), else none. **Never add own and what-if.** The "before" side uses the basis chosen for the "after" side. | Unknown is not zero; tiers are never blended (CLAUDE.md section 5). |

**Alternative B: reuse `DayPractice.n` and `.net`.** Smallest change. It blends own and what-if day by day, counts the mirror, the arms and
the old-window rows. Rejected: on the real data it flips the sign of both strategies (section 7).
**Alternative C: count the mirror and label it.** Rejected: a call and its mirror lose or win together in opposite directions, so the sum is
arbitrary.
**`traded` is NOT changed.** `DayPractice.traded` still counts the mirror and the arms for the first verdict. That is an old known limit
(section 8, risk 9). Changing it would break `test_a_desk_what_if_row_was_not_counted_as_its_practice_trade` and a README rule.

### 3.2 "The trades after a change", and the window

A money verdict exists only for a **loosening step of kind `setting` whose first verdict is `worked`** (it traded). For `no_effect`,
`pending`, `expired`, `wrong_way`, `reversed`, and every `retro`, `hand`, `auto` row, there is no money verdict (no trade followed, or the
change is not the review's).

Let `first` = the first clean session after `live` (the `session` of the `worked` verdict). The window is the clean sessions `d` with
`first <= d <= judged_through` and `d` before the first session of the **next change of the same strategy that is in force**.

| Item | Definition |
|---|---|
| Length | `MONEY_WINDOW_SESSIONS = 5` clean sessions. |
| Closes | when 5 clean sessions have passed, OR when the next change of the same strategy is in force on a session at or before `judged_through`. |
| Next change in force | another ledger row of the same strategy: kind `setting` with `live_at`; kinds `retro`, `hand`, `auto` with `written_at`. Take the first session at or after that time (`_first_session_after`). A `hand` row's time is the time the review FOUND it (an upper bound; said in the note). |
| Clean session | not in `degraded_days`. A degraded session is skipped and not counted toward the 5. It is listed in the note. |
| Not closed yet | `pending`. Nothing is written. |
| Closed, no trade on the money basis | `insufficient`. Nothing is written. It holds no key. |
| `first` older than the look-back (`first < sessions[0]`) | `expired`. Nothing is written. No block. |

**Why 5.** (I) The drive makes about 2 independent windows a day, the desk about 6, `macd_rsi` about 0.3 (M, section 7). Five sessions
give about 10, 30 and 1.5 trades. One session gives 2, 6 and 0 and cannot show a sign. (II) A block lasts 10 sessions from the verdict
(`rule_review.py:816`). A 5-session window still leaves 5 sessions of block inside the look-back. (III) A longer window raises the chance
that another step lands inside it. The "next change closes the window" rule handles that.
**Alternative 1 session:** same moment as the first verdict, no new state, but a coin flip. **Alternative 10 sessions or "until the next
change" only:** a clearer sign, but the block would start only after the look-back is nearly spent, and a strategy that is stepped every
no-trade day gets windows of one session anyway.

**"Before".** The clean sessions of the 10-session look-back that are before `first`, on the same basis as "after". It can be empty
(a strategy is loosened because it did not trade). It is read across parameter versions, so it may include earlier steps. This is the
same limit as the tightening verdict.

### 3.3 "Loses money"

```
after  = money sample of the window      (n_a, wins_a, net_a)
before = money sample before `first`     (n_b, wins_b, net_b), same basis
money_lost  if  n_a >= 1  and  net_a < 0  and  ( n_b == 0  or  net_a / n_a < net_b / n_b )
money_ok    otherwise (n_a >= 1)
insufficient   if n_a == 0 on the money basis
```

| Case | Result | Reason |
|---|---|---|
| after +$20, before -$50 | `money_ok` | it made money |
| after -$10 (n=4), before +$30 (n=6) | `money_lost` | lost money and did worse than before |
| after -$10 per trade, before -$40 per trade | `money_ok` | lost money, but less than before; the step did not cause the loss |
| after -$10, no trade before | `money_lost` | nothing to compare; the loss alone decides |
| after exactly $0.00 | `money_ok` | not a loss |

**Alternative (i), any loss counts:** punishes a step for losses that were there before it. **Alternative (ii), only "worse than before":**
a step that leaves a strategy losing is called fine; it also ignores the case with no "before". The coordinator's words say "(against
before)". The recommended rule is the narrowest that meets both his sentences.

### 3.3a The tightening verdict

Keep its rule (`net_a < net_b` per trade) and its timing. Change two things only: compute `n` and `net` with the SAME money sample
(`window_money`), so the review has one definition of "money"; and put the same words in its note (basis, "before fees", noise label,
what was left out). No old row is re-judged (a stored verdict stands). No existing test computes a tightening verdict through
`judge_changes` (grep, M), so no test pins the old numbers. **Known limit, not changed:** it is written the first time both sides have a
trade, so `n_after` can be 1.

### 3.4 "In profit over its last 10 sessions", and the lock

| Item | Definition |
|---|---|
| Sessions | the 10 sessions of the look-back, ending at the run's day, today included (`ctx.window`). |
| Skipped | sessions in `degraded_days`. They are named. |
| Sample | the money sample of section 3.1 over those sessions: one basis, independent windows, `n`, `wins`, `net`. |
| In profit | `n >= 1` and `net > 0`. Strict. No floor, no margin (`PROFIT_LOCK_MIN_TRADES = 1`). |
| Effect (default) | `decide` returns `NoStep` instead of calling `choose_tighten`. The reason names the streak AND the profit, so the losses stay a report line (rule 6 keeps its first half). |
| Effect (constant `PROFIT_LOCK_COVERS_LOOSEN`, default `False`) | if `True`, the same lock also stops the no-trade loosening (rule 4). |
| Order | after the existing refusals (act mode, `_enabled` false, degraded day), before `choose_step` and `choose_tighten`. |
| Unknown | if the money sample is not available (`money` is `None` on every day), there is NO lock. Unknown is not "in profit". The day file says "money not computed". |

**Why strict and no floor.** His 18 Nov words remove the floor for tuning. A floor on the lock would make it apply LESS, which is the
opposite of his 22 Nov words. The noise label tells him how thin the figure is. **Alternative: a margin or a floor of 3 trades.** It
needs his word on the number. It would stop a +$9 figure from locking a strategy. Not built.

**Why the default is tighten only (question 1).** "(b) ... is NOT stepped, even after three losing traded sessions" amends rule 6. Rule 4
("no trade -> loosen") is a different rule. `macd_rsi` has 1 own trade in 10 sessions. One lucky winner would lock its loosening and
leave it at one trade in 10 sessions, which is the problem rule 4 exists to cure. He should decide.

**The lock and a `money_lost` step.** They do not conflict. `money_lost` records "this step did not work" and blocks that key and
direction for 10 sessions. The lock stops steps while the strategy is in profit. Both show in the day file. The review does not undo the
step.

### 3.5 Labels, fees, degraded

Every money figure is written by one function and has this shape:

`what-if windows (modelled, plain rows only): n=17 independent, 5 wins, net -$371.00 before fees (-$21.82 a trade), 10 sessions, still
noisy; 4 window(s) graded by the old rule left out; 1 degraded session skipped; mirror rows not counted: n=4, net +$547.00`

Rules: basis word (`own shadow` or `what-if (modelled)`); "before fees" always (no row has a fee; the text says so once per file);
`eod_review.noise_label(n)` (`eod_review.py:1305-1313`; for a two-sided figure use the smaller n, as `rule_review.py:494` does); the
rows left out and why. No figure is rounded into a verdict word without its n.

---

## 4. "A verdict is written once": the design

**Two verdicts, two moments, one rule.**

| | First verdict | Money verdict |
|---|---|---|
| Question | did it trade? | did the trades after it lose money? |
| Written | first run after its first full session | first run after its window closes |
| Words | `worked`, `no_effect`, `worse`, ... | `money_ok`, `money_lost` |
| Ledger line | `verdict` event, `detail.verdict` in `TERMINAL` | `verdict` event, `detail.verdict` in `MONEY_TERMINAL = {money_ok, money_lost}`, `detail.basis = "money"` |
| Read once | `_stored_terminal` (first wins) | new `_stored_money` (first wins) |
| Script check | `have_words & TERMINAL` | `have_words & MONEY_TERMINAL` |

Detail of a money event (all keys additive): `verdict, basis ("money"), note, session (the LAST session of the window), window
[first, last], n_before, n_after, net_before, net_after, trade_basis ("own" | "what-if"), fees ("before fees"), noise, old_window_rows,
mirror_n, mirror_net, skipped_degraded`.

Why this keeps the property honest:
1. The first verdict is never rewritten. No wording changes under it.
2. The money verdict is written only when its window is closed, from data that no later run can change (past sessions are final; the day-final
   test in `day_finality` already holds for the run's day).
3. The ledger stays append-only. No new event name: the door counts an unknown event name as a bad line (`change_ledger_door.py:172`), and
   the live bot's `config_sync` reads this file. A new `verdict` word is safe: the old reader skips a word not in `TERMINAL`.
4. A run for an older `--date` computes the same window as of that date (point-in-time). A money verdict, once written, stands.

**How old rows are read.**

| Old row | Money state |
|---|---|
| `worked` verdict stored, no money event, `first` inside the look-back | derived each run (`pending` until the window closes, then written once) |
| `worked` stored, `first` before the look-back | `expired`: not judged, no block |
| `no_effect`, `worse`, `wrong_way`, `reversed`, `expired`, any `retro/hand/auto` row | no money verdict (not applicable) |
| any row with no money event | **never read as `money_ok`** |

A step with a `pending` money window holds only its own `(key, looser)` pair: another LOOSER step on that key waits ("the money of its
earlier step is not judged yet"). It does **not** hold the tighter direction. Reason: rule 6 must be able to tighten the key a step just
loosened. If a pending window held the key in both directions, the corrective step would be blocked for up to 5 sessions, and rule 6 fires
only on the day the streak is completed or extended (`rule_review.py:954`). The existing `_unjudged_keys` hold (both directions) is left
as it is for the old `pending`/`insufficient` words.

---

## 5. Upstream and downstream (CLAUDE.md "Working practice")

### 5.1 Writers of every input, and their cycle

| Input | Writer | Cycle |
|---|---|---|
| own rows (`macd_rsi`, drive, desk) | `record_forward_cycle`, called from `Application._record_shadow_loop` (`app.py:5348`, call at `:5383`) | every cycle, after the tick |
| drive what-if (confidence refused) | `record_confidence_refusal` (`app.py:5447`) | same |
| desk what-if (plain and mirror) | `record_desk_shadow` (`app.py:5470`) | same; only while `signal_desk_shadow_bar_enabled` |
| the grade (`pnl_dollars`) | `resolve_due` (`app.py:5508`; `learning/shadow.py:1576`) | the shadow resolution step, after publish |
| degraded windows, capability events, `process start` rows | the bot's ledger writers | every cycle / every boot |
| the ledger rows (`change`, state events) | `daily_rule_review.py` (change row), `apply_shadow_step.py` (state events) | when he says "run the checks" |

### 5.2 Readers of the verdicts and the ledger (grep, M: every file that names the ledger or the review)

| Reader | What it reads | Effect of this build |
|---|---|---|
| `rule_review.judge_changes`, `_failed_in_window`, `_unjudged_keys`, `choose_*`, `decide` | verdict words, ledger rows | extended (section 6) |
| `rule_review_record.render_markdown` (section 2 table, section 3), `record_json` | `rec.verdicts` | add a money column and a money section |
| `scripts/daily_rule_review.py` (`run_day`, `_week_lines`) | writes verdicts; prints them in the week lines | write the money verdict once; print it |
| `change_ledger_door.acknowledged_rows` -> `config_sync` (the live bot, `config_sync.py:273-300`) | state events and kind only, never a verdict | none. A new `verdict` word does not touch it. |
| `scripts/apply_shadow_step.py` | row state, key, value | none |
| the dashboard | nothing (no route reads the ledger or `rules-daily`; grep of `src/tbot/web`, M) | none |
| `scripts/eod_review.py` | NOT the ledger. It has its own `hypothesis_lines` (`eod_review.py:1698`) with an older rule: tighten after ANY losing traded day (`:1674`). It cannot see the 10 sessions (`DaySample.recent` holds 3 nets). | **not changed.** The daily review is the decider (README procedure). Say so in one line of the day file. See risk 10. |
| tests | see section 6 | |

### 5.3 Restart and venue

- The review is a script. It holds nothing in memory across runs. Both verdicts are derived from the ledger file and the shadow record on
  every run. A bot restart (the 06:00 one) changes only when a step is `live` (the first `process start` after the write), which the
  review already reads (`rule_review.py:1017-1036`).
- A step is judged from the first session whose open is at or after `live`. A mid-session restart never starts a window in that session.
- Venue: shadow rows are not tied to a venue. The review has no profile check (it only writes the data folder). The applier refuses prod.
  This build adds no order site and no setting write. Not locked to paper in code, said plainly.
- The money verdict needs the review to run within 10 sessions of the step. If he does not run it, the window `expires` and nothing is written.

---

## 6. Files and tests

### 6.1 Files to change (no bot module; none is in the order path)

| File | Change |
|---|---|
| `src/tbot/research/rule_review.py` | `DayMoney`, field `DayPractice.money`; `window_practice` fills it; `window_money`, `profit_lock`; `MONEY_TERMINAL`, `MONEY_FAILED`, `MONEY_WINDOW_SESSIONS`, `PROFIT_LOCK_COVERS_LOOSEN`; `MoneyVerdict`, `judge_money`, `_stored_money`; `_failed_in_window` also reads money (`ctx.money`); `_why_not_this_key` holds the `(key, looser)` pair of a pending money window; `StepContext` gets optional `money` and `degraded_days`; `decide` applies the lock; the tightening branch of `judge_changes` uses `window_money` and the new note. |
| `src/tbot/research/rule_review_record.py` | money rows (section "1b"), a money cell in the section 2 table with the rollback line for `money_lost`, the lock line in section 3, JSON keys (additive), `NOT_CLAIMED` text. `StrategyDay` and `DayRecord` get optional fields. |
| `scripts/daily_rule_review.py` | build `degraded_days` and pass it; after the trade verdicts call `judge_money`; append each new terminal money verdict once (check `have_words & MONEY_TERMINAL`); pass `money` and `degraded_days` into `StepContext`; print money in `_week_lines`. |
| `docs/rules-daily/README.md` | rule 4 "Verdicts" bullet (line 81), rule 6 (line 91, keep "Not stopping it"), the "How the code reads it" list. |
| `CLAUDE.md` | one new entry (section 5, after the W3-REVIEW entry) and a dated "Amended 22 Nov 2026" pointer inside the W3-REVIEW entry. His two messages with the times of section 1. Rollback order. No promise of profit. |
| `.claude/skills/daily-review/SKILL.md` | git-ignored; the coordinator copies it. Step 4 gets the lock and the money verdict. |
| optional new leaf module `src/tbot/research/review_money.py` | allowed ONLY if it imports `eod_review` and not `rule_review`, and adds NO word of the reader-guard needle (see 6.3). Simplest is to keep everything in `rule_review.py`. |

Not changed: `eod_review.py` (its `_line_for`), `change_ledger_door.py`, `change_ledger.py` (no new event name), `config_sync.py`,
`apply_shadow_step.py`, any bot module, any setting, `tests/conftest.py`.

### 6.2 New tests (names after the mistake)

`tests/test_daily_review_money_verdict.py`
- `test_a_change_that_lost_money_was_called_worked` (loosening `worked` on day 1; losses over the window -> `money_lost`; the key and direction are blocked; `choose_step` picks another key)
- `test_a_change_that_lost_less_than_before_was_called_failed`
- `test_a_loss_with_no_sample_before_was_judged_against_nothing`
- `test_a_money_window_was_judged_before_it_closed` (`pending`; nothing written)
- `test_a_money_window_ran_past_the_next_change_of_the_same_strategy`
- `test_a_degraded_session_counted_in_the_money_window`
- `test_a_money_window_older_than_the_look_back_was_judged` (`expired`, no block)
- `test_an_old_ledger_row_with_no_money_event_was_read_as_money_ok`
- `test_a_pending_money_window_blocked_the_step_that_corrects_it` (the tighter direction stays free)
- `test_a_tightening_verdict_blended_own_and_what_if_rows`

`tests/test_daily_review_money_sample.py`
- `test_the_desks_mirror_rows_made_the_desk_look_profitable`
- `test_a_row_graded_by_the_old_window_counted_in_a_money_sum` (LEARN-5)
- `test_an_experiment_arm_counted_as_the_drives_trade`
- `test_own_and_what_if_rows_were_added_into_one_net`
- `test_a_what_if_row_counted_as_a_macd_rsi_trade`
- `test_a_money_figure_said_nothing_about_fees_or_its_basis` (the text has "before fees", the basis, the noise label, what was left out)

`tests/test_daily_review_profit_lock.py`
- `test_a_strategy_in_profit_was_stepped_after_three_losing_days` (twin of `test_three_losing_days_switched_the_strategy_off_instead_of_a_step`)
- `test_a_strategy_not_in_profit_was_locked` (net 0.00 and net below 0 are not in profit)
- `test_the_lock_counted_a_degraded_session`
- `test_the_lock_read_an_unknown_money_sample_as_profit` (no data -> no lock)
- `test_a_no_trade_day_was_locked_while_the_constant_was_off` (default: a no-trade day in profit still loosens) and the same test with the constant on
- `test_the_lock_hid_the_losing_streak` (the day file still names the streak)

`tests/test_daily_review_money_script.py` (end to end, in the style of `test_daily_review_fix_round_script.py`)
- `test_a_money_verdict_was_written_twice` (two later runs, one `money_*` event)
- `test_a_money_verdict_rewrote_the_first_verdict` (the `worked` event is unchanged; both events exist)
- `test_the_day_file_hid_the_profit_lock` and `test_the_day_json_lost_its_money_keys`
- `test_an_older_code_reader_failed_on_a_money_event` (the old `_stored_terminal` logic skips the word)

`tests/test_daily_review_money_claude_md_entry.py`: quotations found in the transcript at 11:55:47 and 12:00:48 ET; every constant and function the entry names exists; no promise of profit; the rollback order applies on a clean copy.

### 6.3 Existing tests: what must change and why

| Test | Change | Reason |
|---|---|---|
| `tests/test_rule_review_cannot_reach_the_live_desk.py` (`NEW`, `REVIEW`) | add the new module only if one is made | the import guard lists modules by name |
| `tests/test_learn_rich_shadow.py` `KNOWN_READERS` (`:758-842`) | **none if no new file names the table.** The guard scans text for `shadow_prediction`, `load_shadow_predictions`, `resolve_due(`, ... (`:847-856`). A new module or docstring that writes those words fails the build until it is listed. Optional: add one sentence to the `scripts/daily_rule_review.py` description (the money sample leaves out arms, the mirror and old-window rows). | the reader guard |
| `tests/test_daily_review_readme_names_real_commands.py` | none; keep the words it reads ("Not stopping it", "never reverses", "no lever", ...) | README edits must not drop them |
| `tests/test_daily_rule_review_rules.py` (`test_three_losing_days_...`), `tests/test_daily_review_fix_round*.py`, `tests/test_daily_rule_review_script.py` | **none.** They build `DayPractice` and `StepContext` without the new optional fields. The lock then has no money sample and does not fire; `judge_changes` returns the same first verdicts; the day JSON only gains keys. | additive design |
| `tests/test_night_21_nov_claude_md_entries.py` | none, but the new CLAUDE.md entry must pass its generic scans (files exist, no promise of profit) | project rule |

So **no existing test needs a changed assertion** if the build is additive as designed. A builder who makes `DayPractice.n` or `traded` money-aware
WILL break `test_a_desk_what_if_row_was_not_counted_as_its_practice_trade` and the verdict tests. That is the sign of the wrong design.

---

## 7. Real data check (M, read-only; one regime; modelled rows)

Window: the 10 sessions 9 to 20 Nov 2026, through the review's own `window_practice` and `eod_review` helpers. 1,845 rows in the record.

| Strategy | What the review sees today (n, net) | What the money sample sees | Note |
|---|---|---|---|
| `opening_drive` | what-if, 21 independent windows, 8 wins, net **+$9.00** | leaving out 4 windows graded by the old rule: 17 windows, 5 wins, net **-$371.00** | the 4 windows carry +$380. 11 of 30 drive windows of 10 to 20 Nov carry the flag. |
| `signal_desk` | what-if, blended, 12 windows, 3 wins, net **+$59.00** (19 Nov -$146, 20 Nov +$205) | plain rows only: 12 windows, 1 win, net **-$332.00**; mirror rows apart: 19 Nov -$73 (4), 20 Nov +$547 (4) | 20 Nov blended +$205 is the mirror. |
| `macd_rsi` | own: 1 trade, -$15 (20 Nov). A what-if row of 18 Nov (-$5) is not its trade. | same | 3 graded rows ever: +$21 (28 Oct), -$5 (18 Nov what-if), -$15 (20 Nov) |

Independent windows a session (what-if): drive 0,0,4,2,0,0,1,5,6,3; desk 0 until 19 Nov, then 6 and 6; `macd_rsi` 0 to 1. Only the confidence-refused
signal was written for the drive in these sessions; arms and rich-lifted rows ended 22 and 29 Oct.

What this says: with the blended counts the lock would freeze BOTH strategies on noise. With the money sample it freezes neither. The
three row rules are not a detail. They decide the result.

---

## 8. Risks, said plainly

1. **Tiny samples.** The drive gives about 10 windows in 5 sessions, the desk about 30, `macd_rsi` about 1.5. A `money_lost` on n=1 is possible. His decision removes the floor; the noise label says "noisy". The cost of a wrong `money_lost` is small: one key and one direction wait 10 sessions and another key is stepped.
2. **Modelled rows.** What-if dollars have no fee. 14.2% of the 19 Nov grades flip on a fresh bid. A money verdict written once keeps the first grade.
3. **No attribution.** The rows do not say which setting let a trade through. The after-window is the strategy's whole record after the step, which holds earlier steps' effects. A `money_lost` is a hypothesis, not a finding.
4. **A strategy that never trades.** The money lens does nothing for it. Only the first verdict applies.
5. **A profitable strategy with a bad rule stays untouched** while the 10-session net is above zero. A +$9 margin freezes tuning on a probably-zero edge. The lock lapses when the net is zero or below.
6. **The first weeks mix two grading windows.** Every "before" window of the first 10 sessions holds old-window rows. They are left out; the "before" sample shrinks (n=0 is common). Then only the absolute test applies.
7. **A step judged `money_lost` is not undone.** The strategy may keep losing under it. The day file shows the rollback line. He decides.
8. **The review may not be run.** Over 10 sessions without a run, windows expire and no verdict is written. That is "unknown", never "ok".
9. **The first verdict still counts the mirror and the arms** (`DayPractice.traded`). A loosening can be `worked` by a mirror-only day. Its money verdict then says `insufficient` (no plain trade). Not changed here.
10. **The older `scripts/eod_review.py` report** still prints "tighten" after any losing day and does not know the lock. The daily review is the decider. One line in the day file says so. Retiring the older line is a separate decision.
11. **Windows closed by an undated change.** A `hand` row is dated at the time the review found it, not the time he changed the value. A session or two can be put in the wrong window.
12. **Seed rows.** The 10 dated `retro` seeds are never judged. A strategy whose trades come from the 18 Nov lenient rows has no money verdict for them.

**Not claimed:** any edge; that a money verdict is a finding; that a strategy in profit over 10 sessions "works" (the noise label, n and the
basis are the claim); that 5 sessions is the right window; that the money lens makes tuning better; that the lock helps. Nothing here has run
against the live bot. It is a script; it never writes a setting.

---

## 9. Questions for him (plain words; none blocks the build; each is one constant with a default)

1. **A strategy made money over its last 10 sessions but did not trade today. Should the review still loosen one rule that day (your 21 Nov
   rule), or leave it alone?** Default: still loosen (your 22 Nov words are built for the "three losing days" case only). `macd_rsi` trades
   about once in 10 sessions; one lucky win would stop its loosening for good if the lock also covered this. Constant: `PROFIT_LOCK_COVERS_LOOSEN`.
2. **How many days should the review watch a loosened step before it says "this made money or not"?** Default: 5 trading days, or sooner
   if another change to the same strategy starts. Constant: `MONEY_WINDOW_SESSIONS`.
3. **A step is called "did not work (money)" when the trades after it lost money AND did worse than before it. If the trades before it
   were worse, the step is not called failed. Is that what you mean?** Default: yes.

Settled from the code, not asked: the desk's opposite-side mirror rows do not count (they are the opposite bet); rows graded by the old rule
do not count (CLAUDE.md says to treat the 22 Nov restart as a break); own and what-if rows are never added together; every figure is "before
fees" because no modelled row holds a fee.

For the coordinator (not for him): whether to retire the older `eod_review.py` tighten line (risk 10); whether to add a rollback proposal
for a `money_lost` step (not requested; not built).

---

## 10. Build order, gates, rollback

Order: tests first (sections 6.2); `DayMoney` and the sample; `judge_money`; the lock; the record and the script; README; CLAUDE.md entry.
Outside market hours only (the review scripts refuse 09:20 to five minutes after the close; CLAUDE.md "Working practice"). Gates as in this
repository: adversarial review, fix round, independent verifier with mutation of each named test, then the join. Run EVERY import-closure
guard in the fix round (`*cannot_reach*`, `*boundary*`, `*import*`): the lesson of the W2-MONEY entry. Check `git status` for open groups on
`rule_review.py`, `rule_review_record.py`, `daily_rule_review.py` before the build starts (none was open at HEAD `a97625df`; only docs were modified).

**Rollback.** No setting row. Revert the commits. `PROFIT_LOCK_COVERS_LOOSEN = False` and a very large `MONEY_WINDOW_SESSIONS` are NOT
rollbacks. The ledger keeps any `money_*` events it holds; the old code skips them (the word is not in `TERMINAL`), so nothing is deleted
and nothing breaks. Deployment: none for the bot; the next "run the checks" uses the new code. The skill file is copied by the coordinator.

---

## 11. Verdict

Every definition in sections 3 and 4 is settled from the code, the real data and his words. The three questions are confirmations of a
default, each one constant, and none changes the structure. A builder can follow this brief exactly.

confident: yes
