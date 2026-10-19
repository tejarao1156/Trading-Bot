# MACD/RSI: the operator's reversal rule, on PAPER (MACD-RSI, built 18-19 Oct 2026)

**A decision to run the operator's rule on paper money. Not a measured edge. Profit is not claimed.**

The operator, 18 Oct 2026, overriding his own "70% hold" for THIS strategy only: "can you do a
detailed research on just use macd rsi to buy a sell the options you can make money out of it.
beacuse when macd and rsi at lowest and buy it will go up and sell max money and when macd and rsi
in top it iwll come down you can buy puts you can make money. detect when flat and ignore." Then:
"dont implement all just implement this macd and rsi end to end to make money" and "make existing
stable and make sure macd adn rsi works for tmw".

## 1. What it is

An isolated proposer beside the opening drive. Each cycle, in the window 09:50 to 15:00 ET, it reads
the newest CLOSED five-minute TSLA bar (built from the Webull 1-minute tape the drive already
reads) and:

| side | rule (all on the newest closed five-minute bar `t`) |
|---|---|
| CALL | RSI(14) <= `macd_rsi_rsi_low` (30) AND MACD(12,26,9) histogram < 0 AND it has just turned up (`h[t] > h[t-1]` and `h[t-1] <= h[t-2]`) |
| PUT | RSI(14) >= `macd_rsi_rsi_high` (70) AND histogram > 0 AND just turned down (`h[t] < h[t-1]` and `h[t-1] >= h[t-2]`) |
| flat | ADX(14) on the same bars < `macd_rsi_adx_flat` (20): a raw signal is IGNORED and recorded `flat-ignored` |

The order is proposed on a cycle AFTER the signal bar closed (never the same bar); a signal more
than one bar (300 s) old is dropped. The contract is the opening drive's own selection
(`select_contract` / `DriveFilter`: delta band, cost gate, spread rule, decay ceiling, rich-expiry
skip, budget, held and cool-off stages) with the side the signal gives. There is no second picker.
Every order goes through `risk.rules.evaluate` unchanged (R1-R19, including R17 and R18).

**The exit.** The existing ladder (quick-profit tier, give-back, stop, chart-reading exit, hold
limit, 15:40 flatten) applies to its lots unchanged. One NEW rung, `ExitReason.MACD_RSI`
(`macd_rsi_exit`), applies ONLY to lots this strategy opened: a CALL lot IN PROFIT (a fresh, PRINTED
bid strictly above the price paid) is sold when RSI has just crossed up through `macd_rsi_rsi_exit`
(50) or the histogram turned down on a five-minute bar that closed after the fill; a PUT lot the
mirror. It never sells at or under the price paid (the stop handles losses). Switch:
`macd_rsi_indicator_exit_enabled`.

## 2. The evidence says it has shown no edge (read this before the rest)

* `docs/audit/research/entry-timing.md`, "RESULT of the first study" (run 5 Oct 2026, pre-
  registered, 2,014 sessions of TSLA 1-minute bars, 5-minute RSI(14)/MACD(12,26,9), first reversal
  signal per session 09:50 to 15:00, fill at the next bar's open): 1,526 signals; **+0.58 bp at 30
  minutes (t +0.25)**, -1.88 bp at 60 minutes (t -0.59); the operator's "sell when RSI/MACD
  reverse" exit **-4.77 bp (t -1.68; hold-out 2024 on -9.23 bp, t -2.07)**, worse than a plain
  hold. Nothing cleared |t| 2.4 or the 4.6 bp economic floor. The study ignored option decay and
  spreads, which can only make every number worse.
* `tbot.compute.signal_desk`: RSI mean reversion measured 40.0% against a 50.2% base (n=140).
* **That study's signal is a near cousin, not this rule.** It fired after RSI crossed back out of
  30/70 within three bars; the operator's literal rule fires while RSI is still at or under the
  line. The literal rule has NOT been measured on a long history. The replay on the four recorded
  sessions of 13 to 16 Oct (`scripts/macd_rsi_replay.py`) shows what it would have signalled; four
  sessions are 4 independent windows against a floor of 30, so nothing it prints is a finding.
* Why it is built anyway: the operator decided to run it on PAPER. Every boot line, this document
  and the page say so. A hypothesis acted on by decision, with its sample far below the floor.

## 3. Design decisions, each checked against the code

**(a) An isolated proposer, not a signal-desk tag.** `propose_signal_desk` clears a reading only
when its ACTABLE confidence reaches `learning_act_threshold`, and `_actable` holds a chart-carried
reading at `chart_cap` (at most 0.8 of the bar with live money). A rule dressed as a desk reading
would silently never act, and an `earned_confidence` that falls with losses would silently switch
the operator's rule off. So the strategy has its own proposer (`tbot.app._macd_rsi_intents`) beside
`_opening_drive_intents`, under its own `strategy`/`carried_by`/`event_class` tag `macd_rsi`. It is
held under the capability ladder's ceiling (a lower level cannot open at all) and records a constant
belief (0.55, the lowest at which this bot acts; not a forecast) in `meta`.

**(b) Bars.** The Webull bar book's FINAL 1-minute series (`_BarStage.trading_series("1m", at)`,
mode `on` only; any other mode is `no-bars`, loud, never a fallback to another provider: CLAUDE.md
section 2). Five-minute bars are built by `bar_aggregate.aggregate_bars`: all five minutes present
and final, the bucket ended at least 5 s before the clock. The forming bar is never read. The
indicators are the repository's own `rsi(values, 14)` and `macd(values, 12, 26, 9)`, unchanged,
with their 180-bar warm-up, on `BarSeries.gap_adjusted()` (the overnight jump differenced out, as
the chart gate reads it). The book holds five sessions and boots from a 1,200-minute fetch plus the
disk seed, so a morning has the previous sessions' bars: Monday 09:50 has about 234 five-minute
bars against the 181 needed. No warm-up gives `warming`, recorded. The newest served bar older than
two bar periods, or the just-closed slot not served, gives `stale`; three non-consecutive newest
bars, or more than 3 missing buckets in the newest session's worth, give `gap`.

**(c) Signal and flat filter.** As the table in section 1. ADX is the only new indicator
(`compute.macd_rsi.adx`, Wilder; hand-computed test). The window is on the bar's CLOSE:
`open + macd_rsi_first_signal_min` (20) to `open + macd_rsi_last_signal_min` (330), never later
than the session close (an early-close day ends at 13:00). Eastern dates throughout (`session_for`
on `now.astimezone(ET).date()`).

**(d) Contract.** `select_contract` with a `DriveReading(fires=True, direction="up"|"down")` built
from the signal; the drive's budget (`drive_budget(config, affordable_cap(...))`), held and cool-off
sets, `reprice` then `entry_limit`, and the cost gate on the offered limit, exactly as
`_opening_drive_intents` does. The rich-expiry skip applies as for the drive.

**(e) Caps.** `macd_rsi_max_fires_per_day` (4), at most ONE open macd_rsi position, a
`macd_rsi_cooloff_min` (15) cool-off after any macd_rsi sale. The account-wide caps (15 trades a
day, concurrent exposure, buying power) are unchanged and still apply through `evaluate`.

**(f) Exit** as in section 1. Origin is the ledger: `order_events.payload_json` carries the
intent's `meta` whole, and a buy fill with `meta.carried_by == "macd_rsi"` is a macd_rsi lot
(`MacdRsiLog.lot_side`, seeded from the ledger at boot and updated by the same `_on_order` hook as
the drive's log). A position is read only if EVERY one of its lots is a macd_rsi lot.

**(g) Switch.** `macd_rsi_enabled` is True on paper and pinned False on a prod profile (any
real-money credentials) whatever a row or a `TBOT_` line says. Rollback is one settings row to SET:
`macd_rsi_enabled` false, then a restart.

**(h) Recording.** One row per evaluated closed five-minute bar in the window in `macd_rsi_bar`
(status, indicators, decision, reason, outcome), and every raw signal (`signal` and `flat-ignored`)
graded later at 30 and 60 minutes on the underlying and, when a contract was picked, on its recorded
bid, in `shadow_prediction` under `macd_rsi_call` / `macd_rsi_put`.

**(i) Visible.** A read-only block on the dashboard backed by `GET /api/macd_rsi`, and a boot line.

## 4. R17 and the days to come

R17 refuses ALL new premium from two days before TSLA's earnings to one day after. With earnings on
Wed 21 Oct after the close, **Mon 19 to Thu 22 Oct 2026 refuse every order; the first possible
order is Fri 23 Oct.** The strategy is NOT exempted. During those days it still runs: it evaluates
every closed bar, picks a contract, builds the order, lets `evaluate` refuse it, and RECORDS the
signal and the refusal ("refused-by-R17"), so the operator can see it working without a position.

## 5. The four-point sync (writer, reader, restart, venue) for each new value

| value | writer (cycle) | reader (visible) | across a restart | venue |
|---|---|---|---|---|
| the bar decision (`macd_rsi_bar` row) | `Application._record_macd_rsi`, once a cycle after the tick, from the proposer's cycle record and `result.priced_candidates` | `GET /api/macd_rsi` -> the dashboard block | the table is on disk; the row's key is `(day, bar_ts)` so a replayed cycle writes nothing twice | the underlying's bars: one series |
| fires today, last sale, signals taken | `MacdRsiLog` (JSON in the data dir), on the fill (`_on_order`), idempotent on the Eastern date and the signal key | `_macd_rsi_intents` (the caps), the block | on disk, atomic write; an unreadable file is "already fired" (the drive's rule) | per process; the lot map carries the fill's venue |
| lot origin | the ledger (`order_events` meta) at boot, `_on_order` after | the exit producer `_macd_rsi_exit_hook` -> `Engine._macd_rsi_verdict` -> `should_exit` | rebuilt from the ledger | the lot's venue is read from the position |
| graded predictions | `Application._record_macd_rsi` -> `shadow_prediction` | the existing shadow readers | on disk; resolved by the existing `resolve_due` | per source |
| config keys | `app.build` from the post-overlay config | `params_from_config`, the Switches page, the boot line | rows and lines are read at every start | pins apply at every door |

## 6. Configuration

| key | default (paper) | prod | bounds | note |
|---|---|---|---|---|
| `macd_rsi_enabled` | true | false (pinned) | bool | the operator's instruction |
| `macd_rsi_indicator_exit_enabled` | true | false (pinned) | bool | the new exit rung |
| `macd_rsi_rsi_low` | 30 | | 10 to 45 | |
| `macd_rsi_rsi_high` | 70 | | 55 to 90 | |
| `macd_rsi_rsi_exit` | 50 | | 40 to 60 | PUT lots use `100 - this` |
| `macd_rsi_adx_flat` | 20 | | 5 to 40 | |
| `macd_rsi_first_signal_min` | 20 | | 5 to 120 | minutes after the open; 09:50 |
| `macd_rsi_last_signal_min` | 330 | | 60 to 385 | 15:00 |
| `macd_rsi_max_fires_per_day` | 4 | | 1 to 10 | |
| `macd_rsi_cooloff_min` | 15 | | 0 to 120 | after any macd_rsi sale |

Rollback needs no deploy: SET `macd_rsi_enabled` false (settings row or `TBOT_MACD_RSI_ENABLED=false`),
then a restart. A bare `config_sync --apply` leaves it (`standing_rollback_rows`). Every key is NEW,
so no stale row can outrank a new default.

## 7. Restart behaviour and deployment

The proposer holds no state of its own beyond the log on disk. The exit reading is recomputed from
the bars every cycle, so a restart loses nothing. **Deployment order:** merge, then (nothing to
clear: every key is new), then start the new process ONLY WHILE FLAT. The Webull bar book must be
in mode `on` (`TBOT_WEBULL_BARS=on`); the boot says so at ERROR if it is not.

## 8. What was NOT verified

Stated in the build report: the live bars mode could not be read (the host `.env` is off limits);
no live cycle ran; the replay is four sessions of one symbol.
