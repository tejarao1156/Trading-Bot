"""``python -m tbot.capital``: the ONE place money is added to or taken out of the book.

Design: ``docs/audit/research/capital-ledger.md``. The dashboard stays read-only
(CLAUDE.md section 7): this is a separate process the operator runs, it imports
nothing from ``tbot.web``, and the web layer imports nothing from here. The
running bot picks a recorded row up on its next cycle (about a minute, no
restart); a restart, including the daily 07:00 ET kickstart, replays it anyway.

::

    python -m tbot.capital status
    python -m tbot.capital list
    python -m tbot.capital add AMOUNT [--note T] [--again] [--dry-run] [--allow-large]
    python -m tbot.capital remove AMOUNT [--from-float] [--note T] [--again] [--dry-run]
    python -m tbot.capital release-reserve AMOUNT [--note T] [--again] [--dry-run]

Defaults in force (the recommended ones, stated so nobody has to guess them):

* ``remove`` takes the reserve first (banked profit), then the float, so taking
  out a day's winnings leaves the trading size where it was. ``--from-float``
  takes it from the float alone and shrinks the trading size.
* The $250 ceiling is per POSITION as well as per order: a float that grows past
  $1,000 buys more positions, not bigger ones.
* The friction budget (R7) stays at 5% of the configured ``capital``: after the
  float passes it, that is tighter than 5% of the float, which is a refusal and
  never a loosening.
* Recording is refused during the regular session (09:30-16:00 ET, 13:00 on an
  early close, from the exchange calendar). The kill switch's denominator and
  R2, R14 and R15 would otherwise change part-way through a session.
* A release ADDS to the float; it does not refill it. The dollars already lost
  stay lost, so a release cannot lift a drawdown halt.

It is safe while the bot runs: a write is one ``BEGIN IMMEDIATE`` transaction of
tens of milliseconds against the bot's five-second busy timeout; ``status``,
``list`` and ``--dry-run`` open the ledger read-only. It never creates the table
(the bot's boot does) and never touches the ``capital`` setting -- **do not change
``capital`` for this**: replay is ``opening capital + fills + events``, so changing
it re-bases the whole history, events included.

**Rollback is not a free undo once a withdrawal is on record.** Switching
``capital_events_enabled`` off (or reverting the code) makes the replay ignore
this table, so withdrawn money comes back into the book and every cap is sized on
it again. The bot says so at boot whenever that is the case.

``--note`` is mirrored to a third-party database: no names, no email addresses, no
account numbers. The command refuses a note that looks like one.

Exit codes: 0 done (or already recorded: nothing written), 1 refused (the reason is
printed), 2 a usage error.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import logging
import math
import re
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = ["main"]

RECENT_RETRY_WINDOW = dt.timedelta(hours=12)
"""The same verb and amount recorded within this long, under a DIFFERENT effective
date, is treated as a retry that crossed a session boundary (a command that failed
ambiguously at 09:25 and was re-run at 16:30), not as a new deposit. ``--again``
says it is another one. Twelve hours leaves a routine daily top-up (24 hours
apart) alone."""

NOTE_MAX = 200


class Refused(Exception):
    """The command will not do this. The message is the reason, printed as is."""


# ------------------------------------------------------------------ plumbing
def effective_config(environ: Mapping[str, str] | None = None) -> dict:
    """The configuration the BOT is running with, as far as this process can know it.

    Environment (and ``.env``, when run from the repository root) over the
    defaults, then the settings table's last-known-good local cache over that,
    exactly as ``app.build`` composes it. The Postgres mirror is never contacted:
    this command needs the ledger, not the network. The ``capital`` it reads here
    is the opening balance the replay starts from, so it must be the bot's.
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
        # A WAL database with no -shm beside it cannot always be opened read-only.
        # Fall back to the ordinary connection and READ with it: nothing below a
        # read-only command writes.
        from tbot.storage.db import connect

        return connect(path)


def _open_writable(path: Path) -> sqlite3.Connection:
    from tbot.storage.db import connect

    return connect(path)


def _replay(conn: sqlite3.Connection, cfg: dict, events: list, at: dt.datetime):
    """The book the bot would rebuild from this ledger and these events. Pure."""
    from tbot.storage.trades import load_fills, rebuild_portfolio

    fills = load_fills(conn, strict=True)
    return rebuild_portfolio(conn, float(cfg["capital"]), fills=fills, as_of=at,
                             capital_events=list(events))


def _usd(x: float) -> str:
    return f"${x:,.2f}"


def _floor_cents(dollars: float) -> int:
    """Whole cents at or below ``dollars``, tolerant of float noise."""
    return math.floor(dollars * 100.0 + 1e-6)


# ------------------------------------------------------------------ figures
@dataclass(frozen=True)
class Figures:
    cash: float
    reserve: float
    float_amount: float
    base: float
    cap: float
    drawdown: float
    halt_level: float
    distance: float
    losing_day_limit: float
    kill_limit: float
    buying_power: float
    breached: bool
    realised_float_equity: float
    held: tuple[tuple[str, float], ...]
    exposure: float


def figures(pf, cfg: dict) -> Figures:
    from tbot.risk.drawdown import float_state
    from tbot.risk.portfolio import affordable_cap

    fs = float_state(pf, cfg, None)
    base = pf.float_equity(None)
    held = tuple((p.occ_symbol, p.cost_basis()) for p in pf.open_positions)
    return Figures(
        cash=pf.cash, reserve=pf.reserve, float_amount=pf.float_amount, base=base,
        cap=affordable_cap(cfg, pf, None), drawdown=fs.drawdown_fraction,
        halt_level=fs.halt_level, distance=fs.distance_to_halt,
        losing_day_limit=pf.float_amount * float(cfg.get("consecutive_loss_day_fraction") or 0.0),
        kill_limit=base * float(cfg.get("kill_switch_daily_loss_fraction") or 0.0),
        buying_power=max(pf.float_cash, 0.0), breached=fs.breached,
        realised_float_equity=fs.realised_float_equity, held=held,
        exposure=sum(c for _o, c in held))


def _direction(before: float, after: float) -> str:
    if abs(after - before) < 0.005:
        return ""
    return "  (looser)" if after > before else "  (tighter)"


def render_table(before: Figures, after: Figures | None) -> list[str]:
    """Before/after, or the single column when there is no 'after'."""
    rows = [
        ("cash (the book)", _usd(before.cash), None if after is None else _usd(after.cash), ""),
        ("reserve (banked profit)", _usd(before.reserve),
         None if after is None else _usd(after.reserve), ""),
        ("float (committed)", _usd(before.float_amount),
         None if after is None else _usd(after.float_amount), ""),
        ("trading base (float equity)", _usd(before.base),
         None if after is None else _usd(after.base), ""),
        ("per-trade cap (R2, 4 dp)", f"${before.cap:,.4f}",
         None if after is None else f"${after.cap:,.4f}",
         "" if after is None else _direction(before.cap, after.cap)),
        ("drawdown of the float", f"{before.drawdown:.2%}",
         None if after is None else f"{after.drawdown:.2%}", ""),
        ("drawdown halt level", _usd(before.halt_level),
         None if after is None else _usd(after.halt_level), ""),
        ("distance to the halt", _usd(before.distance),
         None if after is None else _usd(after.distance), ""),
        ("losing-day limit", _usd(before.losing_day_limit),
         None if after is None else _usd(after.losing_day_limit),
         "" if after is None else _direction(before.losing_day_limit, after.losing_day_limit)),
        ("kill-switch daily limit", _usd(before.kill_limit),
         None if after is None else _usd(after.kill_limit),
         "" if after is None else _direction(before.kill_limit, after.kill_limit)),
        ("buying power (R14)", _usd(before.buying_power),
         None if after is None else _usd(after.buying_power), ""),
    ]
    width = max(len(r[0]) for r in rows)
    lines = []
    if after is None:
        for label, b, _a, _d in rows:
            lines.append(f"  {label:<{width}}  {b:>14}")
    else:
        lines.append(f"  {'':<{width}}  {'before':>14}  {'after':>14}")
        for label, b, a, d in rows:
            lines.append(f"  {label:<{width}}  {b:>14}  {a:>14}{d}")
    return lines


def _halts_note(cfg: dict) -> list[str]:
    """Latched approval halts, read from their files. A read; nothing is written."""
    from tbot.config import paper_loss_halts_off
    from tbot.risk.drawdown import CLEAR_COMMAND, DrawdownHalt
    from tbot.risk.drawdown import FILENAME as DRAWDOWN_FILE
    from tbot.risk.losing_streak import CLEAR_COMMAND as STREAK_CLEAR
    from tbot.risk.losing_streak import FILENAME as STREAK_FILE
    from tbot.risk.losing_streak import ConsecutiveLossHalt

    data_dir = Path(cfg["data_dir"])
    out = []
    # PAPER-LOSS-HALTS-OFF (18 Nov 2026): on a paper profile with the switch off the bot IGNORES
    # these files, so "a halt is latched" alone would say the desk is shut when it is not. The files
    # stand and are obeyed again when the switch is true (and always on prod).
    ignored = (" The loss halts are OFF on paper (paper_loss_halts_enabled is false), so the bot "
               "ignores this file and nothing is halted; it is obeyed again when that switch is "
               "true.") if paper_loss_halts_off(cfg) else ""
    try:
        if DrawdownHalt(data_dir / DRAWDOWN_FILE).record().halted:
            out.append(f"A drawdown halt is latched.{ignored} Adding money does not lift it; "
                       f"clear it with `{CLEAR_COMMAND}`.")
        if ConsecutiveLossHalt(data_dir / STREAK_FILE).record().halted:
            out.append(f"A losing-streak halt is latched.{ignored} Adding money does not lift "
                       f"it; clear it with `{STREAK_CLEAR}`.")
    except Exception:                                  # pragma: no cover - guard
        out.append("The halt files could not be read.")
    return out


# --------------------------------------------------------------- the commands
def _status(conn, cfg: dict, at: dt.datetime, emit) -> int:
    from tbot.storage.capital import (
        capital_basis_mismatch,
        format_cents,
        load_capital_events,
        next_session_date,
    )

    enabled = bool(cfg.get("capital_events_enabled", True))
    events = load_capital_events(conn, strict=True)
    pf = _replay(conn, cfg, events if enabled else [], at)
    fig = figures(pf, cfg)
    applied = {c.event_key for c in pf.book.capital}
    emit(f"capital ledger: {'ON' if enabled else 'OFF (capital_events_enabled=false)'}"
         f"; configured capital {_usd(float(cfg['capital']))}; "
         f"{len(events)} event(s) on record, {len(applied)} applied")
    for line in render_table(fig, None):
        emit(line)
    emit(f"  contributed (start + added - taken out): {_usd(pf.contributed)}")
    emit(f"  next session: {next_session_date(at).isoformat()}")
    stale = capital_basis_mismatch(events, float(cfg["capital"]))
    if stale:
        emit("WARNING: the capital setting is not the one the events were recorded "
             "against (" + ", ".join(format_cents(c) for c in stale) +
             "): the whole history is re-based by the difference. Restore it; do "
             "not change `capital` for money added or taken out.")
    if not enabled and any(e.kind == "withdrawal" for e in events):
        emit("WARNING: the ledger is OFF and a withdrawal is on record, so the book "
             "above includes the withdrawn money again.")
    for line in _halts_note(cfg):
        emit(line)
    return 0


def _list(conn, cfg: dict, at: dt.datetime, emit) -> int:
    from tbot.market_calendar import ET
    from tbot.storage.capital import format_cents, load_capital_events, why_invalid

    enabled = bool(cfg.get("capital_events_enabled", True))
    events = load_capital_events(conn, strict=True)
    pf = _replay(conn, cfg, events if enabled else [], at)
    applied = {c.event_key for c in pf.book.capital}
    running = round(float(cfg["capital"]) * 100)
    emit(f"started with {format_cents(running)} (the configured capital)")
    if not events:
        emit("no capital events on record")
        return 0
    for ev in events:
        instant = ev.instant
        try:
            stamp = (instant.astimezone(ET).strftime("%a %d %b %Y %H:%M ET")
                     if instant is not None else f"unreadable stamp {ev.recorded_at!r}")
        except (OverflowError, ValueError, OSError):      # a hand-edited absurd stamp
            stamp = f"unplaceable stamp {ev.recorded_at!r}"
        if ev.event_key in applied:
            state = "applied"
            if ev.kind == "deposit":
                running += ev.amount_cents
            elif ev.kind == "withdrawal":
                running -= ev.amount_cents
        else:
            why = (pf.capital_refusals.get(ev.event_key) or why_invalid(ev)
                   or ("capital events are switched off" if not enabled
                       else "not applied"))
            state = f"NOT applied: {why}"
        sign = {"deposit": "+", "withdrawal": "-", "reserve_release": "~"}.get(ev.kind, "?")
        emit(f"  #{ev.event_id}  {stamp}  {ev.kind:<15} {sign}{format_cents(ev.amount_cents):>12}"
             f"  counts from {ev.effective_date}  contributed {format_cents(running)}"
             f"  [{state}]" + (f"  note: {ev.note}" if ev.note else ""))
    return 0


def _clean_note(note: str | None) -> str | None:
    if note is None:
        return None
    text = " ".join(str(note).split())
    if len(text) > NOTE_MAX:
        raise Refused(f"the note is {len(text)} characters; the limit is {NOTE_MAX}")
    if "@" in text or re.search(r"[0-9]{8,}", text):
        raise Refused("the note looks like an email address or an account number; the "
                      "note is mirrored to a third-party database, so keep it to "
                      "what the money is for")
    return text or None


def _write(conn, cfg: dict, at: dt.datetime, emit, *, verb: str, amount_text: str,
           note: str | None, again: bool, dry_run: bool, from_float: bool,
           allow_large: bool) -> int:
    from tbot.market_calendar import ET
    from tbot.storage.capital import (
        AmountRefused,
        CapitalEvent,
        batch_key,
        event_key,
        format_cents,
        in_regular_session,
        insert_capital_events,
        load_capital_events,
        next_session_date,
        parse_amount,
        table_present,
    )

    try:
        cents = parse_amount(amount_text)
    except AmountRefused as exc:
        raise Refused(str(exc)) from exc
    note = _clean_note(note)
    if in_regular_session(at):
        raise Refused(
            f"refused: it is {at.astimezone(ET).strftime('%H:%M ET')} and the regular "
            f"session is open. Capital changes only between sessions, because the "
            f"kill switch's denominator and R2, R14 and R15 would change part-way "
            f"through the day. Run it after the close (or before the open); the bot "
            f"picks it up on its next cycle.")
    if not table_present(conn):
        raise Refused("refused: this ledger has no capital_event table yet. Restart "
                      "the bot once after the merge; its boot creates the table. "
                      "This command never creates it.")
    eff = next_session_date(at)
    events = load_capital_events(conn, strict=True)
    base_key = batch_key(eff, verb, cents)
    by_batch = {e.batch_key: e for e in events}
    if base_key in by_batch and not again:
        first = by_batch[base_key]
        try:
            when = first.instant.astimezone(ET).strftime("%a %d %b %H:%M ET") if first.instant else "?"
        except (OverflowError, ValueError, OSError):
            when = "an unplaceable time"
        emit(f"already recorded at {when} as event #{first.event_id} ({base_key}); "
             f"nothing written. Pass --again if this is a SECOND, separate one.")
        return 0
    suffix = 0
    if again and base_key in by_batch:
        suffix = 1 + len({b for b in by_batch if b.startswith(f"{base_key}:again-")})
    if not again:
        window_start = at - RECENT_RETRY_WINDOW
        for e in events:
            parts = e.batch_key.split(":")
            if (len(parts) >= 3 and parts[1] == verb and parts[2] == str(cents)
                    and e.instant is not None and e.instant >= window_start
                    and e.batch_key != base_key):
                raise Refused(
                    f"refused: the same {verb} of {format_cents(cents)} was recorded "
                    f"within the last 12 hours ({e.event_key}, counting from "
                    f"{e.effective_date}). If that was a retry that crossed a session "
                    f"boundary, nothing more is needed. If this is another one, pass "
                    f"--again.")
    bk = batch_key(eff, verb, cents, suffix)

    before_pf = _replay(conn, cfg, events, at)
    before = figures(before_pf, cfg)
    capital_cents = round(float(cfg["capital"]) * 100)
    recorded = at.astimezone(dt.UTC).isoformat()

    def row(kind: str, amount: int, index: int) -> CapitalEvent:
        return CapitalEvent(
            event_key=event_key(bk, index), batch_key=bk, kind=kind, amount_cents=amount,
            effective_date=eff.isoformat(), recorded_at=recorded, note=note,
            source="cli", config_capital_cents=capital_cents)

    reserve_avail = _floor_cents(before.reserve)
    rows: list[CapitalEvent] = []
    if verb == "add":
        if cents > _floor_cents(before.float_amount) and not allow_large:
            raise Refused(
                f"refused: {format_cents(cents)} is more than the whole float "
                f"({_usd(before.float_amount)}). If that is what you mean, pass "
                f"--allow-large; a misplaced decimal point (13582 for 135.82) is "
                f"the usual cause.")
        rows = [row("deposit", cents, 0)]
    elif verb == "release":
        if cents > reserve_avail:
            raise Refused(
                f"refused: the reserve is {_usd(before.reserve)}; the most that can "
                f"be released is {format_cents(reserve_avail)}.")
        rows = [row("reserve_release", cents, 0)]
    else:
        release = 0 if from_float else min(cents, reserve_avail)
        if release:
            rows.append(row("reserve_release", release, len(rows)))
        rows.append(row("withdrawal", cents, len(rows)))
        float_cash = before_pf.float_cash
        cash_max = (max(0, _floor_cents(float_cash) + (0 if from_float else reserve_avail))
                    if float_cash >= 0 else 0)
        if cents > cash_max:
            raise Refused(
                f"refused: only money that is neither in an open position nor in the "
                f"reserve can be taken out. The most this would accept is "
                f"{format_cents(cash_max)}"
                f"{' from the float alone' if from_float else ' (reserve first, then the float)'}.")

    after_pf = _replay(conn, cfg, events + rows, at)
    after = figures(after_pf, cfg)
    if verb in ("remove", "remove-float") and after.breached and not before.breached:
        frac = float(cfg.get("drawdown_halt_fraction") or 0.0)
        # breached is `<=`, so one cent short of the exact boundary is the most
        room = (max(0, _floor_cents((before.realised_float_equity - before.halt_level) / frac) - 1)
                if frac > 0 else 0)
        most = room + (0 if from_float else min(cents, reserve_avail))
        from tbot.config import paper_loss_halts_off

        # PAPER-LOSS-HALTS-OFF (18 Nov 2026): on a paper profile with the switch off nothing would
        # arm today; the refusal stays (the halt arms the moment the switch is true, and always on
        # prod), and says which of the two it is.
        armed_by = ("arm the halt by accident -- the drawdown halt is OFF on paper "
                    "(paper_loss_halts_enabled is false), so nothing would arm today, but it arms "
                    "the moment that switch is true and always on prod"
                    if paper_loss_halts_off(cfg) else "arm the halt by accident")
        raise Refused(
            f"refused: taking out {format_cents(cents)} would put realised float equity "
            f"at or below the drawdown halt level ({_usd(after.halt_level)}) and "
            f"{armed_by}. The most this would accept is about "
            f"{format_cents(most)}.")

    label = {"add": "deposit", "remove": "withdrawal (reserve first)",
             "remove-float": "withdrawal (from the float)", "release": "reserve release"}[verb]
    emit(f"{label} of {format_cents(cents)}"
         + (f" ({' + '.join(f'{r.kind} {format_cents(r.amount_cents)}' for r in rows)})"
            if len(rows) > 1 else "")
         + f"; counts from the session of {eff.isoformat()}"
         + (f"; note: {note}" if note else ""))
    for line in render_table(before, after):
        emit(line)
    ceiling_usd = float(cfg.get("max_cost_per_contract") or 0.0)
    if ceiling_usd > 0 and 0.0 < ceiling_usd - after.cap < 0.01:
        emit(f"WARNING: the per-trade cap is ${after.cap:.4f}, within a cent under the "
             f"{_usd(ceiling_usd)} per-contract limit: R2 refuses a {_usd(ceiling_usd)} "
             f"order by ${ceiling_usd - after.cap:.4f} (its test is a strict >). Add or "
             f"release a cent more.")
    if after.float_amount > float(cfg["capital"]):
        emit(f"The friction budget (R7) stays at {float(cfg.get('daily_friction_budget_fraction') or 0):.0%} "
             f"of the configured capital {_usd(float(cfg['capital']))}: tighter than the "
             f"float's share, deliberately.")
    if verb in ("remove", "remove-float") and before.held:
        cap_after = min(after.cap, after.base * float(cfg.get("max_position_fraction") or 0.0))
        # Only what THIS withdrawal pushed over: a position that was already over
        # the old cap was not made so by the money going out.
        over = [f"{occ} holds {_usd(cost)}" for occ, cost in after.held
                if cap_after < cost <= before.cap]
        if over:
            emit(f"Open book: {'; '.join(over)}, over the new per-position cap "
                 f"({_usd(cap_after)}). Positions are not touched; new entries into them "
                 f"are refused until they close.")
        ceiling = float(cfg.get("max_total_exposure_fraction") or 0.0) * after.base
        if ceiling and after.exposure > ceiling:
            emit(f"Open book: {_usd(after.exposure)} is deployed, over the exposure "
                 f"ceiling {_usd(ceiling)} on the new base; new entries wait until it "
                 f"falls.")
    for line in _halts_note(cfg):
        emit(line)
    emit("Do not change the `capital` setting for this: that re-bases the whole history.")
    if dry_run:
        emit("dry run: nothing was written.")
        return 0
    result = insert_capital_events(conn, rows)
    if not result.inserted:
        emit("already recorded: nothing written.")
        return 0
    emit(f"recorded {len(result.inserted)} row(s) ({', '.join(result.inserted)}). The bot "
         f"applies it on its next cycle (about a minute); a restart replays it.")
    return 0


# ---------------------------------------------------------------------- main
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tbot.capital", description=(__doc__ or "").split("\n\n", 1)[0],
        epilog=(__doc__ or ""), formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", help="the ledger file (default: the configured sqlite_path)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="read-only: the split, the caps, the halts")
    sub.add_parser("list", help="read-only: every event, applied or not, with the running amount")
    for name, helptext in (("add", "put money in"),
                           ("remove", "take money out (the reserve first)"),
                           ("release-reserve", "move banked profit back into trading")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("amount", help="dollars, up to two decimals, no sign")
        p.add_argument("--note", help="what it is for; mirrored to a third party: no names, emails or account numbers")
        p.add_argument("--again", action="store_true",
                       help="this is a SECOND, separate command of the same kind and amount on the same day")
        p.add_argument("--dry-run", action="store_true",
                       help="show before and after, write nothing (opens the ledger read-only)")
        if name == "add":
            p.add_argument("--allow-large", action="store_true",
                           help="allow a deposit larger than the whole current float")
        if name == "remove":
            p.add_argument("--from-float", action="store_true",
                           help="take it from the float alone, shrinking the trading size")
    return parser


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None,
         out=None, environ: Mapping[str, str] | None = None) -> int:
    """Run the command. ``now``, ``out`` and ``environ`` are for tests."""
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr, format="%(message)s")
    stream = out if out is not None else sys.stdout

    def emit(line: str = "") -> None:
        print(line, file=stream)

    args = _parser().parse_args(argv)
    at = now or dt.datetime.now(dt.UTC)
    if at.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    read_only = args.command in ("status", "list") or bool(getattr(args, "dry_run", False))
    conn = None
    try:
        cfg = effective_config(environ)
        if args.command not in ("status", "list") and not bool(
                cfg.get("capital_events_enabled", True)):
            raise Refused("refused: capital_events_enabled is false, so the bot ignores "
                          "this table. Switch it on (TBOT_CAPITAL_EVENTS_ENABLED=true) "
                          "and restart first; writing a row now would record money the "
                          "book does not follow.")
        path = Path(args.db or cfg["sqlite_path"])
        if not path.exists():
            raise Refused(f"refused: there is no ledger at {path}. This command never "
                          f"creates one.")
        conn = _open_readonly(path) if read_only else _open_writable(path)
        if args.command == "status":
            return _status(conn, cfg, at, emit)
        if args.command == "list":
            return _list(conn, cfg, at, emit)
        verb = {"add": "add", "release-reserve": "release",
                "remove": "remove-float" if getattr(args, "from_float", False) else "remove"
                }[args.command]
        if not read_only:
            conn.execute("BEGIN IMMEDIATE")
        try:
            code = _write(
                conn, cfg, at, emit, verb=verb, amount_text=args.amount, note=args.note,
                again=args.again, dry_run=args.dry_run,
                from_float=getattr(args, "from_float", False),
                allow_large=getattr(args, "allow_large", False))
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
