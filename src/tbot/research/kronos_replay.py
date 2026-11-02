"""The Kronos shadow signal's OFFLINE, point-in-time-gated walk-forward backtest.

Never imported by ``tbot.app``: this is a research script, run by hand, exactly like
``tbot.research.option_book_replay`` -- it decides nothing live and places no order.

**How it avoids inventing an edge.**

* **Point-in-time, reusing the production code path.** Every forecast call goes
  through ``tbot.compute.kronos_forecast.forecast`` -- the SAME function the (not yet
  wired-in) live watcher would call -- so this replay exercises the real point-in-time
  gate, not a separate, possibly looser copy of it.
* **Non-overlapping scoring windows.** For a given horizon ``h`` minutes, a session's
  candidate forecast instants are spaced exactly ``h`` minutes apart, so no two scored
  outcome periods share a minute. Overlapping windows would count the same few real
  minutes many times as if they were independent observations -- CLAUDE.md section 5's
  own warning, and the reason a naive "step by 1 minute" design was not used.
* **Signals fire on a bar's close, filled on data strictly before it.** Already
  enforced inside ``forecast()`` itself (see its own docstring and
  ``tests/test_kronos_forecast_point_in_time.py``); this script adds nothing on top
  except choosing WHICH instants to ask about.
* **Graded only once the full outcome window has resolved.** Every window used here
  is already fully in the past (this machine's own recorded tape), so grading never
  runs ahead of a horizon that has not yet closed -- the live watcher's own
  ``_grade_due`` enforces the same rule for the record-only cycle.
* **A sample floor, not a percentage below it.** Fewer than ``MIN_OBSERVATIONS``
  (30) graded, non-overlapping windows for a horizon reports ``INSUFFICIENT``, never
  a win rate.
* **Degraded periods excluded, as an honest, measurable proxy.** The live
  capability-ladder's own minute-by-minute history
  (``tbot.ops.health.CapabilityLadder.history``) is in-memory only and is not
  persisted to disk in a form this offline script can read without booting the whole
  application. Rather than skip the exclusion, this script measures something
  directly from the SAME recorded tape it already has: a trading day whose recorded
  1-minute bar count is below :data:`DEGRADED_DAY_COVERAGE_FLOOR` of that day's
  expected regular-session minute count (``tbot.market_calendar.Session.minutes``) is
  excluded wholesale -- a day with that many gaps was not a day the bot was reliably
  recording, whatever the ladder itself said. This is stated here, in the script's
  own output, and in ``docs/kronos-shadow.md`` as a narrower, honest proxy, not a
  read of the real capability ladder.
* **A compute budget, not a guess at one.** A forecast call costs about a second on
  a warmed-up Apple-silicon GPU (measured directly on this machine: ``load_predictor``
  under 3s, one ``forecast()`` call 1.2-1.7s). Asking every possible non-overlapping
  window for 22 days of 1-minute bars at a 5-minute horizon is in the thousands of
  calls -- tens of minutes, not the "stop once you have one honest number" this task
  was time-boxed to. ``--max-windows-per-horizon`` (default 200) takes an EVENLY
  SPACED subsample of the full, already non-overlapping candidate list, so the
  reported sample still spans the whole 22-day range rather than only its first hour.

**Only 5- and 15-minute horizons.** Only 22 trading days of local 1-minute TSLA bar
history exist (``docs/audit/research/kronos-integration.md`` section 5.2); a
multi-week forecast horizon cannot be honestly judged from that, and this script does
not attempt one.

Usage::

    .venv-kronos/bin/python -m tbot.research.kronos_replay \\
        --bars-dir /path/to/a/COPY/of/the/bar/files \\
        --out docs/kronos-shadow.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.compute.kronos_forecast import MIN_CONTEXT_BARS, forecast
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook

__all__ = [
    "DEFAULT_HORIZONS",
    "DEFAULT_MAX_WINDOWS_PER_HORIZON",
    "DEGRADED_DAY_COVERAGE_FLOOR",
    "MIN_OBSERVATIONS",
    "HorizonReport",
    "WindowOutcome",
    "degraded_days",
    "non_overlapping_windows",
    "run_replay",
    "score_window",
]

ONE_MINUTE = dt.timedelta(minutes=1)
DEFAULT_HORIZONS: tuple[int, ...] = (5, 15)
DEFAULT_MAX_WINDOWS_PER_HORIZON = 200
DEGRADED_DAY_COVERAGE_FLOOR = 0.90
"""A day with fewer than 90% of its expected regular-session 1-minute bars recorded
is excluded wholesale (see the module docstring: a measurable, honest proxy for the
live capability ladder's own degraded-period flag, which this offline script cannot
read from disk)."""

MIN_OBSERVATIONS = 30
"""CLAUDE.md section 5: "thirty observations minimum, and a statistic below it is
reported as insufficient, never as a finding." Applied here per horizon."""


@dataclass(frozen=True)
class WindowOutcome:
    forecast_at: dt.datetime
    horizon_minutes: int
    predicted_direction: str | None
    predicted_close_pct: float | None
    actual_direction: str
    actual_close_pct: float
    error: str | None


@dataclass(frozen=True)
class HorizonReport:
    horizon_minutes: int
    n_candidate_windows: int
    n_graded: int
    n_excluded_degraded: int
    n_errored: int
    direction_right_pct: float | None
    miss_pct_mean: float | None
    miss_pct_median: float | None
    lazy_direction_right_pct: float | None
    lazy_miss_pct_mean: float | None
    insufficient: bool


def load_full_tape(bars_dir: str | Path, *, symbol: str = "TSLA", source: str = "webull",
                   sessions: int = 60) -> list[Bar]:
    """Every point-in-time settled 1-minute bar in ``bars_dir`` (a COPY of the real bar
    files -- never the live ``~/.trading-bot`` directory, per this build's own
    instructions), oldest first, via ``BarBook.load_bars`` -- the project's own,
    tested parser, not a second one written for this script."""
    book = BarBook(bars_dir)
    as_of = dt.datetime.now(ET)
    return book.load_bars(symbol, "1m", source, as_of=as_of, sessions=sessions)


def degraded_days(bars: list[Bar], *, floor: float = DEGRADED_DAY_COVERAGE_FLOOR
                  ) -> dict[dt.date, float]:
    """``{day: coverage}`` for every day below ``floor``, where ``coverage`` is the
    recorded regular-session bar count divided by that day's expected minute count."""
    by_day: dict[dt.date, int] = {}
    for b in bars:
        if b.is_regular_session:
            by_day[b.ts.date()] = by_day.get(b.ts.date(), 0) + 1
    out: dict[dt.date, float] = {}
    for day, count in by_day.items():
        session = session_for(day)
        if session is None or session.minutes <= 0:
            continue
        coverage = count / session.minutes
        if coverage < floor:
            out[day] = coverage
    return out


def non_overlapping_windows(bars: list[Bar], horizon_minutes: int, *,
                            excluded_days: frozenset[dt.date] = frozenset()
                            ) -> list[dt.datetime]:
    """Candidate forecast instants, one trading day at a time, spaced exactly
    ``horizon_minutes`` apart within that day's regular session, so no two windows'
    SCORING periods ([t, t+horizon]) share a minute. The lookback CONTEXT each window
    uses is free to overlap the previous window's -- only the scored outcome periods
    must not.

    A window is only offered when: it has at least :data:`MIN_CONTEXT_BARS` of
    context available earlier in the tape, its scoring period ends at or before that
    day's regular close (CLAUDE.md section 1: a session's own calendar, not a
    guessed 16:00), and the resolving bar at ``t + horizon_minutes`` is actually on
    the tape (the market was open and the bot was recording).
    """
    by_ts = {b.ts: b for b in bars}
    by_day: dict[dt.date, list[Bar]] = {}
    for b in bars:
        if b.is_regular_session:
            by_day.setdefault(b.ts.date(), []).append(b)
    out: list[dt.datetime] = []
    step = dt.timedelta(minutes=horizon_minutes)
    for day in sorted(by_day):
        if day in excluded_days:
            continue
        session = session_for(day)
        if session is None:
            continue
        day_bars = sorted(by_day[day], key=lambda b: b.ts)
        if len(day_bars) < MIN_CONTEXT_BARS:
            continue
        # Start once MIN_CONTEXT_BARS bars of THIS day's own session exist, so every
        # window in the report has at minimum this day's own opening bars as context
        # (it may also have prior days' bars; `forecast()` takes up to
        # DEFAULT_MAX_CONTEXT of whatever is point-in-time available).
        first_t0 = day_bars[MIN_CONTEXT_BARS - 1].ts + ONE_MINUTE
        t0 = first_t0
        while t0 + step <= session.close:
            target = t0 + step
            if target in by_ts:
                out.append(t0)
            t0 = t0 + step
    return out


def _subsample(windows: list[dt.datetime], max_n: int) -> list[dt.datetime]:
    if max_n <= 0 or len(windows) <= max_n:
        return windows
    stride = len(windows) / max_n
    picked = []
    i = 0.0
    while len(picked) < max_n and int(i) < len(windows):
        picked.append(windows[int(i)])
        i += stride
    return picked


def score_window(bars: list[Bar], t0: dt.datetime, horizon_minutes: int, *,
                 predictor: Any, by_ts: dict[dt.datetime, Bar]) -> WindowOutcome | None:
    """One forecast, scored against the real recorded bar. ``None`` when the
    forecast itself reported an error (never scored, counted separately)."""
    reading = forecast(bars, now=t0, horizon_minutes=horizon_minutes, predictor=predictor)
    if reading.error is not None:
        return WindowOutcome(forecast_at=t0, horizon_minutes=horizon_minutes,
                             predicted_direction=None, predicted_close_pct=None,
                             actual_direction="", actual_close_pct=float("nan"),
                             error=reading.error)
    last_close = by_ts[reading.context_to].close if reading.context_to in by_ts else None
    target = reading.context_to + dt.timedelta(minutes=horizon_minutes)
    resolving = by_ts.get(target)
    if last_close is None or resolving is None or not last_close:
        return WindowOutcome(forecast_at=t0, horizon_minutes=horizon_minutes,
                             predicted_direction=reading.predicted_direction,
                             predicted_close_pct=reading.predicted_close_pct,
                             actual_direction="", actual_close_pct=float("nan"),
                             error="no resolving bar")
    actual_pct = (resolving.close - last_close) / last_close * 100.0
    actual_dir = "up" if actual_pct > 0.0 else "down" if actual_pct < 0.0 else "flat"
    return WindowOutcome(forecast_at=t0, horizon_minutes=horizon_minutes,
                         predicted_direction=reading.predicted_direction,
                         predicted_close_pct=reading.predicted_close_pct,
                         actual_direction=actual_dir, actual_close_pct=actual_pct, error=None)


def _report(outcomes: list[WindowOutcome], n_candidates: int, n_excluded: int,
           horizon: int) -> HorizonReport:
    errored = [o for o in outcomes if o.error is not None]
    graded = [o for o in outcomes if o.error is None]
    n = len(graded)
    if n == 0:
        return HorizonReport(horizon, n_candidates, 0, n_excluded, len(errored),
                             None, None, None, None, None, True)
    direction_hits = sum(1 for o in graded if o.predicted_direction == o.actual_direction)
    misses = [abs(o.predicted_close_pct - o.actual_close_pct) for o in graded
             if o.predicted_close_pct is not None]
    lazy_hits = sum(1 for o in graded if o.actual_direction == "flat")
    lazy_misses = [abs(o.actual_close_pct) for o in graded]
    insufficient = n < MIN_OBSERVATIONS
    return HorizonReport(
        horizon_minutes=horizon, n_candidate_windows=n_candidates, n_graded=n,
        n_excluded_degraded=n_excluded, n_errored=len(errored),
        direction_right_pct=None if insufficient else 100.0 * direction_hits / n,
        miss_pct_mean=None if insufficient or not misses else statistics.mean(misses),
        miss_pct_median=None if insufficient or not misses else statistics.median(misses),
        lazy_direction_right_pct=None if insufficient else 100.0 * lazy_hits / n,
        lazy_miss_pct_mean=None if insufficient or not lazy_misses else
                           statistics.mean(lazy_misses),
        insufficient=insufficient)


def run_replay(bars_dir: str | Path, *, predictor_factory, horizons: tuple[int, ...] = DEFAULT_HORIZONS,
              max_windows_per_horizon: int = DEFAULT_MAX_WINDOWS_PER_HORIZON,
              sessions: int = 60) -> tuple[list[HorizonReport], dict[str, Any]]:
    """Returns ``(reports, meta)``. ``meta`` carries the tape span, the excluded days
    and why, and the device the predictor reported -- everything the output doc needs
    to state plainly, per this build's own instructions."""
    bars = load_full_tape(bars_dir, sessions=sessions)
    if not bars:
        raise RuntimeError(f"no point-in-time TSLA bars found under {bars_dir}")
    by_ts = {b.ts: b for b in bars}
    bad_days = degraded_days(bars)
    predictor = predictor_factory()
    reports = []
    for horizon in horizons:
        candidates = non_overlapping_windows(bars, horizon, excluded_days=frozenset(bad_days))
        sample = _subsample(candidates, max_windows_per_horizon)
        outcomes = [score_window(bars, t0, horizon, predictor=predictor, by_ts=by_ts)
                   for t0 in sample]
        reports.append(_report(outcomes, len(candidates), len(bad_days), horizon))
    meta = {
        "n_days_on_disk": len({b.ts.date() for b in bars}),
        "span_from": bars[0].ts, "span_to": bars[-1].ts, "n_bars_total": len(bars),
        "degraded_days": {d.isoformat(): round(c, 3) for d, c in sorted(bad_days.items())},
        "device": getattr(predictor, "device", "unknown"),
    }
    return reports, meta


def write_report_md(path: str | Path, reports: list[HorizonReport], meta: dict[str, Any]) -> None:
    lines = [
        "# Kronos shadow signal: walk-forward backtest",
        "",
        f"Run at {dt.datetime.now(ET).isoformat()}. Offline, read-only. No order was",
        "placed; this script is never imported by the live application.",
        "",
        "**NOT CLAIMED: any trading edge, any profit.** This measures a 5- and/or",
        "15-minute-ahead candle forecast only, over 22 trading days of one ticker.",
        "It says nothing about a multi-week horizon, which cannot be honestly",
        "tested from the history that exists (see",
        "`docs/audit/research/kronos-integration.md` section 5.2).",
        "",
        "## Data",
        "",
        f"- {meta['n_bars_total']} point-in-time settled 1-minute TSLA bars,",
        f"  {meta['n_days_on_disk']} trading days, {meta['span_from']} to {meta['span_to']}.",
        f"- Device used: `{meta['device']}`.",
        "- Degraded-day proxy (see `kronos_replay.py` module docstring for why this,",
        "  not the live capability ladder, which this offline script cannot read):",
        f"  a day below {DEGRADED_DAY_COVERAGE_FLOOR:.0%} of its expected regular-session",
        "  minute count is excluded wholesale.",
    ]
    if meta["degraded_days"]:
        lines.append(f"  Excluded: {meta['degraded_days']}.")
    else:
        lines.append("  None excluded: every day on disk met the coverage floor.")
    lines += ["", "## Results", ""]
    lines += ["| Horizon | Candidate windows | Graded (n) | Errored | Direction right % "
             "(model) | Direction right % (lazy) | Mean miss % (model) | Mean miss % (lazy) |",
             "|---|---|---|---|---|---|---|---|"]
    for r in reports:
        if r.insufficient:
            lines.append(f"| {r.horizon_minutes} min | {r.n_candidate_windows} | {r.n_graded} "
                        f"| {r.n_errored} | INSUFFICIENT (n<{MIN_OBSERVATIONS}) | "
                        f"INSUFFICIENT | INSUFFICIENT | INSUFFICIENT |")
        else:
            lines.append(
                f"| {r.horizon_minutes} min | {r.n_candidate_windows} | {r.n_graded} "
                f"| {r.n_errored} | {r.direction_right_pct:.1f}% | "
                f"{r.lazy_direction_right_pct:.1f}% | {r.miss_pct_mean:.3f}% | "
                f"{r.lazy_miss_pct_mean:.3f}% |")
    lines += [
        "",
        "`n` is the number of non-overlapping scored windows actually graded (a window",
        "is skipped from grading, not estimated, when the forecast itself errored or no",
        "resolving bar exists). \"Non-overlapping\" means the SCORED outcome period for",
        "one window never shares a minute with another's; the lookback context windows",
        "use to build their forecast is allowed to overlap, as stated in this script's",
        "own module docstring.",
        "",
        "## Honesty notes",
        "",
        "- 22 trading days, one ticker, one short calendar stretch, one volatility",
        "  regime. These are NOT 22 x (windows/day) independent observations of",
        "  different market conditions -- CLAUDE.md section 5's own warning. Clearing",
        f"  the {MIN_OBSERVATIONS}-observation floor here is a floor for REPORTING a",
        "  number at all, not evidence the number generalises.",
        "- No cost (spread, fees, slippage) is charged anywhere in this report: it",
        "  compares a forecast CLOSE to a recorded CLOSE, nothing more. CLAUDE.md",
        "  section 4's friction-ceiling rules are not applied because there is no",
        "  trade here to apply them to.",
        "- The model's own `sample_count=1` forecast is not deterministic (the sandbox",
        "  run measured a $2.41 spread across 5 independent calls on one window); this",
        "  report reflects ONE run's sampling, not an average over repeated calls.",
        "- \"Direction right % (lazy)\" is near-structurally 0%: the lazy baseline always",
        "  predicts \"flat\" (no change), and a continuous recorded price is almost never",
        "  bit-for-bit equal to the prior close, so the lazy baseline can almost never be",
        "  scored \"right\" on direction under this strict definition. A model beating 0%",
        "  on this column is not evidence it beats the lazy baseline -- the MEAN MISS %",
        "  columns are the fair comparison between the two, since both are scored the",
        "  same way there.",
        "- This file is overwritten by the next run of `kronos_replay.py`. It is not a",
        "  historical record; `docs/audit/research/kronos-integration.md` is the",
        "  decision record.",
    ]
    for r in reports:
        if not r.insufficient and r.miss_pct_mean is not None and r.lazy_miss_pct_mean is not None:
            verdict = ("WORSE than" if r.miss_pct_mean > r.lazy_miss_pct_mean else
                      "BETTER than" if r.miss_pct_mean < r.lazy_miss_pct_mean else
                      "the same as")
            lines.append(
                f"- At {r.horizon_minutes} minutes: the model's mean miss "
                f"({r.miss_pct_mean:.3f}%) is {verdict} the lazy baseline's "
                f"({r.lazy_miss_pct_mean:.3f}%). Stated plainly, not spun either way.")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bars-dir", required=True, help="a COPY of the bar files directory "
                   "(the parent of a 'bars/' folder), never the live data_dir")
    p.add_argument("--out", default="docs/kronos-shadow.md")
    p.add_argument("--max-windows-per-horizon", type=int, default=DEFAULT_MAX_WINDOWS_PER_HORIZON)
    p.add_argument("--horizons", default="5,15")
    p.add_argument("--fake", action="store_true",
                   help="use a deterministic fake predictor (no torch, no weights) "
                        "for a fast smoke test of the replay machinery itself")
    args = p.parse_args(argv)
    horizons = tuple(int(h) for h in args.horizons.split(","))

    if args.fake:
        def predictor_factory():
            class _Fake:
                device = "fake-cpu"

                def predict(self, *, df, x_timestamp, y_timestamp, pred_len, T, top_p,
                           sample_count):
                    import pandas as pd
                    last = float(df["close"].iloc[-1])
                    return pd.DataFrame({"close": [last] * pred_len}, index=list(y_timestamp))
            return _Fake()
    else:
        from tbot.compute.kronos_forecast import load_predictor
        predictor_factory = load_predictor

    reports, meta = run_replay(args.bars_dir, predictor_factory=predictor_factory,
                               horizons=horizons,
                               max_windows_per_horizon=args.max_windows_per_horizon)
    write_report_md(args.out, reports, meta)
    for r in reports:
        print(r)
    print("meta:", meta)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
