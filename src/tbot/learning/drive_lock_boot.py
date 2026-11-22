"""The boot line for the opening drive's lock (DRIVE-LOCK, LEARN-6 / LEARN-2, 21 Nov 2026).

A path judged at ``MIN_INDEPENDENT`` independent windows or more and refused stays refused when a later change leaves
its count under that floor (``tbot.learning.earned.earned_confidence(judged=)``; the judged record is
``Calibration.judged_at_floor``, kept by ``LearningLoop``). This module says, at every start, what the drive's gate will
do with the record on disk: the mark and when it was first seen, the count now, the confidence the gate will use
against the acting bar, which lock is first (``opening_drive_mode``), and the one way the drive acts again.

It calls the SAME function the gate calls, with the same arguments, so the line cannot say something the gate does not do.
It is a function of its arguments and the log: it reads no file, writes nothing, and imports nothing of the order path
(``tests/test_drive_lock_cannot_reach_the_live_desk.py``).

WRITER / CYCLE: none; it writes a log line. READER / VISIBLE: the operator, in the boot log, once per start. CALLER:
``app.build`` after the learning loop is loaded (``tests/test_drive_lock_boot.py`` fails the build if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.learning.earned import earned_confidence, valid_judged_record
from tbot.learning.evidence import MIN_INDEPENDENT

log = logging.getLogger(__name__)

__all__ = ["report_drive_lock"]


def _count(row: object) -> int | None:
    """The record's window count, or ``None`` when there is no readable record."""
    if not isinstance(row, Mapping):
        return None
    try:
        return int(row.get("n") or 0)
    except (TypeError, ValueError, OverflowError):
        return None


def _locks(mode: object) -> str:
    """Which lock is first, said from ``opening_drive_mode`` (only the exact word ``act`` places an order)."""
    shown = repr(mode)
    if mode == "act":
        return (f"opening_drive_mode is {shown}: the confidence gate is the only lock on orders, besides "
                f"opening_drive_earn_back_override")
    return (f"opening_drive_mode is {shown}: the tier gate stops every drive order first, so this is the second lock "
            f"for orders; it is the only lock on which shadow rows the drive writes")


def _bar(config: Mapping[str, Any]) -> str:
    try:
        return f"{float(config['learning_act_threshold']):.2f}"
    except (KeyError, TypeError, ValueError):
        return "its"


def _describe(config: Mapping[str, Any], calibration: object, *, path: str, prior: float) -> tuple[str, int]:
    performance = getattr(calibration, "path_performance", None)
    row = performance.get(path) if isinstance(performance, Mapping) else None
    marks = getattr(calibration, "judged_at_floor", None)
    raw = marks.get(path) if isinstance(marks, Mapping) else None
    mark = valid_judged_record(raw)
    count = _count(row)
    here = "no graded record" if row is None or count is None else f"{count} of {MIN_INDEPENDENT} windows"
    try:
        break_even = float(config.get("drive_break_even", 0.70))
    except (TypeError, ValueError):
        break_even = 0.70
    locks = _locks(config.get("opening_drive_mode"))
    way_back = ("The one way back is opening_drive_earn_back_override, set by hand (python -m tbot.storage.config_sync "
                "--set) after reading the earn-back readiness; a re-grade does not clear the record")
    earned = earned_confidence(path, prior, row if isinstance(row, Mapping) else None,
                               break_even=break_even, judged=raw)
    if mark is None:
        if count is not None and count >= MIN_INDEPENDENT:
            return (f"drive lock: ERROR: {path} has a record of {count} graded windows but no judged record, so the "
                    f"seed did not run and a later count under {MIN_INDEPENDENT} would return it to its prior "
                    f"{prior:.2f}. {locks}", logging.ERROR)
        return (f"drive lock: {path} was never judged at {MIN_INDEPENDENT} or more graded windows (its record is "
                f"{here}), so it acts on its prior {prior:.2f} and keeps collecting; the lock holds only a path that "
                f"was judged there and refused. {locks}", logging.INFO)
    seen = str(mark.get("seen_at") or "an unknown time")[:10]
    judged_as = (f"judged at {mark['n']} graded windows ({mark['wins']} right), first seen {seen} by "
                 f"{mark.get('seen_by') or 'an unknown step'}")
    kept = earned_confidence(path, prior, {"n": mark["n"], "wins": mark["wins"]}, break_even=break_even)
    if not kept.demoted:
        return (f"drive lock: {path} was {judged_as}, and was not refused as a proven loser, so the lock holds "
                f"nothing for it: its record is {here} and it acts on {earned.confidence:.2f}. {locks}",
                logging.INFO)
    return (f"drive lock: {path} was {judged_as} and refused; its record now holds {here}, so the gate uses "
            f"{earned.confidence:.2f} against the {_bar(config)} acting bar. A count under {mark['floor']} does not "
            f"return it to its prior {prior:.2f}. {locks}. {way_back}", logging.INFO)


def report_drive_lock(config: Mapping[str, Any] | None, calibration: object, *, path: str,
                      prior: float) -> list[str]:
    """Say, at every boot, what the lock does for ``path``. One line, returned and logged; ``[]`` only if it cannot
    be built. Never raises: this runs in ``build``."""
    try:
        cfg = config if isinstance(config, Mapping) else {}
        line, level = _describe(cfg, calibration, path=path, prior=prior)
        log.log(level, "%s", line)
        return [line]
    except Exception:
        log.exception("could not report the drive lock; trading is unaffected")
        return []
