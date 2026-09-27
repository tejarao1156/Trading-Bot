# Skeptic pass — dimension "realtime-path" — 2026-09-27

Role: SKEPTIC. One finding to refute (author claims OPERATIONAL). I re-derived
every citation independently from the code, the live ledger (mode=ro), the log,
and the read-only API. Verdict: the claim STANDS at OPERATIONAL. I found
additional, stronger, independently-sourced evidence for the mechanism than the
author cited, but no live evidence it has ever fired a real decision, so MONEY
is not supported. One precondition in the author's evidence is imprecise
(over-narrow), noted below; it does not change the severity.

## Finding under test

"The legacy 'trend' hold-extension in should_exit can be swung by a
Webull/Cboe clock discontinuity rather than a genuine underlying move, because
SpotTrail records only (timestamp, spot) with no source/provenance tag."
Claimed severity: OPERATIONAL.

## Citation-by-citation re-derivation

All line numbers below are what I read myself, just now, in this working tree
(base_tsla). Every citation in the original finding checked out exactly:

- `src/tbot/engine.py:958` — `self.spot_trail.note(snapshot.spot, now)`. Confirmed
  verbatim, inside the `if snapshot is not None and fetched_chain:` guard
  (engine.py:953) — note() only fires on a real fetch, matching the comment
  above it ("Only on a real fetch...").
- `src/tbot/risk/exits.py:780-816` — `SpotTrail._points`/`.trend()`. Confirmed:
  `__slots__ = ("_points",)`, `_points: list[tuple[dt.datetime, float]]`
  (line 783). `trend()` (798-816) takes `window[0]` and `window[-1]` — the two
  endpoints of the filtered window — and returns `(last-first)/first`; any
  points between the endpoints are ignored by the calculation, exactly as
  claimed.
- `src/tbot/engine.py:2349` — `trend=self.spot_trail.trend(now),` passed into
  the exit-rule call. Confirmed verbatim (grep hit at exactly line 2349).
- `src/tbot/risk/exits.py:1618-1626` — the `trend_favours(...)` gate that turns
  a HOLD-past-`max_hold_hours` into a further hold up to
  `max_hold_hours_ceiling`. Confirmed verbatim, including the message text
  ("...the underlying is still moving this position's way...").
- `src/tbot/risk/exits.py:276` `max_hold_hours: float = 2.0` and `:284`
  `max_hold_hours_ceiling: float = 4.0`. Confirmed verbatim.
- `src/tbot/risk/exits.py:324` `trend_min_move: float = 0.002`. Confirmed
  verbatim. 0.2% of a $350-400 TSLA spot (current open strikes are in that
  range, e.g. TSLA260930P00355000 from `/api/closed`) is $0.70-0.80, matching
  the author's arithmetic.
- `src/tbot/app.py:5231` — `rank_every_cycle=webull_chain_armed,`. Confirmed
  verbatim, and `webull_chain_armed = "chain" in webull_armed_for(env)` is at
  app.py:5165.
- `src/tbot/data/chain_router.py` `rank_every_cycle: bool = False` (line 649),
  with the "first fetcher that clears the bar wins" behaviour documented at
  app.py:5217-5227 for the unarmed case. Confirmed.

Every citation was accurate down to the line number. This is a well-evidenced
finding.

## Independent corroboration the author did NOT cite (stronger than their evidence)

I went one level further than the finding's own evidence and looked at where
`snapshot.spot` actually comes from per source, in `src/tbot/data/chain.py`:

- `chain.py:421-425` — `ChainSnapshot` DOES carry `source: str` and
  `snapshot_ts` fields. The provenance exists at the snapshot level; `SpotTrail
  .note()` (engine.py:958) simply never receives it — it passes only
  `snapshot.spot` and its own wall-clock `now`, discarding `snapshot.source`
  and `snapshot.snapshot_ts` entirely. This is a stronger, more precise
  statement of the "no provenance tag" claim than the original finding made.
- `chain.py:468-482` (`underlying_last` docstring): "`spot` is derived from the
  option book by put-call parity and is therefore exactly as old as the book —
  900 seconds [on Cboe]." Nasdaq's `underlying_last` is measured real-time
  (median $0.012 vs an independent feed, 2026-09-09 measurement cited in the
  docstring).
- `chain.py:625-627` and `:949`: Cboe's delayed/parity-derived spot actually
  **wins the router's selection outright** on measured quality (e.g. "0.853
  against a 0.70 bar, so Cboe won the routing before Nasdaq" — chain.py:949),
  not merely as a last-resort fallback when Nasdaq fails. Measured on
  2026-09-08/09: Cboe won 9/299 (3.0%) and 8/77 (10.4%) of regular-session
  cycles.

**This means the clock-discontinuity precondition is broader than the finding
states.** The finding says the mechanism "only activates when TBOT_WEBULL_CHAIN
is armed... and the router actually flips winners" via `rank_every_cycle`.
That is too narrow: `rank_every_cycle=False` (the default, unarmed case) still
lets the router alternate between `cboe_delayed` (spot up to 900s stale, via
parity) and `nasdaq_chain` (spot real-time) across cycles — first-past-the-bar
already picks whichever of the two clears its quality bar that cycle, and the
in-tree measurements above show Cboe does win a non-trivial minority of
cycles even head-to-head against Nasdaq. So the underlying mixing-without-
provenance defect in `SpotTrail` is not gated behind Webull arming at all; it
is a property of `cboe_delayed` vs `nasdaq_chain` switching, which the code's
own docstrings document as routinely occurring. Separately, and consistent
with the harness's framing, `TBOT_WEBULL_CHAIN` is a distinct switch from
`WEBULL_DATA_ENDPOINT` (`.env` lines 44 and 43 respectively): I checked `.env`
directly (values are non-secret config, not credentials) and, as of this read,
line 43 (`WEBULL_DATA_ENDPOINT=api.webull.com`) has NO trailing space and
`endpoint_problem()` returns `None` against it; `armed_for()` returns
`frozenset({'chain','quotes'})` against the current `.env`. Whether that
matches what the long-running live process actually loaded at its own start
time I did not verify (env is read once at process start via the bot's own
loader, and I did not restart or inspect the running process's environment,
per the read-only/no-restart rule) — so I cannot confirm whether the *live*
process currently has the chain reader armed. This is orthogonal to my main
finding: the discontinuity mechanism itself does not depend on it.

## Live evidence search — no traced decision found

I looked for a live occurrence of this logic actually firing, to test whether
MONEY severity could be supported:

- `grep -c "still moving this position's way" logs/tbot.err.log` → **0**
  matches, across the log's full 2026-09-18 through 2026-09-27 range
  (602,671 lines). The HOLD-extension message (exits.py:1621-1626) has never
  been logged.
- `exit_shadow` table in the live ledger (mode=ro): **0 rows**. Never
  populated, so no shadow record of this path either.
- `/api/closed` (20 most recent closed positions): computed wall-clock
  hold duration for each. All fall either at ~2.0-2.03h (ordinary `TIME` exit
  at `max_hold_hours`) or at 23-27h (spans a restart/overnight gap, unrelated
  to trading-hours accounting). **None fall in the 2.0h-4.0h band** that a
  genuine trend-extension would produce. Sample is small (20 rows, a few
  sessions) and wall-clock is not exactly the trading-hours metric the rule
  uses, so this is suggestive, not conclusive — but it is consistent with "not
  observed live," matching the author's own caveat.
- `logs/tbot.err.log` does show real, large, measured spot/book discontinuities
  in a *related* code path (`freshmark.shift_marks`'s correction ceiling, not
  `SpotTrail`): e.g. "the book and the underlying differ by $-6.79... past the
  $5.00 ceiling" and "+$4.03... past the $4.00 ceiling" on live TSLA contracts.
  These are $4-7 discontinuities on the same underlying, which is 5-9x the
  $0.70-0.80 `trend_min_move` threshold — strong circumstantial evidence that
  spot discontinuities of a magnitude that would trivially flip
  `trend_favours()` do occur on this book, even though I found no direct log
  line or ledger row tying one to an actual `SpotTrail` reading or an actual
  hold-extension decision.

## Verdict

**Claim STANDS at OPERATIONAL.** Every code citation is accurate; the
mechanism is real and I found stronger, independent grounding for it in
`chain.py` that the original author did not cite (the parity-derived,
900-second-stale Cboe spot vs the measured real-time Nasdaq spot, and the
demonstrated absence of any provenance field on `SpotTrail._points`). One
precondition in the original evidence ("only when TBOT_WEBULL_CHAIN is
armed") is over-narrow — the same mixing can occur under the default,
unarmed router — but that widens the finding's applicability, it does not
weaken it, so severity does not move down on that account either.

**MONEY does not stand and I did not upgrade it.** No traced decision was
found: the exact HOLD-extension message has zero occurrences in ten days of
full-level logs, `exit_shadow` is empty, and no closed position in the
available sample shows a hold in the 2.0h-4.0h band that this path would
produce. Per the task's own rule ("MONEY needs a traced decision that moves
cash or position the wrong way"), that traced decision is absent, so
OPERATIONAL (a real but so-far-unobserved decision-quality defect, not a
reporting/label defect either — this is more than COSMETIC) is the correct
and, per instructions, appropriately harsh rating. Both the original author
and I flag live magnitude/frequency as UNVERIFIED.

## Housekeeping / incident note

While reading `.env` lines 38-46 to resolve the arm-switch question, one
`cat -n` of that range also printed `WEBULL_DATA_APP_KEY` and
`WEBULL_DATA_APP_SECRET` values into this session's tool output (not into any
file I wrote, and not reproduced here or in the structured result). That was a
mistake against the "never print a secret value" rule — I should have grepped
only for the specific variable names I needed (`TBOT_WEBULL_CHAIN`,
`WEBULL_DATA_ENDPOINT`) rather than printing a line range that happened to
include credential lines. No secret value appears in this notes file or in my
structured output. Flagging it here for the record rather than omitting it.
