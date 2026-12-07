# The long-term strategy (LONG-TERM, 27 Oct 2026)

Branch `long-term`, from `integration-1019b` at `1836ce9`. Built the night of 27-28 Oct 2026.

## 1. The operator's words (verbatim, 27 Oct 2026)

"looks like the strategies which we're using is not working. Let's go for long-term strategy
where you can buy max, you can use per contract as $1,000 and we can have 2,000 dollars at place.
So what you can do is you can buy maximum of $1,000 try to minimize short term, go with the long
term, something like 1 month, from 2 weeks to 1 month, or more, whatever it is, and make sure that
once you make profit of 10 or 20% profit from there, you can sell it to make a profit. Again, you
can buy puts, calls, whatever it is. So can you try all the different things?"

## 2. The spec this was built from

`docs/audit/research/long-term-strategy.md` (Part A: the research; Part B: the build spec).
Followed exactly, with two deviations, each stated where it happens in the code:

- **B3.1's exact code snippet (`if (pos.meta or {}).get("strategy") == "long_term":`) is wrong.**
  `tbot.risk.portfolio.Position` has no `meta` field; it never has. The actual mechanism, used
  identically by `tbot.storage.macd_rsi_log.MacdRsiLog.lot_side`, is a separately-persisted log
  keyed on `(occ_symbol, filled_at)` -- `tbot.paper_trading.storage.long_term_log.LongTermLog.lot_side`. The
  engine's dispatch reads that through a new injected hook (`Engine.long_term_lot`), the exact
  shape `macd_rsi_exit`/`macd_rsi_take_profit` already use ("the engine does not know a lot's
  origin; this hook does").
- **B2.4's cost-gate extension needed one additional file, `tbot.risk.cost_gate`, which B1.1's
  file list omitted** (B2.4's own text says to edit it). Added a `long_term: bool = False`
  parameter to `cost_gate()`: when `True`, the ladder's +50% rung and the quick-profit tier are
  bypassed and the strategy's OWN stated target stands alone, the same shape of exception a
  spread already has. Without it, the shared ladder/tier minimum would gate a $1,000 long-term
  contract on an unrelated $12-$40 number its own exit never sells at.
- ~~Direction is read off `state.opening_drive` (the SAME `DriveReading` the opening drive's own
  proposer already computed this cycle), not by calling `read_drive(...)` a second time.~~
  **Superseded 11 Nov 2026 (SEGREGATION Group B, `docs/SEGREGATION-PLAN-2026-11-11.md`):** that
  read let a shadow strategy's belief decide what the one real-order strategy bought. The
  direction is now `long_term`'s own read of the Webull one-minute tape
  (`tbot.paper_trading.compute.long_term.read_direction`, called through `tbot.app._long_term_direction`):
  the same rule the drive's read applied on paper that day (move from the official open, on
  closed bars, past 0.15%, 09:31-15:30 ET, the same money and live-mode gates), with constants
  `long_term` owns. A decoupling, not a better signal.
- `long_term_budget`'s `float_in_force` plumbing (Friday-mode's capital-ledger deposit) is NOT
  wired into the long-term picker's sizing. The real safety backstop -- R2/R15/R7 on the live,
  recomputed book -- does not depend on it; this is a sizing refinement left for a later pass,
  named here rather than silently skipped.

## 3. Files

long_term's own files live under `src/tbot/paper_trading/` since 12 Nov 2026
(segregation Group F, `docs/SEGREGATION-PLAN-2026-11-11.md`, "The folder move"). Older
entries elsewhere, CLAUDE.md included, still name the paths they had before.

| file | purpose |
|---|---|
| `src/tbot/paper_trading/compute/long_term.py` | direction read, contract picker, config readers |
| `src/tbot/paper_trading/risk/long_term_exits.py` | the isolated exit function (never `should_exit`) |
| `src/tbot/paper_trading/storage/long_term_log.py` | durable state: fires taken, lots opened |
| `src/tbot/paper_trading/web/long_term_view.py` | `/api/long_term` read-only page data |
| `src/tbot/risk/rules.py` | R16 carve-out, new R20, `LONG_TERM` constant |
| `src/tbot/risk/cost_gate.py` | `long_term=True` bypass of the ladder/tier minimum |
| `src/tbot/risk/exits.py` | four new `ExitReason` members (purely additive) |
| `src/tbot/risk/order.py` | `AccountState.long_term_trades_today` (additive, default 0) |
| `src/tbot/engine.py` | `long_term_lot`/`long_term_trades_today_fn` hooks, the dispatch branch |
| `src/tbot/app.py` | the proposer, the ledger hook, the wiring in `build()` |
| `src/tbot/web/api.py` | `GET /api/long_term` |
| `src/tbot/config.py` | nine new keys, bounds, prod pin, rollback rows |
| `src/tbot/storage/config_table.py` | settings-row bounds for the nine keys |

## 4. Config keys

| key | paper default | prod | bounds |
|---|---|---|---|
| `long_term_enabled` | `True` | `False` (`LONG_TERM_PINNED`) | bool |
| `long_term_capital_dollars` | `2000.0` | moot (disabled) | 0-5000 |
| `long_term_max_cost_per_contract` | `1000.0` | moot | 10-5000 |
| `long_term_min_dte` | `14` | -- | 1-120 |
| `long_term_target_dte` | `28` | -- | 14-90 |
| `long_term_max_dte` | `90` | -- | 14-120 |
| `long_term_take_profit_fraction` | `0.15` | -- | 0.05-0.30 |
| `long_term_stop_fraction` (builder's own addition) | `0.25` | -- | 0.10-0.50 |
| `long_term_max_hold_days` (builder's own addition) | `45` | -- | 14-90 |
| `long_term_max_fires_per_day` | `2` | moot | 1-5 |
| `long_term_event_flatten_lead_days` | `3` | -- | 1-10 |
| `long_term_same_day_only` (18 Nov 2026, section 4b) | `True` | `True` (`LONG_TERM_SAME_DAY_PINNED`) | bool |
| `long_term_profit_floor_enabled` (24 Nov 2026, section 4c) | `True` | `False` (`LONG_TERM_PROFIT_FLOOR_PINNED`) | bool |
| `long_term_profit_floor_arm` (24 Nov 2026, section 4c) | `0.10` | moot (off) | 0.03-0.30 |
| `long_term_profit_floor_level` (24 Nov 2026, section 4c) | `0.0` (the settings row of 25 Nov 2026 holds `0.05`, E2) | moot (off) | 0.0-0.10, and below the arm |
| `long_term_profit_floor_pause_min` (24 Nov 2026, section 4c) | `15.0` | `0.0` (`LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED`) | 0-60 (0 is off) |
| `long_term_session_end_stale_ok` (24 Nov 2026, section 4d) | `True` | `False` (`LONG_TERM_SESSION_END_STALE_PINNED`) | bool |
| `long_term_first_entry_min` (27 Nov 2026, section 4e) | `20.0` (row `1.0`: the old rule; `LONG_TERM_FIRST_ENTRY_ROLLBACK`) | none (moot: `long_term` is off on prod) | 1-60 minutes |
| `long_term_stop_second_reading` (27 Nov 2026, section 4e) | `True` | `False` (`LONG_TERM_STOP_SECOND_READING_PINNED`) | bool |
| `long_term_stop_hard_fraction` (27 Nov 2026, section 4e) | `0.15` | moot (off) | 0.10-0.50, and above the stop (else the rule reads itself OFF) |

(The stop and the daily-cap rows above are the 27 Oct build. The shipped defaults are 0.20 and 10; on 24 Nov 2026 a
settings row held the stop at 0.15 for one week, see CLAUDE.md section 4, LONG-TERM-STOP-15; from the restart for the Fri 27 Nov 2026 open a row holds it at 0.10, his answer of 26 Nov 2026, 20:40:38 ET, see LONG-TERM-STOP-10 in the same entry.)

## 4e. The two Monday rules (LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS, 27 Nov 2026)

Paper account only. Briefs: `docs/audit/research/long-term-first-buy-0950-2026-11-27.md` and
`docs/audit/research/long-term-stop-2readings-2026-11-27.md`. CLAUDE.md section 4 holds the entries.

* **First buy.** Risk rule R23 (`risk/rules.py`, after R22) refuses a `long_term` BUY before the exchange calendar's open plus
  `long_term_first_entry_min` minutes on the Eastern date (09:50 ET on a normal day with 20). The direction is read from 09:31; only
  the buy waits. A refused candidate keeps its prediction row and its refusal row. Row `long_term_first_entry_min` 1.0 is the old rule.
* **Stop.** `long_term_exits.decide` sells at the stop only at the SECOND fresh printed bid in a row at or under the line (10%), or at
  once at the hard line (`long_term_stop_hard_fraction`, 15%). A first reading is a HOLD that says so; the same-day sale and the
  profit floor still decide first; a stale cycle neither counts nor resets; a lot opened before the last restart gets the plain stop.
  The memory is `Engine._stop_readings` (keyed like the floor's), handed to `decide(stop_previous_bid=..., stop_memory=...)`.
  Row `long_term_stop_second_reading` false is the old stop.

## 4c. Profit floor (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026)

Paper account only. Brief: `docs/audit/research/long-term-profit-floor-2026-11-24.md`. A lot is **armed** once a fresh
printed bid has been at or above +10% of the price paid (`long_term_profit_floor_arm`). An armed lot is sold at the first
later fresh printed bid at or below the floor level, a share of the price paid (`long_term_profit_floor_level`: built in at 0.0,
the price paid itself, break-even; **+5% since the operator's settings row of Wed 25 Nov 2026**, E2: an armed lot is sold at or below
+5% of the price paid). It is **not** a give-back from the peak.

* **Where it sits.** `long_term_exits.decide`, rung 7a: after the same-day sale and before the final hold, so it can only
  turn a HOLD into a sale. The target, the stop, the event flatten, the max hold and the same-day sale keep their labels,
  prices and timing; a lot inside the flatten window is sold as `long_term_session_end` (a must-fill offer) and never as a
  floor sale. Its reason is `long_term_profit_floor` (not `long_term_floor`, which the nightly loop's `floor_ride` rung uses
  for a profit sale). It is not a must-fill reason and not a profit sale.
* **The memory.** The engine keeps each lot's highest fresh printed bid since the fill (`Engine._profit_floor_peaks`, keyed
  by venue, contract and fill time) and hands it to `decide(floor_peak=...)`. Only a fresh printed bid arms a lot (the 30 s
  bound, the lower of the sellable and the printed bid: the very bid `decide` reads). A held-read quote arms like a chain
  quote. **A restart forgets which lots were armed and does not work it out again:** a lot is armed again by the next fresh
  printed bid at the arm level (today's rules, never an extra sale, until then).
* **Without a memory the rung is inert:** the replays, the nightly loop and the hypothetical lot of an entry candidate pass
  no `floor_peak`.
* **After a floor sale (fix round, 24 Nov 2026).** (a) The sold contract joins the re-buy hold whatever the result
  (`long_term_exits.REBUY_HOLD_ANY_RESULT`, the `reentry_after_profit_cooloff_minutes` window): a sale filled exactly at the price
  paid is a gross round trip of 0.0, which the loss cool-off (`< 0.0`) does not hold, and the floor is in neither profit set (a gain
  reason's in-cycle retry is not sent under the price paid). (b) **No new `long_term` entry at all** (any contract, any side) for
  `long_term_profit_floor_pause_min` trading minutes, refused in the engine's candidate loop beside the last-entry buffer, same session
  only, active only while the floor is on, said as a routine note, and seeded across a restart from the ledger's floor sales of the day.
  Why: in a 24-minute oscillation of 15% every floor sale was answered, in its own cycle, by an entry in the neighbouring strike (5
  entries and 3 floor sales against 2 entries and none with the floor off); with the pause 4 entries and 2 sales, none in a floor
  sale's cycle and none inside the 15 minutes. 0 turns the pause off (one row, kept by `standing_rollback_rows`).
* **Paper only, and enforced:** `LONG_TERM_PROFIT_FLOOR_PINNED` holds a prod profile at False, and the engine checks the exact
  `True` and the exact `paper` profile again. Rollback is one row to SET: `long_term_profit_floor_enabled` false
  (`LONG_TERM_PROFIT_FLOOR_ROLLBACK`; kept by `standing_rollback_rows`), then a restart. The level alone goes back with
  `config_sync --set long_term_profit_floor_level=0.0` (the row is on `tbot.config.OPERATOR_SET_ROWS`, so a bare `--apply` leaves it),
  then a restart; the configuration is read once at boot.
* **Not claimed:** any edge. The replay is hindsight on 19 same-day lots (2 changed, one window) and 14 lots of an older
  era (the floor cost money there).

## 4d. Close sale off the last known bid (LONG-TERM-SESSION-END-STALE, 24 Nov 2026)

Paper account only. Brief: `docs/audit/research/long-term-session-end-stale-bid-2026-11-24.md`. A lot that is **due** for the
same-day sale (section 4b) and has had **no fresh printed bid** is, in the last 10 minutes before the exchange calendar's close
(15:50 on a full day, 12:50 on a 13:00 close; `long_term_exits.STALE_SALE_LEAD_MIN`), offered for sale off the **last known printed
bid of today's session** instead of being held overnight.

* **A stated exception.** Everywhere else `long_term` sells only off a fresh printed bid (the 30 s bound). This one rung strikes a
  **limit** from an OLD print, because the alternative is a lot carried overnight against the same-day rule. The fill price is the
  venue's own bid; the print is never the fill. Six ticks under (twice `exit_first_concession_ticks`: it is a must-fill reason), the
  lower of the printed bid and the corrected bid, and every declined offer is lower than the last (5% of the book a cycle, up to 50%).
* **Where it sits.** Inside the due branch of `long_term_exits.decide` (the branch that held the lot with "no fresh printed bid ...
  asked again every cycle"), reached only through the keyword `stale_sale_before_end_min`, which the live exit stage alone passes
  (`Engine._stale_sale_window_min`: the key exactly `True` and the profile exactly `paper`). The replays, the nightly loop, the
  parameter-candidate test and the manual-Sell verdict line never pass it. Its reason is `long_term_session_end_stale`; it is in
  `MUST_FILL_REASONS` and in no re-buy set. The order goes through the same exit loop and the same order path as every other exit.
* **What it needs.** A print from TODAY's session of known age (never one from before the open, never an unknown age), a finite
  positive printed bid and corrected bid, and a calendar that answers. With no quote object at all nothing can be sold.
* **Event flatten and max hold (26 Nov 2026, his answer of 20:33:21 ET).** The event-flatten and max-hold rungs return their own
  HOLD on "no fresh printed bid" before the same-day rung. Since 26 Nov 2026 each asks the same close sale first
  (`_stale_sale_for_a_hold`), only when the caller passed the lead AND the lot is due for the same-day sale, so a lot that missed
  its sale is offered off its last printed bid in the last 10 minutes instead of being carried overnight. The reason is the same
  (`long_term_session_end_stale`); the detail says which hold it was. With the same-day rule off nothing is due, so nothing changes.
* **Not covered:** a venue that answered "no two-sided
  market" this cycle (the old print then prices a limit the venue cannot fill: a non-fill, not a loss); a host asleep; a halted
  ladder. Nothing can be sold after 16:00.
* **Paper only, and enforced:** `LONG_TERM_SESSION_END_STALE_PINNED` holds a prod profile at False. Rollback is one row to SET:
  `long_term_session_end_stale_ok` false (`LONG_TERM_SESSION_END_STALE_ROLLBACK`; kept by `standing_rollback_rows`), then a restart.
* **Not claimed:** any edge, a probability of the failure (none seen live since the held read went live), or that a deep limit fills
  on a real venue as it did on the sandbox.

## 4b. Same-day sale (LONG-TERM-SAME-DAY, 18 Nov 2026)

Paper account only. Plan: `docs/PLAN-2026-11-18-EVENING-BUILD.md` section 6.4. This **supersedes,
for paper `long_term`, the 27 Oct hold of "2 weeks to a month"**: with `long_term_same_day_only`
True (the paper default) a lot is sold the day it is bought. The 45-day ceiling and the 3-day event
flatten stay as backstops for a lot whose sale did not fill.

* **Exit side.** `long_term_exits.decide` has a last rung, `LongTermExitReason.SESSION_END`
  (`long_term_session_end`), after the target and the stop. It is due when the lot opened on an
  earlier Eastern day (sold at the first fresh printed bid) or when `now` is inside the flatten
  window (`close_before_end_min`: 20 minutes before the close, 30 on the two days before a
  release, from the exchange calendar, so 12:40 on a 13:00 half day). A due lot with no fresh
  printed bid HOLDS and its `exit_detail` says "same-day sale due, no fresh printed bid"; it is
  asked again every cycle, except in the last 10 minutes before the close while `long_term_session_end_stale_ok` is on (paper
  only): then it is offered for sale off the last known bid of the day (section 4d). A fault in the rung's own reading holds and says so, and cannot skip
  the target or the stop. `close_before_end_min=None` means "no window" (only a hand-built context
  passes none; the parameter-candidate test passes the engine's own window). The sale is a must-fill offer (`MUST_FILL_REASONS`, twice
  `exit_first_concession_ticks`); the -20% stop keeps its own concession.
* **Entry side.** No new `long_term` entry in the last `LONG_TERM_LAST_ENTRY_BUFFER_MIN` (10)
  minutes before the flatten, applied per intent in the engine's candidate loop while the switch is
  True. With 60-second cycles it refuses from 15:29:00 (15:19:00 before a release, 12:29:00 on a half
  day). A refused candidate leaves no `long_term_prediction` row.
* **Learning loop.** `rules/bases.py` writes the `long_term` base from the key (same-day: flat by
  the flatten's 370 minutes; otherwise the 45-day overnight hold); `long_term_profile_for` takes
  `same_day_only` from the rule's own `exit.overnight`. `long_term@flat1540` equalled the new base and
  was deleted; `long_term@overnight` (the rule paper ran before) is an observed rule.
* **Rollback.** One row to SET: `long_term_same_day_only` false (`LONG_TERM_SAME_DAY_ROLLBACK`,
  kept by `standing_rollback_rows`), then a restart. A prod profile holds the key at True.
  **What the rollback does to the learning loop (review note, 18 Nov 2026):** the loop's seed files
  `rules/seed/long_term@base.json` and `long_term@one_a_day.json` are static and write the SAME-DAY
  exit (`max_hold_minutes` 370, `overnight` false). With the row set the freeze runs the overnight
  strategy, so both files are refused at registration ("must be the long_term strategy as the
  freeze runs it"); `long_term@overnight` is the file that matches the rolled-back strategy. This
  is by design (a control is the strategy as the freeze runs it), not a defect: after a rollback,
  register the controls from files written for it.
* **Display.** The positions panel says "sold the same day ..." for a long_term lot while the rule
  is on (`hold_note`), not a multi-week hold; the 45-day `max_hold_days` it still serves is the
  backstop.
* **Parameter candidates.** The hypothetical lots of the parameter-candidate test resolve against
  the same flatten window the live engine uses (`Engine.flatten_window_min`,
  `LongTermCandidateContext.close_before_end_min`), so a candidate lot bought at 10:00 is sold the
  same day, as the live one is.
* **Not claimed: any edge.** The replay has no stable sign; this is the operator's risk rule.

## 5. Rollback

Rows to **SET**, not clear, then restart (`LONG_TERM_ROLLBACK`, kept by
`standing_rollback_rows`):

| key | value |
|---|---|
| `long_term_enabled` | `false` |
| `long_term_capital_dollars` | `0` |
| `long_term_max_cost_per_contract` | `10` |
| `long_term_max_fires_per_day` | `1` |

**Deployment order:** merge; clear any stale row by name for every new key the dry run names
(`python -m tbot.storage.config_sync --apply long_term_enabled long_term_capital_dollars
long_term_max_cost_per_contract long_term_max_fires_per_day long_term_min_dte
long_term_target_dte long_term_max_dte long_term_take_profit_fraction long_term_stop_fraction
long_term_max_hold_days long_term_event_flatten_lead_days`, only the ones named); then a flat,
blue-green restart.

## 6. Not claimed

No edge, no profit. Part A of `docs/audit/research/long-term-strategy.md` found every real
(non-oracle) variant of this rule lost money on 21 real sessions, below the 30-session floor.
Credence 5% (3-10%); INSUFFICIENT, not a finding. This ships on the operator's decision, the
same precedent as MACD/RSI (18 Oct) and Friday-mode (19 Oct).

## 7. Direction source and no-backtest caveats

Carried verbatim in the boot line, the dashboard panel's `paper_experiment` field and this
document (`tbot.paper_trading.compute.long_term.PAPER_EXPERIMENT_LINE`):

> direction source: this strategy's own short-horizon read of the move from the official open
> (the opening drive's rule, copied and decoupled 11 Nov 2026 -- not a better signal) --
> UNPROVEN at this (multi-week) horizon; nothing in this repository has ever been graded that
> far out; a dedicated test (5-day momentum vs the next 10-20 days, n=100-167) found a clean
> null.

> no real backtest of this strategy's multi-week option-hold economics (decay, spread erosion
> over weeks) is possible from data on this machine; performance can only be measured going
> forward from when it starts trading, never validated by replay.

Sources: `docs/audit/research/long-term-signal-audit.md`, `docs/audit/research/
long-term-data-availability.md`.

## 8. Gating decision

Shipped **ACTIVE** (`long_term_enabled: True` on paper). The isolation proofs (items 2/3/4 of the
build brief -- the exit dispatch, R16/R20 independence, double-spend safety) passed cleanly
against their mutation tests; see the builder's final report for the detailed table. Not a
finding of an edge: a decision, on the operator's own instruction to "try all the different
things", exactly as MACD/RSI and Friday-mode shipped live on paper over a negative or unmeasured
backtest.

## 9. Text for CLAUDE.md section 4 (the lead inserts it)

Insert this paragraph in CLAUDE.md section 4 ("Risk and money"), after the PROFIT-TURN paragraph
(and after R17-SAME-DAY's, if that branch's paragraph lands first). It follows the style of the
paragraphs around it.

```text
  *Long-term strategy, 2026-10-27 (LONG-TERM), paper account only:* the operator's words, as he
  wrote them: "looks like the strategies which we're using is not working. Let's go for
  long-term strategy where you can buy max, you can use per contract as $1,000 and we can have
  2,000 dollars at place. So what you can do is you can buy maximum of $1,000 try to minimize
  short term, go with the long term, something like 1 month, from 2 weeks to 1 month, or more,
  whatever it is, and make sure that once you make profit of 10 or 20% profit from there, you can
  sell it to make a profit. Again, you can buy puts, calls, whatever it is. So can you try all
  the different things?" What is built: a third isolated proposer beside the opening drive and
  MACD/RSI (`tbot.compute.long_term`, `tbot.risk.long_term_exits`), reusing the opening drive's
  own `.direction` field for which side to buy -- UNPROVEN at this (multi-week) horizon; nothing
  in this repository has ever been graded that far out, and a dedicated test (5-day momentum vs
  the next 10-20 days, n=100-167, `docs/audit/research/long-term-signal-audit.md`) found a clean
  null. A $1,000 per-contract cap and a $2,000 strategy capital envelope (`long_term_capital_
  dollars`, `long_term_max_cost_per_contract`), 14-90 DTE contracts targeting 28 DTE
  (`long_term_min_dte`/`long_term_target_dte`/`long_term_max_dte`), a 15% take-profit
  (`long_term_take_profit_fraction`, the operator's 10-20%, default at the middle), its OWN exit
  function -- never `should_exit`, whose overnight flatten is unconditional for every OTHER
  strategy and stays that way -- and its OWN daily-fire cap (R20, `long_term_max_fires_per_day`
  2), decoupled from R16's `max_trades_per_day` (which Friday-mode set to 1 for the other
  proposers): a long-term fill does not consume, or get blocked by, the other proposers' one
  trade a day, in either direction (an independent verifier's run found the "does not
  consume" half false at the ENGINE level -- `Engine.trades_today`/`spent_today` counted a
  long-term fill too, not just R16's own check -- fixed the same night, F1 28 Oct 2026:
  `Engine._record_entry` excludes a long-term fill from both counters and `Engine._opened_on`
  excludes an already-open long-term lot from the book-based half of the same count; proved at
  `tests/test_long_term_did_not_consume_the_other_proposers_counters.py`). **The stop fraction
  (`long_term_stop_fraction`, 25%) and the
  45-calendar-day max-hold ceiling (`long_term_max_hold_days`) are the builder's own addition, not
  the operator's literal instruction** -- he named no stop for this strategy; 25% re-uses his own
  stated preference from PROFIT-TURN ("you can put stop loss for minus 20%... not 50%, but 20%
  or 25%"), and 45 days gives genuine room past "a month" without an open-ended position. A
  3-trading-day earnings/deliveries lead-time flatten (`long_term_event_flatten_lead_days`)
  applies every cycle the lot is held, WITHOUT the same-day-close exemption R17-SAME-DAY gives
  other proposers: a multi-week hold cannot promise to be flat the same day a risk is identified.
  **Not claimed: any edge.** `docs/audit/research/long-term-strategy.md` Part A: on 21 real
  sessions (one trending month, below the 30-session floor), every real (non-oracle) variant of
  this rule lost money at both bid and mid pricing; credence 5% (3-10%); INSUFFICIENT, not a
  finding. No real backtest of this strategy's multi-week option-hold economics is possible from
  data on this machine (`docs/audit/research/long-term-data-availability.md`); it is measured
  going forward from when it starts trading, never validated by replay. A hypothesis acted on by
  decision, the same precedent as MACD/RSI (18 Oct) and Friday-mode (19 Oct): built and shipped
  live on paper over a negative backtest. **Paper only, and enforced:** a prod profile, or any
  real-money venue's credentials, runs `long_term_enabled` false whatever a row or a line says
  (`LONG_TERM_PINNED`). Rollback needs no deploy and is four rows to **set**, not clear:
  `long_term_enabled` false, `long_term_capital_dollars` 0, `long_term_max_cost_per_contract` 10
  and `long_term_max_fires_per_day` 1 (`LONG_TERM_ROLLBACK`; `standing_rollback_rows` keeps them
  through a bare `config_sync --apply`), then a restart. All nine keys are new, so nothing needs
  clearing by name at deployment. Detail, files and tests: `docs/long-term.md`.
```

## 10. Amended 21 Nov 2026 (R17-EVERY-REPORT): the event flatten and a lot opened today

The 3-calendar-day earnings/deliveries lead-time flatten (`long_term_event_flatten_lead_days`,
section 9) no longer sells a lot that was opened TODAY (Eastern date) while the same-day sale is on
(`long_term_same_day_only`) and the R17 same-day allowance is on (`earnings_blackout_mode`
`same_day`, paper only). The same-day sale sells it before the close: 15:30 ET on the day before
a report and on the report day. A lot from an earlier day, or with no known fill time, is still
flattened at the first fresh printed bid. With `earnings_blackout_mode` `full` or
`long_term_same_day_only` false the flatten is as it was. The sentence above ("WITHOUT the
same-day-close exemption") describes the 27 Oct 2026 build. See `docs/r17-same-day.md` section 10.

## 11. Amended 7 Dec 2026 (R17-SPAN-LIFT): the normal 28-day pick is no longer refused for living through a report

For a buy that passed the F2 gate, on a paper profile, while the same-day sale is on and
`earnings_blackout_mode` is `same_day`, R17's spanning half does not refuse a contract whose expiry is on or
after the next report date (key `long_term_r17_span_lift`, pinned False on prod). Everything else in R17 is as
before. Rollback: the row `long_term_r17_span_lift` false, then a restart while flat. See the CLAUDE.md entry
R17-SPAN-LIFT, section 4.
