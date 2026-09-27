# Live observation 2026-09-25: a delayed book priced one real Webull round trip

Every figure below comes from the live ledger, opened `mode=ro`
(`~/.trading-bot/tbot.sqlite3`, tables `order_events`, `fill`, `decision`), and from
the live read-only API. No code was changed.

## The trade

| | at (ET) | bot's limit | Webull fill | limit − fill |
|---|---|---|---|---|
| BUY 1 TSLA260930P00350000 (opening drive −2.44%) | 09:55:50 → 09:56:03 | $0.77 | **$0.52** | buy $0.25 better than the limit |
| SELL attempt | 09:58:51 | $0.95 | cancelled unfilled | |
| SELL attempt | 09:59:51 | $0.80 | cancelled unfilled | |
| SELL attempt | 10:07:52 | $0.76 | cancelled unfilled | |
| SELL attempt | 10:08:53 | $0.72 | cancelled unfilled | |
| SELL attempt | 10:09:53 | $0.68 | cancelled unfilled | |
| SELL, target "+58% against a +50% target" | 10:15:00 | $0.80 | **$1.02** | sell $0.22 better than the limit |

- Realised **+$50.00** gross. Fees were $0.05 plus $0.07, venue-recorded.
- Cash went from $882.46 to **$984.39**. The bot is flat.
- At 10:14 `/api/freshness` showed `book_age_s` **922** with `book_age_is_measured: false`. That is the delayed Cboe book, about 15 minutes old.

## What it shows

1. **Both limits were priced off a book about 15 minutes old, and Webull filled both at its own live price.** The buy filled $0.25 below its limit and the sell $0.22 above it. This is the same limit-versus-fill pattern as Finding A (PRD v2, 2026-09-21), now on a sandbox venue that shows live prices.
2. **The five unfilled sells from 09:58 to 10:10 (the "EXIT NOT FILLING" warning at 10:10:09) were the delay seen from the other side.** The delayed book's bid sat above the live bid. The target rule compared the live fill basis ($0.52) with a delayed mark, which put the gain of the moment roughly 15 minutes behind the market.
3. **The exit's timing was set by the delayed book, not by the live price.** At 10:15 the live put was worth at least $1.02 (+96%), while the bot's own reading was +58%.

**What this observation does not show.** It does not show the bot losing money: this round trip made $50. It is one trade, far below the 30-observation floor, and it is not evidence of an edge. It does show that entries, marks and exits run on a clock about 15 minutes behind the venue's. On a stop, the same mismatch would fire on a price that has already recovered, or fail to fire on one that has already fallen.

**The remedy already built and waiting.** The Webull real-time chain (`TBOT_WEBULL_CHAIN=1`) was measured this morning at a hot-row age p90 of 0.81 s. It needs the operator's `.env` edit (see WEBULL-ARMING-READINESS-2026-09-25.md). As of 10:15 the bot is flat, so the sheet's "restart while flat" condition holds.

## Addendum 10:29 ET: the same delay in the other direction

- 10:28:57: the opening drive re-fired at −3.08%. The bot sent BUY 1 TSLA260930P00350000 at a limit of **$0.88** (`limit_basis: recorded`, with `/api/freshness` book_age_s about 958).
- Webull finished the order **cancelled, with nothing filled**.
- Nothing was bought. Cash is unchanged at $984.39 and the bot is still flat.
- At 09:56 the stale limit sat above the live ask, so the buy filled at the live price. This time the stale limit sat below the live ask, so the buy never filled.
- Money was not lost either way, but a signal was missed in one case and taken in the other purely according to which way TSLA moved during the book's 15-minute delay.
