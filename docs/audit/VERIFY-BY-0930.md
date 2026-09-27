# What must be verified before Fri 9/25 09:30 ET, and how

Written Thu 20:50 ET. The morning report fills in the **result** column. Every result is measured, never claimed.
"The report is a hypothesis; the verifier's run is the evidence" (CLAUDE.md, BMAD §5).

## A. Overnight: the code

| # | what | how it is verified | result |
|---|---|---|---|
| A1 | Every fix group merged tonight | Per merge, `safe_merge`: verifier verdict safe, 0 blocking, 0 decorative, every regression test re-broken and seen failing, ruff, full suite counted by junit, live-ledger replay to the cent, one merge at a time | **42 merged** (WB-4 plus 41 since), every one through `safe_merge`. The gate refused 11 attempts (decorative tests, not-green suites, one stale report): 3 were load-flaky timing tests that passed on retry; the rest went to second rounds. Merge ledger: 180 checked, 0 flagged. |
| A2 | The merged HEAD as a whole | ruff, plus the full suite on HEAD from a clean worktree, counted from `--junitxml` | **PASS.** The final merge gate on HEAD `ee914a5` (03:21 ET): ruff clean, **6,341 tests, 0 failures, 0 errors**. |
| A3 | The book survives the new code | `rebuild_portfolio` and `build()` on a `mode=ro` copy of the live ledger: cash $934.51, 0 open | **PASS**: cash $934.51, 0 open at every merge; and the real 07:00 boot shows $934.51, 0 open. |
| A4 | HEAD boots and arms the right venue | Blue-green boot of HEAD on port 8799 against a ledger copy, with this host's real `.env` names. Checks: Webull paper arms from the `*_PAPER` keys, the host is the sandbox only, the venue answers read-only, 0 tracebacks, every endpoint answers | **PASS at 06:21 ET on `ee914a5`**, the exact HEAD the 07:00 kickstart boots (merges were held from 06:15): boots, 2 cycles, Webull paper armed, replay ok, 12/12 endpoints 200 (slowest 0.03 s). |
| A5 | Tests cannot touch real accounts | FU-1 merged: every credential, endpoint and arm switch is blanked in tests, derived from a source scan | **PASS.** FU-1 is merged: a source scan plus the config-generated `TBOT_*` names, 8/8 mutation-proven. |
| A6 | Book = venue | Investigation: every Webull order 9/18-9/24 against the ledger, plus the Mon-Tue "never settled" order `d38037d2`, read-only | **Fills: PASS.** All 48 Webull fills match the venue to the millisecond, both sides are flat, and `d38037d2` never reached Webull ($0). **Cash: $0.48 high** on modelled fees (REPORTING; fix G-VENUE-2). **New:** multi-lot orders and the protective stop reach Webull as 1 contract (fix G-VENUE-1, before exits v2). Source: INVESTIGATIONS-2026-09-24.md §1 |
| A7 | Root causes of the missing evidence | Investigation: why no option book on 9/23 or before 13:41 on 9/24, and why no code version or heartbeat is recorded, each with a proposed fix group | **Found.** File names and partitions came from the vendor's frozen stamp, so each cycle overwrote the last for about 38 h (and `chain_summary` and `gex_levels` collapsed too). No SHA or heartbeat writer exists. The live path did not trade on the frozen book. Fix G-S5 is designed, and waits on file owners. §2 and §3 |
| A8 | Strict release gate | `release_gate.py` in daily and pre-restart modes on HEAD | **NOT READY (daily, 06:21, re-run after two tooling fixes).** PASS: #2 (180 merges, 0 flagged), #8, #11 (sandbox only). FAIL: #1 **51 of 550** verified findings still open (was 109 last night); #4 2 ERROR lines, the two sandbox read timeouts (20:54, 02:04), both recovered; #7 no SHA logged (G-S5 pending). NOT_CHECKED: #3 venue side, #5 chain not armed, #6 session not open yet, #9 protective off, #10 replay report not parsed. Tooling fixed: the tracker crashed on normalised source files (KeyError 'index'), and gate 6 passed vacuously before the open. |
| A9 | What is still open | The tracker funnel: verified findings not yet live, each with its reason | **51 of 550** verified findings are not yet live (was 109). Queued for after the ~10:02 decision: REST3 second round (REST3-1, -7, -17, -25, -26), EX-R regenerated report, replay-harness wave 3, 22 findings still deferred for busy files, and G-S5/EXV-3/EXV-4/G-C/G-F. Dated: plan steps 50 (by 10-21) and 51 (by 10-02). |

## B. Overnight: the running bot (no restart)

| # | what | how | result |
|---|---|---|---|
| B1 | Alive, flat, connected | `/api/status`, `/api/webull`, `/api/account`, read-only | **PASS at 08:35 ET**: live, L0 (pre-market), 95 cycles since 07:00; Webull connected, not halted; cash $934.51, 0 open. |
| B2 | No new errors overnight | The log since 16:08 ET: 0 tracebacks, and only the known, allowlisted ERROR lines | **0 tracebacks.** 2 sandbox read timeouts (20:54, 02:04), each recovered on the next cycle; about 3 a day since 9/22 (watch item). Since the 07:00 boot: only the endpoint `#` line and the known replay line. |

## C. At and after the open (only a live market can show these)

| # | what | how | result |
|---|---|---|---|
| C1 | Webull option quotes are real-time in session | 09:35 ET read-only probe on the production data key: `quote_time` against the wall clock, for 10+ contracts | |
| C2 | The bot's first cycles are sane | First 10 cycles: chain age, candidates, refusals by rule, orders. Read-only | |
| C3 | Webull as the bot's live price source | Only after a restart onto HEAD, which needs the operator's go (section D) | |
| C4 | Exits v2 stop resting at Webull | Not before Mon 9/28: it needs a restart, then the paper acceptance run A0-A9 on a real position | |

## D. The decision that is the operator's

The strict gate refuses a restart until all 11 gates pass. Gates 5 (real-time data in session), 9 (exits
protected) and 10 (controlled replay) cannot pass before 09:30. The morning report states the facts for A1-A9,
and the operator chooses between:
- **keep the running code** for Friday (the strict rule, and the default); or
- **restart onto the verified HEAD while flat.** Before 09:00 ET, or mid-session while flat, through the tested
  blue-green script, with the boot checked by hand.

## E. Trading on Webull real-time data today (operator request, Fri 01:10 ET): the no-skip sequence

The quote overlay never refreshes bid or ask (`quote_overlay.py:91`). So real-time PRICES need Webull as the chosen
chain: `TBOT_WEBULL_CHAIN=1`. The runbook forbids arming it blind; it arms only after at least 30 in-session cycles
of `scripts/measure_webull_chain.py` pass design §7.

| # | when (ET) | step | who | result |
|---|---|---|---|---|
| E1 | now, before 06:15 | Make `.env` line 43 exactly `WEBULL_DATA_ENDPOINT=api.webull.com`. Put the note on its own line above; no `#` beside the value. **Do not add `TBOT_WEBULL_CHAIN` yet.** | operator (only the operator edits `.env`) | |
| E2 | now | Pre-open dry run of the measurement tool, 3 cycles, production data key, read-only (the market is closed, so ages are stale by design; this proves the tool works) | assistant | **Tool works end to end.** 3 cycles, 0 breaker opens, 25 requests/cycle, 3.8-5.6 s/cycle, listing 4,668, near expiry present, parity gap $0.02. After hours: hot coverage 0.886 (gate ≥0.99) and 2 of 3 cycles refused (the builder refuses a book under 0.90; designed). Ages 34,198 s and stock print 19,797 s, stale because the market is closed. **In-session M3 coverage is the gate to watch.** `docs/audit/webull-chain-measure-preopen-2026-09-25.json` |
| E3 | now | Test boot of HEAD with the chain ARMED, dry run, spare port, ledger copy (`bluegreen_restart.py --check-only` with the endpoint and `TBOT_WEBULL_CHAIN=1` in that process's environment only) | assistant | **PASS.** The blue-green boot of `fefe26f` armed: boots, 2 cycles, replay ok, 12/12 endpoints. A direct router probe (`workflows/scripts/verify_webull_router.py`, `build()` called exactly as the service calls it, dry run, ledger copy) gives: fetchers `[webull_chain, cboe_delayed, nasdaq_chain(off), yahoo_chain(off)]`; `rank_every_cycle` True; the Webull reader built and the chain builder asked. After hours, Webull answered 'no data', which is the builder refusing a thin book, as in E2. The router fell back to Cboe (quality 0.611, flagged below the bar and beyond the ceiling). Designed behaviour on both sides. **The first in-session proof that Webull wins is E6.** |
| E4 | now | Adversarial read-only audit of the armed path, with refuters: price correctness (no delayed-quote correction on a real-time book), order safety, health and rate limits, gate sufficiency, and a GO/NO-GO sheet | workflow | **Done: `docs/audit/WEBULL-ARMING-READINESS-2026-09-25.md`** (49 agents, 2 refuters per serious finding). Verdict: **ARM AT ~10:00 IF THE GATES PASS**; no code needed. Blockers: B1 `.env:43` (operator); B2 the 30-cycle measurement (scheduled); B3 no-bid representation, now **answered by a read-only probe: bid sent as '0.00', never omitted**, so not blocking (re-check at 09:40). Watch items after arming: N3 the delayed-quote correction can nudge a real-time buy limit up (watch `/api/freshness` shifted_count); N1 an omitted theta disables the decay exit (count zero-theta rows). Code fixes after today. |
| E5 | 06:20 / 07:00 / 07:03 | Merges held; HEAD test-booted; kickstart; boot checked by hand. With E1 done, the 07:00 boot runs the Webull OVERLAY (sizes, greeks, stamps) on the Cboe book | assistant | **Booted clean at 07:00 on `ee914a5`**, the test-booted commit. 'LIVE VENUE ARMED ... api.sandbox.webull.com' from the `*_PAPER` keys, so the WB-4 rename is proven by a real boot. `/api/webull` connected, not halted; cash **$934.51, 0 open**; 0 tracebacks, 0 legacy-name warnings. **E1 NOT DONE:** `.env:43` still has `#`, so the overlay is off. A2: the armed path changed since the audited 528d0f5 (EXV-1, REST3-3, DEF-2, DEF-1). **Delta review verdict: UNCHANGED**: arm at ~10:02 if the gates pass. R10 can only refuse fewer entries (brute-forced over 145,291 curves); metering only counts; 417 handling and the true-leg switch are dormant. New watch N17: do not change band settings on arming day. P2 reads quality from `chain_attempts`. Appended to the readiness sheet. |
| E6 | 09:30:30 to about 10:01 | In-session measurement, 30 cycles, read-only, outside the bot. Gates M1-M7 per design §7 | scheduled | |
| E7 | about 10:02 | GO/NO-GO against the sheet from E4. **GO:** the operator adds `TBOT_WEBULL_CHAIN=1`; then, **while flat**, a test boot of the armed config followed by the safe restart (`bluegreen_restart.py`). **NO-GO:** do not arm; report the failing gate | assistant + operator | |
| E8 | after arming | Verify live: `/api/blockers` shows `webull_chain` chosen, per-row quote ages real-time, the first cycles sane, 0 errors. Rollback: remove `TBOT_WEBULL_CHAIN` and restart while flat | assistant | |
