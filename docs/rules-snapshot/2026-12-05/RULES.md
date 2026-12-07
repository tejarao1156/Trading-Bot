# Trading rules in force: snapshot before the large removal

| item | value |
|---|---|
| Date | Sat 5 Dec 2026 |
| Code | commit `34d2eecf` (branch `base_tsla`), local git tag `rules-snapshot-2026-12-05` |
| Settings | 194 rows (key to value), copied 2026-12-05 20:39:24 EST from the live settings table to `/Users/tejaraognadra/tbot-wt/rules-snapshot-2026-12-05/settings.json` |
| Method | Read-only reading of the code at that commit and of the settings copy. Nothing was run. |

**How to read a value.** A key's value in force is the settings row when one exists, else the built-in default in `DEFAULTS` (`src/tbot/config.py:169`). Every table below says which. All 194 rows name a key that exists in `DEFAULTS` (checked). Of the 194 rows, 182 equal their default (the row `profile` = `paper` equals the constant `PAPER`); 12 differ (section 10).

**Profile pins are inactive.** The row `profile` is `paper`. Every `*_PINNED` dictionary, `PROD_CEILINGS`, `PROD_FLOORS` and `PROD_PINNED` (`config.py:2901`, `3959`, `enforce_profile` at `config.py:5053`) only bites on a prod profile or real-money credentials. None of them changes a value below.

**Not verified, said once.**
- `.env` and the process environment were not read. A `TBOT_*` variable beats a settings row, so any value below could differ on the host. `dry_run` is the main case: default `True` (`config.py:949`), no row; the launchd job `~/Library/LaunchAgents/ai.wybe.tbot.plist` sets `TBOT_DRY_RUN` to `false` (read 5 Dec 2026), so the live bot places paper orders.
- The strategy-tier rows (`*_mode`) are read from the settings table at every cycle (`Engine.promoted_strategies`); most other values are read once at boot (`build`, `app.py:12236`). A row changed after the last restart is not in force. The restart time of the running bot was not checked.
- No part of this file was checked against a running bot. Where CLAUDE.md and the code differ, the code is followed and the difference is named (section 11).

**Rule order of a cycle.** Exits first, then the halts, then entries (`Engine.tick`, `engine.py:2164`). Entries: the proposers build intents (`_make_proposer`, `app.py:10285`: opening drive, MACD/RSI, `long_term`, then the signal desk, then the untagged news path), the engine walks each intent through its gates, then the risk rules R1 to R23 (`risk/rules.py:1563`), then the tier gate, then the venue.

---

# 1. Tiers: who may place an order

| strategy | tier row | value | what it means |
|---|---|---|---|
| `long_term` | `long_term_mode` | `act` | places real paper orders |
| `opening_drive` | `opening_drive_mode` | `shadow` | proposes, is graded, never submitted |
| `macd_rsi` | `macd_rsi_mode` | `shadow` | same |
| `signal_desk` | `signal_desk_mode` | `shadow` | same (all five desk signals and their mirrors) |
| untagged news / chart path | none | n/a | not tier-gated (`Engine._tier_blocks_submission`, `engine.py:9539`, returns False for an intent with no strategy tag). It can place an order if it clears every gate (section 7). |

The tier gate sits after the risk rules and before the venue (`engine.py` entry loop, about `2830` to `2860`). A shadow intent is still run through R1 to R23 so that its `risk_allowed` is recorded, but it is not sent (`tier_blocked`).

---

# 2. `long_term`

The only strategy that places orders. Every lot is bought as ONE contract, a call or a put, with a marketable limit at the ask (`_long_term_intents`, `app.py:9040`: `quantity=1`, `limit_price=quote.ask`). Every lot is meant to be sold the same Eastern day.

## 2.1 Switches and tier

| key | value in force | source | line |
|---|---|---|---|
| `long_term_enabled` | True | row = default | config.py:1840 |
| `long_term_mode` | 'act' | row = default | config.py:2055 |
| `long_term_same_day_only` | True | row = default | config.py:1898 |
| `learning_mode` | True | default, no row | config.py:1091 |
| `long_term_entry_read_mode` | 'read_resend' | row = default | config.py:2018 |
| `long_term_entry_record_enabled` | True | row = default | config.py:1926 |
| `long_term_gate_first_shadow_enabled` | True | row = default | config.py:1916 |

`long_term_enabled` false would return no intent (`app.py:9067`). `learning_mode` true is required for a direction (`read_direction`, `paper_trading/compute/long_term.py:471`). The money gate `real_money_refusal` also refuses a direction when dry run is off and the venue state is unknown (same function).

## 2.2 Direction (which side to buy)

Own rule, `read_direction` (`long_term.py:471`), on closed one-minute bars. Constants in code, not settings (`long_term.py:128` to `138`):

| constant | value |
|---|---|
| `DIRECTION_MOVE_THRESHOLD` | 0.0015 (0.15%) |
| `DIRECTION_FIRST_ENTRY_MIN` | 1.0 minute after the open |
| `DIRECTION_LAST_ENTRY_MIN` | 360 minutes after the open, or the session close if earlier |
| `DIRECTION_MAX_BAR_AGE_BARS` | 3 bars (3 minutes on the one-minute tape) |

Steps, each a "no direction" with a reason when it fails:
1. `learning_mode` on, and the money gate does not refuse.
2. A session today (exchange calendar). `now` inside 09:31 to 15:30 ET (13:00 on a 13:00 close).
3. A one-minute bar stamped exactly at the official open (its open price is the base). Never "the earliest bar".
4. The newest CLOSED bar of today is at most 3 minutes old.
5. `move = (close - open) / open`. `abs(move) >= 0.0015` (with a 1e-9 slack). Up: buy a call. Down: buy a put.

## 2.3 Entry gates in the order the code applies them

| # | gate | rule | file:line |
|---|---|---|---|
| 1 | direction | section 2.2 | `long_term.py:471` |
| 2 | fires cap, own log | `fires_today >= long_term_max_fires_per_day` (10): no order | `app.py:9082` |
| 3 | contract pick | section 2.4 | `long_term.py:615` |
| 4 | friction known | the contract needs a usable bid and ask | `app.py:9098` |
| 5 | session-end flatten | no entry from `close - (flatten + 10 min buffer + 1 cycle)`: 15:29:00 ET on a normal day, 15:19:00 before a release, 12:29:00 on a 13:00 close | `long_term_exits.py:583`, engine `2827` |
| 6 | general late-open gate | no new position inside the flatten window plus one cycle (15:39:00 on a normal day) | `risk/exits.py:3186`, engine `2734` |
| 7 | re-buy cool-off | a contract sold for a target is not bought back for 15 trading minutes; a contract closed at a loss is not bought back for `max_hold_hours` (1.0) trading hours, same session only | `engine.py:9182`, `9127` |
| 8 | profit-floor pause | after a profit-floor sale, no new `long_term` entry (any contract) for 15 trading minutes, same session | `engine.py:9247`, loop `2841` |
| 9 | stop gate | OFF (both keys 0) | `engine.py:9317`, loop `2854` |
| 10 | risk rules R1 to R23 | section 4 | `risk/rules.py:1563` |
| 11 | tier gate, dry-run, same-key, venue, lost-order checks | `long_term_mode` is `act`, so it passes | `engine.py:9539` |
| 12 | entry read | section 2.5 | `engine.py:9874` |

Note on gate 5 and R23: R23 (section 4) refuses before 09:50 ET. So the effective `long_term` buy window on a normal day is 09:50 to 15:28 ET.

## 2.4 Contract pick (`pick_contract`, `long_term.py:615`)

Hard filters, applied before any ranking:

| filter | value in force |
|---|---|
| right | call for an up direction, put for down |
| days to expiry | `long_term_min_dte` (14) to `long_term_max_dte` (90) |
| delta band (absolute) | `single_leg_delta_min` (0.08) to `single_leg_delta_max` (0.65) |
| spread | bid-ask over mid at most `max_spread_fraction` (0.05) |
| open interest | known and at least `min_open_interest` (200); unknown is refused |
| cost | ask x 100 at most `long_term_max_cost_per_contract` ($1,000) |
| not held, not on a re-buy cool-off | contract excluded |

Rank of survivors: expiry closest to `long_term_target_dte` (28 days), then absolute delta closest to 0.35 (constant in code, `long_term.py:669`). The first is the pick. Profit target put on the intent: `long_term_take_profit_fraction` (0.15) x ask x 100.

## 2.5 Entry read and re-send (`long_term_entry_read_mode` = `read_resend`)

For a candidate that every rule allowed on the chain row (`engine.py:9874`, `_entry_read`):
1. The engine reads that ONE contract again from the venue (one request, counted in the option request window). It needs at least `ENTRY_READ_MIN_LEFT_S` (8 s, `engine.py:605`) left in the cycle.
2. A usable read must be two-sided, stamped, not ahead of the clock, at most 30 s old at the decision, the same contract and not older than the chain row's own stamp. A usable read replaces the quote: limit = fresh ask, target recomputed, and every risk rule runs again.
3. A read that gives nothing: the order goes out priced off the chain row. A published one-sided or crossed answer is refused (R3), never priced off the stale ask.
4. One re-send (`LONG_TERM_ENTRY_RESENDS` = 1, `engine.py:613`) after a first order that the venue cancelled with no fill, when at least `EXIT_RETRY_MIN_LEFT_S` (6 s, `engine.py:582`) of the cycle is left and the second look still shows it cancelled with no fill.

## 2.6 Exit ladder of a `long_term` lot, in rung order (`decide`, `paper_trading/risk/long_term_exits.py:683`)

`should_exit` (the shared ladder) is never called for these lots. All price tests use a FRESH PRINTED bid: the lower of the sellable and the printed bid, at most 30 s old (`ExitRules.trail_max_quote_age_s`, `exits.py`). Edge tests use `EDGE_TOLERANCE` 1e-9 (`long_term_exits.py:395`), so a bid exactly on a line counts.

| rung | line | rule | reason label |
|---|---|---|---|
| 1 | 721 | contract already expired (Eastern date) | `expiry` |
| 2 | 729 | no usable mark | `unpriceable` |
| 3 | 735 | event flatten: 0 to 3 calendar days (`long_term_event_flatten_lead_days`) before the next Tesla earnings or deliveries date, sell at a fresh bid whatever the P and L. Skipped for a lot opened today while `long_term_same_day_only` is true and `earnings_blackout_mode` is `same_day` | `long_term_event_flatten` |
| 4 | 759 | held `long_term_max_hold_days` (45) calendar days or more | `long_term_max_hold` |
| 5 | 781 | target: gain at or above `long_term_take_profit_fraction` (+15%) | `long_term_target` |
| 6 | 781 | stop: gain at or below `-long_term_stop_fraction` (-10%). With the second-reading rule on (the case here): a bid at or below `-long_term_stop_hard_fraction` (-15%) sells at once; otherwise sells when the PREVIOUS fresh reading of the same lot was also at or below -10%; a first reading is held. A lot opened before this process started, or a stale cycle, uses the plain stop or neither counts nor resets. | `long_term_stop` |
| 7 | 816 | same-day sale: due when the lot opened on an earlier Eastern day, or now is inside the flatten window (20 minutes before the close: 15:40 ET; 30 minutes on the two days before a release and on the day of an after-the-close release; 12:40 on a 13:00 close; `risk/exits.py:1220`). Sold at the fresh bid; offered as a must-fill (double concession). | `long_term_session_end` |
| 7a | 853 | profit floor: once a fresh bid has been at or above +10% (`long_term_profit_floor_arm`), the lot is sold at the first LATER fresh bid at or below +5% (`long_term_profit_floor_level`). Memory kept in the engine per lot; a restart forgets it. Always after the other rungs, so it only turns a HOLD into a sale. | `long_term_profit_floor` |
| close sale | 615 | in the last 10 minutes before the close (`STALE_SALE_LEAD_MIN`, line 270), a lot that is due and has no fresh bid (also a lot held by rung 3 or 4) is offered for sale off the last printed bid of TODAY's session, at a limit under it (must-fill, 6 ticks, deeper each declined cycle). Needs a known, non-negative quote age and a print from today. | `long_term_session_end_stale` |
| hold | 870 | none of the above | `hold` |

How a sale is priced (`risk/exits.py:2909`, `2929`): limit under the printed bid by `exit_first_concession_ticks` (3), doubled to 6 for must-fill reasons (`MUST_FILL_REASONS`, `exits.py:2872`: shared stop, trail, session end, expiry, unpriceable, `long_term_session_end`, `long_term_session_end_stale`); each declined cycle goes lower. `exit_retry_max_in_cycle` (1) allows one re-offer in the same cycle. Stop, target, floor and event flatten each keep the 3-tick concession.

Before the exit decision, a held `long_term` lot with no chain quote fresher than 30 s gets one batched read of its own contract (`held_read_mode` `act`, `held_read_keep_trying` true). A held lot that is requested by a Sell click is sold by the exit-only pass (`manual_close_fast_lane`).

## 2.7 Every `long_term_*` key

| key | value in force | source | line |
|---|---|---|---|
| `long_term_enabled` | True | row = default | config.py:1840 |
| `long_term_capital_dollars` | 2000.0 | row = default | config.py:1845 |
| `long_term_max_cost_per_contract` | 1000.0 | row = default | config.py:1848 |
| `long_term_min_dte` | 14 | row = default | config.py:1853 |
| `long_term_target_dte` | 28 | row = default | config.py:1854 |
| `long_term_max_dte` | 90 | row = default | config.py:1855 |
| `long_term_take_profit_fraction` | 0.15 | row = default | config.py:1858 |
| `long_term_stop_fraction` | 0.1 | row; default 0.2 | config.py:1868 |
| `long_term_max_hold_days` | 45 | row = default | config.py:1872 |
| `long_term_max_fires_per_day` | 10 | row = default | config.py:1877 |
| `long_term_event_flatten_lead_days` | 3 | row = default | config.py:1881 |
| `long_term_same_day_only` | True | row = default | config.py:1898 |
| `long_term_one_side_only` | True | row = default | config.py:1907 |
| `long_term_gate_first_shadow_enabled` | True | row = default | config.py:1916 |
| `long_term_entry_record_enabled` | True | row = default | config.py:1926 |
| `long_term_profit_floor_enabled` | True | row = default | config.py:1942 |
| `long_term_profit_floor_arm` | 0.1 | row = default | config.py:1943 |
| `long_term_profit_floor_level` | 0.05 | row; default 0.0 | config.py:1944 |
| `long_term_profit_floor_pause_min` | 15.0 | row = default | config.py:1953 |
| `long_term_session_end_stale_ok` | True | row = default | config.py:1966 |
| `long_term_max_stops_per_day` | 0 | row = default | config.py:1979 |
| `long_term_pause_after_stop_min` | 0.0 | row = default | config.py:1980 |
| `long_term_first_entry_min` | 20.0 | row = default | config.py:1992 |
| `long_term_stop_second_reading` | True | row = default | config.py:2004 |
| `long_term_stop_hard_fraction` | 0.15 | row = default | config.py:2005 |
| `long_term_entry_read_mode` | 'read_resend' | row = default | config.py:2018 |
| `long_term_mode` | 'act' | row = default | config.py:2055 |

Bounds the reader enforces (`long_term.py:227`): capital 0 to 5000; max cost 10 to 5000; min DTE 1 to 120; target DTE 14 to 90; max DTE 14 to 120; stop 0.10 to 0.50; max hold 14 to 90; event lead 1 to 10; floor arm 0.03 to 0.30; floor level 0.0 to 0.10; floor pause 0 to 60; stop count 0 to 10; stop pause 0 to 60; first entry 1 to 60; hard stop 0.10 to 0.50. A bad value falls back to the shipped default with one log line.

Rules that switch themselves off: the stop second-reading rule reads OFF when the hard line is not above the stop (`stop_second_reading_from_config`, `long_term.py:411`). The floor reads OFF when its level is not below its arm (`profit_floor_from_config`, `long_term.py:365`).

---

# 3. The shared exit ladder (`should_exit`, `risk/exits.py:2127`)

Applies to every lot that is not a `long_term` lot: lots of `opening_drive`, `macd_rsi`, `signal_desk`, a fill found at the venue with no strategy name, and a lot bought by hand. Today no such lot is opened by a shadow strategy (they are not submitted). It is also the ladder the Strategy Lab, the exit arms and the replays use. `ExitRules` is built in `app.py:13499` from these keys.

Rung order (line numbers are comments in `should_exit`):

| step | line | rule |
|---|---|---|
| 0 | 2296 | a naive clock is an error |
| 1 | 2305 | contract already expired: `expiry` |
| 2 | 2331 | no usable mark: `unpriceable` |
| 3 | 2350 | DTE floor: a contract with fewer than `min_dte_to_hold` (1) day left, close to the bell: `expiry` (`expiry_close_before_end_min` 30) |
| 4 | 2367 | session end: `close_before_end_min` (20 minutes; +10 before a release) before the close: `session_end` |
| 5 | 2372 | target `target_fraction` (0.50 of premium); quick profit (`quick_profit_enabled` true): sell at a fresh printed bid at paid + max($12, 4% of price paid x 100); stop at `stop_fraction` (0.25) measured on the sellable bid |
| 5b | 2483 | give-back: after a fresh bid has been $5 (`giveback_gate_dollars`) above the price paid, sell when the fresh bid is at least max(two ticks, 25% (`giveback_fraction`) of the peak gain) below the highest bid and still at or above the price paid |
| 5c | 2529 | MACD/RSI indicator exit, for `macd_rsi` lots only, IN PROFIT only |
| 6 | 2583 | trailing stop (`exit_trailing_enabled` true): volatility-scaled, `trail_k` 2.0, window 15 min, needs 30 samples, quote at most 30 s old and spread at most 5% |
| 7 | 2626 | chart trend exit (`exit_trend_mode` `act`): closed 1-minute bars break their own 10-bar channel against a lot IN PROFIT (never a loss) |
| 7b | 2702 | loser cut (`loser_cut_enabled` false: OFF) |
| 8 | 2745 | decay: theta spent at or over `theta_budget` (0.20); unreadable theta is charged at the assumed worst case 1.188 a day |
| 9 | 2781 | hard clock `max_hold_hours` (1.0 hour); a lot the trend favours is held to the ceiling 4.0 hours |

| key | value in force | source | line |
|---|---|---|---|
| `stop_fraction` | 0.25 | row = default | config.py:724 |
| `target_friction_multiple` | 4.0 | row = default | config.py:534 |
| `quick_profit_enabled` | True | row = default | config.py:535 |
| `quick_profit_dollars` | 12.0 | row = default | config.py:536 |
| `quick_profit_fraction` | 0.04 | row = default | config.py:548 |
| `max_hold_hours` | 1.0 | row = default | config.py:549 |
| `reentry_after_profit_cooloff_minutes` | 15.0 | row = default | config.py:556 |
| `giveback_enabled` | True | row = default | config.py:728 |
| `giveback_gate_dollars` | 5.0 | row = default | config.py:729 |
| `giveback_fraction` | 0.25 | row = default | config.py:730 |
| `exit_trailing_enabled` | True | row = default | config.py:1014 |
| `exit_trend_mode` | 'act' | row = default | config.py:1043 |
| `loser_cut_enabled` | False | row = default | config.py:725 |
| `loser_cut_minutes` | 10.0 | row = default | config.py:726 |
| `loser_cut_reach_dollars` | 5.0 | row = default | config.py:727 |
| `exit_first_concession_ticks` | 3 | row = default | config.py:760 |
| `exit_retry_max_in_cycle` | 1 | row = default | config.py:761 |
| `expiry_close_before_end_min` | 30.0 | row = default | config.py:821 |
| `cycle_seconds` | 60 | row = default | config.py:829 |
| `protective_orders_enabled` | False | row = default | config.py:975 |
| `exit_arms_enabled` | False | row = default | config.py:1062 |
| `exit_arms_shadow_enabled` | True | row = default | config.py:1083 |

`exit_arms_enabled` is forced to equal `exit_arms_shadow_enabled` at boot (`app.py:12257`), so it reads true in force whatever the row says.

---

# 4. Risk rules R1 to R23

All rules run for every candidate; none stops at the first failure (`evaluate`, `risk/rules.py:1589`). Order in `RULES` (`rules.py:1563`): R13, R8, R12, R9, R3, R1, R2, R4, R5, R6, R7, R10, R11, R17, R18, R15, R16, R14, R20, R21, R22, R23. There is no R19: it was removed with the model layer.

| rule | what it refuses | keys read (value in force) | line |
|---|---|---|---|
| R1 | a spread on a cash account; a spread with equity under $2,000 | `account_type` margin; floor 2000 typed in code | 117 |
| R2 | a position over its cap. For `long_term`: cost over `long_term_max_cost_per_contract` ($1,000), holding plus this order. For others: over `max_position_fraction` (0.40) of the sizing base, capped at `max_cost_per_contract` ($1,500). Also refuses all entries when the capital record cannot be read. | as named | 191 |
| R3 | liquidity, every leg: no two-sided quote; mid below `min_premium` ($0.50); spread over `max_spread_fraction` (5% of mid); open interest below `min_open_interest` (200) or unknown | as named | 360 |
| R4 | a single leg with absolute delta outside `single_leg_delta_min`..`max` (0.08 to 0.65) | as named | 415 |
| R5 | a spread width outside `spread_width_min`..`max` (15 to 30); no effect on single legs | as named | 453 |
| R6 | cost gate: target must be at least `target_friction_multiple` (4) x round-trip friction. Target for a normal single long leg: the least of the stated target, the ladder's +50% and the quick-profit tier max($12, 4%). For `long_term`: its own `long_term_take_profit_fraction` x ask x 100, so the spread may be at most 15% / 4 = 3.75% of the ask. | as named | 480, `risk/cost_gate.py:202` |
| R7 | day's bid-ask spend over `daily_friction_budget_fraction` (5%) of the lesser of equity and `capital`. NOT enforced for a `long_term` BUY while `paper_friction_budget_enabled` is false and its tier is not shadow (`engine.py:9599`) | as named | 567 |
| R8 | anything but a finite positive limit order of positive quantity | none | 654 |
| R9 | stale inputs: spot older than the book by more than `max_underlying_staleness_s` (120 s); chain older than `max_chain_staleness_s` (1200 in row, clamped to 300 at boot, `app.py:12247`); non-finite ages | as named | 691 |
| R10 | a front-month IV kink at or above 0.15 (code default, no key in `DEFAULTS`) | `event_iv_kink_threshold` not in DEFAULTS | 798 |
| R11 | opening a contract that expires today after `expiry_no_open_after` (15:00; minus 3 hours on a half day) | as named | 896 |
| R12 | an uncovered short leg | none | 922 |
| R13 | any order outside the regular session | exchange calendar | 932 |
| R14 | cost over buying power; or a margin deficit | account state | 1324 |
| R15 | more than `max_concurrent_positions` (5) open; or exposure above `max_total_exposure_fraction` (0.95) of equity | as named | 1292 |
| R16 | operator limits, for NON-`long_term` intents only (`long_term` returns ok at once): contract cost over `max_cost_per_contract` ($1,500); today's spend over `daily_trading_budget` ($1,500); trades today at `max_trades_per_day` (15) | as named | 941 |
| R17 | no premium across a Tesla report. Refuses inside an earnings or deliveries window; inside a macro window; when the earnings calendar cannot answer; and a contract whose expiry is on or after the next earnings date. Same-day mode (`earnings_blackout_mode` `same_day`): on a report day after the close there is no new position after 14:00 ET, and the contract-spans-the-report test is lifted. | `earnings_blackout_mode`, `deliveries_blackout_intraday` true | 1353 |
| R18 | buying an option that expires today | none | 1527 |
| R20 | a `long_term` entry when `long_term_trades_today` is at `long_term_max_fires_per_day` (10) | as named | 1031 |
| R21 | a `long_term` entry when open `long_term` cost plus this cost exceeds `long_term_capital_dollars` ($2,000); 0 means no envelope | as named | 1061 |
| R22 | a `long_term` buy of one right (call or put) while a `long_term` lot of the other right is open; unknown side refuses | `long_term_one_side_only` true | 1136 |
| R23 | a `long_term` buy before the exchange open plus `long_term_first_entry_min` (20) minutes: before 09:50 ET | as named | 1241 |

R17 event windows (`data/events.py`): earnings keep a day window (3 days before to 1 day after: `blackout_days_before=3` on the Q3 2026, Q4 2026 and Q1 2027 rows; the field default is 2). Deliveries refuse from the release minute for a short window (`_DELIVERIES_BEFORE` 0; the comment says 30 minutes). Macro rows (`events.py:429`): FOMC statement 14:00 ET refuses 13:30 to 15:30; CPI and jobs 08:30 ET refuse 08:00 to 09:00. On 5 Dec 2026 the next rows are: FOMC 9 Dec, CPI 10 Dec; Q4 2026 deliveries is dated Sat 2 Jan 2027 09:01 (a guess), Q4 2026 earnings Wed 27 Jan 2027 16:05 (unconfirmed). From 28 Jan 2027 16:06 the earnings calendar cannot answer and R17 refuses every entry unless a person replaces the guess (`events.py:636`). The macro calendar alarm for the jobs report has been stale since 4 Dec 2026 08:30 ET; it writes a log line, per CLAUDE.md it refuses nothing. Not verified in code here.

Halts (outside R1 to R23): the kill switch, the drawdown halt and the two-losing-days halt are all OFF on paper: `paper_loss_halts_enabled` false. The same switch row exists for R7 (`paper_friction_budget_enabled` false). A halt FILE that is armed is ignored while the switch is false (`engine.py:8206`, `8256`, `8339`).

| key | value in force | source | line |
|---|---|---|---|
| `max_trades_per_day` | 15 | row = default | config.py:339 |
| `max_cost_per_contract` | 1500.0 | row = default | config.py:359 |
| `daily_trading_budget` | 1500.0 | row = default | config.py:302 |
| `max_position_fraction` | 0.4 | row = default | config.py:376 |
| `max_total_exposure_fraction` | 0.95 | row = default | config.py:447 |
| `max_concurrent_positions` | 5 | row = default | config.py:420 |
| `min_premium` | 0.5 | row = default | config.py:456 |
| `max_spread_fraction` | 0.05 | row = default | config.py:457 |
| `min_open_interest` | 200 | row = default | config.py:458 |
| `single_leg_delta_min` | 0.08 | row = default | config.py:465 |
| `single_leg_delta_max` | 0.65 | row = default | config.py:466 |
| `spread_width_min` | 15.0 | row = default | config.py:467 |
| `spread_width_max` | 30.0 | row = default | config.py:468 |
| `daily_friction_budget_fraction` | 0.05 | row = default | config.py:811 |
| `max_underlying_staleness_s` | 120 | row = default | config.py:813 |
| `max_chain_staleness_s` | 1200 | row = default | config.py:814 |
| `expiry_no_open_after` | '15:00' | row = default | config.py:816 |
| `account_type` | 'margin' | row = default | config.py:217 |
| `earnings_blackout_mode` | 'same_day' | row = default | config.py:1383 |
| `deliveries_blackout_intraday` | True | row = default | config.py:1367 |
| `paper_loss_halts_enabled` | False | row = default | config.py:1337 |
| `paper_friction_budget_enabled` | False | row = default | config.py:1338 |
| `kill_switch_daily_loss_fraction` | 0.5 | row = default | config.py:1281 |
| `drawdown_halt_fraction` | 0.8 | row = default | config.py:216 |
| `consecutive_loss_days` | 2 | default, no row | config.py:1307 |
| `consecutive_loss_day_fraction` | 0.1 | row = default | config.py:1301 |
| `max_dte` | 90 | row = default | config.py:481 |
| `chain_warm_max_dte` | 90 | row = default | config.py:487 |
| `option_book_max_dte` | 105 | row = default | config.py:2235 |

The three halt fractions and `consecutive_loss_days` are in force as numbers but do nothing while `paper_loss_halts_enabled` is false. (The host environment may set `consecutive_loss_days`; not verified.)

---

# 5. `opening_drive` (shadow)

Reading and proposer: `read_drive` (`shadow_learning/compute/opening_drive.py:1157`) and `_opening_drive_intents` (`app.py:7846`). A shadow intent runs R1 to R23 and is graded; it is not sent.

## 5.1 Entry rule

1. `opening_drive_enabled` true; `learning_mode` on; not a prod profile; money gate clear.
2. Window: open + `opening_drive_first_entry_min` (1.0) to open + `opening_drive_end_min` (360): 09:31 to 15:30 ET. A 13:00 close ends the window at the earlier engine limit (the page label says 12:39; the reading itself is not clamped; see CLAUDE.md box #90).
3. Official open price from the bar stamped at the open; latest print at most `opening_drive_max_bar_age_s` (780 s) old.
4. `move = (last - open) / open`. Fires when `abs(move) >= opening_drive_move_threshold` (0.0015). Up: call. Down: put.
5. Chart gate (`chart_gate_enabled` true, `chart_gate_mode` `record`): once the move clears, the five-minute chart is read from closed bars: MACD(12,26,9) histogram has the move's sign and has not shrunk; last close on the move's side of its EMA (`chart_gate_ema_period` 20); RSI(14) not above `chart_gate_rsi_ceiling` (75) going up or below `chart_gate_rsi_floor` (25) going down. In `record` mode the verdict is recorded and NEVER turns a fire into a refusal. It only shortens the re-fire wait (below).
6. Re-fire limits (`OpeningDriveLog.blocked`, `opening_drive.py:755`): at most `opening_drive_max_fires_per_day` (15) fires a day; a re-fire waits `drive_refire_min_gap_min` (1.0 min), or the smaller of that and `drive_refire_gap_chart_agrees_min` (10) when the chart agrees; the move must have changed by `drive_refire_min_move_change` (0.003), or `drive_refire_min_move_change_when_chart_agrees` (0.0015) when it agrees, and with `drive_refire_directional` true on the same side it must extend away from the open.

## 5.2 Confidence gate (the drive lock)

Before a contract is chosen, `earned_confidence` (`learning/earned.py`) is computed from the drive's recorded real-fill record: the prior is `OPENING_DRIVE_CONFIDENCE` 0.55 below 30 independent windows; at 30 windows or more it is judged against `drive_break_even` (0.70, code default, no row) and a path judged and refused stays refused below the floor (`judged_at_floor`). If `min(earned, capability ceiling) < learning_act_threshold` (0.33) and `opening_drive_earn_back_override` is false, the cycle is refused and a what-if row is staged (`app.py:8044`). Per CLAUDE.md the drive's record at 21 Nov was 31 windows, 10 right, earned 0.186, so it is refused. Not re-checked now (the lessons file was not read).

## 5.3 Contract pick (`select_contract`, `compute/contract_selection.py:752`)

Hard constraints first: days to expiry from `MIN_DTE` 1 to `max_dte`; side; liquidity (R3's constants); delta band 0.08 to 0.65; budget = `opening_drive_budget_share` (1.0) x min(sizing capital x `max_position_fraction`, `max_cost_per_contract`); R6's friction line; entry decay ceiling (a contract decaying faster than `theta_budget` x 6.5 / `entry_decay_horizon_hours` of its premium a day is refused: horizon 1.0 hour gives 130% a day); rich-expiry skip (an expiry whose implied volatility is more than `opening_drive_rich_premium_max` (0.09) over realised is skipped, falls to the next). Not held, not on a cool-off. Among survivors, expiries nearest first, the HIGHEST delta wins. Quantity 1, scaled by the capability level (`sized_for_level`). Limit: `entry_limit` (freshness-corrected ask).

## 5.4 Exits for a drive lot

The shared ladder (section 3), with the drive's lots eligible for the give-back and trend rungs. Entry arms N0, L1 and L2 (the contract each would take with the cost gate, spread rule or rich skip lifted) are staged once a session and direction, also while the confidence gate refuses (`shadow_arms_enabled`).

| key | value in force | source | line |
|---|---|---|---|
| `entry_decay_horizon_hours` | 1.0 | row = default | config.py:590 |
| `opening_drive_rich_premium_max` | 0.09 | row = default | config.py:625 |
| `learning_act_threshold` | 0.33 | row = default | config.py:1207 |
| `chart_cap` | 0.35 | row = default | config.py:1230 |
| `opening_drive_enabled` | True | row = default | config.py:1348 |
| `trend_strength_enabled` | True | row = default | config.py:1357 |
| `opening_drive_first_entry_min` | 1.0 | row = default | config.py:1427 |
| `opening_drive_end_min` | 360.0 | row = default | config.py:1451 |
| `opening_drive_move_threshold` | 0.0015 | row = default | config.py:1480 |
| `opening_drive_budget_share` | 1.0 | row = default | config.py:1495 |
| `opening_drive_max_bar_age_s` | 780.0 | row = default | config.py:1513 |
| `opening_drive_max_fires_per_day` | 15 | row = default | config.py:1582 |
| `drive_refire_min_gap_min` | 1.0 | row = default | config.py:1630 |
| `chart_gate_enabled` | True | row = default | config.py:1656 |
| `chart_gate_mode` | 'record' | row = default | config.py:1668 |
| `chart_gate_rsi_ceiling` | 75.0 | row = default | config.py:1670 |
| `chart_gate_rsi_floor` | 25.0 | row = default | config.py:1671 |
| `chart_gate_ema_period` | 20.0 | row = default | config.py:1675 |
| `drive_refire_gap_chart_agrees_min` | 10.0 | row = default | config.py:1680 |
| `drive_refire_min_move_change` | 0.003 | row = default | config.py:1691 |
| `drive_refire_min_move_change_when_chart_agrees` | 0.0015 | row = default | config.py:1699 |
| `drive_refire_directional` | True | row = default | config.py:1710 |
| `opening_drive_mode` | 'shadow' | row = default | config.py:2052 |
| `shadow_rich_lifted_enabled` | True | row = default | config.py:2266 |
| `shadow_rich_lifted_max_rows_per_day` | 600 | row = default | config.py:2269 |
| `shadow_arms_enabled` | True | row = default | config.py:2279 |
| `shadow_arms_max_rows_per_day` | 6 | row = default | config.py:2282 |
| `shadow_confidence_refusal_enabled` | True | row = default | config.py:2292 |
| `shadow_confidence_refusal_max_rows_per_day` | 400 | row; default 100 | config.py:2297 |
| `opening_drive_earn_back_override` | False | row = default | config.py:2652 |

---

# 6. `macd_rsi` (shadow)

Rule: `evaluate_bars` (`shadow_learning/compute/macd_rsi.py:553`), proposer `_macd_rsi_intents` (`app.py:8665`). On the newest CLOSED five-minute bar (bars aggregated from one-minute final bars):

- CALL: RSI(14) at or under `macd_rsi_rsi_low` (44.3 in force; default 30) AND MACD(12,26,9) histogram under zero AND it has just turned up (`h[t] > h[t-1]` and `h[t-1] <= h[t-2]`).
- PUT: RSI at or over `macd_rsi_rsi_high` (55 in force; default 70), histogram over zero and just turned down.
- Flat filter: ADX(14) under `macd_rsi_adx_flat` (5 in force; default 20): signal ignored (`flat-ignored`).
- Window: bar closes from open + `macd_rsi_first_signal_min` (5: 09:35) to open + `macd_rsi_last_signal_min` (385 in force, clamped to the session close; default 330). A signal older than one bar (300 s) is dropped. Holes, warm-up under 180 bars and stale bars each give a recorded non-signal.
- Fires: at most `macd_rsi_max_fires_per_day` (15 in force; code bound 15; default 10); cool-off between fires `macd_rsi_cooloff_min` (0 in force; default 15).
- Contract: the drive's selection, with expiries at least `macd_rsi_min_dte` (5) days out.
- Exits for a MACD/RSI lot: shared ladder with `macd_rsi_take_profit_dollars` ($30) replacing the $12 tier for these lots, the indicator exit (`macd_rsi_indicator_exit_enabled` true: CALL lot sold in profit when RSI crosses back up through `macd_rsi_rsi_exit` (50) or the histogram turns down on a bar closed after the fill; PUT mirrored).
- Confidence is the constant `MACD_RSI_CONFIDENCE` 0.55.
- Watcher (`macd_rsi_watch_enabled` true): records TSLA's five-minute readings and a pre-market look, record only, TSLA only. A shadow profile `learned_15m` reads the bot's own tape. The 12 `macd_rsi_spy_*` and `macd_rsi_qqq_*` rows are retired dials, all 0.0, read by nothing.

| key | value in force | source | line |
|---|---|---|---|
| `macd_rsi_enabled` | True | row = default | config.py:1740 |
| `macd_rsi_indicator_exit_enabled` | True | row = default | config.py:1746 |
| `macd_rsi_rsi_low` | 44.3 | row; default 30.0 | config.py:1752 |
| `macd_rsi_rsi_high` | 55.0 | row; default 70.0 | config.py:1753 |
| `macd_rsi_rsi_exit` | 50.0 | row = default | config.py:1754 |
| `macd_rsi_adx_flat` | 5.0 | row; default 20.0 | config.py:1755 |
| `macd_rsi_first_signal_min` | 5.0 | row = default | config.py:1761 |
| `macd_rsi_last_signal_min` | 385.0 | row; default 330.0 | config.py:1762 |
| `macd_rsi_max_fires_per_day` | 15 | row; default 10 | config.py:1775 |
| `macd_rsi_cooloff_min` | 0.0 | row; default 15.0 | config.py:1778 |
| `macd_rsi_take_profit_dollars` | 30.0 | row = default | config.py:1786 |
| `macd_rsi_min_dte` | 5 | row = default | config.py:1794 |
| `macd_rsi_mode` | 'shadow' | row = default | config.py:2053 |
| `macd_rsi_watch_enabled` | True | row = default | config.py:2075 |
| `macd_rsi_watch_target_bp` | 15.0 | row = default | config.py:2079 |
| `macd_rsi_watch_stop_bp` | 15.0 | row = default | config.py:2080 |
| `macd_rsi_watch_cooloff_min` | 15.0 | row = default | config.py:2081 |
| `macd_rsi_spy_rsi_low` | 0.0 | row = default | config.py:2087 |
| `macd_rsi_spy_rsi_high` | 0.0 | row = default | config.py:2088 |
| `macd_rsi_spy_rsi_exit` | 0.0 | row = default | config.py:2089 |
| `macd_rsi_spy_adx_flat` | 0.0 | row = default | config.py:2090 |
| `macd_rsi_spy_first_signal_min` | 0.0 | row = default | config.py:2091 |
| `macd_rsi_spy_last_signal_min` | 0.0 | row = default | config.py:2092 |
| `macd_rsi_qqq_rsi_low` | 0.0 | row = default | config.py:2093 |
| `macd_rsi_qqq_rsi_high` | 0.0 | row = default | config.py:2094 |
| `macd_rsi_qqq_rsi_exit` | 0.0 | row = default | config.py:2095 |
| `macd_rsi_qqq_adx_flat` | 0.0 | row = default | config.py:2096 |
| `macd_rsi_qqq_first_signal_min` | 0.0 | row = default | config.py:2097 |
| `macd_rsi_qqq_last_signal_min` | 0.0 | row = default | config.py:2098 |

---

# 7. `signal_desk` (shadow) and the untagged news path

## 7.1 Signal desk (`propose_signal_desk`, `shadow_learning/compute/signal_desk.py:211`)

`signal_desk_enabled` true. Five signals (`LIVE_SIGNALS`; `clock` is excluded), each with a mirror `<name>_inverted` that takes the opposite side. Each signal's own switch is true. Readings (`shadow_learning/research/lab_signals.py`):

| signal | reading |
|---|---|
| `conviction` | the desk's combined reading (news path and chart path, whichever is stronger, under the chart cap) |
| `momentum` | the chart alone, when momentum and extension agree (strict: rising and overbought, or falling and oversold) |
| `mean_reversion` | RSI at or under `signal_desk_mean_reversion_rsi_low` (45 in force; default 30) reads up; at or over `..._high` (55 in force; default 70) reads down; needs a tradeable data accuracy |
| `macd_cross` | a fresh MACD histogram sign change, in the direction of the cross; strength = min(0.75, `signal_desk_macd_cross_floor` (0.20) + min(1, histogram) x 0.55) |
| `negative_gamma` | `momentum`, only while dealers are in negative gamma and a flip level exists |

Per reading: the actable confidence (chart-carried readings are held at the chart cap) must reach `learning_act_threshold` (0.33) to clear. A cleared reading gets the same contract path (`rank_contracts`, `apply_volatility`, `reprice`, `entry_limit`, R6 gate) and size scaling, and is held by a same-direction re-fire gap of `signal_desk_refire_min_gap_min` (30). A reading under the bar but at or over `signal_desk_shadow_act_threshold` (0.08) on the contract score is recorded as a what-if row only (`signal_desk_shadow_bar_enabled` true; daily ceiling `shadow_signal_desk_max_rows_per_day` 400). The desk is shadow, so nothing is sent.

| key | value in force | source | line |
|---|---|---|---|
| `signal_desk_refire_min_gap_min` | 30.0 | row = default | config.py:1636 |
| `signal_desk_mean_reversion_rsi_low` | 45.0 | row; default 30.0 | config.py:1801 |
| `signal_desk_mean_reversion_rsi_high` | 55.0 | row; default 70.0 | config.py:1802 |
| `signal_desk_macd_cross_floor` | 0.2 | row = default | config.py:1803 |
| `signal_desk_mode` | 'shadow' | row = default | config.py:2054 |
| `signal_desk_enabled` | True | row = default | config.py:2123 |
| `signal_desk_conviction_enabled` | True | row = default | config.py:2136 |
| `signal_desk_momentum_enabled` | True | row = default | config.py:2137 |
| `signal_desk_mean_reversion_enabled` | True | row = default | config.py:2138 |
| `signal_desk_macd_cross_enabled` | True | row = default | config.py:2139 |
| `signal_desk_negative_gamma_enabled` | True | row = default | config.py:2140 |
| `signal_desk_shadow_bar_enabled` | True | row = default | config.py:2312 |
| `signal_desk_shadow_act_threshold` | 0.08 | row = default | config.py:2319 |
| `shadow_signal_desk_max_rows_per_day` | 400 | row = default | config.py:2323 |

## 7.2 The untagged news / chart path (`_make_proposer`, `app.py:10285`)

The score is `conviction x flow x precedent x chart x data quality`. Conviction is the strongest of the independent evidence paths: a corroborated news story (`news_cluster_enabled`) or a chart with momentum and extension agreeing. `news_cluster_enabled` is FALSE in the row (default true), so the news-scoring loop is skipped and the direction comes from the structural reading, then the chart alone. The contract score is compared with `learning_act_threshold` (0.33). `decision_levels` (`app.py:10255`) gives the chart cap: `chart_cap` 0.35, but with money at risk (dry run off) it is the lesser of that and `CHART_CAP_RATIO` (0.80, `compute/conviction.py:102`) x 0.33 = 0.264, so a chart-only reading cannot act. With dry run on the cap is 1.0. This path is not tier-gated. In the ledger it has produced no proposer buy (per CLAUDE.md, 26 Nov: two untagged orders ever, both found at the venue by the reconcile). Not re-checked now.

| key | value in force | source | line |
|---|---|---|---|
| `news_cluster_enabled` | False | row; default True | config.py:2524 |
| `news_persistence_enabled` | True | row = default | config.py:2461 |
| `news_widened_direction_enabled` | False | default, no row | config.py:2493 |
| `news_max_concurrency` | 8 | row = default | config.py:932 |
| `news_stage_deadline_s` | 5.0 | row = default | config.py:933 |
| `news_poll_seconds` | 60 | default, no row | config.py:908 |
| `chain_poll_seconds` | 120 | default, no row | config.py:907 |
| `learning_act_threshold` | 0.33 | row = default | config.py:1207 |
| `chart_cap` | 0.35 | row = default | config.py:1230 |
| `deliveries_blackout_intraday` | True | row = default | config.py:1367 |
| `source_alpaca_enabled` | True | default, no row | config.py:2526 |
| `source_x_syndication_enabled` | True | default, no row | config.py:2527 |
| `source_google_news_enabled` | False | default, no row | config.py:2528 |

---

# 8. Record-only parts (nothing here places an order)

| part | what it does | switch (value) |
|---|---|---|
| Strategy Lab | simulated books on the internal simulator, each at $5,000 (`BOOK_CAPITAL`, `lab.py:195`): 15 signal books (`A_short`, `B_long`, `C_middle`, `D_momentum`, `F_macd`, `G_neggamma`, `H_lowbar`, `J_rsimacd_loose`, `K_wallavoid` and their inverted twins where they exist) and 12 scheduled books (`K0946_call`, `K1100_call`, `K1230_call`, `K1430_call`, `K0946_put`, `K1430_put`, `K0946_call_hold30m`, `K0946_call_hold3h`, `K1100_call_delta15`, `K1100_call_delta50`, `K1230_call_dte1_7`, `K1230_call_dte22_45`: 8 to 21 days, delta 0.25 to 0.45, hold one hour, cap $1,000, target and stop 35%). At most one open per cycle (`MAX_OPENS_PER_CYCLE`, `lab.py:1510`). | `lab_enabled` (true) |
| Exit arms (8, live shadow) | on every real lot, records what each arm would have done: `HOLD60` (60 trading minutes), `HOLD30`, `GB30C` (bid at or under 0.70 x the confirmed high), `MOM3` (underlying 3-minute change against the lot, or bid at or under 0.75 x the raw high), `TP8` (paid + $8), `CUT5` and `CUT10` (age 5 or 10 trading minutes, bid under paid, never reached paid + $5), `D7P5` (after paid + $5, the first reading below the previous). Offline only: `TP15`, `TP25`, `LK12_6`. `risk/exit_arms.py:250`. | `exit_arms_shadow_enabled` (true) |
| Drive entry arms | N0, L1, L2 (see 5.4) | `shadow_arms_enabled` (true), cap `shadow_arms_max_rows_per_day` (6) |
| Entry arms W0, W10, W15 | would waiting after the drive fires pay? Offline script, no schedule | none |
| Give-back and trend shadows for `long_term` | one record per open lot per cycle: what the give-back rung and the Donchian trend verdict would have said | always recorded |
| Gate-first walk | for each `long_term` pick, records the first contract in the live picker's order that passes every risk rule (up to 40 examined), live pick unchanged | `long_term_gate_first_shadow_enabled` (true) |
| VRP shadow | eight short-premium structures tracked each session: `short_straddle`, `short_strangle_16d`, `short_strangle_25d`, `bear_call_credit_spread`, `bull_put_credit_spread`, `iron_condor`, `iron_butterfly`, `cash_secured_put`, opened and resolved inside one session (`vrp_shadow.py:133`) | no switch found |
| Flip shadow (FLIP-A) | after a 1% move from the open, follow versus the opposite side at the half give-back, offline script `scripts/replay_flip_shadow.py` | none |
| Pre-market call | watch-only follow-the-gap rule with a news veto | `premarket_recorder_enabled` (FALSE) |
| Parameter tuner | after the close (`tuner_nightly` step, `app.py:2634`), proposes one step on the tunable keys: drive `opening_drive_move_threshold`; MACD/RSI RSI low, RSI high, ADX flat; desk MR RSI low, high, MACD floor; `long_term` stop, take-profit, target DTE (`tier_promotion.py:115`). Floor to propose: 20 independent trades. Never applies. | no switch found (not verified) |
| Shadow auto-promotion | the one mechanism that writes a live shadow settings row with no human step: a tested candidate value with 5 independent trades and a positive verdict. Shadow strategies only, never `long_term` | `shadow_auto_promotion_enabled` (true) |
| Drive earn-back readiness | after the close, reports whether the drive's shadow record meets 30 trades, 5 days, 80% win rate, average at least $0. Never writes | none; override `opening_drive_earn_back_override` false |
| Nightly rule loop | replays registered rule files on recorded books. Registered: 8 rules. Needs the operator's own launcher; whether it runs now: not verified | `rule_loop_enabled` (true) |
| Daily rule review | script run by hand after the close; proposes steps; applied only by `scripts/apply_shadow_step.py` after his approval | none |
| Learning archive | locked, versioned copies of the learning state files | `learning_archive_enabled` (true) |
| Post-mortem and capital events | records | `trade_postmortem_enabled`, `capital_events_enabled`, `capability_events_enabled` (true) |
| Option book recorder | records the chain | `option_book_enabled` (true) |

| key | value in force | source | line |
|---|---|---|---|
| `lab_enabled` | True | row = default | config.py:2151 |
| `shadow_loop_enabled` | True | row = default | config.py:2251 |
| `shadow_loop_top_n` | 5 | row = default | config.py:2256 |
| `signal_grading_enabled` | True | row = default | config.py:2192 |
| `signal_grading_horizon_min` | 5.0 | row = default | config.py:2201 |
| `shadow_auto_promotion_enabled` | True | row = default | config.py:2595 |
| `rule_loop_enabled` | True | row = default | config.py:2629 |
| `rule_promotion_gate_enabled` | True | row = default | config.py:2635 |
| `run_now_trigger_enabled` | True | row = default | config.py:2600 |
| `opening_drive_earn_back_override` | False | row = default | config.py:2652 |
| `premarket_recorder_enabled` | False | row = default | config.py:2442 |
| `option_book_enabled` | True | row = default | config.py:2214 |
| `option_book_min_abs_delta` | 0.02 | row = default | config.py:2225 |
| `option_book_max_abs_delta` | 0.7 | row = default | config.py:2226 |
| `option_book_compact_every` | 30 | row = default | config.py:2243 |
| `learning_archive_enabled` | True | row = default | config.py:2605 |
| `trade_postmortem_enabled` | True | row = default | config.py:2336 |
| `capital_events_enabled` | True | row = default | config.py:2379 |
| `capability_events_enabled` | True | row = default | config.py:2350 |

Retired keys that still sit in the settings table and are read by nothing: `llm_enabled`, `llm_daily_call_cap`, `llm_spend_ceiling_usd`, `llm_timeout_s`, `llm_cycle_budget_s`, `run_now_trigger_enabled`, `rule_promotion_gate_enabled`, `market_reading_enabled` (false), and the twelve `macd_rsi_spy_*` / `macd_rsi_qqq_*` dials (all 0.0). The model layer, the Apply and Reject routes and the SPY and QQQ lane were removed.

---

# 9. Money

| item | value | source |
|---|---|---|
| `capital` setting | 1000.0 | row = default (`config.py:199`) |
| Float in force | $2,000 (1000 + 520.25 + 479.75 from the capital ledger) | read 5 Dec 2026 from the ledger's `capital_event` table: deposit 52025 cents (14 Oct 2026) and 47975 cents (4 Nov 2026), `config_capital_cents` 100000 |
| `long_term_capital_dollars` (R21 envelope, fixed, not the float) | 2000.0 | row = default |
| `long_term_max_cost_per_contract` | 1000.0 | row = default |
| `long_term_max_fires_per_day` | 10 | row = default |
| `max_cost_per_contract` | 1500.0 | row = default (shared proposers) |
| `daily_trading_budget` | 1500.0 | row = default |
| `max_trades_per_day` | 15 | row = default |
| `max_position_fraction` | 0.40 | row = default |
| `max_total_exposure_fraction` | 0.95 | row = default |
| `max_concurrent_positions` | 5 | row = default |
| `daily_friction_budget_fraction` | 0.05 (R7; off for `long_term` buys) | row = default |
| Quantity | 1 contract for `long_term`, the drive and the desk; the capability level can only keep it at 1 or lower it to 0 where it may not open | code |
| `day_trade_policy` | `intraday_margin` | default, no row |
| Fees modelled | OCC 0.025, ORF 0.0125, TAF 0.00329 (sells), SEC 20.6 per million (sells), commission 0 per contract | defaults, no rows |

The $2,000 float and the $2,000 envelope are different numbers that happen to match: R21 reads the fixed `long_term_capital_dollars`; R14 and R15 read the account state. Sizing for non-`long_term` proposers follows the float in force (`_sizing_capital`); not verified at run time.

Prod ceilings (`PROD_CEILINGS`, `config.py:2901`) are not in force: they only lower values on a prod profile.

---

# 10. Every settings row that differs from its default

| key | row value | default |
|---|---|---|
| `long_term_stop_fraction` | 0.1 | 0.2 |
| `long_term_profit_floor_level` | 0.05 | 0.0 |
| `news_cluster_enabled` | False | True |
| `macd_rsi_rsi_low` | 44.3 | 30.0 |
| `macd_rsi_rsi_high` | 55.0 | 70.0 |
| `macd_rsi_adx_flat` | 5.0 | 20.0 |
| `macd_rsi_cooloff_min` | 0.0 | 15.0 |
| `macd_rsi_last_signal_min` | 385.0 | 330.0 |
| `macd_rsi_max_fires_per_day` | 15 | 10 |
| `signal_desk_mean_reversion_rsi_low` | 45.0 | 30.0 |
| `signal_desk_mean_reversion_rsi_high` | 55.0 | 70.0 |
| `shadow_confidence_refusal_max_rows_per_day` | 400 | 100 |

Ten of the twelve are on `ACKNOWLEDGED_SHADOW_ROWS` (`config.py:4458`: six `macd_rsi`, two desk, `shadow_confidence_refusal_max_rows_per_day`, `news_cluster_enabled`); the stop and the floor level are on `OPERATOR_SET_ROWS` (`config.py:4593`). So a bare `config_sync --apply` leaves them. Rows that EQUAL their default are 182 of 194, including all five mode rows, every `long_term_*` key except the stop and the floor level, and `exit_trend_mode` `act`.

Defaults with NO row (in force by default; 23 keys): `symbol` TSLA, `day_trade_policy`, the five fee keys, `chain_poll_seconds` 120, `news_poll_seconds` 60, `dry_run` True (see the note at the top), `learning_mode` True, `consecutive_loss_days` 2, `bind_host`, `data_dir`, `sqlite_path`, `supabase_url`, `parquet_dir`, `log_rotation_dir`, `databento_budget_usd` 100, `news_widened_direction_enabled` False, `source_alpaca_enabled` True, `source_x_syndication_enabled` True, `source_google_news_enabled` False. (Some of these are listed in the section tables above.)

---

# 11. Where CLAUDE.md and the code differ, or could not be matched

- CLAUDE.md names the exit arms "eight"; the code has eight live and three offline (consistent). The page's drive window label ends at 12:39 on a 13:00 close; `read_drive` itself still ends at open + 360 minutes (box #90 stays open per CLAUDE.md).
- `R10` threshold 0.15 and `drive_break_even` 0.70 are read with `config.get` defaults, not `DEFAULTS` keys.
- The chart cap ratio and the exact `affordable_cap` / sizing capital figures were not read to the line; the drive's dollar budget is stated as a formula, not a number.
- The profit floor's engine memory, the stop's reading memory and the lot clock are in the engine (`engine.py:4341`, `4355`); a restart loses them (CLAUDE.md says so; matches the code comments).
- The CLAUDE.md entries for the close sale (24 and 26 Nov) say the lead is ten minutes: code `STALE_SALE_LEAD_MIN = 10.0` (`long_term_exits.py:270`), match.
- Not verified: whether the nightly loop is installed; the live bot's restart time; which `TBOT_*` variables the host sets; the drive's current record; the capital ledger's events.
