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
.venv/bin/tbot --status     # configuration, the float split, and source health
.venv/bin/tbot --once       # one cycle against live feeds, dry run
.venv/bin/python -m pytest  # the suite
```

**If the desk has halted on drawdown**, it will not open a position again until you
say so — it survives restarts and the turn of the trading day, by design. Exits keep
running the whole time, so everything held can still be closed.

```bash
.venv/bin/python -m tbot.risk.drawdown           # what the halt says, and why
.venv/bin/python -m tbot.risk.drawdown --clear   # lift it. This is your decision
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

**Twenty-four books** (`BOOKS`, `src/tbot/research/lab.py`): twelve that wait for a
market state (`SIGNAL_BOOKS`) and twelve that wait for a clock (`SCHEDULED_BOOKS`).

### The twelve that wait for a market state

Three set the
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

### The twelve that wait for a clock

Those twelve are correctly silent, and that is the problem: the live desk produced **one
entry a day for four consecutive sessions** against a thirty-trade, fifteen-session floor.
`SCHEDULED_BOOKS` (`src/tbot/research/lab_schedule.py`) enter on a **time of session and a
structure** instead — "buy a 0.30-delta call at 09:46 and hold it an hour" is a
falsifiable claim that generates an observation every session rather than every few weeks.
Five axes, one variable between any two books, each axis with its control at its own entry
time: the minute (09:46 / 11:00 / 12:30 / 14:30), the **side** (the book had never bought
a put, so the whole downside was untested), the hold (0.5h / 1h / 3h), the moneyness
(0.15 / 0.35 / 0.50 delta) and the tenor (1-7 / 8-21 / 22-45 days).

**Measured on the live Cboe chain of 2026-09-14** replayed minute by minute across a full
session (`scripts/measure_lab_session.py`): **12 entries and 12 closed round trips** from
the scheduled books against **0** from the twelve signal books, at a friction floor of
$5-15 a round trip.

Nothing about execution is loosened for them — the spread is crossed in full, size is
capped at what is displayed, and the real fee schedule is charged. What changes is what
gates *entry*, and the price of that is carried on every row: `trigger="clock"` on the
journal entry and on the trade, a reading carried by `"clock"`, and a readiness verdict
whose first line says the entry was clock-triggered. A scheduled book can never be READY.

**One entry per book per session**, so a book's own thirty observations must come from
thirty separate sessions. Across books they are *not* independent — twelve positions in
one day's tape — and that is not pretended away: at most three books share an entry minute
and side, every book counts as its own configuration so N widens every book's interval,
`diversity()` measures the realised correlation between every pair, and the readiness gate
is per book and never pools them.

## Design constraints, and where they came from

Every rule below is measured, not chosen. The arithmetic is in `docs/PRD.md` section 7.

Values as of 2026-09-14; the authoritative copy with its arithmetic is `src/tbot/config.py`.

| Rule | Value | Because |
|---|---|---|
| Float | $500 | The only money that ever trades. Profit above it is swept into a reserve that ratchets up and never returns, so the float does not compound and every limit below keeps meaning the same thing however well the book does. Below the $2,000 Reg T floor, so the book is single legs only |
| Cumulative drawdown halt | float equity <= 50% of the float | $250, which is one whole position at the cap lost completely. It persists across days **and across restarts**, stops new positions, never stops exits, and is lifted only by `python -m tbot.risk.drawdown --clear`. The daily kill switch is set equal to it so a bad day cannot stop short of it and then reset overnight |
| Liquidity gate | premium >= $0.50, spread <= 5% of mid, open interest >= 200 | A $2.00 floor left **zero** tradeable contracts. $0.50 leaves 39, at a 3.4% median spread. Below $0.25 the median spread is 100% of mid, which the spread filter rejects anyway |
| Per-contract cap | $250 | Exactly 50% of the float, which is the per-position limit, so neither makes the other unreachable. Reaches 101 affordable contracts and 47 inside the delta band on the live chain 2026-09-14; the highest purchasable delta is 0.356 |
| Profit target | >= 10x measured round-trip friction | A $100 target loses 15-46% of itself to the spread |
| Friction budget | 5% of float equity a day ($25.00), at most $450 of premium | The most a compliant day can cost is `daily_trading_budget x max_spread_fraction` = $22.50, and the budget has to clear that strictly or R7 fires on the last trade of precisely the day the other rules allow. 5% is the ceiling above which a budget stops capping churn and starts funding it |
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
