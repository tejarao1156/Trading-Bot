#!/usr/bin/env python
"""The Jev view sidecar: asks, records, grades, writes the board. Changes no order.

    python scripts/llm_shadow.py --serve     # the loop (what a launchd job runs)
    python scripts/llm_shadow.py --once      # one pass, prints one line
    python scripts/llm_shadow.py --report    # the record, read-only; writes nothing

``--serve`` is a separate process from the bot and holds the only live gate and the
only model key. The key is read from the repo's own ``.env`` under
``OPENROUTER_SHADOW_KEY`` (merged into this process's environment below via
``load_dotenv``, the same helper every other entry point in this repository
already uses -- operator's own instruction, 8 Nov 2026: "All the key values
should be from .env"; see ``shadow.load_key``'s own docstring for the exact
words). It never uses the bot's own key (``OPENROUTER_SHADOW_KEY`` equal to
``OPENROUTER_API_KEY`` is always refused) and never prints the value it read.

It exits non-zero when it returns without being asked to (SIGTERM or SIGINT): a
clean exit nobody asked for is a failure that looks like success, and launchd
restarts a non-zero one.

Exit codes: 0 asked to stop, or a one-shot finished; 70 returned unasked; 75 could
not start (another sidecar holds the lock, or the files could not be opened).
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.llm.budget import LlmSettings
from tbot.llm.jev_store import read_report
from tbot.llm.shadow import STORE_FILENAME, Shadow, configure_sidecar_logging, load_key
from tbot.storage.postgres import load_dotenv

EXIT_UNASKED = 70
EXIT_NOT_STARTED = 75


def build_shadow() -> Shadow:
    """The sidecar for THIS host's configuration.

    ``load_dotenv()`` below (the repo's own standard helper, called by every
    other entry point already) merges the repo's ``.env`` into this
    process's own environment; ``load_key`` then reads ``OPENROUTER_
    SHADOW_KEY`` straight from there -- see its own docstring for the
    operator's instruction and the one check that still applies regardless.
    """
    load_dotenv()
    cfg = load_config()
    data_dir = Path(str(cfg["data_dir"])).expanduser()
    key, problem = load_key()
    return Shadow(
        data_dir=data_dir, ledger_path=Path(str(cfg["sqlite_path"])).expanduser(),
        settings_fn=lambda: LlmSettings.from_config(load_config()),
        key=key, key_problem=problem,
        refire_gap_min=float(cfg.get("drive_refire_min_gap_min", 30.0)))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--serve", action="store_true", help="run until told to stop")
    mode.add_argument("--once", action="store_true", help="run one pass and print it")
    mode.add_argument("--report", action="store_true", help="print the record; writes nothing")
    args = parser.parse_args(argv)

    # CONSOLE-RELIABILITY (13 Nov 2026): hoisted ahead of the `--report` branch, which
    # returns early and does its own separate `load_config()` call -- every mode gets
    # the same logging setup, not just `--serve`/`--once`. Off by default
    # (`log_rotation_dir` defaults to "" in `tbot.config`), same safe posture as the
    # main bot's own `configure_logging`.
    load_dotenv()
    log_rotation_dir = load_config().get("log_rotation_dir") or None
    configure_sidecar_logging(
        log_path=Path(log_rotation_dir) / "llm_sidecar.out.log" if log_rotation_dir else None)

    if args.report:
        cfg = load_config()
        path = Path(str(cfg["data_dir"])).expanduser() / STORE_FILENAME
        print(json.dumps(read_report(path), indent=1, sort_keys=True))
        return 0

    shadow = build_shadow()
    problem = shadow.start()
    if problem:
        print(f"llm sidecar not started: {problem}", file=sys.stderr)
        return EXIT_NOT_STARTED
    stop = threading.Event()
    try:
        if args.once:
            report = shadow.run_pass()
            print(f"{report.state} asked={report.asked} answered={report.answered} "
                  f"missed={report.missed} deferred={report.deferred} graded={report.graded}"
                  + (f" reason={report.reason}" if report.reason else ""))
            return 0
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        shadow.serve(stop)
    finally:
        shadow.close()
    return 0 if stop.is_set() else EXIT_UNASKED


if __name__ == "__main__":
    raise SystemExit(main())
