#!/usr/bin/env python
"""The preview gate. Run this before arming the Webull adapter, not after.

**It places nothing.** Every call it makes is a read or Webull's own
``preview_order``, which the venue documents as non-mutating and which was
verified as such on 2026-09-14: it returns an estimated cost and fee and creates
no order (``list_order_open`` stayed empty afterwards).

What it is for
--------------
``broker/webull.py`` has never placed an order. Its fill-shaped paths are
exercised only against mocks, and the field names a *working* order uses for its
status and its fills are read through alias lists rather than from an observed
response. This script is what turns that from a guess into a measurement without
risking money: it proves that the credentials sign, that the account answers,
that a real TSLA contract resolves, and that the exact order body the adapter
would place is one the venue accepts.

    python scripts/webull_preview.py                 # nearest Friday, near the money
    python scripts/webull_preview.py --occ TSLA260918C00380000 --limit 1.40

Reads ``WEBULL_APP_KEY``, ``WEBULL_APP_SECRET``, ``WEBULL_ACCOUNT_ID`` and
``WEBULL_ENDPOINT`` from the environment or ``.env``. It never prints any of
them. ``TBOT_ALLOW_WEBULL`` is deliberately **not** consulted: arming the
trading loop and asking the venue a question by hand are different decisions,
and this is the one that has to come first.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from tbot.broker.webull import WebullBroker, webull_credentials
from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote, parse_occ_symbol
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.postgres import load_dotenv


def _default_occ() -> str:
    """A TSLA call at the nearest Friday, struck at a round number near spot.

    Only a default, and a deliberately crude one: the point of the gate is the
    request shape and the credentials, and a contract the venue does not list
    answers that just as usefully (HTTP 417, ``invalid ... strike_price,
    option_expire_date``) as one it does.
    """
    today = market_date(dt.datetime.now(dt.UTC))
    friday = today + dt.timedelta(days=(4 - today.weekday()) % 7 or 7)
    return f"TSLA{friday:%y%m%d}C00400000"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--occ", default=None, help="OCC symbol to preview")
    ap.add_argument("--limit", type=float, default=1.00,
                    help="limit price per share (default 1.00)")
    ap.add_argument("--quantity", type=int, default=1)
    args = ap.parse_args(argv)

    load_dotenv()
    creds = webull_credentials(os.environ)
    if creds is None:
        print("WEBULL_APP_KEY, WEBULL_APP_SECRET and WEBULL_ACCOUNT_ID must all "
              "be set (in the environment or in .env). Nothing was sent.")
        return 2

    occ = args.occ or _default_occ()
    root, expiry, right, strike = parse_occ_symbol(occ)
    print(f"endpoint {creds['endpoint']}  region {creds['region']}  "
          f"account <redacted>")
    print(f"contract {occ}  =  {root} {expiry} {strike:g} "
          f"{'CALL' if right == 'C' else 'PUT'}")

    broker = WebullBroker(**creds)

    # The adapter's own payload builder, so what is previewed is exactly what
    # would be placed. A second hand-written body here would be a parallel
    # predicate and could drift from the one that trades.
    #
    # The quote carries the contract and the operator's limit and nothing else:
    # sizes are None because none were read, and the greeks are zero because
    # they are not used to build an order. Nothing downstream sees it -- it
    # exists only so `_order_payload` has the shape it takes in the engine.
    q = OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry, right=right, strike=strike,
        bid=args.limit, ask=args.limit, bid_size=None, ask_size=None,
        last=args.limit, volume=0.0, open_interest=0.0, iv=0.0,
        delta=0.0, gamma=0.0, theta=0.0, vega=0.0,
        volume_known=False, open_interest_known=False,
    )
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)],
                         quantity=args.quantity, limit_price=args.limit,
                         submitted_at=dt.datetime.now(dt.UTC))
    payload = broker._order_payload(intent, "preview" + "0" * 25)
    print("\nrequest body (exactly what place_order would send):")
    print(json.dumps(payload, indent=2))

    print("\nasking the venue to preview it -- nothing is placed ...")
    try:
        resp = broker._api().preview_order(creds["account_id"], [payload])
    except Exception as exc:
        print(f"REFUSED: {type(exc).__name__}: {exc}")
        print("\nA refusal here is a result, not a failure: it says the "
              "credentials, the account or the contract are not what the "
              "adapter assumes. Do not arm until this returns a cost.")
        return 1
    print(f"HTTP {resp.status_code}")
    print(json.dumps(resp.json(), indent=2))

    print("\nopen orders after the preview (must be unchanged):")
    print(json.dumps(broker._api().list_order_open(creds["account_id"]).json(),
                     indent=2))
    print("\nThe gate is passed when the preview returns an estimated cost and "
          "the open-order list is unchanged. Arming is still a separate, "
          "deliberate act: export TBOT_ALLOW_WEBULL=1 in the process that "
          "starts the bot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
