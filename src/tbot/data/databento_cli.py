"""The operator's way in and out of the Databento budget.

``python -m tbot.data.databento_cli status`` reads the ledger and says what is
left. ``... price`` asks the vendor what a query would cost without buying it.
``... fetch`` is the only subcommand that can spend, and it still refuses
unless this host is armed with ``TBOT_ALLOW_DATABENTO``.

This module is also where ``databento_budget_usd`` is read, which is the whole
reason it exists as a module rather than as a handful of shell commands: a
config key nothing reads is a lie to the operator, and the audit in
``tests/test_config.py`` fails the build over exactly that.

Nothing here runs on a cycle and nothing here is imported by the trading loop.
Historical OPRA data trailed the clock by 194 minutes when this was written,
which is worse than the 900s the live chain already assumes, so it cannot
price a decision. It can only grade one after the fact.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

import httpx

from tbot.config import load_config
from tbot.data.databento import (
    DEFAULT_MARGIN,
    BudgetExceeded,
    DatabentoClient,
    DatabentoUnavailable,
    allow_databento,
    spent_usd,
    summarise_spend,
    timeseries_params,
)
from tbot.storage.db import connect, migrate

CACHE_DIRNAME = "databento_cache"

# Exit codes: 2 unavailable (no key), 3 not armed, 4 refused at the ceiling,
# 5 the vendor failed the request (a non-2xx status, a timeout, no connection).
VENDOR_HTTP_ERROR = 5


def _open(config: dict[str, Any]) -> tuple[Any, DatabentoClient, bool]:
    """Open the ledger and build the client, and say whether this host is armed.

    Was: the arming check lived in ``_fetch``, run *before* this function was
    called, purely because that was the order the two statements happened to
    be written in. Nothing stopped a later edit moving ``_open(config)`` above
    the check, or adding a caller that built ``DatabentoClient`` straight from
    ``status``'s or ``price``'s import of it -- either one would have read
    ``os.environ`` *after* ``load_dotenv()`` below had merged ``.env`` into
    it, so a key sitting only in the operator's file would have started
    arming spend on an unattended restart. See
    ``tests/test_databento_spending_armed_by_line_order_alone.py``.

    The fix is to make the property hold by construction rather than by
    caution: the verdict is read here, as the first thing this function does,
    in the same breath as the ``load_dotenv()`` call it must precede -- so no
    reordering of *callers* can put them the wrong way round, only editing
    this function itself could. It is threaded into the client too
    (``armed=``), so ``billable`` itself refuses regardless of what the
    caller remembered to check.
    """
    from pathlib import Path

    from tbot.storage.postgres import load_dotenv

    armed = allow_databento(os.environ)
    load_dotenv()
    conn = connect(config["sqlite_path"])
    migrate(conn)
    client = DatabentoClient(
        conn,
        budget_usd=float(config["databento_budget_usd"]),
        cache_dir=Path(config["data_dir"]) / CACHE_DIRNAME,
        armed=armed,
    )
    return conn, client, armed


def _status(config: dict[str, Any], _args: argparse.Namespace) -> int:
    conn, _, _ = _open(config)
    s = summarise_spend(conn, float(config["databento_budget_usd"]))
    print(s.describe())
    for row in conn.execute(
            "SELECT requested_at, endpoint, state, estimate_usd, reserved_usd, "
            "settled_usd, dataset, schema_name FROM databento_spend "
            "ORDER BY id DESC LIMIT 15"):
        charged = row["settled_usd"] if row["state"] == "SETTLED" else row["reserved_usd"]
        print(f"  {row['requested_at'][:19]}  {row['state']:<8} "
              f"${float(charged or 0):>8.4f}  {row['dataset'] or '-'} "
              f"{row['schema_name'] or ''}")
    return 0


def _price(config: dict[str, Any], args: argparse.Namespace) -> int:
    """What would this cost? Free, and never buys anything.

    **This must answer exactly what the guard would answer.** It used to carry
    its own ``1.25``, and a second copy of a constant is a constant that drifts:
    raise ``DEFAULT_MARGIN`` and this would have gone on telling an operator a
    query was affordable while ``_reserve`` refused it -- or the reverse, which
    is worse, because it reads as the vendor's fault.

    So the reservation is computed once, from the guard's own constant, and
    printed and gated from that one value; and the verdict reproduces
    ``_reserve``'s own comparison against ``spent_usd(conn)`` rather than
    against :attr:`SpendSummary.remaining_usd`. Those two agree everywhere
    except one corner, and money is where corners are worth spending three
    lines on: ``remaining_usd`` is floored at zero, so a **free** query against
    an over-committed ledger reads as "$0.0000 <= $0.0000, affordable" here
    while ``already + 0 > budget`` refuses it there.
    """
    conn, client, _ = _open(config)
    params = timeseries_params(args.dataset, args.symbols, args.schema,
                               args.start, args.end, stype_in=args.stype_in)
    params.pop("encoding")
    try:
        cost = client.estimate_usd(**params)
    except DatabentoUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except httpx.HTTPError as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return VENDOR_HTTP_ERROR
    s = client.summary()
    reserved = cost * DEFAULT_MARGIN
    already = spent_usd(conn)
    print(f"estimate      ${cost:.4f}")
    print(f"reserved as   ${reserved:.4f}  (estimate x {DEFAULT_MARGIN:g} margin)")
    print(f"budget left   ${s.remaining_usd:.4f} of ${s.budget_usd:.2f}")
    print("affordable" if already + reserved <= s.budget_usd
          else "REFUSED: this would pass the ceiling")
    return 0


def _fetch(config: dict[str, Any], args: argparse.Namespace) -> int:
    """The only subcommand that can spend money.

    The arming verdict comes back from ``_open`` rather than being read here
    a second time: see that function's docstring for why re-reading
    ``os.environ`` at this point, after ``_open`` has already run, would be
    exactly the ordering bug this file was written to close.
    """
    _, client, armed = _open(config)
    if not armed:
        print("refusing: TBOT_ALLOW_DATABENTO is not set in this environment.\n"
              "Arming is a host action, not a file: run this as\n"
              "  TBOT_ALLOW_DATABENTO=1 python -m tbot.data.databento_cli fetch ...",
              file=sys.stderr)
        return 3
    params = timeseries_params(args.dataset, args.symbols, args.schema,
                               args.start, args.end, stype_in=args.stype_in)
    try:
        body = client.billable("timeseries.get_range", **params)
    except BudgetExceeded as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 4
    except DatabentoUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except httpx.HTTPError as exc:
        # If this came after the reservation, ``billable`` has already left the
        # row RESERVED: the vendor may have served it, and unknown is not zero.
        # The summary below counts it, so the operator sees what it holds.
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(client.summary().describe(), file=sys.stderr)
        return VENDOR_HTTP_ERROR
    if args.out:
        with open(args.out, "wb") as fh:
            fh.write(body)
        print(f"wrote {len(body):,} bytes to {args.out}")
    else:
        sys.stdout.buffer.write(body)
    print(client.summary().describe(), file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tbot.data.databento_cli",
        description="Databento historical data, behind a hard spend ceiling.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="what has been spent, and what is left")

    def _query_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dataset", default="OPRA.PILLAR")
        p.add_argument("--symbols", default="TSLA.OPT")
        p.add_argument("--schema", default="cbbo-1m")
        p.add_argument("--stype-in", dest="stype_in", default="parent")
        p.add_argument("--start", required=True)
        p.add_argument("--end", required=True)

    _query_args(sub.add_parser("price", help="what a query would cost (free)"))
    f = sub.add_parser("fetch", help="buy a query (needs TBOT_ALLOW_DATABENTO)")
    _query_args(f)
    f.add_argument("--out", help="write the body here instead of stdout")

    args = parser.parse_args(argv)
    config = load_config()
    return {"status": _status, "price": _price, "fetch": _fetch}[args.cmd](
        config, args)


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())
