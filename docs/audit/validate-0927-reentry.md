# Validation: the 2026-09-25 TSLA260930P00352500 double lot (plan step 54)

Read-only investigation. Sources: `src/tbot/**` (code, read at HEAD on
`base_tsla`), `logs/tbot.err.log` (2026-09-25 11:26-12:00 ET), the live ledger
`~/.trading-bot/tbot.sqlite3` (opened `mode=ro`), and
`~/.trading-bot/opening_drive.json`. No order was placed, cancelled or amended;
no process was signalled; no file other than this one was written.

## The sequence, with exact timestamps

| ET time | UTC (`order_events`) | Event |
|---|---|---|
| 11:26:09.639 | 15:26:09.639 | Opening drive decides BUY `TSLA260930P00352500`, move **-3.62%** from the 384.21 open. Order `44e02fd47c42f7e8c9b3438cebc069b8` submitted. No `decision` row is ever written for this attempt (see below). |
| 11:26:31 | — | `webull cancel of 44e02fd... failed: ... Read timed out (read timeout=2.0)` |
| 11:26:33 | — | `submit()` raises `BrokerError`; order enters `WebullBroker._unsettled`. Engine's cycle error: `submit: BrokerError: webull: order 44e02fd... was sent and its outcome is unknown`. |
| 11:27:18 - 11:32:16 | — | Every cycle: `no entry in TSLA260930P00352500: an earlier BUY on this contract was sent and its outcome is unknown ... no second order is sent` -- the unsettled-register entry gate, working as designed. |
| 11:33:11.226 | 15:33:11.226 | A **different** decision fires and fills: `entry\|2026-09-25\|TSLA260930P00350000:buy:1\|1\|0.89#0`, contract_id 114, move -3.39%. `_note_opening_drive` records this as today's fire in `opening_drive.json` (`at`=~11:33:11, `move`=-3.39%, `fires`=1). |
| 11:34:21 - 11:55:24 | — | Every cycle: `opening drive ... fired Nm ago and a re-entry needs 30m` (N counts up 1..22 from the 11:33:11 fire) -- the drive's own day-cooldown, now blocking on **time**, for any contract. |
| 11:56:07.849 | 15:56:07.849 | Venue fills order 44e02fd 1x352500 @ $0.87. |
| 11:56:20.168 | 15:56:20.168 (`recorded_at`) | `reconcile` settles the unsettled id: *"order 44e02fd... is settled after 30 reconcile(s) -- FILLED with 1 of 1 ... out of the unsettled register"*. `_book_discovered` books the fill under `venue-fill\|webull\|44e02fd...:0:1`. `_on_order` -> `_note_opening_drive` fires on this **discovered** order and **overwrites** today's `opening_drive.json` row: `occ_symbol=TSLA260930P00352500`, `move=-0.0362` (-3.62%, the *original* 11:26 reading carried in `order.intent.meta`), `at=order.intent.submitted_at` = **11:26:09.639** (not "now"), `fires` -> 2. |
| 11:56:22, 11:57:22 | — | `opening drive -3.40%/-3.40% from the open: the move is X% against -3.62% when it fired -- the same signal, not a new one (0.30% of change is needed)`. Because `at` was just back-dated to 11:26:09, the **time** gate (>=30m) is already satisfied (11:56 - 11:26 > 30m); only the **move-change** gate (>=0.30%) is now standing between the account and a second entry. |
| 11:58:16.611 | 15:58:16.611 | Move has recovered to -3.19% (TSLA bounced from ~370.3 to ~372.3-373.1). \|-3.19% - (-3.62%)\| = 0.43% >= 0.30% -> move gate clears. Time gate already clear. Opening drive fires again on the **same contract**, `TSLA260930P00352500`, decision `entry\|2026-09-25\|TSLA260930P00352500:buy:1\|1\|0.99#0`, order `2f3927c36acc71fb890ce1e0b2bd6ee7`. |
| 11:58:27.766 | 15:58:27.766 | Fills 1x352500 @ $0.83. Book now holds **2 lots** of `TSLA260930P00352500` (basis $87 + $83 = $170). |

## 1. Guards that could have stopped the 11:58 buy, with file:line

**a. Opening-drive re-entry/cooldown gate.**
`OpeningDriveLog.blocked()`, `src/tbot/compute/opening_drive.py:316-402`.
Two conditions, both required to let a re-fire through (comment at
`opening_drive.py:347-371`):
- TIME: `opening_drive.py:372-385` -- `since < min_gap_min` refuses
  ("fired {since:.0f}m ago and a re-entry needs {min_gap_min:.0f}m").
- MOVE: `opening_drive.py:387-401` -- the literal string
  `"the same signal, not a new one"` at `opening_drive.py:399-401`, gated on
  `min_move_change` (0.30% by default, `config.py:784`,
  `drive_refire_min_gap_min: 30.0`).

Called from `read_drive()` at `opening_drive.py:722-732`, fed by
`OpeningDriveLog.record()` at `opening_drive.py:404-435`, which is called from
`_note_opening_drive()`, `src/tbot/app.py:3354-3384`.

**b. Unsettled-order register (per contract+side).**
`WebullBroker._unsettled` / `_remember_unsettled` (`src/tbot/broker/webull.py:4322-4335`),
consulted through `unsettled_legs()` (`webull.py:4336-4356`) by the engine's
own entry gate, `Engine._lost_order_on()`
(`src/tbot/engine.py:3728-3807`, called from `engine.py:1517`). Cleared by
`_forget_unsettled` inside `_recover` (`webull.py:4263-4285`) once `reconcile`
(`webull.py:3713-3815`) settles the id via `_settle_unsettled`
(`webull.py:3859` onward).

**c. Per-position cap, R2.** `r2_max_position()`,
`src/tbot/risk/rules.py:162-237`, sizing off `_already_held_by_this_order` /
`_unmarked_basis` (`rules.py:131-159`), `max_position_fraction=0.25`
(`config.py:224`).

**d. Portfolio exposure cap, R15.** `r15_concurrent_exposure()`,
`src/tbot/risk/rules.py:807-836`; `max_concurrent_positions=5`
(`config.py:268`), `max_total_exposure_fraction=0.95`
(`config.py:295`) -- the paper/general defaults; no `.env` override of either
key was found.

There is no separate generic "already holding this exact contract, refuse a
duplicate entry" rule distinct from (a)-(d): the opening drive's "once
[-ish] a day" behaviour is entirely a property of (a); the desk paths have no
equivalent contract-level dedup, only the dollar caps (c)/(d) and the
unsettled register (b).

## 2. What each guard read, and whether it saw the 11:56 fill

**(b) Unsettled register -- saw it, correctly, and let go correctly.**
`unsettled_legs()` returns `(occ, side)` pairs still in `_unsettled` from
memory. It held `(TSLA260930P00352500, BUY)` from 11:26:33 through 11:56:20
(11:27-11:32 log lines: `no entry in TSLA260930P00352500 ...`). At 11:56:20,
`reconcile` read `list_order_open`/`list_order_history`, found the row FILLED,
and `_recover` called `_forget_unsettled`
(`webull.py:4285`) -- the pair left the set in the *same* cycle the fill was
booked. By design (`Engine._lost_order_on` docstring, `engine.py:3748-3751`):
*"if the lost order filled, those fills are booked by `_book_discovered`
before this is asked -- so the caps see them."* This is not a gap: the
register's job is "is the fate of this exact decision still unknown", and by
11:58 it was not.

**(c)/(d) R2 / R15 -- saw the fill, via the book.** `_book_discovered`
(`engine.py:1580-1694`) runs before the 11:58 candidate is scored, applying
the 11:56 fill through `Portfolio.apply_fill` under key
`venue-fill|webull|44e02fd...:0:1` (matches the `fill` table row exactly, see
below). `ctx.account.held_cost_by_occ` therefore already included the $87
basis at 11:58, so R2 measured the true stacked cost ($87 + $99 order =
$186 against the ask, filled at $83 giving $170 final), not the order alone.

**(a) The opening-drive day-cooldown -- did NOT see the fill as "now"; it saw
it as "11:26".** `_note_opening_drive()` (`app.py:3354-3384`) stamps the
record with:
```
at = order.intent.submitted_at or order.submitted_at
```
For the **discovered** order, `order.intent` is the *original* intent
`WebullBroker._remember_unsettled` captured at 11:26:09 (confirmed live: the
`order_events` row for `44e02fd...`, `event_type='filled'`, has
`occurred_at='2026-09-25T15:26:09.639093+00:00'` -- the original decision
clock -- and `recorded_at='2026-09-25T15:56:20.168711+00:00'` -- when it was
actually discovered; its `payload_json.meta` carries
`"drive": {"move": -0.0362...}` and `"headline": "...-3.62% from the open..."`,
i.e. the 11:26 reading, not an 11:56 one). So `drive_log.record()` at 11:56:20
wrote `at = 11:26:09`, not `at = 11:56:20`. `blocked()`'s TIME check then read
`since = 11:56:22 - 11:26:09 ≈ 30.2m >= 30m` -- **already satisfied**, purely
because the stamp was back-dated by the discovery path, not because 30
minutes had genuinely elapsed since the *decision that produced this specific
position* was recognised as filled. Log proof, verbatim: at 11:56:22 and
11:57:22 the refusal text is the MOVE line ("the move is -3.40% against
-3.62% when it fired -- the same signal, not a new one"), never the TIME line,
which is only possible if the TIME gate had already passed by 11:56:22.

Ledger proof of the numbers: `fill` table row for `44e02fd...`:
`filled_at='2026-09-25T15:56:07.849000+00:00'`, `price=0.87`,
`idempotency_key='venue-fill|webull|44e02fd47c42f7e8c9b3438cebc069b8:0:1'`.
`fill` row for the second lot: `order_id='2f3927c36acc71fb890ce1e0b2bd6ee7'`,
`filled_at='2026-09-25T15:58:27.766000+00:00'`, `price=0.83`,
`idempotency_key='entry|2026-09-25|TSLA260930P00352500:buy:1|1|0.99#0:0:1'`.
`decision` table: exactly one row for the 11:58 buy
(`entry|2026-09-25|TSLA260930P00352500:buy:1|1|0.99#0`, `as_of
2026-09-25T15:58:16.611678+00:00`, contract_id 121, limit 0.99, rationale
"opening drive -3.19% from the open..."); **zero** rows for the 11:26 attempt
on contract 121 in the 15:15-16:30 UTC window -- confirms the question's
premise that no `decision` row exists for order `44e02fd...`. The only
surviving record of that decision is the `order_events` row recorded at
11:56:20 (`event_type='filled'`), whose `payload_json.meta` is the sole place
the original 11:26 reading (`move=-0.0362`) still lives.

## 3. Verdict

**(b) -- a gap, but narrow and specific.** The 11:58 second lot was **not** a
genuinely new signal surviving an intact cooldown; it was let through because
the opening-drive's own re-entry cooldown (`OpeningDriveLog.blocked()`,
fed by `_note_opening_drive`, `app.py:3354`) time-stamps a fire from
`order.intent.submitted_at` -- the moment the *decision* was made -- rather
than from the moment the position was actually recognised as filled/booked.
For an ordinary same-cycle fill these are the same instant and the gate works
exactly as designed (as it did for the 11:33 fire). For a fill **discovered
late** by reconcile, after the unsettled register held the decision open for
30 minutes, the two moments diverge by exactly the register's own hold time --
and here that divergence (30m 11s) happened to be >= the cooldown's own 30m
threshold, so the discovery silently satisfied the time gate it should have
reset. The only thing left standing was the 0.30%-move-change test, which
ordinary intraday chop cleared two minutes later. The unsettled register (b)
and the dollar caps (c)/(d) worked exactly as designed and are not implicated:
(b) correctly held the contract for the 30 minutes its fate was actually
unknown and correctly released it the instant reconcile resolved it; (c)/(d)
correctly saw the newly-booked position (via `_book_discovered` running first)
and correctly allowed the stack because $170 is not close to either cap.

**Smallest test-first fix (not implemented, per instructions):** in
`_note_opening_drive` (`app.py:3354-3384`), stamp `OpeningDriveLog.record`'s
`at` with the time the fill was *recognised* (i.e. `dt.datetime.now(ET)` /
the reconcile cycle's `now`, or at minimum `order.filled_at`/
`order.submitted_at` for a `DiscoveredBooking`, never
`order.intent.submitted_at` when `order.discovered` is true) so a late
discovery cannot retroactively satisfy a cooldown it should instead be
*starting*. Regression test name:
`test_a_reconcile_discovered_fill_does_not_backdate_the_drive_cooldown`
-- construct an `_Unsettled` intent 40 minutes old, settle it as FILLED
through `_book_discovered`, and assert `OpeningDriveLog.blocked()` still
refuses a same-minute re-fire on the same contract at the *default*
`drive_refire_min_gap_min`, rather than reading the stale intent's decision
time as satisfying it.

**Severity: OPERATIONAL, not MONEY.** No stated risk rule was violated by
money moving the wrong way: R2 (25% per-position) and R15 (95% portfolio
exposure / 5 concurrent positions) were both read fresh against the
just-updated book at 11:58 and both correctly allowed the stack, because two
$0.83-0.87 lots on a ~$950-990 account is nowhere near either ceiling (see
Q4). The account is not overexposed and no rule "as stated" was broken; what
happened is that the lab strategy's own "once-ish per day, real cooldown
between fires" design intent was defeated by a bookkeeping detail in how a
late discovery timestamps itself, producing an extra $83 lab-budget entry on
a contract already held. This is exactly the class of defect CLAUDE.md's
"upstream and downstream in sync" and "state semantics, not recipes" rules
warn about: the register cleared correctly, the caps read the fresh book
correctly, but the one component that timestamps "when did this fire" used
the wrong clock for a state transition (decision -> late discovery) nobody
had exercised together before.

## 4. Were the 25% and portfolio caps respected with 2 lots?

**Yes, on both counts, evidenced from `account_snapshot`.**

- At 11:56:00 ET (`as_of 2026-09-25T15:56:00+00:00`): `equity=$975.24`,
  `cash=$726.24`.
- At 11:58:00 ET (`as_of 2026-09-25T15:58:00+00:00`, i.e. right after the
  second fill): `equity=$987.19`, `cash=$643.19`.

**R2 (25% per position, `max_position_fraction=0.25`, `config.py:224`):**
basis (`_unmarked_basis`, `rules.py:131-159`) is at most equity, so cap
<= 0.25 * $987.19 = **$246.80**. The two `TSLA260930P00352500` lots cost
$87.00 + $83.00 = **$170.00 total = 17.2% of equity** -- comfortably under
the cap, matching the question's own $170/$950 ~ 17.9% estimate.

**R15 (portfolio, `max_total_exposure_fraction=0.95`, `config.py:295`,
`max_concurrent_positions=5`, `config.py:268`):** `deployed = equity - cash`
= $987.19 - $643.19 = **$344.00 = 34.9% of equity**, against a **95%**
ceiling ($937.83) -- not close. Cash ($643.19) and buying power ($877.16 at
11:58) both stayed solidly positive, meaning the account was far from fully
deployed even counting every other open position (TSLA260930P00350000 x2,
TSLA260928C00395000, TSLA260925P00362500/357500/360000,
TSLA260925C00397500/400000/402500 all show fills/fees in this session's
reconcile reads). **UNVERIFIED:** the exact live count of *currently open*
positions at 11:58 against the `max_concurrent_positions=5` limit was not
independently reconstructed position-by-position (the `position` table holds
only current state, not a 2026-09-25 11:58 snapshot); several of the symbols
above may have already been closed by 11:58. Given deployed capital was only
35% of equity, R15's dollar test is not in doubt regardless.

## What was and was not directly verified

- Verified from the live ledger (`fill`, `order_events`, `decision`,
  `account_snapshot`, `option_contract` tables) and from
  `logs/tbot.err.log` 2026-09-25 11:26:00-12:02:00 ET, and from
  `~/.trading-bot/opening_drive.json`: the full timeline above, both orders'
  ids/prices/keys, the absence of a `decision` row for `44e02fd...`, the
  `order_events` payload proving the back-dated `at`/`move`, and the account
  snapshot equity/cash either side of 11:58.
- Verified from code at the cited file:line locations: the four guards'
  logic, `_note_opening_drive`'s use of `order.intent.submitted_at`, and the
  config defaults in force (`config.py`), with no `.env` override of the
  keys checked.
- **UNVERIFIED:** exact reconstructed count of open positions at 11:58:00 ET
  against `max_concurrent_positions=5` (dollar-based R15 test is verified
  and is not close to its ceiling regardless). Whether this exact gap
  (back-dated cooldown timestamp on a discovered fill) has recurred on any
  other date was not checked -- this audit is scoped to the one incident.
