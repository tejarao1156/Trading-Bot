# 🔍 Validation in progress

**Auto-refreshes every 60s.** Last update **00:55:27 ET** (Sun 20 Sep 2026).

---

## Wave 1 — system validation

`████████████████████` **43/43** agents · 100% · ✅ COMPLETE · running 93 min

**Report:** ✅ `docs/VALIDATION-end-to-end.md` — 61,689 bytes

| # | dimension |
|---|---|
| 1 | does the self-learning loop close? |
| 2 | where is the edge supposed to come from? |
| 3 | built, tested, never called |
| 4 | docs vs code vs live |
| 5 | are the 18 risk rules coherent? |
| 6 | upstream/downstream + UI, line by line |
| 7 | config and threshold coherence |

## Wave 2 — data accuracy & build quality

`████████████████████` **26/26** agents · 100% · ✅ COMPLETE · running 93 min

| # | dimension |
|---|---|
| 1 | is the arithmetic actually correct? |
| 2 | is ingested data faithful to its source? |
| 3 | is each feature actually built well? |

## Wave 3 — real-time coverage & sourcing

`████████████████████` **96/96** agents · 100% · ✅ COMPLETE · running 93 min

**Report:** ✅ `docs/REALTIME-coverage-and-sourcing.md` — 72,038 bytes

| # | dimension |
|---|---|
| 1 | field-by-field latency census (all 37 fields) |
| 2 | OPRA redistributors and their real prices |
| 3 | real-time via brokerage entitlement (incl. the Webull question) |
| 4 | is any real-time source scrapable, accurately? |
| 5 | underlying, open interest, risk-free rate, and NEWS |

---

## Overall: 165/165 agents · ✅ ALL COMPLETE

### How to read this

Counts move in **steps, not smoothly** — an agent reports only when it finishes
its whole dimension, so long flat stretches then a jump is normal, not a stall.

Each wave runs **Audit → Refute → Report**. Every load-bearing finding is
attacked by an independent verifier first: in Wave 1, **32 of 35 findings were
refuted** before publication, five of them killed by something already in the
repo. That refutation rate is the point, not a failure.

### Wave 3 notes

**Scraping is researched, not dismissed** — but it must clear the same accuracy
bar. Prior: public sites are delayed *by licence*, so scraping returns the same
15-minute numbers with no provenance, no publisher timestamp, usually no sizes,
and silent breakage on a layout change — trading a **measured** delay for an
**unmeasurable** one. Barchart, measured today: 25–30 min behind, worse than
what we already have.

**Every price is attacked against the vendor's own page**, split into vendor fee
+ OPRA exchange fee + professional status. A $29/mo vendor fee plus a $2,000/mo
non-display fee is not a $29 product.

**The news line is weighted highest** — it is the only research item that could
make the bot trade at all. Everything else buys better exits.

### At the end

Everything found goes onto `docs/STATUS-BOARD.md` as **gaps**, grouped by what
fixes each. Anything that *contradicts* the board gets corrected there rather
than appended.

*Read-only audit. No code is being changed.*
