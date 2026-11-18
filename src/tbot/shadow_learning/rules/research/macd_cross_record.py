"""The MACD-cross hit-rate record (LEARNING-LOOP T1.5; group G12, 17 Nov 2026).

**What it is.** How often the desk's ``macd_cross`` signal was right about the stock over a stated
horizon, counted from the recorded bars, with the count beside it. Nothing else.

* It has **no slot**, spends **no judgement** and is **never a rule or a pass**: no stage, no
  p value, no retirement, no promotion reads it. It is reported in the nightly report as one more
  key, ``macd_cross_record``, and the contract's keys are unchanged.
* Below 30 windows (the repository's floor, ``tbot.learning.evidence.MIN_INDEPENDENT``) it reads
  **insufficient** and shows no rate. Above that and short of about 4,000 windows it reads
  **undecided**. The record always says the smallest effect its count could have detected.

**The signal.** ``lab_signals.macd_cross`` through ``interpret.desk_signal_reading``, the same call
the ``signal_desk@base`` control makes: a fresh MACD histogram crossover on the closed five-minute
chart, read the way the live chart is read (``read_regime``, source webull). The chart at each bar
is read from the bars up to and including that bar and nothing after it.

**One window.** The cross prints when its bar closes, and the fill is on the next bar (CLAUDE.md
section 5: signals fire on a bar's close and fill on the next). So:

* the entry reference is the **open of the bar after** the signal bar;
* the exit reference is the **close of the bar that ends one horizon after the signal**
  (60 minutes by default: the live desk's own hold limit, a stated choice and not a fitted one);
* the cross is **right** when the stock moved the cross's way (up for up, down for down) between
  the two; **wrong** when it moved the other way; a **tie** when it did not move, counted in
  neither;
* a window that would run past the session's close, or that lacks the entry or the exit bar, is
  **unresolved**: not scored, never read as a miss or a zero, never carried into the next day;
* a cross that fires inside an earlier window is **overlapped** and not counted: two crosses an
  hour apart or less are one stretch of tape, not two observations. The count is of windows that
  do not overlap.

**Against chance.** A stock that rises in most hours makes up-crosses look right. The record
carries the share of **all** bars from which the stock rose over the same window (the base rate),
and states the hit rate a signal with no skill would have had, given the sides of the crosses it
took (``chance_hit_rate``). It is a description, not a test.

**Why it never decides.** The record is read every night and nothing here corrects for repeated
looks, so an interval that misses chance decides nothing. The only claims it makes are the count,
the rate against chance, the smallest effect that count could detect, and how many windows would be
needed to tell a 2 point edge from chance (about 4,000).

**Honest gaps, said in the record.** A session with no chain recording is not replayed and so is not
counted (``sessions_without_record`` counts the ones replayed before this record existed). A chart
that cannot be read (fewer than 200 five-minute bars) yields no crosses and says how many bars were
read. A bar that is missing is a hole, never interpolated.

**The four things.** *Writer:* ``nightly._process_session`` stores one ``session_record`` per
replayed session in the session's ``notes_json`` (loop database). *Reader:* ``nightly._write_report``
sums them with :func:`summarise` into the report's ``macd_cross_record`` key. *Restart:* the records
live in the loop database; nothing is held in memory. *Venue:* none. The module reads bars passed in
and writes nothing.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.compute.regime import MIN_BARS, read_regime
from tbot.data.bars import Bar, BarSeries
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute import macd_rsi
from tbot.shadow_learning.rules import bases, interpret, stats

__all__ = [
    "ALPHA_ONE_SIDED", "HORIZON_MINUTES", "MIN_WINDOWS", "OUTCOMES", "POWER", "SETTLE_EDGE",
    "STATUSES", "CrossWindow", "base_moves", "cross_events", "score_windows", "session_record",
    "summarise", "windows_to_settle",
]

HORIZON_MINUTES = 60
"""How long a window lasts: one hour, the live desk's hold limit (``max_hold_hours``). Stated, not
fitted: no horizon was tried against another."""
BAR = dt.timedelta(minutes=5)
MIN_WINDOWS = MIN_INDEPENDENT
"""Under this many windows the record shows no rate (CLAUDE.md section 5: thirty observations)."""
SETTLE_EDGE = 0.02
"""The edge the record says it would take about 4,000 windows to settle: two points of hit rate."""
ALPHA_ONE_SIDED = 0.05
POWER = 0.80
Z_95 = 1.96

OUTCOMES = ("hit", "miss", "tie", "unresolved", "overlapped")
STATUSES = ("insufficient", "undecided", "enough_windows")

LABEL = ("record only: no slot, no rule, no judgement, not a pass. How often the desk's macd_cross "
         "signal was right about the stock; counted from the bars, never graded")
WINDOW_RULE = (
    "a cross prints when its five-minute bar closes; the entry reference is the open of the next "
    "bar and the exit reference is the close of the bar that ends an hour after the signal (60 "
    "minutes); right = the stock moved the cross's way, a tie counts for neither; a window past "
    "the session's close or missing a bar is unresolved; a cross inside an earlier window is "
    "overlapped and not counted")


@dataclass(frozen=True)
class CrossWindow:
    """One cross and what became of its window."""

    signal_bar: dt.datetime
    """The OPEN of the five-minute bar the cross printed on (Eastern, aware)."""
    at: dt.datetime
    """The instant the signal fires: that bar's close."""
    direction: str
    outcome: str
    entry: float | None = None
    exit: float | None = None
    why: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"at": self.at.astimezone(dt.UTC).isoformat(), "direction": self.direction,
                "outcome": self.outcome, "entry": self.entry, "exit": self.exit, "why": self.why}


def _require_aware(when: dt.datetime, name: str) -> None:
    if when.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")


# ------------------------------------------------------------------------------ the events
def cross_events(five_bars: Sequence[Bar], *, session: dt.date, symbol: str = "TSLA",
                 config: Mapping[str, Any] | None = None) -> list[tuple[dt.datetime, str]]:
    """The bars of ``session`` on which the desk's ``macd_cross`` signal fires, oldest first, as
    ``(bar open, direction)``.

    ``five_bars`` are closed five-minute bars, oldest first, with the history the chart needs
    before the session (200 bars). The chart at a bar is read from the bars up to and including it
    and read as of its close, so a later bar cannot change an earlier event. A session that is not
    a trading day, or a chart that cannot be read, gives no event.
    """
    when = session_for(session)
    if when is None:
        return []
    plain = bases.config_for(None) if config is None else config
    bars = sorted(five_bars, key=lambda b: b.ts)
    out: list[tuple[dt.datetime, str]] = []
    for i, bar in enumerate(bars):
        if not bar.is_regular_session or bar.ts.astimezone(ET).date() != session:
            continue
        regime = read_regime(BarSeries(symbol, "5m", bars[: i + 1]), now=bar.ts + BAR,
                             source="webull")
        reading = interpret.desk_signal_reading("macd_cross", regime, plain)
        if reading is not None and reading.direction in ("up", "down"):
            out.append((bar.ts.astimezone(ET), reading.direction))
    return out


# ------------------------------------------------------------------------------ the windows
def _ends(bars_by_ts: Mapping[dt.datetime, Bar], opened: dt.datetime, horizon: dt.timedelta,
          close: dt.datetime) -> tuple[float | None, float | None, str | None]:
    """``(entry, exit, why_not)`` of the window of a cross on the bar that opened at ``opened``."""
    fire = opened + BAR
    if fire + horizon > close:
        return None, None, "the window runs past the session's close"
    entry_bar = bars_by_ts.get(fire)
    exit_bar = bars_by_ts.get(fire + horizon - BAR)
    if entry_bar is None:
        return None, None, "the bar after the signal is missing"
    if exit_bar is None:
        return entry_bar.open, None, "the bar that ends the window is missing"
    return entry_bar.open, exit_bar.close, None


def score_windows(bars: Sequence[Bar], events: Sequence[tuple[dt.datetime, str]], *,
                  session: dt.date, horizon_minutes: int = HORIZON_MINUTES) -> list[CrossWindow]:
    """Score each event's window (see the module docstring), oldest first.

    An event inside an earlier event's window is ``overlapped`` (an unresolved window still
    occupies its time). ``bars`` are closed five-minute bars; a missing one is a hole and the
    window is unresolved.
    """
    when = session_for(session)
    if when is None:
        raise ValueError(f"{session} is not a trading session")
    horizon = dt.timedelta(minutes=horizon_minutes)
    by_ts = {b.ts.astimezone(ET): b for b in bars}
    out: list[CrossWindow] = []
    window_end: dt.datetime | None = None
    for opened, direction in sorted(events):
        opened = opened.astimezone(ET)
        fire = opened + BAR
        if window_end is not None and fire < window_end:
            out.append(CrossWindow(opened, fire, direction, "overlapped", why="inside an "
                                   "earlier window"))
            continue
        window_end = fire + horizon
        entry, exit_, why = _ends(by_ts, opened, horizon, when.close.astimezone(ET))
        if why is not None or entry is None or exit_ is None:
            out.append(CrossWindow(opened, fire, direction, "unresolved", entry, exit_, why))
        elif exit_ == entry:
            out.append(CrossWindow(opened, fire, direction, "tie", entry, exit_))
        else:
            right = (exit_ > entry) == (direction == "up")
            out.append(CrossWindow(opened, fire, direction, "hit" if right else "miss", entry,
                                   exit_))
    return out


def base_moves(bars: Sequence[Bar], *, session: dt.date,
               horizon_minutes: int = HORIZON_MINUTES) -> dict[str, int]:
    """How the stock moved over the same window from EVERY bar of the session that has one:
    ``{"up", "down", "tie"}``. The base rate a cross is compared with. A bar whose window is
    unresolved is not counted (unknown is not a tie)."""
    when = session_for(session)
    if when is None:
        return {"up": 0, "down": 0, "tie": 0}
    horizon = dt.timedelta(minutes=horizon_minutes)
    close = when.close.astimezone(ET)
    by_ts = {b.ts.astimezone(ET): b for b in bars}
    counts = {"up": 0, "down": 0, "tie": 0}
    for ts, bar in sorted(by_ts.items()):
        if not bar.is_regular_session or ts.date() != session:
            continue
        entry, exit_, why = _ends(by_ts, ts, horizon, close)
        if why is not None or entry is None or exit_ is None:
            continue
        counts["tie" if exit_ == entry else ("up" if exit_ > entry else "down")] += 1
    return counts


# ------------------------------------------------------------------------- one session's record
def session_record(one_minute: Sequence[Bar], *, session: dt.date, cutoff: dt.datetime,
                   horizon_minutes: int = HORIZON_MINUTES, symbol: str = "TSLA"
                   ) -> dict[str, Any]:
    """The record of one session as plain JSON, from the final one-minute bars known at ``cutoff``.

    Never raises for the data (a failure is the ``error`` field and no crosses, so the nightly
    goes on and the summary says one session could not be read); a naive ``cutoff`` is a
    programming error and does raise.
    """
    _require_aware(cutoff, "cutoff")
    base: dict[str, Any] = {
        "session": session.isoformat(), "horizon_minutes": horizon_minutes, "bars_read": 0,
        "crosses": [], "base": {"up": 0, "down": 0, "tie": 0}, "note": None, "error": None}
    try:
        five = macd_rsi.closed_five_minute_bars(list(one_minute), cutoff)
        base["bars_read"] = len(five)
        if len(five) < MIN_BARS:
            base["note"] = (f"{len(five)} five-minute bars read; the chart needs {MIN_BARS} to "
                            "converge, so no cross could be read")
            return base
        events = cross_events(five, session=session, symbol=symbol)
        windows = score_windows(five, events, session=session, horizon_minutes=horizon_minutes)
        base["crosses"] = [w.to_json() for w in windows]
        base["base"] = base_moves(five, session=session, horizon_minutes=horizon_minutes)
    except Exception as exc:                          # a failing record is stated, not raised
        base.update(crosses=[], base={"up": 0, "down": 0, "tie": 0},
                    error=f"{type(exc).__name__}: {exc}")
    return base


# --------------------------------------------------------------------------------- the summary
def windows_to_settle(edge: float = SETTLE_EDGE, *, alpha_one_sided: float = ALPHA_ONE_SIDED,
                      power: float = POWER) -> int:
    """The fewest windows whose smallest detectable edge (``stats.smallest_detectable_effect`` with
    a hit rate's worst-case spread of 0.5) is at or under ``edge``. About 4,000 for two points."""
    if not 0.0 < edge < 0.5:
        raise ValueError(f"the edge {edge!r} must be between 0 and 0.5 (a hit rate's own units)")

    def smallest(n: int) -> float:
        return stats.smallest_detectable_effect(
            0.5, n, alpha_one_sided=alpha_one_sided, power=power).effect

    lo, hi = 2, 4
    while smallest(hi) > edge:
        lo, hi = hi, hi * 2
        if hi > 10_000_000:
            raise ValueError("no sensible number of windows settles that edge")
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if smallest(mid) > edge:
            lo = mid
        else:
            hi = mid
    return hi


def _clean(row: Mapping[str, Any]) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]]:
    crosses = row.get("crosses")
    base = row.get("base")
    if not isinstance(crosses, list) or not isinstance(base, Mapping):
        raise ValueError(f"a macd_cross session record is malformed: {sorted(row)}")
    for cross in crosses:
        if cross.get("outcome") not in OUTCOMES or cross.get("direction") not in ("up", "down"):
            raise ValueError(f"a macd_cross window is malformed: {cross!r}")
    return base, crosses


def summarise(records: Sequence[Mapping[str, Any] | None], *,
              horizon_minutes: int = HORIZON_MINUTES) -> dict[str, Any]:
    """The report's ``macd_cross_record`` from the per-session records (``None`` is a session
    replayed before the record existed). Raises ``ValueError`` for a malformed record."""
    sessions = failed = without = other = 0
    counts = {o: 0 for o in OUTCOMES}
    by_side = {"up": {"windows": 0, "hits": 0}, "down": {"windows": 0, "hits": 0}}
    base_up = base_down = 0
    for row in records:
        if row is None:
            without += 1
            continue
        if row.get("error"):
            failed += 1
            continue
        if row.get("horizon_minutes") != horizon_minutes:
            other += 1
            continue
        base, crosses = _clean(row)
        sessions += 1
        base_up += int(base.get("up", 0))
        base_down += int(base.get("down", 0))
        for cross in crosses:
            counts[cross["outcome"]] += 1
            if cross["outcome"] in ("hit", "miss"):
                side = by_side[cross["direction"]]
                side["windows"] += 1
                side["hits"] += cross["outcome"] == "hit"
    hits, misses = counts["hit"], counts["miss"]
    n = hits + misses
    need = windows_to_settle()
    out: dict[str, Any] = {
        "label": LABEL, "signal": "lab_signals.macd_cross (the signal desk's own), read on the "
        "closed five-minute chart", "horizon_minutes": horizon_minutes,
        "window_rule": WINDOW_RULE, "sessions": sessions, "sessions_without_record": without,
        "sessions_with_an_error": failed, "sessions_other_horizon": other,
        "crosses": sum(counts.values()), "windows": n, "hits": hits, "misses": misses,
        "ties": counts["tie"], "unresolved": counts["unresolved"],
        "overlapped": counts["overlapped"], "up": by_side["up"], "down": by_side["down"],
        "floor": MIN_WINDOWS, "hit_rate": None, "interval_95": None, "chance_hit_rate": None,
        "base_up_rate": None, "smallest_detectable_effect": None,
        "windows_to_settle": {"effect": SETTLE_EDGE, "windows": need,
                              "alpha_one_sided": ALPHA_ONE_SIDED, "power": POWER},
    }
    if base_up + base_down > 0:
        out["base_up_rate"] = base_up / (base_up + base_down)
    if n >= 2:
        eff = stats.smallest_detectable_effect(0.5, n, alpha_one_sided=ALPHA_ONE_SIDED,
                                               power=POWER)
        out["smallest_detectable_effect"] = {
            "points": eff.effect, "windows": n, "alpha_one_sided": ALPHA_ONE_SIDED,
            "power": POWER, "t_alpha": eff.t_alpha, "t_power": eff.t_power,
            "spread": "worst case: a hit rate's standard deviation at 0.5"}
    if n < MIN_WINDOWS:
        out["status"] = "insufficient"
        out["reads"] = (f"insufficient: {n} windows, floor {MIN_WINDOWS}. The count is shown; no "
                        "rate is.")
        return out
    out["hit_rate"] = hits / n
    lo, hi = stats.wilson_interval(hits, n, z=Z_95)
    out["interval_95"] = [lo, hi]
    if out["base_up_rate"] is not None:
        up, down = by_side["up"]["windows"], by_side["down"]["windows"]
        out["chance_hit_rate"] = (up * out["base_up_rate"] + down * (1 - out["base_up_rate"])) / n
    edge_text = ""
    if out["smallest_detectable_effect"] is not None:
        edge_text = (f" It could have detected an edge of "
                     f"{out['smallest_detectable_effect']['points'] * 100:.1f} points.")
    if n < need:
        out["status"] = "undecided"
        out["reads"] = (
            f"undecided: {hits} right of {n} windows.{edge_text} Telling a "
            f"{SETTLE_EDGE * 100:.0f} point edge from chance takes about {need:,} windows. The "
            "interval is not corrected for the nightly looks and decides nothing; this record is "
            "no rule and not a pass.")
    else:
        out["status"] = "enough_windows"
        out["reads"] = (
            f"{hits} right of {n} windows.{edge_text} The count has reached the size that can "
            f"tell a {SETTLE_EDGE * 100:.0f} point edge from chance ({need:,}). The interval is "
            "a description: this record is still no rule and not a pass, and nothing reads it.")
    return out
