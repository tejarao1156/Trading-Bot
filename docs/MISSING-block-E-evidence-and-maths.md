# What block E is missing, and what only you can supply

Block E is **§3.1–§3.5 of `docs/PRD-fixes-today.md`** — the evidence-and-maths
block. All four blocking review findings are fixed and committed. This file is
the other half of the answer: **what I could not measure, what I had to assume,
and the two decisions that are yours rather than mine.**

Nothing here is a guess. Every number was read out of your own store
(`~/.trading-bot/parquet/option_book`, read-only) or a primary source, on
2026-09-20.

---

## 0. The one-line summary

> The block's headline numbers are now reproducible to the digit — except the
> one that moves money, which rests on **9 snapshots over 2 days** because
> **your option-book store is only 3 market days old**. Everything else is
> measured on six-figure row counts and held.

---

## 1. 🔴 THE REAL GAP — sample size, and only time fixes it

**The store holds 4 calendar days.** Every row of it:

| | |
|---|---|
| earliest row | 2026-09-16 15:10:53 ET |
| latest row | 2026-09-20 04:08:45 ET |
| market days with a session | **3** (Sep 16, 17, 18) |
| total rows | 1,722,853 |
| — `nasdaq_chain` | 1,526,740 |
| — `cboe_delayed` | 196,113 |
| — `yahoo_chain` | **0** |

The consequence, stated plainly:

| claim | population | verdict |
|---|---|---|
| greeks priced at the struck instant agree 9.8×–14.1× better with Cboe | 321 shared contracts × 4 named weekend snapshots | **holds**, and is now labelled with its instant |
| out-of-window reprice is a median −0.057% of mid | **196,616 rows**, 561 snapshots, 3 days | **holds** — a population statistic |
| 77.6% of Nasdaq rows are struck before `data_age_s` claims | **1,184,001 rows** | **holds** |
| 162 rows at `1e-4`, 1 at `5.0`; solved 4257→4094 | the 4,720-row fixture | **holds exactly** |
| **inside open+0–15m the reprice is −5.18%, max −18.2%** | **145 rows, 9 snapshots, 2 days** | ⚠️ **below the sample floor of 30** |

That last row is **the only place block E changes what the bot would do.** It is
now written into the code as *insufficient*, not as a finding — but it is still
the thing the change rests on.

### What I need, and it is not something you can paste in

**Roughly seven more market opens with the bot running.** The opening window
produces ~3–5 snapshots per day, so n≥30 arrives around **2026-10-01**. There is
no shortcut: the data does not exist yet.

### ❗ DECISION ONLY YOU CAN MAKE

Since this block, a Nasdaq book inside open+0–15m is gated at **17.5 hours old**
instead of 900 seconds, so `r9_quote_freshness` refuses it against the 1,200 s
ceiling. Three options:

| | what it does | risk |
|---|---|---|
| **A. Ship as built** *(what is committed)* | refuses entries in the first 15 min on a Nasdaq book | refuses on 9 snapshots' evidence |
| **B. Keep the greeks clamp, drop the R9 refusal until n≥30** | greeks corrected, gate unchanged | the snapshot says two things about its own age |
| **C. Hold the whole opening-window clamp until n≥30** | greeks stay as shipped in that window | prices a probably-stale book as live |

**My recommendation is A**, because B leaves one snapshot arguing with itself
and C is the silent optimistic assumption this repo was built to avoid — but the
evidence is genuinely thin and you should know that before it refuses a trade.

**Tell me A, B or C.**

---

## 2. 🔴 No venue has ever stamped a quote — a whole code path is dark

```
age_is_measured = True on        0 of 1,722,853 rows
quoted_at       = non-null on    0 rows
```

`ChainSnapshot.quote_age_for()` is a **worse-of three**: the declared age, the
pricing instant (new this block), and *any second venue's stamp on that exact
contract*. The third input **has never fired in production.** It is tested and
correct and has never run against a real stamp.

**What's missing:** `webull_quotes` ships disarmed. It is the only module in the
tree that can produce a `quoted_at`.

**What I need from you:** either

- **arm `webull_quotes`** (say the word and I will trace exactly what that
  takes and what it costs per cycle — the module is written, it is the switch
  that is off), or
- **name a credentialed feed** that publishes a per-contract quote timestamp.

Until then, the per-contract half of the freshness gate is a feature that is
built, tested and never called — the exact thing `CLAUDE.md` says is not a
feature.

---

## 3. 🟠 `ASSUMED_DELAY_S = 900` is a convention, not a measurement

Every Nasdaq row in the store carries `data_age_s` of **exactly 900.0**. Not one
other value. That 900 is "the conventional 15-minute delay for a free web
quote" — it is not something Nasdaq told us and not something we measured.

It now matters more than it did, because `quote_age_for` takes the worse of it
and the pricing instant, so in-session it **is** the gate.

**What would settle it:** either the vendor's own published delay for that
endpoint, or one stamped feed to measure against (same ask as §2).

**What I am NOT doing:** changing it on a hunch. A guessed 600 is no better
evidenced than a guessed 900.

---

## 4. 🟠 Zero Yahoo rows — a correction that cannot be measured

`yahoo_chain` prices its greeks at the **ingest instant** and does **not** clamp
to the last session close. That is stated in the code rather than fixed, and the
reason is that the store holds **0 Yahoo rows**, so there is nothing to measure
the correction on — and a change made only against tests has not been measured.

The source is off by default because its `robots.txt` is a blanket
`User-agent: * / Disallow: /`.

**What I need from you:** a decision, not data.

- leave it off permanently and delete the half-built path, **or**
- name a licensed equivalent, **or**
- say "clamp it anyway, unmeasured" — which I will do only if you say so in
  writing, because it would be a modelled correction quoted as a measured one.

---

## 5. 🟡 One weekend is not a replication

The 9.8× → 14.1× curve is beautiful and it is **one weekend**:

| nasdaq book ingested (ET) | `\|iv\|` as shipped | clamped | ratio |
|---|---|---|---|
| 2026-09-19 16:03:49 | 0.0154 | 0.0016 | 9.8× |
| 2026-09-19 19:49:31 | 0.0182 | 0.0016 | 11.5× |
| 2026-09-19 23:53:11 | 0.0212 | 0.0016 | 13.1× |
| 2026-09-20 03:38:34 | 0.0239 | 0.0017 | 14.1× |

All four clamp to the same instant — Friday 2026-09-18 16:00 ET — which is why
the clamped column barely moves. **The next weekend is the first real
replication**, and it costs nothing but waiting.

This is also the answer to "the report said 13.6× and the docstring said 14×":
both were true, at different instants, and neither was labelled. Now both are.

---

## 6. ✅ Something that looked like a gap and is not — recorded so nobody re-raises it

`vega_known` is True on only **212,636 of 1,722,853** rows (12.3%), and on just
**16,523 of 1,526,740** Nasdaq rows (1.08%). That looks alarming. It is not:

```
recorded_at bucket (ET)      nasdaq rows   vega_known
2026-09-16 12:00 … 09-19 12:00   1,538,538          0     0.0%
2026-09-19 18:00                    12,792      7,462    58.3%
2026-09-20 00:00                     9,061      9,061   100.0%
```

It is a clean before/after: every row predates the vega export landing, and
since it landed it is 100%. Nothing to fix. Recorded here so the next reader
does not spend an hour on it.

Likewise `iv == 0.0` appears on **0 of 1,526,740** Nasdaq rows — the 163
fabricated-volatility rows all carry `|delta| ≥ 0.9610` and never enter the
0.02–0.70 band the book records. That is the finding-1 conclusion, confirmed
independently against your own store.

---

## 7. ⚠️ Nothing in this block is running yet

The live bot at `127.0.0.1:8787` is on **`main`** (`4542693`, L0, 200 cycles,
market closed). My branch is `worktree-wf_4ff69491-50c-5` and is **not merged**.

Concretely, in the parquet being written right now:

- `greeks_solved_at` — **column does not exist**
- `iv_known` — **column does not exist**

Every row recorded before the merge reads back NULL on both, which is by design
(a study can tell the corrected rows from the old ones rather than averaging two
tiers) — but it means **the measurements above are replays, not observations of
the fixed code in the wild.** `CLAUDE.md` is explicit that five real bugs here
were invisible to review and obvious on the first live run.

**What I need:** your go-ahead to merge, and then one full session of live
running before anyone calls this verified.

---

## 8. 🔓 One claim I could not audit, stated rather than buried

The original block E report claimed **"25 defects reinstated, each named test
confirmed failing."** I cannot audit that set — I did not write it and the list
was not recorded. What I can say:

- The reviewer ran their own 25 and **4 survived the full suite.** All four are
  now killed (`quote_overlay:324`, `webull_quotes:376`, `option_book:391`,
  `broker/webull.py:2338`).
- One of those four had a test whose **docstring claimed coverage the body did
  not have** — it named a method, `webull._legs_from_order`, that does not
  exist. That is now a real test.
- In this session I proved **17 mutations**, every one killed, quoted in the
  commit messages.

So: the "25" is **not verified** and I am not repeating it.

---

## 9. What I would ask you for, in priority order

| # | what | why it is first |
|---|---|---|
| **1** | **A / B / C** on the opening-window refusal (§1) | it is the only thing that touches P&L, and it is live the moment this merges |
| **2** | Go-ahead to **merge and run one live session** (§7) | nothing here has been observed, only replayed |
| **3** | Arm `webull_quotes` **or** name a stamped feed (§2) | unlocks a gate input that has never fired |
| **4** | Confirm `max_chain_staleness_s = 1200` is what you want | it is now load-bearing where it never was |
| **5** | A ruling on `yahoo_chain` (§4) | half-built paths rot |
| **6** | Nothing — just let it run to ~2026-10-01 (§1, §5) | sample size and the second weekend |

---

## Appendix — how to reproduce any number above

Scripts are in
`/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/blockE/`
and each is read-only against your store:

| script | what it proves |
|---|---|
| `remeasure_163.py` | min `\|delta\|` 0.9610, max gamma 0.0028 (finding 1) |
| `recount_open_window.py` | 238 rows / 9 snapshots / 2 days (finding 3) |
| `measure_open_window.py` | the 100.0% → 0.0% identity step |
| `measure_r9_input.py` | 77.6% disagreement, 35.6 h max, 238-row blast radius (finding 4) |
| `pin_the_table.py` | the 9.8×–14.1× weekend drift |
| `verify_minus_057.py` | −0.057% / −$0.0031 outside, −5.18% / −$0.2577 inside |

Run any with
`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.venv/bin/python`.
