"""What became of each signal-desk reading, for the end-of-day review (F10, 24 Nov 2026). Record only.

On 23 Nov the desk read 310 times; 48 readings had a what-if row, 54 an attribution row, and 208 had neither and no reason.
Every directional reading now gets ONE fate (``tbot.storage.signal_silence.FATE_CODES``), counted per tag and day under the
prefix ``fate:`` in ``signal_desk_silence``. This module reads those counts, reads the day's readings
(``signal_desk_decision_features``) and the cycles of the day that carry the note ``signal desk crashed``, prints what became of
each reading and says whether the fates add up to the readings.

**Why a module of its own and not a function of ``eod_review``.** The stated rollback order of DR-LEARN (CLAUDE.md, section 5) is
applied by ``tests/test_review_learns_claude_md_entry.py`` and demands that ``eod_review.py`` is, afterwards, the text of the
money head. A later edit of that file would fail it. The command (``scripts/eod_review.py``) adds this module's lines after the
silence section of the report; ``eod_review`` is not edited.

**Reads only.** The connection is the review's own read-only one; nothing here writes, derives a step, a setting or a condition,
or joins a reading to its fate (the table holds counts a day).
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from tbot.research import eod_review as er

__all__ = ["FATE_FAMILIES", "count_desk_crashes", "count_desk_readings", "day_lines", "desk_fate_lines", "load_desk_fates",
           "unbuilt_line"]


def load_desk_fates(conn: sqlite3.Connection, day: dt.date) -> list[Any]:
    """The Eastern ``day``'s reading fates (F10), one ``FateRow`` per ``(tag, fate)``. Raises ``sqlite3.Error`` when the table
    cannot be read."""
    from tbot.storage import signal_silence

    return signal_silence.load_fate_day(conn, day)


def count_desk_readings(conn: sqlite3.Connection, day: dt.date) -> int:
    """How many directional desk readings the Eastern ``day`` holds (rows of ``signal_desk_decision_features``): the figure
    the fates must add up to. Raises ``sqlite3.Error`` when the table cannot be read."""
    row = conn.execute("SELECT count(*) FROM signal_desk_decision_features WHERE market_date = ?",
                       (day.isoformat(),)).fetchone()
    return int(row[0])


def count_desk_crashes(conn: sqlite3.Connection, day: dt.date) -> int:
    """How many cycles of the session of ``day`` carry the note ``signal desk crashed`` (the desk raised after it read, so the
    readings of that cycle have no fate). Raises ``sqlite3.Error`` when the table cannot be read."""
    return len({r.as_of for r in er.load_rejections(conn, day) if "signal desk crashed" in r.detail})


FATE_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("row written", ("row_written",)),
    ("row already on file", ("row_updated",)),
    ("attribution only (the contract was held by another row)", ("displaced",)),
    ("duplicate (another view of the cycle already had the contract)", ("duplicate_contract_in_cycle",)),
    ("over the day's row ceiling", ("over_ceiling",)),
    ("write failed", ("write_failed",)),
    ("under the shadow bar", ("under_shadow_bar",)),
    ("no contract", ()),                      # every ``no_contract:<stage>``, with the stages named
    ("cleared the act bar", ("cleared_intent", "cleared_held", "cleared_no_contract", "cleared_pricing_error")),
    ("view unreadable", ("view_unreadable",)),
    ("what-if branch raised", ("stage_fault",)),
)
"""How the review groups the fates in a line. The groups cover every code of ``signal_silence.FATE_CODES``
(``tests/test_a_desk_fate_sum_did_not_match_the_readings.py`` pins it)."""


def _fate_counts(rows: Sequence[Any]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for row in rows:
        counts[str(row.fate)] += int(row.n)
    return counts


def _fate_phrase(counts: Mapping[str, int]) -> str:
    """One tag's fates, in the order of ``FATE_FAMILIES``; a code the review does not group is named as it is (it is never
    dropped, so the line always adds up to its total)."""
    parts: list[str] = []
    seen: set[str] = set()
    for name, codes in FATE_FAMILIES:
        if name == "no contract":
            stages = sorted(((c[len("no_contract:"):], n) for c, n in counts.items() if c.startswith("no_contract:")),
                            key=lambda kv: (-kv[1], kv[0]))
            seen.update(c for c in counts if c.startswith("no_contract:"))
            if stages:
                parts.append(f"no contract {sum(n for _, n in stages)} ({', '.join(f'{s} {n}' for s, n in stages)})")
            continue
        found = [(c, counts[c]) for c in codes if counts.get(c)]
        seen.update(c for c, _ in found)
        if len(found) == 1 and len(codes) == 1:
            parts.append(f"{name} {found[0][1]}")
        elif found:
            inner = ", ".join(f"{c.removeprefix('cleared_').replace('_', ' ')} {n}" for c, n in found)
            parts.append(f"{name} {sum(n for _, n in found)} ({inner})")
    parts.extend(f"{c} {n}" for c, n in sorted(counts.items()) if c not in seen and n)
    return ", ".join(parts)


def desk_fate_lines(rows: Sequence[Any] | None, features_count: int | None, *, crashed_cycles: int | None = None) -> list[str]:
    """What became of each signal-desk reading (F10, 24 Nov 2026). On 23 Nov the desk read 310 times; 48 readings had a what-if
    row, 54 an attribution row, and 208 had neither and no reason. Every directional reading now gets one fate, counted per tag
    and day; this prints them, and checks that they add up to the day's readings (``features_count``, the rows of
    ``signal_desk_decision_features``). **Record only:** no step, no setting and no condition is derived from these counts, and
    no reading is joined to its fate (the table holds counts a day). A reading that cleared the act bar went to the real path:
    it is not silent. ``None`` for ``rows`` says the table could not be read; an empty list says nothing was recorded (a day
    before F10, or one the desk's what-if switch was off): not a measured zero."""
    head = "**signal_desk, what became of each reading**"
    if rows is None:
        return [f"{head}: the fate table could not be read, so no figure is shown."]
    if not rows:
        return [f"{head}: none recorded for this day (a build before F10 records none, and so does a day the desk's what-if "
                "switch was off); this is not a measured zero."]
    by_tag: dict[str, list[Any]] = {}
    for row in rows:
        by_tag.setdefault(str(row.tag), []).append(row)
    ordered = [t for name in er.DESK_SIGNAL_ORDER for t in (name, f"{name}_inverted") if t in by_tag]
    ordered += sorted(t for t in by_tag if t not in ordered)
    total = _fate_counts(rows)
    n = sum(total.values())
    wrote = total["row_written"] + total["row_updated"]
    attributed = total["displaced"]
    cleared = sum(v for c, v in total.items() if c.startswith("cleared_"))
    silent = n - wrote - attributed - cleared
    out = [head + " (record only: one fate per reading, counted per tag and day; a reading is not joined to its fate)."]
    cleared_parts = ", ".join(f"{c.removeprefix('cleared_').replace('_', ' ')} {total[c]}"
                              for c in ("cleared_intent", "cleared_held", "cleared_no_contract", "cleared_pricing_error")
                              if total.get(c))
    silent_total = {c: v for c, v in total.items()
                    if not c.startswith("cleared_") and c not in ("row_written", "row_updated", "displaced")}
    out.append(
        f"- All tags: {n} readings: {wrote} with a what-if row (written {total['row_written']}, already on file "
        f"{total['row_updated']}), {attributed} with an attribution row only (the contract was held by another row), "
        f"{cleared} went to the real path (cleared the act bar" + (f": {cleared_parts}" if cleared_parts else "")
        + f"), {silent} with no row and no attribution" + (f" ({_fate_phrase(silent_total)})" if silent else "") + ".")
    for tag in ordered:
        counts = _fate_counts(by_tag[tag])
        out.append(f"- {tag}: {sum(counts.values())} readings: {_fate_phrase(counts)}.")
    if features_count is None:
        out.append("- The day's readings could not be counted, so the sum of the fates was not checked.")
    elif features_count == n:
        out.append(f"- The fates add up to the day's readings: {n} of {features_count} (rows of `signal_desk_decision_features`).")
    else:
        gap = ("fewer fates than readings" if n < features_count else "more fates than readings")
        why = (f" {crashed_cycles} cycle(s) of the day carry the note `signal desk crashed`: the desk raised after it read, so "
               "the readings of those cycles have no fate." if crashed_cycles else "")
        out.append(f"- **The fates do not sum: {n} against {features_count} readings in `signal_desk_decision_features` "
                   f"({gap}).**{why} The rest of the gap is not explained here (a restart in the middle of a cycle, a cycle the "
                   "what-if switch was off, a day recorded by a build before F10).")
    return out


def day_lines(conn: sqlite3.Connection, day: dt.date) -> list[str]:
    """The section of the report for the Eastern ``day``: the fates, the day's readings and the check. Never raises: a table that
    cannot be read (any error, not only an sqlite one) is said so in the lines (unknown is not zero) and the check is then not
    made; a fault while the lines are built is said as "could not be built"."""
    try:
        fates: list[Any] | None = load_desk_fates(conn, day)
    except Exception:
        fates = None
    try:
        readings: int | None = count_desk_readings(conn, day)
    except Exception:
        readings = None
    try:
        crashed: int | None = count_desk_crashes(conn, day)
    except Exception:
        crashed = None
    try:
        return desk_fate_lines(fates, readings, crashed_cycles=crashed)
    except Exception as exc:
        return unbuilt_line(exc)


def unbuilt_line(exc: BaseException) -> list[str]:
    """The one line that stands for the section when it could not be built (the command uses it too)."""
    return [f"**signal_desk, what became of each reading**: the section could not be built ({type(exc).__name__}), so no "
            "figure is shown."]
