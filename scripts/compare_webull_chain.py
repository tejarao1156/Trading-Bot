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

from tbot.broker.webull import webull_credentials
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


def _spot(mk: dict | list | None) -> tuple[float, str] | None:
    """The spot to centre the ladder on, and what it is.

    ``realtime_spot`` first: the bot's independently polled consensus. The
    first version asked for ``underlying_realtime`` and ``underlying_last``,
    which ``/api/market`` does not serve -- measured by read-only curl, both
    absent -- so it always fell through to ``spot``, the delayed chain's
    underlying (379.15 against a real-time 378.53 that session). The chain's
    number is still good enough to place a ladder, but it is named as what it
    is, never printed as plain "spot".
    """
    if not isinstance(mk, dict):
        return None
    v = mk.get("realtime_spot")
    if isinstance(v, int | float) and v > 0:
        return float(v), "real time"
    v = mk.get("spot")
    if isinstance(v, int | float) and v > 0:
        label = "delayed chain"
        if mk.get("stale") is not False:
            label += ", STALE or age unknown"
        return float(v), label
    return None


def _chain_comparable(mk: dict | list | None) -> tuple[bool, str]:
    """Whether the bot's premiums are recent enough to compare with Webull's.

    ``/api/contracts`` carries only a market DATE, so the instant comes from
    ``/api/market``, which serves the same view's ``snapshot_ts`` and the bot's
    own ``stale`` verdict (``data_age_s`` against ``max_chain_staleness_s``).
    The first version never asked, so a chain from the previous close was
    scored against a live Webull mid and the difference -- time -- was reported
    as two sources disagreeing. A missing ``stale`` is not "fresh": unknown is
    not zero.
    """
    if not isinstance(mk, dict):
        return False, "bot chain age unknown (no /api/market)"
    when = mk.get("snapshot_ts")
    age = mk.get("age_at_least_s", mk.get("data_age_s"))
    age_s = f"{age:.0f}s" if isinstance(age, int | float) else "unknown"
    desc = f"bot chain snapshot {when or 'unknown'}   age at least {age_s}"
    stale = mk.get("stale")
    if stale is False:
        return True, desc
    if stale is True:
        return False, desc + "   STALE"
    return False, desc + "   staleness unknown"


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
              "    must go in WEBULL_DATA_APP_KEY, never WEBULL_APP_KEY_PAPER,\n"
              "    because that variable feeds the order path and on production\n"
              "    the order path is real money.")
        # Through `webull_credentials()`, the one reader (design §11.1, WB-4
        # N3) -- never the legacy plain names directly. It reads ONLY the
        # `_PAPER` names, so this probe now needs the same three the paper
        # broker needs (key, secret and account id), not just the two this
        # script used to read on its own.
        creds = webull_credentials(os.environ)
        if creds is None:
            print("  ! no trading credentials in the environment either "
                  "(WEBULL_APP_KEY_PAPER, WEBULL_APP_SECRET_PAPER and "
                  "WEBULL_ACCOUNT_ID_PAPER must all be set)")
            return 2
        wb = WebullQuotes(app_key=creds["app_key"],
                          app_secret=creds["app_secret"],
                          endpoint=creds["endpoint"])
    else:
        wb = WebullQuotes.from_env()
        if wb is None:
            print("  ! not armed. Set TBOT_WEBULL_QUOTES=1 and "
                  "WEBULL_DATA_APP_KEY / WEBULL_DATA_APP_SECRET,\n"
                  "    or pass --use-trading-credentials to measure the free "
                  "sandbox tier.")
            return 2

    market = _api("/api/market")
    got_spot = _spot(market)
    if got_spot is None:
        print("  ! no spot from the dashboard; is the service running?")
        return 2
    spot, spot_kind = got_spot
    print(f"spot {spot:.2f}   ({spot_kind})")
    comparable, chain_desc = _chain_comparable(market)
    print(chain_desc)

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
    if not comparable:
        print("  ! the bot's chain is stale or of unknown age, so its premiums\n"
              "    are from a different instant than Webull's. Webull's own\n"
              "    spreads are shown; agreement is NOT measured this run.")
    wb_spreads, diffs, compared, one_sided = [], [], 0, 0
    for sym, strike, right in syms:
        snap = got.get(sym)
        if snap is None:
            continue
        q = snap.quote
        # A zero side is a one-sided market, not a price of zero: its "mid" is
        # half the ask. A crossed book has a negative spread that `min()` would
        # crown as the tightest. `quote_from_snapshot` rejects only an ABSENT
        # side, so both reach here and neither is a two-sided quote. A locked
        # book (bid == ask) is a price and is kept.
        if q.bid <= 0 or q.ask <= 0 or q.ask < q.bid:
            one_sided += 1
            print(f"  {sym[-9:]:20}{q.bid:>8.2f}/{q.ask:<7.2f}"
                  "  one-sided/crossed -- not compared")
            continue
        spr = q.ask - q.bid
        wb_spreads.append(spr)
        mid = (q.ask + q.bid) / 2
        row = bot.get((strike, right))
        prem = row.get("premium") if row else None
        diff_s, prem_s = "--", "--"
        if isinstance(prem, int | float) and prem > 0:
            prem_s = f"{float(prem):.2f}"
            # Only a premium from the same instant is a measurement of
            # agreement. A stale or unaged chain's premium is shown, but its
            # difference from a live mid measures time, so it is not scored.
            if comparable:
                diffs.append(abs(mid - float(prem)))
                compared += 1
                diff_s = f"{mid - float(prem):+.3f}"
        sizes = (f"{int(q.bid_size)}x{int(q.ask_size)}"
                 if q.bid_size is not None and q.ask_size is not None else "--")
        print(f"  {sym[-9:]:20}{q.bid:>8.2f}/{q.ask:<7.2f}{spr:>8.3f}"
              f"{prem_s:>10}{diff_s:>9}{sizes:>10}")

    if one_sided:
        print(f"\n  {one_sided} one-sided or crossed row(s) excluded; the figures "
              "below describe\n  two-sided quotes only, so they flatter the book.")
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
    elif comparable:
        print("\n  ! no overlapping strikes to compare against the bot's chain")

    print("\nNothing was written and no order was placed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
