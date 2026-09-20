# Block D — what is missing, and what only you can supply

**2026-09-20, second revision — after an adversarial review.** Block D
(PRD §1.3, §1.4, §1.5) is built, tested and measured on the live store. This
file is the other half: the things I could **not** close, each with what I
measured, why I stopped, and the one decision or file that would close it.

Nothing here is an estimate presented as a measurement. Where I did not verify
something, it says so — and this revision removes two places where the previous
version said "I did not verify" and I have since gone and verified them.

---

## Read this first — the five things, ranked by what they cost you

| # | what it needs from you | effort | what it buys |
|---|---|---|---|
| **§4** | **merge and restart** — nothing else | 2 min | the store stops saying $710.17; the dashboard starts saying where each sample came from |
| **§2** | **say yes to a ten-line repair script** | 10 min | 7 shadow predictions come back from permanent UNKNOWN. `mean_reversion` goes from nothing graded to 0 from 5; `opening_drive` 3 → 4 independent windows |
| **§1** | **a broker statement or an old `tbot.sqlite3`** for 2026-09-09 to 09-11 — you may simply not have one | yours | 3 more graded outcomes, 12 of 13 → 15 of 16 |
| **§3** | **three decisions**: a measured base rate, how many rules were tried, and what the control stream records | a conversation | the evidence gate can be run honestly at all. It binds nothing today and binds everything the day the floor is cleared |
| **§6b** | **confirm one thing**: is `lessons.json` deliberately the only copy? | one line | either a comment in the code, or a small mirror |

§5, §6a and §7 need nothing from you. They are recorded so they are not
rediscovered.

---

## What is already done, so you know what is *not* on this list

| | measured before → after |
|---|---|
| `independent_n` | **108 → 3** on the live record. The gate line went from *"108 clears the sample floor"* to *"INSUFFICIENT — 3 against a floor of 30"* |
| the interval beside it | **[1.4%, 9.1%] → [6.1%, 79.2%]** — it was 9.5× too narrow |
| round trips reaching the learner | **7 of 13 → 12 of 13** |
| `opening_drive` | **n=3 → n=8**, `needs` 27 → 22 |
| the $710.17 on disk | **→ $228.67**, `net_source: ledger`, discredited figure kept beside it |
| what the bot trades today | **unchanged.** Both paths still `adapted=False`, confidence 0.5500 |

### And what the review then found and this revision fixed

| what was wrong | what it is now |
|---|---|
| The one strict guard meant to fail the build when the wiring landed was **blind** — it read a 200-character text window and the author's own comment pushed `conn=conn` to offset 822. Its sibling asserted the app was **unwired** and passed **green** while it was wired | Both are AST checks over `app.py`. `recalibrate` is passed `conn=self.conn` explicitly so the claim is true at **both** sites, not true by fallback |
| `net_discredited` was **destroyed on the second restatement**. Proven on a live copy: `-56.32` was gone from the file after one more ordinary trade resolved | The **first** withdrawn figure is kept for ever. A measured net superseded by a newer measurement is *not* filed as discredited |
| The correction key digested **12** decision ids where the measurement graded **8** — a key over a superset cannot tell a replay from a new measurement | Keyed on exactly what `grade_paths` grades, via one shared definition |
| `venue_recovered`, `venue_disagreed` and the set-aside count were **global totals stamped into every path**. `mean_reversion` published `venue_recovered: 5` having recovered **0** | Every counter is that path's own |
| One set-aside counter merged *"correctly excluded for ever"* with *"nobody has supplied these fills"* — the exact decision this document asks you to make | Four counters, and the one you can act on is named: `set_aside_no_fills` |
| **Nothing read** `venue_recovered`, `venue_disagreed`, `net_correction` or the restatement report. `restate_path_performance()`'s return value was thrown away at its only call site, with no log line on the branch that rewrote $710.17 | Drawn on the dashboard, served by `/api/learning`, logged at INFO, and guarded by a test that fails the build if a new field is added with no reader |
| `load()` began writing the primary store, and `save()` **deletes the rows `load()` skipped**. One unparseable lesson would have been erased on the first restart | Skipped rows are kept verbatim and written back. Nothing is lost, nothing duplicates |
| A test docstring claimed the grid case catches an off-by-one sweep. **It does not** — measured, `>` instead of `>=` still yields 5 and the test still passes | Claim withdrawn, and the frontier has its own test named after that mistake |

---

## 1. Three trades predate the fill ledger and cannot be recovered from this machine

**Measured read-only, now on three independent routes rather than one.**

```
fills in the ledger            26
earliest fill                  2026-09-14T09:47:29 ET
fills on 2026-09-09/10/11      0, 0, 0

order_events rows for the three decision ids                       0, 0, 0
fills for the three CONTRACTS, joined by contract_id not by key    0, 0, 0
the complete list of 52 distinct idempotency keys                  none from
                                                                   those dates
```

The previous revision checked only the first of those, and the reviewer was
right to say so: a fill could in principle have been filed under a different
key shape. It was not. There is no trace of these three trades in this database
under any key, any contract id, or any date.

Those three lessons exist in `lessons.json` with `venue: null`. The ledger has
no order and no fill for any of them, so **neither where they executed nor what
they made can be established**, and inventing either is the failure this whole
subsystem exists to prevent. They stay set aside — correctly, and the record now
says so in a field of its own: `set_aside_no_fills: 3`.

> ### What I need from you
> A **broker statement, an export, or an older copy of `tbot.sqlite3`** covering
> **2026-09-09 to 2026-09-11**. If the fills exist anywhere, importing them
> turns **12 of 13 into 15 of 16** and moves the drive three outcomes closer to
> the floor. If no such record exists, say so and I will mark these three
> permanently unrecoverable in the code rather than leaving them looking like an
> open question.

---

## 2. Seven predictions were scored unknowable against data that was on disk

Not five — **seven.** The previous revision counted only the `mean_reversion`
rows. Two `opening_drive` rows have the same defect and were missed.

**Measured against the recorded option book (tolerance 900 s):**

| id | signal | contract | resolve_after | nearest snapshot | bid | part written |
|---|---|---|---|---|---|---|
| 3 | opening_drive | TSLA260921P00355000 | 11:54:00 ET | **20.2 s** | 1.34 | **+1.8 min** |
| 4 | mean_reversion | TSLA260921C00375000 | 12:12:03 ET | **48.8 s** | 0.72 | **+16.7 min** |
| 5 | mean_reversion | TSLA260928C00390000 | 12:16:04 ET | **9.6 s** | 1.56 | **+12.7 min** |
| 6 | mean_reversion | TSLA260928C00390000 | 12:17:04 ET | **48.4 s** | 1.59 | **+11.7 min** |
| 7 | mean_reversion | TSLA260928C00390000 | 12:18:04 ET | **9.5 s** | 1.59 | **+10.7 min** |
| 8 | mean_reversion | TSLA260921C00372500 | 12:23:05 ET | **21.4 s** | 1.02 | **+5.7 min** |
| 9 | opening_drive | TSLA260921P00352500 | 12:24:05 ET | **21.3 s** | 0.80 | **+4.7 min** |

### The mechanism, which the previous revision could not settle

The last column is the answer. **The book was readable and did not yet contain
the row.** The option book recorder compacts every `option_book_compact_every`
cycles — 30 by config, so up to half an hour of snapshots sit in a buffer —
while `resolve_due` runs on the very next cycle after a hold elapses. It found
nothing in parquet, wrote `resolution="UNKNOWN", resolved=1`, and a scored row
is never re-checked. The snapshot landed 1.8 to 16.7 minutes later.

Corroborating: `resolve_due` logs `shadow loop: option book unreadable` at ERROR
when the load fails. That line appears **zero times in 43.1 MB of `tbot.err.log`**.

Three of the seven are `TSLA260928C00390000` — the contract the account actually
bought that morning.

### Fixed in code, for every FUTURE prediction

A prediction is now **deferred**, not scored, while the recorder has written
nothing for that contract past the window its exit could be in. That is a
measured condition, not a timer: a book that demonstrably *has* passed the
instant still scores immediately, so no evidence is delayed. `LATE_BOOK_GRACE_S`
(4 h) bounds it so nothing waits overnight for a snapshot that is never coming.

**MEASURED on a writable copy of the live store, the seven rows reset to
pending and resolved against the real book:**

```
opening_drive    unknown 2 -> 0    wins 4 -> 5    independent_n 3 -> 4
mean_reversion   unknown 5 -> 0    0 wins from 5 LOSS   independent_n 0 -> 1
```

`mean_reversion`'s shadow record goes from *"nothing graded"* to **0 wins from
5**. That is worse news, and it is the honest direction.

> **Not verified, and I will not pretend otherwise:** the parquet directory's
> state *as it was* at 12:13 on 2026-09-18 is gone and cannot be replayed. What
> is measured is that the snapshots exist within tolerance and that the parts
> holding them were written minutes after the resolution instant. Those two
> together establish the mechanism; they do not reconstruct the directory.

> ### What I need from you
> **A one-off repair of seven rows in the live database.** The code fix helps
> every future prediction and cannot help these seven: they carry `resolved=1`
> and are never re-checked again. Clearing `resolved`/`resolution` on ids
> **3–9** and letting the next cycle score them against the now-complete book
> recovers all seven — measured above. That is a write to the live store while
> the bot is running, which is your call and not a worktree's. **Say the word
> and I will write the repair script**; it is about ten lines and idempotent.

---

## 3. There is no base rate, so the evidence gate cannot be run at all

`scripts/shadow_report.py` says it plainly, and it is right to:

> *base rate: not computed — no unconditioned control stream is shadow-recorded
> yet, so a base rate would be fabricated.*

`evidence.admits()` compares a Wilson lower bound against **the rate over the
same windows with no condition applied**. Without that stream the gate cannot be
called honestly, so it never is — even once the sample floor is cleared.

Worse, on the live acting path: `app.py` calls
`earned_confidence("opening_drive", …)` and passes **only** `break_even`. So it
takes the defaults:

```
base_rate          = 0.50      # the default
hypotheses_tested  = 1         # the default, so no Bonferroni correction
```

`evidence.py`'s own docstring contradicts the first one by name:

> *Not 0.5. TSLA fell on 62% of the windows in the week this was written, so a
> rule that says "go short" starts at 62% before it knows anything.*

**A 50% base rate where the true one is ~62% makes the gate easier to pass, in
the loosening direction.** It binds nothing today — n=8 against a floor of 30 —
but it will bind the first day the floor is cleared, which is the worst possible
moment to discover it.

> ### What I need from you
> 1. **A measured base rate for the opening drive**, over the same windows the
>    drive trades. I can compute it from the daily bars — say the word and it
>    becomes a config value with its measurement date attached, rather than a
>    default nobody chose.
> 2. **How many rules were tried** to arrive at the opening drive as it stands.
>    If the honest answer is more than one, `hypotheses_tested` must say so —
>    twelve rules turned a z=2.42 finding into noise on 2026-09-16.
> 3. **A design decision on the control stream:** what does the shadow loop
>    record as "the unconditioned case"? Every cycle's top candidate regardless
>    of signal? A random contract in the same delta band? This is a judgement
>    about what the bot is claiming an edge *over*, and it is yours.

---

## 4. The live `lessons.json` still says $710.17 until you restart the bot

The correction is in the code and runs on `load()`. It has **not** been applied
to `~/.trading-bot/lessons.json` from this worktree, on purpose: the bot is
live, and a worktree does not get to rewrite a running service's state.

```
on disk now        mean_reversion.net_after_costs = 710.17   (written 09-18 14:53)
GET /api/learning  net_after_costs: null,
                   net_source: "stale_precorrection",
                   net_discredited: 710.17
the ledger         +$228.67
```

**What the restart will write, measured on a byte copy of the live store:**

```
mean_reversion   n=4  net  228.67  ledger   discredited 710.17
                 venue_recovered 0   set_aside 0
opening_drive    n=8  net  -59.64  ledger   discredited -56.32
                 venue_recovered 5   set_aside 4
                   set_aside_simulated  1   (2026-09-14, out for ever)
                   set_aside_no_fills   3   (09-09/10/11 — §1)
```

A second start is byte-identical and writes nothing (`saved: false`), and the
discredited figures now survive every later restatement, which they did not
before this revision.

> ### What I need from you
> **Merge this branch and restart the service.** Nothing else. The dashboard
> will then show, beside each strategy, where its sample came from and how much
> was set aside and why — and a line saying what the startup restatement
> changed, which previously happened in complete silence.

---

## 5. Nothing adapts until the bot actually trades

**Measured, after the five recovered outcomes:**

```
opening_drive    n=8   needs 22 more    adapted=False   confidence 0.5500
mean_reversion   n=4   needs 26 more    adapted=False   confidence 0.5500
```

At the PRD's measured **2.3 graded outcomes per day**, the drive is ~**10
trading days** from the floor and mean_reversion ~**11** — *and only if the bot
trades.* Today it does not, and no amount of work in this block changes that.

This is not a defect. It is the honest state of a system with 13 trades, and
every trade it has ever made used the untouched 0.55 prior.

> ### What I need from you
> Nothing for Block D. **The lever is Block A (news).** Block D made the
> evidence 71% larger and cost nothing; only trading makes it bigger still.

---

## 6. Two smaller things, flagged rather than fixed

**6a. 81 shadow rows carry a vega that cannot be trusted.**

```
shadow_prediction   115 rows
vega IS NULL          0
vega = exactly 0.0   81
```

Those 81 predate the `vega_known` flag, so a real zero and an uncomputed one are
now indistinguishable. `cycle_at` dates them and that is not a substitute.
**Unrecoverable — nothing to add, just do not use those 81 for vega work.**

**6b. The `reflection` table in SQLite is empty.**

```
reflection   0 rows
decision    32 rows
```

The learning record lives **only** in `lessons.json`. That is consistent with
"local disk is the primary store", and the file is written atomically with a
`.bak` — but there is exactly one copy of everything this bot has learned. The
skipped-row fix in this revision makes that single copy strictly safer (an
unparseable lesson is no longer deleted by the next save), which raises rather
than lowers the value of a mirror.

> ### What I need from you
> Confirm that is intended. If it is, I will say so in the code so the empty
> table stops reading like a missing writer. If it is not, the mirror is a
> small piece of work.

---

## 7. One hazard verified but not yet reachable on your data

The reviewer asked whether `independent_rows`'s sort could meet a **naive
datetime among aware ones** and take `scripts/shadow_report.py` down with a
`TypeError`. **Yes, it could** — `record_forward_cycle` normalises to UTC only
`if tzinfo is not None`, so a naive value handed in is stored and read back
naive.

**Measured on the live store: 115 rows, 230 timestamps, 0 naive, 0
unparseable.** So it has never happened here. It is guarded anyway — such a row
is excluded from the timeline, counted and logged, never assigned a guessed zone
— and the report now prints UNKNOWN instead of crashing when no window can be
placed at all.

**Nothing needed from you.** Recorded so it is not rediscovered.

---

## What I would not do, and why

| | |
|---|---|
| **Change the learning-rate formula** | It is correct. Moving toward the Wilson **lower** bound is the rule working, and its docstring names why |
| **Lower the floor of 30** | Making learning "work" by lowering the bar manufactures an edge from noise |
| **Use `independent_windows` as the PRD literally specified** | It is `bars // hold_bars`, exact on a regular grid, and this stream is not one. Fed a row count it returns **0**; fed the span it returns **12** for windows nobody observed. It is used as the test **oracle** instead, and the module says so out loud |
| **Split set-aside the way the review specified** | The review said to split on `not venue` vs `venue in SIMULATED_VENUES`. That reports **simulated = 0** on the live record, because `recorded_venues` deliberately withholds simulated trips — so the 09-14 simulator trip arrives looking exactly like a lesson with no round trip at all. The split needs the ledger's **tiers**, which nothing was asking for. Said loudly rather than built to a wrong spec |
| **Repair the seven UNKNOWN rows** | It writes to the live store while the bot is running. §2 — yours to authorise |
| **Write to the live `lessons.json`** | Same reason. §4 |

---

*Every figure above was measured read-only on `~/.trading-bot/` and the live API
on 2026-09-20. Where something was not verified, it says so.*
