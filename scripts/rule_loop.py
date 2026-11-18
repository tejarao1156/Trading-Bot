#!/usr/bin/env python
"""The rule loop's command line (LEARNING-LOOP T1.2, 17 Nov 2026).

A rule is one JSON file. This tool makes a template, checks a file, registers it, says what is
registered, and replays one session of recorded data for a rule. It trades nothing; it writes
only under the rules root (default ``~/.trading-bot/rules/``), for ``replay`` under --out and, for
``nightly``, ``approve`` and ``canary``, the loop's own database and folder (--out-dir).

    python scripts/rule_loop.py new my_idea          # a template in inbox/my_idea.json
    python scripts/rule_loop.py validate FILE        # what registering FILE would do; writes nothing
    python scripts/rule_loop.py register FILE        # validate, freeze the config, register
    python scripts/rule_loop.py status               # what is registered, the caps, the trial count
    python scripts/rule_loop.py replay --session 2026-11-16 --rule long_term@one_a_day
                                                     # one session of the recorded book, replayed
    python scripts/rule_loop.py nightly              # the nightly loop: replay, stage gates, report
    python scripts/rule_loop.py approve RULE --words "..."   # the operator approves an S6 pass
    python scripts/rule_loop.py canary               # the S6 canary (about an hour); S6 needs it
    python scripts/rule_loop.py preregister          # DRY RUN of the pre-registration (T2.3)
    python scripts/rule_loop.py preregister --write --root DIR
                                                     # record it, append-only, under DIR
    python scripts/rule_loop.py prereg-verify --root DIR   # re-check and redraw the registered lists
    python scripts/rule_loop.py purchase-check --purpose "list C block 1" --list C --session DATE
                                                     [--record --root DIR]

``parity`` asks the interpreter, at each real ``long_term`` entry in the ledger, what it would have
bought, and prints the table (labelled a wiring check, not evidence).

``replay`` reads the recorded book and bars (never writes them) and writes only under ``--out``
(default ``~/.trading-bot/rule_loop/replay/``): the result, the carried lots, and the state
after each session. It refuses to run from 05:45 to 06:15 Eastern, replays sessions in date
order, and says which live gates it did not replay (``tbot.shadow_learning.rules.interpret``).
``try`` is a later task and does not exist yet.

``nightly`` (LEARNING-LOOP T3.1, T3.4) replays every active registered rule and control on each
completed session not yet replayed, in date order, and writes ``<out-dir>/rule_loop.sqlite3``,
``<out-dir>/rule_loop/`` (the report, ``latest.json`` and the carried state) and the registry's
``retired`` lines. It starts only from 16:20 to 05:30 Eastern, never from 05:45 to 06:15, stops
between steps at 09:00 or when free swap is under 1 GB, and does nothing unless the switch
``rule_loop_enabled`` is on (a missing switch is off). It reads the live ledger only through a
backup copy. Its carried state is kept in ``<out-dir>/rule_loop/nightly_state/``, apart from the
``replay`` command's folder (``rule_loop/replay/``), so a hand replay never moves the nightly's
state. It is started by its own LaunchAgent (docs/ops/README.md), which the operator installs.
Before the replay it runs the monthly learn-from-mistakes step (T3.3: below its floors it writes only
the word ``insufficient`` to ``<out-dir>/rule_loop/learner_state.json``; a finding is a new rule
version, origin ``learner``, registered as observed) and the report carries the tier drift check
(T3.8: the own book against the local bought-data cache, ``--bought-cache``, read only, nothing is
bought). ``approve`` is the operator's: it sets ``approved = 1`` on an existing S6 promotion row and stores
his words verbatim. No agent runs it.

``preregister`` (LEARNING-LOOP T2.3) hashes the registered rule versions, the tests and error rates and
the session lists (A and B: single sessions of April 2023 - August 2026; C: three blocks of 10
consecutive sessions, and ``C-singles``, 30 single stratified sessions, the other variant of list C;
``R1`` and ``R4``, the sessions of rows 1 and 4 of the purchase order; all stratified by year and by
prior-20-session volatility, held and studied sessions left out) into one SHA-256. It is a DRY RUN: it
reads the registry, the cached tape and the exchange calendar and prints what it would hash, and the
drift of the newest registered record from the code. It writes only with ``--write`` AND an explicit
``--root``, ``--studied`` and ``--row4-sessions`` (an empty file is allowed for each: it says nothing
was studied, row 4 buys nothing), and then only appends a line under ``<root>/preregistration/`` and
keeps the frame rows in a hashed file: a second registration never rewrites the first, and a changed
list, test, draw, purchase order or rule after the first purchase row is refused. The line hash it
prints is to be committed to git before the first purchase row. ``prereg-verify`` re-checks the record
and draws its lists again from the stored frame rows. ``purchase-check`` is the guard any purchase path
calls before it spends: it refuses unless a pre-registration written before the purchase exists, a
registered list (``--list``) and its sessions (``--session``) are named, and no session is repeated;
``--record`` also writes the purchase row, stamped by the guard's own clock (``--at`` cannot be used
with it). Neither command buys, calls the vendor or writes under ``~/.trading-bot`` by itself:
``--root`` has no default for a write.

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
from typing import Any, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.market_calendar import ET
from tbot.shadow_learning.rules import intake, stats, store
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


def default_loop_root() -> Path:
    """The loop's own folder, ``~/.trading-bot/rule_loop``. Read by default, never written by default."""
    return DATA_DIR / "rule_loop"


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
    nightly = commands.add_parser(
        "nightly", help="the nightly loop: replay new sessions, apply the stage gates, write the "
                        "report (refuses outside 16:20-05:30 Eastern; off unless "
                        "rule_loop_enabled is on)")
    nightly.add_argument("--data-dir", default=str(DATA_DIR),
                         help="the bot's data folder, whose bars/ is read only "
                              "(default: %(default)s)")
    nightly.add_argument("--out-dir", default=None,
                         help="where rule_loop.sqlite3, rule_loop/ and rules/'s retired lines are "
                              "written (default: --data-dir)")
    nightly.add_argument("--book-root", default=None,
                         help="the recorded option book, read only (default: <data-dir>/parquet)")
    nightly.add_argument("--ledger", default=None,
                         help="the bot's ledger, read only through a backup copy "
                              "(default: <data-dir>/tbot.sqlite3)")
    nightly.add_argument("--bot-lock", default=None,
                         help="the bot's lock file, whose modified time is its last start (a "
                              "session is final only after a restart that follows its close; "
                              "default: tbot.lock in the folder of the bot's sqlite_path, "
                              "TBOT_SQLITE_PATH from the bot's environment, else <data-dir>)")
    nightly.add_argument("--bought-cache", default=None,
                         help="the local bought-data cache the tier drift check reads, read only "
                              "and never bought into (default: <data-dir>/databento_cache)")
    nightly.add_argument("--float", type=float, default=5000.0, dest="float_dollars",
                         help="the virtual float of each rule's book (default: %(default)s)")
    nightly.add_argument("--swap-floor-mb", type=float, default=1024.0,
                         help="stop when free swap is under this (P23; default: %(default)s)")
    nightly.add_argument("--budget-minutes", type=float, default=45.0,
                         help="stop between steps after this long (default: %(default)s)")
    nightly.add_argument("--max-sessions", type=int, default=None,
                         help="replay at most this many pending sessions in this run")
    nightly.add_argument("--rerun", default=None, metavar="YYYY-MM-DD",
                         help="run the newest replayed session again from the state it started "
                              "from (the same input writes the same rows)")
    approve = commands.add_parser(
        "approve", help="the operator approves an S6 pass: sets approved = 1 on its promotion "
                        "row and stores his words verbatim (refuses without a pass)")
    approve.add_argument("rule_id")
    approve.add_argument("--words", required=True, help="the operator's words, stored verbatim")
    approve.add_argument("--version", type=int, default=None,
                         help="the rule version, when several have a promotion row")
    approve.add_argument("--out-dir", default=str(DATA_DIR),
                         help="where rule_loop.sqlite3 is (default: %(default)s)")
    canary = commands.add_parser(
        "canary", help="run the S6 canary (10,000 null series per shape; about an hour at full "
                       "size) and record the verdict: S6 is not available until it passes")
    canary.add_argument("--out-dir", default=str(DATA_DIR),
                        help="where rule_loop.sqlite3 is (default: %(default)s)")
    canary.add_argument("--series", type=int, default=stats.CANARY_SERIES,
                        help="null series per shape (default: %(default)s; fewer never passes)")
    canary.add_argument("--seed", type=int, default=20261117,
                        help="the registered seed (default: %(default)s)")
    canary.add_argument("--reason", default=None,
                        help="why another seed than the registered one (without it another seed "
                             "is refused; the run is kept and never decides)")
    canary.add_argument("--resamples", type=int, default=stats.S6_RESAMPLES,
                        help="bootstrap resamples of each decision (default: %(default)s, the "
                             "registered level; fewer never passes)")
    pre = commands.add_parser(
        "preregister", help="the pre-registration of rules, tests, error rates and session lists "
                            "(T2.3): a DRY RUN unless --write and --root are both given")
    pre.add_argument("--root", default=None, metavar="DIR",
                     help="the loop's own folder; the record is <DIR>/preregistration/. Read for "
                          "the dry run (default: ~/.trading-bot/rule_loop); required for --write")
    pre.add_argument("--write", action="store_true",
                     help="append the record under --root (never rewrites an earlier line)")
    pre.add_argument("--tape-cache", default=str(DATA_DIR / "databento_cache"),
                     help="the cache holding the ohlcv-1m tape, read only (default: %(default)s)")
    pre.add_argument("--data-dir", default=str(DATA_DIR),
                     help="the bot's data folder, whose bars/ names the recorded sessions, read "
                          "only (default: %(default)s)")
    pre.add_argument("--studied", default=None, metavar="FILE",
                     help="sessions an earlier study used, one 'YYYY-MM-DD [reason]' per line; "
                          "without it no session is left out as studied, and the output says so")
    pre.add_argument("--row4-sessions", default=None, metavar="FILE",
                     help="the sessions row 4 (the drift check and degraded days) may buy, one "
                          "'YYYY-MM-DD [text]' per line; an empty file means row 4 buys nothing "
                          "under this registration. Required for --write")
    pre.add_argument("--list-size", type=int, default=80,
                     help="sessions in each of lists A and B (default: %(default)s)")
    verify = commands.add_parser(
        "prereg-verify", help="re-check the pre-registration record and draw its lists again from "
                              "the stored frame rows (read only)")
    verify.add_argument("--root", default=None, metavar="DIR",
                        help="the loop's own folder (default: ~/.trading-bot/rule_loop)")
    check = commands.add_parser(
        "purchase-check", help="the guard a purchase path calls: refuse unless a "
                               "pre-registration written before the purchase exists")
    check.add_argument("--root", default=None, metavar="DIR",
                       help="the loop's own folder (default: ~/.trading-bot/rule_loop; required "
                            "for --record)")
    check.add_argument("--purpose", required=True, help="what the purchase is for, stated")
    check.add_argument("--list", dest="list_name", default=None,
                       choices=("A", "B", "C", "C-singles", "R1", "R4"),
                       help="the registered list the sessions are bought for (required; C is the "
                            "blocks, R1 row 1, R4 row 4)")
    check.add_argument("--session", action="append", default=[], metavar="YYYY-MM-DD",
                       help="a session to buy (with --list: it must be on that list); repeat")
    check.add_argument("--at", default=None, metavar="ISO",
                       help="read-only: ask whether a purchase at this time (with a timezone "
                            "offset) would pass (default: now); refused with --record")
    check.add_argument("--record", action="store_true",
                       help="also write the purchase row, stamped by the guard's own clock (the "
                            "first one locks the lists)")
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


def _nightly(out: TextIO, args: argparse.Namespace, env: Mapping[str, str] | None,
             now: dt.datetime, clock: Callable[[], dt.datetime] | None,
             swap_free_mb: Callable[[], float | None] | None) -> int:
    """The nightly loop (T3.1, T3.4). Prints what it did; the exit code is 0 done or off, 1
    refused or stopped early, 2 failed."""
    from tbot.shadow_learning.rules.research import nightly

    data_dir = Path(args.data_dir)
    out_dir = Path(args.out_dir) if args.out_dir else data_dir
    rerun = None if args.rerun is None else dt.date.fromisoformat(args.rerun)
    cfg = nightly.NightlyConfig(
        out_dir=out_dir, data_dir=data_dir,
        book_root=Path(args.book_root) if args.book_root else data_dir / "parquet",
        rules_root=Path(args.rules_root), trials_json=Path(args.trials_json),
        config_cache=Path(args.config_cache), env=_environment(args.launchagent_env,
                                                               args.env_file, env),
        ledger_path=Path(args.ledger) if args.ledger else data_dir / "tbot.sqlite3",
        bot_lock=Path(args.bot_lock) if args.bot_lock else None,
        float_dollars=args.float_dollars, swap_floor_mb=args.swap_floor_mb,
        budget_minutes=args.budget_minutes, max_sessions=args.max_sessions, rerun_session=rerun,
        dead_families_path=Path(args.dead_families),
        bought_cache=Path(args.bought_cache) if args.bought_cache else data_dir / "databento_cache")
    kwargs: dict[str, Any] = {}
    if swap_free_mb is not None:
        kwargs["swap_free_mb"] = swap_free_mb
    done = nightly.run_nightly(cfg, now=now, clock=clock, **kwargs)
    _say(out, *done.lines)
    return done.exit_code


def _approve(out: TextIO, args: argparse.Namespace, now: dt.datetime,
             isatty: Callable[[], bool], ask: Callable[[str], str]) -> int:
    """The operator's approval of an S6 pass. It needs his terminal and the rule id typed by him: an
    approval unlocks a paper setting, so it is never one command an agent can run. Never run by an
    agent."""
    from tbot.shadow_learning.rules.research import loop_db

    if not isatty():
        _say(out, "REFUSED: approve is the operator's: it needs his terminal. Run this command "
                  "from a terminal; he types the rule id to confirm")
        return 1
    path = loop_db.db_path(args.out_dir)
    if not path.exists():
        _say(out, f"REFUSED: no loop database at {path}: nothing has passed S6")
        return 1

    def confirm(pending: Any) -> bool:
        answer = ask(f"Approve {pending.rule_id} version {pending.version}: set "
                     f"{pending.paper_setting_key} = {pending.paper_setting_value!r}? "
                     "Type its rule id to confirm: ")
        return answer.strip() == pending.rule_id

    conn = loop_db.open_db(args.out_dir)
    try:
        done = loop_db.approve_promotion(conn, args.rule_id, args.words, now=now,
                                         version=args.version, confirm=confirm)
    except loop_db.ApprovalRefused as exc:
        _say(out, f"REFUSED: {exc}")
        return 1
    finally:
        conn.close()
    _say(out, f"APPROVED {done.rule_id} version {done.version}: "
              f"{done.paper_setting_key} = {done.paper_setting_value!r} (S6 passed "
              f"{done.s6_passed_at}, run {done.run_id})",
         "his words are stored verbatim; the loop writes no setting, and the Apply gate reads "
         "this row")
    return 0


def _canary(out: TextIO, args: argparse.Namespace, now: dt.datetime) -> int:
    """Run the S6 canary and keep its verdict. Slow at full size."""
    from tbot.shadow_learning.rules.research import loop_db, stage_engine

    if args.seed != stage_engine.REGISTERED_CANARY_SEED and not (args.reason or "").strip():
        _say(out, f"REFUSED: another seed needs --reason: the registered seed is "
                  f"{stage_engine.REGISTERED_CANARY_SEED}, and only the first complete run at it "
                  "decides; a run at another seed is kept and never decides")
        return 1
    result = stats.canary(series_per_shape=args.series, seed=args.seed,
                          resamples=args.resamples)
    conn = loop_db.open_db(args.out_dir)
    try:
        standing = stage_engine.record_canary(conn, result, now=now, seed=args.seed,
                                              resamples=args.resamples, reason=args.reason)
    finally:
        conn.close()
    _say(out, f"canary: this run {'passed' if result.passed else 'did NOT pass'} "
              f"(false passes {result.false_passes}, allowance {result.allowance} in "
              f"{result.series_per_shape} series a shape); the standing verdict is "
              f"{'PASSED' if standing else 'NOT passed'} (the first complete run at the "
              f"registered seed decides)",
         *[f"  not complete: {why}" for why in result.incomplete_reasons])
    return 0 if standing else 1


def _wrapped(out: TextIO, days: Sequence[str]) -> None:
    for i in range(0, len(days), 10):
        _say(out, f"          {' '.join(days[i:i + 10])}")


GIT_NOTE = ("NOTE      commit this line hash to git, outside the loop's folder, before the first "
            "purchase row: the record proves order, and nothing else protects its newest line")


def _show_registration(out: TextIO, args: argparse.Namespace, content: Mapping[str, Any]) -> None:
    from tbot.shadow_learning.rules.research import prereg

    frame = content["frame"]
    excluded = ", ".join(f"{why} ({n})" for why, n in frame["excluded"].items()) or "none"
    source = frame["source"] or {}
    _say(out, f"frame     {frame['sessions']} sessions, {frame['eligible']} eligible "
              f"({frame['first']} to {frame['last']}); left out: {excluded}",
         f"tape      {len(source.get('tape_files', []))} file(s), {source.get('closes_read', 0)} "
         f"session closes read; {frame['tape_use']}",
         f"          studied list: {Path(args.studied).name if args.studied else 'none given'}; "
         f"row 4 list: {Path(args.row4_sessions).name if args.row4_sessions else 'none given'}",
         f"          quartile cuts of the prior-{frame['rv_window']}-session volatility: "
         + ", ".join(f"{cut:.4f}" for cut in frame["quartile_cuts"]))
    notes = {"C": f" in {len(content['lists']['C']['blocks'])} blocks of "
                  f"{content['draw']['c_block_sessions']}",
             "C-singles": " (the other variant of list C, single stratified sessions)",
             "R1": " (row 1, the recent block)", "R4": " (row 4)"}
    for name in prereg.LIST_NAMES:
        days = [d.isoformat() for d in prereg.list_sessions(content, name)]
        _say(out, f"list {name}   {len(days)} sessions{notes.get(name, '')}:")
        _wrapped(out, days)
    for entry in content["rules"]:
        _say(out, f"rule      {entry['rule_id']} v{entry['version']} ({entry['rule_type']}) "
                  f"hash {entry['hash'][:12]}",
             f"          lists A and B: {entry['evidence']['lists_a_b']}",
             f"          list C: {entry['evidence']['list_c']}")
        if entry["evidence"].get("list_c_unit"):
            _say(out, f"          hold unit: {entry['evidence']['list_c_unit']}")
    if not content["rules"]:
        _say(out, "rules     none registered under the rules root")


def _preregister(out: TextIO, args: argparse.Namespace, now: dt.datetime) -> int:
    """Hash the registration; write it only with --write and the explicit --root, --studied and
    --row4-sessions."""
    from tbot.shadow_learning.rules.research import prereg, prereg_frame, prereg_store

    if args.write:
        if not args.root:
            _say(out, "REFUSED: --write needs --root DIR: the record is never written to a "
                      "default place")
            return 1
        if not args.studied:
            _say(out, "REFUSED: --write needs --studied FILE: an empty file says no session was "
                      "studied, and no option says nobody asked")
            return 1
        if not args.row4_sessions:
            _say(out, "REFUSED: --write needs --row4-sessions FILE: its sessions are the only "
                      "ones row 4 may buy under this registration; an empty file says none")
            return 1
    read_root = Path(args.root) if args.root else default_loop_root()
    try:
        entries = prereg.rule_entries(store.registered_rules(args.rules_root))
    except store.RegistryDamaged as exc:
        _say(out, f"REFUSED: the rules registry is damaged: {exc}")
        return 1
    try:
        earlier = prereg_store.read_registrations(read_root)
        first = prereg_store.first_purchase(read_root)
    except prereg_store.PreregistrationDamaged as exc:
        _say(out, f"REFUSED: the pre-registration record is damaged: {exc}")
        return 1
    registered = (frozenset().union(*(prereg.list_members(earlier[-1].content, name,
                                                          include_reserve=True)
                                      for name in ("A", "B", "C", "C-singles")))
                  if earlier else frozenset())
    try:
        frame, source = prereg_frame.load_frame(args.tape_cache, args.data_dir, args.studied,
                                                registered=registered)
        row4 = (prereg_frame.read_date_list(args.row4_sessions, "the row 4 list")
                if args.row4_sessions else [])
    except prereg_frame.FrameError as exc:
        _say(out, f"error: {exc}")
        return 2
    try:
        content = prereg.build_content(frame, entries, list_size=args.list_size, source=source,
                                       recent=prereg_frame.recent_block_sessions(), drift=row4)
    except prereg.DrawError as exc:
        _say(out, f"REFUSED: the lists cannot be drawn: {exc}")
        return 1
    _say(out, f"pre-registration {prereg.TASK}", f"sha256    {prereg.content_sha256(content)}",
         f"lists     sha256 {prereg.lists_sha256(content)}",
         f"tests     sha256 {prereg.tests_sha256(content)}")
    _show_registration(out, args, content)
    try:
        plan = prereg_store.plan(read_root, content)
    except prereg_store.PreregistrationDamaged as exc:
        _say(out, f"REFUSED: the pre-registration record is damaged: {exc}")
        return 1
    _say(out, f"record    {len(earlier)} earlier registration(s) under {read_root}"
              + (f", the newest sha256 {earlier[-1].content_sha256}" if earlier else ""),
         "          first purchase row: none yet, so a changed list is still a correction"
         if first is None else
         f"          first purchase row: {first.at.isoformat()} (row {first.seq}: "
         f"{first.purpose}), so the lists, the tests, the draw and every registered rule are locked")
    if earlier:        # the REGISTERED tests against the code as it is now, not the record just built
        _say(out, *[f"DRIFT     registration {earlier[-1].seq}: {line}"
                    for line in prereg.drift_from_code(earlier[-1].content)])
    if plan.kind == "refused":
        _say(out, f"REFUSED: {plan.reason}")
        return 1
    if not args.write:
        _say(out, f"{plan.reason}", "DRY RUN: nothing was written. To record it: --write --root "
                                    "DIR --studied FILE --row4-sessions FILE")
        return 0
    try:
        done = prereg_store.register(read_root, content, now=now,
                                     frame_rows=prereg.frame_rows(frame))
    except prereg_store.PreregistrationError as exc:
        _say(out, f"REFUSED: {exc}")
        return 1
    if not done.appended:
        _say(out, f"identical to registration {done.registration.seq}: nothing was written")
        return 0
    folder = read_root / prereg_store.DIRECTORY
    _say(out, f"REGISTERED seq {done.registration.seq} at "
              f"{done.registration.registered_at.isoformat()}",
         f"sha256    {done.registration.content_sha256}",
         f"line sha256 {done.registration.line_sha256}",
         f"file      {folder / prereg_store.REGISTRATIONS}",
         f"frame file  {folder / prereg_store.frame_file_name(content['frame']['digest'])}",
         GIT_NOTE)
    return 0


def _prereg_verify(out: TextIO, args: argparse.Namespace) -> int:
    """Re-check the record and draw its lists again from the stored frame rows. Read only."""
    from tbot.shadow_learning.rules.research import prereg_store

    read_root = Path(args.root) if args.root else default_loop_root()
    try:
        result = prereg_store.verify(read_root)
    except prereg_store.PreregistrationDamaged as exc:
        _say(out, f"REFUSED: the pre-registration record is damaged: {exc}")
        return 1
    if result.problems:
        _say(out, *[f"PROBLEM: {line}" for line in result.problems])
    else:
        _say(out, f"VERIFIED {result.registrations} registration(s): the chains hold, each frame "
                  "file hashes to its digest and the lists draw again from it as registered")
    _say(out, *[f"DRIFT     {line}" for line in result.drift])
    return 1 if result.problems else 0


def _purchase_check(out: TextIO, args: argparse.Namespace, now: dt.datetime) -> int:
    """The purchase guard from the command line. Read only unless --record (and --root)."""
    from tbot.shadow_learning.rules.research import prereg_store

    if args.record and not args.root:
        _say(out, "REFUSED: --record needs --root DIR: a purchase row is never written to a "
                  "default place")
        return 1
    if args.record and args.at is not None:
        _say(out, "REFUSED: --at cannot be used with --record: a purchase row is stamped by the "
                  "guard's own clock at the moment it is authorised, never by a time given to it")
        return 1
    if not args.list_name:
        _say(out, "error: a purchase must name its list: pass --list A, B, C, C-singles, R1 or R4")
        return 2
    read_root = Path(args.root) if args.root else default_loop_root()
    at = now if args.at is None else dt.datetime.fromisoformat(args.at)
    if at.tzinfo is None:
        raise ValueError("--at needs a timezone offset (for example +00:00 or -05:00)")
    sessions = [dt.date.fromisoformat(day) for day in args.session]
    try:
        if args.record:
            row = prereg_store.authorise_purchase(read_root, purpose=args.purpose,
                                                  list_name=args.list_name, sessions=sessions,
                                                  clock=lambda: now)
            _say(out, f"OK: recorded purchase row {row.seq} (registration {row.registration_seq}, "
                      f"sha256 {row.registration_sha256})",
                 f"line sha256 {row.line_sha256}", GIT_NOTE)
            return 0
        registration = prereg_store.check_purchase(read_root, at=at, purpose=args.purpose,
                                                   list_name=args.list_name, sessions=sessions)
    except prereg_store.PreregistrationDamaged as exc:
        _say(out, f"REFUSED: the pre-registration record is damaged: {exc}")
        return 1
    except prereg_store.PurchaseRefused as exc:
        _say(out, f"REFUSED: {exc}")
        return 1
    _say(out, f"OK: registration {registration.seq} (sha256 {registration.content_sha256}) was "
              f"written at {registration.registered_at.isoformat()}, before this purchase at "
              f"{at.isoformat()}; nothing was written")
    return 0


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None,
         now: dt.datetime | None = None, isatty: Callable[[], bool] | None = None,
         ask: Callable[[str], str] | None = None, out: TextIO | None = None,
         clock: Callable[[], dt.datetime] | None = None,
         swap_free_mb: Callable[[], float | None] | None = None) -> int:
    """Run one command. The keyword arguments are for tests; a person supplies none."""
    args = build_parser().parse_args(argv)
    out = sys.stdout if out is None else out
    if now is None:
        now = dt.datetime.now(ET)
        clock = clock or (lambda: dt.datetime.now(ET))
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
        if args.command == "nightly":
            return _nightly(out, args, env, now, clock, swap_free_mb)
        if args.command == "approve":
            return _approve(out, args, now, isatty, ask)
        if args.command == "canary":
            return _canary(out, args, now)
        if args.command == "preregister":
            return _preregister(out, args, now)
        if args.command == "prereg-verify":
            return _prereg_verify(out, args)
        if args.command == "purchase-check":
            return _purchase_check(out, args, now)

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
