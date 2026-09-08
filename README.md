# Trading-Bot

A zero-cost, self-learning, fault-tolerant agentic **paper-trading** system for TSLA equity
options. Research and simulation only. Not financial advice, and not connected to real money.

> **Status:** runnable in dry-run mode against live feeds. Foundation, market-structure
> compute, risk engine, simulator, capability ladder, ingestion, portfolio and the
> decision cycle are built and tested. 329 tests. Nothing trades yet.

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
| **[docs/SETUP.md](docs/SETUP.md)** | **Start here.** Exactly what to give me, where to get it, and what breaks without it |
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

## Design constraints, and where they came from

Every rule below is measured, not chosen. The arithmetic is in `docs/PRD.md` section 7.

| Rule | Value | Because |
|---|---|---|
| Capital | $2,000 | Below it, spreads are not permitted and no contract clears the liquidity gate |
| Liquidity gate | premium >= $5, spread <= 5% of mid, open interest >= 200 | Contracts under $0.25 have a median bid-ask of **100% of mid** |
| Profit target | >= 10x measured round-trip friction | A $100 target loses 15-46% of itself to the spread |
| Trades per day | Derived from a 1%-of-capital friction budget, so 1-2 | Friction is $15-46 per round trip |
| Spread width | 15-30 points for multi-day holds | Narrow spreads lose 66% of max profit to friction; wide ones lose 4% |
| Pricing | Repriced off the real-time underlying | A 15-minute-stale quote is wrong by $103, nearly 3x the bid-ask |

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
