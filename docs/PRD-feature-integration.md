# PRD: every feature correct, connected, and proven end to end

**Asked for as:** "there were many features right, I want each to be right and
should be able to be 100% confident on it. And each feature try testing it end
to end. And each feature have upstream and downstream right, make sure they are
in sync."

**Status:** audited, fixed, and verified live on 2026-09-04. 653 tests pass.

---

## 1. The failure this addresses

This repository's recurring defect is not broken code. It is **correct code that
nothing calls**, or two correct pieces that disagree about a contract between
them. Every instance had passing unit tests:

| Component | Built | Tested | Actually connected |
|---|---|---|---|
| Reflection log | yes | yes | **no writer** |
| Calibrator | yes | yes | **no caller** |
| Gamma exposure | yes | yes | **dashboard only** |
| News clusters in the proposer | yes | yes | **received and ignored** |
| `chain_summary` / `gex_levels` tables | yes | — | **no writer** |
| Exit logic | **did not exist** | — | positions rode to expiry |
| LLM agent panel | yes | yes | **zero call sites** |

A unit test proves a function computes. It cannot prove anyone calls it. So the
standard here is different: **every feature needs a test that starts at the
entry point.**

---

## 2. Desyncs found and fixed

Each was a place where an upstream producer and a downstream consumer disagreed.

### 2.1 The proposer and the risk engine disagreed on liquidity — CRITICAL

`week_table` filtered on expiry, volume and distance from spot. `r3_liquidity_gate`
additionally required premium ≥ $0.50, spread ≤ 5% of mid and open interest ≥ 200.

So the proposer ranked and proposed a contract that R3 rejected **on every
cycle**. Worse than wasted work: the cycle has a 30-second deadline, so
candidates spent on contracts that can never pass are candidates a tradeable one
never gets.

**Fix:** `passes_liquidity()` in `risk/rules.py` is now the single predicate,
read by both paths from the same config keys. They cannot drift again.

### 2.2 Exits ran behind the `may_open` gate — CRITICAL

Exits were placed after `if not level.may_open: return`. `may_open` is a gate on
taking **new** risk. Closing *reduces* risk. A bot that lost a data feed could
therefore no longer sell what it already held.

**Fix:** exits run before entries and are gated on `level.may_close`.

### 2.3 The bot could not buy a call — CRITICAL

`DIRECTIONAL_PRIOR` mapped 6 of 14 event classes and **none to UP**. Deliveries,
production, robotaxi and analyst upgrades all fell through to `UNCLEAR`, a hard
gate. Half the strategy was unreachable.

**Fix:** direction resolves from the event class where one is established, and
otherwise from the headline's own polarity (`compute/polarity.py`), with
negation handling. Mapping `DELIVERIES` to UP would have been wrong: a deliveries
*report* is not bullish, a deliveries *beat* is, and the class is identical.

### 2.4 There was no exit logic at all — CRITICAL

`Side.SELL` appeared nowhere in the live path. No target, no stop, no time
limit. Every position was held to expiry, and the affordable universe is
entirely out of the money, so expiry means zero.

Compounding it, measured on that universe: **not one contract decays slower than
9% a day**, and the median at 1-7 days is 27%. Half the premium is gone to time
alone within 0.5 to 5.3 days.

**Fix:** `risk/exits.py`, wired into `Engine._run_exits`, leading with time
rather than price because that is what the numbers say.

### 2.5 The target/stop geometry was inverted — CRITICAL

`target = 10 x friction` was calibrated when friction was $15-46 on near-money
contracts. The $150 cap forces contracts where friction is **$1-5** while the
premium is $70-150, so the target became $10-50 against a stop of $40-74.

**Measured break-even win rate: 64% to 87%, median 76%.** The bot had to be
right three times in four merely to break even.

**Fix:** symmetric 50% target and 50% stop, so break-even is 50% — a fair coin.

### 2.6 A stale `action` after re-weighting — MAJOR

`ContractSignal.action` is a stored field, not a property. Folding the
volatility factor in with `dataclasses.replace(confidence=...)` would have left
a downgraded signal still saying `"buy"` — the worst possible direction for that
error. Recomputed together.

### 2.7 Negative data age from vendor clock skew — MAJOR

Cboe stamped a snapshot 26 seconds *ahead* of this machine, giving
`data_age_s = -26`. The repricer scales its staleness penalty by age, so a
negative age would have *narrowed* the band on stale data. Clamped at zero.

### 2.8 Gamma walls pooled across 21 expiries — MAJOR

Pooled, the call wall and put wall were **both $350** — no information. Per
expiry: $360 at 0 days, $400 at 5, $370 at 7. Fixed with `walls_for_expiry`.

### 2.9 Market-structure history had no writer — MAJOR

`chain_summary`, `gex_levels` and `flow_interval` existed in `schema.sql` with
no writer anywhere. Without history there is nothing to ask whether gamma or
flow predicted anything. Fixed with `storage/history.py`, called every cycle.

---

## 3. Behaviours found and documented, not bugs

- **The bot cannot trade on its first cycle.** The capability ladder starts at
  `L0_HALTED` and requires two consecutive confirmations to upgrade, so trading
  begins around the third cycle. Deliberate: health is confirmed before risk.
- **The proposer clocks off `snapshot.ingest_ts`,** not the engine's tick time,
  so news published after the snapshot is news from the proposer's future.
- **A bearish story on a call-heavy day correctly fails.** On the 2026-09-03
  capture the flow was 91% calls, so no put cleared 75%. Signals disagreeing is
  supposed to block the trade.

---

## 4. The standard each feature must meet

| # | Requirement |
|---|---|
| I1 | An upstream producer that is actually called in the live path, with a cite |
| I2 | A downstream consumer that reads it — the decision path, not only the dashboard |
| I3 | An API endpoint returning real data, never a stub |
| I4 | A UI panel whose JS shape matches the JSON the endpoint emits |
| I5 | A test starting at the entry point, not only at the unit |
| I6 | Shared predicates where two stages must agree, never parallel copies |
| I7 | Absent inputs are neutral, never silently zero |

---

## 5. End-to-end proof

`tests/test_end_to_end.py` walks the whole path with only the network replaced:
ingest, decide, buy, exit, learn, display. It asserts at each seam that what one
stage produced is what the next read.

Its fixture is **purpose-built rather than captured**. The real 2026-09-03
capture yields no fill under the current rules, which is an honest fact about
that session and useless as a wiring test — the test would pass by doing
nothing. Two traps that cost real debugging time are now commented in it: the
fixture must not reach the live market for bars, and a synthetic price series
with unrealistically low variance makes every option look rich and silently cuts
30% off every score.

### Verified live, 2026-09-04 16:48 UTC

| Stage | Reading |
|---|---|
| Chain router | cboe_delayed at 88% quality |
| Data accuracy | 88%, two-sided 95% |
| News | 164 items to 83 clusters, best 27% |
| Chart | RSI 38, momentum rising, direction unclear |
| Gamma | positive, spot 1.0% above the flip at $348.26 |
| Volatility | 0DTE rich +9.8%; 5d cheap -15.8%; 7d cheap -11.5% |
| Walls | per expiry, $350 front and $400 at five days |
| Storage | chain_summary and gex_levels both written |
| Potential buys | 20 watches, each with its constraint and decay |

---

## 6. What is still not built

Stated plainly rather than left implied.

| Item | Status |
|---|---|
| Five years of 5-minute bars | **Not available free.** Yahoo caps 5-minute history at ~85 days. Hourly reaches 3 years, daily 10. Five years of 5-minute data needs Alpaca credentials |
| Historical event study | Blocked on the above |
| Supabase Postgres | Local SQLite only; Postgres remains a mirror by design |
| React/Next.js dashboard | Vanilla HTML/JS, same look, no build step |
| LLM agent panel | Built and tested, **zero call sites** — the deterministic path decides everything today |
| Measured edge for any signal | **None.** The one indicator study run found no standalone edge; every other weight is a prior awaiting outcomes |
