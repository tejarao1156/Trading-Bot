# What is missing — Block C (staleness, health, the dashboard)

**2026-09-20.** Block C is built, tested and committed. This file is the other
half: **what I could not measure, what I had to infer, and what only you can
supply.** Nothing below is an estimate presented as a measurement, and where I
could not verify something I say so in those words.

Each item says **what is missing**, **what it costs**, **what I did instead**,
and **exactly what you can add**.

---

## At a glance — what is missing, and who can supply it

Sorted by **who is blocked**, not by severity. The first row is the only one
that is yours alone and it takes ten seconds.

| § | what is missing | who | effort | what it costs while missing |
|---|---|---|---|---|
| **10** | **`.env` line 43 has an inline comment in the value** | **🔴 YOU — nobody else can** | **10 s** | **45 DNS failures an hour, live on your machine right now** |
| **4** | Cboe's **real** in-session refresh cadence | you or me, but only **on a weekday, in session** | 1 session | Cboe may still die ≈75 min after the open and pin the ladder to L2 |
| **3** | what fraction of each feed's items publish **inside** the session | a **4-week** measurement window | passive | §2's cadence correction stays an inference |
| **7** | how often a healthy feed legitimately returns an **empty** body | a **1-week** count | passive | the empty-200 threshold of 3 is a guess that matches `consecutive_failures` |
| **1** | `capability_event` **has no writer** (0 rows, since the first commit) | me — one function | ~1 h | no record of when the bot was degraded ⇒ the learner cannot exclude those periods |
| **5** | `liveness_ts` returns `None` whenever `underlying_realtime` is false — i.e. always, for Cboe | me | ~2 h | the thing written to prevent overnight DEAD does not prevent it |
| **2** | `cadence_basis` per source (how each number was measured) | me — one field | ~2 h | §2 is an inference from the *size* of a number |
| **6** | a chain source that stamps a **per-contract** quote time | 💵 a **vendor** | money | every per-contract age is the book's declared age; R9 has never had a measurement to read |

**Nothing above is an estimate presented as a measurement.** Where I could not
verify something I say so in those words — see §11 for the claims I withdrew,
including three of my own.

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
| `r9_quote_freshness` reads the same floored age | **Block B** | ⏳ in flight, verified |
| the dashboard shows the floored age | **Block C — done** | ✅ committed |

**Verified rather than assumed, 2026-09-20.** PRD §4.3 is titled *"Wire
`_age_at_least_s` into R9 **and** the router"* and §6 puts both halves in this
block. I did the router half only. That was not a silent reassignment and it
was not a free choice: `src/tbot/risk/rules.py` belongs to the risk branch,
which has already committed `92cd20a "R9 reads the exchange calendar, not the
assumed 900-second delay"` and also touches `order.py`, `engine.py`,
`config.py` and `market_calendar.py`. Two branches editing one file is how a
clean night becomes a bad merge.

**Until it merges the router is stricter than R9 out of session** — the safe
direction, and a drift. The router's docstring used to claim the mirror already
existed; that claim is withdrawn and the true state is written where it was.
`test_the_ceiling_does_not_claim_a_mirror_that_r9_has_not_got` **fails the build
the moment R9 starts reading the floor**, so whoever merges Block B is told to
delete that paragraph rather than trusted to remember.

### ⚠️ Merge note — **one calendar fact, two implementations**

Verified with `git merge-tree` (a pure computation; nothing was checked out or
merged):

```
Block C vs Block D   exit 0   clean
Block C vs Block B   exit 1   CONFLICT (content): src/tbot/market_calendar.py
```

The conflict is not cosmetic. **Both branches added a function computing the
same calendar floor, independently, into the same file:**

| | Block C | Block B |
|---|---|---|
| function | `age_at_least_s(claimed_age_s, now, measured=)` | `seconds_since_last_close(ts)` |
| returns | the worse of the claim and the floor | the floor alone; callers take `max` |
| read by | router ceiling, `web.api._age_at_least_s` | `r9_quote_freshness` |

That is precisely the failure
`tests/test_the_ceiling_and_the_gate_read_one_age.py` exists to prevent — *"a
copy is how a ceiling and a gate drift apart while both look correct"* —
arriving from two directions at once. After the merge the ceiling and the gate
will agree **by coincidence, not by construction.**

**This nearly slipped past my own tripwire.** It checked only for
`age_at_least_s`, so Block B's R9 would have gained the floor under the other
name and the test would have stayed green while the router's docstring went
stale. It now checks **both** spellings, and its failure message says to
consolidate them. Proved by dropping Block B's actual `rules.py` and
`market_calendar.py` into this tree: the test fails with the consolidation
instruction, and passes again when reverted.

**Corroboration worth noting:** Block B independently measured the worst
understatement as **262×** at `2026-09-14 09:27:31 ET`, 900 s against
235,651 s. That is the same row I found (`13:27:31Z` UTC, 261.8×). Two agents,
two queries, one answer.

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
| empty-200 degrades | a **non-sparse** feed answering with nothing drops the ladder to **L3** (half size, 0.75 ceiling) | same |
| empty-200 on a **sparse** feed | **nothing** — counted and drawn, never acted on | same |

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
| **reader** | `status()` → ladder; `/api/health` → Source health panel | `status()` → ladder **for non-sparse sources only**; `/api/health` → "2x empty of 3" | router ceiling (`ChainAttempt.ceiling_age_s`), `/api/market`, `/api/freshness`, and **R9 once Block B lands** |
| **across a restart** | **lost** — `SourceHealth` is in-memory; every source returns to UNKNOWN and re-earns its status on the first poll. That is the conservative direction and is unchanged by this work | **lost**, same | stateless; nothing to lose |
| **per venue?** | n/a — per *source*, and the source name is the key | n/a | n/a |

**Every field `/api/health` serves now has a reader, and a test derives the list
from the endpoint rather than from anybody's memory.** Three were being served
to nothing — `unusable_limit`, `consecutive_failures` and `sparse` — and the
first of those shipped inside the commit that added the test meant to catch it,
because the test hand-listed three field names. `_health_payload_keys()` now
parses the route's own payload literal out of the AST.

**The two chain ages are separate fields with separate provenance**, because
one of them leaves this module:

| | `ChainAttempt.age_s` | `ChainAttempt.ceiling_age_s` |
|---|---|---|
| what it is | what the **source said** (`data_age_s`) — recorded | that **floored by the calendar** — derived |
| who reads it | `app.py` → `SourceHealth.record_success(content_ts=…)` → `/api/health` | the router ceiling, `describe()` |
| why it matters | it becomes a **publisher content timestamp** | it is not a timestamp anybody published |

They were briefly one field. Measured at Friday 22:21 ET: `age_s` 900 → 22,860,
and the health record's `last_content_ts` moved to **16:00:00** — the exchange
close, served as though Cboe had stamped it.

The restart row is worth a second look: **nothing in the health record survives
a restart.** If you want "this feed has been empty for six hours" to survive a
deploy, `source_health_event` already exists and is written — it would need a
reader at startup. Not in this block.

---

## 10. 🔴 ONLY YOU CAN FIX THIS — `.env` line 43

**This is PRD §4.5, it is the third item of this block, and my report dropped
it silently.** The reviewer caught that and they are right. It is not in the
diff because it *cannot* be: `.env` is gitignored and operator-owned. But
"not mine to edit" is a reason to write it down, not a reason to omit it.

**Verified on your machine just now, without reading the value:**

```
.env line 43   WEBULL_DATA_ENDPOINT   length=31   has_inline_comment=YES   has_space=YES
```

`load_dotenv` strips whitespace and quotes and **deliberately does not strip an
inline comment**, because a secret may legitimately contain `#` and silently
truncating a credential is the worse failure. So the value arrives as the
31-character string `api.webull.com      # only if y`, the spaces get
percent-encoded into the host and everything after `#` becomes a URL fragment.
That is the **45 DNS failures an hour** in `docs/PRD-state-of-the-system.md`.

### What to do

Open `.env`, go to line 43, and move the comment onto its own line:

```ini
# only if you have production data entitlement; sandbox is the default
WEBULL_DATA_ENDPOINT=api.webull.com
```

…or, if you do **not** have that entitlement, delete the value entirely and let
`DEFAULT_DATA_ENDPOINT` (`api.sandbox.webull.com`) stand.

### What it does and does not buy

**It does not make Webull data usable.** Two independent blockers were measured
and this removes the second. The first is the credential: both
`api.webull.com` and `api.sandbox.webull.com` answered
`{"error_code":"UNAUTHORIZED","http_status":401}` to the `WEBULL_DATA_*` pair
(measured 2026-09-19, **not re-run since**, because re-running means asking a
venue). Fixing the typo turns "cannot resolve" into "401". **That is a better
error, not a working source.**

The code-side half is already done and is not waiting on you:
`endpoint_problem()` refuses the malformed string **by name** and `from_env`
returns `None` rather than quietly dialling the sandbox instead — because a book
read from a venue you did not configure is a provenance lie.

---

## 11. Corrections to my own Block C report

The rule is "report what was measured, and say when something was not
verified". An adversarial reviewer found six blocking defects and a list of
claims they could not verify. Every one is settled below — **made true, or
withdrawn.**

### Withdrawn

| claim | the truth |
|---|---|
| "4 commits on branch `base_tsla`" | **Wrong.** The work is on `worktree-wf_4ff69491-50c-3`. `base_tsla` is the main checkout and has none of Block C. Nothing is merged. |
| "no file in `risk/`, `learning/`, `data/news.py`, `data/sources.py` or `compute/` touched… the router change affects only *what may be preferred*" | **The file list was right and the conclusion was wrong.** The router change reached `app.py:3813` through `ChainAttempt.age_s` and moved what the health record stores. Now decoupled; see §9. |
| `max_age_s`: the floor is "the *same function* R9 … read" | **False when written.** `grep -n age_at_least_s src/tbot/risk/rules.py` returns nothing. Withdrawn from the docstring and replaced with the real state; see §0. |
| `market_seconds_between`: the narrow window "can only ever *find* staleness … never hide staleness from it" | **Inverted.** Counting more window is the *stricter* reading; the regular-session window is the *lenient* one. Corrected, with the measured cost — before the bell, a feed silent since Friday reads HEALTHY at 0 s effective. |
| headline "entries not blocked Monday" | **Overstated.** True for the *weekend* cause. The in-session Cboe sawtooth (§4) crosses DEAD at 4,550 s, so if it recurs Cboe dies ≈75 minutes after the open and the ladder returns to L2. §4 always said this; the headline did not. |

### Corrected in my favour and against it

* **Worst understatement.** My report said 238×
  (`2026-09-14T07:35:49Z nasdaq_chain`, 900 s vs 214,550 s). The reviewer found
  258.5× (`2026-09-14T13:29:45Z cboe_delayed`, 912 s vs 235,785 s). My own
  re-pass found worse still: **261.8×**, `2026-09-14T13:27:31Z nasdaq_chain`,
  900 s vs 235,651 s. All three verified against the store. **I understated my
  own case.**

* **"impaired 12 → 3".** Both my number and the reviewer's are right; they
  count different things. `health.py:554` excludes `UNKNOWN` from `impaired`,
  and only `impaired` drives the ladder. **Replayed against the live
  `/api/health` payload read from the running bot at Monday 09:35 ET:**

  ```
  BEFORE  cboe_delayed dead (wall 129,742s)  critical dead ['cboe_delayed']
          impaired(12)  ladder L2_DEFENSIVE  may_open=False  size=0.0
  AFTER   cboe_delayed healthy (effective 300s)  critical dead []
          impaired(3) ['benzinga','bing_news','electrek']
          ladder L3_REDUCED  may_open=True  size=0.5
  ```

  That is the claim reproduced on live data rather than on a recorded replay.

### Still not verifiable, and I am not pretending otherwise

* **All 174 `source_health_event` rows fall between 2026-09-19 05:51Z and
  2026-09-20 06:23Z and ZERO are in session.** The reviewer confirmed this
  independently. So **no weekday comparison exists for any health claim here**,
  including the cause of the Cboe sawtooth. I cannot distinguish "Cboe refreshes
  every ~70 minutes" from "the bot only *obtains* a fresh Cboe body every ~70
  minutes". Those have different fixes and §4 treats only the first. **This is
  the single biggest hole in Block C's evidence.**

* **`bing_news` "662 bytes, zero items"** is Block A's measurement, not mine. I
  made no network request to any news source. The health semantics I changed are
  correct either way.

---

## What I would do next, in order

0. **Fix `.env` line 43** (§10). Ten seconds, yours alone, live right now.
1. **Measure Cboe's real refresh cadence** (§4). Most likely remaining cause of
   a Monday that cannot open.
2. **Write `capability_event`** (§1). One function; unblocks the degraded-period
   exclusion the learner needs.
3. **Confirm Block B wires R9 to `age_at_least_s`** (§0), and delete the
   divergence paragraph the failing test points at.
4. Record `cadence_basis` per source (§2) so §3's inference becomes a fact.
