#!/usr/bin/env python
"""The rule loop's command line (LEARNING-LOOP T1.2, 17 Nov 2026).

A rule is one JSON file. This tool makes a template, checks a file, registers it, and says
what is registered. It runs no replay and trades nothing; it writes only under the rules root
(default ``~/.trading-bot/rules/``).

    python scripts/rule_loop.py new my_idea          # a template in inbox/my_idea.json
    python scripts/rule_loop.py validate FILE        # what registering FILE would do; writes nothing
    python scripts/rule_loop.py register FILE        # validate, freeze the config, register
    python scripts/rule_loop.py status               # what is registered, the caps, the trial count

``try`` and ``approve`` are later tasks and do not exist yet.

**The operator's own rule is registered by him, at a terminal.** ``register`` of a file with
``origin: operator`` refuses to run unless a terminal is attached, and then asks him to type
the rule id (plan P22: agents never run ``register`` for his rule). ``validate`` is open to
everyone. This slows an agent that runs commands; it does not lock one out, because code can
call ``store.register(..., operator_confirmed=True)``. A refused attempt is kept in the log.

**What is frozen** into a rule is the configuration the bot runs: the built-in defaults, the
``TBOT_*`` values of the bot's environment, the cached settings rows. The environment comes
from ``--launchagent-env FILE`` (a JSON object of ``TBOT_*`` names to text, copied from the
bot's LaunchAgent; no secret belongs in it and none is kept) or, without it, from this
process's own ``TBOT_*`` variables. ``--env-file FILE`` adds the ``NAME=value`` lines of a file
under those (the process's own values win, as ``load_dotenv`` has it); no ``.env`` is ever
looked for by itself. Credentials for a real-money venue anywhere in that environment refuse
the freeze: the bot would run as prod. A missing settings cache is an error: freezing without it
would freeze the wrong configuration.

Exit codes: 0 done; 1 refused (or the registry is damaged); 2 an error, such as an unreadable
input.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.market_calendar import ET
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.frozen import (
    FrozenConfig,
    FrozenConfigError,
    build_frozen,
    parse_env_file,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path.home() / ".trading-bot"
DEFAULT_DEAD_FAMILIES = ROOT / "docs" / "audit" / "research" / "dead-families.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rule_loop.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--rules-root", default=str(store.default_rules_root()),
                        help="where rules are kept (default: %(default)s)")
    parser.add_argument("--trials-json", default=str(DATA_DIR / "trials.json"),
                        help="the bot's trial registry, read only (default: %(default)s)")
    parser.add_argument("--config-cache", default=str(DATA_DIR / "config_cache.json"),
                        help="the bot's cached settings rows, read only (default: %(default)s)")
    parser.add_argument("--launchagent-env", default=None, metavar="FILE",
                        help="JSON object of the bot's TBOT_* values; default: this process's")
    parser.add_argument("--env-file", default=None, metavar="FILE",
                        help="an environment file (NAME=value lines) whose TBOT_* values are "
                             "frozen; the process's own variables win over it. No default: "
                             "no .env is ever looked for")
    parser.add_argument("--dead-families", default=str(DEFAULT_DEAD_FAMILIES),
                        help="the research ledger's dead-family list (default: %(default)s)")
    parser.add_argument("--ledger-ideas", default=None, metavar="FILE",
                        help="ledger ideas not yet counted, one per line")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new", help="write a template into the inbox").add_argument("name")
    commands.add_parser("validate", help="check a rule file; writes nothing").add_argument("file")
    commands.add_parser("register", help="validate, freeze and register a rule file"
                        ).add_argument("file")
    commands.add_parser("status", help="what is registered, the caps and the trial count")
    return parser


def _ledger_ideas(path: str | None) -> list[str]:
    if path is None:
        return []
    ideas = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            ideas.append(text)
    return ideas


def _environment(path: str | None, env_file: str | None,
                 env: Mapping[str, str] | None) -> Mapping[str, str]:
    """The environment to freeze: a JSON file of the bot's own values or this process's, with
    an ``--env-file`` under it (the process's values win, as ``load_dotenv`` has it)."""
    if path is None:
        base: Mapping[str, str] = os.environ if env is None else env
    else:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except RecursionError as exc:
            raise FrozenConfigError(f"{path} is nested too deeply to read") from exc
        if not isinstance(data, dict):
            raise FrozenConfigError(f"{path} must hold a JSON object of TBOT_* names to text")
        base = data
    if env_file is None:
        return base
    return {**parse_env_file(env_file), **base}


def _freeze(args: argparse.Namespace, env: Mapping[str, str] | None,
            now: dt.datetime) -> FrozenConfig:
    return build_frozen(_environment(args.launchagent_env, args.env_file, env),
                        args.config_cache, now=now)


def _say(out: TextIO, *lines: str) -> None:
    for line in lines:
        print(line, file=out)


def _show_check(out: TextIO, checked: intake.Checked, args: argparse.Namespace,
                ideas: list[str], dead: vocab.DeadFamilies) -> None:
    rule = checked.rule
    if rule is not None:
        _say(out, f"rule     {rule.rule_id} version {rule.version}, origin {rule.origin}, "
                  f"wants {rule.status_wanted}",
             f"hash     {rule.rule_hash}")
        for note in rule.notes:
            _say(out, f"note     {note}")
        if not dead.loaded:
            _say(out, "note     register will refuse until the dead-family list is loaded")
    if checked.would_register and rule is not None:
        count = store.trial_count(args.rules_root, args.trials_json, ideas)
        after = count.total + (1 if rule.status_wanted != "control" else 0)
        _say(out, f"WOULD REGISTER (the trial count would become {after})")
    else:
        _say(out, f"REFUSED: {checked.refusal.reason}")


def _confirm_operator_rule(out: TextIO, args: argparse.Namespace, isatty: Callable[[], bool],
                           ask: Callable[[str], str]) -> tuple[bool, bool]:
    """``(go ahead, operator confirmed)``. The operator's rule is registered by him at a
    terminal, never by an agent. The question slows an agent that runs this command; it does
    not lock one out (``store.register`` says the same): its value is that the confirmation
    is made here, in one place, and a refusal is kept in the log."""
    raw = intake.read_rule_file(args.file)
    if not isinstance(raw, dict) or raw.get("origin") != "operator":
        return True, False
    rule_id = str(raw.get("rule_id"))
    if not isatty():
        _say(out, f"REFUSED: {rule_id} is the operator's rule, so the operator registers it "
                  "himself, at a terminal. Run this command from a terminal.")
        return False, False
    answer = ask(f"Register the operator's rule {rule_id}? Type its rule id to confirm: ")
    if answer.strip() != rule_id:
        _say(out, "REFUSED: not confirmed; nothing was registered")
        return False, False
    return True, True


def _status(out: TextIO, args: argparse.Namespace, ideas: list[str]) -> int:
    result = store.status(args.rules_root, trials_json=args.trials_json, ledger_ideas=ideas)
    inbox = len(intake.inbox_files(args.rules_root))
    _say(out, f"rules root   {result.root}",
         f"candidate {result.candidates}/{result.max_candidates}, "
         f"observed {result.observed}/{result.max_observed}, controls {result.controls}")
    if result.trial_count is not None:
        c = result.trial_count
        _say(out, f"trial count {c.total}: trials.json {c.trials_json_rows} + loop "
                  f"{c.loop_trials} + ledger ideas {c.ledger_ideas}")
    _say(out, f"inbox {inbox} file(s)")
    if not result.rules:
        _say(out, "no rules registered")
    for item in result.rules:
        r = item.rule
        _say(out, f"  {r.rule_id} v{r.version}  {r.status_wanted:9s} {r.origin:8s} "
                  f"{r.rule_hash[:12]}")
    for name in result.counted_without_rule:
        _say(out, f"counted, never registered (a crash before its file was written; the count "
                  f"keeps it, registering the same rule again clears it): {name}")
    for line in result.stale:
        _say(out, f"STALE    {line}")
    for name in result.orphans:
        _say(out, f"orphan file (no log line; register the same rule again to adopt it): {name}")
    for problem in result.problems:
        _say(out, f"PROBLEM: {problem}")
    return 1 if result.problems else 0


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None,
         now: dt.datetime | None = None, isatty: Callable[[], bool] | None = None,
         ask: Callable[[str], str] | None = None, out: TextIO | None = None) -> int:
    """Run one command. The keyword arguments are for tests; a person supplies none."""
    args = build_parser().parse_args(argv)
    out = sys.stdout if out is None else out
    now = dt.datetime.now(ET) if now is None else now
    isatty = sys.stdin.isatty if isatty is None else isatty
    ask = input if ask is None else ask
    try:
        ideas = _ledger_ideas(args.ledger_ideas)
        if args.command == "new":
            name = args.name
            path = store.save_inbox(args.rules_root, name,
                                    sc.render_file(sc.template(name)))
            _say(out, f"wrote {path}", "edit it, then: validate it, then: register it")
            return 0
        if args.command == "status":
            return _status(out, args, ideas)

        dead = vocab.load_dead_families(args.dead_families)
        frozen = _freeze(args, env, now)
        if args.command == "validate":
            checked = intake.check_file(
                args.file, root=args.rules_root, frozen=frozen, dead_families=dead,
                trials_json=args.trials_json, ledger_ideas=ideas)
            _show_check(out, checked, args, ideas, dead)
            return 0 if checked.would_register else 1

        go_ahead, confirmed = _confirm_operator_rule(out, args, isatty, ask)
        if not go_ahead:
            return 1
        done = intake.submit_file(
            args.file, root=args.rules_root, frozen=frozen, dead_families=dead,
            trials_json=args.trials_json, now=now, ledger_ideas=ideas,
            operator_confirmed=confirmed)
        if isinstance(done, sc.Refusal):
            _say(out, f"REFUSED: {done.reason}")
            return 1
        _say(out, f"REGISTERED {done.rule_id} version {done.version}",
             f"hash     {done.rule_hash}", f"file     {done.path}",
             f"trial count {done.trial_count}" + ("" if done.counted else " (a control)"))
        return 0
    except (FileExistsError, ValueError, FrozenConfigError, store.TrialCountError,
            OSError) as exc:
        _say(out, f"error: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
