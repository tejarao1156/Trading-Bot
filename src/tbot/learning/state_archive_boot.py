"""The boot line of the learning archive (LEARNING-ARCHIVE, 22 Nov 2026).

Says, at every start, what the archive holds and what the boot restore found: how many names and versions, how old the newest
``lessons.json`` version is, how the versions are locked, and that no copy exists off this machine. A restore is an ERROR line (a
file the bot learns from was missing or damaged and was put back); a first start is a WARNING; the drive is held when the restore
could not tell a first start from a lost record.

It is a function of its arguments and the log: it reads no file, writes nothing, and imports nothing of the order path
(``tests/test_state_archive_cannot_reach_the_live_desk.py``). It never raises: it runs in ``build``.

WRITER / CYCLE: none; it writes log lines. READER / VISIBLE: the operator, in the boot log, once per start. CALLER: ``app.build``
after the learning loop is loaded (``tests/test_state_archive_boot_line.py`` fails the build if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

log = logging.getLogger(__name__)

__all__ = ["describe_age", "report_learning_archive"]


def describe_age(seconds: object) -> str:
    """``12 min``, ``3.2 h``, ``2 d`` or ``unknown`` (an absent figure is unknown, never zero)."""
    try:
        s = float(seconds)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "unknown"
    if s != s or s < 0:
        return "unknown"
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    if s < 172800:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.0f} d"


def _on_line(status: Mapping[str, Any]) -> str:
    mb = float(status.get("bytes") or 0) / (1024 * 1024)
    newest = status.get("newest_lessons_age_s")
    reason = status.get("newest_lessons_reason")
    newest_text = ("no lessons.json version yet" if newest is None
                   else f"newest lessons.json version {describe_age(newest)} old ({reason or 'unknown'})")
    off = status.get("off_machine")
    return (f"learning archive: ON; {status.get('names', 0)} names, {status.get('versions', 0)} versions, {mb:.1f} MB; "
            f"{newest_text}; locked with {status.get('locked', 'unknown')}; off-machine copy: "
            f"{off if off else 'none configured'}")


def report_learning_archive(status: Mapping[str, Any] | None, report: object | None, *, enabled: bool = True,
                            off_reason: str | None = None) -> list[str]:
    """Log the boot line (and the restore lines) and return them. ``[]`` only if they cannot be built. Never raises."""
    try:
        lines: list[tuple[int, str]] = []
        if not enabled or status is None:
            lines.append((logging.INFO, f"learning archive: OFF ({off_reason or 'learning_archive_enabled is not true'}); no new "
                                        f"version is written and nothing is restored"))
        else:
            for item in getattr(report, "items", None) or []:
                name = getattr(item, "name", "?")
                action = getattr(item, "action", "")
                detail = getattr(item, "detail", "") or ""
                if action == "restored":
                    resolved = getattr(item, "resolved", None)
                    lines.append((logging.ERROR, (
                        f"learning archive: RESTORED {name} from the archive version {getattr(item, 'version_file', '?')} "
                        f"(captured {getattr(item, 'captured_at', '?')}, {describe_age(getattr(item, 'age_s', None))} old"
                        + (f", {resolved} resolved lessons" if resolved is not None else "")
                        + f"): the working file was missing or damaged. {detail}").strip()))
                elif action == "quarantined_damaged" or action in (
                    "behind_archive", "ledger_witness", "ledger_unreadable", "no_good_version", "archive_unusable", "older_restore_noted",
                    "bak_behind_archive", "forgotten", "restore_failed"):
                    lines.append((logging.ERROR, f"learning archive: {name}: {detail}"))
                elif action == "left_to_bak":
                    lines.append((logging.WARNING, f"learning archive: {name}: {detail}"))
                elif action == "first_start":
                    lines.append((logging.WARNING, f"learning archive: {detail}"))
            cause = getattr(report, "lock_cause", None)
            if cause:
                lines.append((logging.ERROR, f"learning archive: the opening drive is HELD (lock_unreadable, the lock fails "
                                             f"closed at 0.0 until a readable record is graded): {cause}"))
            for each in getattr(report, "errors", None) or []:
                lines.append((logging.WARNING, f"learning archive: the boot restore reported: {each}"))
            lines.append((logging.WARNING if status.get("broken") else logging.INFO, _on_line(status)
                          + (f"; the folder cannot be used: {status.get('broken')}" if status.get("broken") else "")))
        for level, text in lines:
            log.log(level, "%s", text)
        return [text for _level, text in lines]
    except Exception:
        log.exception("could not report the learning archive; trading is unaffected")
        return []
