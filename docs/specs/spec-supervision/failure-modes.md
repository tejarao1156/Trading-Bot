# Failure modes — every gap found 2026-09-21 and 2026-09-22

The evidence behind SPEC-supervision, and the complete open-gap list. Each row
carries where it was measured, so a later reader can re-derive it rather than
trust this file.

## Closed — merged and verified

| # | Gap | Evidence | Landed |
|---|---|---|---|
| 1 | `_legs_from_row` could not read the venue's nested rows, so `reconcile` reported *"the venue reports 0 order(s)"* against real ones — **a venue fill could not be discovered at all** | 71 of 71 live rows returned `[]`; after the fix `reconcile` reported **57** and found `TSLA260925P00357500 x1 @ $1.02`, a position the book never knew it owned | `62a0501` |
| 2 | Protective stops placed against that broken parser → `protection_state` UNKNOWN forever → `_release_before_exit` blocked every exit | **244 / 198 / 129** consecutive blocked cycles; 4 hours, −$53, six buys and zero sells | disarmed, then `62a0501` |
| 3 | The 25% per-position cap tested one order's `net_debit`, so six lots of one contract passed it | `C397.50` reached **31.5%** of float — 126% of the cap then in force | `7764fde` |
| 4 | Every order carried a limit and a fill and nothing subtracted them | 8 residual columns on `fill`; 39 rows now carry `limit_residual` | `879c22e` / `613dd7b` |
| 5 | An outage was being learned from as if it were a market condition | degraded windows now excluded | `38e46a3` / `50c0c56` |
| 6 | The simulator closed six lots that were open at Webull | 3 fills at 09:32:41 stamped `venue=simulator` against `venue=webull` lots. The only venue comparison anywhere ran on the branch that **adds** to a position and merely relabelled it `"webull+simulator"`; the closing branch did not look at all | `980a37e` |
| 7 | Those phantom closes graded as **live evidence** in the learning record | `calibration._classify` reads the *lesson's* venue first; `Reflection.venue` is the **entry** venue. `opening_drive` n=14→8, wins 5→2, net −$121.36→−$59.64 — **43% of the path's record** | `09fe4e4` |
| 8 | The venue guard made the ledger unreplayable — `apply_fill`'s raise escaped `rebuild_portfolio`, which replays every fill ever recorded | Reproduced on a copy of the live ledger. `build()` calls it inside no `try`; with `KeepAlive` + `ThrottleInterval 30`, **every start would traceback and relaunch every 30 seconds**, positions unmanaged. The suite was 3,814 green throughout | `2c0f617` |

**Caught by the independent verifier, not by the suite.** #8 is the one that
matters most for process: no test replayed a production ledger, so 3,814 green
said nothing about whether the bot could start.

## Open — built, awaiting verification

| # | Gap | Evidence | Where |
|---|---|---|---|
| 9 | `app.py:4036` — `_live_broker(...) or SimulatedBroker(...)` installs a simulator on three silent paths: not armed, credentials absent, construction raised. **None looks at what the book holds** | this is how 2026-09-21 19:17 happened | Group A, fix at `3acff70`, review clean |
| 10 | `venue_halt_reason` is **structurally incapable** of halting a simulator desk — by design, per its own docstring. Correct for a desk that was always a simulator; exactly wrong for one that was *supposed* to be on a venue | the ladder read **L4 for all 14 hours** | Group C, fix at `b63c6c4`; reviewer found BLOCKING *"nothing calls the new guard"* |
| 11 | `_unsettled` never clears. An order the venue has no knowledge of is reported forever and blocks re-placing that decision for the session | ghost `ccb1f0c8…`; `_read_open_rows()` returns 0 rows; **56** repeats in the last 3,000 log lines | Group D, at `7fba81d`; reviewer found a BLOCKING settling regression |

## Open — not started

| # | Gap | Evidence | Owner |
|---|---|---|---|
| 12 | `_deferred_exit_cycles` is written (`engine.py:2152`) and cleared (`:2008`) and **never read** | counted to 244 and escalated on none | CAP-2 |
| 13 | No notification path exists anywhere in `src/` | grep: no webhook, smtp, slack, telegram, push. 61 MB log, 347 unread `ERROR` | CAP-3, CAP-4 |
| 14 | Nothing proves supervision itself is alive | a notifier that dies quietly reproduces the original failure one level up | CAP-5 |
| 15 | `WEBULL_DATA_ENDPOINT` carries a trailing `#` comment inside the value, so measured quotes are **OFF** | 16 boot errors in the live log; the value may also be the wrong host | CAP-7 + operator |
| 16 | `WEBULL_DATA_APP_KEY` / `_SECRET` are still 21- and 24-char placeholders | fail silently rather than at boot | CAP-7 + operator |

## Open — operator items, outside this spec

| # | Item | State |
|---|---|---|
| 17 | The Cloudflare tunnel has **no authentication** — it publishes equity, positions, fills and filesystem paths to anyone with the URL | `cloudflared` running now; declared a non-goal here |
| 18 | Credentials pasted into a chat transcript — Supabase, OpenRouter, Cloudflare | rotate when convenient |
| 19 | **155 git worktrees** accumulated from agent runs | harmless, but it makes `git branch -a` unreadable |

## The pattern worth keeping

Five of these — #2, #6, #9, #10, #12 — are the same defect wearing different
clothes: **a mechanism that was present, correct in isolation, and never
consulted by the thing that needed it.** The counter that counted to 244. The
venue comparison on the wrong branch. The guard that could not halt the case it
existed for. Each had passing tests.

CLAUDE.md already names this — *"a component that is built, tested and never
called is not a feature"* — and it was written after five instances in one day.
This week produced five more. The rule is right and restating it has not been
enough; CAP-5 exists because the only reliable version is a mechanism that
**fails visibly when it stops being consulted.**
