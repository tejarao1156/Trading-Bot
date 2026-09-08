# What I need from you

**Fill this in and send it back, or paste it into a file called `.env` in the
project root.** Everything is free. Partial is fine: Alpaca alone unblocks the
most work.

```bash
# ---- 1. ALPACA (most important) — alpaca.markets, "Paper Only Account", email only
ALPACA_API_KEY=
ALPACA_API_SECRET=

# ---- 2. SUPABASE (optional) — supabase.com, free project
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
SUPABASE_DB_URL=

# ---- 3. OPENROUTER (needed later, for the agent layer) — openrouter.ai
OPENROUTER_API_KEY=

# ---- 4. SMALL FREE KEYS (optional enrichment)
FRED_API_KEY=
REDDIT_CLIENT_ID=
REDDIT_CLIENT_SECRET=
```

**Two questions, no keys needed:**

1. Will this Mac stay awake and online 09:30 to 16:00 Eastern? (yes / no)
2. Margin or cash account? (I recommend margin; cash cannot hold spreads)

---

## Priority order

| Order | Item | Time to get | Unblocks |
|---|---|---|---|
| 1 | Alpaca paper keys | ~2 minutes | Five years of price history, the option chain, real-time prices, paper execution |
| 2 | OpenRouter key | ~1 minute | The agent layer |
| 3 | Supabase | ~3 minutes | Shared storage. Not required; local storage is primary |
| 4 | FRED and Reddit | ~5 minutes | Macro context and sentiment. Neither is important |

---

## Detail on each item

Nothing here has a card requirement except one optional item, clearly marked.

Work already done needs none of this: 251 tests pass today with no credentials
at all. Each item unlocks the phase named beside it.

---

## 1. Alpaca paper trading — unlocks Phase 1 and Phase 9

**This is the single most valuable item.** It unlocks five years of 5-minute
price history, the option chain from a legitimate source, real-time underlying
prices for the repricer, and paper execution.

1. Go to <https://alpaca.markets> and choose **Paper Only Account**. Email
   address only; no funding, no card, available worldwide.
2. In the dashboard, generate an **API key** and **secret**. The secret is shown
   once, so copy it immediately.
3. Confirm the account shows **options trading level 3**. Level 3 permits debit
   spreads. If it shows lower, raise it in account settings.
4. If the dashboard lets you set a custom starting balance, set **$2,000**. If
   not, leave the default and tell me; the bot enforces its own budget.

Give me:

```
ALPACA_API_KEY=
ALPACA_API_SECRET=
```

**What breaks without it:** no historical bars, so no event study; no
legitimate chain source, so gamma exposure would depend on an endpoint whose
terms forbid automated access; no paper execution. The bot still runs on public
feeds, but the ladder holds it in a defensive state.

---

## 2. Supabase — unlocks Phase 1 mirroring

1. Go to <https://supabase.com>, create a free project. Choose a region near you.
2. Settings, then API: copy the **Project URL** and the **service key**.
3. Settings, then Database: copy the **connection string** (use the pooler host,
   not the direct one, since the direct host is IPv6-only on the free tier).

Give me:

```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
SUPABASE_DB_URL=
```

**What breaks without it:** nothing stops. Local SQLite is the primary store by
design, so the bot runs indefinitely without this. You lose the shared view and
access from another machine.

Two limits worth knowing now: the free tier is **500 MB** and pauses after seven
days of inactivity. Both are handled. Raw option snapshots go to local Parquet
because they would fill 500 MB in under two days, and the bot detects a paused
project and keeps running.

---

## 3. OpenRouter — unlocks Phase 6, the agent layer

1. Go to <https://openrouter.ai>, sign in, create an API key.
2. Leave it at the free tier for now.

Give me:

```
OPENROUTER_API_KEY=
```

**What breaks without it:** the deterministic path still trades. Language models
classify news and write reflections; they do not price or decide alone.

On quota, honestly: free models allow 20 requests a minute and **50 a day**. A
one-time purchase of about $10 in credits raises that to **1,000 a day**, and the
credits are never spent because `:free` calls still cost nothing. Measured TSLA
news volume is 25 to 40 items a day, so 50 is workable. Your call. Extra accounts
do not help, because the quota is governed per person.

---

## 4. Two small free keys — optional enrichment

**FRED**, for macro context: request a key at
<https://fred.stlouisfed.org/docs/api/api_key.html>. Instant and free.

**Reddit**, for sentiment: create a script app at
<https://www.reddit.com/prefs/apps>. Free for non-commercial use.

```
FRED_API_KEY=
REDDIT_CLIENT_ID=
REDDIT_CLIENT_SECRET=
```

**What breaks without them:** nothing important. Reddit is a sentiment source
capped so it can never trigger a trade alone.

---

## 5. Two decisions, not credentials

**Will this Mac stay awake and online from 09:30 to 16:00 Eastern?** If not, the
bot detects the gap, marks the session truncated, and excludes it from learning.
It will not pretend the market was quiet.

**Cash or margin?** Margin is the default and permits spreads, with a $2,000
minimum. A cash account cannot hold spreads at all, so it would leave only single
legs. I recommend margin.

---

## How to give them to me

Create a `.env` file in the repo root, copying `.env.example`, and fill in what
you have. It is already in `.gitignore`, so it will never be committed.

```bash
cp .env.example .env
# then edit .env
```

Partial is fine. Send Alpaca first and I can start Phase 1 immediately.

---

## What happens when each arrives

| You send | I do next |
|---|---|
| Alpaca | Run the five day-one probes, backfill five years of 5-minute bars, start recording chain snapshots, then build Phase 3 |
| Supabase | Add the mirror and the sync worker |
| OpenRouter | Build the router with its quota ledger and spend ceiling, then the agent panel |
| Nothing | Keep building phases 3, 4 and 7, none of which need credentials |

---

## The day-one probes

Five assumptions are load-bearing and each is settled by one request. I run these
before writing any strategy code, because the documentation contradicts itself on
the first one.

1. Does a paper key return **consolidated** 5-minute bars with the end time 15
   minutes back? The paper-trading page says IEX only; the FAQ and staff say
   otherwise.
2. Do free option snapshots carry usable greeks and implied volatility for TSLA?
3. Does the Cboe endpoint still respond after a day of polite polling?
4. Does a paper limit order fill near the repriced estimate or near the stale
   quote?
5. Do writes at the planned cadence stay inside the Supabase storage budget?

I will report each result rather than assuming.
