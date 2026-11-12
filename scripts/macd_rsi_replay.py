#!/usr/bin/env python
"""Replay the operator's MACD/RSI rule over the recorded Webull 1-minute bars (read-only).

An **analysis tool, off the trading path**. It reads the bot's own recorded Webull bars
(``<data-dir>/bars/webull-<date>.jsonl``, in place, never written), runs the SAME pure module the
bot runs (``tbot.shadow_learning.compute.macd_rsi``: ``evaluate_bars`` and ``exit_reading``) at a simulated cycle clock
after every five-minute close in the 09:35 to 15:00 ET window, and prints every raw signal with its
indicator values, so the operator can see the rule on real days. No network, no orders, no model,
nothing imported from a trading adapter.

    python scripts/macd_rsi_replay.py
    python scripts/macd_rsi_replay.py --days 2026-10-13 2026-10-16 --offset-s 30 --verify

**What it assumes** (stated, not hidden): a prompt cycle ``--offset-s`` seconds after each five-
minute close (default 30), and that a one-minute bar is usable once its minute plus the book's 5 s
grace has passed (``--recorded-finality`` instead uses the ``final_at`` the live book actually
recorded, which is later and more honest about the feed). History is the previous recorded
sessions; where a session was not recorded the rule says ``warming`` and the script prints that.

**What the numbers are.** Descriptive. Each signal is graded the way the bot grades it
(``shadow_learning.storage.macd_rsi``): the fill reference is the OPEN of the one-minute bar that starts when the
signal bar closes (a signal fires on a bar's close and fills on the next), the horizons are 30 and
60 minutes later, returns are in basis points of the underlying signed in the signal's direction.
They ignore the option entirely (premium, spread, decay), which can only make every number worse. Four
sessions are four independent windows against a floor of 30: **nothing printed here is a finding**,
and the repository's own 8-year study of a near cousin of this rule found none
(``docs/audit/research/entry-timing.md``).

``--verify`` recomputes RSI(14) (Wilder) and the MACD(12,26,9) histogram for every printed signal
with plain loops, independently of ``tbot.compute.indicators``, on the same session-boundary-adjusted
closes, and says whether the two agree: the by-hand check, done by the script.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute import macd_rsi as m
from tbot.storage.bar_book import BarBook

SYMBOL = "TSLA"
SOURCE = "webull"
DEFAULT_DAYS = ("2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16")
HISTORY_SESSIONS = 6
"""Recorded sessions loaded before the replayed day: the warm-up the live book would have."""

SHIPPED = m.MacdRsiProfile(
    symbol=SYMBOL, rsi_low=30.0, rsi_high=70.0, rsi_exit=50.0, adx_flat=20.0,
    window_start_min=5.0, window_end_min=330.0, take_profit_dollars=30.0, max_fires_per_day=10, min_dte=5)
"""The shipped paper defaults (``config.DEFAULTS``); passed explicitly so the replay does not depend
on a settings row."""


def load_minutes(book: BarBook, day: dt.date) -> dict[dt.datetime, tuple[Bar, dt.datetime | None]]:
    """``{minute open: (bar, final_at)}`` for the sessions up to and including ``day``.

    The newest recorded version of each minute that was ever served final. A minute that was only
    ever HELD (never confirmed) is not here, exactly as the live book does not serve it.
    """
    end = dt.datetime.combine(day, dt.time(23, 59), tzinfo=ET)
    newest = {}
    for v in book.load_versions(SYMBOL, SOURCE, as_of=end, sessions=HISTORY_SESSIONS):
        if v.final_at is None or v.delay_minutes != 0:
            continue
        cur = newest.get(v.bar.ts)
        if cur is None or v.first_seen >= cur.first_seen:
            newest[v.bar.ts] = v
    return {ts: (v.bar, v.final_at) for ts, v in sorted(newest.items())}


def served(minutes, now: dt.datetime, *, recorded_finality: bool) -> list[Bar]:
    """The one-minute bars a book would serve at ``now``, oldest first."""
    out = []
    for ts, (bar, final_at) in minutes.items():
        if recorded_finality:
            if final_at is not None and final_at <= now:
                out.append(bar)
        elif ts + dt.timedelta(seconds=65) <= now:
            out.append(bar)
    return out


def independent_rsi_macd(closes: list[float]) -> tuple[float, float]:
    """RSI(14) (Wilder, simple-mean seed) and the MACD(12,26,9) histogram, by plain loops.

    Deliberately written without ``tbot.compute.indicators`` so agreement with it means something.
    Returns ``(rsi, histogram)`` at the last close.
    """
    n = len(closes)
    gains = losses = 0.0
    for i in range(1, 15):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    ag, al = gains / 14, losses / 14
    for i in range(15, n):
        d = closes[i] - closes[i - 1]
        ag = (ag * 13 + max(d, 0.0)) / 14
        al = (al * 13 + max(-d, 0.0)) / 14
    rsi = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)

    def ema_series(values: list[float], period: int) -> list[float]:
        k = 2.0 / (period + 1.0)
        out = [sum(values[:period]) / period]
        for v in values[period:]:
            out.append(v * k + out[-1] * (1.0 - k))
        return out                      # out[j] is the EMA at index period-1+j

    fast = ema_series(closes, 12)       # index 11 onward
    slow = ema_series(closes, 26)       # index 25 onward
    macd_line = [fast[i - 11] - slow[i - 25] for i in range(25, n)]       # index 25 onward
    signal = ema_series(macd_line, 9)                                        # index 33 onward
    hist = macd_line[len(macd_line) - 1] - signal[-1]
    return rsi, hist


def _move(r) -> str:
    """The signal bar's own move and its size against the trailing 20-bar median (record only)."""
    if r.move_pct is None:
        return "unknown"
    mult = "n/a" if r.move_mult is None else f"{r.move_mult:+.1f}x"
    return f"{r.move_pct:+.2f}% ({mult} the 20-bar median)"


def bar_open_at(minutes, when: dt.datetime) -> float | None:
    item = minutes.get(when.astimezone(ET))
    return None if item is None else item[0].open


def grade(minutes, closes_at: dt.datetime, side: str, session) -> dict[int, float | str]:
    """Underlying return in bp at +30 and +60 minutes from the next-bar open, or why none."""
    sign = 1.0 if side == "call" else -1.0
    fill = bar_open_at(minutes, closes_at)
    out: dict[int, float | str] = {}
    for h in (30, 60):
        target = closes_at + dt.timedelta(minutes=h)
        if session is None or target >= session.close:
            out[h] = "NA (past the close)"
            continue
        exit_px = bar_open_at(minutes, target)
        out[h] = ("UNKNOWN (no bar)" if fill is None or exit_px is None
                  else sign * (exit_px / fill - 1.0) * 1e4)
    return out


def exit_after(side: str, minutes, signal_closes: dt.datetime, session, profile: m.MacdRsiProfile,
               *, offset_s: float, recorded_finality: bool):
    """The first later five-minute close at which the exit reading fires, and the return then."""
    fill = bar_open_at(minutes, signal_closes)
    if fill is None:
        return None
    sign = 1.0 if side == "call" else -1.0
    t = signal_closes + dt.timedelta(minutes=5)
    while session is not None and t < session.close:
        now = t + dt.timedelta(seconds=offset_s)
        bars = served(minutes, now, recorded_finality=recorded_finality)
        reading = m.exit_reading(side, bars, opened_at=signal_closes, now=now, profile=profile)
        if reading.fired:
            px = bar_open_at(minutes, t)
            ret = None if px is None else sign * (px / fill - 1.0) * 1e4
            return t, reading.why, ret
        t += dt.timedelta(minutes=5)
    return None


def replay_day(book: BarBook, day: dt.date, profile: m.MacdRsiProfile, *, offset_s: float,
               recorded_finality: bool, verify: bool) -> dict[str, int]:
    session = session_for(day)
    counts: dict[str, int] = {}
    if session is None:
        print(f"{day}: the market was closed")
        return counts
    minutes = load_minutes(book, day)
    have = sum(1 for ts in minutes if ts.astimezone(ET).date() == day)
    print(f"\n== {day:%a %d %b %Y}: {have} recorded one-minute bars on the day, "
          f"{len(minutes)} across the {HISTORY_SESSIONS}-session history")
    first, last = m.window_bounds(session, profile)
    close = first
    while close <= last:
        now = close + dt.timedelta(seconds=offset_s)
        bars = served(minutes, now, recorded_finality=recorded_finality)
        d = m.evaluate_bars(bars, profile, now)
        counts[d.status] = counts.get(d.status, 0) + 1
        if d.side is not None or d.status in ("warming", "gap", "stale", "no-bars"):
            r = d.reading
            when = f"{close.astimezone(ET):%H:%M}"
            if d.side is not None:
                print(f"  {when} close  {d.status.upper():12s} {d.side.upper():4s} "
                      f"RSI {r.rsi:5.1f}  MACD {r.macd:+.3f}  signal {r.signal:+.3f}  "
                      f"hist {r.hist:+.3f} (prev {r.hist_prev:+.3f}, before {r.hist_prev2:+.3f})  "
                      f"ADX {r.adx:5.1f}  close {r.close:.2f}  bar move {_move(r)}")
                g = grade(minutes, close, d.side, session)
                shown = ", ".join(f"{h}m {v:+.1f} bp" if isinstance(v, float) else f"{h}m {v}"
                                  for h, v in g.items())
                print(f"           underlying from the next-bar open: {shown}")
                ex = exit_after(d.side, minutes, close, session, profile, offset_s=offset_s,
                                recorded_finality=recorded_finality)
                if ex is None:
                    print("           exit reading: never fired before the close")
                else:
                    t, why, ret = ex
                    rtxt = "unknown" if ret is None else f"{ret:+.1f} bp"
                    print(f"           exit reading fired at the {t.astimezone(ET):%H:%M} close "
                          f"({why}); underlying {rtxt} from the fill reference "
                          f"(the sale itself needs a profitable fresh bid)")
                if verify:
                    five = m.closed_five_minute_bars(bars, now)
                    adj = BarSeries(SYMBOL, "5m", five).regular_session().gap_adjusted()
                    rsi_i, hist_i = independent_rsi_macd([b.close for b in adj.bars])
                    ok = abs(rsi_i - r.rsi) < 1e-6 and abs(hist_i - r.hist) < 1e-6
                    print(f"           by-hand check: RSI {rsi_i:.4f} vs {r.rsi:.4f}, hist "
                          f"{hist_i:+.5f} vs {r.hist:+.5f} -> "
                          f"{'AGREE' if ok else 'DISAGREE'}")
            else:
                print(f"  {when} close  {d.status.upper():12s} {d.reason}")
        close += dt.timedelta(minutes=5)
    print("  status counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", default=str(Path.home() / ".trading-bot"),
                    help="the bot's data directory (its bars/ folder is read in place)")
    ap.add_argument("--days", nargs="+", default=list(DEFAULT_DAYS))
    ap.add_argument("--offset-s", type=float, default=30.0,
                    help="seconds after each five-minute close at which the cycle runs")
    ap.add_argument("--recorded-finality", action="store_true",
                    help="serve a minute only from the cycle the live book recorded it final")
    ap.add_argument("--verify", action="store_true",
                    help="recompute RSI and the histogram by plain loops for each signal")
    args = ap.parse_args(argv)
    book = BarBook(args.data_dir)
    totals: dict[str, int] = {}
    print("MACD/RSI replay: the operator's rule, shipped paper numbers "
          f"(RSI <= {SHIPPED.rsi_low:g} / >= {SHIPPED.rsi_high:g}, ADX flat under "
          f"{SHIPPED.adx_flat:g}, window 09:35-15:00 ET). Descriptive; not a finding.")
    for text in args.days:
        counts = replay_day(book, dt.date.fromisoformat(text), SHIPPED, offset_s=args.offset_s,
                            recorded_finality=args.recorded_finality, verify=args.verify)
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
    print("\nALL DAYS: " + ", ".join(f"{k} {v}" for k, v in sorted(totals.items())))
    signals = totals.get("signal", 0)
    print(f"{signals} signals on {len(args.days)} sessions: far below the 30-observation floor, so "
          "nothing above is a statistic about the rule.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
