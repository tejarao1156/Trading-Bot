# Block D — what is missing, and what only you can supply

**2026-09-20.** Block D (PRD §1.3, §1.4, §1.5) is built, tested and measured on
the live store. This file is the other half: the things I could **not** close,
each with what I measured, why I stopped, and the one decision or file that
would close it.

Nothing here is an estimate presented as a measurement. Where I did not verify
something, it says so.

---

## First, what is already done (so you know what is *not* on this list)

| | measured before → after |
|---|---|
| `independent_n` | **108 → 3** on the live record. The gate line went from *"108 clears the sample floor"* to *"INSUFFICIENT — 3 against a floor of 30"* |
| the interval beside it | **[1.4%, 9.1%] → [6.1%, 79.2%]** — it was 9.5× too narrow |
| round trips reaching the learner | **7 of 13 → 12 of 13** |
| `opening_drive` | **n=3 → n=8**, `needs` 27 → 22 |
| the $710.17 on disk | **→ $228.67**, `net_source: ledger`, discredited figure kept beside it |
| what the bot trades today | **unchanged.** Both paths still `adapted=False`, confidence 0.5500 |

---

## 1. Three trades predate the fill ledger and cannot be recovered from this machine

**Measured, read-only:**

```
earliest fill in the ledger   2026-09-14T13:47:29.240610+00:00
fills total                   26   (webull 24, simulator 2)
order_events rows for
  entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0     0
  entry|2026-09-10|TSLA260918C00385000:buy:1|1|2.52#0     0
  entry|2026-09-11|TSLA260914C00370000:buy:1|1|2.28#0     0
```

Those three lessons exist in `lessons.json` with `venue: null`. The ledger has
no order and no fill for any of them, so **neither where they executed nor what
they made can be established**, and inventing either is the failure this whole
subsystem exists to prevent. They stay set aside — correctly.

> ### What I need from you
> A **broker statement, an export, or an older copy of `tbot.sqlite3`** covering
> **2026-09-09 to 2026-09-11**. If the fills exist anywhere, importing them turns
> **12 of 13 into 15 of 16** and moves both paths three outcomes closer to the
> floor. If no such record exists, say so and I will mark these three
> permanently unrecoverable in the code rather than leaving them looking like an
> open question.

---

## 2. Five predictions were marked UNKNOWN while the data was on disk

All five `mean_reversion` shadow predictions — **100% of that signal** —
resolved `UNKNOWN` with `exit_source = NULL`. They should not have.

**Measured against the recorded option book (tolerance is 900 s):**

| contract | resolve_after | nearest snapshot | bid there |
|---|---|---|---|
| TSLA260921C00375000 | 12:12:03 ET | **48.8 s** | 0.72 |
| TSLA260928C00390000 | 12:16:04 ET | **9.6 s** | 1.56 |
| TSLA260928C00390000 | 12:17:04 ET | **48.4 s** | 1.59 |
| TSLA260928C00390000 | 12:18:04 ET | **9.5 s** | 1.59 |
| TSLA260921C00372500 | 12:23:05 ET | **21.4 s** | 1.02 |

Every one is comfortably inside the tolerance with a usable bid. The book holds
**684,104 rows and 660 contracts** for 2026-09-18.

`resolve_due` scores a prediction once and never looks again — deliberately, so
it stops being re-checked every cycle. That design turns a *transient* lookup
failure into a **permanent** UNKNOWN.

**What I did NOT verify:** whether the book was readable at the instant the
resolution pass ran. I have the data as it is now, not the process's view of it
then. It is either a write/read lag or a failed load, and the logs from that
session would settle it.

> ### What I need from you
> 1. **A decision:** may an `UNKNOWN` be re-checked a bounded number of times
>    (say, once more an hour later) before it becomes final? That needs a
>    column on `shadow_prediction` — **`storage/shadow.py`, which belongs to
>    Block E**, so I did not touch it.
> 2. **The `err` log for 2026-09-18 around 16:16 UTC**, if it still exists. If
>    it carries `shadow loop: option book unreadable`, that is the answer and
>    the fix is different (and smaller).
>
> Worth doing: it is **5 of the 7 UNKNOWN rows**, and it is the entire
> `mean_reversion` shadow record.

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
on disk now      mean_reversion.net_after_costs = 710.17   (written 09-18 14:53)
GET /api/learning  net_after_costs: null,
                   net_source: "stale_precorrection",
                   net_discredited: 710.17
the ledger         +$228.67
```

> ### What I need from you
> **Merge this branch and restart the service.** On the next `load()` the file
> is corrected to $228.67, the discredited figure is kept beside it, and the
> write is stamped with a deterministic key so no later restart can apply it
> twice. Verified on a byte-identical copy: second load is byte-identical,
> `saved: false`.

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
`.bak` — but there is exactly one copy of everything this bot has learned.

> ### What I need from you
> Confirm that is intended. If it is, I will say so in the code so the empty
> table stops reading like a missing writer. If it is not, the mirror is a
> small piece of work.

---

## What I would not do, and why

| | |
|---|---|
| **Change the learning-rate formula** | It is correct. Moving toward the Wilson **lower** bound is the rule working, and its docstring names why |
| **Lower the floor of 30** | Making learning "work" by lowering the bar manufactures an edge from noise |
| **Use `independent_windows` as the PRD literally specified** | It is `bars // hold_bars`, exact on a regular grid, and this stream is not one. Fed a row count it returns **0**; fed the span it returns **12** for windows nobody observed. It is used as the test **oracle** instead, and the module says so out loud |
| **Touch `storage/shadow.py`** | Block E's file |
| **Write to the live `lessons.json`** | The bot is running. That is your call, not a worktree's |

---

*Every figure above was measured read-only on `~/.trading-bot/` and the live
API on 2026-09-20. Where something was not verified, it says so.*
