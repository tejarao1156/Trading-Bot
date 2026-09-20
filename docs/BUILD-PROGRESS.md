# 🔨 Build in progress — implementing the PRD

**Auto-refreshes every 60s.** Last update **04:44:15 ET** (Sun 20 Sep).

`████████████████████` **20/20** agents reported · running 204 min

Five **file-disjoint** blocks in parallel. Each runs **Build → adversarial
Review → Fix → independent Verify**, and every regression test is
**mutation-proven**: reinstate the defect, confirm the named test fails.

---

## Block A — News sources

*the ONLY lever on whether the bot trades*

- wire nhtsa (tier-one, guard the silent-empty trap)
- wire nasdaq_halts (tier-one; ToS unverified, recorded honestly)
- port sec_edgar to data.sec.gov — fixes a LIVE robots violation
- fix bing_news: HTTP 200, 662 bytes, ZERO items, 90.5% of the corpus

## Block B — Risk caps

*REFUSALS — can only withdraw a trade, never add one*

- R2 must test the resulting POSITION, not the order ($466 vs a $248 cap)
- the per-symbol cap is a CONFIG value — the number stays yours
- pass carried_by explicitly (0.5367 TRADE vs 0.2260 hold)
- wire the age floor into R9 — it has NEVER bound

## Block C — Staleness & health

*urgent — before Monday 09:30 ET*

- session-aware staleness: a weekend is a normal quiet spell
- a dead CRITICAL source = L2_DEFENSIVE, may_open FALSE — no entries
- a repeated empty-200 must degrade: a 200 is not health
- the router ceiling must read the same age R9 reads

## Block D — Learning record

*the rate formula is CORRECT — untouched*

- 6 of 13 round trips reach NO learning record (46% of the evidence)
- lessons.json still holds net=710.17 against a true ~228.67
- independent_n reports 108 independent where there are 3 — Wilson 6x narrow

## Block E — Evidence & maths

*no trading change — accuracy only*

- greeks solved at ARRIVAL, not when struck — 15.8x better agreement
- implied_vol fabricates 1e-4 / 5.0 instead of refusing
- resolve_after compared as TEXT in SQL — 9 rows due 4h early
- yahoo known-flags; expiry year guessed while published

---

## What happens when it finishes

1. I merge **one block at a time** with a full regression between each
2. Safe restart, verify the book **to the cent**, update the board
3. **`docs/MISSING-INPUTS.md`** — everything *you* need to supply

### The one decision that is yours

**Block B changes what the bot trades.** The cap is built as a **config
value defaulting to your existing 25%** — the fix is *the cap holds at
whatever number you set*, not *the cap gets smaller*.

Measured: with R2 working, **Friday goes from +$281.35 to +$120.85**, because
86% of Friday came from three lots of one contract reaching **47% of your
float** against a 25% cap. Every other block is strictly additive.

### Please do not message while this runs

Incoming messages interrupt running agents. One fix round stalled six times
and produced nothing. Progress now survives via incremental commits, but each
interruption still costs a restart.
