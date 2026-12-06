#!/usr/bin/env python
"""The one applier of the daily rule review (W3-REVIEW R3-4): applies ONE proposed shadow step, by its change ID.

    ./.venv/bin/python scripts/apply_shadow_step.py 2026-11-23-signal_desk-signal_desk_macd_cross_floor-1 --dry-run
    ./.venv/bin/python scripts/apply_shadow_step.py 2026-11-23-signal_desk-signal_desk_macd_cross_floor-1

His words (about 19:35 ET, 21 Nov 2026, line 7): "line 7: a": one writer. The daily review proposes and writes the change row BEFORE
anything is applied; this command applies it, **shadow settings only**. The command takes a CHANGE ID and nothing else: there is
no value argument, so the session that runs it (a model: CLAUDE.md section 3, "no number a model emits is ever a measurement")
cannot type a value. The value is recomputed here by `eod_review.next_value` from the value the settings table holds NOW.

**It refuses, with a stated reason and with nothing written, when:** it is market hours (09:20 to five minutes after the day's own
close); the profile is prod or a real-money credential is present (the `watcher_allowed` test); the change is not a `setting` row
still `proposed`; **the row has no approval of his** (DR-LEARN fix round 1: his words, Sun 22 Nov 2026, 23:40:52 ET, "dont make any
changes doreclty tell me what changes you are planning to make once i apoiorve go ahead"; the approval is written only by
`scripts/approve_shadow_steps.py`, from his terminal, with his words; a dry run is refused too); the key is on the deny list,
off the shadow allow-list, a `long_term_*` key, a `*_mode` key or a `*_enabled` key;
the strategy is frozen for promotion (`promotion_freeze.json`, written only by `scripts/review_freeze.py`; a freeze file that cannot be read freezes
every shadow strategy); the settings table cannot be read (no guess); the strategy's mode is not exactly `shadow` in the table AND in the environment
(read fresh: a mode key is live); the table's value is no longer the row's old value (a hand edit in between); the recomputed value
is not the row's value; the move opposes its stated intent (the 18 Nov 14:19 ET wrong-way row).

**Then:** append `planned` to the ledger; run `config_sync --set --dry-run` and refuse on any refusal line or on the note that the
environment overrules the row (the row would change nothing); run `config_sync --set` with the change id in the note; on its
read-back line append `written`. A row written but whose version bump failed is `written` with the failure said. No `written` without
the read-back line: the next review reconciles a stuck `planned` row against the settings cache.

`tbot.storage.config_sync` is reached through a child process only. This file imports no order function and no broker directly
(`tests/test_rule_review_cannot_reach_the_live_desk.py` reads the direct imports). **Said plainly (review note N2):** through
`tbot.learning.tier_promotion` it does load `tbot.engine`, `tbot.broker.base` and the risk modules as shared types; it calls none of them.

**It does not re-check the review's own rules (note N3):** the hand protection ("never reversed"), the ten-session failed-step block and the
pending-step block are decided by the review when it WRITES the row. This applier trusts the row only as far as the checks above: the key
and its owner, the mode read fresh, the value recomputed. A well-formed `setting` row that the review would not have written (a step that
reverses his 44.3, say) is applied. The ledger is the review's record: a row written by hand is a hand change.

Exit codes: 0 applied (or a dry run that would be accepted); 1 the write or its dry run failed; 2 usage, or no such change; 3 refused.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import DEFAULTS, PROD, active_profile, load_config, real_money_venues
from tbot.learning import change_ledger_door as door
from tbot.learning.tier_promotion import STRATEGY_MODE_KEYS
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import promotion_freeze as pf

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3
REPO = Path(__file__).resolve().parents[1]
WROTE = "wrote 1 settings row"
ENV_NOTE = "this environment sets"

RowsReader = Callable[[], "tuple[Mapping[str, Any] | None, str | None]"]
Runner = Callable[[Sequence[str]], "tuple[int, str]"]


def _default_data_dir() -> Path:
    return Path(str(load_config()["data_dir"])).expanduser()


def _default_rows_reader() -> tuple[Mapping[str, Any] | None, str | None]:
    """The settings table's rows as Postgres holds them NOW (never the local cache: a mode key is live)."""
    try:
        from tbot.storage.config_table import ConfigTable
        from tbot.storage.postgres import PostgresMirror, load_dotenv

        load_dotenv()
        data_dir = _default_data_dir()
        table = ConfigTable(mirror=PostgresMirror(queue_path=data_dir / "mirror_queue.db"), cache_path=data_dir / "config_cache.json")
        raw = table._from_postgres()
    except Exception as exc:
        return None, f"the settings table could not be opened ({type(exc).__name__})"
    if raw is None:
        return None, "Postgres did not answer, so the settings table was not read"
    return raw, None


def _default_runner(args: Sequence[str]) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, "-m", "tbot.storage.config_sync", *args], capture_output=True, text=True,
                          timeout=180, check=False, cwd=str(REPO))
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _tail(text: str, n: int = 12) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


def apply(change_id: str, data_dir: Path, *, clock: dt.datetime, env: Mapping[str, str], rows_reader: RowsReader, runner: Runner,
          dry_run: bool) -> int:
    why = er.refusal(clock)
    if why is not None:
        print(f"REFUSED: {why}. Nothing was read or written. Run it after the close.")
        return EXIT_REFUSED
    venues = real_money_venues(env)
    if venues:
        print(f"REFUSED: credentials for {', '.join(venues)} are present: this is a real-money host. Nothing was written.")
        return EXIT_REFUSED
    if active_profile(env) == PROD:
        print("REFUSED: this is a prod profile. Shadow steps are paper-only. Nothing was written.")
        return EXIT_REFUSED
    read = door.read_ledger(data_dir)
    row = read.by_id.get(change_id)
    if row is None:
        print(f"no change {change_id!r} in {door.ledger_path(data_dir)}: nothing was written. The row is written by the review "
              "BEFORE any change; run scripts/daily_rule_review.py first.")
        return EXIT_USAGE
    if row.kind != "setting":
        print(f"REFUSED: {change_id} is a {row.kind!r} row: only a `setting` row proposed by the daily review is applied here "
              "(a `retro`, `hand` or `auto` row records a change someone else made).")
        return EXIT_REFUSED
    if row.state != "proposed":
        print(f"REFUSED: {change_id} is {row.state!r}, not 'proposed': it is already applied, planned or abandoned. Nothing was written.")
        return EXIT_REFUSED
    key, strategy = row.key, row.strategy
    if (er.is_denied(key) or key not in er.shadow_allow_list() or key not in er.LOOSER_SIGN or key.startswith("long_term_")
            or key.endswith(("_mode", "_enabled"))):
        print(f"REFUSED: {key!r} is a setting this applier may not move (deny list, off the shadow allow-list, a long_term_*, "
              "*_mode or *_enabled key). Nothing was written.")
        return EXIT_REFUSED
    owner = er.shadow_key_owner(key)
    if owner is None or owner != strategy:
        print(f"REFUSED: {key!r} belongs to {owner!r}, but the ledger row names {strategy!r}: the strategy is a fact about the key, "
              "never a label on a row (a ledger row is a text file). Nothing was written.")
        return EXIT_REFUSED
    mode_key = STRATEGY_MODE_KEYS.get(strategy)
    if mode_key is None or strategy == "long_term" or strategy not in er.SHADOW_STRATEGIES:
        print(f"REFUSED: {strategy!r} is not a shadow strategy. Nothing was written.")
        return EXIT_REFUSED
    frozen = pf.read_freeze(data_dir).reason_for(strategy)
    if frozen is not None:
        print(f"REFUSED: {strategy} is not stepped: {frozen}. A change proposed before the freeze is not applied either (DR-LEARN, 22 Nov "
              "2026: a strategy that is frozen for promotion keeps one parameter version). `scripts/review_freeze.py unfreeze` is his "
              "decision. Nothing was written.")
        return EXIT_REFUSED
    approval = ledger.approval_of(row)
    if approval is None:
        print(f"REFUSED: {change_id} is proposed and NOT approved. The daily review only proposes; nothing is applied before he approves "
              "the day's list (his words, Sun 22 Nov 2026, 23:40:52 ET: \"dont make any changes doreclty tell me what changes you are "
              "planning to make once i apoiorve go ahead\"). He approves it in his own terminal: `scripts/approve_shadow_steps.py "
              "<change id> ... --words \"<his words>\"`. Nothing was written.")
        return EXIT_REFUSED
    rows, complaint = rows_reader()
    if rows is None:
        print(f"REFUSED: {complaint or 'the settings table was not read'}. The mode of {strategy} cannot be known, so nothing was "
              "written (a mode key is read live; no guess).")
        return EXIT_REFUSED
    cfg = load_config(dict(env))
    seen_modes = [rows.get(mode_key, DEFAULTS.get(mode_key)), cfg.get(mode_key)]
    if not all(type(m) is str and m == "shadow" for m in seen_modes):
        print(f"REFUSED: {mode_key} is not shadow ({seen_modes!r}): {strategy} is a paper strategy and needs the operator's word. "
              "Nothing was written.")
        return EXIT_REFUSED
    current = rows.get(key, DEFAULTS.get(key))
    if isinstance(current, bool) or not isinstance(current, int | float) or isinstance(row.old, bool) or current != row.old:
        print(f"REFUSED: {key} is {current!r} in the settings table, not the {row.old!r} the row was proposed from: it changed since "
              "(a hand edit, or shadow auto-promotion). Run the review again. Nothing was written.")
        return EXIT_REFUSED
    if row.intent not in ("looser", "tighter"):
        print(f"REFUSED: intent {row.intent!r} is not looser or tighter. Nothing was written.")
        return EXIT_REFUSED
    expected = er.next_value(key, current, row.intent)
    if expected is None or expected != row.new:
        print(f"REFUSED: the row's value {row.new!r} does not match the one step {row.intent} of {current!r} that "
              f"eod_review.next_value gives ({expected!r}). The value is recomputed here, never taken from the ledger. Nothing was written.")
        return EXIT_REFUSED
    sign = er.LOOSER_SIGN[key]
    if (expected - current) * sign * (1 if row.intent == "looser" else -1) <= 0:
        print(f"REFUSED: the move of {key} opposes its stated intent {row.intent!r} (LOOSER_SIGN {sign:+d}). Nothing was written.")
        return EXIT_REFUSED

    pair = f"{key}={json.dumps(expected)}"
    note = f"daily rule review {change_id}: {row.reason}"[:400]
    args = ["--set", pair, "--note", note]
    if dry_run:
        rc, out = runner([*args, "--dry-run"])
        print(_tail(out))
        print(f"dry run for {change_id}: {'accepted' if rc == 0 else 'REFUSED'}; nothing was written and the ledger was not touched.")
        return EXIT_OK if rc == 0 else EXIT_FAILED
    ledger.append_event(data_dir, change_id, "planned", clock, {"pair": pair, "approved_at": approval.at.isoformat(),
                                                                "approved_words": approval.detail.get("words")})
    rc, out = runner([*args, "--dry-run"])
    refused = rc != 0 or "  ! " in out or ENV_NOTE in out
    if refused:
        print(_tail(out))
        why = "the environment overrules the row" if ENV_NOTE in out else "config_sync refused it"
        ledger.append_event(data_dir, change_id, "abandoned", clock, {"why": why, "output": _tail(out)})
        print(f"{change_id}: {why}. Nothing was written. The row is abandoned.")
        return EXIT_FAILED
    rc, out = runner(args)
    print(_tail(out))
    if WROTE in out:
        detail: dict[str, Any] = {"pair": pair, "output": _tail(out)}
        if rc != 0:
            detail["note"] = "config_sync exited non-zero AFTER the row was written (the parameter version bump failed): the row IS written"
        ledger.append_event(data_dir, change_id, "written", clock, detail)
        print(f"{change_id}: written ({pair}). It takes effect at the next start of the bot; the next review checks it.")
        return EXIT_OK if rc == 0 else EXIT_FAILED
    print(f"{change_id}: the write did not report a read-back, so the row stays 'planned'; the next review reconciles it against "
          "the settings cache. Nothing is assumed.")
    return EXIT_FAILED


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None, env: Mapping[str, str] | None = None,
         rows_reader: RowsReader | None = None, runner: Runner | None = None) -> int:
    import os

    parser = argparse.ArgumentParser(description="Apply ONE proposed shadow step by its change id (no value argument).")
    parser.add_argument("change_id", help="the ledger change id the daily review wrote")
    parser.add_argument("--data-dir", default=None, help="the bot's data folder (default: the configured one)")
    parser.add_argument("--dry-run", action="store_true", help="run config_sync's dry run only; touch nothing")
    args = parser.parse_args(argv)
    clock = now or dt.datetime.now(ET)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else _default_data_dir()
    return apply(args.change_id, data_dir, clock=clock, env=os.environ if env is None else env,
                 rows_reader=rows_reader or _default_rows_reader, runner=runner or _default_runner, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
