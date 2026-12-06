#!/usr/bin/env python
"""X19's runner: the two evening review scripts, run on a frozen copy of the live data, for every session of the removal's window.

Built in G0 of the removal (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, row X19). It lives under ``tests/`` and not under ``scripts/``,
because ``scripts/`` files count as roots in the dead-code gate. It is a script that each group runs and READS, not a pytest test: it
never runs on the rollback tree.

What it does
------------
1. Copies the frozen data folder (default ``~/tbot-wt/p05-review-data``, made once in G0 from the live data folder: the ledger through
   SQLite's backup command, the option book and the bar files of 18 Nov to 2 Dec 2026, the settings cache and a copy of the bot's log)
   into a NEW scratch folder. The frozen copy is never written: the daily review appends ``change_ledger.jsonl`` inside its data folder.
2. For every session from Thu 19 Nov to Wed 2 Dec 2026, in date order, calls ``main(argv, now=<that session's close + 90 minutes>)`` of
   ``scripts/eod_review.py`` and then of ``scripts/daily_rule_review.py`` (from the tree named by ``--root``) with ``--data-dir``,
   ``--log`` and ONE fresh ``--out-dir`` each (the running tables read the earlier day files and reports).
3. Writes what each call printed and its exit code under ``<out>/console/``.

``--tail-from <reference-run-dir>`` is the "old day files read by new code" run (X19 4b): it seeds the fresh out folders with the
REFERENCE run's day files and reports of every session before the last one (and its change ledger as it stood before that session), and runs
the last session (Wed 2 Dec) only.

The reference is this runner on an export of ``34d2eecf``; ``tests/removal_review_gate/reference/`` holds its outputs, and
``compare_reviews.py`` compares a group's run with it.

Usage (from a colon-free export, outside 09:05 to 16:05 ET on a trading day; one process, ``nice -n 19``)::

    nice -n 19 python tests/removal_review_gate/run_reviews.py --root <export> --out <new empty folder>
    nice -n 19 python tests/removal_review_gate/run_reviews.py --root <export> --out <new empty folder> --tail-from <reference dir>/full
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import io
import json
import shutil
import sys
from pathlib import Path

FROZEN = Path.home() / "tbot-wt" / "p05-review-data"
FIRST_DAY = dt.date(2026, 11, 19)
LAST_DAY = dt.date(2026, 12, 2)
AFTER_CLOSE = dt.timedelta(minutes=90)
EOD_SUBDIR = "eod"
RULES_SUBDIR = "rules-daily"
CONSOLE_SUBDIR = "console"


def sessions(first: dt.date = FIRST_DAY, last: dt.date = LAST_DAY) -> list[dt.date]:
    """Every trading day from ``first`` to ``last``, from the exchange calendar (Thu 26 Nov is closed and is not in the list)."""
    from tbot.market_calendar import is_trading_day

    out, day = [], first
    while day <= last:
        if is_trading_day(day):
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _script(root: Path, name: str):
    spec = importlib.util.spec_from_file_location(f"removal_gate_{name}", root / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(label: str, main, argv: list[str], now: dt.datetime, console: Path) -> int:
    """Run one ``main`` and keep what it printed. A script that raises is a finding of its own: it is written to the console file."""
    buf = io.StringIO()
    code: object
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = main(argv, now=now)
        except SystemExit as exc:
            code = f"SystemExit {exc.code}"
        except Exception as exc:  # the compare reads this line
            code = f"RAISED {type(exc).__name__}: {exc}"
    console.write_text(f"exit: {code}\n{buf.getvalue()}", encoding="utf-8")
    return 0 if code == 0 else 1


def run(root: Path, out: Path, *, frozen: Path = FROZEN, tail_from: Path | None = None) -> dict[str, int]:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"refusing: {out} is not empty (every run writes into a fresh folder)")
    if not (frozen / "tbot.sqlite3").is_file():
        raise SystemExit(f"refusing: no frozen data copy at {frozen}")
    sys.path.insert(0, str(root / "src"))
    from tbot.market_calendar import ET, session_for

    days = sessions()
    run_days = days
    scratch = out.parent / f"{out.name}-scratch-data"
    if scratch.exists():
        raise SystemExit(f"refusing: {scratch} exists")
    shutil.copytree(frozen, scratch, copy_function=shutil.copyfile, ignore=shutil.ignore_patterns("MANIFEST.sha256"))
    for path in [scratch, *scratch.rglob("*")]:             # the frozen copy is read-only; the scratch copy must be writable
        path.chmod(path.stat().st_mode | 0o700)
    eod_out, rules_out, console = out / EOD_SUBDIR, out / RULES_SUBDIR, out / CONSOLE_SUBDIR
    for folder in (eod_out, rules_out, console):
        folder.mkdir(parents=True, exist_ok=True)
    if tail_from is not None:
        run_days = days[-1:]
        for day in days[:-1]:
            for src_dir, dst_dir in ((tail_from / EOD_SUBDIR, eod_out), (tail_from / RULES_SUBDIR, rules_out)):
                for item in sorted(src_dir.glob(f"{day.isoformat()}*")):
                    if item.is_file():
                        shutil.copyfile(item, dst_dir / item.name)
        # the daily review appends its dated changes to <data dir>/change_ledger.jsonl: the tail run starts from the reference run's
        # ledger as it stood before the last session (events stamped from the last session's own day on are dropped)
        ref_ledger = tail_from / "change_ledger.jsonl"          # every run leaves the ledger it ended with beside its day files
        if ref_ledger.is_file():
            cut = f"{days[-1].isoformat()}T05:00:00"
            kept = []
            for line in ref_ledger.read_text(encoding="utf-8").splitlines():
                try:
                    stamp = str(json.loads(line).get("at") or "")
                except ValueError:
                    stamp = ""
                if not stamp or stamp < cut:
                    kept.append(line)
            (scratch / "change_ledger.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")
        side = tail_from / EOD_SUBDIR / "take-profit-shadow"
        if side.is_dir():
            (eod_out / "take-profit-shadow").mkdir(exist_ok=True)
            for item in sorted(side.glob("*.json")):
                if item.stem < days[-1].isoformat():
                    shutil.copyfile(item, eod_out / "take-profit-shadow" / item.name)
    log = scratch / "logs" / "tbot.err.log"
    eod = _script(root, "eod_review")
    drr = _script(root, "daily_rule_review")
    codes: dict[str, int] = {}
    for day in run_days:
        now = session_for(day).close.astimezone(ET) + AFTER_CLOSE
        tag = day.isoformat()
        common = ["--date", tag, "--data-dir", str(scratch), "--log", str(log)]
        codes[f"{tag} eod_review"] = _call("eod", eod.main, [*common, "--out-dir", str(eod_out)], now, console / f"{tag}-eod_review.txt")
        codes[f"{tag} daily_rule_review"] = _call("drr", drr.main, [*common, "--out-dir", str(rules_out)], now,
                                                  console / f"{tag}-daily_rule_review.txt")
        print(f"{tag}: eod_review {'ok' if not codes[f'{tag} eod_review'] else 'NOT ok'}, "
              f"daily_rule_review {'ok' if not codes[f'{tag} daily_rule_review'] else 'NOT ok'}", flush=True)
    ledger = scratch / "change_ledger.jsonl"
    if ledger.is_file():
        shutil.copyfile(ledger, out / "change_ledger.jsonl")
    return codes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", required=True, help="the export (or checkout) whose scripts and src are run")
    parser.add_argument("--out", required=True, help="a NEW folder; the runner writes <out>/eod, <out>/rules-daily and <out>/console")
    parser.add_argument("--frozen", default=str(FROZEN), help="the frozen data copy (read only)")
    parser.add_argument("--tail-from", default=None, help="a reference run folder: seed it and run the last session only (X19 4b)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if ":" in str(root):
        raise SystemExit("refusing a path with a colon")
    codes = run(root, Path(args.out).resolve(), frozen=Path(args.frozen), tail_from=Path(args.tail_from) if args.tail_from else None)
    bad = [k for k, v in codes.items() if v]
    print(f"{len(codes)} call(s), {len(bad)} with a non-zero exit" + (f": {', '.join(bad)}" if bad else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
