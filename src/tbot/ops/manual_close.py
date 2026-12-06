"""``python -m tbot.ops.manual_close``: the ONE way an operator asks the bot to sell a position.

OPERATOR-MANUAL-CLOSE (9 Nov 2026, paper account only, ``docs/CLAUDE.md`` section 4). The
operator asked for a "Sell" button on the dashboard. The dashboard stays read-only (CLAUDE.md
section 7, enforced by ``tests/test_no_control_exists_anywhere_on_the_page.py``): an interface
that can act on the bot is a second path to trading that bypasses the risk engine. So this is a
separate process the operator runs, by hand, the same pattern ``python -m tbot.capital``
already uses for money moved by hand. It imports nothing from ``tbot.web``, and the web layer
imports nothing from here.

::

    python -m tbot.ops.manual_close SYMBOL [--reason TEXT] [--dry-run]
    python -m tbot.ops.manual_close --list

Writing a request does not sell anything by itself. The running bot reads the table through
``Application._apply_manual_close_requests`` and hands the symbol to
``Engine.manual_close_requested``; the exit stage then short-circuits that one lot straight to
``ExitReason.OPERATOR_MANUAL`` and sells it through the EXACT same order-building code every
other exit reason already uses -- never a second, parallel way to submit a sell order.

**When.** With ``manual_close_fast_lane`` on (N16, 20 Nov 2026, paper only) and the held read in
``act`` mode, the loop looks at the table about once a second while the market is open and the bot
holds a lot, and runs an exit-only pass for the requested lot (``Engine.run_requested_exits``): the
venue is reconciled, the contract is read once, and the sale usually goes out within seconds (not
measured yet). When the pass cannot run (the switch is off, the read gave no fresh price, the
market is closed, the bot has just restarted) the request waits for the next cycle (about a
minute, no restart), which sells it as it always did. A restart replays nothing special here: the
row stays ``pending`` on disk and is picked up again after boot.

It is safe while the bot runs: a write is one ``BEGIN IMMEDIATE`` transaction of a few rows
against the bot's five-second busy timeout; ``--list`` and ``--dry-run`` open the ledger
read-only. It never creates the table (the bot's boot does) and never touches a position or an
order directly -- the row is a REQUEST, and only the running bot's own risk-gated exit stage
acts on it.

Exit codes: 0 done (or already recorded: nothing written), 1 refused (the reason is printed),
2 a usage error.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import logging
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = ["main"]


class Refused(Exception):
    """The command will not do this. The message is the reason, printed as is."""


# ------------------------------------------------------------------ plumbing
def effective_config(environ: Mapping[str, str] | None = None) -> dict:
    """The configuration the BOT is running with, as far as this process can know it.

    The same composition ``tbot.capital.effective_config`` uses, for the same reason: this
    command needs the ledger path and the live switch state, never the network.
    """
    from tbot.config import load_config
    from tbot.storage.config_sync import apply_overlay
    from tbot.storage.config_table import ConfigTable
    from tbot.storage.postgres import load_dotenv

    if environ is None:
        load_dotenv()
    cfg = load_config(None if environ is None else dict(environ))
    cache = Path(cfg["data_dir"]) / "config_cache.json"
    try:
        accepted = ConfigTable(mirror=None, cache_path=cache).load(cfg)
        cfg = apply_overlay(cfg, accepted, env=None if environ is None else dict(environ))
    except Exception as exc:                          # pragma: no cover - guard
        logging.getLogger("tbot").error(
            "settings cache unreadable (%s); using the defaults and environment", exc)
    return cfg


def _open_readonly(path: Path) -> sqlite3.Connection:
    """The ledger opened ``mode=ro``: no write lock, no file created, no WAL growth."""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0,
                               isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        return conn
    except sqlite3.Error:
        from tbot.storage.db import connect

        return connect(path)


def _open_writable(path: Path) -> sqlite3.Connection:
    from tbot.storage.db import connect

    return connect(path)


def _open_positions(conn: sqlite3.Connection, cfg: dict, at: dt.datetime) -> set[str]:
    """OCC symbols this ledger currently holds, from a fresh replay. Read-only."""
    from tbot.storage.capital import load_capital_events
    from tbot.storage.trades import load_fills, rebuild_portfolio

    enabled = bool(cfg.get("capital_events_enabled", True))
    events = load_capital_events(conn, strict=True) if enabled else []
    fills = load_fills(conn, strict=True)
    pf = rebuild_portfolio(conn, float(cfg["capital"]), fills=fills, as_of=at,
                           capital_events=list(events))
    return {p.occ_symbol for p in pf.open_positions}


def _clean_reason(reason: str | None) -> str | None:
    if reason is None:
        return None
    text = " ".join(str(reason).split())
    if len(text) > 200:
        raise Refused(f"the reason is {len(text)} characters; the limit is 200")
    import re

    if "@" in text or re.search(r"[0-9]{8,}", text):
        raise Refused("the reason looks like an email address or an account number; keep "
                      "it to what you want recorded about this close")
    return text or None


# --------------------------------------------------------------- the commands
def _list(conn: sqlite3.Connection, emit) -> int:
    from tbot.storage.manual_close import load_requests

    rows = load_requests(conn, strict=True)
    if not rows:
        emit("no manual-close requests on record")
        return 0
    for r in rows:
        state = r.status
        if r.status == "applied":
            state += (f" at {r.applied_price:.2f}" if r.applied_price is not None
                      else " (no matching fill found -- the price is unknown)")
        if r.status == "expired":
            state += (" (no resolution was recorded for it: its lot was gone, or a later lot is not the "
                      "one asked about; if the lot was sold, the sale is in the ledger's fills, and no price "
                      "is attached to this request)")
        emit(f"  #{r.id}  {r.occ_symbol:<24} requested {r.requested_at}  [{state}]"
             + (f"  reason: {r.reason}" if r.reason else ""))
    return 0


def _sale_timing_sentence(cfg: Mapping[str, Any]) -> str:
    """When the bot will sell the lot, said only as far as this configuration can keep it.

    "Within seconds" needs the engine's own conditions (N16, ``Engine._fast_lane_on`` and
    ``_held_read_mode``): the switch, ``manual_close_enabled`` and the held read each exactly ``True``
    / ``True`` / ``"act"`` and the profile exactly ``"paper"``. Anything else -- the rollback row, the
    held read in ``shadow`` or ``off``, a prod or unreadable profile -- is the next cycle, as it
    always was. Even when it holds, the pass is skipped for a stated reason in some moments (a
    breaker, a restart, no fresh price), and the sentence says so.
    """
    fast = (cfg.get("manual_close_fast_lane") is True and cfg.get("manual_close_enabled") is True
            and cfg.get("profile") == "paper" and cfg.get("held_read_mode") == "act")
    if fast:
        return ("While the market is open the bot usually sells it within seconds; if its quick "
                "pass cannot run, at its next cycle (about a minute).")
    return "The bot sells it at its next cycle (about a minute)."


def _request(conn: sqlite3.Connection, cfg: dict, at: dt.datetime, emit, *,
             occ_symbol: str, reason: str | None, dry_run: bool) -> int:
    from tbot.storage.manual_close import AlreadyPending, insert_request, table_present

    if not bool(cfg.get("manual_close_enabled", True)):
        raise Refused("refused: manual_close_enabled is false, so the bot ignores this "
                      "table. Switch it on (TBOT_MANUAL_CLOSE_ENABLED=true) and restart "
                      "first; writing a row now would record a request the bot does not "
                      "pick up.")
    if not table_present(conn):
        raise Refused("refused: this ledger has no manual_close_request table yet. "
                      "Restart the bot once after the merge; its boot creates the table. "
                      "This command never creates it.")
    held = _open_positions(conn, cfg, at)
    if occ_symbol not in held:
        raise Refused(
            f"refused: {occ_symbol} is not a currently open position in this ledger. "
            f"Open: {', '.join(sorted(held)) if held else '(none)'}")
    reason = _clean_reason(reason)
    if dry_run:
        emit(f"dry run: would request a manual close of {occ_symbol}"
             + (f" (reason: {reason})" if reason else "") + "; nothing written.")
        return 0
    try:
        row = insert_request(conn, occ_symbol=occ_symbol, requested_at=at, reason=reason,
                             source="cli")
    except AlreadyPending as exc:
        emit(str(exc))
        return 0
    emit(f"recorded: manual-close request #{row.id} for {occ_symbol}, requested "
         f"{row.requested_at}" + (f", reason: {reason}" if reason else "") +
         f". {_sale_timing_sentence(cfg)} A restart replays nothing special -- the row stays "
         "pending until the bot picks it up.")
    return 0


# ---------------------------------------------------------------------- main
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tbot.ops.manual_close",
        description=(__doc__ or "").split("\n\n", 1)[0],
        epilog=(__doc__ or ""), formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", help="the ledger file (default: the configured sqlite_path)")
    parser.add_argument("occ_symbol", nargs="?",
                        help="the OCC symbol of the open position to close")
    parser.add_argument("--reason", help="why; stored with the request, your own free text")
    parser.add_argument("--dry-run", action="store_true",
                        help="show what would be written, write nothing (opens the ledger "
                             "read-only)")
    parser.add_argument("--list", action="store_true",
                        help="read-only: every manual-close request on record")
    return parser


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None,
         out=None, environ: Mapping[str, str] | None = None) -> int:
    """Run the command. ``now``, ``out`` and ``environ`` are for tests."""
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr, format="%(message)s")
    stream = out if out is not None else sys.stdout

    def emit(line: str = "") -> None:
        print(line, file=stream)

    args = _parser().parse_args(argv)
    if not args.list and not args.occ_symbol:
        emit("nothing to do: give an OCC symbol to close, or pass --list")
        return 2
    if args.list and args.occ_symbol:
        emit("--list takes no OCC symbol")
        return 2
    at = now or dt.datetime.now(dt.UTC)
    if at.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    read_only = args.list or args.dry_run
    conn = None
    try:
        cfg = effective_config(environ)
        path = Path(args.db or cfg["sqlite_path"])
        if not path.exists():
            raise Refused(f"refused: there is no ledger at {path}. This command never "
                          f"creates one.")
        conn = _open_readonly(path) if read_only else _open_writable(path)
        if args.list:
            return _list(conn, emit)
        if not read_only:
            conn.execute("BEGIN IMMEDIATE")
        try:
            code = _request(conn, cfg, at, emit, occ_symbol=args.occ_symbol,
                            reason=args.reason, dry_run=args.dry_run)
        except BaseException:
            if not read_only:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
            raise
        if not read_only:
            conn.execute("COMMIT")
        return code
    except Refused as exc:
        emit(str(exc))
        return 1
    except sqlite3.Error as exc:
        emit(f"refused: the ledger could not be read or written ({type(exc).__name__}: "
             f"{exc}). Nothing was changed.")
        return 1
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error):
                conn.close()


if __name__ == "__main__":                              # pragma: no cover
    raise SystemExit(main())
