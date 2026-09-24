#!/usr/bin/env python
"""Webull's book against the one the bot trades on, side by side, in session.

Run this **during market hours**. It answers three questions in one pass, and
two of them cannot be answered any other way:

1. **Did the entitlement arrive?** ``delay_minutes`` 15 -> 0. There is no
   endpoint to ask -- ``/app/subscriptions/list`` returns 404 -- so reading the
   field is the only test. It must be run in session: with the market shut,
   ``quote_time`` is the closing print and a 15-minute delay is indistinguishable
   from real time. An evening probe that reports "looks live" is reading a
   closing auction.

2. **Is Webull's book better than the one being traded on?** Measured on the
   contracts the bot would actually buy, not on a convenient sample.

3. **Do the two agree?** A source that disagrees has to be settled before it can
   be believed. Measured once already, on one contract at the close: premium
   1.41 vs 1.41, open interest 3270 vs 3270, delta 0.2627 vs 0.2685.

Read-only. No order is placed, nothing is written to the ledger, and the running
service is not touched -- the bot's own numbers are read from its dashboard API,
which is read-only by design.

    ./.venv/bin/python scripts/compare_webull_chain.py
    ./.venv/bin/python scripts/compare_webull_chain.py --expiry 2026-09-25

Requires ``TBOT_WEBULL_QUOTES=1`` and ``WEBULL_DATA_APP_KEY`` /
``WEBULL_DATA_APP_SECRET`` in the environment, per `tbot.data.webull_quotes`.
Falls back to the trading credentials ONLY with ``--use-trading-credentials``,
which exists so the free sandbox tier can be measured before separate data keys
are issued, and which prints a warning saying so.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import urllib.request

sys.path.insert(0, "src")

from tbot.data.chain import occ_symbol
from tbot.data.webull_quotes import (
    MAX_SYMBOLS_PER_REQUEST,
    WebullQuotes,
)
from tbot.market_calendar import ET, session_for

DASH = "http://127.0.0.1:8787"


def _api(path: str) -> dict | list | None:
    try:
        with urllib.request.urlopen(f"{DASH}{path}", timeout=10) as r:
            return json.load(r)
    except Exception as exc:
        print(f"  ! dashboard {path} unreachable ({type(exc).__name__})")
        return None


def _spot() -> float | None:
    mk = _api("/api/market")
    if not isinstance(mk, dict):
        return None
    for key in ("underlying_realtime", "underlying_last", "spot"):
        v = mk.get(key)
        if isinstance(v, int | float) and v > 0:
            return float(v)
    return None


def _bot_rows() -> list[dict]:
    """The bot's own priced contracts, as the operator sees them.

    Read from `/api/contracts`, which is read-only by design, so this cannot
    perturb the thing it measures.
    """
    body = _api("/api/contracts")
    return list(body.get("forward_contracts") or []) if isinstance(body, dict) else []


def _bot_chain(rows: list[dict], expiry: dt.date) -> dict[tuple[float, str], dict]:
    """The bot's rows for ONE expiry, keyed by (strike, right).

    **The expiry filter is the whole point.** The first version of this keyed on
    (strike, right) alone, and `forward_contracts` carries several expiries at
    once -- measured live: 65 rows for 2026-09-21, 37 for 09-18, 18 for 09-23.
    So a 09-25 Webull quote was compared against whichever nearer-dated row
    happened to share its strike, and the tool reported Webull's mid as
    +$1.19 to +$3.13 above the bot's premium across every contract.

    That is not a divergence between two data sources. It is the difference
    between a seven-day option and a three-day one, and reporting it as
    disagreement would have condemned a source that actually agrees -- measured
    at premium 1.41 vs 1.41 on a matched expiry. "Never mix sources inside one
    snapshot" has a sibling: never compare two instruments and call it one.
    """
    out: dict[tuple[float, str], dict] = {}
    for row in rows:
        if str(row.get("expiry") or "") != expiry.isoformat():
            continue
        strike = row.get("strike")
        right = str(row.get("right") or row.get("type") or "").upper()[:1]
        if strike is None or right not in ("C", "P"):
            continue
        out[(float(strike), right)] = row
    return out


def _busiest_expiry(rows: list[dict]) -> dt.date | None:
    """The expiry the bot has priced most contracts for.

    A better default than "next Friday": it guarantees the comparison has
    something to compare against, and it is the expiry the bot is actually
    working in.
    """
    counts: dict[str, int] = {}
    for row in rows:
        e = str(row.get("expiry") or "")
        if e:
            counts[e] = counts.get(e, 0) + 1
    if not counts:
        return None
    return dt.date.fromisoformat(max(counts, key=lambda k: counts[k]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expiry", help="YYYY-MM-DD; default is the next Friday")
    ap.add_argument("--width", type=int, default=5,
                    help="strikes either side of spot (default 5)")
    ap.add_argument("--use-trading-credentials", action="store_true",
                    help="measure the free sandbox tier with WEBULL_APP_KEY")
    args = ap.parse_args()

    # `.env` is read here, when someone runs this, and never at import: a
    # module that loads it at import arms whoever imports it (WB-2 verifier
    # round 4, B1). With the bot's own loader, not python-dotenv, which strips
    # an inline comment the bot keeps -- on the operator's endpoint line that
    # is the difference between a host the bot refuses and `api.webull.com`.
    # Explicit path, so the working directory does not choose the file.
    from tbot.storage.postgres import load_dotenv
    load_dotenv(pathlib.Path(__file__).resolve().parent.parent / ".env")

    now = dt.datetime.now(ET)
    sess = session_for(now.date())
    in_session = bool(sess and sess.open <= now <= sess.close)
    print(f"now {now:%Y-%m-%d %H:%M:%S} ET   "
          f"{'IN SESSION' if in_session else 'MARKET CLOSED'}")
    if not in_session:
        print("  ! The entitlement test below is MEANINGLESS outside session\n"
              "    hours: quote_time will be the closing print, so a 15-minute\n"
              "    delay cannot be told apart from real time. Re-run in session.")

    # ---------------------------------------------------------------- the source
    if args.use_trading_credentials:
        print("  ! using the TRADING credentials to read quotes. This is for\n"
              "    measuring the free sandbox tier only. Production data keys\n"
              "    must go in WEBULL_DATA_APP_KEY, never WEBULL_APP_KEY, because\n"
              "    that variable feeds the order path and on production the\n"
              "    order path is real money.")
        key = os.environ.get("WEBULL_APP_KEY", "")
        secret = os.environ.get("WEBULL_APP_SECRET", "")
        endpoint = os.environ.get("WEBULL_ENDPOINT", "").strip() or None
        if not (key and secret):
            print("  ! no trading credentials in the environment either")
            return 2
        wb = (WebullQuotes(app_key=key, app_secret=secret, endpoint=endpoint)
              if endpoint else WebullQuotes(app_key=key, app_secret=secret))
    else:
        wb = WebullQuotes.from_env()
        if wb is None:
            print("  ! not armed. Set TBOT_WEBULL_QUOTES=1 and "
                  "WEBULL_DATA_APP_KEY / WEBULL_DATA_APP_SECRET,\n"
                  "    or pass --use-trading-credentials to measure the free "
                  "sandbox tier.")
            return 2

    spot = _spot()
    if spot is None:
        print("  ! no spot from the dashboard; is the service running?")
        return 2
    print(f"spot {spot:.2f}")

    rows = _bot_rows()
    if args.expiry:
        expiry = dt.date.fromisoformat(args.expiry)
    else:
        expiry = _busiest_expiry(rows)
        if expiry is None:
            print("  ! the bot has priced no contracts, so there is nothing to "
                  "compare against")
            return 2
    have = len(_bot_chain(rows, expiry))
    print(f"expiry {expiry}   ({have} bot-priced contracts at this expiry)")
    if not have:
        print("  ! the bot has priced nothing at this expiry -- the comparison\n"
              "    would be against a different instrument. Pick another with "
              "--expiry.")

    # A ladder around spot, capped so one request covers it. Twenty is the
    # venue's hard limit and the reason this tool measures candidates rather
    # than a chain.
    base = round(spot / 2.5) * 2.5
    strikes = [base + 2.5 * i for i in range(-args.width, args.width + 1)]
    syms: list[tuple[str, float, str]] = []
    for s in strikes:
        for right in ("C", "P"):
            syms.append((occ_symbol("TSLA", expiry, right, s), s, right))
    syms = syms[:MAX_SYMBOLS_PER_REQUEST]
    print(f"asking Webull for {len(syms)} contracts (cap {MAX_SYMBOLS_PER_REQUEST})\n")

    got = wb.snapshot([s for s, _, _ in syms])
    if not got:
        print("  ! Webull returned nothing. Armed? Entitled? Reachable?")
        return 1

    bot = _bot_chain(rows, expiry)

    # ------------------------------------------------------- 1. the entitlement
    delays = {s.delay_minutes for s in got.values() if s.delay_minutes is not None}
    ages = [s.age_s for s in got.values() if s.age_s is not None]
    print("=== 1. ENTITLEMENT ===")
    print(f"  delay_minutes reported : {sorted(delays) if delays else 'absent'}")
    if ages:
        ages.sort()
        print(f"  measured quote age     : median {ages[len(ages)//2]:.0f}s  "
              f"max {ages[-1]:.0f}s")
    if delays == {0.0}:
        print("  -> REAL TIME. The entitlement reached this account.")
    elif delays:
        print(f"  -> STILL DELAYED at {sorted(delays)} minutes. Not entitled "
              "(or not on this endpoint).")

    # ------------------------------------------------ 2. what Webull adds
    print("\n=== 2. WHAT WEBULL ADDS ===")
    sized = sum(1 for s in got.values()
                if s.quote.bid_size is not None and s.quote.ask_size is not None)
    print(f"  contracts with BOTH quote sizes : {sized} of {len(got)}")
    print("    (the bot's own chain publishes none, which is why every one of\n"
          "     its round trips so far is a one-lot)")
    stamped = sum(1 for s in got.values() if s.quote_time is not None)
    print(f"  contracts with a real quote_time: {stamped} of {len(got)}")

    # ---------------------------------------------- 3. agreement and spread
    print("\n=== 3. AGREEMENT, AND WHOSE BOOK IS TIGHTER ===")
    print(f"  {'contract':20}{'wb bid/ask':>16}{'wb spr':>8}{'bot prem':>10}"
          f"{'diff':>9}{'sizes':>10}")
    wb_spreads, diffs, compared = [], [], 0
    for sym, strike, right in syms:
        snap = got.get(sym)
        if snap is None:
            continue
        q = snap.quote
        spr = q.ask - q.bid
        wb_spreads.append(spr)
        mid = (q.ask + q.bid) / 2
        row = bot.get((strike, right))
        prem = row.get("premium") if row else None
        if isinstance(prem, int | float) and prem > 0:
            diffs.append(abs(mid - float(prem)))
            compared += 1
            diff_s = f"{mid - float(prem):+.3f}"
            prem_s = f"{float(prem):.2f}"
        else:
            diff_s, prem_s = "--", "--"
        sizes = (f"{int(q.bid_size)}x{int(q.ask_size)}"
                 if q.bid_size is not None and q.ask_size is not None else "--")
        print(f"  {sym[-9:]:20}{q.bid:>8.2f}/{q.ask:<7.2f}{spr:>8.3f}"
              f"{prem_s:>10}{diff_s:>9}{sizes:>10}")

    if wb_spreads:
        wb_spreads.sort()
        med = wb_spreads[len(wb_spreads) // 2]
        # Spread ONCE, not twice. Buying at the ask and selling at the bid
        # costs (ask - bid) relative to mid-to-mid, so a $0.02 spread is $2.00
        # a contract -- which is the figure recorded on 2026-09-18. The first
        # version of this line printed `* 100 * 2` and doubled it.
        print(f"\n  Webull median spread   ${med:.3f}  "
              f"-> ${med * 100:.2f} round trip per contract")
        atm = min(wb_spreads)
        print(f"  tightest in the ladder ${atm:.3f}  -> ${atm * 100:.2f}")
        print("  The median spans deep ITM strikes the bot would not buy; what\n"
              "  matters is the band it trades. Its own chain assumed $3.00.")
    if diffs:
        diffs.sort()
        print(f"  |mid - bot premium|    median ${diffs[len(diffs)//2]:.3f} "
              f"over {compared} contracts   max ${diffs[-1]:.3f}")
        print("  -> a small median means the two books agree and Webull can be\n"
              "     believed; a large one means it must be settled before use.")
    else:
        print("\n  ! no overlapping strikes to compare against the bot's chain")

    print("\nNothing was written and no order was placed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
