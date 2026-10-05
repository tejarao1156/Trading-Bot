# FLIP-A: the pre-registered protocol and how it is built

**Status: registered 4 Oct 2026; first registered session Mon 5 Oct 2026.** This is the tracked copy of the
registration. The design decision is `docs/audit/research/ovn-0-protocol.md` (git-ignored; deleted once
OVN-A, FLIP-A, NIGHT-3 and OVN-C have merged), and the evidence behind it is
`docs/audit/research/overnight-and-reversal.md`. Profit is promised nowhere here. Language models are out of
scope: no rule, feature or row reads a model or a news vote.

**Canonical SHA-256 of the protocol below** (sorted keys, compact separators):

`581781d1f326c1e58575d34bd5e30248531ad77e6072dc8769dd0c2ef7e39891`

Changing any value is a new trial. `tests/test_flip_shadow.py::test_the_flip_protocol_differs_from_the_registered_one`
pins the hash, `test_the_flip_design_doc_carries_a_different_protocol_than_the_module` pins this block to
`tbot.research.flip_shadow.PROTOCOL`, and the script exits 6 rather than append to a file written under another hash.

## The protocol, verbatim

```json
{
  "id": "FLIP-A",
  "version": 1,
  "registered_on": "2026-10-04",
  "first_registered_session": "2026-10-05",
  "question": "After TSLA moves 1% from the official open in the first 30 minutes, does following the move, or buying the opposite side once half of it has been given back, make money in dollars of premium after the real spread and fees?",
  "symbol": "TSLA",
  "venue": "webull",
  "chain_source": "webull_chain",
  "bars": {"source": "webull", "symbol": "TSLA", "interval": "1m", "stamp": "start of the minute; a bar is closed at bar_ts + 60 s", "official_open": "tbot.research.entry_arms.official_open_from_bars"},
  "first_leg": "the first bar stamped 09:30 to 09:59 whose close c has abs(c / official_open - 1) >= 0.010; signal at that bar's close; direction = sign",
  "give_back": "after the first-leg bar, extreme = the most extended close so far in the first leg's direction; the half give-back is the first bar close with (extreme - c) >= 0.5 * (extreme - official_open) for an up leg (mirror for down), within 120 minutes of the first-leg signal and at or before the cutoff",
  "cutoff": "min(12:00, session.close - 20 min - 61 min) on the session's own clock (11:39 on a 13:00 close)",
  "fill": "first webull_chain snapshot ingested at or after the signal bar's close and within 130 s (S0); the next snapshot within 130 s of that (S1)",
  "contract": {
    "picker": "tbot.research.cost_alternatives.pick_at_budget on the latest snapshot ingested at or before the signal (age <= 130 s)",
    "hard_filter_before_ranking": "expiry strictly after the session date (no zero-day contract, never subject to the 15:30 below-DTE-floor close)",
    "budget_usd": 172.27,
    "picker_config": {
      "single_leg_delta_min": 0.08, "single_leg_delta_max": 0.65, "max_dte": 45, "min_premium": 0.5,
      "max_spread_fraction": 0.05, "min_open_interest": 200, "capital": 1000.0,
      "max_position_fraction": 0.25, "max_cost_per_contract": 250.0,
      "opening_drive_budget_share": 1.0, "theta_budget": 0.2, "max_hold_hours": 2.0
    },
    "quantity": 1
  },
  "rules": {
    "F-FOLLOW": "buy the first leg's side (call for up) at the first-leg fill; sell at the half give-back's fill or at entry + 120 min, whichever is first",
    "F-OPP": "the operator's leg: at the half give-back's fill buy the opposite side (put after an up leg); sell at entry + 60 min"
  },
  "pricing": "as OVN-A: cost_alternatives.price_structure for S0, S1 = min(S0, one snapshot of delay on each leg), fees = max(0.12, tbot.broker.fees.round_trip_fees(1, 1, entry_ask, session_date)), zero bid real, missing bid UNPRICED",
  "tested_family": ["F-FOLLOW absolute", "F-OPP absolute"],
  "statistic": {
    "unit": "one session; at most one observation per arm per session",
    "outcome": "net_usd per contract at S1",
    "t": "mean / (sd / sqrt(n)), two-sided",
    "interval": "bootstrap over sessions, 10000 resamples, seed 20261004, 95%",
    "bar_abs_t": 3.3, "holm_fwer": 0.05,
    "looks_observations_per_arm": [30, 60],
    "between_looks": "no verdict is recomputed; counts and the last look's frozen verdict only",
    "floor_observations": 30, "floor_sessions": 15,
    "pass_printed_never_applied": "t >= +3.3, Holm p < 0.05 over the two, bootstrap lower bound > 0, S0 also > 0, same sign in both halves"
  },
  "strata": {
    "primary": "no scheduled event (TSLA_SCHEDULE + MACRO_SCHEDULE) between the previous session's close and the cutoff + 61 min, not inside an earnings or deliveries window, calendars covered",
    "reported_never_pooled": ["event_morning", "r17", "event_status_unknown", "early_close"]
  },
  "continuity": "a session with fewer than 90% of its 09:31 to cutoff+61 minutes holding a snapshot no older than 130 s is not_recorded (excluded and counted), never a session without a trigger",
  "isolation": "the first leg is read from the bars book, never from the opening drive's state or the ledger"
}
```

## How to run it (Monday 5 October, after 16:05 ET)

```
.venv/bin/python scripts/replay_flip_shadow.py
```

It refuses to run between 09:30 and 16:05 ET on a trading day (exit 3), and on a day that is not a trading day
unless `--allow-non-trading-day` (never the first refusal). With no `--start` or `--end` it processes every
trading day on the recorded book from 5 October that is not in `~/.trading-bot/flip_shadow.json` yet, plus
today's; with either flag it recomputes and compares every day in the range. The date is the Eastern one.
A session is judged only once it is complete (16:05 ET, 13:05 on an early close, of its own date). The in-session
refusal allows a run before 09:30, when the book already holds the day's pre-market snapshots; a day not yet played
is skipped, named in `notes`, and recorded by the first run after its close, never stored as an immutable
`not_recorded` session (`test_a_run_before_the_open_stored_the_unplayed_day_as_not_recorded`).

Exit codes: **0** ran with a verdict given, **3** refused, **4** INSUFFICIENT (below 30 observations per arm, or
nothing recorded), **5** verdict withheld, **6** the file was written under another protocol hash or schema, or
cannot be read (it is never appended to or replaced: move it aside, a changed protocol is a new trial), **7** a
stored record disagrees with its recomputation (nothing was overwritten; see that session's `audit`).

**Requirement zero.** Nothing under `src/` imports `tbot.research.flip_shadow` and no trading-path file was edited:
`app.py`, `engine.py`, risk, broker, `config.py`, `schema.sql` and `postgres.py` are untouched. The bot's loop is
therefore identical with the shadow merged or not, and the shadow has no switch to turn off because nothing calls
it except this script. Guarded by `test_nothing_in_the_bot_imports_the_flip_shadow` and
`test_the_bot_loaded_the_flip_shadow_at_import`.

## What the protocol leaves open, and how this build settles it

The registered text fixes the trigger, the contract, the pricing and the statistic. It is silent on the points
below; each was settled in the direction that cannot flatter the result, and each is guarded by a test named after
the mistake it prevents.

1. **A fill is never on the snapshot the decision was read from.** The decision snapshot is the latest one received
   by the signal and no older than 130 s. The fill is the first snapshot received at or after the signal, within
   130 s of it, *other than the decision snapshot* (a snapshot received at exactly the signal instant is the
   decision's). The entry price is the ask of the same contract on the fill snapshot, not on the decision's.
2. **A clock exit** (F-FOLLOW at 120 minutes, F-OPP at 60) sells at the bid of the snapshot held at that instant.
   **A give-back exit** sells at the first snapshot received after the give-back signal. F-FOLLOW takes whichever
   fill is earlier. A give-back whose fill was never recorded is `unknown_exit`, not a quiet fallback to the clock.
3. **S1 = min(S0, the same trade one snapshot later on each leg).** If the delayed trade cannot be priced (a
   recording hole, or the contract is absent from the delayed snapshot) the observation is `s1_unpriced`: excluded
   and counted, with its S0 kept as a description. It is never scored at S0.
4. **A contract absent from a snapshot a fill needs, a one-sided or crossed quote, or a venue stamp older than 130
   s is excluded** (`leg_absent_at_entry`, `leg_absent_at_exit`, `bad_quote`). A neighbouring snapshot is never
   borrowed. A recorded bid of 0.00 is a real zero; a missing bid is unpriced. An unknown venue stamp is not stale.
5. **Fees** are `max($0.12, round_trip_fees(1, 1, entry_ask, session_date))`, so never less than the bot's own model
   ($0.1205 for a $1.06 premium on 6 Oct, because the model includes the inferred $0.02 venue fee).
6. **A hold that would pass the flatten** (12:40 on a 13:00 close, 15:40 otherwise) is `cut_by_flatten`: excluded,
   not priced at the flatten. The flatten margin (20 minutes) is pinned to the protocol, not read from `ExitRules`.
7. **Bars.** Only a one-minute Webull bar with a matching `final` line is a bar; a version that was only ever held
   is counted and not used. Where a minute has several finalised versions the earliest-finalised is used (the one
   the live system had first) and the disagreement is counted. The first leg is read from the bars book alone, never
   from the drive's state, the snapshots' own prints, or the ledger.
8. **Two kinds of hole are never read as 'no trigger'.** A session with fewer than 90% of its 09:31 to cutoff+61
   minutes holding a fresh snapshot is `not_recorded`. A session with no first leg seen and fewer than 90% of its
   thirty 09:30 to 09:59 bar stamps recorded is `bars_not_recorded`. A hole in the tape *before* a trigger is kept
   as `missing_bars_before` on the first leg.
9. **Strata** (reported, never pooled; precedence in this order): `event_status_unknown` when the earnings,
   deliveries or macro calendar cannot say what is ahead of the session's open; `event_morning` when a scheduled
   event falls between the previous close and `cutoff + 61 min`; `r17` when an earnings or deliveries blackout window
   overlaps that span; `early_close`; otherwise `primary`. Derived from the calendar in force at summary time, never
   stored in the immutable blocks. The statistics and the verdict come from `primary` alone.
10. **Looks.** At most one observation per arm per session. The verdict at the 30th (and 60th) primary observation
    is computed from exactly the first 30 (60) observations by date, so an observation added between looks cannot
    move it. Below 30 an arm shows its counts and nothing else: no mean, interval, sign or win count.
11. **Holm over the two arms.** An arm that has not reached the look counts as p = 1.0, which keeps the other arm's
    threshold at 0.05 / 2. The Holm condition is implied by the |t| >= 3.3 bar at m = 2 (Holm needs 2.24 there), as the
    protocol itself says, so it is evaluated and printed but is never the sole failing condition.
12. **Bars provenance.** An observation is `as_seen_live` when every bar it leaned on was already final by the
    fill that used it, otherwise `as_served_after`. If the printed pass condition is met on all observations but not
    on the `as_served_after`-free subset (or that subset is under 30), the verdict is **withheld**; two tiers are
    never blended into a pass. Bars first recorded the night they were fetched (every file before 5 October) are
    `as_served_after`, so the first weeks can show counts and descriptions but no verdict.
13. **Pre-registration.** A session dated before 5 October is stored as `pre_registration`, counted separately and
    never pooled. The default run does not process them; `--start` earlier than 5 October does.
14. **Immutability.** A stored `decision` or `grades` block is never rewritten. A rerun recomputes and compares
    (ignoring `written_at` and `late_write`); a difference is appended to that session's `audit` and the script
    exits 7. A session whose recomputation *raised* is not written at all, so a transient failure cannot become a
    permanent record; it is named in `notes` and retried on the next run.
15. **This is a replay, not a prospective record.** Every decision carries `prospective: false`. It is
    point-in-time by construction (bars closed by the signal, the snapshot received by it, a fill on a later
    snapshot), and `late_write` marks a night written after its own evening.

## The file, `~/.trading-bot/flip_shadow.json`

`schema_version`, `protocol`, `protocol_hash`, `registered_on`, `venue`, `source`, `created_at`, `generated_at`,
`sessions` (keyed by Eastern date), `summary`, `view`, `notes`. Each session: `tier`, `excluded_reason`,
`excluded_detail`, `decision` (book continuity, official open and its source, bars diagnostics, the first leg, the
give-back, and per arm the pick with its quote, the signal and the decision snapshot, plus `prospective`,
`dividend_tracked: false`, `written_at`, `late_write`), `grades` (per arm: outcome, reason, S0 and S1 entry and exit
quotes, gross, fees, net at S0, S1 and the delayed trade, percent of premium, `exit_kind`, `bars_provenance`) and
`audit`. `summary` and `view` are rebuilt on every run from the stored sessions; the `view` carries the watch-only
label, the count against 30, the frozen verdict and the newest session, and no price, size, limit or contract.

**Writer and cycle:** the script, once per trading day after 16:05 ET, by hand until the nightly runner has a row for
it (NIGHT-3). **Reader:** the printed report and the `view` block; the dashboard panel (OVN-C) is a later group's, so
today this has a writer and a file for a reader. **Across a restart:** stateless and keyed. **Venue:** Webull only,
named on every row; a snapshot of any other source is counted and refused, a snapshot of two sources is refused whole.
No Postgres mirror: local disk is primary.

## Edge cases (protocol section 7), as built

| Case | Behaviour | Test |
|---|---|---|
| Early close (27 Nov, 24 Dec) | cutoff 11:39 from the calendar; a late fill that cannot finish before the 12:40 flatten is `cut_by_flatten` | `test_a_flip_give_back_after_the_cutoff_was_taken_on_a_half_day`, `test_a_flip_hold_ran_past_the_session_flatten_on_a_half_day` |
| CPI, jobs, deliveries, earnings in the span | `event_morning` / `r17`, never pooled | `test_a_cpi_morning_was_pooled_with_ordinary_mornings` |
| Uncovered calendar (macro ends 10 Dec 2026; the 21 Oct earnings date is unconfirmed) | `event_status_unknown`, never event-free | `test_a_flip_session_with_an_uncovered_calendar_was_counted_as_event_free` |
| Machine asleep / recording gap | `not_recorded` or `bars_not_recorded`, counted | `test_a_session_with_a_recording_gap_counted_as_a_session_without_a_trigger`, `test_a_hole_in_the_tape_counted_as_a_session_without_a_trigger` |
| Zero-day contract | removed before the picker ranks | `test_a_zero_day_contract_was_picked_for_a_flip` |
| Two triggers in one session | one first leg, one observation per arm | `test_two_triggers_in_one_session_were_counted_as_two_observations` |
| Adjusted contract after a split | the bot's own picker refuses non-standard roots; the shadow has no ranking rule of its own | `test_an_adjusted_contract_was_picked_for_a_flip` |
| Dividends | not tracked; every row says `dividend_tracked: false` instead of implying none | `test_an_adjusted_contract_was_picked_for_a_flip` |
| Rerun after the outcome | decision blocks immutable; mismatch exits 7 | `test_a_written_flip_decision_was_rewritten_after_the_outcome_was_known` |

## What is not built, and what is not verified

* **The 25% open-versus-previous-close split guard** is not implemented: the previous final close is not in the
  recorded bars book on a first day. The picker's refusal of non-standard option roots is the only split guard.
* **`stale_or_halted`** (the underlying's real-time flag at the exit) is not implemented: the recorded `Leg` does not
  carry it. A stale venue stamp on the traded contract is excluded (`bad_quote`); a halt with fresh quotes is not seen.
* **The bars `first_seen` path** runs live for the first time on Monday 5 October (the protocol's own caveat), so
  every earlier session is `as_served_after` and the first weeks cannot produce a verdict, by design.
* **Capture.** Whether the bot cycles through the morning every session is unverified until 5 October. Of the
  pre-registration week, a read-only run over the recorded book on 4 October found: 28 Sep no 09:30 bar in the bars
  book (`no_official_open`), 29 and 30 Sep a down first leg (-1.08%, -1.17%), 1 Oct no first leg, 2 Oct not recorded
  (0 of 211 minutes). Two triggered sessions are a description, never a finding.
* **S1 exclusion bias.** A night whose delayed trade cannot be priced is excluded and counted; if those nights are
  systematically the worse ones the primary mean is optimistic. The count by reason is in the summary.
* **The call path.** Nothing schedules this script until NIGHT-3 adds its row to `scripts/nightly_learning.py`; until
  then the caller is a person.
* **Profit is promised nowhere.** The tape's prior for both arms is about zero (OR-E15, E16), and 30 observations see
  only a large effect.
