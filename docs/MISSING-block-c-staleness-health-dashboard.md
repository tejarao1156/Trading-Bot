# What is missing — Block C (staleness, health, the dashboard)

**2026-09-20.** Block C is built, tested and committed. This file is the other
half: **what I could not measure, what I had to infer, and what only you can
supply.** Nothing below is an estimate presented as a measurement, and where I
could not verify something I say so in those words.

Each item says **what is missing**, **what it costs**, **what I did instead**,
and **exactly what you can add**.

---

## 0. Read this first — one thing I removed on purpose

Before this change, `cboe_delayed` read **DEAD** every night. It is marked
`critical`, and a dead critical source routes the capability ladder to
`L2_DEFENSIVE`, whose `may_open` is `False` and whose `size_multiplier` is
`0.0`. So the bot could not open a position at Monday's open until a feed
republished.

That was **not** a safeguard anybody designed. It was a health check judging a
weekday cadence against a weekend. But while it was there, it happened to stop
the bot trading off Friday's book on Monday morning — so removing it means the
*real* guards have to hold:

| the real guard | owner | state |
|---|---|---|
| chain router ceiling reads the calendar-floored age | **Block C — done** | ✅ committed |
| `r9_quote_freshness` reads the same floored age | **Block B** | ⚠️ not mine; must land |
| the dashboard shows the floored age | **Block C — done** | ✅ committed |

**If Block B does not land, the router is stricter than R9 out of session** —
the safe direction, but the router's own docstring then claims a mirror that
does not exist. Block B must call
`tbot.market_calendar.age_at_least_s(claimed, now, measured=...)`. It is the
same function the router and the dashboard call. Nothing else.

---

## 1. 🔴 `capability_event` has **0 rows**. The table has no writer.

**MEASURED**, read-only against `~/.trading-bot/tbot.sqlite3`:

    sqlite> select count(*) from capability_event;
    0

The schema has been there since the first commit. `CapabilityLadder` keeps its
transitions in a Python list (`self.history`) and nothing writes them down.

**What it costs.** Three things, and the third is the expensive one:

1. There is **no record of when the bot was at L2 rather than L4**, so the
   effect of this very change cannot be verified from the ledger afterwards —
   only from a process that happens to be running.
2. CLAUDE.md rule 5 — *"Periods when the system was degraded are excluded from
   learning"* — **cannot be applied point-in-time.** The learner has no way to
   ask "was the system degraded when this outcome resolved?"
3. It is the `market_session` defect again: a table in `schema.sql`, tested,
   and never called. `src/tbot/storage/sessions.py` was written to fix exactly
   that for a different table, and its docstring says so.

**What I did instead.** Nothing — the writer belongs in `app.py`, which is not
Block C's file, and guessing at it would collide with another block.

**What you can add.** Say the word and it is one function next to
`record_exchange_session`, idempotent on `(at, level)`, called from wherever
`ladder.evaluate(...)` is called in `Engine.tick`.

---

## 2. 🟠 Nobody recorded **how each feed's cadence was measured**

`expected_gap_s` is a single number per source. My session-aware fix has to
know whether that number is a *weekday publishing* cadence (so a weekend must
not count against it) or a *wall-clock* cadence that already contains nights.

**What I did instead — an inference, stated as one.** The test is the exchange
calendar's own session length: a cadence **shorter than one session** cannot
have been measured across a night, because a feed whose p90 inter-item gap is
24 minutes publishes many times inside a single session. A cadence longer than
a session already spans closed hours and is left on the wall clock.

It sorts the live sources correctly — `marketwatch` (1,440 s) and
`cboe_delayed` (900 s) are corrected; `benzinga` (28,800 s) and `electrek`
(146,880 s) are not, and both stayed impaired in the Monday replay. And the
only provenance written down anywhere agrees with it: `pr_newswire`'s note says
*"p90 inter-item gap 960s"* across the twenty items the feed returns.

**But it is still an inference from the size of a number.**

**What you can add:** a `cadence_basis` field on `SourceSpec`, one of
`"weekday_intraday"` / `"wall_clock"`, with the measurement window beside it —
*"p90 over the 20 items returned on 2026-09-08"*. That replaces a derivation
with a fact. `sources.py` belongs to **Block A**, so I did not touch it.

---

## 3. 🟠 Nobody has measured **when each feed actually publishes**

I count publishing time as the **regular exchange session only** (09:30–16:00
ET). That is the narrow choice on purpose — it can only ever *find* staleness a
wall clock would also have found, never hide it — but it is not the truth for a
newswire. Press releases go out premarket and after the close, and the live
data proves it: at 05:20 UTC on **Sunday**, `globe_newswire` was 3,436 s behind
and `pr_newswire` 1,700 s behind. Both had printed on the Saturday.

**What it costs.** At Monday 09:35, a newswire that last printed at 15:55 on
Friday carries 3,900 seconds of "market time" and reads DEGRADED — when in
reality it will have published half a dozen times in premarket. It self-clears
on the first poll, and it is only ever L3, never L2. Small, but it is noise.

**What you can add:** a measurement per feed — *over four weeks, what fraction
of items were published outside 09:30–16:00 ET?* — and the publishing window
becomes the feed's own instead of the exchange's.

---

## 4. 🔴 `cboe_delayed`'s content clock moves in ~70-minute jumps against a
900-second cadence

**MEASURED**, from `source_health_event` on your ledger:

    2026-09-20T01:52:59Z   healthy    staleness 1,244 s   error_count 0
    2026-09-20T02:03:01Z   degraded   staleness 1,846 s   error_count 0
    2026-09-20T02:48:05Z   dead       staleness 4,550 s   error_count 0
    ... and the same sawtooth on 2026-09-19T22:49 / 22:56 / 23:41

`error_count` is **0 through every one of them.** The source never failed a
request. Its *content timestamp* simply does not advance for ~70 minutes at a
time, and a 900-second cadence declares it dead between jumps.

Across the whole recorded window (2026-09-19T05:51Z → 2026-09-20T05:39Z, 166
transitions): **28 DEAD transitions, and 26 of them on a source with
`error_count == 0`** — feeds that were answering, declared dead on content age
alone.

> **Stated honestly:** all 166 of those transitions are outside trading hours,
> but so is the entire window — it starts on the Saturday. That figure measures
> how the bot behaves over a weekend. It is **not** evidence about weekdays, and
> I am not presenting it as such.

**What I did instead.** Session-aware staleness makes the weekend sawtooth
disappear, because all of it is zero market seconds. **It does not fix the
in-session case.** If Cboe's file genuinely refreshes every ~70 minutes during
the session too, that source will still go DEAD mid-session and still route the
ladder to L2.

**What you can add / what needs measuring:** poll
`cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json` once a minute for a
full session and record how often the payload's own timestamp changes. If the
answer is ~70 minutes, `expected_gap_s=900` is simply the wrong number for this
source and should be the p90 of the measured refresh interval. **This is the
single most likely remaining cause of a Monday that cannot open.**

---

## 5. 🟠 `liveness_ts` was written to prevent this exact failure and is not
preventing it

`ChainSnapshot.liveness_ts` (`data/chain.py:574`) says, in its own docstring:

> *"without this property, every cycle between 16:00 ET and 09:45 ET in which
> Cboe wins the router would forbid opening a position — including the first
> fifteen minutes of the session."*

That is precisely what was still happening on the live process this weekend.
`liveness_ts` returns `None` whenever `underlying_realtime is False`, and Cboe's
underlying **is** measured as sharing the book's cutoff — so for Cboe the
property answers `None` every time and the caller falls back to the age.

**Not verified:** I did not trace which of the two writers
(`data/sources.py:779` or `app.py:3814`) actually set the timestamp that
produced the sawtooth above. Both are outside Block C's files.

**What you can add:** ask whoever owns `app.py` to trace it. My change makes the
symptom disappear out of hours; this would fix the mechanism.

---

## 6. 🟡 No chain source stamps a per-contract quote time. **Everything about
age is an assumption.**

**MEASURED**, read-only at 2026-09-19T19:35Z and again today over 6,120 rows:

    age_is_measured = 1   on   0 rows of chain_summary
    nasdaq_chain.data_age_s = exactly 900 on all 5,339 of its rows
    quoted_at (per contract)  None on every row

So `r9_quote_freshness` has spent its whole life comparing one constant against
another, and the calendar floor I added is the *only* thing that has ever made
that gate bind outside a session. Inside a session there is still nothing.

**What you can add:** a source that stamps quotes. The Webull overlay exists and
`data/webull_quotes.py` says it "ships disarmed". Enabling it, or any vendor
feed with a real per-quote timestamp, turns three gates from assumptions into
measurements. That is a credentials/terms decision, not a code one.

---

## 7. 🟡 The empty-200 threshold of 3 has no measured basis

`consecutive_unusable >= 3` degrades a source. Three because that is the number
`consecutive_failures` already uses for DEAD — a consistency argument, not a
measurement.

**Why it is probably safe:** an RSS body carries the source's whole recent
window, so a *quiet* feed republishes the same timestamped items and does not
produce an empty parse at all. Only a truncated or error body does.

**What you can add:** over a week, count how often a healthy feed returns a body
with no timestamped items. If the answer is "never", 3 is generous and could be
2. If some feed does it routinely, that feed needs its own limit.

**Also not verified by me:** the PRD's claim that `bing_news` returns *662
bytes and zero items*. I did not fetch the Bing URL — that measurement is Block
A's, and the query fix is Block A's too. What I changed is the health
*semantics*: a 200 that parses into nothing usable, three times running, now
degrades. If Block A's diagnosis is wrong, my change is still correct and
simply never fires.

---

## 8. 🟡 What I changed that you should know changes behaviour

| change | in session | out of session |
|---|---|---|
| session-aware staleness | **nothing** — market time equals wall time | weekday-cadence feeds stop ageing while the market is shut |
| router ceiling on the floored age | **nothing** — measured: **0** of 1,902 in-session rows change | every source is flagged `beyond_ceiling`; marks still work, entries were already impossible |
| dashboard reads the floor | **nothing** | the chain chip goes amber → **red**, "15m" → "≥1d" |
| empty-200 degrades | a feed answering with nothing drops the ladder to **L3** (half size, 0.75 ceiling) | same |

The last row is the one that can cost you a trade. `bing_news` supplies 90.5%
of the news corpus; if Block A's fix does not land and it keeps returning
nothing, it will now pull the ladder to L3 instead of sitting there reporting
HEALTHY. **That is the intended direction** — the bot should trade smaller when
its main news source is empty — but it is a sizing change and I am not calling
it cosmetic.

---

## 9. The four-part wiring check, as CLAUDE.md requires

| | `effective_staleness_s` | `consecutive_unusable` | `age_at_least_s` |
|---|---|---|---|
| **writer** | `SourceHealth.record_success`, every ingest | `Fetcher.record_content`, news stage, one per fresh body | computed on read from `data_age_s` |
| **its cycle** | 60 s trading loop | 60 s trading loop | on request |
| **reader** | `status()` → ladder; `/api/health` → Source health panel | `status()` → ladder; `/api/health` → "2x empty" | router ceiling, `/api/market`, `/api/freshness`, and **R9 once Block B lands** |
| **across a restart** | **lost** — `SourceHealth` is in-memory; every source returns to UNKNOWN and re-earns its status on the first poll. That is the conservative direction and is unchanged by this work | **lost**, same | stateless; nothing to lose |
| **per venue?** | n/a — per *source*, and the source name is the key | n/a | n/a |

The restart row is worth a second look: **nothing in the health record survives
a restart.** If you want "this feed has been empty for six hours" to survive a
deploy, `source_health_event` already exists and is written — it would need a
reader at startup. Not in this block.

---

## What I would do next, in order

1. **Measure Cboe's real refresh cadence** (§4). Most likely remaining cause of
   a Monday that cannot open.
2. **Write `capability_event`** (§1). One function; unblocks the degraded-period
   exclusion the learner needs.
3. **Confirm Block B wires R9 to `age_at_least_s`** (§0).
4. Record `cadence_basis` per source (§2) so §3's inference becomes a fact.
