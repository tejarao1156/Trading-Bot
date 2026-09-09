# Trading-Bot

A zero-cost, self-learning, fault-tolerant agentic **paper-trading** system for TSLA equity
options. Research and simulation only. Not financial advice, and not connected to real money.

> **Status, 2026-09-09:** running against live feeds in learning mode, execution through
> the internal simulator. Foundation, market-structure compute, risk engine, simulator,
> capability ladder, ingestion, portfolio, the decision cycle, the Strategy Lab, the
> opening drive, the readiness gate and the agent layer are built, wired and traced from
> the entry point. **1,407 tests** (one xfail); `ruff check src tests` clean.
>
> Fifteen of the sixteen rows in the feature registry read LIVE from the running process
> — the registry is derived rather than typed in (`src/tbot/web/api.py:129`). The one
> `PLANNED` row is the historical event study, blocked on five years of five-minute bars
> that no free source supplies. `docs/AUDIT-2026-09-09.md` is the current record of what
> is fixed, what is deliberately left, and what is still wrong.

```bash
uv venv --python 3.12 .venv && uv pip install -e ".[dev]"
.venv/bin/tbot --status     # configuration and source health
.venv/bin/tbot --once       # one cycle against live feeds, dry run
.venv/bin/python -m pytest  # the suite
```

## Start here

**[CLAUDE.md](CLAUDE.md) holds the engineering rules every change must honour.**
Each one exists because of a bug that reached working code.

| Document | What it is |
|---|---|
| **[docs/SETUP.md](docs/SETUP.md)** | **Start here.** What each credential actually does, and the two ways to run it |
| **[docs/AUDIT-2026-09-09.md](docs/AUDIT-2026-09-09.md)** | What the audit found, what was fixed, what is deliberately left, and the standing risks |
| [docs/PRD.md](docs/PRD.md) | The full product requirements |
| [docs/edge-cases.md](docs/edge-cases.md) | 183 edge cases with required handling and a test for each |
| [docs/tradingagents-reference.md](docs/tradingagents-reference.md) | Architecture reference for the framework we borrow patterns from |
| [docs/strategy-arena-guide.md](docs/strategy-arena-guide.md) | The strategy evaluation method we follow |
| [docs/research/](docs/research/) | The evidence base. Every PRD claim traces to a source here |

## What it does

Reads free news, options flow and gamma exposure; forms a view; sizes a position inside hard risk
limits; simulates execution; records everything; and learns from what actually happened.

Three capabilities were demonstrated working on free data before any code was written, from a
single 2.1 MB call to a public endpoint:

- **Gamma exposure** — net exposure, per-strike profile, call and put walls, and the gamma flip
  level, from 3,288 usable contracts.
- **Options flow** — per-contract premium, best buy and sell, volume against open interest, and
  unusual-activity flagging.
- **Forward view** — per-expiry exposure, volumes and implied volatility out to two months.

The forward view found a real signal unprompted: a 28-point implied-volatility kink on the front
expiry, matching a product event the news pipeline surfaced independently.

## The Strategy Lab

**Twelve books, not three** (`BOOKS`, `src/tbot/research/lab.py:455`). Three set the
economics — a short-dated control, a middle tenor and a longer-dated book — and nine run
the *middle* economics unchanged so that the only thing separating any two of them is the
rule that supplies the direction. They form **five mirrored pairs**: the middle-tenor
control against its inversion, plus four strategy pairs (momentum, RSI mean reversion,
MACD crossover, short-gamma momentum). A rule and its inverse trade the same cycles on
opposite sides, so the difference between their P&L is the direction while the sum of
their losses is the friction both of them paid.

It costs no request — the books score the view the proposer already built — and it can
reach no venue, since its broker is the internal simulator and its money is invented.

No book is given the chart as a second evidence path (`regime=None`,
`src/tbot/research/lab.py:1149`). Measured on 2026-09-08 with the chart supplied: all
twelve books bought the same call, all four strategy mirror pairs took the same side, and
the "sell overbought" book bought a call. Twelve arms running one strategy is not a
comparison.

A mirror is not a rescue. The mirror of a book losing 2% is a book losing about 0.8%,
because both sides pay the round trip, and a pair can lose together.

## Design constraints, and where they came from

Every rule below is measured, not chosen. The arithmetic is in `docs/PRD.md` section 7.

Values as of 2026-09-09; the authoritative copy with its arithmetic is `src/tbot/config.py`.

| Rule | Value | Because |
|---|---|---|
| Capital | $5,000 | At $2,000 with a 25% position cap, **zero** contracts on the live TSLA chain fell in the delta 0.40-0.65 band; at $5,000 there are 14. It also clears the $2,000 Reg T floor that spreads require |
| Liquidity gate | premium >= $0.50, spread <= 5% of mid, open interest >= 200 | A $2.00 floor left **zero** tradeable contracts. $0.50 leaves 39, at a 3.4% median spread. Below $0.25 the median spread is 100% of mid, which the spread filter rejects anyway |
| Per-contract cap | $800 | $400 reached 25 candidates at 8.61% theta a day; $800 reaches 75 at 5.54%, for the same $26 of dollar decay. A universe of 25 is too thin to rank |
| Profit target | >= 10x measured round-trip friction | A $100 target loses 15-46% of itself to the spread |
| Friction budget | 2.5% of capital a day, at most 30 trades | 1% blocked every wide spread, which is the instrument the friction measurements say to prefer. At a small account, one spread a day really is 2% of capital in spread |
| Spread width | 15-30 points for multi-day holds | Narrow spreads lose 66% of max profit to friction; wide ones lose 4% |
| Pricing | Repriced off the real-time underlying, limit orders only, crossing the full half-spread | A 15-minute-stale quote is wrong by $103, nearly 3x the bid-ask. At half the spread only 2.6% of 4,369 limits reached the ask; the rest rest forever while the strategy believes it is in the market |

## Two principles

**Models generate hypotheses; code computes results.** No number a language model emits is ever
treated as a measurement.

**No single point of failure.** Every component has a defined degraded mode and the system
declares which of five capability levels it is running at. A dead feed, an exhausted model quota,
a paused database or a lost network reduces what the bot will do. None of them stops it.
See `docs/PRD.md` section 4.

## What is not promised

Profit. Free option quotes are 15 minutes delayed, one to two trades a day takes years to reach
statistical significance, and the literature is against short-horizon technical rules. The system
is built to measure its own edge honestly and to report insufficient evidence rather than a
confident-looking number.
