#!/usr/bin/env python
"""The rule loop's command line (LEARNING-LOOP T1.2, 17 Nov 2026).

A rule is one JSON file. This tool makes a template, checks a file, registers it, says what is
registered, and replays one session of recorded data for a rule. It trades nothing; it writes
only under the rules root (default ``~/.trading-bot/rules/``) and, for ``replay``, under --out.

    python scripts/rule_loop.py new my_idea          # a template in inbox/my_idea.json
    python scripts/rule_loop.py validate FILE        # what registering FILE would do; writes nothing
    python scripts/rule_loop.py register FILE        # validate, freeze the config, register
    python scripts/rule_loop.py status               # what is registered, the caps, the trial count
    python scripts/rule_loop.py replay --session 2026-11-16 --rule long_term@one_a_day
                                                     # one session of the recorded book, replayed

``parity`` asks the interpreter, at each real ``long_term`` entry in the ledger, what it would have
bought, and prints the table (labelled a wiring check, not evidence).

``replay`` reads the recorded book and bars (never writes them) and writes only under ``--out``
(default ``~/.trading-bot/rule_loop/replay/``): the result, the carried lots, and the state
after each session. It refuses to run from 05:45 to 06:15 Eastern, replays sessions in date
order, and says which live gates it did not replay (``tbot.shadow_learning.rules.interpret``).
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
    replay = commands.add_parser(
        "replay", help="replay one session of the recorded book for rules, read only on the "
                       "live data; writes only under --out")
    replay.add_argument("--session", required=True, metavar="YYYY-MM-DD",
                        help="the trading session to replay")
    replay.add_argument("--rule", action="append", default=[], metavar="RULE_ID",
                        help="a registered rule (its newest version); repeat for several")
    replay.add_argument("--file", action="append", default=[], metavar="FILE",
                        help="a rule file, validated against the frozen config first; repeat "
                             "for several")
    replay.add_argument("--out", default=str(DATA_DIR / "rule_loop" / "replay"),
                        help="where the result and the carried lots are written "
                             "(default: %(default)s)")
    replay.add_argument("--book-root", default=str(DATA_DIR / "parquet"),
                        help="the recorded option book, read only (default: %(default)s)")
    replay.add_argument("--data-dir", default=str(DATA_DIR),
                        help="the bot's data folder, whose bars/ is read only "
                             "(default: %(default)s)")
    replay.add_argument("--float", type=float, default=5000.0, dest="float_dollars",
                        help="the virtual float of each rule's book (default: %(default)s, the "
                             "float since the 19 Oct 2026 deposit)")
    replay.add_argument("--allow-gap", action="store_true",
                        help="the sessions between the last replayed one and this are known to "
                             "have no recorded book")
    replay.add_argument("--rerun", action="store_true",
                        help="replay a session again from the state saved before it; the same "
                             "rows, though the input record differs if the files were rewritten "
                             "in between")
    parity = commands.add_parser(
        "parity", help="decision parity: would the interpreter buy what the bot bought? "
                       "(reads the ledger and the book read only; prints or writes a report)")
    parity.add_argument("--ledger", default=str(DATA_DIR / "tbot.sqlite3"),
                        help="the bot's ledger, opened read only (default: %(default)s)")
    parity.add_argument("--rule-file", default=str(ROOT / "rules" / "seed" / "long_term@base.json"),
                        help="the rule to ask (default: %(default)s)")
    parity.add_argument("--report", default=None, metavar="FILE",
                        help="write the table here; without it, print it")
    parity.add_argument("--book-root", default=str(DATA_DIR / "parquet"),
                        help="the recorded option book, read only (default: %(default)s)")
    parity.add_argument("--data-dir", default=str(DATA_DIR),
                        help="the bot's data folder, whose bars/ is read only "
                             "(default: %(default)s)")
    parity.add_argument("--float", type=float, default=5000.0, dest="float_dollars",
                        help="the virtual float (default: %(default)s)")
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


def _replay(out: TextIO, args: argparse.Namespace, env: Mapping[str, str] | None,
            now: dt.datetime) -> int:
    """Replay one session for the rules asked. Reads the book and bars, writes under --out."""
    # imported here: the replay engine is heavy and the other commands do not need it
    from tbot.shadow_learning.rules import interpret
    from tbot.shadow_learning.rules.research import inputs, replay, runner

    session = dt.date.fromisoformat(args.session)
    if not args.rule and not args.file:
        _say(out, "error: name a rule with --rule RULE_ID or --file FILE")
        return 2
    rules: list[sc.Rule] = []
    if args.rule:
        registered = store.registered_rules(args.rules_root)
        for rule_id in args.rule:
            found = [r.rule for r in registered if r.rule.rule_id == rule_id]
            if not found:
                _say(out, f"REFUSED: {rule_id} is not registered under {args.rules_root}")
                return 1
            rules.append(max(found, key=lambda rule: rule.version))
    if args.file:
        frozen = _freeze(args, env, now)
        for path in args.file:
            raw = intake.read_rule_file(path)
            checked = raw if isinstance(raw, sc.Refusal) else sc.validate_rule(raw, frozen=frozen)
            if isinstance(checked, sc.Refusal):
                _say(out, f"REFUSED: {path}: {checked.reason}")
                return 1
            rules.append(checked)
    plans = []
    for rule in rules:
        try:
            plans.append(interpret.plan_for(rule, float_dollars=args.float_dollars))
        except interpret.NotReplayable as exc:
            _say(out, f"NOT REPLAYABLE: {rule.rule_id}: {exc}")
            return 1
    try:
        done = runner.run_replay(
            session=session, plans=plans, book_root=args.book_root, data_dir=args.data_dir,
            out_dir=args.out, now=now, params=replay.ReplayParams(float_dollars=args.float_dollars),
            allow_gap=args.allow_gap, rerun=args.rerun)
    except (runner.RunRefused, inputs.FrozenInputError, replay.StateError) as exc:
        _say(out, f"REFUSED: {exc}")
        return 1
    result = done.result
    if not done.state_json_written:
        _say(out, "NOTE: a later session was already replayed, so state.json was left as it was "
                  f"(sessions after this one: {', '.join(done.later_sessions) or 'none found'}; "
                  "their results were made from the earlier run of this session and are not "
                  "remade)")
    _say(out, f"session {result.session}: {'JUDGED' if result.judged else 'DEGRADED'}, tier "
              f"coverage {result.coverage:.0%}, input {result.input['digest'][:12]}"
              + (" [NOT POINT-IN-TIME]" if result.input.get("not_point_in_time") else ""))
    for reason in result.degraded_reasons:
        _say(out, f"  degraded: {reason}")
    for note in result.rules_not_applied:
        _say(out, f"  {note}")
    for key, rs in sorted(result.rules.items()):
        net = "not judged" if rs.session_net is None else f"{rs.session_net:+.2f}"
        _say(out, f"{key}: lots opened {len(rs.lots_opened)}, closed {len(rs.lots_closed)}, "
                  f"open {len(rs.lots_open_at_end)}, not counted {len(rs.lots_not_counted)}, "
                  f"session net {net}" + (" [NOT POINT-IN-TIME]" if rs.not_point_in_time else ""))
        if rs.point_in_time_note:
            _say(out, f"  {rs.point_in_time_note}")
        for reason in rs.degraded_reasons:
            _say(out, f"  not judged: {reason}")
        if rs.reason_for_no_trade:
            _say(out, f"  no trade: {rs.reason_for_no_trade}")
        for label in rs.not_as_live:
            _say(out, f"  {label}")
    _say(out, f"wrote {done.result_path}")
    return 0


def _parity(out: TextIO, args: argparse.Namespace, env: Mapping[str, str] | None,
            now: dt.datetime) -> int:
    """The decision-parity table. Read only on the ledger, the book and the bars."""
    from tbot.shadow_learning.rules import interpret
    from tbot.shadow_learning.rules.research import parity

    frozen = _freeze(args, env, now)
    raw = intake.read_rule_file(args.rule_file)
    rule = raw if isinstance(raw, sc.Refusal) else sc.validate_rule(raw, frozen=frozen)
    if isinstance(rule, sc.Refusal):
        _say(out, f"REFUSED: {args.rule_file}: {rule.reason}")
        return 1
    try:
        plan = interpret.plan_for(rule, float_dollars=args.float_dollars)
    except interpret.NotReplayable as exc:
        _say(out, f"NOT REPLAYABLE: {rule.rule_id}: {exc}")
        return 1
    rows = parity.check_decision_parity(ledger_path=args.ledger, book_root=args.book_root,
                                        data_dir=args.data_dir, plan=plan)
    text = parity.render(rows, plan=plan, ledger_path=args.ledger, book_root=args.book_root)
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        _say(out, f"wrote {target}",
             f"{len(rows)} entries; same direction {sum(1 for r in rows if r.same_direction)}, "
             f"same contract {sum(1 for r in rows if r.same_contract)}")
    else:
        _say(out, text)
    return 0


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
        if args.command == "replay":
            return _replay(out, args, env, now)
        if args.command == "parity":
            return _parity(out, args, env, now)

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
