# The held-position watch (HELD-WATCH-A: the data plane and the publish half)

Read first: `CLAUDE.md` sections 1, 2, 4, 6, 7 and the working-practice rules on timeouts, breakers,
rate limits and threads. The design note this implements is
`docs/audit/research/held-watch-2026-10-13.md` (13 Oct 2026); this group is its **part A** and
nothing of part B.

## What it is, in one paragraph

The loop decides once a cycle (60 s). The one gap in it is the idle wait after a cycle. While a lot
is held, that wait is spent reading the held contracts (one batched option request) and TSLA's print
(one stock request) every `held_watch_seconds` (5), **publishing** the fresh marks to the dashboard
and **recording** each tick to disk. It places no order, calls no engine method and changes no exit
decision: the engine still decides once a cycle, on the cycle's own book. The operator's words
(13 Oct 2026): "the data is getting updated every one minute ... it has to update every one or two
seconds ... because in one minute, everything might change" and "I want something real-time".

**What it is not.** It is not real time. REST polling cannot fund 1 to 2 s without starving the
chain scan (the scan alone is p50 28, p99 43 of the 48 cap); 1 to 2 s needs the push transport
(REALTIME-FEED, unmeasured). It does not make the engine act on a tick (part B, behind
`held_watch_mode: act`, which is **reserved and refused**: "act is not built yet"). It does not
change one exit decision, one order, one limit or one risk rule. **No live cadence has been
measured**, and the design note's model is optimistic by about 10x against the live refusal rate
(0.1% modelled, about 1.4% observed on 13 Oct).

## The four things CLAUDE.md asks of a feature

| | |
|---|---|
| **Writer, and its cycle** | `Application._watch_tick`, on the loop's own thread, every `held_watch_seconds` inside the idle gap of each cycle while a long lot is held at this broker's venue. Inputs: `WebullChainBuilder.refresh` (one option request for every held contract, one stock print). |
| **Reader, and where it is visible** | `/api/positions` (a row's `mark` is the newer of the cycle's and the watch's, with `marked_at`, `mark_age_s`, `mark_source`, `mark_stale`, `mark_basis`), `/api/account` (equity priced with the same marks, `mark_age_s` of the OLDEST mark), `/api/health` (one `held_watch` row), the page's mark cell, a per-gap INFO line, the boot line, and `data_dir/held_watch/<ET date>.jsonl`. No new route. |
| **Across a restart** | Nothing in memory is relied on. The shared rate ledger still carries the window (another writer's sends count against this process); the first scan re-teaches the reservation its request count and until then the watch asks nothing; the recorder reads its own file back for its keys; the dashboard reading is `None` until the first tick, and rows carry their cycle marks' age keys until then (G13). |
| **Which venue is asking** | The lots read are the long lots whose venue agrees with `engine.broker.venue` (or is unknown, as `venues_disagree` reads it). A lot at another venue is the interlock's to name, not the watch's to read. |

## The request budget (the arithmetic the code uses)

The option-snapshot endpoint is 60 per 60 s per `app_key`; the bot caps itself at **C = 48** (80%) in
one rolling ledger shared by every process on the key (`~/.trading-bot/webull-rate/`). The watch
counts on that same limiter and ledger. Let **K** be the scan's own option requests (the largest of
its last three scans that asked anything; a scan is 23 hot + 6 warm on 13 Oct, so K = 29), and
**R = 8** the reserve for the overlap of one cycle's tail with the next one's head.

* The watch's own share of any 60 s window: **S = min(held_watch_max_requests_per_60s, C - K - R)**
  (12 at most).
* A request goes out only if the watch's own sends in the last 60 s, with this one, are within S
  **and** the shared window (every process) still has `1 + R` free after it.
* A request the rule refuses is **skipped, never waited for**; the next tick tries.

| scan K | S | note |
|---|---|---|
| 21 | 12 | the ceiling binds |
| 27 | 12 | 13 would fit; the ceiling is 12 |
| 29 | 11 | the 13 Oct scan with its warm sweep kept |
| 34 | 6 | |
| 41+ | 0 | the scan wants the window; the watch asks nothing and says why |

While a lot is held and `held_watch_suspend_warm` is on, the scan's six warm batches (wings and GEX
only; no exit reads them) yield, so K is the hot band alone (23 on 13 Oct) and S is the ceiling.

The idle gap is the cycle's slack, not 60 s: a cycle takes 12 to 25 s and the watch starts nothing in
the last 5.5 s before the next one, so at 5 s there are about 7 to 9 ticks a minute, not 12. The stock
print is a separate endpoint with its own 60 per 60 s and its own ledger file (`stock_snapshot.json`,
cap 30) and the watch's own ceiling of twelve a minute (pinned by
`test_the_watch_took_the_scan_s_request_budget` at a two-second tick); the scan's once-a-cycle print is
not in that ledger, which the 30 covers.

**A tick never outlives the gap it was given.** One request is at most its connect plus read timeout,
5 s (`WATCH_REQUEST_WORST_S`). The sub-loop starts no tick in the last 5.5 s (that plus half a second
of bookkeeping), and the builder is told the seconds left and the worst case: a request is STARTED only
if its worst case still fits, and the stock print is not asked on a tick whose option request returned
nothing (it has already paid one timeout). Swept across start offsets with a venue that takes its full
timeout on both endpoints, the gap ends at its deadline
(`test_a_tick_extended_the_gap_it_was_given`); the first build, with a 4 s margin and no accounting,
began the next cycle 5.75 s late. The timeouts are per socket operation, not a wall-clock total: a
venue that trickles bytes could still overrun them, which is the SDK's and was not measured.

**Only the exchange session.** The watch ticks only while the exchange calendar says the session is
open (`session_for`, Eastern, half-open `[open, close)`, the calendar's own 13:00 on an early close).
A lot held past the bell, over a weekend or on a holiday is not read every five seconds (about 14 MB
of record a night, 52 MB a weekend); the dashboard says "the exchange is closed" with the reason and
the last marks keep their true, growing age.

**Breakers.** The watch has its OWN transient breaker (3 consecutive timeouts or connection errors,
then the same 30 s ladder), so a watch that times out can never put the scan's reader into a
cooldown. A 429, a 5xx, a 401 or anything unclassified is the venue answering and refusing: it goes
through the **shared** `_record_failure` exactly as if the scan had sent the request (a 429 is 900 s
for everyone, unchanged), and the watch itself then stays quiet for a further 60 s (`WATCH_BACKOFF_S`)
so it cannot be the request that re-probes a refusing host. The watch also asks nothing while the
shared reader is open, counting failures or half open: the scan's next request is the probe.

**Stamps.** Every send is stamped with the wall clock of the call. The builder's own
`_dispatch_instant` is not used: `_cycle_started` is set by the scan and never reset, so between
cycles it stamps a send as many seconds in the future as the scan was ago, and the window counts it
that much younger than it is (`test_the_watch_stamped_a_request_with_the_cycle_s_start`).

## What the page is told, and what it is not

A held contract's mark is the **mid of the venue's two-sided quote, as received**, dated by the
**older** of the receipt and the venue's own stamp of the last change: `marked_at` is that instant,
`mark_age_s` is now minus it, `received_at` and `quote_age_s` are served beside it and
`quote_stamp` says `stamped`, `unstamped` (the venue gave none: the receipt age is shown, labelled
"not stamped") or `future` (ahead of this machine's clock by more than the skew bound: "stamped in the
future", its age unknown). A one-sided, crossed, NaN or missing quote is **a gap, never a price**, and
so is a quote whose own stamp is older than the exits' fresh-bid bound
(`ExitRules.trail_max_quote_age_s`, 30 s, the number `quick_profit_bid` refuses a bid older than,
read off the rules the engine is exiting on): the position keeps the cycle's mark, labelled the
cycle's, with its own age. A quote the exits would not sell off is never drawn "live". A watch mark
older than 15 s (a ticking watch over a slow quote, or a stopped one) is `mark_stale`. The overlay applies, per contract, only where the watch's mark is **dated newer** than the cycle's mark
of that contract (G13, 17 Nov 2026: it used to compare the watch's time with the cycle's own instant,
so a cycle that published a mark read off an 80-minute-old book replaced a watch mark seconds old); the
cycle's snapshot, marks, history and view are never written by the watch.

A **cycle mark is dated by its own book**: `marked_at` is `marks_detail_at` (the instant `get_marks`
measured the ages at) minus that contract's `Mark.effective_age_s`, `mark_age_s` is now minus that,
and `mark_stale` is `mark_age_s` over twice the cycle length. A mark whose age is unknown (no
detail row, NaN, infinite, negative) is `mark_stale: true` with `mark_age_s: null`: unknown is not
fresh. A lot with no mark at all has `mark_age_s`, `mark_source` and `mark_stale` all `null`. With
the watch off (or before its first tick) the rows and the account carry these keys too, so a stale
cycle mark is labelled in both modes; the promise "every payload is exactly what it was" holds
for everything but those age keys (`/api/account` gains `marked_at`, `mark_age_s`, `mark_source` and
`mark_stale`, the oldest priced mark's).

No freshmark shift is applied to a watch mark: a book seconds old has no age to correct, the shift
needs a second spot source the watch does not have, and a modelled number on a fresh book is
invention.

## Keys (all NEW on purpose: a settings row outranks a changed default)

| key | default | bounds | paper | prod |
|---|---|---|---|---|
| `held_watch_mode` | `publish` | `off`, `publish` (`act` refused: "act is not built yet") | free | may be `off`; never beyond `publish` |
| `held_watch_seconds` | 5.0 | 2 to 30 | free | floor 5.0 |
| `held_watch_max_requests_per_60s` | 12 | 6 to 24 | free | ceiling 12 |
| `held_watch_suspend_warm` | true | bool | free | free |

Every door applies the same rules: a settings row (`config_table.BOUNDS`, `FORMATS`), a `TBOT_*`
variable (`ENV_RANGES`; an unreadable mode is `off` at ERROR, never `publish`), the prod profile
(`PROD_HELD_WATCH`, applied after both, kept out of `PROD_PINNED`/`PROD_FLOORS`/`PROD_CEILINGS`
whose exact sets other tests pin and whose pin would force the watch ON on prod against a
rollback). The boot line states the value and the source of each (`value_sources`) and why the watch
is not running when it is not.

**Rollback is one row, and a restart.** SET `held_watch_mode` to `off` (a settings row or
`TBOT_HELD_WATCH_MODE=off`). It is a row to **keep**, not to clear: the default is `publish`, so
deleting it re-seeds it. `standing_rollback_rows` names it so a bare `config_sync --apply` leaves
it. With `off` the idle wait is the plain `self._wake.wait` of base_tsla: no object is built, no
request is made, no payload changes, and the warm sweep is not suspended.

## What was verified, and what was not

Verified by test (fakes and fake clocks, no network): the reservation arithmetic against two scan
sizes and a second process on the same ledger; a vendor that enforces 60 per 60 s and 429s; the
shared breaker's 900 s on a watch 429; the watch's own breaker never moving the shared one; stamps;
one-sided quotes never published; the loop's cadence, stop, flat-book, breaker, host-sleep and
failure paths; the overlay's newer-wins and staleness; the equivalence of every dashboard payload
with the watch off against base_tsla `527ef28` (byte-identical but one added row on
`/api/switches` for the new boolean key); every prod door; the recorder's idempotency.

**Not verified:** any live cadence or latency; whether the snapshot endpoint caches for N seconds
(a 2 to 3 s poll could return identical rows); the venue's quote update rate below 60 s; the real
overlap noise (modelled p99 14); whether the vendor's window is rolling or fixed; the paper venue's
behaviour under the watch; the sleep guard on a real sleeping Mac; any benefit to expectancy
(none is claimed: the watch changes WHEN a mark is shown, not what any rule decides). Also not
measured: how often the 30 s stamp bound turns a held contract's watch mark into a gap. The note's
own recorded book had no quote update at all inside 60 s for 7% of the low-delta pairs, so a quiet
contract may sit on the cycle's mark more often than a fast one; the recorder's `quote_age_s` and
`mark_gap` fields are what will say, after the first session that runs the watch.

## The in-cycle read (HELD-WATCH-ACT, 17 Nov 2026): the engine's own read, not the watch's tick

`held_watch_mode: act` stays reserved and refused. What the operator answered at 22:51 ET on 17 Nov
2026 ("yes to all", to a chat table whose row L2 read "Stop and target act on the watcher's prices |
The next night after R4, with your yes"; the wording "Change B: ... (D3)" is the plan file's; read as
yes to L2, a reading and not his words about L2: CLAUDE.md section 4 has the full quotation) is built
as a different thing, under a key of its own, `held_read_mode` (`off`, `shadow`, `act`; paper
default `act`; a prod profile or any real-money credential runs `off`). Why not the watch's tick
(option 1 of `docs/audit/research/held-watch-act-2026-11-17.md`): a tick is 8 to 190 s old at the
exit stage, usable in 18 of 68 cycles on 17 Nov, and the watch is silent exactly when the scan is
failing (its gate holds while the shared reader counts a failure). So the engine asks once, itself.

* **When.** Only for a held `long_term` lot at this broker's venue whose chain quote is missing or
  older than the exits' fresh-bid bound (30 s), inside the session. A healthy cycle sends nothing.
* **What.** `Engine._held_read_picks`, at the top of `_run_exits`, calls `held_reads`
  (`tbot.data.webull_held_read.HeldReader`): one batched option request on the shared reader
  (`WebullQuotes.held_snapshot`, the watch's request behind a gate that holds only for an open
  breaker), counted on the scan's own rolling window before it is sent and never waited for.
* **The price.** The lot's quote AND its mark both come from that one read (a stale level beside a
  fresh spread fires a false stop); the decision is the same `long_term_exits.decide`, the order is
  the same one `broker.submit` in the same loop, and the age is measured at the instant of the
  decision, not at the receipt. Two-sided, stamped, stamp at most 2 s ahead of the clock, at most
  30 s old, or no sale.
* **Not here.** No other strategy's lot is read. The cycle's own marks (equity, kill switch,
  drawdown) are unchanged. No confirmation rule for a stop (decision O2 of the brief, open). The
  dashboard's stale-mark labelling (Q1) is a separate change.

## Not built here (part B and later, named so nobody mistakes the key for it)

`act` (the engine's exit action on a tick), `_exit_one`, `marks_from`, the confirmation rule, the
redefined give-back, the entry-ask refresh (`purpose="entry"` is refused by `refresh`) and the
measurement script. The recorder's file is the dataset the later group must be replayed on before
it may sell anything; at about 1.5 independent windows a session the 30-window floor of CLAUDE.md
section 5 is roughly four weeks away.

## Proposed CLAUDE.md paragraph

(For the lead to place; this group does not edit `CLAUDE.md`.)

- **A watch reads; it never decides, and its budget is the scan's.** The held-position watch
  (`held_watch_mode`, `docs/held-watch.md`) spends the idle gap between cycles reading the held
  contracts and TSLA and publishing the marks. It counts on the scan's own rolling ledger and sends
  only inside `min(12, 48 - the scan's own requests - 8)`; a request the rule refuses is skipped,
  never waited for, and a 429 on it opens the shared breaker for 900 s exactly as the scan's would.
  A one-sided quote is a gap, not a mark, and so is a quote whose own stamp is older than the
  exits' fresh-bid bound: a mark is dated by the older of its receipt and the venue's stamp, never
  by the receipt alone ("a measurement makes the book look older, never younger"). It reads only
  while the exchange is in session, and no request starts that could not finish before the next
  cycle is due. `act` is reserved and refused ("act is not built yet"):
  a mode that exists as a spelling and not in the code is a setting that works and does nothing.
  Rollback is one row to SET (`held_watch_mode` off), then a restart; with it off the loop is
  base_tsla's, byte for byte. Paper and prod both run `publish`; prod may switch it off and never
  runs it faster than 5 s or above 12 requests a minute. **Not measured:** any live cadence. The
  design note's model is optimistic by about 10x.

## Amended 22 Nov 2026: the watch keeps trying (HELD-READ-EVERY-5S, `held_read_keep_trying`)

With `held_read_keep_trying` ON (paper only) the watch no longer goes silent for a slow host. The
idle loop keeps its 5 s step through a shared pause, a run of timeouts, a connection error or a
server error. It stops sending for two reasons only: a rate limit (HTTP 429: 60 s, then 120, 300
and 900 s when repeated with no answer between, counted from the answer) and a refused credential
(HTTP 401 or 403: 60 s, drawn red on the health row). A tick that may not send says why on its
reading. The stock print keeps the strict gate, and so does the chain scan. Without a scan count
(after a restart) it assumes 40 requests. One request needs one request of the shared window (the
8-request reserve is dropped), and its own ceiling of 12 a minute stays. OFF, everything above is
the text of this file as it was. The paragraph "a 429 on it opens the shared breaker for 900 s
exactly as the scan's would" still holds for the scan, the listing, the stock print and the entry
read, and the 900 s is still set after a held 429; the held read alone goes back after the short
wait. Entry: `CLAUDE.md` section 4, HELD-READ-EVERY-5S.
