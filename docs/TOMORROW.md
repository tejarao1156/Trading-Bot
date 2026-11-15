# TOMORROW IN ONE BOX

_Generated Fri 16 Oct 17:34 ET from `docs/audit/handoff/box_items.json`; sorted automatically by what it does for trading (tier) and then by how much it matters (stars). Nothing here is a promise of profit: the record has not shown an edge._

**20 changes aim to ship tomorrow, 5 do not.** Anything not independently checked by about 03:30 ET stays out. Each has a one-row way back.

## 1. MAKES TRADING EFFICIENT
_These decide whether the bot buys and sells at the right time and price. Everything money-relevant is here._

| Matters | What it does | What changes for you | Where it stands |
|:--|---|---|---|
| ★★★★★ | **If it already holds a contract, it picks the next best one** | Today three of four refused buys were the same contract it already held at a loss. Now it buys a different one or says plainly there is none. | LIVE NOW |
| ★★★★★ | **A sell order that actually fills** | Today the +$12 profit sale fired twice and neither order filled; the lot then lost $14. The first sell is priced 3 ticks under the bid (the paper broker sells at its own bid, so this changes whether it executes, not the price) and is retried once at once. On today's three failed sells the retry would have sold at about $1.34 instead of the $1.12 the clock got. | LIVE NOW |
| ★★★★★ | **It can find a contract to buy when the signal fires** | Today it sat out 3 hours 20 minutes because every contract failed the decay limit; the limit was relaxed at 12:53 and the bot bought straight away. This is live now. | LIVE NOW |
| ★★★★★ | **Sells a gain that turns, and cuts losses at -25%** | Once a contract is $5 up, it sells when the price drops back from its high. The stop is -25% instead of -50%. | LIVE NOW |
| ★★★★☆ | **The chart check records its opinion but no longer refuses a buy** | It would have refused 54% of morning buys and 70% of readable ones. It still writes down what it thought so we can learn from it. | LIVE NOW |
| ★★★★☆ | **Buys on a 0.15% move and can re-enter after 1 minute** | Your two rules. On recorded days the trigger moves a buy a few minutes earlier on 3 of 11 sessions; the 1-minute gap roughly doubles how many buys it can make (24 to 51 over 11 sessions). | LIVE NOW |
| ★★★★☆ | **Buys through the expensive-expiry skip up to +9 points on paper (prod stays +5)** | Tomorrow the only allowed expiry reads +6 to +8 points expensive; at +5 the rehearsal buys NOTHING for the whole first hour, at +9 it buys four lots (first 09:32:47). You pay about $10-16 more per $100 of option than the old limit allowed. One row puts +5 back. | LIVE NOW |
| ★★★☆☆ | **Sells a gain when the chart breaks against you** | The chart-reading exit existed but had no producer, so it never ran. Now it is wired (profit only, never a loss). | LIVE NOW |
| ★★★☆☆ | **An unstamped price is treated as the age it really is** | Stops stale or unstamped quotes looking fresh when buying and selling. | LIVE NOW |
| ★★★★☆ | **Sells from a 5-second look, after two confirming prints** | Sells a stop or a profit within seconds, not at the next minute. Never sells on one odd price. MOVED to a later night (weekly quota). | LATER · **not tomorrow** |
| ★★☆☆☆ | **Buys on a 5-second price, not a 1-minute bar** | Designed; needs your go on a rule change and the 5-second sells first. | LATER · **not tomorrow** |

## 2. REAL-TIME AND SAFETY
_Faster prices and protection. They support the decisions above; they do not make a decision themselves._

| Matters | What it does | What changes for you | Where it stands |
|:--|---|---|---|
| ★★★★☆ | **Prices every 5 seconds for what you hold** | The dashboard marks and the sell logic see a price at most about 4-5 seconds old, not 60 (the share of the request budget sets the real interval: about 4 s while you hold a lot, 5.5 s at worst). While you hold a lot the main scan reads a slightly smaller chain to leave room for it. | LIVE NOW |
| ★★★☆☆ | **A test you run that says if a real-time push feed is possible** | Settles whether 1-2 second prices can ever happen on this account. | LIVE NOW |
| ★★★★☆ | **A stop that rests at the broker and works even if the bot stops** | Built but has five known defects when armed; fixing for a later night. Off by default. | LATER (not ready) · **not tomorrow** |
| ★★★☆☆ | **The AI model reads each held lot every 5 seconds (recorded and graded, no effect on orders)** | Your Jev request, built the way the rules allow: it writes down HOLD / SELL / UNSURE for every lot every 5 s and we grade it against what happened. It cannot set a price or size, and it sells nothing until it has earned it on 30+ graded windows and you say so. PARKED until your weekly percentage says there is room. | LATER · **not tomorrow** |
| ★★★☆☆ | **TSLA price and GEX every 5 seconds while it holds nothing** | The full option chain every 5 seconds is not possible with this data feed; the live price and GEX at that price is. | LATER · **not tomorrow** |

## 3. MINOR
_Measuring, bookkeeping and guards. They change no trade. Fine to ignore._

| Matters | What it does | What changes for you | Where it stands |
|:--|---|---|---|
| ★★☆☆☆ | **Account topped back up to $1,000 (a $520.25 paper deposit)** | Cash $1,000. Caps scale with it: per-position cap $250, daily friction budget about $41. The $175 reserve is still banked (trading base $824.89) until you say release. | LIVE NOW |
| ★★☆☆☆ | **A partial fee is never booked as the broker's own figure** | Keeps the books honest: booked fees can only go up, never look cheaper. | LIVE NOW |
| ★★☆☆☆ | **Records the exchange's own opening price beside ours** | Changes no trade. Tells us if our open differs by up to 65% of the trigger. | LIVE NOW |
| ★☆☆☆☆ | **The boot log stops crying wolf about three old fills** | So a real new problem is not hidden by a permanent error line. | LIVE NOW |
| ★☆☆☆☆ | **Learning counts independent days, not lots** | Stops one busy day looking like many observations. | LIVE NOW |
| ★☆☆☆☆ | **Build guards: every data table has a writer; every page panel is checked** | Stops built-but-never-used code and silent blank panels from ever shipping again. | LIVE NOW |
| ★☆☆☆☆ | **Replay tooling is wired to its loader** | Research only. | LIVE NOW |
| ★☆☆☆☆ | **One command that runs the research tools after the close** | Housekeeping for the learning pipeline; the dashboard shows its last run. | LIVE NOW |
| ★☆☆☆☆ | **Risk rules refuse a missing or NaN price instead of crashing** | Closes two corner cases; no live decision changes. | LIVE NOW |

## YOUR ANSWERS (defaults apply if I hear nothing)

| Question | What it means | If you say nothing | By |
|---|---|---|---|
| **Frequency or selective?** | Your rules as built (0.15% trigger, 1-minute re-fire gap) or keep 0.30% and 30 minutes. The record says each extra entry has a negative average. It is running now; one row each puts 0.30% and 30 minutes back. | frequency (shipped as you asked: 0.15% trigger, 1-minute re-fire gap) | about 03:00 ET |
| **Keep buying through the expensive expiry (+9)?** | Shipped on paper as the default: tomorrow's only legal expiry reads +6 to +8 vol points expensive, and at +5 the rehearsal buys nothing for the whole first hour, at +9 it buys four lots. Measured extra cost: about $10-16 per $100 of option over what the +5 limit allowed. Picks are 2-day, far-out options (delta 0.10-0.14). Prod stays at +5. One row (opening_drive_rich_premium_max 0.05) puts the skip back. | yes: +9 on paper (your 'if it is not able to buy' rule) | any time |
| **Fire test for the venue stop?** | One cheap paper contract, bot stopped and flat, about $2-5. Needed before the venue stop can ever be armed. | no | any time |
| **Release the $175 reserve so the whole $1,000 trades?** | Cash is $1,000 but the bot trades $824.89 of it; the $175.11 profit reserve is still set aside. One command moves it into trading. | no change (it is yours to say) | any time |
| **A busy day stops at about 10 trades, not 15: raise the daily money budget?** | The independent validator's modelled run (options modelled on recorded bars, not a recorded day) found that on a steady trend the $900 daily premium budget, counted gross with every re-buy counted again, is spent after about 10 trades of about $86, so the bot is out of the market from about 10:25 that day; the 15-trade cap you set is not what binds. It is a risk cap, so it stays where it is until you say. | no change ($900) | any time |

---
_Legend: LIVE NOW = already running. CHECKED, WILL SHIP = an independent verifier cleared it. BEING CHECKED = built, a verifier is on it. FIXING A FINDING = a verifier found something and the builder is fixing it. LATER = not tomorrow._
