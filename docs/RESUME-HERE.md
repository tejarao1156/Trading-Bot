# Resume here

**Paused 2026-09-20 ~10:30 ET.** Service stopped cleanly, book flat, tree clean.

    main      e7a77f6        ruff clean, suite exit 0, 0 FAILED / 0 ERROR
    equity    $1,103.9507    13 round trips, 0 anomalies
    service   STOPPED        book flat, nothing exposed

---

## ⏰ One thing happens without you

**`ai.wybe.tbot.morning-restart` is still loaded** and will bring the bot back
before Monday's open. **I left it on deliberately** — the merged code is
verified, the book is flat, and stopping it would mean missing Monday entirely.

**If you want it fully down until you decide on Block B:**

    launchctl bootout gui/501/ai.wybe.tbot.morning-restart

What it will do if left alone: open at **L3_REDUCED — half size**, and almost
certainly **not trade** (score 0.084 against a 0.40 bar, binding on news).
Before Block C it would have opened at **L2_DEFENSIVE, `may_open: False`** — no
entries at all.

---

## What is merged and live

| block | what |
|---|---|
| **A** | News: `nhtsa` + `nasdaq_halts` wired, `sec_edgar` off the robots-disallowed path. **All five tier-one sources now have fetchers** — three were advertised and absent |
| **C** | Session-aware staleness. **This is what keeps `may_open` true on Monday** |
| **D** | Learning record: 46% more evidence, the 710.17 corrected at rest, `independent_n` no longer 6× too narrow |
| **E** | Greeks priced when quotes were *struck*; `implied_vol` refuses instead of fabricating; `resolve_after` compared in Python |

All mutation-proven — every regression test was checked by reinstating its
defect and confirming the named test fails.

---

## 🔴 The decision waiting for you

**Block B is built, verified, and held** — 8 commits on
`worktree-wf_4ff69491-50c-2`.

Measured on your real fill table, Eastern session 2026-09-18:

    recorded            +281.35
    R2 alone            +115.52     -165.83
    carried_by alone     +52.68     -228.67
    BOTH (as built)      +52.68     -228.67   <- 81% of Friday

The breach it closes: three separate orders, one per 60-second cycle, into one
contract — **$152 → $307 → $466** against a **$248.48** cap. **47% of a $1,000
float in one option.**

| | |
|---|---|
| **A** | Merge as built. Cap holds at your 25% |
| **B** | **Raise the cap deliberately first, then merge** ← my recommendation |
| **C** | Leave out. The cap keeps saying 25% and permitting 47% |

---

## Your other four, all free, ~70 min

1. **`.env:43`** — strip the inline `#` comment (1 min)
2. **Rotate** Supabase · OpenRouter · Cloudflare (15 min)
3. **Read Tradier's professional-status terms** — real-time options at **$0/mo**,
   19 of 23 fields, and the per-side publisher timestamps this repo has never
   had on a single row (20 min)
4. **Open a Tradier account** if it clears (30 min)

**Do not chase Webull.** Their docs say the consumer OPRA subscription does not
carry to OpenAPI.

---

## What I would do next, in order

1. **Block B**, whichever option you pick
2. **Verify at Monday's open** — `realtime_spot` is the one green I could never
   confirm with the market shut, and the NHTSA rotation needs ~30 min after a
   restart to cover all three feeds
3. **The news-latency problem you identified** — corroboration needs two
   independent outlets, so the bot can only ever *confirm what is already
   priced*. First-party sources (X/Truth Social syndication, SEC the instant it
   posts) would change that. It is the most important unsolved problem here and
   the only one that could change whether this makes money

---

## The honest state

**More honest, not more profitable.** Four blocks made it stop fabricating
values, stop misreporting its own P&L, and stop reading a shut market as a dead
feed. None of it makes the bot trade.

Record stands at **13 round trips, Wilson 13.81% against a 19.50% break-even**,
and the exit study came back **0.09 SE from zero**. Refusing to conclude is the
correct outcome at this sample size.

Full detail: `MISSING-INPUTS.md` · `PRD-fixes-today.md` · `STATUS-BOARD.md`
