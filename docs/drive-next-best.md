# The drive buys the best contract it can ADD, and its rich band is a dial (13 Oct 2026, DRIVE-NEXT-BEST)

**Two changes (round 1), and three more in round 2 (section 7).** The evidence is
`docs/audit/research/funnel-replay-2026-10-13.md` (section 5, rows 1 and 3); this page is the
semantics, the doors, the four things CLAUDE.md asks to be named, and what is NOT claimed.

## 1. A held contract is not a candidate for a second lot

**The mistake.** After a fill the drive re-fired and re-nominated the same top-delta contract.
R2 then refused `held + new > cap`: four R2 refusals on 13 Oct (13:47, 13:51, 13:52, 14:53),
three of them a re-buy of a contract already held at a loss ("would hold $184 ... ($101 already
plus $83 now), over 40% of equity ($130)"). Each spent the drive's single nomination on a
certain refusal while a second-best contract that passed every rule sat unexamined. With the
re-fire gap going to one minute (DRIVE-TRIGGER-015) it would have repeated every cycle.
CLAUDE.md: "Rank only what you can buy. Apply hard constraints before scoring, never after."

**The semantic, exactly.** (`tbot.compute.opening_drive.DriveFilter.not_held`, the last of the
eleven stages in `STAGES`.)

* A contract is *held* when the book carries an **open lot of that exact OCC symbol**
  (`Portfolio.open_positions`, the portfolio R2's `held_cost_by_occ` is built from, read at the
  start of the cycle by `tbot.compute.drive_next_best.held_contracts`).
* A held contract is **excluded from the candidate set before the highest delta is taken**. The
  drive proposes the best of the REST: the same expiry's next contract, then the next expiry's
  (the nearest-expiry-first walk is unchanged). When nothing else passes it proposes nothing and
  the refusal says why: `no candidate: the only candidate is already held (TSLA...)` (or `all N
  candidates are contracts the book already holds`). The words come from the funnel's own stage,
  so they cannot drift from the decision.
* It goes **further than R2 on purpose**: a second lot of one OCC is the same bet in double size
  (the 15 Sep stacking defect), so a held contract is excluded whether or not a second lot would
  fit the cap. Where the two differ is exactly where `held + new` would have fitted (a premium
  under about $0.60 at a $121 cap); there the drive now takes the next contract and R2 never
  sees the second lot. That is a decision, listed in section 6.
* **R2 is not loosened and not bypassed.** It still runs on every intent and is still the
  authority; the per-position cap is the number it was.
* **Narrower than a rule that "the position is open" would be.** Only the held OCC is excluded.
  A lot on another strike, expiry or right leaves the pick where it was
  (`test_a_held_contract_on_another_strike_excluded_the_top_candidate`).
* The signal desk already had this (`_candidate_universe` filter (c), "no room left in a held
  contract", R2's own arithmetic). The drive's path had none. The desk keeps its rule and is
  untouched.

**The four things that make it done.**

| | |
|---|---|
| writer | the engine's portfolio: every fill (`Portfolio.apply_fill`), the cycle that fills it, and the boot replay of the ledger (`rebuild_portfolio`); published as `DashboardState.portfolio` |
| reader | `app._opening_drive_intents` -> `held_contracts(state.portfolio)` -> `select_contract(held=...)` and `drive_funnel(held=...)`; once a cycle, before anything is ranked |
| visible | the refusal line (`/api/refusals`), the drive chip's `why` (`state.opening_drive`), and the funnel's counts, with the held stage named only when it removed something |
| restart | nothing is persisted: the set is derived from the portfolio the boot replays from the ledger, so a restart reads the same holdings (`test_the_held_set_was_read_from_a_different_book_than_r2s`) |
| per venue | one engine, one portfolio per process; the portfolio already refuses a fill from a second known venue (`VenueMismatch`), so "held" is "held on the venue this process trades". Not exercised with two venues: there is only one |

**An unreadable book is no exclusion** (the empty set, said at WARNING): R2 still refuses over
the cap with the book it reads itself, and refusing every nomination because a dashboard
attribute failed would be the larger harm. A cycle never raises.

## 2. The rich-expiry band is a dial of its own

**The finding.** On 13 Oct's recorded books the nearest legal expiry for the next session (Fri
16 Oct) read RICH on all 353 cycles: +7.0 to +12.7 points over the 28.7% realised baseline, +7.8
median at 09:31 to 10:00, against the +5 line. The skip drops a whole expiry with no fallback,
so on those books the drive buys nothing.

> **Superseded on the default (DEFAULT-BAND, 16 Oct 2026): paper's default is now 0.25, not 0.09,
> and a settings row below it is named at every boot as EITHER a rollback OR a copy round 2 seeded.
> The table below describes round 2; read `docs/default-band.md` for what is in force, the stale-row
> hazard and the deployment order (merge, clear `opening_drive_rich_premium_max` by name, start).**

**Round 1 built only the dial** (default 0.05); **round 2 made paper's default 0.09** by the
lead's decision (section 7). The table is the dial as it stood after round 2:

| | |
|---|---|
| key | `opening_drive_rich_premium_max` (a fraction: 0.05 is "+5 points") |
| default | **0.09 on paper** (a decision, section 7); **0.05 on prod**, the shared `volatility.FAIR_BAND`. At 0.05 every decision is byte-identical to d9185e5 / fab3a02 |
| bounds | 0.05 to 0.25, both doors (`config.RICH_BAND_RANGES`: `config_table.BOUNDS` for a row, `config.ENV_RANGES` for a `TBOT_*` line); outside is refused, not clamped |
| read by | the drive only (`drive_rich_band`, `DriveFilter.not_rich`, the funnel's nearest-miss text). `FAIR_BAND` is **not moved**: the desk, the scoring, R10 and the page read it |
| paper | one row (or `TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX`) and a restart: 0.09 clears every 09:31 to 10:00 cycle of 13 Oct (max +8.3), 0.13 the whole day |
| prod | **pinned at 0.05 through every door**: `PROD_CEILINGS` (a `min`: a LOWER band skips more, which is the safe side), applied after the environment AND after the settings table; a real-money venue's credentials force prod; the reader also refuses a hand-built `profile: prod` configuration. One test per door |
| rollback | **set** the row (or `TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX`) to 0.05, then restart. The built-in default is now the decision, so deleting the row re-seeds 0.09: the 0.05 row is a standing rollback row (`config.RICH_BAND_ROLLBACK`, `standing_rollback_rows`) that a bare `config_sync --apply` leaves. The key is new, so no old default can have seeded a stale 0.05; the boot line says when a host is running the rollback |
| boot | one line per boot: WARNING above +5 (paper's default), INFO at +5. The value, its source, and above 0.05 *plainly* that the drive WILL BUY an expiry the surface calls rich, with one worked example, the decision framing and no promise (section 3); at +5 on paper it says this host is running the ROLLBACK |
| page | the Switches panel's cost-gate block carries the same reading (`/api/switches` `cost_gate.rich_band`), and the refusal text prints the drive's own band |
| registry | **not** in the entry-arms registry hash, on purpose: the shadow passes no surface, so its picks cannot depend on it (`test_the_entry_arms_registry_cannot_see_the_rich_band`); if the shadow ever replays the surface that test fails until the key joins |

**What the dial can and cannot do.** It can only RELAX the skip: an expiry is still skipped when
the surface calls it RICH *and* its premium is over the band. A band below 0.05 reads as 0.05 (an
expiry is RICH only above it). An unusable value (NaN, outside the bounds, a bool, a string, a
prod profile) reads as 0.05 and is said once at ERROR.

**The refusal text now prints the band the drive applied.** It was `least rich +7.8 pts vs +5`
beside a drive that could be applying +9; it is now `16 Oct is +7.8 pts over realised, the band
is +5` (and `least rich: ...` when several expiries were skipped). Named test:
`test_a_rich_skip_reason_printed_the_wrong_band`.

## 3. What buying through a rich expiry pays, in one worked example

Arithmetic on **one** contract, taken from the funnel note's own section 4.7 (the highest-delta
affordable call at last close, `C390 d0.16 $1.16`, spread $0.03): spot $375.23, 2.27 calendar
days, 47% implied, session clock 0.74. Black-Scholes, zero rate:

| premium taken out | published IV points (premium / 0.74) | value | difference |
|---|---|---|---|
| none (the example's own 47%) | 0 | $1.09 a share | |
| +5 points (the shared line) | 6.8 | $0.66 | $43 a contract |
| +7.8 points (the median at the 13 Oct open) | 10.5 | $0.46 | $63 a contract |
| +9 points | 12.2 | $0.38 | $71 a contract |
| +13 points | 17.6 | $0.18 | $91 a contract |

Read it as "this much of what the contract costs is volatility the stock has not recently
delivered". It is a **relative-value reading, not a forecast**: trailing realised volatility does
not predict future realised volatility (`volatility.py` says so), the premium can persist or
close, and nothing here says the trade loses or wins. The boot line prints the +9/+13 version of
the row that applies. A wing contract's value is very convex in volatility, so the share of its
price that is volatility premium is large (about 40% at +5, 65% at +9); the same arithmetic on
a contract at the money is far smaller in proportion.

## 4. The drive measures a closed one-minute print, not a bar's high

The replay analyst's correction to the brief, recorded where the drive is documented: the drive
does **not** read "true from the first 5-minute bar". It measures the **last closed 1-minute
print** against the **official 09:30 open** (`read_drive`, `latest_print`); the 09:30 bar's high
does not count (13 Oct: its high was +0.40%, its close 372.36 = +0.05%, and the drive first
cleared +0.30% at 09:38:49 on a +0.34% print). The five-minute bars are read only by the chart
gate, from closed bars. A grep of `src/` and `docs/` for "first 5-minute bar" in drive text
found nothing that says otherwise, so no sentence needed correcting; the boot lines and the
`why` string ("... clears +/-0.30% on a webull 1m bar 1.5 minutes old") already say it.

## 5. What was verified, and how

See the hand-off report for the commands and outputs. In short: the named tests below each fail
with the mistake reinstated; the 1,200-book golden of the selection (`test_the_drive_selection_
was_unchanged_by_the_funnel`) and the funnel test pass unchanged in their assertions; a
differential of the picks against `integ/2026-10-13b` (d9185e5) on the repository's recorded books
and on the 13 Oct option book is byte-identical when nothing is held and differs, with a lot held,
only by the exclusion.

## 6. Not claimed, and decisions a reader should know were made

* **No profit is claimed**, and no edge. Excluding a held contract moves the drive to its next-
  best contract, which has a lower delta by construction and was never measured to do better.
* The exclusion is **stricter than R2**: a second lot that R2 would have allowed is no longer
  proposed (section 1). A reader who wants R2's arithmetic instead has the signal desk's filter
  (c) as the model.
* The band's paper default is a DECISION to pay for a richer expiry rather than sit out, not a
  measured gain (section 7). Prod stays at the old line.
* On a book where the second-best contract is of a different expiry, the walk is nearest-first,
  so the drive can move from a near expiry to a farther one because the near one's only
  candidate is held.
* Not verified: a second venue; the live drive on a session with a real held lot (none today);
  the page in a real browser (the served script was run in node against a fake DOM).

## Proposed CLAUDE.md paragraph (for the lead; this build does not edit CLAUDE.md)

Under section 4, after the DECAY-HORIZON note:

> *Next best, 2026-10-13 (DRIVE-NEXT-BEST):* the opening drive no longer re-nominates a
> contract the book already holds. A held OCC is excluded from the candidate set before the
> highest delta is taken (the last stage of the drive's filter), so the drive proposes the best
> contract it can ADD; when only the held one passes, the refusal says "the only candidate is
> already held". It is stricter than R2 (a second lot of one OCC is the same bet in double size);
> R2 is untouched. The rich-expiry skip has its own band, `opening_drive_rich_premium_max`
> (paper 0.09 by decision, prod 0.05 = the shared `FAIR_BAND`, bounds 0.05 to 0.25, read by the
> drive only, pinned at 0.05 on prod through every door): 13 Oct's recorded books, read as the
> next session's date, put the nearest legal expiry (16 Oct) over the line on 353 of 353 cycles
> (+7.0 to +12.7 points) and the skip has no fallback, so with the default the drive buys nothing
> there. Widening it is the operator's decision, not a measured improvement: at +9 points about
> $71 of a $109 wing contract is the volatility premium over realised (one worked example,
> Black-Scholes, no forecast). Rollback: clear the row, then restart. Detail:
> `docs/drive-next-best.md`.

## 7. Round 2 (13 Oct 2026, 23:00 ET): the rehearsal of tomorrow's open

Three changes, each from the rehearsal on f7b8c84 (the 13 Oct recorded books read as 14 Oct).

**(1) Paper's default is 0.09.** Tomorrow the 14 Oct expiry is 0-DTE and refused; the only legal
front is Fri 16 Oct, +6.0 to +7.0 points rich on the reconstructed 29.9% baseline and +7.2 to +8.3
on the bot's displayed 28.7%. At +5 the drive bought NOTHING 09:31 to 10:30: 55 of 55 firing cycles
said "no contract: 0 left after the rich-expiry skip (466 reached it; least rich: 16 Oct is +6.1 pts
over realised, the band is +5)". At 0.09 the hour buys four lots (first 09:32:47, C397.5 at $0.63);
0.08 buys the same four; 0.07 buys nothing: the headroom is 0.7 to 1.8 points. The operator, 13 Oct:
"If it is not able to buy, then there's an issue with your thing, right?" The lead decided that
paper pays the extra +4 points rather than sit out. **It is a decision, not a measured gain:** the
RICH-FREQUENCY study (as reported by the lead; not re-measured here) puts the part above the +5 line
at about $10 to $16 of a $100 ask. Prod is unchanged at 0.05 at every door
(`test_a_prod_profile_ran_the_paper_rich_band`, now with a door that asks for nothing). The boot is
a WARNING with the "WILL BUY" sentence, the worked example and this framing; the Switches panel
draws the same reading. Rollback: one row, `opening_drive_rich_premium_max` 0.05, and a bare
`config_sync --apply` keeps it (standing rollback row).

**(2) A contract on its re-buy cool-off is not a candidate.** After a profitable sale a contract
sits on a 15-trading-minute window (`reentry_after_profit_cooloff_minutes`), after a loss on the
cooling-off (`_cooldown_hours`, the hold limit). The drive excluded HELD contracts and not these: it
nominated the top-ranked cooled-off contract, the engine refused it ("no entry in ...: it was sold
for a profit 4 trading minutes ago") and the cycle ended, 7 to 14 cycles an hour on the recorded
mornings. Now `Engine.tick` publishes `CycleResult.cooled_off` (`{occ: CoolOff(kind, free_at, detail)}`)
once, AFTER the exits and BEFORE the proposer, from `Engine.cooled_off(now)`, which calls the very
two functions the entry loop asks per candidate (`_cooling_off`, `_profit_cooloff`) at the same
clock: never looser. A contract on both is free when the later ends; `free_at` is capped at the
session's close. `DriveFilter` takes it as `cooled_off`, as the stage `cooloff` after `held`
(`STAGES` gains one; the funnel's stage counts add up, and the stage says nothing when it removed
nothing). The refusal reads `no candidate: the only candidate is on its re-buy cool-off until
10:41 ET (OCC, sold for a profit); the engine refuses a contract inside it ...`. The refused
contract is also left out of `priced` (as a held one is). Prod parity: the cool-off exists on prod
(engine rule), the exclusion follows it exactly (tested on a prod configuration). The signal desk
and the news path are not changed. Writer: `Engine.tick`; reader: `app._opening_drive_intents`;
visible: the refusal line and the chip; restart: the engine's own memory behind it is seeded from the
ledger (`_seed_profit_cooloff`), the loss side from the portfolio replay.

**(3) The chip keeps the cause.** `state.opening_drive.why` is clipped at 400 characters and was
built reading-first; on a fire the chart gate read, the reading's sentence is long, and 30 of 55
firing cycles of the recorded morning ended `; no contract: ...` with the cause cut. It is
cause-first now (`_why_with_cause`), so the clip takes the tail of the reading; the log line and
the refusal row are unchanged.

Still not claimed: no profit. Paying the extra four points is a decision about which contracts to
buy, the cool-off exclusion changes which contract is nominated and never whether the engine
accepts it, and the exclusions are stricter than R2 by design.
