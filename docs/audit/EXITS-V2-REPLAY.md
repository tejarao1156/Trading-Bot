# Exits v2 arms replay

Pre-registered plan: `docs/audit/EXITS-V2-REPLAY-PLAN.json` (written before this run).

## Sessions

* 2026-09-16 (also): source `nasdaq_chain` won this session, 31 snapshot(s) from the other source dropped, never merged; 497 usable 1-minute underlying close(s), placed on each quote's own effective_at (ingest_ts - data_age_s), 0 spot reading(s) undateable and dropped rather than placed on the capture clock; 0 ledger trip(s)
* 2026-09-17 (also): source `nasdaq_chain` won this session, 150 snapshot(s) from the other source dropped, never merged; 991 usable 1-minute underlying close(s), placed on each quote's own effective_at (ingest_ts - data_age_s), 0 spot reading(s) undateable and dropped rather than placed on the capture clock; 3 ledger trip(s)
* 2026-09-18 (also): source `nasdaq_chain` won this session, 150 snapshot(s) from the other source dropped, never merged; 1083 usable 1-minute underlying close(s), placed on each quote's own effective_at (ingest_ts - data_age_s), 0 spot reading(s) undateable and dropped rather than placed on the capture clock; 8 ledger trip(s)
* 2026-09-21 (main): source `cboe_delayed` won this session, 0 snapshot(s) from the other source dropped, never merged; 327 usable 1-minute underlying close(s), placed on each quote's own effective_at (ingest_ts - data_age_s), 0 spot reading(s) undateable and dropped rather than placed on the capture clock; 6 ledger trip(s)
* 2026-09-22 (main): source `cboe_delayed` won this session, 0 snapshot(s) from the other source dropped, never merged; 326 usable 1-minute underlying close(s), placed on each quote's own effective_at (ingest_ts - data_age_s), 0 spot reading(s) undateable and dropped rather than placed on the capture clock; 4 ledger trip(s)
* 2026-09-23 (EXCLUDED): no recorded book partition exists for this date (a gap, not a zero)
* 2026-09-24 (EXCLUDED): cboe_delayed frozen since about 03:40 UTC -- a degraded feed, excluded per CLAUDE.md section 5 ('periods when the system was degraded are excluded')

## Arms NOT run

* **V2 (vol-scaled trail active from entry)**: needs a trail_distance variant that bypasses the breakeven-activation floor; tbot.risk.exits.trail_distance does not expose that as a parameter, and adding a second, script-local distance predicate would be the two-copies defect this design's own G-R test (test_the_lab_and_the_desk_trail_on_different_predicates) exists to catch
* **V3(p) percent trail, p in {0.15, 0.20, 0.25}**: needs a flat-percent distance formula ExitLadder's wiring does not expose as an override; same reasoning as V2
* **TR-EMA(5,20) and TR-EMA(9,21), profit-only and loss-cut**: no EMA trend verdict function exists in tbot.risk.exits yet (G-A's own grid names it; it has not been built) -- reimplementing one here would be a second copy of a live predicate
* **trend tightens the stop instead of selling**: needs the resting venue-stop-limit machinery DESIGN-exits-v2.md section 1 describes; that belongs to G-B/G-C, not G-R
* **TR-DON(5/10/15) loss-cut**: should_exit's TREND branch is profit-only by construction (design decision D2); an honest loss-cut arm has to bypass that gate on a path outside should_exit while still respecting every price/time rule ahead of it in precedence, and this build did not construct and verify that second decision path. Shipping a same-named arm whose rules are indistinguishable from its profit-only twin would be a number that looks like a measurement and is not -- exactly what CLAUDE.md section 8 exists to prevent. Left for a build that gives ExitLadder an explicit hook for it.

## Results (P1: the account's own real round trips only)

Every number below is a *pipeline check against the sample floor*, never a finding while n is below it -- CLAUDE.md section 5. This build may only REJECT a default; it never tunes one.

* B0 (today's live ladder): n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30)
* B0r (pre-v2 0.5*max(entry,mark) ratchet): n=21, mean $+6.07, median $-8.12, session-clustered SE $15.73, p05 $-38.12, p01 $-49.12, worst $-49.12 -- INSUFFICIENT (n=21 against a floor of 30)
* V1(k=1.5): n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30) [trail FROZEN for every observation this run -- quote_age_s is null on this disk, design section 2.5; not a bug]
* V1(k=2.0, default): n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30) [trail FROZEN for every observation this run -- quote_age_s is null on this disk, design section 2.5; not a bug]
* V1(k=2.5): n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30) [trail FROZEN for every observation this run -- quote_age_s is null on this disk, design section 2.5; not a bug]
* V1(k=3.0): n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30) [trail FROZEN for every observation this run -- quote_age_s is null on this disk, design section 2.5; not a bug]
* V1(k=2.0) without TARGET: n=21, mean $-10.22, median $-18.12, session-clustered SE $5.75, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30) [trail FROZEN for every observation this run -- quote_age_s is null on this disk, design section 2.5; not a bug]
* TR-DON(5) profit-only: n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30)
* TR-DON(10) profit-only, default: n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30)
* TR-DON(15) profit-only: n=21, mean $+5.78, median $-8.12, session-clustered SE $15.62, p05 $-38.12, p01 $-53.12, worst $-53.12 -- INSUFFICIENT (n=21 against a floor of 30)

## Verdict

**INSUFFICIENT** (n=21 against a floor of 30). Refusing to conclude is the correct outcome at this sample size (CLAUDE.md section 8); no default is rejected or promoted by this run.
