# Open basis: the vendor's open, recorded beside the bar open

**Status: record only.** Nothing that decides reads it. The opening drive still
measures its move (`opening_drive_move_threshold`: +/-0.15% on paper since 13 Oct 2026,
+/-0.30% before that and on prod) from the open of the Webull 09:30 one-minute bar.

## Why

`official_open_price` (`src/tbot/compute/opening_drive.py`) takes the open of the
bar stamped exactly 09:30 ET. That is the **first print of that bar's minute**,
not the vendor's published daily open. On the four sessions where a second open
exists (29 Sep to 2 Oct) the two differ by +0.11, -0.38, -0.69 and +0.21 dollars
against a trigger of about $1.10 (10%, 36%, 65%, 19% of it), and on 1 Oct the
first fire changed minute and side. n=4, one same-vendor capture taken next
morning, no in-session capture of a vendor open at all: this is enough to change
the definition, not yet enough to switch the reference. The switch waits on
sessions of this record.

## What is recorded

`WebullQuotes.stock_snapshot` already fetched the TSLA snapshot on every chain
build and discarded its `open`. It now keeps it, raw, on the stock print together
with the stamp of the last REGULAR-session trade the row came with
(`last_trade_time`). `WebullQuotes.vendor_open(symbol, at=...)` reduces that to
ONE of two things (`tbot.data.webull_quotes.VendorOpen`):

* a price with its basis: `vendor_open=356.8100`, or
* `unreadable` with the reason: `vendor_why="..."`. Never zero, never yesterday's.

On every drive read inside the entry window with the Webull bars on (`on` or
`shadow`) the stage logs one line, beside the existing `webull_bars_agree:`:

```
open_basis: at=09:49:09 bar_open=356.1200 bar_ts=09:30 bar_src="webull 1m bar (first print of its minute)" vendor_open=356.8100 vendor_src="webull stock snapshot" vendor_seen=09:49:09 vendor_last_regular_trade=09:48:57 vendor_age_s=0 diff=-0.6900 trigger=1.0684 share=-64.6% drive_reference=bar_open
open_basis: at=09:31:09 bar_open=368.6600 bar_ts=09:30 bar_src="..." vendor_open=unreadable vendor_src="webull stock snapshot" vendor_seen=09:31:09 vendor_why="the last regular-session trade is dated 2026-10-02 and today is 2026-10-05: before the session's first print the snapshot's open is the previous session's" diff=unknown trigger=1.1060 share=unknown drive_reference=bar_open
```

| field | meaning |
|---|---|
| `bar_open`, `bar_ts`, `bar_src` | the open the drive measures from, the bar's own stamp, its feed |
| `vendor_open`, `vendor_src` | the snapshot's open for today, or `unreadable` |
| `vendor_seen`, `vendor_age_s` | when this process read the snapshot, and how old that was at the drive read |
| `vendor_last_regular_trade` | the last regular-session trade stamp (ET) that dates the open |
| `diff` | `bar_open - vendor_open` in dollars (`unknown`, never 0, when either is missing) |
| `trigger` | `opening_drive_move_threshold x bar_open`, as `read_drive` computes it |
| `share` | `diff / trigger`, signed; `abs` is the share the research note tabulates |
| `drive_reference` | always `bar_open`: the open the drive actually uses |

Reader: the service log (`logs/tbot.err.log`). To list a session:

```
grep 'open_basis:' logs/tbot.err.log | grep 'at=09:3' | head
```

## The stale-open trap

Before the session's first regular print the snapshot's `open` is **yesterday's**
(`360.0800` at 04:06 on 5 Oct was 2 Oct's open, $8.58 from that day's). The
reader refuses to call it today's unless the last regular-session trade is dated
today on the market's date (`tbot.compute.timeto.market_date`, never UTC) and is
at or after the session's 09:30:00 ET open. Tests:
`test_the_snapshot_open_was_yesterdays_before_the_first_print`,
`test_the_vendor_open_was_judged_on_the_utc_day`,
`test_a_future_dated_regular_trade_was_read_as_todays`.

Also refused, each with its reason: no open, an open that is not a positive finite
number, no regular-trade stamp, a closed market day, a naive decision clock, a
snapshot more than 300 s from the decision clock (the chain builder's own five
minutes: the stock endpoint is failing and the kept print is not this cycle's).

## Across a restart

Nothing is persisted by this code. The value lives at the vendor: the first chain
build after a restart re-reads it, and a restart at 10:15 loses nothing. What the
vendor said, minute by minute, is the log.

## Deciding the switch (not done)

Switch the drive's reference to the vendor open only after the value logged in the
first minutes (09:31 to 09:35) is shown equal to the settled one (the last line of
the session) on a stated number of sessions, with zero provisional values. The
research note suggests 10; that is its number, not a rule in this repository.
`share` over those sessions says how much of the trigger was at stake. A switch is
a decision change and goes through the money-path gates, behind a settings key
that defaults to the bar open so rollback is one row and a restart.

Not measured: whether the snapshot's `open` is populated and final within seconds
of 09:30:00 (C1 in the research note: vendor opens can be provisional intraday).
This record is the first in-session capture of one.

## Where else the old claim lives

`official_open_price` no longer says the bar open is the opening auction print.
Other docstrings and the page still say "the official open" for the drive's
reference (`read_drive`, `/api/opening_drive`, `compute/premarket.py`,
`research/entry_arms.py::official_open_from_bars`); they describe the reference,
not its basis, and move with the switch.
