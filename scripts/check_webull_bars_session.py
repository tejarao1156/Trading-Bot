#!/usr/bin/env python
"""Judge one session against the WB-D live-bars gate (G1 to G10) -- read-only.

The gate is design ``docs/audit/research/wb-d-live-bars.md`` section 10: it
must pass on two consecutive full ``TBOT_WEBULL_BARS=on`` sessions before WB-F
may delete the old stockanalysis intraday source. This script reads one day's
evidence and prints ``PASS`` / ``FAIL`` / ``NOT MEASURED`` per item. It does not
decide for the operator and it does not touch the running bot.

    ./.venv/bin/python scripts/check_webull_bars_session.py 2026-10-02
    ./.venv/bin/python scripts/check_webull_bars_session.py 2026-10-02 --out gate.json

**What it reads, and nothing else.** That day's lines of the bot's log
(``logs/tbot.err.log``), the recorded bar files (``<data-dir>/bars``, through
``measure_webull_bars.build_report``, imported and not copied), the ledger
(opened ``mode=ro``) and the option-book parquet (a snapshot count, as a
cross-check on the log's cycle count). It makes no request of any kind, imports
no network client and no trade client, and writes nothing except the JSON file
named by an explicit ``--out``.

**The statuses, and the rules they keep (CLAUDE.md sections 2, 5 and 8).**

``PASS``          measured, over at least the sample floor, and inside the bar.
``FAIL``          measured and outside the bar. One counter-example fails an item
                  even below the floor: a bad reading is evidence at any n.
``NOT MEASURED``  the input is absent or cannot be read. **Never a pass.** Unknown
                  is not zero: no log is not "zero requests to the old source".
``INSUFFICIENT``  fewer than ``SAMPLE_FLOOR`` observations (30, imported from the
                  measure script). A clean result below the floor is not a finding.
                  G4, G5 and G7 also need ``SAMPLE_FLOOR`` serve lines ANSWERED
                  INSIDE the session: the bar files are final and unrevised for a
                  session the feed never served live too, once a restart after the
                  close backfills the whole day in one call (Fri 2 Oct 2026), so
                  those three print how many live serve lines they read and never
                  PASS on a backfill alone.
``REPORTED``      G8 only. The design sets no pass bar for the agreement with the
                  chain's print until a distribution exists, so it reports one.

**What a pass means.** The session passes only if it is complete, every
``webull_bars:`` line says ``mode=on``, and G1 to G7, G9 and G10 all pass. "Full"
means the bot ran it: the log must hold at least ``MIN_CYCLE_COVERAGE_PCT`` of the
session's minutes as cycle lines (G2 fails below it; G1, G6 and G10 are then
INSUFFICIENT, because what the log does not show is unknown, not clean). G9 reads
the drive's wording in the ledger; only a fire and an age refusal name their bar,
so a reading that names none is attributed to Webull by the session (all stage
lines ``mode=on``, no request to the old source), never by its own words. A
session that ran with ``off`` or ``shadow`` (or whose mode the log cannot show) is
not judged: the script says so and marks every item NOT MEASURED. Two
consecutive such sessions are required. A pass proves the feed behaved on those
days. It is not a statistical result and does not promise the next day.

**Who runs it.** The operator, by hand, after a session run with
``TBOT_WEBULL_BARS=on``, or ``scripts/nightly\\_learning.py`` (NIGHT-1; the
backslash is deliberate, see below), which runs this script as its fourth tool
(``python scripts/check_webull_bars_session.py <date>``). Exit codes: 0 every item passed, 1 the session did not pass, 2 a bad
argument (the runner records that as FAILED). **There is no scheduler today and
nothing schedules that runner**: its own docstring says "What calls it today:
nothing" and that its launchd plist is text for the operator to install. So the
gate has a caller, but no one fires it on a clock; installing that job is an open
item for the operator, not something this script does or should be inferred to do.
Until someone runs it, the gate has no reader.

(Why the backslash: that runner's own test greps ``scripts/`` for its name to
prove that no file uses it, and would read this mention of it, by a script it calls,
as a caller. Read ``\\_`` as ``_``.)

**Interpretations the design left open** (each is stated where it is applied):
"in session" is the exchange calendar's regular session; the drive window is
the open plus the drive's own ``opening_drive_first_entry_min`` (1.0, so 09:31;
imported, never retyped) to the close; the "first 2 minutes" excused in G8 are the first
two minutes of the session's ``webull_bars_agree`` lines; a withheld 5-minute
bucket in G4 is excused only while a cycle is unanswered and for one bucket
length afterwards; the chain's request count passes inside the design's own
27 to 30 band.
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import re
import sqlite3
import statistics
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from measure_webull_bars import (  # noqa: E402
    DELAYED_SOURCE,
    SAMPLE_FLOOR,
    SOURCE,
    build_report,
    serve_lines,
    summarise,
)

from tbot.config import DEFAULTS  # noqa: E402
from tbot.market_calendar import ET, Session, session_for  # noqa: E402
from tbot.storage.bar_book import BarBook  # noqa: E402
from tbot.storage.option_book import load_option_book  # noqa: E402

PASS = "PASS"
FAIL = "FAIL"
NOT_MEASURED = "NOT MEASURED"
INSUFFICIENT = "INSUFFICIENT"
REPORTED = "REPORTED"

MIN_SHARE_PCT = 99
"""G2, G4 and G10: at least 99% (design section 10)."""
EXPECTED_ENDPOINT = "api.webull.com"
"""G7: the production data host (design section 10)."""
DRIVE_FIRST_ENTRY_KEY = "opening_drive_first_entry_min"
"""The config key the drive's first entry is measured by. The window used to open
at a typed ``DRIVE_START_MIN = 16`` (09:46) here, which stayed 09:46 when the
drive moved to 09:31 on 3 Oct 2026, so gate G4 never looked at the drive's first
fifteen minutes. The number is now read from the drive's own default, never
retyped."""
DRIVE_BAR_MAX_AGE_MIN = 3.0
"""G9: a drive reading on Webull's bar must be at most this old."""
DRIVE_BAR_NOUN = "webull 1m bar"
"""How ``opening_drive._bar_noun`` names the Webull 1-minute series in the wording."""
AGREE_GRACE_S = 120.0
"""G8: the first two minutes of the agreement lines are not listed."""
AGREE_LIST_BP = 30.0
"""G8: list every cycle whose abs(delta_bp) exceeds this."""
CHAIN_REQUESTS_BAND = (27, 30)
"""G6: the chain's requests per cycle, median, design section 10 (27-29) and the
day-one checklist (27-30). Outside it the chain's budget is not "unchanged"."""
BUCKET_S = 300.0
"""G4: one 5-minute bucket, the grace after an outage for a withheld bucket."""
MIN_CYCLE_COVERAGE_PCT = 97
"""The log must hold at least this share of the session's minutes as cycle lines.
The loop runs once a minute, so a session the bot really ran holds about one
cycle per minute (measured 388 to 389 of 390 on 28 Sep to 1 Oct, 99.5%). The
design never said how many cycles make a "full" session; 97% leaves room for
about eleven slow cycles and cannot be met by a bot that was down for two hours."""
DEGRADED_LEVEL_MAX = 3
"""G10: a cycle at L3 or lower while webull_bars was not healthy cannot be ruled
out as attributable (the ladder's reason is not logged)."""

_PREFIX = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2}) ET (\w+)\s+(.*)$")
_SUMMARY = re.compile(r"^(\d\d):(\d\d):(\d\d) (L(\d))\S*\s+news \d+/\d+")
_HTTP = re.compile(r'^HTTP Request: (\w+) (\S+) "HTTP/[\d.]+ (\d{3})')
_CHAIN = re.compile(r"^webull_chain: hot .*?, (\d+) requests in ")
_HEALTH = re.compile(r"^source health: webull_bars (.+?) -> (\w+)")
_YAHOO_BARS = re.compile(r"finance\.yahoo\.com/v8/finance/chart")
_AGE = r"(\d+(?:\.\d+)?)"
_FIRE = re.compile(rf"on an? (.*?bar) {_AGE} minutes old")
_REFUSAL = re.compile(rf"the newest (.*?bar) is {_AGE} minutes old, past")


def _kv(text: str, key: str) -> str | None:
    m = re.search(rf"\b{key}=(\S+)", text)
    return m.group(1) if m else None


# --------------------------------------------------------------------- log
@dataclass
class LogFacts:
    """What one day's log says, as timestamped tuples. Nothing here is a verdict."""

    path: str
    readable: bool = False
    reason: str = ""
    day_lines: int = 0
    cycles: list[tuple[dt.datetime, int]] = field(default_factory=list)
    stage: list[dict[str, Any]] = field(default_factory=list)
    boot_modes: list[tuple[dt.datetime, str]] = field(default_factory=list)
    agree: list[tuple[dt.datetime, float | None]] = field(default_factory=list)
    old_source: list[tuple[dt.datetime, str]] = field(default_factory=list)
    snapshot_429: list[tuple[dt.datetime, str]] = field(default_factory=list)
    bars_429: list[tuple[dt.datetime, str]] = field(default_factory=list)
    chain_requests: list[tuple[dt.datetime, int]] = field(default_factory=list)
    health: list[tuple[dt.datetime, str]] = field(default_factory=list)


def parse_log(path: str | Path, day: dt.date) -> LogFacts:
    """The day's facts from the log. Lines of other days are skipped unread.

    Only lines that carry a full date and the ``ET`` marker are attributed to a
    day. The older log formats stamped time of day alone, and a time with no
    date is not guessed into one.
    """
    facts = LogFacts(path=str(path))
    p = Path(path).expanduser()
    stamp = day.isoformat()
    try:
        handle = p.open("r", encoding="utf-8", errors="replace")
    except OSError as exc:
        facts.reason = f"the log could not be opened: {exc}"
        return facts
    with handle:
        for line in handle:
            if not line.startswith(stamp):
                continue
            m = _PREFIX.match(line.rstrip("\n"))
            if m is None:
                continue
            y, mo, d, hh, mi, ss = (int(x) for x in m.groups()[:6])
            at = dt.datetime(y, mo, d, hh, mi, ss, tzinfo=ET)
            facts.day_lines += 1
            _classify(facts, at, m.group(8))
    facts.readable = True
    return facts


def _classify(facts: LogFacts, at: dt.datetime, msg: str) -> None:
    if msg.startswith("webull_bars: mode="):
        facts.stage.append({
            "at": at, "mode": _kv(msg, "mode"), "asked": _kv(msg, "asked"),
            "answered": _kv(msg, "answered"), "delay": _kv(msg, "delay"),
            "endpoint": _kv(msg, "endpoint"), "withheld_5m": _kv(msg, "withheld_5m")})
    elif msg.startswith("webull bars: mode="):
        mode = _kv(msg, "mode")
        if mode:
            facts.boot_modes.append((at, mode))
    elif msg.startswith("webull_bars_agree:"):
        raw = _kv(msg, "delta_bp")
        try:
            delta: float | None = float(raw) if raw not in (None, "unknown") else None
        except ValueError:
            delta = None
        facts.agree.append((at, delta))
    elif (s := _SUMMARY.match(msg)) is not None:
        facts.cycles.append((_cycle_start(at, s), int(s.group(5))))
    elif (h := _HTTP.match(msg)) is not None:
        url, status = h.group(2), h.group(3)
        if "stockanalysis.com/api/charts" in url:
            facts.old_source.append((at, "stockanalysis.com/api/charts"))
        elif _YAHOO_BARS.search(url):
            facts.old_source.append((at, "yahoo bars"))
        if status == "429" and "webull" in url:
            (facts.bars_429 if "/stocks/bars" in url else facts.snapshot_429
             ).append((at, url))
    elif msg.startswith("webull quotes: bars rate limited (HTTP 429)"):
        facts.bars_429.append((at, msg[:80]))
    elif msg.startswith("webull quotes: rate limited (HTTP 429)"):
        facts.snapshot_429.append((at, msg[:80]))
    elif (c := _CHAIN.match(msg)) is not None:
        facts.chain_requests.append((at, int(c.group(1))))
    elif (hl := _HEALTH.match(msg)) is not None:
        facts.health.append((at, hl.group(2)))


def _cycle_start(logged: dt.datetime, summary: re.Match[str]) -> dt.datetime:
    """When the cycle began, from the start time its own summary line prints.

    The line is written when the cycle ENDS: a machine that slept mid-cycle wrote
    a 15:30:49 cycle at 16:31:10 and the log stamp alone put it outside the
    session (WB-D-2 verifier, O-2). The summary carries no date, so the date is
    the log line's, rolled back one day when the printed time is later than the
    line that reports it by more than half a day (a cycle begun before midnight).
    A start only slightly later than its own line is a clock disagreement, not
    a night, and falls back on the logged time: a cycle is never lost for it.
    """
    h, m, sec = (int(summary.group(i)) for i in (1, 2, 3))
    try:
        start = logged.replace(hour=h, minute=m, second=sec)
    except ValueError:
        return logged
    if start <= logged:
        return start
    if start - logged > dt.timedelta(hours=12):
        return start - dt.timedelta(days=1)
    return logged


# ------------------------------------------------------------------ helpers
def _in_session(session: Session, at: dt.datetime) -> bool:
    return session.open <= at < session.close


def _item(ident: str, title: str, status: str, detail: str,
          figures: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": ident, "title": title, "status": status, "detail": detail,
            "figures": figures or {}}


_RANK = {FAIL: 0, NOT_MEASURED: 1, INSUFFICIENT: 2, REPORTED: 3, PASS: 4}


def _worst(statuses: Iterable[str]) -> str:
    """FAIL beats NOT MEASURED beats INSUFFICIENT beats PASS."""
    return min(statuses, key=_RANK.__getitem__, default=NOT_MEASURED)


def _share_ok(count: int, total: int) -> bool:
    return total > 0 and count * 100 >= MIN_SHARE_PCT * total


def _pct(count: int, total: int) -> str:
    return "n/a" if total == 0 else f"{100.0 * count / total:.2f}%"


def _log_missing(ident: str, title: str, facts: LogFacts) -> dict[str, Any]:
    return _item(ident, title, NOT_MEASURED, facts.reason or "the log was not read")


def cycle_coverage(facts: LogFacts, session: Session) -> tuple[int, int, bool]:
    """``(logged, expected, covered)``: in-session cycle lines against the session's minutes.

    A share taken of the cycle lines that exist says nothing about the cycles
    that should have existed: a bot that ran 120 of 390 minutes would otherwise
    pass every share test with a perfect 100% of 120. What the log does not
    show is unknown, not clean (CLAUDE.md section 2).
    """
    logged = sum(1 for c in facts.cycles if _in_session(session, c[0]))
    expected = session.minutes
    return logged, expected, logged * 100 >= MIN_CYCLE_COVERAGE_PCT * expected


def _short_note(logged: int, expected: int) -> str:
    return (f"the log holds {logged} of the session's {expected} cycles "
            f"(bar {MIN_CYCLE_COVERAGE_PCT}%): the rest of the session is not shown")


def live_serve_lines(lines: list[dict[str, Any]], session: Session) -> int:
    """How many serve lines were ANSWERED inside the session: the live observations.

    A serve line is one cycle's record of what the book held and what was asked.
    It is a live observation only if the cycle began inside ``[open, close)``, the
    request was answered, and the answer came before the close. The restart that
    served the whole day in one call at 23:24 is an answered serve line and is
    not a live observation: every minute it returns is "final" and "unrevised"
    because nobody saw it any other way. That backfill is what let G4, G5 and G7
    pass a session on Fri 2 Oct in which the feed was never exercised live.
    A line with no zone, no readable time or no request is not counted: unknown
    is not live.
    """
    n = 0
    for r in lines:
        req = r.get("request")
        if not isinstance(req, dict) or req.get("answered") is not True:
            continue
        at = _aware_stamp(r.get("cycle_at"))
        if at is None or not _in_session(session, at):
            continue
        if req.get("requested_at") is not None:
            asked = _aware_stamp(req.get("requested_at"))
            if asked is None or asked >= session.close:
                continue
        n += 1
    return n


def _aware_stamp(raw: Any) -> dt.datetime | None:
    """An ISO stamp with a zone as Eastern time, or None: a naive one is never guessed."""
    if not isinstance(raw, str):
        return None
    try:
        stamp = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return stamp.astimezone(ET) if stamp.tzinfo is not None else None


def _live_figures(lines: list[dict[str, Any]], session: Session) -> dict[str, int]:
    return {"serve_lines_read": len(lines),
            "serve_lines_answered_in_session": live_serve_lines(lines, session)}


def _live_note(fig: dict[str, int]) -> str:
    n, total = fig["serve_lines_answered_in_session"], fig["serve_lines_read"]
    return f"{n} of {total} serve line{'' if total == 1 else 's'} answered inside the session"


def _not_live(ident: str, title: str, fig: dict[str, Any]) -> dict[str, Any] | None:
    """INSUFFICIENT when too few of the serve lines read were live observations.

    Called only where the item would otherwise PASS, so a failure is never hidden
    by it: a counter-example is evidence at any n.
    """
    if fig["serve_lines_answered_in_session"] >= SAMPLE_FLOOR:
        return None
    return _item(ident, title, INSUFFICIENT,
                 f"only {_live_note(fig)} (floor {SAMPLE_FLOOR}): a backfill served "
                 f"after the close is not a live observation, so nothing here shows "
                 f"the feed serving this session live", fig)


# -------------------------------------------------------------------- items
def gate_g1(facts: LogFacts, session: Session) -> dict[str, Any]:
    title = "The old source was not asked"
    if not facts.readable:
        return _log_missing("G1", title, facts)
    cycles = [c for c in facts.cycles if _in_session(session, c[0])]
    asked = [(t, k) for t, k in facts.old_source if _in_session(session, t)]
    fig = {"in_session_cycles": len(cycles), "old_source_requests": len(asked),
           "by_kind": dict(Counter(k for _, k in asked))}
    if asked:
        return _item("G1", title, FAIL,
                     f"{len(asked)} in-session request(s) to the old intraday source "
                     f"(first at {asked[0][0]:%H:%M:%S})", fig)
    if not cycles:
        return _item("G1", title, NOT_MEASURED,
                     "no in-session cycle line in the log: zero requests cannot be "
                     "told from a log that did not record the session", fig)
    logged, expected, covered = cycle_coverage(facts, session)
    fig["session_minutes"] = expected
    if not covered:
        return _item("G1", title, INSUFFICIENT,
                     f"0 requests in what the log shows, but {_short_note(logged, expected)}: "
                     f"zero cannot be told from unlogged", fig)
    return _item("G1", title, PASS,
                 f"0 requests to stockanalysis.com/api/charts or Yahoo bars in "
                 f"{len(cycles)} in-session cycles", fig)


def gate_g2(facts: LogFacts, session: Session) -> dict[str, Any]:
    title = "The stage ran and was answered"
    if not facts.readable:
        return _log_missing("G2", title, facts)
    cycles = [c for c in facts.cycles if _in_session(session, c[0])]
    stage = [s for s in facts.stage if _in_session(session, s["at"])]
    answered = sum(1 for s in stage if s["answered"] == "1")
    logged, expected, covered = cycle_coverage(facts, session)
    fig = {"in_session_cycles": len(cycles), "session_minutes": expected,
           "stage_lines": len(stage), "answered": answered,
           "cycle_share_of_session": _pct(logged, expected),
           "answered_share": _pct(answered, len(cycles))}
    if not cycles:
        return _item("G2", title, NOT_MEASURED,
                     "no in-session cycle line in the log to count against", fig)
    # `answered` cannot exceed the stage lines, so the answered share is also the
    # stage-line coverage: a cycle with no webull_bars: line is a cycle not answered.
    detail = (f"answered=1 in {fig['answered_share']} of {len(cycles)} logged in-session "
              f"cycles (bar {MIN_SHARE_PCT}%), {len(stage)} with a webull_bars: line; "
              f"{logged} of the session's {expected} cycles logged "
              f"({fig['cycle_share_of_session']}, bar {MIN_CYCLE_COVERAGE_PCT}%)")
    if not covered or not _share_ok(answered, len(cycles)):
        return _item("G2", title, FAIL, detail, fig)
    return _item("G2", title, PASS, detail, fig)


def gate_g3(report: dict[str, Any] | None, why: str) -> dict[str, Any]:
    title = "M-B1 drive bar age (from the bar's open)"
    if report is None:
        return _item("G3", title, NOT_MEASURED, why)
    b1 = report["M-B1"]
    if report.get("serve_lines", 0) == 0:
        return _item("G3", title, NOT_MEASURED, "no serve line was recorded for the day")
    if b1["status"] != "ok":
        return _item("G3", title, INSUFFICIENT, b1["status"], {"n": b1["n"]})
    fig = {k: b1[k] for k in ("n", "median", "p90", "max")}
    ok = b1["p90"] <= 2.5 and b1["verdict"] == "PASS"
    return _item("G3", title, PASS if ok else FAIL,
                 f"p90 {b1['p90']:.2f} min over {b1['n']} in-window cycles "
                 f"(bar <= 2.5; the stockanalysis baseline was p90 7.35)", fig)


def drive_start(session: Session) -> dt.datetime:
    """When the drive may first enter on ``session``: the open plus the shipped
    ``opening_drive_first_entry_min`` (1.0, so 09:31).

    Read from :data:`tbot.config.DEFAULTS` on every call. A session that ran
    under a rollback (the settings row or the environment set to 16.0) is judged
    from 09:31 all the same, which is the stricter reading: it can only count a
    withheld bucket the rolled-back drive did not need, never miss one.
    """
    return session.open + dt.timedelta(minutes=float(DEFAULTS[DRIVE_FIRST_ENTRY_KEY]))


def withheld_in_window(lines: list[dict[str, Any]], session: Session
                       ) -> tuple[list[str], list[str]]:
    """``(unexcused, excused)`` cycle stamps with a withheld 5-minute bucket.

    A cycle is excused while the book is unanswered, and for one bucket length
    after the last unanswered cycle: the bucket the outage broke stays withheld
    until it ages out. Anything else is a hole the feed made while it answered.
    """
    from_iso = dt.datetime.fromisoformat
    start = drive_start(session)
    unanswered: list[dt.datetime] = []
    for r in lines:
        at = r.get("cycle_at")
        if at and not (r.get("request") or {}).get("answered"):
            unanswered.append(from_iso(at).astimezone(ET))
    unexcused: list[str] = []
    excused: list[str] = []
    for r in lines:
        raw = r.get("cycle_at")
        if not raw:
            continue
        at = from_iso(raw).astimezone(ET)
        if not (start <= at < session.close):
            continue
        if int(((r.get("intervals") or {}).get("5m") or {}).get("withheld") or 0) <= 0:
            continue
        near = any(0 <= (at - u).total_seconds() <= BUCKET_S for u in unanswered)
        (excused if near else unexcused).append(f"{at:%H:%M:%S}")
    return unexcused, excused


def gate_g4(report: dict[str, Any] | None, why: str,
            lines: list[dict[str, Any]], session: Session) -> dict[str, Any]:
    title = "M-B4 completeness"
    if report is None:
        return _item("G4", title, NOT_MEASURED, why)
    b4 = report["M-B4"]
    share = b4["worst_session_share"]
    if report.get("serve_lines", 0) == 0:
        # Nothing was recorded, so every minute would read as a hole: that is an
        # absent record, not a measured 0% completeness.
        return _item("G4", title, NOT_MEASURED, "no serve line was recorded for the day")
    if share is None:
        return _item("G4", title, NOT_MEASURED,
                     "no recorded final minute to measure completeness from")
    per = b4["per_session"].get(session.date.isoformat(), {})
    unexcused, excused = withheld_in_window(lines, session)
    fig = {"share": share, "holes": per.get("holes", []),
           "holes_truncated": per.get("holes_truncated", 0),
           "expected_minutes": per.get("expected_minutes"),
           "withheld_5m_cycles_in_drive_window": len(unexcused),
           "withheld_5m_cycles_excused_by_a_logged_outage": len(excused),
           **_live_figures(lines, session)}
    problems = []
    if share * 100 < MIN_SHARE_PCT:
        problems.append(f"{share:.2%} of minutes final (bar {MIN_SHARE_PCT}%); "
                        f"holes {fig['holes']}")
    if unexcused:
        problems.append(f"5m bucket withheld in {len(unexcused)} drive-window "
                        f"cycle(s) outside any logged outage (first {unexcused[0]})")
    if problems:
        return _item("G4", title, FAIL, "; ".join(problems), fig)
    if (per.get("expected_minutes") or 0) < SAMPLE_FLOOR:
        return _item("G4", title, INSUFFICIENT,
                     f"{per.get('expected_minutes')} minutes judged (floor "
                     f"{SAMPLE_FLOOR})", fig)
    if (not_live := _not_live("G4", title, fig)) is not None:
        return not_live
    holes = fig["holes"]
    listed = f"holes listed: {', '.join(holes)}" if holes else "no hole"
    return _item("G4", title, PASS,
                 f"{share:.2%} of {per.get('expected_minutes')} minutes final "
                 f"(bar {MIN_SHARE_PCT}%), {listed}, no unexcused withheld bucket "
                 f"({len(excused)} excused); {_live_note(fig)}", fig)


def gate_g5(report: dict[str, Any] | None, why: str, lines: list[dict[str, Any]],
            session: Session) -> dict[str, Any]:
    title = "M-B3 revisions, excluding the closing minute (D7)"
    if report is None:
        return _item("G5", title, NOT_MEASURED, why)
    b3 = report["M-B3"]
    served = b3["minutes_with_a_served_version"]
    if served == 0:
        return _item("G5", title, NOT_MEASURED, "no served minute was recorded")
    closing = b3["of_which_the_closing_minute"]
    revised = b3["served_then_revised"] - closing
    fig = {"minutes_served": served, "revised_excluding_closing": revised,
           "closing_minute_revised": closing,
           "held_copies_changed_before_confirmation":
               b3["held_copies_changed_before_confirmation"],
           **_live_figures(lines, session)}
    note = (f"; the session's last minute was revised ({closing}), reported and "
            f"not excused from the record" if closing else "")
    if revised > 0:
        return _item("G5", title, FAIL,
                     f"{revised} served minute(s) revised after being served{note}", fig)
    if served < SAMPLE_FLOOR:
        return _item("G5", title, INSUFFICIENT,
                     f"{served} served minutes (floor {SAMPLE_FLOOR}){note}", fig)
    if (not_live := _not_live("G5", title, fig)) is not None:
        return not_live
    return _item("G5", title, PASS,
                 f"0 of {served} served minutes revised (last minute excluded); "
                 f"{_live_note(fig)}{note}", fig)


def gate_g6(report: dict[str, Any] | None, why: str, facts: LogFacts,
            session: Session) -> dict[str, Any]:
    title = "Budget: bars requests and the chain's 429s and requests"
    parts: list[tuple[str, str]] = []
    fig: dict[str, Any] = {}
    if report is None:
        parts.append((NOT_MEASURED, f"bars request rate: {why}"))
    else:
        b7 = report["M-B7"]
        fig.update(bars_requests=b7["requests_recorded"],
                   max_bars_requests_in_60s=b7["max_requests_in_any_60s"],
                   bars_429_recorded=b7["cycles_reporting_429"])
        if b7["requests_recorded"] == 0:
            parts.append((NOT_MEASURED, "no bars request was recorded"))
        elif b7["verdict"] == "FAIL":
            parts.append((FAIL, f"bars: max {b7['max_requests_in_any_60s']} requests in "
                                f"60 s, {b7['cycles_reporting_429']} x 429 (bar: <= 3, 0)"))
        elif b7["requests_recorded"] < SAMPLE_FLOOR:
            parts.append((INSUFFICIENT, f"only {b7['requests_recorded']} bars requests"))
        else:
            parts.append((PASS, f"bars: max {b7['max_requests_in_any_60s']}/60 s, 0 x 429"))
    if not facts.readable:
        parts.append((NOT_MEASURED, facts.reason or "the log was not read"))
    else:
        snap = [x for x in facts.snapshot_429 if _in_session(session, x[0])]
        bars = [x for x in facts.bars_429 if _in_session(session, x[0])]
        chain = [n for t, n in facts.chain_requests if _in_session(session, t)]
        fig.update(option_snapshot_429=len(snap), bars_429_in_log=len(bars),
                   chain_cycles=len(chain))
        logged, expected, covered = cycle_coverage(facts, session)
        if snap:
            parts.append((FAIL, f"{len(snap)} option-snapshot 429 in the session "
                                f"(first {snap[0][0]:%H:%M:%S}); the baseline had 1 in 1,417"))
        elif not covered:
            parts.append((INSUFFICIENT, f"0 option-snapshot 429 in what the log shows, but "
                                        f"{_short_note(logged, expected)}"))
        else:
            parts.append((PASS, "0 option-snapshot 429 in the session"))
        if bars:
            parts.append((FAIL, f"{len(bars)} bars 429 in the log"))
        if not chain:
            parts.append((NOT_MEASURED, "no webull_chain line: the chain's requests per "
                                        "cycle are unknown"))
        else:
            med = statistics.median(chain)
            fig["chain_requests_median"] = med
            lo, hi = CHAIN_REQUESTS_BAND
            if not lo <= med <= hi:
                parts.append((FAIL, f"chain requests per cycle median {med:g} is outside "
                                    f"the design's {lo}-{hi}: not unchanged"))
            elif len(chain) < SAMPLE_FLOOR:
                parts.append((INSUFFICIENT, f"only {len(chain)} chain cycles"))
            else:
                parts.append((PASS, f"chain requests per cycle median {med:g} "
                                    f"(design band {lo}-{hi})"))
    status = _worst(s for s, _ in parts)
    return _item("G6", title, status, "; ".join(t for _, t in parts), fig)


def gate_g7(report: dict[str, Any] | None, why: str, session: Session,
            data_dir: Path, lines: list[dict[str, Any]]) -> dict[str, Any]:
    title = "Provenance: first bar at the open, 390 minutes, delay 0, host"
    if report is None:
        return _item("G7", title, NOT_MEASURED, why)
    day = session.date.isoformat()
    per = report["M-B9"]["per_session"].get(day)
    rows = report["M-B10"]["rows_by_source_endpoint_delay"]
    delayed_file = (BarBook(data_dir).path_for(DELAYED_SOURCE, session.date)).exists()
    if delayed_file and (per is None or not rows):
        # A feed that declared a delay records under its own source and leaves no
        # Webull row at all: that is the failure, not an absence of evidence.
        return _item("G7", title, FAIL,
                     "a webull-delayed file exists for the day and no real-time row "
                     "does: the feed declared a delay", {"delayed_file": True})
    if per is None or not rows:
        return _item("G7", title, NOT_MEASURED,
                     "no recorded 1-minute row for the day: the stamps cannot be read")
    n_rows = sum(r["rows"] for r in rows)
    bad_rows = [r for r in rows if not (r["source"] == SOURCE
                                        and r["endpoint"] == EXPECTED_ENDPOINT
                                        and r["delay_minutes"] == 0.0)]
    problems = []
    if not per["first_bar_is_the_open"]:
        problems.append(f"first bar {per['first_bar']} is not the open")
    if per["minutes"] != per["session_minutes"]:
        problems.append(f"{per['minutes']} minutes of {per['session_minutes']}")
    if bad_rows:
        problems.append("rows not (webull, " + EXPECTED_ENDPOINT + ", delay 0.0): "
                        + "; ".join(f"{r['source']}/{r['endpoint']}/{r['delay_minutes']}"
                                    f" x{r['rows']}" for r in bad_rows))
    if delayed_file:
        problems.append("a webull-delayed file exists for the day")
    fig = {"first_bar": per["first_bar"], "first_bar_utc": per["first_bar_utc"],
           "minutes": per["minutes"], "session_minutes": per["session_minutes"],
           "rows": n_rows, "row_groups": rows, "delayed_file": delayed_file,
           **_live_figures(lines, session)}
    if problems:
        return _item("G7", title, FAIL, "; ".join(problems), fig)
    if n_rows < SAMPLE_FLOOR:
        return _item("G7", title, INSUFFICIENT,
                     f"{n_rows} rows (floor {SAMPLE_FLOOR})", fig)
    if (not_live := _not_live("G7", title, fig)) is not None:
        return not_live
    return _item("G7", title, PASS,
                 f"first bar {per['first_bar_utc']} at the open, {per['minutes']} "
                 f"minutes, every row delay 0.0 on {EXPECTED_ENDPOINT}; "
                 f"{_live_note(fig)}", fig)


def gate_g8(facts: LogFacts, session: Session) -> dict[str, Any]:
    title = "Agreement with the chain's live print (reported, no pass bar)"
    if not facts.readable:
        return _log_missing("G8", title, facts)
    lines = sorted((x for x in facts.agree if _in_session(session, x[0])),
                   key=lambda x: x[0])
    if not lines:
        return _item("G8", title, NOT_MEASURED, "no webull_bars_agree line in the session")
    known = [(t, d) for t, d in lines if d is not None]
    unknown = len(lines) - len(known)
    first = lines[0][0]
    far = [{"at": f"{t:%H:%M:%S}", "delta_bp": d} for t, d in known
           if abs(d) > AGREE_LIST_BP and (t - first).total_seconds() >= AGREE_GRACE_S]
    fig: dict[str, Any] = {"lines": len(lines), "unknown_chain_print": unknown,
                           "over_30bp_outside_first_2_min": far}
    dist = summarise([abs(d) for _, d in known])
    fig["abs_delta_bp"] = dist
    if dist["status"] != "ok":
        return _item("G8", title, INSUFFICIENT,
                     f"{len(known)} numeric agreement readings ({unknown} with the "
                     f"chain print unknown, not counted as 0); floor {SAMPLE_FLOOR}", fig)
    return _item("G8", title, REPORTED,
                 f"abs(delta_bp) median {dist['median']:.1f}, p90 {dist['p90']:.1f}, "
                 f"max {dist['max']:.1f} over {dist['n']} cycles ({unknown} unknown); "
                 f"{len(far)} over {AGREE_LIST_BP:g} bp outside the first 2 minutes. "
                 f"No pass bar until a distribution exists (design Q5)", fig)


# ----------------------------------------------------------------- the ledger
def _ro_connect(path: str | Path) -> sqlite3.Connection:
    """The ledger, read-only: ``mode=ro`` in the URI and ``query_only`` on top."""
    uri = Path(path).expanduser().resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0)
    con.execute("PRAGMA query_only = ON")
    return con


def _day_bounds(day: dt.date) -> tuple[str, str]:
    """Text bounds a day early and two late: coarse, and only by the date prefix."""
    return ((day - dt.timedelta(days=1)).isoformat(),
            (day + dt.timedelta(days=2)).isoformat())


def _aware_et(text: str) -> dt.datetime | None:
    try:
        ts = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return ts.astimezone(ET) if ts.tzinfo is not None else None


def read_drive_texts(path: str | Path, session: Session) -> dict[str, Any]:
    """Drive wording from ``decision.rationale`` and ``rejection.detail``.

    A row whose ``as_of`` is naive is counted and skipped, never read as UTC.
    The ET date is decided in Python, because ordering ISO text across offsets
    is how this repository has been wrong three times.
    """
    lo, hi = _day_bounds(session.date)
    texts: list[tuple[dt.datetime, str]] = []
    naive = 0
    con = _ro_connect(path)
    try:
        for sql in ("SELECT as_of, rationale FROM decision WHERE as_of >= ? AND "
                    "as_of < ? AND rationale LIKE '%opening drive%'",
                    "SELECT as_of, detail FROM rejection WHERE as_of >= ? AND "
                    "as_of < ? AND detail LIKE '%opening drive%'"):
            for as_of, text in con.execute(sql, (lo, hi)):
                at = _aware_et(str(as_of))
                if at is None:
                    naive += 1
                elif _in_session(session, at):
                    texts.append((at, text or ""))
    finally:
        con.close()
    return {"texts": texts, "naive_rows_skipped": naive}


def read_health_events(path: str | Path) -> list[tuple[dt.datetime, str]]:
    """Every recorded ``webull_bars`` status transition in the ledger."""
    con = _ro_connect(path)
    try:
        rows = con.execute("SELECT at, status FROM source_health_event "
                           "WHERE source = 'webull_bars' ORDER BY rowid").fetchall()
    finally:
        con.close()
    out = []
    for at, status in rows:
        ts = _aware_et(str(at))
        if ts is not None:
            out.append((ts, str(status)))
    return out


def classify_drive_text(text: str) -> tuple[str, float | None]:
    """``(kind, age_min)``: webull-fire, webull-refusal, other-source, or none."""
    for pattern, kind in ((_REFUSAL, "refusal"), (_FIRE, "fire")):
        m = pattern.search(text)
        if m:
            noun, age = m.group(1), float(m.group(2))
            return (f"webull-{kind}" if noun == DRIVE_BAR_NOUN else f"other-{kind}"), age
    return "unclassified", None


def unnamed_readings_attributable(facts: LogFacts | None, session: Session
                                  ) -> tuple[bool, str]:
    """May a drive reading that names no bar be attributed to Webull's bar?

    Only some of the drive's wording names its bar: a fire ("... on a webull 1m
    bar 1.3 minutes old") and an age refusal do; the below-threshold, cooldown
    and same-signal readings, which are most of a day's rows, never do (measured
    on the ledger of 28 Sep to 1 Oct: 6, 5, 52 and 6 rows named a bar against 282,
    285, 109 and 286 that did not). They are therefore attributed by the session,
    not by their own words, and only when the session shows it: every in-session
    stage line says ``mode=on`` and the log shows no request to the old source.
    A session that cannot show both leaves them unattributed and uncounted.
    """
    if facts is None or not facts.readable:
        return False, "the log was not read, so the session's source cannot be shown"
    modes = {s["mode"] for s in facts.stage if _in_session(session, s["at"])}
    if modes != {"on"}:
        return False, f"the session's stage lines do not all say mode=on (saw {sorted(modes)})"
    asked = [t for t, _ in facts.old_source if _in_session(session, t)]
    if asked:
        return False, f"the old source was asked {len(asked)} time(s) in the session"
    return True, "the session ran mode=on with 0 requests to the old source"


def gate_g9(ledger: Path | None, session: Session,
            facts: LogFacts | None = None) -> dict[str, Any]:
    title = "The drive priced only on Webull's 1-minute bar"
    if ledger is None or not Path(ledger).expanduser().exists():
        return _item("G9", title, NOT_MEASURED, "no ledger to read the drive wording from")
    try:
        got = read_drive_texts(ledger, session)
    except sqlite3.Error as exc:
        return _item("G9", title, NOT_MEASURED, f"the ledger could not be read: {exc}")
    kinds = Counter()
    bad: list[str] = []
    for at, text in got["texts"]:
        kind, age = classify_drive_text(text)
        kinds[kind] += 1
        if kind.startswith("other-"):
            bad.append(f"{at:%H:%M:%S} on a bar that is not Webull's 1-minute bar")
        elif kind == "webull-fire" and (age or 0.0) > DRIVE_BAR_MAX_AGE_MIN:
            bad.append(f"{at:%H:%M:%S} fired on a Webull bar {age:.1f} min old")
    direct = kinds.get("webull-fire", 0) + kinds.get("webull-refusal", 0)
    unnamed = kinds.get("unclassified", 0)
    attributable, how = unnamed_readings_attributable(facts, session)
    judged = direct + (unnamed if attributable else 0)
    fig = {"readings": judged, "by_kind": dict(kinds), "named_webull_bar": direct,
           "name_no_bar": unnamed, "name_no_bar_attributed_to_the_session": attributable,
           "attribution": how, "naive_rows_skipped": got["naive_rows_skipped"],
           "first_bad": bad[:10]}
    if bad:
        return _item("G9", title, FAIL, f"{len(bad)} reading(s): {bad[0]}", fig)
    if direct == 0:
        return _item("G9", title, NOT_MEASURED,
                     f"no drive reading for the day names its bar ({unnamed} name none): the "
                     f"source of a reading is shown by its own wording only on a fire or an "
                     f"age refusal, and a quiet day proves nothing", fig)
    held_back = "" if attributable or not unnamed else (
        f"; {unnamed} reading(s) name no bar and are not counted: {how}")
    if judged < SAMPLE_FLOOR:
        return _item("G9", title, INSUFFICIENT,
                     f"{judged} attributable drive reading(s), none against Webull (floor "
                     f"{SAMPLE_FLOOR}){held_back}", fig)
    return _item("G9", title, PASS,
                 f"{judged} drive readings, none on another source: {direct} name a Webull "
                 f"1m bar of at most {DRIVE_BAR_MAX_AGE_MIN:g} min or are a counted age "
                 f"refusal, {judged - direct} name no bar (below-threshold, cooldown and "
                 f"same-signal wording) and rest on the session alone ({how}){held_back}", fig)


def gate_g10(facts: LogFacts, ledger: Path | None, session: Session) -> dict[str, Any]:
    title = "Ladder: webull_bars healthy, no level change attributable"
    events = [(t, s) for t, s in facts.health] if facts.readable else []
    from_ledger = 0
    if ledger is not None and Path(ledger).expanduser().exists():
        try:
            led = read_health_events(ledger)
            from_ledger = len(led)
            events += led
        except sqlite3.Error:
            pass
    if not facts.readable:
        return _log_missing("G10", title, facts)
    cycles = [c for c in facts.cycles if _in_session(session, c[0])]
    if not events:
        return _item("G10", title, NOT_MEASURED,
                     "no webull_bars status transition in the log or the ledger: its "
                     "state across the session is unknown, not healthy")
    if not cycles:
        return _item("G10", title, NOT_MEASURED, "no in-session cycle line in the log")
    # A cycle is dated by the start its summary prints, to the second; the ledger
    # stamps a transition with the cycle's own ``now``, to the microsecond. Compared
    # raw, an event inside its own cycle's second sorts AFTER that cycle's start and
    # is attributed to the next cycle (WB-D-2-FOLLOW verifier, O-2). Both sides are
    # compared at whole-second resolution. The sort is stable, so two transitions
    # in one second keep their recorded order.
    events = [(t.replace(microsecond=0), s) for t, s in events]
    events.sort(key=lambda e: e[0])
    stamps = [e[0] for e in events]
    healthy = 0
    unobserved = 0
    off: list[tuple[dt.datetime, int]] = []
    for at, level in cycles:
        i = bisect.bisect_right(stamps, at) - 1
        if i < 0:
            unobserved += 1
            off.append((at, level))
        elif events[i][1] == "healthy":
            healthy += 1
        else:
            off.append((at, level))
    at_risk = [t for t, lv in off if lv <= DEGRADED_LEVEL_MAX]
    fig = {"in_session_cycles": len(cycles), "healthy_cycles": healthy,
           "not_healthy_cycles": len(off), "state_unknown_cycles": unobserved,
           "healthy_share": _pct(healthy, len(cycles)),
           "events_from_ledger": from_ledger, "events_from_log": len(facts.health),
           "first_not_healthy": [f"{t:%H:%M:%S}" for t, _ in off[:5]]}
    detail = (f"webull_bars healthy in {fig['healthy_share']} of {len(cycles)} "
              f"in-session cycles (bar {MIN_SHARE_PCT}%)")
    if not _share_ok(healthy, len(cycles)):
        return _item("G10", title, FAIL, detail, fig)
    logged, expected, covered = cycle_coverage(facts, session)
    if not covered:
        return _item("G10", title, INSUFFICIENT,
                     f"{detail}; {_short_note(logged, expected)}", fig)
    if off:
        return _item("G10", title, NOT_MEASURED,
                     f"{detail}, but {len(off)} cycle(s) were not healthy "
                     f"({len(at_risk)} of them at L{DEGRADED_LEVEL_MAX} or lower) and "
                     f"the ladder's reason is not logged, so 'no level change "
                     f"attributable to it' cannot be shown. Read /api/health history "
                     f"for {fig['first_not_healthy'][0]}", fig)
    return _item("G10", title, PASS, f"{detail}; no cycle was impaired by it", fig)


# -------------------------------------------------------------- parquet check
def chain_snapshots(parquet_dir: Path | None, session: Session) -> dict[str, Any]:
    """In-session chain snapshots in the option-book parquet: a cross-check only."""
    if parquet_dir is None or not Path(parquet_dir).expanduser().is_dir():
        return {"status": "not read: no option-book directory"}
    try:
        frame = load_option_book(Path(parquet_dir).expanduser(), session.date,
                                 session.date, columns=["snapshot_ts", "source"])
    except Exception as exc:
        return {"status": f"not read: {type(exc).__name__}: {exc}"}
    if frame.empty:
        return {"status": "not read: no snapshot recorded for the day"}
    seen = frame.drop_duplicates(subset=["snapshot_key"])
    stamps = [t.to_pydatetime().astimezone(ET) for t in seen["snapshot_ts"]
              if getattr(t, "tzinfo", None) is not None]
    return {"status": "read", "snapshots_in_session":
            sum(1 for t in stamps if _in_session(session, t)),
            "snapshots_without_a_zone": len(seen) - len(stamps)}


# ------------------------------------------------------------------- driver
def session_mode(facts: LogFacts, session: Session) -> dict[str, Any]:
    """Which ``TBOT_WEBULL_BARS`` mode the session ran in, from the log alone.

    ``state`` is ``on``, ``mixed``, ``silent`` (the boot line says on and no
    stage line followed), ``off``, ``shadow`` or ``unknown``. Only ``on`` can
    pass. ``off``, ``shadow`` and ``unknown`` mean there is nothing for the gate
    to judge, and ``evaluate`` marks every item NOT MEASURED for them: an off
    session is not a failed ``on`` session, and its figures would be the old
    source's, not Webull's. The stage logs nothing when the mode is ``off``, so
    the boot line (the last one before the close) is what tells ``off`` from a
    log that is missing.
    """
    if not facts.readable:
        return {"status": NOT_MEASURED, "state": "unknown", "modes": {},
                "detail": facts.reason or "the log was not read"}
    modes = Counter(s["mode"] for s in facts.stage if _in_session(session, s["at"]))
    # A restart inside the session is the only way the mode can change under it,
    # and the boot line is the one place that records the new mode.
    session_boots = [m for at, m in facts.boot_modes if _in_session(session, at)]
    observed = set(modes) | set(session_boots)
    if observed == {"shadow"}:
        return {"status": NOT_MEASURED, "state": "shadow", "modes": dict(modes), "detail":
                "the session ran with mode=shadow: it records and decides nothing, so "
                "this is not an 'on' session and there is nothing to judge; every item "
                "is NOT MEASURED"}
    if modes:
        if observed != {"on"}:
            return {"status": FAIL, "state": "mixed", "modes": dict(modes), "detail":
                    f"the session's stage lines say mode {dict(modes)} and its boot "
                    f"lines {session_boots}, not only 'on': a partly shadow or off "
                    f"session cannot pass this gate"}
        return {"status": PASS, "state": "on", "modes": dict(modes),
                "detail": f"all {modes['on']} stage lines say mode=on"}
    boots = sorted(b for b in facts.boot_modes if b[0] < session.close)
    if not boots:
        return {"status": NOT_MEASURED, "state": "unknown", "modes": {}, "detail":
                "no webull_bars: line in the session and no boot line before the close: "
                "the mode of the session cannot be read from this log (a session run "
                "with mode=off, or on a build older than WB-D, logs neither). It is "
                "not an 'on' session as far as this log can show"}
    last_at, last = boots[-1]
    if last == "on":
        return {"status": FAIL, "state": "silent", "modes": {}, "detail":
                f"the boot line at {last_at:%H:%M:%S} says mode=on but the session has "
                f"no webull_bars: line: the stage did not run or did not log"}
    return {"status": NOT_MEASURED, "state": last, "modes": {}, "detail":
            f"the session ran with mode={last} (boot line at {last_at:%H:%M:%S}): "
            f"this is not an 'on' session, so there is nothing to judge and every "
            f"item is NOT MEASURED"}


def evaluate(day: dt.date, *, data_dir: str | Path, log_path: str | Path,
             ledger_path: str | Path | None = None,
             parquet_dir: str | Path | None = None, now: dt.datetime,
             symbol: str = "TSLA") -> dict[str, Any]:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} has no regular session on the exchange calendar")
    data_dir = Path(data_dir).expanduser()
    ledger = None if ledger_path is None else Path(ledger_path).expanduser()
    complete = now >= session.close
    as_of = min(now, dt.datetime.combine(day, dt.time(23, 59, 59), tzinfo=ET))

    facts = parse_log(log_path, day)
    report: dict[str, Any] | None
    why = ""
    try:
        report = build_report(data_dir, as_of=as_of, sessions=1, symbol=symbol)
        if report["sessions"] != [day.isoformat()]:
            report, why = None, f"the recorder reported {report['sessions']}, not {day}"
    except Exception as exc:
        report, why = None, f"the recorded bars could not be read: {type(exc).__name__}: {exc}"
    lines = [] if report is None else serve_lines(BarBook(data_dir), SOURCE, [day])

    items = [
        gate_g1(facts, session), gate_g2(facts, session), gate_g3(report, why),
        gate_g4(report, why, lines, session), gate_g5(report, why, lines, session),
        gate_g6(report, why, facts, session), gate_g7(report, why, session, data_dir, lines),
        gate_g8(facts, session), gate_g9(ledger, session, facts),
        gate_g10(facts, ledger, session),
    ]
    mode = session_mode(facts, session)
    if mode["state"] in ("off", "shadow", "unknown"):
        items = [_item(i["id"], i["title"], NOT_MEASURED, mode["detail"]) for i in items]
    gating = [i for i in items if i["id"] != "G8"]
    blockers = [i["id"] for i in gating if i["status"] != PASS]
    passed = complete and mode["status"] == PASS and not blockers
    if mode["state"] in ("off", "shadow") and complete:
        verdict = (f"NOT AN 'ON' SESSION: {mode['detail']}. It counts toward neither of "
                   f"the two consecutive sessions the gate needs")
    elif not complete:
        verdict = (f"INCOMPLETE: the session ends {session.close:%H:%M} ET and the clock "
                   f"is {now.astimezone(ET):%H:%M}; nothing here is a gate result")
    elif passed:
        verdict = ("THIS SESSION PASSES. The gate needs two consecutive full 'on' sessions "
                   "that pass; a pass proves the feed behaved this day, not a statistical "
                   "result")
    else:
        why_not = ([f"session mode {mode['status']}"] if mode["status"] != PASS else []) \
            + [f"{i['id']} {i['status']}" for i in gating if i["status"] != PASS]
        verdict = "THIS SESSION DOES NOT PASS: " + ", ".join(why_not)
    logged, expected, covered = cycle_coverage(facts, session)
    option_book = chain_snapshots(None if parquet_dir is None else Path(parquet_dir), session)
    if option_book.get("status") == "read":
        # A witness to the log, never a verdict: the chain's snapshots are written by
        # the same loop, so a log that shows far fewer cycles than the book holds is a
        # truncated or rotated log, and the operator should look there first.
        seen = option_book["snapshots_in_session"]
        option_book["log_cycles"] = logged
        option_book["agrees_with_log"] = abs(seen - logged) * 100 <= 5 * expected
    return {
        "date": day.isoformat(), "symbol": symbol,
        "session": {"open": f"{session.open:%H:%M}", "close": f"{session.close:%H:%M}",
                    "minutes": session.minutes, "complete": complete,
                    "cycles_logged": logged, "cycles_covered": covered,
                    "as_of": as_of.isoformat()},
        "mode": mode, "items": items,
        "overall": {"passes": passed, "verdict": verdict, "blockers": blockers,
                    "needs": "two consecutive full 'on' sessions that pass"},
        "inputs": {
            "log": {"path": facts.path, "readable": facts.readable,
                    "reason": facts.reason, "day_lines": facts.day_lines,
                    "in_session_cycles": sum(1 for c in facts.cycles
                                             if _in_session(session, c[0]))},
            "bars": {"data_dir": str(data_dir),
                     "serve_lines": None if report is None else report["serve_lines"],
                     "unreadable_lines": None if report is None
                     else report["unreadable_lines"], "reason": why},
            "ledger": {"path": None if ledger is None else str(ledger),
                       "opened": "mode=ro"},
            "option_book": option_book,
        },
    }


def render(result: dict[str, Any]) -> str:
    s = result["session"]
    out = [f"WB-D live-bars gate  {result['date']}  {result['symbol']}  "
           f"session {s['open']}-{s['close']} ET "
           f"({'complete' if s['complete'] else 'NOT complete'}, "
           f"{s['cycles_logged']} of {s['minutes']} cycles logged)",
           f"session mode   {result['mode']['status']:<13} {result['mode']['detail']}", ""]
    for i in result["items"]:
        out.append(f"{i['id']:<4} {i['status']:<13} {i['title']}")
        out.append(f"     {i['detail']}")
    ins = result["inputs"]
    out += ["", f"log: {ins['log']['day_lines']} dated lines of the day, "
                f"{ins['log']['in_session_cycles']} in-session cycles"
                + ("" if ins["log"]["readable"] else f" ({ins['log']['reason']})"),
            f"option book cross-check: {ins['option_book']}",
            "", result["overall"]["verdict"]]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("date", help="the Eastern market date, YYYY-MM-DD")
    ap.add_argument("--data-dir", default="~/.trading-bot")
    ap.add_argument("--log", default=str(_HERE.parent / "logs" / "tbot.err.log"))
    ap.add_argument("--ledger", default=None,
                    help="default: <data-dir>/tbot.sqlite3, opened read-only")
    ap.add_argument("--parquet-dir", default=None, help="default: <data-dir>/parquet")
    ap.add_argument("--symbol", default="TSLA")
    ap.add_argument("--now", default=None, help="an ISO timestamp with a zone; default now")
    ap.add_argument("--out", default=None, help="write the JSON result here (only)")
    args = ap.parse_args(argv)
    try:
        day = dt.date.fromisoformat(args.date)
    except ValueError:
        print("the date must be YYYY-MM-DD", file=sys.stderr)
        return 2
    if args.now is None:
        now = dt.datetime.now(dt.UTC)
    else:
        try:
            now = dt.datetime.fromisoformat(args.now)
        except ValueError:
            now = None
        if now is None or now.tzinfo is None:
            print("--now must be an ISO timestamp with a timezone", file=sys.stderr)
            return 2
    data_dir = Path(args.data_dir).expanduser()
    ledger = Path(args.ledger).expanduser() if args.ledger else data_dir / "tbot.sqlite3"
    parquet = Path(args.parquet_dir).expanduser() if args.parquet_dir else data_dir / "parquet"
    try:
        result = evaluate(day, data_dir=data_dir, log_path=args.log, ledger_path=ledger,
                          parquet_dir=parquet, now=now, symbol=args.symbol)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(render(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2, default=str) + "\n")
    return 0 if result["overall"]["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
