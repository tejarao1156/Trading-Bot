"""Taking a rule file in: read it, check it, submit it (LEARNING-LOOP T1.2).

A file in the inbox is only text. This module reads it with the duplicate-key refusal and a
size cap, validates it, freezes the configuration into it, and either reports what
registering it would do (``check_file``: nothing is written) or registers it
(``submit_file``). A refusal at any step is kept in the registry log with its reason, so a
rejected idea is on record; it is not a trial.

Files from a model, the council or a learner arrive here the same way. The validator makes
them enter as ``observed`` and carry no instrument, risk or ``paper_setting``, so there is
no second, looser path in. The operator's own rule is registered by the operator, at a
terminal (the command line asks him; see ``scripts/rule_loop.py``).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.frozen import FrozenConfig

__all__ = ["MAX_RULE_FILE_BYTES", "Checked", "check_file", "inbox_files", "read_rule_file",
           "submit_file"]

MAX_RULE_FILE_BYTES = 64 * 1024
"""A rule is a few kilobytes. A larger file is refused unread."""


@dataclass(frozen=True)
class Checked:
    """What ``check_file`` found. ``rule`` is the validated rule (None if the file itself is
    invalid); ``refusal`` is why the file, or its registration, would be refused."""

    rule: sc.Rule | None
    refusal: sc.Refusal | None
    would_register: bool


def read_rule_file(path: str | Path) -> dict | sc.Refusal:
    """Read one rule file into a dict, or refuse it with the reason."""
    target = Path(path)
    if not target.is_file():
        return sc.Refusal(None, (f"{target} not found",))
    if target.stat().st_size > MAX_RULE_FILE_BYTES:
        return sc.Refusal(None, (f"{target.name} is larger than {MAX_RULE_FILE_BYTES} bytes",))
    try:
        text = target.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return sc.Refusal(None, (f"{target.name} is not UTF-8 text",))
    try:
        return sc.parse_rule_text(text)
    except sc.RuleFileError as exc:
        return sc.Refusal(None, (str(exc),))


def inbox_files(root: str | Path) -> list[Path]:
    """The ``.json`` files in the inbox, in name order. A hidden file is skipped."""
    inbox = store.layout(root).inbox
    if not inbox.is_dir():
        return []
    return sorted(p for p in inbox.iterdir()
                  if p.is_file() and p.suffix == ".json" and not p.name.startswith("."))


def _validate(path: Path, frozen: FrozenConfig, dead_families: vocab.DeadFamilies
              ) -> tuple[sc.Rule | None, sc.Refusal | None]:
    raw = read_rule_file(path)
    if isinstance(raw, sc.Refusal):
        return None, raw
    out = sc.validate_rule(raw, frozen=frozen, dead_families=dead_families)
    if isinstance(out, sc.Refusal):
        return None, out
    return out, None


def check_file(path: str | Path, *, root: str | Path, frozen: FrozenConfig,
               dead_families: vocab.DeadFamilies, trials_json: str | Path,
               ledger_ideas: Iterable[str] = ()) -> Checked:
    """Read and validate a file and ask the store whether it would let the rule in. Writes
    nothing, not even the rules root."""
    rule, refusal = _validate(Path(path), frozen, dead_families)
    if rule is None:
        return Checked(rule=None, refusal=refusal, would_register=False)
    blocked = store.registrable(root, rule, trials_json=trials_json, ledger_ideas=ledger_ideas)
    return Checked(rule=rule, refusal=blocked, would_register=blocked is None)


def submit_file(path: str | Path, *, root: str | Path, frozen: FrozenConfig,
                dead_families: vocab.DeadFamilies, trials_json: str | Path,
                now: dt.datetime, ledger_ideas: Iterable[str] = (),
                operator_confirmed: bool = False) -> store.Registration | sc.Refusal:
    """Read, validate, freeze and register a file. A refusal is logged with its reason.
    The source file is left where it is.

    **Registration needs the dead-family list.** If it was not loaded (missing file, no path)
    the file is refused: a rule judged without it could be in a dead family and nothing would
    say so. ``check_file`` only notes it, so ``validate`` can still be run before the list
    exists.
    """
    target = Path(path)
    if not dead_families.loaded:
        refusal = sc.Refusal(None, (
            "the dead-family list is not loaded, so a rule cannot be judged against the "
            "families the ledger found dead; nothing was registered. "
            + ("; ".join(dead_families.notes) or "no list was given"),))
        raw = read_rule_file(target)
        rule_id = raw.get("rule_id") if isinstance(raw, dict) else None
        store.log_refusal(root, source=target.name,
                          rule_id=rule_id if isinstance(rule_id, str) else None,
                          reason=refusal.reason, now=now)
        return refusal
    rule, refusal = _validate(target, frozen, dead_families)
    if rule is None:
        raw = read_rule_file(target)
        rule_id = raw.get("rule_id") if isinstance(raw, dict) else None
        store.log_refusal(root, source=target.name,
                          rule_id=rule_id if isinstance(rule_id, str) else None,
                          reason=refusal.reason, now=now)
        return refusal
    return store.register(root, rule, trials_json=trials_json, ledger_ideas=ledger_ideas,
                          now=now, operator_confirmed=operator_confirmed)
