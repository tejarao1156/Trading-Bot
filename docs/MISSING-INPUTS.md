# What I need from you

**2026-09-20, after the merge.** Everything below is something **only you can
supply** — a credential, an account, a decision, or an answer I cannot get from
inside the repo. Each says what it unblocks and what it costs.

`main = 6e4f968` · ruff clean · suite exit 0 · **equity $1,103.9507 preserved to
the cent** · service live.

---

## 🔴 1. THE ONE DECISION ONLY YOU CAN MAKE

### Block B is built, verified, and **not merged**, waiting on you

Measured independently by the verifier, FIFO-matched over your real fill table,
Eastern session 2026-09-18:

    recorded             +281.35
    R2 alone             +115.52     -165.83
    carried_by alone      +52.68     -228.67
    BOTH (as shipped)     +52.68     -228.67   <- 81% of Friday

**The two refusals overlap** — `carried_by` removes every trade R2 would have
refused. I told you earlier this cost 59% of Friday. **It costs 81%.**

**What the breach actually was:** three separate orders, one per 60-second
cycle, into the same contract — `$152 → $307 → $466` against a cap of
**$248.48**. That is **47% of a $1,000 float in one option**, and it happened
because `quantity = 1` is hardcoded and R2 sizes *the order*, never the
resulting position.

**Your three options:**

| | |
|---|---|
| **A** | **Merge as built.** The cap holds at your 25%. Friday-like days earn ~19% of what Friday did |
| **B** | **Raise the cap deliberately** — one config value — then merge. The breach becomes impossible *and* the size is one you chose |
| **C** | **Leave it out.** The cap keeps saying 25% and permitting 47% |

I will implement any of the three. I will not pretend C is safe.

---

## 🔑 2. CREDENTIALS AND ACCOUNTS

| # | what | why it matters | cost |
|---|---|---|---|
| **2.1** | **Rotate: Supabase · OpenRouter · Cloudflare** | Pasted into a chat transcript. Outstanding since yesterday morning | free |
| **2.2** | **Fix `.env` line 43** | `WEBULL_DATA_ENDPOINT` carries an inline `#` comment, so the hostname becomes `api.webull.com␣␣␣␣␣␣# only if y`. The loader strips quotes and whitespace but **not comments** | free, 30 s |
| **2.3** | **`.env` lines 41–42 are placeholder text** | `WEBULL_DATA_APP_KEY` is **21 chars beginning with `<`**. Every HTTP 401 I reported was the server rejecting `<production data key>` | free |
| **2.4** | **Read Tradier's subscriber agreement** | **Real-time options at $0/month** for brokerage account holders — 19 of 23 fields, including `bid_date`/`ask_date`, the per-side publisher timestamps this repo has on **zero rows, ever**. ⚠️ **Professional status is not addressed anywhere in their docs.** An automated bot can reclassify a retail user as professional; that is the trap that destroys retail data budgets | free to check |

**Do NOT chase Webull further.** Their own documentation states the consumer
OPRA subscription **does not carry to OpenAPI**. I had that route at the top of
your board six times. It is closed.

---

## ⚠️ 3. THINGS THAT ARE NOW TRUE AND YOU SHOULD KNOW

### 3.1 Monday opens at **half size**, not full

Verified on the live payload through both trees:

    BEFORE  L2_DEFENSIVE  may_open=FALSE  size 0.0    <- no entries at all
    AFTER   L3_REDUCED    may_open=TRUE   size 0.5    <- entries, half size

Block C fixed the blockage. It does **not** reach L4_FULL, because `benzinga`
is impaired at 62,091 s. "Entries not blocked Monday" means **entries at half
size**, and that is the honest headline.

### 3.2 Two NHTSA feeds will be `unknown` for the first ~30 minutes

`nhtsa_cybertruck` and `nhtsa_model_3` share a host with `nhtsa_model_y` and
rotate one slot per 15 minutes. `_SLOTS_TAKEN` is in-memory, so a restart
resets the rotation. Expected, not a fault — but after any restart the recall
coverage is partial for half an hour.

### 3.3 The SEC port buys compliance, **not frequency**

The PRD claimed ~11 in-RTH tier-one items a year. Measured over **8.21 years**:
**3.17/year**, and **1** filing inside 09:30–16:00 ET. Tesla files after the
bell. The port fixes a live robots.txt violation and a wrong parser. It does
not make the bot trade more, and the block's own report says so.

### 3.4 One of my findings was wrong: `bing_news` is fine

I reported it returning zero items while supplying 90.5% of the corpus. A live
fetch returns **200, 11,595 bytes, 12 items**. It does not reproduce.

---

## 🚫 4. WHAT NO MONEY CAN BUY — settled, stop looking

| | why |
|---|---|
| **Real-time open interest** | The OCC computes it from **overnight clearing**. Cboe's own words: *"Intraday feeds exclude open interest fields."* Measured: OI changes **zero times** during market hours across 390,400 RTH pairs |
| **Free real-time option quotes** | OPRA Fee Schedule footnote 6 — data becomes delayed *"after at least 15 minutes."* Every free feed is delayed **by rule** |
| **Live GEX** | Its binding input **is** open interest. A $199/mo real-time feed would not make one GEX number fresher than T-1 |
| **Scraping as a route to real-time** | Cboe's own URL is literally `delayed_quotes`. It trades a **measured** delay for an **unmeasurable** one |

---

## 📅 5. YOUR LIST, IN ORDER

| # | do | cost | minutes |
|---|---|---|---|
| **1** | **Decide on Block B** — A, B or C above | — | 5 |
| **2** | Fix `.env:43` | free | 1 |
| **3** | Rotate the three credentials | free | 15 |
| **4** | Read Tradier's professional-status terms | free | 20 |
| **5** | Open a Tradier account **if** it clears | free | 30 |

---

## 6. The honest state of the system

**Better, and still not profitable.**

The four merged blocks make it **honest**: greeks priced when quotes were
struck, `implied_vol` refusing instead of fabricating, the learning record
carrying 46% more evidence, timestamps compared in Python rather than as SQL
text, and — the one that mattered for Monday — a shut market no longer read as
a dead feed.

**None of it makes the bot trade.** The score is **0.084 against a 0.40 bar**,
binding on **news**, and the binding constraint is structural: corroboration
requires two independent outlets, which means the bot can only ever **confirm
what is already priced**. You spotted that yourself, and it is the most
important unsolved problem on this board.

Your record remains **13 round trips, Wilson 13.81% against a 19.50%
break-even**. The exit study came back **0.09 SE from zero**. Refusing to
conclude is the correct outcome at this sample size.
