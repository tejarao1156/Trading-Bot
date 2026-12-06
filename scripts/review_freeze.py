#!/usr/bin/env python
"""Freeze a shadow strategy for promotion, or unfreeze it (DR-LEARN, 22 Nov 2026). The ONE writer of the freeze file.

    ./.venv/bin/python scripts/review_freeze.py status
    ./.venv/bin/python scripts/review_freeze.py freeze macd_rsi --words "his words"            # dry run: says what it would write
    ./.venv/bin/python scripts/review_freeze.py freeze macd_rsi --words "his words" --apply     # writes <data_dir>/rules-daily/promotion_freeze.json
    ./.venv/bin/python scripts/review_freeze.py unfreeze macd_rsi --words "his words" --apply

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:13:07 "1. we asked to ignore 5 min check right we went on with
7 to 8 per min. and yes" (the yes: while daily tuning runs, a shadow strategy cannot be promoted, so its rules are frozen first, then it is
promoted); 14:27:47 "advice on all" (the sixth question: a freeze only by this command, with his words; the review shows every evening how
close each strategy is to the promotion bar and never freezes by itself).

**Why a freeze.** Promotion needs 30 trades over 5 days with a win rate of 80% and an average of zero or better, on the window since the
strategy's latest `strategy_parameter_version`. Every step of the daily review that sets a tunable key bumps that version, so a strategy
stepped each evening can never show 30 trades over 5 days on one version. A frozen strategy gets no step from the review
(`scripts/daily_rule_review.py`) and none from the applier (`scripts/apply_shadow_step.py`).

**What it writes.** ONLY `<data_dir>/rules-daily/promotion_freeze.json` (atomic). Nothing in the ledger, no settings row, no change-ledger
row, no promotion. **What it refuses, with nothing written:** `long_term` and any strategy that is not a shadow strategy; a strategy whose mode
is `act` (it is a paper strategy: its settings need his word); a strategy with a step written but not live (the boot would bump the version
after the freeze); a freeze file that exists and cannot be read (fix it by hand, it would be overwritten blind); a prod profile or a
real-money credential; an empty `--words`. A dry run (the default) prints what it would write, and the promotion progress.

**What a freeze does not stop** (said plainly): a hand `config_sync --set` of a tunable key, and shadow auto-promotion (`shadow_auto_promotion_enabled`,
default true on paper) after 5 independent trades; either bumps the parameter version and the review then says FREEZE BROKEN. The review lists
`shadow_auto_promotion_enabled` false for his one-row yes while any strategy is frozen; it never writes it.

Exit codes: 0 done (or a dry run that would be accepted, or `status`); 2 usage; 3 refused.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import PROD, active_profile, load_config, real_money_venues
from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import promotion_freeze as pf

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 3
IN_FLIGHT = ("planned", "written")


def _default_data_dir() -> Path:
    return Path(str(load_config()["data_dir"])).expanduser()


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _progress(data_dir: Path, strategy: str, clock: dt.datetime):
    """``(snapshot, why_not)``: the strategy's promotion progress from the ledger opened read-only."""
    ledger_db = data_dir / "tbot.sqlite3"
    if not ledger_db.is_file():
        return None, f"no ledger at {ledger_db}"
    try:
        from tbot.learning.tier_promotion import compute_eligibility

        conn = er.open_readonly(ledger_db)
        try:
            return compute_eligibility(conn, strategy, now=clock), None
        finally:
            conn.close()
    except Exception as exc:
        return None, f"the promotion progress could not be read ({type(exc).__name__})"


def _line(snap) -> str:
    win = "no win rate yet" if snap.win_rate is None else f"win rate {snap.win_rate:.0%} against 80%"
    avg = "no average yet" if snap.avg_pnl_dollars is None else f"average {snap.avg_pnl_dollars:+.2f} against 0"
    started = "no window yet" if snap.window_started_at is None else f"since {snap.window_started_at.astimezone(ET):%d %b %H:%M} ET"
    return f"version {snap.parameter_version} ({started}): {snap.trades} trades of 30, {snap.trading_days} days of 5, {win}, {avg}"


def run(action: str, strategy: str | None, words: str, *, apply: bool, data_dir: Path, clock: dt.datetime, env: Mapping[str, str]) -> int:
    freeze = pf.read_freeze(data_dir)
    path = pf.freeze_path(data_dir)
    if action == "status":
        if freeze.unreadable is not None:
            print(f"The freeze file {path} exists and cannot be read ({freeze.unreadable}): the review steps NO shadow strategy until it "
                  "is fixed or removed.")
        elif not freeze.entries:
            print(f"Nothing is frozen ({path}).")
        for entry in freeze.entries.values():
            print(f"{entry.strategy}: frozen since {entry.frozen_at} at version {entry.version_at_freeze}; his words: {entry.words!r}")
        for name in er.SHADOW_STRATEGIES:
            snap, why = _progress(data_dir, name, clock)
            print(f"  {name}: " + (_line(snap) if snap is not None else why))
        return EXIT_OK
    if real_money_venues(env):
        print("REFUSED: real-money credentials are present: this is a real-money host. Nothing was written.")
        return EXIT_REFUSED
    if active_profile(env) == PROD:
        print("REFUSED: this is a prod profile. Nothing was written.")
        return EXIT_REFUSED
    if strategy is None or not words.strip():
        print("usage: review_freeze.py freeze|unfreeze <strategy> --words \"his words\" [--apply]. His words are required: a freeze is his "
              "decision, never the session's.")
        return EXIT_USAGE
    if strategy not in er.SHADOW_STRATEGIES:
        print(f"REFUSED: {strategy!r} is not a shadow strategy ({', '.join(er.SHADOW_STRATEGIES)}). `long_term` is a paper strategy: "
              "its promotion and its settings need his word and this command never touches it. Nothing was written.")
        return EXIT_REFUSED
    if freeze.unreadable is not None:
        print(f"REFUSED: the freeze file {path} exists and cannot be read ({freeze.unreadable}). Fix or remove it by hand: this command "
              "would overwrite what it cannot read. Nothing was written.")
        return EXIT_REFUSED
    settings, note = er.load_effective_settings(data_dir)
    if action == "freeze":
        if settings.get(f"{strategy}_mode") != "shadow":
            print(f"REFUSED: {strategy}_mode is {settings.get(f'{strategy}_mode')!r}, not 'shadow' ({note}): a paper strategy's settings "
                  "need his word and the review never steps it anyway. Nothing was written.")
            return EXIT_REFUSED
        if strategy in freeze.entries:
            print(f"REFUSED: {strategy} is already frozen. Nothing was written.")
            return EXIT_REFUSED
        in_flight = [r for r in door.read_ledger(data_dir).rows
                     if r.strategy == strategy and r.kind == "setting" and r.state in IN_FLIGHT]
        if in_flight:
            ids = ", ".join(r.change_id for r in in_flight)
            print(f"REFUSED: a step of {strategy} ({ids}) is written but not live: the boot that reads it would bump the parameter version "
                  "after the freeze. Wait for it, or abandon it, then freeze. Nothing was written.")
            return EXIT_REFUSED
    elif strategy not in freeze.entries:
        print(f"REFUSED: {strategy} is not frozen. Nothing was written.")
        return EXIT_REFUSED
    snap, why = _progress(data_dir, strategy, clock)
    version = snap.parameter_version if snap is not None else None
    started = None if snap is None or snap.window_started_at is None else snap.window_started_at.astimezone(ET).isoformat()
    print(f"{strategy} promotion progress: " + (_line(snap) if snap is not None else str(why)))
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema": pf.SCHEMA, "frozen": {}}
    frozen = dict(data.get("frozen") or {})
    history = list(data.get("history") or [])
    now = clock.astimezone(ET).isoformat()
    if action == "freeze":
        frozen[strategy] = {"frozen_at": now, "version_at_freeze": version, "version_started_at": started, "words": words.strip(),
                            "by": "operator"}
        history.append({"event": "freeze", "strategy": strategy, "at": now, "version": version, "words": words.strip()})
        what = f"freeze {strategy} at version {version}: the review will compute its evidence and apply no step"
    else:
        frozen.pop(strategy, None)
        history.append({"event": "unfreeze", "strategy": strategy, "at": now, "version": version, "words": words.strip()})
        what = f"unfreeze {strategy}: the review may step it again, and every step restarts its promotion clock"
    text = json.dumps({"schema": pf.SCHEMA, "frozen": frozen, "history": history}, indent=1, sort_keys=True) + "\n"
    if not apply:
        print(f"dry run: would {what}; would write {path}. Nothing was written. Add --apply to write it.")
        if action == "freeze":
            print("Reminder: shadow auto-promotion can still write a tuned value and restart the clock while it is on; the review lists "
                  "`shadow_auto_promotion_enabled` false for your one-row yes.")
        return EXIT_OK
    _write_atomic(path, text)
    print(f"done: {what}. Written: {path}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze or unfreeze a shadow strategy for promotion (writes only the freeze file).")
    parser.add_argument("action", choices=("freeze", "unfreeze", "status"))
    parser.add_argument("strategy", nargs="?", help="opening_drive, macd_rsi or signal_desk")
    parser.add_argument("--words", default="", help="his words, quoted: required to freeze or unfreeze")
    parser.add_argument("--apply", action="store_true", help="write the file (the default is a dry run)")
    parser.add_argument("--data-dir", default=None, help="the bot's data folder (default: the configured one)")
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else _default_data_dir()
    return run(args.action, args.strategy, args.words, apply=args.apply, data_dir=data_dir, clock=now or dt.datetime.now(ET),
               env=os.environ if env is None else env)


if __name__ == "__main__":
    raise SystemExit(main())
